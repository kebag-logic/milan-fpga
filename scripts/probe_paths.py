#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Check that every internal signal a bench or a tool reads by hierarchical name still exists.

Why this exists. Benches and tools read about 258 internal signals of
hdl/milan/milan_datapath.sv by name: C++ through Verilator's flattened names
(`rootp->milan_datapath__DOT__pp_ctr_rr_r`), Verilator configuration files
through `public_flat_rd -module "milan_datapath" -var "pp_ctr_rr_r"`, and
Python plants and censuses through the same strings. When a refactoring moves
`pp_ctr_rr_r` into a child instance `u_ctr_arb`, a C++ read fails to compile,
which is safe, but a configuration line or a Python string silently reads
nothing. This tool finds every such reference and resolves it against the real
hierarchy.

How it works. The design is described by the record `syn/yosys/run.sh --emit
<top>` prints. Verilator dumps its parsed hierarchy as JSON (`--json-only`,
about three seconds for the datapath): every module's variables, instances and
named generate or procedural blocks. Every tracked file under tb/, sw/, syn/
and scripts/ is searched for `<top>__DOT__a__DOT__b` names and for
`-module "<m>" -var "<v>"` lines, and each one is walked down that hierarchy.
A generate-loop index (`g_lane__BRA__2__KET__`) is followed through its block.

With the name map of a move (scripts/proof_name_map.py), each reference to a
moved name is reported with the name it must become; `--rewrite` makes that
change in the files, for the `__DOT__` form. A configuration line names the
module that owns the signal, which a move changes, so it is reported with its
new module and left for the author.

Usage:

    syn/yosys/run.sh --emit milan_datapath > dp.record
    python3 scripts/probe_paths.py --record dp.record
    python3 scripts/probe_paths.py --record dp.record --map ctr_arb.map [--rewrite]
    python3 scripts/probe_paths.py --selftest

Exit 0 = every reference resolves and none names a moved signal; 1 = a
reference does not resolve, or names a moved signal; 2 = refused input.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))

import proof_name_map  # noqa: E402

#: Where readers of internal names live.
ROOTS = ("tb", "sw", "syn", "scripts")
#: Test doubles a bench compiles IN PLACE of a design module. Their names are
#: merged into the hierarchy, because the bench that reads them builds them.
DOUBLES = ("tb/verilator/milan_dp_mclk/clkv_double.sv",)
#: A Verilator flattened name: a top, then one or more `__DOT__` steps.
DOT_NAME = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*?)__DOT__([A-Za-z0-9_]+)")
#: A Verilator configuration line naming one module's variable.
VLT_VAR = re.compile(r'-module\s+"([^"]+)"\s+-var\s+"([^"]+)"')
#: A generate-loop index in a flattened name, `g_lane__BRA__2__KET__` for `g_lane[2]`.
INDEX = re.compile(r"__BRA__(\d+)__KET__")


@dataclass
class Scope:
    """One level of the hierarchy: its variables, its instances (name to module) and its named blocks."""

    module: str
    variables: set[str] = field(default_factory=set)
    cells: dict[str, str] = field(default_factory=dict)
    blocks: dict[str, Scope] = field(default_factory=dict)


@dataclass(frozen=True)
class Reference:
    """One place a file names an internal signal."""

    path: str
    line: int
    text: str
    module: str
    steps: tuple[str, ...]


def to_path(flat: str) -> str:
    """A flattened Verilator name below its top, as a dotted hierarchical path."""
    return ".".join(INDEX.sub(r"[\1]", step) for step in flat.split("__DOT__"))


def to_flat(path: str) -> str:
    """A dotted hierarchical path as Verilator flattens it."""
    return "__DOT__".join(re.sub(r"\[(\d+)\]", r"__BRA__\1__KET__", step) for step in path.split("."))


def _children(node: object) -> list[dict]:
    """Every JSON object directly inside `node`'s lists and objects."""
    found: list[dict] = []
    values = node.values() if isinstance(node, dict) else node
    for value in values:
        if isinstance(value, dict):
            found.append(value)
        elif isinstance(value, list):
            found.extend(item for item in value if isinstance(item, dict))
    return found


def _fill(scope: Scope, node: dict) -> None:
    """Add everything under `node` to `scope`, descending into named blocks."""
    for child in _children(node):
        kind, name = child.get("type"), child.get("name")
        if kind == "VAR":
            scope.variables.add(name)
        elif kind == "CELL":
            scope.cells[name] = child.get("modName", "")
        elif kind in ("BEGIN", "GENBLOCK") and name and not child.get("unnamed"):
            block = scope.blocks.setdefault(name, Scope(scope.module))
            _fill(block, child)
        else:
            _fill(scope, child)


def merge(into: Scope, other: Scope) -> None:
    """Add `other`'s names to `into`, block by block."""
    into.variables |= other.variables
    into.cells.update(other.cells)
    for name, block in other.blocks.items():
        merge(into.blocks.setdefault(name, Scope(block.module)), block)


def merged(trees: list[dict[str, Scope]]) -> dict[str, Scope]:
    """One hierarchy holding every name any configuration elaborates."""
    modules: dict[str, Scope] = {}
    for tree in trees:
        for name, scope in tree.items():
            merge(modules.setdefault(name, Scope(name)), scope)
    return modules


def _rename_cells(scope: Scope, origin: dict[str, str]) -> None:
    """Point every instance at its module's source name instead of its specialised one."""
    scope.cells = {name: origin.get(module, module) for name, module in scope.cells.items()}
    for block in scope.blocks.values():
        _rename_cells(block, origin)


def hierarchy(tree: dict) -> dict[str, Scope]:
    """Every module of a Verilator JSON tree (the netlist's MODULE nodes) as a Scope.

    Verilator names each parameter specialisation of a module apart
    (`KL_aaf_packetizer__pi0578be38`); the scopes are keyed by the name in the
    source (`origName`), with every specialisation's names merged, because that
    is the name a configuration line and a reader use."""
    nodes = [n for n in _children(tree) if n.get("type") == "MODULE"]
    origin = {n["name"]: n.get("origName", n["name"]) for n in nodes}
    modules: dict[str, Scope] = {}
    for module in nodes:
        name = origin[module["name"]]
        scope = Scope(name)
        _fill(scope, module)
        _rename_cells(scope, origin)
        merge(modules.setdefault(name, Scope(name)), scope)
    return modules


def resolve(modules: dict[str, Scope], module: str, steps: tuple[str, ...]) -> str | None:
    """The module that owns the signal at `steps` below `module`, or None if a step does not exist."""
    scope = modules.get(module)
    for position, step in enumerate(steps):
        if scope is None:
            return None
        last = position == len(steps) - 1
        if last and step in scope.variables:
            return scope.module
        if step in scope.blocks:
            scope = scope.blocks[step]
        elif step in scope.cells:
            scope = modules.get(scope.cells[step])
        else:
            return None
    return scope.module if scope is not None else None


def references(text: str, path: str, tops: set[str]) -> list[Reference]:
    """Every reference to a signal under one of `tops` in one file's text."""
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        for match in DOT_NAME.finditer(line):
            if match.group(1) in tops:
                steps = tuple(to_path(match.group(2)).split("."))
                found.append(Reference(path, number, match.group(0), match.group(1), steps))
        for match in VLT_VAR.finditer(line):
            found.append(Reference(path, number, match.group(0), match.group(1), (match.group(2),)))
    return found


def tracked_texts(repo: Path, roots: tuple[str, ...]) -> list[tuple[str, str]]:
    """(path, text) of every tracked text file under `roots`."""
    listing = subprocess.run(["git", "-C", str(repo), "ls-files", "-z", "--", *roots],
                             capture_output=True, check=True).stdout.decode()
    texts = []
    for name in filter(None, listing.split("\0")):
        try:
            texts.append((name, (repo / name).read_text()))
        except (UnicodeDecodeError, IsADirectoryError, FileNotFoundError):
            continue
    return texts


def double_trees(repo: Path, work: Path) -> list[dict[str, Scope]]:
    """The hierarchy of each test double, elaborated on its own."""
    trees = []
    for number, double in enumerate(DOUBLES):
        source = repo / double
        top = re.search(r"^module\s+(\w+)", source.read_text(), re.M)
        record = work / f"double{number}.record"
        record.write_text(f"top={top.group(1) if top else ''}\nsrc={source}\n")
        trees.append(hierarchy(verilator_tree(record, work / f"double{number}")))
    return trees


def verilator_tree(record: Path, work: Path, config: str = "") -> dict:
    """The elaborated hierarchy of a `run.sh --emit` record, from Verilator's JSON dump, with the
    top's parameters overridden by `config` (`NAME=VALUE,NAME=VALUE`)."""
    import region_equiv
    side = region_equiv.parse_record(record.read_text(), "design")
    overrides = [f"-G{item}" for item in config.split(",") if item]
    argv = ["verilator", "--json-only", "-Wno-fatal", "-Wno-lint", "-Wno-style", "--top-module", side.top, *overrides,
            *(f"-D{d}" for d in side.defines), *(f"-I{i}" for i in side.incdirs), *side.sources, "-Mdir", str(work)]
    result = subprocess.run(argv, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise ValueError(f"verilator --json-only failed:\n{result.stdout}{result.stderr}")
    return json.loads((work / f"V{side.top}.tree.json").read_text())


def matches_variable(modules: dict[str, Scope], ref: Reference) -> bool:
    """A configuration line's variable, which may be a wildcard, names at least one variable of its module."""
    scope = modules.get(ref.module)
    return scope is not None and any(fnmatch.fnmatchcase(v, ref.steps[0]) for v in scope.variables)


def check(modules: dict[str, Scope], refs: list[Reference], moved: dict[str, str]) -> list[str]:
    """One finding per reference that names a moved signal or does not resolve."""
    findings = []
    for ref in refs:
        old = ".".join(ref.steps)
        where = f"{ref.path}:{ref.line}: {ref.text}"
        if old in moved and ref.text.startswith(ref.module + "__DOT__"):
            findings.append(f"{where}: moved, read {ref.module}__DOT__{to_flat(moved[old])}")
        elif old in moved:
            owner = resolve(modules, ref.module, tuple(moved[old].split(".")))
            findings.append(f"{where}: moved, now -module \"{owner}\" (instance path {moved[old]})")
        elif ref.text.startswith("-module"):
            if ref.module in modules and not matches_variable(modules, ref):
                findings.append(f"{where}: module {ref.module} has no such variable")
        elif resolve(modules, ref.module, ref.steps) is None:
            findings.append(f"{where}: does not resolve")
    return findings


def rewrite(repo: Path, refs: list[Reference], moved: dict[str, str]) -> int:
    """Replace each `__DOT__` reference to a moved signal by its new name; how many files changed."""
    edits: dict[str, list[tuple[str, str]]] = {}
    for ref in refs:
        old = ".".join(ref.steps)
        if old in moved and ref.text.startswith(ref.module + "__DOT__"):
            new = f"{ref.module}__DOT__{to_flat(moved[old])}"
            edits.setdefault(ref.path, []).append((ref.text, new))
    for path, pairs in edits.items():
        text = (repo / path).read_text()
        for old, new in dict.fromkeys(pairs):
            text = re.sub(rf"\b{re.escape(old)}\b", new, text)
        (repo / path).write_text(text)
    return len(edits)


def run(args: argparse.Namespace) -> int:
    """Resolve every reference of the tree; exit status 0, 1 or 2."""
    try:
        trees = []
        for number, config in enumerate(["", *args.config]):
            with tempfile.TemporaryDirectory(prefix="probe_paths.") as scratch:
                trees.append(hierarchy(verilator_tree(args.record, Path(scratch), config)))
            print(f"probe_paths: configuration {number} ({config or 'the top defaults'}) elaborated")
        with tempfile.TemporaryDirectory(prefix="probe_paths.") as scratch:
            trees += double_trees(args.repo, Path(scratch))
        modules = merged(trees)
        moved = {row.old: row.new for row in proof_name_map.read(args.map)} if args.map else {}
    except (ValueError, OSError) as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 2
    tops = set(args.module) if args.module else set(modules)
    refs = [ref for path, text in tracked_texts(args.repo, ROOTS) for ref in references(text, path, tops)
            if ref.module in tops]
    findings = check(modules, refs, moved)
    if args.rewrite and moved:
        print(f"probe_paths: rewrote moved names in {rewrite(args.repo, refs, moved)} file(s)")
    for finding in findings:
        print(finding)
    distinct = len({(ref.module, ref.steps) for ref in refs})
    print(f"probe_paths: {len(refs)} reference(s) to {distinct} internal name(s), {len(findings)} finding(s)")
    return 1 if findings else 0


def main() -> int:
    """Parse the command line; run the check or the self-test."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--record", type=Path, help="run.sh --emit record of the design")
    parser.add_argument("--config", action="append", default=[], metavar="NAME=VALUE[,NAME=VALUE]",
                        help="also elaborate with these top parameters; a name may exist in any one (repeatable)")
    parser.add_argument("--module", action="append", default=[], help="only references under this module")
    parser.add_argument("--map", type=Path, help="name map of a move (scripts/proof_name_map.py)")
    parser.add_argument("--rewrite", action="store_true", help="with --map: rewrite the moved __DOT__ names")
    parser.add_argument("--repo", type=Path, default=REPO, help="the checkout whose files are searched")
    parser.add_argument("--selftest", action="store_true", help="run the planted-defect self-test")
    parser.add_argument("--require-tools", action="store_true", help="with --selftest: a skipped arm fails")
    args = parser.parse_args()
    if args.selftest:
        return selftest(args.require_tools)
    if not args.record:
        parser.error("--record is required")
    return run(args)


FIXTURE = """module leaf (input logic clk, output logic [3:0] q);
  logic [3:0] count_r;
  always_ff @(posedge clk) begin : count_step
    logic [3:0] next_v;
    next_v = count_r + 4'd1;
    count_r <= next_v;
  end : count_step
  assign q = count_r;
endmodule
module top (input logic clk, output logic [3:0] q);
  logic [3:0] seen_r;
  for (genvar i = 0; i < 2; i++) begin : g_lane
    logic lane_w;
    assign lane_w = q[i];
  end
  leaf u_leaf (.clk(clk), .q(q));
  always_ff @(posedge clk) seen_r <= q;
endmodule
"""
#: A bench that reads every kind of name the tool follows.
BENCH = """// reads
x = rootp->top__DOT__seen_r;
y = rootp->top__DOT__u_leaf__DOT__count_r;
z = rootp->top__DOT__g_lane__BRA__1__KET____DOT__lane_w;
w = rootp->top__DOT__u_leaf__DOT__count_step__DOT__next_v;
public_flat_rd -module "leaf" -var "count_r"
public_flat_rd -module "top" -var "seen_*"
"""


def _fixture_check(work: Path, bench: str, map_text: str = "") -> list[str]:
    """Run the check over a one-file fixture repository; its findings."""
    modules = hierarchy(verilator_tree(work / "fixture.record", work / "obj"))
    moved = {row.old: row.new for row in proof_name_map.parse(map_text)}
    return check(modules, references(bench, "bench.cpp", {"top"}), moved)


def selftest(require_tools: bool = False) -> int:
    """Every kind of reference resolves; a misspelt, a missing and a moved one are each reported."""
    from proof_selftest import Arms
    arms = Arms("probe_paths", require_tools)
    refs = references(BENCH, "bench.cpp", {"top"})
    arms.check("six references found, of both kinds", len(refs) == 6, str(refs))
    if not arms.needs("hierarchy arms", "verilator"):
        return arms.report()
    with tempfile.TemporaryDirectory(prefix="probe_paths_selftest.") as scratch:
        work = Path(scratch)
        (work / "fixture.sv").write_text(FIXTURE)
        (work / "fixture.record").write_text(f"top=top\nsrc={work / 'fixture.sv'}\n")
        clean = _fixture_check(work, BENCH)
        arms.check("every reference resolves", clean == [], "\n".join(clean))
        typo = _fixture_check(work, BENCH.replace("seen_r;", "sene_r;"))
        arms.check("a misspelt name is reported", len(typo) == 1 and "sene_r" in typo[0], "\n".join(typo))
        gone = _fixture_check(work, BENCH.replace('-var "count_r"', '-var "cnt_r"'))
        arms.check("a configuration line naming no variable is reported",
                   len(gone) == 1 and "no such variable" in gone[0], "\n".join(gone))
        moved = _fixture_check(work, BENCH, "seen_r  u_leaf.seen_r\n")
        arms.check("a moved name is reported with its new name",
                   len(moved) == 1 and "top__DOT__u_leaf__DOT__seen_r" in moved[0], "\n".join(moved))
        (work / "bench.cpp").write_text(BENCH)
        rewrite(work, references(BENCH, "bench.cpp", {"top"}), {"seen_r": "u_leaf.seen_r"})
        text = (work / "bench.cpp").read_text()
        arms.check("--rewrite renames the moved name and only it",
                   "top__DOT__u_leaf__DOT__seen_r;" in text and text.count("seen_r") == 1 + BENCH.count("seen_r") - 1
                   and '"seen_*"' in text, text)
    return arms.report()


if __name__ == "__main__":
    sys.exit(main())
