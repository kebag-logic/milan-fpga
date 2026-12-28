#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Check the KSZ9031RNX clock starter (milan_ksz9031_starter.py) against a model of the PHY, in Verilator.

The model is a clause 22 management slave with the MMD access of registers 13
and 14. Its 125 MHz output runs only while bit 1 of MMD register 2.0 is set,
and a reset puts every register back, as on the Zynq-7020 test board.

  K1  a PHY held in reset gets no register write, and `running` stays 0
  K2  once it is out of reset the clock comes on, `running` rises, and the PHY
      holds every setting, the last negotiation started after the advertisement
  K3  when a PHY reset stops the clock, `running` falls within a microsecond;
      the starter then sets the PHY up again
      (K1 to K4 with the oscillator at 32.5, 65.8 and 97.5 MHz, its whole range)
  K4  both sides never drive the management line at once, and each bit of the
      starter stands for 10 ns before and after the rising edge of MDC
  K5  whatever the undocumented bits of MMD register 2.8 hold, only the transmit
      clock's skew changes; a PHY that already has it, from an earlier image,
      is started as well
  K6  a PHY with another transmit clock skew is refused: `running` stays 0 and
      the PHY keeps every register as it was
  K7  so is a PHY that does not answer that read, or does not take the write
  K8  so is a PHY with another skew on any other pin of the port, as an earlier
      image may have left it; the undocumented bits beside them do not matter

The PHY's own bits change right at the rising edge of MDC: the datasheet's
delay tMD3 starts at 0 ns, so the starter must have taken the bit before it.

--self-test plants at least one defect for each check and expects exactly the named checks to fail.
Exit 0 when every check holds, 1 when one fails.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from migen import Module, Signal

import milan_ksz9031_starter
from bench_verdicts import caught, run_harness
from milan_ksz9031_starter import KSZ9031Starter
from platforms.zynq7020_test_board import Platform

PHY_ADDRESS = 2
CHECKS = ("K1", "K2", "K3", "K4", "K5", "K6", "K7", "K8")

CELLS = """
module IOBUF (input I, output O, inout IO, input T); assign IO = T ? 1'bz : I; assign O = IO; endmodule
"""

#: The board's side of the pins: the pull-up and the PHY's driver.
WRAPPER = """
module bench (input boot_clk, input clk125, input phy_drives, input phy_bit, output mdc, output line, output oe,
  output running, output [3:0] starts);
  wire mdio;
  assign mdio = phy_drives ? phy_bit : oe ? 1'bz : 1'b1;
  assign line = oe ? own : phy_drives ? phy_bit : 1'b1;
  wire own;
  dut u (.boot_clk, .clk125, .oe, .own, .running, .starts, .eth_mdio1_mdc(mdc), .eth_mdio1_mdio(mdio));
endmodule
"""

HARNESS = r"""
#include "Vbench.h"
#include "verilated.h"
#include <cstdint>
#include <cstdio>
#include <map>
static bool verdict(const char *name, bool ok) { printf("%s %s\n", name, ok ? "PASS" : "FAIL"); return ok; }

struct Phy {                                 // management slave, sampled at the rising edge of MDC
  std::map<int, int> reg, mmd;
  bool reset = true, reading = false, for_me = false, advert_new = false, negotiated = false;
  int ones = 0, bit = -1, writes = 0, asked = 0;
  int skew_at_reset = 0x3def;                // MMD register 2.8 as the board's PHYs have it
  std::map<int, int> left;                   // pad skews that differ from the reset values
  bool mmd_silent = false, skew_stuck = false;
  uint32_t in = 0; uint16_t out = 0;
  bool drives = false, level = true;
  void power_up() {
    reg = {{0, 0x1140}, {2, 0x0022}, {3, 0x1622}, {4, 0x01e1}, {9, 0x0300}};
    mmd = {{0x20000, 0x0009}, {0x20004, 0x0077}, {0x20005, 0x7777}, {0x20006, 0x7777}, {0x20008, skew_at_reset},
           {0x7003c, 0x0006}};
    for (const auto &m : left) mmd[m.first] = m.second;
    ones = 0; bit = -1; drives = false; advert_new = negotiated = false;
  }
  bool clock_on() { return !reset && (mmd[0x20000] & 2); }
  int mmd_at() { return (reg[13] & 31) << 16 | reg[15 + 32]; }
  int read(int r) { return r == 14 && reg[13] >> 14 == 1 ? mmd[mmd_at()] : reg[r]; }
  void write(int r, int v) {
    writes++;
    if (reset) return;
    if (r == 14 && reg[13] >> 14 == 1) { if (mmd_at() != 0x20008 || !skew_stuck) mmd[mmd_at()] = v; return; }
    if (r == 14) { reg[15 + 32] = v; return; }
    if (r == 4 || r == 9) advert_new = true;
    if (r == 0 && (v & 0x1200) == 0x1200) { negotiated = true; advert_new = false; }
    reg[r] = v;
  }
  void rise(bool line) {
    if (bit < 0) { if (line) ones++; else if (ones >= 32) { bit = 1; in = 0; } else ones = 0; return; }
    in = in << 1 | line; bit++;
    if (bit == 14) {
      reading = (in >> 10 & 3) == 2; for_me = (in >> 5 & 31) == ADDRESS;
      asked = in & 31; out = read(asked);
    }
    if (bit == 32) {
      if (!reading && for_me && (in >> 28 & 1) == 1) write(in >> 18 & 31, in & 0xffff);
      bit = -1; ones = 0;
    }
  }
  void answer() {                            // right after the rising edge, tMD3 = 0
    drives = !reset && bit >= 15 && reading && for_me && !(mmd_silent && asked == 14);
    level = drives && bit >= 16 ? out >> (31 - bit) & 1 : false;
  }
};

struct Board {                               // the starter and its PHY, 1 ns per step
  Vbench t; Phy phy; int period = 15200;     // of the oscillator, in ps
  bool line_kept = true;                     // K4
  int64_t line_change = -1000, mdc_rise = -1000;
  int mdc = 0, line = 1, inputs_before = -1;
  void step(int64_t ns) {
    const int inputs = (ns * 1000 % period < period / 2) | (phy.clock_on() && ns % 8 < 4) << 1 | phy.drives << 2
                       | phy.level << 3;
    if (inputs == inputs_before) return;     // nothing can change
    inputs_before = inputs;
    t.boot_clk = inputs & 1; t.clk125 = inputs >> 1 & 1; t.phy_drives = phy.drives; t.phy_bit = phy.level;
    t.eval();
    line_kept &= !(t.oe && phy.drives);
    if (t.line != line) { if (t.oe) { line_kept &= ns - mdc_rise >= 10; line_change = ns; } line = t.line; }
    if (t.mdc != mdc) {
      mdc = t.mdc;
      if (mdc) { line_kept &= ns - line_change >= 10; mdc_rise = ns; phy.rise(line); phy.answer(); }
    }
  }
};

// Start a PHY whose MMD register 2.8 is `skew`. True when `running` rose and 2.8 is then `want`; with `want` -1, when
// `running` stayed 0 for 2 ms, a few attempts, and no register but the MMD access pair changed.
static bool start(int skew, int want, bool silent = false, bool stuck = false, std::map<int, int> left = {}) {
  Board b; Phy &phy = b.phy; phy.left = left;
  phy.skew_at_reset = skew; phy.mmd_silent = silent; phy.skew_stuck = stuck; phy.power_up(); phy.reset = false;
  const auto reg = phy.reg, mmd = phy.mmd;
  int64_t ns = 0;
  while (ns < (want < 0 ? 2000000 : 4000000) && !b.t.running) b.step(ns++);
  if (want >= 0) return b.t.running && phy.mmd[0x20008] == want;
  bool kept = !b.t.running && phy.writes > 3 && phy.mmd == mmd;
  for (const auto &r : reg) kept &= phy.reg[r.first] == r.second;
  return kept;
}

// K1 to K4 with one rate of the oscillator, added to `held`.
static void bring_up(int period, bool (&held)[4]) {
  Board b; b.period = period; Vbench &t = b.t; Phy &phy = b.phy; phy.power_up();
  bool k1 = true, k2 = false, k3 = false;
  int64_t stopped = -1, fell = -1;
  int resets_left = 1;
  phy.reset = true;
  // The first 300 us in reset, a reset again once running.
  int64_t running_since = -1;
  const int64_t limit = 700 * period;        // two whole sequences and the waits, in ns
  for (int64_t ns = 0; ns < limit; ns++) {
    if (ns == 300000) { phy.power_up(); phy.reset = false; }
    if (resets_left && running_since > 0 && ns == running_since + 20000) {
      const bool set = phy.mmd[0x20000] == 0x000b && phy.mmd[0x20008] == 0x3d8f && phy.mmd[0x7003c] == 0
                       && phy.reg[4] == 1 && phy.reg[9] == 0x200 && phy.negotiated && !phy.advert_new;
      k2 = set && t.starts == 1;
      phy.reset = true; phy.drives = false; stopped = ns; resets_left--;
    }
    if (stopped > 0 && ns == stopped + 50000) { phy.power_up(); phy.reset = false; }
    b.step(ns);
    if (ns < 300000) k1 &= !t.running && phy.writes == 0;
    if (t.running && running_since < 0) running_since = ns;
    if (stopped > 0 && fell < 0 && !t.running) { fell = ns; k3 = fell - stopped <= 1000; }
    if (fell > 0 && t.running) {
      k3 &= phy.clock_on() && t.starts == 2 && phy.negotiated && phy.reg[4] == 1;
      break;
    }
    if (ns == limit - 1) k3 = false;
  }
  held[0] &= k1; held[1] &= k2; held[2] &= k3; held[3] &= b.line_kept;
}

int main() {
  bool held[4] = {true, true, true, true};
  for (int period : {30770, 15200, 10256}) bring_up(period, held);
  bool ok = verdict("K1", held[0]);
  ok &= verdict("K2", held[1]);
  ok &= verdict("K3", held[2]);
  ok &= verdict("K4", held[3]);
  ok &= verdict("K5", start(0x01ef, 0x018f) && start(0xfdef, 0xfd8f) && start(0x3d8f, 0x3d8f));
  ok &= verdict("K6", start(0x3cef, -1) && start(0x3dcf, -1));
  ok &= verdict("K7", start(0x3def, -1, true) && start(0x3def, -1, false, true));
  bool k8 = start(0x3de0, -1) && start(0x3d80, -1) && start(0x3def, 0x3d8f, false, false, {{0x20004, 0xab77}});
  for (int field = 0; field < 4; field++)    // one step of 0.06 ns on one pin
    for (int reg : {0x20004, 0x20005, 0x20006}) {
      if (reg == 0x20004 && field > 1) continue;
      k8 &= start(0x3def, -1, false, false, {{reg, (reg == 0x20004 ? 0x0077 : 0x7777) ^ 1 << 4 * field}});
    }
  ok &= verdict("K8", k8);
  return !ok;
}
"""


class QuickStarter(KSZ9031Starter):
    """The starter with short waits."""

    WAIT_BITS = 11
    SEEN_BITS = 6


class Bench(Module):
    """The quick starter on the board's LINK2 management pins."""

    def __init__(self, platform: Platform) -> None:
        self.boot_clk = Signal()
        self.clk125 = Signal()
        self.oe = Signal()
        self.own = Signal()
        self.running = Signal()
        self.starts = Signal(4)
        self.submodules.starter = starter = QuickStarter(
            platform.request("eth_mdio", 1), self.clk125, self.boot_clk, PHY_ADDRESS)
        self.comb += [self.running.eq(starter.running), self.starts.eq(starter.starts),
                      self.oe.eq(starter.frames.mdio_oe), self.own.eq(starter.frames.mdio_o)]

    def ios(self) -> set[Signal]:
        """The plain signals, for the generated module's port list."""
        return {self.boot_clk, self.clk125, self.oe, self.own, self.running, self.starts}


def generate() -> str:
    """The starter's Verilog for the board's platform."""
    platform = Platform()
    bench = Bench(platform)
    pads = platform.constraint_manager.get_io_signals()
    return str(platform.get_verilog(bench, ios=bench.ios() | pads, name="dut"))


def simulate(verilog: str, harness: str, work: Path) -> dict[str, bool]:
    """Run the harness; the verdict of each check."""
    work.mkdir(parents=True, exist_ok=True)
    harness = harness.replace("ADDRESS", str(PHY_ADDRESS))
    for name, text in (("dut.v", verilog), ("cells.v", CELLS), ("bench.v", WRAPPER), ("main.cpp", harness)):
        (work / name).write_text(text, encoding="utf-8")
    build = subprocess.run(["verilator", "--cc", "--exe", "--build", "--no-timing", "-Wno-fatal", "-O3", "-j", "4",
                            "--top-module", "bench", "bench.v", "dut.v", "cells.v", "main.cpp"],
                           cwd=work, capture_output=True, text=True, check=False)
    if build.returncode:
        raise RuntimeError(f"verilator refused the starter:\n{build.stdout}{build.stderr}")
    return run_harness(work / "obj_dir/Vbench", CHECKS)[0]


def replaced(text: str, old: str, new: str) -> str:
    """`text` with every `old` as `new`; a plant that matches nothing is an error."""
    if old not in text:
        raise RuntimeError(f"nothing to plant: {old!r}")
    return text.replace(old, new)


def self_test(work: Path) -> bool:
    """Plant at least one defect per check; each must fail exactly the checks named with it.

    K2, K3 and K5 need a start that ends well, and so does the last part of K8. K6 to K8 need an attempt that got as far
    as the skews. A defect that spoils those has more than one name.
    """
    good = generate()
    settings = milan_ksz9031_starter.SETTINGS
    skews = milan_ksz9031_starter.PAD_SKEWS
    plants = (
        ({"K1", "K2", "K3", "K5", "K6", "K7", "K8"}, "settings written without an answer from the PHY",
         {"PHY_ID1": 0xFFFF}, "", HARNESS),
        ({"K2", "K3", "K5", "K6", "K7", "K8"}, "the PHY's bit taken after the rising edge of MDC",
         {"SAMPLE": KSZ9031Starter.MDC_HALF + 2}, "", HARNESS),
        ({"K2", "K3"}, "10 and 100 Mb/s still advertised",
         {"SETTINGS": [pair for pair in settings if pair[0] != 4]}, "", HARNESS),
        ({"K2", "K5", "K7", "K8"}, "the transmit clock pad left without its shift", {"TX_SKEW": 15}, "", HARNESS),
        ({"K3"}, "a stopped clock seen late", {"STILL": 40}, "", HARNESS),
        ({"K4"}, "a PHY that answers one bit early", {}, "",
         replaced(HARNESS, "drives = !reset && bit >= 15", "drives = !reset && bit >= 14")),
        ({"K5"}, "one fixed word for every PHY",
         {"SETTINGS": [(13, 2), (14, 8), (13, 0x4002), (14, 0x3D8F), *settings]}, "", HARNESS),
        ({"K2", "K3", "K5", "K6", "K8"}, "another skew taken for the one at reset",
         {"TX_SKEW_AT_RESET": 7}, "", HARNESS),
        ({"K7"}, "the word read back not compared", {}, "expected = (answer == skew);", HARNESS),
        *(({"K8"}, f"the pad skews in register 2.{register} not looked at",
           {"PAD_SKEWS": tuple((r, 0, 0) if r == register else (r, bits, value) for r, bits, value in skews)},
           "", HARNESS) for register, _, _ in skews),
    )
    ok = True
    for index, (expected, what, change, bypass, harness) in enumerate(plants):
        verilog = generate_with(change) if change else good
        if bypass:
            verilog = replaced(verilog, bypass, "expected = 1'd1;")
        ok &= caught(what, simulate(verilog, harness, work / str(index)), expected)
    return ok


def generate_with(change: dict[str, object]) -> str:
    """The starter's Verilog with other constants, which are put back afterwards."""
    owners = {name: KSZ9031Starter if hasattr(KSZ9031Starter, name) else milan_ksz9031_starter for name in change}
    before = {name: getattr(owners[name], name) for name in change}
    try:
        for name, value in change.items():
            setattr(owners[name], name, value)
        return generate()
    finally:
        for name, value in before.items():
            setattr(owners[name], name, value)


def main() -> int:
    """Run the checks, or the planted defects."""
    with tempfile.TemporaryDirectory(prefix="ksz9031_starter_") as name:
        if "--self-test" in sys.argv[1:]:
            return 0 if self_test(Path(name)) else 1
        verdicts = simulate(generate(), HARNESS, Path(name))
    for check, held in verdicts.items():
        print(f"[{'PASS' if held else 'FAIL'}] {check}")
    passed = all(verdicts.values())
    print(f"RESULT: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
