# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The self-test's mutants of the load's comparison (load_grade.over), of the largest base the held rows allow
(base_bound.py) and of the comparison over the link layouts (link_layouts.py), each replacing one rule with a plausible
defect; selftest_mutants.MUTANTS takes them."""
from __future__ import annotations

import dataclasses
from collections.abc import Callable
from unittest.mock import patch

import base_bound
import link_layouts
import load_grade
import over_ledger


def _first_row_named(root: object, point: str, f: Callable = base_bound.largest) -> base_bound.Bound:
    """largest, the row that binds always R4."""
    return f(root, point)._replace(row='R4')


MUTANTS: dict[str, Callable[[], list]] = {
    'load: compared before it is rounded': lambda: [patch.object(load_grade, 'over', lambda total, top: total > top)],
    'load: rounded down': lambda: [patch.object(
        load_grade, 'over', lambda total, top: int(total * 100 + 1e-9) > round(top * 100))],
    'base: a statement over the held rows passes': lambda: [patch.object(
        base_bound, 'findings', lambda *a, **k: [])],
    'base: a statement at the largest base refused': lambda: [patch.object(
        base_bound, 'findings', lambda root, points=base_bound.POINTS, stated=None, f=base_bound.findings: f(
            root, points, {p: us + base_bound.STEP_US for p, us in (stated or {}).items()}))],
    'base: the row that binds not named': lambda: [patch.object(base_bound, 'largest', _first_row_named)],
    'layouts: judged by the dearest pair': lambda: [patch.object(
        link_layouts, 'red', lambda d: d.highest > d.most)],
    'layouts: a dearer change passes': lambda: [patch.object(link_layouts, 'red', lambda d: False)],
    'layouts: before less after': lambda: [patch.object(
        link_layouts, 'difference', lambda a, b, f=link_layouts.difference: f(b, a))],
    'layouts: records of two arms compared': lambda: [patch.object(
        link_layouts, 'difference', lambda a, b, f=link_layouts.difference: f(a, {**b, 'variant': a['variant']}))],
    'layouts: every layout the same image': lambda: [patch.object(
        link_layouts, 'layout', lambda gap, plant='none', f=link_layouts.layout: f(0, plant))],
    "layouts: a layout's space held to the product's entry": lambda: [patch.object(
        link_layouts, 'layout', lambda gap, plant='none', f=link_layouts.layout: f(gap, plant) if gap == 0 else
        dataclasses.replace(f(gap, plant), over=0.0))],
    'layouts: the ledger not raised': lambda: [patch.object(over_ledger, 'raised', lambda ledger, tiles: dict(ledger))],
}
