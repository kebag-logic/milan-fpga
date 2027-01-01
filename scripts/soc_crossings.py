#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Read every clock-domain crossing the SoC sources build with a LiteX part.

The sources are parsed with Python's own parser, so brackets, line breaks and
comments inside a call cannot hide it.

Only the plain form is read: a part under its own name, called with its
arguments written out. A part under another name or named in a text, an
unpacked argument, and a call no reader fits are a ValueError with file and
line, because a shorter list would look complete.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path

SOC_SOURCES = Path("sw/litex")
#: Benches and generated-model builders rebuild a crossing of the product; they
#: do not add one to it.
NOT_PRODUCT = ("test_", "gen_")
#: The one function that wraps LiteX's stream crossing. Its calls are drawn,
#: not the two parts inside it.
STREAM_HELPER = "_axis_dp_cdc"
STREAM_PART = "ClockDomainCrossing"
#: The variable with the datapath's domain, as the helper and its callers name it.
DATAPATH_DOMAIN = "milan_cd"
#: What the helper builds, as source text: the domains in `if to_datapath:`, and those after it.
INTO_DATAPATH = [("'sys'", DATAPATH_DOMAIN)]
OUT_OF_DATAPATH = [(DATAPATH_DOMAIN, "'sys'")]
#: The product's own part for a held word. Its calls are drawn, not the synchronizer inside it.
HELD_WORD = "HeldWordCrossing"
#: Parts of LiteX and Migen that cross a domain and that no source uses yet.
UNKNOWN_PARTS = ("AsyncFIFO", "AsyncFIFOBuffered", "BusSynchronizer", "ElasticBuffer",
                 "PulseSynchronizer")


@dataclass(frozen=True)
class SocCrossing:
    """One call that builds a crossing: the part, what crosses, where to, and its file."""
    kind: str
    name: str
    note: str
    source: str = ""


@dataclass(frozen=True)
class Call:
    """One call in the sources, with the functions and classes around it."""
    node: ast.Call
    scope: tuple[str, ...]
    where: str

    @property
    def part(self) -> str:
        """The called name without its module: `axi.X(...)` and `X(...)` are X."""
        func = self.node.func
        return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")

    def given(self, position: int, keyword: str) -> ast.expr | None:
        """One argument, by its keyword or its position; None if the call leaves it out."""
        named = {given.arg: given.value for given in self.node.keywords}
        if None in named or any(isinstance(node, ast.Starred) for node in self.node.args):
            raise ValueError(f"{self.where}: {self.part} with an unpacked argument")
        at_position = self.node.args[position] if position < len(self.node.args) else None
        return named.get(keyword, at_position)

    def source(self, position: int, keyword: str) -> str:
        """One argument as its source text: a string keeps its quotes, a missing one is empty."""
        node = self.given(position, keyword)
        return ast.unparse(node) if node else ""

    def argument(self, position: int, keyword: str, default: str | None = None) -> str:
        """One argument as plain text."""
        node = self.given(position, keyword)
        if node is not None:
            return plain(node)
        if default is None:
            raise ValueError(f"{self.where}: {self.part} without its argument '{keyword}'")
        return default


def plain(node: ast.expr) -> str:
    """An expression as a reader would name it: a string bare, no `self.`."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return ast.unparse(node).replace("self.", "")


def stream(call: Call) -> SocCrossing:
    """A stream lane between the SoC and the datapath. With any other domain the
    helper may build a wire and no crossing."""
    if call.source(3, "milan_cd") != DATAPATH_DOMAIN:
        raise ValueError(f"{call.where}: {STREAM_HELPER} without the datapath's domain, `{DATAPATH_DOMAIN}`")
    direction = call.given(4, "to_datapath")
    if not (isinstance(direction, ast.Constant) and isinstance(direction.value, bool)):
        raise ValueError(f"{call.where}: the direction of {STREAM_HELPER} is neither True nor False")
    note = "into the datapath" if direction.value else "out of the datapath"
    return SocCrossing("stream", call.argument(1, "name"), note)


def bus(call: Call) -> SocCrossing:
    """An AXI bus, one FIFO per channel. It is named by the function that builds it."""
    kind = "AXI-Lite bus" if call.part.startswith("AXILite") else "AXI bus"
    return SocCrossing(kind, call.scope[0] if call.scope else call.where,
                       f"{call.argument(2, 'cd_from')} to {call.argument(3, 'cd_to')}")


def level(call: Call) -> SocCrossing:
    """A level through a chain of flip-flops. Migen's default target domain is sys."""
    return SocCrossing("MultiReg", call.argument(0, "i"),
                       f"to {call.argument(2, 'odomain', 'sys')}")


def held_word(call: Call) -> SocCrossing:
    """A word that is held still and taken whole, when its flip has passed a synchronizer."""
    return SocCrossing("held word", call.argument(0, "word"),
                       f"to {call.argument(2, 'odomain')}, taken at a flip of {call.argument(1, 'told')}")


def reset(call: Call) -> SocCrossing:
    """A reset that is released in step with the clock of its own domain."""
    return SocCrossing("reset", call.argument(0, "cd"), f"from {call.argument(1, 'async_reset')}")


#: The part that builds a crossing, and how its call is read. The rows come in
#: this order.
READERS = {
    STREAM_HELPER: stream,
    "AXILiteClockDomainCrossing": bus,
    "AXIClockDomainCrossing": bus,
    "MultiReg": level,
    HELD_WORD: held_word,
    "AsyncResetSynchronizer": reset,
}
#: Every name that must appear in its plain form.
PARTS = (*READERS, STREAM_PART, *UNKNOWN_PARTS)


def calls(node: ast.AST, relative: str, scope: tuple[str, ...] = ()) -> Iterator[Call]:
    """Every call below `node`, in source order."""
    for child in ast.iter_child_nodes(node):
        named = isinstance(child, (ast.FunctionDef, ast.ClassDef))
        if isinstance(child, ast.Call):
            yield Call(child, scope, f"{relative}:{child.lineno}")
        yield from calls(child, relative, scope + (child.name,) if named else scope)


def crossing(call: Call) -> SocCrossing | None:
    """The crossing this call builds, or None for any other call."""
    # The synchronizer inside a held word has no row: its arguments are the part's own names, so the row would tell
    # neither the flip nor the domain. The held word's row tells both; test_milan_arm_image.py (A6) checks it.
    if call.part == "MultiReg" and HELD_WORD in call.scope:
        return None
    if call.part in READERS:
        return READERS[call.part](call)
    if call.part == STREAM_PART and STREAM_HELPER in call.scope:
        return None
    if call.part in UNKNOWN_PARTS or call.part.endswith(STREAM_PART):
        raise ValueError(f"{call.where}: {call.part} crosses a clock domain, and "
                         "scripts/soc_crossings.py has no reader for it")
    return None


def refuse_other_names(tree: ast.Module, relative: str) -> None:
    """Stop at a part imported under another name, used without a call, or named in a text.

    A comparison, as in `type(x) is AsyncFIFO`, builds nothing and passes."""
    plain_uses = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    plain_uses |= {id(side) for node in ast.walk(tree) if isinstance(node, ast.Compare)
                   for side in node.comparators}
    for node in ast.walk(tree):
        name = getattr(node, "attr", None) or getattr(node, "id", None)
        if isinstance(node, ast.alias) and node.asname:
            name = node.name
        elif isinstance(node, ast.Constant):
            name = node.value
        if name in PARTS and id(node) not in plain_uses:
            raise ValueError(f"{relative}:{node.lineno}: {name} under another name")


def stream_domains(node: ast.AST, where: str) -> list[tuple[str, str]]:
    """The two domains of every stream part built below `node`, as source text."""
    return [(call.source(1, "cd_from"), call.source(2, "cd_to"))
            for call in calls(node, where) if call.part == STREAM_PART]


def check_helper(tree: ast.Module, relative: str) -> None:
    """Stop unless the stream helper crosses the way its argument `to_datapath` says."""
    for helper in ast.walk(tree):
        if not (isinstance(helper, ast.FunctionDef) and helper.name == STREAM_HELPER):
            continue
        into = [pair for node in helper.body
                if isinstance(node, ast.If) and ast.unparse(node.test) == "to_datapath"
                for pair in stream_domains(node, relative)]
        if into != INTO_DATAPATH or stream_domains(helper, relative) != into + OUT_OF_DATAPATH:
            raise ValueError(f"{relative}:{helper.lineno}: the domains inside {STREAM_HELPER} "
                             "do not follow to_datapath")


def product_sources(root: Path) -> list[Path]:
    """The SoC sources that build the product."""
    return [path for path in sorted((root / SOC_SOURCES).rglob("*.py"))
            if not path.name.startswith(NOT_PRODUCT)]


def soc_crossings(root: Path) -> list[SocCrossing]:
    """Every crossing in the SoC sources below `root`, grouped by its part."""
    found: dict[str, list[SocCrossing]] = {part: [] for part in READERS}
    for path in product_sources(root):
        tree, relative = ast.parse(path.read_text(encoding="utf-8"), str(path)), str(path.relative_to(root))
        refuse_other_names(tree, relative)
        check_helper(tree, relative)
        for call in calls(tree, relative):
            row = crossing(call)
            if row:
                found[call.part].append(replace(row, source=path.name))
    rows = [row for part in READERS for row in found[part]]
    if not rows:
        raise ValueError(f"no clock-domain crossing found below {SOC_SOURCES}")
    return rows
