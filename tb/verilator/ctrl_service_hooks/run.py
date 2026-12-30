#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The control-plane timing hooks on the target core (#665): the eight NFR-SCOUT-03 hooks, measured and ordered.

The split platform's image (ctrl_plat_image.py), linked unmodified, runs on
the CPU budget harness's split SoC with the platform's CSR window
(hooks_soc.py). Every group is one stimulus script from the boot on: the CPU
budget harness's groups, graded by its grader, and this harness's
(hooks.py). Each measured path is graded against its hook's bound,
min(T_svc, its family's ceiling) plus any normative wait, and its margin to
its hook's reference interval is recorded, which grades nothing. Those are the bounds in the tree
at this base; each table adds a column of the amended bounds (hooks.py), for
information, which grades nothing. Each hook's ordering check reads the same
logs, apart from the budget.

Exit 0 when every selected group was graded, every path was measured,
every ordering check that applied found nothing, a run of every group
measured and ordered every hook its arm serves (uncovered) and every path
is within its hook's bound by at least the layout swing
(hooks.LAYOUT_SWING_CYCLES), but for HELD_EGRESS's under
--record-findings; 1 otherwise. With
--plant, 0 when the plant's own words are found in its run, on the path it
delays for a late plant, and 1 when it escapes. 2 refuses the command or the
build.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
import hooks_build  # noqa: E402
import hooks  # noqa: E402
import bind_save  # noqa: E402  the CPU budget harness's bind groups and their flash times, read only
import grade  # noqa: E402  its grader, read only
import save_window  # noqa: E402  its windows in a save, read only
import scenario  # noqa: E402  its stimulus, read only

#: The groups whose paths run under the composed load: the CPU budget harness's backlog rows and this
#: harness's composed rows. A window in a save, backlog-adp@<phase>-<k>, is its backlog row's (save_window.row).
LOADED = (*grade.BACKLOG_ROWS, *hooks.composed_rows())
#: The group whose rows are over their bound by its own stimulus, which holds the egress for 60 ms: the only late
#: paths a run may record and pass (--record-findings).
HELD_EGRESS = 'backlog-owed'
#: What a table's bounds are, under its heading.
BOUNDS_NOTE = ('Graded against the bounds in the tree at this base. The amended column gives the owner\'s decisions of '
               '2026-11-06 on #665, for information: it grades nothing.')


def log_record(spec: dict, group: scenario.Group) -> dict:
    """What a group's log is made with: the native model, the script and the flash part's times."""
    return dict(model=spec['executable_sha256'], script=hashlib.sha256(group.script().encode()).hexdigest(),
                flash_us=list(group.save.get('flash_us', ())))


def record_path(out: Path, group: scenario.Group) -> Path:
    """Where the record of a group's log stands, beside the log."""
    return out / f'{group.name}.run.json'


def record_log(out: Path, spec: dict, group: scenario.Group) -> None:
    """Write what made a group's finished log, with the log's own digest."""
    record_path(out, group).write_text(json.dumps(dict(log_record(spec, group), log=log_digest(out, group))) + '\n')


def log_digest(out: Path, group: scenario.Group) -> str:
    """The digest of a group's log as it stands."""
    return hashlib.sha256((out / f'{group.name}.log').read_bytes()).hexdigest()


def stale_logs(out: Path, spec: dict, groups: list[scenario.Group]) -> list[str]:
    """The groups with no log in `out`, or with one that another model, script or flash times made, that does not say
    what made it, or that is not the log its record was written for."""
    return [g.name for g in groups if not (out / f'{g.name}.log').is_file() or not record_path(out, g).is_file()
            or json.loads(record_path(out, g).read_text()) != dict(log_record(spec, g), log=log_digest(out, g))]


def run_groups(build_dir: Path, spec: dict, out: Path, groups: list[scenario.Group], jobs: int) -> list[Path]:
    """The native model on every group's script, one run for each of the flash part's times the groups ask for, that
    simulates the steps its scripts share once (shared_steps.hpp); a group's log is what its own boot would print."""
    logs = [out / f'{g.name}.log' for g in groups]
    for group, log in zip(groups, logs):
        log.with_suffix('.txt').write_text(group.script())
        log.write_text('')   # what an earlier run left is no log of this one
        record_path(out, group).unlink(missing_ok=True)
    times = [tuple(g.save.get('flash_us', ())) for g in groups]
    for flash_us in sorted(set(times)):
        listed = out / f'scripts{"".join(f"-{us}" for us in flash_us)}.list'
        listed.write_text(''.join(f'{log.with_suffix(".txt")}\t{log}\n'
                                  for log, own in zip(logs, times) if own == flash_us))
        subprocess.run([str(build_dir / 'native/Vsim'), '--shared', str(listed), '-', str(jobs)],
                       cwd=build_dir / 'soc/gateware', check=False,
                       env=bind_save.environment(dict(flash_us=flash_us), out))
    for group in groups:
        record_log(out, spec, group)
    return logs


def all_logged(groups: list[scenario.Group], logs: list[Path]) -> bool:
    """Whether at least one group was selected and each has its own log, in the groups' order."""
    return bool(groups) and [log.stem for log in logs] == [g.name for g in groups]


def clock_label(spec: dict) -> str:
    """The CPU clock a run was measured at, labelled: `sys` is the product's split CPU clock (the owner's decision
    of 2026-10-30 on #665); `milan`, the wiring before it, is history and never the product's."""
    mhz = spec['cpu_hz'] / 1e6
    bus = f'bus {spec["sys_hz"] / 1e6:g} MHz'
    if spec['cpu_clock'] == hooks_build.CPU_CLOCKS[0]:
        return f'CPU {mhz:g} MHz on sys (the product split CPU clock), {bus}'
    return (f'CPU {mhz:g} MHz on the Milan clock (history: the earlier wiring, not the product split CPU clock '
            f'of {spec["product_cpu_hz"] / 1e6:g} MHz), {bus}')


def hook_row(row: dict, group: str) -> dict:
    """One graded path with its hook, its bound, its verdict and its margin to the reference interval."""
    hook = hooks.hook_of(row)
    bound = hooks.bound_ms(row['family']) + row['wait_ms']
    unbounded = bool(row.get('starved') or row.get('unanswered'))
    reference = hooks.normative_ms(hook, row['family'])
    return dict(hook=hook, group=group, probe=row['probe'], path=row['path'][0], row=row['row'],
                interface=row['interface'],
                family=row['family'], ms=row['ms'], cpu_cycles=row['cpu_cycles'], wait_ms=row['wait_ms'],
                bound_ms=bound, within=not unbounded and row['ms'] <= bound, unbounded=unbounded,
                loaded=save_window.row(group) in LOADED, normative_ms=reference,
                margin_ms=round(reference - row['wait_ms'] - row['ms'], 5), ahead=row.get('ahead', 0))


def held_row(held: dict, spec: dict) -> dict:
    """H-COUNTERS' held push as a path row (hooks.held_push)."""
    if held.get('missing'):
        return dict(hook='H-COUNTERS', group='hooks-counters', probe=held['probe'], path='counters.held',
                    row='GET_COUNTERS push, held '
                    '(H-COUNTERS)', interface=0, family='notify', ms=0.0, cpu_cycles=0, wait_ms=0.0,
                    bound_ms=hooks.bound_ms('notify'), within=False, unbounded=True, loaded=False,
                    normative_ms=hooks.COUNTERS_NORMATIVE_MS, margin_ms=0.0, ahead=0, missing=True)
    bound = hooks.bound_ms('notify')
    cycles = -(-(held['end'] - held['eligible']) * spec['cpu_hz'] // spec['sys_hz'])
    return dict(hook='H-COUNTERS', group='hooks-counters', probe=held['probe'], path='counters.held',
                row='GET_COUNTERS push, held until 1 s after the last departure, from its eligibility (H-COUNTERS)',
                interface=0, family='notify', ms=held['ms'], cpu_cycles=cycles, wait_ms=held['wait_ms'],
                bound_ms=bound, within=held['ms'] <= bound, unbounded=False, loaded=False,
                normative_ms=hooks.COUNTERS_NORMATIVE_MS,
                margin_ms=round(hooks.COUNTERS_NORMATIVE_MS - held['wait_ms'] - held['ms'], 5), ahead=0)


def service_ms(r: dict) -> float:
    """A path's service: its time, less W where the time contains it (hooks.WAIT_IN_TIME). There W is the longest wait
    allowed, not the one that happened, so this is only the least the service can be, below zero too. A path with a W
    in neither list is refused by name."""
    if not r['wait_ms'] or r['path'] in hooks.WAIT_NOT_IN_TIME:
        return r['ms']
    if r['path'] not in hooks.WAIT_IN_TIME:
        raise grade.Refusal(f"{r['probe']}: its path {r['path']} has a W of {r['wait_ms']:g} ms and is in neither "
                            'hooks.WAIT_IN_TIME nor hooks.WAIT_NOT_IN_TIME')
    return r['ms'] - r['wait_ms']


def slack_cycles(r: dict, cpu_hz: int) -> int:
    """The CPU cycles a path has left to its bound, its bound in CPU cycles less its own; negative over it, and for
    a path never served."""
    if r['unbounded'] or r.get('missing'):
        return -1
    return round(r['bound_ms'] * cpu_hz / 1000) - r['cpu_cycles']


def grade_all(groups: list, logs: list[Path], spec: dict, out: Path) -> dict:
    """Every group's grade, path rows, ordering checks, refusals and findings."""
    rows, refusals, findings, timeouts = [], [], [], []
    checks = {h: dict(applied=0, undecided=0, findings=[]) for h in hooks.HOOKS}
    unmeasured = []
    for group, log in zip(groups, logs, strict=True):
        text = log.read_text()
        try:
            result = hooks.graded(text, group, spec)
        except grade.Refusal as error:
            refusals.append(str(error))
            continue
        refusals += hooks.acmp_unproved(text, group, spec)
        timeouts += [f'`{group.name}`: {wait}, {times} times' for wait, times in Counter(result['timeouts']).items()]
        (out / f'{group.name}.json').write_text(json.dumps(result, indent=1) + '\n')
        for r in result['probes']:
            if r['status'] != 'measured':
                unmeasured.append((r, group.name))
                continue
            rows.append(hook_row(r, group.name))
        held = hooks.held_push(text, group, spec)
        if held is not None:
            rows.append(held_row(held, spec))
        ordered = hooks.ordering(text, group, spec)
        own = hooks.ORDER_GROUPS.get(group.name)
        if own and not ordered[own].applied:
            refusals.append(f'{group.name}: its ordering check, {own}, applied to nothing')
        for hook, checked in ordered.items():
            checks[hook]['applied'] += checked.applied
            checks[hook]['undecided'] += checked.undecided
            checks[hook]['findings'] += [f'{x} ({group.name})' for x in checked.findings]
    superseded = []
    for r, group in unmeasured:
        by = hooks.SUPERSEDED.get(r['path'][0])
        if by and any((x['group'], x['path'], x['interface']) == (by, *r['path']) for x in rows):
            superseded.append(f"{r['probe']} ({group}): {r['status']}: {r['reason']}; measured by {by}")
        else:
            refusals.append(f"{r['probe']}: {r['status']}: {r['reason']}")
    for r in rows:
        r['slack_cycles'] = slack_cycles(r, spec['cpu_hz'])
        if r.get('missing'):
            findings.append(f"LATE {r['hook']}: {r['probe']}: the held push was never sent")
        elif not r['within']:
            what = 'never served' if r['unbounded'] else f"{r['ms']:.3f} ms"
            findings.append(f"LATE {r['hook']}: {r['probe']}: {what} against its bound {r['bound_ms']:g} ms "
                            f"({r['group']})")
        elif r['slack_cycles'] < hooks.LAYOUT_SWING_CYCLES:
            findings.append(f"NARROW {r['hook']}: {r['probe']}: {r['ms']:.3f} ms, within its bound "
                            f"{r['bound_ms']:g} ms by {r['slack_cycles']:,} CPU cycles, under the layout swing of "
                            f"{hooks.LAYOUT_SWING_CYCLES:,} ({r['group']})")
    for hook, c in checks.items():
        findings += c['findings']
    return dict(rows=rows, refusals=refusals, superseded=superseded, findings=findings, checks=checks,
                timeouts=timeouts)


def late(findings: list[str], record: bool) -> list[str]:
    """The LATE and NARROW findings that fail a run: all of them, but for HELD_EGRESS's when they are recorded."""
    return [x for x in findings if x.startswith(('LATE ', 'NARROW '))
            and not (record and x.endswith(f'({HELD_EGRESS})'))]


def uncovered(graded: dict, arm: str) -> list[str]:
    """What a run of every group owes and this one lacks: each hook a measured path and an ordering check that
    applied. The idle face serves no counter, so H-COUNTERS has neither there."""
    out = []
    for hook, checked in graded['checks'].items():
        if hook == 'H-COUNTERS' and arm == 'idle':
            continue
        if not any(r['hook'] == hook for r in graded['rows']):
            out.append(f'{hook}: a run of every group measured no path of it')
        if not checked['applied']:
            out.append(f'{hook}: a run of every group never applied its ordering check')
    return out


def summary(graded: dict) -> dict[str, dict]:
    """Each hook's worst path alone and under the composed load, its misses and its ordering check."""
    out = {}
    for name, hook in hooks.HOOKS.items():
        mine = [r for r in graded['rows'] if r['hook'] == name]
        worst = {}
        for loaded in (False, True):
            part = [r for r in mine if r['loaded'] == loaded]
            if part:
                top = max(part, key=lambda r: (r['unbounded'], service_ms(r)))
                worst['loaded' if loaded else 'alone'] = top
        check = graded['checks'][name]
        narrow = sum(r['within'] and r['slack_cycles'] < hooks.LAYOUT_SWING_CYCLES for r in mine)
        out[name] = dict(paths=len(mine), misses=sum(not r['within'] for r in mine), narrow=narrow, worst=worst,
                         ordering=hook.ordering, applied=check['applied'], undecided=check['undecided'],
                         ordering_findings=check['findings'], clauses=hook.clauses)
    return out


def cell(r: dict | None) -> str:
    """A table cell: ms (bound), the path, its W if it has one, and the reference interval's arithmetic, or -."""
    if r is None:
        return '-'
    ms = 'never served' if r['unbounded'] else f"{r['ms']:.3f}"
    verdict = '' if r['within'] else ' **over its bound**'
    held = f", W {r['wait_ms']:g}" if r['wait_ms'] else ''
    return (f"{ms} ({r['bound_ms']:g}){verdict}, `{r['probe']}`{held}, "
            f"{r['margin_ms']:.1f} of the reference {r['normative_ms']:g}")


def amended_cell(name: str, graded: dict, interfaces: int) -> str:
    """A hook's amended service bounds, for information: each distinct one, or - with no path."""
    bounds = {hooks.amended_service_ms(r, interfaces) for r in graded['rows'] if r['hook'] == name}
    return ', '.join(f'{ms:g}' for ms in sorted(bounds)) or '-'


def table(point: str, spec: dict, graded: dict) -> str:
    """The Markdown summary of one run: each hook, then every path, then the refusals and findings."""
    interfaces = spec['interfaces']
    lines = [f'### {point}, {clock_label(spec)}, face arm {spec["arm"]}', '', BOUNDS_NOTE, '',
             '| Hook | Paths | Over its bound | Within it by less than the layout swing | Worst alone, ms (bound) '
             '| Worst under the composed load, ms (bound) | Amended service bound, ms, for information '
             '| Ordering check applied (undecided) | Ordering findings |',
             '|---|---:|---:|---:|---|---|---:|---:|---:|']
    for name, s in summary(graded).items():
        lines.append(f"| {name} | {s['paths']} | {s['misses']} | {s['narrow']} | {cell(s['worst'].get('alone'))} | "
                     f"{cell(s['worst'].get('loaded'))} | {amended_cell(name, graded, interfaces)} | "
                     f"{s['applied']} ({s['undecided']}) | {len(s['ordering_findings'])} |")
    lines += ['', '| Hook | Path | Group | Interface | ms | CPU cycles | W ms | Bound at this base, ms '
              '| Amended bound, ms, for information | Within | Slack, CPU cycles '
              '| Under load | Reference interval less W and the path, ms |',
              '|---|---|---|---:|---:|---:|---:|---:|---:|---|---:|---|---:|']
    for r in sorted(graded['rows'], key=lambda r: (r['hook'], r['probe'])):
        lines.append(f"| {r['hook']} | `{r['probe']}` | {r['group']} | {r['interface']} | "
                     f"{'never' if r['unbounded'] else format(r['ms'], '.3f')} | {r['cpu_cycles']:,} | "
                     f"{r['wait_ms']:g} | {r['bound_ms']:g} | {hooks.amended_ms(r, interfaces):g} | "
                     f"{'yes' if r['within'] else 'NO'} | "
                     f"{r['slack_cycles']:,} | {'yes' if r['loaded'] else 'no'} | "
                     f"{r['margin_ms']:.3f} of {r['normative_ms']:g} |")
    lines += ['', 'Refusals:', '', *(f'- {x}' for x in graded['refusals'] or ['none']), '',
              'Probes of the CPU budget harness this harness measured again (hooks.SUPERSEDED):', '',
              *(f'- {x}' for x in graded['superseded'] or ['none']), '',
              'Bounded waits that timed out (each path is graded on what the log holds):', '',
              *(f'- {x}' for x in graded['timeouts'] or ['none']), '', 'Findings:', '',
              *(f'- {x}' for x in graded['findings'] or ['none'])]
    return '\n'.join(lines) + '\n'


def arguments() -> argparse.Namespace:
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__.split('\n', 1)[0])
    parser.add_argument('--point', choices=sorted(hooks_build.POINTS))
    parser.add_argument('--build-dir', type=Path)
    parser.add_argument('--cpu-clock', choices=hooks_build.CPU_CLOCKS, default=hooks_build.CPU_CLOCKS[0],
                        help='sys, the product split CPU clock, 100 MHz (default); or milan, the wiring '
                        'before the owner\'s decision of 2026-10-30, 50 MHz, history')
    parser.add_argument('--arm', choices=('idle', 'answering'), default='idle',
                        help='the face block: idle, as CtrlMailbox holds it (default), or the labelled answering '
                        'arm, whose CTR and GSI windows answer and whose counter-change event the script drives')
    parser.add_argument('--groups', help='comma-separated group names; default every group of the arm')
    parser.add_argument('--jobs', type=int, default=8)
    parser.add_argument('--out', type=Path, help='results directory; default <build-dir>/results')
    parser.add_argument('--reuse-build', action='store_true')
    parser.add_argument('--regrade', action='store_true', help='grade the logs already in --out')
    parser.add_argument('--record-findings', action='store_true',
                        help=f'record the late paths of {HELD_EGRESS} and still exit 0 when nothing else failed')
    parser.add_argument('--plant', choices=sorted(hooks.plants()),
                        help='build that planted defect at 1x1 and the product clock; run its group; it must be '
                        'caught by its own words')
    parser.add_argument('--self-test', action='store_true')
    parser.add_argument('--evidence', type=Path, help='with --self-test: the file that says whether both suites '
                        'are complete')
    return parser.parse_args()


def plant_wanted(plant: hooks.Plant) -> str:
    """What a finding must start with to catch a plant: its words, then the path it delays when it names one, so a
    path its group already misses unplanted cannot catch it (#665)."""
    return plant.words if plant.probe is None else f'{plant.words}: {plant.probe}'


def plant_findings(plant: hooks.Plant, findings: list[str]) -> list[str]:
    """The findings that catch a plant."""
    return [finding for finding in findings if finding.startswith(plant_wanted(plant) + ':')]


def self_test(evidence: Path | None) -> int:
    """Both suites, and whether they judged the names of their lists (selftest_evidence.py)."""
    import hooks_selftest
    import selftest_evidence
    import shared_steps_test   # the CPU budget harness's
    return selftest_evidence.verdict({'hooks_selftest.py': hooks_selftest.judged(),
                                      'shared_steps_test.py': shared_steps_test.judged()}, evidence)


def main() -> int:
    """Build or reuse, run, grade and tabulate one point; or one plant; or the self-test."""
    args = arguments()
    if args.self_test:
        return self_test(args.evidence)
    if not args.build_dir or not (args.point or args.plant):
        print('REFUSED: --build-dir and --point (or --plant) are required')
        return 2
    build_dir = args.build_dir.resolve()
    if build_dir == ROOT or ROOT in build_dir.parents:
        print('REFUSED: use an external scratch build directory')
        return 2
    os.environ.setdefault('PYTHONHASHSEED', '0')
    plant = hooks.plants()[args.plant] if args.plant else None
    point = '1x1' if plant else args.point
    arm = plant[1].arm if plant else args.arm
    clock = hooks_build.CPU_CLOCKS[0] if plant else args.cpu_clock
    try:
        if args.reuse_build or args.regrade:
            spec = hooks_build.reused(build_dir)
            want = (point, arm, clock, [list(e) for e in plant[1].edits] if plant else None)
            if (spec['point'], spec['arm'], spec['cpu_clock'], spec['plant']) != want:
                print('REFUSED: the reused build is another point, arm, clock or plant')
                return 2
        else:
            spec = hooks_build.build(build_dir, point, arm, clock, plant[1].edits if plant else None)
    except (RuntimeError, OSError, KeyError, ValueError) as error:
        print(f'REFUSED: {error}')
        return 2
    p = scenario.point(point, spec)
    groups = hooks.groups(p, spec)
    wanted = [plant[1].group] if plant else (args.groups.split(',') if args.groups else None)
    if wanted:
        unknown = set(wanted) - {g.name for g in groups}
        if unknown:
            print(f'REFUSED: unknown groups {sorted(unknown)}')
            return 2
        groups = [g for g in groups if g.name in wanted]
    out = (args.out or build_dir / 'results').resolve()
    out.mkdir(parents=True, exist_ok=True)
    if args.regrade:
        stale = stale_logs(out, spec, groups)
        if stale:
            print(f'REFUSED: no log of this build and these scripts for {stale}')
            return 2
        logs = [out / f'{g.name}.log' for g in groups]
    else:
        logs = run_groups(build_dir, spec, out, groups, args.jobs)
    if not all_logged(groups, logs):
        print(f'REFUSED: {len(logs)} logs for the {len(groups)} selected groups')
        return 1
    graded = grade_all(groups, logs, spec, out)
    if not wanted:
        graded['refusals'] += uncovered(graded, spec['arm'])
    try:
        by_hook = summary(graded)
    except grade.Refusal as error:
        print(f'REFUSED: {error}')
        return 1
    label = clock_label(spec)
    (out / 'table.md').write_text(table(point, spec, graded))
    (out / 'results.json').write_text(json.dumps(dict(point=point, clock=label, cpu_clock=spec['cpu_clock'],
                                                      cpu_hz=spec['cpu_hz'],
                                                      sys_hz=spec['sys_hz'], arm=spec['arm'], plant=args.plant,
                                                      build=spec['executable_sha256'], t_svc_ms=hooks.T_SVC_MS,
                                                      summary=by_hook, **graded), indent=1) + '\n')
    for line in graded['refusals']:
        print('REFUSED', line)
    for line in graded['findings']:
        print('FINDING', line)
    print(*(f'GROUP {log.stem}' for log in logs), sep='\n')
    print(f'{point}, {label}, face arm {spec["arm"]}: {len(groups)} groups, {len(graded["rows"])} paths, '
          f'{len(graded["refusals"])} refusals, {len(graded["findings"])} findings')
    if plant:
        caught = plant_findings(plant[1], graded['findings'])
        found = caught[0] if caught else f'{plant_wanted(plant[1])} not found'
        print(f'PLANT {args.plant} {"caught" if caught else "ESCAPED"}: {found}')
        return 0 if caught else 1
    unapplied = [h for h, c in graded['checks'].items() if not c['applied']]
    if unapplied and not wanted:
        print(f'ORDERING not applied for {unapplied}')
    orders = [x for x in graded['findings'] if x.startswith('ORDER ')]
    if graded['refusals'] or orders or late(graded['findings'], args.record_findings):
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
