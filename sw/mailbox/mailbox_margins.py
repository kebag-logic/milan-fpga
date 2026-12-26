# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""FR_NFR.md 3.4.1's response-margin table: the columns the contract and the firmware decide (#917, #1121).

Each row of the table between the page's ``response-margins`` markers states a
numeric response deadline, the mailbox channel its command arrives on and its
timeout. The rest is written, so that no figure of the table is typed: the
service target ``T_svc``, a goal and not the bound; the tier-1 bound at the
commit, the channel's as the control loop's rows are held to it
(tier1_rows.CHANNEL_BOUNDS); ``T_ingress`` for a record that finds a token
(``T_INGRESS_MS``) and for one its channel's bucket holds (its channel's
``refill_ms`` and ``T_INGRESS_MS``); and the margin left for ``T_network``, for
both, at each port rate's ``T_egress`` and at the image's, as ctrl_loop.h states
them (egress_bound.py holds that header to its derivation). ``--write`` rewrites
the header and those cells; ``--check`` names every row that differs, and every
margin that is not positive, since FR_NFR requires
``T_ingress + T_svc + T_egress + T_network < timeout``.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from mailbox_emit import T_INGRESS_MS
from mailbox_model import Contract

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tb/verilator/ctrl_service_budget"))

from tier1_rows import CHANNEL_BOUNDS, RATES_MBPS, allowance, egress_at  # noqa: E402

#: The page, and the markers around its table.
PAGE = "docs/reference/FR_NFR.md"
START = "<!-- response-margins:start -->\n"
END = "\n<!-- response-margins:end -->"
#: The header that states T_egress, an ADP, ACMP, MAAP or AECP record's.
LOOP = "sw/firmware/ctrl/loop/ctrl_loop.h"
#: The service target in ms (FR_NFR.md 3.4.1, T_svc).
TARGET_MS = 20
#: Each channel's tier-1 bound at the commit, in ms: ACMP's own row's, and AECP's ordinary rows', tier 1's.
BOUND_MS = {"acmp": CHANNEL_BOUNDS["ACMP"], "aecp": CHANNEL_BOUNDS["R4L"]}

MS = re.compile(r"^(\d+) ms$")
CHANNEL = re.compile(r"^`(\w+)`$")
#: The cells a row states: its deadline, channel and timeout; the six after them are written.
STATED, WRITTEN = 3, 6


class MarginError(ValueError):
    """The page's table cannot be read: no markers, an unknown channel, a cell that is not whole milliseconds."""


def row_cells(line: str) -> list[str]:
    """A table row's cells."""
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _ms(cell: str, what: str, label: str) -> int:
    """A cell of whole milliseconds."""
    m = MS.match(cell)
    if not m:
        raise MarginError(f"{PAGE}: '{label}': its {what} {cell!r} is not a whole number of ms")
    return int(m[1])


def egress(loop: str) -> dict[str, int]:
    """T_egress in ms by the column it makes, as a ctrl_loop.h's text states it: at each port rate, and the image's."""
    rates = egress_at(loop, "OTHER_")
    return {**{f"At {'1 Gb/s' if r == 1000 else f'{r} Mb/s'}": rates[r] for r in RATES_MBPS},
            "In every image": allowance(loop, "CTRL_LOOP_T_EGRESS_OTHER_MS")}


def header(loop: str) -> list[str]:
    """The table's header, each margin column with the T_egress it takes."""
    cells = ["Response deadline", "Channel", "Timeout", "Service target, `T_svc`", "Tier-1 bound, at the commit",
             "`T_ingress`: a token / held"]
    cells += [f"{column}, `T_egress` {ms} ms: a token / held" for column, ms in egress(loop).items()]
    return ["| " + " | ".join(cells) + " |", "|---|---|" + "---:|" * (len(cells) - 2)]


def _row(contract: Contract, loop: str, line: str) -> list[str]:
    """One row, its written cells computed from its stated ones, the contract and the firmware's figures."""
    cells = row_cells(line)
    if len(cells) != STATED + WRITTEN:
        raise MarginError(f"{PAGE}: a margin row has {len(cells)} cells, want {STATED + WRITTEN}: {line[:60]}")
    label, channel = cells[0], cells[1]
    m = CHANNEL.match(channel)
    rates = {ch.name: ch.refill_ms for ch in contract.channels}
    if not m or m[1] not in rates or m[1] not in BOUND_MS:
        raise MarginError(f"{PAGE}: '{label}': {channel!r} names no channel of the contract that has a tier-1 bound")
    left, held = _ms(cells[2], "timeout", label) - BOUND_MS[m[1]], rates[m[1]] + T_INGRESS_MS
    return cells[:STATED] + [f"{TARGET_MS} ms", f"{BOUND_MS[m[1]]} ms", f"{T_INGRESS_MS} / {held} ms"] + [
        f"{left - ms - T_INGRESS_MS} / {left - ms - held} ms" for ms in egress(loop).values()]


def split_page(page: str) -> tuple[str, list[str], str]:
    """The page before its table, the table's lines, and the page after it."""
    head, found, rest = page.partition(START)
    body, closed, tail = rest.partition(END)
    if not found or not closed:
        raise MarginError(f"{PAGE}: no table between {START.strip()} and {END.strip()}")
    return head, body.split("\n"), tail


def splice(contract: Contract, page: str, loop: str | None = None) -> str:
    """The page with its margin table's header and written cells as the contract and ctrl_loop.h (its text, loop) give
    them."""
    head, lines, tail = split_page(page)
    loop = loop or (ROOT / LOOP).read_text(encoding="utf-8")
    rows = ["| " + " | ".join(_row(contract, loop, line)) + " |" for line in lines[2:]]
    return head + START + "\n".join(header(loop) + rows) + END + tail


def findings(contract: Contract, page: str, loop: str | None = None) -> list[str]:
    """Every row whose written cells differ from what the contract and ctrl_loop.h give, by its deadline, a header that
    differs, and every margin that is not positive; a table that cannot be read is one finding."""
    try:
        want = split_page(splice(contract, page, loop))[1]
    except MarginError as exc:
        return [str(exc)]
    got, out = split_page(page)[1], []
    if got[:2] != want[:2]:
        out.append(f"{PAGE}: the margin table's header is not the one ctrl_loop.h's T_egress gives; run gen_mailbox.py "
                   "--write")
    for old, new in zip(got[2:], want[2:]):
        label, cells = row_cells(new)[0], row_cells(new)[STATED:]
        if old != new:
            out.append(f"{PAGE}: '{label}' reads {', '.join(row_cells(old)[STATED:])}, the contract and ctrl_loop.h "
                       f"give {', '.join(cells)}; run gen_mailbox.py --write")
        out += [f"{PAGE}: '{label}' leaves no margin: {cell}" for cell in cells[3:]
                if min(int(ms) for ms in re.findall(r"-?\d+", cell)) <= 0]
    return out
