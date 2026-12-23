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

How it works. Four kinds of evidence, each given as a parent file and a
candidate file. A partial or failed run is refused, never compared, because
two truncated files compare equal:

  --ledger  the output of tb/verilator/ctrl_split_boot/plat_ledger.py: every
            `POINT <name>: rom .. B, sram .. B, .. RAMB36 (..), ctrl_plat .. B`
            line must be equal. Each run must hold every point plat_ledger.py
            builds, once, each PASS, and its closing PASS line;
  --plans   the file `--write-plans OUT` writes from a plat_ledger.py build
            directory: each point's memory plan (banks, bytes, tiles) and the
            tiles and symbols its ledger entry allows. The ledger log names an
            entry but not its limit, so a widened entry shows only here;
  --util    a Vivado `report_utilization` file (syn/ooc/milan_datapath_ooc.tcl
            writes util_<tag>.rpt): the Used column of every table row,
            keyed by its section and name, must be equal. A row named twice,
            or a missing section, is refused. A difference in a block RAM or
            DSP row is reported as a VETO;
  --yosys   a Yosys `stat -json` file: the design's cell count and its count
            of every primitive cell type must be equal. Instances of
            submodules are left out of the by-type list, since a move adds
            one, and the primitive counts must add up to the total.

Usage:

    python3 tb/verilator/ctrl_split_boot/plat_ledger.py --build-dir ../parent/ledger > ../parent/ledger.log
    python3 scripts/compare_counts.py --write-plans ../parent/ledger > ../parent/plans.json
    python3 scripts/compare_counts.py --ledger ../parent/ledger.log ../candidate/ledger.log \\
        --plans ../parent/plans.json ../candidate/plans.json \\
        --util ../parent/util_8x8.rpt ../candidate/util_8x8.rpt --yosys ../parent/stat.json ../candidate/stat.json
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

from proof_selftest import Arms  # noqa: E402

#: plat_ledger.py's report line for one point.
POINT = re.compile(r"^POINT (\S+): rom ([\d,]+) B, sram ([\d,]+) B, ([\d.]+) RAMB36 \(([^)]*)\), "
                   r"ctrl_plat (\S+) B: (PASS|FAIL)$", re.M)
#: plat_ledger.py's last line when every point passed.
LEDGER_PASS = re.compile(r"^plat_ledger: PASS \(0 finding\(s\)\)$", re.M)
#: A numbered section title of a Vivado utilization report, such as `1. Slice Logic` or `3.1 Summary`.
SECTION = re.compile(r"^(\d+(?:\.\d+)*\.?)\s+(\S.*)$")
#: A Used cell: a whole count, or a block RAM tile count with its half.
NUMBER = re.compile(r"\d+(?:\.\d+)?")
#: Rows whose difference is a veto: memories and DSPs.
VETO = re.compile(r"RAMB|Block RAM|DSP|FIFO", re.I)
#: The sections every utilization report must hold, each with at least one counted row.
REQUIRED_SECTIONS = ("Slice Logic", "Memory", "DSP", "Primitives")
#: Where plat_ledger.py lives, whose POINTS every ledger log and plan file must cover.
LEDGER_DIR = Path(__file__).resolve().parent.parent / "tb" / "verilator" / "ctrl_split_boot"


class Unreadable(Exception):
    """A file that holds no count of the kind asked for, or not the whole of one."""


#: The fields of a POINT line, in its order.
POINT_FIELDS = ("rom bytes", "sram bytes", "RAMB36", "ledger entry", "ctrl_plat bytes", "verdict")


def _plat_ledger() -> object:
    """tb/verilator/ctrl_split_boot/plat_ledger.py, imported from this checkout."""
    sys.path.insert(0, str(LEDGER_DIR))
    import plat_ledger
    return plat_ledger


def expected_points() -> list[str]:
    """The name of every point plat_ledger.py builds."""
    ledger = _plat_ledger()
    return [ledger.name(point) for point in ledger.POINTS]


def _require_points(found: list[str], source: str) -> None:
    """Refuse evidence that names a point twice or leaves one out: a partial run compares equal to another."""
    twice = sorted({name for name in found if found.count(name) > 1})
    missing = [name for name in expected_points() if name not in found]
    if twice or missing:
        raise Unreadable(f"{source}: " + "; ".join([f"point {name} twice" for name in twice]
                                                   + [f"no point {name}" for name in missing]))


def ledger_points(text: str, source: str) -> dict[str, str]:
    """`<point> <field>` to its value, for every field of every POINT line of a plat_ledger.py log.

    Only a whole, passing run is evidence: every point once, each PASS, no
    FINDING line and the closing PASS line."""
    matches = list(POINT.finditer(text))
    if not matches:
        raise Unreadable(f"{source}: no POINT line of plat_ledger.py")
    _require_points([m.group(1) for m in matches], source)
    if "FINDING:" in text or not LEDGER_PASS.search(text) or any(m.group(7) != "PASS" for m in matches):
        raise Unreadable(f"{source}: plat_ledger.py did not pass; a failed run is not evidence")
    return {f"{m.group(1)} {name}": value for m in matches for name, value in zip(POINT_FIELDS, m.groups()[1:])}


def _flatten(value: object, prefix: str, into: dict[str, str]) -> None:
    """Every leaf of a JSON value, by its dotted path."""
    if isinstance(value, dict):
        for key, inner in value.items():
            _flatten(inner, f"{prefix}.{key}" if prefix else str(key), into)
    elif isinstance(value, list):
        for index, inner in enumerate(value):
            _flatten(inner, f"{prefix}[{index}]", into)
    else:
        into[prefix] = json.dumps(value)


def plan_entries(text: str, source: str) -> dict[str, str]:
    """Every value of a `--write-plans` file, by its dotted path; every point must be there."""
    try:
        points = json.loads(text)["points"]
    except (ValueError, KeyError, TypeError) as error:
        raise Unreadable(f"{source}: not a --write-plans file ({error})") from error
    _require_points(list(points), source)
    entries: dict[str, str] = {}
    _flatten(points, "", entries)
    return entries


def write_plans(out: Path) -> dict[str, object]:
    """Each point's memory plan as this checkout's ctrl_memory.py makes it, from a plat_ledger.py build.

    The ledger log names a point's override but not its limit, and prints no
    bank; this file holds the plan's banks and tiles, the override's tiles and
    symbols, and the image's ctrl_plat size, so a widened allowance shows."""
    ledger = _plat_ledger()
    memory = ledger.ctrl_memory
    points = {}
    for point in ledger.POINTS:
        elf = out / ledger.name(point) / "ctrl_app.elf"
        if not elf.is_file():
            raise Unreadable(f"{out}: point {ledger.name(point)} has no image")
        image = memory.read_elf(elf)
        try:
            plan = memory.plan(image, ledgered=point.override)
        except memory.Refusal as error:
            raise Unreadable(f"{out}: point {ledger.name(point)}: its plan is refused ({error})") from error
        held = memory.LEDGERED.get(point.override) if point.override else None
        points[ledger.name(point)] = {
            "plan": plan.summary(), "ctrl_plat": image.symbols.get("ctrl_plat", (0, None))[1],
            "override": None if held is None else {"name": point.override, "tiles": held.tiles,
                                                   "symbols": [list(s) for s in held.symbols]}}
    return {"points": points}


def _used_column(cells: list[str]) -> int | None:
    """The index of a table header's Used column, or None when the table has none."""
    return cells.index("Used") if "Used" in cells else None


def utilization_rows(text: str, source: str) -> dict[str, str]:
    """`<section> / <site type>` to its Used count, for every row of every table with a Used column.

    Counts are kept as written: a block RAM tile count can be a half (121.5).
    A table without a Used column (the register summary) is not a count. A row
    named twice in one section is refused, and so is a report missing a section
    every comparison needs."""
    rows: dict[str, str] = {}
    section, used = "", None
    for line in text.splitlines():
        title = SECTION.match(line)
        if title:
            section, used = title.group(2).strip(), None
            continue
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if _used_column(cells) is not None:
            used = _used_column(cells)
        elif used is not None and len(cells) > used and NUMBER.fullmatch(cells[used]):
            key = f"{section} / {cells[0]}"
            if key in rows:
                raise Unreadable(f"{source}: row {key} twice")
            rows[key] = cells[used]
    missing = [name for name in REQUIRED_SECTIONS if not any(key.startswith(name + " / ") for key in rows)]
    if missing:
        raise Unreadable(f"{source}: no counted row in section(s) {', '.join(missing)}")
    return rows


def yosys_cells(text: str, source: str) -> dict[str, int]:
    """The design's cell count and its count of every primitive cell type, from Yosys `stat -json`.

    The design section counts the cells of the whole hierarchy, but its
    by-type list also counts each instance of a submodule, which a move adds.
    Those are left out, and the primitive counts must add up to the total."""
    try:
        report = json.loads(text)
        design, modules = report["design"], {name.lstrip("\\") for name in report["modules"]}
        total, by_type = design["num_cells"], design["num_cells_by_type"]
    except (ValueError, KeyError, TypeError) as error:
        raise Unreadable(f"{source}: not a Yosys stat -json report ({error})") from error
    primitives = {kind: n for kind, n in by_type.items() if kind.lstrip("\\") not in modules}
    if not isinstance(total, int) or not all(isinstance(n, int) for n in primitives.values()):
        raise Unreadable(f"{source}: a cell count is not a whole number")
    if sum(primitives.values()) != total:
        raise Unreadable(f"{source}: the cell types add up to {sum(primitives.values())}, not {total}")
    return {"cells": total, **{f"cells {kind}": n for kind, n in primitives.items()}}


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
KINDS = {"ledger": (ledger_points, None), "plans": (plan_entries, None), "util": (utilization_rows, VETO),
         "yosys": (yosys_cells, VETO)}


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
    parser.add_argument("--write-plans", type=Path, metavar="OUT",
                        help="print every point's plan from a plat_ledger.py build directory, as JSON")
    parser.add_argument("--selftest", action="store_true", help="run the planted-defect self-test")
    parser.add_argument("--require-tools", action="store_true", help="accepted for the kit's runner; no tool needed")
    args = parser.parse_args()
    if args.selftest:
        return selftest(args.require_tools)
    if args.write_plans:
        try:
            print(json.dumps(write_plans(args.write_plans), indent=1, sort_keys=True))
        except Unreadable as error:
            print(f"REFUSED: {error}", file=sys.stderr)
            return 2
        return 0
    pairs = [(kind, parent, candidate) for kind in KINDS for parent, candidate in getattr(args, kind)]
    if not pairs:
        parser.error("give at least one --ledger, --util or --yosys pair")
    return run(pairs)


LEDGER = """POINT 1x1-if1: rom 47,104 B, sram 20,480 B, 47 RAMB36 (the 56-RAMB36 budget), ctrl_plat 3072 B: PASS
POINT 1x1-if2: rom 48,128 B, sram 22,528 B, 48 RAMB36 (the 56-RAMB36 budget), ctrl_plat 3136 B: PASS
POINT 8x8-if1: rom 148,800 B, sram 59,392 B, 61.5 RAMB36 (platform-8x8-one-interface), ctrl_plat 6080 B: PASS
POINT 8x8-if2: rom 149,312 B, sram 61,440 B, 65.5 RAMB36 (platform-8x8-two-interfaces), ctrl_plat 6144 B: PASS
plat_ledger: PASS (0 finding(s))
"""
UTIL = """1. Slice Logic
--------------
+-------------------------+-------+-------+------------+-----------+-------+
|        Site Type        |  Used | Fixed | Prohibited | Available | Util% |
+-------------------------+-------+-------+------------+-----------+-------+
| Slice LUTs*             | 57512 |     0 |          0 |     63400 | 90.71 |
|   LUT as Logic          | 54000 |     0 |          0 |     63400 | 85.17 |
| Slice Registers         | 60000 |     0 |          0 |    126800 | 47.32 |
1.1 Summary of Registers by Type
+-------+--------------+-------------+--------------+
| Total | Clock Enable | Synchronous | Asynchronous |
+-------+--------------+-------------+--------------+
| 0     |            _ |           - |            - |
2. Memory
+-------------------+------+-------+------------+-----------+-------+
|     Site Type     | Used | Fixed | Prohibited | Available | Util% |
+-------------------+------+-------+------------+-----------+-------+
| Block RAM Tile    | 121.5 |    0 |          0 |       135 | 90.00 |
|   RAMB36/FIFO*    |  113 |     0 |          0 |       135 | 83.70 |
|   RAMB18          |   17 |     0 |          0 |       270 |  6.30 |
3. DSP
+----------------+------+-------+------------+-----------+-------+
|    Site Type   | Used | Fixed | Prohibited | Available | Util% |
+----------------+------+-------+------------+-----------+-------+
| DSPs           |    9 |     0 |          0 |       240 |  3.75 |
7. Primitives
+----------+-------+---------------------+
| Ref Name |  Used | Functional Category |
+----------+-------+---------------------+
| CARRY4   |  1234 |          CarryLogic |
| DSP48E1  |     9 |    Block Arithmetic |
"""
#: A design with its adder inline, and the same design with the adder moved into a child `add`.
STAT = '{"design": {"num_cells": 10, "num_cells_by_type": {"$_AND_": 4, "$_DFF_P_": 6}}, "modules": {"\\\\top": {}}}'
STAT_MOVED = ('{"design": {"num_cells": 10, "num_cells_by_type": {"$_AND_": 4, "$_DFF_P_": 6, "add": 1}}, '
              '"modules": {"\\\\top": {}, "\\\\add": {}}}')
PLANS = {"points": {name: {"plan": {"rom": {"banks": [65536, 65536], "bytes": 120000}, "tiles": 61.5},
                           "ctrl_plat": 6144, "override": {"name": "platform", "tiles": 66.0, "symbols": []}}
                    for name in ("1x1-if1", "1x1-if2", "8x8-if1", "8x8-if2")}}


def _refused(reader: object, text: str) -> bool:
    """True when `reader` refuses `text` as evidence."""
    try:
        reader(text, "planted")
    except Unreadable:
        return True
    return False


def _ledger_arms(arms: Arms) -> None:
    """A ledger log is whole and passing evidence, and one RAMB36 half within an entry is still a difference."""
    grown = LEDGER.replace("65.5 RAMB36", "66.0 RAMB36")
    found = differences(ledger_points(LEDGER, "p"), ledger_points(grown, "c"))
    arms.check("65.5 to 66.0 RAMB36 is a difference although the entry allows 66.0",
               len(found) == 1 and found[0].startswith("8x8-if2"), str(found))
    only_first = "\n".join(LEDGER.splitlines()[:1] + LEDGER.splitlines()[-1:]) + "\n"
    failed = LEDGER.replace("6144 B: PASS", "6144 B: FAIL").replace("PASS (0", "FAIL (1")
    twice = LEDGER.replace("POINT 1x1-if2", "POINT 1x1-if1")
    for name, text in (("a log of one point only (equal truncations compare equal)", only_first),
                       ("a failed run", failed), ("a point twice", twice),
                       ("a FINDING line", LEDGER + "FINDING: TILES 8x8-if2: 66.5 RAMB36 past the 66\n")):
        arms.check(f"ledger: {name} is refused", _refused(ledger_points, text))
    widened = json.loads(json.dumps(PLANS))
    widened["points"]["8x8-if2"]["override"]["tiles"] = 66.5
    found = differences(plan_entries(json.dumps(PLANS), "p"), plan_entries(json.dumps(widened), "c"))
    arms.check("plans: a widened override at the same usage is a difference",
               len(found) == 1 and "8x8-if2.override.tiles" in found[0], str(found))
    rebanked = json.loads(json.dumps(PLANS))
    rebanked["points"]["1x1-if1"]["plan"]["rom"]["banks"] = [131072]
    found = differences(plan_entries(json.dumps(PLANS), "p"), plan_entries(json.dumps(rebanked), "c"))
    arms.check("plans: the same bytes in other banks is a difference", any("banks" in f for f in found), str(found))
    partial = {"points": {"1x1-if1": PLANS["points"]["1x1-if1"]}}
    arms.check("plans: a file without every point is refused", _refused(plan_entries, json.dumps(partial)))


def _util_arms(arms: Arms) -> None:
    """Every Used count is compared, memories and DSPs as vetoes; a partial report is refused."""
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
    repeated = UTIL.replace("| CARRY4   |  1234 |          CarryLogic |\n",
                            "| CARRY4   |  1234 |          CarryLogic |\n| CARRY4   |  1233 |          CarryLogic |\n")
    arms.check("util: a row named twice in a section is refused", _refused(utilization_rows, repeated))
    truncated = UTIL.split("3. DSP")[0]
    arms.check("util: a report cut before its DSP section is refused", _refused(utilization_rows, truncated))


def _yosys_arms(arms: Arms) -> None:
    """Primitive counts are compared across a hierarchy change; a substitution at the same total is not equal."""
    arms.check("yosys: an adder moved into a child is equal (the instance is not a primitive)",
               not differences(yosys_cells(STAT, "p"), yosys_cells(STAT_MOVED, "c")))
    swapped = STAT.replace('"$_AND_": 4, "$_DFF_P_": 6', '"$_AND_": 3, "$_OR_": 1, "$_DFF_P_": 6')
    found = differences(yosys_cells(STAT, "p"), yosys_cells(swapped, "c"), VETO)
    arms.check("yosys: one AND swapped for an OR at the same total is named", any("$_AND_" in f for f in found)
               and any("$_OR_" in f for f in found), str(found))
    arms.check("yosys: cell types that do not add up to the total are refused",
               _refused(yosys_cells, STAT.replace('"num_cells": 10', '"num_cells": 11')))
    arms.check("yosys: a report without its type list is refused",
               _refused(yosys_cells, '{"design": {"num_cells": 10}}'))


def selftest(require_tools: bool = False) -> int:
    """Equal inputs pass; every planted change is named, memories and DSPs as vetoes; partial evidence is refused."""
    arms = Arms("compare_counts", require_tools)
    arms.check("equal ledgers, plans, reports and stats have no difference",
               not differences(ledger_points(LEDGER, "p"), ledger_points(LEDGER, "c"))
               and not differences(plan_entries(json.dumps(PLANS), "p"), plan_entries(json.dumps(PLANS), "c"))
               and not differences(utilization_rows(UTIL, "p"), utilization_rows(UTIL, "c"))
               and not differences(yosys_cells(STAT, "p"), yosys_cells(STAT, "c")))
    _ledger_arms(arms)
    _util_arms(arms)
    _yosys_arms(arms)
    for reader, text in ((ledger_points, "no points here"), (utilization_rows, "no table"), (yosys_cells, "{}")):
        arms.check(f"{reader.__name__} refuses a file with no count", _refused(reader, text))
    return arms.report()


if __name__ == "__main__":
    sys.exit(main())
