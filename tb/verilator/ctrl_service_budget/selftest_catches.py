# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Each mutant of the grader's self-test held to the check it names in README.md's table, "Mutant | Caught by".

A mutant is caught only when the check it names runs and fails. Only that check's group runs under it. An exception is
no catch, whether Python's own (a mutant with an outdated parameter) or the grader's refusal of a log no check expected
it to refuse: the named check never answered, so the self-test fails. So does a mutant with no row, a row with no
mutant, and a row that names no check. A row may give a check by the beginning of its name, if no other check's name
begins so."""
from __future__ import annotations

import contextlib
import re
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from unittest.mock import patch

import held

#: This directory's page. Joined from parts, since ci_scope.py reads the bare name as the root README.
README = Path(__file__).resolve().parent / ('README' + '.md')
HEADER = '| Mutant | Caught by |'
Check = tuple[str, bool, str]
Group = Callable[[], list[Check]]


def named(text: str) -> list[tuple[str, str]]:
    """The table's rows, (mutant, the check it names), in order."""
    lines = text.splitlines()
    rows = []
    for line in lines[lines.index(HEADER) + 2:]:
        if not line.startswith('|'):
            break
        mutant, check = (cell.strip().replace(r'\|', '|') for cell in re.split(r'(?<!\\)\|', line)[1:-1])
        rows.append((mutant, check))
    return rows


def the_check(text: str, checks: Iterable[str]) -> str | None:
    """The check of that name, or the one whose name begins with it; None for none and for several."""
    names = [check for check in checks if check.startswith(text)]
    return text if text in names else names[0] if len(names) == 1 else None


def unnamed(rows: list[tuple[str, str]], mutants: Iterable[str], checks: Iterable[str]) -> list[str]:
    """What the table gets wrong: the mutants without exactly one row, the rows without a mutant or a check."""
    listed, mutants, checks = [mutant for mutant, _ in rows], list(mutants), list(checks)
    return [*(f'{mutant}: {listed.count(mutant)} rows in {README.name}' for mutant in mutants
              if listed.count(mutant) != 1),
            *(f'{mutant}: a row in {README.name} and no mutant' for mutant in listed if mutant not in mutants),
            *(f'{mutant}: names no single check: {check}' for mutant, check in rows if not the_check(check, checks))]


def checks_of(group: Group) -> list[Check]:
    """The group's checks. One that ends the run by SystemExit is an error, or its status would be the self-test's."""
    try:
        return group()
    except SystemExit as error:
        raise RuntimeError(f'a group ended the run by SystemExit {error.code}') from error


def escape(group: Group, check: str) -> str | None:
    """Why the mutant now in place is not caught by that check of the group, or None when it is."""
    try:
        results = {name: ok for name, ok, _ in checks_of(group)}
    except Exception as error:  # noqa: BLE001 - whatever ended the group, its check gave no verdict
        return f'{type(error).__name__} before its check answered: {error}'
    if check not in results:
        return 'its check did not run'
    return 'its check passes' if results[check] else None


def run_all(groups: Iterable[Group], mutants: Mapping[str, Callable[[], list]]) -> int:
    """Every check, then every mutant against the check README.md names for it; the exit status."""
    failures, home = 0, {}
    for group in groups:
        for name, ok, detail in checks_of(group):
            print(f'{"PASS" if ok else "FAIL"}: {name}' + ('' if ok else f': {detail[:300]}'))
            failures += not ok
            home[name] = group
    rows = named(README.read_text())
    for line in unnamed(rows, mutants, home):
        print(f'FAIL: {line}')
        failures += 1
    judge = escape   # kept, since a mutant may replace it
    for mutant, text in rows:
        check = the_check(text, home)
        if mutant not in mutants or check is None:
            continue

        def under(patches: Callable[[], list] = mutants[mutant], group: Group = home[check]) -> list[Check]:
            """The group's checks with the mutant in place."""
            with contextlib.ExitStack() as stack:
                for patch in patches():
                    stack.enter_context(patch)
                return group()
        why = judge(under, check)
        print(f'MUTANT {"ESCAPED" if why else "caught"}: {mutant}: {check}' + (f': {why[:300]}' if why else ''))
        failures += why is not None
    print(f'self-test: {failures} failures')
    return 1 if failures else 0


def _raising(error: Exception) -> Group:
    """A group that ends in that exception."""
    def group() -> list[Check]:
        """Raise it."""
        raise error
    return group


def _refused(refusal: type[Exception]) -> Callable[..., tuple]:
    """held.release, every held record refused."""
    def release(*_: object) -> tuple:
        """Refuse it."""
        raise refusal('a valid held record')
    return release


def catch_checks(refusal: type[Exception], markers: Group) -> list[Check]:
    """escape and the table's reading, on synthetic groups and rows, and on the marker group (selftest.marker_checks)
    with the grader refusing the valid records of its held cases."""
    with patch.object(held, 'release', _refused(refusal)):
        valid = escape(markers, "a held record's commit belongs to its own held frame, measured from its last byte")
    try:
        ended = [escape(_raising(SystemExit(status)), 'named') for status in (0, 1)]
    except SystemExit as error:
        ended = [f'the self-test ended with status {error.code}']
    red, green = ('named', False, ''), ('named', True, '')
    other = ('another', False, '')
    crashes = [TypeError('t'), NameError('n'), AttributeError('a'), KeyError('k'), refusal('r')]
    ends = [escape(_raising(error), 'named') for error in crashes]
    verdicts = [escape(lambda rows=rows: rows, 'named') for rows in ([red], [red, other], [green, other], [other])]
    table = '\n'.join(('text', HEADER, '|---|---|', '| a | one |', r'| b \| c | two |', '', '| d | three |'))
    rows = named(table)
    return [('a mutant that ends its group in an exception is not caught, a refusal of the grader included',
             all(why and why.startswith(type(error).__name__) for why, error in zip(ends, crashes)), str(ends)),
            ('a mutant whose refusal of a valid held record ends the group is not caught',
             valid == f'{refusal.__name__} before its check answered: a valid held record', str(valid)),
            ('a group that ends the run by SystemExit is an error, not the self-test\'s own status',
             ended == [f'RuntimeError before its check answered: a group ended the run by SystemExit {status}'
                       for status in (0, 1)], str(ended)),
            ('a mutant is caught by the check it names alone', verdicts[:2] == [None, None] and all(verdicts[2:]),
             str(verdicts)),
            ("the table's rows are read to its end, an escaped bar kept", rows == [('a', 'one'), ('b | c', 'two')],
             str(rows)),
            ("a row may give the beginning of a check's name, if only one begins so",
             [the_check(text, ['one', 'only', 'on']) for text in ('one', 'onl', 'on', 'o', 'two')]
             == ['one', 'only', 'on', None, None], ''),
            ('a mutant has one row, a row a mutant and a check that exists',
             not unnamed(rows, ['a', 'b | c'], ['one', 'two']) and
             [len(unnamed(*case)) for case in ((rows, ['a', 'b | c', 'd'], ['one', 'two']),
                                               ([*rows, rows[0]], ['a', 'b | c'], ['one', 'two']),
                                               (rows, ['a'], ['one', 'two']), (rows, ['a', 'b | c'], ['one']))]
             == [1, 1, 1, 1], str(rows))]
