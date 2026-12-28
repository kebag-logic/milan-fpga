#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Read every clock-domain crossing the SoC sources build with a LiteX part.

The sources are parsed with Python's own parser, so brackets, line breaks and
comments inside a call cannot hide it. A crossing part this file does not know,
or a call it cannot read, is a ValueError: a shorter list would look complete.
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

    def argument(self, position: int, keyword: str, default: str | None = None) -> str:
        """One argument as plain text, by its keyword or its position."""
        for given in self.node.keywords:
            if given.arg == keyword:
                return plain(given.value)
        if position < len(self.node.args):
            return plain(self.node.args[position])
        if default is None:
            raise ValueError(f"{self.where}: {self.part} without its argument '{keyword}'")
        return default


def plain(node: ast.expr) -> str:
    """An expression as a reader would name it: a string bare, no `self.`."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return ast.unparse(node).replace("self.", "")


def stream(call: Call) -> SocCrossing:
    """A stream lane between the SoC and the datapath."""
    direction = call.argument(4, "to_datapath")
    if direction not in ("True", "False"):
        raise ValueError(f"{call.where}: the direction of {STREAM_HELPER} is '{direction}', "
                         "neither True nor False")
    note = "into the datapath" if direction == "True" else "out of the datapath"
    return SocCrossing("stream", call.argument(1, "name"), note)


def bus(call: Call) -> SocCrossing:
    """An AXI bus, one FIFO per channel. It is named by the function that builds it."""
    kind = "AXI-Lite bus" if call.part.startswith("AXILite") else "AXI bus"
    return SocCrossing(kind, call.scope[0] if call.scope else call.where,
                       f"{call.argument(2, 'cd_from')} to {call.argument(3, 'cd_to')}")


def level(call: Call) -> SocCrossing:
    """A level through two flip-flops. Migen's default target domain is sys."""
    return SocCrossing("MultiReg", call.argument(0, "i"),
                       f"to {call.argument(2, 'odomain', 'sys')}")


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
    "AsyncResetSynchronizer": reset,
}


def calls(node: ast.AST, relative: str, scope: tuple[str, ...] = ()) -> Iterator[Call]:
    """Every call below `node`, in source order."""
    for child in ast.iter_child_nodes(node):
        named = isinstance(child, (ast.FunctionDef, ast.ClassDef))
        if isinstance(child, ast.Call):
            yield Call(child, scope, f"{relative}:{child.lineno}")
        yield from calls(child, relative, scope + (child.name,) if named else scope)


def crossing(call: Call) -> SocCrossing | None:
    """The crossing this call builds, or None for any other call."""
    if call.part in READERS:
        return READERS[call.part](call)
    if call.part == STREAM_PART and STREAM_HELPER in call.scope:
        return None
    if call.part in UNKNOWN_PARTS or call.part.endswith(STREAM_PART):
        raise ValueError(f"{call.where}: {call.part} crosses a clock domain, and "
                         "scripts/soc_crossings.py has no reader for it")
    return None


def product_sources(root: Path) -> list[Path]:
    """The SoC sources that build the product."""
    return [path for path in sorted((root / SOC_SOURCES).rglob("*.py"))
            if not path.name.startswith(NOT_PRODUCT)]


def soc_crossings(root: Path) -> list[SocCrossing]:
    """Every crossing in the SoC sources below `root`, grouped by its part."""
    found: dict[str, list[SocCrossing]] = {part: [] for part in READERS}
    for path in product_sources(root):
        tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
        for call in calls(tree, str(path.relative_to(root))):
            row = crossing(call)
            if row:
                found[call.part].append(replace(row, source=path.name))
    rows = [row for part in READERS for row in found[part]]
    if not rows:
        raise ValueError(f"no clock-domain crossing found below {SOC_SOURCES}")
    return rows
