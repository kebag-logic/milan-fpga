# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The self-test's mutants of ACMP's timer expiry in its poll (poll_grade.EXPIRY, #1230), each replacing one of its
rules with a plausible defect; selftest_mutants.MUTANTS takes them."""
from __future__ import annotations

from collections.abc import Callable
from unittest.mock import patch

import poll_grade
import scenario
import shape_costs

MUTANTS: dict[str, Callable[[], list]] = {
    "expiry: its frame is an owed frame's (earlier rule)": lambda: [patch.object(
        poll_grade, 'inside', lambda rows, start, end: [])],
    "expiry: its frame makes the poll an owed frame's as well": lambda: [patch.object(
        poll_grade, 'sent', lambda log, marks, call, own, f=poll_grade.sent: f(log, marks, call, []))],
    "expiry: one that sends no frame is the base's": lambda: [patch.object(
        poll_grade, 'outermost', lambda found, f=poll_grade.outermost: [
            item for item in f(found) if item[0] != poll_grade.EXPIRY])],
    'expiry: held without the event that noted it': lambda: [patch.object(
        poll_grade, 'noted', lambda traced, start, end: 0)],
    "expiry: charged an earlier pass's event": lambda: [patch.object(
        poll_grade, 'noted', lambda traced, start, end, f=poll_grade.noted: f(traced, 0, end))],
    "expiry: held to 1x1's cost at every shape": lambda: [patch.object(
        poll_grade, 'expiry_us', lambda shape, f=poll_grade.expiry_us: f(shape_costs.shape(1, scenario.ROOT)))],
    'expiry: held to no cost': lambda: [patch.object(
        poll_grade, 'held', lambda log, n, steps=(), f=poll_grade.held: (lambda r: dict(r, over=[
            o for o in r['over'] if o['kind'] != poll_grade.EXPIRY]))(f(log, n, steps)))],
}
