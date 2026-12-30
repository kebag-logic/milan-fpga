#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The long simulations and self-tests, for the machine that runs at night (#1230).

They take from minutes to hours, so no pull request waits for them. SIMS is the list, most of it the control CPU's.
`run` starts those that are due, in a clean copy of one commit, until a fixed time. The user's service manager keeps
them: each is a service of its own, with its CPUs, its memory limit and its time limit. This runner only starts them,
reads what the manager says of their end, and appends one line for each to OUT/nights.txt: date, time, commit, name,
result, seconds, folder. The result is one of four words:

  green        it ended by itself in time with exit status 0, and its log ends with its own verdict
  red          anything else that ran to its end
  cut off      stopped before its end, by its time limit, by the measurement window or with the runner
  not started  due, but the night ended, never began, or lacked memory or disk

  night_list.py run OUT --cpus 64-71 --memory-gb 24 --until 06:00 --window-file FILE --window-cpus 56-63
  night_list.py check        every simulation and self-test has something that starts it (night_homes.py)
  night_list.py table        the table of docs/testing/TESTING.md that `check` compares
  night_list.py selftest     planted defects for `check`, and the runner on small stand-ins; with --services they run
                             under this machine's service manager

While FILE exists, a measurement needs the window's CPUs for itself: a night that shares one of them does not start, or
stops. Exit status of `run`: 0 all green, 1 one is red, 3 none is red but one is cut off or not started, 2 the night did
not start, 4 something could not be stopped."""
import argparse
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
#: Of the machine that runs the night: it starts a service and holds it to its limits.
MEMORY_LIMITER = 'systemd-run'
#: From the request to stop until the kill.
GRACE_S = 10
#: What the service manager says of a run that did not end by itself.
STOPPED = {'timeout': 'its time was up', '': 'nothing says how it ended'}
LINE = re.compile(rf'(\d{{4}}-\d\d-\d\d) (\d\d:\d\d) \w+ (\w+) ({"|".join(RESULTS)})\b.*')


@dataclass(frozen=True)
class Sim:
    """One run of a script. `{out}` in an option stands for its build directory."""
    name: str
    #: Its path from the root of the checkout: Python, or a shell script that ends with .sh.
    script: str
    options: tuple[str, ...]
    #: A regular expression for the end of the log, which only a finished, passing run with these options prints.
    verdict: str
    #: What it takes as measured. Its time limit is twice as long.
    minutes: float
    every_days: int = 1
    #: Of the simulations of one group, a night starts the one whose last start is the longest ago.
    group: str = ''
    #: Its self-test also runs and grades the simulation as the checkout has it.
    whole: bool = False


def bench(name: str) -> str:
    """The run.py of a directory of tb/verilator."""
    return f'tb/verilator/{name}/run.py'


def hooks(point: str, arm: str) -> Sim:
    """One of the four runs of the control timing hooks harness."""
    return Sim(f'hooks_{point}' + ('_answering' if arm == 'answering' else ''), bench('ctrl_service_hooks'),
               ('--build-dir', '{out}', '--point', point, '--record-findings', '--jobs', '3', '--arm', arm),
               rf'{point}, .*, face arm {arm}: [1-9]\d* groups, [1-9]\d* paths, 0 refusals, \d+ findings'
               r'(\nORDERING not applied for .*)?', 540, group='hooks')


SHAPE_1X1 = 'endstation_ax7101_1x1_tdm8'
SIMS = (
    Sim('chi_window_selftest', bench('ctrl_chi_window'), ('--build-dir', '{out}', '--self-test'),
        'ctrl_chi_window self-test: PASS', 11),
    Sim('region_decode_selftest', bench('ctrl_region_decode'), ('--build-dir', '{out}', '--self-test'),
        'ctrl_region_decode self-test: PASS', 6),
    Sim('split_boot_1x1', bench('ctrl_split_boot'), ('--build-dir', '{out}'),
        r'ctrl_split_boot: PASS \(0 finding\(s\)\)', 23),
    Sim('split_boot_selftest', bench('ctrl_split_boot'), ('--build-dir', '{out}', '--self-test'),
        r'ctrl_split_boot self-test: ([1-9]\d*) of \1 native controls as required; ([1-9]\d*) of \2 plants caught; '
        r'0 placement controls wrong', 96, every_days=7),
    Sim('reboot_selftest', bench('ctrl_reboot'), ('--build-dir', '{out}', '--self-test', '--jobs', '3'),
        r'ctrl_reboot self-test: ([1-9]\d*) of \1 plants and controls caught\nctrl_reboot: PASS \(0 finding\(s\)\)',
        52, whole=True),
    Sim('nvm_target_1x1', bench('nvm_split_target'), ('--build-dir', '{out}', '--point', '1x1'),
        r'# Saved-state cases on the split CPU, 1x1\n[\s\S]*\n(CASE \S+ pass: .*\n){6}(CONTROL \S+ caught: .*\n?){4}',
        103),
    Sim('nvm_capture_1x1', bench('nvm_capture_cpu'), ('--build-dir', '{out}', '--shape', SHAPE_1X1),
        rf'\{{\n  "shape": "{SHAPE_1X1}",\n  "captures": 16,\n[\s\S]*\n  "traffic": "on",\n[\s\S]*\n\}}', 55),
    *(hooks(point, arm) for arm in ('idle', 'answering') for point in ('1x1', '8x8')),
    Sim('move_proof_selftest', 'scripts/move_proof_selftest.sh', (), r'move_proof self-test: ([1-9]\d*)/\1 arms passed',
        28),
    Sim('act_ci_small_host', 'scripts/act_ci_small_host_selftest.py', (), 'small-host runner control: PASS', 3),
)


@dataclass
class Settings:
    """What one night is given."""
    out: Path
    cpus: set[int]
    memory_gb: float
    until: float
    window_file: Path
    window_cpus: set[int]
    slots: int = 2
    commit: str = 'HEAD'
    #: The variables that a simulation gets, beside those of `Night.start`.
    env: tuple[str, ...] = ()
    root: Path = ROOT
    most_disk_pct: float = 80
    poll_s: float = 1
    #: The runner's own service. Its simulations stand in the slice of the same name.
    unit: str = 'night-list'


@dataclass
class Job:
    """A simulation that is running: the client that waits for its service, and its folder."""
    sim: Sim
    client: subprocess.Popen
    folder: Path
    started: float = field(default_factory=time.monotonic)


def cpu_set(text: str) -> set[int]:
    """The CPUs of a list such as `64-71,80`."""
    cpus: set[int] = set()
    for part in text.split(','):
        first, _, last = part.partition('-')
        some = range(int(first), int(last or first) + 1)
        if not some:
            raise argparse.ArgumentTypeError(f'{part} is no range of CPUs')
        cpus.update(some)
    return cpus


def next_time(text: str) -> float:
    """The next HH:MM from now on, in seconds of the epoch."""
    now = datetime.now()
    then = datetime.combine(now, datetime.strptime(text, '%H:%M').time())
    return (then if then > now else then + timedelta(days=1)).timestamp()


def git(root: Path, *arguments: str) -> str:
    """What a git command prints."""
    return subprocess.run(['git', '-C', str(root), *arguments], check=True, capture_output=True, text=True).stdout


def snapshot(root: Path, commit: str, copy: Path) -> None:
    """A clean copy of a commit and of the submodules it names, which nobody else writes to."""
    git(root, 'clone', '--quiet', '--shared', '--no-checkout', str(root), str(copy))
    git(copy, 'checkout', '--quiet', '--detach', commit)
    for line in git(copy, 'ls-tree', '-r', commit).splitlines():
        _, kind, name, path = line.split(maxsplit=3)
        if kind == 'commit' and (root / path / '.git').exists():
            snapshot(root / path, name, copy / path)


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


def judge(said: str, log: str, verdict: str) -> tuple[str, str]:
    """The result, and why it is not green: from the service manager's word on the end, then from the end of the log."""
    word, how, status = said.split() or ('', '', '')
    if word in STOPPED or how == 'killed' and word == 'success':
        return 'cut off', STOPPED.get(word, 'it was stopped from outside')
    if (word, how, status) != ('success', 'exited', '0'):
        return 'red', said.strip()
    ended = re.search(rf'(?:\A|\n)(?:{verdict})\s*\Z', log)
    return ('green', '') if ended else ('red', 'its log does not end with its verdict')


class Services:
    """What this runner asks of the user's service manager, which alone limits and stops a simulation."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.slice = f'{settings.unit.replace("-", "")}.slice'

    def command(self, sim: Sim, folder: Path, seconds: float) -> list[str]:
        """The client's command in front of the simulation's own. The service ends with the last of its processes, so a
        forgotten one runs into the time limit. It is bound to the runner's service and ends with that."""
        own, unit = self.settings, f'{self.settings.unit}.service'
        limits = (f'RuntimeMaxSec={seconds:.3f}', f'TimeoutStopSec={GRACE_S}', 'ExitType=cgroup',
                  f'MemoryMax={own.memory_gb}G', 'MemorySwapMax=0', 'OOMPolicy=kill', 'Nice=19',
                  f'CPUAffinity={",".join(map(str, own.cpus))}', f'BindsTo={unit}', f'After={unit}',
                  f'StandardOutput=file:{folder}/run.log', 'StandardError=inherit',
                  f"ExecStopPost=/bin/sh -c 'echo $SERVICE_RESULT $EXIT_CODE $EXIT_STATUS > {folder}/end'")
        return [MEMORY_LIMITER, '--user', '--quiet', '--wait', '--collect', f'--unit={own.unit}-{sim.name}',
                f'--slice={self.slice}', *(word for limit in limits for word in ('-p', limit))]

    def start(self, sim: Sim, folder: Path, seconds: float, words: list[str], env: dict[str, str]) -> subprocess.Popen:
        """Start one simulation; the client ends when the service has ended."""
        given = [f'--working-directory={self.settings.out}/tree', *(f'--setenv={k}={v}' for k, v in env.items())]
        with (folder / 'start.log').open('w') as log:
            return subprocess.Popen([*self.command(sim, folder, seconds), *given, *words], stdin=subprocess.DEVNULL,
                                    stdout=log, stderr=log)

    def stop_all(self) -> bool:
        """Stop every simulation at once, and say whether none is left."""
        subprocess.run(['systemctl', '--user', 'stop', self.slice], check=False, capture_output=True)
        return subprocess.run(['systemctl', '--user', 'is-active', self.slice], check=False, capture_output=True,
                              text=True).stdout.strip() == 'inactive'


class Night:
    """One night: what waits, what runs, and the lines it writes."""

    def __init__(self, settings: Settings, sims: Iterable[Sim], services: Services | None = None) -> None:
        self.settings, self.services = settings, services or Services(settings)
        self.log, self.sims, self.results, self.told = settings.out / 'nights.txt', tuple(sims), {}, ''
        self.empty = self.services.stop_all()
        self.recover()
        self.head = git(settings.root, 'rev-parse', '--verify', settings.commit + '^{commit}').strip()
        self.waiting, self.running = due(self.sims, self.log, datetime.now()), []

    def write(self, *texts: str) -> None:
        """Append lines to the log, all at once."""
        with self.log.open('a') as log:
            log.write(''.join(f'{datetime.now():%Y-%m-%d %H:%M} {text}\n' for text in texts))

    def record(self, job: Job, result: str, why: str) -> None:
        """The line of a simulation that was started."""
        self.running.remove(job)
        self.results[job.sim.name] = result
        self.write(f'{self.head[:8]} {job.sim.name} {result} {time.monotonic() - job.started:.0f} s {job.folder.name}'
                   + (f': {why}' if why else ''))

    def recover(self) -> None:
        """Write the line of each run whose runner died before it could: its folder is there, and no line names it."""
        log = self.log.read_text() if self.log.is_file() else ''
        self.write(*(f'unknown {folder.name.split("_", 2)[2]} cut off 0 s {folder.name}: its runner died'
                     for folder in sorted(self.settings.out.glob('????-??-??_??????_*')) if folder.name not in log))

    def stop_reason(self) -> str:
        """Why the night must end now, or nothing."""
        shared = self.settings.cpus & self.settings.window_cpus
        window = 'the measurement window is open and shares CPUs'
        return self.told or (window if shared and self.settings.window_file.exists() else '')

    def short_of(self) -> str:
        """What the machine lacks for one more simulation, or nothing."""
        disk = shutil.disk_usage(self.settings.out)
        if available_gb() < self.settings.memory_gb:
            return 'too little memory'
        return 'the disk is too full' if 100 * disk.used / disk.total > self.settings.most_disk_pct else ''

    def fitting(self) -> list[Sim]:
        """What waits and still fits before the night's end."""
        return [sim for sim in self.waiting if sim.minutes <= (self.settings.until - time.time()) / 60]

    def start(self, sim: Sim) -> None:
        """Start one simulation in a folder of its own."""
        folder = self.settings.out / f'{datetime.now():%Y-%m-%d_%H%M%S}_{sim.name}'
        (folder / 'tmp').mkdir(parents=True)
        script = str(self.settings.out / 'tree' / sim.script)
        command = [*(('/bin/bash',) if script.endswith('.sh') else (sys.executable, '-B')), script,
                   *(option.format(out=folder / 'build') for option in sim.options)]
        env = {name: os.environ[name] for name in ('PATH', 'HOME', *self.settings.env) if name in os.environ}
        env |= {'TMPDIR': str(folder / 'tmp'), 'PYTHONDONTWRITEBYTECODE': '1', 'COURSIER_MODE': 'offline',
                'SBT_OPTS': '-Dsbt.offline=true'}
        limit_s = min(60 * max(LEAST_LIMIT_MIN, 2 * sim.minutes), self.settings.until - time.time())
        self.waiting.remove(sim)
        self.running.append(Job(sim, self.services.start(sim, folder, limit_s, command, env), folder))

    def collect(self) -> None:
        """Take the simulations whose service has ended."""
        for job in [job for job in self.running if job.client.poll() is not None]:
            said, log = (path.read_text(errors='replace') if path.is_file() else ''
                         for path in (job.folder / 'end', job.folder / 'run.log'))
            result, why = judge(said, log, job.sim.verdict)
            if result == 'green':
                shutil.rmtree(job.folder / 'build', ignore_errors=True)
            if said.startswith('success killed'):
                self.told = 'the night was stopped from outside'
            self.record(job, result, why)

    def go(self) -> int:
        """Run the night and write its lines; its exit status."""
        why = self.stop_reason() or ('' if self.empty else 'simulations of an earlier night still run')
        if why:
            return self.finish(why, 2)
        self.write(f'{self.head[:8]} NIGHT begins: {", ".join(sim.name for sim in self.waiting)}')
        shutil.rmtree(self.settings.out / 'tree', ignore_errors=True)
        snapshot(self.settings.root, self.head, self.settings.out / 'tree')
        try:
            while not (why := self.stop_reason()):
                self.collect()
                for sim in self.fitting():
                    if self.stop_reason() or len(self.running) >= self.settings.slots or self.short_of():
                        break
                    self.start(sim)
                if not self.running and not self.fitting():
                    break
                time.sleep(self.settings.poll_s)
            self.collect()
        finally:
            self.empty = self.services.stop_all()
        for job in list(self.running):
            self.record(job, 'cut off', why)
        return self.finish(why or self.short_of() or 'no time left', 0 if self.empty else 4)

    def finish(self, why: str, status: int = 0) -> int:
        """The lines of what never started, and the night in one line."""
        self.results |= {sim.name: 'not started' for sim in self.waiting}
        parts = []
        for result in RESULTS:
            names = [name for name, got in self.results.items() if got == result]
            parts.append(f'{result} {len(names)}' + (f' ({", ".join(names)})' if names else ''))
        rest = [sim.name for sim in self.sims if sim.name not in self.results]
        begun = {0: '', 2: ' did not start', 4: ' left something running'}[status]
        parts += [f'not due ({", ".join(rest)})'] * bool(rest)
        self.write(*(f'{self.head[:8]} {sim.name} not started 0 s: {why}' for sim in self.waiting),
                   f'{self.head[:8]} NIGHT{begun}: {"; ".join(parts)}')
        got = set(self.results.values())
        return status or (1 if 'red' in got else 3 if got - {'green'} else 0)


def night(settings: Settings, sims: Iterable[Sim] = SIMS) -> int:
    """One night, in the service that `run` starts."""
    try:
        tonight = Night(settings, sims)
        for signum in (signal.SIGTERM, signal.SIGINT):
            signal.signal(signum, lambda *_: setattr(tonight, 'told', 'the runner was told to stop'))
        return tonight.go()
    except (OSError, subprocess.CalledProcessError) as error:
        return never_began(settings.out, f'{error} {getattr(error, "stderr", "")}')


def never_began(out: Path, why: str) -> int:
    """The line of a night that could not even begin."""
    with (out / 'nights.txt').open('a') as log:
        log.write(f'{datetime.now():%Y-%m-%d %H:%M} unknown NIGHT did not start: {" ".join(why.split())}\n')
    return 2


def run(settings: Settings, words: list[str]) -> int:
    """Start the night as a service of its own, so that its simulations end with it, and wait for it."""
    settings.out.mkdir(parents=True, exist_ok=True)
    env = [f'--setenv={name}={os.environ[name]}' for name in ('PATH', 'HOME', *settings.env) if name in os.environ]
    try:
        done = subprocess.run([MEMORY_LIMITER, '--user', '--quiet', '--wait', '--collect', f'--unit={settings.unit}',
                               '-p', 'Nice=19', '-p', f'CPUAffinity={",".join(map(str, settings.cpus))}', *env,
                               sys.executable, '-B', __file__, 'night', *words],
                              check=False, stderr=subprocess.PIPE, text=True)
    except OSError as error:
        return never_began(settings.out, str(error))
    return never_began(settings.out, done.stderr) if done.stderr else done.returncode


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
    commands.add_parser('selftest', help='Run the self-test.').add_argument('--services', action='store_true')
    for name, about in ('run', 'one night'), ('night', 'what `run` starts as a service'):
        one = commands.add_parser(name, help=about)
        one.add_argument('out', type=Path, help='keeps nights.txt, the copy of the tree and a folder for each run')
        one.add_argument('--cpus', type=cpu_set, required=True)
        one.add_argument('--memory-gb', type=float, required=True, help='for each simulation')
        one.add_argument('--until', type=next_time, required=True, help='HH:MM')
        one.add_argument('--window-file', type=Path, required=True, help='exists while a measurement runs')
        one.add_argument('--window-cpus', type=cpu_set, required=True, help='what that measurement needs alone')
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
    out = arguments['out']
    if not out.is_absolute() or out.resolve().is_relative_to(ROOT) or not re.fullmatch(r'[\w/.-]+', str(out)):
        parser.error('OUT is an absolute path outside the checkout, of letters, digits and `_/.-`')
    settings = Settings(**arguments)
    return night(settings) if command == 'night' else run(settings, sys.argv[2:])


if __name__ == '__main__':
    sys.exit(main())
