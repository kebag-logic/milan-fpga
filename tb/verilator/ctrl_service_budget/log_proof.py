# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""What a log must hold before a cost is read off it (#1230): every line the testbench printed, and TX records the
mailbox sends.

THE LINES. SUMMARY's lines= counts the lines sim_main.cpp printed before it, and spans_lost= the traced calls that did
not return where they were made, which have no line. A log that holds another number of lines, or whose testbench lost
a call, can hide a cost, so its run fails; a log without the counts, of a testbench before them, gives figures to
compare and no verdict.

THE RECORDS. KL_mbx_tx.sv counts a record with a header it does not take and sends nothing for it, so such a record
earns no send: the log is refused.
"""
from __future__ import annotations

import re

import grade
import scenario

#: A TX record's header words' fields (mailbox.yaml): each name's least bit and mask.
LEN, KIND, RSVD = ((w.index, f.lsb, (1 << f.width) - 1) for name in ('LEN', 'KIND', 'RSVD')
                   for w in scenario.CONTRACT.tx_header for f in w.fields if f.name == name)
#: An Ethernet header, the shortest frame KL_mbx_tx.sv sends.
FRAME_MIN = 14


def lines_lost(group: str, text: str) -> list[str]:
    """The refusals of a group's log that does not hold every line of its testbench, or lacks a call's (run.graded)."""
    before, _, rest = text.partition('SUMMARY ')
    counts = re.match(r'lines=(\d+) spans_lost=(\d+) ', rest)
    if not counts:
        return [f'{group}: its log states no number of lines, so it is for comparison only']
    held, printed, lost = sum(1 for line in before.splitlines() if line), int(counts[1]), int(counts[2])
    return [f'{group}: its log holds {held:,} lines before its summary, the testbench printed {printed:,}'
            ] * (held != printed) + \
        [f'{group}: {lost:,} traced calls did not return where they were made, so their cost has no line'] * (lost > 0)


def traced(kind: str, fields: list[str]) -> tuple[str, ...]:
    """A SPAN or CALL line's fields, refused where one is missing."""
    if len(fields) != (5 if kind == 'SPAN' else 3):
        raise grade.Refusal(f'a {kind} line of {len(fields)} fields: {" ".join(fields)}')
    return kind, *fields


def refused(ch: int, header: list[int], room: int) -> str:
    """Why KL_mbx_tx.sv refuses a record with those header words, `room` words before its channel's head, or ''."""
    length, kind, reserved = (header[word] >> lsb & mask for word, lsb, mask in (LEN, KIND, RSVD))
    most, words = scenario.CONTRACT.channels[ch].max_frame_bytes, scenario.CONTRACT.channels[ch].tx_words
    if kind != scenario.CONTRACT.tx_kind:
        return f'its kind is {kind}'
    if not FRAME_MIN <= length <= most:
        return f'its length is {length}, not {FRAME_MIN} to {most}'
    if reserved:
        return f'its reserved bits are {reserved:#x}'
    if not len(header) + (length + 3) // 4 <= room <= words:
        return f'it is {len(header) + (length + 3) // 4} words long, its head {room} words on in a ring of {words}'
    return ''


def refuse_interfaces(log: grade.Log, group: str, interfaces: int) -> None:
    """Refuses a log with a TX record for an interface the image does not have, which KL_mbx_tx.sv does not send."""
    for cycle, _, interface, _ in log.tx:
        if interface >= interfaces:
            raise grade.Refusal(f'{group}: the TX record committed at {cycle} names interface {interface} of '
                                f'{interfaces}')


def tx_records(writes: list[tuple[int, int, int]], commits: list[tuple[int, int, int]]) -> list[tuple]:
    """Each committed TX record's cycle, channel, interface and frame, off its header words.

    A TX_HEAD write commits every record between the previous head and the new one.
    """
    ring: dict[int, dict[int, int]] = {ch: {} for ch in grade.TX_RING}
    head = {ch: 0 for ch in grade.TX_RING}
    out = []
    w = 0
    for cycle, ch, value in sorted(commits):
        while w < len(writes) and writes[w][0] <= cycle:
            _, word, data = writes[w]
            for c, (base, words) in grade.TX_RING.items():
                if base <= word < base + words:
                    ring[c][word - base] = data
            w += 1
        _, words = grade.TX_RING[ch]
        at = head[ch]
        while (room := (value - at) & 0xFFFF):
            header = [ring[ch].get((at + k) % words) for k in range(len(scenario.CONTRACT.tx_header))]
            if None in header:
                raise grade.Refusal(f'TX record header at {at} of channel {ch} was never written')
            why = refused(ch, header, room)
            if why:
                raise grade.Refusal(f'the TX record at {at} of channel {ch}, committed at {cycle}, is not sent: {why}')
            length, interface = header[0] & 0xFFFF, (header[0] >> 16) & 0xF
            frame = bytearray()
            for k in range((length + 3) // 4):      # little-endian lanes, byte k at bits 8k (mbx_wire.h)
                frame += ring[ch].get((at + 2 + k) % words, 0).to_bytes(4, 'little')
            out.append((cycle, ch, interface, bytes(frame[:length])))
            at = (at + 2 + (length + 3) // 4) & 0xFFFF
        head[ch] = value
    return out
