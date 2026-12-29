# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The longest service's part of the hook harness's self-test (#1234), run by hooks_selftest.py.

A path's service is its time less its wait W, but only where the time contains W. Where it does not, taking W off puts
a slow path behind every fast one, and the summary never shows it. MUTANTS takes that rule back for each kind of path.
"""
from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from unittest.mock import patch

import hooks
import run

HELD_ROW = run.held_row
#: The clocks of the rows made here, and the bus cycles of 7 ms.
SPEC = {'sys_hz': 100_000_000, 'cpu_hz': 100_000_000}
SEVEN_MS = 700_000
CHECK = 'the longest service is the worst path'


def graded(probe: str, family: str, ms: float, wait: float = 0.0) -> dict:
    """A path of ms milliseconds as run.py grades it."""
    return run.hook_row(dict(probe=f'{probe}.if0', path=(probe, 0), row='x', interface=0, family=family, ms=ms,
                             cpu_cycles=round(ms * 100_000), wait_ms=wait), 'x')


def worst(hook: str, rows: list[dict]) -> tuple[str, float]:
    """The hook's worst path alone, and its service."""
    checks = {name: dict(applied=1, undecided=0, findings=[]) for name in hooks.HOOKS}
    top = run.summary(dict(rows=[dict(r, slack_cycles=0) for r in rows], checks=checks))[hook]['worst']['alone']
    return top['path'], run.service_ms(top)


def check_longest_service() -> None:
    """A held push of 7 ms, after a wait of 900 ms, is worse than an ALL push of 2 ms; an owed MRPDU of 7 ms, whose W
    of 32 ms widens its bound only, is worse than a path of 2 ms; and a path of 203 ms that contains its W of 200 ms
    is not worse than one of 7 ms."""
    held = HELD_ROW(dict(probe='counters.held.if0', eligible=0, end=SEVEN_MS, ms=7.0, wait_ms=900.0), SPEC)
    got = (worst('H-COUNTERS', [graded('counters.all', 'notify', 2.0), held]),
           worst('H-SRP', [graded('srp.short', 'srp', 2.0), graded('mrpdu', 'srp', 7.0, 32.0)]),
           worst('H-SRP', [graded('srp.short', 'srp', 7.0), graded('srp.domain', 'srp', 203.0, 200.0)]))
    if got != (('counters.held', 7.0), ('mrpdu', 7.0), ('srp.short', 7.0)):
        raise AssertionError(str(got))


def rule(paths: tuple[str, ...]) -> Callable[[], AbstractContextManager]:
    """The summary with `paths` as the only ones whose time does not contain W."""
    return lambda: patch.object(hooks, 'TIME_WITHOUT_WAIT', paths)


CHECKS: dict[str, Callable[[], None]] = {CHECK: check_longest_service}
#: Each mutant: its name, the rule it replaces, and the check that must fail.
MUTANTS: tuple[tuple[str, Callable[[], AbstractContextManager], str], ...] = (
    ('service: W is taken off a held push too (the earlier rule)', rule(('mrpdu',)), CHECK),
    ('service: W is taken off an owed MRPDU too (the earlier rule)', rule(('counters.held',)), CHECK),
    ('service: W is left in a path that contains it', rule(('counters.held', 'mrpdu', 'srp.domain')), CHECK),
)
