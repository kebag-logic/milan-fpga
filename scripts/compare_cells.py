#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Compare the Yosys cells of a move with its parent's: touched modules by count, the others before gates are mapped.

Why this exists. A move can change the parent's exact cell count. Yosys does
not share logic across a module boundary, so the new boundary may cost a few
cells. And its gate mapping gives one netlist another count when something
else stands beside it: with KL_map_records the total grew by 1,855 cells, and
1,547 of them were in three modules that move did not touch. A limit on the
total would judge that noise.

How it works. In each checkout, syn/yosys/run.sh synthesises milan_datapath
fresh, and Yosys writes the design out just before it maps gates. Then:

  untouched modules  every module not named by --moved must be the same text on
                     both sides before gates are mapped, and be used as many
                     times. Only the running numbers and the source places in
                     Yosys's own names are renamed, each one in the order it
                     appears, so two names never become one. Declared names,
                     ports, parameters, attributes and strings stay as they are.
                     Yosys can take the cells of an equal module in another
                     order. Then the statements must be the same in any order,
                     each number named by the statements that hold it;
  touched modules    their cells after mapping, all instances together, may
                     differ by at most 0.1 % of the parent's whole count;
  tools              both sides must have used the sv2v and the Yosys that
                     .github/workflows/rtl-fast.yml pins. run.sh puts
                     ~/.local/bin first in PATH, so another sv2v is easily used;
  files              the design before mapping must hold every module of the
                     statistics, so a cut file is no evidence.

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
import contextlib
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from proof_selftest import Arms  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
TOP = "milan_datapath"
#: The most the touched modules may differ by, as a part of the parent's whole count.
LIMIT = 0.001
#: run.sh's synthesis in two parts, with the design written out between them; run.sh appends `-top <top>`.
SYNTH = f"synth -run begin:fine -top {TOP}; write_rtlil {{il}}; synth -run fine:"
#: A name in a line of RTLIL: `\\` starts a declared one, `$` one of Yosys's own.
NAME = re.compile(r"[\\$]\S+")
#: The two things in a name of Yosys's own that differ between equal modules: a source place and a running number.
RUNNING = re.compile(r"(?<=\$)(?P<place>/[^\s$:]+:[\d.\-]+)|\$(?P<number>\d+)(?![0-9A-Za-z])")
#: The same two where Yosys gives a function's locals a name for each call: `\\f$func$<place>$<number>.x`.
CALL = re.compile(r"(?<=\$func\$)(?P<place>/[^\s$:]+:[\d.\-]+)\$(?P<number>\d+)(?=\.)")
#: A declared port. One whose name looks like such a call is refused, for its number is a part of the name.
DECLARED = re.compile(r"  wire .*\b(?:input|output|inout) \d+ (\\\S+)$")
#: A line whose names stay as they are, and the port a cell's `connect` names. `\\MEMID` holds a memory's name.
LITERAL = re.compile(r"\s*(?:attribute |parameter (?!\\MEMID ))")
PORT = re.compile(r"    connect \S+ ")
#: The name in a specialised module's name: `$paramod$<hash>\NAME` or `$paramod\NAME\P=...`.
SPECIALISED = re.compile(r"\$paramod(?:\$[0-9a-f]+)?\\([^\\]+)")
#: A gate-level flip-flop or latch, such as $_DFFE_PN0P_ or $_DLATCH_P_.
FLOP = re.compile(r"\$_[A-Z]*(?:FF|LATCH|SR)[A-Z]*_")


class NoEvidence(Exception):
    """A run, a tool or a file that cannot show anything about the move."""


@dataclass(frozen=True)
class Side:
    """One checkout: each module's text before mapping, its instances, its cells after mapping (all instances),
    flip-flops and total."""

    modules: dict[str, str]
    copies: dict[str, int]
    cells: dict[str, int]
    flops: int
    total: int


def plain(name: str) -> str:
    """The module's name in the source, for a specialised one too."""
    match = SPECIALISED.match(name)
    return match.group(1) if match else name.lstrip("\\")


def renamed(text: str, stand_in: Callable[[str, str], str]) -> str:
    """RTLIL lines, each source place and running number in Yosys's own names replaced by `stand_in("place" or
    "number", it)`. A specialised module's name holds neither: its hash stands for the parameters."""

    def rename(match: re.Match[str]) -> str:
        """What stands for one place, one number, or a place and its number."""
        place, number = match["place"], match["number"]
        return (f"@{stand_in('place', place)}" if place else "") + (f"$#{stand_in('number', number)}" if number else "")

    def name(match: re.Match[str]) -> str:
        """One name; of a declared one, only the place and number of a function's call are renamed."""
        if match[0].startswith("$paramod"):
            return match[0]
        return (RUNNING if match[0][0] == "$" else CALL).sub(rename, match[0])

    def line(text: str) -> str:
        """One line, its literal part kept."""
        if LITERAL.match(text):
            return text
        port = PORT.match(text)
        kept = port[0] if port else ""
        return kept + NAME.sub(name, text[len(kept):])
    return "\n".join(map(line, text.split("\n")))


def in_order(text: str) -> str:
    """A module's text, its places and numbers renamed by the order they first appear in."""
    seen: dict[str, dict[str, int]] = {"place": {}, "number": {}}
    return renamed(text, lambda kind, value: str(seen[kind].setdefault(value, len(seen[kind]))))


def statements(text: str) -> list[str]:
    """A module's statements: a cell with all its lines, or one line, each behind its attributes."""
    found, lines, in_cell = [], [], False
    for line in text.split("\n"):
        lines.append(line)
        in_cell = line != "  end" and (in_cell or line.startswith("  cell "))
        if not in_cell and not line.startswith("  attribute "):
            found.append("\n".join(lines))
            lines = []
    return found + lines


def in_any_order(text: str) -> Counter[str] | None:
    """A module's statements, each place and number named by the statements that hold it. Equal results are one netlist,
    for the names pair the numbers of both one to one. Two with the same name are a tie. When each stands alone in its
    statements, such as a leftover wire, either pairing is right; when two share a statement, the result is None."""
    parts = []
    for part in statements(text):
        held: set[tuple[str, str]] = set()
        renamed(part, lambda kind, value: held.add((kind, value)) or "")
        parts.append((part, held))
    names: dict[tuple[str, str], str] = {}
    known = -1
    while known < len(set(names.values())):
        known = len(set(names.values()))
        uses: dict[tuple[str, str], list[str]] = defaultdict(list)
        for part, held in parts:
            for this in held:
                uses[this].append(renamed(
                    part, lambda kind, value: "this" if (kind, value) == this else names.get((kind, value), "")))
        # its last name goes in too, so that two that were told apart stay apart
        names = {this: hashlib.sha256(repr((names.get(this), sorted(where))).encode()).hexdigest()
                 for this, where in uses.items()}
    many = Counter(names.values())
    if any(sum(many[names[this]] > 1 for this in held) > 1 for _, held in parts):
        return None
    return Counter(renamed(part, lambda kind, value: names[kind, value]) for part, _ in parts)


def same_module(before: str, after: str) -> bool:
    """True when two modules are the same netlist but for Yosys's own numbers, places and order of the statements."""
    if in_order(before) == in_order(after):
        return True
    parts = in_any_order(before)
    return parts is not None and parts == in_any_order(after)


def rtlil_modules(text: str, source: str) -> dict[str, str]:
    """Every module of a file `write_rtlil` wrote, with its attributes but without those of the source places."""
    modules: dict[str, str] = {}
    name, body = None, []
    for line in text.splitlines():
        if line.lstrip().startswith("attribute \\src "):
            continue
        if name is not None and line == "end":
            modules[name], name, body = "\n".join(body), None, []
        elif name is None and line.startswith("module "):
            name = line.split(None, 1)[1].strip()
            if name in modules:
                raise NoEvidence(f"{source}: module {name} twice")
        elif (port := DECLARED.match(line)) and CALL.search(port[1]):
            raise NoEvidence(f"{source}: module {name}: the port {port[1]} is named like a function's numbered call")
        elif name is not None or line.startswith("attribute "):
            body.append(line)
        elif line and not line.startswith(("#", "autoidx ")):
            raise NoEvidence(f"{source}: not a line of an RTLIL file: {line[:80]}")
    if name is not None or not modules:
        raise NoEvidence(f"{source}: no module, or the last one is cut")
    return modules


def mapped_cells(text: str, source: str) -> tuple[dict[str, int], dict[str, int], int, int]:
    """From `stat -json`: each module's instances, its own cells times them, the flip-flops, the design's total."""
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
    return dict(copies), cells, flops, total


def side_of(il: str, il_source: str, stats: str, stats_source: str) -> Side:
    """The two files of one run, which must speak of the same modules."""
    side = Side(rtlil_modules(il, il_source), *mapped_cells(stats, stats_source))
    apart = {name.lstrip("\\") for name in side.modules} ^ set(side.copies)
    if apart:
        raise NoEvidence(f"{il_source} and {stats_source} do not hold the same modules: {', '.join(sorted(apart)[:3])}")
    return side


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
        elif not same_module(before, after):
            problems.append(f"{name}: not the same before gates are mapped, and --moved does not name it")
        many, now = base.copies.get(name, 0), head.copies.get(name, 0)
        if before is not None and after is not None and many != now:
            problems.append(f"{name}: {many} instance(s), then {now}, and --moved does not name it")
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
    try:
        return census_elab.pins()
    except census_elab.CensusError as error:
        raise NoEvidence(str(error)) from error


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
    return side_of(text, str(il), stats[0].read_text(), str(stats[0]))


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
  wire \\f$func$/tmp/a/x.v:5$12.x
  attribute \\style "style$1"
  cell \\leaf \\u_leaf
    connect \\y$1 \\f$func$/tmp/a/x.v:5$12.x
    connect \\y$2 \\n$1
  end
  cell $mem_v2 $auto$proc_rom.cc:1:rom$40
    parameter \\MEMID "$auto$proc_rom.cc:1:rom$41"
  end
end
"""
#: The same module from another run: other numbers, another directory, other lines.
RTLIL_AGAIN = RTLIL.replace("$12", "$408").replace("$31", "$77").replace("$40", "$90").replace("$41", "$91").replace(
    "/tmp/a/x.v:5", "/tmp/b/x.v:8")
ADDER, INVERTER = (RTLIL[RTLIL.index(first):RTLIL.index(after)] for first, after in (
    ("  cell $add", "  cell $not"), ("  cell $not", "  wire \\f$func")))
#: The same module when Yosys took its cells in the other order.
RTLIL_TURNED = RTLIL.replace(ADDER + INVERTER, INVERTER + ADDER)
#: Two wires of Yosys's own that nothing uses: a tie, but either pairing is right.
LEFTOVERS = "  wire $procmux$50_Y\n  wire $procmux$51_Y\n"
#: A module that a change did not touch, from both sides of that change, its cells in another order.
REAL_PAIR = tuple(REPO / "scripts/proof_fixtures/cells_order" / f"{side}.il" for side in ("base", "head"))
#: Changes of the second one, as (what, text, its replacement).
REAL_CHANGES = (("a wire taken from another cell", "connect \\A $or$/tmp/head/milan_datapath.v:34045$234136_Y",
                 "connect \\A $or$/tmp/head/milan_datapath.v:34022$234125_Y"),
                ("a comparison inverted", "cell $eq $eq$/tmp/head/milan_datapath.v:34060$234141",
                 "cell $ne $eq$/tmp/head/milan_datapath.v:34060$234141"),
                ("a constant changed", "connect \\B 2'11", "connect \\B 2'10"))
#: Changes of one module that must each be seen, as (what, text, its replacement).
CHANGES = (("a cell of another type", "cell $not", "cell $neg"),
           ("another width", "\\Y_WIDTH 4", "\\Y_WIDTH 5"),
           ("a connection to another wire", "connect \\A \\a", "connect \\A $add$/tmp/a/x.v:5$12_Y"),
           ("a running number that no longer ties two names", "connect \\A $add$/tmp/a/x.v:5$12_Y",
            "connect \\A $add$/tmp/a/x.v:5$13_Y"),
           ("a source place that no longer ties two names", "connect \\A $add$/tmp/a/x.v:5$12_Y",
            "connect \\A $add$/tmp/a/x.v:6$12_Y"),
           ("an attribute of the module", "attribute \\keep 1\n", ""),
           ("another parameter hash that starts with digits", "$paramod$67a0ea", "$paramod$68a0ea"),
           ("another port with a number in its declared name", "connect \\y$2 ", "connect \\y$3 "),
           ("another declared wire with a number in its name", "\\n$1", "\\n$2"),
           ("a string with a number", '"style$1"', '"style$2"'))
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
#: A second `box` beside the first, each giving two bits of y: more cells, in a module the move does not name.
SECOND_BOX = MOVE.replace("  box #(.W(4)) u_box (.clk(clk), .a(a), .b(b), .y(y));\n",
                          "  wire [3:0] y0, y1;\n  assign y = {y1[3:2], y0[1:0]};\n"
                          "  box #(.W(4)) u_box (.clk(clk), .a(a), .b(b), .y(y0));\n"
                          "  box #(.W(4)) u_box2 (.clk(clk), .a(a), .b(b), .y(y1));\n")
#: `box` with a child that has two outputs, told apart by the number in their names; and the same on the other one.
LEAF = """module leaf(input [3:0] a, output [3:0] \\y$1 , \\y$2 );
  assign \\y$1 = a;
  assign \\y$2 = ~a;
endmodule
"""


def with_leaf(text: str, port: str) -> str:
    """`text` with a `leaf` in its `box`, whose output `port` is the one used."""
    return LEAF + text.replace("  always @(posedge clk) y <= a & ~b;\n",
                               f"  wire [3:0] n;\n  leaf u_leaf (.a(a), .\\{port} (n));\n"
                               "  always @(posedge clk) y <= n & ~b;\n")


def with_input(text: str, port: str) -> str:
    """`text` with the input `a` of its `box` under the name `port`."""
    return text.replace("a, b, output reg [W-1:0] y", f"{port}, b, output reg [W-1:0] y").replace(
        "y <= a & ~b", f"y <= {port} & ~b").replace("u_box (.clk(clk), .a(a)", f"u_box (.clk(clk), .{port}(a)")


#: run.sh as this tool uses it, for one Verilog file. STUB_SV2V is the version it says it used.
STUB = """#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")/../.." && pwd)"
[ "$1 $2 $3 $4" = "--top milan_datapath --no-structural --cache" ]
mkdir -p "$5/entry"
echo "   sv2v: sv2v $STUB_SV2V (a stand-in)"
yosys -q -p "read_verilog $here/top.v; $YOSYS_SYNTH -top $2; tee -q -o $5/entry/stat.json stat -top $2 -json"
[ ! -e "$here/cut" ] || sed -i '/^module .*sum$/,$d' "$5/../premap.il"
"""


def _refused(reader: object, *args: object) -> bool:
    """True when `reader` finds no evidence in its arguments."""
    try:
        reader(*args)
    except NoEvidence:
        return True
    return False


def _side(text: str, cells: dict[str, int], total: int = 100_000, copies: int = 1) -> Side:
    """A side made of one RTLIL text and cell counts; the rest of its total lies in no module."""
    modules = rtlil_modules(text, "fixture")
    return Side(modules, {name.lstrip("\\"): copies for name in modules}, cells, 0, total)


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


def _rings(*links: tuple[int, int]) -> str:
    """RTLIL with one inverter of Yosys's own for each (input, output)."""
    cells = "".join(f"  cell $not $auto$ring$9{source}\n    connect \\A $ring${source}_Y\n"
                    f"    connect \\Y $ring${sink}_Y\n  end\n" for source, sink in links)
    return RTLIL.replace("  cell $add", cells + "  cell $add")


def _order_arms(arms: Arms) -> None:
    """An equal module whose cells stand in another order passes; a change of it, or a tie that matters, does not."""
    def refused(before: str, after: str) -> bool:
        """The verdict on an untouched module whose text in order differs."""
        if in_order(before) == in_order(after):
            raise ValueError("a case of this list must differ in order")
        return bool(judge(_side(before, {}), _side(after, {}), [])[1])
    arms.check("cells in another order are no difference", not refused(RTLIL, RTLIL_TURNED))
    for what, old, new in CHANGES:
        arms.check(f"cells in another order: {what} is refused", refused(RTLIL, RTLIL_TURNED.replace(old, new, 1)))
    before, after = (path.read_text() for path in REAL_PAIR)
    arms.check("the real pair is no difference", not refused(before, after))
    for what, old, new in REAL_CHANGES:
        arms.check(f"the real pair: {what} is refused", after.count(old) == 1 and refused(
            before, after.replace(old, new)))
    arms.check("two leftover wires, each alone in its statement, are no difference", not refused(
        *(text.replace("  cell $add", LEFTOVERS + "  cell $add") for text in (RTLIL, RTLIL_TURNED))))
    two_rings = (1, 2), (2, 1), (3, 4), (4, 3)
    arms.check("two rings of inverters that became one are refused", refused(
        _rings(*two_rings), _rings((1, 2), (2, 3), (3, 4), (4, 1))))
    arms.check("a tie that shares a statement is refused, though the module is equal", refused(
        _rings(*two_rings), _rings((1, 2), (3, 4), (2, 1), (4, 3))))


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
    arms.check("two instances of a module count twice", mapped_cells(json.dumps(stat), "s") == (
        {"milan_datapath": 1, "box": 2}, {"milan_datapath": 3, "box": 10}, 8, 13))
    whole = "module \\milan_datapath\nend\nmodule \\box\nend\n"
    arms.check("two files that hold the same modules are evidence",
               side_of(whole, "il", json.dumps(stat), "s").copies == {"milan_datapath": 1, "box": 2})
    arms.check("a design cut before its last module is no evidence",
               _refused(side_of, whole[:whole.index("module \\box")], "il", json.dumps(stat), "s"))
    more = judge(_side(RTLIL, {}), _side(RTLIL_AGAIN, {}, copies=2), [])[1]
    arms.check("another number of instances of an untouched module is refused", "1 instance(s), then 2" in str(more),
               str(more))
    stat["design"]["num_cells"] = 14
    arms.check("modules that do not add up to the total are no evidence", _refused(mapped_cells, json.dumps(stat), "s"))
    arms.check("a report without the top is no evidence", _refused(mapped_cells, '{"design": {}, "modules": {}}', "s"))


def _pin_arm(arms: Arms) -> None:
    """A workflow that pins no release is no evidence, exit 2, not a refused move."""
    pins()  # puts the census reader on the path
    import census_elab
    census_elab.pins.cache_clear()
    said = io.StringIO()
    with tempfile.TemporaryDirectory(prefix="compare_cells.") as scratch, contextlib.redirect_stderr(said):
        workflow = Path(scratch, "rtl-fast.yml")
        workflow.write_text("jobs: {}\n")
        with mock.patch.multiple(census_elab, WORKFLOW=workflow, REPO=Path(scratch)):
            status = compare(REPO, REPO, [TOP], Path(scratch, "work"))
    arms.check("a workflow that pins no sv2v: exit 2", status == 2 and "NO EVIDENCE" in said.getvalue(),
               f"exit {status}: {said.getvalue()}")


def _run_arms(arms: Arms) -> None:
    """The whole tool on two small checkouts: a move passes; a change beside it and another tool version do not."""
    if not arms.needs("the whole tool on two small checkouts", "yosys", "bash"):
        return
    pinned, both = pins(), ["milan_datapath", "sum"]
    leaf = with_leaf(PARENT, "y$1")
    # Numbers no cell here has: one that is also a cell's differs by that alone.
    called = [with_input(text, f"\\f$func$/src/a.v:5${number}.a ") for number, text in ((901, PARENT), (902, MOVE))]
    cases = (("a move", PARENT, MOVE, both, pinned[0], 0),
             ("a move whose new child --moved leaves out", PARENT, MOVE, ["milan_datapath"], pinned[0], 1),
             ("a move that also changes a module beside it", PARENT, MOVE.replace("a & ~b", "a | ~b"), both,
              pinned[0], 1),
             ("a move that also gives that module another parameter", PARENT, MOVE.replace(".W(4)", ".W(3)"), both,
              pinned[0], 1),
             ("a move that also adds a second instance of that module", PARENT, SECOND_BOX, both, pinned[0], 1),
             ("a move beside a module with numbered ports", leaf, with_leaf(MOVE, "y$1"), both, pinned[0], 0),
             ("a move that also takes that module's other numbered port", leaf, with_leaf(MOVE, "y$2"), both, pinned[0],
              1),
             ("a move with a port named like a numbered call", *called, both, pinned[0], 2),
             ("a move whose design before mapping is cut", PARENT, MOVE, both, pinned[0], 2),
             ("the move with another sv2v", PARENT, MOVE, both, pinned[0] + "0", 2),
             ("a head Yosys refuses", PARENT, MOVE + "module", both, pinned[0], 2))
    for name, base, head, moved, sv2v, wanted in cases:
        with tempfile.TemporaryDirectory(prefix="compare_cells.") as scratch:
            for side, text in (("p", base), ("c", head)):
                stub = Path(scratch, side, "syn/yosys/run.sh")
                stub.parent.mkdir(parents=True)
                stub.write_text(STUB)
                Path(scratch, side, "top.v").write_text(text)
            if "is cut" in name:
                Path(scratch, "c", "cut").touch()
            done = subprocess.run(
                [sys.executable, __file__, "--base", f"{scratch}/p", "--head", f"{scratch}/c", "--work", f"{scratch}/w",
                 "--moved", *moved], env={**os.environ, "STUB_SV2V": sv2v}, capture_output=True, text=True, check=False)
        arms.check(f"{name}: exit {wanted}", done.returncode == wanted,
                   f"exit {done.returncode}: {done.stdout}{done.stderr}")


def selftest(require_tools: bool = False) -> int:
    """Equal modules pass; every planted change beside a move, count beyond the limit and foreign tool is refused."""
    arms = Arms("compare_cells", require_tools)
    _text_arms(arms)
    _order_arms(arms)
    _count_arms(arms)
    arms.check("a run that names no sv2v is no evidence", _refused(require_pin, "sv2v", None, "v1", "log"))
    arms.check("another version is no evidence", _refused(require_pin, "sv2v", "v2", "v1", "log"))
    _pin_arm(arms)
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
