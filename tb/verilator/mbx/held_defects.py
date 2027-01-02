# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The planted defects of the held frame (#917; #665 ruling item 2); mutants.py runs them with its own.

A frame its channel's bucket has no token for is held past RX_HEAD and committed at the next refill, not dropped; only
a frame behind a held one is refused. The model's twin of the first is model-drop-instead-of-hold in
sw/firmware/ctrl/test/ctrl_mutants.py.

Each row has the fields of mutants.Arm, in their order.
"""

from __future__ import annotations

_RX = "KL_mbx_rx.sv"


def _both(name: str, path: str, old: str, new: str, needle: str) -> tuple[tuple, tuple]:
    """One defect through both adapters."""
    return (name, path, old, new, 0, needle), (f"{name}-axil", path, old, new, 1, needle)


ROWS = (
    # the empty bucket's frame dropped, as before #917
    ("rx-drop-instead-of-hold", _RX,
     "      verdict_rate_drop_r <= to_open_channel_r && rule_pass_w && !does_not_fit_w\n"
     "                             && (tokens_r[channel_r] == 8'd0) && held_r[channel_r];\n"
     "      verdict_store_r     <= to_open_channel_r && rule_pass_w && !does_not_fit_w\n"
     "                             && ((tokens_r[channel_r] != 8'd0) || !held_r[channel_r]);\n",
     "      verdict_rate_drop_r <= to_open_channel_r && rule_pass_w && !does_not_fit_w && (tokens_r[channel_r]"
     " == 8'd0);\n"
     "      verdict_store_r     <= to_open_channel_r && rule_pass_w && !does_not_fit_w && (tokens_r[channel_r]"
     " != 8'd0);\n",
     0, "B0 fifty AECP commands, each sent at line rate as the one before it is delivered, are all delivered"),
    # the frame behind a held one dropped uncounted
    ("rx-hold-behind-a-held-frame", _RX,
     "!does_not_fit_w\n"
     "                             && (tokens_r[channel_r] == 8'd0) && held_r[channel_r];",
     "!does_not_fit_w && 1'b0;",
     0, "B1 the third, behind the held second, is dropped and counted in RATE_DROP"),
    # the held record's commit leaves RX_HEAD where it was: it is never delivered
    ("rx-held-record-never-committed", _RX,
     "        end else if (commit_held_w[c]) begin\n"
     "          head_r[c] <= write_head_r[c];\n",
     "        end else if (commit_held_w[c]) begin\n"
     "          head_r[c] <= head_r[c];\n",
     0, "T0 and RX_HEAD then covers the held record"),
    # the next frame based at RX_HEAD, not at the write head: its speculative
    # words land on the held record's
    ("rx-next-frame-over-the-held-record", _RX,
     "assign drain_slot_w = write_head_r[channel_r] + 16'd2",
     "assign drain_slot_w = head_r[channel_r] + 16'd2",
     0, "B1 the records are the first and the second, byte for byte, in order"),
    # the free space read from RX_HEAD only: a tail inside the held record frees space
    ("rx-tail-inside-the-held-record-frees-space", _RX,
     "tail_in_range_r && (frame_room_r", "(frame_room_r",
     0, "B4 a tail ahead of RX_HEAD, inside the held record, leaves no free word"),
    # the free space from RX_HEAD, not the write head: the frame behind a held one fits
    # where the held record is and writes over the oldest unread record
    *_both("rx-space-from-the-committed-head", _RX,
           "+ tail_w - write_head_r[channel_r];", "+ tail_w - head_r[channel_r];",
           "B7 with the ring holding room for one record, the held one takes it: the next frame counts in RX_DROP"),
    # a frame the filter refuses behind a held one counted as a rate drop
    ("rx-refused-behind-held-counted", _RX,
     "verdict_rate_drop_r <= to_open_channel_r && rule_pass_w && !does_not_fit_w",
     "verdict_rate_drop_r <= to_open_channel_r && !does_not_fit_w",
     0, "B8 a frame the filter refuses behind a held one counts nowhere"),
    # the held record's commit waits for an open channel: one held at a close is never committed
    ("rx-release-gated-on-open", _RX,
     "      commit_held_w[c] = refill_w[c] && held_r[c];",
     "      commit_held_w[c]    = refill_w[c] && held_r[c] && open_i[c];",
     0, "B9 a frame held when its channel closes is still committed at the next refill"),
    # a refill in the header-write clock not seen: the frame held beside the token it brings
    *_both("rx-refill-in-the-header-clock-missed", _RX,
           "assign token_now_w       = (tokens_r[channel_r] != 8'd0) || refill_w[channel_r];",
           "assign token_now_w       = (tokens_r[channel_r] != 8'd0);",
           "B5 a refill in the clock of its second commits the frame then"),
)
