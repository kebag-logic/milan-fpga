#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The planted defects that reset_sweep.py must catch.

Each RTL control works on a private copy of the CSR block. It moves a part of
the block into a child module, plants one defect there, and lets the page's own
generator write the page again. So the page says what the reader of the text
believes, and the sweep has to contradict it on the word that the control names.
Where the reader refuses the copy, the committed page is judged instead.

The page controls change a digit of the page and leave the RTL alone.

The unchanged block comes first, in both placements, then the block with both
parts moved. They must pass, or no control proves anything. The page controls
use the reads of the first one.

Usage: plants.py [--jobs N] [--list]
Exit status: 0 every control was caught and the clean ones passed, 1 otherwise.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import re
import sys
from collections.abc import Callable
from pathlib import Path

from reset_sweep import PAGE, PLACEMENTS, REPO, RTL, Read, Refusal, build, mutant_stage, placement_words, problems, \
    read_block

from gen_register_reference import build_model, outputs, write
from register_child_selftest import SHADOW, SNAPSHOT, cut, swap
from register_selftest import copy_inputs
from register_sv import Refusal as ReaderRefusal

CSR = "hdl/common/csr"
SNAPSHOT_RESET = "      for (int w = 0; w < 12; w++) snap_shadow_r[w] <= 32'h0;\n"
STORE_READ = "    shadow_q <= shadow_ram[rd_addr[10:2]];\n"
ANSWER = "  assign s_axi_rdata   = r_data;\n"
WRITE_BLOCK = "  always_ff @(posedge aclk) begin : register_write\n"

HIDDEN_NAME = """module KL_planted (
  input wire aclk,
  input wire aresetn,
  input wire [31:0] irq_status
);
  always_ff @(posedge aclk) begin : hidden_q
    logic [31:0] irq_status;
    if (!aresetn) irq_status <= 32'h2;
  end
endmodule
"""
HIDDEN_CHILD = """module KL_planted (
  input wire [31:0] r_data,
  output wire [31:0] s_axi_rdata
);
  assign s_axi_rdata = r_data ^ 32'd1;
endmodule
"""


def instance(*nets: str) -> str:
    """An instance of the planted module, connected by name."""
    return "KL_planted u_planted (\n" + ",\n".join(f"    .{net} ({net})" for net in nets) + "\n  );\n"


def both_moved(root: Path) -> None:
    """No defect: the two parts moved as the documented form asks."""
    cut(root, SNAPSHOT)
    cut(root, SHADOW)


def second_assignment(root: Path) -> None:
    """The store's read has a later assignment to one bit, and the last one wins."""
    cut(root, SHADOW)
    swap(root, SHADOW.path, STORE_READ, STORE_READ + "    shadow_q[0] <= 1'b1;\n")


def short_address(root: Path) -> None:
    """The store's write address loses its top bit, so two words share a place."""
    cut(root, SHADOW)
    path = root / SHADOW.path
    text, count = re.subn(r"\[8:0\](\s+sh_waddr)", r"[7:0]\1", path.read_text(encoding="utf-8"))
    if count != 1:
        raise AssertionError(f"the write address is declared {count} times")
    path.write_text(text, encoding="utf-8")


def sweep_never_starts(root: Path) -> None:
    """The store is never filled with the defaults."""
    cut(root, SHADOW)
    swap(root, SHADOW.path, "sweep_busy <= 1'b1;", "sweep_busy <= 1'b0;")


def hidden_name(root: Path) -> None:
    """A child's block has a variable of its own under the name of a register."""
    swap(root, RTL, WRITE_BLOCK, f"  {instance('aclk', 'aresetn', 'irq_status')}{WRITE_BLOCK}")
    (root / CSR / "KL_planted.sv").write_text(HIDDEN_NAME, encoding="utf-8")


def split_loop(root: Path) -> None:
    """One element of an array resets to another value than the first ones."""
    cut(root, SNAPSHOT)
    swap(root, SNAPSHOT.path, SNAPSHOT_RESET,
         SNAPSHOT_RESET.replace("w < 12", "w < 11")
         + SNAPSHOT_RESET.replace("w = 0", "w = 11").replace("32'h0", "32'h5"))


def constant_of_an_include(root: Path) -> None:
    """A child's own constant has the name of a constant in a package it does not see."""
    cut(root, SNAPSHOT)
    swap(root, SNAPSHOT.path, SNAPSHOT_RESET, SNAPSHOT_RESET.replace("32'h0", "CLK_FREQ_HZ"))
    swap(root, SNAPSHOT.path, SNAPSHOT.first, f"  localparam int CLK_FREQ_HZ = 5;\n{SNAPSHOT.first}")


def hidden_child(root: Path) -> None:
    """A child under a condition without a block changes a bit of every answer."""
    swap(root, RTL, ANSWER, f"  if (1) {instance('r_data', 's_axi_rdata')}")
    (root / CSR / "KL_planted.sv").write_text(HIDDEN_CHILD, encoding="utf-8")


def wide_port(root: Path) -> None:
    """A port of the child is wider than its net."""
    cut(root, SNAPSHOT)
    swap(root, SNAPSHOT.path, "input wire aresetn", "input wire [1:0] aresetn")


#: What the build of a child with a port of another width must say, in the place of a register.
WIDTH = "%Error-WIDTHEXPAND"
#: name -> how to plant it, the placement to build, and the register to be named; none for a clean copy.
RTL_CONTROLS: dict[str, tuple[Callable[[Path], None], str, str]] = {
    "clean, all-fabric": (lambda root: None, "all-fabric", ""),
    "clean, split": (lambda root: None, "split", ""),
    "both parts moved": (both_moved, "all-fabric", ""),
    "second assignment to the store's read": (second_assignment, "all-fabric", "VERSION"),
    "store address one bit short": (short_address, "all-fabric", "MAC_IFG"),
    "store never filled": (sweep_never_starts, "split", "VERSION"),
    "variable with a register's name": (hidden_name, "all-fabric", "IRQ_STATUS"),
    "reset loop in two parts": (split_loop, "all-fabric", "STRMW_PDUS"),
    "constant with a package's name": (constant_of_an_include, "all-fabric", "STRMW_PDUS"),
    "child under a condition": (hidden_child, "all-fabric", "ID"),
    "port wider than its net": (wide_port, "all-fabric", WIDTH),
}
#: name -> the page's heading text, its replacement, and the register to be named.
PAGE_CONTROLS = {
    "fixed digit printed as X": ("### MAC_IFG register (offset 0x104) [reset = 0x0000000C]",
                                 "### MAC_IFG register (offset 0x104) [reset = 0x0000000X]", "MAC_IFG"),
    "event register printed as X": ("### IRQ_STATUS register (offset 0x010) [reset = 0x00000000]",
                                    "### IRQ_STATUS register (offset 0x010) [reset = 0xXXXXXXXX]", "IRQ_STATUS"),
    "input digit printed as fixed": ("### AVTPRX_FRX register (offset 0x6BC) [reset = 0xXXXXXXXX]",
                                     "### AVTPRX_FRX register (offset 0x6BC) [reset = 0x00000000]", "AVTPRX_FRX"),
    "digit changed": ("### MAC_IFG register (offset 0x104) [reset = 0x0000000C]",
                      "### MAC_IFG register (offset 0x104) [reset = 0x0000000D]", "MAC_IFG"),
}


def verdict(name: str, found: list[str], register: str) -> tuple[bool, str]:
    """Whether a control went as it must, and the line that reports it."""
    if not register:
        return not found, f"{name}: {'PASS' if not found else 'NOT PASS: ' + '; '.join(found[:3])}"
    named = [line for line in found if f" {register}:" in line]
    if named:
        return True, f"{name}: caught, {len(found)} words\n  {named[0]}"
    return False, f"{name}: SURVIVED, {len(found)} words and {register} not among them"


def page_of(root: Path) -> str:
    """The page that the generator writes for a copy, or the copied one where it refuses."""
    try:
        write(root, outputs(build_model(root)[0]))
    except ReaderRefusal:
        pass
    return (root / PAGE).read_text(encoding="utf-8")


def rtl_control(name: str, work: Path) -> tuple[bool, str, dict[int, Read]]:
    """Plant one RTL control in its own copy, build it and judge the copy's page."""
    plant, placement, register = RTL_CONTROLS[name]
    root = work / "tree"
    copy_inputs(root)
    plant(root)
    page = page_of(root)
    try:
        words = placement_words(page, placement)
        reads = read_block(build(root, page, placement, work / "obj"), words)
    except Refusal as refusal:
        refused = register == WIDTH and WIDTH in str(refusal)
        return refused, f"{name}: {'caught, it does not build' if refused else f'nothing to judge: {refusal}'}", {}
    good, line = verdict(name, problems(words, reads), register)
    return good, line, reads


def page_control(name: str, reads: dict[int, Read]) -> tuple[bool, str]:
    """Change the committed page and judge it by the clean block."""
    old, new, register = PAGE_CONTROLS[name]
    page = (REPO / PAGE).read_text(encoding="utf-8")
    if page.count(old) != 1:
        return False, f"{name}: its text stands {page.count(old)} times in the page"
    return verdict(name, problems(placement_words(page.replace(old, new), "all-fabric"), reads), register)


def main() -> int:
    """Run the clean copies and every control; 0 when all went as they must."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--list", action="store_true", help="name the controls and stop")
    parser.add_argument("--jobs", type=int, default=2, help="controls built at once")
    args = parser.parse_args()
    names = [*RTL_CONTROLS, *PAGE_CONTROLS]
    if args.list:
        print("\n".join(names))
        return 0
    failures, clean = 0, {}
    with mutant_stage.directory("csr_page_plants_") as scratch, \
            concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        works = [Path(scratch) / f"c{number}" for number in range(len(RTL_CONTROLS))]
        for good, line, reads in pool.map(rtl_control, RTL_CONTROLS, works):
            print(line, flush=True)
            failures += not good
            clean = clean or reads
    for name in PAGE_CONTROLS:
        good, line = page_control(name, clean)
        print(line)
        failures += not good
    print(f"== csr_page controls: checks: {len(names)}   failures: {failures} ==")
    print(f"RESULT: {'FAIL' if failures else 'PASS'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
