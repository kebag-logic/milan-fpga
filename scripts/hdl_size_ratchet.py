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
block. Today's tree breaks several of them, so each break is recorded per file
in scripts/hdl_size.budget, and a number there may only go down.

How it works. Every tracked `.sv` under hdl/ is measured, except generated
files (a `gen/` directory, or a banner that says GENERATED ... DO NOT EDIT),
which change only through their generator. Per file:

    lines           the file's line count, recorded only above 600
    long_blocks     procedural blocks over 100 lines
    deep_blocks     procedural blocks nested deeper than 4
    unnamed_blocks  procedural blocks without a `begin : name`
    wide_modules    modules with more than 60 ports
    long_banners    modules with more than 40 lines between the file's start
                    (or the previous `endmodule`) and their `module` line

A file absent from the budget is held to the limits themselves (zero breaks,
600 lines). A budget line may carry a `# reason`; a new entry or a raised one
is a reviewed decision, and `--write-budget` refuses to raise any number.

Usage:

    python3 scripts/hdl_size_ratchet.py                 # the check
    python3 scripts/hdl_size_ratchet.py --write-budget  # record lower numbers
    python3 scripts/hdl_size_ratchet.py --selftest

Exit 0 = every file within its budget; 1 = a file over its budget, or a
--write-budget that would raise one; 2 = the budget file is malformed.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
BUDGET = HERE / "hdl_size.budget"
sys.path.insert(0, str(HERE))

import measure_control_flow  # noqa: E402
import sv_ports  # noqa: E402

FILE_LINES = 600
BLOCK_LINES = 100
NESTING = 4
PORTS = 60
BANNER_LINES = 40
METRICS = ("lines", "long_blocks", "deep_blocks", "unnamed_blocks", "wide_modules", "long_banners")
GENERATED = re.compile(r"GENERATED\b.*\bDO NOT EDIT", re.I)

Counts = dict[str, int]


def is_generated(path: str, text: str) -> bool:
    """A generator's output: under a gen/ directory, or marked in its first lines."""
    return "/gen/" in f"/{path}" or bool(GENERATED.search("\n".join(text.splitlines()[:12])))


def banner_lengths(text: str) -> list[int]:
    """For each module, the lines between the previous `endmodule` (or the file start) and its `module` line."""
    lengths, start = [], 0
    for number, line in enumerate(text.splitlines(), 1):
        if re.match(r"\s*endmodule\b", line):
            start = number
        elif re.match(r"\s*module\s+\w", line):
            lengths.append(number - start - 1)
    return lengths


def measure(text: str) -> Counts:
    """The six counts of one file's text."""
    rows, _ = measure_control_flow.measure_sv_source(text)
    ports: Counts = {}
    for module, _, _, _, kind in sv_ports.declarations(text):
        if kind != "param":
            ports[module] = ports.get(module, 0) + 1
    line_count = text.count("\n") + (0 if text.endswith("\n") else 1)
    return {
        "lines": line_count if line_count > FILE_LINES else 0,
        "long_blocks": sum(1 for row in rows if row["loc"] > BLOCK_LINES),
        "deep_blocks": sum(1 for row in rows if row["depth"] > NESTING),
        "unnamed_blocks": sum(1 for row in rows if str(row["block"]).startswith("line")),
        "wide_modules": sum(1 for count in ports.values() if count > PORTS),
        "long_banners": sum(1 for length in banner_lengths(text) if length > BANNER_LINES),
    }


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


def parse_budget(text: str) -> tuple[dict[str, Counts], dict[str, str]]:
    """Per-file counts and reasons from the budget text; ValueError on a malformed line."""
    budget: dict[str, Counts] = {}
    reasons: dict[str, str] = {}
    for number, line in enumerate(text.splitlines(), 1):
        body, _, reason = line.partition("#")
        fields = body.split()
        if not fields:
            continue
        path, counts = fields[0], {}
        for item in fields[1:]:
            key, _, value = item.partition("=")
            if key not in METRICS or not value.isdigit():
                raise ValueError(f"hdl_size.budget:{number}: {item!r} is not <metric>=<count>")
            counts[key] = int(value)
        budget[path] = counts
        if reason.strip():
            reasons[path] = reason.strip()
    return budget, reasons


def limit(budget: dict[str, Counts], path: str, metric: str) -> int:
    """The number a file may reach: its budget entry, or the plain limit."""
    return budget.get(path, {}).get(metric, 0)


def findings(measured: dict[str, Counts], budget: dict[str, Counts]) -> list[str]:
    """One line per count over its budget."""
    found = []
    for path, counts in measured.items():
        for metric in METRICS:
            if counts[metric] > limit(budget, path, metric):
                allowed = limit(budget, path, metric) or ("the limit" if metric != "lines" else FILE_LINES)
                found.append(f"{path}: {metric} {counts[metric]} > {allowed}")
    return found


def render_budget(measured: dict[str, Counts], reasons: dict[str, str]) -> str:
    """The budget text that records today's counts, keeping each file's reason."""
    lines = ["# HDL size ratchet: what each hand-written hdl/ file breaks today. EVERY NUMBER MAY ONLY GO DOWN.",
             "# Limits and metrics: scripts/hdl_size_ratchet.py. Rewrite with --write-budget, which refuses",
             "# to raise a number; a new entry needs a reason after '#'."]
    for path, counts in sorted(measured.items()):
        items = [f"{metric}={counts[metric]}" for metric in METRICS if counts[metric]]
        if items:
            reason = f"  # {reasons[path]}" if path in reasons else ""
            lines.append(f"{path}  {' '.join(items)}{reason}")
    return "\n".join(lines) + "\n"


def run(write: bool, repo: Path = REPO, budget_path: Path = BUDGET) -> int:
    """Check the tree against the budget, or record its lower numbers; 0, 1 or 2."""
    try:
        budget, reasons = parse_budget(budget_path.read_text() if budget_path.exists() else "")
    except ValueError as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 2
    measured = {path: measure(text) for path, text in population(repo).items()}
    # With no budget yet, the first --write-budget records the tree as it is.
    found = findings(measured, budget) if budget_path.exists() or not write else []
    for line in found:
        print(f"FAIL: {line}")
    if write and not found:
        budget_path.write_text(render_budget(measured, reasons))
        print(f"hdl_size_ratchet: wrote {budget_path.name}")
    print(f"hdl_size_ratchet: {len(measured)} file(s), {len(found)} over budget")
    return 1 if found else 0


def main() -> int:
    """Parse the command line; check, record or self-test."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--write-budget", action="store_true", help="record lower numbers; never raises one")
    parser.add_argument("--selftest", action="store_true", help="run the planted-defect self-test")
    parser.add_argument("--require-tools", action="store_true", help="accepted for the kit's runner; no tool needed")
    args = parser.parse_args()
    if args.selftest:
        return selftest(args.require_tools)
    return run(args.write_budget)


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


def selftest(require_tools: bool = False) -> int:
    """Each limit fires on a planted break and holds at its edge; the budget only goes down."""
    from proof_selftest import Arms
    arms = Arms("hdl_size_ratchet", require_tools)
    clean = measure(_module(_block()))
    arms.check("a small named module breaks nothing", not any(clean.values()), str(clean))
    cases = (("a 101-line block", _module(_block(lines=101)), "long_blocks"),
             ("nesting 5 deep", _module(_block(depth=5)), "deep_blocks"),
             ("an unnamed block", _module(_block(name="")), "unnamed_blocks"),
             ("61 ports", _module(_block(), ports=61), "wide_modules"),
             ("a 41-line banner", _module(_block(), banner=41), "long_banners"),
             ("a 601-line file", _module(_block() + "  // x\n" * 590), "lines"))
    for name, text, metric in cases:
        counts = measure(text)
        arms.check(f"{name} is counted under {metric}", counts[metric] > 0, str(counts))
    edges = (_module(_block(lines=100)), _module(_block(depth=4)), _module(_block(), ports=60),
             _module(_block(), banner=40))
    arms.check("each limit's own value is allowed", all(not any(measure(t).values()) for t in edges),
               str([measure(t) for t in edges]))
    budget, reasons = parse_budget("hdl/a.sv  lines=700 long_blocks=2  # the datapath top\n")
    measured = {"hdl/a.sv": {**dict.fromkeys(METRICS, 0), "lines": 650, "long_blocks": 2},
                "hdl/b.sv": {**dict.fromkeys(METRICS, 0), "long_blocks": 1}}
    found = findings(measured, budget)
    arms.check("a recorded file within its budget passes, a new break fails",
               found == ["hdl/b.sv: long_blocks 1 > the limit"], str(found))
    measured["hdl/a.sv"]["lines"] = 701
    arms.check("growing past a recorded number fails", any("lines 701 > 700" in f for f in findings(measured, budget)))
    measured["hdl/a.sv"]["lines"], measured["hdl/b.sv"]["long_blocks"] = 640, 0
    text = render_budget(measured, reasons)
    arms.check("a rewritten budget records the lower number and keeps the reason",
               "hdl/a.sv  lines=640 long_blocks=2  # the datapath top" in text and "hdl/b.sv" not in text, text)
    arms.check("a generated file is not measured",
               is_generated("hdl/x/gen/a.sv", "") and is_generated("hdl/a.sv", "// GENERATED by g.py; DO NOT EDIT.\n"))
    try:
        parse_budget("hdl/a.sv lines=many\n")
        arms.check("a malformed budget line is refused", False, "accepted")
    except ValueError:
        arms.check("a malformed budget line is refused", True)
    return arms.report()


if __name__ == "__main__":
    sys.exit(main())
