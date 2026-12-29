#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Refuse a struct input of milan_datapath that the SoC ties to a constant, whole or in one field.

A dead input passes every bench, because a bench drives the port itself. For plain inputs check_tied_inputs.sh finds
the tie as a literal beside the port's name. A struct input carries many values, so one tied field hides behind the
live ones. This script reads the LiteX files; syn/yosys/check_struct_fields.py reads the modules that make the values.

What is read in each wiring file:

  the whole face    ports.update({... host.ctl[name] for name, port in ctrl_crossing.split_ports(...).items()})
  one port          i_<port>=VALUE in a call, "i_<port>": VALUE in a dict, x["i_<port>"] = VALUE
  its signal        x.ctl["<port>"].eq(VALUE)
  one field         ctrl_split_field(x.ctl, "<port>", "<field>").eq(VALUE), or as the target of a MultiReg

VALUE is a tie when no signal reaches it: a number, a choice between numbers, a new Signal() that nothing drives. In
a Cat() each part is judged alone. A line that names a struct input in any other form is refused, not passed over.

A tie fails in milan_soc.py, the product's wiring. In a simulation or a test image it is printed: the product still
drives the port. No list excuses a tie here: drive the value, or take the field out of its type. When the tree is
clean, planted ties are judged in copies of the text, so that a reader gone blind fails the run.

check_tied_inputs.sh runs this script.

    scripts/check_struct_inputs.py [--soc FILE]     exit 0 clean, 1 a tie, 2 a form it cannot read or a dead plant
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path
from typing import NamedTuple

from sv_ports import module_headers, port_list

ROOT = Path(__file__).resolve().parent.parent
DATAPATH = ROOT / "hdl/milan/milan_datapath.sv"
SOC = ROOT / "sw/litex/milan_soc.py"
#: Other files that wire the datapath, for a simulation or a test image.
OTHERS = (ROOT / "sw/litex/milan_sim.py", ROOT / "sw/litex/milan_jtag_image.py")

#: An input of a type that a package declares: `input [wire] [package::]name_t [range] name`.
_STRUCT_INPUT = re.compile(r"input\s+(?:(?:wire|logic|reg|var)\s+)?((?:\w+::)?\w+_t)\b\s*(?:\[[^\]]*\]\s*)*(\w+)")
#: Calls that make a value of their own, and of these the ones that only repeat or hold their first argument.
_FRESH, _COPIES = {"Signal", "Record"}, {"C", "Constant", "Replicate"}


class Unreadable(ValueError):
    """A header or a wiring line in a form this script does not know."""


class Drive(NamedTuple):
    """One place that gives a struct input a value: the port, "" or the field, the line, and the value."""

    port: str
    field: str
    line: int
    value: ast.expr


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


def constant(value: ast.expr) -> bool:
    """Whether no signal reaches `value`."""
    if isinstance(value, ast.IfExp):        # the builder's choice: each board still has a constant
        return constant(value.body) and constant(value.orelse)
    if isinstance(value, ast.BinOp):
        return constant(value.left) and constant(value.right)
    if isinstance(value, ast.UnaryOp):
        return constant(value.operand)
    if called(value) == "Cat":
        return all(constant(part) for part in value.args)
    if called(value) in _COPIES:
        return bool(value.args) and constant(value.args[0])
    return isinstance(value, ast.Constant) or called(value) in _FRESH


def ties(value: ast.expr) -> list[str]:
    """What is tied in `value`: "" for all of it, "part N of the Cat" for one part; nothing for a live value."""
    if constant(value):
        return [""]
    if called(value) == "Cat":
        return [f"part {place} of the Cat" for place, part in enumerate(value.args) if constant(part)]
    return []


def _text(node: ast.AST | None) -> str:
    """The text of a string literal, "" for anything else."""
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


class Wiring(ast.NodeVisitor):
    """Every place of one file that gives a struct input a value, and whether the file binds the whole face."""

    def __init__(self, ports: dict[str, str], tree: ast.AST) -> None:
        """Read `tree` for the inputs `ports`."""
        self.ports, self.drives, self.whole_face, self.read = ports, [], 0, set()
        self.visit(tree)
        for node in ast.walk(tree):
            if self.port(_text(node)) and id(node) not in self.read:
                raise Unreadable(f"line {node.lineno}: `{node.value}` is named in a form that is not read")

    def port(self, name: str) -> str:
        """The struct input that `name` means, as the port or as LiteX's keyword for it; "" for no struct input."""
        return next((port for port in (name, name.removeprefix("i_")) if port in self.ports), "")

    def target(self, node: ast.AST) -> tuple[str, str] | None:
        """The struct input and the field that `node` stands for: x["port"], x.pop("port"), or a field of either."""
        if isinstance(node, ast.Subscript):
            words = [node.slice]
        elif called(node) in ("pop", "get", "ctrl_split_field"):
            words = [arg for arg in node.args if isinstance(arg, ast.Constant)]
        else:
            return None
        port = self.port(_text(words[0])) if words else ""
        if not port:
            return None
        self.read.add(id(words[0]))
        return port, _text(words[1]) if len(words) > 1 else ""

    def drive(self, node: ast.AST, value: ast.expr) -> None:
        """Note that `node` takes `value`, where it stands for a struct input."""
        hit = self.target(node)
        if hit:
            self.bind(*hit, node.lineno, value)

    def bind(self, port: str, field: str, line: int, value: ast.expr) -> None:
        """Note one drive. A live value must be a signal or a Cat, which show whether a part of them is tied."""
        if not constant(value) and called(value) != "Cat" and not isinstance(value, ast.Name | ast.Attribute
                                                                             | ast.Subscript):
            raise Unreadable(f"line {line}: {port} takes `{ast.unparse(value)}`")
        self.drives.append(Drive(port, field, line, value))

    def visit_Assign(self, node: ast.Assign) -> None:
        """x["i_port"] = VALUE."""
        for target in node.targets:
            self.drive(target, node.value)
        self.generic_visit(node)

    def visit_Dict(self, node: ast.Dict) -> None:
        """{"i_port": VALUE}."""
        for key, value in zip(node.keys, node.values):
            if self.port(_text(key)):
                self.read.add(id(key))
                self.bind(self.port(_text(key)), "", key.lineno, value)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        """f(i_port=VALUE), SIGNAL.eq(VALUE) and MultiReg(VALUE, SIGNAL)."""
        for word in node.keywords:
            if self.port(word.arg or ""):
                self.bind(self.port(word.arg), "", word.value.lineno, word.value)
        if called(node) == "eq" and isinstance(node.func, ast.Attribute) and node.args:
            self.drive(node.func.value, node.args[0])
        if called(node) == "MultiReg" and len(node.args) > 1:
            self.drive(node.args[1], node.args[0])
        self.generic_visit(node)

    def visit_DictComp(self, node: ast.DictComp) -> None:
        """The whole face: each port of split_ports() on the signal of its own name, and no port left out.

        Its keys are the Instance's keywords, built from the name. A key that is the bare name makes another table."""
        loop = node.generators[0]
        if "split_ports" in ast.unparse(loop.iter) and isinstance(node.key, ast.JoinedStr):
            name = loop.target.elts[0].id if isinstance(loop.target, ast.Tuple) else ""
            if ast.unparse(node.value) != f"host.ctl[{name}]" or loop.ifs or len(node.generators) != 1:
                raise Unreadable(f"line {node.lineno}: the whole face takes `{ast.unparse(node.value)}`")
            self.whole_face += 1
        self.generic_visit(node)


def tied(ports: dict[str, str], source: str) -> list[str]:
    """One line for each struct input, or part of one, that `source` ties."""
    lines = []
    for drive in Wiring(ports, ast.parse(source)).drives:
        name = f"{drive.port}.{drive.field}" if drive.field else drive.port
        lines += [f"line {drive.line}: {name}{', ' + part if part else ''} = {ast.unparse(drive.value)}"
                  for part in ties(drive.value)]
    return lines


def product(ports: dict[str, str], source: str) -> list[str]:
    """`tied` for the product's wiring file, which must also bind the whole face once."""
    faces = Wiring(ports, ast.parse(source)).whole_face
    if faces != 1:
        raise Unreadable(f"the whole control face is bound {faces} times, not once")
    return tied(ports, source)


#: The text in milan_soc.py after which the plants stand: the line that binds the whole face.
AFTER = "for name, port in ctrl_crossing.split_ports(CTRL_HDL).items()})\n"
#: Planted wiring: the line, and the words the refusal must hold. "" for a line that must pass.
PLANTS = (
    ('ports["i_i_ctl_pub"] = 0', "i_ctl_pub = 0"),
    ("ports.update(i_i_ctl_gsi_req=Signal(111))", "i_ctl_gsi_req = Signal(111)"),
    ('ports.update({"i_i_ctl_face": 1 if ctrl_split else 0})', "i_ctl_face = 1 if"),
    ('host.comb += host.ctl["i_ctl_edit_req"].eq(0)', "i_ctl_edit_req = 0"),
    ('host.comb += ctrl_split_field(host.ctl, "i_ctl_face", "identify").eq(0)', "i_ctl_face.identify = 0"),
    ('ports["i_i_ctl_pub"] = Cat(host.a, C(0, 16), host.b)', "i_ctl_pub, part 1 of the Cat"),
    ('drive(host.ctl, "i_ctl_pub", 0)', "`i_ctl_pub` is named in a form"),
    ('ports["i_i_ctl_pub"] = tie_off(host)', "i_ctl_pub takes `tie_off(host)`"),
    ('host.comb += ctrl_split_field(host.ctl, "i_ctl_face", "identify").eq(host.button)', ""),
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
                  "the whole face takes `0`"))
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
    """Run the plants, then judge the product's wiring and print the ties of the others."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", maxsplit=1)[0])
    parser.add_argument("--soc", type=Path, default=SOC, help="the product's wiring file")
    datapath, soc = DATAPATH.read_text(), parser.parse_args().soc.read_text()
    try:
        ports = struct_inputs(datapath)
        found = product(ports, soc)
        dead = [] if found else dead_plants(datapath, soc)       # with a tie in the tree the gate is red already
        for other in OTHERS:
            for line in tied(ports, other.read_text()):
                print(f"  [tied]    {other.name} {line}  (the product drives it)")
    except Unreadable as refusal:
        print(f"check_struct_inputs: cannot read {refusal}")
        return 2
    for line in found:
        print(f"  [WARNING] {line}  - dead in silicon, whatever a bench says")
    for line in dead:
        print(f"check_struct_inputs: the plant was not judged as it must be: {line}")
    print(f"struct inputs: {len(ports)}   tied in LiteX: {len(found)}   "
          f"plants: {'not run' if found else len(PLANTS) + len(HEADERS) + 1}")
    return 2 if dead else int(bool(found))


if __name__ == "__main__":
    sys.exit(main())
