#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The polls' base over eight link layouts, and a change judged by them (#1315).

A change moves the hot code, and where the code lies moves the polls' base by more than most changes do. So one image
before and one after say little about a change. This builds a point's image eight times, with 0, 16, ... 112 cache lines
of space behind ACMP's core in the hot code (GAPS), runs the same groups on each and records each layout's dearest
polls' base (poll_grade.py). With --before, the record another tree's run wrote, each layout is compared with the same
one there. The change is red when the eight differences' mean is over DEARER of the mean base before it.

A record names what its run's grading refused, a log that lost a line for one, and a record with a refusal is compared
with nothing. A probe over its budget is no refusal: its passes were measured. A record also names its planted change,
and one with a planted change is no record of a tree without the change.

The comparison says what a change costs, never that a limit is met: poll_grade.py holds the image's own layout to the
stated base. Eight layouts are one cut through all of them, so a ninth can be dearer.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import math
import os
from pathlib import Path
from typing import NamedTuple

import build as builder

#: A cache line in bytes, and the layouts: the cache lines of space each one has.
LINE, GAPS = 64, tuple(range(0, 128, 16))
#: The bytes of rom in half a tile, the ledger's step (ctrl_memory.py).
HALF_TILE = 2048
#: The function the space goes in front of, MAAP's poll, which the hot list places right behind ACMP's core. The space
#: is in the function's own section, so the hot list stays the recorded one (ctrl_hot.py).
SOURCE, BEFORE = 'ctrl/maap/maap_mbx.c', 'static bool poll(void *ctx)\n{\n'
SPACE = '__asm__(".section .text.poll,\\"ax\\",@progbits\\n\\t.space {}\\n\\t.previous");\n'
#: The largest mean difference that is not red, as a share of the mean base before the change.
DEARER = 0.01
#: The planted changes of --plant, each the cache lines it adds to every layout and its edits of the control firmware:
#: a change that only moves the code, never red, and work in the polls' base, always red.
_POLL = 'static bool on_poll(void *ctx)\n{\n'
PLANTS: dict[str, tuple[int, tuple[tuple[str, str, str], ...]]] = {
    'none': (0, ()),
    'one-line': (1, ()),
    'work': (0, (('adp/adp_mbx.c', _POLL, _POLL + '\tfor (volatile unsigned n = 0; n < 40u; ++n) {\n\t}\n'),)),
}


class Difference(NamedTuple):
    """The eight layouts' differences in CPU cycles, after less before, and the largest mean that is not red."""
    mean: float
    lowest: int
    highest: int
    own: int
    most: float


def layout(gap: int, plant: str = 'none') -> builder.Plant | str:
    """The firmware of one layout: its space in the hot code, the half tiles that space may take past the point's
    entry in the memory ledger, and the planted change's edits."""
    lines, edits = PLANTS[plant]
    space = (SPACE.format(LINE * (gap + lines)) if gap + lines else '') + BEFORE
    over = math.ceil(LINE * (gap + lines) / HALF_TILE) / 2
    return (builder.Plant(f'layout-{gap}-{plant}', SOURCE, BEFORE, space, edits, over)
            if gap + lines or edits else 'none')


def dearest(results: list[dict]) -> int:
    """The dearest polls' base of the groups' passes, in CPU cycles."""
    return max(g['passes']['polls']['heaviest']['base'] for g in results)


def whole(record: dict) -> dict:
    """The record, where its run measured every layout and its grading refused nothing; else a ValueError."""
    want = [str(gap) for gap in GAPS]
    if sorted(record['base'], key=int) != want:
        raise ValueError(f"a record holds the layouts {', '.join(record['base'])}, not {', '.join(want)}")
    if record.get('refused') != []:
        raise ValueError(f"a record's run was refused: {record.get('refused', 'it does not say')}")
    return record


def difference(before: dict, after: dict) -> Difference:
    """Each layout after a change against the same one before it. Refused where a record is not whole, or the two do not
    measure the same thing: another point, arm or group."""
    for what in ('point', 'variant', 'groups'):
        if before[what] != after[what]:
            raise ValueError(f'the records differ in their {what}: {before[what]} and {after[what]}')
    want = list(whole(before)['base'])
    whole(after)
    each = [after['base'][gap] - before['base'][gap] for gap in want]
    return Difference(sum(each) / len(each), min(each), max(each), each[want.index(str(GAPS[0]))],
                      DEARER * sum(before['base'].values()) / len(want))


def red(d: Difference) -> bool:
    """Whether the change makes the polls' base dearer."""
    return d.mean > d.most


def line(d: Difference) -> str:
    """The comparison's printed line."""
    return (f"PAIRED the polls' base over {len(GAPS)} layouts, after less before: mean {d.mean:+,.0f} CPU cycles, "
            f'lowest {d.lowest:+,}, highest {d.highest:+,}, own layout {d.own:+,}; at most {d.most:+,.0f} in the mean: '
            + ('RED' if red(d) else 'ok'))


def baseline(before: Path | None, out: Path) -> dict | None:
    """The record before the change, read and found whole before anything is built or written. Refused where it is the
    file this run writes, by whatever name, or a planted change's."""
    if before is None:
        return None
    if out.exists() and before.samefile(out):
        raise ValueError(f'--before {before} is the record this run writes: use another build directory')
    record = whole(json.loads(before.read_text()))
    if record.get('plant') != 'none':
        raise ValueError(f"--before {before} is of the planted change {record.get('plant', 'it does not say')}")
    return record


def measured(args: argparse.Namespace) -> dict:
    """The record of the point's eight layouts, with what their grading refuses. The images are built one after another;
    each one's groups run while the next is built."""
    import run
    import scenario
    shape, interfaces = run.POINTS[args.point]
    names = args.groups.split(',')
    record = dict(point=args.point, variant=args.variant, groups=names, plant=args.plant, base={}, refused=[])
    started = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for gap in GAPS:
            place = args.build_dir.resolve() / f'gap-{gap}'
            spec = builder.build(place, shape, interfaces, mutation=layout(gap, args.plant), variant=args.variant)
            groups = [g for g in run.all_groups(scenario.point(args.point, spec), spec) if g.name in names]
            if len(groups) != len(names):
                raise ValueError(f'unknown groups in {args.groups}')
            out = place / 'results'
            out.mkdir(parents=True, exist_ok=True)
            started.append((gap, spec, groups, out, [
                pool.submit(run.run_group, place, out, g, spec.get('flash_image') or '-') for g in groups]))
        for gap, spec, groups, out, runs in started:
            results, refusals, _ = run.graded(groups, [r.result() for r in runs], spec, out)
            record['refused'] += [f'layout {gap}: {r}' for r in refusals]
            if results:
                record['base'][str(gap)] = dearest(results)
                print(f"LAYOUT {gap} cache lines: the dearest polls' base {dearest(results):,} CPU cycles", flush=True)
    return record


def main(argv: list[str] | None = None) -> int:
    """Measure the eight layouts, write their record and judge them against the record before the change."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--point', required=True)
    parser.add_argument('--build-dir', type=Path, required=True, help='a scratch directory outside the checkout')
    parser.add_argument('--groups', required=True, help='comma-separated group names (scenario.py)')
    parser.add_argument('--variant', choices=('none', *builder.VARIANTS), default='none')
    parser.add_argument('--before', type=Path, help="the record (layouts.json) of the tree without the change")
    parser.add_argument('--plant', choices=tuple(PLANTS), default='none', help='a planted change, a control')
    parser.add_argument('--jobs', type=int, default=8)
    args = parser.parse_args(argv)
    root = builder.ROOT
    if root in (args.build_dir.resolve(), *args.build_dir.resolve().parents):
        parser.error('use an external scratch build directory')
    os.environ.setdefault('PYTHONHASHSEED', '0')
    out = args.build_dir / 'layouts.json'
    try:
        before = baseline(args.before, out)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    out.unlink(missing_ok=True)  # a run that ends early leaves no earlier run's record
    record = measured(args)
    out.write_text(json.dumps(record, indent=1) + '\n')
    for r in record['refused']:
        print('REFUSED', r)
    if record['refused'] or before is None:
        return 1 if record['refused'] else 0
    judged = difference(before, record)
    print(line(judged))
    return 1 if red(judged) else 0


if __name__ == '__main__':
    raise SystemExit(main())
