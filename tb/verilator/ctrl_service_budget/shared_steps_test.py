#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""shared_steps.hpp on a toy simulation (shared_steps_test.cpp): every script's log from a shared run is the log of
its own run, no more processes simulate at one time than the run was given jobs, and a process that dies costs no
other script its log. Then the same checks on the header with each defect of PLANTS, which they must refuse."""
from __future__ import annotations

import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
from contextlib import suppress
from itertools import groupby
from pathlib import Path

HERE = Path(__file__).resolve().parent
#: A shared run of these scripts takes well under a second; one that waits for ever is ended after this many
#: seconds.
LIMIT_S = 5
#: A shell runs the toy, leaves its status in a file and ends the whole process group, itself and timeout too. So no
#: process of the toy outlives its first one or the limit, also when this test was cut. No status: the limit ended it.
RUN_AND_END = '"$@"; echo $? > "$0"; kill -KILL 0'
#: Each defect: the header's text and its replacement.
PLANTS = {
    'the shared steps\' log left out': ('copy(shared_log, shared);', 'copy(shared_log, 0 * shared);'),
    'arguments not compared': ('std::tie(op, args) < std::tie(other.op, other.args)', 'op < other.op'),
    'parted once only': ('parted_ = at + 1;', 'parted_ = steps().size();'),
    'a job taken by nobody': ('                take_job();\n', ''),
    'a job never given back': ('        if (jobs_[1] >= 0) give_job();\n', ''),
    'a dead process keeps its job': ('if (WIFSIGNALED(ended)) give_job();', ''),
    'ended before its processes': ('waitpid(-1, &ended, 0) > 0;', 'waitpid(-1, &ended, WNOHANG) > 0;'),
}


def scripts(seed: int) -> dict[str, str]:
    """Scripts that part at many places, some of them again and again: random walks over few steps, each different."""
    rng = random.Random(seed)
    made = {'\n'.join(['start', *(f'{rng.choice("ab")} {rng.randrange(2)}' for _ in range(rng.randrange(1, 9))), 'end'])
            for _ in range(40)}
    return {f's{n}': text + '\n' for n, text in enumerate(sorted(made))}


def run(toy: Path, folder: Path, texts: dict[str, str], jobs: int) -> tuple[int, dict[str, bytes], list[str]]:
    """A shared run's exit status, its logs, and the process of every step taken, in order."""
    folder.mkdir()
    for name, text in texts.items():
        (folder / f'{name}.txt').write_text(text)
    (folder / 'list').write_text(''.join(f'{folder / name}.txt\t{folder / name}.log\n' for name in texts))
    trace = folder / 'trace'
    trace.touch()
    ended = folder / 'ended'
    with (folder / 'said').open('wb') as said:
        process = subprocess.Popen(['timeout', '--signal=KILL', str(LIMIT_S), 'sh', '-c', RUN_AND_END, str(ended),
                                    str(toy), '--shared', str(folder / 'list'), str(jobs)],
                                   env={**os.environ, 'TRACE': str(trace)}, stdout=said, stderr=subprocess.STDOUT,
                                   start_new_session=True)
    try:
        process.wait()
    finally:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)   # at once, when this process is told to stop
    if not ended.is_file() or not (status := ended.read_text()):
        raise subprocess.TimeoutExpired(process.args, LIMIT_S)
    logs = {name: log.read_bytes() for name in texts if (log := folder / f'{name}.log').is_file()}
    return int(status), logs, trace.read_text().split()


def alone(toy: Path, folder: Path, texts: dict[str, str]) -> dict[str, bytes]:
    """Each script's log from its own run."""
    logs = {}
    for name, text in texts.items():
        (script := folder / f'{name}.alone').write_text(text)
        logs[name] = subprocess.run([str(toy), str(script)], env={'TRACE': '/dev/null'}, stdout=subprocess.PIPE,
                                    timeout=LIMIT_S, check=False).stdout
    return logs


def findings(toy: Path, folder: Path) -> list[str]:
    """What a build of the toy gets wrong."""
    wrong = []
    for seed, jobs in ((1, 1), (2, 3), (3, 64)):
        texts = scripts(seed)
        status, logs, _ = run(toy, folder / f'walks-{seed}', texts, jobs)
        if status != 0 or logs != alone(toy, folder, texts):
            wrong.append(f'the logs of a shared run with {jobs} jobs are not those of the scripts\' own runs')
    # The last script to start sleeps, so a run that ends before its processes leaves its log short.
    texts = {f'nap{n}': f'start\nnap {n}\nsleep 5\nsleep 5\nsleep 5\nend\n' for n in range(6)}
    _, logs, trace = run(toy, folder / 'naps', texts, 1)
    if logs != alone(toy, folder, texts):
        wrong.append('a shared run ended before its processes')
    if len(list(groupby(trace))) != len(texts):
        wrong.append('more processes simulated at one time than the run had jobs')
    # One process dies after it forked another: each other script keeps its log, and the run says it failed.
    texts = {'a': 'start\nend\n', 'b': 'start\nb 0\ndie\nend\n', 'c': 'start\nb 0\nzz 0\nend\n',
             'd': 'start\nc 0\nend\n', 'e': 'start\nd 0\nthrow\nend\n'}
    status, logs, _ = run(toy, folder / 'deaths', texts, 1)
    own = alone(toy, folder, texts)
    if status == 0 or any(logs.get(name) != own[name] for name in 'acde'):
        wrong.append('a process that died cost another script its log, or the run did not say so')
    return wrong


def build(folder: Path, header: str) -> Path:
    """The toy, compiled with this text of the header."""
    folder.mkdir()
    (folder / 'shared_steps.hpp').write_text(header)
    # Beside the header: an include in quotes looks in the including file's folder first.
    source = Path(shutil.copy(HERE / 'shared_steps_test.cpp', folder))
    subprocess.run(['c++', '-std=c++17', '-Wall', '-Wextra', '-Werror', '-O1', '-o', str(folder / 'toy'), str(source)],
                   check=True)
    return folder / 'toy'


def verdict(header: str, folder: Path) -> list[str]:
    """findings on the toy with this text of the header; a run that never ends is one."""
    toy = build(folder, header)
    try:
        return findings(toy, folder)
    except subprocess.TimeoutExpired:
        return ['a shared run did not end']


def judged() -> list[tuple[str, bool]]:
    """The header and whether it has no finding, then each planted defect and whether it has one. What the toy printed
    follows a name that did not hold."""
    header = (HERE / 'shared_steps.hpp').read_text()
    results = []
    with tempfile.TemporaryDirectory() as scratch:
        for n, (name, (text, replacement)) in enumerate({'shared_steps.hpp': ('', ''), **PLANTS}.items()):
            planted = name in PLANTS
            if planted and header.count(text) != 1:
                raise RuntimeError(f'{name}: its text is {header.count(text)} times in shared_steps.hpp')
            folder = Path(scratch) / str(n)
            wrong = verdict(header.replace(text, replacement) if planted else header, folder)
            held = bool(wrong) == planted
            results.append((name, held))
            print(f'{"PASS" if held else "FAIL"} {"planted: " if planted else ""}{name}: '
                  f'{"; ".join(wrong) or ("ESCAPED" if planted else "no finding")}')
            for said in [] if held else sorted(folder.glob('*/said')):
                for line in said.read_text(errors='replace').splitlines():
                    print(f'  the toy said: {line}')
    return results


def main() -> int:
    """0 when the header has no finding and every planted defect has one."""
    return 0 if all(held for _, held in judged()) else 1


if __name__ == '__main__':
    sys.exit(main())
