# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""T_EGRESS (#1121): the longest a transmit record takes from its commit in its mailbox ring to its frame's last octet
on the line, at each rate a port runs, derived from the hardware's own constants, in two figures: an SRP record's
(CTRL_LOOP_T_EGRESS_<rate>_*) and any other channel's (CTRL_LOOP_T_EGRESS_OTHER_<rate>_*). ctrl_loop.h states each
rounded up to the us (_US) and to the ms (_MS), and the image's, the slowest rate's. The us are there so that no term
is small enough to be lost unseen: leaving any one out moves them.

The path. KL_mbx_tx sends the SRP ring first and the other channels in commit order (#1109), one octet a clock through
the clock crossing. A packer feeds each record, PACKER clocks a beat, into the control path's frame FIFO
(KL_ctl_tx_fifo, #1115), which hands each frame on whole, one beat a clock. The IFG gasket holds the path GAP clocks
after each frame leaves it. gptp_ctl_mux and adp_tx_mux put the frame on the MAC under gPTP and class A (strict
priority, #1106), and only once the lower frame before it has left the MAC (KL_mac_tx_gate, #1118).

Ahead of the record, all at once, the hardware's worst case:
- the records that have left their ring whole: the frame FIFO's, and one more whose last octets are in the packer and
  the crossing (outside);
- the record KL_mbx_tx is reading, any channel's, a maximum frame;
- an SRP record: the rest of the SRP ring;
- another channel's record: the whole SRP ring; the SRP records committed while it waits, SRP_COMMITS; and every other
  ring full of its sender's records, its own included.
Each ring, and the room past the rings, holds the records of its senders' sizes that take longest together (fill): one
size alone can leave words over.
In the split placement the mailbox is the FIFO's one writer (KL_ctrl_split; KL_maap is not built), and no record is
shorter than its driver sends (mbx.h, MBX_TX_LEAST_BYTES).

SRP_COMMITS: IEEE 802.1Q-2018 10.7.11 gives a participant at most three transmit opportunities in any 1.5 x JoinTime,
and THE TRANSMIT makes one MRPDU at each. Two tests hold the firmware to that count. join_grade.py holds every run of
the budget harness, at the point it runs and on each interface, by COUNT_MOST in COUNT_MS, which this reads there.
srp_own_leaveall.cpp holds the SRP adapter on interface 0, at 1x1/1if and 8x8/1if; its mutant runs at 1x1/2if. A wait
is shorter than COUNT_MS, so it meets at most COUNT_MOST of each participant's, a participant being an MRP application
on an interface, as many interfaces as the widest shape ctrl_loop.h lists; each is counted as a maximum frame.

THE BOUND, in clocks:

    T = W(S + D + G + sum over the frames ahead of r_j + max(0, PACKER b - GAP) + b + L)
    r_j = b_j + max(GAP, L_j + O) + max(0, PACKER b_j - GAP)

with b_j a frame's beats, L_j its line time (b and L the record's own) and W(x) the smallest w with w = x + (floor(w /
I) + 1) A, I the class A interval and A the class A line time admitted in it. O is the gate's opening after a lower
frame's last octet, the largest class A frame's fill into an empty MAC, and the grant. D is the lower frame inside the
MAC when the wait starts, G the gPTP the plane may send, and S the class A still queued from earlier intervals: the
terms sim_trunk.cpp grades on the RTL.

Why r_j is enough. Frame j + 1 starts once three things are past, all counted from frame j's last beat: the gasket's
gap; frame j leaving the MAC, which is its own line time after the class A ahead of it (in W), then the opening; and
its own store in the FIFO. So frame j takes b_j + max(GAP, L_j + O, PACKER b_(j+1)), at most b_j + max(GAP, L_j + O) +
max(0, PACKER b_(j+1) - GAP): each frame pays its own line time and its own store's excess over the gap once, whatever
stands before it, so the sum holds in any order of the frames (in_order takes them one by one). The FIFO may refuse
frame j + 1, but only while frame j's beats are still there, so its store starts by frame j's last beat. The maximum
record's store starts earlier, as the FIFO's frames leave: only what is left of it at the last one's last beat counts
(store_left).

THE NOTICE (#1252). Two counters notices of a descriptor are a second apart on the line too: the first may wait behind
the mailbox and the second not. aecp.h's AECP_COUNTERS_WAIT_MS, counted from a departure stamp in whole ms, is the
second, the ms the stamp can leave out and notice_wait, the T above of a notice that has left its ring whole: S, D, G,
the records outside, and its own b + L. sim_trunk.cpp measures that wait on the RTL (run N).

What it assumes is one list, in FPGA_DESIGN.md beside the deadlines on the wire. The clocks' ratio in that list is
checked here, in the configurations.

usage: python3 -I egress_bound.py              exit 1 unless ctrl_loop.h states the bound at each rate
       python3 -I egress_bound.py --selftest   also refuse the controls and catch the mutants
       python3 -I egress_bound.py --report     print the bound at each rate, and what each control gives"""
from __future__ import annotations

import ast
import math
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LOOP = 'sw/firmware/ctrl/loop/ctrl_loop.h'
SOC = 'sw/litex/milan_soc.py'
DATAPATH = 'hdl/milan/milan_datapath.sv'
MAILBOX = 'sw/mailbox/mailbox.yaml'
BUILDER = 'sw/builder/endstation_builder.py'
DRIVER_H, DRIVER = 'sw/firmware/ctrl/mbx/mbx.h', 'sw/firmware/ctrl/mbx/mbx.c'
AECP_H = 'sw/firmware/ctrl/aecp/aecp.h'
TRUNK = 'tb/verilator/adp_tx/sim_trunk.cpp'
SPLIT = 'hdl/milan/KL_ctrl_split.sv'
JOINS = 'tb/verilator/ctrl_service_budget/join_grade.py'
#: Each other channel's shortest record: its sender's constant, which the sender's own assertion or test holds.
SENDERS = {'adp': ('third_party/tsn-c-stack/include/adp.h', 'ADP_FRAME_BYTES'),
           'acmp': ('third_party/tsn-c-stack/include/acmp.h', 'ACMP_FRAME_BYTES'),
           'maap': ('third_party/tsn-c-stack/include/maap.h', 'MAAP_FRAME_BYTES'),
           'aecp': ('sw/firmware/ctrl/aecp/aecp_internal.h', 'AECP_HEADER_BYTES')}
#: join_grade.py's window for a participant's commits, 1.5 x the least JoinTime, in ms.
COUNT_MS = 270
#: A counters notice, a GET_COUNTERS response: its header to the descriptor's index, the valid bits, 32 counters.
NOTICE_BYTES = 42 + 4 + 32 * 4
AXIS_FIFO = 'third_party/verilog-axis/rtl/axis_fifo.v'
CONFIGS = 'configs'
#: The port rates in Mb/s a link is published up at, the slowest last (LINK_RATE_FLOOR.md); tier1_rows.RATES_MBPS reads
#: the same statements.
RATES_MBPS = (1000, 100)
#: The class A interval in us (IEEE 802.1Q-2022 34.5, SR class A's default 125 us).
CLASS_A_INTERVAL_US = 125
#: The trunk's terms: each a constant of sim_trunk.cpp, which grades it on the RTL, the octets in one unit of the term,
#: and what is added (a frame's preamble, FCS and gap).
GRADED = {
    'gptp_frames': ('kGptpPerWait', 1, 0),
    'gate_lag': ('kGateLagCyc', 1, 0),
    'fill': ('kAafBytes', 8, 0),
    'maximum_line': ('kMaxFrameBytes', 1, 24),
    'maximum_beats': ('kMaxFrameBytes', 8, 0),
}


@dataclass(frozen=True)
class Hardware:
    """The constants the bound reads from the tree."""
    clock_hz: int
    min_octets: int
    framing_octets: int
    beat_octets: int
    gap_cycles: int
    packer_cyc_per_beat: int
    fifo_beats: int
    outside_beats: int     # the packer's beat and the crossing's octets, past the FIFO
    ring_words: int
    header_words: int
    record_bytes: tuple[int, int]
    others: tuple[tuple[int, int, int], ...]    # each other channel's ring words, least and greatest record
    srp_commits: int
    max_lower_bytes: int
    maximum_line_octets: int
    maximum_beats: int
    opening_cycles: int
    gptp_frames: int
    gptp_bytes: int
    class_a_pct: int
    line_time: int = 1      # 0 only in the control that leaves the line time out


def texts(root: Path = ROOT) -> dict[str, str]:
    """The files the bound reads, by their tree path; the builder's admission ceiling and the configs' clocks too."""
    out = {name: (root / name).read_text() for name in (LOOP, SOC, DATAPATH, MAILBOX, BUILDER, DRIVER_H, DRIVER, TRUNK,
                                                       AXIS_FIFO, SPLIT, JOINS, AECP_H,
                                                       *(path for path, _ in SENDERS.values()))}
    for path in sorted((root / CONFIGS).glob('endstation_*.yaml')):
        out[f'{CONFIGS}/{path.name}'] = path.read_text()
    return out


def data_width(soc: str) -> int:
    """milan_soc.py's datapath width in bits, _MAC_DATA_WIDTH."""
    return int(find(r'^_MAC_DATA_WIDTH\s*=\s*(\d+)', soc, SOC, re.M)[1])


def framing(soc: str) -> tuple[int, int]:
    """_ETH_FRAME_OVERHEAD_OCTETS's terms: the least frame less its FCS, and the octets every frame adds on the line
    (its FCS, preamble and start delimiter, and gap)."""
    node = next(n for n in ast.parse(soc).body if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
                and n.targets[0].id == '_ETH_FRAME_OVERHEAD_OCTETS')
    leaves: list[int] = []

    def walk(v: ast.expr) -> None:
        """The sum's terms, left to right, into leaves."""
        if isinstance(v, ast.BinOp) and isinstance(v.op, ast.Add):
            walk(v.left)
            walk(v.right)
        else:
            leaves.append(ast.literal_eval(v))
    walk(node.value)
    return leaves[0], sum(leaves[1:])


def channel_field(yaml: str, channel: str, field: str) -> str:
    """One field of a mailbox.yaml channel, as text."""
    block = re.search(rf'^  - name: {channel}\n(.*?)(?=^  - name: |\Z)', yaml, re.M | re.S)[1]
    return re.search(rf'^    {field}: (.+)$', block, re.M)[1]


class Missing(ValueError):
    """A statement the bound reads is not in the tree: the tree is not the one the bound is derived for."""


def find(pattern: str | re.Pattern, text: str, where: str, flags: int = 0) -> re.Match:
    """pattern's first match in text, or Missing naming the file and the statement."""
    m = re.search(pattern, text, flags)
    if m is None:
        raise Missing(f'{where} has no statement {getattr(pattern, "pattern", pattern)!r}: the bound is '
                      'derived for a trunk that states it')
    return m


def bench_terms(trunk: str) -> dict[str, int]:
    """The figures of GRADED, from the bench that grades them."""
    out = {}
    for name, (constant, unit, extra) in GRADED.items():
        value = int(find(rf'constexpr \w+ {constant} = (\d+);', trunk, TRUNK)[1])
        out[name] = -(-value // unit) + extra
    return out


def interfaces(t: dict[str, str]) -> int:
    """The AVB interfaces SRP_COMMITS counts participants on: the most of any shape ctrl_loop.h lists (THE SHAPES), and
    an image of a shape it does not list does not build."""
    shapes = re.findall(r'^#(?:el)?if CTRL_LOOP_SHAPE\((\d+)u, \d+u, \d+u\)', t[LOOP], re.M)
    if not shapes:
        raise Missing(f'{LOOP} lists no shape')
    return max(int(n) for n in shapes)


def srp_commits(t: dict[str, str]) -> int:
    """SRP_COMMITS: join_grade.py's count for a participant in a window longer than any wait here, times the
    participants."""
    most = int(find(r'^COUNT_MOST, COUNT_MS = (\d+), 1\.5 \* JOIN_TIME_MS\[0\]$', t[JOINS], JOINS, re.M)[1])
    applications = find(r'^APPLICATIONS = \{(.*)\}$', t[JOINS], JOINS, re.M)[1].count(':')
    commits = most * applications * interfaces(t)
    graded = int(find(r'constexpr size_t kSrpCommits = (\d+);', t[TRUNK], TRUNK)[1])
    if graded != commits:
        raise Missing(f'{TRUNK} commits {graded} SRP records during a wait, {JOINS} counts {commits}')
    return commits


def hardware(t: dict[str, str]) -> Hardware:
    """The constants, each from its statement in the tree; Missing where one is not there."""
    soc, dp, yaml = t[SOC], t[DATAPATH], t[MAILBOX]
    least, extra = framing(soc)
    clocks = {int(m) for name, text in t.items() if name.startswith(CONFIGS)
              for m in re.findall(r'^\s+milan_clk_hz:\s*(\d+)', text, re.M)}
    cores = [int(m) for name, text in t.items() if name.startswith(CONFIGS)
             for m in re.findall(r'^\s+sys_clk_hz:\s*(\d+)', text, re.M)]
    for module in ('KL_ctl_tx_fifo', 'KL_mac_tx_gate'):
        find(rf'^\s*{module}\s*#', dp, DATAPATH, re.M)
    terms, beat = bench_terms(t[TRUNK]), data_width(soc) // 8
    # the packer takes an octet a clock and none while a whole beat waits, a clock where the FIFO takes it at once
    find(r'^  assign tx_ready_o = ~txp_valid_r;$', t[SPLIT], SPLIT, re.M)
    if 9 * min(cores) < 10 * max(clocks):
        raise Missing(f"{CONFIGS}: a mailbox clock of {min(cores)} Hz is under 10/9 of the datapath's {max(clocks)} Hz")
    crossing = int(find(r'^_AXIS_CDC_DEPTH = (\d+)$', soc, SOC, re.M)[1]) + 1      # and its output register
    srp_tx = re.search(r'words: (\d+)', channel_field(yaml, 'srp', 'tx'))[1]
    tx_frame = re.search(r'^  tx_frame:\n(.*?)(?=^  \w+:\n)', yaml, re.M | re.S)[1]
    maxes = [int(v) for v in re.findall(r'^    max_frame_bytes: (\d+)$', yaml, re.M)]
    find(r'len < MBX_TX_LEAST_BYTES', t[DRIVER], DRIVER)
    return Hardware(
        clock_hz=min(clocks), min_octets=least, framing_octets=extra, beat_octets=beat,
        gap_cycles=int(find(r'parameter int unsigned CTL_IFG_GAP_CYCLES_P\s*=\s*(\d+)', dp, DATAPATH)[1]),
        packer_cyc_per_beat=beat + 1,
        # the RAM's beats, and the FIFO's output registers behind them
        fifo_beats=int(find(r'CTL_TXF_BEATS_C\s*=\s*(\d+);', dp, DATAPATH)[1])
        + int(find(r'parameter RAM_PIPELINE = (\d+)', t[AXIS_FIFO], AXIS_FIFO)[1]) + 1,
        outside_beats=1 + -(-crossing // beat),
        ring_words=int(srp_tx), header_words=tx_frame.count('- index:'),
        record_bytes=(int(find(r'^#define MBX_TX_LEAST_BYTES (\d+)u$', t[DRIVER_H], DRIVER_H, re.M)[1]),
                      int(channel_field(yaml, 'srp', 'max_frame_bytes'))),
        others=tuple((int(re.search(r'words: (\d+)', channel_field(yaml, ch, 'tx'))[1]),
                      int(find(rf'^#define {name} (\d+)u', t[path], path, re.M)[1]),
                      int(channel_field(yaml, ch, 'max_frame_bytes'))) for ch, (path, name) in SENDERS.items()),
        srp_commits=srp_commits(t), max_lower_bytes=max(maxes),
        maximum_line_octets=terms['maximum_line'], maximum_beats=terms['maximum_beats'],
        opening_cycles=terms['gate_lag'] + terms['fill'] + 1, gptp_frames=terms['gptp_frames'],
        gptp_bytes=int(find(r'constexpr int kGptpBytes = (\d+);', t[TRUNK], TRUNK)[1]),
        class_a_pct=int(find(r'1 <= s\["bandwidth_limit_pct"\] <= (\d+)', t[BUILDER], BUILDER)[1]))


def busy(x: float, interval: float, admitted: float) -> float:
    """W(x): the smallest w with w = x + (floor(w / interval) + 1) admitted, or inf when admitted fills the interval."""
    if admitted >= interval:
        return math.inf
    w = x + admitted
    while True:
        nxt = x + (math.floor(w / interval) + 1) * admitted
        if nxt == w:
            return w
        w = nxt


def spill(d: float, interval: float, admitted: float) -> float:
    """S: the class A still queued from earlier intervals when a wait starts, C less one interval's admission, C the
    smallest solution of C = (floor((C + D) / interval) + 1) admitted."""
    c = admitted
    while True:
        nxt = (math.floor((c + d) / interval) + 1) * admitted
        if nxt == c:
            return c - admitted
        c = nxt


#: Records of several sizes: how many of each, by their octets.
Mix = tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class Bound:
    """A bound at one rate: its cycles and ms, the record's own octets, and the records ahead: outside the rings and in
    them."""
    mbps: int
    cycles: float
    ms: float
    own: int
    outside: Mix
    rings: Mix


class Line:
    """A rate's arithmetic: what one frame costs, in clocks."""

    def __init__(self, hw: Hardware, mbps: int) -> None:
        self.hw, self.mbps, self.per_cycle = hw, mbps, mbps * 1e6 / 8 / hw.clock_hz    # octets of line a cycle

    def beats(self, octets: int) -> int:
        """A frame's beats on the datapath."""
        return -(-octets // self.hw.beat_octets)

    def line(self, octets: int) -> float:
        """A frame's cycles on the line, padding and framing included."""
        return self.hw.line_time * (max(octets, self.hw.min_octets) + self.hw.framing_octets) / self.per_cycle

    def words(self, octets: int) -> int:
        """A record's ring words, its header included."""
        return self.hw.header_words + -(-octets // 4)

    def turn(self, octets: int, store: float) -> float:
        """r_j: a frame's beats, the longer of the gap and its line time with the opening, and a store's excess over the
        gap."""
        return self.beats(octets) + max(self.hw.gap_cycles, self.line(octets) + self.hw.opening_cycles) \
            + max(0.0, store - self.hw.gap_cycles)

    def store(self, octets: int) -> int:
        """A frame's store in the FIFO at the packer's pace."""
        return self.hw.packer_cyc_per_beat * self.beats(octets)

    def store_left(self, octets: int, ahead: int, count: int) -> float:
        """What is left of a frame's store at the last beat of the last of count frames of ahead octets in a full FIFO:
        beat i of it waits for the frame whose leaving frees it, then the packer; the latest of those over the count's
        ends, since both move evenly."""
        freed, most, each = self.beats(ahead), self.beats(octets), self.turn(ahead, 0)
        last = min(count, -(-most // freed)) - 1
        return max(0.0, *(self.hw.packer_cyc_per_beat * (most - j * freed) - (count - j - 1) * each
                          for j in (0, last)))

    def queue(self, octets: int, count: int) -> float:
        """count records of a size, wherever they stand."""
        return count * self.turn(octets, self.store(octets))


    def fill(self, room: int, takes: Callable[[int], int], low: int, high: int) -> list[tuple[float, Mix]]:
        """The slowest records of low to high octets that fit in each room up to room, a record of n octets taking
        takes(n) of it: their clocks and their sizes. A table over the room; a size is kept only where it beats what
        the smaller ones make of the room it takes."""
        alone: dict[int, tuple[float, int]] = {}
        for n in range(low, high + 1):
            alone[takes(n)] = max(alone.get(takes(n), (0.0, 0)), (self.queue(n, 1), -n))
        kept: list[tuple[int, float, int]] = []
        best: list[tuple[float, tuple[int, ...]]] = [(0.0, ())]
        for r in range(1, room + 1):
            last = max((best[r - w][0] + clocks, -w, n) for w, clocks, n in kept if w <= r) if kept else (0.0, 0, 0)
            clocks, n = alone.get(r, (0.0, 0))
            if clocks > last[0]:
                kept.append((r, clocks, -n))
                last = clocks, -r, -n
            best.append((last[0], (*best[r + last[1]][1], last[2])) if last[0] > best[-1][0] else best[-1])
        return [(clocks, tuple((held.count(n), n) for n in sorted(set(held)))) for clocks, held in best]

    def past(self, outside: Mix) -> float:
        """The clocks of the records past the rings, the shortest first: each pays the store of the one behind it, the
        last what is left of a maximum record's (store_left, as if all were as short as the shortest)."""
        held = [n for count, n in outside for _ in range(count)]
        if not held:
            return 0.0
        left = self.store_left(self.hw.max_lower_bytes, held[0], len(held))
        return sum(self.turn(n, store) for n, store in zip(held, [*map(self.store, held[1:]), left]))


def sizes(least: int, most: int, minimum: int) -> list[int]:
    """The record sizes a wait is swept over: every one from the least to a minimum frame's double, then steps to the
    greatest."""
    steps = (n for n in (256, 512, 1024) if least <= n < most)
    return sorted({*range(least, min(most, 2 * minimum) + 1), *steps, most})


def clear(at: Line, ahead: float) -> float:
    """T in clocks, ahead the clocks of the frames ahead of the record and its own: with the lower frame in the MAC, the
    gPTP and the class A."""
    hw = at.hw
    interval = CLASS_A_INTERVAL_US * hw.clock_hz / 1e6
    admitted = interval * hw.class_a_pct / 100
    d = hw.line_time * hw.maximum_line_octets / at.per_cycle + hw.maximum_beats + hw.opening_cycles
    g = hw.gptp_frames * (at.line(hw.gptp_bytes) + at.beats(hw.gptp_bytes) + hw.opening_cycles)
    return busy(spill(d, interval, admitted) + d + g + ahead, interval, admitted)


def wait(at: Line, past: float, rings: float, own: int) -> float:
    """T in clocks: past and rings, the clocks of the records past the rings and of those in them; the record being
    read; and the record itself, own octets."""
    return clear(at, past + at.turn(at.hw.max_lower_bytes, at.store(own)) + rings + at.beats(own) + at.line(own))


def past_rings(at: Line) -> Mix:
    """The records past the rings that take longest: the slowest mix, or longer records of one size, behind which more
    is left of a maximum record's store."""
    hw = at.hw
    least, most = hw.record_bytes
    room = hw.fifo_beats + hw.outside_beats if hw.fifo_beats else 0
    outside = max((((room // at.beats(n), n),) for n in sizes(least, most, hw.min_octets)), key=at.past)
    return max(at.fill(room, at.beats, least, most)[-1][1], outside, key=at.past)


def notice_wait(hw: Hardware, mbps: int) -> float:
    """The longest a counters notice takes from its last octet out of the mailbox to its last octet on the line, in
    ms."""
    at = Line(hw, mbps)
    ahead = at.past(past_rings(at)) + at.beats(NOTICE_BYTES) + at.line(NOTICE_BYTES)
    return clear(at, ahead) / hw.clock_hz * 1e3


def notice_apart(hw: Hardware) -> int:
    """The ms from a counters notice's departure stamp to the next one's that keep a second between them on the line:
    the second, the ms the stamp can leave out, and the first one's longest wait, the second one having none."""
    return 1001 + math.ceil(max(notice_wait(hw, mbps) for mbps in RATES_MBPS))


def bound(hw: Hardware, mbps: int, other: bool = False) -> Bound:
    """The bound at one rate, an SRP record's or another channel's: the worst sizes outside the rings and in them, and
    the worst record. In a ring of its own the record leaves the others what it does not take."""
    at = Line(hw, mbps)
    least, most = hw.record_bytes
    srp, *channels = [at.fill(words, at.words, low, high)
                      for words, low, high in ((hw.ring_words, least, most), *hw.others)]
    # what is past the rings adds the same clocks whatever the record, so its worst is the worst at any
    outside = past_rings(at)
    past, cases = at.past(outside), []
    for own_ring, (words, low, high) in enumerate(hw.others if other else ((hw.ring_words, least, most),)):
        for own in sizes(low, high, hw.min_octets):
            rings = [(channels[own_ring] if other else srp)[max(0, words - at.words(own))]]
            if other:
                rings += [srp[-1], (at.queue(most, hw.srp_commits), ((hw.srp_commits, most),))]
                rings += [ring[-1] for n, ring in enumerate(channels) if n != own_ring]
            cycles = wait(at, past, sum(clocks for clocks, _ in rings), own)
            cases.append(Bound(mbps, cycles, cycles / hw.clock_hz * 1e3, own, outside,
                               tuple(size for _, mix in rings for size in mix)))
    return max(cases, key=lambda b: b.cycles)


def in_order(hw: Hardware, b: Bound, apart: int) -> float:
    """T in ms of a bound's own frames taken one by one, each step the longest of the gap, the frame's line time with
    the opening and the store of the very next, with no closed form: the records of the rings with the maximum frames
    behind one short record but for apart of them, each behind a short one of its own."""
    at, most = Line(hw, b.mbps), hw.max_lower_bytes
    records = [size for count, size in b.rings for _ in range(count)]
    short, long = [n for n in records if n != most], [n for n in records if n == most]
    behind = [n for pair in zip(short[1:], long[:apart]) for n in pair]
    outside = [size for count, size in b.outside for _ in range(count)]
    frames = outside + [most] + short[:1] + long[apart:] + behind + short[1 + apart:] + [b.own]
    stores = [at.store(n) for n in frames[1:]]
    stores[len(outside) - 1] = at.store_left(most, outside[0], len(outside))
    ahead = sum(at.beats(n) + max(hw.gap_cycles, at.line(n) + hw.opening_cycles, store)
                for n, store in zip(frames, stores))
    return clear(at, ahead + at.beats(b.own) + at.line(b.own)) / hw.clock_hz * 1e3


#: The two figures' names in ctrl_loop.h, by whether the record is another channel's than SRP's.
FIGURES = {False: 'CTRL_LOOP_T_EGRESS', True: 'CTRL_LOOP_T_EGRESS_OTHER'}


def stated(loop: str) -> dict[tuple[bool, int, str], int]:
    """T_egress as ctrl_loop.h states it, by figure, rate and unit, and the image's under rate 0, in ms."""
    def value(name: str) -> int:
        """A macro's number, through the macro it names where it names one."""
        v = find(rf'^#define {name} (\w+)$', loop, LOOP, re.M)[1]
        return int(v[:-1]) if re.fullmatch(r'\d+u', v) else value(v)
    out = {}
    for other, name in FIGURES.items():
        out |= {(other, mbps, unit): value(f'{name}_{mbps}_{unit}') for mbps in RATES_MBPS for unit in ('US', 'MS')}
        out[other, 0, 'MS'] = value(f'{name}_MS')
    return out


def rounded(b: Bound) -> dict[str, int]:
    """A bound as ctrl_loop.h states it: rounded up to the us, and to the ms."""
    return {'US': math.ceil(b.ms * 1e3), 'MS': math.ceil(b.ms)}


def shown(b: Bound) -> str:
    """A bound with what is ahead of its record."""
    outside, rings = (', '.join(f'{n} of {size} B' for n, size in mix if n) or 'none' for mix in (b.outside, b.rings))
    return f'{b.ms:.3f} ms (records past the rings: {outside}; in them: {rings})'


def findings(t: dict[str, str], read: Callable[[dict[str, str]], Hardware] | None = None) -> list[str]:
    """Where ctrl_loop.h's T_egress is not the bound rounded up at each rate, or the image's not the slowest rate's, or
    a wait not shorter than the window its SRP commits are counted in; aecp.h's wait between two counters notices, where
    it is not the least that keeps them a second apart; and a tree without a statement the bound reads.
    read replaces hardware (the controls')."""
    try:
        hw = (read or hardware)(t)
        have = stated(t[LOOP])
        apart = int(find(r'^#define AECP_COUNTERS_WAIT_MS (\d+)u$', t[AECP_H], AECP_H, re.M)[1])
    except Missing as missing:
        return [str(missing)]
    out = []
    if apart != notice_apart(hw):
        waits = ', '.join(f'{notice_wait(hw, mbps):.3f} ms at {mbps} Mb/s' for mbps in RATES_MBPS)
        out.append(f'aecp.h states AECP_COUNTERS_WAIT_MS {apart}, a second on the line takes {notice_apart(hw)}: a '
                   f'notice waits {waits} behind the mailbox')
    for other, name in FIGURES.items():
        for mbps in RATES_MBPS:
            b = bound(hw, mbps, other)
            out += [f'ctrl_loop.h states {name}_{mbps}_{unit} {have[other, mbps, unit]}, the bound is {shown(b)}'
                    for unit, want in rounded(b).items() if have[other, mbps, unit] != want]
            if b.ms >= COUNT_MS:
                out.append(f'{name} at {mbps} Mb/s is {b.ms:.3f} ms, not under the {COUNT_MS} ms SRP_COMMITS counts in')
        slowest = have[other, RATES_MBPS[-1], 'MS']
        if have[other, 0, 'MS'] != slowest:
            out.append(f"ctrl_loop.h's {name}_MS is {have[other, 0, 'MS']} ms, not the slowest rate's, {slowest} ms")
    return out


def orders(t: dict[str, str]) -> list[str]:
    """Where ctrl_loop.h states less than another channel's record takes with the frames ahead of it in the worst order
    tried: its maximum frames, SRP's committed during the wait, all together, then one more of them apart at a time
    (in_order)."""
    hw, have, out = hardware(t), stated(t[LOOP]), []
    for mbps in RATES_MBPS:
        b = bound(hw, mbps, True)
        ms, apart = max((in_order(hw, b, n), n) for n in range(hw.srp_commits))
        if ms * 1e3 > have[True, mbps, 'US']:
            out.append(f"ctrl_loop.h states {FIGURES[True]}_{mbps}_US {have[True, mbps, 'US']}, the frames ahead in "
                       f'order, {apart} of the maximum ones apart, take {ms:.3f} ms')
    return out


def without(t: dict[str, str], module: str) -> dict[str, str]:
    """The tree with the datapath's instance of module renamed out."""
    return {**t, DATAPATH: re.sub(rf'^(\s*){module}(\s*#)', r'\1KL_removed\2', t[DATAPATH], flags=re.M)}


def with_least(t: dict[str, str], least: int) -> dict[str, str]:
    """The tree with the mailbox driver sending records from least bytes up."""
    return {**t, DRIVER_H: re.sub(r'^(#define MBX_TX_LEAST_BYTES )\d+u$', rf'\g<1>{least}u', t[DRIVER_H], flags=re.M)}


def with_interface(t: dict[str, str]) -> dict[str, str]:
    """The tree with ctrl_loop.h's two-interface shapes at three."""
    return {**t, LOOP: re.sub(r'^(#(?:el)?if CTRL_LOOP_SHAPE\()2u', r'\g<1>3u', t[LOOP], flags=re.M)}


def with_notices(t: dict[str, str], apart: int) -> dict[str, str]:
    """The tree with aecp.h's counters notices apart ms apart."""
    return {**t, AECP_H: re.sub(r'^(#define AECP_COUNTERS_WAIT_MS )\d+u$', rf'\g<1>{apart}u', t[AECP_H], flags=re.M)}


def with_egress(t: dict[str, str], read: Callable[[dict[str, str]], Hardware]) -> dict[str, str]:
    """The tree with ctrl_loop.h stating the bound of the hardware read gives."""
    loop = t[LOOP]
    for other, name in FIGURES.items():
        for mbps in RATES_MBPS:
            for unit, value in rounded(bound(read(t), mbps, other)).items():
                loop = re.sub(rf'^(#define {name}_{mbps}_{unit} )\d+u$', rf'\g<1>{value}u', loop, flags=re.M)
    return with_notices({**t, LOOP: loop}, notice_apart(read(t)))


def one_size(at: Line, room: int, takes: Callable[[int], int], low: int, high: int) -> list[tuple[float, Mix]]:
    """Line.fill with the records of one size alone, and the words they leave over unused."""
    def full(r: int, n: int) -> tuple[float, Mix]:
        """A room of r full of records of n octets."""
        return at.queue(n, r // takes(n)), ((r // takes(n), n),)
    return [max((full(r, n) for n in sizes(low, high, at.hw.min_octets)), key=lambda c: c[0]) for r in range(room + 1)]


def with_one_size(t: dict[str, str]) -> dict[str, str]:
    """The tree with ctrl_loop.h stating the bound of rings that each hold one size."""
    from unittest import mock
    with mock.patch.object(Line, 'fill', one_size):
        return with_egress(t, hardware)


#: The terms of the bound, each with the constant that removes it: a check that lost one would state less than the
#: trunk can take (sim_trunk.cpp, run M, measures it).
TERMS = {
    "T_egress with the frame FIFO's frames uncounted": {'fifo_beats': 0},
    'T_egress with the record in the crossing and the packer uncounted': {'outside_beats': 0},
    "T_egress with the SRP ring's records uncounted": {'ring_words': 0},
    "T_egress with the other channels' rings uncounted": {'others': ((0, 38, 1514),)},
    'T_egress with the SRP records committed during the wait uncounted': {'srp_commits': 0},
    "T_egress with the gasket's gap left out": {'gap_cycles': 0},
    "T_egress with the gate's opening left out": {'opening_cycles': 0},
    'T_egress with the line time left out': {'line_time': 0},
    'T_egress with the lower frame in the MAC left out': {'maximum_line_octets': 0, 'maximum_beats': 0},
    'T_egress with the gPTP left out': {'gptp_frames': 0},
    'T_egress with class A left out': {'class_a_pct': 0},
}


def lacking(name: str) -> Callable[[dict[str, str]], Hardware]:
    """hardware() with the constants of one of TERMS replaced."""
    read = hardware
    return lambda t: replace(read(t), **TERMS[name])


#: The controls, each a tree the check must refuse: a trunk without #1115's frame FIFO or #1118's gate, for which the
#: bound is not derived; the driver sending the contract's least record, 14 bytes; a shape with an interface more than
#: the SRP records are counted on; the figures of rings that each hold one size; counters notices that only the mailbox
#: keeps apart; and one term's figures each.
WITHOUT_FIFO, WITHOUT_GATE = 'T_egress without the frame FIFO', 'T_egress without the MAC gate'
LEAST = 'T_egress at 14-byte records'
THIRD = 'T_egress at a shape of three interfaces'
ONE_SIZE = 'T_egress with one size of record in each ring'
SOON = 'counters notices a second apart only at the mailbox'
COPIES = 'T_egress with each frame paying for a copy of itself behind it'
CONTROLS = (WITHOUT_FIFO, WITHOUT_GATE, LEAST, THIRD, ONE_SIZE, SOON, *TERMS)


def escapes(t: dict[str, str]) -> list[tuple[str, str]]:
    """Each control the tree's check does not refuse, with why."""
    trees = {WITHOUT_FIFO: without(t, 'KL_ctl_tx_fifo'), WITHOUT_GATE: without(t, 'KL_mac_tx_gate'),
             LEAST: with_least(t, 14), THIRD: with_interface(t), ONE_SIZE: with_one_size(t),
             SOON: with_notices(t, 1001),
             **{name: with_egress(t, lacking(name)) for name in TERMS}}
    return [(name, 'not refused') for name, tree in trees.items() if not findings(tree)]


def mutants(t: dict[str, str]) -> list[str]:
    """Each defect of the check planted, with ctrl_loop.h stating what the defective check derives: its control must
    then escape, and the sound check must refuse that tree."""
    from unittest import mock
    look, least = find, hardware(t).record_bytes

    def blind(module: str) -> Callable:
        """find() with module's instance taken as there."""
        return lambda pattern, text, where, flags=0: (re.match('', '') if module in str(pattern)
                                                      else look(pattern, text, where, flags))
    read, here = hardware, __name__
    planted = {
        WITHOUT_FIFO: (without(t, 'KL_ctl_tx_fifo'), mock.patch(f'{here}.find', blind('KL_ctl_tx_fifo'))),
        WITHOUT_GATE: (without(t, 'KL_mac_tx_gate'), mock.patch(f'{here}.find', blind('KL_mac_tx_gate'))),
        LEAST: (with_least(t, 14),
                mock.patch(f'{here}.hardware', lambda tree: replace(read(tree), record_bytes=least))),
        THIRD: (with_interface(t), mock.patch(f'{here}.interfaces', lambda tree: 2)),
        ONE_SIZE: (with_one_size(t), mock.patch.object(Line, 'fill', one_size)),
        SOON: (with_notices(t, 1001), mock.patch(f'{here}.notice_wait', lambda hw, mbps: 0.0)),
        **{name: (with_egress(t, lacking(name)), mock.patch(f'{here}.hardware', lacking(name))) for name in TERMS},
    }
    out = []
    for name, (tree, patch) in planted.items():
        with patch:
            if findings(tree):
                out.append(f'MUTANT {name}: planted, and the check still refuses its tree')
    return out + own_size_only(t)


def own_size_only(t: dict[str, str]) -> list[str]:
    """The defect of each frame paying for a copy of itself behind it, whatever its successor, planted with ctrl_loop.h
    stating what it derives: the frames taken in order must pass that."""
    from unittest import mock

    def copies(at: Line, octets: int, store: float) -> float:
        """Line.turn with one store in the maximum, its own size's in a queue."""
        return at.beats(octets) + max(at.hw.gap_cycles, at.line(octets) + at.hw.opening_cycles, store)
    with mock.patch.object(Line, 'turn', copies):
        tree = with_egress(t, hardware)
        return [f"MUTANT {COPIES}: not caught at {mbps} Mb/s" for mbps in RATES_MBPS
                if findings(tree) or not any(f'_{mbps}_US' in line for line in orders(tree))]


def selftest(t: dict[str, str]) -> list[str]:
    """The tree, which must pass, the frames ahead taken in order too; the controls, each of which must be refused; and
    the mutants, each of which its control must catch."""
    hardware(t)
    return (findings(t) + orders(t) + [f'CONTROL {name}: {why}' for name, why in escapes(t)] + mutants(t))


def statements(root: Path = ROOT) -> list[str]:
    """findings() on the tree at root (the flip check's)."""
    return findings(texts(root))


def controls(root: Path = ROOT) -> list[str]:
    """The controls of CONTROLS the tree at root does not refuse (the flip check's self-test's): every one where the
    tree lacks a statement the bound reads."""
    try:
        return [name for name, _ in escapes(texts(root))]
    except Missing:
        return list(CONTROLS)


def report(t: dict[str, str]) -> str:
    """Each bound at each rate, then with each control's change."""
    trees = {'the tree': hardware(t), '14-byte records': hardware(with_least(t, 14)),
             **{name.removeprefix('T_egress with '): lacking(name)(t) for name in TERMS}}
    return '\n'.join(f"{name}, {'another channel' if other else 'SRP'}, {mbps} Mb/s: {shown(bound(hw, mbps, other))}"
                     for name, hw in trees.items() for other in FIGURES for mbps in RATES_MBPS)


def main(argv: list[str]) -> int:
    """The check, its self-test or its report, as argv asks."""
    t = texts()
    try:
        if argv[1:] == ['--report']:
            print(report(t))
            return 0
        bad = selftest(t) if argv[1:] == ['--selftest'] else findings(t)
    except Missing as missing:
        bad = [str(missing)]
    for line in bad:
        print(f'FAIL {line}')
    print('egress_bound: PASS' if not bad else f'egress_bound: {len(bad)} finding(s)')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
