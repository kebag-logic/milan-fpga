#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Compare a candidate's resource counts and firmware memory plans with a fresh run of its parent, exactly.

Why this exists. A pull request that only moves RTL must cost exactly what its
parent costs. The existing gates compare against limits, and a limit hides a
real change: the 8x8 two-interface firmware image plans 65.5 RAMB36 against
an entry of 66.0, so a move that took it to 66.0 would pass the ledger
(sw/litex/ctrl_memory.py) and still be a regression. Likewise one more RAMB36,
RAMB18 or DSP is always material (docs/design/AREA_BUDGET.md). This tool
compares the candidate with its parent, run fresh in the same session, and
accepts only equality.

How it works. Three kinds of evidence, each given as a parent file and a
candidate file:

  --ledger  the output of tb/verilator/ctrl_split_boot/plat_ledger.py: every
            `POINT <name>: rom .. B, sram .. B, .. RAMB36 (..), ctrl_plat .. B`
            line must be equal, point by point, and both runs must hold the
            same points;
  --util    a Vivado `report_utilization` file (syn/ooc/milan_datapath_ooc.tcl
            writes util_<tag>.rpt): the Used column of every table row,
            keyed by its section and name, must be equal. A difference in a
            block RAM or DSP row is reported as a VETO;
  --yosys   a Yosys `stat -json` file: the design's cell count and its count
            of every cell type must be equal.

Usage:

    python3 scripts/compare_counts.py --ledger parent/ledger.log candidate/ledger.log \\
        --util parent/util_8x8.rpt candidate/util_8x8.rpt --yosys parent/stat.json candidate/stat.json
    python3 scripts/compare_counts.py --selftest

Exit 0 = every pair equal; 1 = a difference; 2 = a file is unreadable or holds
no count, which would make any comparison pass.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

#: plat_ledger.py's report line for one point.
POINT = re.compile(r"^POINT (\S+): rom ([\d,]+) B, sram ([\d,]+) B, ([\d.]+) RAMB36 \(([^)]*)\), "
                   r"ctrl_plat (\S+) B: (PASS|FAIL)$", re.M)
#: A numbered section title of a Vivado utilization report, such as `1. Slice Logic` or `3.1 Summary`.
SECTION = re.compile(r"^(\d+(?:\.\d+)*\.?)\s+(\S.*)$")
#: A Used cell: a whole count, or a block RAM tile count with its half.
NUMBER = re.compile(r"\d+(?:\.\d+)?")
#: Rows whose difference is a veto: memories and DSPs.
VETO = re.compile(r"RAMB|Block RAM|DSP|FIFO", re.I)


class Unreadable(Exception):
    """A file that holds no count of the kind asked for."""


#: The fields of a POINT line, in its order.
POINT_FIELDS = ("rom bytes", "sram bytes", "RAMB36", "ledger entry", "ctrl_plat bytes", "verdict")


def ledger_points(text: str, source: str) -> dict[str, str]:
    """`<point> <field>` to its value, for every field of every POINT line of a plat_ledger.py log."""
    points = {f"{m.group(1)} {name}": value for m in POINT.finditer(text)
              for name, value in zip(POINT_FIELDS, m.groups()[1:])}
    if not points:
        raise Unreadable(f"{source}: no POINT line of plat_ledger.py")
    return points


def utilization_rows(text: str, source: str) -> dict[str, str]:
    """`<section> / <site type>` to its Used count, for every table row of a Vivado utilization report.

    Counts are kept as written: a block RAM tile count can be a half (121.5)."""
    rows: dict[str, str] = {}
    section = ""
    for line in text.splitlines():
        title = SECTION.match(line)
        if title:
            section = title.group(2).strip()
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")] if line.startswith("|") else []
        if len(cells) >= 2 and NUMBER.fullmatch(cells[1]):
            rows.setdefault(f"{section} / {cells[0]}", cells[1])
    if not rows:
        raise Unreadable(f"{source}: no utilization table row")
    return rows


def yosys_cells(text: str, source: str) -> dict[str, int]:
    """The design's total cell count and its count per cell type from Yosys `stat -json`."""
    try:
        design = json.loads(text)["design"]
        counts = {"cells": int(design["num_cells"])}
        counts.update({f"cells {kind}": int(n) for kind, n in design.get("num_cells_by_type", {}).items()})
    except (ValueError, KeyError, TypeError) as error:
        raise Unreadable(f"{source}: not a Yosys stat -json report ({error})") from error
    return counts


def differences(parent: dict, candidate: dict, veto: re.Pattern | None = None) -> list[str]:
    """One line per key whose value differs, or that only one side has."""
    found = []
    for key in sorted(set(parent) | set(candidate)):
        before, after = parent.get(key, "absent"), candidate.get(key, "absent")
        if before != after:
            mark = "VETO " if veto is not None and veto.search(key) else ""
            found.append(f"{mark}{key}: parent {before}, candidate {after}")
    return found


#: Each evidence kind: its reader, and the rows whose change is a veto.
KINDS = {"ledger": (ledger_points, None), "util": (utilization_rows, VETO), "yosys": (yosys_cells, VETO)}


def compare(kind: str, parent: Path, candidate: Path) -> list[str]:
    """The differences between one pair of files of one kind."""
    reader, veto = KINDS[kind]
    return differences(reader(parent.read_text(), str(parent)), reader(candidate.read_text(), str(candidate)), veto)


def run(pairs: list[tuple[str, Path, Path]]) -> int:
    """Compare every pair; print each one's verdict; exit status 0, 1 or 2."""
    worst = 0
    for kind, parent, candidate in pairs:
        try:
            found = compare(kind, parent, candidate)
        except (Unreadable, OSError) as error:
            print(f"REFUSED: {error}", file=sys.stderr)
            return 2
        print(f"{kind} {candidate}: " + ("equal to the parent" if not found else f"{len(found)} difference(s)"))
        for line in found:
            print(f"  {line}")
        worst = max(worst, 1 if found else 0)
    return worst


def main() -> int:
    """Parse the command line; compare or self-test."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    for kind in KINDS:
        parser.add_argument(f"--{kind}", nargs=2, action="append", default=[], type=Path,
                            metavar=("PARENT", "CANDIDATE"), help=f"a {kind} pair (repeatable)")
    parser.add_argument("--selftest", action="store_true", help="run the planted-defect self-test")
    parser.add_argument("--require-tools", action="store_true", help="accepted for the kit's runner; no tool needed")
    args = parser.parse_args()
    if args.selftest:
        return selftest(args.require_tools)
    pairs = [(kind, parent, candidate) for kind in KINDS for parent, candidate in getattr(args, kind)]
    if not pairs:
        parser.error("give at least one --ledger, --util or --yosys pair")
    return run(pairs)


LEDGER = """POINT 1x1-if1: rom 47,104 B, sram 20,480 B, 47 RAMB36 (the 56-RAMB36 budget), ctrl_plat 3072 B: PASS
POINT 8x8-if2: rom 149,312 B, sram 61,440 B, 65.5 RAMB36 (platform-8x8-two-interfaces), ctrl_plat 6144 B: PASS
"""
UTIL = """1. Slice Logic
--------------
+-------------------------+-------+-------+------------+-----------+-------+
|        Site Type        |  Used | Fixed | Prohibited | Available | Util% |
+-------------------------+-------+-------+------------+-----------+-------+
| Slice LUTs*             | 57512 |     0 |          0 |     63400 | 90.71 |
|   LUT as Logic          | 54000 |     0 |          0 |     63400 | 85.17 |
| Slice Registers         | 60000 |     0 |          0 |    126800 | 47.32 |
3. Memory
+-------------------+------+-------+------------+-----------+-------+
| Block RAM Tile    | 121.5 |    0 |          0 |       135 | 90.00 |
|   RAMB36/FIFO*    |  113 |     0 |          0 |       135 | 83.70 |
|   RAMB18          |   17 |     0 |          0 |       270 |  6.30 |
7. Primitives
+----------+-------+---------------------+
| Ref Name |  Used | Functional Category |
+----------+-------+---------------------+
| CARRY4   |  1234 |          CarryLogic |
| DSP48E1  |     9 |    Block Arithmetic |
"""
STAT = '{"design": {"num_cells": 10, "num_cells_by_type": {"$_AND_": 4, "$_DFF_P_": 6}}}'


def selftest(require_tools: bool = False) -> int:
    """Equal inputs pass; every planted one-unit change is named, and memories and DSPs as vetoes."""
    from proof_selftest import Arms
    arms = Arms("compare_counts", require_tools)
    arms.check("equal ledgers, reports and stats have no difference",
               not differences(ledger_points(LEDGER, "p"), ledger_points(LEDGER, "c"))
               and not differences(utilization_rows(UTIL, "p"), utilization_rows(UTIL, "c"))
               and not differences(yosys_cells(STAT, "p"), yosys_cells(STAT, "c")))
    grown = LEDGER.replace("65.5 RAMB36", "66.0 RAMB36")
    found = differences(ledger_points(LEDGER, "p"), ledger_points(grown, "c"))
    arms.check("65.5 to 66.0 RAMB36 is a difference although the entry allows 66.0",
               len(found) == 1 and found[0].startswith("8x8-if2"), str(found))
    dropped = differences(ledger_points(LEDGER, "p"), ledger_points(LEDGER.splitlines()[0], "c"))
    arms.check("a point missing from the candidate is a difference", any("absent" in f for f in dropped), str(dropped))
    tiles = differences(utilization_rows(UTIL, "p"), utilization_rows(UTIL.replace("121.5 ", "122.0 "), "c"), VETO)
    arms.check("half a block RAM tile more is a VETO", len(tiles) == 1 and tiles[0].startswith("VETO"), str(tiles))
    cases = (("Slice LUTs*             | 57512", "Slice LUTs*             | 57513", "Slice LUTs", False),
             ("CARRY4   |  1234", "CARRY4   |  1233", "CARRY4", False),
             ("RAMB18          |   17", "RAMB18          |   18", "RAMB18", True),
             ("DSP48E1  |     9", "DSP48E1  |    10", "DSP48E1", True))
    for old, new, name, veto in cases:
        found = differences(utilization_rows(UTIL, "p"), utilization_rows(UTIL.replace(old, new), "c"), VETO)
        ok = len(found) == 1 and name in found[0] and found[0].startswith("VETO") == veto
        arms.check(f"one more or less {name} is named{' as a VETO' if veto else ''}", ok, str(found))
    found = differences(yosys_cells(STAT, "p"), yosys_cells(STAT.replace('"$_AND_": 4', '"$_AND_": 5'), "c"), VETO)
    arms.check("one more Yosys cell of a type is named", any("$_AND_" in f for f in found), str(found))
    for reader, text in ((ledger_points, "no points here"), (utilization_rows, "no table"), (yosys_cells, "{}")):
        try:
            reader(text, "empty")
            arms.check(f"{reader.__name__} refuses a file with no count", False, "accepted")
        except Unreadable:
            arms.check(f"{reader.__name__} refuses a file with no count", True)
    return arms.report()


if __name__ == "__main__":
    sys.exit(main())
