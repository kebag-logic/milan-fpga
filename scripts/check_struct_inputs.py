#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Refuse a struct input of milan_datapath that the SoC could tie, whole or in one field.

A dead input passes every bench, because a bench drives the port itself. For plain inputs check_tied_inputs.sh finds
the tie as a literal beside the port's name. A struct input carries many values, so one tied field hides behind the
live ones, and a tie can stand behind a name. So this script does not judge values. It allows the three places in
milan_soc.py that make and join the whole face, and refuses every other line there that could wire a part of it:

  a line that names a struct input, as a string or as a keyword
  a use of the face's signals, `<host>.ctl`
  a use of the dict `ports` in add_milan_datapath that does not show which ports it wires or drops

Five forms show it: the one `ports = dict(name=...)`, `ports["name"]`, `ports.update(name=...)`,
`ports.update(extra_ports)` above the whole face and `**ports` in the datapath's Instance. Any other dict there is not
judged.

A change that needs a refused line must bring a rule for it here. When the tree is clean, planted lines are judged in
copies of the text, so that a reader gone blind fails the run.

The limits: a computed key in `extra_ports` is not seen; the whole face stands below it and overwrites it. The join
of the face with the mailbox is judged by sw/litex/test_ctrl_crossing.py, and the modules that make the values by
syn/yosys/check_struct_fields.py.
In a simulation or a test image a line that names a struct input is printed only: the product does not read it.

check_tied_inputs.sh runs this script.

    scripts/check_struct_inputs.py [--soc FILE]     exit 0 clean, 1 a refused line, 2 a header it cannot read or a
                                                    plant that was not found
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

from sv_ports import module_headers, port_list

ROOT = Path(__file__).resolve().parent.parent
DATAPATH = ROOT / "hdl/milan/milan_datapath.sv"
SOC = ROOT / "sw/litex/milan_soc.py"
#: Other files that wire the datapath, for a simulation or a test image.
OTHERS = tuple(ROOT / "sw/litex" / name for name in (
    "milan_sim.py", "milan_zynq_fabric.py", "milan_jtag_image.py", "milan_arm_image.py"))

#: An input of a type that a package declares: `input [wire] [package::]name_t [range] name`.
_STRUCT_INPUT = re.compile(r"input\s+(?:(?:wire|logic|reg|var)\s+)?((?:\w+::)?\w+_t)\b\s*(?:\[[^\]]*\]\s*)*(\w+)")

#: The three places of milan_soc.py that hold the face: its signals, each port on the signal of its own name, and the
#: mailbox's join. Each must stand there once, in this form.
FACE = (
    "host.ctl = ctrl_split_signals()",
    """ports.update({f"{'o' if port.out else 'i'}_{name}": host.ctl[name]
                  for name, port in ctrl_crossing.split_ports(CTRL_HDL).items()})""",
    "dict(dp.ctl)",
)
#: The dict of a board's own ports. Below the whole face it could tie a part of it, so it must stand above.
MERGE = "ports.update(extra_ports)"
#: The function of milan_soc.py that instantiates the datapath with its dict `ports`.
BUILDER = "add_milan_datapath"


class Unreadable(ValueError):
    """A header or a wiring line in a form this script does not know."""


def struct_inputs(source: str, module: str = "milan_datapath") -> dict[str, str]:
    """The struct inputs in the header of `module`, name to type without its package."""
    headers = [header for name, header, _ in module_headers(source) if name == module]
    if len(headers) != 1:
        raise Unreadable(f"{len(headers)} modules {module}, not one")
    found = {}
    for entry in re.split(r",(?![^\[]*\])", port_list(headers[0])):
        words = " ".join(entry.split())
        if not re.match(r"(input|output|inout)\b|\w+\.\w+ \w+$", words):
            raise Unreadable(f"the port `{words}` has no direction of its own")
        read = _STRUCT_INPUT.fullmatch(words)
        if read:
            found[read[2]] = read[1].split("::")[-1]
        elif re.match(r"input\b.*\b\w+_t\b", words):
            raise Unreadable(f"the struct input `{words}`")
    return found


def called(node: ast.AST) -> str:
    """The last name of what a call calls, "" where `node` is no call."""
    if not isinstance(node, ast.Call):
        return ""
    return node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")


def _pattern(text: str) -> ast.AST:
    """The statement in `text`, or the expression where it is one."""
    statement = ast.parse(text).body[0]
    return statement.value if isinstance(statement, ast.Expr) else statement


def _same(node: ast.AST, pattern: ast.AST) -> bool:
    """Whether the two are the same code, wherever they stand."""
    return type(node) is type(pattern) and called(node) == called(pattern) and ast.dump(node) == ast.dump(pattern)


def struct_named(node: ast.AST, ports: dict[str, str]) -> str:
    """The struct input that `node` names, as the port or as LiteX's keyword for it; "" for none."""
    word = node.value if isinstance(node, ast.Constant) else node.arg if isinstance(node, ast.keyword) else None
    if not isinstance(word, str):
        return ""
    return next((port for port in (word, word.removeprefix("i_")) if port in ports), "")


def _by_name(call: ast.AST, name: str) -> bool:
    """Whether `call` calls `name` with keywords alone, each written out."""
    return called(call) == name and not call.args and all(keyword.arg for keyword in call.keywords)


def shows_its_ports(use: ast.Name, above: dict[int, ast.AST]) -> bool:
    """Whether this use of the dict `ports` is one of the forms that show which ports they wire."""
    parent = above[id(use)]
    if isinstance(parent, ast.Assign):
        return parent.targets == [use] and _by_name(parent.value, "dict")
    if isinstance(parent, ast.Subscript):
        return parent.value is use and isinstance(parent.slice, ast.Constant)
    if isinstance(parent, ast.keyword):
        return parent.arg is None and called(above[id(parent)]) == "Instance"
    call = above[id(parent)]
    return isinstance(parent, ast.Attribute) and (_by_name(call, "update")
                                                  or ast.unparse(call) == MERGE)


def hidden_uses(tree: ast.AST) -> list[ast.Name]:
    """The uses of the dict `ports` in BUILDER that hide which ports they wire, each start of it but the first, and a
    MERGE below the whole face."""
    builders = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == BUILDER]
    if len(builders) != 1:
        raise Unreadable(f"{len(builders)} functions {BUILDER}, not one")
    above = {id(child): node for node in ast.walk(builders[0]) for child in ast.iter_child_nodes(node)}
    uses = [node for node in ast.walk(builders[0]) if isinstance(node, ast.Name) and node.id == "ports"]
    starts = sorted((use for use in uses if isinstance(use.ctx, ast.Store)), key=lambda use: use.lineno)
    whole = _pattern(FACE[1])
    face = next((node.lineno for node in ast.walk(builders[0]) if _same(node, whole)), 0)
    late = [use for use in uses if use.lineno > face and ast.unparse(above[id(above[id(use)])]) == MERGE]
    return [use for use in uses if use in starts[1:] + late or not shows_its_ports(use, above)]


def product(ports: dict[str, str], source: str) -> list[str]:
    """What is refused in the product's wiring file, one line each."""
    tree, found, face = ast.parse(source), [], set()
    nodes = list(ast.walk(tree))
    for text in FACE:
        pattern = _pattern(text)
        places = [node for node in nodes if _same(node, pattern)]
        if len(places) != 1:
            found.append(f"`{' '.join(text.split())}` stands there {len(places)} times, not once")
        face |= {id(part) for place in places for part in ast.walk(place)}
    refused = [(use, "hides which of the datapath's ports it wires or drops: name each") for use in hidden_uses(tree)]
    for node in nodes:
        if struct_named(node, ports):
            refused.append((node, f"names {struct_named(node, ports)}"))
        elif isinstance(node, ast.Attribute) and node.attr == "ctl":
            refused.append((node, f"uses `{ast.unparse(node)}`"))
    return found + [f"line {node.lineno}: {why}" for node, why in refused if id(node) not in face]


#: The text in milan_soc.py after which the plants stand: the line that binds the whole face.
AFTER = "for name, port in ctrl_crossing.split_ports(CTRL_HDL).items()})\n"
#: Planted wiring: the line, and the words the refusal must hold. "" for a line that must pass.
PLANTS = (
    ('ports["i_i_ctl_pub"] = 0', "names i_ctl_pub"),
    ('idle = Signal(111); ports["i_i_ctl_pub"] = idle', "names i_ctl_pub"),
    ("ports.update(i_i_ctl_gsi_req=Signal(111))", "names i_ctl_gsi_req"),
    ('host.comb += ctrl_split_field(face, "i_ctl_face", "identify").eq(0)', "names i_ctl_face"),
    ("host.ctl = ctrl_split_signals()", "stands there 2 times"),
    ("for signal in host.ctl.values(): host.comb += signal.eq(0)", "uses `host.ctl`"),
    ('for name in names: ports["i_" + name] = 0', "hides which"),
    ('ports.update({f"i_{name}": 0 for name in names})', "hides which"),
    ('ports.update({f"i_{names[0]}": 0})', "hides which"),
    ('ports.update(**{f"i_{name}": 0 for name in names})', "hides which"),
    ('ports.update(dict.fromkeys([f"i_{name}" for name in names], 0))', "hides which"),
    ('ports.update((f"i_{name}", 0) for name in names)', "hides which"),
    ('ports.update(dict(zip([f"i_{name}" for name in names], idle)))', "hides which"),
    ('for name in names: ports.pop(f"i_{name}")', "hides which"),
    ('for name in names: ports.setdefault(f"i_{name}", 0)', "hides which"),
    ('wires = ports; wires[f"i_{names[0]}"] = 0', "hides which"),
    ("ports = dict(ports, **stubs)", "hides which"),
    ("ports |= idle_face()", "hides which"),
    ('ports = dict(i_i_link_up=ports["i_i_link_up"])', "hides which"),
    ("ports.update(extra_ports)", "hides which"),
    ('ports["i_i_reboot_req"] = host.idle', ""),
    ("ports.update(i_i_link_up=host.link, i_i_key=0)", ""),
    ('ports["i_i_mac_speed"] = {SPEED_100M: 1, SPEED_1G: 2}[speed]', ""),
    ('dp_params["p_SHAPE_P"] = {Shape.SMALL: 0, Shape.FULL: 1}[shape]', ""),
    ('dp_params.update({f"p_{name}_P": int(value) for name, value in levers.items()})', ""),
)
#: Planted declarations: the port's line in milan_datapath.sv as this, and the words of the refusal, "" for a pass.
FACE_PORT = re.compile(r"input  wire mbx_face_t +i_ctl_face,")
HEADERS = (("input KL_mbx_pkg::mbx_face_t i_ctl_face,", ""),
           ("input wire mbx_face_t i_ctl_face, i_more,", "`i_more` has no direction"),
           ("input wire mbx_face_t #(4) i_ctl_face,", "the struct input"))


def verdict(check: object, *args: object) -> str:
    """What `check` says: its lines, or the words with which it refuses to read."""
    try:
        return "; ".join(check(*args))
    except Unreadable as refusal:
        return str(refusal)


def dead_plants(datapath: str, soc: str) -> list[str]:
    """The plants that are not judged as they must be."""
    if soc.count(AFTER) != 1 or len(FACE_PORT.findall(datapath)) != 1:
        raise Unreadable("the plants find no place: the line of the whole face or i_ctl_face's has another form")
    ports, dead = struct_inputs(datapath), []
    whole = [(soc.replace(AFTER, f"{AFTER}        {line}\n"), line, words) for line, words in PLANTS]
    whole.append((soc.replace(f"host.ctl[name]\n{' ' * 22}{AFTER}", f"0\n{' ' * 22}{AFTER}"), "0 for the whole face",
                  "stands there 0 times"))
    for text, line, words in whole:
        said = verdict(product, ports, text)
        if (words not in said) if words else said:
            dead.append(f"{line}: {said or 'passed'}")
    for line, words in HEADERS:
        said = verdict(lambda text: [] if struct_inputs(text) == ports else ["other ports"],
                       FACE_PORT.sub(line, datapath))
        if (words not in said) if words else said:
            dead.append(f"{line}: {said or 'passed'}")
    return dead


def main() -> int:
    """Run the plants, then judge the product's wiring and print the lines of the others."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", maxsplit=1)[0])
    parser.add_argument("--soc", type=Path, default=SOC, help="the product's wiring file")
    datapath, soc = DATAPATH.read_text(), parser.parse_args().soc.read_text()
    try:
        ports = struct_inputs(datapath)
        found = product(ports, soc)
        dead = [] if found else dead_plants(datapath, soc)       # a refused line makes the gate red already
    except Unreadable as refusal:
        print(f"check_struct_inputs: cannot read {refusal}")
        return 2
    for other in OTHERS:
        for node in ast.walk(ast.parse(other.read_text())):
            if struct_named(node, ports):
                print(f"  [other]   {other.name} line {node.lineno} names {struct_named(node, ports)}  "
                      "(the product does not read it)")
    for line in found:
        print(f"  [WARNING] {line}  - only the lines that join the whole face may wire a struct input")
    for line in dead:
        print(f"check_struct_inputs: the plant was not judged as it must be: {line}")
    print(f"struct inputs: {len(ports)}   refused lines: {len(found)}   "
          f"plants: {'not run' if found else len(PLANTS) + len(HEADERS) + 1}")
    return 2 if dead else int(bool(found))


if __name__ == "__main__":
    sys.exit(main())
