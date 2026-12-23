#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Report which lines, branch arms and toggles of one RTL region the regression never reached.

Why this exists. Before a region of RTL moves into a module of its own, the
plan asks whether the benches reach every arm of it at all: an arm nobody
exercises cannot be shown unchanged by simulation, and needs a
characterisation check first. Verilator measures this (line and toggle
coverage); nothing in this tree read the result until now.

How it works, the recipe:

  1. Build the benches that reach the region with coverage on. Every bench
     Makefile takes its Verilator from `$(VERILATOR)`, so
         make -C tb/verilator/<bench> VERILATOR="verilator --coverage-line --coverage-toggle"
  2. The bench writes its counters with `milan::tb::write_coverage()` from
     tb/common/proof_hooks.hpp, called while its model is alive; the file is
     `$MILAN_TB_COVERAGE`, so each bench run can write its own.
  3. This script sums the counters of every file given, keeps the points of
     one file's line range, and lists each point with a count of zero.

A point is one line of a coverage file, `C '<key>' <count>`, whose key holds
pairs separated by the byte 0x01, each `name 0x02 value`: `f` the source
file, `l` its line, `t` the kind (`line` for a statement or branch arm,
`toggle` for one bit's 0->1 or 1->0), `o` what it is (`if`, `else`,
`q[0]:0->1`) and `h` the instance. Verilator files an `else` arm under the
line of its `if`, so give the region from its first to its last line.

Usage:

    python3 scripts/region_coverage.py --dat run1.dat --dat run2.dat \\
        --file hdl/milan/milan_datapath.sv --lines 9758-9842
    python3 scripts/region_coverage.py --selftest

Exit 0 = every point of the region was reached; 1 = a point was never
reached; 2 = no point lies in the region (an empty region proves nothing), or
an input is unreadable or malformed.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TB_COMMON = HERE.parent / "tb" / "common"
sys.path.insert(0, str(HERE))

HEADER = "# SystemC::Coverage-3"
POINT = re.compile(r"C '(\x01.*)' (\d+)")
#: Verilator's kinds for statements and branch arms, and for bit toggles.
DEFAULT_TYPES = ("line", "toggle")


class Malformed(Exception):
    """A coverage file this script cannot read; the message names the file and line."""


def fields(key: str) -> dict[str, str]:
    """The name-to-value pairs of one point's key; ValueError when a pair is malformed."""
    pairs = [pair for pair in key.split("\x01") if pair]
    if not pairs or any(pair.count("\x02") != 1 for pair in pairs):
        raise ValueError("malformed key")
    return dict(pair.split("\x02") for pair in pairs)


def parse(text: str, source: str) -> dict[str, int]:
    """Every point of one coverage file: its whole key to its count."""
    lines = text.splitlines()
    if not lines or lines[0] != HEADER:
        raise Malformed(f"{source}:1: not a Verilator coverage file (expected {HEADER!r})")
    counts: dict[str, int] = {}
    for number, line in enumerate(lines[1:], 2):
        match = POINT.fullmatch(line)
        try:
            values = fields(match.group(1)) if match else {}
            int(values.get("l", ""))
        except ValueError:
            values = {}
        if not match or not values.get("f") or not values.get("t"):
            raise Malformed(f"{source}:{number}: malformed coverage point")
        counts[match.group(1)] = counts.get(match.group(1), 0) + int(match.group(2))
    return counts


def same_file(seen: str, wanted: str) -> bool:
    """True when `wanted` is a whole-component suffix of the path Verilator recorded."""
    seen_parts, wanted_parts = Path(seen).parts, Path(wanted).parts
    return bool(wanted_parts) and seen_parts[-len(wanted_parts):] == wanted_parts


def region(counts: dict[str, int], wanted: str, lines: tuple[int, int], types: tuple[str, ...]) -> list[tuple]:
    """(line, kind, what, instance, count) of every point of the region, by line."""
    points = []
    for key, count in counts.items():
        values = fields(key)
        line = int(values["l"])
        if same_file(values["f"], wanted) and lines[0] <= line <= lines[1] and values["t"] in types:
            points.append((line, values["t"], values.get("o", ""), values.get("h", ""), count))
    return sorted(points)


def report(points: list[tuple], wanted: str, lines: tuple[int, int]) -> int:
    """Print every unreached point and the tally; the exit status."""
    where = f"{wanted}:{lines[0]}-{lines[1]}"
    if not points:
        print(f"REFUSED: no coverage point in {where}", file=sys.stderr)
        return 2
    missed = [point for point in points if point[4] == 0]
    for line, kind, what, instance, _ in missed:
        print(f"{wanted}:{line}: {kind} {what} ({instance}) never reached")
    print(f"region_coverage: {len(points) - len(missed)}/{len(points)} point(s) reached in {where}")
    return 1 if missed else 0


def run(dats: list[Path], wanted: str, lines: tuple[int, int], types: tuple[str, ...]) -> int:
    """Sum the files, select the region and report it."""
    counts: dict[str, int] = {}
    try:
        for dat in dats:
            for key, count in parse(dat.read_text(), str(dat)).items():
                counts[key] = counts.get(key, 0) + count
    except (Malformed, OSError, UnicodeError) as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 2
    return report(region(counts, wanted, lines, types), wanted, lines)


def line_range(text: str) -> tuple[int, int]:
    """FIRST-LAST, inclusive, as two numbers."""
    match = re.fullmatch(r"(\d+)-(\d+)", text)
    if not match or not 1 <= int(match.group(1)) <= int(match.group(2)):
        raise argparse.ArgumentTypeError("expected FIRST-LAST with 1 <= FIRST <= LAST")
    return int(match.group(1)), int(match.group(2))


def main() -> int:
    """Parse the command line; report a region or run the self-test."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dat", action="append", type=Path, default=[], help="a coverage file (repeatable)")
    parser.add_argument("--file", help="the RTL file, as a path suffix")
    parser.add_argument("--lines", type=line_range, help="FIRST-LAST, inclusive")
    parser.add_argument("--types", default=",".join(DEFAULT_TYPES), help="point kinds, comma-separated")
    parser.add_argument("--selftest", action="store_true", help="run the planted-defect self-test")
    parser.add_argument("--require-tools", action="store_true", help="with --selftest: a skipped arm fails")
    args = parser.parse_args()
    if args.selftest:
        return selftest(args.require_tools)
    if not (args.dat and args.file and args.lines):
        parser.error("--dat, --file and --lines are required")
    return run(args.dat, args.file, args.lines, tuple(args.types.split(",")))


def _point(line: int, kind: str, what: str, count: int, path: str = "/w/hdl/aaf/cnt.sv") -> str:
    """One coverage line in Verilator's format."""
    return f"C '\x01f\x02{path}\x01l\x02{line}\x01t\x02{kind}\x01o\x02{what}\x01h\x02TOP.cnt' {count}"


def _fixture(*points: str) -> dict[str, int]:
    """The counts of a coverage file holding `points`."""
    return parse("\n".join([HEADER, *points]) + "\n", "fixture")


#: The end-to-end bench: a counter whose `else` arm the stimulus never takes.
COUNTER = """module cnt (input logic clk, input logic rst_n, input logic en, output logic [3:0] q);
  always_ff @(posedge clk) begin : step
    if (!rst_n)  q <= 4'd0;
    else if (en) q <= q + 4'd1;
    else         q <= q;
  end : step
endmodule
"""
COUNTER_BENCH = """#include "Vcnt.h"
#include "proof_hooks.hpp"
int main() {
    Vcnt model;
    model.rst_n = 0;
    model.en = 1;
    for (int cycle = 0; cycle < 8; ++cycle) {
        model.clk = 0;
        model.eval();
        model.clk = 1;
        model.eval();
        model.rst_n = 1;
    }
    milan::tb::write_coverage();
    model.final();
    return 0;
}
"""


def _built_counts(work: Path) -> dict[str, int] | str:
    """Build and run the counter bench with coverage, as the recipe says; its counts, or the failure."""
    (work / "cnt.sv").write_text(COUNTER)
    (work / "main.cpp").write_text(COUNTER_BENCH)
    build = subprocess.run(["verilator", "--cc", "--exe", "--build", "-j", "4", "--coverage-line",
                            "--coverage-toggle", "cnt.sv", "main.cpp", "-CFLAGS", f"-I{TB_COMMON}"],
                           cwd=work, capture_output=True, text=True, check=False)
    if build.returncode != 0:
        return build.stdout + build.stderr
    dat = work / "run.dat"
    subprocess.run([str(work / "obj_dir" / "Vcnt")], env={"MILAN_TB_COVERAGE": str(dat)}, check=False)
    return parse(dat.read_text(), str(dat)) if dat.exists() else "the bench wrote no coverage file"


def selftest(require_tools: bool = False) -> int:
    """Planted unreached arms are named, an empty region is refused, and the recipe works end to end."""
    from proof_selftest import Arms
    arms = Arms("region_coverage", require_tools)
    full = _fixture(_point(3, "line", "if", 2), _point(4, "line", "else", 1), _point(4, "toggle", "q[0]:0->1", 3))
    arms.check("a region reached everywhere passes", not [p for p in region(full, "aaf/cnt.sv", (3, 4), DEFAULT_TYPES)
                                                           if p[4] == 0])
    missed = _fixture(_point(3, "line", "if", 2), _point(4, "line", "else", 0))
    points = region(missed, "aaf/cnt.sv", (3, 4), DEFAULT_TYPES)
    arms.check("an else arm never taken is named", [p[:3] for p in points if p[4] == 0] == [(4, "line", "else")])
    arms.check("a region with no point is refused", report([], "cnt.sv", (9, 9)) == 2)
    merged = {key: count + full.get(key, 0) for key, count in missed.items()}
    arms.check("a point reached in a second run counts as reached",
               all(p[4] > 0 for p in region(merged, "aaf/cnt.sv", (3, 4), DEFAULT_TYPES)))
    arms.check("a file matches on whole path components only",
               same_file("/w/hdl/aaf/cnt.sv", "aaf/cnt.sv") and not same_file("/w/hdl/aaf/xcnt.sv", "cnt.sv"))
    arms.check("--types line leaves toggles out",
               all(p[1] == "line" for p in region(full, "cnt.sv", (3, 4), ("line",))))
    for text, why in ((f"{HEADER}\nnot a point\n", "a malformed point"), ("C '\x01f\x02a' 1\n", "a missing header")):
        try:
            parse(text, "bad.dat")
            arms.check(f"{why} is refused", False, "accepted")
        except Malformed:
            arms.check(f"{why} is refused", True)
    if arms.needs("end-to-end coverage bench", "verilator", "make"):
        with tempfile.TemporaryDirectory(prefix="region_coverage_selftest.") as scratch:
            counts = _built_counts(Path(scratch))
        if isinstance(counts, str):
            arms.check("the recipe's bench builds and writes coverage", False, counts)
        else:
            unreached = [p[:3] for p in region(counts, "cnt.sv", (2, 6), ("line",)) if p[4] == 0]
            arms.check("the recipe's bench names its one never-taken else arm",
                       unreached == [(4, "line", "else")], str(unreached))
    return arms.report()


if __name__ == "__main__":
    sys.exit(main())
