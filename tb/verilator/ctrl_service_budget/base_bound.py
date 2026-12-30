# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The largest polls' base each point's held rows allow (#1315). The stated base (poll_grade.STATED_US) is a share of
the time budget: every row by every source charges each counted pass that base. So the largest base at which every held
row still holds is the most the statement may be, and the row that fails one step above it is the row that binds.

The held rows are the built design's at 1x1/1if (rows_tiers.py), each against its bound, and at 8x8/1if THE TRANSMIT's
row against its stated figure, CTRL_LOOP_TX_MS (flip_grade.tx_held). At 8x8/2if the rows are reported (#872) and give
no largest base: its figure is the highest of eight link layouts plus 5 %, and CTRL_LOOP_TX_MS states the tx row that
follows. This says what the statement may be, never what the image measures: poll_grade.py holds the image to the
statement.
"""
from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

import rows_tiers

#: The grid of the stated costs, in us, and the largest base looked for.
STEP_US, MOST_US = 5, 1000
#: The points with a held row.
POINTS = ('1x1/1if', '8x8/1if')


class Bound(NamedTuple):
    """A point's largest base in us, the row that binds, its W there and one step above, and what holds it, in ms."""
    base_us: int
    row: str
    at_ms: float
    above_ms: float | None
    held_ms: float


def with_base(i: rows_tiers.Inputs, us: int) -> rows_tiers.Inputs:
    """A point's inputs with the polls' base stated at us."""
    return i._replace(c={**i.c, 'base': us})


def held_rows(root: Path, point: str, i: rows_tiers.Inputs) -> dict[str, tuple[float | None, float]]:
    """Each held row's W and what holds it, in ms, at the inputs."""
    if point == '8x8/1if':
        return {'tx': (rows_tiers.solve('tx', i, rows_tiers.BUILT)[0], i.tx_stated)}
    bounds = rows_tiers.bounds_at(i)
    return {row: (w, bounds[row]) for row, (w, _) in rows_tiers.rows(root, point, rows_tiers.BUILT, i).items()}


def largest(root: Path, point: str) -> Bound | None:
    """The point's largest base on the grid, by halving: a row's W never falls as the base grows. None where the rows
    do not hold even without a base, or hold at every base of the grid."""
    i = rows_tiers.point_inputs(root, point)
    at = lambda us: held_rows(root, point, with_base(i, us))  # noqa: E731
    over = lambda found: [row for row, (w, top) in found.items() if w is None or w > top]  # noqa: E731
    low, high = 0, MOST_US // STEP_US
    below, above = at(low), at(high * STEP_US)
    if over(below) or not over(above):
        return None
    while high - low > 1:
        middle = (low + high) // 2
        found = at(middle * STEP_US)
        if over(found):
            high, above = middle, found
        else:
            low, below = middle, found
    row = over(above)[0]
    return Bound(low * STEP_US, row, below[row][0], *above[row])


def findings(root: Path, points: tuple[str, ...] = POINTS, stated: dict[str, int] | None = None) -> list[str]:
    """Each point whose stated base (or stated's, for a control) is over the largest its held rows allow, naming the
    row that binds."""
    out = []
    for point in (p for p in points if p in POINTS):
        said = (stated or {}).get(point) or rows_tiers.point_inputs(root, point).c['base']
        top = largest(root, point)
        if top is None or said > top.base_us:
            out.append(f"{point}: the polls' base is stated {said} us, over the "
                       + ('largest its held rows allow: none' if top is None else
                          f'{top.base_us} us its held rows allow, the row {top.row} binding'))
    return out


def report(root: Path, points: tuple[str, ...] = POINTS) -> list[str]:
    """Each point's stated base beside the largest its held rows allow, and the row that binds."""
    out = []
    for point in (p for p in points if p in POINTS):
        top, said = largest(root, point), rows_tiers.point_inputs(root, point).c['base']
        if top is not None:
            above = 'none' if top.above_ms is None else f'{top.above_ms:.2f}'
            out.append(f"BASE {point}: stated {said} us, at most {top.base_us} us by the held rows: the row {top.row} "
                       f'takes {top.at_ms:.2f} ms of {top.held_ms} there and {above} at {top.base_us + STEP_US} us')
    return out


#: The planted statements controls() refuses or passes, in its order.
CONTROLS = ('a base one step over the largest its held rows allow', 'a base at the largest its held rows allow',
            "the row that binds not the last queued notice at 1x1/1if and not THE TRANSMIT's at 8x8/1if",
            'a largest base at which a held row fails, or above which every one still holds')


def at_edge(root: Path, point: str, base_us: int) -> bool:
    """Whether every held row holds at the base and one fails a step above it, by the rows alone."""
    i = rows_tiers.point_inputs(root, point)
    held = [all(w is not None and w <= top for w, top in held_rows(root, point, with_base(i, us)).values())
            for us in (base_us, base_us + STEP_US)]
    return held == [True, False]


def controls(root: Path) -> list[str]:
    """Each planted statement not judged as it must be: one step over a point's largest base refused with the row that
    binds, the largest itself held; and each largest base where the rows themselves put it."""
    tops = {point: largest(root, point) for point in POINTS}
    if None in tops.values():
        return list(CONTROLS)
    over = {p: findings(root, (p,), {p: t.base_us + STEP_US}) for p, t in tops.items()}
    escaped = [] if all(f'the row {tops[p].row} binding' in ''.join(f) for p, f in over.items()) else [CONTROLS[0]]
    if any(findings(root, (p,), {p: t.base_us}) for p, t in tops.items()):
        escaped.append(CONTROLS[1])
    if {p: t.row for p, t in tops.items()} != {'1x1/1if': 'last', '8x8/1if': 'tx'}:
        escaped.append(CONTROLS[2])
    if not all(at_edge(root, p, t.base_us) for p, t in tops.items()):
        escaped.append(CONTROLS[3])
    return escaped
