# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""FPGA_DESIGN.md's table of the control records' deadlines on the wire (#1121): at each port rate a deadline less
T_ingress, the bound at the commit and T_egress, and at each shape the row by every source that stands behind that
bound. Every figure is the tree's: the bounds and the rows the tier model's (rows_tiers.py), T_ingress and T_egress
ctrl_loop.h's, a held record's T_ingress the mailbox contract's refill. A pass is guaranteed at 1x1/1if alone, whose
rows the flip check holds. The 8x8 rows are reported and not held (#872), and a shape ctrl_loop.h lists that no point
of the model builds is named as not proved.

usage: python3 -I wire_rows.py [--write | --selftest]
  (none)      exit 1 unless the page's table is the one the tree gives, every guaranteed row is within its bound and
              every deadline's sum on the wire is within its limit at each rate
  --write     write the page's table
  --selftest  plant each control and exit 1 unless every one is refused"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import NamedTuple
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paced_rows  # noqa: E402
import rows_tiers  # noqa: E402
import scenario  # noqa: E402
import shape_costs  # noqa: E402
from tier1_rows import RATES_MBPS, allowance, egress_at, join_cs  # noqa: E402

PAGE = 'docs/fpga/FPGA_DESIGN.md'
START, END = '<!-- wire-rows:start -->\n', '\n<!-- wire-rows:end -->'
LOOP = 'sw/firmware/ctrl/loop/ctrl_loop.h'
#: The point whose rows by every source the flip check holds, so that its passes are guaranteed.
HELD = '1x1/1if'


class Deadline(NamedTuple):
    """A deadline: its name and source, its ms, the model's rows behind it, and the channel its command arrives on,
    None for an MRPDU, which its own join timer releases."""

    name: str
    limit: str
    ms: int
    rows: tuple[str, ...]
    channel: str | None


DEADLINES = (
    Deadline('ACMP command to response', '200 ms (Milan v1.2 5.5.2.3, Table 5.26)', 200, ('ACMP',), 'acmp'),
    Deadline('AECP command to response, ordinary rows',
             '240 ms; 250 ms at the controller adds 10 ms (IEEE 1722.1-2021 9.3.2.6)', 240, ('R4', 'first'), 'aecp'),
    Deadline('AECP paced edit to response (R4L)', 'the same 240 ms', 240, ('R4L',), None),
    Deadline('MRPDU of a join timer, split placement',
             'a requested transmit opportunity within JoinTime, at most 240 ms (Milan v1.2 Table 4.3, IEEE 802.1Q-2018 '
             "10.7.11); its last octet on the line by then is this project's rule", 240, ('tx', 'txL'), None),
)


def unproved(root: Path, texts: dict[str, str] | None = None) -> list[str]:
    """The shapes ctrl_loop.h lists that no point of the model builds, named as the points are."""
    points = {shape_costs.of_point(p, root): p for p in shape_costs.BUILT}
    streams = {(s.sources, s.sinks): p.split('/')[0] for s, p in points.items()}
    return [f'{streams.get((s.sources, s.sinks), f"{s.sources} by {s.sinks} streams")}/{s.interfaces}if'
            for s in shape_costs.listed(shape_costs.text_of(root, texts)) if s not in points]


def solved(root: Path, texts: dict[str, str] | None = None) -> dict[str, dict[str, tuple[float | None, float]]]:
    """Each point's rows behind DEADLINES: W in ms by every source, and its bound."""
    out = {}
    for point in shape_costs.BUILT:
        i = rows_tiers.point_inputs(root, point, texts)
        rows, bounds = rows_tiers.rows(root, point, rows_tiers.BUILT, i), rows_tiers.bounds_at(i)
        out[point] = {row: (rows[row][0], bounds[row]) for d in DEADLINES for row in d.rows}
    return out


def terms(d: Deadline, loop: str, bound: int, mbps: int) -> tuple[int, int, int]:
    """A deadline's terms on the wire at a rate, in ms: the join time or T_ingress with a token, the bound at the commit
    and T_egress."""
    tx = 'tx' in d.rows
    return (10 * join_cs(loop) if tx else allowance(loop, 'CTRL_LOOP_T_INGRESS_MS'), bound,
            egress_at(loop, '' if tx else 'OTHER_')[mbps])


def refill_ms(d: Deadline) -> int:
    """What a held record's T_ingress adds, its channel's refill, or 0 where the deadline's command is not held."""
    return next((ch.refill_ms for ch in scenario.CONTRACT.channels if ch.name == d.channel), 0)


def summed(parts: tuple[int, ...]) -> str:
    """Terms and their sum, in ms."""
    return f"{' + '.join(map(str, parts))} = {sum(parts)} ms"


def on_the_wire(d: Deadline, loop: str, bound: int, mbps: int) -> str:
    """What a deadline leaves at a rate: its terms where they are its whole budget, else the margin for the network."""
    parts = terms(d, loop, bound, mbps)
    left = d.ms - sum(parts)
    return summed(parts) if d.channel is None else f'{left} ms left with a token, {left - refill_ms(d)} ms held'


def late(loop: str, bounds: dict[str, int]) -> list[str]:
    """The deadlines whose terms on the wire pass their limit, at each rate, bounds each deadline's at the commit by its
    name. The table's text cannot show it: one written from a wrong allowance is the tree's own."""
    out = []
    for d in DEADLINES:
        for mbps in RATES_MBPS:
            parts = (*terms(d, loop, bounds[d.name], mbps), *filter(None, (refill_ms(d),)))
            if sum(parts) > d.ms:
                out.append(f'{PAGE}: {d.name} at {mbps} Mb/s takes {summed(parts)} on the wire, over its {d.ms} ms')
    return out


def table(root: Path, texts: dict[str, str] | None = None) -> str:
    """The table, its header first."""
    loop, at = (texts or {}).get(LOOP) or (root / LOOP).read_text(), solved(root, texts)
    cells = [['Requirement', 'Limit', 'Bound at the commit',
              *('1 Gb/s' if r == 1000 else f'{r} Mb/s' for r in RATES_MBPS),
              f'Guaranteed, by every source: {HELD}', 'Reported only', 'Not proved']]
    for d in DEADLINES:
        def shown(point: str, rows: tuple[str, ...] = d.rows) -> str:
            """A point's rows behind the deadline, in ms."""
            return ' and '.join('none' if at[point][r][0] is None else f'{at[point][r][0]:.2f}' for r in rows) + ' ms'
        bound = at[HELD][d.rows[0]][1]
        cells.append([d.name, d.limit, f'{bound:g} ms', *(on_the_wire(d, loop, bound, r) for r in RATES_MBPS),
                      f'{shown(HELD)}: pass', '; '.join(f'{p} {shown(p)}' for p in at if p != HELD),
                      ', '.join(unproved(root, texts))])
    lines = ['| ' + ' | '.join(row) + ' |' for row in cells]
    return '\n'.join([lines[0], '|---' * len(cells[0]) + '|', *lines[1:]])


def findings(root: Path, texts: dict[str, str] | None = None) -> list[str]:
    """Where the page's table is not the tree's, and each guaranteed row, or sum on the wire, over its limit."""
    page = (texts or {}).get(PAGE) or (root / PAGE).read_text()
    if page.count(START) != 1 or page.count(END) != 1:
        return [f'{PAGE}: no one table between {START.strip()} and {END.strip()}']
    loop, at = (texts or {}).get(LOOP) or (root / LOOP).read_text(), solved(root, texts)[HELD]
    out = [f'{PAGE}: {HELD} is stated guaranteed, and its {row} row is '
           f'{"none" if w is None else f"{w:.2f} ms"}, over its bound of {bound:g} ms'
           for row, (w, bound) in at.items() if w is None or w > bound]
    out += late(loop, {d.name: at[d.rows[0]][1] for d in DEADLINES})
    if page.split(START)[1].split(END)[0] != table(root, texts):
        out.append(f'{PAGE}: the table of the deadlines on the wire is not the one the tree gives; run wire_rows.py '
                   '--write')
    return out


#: The planted defects controls() plants, in its order.
CONTROLS = ("the wire table with the service target in ACMP's bound", 'the wire table with a T_egress of 8 ms for AECP',
            'the wire table naming no shape as not proved', "the wire table's T_egress not regenerated",
            'the wire table guaranteeing a row over its bound',
            "the wire table written again with 222 ms for R4L's bound")


def controls(root: Path) -> list[str]:
    """The names of CONTROLS findings does not refuse."""
    page, loop = (root / PAGE).read_text(), (root / LOOP).read_text()
    shape = shape_costs.of_point(HELD, root)

    def edited(line: str, old: str, new: str) -> dict[str, str]:
        """The page with old replaced in the table's row that starts with line."""
        row = next((r for r in page.split('\n') if r.startswith(f'| {line}')), '')
        if old not in row:
            raise AssertionError(f'control fixture {old!r} is not in the row {line!r} of {PAGE}')
        return {PAGE: page.replace(row, row.replace(old, new))}
    slowest = allowance(loop, 'CTRL_LOOP_T_EGRESS_OTHER_MS')
    plants = (edited('ACMP command', '| 30 ms |', '| 20 ms |'),
              edited('AECP paced edit', f'+ {slowest} =', '+ 8 ='),
              {PAGE: page.replace(f"| {', '.join(unproved(root))} |", '|  |')},
              {LOOP: loop.replace(f'_OTHER_100_MS {slowest}u', f'_OTHER_100_MS {slowest + 1}u')},
              {LOOP: shape_costs.planted_at(loop, shape, 'CTRL_LOOP_SLICE_US', 1600)})
    wanted = ('is not the one',) * 4 + ('over its bound',)
    escaped = [name for name, texts, words in zip(CONTROLS, plants, wanted)
               if not any(words in f for f in findings(root, texts))]
    # its page is the one the wrong bound gives, so the sum alone refuses it
    with mock.patch.dict(paced_rows.PACED_BOUNDS, R4L=222):
        written = page.split(START)[0] + START + table(root) + END + page.split(END)[1]
        if findings(root, {PAGE: written}) != [
                f'{PAGE}: AECP paced edit to response (R4L) at 100 Mb/s takes 1 + 222 + 18 = 241 ms on the wire, over '
                'its 240 ms']:
            escaped.append(CONTROLS[-1])
    return escaped


def main(argv: list[str]) -> int:
    """The check, its self-test, or the table written, as argv asks."""
    root = rows_tiers.ROOT
    if argv[1:] == ['--write']:
        page = root / PAGE
        head, rest = page.read_text().split(START)
        page.write_text(head + START + table(root) + END + rest.split(END)[1])
    bad = findings(root) + ([f'ESCAPED {name}' for name in controls(root)] if argv[1:] == ['--selftest'] else [])
    for line in bad:
        print(f'FAIL {line}')
    print('wire_rows: PASS' if not bad else f'wire_rows: {len(bad)} finding(s)')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
