#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The name map of a verbatim move: where each moved signal of a parent now lives.

Why this exists. When logic moves from a parent into a child instance, its
signals keep their names but gain the instance as a prefix: `pp_ctr_rr_r` in
the parent becomes `u_ctr_arb.pp_ctr_rr_r`. Two tools must know that, and they
must agree: the move proof (scripts/move_proof.sh), which pairs each
old register with its new copy, and the probe-path check
(scripts/probe_paths.py), which finds every bench and tool that still reads the
old name. One file, reviewed once, serves both.

The file is plain text, one row per moved signal:

    # comment lines and blank lines are ignored
    <name in the parent>    <name in the candidate, dot-separated from the parent>

The second column is relative to the same parent module as the first, so
`pp_ctr_rr_r  u_ctr_arb.pp_ctr_rr_r` reads "the parent's pp_ctr_rr_r is now
the parent's u_ctr_arb.pp_ctr_rr_r". Columns are separated by white space.

A name that only some shapes build has a third column, `only:*-split`: the row
names of scripts/move_proof.shapes it is for, separated by commas, in which `*`
stands for any text. Without the column a row is for every shape.
scripts/move_proof/map_shapes.sh reads the column for the move proof. The
probe-path check does not need it: it elaborates several shapes at once.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

#: A SystemVerilog simple identifier, with the index of a generate-loop block
#: (`g_lane[2]`); each dot-separated part of a path is one.
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*(\[\d+\])*")
#: The column of shapes, exactly as scripts/move_proof/map_shapes.sh reads it.
_SHAPES = re.compile(r"only:[A-Za-z0-9_.*-]+(,[A-Za-z0-9_.*-]+)*")


@dataclass(frozen=True)
class Row:
    """One moved signal: its name in the parent, its path in the candidate, and the shapes that build it."""

    old: str
    new: str
    #: The third column as written, `only:...`; empty for a name every shape builds.
    shapes: str = ""


def _check_path(text: str, where: str) -> None:
    """Refuse anything that is not a dot-separated list of identifiers."""
    if not all(_IDENTIFIER.fullmatch(part) for part in text.split(".")):
        raise ValueError(f"{where}: {text!r} is not a dot-separated identifier path")


def parse(text: str, source: str = "<map>") -> list[Row]:
    """Read a map file's text; raise ValueError naming the line of any malformed row."""
    rows: list[Row] = []
    seen: set[str] = set()
    targets: set[str] = set()
    for number, line in enumerate(text.splitlines(), 1):
        fields = line.split("#", 1)[0].split()
        if not fields:
            continue
        where = f"{source}:{number}"
        if len(fields) not in (2, 3):
            raise ValueError(f"{where}: expected two columns, and at most only:SHAPES, found {len(fields)}")
        old, new, shapes = (*fields, "")[:3]
        if shapes and not _SHAPES.fullmatch(shapes):
            raise ValueError(f"{where}: {shapes!r} does not name shapes, as only:*-split does")
        _check_path(old, where)
        _check_path(new, where)
        if old in seen:
            raise ValueError(f"{where}: {old} is mapped twice")
        if new in targets:
            raise ValueError(f"{where}: {new} is the destination of two rows")
        seen.add(old)
        targets.add(new)
        rows.append(Row(old, new, shapes))
    return rows


def read(path: Path) -> list[Row]:
    """Read and check a map file."""
    return parse(path.read_text(), str(path))


def render(rows: list[Row], header: str) -> str:
    """The text of a map file, rows in name order under a one-line header comment."""
    width = max((len(row.old) for row in rows), default=0)
    lines = [f"# {header}"] + [f"{row.old.ljust(width)}  {row.new}  {row.shapes}".rstrip()
                               for row in sorted(rows, key=lambda r: r.old)]
    return "\n".join(lines) + "\n"


def by_prefix(old_names: set[str], new_names: set[str], instance: str) -> list[Row]:
    """The map of a verbatim move into `instance`: every candidate name `instance.x`
    whose `x` is a name the parent had.

    Names the parent did not have (an sv2v temporary, a child port wired to a
    differently named net) are not mapped: there is nothing to pair them with."""
    prefix = instance + "."
    return [Row(name[len(prefix):], name) for name in sorted(new_names)
            if name.startswith(prefix) and name[len(prefix):] in old_names]


@dataclass(frozen=True)
class Names:
    """What a reviewed map is checked against: both sides' names, the parent's
    ports and the instance the logic moved into."""

    old: set[str]
    new: set[str]
    ports: set[str]
    instance: str


def findings(rows: list[Row], derived: list[Row], names: Names) -> list[str]:
    """Why a reviewed map cannot be used; empty when it can.

    Both columns are checked. Every pair the move derives by prefix must be in
    the map exactly: a dropped row leaves its signal unpaired, and a row that
    sends a derived name elsewhere pairs it with a different signal that may
    compute something else. A row the move does not derive is allowed only for
    a name that is gone from the candidate, sent to a name inside the instance
    that no derived row uses. No row may rename a top port, because ports are
    compared as they are."""
    given = {row.old: row.new for row in rows}
    derived_new = {row.new for row in derived}
    problems = []
    for row in derived:
        if row.old not in given:
            problems.append(f"omits {row.old} -> {row.new}, which the move derives")
        elif given[row.old] != row.new:
            problems.append(f"pairs {row.old} with {given[row.old]}, but the move derives {row.new}")
    derived_old = {row.old for row in derived}
    for row in rows:
        problems += _row_findings(row, names)
        if row.old in derived_old:
            continue
        if row.old in names.new:
            problems.append(f"{row.old} -> {row.new} is not derived, and {row.old} still exists in the candidate")
        if row.new in derived_new:
            problems.append(f"{row.new} is already the destination of a derived row")
    return problems


def _row_findings(row: Row, names: Names) -> list[str]:
    """What is wrong with one row on its own: a port, or a name missing from its side or outside the instance."""
    problems = []
    if row.old in names.ports:
        problems.append(f"{row.old} is a top port: ports are compared, never renamed")
    if row.old not in names.old:
        problems.append(f"{row.old} is not a name in the parent")
    if row.new not in names.new:
        problems.append(f"{row.new} is not a name in the candidate")
    if not row.new.startswith(names.instance + "."):
        problems.append(f"{row.new} is not inside {names.instance}")
    return problems
