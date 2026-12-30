# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The self-test's mutants of the load's comparison (load_grade.over), of the largest base the held rows allow
(base_bound.py) and of the comparison over the link layouts (link_layouts.py), each replacing one rule with a plausible
defect; selftest_mutants.MUTANTS takes them."""
from __future__ import annotations

import dataclasses
import importlib.util
import json
import tempfile
from collections.abc import Callable
from pathlib import Path
from unittest.mock import patch

import base_bound
import link_layouts
import load_grade
import over_ledger


def _first_row_named(root: object, point: str, f: Callable = base_bound.largest) -> base_bound.Bound:
    """largest, the row that binds always R4."""
    return f(root, point)._replace(row='R4')


def _a_step_off(steps: int) -> list:
    """largest, its base so many steps off."""
    def off(root: object, point: str, f: Callable = base_bound.largest) -> base_bound.Bound:
        """largest, off."""
        found = f(root, point)
        return found._replace(base_us=found.base_us + steps * base_bound.STEP_US)
    return [patch.object(base_bound, 'largest', off)]


def _refusals_unread(record: dict, f: Callable = link_layouts.whole) -> dict:
    """whole, a refused run's record taken."""
    return f({**record, 'refused': []})


def _measured_with(old: str, new: str) -> list:
    """measured of a copy of link_layouts.py with that one piece of its text replaced."""
    text = Path(link_layouts.__file__).read_text()
    if text.count(old) != 1:
        raise ValueError(f'link_layouts.py has {text.count(old)} times: {old}')
    with tempfile.TemporaryDirectory() as scratch:
        copy = Path(scratch) / 'planted_layouts.py'
        copy.write_text(text.replace(old, new))
        spec = importlib.util.spec_from_file_location(copy.stem, copy)
        planted = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(planted)
    return [patch.object(link_layouts, 'measured', planted.measured)]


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
    'base: the largest base a step too high': lambda: _a_step_off(1),
    'base: the largest base a step too low': lambda: _a_step_off(-1),
    'load: the compute of 32x32/2if for 0.80': lambda: [patch.object(load_grade, 'TARGET', 0.80)],
    "layouts: the cheapest group's base": lambda: [patch.object(
        link_layouts, 'dearest', lambda results, f=link_layouts.dearest: min(f([r]) for r in results))],
    "layouts: the first group's base": lambda: [patch.object(
        link_layouts, 'dearest', lambda results, f=link_layouts.dearest: f(results[:1]))],
    'layouts: judged by the dearest pair': lambda: [patch.object(
        link_layouts, 'red', lambda d: d.highest > d.most)],
    'layouts: a dearer change passes': lambda: [patch.object(link_layouts, 'red', lambda d: False)],
    'layouts: twice the bound': lambda: [patch.object(link_layouts, 'DEARER', 0.02)],
    'layouts: a run compared with its own record': lambda: [patch.object(link_layouts, 'baseline', lambda before, out: (
        json.loads(before.read_text()) if before else None))],
    "layouts: a refused run's record compared": lambda: [patch.object(link_layouts, 'whole', _refusals_unread)],
    'layouts: before less after': lambda: [patch.object(
        link_layouts, 'difference', lambda a, b, f=link_layouts.difference: f(b, a))],
    'layouts: records of two arms compared': lambda: [patch.object(
        link_layouts, 'difference', lambda a, b, f=link_layouts.difference: f(a, {**b, 'variant': a['variant']}))],
    'layouts: every layout the same image': lambda: [patch.object(
        link_layouts, 'layout', lambda gap, plant='none', f=link_layouts.layout: f(0, plant))],
    "layouts: a layout's space held to the product's entry": lambda: [patch.object(
        link_layouts, 'layout', lambda gap, plant='none', f=link_layouts.layout: f(gap, plant) if gap == 0 else
        dataclasses.replace(f(gap, plant), over=0.0))],
    "layouts: the own layout by the record's order": lambda: [patch.object(
        link_layouts, 'difference', lambda a, b, f=link_layouts.difference: f(a, b)._replace(
            own=next(b['base'][gap] - base for gap, base in a['base'].items())))],
    'layouts: refusals not taken into the record': lambda: _measured_with(
        "            record['refused'] += [f'layout {gap}: {r}' for r in refusals]\n", ''),
    "layouts: each layout's refusals replace the ones before": lambda: _measured_with(
        "record['refused'] += [", "record['refused'] = ["),
    'layouts: the record says no planted change': lambda: _measured_with('plant=args.plant,', "plant='none',"),
    'layouts: the record says no arm': lambda: _measured_with(
        'record = dict(point=args.point, variant=args.variant,', "record = dict(point=args.point, variant='none',"),
    'layouts: the image built without its arm': lambda: _measured_with(
        'mutation=layout(gap, args.plant), variant=args.variant)', "mutation=layout(gap, args.plant), variant='none')"),
    'layouts: the record says 8x8/2if at every point': lambda: _measured_with(
        'record = dict(point=args.point,', "record = dict(point='8x8',"),
    "layouts: a failed simulator's group left out": lambda: _measured_with(
        '[r.result() for r in runs]', '[r.result() for r in runs if not r.exception()]'),
    'layouts: an unknown group beside a good one taken': lambda: _measured_with(
        'if len(groups) != len(names):', 'if not groups:'),
    "layouts: only the first group's results recorded": lambda: _measured_with(
        "record['base'][str(gap)] = dearest(results)", "record['base'][str(gap)] = dearest(results[:1])"),
    'layouts: the ledger not raised': lambda: [patch.object(over_ledger, 'raised', lambda ledger, tiles: dict(ledger))],
}
