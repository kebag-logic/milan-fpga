#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The planted defects the control host interface suite must catch (#1096).

A bench that cannot go red proves nothing. Each arm below plants one defect in
a private copy of hdl/milan/chi, builds ONE leg of this directory's Makefile
against that copy (CHI_DIR, OBJ), and requires the run to fail on the arm's
OWN named check, so an arm cannot pass because something else broke. A copy
that fails to build is not caught by a check, so it fails this driver.

The first five are the defects #1096's acceptance names: a directory entry
off by one block, a stuck feature bit, the wrong adapter selected, an
interrupt source left out of the summary, a PHY pin register on the wrong
interface. The others each break one more rule the benches state.

The legs themselves are the positive controls: `make mutants` runs every leg
first, and the committed RTL must pass them. Mutant logs stay in the private
directory: their failing lines would otherwise read as failures of this suite.

Usage:
    python3 mutants.py            # every arm (after `make` has run the legs)
    python3 mutants.py --list     # name the arms and build nothing

Exit 0 = every arm was caught by its named check; 1 = otherwise.
"""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
import mutant_stage  # noqa: E402

CHI = HERE.parents[2] / "hdl" / "milan" / "chi"
REGS = "KL_chi_regs.sv"
CORE = "KL_chi_core.sv"


class Arm(NamedTuple):
    """One planted defect: the file it is planted in, the text it replaces, the leg it runs, the check it breaks."""

    name: str
    file: str
    old: str
    new: str
    leg: str
    check: str


ARMS = [
    # ---- the five #1096 names --------------------------------------------------------------------------------------
    Arm("directory-entry-off-by-one-block", REGS,
        "t[(n * DIR_WORDS_C + CHI_DIR_REG_OFFSET_C / 4) * 32 +: 32] = 32'(CHI_BLK_OFFSET_TBL_C[n]);",
        "t[(n * DIR_WORDS_C + CHI_DIR_REG_OFFSET_C / 4) * 32 +: 32] = "
        "32'(CHI_BLK_OFFSET_TBL_C[(n + 1) % CHI_N_BLOCKS_C]);",
        "regs_min", "DIR[0].OFFSET"),
    Arm("feature-bit-stuck-at-one", REGS,
        "(32'(MOVER_P) << CHI_FEATURES_MOVER_LSB_C)",
        "(32'(1'b1) << CHI_FEATURES_MOVER_LSB_C)",
        "regs_min", "FEATURES.MOVER"),
    Arm("interrupt-source-left-out", REGS,
        "irq_status_w[CHI_IRQ_STATUS_CSR_LSB_C] = irq_csr_i;",
        "irq_status_w[CHI_IRQ_STATUS_CSR_LSB_C] = 1'b0;",
        "regs_min", "IRQ_STATUS.CSR with CSR high"),
    Arm("phy-pin-on-the-wrong-interface", REGS,
        "assign phy_mdc_o     = mdc_r[INTERFACES_P-1:0];",
        "assign phy_mdc_o     = INTERFACES_P'(mdc_r[SLOTS_C-1:1]);",
        "regs_full", "driven PHY slot 0 MDC output"),
    Arm("wrong-adapter-selected", CORE,
        "if (BUS_P == CHI_BUS_WISHBONE_C) begin : g_wb",
        "if (BUS_P != CHI_BUS_WISHBONE_C) begin : g_wb",
        "wrap_soft", "CHI ID: magic, major, minor"),
    # ---- the CHI block's other rules ------------------------------------------------------------------------------
    Arm("partial-strobe-accepted", REGS,
        "assign wr_w      = req_i && we_i && (be_i == 4'hF);",
        "assign wr_w      = req_i && we_i;",
        "regs_min", "IRQ_ENABLE after partial write"),
    Arm("reload-without-its-key", REGS,
        "assign key_w     = wr_w && (addr_i == A_RELOAD_C) && (wdata_i == CHI_RELOAD_KEY_C);",
        "assign key_w     = wr_w && (addr_i == A_RELOAD_C);",
        "regs_full", "bad reload key never pulses"),
    Arm("decode-refusal-not-counted", REGS,
        "assign refuse_w = part_w || bad_key_w || refused_p_i;",
        "assign refuse_w = part_w || bad_key_w;",
        "regs_min", "BUS_ERR.COUNT after refused_p_i"),
    Arm("bus-error-count-wraps", REGS,
        "if (refuse_w && bus_err_r != '1) bus_err_r <= bus_err_r + 1'b1;",
        "if (refuse_w) bus_err_r <= bus_err_r + 1'b1;",
        "regs_min", "BUS_ERR.COUNT saturates"),
    Arm("host-alive-leaves-the-age", REGS,
        "        alive_r  <= wdata_i;\n        age_ms_r <= '0;",
        "        alive_r  <= wdata_i;",
        "regs_min", "HOST_AGE after HOST_ALIVE write"),
    Arm("summary-ignores-its-enables", REGS,
        "assign irq_o = |(irq_status_w & irq_enable_r);",
        "assign irq_o = |irq_status_w;",
        "regs_min", "MBX disabled keeps irq_o low"),
    # ---- the wrapper's rules (KL_chi_core) -------------------------------------------------------------------------
    Arm("csr-partial-write-forwarded", CORE,
        "assign csr_go_w = f_req_w && (sel_w == SEL_CSR_S) && !refused_w;",
        "assign csr_go_w = f_req_w && (sel_w == SEL_CSR_S);",
        "wrap_soft", "CSR partial write: does not reach the CSR master"),
    Arm("csr-address-loses-a-word-bit", CORE,
        "m_csr_araddr_o  <= {f_addr_w[CSR_W_C-1:0], 2'b00};",
        "m_csr_araddr_o  <= {f_addr_w[CSR_W_C-1:1], 3'b000};",
        "wrap_hard", "CSR read: the CSR master's address"),
    Arm("mailbox-decode-past-its-block", CORE,
        "else if (in_block(f_addr_w, CHI_BLK_MBX_OFFSET_C, CHI_BLK_MBX_BYTES_C))",
        "else if (in_block(f_addr_w, CHI_BLK_MBX_OFFSET_C, 2 * CHI_BLK_MBX_BYTES_C))",
        "wrap_soft", "hole: reads 0 after a write"),
    Arm("csr-master-valid-not-reset", CORE,
        "      m_csr_arvalid_o <= 1'b0;\n      m_csr_araddr_o  <= '0;",
        "      m_csr_araddr_o  <= '0;",
        "wrap_hard", "reset with a CSR read half taken: the CSR master starts nothing after it"),
    Arm("mailbox-interrupt-unwired", CORE,
        ".irq_mbx_i(mbx_irq_i)",
        ".irq_mbx_i(1'b0)",
        "wrap_soft", "MBX interrupt: IRQ_STATUS reads it"),
    Arm("mailbox-interrupt-a-clock-late", REGS,
        "  always_comb begin : irq_sources\n    irq_status_w = '0;\n"
        "    irq_status_w[CHI_IRQ_STATUS_MBX_LSB_C] = irq_mbx_i;",
        "  logic irq_mbx_r;\n  always_ff @(posedge clk_i) irq_mbx_r <= irq_mbx_i;\n"
        "  always_comb begin : irq_sources\n    irq_status_w = '0;\n"
        "    irq_status_w[CHI_IRQ_STATUS_MBX_LSB_C] = irq_mbx_r;",
        "wrap_soft", "MBX interrupt: IRQ_STATUS one idle clock behind its clear"),
    Arm("mover-operands-crossed", CORE,
        "assign mv_mem_w     = MOVER_P ? mover_mem_r : mover_mem_i;",
        "assign mv_mem_w     = MOVER_P ? mover_cfg_r : mover_mem_i;",
        "wrap_wb_all", "mover to the ring: from MEM"),
    Arm("mover-start-port-unwired", CORE,
        "assign mv_start_w   = MOVER_P ? mover_start_r : mover_start_p_i;",
        "assign mv_start_w   = MOVER_P ? mover_start_r : 1'b0;",
        "wrap_soft", "mover to the ring: one memory read"),
]


def run_leg(chi_dir: Path, leg: str, work: Path) -> tuple[int, str]:
    """Build and run one leg against `chi_dir`, unoptimised (the Makefile's OPT); return (status, log)."""
    command = ["make", "--no-print-directory", f"run-{leg}", f"CHI_DIR={chi_dir}", f"OBJ={work}", "OPT=-O0"]
    log_path = work / "run.log"
    with log_path.open("w") as log:
        result = subprocess.run(command, cwd=HERE, stdout=log, stderr=subprocess.STDOUT, check=False)
    return result.returncode, log_path.read_text()


def failed_checks(text: str) -> list[str]:
    """The labels of the checks a run reports as failed, values included."""
    return [line.strip()[len("[FAIL] "):] for line in text.splitlines() if line.strip().startswith("[FAIL] ")]


def main() -> int:
    """Run every arm; 0 when each was caught by its named check."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="name the arms and stop")
    args = parser.parse_args()
    if args.list:
        for arm in ARMS:
            print(f"{arm.name} ({arm.file}, leg {arm.leg}): {arm.check}")
        return 0

    missed = []
    with mutant_stage.directory("chi_mut_") as scratch:
        root = Path(scratch)
        for arm in ARMS:
            original = (CHI / arm.file).read_text(encoding="utf-8")
            if original.count(arm.old) != 1:
                print(f"{arm.name}: REFUSED, its planted text occurs {original.count(arm.old)} times in {arm.file}")
                missed.append(arm.name)
                continue
            work = root / arm.name
            copy = work / "chi"
            shutil.copytree(CHI, copy)
            (copy / arm.file).write_text(original.replace(arm.old, arm.new), encoding="utf-8")
            status, text = run_leg(copy, arm.leg, work)
            labels = failed_checks(text)
            if status != 0 and any(label.startswith(arm.check) for label in labels):
                print(f"{arm.name}: KILLED in {arm.leg} by its named check, {len(labels)} failing checks")
                print(f"  named check: {arm.check}")
            else:
                reason = "it built nothing to grade" if status != 0 and not labels else "its named check passed"
                print(f"{arm.name}: SURVIVED in {arm.leg}, {reason} (exit {status})")
                for label in labels[:5]:
                    print(f"  failing: {label}")
                missed.append(arm.name)
    print(f"== chi mutants: checks: {len(ARMS)}   failures: {len(missed)} ==")
    if missed:
        print("RESULT: FAIL (" + ", ".join(missed) + ")")
        return 1
    print(f"RESULT: PASS ({len(ARMS)} of {len(ARMS)} arms killed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
