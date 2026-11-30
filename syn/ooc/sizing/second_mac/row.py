#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""One measure.sh row from a `stat -json` record, in syn/yosys/ooc.sh's columns and LUTRAM weights.

    row.py TOP MODE STAT_JSON

The flat record's whole-design cells, or the hierarchy-preserving record's roll-up under `design`: the same
taxonomy either way. Exit 1 on a record with no cells, or on a distributed-RAM cell ooc.sh could not price.
"""
from __future__ import annotations

import json
import re
import sys

#: UG474 SLICEM occupancy, ooc.sh's lram_luts table
LUTRAM = {**dict.fromkeys(("RAM256X1D", "RAM512X1S", "RAM32X8S", "RAM64X8SW", "RAM32X16DR8"), 8),
          **dict.fromkeys(("RAM32M", "RAM64M", "RAM128X1D", "RAM32M16", "RAM64M8", "RAM256X1S", "RAM32X4S"), 4),
          **dict.fromkeys(("RAM32X1D", "RAM32X1D_1", "RAM64X1D", "RAM64X1D_1", "RAM128X1S", "RAM128X1S_1",
                           "RAM32X2S", "RAM64X2S"), 2),
          **dict.fromkeys(("RAM32X1S", "RAM32X1S_1", "RAM64X1S", "RAM64X1S_1"), 1)}


def main() -> int:
    """Print the row; 1 when it cannot be a measurement."""
    top, mode, path = sys.argv[1:4]
    with open(path, encoding="utf-8") as f:
        rec = json.load(f)
    cells = rec["design"]["num_cells_by_type"]
    lut = sum(n for t, n in cells.items() if re.fullmatch(r"LUT[1-6]", t))
    ff = sum(n for t, n in cells.items() if re.fullmatch(r"FD[CPRS]E?", t))
    c4 = cells.get("CARRY4", 0)
    dsp = cells.get("DSP48E1", 0)
    bram = cells.get("RAMB36E1", 0) + cells.get("RAMB18E1", 0) / 2
    lram = 0
    for t, n in cells.items():
        if re.fullmatch(r"RAM[0-9].*", t) and t not in ("RAMB36E1", "RAMB18E1"):
            if t not in LUTRAM:
                print(f"{top} {mode}: distributed-RAM cell {t} carries no LUT6 cost here")
                return 1
            lram += n * LUTRAM[t]
    if lut + ff + c4 + dsp + bram + lram == 0:
        print(f"{top} {mode}: zero xc7 cells (unmapped or empty)")
        return 1
    print(f"{top:<20} {mode:<5} {lut:6d} {lram:6d} {lut + lram:6d} {ff:6d} {c4:6d} {dsp:6d} {bram:6g}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
