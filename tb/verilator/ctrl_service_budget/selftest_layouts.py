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
from unittest.mock import patch

import build
import link_layouts
import over_ledger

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


def ran(build_dir: Path, now: dict | Exception, before: Path | None = None) -> tuple[int, bool]:
    """The command's status in a build directory with its images' measurement given, and whether it came to measure."""
    argv = ['--point', '8x8', '--groups', 'acmp-cmd', '--build-dir', str(build_dir)]
    with patch.object(link_layouts, 'measured', side_effect=[now]) as measure, \
            contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        try:
            status = link_layouts.main(argv + (['--before', str(before)] if before else []))
        except SystemExit as stop:
            status = int(stop.code)
        except (RuntimeError, ValueError):
            status = -1
        return status, measure.called


def record_checks() -> list[Check]:
    """The command's records: the one before the change is never the one it writes, and one of a refused run, or of a
    run that ended early, is no record to compare with."""
    flat = {cycles: record((cycles,) * len(BEFORE)) for cycles in (10_000, 10_400, 10_500, 11_000)}
    lost = dict(flat[11_000], refused=['layout 16: acmp-cmd: the log lost a line'])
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
        refused = [ran(new, lost), ran(old, flat[10_500], new / 'layouts.json'), ran(new, lost, kept)]
        planted = [ran(new, dict(flat[11_000], plant='work'), kept), ran(old, flat[10_500], new / 'layouts.json')]
        early = [ran(new, flat[10_000]), ran(new, RuntimeError()), ((new / 'layouts.json').exists(), True)]
    return [
        ('a record to compare with that is the one the run writes is refused before a build, by any name, and kept',
         (first, same, whole, apart) == ((0, True), [(2, False)] * 3, True, (1, True)),
         str((first, same, whole, apart))),
        ("a refused run's record is compared with nothing",
         refused == [(1, True), (2, False), (1, True)], str(refused)),
        ("a planted change's record may be compared, and is none to compare with",
         planted == [(1, True), (2, False)], str(planted)),
        ("a run that ends early leaves no earlier run's record", early == [(0, True), (-1, True), (False, True)],
         str(early)),
    ]


def layout_checks() -> list[Check]:
    """The differences, the bound's two sides, the records refused and each layout's edits."""
    import ctrl_memory
    d = link_layouts.difference(record(BEFORE), record(AFTER))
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
    ]
