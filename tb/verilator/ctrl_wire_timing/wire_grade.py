# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The wire-timing grader (#665, #868): every figure read off wire_main.cpp's log, offline.

THE CLOCK. Every stamp is a bus cycle of the shape's sys clock, which the
grader is given (the build's sys_hz). It converts nothing before it has
checked that clock against the log: each pair of consecutive MS lines must be
exactly sys_hz / 1000 cycles apart, KL_mbx's millisecond as the testbench
pulses it. A grader given another clock, or a log whose milliseconds drifted,
is refused, so no figure is ever converted with a shifted clock.

THE WIRE. A received frame is stamped at its first and last beat taken at the
datapath's MAC boundary (RXW), a sent frame at its first and last beat taken
there (TXW; TXS for a stream's), both at 1 Gb/s. The MAC core's and the PHY's
own pipeline delays are outside the simulation, a fixed sub-microsecond each
way. Every figure is interface 0's, the one with a datapath; the bench's
interfaces (RXB, TXB) are load and presence only.

THE LINE. The testbench paces both directions; this grader measures it again
from the stamps, with its own constants (wire_log.Line): a frame's beats span
what its octets take at 1 Gb/s, and two frames start no closer than the first
one's octets (60 at least), preamble, start delimiter, FCS and inter-frame
gap (IEEE 802.3-2022 3.2.1, 3.2.2, Table 4-2) take. A loaded run must hold
back-to-back frames both ways, so the gap is measured and not only respected.
A received beat the datapath refused is a finding too: a frame's first byte
is stamped when it is taken, so that wait would be in no figure.

THE STREAMS. A loaded run must carry the shape's own streams, as the builder's
parameters give them (wire_build.expected_streams): their number, each frame's
octets, one frame every class A interval, no sequence_num missing, on the wire
before the first draw and to the end of the log. A run without load has none.

COMMITS. The n-th TX_HEAD write on a channel is the n-th frame of that channel
to leave KL_mbx on any interface (MTX); interface 0's of those, in order, are
that channel's protocol's frames at the MAC. Refused when the counts differ or
a frame leaves before its commit, and a commit or an exit older than DRAIN_MS
at the end of the log whose frame never reached the MAC is a finding. The
entity's own streams, which the datapath sends once a Listener is ready, have
no commit: each is refused unless a Talker Advertise that left the MAC before
its first frame names its stream_id, destination address and VLAN (IEEE
802.1Q-2018 35.2.2.8). Any other frame that no channel carries is refused.

ANSWERS. An answer belongs to a command when every field a response repeats is
the command's: ACMP's controller, talker, listener, both unique ids and
sequence_id (but the talker's fields of UNBIND_RX, which a successful response
sets to zero, Milan v1.2 Table 5.36: another value is a finding, and of
GET_RX_STATE, whose response states the bound talker, Tables 5.37 to 5.39);
AECP's
controller (its address too), target, sequence_id, the u bit clear and
command_type, or an MVU's protocol_id and command_type. Every response the
entity sends answers one command received before it, and each command is
answered once.

ACMP (#868 item 1; Milan v1.2 5.5.2.3, Table 5.26: each command transaction
times out at 200 ms, replacing IEEE 1722.1-2021 Table 8-1's value):
  - bind: a controller's BIND_RX command (IEEE 1722.1-2021 CONNECT_RX_COMMAND)
    from its first byte in to the last byte out of its BIND_RX_RESPONSE: the
    controller's transaction at the entity's wire;
  - unbind: the same for UNBIND_RX (DISCONNECT_RX_COMMAND), its own row of
    Table 5.26;
  - probe: the PROBE_TX the bind causes, from its mailbox commit (TX_HEAD,
    where the listener's transaction starts) to the entity's handling of the
    talker's PROBE_TX_RESPONSE: the arm (TMR_CMD) of the interface's ACMP
    timer slot that follows both the response's last byte in and the arm the
    PROBE_TX itself made (its Table 5.26 timeout, which the same pass commits
    after the command and which a prompt answer can overtake), before the
    next PROBE_TX's commit. That arm is a success's only when it is TMR_NO_TK,
    10 s (Milan v1.2 5.5.3.5.18): a refused or unread answer arms the 4 s
    retry instead. Its wire legs are reported apart: the commit to
    the command's last byte out, the talker's turnaround, and the response's
    last byte in to the handling;
  - the bind to the PROBE_TX it causes: the bind's first byte in to the
    command's last byte out. A bind's PROBE_TX is the first one out after
    the bind's own response and before the next draw's bind (every draw binds
    the same stream, so its identity cannot tell the draws apart), and it
    names the bind's controller, talker, listener and unique ids.
Each must be under 200 ms; the margin to 200 ms is the figure. A command
without its answer is a finding, never set aside: every run waits out the
longest bound after its last command (wire_scenario.TAIL_MS), and a log that
ends sooner is a finding itself. So is a bind without its own PROBE_TX, a
response whose status is not SUCCESS (IEEE 1722.1-2021 Table 8-3), and a
count of any graded transaction other than the draws.

AECP (#868 item 3; IEEE 1722.1-2021 9.2.1, the AECP response the Issue
names, whose bound is FR_NFR.md 3.4.1's 240 ms, IEEE 1722.1-2021 9.3.2.6 and
Milan v1.2 5.4.3.4, NFR-LAT-02): each AEM or MVU command a draw sends, from
its first byte in to the last byte out of its final response (IN_PROGRESS
answers counted apart). A final response whose status is not the one the
scenario states for its command (wire_scenario.AECP_COMMANDS: SUCCESS for
every one) is a finding.

MAAP (#868 item 2; IEEE 1722-2016 B.3.4.2: strictly 500 ms < probe interval
< 600 ms; B.3.4.1: strictly 30 s < announce interval < 32 s). Each PROBE and
ANNOUNCE after the first PROBE leaves on the expiry of the interface's MAAP
timer slot: the slot's last arm made before the frame's commit whose deadline
had come. Its egress is the timer's millisecond to the frame's first byte out;
each interval is between consecutive PROBEs, or consecutive ANNOUNCEs, first
byte to first byte, and its drawn value is the arm's deadline less the
millisecond it was made in. The firmware draws inside 511 to 589 ms and 30011
to 31989 ms, reserving 11 ms at each endpoint for the egress
(maap/README.md:43-46). Graded: each interval strictly inside its clause, each
drawn value inside its reserved range, each frame's egress and each
interval's error (at the wire less drawn) strictly under the 11 ms reserve,
and an acquisition's whole count: the first PROBE and MAAP_PROBE_RETRANSMITS
more before the first ANNOUNCE (Table B.8), no bench conflicting before it.
The clause is the standard's; the reserve is this firmware's own.

ADP (#868 item 3; Milan v1.2 Table 5.50: the 5 s advertise timer, then a
0 to 4 s random delay before ENTITY_AVAILABLE; 5.6.3.5.2: the startup delay
0 to 2 s). Each ENTITY_AVAILABLE leaves on the expiry of the interface's ADP
slot (the delay); the arm in the pass that sends it is the advertise timer.
Graded: every advertise arm 5000 ms, every delay drawn inside its range, each
AVAILABLE's egress from its delay's millisecond under FR_NFR.md 3.4.1's
ceiling (400 ms, the startup's 200 ms), the advertise timer armed after every
AVAILABLE, and each advertise period at the wire (consecutive AVAILABLEs,
first byte to first byte) inside 4998 to 9400 ms. That range is this
project's: Table 5.50 sets the two timers, whose nominal sum is 5 to 9 s, and
no limit at the wire; two milliseconds' phase widen it below and the ceiling
above. The distance to 9 s is published beside it for information and fails
no run. A run to
a second ANNOUNCE must sample a period, and a log that runs on past the
widened bound after its last AVAILABLE has stopped advertising: both
findings.

THE PHY POLL (#919, #1268). The image polls the PHY over MDIO as the product's
does, and the datapath takes its link from the word the firmware publishes, so
every figure holds what the poll's frames take from the loop. Graded: an image
with no MDIO frame or no publication is refused; each frame from its pins
leaving 0 to their release inside the firmware's stated CTRL_PLAT_PHY_STEP_US;
each poll's first frame CTRL_PLAT_PHY_POLL_US after the last poll's, never
sooner and less than half a period later, to the end of the log (the half is
this grade's: a poll left out is past it); and the link
published up, 1000BASE-T full duplex, before the first draw and at every
publication after it. A graded path's "in a poll" counts the samples during
which an MDIO frame ran.

EGRESS. Each sent frame's mailbox commit to its first and last beat out, per
protocol.

LOAD. The run's stimulus is the plan (Plan): the loads its steps offer, one
burst right before each draw's bind and AEM command, and the loads its timer
slots' arms offer. A run without load must show none. Each load, by name,
three counts kept apart: what was queued (each LOAD line: an offer queued by a
script step or by a timer slot's arm, the armed trigger, with its frames and
the echoes skipped), what was delivered (the offers and frames, by their tag
load-<name>-<n>, that reached the MAC or the bench's KL_mbx boundary inside
the run), and, for a triggered load, the expiries met: its arm expired, and
its whole burst was in, on every interface, before that. Findings: a step's
burst that was not offered, not whole, or not in before its draw's command had
ended, or that came more than STEP_LEAD_MS before it; an arm of a triggered
slot that queued no offer; an arm made at least the plan's lead before its
deadline that expired without its burst in; and a triggered load that met no
expiry at all. A burst whose arm was cancelled, or whose deadline the log
does not reach, is counted apart. Every frame
received is a draw's (four a draw) or a delivered load frame: their sum must
be the model's own count (SUMMARY rx_frames and bench_rx). An echo is skipped
only while its interface has sent no ANNOUNCE; one skipped after is a
finding.

Exit codes of main(): 0 a pass, 1 a finding, 2 a refusal.
"""
from __future__ import annotations

import bisect
import json
import re
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from wire_log import (  # noqa: E402  the log, read
    ADP_AVAILABLE, BIND_RX, MAAP_ANNOUNCE, MAAP_PROBE, PROBE_TX, PROBE_TX_RESPONSE, UNBIND_RX, Log, Offer, Plan,
    Refused, Wire, advertised, clock, parse, plan_of, summary_count)

#: Milan v1.2 Table 5.26: every ACMP command transaction's timeout, in ms.
ACMP_TIMEOUT_MS = 200.0
#: The AECP response bound, in ms (FR_NFR.md 3.4.1: IEEE 1722.1-2021 9.3.2.6, Milan v1.2 5.4.3.4).
AECP_RESPONSE_MS = 240.0
#: IEEE 1722-2016 B.3.4.2 and B.3.4.1 (Table B.8): each interval strictly between these, in ms.
MAAP_PROBE_MS = (500.0, 600.0)
MAAP_ANNOUNCE_MS = (30_000.0, 32_000.0)
#: The firmware's reserved draws (maap/README.md:43-44), in ms: 11 ms inside each endpoint.
MAAP_PROBE_DRAW_MS = (511, 589)
MAAP_ANNOUNCE_DRAW_MS = (30_011, 31_989)
MAAP_RESERVE_MS = 11.0
#: Milan v1.2 Table 5.50: the advertise timer and the delay's range; 5.6.3.5.2: the startup delay's, in ms.
ADP_ADVERTISE_MS = 5000
ADP_DELAY_MS = (0, 4000)
ADP_STARTUP_DELAY_MS = (0, 2000)
#: FR_NFR.md 3.4.1's ceilings on the ADP path, in ms: 10 % of min(4 s, 5 s, 20 s), and of the startup's 2 s.
ADP_CEILING_MS = 400.0
ADP_STARTUP_CEILING_MS = 200.0
#: The millisecond phases an advertise period can lose against its timers: one at each of its two arms.
ADP_PHASE_MS = 2.0
#: Milan v1.2 Table 5.50's own upper end of the advertise period, 5 s and 4 s: its margin is published beside the
#: widened bound's.
ADP_PERIOD_STRICT_MS = float(ADP_ADVERTISE_MS + ADP_DELAY_MS[1])
#: Milan v1.2 5.5.3.5.18: TMR_NO_TK, which the listener arms on a PROBE_TX_RESPONSE of status SUCCESS, in ms.
ACMP_NO_TK_MS = 10_000
#: IEEE 1722-2016 Table B.8: the PROBEs an acquisition sends after its first, before its ANNOUNCE.
MAAP_PROBE_RETRANSMITS = 3
#: The longest a commit may still be on its way to the MAC when the log ends, in ms.
DRAIN_MS = 10
#: How far a stream's mean interval may be from its class A interval: the media clock's trim, in parts per million.
STREAM_PPM = 200
#: How long before its draw's command a step's burst may have begun, in ms.
STEP_LEAD_MS = 1
#: The word the poll publishes for the bench's PHY (ctrl_plat_phy.h): link up, 1000 Mb/s (2 at bits 2:1), full duplex.
LINK_1000_FULL = 1 | 2 << 1 | 1 << 3
PHY_HEADER = Path(__file__).resolve().parents[3] / 'sw/firmware/ctrl/plat/ctrl_plat_phy.h'
#: ACMP and AECP status SUCCESS (IEEE 1722.1-2021 Table 8-3, Table 7-170).
SUCCESS = 0
#: The frames each draw sends at the MAC: its bind, its unbind, its AEM command and the talker's answer.
FRAMES_PER_DRAW = 4
#: The mailbox channels (sw/mailbox/mailbox.yaml), by index, and the protocol each one carries at the wire.
CHANNELS = ('adp', 'acmp', 'aecp', 'maap', 'srp')
#: AECP message types (IEEE 1722.1-2021 Table 9-1): AEM and vendor-unique (Milan's MVU) commands and responses.
AECP_RESPONSE_OF = {0: 1, 6: 7}
#: AECP status IN_PROGRESS (IEEE 1722.1-2021 Table 7-170; the firmware's AECP_IN_PROGRESS, aecp.h).
AECP_IN_PROGRESS = 9
#: TMR_CMD's fields (sw/mailbox/mailbox.yaml): SLOT [7:0], OP [31:30], 1 an arm.
TMR_ARM = 1
#: The firmware's timer slots (ctrl_app.h): ADP's run of MBX_N_IF slots from 0, then ACMP's, then MAAP's.
ADP_FIRST_SLOT_IFS = 0
ACMP_FIRST_SLOT_IFS = 1
MAAP_FIRST_SLOT_IFS = 2
#: The stimulus's tags: the graded commands (wire_scenario.py).
BIND_TAG, UNBIND_TAG, AECP_TAG = 'acmp-bind-', 'acmp-unbind-', 'aecp-'


def refuse_unadvertised(log: Log) -> int:
    """The entity's own streams at the MAC, each refused unless a Talker Advertise sent before its first frame names
    it; how many frames they sent."""
    declared = [(w.last, value) for w in log.tx if w.protocol == 'srp' for value in advertised(w.data)]
    for stream in log.streams.values():
        if not any(at < stream.begin and value == stream.identity for at, value in declared):
            raise Refused(f'a stream frame left the MAC at cycle {stream.begin}, and no Talker Advertise sent before '
                          f'it names its stream ({stream.identity.hex()})')
    return sum(len(stream.starts) for stream in log.streams.values())


def carried(log: Log, findings: list[str], plan: Plan, us: float) -> list[dict]:
    """Each stream's frames, octets and mean interval, and the checks on them (THE STREAMS, in the module's
    docstring)."""
    want, out = plan.streams, []
    if want is None:
        if log.streams:
            findings.append(f'STREAMS: a run without load carries {len(log.streams)} streams')
    elif len(log.streams) != want['count']:
        findings.append(f"STREAMS: {len(log.streams)} streams on the wire, interface 0 declares {want['count']}")
    begin = next((w.first for w in log.rx if w.tag.startswith(BIND_TAG)), log.ms[-1][0])
    for n, s in sorted(log.streams.items()):
        mean = (s.starts[-1] - s.starts[0]) * us / (len(s.starts) - 1) if len(s.starts) > 1 else 0.0
        longest = max((b - a for a, b in zip(s.starts, s.starts[1:])), default=0) * us
        out.append(dict(stream=n, stream_id=s.identity[:8].hex(), frames=len(s.starts), octets=sorted(s.octets),
                        mean_interval_us=round(mean, 4), longest_interval_us=round(longest, 3)))
        if want is None:
            continue
        name, interval = f'STREAMS: stream {n}', want['interval_us']
        if s.octets != {want['octets']}:
            findings.append(f"{name}: frames of {sorted(s.octets)} octets, the shape sends {want['octets']}")
        if abs(mean - interval) > interval * STREAM_PPM / 1e6:
            findings.append(f'{name}: a frame every {mean:.3f} us, class A sends one every {interval} us')
        if longest >= 2 * interval or s.gaps:
            findings.append(f'{name}: {s.gaps} gaps in sequence_num, the longest interval {longest:.3f} us: frames '
                            'are missing')
        if s.begin >= begin:
            findings.append(f'{name}: its first frame left at cycle {s.begin}, after the first draw began ({begin})')
        if (log.ms[-1][0] - s.starts[-1]) * us >= 2 * interval:
            findings.append(f'{name}: it stopped at cycle {s.starts[-1]}, before the log ends')
    return out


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


def phy_poll(log: Log, findings: list[str], per_ms: int) -> dict:
    """The poll's figures and the checks on it (THE PHY POLL, in the module's docstring)."""
    if not log.mdio or not log.published:
        raise Refused(f'{len(log.mdio)} MDIO frames and {len(log.published)} publications of the link: the image does '
                      'not poll its PHY, so its loop is not the product\'s')
    period, step = phy_constants()
    longest = max(last - first for first, last, _, _ in log.mdio) / per_ms
    if longest > step:
        findings.append(f'PHY: an MDIO frame of {longest * 1000:.2f} us, its stated cost is {step * 1000:.0f} us')
    # a poll starts with the frame that follows the one before it by more than half a period
    lasts = [float('-inf'), *(frame[1] for frame in log.mdio)]
    starts = [frame[0] for last, frame in zip(lasts, log.mdio)
              if frame[0] - last > period * per_ms / 2]
    apart = [(b - a) / per_ms for a, b in zip(starts, starts[1:])]
    # the firmware reads the clock it is paced on, in whole microseconds, before the frame's first pin
    wrong = [gap for gap in apart if not period - 0.001 <= gap < 1.5 * period]
    if wrong:
        findings.append(f'PHY: {len(wrong)} polls off their period, the first {wrong[0]:.3f} ms after the one before '
                        f'it: the firmware starts one every {period:.0f} ms')
    quiet = (log.ms[-1][0] - starts[-1]) / per_ms
    if quiet >= 1.5 * period:
        findings.append(f'PHY: no poll started in the log\'s last {quiet:.3f} ms')
    begin = next((w.first for w in log.rx if w.tag.startswith(BIND_TAG)), log.ms[-1][0])
    before = [word for at, word in log.published if at < begin]
    if before[-1:] != [LINK_1000_FULL]:
        findings.append(f'PHY: the link word before the first draw is {before[-1:] or "never published"}, not '
                        f'{LINK_1000_FULL}, up at 1000 Mb/s full duplex')
    lost = [(at, word) for at, word in log.published if at >= begin and word != LINK_1000_FULL]
    if lost:
        findings.append(f'PHY: the link word {lost[0][1]} published at cycle {lost[0][0]}, on a link that never fell')
    up = next((at for at, word in log.published if word == LINK_1000_FULL), None)
    return dict(polls=len(starts), frames=len(log.mdio), longest_frame_us=round(longest * 1000, 3),
                period_ms=[round(min(apart), 3), round(max(apart), 3)] if apart else [],
                link_up_ms=None if up is None else round(up / per_ms, 3))


@dataclass
class Path_:
    """One graded path's samples, in bus cycles; strict_ms a clause's own end, published beside a widened bound;
    low_ms an interval's lower limit; room_ms the least room of a sample that has a limit of its own."""
    name: str
    clause: str
    bound_ms: float | None
    cycles: list[int] = field(default_factory=list)
    strict_ms: float | None = None
    low_ms: float | None = None
    room_ms: float | None = None
    spans: list[tuple[int, int]] = field(default_factory=list)

    def add(self, begin: int, end: int) -> None:
        """One sample, from one cycle to another."""
        self.cycles.append(end - begin)
        self.spans.append((begin, end))

    def in_a_poll(self, mdio: list[tuple[int, int, int, int]]) -> int:
        """How many of the samples an MDIO frame ran in."""
        lasts = [frame[1] for frame in mdio]
        at = [(bisect.bisect_right(lasts, begin), end) for begin, end in self.spans]
        return sum(n < len(mdio) and mdio[n][0] < end for n, end in at)

    def row(self, us_per_cycle: float, mdio: list[tuple[int, int, int, int]]) -> dict:
        """The path's distribution in microseconds and milliseconds, its bound, its margin and its verdict."""
        us = [c * us_per_cycle for c in self.cycles]
        out = dict(path=self.name, clause=self.clause, n=len(us), bound_ms=self.bound_ms)
        if self.strict_ms is not None:
            out['strict_ms'] = self.strict_ms
        if us:
            out.update(min_us=round(min(us), 3), mean_us=round(statistics.fmean(us), 3), max_us=round(max(us), 3),
                       min_ms=round(min(us) / 1000, 4), mean_ms=round(statistics.fmean(us) / 1000, 4),
                       max_ms=round(max(us) / 1000, 4))
            if self.bound_ms is not None:
                room = [self.bound_ms - max(us) / 1000]
                room += [min(us) / 1000 - self.low_ms] if self.low_ms is not None else []
                room += [self.room_ms] if self.room_ms is not None else []
                out['margin_ms'] = round(min(room), 4)
                out['verdict'] = 'OVER' if min(room) <= 0 else 'PASS'
                if self.spans:
                    out['in_a_poll'] = self.in_a_poll(mdio)
            if self.strict_ms is not None:
                out['strict_margin_ms'] = round(self.strict_ms - max(us) / 1000, 4)
        return out


class Clock:
    """The log's milliseconds: the cycle each NOW_MS value began, and the value at a cycle."""

    def __init__(self, log: Log) -> None:
        self.cycles = [c for c, _ in log.ms]
        self.values = [v for _, v in log.ms]
        self.start = {v: c for c, v in log.ms}

    def at(self, value: int) -> int | None:
        """The cycle NOW_MS became `value`, or None outside the log."""
        return self.start.get(value)

    def now(self, cycle: int) -> int:
        """NOW_MS at a cycle: the last pulse at or before it (0 before the first)."""
        i = bisect.bisect_right(self.cycles, cycle)
        return self.values[i - 1] if i else 0


def commits(log: Log) -> dict[int, list[int]]:
    """Each channel's TX_HEAD writes, in order."""
    out: dict[int, list[int]] = {i: [] for i in range(len(CHANNELS))}
    for at, ch in log.txc:
        out[ch].append(at)
    return out


def matched_commits(log: Log, findings: list[str], drained: int) -> list[tuple[Wire, int]]:
    """Each frame sent at the MAC with its mailbox commit (see COMMITS in the module's docstring); a commit or an exit
    before `drained` whose frame never got further is a finding."""
    by_ch = commits(log)
    left: dict[int, list[tuple[int, int]]] = {i: [] for i in range(len(CHANNELS))}
    for at, iface, ch in log.mtx:
        left[ch].append((at, iface))
    sent: dict[str, list[Wire]] = {name: [] for name in CHANNELS}
    for w in log.tx:
        if w.protocol not in sent:
            raise Refused(f'a frame of protocol {w.protocol} left the MAC, which no mailbox channel carries')
        sent[w.protocol].append(w)
    if log.tx and not log.mtx:
        raise Refused("the log has no KL_mbx egress (MTX) lines, so no frame's commit can be found")
    out = []
    for i, name in enumerate(CHANNELS):
        if len(left[i]) > len(by_ch[i]):
            raise Refused(f'{len(left[i])} {name} frames left KL_mbx after {len(by_ch[i])} commits on its channel')
        own = [(at, commit) for (at, iface), commit in zip(left[i], by_ch[i]) if iface == 0]
        if len(sent[name]) > len(own):
            raise Refused(f'{len(sent[name])} {name} frames left the MAC after {len(own)} left KL_mbx on interface 0')
        last = sent[name][-1].first if sent[name] else -1
        lost = [at for at, _ in own[len(sent[name]):] if at < last]   # only the last may still be on its way
        if lost:
            raise Refused(f'a {name} frame left KL_mbx on interface 0 at cycle {lost[0]} and never reached the MAC')
        stuck = [f'committed at cycle {at} never left KL_mbx' for at in by_ch[i][len(left[i]):] if at < drained]
        stuck += [f'that left KL_mbx at cycle {at} never reached the MAC' for at, _ in own[len(sent[name]):]
                  if at < drained]
        findings += [f'COMMITS: a {name} frame {words}' for words in stuck]
        for w, (out_at, at) in zip(sent[name], own):
            if w.first <= at or out_at <= at:
                raise Refused(f'a {name} frame left at cycle {w.first}, before its commit at {at}')
            if w.last <= out_at:
                raise Refused(f"a {name} frame's last byte left the MAC at cycle {w.last}, before it left KL_mbx at "
                              f'{out_at}')
            out.append((w, at))
    return out


def arms(log: Log, slot: int) -> list[tuple[int, int]]:
    """Every arm of one timer slot: its cycle and deadline."""
    return [(at, deadline) for at, value, deadline in log.tmr if (value >> 30) == TMR_ARM and (value & 0xFF) == slot]


def expiries(log: Log, slot: int, ms: Clock) -> list[tuple[int, int, int]]:
    """Every arm of one timer slot that expired: its cycle, its deadline, and its expiry, the cycle NOW_MS reached
    the deadline, or the arm itself when it had already (a zero delay, Milan v1.2 Table 5.50's lower end). An arm
    expires when no later write of the slot (an arm or a cancel, TMR_CMD) came before its expiry."""
    writes = [(at, value >> 30, deadline) for at, value, deadline in log.tmr if (value & 0xFF) == slot]
    out = []
    for n, (at, op, deadline) in enumerate(writes):
        due = ms.at(deadline)
        if op != TMR_ARM or due is None:
            continue
        due = max(due, at)
        if n + 1 == len(writes) or writes[n + 1][0] >= due:
            out.append((at, deadline, due))
    return out


def expired_arm(fired: list[tuple[int, int, int]], commit: int) -> tuple[int, int, int] | None:
    """The expiry a frame committed at `commit` left on: the slot's latest expiry by then."""
    found = None
    for arm in fired:
        if arm[2] > commit:
            break
        found = arm
    return found


def ends_late_enough(log: Log, findings: list[str], per_ms: int) -> None:
    """Every graded command's bound passed before the log ends, so an absent answer is an answer that never came."""
    end = log.ms[-1][0]
    for w in log.rx:
        bound = AECP_RESPONSE_MS if w.tag.startswith(AECP_TAG) else ACMP_TIMEOUT_MS
        if w.tag.startswith((BIND_TAG, UNBIND_TAG, AECP_TAG)) and w.first + bound * per_ms > end:
            findings.append(f'LOG: it ends {(end - w.first) / per_ms:.3f} ms after {w.tag}, inside its {bound:.0f} ms '
                            'bound')


def responses(log: Log, findings: list[str]) -> dict[int, list[Wire]]:
    """Each command received with the responses sent to it, by the command's id() (ANSWERS, in the module's
    docstring); a response to no open command, and a second final one, are findings."""
    pending: dict[tuple, list[Wire]] = {}
    given: dict[int, list[Wire]] = {}
    both = sorted([(w.last, 0, n, w) for n, w in enumerate(log.rx)] + [(w.first, 1, n, w) for n, w in
                                                                       enumerate(log.tx)], key=lambda e: e[:3])
    for _, sent, _, w in both:
        if w.protocol not in ('acmp', 'aecp') or (w.kind & 1) != sent:
            continue
        if not sent:
            pending.setdefault(w.transaction, []).append(w)
            continue
        waiting = pending.get(w.transaction)
        if not waiting:
            findings.append(f'{w.protocol.upper()}: the response at cycle {w.first} (type {w.kind}) answers no open '
                            'command')
            continue
        given.setdefault(id(waiting[0]), []).append(w)
        if w.protocol == 'acmp' or w.status != AECP_IN_PROGRESS:
            waiting.pop(0)
    return given


def graded_commands(log: Log, tag: str, kinds: tuple[int, ...], draws: int, findings: list[str], words: str,
                    ) -> list[Wire]:
    """The draws' commands of one tag, each of its kind; a count other than the draws is a finding."""
    found = [w for w in log.rx if w.tag.startswith(tag) and w.kind in kinds]
    if len(found) != draws:
        findings.append(f'{words}: the log carries {len(found)} of these commands, the run asked for {draws}')
    return found


def acmp(log: Log, findings: list[str], interfaces: int, commit_of: dict[int, int], given: dict[int, list[Wire]],
         draws: int) -> list[Path_]:
    """The ACMP paths (see the module's docstring), on interface 0."""
    ms = Clock(log)
    slot = ACMP_FIRST_SLOT_IFS * interfaces
    bind = Path_('acmp.bind_rx', 'Milan v1.2 Table 5.26, BIND_RX (CONNECT_RX_COMMAND): first byte in to the '
                 "response's last byte out", ACMP_TIMEOUT_MS)
    unbind = Path_('acmp.unbind_rx', 'Milan v1.2 Table 5.26, UNBIND_RX (DISCONNECT_RX_COMMAND): first byte in to the '
                   "response's last byte out", ACMP_TIMEOUT_MS)
    cause = Path_('acmp.bind_to_probe_tx', "the BIND_RX's first byte in to its PROBE_TX's last byte out", None)
    probe = Path_('acmp.probe_tx', 'Milan v1.2 Table 5.26, PROBE_TX: its commit to the handling of the '
                  'PROBE_TX_RESPONSE', ACMP_TIMEOUT_MS)
    egress = Path_('acmp.probe_tx.egress', "the PROBE_TX's commit to its last byte out", None)
    turn = Path_('acmp.probe_tx.turnaround', "the talker's turnaround: the command's last byte out to the "
                 "response's first byte in", None)
    ingress = Path_('acmp.probe_tx.ingress', "the response's last byte in to its handling (ACMP's timer arm)", None)
    entity = Path_('acmp.probe_tx.entity', "the transaction less the talker's turnaround: the entity's own part",
                   None)
    probes = [w for w in log.tx if w.protocol == 'acmp' and w.kind == PROBE_TX]
    answers = [w for w in log.rx if w.protocol == 'acmp' and w.kind == PROBE_TX_RESPONSE]
    binds = graded_commands(log, BIND_TAG, (BIND_RX,), draws, findings, 'ACMP: BIND_RX')
    unbinds = graded_commands(log, UNBIND_TAG, (UNBIND_RX,), draws, findings, 'ACMP: UNBIND_RX')
    for path, commands, name in ((bind, binds, 'BIND_RX'), (unbind, unbinds, 'UNBIND_RX')):
        for cmd in commands:
            resp = given.get(id(cmd))
            if not resp:
                findings.append(f'ACMP: the {name} {cmd.tag} (sequence_id {cmd.acmp_seq:#06x}) has no {name}_RESPONSE')
                continue
            if name == 'UNBIND_RX' and resp[0].status == SUCCESS and any(resp[0].talker):
                findings.append(f'ACMP: the UNBIND_RX_RESPONSE to {cmd.tag} (sequence_id {cmd.acmp_seq:#06x}) names '
                                f'the talker {resp[0].talker.hex()}, not zeros (Milan v1.2 Table 5.36)')
            if resp[0].status != SUCCESS:
                findings.append(f'ACMP: the {name}_RESPONSE to {cmd.tag} (sequence_id {cmd.acmp_seq:#06x}) carries '
                                f'status {resp[0].status}, not SUCCESS (IEEE 1722.1-2021 Table 8-3)')
            path.add(cmd.first, resp[0].last)
    for n, cmd in enumerate(binds):
        after = given[id(cmd)][0].last if id(cmd) in given else cmd.last
        until = binds[n + 1].first if n + 1 < len(binds) else None   # its own: before the next draw's bind
        own = [p for p in probes if p.first > after and (until is None or p.first < until)]
        if not own:
            findings.append(f'ACMP: the BIND_RX {cmd.tag} caused no PROBE_TX after its response and before the '
                            'next bind')
            continue
        if own[0].parties != cmd.parties:
            findings.append(f'ACMP: the PROBE_TX (sequence_id {own[0].acmp_seq:#06x}) after {cmd.tag} names other '
                            f'parties ({own[0].parties.hex()}) than the bind ({cmd.parties.hex()})')
        cause.add(cmd.first, own[0].last)
    slot_arms = arms(log, slot)
    starts = sorted(commit_of[id(p)] for p in probes)
    for p in probes:
        ans = [a for a in answers if a.transaction == p.transaction and a.first > p.last]
        if len(ans) != 1:
            findings.append(f'ACMP: the PROBE_TX (sequence_id {p.acmp_seq:#06x}) has '
                            f'{len(ans) or "no"} PROBE_TX_RESPONSE{"s" if ans else ""}')
            continue
        if ans[0].status != SUCCESS:
            findings.append(f'ACMP: the PROBE_TX_RESPONSE to sequence_id {p.acmp_seq:#06x} refuses it (status '
                            f'{ans[0].status}): no transaction succeeded')
            continue
        start = commit_of[id(p)]
        until = next((s for s in starts if s > start), None)   # the transaction ends before the next PROBE_TX
        window = [arm for arm in slot_arms if arm[0] > start and (until is None or arm[0] < until)]
        after = [arm for arm in window[1:] if arm[0] > ans[0].last]
        if not after:
            findings.append(f'ACMP: the PROBE_TX_RESPONSE to sequence_id {p.acmp_seq:#06x} was never handled')
            continue
        drawn = after[0][1] - ms.now(after[0][0])
        if not ACMP_NO_TK_MS - 1 <= drawn <= ACMP_NO_TK_MS:   # the pass may have read NOW_MS a millisecond before
            findings.append(f'ACMP: the PROBE_TX_RESPONSE to sequence_id {p.acmp_seq:#06x} was followed by an arm of '
                            f'{drawn} ms, not TMR_NO_TK ({ACMP_NO_TK_MS} ms): it was not handled as a success')
            continue
        handled = [after[0][0]]
        probe.add(start, handled[0])
        egress.cycles.append(p.last - start)
        turn.cycles.append(ans[0].first - p.last)
        ingress.cycles.append(handled[0] - ans[0].last)
        entity.cycles.append(handled[0] - start - (ans[0].first - p.last))
    extra = [a for a in answers if not any(p.transaction == a.transaction and p.last < a.first for p in probes)]
    for a in extra:
        findings.append(f'ACMP: a PROBE_TX_RESPONSE (sequence_id {a.acmp_seq:#06x}) answers no PROBE_TX')
    if len(probe.cycles) != draws:
        findings.append(f'ACMP: {len(probe.cycles)} PROBE_TX transactions graded ({len(probes)} sent), the run '
                        f'asked for {draws} draws, one a bind')
    return [bind, unbind, cause, probe, entity, egress, turn, ingress]


def aecp(log: Log, findings: list[str], given: dict[int, list[Wire]], draws: int,
         statuses: dict[str, int]) -> list[Path_]:
    """Each graded AEM or MVU command's response time (see the module's docstring), and per command; `statuses`
    the status each command's final response must carry, by its name in the tag."""
    total = Path_('aecp.response', "IEEE 1722.1-2021 9.2.1 (FR_NFR.md 3.4.1's 240 ms): an AEM or MVU command's "
                  "first byte in to its final response's last byte out", AECP_RESPONSE_MS)
    per: dict[str, Path_] = {}
    commands = graded_commands(log, AECP_TAG, tuple(AECP_RESPONSE_OF), draws, findings, 'AECP')
    interim = 0
    for cmd in commands:
        name = cmd.tag[len(AECP_TAG):].rsplit('-', 1)[0]
        if name not in statuses:
            raise Refused(f'the graded AEM command {cmd.tag} has no status stated for it (wire_scenario.AECP_COMMANDS)')
        resp = given.get(id(cmd), [])
        interim += sum(1 for r in resp if r.status == AECP_IN_PROGRESS)
        final = [r for r in resp if r.status != AECP_IN_PROGRESS]
        if not final:
            findings.append(f'AECP: the command {cmd.tag} (sequence_id {cmd.aecp_seq:#06x}) has no final response')
            continue
        if final[0].status != statuses[name]:
            findings.append(f'AECP: the final response to {cmd.tag} (sequence_id {cmd.aecp_seq:#06x}) carries status '
                            f'{final[0].status}, not the {statuses[name]} its scenario states (IEEE 1722.1-2021 '
                            'Table 7-170)')
        total.add(cmd.first, final[0].last)
        per.setdefault(name, Path_(f'aecp.response.{name}', 'the same, for one command', None)).cycles.append(
            final[0].last - cmd.first)
    if interim:
        findings.append(f'AECP: {interim} IN_PROGRESS answers to commands that change no face state')
    return [total, *per.values()]


def maap(log: Log, findings: list[str], interfaces: int, commit_of: dict[int, int], us: float) -> list[Path_]:
    """MAAP's timer-driven frames and intervals at the wire (see the module's docstring)."""
    ms = Clock(log)
    fired = expiries(log, MAAP_FIRST_SLOT_IFS * interfaces, ms)
    frames = [w for w in log.tx if w.protocol == 'maap' and w.kind in (MAAP_PROBE, MAAP_ANNOUNCE)]
    egress = Path_('maap.egress', "a timer-driven PROBE's or ANNOUNCE's millisecond to its first byte out, "
                   'under the 11 ms reserve (maap/README.md:43-46)', MAAP_RESERVE_MS)
    probe = Path_('maap.probe_interval', 'IEEE 1722-2016 B.3.4.2: consecutive PROBEs, first byte to first byte',
                  MAAP_PROBE_MS[1], low_ms=MAAP_PROBE_MS[0])
    announce = Path_('maap.announce_interval', 'IEEE 1722-2016 B.3.4.1: consecutive ANNOUNCEs, first byte to '
                     'first byte', MAAP_ANNOUNCE_MS[1], low_ms=MAAP_ANNOUNCE_MS[0])
    error = Path_('maap.interval_error', "an interval at the wire less its drawn value, in magnitude, under the "
                  '11 ms reserve', MAAP_RESERVE_MS)
    first = next((n for n, w in enumerate(frames) if w.kind == MAAP_ANNOUNCE), len(frames))
    if first != 1 + MAAP_PROBE_RETRANSMITS:
        findings.append(f'MAAP: {first} PROBEs before the first ANNOUNCE, not the first and its '
                        f'{MAAP_PROBE_RETRANSMITS} retransmissions (IEEE 1722-2016 Table B.8)')
    drawn: dict[int, int] = {}
    for n, w in enumerate(frames):
        if n == 0 and w.kind == MAAP_PROBE:
            continue   # the first PROBE follows the link (B.3.6.1), not a timer
        arm = expired_arm(fired, commit_of[id(w)])
        if arm is None:
            findings.append(f'MAAP: the frame at cycle {w.first} (type {w.kind}) left on no expired timer')
            continue
        egress.add(arm[2], w.first)
        drawn[id(w)] = arm[1] - ms.now(arm[0])
    for kind, path, clause, draw in ((MAAP_PROBE, probe, MAAP_PROBE_MS, MAAP_PROBE_DRAW_MS),
                                     (MAAP_ANNOUNCE, announce, MAAP_ANNOUNCE_MS, MAAP_ANNOUNCE_DRAW_MS)):
        same = [w for w in frames if w.kind == kind]
        for a, b in zip(same, same[1:]):
            gap = b.first - a.first
            path.cycles.append(gap)
            gap_ms = gap * us / 1000
            if not clause[0] < gap_ms < clause[1]:
                findings.append(f'{path.name}: {gap_ms:.3f} ms is not strictly inside {clause[0]:.0f} to '
                                f'{clause[1]:.0f} ms ({path.clause})')
            if id(b) not in drawn:
                continue
            d = drawn[id(b)]
            if not draw[0] <= d <= draw[1]:
                findings.append(f'MAAP: an interval drawn at {d} ms, outside the reserved {draw[0]} to {draw[1]} ms '
                                '(maap/README.md:44)')
            error.cycles.append(abs(gap - round(d * 1000 / us)))
    return [egress, probe, announce, error]


def adp(log: Log, findings: list[str], interfaces: int, commit_of: dict[int, int], us: float,
        announces: int) -> list[Path_]:
    """ADP's advertise period and each ENTITY_AVAILABLE's egress at the wire (see the module's docstring)."""
    ms = Clock(log)
    slot = ADP_FIRST_SLOT_IFS * interfaces
    fired = expiries(log, slot, ms)
    slot_arms = arms(log, slot)
    frames = [w for w in log.tx if w.protocol == 'adp' and w.kind == ADP_AVAILABLE]
    low = ADP_ADVERTISE_MS + ADP_DELAY_MS[0] - ADP_PHASE_MS
    high = ADP_ADVERTISE_MS + ADP_DELAY_MS[1] + ADP_CEILING_MS
    egress = Path_('adp.egress', "an ENTITY_AVAILABLE's delay millisecond to its first byte out, under "
                   "FR_NFR.md 3.4.1's 400 ms", ADP_CEILING_MS)
    period = Path_('adp.advertise_period', 'Milan v1.2 Table 5.50: consecutive ENTITY_AVAILABLEs, first byte to '
                   f'first byte, 5 to 9 s, graded inside {low:.0f} to {high:.0f} ms (two milliseconds\' phase '
                   "below, FR_NFR.md 3.4.1's 400 ms ceiling above)", high, strict_ms=ADP_PERIOD_STRICT_MS,
                   low_ms=low)
    for n, w in enumerate(frames):
        arm = expired_arm(fired, commit_of[id(w)])
        if arm is None:
            findings.append(f'ADP: the ENTITY_AVAILABLE at cycle {w.first} left on no expired timer')
            continue
        delay_range, ceiling = (ADP_STARTUP_DELAY_MS, ADP_STARTUP_CEILING_MS) if n == 0 else (ADP_DELAY_MS,
                                                                                              ADP_CEILING_MS)
        drawn = arm[1] - ms.now(arm[0])
        if not delay_range[0] <= drawn <= delay_range[1]:
            findings.append(f'ADP: a delay drawn at {drawn} ms, outside {delay_range[0]} to {delay_range[1]} ms '
                            '(Milan v1.2 Table 5.50, 5.6.3.5.2)')
        delay = w.first - arm[2]
        egress.add(arm[2], w.first)
        room = ceiling - delay * us / 1000
        egress.room_ms = room if egress.room_ms is None else min(egress.room_ms, room)
        if delay * us / 1000 >= ceiling:
            findings.append(f'adp.egress: {delay * us / 1000:.3f} ms is not under {ceiling} ms (FR_NFR.md 3.4.1)')
        nxt = next(((at, d) for at, d in slot_arms if at > arm[2]), None)   # the advertise timer, the same pass
        if nxt is None or (n + 1 < len(frames) and nxt[0] > frames[n + 1].first):
            findings.append(f'ADP: no advertise timer armed after the ENTITY_AVAILABLE at cycle {w.first} (Milan v1.2 '
                            '5.6.3.5.9)')
        elif nxt[1] - ms.now(nxt[0]) != ADP_ADVERTISE_MS:
            findings.append(f'ADP: the advertise timer after the ENTITY_AVAILABLE at cycle {w.first} is '
                            f'{nxt[1] - ms.now(nxt[0])} ms, not 5000 ms (Milan v1.2 Table 5.50)')
    for a, b in zip(frames, frames[1:]):
        gap = b.first - a.first
        period.cycles.append(gap)
        if not low <= gap * us / 1000 < high:
            findings.append(f'adp.advertise_period: {gap * us / 1000:.3f} ms is not inside {low} to {high} ms '
                            '(Milan v1.2 Table 5.50)')
    if announces > 1 and not period.cycles:
        findings.append('adp.advertise_period: no sample in a run to its second ANNOUNCE (Milan v1.2 Table 5.50)')
    quiet = (log.ms[-1][0] - frames[-1].first) * us / 1000 if frames else 0.0
    if quiet >= high:
        findings.append(f'adp.advertise_period: no ENTITY_AVAILABLE in the log\'s last {quiet:.3f} ms, past the '
                        f'{high} ms bound: the entity stopped advertising (Milan v1.2 Table 5.50)')
    return [egress, period]


def egress(log: Log, matched: list[tuple[Wire, int]]) -> list[Path_]:
    """Each protocol's commit to first and last byte out."""
    first = {n: Path_(f'egress.{n}.first', f"a {n} frame's commit to its first byte out", None) for n in CHANNELS}
    last = {n: Path_(f'egress.{n}.last', f"a {n} frame's commit to its last byte out", None) for n in CHANNELS}
    for w, at in matched:
        first[w.protocol].cycles.append(w.first - at)
        last[w.protocol].cycles.append(w.last - at)
    return [p for n in CHANNELS for p in (first[n], last[n]) if p.cycles]


def step_burst(log: Log, offer: Offer, k: int, last: list[int], per_ms: int) -> str | None:
    """What is wrong with a step's k-th burst, whose frames' last beats are `last`: it must be whole and in before
    its draw's command has ended, and have begun right before it."""
    tag = {'acmp': BIND_TAG, 'aecp': AECP_TAG}[offer.name]
    command = next((w for w in log.rx if w.tag.startswith(tag) and w.tag.endswith(f'-{k}')), None)
    if len(last) != offer.frames:
        return f'{len(last)} of its {offer.frames} frames were received'
    if command is None or max(last, default=0) > command.last:
        return "it was not in before its draw's command ended"
    if offer.begin < command.first - STEP_LEAD_MS * per_ms:
        return f"it began more than {STEP_LEAD_MS} ms before its draw's command"
    return None


def deadline_burst(log: Log, offer: Offer, last: list[int], fired: dict[int, int], lead: int,
                   findings: list[str]) -> dict[str, int]:
    """A triggered burst's counts: its arm expired with the whole burst in before that (expiries_met), expired sooner
    than the lead after the arm (short_arms), or never expired inside the log (unfired_arms); a burst that had its
    lead and missed its expiry is a finding."""
    due = fired.get(offer.at)
    if due is None:
        return dict(unfired_arms=1)
    met = len(last) == offer.frames and max(last, default=0) <= due
    short = due - offer.at < lead
    if not met and not short:
        findings.append(f'LOAD: the burst of load {offer.name} for the expiry at cycle {due} was not in before it '
                        f'({len(last)} of {offer.frames} frames received, the last at cycle {max(last, default=0)})')
    return dict(expiries_met=int(met), short_arms=int(short))


def loads(log: Log, findings: list[str], draws: int, plan: Plan, per_ms: int) -> dict[str, dict]:
    """Each load's queued, delivered and met counts against the plan (LOAD, in the module's docstring)."""
    ms = Clock(log)
    lead_of = {name: (slot, lead) for slot, lead, name in plan.triggers}
    fired = {slot: {at: due for at, _, due in expiries(log, slot, ms)} for slot, _, _ in plan.triggers}
    zero = dict(queued_offers=0, queued_frames=0, skipped=0, armed=0, delivered_offers=0, partial_offers=0,
                delivered_frames=0, expiries_met=0, short_arms=0, unfired_arms=0)
    out: dict[str, dict] = {name: dict(zero) for name in (*plan.steps, *lead_of)}
    numbered: dict[str, int] = {}
    for offer in log.offers:
        k = numbered[offer.name] = numbered.get(offer.name, -1) + 1
        slot = lead_of.get(offer.name, (None, 0))[0]
        if offer.name not in out or offer.trigger != slot:
            findings.append(f'LOAD: an offer of load {offer.name} by {offer.trigger} is not in the run\'s stimulus')
            out.setdefault(offer.name, dict(zero))
            continue
        last = log.received.get(f'load-{offer.name}-{k}', [])
        t = out[offer.name]
        t['queued_offers'] += 1
        t['queued_frames'] += offer.frames
        t['skipped'] += offer.skipped
        t['delivered_frames'] += len(last)
        t['delivered_offers'] += len(last) == offer.frames
        t['partial_offers'] += 0 < len(last) < offer.frames
        if len(last) > offer.frames:
            findings.append(f'LOAD: {len(last)} frames of offer {k} of load {offer.name} were received, '
                            f'{offer.frames} were queued')
        if slot is None:
            wrong = step_burst(log, offer, k, last, per_ms)
            if wrong:
                findings.append(f'LOAD: offer {k} of load {offer.name}: {wrong}')
        else:
            t['armed'] += 1
            for name, n in deadline_burst(log, offer, last, fired[slot], lead_of[offer.name][1], findings).items():
                t[name] += n
        for interface, skipped in enumerate(offer.skipped_on):
            if skipped and interface in offer.announced:
                findings.append(f'LOAD: {skipped} echoes of load {offer.name} skipped on interface {interface} at '
                                f'cycle {offer.at}, after its first ANNOUNCE left')
    for name, bursts in plan.steps.items():
        if out[name]['queued_offers'] != bursts or bursts != draws:
            findings.append(f"LOAD: {out[name]['queued_offers']} offers of load {name}, its stimulus has {bursts} for "
                            f'{draws} draws')
    for name, (slot, _) in lead_of.items():
        made = len(arms(log, slot))
        if out[name]['armed'] != made:
            findings.append(f"LOAD: {out[name]['armed']} offers of load {name} for {made} arms of timer slot {slot}")
        if not out[name]['expiries_met']:
            findings.append(f'LOAD: no expiry of timer slot {slot} met a burst of load {name}')
    delivered = sum(len(last) for tag, last in log.received.items() if tag.startswith('load-'))
    received = summary_count(log, 'rx_frames') + summary_count(log, 'bench_rx')
    if delivered + FRAMES_PER_DRAW * draws != received or len(log.rx) + log.bench_rx != received:
        findings.append(f'LOAD: {delivered} delivered load frames and {FRAMES_PER_DRAW} a draw ({draws} draws) are '
                        f'not the {received} frames the model received (SUMMARY rx_frames + bench_rx), or the log '
                        f'does not carry them all ({len(log.rx) + log.bench_rx})')
    return out


def required(draws: int, announces: int) -> dict[str, int]:
    """The samples every run must have, by path: one a draw, and the acquisition's and the announces' own."""
    probes = MAAP_PROBE_RETRANSMITS
    return {'acmp.bind_rx': draws, 'acmp.unbind_rx': draws, 'acmp.bind_to_probe_tx': draws, 'acmp.probe_tx': draws,
            'aecp.response': draws, 'maap.probe_interval': probes, 'maap.egress': probes + announces,
            'maap.announce_interval': announces - 1, 'maap.interval_error': probes + announces - 1, 'adp.egress': 1}


def grade(text: str, sys_hz: int, draws: int, interfaces: int = 1, announces: int = 1,
          plan: Plan = Plan()) -> tuple[dict, list[str]]:
    """The result and the findings; Refused when the log cannot be graded. `plan`: the run's stimulus (plan_of).
    Each graded AEM command's final status must be the scenario's (wire_scenario.aecp_statuses)."""
    import wire_scenario
    statuses = wire_scenario.aecp_statuses()
    log = parse(text, sys_hz)
    if not log.tally.endswith('failures: 0 =='):
        raise Refused(f'the model did not complete: {log.tally or "no tally"}')
    if log.ready is None:
        raise Refused('the firmware never reached its ready line')
    if draws < 1 or announces < 1:
        raise Refused(f'a run of {draws} draws to {announces} ANNOUNCEs shows nothing')
    us = clock(log, sys_hz)
    per_ms = sys_hz // 1000
    findings: list[str] = []
    phy = phy_poll(log, findings, per_ms)
    streamed = refuse_unadvertised(log)
    matched = matched_commits(log, findings, log.ms[-1][0] - DRAIN_MS * per_ms)
    commit_of = {id(w): at for w, at in matched}
    ends_late_enough(log, findings, per_ms)
    given = responses(log, findings)
    paths = acmp(log, findings, interfaces, commit_of, given, draws) + aecp(log, findings, given, draws, statuses) + \
        maap(log, findings, interfaces, commit_of, us) + adp(log, findings, interfaces, commit_of, us, announces)
    load = loads(log, findings, draws, plan, per_ms)
    streams = carried(log, findings, plan, us)
    for line in log.lines:
        findings += line.findings(plan.streams is not None)
    refused = summary_count(log, 'rx_stalls')
    if refused:
        findings.append(f'LINE: the datapath refused {refused} received beats: that wait is in no figure')
    if len(log.tx) + streamed != summary_count(log, 'tx_frames'):
        findings.append(f"LOG: {len(log.tx) + streamed} frames sent, the model counts "
                        f"{summary_count(log, 'tx_frames')} (SUMMARY tx_frames)")
    sent = len([w for w in log.tx if w.protocol == 'maap' and w.kind == MAAP_ANNOUNCE])
    if sent < announces:
        findings.append(f'MAAP: {sent} ANNOUNCEs left the MAC, the run asked for {announces}')
    rows = [p.row(us, log.mdio) for p in paths + egress(log, matched)]
    least = required(draws, announces)
    for r in rows:
        if r.get('bound_ms') is not None and r['n'] and r['max_ms'] >= r['bound_ms']:
            findings.append(f"{r['path']}: {r['max_ms']} ms is not under {r['bound_ms']} ms ({r['clause']})")
        if r['n'] < least.get(r['path'], 0):
            findings.append(f"{r['path']}: {r['n'] or 'no'} sample{'s' if r['n'] != 1 else ''}, the run must have "
                            f"{least[r['path']]}")
    result = dict(sys_hz=sys_hz, us_per_cycle=us, ready_ms=round(log.ready * us / 1000, 3), draws=draws,
                  interfaces=interfaces, announces=announces, rx_frames=len(log.rx), tx_frames=len(log.tx),
                  stream_frames=streamed, phy=phy,
                  bench_rx_frames=log.bench_rx, bench_tx_frames=log.bench_tx,
                  simulated_ms=log.ms[-1][1], summary=log.summary, load=dict(sorted(load.items())), streams=streams,
                  line={x.name: dict(frames=x.frames, back_to_back=x.close) for x in log.lines}, rows=rows)
    return result, findings


def table(result: dict) -> str:
    """The figures as a Markdown table, in microseconds and milliseconds."""
    out = ['| Path | N | min us | mean us | max us | min ms | mean ms | max ms | bound ms | margin ms | in a poll | '
           'Verdict |',
           '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|']
    for r in result['rows']:
        if not r['n']:
            continue
        out.append(f"| `{r['path']}` | {r['n']} | {r['min_us']:.3f} | {r['mean_us']:.3f} | {r['max_us']:.3f} | "
                   f"{r['min_ms']:.4f} | {r['mean_ms']:.4f} | {r['max_ms']:.4f} | "
                   f"{r['bound_ms'] if r['bound_ms'] is not None else '-'} | {r.get('margin_ms', '-')} | "
                   f"{r.get('in_a_poll', '-')} | {r.get('verdict', '-')} |")
    strict = [f"`{r['path']}`: {r['strict_margin_ms']} ms to {r['strict_ms']:.0f} ms"
              for r in result['rows'] if r.get('strict_margin_ms') is not None]
    loads = '; '.join(
        f"{name}: queued {t['queued_offers']} offers ({t['armed']} by a timer's arm), {t['queued_frames']} frames, "
        f"{t['skipped']} echoes skipped; delivered (reached the MAC or the bench inside the run) "
        f"{t['delivered_offers']} offers whole, {t['partial_offers']} in part, {t['delivered_frames']} frames"
        + (f"; expiries met {t['expiries_met']} ({t['short_arms']} armed sooner than the lead, {t['unfired_arms']} "
           'that did not expire inside the log)' if t['armed'] else '')
        for name, t in result['load'].items()) or 'none'
    strict_text = ', '.join(strict) or 'none'
    streams = '; '.join(f"{s['stream_id']}: {s['frames']} frames of {'/'.join(map(str, s['octets']))} octets, "
                        f"one every {s['mean_interval_us']} us (longest {s['longest_interval_us']} us)"
                        for s in result['streams']) or 'none'
    line = ', '.join(f"{name} {x['frames']} frames, {x['back_to_back']} back to back"
                     for name, x in result['line'].items())
    phy = result['phy']
    polled = (f"{phy['polls']} polls, {phy['frames']} MDIO frames, the longest {phy['longest_frame_us']} us, a poll "
              f"every {' to '.join(map(str, phy['period_ms']))} ms, the link published up at {phy['link_up_ms']} ms")
    return '\n'.join(out) + (f"\n\nFor information, the distance to the two timers' nominal sum: {strict_text}."
                              f"\n\nLoad: {loads}.\n\nThe entity's streams: {streams}.\n\nThe line at 1 Gb/s: {line}."
                              f"\n\nThe PHY: {polled}.\n\nSimulated {result['simulated_ms']} ms.\n")


def main(argv: list[str]) -> int:
    """wire_grade.py <log> <sys_hz> <draws> <interfaces> <announces> <stimulus> <streams, JSON> [<result.json>]"""
    text = Path(argv[0]).read_text()
    try:
        result, findings = grade(text, int(argv[1]), int(argv[2]), int(argv[3]), int(argv[4]),
                                 plan_of(Path(argv[5]).read_text(), json.loads(argv[6])))
    except Refused as why:
        print(f'REFUSED: {why}')
        return 2
    if len(argv) > 7:
        Path(argv[7]).write_text(json.dumps(dict(result, findings=findings), indent=1) + '\n')
    print(table(result), end='')
    for line in findings:
        print('FINDING', line)
    print(f"ctrl_wire_timing grade: {len(findings)} finding(s), {result['draws']} draws")
    return 1 if findings else 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
