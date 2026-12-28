# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""What the hook harness's self-test must show before it counts as run (#1257).

A process that ends well proves nothing: one that lost its entry point, or whose lists are empty, ends well too. So
each suite gives the name of everything it judged, and verdict() writes the evidence file only when both judged as
many as OWED says.
The docs job's step asks for that file's last line, so a self-test that never started fails there.
"""
from __future__ import annotations

from pathlib import Path

#: The last line of the evidence file. The docs job's step asks for it word by word.
COMPLETE = 'hooks harness self-test: both suites complete'
#: Each suite: how many results it owes, no fewer and no more, and results that must be among them. A new check, mutant
#: or planted defect raises the number, so none can go unseen later.
OWED: dict[str, tuple[int, tuple[str, ...]]] = {
    'hooks_selftest.py': (172, (
        'hooks-order-acmp owes every answer and a comparison', 'a regrade takes only logs of its build',
        'MUTANT coverage: an answer of another type counts (the earlier rule)',
        'MUTANT regrade: a log copied over its own is taken (the earlier rule)')),
    'shared_steps_test.py': (8, ('shared_steps.hpp',)),
}


def unmet(judged: dict[str, dict[str, bool]]) -> list[str]:
    """What the suites' results, each name with whether it held, leave open of OWED."""
    wrong = []
    for suite, (count, names) in OWED.items():
        results = judged.get(suite, {})
        if len(results) != count:
            wrong.append(f'{suite} judged {len(results)} names and owes {count}')
        wrong += [f'{suite} did not judge "{name}"' for name in names if name not in results]
        wrong += [f'{suite}: "{name}" failed' for name, held in results.items() if not held]
    return wrong


def verdict(judged: dict[str, dict[str, bool]], evidence: Path | None) -> int:
    """0 when nothing is unmet, and then the evidence file has every name judged and COMPLETE; 1 with no file."""
    wrong = unmet(judged)
    for line in wrong:
        print('REFUSED', line)
    if evidence:
        evidence.unlink(missing_ok=True)
    if wrong:
        return 1
    if evidence:
        names = [f'{suite}: {name}' for suite, results in judged.items() for name in results]
        evidence.write_text('\n'.join([*names, COMPLETE]) + '\n')
    print(COMPLETE)
    return 0
