#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Check the RGMII port to the KSZ9031RNX (milan_rgmii_ksz9031.py) at its pins, in Verilator.

The port is generated for the Zynq-7020 test board platform, so its pads are the board
file's. The vendor cells are small models (CELLS): they carry the edge each
nibble belongs to, no delays. The PHY is the C++ side: it samples the transmit
pins at the edges of the transmit clock pin and drives the receive pins, its
clock 1 ns after its data.

  T1  transmit: each octet's low nibble at the rising edge and its high nibble
      at the falling edge of the clock pin, TX_CTL high at both (RGMII 2.0)
  T2  the transmit pins stand still for 2 ns before and after each clock edge
  R1  receive: frames arrive octet by octet, `last` on the final octet only
  C1  the input delay cells hold the requested step, and a step that does not
      exist is refused

--self-test plants a defect for each check and expects exactly that check to
fail. Exit 0 when every check holds, 1 when one fails.
"""

from __future__ import annotations

import sys
from pathlib import Path

from migen import Cat, Module, Signal

from bench_verdicts import bench_main, caught, replaced, simulate
from milan_rgmii_ksz9031 import IDELAY_TAPS, MilanPHYRGMII
from platforms.zynq7020_test_board import Platform

RX_TAP = 9
DELAY_CELLS = 5

CELLS = """
module IBUF (input I, output O); assign O = I; endmodule
module OBUF (input I, output O); assign O = I; endmodule
module BUFIO (input I, output O); assign O = I; endmodule
module BUFR #(parameter BUFR_DIVIDE = "") (input I, input CE, input CLR, output O); assign O = I; endmodule
module IOBUF (input I, output O, inout IO, input T); assign IO = T ? 1'bz : I; assign O = IO; endmodule
module FDPE #(parameter INIT = 1'b1) (input C, input CE, input PRE, input D, output reg Q = INIT);
  always @(posedge C or posedge PRE) if (PRE) Q <= 1; else if (CE) Q <= D;
endmodule
module IDELAYE2 #(parameter IDELAY_TYPE = "", parameter integer IDELAY_VALUE = 0, parameter real REFCLK_FREQUENCY = 0)
  (input C, input LD, input CE, input LDPIPEEN, input INC, input IDATAIN, output DATAOUT);
  assign DATAOUT = IDATAIN;
  initial $display("TAP %0d", IDELAY_VALUE);
endmodule
module FDRE (input C, input CE, input R, input D, output reg Q);
  always @(posedge C) if (R) Q <= 0; else if (CE) Q <= D;
endmodule
module ODDR #(parameter DDR_CLK_EDGE = "") (input C, input CE, input S, input R, input D1, input D2, output Q);
  reg a = 0, b = 0;
  always @(posedge C) begin a <= D1; b <= D2; end
  assign Q = C ? a : b;
endmodule
module IDDR #(parameter DDR_CLK_EDGE = "") (input C, input CE, input S, input R, input D, output reg Q1, output reg Q2);
  reg r = 0, f = 0;
  always @(posedge C) begin r <= D; Q1 <= r; Q2 <= f; end
  always @(negedge C) f <= D;
endmodule
"""

HARNESS = r"""
#include "Vbench.h"
#include "verilated.h"
#include <cstdio>
#include <random>
#include <vector>
using Bytes = std::vector<unsigned char>;
static bool verdict(const char *name, bool ok) { printf("%s %s\n", name, ok ? "PASS" : "FAIL"); return ok; }

int main() {
  Vbench t;
  std::mt19937 rng(9031);
  std::vector<Bytes> frames;
  for (int n : {64, 65, 1, 200}) { Bytes f(n); for (auto &b : f) b = rng(); frames.push_back(f); }
  // One line of octets for each direction: a frame, then 12 idle clocks. -1 is idle.
  std::vector<int> line(40, -1);
  for (auto &f : frames) { line.insert(line.end(), f.begin(), f.end()); line.insert(line.end(), 12, -1); }

  std::vector<int> sent;                      // T1: octets seen on the transmit pins
  bool ctl_even = true, steady = true;        // T1, T2
  int last_change = -99, last_edge = -99, pins = -1, pin_clk = 0, low = 0;
  std::vector<Bytes> got(1);                  // R1
  size_t tx_at = 0;
  int rx_clk = 0, tx_clk = 0;
  t.reset = 1;
  for (int ns = 0; ns < int(line.size()) * 8 + 200; ns++) {
    if (ns == 80) t.reset = 0;
    int phase = ns % 8;
    // The fabric's clocks: tx_clk at 0, tx_clk_io at 0 and 4.
    t.tx_clk = phase < 4; t.tx_clk_io = phase % 4 < 2;
    // The PHY's receive side: data at 0 and 4, its clock 1 ns later.
    size_t slot = ns / 8;
    int octet = slot < line.size() ? line[slot] : -1;
    t.rx_ctl = octet >= 0;
    t.rx_data = octet < 0 ? 0xd : phase < 4 ? octet & 15 : octet >> 4;
    t.rx_clk = phase >= 1 && phase < 5;
    t.eval();
    if (t.tx_clk && !tx_clk && ns >= 160) {   // the MAC's side: a new octet after each tx_clk edge
      int o = tx_at < line.size() ? line[tx_at++] : -1;
      t.sink_valid = o >= 0; t.sink_data = o < 0 ? 0 : o; t.eval();
    }
    tx_clk = t.tx_clk;
    if (t.rx_clk && !rx_clk && t.source_valid) {
      got.back().push_back(t.source_data);
      if (t.source_last) got.emplace_back();
    }
    rx_clk = t.rx_clk;
    int now = t.tx_ctl << 4 | t.tx_data;
    if (now != pins) { steady &= ns - last_edge >= 2; last_change = ns; pins = now; }
    if (t.tx_pin != pin_clk) {
      steady &= ns - last_change >= 2; last_edge = ns; pin_clk = t.tx_pin;
      if (pin_clk) low = now;
      else { ctl_even &= (low >> 4) == (now >> 4); if (now >> 4) sent.push_back((now & 15) << 4 | (low & 15)); }
    }
  }
  std::vector<int> want;
  for (auto &f : frames) want.insert(want.end(), f.begin(), f.end());
  got.pop_back();
  bool ok = verdict("T1", sent == want && ctl_even);
  ok &= verdict("T2", steady);
  ok &= verdict("R1", got == frames);
  return !ok;
}
"""


class Port(Module):
    """The port between plain signals and the board's LINK1 pads."""

    def __init__(self, platform: Platform, rx_tap: int) -> None:
        self.tx_clk = Signal()
        self.tx_clk_io = Signal()
        self.reset = Signal()
        self.sink_valid = Signal()
        self.sink_data = Signal(8)
        self.source_valid = Signal()
        self.source_last = Signal()
        self.source_data = Signal(8)
        self.submodules.phy = phy = MilanPHYRGMII(platform.request("eth_clocks", 0), platform.request("eth", 0),
                                                  (self.tx_clk, self.tx_clk_io), self.reset, rx_tap)
        self.comb += [
            phy.sink.valid.eq(self.sink_valid), phy.sink.data.eq(self.sink_data),
            self.source_valid.eq(phy.source.valid), self.source_last.eq(phy.source.last),
            self.source_data.eq(phy.source.data),
        ]

    def ios(self) -> set[Signal]:
        """The plain signals, for the generated module's port list."""
        return {self.tx_clk, self.tx_clk_io, self.reset, self.sink_valid,
                self.sink_data, self.source_valid, self.source_last, self.source_data}


#: The generated module's pad names, as the harness calls them.
WRAPPER = """
module bench (input tx_clk, input tx_clk_io, input reset, input sink_valid, input [7:0] sink_data, output source_valid,
  output source_last, output [7:0] source_data, input rx_clk, input rx_ctl, input [3:0] rx_data, output tx_pin,
  output tx_ctl, output [3:0] tx_data);
  dut u (.tx_clk, .tx_clk_io, .reset, .sink_valid, .sink_data, .source_valid,
    .source_last, .source_data, .eth_clocks0_rx(rx_clk), .eth_clocks0_tx(tx_pin), .eth0_rx_ctl(rx_ctl),
    .eth0_rx_data(rx_data), .eth0_tx_ctl(tx_ctl), .eth0_tx_data(tx_data));
endmodule
"""


def generate(rx_tap: int, swap_nibbles: bool = False) -> str:
    """The port's Verilog for the board's platform; `swap_nibbles` is a planted defect."""
    platform = Platform()
    port = Port(platform, rx_tap)
    if swap_nibbles:
        data = port.phy.sink.data
        port.comb += data.eq(Cat(port.sink_data[4:], port.sink_data[:4]))
    pads = platform.constraint_manager.get_io_signals()
    return str(platform.get_verilog(port, ios=port.ios() | pads, name="dut"))


def check(verilog: str, cells: str, work: Path) -> dict[str, bool]:
    """Run the harness on the port's Verilog: the verdict of T1, T2, R1 and C1."""
    sources = {"bench.v": WRAPPER, "dut.v": verilog, "cells.v": cells, "main.cpp": HARNESS}
    verdicts, lines = simulate(work, sources, ("T1", "T2", "R1"))
    taps = [line for line in lines if line.startswith("TAP ")]
    if len(taps) != DELAY_CELLS:
        raise RuntimeError(f"{len(taps)} input delay cells gave their step, not {DELAY_CELLS}")
    verdicts["C1"] = taps == [f"TAP {RX_TAP}"] * DELAY_CELLS
    return verdicts


def refused(rx_tap: int) -> bool:
    """Whether the port refuses this input delay step."""
    try:
        generate(rx_tap)
    except ValueError:
        return True
    return False


def self_test(work: Path) -> bool:
    """Plant one defect per check; each must fail its own check and no other."""
    good = generate(RX_TAP)
    plants = (
        ("T1", "transmit nibbles swapped", generate(RX_TAP, swap_nibbles=True), CELLS),
        ("T2", "clock pin moves with the data", good, replaced(CELLS, "assign Q = C ? a : b;", "assign Q = b;")),
        ("R1", "receive nibbles swapped", good, replaced(CELLS, "Q1 <= r; Q2 <= f;", "Q1 <= f; Q2 <= r;")),
        ("C1", "another input delay step", generate(RX_TAP + 1), CELLS),
    )
    ok = True
    for index, (name, what, verilog, cells) in enumerate(plants):
        ok &= caught(what, check(verilog, cells, work / str(index)), {name})
    return ok


def check_port(work: Path) -> dict[str, bool]:
    """Every check, on the port as it is."""
    verdicts = check(generate(RX_TAP), CELLS, work)
    verdicts["C1"] &= refused(-1) and refused(IDELAY_TAPS)
    return verdicts


if __name__ == "__main__":
    sys.exit(bench_main(check_port, self_test))
