#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The divisions and ticks that KL_mmcm_drp_servo must refuse at elaboration, and their neighbours it must take (#1192).

usage: refusals.py <the servo's sources>...
"""
from __future__ import annotations

import os
import subprocess
import sys

#: name, division, tick in audio cycles, limit of a DRP wait in clocks, the refusal's words or None when it must pass
CASES = (
    ("division 1", 1, 24576, 1024, "is outside 2..126"),
    ("division 2", 2, 24576, 1024, None),
    ("division 126", 126, 24576, 1024, None),
    ("division 127", 127, 24576, 1024, "is outside 2..126"),
    ("tick of 202", 44, 202, 1024, "less than half a phase step"),
    ("tick of 203", 44, 203, 1024, None),
    ("tick of 1742884", 44, 1_742_884, 1024, None),
    ("tick of 1742885", 44, 1_742_885, 1024, "overflows the 32 bits"),
    ("DRP wait of 15", 43, 24576, 15, "is below 16"),
    ("DRP wait of 16", 43, 24576, 16, None),
)


def verdict(sources: list[str], division: int, tick: int, wait: int, refusal: str | None) -> str | None:
    """What is wrong with the servo's answer to one case, or None."""
    run = subprocess.run(
        [os.environ.get("VERILATOR", "verilator"), "--lint-only", "-Wno-lint", "-Wno-style", "--top-module",
         "KL_mmcm_drp_servo", f"-GCLKOUT0_DIV_P={division}", f"-GTICK_CYC_P={tick}",
         f"-GDRP_TOUT_CYC_P={wait}", *sources],
        capture_output=True, text=True, check=False)
    if refusal is None:
        return f"refused:\n{run.stderr[-800:]}" if run.returncode else None
    if run.returncode == 0:
        return "accepted"
    return None if refusal in run.stderr else f"refused without '{refusal}':\n{run.stderr[-800:]}"


def main() -> int:
    """Elaborate every case and print one line for each."""
    failures = 0
    for name, division, tick, wait, refusal in CASES:
        wrong = verdict(sys.argv[1:], division, tick, wait, refusal)
        failures += wrong is not None
        wanted = f"refused, '{refusal}'" if refusal else "accepted"
        print(f"  [{'FAIL' if wrong else ' ok '}] [R] {name}: want {wanted}{', got ' + wrong if wrong else ''}")
    print(f"KL_mmcm_drp_servo refusals: {len(CASES)} checks, {failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
