# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""wire_main.cpp's log as the grader reads it (#665, #868): the frames, the streams, the loads' offers, the two
directions of the line, and what a run was asked for: the draws' commands and every burst's bytes, read from its
stimulus and never from the model. What a log is refused for on its own is here: a frame whose length is not its
own, a stream frame with no header, a clock that is shifted, a log that is cut; and so is a stimulus that offers a
load it defines empty. What the grade finds in a log is wire_grade.py's, whose docstring explains both."""
from __future__ import annotations

import bisect
from array import array
from dataclasses import dataclass, field

#: The line: 1 Gb/s in nanoseconds an octet, eight octets a beat, the least frame before its FCS, and the octets
#: between two frames (preamble 7, start delimiter 1, FCS 4, inter-frame gap 12: IEEE 802.3-2022 3.2.1, 3.2.2, Table
#: 4-2). A stamp falls on a datapath edge, two bus cycles apart, at each end.
NS_PER_OCTET, BEAT_OCTETS, LEAST_OCTETS, GAP_OCTETS, STAMP_SLACK = 8, 8, 60, 7 + 1 + 4 + 12, 4
#: AVTP control subtypes (IEEE 1722-2016 Table 6; IEEE 1722.1-2021 Table B.1).
SUBTYPES = {0xFA: 'adp', 0xFB: 'aecp', 0xFC: 'acmp', 0xFE: 'maap'}
#: ACMP message types (IEEE 1722.1-2021 Table 8-1; Milan v1.2 5.5.2 renames CONNECT_RX as BIND_RX).
PROBE_TX, PROBE_TX_RESPONSE, BIND_RX, BIND_RX_RESPONSE, UNBIND_RX, UNBIND_RX_RESPONSE = 0, 1, 6, 7, 8, 9
GET_RX_STATE = 10
#: MAAP message types (IEEE 1722-2016 Table B.4); ADP's (IEEE 1722.1-2021 Table 6-1).
MAAP_PROBE, MAAP_ANNOUNCE = 1, 3
ADP_AVAILABLE = 0
#: TMR_CMD's fields (sw/mailbox/mailbox.yaml): SLOT [7:0], OP [31:30], 1 an arm.
TMR_ARM = 1
#: The stimulus's tags: the graded commands (wire_scenario.py).
BIND_TAG, UNBIND_TAG, AECP_TAG = 'acmp-bind-', 'acmp-unbind-', 'aecp-'
#: The longest a commit may still be on its way to the MAC when the log ends, in ms.
DRAIN_MS = 10


class Refused(Exception):
    """The log cannot be graded: the grade would rest on something it cannot trust."""


@dataclass
class Wire:
    """One frame at the MAC boundary."""
    first: int
    last: int
    data: bytes
    tag: str = '-'
    interface: int = 0

    @property
    def protocol(self) -> str:
        """The protocol the frame carries: the AVTP control subtype, or MSRP and MVRP as srp."""
        ethertype = int.from_bytes(self.data[12:14], 'big')
        if ethertype == 0x22F0:
            return SUBTYPES.get(int.from_bytes(self.data[14:15], 'big'), 'avtp')
        return {0x22EA: 'srp', 0x88F5: 'srp'}.get(ethertype, f'0x{ethertype:04x}')

    @property
    def kind(self) -> int:
        """An AVTP control frame's message_type (IEEE 1722-2016 Figure 9: the low nibble of byte 15); 0 when the frame
        ends before it, which cut_frames finds."""
        return int.from_bytes(self.data[15:16], 'big') & 0x0F

    @property
    def acmp_seq(self) -> int:
        """An ACMP frame's sequence_id (IEEE 1722.1-2021 8.2.1.18)."""
        return int.from_bytes(self.data[62:64], 'big')

    @property
    def aecp_seq(self) -> int:
        """An AECP frame's sequence_id (IEEE 1722.1-2021 9.2.2.9)."""
        return int.from_bytes(self.data[34:36], 'big')

    @property
    def parties(self) -> bytes:
        """An ACMP frame's controller, talker, listener and both unique ids (IEEE 1722.1-2021 8.2.1)."""
        return self.data[26:54]

    @property
    def talker(self) -> bytes:
        """An ACMP frame's talker_entity_id and talker_unique_id (IEEE 1722.1-2021 8.2.1)."""
        return self.data[34:42] + self.data[50:52]

    @property
    def transaction(self) -> tuple:
        """What a response repeats of its command (see ANSWERS in the module's docstring)."""
        d = self.data
        if self.protocol == 'acmp':
            pair = self.kind & ~1
            same = d[26:34] + d[42:50] + d[52:54] if pair in (UNBIND_RX, GET_RX_STATE) else self.parties
            return 'acmp', pair, same, d[62:64]
        controller = d[0:6] if self.kind & 1 else d[6:12]
        return 'aecp', self.kind & ~1, controller, d[18:36], self.command

    @property
    def command(self) -> bytes:
        """An AECP frame's command: its command_type, the unsolicited bit with it, or an MVU's protocol_id and
        command_type (IEEE 1722.1-2021 9.3.2.3; Milan v1.2 5.4.4.1)."""
        return self.data[36:44] if self.kind >= 6 else self.data[36:38]

    @property
    def status(self) -> int:
        """An AVTP control frame's status (the five bits above control_data_length); 0 when the frame ends before
        it, which cut_frames finds."""
        return int.from_bytes(self.data[16:17], 'big') >> 3

    @property
    def declared(self) -> int:
        """The octets an AVTP control frame's control_data_length gives it (IEEE 1722-2016 Figure 9): the two
        addresses, the EtherType, the 12 octets to the end of stream_id, and that many more."""
        return 26 + (int.from_bytes(self.data[16:18], 'big') & 0x7FF)


@dataclass(frozen=True)
class Record:
    """One record of a load as its stimulus defines it: a frame, or (`patch` given) an echo of its interface's newest
    ANNOUNCE, sent back with bytes of its own."""
    interface: int
    data: bytes = b''
    patch: tuple[tuple[int, bytes], ...] | None = None


@dataclass
class Offer:
    """One LOAD line: a load's offer as the model queued it (wire_main.cpp)."""
    begin: int
    name: str
    frames: int
    skipped: int
    at: int
    trigger: int | None
    skipped_on: list[int]
    #: Each interface's newest ANNOUNCE sent when the offer was queued (the log's order is the model's).
    announced: dict[int, bytes]

    def due(self, records: tuple[Record, ...]) -> tuple[list[list[bytes]], list[int]]:
        """What the load's definition makes of this offer, by interface: its frames in order, an echo's made from
        the interface's newest ANNOUNCE, and how many echoes had none to answer."""
        frames: list[list[bytes]] = [[] for _ in self.skipped_on]
        skipped = [0] * len(self.skipped_on)
        for r in records:
            if r.patch is None:
                frames[r.interface].append(r.data)
            elif r.interface not in self.announced:
                skipped[r.interface] += 1
            else:
                echo = bytearray(self.announced[r.interface])
                for at, new in r.patch:
                    echo[at:at + len(new)] = new
                frames[r.interface].append(bytes(echo))
        return frames, skipped


@dataclass(frozen=True)
class Plan:
    """What a run was asked for, read from its stimulus (plan_of): each step load's bursts, each trigger's slot, lead
    and load, for a loaded run the streams it must carry (wire_build.expected_streams), each load's records, the
    draws' frames in order, by tag, and those that waited for a PHY poll, with the cycles waited after its start."""
    steps: dict[str, int] = field(default_factory=dict)
    triggers: tuple[tuple[int, int, str], ...] = ()
    streams: dict[str, int] | None = None
    records: dict[str, tuple[Record, ...]] = field(default_factory=dict)
    commands: tuple[tuple[str, bytes], ...] = ()
    waits: tuple[tuple[str, int], ...] = ()


#: The one frame an echo answers, as wire_scenario writes its selector: an ANNOUNCE (IEEE 1722-2016 Table B.4).
ECHO_OF = '12:22,13:f0,14:fe,15:03'


def record_of(item: str) -> Record:
    """One defload item: <if>/<hex>, or <if>/echo/<selector>/<off>=<hex>..., refused when it echoes another frame."""
    interface, what, *rest = item.split('/')
    if what != 'echo':
        return Record(int(interface), bytes.fromhex(what))
    if rest[:1] != [ECHO_OF]:
        raise Refused(f'a load echoes the frames {rest[:1]}, not an ANNOUNCE ({ECHO_OF})')
    patches = (p.split('=') for p in rest[1:])
    return Record(int(interface), patch=tuple((int(at), bytes.fromhex(new)) for at, new in patches))


def plan_of(script: str, streams: dict[str, int]) -> Plan:
    """The plan of a stimulus (wire_scenario.script): its load steps by name, its onarm triggers, each load's
    records, the draws' frames and their waits for a poll; refused when a load it offers holds no record."""
    steps: dict[str, int] = {}
    triggers, records, commands, waits, place = [], {}, [], [], None
    for w in map(str.split, script.splitlines()):
        if w and w[0] == 'load':
            steps[w[1]] = steps.get(w[1], 0) + 1
        elif w and w[0] == 'onarm':
            triggers.append((int(w[1]), int(w[2]), w[3]))
        elif w and w[0] == 'defload':
            records[w[1]] = tuple(map(record_of, w[2:]))
        elif w and w[0] == 'frame':
            commands.append((w[2], bytes.fromhex(w[3])))
            waits += [] if place is None else [(w[2], place)]
            place = None
        elif w and w[:2] == ['wait', 'poll']:
            place = 0
        elif w and w[:2] == ['wait', 'cycles'] and place is not None:
            place += int(w[2])
    for name in (*steps, *(name for _, _, name in triggers)):
        if not records.get(name):
            raise Refused(f'the stimulus offers load {name}, whose definition holds no record')
    return Plan(steps, tuple(triggers), streams if steps or triggers else None, records, tuple(commands), tuple(waits))


@dataclass
class Stream:
    """One of the entity's streams at the MAC: its header's identity as a Talker Advertise states it, its first
    frame's cycle, and each frame's first beat, with every other octets value and gap in sequence_num seen."""
    identity: bytes
    begin: int
    starts: array = field(default_factory=lambda: array('Q'))
    octets: set[int] = field(default_factory=set)
    sequence: int | None = None
    gaps: int = 0


class Line:
    """One direction of the line, measured from the stamps (see THE LINE in the module's docstring)."""

    def __init__(self, name: str) -> None:
        self.name, self.per_octet = name, 0.0
        self.earliest = float('-inf')
        self.frames = self.close = 0
        self.off_rate: list[str] = []
        self.short_gap: list[str] = []

    def clocked(self, ns_per_cycle: float) -> None:
        """The bus clock the stamps count, before the first frame."""
        self.per_octet = NS_PER_OCTET / ns_per_cycle

    def frame(self, first: int, last: int, octets: int) -> None:
        """One frame's stamps against the line rate and the frame before it."""
        self.frames += 1
        beats = (octets + BEAT_OCTETS - 1) // BEAT_OCTETS
        takes = (beats - 1) * BEAT_OCTETS * self.per_octet
        if abs(last - first - takes) > STAMP_SLACK:
            self.off_rate.append(f'the frame of {octets} octets at cycle {first} spans {last - first} cycles, '
                                 f'{takes:.0f} at 1 Gb/s')
        if first < self.earliest - STAMP_SLACK:
            self.short_gap.append(f'the frame at cycle {first} starts {self.earliest - first:.0f} cycles before the '
                                  'one before it and its gap have passed')
        self.close += abs(first - self.earliest) <= STAMP_SLACK
        self.earliest = max(first, self.earliest) + (max(octets, LEAST_OCTETS) + GAP_OCTETS) * self.per_octet

    def findings(self, busy: bool) -> list[str]:
        """The first of each kind of fault with its count, and, on a line that must be busy, no frames back to back."""
        out = [f'LINE: {self.name}: {len(faults)} of {self.frames} frames {what}: {faults[0]}' for what, faults in (
            ('off 1 Gb/s', self.off_rate), ('closer than the gap', self.short_gap)) if faults]
        if busy and not self.close:
            out.append(f'LINE: {self.name}: no two frames back to back in a loaded run, so its gap was never measured')
        return out


def advertised(data: bytes) -> list[bytes]:
    """The stream each Talker Advertise of an MSRPDU declares: its stream_id, destination address and VLAN, the
    first 16 bytes of FirstValue (IEEE 802.1Q-2018 35.2.2.8; AttributeType 1), one value a vector as lwSRP packs
    it. A Message carries its AttributeType, its value's length, its list's length (35.2.2.3 to 35.2.2.5) and its
    vectors up to an EndMark: a VectorHeader, whose low 13 bits count the values, FirstValue, and an octet for every
    three values (10.8.1.2)."""
    out: list[bytes] = []
    at = 15   # past the two addresses, the EtherType and ProtocolVersion
    while data[12:14] == b'\x22\xea' and at + 4 <= len(data) and data[at]:
        size = int.from_bytes(data[at + 2:at + 4], 'big')
        vector, end = at + 4, at + 4 + size
        while data[at] == 1 and vector + 2 + data[at + 1] <= end:
            values = int.from_bytes(data[vector:vector + 2], 'big') & 0x1FFF
            if not values:
                break
            out.append(data[vector + 2:vector + 18])
            vector += 2 + data[at + 1] + (values + 2) // 3
        at = end
    return out


def is_announce(data: bytes) -> bool:
    """A MAAP ANNOUNCE (IEEE 1722-2016 Table B.4): the AVTP control EtherType, subtype 0xFE, message_type 3."""
    return data[12:15] == b'\x22\xf0\xfe' and int.from_bytes(data[15:16], 'big') & 0x0F == MAAP_ANNOUNCE


@dataclass
class Log:
    """The parsed log."""
    ms: list[tuple[int, int]] = field(default_factory=list)
    rx: list[Wire] = field(default_factory=list)
    tx: list[Wire] = field(default_factory=list)
    #: The frames sent on the interfaces that have no datapath, at the bench's KL_mbx boundary (TXB).
    bench: list[Wire] = field(default_factory=list)
    bench_rx: int = 0
    bench_tx: int = 0
    streams: dict[int, Stream] = field(default_factory=dict)
    lines: tuple[Line, Line] = field(default_factory=lambda: (Line('received'), Line('sent')))
    txc: list[tuple[int, int]] = field(default_factory=list)
    mtx: list[tuple[int, int, int]] = field(default_factory=list)
    tmr: list[tuple[int, int, int]] = field(default_factory=list)
    offers: list[Offer] = field(default_factory=list)
    #: Each tag's frames received whole, at the MAC (RXW) or at the bench's KL_mbx boundary (RXB).
    received: dict[str, list[Wire]] = field(default_factory=dict)
    #: The PHY's side (split_phy.hpp): each MDIO frame's first and last cycle, address and register, the last cycles of
    #: those that write, and each word the firmware published to milan_mac_link_status.
    mdio: list[tuple[int, int, int, int]] = field(default_factory=list)
    mdio_writes: set[int] = field(default_factory=set)
    published: list[tuple[int, int]] = field(default_factory=list)
    ready: int | None = None
    summary: str = ''
    tally: str = ''


def whole(octets: str, data: str) -> bytes:
    """A logged frame's bytes, refused when the line's own count is another."""
    if len(data) != 2 * int(octets):
        raise Refused(f'a frame logged as {octets} octets carries {len(data) // 2}')
    return bytes.fromhex(data)


def parse(text: str, sys_hz: int) -> Log:
    """Every line the grade reads; others (UART, CSRW, CSRR, MARK) are kept out."""
    log = Log()
    announced: dict[int, bytes] = {}
    for line in log.lines:
        line.clocked(1e9 / sys_hz)
    for line in text.splitlines():
        w = line.split()
        if not w:
            continue
        if w[0] == 'TXS':
            sent = log.streams.get(int(w[3]))
            if sent is None:
                raise Refused(f'a frame of stream {w[3]} with no STREAM line before it: {line[:80]}')
            sent.starts.append(int(w[1]))
            sent.octets.add(int(w[4]))
            sent.gaps += sent.sequence is not None and int(w[5]) != (sent.sequence + 1) & 0xFF
            sent.sequence = int(w[5])
            log.lines[1].frame(int(w[1]), int(w[2]), int(w[4]))
        elif w[0] == 'STREAM':
            head = bytes.fromhex(w[3])
            log.streams[int(w[2])] = Stream(head[22:30] + head[0:6] + bytes((head[14] & 0x0F, head[15])), int(w[1]))
        elif w[0] == 'MS':
            log.ms.append((int(w[1]), int(w[2])))
        elif w[0] == 'RXW':
            log.rx.append(Wire(int(w[1]), int(w[2]), whole(w[3], w[5]), w[4]))
            log.received.setdefault(w[4], []).append(log.rx[-1])
            log.lines[0].frame(int(w[1]), int(w[2]), int(w[3]))
        elif w[0] == 'TXW':
            log.tx.append(Wire(int(w[1]), int(w[2]), whole(w[3], w[4])))
            log.lines[1].frame(int(w[1]), int(w[2]), int(w[3]))
            if is_announce(log.tx[-1].data):
                announced[0] = log.tx[-1].data
        elif w[0] == 'RXB':
            log.bench_rx += 1
            log.received.setdefault(w[5], []).append(Wire(int(w[1]), int(w[2]), whole(w[4], w[6]), w[5], int(w[3])))
        elif w[0] == 'TXB':
            log.bench_tx += 1
            log.bench.append(Wire(int(w[1]), int(w[2]), whole(w[4], w[6]), interface=int(w[3])))
            if is_announce(log.bench[-1].data):
                announced[int(w[3])] = log.bench[-1].data
        elif w[0] == 'TXC':
            log.txc.append((int(w[1]), int(w[2])))
        elif w[0] == 'MTX':
            log.mtx.append((int(w[1]), int(w[2]), int(w[3])))
        elif w[0] == 'TMR':
            log.tmr.append((int(w[1]), int(w[2], 16), int(w[3])))
        elif w[0] == 'LOAD':
            if len(w) != 8:
                raise Refused(f'a LOAD line without its queue cycle, trigger and skips per interface: {line[:80]}')
            log.offers.append(Offer(int(w[1]), w[2], int(w[3]), int(w[4]), int(w[5]),
                                    None if w[6] == '-' else int(w[6]), [int(n) for n in w[7].split(',')],
                                    dict(announced)))
        elif w[0] == 'PHYF':
            log.mdio.append((int(w[1]), int(w[2]), int(w[3]), int(w[4])))
        elif w[0] == 'PHYW':
            log.mdio_writes.add(int(w[1]))
        elif w[0] == 'PHYP':
            log.published.append((int(w[1]), int(w[2])))
        elif w[0] == 'READY' and log.ready is None:
            log.ready = int(w[1])
        elif w[0] == 'SUMMARY':
            log.summary = line
        elif line.startswith('== ctrl_wire_timing: checks:'):
            log.tally = line
    return log


def summary_count(log: Log, name: str) -> int:
    """One of the model's own counts from its SUMMARY line."""
    for word in log.summary.split()[1:]:
        key, _, value = word.partition('=')
        if key == name:
            return int(value)
    raise Refused(f'the SUMMARY line has no {name}, so the frames received cannot be accounted for')


def clock(log: Log, sys_hz: int) -> float:
    """Microseconds per bus cycle, once the log's milliseconds are found exactly sys_hz / 1000 cycles apart."""
    per_ms = sys_hz // 1000
    if sys_hz % 1000 or per_ms <= 0:
        raise Refused(f'the declared clock {sys_hz} Hz has no whole number of cycles per millisecond')
    if len(log.ms) < 2:
        raise Refused('the log has fewer than two milliseconds, so its clock cannot be checked')
    gaps = {b[0] - a[0] for a, b in zip(log.ms, log.ms[1:])}
    steps = {b[1] - a[1] for a, b in zip(log.ms, log.ms[1:])}
    if gaps != {per_ms} or steps != {1}:
        raise Refused(f"the clock is shifted: the log's milliseconds are {sorted(gaps)[:3]} cycles apart, the declared "
                      f'{sys_hz} Hz gives {per_ms}')
    last = summary_count(log, 'now_ms')
    if log.ms[0][1] != 1 or log.ms[-1][1] != last:
        raise Refused(f'the log holds milliseconds {log.ms[0][1]} to {log.ms[-1][1]}, the model ran to {last}: it is '
                      'cut')
    return 1e6 / sys_hz


class Clock:
    """The log's milliseconds: the cycle each NOW_MS value began, and the value at a cycle."""

    def __init__(self, log: Log) -> None:
        self.cycles = [c for c, _ in log.ms]
        self.values = [v for _, v in log.ms]
        self.start = {v: c for c, v in log.ms}

    def at(self, value: int) -> int | None:
        """The cycle NOW_MS became `value`, or None outside the log."""
        return self.start.get(value)

    def due(self, value: int) -> int:
        """The cycle NOW_MS becomes `value`, inside the log or past its end: its milliseconds are all alike (clock)."""
        return self.cycles[0] + (value - self.values[0]) * (self.cycles[1] - self.cycles[0])

    def now(self, cycle: int) -> int:
        """NOW_MS at a cycle: the last pulse at or before it (0 before the first)."""
        i = bisect.bisect_right(self.cycles, cycle)
        return self.values[i - 1] if i else 0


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
