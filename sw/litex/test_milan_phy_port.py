#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Check what the MAC says of received frames (milan_phy_port.py), from the receive pins, in Verilator.

The bench holds the product's own `MilanMAC` once for each receiver that it can
build (PORTS), on that board's pads. The transmit side is idle. All get the
same frames, with the shortest gap Ethernet allows. A frame with one wrong bit
always stands between two good ones. Each check wants a fixed number of frames
of its kind (INVENTORY), so that a bench which sends nothing fails.

  F1  a good frame arrives whole and has no error mark, 64 to 1522 octets long,
      nothing arrives that was not sent, and no frame is left without its end
  F2  a frame with one wrong bit has the mark on its last beat. The bit is in
      each octet of the FCS, in the payload, in the first and the last octet
  F3  the MAC's final count of FCS errors is the number of frames with a wrong
      FCS. A fragment of 1 to 4 octets never leaves the MAC, but counts, with one
      exception: four octets of 0 are the right FCS of no data. No octet at all
      behind the start delimiter gives no count. How often each length under 64
      is sent is fixed (BELOW_64), and so are the two fragments of one octet in
      a row
  F4  a frame that is too short has the mark, whether its FCS is right or not
  F5  the statistics get one pulse for each counted FCS error and one for each
      marked frame
  F6  that pulse for a wrong FCS comes after the end of its own frame on the
      wire, and before the first octet behind the next start delimiter

  options  the MAC core gets each option of a PHY through the port. The list of
           them is read from the core's own source

--self-test plants defects in the port, in LiteEth's FCS checker and in the bench itself, and expects
exactly the checks that each one breaks to fail. Exit 0 when every check holds, 1 when one fails.
"""

from __future__ import annotations

import inspect
import re
import sys
from collections.abc import Iterator
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import patch

from migen import ClockDomain, Constant, Signal

from litex.gen import LiteXModule
from litex.soc.interconnect import stream
from litex_boards.platforms.digilent_arty import Platform as Arty

from liteeth.common import eth_phy_description
from liteeth.mac import core as mac_core, crc as mac_crc

import milan_phy_port
import milan_soc
from bench_verdicts import bench_main, caught, replaced, simulate
from platforms.alinx_ax7101 import Platform as AX7101
from platforms.zynq7020_test_board import Platform as ZynqTestBoard
from test_milan_rgmii_ksz9031 import CELLS

HDL = Path(__file__).resolve().parents[2] / "hdl"
#: What `MilanMAC` instantiates, and the header one of them includes
RTL = ("common/eth_event_counter/KL_mac_rmon_events.sv", "ieee8021as/gptp_plane/KL_gptp_gmii_launch.sv",
       "common/cdc_pulse.sv", "common/cdc_handshake.sv")
HEADER = "common/eth_event_counter/ethernet_events.svh"
#: The vendor cells that only this bench needs
MORE_CELLS = """
module BUFG (input I, output O); assign O = I; endmodule
module BUFGCTRL #(parameter integer INIT_OUT = 0, parameter PRESELECT_I0 = "", parameter PRESELECT_I1 = "")
  (input I0, input I1, input S0, input S1, input CE0, input CE1, input IGNORE0, input IGNORE1, output O);
  assign O = S1 ? I1 : I0;
endmodule
module ICAPE2 #(parameter ICAP_WIDTH = "")
  (input CLK, input CSIB, input RDWRB, input [31:0] I, output [31:0] O);
  assign O = 0;
endmodule
"""

#: Each port: its `phy_model` of MilanMAC, and its bus in the harness. The switched one is there in both modes.
PORTS = {"gmii": ("gmii", "gmii"), "mii": ("mii", "mii"), "switched_gmii": ("gmii_mii", "gmii"),
         "switched_mii": ("gmii_mii", "mii"), "rgmii": ("rgmii", "rgmii")}
#: The board of each `phy_model`
BOARDS = {"gmii": AX7101, "mii": Arty, "gmii_mii": AX7101, "rgmii": ZynqTestBoard}
CHECKS = tuple(f"{port}:F{check}" for port in PORTS for check in range(1, 7))
RX_TAP = 9
#: What a port gives, with the widths
OUTPUTS = {"taken": 1, "last": 1, "data": 64, "last_be": 8, "error": 8, "errors": 32, "bad_fcs": 1, "bad_frame": 1}
#: Their places in the statistics pulses (ethernet_events_t)
RX_ERROR_BAD_FCS, RX_FIFO_BAD_FRAME = 5, 7

HARNESS = r"""
#include "Vbench.h"
#include "verilated.h"
#include <cstdio>
#include <deque>
#include <map>
#include <random>
#include <string>
#include <vector>
using Bytes = std::vector<unsigned char>;

enum Kind { GOOD, WRONG_FCS, SHORT, SHORT_WRONG_FCS, FRAGMENT, EMPTY, KINDS };
//! How many frames of each kind must have been sent. Written by hand and not counted from the list: an empty or a
//! shorter list would agree with itself. Who changes `all_frames` changes this line too.
constexpr unsigned INVENTORY[KINDS] = {121, 89, 7, 7, 6, 2};
static_assert(INVENTORY[GOOD] && INVENTORY[WRONG_FCS] && INVENTORY[SHORT] && INVENTORY[SHORT_WRONG_FCS] &&
              INVENTORY[FRAGMENT] && INVENTORY[EMPTY], "each kind of frame must be sent at least once");
//! How often each length under 64 is sent, by hand too.
const std::map<size_t, unsigned> BELOW_64 = {{0, 1}, {1, 3}, {2, 1}, {3, 1}, {4, 2}, {5, 2},
                                             {8, 2}, {12, 2}, {14, 2}, {32, 2}, {60, 2}, {63, 2}};
struct Frame { Bytes wire; Kind kind; };
struct Received { Bytes data; bool marked; };

static std::mt19937 rng(1035);

static unsigned fcs(const Bytes &data) {
  unsigned crc = ~0u;
  for (unsigned char octet : data) {
    crc ^= octet;
    for (int bit = 0; bit < 8; bit++) crc = crc >> 1 ^ (crc & 1 ? 0xEDB88320u : 0);
  }
  return ~crc;
}

//! A frame of `length` octets, its FCS among them.
static Bytes sealed(int length) {
  Bytes data(length - 4);
  for (auto &octet : data) octet = rng();
  unsigned check = fcs(data);
  for (int i = 0; i < 4; i++) data.push_back(check >> 8 * i);
  return data;
}

static std::vector<Frame> all_frames() {
  std::vector<Frame> frames;
  auto good = [&](int length) { frames.push_back({sealed(length), GOOD}); };
  auto damaged = [&](int length, int bit, Kind kind) {
    Bytes wire = sealed(length);
    wire[bit / 8] ^= 1 << bit % 8;
    frames.push_back({wire, kind});
    good(64 + rng() % 16);
  };
  good(64); good(1518); good(1522);
  for (int length = 64; length < 72; length++) {     // each place of the last octet in a 64-bit beat
    good(length);
    for (int octet : {0, 30, length - 5, length - 4, length - 3, length - 2, length - 1})
      damaged(length, 8 * octet + rng() % 8, WRONG_FCS);
  }
  for (int bit = 0; bit < 32; bit++) damaged(100, 96 * 8 + bit, WRONG_FCS);
  damaged(1518, 700 * 8, WRONG_FCS);
  for (int length : {5, 8, 12, 14, 32, 60, 63}) {
    frames.push_back({sealed(length), SHORT});
    good(64);
    damaged(length, rng() % (8 * length), SHORT_WRONG_FCS);
  }
  auto fragment = [&](int length) { frames.push_back({Bytes(length, 0xA5), length ? FRAGMENT : EMPTY}); };
  for (int length : {0, 1, 2, 3, 4}) {                // the MAC keeps these back: nothing is left without an FCS
    fragment(length);
    good(64);
  }
  frames.push_back({sealed(4), EMPTY}); good(64);     // four octets of 0: the right FCS of no data
  fragment(1); fragment(1); good(64);
  return frames;
}

//! Whether the lengths under 64 are those of BELOW_64, and one fragment of one octet follows another at once.
static bool short_ones_sent(const std::vector<Frame> &frames) {
  std::map<size_t, unsigned> below;
  unsigned pairs = 0;
  size_t before = 0;
  for (auto &frame : frames) {
    const size_t length = frame.wire.size();
    if (length < 64) below[length]++;
    pairs += length == 1 && before == 1;
    before = length;
  }
  return below == BELOW_64 && pairs == 1;
}

static bool wrong_fcs(const Frame &frame) {
  return frame.kind == WRONG_FCS || frame.kind == SHORT_WRONG_FCS || frame.kind == FRAGMENT;
}

//! What the MAC behind one receiver gave: the frames, its count of FCS errors, and the pulses for the statistics.
struct Port {
  const char *name;
  int octet_ns;
  std::vector<double> bad_fcs_at;                     // in octets of the line
  std::vector<Received> frames;
  Bytes open;
  unsigned count = 0, bad_frame = 0;

  void beat(bool last, unsigned long long data, unsigned last_be, unsigned error) {
    int octets = last ? __builtin_ctz(last_be | 256) + 1 : 8;
    for (int i = 0; i < octets; i++) open.push_back(data >> 8 * i);
    if (last) { frames.push_back({open, error != 0}); open.clear(); }
  }

  //! Whether each pulse for a wrong FCS came after the end of its frame and before the next frame's first octet.
  bool in_time(const std::vector<Frame> &sent) const {
    const int preamble = 8, gap = 12;
    size_t pulse = 0;
    double end = -gap;
    for (auto &frame : sent) {
      end += gap + preamble + frame.wire.size();
      if (!wrong_fcs(frame)) continue;
      if (pulse == bad_fcs_at.size()) return false;
      const double at = bad_fcs_at[pulse++];
      if (at <= end || at >= end + gap + preamble) return false;
    }
    return pulse && pulse == bad_fcs_at.size();
  }

  bool judge(const std::vector<Frame> &sent) const {
    unsigned listed[KINDS] = {}, right[KINDS] = {};   // of each kind: the frames sent, and those as they must be
    size_t at = 0;
    for (auto &frame : sent) {
      listed[frame.kind]++;
      if (frame.kind == FRAGMENT || frame.kind == EMPTY) { right[frame.kind]++; continue; }   // nothing arrives
      Bytes data(frame.wire.begin(), frame.wire.end() - 4);
      right[frame.kind] += at < frames.size() && frames[at].data == data && frames[at].marked == (frame.kind != GOOD);
      at++;
    }
    auto all = [&](Kind kind) { return listed[kind] == INVENTORY[kind] && right[kind] == listed[kind]; };
    const unsigned wrong = INVENTORY[WRONG_FCS] + INVENTORY[SHORT_WRONG_FCS] + INVENTORY[FRAGMENT];
    const unsigned marked = INVENTORY[WRONG_FCS] + INVENTORY[SHORT] + INVENTORY[SHORT_WRONG_FCS];
    const bool ok[6] = {all(GOOD) && at == frames.size() && open.empty(), all(WRONG_FCS),
                        count == wrong && all(FRAGMENT) && all(EMPTY) && short_ones_sent(sent),
                        all(SHORT) && all(SHORT_WRONG_FCS),
                        bad_fcs_at.size() == wrong && bad_frame == marked, in_time(sent)};
    printf("%s: %zu frames sent, %zu of %zu arrived, %u wrong FCS expected, %u counted\n",
           name, sent.size(), frames.size(), at, wrong, count);
    for (int check = 0; check < 6; check++) printf("%s:F%d %s\n", name, check + 1, ok[check] ? "PASS" : "FAIL");
    return ok[0] && ok[1] && ok[2] && ok[3] && ok[4] && ok[5];
  }
};

//! After this time every reset is released and the switched receiver has changed its mode.
const long START_NS = 160000;

int main() {
  Vbench t;
  const std::vector<Frame> frames = all_frames();
  // The line, octet by octet: preamble, frame, and the shortest gap of 12 octets. -1 is idle.
  std::vector<int> line;
  for (auto &frame : frames) {
    line.insert(line.end(), 7, 0x55);
    line.push_back(0xD5);
    line.insert(line.end(), frame.wire.begin(), frame.wire.end());
    line.insert(line.end(), 12, -1);
  }
  auto at = [&](long slot) { return slot >= 0 && slot < long(line.size()) ? line[slot] : -1; };

  Port port[5] = {{"gmii", 8}, {"mii", 80}, {"switched_gmii", 8}, {"switched_mii", 80}, {"rgmii", 8}};
  for (long ns = 0; ns < START_NS + long(line.size() + 100) * 80; ns++) {
    t.reset = ns < 400;
    // GMII: an octet every 8 ns, its clock rises in the middle
    int octet = at((ns - START_NS) / 8 - (ns < START_NS)), phase = ns % 8;
    t.pin_gmii_clk = phase >= 4; t.pin_gmii_dv = octet >= 0; t.pin_gmii_data = octet < 0 ? 0 : octet;
    // RGMII: the low nibble, then the high one, and the PHY delays its clock by 1 ns
    t.pin_rgmii_clk = phase >= 1 && phase < 5; t.pin_rgmii_ctl = octet >= 0;
    t.pin_rgmii_data = octet < 0 ? 0xd : phase < 4 ? octet & 15 : octet >> 4;
    // MII: a nibble every 40 ns, the low one first
    int slow = at((ns - START_NS) / 80 - (ns < START_NS));
    t.pin_mii_clk = ns % 40 >= 20; t.pin_mii_dv = slow >= 0;
    t.pin_mii_data = slow < 0 ? 0 : ns % 80 < 40 ? slow & 15 : slow >> 4;
    bool edge = ns % 10 == 5;
    t.sys_clk = ns % 10 > 5;                        // at the edge: read what it takes, then let it rise
    t.eval();
    if (!edge) continue;
#define SAMPLE(I, P)                                                                                 \
    if (t.P##_taken) port[I].beat(t.P##_last, t.P##_data, t.P##_last_be, t.P##_error);               \
    port[I].count = t.P##_errors; port[I].bad_frame += t.P##_bad_frame;                              \
    if (t.P##_bad_fcs) port[I].bad_fcs_at.push_back(double(ns - START_NS) / port[I].octet_ns);
    SAMPLE(0, gmii) SAMPLE(1, mii) SAMPLE(2, switched_gmii) SAMPLE(3, switched_mii) SAMPLE(4, rgmii)
    t.sys_clk = 1;
    t.eval();
  }
  bool ok = true;
  for (auto &p : port) ok &= p.judge(frames);
  return !ok;
}
"""


class Port(LiteXModule):
    """The product's MAC on one board's pads, as the SoC builds it, with its receive side read at the MAC core."""

    def __init__(self, name: str, platform: Any) -> None:
        self.cd_sys = ClockDomain("sys")
        self.cd_milan = ClockDomain("milan")
        self.sys_clk = Signal(name="sys_clk")
        self.reset = Signal(name="reset")
        self.outputs = {signal: Signal(width, name=f"mac_{signal}") for signal, width in OUTPUTS.items()}
        self.ios = {self.sys_clk, self.reset, *self.outputs.values()}
        phy_model = PORTS[name][0]
        options = {}
        if phy_model == "rgmii":
            tx_clocks = (Signal(name="tx_clk"), Signal(name="tx_clk_io"))
            options["rgmii"] = (*tx_clocks, Constant(1), RX_TAP)
            self.ios |= set(tx_clocks)
        self.mac = mac = milan_soc.MilanMAC(platform, milan_cd="milan", phy_model=phy_model, **options)
        self.ios |= platform.constraint_manager.get_io_signals()
        for domain in (self.cd_sys, self.cd_milan):
            self.comb += [domain.clk.eq(self.sys_clk), domain.rst.eq(self.reset)]
        self.comb += mac.dp_ports["o_s_axis_mac_rx_tready"].eq(1)
        if name == "switched_mii":
            # What the firmware writes at 100 Mb/s; the link is up and full duplex from reset
            self.comb += [mac.link_status.fields.speed.eq(1), mac.dp_ports["o_o_mac_mode_grant"].eq(1)]
        source, pulses = mac.core.source, mac.dp_ports["i_i_mac_events"]
        for signal, value in {"taken": source.valid & source.ready, "last": source.last, "data": source.data,
                              "last_be": source.last_be, "error": source.error,
                              "errors": mac.core.rx_datapath.crc_errors.status,
                              "bad_fcs": pulses[RX_ERROR_BAD_FCS], "bad_frame": pulses[RX_FIFO_BAD_FRAME]}.items():
            self.comb += self.outputs[signal].eq(value)


def port_verilog(name: str) -> str:
    """The Verilog of one port, its module named after it."""
    platform = BOARDS[PORTS[name][0]]()
    port = Port(name, platform)
    return str(platform.get_verilog(port, ios=port.ios, name=f"port_{name}"))


def wrapper() -> str:
    """The bench's top: every port on its bus, its outputs named after it."""
    outputs = "".join(f",\n  output [{width - 1}:0] {name}_{signal}"
                      for name in PORTS for signal, width in OUTPUTS.items())
    ports = ""
    for name, (_, bus) in PORTS.items():
        valid = "ctl" if bus == "rgmii" else "dv"
        pins = [".sys_clk, .reset", *(f".mac_{signal}({name}_{signal})" for signal in OUTPUTS),
                f".eth_clocks0_rx(pin_{bus}_clk)", f".eth0_rx_{valid}(pin_{bus}_{valid})",
                f".eth0_rx_data(pin_{bus}_data)"]
        pins += [".tx_clk(pin_rgmii_clk), .tx_clk_io(pin_rgmii_clk)"] if bus == "rgmii" else [
            f".eth_clocks0_tx(pin_{bus}_clk)"]
        ports += f"  port_{name} u_{name} ({', '.join(pins)});\n"
    return f"""
module bench (input sys_clk, input reset, input pin_gmii_clk, input pin_gmii_dv, input [7:0] pin_gmii_data,
  input pin_mii_clk, input pin_mii_dv, input [3:0] pin_mii_data,
  input pin_rgmii_clk, input pin_rgmii_ctl, input [3:0] pin_rgmii_data{outputs});
{ports}endmodule
"""


def options_kept() -> bool:
    """Whether the port has each option that LiteEth's MAC core looks for in a PHY, as the PHY has it."""
    options = set(re.findall(r'(?:has|get)attr\(phy, "(\w+)"', inspect.getsource(mac_core)))
    endpoint = stream.Endpoint(eth_phy_description(8))
    phy = SimpleNamespace(dw=8, sink=endpoint, source=endpoint, **{option: object() for option in options})
    port = milan_phy_port.BytePHYPort(phy)
    lost = [option for option in sorted(options) if getattr(port, option, None) is not getattr(phy, option)]
    print(f"options of a PHY: {sorted(options)}, lost in the port: {lost}")
    return bool(options) and not lost


def check(work: Path) -> dict[str, bool]:
    """Run the harness: the verdict of every check on every port."""
    work.mkdir(parents=True, exist_ok=True)
    (work / Path(HEADER).name).write_text((HDL / HEADER).read_text(encoding="utf-8"), encoding="utf-8")
    sources = {"bench.v": wrapper(), "cells.v": CELLS + MORE_CELLS, "main.cpp": HARNESS}
    sources |= {Path(name).name: (HDL / name).read_text(encoding="utf-8") for name in RTL}
    sources |= {f"port_{name}.v": port_verilog(name) for name in PORTS}
    verdicts, lines = simulate(work, sources, CHECKS)
    print("\n".join(line for line in lines if " frames sent, " in line))
    return {**verdicts, "options": options_kept()}


#: The line of milan_phy_port that makes the FCS checker compare
MARKER = "source.last_be.eq(source.last),"
#: How LiteEth's FCS checker counts a frame that ends on its first octet
COUNT = """            NextValue(crc_error, crc.error),
            self.error.eq(sink.valid & sink.last & crc.error),
"""
#: The same count, one frame too late
LATE_COUNT = """            If(sink.valid, NextValue(crc_error, sink.last)),
            self.error.eq(sink.valid & crc_error),
"""
#: How the checker ends such a frame
END = """.Elif(sink.last,
                    NextState("RESET")
                ).Else("""
#: The defects of each class: what it is, a part of its module, what stands there instead, the checks it breaks:
#: `F` ones on every port
PLANTS = {
    (milan_phy_port, "BytePHYPort"): (
        ("the last octet is not marked", MARKER, "", ("F2", "F3", "F5", "F6")),
        ("every frame has the error mark", MARKER, MARKER + " source.error.eq(source.last),", ("F1", "F5")),
        ("the MAC does not check the length", "    dw = 8\n", "    dw = 8\n    with_padding = False\n", ("F4", "F5")),
        ("the gap of the switched PHY is lost", '"tx_gap_cycles", ', "", ("options",)),
    ),
    (mac_crc, "LiteEthMACCRC32Checker"): (
        ("a fragment of one octet is left for the next frame", END, ".Else(", ("F1", "F3", "F5", "F6")),
        ("a fragment of one octet is not counted", COUNT, "", ("F3", "F5", "F6")),
        ("a fragment of one octet is counted with the next frame", COUNT, LATE_COUNT, ("F6",)),
    ),
}
#: Each fault of the bench: what it is, a part of HARNESS, what stands there instead, the checks that must see it
BENCH_PLANTS = (
    ("no frame is sent", "frames = all_frames();", "frames;", ("F1", "F2", "F3", "F4", "F5", "F6")),
    ("one short frame is all that is sent", "frames = all_frames();", "frames = {{sealed(60), SHORT}};",
     ("F1", "F2", "F3", "F4", "F5", "F6")),
    ("no fragment has one octet", "Bytes(length, 0xA5)", "Bytes(length == 1 ? 2 : length, 0xA5)", ("F3",)),
    ("no fragment of one octet follows another", "fragment(1); fragment(1); good(64);",
     "fragment(1); good(64); fragment(1);", ("F3",)),
    ("a frame is left without its end", "ok &= p.judge(frames);", "p.open.push_back(0), ok &= p.judge(frames);",
     ("F1",)),
    ("one good frame more arrives, with a wrong octet", "ok &= p.judge(frames);",
     """{
    std::vector<Frame> more = frames;
    more.push_back(frames[0]);
    p.frames.push_back(p.frames.at(0));
    p.frames.back().data[0] ^= 1;
    ok &= p.judge(more);
  }""", ("F1",)),
)
#: What skips the sweep over 0 to 4 octets in HARNESS and sets the FRAGMENT and EMPTY totals to 0.
#: The static assertion must fail
NO_FRAGMENTS = (("for (int length : {0, 1, 2, 3, 4})", "for (int length : std::vector<int>())"),
                ("7, 7, 6, 2}", "7, 7, 0, 0}"))
REFUSAL = "each kind of frame must be sent at least once"


def planted(source: ModuleType, path: Path, old: str, new: str) -> ModuleType:
    """The module `source` with `new` in the place of `old`, written to `path`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(replaced(Path(source.__file__).read_text(encoding="utf-8"), old, new), encoding="utf-8")
    spec = spec_from_file_location(path.stem, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def kind_refused(work: Path) -> bool:
    """Whether the static assertion stops the build when the sweep is skipped and two totals in INVENTORY are 0."""
    harness = HARNESS
    for old, new in NO_FRAGMENTS:
        harness = replaced(harness, old, new)
    try:
        with patch.dict(globals(), HARNESS=harness):
            check(work)
        refused = False
    except RuntimeError as error:
        refused = REFUSAL in str(error)
    print(f"[{'PASS' if refused else 'FAIL'}] planted: no fragment of each length, their number is 0: must not build")
    return refused


def all_plants(work: Path) -> Iterator[tuple[str, Any, tuple[str, ...]]]:
    """Each defect of PLANTS and BENCH_PLANTS: what it is, the patch that plants it, the checks it breaks."""
    for (source, name), defects in PLANTS.items():
        for index, (what, old, new, broken) in enumerate(defects):
            module = planted(source, work / f"{name}_{index}.py", old, new)
            yield what, patch.object(source, name, getattr(module, name)), broken
    for what, old, new, broken in BENCH_PLANTS:
        yield what, patch.dict(globals(), HARNESS=replaced(HARNESS, old, new)), broken


def self_test(work: Path) -> bool:
    """Plant one defect after the other; each must fail the checks that it breaks, on every port, and no other."""
    ok = True
    for index, (what, plant, broken) in enumerate(all_plants(work / "planted")):
        with plant:
            verdicts = check(work / str(index))
        ok &= caught(what, verdicts, {name for name in verdicts if name.split(":")[-1] in broken})
    return kind_refused(work / "no_fragments") and ok


if __name__ == "__main__":
    sys.exit(bench_main(check, self_test))
