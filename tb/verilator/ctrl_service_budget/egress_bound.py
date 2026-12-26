# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""T_EGRESS (#1121): the longest an MRPDU's record waits from its commit in the SRP ring to the cycle the MAC takes its
first beat, at each rate the port runs, derived from the hardware's own constants; ctrl_loop.h states each rounded up
to the us (CTRL_LOOP_T_EGRESS_<rate>_US) and to the ms (_MS), and the image's, the slowest rate's (#1121). The us are
there so that no term is small enough to be lost unseen: leaving any one out moves them.

The path. KL_mbx_tx sends MRP's ring first (#1109). A packer feeds each record, PACKER_CYC_PER_BEAT clocks a beat, into
the control path's frame FIFO (KL_ctl_tx_fifo, #1115), which hands each frame on whole, one beat a clock. The IFG gasket
holds the path GAP clocks after each frame leaves it. gptp_ctl_mux and adp_tx_mux put the frame on the MAC under gPTP
and class A (strict priority, #1106), and only once the lower frame before it has left the MAC (KL_mac_tx_gate, #1118).

Ahead of the MRPDU, all at once, the hardware's worst case: the frames the frame FIFO already holds, which have left
their ring; the record in the packer (any channel's, a maximum frame); and the SRP ring's own records, the whole ring.
In the split placement the mailbox is the FIFO's one writer (KL_ctrl_split; KL_maap is not built), and no record is
shorter than its driver sends (mbx.h, MBX_TX_LEAST_BYTES).

THE BOUND, in clocks:

    T = W(S + D + G + sum over the frames ahead of r_j)
    r_j = b_j + max(GAP, L_j + O, PACKER_CYC_PER_BEAT b_(j+1))

with b_j a frame's beats, L_j its line time and W(x) the smallest w with w = x + (floor(w / I) + 1) A, I the class A
interval and A the class A line time admitted in it. O is the gate's opening after a lower frame's last octet, the
largest class A frame's fill into an empty MAC, and the grant. D is the lower frame inside the MAC when the wait
starts, G the gPTP the plane may send, and S the class A still queued from earlier intervals: the terms
milan_datapath.sv states (THE LOWER CLASSES' BOUND) and sim_trunk.cpp grades.

Why r_j is enough. Frame j + 1 starts once three things are past, all counted from frame j's last beat: the gasket's
gap; frame j leaving the MAC, which is its own line time after the class A ahead of it (in W), then the opening; and
its own store in the FIFO. The FIFO may refuse it, but only while frame j's beats are still there, so its store starts
by frame j's last beat.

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
TRUNK = 'tb/verilator/adp_tx/sim_trunk.cpp'
AXIS_FIFO = 'third_party/verilog-axis/rtl/axis_fifo.v'
CONFIGS = 'configs'
#: The port rates in Mb/s each board's PHY can run, the slowest last: the AX7101's RTL8211E negotiates 1000 and 100
#: (#1121's ruling of 2026-12-24, 16:11); tier1_rows.RATES_MBPS reads the same statements.
RATES_MBPS = (1000, 100)
#: A packer's cycles a beat: one octet a clock, eight a beat, and the hand-off (milan_datapath.sv, THE CONTROL LANE'S
#: FRAME FIFO: "one octet a clock, nine clocks a beat"); read from that statement.
PACKER_STATEMENT = re.compile(r'one octet a clock, (\w+) clocks a beat')
#: The class A interval in us (IEEE 802.1Q-2022 34.4, SR class A's 125 us observation interval).
CLASS_A_INTERVAL_US = 125
#: The trunk's terms, from the datapath's statement of them (THE LOWER CLASSES' BOUND), its comment read as one line.
GPTP_STATEMENT = re.compile(r'G is the gPTP a control frame lets past, (\w+) frames')
OPENING_STATEMENT = re.compile(r"the gate's register \((\d+) cycles\), the fill of the largest class A frame "
                               r'\(an 8-channel AAF PDU, (\d+) beats\) into an empty MAC, and the grant')
MAXIMUM_STATEMENT = re.compile(r"a maximum frame's line time \(([\d,]+) octets with preamble and gap\), its fill, "
                               r'one beat a cycle from its frame FIFO \((\d+) cycles\)')
WORDS = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9}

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
    ring_words: int
    header_words: int
    record_bytes: tuple[int, int]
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
                                                       AXIS_FIFO)}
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


def hardware(t: dict[str, str]) -> Hardware:
    """The constants, each from its statement in the tree; Missing where one is not there."""
    soc, dp, yaml = t[SOC], t[DATAPATH], t[MAILBOX]
    least, extra = framing(soc)
    clocks = {int(m) for name, text in t.items() if name.startswith(CONFIGS)
              for m in re.findall(r'^\s+milan_clk_hz:\s*(\d+)', text, re.M)}
    for module in ('KL_ctl_tx_fifo', 'KL_mac_tx_gate'):
        find(rf'^\s*{module}\s*#', dp, DATAPATH, re.M)
    prose = re.sub(r'\s*\n\s*//!?\s*', ' ', dp)
    lag, fill = find(OPENING_STATEMENT, prose, DATAPATH).groups()
    maximum, maximum_beats = find(MAXIMUM_STATEMENT, prose, DATAPATH).groups()
    srp_tx = re.search(r'words: (\d+)', channel_field(yaml, 'srp', 'tx'))[1]
    tx_frame = re.search(r'^  tx_frame:\n(.*?)(?=^  \w+:\n)', yaml, re.M | re.S)[1]
    maxes = [int(v) for v in re.findall(r'^    max_frame_bytes: (\d+)$', yaml, re.M)]
    find(r'len < MBX_TX_LEAST_BYTES', t[DRIVER], DRIVER)
    return Hardware(
        clock_hz=min(clocks), min_octets=least, framing_octets=extra, beat_octets=data_width(soc) // 8,
        gap_cycles=int(find(r'parameter int unsigned CTL_IFG_GAP_CYCLES_P\s*=\s*(\d+)', dp, DATAPATH)[1]),
        packer_cyc_per_beat=WORDS[find(PACKER_STATEMENT, prose, DATAPATH)[1]],
        # the RAM's beats, and the FIFO's output registers behind them
        fifo_beats=int(find(r'CTL_TXF_BEATS_C\s*=\s*(\d+);', dp, DATAPATH)[1])
        + int(find(r'parameter RAM_PIPELINE = (\d+)', t[AXIS_FIFO], AXIS_FIFO)[1]) + 1,
        ring_words=int(srp_tx), header_words=tx_frame.count('- index:'),
        record_bytes=(int(find(r'^#define MBX_TX_LEAST_BYTES (\d+)u$', t[DRIVER_H], DRIVER_H, re.M)[1]),
                      int(channel_field(yaml, 'srp', 'max_frame_bytes'))),
        max_lower_bytes=max(maxes),
        maximum_line_octets=int(maximum.replace(',', '')), maximum_beats=int(maximum_beats),
        opening_cycles=int(lag) + int(fill) + 1, gptp_frames=WORDS[find(GPTP_STATEMENT, prose, DATAPATH)[1]],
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


@dataclass(frozen=True)
class Bound:
    """The bound at one rate: its cycles and ms, and the records ahead of the MRPDU in the ring and in the FIFO."""
    mbps: int
    cycles: float
    ms: float
    ring_records: int
    ring_bytes: int
    fifo_records: int
    fifo_bytes: int


def bound_at(hw: Hardware, mbps: int, ring_bytes: int, fifo_bytes: int, mrpdu_bytes: int) -> Bound:
    """The bound at one rate: a ring of records of ring_bytes and a FIFO of frames of fifo_bytes ahead of an MRPDU of
    mrpdu_bytes."""
    per_cycle = mbps * 1e6 / 8 / hw.clock_hz                 # octets of line a cycle

    def beats(b: int) -> int:
        """A frame's beats on the datapath."""
        return -(-b // hw.beat_octets)

    def line(b: int) -> float:
        """A frame's cycles on the line, padding and framing included."""
        return hw.line_time * (max(b, hw.min_octets) + hw.framing_octets) / per_cycle

    def words(b: int) -> int:
        """A record's ring words, its header included."""
        return hw.header_words + -(-b // 4)
    interval = CLASS_A_INTERVAL_US * hw.clock_hz / 1e6
    admitted = interval * hw.class_a_pct / 100
    in_ring = max(0, hw.ring_words - words(mrpdu_bytes)) // words(ring_bytes)
    in_fifo = hw.fifo_beats // beats(fifo_bytes)
    frames = ([fifo_bytes] * in_fifo + [hw.max_lower_bytes] + [ring_bytes] * in_ring + [mrpdu_bytes])
    ahead = sum(beats(b) + max(hw.gap_cycles, line(b) + hw.opening_cycles, hw.packer_cyc_per_beat * beats(nxt))
                for b, nxt in zip(frames, frames[1:]))
    d = hw.line_time * hw.maximum_line_octets / per_cycle + hw.maximum_beats + hw.opening_cycles
    g = hw.gptp_frames * (line(hw.gptp_bytes) + beats(hw.gptp_bytes) + hw.opening_cycles)
    cycles = busy(spill(d, interval, admitted) + d + g + ahead, interval, admitted)
    return Bound(mbps, cycles, cycles / hw.clock_hz * 1e3, in_ring, ring_bytes, in_fifo, fifo_bytes)


def sizes(hw: Hardware) -> list[int]:
    """The record sizes the ring, the FIFO and the MRPDU are swept over: every one from the least to a minimum frame's
    double, then steps to the greatest."""
    least, most = hw.record_bytes
    return sorted({*range(least, 2 * hw.min_octets + 1), 256, 512, 1024, most})


def bound(hw: Hardware, mbps: int) -> Bound:
    """The bound at one rate: the worst ring, FIFO and MRPDU."""
    ends = hw.record_bytes
    return max((bound_at(hw, mbps, r, f, m) for r in sizes(hw) for f in sizes(hw) for m in ends),
               key=lambda b: b.cycles)


def stated(loop: str) -> dict[tuple[int, str], int]:
    """T_egress as ctrl_loop.h states it, by rate and unit, and the image's under rate 0, in ms."""
    def value(name: str) -> int:
        """A macro's number, through the macro it names where it names one."""
        v = find(rf'^#define {name} (\w+)$', loop, LOOP, re.M)[1]
        return int(v[:-1]) if re.fullmatch(r'\d+u', v) else value(v)
    out = {(mbps, unit): value(f'CTRL_LOOP_T_EGRESS_{mbps}_{unit}') for mbps in RATES_MBPS for unit in ('US', 'MS')}
    out[0, 'MS'] = value('CTRL_LOOP_T_EGRESS_MS')
    return out


def rounded(b: Bound) -> dict[str, int]:
    """A bound as ctrl_loop.h states it: rounded up to the us, and to the ms."""
    return {'US': math.ceil(b.ms * 1e3), 'MS': math.ceil(b.ms)}


def findings(t: dict[str, str], read: Callable[[dict[str, str]], Hardware] | None = None) -> list[str]:
    """Where ctrl_loop.h's T_egress is not the bound rounded up at each rate, or the image's not the slowest rate's;
    and a tree without a statement the bound reads. read replaces hardware (the controls')."""
    try:
        hw = (read or hardware)(t)
        have = stated(t[LOOP])
    except Missing as missing:
        return [str(missing)]
    out = []
    for mbps in RATES_MBPS:
        b = bound(hw, mbps)
        out += [f'ctrl_loop.h states T_egress {have[mbps, unit]} {unit.lower()} at {mbps} Mb/s, the bound is '
                f'{b.ms:.3f} ms ({b.ring_records} records of {b.ring_bytes} B in the ring, {b.fifo_records} of '
                f'{b.fifo_bytes} B in the frame FIFO)' for unit, want in rounded(b).items() if have[mbps, unit] != want]
    if have[0, 'MS'] != have[RATES_MBPS[-1], 'MS']:
        out.append(f"ctrl_loop.h's CTRL_LOOP_T_EGRESS_MS is {have[0, 'MS']} ms, not the slowest rate's, "
                   f"{have[RATES_MBPS[-1], 'MS']} ms")
    return out


def without(t: dict[str, str], module: str) -> dict[str, str]:
    """The tree with the datapath's instance of module renamed out."""
    return {**t, DATAPATH: re.sub(rf'^(\s*){module}(\s*#)', r'\1KL_removed\2', t[DATAPATH], flags=re.M)}


def with_least(t: dict[str, str], least: int) -> dict[str, str]:
    """The tree with the mailbox driver sending records from least bytes up."""
    return {**t, DRIVER_H: re.sub(r'^(#define MBX_TX_LEAST_BYTES )\d+u$', rf'\g<1>{least}u', t[DRIVER_H], flags=re.M)}


def with_egress(t: dict[str, str], read: Callable[[dict[str, str]], Hardware]) -> dict[str, str]:
    """The tree with ctrl_loop.h stating the bound of the hardware read gives."""
    loop = t[LOOP]
    for mbps in RATES_MBPS:
        for unit, value in rounded(bound(read(t), mbps)).items():
            loop = re.sub(rf'^(#define CTRL_LOOP_T_EGRESS_{mbps}_{unit} )\d+u$', rf'\g<1>{value}u', loop, flags=re.M)
    return {**t, LOOP: loop}


#: The terms of the bound, each with the constant that removes it: a check that lost one would state less than the
#: trunk can take (sim_trunk.cpp, run M, measures it).
TERMS = {
    "T_egress with the frame FIFO's frames uncounted": {'fifo_beats': 0},
    "T_egress with the ring's records uncounted": {'ring_words': 0},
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
#: bound is not derived; the driver sending the contract's least record, 14 bytes; and one term's figures each.
WITHOUT_FIFO, WITHOUT_GATE = 'T_egress without the frame FIFO', 'T_egress without the MAC gate'
LEAST = 'T_egress at 14-byte records'
CONTROLS = (WITHOUT_FIFO, WITHOUT_GATE, LEAST, *TERMS)


def escapes(t: dict[str, str]) -> list[tuple[str, str]]:
    """Each control the tree's check does not refuse, with why."""
    trees = {WITHOUT_FIFO: without(t, 'KL_ctl_tx_fifo'), WITHOUT_GATE: without(t, 'KL_mac_tx_gate'),
             LEAST: with_least(t, 14), **{name: with_egress(t, lacking(name)) for name in TERMS}}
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
        **{name: (with_egress(t, lacking(name)), mock.patch(f'{here}.hardware', lacking(name))) for name in TERMS},
    }
    out = []
    for name, (tree, patch) in planted.items():
        with patch:
            if findings(tree):
                out.append(f'MUTANT {name}: planted, and the check still refuses its tree')
    return out


def selftest(t: dict[str, str]) -> list[str]:
    """The tree, which must pass; the controls, each of which must be refused; and the mutants, each of which its
    control must catch."""
    hardware(t)
    return (findings(t) + [f'CONTROL {name}: {why}' for name, why in escapes(t)] + mutants(t))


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
    """The bound at each rate, then with each control's change."""
    trees = {'the tree': hardware(t), '14-byte records': hardware(with_least(t, 14)),
             **{name.removeprefix('T_egress with '): lacking(name)(t) for name in TERMS}}
    lines = []
    for name, hw in trees.items():
        for mbps in RATES_MBPS:
            b = bound(hw, mbps)
            lines.append(f'{name}, {mbps} Mb/s: T_egress {b.ms:.3f} ms ({b.ring_records} records of {b.ring_bytes} B '
                         f'in the ring, {b.fifo_records} of {b.fifo_bytes} B in the frame FIFO)')
    return '\n'.join(lines)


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
