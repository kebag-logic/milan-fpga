# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The self-test's mutants of ACMP's timer expiry in its poll (poll_grade.EXPIRY, #1230) and of what a log lacks to
hold a cost (poll_grade.MISSING, log_proof.py, spans.hpp), each replacing one of their rules with a plausible defect;
selftest_mutants.MUTANTS takes them."""
from __future__ import annotations

from collections.abc import Callable
from unittest.mock import patch

import grade
import log_proof
import poll_grade
import scenario
import selftest_proof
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


def _record_taken(words: str) -> Callable[[], list]:
    """refused(), without the faults that say those words: such a record is taken for a send."""
    return lambda: [patch.object(log_proof, 'refused', lambda ch, header, room, f=log_proof.refused: (
        lambda why: '' if words in why else why)(f(ch, header, room)))]


def _lines_kept(words: str) -> Callable[[], list]:
    """lines_lost(), without the refusals that say those words."""
    return lambda: [patch.object(log_proof, 'lines_lost', lambda group, text, f=log_proof.lines_lost: [
        line for line in f(group, text) if words not in line])]


def _header(text: str, defect: str) -> Callable[[], list]:
    """spans.hpp with that text, there once, replaced."""
    def planted(f: Callable[[], str] = selftest_proof.spans_header) -> str:
        """The planted header."""
        header = f()
        if header.count(text) != 1:
            raise RuntimeError(f'{text!r} is {header.count(text)} times in spans.hpp')
        return header.replace(text, defect)
    return lambda: [patch.object(selftest_proof, 'spans_header', planted)]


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
    "expiry: outside every pass's polls, held to nothing (earlier rule)": _unsaid('outside every'),
    "polls: that did not return, held to nothing (earlier rule)": _unsaid('did not return'),
    "polls: the log's last pass's, excused where they did not return": lambda: [patch.object(
        poll_grade, 'halves', lambda traced, whole, f=poll_grade.halves: f(
            dict(traced, **{poll_grade.FIRST: traced.get(poll_grade.FIRST, [])[:-1]}), whole))],
    'polls: a last poll without its first, held to nothing': _unsaid('without its first'),
    'polls: a group with no pass whose polls returned is taken (earlier rule)': lambda: [patch.object(
        poll_grade, 'unheld', lambda results: [])],
    'log: one that lost a line is taken (earlier rule)': _lines_kept('before its summary'),
    'log: one whose testbench lost a traced call is taken (earlier rule)': _lines_kept('not seen to return'),
    'log: one that states no number of lines gets a verdict (earlier rule)': _lines_kept('for comparison only'),
    'log: a short span line is passed over (earlier rule)': lambda: [patch.object(
        grade, 'parse', lambda text, sys_hz, cpu_hz, f=grade.parse: f(
            '\n'.join(line for line in text.splitlines() if line.split()[0] != 'SPAN' or len(line.split()) == 6),
            sys_hz, cpu_hz))],
    'log: the last idle passes are cut ones whatever the testbench (earlier rule)': lambda: [patch.object(
        grade, 'parse', lambda text, sys_hz, cpu_hz, f=grade.parse: f(
            text.replace('SUMMARY lines=', 'SUMMARY held='), sys_hz, cpu_hz))],
    'span: ends behind the instruction before its entry (earlier rule)': _header(
        '        for (std::size_t s = 0; s < n; ++s) {\n',
        '        static std::uint32_t before = 0, at = 0;\n        before = at;\n        at = pc;\n'
        '        ra = before + 4u;\n        for (std::size_t s = 0; s < n; ++s) {\n'),
    'span: one entered again before its return is not lost (earlier rule)': _header('lost_ += call.active;', ''),
    'span: one still open at the end is not lost': _header('return lost_ + static_cast<std::uint64_t>(open);',
                                                           'return lost_ + 0 * static_cast<std::uint64_t>(open);'),
    'record: one shorter than a frame is a send (earlier rule)': _record_taken('its length is'),
    'record: one of another kind is a send (earlier rule)': _record_taken('its kind is'),
    'record: one with a reserved bit set is a send (earlier rule)': _record_taken('its reserved bits'),
    'record: one its head cuts is a send (earlier rule)': _record_taken('its head'),
    'record: one for an interface the image lacks is a send (earlier rule)': lambda: [patch.object(
        log_proof, 'refuse_interfaces', lambda log, group, interfaces: None)],
    'polls: a head write that sends nothing is a send (earlier rule)': lambda: [patch.object(
        poll_grade, 'committed', _head_writes)],
    "stated: a head write that sends nothing is a build's second frame (earlier rule)": lambda: [patch.object(
        poll_grade, 'committed', _head_writes)],
}
