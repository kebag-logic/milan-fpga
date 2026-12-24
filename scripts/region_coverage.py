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

  1. Build the benches that reach the region with coverage on. Most bench
     Makefiles take their Verilator from `$(VERILATOR)`, so
         make -C tb/verilator/<bench> VERILATOR="verilator --coverage-line --coverage-toggle"
     Five call `verilator` directly (i2spb, ifg, nvm_cosim, pcmlpf and
     tcam_csr); add the two options to their command line instead.
  2. The bench writes its counters with `milan::tb::write_coverage()` from
     tb/common/proof_hooks.hpp, called while its model is alive; the file is
     `$MILAN_TB_COVERAGE`, so each bench run can write its own.
  3. This script sums the counters of every file given, keeps the points of
     one file's line range, and lists each point with a count of zero.

A point is one line of a coverage file, `C '<key>' <count>`, whose key holds
pairs separated by the byte 0x01, each `name 0x02 value`: `f` the source
file, `l` its line, `t` the kind (`line` for a statement or branch arm,
`toggle` for one bit's 0->1 or 1->0; some Verilator releases also write
`branch` or `expr`), `o` what it is (`if`, `else`, `q[0]:0->1`) and `h` the
instance. Every kind is graded unless `--types` narrows the list, so a kind
this script has not met still counts. Verilator files an `else` arm under
the line of its `if` and a toggle under the line declaring the signal, so
give the region from its first to its last line, declarations included.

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
import io
import re
import subprocess
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
TB_COMMON = HERE.parent / "tb" / "common"
sys.path.insert(0, str(HERE))

HEADER = "# SystemC::Coverage-3"
POINT = re.compile(r"C '(\x01.*)' (\d+)")
#: Grade every kind of point: a filter that names kinds would drop a kind a
#: newer Verilator adds (some releases file branch arms as `branch`).
ALL_TYPES: tuple[str, ...] = ()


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
    """(line, kind, what, instance, count) of every point of the region, by line; no `types` keeps every kind."""
    points = []
    for key, count in counts.items():
        values = fields(key)
        line = int(values["l"])
        kept = not types or values["t"] in types
        if same_file(values["f"], wanted) and lines[0] <= line <= lines[1] and kept:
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
    parser.add_argument("--types", default="", help="only these point kinds, comma-separated (default: every kind)")
    parser.add_argument("--selftest", action="store_true", help="run the planted-defect self-test")
    parser.add_argument("--require-tools", action="store_true", help="with --selftest: a skipped arm fails")
    args = parser.parse_args()
    if args.selftest:
        return selftest(args.require_tools)
    if not (args.dat and args.file and args.lines):
        parser.error("--dat, --file and --lines are required")
    return run(args.dat, args.file, args.lines, tuple(kind for kind in args.types.split(",") if kind))


def _point(line: int, kind: str, what: str, count: int, path: str = "/w/hdl/aaf/cnt.sv") -> str:
    """One coverage line in Verilator's format."""
    return f"C '\x01f\x02{path}\x01l\x02{line}\x01t\x02{kind}\x01o\x02{what}\x01h\x02TOP.cnt' {count}"


def _fixture(*points: str) -> dict[str, int]:
    """The counts of a coverage file holding `points`."""
    return parse("\n".join([HEADER, *points]) + "\n", "fixture")


#: The end-to-end bench: a plain two-arm `if` whose `else` the stimulus never
#: takes, next to a statement it does reach (line 3).
COUNTER = """module cnt (input logic clk, input logic en, output logic [3:0] q);
  always_ff @(posedge clk) begin : step
    if (en) q <= q + 4'd1;
    else    q <= 4'd0;
  end : step
endmodule
"""
#: With an argument it writes its coverage and then fails, as a bench that
#: breaks during shutdown would.
COUNTER_BENCH = """#include "Vcnt.h"
#include "proof_hooks.hpp"
int main(int argc, char **) {
    Vcnt model;
    model.en = 1;
    for (int cycle = 0; cycle < 8; ++cycle) {
        model.clk = 0;
        model.eval();
        model.clk = 1;
        model.eval();
    }
    milan::tb::write_coverage();
    model.final();
    return argc > 1 ? 3 : 0;
}
"""


def _build_counter(work: Path) -> str:
    """Build the counter bench with coverage, as the recipe says; the failure text, empty on success."""
    (work / "cnt.sv").write_text(COUNTER)
    (work / "main.cpp").write_text(COUNTER_BENCH)
    build = subprocess.run(["verilator", "--cc", "--exe", "--build", "-j", "4", "--coverage-line",
                            "--coverage-toggle", "cnt.sv", "main.cpp", "-CFLAGS", f"-I{TB_COMMON}"],
                           cwd=work, capture_output=True, text=True, check=False)
    return "" if build.returncode == 0 else build.stdout + build.stderr


def bench_counts(command: list[str], dat: Path) -> dict[str, int]:
    """Run one coverage bench writing `dat`; its counts. Malformed when it fails or writes nothing.

    A bench that writes its counters and then fails (an assertion at
    shutdown, a crash in a destructor) is not evidence, so its exit status
    is checked before its file is read.
    """
    result = subprocess.run(command, env={"MILAN_TB_COVERAGE": str(dat)}, capture_output=True, check=False)
    if result.returncode != 0:
        raise Malformed(f"{command[0]}: the bench exited {result.returncode}")
    if not dat.exists():
        raise Malformed(f"{command[0]}: the bench wrote no coverage file")
    return parse(dat.read_text(), str(dat))


def _quiet_report(points: list[tuple], wanted: str, lines: tuple[int, int]) -> tuple[int, str]:
    """Run `report` with its output captured, so the self-test log holds only the arms."""
    output = io.StringIO()
    with redirect_stdout(output), redirect_stderr(output):
        status = report(points, wanted, lines)
    return status, output.getvalue()


def _end_to_end_arms(arms, work: Path) -> None:
    """The recipe on a real Verilator build: the untaken arm is named, toggles exist, a failing bench is refused."""
    failure = _build_counter(work)
    if failure:
        arms.check("the recipe's bench builds", False, failure)
        return
    bench = str(work / "obj_dir" / "Vcnt")
    counts = bench_counts([bench], work / "run.dat")
    # Toggles are filed under the line declaring the signal, line 1 here.
    points = region(counts, "cnt.sv", (1, 5), ALL_TYPES)
    unreached = [p[:3] for p in points if p[4] == 0 and p[1] != "toggle"]
    arms.check("the recipe's bench names its one never-taken else arm", unreached == [(3, "line", "else")],
               str(unreached))
    arms.check("the bench's toggle counters are graded", any(p[1] == "toggle" and p[4] > 0 for p in points))
    status, output = _quiet_report(points, "cnt.sv", (1, 5))
    arms.check("a reached line next to a missed arm still fails the region",
               status == 1 and "cnt.sv:3: line else (TOP.cnt) never reached" in output, f"exit {status}: {output}")
    name = "a bench that writes coverage and then exits 3 is refused for its exit status, not its file"
    try:
        bench_counts([bench, "fail"], work / "fail.dat")
        arms.check(name, False, "accepted")
    except Malformed as error:
        written = (work / "fail.dat").is_file()
        arms.check(name, "exited 3" in str(error) and written, f"{error}; file written: {written}")


def selftest(require_tools: bool = False) -> int:
    """Planted unreached arms are named, an empty region is refused, and the recipe works end to end."""
    from proof_selftest import Arms
    arms = Arms("region_coverage", require_tools)
    full = _fixture(_point(3, "line", "if", 2), _point(4, "line", "else", 1), _point(4, "toggle", "q[0]:0->1", 3))
    arms.check("a region reached everywhere passes", not [p for p in region(full, "aaf/cnt.sv", (3, 4), ALL_TYPES)
                                                           if p[4] == 0])
    missed = _fixture(_point(3, "line", "if", 2), _point(4, "line", "else", 0))
    points = region(missed, "aaf/cnt.sv", (3, 4), ALL_TYPES)
    arms.check("an else arm never taken is named", [p[:3] for p in points if p[4] == 0] == [(4, "line", "else")])
    status, output = _quiet_report([], "cnt.sv", (9, 9))
    arms.check("a region with no point is refused", status == 2 and "no coverage point in cnt.sv:9-9" in output, output)
    merged = {key: count + full.get(key, 0) for key, count in missed.items()}
    arms.check("a point reached in a second run counts as reached",
               all(p[4] > 0 for p in region(merged, "aaf/cnt.sv", (3, 4), ALL_TYPES)))
    branch = _fixture(_point(3, "line", "if", 2), _point(3, "branch", "else", 0))
    arms.check("a kind the script does not know (branch) is graded by default",
               [p[1] for p in region(branch, "cnt.sv", (3, 3), ALL_TYPES) if p[4] == 0] == ["branch"])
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
            _end_to_end_arms(arms, Path(scratch))
    return arms.report()


if __name__ == "__main__":
    sys.exit(main())
