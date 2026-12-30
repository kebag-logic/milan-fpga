# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The self-test of night_list.py: nights of small stand-ins in a git tree of their own, and planted defects for
its check. Each case says what the log must hold; a cut run that printed its verdict is the case that matters most."""
import json
import os
import signal
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import night_homes
import night_list as night
from process_test_support import identity

#: The stand-ins, each a run.py. The option is there for the check's cases.
TOYS = {
    'ok': "print('toy: PASS')  # '--build-dir'",
    'red_exit': "print('toy: PASS'); raise SystemExit(1)",
    'no_verdict': "print('built')  # '--self-test'",
    'half_line': "print('not yet toy: PASS')",
    'slow': "import time; print('toy: PASS', flush=True); time.sleep(60)",
    'child': ("import os, subprocess, time; print('toy: PASS', flush=True); child = subprocess.Popen(['sleep', '60']); "
              "open(os.environ['TMPDIR'] + '/pid', 'w').write(str(child.pid)); time.sleep(60)"),
    'stubborn': ("import os, signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                 "open(os.environ['TMPDIR'] + '/pid', 'w').write(str(os.getpid())); time.sleep(60)"),
    'edits': "from pathlib import Path; Path(__file__).write_text('changed'); print('toy: PASS')",
}


def toy(name: str, **changed: object) -> night.Sim:
    """A stand-in as an entry of the list."""
    return replace(night.Sim(name, night.bench(name), ('--build-dir', '{out}'), 'toy: PASS', 0), **changed)


class Limited(night.Sim):
    """A stand-in with a time limit of a second."""

    def limit_s(self) -> float:
        """One second."""
        return 1


def commit(root: Path) -> None:
    """Record the tree as it is."""
    for command in (['init', '-q'], ['add', '-A'],
                    ['-c', 'user.name=t', '-c', 'user.email=t@example.org', 'commit', '-q', '-m', 'toys']):
        subprocess.run(['git', '-C', str(root), *command], check=True)


def toy_tree(root: Path) -> None:
    """A repository with the stand-ins."""
    for name, text in TOYS.items():
        folder = root / night_homes.BENCHES / name
        folder.mkdir(parents=True)
        (folder / 'run.py').write_text(text + '\n')
    commit(root)


def alive(pid: str) -> bool:
    """Whether the process still runs: one that ended and waits to be collected does not."""
    found = identity(int(pid))
    return found is not None and found[1] != 'Z'


def ends(pid: str) -> bool:
    """Whether the process is gone within 20 s: a killed one takes a moment, a forgotten stand-in sleeps for 60 s."""
    until = time.monotonic() + 20
    while alive(pid) and time.monotonic() < until:
        time.sleep(0.01)
    return not alive(pid)


class Case:
    """One case in a scratch directory: a tree, an output directory and the settings of a night."""

    def __init__(self, scratch: Path) -> None:
        self.root = scratch / 'tree'
        toy_tree(self.root)
        self.window = scratch / 'window'
        self.settings = night.Settings(out=scratch / 'out', cpus=os.sched_getaffinity(0), memory_gb=0.01,
                                       until=time.time() + 600, window_file=self.window, window_cpus=set(),
                                       most_disk_pct=100, root=self.root, scope=False, poll_s=0.05)
        self.settings.out.mkdir()

    def run(self, *sims: night.Sim) -> tuple[int, dict[str, str]]:
        """A night: its exit status, and each simulation's result with its reason."""
        status = night.Night(self.settings, sims).go()
        found = {}
        for line in (self.settings.out / 'nights.txt').read_text().splitlines():
            row = night.LINE.fullmatch(line)
            if row:
                found[row[3]] = row[4] + (': ' + line.split(' s: ', 1)[1] if ' s: ' in line else '')
        return status, found

    def once(self, pattern: str, count: int, action: Callable[[], None]) -> None:
        """Act when so many files of the output match the pattern and hold text, however slow the host is."""
        def wait() -> None:
            """Look until the files are there."""
            while sum(path.stat().st_size > 0 for path in self.settings.out.glob(pattern)) < count:
                time.sleep(0.05)
            action()
        threading.Thread(target=wait, daemon=True).start()

    def end_now(self) -> None:
        """Bring the night's end."""
        self.settings.until = time.time()

    def history(self, *rows: tuple[int, str, str]) -> None:
        """Lines of earlier nights: days ago, name, result."""
        with (self.settings.out / 'nights.txt').open('w') as log:
            for days, name, result in rows:
                log.write(f'{datetime.now() - timedelta(days=days):%Y-%m-%d %H:%M} 01234567 {name} {result} 5 s\n')

    def due(self, *sims: night.Sim) -> list[str]:
        """The names due now."""
        return [sim.name for sim in night.due(sims, self.settings.out / 'nights.txt', datetime.now())]


def results(case: Case) -> bool:
    """Green needs the exit status and the whole verdict line."""
    status, found = case.run(*(toy(name) for name in ('ok', 'red_exit', 'no_verdict', 'half_line')))
    words = {name: text.split(':')[0] for name, text in found.items()}
    return status == 1 and words == {'ok': 'green', 'red_exit': 'red', 'no_verdict': 'red', 'half_line': 'red'}


def all_green(case: Case) -> bool:
    """A green night exits 0, keeps the log and drops the build directory."""
    status, found = case.run(toy('ok'))
    folder = next(case.settings.out.glob('*_ok'))
    return status == 0 and found == {'ok': 'green'} and (folder / 'run.log').is_file() \
        and not (folder / 'build').exists() and not (case.settings.out / 'open.json').exists()


def limit(case: Case) -> bool:
    """A run past its time limit is cut off, though it had printed its verdict."""
    status, found = case.run(Limited('slow', night.bench('slow'), (), 'toy: PASS', 0))
    return status == 3 and found['slow'].startswith('cut off: its limit')


def night_end(case: Case) -> bool:
    """At the night's end the running one is cut off, and what waits is named."""
    case.settings.slots = 1
    case.once('*_slow/run.log', 1, case.end_now)
    status, found = case.run(toy('slow'), toy('ok'))
    return status == 3 and found == {'slow': "cut off: the night's end", 'ok': "not started: the night's end"}


def too_long(case: Case) -> bool:
    """What no longer fits before the night's end is not begun."""
    status, found = case.run(toy('ok'), toy('slow', minutes=50))
    return status == 3 and found == {'ok': 'green', 'slow': 'not started: no time left'}


def no_child_left(case: Case) -> bool:
    """A cut run's children go with it, and one that ignores the request is killed."""
    case.once('*/tmp/pid', 2, case.end_now)
    case.run(toy('child'), toy('stubborn'))
    pids = [path.read_text() for path in case.settings.out.glob('*/tmp/pid')]
    return len(pids) == 2 and all(ends(pid) for pid in pids)


def window(case: Case) -> bool:
    """An open window with a shared CPU keeps the night from starting."""
    case.settings.window_cpus = {min(case.settings.cpus)}
    case.window.touch()
    status, found = case.run(toy('ok'))
    return status == 2 and found == {'ok': 'not started: the measurement window is open and shares CPUs'}


def window_opens(case: Case) -> bool:
    """A window that opens in the night cuts it off."""
    case.settings.window_cpus = {min(case.settings.cpus)}
    case.once('*_slow/run.log', 1, case.window.touch)
    status, found = case.run(toy('slow'))
    return status == 3 and found == {'slow': 'cut off: the measurement window is open and shares CPUs'}


def window_elsewhere(case: Case) -> bool:
    """A window on other CPUs changes nothing."""
    case.settings.window_cpus = {max(case.settings.cpus) + 1}
    case.window.touch()
    return case.run(toy('ok')) == (0, {'ok': 'green'})


def changed_tree(case: Case) -> bool:
    """A changed tree is refused, an untracked file included."""
    (case.root / 'new.py').touch()
    status, found = case.run(toy('ok'))
    return status == 2 and found == {'ok': 'not started: the tree is changed: ?? new.py'}


def tree_changes(case: Case) -> bool:
    """A tree that changes in the night ends it, and the run that ended then is not green."""
    case.settings.slots = 1
    status, found = case.run(toy('edits', minutes=0.1), toy('ok'))
    return status == 1 and found == {'edits': 'red: the tree changed', 'ok': 'not started: the tree changed'}


def killed_runner(case: Case) -> bool:
    """The next night writes the lines that a killed runner still owed."""
    (case.settings.out / 'open.json').write_text(json.dumps(
        {'head': 'f' * 40, 'cut off': ['slow'], 'not started': ['red_exit']}))
    _, found = case.run(toy('ok'))
    text = (case.settings.out / 'nights.txt').read_text()
    return {name: word.split(':')[0] for name, word in found.items()} == {
        'slow': 'cut off', 'red_exit': 'not started', 'ok': 'green'} and text.count(' ffffffff ') == 2


def told_to_stop(case: Case) -> bool:
    """A request to stop the runner cuts the night off and still writes its lines."""
    runner = os.fork()
    if not runner:
        os._exit(night.run_night(case.settings, [toy('slow')]))
    case.once('*_slow/run.log', 1, lambda: os.kill(runner, signal.SIGTERM))
    status = os.waitstatus_to_exitcode(os.waitpid(runner, 0)[1])
    text = (case.settings.out / 'nights.txt').read_text()
    return status == 3 and 'slow cut off' in text and 'the runner was told to stop' in text


def second_night(case: Case) -> bool:
    """Two nights in one directory: the second does not start, and says so."""
    with (case.settings.out / 'lock').open('w') as lock:
        night.fcntl.flock(lock, night.fcntl.LOCK_EX)
        runner = os.fork()
        if not runner:
            os._exit(night.run_night(case.settings, [toy('ok')]))
        status = os.waitstatus_to_exitcode(os.waitpid(runner, 0)[1])
    text = (case.settings.out / 'nights.txt').read_text()
    return status == 2 and 'NIGHT did not start: another night' in text


def no_tree(case: Case) -> bool:
    """A tree that git cannot read: the night does not start, and says so."""
    case.settings.root = case.settings.out
    runner = os.fork()
    if not runner:
        os._exit(night.run_night(case.settings, [toy('ok')]))
    status = os.waitstatus_to_exitcode(os.waitpid(runner, 0)[1])
    return status == 2 and 'NIGHT did not start: ' in (case.settings.out / 'nights.txt').read_text()


def broken_runner(case: Case) -> bool:
    """An error of the runner itself leaves nothing running, and the next night writes the line."""
    broken = night.Night(case.settings, [toy('child')])

    def collect() -> None:
        """Fail once a simulation is under way."""
        if any(path.stat().st_size for path in case.settings.out.glob('*/tmp/pid')):
            raise ZeroDivisionError

    broken.collect = collect
    try:
        broken.go()
    except ZeroDivisionError:
        pids = [path.read_text() for path in case.settings.out.glob('*/tmp/pid')]
        return len(pids) == 1 and ends(pids[0]) and case.run(toy('ok')) == (
            0, {'child': 'cut off: an earlier night ended without its runner', 'ok': 'green'})
    return False


def short_machine(case: Case) -> bool:
    """Without the memory or the disk for it nothing starts, and the line says which."""
    case.settings.until, case.settings.memory_gb = time.time() + 1, 10**6
    memory = night.Night(case.settings, [toy('ok')])
    case.settings.memory_gb, case.settings.most_disk_pct, short = 0.01, 0, memory.short_of
    disk = memory.short_of()
    case.settings.memory_gb = 10**6
    return disk == 'the disk is too full' and short() == 'too little memory' and memory.go() == 3 \
        and memory.results == {'ok': 'not started'}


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


NIGHTS: tuple[Callable[[Case], bool], ...] = (
    results, all_green, limit, night_end, too_long, no_child_left, window, window_opens, window_elsewhere, changed_tree,
    tree_changes, killed_runner, told_to_stop, second_night, no_tree, broken_runner,
    short_machine, weekly, rotation)

WORKFLOW = '.github/workflows/w.yml'
MEMBER = 'sw/litex/test_red_exit.py'
#: A defect of the tree or of the list, and the words of its one finding besides the table's.
CHECKS: dict[str, tuple[Callable[[Path], None], tuple[night.Sim, ...], str]] = {
    'a simulation nobody starts': (
        lambda root: write(root / 'tb/verilator/tenth/run.py', "print('toy: PASS')"), (),
        'tb/verilator/tenth/run.py: nothing starts it'),
    'its line dropped from the workflow': (
        lambda root: write(root / WORKFLOW, ''), (), 'tb/verilator/no_verdict/run.py: nothing starts it'),
    'its line in a comment': (
        lambda root: write(root / WORKFLOW, '# run: python3 tb/verilator/no_verdict/run.py'), (),
        'tb/verilator/no_verdict/run.py: nothing starts it'),
    'only its self-test in the workflow': (
        lambda root: write(root / WORKFLOW, 'run: python3 tb/verilator/no_verdict/run.py --self-test'), (),
        'tb/verilator/no_verdict/run.py: nothing starts it'),
    'only its self-test in the LiteX legs': (
        lambda root: write(root / MEMBER, "member('red_exit', 'v', '--self-test')"), (),
        'tb/verilator/red_exit/run.py: nothing starts it'),
    'its LiteX member gone': (
        lambda root: (root / MEMBER).unlink(), (), 'tb/verilator/red_exit/run.py: nothing starts it'),
    'a list entry whose script is gone': (
        lambda root: None, (toy('gone'),), 'gone: the night list starts tb/verilator/gone/run.py, which is not there'),
    'a list entry with an option that is gone': (
        lambda root: None, (toy('ok', options=('--build-dir', '{out}', '--old')),),
        'ok: tb/verilator/ok/run.py has no option --old'),
    'only its self-test in the night list': (
        lambda root: write(root / WORKFLOW, ''), (toy('no_verdict', options=('--self-test',)),),
        'tb/verilator/no_verdict/run.py: nothing starts it'),
    'a self-test nobody starts': (
        lambda root: write(root / 'scripts/new_selftest.py', ''), (), 'scripts/new_selftest.py: nothing starts it'),
    'a self-test whose class alone is imported': (
        lambda root: write(root / 'scripts/tool.py', 'from kit_selftest import Arms'), (),
        'scripts/kit_selftest.py: nothing starts it'),
    'a self-test dropped from the night list': (
        lambda root: write(root / 'scripts/long_selftest.sh', ''), (), 'scripts/long_selftest.sh: nothing starts it'),
    'an owed simulation that has a start': (
        lambda root: write(root / 'sw/litex/test_owed.py', "member('owed', 'v')"), (),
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
        write(root / f'tb/verilator/{name}/run.py', TOYS[name])
    write(root / 'tb/verilator/owed/run.py', '')
    write(root / 'scripts/kit_selftest.py', '')
    write(root / 'scripts/tool.py', 'from kit_selftest import selftest')
    write(root / 'tb/verilator/suite/Makefile', '')
    write(root / 'tb/verilator/suite/run.py', '')
    write(root / WORKFLOW, 'run: python3 tb/verilator/no_verdict/run.py --ci')
    write(root / MEMBER, "member('red_exit', 'v', '--build-dir', '{out}')")


def checked(plant: Callable[[Path], None], more: tuple[night.Sim, ...]) -> list[str]:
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
    owed, night_homes.UNSTARTED = night_homes.UNSTARTED, {night.bench('owed'): '#1'}
    try:
        judged = {'a sound tree': checked(lambda root: None, ()) == []}
        for name, (plant, more, words) in CHECKS.items():
            found = checked(plant, more)
            judged[name] = len(found) == 1 and found[0].startswith(words)
        stale = stale_table()
        judged['a stale table'] = len(stale) == 1 and stale[0].startswith(night_homes.PAGE)
    finally:
        night_homes.UNSTARTED = owed
    return judged


def main() -> int:
    """Run every case and print each."""
    night.GRACE_S = 1
    judged = check_cases()
    for case in NIGHTS:
        with tempfile.TemporaryDirectory() as scratch:
            judged[(case.__doc__ or case.__name__).split('\n')[0]] = case(Case(Path(scratch)))
    for name, passed in judged.items():
        print('PASS' if passed else 'FAIL', name)
    wrong = sum(not passed for passed in judged.values())
    print(f'night_list self-test: {len(judged) - wrong} of {len(judged)} cases pass')
    return 1 if wrong else 0
