#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The long simulations and self-tests, for the machine that runs at night (#1230).

They take from minutes to hours, so no pull request waits for them. SIMS is the list, most of it the control CPU's.
`run` starts those that are due on the CPUs it is given, at nice 19 and each under a memory limit, until a fixed time.
It appends one line for each to OUT/nights.txt: date, time, commit, name, result, seconds. The result is one of four
words:

  green        exit status 0 and the simulation's own verdict line
  red          anything else that ran to its end
  cut off      stopped by this runner, or found unfinished after the runner itself was killed
  not started  due, but the night ended, never began, or lacked memory or disk

  night_list.py run OUT --cpus 64-71 --memory-gb 24 --until 06:00 --window-file FILE --window-cpus 56-63
  night_list.py list         what is in the list
  night_list.py check        every simulation and self-test has something that starts it (night_homes.py)
  night_list.py table        the table of docs/testing/TESTING.md that `check` compares
  night_list.py selftest     the runner on small stand-ins, and planted defects for `check`

`run` refuses a changed tree, and stops when it changes. While FILE exists, a measurement needs the window's CPUs for
itself: a night that shares one of them does not start, or stops. Exit status of `run`: 0 all green, 1 one is red, 3
none is red but one is cut off or not started, 2 the night did not start."""
import argparse
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ('green', 'red', 'cut off', 'not started')
#: A frozen machine's clock goes on, so no limit is shorter than this.
LEAST_LIMIT_MIN = 180
#: Of the machine that runs the night: it holds a simulation, and all it starts, to a memory limit.
MEMORY_LIMITER = 'systemd-run'
#: From the request to stop until the kill.
GRACE_S = 10
LINE = re.compile(rf'(\d{{4}}-\d\d-\d\d) (\d\d:\d\d) \w+ (\w+) ({"|".join(RESULTS)})\b.*')


@dataclass(frozen=True)
class Sim:
    """One run of a script. `{out}` in an option stands for its build directory."""
    name: str
    #: Its path from the root of the checkout: Python, or a shell script that ends with .sh.
    script: str
    options: tuple[str, ...]
    #: A regular expression for one whole line that only a finished, passing run prints.
    verdict: str
    #: What it takes as measured. It is cut off after twice as long.
    minutes: float
    every_days: int = 1
    #: Of the simulations of one group, a night starts the one whose last start is the longest ago.
    group: str = ''
    #: Its self-test also runs and grades the simulation as the checkout has it.
    whole: bool = False

    def limit_s(self) -> float:
        """Its time limit in seconds."""
        return 60 * max(LEAST_LIMIT_MIN, 2 * self.minutes)


def bench(name: str) -> str:
    """The run.py of a directory of tb/verilator."""
    return f'tb/verilator/{name}/run.py'


def hooks(name: str, point: str, *arm: str) -> Sim:
    """One of the four runs of the control timing hooks harness."""
    return Sim(f'hooks_{name}', bench('ctrl_service_hooks'),
               ('--build-dir', '{out}', '--point', point, '--record-findings', '--jobs', '3', *arm),
               rf'{point}, .*: \d+ groups, \d+ paths, 0 refusals, \d+ findings', 540, group='hooks')


SHAPE_1X1 = 'endstation_ax7101_1x1_tdm8'
SIMS = (
    Sim('chi_window_selftest', bench('ctrl_chi_window'), ('--build-dir', '{out}', '--self-test'),
        'ctrl_chi_window self-test: PASS', 11),
    Sim('region_decode_selftest', bench('ctrl_region_decode'), ('--build-dir', '{out}', '--self-test'),
        'ctrl_region_decode self-test: PASS', 6),
    Sim('split_boot_1x1', bench('ctrl_split_boot'), ('--build-dir', '{out}'),
        r'ctrl_split_boot: PASS \(0 finding\(s\)\)', 23),
    Sim('split_boot_selftest', bench('ctrl_split_boot'), ('--build-dir', '{out}', '--self-test'),
        r'ctrl_split_boot self-test: (\d+) of \1 native controls as required; (\d+) of \2 plants caught; '
        r'0 placement controls wrong', 96, every_days=7),
    Sim('reboot_selftest', bench('ctrl_reboot'), ('--build-dir', '{out}', '--self-test', '--jobs', '3'),
        r'ctrl_reboot: PASS \(0 finding\(s\)\)', 52, whole=True),
    Sim('nvm_target_1x1', bench('nvm_split_target'), ('--build-dir', '{out}', '--point', '1x1'),
        r'CONTROL \S+ caught: .*', 103),
    Sim('nvm_capture_1x1', bench('nvm_capture_cpu'), ('--build-dir', '{out}', '--shape', SHAPE_1X1),
        r'  "captures": 16,', 55),
    hooks('1x1', '1x1'),
    hooks('8x8', '8x8'),
    hooks('1x1_answering', '1x1', '--arm', 'answering'),
    hooks('8x8_answering', '8x8', '--arm', 'answering'),
    Sim('move_proof_selftest', 'scripts/move_proof_selftest.sh', (), r'move_proof self-test: (\d+)/\1 arms passed', 28),
    Sim('act_ci_small_host', 'scripts/act_ci_small_host_selftest.py', (), 'small-host runner control: PASS', 3),
)


@dataclass
class Settings:
    """What one night is given. `scope` is off in the self-test alone: a hosted worker cannot set a memory limit."""
    out: Path
    cpus: set[int]
    memory_gb: float
    until: float
    window_file: Path
    window_cpus: set[int]
    slots: int = 2
    most_disk_pct: float = 80
    root: Path = ROOT
    scope: bool = True
    poll_s: float = 1


@dataclass
class Job:
    """A simulation that is running."""
    sim: Sim
    process: subprocess.Popen
    folder: Path
    unit: str
    started: float = field(default_factory=time.monotonic)

    def seconds(self) -> int:
        """How long it has run."""
        return round(time.monotonic() - self.started)

    def passed(self) -> bool:
        """Whether it exited 0 and printed its verdict."""
        if self.process.returncode != 0:
            return False
        with (self.folder / 'run.log').open(errors='replace') as log:
            return any(re.fullmatch(self.sim.verdict, line.rstrip('\n')) for line in log)

    def end(self) -> None:
        """Stop whatever still runs of it: its process group, then its scope with what left that group."""
        for signum, wait_s in ((signal.SIGTERM, GRACE_S), (signal.SIGKILL, GRACE_S)):
            try:
                os.killpg(self.process.pid, signum)
                self.process.wait(wait_s)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                continue
        if self.unit:
            subprocess.run(['systemctl', '--user', 'stop', f'{self.unit}.scope'], check=False, capture_output=True)


def cpu_set(text: str) -> set[int]:
    """The CPUs of a list such as `64-71,80`."""
    cpus: set[int] = set()
    for part in text.split(','):
        first, _, last = part.partition('-')
        cpus.update(range(int(first), int(last or first) + 1))
    return cpus


def next_time(text: str) -> float:
    """The next HH:MM from now on, in seconds of the epoch."""
    now = datetime.now()
    hour, minute = (int(part) for part in text.split(':'))
    then = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return (then if then > now else then + timedelta(days=1)).timestamp()


def git(root: Path, *arguments: str) -> str:
    """What a git command prints."""
    return subprocess.run(['git', '-C', str(root), *arguments], check=True, capture_output=True, text=True).stdout


def tree_state(root: Path) -> tuple[str, str]:
    """The commit, and every change against it, submodules and untracked files included."""
    return git(root, 'rev-parse', 'HEAD').strip(), git(root, 'status', '--porcelain', '--ignore-submodules=none')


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
    """This night's simulations, the longest first. A cut run does not count for a weekly one, which is then due again
    the next night; it does count for a group, or one that never finishes would keep the others out."""
    finished, started = last_runs(log, ('green', 'red')), last_runs(log, ('green', 'red', 'cut off'))
    chosen, groups = [], {}
    for sim in sims:
        # half a day less, since no two nights start at the same minute
        rested = now - finished.get(sim.name, datetime.min) >= timedelta(days=sim.every_days - 0.5)
        if sim.group:
            groups.setdefault(sim.group, []).append(sim)
        elif sim.every_days == 1 or rested:
            chosen.append(sim)
    chosen += [min(members, key=lambda sim: started.get(sim.name, datetime.min)) for members in groups.values()]
    return sorted(chosen, key=lambda sim: -sim.minutes)


class Night:
    """One night: what waits, what runs, and the lines it writes."""

    def __init__(self, settings: Settings, sims: Iterable[Sim]) -> None:
        self.settings = settings
        self.log = settings.out / 'nights.txt'
        self.open_file = settings.out / 'open.json'
        self.sims = tuple(sims)
        self.waiting = due(self.sims, self.log, datetime.now())
        self.running: list[Job] = []
        self.results: dict[str, str] = {}
        self.told = ''
        self.head, self.changes = tree_state(settings.root)

    def write(self, text: str, head: str = '') -> None:
        """Append one line to the log."""
        with self.log.open('a') as log:
            log.write(f'{datetime.now():%Y-%m-%d %H:%M} {(head or self.head)[:8]} {text}\n')

    def record(self, sim: Sim, result: str, seconds: int = 0, why: str = '') -> None:
        """The line of one simulation."""
        self.results[sim.name] = result
        self.write(f'{sim.name} {result} {seconds} s' + (f': {why}' if why else ''))

    def save_open(self) -> None:
        """Note what is unfinished, for the case that this runner is killed or the machine stops."""
        self.open_file.write_text(json.dumps({'head': self.head, 'cut off': [job.sim.name for job in self.running],
                                              'not started': [sim.name for sim in self.waiting]}) + '\n')

    def close_last_night(self) -> None:
        """Write the lines that a night whose runner was killed still owes."""
        if not self.open_file.is_file():
            return
        left = json.loads(self.open_file.read_text())
        for result in ('cut off', 'not started'):
            for name in left[result]:
                self.write(f'{name} {result} 0 s: an earlier night ended without its runner', left['head'])
        self.open_file.unlink()

    def refusal(self) -> str:
        """Why the night must not start, or nothing."""
        if self.changes:
            return f'the tree is changed: {self.changes.splitlines()[0].strip()}'
        if self.settings.scope and subprocess.run([*self.scope('night-list-probe'), 'true'], check=False,
                                                  capture_output=True).returncode:
            return f'no memory limit can be set ({MEMORY_LIMITER} --user --scope)'
        return self.window()

    def window(self) -> str:
        """Why the window's CPUs forbid this night, or nothing."""
        shared = self.settings.cpus & self.settings.window_cpus
        return 'the measurement window is open and shares CPUs' if shared and self.settings.window_file.exists() else ''

    def stop_reason(self) -> str:
        """Why the night must end now, or nothing."""
        if self.told:
            return self.told
        if time.time() >= self.settings.until:
            return "the night's end"
        return self.window()

    def scope(self, unit: str) -> list[str]:
        """The command in front of a simulation that holds it, and all it starts, to the memory limit."""
        return [MEMORY_LIMITER, '--user', '--scope', '--quiet', '--collect', f'--unit={unit}', '-p',
                f'MemoryMax={self.settings.memory_gb}G', '-p', 'MemorySwapMax=0', '-p', 'OOMPolicy=kill']

    def start(self, sim: Sim) -> None:
        """Start one simulation in a folder of its own."""
        folder = self.settings.out / f'{datetime.now():%Y-%m-%d_%H%M%S}_{sim.name}'
        (folder / 'tmp').mkdir(parents=True)
        unit = f'night-list-{os.getpid()}-{sim.name}' if self.settings.scope else ''
        script = str(self.settings.root / sim.script)
        command = [*(('bash',) if script.endswith('.sh') else (sys.executable, '-B')), script,
                   *(option.format(out=folder / 'build') for option in sim.options)]
        env = {**os.environ, 'TMPDIR': str(folder / 'tmp'), 'PYTHONDONTWRITEBYTECODE': '1',
               'COURSIER_MODE': 'offline', 'SBT_OPTS': '-Dsbt.offline=true'}
        with (folder / 'run.log').open('w') as log:
            process = subprocess.Popen([*(self.scope(unit) if unit else ()), *command], cwd=self.settings.root, env=env,
                                       stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                       start_new_session=True)
        self.running.append(Job(sim, process, folder, unit))

    def short_of(self) -> str:
        """What the machine lacks for one more simulation, or nothing."""
        disk = shutil.disk_usage(self.settings.out)
        if available_gb() < self.settings.memory_gb:
            return 'too little memory'
        return 'the disk is too full' if 100 * disk.used / disk.total > self.settings.most_disk_pct else ''

    def start_next(self) -> None:
        """Fill the free slots with what still fits before the night's end."""
        left_min = (self.settings.until - time.time()) / 60
        for sim in [sim for sim in self.waiting if sim.minutes <= left_min]:
            if self.told or len(self.running) >= self.settings.slots or self.short_of():
                return
            self.waiting.remove(sim)
            self.start(sim)
            self.save_open()

    def cut(self, job: Job, why: str) -> None:
        """Stop one simulation; whatever it had printed, it is not green."""
        job.end()
        self.running.remove(job)
        self.record(job.sim, 'cut off', job.seconds(), why)

    def collect(self) -> None:
        """Take the simulations that ended, and cut those past their time limit."""
        for job in list(self.running):
            if job.process.poll() is None:
                if job.seconds() > job.sim.limit_s():
                    self.cut(job, f'its limit of {job.sim.limit_s() / 60:.0f} minutes')
                continue
            job.end()
            self.running.remove(job)
            if tree_state(self.settings.root) != (self.head, self.changes):
                self.told = 'the tree changed'
                self.record(job.sim, 'red', job.seconds(), self.told)
            elif job.passed():
                self.record(job.sim, 'green', job.seconds())
                shutil.rmtree(job.folder / 'build', ignore_errors=True)
            else:
                self.record(job.sim, 'red', job.seconds(),
                            f'exit {job.process.returncode}, see {job.folder.name}/run.log')
            self.save_open()

    def fits_nothing(self) -> bool:
        """Whether nothing runs and nothing that waits can still finish."""
        left_min = (self.settings.until - time.time()) / 60
        return not self.running and all(sim.minutes > left_min for sim in self.waiting)

    def go(self) -> int:
        """Run the night and write its lines; its exit status."""
        self.close_last_night()
        why = self.refusal()
        if why:
            return self.finish(why, 2)
        self.save_open()
        try:
            while not (why := self.stop_reason()) and not self.fits_nothing():
                self.collect()
                self.start_next()
                time.sleep(self.settings.poll_s)
            for job in list(self.running):
                self.cut(job, why)
        finally:
            # after an error of this runner: nothing runs on, and the next night writes the lines still owed
            for job in self.running:
                job.end()
        return self.finish(why or self.short_of() or 'no time left')

    def finish(self, why: str, status: int = 0) -> int:
        """The lines of what never started, and the night in one line."""
        for sim in self.waiting:
            self.record(sim, 'not started', why=why)
        self.open_file.unlink(missing_ok=True)
        parts = []
        for result in RESULTS:
            names = [name for name, got in self.results.items() if got == result]
            parts.append(f'{result} {len(names)}' + (f' ({", ".join(names)})' if names else ''))
        rest = [sim.name for sim in self.sims if sim.name not in self.results]
        self.write(('NIGHT did not start: ' if status else 'NIGHT: ') + '; '.join(parts)
                   + (f'; not due ({", ".join(rest)})' if rest else ''))
        got = set(self.results.values())
        return status or (1 if 'red' in got else 3 if got - {'green'} else 0)


def never_began(out: Path, why: str) -> int:
    """The line of a night that could not even read its tree or take its CPUs."""
    with (out / 'nights.txt').open('a') as log:
        log.write(f'{datetime.now():%Y-%m-%d %H:%M} unknown NIGHT did not start: {why}\n')
    return 2


def run_night(settings: Settings, sims: Iterable[Sim] = SIMS) -> int:
    """One night on these CPUs, alone in its directory."""
    settings.out.mkdir(parents=True, exist_ok=True)
    with (settings.out / 'lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            os.sched_setaffinity(0, settings.cpus)
            os.setpriority(os.PRIO_PROCESS, 0, 19)
            night = Night(settings, sims)
        except BlockingIOError:
            return never_began(settings.out, 'another night runs in this directory')
        except (OSError, subprocess.CalledProcessError) as error:
            return never_began(settings.out, str(error))

        def told(_signum: int, _frame: object) -> None:
            """Let the night end itself and write its lines."""
            night.told = 'the runner was told to stop'

        for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(signum, told)
        return night.go()


def show_list() -> int:
    """Print the list."""
    for sim in SIMS:
        often = f'one of {sim.group} a night' if sim.group else 'nightly' if sim.every_days == 1 else 'weekly'
        print(f'{sim.name:24} {often:20} {sim.minutes:4} min  {sim.script} {" ".join(sim.options)}')
    return 0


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


def selftest() -> int:
    """Run the self-test."""
    import night_list_selftest
    return night_list_selftest.main()


def main() -> int:
    """Read the command line."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    plain: dict[str, Callable[[], int]] = {'list': show_list, 'check': check, 'table': table, 'selftest': selftest}
    for name, function in plain.items():
        commands.add_parser(name, help=function.__doc__)
    run = commands.add_parser('run', help='one night')
    run.add_argument('out', type=Path, help='keeps nights.txt and a folder for each run')
    run.add_argument('--cpus', type=cpu_set, required=True)
    run.add_argument('--memory-gb', type=float, required=True, help='for each simulation')
    run.add_argument('--until', type=next_time, required=True, help='HH:MM')
    run.add_argument('--window-file', type=Path, required=True, help='exists while a measurement runs')
    run.add_argument('--window-cpus', type=cpu_set, required=True, help='what that measurement needs alone')
    run.add_argument('--slots', type=int, default=2, help='simulations at one time')
    arguments = vars(parser.parse_args())
    command = arguments.pop('command')
    if command in plain:
        return plain[command]()
    arguments['out'] = arguments['out'].resolve()
    if arguments['out'].is_relative_to(ROOT):
        parser.error('keep the output outside the checkout')
    return run_night(Settings(**arguments))


if __name__ == '__main__':
    sys.exit(main())
