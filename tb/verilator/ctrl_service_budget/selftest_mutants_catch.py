# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The self-test's mutants of its own verdict on a mutant (selftest_catches.py), each replacing one of its rules with a
plausible defect; selftest_mutants.MUTANTS takes them."""
from __future__ import annotations

from collections.abc import Callable
from unittest.mock import patch

import grade
import selftest_catches
import selftest_held


def _crash_counts(group: Callable[[], list], check: str) -> str | None:
    """escape, any exception a catch."""
    try:
        return None if any(not ok for name, ok, _ in group() if name == check) else 'passes'
    except Exception:  # noqa: BLE001 - the defect
        return None


def _any_counts(group: Callable[[], list], check: str, f: Callable = selftest_catches.escape) -> str | None:
    """escape, whichever check fails."""
    why = f(group, check)
    return why if why and 'before' in why else None if any(not ok for _, ok, _ in group()) else why


def _dummy_row(st: object, lines: list[str], probe: object, f: Callable = selftest_held.read) -> tuple:
    """selftest_held.read, a refusal an empty log and a row without its fields."""
    try:
        return f(st, lines, probe)
    except grade.Refusal as error:
        return grade.parse(st.synthetic([]), st.SYS_HZ, st.CPU_HZ), dict(refused=str(error))


MUTANTS: dict[str, Callable[[], list]] = {
    'catch: an exception is a catch (earlier rule)': lambda: [patch.object(selftest_catches, 'escape', _crash_counts)],
    'catch: any failing check is a catch (earlier rule)': lambda: [patch.object(
        selftest_catches, 'escape', _any_counts)],
    'catch: a refusal of a valid record is a row that fails its check (earlier rule)': lambda: [patch.object(
        selftest_held, 'read', _dummy_row)],
    "catch: a group's SystemExit ends the self-test (earlier rule)": lambda: [patch.object(
        selftest_catches, 'checks_of', lambda group: group())],
    "catch: a mutant's missing row passes": lambda: [patch.object(
        selftest_catches, 'unnamed', lambda rows, mutants, checks, f=selftest_catches.unnamed: [
            line for line in f(rows, mutants, checks) if '0 rows' not in line])],
    "catch: the first of several checks whose names begin so is taken": lambda: [patch.object(
        selftest_catches, 'the_check', lambda text, checks: next((c for c in checks if c.startswith(text)), None))],
}
