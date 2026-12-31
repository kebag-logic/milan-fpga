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
import proof_record  # noqa: E402
from proof_selftest import Arms  # noqa: E402

#: Where readers of internal names live.
ROOTS = ("tb", "sw", "syn", "scripts")
#: This tool's own source: its examples name signals it does not read.
SELF = "scripts/probe_paths.py"
#: Test doubles a bench compiles IN PLACE of a design module. A path through an
#: instance of the module may go through the double instead.
DOUBLES = ("tb/verilator/milan_dp_mclk/clkv_double.sv",)
#: Modules a bench reads that no tracked source defines, because a generator
#: writes them when that bench builds. A configuration line naming one is
#: outside this design, not a missing module.
GENERATED = {
    "VexiiRiscv": "the RV32 soft core, written by LiteX when a split-SoC bench builds",
    "RegFileMem": "VexiiRiscv's register file, in the same generated netlist",
}
#: A Verilator flattened name: a top, then one or more `__DOT__` steps. A
#: private member carries `__PVT__` before its top.
DOT_NAME = re.compile(r"\b(?:__PVT__)?([A-Za-z_][A-Za-z0-9_]*?)__DOT__([A-Za-z0-9_]+)")
#: Scopes whose variables are not members of the module: a function's or a
#: task's arguments and locals live only while it runs and have no flattened name.
CALL_SCOPES = ("FUNC", "TASK")
#: A Verilator configuration line naming one module's variable.
VLT_VAR = re.compile(r'-module\s+"([^"]+)"\s+-var\s+"([^"]+)"')
#: A generate-loop index in a flattened name, `g_lane__BRA__2__KET__` for `g_lane[2]`.
INDEX = re.compile(r"__BRA__(\d+)__KET__")
#: A module definition in a source file.
MODULE_DEF = re.compile(r"^\s*module\s+(?:automatic\s+|static\s+)?([A-Za-z_]\w*)", re.M)


@dataclass
class Scope:
    """One level of one elaborated module: its variables, its instances (each linked to the
    scope of the module it really instantiates) and its named blocks."""

    module: str
    variables: set[str] = field(default_factory=set)
    cells: dict[str, object] = field(default_factory=dict)
    blocks: dict[str, Scope] = field(default_factory=dict)


@dataclass
class Design:
    """One elaboration: the scope of every module specialisation, and the test doubles by module."""

    modules: dict[str, Scope]
    doubles: dict[str, list[Scope]] = field(default_factory=dict)

    def scopes(self, module: str) -> list[Scope]:
        """Every specialisation of the source module `module`, and its doubles."""
        return [s for s in self.modules.values() if s.module == module] + self.doubles.get(module, [])


@dataclass(frozen=True)
class Reference:
    """One place a file names an internal signal: a flattened name or a configuration line."""

    path: str
    line: int
    text: str
    module: str
    steps: tuple[str, ...]

    @property
    def configuration(self) -> bool:
        """A `-module ... -var ...` line, which names a module's variable rather than a path."""
        return self.text.startswith("-module")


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
        if kind in CALL_SCOPES:
            continue
        if kind == "VAR":
            scope.variables.add(name)
        elif kind == "CELL":
            scope.cells[name] = child.get("modName") or child.get("modp", "")
        elif kind in ("BEGIN", "GENBLOCK") and name and not child.get("unnamed"):
            block = scope.blocks.setdefault(name, Scope(scope.module))
            _fill(block, child)
        else:
            _fill(scope, child)


def _link(scope: Scope, modules: dict[str, Scope]) -> None:
    """Replace each instance's module name by the scope of that very specialisation."""
    scope.cells = {name: modules[module] for name, module in scope.cells.items() if module in modules}
    for block in scope.blocks.values():
        _link(block, modules)


def hierarchy(tree: dict) -> Design:
    """Every module specialisation of a Verilator JSON tree (the netlist's MODULE nodes).

    Verilator names each parameter specialisation apart
    (`KL_aaf_packetizer__pi0578be38`). They are kept apart, so a path is always
    walked through the module each instance really is; each scope carries the
    name in the source (`origName`), which is the name a reader uses.

    An instance names its module by that name (`modName`, Verilator 5.054) or
    only by the node's address (`modp`, 5.050)."""
    modules, named = {}, {}
    for node in (n for n in _children(tree) if n.get("type") == "MODULE"):
        scope = Scope(node.get("origName", node["name"]))
        _fill(scope, node)
        modules[node["name"]] = named[node["name"]] = scope
        if "addr" in node:
            named[node["addr"]] = scope
    for scope in modules.values():
        _link(scope, named)
    return Design(modules)


def walk(design: Design, scope: Scope, steps: tuple[str, ...]) -> str | None:
    """The source module owning the variable at `steps` below `scope`, or None.

    The last step must be a variable; an instance or a block is not a signal."""
    step, rest = steps[0], steps[1:]
    if not rest:
        return scope.module if step in scope.variables else None
    if step in scope.blocks:
        return walk(design, scope.blocks[step], rest)
    child = scope.cells.get(step)
    if child is None:
        return None
    for alternative in [child, *design.doubles.get(child.module, [])]:
        owner = walk(design, alternative, rest)
        if owner is not None:
            return owner
    return None


def resolve(designs: list[Design], module: str, steps: tuple[str, ...]) -> str | None:
    """The owner of `steps` below `module` in any one elaboration, or None."""
    for design in designs:
        for root in design.scopes(module):
            owner = walk(design, root, steps)
            if owner is not None:
                return owner
    return None


def references(text: str, path: str) -> list[Reference]:
    """Every flattened name, whatever its top, and every configuration line, in one file's text."""
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        for match in DOT_NAME.finditer(line):
            steps = tuple(to_path(match.group(2)).split("."))
            found.append(Reference(path, number, match.group(0), match.group(1), steps))
        for match in VLT_VAR.finditer(line):
            found.append(Reference(path, number, match.group(0), match.group(1), (match.group(2),)))
    return found


def tracked_texts(repo: Path, roots: tuple[str, ...]) -> list[tuple[str, str]]:
    """(path, text) of every tracked text file under `roots`, except this tool's own source."""
    listing = subprocess.run(["git", "-C", str(repo), "ls-files", "-z", "--", *roots],
                             capture_output=True, check=True).stdout.decode()
    texts = []
    for name in filter(None, listing.split("\0")):
        if name == SELF:
            continue
        try:
            texts.append((name, (repo / name).read_text()))
        except (UnicodeDecodeError, IsADirectoryError, FileNotFoundError):
            continue
    return texts


def defined_modules(repo: Path, sources: tuple[str, ...]) -> set[str]:
    """Every module defined in a tracked HDL source, submodules included, or in the record's sources."""
    listing = subprocess.run(["git", "-C", str(repo), "ls-files", "-z", "--recurse-submodules", "--",
                              "*.sv", "*.svh", "*.v"], capture_output=True, check=True).stdout.decode()
    paths = [repo / name for name in filter(None, listing.split("\0"))] + [Path(s) for s in sources]
    names: set[str] = set()
    for path in paths:
        try:
            names |= set(MODULE_DEF.findall(path.read_text(errors="replace")))
        except OSError:
            continue
    return names


def double_scopes(repo: Path, work: Path) -> dict[str, list[Scope]]:
    """Each test double's module scopes, elaborated on its own, by source module name."""
    doubles: dict[str, list[Scope]] = {}
    for number, double in enumerate(DOUBLES):
        source = repo / double
        if not source.is_file():
            continue
        top = re.search(r"^module\s+(\w+)", source.read_text(), re.M)
        record = work / f"double{number}.record"
        record.write_text(f"top={top.group(1) if top else ''}\nsrc={source}\n")
        for scope in hierarchy(verilator_tree(record, work / f"double{number}")).modules.values():
            doubles.setdefault(scope.module, []).append(scope)
    return doubles


def verilator_tree(record: Path, work: Path, config: str = "") -> dict:
    """The elaborated hierarchy of a `run.sh --emit` record, from Verilator's JSON dump, with the
    top's parameters overridden by `config` (`NAME=VALUE,NAME=VALUE`)."""
    side = proof_record.parse_record(record.read_text(), "design")
    overrides = [f"-G{item}" for item in config.split(",") if item]
    argv = ["verilator", "--json-only", "-Wno-fatal", "-Wno-lint", "-Wno-style", "--top-module", side.top, *overrides,
            *(f"-D{d}" for d in side.defines), *(f"-I{i}" for i in side.incdirs), *side.sources, "-Mdir", str(work)]
    result = subprocess.run(argv, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise ValueError(f"verilator --json-only failed:\n{result.stdout}{result.stderr}")
    return json.loads((work / f"V{side.top}.tree.json").read_text())


def matches_variable(designs: list[Design], ref: Reference) -> bool:
    """A configuration line's variable, which may be a wildcard, names a variable of its module."""
    return any(fnmatch.fnmatchcase(variable, ref.steps[0])
               for design in designs for scope in design.scopes(ref.module) for variable in scope.variables)


@dataclass(frozen=True)
class Move:
    """The name map of a move, relative to the parent module it moved out of."""

    parent: str
    rows: dict[str, str] = field(default_factory=dict)

    def new_name(self, ref: Reference) -> str | None:
        """The path a reference to a moved signal of the parent must now use, or None."""
        return self.rows.get(".".join(ref.steps)) if ref.module == self.parent else None


def moved_finding(designs: list[Design], ref: Reference, new: str) -> str:
    """The finding for a reference to a moved signal: where it must point now, and whether that exists."""
    owner = resolve(designs, ref.module, tuple(new.split(".")))
    if owner is None:
        return f"moved to {new}, which does not exist in the candidate"
    if ref.configuration:
        return f"moved, now -module \"{owner}\" (instance path {new})"
    return f"moved, read {ref.module}__DOT__{to_flat(new)}"


def outside(ref: Reference, tops: set[str], known: set[str], defined: set[str]) -> bool:
    """A reference into a module this run does not check: another bench's top, or a module outside the design.

    A flattened name is checked only under the given tops; under any other
    module it belongs to another bench. A configuration line is checked when its
    module is part of the elaboration."""
    if ref.configuration:
        return ref.module not in known and ref.module in defined
    return ref.module not in tops and ref.module in defined | known


def check(designs: list[Design], refs: list[Reference], move: Move, defined: set[str],
          tops: set[str]) -> list[str]:
    """One finding per reference that names a moved signal, does not resolve, or names no module.

    A flattened name whose top is no module at all (`toop__DOT__x`) is a
    finding, not a reference to skip: it reads nothing."""
    findings = []
    known = {scope.module for design in designs for scope in design.modules.values()}
    known |= {module for design in designs for module in design.doubles}
    for ref in refs:
        where = f"{ref.path}:{ref.line}: {ref.text}"
        new = move.new_name(ref)
        if outside(ref, tops, known, defined):
            continue
        if not ref.configuration and ref.module not in tops:
            findings.append(f"{where}: top {ref.module} is no module")
        elif new is not None:
            findings.append(f"{where}: {moved_finding(designs, ref, new)}")
        elif ref.configuration and ref.module not in known:
            findings.append(f"{where}: module {ref.module} does not exist")
        elif ref.configuration:
            if not matches_variable(designs, ref):
                findings.append(f"{where}: module {ref.module} has no such variable")
        elif resolve(designs, ref.module, ref.steps) is None:
            findings.append(f"{where}: does not resolve")
    return findings


def rewrite(repo: Path, refs: list[Reference], move: Move, designs: list[Design]) -> int:
    """Replace each flattened reference to a moved signal by its new name, when that exists; files changed."""
    edits: dict[str, list[tuple[str, str]]] = {}
    for ref in refs:
        new = move.new_name(ref)
        if new is not None and not ref.configuration and resolve(designs, ref.module, tuple(new.split("."))):
            edits.setdefault(ref.path, []).append((ref.text, f"{ref.module}__DOT__{to_flat(new)}"))
    for path, pairs in edits.items():
        text = (repo / path).read_text()
        for old, new in dict.fromkeys(pairs):
            text = re.sub(rf"\b{re.escape(old)}\b", new, text)
        (repo / path).write_text(text)
    return len(edits)


def designs_of(args: argparse.Namespace) -> list[Design]:
    """One elaboration per configuration, each with the test doubles."""
    designs = []
    with tempfile.TemporaryDirectory(prefix="probe_paths.") as scratch:
        doubles = double_scopes(args.repo, Path(scratch))
        for number, config in enumerate(["", *args.config]):
            design = hierarchy(verilator_tree(args.record, Path(scratch) / f"config{number}", config))
            design.doubles = doubles
            designs.append(design)
            print(f"probe_paths: configuration {number} ({config or 'the top defaults'}) elaborated")
    return designs


def run(args: argparse.Namespace) -> int:
    """Resolve every reference of the tree; exit status 0, 1 or 2."""
    try:
        side = proof_record.parse_record(args.record.read_text(), "design")
        designs = designs_of(args)
        move = Move(side.top, {row.old: row.new for row in proof_name_map.read(args.map)} if args.map else {})
        defined = defined_modules(args.repo, side.sources) | set(GENERATED)
    except (ValueError, OSError, proof_record.Refused) as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 2
    tops = set(args.module) | {side.top}
    refs = [ref for path, text in tracked_texts(args.repo, ROOTS) for ref in references(text, path)]
    findings = check(designs, refs, move, defined, tops)
    if args.rewrite and move.rows:
        print(f"probe_paths: rewrote moved names in {rewrite(args.repo, refs, move, designs)} file(s)")
    for finding in findings:
        print(finding)
    known = {scope.module for design in designs for scope in design.modules.values()}
    skipped = sum(1 for ref in refs if outside(ref, tops, known, defined))
    distinct = len({(ref.module, ref.steps) for ref in refs})
    print(f"probe_paths: {len(refs)} reference(s) to {distinct} internal name(s), {skipped} under other tops or "
          f"in modules outside this design, {len(findings)} finding(s)")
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


#: Two specialisations of `leaf`: only the W=8 one has the block g_wide. The
#: function f's local `ghost` is no member of top.
FIXTURE = """module leaf #(parameter int W = 4) (input logic clk, output logic [3:0] q);
  logic [3:0] count_r;
  always_ff @(posedge clk) begin : count_step
    logic [3:0] next_v;
    next_v = count_r + 4'd1;
    count_r <= next_v;
  end : count_step
  if (W == 8) begin : g_wide
    logic wide_r;
    always_ff @(posedge clk) wide_r <= count_r[0];
  end
  assign q = count_r;
endmodule
module top (input logic clk, output logic [3:0] q, output logic [3:0] p);
  logic [3:0] seen_r;
  for (genvar i = 0; i < 2; i++) begin : g_lane
    logic lane_w;
    assign lane_w = q[i];
  end
  function automatic logic [3:0] f(input logic [3:0] arg);
    logic [3:0] ghost;
    ghost = arg + 4'd1;
    return ghost;
  endfunction
  logic [3:0] f_w;
  assign f_w = f(q);
  leaf #(.W(4)) u_a (.clk(clk), .q(q));
  leaf #(.W(8)) u_b (.clk(clk), .q(p));
  always_ff @(posedge clk) seen_r <= q;
endmodule
"""
#: The same design after seen_r moved from top into leaf (instance u_a).
MOVED = FIXTURE.replace("  logic [3:0] seen_r;\n  for", "  for").replace(
    "  always_ff @(posedge clk) seen_r <= q;\n", "").replace(
    "  assign q = count_r;\n", "  logic [3:0] seen_r;\n  always_ff @(posedge clk) seen_r <= count_r;\n"
    "  assign q = count_r;\n")
#: A bench that reads every kind of name the tool follows.
BENCH = """// reads
x = rootp->top__DOT__seen_r;
y = rootp->top__DOT__u_a__DOT__count_r;
z = rootp->top__DOT__g_lane__BRA__1__KET____DOT__lane_w;
w = rootp->top__DOT__u_a__DOT__count_step__DOT__next_v;
v = rootp->top__DOT__u_b__DOT__g_wide__DOT__wide_r;
public_flat_rd -module "leaf" -var "count_r"
public_flat_rd -module "top" -var "seen_*"
"""
#: Each arm: (name, edit of BENCH, words every finding of the one expected must hold).
DEFECTS = (
    ("a misspelt name", ("seen_r;", "sene_r;"), ("sene_r", "does not resolve")),
    ("a path spliced across two specialisations", ("u_b__DOT__g_wide", "u_a__DOT__g_wide"), ("does not resolve",)),
    ("a path ending on an instance", ("u_a__DOT__count_r;", "u_a;"), ("does not resolve",)),
    ("a path ending on a block", ("g_lane__BRA__1__KET____DOT__lane_w", "g_lane__BRA__1__KET__"),
     ("does not resolve",)),
    ("a configuration line naming no variable", ('-var "count_r"', '-var "cnt_r"'), ("no such variable",)),
    ("a configuration line naming no module", ('-module "leaf"', '-module "lef"'), ("module lef does not exist",)),
    ("a function's local variable", ("top__DOT__seen_r;", "top__DOT__ghost;"), ("top__DOT__ghost", "does not resolve")),
    ("a misspelt top", ("top__DOT__u_a__DOT__count_r", "toop__DOT__missing"), ("toop__DOT__missing", "no module")),
)
#: Astra's bench for the command line: a function local and a misspelt top, both findings.
GHOST_BENCH = "a = rootp->top__DOT__ghost;\nb = rootp->toop__DOT__missing;\n"


def _design(work: Path, name: str, source: str) -> list[Design]:
    """The one elaboration of a fixture design."""
    (work / f"{name}.sv").write_text(source)
    (work / f"{name}.record").write_text(f"top=top\nsrc={work / (name + '.sv')}\n")
    return [hierarchy(verilator_tree(work / f"{name}.record", work / f"obj_{name}"))]


def _link_arms(arms: Arms, work: Path) -> None:
    """An instance's module is found by its name alone and by its address alone, whatever this Verilator writes."""
    names, cells, todo = {}, [], [verilator_tree(work / "fixture.record", work / "obj_links")]
    tree = todo[0]
    while todo:
        node = todo.pop()
        todo.extend(_children(node))
        if node.get("type") == "MODULE":
            names[node["addr"]] = node["name"]
        elif node.get("type") == "CELL":
            cells.append((node, node["modp"]))
    for form, link in (("name", lambda address: {"modName": names[address]}),
                       ("address", lambda address: {"modp": address})):
        for cell, address in cells:
            cell.pop("modName", None)
            cell.pop("modp", None)
            cell.update(link(address))
        found = _findings([hierarchy(tree)], BENCH)
        arms.check(f"every reference resolves when an instance names its module by {form} alone",
                   bool(cells) and found == [], "\n".join(found))


def _findings(designs: list[Design], bench: str, map_text: str = "") -> list[str]:
    """The check of one bench text against a fixture design; its findings."""
    move = Move("top", {row.old: row.new for row in proof_name_map.parse(map_text)})
    return check(designs, references(bench, "bench.cpp"), move, {"top", "leaf"}, {"top"})


def _cli_arm(arms: Arms, work: Path) -> None:
    """The command line on a throwaway repository: report, rewrite, then a clean rescan."""
    repo = work / "repo"
    (repo / "tb").mkdir(parents=True)
    (repo / "scripts").mkdir()
    (repo / "tb" / "bench.cpp").write_text(BENCH.replace('public_flat_rd -module "top" -var "seen_*"\n', ""))
    (repo / SELF).write_text("// an example in the tool's own text: top__DOT__no_such_r\n")
    (repo / "moved.map").write_text("seen_r  u_a.seen_r\n")
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    argv = [sys.executable, str(Path(__file__).resolve()), "--record", str(work / "moved.record"),
            "--repo", str(repo), "--map", str(repo / "moved.map")]
    first = subprocess.run([*argv, "--rewrite"], capture_output=True, text=True, check=False)
    second = subprocess.run(argv, capture_output=True, text=True, check=False)
    text = (repo / "tb" / "bench.cpp").read_text()
    arms.check("--rewrite: the moved name is reported, rewritten, and a rescan is clean",
               first.returncode == 1 and second.returncode == 0 and "top__DOT__u_a__DOT__seen_r;" in text,
               f"{first.stdout}{first.stderr}\n--\n{second.stdout}{second.stderr}")
    arms.check("the tool's own examples are not read", "no_such_r" not in first.stdout + second.stdout,
               first.stdout + second.stdout)


def _cli_ghost_arm(arms: Arms, work: Path) -> None:
    """The command line on a bench reading a function local and a misspelt top: two findings, exit 1."""
    repo = work / "ghost"
    (repo / "tb").mkdir(parents=True)
    (repo / "tb" / "ghost.cpp").write_text(GHOST_BENCH)
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--record", str(work / "fixture.record"),
                             "--repo", str(repo)], capture_output=True, text=True, check=False)
    expected = ("top__DOT__ghost: does not resolve", "toop__DOT__missing: top toop is no module",
                "2 reference(s)", "2 finding(s)")
    arms.check("CLI: a function local and a misspelt top are both findings, exit 1",
               result.returncode == 1 and all(word in result.stdout for word in expected),
               f"exit {result.returncode}: {result.stdout}{result.stderr}")


def _map_refused(text: str) -> bool:
    """Whether the map's reader refuses this text."""
    try:
        proof_name_map.parse(text)
    except ValueError:
        return True
    return False


def _move_arms(arms: Arms, moved: list[Design]) -> None:
    """A move: each old reference is reported with a new name that exists, and only under the parent."""
    bench = BENCH.replace('"seen_*"', '"seen_r"') + 'public_flat_rd -module "leaf" -var "seen_r"\n'
    found = _findings(moved, bench, "seen_r  u_a.seen_r\n")
    expected = ("read top__DOT__u_a__DOT__seen_r", 'now -module "leaf"')
    arms.check("a moved name is reported with its new name, a configuration line with its new module",
               len(found) == 2 and all(any(word in f for f in found) for word in expected), "\n".join(found))
    shaped = "seen_r  u_a.seen_r  only:*-split,gate-a\n"
    arms.check("a row that names its shapes is read like any other, and written back as it was",
               found != [] and _findings(moved, bench, shaped) == found
               and proof_name_map.render(proof_name_map.parse(shaped), "x") == f"# x\n{shaped}", "the findings differ")
    refused = [text for text in ("only:", "only:a,,b", "only:a;b", "split", "only:a  only:b")
               if not _map_refused(f"seen_r  u_a.seen_r  {text}\n")]
    arms.check("a third column that does not name shapes is refused", not refused, f"read: {refused}")
    wrong = _findings(moved, BENCH, "seen_r  u_a.seen_q\n")
    arms.check("a move to a name the candidate lacks is reported",
               any("does not exist in the candidate" in f for f in wrong), "\n".join(wrong))


def selftest(require_tools: bool = False) -> int:
    """Every kind of reference resolves; each planted defect is reported, alone."""
    arms = Arms("probe_paths", require_tools)
    refs = references(BENCH, "bench.cpp")
    arms.check("seven references found, of both kinds", len(refs) == 7, str(refs))
    if not arms.needs("hierarchy arms", "verilator", "git"):
        return arms.report()
    with tempfile.TemporaryDirectory(prefix="probe_paths_selftest.") as scratch:
        work = Path(scratch)
        designs = _design(work, "fixture", FIXTURE)
        clean = _findings(designs, BENCH)
        arms.check("every reference resolves", clean == [], "\n".join(clean))
        for name, (old, new), words in DEFECTS:
            found = _findings(designs, BENCH.replace(old, new, 1))
            arms.check(f"{name} is reported", len(found) == 1 and all(w in found[0] for w in words), "\n".join(found))
        _link_arms(arms, work)
        moved = _design(work, "moved", MOVED)
        _move_arms(arms, moved)
        _cli_arm(arms, work)
        _cli_ghost_arm(arms, work)
    return arms.report()


if __name__ == "__main__":
    sys.exit(main())
