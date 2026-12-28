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

#: A byte count as plat_ledger.py prints it, with thousands separators.
BYTES = r"\d{1,3}(?:,\d{3})*"
#: plat_ledger.py's report line for one point.
POINT = re.compile(rf"POINT (\S+): rom ({BYTES}) B, sram ({BYTES}) B, (\d+(?:\.\d+)?) RAMB36 \(([^)]*)\), "
                   r"ctrl_plat (\d+) B: (PASS|FAIL)")
#: plat_ledger.py's last line when every point passed; nothing may follow it.
LEDGER_PASS = "plat_ledger: PASS (0 finding(s))"
#: The other lines plat_ledger.py prints on a passing run: each build step, each point's room, which its
#: byte counts give, and its controls.
LEDGER_OTHER = re.compile(r"COMMAND \S.*|ROOM \S+: rom [\d,]+ B, sram [\d,]+ B before another granule, "
                          r"-?[\d.]+ of [\d.]+ RAMB36 spare|"
                          r"CONTROL \S.*: as required .*|plat_ledger controls: (\d+) of \1 as required")
#: A numbered section title of a Vivado utilization report, such as `1. Slice Logic` or `3.1 Summary`.
SECTION = re.compile(r"^(\d+(?:\.\d+)*\.?)\s+(\S.*)$")
#: A Used cell: a whole count, or a block RAM tile count with its half.
NUMBER = re.compile(r"\d+(?:\.\d+)?")
#: Rows whose difference is a veto: memories and DSPs.
VETO = re.compile(r"RAMB|Block RAM|DSP|FIFO", re.I)
#: The rows every utilization report must hold, by section (a trailing `*` of the name ignored).
REQUIRED_ROWS = {"Slice Logic": ("Slice LUTs", "Slice Registers"),
                 "Memory": ("Block RAM Tile", "RAMB36/FIFO", "RAMB18"),
                 "DSP": ("DSPs",)}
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
    return list(expected_overrides())


def expected_overrides() -> dict[str, str | None]:
    """Every point plat_ledger.py builds, with the ledger override it plans under, or None."""
    ledger = _plat_ledger()
    return {ledger.name(point): point.override for point in ledger.POINTS}


def _require_points(found: list[str], source: str) -> None:
    """Refuse evidence that names a point twice, leaves one out or adds one: a partial run compares equal to another."""
    expected = expected_points()
    twice = sorted({name for name in found if found.count(name) > 1})
    missing = [name for name in expected if name not in found]
    extra = sorted({name for name in found if name not in expected})
    if twice or missing or extra:
        problems = ([f"point {name} twice" for name in twice] + [f"no point {name}" for name in missing]
                    + [f"point {name} is not one plat_ledger.py builds" for name in extra])
        raise Unreadable(f"{source}: " + "; ".join(problems))


def ledger_points(text: str, source: str) -> dict[str, str]:
    """`<point> <field>` to its value, for every field of every POINT line of a plat_ledger.py log.

    Only a whole, passing run is evidence. Every line must be one plat_ledger.py
    prints on such a run: a build step, a passed control, a POINT line marked
    PASS, and last, alone, the closing PASS line. A FINDING, a FAIL summary, a
    malformed POINT line or any other text refuses the log."""
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines or lines[-1] != LEDGER_PASS:
        raise Unreadable(f"{source}: the last line is not {LEDGER_PASS!r}; a failed or cut run is not evidence")
    points = []
    for number, line in enumerate(lines[:-1], 1):
        match = POINT.fullmatch(line)
        if match and match.group(7) == "PASS":
            points.append(match)
        elif not LEDGER_OTHER.fullmatch(line):
            raise Unreadable(f"{source}: line {number} is not a line of a passing plat_ledger.py run: {line}")
    if not points:
        raise Unreadable(f"{source}: no POINT line of plat_ledger.py")
    _require_points([m.group(1) for m in points], source)
    return {f"{m.group(1)} {name}": value for m in points for name, value in zip(POINT_FIELDS, m.groups()[1:])}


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


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """A JSON object, refused when it names a key twice: the reader would keep only the last."""
    keys = [key for key, _ in pairs]
    twice = sorted({key for key in keys if keys.count(key) > 1})
    if twice:
        raise ValueError(f"key(s) {', '.join(twice)} twice in one object")
    return dict(pairs)


def _count(value: object, positive: bool = True) -> bool:
    """A whole or fractional count (never a boolean), above zero when `positive`."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    return value > 0 or not positive and value == 0


def _whole(value: object, positive: bool = True) -> bool:
    """A whole count (never a boolean), above zero when `positive`."""
    return isinstance(value, int) and _count(value, positive)


def _region_problems(region: object, where: str) -> list[str]:
    """What is wrong with one region of a plan: its bytes, banks and block RAM counts."""
    if not isinstance(region, dict) or set(region) != {"bytes", "banks", "RAMB36", "RAMB18"}:
        return [f"{where} is not {{bytes, banks, RAMB36, RAMB18}}"]
    problems = [] if _whole(region["bytes"]) else [f"{where}.bytes is not a byte count"]
    banks = region["banks"]
    if not isinstance(banks, list) or not banks or not all(_whole(bank) for bank in banks):
        problems.append(f"{where}.banks is not a list of bank sizes")
    problems += [f"{where}.{key} is not a count" for key in ("RAMB36", "RAMB18") if not _whole(region[key], False)]
    return problems


def _override_problems(override: object, expected: str | None, where: str) -> list[str]:
    """What is wrong with a point's override: absent when the point takes none, else its name, tiles and symbols."""
    if expected is None:
        return [] if override is None else [f"{where} is set, but plat_ledger.py builds this point without one"]
    if not isinstance(override, dict) or set(override) != {"name", "tiles", "symbols"}:
        return [f"{where} is not {{name, tiles, symbols}}"]
    symbols = override["symbols"]
    problems = [] if override["name"] == expected else [f"{where}.name is not {expected}"]
    problems += [] if _count(override["tiles"]) else [f"{where}.tiles is not a tile count"]
    if not isinstance(symbols, list) or not symbols or not all(
            isinstance(pair, list) and len(pair) == 2 and isinstance(pair[0], str) and _whole(pair[1])
            for pair in symbols):
        problems.append(f"{where}.symbols is not a list of [symbol, size]")
    return problems


def _point_problems(name: str, entry: object, expected: str | None) -> list[str]:
    """What is wrong with one point of a `--write-plans` file, against the schema write_plans() produces."""
    if not isinstance(entry, dict) or set(entry) != {"plan", "ctrl_plat", "override"}:
        return [f"{name} is not {{plan, ctrl_plat, override}}"]
    plan, override = entry["plan"], entry["override"]
    keys = {"rom", "sram", "tiles", "budget_tiles"} | ({"ledgered", "ledgered_tiles"} if expected else set())
    if not isinstance(plan, dict) or set(plan) != keys:
        return [f"{name}.plan is not {{{', '.join(sorted(keys))}}}"]
    # the size fixture's image holds no ctrl_plat, which reads 0
    platform = not name.startswith("fixture-")
    problems = [] if _whole(entry["ctrl_plat"], platform) else [f"{name}.ctrl_plat is not a byte count"]
    problems += _region_problems(plan["rom"], f"{name}.plan.rom") + _region_problems(plan["sram"], f"{name}.plan.sram")
    problems += [f"{name}.plan.{key} is not a tile count" for key in ("tiles", "budget_tiles") if not _count(plan[key])]
    problems += _override_problems(override, expected, f"{name}.override")
    if expected and isinstance(override, dict) and (plan["ledgered"], plan["ledgered_tiles"]) != (
            override.get("name"), override.get("tiles")):
        problems.append(f"{name}.plan.ledgered does not match its override")
    return problems


def plan_entries(text: str, source: str) -> dict[str, str]:
    """Every value of a `--write-plans` file, by its dotted path.

    The file must hold exactly the points plat_ledger.py builds, each in the
    exact shape write_plans() writes; an empty or partial point would compare
    equal to another and prove nothing."""
    try:
        document = json.loads(text, object_pairs_hook=_unique_keys)
        points = document["points"] if isinstance(document, dict) and set(document) == {"points"} else None
    except (ValueError, KeyError, TypeError) as error:
        raise Unreadable(f"{source}: not a --write-plans file ({error})") from error
    if not isinstance(points, dict):
        raise Unreadable(f"{source}: not a --write-plans file (no single points object)")
    _require_points(list(points), source)
    overrides = expected_overrides()
    problems = [problem for name, entry in points.items() for problem in _point_problems(name, entry, overrides[name])]
    if problems:
        raise Unreadable(f"{source}: " + "; ".join(problems))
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
            "plan": plan.summary(), "ctrl_plat": image.symbols.get("ctrl_plat", (0, 0))[1],
            "override": None if held is None else {"name": point.override, "tiles": held.tiles,
                                                   "symbols": [list(s) for s in held.symbols]}}
    return {"points": points}


class _UtilizationReader:
    """Walk a Vivado `report_utilization` file table by table, refusing anything not whole.

    A table is a top border, a header row, a border, its rows and a closing
    border; a table with rows but no closing border was cut. An empty table
    (Vivado prints only its header) has no rows to lose."""

    def __init__(self, source: str) -> None:
        self.source = source
        self.rows: dict[str, str] = {}
        self.sections: list[str] = []
        self.state, self.used, self.width, self.count = "out", None, 0, 0

    def refuse(self, why: str) -> Unreadable:
        """The refusal for this report."""
        return Unreadable(f"{self.source}: {why}")

    def close(self) -> None:
        """A section ends: an open table must be empty."""
        if self.state in ("top", "header") or self.state == "rows" and self.count:
            raise self.refuse(f"a table of section {self.sections[-1]} is cut before its closing border")
        self.state = "out"

    def border(self) -> None:
        """A border line opens a table, ends its header, or closes it."""
        self.state = {"out": "top", "top": "top", "header": "rows", "rows": "out"}[self.state]

    def row(self, line: str) -> None:
        """A header row or a counted row."""
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if self.state == "top":
            self.state, self.used, self.width, self.count = "header", _used_column(cells), len(cells), 0
            return
        if self.state != "rows" or len(cells) != self.width:
            raise self.refuse(f"a row outside a whole table in section {self.sections[-1] if self.sections else '?'}")
        self.count += 1
        if self.used is None:
            return
        if not NUMBER.fullmatch(cells[self.used]):
            raise self.refuse(f"row {cells[0]}: the Used cell {cells[self.used]!r} is not a count")
        key = f"{self.sections[-1]} / {cells[0]}"
        if key in self.rows:
            raise self.refuse(f"row {key} twice")
        self.rows[key] = cells[self.used]

    def read(self, lines: list[str]) -> None:
        """Every line after the table of contents."""
        for line in lines:
            title = SECTION.match(line)
            if title:
                if self.sections:
                    self.close()
                self.sections.append(title.group(2).strip())
            elif line.startswith("+-"):
                self.border()
            elif line.startswith("|"):
                self.row(line)
        if self.sections:
            self.close()


def _used_column(cells: list[str]) -> int | None:
    """The index of a table header's Used column, or None when the table has none."""
    return cells.index("Used") if "Used" in cells else None


def _contents(lines: list[str], source: str) -> tuple[list[str], int]:
    """The section titles of the report's table of contents, and the index of the first line after it."""
    if "Table of Contents" not in lines:
        raise Unreadable(f"{source}: no table of contents; not a whole report_utilization file")
    index = lines.index("Table of Contents") + 2
    titles = []
    while index < len(lines) and SECTION.match(lines[index]):
        titles.append(SECTION.match(lines[index]).group(2).strip())
        index += 1
    if not titles:
        raise Unreadable(f"{source}: an empty table of contents")
    return titles, index


def _row_problems(rows: dict[str, str]) -> list[str]:
    """Required rows that are missing, and a DSP count the Primitives table does not repeat."""
    names = {key.rstrip("*") for key in rows}
    problems = [f"no row {section} / {name}" for section, wanted in REQUIRED_ROWS.items() for name in wanted
                if f"{section} / {name}" not in names]
    dsps = rows.get("DSP / DSPs", "0")
    if dsps != "0" and rows.get("Primitives / DSP48E1") != dsps:
        repeated = rows.get("Primitives / DSP48E1", "absent")
        problems.append(f"DSP / DSPs is {dsps} but Primitives / DSP48E1 is {repeated}")
    return problems


def utilization_rows(text: str, source: str) -> dict[str, str]:
    """`<section> / <site type>` to its Used count, for every row of every table with a Used column.

    Counts are kept as written: a block RAM tile count can be a half (121.5).
    A table without a Used column (the register summary) is not a count. The
    report is refused when a section of its table of contents is missing, a
    table is cut, a Used cell is not a plain count (`1,234`), a row is named
    twice, or a required row is absent."""
    lines = text.splitlines()
    titles, start = _contents(lines, source)
    reader = _UtilizationReader(source)
    reader.read(lines[start:])
    missing = [title for title in titles if title not in reader.sections]
    if missing:
        raise Unreadable(f"{source}: section(s) {', '.join(missing)} of the table of contents missing")
    problems = _row_problems(reader.rows)
    if problems:
        raise Unreadable(f"{source}: " + "; ".join(problems))
    return reader.rows


def yosys_cells(text: str, source: str) -> dict[str, int]:
    """The design's cell count and its count of every primitive cell type, from Yosys `stat -json`.

    The design section counts the cells of the whole hierarchy, but its
    by-type list also counts each instance of a submodule, which a move adds.
    Those are left out, and the primitive counts must add up to the total."""
    try:
        report = json.loads(text, object_pairs_hook=_unique_keys)
        design, modules = report["design"], {name.lstrip("\\") for name in report["modules"]}
        total, by_type = design["num_cells"], design["num_cells_by_type"]
    except (ValueError, KeyError, TypeError) as error:
        raise Unreadable(f"{source}: not a Yosys stat -json report ({error})") from error
    if not modules or not isinstance(by_type, dict) or not by_type or total == 0:
        raise Unreadable(f"{source}: an empty Yosys report (no module, no cell type or no cell)")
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


LEDGER = """COMMAND python3 sw/litex/build.py --shape 1x1
POINT 1x1-if1: rom 47,104 B, sram 20,480 B, 47 RAMB36 (the 56-RAMB36 budget), ctrl_plat 3072 B: PASS
POINT 1x1-if2: rom 48,128 B, sram 22,528 B, 48 RAMB36 (the 56-RAMB36 budget), ctrl_plat 3136 B: PASS
POINT 8x8-if1: rom 148,800 B, sram 59,392 B, 61.5 RAMB36 (platform-8x8-one-interface), ctrl_plat 6080 B: PASS
POINT 8x8-if2: rom 149,312 B, sram 61,440 B, 65.5 RAMB36 (platform-8x8-two-interfaces), ctrl_plat 6144 B: PASS
ROOM 8x8-if2: rom 0 B, sram 0 B before another granule, 0.5 of 66 RAMB36 spare
POINT fixture-8x8-if1: rom 137,704 B, sram 98,896 B, 58.5 RAMB36 (8x8-one-interface), ctrl_plat 0 B: PASS
POINT fixture-8x8-if2: rom 137,512 B, sram 116,448 B, 62.5 RAMB36 (8x8-two-interfaces), ctrl_plat 0 B: PASS
plat_ledger: PASS (0 finding(s))
"""
UTIL = """Copyright 1986-2022 Xilinx, Inc. All Rights Reserved.
| Command      : report_utilization -file util_8x8.rpt

Utilization Design Information

Table of Contents
-----------------
1. Slice Logic
1.1 Summary of Registers by Type
2. Memory
3. DSP
7. Primitives
8. Black Boxes

1. Slice Logic
--------------

+-------------------------+-------+-------+------------+-----------+-------+
|        Site Type        |  Used | Fixed | Prohibited | Available | Util% |
+-------------------------+-------+-------+------------+-----------+-------+
| Slice LUTs*             | 57512 |     0 |          0 |     63400 | 90.71 |
|   LUT as Logic          | 54000 |     0 |          0 |     63400 | 85.17 |
| Slice Registers         | 60000 |     0 |          0 |    126800 | 47.32 |
+-------------------------+-------+-------+------------+-----------+-------+
* Warning! LUT value is adjusted to account for LUT combining.

1.1 Summary of Registers by Type
--------------------------------

+-------+--------------+-------------+--------------+
| Total | Clock Enable | Synchronous | Asynchronous |
+-------+--------------+-------------+--------------+
| 0     |            _ |           - |            - |
+-------+--------------+-------------+--------------+

2. Memory
---------

+-------------------+-------+-------+------------+-----------+-------+
|     Site Type     |  Used | Fixed | Prohibited | Available | Util% |
+-------------------+-------+-------+------------+-----------+-------+
| Block RAM Tile    | 121.5 |     0 |          0 |       135 | 90.00 |
|   RAMB36/FIFO*    |   113 |     0 |          0 |       135 | 83.70 |
|   RAMB18          |    17 |     0 |          0 |       270 |  6.30 |
+-------------------+-------+-------+------------+-----------+-------+

3. DSP
------

+----------------+------+-------+------------+-----------+-------+
|    Site Type   | Used | Fixed | Prohibited | Available | Util% |
+----------------+------+-------+------------+-----------+-------+
| DSPs           |    9 |     0 |          0 |       240 |  3.75 |
+----------------+------+-------+------------+-----------+-------+

7. Primitives
-------------

+----------+-------+---------------------+
| Ref Name |  Used | Functional Category |
+----------+-------+---------------------+
| CARRY4   |  1234 |          CarryLogic |
| DSP48E1  |     9 |    Block Arithmetic |
+----------+-------+---------------------+

8. Black Boxes
--------------

+----------+------+
| Ref Name | Used |
+----------+------+

"""
#: A design with its adder inline, and the same design with the adder moved into a child `add`.
STAT = '{"design": {"num_cells": 10, "num_cells_by_type": {"$_AND_": 4, "$_DFF_P_": 6}}, "modules": {"\\\\top": {}}}'
STAT_MOVED = ('{"design": {"num_cells": 10, "num_cells_by_type": {"$_AND_": 4, "$_DFF_P_": 6, "add": 1}}, '
              '"modules": {"\\\\top": {}, "\\\\add": {}}}')


def _region(need: int, banks: list[int], ramb36: int, ramb18: int) -> dict[str, object]:
    """One region of a plan, as ctrl_memory.py's summary writes it."""
    return {"bytes": need, "banks": banks, "RAMB36": ramb36, "RAMB18": ramb18}


def _point(rom: dict, sram: dict, tiles: float, ctrl_plat: int, override: str | None = None) -> dict[str, object]:
    """One point of a `--write-plans` file, with the override it plans under."""
    plan = {"rom": rom, "sram": sram, "tiles": tiles, "budget_tiles": 56}
    if override is None:
        return {"plan": plan, "ctrl_plat": ctrl_plat, "override": None}
    plan.update(ledgered=override, ledgered_tiles=tiles)
    own = ["ctrl_plat", ctrl_plat] if ctrl_plat else ["image_allocation", 8]
    held = {"name": override, "tiles": tiles, "symbols": [["nvm_stage", 14250], own]}
    return {"plan": plan, "ctrl_plat": ctrl_plat, "override": held}


#: A `--write-plans` file of the six points, as write_plans() writes it.
PLANS = {"points": {
    "1x1-if1": _point(_region(134312, [131072, 4096], 33, 0), _region(57120, [32768, 16384, 8192], 14, 0), 47.0, 18368),
    "1x1-if2": _point(_region(134848, [131072, 4096], 33, 0), _region(59616, [32768, 16384, 8192, 4096], 15, 0),
                      48.0, 20224),
    "8x8-if1": _point(_region(149464, [131072, 16384, 2048], 36, 1), _region(100608, [65536, 32768, 4096], 25, 0),
                      61.5, 19648, "platform-8x8-one-interface"),
    "8x8-if2": _point(_region(149312, [131072, 16384, 2048], 36, 1),
                      _region(118528, [65536, 32768, 16384, 4096], 29, 0), 65.5, 22784, "platform-8x8-two-interfaces"),
    "fixture-8x8-if1": _point(_region(137704, [131072, 8192], 34, 0), _region(98896, [65536, 32768, 2048], 24, 1),
                              58.5, 0, "8x8-one-interface"),
    "fixture-8x8-if2": _point(_region(137512, [131072, 8192], 34, 0),
                              _region(116448, [65536, 32768, 16384, 2048], 28, 1), 62.5, 0, "8x8-two-interfaces")}}


def _refused(reader: object, text: str) -> bool:
    """True when `reader` refuses `text` as evidence."""
    try:
        reader(text, "planted")
    except Unreadable:
        return True
    return False


def _edited(change: object) -> str:
    """The PLANS fixture as JSON after `change` edits a deep copy of it."""
    plans = json.loads(json.dumps(PLANS))
    change(plans)
    return json.dumps(plans)


#: Ledger logs that are no evidence: (name, text).
BAD_LEDGERS = (
    ("a log of one point only (equal truncations compare equal)",
     "\n".join(LEDGER.splitlines()[1:2] + LEDGER.splitlines()[-1:]) + "\n"),
    ("a failed run", LEDGER.replace("6144 B: PASS", "6144 B: FAIL").replace("PASS (0", "FAIL (1")),
    ("a point twice", LEDGER.replace("POINT 1x1-if2", "POINT 1x1-if1")),
    ("a FINDING line", LEDGER.replace("plat_ledger: PASS", "FINDING: TILES 8x8-if2: 66.5 RAMB36 past the 66\n"
                                      "plat_ledger: PASS")),
    ("a FAIL summary appended after the PASS line", LEDGER + "plat_ledger: FAIL (1 finding(s))\n"),
    ("a FAIL summary before the PASS line", LEDGER.replace("plat_ledger: PASS", "plat_ledger: FAIL (1 finding(s))\n"
                                                           "plat_ledger: PASS")),
    ("a malformed POINT line", LEDGER.replace("rom 47,104 B", "rom 47104B")),
    ("a POINT line with a malformed byte count", LEDGER.replace("rom 47,104 B", "rom 4,7104 B")),
    ("a control that went wrong", LEDGER.replace("plat_ledger: PASS", "CONTROL widened: WRONG (findings [])\n"
                                                 "plat_ledger: PASS")),
    ("a point plat_ledger.py does not build", LEDGER.replace("plat_ledger: PASS", LEDGER.splitlines()[1].replace(
        "1x1-if1", "2x2-if1") + "\nplat_ledger: PASS")),
)
#: Plan files that are no evidence: (name, JSON text).
BAD_PLANS = (
    ("a platform point without its ctrl_plat", _edited(lambda d: d["points"]["8x8-if2"].update(ctrl_plat=0))),
    ("a file without every point", json.dumps({"points": {"1x1-if1": PLANS["points"]["1x1-if1"]}})),
    ("every point an empty object", json.dumps({"points": {name: {} for name in PLANS["points"]}})),
    ("a key named twice", json.dumps(PLANS).replace('"ctrl_plat": 18368', '"ctrl_plat": 18368, "ctrl_plat": 1')),
    ("a region without its banks", _edited(lambda d: d["points"]["1x1-if1"]["plan"]["rom"].pop("banks"))),
    ("an empty bank list", _edited(lambda d: d["points"]["1x1-if1"]["plan"]["rom"].update(banks=[]))),
    ("a bank size that is not a count",
     _edited(lambda d: d["points"]["1x1-if1"]["plan"]["rom"].update(banks=["128K"]))),
    ("an override on a point built without one",
     _edited(lambda d: d["points"]["1x1-if1"].update(override=PLANS["points"]["8x8-if1"]["override"]))),
    ("an override of another name", _edited(lambda d: d["points"]["8x8-if2"]["override"].update(name="other"))),
    ("an override without symbols", _edited(lambda d: d["points"]["8x8-if2"]["override"].update(symbols=[]))),
    ("a plan whose ledgered tiles differ from its override",
     _edited(lambda d: d["points"]["8x8-if2"]["plan"].update(ledgered_tiles=70.0))),
    ("an extra field", _edited(lambda d: d["points"]["8x8-if2"].update(note="x"))),
)


def _ledger_arms(arms: Arms) -> None:
    """A ledger log is whole and passing evidence, and one RAMB36 half within an entry is still a difference."""
    grown = LEDGER.replace("65.5 RAMB36", "66.0 RAMB36")
    found = differences(ledger_points(LEDGER, "p"), ledger_points(grown, "c"))
    arms.check("65.5 to 66.0 RAMB36 is a difference although the entry allows 66.0",
               len(found) == 1 and found[0].startswith("8x8-if2"), str(found))
    for name, text in BAD_LEDGERS:
        arms.check(f"ledger: {name} is refused", _refused(ledger_points, text))
    widened = _edited(lambda d: (d["points"]["8x8-if2"]["override"].update(tiles=66.5),
                                 d["points"]["8x8-if2"]["plan"].update(ledgered_tiles=66.5)))
    found = differences(plan_entries(json.dumps(PLANS), "p"), plan_entries(widened, "c"))
    arms.check("plans: a widened override at the same usage is a difference",
               any("8x8-if2.override.tiles" in f for f in found), str(found))
    rebanked = _edited(lambda d: d["points"]["1x1-if1"]["plan"]["rom"].update(banks=[131072, 2048, 2048]))
    found = differences(plan_entries(json.dumps(PLANS), "p"), plan_entries(rebanked, "c"))
    arms.check("plans: the same bytes in other banks is a difference", any("banks" in f for f in found), str(found))
    for name, text in BAD_PLANS:
        arms.check(f"plans: {name} is refused", _refused(plan_entries, text))


#: Utilization reports that are no evidence: (name, text).
BAD_UTILS = (
    ("a row named twice in a section", UTIL.replace("| CARRY4   |  1234 |          CarryLogic |\n",
                                                    "| CARRY4   |  1234 |          CarryLogic |\n"
                                                    "| CARRY4   |  1233 |          CarryLogic |\n")),
    ("a report cut before its DSP section", UTIL.split("3. DSP\n------")[0]),
    ("a report cut after CARRY4, inside the last counted table", UTIL.split("| DSP48E1")[0]),
    ("a report cut at a table boundary, a section of its contents missing", UTIL.split("8. Black Boxes\n---")[0]),
    ("a Used cell with a thousands separator", UTIL.replace("|  1234 |", "| 1,234 |")),
    ("a Used cell that is not a count", UTIL.replace("|    9 |", "|    - |")),
    ("a row with a missing cell", UTIL.replace("| DSPs           |    9 |", "| DSPs           |")),
    ("a required row missing",
     UTIL.replace("|   RAMB18          |    17 |     0 |          0 |       270 |  6.30 |\n", "")),
    ("a DSP count the Primitives table does not repeat", UTIL.replace("| DSP48E1  |     9 |", "| DSP48E1  |     8 |")),
    ("a report without a table of contents", UTIL.replace("Table of Contents", "Contents")),
)


def _util_arms(arms: Arms) -> None:
    """Every Used count is compared, memories and DSPs as vetoes; a partial or malformed report is refused."""
    tiles = differences(utilization_rows(UTIL, "p"), utilization_rows(UTIL.replace("121.5 ", "122.0 "), "c"), VETO)
    arms.check("half a block RAM tile more is a VETO", len(tiles) == 1 and tiles[0].startswith("VETO"), str(tiles))
    cases = (((("Slice LUTs*             | 57512", "Slice LUTs*             | 57513"),), ("Slice LUTs",), False),
             ((("CARRY4   |  1234", "CARRY4   |  1233"),), ("CARRY4",), False),
             ((("RAMB18          |    17", "RAMB18          |    18"),), ("RAMB18",), True),
             ((("DSPs           |    9", "DSPs           |   10"), ("DSP48E1  |     9", "DSP48E1  |    10")),
              ("DSPs", "DSP48E1"), True))
    for edits, names, veto in cases:
        changed = UTIL
        for old, new in edits:
            changed = changed.replace(old, new)
        found = differences(utilization_rows(UTIL, "p"), utilization_rows(changed, "c"), VETO)
        ok = len(found) == len(names) and all(any(name in f and f.startswith("VETO") == veto for f in found)
                                              for name in names)
        arms.check(f"one more or less {' and '.join(names)} is named{' as a VETO' if veto else ''}", ok, str(found))
    for name, text in BAD_UTILS:
        arms.check(f"util: {name} is refused", _refused(utilization_rows, text))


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
    arms.check("yosys: an empty report (no module, total 0, no type) is refused",
               _refused(yosys_cells, '{"design": {"num_cells": 0, "num_cells_by_type": {}}, "modules": {}}'))
    arms.check("yosys: a key named twice is refused",
               _refused(yosys_cells, STAT.replace('"$_AND_": 4,', '"$_AND_": 4, "$_AND_": 3,')))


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
