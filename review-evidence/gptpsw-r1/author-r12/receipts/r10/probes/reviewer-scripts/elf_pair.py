#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Reviewer probe: link a few CPU-budget harness images from one tree and print each ctrl_app.elf's sha256.

Usage: python3 -B elf_pair.py <tree> <out-dir>

Run once per tree (an exported copy of each head) with an interpreter that has the RV32 runtime's pythondata
packages, then compare the lines. The cases are the gPTP images, which alone compile THE ADMISSION, gptp.c and
gptp_mbx.c (the files round 9 touched), at the three harness points, and one plain image as a control.
"""
import hashlib
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

tree, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
sys.path.insert(0, str(tree / "tb/verilator/ctrl_service_budget"))
import build as builder  # noqa: E402
import run  # noqa: E402

assert builder.ROOT == tree, (builder.ROOT, tree)
CASES = [("1x1", True), ("8x8-1if", True), ("8x8", True), ("8x8-1if", False)]


def one(case: tuple) -> str:
    point, gptp = case
    shape, n_if = run.POINTS[point]
    where = out / f"{point}-{'gptp' if gptp else 'plain'}"
    elf = builder.firmware(where, shape, n_if, "none", "none", builder.ImageArgs(None, gptp))
    return f"{point} none gptp={int(gptp)} {hashlib.sha256(elf.read_bytes()).hexdigest()}"


with ThreadPoolExecutor(4) as pool:
    for line in pool.map(one, CASES):
        print(line, flush=True)
