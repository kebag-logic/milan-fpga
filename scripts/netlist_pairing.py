# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Decide whether two modules in RTLIL are one netlist, though Yosys wrote them in two ways.

Why this exists. A change of names in one module can make Yosys write
another, untouched module differently: its cells in another order, the inputs
of a reduction in another order, or the other one of two equal cells kept
under its own name. The logic is the same, but the text is not.

How it works. Yosys gives its own names to wires and cells, such as
`$procmux$12_Y`. A name like that has no function, so it may change. The
module searches for a pairing of these names: one of the base for each one of
the head. Then it checks the pairing. With it written into the base, both
sides must hold the same statements. Only that check counts as the answer; a
search that goes wrong can refuse one netlist, but never accept two.

What must be equal as it is written: ports, widths, declared names, cell
types, parameters, constants, bit selections, and every attribute, `init` too.
The caller takes the source places out before.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict

#: A wire that Yosys named: with `$` first, or a local of a function's call, `\\f$func$<place>$<number>.x`.
OWN = re.compile(r"(?<!\S)(?:\$|\\[^\s$]+\$func\$/[^\s$:]+:[\d.\-]+\$\d+\.)\S+")
#: The lines outside a cell that can hold such a name. Any other line, an attribute or a parameter above all, counts as
#: it is written: a text in it may look like a name.
NAMED_LINES = ("  wire ", "  connect ")
#: A cell that takes its input as a set of bits: their order changes nothing.
ANY_ORDER = re.compile(r"  cell \$(?:reduce_(?:and|or|xor|xnor|bool)|logic_not) ")
#: One wire, constant or part of a wire inside `{ ... }`.
ITEM = re.compile(r"[^\s\[]\S*(?: \[[\d:]+\])?")
#: The parameter that names a memory. Only a memory cell's can hold a name of Yosys's own.
MEMORY_ID = re.compile(r'(    parameter \\MEMID )"(\$\S+)"$')
#: What stands for a paired name in a statement. The names themselves stand beside it, in order.
PLACE = "\x01"
#: How many times the search may fix a pair by hand before it gives up and the module is refused.
TRIES = 500

#: A statement's text with a PLACE for each of Yosys's names, and these names in order.
Statement = tuple[str, tuple[str, ...]]


class SearchEnded(Exception):
    """The search used all its TRIES: whether the two modules are one netlist is not decided."""


def statements(text: str) -> list[str]:
    """A module's statements: a cell with all its lines, or one line, each behind its attributes."""
    found, lines, in_cell = [], [], False
    for line in text.split("\n"):
        lines.append(line)
        in_cell = line != "  end" and (in_cell or line.startswith("  cell "))
        if not in_cell and not line.startswith("  attribute "):
            found.append("\n".join(lines))
            lines = []
    return found + lines


def _open_line(line: str) -> Statement:
    """One line, its names taken out. The name of a port that a cell connects stays."""
    kept = re.match(r"    connect \S+ |", line)[0]
    names = OWN.findall(line[len(kept):])
    return kept + OWN.sub(PLACE, line[len(kept):]), tuple(names)


def _open_cell(cell: str, lines: list[str]) -> list[Statement]:
    """A cell. `cell` stands for it in its statements. A name that Yosys gave it, always with `$` first, goes; a
    declared one stays beside that. Each input of an ANY_ORDER cell is a statement of its own, so that none can be
    lost or counted twice."""
    frame, names, inputs, any_order, memory = [], [], [], False, False
    for line in lines:
        if line.startswith("  cell "):
            any_order, memory = bool(ANY_ORDER.match(line)), line.startswith("  cell $mem")
            kind, name = line.split()[1:3]
            frame.append(f"  cell {kind} {'' if name.startswith('$') else name} {PLACE}")
            names.append(cell)
        elif memory and (match := MEMORY_ID.match(line)):
            frame.append(match[1] + PLACE)
            names.append(match[2])
        elif any_order and line.startswith("    connect \\A {"):
            items = ITEM.findall(line[line.index("{") + 1:line.rindex("}")])
            frame.append(f"    connect \\A {len(items)} items in any order")
            for text, held in map(_open_line, items):
                inputs.append((f"input of {PLACE}: {text}", (cell, *held)))
        elif line.startswith("    connect "):
            text, held = _open_line(line)
            frame.append(text)
            names += held
        else:
            frame.append(line)
    return [("\n".join(frame), tuple(names)), *inputs]


def opened(module: str) -> list[Statement]:
    """Every statement of a module with Yosys's names taken out of it."""
    found: list[Statement] = []
    for number, text in enumerate(statements(module)):
        lines = text.split("\n")
        if any(line.startswith("  cell ") for line in lines):
            found += _open_cell(f"cell {number}", lines)
        elif lines[-1].startswith(NAMED_LINES):
            last, held = _open_line(lines[-1])
            found.append(("\n".join([*lines[:-1], last]), held))
        else:
            found.append((text, ()))
    return found


def _described(module: list[Statement], known: dict[str, str]) -> dict[str, str]:
    """Each name's description: what stands in the statements that hold it, taken step by step to their neighbours.
    `known` gives some names a description to start with. Equal descriptions mean that nothing tells the names apart."""
    uses: dict[str, dict[int, list[int]]] = defaultdict(lambda: defaultdict(list))
    for number, (_, names) in enumerate(module):
        for place, name in enumerate(names):
            uses[name][number].append(place)
    said, kinds = {name: known.get(name, "") for name in uses}, -1
    while kinds < len(set(said.values())):
        kinds = len(set(said.values()))
        whole = [_digest(text, [said[name] for name in names]) for text, names in module]
        said = {name: _digest(said[name], sorted((whole[number], places) for number, places in where.items()))
                for name, where in uses.items()}
    return said


def _digest(*parts: object) -> str:
    """A short text for any parts, equal only for equal ones."""
    return hashlib.sha256(repr(parts).encode()).hexdigest()


def _written(module: list[Statement], names: dict[str, str] | None = None) -> Counter[Statement]:
    """The statements with these names in their places, or with their own."""
    return Counter((text, tuple(names[name] for name in held) if names else held) for text, held in module)


def _pairing(base: list[Statement], head: list[Statement]) -> dict[str, str] | None:
    """A pairing with which both sides hold the same statements; None when there is none.

    Names with one description are paired in any order first. If the check fails, one of them is fixed to each
    candidate in turn, which tells its neighbours apart too."""
    waiting: list[tuple[dict[str, str], dict[str, str]]] = [({}, {})]
    for step in range(TRIES):
        if not waiting:
            return None
        fixed_base, fixed_head = waiting.pop()
        ours, theirs = _described(base, fixed_base), _described(head, fixed_head)
        if _written(base, ours) != _written(head, theirs):
            continue
        groups: dict[str, tuple[list[str], list[str]]] = defaultdict(lambda: ([], []))
        for side, said in enumerate((ours, theirs)):
            for name in sorted(said):
                groups[said[name]][side].append(name)
        paired = {name: other for one, two in groups.values() for name, other in zip(one, two)}
        if len(paired) == len(ours) == len(set(paired.values())) and _written(base, paired) == _written(head):
            return paired
        tied = [group for group in groups.values() if len(group[0]) > 1]
        if tied:
            names, candidates = min(tied, key=lambda group: len(group[0]))
            waiting += [({**fixed_base, names[0]: f"fixed {step}"}, {**fixed_head, other: f"fixed {step}"})
                        for other in reversed(candidates)]
    if waiting:
        raise SearchEnded
    return None


def one_netlist(base: str, head: str) -> bool:
    """True when both modules are the same but for Yosys's own names and the order of what has none."""
    ours, theirs = opened(base), opened(head)
    return Counter(text for text, _ in ours) == Counter(text for text, _ in theirs) and _pairing(
        ours, theirs) is not None
