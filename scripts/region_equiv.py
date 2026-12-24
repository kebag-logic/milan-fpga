#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Prove that moving RTL from a parent into a child module changed nothing (level E1).

Why this exists. A refactoring pull request that moves a block of logic out of
a large parent, such as hdl/milan/milan_datapath.sv, into a new child module
must leave the hardware exactly as it was. Simulation shows only the cases a
bench reaches. This tool proves it for every input sequence, with the two
tools the open-synthesis gate already pins: sv2v and Yosys. What it cannot
prove it refuses, with exit 2, rather than pass.

How it works. Each side, the parent tree ("gold") and the candidate ("gate"),
is described by the record `syn/yosys/run.sh --emit <top>` prints for its own
checkout: the top, its defines, include directories and sources. Each side is
converted by sv2v, with converted elaboration errors restored as the synthesis
gate restores them, and elaborated in full with `hierarchy -check`, so a
geometry the RTL refuses is refused here too. Then every module but the top
and, on the gate side, the new child becomes a black box: after elaboration,
so each keeps the port widths its parameters gave it. Both sides are
flattened.

After flattening, a moved register is called `u_child.x` instead of `x`, and
Yosys can no longer pair it with the parent's `x`. The name map
(scripts/proof_name_map.py) renames each one back.

The structure check (scripts/region_structure.py) pairs every register one to
one and refuses what the proof cannot see: an unnamed register, a clock that is
not a top input, several clocks without a reviewed clock map, latches. It also
compares the black boxes, the top's ports and each register pair's cell type.

The proof itself is combinational (scripts/region_cut.py). Every register is
cut into a current state both sides share and the inputs of its next state
(data, clock, enable, resets), and `equiv_simple` proves every output, every
input of every black box and every next-state input equal; the verdict is
`equiv_status -assert`. The result is a statement about the whole parent: from
any state in which each register equals its partner, both sides produce the
same outputs and step to equal states, whatever order the clocks tick in.

Every proof carries its negative control. After the proof passes, the same run
is repeated with one inverter planted in the moved logic, on a moved
register's next state, and that run must fail and name it. A proof that cannot
refuse a planted defect proves nothing.

Refusals, before any proof is attempted:
  * a variable declared with an initial value (`logic [7:0] r = 8'd0;`) in a
    kept module: splitting one is not equivalent, and only the Vivado elaborator
    rejects the broken form (CONTRIBUTING.md, "It analyses; it does not
    elaborate");
  * a memory in a kept module: level E1 compares logic, not memories; such a
    region needs level E2 (eqy, with the memory as a matched black box);
  * a black-box module whose text differs between the sides;
  * a reviewed name map that does not hold every derived pair exactly;
  * the clocks and storage above that the structure check refuses;
  * a kept module missing from the sv2v output, or an instance of another type.

Usage:

    syn/yosys/run.sh --emit milan_datapath > parent.record       # in the parent checkout
    syn/yosys/run.sh --emit milan_datapath > candidate.record    # in the candidate checkout
    python3 scripts/region_equiv.py --gold parent.record --gate candidate.record \\
        --child KL_ctr_change_arb --instance u_ctr_arb --write-map ctr_arb.map \\
        --clock-map clocks.map
    python3 scripts/region_equiv.py --selftest

Exit 0 = proven and the planted defect refused; 1 = not proven, or the planted
defect was not refused; 2 = refused input, a tool error or a missing tool.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "syn" / "yosys"))

import enforce_elaboration  # noqa: E402
import proof_name_map  # noqa: E402
import region_cut  # noqa: E402
from proof_record import Refused, Side, parse_record  # noqa: E402
import region_structure  # noqa: E402

#: sv2v's own helper signals; `_sv2v_0` starts every always_comb at time zero
#: and carries an initial value that is not the design's.
SV2V_PREFIX = "_sv2v_"
#: sv2v's runtime starts one OS thread per core. On a many-core host, several
#: conversions at once (the self-test runs eight proofs) exceed a container's
#: process limit; four threads cost about two seconds on the datapath.
SV2V_THREADS = ("+RTS", "-N4", "-RTS")
#: A memory-image load, removed from the copies whose memories are not proven.
READMEM = re.compile(r"\$readmem[hb]\s*\([^;]*\)\s*;")
#: Turn every instance of a black-box module (a module, or one specialised by
#: its parameters, `$paramod...`) into top-level ports, and no Yosys cell.
EVERT = "expose -evert t:* t:$* %d t:$paramod* %u"
#: After the cut no storage may be left: one would be compared as a free signal.
NO_STORAGE = "select -assert-none " + " ".join(
    f"t:{kind}" for kind in sorted(region_structure.FLIP_FLOPS | region_structure.UNSUPPORTED))
#: The lines of `equiv_status` the verdict is read from.
STATUS_TOTAL = re.compile(r"^Found (\d+) \$equiv cells in ", re.M)
STATUS_SPLIT = re.compile(r"^\s*Of those cells (\d+) are proven and (\d+) are unproven\.", re.M)
STATUS_CELL = re.compile(r"^\s*Unproven \$equiv \S+: (.*)$", re.M)
STATUS_NAME = re.compile(r"\\?(\S+?)_gold(?: \[(\d+)\])?(?: |$)")


@dataclass
class Verdict:
    """What one comparison run showed."""

    outcome: str
    cells: int = 0
    unproven: list[str] = field(default_factory=list)
    reason: str = ""


def run_tool(argv: list[str], log: Path, cwd: Path) -> int:
    """Run one tool with its whole output in `log`; its exit status."""
    with log.open("w") as sink:
        return subprocess.run(argv, cwd=cwd, stdout=sink, stderr=subprocess.STDOUT, check=False).returncode


def convert(side: Side, work: Path) -> str:
    """sv2v the side's sources, with converted elaboration errors restored as `$error`."""
    output = work / f"{side.label}.v"
    argv = ["sv2v", f"--top={side.top}", *(f"-D{d}" for d in side.defines), *(f"-I{i}" for i in side.incdirs),
            *side.sources, "-w", str(output), *SV2V_THREADS]
    if run_tool(argv, work / f"{side.label}.sv2v.log", work) != 0:
        raise Refused(f"{side.label}: sv2v failed, see {work / (side.label + '.sv2v.log')}")
    return enforce_elaboration.enforce(output.read_text())


def check_kept(verilog: str, keep: tuple[str, ...], label: str) -> None:
    """Refuse a side whose sv2v output lacks a module that must be kept as logic."""
    missing = [name for name in keep if name not in region_structure.module_texts(verilog)]
    if missing:
        raise Refused(f"{label}: module(s) {', '.join(missing)} not found in the sv2v output")


def yosys(script: str, work: Path, name: str) -> Path:
    """Run a Yosys script from `work`; the log path. Raises Refused, with Yosys's error, on a failure."""
    (work / f"{name}.ys").write_text(script)
    log = work / f"{name}.log"
    if run_tool(["yosys", "-q", "-l", str(log), f"{name}.ys"], work / f"{name}.out", work) != 0:
        errors = [line for line in (work / f"{name}.out").read_text().splitlines() if "ERROR" in line]
        error = errors[0] if errors else "no error line"
        raise Refused(f"yosys {name} failed: {error}{quoted_source(work, error)} (see {log})")
    return log


def quoted_source(work: Path, error: str) -> str:
    """The source line a Yosys error points at, so an elaboration guard's own message is shown."""
    found = re.match(r"(\S+\.v):(\d+):", error)
    source = work / found.group(1) if found else None
    if source is None or not source.is_file():
        return ""
    lines = source.read_text().splitlines()
    number = int(found.group(2))
    return f"\n  at: {lines[number - 1].strip()[:240]}" if 0 < number <= len(lines) else ""


def chparams(params: list[str]) -> str:
    """The `hierarchy` options of the top parameter overrides."""
    return " ".join(f"-chparam {name} {value}" for name, value in (p.split("=", 1) for p in params))


def black_boxes(top: str, instance: str | None) -> str:
    """Every module but the top and the moved child's (specialised) module, as a Yosys selection."""
    return f"* {top} %d" + (f" {top}/c:{instance} %M %d" if instance else "")


def elaborate_script(side: Side, params: list[str], instance: str | None) -> str:
    """Elaborate the whole side, make every module but the kept ones a black box, then flatten.

    The elaboration is checked, so an active elaboration guard fails here, and
    the black boxes are made after it, so each keeps the port widths its
    parameters gave it."""
    return "\n".join([
        f"read_verilog {side.label}.full.v",
        f"tee -q -o {side.label}.modules.txt ls",
        f"hierarchy -check -top {side.top} {chparams(params)}".rstrip(),
        *([f"tee -q -o {side.label}.instance.txt dump {side.top}/c:{instance}"] if instance else []),
        f"blackbox {black_boxes(side.top, instance)}",
        "proc -norom",
        f"tee -q -o {side.label}.init.txt select -list a:init",
        "memory -nomap",
        f"tee -q -o {side.label}.mem.txt select -list t:$mem_v2",
        "flatten",
        "opt_clean",
        f"tee -q -o {side.label}.names.txt select -list {side.top}/w:* {side.top}/c:*",
        f"write_json {side.label}.flat.json",
    ]) + "\n"


def listed(path: Path, top: str) -> set[str]:
    """The public wire and instance names of a `select -list` file, without the module
    prefix; Yosys's own `$`-names are left out."""
    names = set()
    for line in path.read_text().splitlines():
        name = line.strip().removeprefix(top + "/").lstrip("\\")
        if name and not name.startswith("$"):
            names.add(name)
    return names


def check_refusals(side: Side, work: Path) -> None:
    """Refuse a side whose kept modules hold an initialised variable or a memory."""
    inits = sorted(n for n in (line.strip() for line in (work / f"{side.label}.init.txt").read_text().splitlines())
                   if n and SV2V_PREFIX not in n)
    if inits:
        raise Refused(f"{side.label}: variable(s) declared with an initial value: {', '.join(inits)}")
    memories = [n for n in (work / f"{side.label}.mem.txt").read_text().split() if n]
    if memories:
        raise Refused(f"{side.label}: memory in the compared logic ({', '.join(memories)}): use level E2 (eqy)")


def check_instance(side: Side, work: Path, child: str, instance: str) -> None:
    """Refuse a candidate whose top has no `instance`, or one of a type other than `child`."""
    dump = (work / f"{side.label}.instance.txt").read_text()
    found = re.search(r"^\s*cell (\S+) (\S+)$", dump, re.M)
    if not found:
        raise Refused(f"{side.label}: {side.top} has no instance {instance}")
    if not re.search(rf"(^|\\){re.escape(child)}(\\|$)", found.group(1)):
        raise Refused(f"{side.label}: {instance} is a {found.group(1)}, not a {child}")


def prepare(side: Side, work: Path, params: list[str], move: Move | None = None) -> tuple[set[str], str]:
    """Convert, elaborate and check one side; the names of its top and its sv2v text."""
    verilog = convert(side, work)
    check_kept(verilog, side.keep, side.label)
    # Black boxes need only their ports, but Yosys still opens every $readmemh
    # image of a module it reads; the ROM images are not ours to build here.
    (work / f"{side.label}.full.v").write_text(READMEM.sub(";", verilog))
    instance = move.instance if move else None
    yosys(elaborate_script(side, params, instance), work, f"{side.label}.elab")
    inventory = region_structure.inventory_refusals(verilog, (work / f"{side.label}.modules.txt").read_text(),
                                                    side.label)
    if inventory:
        raise Refused("; ".join(inventory))
    check_refusals(side, work)
    if move:
        check_instance(side, work, move.child, move.instance)
    return listed(work / f"{side.label}.names.txt", side.top), verilog


def rename_commands(rows: list[proof_name_map.Row]) -> list[str]:
    """Yosys commands that give each moved signal its parent name back."""
    return [f"rename {row.new} {row.old}" for row in rows]


def compare_script(top: str, renames: list[str], gate_json: str, status: str) -> str:
    """Pair the two cut sides by name and prove every pair equal.

    `expose -evert` turns each black-box instance into top-level ports named
    `<instance>.<port>`: its outputs become inputs both sides share, and its
    inputs become outputs that are compared, so the wiring into every untouched
    child is proven too."""
    return "\n".join([
        "read_json gold.cut.json", EVERT, NO_STORAGE, f"rename {top} gold", "design -stash gold",
        f"read_json {gate_json}", f"cd {top}", *renames, "cd ..",
        EVERT, NO_STORAGE, f"rename {top} gate", "design -stash gate",
        "design -copy-from gold -as gold gold", "design -copy-from gate -as gate gate",
        "equiv_make gold gate equiv", "hierarchy -top equiv",
        "equiv_simple",
        f"tee -o {status} equiv_status", "equiv_status -assert",
    ]) + "\n"


def shown(name: str) -> str:
    """A cut port named for a reader: `cut:x[0]:D` is the D input of register x[0]."""
    if not name.startswith("cut:"):
        return name
    register, _, port = name.removeprefix("cut:").partition(":")
    return f"{register} ({port})" if port else register


def unproven_names(status: str) -> list[str]:
    """The parent-side name of each unproven cell; a line in an unknown spelling is kept whole."""
    names = []
    for line in STATUS_CELL.findall(status):
        found = STATUS_NAME.match(line)
        if not found:
            names.append(line.strip())
        else:
            names.append(shown(found.group(1)) + (f"[{found.group(2)}]" if found.group(2) else ""))
    return sorted(set(names))


def read_verdict(status_code: int, status: str, log: str) -> Verdict:
    """Proven, not proven, or inconclusive, from Yosys's exit status, the status text and its log.

    Proven needs a clean exit, at least one cell and every cell proven. Not
    proven needs the failure of `equiv_status -assert` itself, with a count of
    unproven cells that matches the cells listed. Anything else is a tool error
    or an output this tool does not know, and never counts either way."""
    total, split = STATUS_TOTAL.search(status), STATUS_SPLIT.search(status)
    if not total or not split:
        return Verdict("inconclusive", reason="equiv_status printed no cell count")
    cells, proven, unproven = int(total.group(1)), int(split.group(1)), int(split.group(2))
    listed_cells = STATUS_CELL.findall(status)
    if cells == 0 or proven + unproven != cells:
        return Verdict("inconclusive", cells, reason=f"{cells} cells, {proven} proven, {unproven} unproven")
    if status_code == 0 and unproven == 0 and not listed_cells:
        return Verdict("proven", cells)
    asserted = re.search(rf"ERROR: Found {unproven} unproven \$equiv cells in 'equiv_status -assert'", log)
    if status_code != 0 and unproven > 0 and asserted and len(listed_cells) == unproven:
        return Verdict("not proven", cells, unproven_names(status))
    return Verdict("inconclusive", cells, reason=f"exit {status_code} with {unproven} unproven listed as "
                                                 f"{len(listed_cells)}")


def compare(work: Path, top: str, renames: list[str], gate_json: str = "gate.cut.json") -> Verdict:
    """One comparison run, of the cut candidate or of its planted copy."""
    name = "plant" if "plant" in gate_json else "prove"
    status = work / f"{name}.status.txt"
    status.unlink(missing_ok=True)
    (work / f"{name}.ys").write_text(compare_script(top, renames, gate_json, status.name))
    code = run_tool(["yosys", "-q", f"{name}.ys"], work / f"{name}.log", work)
    text = status.read_text() if status.exists() else ""
    return read_verdict(code, text, (work / f"{name}.log").read_text())


@dataclass(frozen=True)
class Move:
    """What moved: the child module, its instance in the parent, and the map's files."""

    child: str
    instance: str
    map_in: Path | None = None
    map_out: Path | None = None
    clock_map: Path | None = None


def is_sv2v_helper(row: proof_name_map.Row) -> bool:
    """A name sv2v made up (`_sv2v_0`, `sv2v_autoblock_1`): no bench or tool can read it."""
    return any(part.startswith(("_sv2v_", "sv2v_")) for part in row.old.split("."))


def name_map(move: Move, gold_names: set[str], gate_names: set[str], ports: set[str]) -> list[proof_name_map.Row]:
    """Every rename the comparison needs: the reviewed map when one is given, checked
    against the prefix map, or the prefix map itself (written for review); plus
    sv2v's helper names, which are always renamed by prefix and never written."""
    derived = proof_name_map.by_prefix(gold_names - gate_names, gate_names, move.instance)
    helpers = [row for row in derived if is_sv2v_helper(row)]
    reviewed = [row for row in derived if not is_sv2v_helper(row)]
    if move.map_in is None:
        if move.map_out is not None:
            move.map_out.write_text(proof_name_map.render(reviewed, f"{move.child} moved into {move.instance}"))
        return reviewed + helpers
    rows = proof_name_map.read(move.map_in)
    names = proof_name_map.Names(gold_names, gate_names, ports, move.instance)
    problems = proof_name_map.findings(rows, reviewed, names)
    if problems:
        raise Refused(f"name map {move.map_in}: " + "; ".join(problems))
    return rows + helpers


class StructureDiffers(Exception):
    """The two sides differ in something the logic comparison does not see."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


def structure(gold: Side, work: Path, rows: list[proof_name_map.Row], texts: tuple[str, str],
              move: Move, kept: set[str]) -> region_structure.Pairing:
    """Refuse what the kit cannot prove, fail on a structural difference; the register pairing."""
    changed = region_structure.module_findings(*texts, kept)
    if changed:
        raise Refused("; ".join(changed))
    gold_net = region_structure.load(work / "gold.flat.json", gold.top, {})
    gate_net = region_structure.load(work / "gate.flat.json", gold.top, {row.new: row.old for row in rows})
    undefined = (region_structure.definition_refusals(gold_net, region_structure.module_texts(texts[0]), "parent")
                 + region_structure.definition_refusals(gate_net, region_structure.module_texts(texts[1]), "candidate"))
    if undefined:
        raise Refused("; ".join(undefined[:20]))
    clock_map = region_structure.read_clock_map(move.clock_map) if move.clock_map else None
    found = region_structure.check(gold_net, gate_net, clock_map)
    if found.refusals:
        raise Refused("; ".join(found.refusals[:20]))
    if found.findings:
        raise StructureDiffers(found.findings)
    return found.pairing


def moved_registers(work: Path, top: str, instance: str, pairing: region_structure.Pairing) -> list[str]:
    """The shared names of the register bits the candidate holds inside the moved instance."""
    gate_bits = region_structure.register_bits(region_structure.load(work / "gate.flat.json", top, {}))
    prefix = f"$flatten\\{instance}."
    return sorted(pairing.gate_names[bit] for bit, (cell, _, _) in gate_bits.items()
                  if cell.startswith(prefix) and bit in pairing.gate_names)


def prove_pair(gold: Side, gate: Side, move: Move, work: Path, params: list[str]) -> int:
    """Prepare both sides, check their structure, cut them, then prove and plant; the exit status."""
    if gold.top != gate.top:
        raise Refused(f"the tops differ: parent {gold.top}, candidate {gate.top}")
    with ThreadPoolExecutor(max_workers=2) as pool:
        gold_job = pool.submit(prepare, gold, work, params)
        gate_job = pool.submit(prepare, gate, work, params, move)
        (gold_names, gold_text), (gate_names, gate_text) = gold_job.result(), gate_job.result()
    if move.child in region_structure.module_texts(gold_text):
        raise Refused(f"--child {move.child} names a module the parent already has: only a new module can be "
                      "compared as logic, an existing one is a black box whose body must not change")
    ports = set(region_structure.load(work / "gold.flat.json", gold.top, {}).ports)
    rows = name_map(move, gold_names, gate_names, ports)
    helpers = sum(1 for row in rows if is_sv2v_helper(row))
    print(f"region_equiv: {len(rows) - helpers} moved name(s) mapped from {move.instance}.*, "
          f"{helpers} sv2v helper name(s)")
    try:
        # Only the modules compared as logic are spared the black-box body check.
        pairing = structure(gold, work, rows, (gold_text, gate_text), move, {gate.top, move.child})
    except StructureDiffers as differs:
        print("NOT PROVEN: " + "\n  ".join(["the structure differs:", *differs.problems[:20]]))
        return 1
    region_cut.cut_file(work / "gold.flat.json", work / "gold.cut.json", gold.top, pairing.gold_names)
    region_cut.cut_file(work / "gate.flat.json", work / "gate.cut.json", gold.top, pairing.gate_names)
    print(f"region_equiv: {len(pairing.pairs)} register bit(s) cut into shared state")
    return prove(gold.top, move, work, rename_commands(rows), moved_registers(work, gold.top, move.instance, pairing))


def prove(top: str, move: Move, work: Path, edits: list[str], moved: list[str]) -> int:
    """The proof and its planted defect, on two cut sides; the exit status."""
    verdict = compare(work, top, edits)
    if verdict.outcome == "inconclusive":
        raise Refused(f"the comparison is inconclusive: {verdict.reason} (see {work / 'prove.log'})")
    print(f"region_equiv: {verdict.cells} equivalence cells, {len(verdict.unproven)} unproven")
    if verdict.outcome != "proven":
        print("NOT PROVEN: " + ", ".join(verdict.unproven))
        return 1
    try:
        plant = region_cut.plant_file(work / "gate.cut.json", work / "gate.plant.json", top, move.instance, moved)
    except ValueError as error:
        raise Refused(str(error)) from error
    planted = compare(work, top, edits, "gate.plant.json")
    named = shown(plant.where) if plant.where.startswith("cut:") else None
    if planted.outcome != "not proven" or planted.cells != verdict.cells or named and named not in planted.unproven:
        print(f"VACUOUS: the planted defect ({plant.signal} inverted) was not refused: {planted.outcome}, "
              f"{planted.cells} cells, unproven {', '.join(planted.unproven)} {planted.reason}".rstrip())
        return 1
    print(f"planted defect refused ({plant.signal} inverted): unproven {', '.join(planted.unproven)}")
    print("PROVEN: every equivalence cell holds and the planted defect is refused")
    return 0


def run(args: argparse.Namespace) -> int:
    """Build both sides from their records and prove; exit status 0, 1 or 2."""
    missing = [tool for tool in ("sv2v", "yosys") if shutil.which(tool) is None]
    if missing:
        print(f"REFUSED: {', '.join(missing)} not on PATH", file=sys.stderr)
        return 2
    try:
        if len(args.child) != 1:
            raise Refused(f"one move per run: --child is given {len(args.child)} times")
        gold = parse_record(args.gold.read_text(), "gold")
        gate = parse_record(args.gate.read_text(), "gate")
        gold = Side(**{**gold.__dict__, "keep": (gold.top,)})
        gate = Side(**{**gate.__dict__, "keep": (gate.top, *args.child)})
        move = Move(args.child[0], args.instance, args.map, args.write_map, args.clock_map)
        with tempfile.TemporaryDirectory(prefix="region_equiv.") as scratch:
            work = args.work or Path(scratch)
            work.mkdir(parents=True, exist_ok=True)
            return prove_pair(gold, gate, move, work.resolve(), args.chparam)
    except (Refused, ValueError) as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 2


def main() -> int:
    """Parse the command line; run the proof or the self-test."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--gold", type=Path, help="run.sh --emit record of the parent checkout")
    parser.add_argument("--gate", type=Path, help="run.sh --emit record of the candidate checkout")
    parser.add_argument("--child", action="append", default=[],
                        help="the new module the region moved into, kept as logic (exactly once)")
    parser.add_argument("--instance", help="the child's instance name in the top")
    parser.add_argument("--map", type=Path, help="reviewed name map, checked against the prefix map")
    parser.add_argument("--write-map", type=Path, help="write the prefix map here for review")
    parser.add_argument("--clock-map", type=Path, help="reviewed PARENT_CLOCK CANDIDATE_CLOCK pairs, "
                                                       "needed when the registers use more than one clock")
    parser.add_argument("--chparam", action="append", default=[], metavar="NAME=VALUE",
                        help="top parameter override, for one geometry (repeatable)")
    parser.add_argument("--work", type=Path, help="keep the intermediate files here")
    parser.add_argument("--selftest", action="store_true", help="run the planted-defect self-test")
    parser.add_argument("--require-tools", action="store_true", help="with --selftest: a skipped arm fails")
    args = parser.parse_args()
    if args.selftest:
        import region_equiv_selftest
        return region_equiv_selftest.selftest(args.require_tools)
    if not (args.gold and args.gate and args.child and args.instance):
        parser.error("--gold, --gate, --child and --instance are required")
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
