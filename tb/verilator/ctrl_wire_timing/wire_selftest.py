# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The wire-timing grader's controls (#665, #868), on synthetic logs, with no build, and its plants on real logs.

A synthetic log is wire_main.cpp's output for two draws, written from the
frames the stimulus sends and the answers a correct entity gives: each bind
answered and its PROBE_TX's answer handled, each unbind and AEM command
answered, every frame's beats and gaps at the line's rate, MAAP's
acquisition (four PROBEs on three probe expiries, then the ANNOUNCE on the
last) and ADP's startup ENTITY_AVAILABLE, each commit leaving KL_mbx (MTX)
before the MAC. The announce log adds a second ANNOUNCE and ADP's periodic
ENTITY_AVAILABLEs over 34 s, and the loaded log the bursts of a plan and one
stream. Each clean log must pass. Each control then
changes one thing and must be graded by its own words: refused, or a finding.
The PHY's side is a poll of its frames every 125 ms and the link word it
publishes, down first (#1268).
shifted-clock is #868 item 4's grader with a shifted clock: the clean log
graded at another clock, which the clock check refuses before any figure is
converted; egress-past-reserve is its egress delay planted past the 11 ms
reserve. The record controls grade a stand-in run's directory through run.py,
with the log, the build, the stimulus or the record changed after the run.

plants() is the same pair on a real run's log, which run.py grades after
every run: the first timer-driven PROBE moved one millisecond past the reserve
at the MAC, and the log graded at a shifted clock.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import wire_grade as g  # noqa: E402
import wire_log as logged  # noqa: E402
import wire_scenario as s  # noqa: E402

f = s.f
SYS_HZ = 100_000_000
MS = SYS_HZ // 1000
ENTITY, ENTITY_MAC = 0x020000FFFE000001, 0x020000000001
POINT = s.budget.Point('1x1', 'endstation_ax7101_1x1_tdm8', 1, ENTITY, ENTITY_MAC, 2, 2)
CH = {name: n for n, name in enumerate(g.CHANNELS)}
#: Where the synthetic acquisition draws its intervals (ms): three probe intervals, then the announce interval.
PROBE_DRAWS = (558, 519, 513)
ANNOUNCE_DRAW = 31_000
#: ADP's startup delay deadline and its periodic delays (ms), Milan v1.2 5.6.3.5.2 and Table 5.50.
ADP_STARTUP = 404
ADP_DELAYS = (1200, 3000, 1, 2500, 3999)
ZERO_DELAY = (1200, 3000, 0, 2500, 3999)


def acmp_frame(kind: int, seq: int, sa: int) -> str:
    """An ACMP frame of one message type and sequence_id, as hex."""
    return f.acmp(kind, sa, f.Acmp(controller=s.CTL1, talker=s.budget.TALKER_A, listener=ENTITY, talker_uid=1,
                                   sequence=seq)).hex()


def answered(command: bytes, status: int = 0) -> str:
    """An AECP command's response: its addresses exchanged, its message_type the response's (0 to 1, 6 to 7), with a
    status."""
    frame = bytearray(command[6:12] + command[0:6] + command[12:])
    frame[15] = (frame[15] & 0xF0) | g.AECP_RESPONSE_OF[frame[15] & 0x0F]
    frame[16] = (frame[16] & 0x07) | (status << 3)
    return bytes(frame).hex()


#: The synthetic PHY: the first poll's millisecond, so that the first draw's unbind (160 ms) meets the second; a poll's
#: registers (BMSR, PHYSR, BMCR, the extended status), its frames 146 us each and 150 us apart (#919).
FIRST_POLL_MS, POLL_MS, POLL_FRAMES, MDIO_CYCLES, MDIO_STEP = 35, 125, (1, 17, 0, 15), 14_600, 15_000


def polled(ms_count: int) -> list[str]:
    """The PHY's lines: link down as the poll arms, then each poll's frames and the link it publishes, up."""
    out = [f'PHYP {MS} 0']
    for begin in range(FIRST_POLL_MS * MS + 20, (ms_count - 1) * MS, POLL_MS * MS):
        out += [f'PHYF {begin + n * MDIO_STEP} {begin + n * MDIO_STEP + MDIO_CYCLES} 1 {register}'
                for n, register in enumerate(POLL_FRAMES)]
        out.append(f'PHYP {begin + len(POLL_FRAMES) * MDIO_STEP} {g.LINK_1000_FULL}')
    return out


def of_poll(line: str, begin_ms: int, end_ms: int, kind: str = 'PHYF') -> bool:
    """One of the PHY's lines between two milliseconds."""
    return line.startswith(kind) and begin_ms * MS <= int(line.split()[1]) < end_ms * MS


def stamp(line: str) -> tuple[int, bool]:
    """A line's place in the log: its cycle, a LOAD line's the cycle it was queued at (its sixth word), after the
    other lines of that cycle, as the model prints a frame's end before it queues."""
    w = line.split()
    return int(w[5] if w[0] == 'LOAD' else w[1]), w[0] == 'LOAD'


def paced(octets: int) -> int:
    """The cycles from a frame's first beat to its last at 1 Gb/s, on the datapath's edges (every second cycle)."""
    return round((octets + 7) // 8 * 3.2 - 3.2) * 2


def spaced(octets: int) -> float:
    """The cycles from a frame's first beat to the earliest one of the next: 60 octets at least, and 24 between."""
    return (max(octets, 60) + 24) * 0.8


def received(at: int, tag: str, frame: str) -> str:
    """A frame received at the MAC from `at`, as the model logs it."""
    size = len(frame) // 2
    return f'RXW {at} {at + paced(size)} {size} {tag} {frame}'


class Synth:
    """A synthetic log: its lines, and each channel's commits so far."""

    def __init__(self, ms_count: int) -> None:
        self.lines = [f'MS {k * MS} {k}' for k in range(1, ms_count)] + [f'READY {2 * MS}', *polled(ms_count)]
        self.heads = dict.fromkeys(range(len(g.CHANNELS)), 0)

    def send(self, at: int, channel: str, frame: str) -> None:
        """A commit at `at`, the frame's last byte out of KL_mbx 20 cycles on, and its beats at the MAC from 36 on."""
        ch, size = CH[channel], len(frame) // 2
        self.heads[ch] += 20
        self.lines += [f'TXC {at} {ch} {self.heads[ch]}', f'MTX {at + 20} 0 {ch}',
                       f'TXW {at + 36} {at + 36 + paced(size)} {size} {frame}']

    def arm(self, at: int, slot: int, deadline: int, op: int = 1) -> None:
        """A TMR_CMD write of one slot: an arm (op 1) or a cancel (op 2), with the last deadline written."""
        self.lines.append(f'TMR {at} {(op << 30) | (1 << 8) | slot:08x} {deadline}')

    def text(self) -> list[str]:
        """The lines in cycle order (stamp), the model's SUMMARY counts and the tally last."""
        return summed(sorted(self.lines, key=stamp))


def summed(body: list[str]) -> list[str]:
    """A log's lines with the model's SUMMARY and its tally, counted from them."""
    words = [ln.split(None, 3) for ln in body]
    count = {kind: sum(w[0] in kinds for w in words) for kind, kinds in (
        ('rx_frames', ('RXW',)), ('tx_frames', ('TXW', 'TXS')), ('bench_rx', ('RXB',)))}
    now = max(int(w[2]) for w in words if w[0] == 'MS')
    return body + [f'SUMMARY sys=40000000 now_ms={now} rx_frames={count["rx_frames"]} tx_frames={count["tx_frames"]} '
                   f'rx_stalls=0 bench_rx={count["bench_rx"]}', '== ctrl_wire_timing: checks: 1   failures: 0 ==']


def maap_frame(kind: int) -> str:
    """One of this entity's MAAPDUs (IEEE 1722-2016 B.2), as hex."""
    return f.maap(kind, ENTITY_MAC, (0x91E0F0000100, 8)).hex()


def acquisition(log: Synth, announces: int = 1, probe_draws: tuple[int, ...] = PROBE_DRAWS,
                late_arm_ms: int = 0) -> None:
    """MAAP on interface 0: the first PROBE at 40 ms with the next deadline armed before its commit, as the
    firmware arms it; each expiry's PROBE; the last expiry's PROBE and ANNOUNCE; then each announce interval.
    late_arm_ms: the first expiry's next deadline armed that long after its PROBE left, from that millisecond."""
    slot = g.MAAP_FIRST_SLOT_IFS
    now, deadline = 40, 40 + probe_draws[0]
    log.arm(now * MS + 10, slot, deadline)
    log.send(now * MS + 50, 'maap', maap_frame(g.MAAP_PROBE))
    for n, draw in enumerate((*probe_draws[1:], ANNOUNCE_DRAW)):
        late = late_arm_ms if n == 0 else 0
        now, deadline = deadline, deadline + late + draw
        log.arm(now * MS + 2000 + late * MS, slot, deadline)
        log.send(now * MS + 3000, 'maap', maap_frame(g.MAAP_PROBE))
    log.send(now * MS + 3500, 'maap', maap_frame(g.MAAP_ANNOUNCE))
    for _ in range(announces - 1):
        now, deadline = deadline, deadline + ANNOUNCE_DRAW
        log.arm(now * MS + 2000, slot, deadline)
        log.send(now * MS + 3000, 'maap', maap_frame(g.MAAP_ANNOUNCE))


def advertising(log: Synth, delays: tuple[int, ...] = (), advertise_ms: int = g.ADP_ADVERTISE_MS,
                late_cycles: int = 400, twice: bool = False) -> None:
    """ADP on interface 0: the startup delay, its ENTITY_AVAILABLE and the advertise timer armed after it; then
    each advertise expiry's delay and its ENTITY_AVAILABLE (Milan v1.2 5.6.3.5)."""
    available = f.adp(f.ADP_AVAILABLE, ENTITY, ENTITY_MAC, f.Adp(valid_time=10)).hex()
    log.arm(5 * MS, 0, ADP_STARTUP)
    expiry = ADP_STARTUP
    for delay in (None, *delays):
        if delay is not None:
            log.arm(expiry * MS + 300, 0, expiry + delay)
            expiry += delay
        log.send(expiry * MS + late_cycles, 'adp', available)
        if twice and delay is not None:   # the same expiry's ENTITY_AVAILABLE sent a second time, a millisecond on
            log.send(expiry * MS + late_cycles + MS, 'adp', available)
            twice = False
        log.arm(expiry * MS + late_cycles + 1000, 0, expiry + advertise_ms)
        expiry += advertise_ms


def bound(seq: int, status: int = 0, kind: str = 'BIND_RX_RESPONSE') -> str:
    """This entity's response to a bind (or an unbind) by its sequence_id, with a status (IEEE 1722.1-2021 Table
    8-3)."""
    frame = acmp_frame(f.ACMP[kind], seq, ENTITY_MAC)
    if kind == 'UNBIND_RX_RESPONSE' and status == 0:   # no talker any more (Milan v1.2 Table 5.36)
        frame = f'{frame[:68]}{"0" * 16}{frame[84:100]}0000{frame[104:]}'
    return refused(frame, status)


def refused(frame: str, status: int) -> str:
    """An ACMP response with another status."""
    changed = bytearray(bytes.fromhex(frame))
    changed[16] = (changed[16] & 0x07) | (status << 3)
    return bytes(changed).hex()


@dataclass(frozen=True)
class Changes:
    """What a control changes in the two draws (draws()): the bind's and the AEM command's response delays, an
    IN_PROGRESS answer first, the draws whose bind causes a PROBE_TX, the first draw's response statuses, the
    talker's status with the timer the entity then arms (ms), and each draw's row of AECP_COMMANDS."""
    response_cycles: int = 50_000
    aecp_cycles: int = 80_000
    interim: bool = False
    probing: tuple[int, ...] = (0, 1)
    bind_status: int = 0
    aecp_status: int = 0
    unbind_status: int = 0
    talker_status: int = 0
    handling_ms: int = g.ACMP_NO_TK_MS
    commands: tuple[int, ...] = (0, 1)


def draws(log: Synth, changes: Changes = Changes()) -> None:
    """Two draws: a bind answered after response_cycles, its probe and the talker's answer handled (for the draws
    in `probing`; another draw's bind causes no PROBE_TX, so the talker sends nothing), the unbind, and an AEM
    command (AECP_COMMANDS' row of `commands`) answered after aecp_cycles (Changes)."""
    response_cycles, aecp_cycles, interim = changes.response_cycles, changes.aecp_cycles, changes.interim
    probing, bind_status, aecp_status, commands = (changes.probing, changes.bind_status, changes.aecp_status,
                                                   changes.commands)
    for k, at in enumerate((100 * MS, 200 * MS)):
        seq, probe_seq = 0x4100 + 2 * k, 0x10 + k
        log.lines.append(received(at, f'acmp-bind-{k}', acmp_frame(f.ACMP['BIND_RX'], seq, s.budget.CTL_MAC)))
        log.send(at + response_cycles - 136, 'acmp', bound(seq, bind_status if k == 0 else 0))
        if k in probing:
            log.send(at + response_cycles + 64, 'acmp', acmp_frame(f.ACMP['PROBE_TX'], probe_seq, ENTITY_MAC))
            answer = acmp_frame(f.ACMP['PROBE_TX_RESPONSE'], probe_seq, s.budget.TALKER_A_MAC)
            log.lines.append(received(at + response_cycles + 250, 'talker', refused(
                answer, changes.talker_status if k == 0 else 0)))
            # its own timeout, committed after the prompt answer's last byte in, as the bench measures it; then
            # the answer's handling
            log.arm(at + response_cycles + 350, g.ACMP_FIRST_SLOT_IFS, at // MS + 200)
            log.arm(at + response_cycles + 5000, g.ACMP_FIRST_SLOT_IFS,
                    (at + response_cycles + 5000) // MS + (changes.handling_ms if k == 0 else g.ACMP_NO_TK_MS))
        unbind_at = at + 60 * MS
        log.lines.append(received(unbind_at, f'acmp-unbind-{k}',
                                  acmp_frame(f.ACMP['UNBIND_RX'], seq + 1, s.budget.CTL_MAC)))
        log.send(unbind_at + 40_000, 'acmp', bound(seq + 1, changes.unbind_status, 'UNBIND_RX_RESPONSE'))
        cmd_at = at + 80 * MS
        name, command = s.aecp_command(POINT, commands[k], 0x6100 + k)
        log.lines.append(received(cmd_at, f'aecp-{name}-{k}', command.hex()))
        if interim:
            log.send(cmd_at + 1000, 'aecp', answered(command, g.AECP_IN_PROGRESS))
        log.send(cmd_at + aecp_cycles - 136, 'aecp', answered(command, aecp_status if k == 0 else 0))


def clean(probe_draws: tuple[int, ...] = PROBE_DRAWS, late_arm_ms: int = 0, **changes: object) -> Synth:
    """The draws, MAAP's acquisition and ADP's startup advertisement over 1.8 s."""
    log = Synth(1800)
    draws(log, Changes(**changes))
    acquisition(log, probe_draws=probe_draws, late_arm_ms=late_arm_ms)
    advertising(log)
    return log


def announced(delays: tuple[int, ...] = ADP_DELAYS, **changes: object) -> Synth:
    """The draws over 37 s: two ANNOUNCEs one announce interval apart, and ADP's periodic advertising."""
    log = Synth(37_000)
    draws(log)
    acquisition(log, announces=2)
    advertising(log, delays, **changes)
    return log


#: A load frame (another entity's ENTITY_DISCOVER, the composed load's ADP record) and an unrelated frame sent (an
#: SRP Listener Ready).
LOAD_FRAME = f.adp(f.ADP_DISCOVER, s.OTHER_ENTITY, s.budget.CTL_MAC, f.Adp(valid_time=0)).hex()
SRP_FRAME = s.budget.listener_ready(POINT).hex()
#: The entity's own stream as it declares it (IEEE 802.1Q-2018 35.2.2.8: stream_id, address, VLAN 2, then its TSpec,
#: priority and latency), the MSRPDU that does, its vector behind another stream's in one Message as lwSRP packs
#: several, and a frame of that stream.
STREAM_ID, STREAM_DA, STREAM_VLAN = f.be(POINT.mac << 16, 8), f.be(0x91E0F0004760, 6), b'\x00\x02'
TSPEC = bytes.fromhex('00d900017000000000')
VECTORS = b''.join(b'\0\1' + stream_id + address + STREAM_VLAN + TSPEC + b'\x24' for stream_id, address in (
    (f.be(POINT.mac << 16 | 2, 8), f.be(0x91E0F0004762, 6)), (STREAM_ID, STREAM_DA))) + bytes(2)
ADVERTISE = f.msrp(ENTITY_MAC, [f.mrp_message(2, f.domain_value(6, 3, 2), [1]),
                                bytes((1, 25)) + f.be(len(VECTORS), 2) + VECTORS]).hex()
STREAM_FRAME = (STREAM_DA + f.be(ENTITY_MAC, 6) + b'\x81\x00\x60\x02\x22\xf0\x02\x81\x00\x01' + STREAM_ID
                + bytes(60)).hex()
#: The loaded log's streams: one, of STREAM_FRAME's octets, a frame every 125 us, from before the first draw on.
STREAMS = dict(sources=1, count=1, octets=len(STREAM_FRAME) // 2, interval_us=125)
STREAM_BEGIN, STREAM_STEP = 60 * MS + 9_000, 12_500
#: The unrelated frames sent after the ANNOUNCE in the loaded log: more than the 64 a whole-traffic history held.
UNRELATED = 70
#: The loaded log's plan: a burst before each of its two draws' bind and AEM command, and one at each arm of MAAP's
#: and ADP's slots, as wire_scenario.load_lines writes it.
PLAN = g.Plan({'acmp': 2, 'aecp': 2}, ((g.MAAP_FIRST_SLOT_IFS, s.LOAD_LEAD_CYCLES, 'maap'),
                                      (g.ADP_FIRST_SLOT_IFS, s.LOAD_LEAD_CYCLES, 'adp')), STREAMS)


@dataclass(frozen=True)
class Queued:
    """One offer as the model queues it: its load's name and offer number, its frames, the timer slot whose arm
    queued it (None: a step), its echoes skipped, and how many of its frames reached the MAC (None: all)."""
    name: str
    k: int
    frames: int
    trigger: int | None = None
    skipped: int = 0
    delivered: int | None = None


def offer(log: Synth, at: int, begin: int, queued: Queued) -> None:
    """One LOAD line as the model prints it (queued at `at`, its frames from `begin`), and the delivered of its
    frames received at the MAC back to back with the offer's tag, load-<name>-<k>."""
    q = queued
    log.lines.append(f'LOAD {begin} {q.name} {q.frames} {q.skipped} {at} {"-" if q.trigger is None else q.trigger} '
                     f'{q.skipped}')
    for n in range(q.frames if q.delivered is None else q.delivered):
        log.lines.append(received(begin + round(n * spaced(len(LOAD_FRAME) // 2) / 2) * 2, f'load-{q.name}-{q.k}',
                                  LOAD_FRAME))


def stream_lines(begin: int = STREAM_BEGIN, end: int = 1800 * MS, step: int = STREAM_STEP, n: int = 0,
                 octets: int = STREAMS['octets']) -> list[str]:
    """A stream's lines as the model prints them: its header once, then its frames, one every `step` cycles."""
    head = STREAM_FRAME[:60] if n == 0 else STREAM_FRAME[:58] + f'{n:02x}'
    return [f'STREAM {begin} {n} {head}'] + [f'TXS {at} {at + paced(octets)} {n} {octets} {k & 0xFF}'
                                              for k, at in enumerate(range(begin, end, step))]


def loaded(skip_after_announce: bool = False, untagged: bool = False, over_delivered: bool = False,
           in_part: bool = False, stream: list[str] | None = None, adp_late: int = 0) -> Synth:
    """clean() under a load as the model logs it: a step's offer before each bind and AEM command, its echo skipped
    (no ANNOUNCE yet); an offer at each of ADP's and MAAP's arms, a lead before its deadline, the last ones' past
    the log's end, and one the same pass cancels before its deadline (as the firmware's final probe expiry arms a
    probe deadline and cancels it for the announce), its burst delivered whole and meeting no expiry; then, after
    the ANNOUNCE, UNRELATED frames sent, each right behind one of the stream's. skip_after_announce: an echo of the
    cancelled arm's offer, after the ANNOUNCE, skipped, as a history the unrelated frames filled leaves it;
    untagged: a frame of the first offer received untagged; over_delivered: a fourth frame of its three received
    under its tag; in_part: its last frame never received; stream: the stream's lines; adp_late: ADP's first burst
    that many cycles late."""
    log = clean()
    log.send(50 * MS, 'srp', ADVERTISE)
    log.lines += stream_lines() if stream is None else stream
    for k, at in enumerate((100 * MS, 200 * MS)):
        offer(log, at - 5000, at - 5000, Queued('acmp', k, 3, skipped=1, delivered=2 if in_part and k == 0 else None))
        offer(log, at + 80 * MS - 5000, at + 80 * MS - 5000, Queued('aecp', k, 3, skipped=1))
    if over_delivered:
        log.lines.append(received(100 * MS - 4000, 'load-acmp-0', LOAD_FRAME))
    slot = g.MAAP_FIRST_SLOT_IFS
    log.arm(1680 * MS + 1000, slot, CANCELLED_DEADLINE)
    log.arm(1680 * MS + 1500, slot, CANCELLED_DEADLINE, op=2)
    for name, slot in (('maap', g.MAAP_FIRST_SLOT_IFS), ('adp', g.ADP_FIRST_SLOT_IFS)):
        made = [(int(w[1]), int(w[3])) for w in map(str.split, log.lines) if w[0] == 'TMR' and
                (int(w[2], 16) & 0xFF) == slot and int(w[2], 16) >> 30 == g.TMR_ARM]
        for k, (at, deadline) in enumerate(sorted(made)):
            late = adp_late if name == 'adp' and k == 0 else 0
            after = at > 1640 * MS   # the ANNOUNCE has left, so an echo of it is found
            offer(log, at, deadline * MS - s.LOAD_LEAD_CYCLES + late, Queued(
                name, k, 2, slot, skipped=int(not after or skip_after_announce),
                delivered=None if deadline < 1800 else 0))
    if untagged:
        log.lines = [ln.replace('load-acmp-0', '-', 1) if ln.startswith(f'RXW {100 * MS - 5000} ') else ln
                     for ln in log.lines]
    for n in range(UNRELATED):
        log.send((1700 + n) * MS + 9_000 + 92 - 36, 'srp', SRP_FRAME)
    return log


#: The probe deadline the loaded log's final probe expiry arms and cancels, inside the log (ms).
CANCELLED_DEADLINE = 1720
#: The load the clean loaded log must report: queued, delivered and met kept apart (#868). MAAP's 5 arms queue 5
#: bursts; 4 are delivered (the last one's deadline is past the log) and 3 meet an expiry (the cancelled arm's burst
#: is delivered and meets none); ADP's 2 arms queue 2, the startup delay's delivered and met.
NONE_YET = dict(armed=0, partial_offers=0, expiries_met=0, short_arms=0, unfired_arms=0)
LOADED = {name: dict(NONE_YET, queued_offers=2, queued_frames=6, skipped=2, delivered_offers=2, delivered_frames=6)
          for name in ('acmp', 'aecp')}
LOADED['maap'] = dict(NONE_YET, queued_offers=5, queued_frames=10, skipped=4, armed=5, delivered_offers=4,
                      delivered_frames=8, expiries_met=3, unfired_arms=2)
LOADED['adp'] = dict(NONE_YET, queued_offers=2, queued_frames=4, skipped=2, armed=2, delivered_offers=1,
                     delivered_frames=2, expiries_met=1, unfired_arms=1)


def streaming(advertise: str = ADVERTISE, header: str = STREAM_FRAME[:60]) -> list[str]:
    """clean() with the entity's Talker Advertise sent at 1650 ms (none when empty) and, from 1 ms after it, frames
    of a stream with that header, which have no commit and never pass KL_mbx."""
    log = clean()
    if advertise:
        log.send(1650 * MS, 'srp', advertise)
    lines = stream_lines(1651 * MS + 9_000)
    log.lines += [lines[0].replace(STREAM_FRAME[:60], header), *lines[1:]]
    return log.text()


def without(lines: list[str], what: Callable[[str], bool]) -> list[str]:
    """The lines `what` does not select."""
    return [ln for ln in lines if not what(ln)]


def is_response(seq: int, channel: str = 'acmp') -> Callable[[str], bool]:
    """The entity's response to a sequence_id at the wire."""
    def pick(line: str) -> bool:
        """A line that is that response."""
        if not line.startswith('TXW'):
            return False
        w = g.Wire(0, 0, bytes.fromhex(line.split()[4]))
        return w.protocol == channel and bool(w.kind & 1) and seq == (w.acmp_seq if channel == 'acmp' else w.aecp_seq)
    return pick


def unsent(lines: list[str], pick: Callable[[str], bool]) -> list[str]:
    """The log without the frames `pick` selects at the wire, their commits and their exits, counted again."""
    commits = {int(ln.split()[1]) - 36 for ln in lines if pick(ln)}
    gone = {f'TXC {at} ' for at in commits} | {f'MTX {at + 20} ' for at in commits} | {f'TXW {at + 36} ' for at in
                                                                                       commits}
    return recounted([ln for ln in lines if ' '.join(ln.split()[:2]) + ' ' not in gone])


def recounted(lines: list[str]) -> list[str]:
    """The log with its SUMMARY made again from its lines, as a false log hides what it changed."""
    return summed(lines[:-2])


def patched(lines: list[str], pick: Callable[[str], bool], at: int, new: str) -> list[str]:
    """The log with the bytes from `at` of every frame `pick` selects made `new` (hex)."""
    out = []
    for ln in lines:
        if pick(ln):
            head, _, data = ln.rpartition(' ')
            ln = f'{head} {data[:2 * at]}{new}{data[2 * at + len(new):]}'
        out.append(ln)
    return out


def every(kind: int, channel: str = 'acmp') -> Callable[[str], bool]:
    """Every frame the entity sent of one channel and message_type."""
    def pick(line: str) -> bool:
        """A line that is such a frame."""
        if not line.startswith('TXW'):
            return False
        w = g.Wire(0, 0, bytes.fromhex(line.split()[4]))
        return w.protocol == channel and w.kind == kind
    return pick


def sent_again(lines: list[str], pick: Callable[[str], bool], cycles: int = 20_000) -> list[str]:
    """The log with every frame `pick` selects committed and sent once more, `cycles` later."""
    out = list(lines[:-2])
    for ln in lines:
        if pick(ln):
            _, first, last, size, data = ln.split()
            at = int(first) - 36 + cycles
            ch = CH[g.Wire(0, 0, bytes.fromhex(data)).protocol]
            out += [f'TXC {at} {ch} 1', f'MTX {at + 20} 0 {ch}', f'TXW {at + 36} {int(last) + cycles} {size} {data}']
    return summed(sorted(out, key=stamp))


def late_commit(line: str) -> str:
    """The first ACMP commit moved past its frame's first byte out."""
    w = line.split()
    return f'TXC {int(w[1]) + 1000} 1 20' if w[0] == 'TXC' and w[2:] == ['1', '20'] else line


def moved(lines: list[str], select: Callable[[str], bool], cycles: int) -> list[str]:
    """The lines `select` picks with their two cycle stamps moved by `cycles`."""
    out = []
    for ln in lines:
        w = ln.split()
        out.append(' '.join([w[0], str(int(w[1]) + cycles), str(int(w[2]) + cycles), *w[3:]]) if select(ln) else ln)
    return out


def nth_maap(kind: int, n: int) -> Callable[[str], bool]:
    """The n-th MAAP frame of one type at the MAC."""
    seen = [0]

    def pick(line: str) -> bool:
        """Count the line if it is that type's MAAP frame; True at the n-th."""
        w = line.split()
        if not w or w[0] != 'TXW' or w[4][24:32] != f'22f0fe{kind:02x}':
            return False
        seen[0] += 1
        return seen[0] == n
    return pick


def slot_arm(slot: int, deadline: int) -> Callable[[str], bool]:
    """The arm of a slot with one deadline."""
    return lambda ln: ln.startswith('TMR') and (int(ln.split()[2], 16) & 0xFF) == slot and \
        ln.split()[3] == str(deadline)


def two_interfaces(lines: list[str], interface: int = 1) -> list[str]:
    """The clean log at two interfaces: before every commit, a frame of the same channel committed and leaving
    KL_mbx on interface 1 (to the bench), and every timer slot moved to the two-interface layout. Given
    interface 0 for those frames, the n-th commit of a channel pairs with the wrong frame at the MAC."""
    out, heads = [], dict.fromkeys(range(len(g.CHANNELS)), 10_000)
    for ln in lines[:-2]:
        w = ln.split()
        if w[0] == 'TXC':
            ch = int(w[2])
            heads[ch] += 1
            out += [f'TXC {int(w[1]) - 50} {ch} {heads[ch]}', f'MTX {int(w[1]) - 20} {interface} {ch}']
        if w[0] == 'TMR':
            value = int(w[2], 16)
            ln = f'TMR {w[1]} {(value & ~0xFF) | ((value & 0xFF) * 2):08x} {w[3]}'
        out.append(ln)
    return sorted(out, key=stamp) + lines[-2:]


def late_command(lines: list[str], at_ms: int) -> list[str]:
    """The second draw's AEM command moved to `at_ms`, its response gone: the log ends within its bound or not."""
    out = []
    for ln in unsent(lines, is_response(0x6101, 'aecp')):
        w = ln.split()
        if w[0] == 'RXW' and w[4].startswith('aecp-') and w[4].endswith('-1'):
            ln = received(at_ms * MS, w[4], w[5])
        out.append(ln)
    return summed(sorted(out[:-2], key=stamp))


def inserted(lines: list[str], line: str) -> list[str]:
    """The log with one more line, in cycle order."""
    return sorted(lines[:-2] + [line], key=stamp) + lines[-2:]


def extra_egress(lines: list[str]) -> list[str]:
    """An ACMP frame leaving KL_mbx with no commit."""
    return inserted(lines, 'MTX 999999999 0 1')


def cancelled(lines: list[str]) -> list[str]:
    """The first probe deadline cancelled before it came."""
    return inserted(lines, f'TMR {300 * MS} {(2 << 30) | 2:08x} 598')


#: Each control: its name, the log, the clock, the interfaces and ANNOUNCEs it is graded at, and the words its
#: refusal or finding must carry.
CONTROLS = (
    ('shifted-clock', lambda: clean().text(), 125_000_000, 1, 1, 'the clock is shifted'),
    ('drifted-milliseconds', lambda: [ln.replace(f'MS {7 * MS} 7', f'MS {7 * MS + 1} 7') for ln in clean().text()],
     SYS_HZ, 1, 1, 'the clock is shifted'),
    ('missing-response', lambda: unsent(clean().text(), is_response(0x4100)), SYS_HZ, 1, 1, 'has no BIND_RX_RESPONSE'),
    ('late-response', lambda: clean(response_cycles=200 * MS + 50).text(), SYS_HZ, 1, 1,
     'acmp.bind_rx: 200.0 ms is not under 200.0 ms'),
    # the handling's arm gone: the PROBE_TX's own timeout arm, after the answer, must not stand in for it
    ('unhandled-answer', lambda: without(clean().text(), slot_arm(1, 10_100)), SYS_HZ, 1, 1, 'was never handled'),
    ('handled-on-another-slot', lambda: [ln.replace(' 40000101 10100', ' 40000107 10100') for ln in clean().text()],
     SYS_HZ, 1, 1, 'was never handled'),
    # each bind's own PROBE_TX (#868): the first bind causes none, so the next draw's must not stand in for it
    ('bind-without-its-probe-tx', lambda: clean(probing=(1,)).text(), SYS_HZ, 1, 1,
     'the BIND_RX acmp-bind-0 caused no PROBE_TX after its response and before the next bind'),
    ('probe-tx-transactions-not-the-draws', lambda: clean(probing=(1,)).text(), SYS_HZ, 1, 1,
     'ACMP: 1 PROBE_TX transactions graded (1 sent), the run asked for 2 draws'),
    ('bind-refused', lambda: clean(bind_status=1).text(), SYS_HZ, 1, 1,
     'the BIND_RX_RESPONSE to acmp-bind-0 (sequence_id 0x4100) carries status 1, not SUCCESS'),
    ('frame-before-commit', lambda: [late_commit(ln) for ln in clean().text()], SYS_HZ, 1, 1, 'before its commit'),
    ('incomplete-model', lambda: without(clean().text(), lambda ln: ln.startswith('==')), SYS_HZ, 1, 1,
     'did not complete'),
    ('no-mailbox-egress', lambda: without(clean().text(), lambda ln: ln.startswith('MTX')), SYS_HZ, 1, 1,
     'no KL_mbx egress'),
    ('egress-without-commit', lambda: extra_egress(clean().text()), SYS_HZ, 1, 1, 'frames left KL_mbx after'),
    ('bench-frames-counted-as-interface-0', lambda: two_interfaces(clean().text(), interface=0), SYS_HZ, 2, 1,
     'never reached the MAC'),
    # the entity's own stream (#879): sent before its Talker Advertise, or to an address that one does not name; and
    # a tagged frame of a control subtype, which no channel sends
    ('stream-never-advertised', lambda: streaming(advertise=''), SYS_HZ, 1, 1, 'no Talker Advertise sent before it'),
    ('stream-to-another-address', lambda: streaming(header='91e0f0004761' + STREAM_FRAME[12:60]), SYS_HZ, 1, 1,
     'no Talker Advertise sent before it names its stream'),
    ('tagged-control-frame', lambda: inserted(clean().text(), f'TXW {1700 * MS} {1700 * MS + paced(90)} 90 '
                                              f'{STREAM_FRAME[:36]}fc{STREAM_FRAME[38:]}'), SYS_HZ, 1, 1,
     'a frame of protocol 0x8100 left the MAC'),
    # AECP (#868 item 3)
    ('missing-aecp-response', lambda: unsent(clean().text(), is_response(0x6100, 'aecp')), SYS_HZ, 1, 1,
     'has no final response'),
    ('late-aecp-response', lambda: clean(aecp_cycles=240 * MS + 60).text(), SYS_HZ, 1, 1,
     'aecp.response: 240.0 ms is not under 240.0 ms'),
    ('aecp-in-progress', lambda: clean(interim=True).text(), SYS_HZ, 1, 1, 'IN_PROGRESS answers'),
    # a refused AEM and a refused MVU command (#868): NO_SUCH_DESCRIPTOR and NOT_IMPLEMENTED, where SUCCESS is stated
    ('aem-refused', lambda: clean(aecp_status=2).text(), SYS_HZ, 1, 1,
     'aecp-read_descriptor_entity-0 (sequence_id 0x6100) carries status 2, not the 0 its scenario states'),
    ('mvu-refused', lambda: clean(aecp_status=1, commands=(5, 1)).text(), SYS_HZ, 1, 1,
     'aecp-mvu_get_milan_info-0 (sequence_id 0x6100) carries status 1, not the 0 its scenario states'),
    # a command 300 ms before the log ends, unanswered; and one 49 ms before it, whose bound the log does not reach
    ('unanswered-before-the-end', lambda: late_command(clean().text(), 1499), SYS_HZ, 1, 1,
     'aecp-get_configuration-1 (sequence_id 0x6101) has no final response'),
    ('log-ends-inside-a-bound', lambda: late_command(clean().text(), 1750), SYS_HZ, 1, 1,
     'LOG: it ends 49.000 ms after aecp-get_configuration-1, inside its 240 ms bound'),
    # MAAP (#868 items 2 and 4)
    ('egress-past-reserve', lambda: moved(clean().text(), nth_maap(g.MAAP_PROBE, 3), 11 * MS + 1), SYS_HZ, 1, 1,
     'maap.egress: 11.'),
    # the PHY's poll (#1268): an image without it, as the bench had, and one that polls and publishes nothing; a frame
    # over its stated time; a poll left out, one too soon, polls that stop; and a link not up, or that falls
    ('image-without-the-phy-poll', lambda: without(clean().text(), lambda ln: ln.startswith('PHY')), SYS_HZ, 1, 1,
     'REFUSED: 0 MDIO frames and 0 publications of the link: the image does not poll its PHY'),
    ('poll-that-publishes-nothing', lambda: without(clean().text(), lambda ln: ln.startswith('PHYP')), SYS_HZ, 1, 1,
     'and 0 publications of the link: the image does not poll its PHY'),
    ('mdio-frame-over-its-time', lambda: inserted(clean().text(), f'PHYF {36 * MS} {36 * MS + 15_501} 1 1'), SYS_HZ, 1,
     1, 'PHY: an MDIO frame of 155.01 us, its stated cost is 155 us'),
    ('poll-left-out', lambda: without(clean().text(), lambda ln: of_poll(ln, 280, 290)), SYS_HZ, 1, 1,
     'PHY: 1 polls off their period, the first 250.000 ms after the one before it'),
    ('poll-too-soon', lambda: inserted(clean().text(), f'PHYF {350 * MS} {350 * MS + MDIO_CYCLES} 1 1'), SYS_HZ, 1, 1,
     'polls off their period, the first 65.000 ms'),
    ('polls-that-stop', lambda: without(clean().text(), lambda ln: of_poll(ln, 1500, 1800)), SYS_HZ, 1, 1,
     "PHY: no poll started in the log's last"),
    ('link-not-up-before-the-draws', lambda: without(clean().text(), lambda ln: of_poll(ln, 30, 100, 'PHYP')), SYS_HZ,
     1, 1, 'PHY: the link word before the first draw is [0], not 13'),
    ('link-that-falls', lambda: inserted(clean().text(), f'PHYP {1700 * MS} 0'), SYS_HZ, 1, 1,
     f'PHY: the link word 0 published at cycle {1700 * MS}, on a link that never fell'),
    # the next deadline armed 11 ms after its PROBE left: every frame's egress and every draw in range, the
    # interval at the wire 11 ms past its draw
    ('interval-error-past-reserve', lambda: clean(late_arm_ms=11).text(), SYS_HZ, 1, 1, 'maap.interval_error: 11.'),
    ('probe-draw-outside-reserve', lambda: clean(probe_draws=(558, 519, 590)).text(), SYS_HZ, 1, 1,
     'MAAP: an interval drawn at 590 ms, outside the reserved 511 to 589 ms'),
    ('probe-interval-outside-clause', lambda: moved(clean().text(), nth_maap(g.MAAP_PROBE, 2), 42 * MS), SYS_HZ, 1,
     1, 'maap.probe_interval: 600.'),
    ('maap-frame-on-no-expiry', lambda: without(clean().text(), slot_arm(2, 598)), SYS_HZ, 1, 1,
     'left on no expired timer'),
    ('maap-expiry-cancelled', lambda: cancelled(clean().text()), SYS_HZ, 1, 1, 'left on no expired timer'),
    ('announce-interval-outside-clause', lambda: moved(announced().text(), nth_maap(g.MAAP_ANNOUNCE, 2), 1001 * MS),
     SYS_HZ, 1, 2, 'maap.announce_interval: 32'),
    ('no-announce-interval', lambda: without(announced().text(), nth_maap(g.MAAP_ANNOUNCE, 2)), SYS_HZ, 1, 2,
     'ANNOUNCEs left the MAC, the run asked for 2'),
    # ADP (#868 item 3)
    ('advertise-timer-not-5s', lambda: announced(advertise_ms=4999).text(), SYS_HZ, 1, 2, 'not 5000 ms'),
    ('adp-delay-outside-table', lambda: announced(delays=(4001, *ADP_DELAYS[1:3])).text(), SYS_HZ, 1, 2,
     'ADP: a delay drawn at 4001 ms, outside 0 to 4000 ms'),
    ('adp-egress-past-ceiling', lambda: announced(late_cycles=400 * MS).text(), SYS_HZ, 1, 2, 'adp.egress: 400.'),
    # the one fault only the period at the wire sees: the same expiry's ENTITY_AVAILABLE sent twice
    ('available-sent-twice', lambda: announced(twice=True).text(), SYS_HZ, 1, 2, 'adp.advertise_period: 1.000 ms'),
    # an entity that never advertises again after its startup, and one that stops (#868)
    ('no-advertise-period', lambda: announced(delays=()).text(), SYS_HZ, 1, 2,
     'adp.advertise_period: no sample in a run to its second ANNOUNCE'),
    ('stopped-advertising', lambda: announced(delays=ADP_DELAYS[:2]).text(), SYS_HZ, 1, 2,
     'the entity stopped advertising'),
)


def dropped(lines: list[str], pick: Callable[[str], bool]) -> list[str]:
    """The log without some of its lines, its SUMMARY made again: what a false log hides."""
    return recounted(without(lines, pick))


def tagged(start: str) -> Callable[[str], bool]:
    """The frames received whose tag starts so."""
    return lambda ln: ln.startswith('RXW') and ln.split()[4].startswith(start)


def slowed(lines: list[str]) -> list[str]:
    """The log with every sent frame at 10 bus cycles a beat, the pace #879's first model had."""
    out = []
    for ln in lines:
        w = ln.split()
        if w[0] in ('TXW', 'TXS'):
            octets = int(w[3] if w[0] == 'TXW' else w[4])
            w[2] = str(int(w[1]) + ((octets + 7) // 8 - 1) * 10)
        out.append(' '.join(w))
    return out


def ended(lines: list[str], at_ms: int) -> list[str]:
    """The log cut at a millisecond, the model's SUMMARY and tally left as they were."""
    return [ln for ln in lines[:-2] if stamp(ln)[0] < at_ms * MS] + lines[-2:]


UNICAST, OTHER = 0x0A0B0C0D0E02, f.be(0x0A0B0C0D0E0F00FF, 8).hex()
#: The false logs of #879's two reviews, and their like, on the run without load: what answers a command, how the log
#: ends, and how many samples it holds. Each: its name, the log, and the words of its finding.
FALSE_LOGS = (
    # an AECP response is its command's only with the same command_type, controller, target and no unsolicited bit
    ('aecp-answer-of-another-type', lambda: patched(clean().text(), is_response(0x6100, 'aecp'), 36, '0007'),
     'answers no open command'),
    ('aecp-answer-unsolicited', lambda: patched(clean().text(), is_response(0x6100, 'aecp'), 36, '80'),
     'answers no open command'),
    ('aecp-answer-to-another-controller', lambda: patched(clean().text(), is_response(0x6100, 'aecp'), 26, OTHER),
     'aecp-read_descriptor_entity-0 (sequence_id 0x6100) has no final response'),
    ('aecp-answer-to-another-station', lambda: patched(clean().text(), is_response(0x6100, 'aecp'), 0,
                                                       f.be(UNICAST, 6).hex()), 'answers no open command'),
    ('aecp-answer-of-another-entity', lambda: patched(clean().text(), is_response(0x6100, 'aecp'), 18, OTHER),
     'aecp-read_descriptor_entity-0 (sequence_id 0x6100) has no final response'),
    ('aecp-answered-twice', lambda: sent_again(clean().text(), is_response(0x6100, 'aecp')),
     'AECP: the response at cycle'),
    # an ACMP response is its command's only with the same parties
    ('bind-answer-to-another-controller', lambda: patched(clean().text(), every(logged.BIND_RX_RESPONSE), 26, OTHER),
     'the BIND_RX acmp-bind-0 (sequence_id 0x4100) has no BIND_RX_RESPONSE'),
    ('bind-answer-of-another-listener', lambda: patched(clean().text(), every(logged.BIND_RX_RESPONSE), 42, OTHER),
     'the BIND_RX acmp-bind-0 (sequence_id 0x4100) has no BIND_RX_RESPONSE'),
    ('bind-answered-twice', lambda: sent_again(clean().text(), every(logged.BIND_RX_RESPONSE)),
     '(type 7) answers no open command'),
    ('answer-to-no-command', lambda: dropped(clean().text(), tagged('acmp-unbind-0')),
     '(type 9) answers no open command'),
    ('no-unbind-answer', lambda: unsent(clean().text(), every(logged.UNBIND_RX_RESPONSE)),
     'the UNBIND_RX acmp-unbind-0 (sequence_id 0x4101) has no UNBIND_RX_RESPONSE'),
    ('unbind-refused', lambda: clean(unbind_status=1).text(),
     'the UNBIND_RX_RESPONSE to acmp-unbind-0 (sequence_id 0x4101) carries status 1, not SUCCESS'),
    ('unbind-that-names-a-talker', lambda: patched(clean().text(), every(logged.UNBIND_RX_RESPONSE), 34, OTHER),
     'not zeros (Milan v1.2 Table 5.36)'),
    # a refused probe, and one answered SUCCESS but followed by the 4 s retry's arm, not TMR_NO_TK's 10 s
    ('probe-refused', lambda: clean(talker_status=1, handling_ms=4000).text(), 'refuses it (status 1)'),
    ('probe-handled-as-a-refusal', lambda: clean(handling_ms=4000).text(), 'not TMR_NO_TK (10000 ms)'),
    ('probe-to-another-talker', lambda: patched(clean().text(), every(g.PROBE_TX), 34, OTHER), 'names other parties'),
    # fewer samples than the run asked for
    ('a-draw-short', lambda: dropped(clean().text(), tagged('aecp-get_configuration-1')),
     'AECP: the log carries 1 of these commands, the run asked for 2'),
    ('a-probe-short', lambda: unsent(clean().text(), nth_maap(g.MAAP_PROBE, 4)),
     'MAAP: 3 PROBEs before the first ANNOUNCE'),
    ('no-advertise-timer', lambda: without(clean().text(), slot_arm(0, ADP_STARTUP + g.ADP_ADVERTISE_MS)),
     'ADP: no advertise timer armed after the ENTITY_AVAILABLE'),
    # frames that never got to the wire, and logs that stop early
    ('commit-that-never-left', lambda: dropped(clean().text(), lambda ln: ln.startswith(('MTX', 'TXW')) and stamp(
        ln)[0] in (260 * MS + 40_020, 260 * MS + 40_036)), 'never left KL_mbx'),
    ('egress-that-never-reached-the-mac', lambda: dropped(clean().text(), lambda ln: ln.startswith(
        f'TXW {260 * MS + 40_036} ')), 'never reached the MAC'),
    ('cut-log', lambda: ended(clean().text(), 1650), 'the model ran to 1799: it is cut'),
    ('empty-log', list, 'the model did not complete: no tally'),
    ('frame-missing-from-the-log', lambda: without(clean().text(), nth_maap(g.MAAP_ANNOUNCE, 1)), 'the model counts'),
    # the line: each beat at 10 bus cycles, 640 Mb/s (#879's first model); a frame before the last one's gap; and a
    # datapath that made the line wait
    ('slow-line', lambda: slowed(clean().text()), 'frames off 1 Gb/s'),
    ('frame-inside-the-gap', lambda: inserted(clean().text(), received(100 * MS + paced(70) + 4, '-', LOAD_FRAME)),
     'frames closer than the gap'),
    ('refused-beats', lambda: [ln.replace('rx_stalls=0', 'rx_stalls=125000') for ln in clean().text()],
     'the datapath refused 125000 received beats'),
    ('streams-without-load', streaming, 'STREAMS: a run without load carries 1 streams'),
    # a loaded run's log graded as one without load; LOADED_LOGS has the reverse
    ('load-never-asked-for', lambda: loaded().text(), "is not in the run's stimulus"),
)
#: The same on the loaded run, graded against its plan.
LOADED_LOGS = (
    ('load-asked-for-and-absent', lambda: clean().text(), 'LOAD: 0 offers of load acmp, its stimulus has 2'),
    ('load-queued-and-never-received', lambda: dropped(loaded().text(), tagged('load-')),
     'offer 0 of load acmp: 0 of its 3 frames were received'),
    ('step-burst-in-part', lambda: loaded(in_part=True).text(),
     'offer 0 of load acmp: 2 of its 3 frames were received'),
    ('step-burst-after-its-command', lambda: moved(loaded().text(), tagged('load-aecp-1'), 40_000),
     "offer 1 of load aecp: it was not in before its draw's command ended"),
    ('deadline-burst-late', lambda: loaded(adp_late=40_000).text(), 'LOAD: the burst of load adp for the expiry'),
    ('arm-without-its-burst', lambda: dropped(loaded().text(), lambda ln: ln.startswith('LOAD') and ln.split()[2] ==
                                              'maap' and stamp(ln)[0] < 100 * MS), 'offers of load maap for 5 arms'),
    # an echo lost after unrelated frames filled a history, and a received frame no tag accounts for
    ('echo-skipped-after-the-announce', lambda: loaded(skip_after_announce=True).text(),
     f'LOAD: 1 echoes of load maap skipped on interface 0 at cycle {1680 * MS + 1000}, after its first ANNOUNCE left'),
    ('received-frame-unaccounted', lambda: loaded(untagged=True).text(),
     'LOAD: 21 delivered load frames and 4 a draw (2 draws) are not the 30 frames the model received'),
    # an offer whose tag more frames reached than it queued: a frame counted twice, or another offer's
    ('load-offer-over-delivered', lambda: loaded(over_delivered=True).text(),
     'LOAD: 4 frames of offer 0 of load acmp were received, 3 were queued'),
    # the streams the shape sends: how many, their frames' length and cadence, none missing, all of the run
    ('no-stream', lambda: loaded(stream=[]).text(), 'STREAMS: 0 streams on the wire, interface 0 declares 1'),
    ('stream-at-half-its-cadence', lambda: loaded(stream=stream_lines(step=2 * STREAM_STEP)).text(),
     'a frame every 250.000 us, class A sends one every 125 us'),
    ('stream-of-short-frames', lambda: loaded(stream=stream_lines(octets=66)).text(),
     'frames of [66] octets, the shape sends 90'),
    ('stream-with-a-frame-missing', lambda: dropped(loaded().text(), lambda ln: ln.startswith(
        f'TXS {STREAM_BEGIN + 4000 * STREAM_STEP} ')), 'frames are missing'),
    ('stream-after-the-draws-began', lambda: loaded(stream=stream_lines(STREAM_BEGIN + 60 * MS)).text(),
     'after the first draw began'),
    ('stream-that-stops', lambda: loaded(stream=stream_lines(end=1700 * MS)).text(), 'before the log ends'),
)
#: The clean logs, each graded at its interfaces and ANNOUNCEs, which must pass: each with its plan, the load it must
#: report (None: not compared). The zero ADP delay is a legal draw, 2 ms over the graded lower limit (#919).
CLEAN = (('clean', lambda: clean().text(), 1, 1, g.Plan(), None),
         ('clean-announce-interval', lambda: announced().text(), 1, 2, g.Plan(), None),
         ('zero-adp-delay', lambda: announced(ZERO_DELAY).text(), 1, 2, g.Plan(), None),
         ('clean-two-interfaces', lambda: two_interfaces(clean().text()), 2, 1, g.Plan(), None),
         # an echo found after UNRELATED frames sent since the ANNOUNCE; the deadline past the end queued, not met; a
         # cancelled arm's burst delivered, not met (LOADED)
         ('clean-loaded', lambda: loaded().text(), 1, 1, PLAN, LOADED))


def outcome(lines: list[str], sys_hz: int, interfaces: int, announces: int, plan: g.Plan = g.Plan()) -> list[str]:
    """The grade's words: its refusal, or its findings."""
    try:
        return g.grade('\n'.join(lines) + '\n', sys_hz, 2, interfaces, announces, plan)[1]
    except g.Refused as why:
        return [f'REFUSED: {why}']


def delayed_maap(text: str, sys_hz: int) -> str | None:
    """A real log with the first timer-driven MAAP PROBE's egress delayed past the reserve: its stamps at the MAC
    one millisecond more than the 11 ms reserve later (#868 item 4's planted egress delay); None for a log with no
    such PROBE."""
    shift = int((g.MAAP_RESERVE_MS + 1) * sys_hz // 1000)
    lines = text.splitlines()
    pick = nth_maap(g.MAAP_PROBE, 2)
    for n, line in enumerate(lines):
        if pick(line):
            w = line.split()
            lines[n] = ' '.join([w[0], str(int(w[1]) + shift), str(int(w[2]) + shift), *w[3:]])
            return '\n'.join(lines) + '\n'
    return None


def plants(text: str, sys_hz: int, draws: int, interfaces: int, announces: int, plan: g.Plan) -> int:
    """Each plant on a real log, graded, with the words it must be graded by; the number that escaped."""
    escaped = 0
    for name, log, hz, wanted in (
            ('egress-past-reserve', delayed_maap(text, sys_hz), sys_hz, 'is not under 11.0 ms'),
            ('shifted-clock', text, sys_hz * 5 // 4, 'the clock is shifted')):
        if log is None:
            print(f'plant {name}: ESCAPED: the log has no timer-driven MAAP PROBE to plant it on')
            escaped += 1
            continue
        try:
            words = g.grade(log, hz, draws, interfaces, announces, plan)[1]
        except g.Refused as why:
            words = [f'REFUSED: {why}']
        hit = [w for w in words if wanted in w and (name != 'egress-past-reserve' or w.startswith('maap.egress'))]
        print(f'plant {name}: {"caught" if hit else "ESCAPED"}: {hit[0] if hit else words[:1] or "no finding"}')
        escaped += not hit
    return escaped


def planted_deadline_load(text: str) -> str:
    """A loaded script whose ADP deadline load also carries one of ACMP's GET_RX_STATEs, a draw channel's record."""
    get = s.budget.acmp_cmd(POINT, 'GET_RX_STATE', 0, 0x7200).hex()
    lines = [f'{line} 0/{get}' if line.startswith('defload adp ') else line for line in text.splitlines()]
    return '\n'.join(lines) + '\n'


#: The stimulus's own control: no deadline load may reach a draw's channel (wire_scenario.deadline_loads_clear),
#: which run.py enforces on every script it writes.
SCRIPT_CONTROLS = (
    ('clean-loaded-script', lambda: s.script(POINT, 2, 3, True), ''),
    ('deadline-load-on-a-draw-channel', lambda: planted_deadline_load(s.script(POINT, 2, 3, True)),
     'the deadline load adp reaches the acmp channel'),
)


def reuse_words(edited: str | None) -> list[str]:
    """wire_build.reused()'s words on a stand-in build directory recorded by wire_build.inputs itself, after
    `edited`'s recorded digest is made another, as an edit of that source after the build leaves it (None: the
    record as made)."""
    import tempfile
    import wire_build
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        for rel in ('image/ctrl_app.elf', 'image/adp_entity_gen.h', 'soc/gateware/rom.init', 'wire_config.hpp',
                    f'split/{wire_build.SPLIT_ARCHIVE}', 'native/Vsim'):
            (out / rel).parent.mkdir(parents=True, exist_ok=True)
            (out / rel).write_text(f'stand-in {rel}\n')
        spec = dict(elf=str(out / 'image/ctrl_app.elf'),
                    sources=[str(wire_build.ROOT / 'hdl/milan/mailbox/KL_mbx_wb.sv')])
        spec['inputs'] = wire_build.inputs(out, spec)
        spec['executable_sha256'] = wire_build.digest(out / 'native/Vsim')
        if edited is not None:
            if edited not in spec['inputs']:
                return [f'{edited} is not recorded']
            spec['inputs'][edited] = '0' * 64
        (out / 'build.json').write_text(json.dumps(spec))
        try:
            wire_build.reused(out)
        except RuntimeError as why:
            return [str(why)]
    return []


#: The reuse guard's controls (#868): a build is refused once any source it was built from changed, the split
#: top's, the datapath's, KL_mbx's, the split recipe's and the firmware's among them (wire_build.inputs).
REUSE_CONTROLS = (('clean-reuse', None, ''),
                  *((f'reuse-after-an-edit-of-{key.rsplit("/", 1)[-1]}', key, f"'{key}'") for key in (
                      'tb/verilator/milan_dp/tb_split_top.sv', 'hdl/milan/milan_datapath.sv',
                      'hdl/milan/mailbox/KL_mbx.sv', 'tb/verilator/milan_dp/Makefile', 'build:image/adp_entity_gen.h',
                      'tree:firmware')))


def runner() -> ModuleType:
    """This bench's run.py by its path: another harness on sys.path has a module of that name."""
    spec = importlib.util.spec_from_file_location('wire_run', HERE / 'run.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def stand_in(tmp: Path, run: ModuleType) -> tuple[Path, dict, Path]:
    """A build of point 1x1 whose model only writes a line, one run made on it through run.py, and that run's
    directory, with the results an older run left in it."""
    build, out = tmp / 'build', tmp / 'run'
    for folder in (build / 'native', build / 'soc/gateware', build / 'image', out):
        folder.mkdir(parents=True)
    model = build / 'native/Vsim'
    model.write_text('#!/bin/sh\necho a stand-in log\n')
    model.chmod(0o755)
    (build / 'image/adp_entity_gen.h').write_text(''.join(
        f'.{key} = {value:#x}u\n' for key, value in (('entity_id', ENTITY), ('mac', ENTITY_MAC), (
            'talker_stream_sources', 2), ('listener_stream_sinks', 2))))
    for name in run.RESULTS:
        (out / name).write_text('an older run\n')
    spec = dict(point='1x1', shape='endstation_ax7101_1x1_tdm8', interfaces=1, elf=str(build / 'image/ctrl_app.elf'),
                streams=STREAMS, sys_hz=SYS_HZ, executable_sha256=run.digest(model))
    run.finish_model(run.start_model(build, spec, out, dict(point='1x1', draws=2, seed=0, load='composed',
                                                            announces=1)), out)
    return build, spec, out


def rewritten(path: Path, **changes: object) -> None:
    """A run's record with some of its fields made others."""
    path.write_text(json.dumps(dict(json.loads(path.read_text()), **changes)))


#: The run record's controls (#879): a run's directory changed after the run, by one edit of (its spec, its directory).
RECORD_CONTROLS = (
    ('clean-record', lambda spec, out: None, ''),
    ('older-results-left', lambda spec, out: (out / 'results.json').write_text('an older run\n'),
     'results.json is there'),
    ('log-of-another-run', lambda spec, out: (out / 'wire.log').write_text('another log\n'), 'the log is not the one'),
    ('build-of-another-day', lambda spec, out: spec.update(executable_sha256='0' * 64), 'the build is not the one'),
    ('run-of-another-point', lambda spec, out: spec.update(point='8x8'), 'the point is not the one'),
    ('stimulus-edited', lambda spec, out: (out / 'wire.txt').write_text('quit\n'), 'the stimulus is not the one'),
    ('record-of-another-load', lambda spec, out: rewritten(out / 'run.json', load='none'),
     "is not the one its record's draws, seed, load and ANNOUNCEs give"),
    ('model-that-failed', lambda spec, out: rewritten(out / 'run.json', status=134), 'the native model exited 134'),
    ('model-that-never-ended', lambda spec, out: rewritten(out / 'run.json', status=None), 'the native model exited'),
)


def record_words(edit: Callable[[dict, Path], object]) -> list[str]:
    """run.recorded()'s words on a stand-in run after one edit; results an older run left count as words too."""
    import tempfile
    run = runner()
    with tempfile.TemporaryDirectory() as tmp:
        _, spec, out = stand_in(Path(tmp), run)
        edit(spec, out)
        words = [f'{name} is there before any grade' for name in run.RESULTS if (out / name).exists()]
        try:
            run.recorded(spec, out)
        except ValueError as why:
            words.append(str(why))
        return words


def shown(name: str, words: list[str], wanted: str) -> int:
    """One control's line: 1 when it failed, that is, words where none are wanted or none that are."""
    hit = next((w for w in words if wanted and wanted in w), None)
    if not wanted:
        print(f'control {name}: {"FAIL " + repr(words) if words else "PASS"}')
        return bool(words)
    print(f'control {name}: {"caught: " + hit if hit else "ESCAPED: " + repr(words[:3])}')
    return hit is None


def main() -> int:
    """Every control; exit 1 when a clean log fails or any control escapes."""
    results = [shown(name, s.deadline_loads_clear(script()), wanted) for name, script, wanted in SCRIPT_CONTROLS]
    results += [shown(name, reuse_words(edited), wanted) for name, edited, wanted in REUSE_CONTROLS]
    results += [shown(name, record_words(edit), wanted) for name, edit, wanted in RECORD_CONTROLS]
    for name, log, interfaces, announces, plan, load in CLEAN:
        result, words = g.grade('\n'.join(log()) + '\n', SYS_HZ, 2, interfaces, announces, plan)
        met = {r['path']: r['in_a_poll'] for r in result['rows'] if r.get('in_a_poll')}
        if met != {'acmp.unbind_rx': 1}:
            words.append(f'samples in a poll {met}, not the first unbind alone')
        if load is not None and result['load'] != load:
            words.append(f"load {result['load']}, not {load}")
        results.append(shown(name, words, ''))
    results += [shown(name, outcome(log(), sys_hz, interfaces, announces), wanted)
                for name, log, sys_hz, interfaces, announces, wanted in CONTROLS]
    results += [shown(name, outcome(log(), SYS_HZ, 1, 1), wanted) for name, log, wanted in FALSE_LOGS]
    results += [shown(name, outcome(log(), SYS_HZ, 1, 1, PLAN), wanted) for name, log, wanted in LOADED_LOGS]
    print(f'ctrl_wire_timing self-test: {len(results)} controls, {sum(results)} failed')
    return 1 if any(results) else 0


if __name__ == '__main__':
    raise SystemExit(main())
