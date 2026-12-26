#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Compare the Yosys cells of a move with its parent's: touched modules by count, the others before gates are mapped.

Why this exists. A move never gives the parent's exact cell count. Yosys does
not share logic across a module boundary, so the new boundary costs a few
cells. And its gate mapping gives one netlist another count when something
else stands beside it: with KL_map_records the total grew by 1,855 cells, and
1,547 of them were in three modules that move did not touch. A limit on the
total would judge that noise.

How it works. In each checkout, syn/yosys/run.sh synthesises milan_datapath
fresh, and Yosys writes the design out just before it maps gates. Then:

  untouched modules  every module not named by --moved must be the same text on
                     both sides before gates are mapped. Only Yosys's running
                     numbers and the source places in its names are renamed,
                     each one in the order it appears, so two names never
                     become one;
  touched modules    their cells after mapping, all instances together, may
                     differ by at most 0.1 % of the parent's whole count;
  tools              both sides must have used the sv2v and the Yosys that
                     .github/workflows/rtl-fast.yml pins. run.sh puts
                     ~/.local/bin first in PATH, so another sv2v is easily used.

The whole count, the flip-flops and the untouched modules that were mapped
another way are printed, not judged. The gates of the FPGA build decide
whether the design fits.

Usage:

    python3 scripts/compare_cells.py --base ../parent --head . --moved milan_datapath KL_map_records
    python3 scripts/compare_cells.py --selftest

Both sides run at once, for about 15 minutes and 3 GB each. Exit 0 = passed;
1 = refused; 2 = a run failed, a tool is not the pinned one or a file cannot be read.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from proof_selftest import Arms  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
TOP = "milan_datapath"
#: The most the touched modules may differ by, as a part of the parent's whole count.
LIMIT = 0.001
#: run.sh's synthesis in two parts, with the design written out between them; run.sh appends `-top <top>`.
SYNTH = f"synth -run begin:fine -top {TOP}; write_rtlil {{il}}; synth -run fine:"
#: The two things in a name that differ between equal modules: a source place, and a running number. The hash in
#: `$paramod$<hash>` is neither: it stands for the parameters, and it may start with digits.
RUNNING = re.compile(r"(?<=\$)(?P<place>/[^\s$:]+:[\d.\-]+)|(?<!\$paramod)\$(?P<number>\d+)(?![0-9A-Za-z])")
#: The name in a specialised module's name: `$paramod$<hash>\NAME` or `$paramod\NAME\P=...`.
SPECIALISED = re.compile(r"\$paramod(?:\$[0-9a-f]+)?\\([^\\]+)")
#: A gate-level flip-flop or latch, such as $_DFFE_PN0P_ or $_DLATCH_P_.
FLOP = re.compile(r"\$_[A-Z]*(?:FF|LATCH|SR)[A-Z]*_")


class NoEvidence(Exception):
    """A run, a tool or a file that cannot show anything about the move."""


@dataclass(frozen=True)
class Side:
    """One checkout: each module's text before mapping, its cells after it (all instances), flip-flops and total."""

    modules: dict[str, str]
    cells: dict[str, int]
    flops: int
    total: int


def plain(name: str) -> str:
    """The module's name in the source, for a specialised one too."""
    match = SPECIALISED.match(name)
    return match.group(1) if match else name.lstrip("\\")


def renamed(text: str) -> str:
    """`text` with each source place and each running number renamed by the order it first appears in."""
    places: dict[str, int] = {}
    numbers: dict[str, int] = {}

    def rename(match: re.Match[str]) -> str:
        """The new name of one place or number."""
        if match["place"]:
            return f"@{places.setdefault(match['place'], len(places))}"
        return f"$#{numbers.setdefault(match['number'], len(numbers))}"
    return RUNNING.sub(rename, text)


def rtlil_modules(text: str, source: str) -> dict[str, str]:
    """Every module of a file `write_rtlil` wrote, renamed, with its attributes but without the source places."""
    modules: dict[str, str] = {}
    name, body = None, []
    for line in text.splitlines():
        if line.lstrip().startswith("attribute \\src "):
            continue
        if name is not None and line == "end":
            modules[name], name, body = renamed("\n".join(body)), None, []
        elif name is None and line.startswith("module "):
            name = line.split(None, 1)[1].strip()
            if name in modules:
                raise NoEvidence(f"{source}: module {name} twice")
        elif name is not None or line.startswith("attribute "):
            body.append(line)
        elif line and not line.startswith(("#", "autoidx ")):
            raise NoEvidence(f"{source}: not a line of an RTLIL file: {line[:80]}")
    if name is not None or not modules:
        raise NoEvidence(f"{source}: no module, or the last one is cut")
    return modules


def mapped_cells(text: str, source: str) -> tuple[dict[str, int], int, int]:
    """From `stat -json`: each module's own cells times its instances, the flip-flops, and the design's total."""
    try:
        report = json.loads(text)
        total = report["design"]["num_cells"]
        own = {name.lstrip("\\"): entry["num_cells"] for name, entry in report["modules"].items()}
        kinds = {name.lstrip("\\"): entry["num_cells_by_type"] for name, entry in report["modules"].items()}
        copies: Counter[str] = Counter()
        waiting = [(TOP, 1)]
        while waiting:
            name, many = waiting.pop()
            copies[name] += many
            waiting += [(kind.lstrip("\\"), many * count) for kind, count in kinds[name].items()
                        if kind.lstrip("\\") in own]
        cells = {name: own[name] * many for name, many in copies.items()}
        flops = sum(count * many for name, many in copies.items() for kind, count in kinds[name].items()
                    if FLOP.match(kind))
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise NoEvidence(f"{source}: not a Yosys stat -json report of {TOP} ({error!r})") from error
    if not total or sum(cells.values()) != total:
        raise NoEvidence(f"{source}: the modules add up to {sum(cells.values())} cells, not {total}")
    return cells, flops, total


def share(change: int, whole: int) -> str:
    """A change as a signed part of `whole`, in percent."""
    return f"{100 * change / whole:+.3f} %" if whole else "of nothing"


def judge(base: Side, head: Side, moved: list[str]) -> tuple[list[str], list[str]]:
    """The report's lines, and the reasons to refuse the move (none when it passes)."""
    names = {name.lstrip("\\"): name for name in [*base.modules, *head.modules]}
    problems = [f"--moved {name}: neither side has such a module" for name in moved
                if name not in {plain(known) for known in names}]
    untouched = sorted(name for name in names if plain(name) not in moved)
    for name in untouched:
        before, after = base.modules.get(names[name]), head.modules.get(names[name])
        if before is None or after is None:
            side = "head" if before is None else "base"
            problems.append(f"{name}: only the {side} has it, and --moved does not name it")
        elif before != after:
            problems.append(f"{name}: not the same before gates are mapped, and --moved does not name it")
    before, after = (sum(count for name, count in side.cells.items() if plain(name) in moved) for side in (base, head))
    if abs(after - before) > LIMIT * base.total:
        problems.append(f"the touched modules changed by {after - before:+,} cells, over {LIMIT:.1%} of {base.total:,}")
    others = [(name, head.cells.get(name, 0) - base.cells.get(name, 0)) for name in untouched]
    noise = [f"{plain(name)} {change:+,}" for name, change in others if change]
    report = [
        f"whole design: {base.total:,} cells, then {head.total:,}: {head.total - base.total:+,}, "
        f"{share(head.total - base.total, base.total)}",
        f"touched ({', '.join(moved)}): {before:,}, then {after:,}: {after - before:+,}, "
        f"{share(after - before, base.total)} of the whole design, {share(after - before, before)} of their own cells",
        f"flip-flops and latches: {base.flops:,}, then {head.flops:,}",
        f"untouched: {len(untouched)} module(s) compared before gates are mapped; mapped to another count: "
        f"{', '.join(noise) or 'none'}"]
    return report, problems


def pins() -> tuple[str, str]:
    """(sv2v, Yosys) as CI pins them, read by the publication census's own reader."""
    sys.path.insert(0, str(REPO / "sw" / "mailbox"))
    import census_elab
    return census_elab.pins()


def require_pin(tool: str, used: str | None, pinned: str, source: str) -> None:
    """Refuse a run that did not say which version it used, or used another than the pinned one."""
    if used is None or used.lstrip("v") != pinned.lstrip("v"):
        raise NoEvidence(f"{source}: {tool} {used or 'of an unknown version'}, but CI pins {pinned}")


def start(checkout: Path, work: Path) -> subprocess.Popen[bytes]:
    """run.sh of one checkout, started, with every file it leaves under `work`."""
    work.mkdir(parents=True)
    il = work / "premap.il"
    if re.search(r"[\s;\"']", str(il)):
        raise NoEvidence(f"{il}: Yosys cannot take a path with a blank, a quote or a semicolon")
    with open(work / "run.log", "wb") as log:
        return subprocess.Popen(
            ["bash", str(checkout / "syn/yosys/run.sh"), "--top", TOP, "--no-structural",
             "--cache", str(work / "cache")],
            cwd=checkout, env={**os.environ, "YOSYS_SYNTH": SYNTH.format(il=il)}, stdout=log, stderr=subprocess.STDOUT)


def read_side(work: Path, pinned: tuple[str, str]) -> Side:
    """What a finished run of one side shows, once its tools are the pinned ones."""
    log = (work / "run.log").read_text(errors="replace")
    sv2v = re.search(r"^ +sv2v: sv2v (\S+)", log, re.M)
    require_pin("sv2v", sv2v and sv2v[1], pinned[0], str(work / "run.log"))
    il, stats = work / "premap.il", list((work / "cache").glob("*/stat.json"))
    if not il.is_file() or len(stats) != 1:
        raise NoEvidence(f"{work}: no design before mapping, or not one stat.json ({len(stats)})")
    text = il.read_text()
    yosys = re.match(r"# Generated by Yosys (\S+)", text)
    require_pin("Yosys", yosys and yosys[1], pinned[1], str(il))
    return Side(rtlil_modules(text, str(il)), *mapped_cells(stats[0].read_text(), str(stats[0])))


def compare(base: Path, head: Path, moved: list[str], work: Path) -> int:
    """Synthesise both checkouts, print the report and the verdict; exit status 0, 1 or 2."""
    try:
        pinned = pins()
        runs = {side: start(checkout.resolve(), work / side) for side, checkout in (("base", base), ("head", head))}
        failed = [side for side, run in runs.items() if run.wait() != 0]
        if failed:
            raise NoEvidence(f"syn/yosys/run.sh failed for the {' and the '.join(failed)}; its log is under {work}")
        report, problems = judge(read_side(work / "base", pinned), read_side(work / "head", pinned), moved)
    except (NoEvidence, OSError) as error:
        print(f"NO EVIDENCE: {error}", file=sys.stderr)
        return 2
    for line in report:
        print(line)
    for problem in problems:
        print(f"REFUSED: {problem}")
    print(f"cells: {'refused' if problems else 'passed'}, sv2v {pinned[0]}, Yosys {pinned[1]}")
    return 1 if problems else 0


# ---- self-test ------------------------------------------------------------------------------------------

#: One module as write_rtlil prints it before gates are mapped: a name with a source place, two with running numbers.
RTLIL = """# Generated by Yosys 0.66 (git sha1 0, planted)
autoidx 99
attribute \\src "/tmp/a/x.v:3.1-9.10"
attribute \\keep 1
module $paramod$67a0ea\\box
  wire width 4 input 1 \\a
  wire width 4 $add$/tmp/a/x.v:5$12_Y
  cell $add $add$/tmp/a/x.v:5$12
    parameter \\Y_WIDTH 4
    connect \\A \\a
    connect \\Y $add$/tmp/a/x.v:5$12_Y
  end
  cell $not $auto$opt.cc:7:make$31
    connect \\A $add$/tmp/a/x.v:5$12_Y
  end
end
"""
#: The same module from another run: other numbers, another directory, other lines.
RTLIL_AGAIN = RTLIL.replace("$12", "$408").replace("$31", "$77").replace("/tmp/a/x.v:5", "/tmp/b/x.v:8")
#: Changes of one module that must each be seen, as (what, text, its replacement).
CHANGES = (("a cell of another type", "cell $not", "cell $neg"),
           ("another width", "\\Y_WIDTH 4", "\\Y_WIDTH 5"),
           ("a connection to another wire", "connect \\A \\a", "connect \\A $add$/tmp/a/x.v:5$12_Y"),
           ("a running number that no longer ties two names", "connect \\A $add$/tmp/a/x.v:5$12_Y",
            "connect \\A $add$/tmp/a/x.v:5$13_Y"),
           ("a source place that no longer ties two names", "connect \\A $add$/tmp/a/x.v:5$12_Y",
            "connect \\A $add$/tmp/a/x.v:6$12_Y"),
           ("an attribute of the module", "attribute \\keep 1\n", ""),
           ("another parameter hash that starts with digits", "$paramod$67a0ea", "$paramod$68a0ea"))
#: A parent and the same design with its registered sum moved into a child. `box` is not part of the move.
PARENT = """module box #(parameter W = 4) (input clk, input [W-1:0] a, b, output reg [W-1:0] y);
  always @(posedge clk) y <= a & ~b;
endmodule
module milan_datapath(input clk, input [3:0] a, b, output [3:0] y, output reg [3:0] s);
  box #(.W(4)) u_box (.clk(clk), .a(a), .b(b), .y(y));
  always @(posedge clk) s <= a + b;
endmodule
"""
MOVE = PARENT.replace("output reg [3:0] s", "output [3:0] s").replace(
    "  always @(posedge clk) s <= a + b;\n", "  sum u_sum (.clk(clk), .a(a), .b(b), .s(s));\n") + (
    "module sum(input clk, input [3:0] a, b, output reg [3:0] s);\n  always @(posedge clk) s <= a + b;\nendmodule\n")
#: run.sh as this tool uses it, for one Verilog file. STUB_SV2V is the version it says it used.
STUB = """#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")/../.." && pwd)"
[ "$1 $2 $3 $4" = "--top milan_datapath --no-structural --cache" ]
mkdir -p "$5/entry"
echo "   sv2v: sv2v $STUB_SV2V (a stand-in)"
yosys -q -p "read_verilog $here/top.v; $YOSYS_SYNTH -top $2; tee -q -o $5/entry/stat.json stat -top $2 -json"
"""


def _refused(reader: object, *args: object) -> bool:
    """True when `reader` finds no evidence in its arguments."""
    try:
        reader(*args)
    except NoEvidence:
        return True
    return False


def _side(text: str, cells: dict[str, int], total: int = 100_000) -> Side:
    """A side made of one RTLIL text and cell counts; the rest of its total lies in no module."""
    return Side(rtlil_modules(text, "fixture"), cells, 0, total)


def _text_arms(arms: Arms) -> None:
    """Equal modules stay equal whatever Yosys numbered; every planted change of an untouched one is refused."""
    base = _side(RTLIL, {})
    arms.check("another run's numbers, directory and lines are no difference",
               judge(base, _side(RTLIL_AGAIN, {}), [])[1] == [])
    for what, old, new in CHANGES:
        problems = judge(base, _side(RTLIL.replace(old, new, 1), {}), [])[1]
        arms.check(f"untouched module: {what} is refused", RTLIL.count(old) > 0 and bool(problems), str(problems))
    changed = RTLIL.replace("cell $not", "cell $neg")
    arms.check("the same change in a module --moved names is not", judge(base, _side(changed, {}), ["box"])[1] == [])
    arms.check("a name --moved gives and no side has is refused", bool(judge(base, base, ["box", "bix"])[1]))
    for what, text in (("a cut file", RTLIL[:-4]), ("a file without a module", "# Generated by Yosys 0.66\n"),
                       ("another kind of file", "module box(input a);\nendmodule\n"),
                       ("a module twice", RTLIL + RTLIL)):
        arms.check(f"{what} is no evidence", _refused(rtlil_modules, text, "fixture"))


def _count_arms(arms: Arms) -> None:
    """The touched modules are graded together, against the whole; a report that does not add up is refused."""
    def grade(after: int) -> list[str]:
        """The problems when the touched module goes from 500 cells to `after`, of 100,000 in all."""
        return judge(_side(RTLIL, {"box": 500}), _side(RTLIL_AGAIN, {"box": after}), ["box"])[1]
    arms.check("0.1 % of the whole more or less passes", grade(600) == [] and grade(400) == [])
    arms.check("one cell beyond it is refused, up and down", bool(grade(601)) and bool(grade(399)))
    noisy = judge(_side(RTLIL, {"$paramod$67a0ea\\box": 500}), _side(RTLIL_AGAIN, {"$paramod$67a0ea\\box": 900}), [])
    arms.check("an untouched module mapped to another count is printed, not refused",
               noisy[1] == [] and "box +400" in noisy[0][-1], str(noisy))
    stat = {"design": {"num_cells": 13}, "modules": {
        "\\milan_datapath": {"num_cells": 3, "num_cells_by_type": {"$_AND_": 3, "box": 2}},
        "\\box": {"num_cells": 5, "num_cells_by_type": {"$_DFFE_PN0P_": 4, "$_XOR_": 1}}}}
    arms.check("two instances of a module count twice",
               mapped_cells(json.dumps(stat), "s") == ({"milan_datapath": 3, "box": 10}, 8, 13))
    stat["design"]["num_cells"] = 14
    arms.check("modules that do not add up to the total are no evidence", _refused(mapped_cells, json.dumps(stat), "s"))
    arms.check("a report without the top is no evidence", _refused(mapped_cells, '{"design": {}, "modules": {}}', "s"))


def _run_arms(arms: Arms) -> None:
    """The whole tool on two small checkouts: a move passes; a change beside it and another tool version do not."""
    if not arms.needs("the whole tool on two small checkouts", "yosys", "bash"):
        return
    pinned = pins()
    cases = (("a move", MOVE, ["milan_datapath", "sum"], pinned[0], 0),
             ("a move whose new child --moved leaves out", MOVE, ["milan_datapath"], pinned[0], 1),
             ("a move that also changes a module beside it", MOVE.replace("a & ~b", "a | ~b"),
              ["milan_datapath", "sum"], pinned[0], 1),
             ("a move that also gives that module another parameter", MOVE.replace(".W(4)", ".W(3)"),
              ["milan_datapath", "sum"], pinned[0], 1),
             ("the move with another sv2v", MOVE, ["milan_datapath", "sum"], pinned[0] + "0", 2),
             ("a head Yosys refuses", MOVE + "module", ["milan_datapath", "sum"], pinned[0], 2))
    for name, head, moved, sv2v, wanted in cases:
        with tempfile.TemporaryDirectory(prefix="compare_cells.") as scratch:
            for side, text in (("p", PARENT), ("c", head)):
                stub = Path(scratch, side, "syn/yosys/run.sh")
                stub.parent.mkdir(parents=True)
                stub.write_text(STUB)
                Path(scratch, side, "top.v").write_text(text)
            done = subprocess.run(
                [sys.executable, __file__, "--base", f"{scratch}/p", "--head", f"{scratch}/c", "--work", f"{scratch}/w",
                 "--moved", *moved], env={**os.environ, "STUB_SV2V": sv2v}, capture_output=True, text=True, check=False)
        arms.check(f"{name}: exit {wanted}", done.returncode == wanted,
                   f"exit {done.returncode}: {done.stdout}{done.stderr}")


def selftest(require_tools: bool = False) -> int:
    """Equal modules pass; every planted change beside a move, count beyond the limit and foreign tool is refused."""
    arms = Arms("compare_cells", require_tools)
    _text_arms(arms)
    _count_arms(arms)
    arms.check("a run that names no sv2v is no evidence", _refused(require_pin, "sv2v", None, "v1", "log"))
    arms.check("another version is no evidence", _refused(require_pin, "sv2v", "v2", "v1", "log"))
    _run_arms(arms)
    return arms.report()


def main() -> int:
    """Parse the command line; compare or self-test."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base", type=Path, help="the parent's checkout, with its submodules")
    parser.add_argument("--head", type=Path, help="the move's checkout, with its submodules")
    parser.add_argument("--moved", nargs="+", default=[], metavar="MODULE",
                        help="the modules the move touches, the new one too")
    parser.add_argument("--work", type=Path, help="a new directory for both runs' files (default: a temporary one)")
    parser.add_argument("--selftest", action="store_true", help="run the planted-defect self-test")
    parser.add_argument("--require-tools", action="store_true", help="a missing Yosys fails the self-test")
    args = parser.parse_args()
    if args.selftest:
        return selftest(args.require_tools)
    if not (args.base and args.head and args.moved):
        parser.error("give --base, --head and --moved, or --selftest")
    if args.work:
        return compare(args.base, args.head, args.moved, args.work.resolve())
    with tempfile.TemporaryDirectory(prefix="compare_cells.") as scratch:
        return compare(args.base, args.head, args.moved, Path(scratch))


if __name__ == "__main__":
    sys.exit(main())
