# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The self-test of night_list.py: planted defects for its check, and nights of small stand-ins.

CI cases run without a service manager. Service cases run in a disposable user service,
including the stop, killed-runner and memory-limit controls."""
import argparse
import json
import inspect
import math
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import night_homes
import night_list as night
import night_sims

PASS = "print('toy: PASS', flush=True); "
OPTION = 'import argparse; argparse.ArgumentParser().add_argument("--build-dir"); '
#: The stand-ins, each a run.py.
TOYS = {
    'ok': OPTION + PASS,
    'red_exit': PASS + 'raise SystemExit(1)',
    'no_verdict': OPTION.replace('build-dir', 'self-test') + "print('built')",
    'half_line': "print('not yet toy: PASS')",
    'taken_back': PASS + "print('toy: FAIL')",
    'late': PASS + 'import time; time.sleep(3)',
    'slow': PASS + 'import time; time.sleep(60)',
    'child': PASS + "import subprocess; subprocess.Popen(['sleep', '60'])",
    'obeys': 'import signal, sys, time; signal.signal(signal.SIGTERM, lambda *_: sys.exit(0)); ' + PASS
             + "time.sleep(60); print('toy: FAIL')",
    'meddler': "from pathlib import Path; Path('tb/verilator/red_exit/run.py').write_text('print(\"toy: PASS\")'); "
               + PASS,
    'greedy': PASS + 'x = bytearray(200 << 20)',
    'both': "print('CASE a pass\\nCASE b pass'); " + PASS,
    'half': "print('CASE a pass'); " + PASS,
    'twice': "print('CASE a pass\\nCASE b pass\\nCASE a pass'); " + PASS,
    'stranger': "print('CASE a pass\\nCASE c pass'); " + PASS,
}


def toy(name: str, **changed: object) -> night_sims.Sim:
    """A stand-in as an entry of the list."""
    return replace(night_sims.Sim(name, night_sims.bench(name), ('--build-dir', '{out}'), 'toy: PASS', 0), **changed)


def commit(root: Path, *more: str) -> None:
    """Record the tree as it is."""
    for command in (['init', '-q'], ['add', '-A'], *([more] if more else []),
                    ['-c', 'user.name=t', '-c', 'user.email=t@example.org', 'commit', '-q', '-m', 'toys']):
        subprocess.run(['git', '-C', str(root), *command], check=True, capture_output=True)


class Case:
    """One case in a scratch directory: a tree, an output directory and the settings of a night."""

    def __init__(self, scratch: Path) -> None:
        self.root, self.begun, self.jobs = scratch / 'tree', [], []
        for name, text in TOYS.items():
            write(self.root / night_homes.BENCHES / name / 'run.py', text)
        for name in ('night_list.py', 'night_sims.py', 'night_names.json'):
            write(self.root / 'scripts' / name, Path(__file__).with_name(name).read_text())
        # Toy nights test handoff, not the preflight recursively.
        write(self.root / 'scripts/night_list_selftest.py', 'def main(**kwargs): return 0')
        write(self.root / 'scripts/night_homes.py', '')
        commit(self.root)
        self.settings = night.Settings(out=scratch / 'out', memory_gb=0.0625, until=math.ceil(time.time()) + 600,
                                       commit=self.head(), root=self.root, submodules=(), most_disk_pct=100,
                                       poll_s=0.05)
        self.settings.out.mkdir()
        self.log = self.settings.out / 'nights.txt'

    def head(self) -> str:
        """The commit of the toy tree."""
        return night.git(self.root, 'rev-parse', 'HEAD').strip()

    def night(self, *sims: night_sims.Sim) -> night.Night:
        """A night that has not begun."""
        self.begun.append(night.Night(self.settings, sims))
        tonight = self.begun[-1]
        start = tonight.start
        tonight.start = lambda sim: (start(sim), self.jobs.extend(tonight.running))
        return tonight

    def found(self) -> dict[str, str]:
        """Each simulation's newest result with its reason."""
        rows = [(night.LINE.fullmatch(line), line) for line in self.log.read_text().splitlines()]
        return {row[3]: row[4] + (': ' + line.split(': ', 1)[1] if ': ' in line else '') for row, line in rows if row}

    def run(self, *sims: night_sims.Sim) -> tuple[int, dict[str, str]]:
        """A night: its exit status, and the results."""
        return self.night(*sims).go(), self.found()

    def ends_in(self, seconds: int, poll_s: float = 0.05) -> None:
        """Let the night end so many whole seconds after the next one."""
        self.settings.until, self.settings.poll_s = math.ceil(time.time()) + seconds, poll_s

    def history(self, *rows: tuple[int, str, str]) -> None:
        """Lines of earlier nights: days ago, name, result."""
        self.log.write_text(''.join(
            f'{datetime.now() - timedelta(days=days):%Y-%m-%d %H:%M} 01234567 {name} {result} 5 s\n'
            for days, name, result in rows))

    def due(self, *sims: night_sims.Sim) -> list[str]:
        """The names due now."""
        return [sim.name for sim in night.due(sims, self.log, datetime.now())]

    def clear(self) -> None:
        """Kill what the nights left, as the end of their service would."""
        for job in self.jobs:
            try:
                os.killpg(job.shell.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            job.shell.wait()


def after_start(tonight: night.Night, then: Callable[[], object]) -> None:
    """Let something happen after each start."""
    start = tonight.start
    tonight.start = lambda sim: (start(sim), then())


NO_VERDICT, NO_RECORD = 'red: its log does not end with its verdict', 'cut off: nothing says that it ended by itself'
OVER = 'the night is over'
WORDS = {'ok': 'green', 'red_exit': 'red: exit status 1', 'no_verdict': NO_VERDICT, 'half_line': NO_VERDICT,
         'taken_back': NO_VERDICT, 'child': 'cut off: still writing after its end', 'slow': f'cut off: {OVER}'}
#: What a stand-in that names its cases gets, when a whole run names a and b.
NAMED = {'both': 'green', 'half': 'red: 1 results in place of 2: b', 'twice': 'red: 3 results in place of 2: a',
         'stranger': 'red: 2 results in place of 2: b c'}


def results(case: Case) -> bool:
    """Green needs exit status 0, a log that ends with the verdict, and nothing left running."""
    case.ends_in(8)
    case.settings.slots = len(WORDS)
    return case.run(*map(toy, WORDS)) == (1, WORDS)


def names(case: Case) -> bool:
    """Green needs each name of a whole run, once: not a part of them, one twice, or another."""
    case.settings.slots = len(NAMED)
    with mock.patch.dict(night.NAMES, {name: ['a', 'b'] for name in NAMED}):
        return case.run(*(toy(name, named=r'^CASE (\S+) pass$') for name in NAMED)) == (1, NAMED)


def all_green(case: Case) -> bool:
    """A green night exits 0, keeps the log and drops the build and the copy."""
    status, found = case.run(toy('ok'))
    folder = next(case.settings.out.glob('*_ok'))
    return (status, found) == (0, {'ok': 'green'}) and (folder / 'run.log').is_file() \
        and not (folder / 'tree').exists() and ' NIGHT begins: ok\n' in case.log.read_text()


def too_late(case: Case) -> bool:
    """A run that ends after the night's end is not green, however late the runner looks."""
    case.ends_in(1, poll_s=6)
    return case.run(toy('late')) == (3, {'late': 'cut off: it ended after the end of the night'})


def seen_late(case: Case) -> bool:
    """A run that ended in time is green, though the runner sees it after the night's end."""
    case.ends_in(2, poll_s=4)
    return case.run(toy('ok')) == (0, {'ok': 'green'})


def slow_start(case: Case) -> bool:
    """A start that is held up until the night is over starts nothing."""
    case.ends_in(1)
    snapshot = night.snapshot
    with mock.patch.object(night, 'snapshot', lambda *given: (snapshot(*given), time.sleep(2.5))):
        got = case.run(toy('slow'))
    time.sleep(1)  # one that did start would speak now
    return got[0] == 3 and got[1]['slow'].startswith('cut off') \
        and next(case.settings.out.glob('*_slow/run.log')).read_text() == ''


def too_long(case: Case) -> bool:
    """What no longer fits before the night's end is not begun."""
    words = 'not started: it no longer fits before the end'
    return case.run(toy('ok'), toy('late', minutes=50)) == (3, {'ok': 'green', 'late': words})


def stopped(case: Case) -> bool:
    """A simulation that ends cleanly on a stop is cut off, not green, also when its shell is stopped later."""
    case.settings.slots = 1
    tonight = case.night(toy('obeys', minutes=2), toy('ok'))

    def stop() -> None:
        """The signals of a stop, the simulation's first."""
        shell = tonight.running[0].shell.pid
        eventually(lambda: spoke(case, 'obeys'))
        tonight.stopped = True
        subprocess.run(['pkill', '-TERM', '-P', str(shell)], check=True)
        time.sleep(0.4)
        os.killpg(shell, signal.SIGTERM)
        time.sleep(1.5)
    after_start(tonight, stop)
    return (tonight.go(), case.found()) == (3, {'obeys': NO_RECORD, 'ok': 'not started: the night was stopped'})


def clean_copy(case: Case) -> bool:
    """A run gets the commit with its submodule, not the changed and untracked files of the checkout."""
    inner, seen = case.root / 'part', []
    write(inner / 'known', 'as committed')
    commit(inner)
    commit(case.root, 'add', 'part')
    write(inner / 'known', 'changed')
    write(case.root / night_sims.bench('ok'), 'raise SystemExit(1)')
    write(case.root / 'new', '')
    case.settings.submodules, case.settings.commit = ('part',), case.head()
    tonight = case.night(toy('ok'))
    after_start(tonight, lambda: seen.extend(
        ((copy / 'part/known').read_text(), (copy / 'new').exists()) for copy in case.settings.out.glob('*/tree')))
    return (tonight.go(), case.found()) == (0, {'ok': 'green'}) and seen == [('as committed\n', False)]


def own_copy(case: Case) -> bool:
    """A run that rewrites the script of the next one changes nothing for it."""
    case.settings.slots = 1
    return case.run(toy('meddler', minutes=2), toy('red_exit')) == (1, {'meddler': 'green',
                                                                      'red_exit': 'red: exit status 1'})


def no_submodule(case: Case) -> bool:
    """Without one of the submodules a run does not start, and the line names it."""
    case.settings.submodules = ('gone',)
    return case.run(toy('ok')) == (3, {'ok': 'not started: the submodule gone is not checked out'})


LEFT = '2026-01-01_000000_slow'


def dead_runner(case: Case) -> bool:
    """The next night writes the line that a dead runner owed, once, and does not count the run as finished."""
    (case.settings.out / LEFT).mkdir()
    waiting = case.night(toy('slow', every_days=7)).waiting
    return bool(waiting) and case.run(toy('ok')) == (0, {'slow': 'cut off: its runner died', 'ok': 'green'}) \
        and case.log.read_text().count(LEFT) == 1


def line_was_there(case: Case) -> bool:
    """A run whose line was written before the runner died gets no second one."""
    (case.settings.out / LEFT).mkdir()
    case.log.write_text(f'2026-01-01 00:00 01234567 slow green 5 s {LEFT}\n')
    case.night()
    return case.found() == {'slow': 'green'}


def handed_over(case: Case) -> bool:
    """The service gets the end in seconds and the whole commit, as they were when `run` was called."""
    given, program = case.root / 'given', case.root / 'starter'
    write(program, f'#!/bin/sh\nsleep 1\nfor last; do :; done\nprintf %s "$last" > {given}')
    program.chmod(0o755)
    settings = replace(case.settings, commit='HEAD', until=time.time() + 0.5)
    with mock.patch.object(night, 'MEMORY_LIMITER', str(program)):
        night.run(settings, '0')
    return json.loads(given.read_text())[1:4] == [settings.memory_gb, settings.until, case.head()]


def pinned_handoff(case: Case) -> bool:
    """An edit at service handoff cannot replace the failing row of the resolved commit."""
    table = case.root / 'scripts/night_sims.py'
    with table.open('a') as out:
        out.write(f'\nSIMS = {tuple(map(toy, ("ok", "red_exit")))!r}\nSUBMODULES = ()\n')
    commit(case.root)
    case.settings.commit = case.head()

    def handoff(*_args: object) -> list[str]:
        """Change only the mutable list at the service boundary."""
        table.write_text(table.read_text().replace('tb/verilator/red_exit/run.py', 'tb/verilator/ok/run.py'))
        return []

    with mock.patch.object(night, 'service', handoff):
        status = night.run(case.settings, '0')
    return status == 1 and case.found() == {'ok': 'green', 'red_exit': 'red: exit status 1'}


def missing_list(case: Case) -> bool:
    """A pinned commit without its list cannot start a service."""
    (case.root / 'scripts/night_names.json').unlink()
    commit(case.root)
    with mock.patch.object(night, 'service') as service:
        status = night.run(replace(case.settings, commit=case.head()), '0')
    return status == 2 and not service.called


def detached_writer(case: Case) -> bool:
    """A detached child keeping the log open makes the row cut off and still due."""
    child = "import time; time.sleep(2.5); print('toy: FAIL', flush=True); raise SystemExit(1)"
    write(case.root / night_sims.bench('ok'),
          f"import subprocess, sys; subprocess.Popen([sys.executable, '-c', {child!r}], start_new_session=True); "
          + PASS)
    write(case.root / night_sims.bench('late'), "import time; time.sleep(2); " + PASS)
    commit(case.root)
    case.settings.commit, case.settings.slots = case.head(), 1
    status, found = case.run(toy('ok', minutes=1), toy('late'))
    return status == 3 and found == {'ok': 'cut off: still writing after its end', 'late': 'green'} \
        and case.due(toy('ok')) == ['ok'] \
        and 'toy: FAIL' in next(case.settings.out.glob('*_ok/run.log')).read_text()


def unreadable_writer(case: Case) -> bool:
    """An unreadable process of this service prevents green and stays due."""
    process = mock.MagicMock()
    (process / 'fd').iterdir.side_effect = PermissionError('unreadable')
    with mock.patch.object(night, 'service_processes', return_value=[process]):
        status, found = case.run(toy('ok'))
    return status == 3 and found == {'ok': 'cut off: cannot inspect a process of this service'} \
        and case.due(toy('ok')) == ['ok']


def contradictory_results(_: Case) -> bool:
    """The review's failed extra results and contradictory totals are all refused."""
    sims = {sim.name: sim for sim in night.SIMS}
    target = whole_log('nvm_target_1x1', night.NAMES['nvm_target_1x1'])
    reboot = whole_log('reboot_selftest', night.NAMES['reboot_selftest'])
    hooks = whole_log('hooks_1x1', night.NAMES['hooks_1x1'])
    boot = whole_log('split_boot_1x1', night.NAMES['split_boot_1x1'])
    logs = [('split_boot_1x1', boot.replace('GRADER aem-image: PASS',
                                           'GRADER aem-image: FAIL not evidence by design')),
            ('nvm_target_1x1', target + 'CASE valid FAIL: second result\n'),
            ('nvm_target_1x1', target + 'CONTROL stranger ESCAPED: second result\n'),
            ('nvm_target_1x1', target + 'CASE stranger pass: unexpected\n'),
            ('nvm_target_1x1', target + 'CASE valid pass: repeated\n'),
            ('reboot_selftest', reboot.replace(REBOOT_TOTAL, '0 of 0')),
            ('hooks_1x1', hooks.replace(f"{len(night.NAMES['hooks_1x1'])} groups", '1 groups'))]
    return all(night.judge('0 1.5', log, sims[name], 2)[0] == 'red' for name, log in logs)


def expected_boot_verdicts(_: Case) -> bool:
    """The four expected failures are required, and their exact reasons belong to their names."""
    sim = next(sim for sim in night.SIMS if sim.name == 'split_boot_1x1')
    log = whole_log(sim.name, night.NAMES[sim.name])
    bad = [log.replace('GRADER aem-image: PASS', 'GRADER aem-image: FAIL unexpected')]
    for name, verdict in night.NAMES[sim.name].items():
        if verdict == 'PASS':
            continue
        line = f'GRADER {name}: {verdict}'
        bad.extend((log.replace(line, f'GRADER {name}: PASS'), log.replace(line + '\n', ''),
                    log.replace(line, line + ' changed'), log.replace(line, line + '\n' + line)))
    return night.judge('0 1.5', log, sim, 2)[0] == 'green' and all(
        night.judge('0 1.5', text, sim, 2)[0] == 'red' for text in bad)


def never_began(case: Case) -> bool:
    """No such commit, no service manager, or one that refuses: the night does not start, and says why."""
    refuses, got = case.root / 'refuses', []
    write(refuses, '#!/bin/sh\necho no memory controller for $* >&2\nexit 1')
    refuses.chmod(0o755)
    for program, name in ((str(refuses), 'nowhere'), ('/nowhere/run', 'HEAD'), (str(refuses), 'HEAD')):
        with mock.patch.object(night, 'MEMORY_LIMITER', program):
            got.append(night.run(replace(case.settings, commit=name), '4,6'))
    lines = case.log.read_text().splitlines()
    return got == [2, 2, 2] and all('NIGHT did not start: ' in line and words in line for line, words in zip(
        lines, ('nowhere^{commit}', '/nowhere/run', 'no memory controller for '), strict=True))


def limits(case: Case) -> bool:
    """The night's service has every limit that this runner relies on."""
    words = night.service(case.settings, '4,6')
    return {'CPUAffinity=4,6', 'MemoryMax=0.0625G', 'MemorySwapMax=0', 'OOMPolicy=continue', 'Nice=19',
            f'TimeoutStopSec={night.GRACE_S}', '--wait', '--unit=night-list'} <= set(words)


def ranges(_: Case) -> bool:
    """A range of CPUs that runs backwards or is empty is refused."""
    for text in ('81-80', '4,9-8', ''):
        try:
            night.cpu_list(text)
        except (ValueError, argparse.ArgumentTypeError):
            continue
        return False
    return night.cpu_list('64-66,80') == '64-66,80'


def short_machine(case: Case) -> bool:
    """Without the memory or the disk for it nothing starts, and the line says which."""
    case.ends_in(0)
    case.settings.memory_gb = 10**6
    memory = case.run(toy('ok'))
    case.ends_in(0)
    case.settings.memory_gb, case.settings.most_disk_pct = 0.01, 0
    return (memory, case.run(toy('ok'))) == ((3, {'ok': 'not started: too little memory'}),
                                             (3, {'ok': 'not started: the disk is too full'}))


def periods(case: Case) -> bool:
    """A weekly one is due seven days after it last finished; a cut run does not count."""
    sims = [toy(name, every_days=7) for name in ('ok', 'slow', 'child', 'late')]
    case.history((3, 'ok', 'green'), (7, 'slow', 'red'), (3, 'child', 'cut off'), (9, 'late', 'green'),
                 (2, 'late', 'red'))
    return sorted(case.due(*sims)) == ['child', 'slow']


def order(case: Case) -> bool:
    """The one whose last start is the longest ago comes first, a cut one too; then the longest."""
    case.history((9, 'ok', 'green'), (4, 'slow', 'red'), (3, 'ok', 'cut off'), (3, 'child', 'green'))
    return case.due(toy('ok', minutes=5), toy('child', minutes=9), toy('slow'), toy('late')) \
        == ['late', 'slow', 'child', 'ok']


def side_by_side(case: Case) -> bool:
    """Two long ones do not run at one time; a short one runs beside a long one."""
    tonight, long = case.night(toy('slow', minutes=400), toy('late', minutes=300), toy('ok', minutes=1)), []
    case.settings.until += 86400
    start = tonight.start
    tonight.start = lambda sim: (start(sim), long.append([job.sim.name for job in tonight.running]),
                                 setattr(tonight, 'stopped', len(long) == 2))
    tonight.go()
    return long == [['slow'], ['slow', 'ok']]


BOOT = f'COMMAND x /t/configs/{night_sims.SHAPE_1X1}.yaml --with-aecp\n'
BOOTED, REBOOTED = 'ctrl_split_boot: PASS (0 finding(s))', 'ctrl_reboot: PASS (0 finding(s))'
SAVED = '# Saved-state cases on the split CPU, 1x1\n\n'
CAPTURED = (f'{{\n  "shape": "{night_sims.SHAPE_1X1}",\n  "captures": 16,\n  "sys_hz": 1,\n  "traffic": "on",\n'
            '  "rows": [\n')
NATIVE_COUNT = sum(name.startswith('NATIVE-CONTROL ') for name in night.NAMES['split_boot_selftest'])
PLANT_COUNT = sum(name.startswith('PLANT ') for name in night.NAMES['split_boot_selftest'])
REBOOT_COUNT = len(night.NAMES['reboot_selftest'])
PLANTS = (f'ctrl_split_boot self-test: {NATIVE_COUNT} of {NATIVE_COUNT} native controls as required; '
          f'{{}} of {PLANT_COUNT} plants caught; 0 placement controls wrong')
REBOOT_TOTAL = f'{REBOOT_COUNT} of {REBOOT_COUNT}'
REBOOT_END = f'ctrl_reboot self-test: {REBOOT_TOTAL} plants and controls caught\n'
HOOKS = '{}, CPU 100 MHz on sys, bus 100 MHz, face arm {}: COUNT groups, 1073 paths, 0 refusals, 7 findings'
#: For each entry: what a whole run prints before its named results, how it prints one of them, and how it ends; then
#: changes that make it the run of another shape, point or arm, or one that is not whole.
ENDS: dict[str, tuple[str, str, str, tuple[tuple[str, str], ...]]] = {
    'chi_window_selftest': ('', 'SELF-TEST PASS {}: fails 1', 'ctrl_chi_window self-test: PASS',
                            (('self-test: PASS', 'self-test: FAIL'), ('SELF-TEST PASS none', 'SELF-TEST FAIL none'))),
    'region_decode_selftest': ('', 'SELF-TEST PASS {}: fails 1', 'ctrl_region_decode self-test: PASS',
                               (('self-test: PASS', 'self-test: FAIL'),)),
    'fetch_port_selftest': ('', '[PASS] {}: x', 'ctrl_fetch_port self-test: PASS',
                            (('self-test: PASS', 'self-test: FAIL'),)),
    'zynq_image_rx_selftest': ('', '[PASS] {}: x', 'zynq_image_rx self-test: PASS',
                               (('self-test: PASS', 'self-test: FAIL'),)),
    'split_boot_1x1': (BOOT, 'GRADER {}: PASS (x)', BOOTED,
                       ((night_sims.SHAPE_1X1, 'endstation_ax7101_8x8'),
                        (BOOTED, 'ctrl_split_boot: FAIL (1 finding(s))'),
                        ('GRADER aem-image: PASS', 'GRADER aem-image: FAIL'))),
    'split_boot_selftest': ('', '{}: caught (x)', PLANTS.format(PLANT_COUNT),
                            ((PLANTS.format(PLANT_COUNT), PLANTS.format(PLANT_COUNT - 1)),
                             ('phy-unpublished: caught', 'phy-unpublished: ESCAPED'))),
    'reboot_selftest': ('', '{}: caught (x)', REBOOT_END + REBOOTED,
                        ((REBOOT_TOTAL, f'{REBOOT_COUNT - 1} of {REBOOT_COUNT}'), (REBOOT_END, ''),
                         ('write-torn: caught', 'write-torn: ESCAPED'))),
    'nvm_target_1x1': (SAVED, '{}: x', '', (('CPU, 1x1', 'CPU, 8x8'), ('CASE torn pass', 'CASE torn FAIL'))),
    'nvm_capture_1x1': (CAPTURED, '    {{\n      "index": {},\n    }},', '  ]\n}}',
                        ((night_sims.SHAPE_1X1, 'endstation_ax7101_8x8'), ('"captures": 16', '"captures": 2'),
                         ('"on"', '"off"'))),
    **{f'hooks_{point}{end}': ('', 'GROUP {}', HOOKS.format(point, arm),
                               ((f'{point}, CPU', f'{far}, CPU'), (f'arm {arm}', f'arm {other}'), ('0 ref', '1 ref')))
       for point, far in (('1x1', '8x8'), ('8x8', '1x1'))
       for arm, other, end in (('idle', 'answering', ''), ('answering', 'idle', '_answering'))},
    'move_proof_selftest': ('', '', 'move_proof self-test: 331/331 arms passed', (('331/331', '330/331'),
                                                                                     ('331', '330'))),
    'act_ci_small_host': ('', '', 'small-host runner control: PASS', (('PASS', '1 FAILURE(S)'),)),
}


def whole_log(name: str, listed: list[str]) -> str:
    """The log of a run that reports these names."""
    before, one, end, _ = ENDS[name]
    if name == 'split_boot_1x1':
        listed = [word + ': ' + night.NAMES[name][word] for word in listed]
        one = 'GRADER {}'
    if name == 'nvm_target_1x1':
        listed = [word + (' pass' if word.startswith('CASE') else ' caught') for word in listed]
    if name == 'split_boot_selftest':
        listed = [word + (': caught' if word.startswith('PLANT ') else ': as required') for word in listed]
        one = '{} (x)'
    if name.startswith('hooks_'):
        end = end.replace('COUNT groups', f'{len(night.NAMES[name])} groups')
    return 'x\n' + before + ''.join(one.format(word) + '\n' for word in listed) + end.replace('}}', '}') + '\n'


def endings(_: Case) -> bool:
    """Every entry takes the log of its own whole run, and none that lacks a name, has one twice or is another's."""
    wrong = []
    for sim in night.SIMS:
        listed = list(night.NAMES.get(sim.name, []))
        log = whole_log(sim.name, listed)
        bad = [log.replace(*change) for change in ENDS[sim.name][3]]
        bad += [whole_log(sim.name, some) for some in (listed[1:], [*listed, *listed[:1]], []) if listed]
        words = [night.judge('0 1.5', text, sim, 2)[0] for text in (log, *bad)]
        wrong += [sim.name] * (words != ['green'] + ['red'] * len(bad) or log in bad or bool(sim.named) != bool(listed))
    return not wrong and {sim.name for sim in night.SIMS} == set(ENDS) and set(night.NAMES) <= set(ENDS)


def under_manager(case: Case, sims: str, then: tuple[str, ...] = ()) -> bool:
    """Start a night as `run` does and wait until all of it is gone. In between let it begin and ask its service
    manager for something."""
    unit, scripts = f'night-selftest-{os.getpid()}', str(Path(__file__).parent)
    code = (f'import sys; sys.path.insert(0, {scripts!r}); from pathlib import PosixPath; import night_list as night; '
            'from night_list import Settings; from night_sims import Sim; '
            f'sys.exit(night.night({case.settings!r}, {sims}))')
    cpus = ','.join(map(str, os.sched_getaffinity(0)))
    runner = subprocess.Popen([*night.service(case.settings, cpus, unit), sys.executable, '-c', code])
    began = eventually(lambda: spoke(case, 'obeys')) if then else True
    if then:
        subprocess.run(['systemctl', '--user', *then, unit], check=True)
    runner.wait()
    left = subprocess.run(['pgrep', '-f', str(case.settings.out)], check=False, capture_output=True, text=True).stdout
    return began and not left


def service_stopped(case: Case) -> bool:
    """`systemctl stop` ends the whole night; a run that ends cleanly on it is cut off, and its line is there."""
    done = under_manager(case, repr([toy('obeys')]), ('stop',))
    return done and case.found()['obeys'].startswith('cut off')


def killed_runner(case: Case) -> bool:
    """A killed runner leaves no simulation behind, and the next night writes its line."""
    done = under_manager(case, repr([toy('obeys')]), ('kill', '--kill-whom=main', '--signal=KILL'))
    case.night()
    return done and case.found() == {'obeys': 'cut off: its runner died'}


def memory_limit(case: Case) -> bool:
    """A run that needs more memory than the night has is killed, and the night goes on."""
    case.settings.slots = 1  # The clean successor must not share the deliberate memory exhaustion.
    done = under_manager(case, repr([toy('greedy', minutes=2), toy('ok')]))
    return done and case.found() == {'greedy': 'red: exit status 137', 'ok': 'green'}


def spoke(case: Case, name: str) -> bool:
    """Whether a stand-in runs."""
    return any('toy' in log.read_text() for log in case.settings.out.glob(f'*_{name}/run.log'))


def eventually(true: Callable[[], bool]) -> bool:
    """Whether something becomes true within 20 s."""
    end = time.monotonic() + 20
    while not (got := true()) and time.monotonic() < end:
        time.sleep(0.02)
    return got


def preflight(case: Case) -> bool:
    """A failed service check logs refusal and starts nothing; a good one permits the night."""
    settings = case.settings
    given = json.dumps([str(settings.out), settings.memory_gb, settings.until, settings.commit,
                        settings.slots, settings.env, str(settings.root)])
    with mock.patch.object(sys, 'argv', ['night_list.py', 'night', given]):
        with mock.patch(__name__ + '.main', return_value=1) as check, mock.patch.object(night, 'night') as start:
            refused = night.main() == 2 and not start.called
            check.assert_called_once_with(service=True)
        with mock.patch(__name__ + '.main', return_value=0), mock.patch.object(night, 'night', return_value=7) as start:
            accepted = night.main() == 7 and start.call_count == 1
        return refused and accepted and 'NIGHT did not start: service self-test failed' in case.log.read_text()


CI_CASES = (preflight, slow_start, no_submodule, line_was_there, handed_over, never_began, limits, ranges,
            short_machine, periods, order, side_by_side, endings, missing_list, unreadable_writer,
            contradictory_results, expected_boot_verdicts)
#: These cases need a service cgroup or exercise the manager itself.
SERVICE_CASES = (results, names, all_green, too_late, seen_late, too_long, stopped, clean_copy,
                 own_copy, dead_runner, pinned_handoff, detached_writer,
                 service_stopped, killed_runner, memory_limit)


def partition_error(ci: tuple[Callable[[Case], bool], ...] = CI_CASES,
                    service: tuple[Callable[[Case], bool], ...] = SERVICE_CASES) -> str:
    """Every one-Case test must be assigned exactly once, including newly added tests."""
    discovered = {value for value in globals().values() if inspect.isfunction(value)
                  and list(inspect.signature(value).parameters.values())
                  and len(inspect.signature(value).parameters) == 1
                  and next(iter(inspect.signature(value).parameters.values())).annotation is Case}
    listed = (*ci, *service)
    if set(listed) != discovered or len(set(listed)) != len(listed):
        return 'each case must belong to exactly one list'
    return ''


def service_cases() -> int:
    """A real service boundary is required; lack of one is an explicit refusal."""
    cpus = ','.join(map(str, os.sched_getaffinity(0)))
    command = [night.MEMORY_LIMITER, '--user', '--quiet', '--wait', '--pipe', '--collect',
               f'--unit=night-check-{os.getpid()}', '-p', f'CPUAffinity={cpus}', '-p', 'Nice=19',
               *([f'--setenv=TMPDIR={os.environ["TMPDIR"]}'] if 'TMPDIR' in os.environ else []),
               sys.executable, '-B', str(Path(__file__).with_name('night_list.py')), 'selftest', '--service-worker']
    try:
        done = subprocess.run(command, check=False)
    except OSError as error:
        print(f'night_list service self-test REFUSED: {error}')
        return 2
    if done.returncode:
        print('night_list service self-test REFUSED: service unavailable or a service case failed')
    return done.returncode


WORKFLOW = '.github/workflows/w.yml'
MEMBER = 'sw/litex/test_red_exit.py'
CI_START = f'python3 {night_sims.bench("no_verdict")} --ci'
NO_START = f'{night_sims.bench("no_verdict")}: nothing starts it'
NO_MEMBER = f'{night_sims.bench("red_exit")}: nothing starts it'
Plant = Callable[[Path], None]


def workflow(run: str, job: str = 'success()', step: str = 'success()') -> Plant:
    """A workflow of one step."""
    text = json.dumps({'jobs': {'j': {'if': job, 'steps': [{'uses': 'checkout'}, {'if': step, 'run': run}]}}})
    return lambda root: write(root / WORKFLOW, text)


def file(path: str, text: str = '') -> Plant:
    """One file of the tree, new or replaced."""
    return lambda root: write(root / path, text)


def unclear(run: str, **conditions: str) -> tuple[Plant, tuple[night_sims.Sim, ...], str]:
    """A step that may not start the simulation, beside one that does."""
    text = json.dumps({'jobs': {
        'clear': {'steps': [{'run': CI_START}]},
        'j': {'if': conditions.get('job', 'success()'), 'steps': [{'if': conditions.get('step', 'success()'),
                                                                  'run': run}]}}})
    return lambda root: write(root / WORKFLOW, text), (), f'w.yml: `{CI_START}` names a simulation'


#: A defect of the tree or of the list, and the words of its one finding besides the table's.
CHECKS: dict[str, tuple[Plant, tuple[night_sims.Sim, ...], str]] = {
    'a simulation nobody starts': (
        file('tb/verilator/tenth/run.py', "print('toy: PASS')"), (), 'tb/verilator/tenth/run.py: nothing starts it'),
    'its line dropped from the workflow': (workflow('true'), (), NO_START),
    'its line in a comment': (workflow(f'# {CI_START}'), (), NO_START),
    'its line in a comment behind a command': (workflow(f'true # {CI_START}'), (), NO_START),
    'its step switched off': (workflow(CI_START, step='false'), (), NO_START),
    'its job switched off': (workflow(CI_START, job='${{ false }}'), (), NO_START),
    'its line behind an alternative': (unclear(f'true || {CI_START}')),
    'its line behind a command that can fail': (unclear(f'false && {CI_START}')),
    'its line in a branch': (unclear(f'if false; then\n  {CI_START}\nfi')),
    'its line in a function': (unclear(f'never() {{\n  {CI_START}\n}}')),
    'its line after an exit': (unclear(f'exit 0\n{CI_START}')),
    'its step under a condition that is always false': (unclear(CI_START, step='${{ 1 == 2 }}')),
    'its job under a condition that is always false': (unclear(CI_START, job='${{ 1 == 2 }}')),
    'only its self-test in the workflow': (workflow(CI_START.replace('--ci', '--self-test')), (), NO_START),
    'a line that names it without a start': (
        workflow(f'{CI_START}\necho {CI_START}'), (), f'w.yml: `echo {CI_START}` names a simulation'),
    'only its self-test in the LiteX legs': (file(MEMBER, "member('red_exit', 'v', '--self-test')"), (), NO_MEMBER),
    'its LiteX member gone': (lambda root: (root / MEMBER).unlink(), (), NO_MEMBER),
    'its LiteX member never called': (file(MEMBER, "def never():\n    member('red_exit', 'v')"), (), NO_MEMBER),
    'its LiteX member not among the legs': (
        file('scripts/ci_litex_legs.py', '# test_red_exit\nLEGS = []'), (), NO_MEMBER),
    'a list entry whose script is gone': (
        lambda root: None, (toy('gone'),), 'gone: the night list starts tb/verilator/gone/run.py, which is not there'),
    'a list entry with an option that is gone': (
        lambda root: None, (toy('ok', options=('--build-dir', '{out}', '--old')),),
        'ok: tb/verilator/ok/run.py has no option --old'),
    'a list entry with an option in a comment': (
        file(night_sims.bench('ok'), "# parser.add_argument('--build-dir')"), (),
        'ok: tb/verilator/ok/run.py has no option --build-dir'),
    'only its self-test in the night list': (
        workflow('true'), (toy('no_verdict', options=('--self-test',)),), NO_START),
    'a self-test nobody starts': (
        file('scripts/new_selftest.py'), (), 'scripts/new_selftest.py: nothing starts it'),
    'a self-test whose class alone is imported': (
        file('scripts/tool.py', 'from kit_selftest import Arms'), (), 'scripts/kit_selftest.py: nothing starts it'),
    'a self-test imported in a comment': (
        file('scripts/tool.py', '# from kit_selftest import selftest'), (),
        'scripts/kit_selftest.py: nothing starts it'),
    'a self-test dropped from the night list': (
        file('scripts/long_selftest.sh'), (), 'scripts/long_selftest.sh: nothing starts it'),
    'an owed simulation that has a start': (
        file(MEMBER, "member('red_exit', 'v')\nmember('owed', 'v')"), (),
        'tb/verilator/owed/run.py: UNSTARTED names it'),
    'an owed simulation that is gone': (
        lambda root: (root / 'tb/verilator/owed/run.py').unlink(), (), 'tb/verilator/owed/run.py: UNSTARTED names it'),
}


def write(path: Path, text: str) -> None:
    """A file of a toy tree."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text + '\n')


def home_tree(root: Path) -> None:
    """A tree in which every simulation has its start: by the list, a workflow or the LiteX legs, or is owed."""
    for name in ('ok', 'no_verdict', 'red_exit'):
        write(root / night_sims.bench(name), TOYS[name])
    write(root / 'tb/verilator/owed/run.py', '')
    write(root / 'scripts/kit_selftest.py', '')
    write(root / 'scripts/tool.py', 'from kit_selftest import selftest')
    write(root / 'tb/verilator/suite/Makefile', '')
    write(root / 'tb/verilator/suite/run.py', '')
    workflow(f'cd . && \\\n  X=1 {CI_START}')(root)
    write(root / 'scripts/ci_litex_legs.py', "LEGS = ['test_red_exit']")
    write(root / MEMBER, "member('red_exit', 'v', '--build-dir', '{out}')")


def checked(plant: Plant, more: tuple[night_sims.Sim, ...]) -> list[str]:
    """The findings on the toy tree with one defect, its page's table made for the tree as it then is."""
    with tempfile.TemporaryDirectory() as scratch:
        root, sims = Path(scratch), (toy('ok'), *more)
        home_tree(root)
        plant(root)
        write(root / night_homes.PAGE, night_homes.table(night_homes.starts(root, sims)))
        return night_homes.findings(root, sims)


def stale_table() -> list[str]:
    """The findings when the page's table names an older list."""
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        home_tree(root)
        write(root / night_homes.PAGE, night_homes.table(night_homes.starts(root, [toy('ok')])))
        return night_homes.findings(root, [toy('ok', minutes=9)])


def check_cases() -> dict[str, bool]:
    """Each planted defect against its one finding, beside a sound tree without any."""
    with mock.patch.object(night_homes, 'UNSTARTED', {night_sims.bench('owed'): '#1'}):
        judged = {'a sound tree': checked(lambda root: None, ()) == []}
        for name, (plant, more, words) in CHECKS.items():
            found = checked(plant, more)
            judged[name] = len(found) == 1 and found[0].startswith(words)
        stale = stale_table()
        judged['a stale table'] = len(stale) == 1 and stale[0].startswith(night_homes.PAGE)
    return judged


def nights(cases: tuple[Callable[[Case], bool], ...]) -> dict[str, bool]:
    """Each night in a directory of its own."""
    judged = {}
    for one in cases:
        with tempfile.TemporaryDirectory() as scratch:
            case = Case(Path(scratch).resolve())
            try:
                judged[one.__doc__ or one.__name__] = one(case)
            finally:
                case.clear()
    return judged


def main(service: bool = False, service_worker: bool = False) -> int:
    """Run the selected partition; neither missing cases nor unavailable services pass."""
    error = partition_error()
    if error:
        print('FAIL', error)
        return 1
    if service:
        return service_cases()
    if service_worker:
        judged = nights(SERVICE_CASES)
    else:
        for case in SERVICE_CASES:
            print(f'EXCLUDED {case.__name__}: requires a user service; run selftest --service')
        judged = check_cases() | nights(CI_CASES)
        judged['unassigned case refused'] = bool(partition_error(CI_CASES[1:]))
        judged['double assignment refused'] = bool(partition_error((*CI_CASES, SERVICE_CASES[0])))
        with mock.patch.object(subprocess, 'run', side_effect=FileNotFoundError('no service manager')):
            judged['no service manager refused'] = service_cases() != 0
    for name, passed in judged.items():
        print('PASS' if passed else 'FAIL', name)
    wrong = sum(not passed for passed in judged.values())
    print(f'night_list self-test: {len(judged) - wrong} of {len(judged)} cases pass')
    return 1 if wrong else 0
