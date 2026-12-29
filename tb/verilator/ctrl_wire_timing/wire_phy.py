# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The PHY poll's part of the wire-timing grade (#919, #1268), split from wire_grade.py.

The image polls the PHY over MDIO as the product's does, and the datapath
takes its link from the word the firmware publishes, so every figure holds
what the poll's frames take from the loop. An image with no MDIO frame or no
publication is refused.

ONE POLL. A poll is what lies between two publications: it starts with the
first frame after one and ends with the next. The stimulus counts polls the
same way (wire_main.cpp, `wait poll`). A silence is no boundary: behind a
burst at 8x8 the frames of one poll can lie more than 50 ms apart.

THE CONTENT, from boot on (ORDER, STEADY): the arm publishes link down before
any frame; the probe of address 0 misses and publishes link down again; the
start-up polls address 1, writes the advertisement, reads it back and
publishes the link up; every later poll reads registers 1, 17, 0 and 15 at
address 1 and publishes up, 1000 Mb/s, full duplex. Any other frame, order or
word is a finding, and so is a link not up by the first draw. The log may end
inside a poll, whose frames are then the first of its content, begun less than
a period before.

THE TIMES. Each frame, from its pins leaving 0 to their release, takes no more
than the firmware's stated CTRL_PLAT_PHY_STEP_US. From the start-up on, each
poll starts CTRL_PLAT_PHY_POLL_US after the last one's start: sooner by no
more than the microsecond of the clock it is paced on, and less than half a
period later, to the end of the log (the half is this grade's: a poll left out
is past it).

THE WAITS. A draw's command that waited for a poll (Plan.waits) reaches the MAC
at its stated place after a poll's start, and no more than one frame's stated
time later, so the stimulus met the poll where its script says.
"""
from __future__ import annotations

import bisect
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from wire_log import BIND_TAG, Log, Plan, Refused

#: The word the poll publishes for the bench's PHY (ctrl_plat_phy.h): link up, 1000 Mb/s (2 at bits 2:1), full duplex.
LINK_1000_FULL = 1 | 2 << 1 | 1 << 3
PHY_HEADER = Path(__file__).resolve().parents[3] / 'sw/firmware/ctrl/plat/ctrl_plat_phy.h'


def reads(*registers: int, address: int = 1) -> tuple[tuple[int, int, bool], ...]:
    """The frames of these registers' reads: each one's address, register and whether it writes."""
    return tuple((address, register, False) for register in registers)


#: The frames and the word of each poll up to the link (enum ctrl_plat_phy_stage) with split_phy.hpp's PHY, at address
#: 1: the arm's word, with no frame; the probe of address 0; the start-up's probe, status, ability and advertisement,
#: the three writes (9, 4 and 0, the restart), their read-back, and the first resolution.
ORDER = (
    ((), 0),
    (reads(2, address=0), 0),
    (reads(2, 1, 15, 4, 9, 0) + ((1, 9, True), (1, 4, True), (1, 0, True)) + reads(4, 9, 1, 17, 0, 15),
     LINK_1000_FULL),
)
#: The most frames a finding spells: the start-up's.
SPELLED = 15
#: Every poll after it: BMSR, the PHY's resolution, BMCR and the extended status.
STEADY = (reads(1, 17, 0, 15), LINK_1000_FULL)


@dataclass
class Poll:
    """What lies between two publications: its frames' content, the first one's start, and the publication that ends it
    (None: the log ended first)."""
    frames: list[tuple[int, int, bool]] = field(default_factory=list)
    start: int | None = None
    end: int | None = None
    word: int | None = None


def polls_of(log: Log, findings: list[str]) -> list[Poll]:
    """The log's polls in order, the one the log ends inside last; a frame that runs into another one or into a
    publication is a finding."""
    events = sorted([(last, first, (address, register, last in log.mdio_writes))
                     for first, last, address, register in log.mdio] + [(at, at, word) for at, word in log.published],
                    key=lambda event: event[0])
    out, over = [Poll()], [b[1] for a, b in zip(events, events[1:]) if b[1] <= a[0]]
    if over:
        findings.append(f'PHY: {len(over)} MDIO frames begin before the frame or the publication before them ends, '
                        f'the first at cycle {over[0]}')
    for at, first, what in events:
        if isinstance(what, tuple):
            out[-1].start = first if out[-1].start is None else out[-1].start
            out[-1].frames.append(what)
        else:
            out[-1].end, out[-1].word = at, what
            out.append(Poll())
    return out if out[-1].frames else out[:-1]


def phy_constants() -> tuple[float, float]:
    """CTRL_PLAT_PHY_POLL_US, by its derivation from the writer's heartbeat, and CTRL_PLAT_PHY_STEP_US, both in ms."""
    sys.path.insert(0, str(PHY_HEADER.parents[4] / 'scripts'))
    from nvm_shape import WRITER_TIMING_MS
    header = PHY_HEADER.read_text()
    step = re.search(r'^#define CTRL_PLAT_PHY_STEP_US (\d+)u$', header, re.M)
    if not step or '#define CTRL_PLAT_PHY_POLL_US (MILAN_NVM_HEARTBEAT_MS * 1000u / 2u)' not in header:
        raise Refused(f"{PHY_HEADER.name} states its poll's period or its frame's time otherwise than this grade reads "
                      'them')
    return WRITER_TIMING_MS['MILAN_NVM_HEARTBEAT_MS'] / 2, int(step[1]) / 1000


def spelled(frames: tuple[tuple[int, int, bool], ...] | list[tuple[int, int, bool]]) -> str:
    """A poll's frames in words: <address>.<register>, a write marked w."""
    words = [f'{address}.{register}{"w" * written}' for address, register, written in frames]
    return ' '.join(words[:SPELLED] + [f'and {len(words) - SPELLED} more'] * (len(words) > SPELLED)) or 'none'


def content(polls: list[Poll], findings: list[str]) -> None:
    """Each poll's frames and word against the firmware's (THE CONTENT); the first of each kind is named."""
    wants = [ORDER[n] if n < len(ORDER) else STEADY for n in range(len(polls))]
    other = [(p, frames) for p, (frames, _) in zip(polls, wants)
             if tuple(p.frames) != (frames if p.end is not None else frames[:len(p.frames)])]
    if other:
        poll, frames = other[0]
        findings.append(f'PHY: {len(other)} polls hold other frames than the firmware sends, the first, '
                        f'at cycle {poll.end if poll.start is None else poll.start}: {spelled(poll.frames)}, not '
                        f'{spelled(frames)}')
    words = [(p, word) for p, (_, word) in zip(polls, wants) if p.end is not None and p.word != word]
    if words:
        poll, word = words[0]
        findings.append(f'PHY: {len(words)} publications of another link than the PHY has, the first at cycle '
                        f'{poll.end}: the word {poll.word}, not {word}')


def phy_poll(log: Log, findings: list[str], per_ms: int, plan: Plan) -> dict:
    """The poll's figures and the checks on it (the module's docstring)."""
    if not log.mdio or not log.published:
        raise Refused(f'{len(log.mdio)} MDIO frames and {len(log.published)} publications of the link: the image does '
                      'not poll its PHY, so its loop is not the product\'s')
    period, step = phy_constants()
    longest = max(last - first for first, last, _, _ in log.mdio) / per_ms
    if longest > step:
        findings.append(f'PHY: an MDIO frame of {longest * 1000:.2f} us, its stated cost is {step * 1000:.0f} us')
    polls, end = polls_of(log, findings), log.ms[-1][0]
    content(polls, findings)
    # paced from the start-up on: the probe that misses is followed by it at once
    paced = [p for p in polls[len(ORDER) - 1:] if p.start is not None]
    starts = [p.start for p in paced]
    apart = [(b - a) / per_ms for a, b in zip(starts, starts[1:])]
    # the firmware reads the clock it is paced on, in whole microseconds, before the frame's first pin
    wrong = [gap for gap in apart if not period - 0.001 <= gap < 1.5 * period]
    if wrong:
        findings.append(f'PHY: {len(wrong)} polls off their period, the first {wrong[0]:.3f} ms after the one before '
                        f'it: the firmware starts one every {period:.0f} ms')
    quiet = (end - starts[-1]) / per_ms if starts else 0.0
    if quiet >= 1.5 * period:
        findings.append(f'PHY: no poll started in the log\'s last {quiet:.3f} ms')
    late = [p.start for p in paced if ((end if p.end is None else p.end) - p.start) / per_ms >= period]
    if late:
        findings.append(f'PHY: {len(late)} polls not published a period after their start, the first begun at cycle '
                        f'{late[0]}')
    begin = next((w.first for w in log.rx if w.tag.startswith(BIND_TAG)), end)
    up = next((at for at, word in log.published if word == LINK_1000_FULL), None)
    if up is None or up >= begin:
        findings.append('PHY: the link was not published up, at 1000 Mb/s full duplex, before the first draw')
    waits_met(log, findings, plan, starts, round(step * per_ms))
    return dict(polls=len(starts), frames=len(log.mdio), longest_frame_us=round(longest * 1000, 3),
                period_ms=[round(min(apart), 3), round(max(apart), 3)] if apart else [],
                link_up_ms=None if up is None else round(up / per_ms, 3), waits=len(plan.waits))


def waits_met(log: Log, findings: list[str], plan: Plan, starts: list[int], slack: int) -> None:
    """Each command that waited for a poll, at its place after a poll's start (THE WAITS)."""
    for tag, place in plan.waits:
        for frame in log.received.get(tag, []):
            asked = frame.first - place
            n = bisect.bisect_right(starts, asked)
            if not n or asked - starts[n - 1] > slack:
                since = f'{frame.first - starts[n - 1]} cycles after the poll before it' if n else 'before any poll'
                findings.append(f"PHY: {tag} waited for a poll and {place} cycles more, and was received {since}")
