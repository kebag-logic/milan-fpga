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
interfaces (RXB, TXB) are load and presence, and the length of each frame sent
(ANSWERS).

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
entity sends answers one command received before it and still open, and each
of the draws' commands is answered once. A load's command may go unanswered:
KL_mbx admits what its token buckets admit, so its absence shows nothing.
Every AVTP control frame sent, on any interface, must be as long as its
control_data_length says, or padded to 60 octets, and that length must be the
standard's for the frame's type (CONTROL_OCTETS): a frame cut short is a
finding, also when it says that it is short. An AECP frame is held to the
least of its type (AECP_OCTETS), not to its exact length; only a SUCCESS
GET_AVB_INFO response is held to the length its msrp_mappings_count gives.

DRAWS. The draws' frames as received, in order, are the stimulus's own, tag
and bytes (Plan.commands), so no tag can name a command that was never sent.
The AEM and MVU commands are AECP_ROWS in turn, by name, message_type and
every byte from the command_type on, and a SUCCESS response to one is no
shorter than its row says: this table is the grader's own, so a scenario that sent
another command would not be graded as this one.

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

LOAD. The bursts a run was asked for against the ones it got: wire_load.py's,
whose docstring explains them.

Exit codes of main(): 0 a pass, 1 a finding, 2 a refusal.
"""
from __future__ import annotations

import bisect
import json
import re
import statistics
import sys
from collections import Counter
from dataclasses import dataclass, field
from itertools import zip_longest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from wire_load import loads  # noqa: E402  the bursts, graded
from wire_log import (  # noqa: E402  the log, read
    ADP_AVAILABLE, AECP_TAG, BIND_RX, BIND_TAG, DRAIN_MS, LEAST_OCTETS, MAAP_ANNOUNCE, MAAP_PROBE, PROBE_TX,
    PROBE_TX_RESPONSE, UNBIND_RX, UNBIND_TAG, Clock, Log, Plan, Refused, Wire, advertised, arms, clock, expiries, parse,
    plan_of, summary_count)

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
#: The nominal sum of Milan v1.2 Table 5.50's two timers at its upper end, 5 s and 4 s, no limit at the wire: the
#: distance to it is published beside the graded bound's margin.
ADP_PERIOD_STRICT_MS = float(ADP_ADVERTISE_MS + ADP_DELAY_MS[1])
#: Milan v1.2 5.5.3.5.18: TMR_NO_TK, which the listener arms on a PROBE_TX_RESPONSE of status SUCCESS, in ms.
ACMP_NO_TK_MS = 10_000
#: IEEE 1722-2016 Table B.8: the PROBEs an acquisition sends after its first, before its ANNOUNCE.
MAAP_PROBE_RETRANSMITS = 3
#: How far a stream's mean interval may be from its class A interval: the media clock's trim, in parts per million.
STREAM_PPM = 200
#: The word the poll publishes for the bench's PHY (ctrl_plat_phy.h): link up, 1000 Mb/s (2 at bits 2:1), full duplex.
LINK_1000_FULL = 1 | 2 << 1 | 1 << 3
PHY_HEADER = Path(__file__).resolve().parents[3] / 'sw/firmware/ctrl/plat/ctrl_plat_phy.h'
#: ACMP and AECP status SUCCESS (IEEE 1722.1-2021 Table 8-3, Table 7-170).
SUCCESS = 0
#: The mailbox channels (sw/mailbox/mailbox.yaml), by index, and the protocol each one carries at the wire.
CHANNELS = ('adp', 'acmp', 'aecp', 'maap', 'srp')
#: AECP message types (IEEE 1722.1-2021 Table 9-1): AEM and vendor-unique (Milan's MVU) commands and responses.
AECP_RESPONSE_OF = {0: 1, 6: 7}
#: AECP status IN_PROGRESS (IEEE 1722.1-2021 Table 7-170; the firmware's AECP_IN_PROGRESS, aecp.h).
AECP_IN_PROGRESS = 9
#: The AEM and MVU commands the draws send in turn, the grader's own statement of them: each one's name in its tag, its
#: message_type, its bytes from the command_type (an MVU's protocol_id) to its end, and the least octets of a frame
#: that answers it with SUCCESS, its fixed fields whole.
AECP_ROWS = (
    # READ_DESCRIPTOR of ENTITY 0 (7.4.5.1); its answer the configuration_index and the 312 octets of 7.2.1 (7.4.5.2)
    ('read_descriptor_entity', 0, '0004' '0000' '0000' '0000' '0000', 26 + 12 + 4 + 312),
    ('get_configuration', 0, '0007' '0000' '0000', 26 + 12 + 4),   # 7.4.8
    # GET_COUNTERS of AVB_INTERFACE 0 (7.4.42.1); its answer the descriptor, counters_valid and 32 counters (7.4.42.2)
    ('get_counters', 0, '0029' '0009' '0000', 26 + 12 + 4 + 4 + 128),
    # GET_AVB_INFO of AVB_INTERFACE 0 (7.4.40.1); its answer before its msrp_mappings (7.4.40.2)
    ('get_avb_info', 0, '0027' '0009' '0000', 26 + 12 + 4 + 16),
    # GET_NAME of ENTITY 0's entity_name (7.4.18.1); its answer the same four fields and the 64 octets of a name
    ('get_name', 0, '0011' '0000' '0000' '0000' '0000', 26 + 12 + 8 + 64),
    # Milan's vendor-unique GET_MILAN_INFO (Milan v1.2 5.4.4.1); its answer the version, features and certification
    ('mvu_get_milan_info', 6, '001bc50ac100' '0000' '0000', 26 + 10 + 8 + 2 + 12),
)
#: The octets of a control frame the entity sends, its padding apart: the standard's own, held against the frame's
#: control_data_length, so that a frame cut short cannot pass by saying so. ACMP's, MAAP's and ADP's PDUs have one
#: length each.
CONTROL_OCTETS = {
    'acmp': 14 + 56,   # Milan v1.2 5.5.2.2
    'maap': 26 + 16,   # IEEE 1722-2016 B.2.1
    'adp': 26 + 56,    # IEEE 1722.1-2021 6.2.2.6
}
#: An AECP frame's least: its controller, sequence_id and command_type (IEEE 1722.1-2021 9.2.2, 9.3.2); and a SUCCESS
#: response's, by its message_type and command, for the commands of AECP_ROWS.
AECP_LEAST = 26 + 12
AECP_OCTETS = {(AECP_RESPONSE_OF[kind], bytes.fromhex(body)[:8 if kind >= 6 else 2]): octets
               for _, kind, body, octets in AECP_ROWS}
GET_AVB_INFO = b'\x00\x27'
#: The firmware's timer slots (ctrl_app.h): ADP's run of MBX_N_IF slots from 0, then ACMP's, then MAAP's.
ADP_FIRST_SLOT_IFS = 0
ACMP_FIRST_SLOT_IFS = 1
MAAP_FIRST_SLOT_IFS = 2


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


def asked(log: Log, findings: list[str], plan: Plan) -> None:
    """The draws' frames as received against the stimulus's, and the AECP ones against AECP_ROWS (DRAWS, in the
    module's docstring)."""
    got = [(w.tag, w.data) for w in log.rx if w.tag.startswith((BIND_TAG, UNBIND_TAG, AECP_TAG))]
    for n, (want, have) in enumerate(zip_longest(plan.commands, got)):
        if want != have:
            tags = [frame[0] if frame else 'none' for frame in (have, want)]
            findings.append(f"DRAWS: frame {n} received of the draws is {tags[0]}, the run's stimulus sends {tags[1]} "
                            f"there{', of other bytes' if tags[0] == tags[1] else ''}")
            break
    for k, w in enumerate(w for w in log.rx if w.tag.startswith(AECP_TAG)):
        name, kind, body, _ = AECP_ROWS[k % len(AECP_ROWS)]
        if (w.tag, w.kind, w.data[36:w.declared].hex()) != (f'{AECP_TAG}{name}-{k}', kind, body):
            findings.append(f'DRAWS: draw {k} sends {w.tag}, a command of type {w.kind} and bytes '
                            f'{w.data[36:w.declared].hex()}, not {name} ({kind}, {body})')


def cut_frames(log: Log, findings: list[str]) -> None:
    """Every AVTP control frame sent, on every interface, as long as it says, or padded, and as long as the standard
    has its type (ANSWERS, in the module's docstring)."""
    for w in (*log.tx, *log.bench):
        if w.protocol == 'srp':
            continue
        name = f'LOG: the {w.protocol} frame on interface {w.interface} at cycle {w.first} (type {w.kind})'
        if len(w.data) < 18:
            findings.append(f'{name} is {len(w.data)} octets long, so it ends before its control_data_length does')
            continue
        if not w.declared <= len(w.data) <= max(w.declared, LEAST_OCTETS):
            findings.append(f'{name} is {len(w.data)} octets long, its control_data_length gives it {w.declared}')
        if w.protocol == 'aecp':
            least = AECP_OCTETS.get((w.kind, w.command), AECP_LEAST) if w.status == SUCCESS else AECP_LEAST
            if w.declared < least:
                findings.append(f'{name} holds {w.declared} octets, a whole one {least} or more')
            elif w.status == SUCCESS and w.command == GET_AVB_INFO:
                mappings = int.from_bytes(w.data[56:58])   # msrp_mappings_count, each mapping four octets (Table 7-149)
                if w.declared != 58 + 4 * mappings:
                    findings.append(f'{name} holds {w.declared} octets, its msrp_mappings_count of {mappings} gives '
                                    f'it {58 + 4 * mappings}')
        elif w.declared != CONTROL_OCTETS.get(w.protocol, w.declared):
            findings.append(f'{name} holds {w.declared} octets, a whole one {CONTROL_OCTETS[w.protocol]}')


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
    period = Path_('adp.advertise_period', f"this project's {low:.0f} to {high:.0f} ms, consecutive "
                   "ENTITY_AVAILABLEs, first byte to first byte: the 5 to 9 s that Milan v1.2 Table 5.50's two timers "
                   "sum to, two milliseconds' phase below and FR_NFR.md 3.4.1's 400 ms ceiling above", high,
                   strict_ms=ADP_PERIOD_STRICT_MS, low_ms=low)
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
            findings.append(f'adp.advertise_period: {gap * us / 1000:.3f} ms is not inside {low} to {high} ms, '
                            "this project's limits around Milan v1.2 Table 5.50's timers")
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


def required(draws: int, announces: int) -> dict[str, int]:
    """The samples every run must have, by path: one a draw, and the acquisition's and the announces' own."""
    probes = MAAP_PROBE_RETRANSMITS
    commands = Counter(AECP_ROWS[k % len(AECP_ROWS)][0] for k in range(draws))
    return {**{f'aecp.response.{name}': n for name, n in commands.items()},
            'acmp.bind_rx': draws, 'acmp.unbind_rx': draws, 'acmp.bind_to_probe_tx': draws, 'acmp.probe_tx': draws,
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
    asked(log, findings, plan)
    cut_frames(log, findings)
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
    have = {r['path']: r['n'] for r in rows}
    findings += [f"{path}: {have.get(path) or 'no'} sample{'s' if have.get(path) != 1 else ''}, the run must have {n}"
                 for path, n in required(draws, announces).items() if have.get(path, 0) < n]
    for r in rows:
        if r.get('bound_ms') is not None and r['n'] and r['max_ms'] >= r['bound_ms']:
            findings.append(f"{r['path']}: {r['max_ms']} ms is not under {r['bound_ms']} ms ({r['clause']})")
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
