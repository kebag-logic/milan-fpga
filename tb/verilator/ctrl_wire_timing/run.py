#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The split placement's wire timing in simulation (#665 S8, #868): build or reuse, run the draws, grade offline.

  run.py --point {1x1,8x8} --build-dir DIR [--draws N] [--seed S] [--load {none,composed}]
         [--announces K] [--out DIR] [--reuse-build]
  run.py --build-dir DIR --regrade [--out DIR]
  run.py --ci --build-dir DIR [--reuse-build]
  run.py --campaign --build-dir DIR --seed S --load {none,composed} --out DIR
  run.py --self-test

The build (wire_build.py) is once per point; every run reuses it. A run
writes the stimulus (wire_scenario.py) to OUT/wire.txt, runs the native model
with its log in OUT/wire.log and its record in OUT/run.json, grades the log
(wire_grade.py) into OUT/results.json and table.md, and then grades two
planted copies of it, each of which must fail by its own words
(wire_selftest.plants): the log with one MAAP frame's egress delayed past the
11 ms reserve, and the log graded at a shifted clock (#868 item 4). OUT is
DIR/results/<load>-s<seed> unless given. --regrade grades the log a run left.
A run's directory is one record: run.json holds the digests of the native
model and of the whole build record (build.json: every input with its digest,
the ROM files the model reads as it runs among them), the stimulus's, the
run's parameters and, once the model has ended, its status and its log's
digest. A new run and a regrade first remove the results of the one before,
whatever is refused after that, and a grade is refused when any of these is
another than the record's, or when the build is of another point than the one
asked for.

--ci is the CI step (#868 item 5): the grader's self-test, the 1x1 build, and
two runs at once, without load and with the composed load (CI_DRAWS'
draws, to the first ANNOUNCE: one acquisition's three probe intervals, its
ANNOUNCE's egress, the AECP response times and the ACMP round trips), each
graded with its plants; it prints the wall time. --campaign is one unit of
the local campaign: CAMPAIGN_DRAWS' draws to the second ANNOUNCE, so one
B.3.4.1 announce interval and the Table 5.50 advertise periods inside it.
--self-test runs the grader's controls on synthetic logs, with no build.
Exit 0 is a pass, 1 a finding and 2 a refusal.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
#: The draws a run makes by default (each a bind, its probe, an unbind and an AEM command).
DRAWS = 16


def arguments() -> argparse.Namespace:
    """The command line (see the module's docstring)."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--point', choices=('1x1', '8x8'))
    parser.add_argument('--build-dir', type=Path)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--draws', type=int)
    parser.add_argument('--seed', type=int, default=0)
    parser.add_argument('--load', choices=('none', 'composed'), default='none')
    parser.add_argument('--announces', type=int)
    parser.add_argument('--reuse-build', action='store_true')
    parser.add_argument('--regrade', action='store_true')
    parser.add_argument('--ci', action='store_true')
    parser.add_argument('--campaign', action='store_true')
    parser.add_argument('--self-test', action='store_true')
    return parser.parse_args()


def digest(path: Path) -> str:
    """One file's sha256."""
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def build_digest(spec: dict) -> str:
    """The sha256 of a whole build record, its inputs' digests included: the native model alone does not tell two
    firmware images apart, since it reads its ROM files when it runs."""
    record = json.loads(json.dumps(spec))   # as build.json gives it back
    return hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()


#: What a grade leaves beside a run's log.
RESULTS = ('results.json', 'table.md')


def cleared(out: Path, names: tuple[str, ...]) -> None:
    """The files a run or a grade is about to write, gone, so a failure never leaves an older run's."""
    for name in names:
        (out / name).unlink(missing_ok=True)


def stimulus(spec: dict, run: dict) -> str:
    """The run's script, refused when a load does not hold what it must (wire_scenario.load_faults)."""
    import wire_scenario
    text = wire_scenario.script(wire_scenario.identity(spec), run['draws'], run['seed'], run['load'] == 'composed',
                                run['announces'], (spec['streams']['sources'], spec['streams']['count']))
    faults = wire_scenario.load_faults(text, run['load'] == 'composed')
    if faults:
        raise ValueError(f'the stimulus is refused: {faults[0]}')
    return text


def start_model(build_dir: Path, spec: dict, out: Path, run: dict) -> subprocess.Popen:
    """The stimulus and the run's record written, the native model started with its log in out/wire.log."""
    import wire_scenario
    out.mkdir(parents=True, exist_ok=True)
    cleared(out, (*RESULTS, 'run.json', 'wire.txt', 'wire.log', 'uart.txt'))
    (out / 'wire.txt').write_text(stimulus(spec, run))
    record = dict(run, executable_sha256=spec['executable_sha256'], build_sha256=build_digest(spec),
                  stimulus_sha256=digest(out / 'wire.txt'))
    (out / 'run.json').write_text(json.dumps(record, indent=1) + '\n')
    sink = (out / 'wire.log').open('w')
    return subprocess.Popen([str(build_dir / 'native/Vsim'), str(out / 'wire.txt'), str(out / 'uart.txt'),
                             str(wire_scenario.limit_ms(run['draws'], run['announces']))],
                            stdout=sink, stderr=subprocess.STDOUT, cwd=build_dir / 'soc/gateware')   # its ROM files


def finish_model(model: subprocess.Popen, out: Path) -> None:
    """The model's exit status and its log's digest, added to the run's record."""
    status = model.wait()
    record = json.loads((out / 'run.json').read_text())
    (out / 'run.json').write_text(json.dumps(dict(record, status=status, log_sha256=digest(out / 'wire.log')),
                                             indent=1) + '\n')


def recorded(spec: dict, out: Path) -> dict:
    """The run's record, refused unless the build, the stimulus and the log are the ones it names and the model
    ended well."""
    run = json.loads((out / 'run.json').read_text())
    for what, now, then in (
            ('point', spec['point'], run.get('point')),
            ('build', spec['executable_sha256'], run.get('executable_sha256')),
            ('build record', build_digest(spec), run.get('build_sha256')),
            ('stimulus', digest(out / 'wire.txt'), run.get('stimulus_sha256')),
            ('log', digest(out / 'wire.log'), run.get('log_sha256'))):
        if now != then:
            raise ValueError(f"the {what} is not the one the run in {out} records ({str(now)[:16]}, not "
                             f'{str(then)[:16]})')
    if (out / 'wire.txt').read_text() != stimulus(spec, run):
        raise ValueError(f"the stimulus in {out} is not the one its record's draws, seed, load and ANNOUNCEs give")
    if run.get('status') != 0:
        raise ValueError(f"the native model exited {run.get('status')}; see {out / 'wire.log'}")
    return run


def graded(spec: dict, out: Path) -> int:
    """One run's grade and its plants: 0 a pass, 1 a finding or an escaped plant; a refusal raises."""
    import wire_grade
    import wire_selftest
    cleared(out, RESULTS)
    run = recorded(spec, out)
    print(f"== {out.name}: point {run['point']}, load {run['load']}, seed {run['seed']}, {run['draws']} draws, "
          f"to ANNOUNCE {run['announces']}")
    code = wire_grade.main([str(out / 'wire.log'), str(spec['sys_hz']), str(run['draws']), str(spec['interfaces']),
                            str(run['announces']), str(out / 'wire.txt'), json.dumps(spec['streams']),
                            str(out / 'results.json')])
    if code == 2:
        return code
    (out / 'table.md').write_text(wire_grade.table(json.loads((out / 'results.json').read_text())))
    plan = wire_grade.plan_of((out / 'wire.txt').read_text(), spec['streams'])
    escaped = wire_selftest.plants((out / 'wire.log').read_text(), spec['sys_hz'], run['draws'], spec['interfaces'],
                                   run['announces'], plan)
    return code or (1 if escaped else 0)


def run_one(build_dir: Path, spec: dict, out: Path, run: dict) -> int:
    """One run: the model, then its grade."""
    model = start_model(build_dir, spec, out, run)
    finish_model(model, out)
    return graded(spec, out)


def built(build_dir: Path, point: str | None, reuse: bool) -> dict:
    """The build, made or reused."""
    import wire_build
    if reuse:
        spec = wire_build.reused(build_dir)
        if point and spec['point'] != point:
            raise ValueError(f"the build in {build_dir} is of point {spec['point']}, not {point}")
        return spec
    if not point:
        raise ValueError('--point is required to build')
    return wire_build.build(build_dir, point)


def ci(build_dir: Path, reuse: bool) -> int:
    """The CI step (see the module's docstring)."""
    import wire_grade
    import wire_scenario
    import wire_selftest
    begun = time.monotonic()
    for load in ('none', 'composed'):
        cleared(build_dir / 'results' / f'ci-{load}', RESULTS)
    code = wire_selftest.main()
    spec = built(build_dir, '1x1', reuse)
    print(f'ctrl_wire_timing CI: build ready after {time.monotonic() - begun:.0f} s')
    runs = {load: dict(point='1x1', draws=wire_scenario.CI_DRAWS[load], seed=0, load=load,
                       announces=wire_scenario.CI_ANNOUNCES)
            for load in ('none', 'composed')}
    models = {load: start_model(build_dir, spec, build_dir / 'results' / f'ci-{load}', run)
              for load, run in runs.items()}
    for load, model in models.items():
        finish_model(model, build_dir / 'results' / f'ci-{load}')
    for load in runs:
        code = max(code, graded(spec, build_dir / 'results' / f'ci-{load}'))
    print(f'ctrl_wire_timing CI: {"PASS" if code == 0 else "FAIL"}, {wire_grade.WITHOUT_POLL}, '
          f'wall {time.monotonic() - begun:.0f} s')
    return code


def main() -> int:
    """Build or reuse, run and grade; regrade a run; the CI step; a campaign unit; or the self-test."""
    args = arguments()
    if args.self_test:
        import wire_selftest
        return wire_selftest.main()
    if not args.build_dir:
        print('REFUSED: --build-dir is required')
        return 2
    build_dir = args.build_dir.resolve()
    out_dirs = [build_dir] + ([args.out.resolve()] if args.out else [])
    if any(d == ROOT or ROOT in d.parents for d in out_dirs):
        print('REFUSED: use build and output directories outside the checkout')
        return 2
    if args.campaign and not args.out:
        print('REFUSED: a campaign unit needs --out')
        return 2
    os.environ.setdefault('PYTHONHASHSEED', '0')
    import wire_scenario
    out = args.out.resolve() if args.out else build_dir / 'results' / f'{args.load}-s{args.seed}'
    if not args.ci:   # before anything is refused, so no refusal leaves an older run's table
        cleared(out, RESULTS)
    try:
        if args.ci:
            return ci(build_dir, args.reuse_build)
        spec = built(build_dir, args.point, args.reuse_build or args.regrade or args.campaign)
    except (RuntimeError, OSError, KeyError, ValueError) as error:
        print(f'REFUSED: {error}')
        return 2
    if args.campaign:
        run = dict(point=spec['point'], draws=wire_scenario.CAMPAIGN_DRAWS[args.load], seed=args.seed, load=args.load,
                   announces=wire_scenario.CAMPAIGN_ANNOUNCES)
        return refusing(lambda: run_one(build_dir, spec, out, run))
    if args.regrade:
        if not all((out / name).is_file() for name in ('wire.log', 'wire.txt', 'run.json')):
            print(f'REFUSED: no log, stimulus and run record to regrade in {out}')
            return 2
        return refusing(lambda: graded(spec, out))
    run = dict(point=spec['point'], draws=args.draws if args.draws is not None else DRAWS, seed=args.seed,
               load=args.load,
               announces=args.announces if args.announces is not None else wire_scenario.CI_ANNOUNCES)
    return refusing(lambda: run_one(build_dir, spec, out, run))


def refusing(step: Callable[[], int]) -> int:
    """A run or a regrade, its refusal (a stimulus refused, a log the grader cannot read) exit 2 on every path."""
    import wire_grade
    try:
        return step()
    except (ValueError, wire_grade.Refused) as error:
        print(f'REFUSED: {error}')
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
