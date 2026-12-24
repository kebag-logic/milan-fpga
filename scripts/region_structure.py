#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""What an E1 equivalence proof takes for granted, checked before the proof is believed.

Why this exists. scripts/region_equiv.py cuts every register into a current
state both sides share and the inputs of its next state, then proves that the
two sides compute the same functions (scripts/region_cut.py). That proof is
only as good as the pairing it starts from and the hardware it can see, so
the rest is checked here, on the netlists Yosys writes as JSON after
flattening and on the sv2v text. What the kit cannot prove is refused, never
passed:

  * registers: every register bit is paired one to one with a partner by
    name, each side with its own net numbers. A register bit with no name
    cannot be paired and is refused. A pair must agree in cell type and in
    every parameter but its width and its reset values, which the proof
    compares bit by bit;
  * clocks: every clock must be a bit of a top input port, so the proof sees
    the same clock on both sides by name. A clock made by logic, by a register
    or by a black box is refused. More than one clock is refused unless a
    reviewed clock map pairs every clock of the parent with one of the
    candidate, and each register pair is clocked through that map;
  * black boxes: the untouched children keep only their ports, with the
    widths their elaboration gave them, and their outputs become inputs both
    sides share. Their sv2v text must be identical on both sides, and every
    instance must keep its type, its parameters and the width of every
    connection;
  * the top's ports: equiv_make pairs a port with any signal of the same name,
    so an output demoted to an internal wire would still pair. Both tops must
    declare the same ports, with the same directions and widths;
  * latches, global-clock flip-flops and set-reset cells, which the E1 flow
    does not model, are refused.

The proof's contract follows: from any state in which each register equals its
partner, both sides produce the same outputs, the same inputs to every
untouched child, and the same next state with the same clock and controls, so
they stay equal whatever order the clocks tick in.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

#: Flip-flops the cut can take apart: each exposes its clock and controls as ports.
FLIP_FLOPS = frozenset({"$dff", "$dffe", "$adff", "$adffe", "$sdff", "$sdffe", "$sdffce",
                        "$dffsr", "$dffsre", "$aldff", "$aldffe"})
#: Storage the E1 flow does not model: latches, and flip-flops on the global clock.
UNSUPPORTED = frozenset({"$dlatch", "$adlatch", "$dlatchsr", "$sr", "$ff"})
#: A register cell's parameters that hold per-bit values; the proof compares them bit by bit.
VALUE_PARAMETERS = ("ARST_VALUE", "SRST_VALUE")
#: One module of sv2v's output, from its attributes (`(* keep_hierarchy *)`,
#: which sv2v writes on the `module` line) to its `endmodule`. The name is a
#: plain identifier or an escaped one (`\box.foo`), which ends at white space.
MODULE = re.compile(r"^(?:\(\*[^\n]*?\*\)[ \t]*)*module\s+(\\\S+|[A-Za-z_][\w$]*).*?^endmodule\b", re.M | re.S)
#: The module names Yosys's `ls` prints after reading a file, one per indented line.
LISTED_MODULE = re.compile(r"^  (\S+)$", re.M)
#: The source location sv2v writes into each severity task it lowers
#: (`"Error [elaboration] /abs/path/x.sv:12:5 - "`). It is message text, not
#: hardware, and it differs between two checkouts of the same tree.
LOCATION = re.compile(r'"(\w+ \[[^\]"]*\]) [^"\s]+:\d+:\d+ - ')

Bit = object  # an int net number, or one of the constants "0", "1", "x", "z"


@dataclass(frozen=True)
class Netlist:
    """One flattened top, with every public name already given its parent's spelling."""

    ports: dict[str, tuple[str, int]]
    names: dict[Bit, list[str]]
    cells: dict[str, dict]
    inputs: dict[Bit, str]
    modules: dict[str, dict]


def module_definitions(verilog: str) -> list[tuple[str, str]]:
    """Each module definition of an sv2v output, as (name without an escape backslash, text), in order."""
    return [(match.group(1).removeprefix("\\"), match.group(0)) for match in MODULE.finditer(verilog)]


def module_texts(verilog: str) -> dict[str, str]:
    """Each module of an sv2v output by name."""
    return dict(module_definitions(verilog))


def inventory_refusals(verilog: str, listing: str, side: str) -> list[str]:
    """Why the module definitions read from the text cannot be trusted, checked against the
    names Yosys's own parser read from the same text (`ls`).

    A definition this reader missed would escape the comparison of black-box
    bodies, so the two lists must be equal and every name defined once."""
    names = [name for name, _ in module_definitions(verilog)]
    read = set(LISTED_MODULE.findall(listing))
    twice = sorted({name for name in names if names.count(name) > 1})
    refusals = [f"{side}: module {name} is defined more than once" for name in twice]
    refusals += [f"{side}: module {name} is in the design but its definition could not be read"
                 for name in sorted(read - set(names))]
    refusals += [f"{side}: text read as module {name} is no module of the design" for name in sorted(set(names) - read)]
    return refusals


def source_module(name: str, module: dict) -> str:
    """The module a netlist module was elaborated from: a parameter specialisation names it in `hdlname`."""
    return module.get("attributes", {}).get("hdlname", name) if name.startswith("$paramod") else name


def definition_refusals(net: Netlist, texts: dict[str, str], side: str) -> list[str]:
    """Black-box instances whose module has no checked definition in the sv2v text."""
    refusals = []
    for name, cell in sorted(net.cells.items()):
        if not is_black_box(cell):
            continue
        module = net.modules.get(cell["type"])
        source = source_module(cell["type"], module) if module is not None else None
        if source is None or source not in texts:
            refusals.append(f"{side}: instance {name} of {cell['type']} has no checked module definition")
    return refusals


def comparable(text: str) -> str:
    """A module's sv2v text without the source locations of its messages."""
    return LOCATION.sub(r'"\1 - ', text)


def _bit_names(module: dict, renames: dict[str, str]) -> dict[Bit, list[str]]:
    names: dict[Bit, list[str]] = {}
    for name, net in module["netnames"].items():
        if net.get("hide_name"):
            continue
        for index, bit in enumerate(net["bits"]):
            names.setdefault(bit, []).append(f"{renames.get(name, name)}[{index}]")
    return names


def load(path: Path, top: str, renames: dict[str, str]) -> Netlist:
    """The flattened `top` of a Yosys `write_json` file, renamed by `renames` (new name to old)."""
    design = json.loads(path.read_text())["modules"]
    module = design[top]
    ports = {name: (port["direction"], len(port["bits"])) for name, port in module["ports"].items()}
    inputs = {bit: f"{name}[{index}]" for name, port in module["ports"].items()
              if port["direction"] == "input" for index, bit in enumerate(port["bits"])}
    cells = {renames.get(name, name): cell for name, cell in module["cells"].items()}
    return Netlist(ports, _bit_names(module, renames), cells, inputs, design)


def module_findings(gold: str, gate: str, kept: set[str]) -> list[str]:
    """Black-box modules whose sv2v text differs, or that only one side has."""
    gold_modules, gate_modules = module_texts(gold), module_texts(gate)
    findings = []
    for name in sorted((set(gold_modules) | set(gate_modules)) - kept):
        if name not in gold_modules or name not in gate_modules:
            side = "candidate" if name in gate_modules else "parent"
            findings.append(f"module {name} exists only in the {side}: name it with --child to compare it")
        elif comparable(gold_modules[name]) != comparable(gate_modules[name]):
            findings.append(f"module {name} differs between the two sides, but it is read as a black box")
    return findings


def interface_findings(gold: Netlist, gate: Netlist) -> list[str]:
    """Ports the two tops do not declare alike."""
    return [f"top port {name}: parent {gold.ports.get(name, 'absent')}, candidate {gate.ports.get(name, 'absent')}"
            for name in sorted(set(gold.ports) | set(gate.ports)) if gold.ports.get(name) != gate.ports.get(name)]


def is_black_box(cell: dict) -> bool:
    """A cell that is an instance of a module, not a Yosys primitive (specialised modules are `$paramod`)."""
    return not cell["type"].startswith("$") or cell["type"].startswith("$paramod")


def _black_boxes(net: Netlist) -> dict[str, tuple]:
    return {name: (cell["type"], tuple(sorted(cell["parameters"].items())),
                   tuple(sorted((port, len(bits)) for port, bits in cell["connections"].items())))
            for name, cell in net.cells.items() if is_black_box(cell)}


def black_box_findings(gold: Netlist, gate: Netlist) -> list[str]:
    """Black-box instances whose type, parameters or connection widths differ, or that only one side has."""
    gold_boxes, gate_boxes = _black_boxes(gold), _black_boxes(gate)
    findings = []
    for name in sorted(set(gold_boxes) | set(gate_boxes)):
        before, after = gold_boxes.get(name), gate_boxes.get(name)
        if before != after:
            describe = [f"{box[0]} {dict(box[1])} ports {dict(box[2])}" if box else "absent"
                        for box in (before, after)]
            findings.append(f"instance {name}: parent {describe[0]}, candidate {describe[1]}")
    return findings


def width_refusals(net: Netlist, side: str) -> list[str]:
    """Black-box connections narrower or wider than the port their elaborated module declares.

    The black boxes are made after the checked elaboration, so each keeps the
    port widths its parameters gave it; a connection of another width would
    leave bits the proof cannot see. An output left open (no bits) is allowed:
    nothing reads it, and both sides must leave it open alike."""
    refusals = []
    for name, cell in sorted(net.cells.items()):
        module = net.modules.get(cell["type"]) if is_black_box(cell) else None
        if module is None:
            if is_black_box(cell):
                refusals.append(f"{side}: instance {name} of {cell['type']} has no elaborated port list")
            continue
        for port, bits in sorted(cell["connections"].items()):
            declared_port = module["ports"].get(port, {})
            declared = len(declared_port.get("bits", []))
            if not bits and declared_port.get("direction") == "output":
                continue
            if declared != len(bits):
                refusals.append(f"{side}: instance {name} port {port} connects {len(bits)} bit(s) to a "
                                f"{declared}-bit port")
    return refusals


def unsupported_cells(net: Netlist, side: str) -> list[str]:
    """Latches, global-clock flip-flops and set-reset cells in the compared logic."""
    return [f"{side}: {cell['type']} {name} is not modelled at level E1"
            for name, cell in sorted(net.cells.items()) if cell["type"] in UNSUPPORTED]


def register_bits(net: Netlist) -> dict[Bit, tuple[str, dict, int]]:
    """Every flip-flop output bit, with its cell's name, the cell and the bit's index in it."""
    bits = {}
    for name, cell in net.cells.items():
        if cell["type"] in FLIP_FLOPS:
            for index, bit in enumerate(cell["connections"]["Q"]):
                bits[bit] = (name, cell, index)
    return bits


@dataclass
class Pairing:
    """Registers matched across the sides by a name they share; each side keeps its own net numbers."""

    pairs: dict[Bit, Bit] = field(default_factory=dict)
    gold_names: dict[Bit, str] = field(default_factory=dict)
    gate_names: dict[Bit, str] = field(default_factory=dict)
    findings: list[str] = field(default_factory=list)
    refusals: list[str] = field(default_factory=list)


def _anonymous(net: Netlist, bits: dict, side: str) -> list[str]:
    cells = sorted({bits[bit][0] for bit in bits if not net.names.get(bit)})
    return [f"{side}: register {cell} has bits with no name, which cannot be paired" for cell in cells]


def pair_registers(gold: Netlist, gate: Netlist) -> Pairing:
    """Pair every register bit of the candidate with exactly one of the parent's, by name.

    A bit is named by the parent's smallest name for it, on both sides, so
    the cut gives a pair one shared current-state input."""
    gold_bits, gate_bits = register_bits(gold), register_bits(gate)
    pairing = Pairing(refusals=_anonymous(gold, gold_bits, "parent") + _anonymous(gate, gate_bits, "candidate"))
    pairing.gold_names = {bit: min(gold.names[bit]) for bit in gold_bits if gold.names.get(bit)}
    by_name = {name: bit for bit in gold_bits for name in gold.names.get(bit, [])}
    for bit in gate_bits:
        names = gate.names.get(bit, [])
        partners = {by_name[name] for name in names if name in by_name}
        if names and len(partners) != 1:
            problem = "no partner in the parent" if not partners else "several partners in the parent"
            pairing.findings.append(f"candidate register {min(names)} has {problem}: map its name")
        elif partners:
            partner = partners.pop()
            pairing.pairs[bit] = partner
            pairing.gate_names[bit] = pairing.gold_names[partner]
    twice = {partner for partner in pairing.pairs.values() if list(pairing.pairs.values()).count(partner) > 1}
    pairing.findings += [f"parent register {pairing.gold_names[bit]} has several partners" for bit in sorted(twice)]
    unpaired = sorted(pairing.gold_names[bit] for bit in pairing.gold_names if bit not in pairing.pairs.values())
    pairing.findings += [f"parent register {name} has no partner in the candidate" for name in unpaired]
    return pairing


def read_clock_map(path: Path) -> set[tuple[str, str]]:
    """The reviewed clock map: one `PARENT_CLOCK CANDIDATE_CLOCK` pair of top input bits a line."""
    rows = set()
    for number, line in enumerate(path.read_text().splitlines(), 1):
        words = line.split("#", 1)[0].split()
        if not words:
            continue
        if len(words) != 2:
            raise ValueError(f"{path}:{number}: expected PARENT_CLOCK CANDIDATE_CLOCK")
        rows.add(tuple(word if "[" in word else f"{word}[0]" for word in words))
    if not rows:
        raise ValueError(f"{path}: no clock in the clock map")
    return rows


def register_label(net: Netlist, name: str, cell: dict) -> str:
    """A register for a reader: the name of its first bit, or its cell's name when the bit has none."""
    names = net.names.get(cell["connections"]["Q"][0])
    return min(names).split("[")[0] if names else name


def clock_of(net: Netlist, cell: dict) -> str | None:
    """The top input bit a register's clock is, or None when logic, a register or a box drives it."""
    return net.inputs.get(cell["connections"]["CLK"][0])


def clock_refusals(gold: Netlist, gate: Netlist, clock_map: set[tuple[str, str]] | None) -> list[str]:
    """Clocks the kit cannot prove: not a top input, or several without a clock map that covers them."""
    refusals, clocks = [], []
    for net, side in ((gold, "parent"), (gate, "candidate")):
        found = set()
        for name, cell in sorted(net.cells.items()):
            if cell["type"] not in FLIP_FLOPS:
                continue
            source = clock_of(net, cell)
            if source is None:
                refusals.append(f"unsupported clock: {side} register {register_label(net, name, cell)} is "
                                f"clocked by logic, a register or a black box, not a top input bit")
            else:
                found.add(source)
        clocks.append(found)
    if refusals:
        return refusals
    if clock_map is None:
        every = sorted(clocks[0] | clocks[1])
        return [f"unsupported: multiple clocks ({', '.join(every)}): give a reviewed --clock-map"] \
            if len(every) > 1 else []
    missing = [f"parent clock {c}" for c in sorted(clocks[0] - {row[0] for row in clock_map})]
    missing += [f"candidate clock {c}" for c in sorted(clocks[1] - {row[1] for row in clock_map})]
    return [f"unsupported: the clock map does not pair {what}" for what in missing]


def control_differences(before: dict, after: dict) -> list[str]:
    """How two register cells differ in type, polarities or options; widths and reset values are the cut's."""
    found = [f"type {before['type']} -> {after['type']}"] if before["type"] != after["type"] else []
    skipped = {"WIDTH", *VALUE_PARAMETERS}
    for key in sorted((set(before["parameters"]) | set(after["parameters"])) - skipped):
        old, new = before["parameters"].get(key, "absent"), after["parameters"].get(key, "absent")
        if old != new:
            found.append(f"{key} {old} -> {new}")
    return found


def register_findings(gold: Netlist, gate: Netlist, pairing: Pairing,
                      clock_map: set[tuple[str, str]] | None) -> list[str]:
    """Register pairs that differ in cell type, polarities or options, or whose clocks are not paired."""
    gold_bits, gate_bits = register_bits(gold), register_bits(gate)
    findings, seen = [], set()
    for gate_bit, gold_bit in sorted(pairing.pairs.items(), key=lambda pair: pairing.gold_names[pair[1]]):
        before, after = gold_bits[gold_bit][1], gate_bits[gate_bit][1]
        name = pairing.gold_names[gold_bit].split("[")[0]
        clocks = (clock_of(gold, before), clock_of(gate, after))
        problems = control_differences(before, after)
        if clock_map is None and clocks[0] != clocks[1] or clock_map is not None and clocks not in clock_map:
            problems.append(f"clock {clocks[0]} -> {clocks[1]}")
        if problems and name not in seen:
            seen.add(name)
            findings.append(f"register {name}: " + "; ".join(problems))
    return findings


@dataclass
class Structure:
    """What the structure check found: what the kit cannot prove, and what differs."""

    pairing: Pairing
    refusals: list[str]
    findings: list[str]


def check(gold: Netlist, gate: Netlist, clock_map: set[tuple[str, str]] | None = None) -> Structure:
    """Every refusal and every structural difference between two renamed, flattened sides."""
    pairing = pair_registers(gold, gate)
    refusals = (unsupported_cells(gold, "parent") + unsupported_cells(gate, "candidate")
                + width_refusals(gold, "parent") + width_refusals(gate, "candidate") + pairing.refusals)
    if not refusals:
        refusals = clock_refusals(gold, gate, clock_map)
    findings = (interface_findings(gold, gate) + black_box_findings(gold, gate) + pairing.findings
                + register_findings(gold, gate, pairing, clock_map))
    return Structure(pairing, refusals, findings)
