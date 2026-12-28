# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""What the hook harness's self-test must show before it counts as run (#1257).

A process that ends well proves nothing: one that lost its entry point, or a test, ends well too. So each suite has a
list of the names it must judge, one a line and sorted, and verdict() says COMPLETE only when it judged just those.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
#: The evidence file's last line, which the docs job's step asks for word by word.
COMPLETE = 'hooks harness self-test: both suites complete'
#: Each suite's list of names.
NAMES = {'hooks_selftest.py': HERE / 'hooks_selftest_names.txt',
         'shared_steps_test.py': HERE.parent / 'ctrl_service_budget/shared_steps_test_names.txt'}


def unmet(judged: dict[str, list[tuple[str, bool]]]) -> list[str]:
    """How the results of the suites, each a name and whether it held, differ from their lists."""
    wrong = []
    for suite, listed in NAMES.items():
        expected, results = set(listed.read_text().splitlines()), judged.get(suite, [])
        times = Counter(name for name, _ in results)
        wrong += [f'{suite}: missing: {name}' for name in sorted(expected - set(times))]
        wrong += [f'{suite}: not in {listed.name}: {name}' for name in sorted(set(times) - expected)]
        wrong += [f'{suite}: judged {n} times: {name}' for name, n in times.items() if n > 1]
        wrong += [f'{suite}: failed: {name}' for name, held in results if not held]
    return wrong


def verdict(judged: dict[str, list[tuple[str, bool]]], evidence: Path | None) -> int:
    """0 when nothing is unmet, and then the evidence file says COMPLETE; else 1, and it is empty."""
    wrong = unmet(judged)
    print('\n'.join(f'REFUSED {line}' for line in wrong) or COMPLETE)
    if evidence:
        evidence.write_text('' if wrong else COMPLETE + '\n')
    return 1 if wrong else 0
