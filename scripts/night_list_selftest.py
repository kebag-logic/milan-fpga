# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The self-test of night_list.py: planted defects for its check, and nights of small stand-ins.

In the docs job a scripted service manager answers the runner, so nothing depends on the host. With --services the
stand-ins are real processes under this machine's service manager: what it is trusted for is tried there."""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import night_homes
import night_list as night

PASS = "print('toy: PASS', flush=True); "
OPTION = 'import argparse; argparse.ArgumentParser().add_argument("--build-dir"); '
#: The stand-ins, each a run.py.
TOYS = {
    'ok': OPTION + PASS,
    'red_exit': PASS + 'raise SystemExit(1)',
    'no_verdict': OPTION.replace('build-dir', 'self-test') + "print('built')",
    'half_line': "print('not yet toy: PASS')",
    'taken_back': PASS + "print('toy: FAIL')",
    'late': PASS + 'import time; time.sleep(1.7)',
    'slow': PASS + 'import time; time.sleep(60)',
    'child': PASS + "import subprocess; subprocess.Popen(['sleep', '60'])",
    'stubborn': 'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); ' + PASS + 'time.sleep(60)',
    'greedy': PASS + 'x = bytearray(200 << 20)',
}
#: What a scripted service manager says of each: nothing while it runs.
SAID = {**{name: 'success exited 0' for name in TOYS}, 'red_exit': 'exit-code exited 1', 'late': 'timeout exited 0',
        'slow': '', 'child': 'timeout exited 0', 'stubborn': 'timeout killed KILL', 'greedy': 'oom-kill killed KILL'}
LOGS = {'no_verdict': 'built', 'half_line': 'not yet toy: PASS', 'taken_back': 'toy: PASS\ntoy: FAIL'}


def toy(name: str, **changed: object) -> night.Sim:
    """A stand-in as an entry of the list."""
    return replace(night.Sim(name, night.bench(name), ('--build-dir', '{out}'), 'toy: PASS', 0), **changed)


def commit(root: Path, *more: str) -> None:
    """Record the tree as it is."""
    for command in (['init', '-q'], ['add', '-A'], *([more] if more else []),
                    ['-c', 'user.name=t', '-c', 'user.email=t@example.org', 'commit', '-q', '-m', 'toys']):
        subprocess.run(['git', '-C', str(root), *command], check=True, capture_output=True)


class Scripted(night.Services):
    """A service manager that ends each stand-in at once and says of it what SAID holds."""
    empty = True

    def start(self, sim: night.Sim, folder: Path, seconds: float, words: list[str], env: dict[str, str]) -> object:
        """The files of a run, and a client that has ended when its service has."""
        copied = words[-3] == f'{self.settings.out}/tree/{sim.script}'
        (folder / 'run.log').write_text(LOGS.get(sim.name, 'toy: PASS') + '\n' if copied else 'not the copy')
        if SAID[sim.name]:
            (folder / 'end').write_text(SAID[sim.name] + '\n')
        return SimpleNamespace(poll=lambda: 0 if SAID[sim.name] else None, kill=lambda: None)

    def stop_all(self) -> bool:
        """Whether nothing is left."""
        return self.empty


class Case:
    """One case in a scratch directory: a tree, an output directory and the settings of a night."""
    services: type[night.Services] = Scripted

    def __init__(self, scratch: Path) -> None:
        self.root, self.window = scratch / 'tree', scratch / 'window'
        for name, text in TOYS.items():
            write(self.root / night_homes.BENCHES / name / 'run.py', text)
        commit(self.root)
        self.settings = night.Settings(
            out=scratch / 'out', cpus=os.sched_getaffinity(0), memory_gb=0.0625, until=time.time() + 600,
            window_file=self.window, window_cpus=set(), most_disk_pct=100, root=self.root, poll_s=0.05,
            unit=f'night-selftest-{os.getpid()}')
        self.settings.out.mkdir()
        self.log = self.settings.out / 'nights.txt'

    def night(self, *sims: night.Sim) -> night.Night:
        """A night that has not begun."""
        return night.Night(self.settings, sims, self.services(self.settings))

    def found(self) -> dict[str, str]:
        """Each simulation's newest result with its reason."""
        rows = [(night.LINE.fullmatch(line), line) for line in self.log.read_text().splitlines()]
        return {row[3]: row[4] + (': ' + line.split(': ', 1)[1] if ': ' in line else '') for row, line in rows if row}

    def run(self, *sims: night.Sim) -> tuple[int, dict[str, str]]:
        """A night: its exit status, and the results."""
        return self.night(*sims).go(), self.found()

    def history(self, *rows: tuple[int, str, str]) -> None:
        """Lines of earlier nights: days ago, name, result."""
        self.log.write_text(''.join(
            f'{datetime.now() - timedelta(days=days):%Y-%m-%d %H:%M} 01234567 {name} {result} 5 s\n'
            for days, name, result in rows))

    def due(self, *sims: night.Sim) -> list[str]:
        """The names due now."""
        return [sim.name for sim in night.due(sims, self.log, datetime.now())]


def after_start(tonight: night.Night, then: Callable[[], object]) -> None:
    """Let something happen after each start."""
    start = tonight.start
    tonight.start = lambda sim: (start(sim), then())


WINDOW = 'the measurement window is open and shares CPUs'
NO_VERDICT = 'red: its log does not end with its verdict'
WORDS = {'ok': 'green', 'red_exit': 'red: exit-code exited 1', 'no_verdict': NO_VERDICT, 'half_line': NO_VERDICT,
         'taken_back': NO_VERDICT, 'child': 'cut off: its time was up', 'stubborn': 'cut off: its time was up',
         'greedy': 'red: oom-kill killed KILL'}


def results(case: Case) -> bool:
    """Green needs the manager's word, exit status 0 and a log that ends with the verdict."""
    with mock.patch.object(night, 'LEAST_LIMIT_MIN', 3 / 60):
        return case.run(*map(toy, WORDS)) == (1, WORDS)


def all_green(case: Case) -> bool:
    """A green night exits 0, keeps the log and drops the build directory."""
    case.night(toy('ok'))
    status, found = case.run(toy('ok'))
    folder = next(case.settings.out.glob('*_ok'))
    return (status, found) == (0, {'ok': 'green'}) and (folder / 'run.log').is_file() \
        and not (folder / 'build').exists() and ' NIGHT begins: ok\n' in case.log.read_text()


def limit(case: Case) -> bool:
    """A run that ends 0.7 s after its limit is not green, however rarely the runner looks."""
    case.settings.poll_s = 3
    with mock.patch.object(night, 'LEAST_LIMIT_MIN', 1 / 60):
        return case.run(toy('late')) == (3, {'late': 'cut off: its time was up'})


def seen_late(case: Case) -> bool:
    """A run that ended in time is green, though the runner sees it after the night's end."""
    case.settings.until, case.settings.poll_s = time.time() + 2, 3
    return case.run(toy('ok')) == (0, {'ok': 'green'})


def too_long(case: Case) -> bool:
    """What no longer fits before the night's end is not begun."""
    return case.run(toy('ok'), toy('late', minutes=50)) == (3, {'ok': 'green', 'late': 'not started: no time left'})


def window(case: Case) -> bool:
    """An open window with a shared CPU keeps the night from starting."""
    case.settings.window_cpus = {min(case.settings.cpus)}
    case.window.touch()
    return case.run(toy('ok')) == (2, {'ok': f'not started: {WINDOW}'})


def window_opens(case: Case) -> bool:
    """A window that opens in the night cuts it off."""
    case.settings.window_cpus = {min(case.settings.cpus)}
    tonight = case.night(toy('slow'))
    after_start(tonight, case.window.touch)
    return (tonight.go(), case.found()) == (3, {'slow': f'cut off: {WINDOW}'})


def window_between(case: Case) -> bool:
    """A window that opens with the first result keeps the second from starting."""
    case.settings.window_cpus, case.settings.slots = {min(case.settings.cpus)}, 1
    tonight = case.night(toy('ok', minutes=2), toy('late', minutes=1))
    record = tonight.record
    tonight.record = lambda *told: (record(*told), case.window.touch())
    return (tonight.go(), case.found()) == (3, {'ok': 'green', 'late': f'not started: {WINDOW}'}) \
        and not list(case.settings.out.glob('*_late'))


def window_elsewhere(case: Case) -> bool:
    """A window on other CPUs changes nothing."""
    case.settings.window_cpus = {max(case.settings.cpus) + 1}
    case.window.touch()
    return case.run(toy('ok')) == (0, {'ok': 'green'})


def left_running(case: Case) -> bool:
    """What cannot be stopped is said, by the exit status and in the night's line."""
    tonight = case.night(toy('slow'))
    after_start(tonight, lambda: (setattr(tonight, 'told', 'stop'), setattr(tonight.services, 'empty', False)))
    return tonight.go() == 4 and 'NIGHT left something running' in case.log.read_text()


def clean_copy(case: Case) -> bool:
    """The night runs the commit with its submodule, not the changed and untracked files of the checkout."""
    inner = case.root / 'part'
    write(inner / 'known', 'as committed')
    commit(inner)
    commit(case.root, 'add', 'part')
    write(inner / 'known', 'changed')
    write(case.root / night.bench('ok'), 'raise SystemExit(1)')
    write(case.root / 'new', '')
    copy = case.settings.out / 'tree'
    return case.run(toy('ok')) == (0, {'ok': 'green'}) and (copy / 'part/known').read_text() == 'as committed\n' \
        and not (copy / 'new').exists() and (copy / night.bench('ok')).read_text() == TOYS['ok'] + '\n'


LEFT = '2026-01-01_000000_slow'


def dead_runner(case: Case) -> bool:
    """The next night writes the line that a dead runner owed, once."""
    (case.settings.out / LEFT).mkdir()
    case.night()
    return case.run(toy('ok')) == (0, {'slow': 'cut off: its runner died', 'ok': 'green'}) \
        and case.log.read_text().count(LEFT) == 1


def line_was_there(case: Case) -> bool:
    """A run whose line was written before the runner died gets no second one."""
    (case.settings.out / LEFT).mkdir()
    case.log.write_text(f'2026-01-01 00:00 01234567 slow green 5 s {LEFT}\n')
    case.night()
    return case.found() == {'slow': 'green'}


def dead_group(case: Case) -> bool:
    """The member of a group that a dead runner had started counts as started."""
    (case.settings.out / LEFT).mkdir()
    return [sim.name for sim in case.night(toy('slow', group='g'), toy('ok', group='g')).waiting] == ['ok']


def no_commit(case: Case) -> bool:
    """A commit that is not there: the night does not start, and says so."""
    case.settings.commit = 'nowhere'
    return night.night(case.settings, [toy('ok')]) == 2 and 'NIGHT did not start: ' in case.log.read_text()


def no_manager(case: Case) -> bool:
    """Without a service manager, or with one that refuses, the night does not start, and says so."""
    refuses = case.root / 'refuses'
    write(refuses, '#!/bin/sh\necho no memory controller for $* >&2\nexit 1')
    refuses.chmod(0o755)
    got = []
    for program in ('/nowhere/run', str(refuses)):
        with mock.patch.object(night, 'MEMORY_LIMITER', program):
            got.append(night.run(case.settings, []))
    text = case.log.read_text()
    return got == [2, 2] and '/nowhere/run' in text and 'did not start: no memory controller for ' in text \
        and f'CPUAffinity={",".join(map(str, case.settings.cpus))}' in text


def limits(case: Case) -> bool:
    """Each simulation's service has every limit that this runner relies on."""
    case.settings.cpus = {4, 6}
    words = night.Services(case.settings).command(toy('ok'), Path('/f'), 9)
    unit = f'{case.settings.unit}.service'
    return {'RuntimeMaxSec=9.000', f'TimeoutStopSec={night.GRACE_S}', 'ExitType=cgroup', 'MemoryMax=0.0625G',
            'MemorySwapMax=0', 'CPUAffinity=4,6', 'Nice=19', f'BindsTo={unit}', f'After={unit}', '--wait',
            f'--slice={case.settings.unit.replace("-", "")}.slice'} <= set(words)


def ranges(_: Case) -> bool:
    """A range of CPUs that runs backwards or is empty is refused."""
    for text in ('81-80', '4,9-8', ''):
        try:
            night.cpu_set(text)
        except (ValueError, argparse.ArgumentTypeError):
            continue
        return False
    return night.cpu_set('64-66,80') == {64, 65, 66, 80}


def short_machine(case: Case) -> bool:
    """Without the memory or the disk for it nothing starts, and the line says which."""
    case.settings.until, case.settings.memory_gb = time.time() + 1, 10**6
    memory = case.run(toy('ok'))
    case.settings.until, case.settings.memory_gb, case.settings.most_disk_pct = time.time() + 1, 0.01, 0
    return (memory, case.run(toy('ok'))) == ((3, {'ok': 'not started: too little memory'}),
                                             (3, {'ok': 'not started: the disk is too full'}))


def weekly(case: Case) -> bool:
    """A weekly one is due seven days after it last finished; a cut run does not count."""
    sims = [toy(name, every_days=7) for name in ('ok', 'slow', 'child', 'edits')]
    case.history((3, 'ok', 'green'), (7, 'slow', 'red'), (3, 'child', 'cut off'), (9, 'edits', 'green'),
                 (2, 'edits', 'red'))
    return sorted(case.due(*sims)) == ['child', 'slow']


def rotation(case: Case) -> bool:
    """One of a group each night, the one whose last start is the longest ago, a cut one behind the others."""
    sims = [toy(name, group='g') for name in ('ok', 'slow', 'child')]
    never = case.due(*sims)
    case.history((3, 'ok', 'green'), (2, 'child', 'red'), (1, 'slow', 'cut off'))
    oldest = case.due(*sims)
    case.history((3, 'ok', 'cut off'), (2, 'child', 'red'), (1, 'slow', 'green'), (0, 'ok', 'cut off'))
    return (never, oldest, case.due(*sims)) == (['ok'], ['ok'], ['child'])


BOOT, REBOOT = 'ctrl_split_boot: PASS (0 finding(s))', 'ctrl_reboot: PASS (0 finding(s))'
CASES = ('# Saved-state cases on the split CPU, 1x1\n\n' + 'CASE valid pass: \n' * 6
         + 'CONTROL slow-step caught: x\n' * 4)
CAPTURE = json.dumps({'shape': night.SHAPE_1X1, 'captures': 16, 'sys_hz': 1, 'traffic': 'on', 'rows': []}, indent=2)
PLANTS = ('ctrl_split_boot self-test: 6 of 6 native controls as required; {} of 7 plants caught; '
          '0 placement controls wrong')
HOOKS = '{}, CPU 100 MHz on sys, bus 100 MHz, face arm {}: 118 groups, 1073 paths, 0 refusals, 7 findings'
#: For each entry the end of a whole run, then ends that it must not take: without one of its options, of another
#: point, or of a run that is not whole.
ENDS = {
    'chi_window_selftest': ('ctrl_chi_window self-test: PASS', 'ctrl_chi_window: PASS (0 finding(s))'),
    'region_decode_selftest': ('ctrl_region_decode self-test: PASS', 'ctrl_region_decode: PASS (0 finding(s))'),
    'split_boot_1x1': (BOOT, 'ctrl_split_boot: FAIL (1 finding(s))', BOOT + '\nctrl_split_boot: FAIL (1 finding(s))'),
    'split_boot_selftest': (PLANTS.format(7), BOOT, PLANTS.format(6)),
    'reboot_selftest': ('ctrl_reboot self-test: 9 of 9 plants and controls caught\n' + REBOOT, REBOOT,
                        'ctrl_reboot self-test: 8 of 9 plants and controls caught\n' + REBOOT),
    'nvm_target_1x1': (CASES, 'CONTROL slow-step caught: x', CASES.replace('1x1', '8x8'),
                       CASES.replace('caught', 'ESCAPED', 1), CASES.replace('CASE valid pass: \n', '', 1)),
    'nvm_capture_1x1': (CAPTURE, '  "captures": 16,', CAPTURE.replace('1x1', '8x8'), CAPTURE.replace('16', '2'),
                        CAPTURE.replace('"on"', '"off"')),
    **{f'hooks_{point}{end}': (HOOKS.format(point, arm), HOOKS.format(point, other), HOOKS.format(far, arm),
                               HOOKS.format(point, arm).replace('0 refusals', '1 refusals'))
       for point, far in (('1x1', '8x8'), ('8x8', '1x1'))
       for arm, other, end in (('idle', 'answering', ''), ('answering', 'idle', '_answering'))},
    'move_proof_selftest': ('move_proof self-test: 300/300 arms passed', 'move_proof self-test: 299/300 arms passed',
                            'move_proof self-test: 0/0 arms passed'),
    'act_ci_small_host': ('small-host runner control: PASS', 'small-host runner control: 1 FAILURE(S)'),
}


def endings(_: Case) -> bool:
    """Every entry takes the end of its own whole run, and no other."""
    got = {sim.name: [night.judge('success exited 0', 'x\n' + end + '\n', sim.verdict)[0] for end in ENDS[sim.name]]
           for sim in night.SIMS}
    return set(got) == set(ENDS) and all(words == ['green'] + ['red'] * (len(words) - 1) for words in got.values())


def outside(case: Case) -> bool:
    """A stop from outside ends the night: nothing new begins."""
    tonight = case.night(toy('slow', minutes=2), toy('ok'))
    case.settings.slots = 1
    after_start(tonight, lambda: eventually(lambda: spoke(case)) and subprocess.run(
        ['systemctl', '--user', 'stop', tonight.services.slice], check=True))
    why = 'the night was stopped from outside'
    return (tonight.go(), case.found()) == (3, {'slow': 'cut off: it was stopped from outside',
                                                'ok': f'not started: {why}'})


def killed_runner(case: Case) -> bool:
    """A killed runner leaves no simulation behind, and the next night writes its line."""
    unit, scripts = case.settings.unit + '-killed', str(Path(__file__).parent)
    settings = replace(case.settings, unit=unit)
    code = (f'import sys; sys.path.insert(0, {scripts!r}); from pathlib import PosixPath; import night_list as night; '
            f"from night_list import Settings, Sim; night.night({settings!r}, [{toy('slow')!r}])")
    runner = subprocess.Popen([night.MEMORY_LIMITER, '--user', '--quiet', '--wait', '--collect', f'--unit={unit}',
                               sys.executable, '-c', code], stderr=subprocess.DEVNULL)
    began = eventually(lambda: spoke(case))
    subprocess.run(['systemctl', '--user', 'kill', '--signal=KILL', unit], check=True)
    runner.wait()
    gone = eventually(lambda: not live(f'{unit}-slow'))
    case.night()
    return began and gone and case.found() == {'slow': 'cut off: its runner died'} \
        and night.Services(settings).stop_all()


def spoke(case: Case) -> bool:
    """Whether the slow stand-in runs."""
    return any('toy' in log.read_text() for log in case.settings.out.glob('*_slow/run.log'))


def eventually(true: Callable[[], bool]) -> bool:
    """Whether something becomes true within 20 s."""
    end = time.monotonic() + 20
    while not (got := true()) and time.monotonic() < end:
        time.sleep(0.02)
    return got


def live(unit: str) -> bool:
    """Whether the service manager still knows a service."""
    return subprocess.run(['systemctl', '--user', 'is-active', unit], check=False, capture_output=True,
                          text=True).stdout.strip() != 'inactive'


#: With the scripted service manager and with the machine's own.
NIGHTS: tuple[Callable[[Case], bool], ...] = (
    results, all_green, limit, seen_late, too_long, window, window_opens, window_between, window_elsewhere, clean_copy,
    dead_runner, dead_group, short_machine)
SCRIPTED = (left_running, line_was_there, no_commit, no_manager, limits, ranges, weekly, rotation,
            endings)
REAL = (outside, killed_runner)

WORKFLOW = '.github/workflows/w.yml'
MEMBER = 'sw/litex/test_red_exit.py'
CI_START = f'python3 {night.bench("no_verdict")} --ci'
NO_START = f'{night.bench("no_verdict")}: nothing starts it'
NO_MEMBER = f'{night.bench("red_exit")}: nothing starts it'
Plant = Callable[[Path], None]


def workflow(run: str, job: str = 'success()', step: str = 'success()') -> Plant:
    """A workflow of one step."""
    text = json.dumps({'jobs': {'j': {'if': job, 'steps': [{'uses': 'checkout'}, {'if': step, 'run': run}]}}})
    return lambda root: write(root / WORKFLOW, text)


def file(path: str, text: str = '') -> Plant:
    """One file of the tree, new or replaced."""
    return lambda root: write(root / path, text)


#: A defect of the tree or of the list, and the words of its one finding besides the table's.
CHECKS: dict[str, tuple[Plant, tuple[night.Sim, ...], str]] = {
    'a simulation nobody starts': (
        file('tb/verilator/tenth/run.py', "print('toy: PASS')"), (), 'tb/verilator/tenth/run.py: nothing starts it'),
    'its line dropped from the workflow': (workflow('true'), (), NO_START),
    'its line in a comment': (workflow(f'# {CI_START}'), (), NO_START),
    'its line in a comment behind a command': (workflow(f'true # {CI_START}'), (), NO_START),
    'its step switched off': (workflow(CI_START, step='false'), (), NO_START),
    'its job switched off': (workflow(CI_START, job='${{ false }}'), (), NO_START),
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
        file(night.bench('ok'), "# parser.add_argument('--build-dir')"), (),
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
        write(root / night.bench(name), TOYS[name])
    write(root / 'tb/verilator/owed/run.py', '')
    write(root / 'scripts/kit_selftest.py', '')
    write(root / 'scripts/tool.py', 'from kit_selftest import selftest')
    write(root / 'tb/verilator/suite/Makefile', '')
    write(root / 'tb/verilator/suite/run.py', '')
    workflow(f'cd . && \\\n  X=1 {CI_START}')(root)
    write(root / 'scripts/ci_litex_legs.py', "LEGS = ['test_red_exit']")
    write(root / MEMBER, "member('red_exit', 'v', '--build-dir', '{out}')")


def checked(plant: Plant, more: tuple[night.Sim, ...]) -> list[str]:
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
    with mock.patch.object(night_homes, 'UNSTARTED', {night.bench('owed'): '#1'}):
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
    for case in cases:
        with tempfile.TemporaryDirectory() as scratch:
            judged[case.__doc__ or case.__name__] = case(Case(Path(scratch).resolve()))
    return judged


def real_nights() -> dict[str, bool]:
    """The nights under this machine's service manager, beside a service that stands for the runner's."""
    Case.services, unit = night.Services, f'night-selftest-{os.getpid()}'
    subprocess.run([night.MEMORY_LIMITER, '--user', '--quiet', '--collect', f'--unit={unit}', 'sleep', '900'],
                   check=True)
    try:
        return nights(NIGHTS + REAL)
    finally:
        subprocess.run(['systemctl', '--user', 'stop', unit], check=True)


def main(services: bool = False) -> int:
    """Run every case and print each."""
    judged = real_nights() if services else check_cases() | nights(NIGHTS + SCRIPTED)
    for name, passed in judged.items():
        print('PASS' if passed else 'FAIL', name)
    wrong = sum(not passed for passed in judged.values())
    print(f'night_list self-test: {len(judged) - wrong} of {len(judged)} cases pass')
    return 1 if wrong else 0
