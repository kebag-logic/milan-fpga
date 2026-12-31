#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The long simulations and self-tests, for the machine that runs at night (#1230).

They take from minutes to hours, so no pull request waits for them. night_sims.py is the list.
`run` starts one service of the user's service manager, which holds the CPUs and the memory. In it those that are due
run once each, in a fresh copy of one commit, until one fixed time. When that service ends, or is stopped, all of them
end with it. Each adds one line to OUT/nights.txt: date, time, commit, name, result, seconds, folder.

  green        it ended by itself in time with exit status 0; its log ends with its verdict and has each name once
  red          it ended by itself in time, in any other way
  cut off      nothing says that it ended by itself in time
  not started  due, but the night was over, or memory, disk or a submodule was missing

  night_list.py run OUT --cpus 64-71 --memory-gb 48 --until 06:00
  night_list.py check        every simulation and self-test has something that starts it (night_homes.py)
  night_list.py table        the table of docs/testing/TESTING.md that `check` compares
  night_list.py selftest     CI cases; --service runs cases requiring the service manager

Exit status of `run`: 0 all green, 1 one is red, 3 none is red but one is cut off or not started, 2 the night did not
start."""
import argparse
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from night_sims import NAMES, SIMS, SUBMODULES, Sim, result_error

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ('green', 'red', 'cut off', 'not started')
#: From this length on, two do not run side by side, or they would keep the short ones out.
LONG_MIN = 300
#: Of the machine that runs the night: it starts the service and holds it to its limits.
MEMORY_LIMITER = 'systemd-run'
UNIT = 'night-list'
#: From the request to stop until the kill.
GRACE_S = 10
#: What stands around a simulation: the end of the night, its record, its command. It starts nothing after that end. The
#: record says that the simulation ended by itself: whoever stops the service stops this shell too, and the second
#: covers a simulation that obeys sooner than its shell.
AROUND = ('[ "$(date +%s)" -lt "$1" ] || exit; end=$2; shift 2; "$@"; status=$?; at=$(date +%s.%N); sleep 1; '
          'echo "$status $at" > "$end.new" && mv "$end.new" "$end"')
LINE = re.compile(rf'(\d{{4}}-\d\d-\d\d) (\d\d:\d\d) \w+ (\w+) ({"|".join(RESULTS)})\b.*')


@dataclass
class Settings:
    """What one night is given."""
    out: Path
    #: Of the whole night.
    memory_gb: float
    #: Seconds of the epoch.
    until: float
    commit: str
    slots: int = 2
    #: The variables that a simulation gets, beside those of `Night.start`.
    env: tuple[str, ...] = ()
    root: Path = ROOT
    submodules: tuple[str, ...] = SUBMODULES
    most_disk_pct: float = 80
    poll_s: float = 1


@dataclass
class Job:
    """A simulation that is running, with the shell around it and its folder."""
    sim: Sim
    shell: subprocess.Popen
    folder: Path
    started: float = field(default_factory=time.monotonic)

    def left_over(self) -> str:
        """Why the log cannot yet be final, or an empty string."""
        target = (self.folder / 'run.log').stat()
        for process in service_processes():
            try:
                for fd in (process / 'fd').iterdir():
                    try:
                        opened = fd.stat()
                        if (opened.st_dev, opened.st_ino) == (target.st_dev, target.st_ino):
                            return 'still writing after its end'
                    except FileNotFoundError:
                        pass  # The descriptor closed while we looked.
            except FileNotFoundError:
                pass  # The process ended while we looked.
            except PermissionError:
                return 'cannot inspect a process of this service'
        return ''


def service_processes() -> Iterable[Path]:
    """The unit's processes, including children which changed process group or subgroup."""
    group = next(line[3:] for line in Path('/proc/self/cgroup').read_text().splitlines() if line.startswith('0::'))
    root = Path('/sys/fs/cgroup') / group.lstrip('/')
    for members in (root / 'cgroup.procs', *root.glob('**/cgroup.procs')):
        try:
            yield from (Path('/proc') / pid for pid in members.read_text().split())
        except FileNotFoundError:
            pass  # A subgroup can disappear when its last child ends.


def cpu_list(text: str) -> str:
    """A list of CPUs such as `64-71,80`, checked."""
    for part in text.split(','):
        first, _, last = part.partition('-')
        if int(first) > int(last or first):
            raise argparse.ArgumentTypeError(f'{part} is no range of CPUs')
    return text


def next_time(text: str) -> float:
    """The next HH:MM from now on, in seconds of the epoch."""
    now = datetime.now()
    then = datetime.combine(now, datetime.strptime(text, '%H:%M').time())
    return (then if then > now else then + timedelta(days=1)).timestamp()


def git(root: Path, *arguments: str) -> str:
    """What a git command prints."""
    return subprocess.run(['git', '-C', str(root), *arguments], check=True, capture_output=True, text=True).stdout


def snapshot(root: Path, commit: str, copy: Path, submodules: Iterable[str] = ()) -> None:
    """A clean copy of a commit and of the submodules it names."""
    git(root, 'clone', '--quiet', '--shared', '--no-checkout', str(root), str(copy))
    git(copy, 'checkout', '--quiet', '--detach', commit)
    for path in submodules:
        if not (root / path / '.git').exists():
            raise FileNotFoundError(f'the submodule {path} is not checked out')
        snapshot(root / path, git(copy, 'rev-parse', f'{commit}:{path}').strip(), copy / path)


def available_gb() -> float:
    """The memory the machine can still give."""
    rows = Path('/proc/meminfo').read_text().splitlines()
    return int(next(row for row in rows if row.startswith('MemAvailable:')).split()[1]) / 2**20


def last_runs(log: Path, results: Iterable[str]) -> dict[str, datetime]:
    """For each simulation, the newest line of the log with one of these results."""
    newest: dict[str, datetime] = {}
    for line in log.read_text().splitlines() if log.is_file() else ():
        row = LINE.fullmatch(line)
        if row and row[4] in results:
            newest[row[3]] = datetime.strptime(f'{row[1]} {row[2]}', '%Y-%m-%d %H:%M')
    return newest


def due(sims: Iterable[Sim], log: Path, now: datetime) -> list[Sim]:
    """What is due. A cut run stays due, but goes behind those that did not start since: the order is that of the last
    start, then the longest first."""
    finished, started = last_runs(log, ('green', 'red')), last_runs(log, ('green', 'red', 'cut off'))
    # half a day less, since no two nights start at the same minute
    chosen = [sim for sim in sims
              if now - finished.get(sim.name, datetime.min) >= timedelta(days=sim.every_days - 0.5)]
    return sorted(chosen, key=lambda sim: (started.get(sim.name, datetime.min).date(), -sim.minutes))


def judge(end: str, log: str, sim: Sim, until: float) -> tuple[str, str]:
    """The result, and why it is not green: from the record of its end, then from its log."""
    if not end:
        return 'cut off', 'nothing says that it ended by itself'
    status, at = end.split()
    if float(at) >= until:
        return 'cut off', 'it ended after the end of the night'
    if status != '0':
        return 'red', f'exit status {status}'
    if not re.search(rf'(?:\A|\n)(?:{sim.verdict})\s*\Z', log):
        return 'red', 'its log does not end with its verdict'
    found, wanted = re.findall(sim.named, log, re.MULTILINE) if sim.named else [], list(NAMES.get(sim.name, []))
    if sorted(found) != sorted(wanted):
        other = sorted({name for name in (*found, *wanted) if found.count(name) != wanted.count(name)})
        return 'red', f'{len(found)} results in place of {len(wanted)}: {" ".join(other[:5])}'
    error = result_error(sim, log, wanted)
    return ('red', error) if error else ('green', '')


class Night:
    """One night: what waits, what runs, and the lines it writes."""

    def __init__(self, settings: Settings, sims: Iterable[Sim]) -> None:
        self.settings, self.sims, self.log = settings, tuple(sims), settings.out / 'nights.txt'
        self.results, self.running, self.stopped = {}, [], False
        self.recover()
        self.waiting = due(self.sims, self.log, datetime.now())

    def write(self, *texts: str) -> None:
        """Append lines to the log, all at once."""
        with self.log.open('a') as log:
            log.write(''.join(f'{datetime.now():%Y-%m-%d %H:%M} {text}\n' for text in texts))

    def record(self, sim: Sim, result: str, rest: str) -> None:
        """The line of one simulation."""
        self.results[sim.name] = result
        self.write(f'{self.settings.commit[:8]} {sim.name} {result} {rest}')

    def recover(self) -> None:
        """Write the line of each run whose runner died before it could: its folder is there, and no line names it."""
        log = self.log.read_text() if self.log.is_file() else ''
        self.write(*(f'unknown {folder.name.split("_", 2)[2]} cut off 0 s {folder.name}: its runner died'
                     for folder in sorted(self.settings.out.glob('????-??-??_??????_*')) if folder.name not in log))

    def short_of(self) -> str:
        """What the machine lacks for one more simulation, or nothing."""
        disk = shutil.disk_usage(self.settings.out)
        if available_gb() < self.settings.memory_gb / self.settings.slots:
            return 'too little memory'
        return 'the disk is too full' if 100 * disk.used / disk.total > self.settings.most_disk_pct else ''

    def fitting(self) -> Sim | None:
        """The next one that ends before the night does."""
        left = (self.settings.until - time.time()) / 60
        most = min([left] + [LONG_MIN - 1 for job in self.running if job.sim.minutes >= LONG_MIN])
        return next((sim for sim in self.waiting if left > 0 and sim.minutes <= most), None)

    def start(self, sim: Sim) -> None:
        """Start one simulation in a folder and a copy of its own."""
        self.waiting.remove(sim)
        folder = self.settings.out / f'{datetime.now():%Y-%m-%d_%H%M%S}_{sim.name}'
        (folder / 'tmp').mkdir(parents=True)
        try:
            snapshot(self.settings.root, self.settings.commit, folder / 'tree', self.settings.submodules)
        except (OSError, subprocess.CalledProcessError) as error:
            self.record(sim, 'not started', f'0 s {folder.name}: {error}')
            return
        script = str(folder / 'tree' / sim.script)
        command = [*(('/bin/bash',) if script.endswith('.sh') else (sys.executable, '-B')), script,
                   *(option.format(out=folder / 'build') for option in sim.options)]
        env = {name: os.environ[name] for name in ('PATH', 'HOME', *self.settings.env) if name in os.environ}
        env |= {'TMPDIR': str(folder / 'tmp'), 'PYTHONDONTWRITEBYTECODE': '1', 'COURSIER_MODE': 'offline',
                'SBT_OPTS': '-Dsbt.offline=true'}
        with (folder / 'run.log').open('w') as log:
            around = ['/bin/sh', '-c', AROUND, 'around', str(math.ceil(self.settings.until)), str(folder / 'end')]
            self.running.append(Job(sim, subprocess.Popen(
                [*around, *command], cwd=folder / 'tree', env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                start_new_session=True), folder))

    def collect(self) -> None:
        """Take the simulations whose shell has ended."""
        for job in [job for job in self.running if job.shell.poll() is not None]:
            self.running.remove(job)
            left_over = job.left_over()
            end, log = (path.read_text(errors='replace') if path.is_file() else ''
                        for path in (job.folder / 'end', job.folder / 'run.log'))
            result, why = judge(end, log, job.sim, self.settings.until)
            if left_over:
                result, why = 'cut off', left_over
            for part in ('build', 'tree') if result == 'green' else ():
                shutil.rmtree(job.folder / part, ignore_errors=True)
            self.line(job, result, why)

    def line(self, job: Job, result: str, why: str) -> None:
        """The line of a simulation that was started."""
        self.record(job.sim, result, f'{time.monotonic() - job.started:.0f} s {job.folder.name}'
                    + (f': {why}' if why else ''))

    def go(self) -> int:
        """Run the night and write its lines; its exit status. What still runs then ends with the service."""
        self.write(f'{self.settings.commit[:8]} NIGHT begins: {", ".join(sim.name for sim in self.waiting)}')
        while time.time() < self.settings.until and not self.stopped:
            self.collect()
            while len(self.running) < self.settings.slots and not self.short_of() and (sim := self.fitting()):
                self.start(sim)
            if not self.running and not self.fitting():
                break
            time.sleep(self.settings.poll_s)
        self.collect()
        told = 'the night was stopped' if self.stopped else ''
        for job in self.running:
            self.line(job, 'cut off', told or 'the night is over')
        for sim in self.waiting:
            self.record(sim, 'not started', f'0 s: {told or self.short_of() or "it no longer fits before the end"}')
        return self.finish()

    def finish(self) -> int:
        """The night in one line."""
        named = {result: [name for name, got in self.results.items() if got == result] for result in RESULTS}
        named['not due'] = [sim.name for sim in self.sims if sim.name not in self.results]
        self.write(f'{self.settings.commit[:8]} NIGHT: ' + '; '.join(
            f'{result} {len(names)}' + (f' ({", ".join(names)})' if names else '') for result, names in named.items()))
        return 1 if named['red'] else 3 if named['cut off'] or named['not started'] else 0


def night(settings: Settings, sims: Iterable[Sim] = SIMS) -> int:
    """One night, in the service that `run` starts."""
    tonight = Night(settings, sims)
    signal.signal(signal.SIGTERM, lambda *_: setattr(tonight, 'stopped', True))
    return tonight.go()


def service(settings: Settings, cpus: str, unit: str = UNIT) -> list[str]:
    """The command in front of a night's own that makes it a service with its limits."""
    limits = (f'CPUAffinity={cpus}', f'MemoryMax={settings.memory_gb}G', 'MemorySwapMax=0', 'OOMPolicy=continue',
              'Nice=19', f'TimeoutStopSec={GRACE_S}')
    env = [f'--setenv={name}={os.environ[name]}' for name in ('PATH', 'HOME', *settings.env) if name in os.environ]
    return [MEMORY_LIMITER, '--user', '--quiet', '--wait', '--collect', f'--unit={unit}',
            *(word for limit in limits for word in ('-p', limit)), *env]


def run(settings: Settings, cpus: str) -> int:
    """Start the night as a service and wait for it. The commit and the end are settled here, once."""
    settings.out.mkdir(parents=True, exist_ok=True)
    try:
        head = git(settings.root, 'rev-parse', '--verify', settings.commit + '^{commit}').strip()
        given = json.dumps([str(settings.out), settings.memory_gb, settings.until, head, settings.slots,
                            settings.env, str(settings.root)])
        # The runner and its startup checks must describe the same commit before the service imports them.
        with tempfile.TemporaryDirectory(prefix='runner-', dir=settings.out) as pinned:
            for name in ('night_list.py', 'night_sims.py', 'night_names.json',
                         'night_list_selftest.py', 'night_homes.py'):
                Path(pinned, name).write_text(git(settings.root, 'show', f'{head}:scripts/{name}'))
            done = subprocess.run([*service(settings, cpus), sys.executable, '-B', str(Path(pinned, 'night_list.py')),
                                   'night', given], check=False, stderr=subprocess.PIPE, text=True)
        why = done.stderr
    except (OSError, subprocess.CalledProcessError) as error:
        why = f'{error} {getattr(error, "stderr", "")}'
    if not why:
        return done.returncode
    with (settings.out / 'nights.txt').open('a') as log:
        log.write(f'{datetime.now():%Y-%m-%d %H:%M} unknown NIGHT did not start: {" ".join(why.split())}\n')
    return 2


def checked_night(settings: Settings) -> int:
    """Refuse the night before any simulation starts if its service controls fail."""
    import night_list_selftest
    if night_list_selftest.main(service=True):
        with (settings.out / 'nights.txt').open('a') as log:
            log.write(f'{datetime.now():%Y-%m-%d %H:%M} unknown NIGHT did not start: service self-test failed\n')
        return 2
    return night(settings)


def check() -> int:
    """Print what night_homes.py finds wrong."""
    import night_homes
    wrong = night_homes.findings(ROOT, SIMS)
    print(*wrong, f'night_list check: {"FAIL" if wrong else "PASS"} ({len(wrong)} finding(s))', sep='\n')
    return 1 if wrong else 0


def table() -> int:
    """Print the table of TESTING.md."""
    import night_homes
    print(night_homes.table(night_homes.starts(ROOT, SIMS)))
    return 0


def main() -> int:
    """Read the command line."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    plain: dict[str, Callable[[], int]] = {'check': check, 'table': table}
    for name, function in plain.items():
        commands.add_parser(name, help=function.__doc__)
    tests = commands.add_parser('selftest', help='Run the self-test.').add_mutually_exclusive_group()
    tests.add_argument('--service', '--services', action='store_true')
    tests.add_argument('--service-worker', action='store_true', help=argparse.SUPPRESS)
    commands.add_parser('night', help='What `run` starts as a service.').add_argument('given', type=json.loads)
    one = commands.add_parser('run', help='Run one night.')
    one.add_argument('out', type=Path, help='keeps nights.txt and a folder for each run')
    one.add_argument('--cpus', type=cpu_list, required=True)
    one.add_argument('--memory-gb', type=float, required=True, help='for the whole night')
    one.add_argument('--until', type=next_time, required=True, help='HH:MM')
    one.add_argument('--slots', type=int, default=2, help='simulations at one time')
    one.add_argument('--commit', default='HEAD', help='of this checkout')
    one.add_argument('--env', nargs='+', default=(), metavar='NAME', help='variables that the simulations need')
    arguments = vars(parser.parse_args())
    command = arguments.pop('command')
    if command in plain:
        return plain[command]()
    if command == 'selftest':
        import night_list_selftest
        return night_list_selftest.main(**arguments)
    if command == 'night':
        out, *rest, root = arguments['given']
        return checked_night(Settings(Path(out), *rest, root=Path(root)))
    if not arguments['out'].is_absolute() or arguments['out'].resolve().is_relative_to(ROOT):
        parser.error('OUT is an absolute path outside the checkout')
    cpus = arguments.pop('cpus')
    return run(Settings(**arguments), cpus)


if __name__ == '__main__':
    sys.exit(main())
