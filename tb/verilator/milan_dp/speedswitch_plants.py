#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""speedswitch_plants.py - the speed switch's planted defects (#1032), each required to fail its named check.

THE SPEED SWITCH (sim_link_reset.cpp --speed-switch, `make speedswitch`) checks GPTP_LAT and the shadow's ingress
correction after each publication of 1000 Mb/s up, down, 100 Mb/s up, down and 1000 Mb/s up again, and the shape
held across each down, two of them with the speed field skewed a cycle against the link bit. Each control below
plants ONE defect of the switch in place, rebuilds the 1x1 linkreset model, runs it with --speed-switch, and
requires the run to fail with the control's check by its own words. The exact source is restored after each
control and verified byte for byte, so a control that leaves a file changed is a failure too.

Run it in a clean checkout: a tracked file with changes of its own is a refusal, not a mutation of unknown work.

Usage: python3 speedswitch_plants.py [--list]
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
SHADOW = REPO / "hdl/ieee8021as/gptp_plane/KL_gptp_shadow.sv"
MODEL = HERE / "obj_linkreset_1x1/Vmilan_dp_linkreset"
#: The pair checks' and the ingress checks' words (sim_link_reset.cpp speed_switch).
LAT = "GPTP_LAT, "
INGRESS = "the shadow removes the ingress latency in force, "

#: (name, file, the text as the head holds it, the planted text, the check the run must fail)
RULE = ("    else if (speed_sync == 2'd1) gptp_mii_r <= 1'b1;\n"
        "    else if (speed_sync == 2'd2) gptp_mii_r <= 1'b0;\n")
#: (name, file, the text as the head holds it, the planted text, the check the run must fail)
CONTROLS = (
    # GPTP_LAT publishing the other shape's pair
    ("pair-select-inverted", DATAPATH, "gptp_mii_w ? {16'(GPTP_INGRESS_LAT_MII_NS_P)",
     "!gptp_mii_w ? {16'(GPTP_INGRESS_LAT_MII_NS_P)", LAT + "from reset, before any publication"),
    # the shape following a published link-down's speed field (0) instead of holding the last link's
    ("shape-hold-removed", DATAPATH, RULE, RULE.replace("    else if (speed_sync == 2'd2)", "    else"),
     LAT + "100 Mb/s published down: its MII shape held"),
    # the shape taken from the wrong speed
    ("shape-inverted", DATAPATH, RULE, RULE.replace("<= 1'b1", "<= 1'bx").replace("<= 1'b0", "<= 1'b1")
     .replace("<= 1'bx", "<= 1'b0"), LAT + "1000 Mb/s published up"),
    # the shape never following the published speed (R978-1's probe)
    ("shape-never-follows-the-speed", DATAPATH, RULE, RULE.replace("<= 1'b1", "<= 1'b0"),
     LAT + "100 Mb/s published up"),
    # the rule before the fix: the speed sampled while the link bit is up, through two separate synchronisers
    ("shape-sampled-with-the-link", DATAPATH, RULE, "    else if (i_link_up) gptp_mii_r <= (speed_sync != 2'd2);\n",
     LAT + "1000 Mb/s down, its speed field a cycle before its link"),
    # the shadow removing the GMII ingress latency at every speed (R977-1's probe)
    ("shadow-ingress-unswitched", SHADOW,
     "phc_ns_i - ((MII_SWITCH_P && mii_i) ? 64'(INGRESS_LAT_MII_NS_P) : 64'(INGRESS_LAT_NS_P));",
     "phc_ns_i - 64'(INGRESS_LAT_NS_P);", INGRESS + "100 Mb/s published up"),
    # the shadow never told the shape in force
    ("shadow-shape-tied-off", DATAPATH, "        .mii_i           (gptp_mii_w),",
     "        .mii_i           (1'b0),", INGRESS + "100 Mb/s published up"),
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
        build = subprocess.run(["make", "--no-print-directory", "-C", str(HERE), "build-linkreset-1x1"],
                               capture_output=True, text=True)
        if build.returncode:
            return False, f"the planted build failed (rc {build.returncode}): {build.stderr[-400:]}"
        word = subprocess.run([sys.executable, "-B", str(REPO / "sw/litex/mac_link_status.py"), "gmii", "1"],
                              capture_output=True, text=True, check=True).stdout.split()[1]
        run = subprocess.run([str(MODEL), "--word-reset", word, "--speed-switch", "1"], capture_output=True, text=True)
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
    changed = dirty([DATAPATH, SHADOW])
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
    head = subprocess.run(["make", "--no-print-directory", "-C", str(HERE), "speedswitch"], capture_output=True,
                          text=True)
    print(f"speedswitch at the restored head: rc {head.returncode}")
    print(f"speedswitch plants: {caught} of {len(CONTROLS)} caught")
    return 0 if caught == len(CONTROLS) and head.returncode == 0 and not dirty([DATAPATH, SHADOW]) else 1


if __name__ == "__main__":
    sys.exit(main())
