# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The flip check (#665, #890): the long-window load at 8x8/2if, read at this
tree's TSN stack pin (load_grade.STATED_US, not the column graded with tsn-c-stack#32), held to the 0.80 ceiling
(#1315), compared at two digits (load_grade.over).

load_grade.py --check holds 1x1/1if for merge. 8x8/2if is held here instead, its load in CI too (--load-only, #1350):
the split placement's flip at 8x8/2if must pass it. Its load is within the ceiling at this head; the check still exits
1 there, on its rows by every source (#872). Its terms,
stated costs and rates are load_grade.py's own (load_grade.load), so the two checks read one table.

Each point's flip is held as well to decision D's tier bounds, the rows by every source (R4 at tier 1's 20 ms, R5 and
R6 at SRP's 90 ms, the first queued notice at 20 ms and the last at 125 ms), at 1x1/1if and at 8x8/2if: those bind
each point's flip, not the merge (#665). The rows are the built design's by default (rows_tiers.py, rows_tiers.BUILT:
THE TIERS as ctrl_loop.h builds them, #894), or THE DRAIN before them (rows_grade.py, `--design as-built`), kept for
comparison. The built design's rows also hold each tier-1 channel's last record of its burst (#894's ruling of
2026-11-13, item 2: AECP's with its largest legal notice at tier 1's 20 ms, ACMP's, ADP's and MAAP's at 30 ms by the
owner's decision of 2026-11-13, option A, FR_NFR.md 3.4.1)
and THE TRANSMIT's MRPDU at the MRP timer budget's bound (item 1: CTRL_LOOP_TX_BOUND_MS, 52 ms at 18 cs with the
100 Mb/s T_egress, 8 ms, the egress ruling's item 1 and #1121's rulings of 2026-12-24), by its stated notice
and with every AECP notice the largest legal one (txL, #894's slice ruling of 2026-11-13), and the check fails
when a channel the loop serves has no row (rows_tiers.unrowed, the channels read from the firmware's bindings) or
when ctrl_loop.h states THE TRANSMIT's figure under its row, or a T_egress not the bound egress_bound.py derives
from the hardware's constants at each rate (#1121), or FPGA_DESIGN.md's table of the deadlines on the wire is not the
one these rows give (wire_rows.py). The flip at 1x1/1if must pass --check --point 1x1/1if;
8x8/2if's rows by every source are reported, not held (#894, the owner's decision of 2026-11-12, owed to #872).

8x8/1if is the flip's other point (#894's shape ruling, items (a) and (b)), held by --check --point 8x8/1if to its
load, at most 0.80 (#1315), the 8x8 shape's stated costs with THE TRANSMIT's builds at its own shape
(load_grade.NEAREST), and to ctrl_loop.h's table of shapes (shape_costs.findings: its slice at most 1,600 us). Its
measured rows are the CPU budget harness's on its built image (run.py --point 8x8-1if: 0 budget misses, every row
within its bound and its join intervals in range); its rows by every source are reported, not held, owed to #872: one
line for each with its value and its bound (reported_rows), so a log shows a row that moved, and no bound of it fails
the check. Six of them stand in FPGA_DESIGN.md's table too (wire_rows.py), which fails it until it is written again.
Where a run holds no row of a point and every one of them is within its bound, that is a finding: the rows hold there,
so hold them (now_hold, #1376).
THE TRANSMIT's figure there is held all the same (tx_held): a withdrawn Talker's hold-off counts CTRL_LOOP_TX_MS
inside its two longest LeaveAll periods (srp_mbx.c, SRP_REDECLARE_CS; IEEE 802.1Q-2018 35.2.2.8; #956), so the check
fails when ctrl_loop.h states it under the point's tx row by every source, the row rows_tiers derives at 8x8/1if's own
polls, notices and builds.

The polls' base is held to the largest the held rows allow, at both one-interface points (base_bound.py, #1315).

usage: python3 -I flip_grade.py [--check] [--load-only] [--point POINT] [--design DESIGN] [--selftest]
  --check     print the 8x8/2if row at the pin and the rows by every source, and exit 1 if a load is over its ceiling
              or a row over its bound (the default)
  --load-only hold the load alone against its ceiling, at every point FLIP holds or at --point's; the rows are printed
              and not held, so CI holds the load at 8x8/2if while its rows are over their bounds (#872, #1350)
  --point     hold only that point (1x1/1if, 8x8/2if or 8x8/1if): its rows where the model has them, and its load
              where FLIP holds one
  --design    built (the default: the tier model of the built design) or as-built (rows_grade.py)
  --selftest  plant each control and exit 1 unless every one is refused
"""
from __future__ import annotations

import argparse
import contextlib
import io
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import base_bound  # noqa: E402
import load_grade  # noqa: E402
import rows_grade  # noqa: E402
import egress_bound  # noqa: E402
import paced_rows  # noqa: E402
import rows_tiers  # noqa: E402
import queued_bound  # noqa: E402
import shape_costs  # noqa: E402
import wire_rows  # noqa: E402

ROOT = load_grade.ROOT
#: The points whose load the flip check holds, and each one's ceiling (#1315).
FLIP = {'8x8/2if': 0.80, '8x8/1if': 0.80}
#: The ceilings the flip check is ruled to hold (a control refuses FLIP at any other); the control's name is built from
#: them, so controls() and CONTROLS name it alike.
RULED_FLIP = {'8x8/2if': 0.80, '8x8/1if': 0.80}
CEILINGS_CONTROL = (f"the flip ceilings not {RULED_FLIP['8x8/2if']:.2f} at 8x8/2if and {RULED_FLIP['8x8/1if']:.2f} "
                    "at 8x8/1if")
#: The point whose load is only reported, and the load its compute is worked out for (#872).
COMPUTE = ('32x32/2if', 0.70)
COMPUTE_CONTROL = f'the reported compute of {COMPUTE[0]} not for a load of {COMPUTE[1]:.2f}'
#: The points the flip check names: the rows' (rows_grade.POINTS) and 8x8/1if, whose rows by every source are reported
#: apart, owed to #872 (REPORTED), and whose measured rows the CPU budget harness holds.
POINTS = (*rows_grade.POINTS, '8x8/1if')
REPORTED = ('8x8/1if',)
#: The understated figures planted at a reported point, each refused by name (TX_HELD_CONTROLS): well under the row
#: (60 ms), under it by more than a millisecond (69 ms), and a millisecond under the head's figure (76 ms).
TX_UNDER_MS = (60, 69, 76)
TX_HELD_CONTROLS = tuple(f"8x8/1if's CTRL_LOOP_TX_MS planted at {ms} ms, under its tx row" for ms in TX_UNDER_MS)
#: The control that --check itself reports tx_held's refusal (check_held_control): main run as the CLI runs it.
CHECK_HELD_CONTROL = "--check --point 8x8/1if with 8x8/1if's CTRL_LOOP_TX_MS planted at 70 ms"
#: The control that --check itself holds the load at each held point (check_load_control).
CHECK_LOAD_CONTROLS = tuple(f'--check --point {point} with a cost raised over the ceiling' for point in FLIP)
#: The controls of --load-only (load_only_controls), at each held point: a load over its ceiling is refused, and the
#: rows' findings do not count.
LOAD_ONLY_CONTROLS = tuple(f'--load-only at {point}: {what}' for point in FLIP
                           for what in ('a load over the ceiling', 'a row over its bound counted'))
#: The runs that hold no row of a point and must say so (reported_controls), each its options and its point.
UNHELD = (*(('--load-only', point) for point in FLIP), *(('--check', point) for point in REPORTED))
REPORTED_CONTROLS = tuple(f'{option} --point {point} silent on the rows it does not hold' for option, point in UNHELD)
#: The controls of now_hold (now_hold_controls), at the same runs with every bound at 2,000 ms: each one's bounds left
#: at another value and its row without a window. Every row within its bound must fail the run, and one row that is not,
#: whichever it is, must not.
NOW_HOLD_CASES = {
    'silent when every row it does not hold is within its bound': ({}, None),
    'refused with one row still over its bound': ({'R4L': 0}, None),
    "refused with a row over its bound that the design page's table does not show": ({'ADP': 0}, None),
    'refused with a row that has no window under 2,000 ms': ({}, 'last')}
NOW_HOLD_CONTROLS = tuple(f'{option} --point {point}: {what}' for option, point in UNHELD for what in NOW_HOLD_CASES)
#: The column it reads: the stated costs at this tree's pin.
COLUMN = load_grade.STATED_US
#: The designs the rows are held by: the built design's tier model first, the default; THE DRAIN before the tiers.
DESIGNS = ('built', 'as-built')


def tx_held(root: Path, points: tuple[str, ...], texts: dict[str, str] | None = None) -> list[str]:
    """At each reported point, the ways ctrl_loop.h's statement of THE TRANSMIT's MRPDU is not the model's
    (rows_tiers.tx_statements): its figure under the point's tx row by every source rounded up, or its bound not the
    timer budget's. The point's other rows stay reported (#872); this one is held, the hold-off adding it."""
    return rows_tiers.tx_statements(root, tuple(p for p in points if p in REPORTED), texts)


def tx_held_controls(root: Path) -> list[str]:
    """Each understated figure planted at 8x8/1if (TX_UNDER_MS) that tx_held does not refuse by its figure."""
    loop = 'sw/firmware/ctrl/loop/ctrl_loop.h'
    text = (root / loop).read_text()
    at = shape_costs.of_point('8x8/1if', root)
    escaped = []
    for ms, name in zip(TX_UNDER_MS, TX_HELD_CONTROLS):
        under = {loop: shape_costs.planted_at(text, at, shape_costs.TX, ms)}
        found = tx_held(root, ('8x8/1if',), under)
        if not any(f.startswith(f'8x8/1if: CTRL_LOOP_TX_MS states {ms} ms') for f in found):
            escaped.append(name)
    return escaped


def check_held_control(root: Path) -> list[str]:
    """CHECK_HELD_CONTROL, if it escapes: main as `--check --point 8x8/1if` runs it on ROOT, 8x8/1if's figure planted at
    70 ms (under its tx row) in the text tx_held reads and nowhere else, must exit 1 naming the figure. So the refusal
    is --check's own, and it is one only while main's findings call tx_held."""
    loop = 'sw/firmware/ctrl/loop/ctrl_loop.h'
    planted = {loop: shape_costs.planted_at((root / loop).read_text(), shape_costs.of_point('8x8/1if', root),
                                            shape_costs.TX, 70)}
    held, out = tx_held, io.StringIO()
    with patch.object(sys.modules[__name__], 'tx_held', lambda r, p, texts=None: held(r, p, texts or planted)), \
            patch.object(sys, 'argv', [__file__, '--check', '--point', '8x8/1if']), contextlib.redirect_stdout(out):
        rc = main()
    return [] if rc and 'OVER 8x8/1if: CTRL_LOOP_TX_MS states 70 ms' in out.getvalue() else [CHECK_HELD_CONTROL]


def said(option: str, point: str, **planted: object) -> tuple[int, list[str]]:
    """main's status and output lines as `OPTION --point POINT` runs it, with these names of this file planted."""
    out = io.StringIO()
    with patch.multiple(sys.modules[__name__], **planted) if planted else contextlib.nullcontext(), \
            patch.object(sys, 'argv', [__file__, option, '--point', point]), contextlib.redirect_stdout(out):
        rc = main()
    return rc, out.getvalue().splitlines()


def dear(point: str) -> dict:
    """COLUMN with the ACMP record at 100,000 us in the table this point is charged."""
    table = load_grade.NEAREST.get(point, point)
    return {**COLUMN, table: {**COLUMN[table], 'record.acmp': 100_000}}


def check_load_controls() -> list[str]:
    """CHECK_LOAD_CONTROLS that escape: with the ACMP record dear, --check at each held point must exit 1 naming that
    load. So the refusal is --check's own, and it is one only while main's findings hold the load."""
    escaped = []
    for point, name in zip(FLIP, CHECK_LOAD_CONTROLS):
        rc, lines = said('--check', point, COLUMN=dear(point))
        if rc != 1 or not any(line.startswith(f'OVER {point}: the load') for line in lines):
            escaped.append(name)
    return escaped


def load_only_controls() -> list[str]:
    """LOAD_ONLY_CONTROLS that escape: with the ACMP record dear, --load-only at each held point must exit 1 naming that
    load alone, and with a row's finding planted and the table as it is it must exit 0."""
    escaped = []
    for point in FLIP:
        rc, lines = said('--load-only', point, COLUMN=dear(point))
        over = [line for line in lines if line.startswith('OVER')]
        if rc != 1 or len(over) != 1 or not over[0].startswith(f'OVER {point}: the load'):
            escaped.append(f'--load-only at {point}: a load over the ceiling')
        rc, lines = said('--load-only', point, row_findings=lambda *_: ['a planted row'])
        if rc or any(line.startswith('OVER') for line in lines):
            escaped.append(f'--load-only at {point}: a row over its bound counted')
    return escaped


def reported_controls(root: Path) -> list[str]:
    """REPORTED_CONTROLS that escape: each run of UNHELD must print how many of the point's rows are over their bounds,
    as many as the model's findings name, and then every row with its W."""
    escaped = []
    for (option, point), name in zip(UNHELD, REPORTED_CONTROLS):
        held = rows_tiers.rows(root, point, rows_tiers.BUILT)
        over = len(rows_tiers.findings(root, rows_tiers.BUILT, (point,)))
        want = [f'REPORTED {point}: {over} of {len(held)} rows'] + [
            f'REPORTED {point} {row}: ' + ('none' if w is None else f'{w:.2f} ms') for row, (w, _) in held.items()]
        got = [line for line in said(option, point)[1] if line.startswith('REPORTED')]
        if len(got) != len(want) or not all(line.startswith(start) for line, start in zip(got, want)):
            escaped.append(name)
    return escaped


def now_hold_controls() -> list[str]:
    """NOW_HOLD_CONTROLS that escape: with every bound of the rows planted at 2,000 ms each run of UNHELD must exit 1
    naming its point's rows, and with one row's bound at 0 ms, or one row without a window, it must not name them."""
    escaped = []
    bounds_at, rows = rows_tiers.bounds_at, rows_tiers.rows
    for option, point in UNHELD:
        for what, (tight, windowless) in NOW_HOLD_CASES.items():
            with patch.object(rows_tiers, 'bounds_at', lambda i, tight=tight: {
                    **dict.fromkeys(bounds_at(i), 2_000), **tight}), \
                    patch.object(rows_tiers, 'rows', lambda *given, none=windowless: {
                        row: (None if row == none else w, terms) for row, (w, terms) in rows(*given).items()}):
                rc, lines = said(option, point)
            named = any(line.startswith(f'OVER {point}: every row by every source') for line in lines)
            if named == bool(tight or windowless) or (named and rc != 1):
                escaped.append(f'{option} --point {point}: {what}')
    return escaped


def row_findings(root: Path, points: tuple[str, ...], design: str = DESIGNS[0]) -> list[str]:
    """Each row over its bound by every source at each point, by the design's model."""
    if design == 'as-built':
        return rows_grade.findings(root, points)
    return rows_tiers.findings(root, rows_tiers.BUILT, points) + rows_tiers.unrowed(root, rows_tiers.BUILT, points) + \
        rows_tiers.tx_statements(root, points) + paced_rows.count_findings() + \
        (queued_bound.statements(root) if queued_bound.POINT in points else []) + egress_bound.statements(root)


def row_report(root: Path, points: tuple[str, ...], design: str = DESIGNS[0]) -> list[str]:
    """Each row at each point by the design's model, with its largest terms."""
    if design == 'as-built':
        return rows_grade.report(root, points)
    return rows_tiers.report(root, rows_tiers.BUILT, points)


def unheld_rows(root: Path, point: str) -> dict[str, tuple[float | None, float, bool]]:
    """The rows by every source of a point whose rows are not held: each one's W, its bound and whether it is over."""
    i = rows_tiers.point_inputs(root, point)
    bounds, held = rows_tiers.bounds_at(i), rows_tiers.rows(root, point, rows_tiers.BUILT, i)
    return {row: (w, bounds[row], w is None or w > bounds[row]) for row, (w, _) in held.items()}


def now_hold(point: str, held: dict[str, tuple[float | None, float, bool]]) -> list[str]:
    """The finding that the rows of a point are not held although every one of them is within its bound (#1376)."""
    if any(over for _, _, over in held.values()):
        return []
    return [f'{point}: every row by every source is within its bound here and none is held: hold them (--check, and '
            'the point out of flip_grade.REPORTED)']


def reported_rows(point: str, held: dict[str, tuple[float | None, float, bool]]) -> list[str]:
    """The rows by every source of a point whose rows are not held: how many are over their bounds, then each one's W
    and bound."""
    over = [row for row, (_, _, late) in held.items() if late]
    return [f'REPORTED {point}: {len(over)} of {len(held)} rows by every source are over their bounds; none is held '
            'to its bound here, owed to #872'] + [
        f'REPORTED {point} {row}: {"none under 2,000" if w is None else f"{w:.2f}"} ms, bound {bound} ms'
        + (', over' if late else '') for row, (w, bound, late) in held.items()]


def findings(root: Path, table: dict | None = None, ceiling: dict | None = None) -> list[str]:
    """Each held point whose load at the pin is over its ceiling, whose table lacks a cost the load needs, or whose
    load counts a term without a source."""
    out = []
    for point, top in (ceiling or FLIP).items():
        try:
            terms = load_grade.load(root, point, table or COLUMN)
        except KeyError as missing:
            out.append(f'{point}: no stated cost {missing}')
            continue
        out += [f'{point}: the term {term} has no source in the term list' for term in load_grade.unsourced(terms)]
        total = sum(terms.values())
        if load_grade.over(total, top):
            out.append(f'{point}: the load {total:.3f} at the pin is over the flip ceiling {top:.2f}')
    return out


def report(root: Path, points: tuple[str, ...] = rows_grade.POINTS) -> list[str]:
    """The held point's row at the pin: its load, its ceiling, the compute its load needs for it, its terms."""
    lines = ['| Point | Load at the pin | Flip ceiling | Compute for the ceiling | Terms by share (at the pin) |',
             '|---|---:|---:|---:|---|']
    for point, top in FLIP.items():
        if point not in points:
            continue
        terms = load_grade.load(root, point, COLUMN)
        total = sum(terms.values())
        ranked = ', '.join(f'{t} {v:.3f}' for t, v in sorted(terms.items(), key=lambda t: -t[1]))
        lines.append(f'| {point} | {total:.3f} | {top:.2f} | {max(1.0, total / top):.2f}x | {ranked} |')
    return lines


def controls(root: Path) -> list[str]:
    """Each planted defect the flip check must refuse: the planted names that escaped."""
    escaped = []
    point = next(iter(FLIP))
    total = sum(load_grade.load(root, point, COLUMN).values())
    # an over-ceiling row: the row's own load against a ceiling a hundredth under it, and over it, at each held point
    for held, suffix in ((point, ''), *((p, f' at {p}') for p in FLIP if p != point)):
        own = sum(load_grade.load(root, held, COLUMN).values())
        if not any(f'{held}: the load' in f for f in findings(root, COLUMN, {held: own - 0.01})):
            escaped.append(f'an over-ceiling row{suffix}')
        if any(f'{held}: the load' in f for f in findings(root, COLUMN, {held: own + 0.01})):
            escaped.append(f'a row within its ceiling{suffix}')
    # a raised cost: the load passes the ceiling
    raised = {p: dict(v) for p, v in COLUMN.items()}
    raised[point]['record.acmp'] = 100_000
    if not any(f'{point}: the load' in f for f in findings(root, raised, {point: 10.0})):
        escaped.append('a cost raised over the ceiling')
    # a cost the load needs, missing
    dropped = {p: dict(v) for p, v in COLUMN.items()}
    dropped[point].pop('event.ACMP')
    if not any("no stated cost 'event.ACMP'" in f for f in findings(root, dropped, {point: 10.0})):
        escaped.append('a stated cost missing')
    # the held points' ceilings (#1315), read at the pin (#665, #890: item 6), never on the graded column
    if FLIP != RULED_FLIP:
        escaped.append(CEILINGS_CONTROL)
    reported = [line for line in load_grade.report(root) if line.startswith(f'| {COMPUTE[0]} |')]
    need = sum(load_grade.load(root, COMPUTE[0]).values()) / COMPUTE[1]
    if len(reported) != 1 or f'| {need:.2f}x |' not in reported[0]:
        escaped.append(COMPUTE_CONTROL)
    if COLUMN is not load_grade.STATED_US:
        escaped.append('the graded column read, not the pin')
    # ctrl_loop.h's table of shapes, which the flip check holds at every point (#894's shape ruling,
    # item (b): the slice at most 1,600 us, a shape not listed failing the build)
    escaped += [f'the table of shapes: {name}' for name in shape_costs.controls(root)]
    return escaped + wire_rows.controls(root) + base_bound.controls(root) + tx_held_controls(root) + \
        check_held_control(root) + check_load_controls() + load_only_controls() + reported_controls(root) + \
        now_hold_controls() + \
        row_controls(root) + built_controls(root)


def built_controls(root: Path) -> list[str]:
    """Each planted defect of the built design's rows the flip check must refuse: each row's bound a hundredth under its
    W and over it, each source left out, which must shorten W, the model breaking its own rules, and the default design
    not the built one."""
    escaped = []
    model = rows_tiers.BUILT
    for point in rows_grade.POINTS:
        i = rows_tiers.point_inputs(root, point)
        for row, (w, terms) in rows_tiers.rows(root, point, model, i).items():
            name = f'{point} {row}:'
            under = dict(rows_tiers.bounds_at(i), **{row: (w or 2000) - 0.01})
            over = dict(rows_tiers.bounds_at(i), **{row: (w or 2000) + 0.01})
            if not any(f.startswith(name) for f in rows_tiers.findings(root, model, (point,), under)):
                escaped.append(f'built {point} {row} over its bound')
            if w is not None and any(f.startswith(name) for f in rows_tiers.findings(root, model, (point,), over)):
                escaped.append(f'built {point} {row} within its bound')
            for term in (k for k, v in terms.items() if v > 0 and w is not None):
                if not rows_tiers.solve(row, i, model, dropped=term)[0] < w:
                    escaped.append(f'built {point} {row}: the source {term} not counted')
    if rows_tiers.broken(root, model):
        escaped.append('the built design breaks its own rules')
    if DESIGNS[0] != 'built':
        escaped.append('the flip check not held by the built design')
    return escaped + channel_controls(root)


#: The channel rows' and THE TRANSMIT's planted defects, in channel_controls' order.
CHANNEL_CONTROLS = ('a channel the loop serves without its rows', "THE TRANSMIT's stated figure under its row",
                    "a channel row's or THE TRANSMIT's bound not the ruling's",
                    "the owed-notice slot under the largest legal notice")


def channel_controls(root: Path) -> list[str]:
    """Each planted defect of the rows the ruling of 2026-11-13 adds that the flip check must refuse: a served
    channel's rows dropped, ctrl_loop.h stating THE TRANSMIT's figure under its row, the added bounds moved, and
    aecp.h's slot under the largest legal notice, which R4L's notices must then wait in the response buffer for."""
    from unittest import mock
    escaped = []
    one = ('1x1/1if',)
    with mock.patch.dict(rows_tiers.CHANNEL_ROWS, {'acmp': ()}):
        if not any('the channel acmp the loop serves has no row' in f for f in row_findings(root, one)):
            escaped.append(CHANNEL_CONTROLS[0])
    loop = 'sw/firmware/ctrl/loop/ctrl_loop.h'
    text = (root / loop).read_text()
    table = shape_costs.listed(text)
    held = []
    # each point's figure, stated for its shape (THE SHAPES), planted one under its row's alone and refused at its own
    # point (8x8/2if's rows are reported, so its flip check exits 1 by design and only this control holds its statement)
    # (one under the row rounded up to the ms, shape_costs.one_under, not under the statement, which may stand over it)
    for point in ('1x1/1if', '8x8/2if'):
        at = shape_costs.of_point(point, root)
        row = rows_tiers.solve('tx', rows_tiers.point_inputs(root, point), rows_tiers.BUILT)[0]
        said = shape_costs.one_under(table[at][shape_costs.TX], row)
        under = {loop: shape_costs.planted_at(text, at, shape_costs.TX, said)}
        with mock.patch.object(rows_tiers, 'tx_statements', lambda r, p, texts=None, f=rows_tiers.tx_statements,
                               u=under: f(r, p, u)):
            held.append(any(f'CTRL_LOOP_TX_MS states {said} ms' in f for f in row_findings(root, (point,))))
    if not all(held):
        escaped.append(CHANNEL_CONTROLS[1])
    # THE TRANSMIT's: Table 4.3's 240 ms less the armed join time, 18 cs, and T_egress; R4L's paced: 9.3.2.6's 240 ms
    # less T_ingress and T_egress, each the record's own (#894's egress ruling of 2026-11-13, item 1; #1121)
    if rows_tiers.CHANNEL_BOUNDS != {'R4L': 20, 'ACMP': 30, 'ADP': 30, 'MAAP': 30} or rows_tiers.TX_BUDGET_MS != 52 or \
            paced_rows.PACED_BOUNDS != {'R4L': 221}:
        escaped.append(CHANNEL_CONTROLS[2])
    aecp = 'sw/firmware/ctrl/aecp/aecp.h'
    text, slot = (root / aecp).read_text(), '#define AECP_OWED_BYTES 552u'
    narrow = {aecp: text.replace(slot, '#define AECP_OWED_BYTES 548u')}

    def unpaced(texts: dict[str, str] | None) -> float:
        """R4L at 1x1/1if with no pace, its notices waiting where the slot puts them (THE PACE makes R4L's burst one
        command at a time, which no slot slows)."""
        i = rows_tiers.point_inputs(root, '1x1/1if', texts)._replace(pace_ms=0)
        return rows_tiers.solve('R4L', i, rows_tiers.BUILT)[0] or 2000.0
    if text.count(slot) != 1 or not unpaced(narrow) > unpaced(None):
        escaped.append(CHANNEL_CONTROLS[3])
    return escaped


def built_control_names(root: Path) -> tuple[str, ...]:
    """The built design's controls built_controls() plants, in its order."""
    names = []
    for point in rows_grade.POINTS:
        for row, (w, terms) in rows_tiers.rows(root, point, rows_tiers.BUILT).items():
            names.append(f'built {point} {row} over its bound')
            if w is not None:
                names.append(f'built {point} {row} within its bound')
                names += [f'built {point} {row}: the source {term} not counted' for term, v in terms.items() if v > 0]
    return (*names, 'the built design breaks its own rules', 'the flip check not held by the built design',
            *CHANNEL_CONTROLS)


def row_controls(root: Path) -> list[str]:
    """Each planted defect of the rows by every source the flip check must refuse: the planted names that escaped."""
    escaped = []
    for point in rows_grade.POINTS:
        inputs = rows_grade.point_inputs(root, point)
        held = rows_grade.rows(root, point, inputs=inputs)
        for row, (w, _) in held.items():
            # the row's own W against a bound a hundredth of a millisecond under it, and over it
            under = dict(rows_grade.BOUNDS, **{row: (w or 2000) - 0.01})
            over = dict(rows_grade.BOUNDS, **{row: (w or 2000) + 0.01})
            name = f'{point} {row}:'
            if not any(f.startswith(name) for f in rows_grade.findings(root, (point,), bounds=under)):
                escaped.append(f'{point} {row} over its bound')
            if w is not None and any(f.startswith(name) for f in rows_grade.findings(root, (point,), bounds=over)):
                escaped.append(f'{point} {row} within its bound')
        # each source the method counts lengthens a row's window: one left out must shorten it
        for row in rows_grade.SOLVED:
            w, terms = held[row]
            for term in (k for k, v in terms.items() if v > 0):
                if w is not None and not rows_grade.rows(root, point, dropped=term, inputs=inputs)[row][0] < w:
                    escaped.append(f'{point} {row}: the source {term} not counted')
    # a stated cost raised: the rows read the pin's column, so an SRP record's cost raised there lengthens R5
    raised = {p: dict(v) for p, v in load_grade.STATED_US.items()}
    raised['1x1/1if']['record.srp'] *= 4
    if not rows_grade.rows(root, '1x1/1if', raised)['R5'][0] > rows_grade.rows(root, '1x1/1if')['R5'][0]:
        escaped.append('a stated cost not read')
    # the rows read this tree's pin, as the flip's load does, never the column graded with tsn-c-stack#32
    pin = load_grade.stated(root, '8x8/2if', load_grade.STATED_US)
    if any(rows_grade.costs(root, '8x8/2if')[k] != pin[k] for k in pin):
        escaped.append('the rows read on the column graded with tsn-c-stack#32')
    # the queued notices are the tree's stated bounds: a statement past its bound is refused
    path = shape_costs.HEADER
    text = (root / path).read_text()
    planted = {path: shape_costs.planted_at(text, shape_costs.of_point('1x1/1if', root), shape_costs.QUEUED, 1250)}
    if not any(f.startswith('1x1/1if last:') for f in rows_grade.findings(root, ('1x1/1if',), texts=planted)):
        escaped.append('the last queued notice past its bound')
    escaped += queued_bound.controls(root)
    # T_egress at each rate is the bound the hardware's constants give (#1121): refused for a trunk without the
    # frame FIFO or the MAC's gate, for a shorter least record and with any one of its terms left out
    escaped += egress_bound.controls(root)
    # every source the method's docstring names is counted in every solved row, and every term it counts has one
    if rows_grade.unsourced(root):
        escaped.append('a source the rows do not count')
    # the tier bounds themselves (#665, decision D)
    if rows_grade.BOUNDS != {'R4': 20, 'R5': 90, 'R6': 90, 'first': 20, 'last': 125} or \
            rows_grade.POINTS != ('1x1/1if', '8x8/2if'):
        escaped.append('the tier bounds or the points not decision D\'s')
    return escaped + rule_controls(root)


def planted_rule(name: str, value: object) -> object:
    """Set rows_grade's `name` to a planted `value`, returning what it was."""
    held = getattr(rows_grade, name)
    setattr(rows_grade, name, value)
    return held


def rule_controls(root: Path) -> list[str]:
    """Each earlier or wrong arrival rule planted in the rows, which the check must refuse by name and which must move
    1x1/1if's R4 the way the defect does: the planted names that escaped."""
    escaped = []
    # the head's own rows hold every rule: no rule finding at this tree
    if rows_grade.rule_findings(root):
        escaped.append('the arrival rules not held at this head')
    held = rows_grade.rows(root, '1x1/1if')['R4'][0]
    burst = rows_grade.contract(root)[0]['aecp'][0]
    # the earlier rules (#665): a retained record retried once a pass, and SRP's arrivals counted over the window
    # less AECP's whole burst; the first lengthens R4, the second shortens it; and SRP's arrivals counted over the
    # window less two records of AECP, an error of one record, which moves no row at this head (None) and which only a
    # window off SRP's refill grid sees (rows_grade.rule_windows)
    for name, attr, value, longer, words in (
            ('the retained retry counted once a pass', 'retained_retries', lambda w, passes, tick: passes, True,
             "retained retries in"),
            ("SRP's arrivals cut by AECP's whole burst", 'srp_window',
             lambda w, inputs: max(0.0, w - burst * inputs.c['record.aecp'] / 1000), False, 'SRP records ahead'),
            ("SRP's arrivals cut by two records of AECP", 'srp_window',
             lambda w, inputs: max(0.0, w - 2 * inputs.c['record.aecp'] / 1000), None, 'SRP records ahead')):
        saved = planted_rule(attr, value)
        try:
            w = rows_grade.rows(root, '1x1/1if')['R4'][0]
            refused = any(words in f for f in rows_grade.rule_findings(root, ('1x1/1if',)))
        finally:
            planted_rule(attr, saved)
        moved = longer is None or (w is not None and held is not None and (w > held if longer else w < held))
        if not refused or not moved:
            escaped.append(name)
    # ACMP's declined offers counted once a send (#908): the rule is two a send and one, which the rows count
    saved = planted_rule('acmp_items', lambda sends, c: {'item.acmp': sends * c['item.acmp'],
                                                         'item.acmp_declined': (sends + 1) * c['item.acmp_declined']})
    try:
        refused = any('declined ACMP offers at' in f for f in rows_grade.rule_findings(root, ('1x1/1if',)))
    finally:
        planted_rule('acmp_items', saved)
    if not refused:
        escaped.append("ACMP's declined offers counted once a send")
    # a retained record's retry counted in SRP's own rows, which are solved with no record refused for storage
    saved = planted_rule('RETAINED_ROWS', ('R4', 'R5', 'R6'))
    try:
        refused = any('retry counted in an SRP row' in f for f in rows_grade.rule_findings(root, ('1x1/1if',)))
    finally:
        planted_rule('RETAINED_ROWS', saved)
    if not refused:
        escaped.append('a retained retry in an SRP row')
    # the tree's retry rule itself: a poll that retries every pass a change allows states no centisecond's rule
    path = load_grade.RETRY_RULE["a centisecond's retry"][0]
    text = (root / path).read_text()
    old = '                m->retry_spent = true;\n'
    if text.count(old) != 1 or not any("rule not the tree's" in f for f in rows_grade.rule_findings(
            root, ('1x1/1if',), texts={path: text.replace(old, '')})):
        escaped.append('a retry rule the tree does not state')
    # an event type of the contract neither counted nor excluded: one dropped from the excluded list
    saved = planted_rule('EXCLUDED', rows_grade.EXCLUDED[1:])
    try:
        refused = any('neither counted nor excluded' in f for f in rows_grade.rule_findings(root, ('1x1/1if',)))
    finally:
        planted_rule('EXCLUDED', saved)
    if not refused:
        escaped.append('a datapath event neither counted nor excluded')
    return escaped


#: The planted defects controls() plants, in its order: the load's, then the rows'.
CONTROLS = ('an over-ceiling row', 'a row within its ceiling', 'a cost raised over the ceiling',
            'a stated cost missing', CEILINGS_CONTROL, COMPUTE_CONTROL,
            'the graded column read, not the pin', 'an over-ceiling row at 8x8/1if',
            'a row within its ceiling at 8x8/1if', *(f'the table of shapes: {name}' for name in shape_costs.CONTROLS),
            *wire_rows.CONTROLS, *base_bound.CONTROLS, *TX_HELD_CONTROLS, CHECK_HELD_CONTROL, *CHECK_LOAD_CONTROLS,
            *LOAD_ONLY_CONTROLS, *REPORTED_CONTROLS, *NOW_HOLD_CONTROLS)


def row_control_names(root: Path) -> tuple[str, ...]:
    """The rows' controls row_controls() plants, in its order."""
    names = []
    for point in rows_grade.POINTS:
        held = rows_grade.rows(root, point)
        for row, (w, _) in held.items():
            names.append(f'{point} {row} over its bound')
            if w is not None:
                names.append(f'{point} {row} within its bound')
        for row in rows_grade.SOLVED:
            w, terms = held[row]
            names += [f'{point} {row}: the source {term} not counted' for term, v in terms.items()
                      if v > 0 and w is not None]
    return (*names, 'a stated cost not read', 'the rows read on the column graded with tsn-c-stack#32',
            'the last queued notice past its bound', *egress_bound.CONTROLS,
            'a source the rows do not count', "the tier bounds or the points not decision D's", *RULE_CONTROLS)


#: The arrival rules' controls rule_controls() plants, in its order.
RULE_CONTROLS = ('the arrival rules not held at this head', 'the retained retry counted once a pass',
                 "SRP's arrivals cut by AECP's whole burst", "SRP's arrivals cut by two records of AECP",
                 "ACMP's declined offers counted once a send", 'a retained retry in an SRP row',
                 'a retry rule the tree does not state',
                 'a datapath event neither counted nor excluded')


def flip_checks() -> list[tuple[str, bool, str]]:
    """The harness self-test's checks of the flip check: every planted defect refused."""
    escaped = controls(ROOT)
    names = (*CONTROLS, *row_control_names(ROOT), *built_control_names(ROOT))
    unnamed = [name for name in escaped if name not in names]
    return [(f'the flip check refuses {name}', name not in escaped, 'escaped' if name in escaped else 'refused')
            for name in names] + [('the flip check names every escape it returns', not unnamed, str(unnamed))]


def main() -> int:
    """Print the 8x8/2if row at the pin and refuse it over its ceiling, or plant each control and refuse an escape."""
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--load-only', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--point', choices=POINTS)
    ap.add_argument('--design', choices=DESIGNS, default=DESIGNS[0])
    args = ap.parse_args()
    points = (args.point,) if args.point else POINTS
    if args.load_only and (args.check or args.selftest or not set(points) & set(FLIP)):
        ap.error(f"--load-only stands alone, at a point whose load is held here: {', '.join(FLIP)}")
    rowed = tuple(p for p in points if p not in REPORTED)
    rc = 0
    if args.selftest:
        escaped = controls(ROOT)
        for name in escaped:
            print(f'ESCAPED {name}')
        total = len(CONTROLS) + len(row_control_names(ROOT)) + len(built_control_names(ROOT))
        print(f'flip check: {total - len(escaped)} of {total} planted controls refused')
        rc |= bool(escaped)
    load = {p: c for p, c in FLIP.items() if p in points}
    unheld = {p: unheld_rows(ROOT, p) for p in (load if args.load_only else points)
              if args.load_only or (p in REPORTED and (args.check or not args.selftest))}
    hold = [line for p, held in unheld.items() for line in now_hold(p, held)]
    if args.load_only:
        found = findings(ROOT, COLUMN, load) + hold
        print('\n'.join([*report(ROOT, points), *(line for p in load for line in reported_rows(p, unheld[p])),
                         *(f'OVER {line}' for line in found)]))
        print('RESULT: FAIL' if found else 'RESULT: PASS')
        return int(bool(found))
    if args.check or not args.selftest:
        rows = row_report(ROOT, rowed, args.design) if rowed else []
        print('\n'.join((report(ROOT, points) + [''] if load else []) + rows + [''] + shape_costs.report(ROOT)))
        for point in (p for p in points if p in REPORTED):
            print('\n'.join(reported_rows(point, unheld[point])))
            print(f"{point}'s measured rows are the CPU budget harness's on its built image (run.py --point 8x8-1if)")
            i = rows_tiers.point_inputs(ROOT, point)
            w = rows_tiers.solve('tx', i, rows_tiers.BUILT)[0]
            print(f'HELD {point}: THE TRANSMIT\'s figure CTRL_LOOP_TX_MS {i.tx_stated} ms against its tx row by every '
                  f'source {"none" if w is None else f"{w:.2f}"} ms (tx_held; the hold-off counts the figure)')
        found = (findings(ROOT, ceiling=load) if load else []) + row_findings(ROOT, rowed, args.design) + \
            rows_grade.rule_findings(ROOT, rowed) + tx_held(ROOT, points) + shape_costs.findings(ROOT) + \
            wire_rows.findings(ROOT) + base_bound.findings(ROOT, points) + hold
        print('\n'.join(base_bound.report(ROOT, points)))
        for line in found:
            print('OVER', line)
        print('RESULT: FAIL' if found else 'RESULT: PASS')
        rc |= bool(found)
    return rc


if __name__ == '__main__':
    sys.exit(main())
