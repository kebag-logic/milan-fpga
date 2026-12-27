#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The planted defects that the two sweeps of the register page must catch.

Each RTL control plants one defect in a private copy of the CSR block and lets
the page's own generator render the page again. So the page says what the reader
of the text believes, and the sweep has to contradict it on the word that the
control names. Where the reader has to refuse the copy, the committed page is
judged instead; any other refusal is a failure.

The page controls change a value of the page and leave the RTL alone.

The unchanged block comes first, in both placements, then the block with two
parts moved into child modules. They are judged by the committed page and must
pass, or no control proves anything. The page controls use the reads of the
first two.

Usage: plants.py [--jobs N] [--list]
Exit status: 0 every control was caught and the clean ones passed, 1 otherwise.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import sys
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from reset_sweep import PAGE, PLACEMENTS, REPO, RTL, Read, Refusal, build, mutant_stage, placement_words, problems, \
    read_block

from gen_register_reference import build_model
from register_child_selftest import SHADOW, SNAPSHOT, cut, swap
from register_page import render_page
from register_read_sweep import sweep as sweep_tables
from register_selftest import copy_inputs
from register_sv import Refusal as ReaderRefusal

CSR = "hdl/common/csr"
SNAPSHOT_RESET = "      for (int w = 0; w < 12; w++) snap_shadow_r[w] <= 32'h0;\n"
STORE_READ = "    shadow_q <= shadow_ram[rd_addr[10:2]];\n"
ANSWER = "  assign s_axi_rdata   = r_data;\n"
WINDOW_READ = "r_data <= rds_dir_r ? i_tctx_rd_data : i_lctx_rd_data;\n"
WRITE_BLOCK = "  always_ff @(posedge aclk) begin : register_write\n"

HIDDEN_NAME = """module KL_planted (
  input wire aclk,
  input wire aresetn,
  input wire @NET@
);
  always_ff @(posedge aclk) begin : hidden_q
    logic @NET@;
    if (!aresetn) @NAME@ <= @VALUE@;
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
    swap(root, SHADOW.path, "shadow_ram[sh_waddr] <=", "shadow_ram[{1'b0, sh_waddr[7:0]}] <=")


def sweep_never_starts(root: Path) -> None:
    """The store is never filled with the defaults."""
    cut(root, SHADOW)
    swap(root, SHADOW.path, "sweep_busy <= 1'b1;", "sweep_busy <= 1'b0;")


def hidden_name(net: str, value: str) -> Callable[[Path], None]:
    """A child's block has a variable of its own under the name of a register, reset to another value."""
    name = net.split()[-1]

    def plant(root: Path) -> None:
        """Add the child and its instance."""
        swap(root, RTL, WRITE_BLOCK, f"  {instance('aclk', 'aresetn', name)}{WRITE_BLOCK}")
        text = HIDDEN_NAME.replace("@NET@", net).replace("@NAME@", name).replace("@VALUE@", value)
        (root / CSR / "KL_planted.sv").write_text(text, encoding="utf-8")
    return plant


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


def follows_an_input(root: Path) -> None:
    """An input sets one bit of a fixed word as the store is read."""
    swap(root, RTL, STORE_READ, STORE_READ + "    if (rd_addr == A_VERSION && i_mac_reinit) shadow_q[0] <= 1'b1;\n")


def swapped_halves(root: Path) -> None:
    """The two halves of a listener's context word change places on their way to the bus."""
    swap(root, RTL, WINDOW_READ,
         WINDOW_READ.replace("i_lctx_rd_data", "{i_lctx_rd_data[15:0], i_lctx_rd_data[31:16]}"))


def wide_port(root: Path) -> None:
    """A port of the child is wider than its net."""
    cut(root, SNAPSHOT)
    swap(root, SNAPSHOT.path, "input wire aresetn", "input wire [1:0] aresetn")


#: What the build of a child with a port of another width must say, in the place of a register.
WIDTH = "%Error-WIDTHEXPAND"
#: The sweep that judges a control: the reset values of one placement, or the read tables.
FABRIC, SPLIT, TABLES = *PLACEMENTS, "read tables"
#: The page that a control is judged by: the committed one, the one rendered
#: from the copy, or the committed one because the reader has to refuse the copy.
COMMITTED, RENDERED, REFUSED = "committed", "rendered", "refused"


class Control(NamedTuple):
    """How to plant a defect, the register that the sweep must name, or none for a clean copy, and what judges it."""
    plant: Callable[[Path], None]
    register: str
    page: str = RENDERED
    judge: str = FABRIC


RTL_CONTROLS = {
    "clean, all-fabric": Control(lambda root: None, "", COMMITTED),
    "clean, split": Control(lambda root: None, "", COMMITTED, SPLIT),
    "both parts moved": Control(both_moved, "", COMMITTED),
    "second assignment to the store's read": Control(second_assignment, "VERSION"),
    "store address one bit short": Control(short_address, "MAC_IFG"),
    "store never filled": Control(sweep_never_starts, "VERSION", judge=SPLIT),
    "variable with a register's name": Control(hidden_name("[31:0] irq_status", "32'h2"), "IRQ_STATUS"),
    "the same behind a fixed bit beside an X": Control(hidden_name("[31:0] crft_ctrl", "32'h1"), "CRFT_CTRL"),
    "the same, printed as X": Control(hidden_name("ltap_en_r", "1'b0"), "LTAP_CTRL"),
    "reset loop in two parts": Control(split_loop, "STRMW_PDUS"),
    "constant with a package's name": Control(constant_of_an_include, "STRMW_PDUS"),
    "child under a condition": Control(hidden_child, "ID", REFUSED),
    "fixed word that follows an input": Control(follows_an_input, "VERSION"),
    "halves of a table's word swapped": Control(swapped_halves, "STRMW_FMT_LO", judge=TABLES),
    "port wider than its net": Control(wide_port, WIDTH),
}


class PageControl(NamedTuple):
    """A text of the page, its replacement, the register to be named, and the placement."""
    old: str
    new: str
    register: str
    placement: str = FABRIC


MAC_IFG = "### MAC_IFG register (offset 0x104) [reset = 0x0000000C]"
IRQ_STATUS = "### IRQ_STATUS register (offset 0x010) [reset = 0x00000000]"
AVTPRX_FRX = "### AVTPRX_FRX register (offset 0x6BC) [reset = 0xXXXXXXXX]"
SPLIT_IMAGE = "The shipping split image reads VERSION `0x0003_0060`"
PAGE_CONTROLS = {
    "fixed digit printed as X": PageControl(MAC_IFG, MAC_IFG.replace("0C]", "0X]"), "MAC_IFG"),
    "event register printed as X": PageControl(IRQ_STATUS, IRQ_STATUS.replace("0x00000000", "0xXXXXXXXX"),
                                               "IRQ_STATUS"),
    "input digit printed as fixed": PageControl(AVTPRX_FRX, AVTPRX_FRX.replace("0xXXXXXXXX", "0x00000000"),
                                                "AVTPRX_FRX"),
    "digit changed": PageControl(MAC_IFG, MAC_IFG.replace("0C]", "0D]"), "MAC_IFG"),
    "VERSION of the split image changed": PageControl(SPLIT_IMAGE, SPLIT_IMAGE.replace("0060", "0061"), "VERSION",
                                                      SPLIT),
}


def verdict(name: str, found: list[str], register: str) -> tuple[bool, str]:
    """Whether a control went as it must, and the line that reports it."""
    if not register:
        return not found, f"{name}: {'PASS' if not found else 'NOT PASS: ' + '; '.join(found[:3])}"
    named = [line for line in found if f" {register}:" in line]
    if named:
        return True, f"{name}: caught, {len(found)} differences\n  {named[0]}"
    return False, f"{name}: SURVIVED, {len(found)} differences and {register} not among them"


def page_of(root: Path, expected: str) -> str:
    """The page that a control is judged by."""
    committed = (REPO / PAGE).read_text(encoding="utf-8")
    if expected == COMMITTED:
        return committed
    try:
        page = render_page(build_model(root)[0])
    except ReaderRefusal as refusal:
        if expected == REFUSED:
            return committed
        raise Refusal(f"the reader refuses the copy: {refusal}") from refusal
    if expected == REFUSED:
        raise Refusal("the reader accepts a copy that it has to refuse")
    return page


def rtl_control(name: str, work: Path) -> tuple[bool, str, dict[int, Read]]:
    """Plant one RTL control in its own copy, build it and judge the page by it."""
    control, root, reads = RTL_CONTROLS[name], work / "tree", {}
    copy_inputs(root)
    control.plant(root)
    try:
        page = page_of(root, control.page)
        if control.judge == TABLES:
            _, found, _ = sweep_tables(root, page.splitlines(), "ship", work)
        else:
            words = placement_words(page, control.judge)
            reads = read_block(build(root, page, control.judge, work / "obj"), words)
            found = problems(words, reads)
    except Refusal as refusal:
        refused = control.register == WIDTH and WIDTH in str(refusal)
        return refused, f"{name}: {'caught, it does not build' if refused else f'nothing to judge: {refusal}'}", {}
    return *verdict(name, found, control.register), reads


def page_control(name: str, clean: dict[str, dict[int, Read]]) -> tuple[bool, str]:
    """Change the committed page and judge it by the clean block."""
    control, page = PAGE_CONTROLS[name], (REPO / PAGE).read_text(encoding="utf-8")
    if page.count(control.old) != 1:
        return False, f"{name}: its text stands {page.count(control.old)} times in the page"
    words = placement_words(page.replace(control.old, control.new), control.placement)
    return verdict(name, problems(words, clean[control.placement]), control.register)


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
        for name, (good, line, reads) in zip(RTL_CONTROLS, pool.map(rtl_control, RTL_CONTROLS, works)):
            print(line, flush=True)
            failures += not good
            if name.startswith("clean, "):
                clean[RTL_CONTROLS[name].judge] = reads
    for name in PAGE_CONTROLS:
        good, line = page_control(name, clean)
        print(line)
        failures += not good
    print(f"== csr_page controls: checks: {len(names)}   failures: {failures} ==")
    print(f"RESULT: {'FAIL' if failures else 'PASS'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
