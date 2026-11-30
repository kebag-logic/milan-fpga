# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""tx_ring.py - the transmit records a log's mailbox writes commit, for grade.parse (grade.Log.tx).

The testbench prints every word the core writes to a transmit ring and every TX_HEAD write; tx_records reads each
committed record's frame back off them, so the grader times a record by what the core committed, never by the
stimulus. Input: the log's writes and TX_HEAD commits; output: (cycle, channel, interface, frame) per record. It has
no self-test of its own: selftest.py grades the committed trace through grade.parse, which reads every record here.
"""
from __future__ import annotations

import scenario
from refusal import Refusal

#: Each channel's transmit ring: its first word and its length in words (mailbox.yaml).
TX_RING = {n: (ch.tx_base // 4, ch.tx_words) for n, ch in enumerate(scenario.CONTRACT.channels)}


def tx_records(writes: list[tuple[int, int, int]], commits: list[tuple[int, int, int]]) -> list[tuple]:
    """Each committed TX record's cycle, channel, interface and frame, the frame read off its length in the header word.

    A TX_HEAD write commits every record between the previous head and the new one; each record's word 0 holds its
    length and interface.
    """
    ring: dict[int, dict[int, int]] = {ch: {} for ch in TX_RING}
    head = {ch: 0 for ch in TX_RING}
    out = []
    w = 0
    for cycle, ch, value in sorted(commits):
        while w < len(writes) and writes[w][0] <= cycle:
            _, word, data = writes[w]
            for c, (base, words) in TX_RING.items():
                if base <= word < base + words:
                    ring[c][word - base] = data
            w += 1
        base, words = TX_RING[ch]
        at = head[ch]
        while (value - at) & 0xFFFF:
            w0 = ring[ch].get(at % words)
            if w0 is None:
                raise Refusal(f'TX record header at {at} of channel {ch} was never written')
            length, interface = w0 & 0xFFFF, (w0 >> 16) & 0xF
            frame = bytearray()
            for k in range((length + 3) // 4):      # little-endian lanes, byte k at bits 8k (mbx_wire.h)
                frame += ring[ch].get((at + 2 + k) % words, 0).to_bytes(4, 'little')
            out.append((cycle, ch, interface, bytes(frame[:length])))
            at = (at + 2 + (length + 3) // 4) & 0xFFFF
        head[ch] = value
    return out
