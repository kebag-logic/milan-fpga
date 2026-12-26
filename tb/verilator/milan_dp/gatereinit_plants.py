#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""gatereinit_plants.py - the gate-through-a-recovery leg's planted defects (#1137), each required to fail its check.

THE GATE THROUGH A RECOVERY (sim_link_reset.cpp --gate-reinit, `make gatereinit`) runs the link guard's reset with
firmware frames waiting in each of its phases and the control lane full, then lane 6 through a lost end, a late end, a
sys-only reset and a recovery, class A ending on each edge around a release, and the quarantine under class A. Each
control below plants ONE defect of the datapath's wiring in place, rebuilds the gatereinit model, runs it, and
requires the run to fail with the control's check by its own words. The exact source is restored after each control
and verified byte for byte, so a control that leaves a file changed is a failure too. The gate's own rules are planted
by tb/verilator/adp_tx/mutants.py.

Run it in a clean checkout: a tracked file with changes of its own is a refusal, not a mutation of unknown work.

Usage: python3 gatereinit_plants.py [--list]
Exit 0 when every control is caught and every source restored, 1 when one escapes or a file is left changed,
2 on a refusal (a dirty tree, an anchor not found exactly once).
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
DATAPATH = REPO / "hdl/milan/milan_datapath.sv"
MODEL = HERE / "obj_linkreset_gate1x1/Vmilan_dp_linkreset"
#: the leg's publication (the Makefile's GATEREINIT_PUBLISH_MS)
PUBLISH_MS = "20"
STALL = "no merge reports a stall through the resets (A_TXARB_DIAG [23:16])"

#: (name, file, the text as the head holds it, the planted text, the check the run must fail)
CONTROLS = (
    # the gate not told of the link guard's reset: the crossing's reset closes it a clock late, so it is open on
    # the reset's first clock in whichever episode finds it open as the reset starts
    ("gate-recovery-unwired", DATAPATH,
     "  wire mac_gate_recovery_w = linkg_reinit_w | (GPTP_MII_SWITCH_P & i_mac_tx_discard);",
     "  wire mac_gate_recovery_w = GPTP_MII_SWITCH_P & i_mac_tx_discard;",
     "the gate is closed on every clock of the reset and its crossing's"),
    # the gate not told of the crossing's reset: it opens while the crossing still destroys what it takes
    ("gate-xing-reset-unwired", DATAPATH,
     "  wire mac_gate_drop_w     = mac_gate_recovery_w | i_mac_tx_xing_rst;",
     "  wire mac_gate_drop_w     = mac_gate_recovery_w;",
     "the gate is closed on every clock of the reset and its crossing's (HOLD)"),
    # every reset taken as an empty MAC, the sys side's alone too: a lost frame's gate reopens
    ("gate-forgets-on-sys-only-reset", DATAPATH,
     "  wire mac_gate_forget_w   = linkg_reinit_w & linkg_eth_rst_w;",
     "  wire mac_gate_forget_w   = linkg_reinit_w;",
     "a sys-only reset leaves the gate stuck (bit 6)"),
    # lane 6 of A_TXARB_DIAG disconnected from the gate: its lock bit, then its abort bit
    ("lane6-lock-tied", DATAPATH,
     "  assign txarb_locked_w[6]   = mac_gate_stuck_w;",
     "  assign txarb_locked_w[6]   = 1'b0;",
     "a lost end: lane 6 reads the gate stuck (A_TXARB_DIAG bit 6)"),
    ("lane6-abort-tied", DATAPATH,
     "  assign txarb_abort_w [6]   = mac_gate_to_w;",
     "  assign txarb_abort_w [6]   = 1'b0;",
     "a lost end: lane 6 latches its timeout (A_TXARB_DIAG bit 14)"),
    # the gate not told of the guard's reset level: no quarantine after a reset of the sys side alone
    ("gate-reinit-unwired", DATAPATH,
     "      .reinit_i        (linkg_reinit_w),",
     "      .reinit_i        (1'b0),",
     "quarantine: lane 6 closed and reported at once after a sys-only reset (bits 6 and 14)"),
    # class A held while lane 6 reads the gate closed: the gate is the lower classes' alone
    ("class-a-gated-while-stuck", DATAPATH,
     "    .s_data_tvalid(dpcrf_tvalid),",
     "    .s_data_tvalid(dpcrf_tvalid & ~mac_gate_stuck_w),",
     "quarantine: no class A beat waits"),
    # gptp_ctl_mux's watchdog runs through the reset the gate holds it in
    ("gptp-ctl-watchdog-runs-through-reset", DATAPATH,
     "gptp_ctl_mux (\n      .recovery_i(ctl_merge_recovery_w),",
     "gptp_ctl_mux (\n      .recovery_i(GPTP_MII_SWITCH_P && linkg_reinit_w),", STALL),
    # ctl_tx_mux's, refused by the full frame FIFO through the reset
    ("ctl-tx-watchdog-runs-through-reset", DATAPATH,
     "ctl_tx_mux (\n    .recovery_i(ctl_merge_recovery_w),",
     "ctl_tx_mux (\n    .recovery_i(GPTP_MII_SWITCH_P && linkg_reinit_w),", STALL),
)


def dirty(paths: list[Path]) -> list[str]:
    """The planted files that already differ from the index."""
    res = subprocess.run(["git", "-C", str(REPO), "status", "--porcelain", "--", *map(str, paths)],
                         capture_output=True, text=True, check=True)
    return res.stdout.splitlines()


def run_control(name: str, path: Path, old: str, new: str, words: str) -> tuple[bool, str]:
    """Plant one control, build and run the model, restore the source; whether its check failed, and the detail."""
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        return False, f"REFUSED: the anchor occurs {text.count(old)} times in {path.name}"
    try:
        path.write_text(text.replace(old, new), encoding="utf-8")
        build = subprocess.run(["make", "--no-print-directory", "-C", str(HERE), "build-gatereinit"],
                               capture_output=True, text=True)
        if build.returncode:
            return False, f"the planted build failed (rc {build.returncode}): {build.stderr[-400:]}"
        word = subprocess.run([sys.executable, "-B", str(REPO / "sw/litex/mac_link_status.py"), "gmii", "1"],
                              capture_output=True, text=True, check=True).stdout.split()[1]
        run = subprocess.run([str(MODEL), "--word-reset", word, "--gate-reinit", "1", "--publish-ms", PUBLISH_MS],
                             capture_output=True, text=True)
    finally:
        path.write_text(text, encoding="utf-8")
    if path.read_text(encoding="utf-8") != text:
        return False, f"{path.name} was not restored"
    failed = [ln.strip() for ln in run.stdout.splitlines() if "[FAIL]" in ln]
    caught = run.returncode == 1 and any(words in ln for ln in failed)
    return caught, f"rc {run.returncode}, {len(failed)} check(s) failed; first: {failed[0] if failed else 'none'}"


def main() -> int:
    """Every control, then a rebuild of the head's model, which the restored sources must pass."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--list", action="store_true", help="name the controls and change nothing")
    args = ap.parse_args()
    if args.list:
        for name, path, _old, _new, words in CONTROLS:
            print(f"{name}: {path.relative_to(REPO)}; must fail '{words}'")
        return 0
    changed = dirty([DATAPATH])
    if changed:
        print(f"REFUSED: the planted files have changes of their own: {changed}")
        return 2
    caught = 0
    for control in CONTROLS:
        ok, detail = run_control(*control)
        if detail.startswith("REFUSED"):
            print(f"{control[0]}: {detail}")
            return 2
        caught += ok
        print(f"[{'ok' if ok else 'ESCAPED'}] {control[0]}: {detail}")
    head = subprocess.run(["make", "--no-print-directory", "-C", str(HERE), "gatereinit"], capture_output=True,
                          text=True)
    print(f"gatereinit at the restored head: rc {head.returncode}")
    print(f"gatereinit plants: {caught} of {len(CONTROLS)} caught")
    return 0 if caught == len(CONTROLS) and head.returncode == 0 and not dirty([DATAPATH]) else 1


if __name__ == "__main__":
    sys.exit(main())
