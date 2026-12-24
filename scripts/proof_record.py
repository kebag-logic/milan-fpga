#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Read the design record `syn/yosys/run.sh --emit <top>` prints.

Why this exists. The proof tools describe a design the way the open-synthesis
gate builds it: one top, its defines, include directories and sources, as
`run.sh --emit` prints them. Every tool that elaborates a design reads that
record here, so all of them read it alike.
"""

from __future__ import annotations

from dataclasses import dataclass


class Refused(Exception):
    """The input cannot be used as evidence; the message says why."""


@dataclass(frozen=True)
class Side:
    """One design: the record of one checkout, and the modules kept as logic."""

    label: str
    top: str
    defines: tuple[str, ...]
    incdirs: tuple[str, ...]
    sources: tuple[str, ...]
    keep: tuple[str, ...] = ()


def parse_record(text: str, label: str) -> Side:
    """A `run.sh --emit` record: top=, define=, incdir=, derived= and src= lines."""
    values: dict[str, list[str]] = {"top": [], "define": [], "incdir": [], "src": []}
    for line in text.splitlines():
        key, _, value = line.partition("=")
        key = "src" if key == "derived" else key
        if key in values and value:
            values[key].append(value)
    if len(values["top"]) != 1 or not values["src"]:
        raise Refused(f"{label}: a record needs exactly one top= line and at least one source")
    sources = tuple(dict.fromkeys(values["src"]))
    return Side(label, values["top"][0], tuple(values["define"]), tuple(values["incdir"]), sources)
