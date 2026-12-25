#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Rename the internal wires and cells of one Yosys netlist after what they are, not after when they were made.

    python3 -I scripts/move_proof/canonical_names.py IN.il OUT.il

Why this exists. The reader names a wire or cell the source does not declare
after a counter: `$procmux$310_Y`. A change in a parent can move that counter's
order inside an instance the change never touched, so two equal netlists differ
as text and scripts/move_proof.sh could not keep the instance.

How. Each internal name gets a label from the text of every item that uses it:
the wire, cell or connection, with its attributes, its parameters and the place
of the name in it. The labels of the neighbours then refine each label, round
after round, until every label is its own or no round splits one further. The
names are numbered in the order of their labels and the items are sorted.

Why it is sound. The output is the input with its internal names replaced one
for one, and its items in another order, which means nothing in this format. So
two inputs with the same output are the same circuit, whatever the labels say:
a poor label can only make equal circuits look different. When two names keep
one label, no order between them follows from the circuit. Nothing is written
then, and the caller treats the instance as changed.

What is never renamed: a declared name (this format starts it with a backslash,
and an internal one with a dollar sign), a module's name, a cell's type, the
name of a memory, which cells quote in a string, and any other name a string
quotes. All of it stays in the comparison as written.

Exit status: 0 written, 4 two names cannot be told apart, anything else a failure.
"""

from __future__ import annotations

import re
import sys
from collections import defaultdict
from collections.abc import Callable
from hashlib import blake2b
from pathlib import Path

#: What may hold a `$`: a string, a cell's type and a name. Only the last, the group, is ever renamed.
_DOLLAR = re.compile(r'"(?:[^"\\]|\\.)*"|^  cell \S+|(?<!\S)(\$\S+)', re.MULTILINE)
_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')
_QUOTED_NAME = re.compile(r'\$[^\s"]+')
#: An item inside a module, at its two-space indent. `cell` and `process` run to an `end` at that indent.
_ONE_LINE = ("wire", "memory", "connect", "parameter")
_BLOCKS = ("cell", "process")
#: The start of every name this script gives.
_CANONICAL = "$canonical$"
#: The exit status for two names that cannot be told apart; an uncaught error is Python's 1.
_TIED = 4


class Item:
    """One wire, cell, connection or other item with its attributes, split at the internal names it uses."""

    def __init__(self, lines: list[str]) -> None:
        self.text = "\n".join(lines)
        self.pieces: list[str] = []
        self.names: list[str] = []

    def split(self, renamed: set[str]) -> None:
        """Cut the text at every use of one of these names."""
        start = 0
        for match in _DOLLAR.finditer(self.text):
            if match[1] in renamed:
                self.pieces.append(self.text[start:match.start(1)])
                self.names.append(match[1])
                start = match.end(1)
        self.pieces.append(self.text[start:])

    def with_names(self, name_of: Callable[[str], str]) -> str:
        """The item's text with each internal name replaced."""
        parts = [self.pieces[0]]
        for name, piece in zip(self.names, self.pieces[1:]):
            parts += [name_of(name), piece]
        return "".join(parts)


def _digest(text: str) -> str:
    """A label: equal texts give equal labels in every process."""
    return blake2b(text.encode(), digest_size=16).hexdigest()


def _read_items(lines: list[str]) -> list[Item]:
    """The items between a module's first line and its `end`; an unknown line is an error, never skipped."""
    items: list[Item] = []
    pending: list[str] = []
    in_block = False
    for line in lines:
        pending.append(line)
        word = line.split(None, 1)[0]
        if in_block:
            in_block = line != "  end"
        elif word in _BLOCKS:
            in_block = True
        elif word == "attribute":
            continue
        elif word not in _ONE_LINE:
            raise ValueError(f"not a line of a module: {line!r}")
        if not in_block:
            items.append(Item(pending))
            pending = []
    if pending:
        raise ValueError(f"a module ends inside an item: {pending[0]!r}")
    return items


def _internal_names(items: list[Item]) -> set[str]:
    """The names to replace: internal wires and cells that no string quotes."""
    declared = {line.rsplit(None, 1)[1] for item in items for line in item.text.split("\n")
                if line.startswith(("  wire ", "  cell "))}
    quoted = {name for item in items for text in _STRING.findall(item.text) for name in _QUOTED_NAME.findall(text)}
    names = {name for name in declared if name.startswith("$")}
    if any(name.startswith(_CANONICAL) for name in names | quoted):
        raise ValueError(f"the netlist already uses names that start with {_CANONICAL}")
    return names - quoted


def _labels(items: list[Item], names: set[str]) -> dict[str, str]:
    """A label per name, refined until each is its own or no round tells more of them apart."""
    uses: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for number, item in enumerate(items):
        for place, name in enumerate(item.names):
            uses[name].append((number, place))
    label = dict.fromkeys(names, "")
    told_apart = 0
    while told_apart < len(set(label.values())) < len(names):
        told_apart = len(set(label.values()))
        prints = [_digest(item.with_names(label.__getitem__)) for item in items]
        label = {name: _digest(" ".join([label[name], *sorted(f"{prints[item]}.{place}" for item, place in where)]))
                 for name, where in uses.items()}
    return label


def _rename_module(lines: list[str]) -> list[str] | None:
    """The module's items under canonical names, sorted; None when two names cannot be told apart."""
    items = _read_items(lines)
    names = _internal_names(items)
    for item in items:
        item.split(names)
    label = _labels(items, names)
    if len(set(label.values())) < len(names):
        return None
    canonical = {name: f"{_CANONICAL}{number}" for number, name in enumerate(sorted(names, key=label.__getitem__))}
    return sorted(item.with_names(canonical.__getitem__) for item in items)


def rename(text: str) -> str | None:
    """The whole netlist, module by module; None when two names of one module cannot be told apart."""
    written: list[str] = []
    module: list[str] | None = None
    for line in text.removesuffix("\n").split("\n"):
        if module is None:
            if line.startswith("module "):
                module = []
            elif line and not line.startswith(("#", "attribute ", "autoidx ")):
                raise ValueError(f"not a line between modules: {line!r}")
            # `autoidx` is the writing process's name counter, not netlist.
            if not line.startswith("autoidx "):
                written.append(line)
        elif line == "end":
            renamed = _rename_module(module)
            if renamed is None:
                return None
            written += [*renamed, line]
            module = None
        else:
            module.append(line)
    if module is not None:
        raise ValueError("the netlist ends inside a module")
    return "\n".join(written) + "\n"


def main(arguments: list[str]) -> int:
    """Read one netlist and write it under canonical names."""
    if len(arguments) != 2:
        print("usage: canonical_names.py IN.il OUT.il", file=sys.stderr)
        return 2
    # As bytes, so that no line ending is translated: the caller compares the two files byte for byte.
    renamed = rename(Path(arguments[0]).read_bytes().decode())
    if renamed is None:
        print(f"canonical_names: two internal names of {arguments[0]} cannot be told apart")
        return _TIED
    Path(arguments[1]).write_bytes(renamed.encode())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
