# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Synthetic logs for the wire-timing grader's controls (#665, #868), and the edits that make false ones of them.

A synthetic log is wire_main.cpp's output for two draws, written from the
frames the stimulus sends and the answers a correct entity gives: each bind
answered and its PROBE_TX's answer handled, each unbind and AEM command
answered, every frame's beats and gaps at the line's rate, MAAP's
acquisition (four PROBEs on three probe expiries, then the ANNOUNCE on the
last) and ADP's first ENTITY_AVAILABLE, each commit leaving KL_mbx (MTX)
before the MAC. The announce log adds a second ANNOUNCE and ADP's periodic
ENTITY_AVAILABLEs over 34 s, and the loaded log the bursts of a plan and one
stream. Its plan is read from a script of wire_scenario's own, the loads cut
to a few records, one of them on interface 1 (LOADED_SCRIPT). The controls
themselves are wire_selftest.py's.

The PHY's side is a poll of its frames every 125 ms and the link word it
publishes, down first (#1268).
"""
from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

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
#: ADP's first delay, armed in the millisecond after the PHY's start-up published the link up (Milan v1.2 5.6.3.5.3),
#: and its deadline; and its periodic delays (Table 5.50); in ms.
LINK_ARM_MS, ADP_FIRST = 38, 404
ADP_DELAYS = (1200, 3000, 1, 2500, 3999)
ZERO_DELAY = (1200, 3000, 0, 2500, 3999)


def acmp_frame(kind: int, seq: int, sa: int) -> str:
    """An ACMP frame of one message type and sequence_id, as hex."""
    return f.acmp(kind, sa, f.Acmp(controller=s.CTL1, talker=s.budget.TALKER_A, listener=ENTITY, talker_uid=1,
                                   sequence=seq)).hex()


#: The octets of a whole answer to each AEM or MVU command, by its name.
ANSWER_OCTETS = {name: octets + 4 * (name == 'get_avb_info') for name, _, _, octets in g.AECP_ROWS}   # one mapping


def answered(command: bytes, octets: int, status: int = 0) -> str:
    """An AECP command's response of so many octets: its addresses exchanged, its message_type the response's (0 to 1,
    6 to 7), with a status and its own control_data_length; a GET_AVB_INFO's counts one msrp_mapping."""
    frame = bytearray(command[6:12] + command[0:6] + command[12:])[:octets].ljust(octets, b'\0')
    frame[15] = (frame[15] & 0xF0) | g.AECP_RESPONSE_OF[frame[15] & 0x0F]
    frame[16:18] = f.be(status << 11 | octets - 26, 2)
    if frame[36:38] == g.GET_AVB_INFO:
        frame[56:58] = f.be(1, 2)
    return bytes(frame).hex()


#: The synthetic PHY: the start-up's millisecond, so that the first draw's unbind (160 ms) meets the poll after it; its
#: frames 146 us each and 150 us apart (#919).
FIRST_POLL_MS, POLL_MS, MDIO_CYCLES, MDIO_STEP = 35, 125, 14_600, 15_000


def mdio(trace: str) -> tuple[tuple[int, int, bool], ...]:
    """The frames of a trace, <address>.<register> each, a write marked w."""
    pairs = [(word.rstrip('w').split('.'), word.endswith('w')) for word in trace.split()]
    return tuple((int(address), int(register), written) for (address, register), written in pairs)


#: Each poll's frames and word, written out here and not taken from wire_phy.py: a grader whose own content loses a
#: frame fails the clean logs. The probe of address 0, the start-up at address 1, and every poll after it.
MISSED = (mdio('0.2'), 0)
START_UP = (mdio('1.2 1.1 1.15 1.4 1.9 1.0 1.9w 1.4w 1.0w 1.4 1.9 1.1 1.17 1.0 1.15'), 13)
STEADY = (mdio('1.1 1.17 1.0 1.15'), 13)
#: The cycle the start-up publishes the link up at.
LINK_AT = FIRST_POLL_MS * MS + 20 + len(START_UP[0]) * MDIO_STEP


def polled(ms_count: int) -> list[str]:
    """The PHY's lines: link down as the poll arms and as the probe of address 0 misses, then the start-up and each
    poll after it, every one's frames and the word it publishes (MISSED, START_UP and STEADY)."""
    out = [f'PHYP {MS} 0', *one_poll((FIRST_POLL_MS - 1) * MS, MISSED)]
    for n, begin in enumerate(range(FIRST_POLL_MS * MS + 20, (ms_count - 1) * MS, POLL_MS * MS)):
        out += one_poll(begin, STEADY if n else START_UP)
    return out


def one_poll(begin: int, content: tuple, gap: int = 0) -> list[str]:
    """One poll's lines from its first frame on: its frames, the later ones `gap` cycles on, and its word."""
    out, (frames, word) = [], content
    for n, (address, register, written) in enumerate(frames):
        at = begin + n * MDIO_STEP + (gap if n else 0)
        out += [f'PHYF {at} {at + MDIO_CYCLES} {address} {register}']
        out += [f'PHYW {at + MDIO_CYCLES} {address} {register} 0'] if written else []
    return [*out, f'PHYP {begin + len(frames) * MDIO_STEP + gap} {word}']


def steady(line: str) -> bool:
    """One of the PHY's lines after its start-up."""
    return line.startswith('PHY') and int(line.split()[1]) >= (FIRST_POLL_MS + POLL_MS) * MS


def repolled(text: list[str], begin_ms: int, *polls: list[str]) -> list[str]:
    """The log with other lines (one_poll) in place of the poll that starts in that millisecond."""
    kept = without(text, lambda ln: of_poll(ln, begin_ms, begin_ms + 60, 'PHY'))
    return inserted(kept, *(line for poll in polls for line in poll))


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


def received(at: int, tag: str, frame: str, interface: int = 0) -> str:
    """A frame received from `at`, as the model logs it: at the MAC, or at the bench's interface past the first, a
    byte each bus cycle."""
    size = len(frame) // 2
    if interface:
        return f'RXB {at} {at + size - 1} {interface} {size} {tag} {frame}'
    return f'RXW {at} {at + paced(size)} {size} {tag} {frame}'


def log_line(kind: str, at: int, frame: str) -> str:
    """A frame sent at the MAC from `at`, as the model logs it."""
    size = len(frame) // 2
    return f'{kind} {at} {at + paced(size)} {size} {frame}'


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


#: This entity's ENTITY_AVAILABLE, as hex.
AVAILABLE = f.adp(f.ADP_AVAILABLE, ENTITY, ENTITY_MAC, f.Adp(valid_time=10)).hex()


def advertising(log: Synth, delays: tuple[int, ...] = (), advertise_ms: int = g.ADP_ADVERTISE_MS,
                late_cycles: int = 400, twice: bool = False,
                first: tuple[int, int] = (LINK_ARM_MS, ADP_FIRST)) -> None:
    """ADP on interface 0: the first delay (`first`: the ms it is armed in and the one it ends in), its ENTITY_AVAILABLE
    and the advertise timer armed after it; then each advertise expiry's delay and its ENTITY_AVAILABLE (Milan v1.2
    5.6.3.5)."""
    log.arm(first[0] * MS, 0, first[1])
    expiry = first[1]
    for delay in (None, *delays):
        if delay is not None:
            log.arm(expiry * MS + 300, 0, expiry + delay)
            expiry += delay
        log.send(expiry * MS + late_cycles, 'adp', AVAILABLE)
        if twice and delay is not None:   # the same expiry's ENTITY_AVAILABLE sent a second time, a millisecond on
            log.send(expiry * MS + late_cycles + MS, 'adp', AVAILABLE)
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
    talker's status with the timer the entity then arms (ms), each draw's row of AECP_COMMANDS, and the rows its tags
    name when those are others."""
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
    tags: tuple[int, ...] | None = None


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
        octets = ANSWER_OCTETS[name]
        tag = s.AECP_COMMANDS[(changes.tags or commands)[k]][0]
        log.lines.append(received(cmd_at, f'aecp-{tag}-{k}', command.hex()))
        if interim:
            log.send(cmd_at + 1000, 'aecp', answered(command, octets, g.AECP_IN_PROGRESS))
        log.send(cmd_at + aecp_cycles - 136 - (paced(octets) - paced(60)), 'aecp',
                 answered(command, octets, aecp_status if k == 0 else 0))


def clean(probe_draws: tuple[int, ...] = PROBE_DRAWS, late_arm_ms: int = 0, first: int = ADP_FIRST,
          **changes: object) -> Synth:
    """The draws, MAAP's acquisition and ADP's first advertisement, due at `first` ms, over 1.8 s."""
    log = Synth(1800)
    draws(log, Changes(**changes))
    acquisition(log, probe_draws=probe_draws, late_arm_ms=late_arm_ms)
    advertising(log, first=(LINK_ARM_MS, first))
    return log


def long_first(delay: int, armed_ms: int = LINK_ARM_MS) -> list[str]:
    """The draws, the acquisition and a first advertisement whose delay (ms) was armed in that millisecond."""
    log = Synth(armed_ms + delay + 100)
    draws(log)
    acquisition(log)
    advertising(log, first=(armed_ms, armed_ms + delay))
    return log.text()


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
#: The scripts the synthetic logs are graded against: wire_scenario's own for two draws, and the loaded one's with each
#: load cut to a few records: a frame of interface 0, one of interface 1, an echo of interface 0's ANNOUNCE and, before
#: a draw's command, one more frame of interface 0.
CLEAN_SCRIPT = s.script(POINT, 2)
ECHO = f'0/echo/{logged.ECHO_OF}/6={f.be(s.budget.CTL_MAC, 6).hex()}/15=01'
ITEMS = {name: f'0/{LOAD_FRAME} 1/{SRP_FRAME} {ECHO}' + (f' 0/{SRP_FRAME}' if name in s.DRAW_CHANNELS else '')
         for name in ('acmp', 'aecp', 'maap', 'adp')}
LOADED_SCRIPT = '\n'.join(f'defload {w[1]} {ITEMS[w[1]]}' if (w := line.split(None, 2))[0] == 'defload' else line
                          for line in s.script(POINT, 2, load=True).splitlines())
#: Without their waits for a poll: these logs' commands keep times of their own; the self-test gives a plan its waits.
UNLOADED, PLAN = (replace(g.plan_of(script, STREAMS), waits=()) for script in (CLEAN_SCRIPT, LOADED_SCRIPT))
ANNOUNCE = bytes.fromhex(maap_frame(g.MAAP_ANNOUNCE))


@dataclass(frozen=True)
class Queued:
    """One offer as the model queues it: its load's name and offer number, the timer slot whose arm queued it (None: a
    step), whether interface 0's ANNOUNCE has left, so the echo is made, and which of its frames never came."""
    name: str
    k: int
    trigger: int | None = None
    after: bool = False
    lost: tuple[int, ...] = ()


def offer(log: Synth, at: int, begin: int, queued: Queued) -> None:
    """One LOAD line as the model prints it (queued at `at`, its frames from `begin`), and its frames but the lost ones
    received back to back on their interface with the offer's tag, load-<name>-<k>."""
    q = queued
    frames, skipped = logged.Offer(begin, q.name, 0, 0, at, q.trigger, [0, 0], {0: ANNOUNCE} if q.after else {}).due(
        PLAN.records[q.name])
    log.lines.append(f'LOAD {begin} {q.name} {sum(map(len, frames))} {sum(skipped)} {at} '
                     f'{"-" if q.trigger is None else q.trigger} {",".join(map(str, skipped))}')
    free, n = [begin, begin], 0
    for interface, own in enumerate(frames):
        for frame in own:
            if n not in q.lost:
                log.lines.append(received(round(free[interface] / 2) * 2, f'load-{q.name}-{q.k}', frame.hex(),
                                          interface))
            free[interface] += spaced(len(frame)) if interface == 0 else len(frame)
            n += 1


def stream_lines(begin: int = STREAM_BEGIN, end: int = 1800 * MS, step: int = STREAM_STEP, n: int = 0,
                 octets: int = STREAMS['octets']) -> list[str]:
    """A stream's lines as the model prints them: its header once, then its frames, one every `step` cycles."""
    head = STREAM_FRAME[:60] if n == 0 else STREAM_FRAME[:58] + f'{n:02x}'
    return [f'STREAM {begin} {n} {head}'] + [f'TXS {at} {at + paced(octets)} {n} {octets} {k & 0xFF}'
                                              for k, at in enumerate(range(begin, end, step))]


@dataclass(frozen=True)
class Bursts:
    """What a control changes in the loaded log (loaded()): an echo of the cancelled arm's offer, after the ANNOUNCE,
    skipped, as a history the unrelated frames filled leaves it; a frame of the first offer received untagged; a
    fourth frame of its three received under its tag; its last frame never received; the stream's lines; ADP's first
    burst that many cycles late; the millisecond ADP's first delay ends in."""
    skip_after_announce: bool = False
    untagged: bool = False
    over_delivered: bool = False
    in_part: bool = False
    stream: list[str] | None = None
    adp_late: int = 0
    first: int = ADP_FIRST


def loaded(**changes: object) -> Synth:
    """clean() under a load as the model logs it: a step's offer before each bind and AEM command, its echo skipped
    (no ANNOUNCE yet); an offer at each of ADP's and MAAP's arms, a lead before its deadline, the last ones' past
    the log's end, and one the same pass cancels before its deadline (as the firmware's final probe expiry arms a
    probe deadline and cancels it for the announce), its burst delivered whole and meeting no expiry; then, after
    the ANNOUNCE, UNRELATED frames sent, each right behind one of the stream's; and `changes` (Bursts)."""
    c = Bursts(**changes)
    log = clean(first=c.first)
    log.send(50 * MS, 'srp', ADVERTISE)
    log.lines += stream_lines() if c.stream is None else c.stream
    for k, at in enumerate((100 * MS, 200 * MS)):
        offer(log, at - 5000, at - 5000, Queued('acmp', k, lost=(1,) if c.in_part and k == 0 else ()))
        offer(log, at + 80 * MS - 5000, at + 80 * MS - 5000, Queued('aecp', k))
    if c.over_delivered:
        log.lines.append(received(100 * MS - 4000, 'load-acmp-0', LOAD_FRAME))
    slot = g.MAAP_FIRST_SLOT_IFS
    log.arm(1680 * MS + 1000, slot, CANCELLED_DEADLINE)
    log.arm(1680 * MS + 1500, slot, CANCELLED_DEADLINE, op=2)
    for name, slot in (('maap', g.MAAP_FIRST_SLOT_IFS), ('adp', g.ADP_FIRST_SLOT_IFS)):
        made = [(int(w[1]), int(w[3])) for w in map(str.split, log.lines) if w[0] == 'TMR' and
                (int(w[2], 16) & 0xFF) == slot and int(w[2], 16) >> 30 == logged.TMR_ARM]
        for k, (at, deadline) in enumerate(sorted(made)):
            late = c.adp_late if name == 'adp' and k == 0 else 0
            after = at > 1640 * MS and not c.skip_after_announce   # the ANNOUNCE has left, so an echo of it is found
            offer(log, at, max(at, deadline * MS - s.LOAD_LEAD_CYCLES) + late, Queued(
                name, k, slot, after, () if deadline < 1800 else tuple(range(4))))
    if c.untagged:
        log.lines = [ln.replace('load-acmp-0', '-', 1) if ln.startswith(f'RXW {100 * MS - 5000} ') else ln
                     for ln in log.lines]
    for n in range(UNRELATED):
        log.send((1700 + n) * MS + 9_000 + 92 - 36, 'srp', SRP_FRAME)
    return log


#: The probe deadline the loaded log's final probe expiry arms and cancels, inside the log (ms).
CANCELLED_DEADLINE = 1720
#: The load the clean loaded log must report: queued, delivered and met kept apart (#868). MAAP's 5 arms queue 5
#: bursts; 4 are delivered (the last one's deadline is past the log) and 3 meet an expiry (the cancelled arm's burst
#: is delivered and meets none); ADP's 2 arms queue 2, the first delay's delivered and met.
NONE_YET = dict(armed=0, partial_offers=0, expiries_met=0, short_arms=0, unfired_arms=0)
LOADED = {name: dict(NONE_YET, queued_offers=2, queued_frames=6, skipped=2, delivered_offers=2, delivered_frames=6)
          for name in ('acmp', 'aecp')}
LOADED['maap'] = dict(NONE_YET, queued_offers=5, queued_frames=11, skipped=4, armed=5, delivered_offers=4,
                      delivered_frames=9, expiries_met=3, unfired_arms=2)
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


def inserted(lines: list[str], *more: str) -> list[str]:
    """The log with more lines, in cycle order."""
    return sorted([*lines[:-2], *more], key=stamp) + lines[-2:]


def polled_as(content: tuple) -> list[str]:
    """The clean log, each poll after the start-up of another content."""
    text = clean().text()
    starts = [int(ln.split()[1]) for ln in text if ln.startswith('PHYF') and ln.endswith(' 1 1') and steady(ln)]
    return inserted(without(text, steady), *(line for at in starts for line in one_poll(at, content)))


def ready_at(lines: list[str], cycle: int) -> list[str]:
    """The log with its ready line at another cycle."""
    return worded(lines, lambda ln: ln.startswith('READY'), 1, str(cycle))


def started_late(lines: list[str]) -> list[str]:
    """The log of an image whose link is up before it starts ADP: the ready line after the PHY's start-up."""
    return ready_at(lines, (LINK_ARM_MS + 1) * MS)


def armed_before(lines: list[str], at: int, delay: int) -> list[str]:
    """The log with one more arm of the ADP slot, of so many ms, at a cycle before an arm it holds."""
    return inserted(lines, f'TMR {at} {(1 << 30) | (1 << 8):08x} {at // MS + delay}')


def published(at: int, word: int) -> list[str]:
    """The clean log, the publication at one cycle of another word."""
    return worded(clean().text(), lambda ln: ln.startswith(f'PHYP {at} '), 2, str(word))


def extra_egress(lines: list[str]) -> list[str]:
    """An ACMP frame leaving KL_mbx with no commit."""
    return inserted(lines, 'MTX 999999999 0 1')


def cancelled(lines: list[str]) -> list[str]:
    """The first probe deadline cancelled before it came."""
    return inserted(lines, f'TMR {300 * MS} {(2 << 30) | 2:08x} 598')


def dropped(lines: list[str], pick: Callable[[str], bool]) -> list[str]:
    """The log without some of its lines, its SUMMARY made again: what a false log hides."""
    return recounted(without(lines, pick))


def received_tag(line: str) -> str:
    """The tag of a received frame's line, at the MAC or at the bench's interface past the first."""
    return line.split()[5 if line.startswith('RXB') else 4]


def tagged(start: str) -> Callable[[str], bool]:
    """The frames received, on any interface, whose tag starts so."""
    return lambda ln: ln.startswith(('RXW', 'RXB')) and received_tag(ln).startswith(start)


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


def is_load(line: str, tag: str) -> bool:
    """A frame received, on any interface, with that tag."""
    return line.startswith(('RXW', 'RXB')) and received_tag(line) == tag


def shorted(lines: list[str], name: str, k: int, interface: int | None = None) -> list[str]:
    """The log of a model that offered less: the frames of a load's k-th offer (those of one interface, or all) gone
    from the log, from the offer's own count and from the SUMMARY."""
    kinds = ('RXW', 'RXB') if interface is None else ('RXB',) if interface else ('RXW',)
    out = without(lines, lambda ln: ln.startswith(kinds) and is_load(ln, f'load-{name}-{k}'))
    line = [ln for ln in out if ln.startswith('LOAD') and ln.split()[2] == name][k]
    left = 0 if interface is None else int(line.split()[3]) - (len(lines) - len(out))
    return recounted(worded(out, lambda ln: ln == line, 3, str(left)))


def begun(lines: list[str], name: str, k: int, cycles: int) -> list[str]:
    """The log with the k-th offer of a load begun `cycles` later (before zero, earlier), its frames with it."""
    line = [ln for ln in lines if ln.startswith('LOAD') and ln.split()[2] == name][k]
    out = worded(lines, lambda ln: ln == line, 1, str(int(line.split()[1]) + cycles))
    return moved(out, lambda ln: is_load(ln, f'load-{name}-{k}'), cycles)


def cut(frame: str, octets: int, declared: bool = False) -> str:
    """A frame (hex) ended after `octets`, its control_data_length left; or made to say so (`declared`), and then padded
    to 60 octets."""
    short = frame[:2 * octets]
    if declared:
        short = f'{short[:32]}{octets - 26:04x}{short[36:]}'.ljust(2 * logged.LEAST_OCTETS, '0')
    return short


def cut_sent(lines: list[str], pick: Callable[[str], bool], octets: int, declared: bool = False) -> list[str]:
    """The log with every frame `pick` selects at the MAC cut (above), its last beat where it then ends."""
    out = []
    for ln in lines:
        if pick(ln):
            w = ln.split()
            ln = log_line('TXW', int(w[1]), cut(w[4], octets, declared))
        out.append(ln)
    return out


def at_the_bench(frame: str) -> list[str]:
    """The clean log at two interfaces, with one more frame (hex) sent on interface 1, at the bench's boundary."""
    at, octets = 300 * MS, len(frame) // 2
    return inserted(two_interfaces(clean().text()), f'TXB {at} {at + paced(octets)} 1 {octets} - {frame}')


def worded(lines: list[str], pick: Callable[[str], bool], at: int, new: str) -> list[str]:
    """The log with the word at `at` of the first line `pick` selects made another."""
    n = next(n for n, ln in enumerate(lines) if pick(ln))
    w = lines[n].split()
    w[at] = new
    return [*lines[:n], ' '.join(w), *lines[n + 1:]]
