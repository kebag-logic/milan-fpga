# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Defects in the room that a frame finds in its receive ring, and in the register write one cycle after its request
(#1424).

Each row is an arm of mutants.py: its name, the file, the text, what it becomes, the adapter, the check that must
fail and, for the one that needs it, two interfaces.
"""

#: The room as it is registered, the test that it is no more than a ring has, and the test of a word.
_ROOM = "(ring_words_w - 16'd2) + tail_w - write_head_r[channel_r];"
_LIMIT = "(frame_room_r <= ring_words_w - 16'd2)"
_FITS = "(16'(q_word_idx_r[q_rd_r]) < frame_room_r)"
#: The block that registers the room, up to what says that it is known.
_BLOCK = "  always_ff @(posedge clk_i) begin : room\n"
_ROOM_LINES = (f"    frame_room_r    <= {_ROOM}\n    tail_in_range_r <= unread_words_w <= ring_words_w;\n"
               "    room_known_r    <= rst_n ")

ROWS = (
    # each end of the room, a word to either side
    ("rx-room-a-word-too-large", "KL_mbx_rx.sv", _FITS, "(16'(q_word_idx_r[q_rd_r]) <= frame_room_r)", 0,
     "I0 a record with one word too few, or with 0 to 3 words, counts in RX_DROP on channel 0"),
    ("rx-room-a-word-too-small", "KL_mbx_rx.sv", _FITS, "(16'(q_word_idx_r[q_rd_r]) + 16'd1 < frame_room_r)", 0,
     "I0 a record with exactly its room, one word more or a whole ring is stored on channel 0"),
    ("rx-room-of-one-word-is-a-whole-ring", "KL_mbx_rx.sv", _LIMIT, "(frame_room_r != 16'hFFFE)", 0,
     "I0 a record with one word too few, or with 0 to 3 words, counts in RX_DROP on channel 0"),
    ("rx-room-of-no-word-is-a-whole-ring", "KL_mbx_rx.sv", _LIMIT, "(frame_room_r != 16'hFFFF)", 0,
     "I0 a record with one word too few, or with 0 to 3 words, counts in RX_DROP on channel 0"),
    ("rx-room-of-a-whole-ring-is-none", "KL_mbx_rx.sv", _LIMIT, "(frame_room_r < ring_words_w - 16'd2)", 0,
     "I0 a record with exactly its room, one word more or a whole ring is stored on channel 0"),
    ("rx-room-without-the-header", "KL_mbx_rx.sv", _ROOM, "ring_words_w + tail_w - write_head_r[channel_r];", 0,
     "I0 a record with one word too few, or with 0 to 3 words, counts in RX_DROP on channel 0"),
    ("rx-room-of-the-first-ring", "KL_mbx_rx.sv", _ROOM,
     "(16'(MBX_CH_RX_WORDS_TBL_C[0]) - 16'd2) + tail_w - write_head_r[channel_r];", 0,
     "I0 a record with exactly its room, one word more or a whole ring is stored on channel 2"),
    # the register's own cycle
    ("rx-drains-before-the-room-is-known", "KL_mbx_rx.sv", "drain_w      = room_known_r &&",
     "drain_w      = channel_decided_r &&", 0, "I2 a frame right behind or before one for a full channel is stored"),
    ("rx-room-kept-while-a-frame-comes-in", "KL_mbx_rx.sv",
     "    frame_room_r    <= (ring", "    if (!room_known_r) frame_room_r    <= (ring", 0,
     "I1 a frame whose room ends before any of its words is stored if it is released before that word"),
    ("rx-tail-range-kept-while-a-frame-comes-in", "KL_mbx_rx.sv", "    tail_in_range_r <= unread",
     "    if (!channel_decided_r) tail_in_range_r <= unread", 0,
     "I2 a frame right behind one for a channel whose RX_TAIL is out of range is stored"),
    ("rx-tail-two-cycles-late", "KL_mbx_rx.sv", "assign tail_w         = rx_tail_words_i[16*channel_r +: 16];",
     "logic [MBX_N_CH_C*16-1:0] tails_r;\n  always_ff @(posedge clk_i) tails_r <= rx_tail_words_i;\n"
     "  assign tail_w         = tails_r[16*channel_r +: 16];", 0,
     "I3 the missing word released two clocks before the last byte counts, and later does not"),
    ("rx-overflow-forgotten", "KL_mbx_rx.sv", "          else overflow_r <= 1'b1;",
     "          else overflow_r <= 1'b1;\n        end else if (to_open_channel_r) begin\n          overflow_r <= 1'b0;",
     0, "I1 and dropped once if it is released after that word, before the frame ends"),
    ("rx-room-a-cycle-later-still", "KL_mbx_rx.sv", _BLOCK + _ROOM_LINES + "&& channel_decided_r;",
     "  logic decided_before_r;\n  always_ff @(posedge clk_i) decided_before_r <= channel_decided_r;\n"
     + _BLOCK + _ROOM_LINES + "&& decided_before_r;", 0, "I4 a frame is taken in a clock for each byte and two more"),
    # a frame that its last byte decides
    ("rx-room-taken-only-while-bytes-come", "KL_mbx_rx.sv", "    frame_room_r    <= (ring",
     "    if (st_r == RECV_S) frame_room_r    <= (ring", 0,
     "I5 a frame of 15 or 16 bytes right behind one for a full channel is stored in its own"),
    ("rx-last-byte-decides-and-drains-at-once", "KL_mbx_rx.sv", "drain_w      = room_known_r &&",
     "drain_w      = (st_r == RECV_S ? room_known_r : channel_decided_r) &&", 0,
     "I5 a frame of 15 or 16 bytes right behind one for a full channel is stored in its own"),
    ("rx-tail-range-taken-only-while-bytes-come", "KL_mbx_rx.sv", "    tail_in_range_r <= unread",
     "    if (st_r == RECV_S) tail_in_range_r <= unread", 0,
     "I5 such a frame right behind one that found its channel's RX_TAIL out of range is stored"),
    # the register write: what each of its registers holds
    ("top-write-takes-the-word-of-now", "KL_mbx.sv", "filter_en_r <= wr_data_r & (", "filter_en_r <= host_wdata_i & (",
     1, "R1 FILTER_EN keeps OPEN[7:0] only"),
    ("top-partial-strobe-counted-with-a-refused-commit", "KL_mbx.sv", "if ((wr_refused_r || ",
     "if ((1'b0 || ", 0, "R2 the refusal counts in BUS_ERR"),
)
