# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The self-test's mutants of ACMP's timer expiry in its poll (poll_grade.EXPIRY, #1230) and of what a log lacks to
hold a cost (poll_grade.MISSING), each replacing one of their rules with a plausible defect; selftest_mutants.MUTANTS
takes them."""
from __future__ import annotations

from collections.abc import Callable
from unittest.mock import patch

import grade
import poll_grade
import scenario
import shape_costs


def _unsaid(words: str) -> Callable[[], list]:
    """held(), without its findings of missing evidence that say those words."""
    return lambda: [patch.object(poll_grade, 'held', lambda log, n, steps=(), f=poll_grade.held: (
        lambda r: dict(r, over=[o for o in r['over'] if words not in o.get('what', '')]))(f(log, n, steps)))]


def _head_writes(log: grade.Log) -> dict[int, list[int]]:
    """committed, every head write a commit, whether it sent a frame or not."""
    out: dict[int, list[int]] = {}
    for cycle, ch, _ in sorted(log.commits):
        out.setdefault(ch, []).append(cycle)
    return out


MUTANTS: dict[str, Callable[[], list]] = {
    "expiry: its frame is an owed frame's (earlier rule)": lambda: [patch.object(
        poll_grade, 'expiries', lambda traced, start=-1, end=poll_grade.END: [])],
    "expiry: its frame makes the poll an owed frame's as well": lambda: [patch.object(
        poll_grade, 'sent', lambda log, marks, call, own, f=poll_grade.sent: f(log, marks, call, []))],
    "expiry: one that sends no frame is the base's": lambda: [patch.object(
        poll_grade, 'outermost', lambda found, f=poll_grade.outermost: [
            item for item in f(found) if item[0] != poll_grade.EXPIRY])],
    'expiry: held without the event that noted it': lambda: [patch.object(
        poll_grade, 'noted', lambda traced, start, end, f=poll_grade.noted: [0 for _ in f(traced, start, end)])],
    "expiry: charged an earlier pass's event": lambda: [patch.object(
        poll_grade, 'noted', lambda traced, start, end, f=poll_grade.noted: f(traced, 0, end))],
    "expiry: held to 1x1's cost at every shape": lambda: [patch.object(
        poll_grade, 'expiry_us', lambda shape, f=poll_grade.expiry_us: f(shape_costs.shape(1, scenario.ROOT)))],
    'expiry: held to no cost': lambda: [patch.object(
        poll_grade, 'held', lambda log, n, steps=(), f=poll_grade.held: (lambda r: dict(r, over=[
            o for o in r['over'] if o['kind'] != poll_grade.EXPIRY]))(f(log, n, steps)))],
    'expiry: served without an event to have noted it, at no more cost (earlier rule)': _unsaid('have noted them'),
    'expiry: two in one pass, each charged the lightest event': lambda: [patch.object(
        poll_grade, 'noted', lambda traced, start, end, f=poll_grade.noted: (
            lambda calls: [min(calls)] * len(calls) if calls else [])(f(traced, start, end)))],
    "expiry: only a poll's first is an item": lambda: [patch.object(
        poll_grade, 'expiries', lambda traced, start=-1, end=poll_grade.END, f=poll_grade.expiries: (
            f(traced, start, end)[:1]))],
    "expiry: in polls the log's end cut, held to nothing (earlier rule)": lambda: [patch.object(
        poll_grade, 'unreturned', lambda traced, whole: [])],
    "polls: that the log's end cut, excused whatever the script waited for": lambda: [patch.object(
        poll_grade, 'cut_short', lambda steps: True)],
    "expiry: outside every pass's polls, held to nothing (earlier rule)": _unsaid('outside every'),
    "polls: that did not return, held to nothing (earlier rule)": _unsaid('did not return'),
    'polls: a group with no pass whose polls returned is taken (earlier rule)': lambda: [patch.object(
        poll_grade, 'unheld', lambda results: [])],
    'polls: a last pass left open is not said (earlier rule)': lambda: [patch.object(
        poll_grade, 'left_open', lambda results: [])],
    'polls: a head write that sends nothing is a send (earlier rule)': lambda: [patch.object(
        poll_grade, 'committed', _head_writes)],
    "stated: a head write that sends nothing is a build's second frame (earlier rule)": lambda: [patch.object(
        poll_grade, 'committed', _head_writes)],
}
