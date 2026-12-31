# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The self-test's checks of the comparison over eight link layouts (link_layouts.py). The records are the measured
bases of 8x8/2if before and after one change that made each layout cheaper by a different amount."""
from __future__ import annotations

import contextlib
import io
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple
from unittest.mock import patch

import build
import link_layouts
import over_ledger
import run
import scenario

Check = tuple[str, bool, str]
BEFORE = (34364, 34885, 34719, 35735, 37089, 35471, 37259, 35210)
AFTER = (34170, 34276, 34495, 34826, 35917, 34327, 36181, 34253)
#: The mean, lowest, highest and own layout's difference of the two.
DIFFERENCES = (-786, -1172, -194, -194)
#: The tiles each layout's space may take past its point's entry.
OVER = [0.0, 0.5, 0.5, 1.0, 1.0, 1.5, 1.5, 2.0]


def record(bases: tuple[int, ...], **changed: object) -> dict:
    """A record of the eight layouts with these bases."""
    return dict(dict(point='8x8', variant='none', groups=['acmp-cmd'], plant='none',
                     base=dict(zip(map(str, link_layouts.GAPS), bases)), refused=[]), **changed)


def refusal(before: dict, after: dict) -> str:
    """What the comparison refuses the two records with, or nothing."""
    try:
        link_layouts.difference(before, after)
    except ValueError as error:
        return str(error)
    return ''


def written(firmware: build.Plant | str) -> str:
    """What a layout writes in front of MAAP's poll, nothing for the image's own."""
    return firmware.replacement if isinstance(firmware, build.Plant) else ''


def ran(build_dir: Path, now: dict | Exception, before: Path | None = None,
        printed: io.StringIO | None = None) -> tuple[int, bool]:
    """The command's status in a build directory with its images' measurement given, and whether it came to measure;
    what it prints goes to `printed`."""
    argv = ['--point', '8x8', '--groups', 'acmp-cmd', '--build-dir', str(build_dir)]
    with patch.object(link_layouts, 'measured', side_effect=[now]) as measure, \
            contextlib.redirect_stdout(printed or io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        try:
            status = link_layouts.main(argv + (['--before', str(before)] if before else []))
        except SystemExit as stop:
            status = int(stop.code)
        except (RuntimeError, ValueError):
            status = -1
        return status, measure.called


class Run(NamedTuple):
    """What a run of the command left: its status, or the error it ended with, its record if it wrote one, the layouts
    it built, -1 for one of another point or arm, and the group runs that were given another layout's image or flash."""
    end: int | str
    record: dict | None
    built: list[int]
    foreign: list[str]


def measured(where: Path, *options: str, refused: int | None = None, fails: tuple[str, int] | None = None) -> Run:
    """A run of the command with the real measured() and only the build, the groups read from it, the simulator and the
    grading replaced. Each layout's first group has AFTER's base less 100 and its second has AFTER's own, so the second
    is the dearer one; the layout `refused` has both bases and a refusal, and the step and layout of `fails` fail.
    A group's run gives its log only on its own layout's image and flash image. An option given here overrides the
    run's own."""
    argv = ['--point', '8x8', '--groups', 'save-bind,acmp-cmd', '--build-dir', str(where), '--jobs', '2', *options]
    given = dict(zip(argv[::2], argv[1::2]))
    wanted = (*run.POINTS[given['--point']], given.get('--variant', 'none'))
    places, built, foreign = {}, [], []

    def reached(step: str, gap: int) -> None:
        """One step of the run at one layout, or its failure."""
        if (step, gap) == fails:
            raise RuntimeError(f'the {step} failed at layout {gap}')

    def built_as(place: Path, shape: str, interfaces: int, **selected: object) -> dict:
        """A layout's build, told by the firmware it is given; -1 where it is not of the point and the arm asked for."""
        gap = next(g for g in link_layouts.GAPS
                   if link_layouts.layout(g, given.get('--plant', 'none')) == selected['mutation'])
        built.append(gap if (shape, interfaces, selected['variant']) == wanted else -1)
        reached('build', gap)
        places[place / 'results'] = gap
        return dict(shape=shape, interfaces=interfaces, flash_image=f'flash-{gap}')

    def ran_group(image: Path, out: Path, group: SimpleNamespace, flash: str) -> Path:
        """The simulator's log of one group, or its failure; another log where the image or the flash is not the one of
        the layout whose results these are."""
        reached('simulator', places[out])
        if (image / 'results', flash) == (out, f'flash-{places[out]}'):
            return out / f'{group.name}.log'
        foreign.append(f'layout {places[out]}, {group.name}: {image.name}, {flash}')
        return out / 'foreign.log'

    def graded(groups: list, logs: list[Path], _: dict, out: Path) -> tuple[list, list, list]:
        """The grading: what each group's own log gives in the layout whose results these are."""
        reached('grading', places[out])
        base = AFTER[link_layouts.GAPS.index(places[out])]
        results = [{'passes': {'polls': {'heaviest': {'base': base - 100 * (group is groups[0])}}}}
                   for group, log in zip(groups, logs) if log == out / f'{group.name}.log']
        return results, ['the log lost a line'] if places[out] == refused else [], []

    every = [SimpleNamespace(name=n) for n in ('acmp-cmd', 'adp-idle', 'save-bind')]
    with patch.object(build, 'build', built_as), patch.object(run, 'graded', graded), \
            patch.object(scenario, 'point', lambda *_: None), patch.object(run, 'all_groups', lambda *_: every), \
            patch.object(run, 'run_group', ran_group), contextlib.redirect_stdout(io.StringIO()):
        try:
            end: int | str = link_layouts.main(argv)
        except (RuntimeError, ValueError) as error:
            end = str(error)
    out = where / 'layouts.json'
    return Run(end, json.loads(out.read_text()) if out.exists() else None, built, foreign)


def measured_checks() -> list[Check]:
    """The record a run writes (measured()), and whether it can be compared with afterwards."""
    middle, arm = link_layouts.GAPS[3], 'answering-ports'
    with tempfile.TemporaryDirectory() as given:
        scratch = Path(given)
        runs = {'clean': measured(scratch / 'clean'), 'lost': measured(scratch / 'lost', refused=middle),
                'planted': measured(scratch / 'planted', '--plant', 'work'),
                'arm': measured(scratch / 'arm', '--variant', arm),
                'point': measured(scratch / 'point', '--point', '8x8-1if')}
        failed = {step: measured(scratch / f'failed-{step}', fails=(step, middle))
                  for step in ('build', 'simulator', 'grading')}
        unknown = measured(scratch / 'unknown', '--groups', 'save-bind,no-such-group')
        (scratch / 'next').mkdir()
        same = record(AFTER, groups=['save-bind', 'acmp-cmd'])
        reuse = {name: ran(scratch / 'next', same, scratch / name / 'layouts.json')[0] for name in runs}
    bases = dict(zip(map(str, link_layouts.GAPS), AFTER))
    ends = {name: r.end for name, r in runs.items()}
    records = {name: r.record for name, r in runs.items()}
    return [
        ("a run's record holds every layout's dearest group, the second one here, and a clean run may be compared with",
         (ends['clean'], reuse['clean']) == (0, 0) and all(r['base'] == bases for r in records.values())
         and records['clean']['refused'] == []
         and all(runs[name].built == list(link_layouts.GAPS) for name in ('clean', 'lost', 'planted')),
         str((ends, reuse, records))),
        ('a refusal at one layout, clean ones after it, ends the run with 1 and its record is none to compare with',
         (ends['lost'], records['lost']['refused'], reuse['lost'])
         == (1, [f'layout {middle}: the log lost a line'], 2), str((ends, records['lost'], reuse))),
        ("a planted change's run says so in its record, which is none to compare with",
         (ends['planted'], [records[name]['plant'] for name in ('clean', 'lost', 'planted')], reuse['planted'])
         == (0, ['none', 'none', 'work'], 2), str((ends, records['planted'], reuse))),
        ("a run's images and its record are of its arm and its point, and a record of another arm or point is refused",
         [(ends[name], records[name]['variant'], records[name]['point'], reuse[name], runs[name].built)
          for name in ('arm', 'point')]
         == [(0, arm, '8x8', -1, list(link_layouts.GAPS)), (0, 'none', '8x8-1if', -1, list(link_layouts.GAPS))],
         str((runs['arm'], runs['point'], reuse))),
        ("each layout's groups run on its own image and its own flash image",
         not any(r.foreign for r in runs.values()), str({name: r.foreign for name, r in runs.items() if r.foreign})),
        ('a build, a simulator or a grading that fails at one layout ends the run with its error and leaves no record',
         all((r.end, r.record) == (f'the {step} failed at layout {middle}', None) for step, r in failed.items()),
         str(failed)),
        ('an unknown group beside a good one ends the run before a group runs and leaves no record',
         (unknown.end, unknown.record, unknown.built)
         == ('unknown groups in save-bind,no-such-group', None, [link_layouts.GAPS[0]]), str(unknown)),
    ]


def record_checks() -> list[Check]:
    """The command's records: the one before the change is never the one it writes, and one of a refused run, or of a
    run that ended early, is no record to compare with."""
    flat = {cycles: record((cycles,) * len(BEFORE)) for cycles in (10_000, 10_400, 10_500, 11_000)}
    # no dearer than the record before it, so only the refusal can end its run with 1
    lost = dict(flat[10_000], refused=['layout 16: acmp-cmd: the log lost a line'])
    said = io.StringIO()
    with tempfile.TemporaryDirectory() as scratch:
        old, new, link = (Path(scratch) / name for name in ('old', 'new', 'link'))
        old.mkdir()
        new.mkdir()
        link.symlink_to(old)
        kept = old / 'layouts.json'
        first = ran(old, flat[10_000])
        (Path(scratch) / 'hard.json').hardlink_to(kept)
        same = [ran(old, flat[10_400], path) for path in (kept, link / 'layouts.json', Path(scratch) / 'hard.json')]
        whole = json.loads(kept.read_text()) == flat[10_000]
        apart = ran(new, flat[10_400], kept)
        refused = [ran(new, lost), ran(old, flat[10_500], new / 'layouts.json'), ran(new, lost, kept, said)]
        planted = [ran(new, dict(flat[11_000], plant='work'), kept), ran(old, flat[10_500], new / 'layouts.json')]
        early = [ran(new, flat[10_000]), ran(new, RuntimeError()), ((new / 'layouts.json').exists(), True)]
        silent = []
        for what in ('refused', 'plant'):
            mute = Path(scratch) / f'no-{what}.json'
            for says in ({name: value for name, value in flat[10_000].items() if name != what},
                         {**flat[10_000], what: None}):
                mute.write_text(json.dumps(says))
                silent.append(ran(new, flat[10_000], mute))
    return [
        ('a record to compare with that is the one the run writes is refused before a build, by any name, and kept',
         (first, same, whole, apart) == ((0, True), [(2, False)] * 3, True, (1, True)),
         str((first, same, whole, apart))),
        ("a refused run's record is compared with nothing",
         refused == [(1, True), (2, False), (1, True)] and said.getvalue() == f"REFUSED {lost['refused'][0]}\n",
         str((refused, said.getvalue()))),
        ("a planted change's record may be compared, and is none to compare with",
         planted == [(1, True), (2, False)], str(planted)),
        ('a record that does not say what was refused, or what was planted, is none to compare with',
         silent == [(2, False)] * 4, str(silent)),
        ("a run that ends early leaves no earlier run's record", early == [(0, True), (-1, True), (False, True)],
         str(early)),
    ]


def layout_checks() -> list[Check]:
    """The differences, the bound's two sides, the records refused and each layout's edits."""
    import ctrl_memory
    d = link_layouts.difference(record(BEFORE), record(AFTER))
    turned = [record(bases) for bases in (BEFORE, AFTER)]
    for r in turned:
        r['base'] = dict(reversed(r['base'].items()))
    other_order = [link_layouts.difference(*pair) for pair in (turned, (turned[0], record(AFTER)))]
    flat = (10_000,) * len(BEFORE)
    dearer = [link_layouts.difference(record(flat), record(tuple(b + k for b in flat))) for k in (100, 101)]
    lone = link_layouts.difference(record(flat), record((10_800, *flat[1:])))
    refused = [refusal(record(BEFORE), other) for other in (
        record(AFTER, point='1x1'), record(AFTER, variant='valid-destinations'), record(AFTER, groups=['save-bind']),
        record(AFTER[:-1]), record(AFTER, refused=['a lost line']))]
    space = {gap: written(link_layouts.layout(gap)) for gap in link_layouts.GAPS}
    over = [getattr(link_layouts.layout(gap), 'over', 0.0) for gap in link_layouts.GAPS]
    entry = ctrl_memory.LEDGERED['8x8-one-interface']
    held = over_ledger.raised({'a': entry}, 1.5)['a']
    plants = {name: written(link_layouts.layout(16, name)) for name in link_layouts.PLANTS}
    groups = [link_layouts.dearest([{'passes': {'polls': {'heaviest': {'base': base}}}} for base in bases])
              for bases in ((10_000, 11_000), (10_000, 11_000, 10_500))]
    firmware = build.ROOT / 'sw/firmware'
    sources = {firmware / link_layouts.SOURCE: link_layouts.BEFORE} | {
        firmware / 'ctrl' / path: anchor for _, edits in link_layouts.PLANTS.values() for path, anchor, _ in edits}
    return [
        ("a layout's base is the dearest of its groups', whichever group has it", groups == [11_000, 11_000],
         str(groups)),
        ('the layouts are compared one by one', (round(d.mean), d.lowest, d.highest, d.own) == DIFFERENCES
         and not link_layouts.red(d), str(d)),
        ("the image's own layout is the one without space, whatever the order of a record's keys",
         other_order == [d, d], str(other_order)),
        ('a mean difference over 1 % is red, one at it is not',
         [link_layouts.red(x) for x in dearer] == [False, True], str(dearer)),
        ('one layout alone does not make a change red', not link_layouts.red(lone), str(lone)),
        ('records of another point, arm or group, without every layout, or of a refused run are refused',
         all(word in r for word, r in zip(('point', 'variant', 'groups', 'layouts', 'lost'), refused)), str(refused)),
        ("each layout has its own space, the first the image's own",
         space[0] == '' and [text.count(f'.space {64 * gap}\\n') for gap, text in space.items() if gap] == [1] * 7,
         str(space)),
        ("each layout's image may pass its point's entry by its own space only", over == OVER
         and (held.tiles, held.symbols) == (entry.tiles + 1.5, entry.symbols), str((over, held.tiles))),
        ('a planted change is in every layout: one more cache line, or work in the first poll',
         '.space 1088\\n' in plants['one-line'] and '.space 1024\\n' in plants['work']
         and link_layouts.layout(0, 'work').also == link_layouts.PLANTS['work'][1], str(plants)),
        ("every edit's anchor is once in its file",
         [path.read_text().count(anchor) for path, anchor in sources.items()] == [1] * len(sources), str(sources)),
        *record_checks(),
        *measured_checks(),
    ]
