# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The self-test's mutants of the load's comparison (load_grade.over), of the largest base the held rows allow
(base_bound.py), of the rows the flip check does not hold (flip_grade.now_hold) and of the comparison over the link
layouts (link_layouts.py), each replacing one rule with a plausible defect; selftest_mutants.MUTANTS takes them."""
from __future__ import annotations

import dataclasses
import importlib.util
import json
import tempfile
import types
from collections.abc import Callable
from pathlib import Path
from unittest.mock import patch

import base_bound
import flip_grade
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


def _with(name: str, old: str, new: str) -> list:
    """The function `name` of a copy of link_layouts.py with that one piece of its text replaced. It reads the names of
    link_layouts itself, so what a check replaces there it finds."""
    text = Path(link_layouts.__file__).read_text()
    if text.count(old) != 1:
        raise ValueError(f'link_layouts.py has {text.count(old)} times: {old}')
    with tempfile.TemporaryDirectory() as scratch:
        copy = Path(scratch) / 'planted_layouts.py'
        copy.write_text(text.replace(old, new))
        spec = importlib.util.spec_from_file_location(copy.stem, copy)
        planted = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(planted)
    made = getattr(planted, name)
    return [patch.object(link_layouts, name, types.FunctionType(
        made.__code__, vars(link_layouts), name, made.__defaults__, made.__closure__))]


def _measured_with(old: str, new: str) -> list:
    """measured with one piece of its text replaced."""
    return _with('measured', old, new)


#: Three lines of measured(): the build, a group's run and the grading.
_BUILD = ('            spec = builder.build(place, shape, interfaces, mutation=layout(gap, args.plant), '
          'variant=args.variant)\n')
_RUN = "pool.submit(run.run_group, place, out, g, spec.get('flash_image') or '-')"
_GRADE = '            results, refusals, _ = run.graded(groups, [r.result() for r in runs], spec, out)\n'


def _skipped(line: str, before: str = '') -> str:
    """A line of measured()'s loops, a layout whose call there raises left out."""
    return f'{before}            try:\n    {line}            except RuntimeError:\n                continue\n'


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
    'flip: rows that hold and are not held pass in silence': lambda: [patch.object(
        flip_grade, 'now_hold', lambda point, held: [])],
    'flip: rows said to hold with one of them over its bound': lambda: [patch.object(
        flip_grade, 'now_hold', lambda point, held, f=flip_grade.now_hold: f(
            point, {row: v for row, v in held.items() if not v[2]}))],
    "flip: rows said to hold by those in the design page's table alone": lambda: [patch.object(
        flip_grade, 'now_hold', lambda point, held, f=flip_grade.now_hold: f(
            point, {row: v for row, v in held.items() if row in ('R4', 'first', 'R4L', 'ACMP', 'tx', 'txL')}))],
    'flip: a row without a window counted within its bound': lambda: [patch.object(
        flip_grade, 'unheld_rows', lambda root, point, f=flip_grade.unheld_rows: {
            row: (w, bound, late and w is not None) for row, (w, bound, late) in f(root, point).items()})],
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
    "layouts: every layout's groups run on the first one's image": lambda: _measured_with(
        _RUN, _RUN.replace('place', "args.build_dir.resolve() / 'gap-0'")),
    "layouts: each layout's groups run on its neighbour's image": lambda: _measured_with(
        _RUN, _RUN.replace('place', "args.build_dir.resolve() / f'gap-{(gap + 16) % 128}'")),
    "layouts: every layout given the first one's flash image": lambda: _measured_with(
        _RUN, _RUN.replace('spec.get', '(started[0][1] if started else spec).get')),
    'layouts: a build that fails left out': lambda: _measured_with(_BUILD, _skipped(_BUILD)),
    'layouts: a grading that fails left out': lambda: _measured_with(_GRADE, _skipped(
        _GRADE.replace('[r.result() for r in runs]', 'logs'), '            logs = [r.result() for r in runs]\n')),
    'layouts: a refused run judged by the record before it': lambda: _with(
        'main', "    if record['refused'] or before is None:\n        return 1 if record['refused'] else 0\n"
        '    judged = difference(before, record)\n',
        "    if before is None:\n        return 1 if record['refused'] else 0\n"
        "    judged = difference(before, {**record, 'refused': []})\n"),
    'layouts: a refused run compared all the same, and still ended with 1': lambda: _with(
        'main', "    if record['refused'] or before is None:\n        return 1 if record['refused'] else 0\n"
        '    judged = difference(before, record)\n    print(line(judged))\n    return 1 if red(judged) else 0\n',
        "    if before is None:\n        return 1 if record['refused'] else 0\n"
        "    judged = difference(before, {**record, 'refused': []})\n    print(line(judged))\n"
        "    return 1 if record['refused'] or red(judged) else 0\n"),
    'layouts: a record that does not say what was refused taken': lambda: _with(
        'whole', "if record.get('refused') != []:", "if record.get('refused'):"),
    'layouts: a record whose refusals are null taken': lambda: _with(
        'whole', "if record.get('refused') != []:", "if record.get('refused', True):"),
    'layouts: a record whose plant is null taken': lambda: _with(
        'baseline', "if record.get('plant') != 'none':", "if record.get('plant', '?') not in ('none', None):"),
    'layouts: a record that does not say what was planted taken': lambda: _with(
        'baseline', "if record.get('plant') != 'none':", "if record.get('plant') not in ('none', None):"),
    'layouts: the ledger not raised': lambda: [patch.object(over_ledger, 'raised', lambda ledger, tiles: dict(ledger))],
}
