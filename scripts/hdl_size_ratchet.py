#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Hold the size limits of the HDL simplification: new RTL stays small, existing debt only shrinks.

Why this exists. The datapath simplification (one pull request per moved
module) only pays off if the pieces it creates stay readable and the parent
it shrinks never grows back. The limits are the plan's: a file of at most 600
lines, a procedural block of at most 100, nesting at most 4 deep as
scripts/measure_control_flow.py counts it, at most 60 ports on a module, a
banner of at most 40 lines before `module`, and a name on every procedural
block. Today's tree breaks several of them, so each break is recorded in
scripts/hdl_size.budget, and a number there may only go down.

How it works. Every tracked `.sv` under hdl/ is measured, except generated
files (a `gen/` directory, or a banner that says GENERATED ... DO NOT EDIT),
which change only through their generator. A file the measurer cannot parse
is a failure, never a lower count. Each break is recorded where it is, so one
oversized block can neither grow nor hand its allowance to another:

    <file>  lines=<n> unnamed_blocks=<n>            the file: over 600 lines,
                                                    blocks without a name
    <file>  block=<name>  lines=<n> depth=<n>       one procedural block over
                                                    100 lines or 4 deep
    <file>  module=<name>  ports=<n> banner=<n>     one module over 60 ports
                                                    or 40 banner lines

A block is named by its `begin : name`; an unnamed one by its kind and its
place among the file's unnamed blocks (`always_ff@2`). Anything not listed is
held to the limits themselves.

The budget must match the tree: a number above what is measured is stale and
fails too, so a pull request that shrinks a file lowers its line in the same
commit (`--write-budget` does it, and refuses to raise any number). A verbatim
move of an oversized block carries its entry with `--move`, which is the
reviewed way to move debt and the only way to add an entry without editing the
file by hand. `--base REV` compares the budget with the one at REV: a raised
number, or an entry added without a `# reason`, fails.

Usage:

    python3 scripts/hdl_size_ratchet.py                          # the check
    python3 scripts/hdl_size_ratchet.py --base origin/dev-soft-core
    python3 scripts/hdl_size_ratchet.py --write-budget           # record lower numbers
    python3 scripts/hdl_size_ratchet.py --write-budget \\
        --move hdl/milan/milan_datapath.sv:pp_ctr_event_next=hdl/milan/KL_ctr_change_arb.sv:pp_ctr_event_next
    python3 scripts/hdl_size_ratchet.py --selftest

Exit 0 = the tree matches its budget; 1 = a break over budget, a stale number,
a file that cannot be measured, or a budget change --base refuses; 2 = the
budget file is malformed.
"""

from __future__ import annotations

import argparse
import io
import re
import subprocess
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
BUDGET = HERE / "hdl_size.budget"
sys.path.insert(0, str(HERE))

import measure_control_flow  # noqa: E402
import sv_ports  # noqa: E402
from proof_selftest import Arms  # noqa: E402

FILE_LINES = 600
BLOCK_LINES = 100
NESTING = 4
PORTS = 60
BANNER_LINES = 40
#: Each entry kind: its metrics, and each metric's limit.
LIMITS = {"file": {"lines": FILE_LINES, "unnamed_blocks": 0},
          "block": {"lines": BLOCK_LINES, "depth": NESTING},
          "module": {"ports": PORTS, "banner": BANNER_LINES}}
GENERATED = re.compile(r"GENERATED\b.*\bDO NOT EDIT", re.I | re.S)  # the marker may span two lines

Key = tuple[str, str, str]  # (file, kind, name): name is "" for a file entry
Counts = dict[str, int]


@dataclass
class Budget:
    """Recorded counts by entry, and the reason given for an entry."""

    counts: dict[Key, Counts] = field(default_factory=dict)
    reasons: dict[Key, str] = field(default_factory=dict)


def is_generated(path: str, text: str) -> bool:
    """A generator's output: under a gen/ directory, or marked in its first lines."""
    return "/gen/" in f"/{path}" or bool(GENERATED.search("\n".join(text.splitlines()[:12])))


def banner_lengths(text: str) -> dict[str, int]:
    """For each module, the lines between the previous `endmodule` (or the file start) and its `module` line."""
    lengths, start = {}, 0
    for number, line in enumerate(text.splitlines(), 1):
        found = re.match(r"\s*module\s+(?:automatic\s+|static\s+)?(\w+)", line)
        if re.match(r"\s*endmodule\b", line):
            start = number
        elif found:
            lengths[found.group(1)] = number - start - 1
    return lengths


def is_unnamed(row: dict) -> bool:
    """A block without a label: the measurer then calls it `line<its first line>`.

    A real label is never taken for that, so `line_count` is a name. A label
    spelling exactly `line<its own first line>` is counted as unnamed, which
    only makes the check stricter."""
    return str(row["block"]) == f"line{row['line']}"


def block_names(rows: list[dict]) -> list[str]:
    """A stable name per block: its label, or its kind and place among the unnamed (`always_ff@2`).

    `@` joins them because `#` starts a comment in the budget file."""
    names, seen, unnamed = [], {}, 0
    for row in rows:
        if is_unnamed(row):
            unnamed += 1
            name = f"{row['kind']}@{unnamed}"
        else:
            name = str(row["block"])
            seen[name] = seen.get(name, 0) + 1
            name = name if seen[name] == 1 else f"{name}@{seen[name]}"
        names.append(name)
    return names


def measure(path: str, text: str) -> tuple[dict[Key, Counts], list[str]]:
    """Every break of one file, by entry, with every count of that entry; and why it cannot be measured."""
    rows, problems = measure_control_flow.measure_sv_source(text)
    line_count = text.count("\n") + (0 if text.endswith("\n") else 1)
    unnamed = sum(1 for row in rows if is_unnamed(row))
    entries: dict[Key, Counts] = {(path, "file", ""): {"lines": line_count, "unnamed_blocks": unnamed}}
    for name, row in zip(block_names(rows), rows):
        entries[(path, "block", name)] = {"lines": row["loc"], "depth": row["depth"]}
    ports: Counts = {}
    for module, _, _, _, kind in sv_ports.declarations(text):
        if kind != "param":
            ports[module] = ports.get(module, 0) + 1
    for module, banner in banner_lengths(text).items():
        entries[(path, "module", module)] = {"ports": ports.get(module, 0), "banner": banner}
    return entries, [f"{path}:{line}: cannot be measured: {reason}" for line, reason in problems]


def breaks(counts: Counts, kind: str) -> Counts:
    """The counts of an entry that are over their limits."""
    return {metric: value for metric, value in counts.items() if value > LIMITS[kind][metric]}


def population(repo: Path) -> dict[str, str]:
    """Path to text of every tracked, hand-written `.sv` under hdl/."""
    listing = subprocess.run(["git", "-C", str(repo), "ls-files", "-z", "--", "hdl"],
                             capture_output=True, check=True).stdout.decode()
    texts = {}
    for path in sorted(filter(None, listing.split("\0"))):
        if path.endswith(".sv"):
            text = (repo / path).read_text()
            if not is_generated(path, text):
                texts[path] = text
    return texts


def parse_budget(text: str) -> Budget:
    """The budget's entries; ValueError on a malformed line or an entry given twice."""
    budget = Budget()
    for number, line in enumerate(text.splitlines(), 1):
        body, _, reason = line.partition("#")
        fields = body.split()
        if not fields:
            continue
        items = dict(item.partition("=")[::2] for item in fields[1:])
        kind = "block" if "block" in items else "module" if "module" in items else "file"
        key = (fields[0], kind, items.pop(kind, ""))
        if any(metric not in LIMITS[kind] or not value.isdigit() for metric, value in items.items()) or not items:
            raise ValueError(f"hdl_size.budget:{number}: {body.strip()!r} is not <file> [block=|module=<name>] "
                             f"<metric>=<count>...")
        if key in budget.counts:
            raise ValueError(f"hdl_size.budget:{number}: {fields[0]} {key[2]} is listed twice")
        budget.counts[key] = {metric: int(value) for metric, value in items.items()}
        if reason.strip():
            budget.reasons[key] = reason.strip()
    return budget


def describe(key: Key) -> str:
    """An entry as a reader names it."""
    return key[0] if key[1] == "file" else f"{key[0]} {key[1]} {key[2]}"


def growth_findings(measured: dict[Key, Counts], budget: Budget) -> list[str]:
    """Every break over its budget: a number --write-budget refuses to record."""
    found = []
    for key, counts in measured.items():
        recorded = budget.counts.get(key, {})
        for metric, value in breaks(counts, key[1]).items():
            if value > recorded.get(metric, 0):
                allowed = recorded.get(metric) or f"the limit {LIMITS[key[1]][metric]}"
                found.append(f"{describe(key)}: {metric} {value} > {allowed}")
    return found


def stale_findings(measured: dict[Key, Counts], budget: Budget) -> list[str]:
    """Every recorded number the tree no longer reaches: a number --write-budget lowers."""
    found = []
    for key, recorded in budget.counts.items():
        reached = breaks(measured.get(key, {}), key[1])
        for metric, value in recorded.items():
            if reached.get(metric, 0) < value:
                found.append(f"{describe(key)}: budget stale: {metric}={value} recorded, "
                             f"{reached.get(metric, 'within the limit')} measured; run --write-budget")
    return found


def findings(measured: dict[Key, Counts], budget: Budget) -> list[str]:
    """Every break over its budget, and every recorded number the tree no longer reaches."""
    return growth_findings(measured, budget) + stale_findings(measured, budget)


def base_findings(budget: Budget, base: Budget) -> list[str]:
    """Budget changes since the base that need a review: a raised number, or a new entry without a reason."""
    found = []
    for key, counts in budget.counts.items():
        if key not in base.counts:
            if key not in budget.reasons:
                found.append(f"{describe(key)}: a new entry needs a reason after '#'")
            continue
        found += [f"{describe(key)}: {metric} raised from {base.counts[key].get(metric, 0)} to {value}"
                  for metric, value in counts.items() if value > base.counts[key].get(metric, 0)]
    return found


def apply_moves(budget: Budget, moves: list[str]) -> list[str]:
    """Carry each `OLD=NEW` block entry (`file:block`) to its new place; why a move is refused."""
    problems = []
    for move in moves:
        old, _, new = move.partition("=")
        (old_file, _, old_name), (new_file, _, new_name) = old.partition(":"), new.partition(":")
        source, target = (old_file, "block", old_name), (new_file, "block", new_name)
        if source not in budget.counts or target in budget.counts or not new_name:
            problems.append(f"--move {move}: needs a recorded block on the left and an unrecorded one on the right")
            continue
        budget.counts[target] = budget.counts.pop(source)
        budget.reasons.pop(source, None)
        budget.reasons[target] = f"moved from {old_file} block {old_name}"
    return problems


def render_budget(measured: dict[Key, Counts], budget: Budget) -> str:
    """The budget text that records today's breaks, keeping each entry's reason."""
    lines = ["# HDL size ratchet: every break of the limits in hand-written hdl/ files. EVERY NUMBER MAY ONLY GO DOWN.",
             "# Format and limits: scripts/hdl_size_ratchet.py. Rewrite with --write-budget, which refuses to raise",
             "# a number; a new entry needs a reason after '#'."]
    for key in sorted(measured, key=lambda k: (k[0], ("file", "module", "block").index(k[1]), k[2])):
        over = breaks(measured[key], key[1])
        if over:
            name = "" if key[1] == "file" else f"  {key[1]}={key[2]}"
            items = " ".join(f"{metric}={value}" for metric, value in over.items())
            reason = f"  # {budget.reasons[key]}" if key in budget.reasons else ""
            lines.append(f"{key[0]}{name}  {items}{reason}")
    return "\n".join(lines) + "\n"


def measure_tree(repo: Path) -> tuple[dict[Key, Counts], list[str]]:
    """Every entry of every measured file, and every file that cannot be measured."""
    measured: dict[Key, Counts] = {}
    problems: list[str] = []
    for path, text in population(repo).items():
        entries, unreadable = measure(path, text)
        measured.update(entries)
        problems += unreadable
    return measured, problems


@dataclass(frozen=True)
class Request:
    """What one run is asked to do."""

    write: bool = False
    moves: tuple[str, ...] = ()
    base: str | None = None
    repo: Path = REPO
    budget_path: Path = BUDGET


def base_budget(request: Request) -> Budget | None:
    """The budget at the --base revision, or None when that revision predates the budget file.

    Raises ValueError when the revision itself does not resolve: a mistyped
    base must not turn the comparison off."""
    git = ["git", "-C", str(request.repo)]
    if subprocess.run([*git, "rev-parse", "--verify", "--quiet", f"{request.base}^{{commit}}"],
                      capture_output=True, check=False).returncode != 0:
        raise ValueError(f"--base {request.base} is not a revision of {request.repo}")
    try:
        path = request.budget_path.resolve().relative_to(request.repo.resolve()).as_posix()
    except ValueError:
        path = "scripts/hdl_size.budget"
    if subprocess.run([*git, "cat-file", "-e", f"{request.base}:{path}"], capture_output=True,
                      check=False).returncode != 0:
        print(f"hdl_size_ratchet: {request.base} has no {path}; nothing to compare it with")
        return None
    shown = subprocess.run([*git, "show", f"{request.base}:{path}"], capture_output=True, text=True, check=True)
    return parse_budget(shown.stdout)


def run(request: Request) -> int:
    """Check the tree against the budget, or record its lower numbers; 0, 1 or 2."""
    try:
        budget = parse_budget(request.budget_path.read_text() if request.budget_path.exists() else "")
        base = base_budget(request) if request.base else None
    except (ValueError, subprocess.CalledProcessError) as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 2
    measured, found = measure_tree(request.repo)
    found += apply_moves(budget, list(request.moves))
    # With no budget yet, the first --write-budget records the tree as it is.
    bootstrap = request.write and not request.budget_path.exists()
    if not bootstrap:
        # --write-budget lowers a stale number; growth it must refuse.
        found += growth_findings(measured, budget) + ([] if request.write else stale_findings(measured, budget))
    found += base_findings(budget, base) if base is not None else []
    for line in found:
        print(f"FAIL: {line}")
    if request.write and not found:
        request.budget_path.write_text(render_budget(measured, budget))
        print(f"hdl_size_ratchet: wrote {request.budget_path.name}")
    files = len({key[0] for key in measured})
    print(f"hdl_size_ratchet: {files} file(s), {len(found)} finding(s)")
    return 1 if found else 0


def main() -> int:
    """Parse the command line; check, record or self-test."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--write-budget", action="store_true", help="record lower numbers; never raises one")
    parser.add_argument("--move", action="append", default=[], metavar="FILE:BLOCK=FILE:BLOCK",
                        help="with --write-budget: carry a block's entry with a verbatim move (repeatable)")
    parser.add_argument("--base", metavar="REV", help="also refuse budget changes since REV that need a review")
    parser.add_argument("--selftest", action="store_true", help="run the planted-defect self-test")
    parser.add_argument("--require-tools", action="store_true", help="accepted for the kit's runner; no tool needed")
    args = parser.parse_args()
    if args.selftest:
        return selftest(args.require_tools)
    if args.move and not args.write_budget:
        parser.error("--move needs --write-budget")
    return run(Request(args.write_budget, tuple(args.move), args.base))


def _module(body: str, ports: int = 2, banner: int = 1) -> str:
    """A fixture module: `banner` comment lines, `ports` ports, then `body`."""
    port_list = ",\n".join(f"  input logic p{i}" for i in range(ports))
    return "// b\n" * banner + f"module m (\n{port_list}\n);\n{body}endmodule\n"


def _block(lines: int = 3, depth: int = 1, name: str = "step") -> str:
    """A fixture always_ff block of about `lines` lines, nested `depth` deep."""
    opens = "".join(f"    {'  ' * i}if (p0) begin\n" for i in range(depth))
    closes = "".join(f"    {'  ' * i}end\n" for i in reversed(range(depth)))
    filler = "      p1 <= p0;\n" * max(lines - 2 * depth - 2, 1)
    label = f" : {name}" if name else ""
    return f"  always_ff @(posedge p0) begin{label}\n{opens}{filler}{closes}  end{label}\n"


def _entries(text: str) -> dict[Key, Counts]:
    """The breaks of one fixture file, `hdl/m.sv`."""
    entries, problems = measure("hdl/m.sv", text)
    if problems:
        raise ValueError("; ".join(problems))
    return {key: breaks(counts, key[1]) for key, counts in entries.items() if breaks(counts, key[1])}


def _limit_arms(arms: Arms) -> None:
    """Each limit fires on a planted break and holds at its own value."""
    clean = _entries(_module(_block()))
    arms.check("a small named module breaks nothing", not clean, str(clean))
    cases = (("a 101-line block", _module(_block(lines=101)), ("block", "lines")),
             ("nesting 5 deep", _module(_block(depth=5)), ("block", "depth")),
             ("an unnamed block", _module(_block(name="")), ("file", "unnamed_blocks")),
             ("61 ports", _module(_block(), ports=61), ("module", "ports")),
             ("a 41-line banner", _module(_block(), banner=41), ("module", "banner")),
             ("a 601-line file", _module(_block() + "  // x\n" * 590), ("file", "lines")))
    for name, text, (kind, metric) in cases:
        found = _entries(text)
        arms.check(f"{name} is a {kind} {metric} break", any(k[1] == kind and metric in c for k, c in found.items()),
                   str(found))
    edges = (_module(_block(lines=100)), _module(_block(depth=4)), _module(_block(), ports=60),
             _module(_block(), banner=40))
    arms.check("each limit's own value is allowed", not any(_entries(text) for text in edges),
               str([_entries(text) for text in edges]))
    try:
        _entries(_module("  always_ff @(posedge p0) begin : open\n    p1 <= p0;\n"))
        arms.check("an unclosed block cannot be measured, and says so", False, "measured")
    except ValueError as error:
        arms.check("an unclosed block cannot be measured, and says so", "cannot be measured" in str(error))


def _budget_arms(arms: Arms) -> None:
    """The budget holds each break where it is, and must match the tree."""
    budget = parse_budget("hdl/a.sv  lines=700  # the datapath top\nhdl/a.sv  block=big  lines=120\n")
    measured = {("hdl/a.sv", "file", ""): {"lines": 700, "unnamed_blocks": 0},
                ("hdl/a.sv", "block", "big"): {"lines": 120, "depth": 2},
                ("hdl/b.sv", "block", "new"): {"lines": 101, "depth": 1}}
    arms.check("a recorded break passes, a new one fails",
               findings(measured, budget) == ["hdl/b.sv block new: lines 101 > the limit 100"],
               str(findings(measured, budget)))
    del measured[("hdl/b.sv", "block", "new")]
    measured[("hdl/a.sv", "block", "big")]["lines"] = 150
    arms.check("one recorded block growing from 120 to 150 lines fails, the count of breaks unchanged",
               any("big: lines 150 > 120" in f for f in findings(measured, budget)), str(findings(measured, budget)))
    measured[("hdl/a.sv", "block", "big")]["lines"] = 50
    measured[("hdl/a.sv", "block", "other")] = {"lines": 120, "depth": 1}
    found = findings(measured, budget)
    arms.check("an allowance cannot pass from one block to another",
               any("other: lines 120" in f for f in found) and any("big: budget stale" in f for f in found), str(found))
    del measured[("hdl/a.sv", "block", "other")]
    measured[("hdl/a.sv", "file", "")]["lines"] = 640
    arms.check("a file shrunk below its recorded number fails until the budget is lowered",
               any("hdl/a.sv: budget stale: lines=700" in f for f in findings(measured, budget)))
    inflated = parse_budget("hdl/a.sv  lines=99999\n")
    arms.check("a number raised by hand is stale", len(stale_findings(measured, inflated)) == 1
               and not growth_findings(measured, inflated), str(findings(measured, inflated)))
    text = render_budget(measured, budget)
    arms.check("a rewritten budget records the lower number, keeps the reason and drops what is fixed",
               "hdl/a.sv  lines=640  # the datapath top" in text and "block=big" not in text, text)
    base = parse_budget("hdl/a.sv  lines=640\n")
    raised = base_findings(parse_budget("hdl/a.sv  lines=650\nhdl/c.sv  block=x  lines=200\n"), base)
    arms.check("--base: a raised number and an entry added without a reason fail",
               any("raised from 640 to 650" in f for f in raised) and any("needs a reason" in f for f in raised),
               str(raised))
    arms.check("--base: an entry added with a reason passes",
               not base_findings(parse_budget("hdl/a.sv  lines=640\nhdl/c.sv  block=x  lines=200  # why\n"), base))
    for bad, why in (("hdl/a.sv lines=many\n", "a count that is not a number"),
                     ("hdl/a.sv lines=1\nhdl/a.sv lines=2\n", "an entry given twice")):
        try:
            parse_budget(bad)
            arms.check(f"a malformed budget is refused ({why})", False, "accepted")
        except ValueError:
            arms.check(f"a malformed budget is refused ({why})", True)


def _move_arm(arms: Arms) -> None:
    """--move carries a block's entry with a verbatim move, on a throwaway repository."""
    with tempfile.TemporaryDirectory(prefix="hdl_size_ratchet_selftest.") as scratch:
        repo = Path(scratch)
        (repo / "hdl").mkdir()
        (repo / "hdl" / "a.sv").write_text(_module(_block()))
        (repo / "hdl" / "b.sv").write_text(_module(_block(lines=120, name="big")))
        subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
        subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
        budget = repo / "hdl_size.budget"
        budget.write_text("hdl/a.sv  block=big  lines=120\n")
        quiet = io.StringIO()
        with redirect_stdout(quiet):
            plain = run(Request(write=True, repo=repo, budget_path=budget))
            moved = run(Request(write=True, moves=("hdl/a.sv:big=hdl/b.sv:big",), repo=repo, budget_path=budget))
            check = run(Request(repo=repo, budget_path=budget))
        text = budget.read_text()
        arms.check("a moved block fails without --move, and --move carries its entry",
                   plain == 1 and moved == 0 and check == 0 and "hdl/b.sv  block=big  lines=120  # moved from" in text,
                   f"{plain} {moved} {check}\n{text}\n{quiet.getvalue()}")


def _scratch_repo(scratch: str, files: dict[str, str]) -> Path:
    """A throwaway repository holding `files`, committed once."""
    repo = Path(scratch)
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=Ratchet Selftest", "-c",
                    "user.email=ratchet-selftest@example.invalid", "commit", "-q", "-m", "fixture"], check=True)
    return repo


def _quiet_run(request: Request) -> tuple[int, str]:
    """One run, with what it printed."""
    output = io.StringIO()
    with redirect_stdout(output), redirect_stderr(output):
        status = run(request)
    return status, output.getvalue()


def _writer_arms(arms: Arms) -> None:
    """Astra's cases through the writer and the checker: a block named stale_flag that grew, an invalid
    --base, and a block named line_count."""
    budget_text = "hdl/a.sv  block=stale_flag  lines=110\n"
    files = {"hdl/a.sv": _module(_block(lines=125, name="stale_flag")), "scripts/hdl_size.budget": budget_text}
    with tempfile.TemporaryDirectory(prefix="hdl_size_ratchet_selftest.") as scratch:
        repo = _scratch_repo(scratch, files)
        budget = repo / "scripts" / "hdl_size.budget"
        status, output = _quiet_run(Request(write=True, repo=repo, budget_path=budget))
        arms.check("--write-budget refuses a block named stale_flag grown from 110 to 125 lines",
                   status == 1 and "stale_flag: lines 125 > 110" in output and budget.read_text() == budget_text,
                   f"exit {status}: {output}{budget.read_text()}")
        status, output = _quiet_run(Request(repo=repo, budget_path=budget, base="no-such-revision"))
        arms.check("an invalid --base is refused, exit 2", status == 2, f"exit {status}: {output}")
    files = {"hdl/a.sv": _module(_block(lines=120, name="line_count")), "scripts/README": "the budget's directory\n"}
    with tempfile.TemporaryDirectory(prefix="hdl_size_ratchet_selftest.") as scratch:
        repo = _scratch_repo(scratch, files)
        budget = repo / "scripts" / "hdl_size.budget"
        status, output = _quiet_run(Request(write=True, repo=repo, budget_path=budget))
        text = budget.read_text() if budget.exists() else ""
        arms.check("a block named line_count is recorded by its name, not as unnamed",
                   status == 0 and "block=line_count  lines=120" in text and "unnamed" not in text,
                   f"exit {status}: {output}{text}")


def selftest(require_tools: bool = False) -> int:
    """Each limit fires on a planted break; the budget holds each break in place and must match the tree."""
    arms = Arms("hdl_size_ratchet", require_tools)
    _limit_arms(arms)
    _budget_arms(arms)
    if arms.needs("--move arm", "git"):
        _move_arm(arms)
    if arms.needs("writer arms", "git"):
        _writer_arms(arms)
    arms.check("a generated file is not measured",
               is_generated("hdl/x/gen/a.sv", "") and is_generated("hdl/a.sv", "// GENERATED by g.py; DO NOT EDIT.\n"))
    arms.check("a generated file whose marker spans two lines is not measured",
               is_generated("hdl/a.sv", "// GENERATED by g.py from b.sv and\n// c.sv; DO NOT EDIT. Regenerate.\n"))
    arms.check("a hand-written file that names a generated one is measured",
               not is_generated("hdl/a.sv", "// The generated KL_b instantiates it beside KL_c.\n"))
    return arms.report()


if __name__ == "__main__":
    sys.exit(main())
