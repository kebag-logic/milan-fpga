#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Cut every register of a flattened netlist into its current state and the inputs of its next state.

Why this exists. Yosys's sequential equivalence model steps every register
at once, whatever its clock, and looks back through registers for a few
steps. Both assume a clock history the hardware does not promise: two
registers on independent clocks, sampling the same input, look equal to it
for ever. The E1 proof (scripts/region_equiv.py) therefore compares no
sequence at all. Each register bit is removed and replaced by:

  * an input `cut:<name>`, its current state, which both sides share because
    the pair carries the same name (scripts/region_structure.py pairs them);
  * one output `cut:<name>:<PORT>` for each input of the flip-flop: its next
    state `D`, its clock `CLK`, and its enable, resets, set, clear and load
    signals where it has them;
  * one output `cut:<name>:<PARAMETER>` for each reset value it holds.

What is left is combinational, and `equiv_simple` proves every output equal
from any shared current state. The cell type and its polarities are compared
by the structure check, so two sides that agree on all of this behave alike
whenever and in whatever order their clocks tick.

The planted defect of the proof is made here too: one inverter on a moved
register's next state, or on an output of a moved cell when the moved logic
holds no register, so the run that must fail names what was changed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import region_structure

#: A 32-bit parameter value in Yosys JSON spelling.
ONE = format(1, "032b")


def _add_port(module: dict, name: str, direction: str, bit: object) -> None:
    if name in module["ports"]:
        raise ValueError(f"the cut would create port {name} twice")
    module["ports"][name] = {"direction": direction, "bits": [bit]}


def _value_bit(value: str, index: int) -> str:
    """Bit `index` of a Yosys JSON parameter, which is written most significant bit first."""
    return value[-1 - index] if index < len(value) else "0"


def _cut_cell(module: dict, cell: dict, names: dict) -> None:
    width = len(cell["connections"]["Q"])
    for index, bit in enumerate(cell["connections"]["Q"]):
        register = names[bit]
        _add_port(module, f"cut:{register}", "input", bit)
        for port, bits in sorted(cell["connections"].items()):
            if cell["port_directions"][port] == "input":
                _add_port(module, f"cut:{register}:{port}", "output", bits[index] if len(bits) == width else bits[0])
        for parameter in region_structure.VALUE_PARAMETERS:
            if parameter in cell["parameters"]:
                _add_port(module, f"cut:{register}:{parameter}", "output",
                          _value_bit(cell["parameters"][parameter], index))


def cut(design: dict, top: str, names: dict) -> dict:
    """The design with every flip-flop of `top` cut; `names` gives each register bit its shared name."""
    module = design["modules"][top]
    for name in sorted(module["cells"]):
        cell = module["cells"][name]
        if cell["type"] in region_structure.FLIP_FLOPS:
            _cut_cell(module, cell, names)
            del module["cells"][name]
    return design


def cut_file(source: Path, target: Path, top: str, names: dict) -> None:
    """Cut the registers of a `write_json` file into another."""
    target.write_text(json.dumps(cut(json.loads(source.read_text()), top, names)))


@dataclass(frozen=True)
class Plant:
    """Where the defect went: the port of the cut or the cell output that was inverted, and its signal."""

    where: str
    signal: str


def _fresh_bit(module: dict) -> int:
    used = [bit for net in module["netnames"].values() for bit in net["bits"] if isinstance(bit, int)]
    used += [bit for cell in module["cells"].values() for bits in cell["connections"].values()
             for bit in bits if isinstance(bit, int)]
    used += [bit for port in module["ports"].values() for bit in port["bits"] if isinstance(bit, int)]
    return max(used, default=1) + 1


def _invert(module: dict, driven: object, fresh: int) -> None:
    """Add an inverter from net `driven` to net `fresh`."""
    module["cells"]["$plant$not"] = {
        "hide_name": 1, "type": "$not", "attributes": {},
        "parameters": {"A_SIGNED": format(0, "032b"), "A_WIDTH": ONE, "Y_WIDTH": ONE},
        "port_directions": {"A": "input", "Y": "output"}, "connections": {"A": [driven], "Y": [fresh]}}


def _moved_cells(module: dict, instance: str) -> list[str]:
    prefix = f"$flatten\\{instance}."
    return sorted(name for name in module["cells"] if name.startswith(prefix))


def plant(design: dict, top: str, instance: str, moved_registers: list[str]) -> Plant:
    """Invert the next state of the first moved register, or else an output of the first moved cell."""
    module = design["modules"][top]
    fresh = _fresh_bit(module)
    for register in sorted(moved_registers):
        port = module["ports"].get(f"cut:{register}:D")
        if port is not None:
            _invert(module, port["bits"][0], fresh)
            port["bits"] = [fresh]
            return Plant(f"cut:{register}:D", f"the next state of {register}")
    for name in _moved_cells(module, instance):
        cell = module["cells"][name]
        outputs = [port for port, way in sorted(cell["port_directions"].items()) if way == "output"]
        if cell["type"].startswith("$") and not region_structure.is_black_box(cell) and outputs:
            driven = cell["connections"][outputs[0]][0]
            cell["connections"][outputs[0]] = [fresh, *cell["connections"][outputs[0]][1:]]
            _invert(module, fresh, driven)
            return Plant(f"{name} output {outputs[0]}[0]", f"output {outputs[0]}[0] of {cell['type']} {name}")
    raise ValueError(f"no register and no cell inside {instance} to plant a defect in")


def plant_file(source: Path, target: Path, top: str, instance: str, moved_registers: list[str]) -> Plant:
    """Plant the defect of a cut `write_json` file into another."""
    design = json.loads(source.read_text())
    where = plant(design, top, instance, moved_registers)
    target.write_text(json.dumps(design))
    return where
