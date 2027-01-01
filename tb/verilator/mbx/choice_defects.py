# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Defects in the cycle between an event's choice and its record, in the comparison of a deadline, and before a
transmit record's check (#1417).

Each row is an arm of mutants.py: its name, the file, the text, what it becomes, the adapter, the check that
must fail and, for the one that needs it, two interfaces.
"""

ROWS = (
    ("evt-record-names-the-interface-of-now", "KL_mbx_evt.sv", "(32'(src_if_r) << MBX_EVREC_W0_IF_LSB_C)",
     "(32'(src_if_w) << MBX_EVREC_W0_IF_LSB_C)", 0,
     "J3 a change on interface 0 that is seen in the posting clock of interface 1 goes second", 2),
    ("evt-record-names-the-slot-of-now", "KL_mbx_evt.sv", "(32'(src_slot_r) << MBX_EV_TIMER_W1_SLOT_LSB_C)",
     "(32'(src_slot_w) << MBX_EV_TIMER_W1_SLOT_LSB_C)", 0,
     "J3 a slot that expires in the posting clock of another goes second"),
    ("evt-link-level-of-now", "KL_mbx_evt.sv", "32'(!posted_up_r[src_if_r])", "32'(link_up_i[src_if_r])", 0,
     "J1 a link that is up for clock 40 only posts both changes"),
    ("evt-count-lost-in-the-choice", "KL_mbx_evt.sv", "else if (avb_chg_p_i[i] && avb_cnt_r[i] != 16'hFFFF)",
     "else if (avb_chg_p_i[i] && avb_cnt_r[i] != 16'hFFFF && (chosen_r || src_w != SRC_AVB_S))", 0,
     "J2 a second pulse in the choice clock counts in the record"),
    ("evt-count-lost-in-the-post", "KL_mbx_evt.sv", "avb_cnt_r[i] <= 16'(avb_chg_p_i[i]);", "avb_cnt_r[i] <= '0;", 0,
     "J2 a second pulse in the posting clock counts in the next record"),
    ("evt-room-of-the-tail-before", "KL_mbx_evt.sv", "chosen_r && !gone_w && tail_r == evt_tail_words_i;",
     "chosen_r && !gone_w;", 0, "J7 an EVT_TAIL out of range up to the posting clock"),
    ("evt-room-of-the-head-before", "KL_mbx_evt.sv", "&& !busy_r && !start_w;",
     "&& (!busy_r || k_r == 2'd3) && !start_w;", 0, "J7 four free words: one record two clocks later"),
    ("evt-posts-a-choice-twice", "KL_mbx_evt.sv", "&& !busy_r && !start_w;", "&& !busy_r;", 0,
     "J0 an AVB_INFO change in clock 40"),
    ("evt-cancelled-timer-posts", "KL_mbx_evt.sv", "(src_r == SRC_TIMER_S && !pend_r[src_slot_r]) || ", "", 0,
     "J4 a cancel up to the choice clock takes the record back"),
    ("evt-rearmed-timer-posts-the-new-tag", "KL_mbx_evt.sv", "!pend_r[src_slot_r]",
     "!pend_r[src_slot_r] && !armed_r[src_slot_r]", 0,
     "J4 a second arm up to the choice clock takes the record back"),
    ("evt-expires-late", "KL_mbx_evt.sv", "now_ms_i[15:0] >= scan_dl_w[15:0]",
     "now_ms_i[15:0] > scan_dl_w[15:0]", 0,
     "M0 slot 3 expires at its deadline"),
    ("evt-only-exact-deadline", "KL_mbx_evt.sv",
     "(above_w || (equal_w && reached_w)) ^ now_ms_i[31] ^ scan_dl_w[31]", "now_ms_i == scan_dl_w", 0,
     "M2 a deadline already past expires at once"),
    ("evt-deadline-without-its-top-bit", "KL_mbx_evt.sv", " ^ now_ms_i[31] ^ scan_dl_w[31];", " ^ now_ms_i[31];", 0,
     "J9 a deadline passed if it is less than 2^31 ms behind NOW_MS"),
    ("evt-deadline-halves-apart", "KL_mbx_evt.sv", "(equal_w && reached_w)", "reached_w", 0,
     "J9 a deadline passed if it is less than 2^31 ms behind NOW_MS"),
    ("evt-deadline-without-its-upper-half", "KL_mbx_evt.sv", "(above_w || (equal_w && reached_w))",
     "(equal_w && reached_w)", 0, "J9 a deadline passed if it is less than 2^31 ms behind NOW_MS"),
    ("evt-tick-posts-after-its-end", "KL_mbx_evt.sv", " || (src_r == SRC_TICK_S && tick_cnt_r == 16'd0)", "", 0,
     "J5 the tick switched off up to the choice clock posts nothing"),
    ("evt-epoch-end-forgets-the-post", "KL_mbx_evt.sv", "ctr_seen_n_w[i][src_bit_r] = 1'b1;",
     "ctr_seen_n_w[i][src_bit_r] = !ctr_roll_w;", 0, "J6 an epoch that ends 0 clocks from the post"),
    ("evt-counter-change-lost-in-the-post", "KL_mbx_evt.sv",
     "ctr_chg_index_i[16*i +: 16]);\n    end\n  end : ctr_next",
     "ctr_chg_index_i[16*i +: 16]);\n      if (start_w && src_r == SRC_CTR_S && src_if_r == MBX_IF_W_C'(i)) "
     "ctr_pend_n_w[i][src_bit_r] = 1'b0;\n    end\n  end : ctr_next", 0,
     "J6 the same descriptor again in its posting clock"),
    ("evt-clears-the-descriptor-of-now", "KL_mbx_evt.sv", "ctr_pend_n_w[i][src_bit_r] = 1'b0;",
     "ctr_pend_n_w[i][src_bit_w] = 1'b0;", 0, "J6 another descriptor -1 clocks from the post"),
    ("evt-choice-kept-through-reset", "KL_mbx_evt.sv", "      chosen_r   <= 1'b0;\n", "", 0,
     "J8 the next record is the first of a new ring, with its own count"),
    ("tx-occupancy-of-another-channel", "KL_mbx_tx.sv", "tx_head_words_i[16*ch_r +: 16] - tail_r[ch_r] - ",
     "tx_head_words_i[16*scan_c_r +: 16] - tail_r[scan_c_r] - ", 0, "X4 a record's first byte comes"),
)
