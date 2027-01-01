#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The control host interface window on an ARM's bus, simulated (docs/design/ZYNQ_ARM_HOST.md).

Two designs, both from the product's own builder (arm_soc.py), and one bench for each. README.md says what each
check, W1 to W6 and I1 to I9, asks for and where the bounds of the waits come from.

  window  the converter and KL_chi_top alone, at 100 MHz and at 75 MHz; the testbench answers for the registers
  image   everything the image for the Zynq-7020 test board has in its fabric, as it is exported for Vivado, with
          models of the chip's cells and of the PHY

--self-test plants every defect of DEFECTS, or those it is given, and requires that exactly the checks each one names
fail. --only limits a run to one design. The simulations do not depend on each other: --jobs of them run at once.
Everything is written under --build-dir, but for two things. The end-station builder writes its files to a folder of
their own in sw/builder/out, which is removed at the end; a run that is killed leaves it. And the SoC builder refreshes
two files that every build of this checkout shares, ltn_rom.hex and ucode.hex in configs/generated.

Exit 0 = pass, 1 = a finding, 2 = nothing was judged.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
LITEX = ROOT / "sw/litex"
sys.path.insert(0, str(LITEX))
# pylint: disable=wrong-import-position
import milan_soc  # noqa: E402
from bench_verdicts import caught, replaced  # noqa: E402
from entity_files import entity_files  # noqa: E402
from milan_zynq_fabric import SYS_HZ  # noqa: E402
from test_milan_rgmii_ksz9031 import CELLS  # noqa: E402

CHECKS = {"window": ("W1", "W2", "W3", "W4", "W5", "W6"),
          "image": ("I2", "I1", "I7", "I3", "I4", "I8", "I6", "I9", "I5")}
#: The files of each bench, in the order Verilator reads them; a defect of the bench is planted in the run's copy.
BENCH_FILES = {"window": ("axi3_host.sv", "window_bench.sv"),
               "image": ("axi3_host.sv", "chip_cells.sv", "phy.sv", "image_bench.sv")}
#: The clocks the window is simulated at, in MHz. The image has one, milan_zynq_fabric.SYS_HZ.
RATES = (100, 75)
#: The link guard waits 42 ms until the PHY's clocks have settled; here 0.16 ms.
SETTLE = ("SETTLE_CYC_C = 2097152", "SETTLE_CYC_C = 8192")
#: The upper bit of the link's speed reaches the datapath's clock up to 10 ns after the other bits of its word: no two
#: wires are equally long. The simulation has no delays of its own.
LATE_BIT = (("phy_mode <= {starter_full_duplex, starter_speed};",
             "phy_mode <= {starter_full_duplex, speed_late, starter_speed[0]};"),
            ("// Instance PS7 of PS7 Module.\n",
             "// Instance PS7 of PS7 Module.\n"
             "reg speed_late = 1'b1;\nalways @(posedge sys_clk) speed_late <= starter_speed[1];\n"))
#: The CPUs this process may use, and those one build takes.
CPUS = len(os.sched_getaffinity(0))
BUILD_CPUS = 2
#: The wall time one simulation may take, in seconds.
LIMIT_S = 300


class Defect(NamedTuple):
    """A planted defect: the design and clock it is planted in, the checks that must fail, and how it is planted.

    `edits` are texts of dut.v, each with what replaces it. Without them, arm_soc.py knows the defect by its name.
    With `bench` they are texts of that file of the bench: a stimulus that is not what its check says it is. With `hdl`
    they are texts of that file of the repository.
    """

    design: str
    fails: frozenset[str]
    edits: tuple[tuple[str, str], ...] = ()
    mhz: int = 100
    bench: str = ""
    hdl: str = ""


def widened(size: str, kind: int | None = None, image: bool = False) -> tuple[tuple[str, str], ...]:
    """The edit of dut.v that writes all four bytes at each beat of a burst of this size, and of this kind if given."""
    own = "design_" if image else ""
    strobes = f"{own}armwindow_beats_w_payload_strb"
    port = "design_armwindow_bus_w_payload_strb" if image else "s_wstrb"
    which = f"{own}armwindow_beat_target != 0 && {own}armwindow_source_source_payload_size {size}"
    if kind is not None:
        which += f" && {own}armwindow_source_source_payload_burst == {kind}"
    return ((f"{strobes} = {port};", f"{strobes} = {which} ? 4'd15 : {port};"),)


#: Whether the converter serves one of the eight accesses that I4 asks for at once; they have IDs of their own.
WAITING_ID = "design_armwindow_ax_beat_param_id >= 12'h7E0 && design_armwindow_ax_beat_param_id <= 12'h813"

DEFECTS = {
    "rate-fixed": Defect("window", frozenset({"W1"}), mhz=75),
    "soft-core-code": Defect("window", frozenset({"W1"})),
    "ms-fixed": Defect("window", frozenset({"W6"}), mhz=75),
    "ms-one-percent-short": Defect("window", frozenset({"W6"})),
    "read-id-lost": Defect("window", frozenset({"W2", "W3"}), (
        ("s_rid = armwindow_ax_beat_param_id;", "s_rid = 12'd0;"),)),
    # only the port's RLAST is wrong; the converter itself still ends the burst at its last word
    "last-too-early": Defect("window", frozenset({"W3"}), (
        ("s_rlast = (armwindow_beat_count1 == armwindow_beat_target);",
         "s_rlast = (armwindow_beat_count1 + (armwindow_beat_target != 0) == armwindow_beat_target);"),
        ("((s_rvalid & s_rlast) & s_rready)",
         "((s_rvalid & (armwindow_beat_count1 == armwindow_beat_target)) & s_rready)"))),
    # only for a burst: a design that has single words alone in its test keeps this one
    "write-burst-id-lost": Defect("window", frozenset({"W3", "W4"}), (
        ("s_bid = armwindow_ax_beat_param_id;",
         "s_bid = armwindow_beat_target != 0 ? 12'd0 : armwindow_ax_beat_param_id;"),)),
    "every-read-rising": Defect("window", frozenset({"W3"}), (
        ("armwindow_ax_burst_payload_burst = s_arburst;", "armwindow_ax_burst_payload_burst = 2'd1;"),)),
    "wrap-never": Defect("window", frozenset({"W3"}), (
        ("if (((armwindow_ax_beat_payload_addr & armwindow_beat_wrap) == armwindow_beat_wrap)) begin",
         "if (1'd0) begin"),)),
    "size-ignored": Defect("window", frozenset({"W3"}), (
        ("assign armwindow_beat_size = (1'd1 <<< armwindow_source_source_payload_size);",
         "assign armwindow_beat_size = 12'd4;"),)),
    # only a read of one beat of less than a word; those of a burst are right
    "single-narrow-read-wrong": Defect("window", frozenset({"W3"}), (
        ("s_rdata = armwindow_beats_r_payload_data;",
         "s_rdata = armwindow_beats_r_payload_data\n"
         "    ^ {32{armwindow_beat_target == 0 && !armwindow_source_source_payload_size[1]}};"),)),
    # the last word is right, and that is the one that stays at the address
    "fixed-write-first-word-wrong": Defect("window", frozenset({"W3"}), (
        ("armwindow_beats_w_payload_data = s_wdata;",
         "armwindow_beats_w_payload_data = s_wdata ^ {32{armwindow_beat_target == 3 && armwindow_beat_count1 == 0\n"
         "    && armwindow_source_source_payload_burst == 0}};"),)),
    "ms-one-clock-long": Defect("window", frozenset({"W6"}), (
        ("if ((armwindow_ms_cnt == 17'd99999)) begin", "if ((armwindow_ms_cnt == 17'd100000)) begin"),)),
    # W5 makes its interrupt by a partial write, so it fails with W4
    "strobes-lost": Defect("window", frozenset({"W4", "W5"}), (
        ("armwindow_beats_w_payload_strb = s_wstrb;", "armwindow_beats_w_payload_strb = 4'd15;"),)),
    "burst-strobes-lost": Defect("window", frozenset({"W4", "W5"}), (
        ("armwindow_beats_w_payload_strb = s_wstrb;",
         "armwindow_beats_w_payload_strb = armwindow_beat_target != 8'd0 ? 4'd15 : s_wstrb;"),)),
    # one size or one kind of burst alone: what the bench sends must be what its text says
    "half-word-burst-widened": Defect("window", frozenset({"W4", "W5"}), widened("== 1")),
    "byte-burst-widened": Defect("window", frozenset({"W4", "W5"}), widened("== 0")),
    "narrow-fixed-burst-widened": Defect("window", frozenset({"W4", "W5"}), widened("!= 2", kind=0)),
    "narrow-rising-burst-widened": Defect("window", frozenset({"W4", "W5"}), widened("!= 2", kind=1)),
    "narrow-wrapping-burst-widened": Defect("window", frozenset({"W4", "W5"}), widened("!= 2", kind=2)),
    "window-line-cut": Defect("window", frozenset({"W5"}), (
        (".irq_o           (irq)", ".irq_o           ()"),)),
    "image-line-cut": Defect("image", frozenset({"I6"}), (
        (".IRQF2P         ({19'd0, design_armwindow_irq})", ".IRQF2P         (20'd0)"),)),
    "csr-interrupt-cut": Defect("image", frozenset({"I6"}), (
        ("design_armwindow_registers_irq <= design_milannic_milan_irq_csr_dp;",
         "design_armwindow_registers_irq <= 1'd0;"),)),
    "read-length-cut": Defect("image", frozenset({"I7"}), (
        (".MAXIGP1ARLEN   (design_armwindow_bus_ar_payload_len)", ".MAXIGP1ARLEN   ()"),)),
    # the converter waits for the end of a write that it takes for a shorter one, and serves nothing any more
    "write-length-cut": Defect("image", frozenset({"I7", "I3", "I4", "I8", "I6", "I9", "I5"}), (
        (".MAXIGP1AWLEN   (design_armwindow_bus_aw_payload_len)", ".MAXIGP1AWLEN   ()"),)),
    "burst-kind-cut": Defect("image", frozenset({"I7"}), (
        (".MAXIGP1ARBURST (design_armwindow_bus_ar_payload_burst)", ".MAXIGP1ARBURST ()"),
        (".MAXIGP1AWBURST (design_armwindow_bus_aw_payload_burst)", ".MAXIGP1AWBURST ()"))),
    "fixed-read-rising-at-the-pins": Defect("image", frozenset({"I7"}), (
        ("// Instance PS7 of PS7 Module.\n",
         "// Instance PS7 of PS7 Module.\n"
         "wire [1:0] kind;\n"
         "assign design_armwindow_bus_ar_payload_burst = kind == 2'd0 ? 2'd1 : kind;\n"),
        (".MAXIGP1ARBURST (design_armwindow_bus_ar_payload_burst)", ".MAXIGP1ARBURST (kind)"))),
    "id-bit-cut": Defect("image", frozenset({"I7"}), (
        (".MAXIGP1RID     (design_armwindow_bus_r_param_id)",
         ".MAXIGP1RID     (design_armwindow_bus_r_param_id & 12'hDFF)"),)),
    "strobes-cut-at-the-pins": Defect("image", frozenset({"I7"}), (
        ("// Instance PS7 of PS7 Module.\n",
         "// Instance PS7 of PS7 Module.\nassign design_armwindow_bus_w_payload_strb = 4'd15;\n"),
        (".MAXIGP1WSTRB   (design_armwindow_bus_w_payload_strb)", ".MAXIGP1WSTRB   ()"))),
    "burst-strobes-lost-in-the-image": Defect("image", frozenset({"I7"}), (
        ("design_armwindow_beats_w_payload_strb = design_armwindow_bus_w_payload_strb;",
         "design_armwindow_beats_w_payload_strb = design_armwindow_beat_target != 8'd0 ? 4'd15"
         " : design_armwindow_bus_w_payload_strb;"),)),
    "half-word-burst-widened-in-the-image": Defect("image", frozenset({"I7"}), widened("== 1", image=True)),
    "byte-burst-widened-in-the-image": Defect("image", frozenset({"I7"}), widened("== 0", image=True)),
    # a half word is taken for a byte; a word is still a word
    "size-bit-cut": Defect("image", frozenset({"I7"}), (
        ("// Instance PS7 of PS7 Module.\n", "// Instance PS7 of PS7 Module.\nwire cut;\n"),
        (".MAXIGP1ARSIZE  (design_size1)", ".MAXIGP1ARSIZE  ({design_size1[1], cut})"))),
    # the window refuses these writes and answers OKAY; the registers keep what they had, which is the same words
    "group-writes-refused": Defect("image", frozenset({"I4"}), (
        ("design_armwindow_beats_w_payload_strb = design_armwindow_bus_w_payload_strb;",
         f"design_armwindow_beats_w_payload_strb = {WAITING_ID} ? 4'd0 : design_armwindow_bus_w_payload_strb;"),)),
    # each access of the group takes 210 clocks: well inside the bound for the last one, which has seven before it
    "group-too-slow": Defect("image", frozenset({"I4"}), (
        ("assign design_armwindow_ax_beat_param_id = design_armwindow_source_source_param_id;",
         "assign design_armwindow_ax_beat_param_id = design_armwindow_source_source_param_id;\n"
         "reg [7:0] slow = 8'd0;\n"
         f"wire slow_over = !({WAITING_ID}) || slow == 8'd210;\n"
         "always @(posedge sys_clk) slow <= verilog_armwindow_state == 0 ? 8'd0 : slow + (slow != 8'd210);"),
        ("design_armwindow_bus_r_valid = design_armwindow_beats_r_valid;",
         "design_armwindow_bus_r_valid = design_armwindow_beats_r_valid & slow_over;"),
        ("design_armwindow_beats_r_ready = design_armwindow_bus_r_ready;",
         "design_armwindow_beats_r_ready = design_armwindow_bus_r_ready & slow_over;"),
        ("if ((design_armwindow_beat_count1 == (design_armwindow_beat_target + 1'd1))) begin",
         "if ((design_armwindow_beat_count1 == (design_armwindow_beat_target + 1'd1)) & slow_over) begin"))),
    # a read address and a write address that wait together are both held for 300 clocks; no single access is
    "pair-too-slow": Defect("image", frozenset({"I4"}), (
        ("// Instance PS7 of PS7 Module.\n",
         "// Instance PS7 of PS7 Module.\n"
         "wire asks_r, asks_w;\n"
         "wire both = asks_r & asks_w;\n"
         "reg [8:0] held = 9'd0;\n"
         "wire let_go = ~both | held == 9'd300;\n"
         "assign design_armwindow_bus_ar_valid = asks_r & let_go;\n"
         "assign design_armwindow_bus_aw_valid = asks_w & let_go;\n"
         "always @(posedge sys_clk)\n"
         "  if (~both | let_go & (design_armwindow_bus_ar_ready | design_armwindow_bus_aw_ready)) held <= 9'd0;\n"
         "  else if (~let_go) held <= held + 9'd1;\n"),
        (".MAXIGP1ARREADY (design_armwindow_bus_ar_ready),",
         ".MAXIGP1ARREADY (design_armwindow_bus_ar_ready & let_go),"),
        (".MAXIGP1AWREADY (design_armwindow_bus_aw_ready),",
         ".MAXIGP1AWREADY (design_armwindow_bus_aw_ready & let_go),"),
        (".MAXIGP1ARVALID (design_armwindow_bus_ar_valid),", ".MAXIGP1ARVALID (asks_r),"),
        (".MAXIGP1AWVALID (design_armwindow_bus_aw_valid),", ".MAXIGP1AWVALID (asks_w),"))),
    # the strobe of a write to the stream's memory falls after one clock, whether the monitor has taken it or not
    "waiting-write-lost": Defect("image", frozenset({"I8"}), (
        ("if (i_lctx_wr_rdy) lctx_wr_p_r <= 1'b0;", "if (lctx_wr_p_r) lctx_wr_p_r <= 1'b0;"),),
        hdl="hdl/common/csr/milan_csr.sv"),
    # the receive monitor's own write is dropped when a write of the host waits for it
    "monitor-write-lost": Defect("image", frozenset({"I8"}), (
        ("assign ram_we_w    = eng_we_w | ext_wr_ok_w;",
         "assign ram_we_w    = (eng_we_w & ~lctx_wr_en_i) | ext_wr_ok_w;"),),
        hdl="hdl/ieee1722/avtp/KL_avtp_rx_monitor_ctx.sv"),
    "registers-in-receive-clock": Defect("image", frozenset({"I3", "I4"}), (
        ("assign milan_clk = design_crg_clkout_buf1;", "assign milan_clk = eth_clocks1_rx;"),)),
    "port-not-held": Defect("image", frozenset({"I5"}), (
        ("((design_milanmac_eth_rst | (~starter_running)) | design_milanmac_crg_storage)",
         "(design_milanmac_eth_rst | design_milanmac_crg_storage)"),)),
    "clocks-from-phy": Defect("image", frozenset({"I5"})),
    # the starter takes a look that found everything in order only after a set-up, so each stop of the clock leads to one
    "set-up-every-time": Defect("image", frozenset({"I5"}), (
        ("// Instance PS7 of PS7 Module.\n",
         "// Instance PS7 of PS7 Module.\n"
         "reg set_up = 1'b0;\n"
         "always @(posedge boot_clk) set_up <= (set_up | design_crg_step == 6'd43) & ~starter_running;\n"),
        ("if (((design_crg_step == 5'd27) & (~(design_crg_lost | design_crg_lost_here)))) begin",
         "if (((design_crg_step == 5'd27) & (~(design_crg_lost | design_crg_lost_here)) & set_up)) begin"))),
    # the link reported as it was before #1379: always up, and at a speed fixed by the build
    "link-always-up": Defect("image", frozenset({"I5", "I6", "I9"}), (
        (".i_link_up            (design_milanmac_link_up_cd)", ".i_link_up            (1'd1)"),)),
    "link-speed-fixed": Defect("image", frozenset({"I6", "I9"}), (
        (".i_mac_speed          (design_milanmac_phy_link_speed)", ".i_mac_speed          (2'd2)"),)),
    # speed and duplex taken at every clock, not at the flip that says that all of their bits are there
    "mode-taken-at-once": Defect("image", frozenset({"I9"}), (
        ("if ((design_milanmac_told_here != design_milanmac_told_before)) begin", "if (1'b1) begin"),)),
    "duplex-before-speed": Defect("image", frozenset({"I9"}), (
        ("design_milanmac_full_duplex_cd <= design_milanmac_full_duplex_meta;",
         "design_milanmac_full_duplex_cd <= design_milanmac_phy_link_full_duplex;"),)),
    "receive-clock-not-stopped": Defect("image", frozenset({"I3", "I4"}), (
        ("if (rxc_stopped) begin", "if (1'b0) begin"),), bench="phy.sv"),
    "first-access-late": Defect("image", frozenset({"I2"}), (
        ("    `HOST.rd(CSR_C + CHI_CSR_ID_OFFSET, epoch);",
         "    repeat (1200) @(posedge `HOST.aclk);\n    `HOST.rd(CSR_C + CHI_CSR_ID_OFFSET, epoch);"),),
        bench="image_bench.sv"),
    "receive-clock-stopped-between-frames": Defect("image", frozenset({"I4"}), (
        ("wait (phy.next == cut);", "wait (phy.left == 0);"),), bench="image_bench.sv"),
    "no-write-beside-the-end": Defect("image", frozenset({"I8"}), (
        ("BESIDE_FROM_C = -10,", "BESIDE_FROM_C = 40,"),), bench="image_bench.sv"),
    "125-mhz-not-stopped": Defect("image", frozenset({"I5"}), (
        ("!clk125 && !clk125_stopped &&", "!clk125 &&"),), bench="phy.sv"),
}


def contract(mhz: int) -> str:
    """contract.svh: the numbers of the two contract headers and what the benches need beside them."""
    lines = ["// Written by run.py from the generated contract headers."]
    number: dict[str, int] = {}
    for header in ("chi/chi_contract.h", "mbx/mbx_contract.h"):
        text = (ROOT / "sw/firmware/ctrl" / header).read_text(encoding="utf-8")
        found = {name: int(value, 0) for name, value in
                 re.findall(r"^#define (\w+) (0x[0-9A-Fa-f]+|\d+)u?$", text, re.M)}
        number |= found
        lines += [f"localparam int {name} = 32'h{value:08X};" for name, value in found.items()]
        for name, row in re.findall(r"^#define (CHI_BLK_\w+_TBL) \{ (.*) \}$", text, re.M):
            lines.append(f"localparam int {name} [{row.count(',') + 1}] = '{{{row}}};")
    blocks = [name[:-len("_IDENT")] for name in number if re.fullmatch(r"CHI_BLK_\w+_IDENT", name)]
    holes = [number[f"{block}_OFFSET"] + number[f"{block}_BYTES"] for block in blocks]
    holes.append(number["CHI_WINDOW_BYTES"] - 4)
    lines += [f"localparam int CHI_HOLES_C [{len(holes)}] = '{{{', '.join(map(str, holes))}}};",
              f"localparam int BASE_C = 32'h{milan_soc.MILAN_CSR_BASE - number['CHI_BLK_CSR_OFFSET']:08X};",
              f"localparam int MHZ_C = {mhz};"]
    return "\n".join(lines) + "\n"


def step(argv: list[str], log: Path, cwd: Path) -> str:
    """Run one step with its output in `log`; a step that fails has judged nothing."""
    with log.open("w", encoding="utf-8") as sink:
        done = subprocess.run(argv, cwd=cwd, stdout=sink, stderr=subprocess.STDOUT, timeout=LIMIT_S, check=False)
    text = log.read_text(encoding="utf-8", errors="replace")
    if done.returncode:
        raise RuntimeError(f"{Path(argv[0]).name} ended with {done.returncode}, see {log}:\n{text[-2000:]}")
    return text


def edited(source: Path, edits: Iterable[tuple[str, str]]) -> str:
    """The text of `source` with every edit made."""
    text = source.read_text(encoding="utf-8")
    for edit in edits:
        text = replaced(text, *edit)
    return text


def own_copy(out: Path, source: str, edits: Iterable[tuple[str, str]]) -> None:
    """An edited copy of a source of the repository, which the run in `out` builds in its place."""
    original = ROOT / source
    (out / original.name).write_text(edited(original, edits), encoding="utf-8")
    sources = out / "sources.f"
    sources.write_text(edited(sources, ((str(original), original.name),)), encoding="utf-8")


def export(out: Path, design: str, mhz: int, plant: str | None, entity: Path) -> None:
    """The design's sources in `out`, with the defect `plant` in them."""
    argv = [sys.executable, str(HERE / "arm_soc.py"), design, "--output-dir", str(out)]
    argv += ["--mhz", str(mhz)] if design == "window" else ["--entity-dir", str(entity)]
    edits = DEFECTS[plant].edits if plant else ()
    if plant and not edits:
        argv += ["--plant", plant]
    step(argv, out / "export.log", ROOT)
    for name in BENCH_FILES[design]:
        shutil.copy(HERE / name, out)
    if design == "image":
        own_copy(out, "hdl/common/KL_link_guard.sv", (SETTLE,))
        (out / "dut.v").write_text(edited(out / "dut.v", LATE_BIT), encoding="utf-8")
    if plant and DEFECTS[plant].hdl:
        own_copy(out, DEFECTS[plant].hdl, edits)
    elif plant:
        planted = out / (DEFECTS[plant].bench or "dut.v")
        planted.write_text(edited(planted, edits), encoding="utf-8")
    (out / "contract.svh").write_text(contract(mhz), encoding="utf-8")
    (out / "cells.v").write_text(CELLS, encoding="utf-8")


def simulate(out: Path, design: str, mhz: int, plant: str | None, entity: Path) -> tuple[dict[str, bool], str]:
    """Build and run one bench: the verdict of each of its checks, and what it printed beside them."""
    out.mkdir(parents=True, exist_ok=True)
    export(out, design, mhz, plant, entity)
    sources = [*BENCH_FILES[design], *(["cells.v"] if design == "image" else [])]
    # the design's own lint is another gate's work (scripts/lint_rtl.py)
    step(["verilator", "--binary", "--timing", "-j", str(BUILD_CPUS), "-O3",
          "--timescale", "1ns/1ps", "-Wno-fatal", "-Wno-lint", "-Wno-style", "-Wno-MULTIDRIVEN",
          "--top-module", "bench", "--Mdir", "obj", f"+incdir+{out}", f"+incdir+{HERE}", *sources,
          "-f", "sources.f", "dut.v"], out / "build.log", out)
    log = step([str(out / "obj/Vbench")], out / "run.log", out)
    verdicts = read_verdicts(log, design)
    if verdicts is None:
        raise RuntimeError(f"the {design} bench did not judge every check once, see {out / 'run.log'}")
    notes = "\n".join(line for line in log.splitlines() if line.startswith("  "))
    return verdicts, notes


def read_verdicts(log: str, design: str) -> dict[str, bool] | None:
    """The verdict of each check, or None unless the bench judged every check once, in order, and came to its end."""
    printed = re.findall(r"^(?:([WI]\d) (PASS|FAIL)|END)$", log, re.M)
    if tuple(name for name, _ in printed) != (*CHECKS[design], ""):
        return None
    return {name: verdict == "PASS" for name, verdict in printed if name}


def short_records_refused() -> bool:
    """Whether read_verdicts takes a whole record, and none that is empty, cut short or has a check missing or twice."""
    lines = [f"{check} PASS" for check in CHECKS["image"]]
    tail = ["END", "- checks.svh:51: Verilog $finish", "- Verilator: $finish at 9ms; walltime 4.059 s"]
    records = {
        "nothing": [],
        "the end alone": tail,
        "no end": [*lines, *tail[1:]],
        "the last check missing": [*lines[:-1], *tail],
        "a check twice": [lines[0], *lines, *tail],
    }
    wrong = [f"taken: {what}" for what, record in records.items() if read_verdicts("\n".join(record), "image")]
    if not read_verdicts("\n".join([*lines, *tail]), "image"):
        wrong.append("refused: a whole record")
    print("[FAIL] short records:" if wrong else "[PASS] short records:",
          "; ".join(wrong) or f"{len(records)} of {len(records)} refused, a whole one taken")
    return not wrong


def judged(name: str, design: str, mhz: int, build: Path, entity: Path) -> bool:
    """Simulate the product's design, or the defect called `name`, and print the verdict."""
    defect = DEFECTS.get(name)
    verdicts, notes = simulate(build / name, design, mhz, name if defect else None, entity)
    print(f"{name}: {design} at {mhz} MHz\n{notes}")
    if defect:
        return caught(name, verdicts, set(defect.fails))
    for check, held in verdicts.items():
        print(f"[{'PASS' if held else 'FAIL'}] {check}, {design} at {mhz} MHz")
    return all(verdicts.values())


def main() -> int:
    """Run the product's designs, or with --self-test the planted defects."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", maxsplit=1)[0])
    parser.add_argument("--build-dir", required=True, type=Path)
    parser.add_argument("--only", choices=sorted(CHECKS), help="one of the two designs")
    parser.add_argument("--self-test", nargs="*", choices=sorted(DEFECTS), metavar="DEFECT")
    parser.add_argument("--jobs", type=int, default=max(1, CPUS // BUILD_CPUS), help="simulations at once")
    args = parser.parse_args()
    build = args.build_dir.resolve()
    build.mkdir(parents=True, exist_ok=True)
    if args.self_test is not None:
        runs = [(name, DEFECTS[name].design, DEFECTS[name].mhz) for name in args.self_test or DEFECTS]
    else:
        runs = [(f"window-{mhz}", "window", mhz) for mhz in RATES] + [("image", "image", int(SYS_HZ) // 1_000_000)]
    runs = [run for run in runs if args.only in (None, run[1])]
    if not runs:
        parser.error(f"none of these defects is planted in the {args.only}")
    controls = args.self_test is None or short_records_refused()
    try:
        with (tempfile.TemporaryDirectory(prefix="arm_window_", dir=build) as scratch,
              entity_files(Path(scratch)) as entity, ThreadPoolExecutor(args.jobs) as pool):
            good = controls and all(list(pool.map(lambda run: judged(*run, build, entity), runs)))
    except (RuntimeError, subprocess.TimeoutExpired) as problem:
        print(f"ctrl_arm_window: nothing judged: {problem}", file=sys.stderr)
        return 2
    print(f"ctrl_arm_window: {'PASS' if good else 'FAIL'}")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
