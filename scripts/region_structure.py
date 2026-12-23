#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""What an E1 equivalence proof takes for granted, checked before the proof is believed.

Why this exists. scripts/region_equiv.py pairs the two flattened sides by name
and proves, with `equiv_simple`, that each paired signal computes the same
function. Four things lie outside what that proof sees, so they are checked
here, on the netlists Yosys writes as JSON after flattening and on the sv2v text:

  * clocks: Yosys's flip-flop model advances every register once a step,
    whatever its clock, so a register moved onto the wrong edge or the wrong
    clock still proves. Every register is paired one to one with its partner,
    and the pair must have the same cell type, clock polarity and clock source;
  * black boxes: the untouched children are read without their bodies and their
    outputs become inputs both sides share. Their sv2v text must be identical on
    both sides, and every instance must keep its type and parameters;
  * the top's ports: equiv_make pairs a port with any signal of the same name,
    so an output demoted to an internal wire would still pair. Both tops must
    declare the same ports, with the same directions and widths;
  * latches and global-clock flip-flops, which the E1 flow does not model, are
    refused.

The proof's contract follows from the pairing: every register of one side has
exactly one partner in the other, and the two sides are equivalent from any
start in which each register equals its partner.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

#: Flip-flops with a clock that `async2sync` and `equiv_simple` model.
FLIP_FLOPS = frozenset({"$dff", "$dffe", "$adff", "$adffe", "$sdff", "$sdffe", "$sdffce",
                        "$dffsr", "$dffsre", "$aldff", "$aldffe"})
#: Storage the E1 flow does not model: latches, and flip-flops on the global clock.
UNSUPPORTED = frozenset({"$dlatch", "$adlatch", "$dlatchsr", "$sr", "$ff"})
#: How deep a clock's driving logic is described before it is cut short.
CLOCK_DEPTH = 24
#: One module of sv2v's output, from `module` to its `endmodule`.
MODULE = re.compile(r"^module\s+(\w+)\b.*?^endmodule\b", re.M | re.S)
#: The source location sv2v writes into each severity task it lowers
#: (`"Error [elaboration] /abs/path/x.sv:12:5 - "`). It is message text, not
#: hardware, and it differs between two checkouts of the same tree.
LOCATION = re.compile(r'"(\w+ \[[^\]"]*\]) [^"\s]+:\d+:\d+ - ')

Bit = object  # an int net number, or one of the constants "0", "1", "x", "z"


@dataclass(frozen=True)
class Netlist:
    """One flattened top, with every name already given its parent's spelling."""

    ports: dict[str, tuple[str, int]]
    names: dict[Bit, list[str]]
    cells: dict[str, dict]
    drivers: dict[Bit, tuple[str, str, int]]
    inputs: dict[Bit, str]


def module_texts(verilog: str) -> dict[str, str]:
    """Each module of an sv2v output by name."""
    return {match.group(1): match.group(0) for match in MODULE.finditer(verilog)}


def comparable(text: str) -> str:
    """A module's sv2v text without the source locations of its messages."""
    return LOCATION.sub(r'"\1 - ', text)


def _renamed(name: str, renames: dict[str, str]) -> str:
    return renames.get(name, name)


def _bit_names(module: dict, renames: dict[str, str]) -> dict[Bit, list[str]]:
    names: dict[Bit, list[str]] = {}
    for name, net in module["netnames"].items():
        if net.get("hide_name"):
            continue
        for index, bit in enumerate(net["bits"]):
            names.setdefault(bit, []).append(f"{_renamed(name, renames)}[{index}]")
    return names


def _drivers(cells: dict[str, dict]) -> dict[Bit, tuple[str, str, int]]:
    drivers = {}
    for name, cell in cells.items():
        for port, bits in cell["connections"].items():
            if cell.get("port_directions", {}).get(port) == "output":
                for index, bit in enumerate(bits):
                    drivers[bit] = (name, port, index)
    return drivers


def load(path: Path, top: str, renames: dict[str, str]) -> Netlist:
    """The flattened `top` of a Yosys `write_json` file, renamed by `renames` (new name to old)."""
    module = json.loads(path.read_text())["modules"][top]
    ports = {name: (port["direction"], len(port["bits"])) for name, port in module["ports"].items()}
    inputs = {bit: f"{name}[{index}]" for name, port in module["ports"].items()
              if port["direction"] == "input" for index, bit in enumerate(port["bits"])}
    cells = {_renamed(name, renames): cell for name, cell in module["cells"].items()}
    return Netlist(ports, _bit_names(module, renames), cells, _drivers(cells), inputs)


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


def _black_boxes(net: Netlist) -> dict[str, tuple[str, tuple]]:
    return {name: (cell["type"], tuple(sorted(cell["parameters"].items())))
            for name, cell in net.cells.items() if not cell["type"].startswith("$")}


def black_box_findings(gold: Netlist, gate: Netlist) -> list[str]:
    """Black-box instances whose type or parameters differ, or that only one side has."""
    gold_boxes, gate_boxes = _black_boxes(gold), _black_boxes(gate)
    findings = []
    for name in sorted(set(gold_boxes) | set(gate_boxes)):
        before, after = gold_boxes.get(name), gate_boxes.get(name)
        if before != after:
            describe = [f"{box[0]} {dict(box[1])}" if box else "absent" for box in (before, after)]
            findings.append(f"instance {name}: parent {describe[0]}, candidate {describe[1]}")
    return findings


def unsupported_findings(net: Netlist, side: str) -> list[str]:
    """Latches and global-clock flip-flops in the compared logic."""
    return [f"{side}: {cell['type']} {name} is not modelled at level E1"
            for name, cell in sorted(net.cells.items()) if cell["type"] in UNSUPPORTED]


def register_bits(net: Netlist) -> dict[Bit, tuple[str, dict]]:
    """Every flip-flop output bit, with its cell's name and the cell."""
    bits = {}
    for name, cell in net.cells.items():
        if cell["type"] in FLIP_FLOPS:
            for bit in cell["connections"]["Q"]:
                bits[bit] = (name, cell)
    return bits


@dataclass
class Pairing:
    """Registers matched across the sides, by a name they share."""

    pairs: dict[Bit, Bit]
    canonical: dict[Bit, str]
    findings: list[str]


def _index(net: Netlist, bits: dict[Bit, tuple[str, dict]]) -> dict[str, Bit]:
    return {name: bit for bit in bits for name in net.names.get(bit, [])}


def pair_registers(gold: Netlist, gate: Netlist) -> Pairing:
    """Pair every named register bit of the candidate with exactly one of the parent's."""
    gold_bits, gate_bits = register_bits(gold), register_bits(gate)
    gold_index = _index(gold, gold_bits)
    pairs: dict[Bit, Bit] = {}
    findings = []
    for bit in gate_bits:
        names = gate.names.get(bit, [])
        partners = {gold_index[name] for name in names if name in gold_index}
        if names and len(partners) != 1:
            problem = "no partner in the parent" if not partners else "several partners in the parent"
            findings.append(f"candidate register {min(names)} has {problem}: map its name")
        elif partners:
            pairs[bit] = partners.pop()
    unpaired = [min(gold.names[bit]) for bit in gold_bits if gold.names.get(bit) and bit not in pairs.values()]
    findings += [f"parent register {name} has no partner in the candidate" for name in sorted(unpaired)]
    anonymous = [sum(1 for bit in bits if not net.names.get(bit)) for net, bits in
                 ((gold, gold_bits), (gate, gate_bits))]
    if anonymous[0] != anonymous[1]:
        findings.append(f"unnamed register bits: parent {anonymous[0]}, candidate {anonymous[1]}")
    canonical = {bit: min(gold.names[bit]) for bit in gold_bits if gold.names.get(bit)}
    canonical.update({bit: canonical[partner] for bit, partner in pairs.items() if partner in canonical})
    return Pairing(pairs, canonical, findings)


def signal_key(net: Netlist, bit: Bit, registers: dict[Bit, str], depth: int = 0) -> str:
    """What drives one bit, spelt so that the same source reads the same on both sides.

    A source is a constant, a top input, a register (by its paired name) or a
    black-box output; logic between a source and the bit is described cell by
    cell, so a clock that is a function of other signals is compared as that
    function."""
    if bit in ("0", "1", "x", "z") or bit in net.inputs:
        return f"const {bit}" if bit in ("0", "1", "x", "z") else f"input {net.inputs[bit]}"
    if bit in registers:
        return f"register {registers[bit]}"
    if bit not in net.drivers:
        return f"undriven {min(net.names.get(bit, ['?']))}"
    name, port, index = net.drivers[bit]
    cell = net.cells[name]
    if not cell["type"].startswith("$"):
        return f"box {name}.{port}[{index}]"
    if depth >= CLOCK_DEPTH:
        return f"logic deeper than {CLOCK_DEPTH} cells"
    inputs = ", ".join(
        f"{p}=" + "/".join(signal_key(net, b, registers, depth + 1) for b in bits)
        for p, bits in sorted(cell["connections"].items()) if cell["port_directions"].get(p) == "input")
    return f"{cell['type']}{sorted(cell['parameters'].items())}.{port}[{index}]({inputs})"


def _clocking(net: Netlist, cell: dict, registers: dict[Bit, str]) -> tuple[str, str, str]:
    return (cell["type"], str(int(cell["parameters"].get("CLK_POLARITY", "1"), 2)),
            signal_key(net, cell["connections"]["CLK"][0], registers))


def clock_findings(gold: Netlist, gate: Netlist, pairing: Pairing) -> list[str]:
    """Paired registers that differ in cell type, clock polarity or clock source."""
    gold_bits, gate_bits = register_bits(gold), register_bits(gate)
    findings = []
    seen = set()
    for gate_bit, gold_bit in pairing.pairs.items():
        before = _clocking(gold, gold_bits[gold_bit][1], pairing.canonical)
        after = _clocking(gate, gate_bits[gate_bit][1], pairing.canonical)
        name = pairing.canonical.get(gold_bit, "?").split("[")[0]
        if before != after and name not in seen:
            seen.add(name)
            labels = ("type", "clock polarity", "clock")
            what = "; ".join(f"{label} {b} -> {a}" for label, b, a in zip(labels, before, after) if b != a)
            findings.append(f"register {name}: {what}")
    return findings


def findings(gold: Netlist, gate: Netlist) -> list[str]:
    """Every structural difference between two renamed, flattened sides."""
    pairing = pair_registers(gold, gate)
    return (interface_findings(gold, gate) + black_box_findings(gold, gate)
            + unsupported_findings(gold, "parent") + unsupported_findings(gate, "candidate")
            + pairing.findings + clock_findings(gold, gate, pairing))
