#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Prove that moving RTL from a parent into a child module changed nothing (level E1).

Why this exists. A refactoring pull request that moves a block of logic out of
a large parent, such as hdl/milan/milan_datapath.sv, into a new child module
must leave the hardware exactly as it was. Simulation shows only the cases a
bench reaches. This tool proves it for every input sequence, with the two
tools the open-synthesis gate already pins: sv2v and Yosys.

How it works. Each side, the parent tree ("gold") and the candidate ("gate"),
is described by the record `syn/yosys/run.sh --emit <top>` prints for its own
checkout: the top, its defines, include directories and sources. Each side is
converted by sv2v. The top module, and on the gate side the new child, are kept;
every other module is read as a black box, so a whole 10,000-line parent is
compared in about two minutes and its untouched children cost nothing. Both
sides are then elaborated (`proc -norom`, `flatten`, `async2sync`) and compared
with `equiv_make`, `equiv_simple` and `equiv_induct`. Because the whole parent
is compared, the proof covers the child's port map in the parent as well as the
moved text.

After flattening, a moved register is called `u_child.x` instead of `x`, and
Yosys can no longer pair it with the parent's `x`. The name map
(scripts/proof_name_map.py) renames each one back before the comparison. Without
it the proof fails: the planted-defect self-test below shows that run too.

Every proof carries its negative control. After the proof passes, the same run
is repeated with one register of the moved logic inverted (Yosys `mutate`), and
that run must be refused. A proof that cannot refuse a planted defect proves
nothing.

Refusals, before any proof is attempted:
  * a variable declared with an initial value (`logic [7:0] r = 8'd0;`) in a
    kept module: splitting one is not equivalent, and only the Vivado elaborator
    rejects the broken form (CONTRIBUTING.md, "It analyses; it does not
    elaborate");
  * a memory in a kept module: level E1 compares logic, not memories; such a
    region needs level E2 (eqy, with the memory as a matched black box);
  * a kept module missing from the sv2v output.

Usage:

    syn/yosys/run.sh --emit milan_datapath > parent.record       # in the parent checkout
    syn/yosys/run.sh --emit milan_datapath > candidate.record    # in the candidate checkout
    python3 scripts/region_equiv.py --gold parent.record --gate candidate.record \\
        --child KL_ctr_change_arb --instance u_ctr_arb --write-map ctr_arb.map
    python3 scripts/region_equiv.py --selftest

Exit 0 = proven and the planted defect refused; 1 = not proven, or the planted
defect was not refused; 2 = refused input or a missing tool.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import proof_name_map  # noqa: E402

#: sv2v's own helper signals; `_sv2v_0` starts every always_comb at time zero
#: and carries an initial value that is not the design's.
SV2V_PREFIX = "_sv2v_"
#: How many clock cycles equiv_simple and equiv_induct look back. Two is enough
#: for a verbatim move, where every register is paired by name.
SEQ_DEPTH = 2
#: A memory-image load, removed from the copy read for black boxes.
READMEM = re.compile(r"\$readmem[hb]\s*\([^;]*\)\s*;")
#: Turn every instance of a black-box module (any cell whose type is not a Yosys
#: `$` cell) into top-level ports, and nothing else.
EVERT = "expose -evert c:* t:$* %d"


class Refused(Exception):
    """The input cannot be proven at level E1; the message says why."""


@dataclass(frozen=True)
class Side:
    """One design: the record of one checkout, and the modules kept as logic."""

    label: str
    top: str
    defines: tuple[str, ...]
    incdirs: tuple[str, ...]
    sources: tuple[str, ...]
    keep: tuple[str, ...] = ()


@dataclass
class Verdict:
    """What equiv_status reported."""

    cells: int = 0
    unproven: list[str] = field(default_factory=list)

    @property
    def proven(self) -> bool:
        """At least one equivalence cell, and none unproven."""
        return self.cells > 0 and not self.unproven


def parse_record(text: str, label: str) -> Side:
    """A `run.sh --emit` record: top=, define=, incdir=, derived= and src= lines."""
    values: dict[str, list[str]] = {"top": [], "define": [], "incdir": [], "src": []}
    for line in text.splitlines():
        key, _, value = line.partition("=")
        key = "src" if key == "derived" else key
        if key in values and value:
            values[key].append(value)
    if len(values["top"]) != 1 or not values["src"]:
        raise Refused(f"{label}: a record needs exactly one top= line and at least one source")
    sources = tuple(dict.fromkeys(values["src"]))
    return Side(label, values["top"][0], tuple(values["define"]), tuple(values["incdir"]), sources)


def run_tool(argv: list[str], log: Path, cwd: Path) -> int:
    """Run one tool with its whole output in `log`; its exit status."""
    with log.open("w") as sink:
        return subprocess.run(argv, cwd=cwd, stdout=sink, stderr=subprocess.STDOUT, check=False).returncode


def convert(side: Side, work: Path) -> Path:
    """sv2v the side's sources into one Verilog file."""
    output = work / f"{side.label}.v"
    argv = ["sv2v", *(f"-D{d}" for d in side.defines), *(f"-I{i}" for i in side.incdirs), *side.sources,
            "-w", str(output)]
    if run_tool(argv, work / f"{side.label}.sv2v.log", work) != 0:
        raise Refused(f"{side.label}: sv2v failed, see {work / (side.label + '.sv2v.log')}")
    return output


def kept_text(verilog: str, keep: tuple[str, ...], label: str) -> str:
    """The text of the kept modules, cut from sv2v's output at `module`/`endmodule`."""
    found: dict[str, str] = {}
    for match in re.finditer(r"^module\s+(\w+)\b.*?^endmodule\b", verilog, re.M | re.S):
        if match.group(1) in keep:
            found[match.group(1)] = match.group(0)
    missing = [name for name in keep if name not in found]
    if missing:
        raise Refused(f"{label}: module(s) {', '.join(missing)} not found in the sv2v output")
    return "\n".join(found[name] for name in keep) + "\n"


def yosys(script: str, work: Path, name: str) -> Path:
    """Run a Yosys script from `work`; the log path. Raises Refused on a Yosys error."""
    (work / f"{name}.ys").write_text(script)
    log = work / f"{name}.log"
    if run_tool(["yosys", "-q", "-l", str(log), f"{name}.ys"], work / f"{name}.out", work) != 0:
        raise Refused(f"yosys {name} failed, see {log}")
    return log


def elaborate_script(side: Side, params: list[str]) -> str:
    """Read one side with everything but the kept modules as black boxes, then flatten it."""
    chparam = " ".join(f"-chparam {name} {value}" for name, value in (p.split("=", 1) for p in params))
    return "\n".join([
        f"read_verilog -lib {side.label}.lib.v",
        f"read_verilog -overwrite {side.label}.kept.v",
        f"hierarchy -top {side.top} {chparam}".rstrip(),
        "proc -norom",
        f"tee -q -o {side.label}.init.txt select -list a:init",
        "memory -nomap",
        f"tee -q -o {side.label}.mem.txt select -list t:$mem_v2",
        "flatten",
        "async2sync",
        "opt_clean",
        f"tee -q -o {side.label}.names.txt select -list {side.top}/w:* {side.top}/c:*",
        f"write_rtlil {side.label}.flat.il",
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


def prepare(side: Side, work: Path, params: list[str]) -> set[str]:
    """Convert, keep, elaborate and check one side; the names of its top's wires."""
    verilog = convert(side, work).read_text()
    (work / f"{side.label}.kept.v").write_text(kept_text(verilog, side.keep, side.label))
    # Black boxes need only their ports, but Yosys still opens every $readmemh
    # image of a module read with -lib; the ROM images are not ours to build.
    (work / f"{side.label}.lib.v").write_text(READMEM.sub(";", verilog))
    yosys(elaborate_script(side, params), work, f"{side.label}.elab")
    check_refusals(side, work)
    return listed(work / f"{side.label}.names.txt", side.top)


def rename_commands(rows: list[proof_name_map.Row]) -> list[str]:
    """Yosys commands that give each moved signal its parent name back."""
    return [f"rename {row.new} {row.old}" for row in rows]


def plant_command(work: Path, top: str, instance: str) -> str:
    """A `mutate` command that inverts one register output of the moved logic.

    Yosys lists every inversion it could make; the first one on a flip-flop's Q
    inside the instance is taken, so the planted defect is always in the moved
    logic and always compiles."""
    yosys("read_rtlil gate.flat.il\nmutate -list 100000 -mode inv -port Q -o plant.list\n", work, "plant.list")
    marker = f"-cell $flatten\\{instance}."
    for line in (work / "plant.list").read_text().splitlines():
        if line.startswith("mutate ") and marker in line and f"-module {top} " in line:
            return line.split(" -src ")[0]
    raise Refused(f"no register inside {instance} to plant a defect in: is the moved logic stateless?")


def compare_script(top: str, renames: list[str], plant: str | None) -> str:
    """Pair the two flattened sides by name, optionally plant a defect in the gate, and prove every pair equal.

    `expose -evert` turns each black-box instance into top-level ports named
    `<instance>.<port>`: its outputs become inputs both sides share, and its
    inputs become outputs that are compared, so the wiring into every untouched
    child is proven too."""
    return "\n".join([
        "read_rtlil gold.flat.il", EVERT, f"rename {top} gold", "design -stash gold",
        "read_rtlil gate.flat.il", f"cd {top}", *renames, "cd ..", *([plant] if plant else []),
        EVERT, f"rename {top} gate", "design -stash gate",
        "design -copy-from gold -as gold gold", "design -copy-from gate -as gate gate",
        "equiv_make gold gate equiv", "hierarchy -top equiv",
        f"equiv_simple -seq {SEQ_DEPTH}", f"equiv_induct -seq {SEQ_DEPTH}",
        "tee -o status.txt equiv_status",
    ]) + "\n"


def compare(work: Path, top: str, renames: list[str], plant: str | None = None) -> Verdict:
    """One comparison run, with or without the planted defect; its equiv_status verdict."""
    yosys(compare_script(top, renames, plant), work, "plant" if plant else "prove")
    status = (work / "status.txt").read_text()
    cells = re.search(r"Found (\d+) \$equiv cells", status)
    unproven = re.findall(r"Unproven \$equiv \S+: \\?(\S+?)_gold \S+", status)
    return Verdict(int(cells.group(1)) if cells else 0, sorted(set(unproven)))


@dataclass(frozen=True)
class Move:
    """What moved: the child module, its instance in the parent, and the map's file."""

    child: str
    instance: str
    map_in: Path | None = None
    map_out: Path | None = None


def is_sv2v_helper(row: proof_name_map.Row) -> bool:
    """A name sv2v made up (`_sv2v_0`, `sv2v_autoblock_1`): no bench or tool can read it."""
    return any(part.startswith(("_sv2v_", "sv2v_")) for part in row.old.split("."))


def name_map(move: Move, gold_names: set[str], gate_names: set[str]) -> list[proof_name_map.Row]:
    """Every rename the comparison needs: the reviewed map when one is given, or the
    prefix map (written for review), plus sv2v's helper names, which are always
    renamed by prefix and never written to the map."""
    derived = proof_name_map.by_prefix(gold_names - gate_names, gate_names, move.instance)
    helpers = [row for row in derived if is_sv2v_helper(row)]
    if move.map_in is not None:
        return proof_name_map.read(move.map_in) + helpers
    reviewed = [row for row in derived if not is_sv2v_helper(row)]
    if move.map_out is not None:
        move.map_out.write_text(proof_name_map.render(reviewed, f"{move.child} moved into {move.instance}"))
    return reviewed + helpers


def prove(gold: Side, gate: Side, move: Move, work: Path, params: list[str]) -> int:
    """The proof and its planted defect; the exit status."""
    gold_names = prepare(gold, work, params)
    gate_names = prepare(gate, work, params)
    rows = name_map(move, gold_names, gate_names)
    edits = rename_commands(rows)
    helpers = sum(1 for row in rows if is_sv2v_helper(row))
    print(f"region_equiv: {len(rows) - helpers} moved name(s) mapped from {move.instance}.*, "
          f"{helpers} sv2v helper name(s)")
    verdict = compare(work, gold.top, edits)
    print(f"region_equiv: {verdict.cells} equivalence cells, {len(verdict.unproven)} unproven")
    if not verdict.proven:
        print("NOT PROVEN: " + (", ".join(verdict.unproven) or "no equivalence cell was made"))
        return 1
    plant = plant_command(work, gold.top, move.instance)
    planted = compare(work, gold.top, edits, plant)
    if planted.proven:
        print(f"VACUOUS: the planted defect was not refused ({plant})")
        return 1
    print(f"planted defect refused ({plant.split(' -cell ')[1]}): unproven {', '.join(planted.unproven)}")
    print("PROVEN: every equivalence cell holds and the planted defect is refused")
    return 0


def run(args: argparse.Namespace) -> int:
    """Build both sides from their records and prove; exit status 0, 1 or 2."""
    missing = [tool for tool in ("sv2v", "yosys") if shutil.which(tool) is None]
    if missing:
        print(f"REFUSED: {', '.join(missing)} not on PATH", file=sys.stderr)
        return 2
    try:
        gold = parse_record(args.gold.read_text(), "gold")
        gate = parse_record(args.gate.read_text(), "gate")
        gold = Side(**{**gold.__dict__, "keep": (gold.top,)})
        gate = Side(**{**gate.__dict__, "keep": (gate.top, *args.child)})
        move = Move(args.child[0], args.instance, args.map, args.write_map)
        with tempfile.TemporaryDirectory(prefix="region_equiv.") as scratch:
            work = args.work or Path(scratch)
            work.mkdir(parents=True, exist_ok=True)
            return prove(gold, gate, move, work.resolve(), args.chparam)
    except (Refused, ValueError) as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 2


def main() -> int:
    """Parse the command line; run the proof or the self-test."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--gold", type=Path, help="run.sh --emit record of the parent checkout")
    parser.add_argument("--gate", type=Path, help="run.sh --emit record of the candidate checkout")
    parser.add_argument("--child", action="append", default=[], help="new module kept as logic (repeatable)")
    parser.add_argument("--instance", help="the child's instance name in the top")
    parser.add_argument("--map", type=Path, help="reviewed name map to use instead of the prefix map")
    parser.add_argument("--write-map", type=Path, help="write the prefix map here for review")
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
