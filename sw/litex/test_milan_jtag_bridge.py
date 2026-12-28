#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Check the JTAG register bridge (milan_jtag_bridge.py) in Verilator.

The harness shifts 40-bit scans into a model of the USER1 port and answers as
an AXI4-Lite slave: a memory whose five channels each wait a random time.

  J1  the bridge names itself, and each scan of the run brings the index and the write bit of the scan before it
  J2  200 random writes and reads through the window agree with the memory
  J3  a control register takes the host's value and reads back
  J4  an error response shows in the status register, and the next good access clears it
  J5  a window that never answers shows `busy`, and a further access does not disturb the waiting one: it is
      echoed, but the address and the number of accesses tell that it was dropped
  J6  a system reset between two scans starts no access, whatever the toggle's level and also when the clock had
      stopped, and the next access works
  J7  an answer is the state just after its own scan, and stands still until the next scan has taken it

--self-test plants a defect for each check and expects exactly the named checks to fail.
Exit 0 when every check holds, 1 when one fails.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from migen import Module, Signal
from migen.fhdl.verilog import convert

from bench_verdicts import caught, run_harness
from milan_jtag_bridge import JTAGRegisterBridge

CHECKS = ("J1", "J2", "J3", "J4", "J5", "J6", "J7")

#: The JTAG primitive's pins are the bench's ports, by name.
CELLS = """
module BSCANE2 #(parameter JTAG_CHAIN = 1) (output TCK, output UPDATE, output CAPTURE, output SHIFT, output SEL,
  output TDI, input TDO);
  assign TCK = bench.tck; assign UPDATE = bench.update; assign CAPTURE = bench.capture;
  assign SHIFT = bench.shift; assign SEL = bench.sel; assign TDI = bench.tdi;
endmodule
"""

WRAPPER = """
module bench (input sys_clk, input sys_rst,
  input tck, input update, input capture, input shift, input sel, input tdi, output tdo,
  output [15:0] control, output aw_valid, input aw_ready, output [31:0] aw_addr, output w_valid, input w_ready,
  output [31:0] w_data, input b_valid, output b_ready, input [1:0] b_resp, output ar_valid, input ar_ready,
  output [31:0] ar_addr, input r_valid, output r_ready, input [31:0] r_data, input [1:0] r_resp);
  dut u (.*);
  assign tdo = u.BSCANE2.TDO;
endmodule
"""

HARNESS = r"""
#include "Vbench.h"
#include "verilated.h"
#include <cstdint>
#include <cstdio>
#include <map>
#include <random>
static bool verdict(const char *name, bool ok) { printf("%s %s\n", name, ok ? "PASS" : "FAIL"); return ok; }

struct Bench {
  Vbench t; std::mt19937 rng{1149};
  std::map<uint32_t, uint32_t> mem;
  int writes = 0;
  bool dead = false; uint32_t bad_address = 0xBAD0;
  int64_t aw = -1, w = -1, ar = -1; int r_wait = 0; bool b_taken = false, r_taken = false;
  void slave() {                             // sampled before the rising edge of sys
    if (t.aw_valid && t.aw_ready) aw = t.aw_addr;
    if (t.w_valid && t.w_ready) w = t.w_data;
    if (t.ar_valid && t.ar_ready) { ar = t.ar_addr; r_wait = rng() % 5; }
    b_taken = t.b_valid && t.b_ready; r_taken = t.r_valid && t.r_ready;
  }
  void answer() {                            // driven after it
    if (b_taken) t.b_valid = 0;
    if (r_taken) t.r_valid = 0;
    t.aw_ready = !dead && rng() % 3 == 0; t.w_ready = !dead && rng() % 3 == 0; t.ar_ready = !dead && rng() % 3 == 0;
    if (aw >= 0 && w >= 0 && !t.b_valid) {
      mem[aw] = w; writes++; t.b_resp = aw == bad_address ? 2 : 0; t.b_valid = 1; aw = w = -1;
    }
    if (ar >= 0 && !t.r_valid && r_wait-- <= 0) {
      t.r_data = mem.count(ar) ? mem[ar] : ~uint32_t(ar); t.r_resp = ar == bad_address ? 2 : 0; t.r_valid = 1; ar = -1;
    }
  }
  void sys(int cycles) {
    while (cycles--) { slave(); t.sys_clk = 1; t.eval(); answer(); t.eval(); t.sys_clk = 0; t.eval(); }
  }
  void tck() { t.tck = 1; t.eval(); sys(2); t.tck = 0; t.eval(); sys(3); }
  uint64_t scan(int index, uint32_t data = 0, bool write = false) {
    uint64_t out = uint64_t(write) << 39 | uint64_t(index) << 32 | data, in = 0;
    t.sel = 1; t.capture = 1; tck(); t.capture = 0; t.shift = 1;
    for (int i = 0; i < 40; i++) { in |= uint64_t(t.tdo) << i; t.tdi = out >> i & 1; t.eval(); tck(); }
    t.shift = 0; t.update = 1; t.eval(); sys(2); t.update = 0; t.eval(); sys(40);
    if (last >= 0) echo &= int(in >> 32) == last;
    last = out >> 32; toggle = !toggle;
    return in;
  }
  bool echo = true, toggle = false;          // J1; the level of the bridge's toggle
  int last = -1;                             // the upper eight bits of the scan before
  uint32_t get(int index) {
    scan(index); return scan(index);
  }
  void reset(int clocks) {                   // with the clock standing still before it when `clocks` is short
    t.sys_rst = 1; aw = w = ar = -1; t.b_valid = t.r_valid = 0; sys(clocks); t.sys_rst = 0; t.eval();
  }
  void put(int index, uint32_t v) { scan(index, v, true); }
  uint32_t load(uint32_t a) { put(1, a); return get(2); }
  void store(uint32_t a, uint32_t v) { put(1, a); put(2, v); }
};

int main() {
  Bench b; b.t.eval(); b.sys(20);
  bool j1 = b.get(0) == 0x4D4A5442;
  bool j2 = true; std::map<uint32_t, uint32_t> want;
  for (int i = 0; i < 200; i++) {
    uint32_t a = b.rng() % 32 * 4 + 0x90000000, v = b.rng();
    if (b.rng() & 1) { b.store(a, v); want[a] = v; }
    else j2 &= b.load(a) == (want.count(a) ? want[a] : ~a);
  }
  j2 &= b.mem == want;
  b.put(4, 0x1234A5C3); bool j3 = b.t.control == 0xA5C3 && b.get(4) == 0xA5C3;
  b.load(b.bad_address); bool j4 = (b.get(3) & 7) == 4;
  b.store(0x90000000, 1); j4 &= (b.get(3) & 7) == 0;
  uint32_t before = b.get(3) >> 16;
  b.dead = true; b.put(1, 0x90000040); b.put(1, 0x90000044);
  bool j5 = (b.get(3) & 1) == 1 && b.get(1) == 0x90000040;
  b.dead = false; b.sys(100);
  j5 &= (b.get(3) & 1) == 0 && (b.get(3) >> 16) == before + 1;
  b.sys(100);
  bool j6 = true;
  for (bool level : {false, true})           // each reset with the toggle at each level
    for (int clocks : {1, 2, 10}) {
      if (b.toggle != level) b.scan(0);      // the two scans of the write keep it there
      b.store(0x90000000, 0x11223344);       // the last command is a write, the one a reset could repeat
      const int before = b.writes; const auto kept = b.mem;
      b.reset(clocks); b.sys(40);
      b.scan(0); j6 &= b.writes == before && b.mem == kept && (b.get(3) >> 16) == 0;
      b.store(0x90000004, clocks); j6 &= b.load(0x90000004) == uint32_t(clocks) && b.writes == before + 1;
    }
  before = b.get(3) >> 16;
  b.dead = true; b.put(1, 0x90000040); b.scan(3);                          // the status, asked for while busy
  b.dead = false; b.sys(100);                                              // the access ends before the answer is taken
  const uint32_t then = b.scan(3), now = b.scan(0);
  const bool j7 = (then & 1) == 1 && (then >> 16) == before && (now & 1) == 0 && (now >> 16) == before + 1;
  bool ok = verdict("J1", j1 && b.echo);
  ok &= verdict("J2", j2); ok &= verdict("J3", j3); ok &= verdict("J4", j4); ok &= verdict("J5", j5);
  ok &= verdict("J6", j6); ok &= verdict("J7", j7);
  return !ok;
}
"""


class Bench(Module):
    """The bridge with its bus, its control and the JTAG primitive's pins as plain ports."""

    def __init__(self) -> None:
        self.control = Signal(16, name="control")
        self.submodules.bridge = bridge = JTAGRegisterBridge([self.control])
        self.ports = {self.control}
        for channel, names in (("aw", ("addr",)), ("w", ("data",)), ("b", ("resp",)), ("ar", ("addr",)),
                               ("r", ("data", "resp"))):
            for name in ("valid", "ready", *names):
                inside = getattr(getattr(bridge.bus, channel), name)
                port = Signal(len(inside), name=f"{channel}_{name}")
                from_slave = (name == "ready") == (channel in ("aw", "w", "ar"))
                self.comb += inside.eq(port) if from_slave else port.eq(inside)
                self.ports.add(port)


def generate() -> str:
    """The bridge's Verilog."""
    bench = Bench()
    return str(convert(bench, ios=bench.ports, name="dut"))


def simulate(verilog: str, work: Path) -> dict[str, bool]:
    """Run the harness; the verdict of each check."""
    work.mkdir(parents=True, exist_ok=True)
    for name, text in (("dut.v", verilog), ("cells.v", CELLS), ("bench.sv", WRAPPER), ("main.cpp", HARNESS)):
        (work / name).write_text(text, encoding="utf-8")
    build = subprocess.run(["verilator", "--cc", "--exe", "--build", "--no-timing", "-Wno-fatal", "-j", "4",
                            "--top-module", "bench", "bench.sv", "dut.v", "cells.v", "main.cpp"],
                           cwd=work, capture_output=True, text=True, check=False)
    if build.returncode:
        raise RuntimeError(f"verilator refused the bridge:\n{build.stdout}{build.stderr}")
    return run_harness(work / "obj_dir/Vbench", CHECKS)[0]


def replaced(text: str, old: str, new: str) -> str:
    """`text` with every `old` as `new`; a plant that matches nothing is an error."""
    if old not in text:
        raise RuntimeError(f"nothing to plant: {old!r}")
    return text.replace(old, new)


def self_test(work: Path) -> bool:
    """Plant one defect per check in the generated Verilog; each must fail the checks named with it and no other.

    J6 reads a word back through the window, so what breaks J2 breaks it too.
    """
    good = generate()
    prefix = "jtagregisterbridge_"
    word = f"{prefix}word <= {prefix}r_payload_data"
    plants = (
        ({"J1"}, "the answer without its index", f"{{{prefix}command[39:32], {prefix}answer}}",
         f"{{8'd0, {prefix}answer}}"),
        ({"J2", "J6"}, "a wrong bit in each word read", word, f"{word} ^ 32'd256"),
        ({"J3"}, "the control register stuck", "control <= ", "control <= 0 & "),
        ({"J4"}, "the response dropped", f"{prefix}response <= {prefix}r_payload_resp", f"{prefix}response <= 0"),
        ({"J5"}, "a second access let in", f"({prefix}write & (~{prefix}busy))", f"({prefix}write)"),
        ({"J6"}, "a scan accepted at once after a reset", f"({prefix}settled == 3'd4)", "(1'd1)"),
        ({"J7"}, "an answer that follows the bridge's state", f"if ({prefix}answer_due)", "if (1'd1)"),
    )
    ok = True
    for number, (expected, what, old, new) in enumerate(plants):
        ok &= caught(what, simulate(replaced(good, old, new), work / str(number)), expected)
    return ok


def main() -> int:
    """Run the checks, or the planted defects."""
    with tempfile.TemporaryDirectory(prefix="jtag_bridge_") as name:
        if "--self-test" in sys.argv[1:]:
            return 0 if self_test(Path(name)) else 1
        verdicts = simulate(generate(), Path(name))
    for check, held in verdicts.items():
        print(f"[{'PASS' if held else 'FAIL'}] {check}")
    passed = all(verdicts.values())
    print(f"RESULT: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
