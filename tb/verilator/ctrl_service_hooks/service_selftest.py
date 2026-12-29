# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The longest service's part of the hook harness's self-test (#1234), run by hooks_selftest.py.

A path's service is its time less its wait W, but only where the time contains W. Where it does not, taking W off puts
a slow path behind every fast one, and the summary never shows it. So every path with a W is named on one side or the
other, and MUTANTS takes each part of that rule back.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from contextlib import AbstractContextManager
from unittest.mock import patch

import coverage_selftest
import grade
import hooks
import mrpdu_grade
import run
import scenario

CELL = run.cell
HELD_ROW = run.held_row
SERVICE_MS = run.service_ms
#: The clocks of the rows made here, both 100 MHz: the cycles of a millisecond.
SPEC = coverage_selftest.SPEC
MS = 100_000
OWED = mrpdu_grade.PATH
LONGEST = 'the longest service is the worst path'
UNNAMED = 'a path with an unnamed wait stops the run'
WRITTEN = 'a summary cell says the time, the wait and the interval'
JOIN_PATHS = ('srp.domain', 'srp.register_tx.t0', 'srp.register_tx.t1', 'srp.register_tx.t2')


def expect(got: object, want: object) -> None:
    """Fail unless got is what is wanted."""
    if got != want:
        raise AssertionError(f'{got}, not {want}')


def graded(probe: str, ms: float, wait: float = 0.0, family: str = 'srp') -> dict:
    """A path of ms milliseconds as run.py grades it."""
    return run.hook_row(dict(probe=f'{probe}.if0', path=(probe, 0), row='x', interface=0, family=family, ms=ms,
                             cpu_cycles=round(ms * MS), wait_ms=wait), 'x')


def held(ms: float, wait: float) -> dict:
    """A held push as run.py grades it."""
    return HELD_ROW(dict(probe='counters.held.if0', eligible=0, end=round(ms * MS), ms=ms, wait_ms=wait), SPEC)


def owed(ms: int) -> dict:
    """An owed MRPDU as run.py grades it, its path's name and its W from the CPU budget harness's own row: a join timer
    that runs out at cycle 1, and its MRPDU ms milliseconds after its transmit opportunity, cycle 0."""
    log = grade.Log(SPEC['sys_hz'], SPEC['cpu_hz'])
    log.marks, log.entries = [(0, 'save.change')], [(1, 'on_join_timer')]
    with patch.multiple(mrpdu_grade, ticks=lambda _: [0], leave_alls=lambda _: [], begin=lambda *_: 0,
                        commits=lambda *_: [(ms * MS, 0)]):
        row, = mrpdu_grade.rows(grade.Grader(log), scenario.Group('g', save=dict(loaded=True)))
    return run.hook_row(row, 'g')


def summed(rows: list[dict], loaded: bool = False) -> dict:
    """A run's grade with these rows, alone or under the composed load."""
    checks = {name: dict(applied=1, undecided=0, findings=[]) for name in hooks.HOOKS}
    return dict(rows=[dict(r, loaded=loaded, slack_cycles=10**6) for r in rows], checks=checks, refusals=[],
                superseded=[], findings=[], timeouts=[])


def worst(rows: list[dict], loaded: bool) -> tuple[str, float]:
    """The worst path of rows of one hook, and its service."""
    top = run.summary(summed(rows, loaded))[rows[0]['hook']]['worst']['loaded' if loaded else 'alone']
    return top['path'], round(run.service_ms(top), 5)


def check_longest_service() -> None:
    """Alone and under load: a held push of 7 ms, after a wait of 900 ms, is worse than an ALL push of 2 ms; an owed
    MRPDU of 7 ms, whose W widens its bound only, is worse than a path of 2 ms; and a path that contains its W of
    200 ms is not worse than one of 7 ms when it takes 203 ms, and is worse, by its 12 ms, when it takes 212 ms."""
    short, seven = graded('srp.short', 2.0), graded('srp.short', 7.0)
    for loaded in (False, True):
        expect(worst([graded('counters.all', 2.0, family='notify'), held(7.0, 900.0)], loaded), ('counters.held', 7.0))
        expect(worst([short, owed(7)], loaded), (OWED, 7.0))
        for path in JOIN_PATHS:
            expect(worst([seven, graded(path, 203.0, 200.0)], loaded), ('srp.short', 7.0))
            expect(worst([seven, graded(path, 212.0, 200.0)], loaded), (path, 12.0))


def check_unnamed_wait() -> None:
    """A path with a W that hooks.py names on neither side stops the run with its name; without a W it does not."""
    whole = coverage_selftest.grades_of(set(hooks.HOOKS), set(hooks.HOOKS))
    for wait, status in ((0.0, 0), (50.0, 1)):
        rows = [*whole['rows'], dict(graded('srp.malformed', 8.0, wait), slack_cycles=10**6)]
        got, printed = coverage_selftest.run_main(['g'], '', dict(whole, rows=rows))
        named = 'REFUSED: srp.malformed.if0: its path srp.malformed has a W of 50 ms' in printed
        expect((got, named), (status, bool(status)))


def check_cell() -> None:
    """The run's table holds one whole cell of a path with a W, and one of a path without."""
    text = run.table('1x1', SPEC, summed([held(6.9787, 899.37734), graded('maap.probe', 2.5, family='maap')]))
    for cell in ('| 6.979 (20), `counters.held.if0`, W 899.377, 93.6 of the reference 1000 | - |',
                 '| 2.500 (20), `maap.probe.if0`, 497.5 of the reference 500 | - |'):
        expect((cell, cell in text), (cell, True))


def replaced(target: object, name: str, value: object) -> Callable[[], AbstractContextManager]:
    """One rule replaced."""
    return lambda: patch.object(target, name, value)


def cell_edited(pattern: str, by: str) -> Callable[[], AbstractContextManager]:
    """The table's cells with `pattern` replaced."""
    return replaced(run, 'cell', lambda r: re.sub(pattern, by, CELL(r)))


CHECKS: dict[str, Callable[[], None]] = {
    LONGEST: check_longest_service, UNNAMED: check_unnamed_wait, WRITTEN: check_cell}
#: Each mutant: its name, the rule it replaces, and the check that must fail.
MUTANTS: tuple[tuple[str, Callable[[], AbstractContextManager], str], ...] = (
    ('service: W is taken off a held push too (the earlier rule)', replaced(
        run, 'service_ms', lambda r: r['ms'] - r['wait_ms'] if r['path'] == 'counters.held' else SERVICE_MS(r)),
     LONGEST),
    ('service: W is taken off an owed MRPDU too (the earlier rule)', replaced(
        run, 'service_ms', lambda r: r['ms'] - r['wait_ms'] if r['path'] == OWED else SERVICE_MS(r)), LONGEST),
    ('service: W is left in a path that contains it', replaced(run, 'service_ms', lambda r: r['ms']), LONGEST),
    ('service: W is taken off twice', replaced(
        run, 'service_ms', lambda r: 2 * SERVICE_MS(r) - r['ms']), LONGEST),
    ('service: under load W is taken off every path (the earlier rule)', replaced(
        run, 'service_ms', lambda r: r['ms'] - r['wait_ms'] if r['loaded'] else SERVICE_MS(r)), LONGEST),
    ('service: a JoinTime path is named as one without its W', replaced(
        hooks, 'WAIT_NOT_IN_TIME', (*hooks.WAIT_NOT_IN_TIME, 'srp.register_tx.t1')), LONGEST),
    ('service: the owed MRPDUs get another name', replaced(mrpdu_grade, 'PATH', f'{OWED}.join'), LONGEST),
    ('service: an unnamed W is taken off (the earlier rule)', replaced(
        run, 'service_ms', lambda r: r['ms'] - (0.0 if r['path'] in hooks.WAIT_NOT_IN_TIME else r['wait_ms'])),
     UNNAMED),
    ('cell: the wait is left out', cell_edited(r', W [0-9.]+', ''), WRITTEN),
    ('cell: the margin and the interval change places', cell_edited(
        r'(\S+) of the reference (\S+)', r'\2 of the reference \1'), WRITTEN),
)
