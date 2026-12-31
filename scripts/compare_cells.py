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

How it works. In each checkout, syn/yosys/run.sh synthesises milan_datapath,
or the top that --top names, fresh, and Yosys writes the design out just before it maps gates. Then:

  untouched modules  every module not named by --moved must be the same text on
                     both sides before gates are mapped, and be used as many
                     times. Only the running numbers and the source places in
                     Yosys's own names are renamed, each one in the order it
                     appears, so two names never become one. Declared names,
                     ports, parameters, attributes and strings stay as they are.
                     Yosys can write an equal module in another way: its cells
                     or the inputs of a reduction in another order, or a cell
                     under another of its own names. netlist_pairing.py then
                     searches for a pairing of these names and checks that both
                     sides are the same with it;
  touched modules    their cells after mapping, all instances together, may
                     differ by at most 0.1 % of the parent's whole count;
  tools              both sides must use the sv2v and the Yosys that
                     .github/workflows/rtl-fast.yml pins. run.sh puts
                     ~/.local/bin first in PATH, so another sv2v is easily used.
                     This tool looks for the pinned ones there and in PATH, and
                     gives both sides a HOME that holds these two. It refuses
                     before it starts when one is missing;
  files              the design before mapping must hold every module of the
                     statistics, so a cut file is no evidence.

The whole count, the flip-flops and the untouched modules that were mapped
another way are printed, not judged. The gates of the FPGA build decide
whether the design fits.

Usage:

    python3 scripts/compare_cells.py --base ../parent --head . --moved milan_datapath KL_map_records
    python3 scripts/compare_cells.py --base ../parent --head . --top KL_mbx --moved KL_mbx_rx
    python3 scripts/compare_cells.py --selftest

Name another top when milan_datapath does not hold the module: it has no
mailbox, but KL_mbx does. `syn/yosys/run.sh --list` prints the tops.

Both sides run at once, for about 15 minutes and 3 GB each. Exit 0 = passed;
1 = refused; 2 = a run failed, a tool is not the pinned one or a file cannot be read.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import netlist_pairing  # noqa: E402
from netlist_pairing import SearchEnded, one_netlist  # noqa: E402
from proof_selftest import Arms  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
#: What run.sh synthesises unless --top names another of its tops.
TOP = "milan_datapath"
#: The most the touched modules may differ by, as a part of the parent's whole count.
LIMIT = 0.001
#: run.sh's synthesis in two parts, with the design written out between them; run.sh appends `-top <top>`.
SYNTH = "synth -run begin:fine -top {top}; write_rtlil {il}; synth -run fine:"
#: A name in a line of RTLIL: `\\` starts a declared one, `$` one of Yosys's own.
NAME = re.compile(r"[\\$]\S+")
#: The two things in a name of Yosys's own that differ between equal modules: a source place and a running number.
RUNNING = re.compile(r"(?<=\$)(?P<place>/[^\s$:]+:[\d.\-]+)|\$(?P<number>\d+)(?![0-9A-Za-z])")
#: The same two where Yosys gives a function's locals a name for each call: `\\f$func$<place>$<number>.x`.
CALL = re.compile(r"(?<=\$func\$)(?P<place>/[^\s$:]+:[\d.\-]+)\$(?P<number>\d+)(?=\.)")
#: A module's port; its name comes last, behind `signed` for one. One whose name holds such a part is refused.
PORT = re.compile(r"  wire (?:\S+ )*(?:input|output|inout) \d+ (?:\S+ )*(\S+)$")
#: A line whose names stay as they are, also that of a cell with a declared name; and the start of one that stays: a
#: cell's type, the port a `connect` names.
LITERAL = re.compile(r"\s*(?:attribute|parameter) |  cell \S+ \\")
LITERAL_START = re.compile(r"  cell \S+ |    connect \S+ ")
#: The one parameter that can hold a name of Yosys's own: a memory cell's, for a memory that Yosys made.
MEMORY_CELL = "  cell $mem"
MEMORY_ID = '    parameter \\MEMID "$'
#: Stands around every replaced place and number. No file that Yosys writes holds it, so nothing written as it is can
#: ever equal something replaced; a file that does hold it is refused.
MARK = "\x01"
#: A line that starts a statement, or its attributes, in a module whose statements mean the same in any order.
UNORDERED = re.compile(r"attribute |  (?:attribute|parameter|wire|cell|connect) ")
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


def varying(name: str) -> re.Pattern[str]:
    """What finds the places and numbers of one name; in a declared one, only those of a function's call."""
    return RUNNING if name.startswith("$") else CALL


def renamed(text: str, stand_in: Callable[[str, str], str]) -> str:
    """RTLIL lines, each source place and running number in Yosys's own names replaced by `stand_in("place" or
    "number", it)` between two MARKs. A specialised module's name holds neither: its hash stands for the parameters."""

    def replaced(kind: str, value: str | None) -> str:
        """What stands for one place or number; nothing where there is none."""
        return f"{MARK}{kind} {stand_in(kind, value)}{MARK}" if value else ""

    def rename(match: re.Match[str]) -> str:
        """What stands for one place, one number, or a place and its number."""
        return replaced("place", match["place"]) + replaced("number", match["number"])

    def name(match: re.Match[str]) -> str:
        """One name with its places and numbers replaced."""
        return match[0] if match[0].startswith("$paramod") else varying(match[0]).sub(rename, match[0])

    lines, in_memory = [], False
    for line in text.split("\n"):
        if line.startswith("  cell "):
            in_memory = line.startswith(MEMORY_CELL)
        if LITERAL.match(line) and not (in_memory and line.startswith(MEMORY_ID)):
            lines.append(line)
            continue
        start = LITERAL_START.match(line)
        kept = start[0] if start else ""
        lines.append(kept + NAME.sub(name, line[len(kept):]))
    return "\n".join(lines)


def in_order(text: str) -> str:
    """A module's text, its places and numbers renamed by the order they first appear in."""
    seen: dict[str, dict[str, int]] = {"place": {}, "number": {}}
    return renamed(text, lambda kind, value: str(seen[kind].setdefault(value, len(seen[kind]))))


def difference(before: str, after: str) -> str:
    """Why two modules do not count as one netlist; nothing when they do, whatever names and order Yosys gave its own
    wires and cells."""
    if in_order(before) == in_order(after):
        return ""
    try:
        return "" if one_netlist(before, after) else "not the same before gates are mapped"
    except SearchEnded:
        return f"not decided, the search for a pairing of Yosys's names ended after {netlist_pairing.TRIES} steps"


def rtlil_modules(text: str, source: str) -> dict[str, str]:
    """Every module of a file `write_rtlil` wrote, with its attributes but without those of the source places. A module
    with another statement than a wire, a cell or a connection is no evidence, for the order can have a meaning in it:
    the last assignment of a `process` wins."""
    if MARK in text:
        raise NoEvidence(f"{source}: holds the control character {MARK!r}, which stands for a replaced number here")
    modules: dict[str, str] = {}
    name, body, in_cell = None, [], False
    for line in text.split("\n"):
        if line.lstrip().startswith("attribute \\src "):
            continue
        if name is not None and line == "end" and not in_cell:
            modules[name], name, body = "\n".join(body), None, []
        elif name is None and line.startswith("module "):
            name = line.split(None, 1)[1].strip()
            if name in modules:
                raise NoEvidence(f"{source}: module {name} twice")
        elif (port := PORT.match(line)) and varying(port[1]).search(port[1]):
            raise NoEvidence(f"{source}: module {name}: the port {port[1]} is named like one of Yosys's own numbers")
        elif name is not None or line.startswith("attribute "):
            if not in_cell and not UNORDERED.match(line):
                raise NoEvidence(f"{source}: module {name}: not a wire, a cell or a connection: {line[:80]}")
            in_cell = line != "  end" and (in_cell or line.startswith("  cell "))
            body.append(line)
        elif line and not line.startswith(("#", "autoidx ")):
            raise NoEvidence(f"{source}: not a line of an RTLIL file: {line[:80]}")
    if name is not None or not modules:
        raise NoEvidence(f"{source}: no module, or the last one is cut")
    return modules


def mapped_cells(text: str, source: str, top: str = TOP) -> tuple[dict[str, int], dict[str, int], int, int]:
    """From `stat -json`: each module's instances, its own cells times them, the flip-flops, the design's total."""
    try:
        report = json.loads(text)
        total = report["design"]["num_cells"]
        own = {name.lstrip("\\"): entry["num_cells"] for name, entry in report["modules"].items()}
        kinds = {name.lstrip("\\"): entry["num_cells_by_type"] for name, entry in report["modules"].items()}
        copies: Counter[str] = Counter()
        waiting = [(top, 1)]
        while waiting:
            name, many = waiting.pop()
            copies[name] += many
            waiting += [(kind.lstrip("\\"), many * count) for kind, count in kinds[name].items()
                        if kind.lstrip("\\") in own]
        cells = {name: own[name] * many for name, many in copies.items()}
        flops = sum(count * many for name, many in copies.items() for kind, count in kinds[name].items()
                    if FLOP.match(kind))
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise NoEvidence(f"{source}: not a Yosys stat -json report of {top} ({error!r})") from error
    if not total or sum(cells.values()) != total:
        raise NoEvidence(f"{source}: the modules add up to {sum(cells.values())} cells, not {total}")
    return dict(copies), cells, flops, total


def side_of(il: str, il_source: str, stats: str, stats_source: str, top: str = TOP) -> Side:
    """The two files of one run, which must speak of the same modules."""
    side = Side(rtlil_modules(il, il_source), *mapped_cells(stats, stats_source, top))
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
        elif why := difference(before, after):
            problems.append(f"{name}: {why}, and --moved does not name it")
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


def installed(tool: str) -> dict[str, str]:
    """Every `tool` in ~/.local/bin and in PATH, in that order: its path and the version it says."""
    found = {}
    for folder in [str(Path.home() / ".local/bin"), *os.get_exec_path()]:
        path = Path(folder, tool)
        if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
            continue
        try:
            said = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=60, check=False).stdout
        except (OSError, subprocess.TimeoutExpired):
            said = ""
        version = re.match(rf"{tool} v?(\d\S*)", said, re.I)
        found[str(path)] = version[1] if version else "of an unknown version"
    return found


def pinned_home(home: Path, pinned: tuple[str, str]) -> list[str]:
    """Make `home` a HOME in which run.sh finds the pinned sv2v and Yosys first; their own paths.

    The base's run.sh is as old as the base, so the choice is made here and not by an option of run.sh."""
    chosen = {}
    for tool, version in zip(("sv2v", "yosys"), pinned):
        found = installed(tool)
        right = [path for path, said in found.items() if said == version.lstrip("v")]
        if not right:
            there = ", ".join(f"{path} {said}" for path, said in found.items())
            raise NoEvidence(f"CI pins {tool} {version}, and PATH and ~/.local/bin hold {there or 'none'}")
        chosen[tool] = right[0]
    folder = home / ".local/bin"
    folder.mkdir(parents=True)
    for tool, path in chosen.items():
        # A script and not a link: a tool may look for its own files beside the name it was started by.
        (folder / tool).write_text(f'#!/bin/sh\nexec {shlex.quote(path)} "$@"\n')
        (folder / tool).chmod(0o755)
    return list(chosen.values())


def start(checkout: Path, work: Path, top: str, home: Path) -> subprocess.Popen[bytes]:
    """run.sh of one checkout, started with this HOME, with every file it leaves under `work`."""
    work.mkdir(parents=True)
    il = work / "premap.il"
    if re.search(r"[\s;\"']", str(il)):
        raise NoEvidence(f"{il}: Yosys cannot take a path with a blank, a quote or a semicolon")
    with open(work / "run.log", "wb") as log:
        return subprocess.Popen(
            ["bash", str(checkout / "syn/yosys/run.sh"), "--top", top, "--no-structural",
             "--cache", str(work / "cache")],
            cwd=checkout, env={**os.environ, "HOME": str(home), "YOSYS_SYNTH": SYNTH.format(top=top, il=il)},
            stdout=log, stderr=subprocess.STDOUT)


def read_side(work: Path, pinned: tuple[str, str], top: str) -> Side:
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
    return side_of(text, str(il), stats[0].read_text(), str(stats[0]), top)


def compare(base: Path, head: Path, moved: list[str], work: Path, top: str = TOP) -> int:
    """Synthesise both checkouts, print the report and the verdict; exit status 0, 1 or 2."""
    try:
        pinned = pins()
        tools = pinned_home(work.resolve() / "home", pinned)
        runs = {side: start(checkout.resolve(), work / side, top, work.resolve() / "home")
                for side, checkout in (("base", base), ("head", head))}
        failed = [side for side, run in runs.items() if run.wait() != 0]
        if failed:
            raise NoEvidence(f"syn/yosys/run.sh failed for the {' and the '.join(failed)}; its log is under {work}")
        report, problems = judge(
            read_side(work / "base", pinned, top), read_side(work / "head", pinned, top), moved)
    except (NoEvidence, OSError) as error:
        print(f"NO EVIDENCE: {error}", file=sys.stderr)
        return 2
    for line in [f"tools: {', '.join(tools)}", *report]:
        print(line)
    for problem in problems:
        print(f"REFUSED: {problem}")
    print(f"cells: {'refused' if problems else 'passed'}, top {top}, sv2v {pinned[0]}, Yosys {pinned[1]}")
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
    parameter \\MEMID "$7"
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
LEFTOVERS = "  wire $procmux$50_Y\n", "  wire $procmux$51_Y\n"
#: A process, whose two assignments cannot change places.
PROCESS = "  process $proc$/tmp/a/x.v:7$60\n    assign \\n $0\\n\n    assign \\n \\a\n  end\n"
#: A module that a change did not touch, from both sides of that change, its cells in another order.
REAL_PAIR = tuple(REPO / "scripts/proof_fixtures/cells_order" / f"{side}.il" for side in ("base", "head"))
#: Changes of the second one, as (what, text, its replacement).
REAL_CHANGES = (("a wire taken from another cell", "connect \\A $or$/tmp/head/milan_datapath.v:34045$234136_Y",
                 "connect \\A $or$/tmp/head/milan_datapath.v:34022$234125_Y"),
                ("a comparison inverted", "cell $eq $eq$/tmp/head/milan_datapath.v:34060$234141",
                 "cell $ne $eq$/tmp/head/milan_datapath.v:34060$234141"),
                ("a constant changed", "connect \\B 2'11", "connect \\B 2'10"))
#: Two real modules with instances whose names something else reads.
INSTANCES = REPO / "scripts/proof_fixtures/cells_instances/base.il"
#: A module that a change did not touch. Yosys took the inputs of some of its reductions in another order and kept the
#: other one of two equal cells.
NAMED_PAIR = tuple(REPO / "scripts/proof_fixtures/cells_names" / f"{side}.il" for side in ("base", "head"))
#: Two inputs of two of its reductions, in the head.
GRANT, SCAN = "$logic_and$/tmp/head/KL_mbx.v:1236$3226_Y", "$logic_and$/tmp/head/KL_mbx.v:1166$3136_Y"
#: Changes of the second one, as (what, ((text, its replacement), ...)), each at the first place that holds the text.
NAMED_CHANGES = (
    ("an input lost from a reduction", ((f"{{ {GRANT} \\st_r [5] }}", "{ \\st_r [5] }"),)),
    ("an input of a reduction that stands there twice, in place of another",
     ((f"{{ {GRANT} \\st_r [5] }}", "{ \\st_r [5] \\st_r [5] }"),)),
    ("another bit in a reduction", ((f"{{ {GRANT} \\st_r [5] }}", f"{{ {GRANT} \\st_r [4] }}"),)),
    ("two of Yosys's own wires that changed places", ((f"{{ {GRANT} \\st_r [5] }}", f"{{ {SCAN} \\st_r [5] }}"),
                                                      (f"{{ {SCAN} \\st_r [3] }}", f"{{ {GRANT} \\st_r [3] }}"))),
    ("the direction of a port", (("wire input 12 \\tx_ready_i", "wire output 12 \\tx_ready_i"),)),
    ("two ports that changed places", (("wire input 1 \\clk_i", "wire input 2 \\clk_i"),
                                       ("wire input 2 \\rst_n", "wire input 1 \\rst_n"))),
    ("the width of a port", (("wire width 10 output 9 ", "wire width 11 output 9 "),)),
    ("an initial value", (("  wire output 14 \\", "  attribute \\init 1'1\n  wire output 14 \\"),)),
    ("a reset value", (("\\SRST_VALUE 3'000", "\\SRST_VALUE 3'001"),)),
    ("a constant at a multiplexer", ((f"connect \\B 1'1\n    connect \\S {GRANT}",
                                      f"connect \\B 1'0\n    connect \\S {GRANT}"),)))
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
           ("a string with a number", '"style$1"', '"style$2"'),
           ("a memory's name in a cell that is no memory", '\\MEMID "$7"', '\\MEMID "$8"'))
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
#: Another top beside the first, with a child of its own.
OTHER_TOP = """module gate(input a, b, output y);
  assign y = a & b;
endmodule
module other_top(input a, b, output y);
  gate u_gate (.a(a), .b(b), .y(y));
endmodule
"""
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


#: Two names a designer may give, though Yosys names a function's locals like this.
FIRST, SECOND = "\\f$func$/a.v:5$12.x ", "\\f$func$/a.v:5$13.x "
#: A name a designer may give too. It is what FIRST would become if a replaced number had no mark of its own.
LOOKALIKE = "\\f$func$@0$#0.x "
#: A buffer and an inverter with these names, and a top whose `box` is not part of any move.
TWO_LEAVES = f"""module {FIRST}(input a, output y);
  assign y = a;
endmodule
module {SECOND}(input a, output y);
  assign y = ~a;
endmodule
module milan_datapath(input a, output y, z);
  box u_box (.a(a), .y(y), .z(z));
endmodule
module box(input a, output y, z);
"""


def leaves(*lines: str) -> str:
    """TWO_LEAVES with these instances in its `box`."""
    return TWO_LEAVES + "".join(f"  {line}\n" for line in lines) + "endmodule\n"


def signed_box(first: str, second: str, outputs: str) -> str:
    """A `box` with these two signed inputs. The inverse of FIRST drives the first of `outputs`, then that of SECOND the
    other."""
    return (f"module box(input signed {first}, input signed {second}, output y, z);\n"
            f"  assign {outputs[0]} = ~{FIRST};\n  assign {outputs[1]} = ~{SECOND};\nendmodule\n"
            f"module milan_datapath(input a, output y, z);\n"
            f"  box u_box (.{FIRST}(a), .{SECOND}(~a), .y(y), .z(z));\nendmodule\n")


def gated_box(for_y: str, for_z: str) -> str:
    """A `box` with the input LOOKALIKE and its inverse FIRST; these two, each gated by b, drive y and z. The parameter
    keeps the first replaced number free."""
    return (f"module box #(parameter MEMID=\"$88\") (input {LOOKALIKE}, input b, output y, z);\n"
            f"  wire {FIRST};\n  assign {FIRST} = ~{LOOKALIKE};\n"
            f"  assign y = {for_y} & b;\n  assign z = {for_z} & b;\nendmodule\n"
            f"module milan_datapath(input a, output y, z);\n"
            f"  box u_box (.{LOOKALIKE}(a), .b(1'b1), .y(y), .z(z));\nendmodule\n")


def text_box(parameters: str) -> str:
    """A `box` with these parameters, which it does not use."""
    return (f"module box #({parameters}) (input a, output y);\n  assign y = ~a;\nendmodule\n"
            "module milan_datapath(input a, output y);\n  box u_box (.a(a), .y(y));\nendmodule\n")


#: run.sh as this tool uses it, for one Verilog file. It takes its tools as run.sh does, and says that it used the
#: sv2v it finds, or the version in STUB_SV2V.
STUB = """#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")/../.." && pwd)"
[ "$1 $3 $4" = "--top --no-structural --cache" ]
export PATH="$HOME/.local/bin:$PATH"
touch "$here/started"
mkdir -p "$5/entry"
echo "   sv2v: ${STUB_SV2V:-$(sv2v --version)} (a stand-in)"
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
    next_line, line_separator = (RTLIL.replace('"style$1"', f'"style{character}"') for character in "\x85\u2028")
    arms.check("two strings that differ in a character that ends a line are not the same",
               bool(judge(_side(next_line, {}), _side(line_separator, {}), [])[1]))
    changed = RTLIL.replace("cell $not", "cell $neg")
    arms.check("the same change in a module --moved names is not", judge(base, _side(changed, {}), ["box"])[1] == [])
    arms.check("a name --moved gives and no side has is refused", bool(judge(base, base, ["box", "bix"])[1]))
    for what, text in (("a cut file", RTLIL[:-4]), ("a file without a module", "# Generated by Yosys 0.66\n"),
                       ("a cell without its end", RTLIL.removesuffix("  end\nend\n") + "end\n"),
                       ("another kind of file", "module box(input a);\nendmodule\n"),
                       ("a module twice", RTLIL + RTLIL), ("a process", _with(PROCESS)),
                       ("a file that holds the mark of a replaced number", RTLIL.replace("style", MARK))):
        arms.check(f"{what} is no evidence", _refused(rtlil_modules, text, "fixture"))


def _wire(number: int) -> str:
    """The name of a planted wire of Yosys's own."""
    return f"$planted${number}_Y"


def _cell(kind: str, output: int, **inputs: str) -> str:
    """A planted cell of Yosys's own that drives the wire `output`."""
    pins = "".join(f"    connect \\{pin} {wire}\n" for pin, wire in inputs.items())
    return f"  cell ${kind} $auto$planted$9{output}\n{pins}    connect \\Y {_wire(output)}\n  end\n"


def _ring(*cells: tuple[str, int, int]) -> str:
    """RTLIL with one-input cells that drive each other, each as (kind, output, input)."""
    return _with(*(_cell(kind, output, A=_wire(source)) for kind, output, source in cells))


def _with(*added: str) -> str:
    """RTLIL with these statements before its first cell."""
    return RTLIL.replace("  cell $add", "".join(added) + "  cell $add")


def _loads(third: int, fourth: int) -> list[str]:
    """Two equal chains of inverters behind \\a and \\b, their ends 3 and 4 read by an AND each and an OR each."""
    return [_cell("not", 1, A="\\a"), _cell("not", 2, A="\\b"),
            _cell("not", 3, A=_wire(1)), _cell("not", 4, A=_wire(2)),
            _cell("and", 5, A=_wire(3), B="\\c"), _cell("and", 6, A=_wire(4), B="\\c"),
            _cell("or", 7, A=_wire(third), B="\\c"), _cell("or", 8, A=_wire(fourth), B="\\c"),
            *(f"  connect \\y{number} {_wire(number)}\n" for number in range(5, 9))]


def _registers(first: str, second: str) -> list[str]:
    """Two registers, of \\a and of \\b, with these start values."""
    return [f"  attribute \\init {first}\n  wire {_wire(1)}\n", f"  attribute \\init {second}\n  wire {_wire(2)}\n",
            _cell("dff", 1, D="\\a"), _cell("dff", 2, D="\\b")]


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
    for what, before, after in (
            ("the loads of two equal cells whose inputs differ two cells back", _loads(3, 4), _loads(4, 3)),
            ("the start values of two registers", _registers("1'0", "1'1"), _registers("1'1", "1'0"))):
        arms.check(f"{what} in another order are no difference", not refused(_with(*before), _with(*reversed(before))))
        arms.check(f"{what} exchanged are refused", refused(_with(*before), _with(*after)))
    _tie_arms(arms, refused)
    _name_arms(arms, refused)
    _declared_arms(arms, refused)


def _tie_arms(arms: Arms, refused: Callable[[str, str], bool]) -> None:
    """Wires that nothing tells apart pass when one pairing of them makes all statements equal; without one, or when the
    search ends before it finds one, the module is refused."""
    turned = RTLIL_TURNED.replace("  cell $not", "".join(LEFTOVERS) + "  cell $not")
    arms.check("two leftover wires, each alone in its statement, are no difference", not refused(
        _with(*LEFTOVERS), turned))
    arms.check("one leftover wire less is refused", refused(_with(*LEFTOVERS), turned.replace(LEFTOVERS[0], "")))
    two_rings = ("not", 1, 2), ("not", 2, 1), ("not", 3, 4), ("not", 4, 3)
    arms.check("two rings of inverters that became one are refused", refused(
        _ring(*two_rings), _ring(("not", 1, 4), ("not", 2, 1), ("not", 3, 2), ("not", 4, 3))))
    arms.check("two rings of two kinds of cells that became one are refused", refused(
        _ring(("not", 1, 2), ("neg", 2, 1), ("not", 3, 4), ("neg", 4, 3)),
        _ring(("not", 1, 4), ("neg", 2, 1), ("not", 3, 2), ("neg", 4, 3))))
    arms.check("two rings in another order are no difference", not refused(
        _ring(*two_rings), _ring(two_rings[0], two_rings[2], two_rings[1], two_rings[3])))
    turned_rings = _ring(two_rings[0], two_rings[2], two_rings[1], two_rings[3])
    with mock.patch.object(netlist_pairing, "TRIES", 0):
        problems = judge(_side(_ring(*two_rings), {}), _side(turned_rings, {}), [])[1]
    arms.check("a search that ends without a pairing refuses, and says so", "not decided" in str(problems),
               str(problems))


def _declared_arms(arms: Arms, refused: Callable[[str, str], bool]) -> None:
    """What a module declares counts as it is written, beside cells in another order: a text in an attribute or a
    parameter that looks like one of Yosys's own names, and the name of an instance."""
    def declared(module: str, attribute: str, parameter: str, first: str, second: str) -> str:
        """The module with these two texts and two instances of a leaf, one behind \\a and one behind \\b."""
        leaves_here = "".join(f"  cell \\leaf {name}\n    connect \\a \\{port}\n  end\n"
                              for name, port in ((first, "a"), (second, "b")))
        port_line = "  wire width 4 input 1 \\a\n"
        texts = (("module ", f'attribute \\techmap_celltype "custom {attribute}"\n'),
                 (port_line, f'  parameter \\T "Sel {parameter}"\n'), ("  cell $add", leaves_here))
        for place, added in texts:
            module = module.replace(place, added + place)
        return module
    as_it_is = "$_AND_", "$foo", "\\left", "\\right"
    before = declared(RTLIL, *as_it_is)
    arms.check("two instances and two texts, the same on both sides, are no difference",
               not refused(before, declared(RTLIL_TURNED, *as_it_is)))
    for what, after in (("a module's attribute with another text", ("$_OR_", "$foo", "\\left", "\\right")),
                        ("a module's parameter with another text", ("$_AND_", "$bar", "\\left", "\\right")),
                        ("an instance with another name", ("$_AND_", "$foo", "\\front", "\\right")),
                        ("two instances that exchange their names", ("$_AND_", "$foo", "\\right", "\\left"))):
        arms.check(f"{what} is refused", refused(before, declared(RTLIL_TURNED, *after)))
    left, right = (f"\\f$func$/src/a.v:1${end}" for end in ("1.left", "1.right"))
    before = _side(declared(RTLIL, "", "", left, right), {})
    for what, names in (("two such instances exchange their names", (right, left)),
                        ("such an instance has another name", (left + "er", right)),
                        ("both have the number of another call", (left.replace("$1.", "$2."),
                                                                  right.replace("$1.", "$2.")))):
        arms.check(f"instances named like a function's locals: {what}: refused", all(
            judge(before, _side(declared(module, "", "", *names), {}), [])[1] for module in (RTLIL, RTLIL_TURNED)))
    real = INSTANCES.read_text()
    first, second = (cell[0] for cell in re.finditer(r"  cell \S+ \\[tr]x_chain\n.*?\n  end\n", real, re.S))
    turned = real.replace(first, "").replace(second, second + first)
    swapped = turned.replace("\\tx_chain\n", "\\held\n").replace("\\rx_chain\n", "\\tx_chain\n").replace(
        "\\held\n", "\\rx_chain\n")
    renamed_servo = turned.replace("\\g_mmcm_servo.mmcm_servo\n", "\\g_mmcm_servo.rate_servo\n")
    arms.check("two real instances in another order are no difference", not refused(real, turned))
    arms.check("two real instances that exchange their names are refused", refused(real, swapped))
    arms.check("another name for the servo's instance, which a timing constraint reads, is refused",
               renamed_servo != turned and refused(real, renamed_servo))


def _name_arms(arms: Arms, refused: Callable[[str, str], bool]) -> None:
    """Other names of Yosys's own and a reduction's inputs in another order pass; a change beside them does not."""
    before, after = (path.read_text() for path in NAMED_PAIR)
    arms.check("the pair with other names is no difference", not refused(before, after))
    for what, changes in NAMED_CHANGES:
        text = after
        for old, new in changes:
            text = text.replace(old, new, 1)
        arms.check(f"the pair with other names: {what} is refused",
                   all(old in after for old, _ in changes) and refused(before, text))
    both = _cell("reduce_and", 1, A="{ \\a \\b }"), _cell("and", 1, A="{ \\a \\b }", B="\\c")
    turned = [cell.replace("\\a \\b", "\\b \\a") for cell in both]
    arms.check("the two inputs of a reduction in another order are no difference", not refused(
        _with(both[0]), _with(turned[0])))
    arms.check("the two bits of another cell's input in another order are refused", refused(
        _with(both[1]), _with(turned[1])))
    memory = "  cell $mem_v2 $auto$proc_rom.cc:1:rom$40\n"
    for what, value, other in (("contents", "\\INIT 4'0001", "\\INIT 4'0011"), ("size", "\\SIZE 4", "\\SIZE 8")):
        filled = RTLIL.replace(memory, f"{memory}    parameter {value}\n")
        again = RTLIL_TURNED.replace(memory, f"{memory}    parameter {value}\n")
        arms.check(f"a memory's {what}, the same on both sides, are no difference", not refused(filled, again))
        arms.check(f"a memory's {what}, changed, are refused", refused(filled, again.replace(value, other)))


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


def _fake(folder: Path, tool: str, version: str) -> None:
    """A `tool` in `folder` that says this version and does nothing else."""
    folder.mkdir(parents=True)
    (folder / tool).write_text(f"#!/bin/sh\necho '{tool} {version}'\n")
    (folder / tool).chmod(0o755)


def _whole_tool(base: str, head: str, moved: list[str], sv2v: str, *, top: str = TOP,
                cut: bool = False) -> subprocess.CompletedProcess[str]:
    """This tool run on two small checkouts with these sources, whose run.sh says that it used this sv2v.
    `cut` shortens the head's design before mapping."""
    with tempfile.TemporaryDirectory(prefix="compare_cells.") as scratch:
        _fake(Path(scratch, "home/.local/bin"), "sv2v", pins()[0])
        for side, text in (("p", base), ("c", head)):
            stub = Path(scratch, side, "syn/yosys/run.sh")
            stub.parent.mkdir(parents=True)
            stub.write_text(STUB)
            Path(scratch, side, "top.v").write_text(text)
        if cut:
            Path(scratch, "c", "cut").touch()
        named = [] if top == TOP else ["--top", top]
        return subprocess.run(
            [sys.executable, __file__, "--base", f"{scratch}/p", "--head", f"{scratch}/c", "--work", f"{scratch}/w",
             *named, "--moved", *moved],
            env={**os.environ, "HOME": f"{scratch}/home", "STUB_SV2V": f"sv2v {sv2v}"}, capture_output=True,
            text=True, check=False)


def _started_with(first: str, second: str) -> tuple[int, str, list[bool]]:
    """`compare` of two equal checkouts, with one sv2v in ~/.local/bin and another further on in PATH: its exit
    status, what it printed, and whether run.sh was started for each side."""
    said = io.StringIO()
    with tempfile.TemporaryDirectory(prefix="compare_cells.") as scratch:
        home, path, sides = Path(scratch, "home"), Path(scratch, "bin"), (Path(scratch, "p"), Path(scratch, "c"))
        _fake(home / ".local/bin", "sv2v", first)
        _fake(path, "sv2v", second)
        # Of the tools of this host, only what the stand-in needs: another sv2v of the host must not count.
        for tool in ("bash", "sh", "dirname", "mkdir", "touch", "yosys"):
            (path / tool).symlink_to(shutil.which(tool))
        for side in sides:
            (side / "syn/yosys").mkdir(parents=True)
            (side / "syn/yosys/run.sh").write_text(STUB)
            (side / "top.v").write_text(PARENT)
        with (mock.patch.dict(os.environ, {"HOME": str(home), "PATH": str(path)}), contextlib.redirect_stdout(said),
              contextlib.redirect_stderr(said)):
            os.environ.pop("STUB_SV2V", None)
            status = compare(*sides, [TOP], Path(scratch, "work"))
        return status, said.getvalue().replace(scratch, ""), [(side / "started").exists() for side in sides]


def _tool_arms(arms: Arms, sv2v: str) -> None:
    """The pinned sv2v is used wherever it stands, and a host without it is refused before the synthesis."""
    other = sv2v + "0"
    for what, first, second, wanted, words in (
            ("another sv2v in ~/.local/bin and the pinned one in PATH", other, sv2v, 0, "tools: /bin/sv2v, "),
            ("the pinned sv2v in ~/.local/bin and another one in PATH", sv2v, other, 0,
             "tools: /home/.local/bin/sv2v, "),
            ("no pinned sv2v", other, other, 2,
             f"hold /home/.local/bin/sv2v {other.lstrip('v')}, /bin/sv2v {other.lstrip('v')}")):
        status, said, started = _started_with(first, second)
        arms.check(f"{what}: exit {wanted}, run.sh {'started' if wanted == 0 else 'not started'}",
                   status == wanted and words in said and started == [wanted == 0] * 2,
                   f"exit {status}, started {started}: {said}")
    with (tempfile.TemporaryDirectory(prefix="compare_cells.") as empty,
          mock.patch.dict(os.environ, {"HOME": empty, "PATH": empty})):
        arms.check("a host without any sv2v is no evidence", _refused(pinned_home, Path(empty, "home"), ("v1", "1")))


def _top_arms(arms: Arms, sv2v: str) -> None:
    """With --top, the modules below that top are judged and no others, and the verdict names it."""
    base, change = PARENT + OTHER_TOP, ("assign y = a & b", "assign y = a | b")
    for what, head, top, moved, wanted in (
            ("a change below another top, named by --top", base.replace(*change), "other_top", "other_top", 1),
            ("the same change, with the usual top", base.replace(*change), TOP, TOP, 0),
            ("a change below the usual top, with another one named", base.replace("a & ~b", "a | ~b"), "other_top",
             "other_top", 0)):
        done = _whole_tool(base, head, [moved], sv2v, top=top)
        arms.check(f"{what}: exit {wanted}", done.returncode == wanted and f", top {top}, " in done.stdout,
                   f"exit {done.returncode}: {done.stdout}{done.stderr}")


def _run_arms(arms: Arms) -> None:
    """The whole tool on two small checkouts: a move passes; a change beside it and another tool version do not."""
    if not arms.needs("the whole tool on two small checkouts", "yosys", "bash"):
        return
    pinned, both = pins(), ["milan_datapath", "sum"]
    leaf = with_leaf(PARENT, "y$1")
    top = ["milan_datapath"]
    straight = leaves(f"{FIRST}u (.a(a), .y(y));", f"{SECOND}v (.a(a), .y(z));")
    crossed = f"{SECOND}u (.a(a), .y(y));", f"{FIRST}v (.a(a), .y(z));"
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
             ("two children with numbered names that change places", straight, leaves(*crossed), top, pinned[0], 1),
             ("two such children that change places and order", straight, leaves(*reversed(crossed)), top,
              pinned[0], 1),
             ("two signed ports with numbered names", signed_box(FIRST, SECOND, "yz"),
              signed_box(SECOND, FIRST, "zy"), top, pinned[0], 2),
             ("two wires that change places, one named like a replaced number", gated_box(LOOKALIKE, FIRST),
              gated_box(FIRST, LOOKALIKE), top, pinned[0], 1),
             ("a string parameter named like a memory's name", text_box('parameter MEMID="$12", parameter W=1'),
              text_box('parameter W=1, parameter MEMID="$13"'), top, pinned[0], 1),
             ("a move whose design before mapping is cut", PARENT, MOVE, both, pinned[0], 2),
             ("the move with another sv2v", PARENT, MOVE, both, pinned[0] + "0", 2),
             ("a head Yosys refuses", PARENT, MOVE + "module", both, pinned[0], 2))
    for name, base, head, moved, sv2v, wanted in cases:
        done = _whole_tool(base, head, moved, sv2v, cut="is cut" in name)
        arms.check(f"{name}: exit {wanted}", done.returncode == wanted,
                   f"exit {done.returncode}: {done.stdout}{done.stderr}")
    _top_arms(arms, pinned[0])
    _tool_arms(arms, pinned[0])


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
    parser.add_argument("--top", default=TOP, metavar="MODULE",
                        help="a top of syn/yosys/run.sh that holds the moved modules (default: %(default)s)")
    parser.add_argument("--work", type=Path, help="a new directory for both runs' files (default: a temporary one)")
    parser.add_argument("--selftest", action="store_true", help="run the planted-defect self-test")
    parser.add_argument("--require-tools", action="store_true", help="a missing Yosys fails the self-test")
    args = parser.parse_args()
    if args.selftest:
        return selftest(args.require_tools)
    if not (args.base and args.head and args.moved):
        parser.error("give --base, --head and --moved, or --selftest")
    if args.work:
        return compare(args.base, args.head, args.moved, args.work.resolve(), args.top)
    with tempfile.TemporaryDirectory(prefix="compare_cells.") as scratch:
        return compare(args.base, args.head, args.moved, Path(scratch), args.top)


if __name__ == "__main__":
    sys.exit(main())
