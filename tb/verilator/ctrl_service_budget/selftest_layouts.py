# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The self-test's checks of the comparison over eight link layouts (link_layouts.py). The records are the measured
bases of 8x8/2if before and after one change that made each layout cheaper by a different amount."""
from __future__ import annotations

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
    return dict(dict(point='8x8', variant='none', groups=['acmp-cmd'],
                     base=dict(zip(map(str, link_layouts.GAPS), bases))), **changed)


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


def layout_checks() -> list[Check]:
    """The differences, the bound's two sides, the records refused and each layout's edits."""
    import ctrl_memory
    d = link_layouts.difference(record(BEFORE), record(AFTER))
    most = int(link_layouts.DEARER * sum(BEFORE) / len(BEFORE))
    dearer = [link_layouts.difference(record(BEFORE), record(tuple(b + most + k for b in BEFORE))) for k in (0, 1)]
    one = tuple(b + (len(BEFORE) * most if k == 0 else 0) for k, b in enumerate(BEFORE))
    lone = link_layouts.difference(record(BEFORE), record(one))
    refused = [refusal(record(BEFORE), other) for other in (
        record(AFTER, point='1x1'), record(AFTER, variant='valid-destinations'), record(AFTER, groups=['save-bind']),
        record(AFTER[:-1]))]
    space = {gap: written(link_layouts.layout(gap)) for gap in link_layouts.GAPS}
    over = [getattr(link_layouts.layout(gap), 'over', 0.0) for gap in link_layouts.GAPS]
    entry = ctrl_memory.LEDGERED['8x8-one-interface']
    held = over_ledger.raised({'a': entry}, 1.5)['a']
    plants = {name: written(link_layouts.layout(16, name)) for name in link_layouts.PLANTS}
    firmware = build.ROOT / 'sw/firmware'
    sources = {firmware / link_layouts.SOURCE: link_layouts.BEFORE} | {
        firmware / 'ctrl' / path: anchor for _, edits in link_layouts.PLANTS.values() for path, anchor, _ in edits}
    return [
        ('the layouts are compared one by one', (round(d.mean), d.lowest, d.highest, d.own) == DIFFERENCES
         and not link_layouts.red(d), str(d)),
        ('a mean difference over the bound is red, one at it is not',
         [link_layouts.red(x) for x in dearer] == [False, True], str(dearer)),
        ('one layout alone does not make a change red', not link_layouts.red(lone), str(lone)),
        ('records of another point, arm or group, or without every layout, are refused',
         all(word in r for word, r in zip(('point', 'variant', 'groups', 'layouts'), refused)), str(refused)),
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
    ]
