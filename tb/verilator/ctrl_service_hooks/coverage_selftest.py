# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The coverage part of the hook harness's self-test (#899), run by hooks_selftest.py.

A run may pass only on what its logs show. So hooks-order-acmp owes the answer of each of its commands and a
comparison on each interface, a run of every group owes each hook a path and an ordering check, every selected group
owes a log, a regrade takes no log that another model, script or flash times made, only the group that holds the egress
may be recorded late, and a wait that timed out is named. MUTANTS takes each rule back.
"""
from __future__ import annotations

import contextlib
import functools
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from unittest.mock import patch

import yaml

import frames as f
import grade
import hooks
import hooks_build
import run
import scenario
import selftest_evidence
from scenario import CH, Group

GRADE_ALL = run.grade_all
LATE = run.late
UNPROVED = hooks.acmp_unproved
UNCOVERED = run.uncovered
RECORD = run.log_record
RECORD_LOG = run.record_log
RUN_GROUPS = run.run_groups
UNMET = selftest_evidence.unmet
#: Two interfaces, so that an answer can come on the wrong one.
POINT = scenario.Point('8x8', 'endstation_ax7101_8x8', 2, 1, 2, 8, 8)
SPEC = dict(point='8x8', interfaces=2, arm='idle', cpu_clock='sys', plant=None, cpu_hz=100_000_000,
            sys_hz=100_000_000, executable_sha256='a')
ANSWERED = 'hooks-order-acmp owes every answer and a comparison'
COVERED = 'a run of every group covers every hook'
LOGGED = 'every selected group has a log'
OWN_LOGS = 'a regrade takes only logs of its build'
RECORDED = 'only backlog-owed may be recorded late'
WAITS = 'a wait that timed out is named'
COMPLETE = 'the self-test names all it owes'
STEP = 'the docs step takes no self-test that did not complete'
DOCS = Path(__file__).resolve().parents[3] / '.github/workflows/docs.yml'


def expect(ok: bool, what: object) -> None:
    """Fail the running check with what, unless ok."""
    if not ok:
        raise AssertionError(str(what))


def order_group() -> Group:
    """hooks-order-acmp's commands at two interfaces, without the boot steps before them."""
    with patch.object(scenario, 'ready', lambda g, p: None):
        return hooks.order_acmp_group(POINT)


def order_log(group: Group, answered: Callable[[int, int], tuple[int, int] | None], answer_type: int) -> grade.Log:
    """A log of the group's commands, received 10 cycles apart, where answered(interface, n) gives the interface and
    the commit of the answer to an interface's nth command, None for no answer. Each answer has this message_type."""
    log = grade.Log(sys_hz=SPEC['sys_hz'], cpu_hz=SPEC['cpu_hz'])
    for k, words in enumerate(s.split() for s in group.steps if s.startswith('frame ')):
        interface, frame, n = int(words[1]), bytearray.fromhex(words[2]), k % 4
        log.rxc.append((1000 + 10 * k, CH['acmp'], interface, '-', len(frame)))
        answer = answered(interface, n)
        if answer:
            frame[15] = frame[15] & 0xF0 | answer_type
            log.tx.append((answer[1], CH['acmp'], answer[0], bytes(frame)))
    return log


def unproved(answered: Callable[[int, int], tuple[int, int] | None],
             answer_type: int = f.ACMP['GET_RX_STATE_RESPONSE']) -> list[str]:
    """What the rule says of order_log(answered, answer_type)."""
    group = order_group()
    with patch.object(hooks, 'parsed', lambda text, sys_hz, cpu_hz: (order_log(group, answered, answer_type), [])):
        return hooks.acmp_unproved('', group, SPEC)


def check_answered() -> None:
    """All eight answers after the last command pass. None, one missing, one on the other interface and answers that
    each come before the next command are each reported."""
    after = lambda i, n: (i, 2000 + 100 * i + n)
    expect(f.ACMP['GET_RX_STATE'] & 1 == 0 and unproved(after) == [], unproved(after))
    none = unproved(lambda i, n: None)
    expect(len(none) == 10 and sum('has no answer' in x for x in none) == 8, none)
    one = unproved(lambda i, n: None if (i, n) == (1, 3) else after(i, n))
    expect(one == ['hooks-order-acmp: the command 0x7413 has no answer on interface 1'], one)
    other = unproved(after, f.ACMP['PROBE_TX_RESPONSE'])
    expect(sum('has no answer' in x for x in other) == 8, other)
    crossed = unproved(lambda i, n: (1 - i, 2000 + n) if (i, n) == (0, 2) else after(i, n))
    expect(crossed == ['hooks-order-acmp: the command 0x7402 has no answer on interface 0'], crossed)
    apart = unproved(lambda i, n: (i, 1000 + 40 * i + 10 * n + 5))
    expect(len(apart) == 2 and all('no order was compared' in x for x in apart), apart)


def run_main(groups: list[str], text: str, grades: dict | None = None, arguments: tuple[str, ...] = (),
             logged: slice = slice(None), arm: str = 'idle') -> tuple[int, str]:
    """run.main with nothing built or simulated, each group's log the given text: its exit status and what it
    printed. grades stands in for the grade of the logs, and logged picks the logs the run returns."""
    made = {g: order_group() if g == 'hooks-order-acmp' else Group(g) for g in groups}

    def simulated(build_dir: Path, spec: dict, out: Path, selected: list[Group], jobs: int) -> list[Path]:
        """Each group's log, written with no simulation."""
        logs = [out / f'{g.name}.log' for g in selected]
        for log in logs:
            log.write_text(text)
        return logs[logged]
    printed = io.StringIO()
    with tempfile.TemporaryDirectory() as folder, contextlib.ExitStack() as stack:
        argv = ['run.py', '--point', '8x8', '--arm', arm, '--build-dir', folder, *arguments]
        for target, name, value in ((sys, 'argv', argv), (hooks_build, 'build', lambda *a: dict(SPEC, arm=arm)),
                                    (scenario, 'point', lambda point, build: POINT),
                                    (hooks, 'groups', lambda p, build: list(made.values())),
                                    (run, 'run_groups', simulated)):
            stack.enter_context(patch.object(target, name, value))
        if grades is not None:
            stack.enter_context(patch.object(run, 'grade_all', lambda *a: dict(grades, refusals=[])))
        stack.enter_context(contextlib.redirect_stdout(printed))
        return run.main(), printed.getvalue()


def check_answers_owed() -> None:
    """A log of an ordering group that ends well and shows nothing fails its run, the group selected alone too."""
    status, printed = run_main(['hooks-order-acmp'], 'RESULT: PASS\n', arguments=('--groups', 'hooks-order-acmp'))
    expect(status == 1 and printed.count('has no answer') == 8, printed)
    status, printed = run_main(['hooks-order-adp'], 'RESULT: PASS\n', arguments=('--groups', 'hooks-order-adp'))
    expect(status == 1 and 'H-ADP, applied to nothing' in printed, printed)
    check_answered()


def grades_of(paths: set[str], ordered: set[str]) -> dict:
    """A grade in which these hooks have a path well inside its bound, and these an ordering check that applied."""
    path = dict(probe='x.if0', path=('x', 0), row='x', interface=0, family='adp', ms=1.0, cpu_cycles=1, wait_ms=0.0)
    rows = [dict(run.hook_row(path, 'x'), hook=h, slack_cycles=10**6) for h in sorted(paths)]
    return dict(rows=rows, superseded=[], findings=[], timeouts=[],
                checks={h: dict(applied=int(h in ordered), undecided=0, findings=[]) for h in hooks.HOOKS})


def check_covered() -> None:
    """A run of every group passes with every hook covered, on the idle arm without H-COUNTERS, and fails when one
    hook lacks its path or its ordering check; a run of chosen groups owes neither."""
    every = set(hooks.HOOKS)
    idle = every - {'H-COUNTERS'}
    for arm, paths, ordered, status in (
            ('idle', idle, idle, 0), ('answering', every, every, 0), ('answering', idle, every, 1),
            ('answering', every, idle, 1), ('idle', set(), set(), 1),
            *(('idle', idle - {h}, idle, 1) for h in idle), *(('idle', idle, idle - {h}, 1) for h in idle)):
        got, printed = run_main(['g'], '', grades_of(paths, ordered), arm=arm)
        expect(got == status, f'{arm}, paths of {sorted(paths)}, ordering of {sorted(ordered)}: {got}, {printed}')
    got, printed = run_main(['g'], '', grades_of(set(), set()), ('--groups', 'g'))
    expect(got == 0, printed)


def check_logged() -> None:
    """A run whose simulation gives no log, or one too few, or that has no group at all, fails."""
    whole = grades_of(set(hooks.HOOKS), set(hooks.HOOKS))
    for groups, logged, status in ((['a', 'b'], slice(None), 0), (['a', 'b'], slice(0), 1), (['a', 'b'], slice(1), 1),
                                   ([], slice(None), 1)):
        got, printed = run_main(groups, '', whole, logged=logged)
        expect(got == status, f'{groups}, {logged}: {got}, {printed}')


def simulated_logs(argv: list[str], **_: object) -> None:
    """The native model's shared run with nothing simulated: each listed log gets its script's name."""
    for line in Path(argv[2]).read_text().splitlines():
        script, log = line.split('\t')
        Path(log).write_text(f'the log of {Path(script).stem}\n')


def check_own_logs() -> None:
    """The logs a run made are taken again on its build, and refused with another model, script or flash times, with
    no record of what made them, when absent, and when another log of the same length stands in their place. The
    digest in a record is that of the finished log."""
    group = Group('g', ['wait cycles 1'], save=dict(flash_us=(90000, 400)))
    with tempfile.TemporaryDirectory() as tmp, patch.object(run.subprocess, 'run', simulated_logs):
        out = Path(tmp)
        run.run_groups(out, SPEC, out, [group], 1)
        expect(run.stale_logs(out, SPEC, [group]) == [], 'its own log is refused')
        finished = hashlib.sha256(b'the log of g\n').hexdigest()
        expect(json.loads(run.record_path(out, group).read_text())['log'] == finished, 'the digest is of another text')
        others = {'model': (dict(SPEC, executable_sha256='b'), group),
                  'script': (SPEC, Group('g', ['wait cycles 2'], save=group.save)),
                  'flash times': (SPEC, Group('g', group.steps, save=dict(flash_us=(120000, 500))))}
        for what, (spec, asked) in others.items():
            expect(run.stale_logs(out, spec, [asked]) == ['g'], f'a log of another {what} is taken')
        for lost in (run.record_path(out, group), out / 'g.log'):
            run.run_groups(out, SPEC, out, [group], 1)
            lost.unlink()
            expect(run.stale_logs(out, SPEC, [group]) == ['g'], f'a log is taken without {lost.name}')
        run.run_groups(out, SPEC, out, [group], 1)
        (out / 'g.log').write_text('the log of h\n')
        expect(run.stale_logs(out, SPEC, [group]) == ['g'], 'a log copied over its own is taken')


def check_recorded() -> None:
    """--record-findings passes a late path of backlog-owed, and of no other group; without it none passes."""
    record = ('--record-findings',)
    for group, arguments, status in (('backlog-owed', record, 0), ('backlog-owed', (), 1), ('control', record, 1),
                                     ('hooks-backlog-owed', record, 1)):
        for kind in ('LATE', 'NARROW'):
            graded = dict(grades_of(set(hooks.HOOKS), set(hooks.HOOKS)),
                          findings=[f'{kind} H-ACMP: x.if0: 62.000 ms against its bound 20 ms ({group})'])
            got, printed = run_main(['g'], '', graded, arguments)
            expect(got == status, f'{kind} in {group} with {arguments}: {got}, {printed}')
    missing = dict(grades_of(set(hooks.HOOKS), set(hooks.HOOKS)),
                   findings=['LATE H-COUNTERS: counters.held.if0: the held push was never sent'])
    expect(run_main(['g'], '', missing, record)[0] == 1, 'a push never sent is recorded')


def check_waits() -> None:
    """A run's table names each wait that timed out, its group and how often."""
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        out = Path(tmp)
        (out / 'srp.log').write_text('')
        for name, value in (('graded', lambda t, g, s: dict(probes=[], timeouts=['wait quiet TIMEOUT'] * 13)),
                            ('held_push', lambda t, g, s: None), ('ordering', lambda t, g, s: {})):
            stack.enter_context(patch.object(hooks, name, value))
        graded = run.grade_all([Group('srp')], [out / 'srp.log'], SPEC, out)
    text = run.table('8x8', SPEC, graded)
    expect('- `srp`: wait quiet TIMEOUT, 13 times\n' in text, text)


def check_complete() -> None:
    """The self-test passes, and leaves its evidence, on all it owes. An empty list, a missing suite, one name too few
    or too many, a missing control of #1257 and a name that failed are each refused, and leave none."""
    def owed(but: str = '') -> dict[str, dict[str, bool]]:
        """All that is owed, but with another name in the place of this one."""
        return {suite: {('another' if n == but else n): True
                        for n in [*names, *(f'more {k}' for k in range(count - len(names)))]}
                for suite, (count, names) in selftest_evidence.OWED.items()}
    whole, wrong = owed(), []
    for suite, results in whole.items():
        first = next(iter(results))
        wrong += [{**whole, suite: {}}, {k: v for k, v in whole.items() if k != suite},
                  {**whole, suite: dict(list(results.items())[:-1])}, {**whole, suite: {**results, 'one more': True}},
                  {**whole, suite: {**results, first: False}}]
        wrong += [owed(name) for name in selftest_evidence.OWED[suite][1]]
    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
        evidence = Path(tmp) / 'evidence'
        for judged, status in ((whole, 0), *((w, 1) for w in wrong)):
            expect(selftest_evidence.verdict(judged, evidence) == status, f'status {1 - status} on {judged}')
            said = evidence.read_text().splitlines() if evidence.is_file() else []
            expect(said[-1:] == ([] if status else [selftest_evidence.COMPLETE]), f'evidence {said} on {judged}')


@functools.cache
def docs_step() -> str:
    """The shell text of the one step of docs.yml that runs this self-test."""
    jobs = yaml.safe_load(DOCS.read_text())['jobs'].values()
    steps = [step['run'] for job in jobs for step in job['steps'] if 'ctrl_service_hooks/run.py' in step.get('run', '')]
    expect(len(steps) == 1, f'{len(steps)} steps of docs.yml run the self-test')
    return steps[0]


def check_step() -> None:
    """The docs job's own step passes when the self-test leaves its evidence and exits 0. It fails on a silent exit 0,
    on evidence that does not end as it must, and on an exit 1."""
    with tempfile.TemporaryDirectory() as tmp:
        (stub := Path(tmp) / 'python3').write_text(
            '#!/bin/sh\nfor file; do :; done\n[ -z "$SAYS" ] || echo "$SAYS" > "$file"\nexit "$STATUS"\n')
        stub.chmod(0o755)
        for says, status, passes in ((selftest_evidence.COMPLETE, 0, True), ('', 0, False), ('a name', 0, False),
                                     (selftest_evidence.COMPLETE, 1, False)):
            (Path(tmp) / 'hooks-self-test.txt').unlink(missing_ok=True)
            step = subprocess.run(['bash', '-e', '-c', docs_step()], cwd=tmp, capture_output=True, check=False,
                                  env=dict(PATH=f'{tmp}:{os.environ["PATH"]}', RUNNER_TEMP=tmp, SAYS=says,
                                           STATUS=str(status)))
            expect((step.returncode == 0) == passes, f'exit {step.returncode} on {says!r} and exit {status}')


CHECKS: dict[str, Callable[[], None]] = {
    ANSWERED: check_answers_owed, COVERED: check_covered, LOGGED: check_logged, OWN_LOGS: check_own_logs,
    RECORDED: check_recorded, WAITS: check_waits, COMPLETE: check_complete, STEP: check_step,
}


def replaced(target: object, name: str, value: object) -> Callable[[], AbstractContextManager]:
    """A mutant that puts value in place of one rule."""
    return lambda: patch.object(target, name, value)


def unproved_but(words: str) -> Callable[..., list[str]]:
    """acmp_unproved without the findings that hold these words."""
    return lambda *a: [x for x in UNPROVED(*a) if words not in x]


def uncovered_but(words: str) -> Callable[[dict, str], list[str]]:
    """uncovered without the findings that hold these words."""
    return lambda graded, arm: [x for x in UNCOVERED(graded, arm) if words not in x]


def record_but(key: str) -> Callable[[dict, Group], dict]:
    """log_record without one of its parts."""
    return lambda spec, group: {k: v for k, v in RECORD(spec, group).items() if k != key}


def recorded_early(build_dir: Path, spec: dict, out: Path, groups: list[Group], jobs: int) -> list[Path]:
    """run_groups with each record written before the simulation."""
    simulate = run.subprocess.run

    def recording(*a: object, **k: object) -> object:
        """The records, then the simulation."""
        for group in groups:
            RECORD_LOG(out, spec, group)
        return simulate(*a, **k)
    with patch.object(run.subprocess, 'run', recording), patch.object(run, 'record_log', lambda *a: None):
        return RUN_GROUPS(build_dir, spec, out, groups, jobs)


def unmet_but(words: str) -> Callable[[dict], list[str]]:
    """unmet without the lines that hold these words."""
    return lambda judged: [x for x in UNMET(judged) if words not in x]


def answers_of_any_type(log: grade.Log) -> dict[tuple[int, int, int, int], int]:
    """acmp_answers with each answer counted as every type of response."""
    return {(*key[:3], kind): c for key, c in ANSWERS(log).items() for kind in range(1, 16, 2)}


def answers_anywhere(log: grade.Log) -> dict[tuple[int, int, int, int], int]:
    """acmp_answers with each answer counted on both interfaces."""
    return {(i, *key[1:]): c for key, c in ANSWERS(log).items() for i in range(2)}


ANSWERS = hooks.acmp_answers
DOCS_STEP = docs_step
#: Each mutant: its name, the rule it replaces, and the check that must fail.
MUTANTS: tuple[tuple[str, Callable[[], AbstractContextManager], str], ...] = (
    ('coverage: hooks-order-acmp owes nothing (the earlier rule)', replaced(
        hooks, 'acmp_unproved', lambda *a: []), ANSWERED),
    ('coverage: a missing ACMP answer is not reported', replaced(
        hooks, 'acmp_unproved', unproved_but('has no answer')), ANSWERED),
    ('coverage: an interface that compared nothing is not reported', replaced(
        hooks, 'acmp_unproved', unproved_but('no order was compared')), ANSWERED),
    ('coverage: an answer on another interface counts', replaced(hooks, 'acmp_answers', answers_anywhere), ANSWERED),
    ('coverage: an answer of another type counts (the earlier rule)', replaced(
        hooks, 'acmp_answers', answers_of_any_type), ANSWERED),
    ('coverage: an ordering group whose check applied to nothing passes', replaced(
        hooks, 'ORDER_GROUPS', {}), ANSWERED),
    ('coverage: a run of every group owes nothing (the earlier rule)', replaced(
        run, 'uncovered', lambda graded, arm: []), COVERED),
    ('coverage: a hook with no path is not reported', replaced(
        run, 'uncovered', uncovered_but('measured no path')), COVERED),
    ('coverage: an ordering check never applied is not reported', replaced(
        run, 'uncovered', uncovered_but('ordering check')), COVERED),
    ('coverage: the answering arm owes no H-COUNTERS either', replaced(
        run, 'uncovered', uncovered_but('H-COUNTERS')), COVERED),
    ('coverage: the idle arm owes H-COUNTERS', replaced(
        run, 'uncovered', lambda graded, arm: UNCOVERED(graded, 'answering')), COVERED),
    ('logs: a run with none or too few is graded (the earlier rule)', replaced(
        run, 'all_logged', lambda groups, logs: True), LOGGED),
    ('logs: a run of no group is graded', replaced(
        run, 'all_logged', lambda groups, logs: len(groups) == len(logs)), LOGGED),
    ('logs: a run with too few is graded', replaced(run, 'all_logged', lambda groups, logs: bool(logs)), LOGGED),
    ('regrade: a log of another model is taken (the earlier rule)', replaced(
        run, 'log_record', record_but('model')), OWN_LOGS),
    ('regrade: a log of another script is taken', replaced(run, 'log_record', record_but('script')), OWN_LOGS),
    ('regrade: a log of other flash times is taken', replaced(run, 'log_record', record_but('flash_us')), OWN_LOGS),
    ('regrade: a log copied over its own is taken (the earlier rule)', replaced(
        run, 'log_digest', lambda out, group: ''), OWN_LOGS),
    ('regrade: a record is written before its log', replaced(run, 'run_groups', recorded_early), OWN_LOGS),
    ('regrade: every log is taken', replaced(run, 'stale_logs', lambda out, spec, groups: []), OWN_LOGS),
    ('record: every late path may be recorded (the earlier rule)', replaced(
        run, 'late', lambda findings, record: [] if record else findings), RECORDED),
    ('record: a late path of backlog-owed passes unrecorded', replaced(
        run, 'late', lambda findings, record: LATE(findings, True)), RECORDED),
    ('record: a late path of backlog-owed cannot be recorded', replaced(
        run, 'late', lambda findings, record: LATE(findings, False)), RECORDED),
    ('waits: a wait that timed out is dropped (the earlier rule)', replaced(
        run, 'grade_all', lambda *a: dict(GRADE_ALL(*a), timeouts=[])), WAITS),
    ('evidence: any end of the self-test counts (the earlier rule)', replaced(
        selftest_evidence, 'unmet', lambda judged: []), COMPLETE),
    ('evidence: a suite may judge more or fewer than it owes', replaced(
        selftest_evidence, 'unmet', unmet_but('names and owes')), COMPLETE),
    ('evidence: a named result may be missing', replaced(
        selftest_evidence, 'unmet', unmet_but('did not judge')), COMPLETE),
    ('evidence: a failed result counts', replaced(selftest_evidence, 'unmet', unmet_but('" failed')), COMPLETE),
    ('evidence: the step asks for the exit alone (the earlier rule)', replaced(
        sys.modules[__name__], 'docs_step', lambda: '\n'.join(
            line for line in DOCS_STEP().splitlines() if 'grep' not in line)), STEP),
)
