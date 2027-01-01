#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""mutants.py - planted RTL defects the packet-mailbox suite must catch (#665 lane F0).

Each arm copies hdl/milan/mailbox to a scratch directory, writes ONE defect
into the copy (a substitution that must occur exactly once), builds the
suite's harness against the copy with the Makefile's own recipe (read through
`make print-vflags`, never restated here) through the adapter the arm names,
runs it, and requires the run to complete with exit 1 and a `[FAIL]` line
naming the arm's check. A few defects are in the bench instead: they show that
it notices when it no longer asks what it says. A positive control, the
unmodified RTL through both adapters, runs first. An arm that names two interfaces builds the contract's
two-interface variant, which the generator writes into the copy (as `make
run-if2` does into its build directory), so a defect only another interface
shows is graded there; that variant has its own positive controls. The tree
is never written: every build directory is under the scratch root.

Usage:
    python3 tb/verilator/mbx/mutants.py [--jobs N] [--keep DIR]
    python3 tb/verilator/mbx/mutants.py --quick   # the suite's default arm: one defect per leaf

Every run, a quick one too, first looks for the text of EVERY arm and is refused
when one is missing: a defect that is not planted proves nothing.
--quick runs QUICK only and no controls: the default `make` runs it after
run-wb and run-axil, which are its positive controls.

Exit 0 = every arm caught by its named check and both controls green;
1 = an arm escaped or a control failed; 2 = a fixture did not apply.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[2] / "scripts")]
import access_defects  # noqa: E402
import mutant_stage  # noqa: E402
RTL = HERE.parents[2] / "hdl" / "milan" / "mailbox"
GEN = HERE.parents[2] / "sw" / "mailbox" / "gen_mailbox.py"
CONTRACT_INC = HERE.parents[2] / "sw" / "firmware" / "ctrl" / "mbx"   # the Makefile's CONTRACT_INC
RTL_FILES = ("KL_mbx_pkg.sv", "KL_mbx_ring.sv", "KL_mbx_rx.sv", "KL_mbx_tx.sv", "KL_mbx_evt.sv", "KL_mbx.sv",
             "KL_mbx_wb.sv", "KL_mbx_axil.sv")
#: The control host interface wrapper's sources, the Makefile's CHI_RTL: always the tree's, since no arm plants a
#: defect in them; tb_mbx_top names them in a form (WRAP_P) the arms never build.
CHI_FILES = tuple(str(HERE.parents[2] / f) for f in (
    "hdl/milan/chi/KL_chi_pkg.sv", "hdl/milan/mailbox/KL_mbx_dma.sv", "hdl/milan/chi/KL_chi_regs.sv",
    "hdl/milan/chi/KL_chi_core.sv", "hdl/milan/chi/KL_chi_top.sv", "tb/verilator/chi/tb_chi_mbx_window.sv"))


@dataclass(frozen=True)
class Arm:
    """One planted defect: file, substitution, the adapter build, the check that must fail."""

    name: str
    path: str
    old: str
    new: str
    host: int
    needle: str
    ifs: int = 1        # the contract's interface count the arm builds; 2 is the generator's variant

    @property
    def source(self) -> Path:
        """The tree's file the defect goes into: a header of this bench, or a source of the RTL."""
        return (HERE if self.path.endswith(".hpp") else RTL) / self.path


ARMS = (
    Arm("rx-msg-type-ignored", "KL_mbx_rx.sv",
        "if (MBX_TERM_MASK_TBL_C[j][{1'b0, msg_type_r}]) begin",
        "if (1'b1) begin",
        0, "F2 ENTITY_DISCOVER for another entity, and AVAILABLE or DEPARTING"),
    Arm("rx-eq-own-is-eq-zero", "KL_mbx_rx.sv",
        "MBX_TEST_EQ_OWN_C:        if (field_ok && own_so_far_r[j])",
        "MBX_TEST_EQ_OWN_C:        if (field_ok && zero_so_far_r[j])",
        0, "F2 ENTITY_DISCOVER for this entity passes"),
    Arm("rx-field-length-unchecked", "KL_mbx_rx.sv",
        "MBX_TEST_EQ_ZERO_C:       if (field_ok && zero_so_far_r[j])",
        "MBX_TEST_EQ_ZERO_C:       if (zero_so_far_r[j])",
        0, "F2 a DISCOVER truncated"),
    Arm("rx-writes-past-free-space", "KL_mbx_rx.sv",
        "+ 32'd2 < 32'(free_words_w))",
        "+ 32'd2 < 32'(free_words_w) + 32'd64)",
        0, "D0 every unread record survives"),
    Arm("rx-bucket-never-drains", "KL_mbx_rx.sv",
        "      if ((commit_w && channel_r == MBX_CH_W_C'(c)) || commit_held_w[c]) tokens = tokens - 9'd1;\n",
        "",
        0, "T0 only the frame behind the held one counts in RATE_DROP"),
    Arm("rx-lanes-big-endian", "KL_mbx_rx.sv",
        "(5'd8 * 5'(byte_lane_r))",
        "(5'd8 * (5'd3 - 5'(byte_lane_r)))",
        0, "F1 frame byte k is ring word"),
    # lane FC: the classification is per match tuple now, so the subtype term is the tuple's
    # (round 2: read from `subtype`, byte 14 held for the decision at byte 15)
    Arm("rx-subtype-ignored", "KL_mbx_rx.sv",
        "(MBX_TUPLE_HAS_SUBTYPE_TBL_C[j] == 0 || subtype == 8'(MBX_TUPLE_SUBTYPE_TBL_C[j]))", "1'b1", 0,
        "C0 ACMP to this talker or this listener passes"),
    Arm("tx-reserved-word-unchecked", "KL_mbx_tx.sv",
        "if (w0_ok_w && (rd_data_i >> MBX_TXREC_W1_RSVD_LSB_C) == 32'd0) begin", "if (w0_ok_w) begin", 0,
        "X1 a malformed TX record counts once in TX_ERR"),
    Arm("tx-refusal-no-flush", "KL_mbx_tx.sv", "tail_r[ch_r] <= tx_head_words_i[16*ch_r +: 16];",
        "tail_r[ch_r] <= tail_r[ch_r];", 0, "X1 and flushes the ring to TX_HEAD"),
    # The merge before commit order: plain round-robin over the channels, from the one served last, SEQ and
    # SRP ignored (the scan's origin to the read, its pick the first pending channel).
    Arm("tx-round-robin", "KL_mbx_tx.sv",
        "    scan_ch_w = MBX_CH_W_C'(scan_k_r);\n"
        "    scan_rd_w = (st_r == SCAN_S) && int'(scan_k_r) < int'(MBX_N_CH_C) && pend_w[scan_ch_w];\n"
        "    seq_w     = 16'(rd_data_i >> MBX_TXREC_W1_SEQ_LSB_C);\n"
        "    dseq_w    = seq_w - best_seq_r;\n"
        "    before_w  = !best_v_r || (best_ch_r != FIRST_CH_C && (scan_c_r == FIRST_CH_C || dseq_w[15]));\n",
        "    scan_ch_w = MBX_CH_W_C'((int'(ch_r) + 1 + int'(scan_k_r)) % int'(MBX_N_CH_C));\n"
        "    scan_rd_w = (st_r == SCAN_S) && int'(scan_k_r) < int'(MBX_N_CH_C) && pend_w[scan_ch_w];\n"
        "    seq_w     = 16'(rd_data_i >> MBX_TXREC_W1_SEQ_LSB_C);\n"
        "    dseq_w    = seq_w - best_seq_r;\n"
        "    before_w  = !best_v_r;\n", 0,
        "X2 ACMP, ACMP, then AECP committed behind a stalled ACMP frame leave as 1, 1, 2"),
    # Commit order kept, ties round-robin from the channel served last, as before #1109.
    Arm("tx-ties-round-robin", "KL_mbx_tx.sv",
        "scan_ch_w = MBX_CH_W_C'(scan_k_r);",
        "scan_ch_w = MBX_CH_W_C'((int'(ch_r) + 1 + int'(scan_k_r)) % int'(MBX_N_CH_C));", 0,
        "X2 equal SEQs leave by channel index"),
    # The merge before #1109: commit order across every channel, MRP behind earlier ATDECC and MAAP records.
    Arm("tx-commit-order-only", "KL_mbx_tx.sv",
        "before_w  = !best_v_r || (best_ch_r != FIRST_CH_C && (scan_c_r == FIRST_CH_C || dseq_w[15]));",
        "before_w  = !best_v_r || dseq_w[15];", 0, "X2 MRP first at a record boundary"),
    # The merge's state kept through a reset: the frame the reset cut goes on leaving.
    Arm("tx-reset-keeps-the-state", "KL_mbx_tx.sv",
        "      st_r       <= IDLE_S;\n      ch_r       <= '0;\n",
        "      ch_r       <= '0;\n", 0, "X3 after a reset mid-frame"),
    # MRP first, the rest by channel index: SEQ ignored below the SRP channel.
    Arm("tx-index-not-seq", "KL_mbx_tx.sv",
        "before_w  = !best_v_r || (best_ch_r != FIRST_CH_C && (scan_c_r == FIRST_CH_C || dseq_w[15]));",
        "before_w  = !best_v_r || (best_ch_r != FIRST_CH_C && scan_c_r == FIRST_CH_C);", 0,
        "X2 after an SRP frame, AECP, ACMP and ADP leave in the order they were committed"),
    Arm("tx-seq-wrap-unsigned", "KL_mbx_tx.sv",
        "before_w  = !best_v_r || (best_ch_r != FIRST_CH_C && (scan_c_r == FIRST_CH_C || dseq_w[15]));",
        "before_w  = !best_v_r || (best_ch_r != FIRST_CH_C && (scan_c_r == FIRST_CH_C || seq_w < best_seq_r));",
        0, "X2 SEQ 0xFFFF leaves before SEQ 0x0000"),
    # Equal SEQs from the last channel scanned, not the first: the tie goes to the higher index.
    Arm("tx-ties-last-index", "KL_mbx_tx.sv",
        "(scan_c_r == FIRST_CH_C || dseq_w[15])", "(scan_c_r == FIRST_CH_C || dseq_w[15] || dseq_w == 16'd0)", 0,
        "X2 equal SEQs leave by channel index"),
    Arm("evt-rearm-keeps-tag", "KL_mbx_evt.sv", "          tag_r[SW_C'(tmr_slot_i)] <= tmr_tag_i;\n", "", 0,
        "M1 a re-armed slot expires once, with the second arm's tag"),
    Arm("evt-cancel-arms", "KL_mbx_evt.sv", "armed_r[SW_C'(tmr_slot_i)] <= (32'(tmr_op_i) == MBX_TMR_OP_ARM_C);",
        "armed_r[SW_C'(tmr_slot_i)] <= 1'b1;", 0, "M0 no event by +4 ms"),
    Arm("evt-tick-count-lost", "KL_mbx_evt.sv", "tick_cnt_r <= tick_cnt_r + 16'd1;", "tick_cnt_r <= 16'd1;", 0,
        "K1 carrying every tick"),
    Arm("top-tick-always-enabled", "KL_mbx.sv", ".tick_en_i         (tick_ctl_r[MBX_TICK_CTL_EN_LSB_C]),",
        ".tick_en_i         (1'b1),", 0, "K0 no TICK while TICK_CTL.EN is clear"),
    Arm("top-gm-hi-live", "KL_mbx.sv", "mbx_place_f(32'(gm_hi_snap_r[0]),",
        "mbx_place_f(32'(evt_i[0].gm_id[63:32]),",
        0, "G0 GM_HI reads the snapshot"),
    Arm("top-partial-strobe-accepted", "KL_mbx.sv",
        "assign wr_w      = host_req_i && host_we_i && (host_be_i == 4'hF);",
        "assign wr_w      = host_req_i && host_we_i;", 0, "R2 a write with a partial strobe leaves the register"),
    Arm("top-irq-ignores-enable", "KL_mbx.sv", ") & irq_enable_r);", ") & 32'hFFFF_FFFF);", 0,
        "R2 a cause that is not enabled leaves the line low"),
    Arm("rx-maap-empty-count-overlaps", "KL_mbx_rx.sv", "&& (field_r[j][15:0] != 16'd0) && (maap_count_i",
        "&& (maap_count_i", 0, "C2 MAAP PROBE/DEFEND/ANNOUNCE overlapping this range pass"),
    Arm("rx-maap-no-range-overlaps", "KL_mbx_rx.sv", "(field_r[j][15:0] != 16'd0) && (maap_count_i != 16'd0)",
        "(field_r[j][15:0] != 16'd0)", 0, "C2 no MAAP frame passes while MAAP_COUNT is 0"),
    Arm("rx-range-hit-stays-to-the-verdict", "KL_mbx_rx.sv", "overlap_r[j] <= rst_n && (MBX_TERM_TEST_TBL_C[j]",
        "overlap_r[j] <= (overlap_r[j] && frame_bytes_r != 11'd0) || (MBX_TERM_TEST_TBL_C[j]", 0,
        "C2 a MAAP PROBE whose range overlaps only while half received does not pass"),
    Arm("rx-range-test-one-cycle-late", "KL_mbx_rx.sv",
        "      overlap_r[j] <= rst_n && (MBX_TERM_TEST_TBL_C[j] == MBX_TEST_RANGE_OVERLAP_C)\n",
        "      begin : late\n        logic [TERMS_C-1:0] late_r;\n        overlap_r[j] <= late_r[j];\n"
        "        late_r[j] <= field_r[j][15:0] != 16'd0 && req_end >= {1'b0, maap_base_i}\n"
        "                     && own_end >= {1'b0, field_r[j][63:16]};\n      end\n"
        "      if (1'b0) overlap_r[j] <= rst_n\n",
        0, "C2 a MAAP PROBE that ends with its overlapping range passes"),
    Arm("rx-drop-uncounted", "KL_mbx_rx.sv",
        "rx_drop_r[c] != 16'hFFFF)\n"
        "          rx_drop_r[c] <= rx_drop_r[c] + 16'd1;",
        "rx_drop_r[c] != 16'hFFFF) rx_drop_r[c] <= rx_drop_r[c];",
        0, "D0 a frame the free space cannot hold counts in RX_DROP"),
    Arm("rx-refill-slow", "KL_mbx_rx.sv", "+ 32'd1 >= MBX_CH_RATE_REFILL_MS_TBL_C[c]);",
        "+ 32'd1 >= 2 * MBX_CH_RATE_REFILL_MS_TBL_C[c]);", 0, "T1 one refill period buys exactly one more frame"),
    Arm("tx-lanes-reversed", "KL_mbx_tx.sv", "assign tx_data_o  = pw_r[8*lane_r +: 8];",
        "assign tx_data_o  = pw_r[8*(2'd3 - lane_r) +: 8];", 0, "X0 the first frame leaves byte for byte"),
    Arm("evt-link-never-posts", "KL_mbx_evt.sv", "link_has_w[i] = link_up_i[i] != posted_up_r[i];",
        "link_has_w[i] = 1'b0;", 0, "E0 a link rise posts a LINK event"),
    Arm("evt-gm-domain-dropped", "KL_mbx_evt.sv",
        "w3_w = 32'(gptp_domain_i[8*src_if_r +: 8]) << MBX_EV_GM_W3_DOMAIN_LSB_C;", "w3_w = '0;", 0,
        "E1 GM DOMAIN"),
    Arm("evt-expires-late", "KL_mbx_evt.sv", "$signed(now_ms_i - dl_r[scan_r]) >= 0",
        "$signed(now_ms_i - dl_r[scan_r]) > 0",
        0, "M0 slot 3 expires at its deadline"),
    Arm("top-irq-enable-unmasked", "KL_mbx.sv",
        "if (wr_w && off_w == AW2_C'(MBX_REG_IRQ_ENABLE_C)) irq_enable_r <= host_wdata_i & (",
        "if (wr_w && off_w == AW2_C'(MBX_REG_IRQ_ENABLE_C)) irq_enable_r <= host_wdata_i | (", 0,
        "R1 IRQ_ENABLE keeps RX[7:0], EVT and ERR only"),
    Arm("rx-closed-channel-stores", "KL_mbx_rx.sv",
        "to_open_channel_r   <= tuple_hit_w && open_i[tuple_channel_w];",
        "to_open_channel_r   <= tuple_hit_w;",
        0, "F0 a closed channel stores nothing"),
    # lane FC: a channel's second EtherType is its second match tuple now (MVRP's)
    Arm("rx-second-ethertype-ignored", "KL_mbx_rx.sv",
        "for (int j = 0; j < int'(TUPLES_C); j++) begin",
        "for (int j = 0; j < int'(TUPLES_C); j += int'(MBX_MAX_TUPLES_C)) begin",
        0, "C3 every MSRP and MVRP PDU reaches the SRP ring"),
    # The three host-counter guards (R496-1 F4).
    Arm("rx-tail-unguarded", "KL_mbx_rx.sv",
        "free_words_w   = (stored_words_w > ring_words_w || unread_words_w > ring_words_w)\n"
        "                     ? 16'd0 : ring_words_w - stored_words_w;",
        "free_words_w   = ring_words_w - stored_words_w;",
        0, "H0 an RX_TAIL ahead of RX_HEAD stores nothing"),
    Arm("tx-head-unguarded", "KL_mbx_tx.sv", "&& occ_r <= ring_words_w && rec_words_w <= occ_r;",
        "&& rec_words_w <= occ_r;", 0, "H1 a TX_HEAD more than the ring ahead of TX_TAIL is refused"),
    Arm("evt-tail-unguarded", "KL_mbx_evt.sv",
        "free_w = (used_w > 16'(MBX_EVT_WORDS_C)) ? 16'd0 : 16'(MBX_EVT_WORDS_C) - used_w;",
        "free_w = 16'(MBX_EVT_WORDS_C) - used_w;", 0, "H2 an EVT_TAIL ahead of EVT_HEAD posts nothing"),
    Arm("evt-only-exact-deadline", "KL_mbx_evt.sv", "$signed(now_ms_i - dl_r[scan_r]) >= 0",
        "now_ms_i == dl_r[scan_r]", 0, "M2 a deadline already past expires at once"),
    Arm("wb-address-shifted", "KL_mbx_wb.sv", "assign host_addr_o  = wb_adr_i[ADDR_W_P-1:0];",
        "assign host_addr_o  = {wb_adr_i[ADDR_W_P-2:0], 1'b0};", 0, "R0 CAPS.N_CH"),
    Arm("axil-read-uses-write-address", "KL_mbx_axil.sv",
        "assign host_addr_o  = go_wr_w ? aw_addr_r : ar_addr_r;", "assign host_addr_o  = aw_addr_r;", 1,
        "R0 CAPS."),   # any field: the read returns ID, and one field of the two registers can agree (#1284)
    # The two combinational READYs of the adapter this one replaced: AR
    # yielding to a write offered in the same cycle, and AW waiting for W.
    Arm("axil-arready-follows-awvalid", "KL_mbx_axil.sv", "assign s_arready_o  = !ar_full_r;",
        "assign s_arready_o  = !ar_full_r && !s_awvalid_i;", 1, "A0 no AXI4-Lite output followed"),
    Arm("axil-awready-waits-for-wvalid", "KL_mbx_axil.sv", "assign s_awready_o  = !aw_full_r;",
        "assign s_awready_o  = !aw_full_r && s_wvalid_i;", 1, "A0 no AXI4-Lite output followed"),
    Arm("axil-write-without-w", "KL_mbx_axil.sv", "assign wr_ok_w = aw_full_r && w_full_r && !bvalid_r && !busy_r;",
        "assign wr_ok_w = aw_full_r && !bvalid_r && !busy_r;", 1, "A1 and no B answers it before its W"),
    Arm("axil-write-ignores-b-slot", "KL_mbx_axil.sv",
        "assign wr_ok_w = aw_full_r && w_full_r && !bvalid_r && !busy_r;",
        "assign wr_ok_w = aw_full_r && w_full_r && !busy_r;", 1, "A4 each write is answered by exactly one B"),
    Arm("axil-b-dropped-without-bready", "KL_mbx_axil.sv", "else if (s_bready_i) bvalid_r <= 1'b0;",
        "else bvalid_r <= 1'b0;", 1, "A4 BVALID holds for 10 clocks"),
    Arm("axil-r-dropped-without-rready", "KL_mbx_axil.sv",
        "end else if (s_rready_i) begin\n        rvalid_r <= 1'b0;", "end else begin\n        rvalid_r <= 1'b0;", 1,
        "A5 RVALID holds for 10 clocks"),
    # RDATA following the host port past its answer: since KL_mbx holds a register
    # read's answer until the next request (#870), it shows as a ring word read stale
    Arm("axil-rdata-follows-port", "KL_mbx_axil.sv", "assign s_rdata_o    = rdata_r;",
        "assign s_rdata_o    = host_rdata_i;", 1, "F1 record LEN"),
    Arm("axil-read-before-write", "KL_mbx_axil.sv", "assign go_rd_w = rd_ok_w && !wr_ok_w;",
        "assign go_rd_w = rd_ok_w;", 1, "A3 the read answers its own address"),
    # A beat taken on the cycle its slot drains: the slot loads only when
    # empty, so the beat is lost and every later W pairs with the next AW.
    Arm("axil-wready-while-issuing", "KL_mbx_axil.sv", "assign s_wready_o   = !w_full_r;",
        "assign s_wready_o   = !w_full_r || go_wr_w;", 1, "A7 each write's data lands at its own address"),
    Arm("axil-awready-while-issuing", "KL_mbx_axil.sv", "assign s_awready_o  = !aw_full_r;",
        "assign s_awready_o  = !aw_full_r || go_wr_w;", 1, "A7 each write's data lands at its own address"),
    Arm("axil-reset-keeps-aw", "KL_mbx_axil.sv", "      aw_full_r <= 1'b0;\n      aw_addr_r <= '0;\n",
        "      aw_addr_r <= '0;\n", 1, "A6 an AW taken before a reset is forgotten"),
    # ---- lane FC: one defect per rule of the full-tuple filter ----
    # 1. tagged frames never reach a mailbox: a classifier that takes a C-tag's
    #    TPID for any tuple's EtherType, so a tagged MSRP or MVRP frame, whose
    #    tuples read no subtype, lands in the SRP ring
    Arm("rx-tpid-matches-a-tuple", "KL_mbx_rx.sv",
        "if (!tuple_hit_w && dst_ok && ethertype == 16'(MBX_TUPLE_ETHERTYPE_TBL_C[j])",
        "if (!tuple_hit_w && dst_ok && (ethertype == 16'(MBX_TUPLE_ETHERTYPE_TBL_C[j]) || ethertype == 16'h8100)",
        0, "Q1 tagged, it (srp MSRP): no RX record"),
    # 2. each channel matches its exact tuple: destination, EtherType, subtype
    Arm("rx-dst-ignored", "KL_mbx_rx.sv",
        "dst_ok = (MBX_TUPLE_DST_TBL_C[j] == MBX_DST_MAC_C\n"
        "                && dst_mac_r == {16'(MBX_TUPLE_DST_HI_TBL_C[j]), MBX_TUPLE_DST_LO_TBL_C[j]})\n"
        "               || (MBX_TUPLE_DST_TBL_C[j] == MBX_DST_OWN_C && frame_if_in_range_w && dst_mac_r == own_mac_w);",
        "dst_ok = MBX_TUPLE_DST_TBL_C[j] != MBX_DST_NONE_C;",
        0, "Q2 to another destination MAC, it (adp)"),
    Arm("rx-multicast-dst-ignored", "KL_mbx_rx.sv",
        "                && dst_mac_r == {16'(MBX_TUPLE_DST_HI_TBL_C[j]), MBX_TUPLE_DST_LO_TBL_C[j]})",
        ")",
        0, "Q2 to another destination MAC, it (srp MSRP)"),
    Arm("rx-ethertype-ignored", "KL_mbx_rx.sv",
        "if (!tuple_hit_w && dst_ok && ethertype == 16'(MBX_TUPLE_ETHERTYPE_TBL_C[j])",
        "if (!tuple_hit_w && dst_ok",
        0, "Q3 under another control EtherType, it (adp)"),
    # 3. own unicast is the arrival interface's MAC, never any unicast
    Arm("rx-own-any-unicast", "KL_mbx_rx.sv",
        "(MBX_TUPLE_DST_TBL_C[j] == MBX_DST_OWN_C && frame_if_in_range_w && dst_mac_r == own_mac_w)",
        "(MBX_TUPLE_DST_TBL_C[j] == MBX_DST_OWN_C && !dst_mac_r[40])",
        0, "Q2 to another destination MAC, it (aecp, command)"),
    Arm("rx-own-mac-of-interface-0", "KL_mbx_rx.sv",
        "if (int'(frame_if_r) == i) begin\n"
        "        own_mac_w",
        "if (i == 0) begin\n"
        "        own_mac_w",
        0, "Q8 another interface's own MAC, or one on an index with no interface, reaches no ring"),
    Arm("rx-own-mac-low-word-only", "KL_mbx_rx.sv",
        "&& frame_if_in_range_w && dst_mac_r == own_mac_w)",
        "&& frame_if_in_range_w && dst_mac_r[31:0] == own_mac_w[31:0])",
        0, "Q8 a MAC differing from OWN_MAC in MAC[47:32] only"),
    Arm("top-own-mac-halves-swapped", "KL_mbx.sv", "own_mac_w[48*i +: 48] = {own_mac_hi_r[i], own_mac_lo_r[i]};",
        "own_mac_w[48*i +: 48] = {own_mac_lo_r[i][15:0], own_mac_lo_r[i][31:16], own_mac_hi_r[i]};", 0,
        "Q0 a valid frame reaches its channel (acmp, own unicast)"),
    Arm("top-own-mac-hi-read-from-lo", "KL_mbx.sv", "& 32'(32'(own_mac_hi_r[0])))",
        "& 32'(32'(own_mac_lo_r[0])))", 0, "R1 OWN_MAC_LO keeps every bit and OWN_MAC_HI keeps MAC[47:32] only"),
    # 4. AECP: (command AND target = own) OR (response AND controller = own),
    #    planted in the generated package the RTL reads its terms from
    Arm("pkg-aecp-command-only", "KL_mbx_pkg.sv", "MBX_CH_AECP_T1_TEST_C = 32'd2;", "MBX_CH_AECP_T1_TEST_C = 32'd0;", 0,
        "Q7 the CONTROLLER_AVAILABLE response for this controller reaches the AECP ring"),
    Arm("pkg-aecp-target-term-any-type", "KL_mbx_pkg.sv", "MBX_CH_AECP_T0_MSG_MASK_C = 32'h00005555;",
        "MBX_CH_AECP_T0_MSG_MASK_C = 32'h0000FFFF;", 0,
        "Q5 an AECP response for another controller, even to this target"),
    Arm("pkg-aecp-controller-term-any-type", "KL_mbx_pkg.sv", "MBX_CH_AECP_T1_MSG_MASK_C = 32'h0000AAAA;",
        "MBX_CH_AECP_T1_MSG_MASK_C = 32'h0000FFFF;", 0,
        "Q5 an AECP command for another target, even with this controller"),
    # 5. FILTER_MISMATCH: an untagged control frame failing its tuple, once;
    #    never a valid, tagged, identity-refused or short one; it sets ERR
    Arm("rx-mismatch-never-counted", "KL_mbx_rx.sv",
        "unmatched_control_r <= control_ethertype_w && !tuple_hit_w;",
        "unmatched_control_r <= 1'b0;",
        0, "Q2 to another destination MAC, it (adp): FILTER_MISMATCH counts it once"),
    Arm("rx-mismatch-counts-valid", "KL_mbx_rx.sv",
        "unmatched_control_r <= control_ethertype_w && !tuple_hit_w;",
        "unmatched_control_r <= control_ethertype_w;",
        0, "Q0 a valid frame never counts in FILTER_MISMATCH (adp)"),
    Arm("rx-mismatch-counts-any-ethertype", "KL_mbx_rx.sv",
        "if (MBX_TUPLE_DST_TBL_C[j] != MBX_DST_NONE_C && ethertype == 16'(MBX_TUPLE_ETHERTYPE_TBL_C[j]))\n"
        "        control_ethertype_w = 1'b1;",
        "control_ethertype_w = 1'b1;",
        0, "Q1 tagged, it (adp): FILTER_MISMATCH does not count it"),
    Arm("rx-mismatch-counts-identity-refusals", "KL_mbx_rx.sv",
        "verdict_mismatch_r  <= unmatched_control_r;",
        "verdict_mismatch_r  <= unmatched_control_r || (to_open_channel_r && !rule_pass_w);",
        0, "Q5 ENTITY_DISCOVER for another entity: FILTER_MISMATCH does not count it"),
    Arm("rx-mismatch-counted-twice", "KL_mbx_rx.sv", "mismatch_r <= mismatch_r + 16'd1;",
        "mismatch_r <= mismatch_r + 16'd2;", 0, "Q9 five tuple failures in a row count five"),
    Arm("rx-mismatch-needs-an-open-channel", "KL_mbx_rx.sv",
        "unmatched_control_r <= control_ethertype_w && !tuple_hit_w;",
        "unmatched_control_r <= control_ethertype_w && !tuple_hit_w && open_i != '0;",
        0, "Q9 with every channel closed, an untagged AAF: FILTER_MISMATCH counts it once"),
    Arm("rx-short-frame-counted", "KL_mbx_rx.sv",
        "            channel_decided_r <= 1'b1;\n"
        "            to_open_channel_r <= 1'b0;\n",
        "            channel_decided_r <= 1'b1;\n"
        "            to_open_channel_r <= 1'b0;\n"
        "            unmatched_control_r      <= 1'b1;\n",
        0, "Q9 valid, tagged and identity-refused frames, and one that ends before byte 14, leave it"),
    Arm("rx-mismatch-sets-no-err", "KL_mbx_rx.sv",
        "assign err_p_o           = count_rx_drop_w || count_rate_drop_w || count_mismatch_w;",
        "assign err_p_o           = count_rx_drop_w || count_rate_drop_w;",
        0, "Q9 a mismatch sets IRQ_STATUS.ERR"),
    # the token buckets stay, apart from the filter: a refusal takes no token
    Arm("rx-refusal-takes-a-token", "KL_mbx_rx.sv",
        "if ((commit_w && channel_r == MBX_CH_W_C'(c)) || commit_held_w[c]) tokens = tokens - 9'd1;",
        "if (((commit_w || (take_verdict_w && to_open_channel_r && !rule_pass_w)) && channel_r == MBX_CH_W_C'(c))"
        " || commit_held_w[c]) tokens = tokens - 9'd1;",
        0, "Q10 refusals by the filter take no token"),
)


def _absent_interface(block: str) -> tuple[str, str]:
    """A block's line of the read decode, and the line with which the first interface the build does not have
    answers as interface 0."""
    at, name = f"    rd_{block}_at_w   = ", f"MBX_{block.upper()}"
    return f"{at}in_block\n", (f"{at}(in_block || (rd_off_w >> $clog2({name}_STRIDE_C))"
                               f" == AW2_C'({name}_BASE_C / {name}_STRIDE_C + MBX_N_IF_C))\n")


def _both(name: str, path: str, old: str, new: str, needle: str, ifs: int = 1) -> tuple[Arm, Arm]:
    """One defect planted through each bus adapter: `name` on Wishbone, `name-axil` on AXI4-Lite."""
    return Arm(name, path, old, new, 0, needle, ifs), Arm(f"{name}-axil", path, old, new, 1, needle, ifs)


#: ---- lane FC round 2: the MAAP DEFEND to own unicast (IEEE 1722-2016 B.2.1),
#: one defect per rule through both adapters (the model's twins are in
#: sw/firmware/ctrl/test/ctrl_mutants.py) ----
ARMS += (
    # a DEFEND to this interface's own MAC is delivered: the tuple dropped from
    # the contract, the message type read one byte early, the channel decided
    # at byte 14 before the message type arrives
    *_both("pkg-maap-defend-tuple-dropped", "KL_mbx_pkg.sv", "MBX_CH_MAAP_M1_DST_C = 32'd2;",
           "MBX_CH_MAAP_M1_DST_C = 32'd0;", "Q11 a DEFEND to this interface's own MAC reaches the MAAP ring"),
    *_both("rx-msg-type-off-by-one", "KL_mbx_rx.sv",
           "msg                 = (frame_bytes_r == 11'(MBX_MSG_TYPE_BYTE_C)) ? rx_data_i[3:0] : 4'd0;",
           "msg                 = subtype[3:0];",
           "Q11 a DEFEND to this interface's own MAC reaches the MAAP ring"),
    *_both("rx-classified-before-msg-type", "KL_mbx_rx.sv",
           "assign at_deciding_byte_w = (frame_bytes_r == 11'(MBX_MSG_TYPE_BYTE_C))\n"
           "                              || (rx_last_i && frame_bytes_r == 11'(MBX_SUBTYPE_BYTE_C));",
           "assign at_deciding_byte_w = (frame_bytes_r == 11'(MBX_SUBTYPE_BYTE_C));",
           "Q11 a DEFEND to this interface's own MAC reaches the MAAP ring"),
    # a PROBE or ANNOUNCE to it is rejected and counted: the tuple's message
    # types ignored, a frame to the own MAC never counted
    *_both("rx-tuple-msg-type-ignored", "KL_mbx_rx.sv",
           "\n          && MBX_TUPLE_MSG_MASK_TBL_C[j][{1'b0, msg}]) begin", ") begin",
           "Q11 a PROBE to this interface's own MAC: no RX record"),
    *_both("rx-own-unicast-never-counted", "KL_mbx_rx.sv",
           "unmatched_control_r <= control_ethertype_w && !tuple_hit_w;",
           "unmatched_control_r <= control_ethertype_w && !tuple_hit_w && !(frame_if_in_range_w && dst_mac_r =="
           " own_mac_w);",
           "Q11 a PROBE to this interface's own MAC: FILTER_MISMATCH counts it once"),
    # a DEFEND to a foreign unicast is rejected: the DEFEND tuple takes any unicast
    *_both("rx-defend-any-unicast", "KL_mbx_rx.sv",
           "(MBX_TUPLE_DST_TBL_C[j] == MBX_DST_OWN_C && frame_if_in_range_w && dst_mac_r == own_mac_w)",
           "(MBX_TUPLE_DST_TBL_C[j] == MBX_DST_OWN_C && ((frame_if_in_range_w && dst_mac_r == own_mac_w)\n"
           "                   || (MBX_TUPLE_MSG_MASK_TBL_C[j] != 32'hFFFF && !dst_mac_r[40])))",
           "Q11 a DEFEND to a unicast MAC no interface owns: no RX record"),
    # a frame that ends at byte 14, before its message type, is still decided:
    # without the last-byte decision it never is, and the receive path waits
    *_both("rx-short-frame-never-classified", "KL_mbx_rx.sv",
           " || (rx_last_i && frame_bytes_r == 11'(MBX_SUBTYPE_BYTE_C));",
           ";",
           "Q11 a DEFEND to this interface's own MAC that ends at byte 14, before its message_type"),
)


#: ---- lane F3: the adp channel's bound talkers (#665, comment 6029368753),
#: one defect per rule through both adapters (the model's twins are in
#: sw/firmware/ctrl/test/ctrl_mutants.py). Round 3 holds the table in
#: distributed RAM and compares it byte by byte (comment 6032450078): the
#: round-2 rules are planted on the lines that now carry them ----
ARMS += (
    # an ENTITY_AVAILABLE or ENTITY_DEPARTING of a bound talker passes: the term
    # dropped from the contract, the identity's halves swapped into the compare
    *_both("pkg-adp-bound-term-dropped", "KL_mbx_pkg.sv", "MBX_CH_ADP_T2_TEST_C = 32'd5;",
           "MBX_CH_ADP_T2_TEST_C = 32'd0;", "Q12 an ENTITY_AVAILABLE of a bound talker reaches the adp ring"),
    *_both("rx-bound-copy-halves-swapped", "KL_mbx_rx.sv",
           "EID_ADDR_W_C'(2 * int'(copy_entry_r) + int'(copy_byte_r[2]))",
           "EID_ADDR_W_C'(2 * int'(copy_entry_r) + int'(!copy_byte_r[2]))",
           "Q12 an ENTITY_AVAILABLE of a bound talker reaches the adp ring"),
    # only those two message types, only the whole identity, only an enabled entry
    *_both("pkg-adp-bound-term-any-type", "KL_mbx_pkg.sv", "MBX_CH_ADP_T2_MSG_MASK_C = 32'h00000003;",
           "MBX_CH_ADP_T2_MSG_MASK_C = 32'h0000FFFF;",
           "Q12 no other message_type of a bound talker passes on its entity_id"),
    *_both("rx-bound-low-word-only", "KL_mbx_rx.sv",
           "(frame_bytes_r == 11'(BOUND_OFFSET_C) || entry_match_r[e])",
           "(frame_bytes_r == 11'(BOUND_OFFSET_C + 4) || entry_match_r[e])",
           "Q12 an entity_id differing from the entry in [63:32] only"),
    *_both("rx-bound-enable-ignored", "KL_mbx_rx.sv",
           "entry_live_w[e]       = frame_has_table_w && bound_en_r[int'(table_if_w) * int'(BOUND_PER_IF_C) + e]\n"
           "                              && ",
           "entry_live_w[e] = frame_has_table_w && ",
           "Q12 an entry with BOUND_EN clear, its identity still written"),
    *_both("rx-bound-field-length-unchecked", "KL_mbx_rx.sv",
           "MBX_TEST_EQ_BOUND_C:      if (field_ok && bound_hit_w)", "MBX_TEST_EQ_BOUND_C:      if (bound_hit_w)",
           "Q12 an ENTITY_AVAILABLE of a bound talker that ends inside its entity_id"),
    # every entry takes part, and each is written and read at its own address
    *_both("rx-bound-first-entry-only", "KL_mbx_rx.sv",
           "assign bound_hit_w = |(entry_match_r & entry_live_w);",
           "assign bound_hit_w = entry_match_r[0] && entry_live_w[0];",
           "Q12 the last entry passes its talker"),
    *_both("rx-bound-entry-write-lands-in-entry-0", "KL_mbx_rx.sv",
           "assign eid_write_addr_w = EID_ADDR_W_C'(2 * int'(host_entry_w) + int'(host_reg_is_eid_hi_w));",
           "assign eid_write_addr_w = EID_ADDR_W_C'(int'(host_reg_is_eid_hi_w));",
           "R1 each bound-talker entry keeps"),
    *_both("top-bound-entry-decoded-as-0", "KL_mbx.sv", "    bnd_entry_w = 5'(entry);", "    bnd_entry_w = '0;",
           "R1 each bound-talker entry keeps"),
    # the read side's decode (#870) taking BOUND_EN for a BOUND_EID word
    *_both("top-bound-read-en-decoded-as-eid", "KL_mbx.sv",
           "    if (in_entry == AW2_C'(MBX_BND_REG_BOUND_EN_C)) rd_bnd_reg_w = 2'd2;\n", "",
           "R1 each bound-talker entry keeps"),
    *_both("top-bound-en-read-from-eid", "KL_mbx.sv",
           "& 32'(mbx_place_f(32'(bnd_en_w), MBX_BOUND_EN_EN_LSB_C, MBX_BOUND_EN_EN_WIDTH_C)))",
           "& 32'(bnd_eid_w))", "R1 each bound-talker entry keeps"),
    # the table read is the arrival interface's: at one interface an index with
    # no interface behind it shows it, at two the other interface's table does
    *_both("rx-bound-table-of-interface-0", "KL_mbx_rx.sv",
           "assign {frame_has_table_w, table_if_w} = (int'(frame_if_r) < int'(MBX_N_IF_C)) ? {1'b1, frame_if_r} : '0;",
           "assign {frame_has_table_w, table_if_w} = {1'b1, MBX_IF_W_C'(0)};",
           "Q13 on another interface, or an index with no interface, it reaches no ring"),
    *_both("rx-bound-enable-of-interface-0", "KL_mbx_rx.sv",
           "bound_en_r[int'(table_if_w) * int'(BOUND_PER_IF_C) + e]",
           "bound_en_r[e]",
           "Q13 a talker bound on interface i passes on interface i", 2),
    *_both("top-bound-write-ignores-interface", "KL_mbx.sv",
           "    bnd_if_w    = MBX_IF_W_C'(rel >> $clog2(MBX_BND_STRIDE_C));", "    bnd_if_w    = '0;",
           "Q13 a talker bound on interface i passes on interface i", 2),
    *_both("rx-bound-taps-of-interface-0", "KL_mbx_rx.sv",
           "entry_byte_equal_w[e] = rx_data_i == entry_byte_w[int'(table_if_w) * int'(BOUND_PER_IF_C) + e];",
           "entry_byte_equal_w[e]   = rx_data_i == entry_byte_w[e];",
           "Q13 a talker bound on interface i passes on interface i", 2),
    *_both("rx-bound-copy-into-interface-0", "KL_mbx_rx.sv",
           "copy_shift_w[k] = copy_step_w && int'(copy_entry_r) == k;",
           "copy_shift_w[k] = copy_step_w && int'(copy_entry_r) % int'(BOUND_PER_IF_C) == k;",
           "Q13 a talker bound on interface i passes on interface i", 2),
    # round 3: each identity byte against the same byte of every entry, as it
    # arrives: a wrong tap, the copier's bytes in the wrong lanes, a byte left out
    *_both("rx-bound-byte-index-off-by-one", "KL_mbx_rx.sv",
           "assign entry_byte_w[k] = identity_bytes_r[identity_idx_w];",
           "assign entry_byte_w[k] = identity_bytes_r[identity_idx_w + 3'd1];",
           "Q12 an ENTITY_AVAILABLE of a bound talker reaches the adp ring"),
    *_both("rx-bound-copy-lanes-reversed", "KL_mbx_rx.sv",
           "eid_word_w[8 * int'(copy_byte_r[1:0]) +: 8]",
           "eid_word_w[8 * (3 - int'(copy_byte_r[1:0])) +: 8]",
           "Q12 an ENTITY_AVAILABLE of a bound talker reaches the adp ring"),
    *_both("rx-bound-last-byte-uncompared", "KL_mbx_rx.sv",
           "(32'(frame_bytes_r) - BOUND_OFFSET_C < 32'd8)",
           "(32'(frame_bytes_r) - BOUND_OFFSET_C < 32'd7)",
           "Q15 an entity_id differing from the entry in one identity byte is refused"),
    # the match flag is the frame's own: never armed again, or the last
    # frame's carried into the first byte of the next
    *_both("rx-bound-flag-never-rearmed", "KL_mbx_rx.sv",
           "(frame_bytes_r == 11'(BOUND_OFFSET_C) || entry_match_r[e])",
           "entry_match_r[e]",
           "Q14 the bound talker's right after it passes"),
    *_both("rx-bound-flag-carried-into-the-next-frame", "KL_mbx_rx.sv",
           "entry_match_r[e] <= entry_live_w[e] && entry_byte_equal_w[e]\n"
           "                                                   && (frame_bytes_r == 11'(BOUND_OFFSET_C) ||"
           " entry_match_r[e]);",
           "entry_match_r[e] <= entry_live_w[e] && (entry_byte_equal_w[e] || (frame_bytes_r == 11'(BOUND_OFFSET_C)"
           " && entry_match_r[e])) && (frame_bytes_r == 11'(BOUND_OFFSET_C) || entry_match_r[e]);",
           "Q14 right after that, one differing from it in the first identity byte only"),
    # an entry takes part from the first identity byte to the verdict only
    # while BOUND_EN is set and no copy of it is owed
    *_both("rx-bound-liveness-at-the-verdict-only", "KL_mbx_rx.sv",
           "else entry_match_r[e] <= entry_match_r[e] && entry_live_w[e];",
           "else entry_match_r[e] <= entry_match_r[e];",
           "Q18 one stalled while BOUND_EN is cleared and set again"),
    *_both("rx-bound-live-while-owed", "KL_mbx_rx.sv",
           " && !copy_owed_r[int'(table_if_w) * int'(BOUND_PER_IF_C) + e];",
           ";",
           "Q19 one stalled while BOUND_EN is set again alone"),
    # round 4 (R530-2-F1): the verdict reads the table of the interface the frame
    # arrived on, not the one presented with the next frame, at one interface
    # and at two; and the owed copy gates each interface's own entries
    *_both("rx-bound-verdict-of-the-presented-interface", "KL_mbx_rx.sv",
           "assign {frame_has_table_w, table_if_w} = (int'(frame_if_r) < int'(MBX_N_IF_C)) ? {1'b1, frame_if_r} : '0;",
           "assign {frame_has_table_w, table_if_w} = (int'(rx_if_i) < int'(MBX_N_IF_C)) ? {1'b1, rx_if_i} : '0;",
           "Q22 a bound talker's ENTITY_AVAILABLE with the next frame, on another index, right behind it passes alone"),
    *_both("rx-bound-verdict-of-the-presented-interface-if2", "KL_mbx_rx.sv",
           "assign {frame_has_table_w, table_if_w} = (int'(frame_if_r) < int'(MBX_N_IF_C)) ? {1'b1, frame_if_r} : '0;",
           "assign {frame_has_table_w, table_if_w} = (int'(rx_if_i) < int'(MBX_N_IF_C)) ? {1'b1, rx_if_i} : '0;",
           "Q22 a bound talker's ENTITY_AVAILABLE with the next frame, on another index, right behind it passes alone",
           2),
    *_both("rx-bound-live-reads-interface-0-owed", "KL_mbx_rx.sv",
           " && !copy_owed_r[int'(table_if_w) * int'(BOUND_PER_IF_C) + e];",
           " && !copy_owed_r[e];",
           "Q23 on each interface past the first, one stalled while BOUND_EN is set again alone", 2),
    # the copier: owed by BOUND_EN set and by a word written while it is, giving
    # way to the host's reads, starting over on a rewrite, reaching every entry
    *_both("rx-bound-copy-not-owed-on-enable", "KL_mbx_rx.sv",
           "(host_reg_is_eid_w ? bound_en_r[host_entry_w] : bnd_wdata_i[MBX_BOUND_EN_EN_LSB_C])",
           "(host_reg_is_eid_w && bound_en_r[host_entry_w])",
           "Q12 an ENTITY_AVAILABLE of a bound talker reaches the adp ring"),
    *_both("rx-bound-copy-not-owed-on-rewrite", "KL_mbx_rx.sv",
           "(host_reg_is_eid_w ? bound_en_r[host_entry_w] : bnd_wdata_i[MBX_BOUND_EN_EN_LSB_C])",
           "(!host_reg_is_eid_w && bnd_wdata_i[MBX_BOUND_EN_EN_LSB_C])",
           "Q16 the new talker passes"),
    *_both("rx-bound-copy-ignores-the-host", "KL_mbx_rx.sv",
           "assign copy_step_w = copy_busy_r && !bnd_req_i && !host_read_r;",
           "assign copy_step_w = copy_busy_r;",
           "Q20 the entry copied meanwhile passes its talker"),
    *_both("rx-bound-copy-not-restarted", "KL_mbx_rx.sv",
           "        if (copy_busy_r && host_entry_w == copy_entry_r) copy_byte_r <= '0;\n",
           "",
           "Q21 BOUND_EID_LO rewritten at each of 32 clocks"),
    *_both("rx-bound-scan-skips-the-last-entry", "KL_mbx_rx.sv",
           "(32'(copy_entry_r) == BOUND_ENTRIES_C - 1)",
           "(32'(copy_entry_r) == BOUND_ENTRIES_C - 2)",
           "Q12 the last entry passes its talker"),
    # distributed RAM keeps its contents through a reset: a word not written
    # since reads 0 and is copied as 0
    *_both("rx-bound-unwritten-word-copied-raw", "KL_mbx_rx.sv",
           "copy_data_w = eid_word_written_w ? eid_word_w[8 * int'(copy_byte_r[1:0]) +: 8] : 8'd0;",
           "copy_data_w = eid_word_w[8 * int'(copy_byte_r[1:0]) +: 8];",
           "Q17 it holds talker 0, whose ENTITY_AVAILABLE passes"),
    *_both("top-bound-unwritten-word-read-raw", "KL_mbx.sv", " && bnd_eid_vld_w;   // BOUND_EID_LO/BOUND_EID_HI",
           ";   // BOUND_EID_LO/BOUND_EID_HI",
           "Q17 after a reset every entry of every interface's table reads 0 again"),
    *_both("rx-bound-valid-kept-through-reset", "KL_mbx_rx.sv",
           "      eid_lo_written_r <= '0;\n",
           "",
           "Q17 after a reset every entry of every interface's table reads 0 again"),
)


#: ---- lane F-INT: the publication block (#665, comment 6088423771), one
#: defect per rule through both adapters (the model's twins are in
#: sw/firmware/ctrl/test/ctrl_mutants.py) ----
ARMS += (
    # the stream_id reaches the datapath only while SID_VALID is set, whole
    *_both("top-pub-sid-valid-held-high", "KL_mbx.sv",
           "pub_o[i].sid_valid[e] = MBX_BINDING_SID_VALID_WIDTH_C'(mbx_field_f(32'(pub_binding_r[i][e]), "
           "MBX_BINDING_SID_VALID_LSB_C, MBX_BINDING_SID_VALID_WIDTH_C));",
           "pub_o[i].sid_valid[e] = 1'b1;",
           "P3 with SID_VALID clear the datapath reads the stream_id as 0"),
    *_both("top-pub-sid-halves-swapped", "KL_mbx.sv",
           "= {pub_sid_hi_r[i][e], pub_sid_lo_r[i][e]};", "= {pub_sid_lo_r[i][e], pub_sid_hi_r[i][e]};",
           "P3 with SID_VALID set the datapath reads SID_HI:SID_LO"),
    # every field on its own output
    *_both("top-pub-priority-from-vid", "KL_mbx.sv",
           "(mbx_field_f(32'(pub_sr_domain_r[i]), MBX_SR_DOMAIN_PRIORITY_LSB_C, MBX_SR_DOMAIN_PRIORITY_WIDTH_C));",
           "(mbx_field_f(32'(pub_sr_domain_r[i]), MBX_SR_DOMAIN_VID_LSB_C, MBX_SR_DOMAIN_PRIORITY_WIDTH_C));",
           "P2 every field reaches the datapath on its own output"),
    *_both("top-pub-bound-from-sid-valid", "KL_mbx.sv",
           "pub_o[i].bound[e] = MBX_BINDING_BOUND_WIDTH_C'(mbx_field_f(32'(pub_binding_r[i][e]), "
           "MBX_BINDING_BOUND_LSB_C,",
           "pub_o[i].bound[e] = MBX_BINDING_BOUND_WIDTH_C'(mbx_field_f(32'(pub_binding_r[i][e]), "
           "MBX_BINDING_SID_VALID_LSB_C,",
           "P3 and BOUND alone is on its output"),
    # each register keeps its own fields, at its own sink
    *_both("top-pub-domain-unmasked", "KL_mbx.sv", "pub_sr_domain_r[pub_if_w] <= 25'(host_wdata_i & (",
           "pub_sr_domain_r[pub_if_w] <= 25'(host_wdata_i | 32'd0 & (",
           "P1 DA_GATE keeps OPEN, LICENCE ACTIVE"),
    *_both("top-pub-sink-index-dropped", "KL_mbx.sv", "pub_binding_r[pub_if_w][pub_k_w] <= 3'(",
           "pub_binding_r[pub_if_w][0] <= 3'(",
           "P1 each interface's registers and each sink's entry read back what was written"),
    # nothing outside the registers takes a write: a hole aliasing a
    # register, and (two interfaces) an index past the build aliasing one
    *_both("top-pub-hole-aliases-a-register", "KL_mbx.sv",
           ": pub_src_w ? (in_srcs & AW2_C'(MBX_PUB_SRC_STRIDE_C - 1)) : in_if;",
           ": pub_src_w ? (in_srcs & AW2_C'(MBX_PUB_SRC_STRIDE_C - 1)) : (in_if & AW2_C'(32'hF));",
           "P4 and none of those writes moved a register or an output"),
    # the read side's decode (#870) aliasing the same hole: a read of it answers the register
    *_both("top-pub-read-hole-aliases-a-register", "KL_mbx.sv",
           ": rd_pub_src_w ? (in_if & AW2_C'(MBX_PUB_SRC_STRIDE_C - 1)) : in_if;",
           ": rd_pub_src_w ? (in_if & AW2_C'(MBX_PUB_SRC_STRIDE_C - 1)) : (in_if & AW2_C'(32'hF));",
           "P4 every hole of every interface block"),
    *_both("top-pub-interface-unchecked", "KL_mbx.sv",
           " && (rel >> $clog2(MBX_PUB_STRIDE_C)) < AW2_C'(MBX_N_IF_C)", "",
           "P4 and none of those writes moved a register or an output", 2),
    # the read side's decode (#870) with the same check left out: a read aliases an interface the build has
    *_both("top-pub-read-interface-unchecked", "KL_mbx.sv", *_absent_interface("pub"),
           "P4 every hole of every interface block, and every word of an interface the build does not have", 2),
    *_both("top-pub-partial-strobe-accepted", "KL_mbx.sv", "end else if (wr_w && pub_at_w) begin",
           "end else if (host_req_i && host_we_i && pub_at_w) begin",
           "P4 a write with a partial strobe leaves the register and the output"),
    # a reset clears the whole block
    *_both("top-pub-licence-kept-through-reset", "KL_mbx.sv", "        pub_licence_r[i] <= '0;\n", "",
           "P5 a reset clears every publication register and every output"),
    # round 3 (#665, comment 6092086337): each sink's started level and each
    # source's Talker declaration, on their own outputs, stored and reset
    *_both("top-pub-started-from-bound", "KL_mbx.sv",
           "pub_o[i].started[e] = MBX_BINDING_STARTED_WIDTH_C'(mbx_field_f(32'(pub_binding_r[i][e]), "
           "MBX_BINDING_STARTED_LSB_C,",
           "pub_o[i].started[e] = MBX_BINDING_STARTED_WIDTH_C'(mbx_field_f(32'(pub_binding_r[i][e]), "
           "MBX_BINDING_BOUND_LSB_C,",
           "P2 every field reaches the datapath on its own output"),
    *_both("top-pub-started-not-stored", "KL_mbx.sv",
           " | mbx_place_f(32'hFFFF_FFFF, MBX_BINDING_STARTED_LSB_C, MBX_BINDING_STARTED_WIDTH_C)));", "));",
           "P1 DA_GATE keeps OPEN, LICENCE ACTIVE"),
    *_both("top-pub-declarations-from-licence", "KL_mbx.sv",
           "MBX_TALKER_DECL_DECLARED_WIDTH_C'(mbx_field_f(32'(pub_talker_decl_r[i]), MBX_TALKER_DECL_DECLARED_LSB_C,",
           "MBX_TALKER_DECL_DECLARED_WIDTH_C'(mbx_field_f(32'(pub_licence_r[i]), MBX_TALKER_DECL_DECLARED_LSB_C,",
           "P2 every field reaches the datapath on its own output"),
    *_both("top-pub-declarations-kept-through-reset", "KL_mbx.sv", "        pub_talker_decl_r[i] <= '0;\n", "",
           "P5 a reset clears every publication register and every output"),
    # #799 (contract 2.4): each source's current stream_id, stored at its own
    # entry, decoded only inside the source entries, on its own output, reset
    *_both("top-pub-src-index-dropped", "KL_mbx.sv", "pub_src_sid_lo_r[pub_if_w][pub_s_w] <= 32'(",
           "pub_src_sid_lo_r[pub_if_w][0] <= 32'(",
           "P1 each source's entry reads back the stream_id written to it"),
    *_both("top-pub-src-base-ignored", "KL_mbx.sv",
           "pub_src_w  = !pub_sink_w && in_if >= AW2_C'(MBX_PUB_SRC_BASE_C);", "pub_src_w  = !pub_sink_w;",
           "P1 DA_GATE keeps OPEN, LICENCE ACTIVE"),
    *_both("top-pub-src-sid-halves-swapped", "KL_mbx.sv",
           "= {pub_src_sid_hi_r[i][e], pub_src_sid_lo_r[i][e]};", "= {pub_src_sid_lo_r[i][e], pub_src_sid_hi_r[i][e]};",
           "P2 each source's SRC_SID_HI:SRC_SID_LO reaches the datapath on pub_src_sid_o"),
    *_both("top-pub-src-sid-kept-through-reset", "KL_mbx.sv", "          pub_src_sid_hi_r[i][s] <= '0;\n", "",
           "P5 a reset clears every publication register and every output"),
)


#: ---- contract 2.3: the face block (#665), one defect per rule through both
#: adapters (the model's twins are in sw/firmware/ctrl/test/ctrl_mutants.py) ----
ARMS += (
    # a field on the wrong port
    *_both("top-face-identify-from-cur-config", "KL_mbx.sv",
           "(mbx_field_f(32'(face_f_entity_r[i]), MBX_F_ENTITY_IDENTIFY_LSB_C, MBX_F_ENTITY_IDENTIFY_WIDTH_C));",
           "(mbx_field_f(32'(face_f_entity_r[i]), MBX_F_ENTITY_CUR_CONFIG_LSB_C, MBX_F_ENTITY_IDENTIFY_WIDTH_C));",
           "F2 every setting, entry and request field reaches the datapath on its own port"),
    *_both("top-face-fmt-out-high-from-low", "KL_mbx.sv",
           "face_o[i].fmt_out[e] = {face_f_fmt_out_hi_r[i][e],", "face_o[i].fmt_out[e] = {face_f_fmt_out_lo_r[i][e],",
           "F2 each setting field, each request field and each source's and sink's value moves its own port only"),
    # a window answering early: the answer's data and tag taken without its pulse
    *_both("top-face-window-answers-without-its-pulse", "KL_mbx.sv",
           "if (ctr_ans_i[i].ans_p && ctr_ans_i[i].tag == ctr_tag_r[i])", "if (ctr_ans_i[i].tag == ctr_tag_r[i])",
           "T1 CTR answer data and tag without the pulse close nothing"),
    # an answer under another tag taken
    *_both("top-face-window-tag-ignored", "KL_mbx.sv",
           "if (gsi_ans_i[i].ans_p && gsi_ans_i[i].tag == gsi_tag_r[i])", "if (gsi_ans_i[i].ans_p)",
           "F4 GSI an answer under another tag is discarded"),
    # the wait bound one clock long
    *_both("top-face-wait-bound-one-long", "KL_mbx.sv", "+ 32'd1 >= MBX_WIN_AMAP_WAIT_CYCLES_C) begin",
           "+ 32'd1 >= MBX_WIN_AMAP_WAIT_CYCLES_C + 32'd1) begin",
           "T0 AMAP an unanswered request holds for exactly its wait bound"),
    # a held value moved: a setting written while the commit waits
    *_both("top-face-commit-not-held", "KL_mbx.sv", "if (wr_w && fw_busy_r[face_if_w] && (", "if (wr_w && 1'b0 && (",
           "F3 every setting and entry write, and a second commit, is refused while BUSY"),
    # an index past the build aliasing an interface it has (two interfaces)
    *_both("top-face-interface-unchecked", "KL_mbx.sv",
           " && (rel >> $clog2(MBX_FACE_STRIDE_C)) < AW2_C'(MBX_N_IF_C)", "",
           "F7 and none of those writes, nor one to a status or an answer, moved a register or a port", 2),
    # the read side's decode (#870) with the same check left out
    *_both("top-face-read-interface-unchecked", "KL_mbx.sv", *_absent_interface("face"),
           "F7 every hole of every face block, and every word of an interface the build lacks, reads 0", 2),
    # a reset that leaves a commit waiting
    *_both("top-face-commit-kept-through-reset", "KL_mbx.sv", "    if (!rst_n) fw_busy_r <= '0;",
           "    if (1'b0) fw_busy_r <= '0;", "F10 a reset clears every face register, port, open request and commit"),
    # a dropped event: an AVB_INFO change, a counter change
    *_both("evt-face-avb-change-dropped", "KL_mbx_evt.sv",
           "        else if (avb_chg_p_i[i] && avb_cnt_r[i] != 16'hFFFF) avb_cnt_r[i] <= avb_cnt_r[i] + 16'd1;\n", "",
           "F8 one face event posts its record"),
    *_both("evt-face-counter-change-dropped", "KL_mbx_evt.sv", "      if (ctr_chg_p_i[i])\n", "      if (1'b0)\n",
           "F9 a counter change posts COUNTERS_CHANGED with its descriptor"),
    # a coalesced event that loses state: the map writes counted once, a
    # descriptor's change during its holdoff dropped
    *_both("evt-face-map-writes-not-coalesced", "KL_mbx_evt.sv",
           "amap_cnt_r[i] <= amap_cnt_r[i] + 16'd1;", "amap_cnt_r[i] <= 16'd1;",
           "F8 each carrying every pulse it coalesced"),
    *_both("evt-face-holdoff-drops-the-change", "KL_mbx_evt.sv", "      if (ctr_chg_p_i[i])\n",
           "      if (ctr_chg_p_i[i] && (ctr_seen_r[i] & ctr_bit_f(ctr_chg_type_i[16*i +: 16], "
           "ctr_chg_index_i[16*i +: 16])) == '0)\n",
           "F9 the next epoch posts the descriptor that changed meanwhile"),
)

#: ---- #870: the timing cuts of the register read and of the receive ring
#: write, each undone or misplaced one way, through both adapters where the
#: adapter's own timing decides what the core sees ----
ARMS += (
    # the read multiplexer decodes the bus again in its answer cycle: only the
    # bench's noise outside a request (tb_mbx_top) tells it from the registered offset
    *_both("top-read-mux-on-the-bus", "KL_mbx.sv", "assign rd_off_w = rd_off_r;", "assign rd_off_w = off_w;",
           "R0 ID"),
    # a register read acknowledged in a ring read's cycle, before its value
    Arm("top-register-read-answered-early", "KL_mbx.sv", "ack_r       <= (host_req_i && !reg_rd_w) || rd_q_r;",
        "ack_r       <= host_req_i;", 0, "R0 ID"),
    # #1321: the answer without one of its groups, and a group that keeps its last word when a face entry is read
    *_both("top-read-group-left-out-of-the-answer", "KL_mbx.sv", " | rd_group_r[3];", ";",
           "F1 each reads back what was written to it, and only that"),
    *_both("top-read-group-keeps-its-last-word", "KL_mbx.sv", "if (rd_q_r) rd_group_r <= rd_group_w;",
           "if (rd_q_r) begin rd_group_r <= rd_group_w;"
           " if (rd_group_w[3] != '0) rd_group_r[1] <= rd_group_r[1]; end",
           "F1 each setting, request and entry register keeps its own fields only"),
    # GM_HI's snapshot taken at the request, a cycle before GM_LO's word
    *_both("top-gm-snapshot-at-the-request", "KL_mbx.sv",
           "if (rd_q_r && rd_off_w == AW2_C'(MBX_IF_BASE_C + i * MBX_IF_STRIDE_C + MBX_IF_REG_GM_LO_C)) begin",
           "if (rd_w && off_w == AW2_C'(MBX_IF_BASE_C + i * MBX_IF_STRIDE_C + MBX_IF_REG_GM_LO_C)) begin",
           "G1 GM_LO and GM_HI read one identity"),
    # the copier stepping in the cycle the host's registered read holds the read-back memory
    *_both("rx-bound-copy-ignores-the-host-read", "KL_mbx_rx.sv",
           "assign copy_step_w = copy_busy_r && !bnd_req_i && !host_read_r;",
           "assign copy_step_w = copy_busy_r && !bnd_req_i;",
           "Q20 the entry copied meanwhile passes its talker"),
    # the read-back memory read at the request, a cycle before the read multiplexer samples it
    Arm("rx-bound-read-back-at-the-request", "KL_mbx_rx.sv",
        "assign eid_read_addr_w  = host_read_r ? EID_ADDR_W_C'(2 * int'(host_read_entry_r) + int'(host_read_was_hi_r))",
        "assign eid_read_addr_w  = bnd_req_i ? eid_write_addr_w",
        0, "R1 each bound-talker entry keeps BOUND_EID's every bit"),
    # the head published at the commit, a cycle before its last header word reaches the ring
    *_both("rx-head-published-one-cycle-early", "KL_mbx_rx.sv",
           "rx_head_words_o[16*c +: 16] = head_published_r[c];",
           "rx_head_words_o[16*c +: 16] = head_r[c];",
           "U0 no receive ring word is written under the head the core sees"),
)


#: ---- #870, the next cut: the ring write port's address and word, the
#: registered receive verdict and the AND-OR read multiplexer, each undone or
#: broken (the read multiplexer turned back into a priority chain reads the
#: same values while the selects are one-hot, so that arm is the generator's:
#: gen_mailbox.py --selftest) ----
ARMS += (
    # the port's address and word zeroed by the write decision again
    *_both("rx-ring-port-zeroed-by-the-decision", "KL_mbx_rx.sv",
           "      wr_addr_o <= ring_addr_w;\n"
           "      wr_data_o <= ring_data_w;\n",
           "      wr_addr_o <= ring_we_w ? ring_addr_w : '0;\n"
           "      wr_data_o <= ring_we_w ? ring_data_w : '0;\n",
           "W0 every word the ring does not take reaches the write port at its slot, unwritten"),
    # the verdict acting in the cycle it is taken, unregistered: VRD_S skipped
    *_both("rx-verdict-acts-unregistered", "KL_mbx_rx.sv",
           "  assign verdict_acts_w    = (st_r == VRD_S);\n"
           "  assign count_rx_drop_w   = verdict_acts_w && verdict_drop_r;\n"
           "  assign count_rate_drop_w = verdict_acts_w && verdict_rate_drop_r;\n"
           "  assign store_w           = verdict_acts_w && verdict_store_r;\n"
           "  assign count_mismatch_w  = verdict_acts_w && verdict_mismatch_r;\n",
           "  assign verdict_acts_w    = take_verdict_w;\n"
           "  assign count_rx_drop_w   = verdict_acts_w && to_open_channel_r && rule_pass_w && does_not_fit_w;\n"
           "  assign count_rate_drop_w = verdict_acts_w && to_open_channel_r && rule_pass_w && !does_not_fit_w &&"
           " (tokens_r[channel_r] == 8'd0) && held_r[channel_r];\n"
           "  assign store_w           = verdict_acts_w && to_open_channel_r && rule_pass_w && !does_not_fit_w &&"
           " ((tokens_r[channel_r] != 8'd0) || !held_r[channel_r]);\n"
           "  assign count_mismatch_w  = verdict_acts_w && unmatched_control_r;\n",
           "V1 the next frame's first byte is taken 6 clocks after a committed frame's last byte"),
    # two selects set at one offset: a register's select set at another's too,
    # and a publication register's at the face block's first word
    Arm("top-read-select-overlaps-another", "KL_mbx.sv", "rd_hit_w[1] = rd_off_w == AW2_C'(MBX_REG_CAPS_C);",
        "rd_hit_w[1] = rd_off_w == AW2_C'(MBX_REG_CAPS_C) || rd_off_w == AW2_C'(MBX_REG_ID_C);", 0,
        "S0 no word of the host window sets two selects of the read multiplexer"),
    Arm("top-read-window-overlaps-another", "KL_mbx.sv",
        "rd_pub_reg_w == AW2_C'(MBX_PUB_REG_DA_GATE_C);   // DA_GATE",
        "rd_pub_reg_w == AW2_C'(MBX_PUB_REG_DA_GATE_C) || rd_off_w == AW2_C'(MBX_FACE_BASE_C);   // DA_GATE", 1,
        "S0 no word of the host window sets two selects of the read multiplexer"),
)


#: ---- #917 (#665 ruling item 2): a frame its channel's bucket has
#: no token for is held past RX_HEAD and committed at the next refill, not
#: dropped; only a frame behind a held one is refused (the model's twin is
#: model-drop-instead-of-hold in sw/firmware/ctrl/test/ctrl_mutants.py) ----
ARMS += (
    # the empty bucket's frame dropped, as before #917
    Arm("rx-drop-instead-of-hold", "KL_mbx_rx.sv",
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
    Arm("rx-hold-behind-a-held-frame", "KL_mbx_rx.sv",
        "!does_not_fit_w\n"
        "                             && (tokens_r[channel_r] == 8'd0) && held_r[channel_r];",
        "!does_not_fit_w && 1'b0;",
        0, "B1 the third, behind the held second, is dropped and counted in RATE_DROP"),
    # the held record's commit leaves RX_HEAD where it was: it is never delivered
    Arm("rx-held-record-never-committed", "KL_mbx_rx.sv",
        "        end else if (commit_held_w[c]) begin\n"
        "          head_r[c] <= write_head_r[c];\n",
        "        end else if (commit_held_w[c]) begin\n"
        "          head_r[c] <= head_r[c];\n",
        0, "T0 and RX_HEAD then covers the held record"),
    # the next frame based at RX_HEAD, not at the write head: its speculative
    # words land on the held record's
    Arm("rx-next-frame-over-the-held-record", "KL_mbx_rx.sv",
        "assign drain_slot_w = write_head_r[channel_r] + 16'd2",
        "assign drain_slot_w = head_r[channel_r] + 16'd2",
        0, "B1 the records are the first and the second, byte for byte, in order"),
    # the free space read from RX_HEAD only: a tail inside the held record frees space
    Arm("rx-tail-inside-the-held-record-frees-space", "KL_mbx_rx.sv",
        "(stored_words_w > ring_words_w || unread_words_w > ring_words_w)",
        "(stored_words_w > ring_words_w)",
        0, "B4 a tail ahead of RX_HEAD, inside the held record, leaves no free word"),
    # the free space from RX_HEAD, not the write head: the frame behind a held one fits
    # where the held record is and writes over the oldest unread record
    *_both("rx-space-from-the-committed-head", "KL_mbx_rx.sv",
           "    stored_words_w = write_head_r[channel_r] - tail_w;",
           "    stored_words_w = head_r[channel_r] - tail_w;",
           "B7 with the ring holding room for one record, the held one takes it: the next frame counts in RX_DROP"),
    # a frame the filter refuses behind a held one counted as a rate drop
    Arm("rx-refused-behind-held-counted", "KL_mbx_rx.sv",
        "verdict_rate_drop_r <= to_open_channel_r && rule_pass_w && !does_not_fit_w",
        "verdict_rate_drop_r <= to_open_channel_r && !does_not_fit_w",
        0, "B8 a frame the filter refuses behind a held one counts nowhere"),
    # the held record's commit waits for an open channel: one held at a close is never committed
    Arm("rx-release-gated-on-open", "KL_mbx_rx.sv",
        "      commit_held_w[c] = refill_w[c] && held_r[c];",
        "      commit_held_w[c]    = refill_w[c] && held_r[c] && open_i[c];",
        0, "B9 a frame held when its channel closes is still committed at the next refill"),
    # a refill in the header-write clock not seen: the frame held beside the token it brings
    *_both("rx-refill-in-the-header-clock-missed", "KL_mbx_rx.sv",
           "assign token_now_w       = (tokens_r[channel_r] != 8'd0) || refill_w[channel_r];",
           "assign token_now_w       = (tokens_r[channel_r] != 8'd0);",
           "B5 a refill in the clock of its second commits the frame then"),
)

#: The event's choice one cycle before its record, and the transmit occupancy one cycle before its check (#1417).
ARMS += (
    Arm("evt-record-names-the-interface-of-now", "KL_mbx_evt.sv", "(32'(src_if_r) << MBX_EVREC_W0_IF_LSB_C)",
        "(32'(src_if_w) << MBX_EVREC_W0_IF_LSB_C)", 0,
        "J3 a change on interface 0 that is seen in the posting clock of interface 1 goes second", 2),
    Arm("evt-record-names-the-slot-of-now", "KL_mbx_evt.sv", "(32'(src_slot_r) << MBX_EV_TIMER_W1_SLOT_LSB_C)",
        "(32'(src_slot_w) << MBX_EV_TIMER_W1_SLOT_LSB_C)", 0,
        "J3 a slot that expires in the posting clock of another goes second"),
    Arm("evt-link-level-of-now", "KL_mbx_evt.sv", "32'(!posted_up_r[src_if_r])", "32'(link_up_i[src_if_r])", 0,
        "J1 a link that is up for clock 40 only posts both changes"),
    Arm("evt-count-lost-in-the-choice", "KL_mbx_evt.sv", "else if (avb_chg_p_i[i] && avb_cnt_r[i] != 16'hFFFF)",
        "else if (avb_chg_p_i[i] && avb_cnt_r[i] != 16'hFFFF && (chosen_r || src_w != SRC_AVB_S))", 0,
        "J2 a second pulse in the choice clock counts in the record"),
    Arm("evt-count-lost-in-the-post", "KL_mbx_evt.sv", "avb_cnt_r[i] <= 16'(avb_chg_p_i[i]);", "avb_cnt_r[i] <= '0;", 0,
        "J2 a second pulse in the posting clock counts in the next record"),
    Arm("evt-room-of-the-tail-before", "KL_mbx_evt.sv", "chosen_r && !gone_w && tail_r == evt_tail_words_i;",
        "chosen_r && !gone_w;", 0, "J7 an EVT_TAIL out of range up to the posting clock"),
    Arm("evt-room-of-the-head-before", "KL_mbx_evt.sv", "&& !busy_r && !start_w;",
        "&& (!busy_r || k_r == 2'd3) && !start_w;", 0, "J7 four free words: one record two clocks later"),
    Arm("evt-posts-a-choice-twice", "KL_mbx_evt.sv", "&& !busy_r && !start_w;", "&& !busy_r;", 0,
        "J0 an AVB_INFO change in clock 40"),
    Arm("evt-cancelled-timer-posts", "KL_mbx_evt.sv", "(src_r == SRC_TIMER_S && !pend_r[src_slot_r]) || ", "", 0,
        "J4 a cancel up to the choice clock takes the record back"),
    Arm("evt-rearmed-timer-posts-the-new-tag", "KL_mbx_evt.sv", "!pend_r[src_slot_r]",
        "!pend_r[src_slot_r] && !armed_r[src_slot_r]", 0, "J4 a second arm up to the choice clock takes the record back"),
    Arm("evt-tick-posts-after-its-end", "KL_mbx_evt.sv", " || (src_r == SRC_TICK_S && tick_cnt_r == 16'd0)", "", 0,
        "J5 the tick switched off up to the choice clock posts nothing"),
    Arm("evt-epoch-end-forgets-the-post", "KL_mbx_evt.sv", "ctr_seen_n_w[i][src_bit_r] = 1'b1;",
        "ctr_seen_n_w[i][src_bit_r] = !ctr_roll_w;", 0, "J6 an epoch that ends 0 clocks from the post"),
    Arm("evt-choice-kept-through-reset", "KL_mbx_evt.sv", "      chosen_r   <= 1'b0;\n", "", 0,
        "J8 the next record is the first of a new ring, with its own count"),
    Arm("tx-occupancy-of-another-channel", "KL_mbx_tx.sv", "occ_r <= tx_head_words_i[16*ch_r +: 16] - tail_r[ch_r];",
        "occ_r <= tx_head_words_i[16*scan_c_r +: 16] - tail_r[scan_c_r];", 0, "X4 a record's first byte comes"),
)

#: Registers written and read as close together as an adapter allows, and across a reset (#1321).
ARMS += tuple(Arm(*row) for row in access_defects.ROWS)

#: One defect per leaf and one in the skeleton, one in the filter's tuple, one
#: in the publication block, one in the face block, one per timing cut (#870)
#: the held record's (#917), the merge's MRP first (#1109), and the
#: registered choice and occupancy (#1417): the arms the suite's default target runs.
QUICK = ("rx-lanes-big-endian", "tx-refusal-no-flush", "evt-tick-count-lost", "top-partial-strobe-accepted",
         "rx-dst-ignored", "top-pub-sid-valid-held-high", "top-face-identify-from-cur-config",
         "top-read-mux-on-the-bus", "rx-head-published-one-cycle-early", "rx-ring-port-zeroed-by-the-decision",
         "rx-verdict-acts-unregistered", "top-read-select-overlaps-another", "rx-drop-instead-of-hold",
         "tx-commit-order-only", "evt-count-lost-in-the-choice", "tx-occupancy-of-another-channel")


def recipe() -> list[str]:
    """The Makefile's verilator command, one word per line."""
    res = subprocess.run(["make", "-s", "--no-print-directory", "print-vflags"], cwd=HERE, capture_output=True,
                         text=True, check=True)
    return [w for w in res.stdout.splitlines() if w]


def variant(copy: Path, ifs: int) -> None:
    """The contract's `ifs`-interface package, skeleton and header, written by
    the generator over the copy's (never the tree's)."""
    res = subprocess.run([sys.executable, "-B", str(GEN), "--variant-interfaces", str(ifs), "--out", str(copy)],
                         capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise ValueError(f"the {ifs}-interface variant was refused: {res.stdout}{res.stderr}")


def build_and_run(rtl_dir: Path, work: Path, host: int, ifs: int = 1, bench: Path = HERE) -> tuple[int, str]:
    """Build the suite against rtl_dir through one adapter and run it; a
    variant's C++ side includes the variant's header, which rtl_dir holds.
    `bench` holds sim_main.cpp and its headers, or a planted copy of them."""
    work.mkdir(parents=True, exist_ok=True)
    argv = recipe()
    if ifs != 1:
        include = f"-I{CONTRACT_INC}"
        if not any(include in w for w in argv):
            raise ValueError(f"the Makefile's recipe names no {include} to replace with the variant's header")
        argv = [w.replace(include, f"-I{rtl_dir}") for w in argv]
    argv += [f"-GHOST_P={host}", "--Mdir", str(work / "obj"), "-j", "4", "-CFLAGS", f"-I{HERE}",
             *[str(rtl_dir / f) for f in RTL_FILES], *CHI_FILES, "tb_mbx_top.sv", str(bench / "sim_main.cpp"),
             "-o", "Vmbx"]
    built = subprocess.run(argv, cwd=HERE, capture_output=True, text=True, check=False)
    if built.returncode != 0:
        return 2, built.stdout + built.stderr
    ran = subprocess.run([str(work / "obj" / "Vmbx"), str(host)], capture_output=True, text=True, check=False)
    return ran.returncode, ran.stdout + ran.stderr


def unplaced(root: Path) -> list[str]:
    """Every arm whose text does not stand in its source exactly once, and every QUICK name without an arm."""
    found = [f"QUICK names no arm: {name}" for name in sorted(set(QUICK) - {arm.name for arm in ARMS})]
    for ifs in sorted({arm.ifs for arm in ARMS}):
        rtl = RTL
        if ifs != 1:
            rtl = root / f"placement-if{ifs}"
            shutil.copytree(RTL, rtl)
            variant(rtl, ifs)
        for arm in ARMS:
            source = arm.source if ifs == 1 else rtl / arm.path
            if arm.ifs == ifs and (count := source.read_text(encoding="utf-8").count(arm.old)) != 1:
                found.append(f"{arm.name}: its text stands {count} times in {arm.path}")
    return found


def plant(arm: Arm, root: Path) -> tuple[Path, Path]:
    """The directories of the RTL and of the bench to build, the arm's defect written into a copy of its own."""
    copy = root / arm.name / arm.source.parent.name
    if arm.source.parent == HERE:
        copy.mkdir(parents=True)
        for path in (HERE / "sim_main.cpp", *HERE.glob("*.hpp")):
            shutil.copy(path, copy)
        built = (RTL, copy)
    else:
        shutil.copytree(RTL, copy)
        if arm.ifs != 1:
            variant(copy, arm.ifs)
        built = (copy, HERE)
    target = copy / arm.path
    text = target.read_text(encoding="utf-8")
    if text.count(arm.old) != 1:
        raise ValueError(f"{arm.name}: fixture occurs {text.count(arm.old)} times in {arm.path}")
    target.write_text(text.replace(arm.old, arm.new), encoding="utf-8")
    return built


def run_arm(arm: Arm, root: Path) -> tuple[Arm, bool, str]:
    """One arm's verdict and its first failing line."""
    rtl, bench = plant(arm, root)
    rc, log = build_and_run(rtl, root / arm.name, arm.host, arm.ifs, bench)
    fails = [ln.strip() for ln in log.splitlines() if "[FAIL]" in ln]
    caught = rc == 1 and any(arm.needle in ln for ln in fails)
    detail = fails[0] if fails else (log.strip().splitlines() or ["no output"])[-1]
    return arm, caught, f"{len(fails)} check(s) failed; first: {detail}"


def main(argv: list[str] | None = None) -> int:
    """Controls first, then every arm."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--jobs", type=int, default=4, help="arms built and run at once")
    ap.add_argument("--keep", type=Path, help="keep the scratch builds here")
    ap.add_argument("--quick", action="store_true", help="QUICK arms only, no controls (the default make)")
    args = ap.parse_args(argv)
    arms = tuple(a for a in ARMS if a.name in QUICK) if args.quick else ARMS
    with mutant_stage.directory("mbx-mutants-") as tmp:
        root = args.keep.resolve() if args.keep else Path(tmp)
        bad = 0
        try:
            if lost := unplaced(root):
                print("\n".join(f"REFUSED: {line}" for line in lost))
                return 2
            for ifs in () if args.quick else sorted({1} | {a.ifs for a in arms}):
                rtl = RTL
                if ifs != 1:
                    rtl = root / f"control-if{ifs}" / "rtl"
                    shutil.copytree(RTL, rtl)
                    variant(rtl, ifs)
                for host in (0, 1):
                    rc, log = build_and_run(rtl, root / f"control-if{ifs}-{host}", host, ifs)
                    tally = [ln for ln in log.splitlines() if "checks:" in ln]
                    verdict = tally[-1] if tally else log[-200:]
                    print(f"[{'ok' if rc == 0 else 'FAIL'}] positive control, {ifs} interface(s), host {host}: "
                          f"{verdict}")
                    bad += rc != 0
        except ValueError as exc:
            print(f"REFUSED: {exc}")
            return 2
        try:
            with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
                results = list(pool.map(lambda a: run_arm(a, root), arms))
        except ValueError as exc:
            print(f"REFUSED: {exc}")
            return 2
        for arm, caught, detail in results:
            print(f"[{'ok' if caught else 'ESCAPED'}] {arm.name}: {detail}")
            bad += not caught
        print(f"mbx mutants: {sum(c for _a, c, _d in results)} of {len(arms)} caught")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
