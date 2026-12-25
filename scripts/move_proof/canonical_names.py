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

That rests on two things. Every use of a name is found: one tokenizer serves
the search and the replacement, and before anything is written the names are put
back, word by word without that tokenizer, and must give the lines read. And a name
means nothing outside its module: a port with an internal name, on a module or
on a cell that connects to one, is an error.

What is never renamed: a declared name (this format starts it with a backslash,
and an internal one with a dollar sign), a module's name, a cell's type, the
name of a memory, which cells quote in a string, and any other name a string
quotes. All of it stays in the comparison as written. A source name that itself
starts with a dollar sign, `\\$5 `, reaches the netlist as `$5`. The reader
quotes it in the wire's `hdlname`, so it is one of those names and stays too.

Exit status: 0 written, 4 two names cannot be told apart, anything else a failure.
"""

from __future__ import annotations

import re
import sys
from collections import defaultdict
from collections.abc import Callable
from hashlib import blake2b
from pathlib import Path

#: A word of a line: a string, or anything else up to the next space. Only a string that starts a word is one: the
#: writer puts an escaped name as it is, and that may hold a `"`. The one white space it puts between words is a space.
_WORD = re.compile(r'"(?:[^"\\]|\\.)*"(?![^ ])|[^ "][^ ]*')
#: White space the writer never puts in a line, though Yosys would read it as the end of a word.
_OTHER_SPACE = re.compile(r"[\t\v\f\r]")
#: An attribute or a parameter whose own name looks like an internal wire's: not a use, and never written by the reader.
#: Yosys writes `signed`, `real` or `unsized` before a parameter's name.
_DOLLAR_SETTING = re.compile(r" *(?:attribute|parameter(?: [a-z]+)*) \$")
_ESCAPED = re.compile(r"\\(.)")
_QUOTED_NAME = re.compile(r"\$[^ ]+")
_PORT_WORDS = {"input", "output", "inout"}
#: An item inside a module, at its two-space indent. `cell` and `process` run to an `end` at that indent.
_ONE_LINE = ("wire", "memory", "connect", "parameter")
_BLOCKS = ("cell", "process")
#: The start of every name this script gives.
_CANONICAL = "$canonical$"
#: Rounds of refinement, each over the whole module. The 8x8 datapath's modules settle in 56 or fewer. One that does
#: not settle in this many, a long chain of like cells for one, ends as a tie instead of holding the run.
_MAX_ROUNDS = 500
#: The exit status for two names that cannot be told apart; an uncaught error is Python's 1.
_TIED = 4


def _words(line: str) -> list[re.Match[str]]:
    """The words of one line. The writer puts an indent, then one space between two words, and one after a bare
    `case`; a line with other white space, or with text that is no word, is an error: Yosys would read names there
    that the rules on a line's start do not see."""
    words = list(_WORD.finditer(line))
    indent = line[:len(line) - len(line.lstrip(" "))]
    if _OTHER_SPACE.search(line) or indent + " ".join(word[0] for word in words) != line.removesuffix(" "):
        raise ValueError(f"not words and spaces: {line!r}")
    return words


class Item:
    """One wire, cell, connection or other item with its attributes, split at the internal names it uses."""

    def __init__(self, lines: list[str]) -> None:
        self.text = "\n".join(lines)
        #: Where a word starts with a dollar sign and is no cell's type: every use of an internal name.
        self.uses: list[tuple[int, int]] = []
        self.strings: list[str] = []
        self.pieces: list[str] = []
        self.names: list[str] = []
        start = 0
        for line in lines:
            if line.startswith("    connect $"):
                raise ValueError(f"a cell's port with an internal name, which its module may rename: {line!r}")
            if _DOLLAR_SETTING.match(line):
                raise ValueError(f"an attribute or a parameter with an internal name: {line!r}")
            for place, word in enumerate(_words(line)):
                if word[0].startswith('"'):
                    self.strings.append(_ESCAPED.sub(r"\1", word[0][1:-1]))
                elif word[0].startswith("$") and not (place == 1 and line.startswith("  cell ")):
                    self.uses.append((start + word.start(), start + word.end()))
            start += len(line) + 1

    def split(self, renamed: set[str]) -> None:
        """Cut the text at every use of one of these names."""
        cut = 0
        for start, end in self.uses:
            if self.text[start:end] in renamed:
                self.pieces.append(self.text[cut:start])
                self.names.append(self.text[start:end])
                cut = end
        self.pieces.append(self.text[cut:])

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
    declared = [line.split(" ") for item in items for line in item.text.split("\n")
                if line.startswith(("  wire ", "  cell "))]
    names = {words[-1] for words in declared if words[-1].startswith("$")}
    for words in declared:
        if words[2] == "wire" and words[-1] in names and _PORT_WORDS.intersection(words[3:-1]):
            raise ValueError(f"a port with an internal name, which another module may use: {words[-1]}")
    quoted = {name for item in items for text in item.strings for name in _QUOTED_NAME.findall(text)}
    if any(_CANONICAL in item.text for item in items):
        raise ValueError(f"the netlist already uses a name with {_CANONICAL}")
    return names - quoted


def _labels(items: list[Item], names: set[str]) -> dict[str, str]:
    """A label per name, refined until each is its own, no round tells more of them apart, or the rounds are used up."""
    uses: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for number, item in enumerate(items):
        for place, name in enumerate(item.names):
            uses[name].append((number, place))
    label = dict.fromkeys(names, "")
    told_apart = 0
    for _ in range(_MAX_ROUNDS):
        if not told_apart < len(set(label.values())) < len(names):
            break
        told_apart = len(set(label.values()))
        prints = [_digest(item.with_names(label.__getitem__)) for item in items]
        label = {name: _digest(" ".join([label[name], *sorted(f"{prints[item]}.{place}" for item, place in where)]))
                 for name, where in uses.items()}
    return label


def _check_renaming(lines: list[str], canonical: dict[str, str], texts: list[str]) -> None:
    """Raise unless `texts` is the module's lines as read, in their order, under this one-for-one renaming.

    This check cuts the words itself, at every space, and uses nothing of Item: one mistake cannot hide in both.
    No string holds a replaced name, so none may be left as a word, and every canonical name put back must give
    the lines that were read.
    """
    original = {new: name for name, new in canonical.items()}
    if len(original) != len(canonical):
        raise ValueError("two internal names have one canonical name")
    put_back = []
    for line in (line for text in texts for line in text.split("\n")):
        words = line.split(" ")
        left = [word for word in words if word in canonical]
        if left:
            raise ValueError(f"a use of {left[0]} was not replaced")
        put_back.append(" ".join(original.get(word, word) for word in words))
    if put_back != lines:
        raise ValueError("the output is not the input under other names")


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
    texts = [item.with_names(canonical.__getitem__) for item in items]
    _check_renaming(lines, canonical, texts)
    return sorted(texts)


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
