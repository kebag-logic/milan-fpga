#!/usr/bin/env python3
"""admission_plants.py - plant defects of THE ADMISSION into copies of the firmware tree and grade the port arm.

Purpose: an independent check that the port arm's tests (L29, L29b, L29c) can see each defect.
  - the repository's own table (loop_admission_mutants.py) is graded by the repository's own rule: the named test
    must fail on the named words;
  - the reviewer's plants below are graded by whether the arm fails on any THE ADMISSION test at all, and the
    line that caught each is printed, so an escape is visible as ESCAPED.

Inputs:  TREE     a checkout whose sw/firmware/ctrl/test drivers plant and build (never edited: plants go to copies)
         SCRATCH  an empty directory for the copies and builds
         JOBS     how many plants to build at once
         NAME...  optional: only these plants
Output:  one line per plant on stdout: its name, CAUGHT or ESCAPED, the arm's exit code and its first [FAIL] lines.
Run:     python3 admission_plants.py TREE SCRATCH JOBS [NAME...]
"""
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

if len(sys.argv) < 4:
    sys.exit(__doc__)
TREE, SCRATCH, JOBS = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), int(sys.argv[3])
ONLY = set(sys.argv[4:])
TEST_DIR = TREE / 'sw/firmware/ctrl/test'
sys.path[:0] = [str(TEST_DIR), str(TREE / 'sw/firmware/gtest')]
import ctrl_arms  # noqa: E402
import ctrl_mutants  # noqa: E402
import fw_gtest  # noqa: E402
import loop_admission_mutants  # noqa: E402
from ctrl_build import CTRL, Tree  # noqa: E402
from ctrl_mutant import Mutant  # noqa: E402

LOOP_C = 'loop/ctrl_loop.c'
ANY = ''  # a reviewer plant names no test: any failing check of the arm is shown
TAKE = 'work += service_rx(l, ch, due, l->deadline, false);'
GIVE = '\t\tl->rx_cap = due;\n'
GATE = '\tif (open) {\n\t\tconst uint32_t cap = l->rx_cap;'
#: The reviewer's plants: (name, file, old text, new text, what the defect is).
REVIEWER = (
    ('rv-cap-not-given', LOOP_C, '\t\tl->rx_cap = due;\n', '',
     'the stated take runs on whatever cap the rotation left, not on its due'),
    ('rv-deadline-not-kept', LOOP_C, '\tl->deadline = deadline;\n', '',
     "the pass's deadline never reaches the admission"),
    ('rv-boundary-refused', LOOP_C, '(int32_t)(l->deadline - now - l->rx[ch].cost_us) < 0',
     '(int32_t)(l->deadline - now - l->rx[ch].cost_us) <= 0',
     'a record whose cost is exactly what the pass has left is refused'),
    ('rv-boundary-admitted-one-over', LOOP_C, '(int32_t)(l->deadline - now - l->rx[ch].cost_us) < 0',
     '(int32_t)(l->deadline - now - l->rx[ch].cost_us) < -1',
     'a record one microsecond dearer than what the pass has left is started'),
    ('rv-stated-never', LOOP_C, '\treturn l->rx[ch].cost_us != 0u;\n', '\t(void)l;\n\t(void)ch;\n\treturn false;\n',
     'no channel is ever seen as stated: it stays in the rotation'),
    ('rv-admits-unstated', LOOP_C, '\t\tif (l->rx[ch].cost_us != 0u && l->clock != NULL) {\n',
     '\t\tif (l->clock != NULL) {\n', 'the admission is read for channels that state no cost'),
    ('rv-bit-cleared-at-due', LOOP_C, TAKE,
     TAKE + '\n\t\t\t\tif (!mbx_rx_waiting(ch, mbx_rx_mark(ch))) {\n\t\t\t\t\tl->rx_left &= ~(1u << ch);\n\t\t\t\t}',
     "a take of the full due that emptied the ring clears its bit, so THE DRAIN's channel runs in the same pass"),
    ('rv-open-after-rotation', LOOP_C, '\tif (open) {\n\t\tconst uint32_t cap = l->rx_cap;',
     '\t(void)open;\n\tif (l->rx_left == 0u) {\n\t\tconst uint32_t cap = l->rx_cap;',
     'the stated channel is served only when every tier-1 channel left no record, not only the first'),
    ('rv-cost-half', LOOP_C, '\t\tl->rx[ch].cost_us = cost_us;', '\t\tl->rx[ch].cost_us = cost_us / 2u;',
     'the loop admits against half the stated cost'),
    ('rv-stop-is-drain-clock', LOOP_C, TAKE, TAKE.replace('l->deadline', 'start + CTRL_LOOP_DRAIN_US'),
     "the stated take's stop is the drain's clock, not the pass's deadline"),
    # Round 9: the two place rules L29c gained cases for, each case shown live on its own, and the stop's equivalence.
    ('rv-stop-zero', LOOP_C, TAKE, TAKE.replace('l->deadline', '0u'),
     "the stated take's stop is zero: equivalent if the take never reads its stop, as ctrl_loop.c now says"),
    ('rv-cap-given-clocked-only', LOOP_C, GIVE, '\t\tl->rx_cap = l->clock != NULL ? due : l->rx_cap;\n',
     'with no clock the stated take runs on the cap the rotation left'),
    ('rv-cap-given-unheld-only', LOOP_C, GIVE, '\t\tl->rx_cap = l->rx_held ? l->rx_cap : due;\n',
     'while records are held to their cap the stated take runs on the cap the rotation left'),
    ('rv-cap-given-one', LOOP_C, GIVE, '\t\tl->rx_cap = 1u;\n',
     'the stated take is given a cap of one record, not its due'),
    ('rv-gate-rotation-clocked-only', LOOP_C, GATE,
     GATE.replace('if (open)', 'if (l->clock != NULL ? l->rx_left == 0u : open)'),
     'with a clock, a record any tier-1 channel left holds the stated channel back'),
    ('rv-gate-rotation-unclocked-only', LOOP_C, GATE,
     GATE.replace('if (open)', 'if (l->clock == NULL ? l->rx_left == 0u : open)'),
     'with no clock, a record any tier-1 channel left holds the stated channel back'),
)


def tree(src: Path, tag: str) -> Tree:
    """A build tree of its own for one plant."""
    return Tree(src, SCRATCH / f'gt/{tag}', SCRATCH / f'gt/{tag}-r', fw_gtest.Build(jobs=2))


def fails(outcome: object) -> list[str]:
    """The arm's [FAIL] lines, shortened."""
    return [line.strip()[:170] for line in outcome.log.splitlines() if '[FAIL]' in line]


def grade(m: Mutant, table: bool) -> str:
    """Plant one defect in a copy, run the port arm on it, and say whether its test saw it."""
    try:
        copy, _ = ctrl_mutants.plant(m, SCRATCH / f'plant/{m.name}')
        outcome = ctrl_arms.arm_port(tree(copy, 'p-' + m.name))
    except Exception as exc:  # noqa: BLE001  (a plant that does not apply or build is a result line)
        return f'{m.name} NOT-GRADED {type(exc).__name__}: {str(exc)[:200]}'
    lines = fails(outcome)
    if table:
        ok = ctrl_mutants.caught(m.test, m.needle, outcome)
    else:
        ok = outcome.rc == 1 and any('Loop.L29' in line for line in lines)
    return f"{m.name} {'CAUGHT' if ok else 'ESCAPED'} rc={outcome.rc} {lines[:6]}"


def main() -> int:
    """The unplanted arms first, then every plant."""
    if not ONLY:
        for arm in (ctrl_arms.arm_port, ctrl_arms.arm_portable):
            outcome = arm(tree(CTRL, arm.__name__))
            summary = [line.strip() for line in outcome.log.splitlines() if 'PASSED' in line or 'FAILED  ]' in line]
            print(f'unplanted {arm.__name__} rc={outcome.rc} {summary[:2]} {fails(outcome)[:4]}', flush=True)
    table = [(m, True) for m in loop_admission_mutants.mutants(Mutant)]
    mine = [(Mutant(name, path, old, new, 'port', ANY, ANY), False) for name, path, old, new, _ in REVIEWER]
    chosen = [(m, t) for m, t in table + mine if not ONLY or m.name in ONLY]
    with ThreadPoolExecutor(JOBS) as pool:
        for line in pool.map(lambda pair: grade(*pair), chosen):
            print(line, flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
