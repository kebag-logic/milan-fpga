#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""split_mutants.py - the split leg's planted defects, each caught by the check it names (#665).

Each arm plants one defect into a copy of one source of the split placement's
control path (the datapath's split branch and the #839 transmit gate on its
control lane, KL_mbx_cdc, its window, KL_ctrl_split or the control lane's
frame FIFO), builds the split leg through its own recipe (make build-split
with the copy in place of the source: DP_SRC, CDC_SRC, CDCW_SRC, CTLS_SRC or
CTXF_SRC) into a directory of its own, and runs it. The arm is caught when the run
fails and prints FAIL beside the label of the check the arm names. A clean
build must pass first, so a bench that fails for another reason fails here.

    python3 split_mutants.py            # every arm
    python3 split_mutants.py --list
    python3 split_mutants.py --only NAME
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
import mutant_stage  # noqa: E402
sys.path.insert(0, str(HERE.parent / "adp_tx"))
import mutants as trunk  # noqa: E402  the frame FIFO's pause, as the trunk bench plants it
RTL = HERE.parents[2] / "hdl"
DP = RTL / "milan/milan_datapath.sv"
CMAPS = RTL / "milan/map/KL_chan_maps.sv"
CDC = RTL / "milan/mailbox/KL_mbx_cdc.sv"
CDCW = RTL / "milan/mailbox/KL_mbx_cdc_window.sv"
CTLS = RTL / "milan/KL_ctrl_split.sv"
CTXF = RTL / "milan/KL_ctl_tx_fifo.sv"
VAR = {DP: "DP_SRC", CMAPS: "CMAPS_SRC", CDC: "CDC_SRC", CDCW: "CDCW_SRC", CTLS: "CTLS_SRC", CTXF: "CTXF_SRC"}

#: (name, the source, its line as tracked, the planted line, the label of the check that must fail); a row
#: whose line is a tuple plants each of its anchors
ARMS = (
    ("a class-D consumer on a G tie-off", DP,
     "    assign pp_cd_acmp_declaring_w     = i_ctl_pub.da_gate[ACMP_SRC_C-1:0];",
     "    assign pp_cd_acmp_declaring_w     = '0;",
     "[PUB] DA_GATE.OPEN reaches the talker's declaration predicate"),
    ("the licence on its ACTIVE term alone", DP,
     "    assign pp_cd_srp_sr_admitted_w    = i_ctl_pub.licence[ACMP_SRC_C-1:0];",
     "    assign pp_cd_srp_sr_admitted_w    = '0;",
     "[PUB] ...and its admitted term"),
    ("the licence on the next source's ACTIVE term", DP,
     "    assign pp_cd_srp_active_w         = i_ctl_pub.licence[ACMP_SRC_C-1:0];",
     "    assign pp_cd_srp_active_w         = {i_ctl_pub.licence[ACMP_SRC_C-2:0], i_ctl_pub.licence[ACMP_SRC_C-1]};",
     "[POL] LICENCE bit s alone reaches ACTIVE as bit s alone"),
    ("the CRF source's licence term on source 0's gate", DP,
     "                           lwsrp_stream_gate[SRP_TALKERS_C-1];",
     "                           lwsrp_stream_gate[0];",
     "[POL] the CRF source's licence term reads the gate's top bit"),
    ("a stream_id taken without SID_VALID", DP,
     "          i_ctl_pub.sid_valid[k] ? i_ctl_pub.sid[k] : 64'd0;",
     "          i_ctl_pub.sid[k];",
     "[PUB] a stream_id without SID_VALID never reaches the listener"),
    ("a publication that never crosses again", CDC,
     "    else if (pub_send_r) pub_send_r <= ~pub_rcv_w;",
     "    else if (pub_send_r) pub_send_r <= 1'b1;",
     "[PUB] the stream_id reaches the listener once SID_VALID is set, within 60 mailbox cycles"),
    ("a setting taken before its commit", CDC,
     "    else if (fw_take_p_w) fw_r <= m_face_i;",
     "    else                  fw_r <= m_face_i;",
     "[FACE] a setting not committed does not reach the datapath"),
    ("a commit never acknowledged", CDC,
     "  cdc_pulse u_fw_ack (.src_clk(dp_clk_i), .src_rst_n(dp_rst_n), .src_pulse(fw_take_p_w),",
     "  cdc_pulse u_fw_ack (.src_clk(dp_clk_i), .src_rst_n(dp_rst_n), .src_pulse(1'b0),",
     "[FACE] the commit is acknowledged within MBX_FACE_ACK_CYCLES"),
    ("a setting on the wrong datapath port", DP,
     "    assign pp_aecp_clk_src_index_w = i_ctl_face.clk_src_index;",
     "    assign pp_aecp_clk_src_index_w = i_ctl_face.cur_config;",
     "[FACE] F_CLOCK.SOURCE_INDEX reaches the media clock's selector"),
    ("an answer under another tag", CDCW,
     "    .src_clk(dp_clk_i), .src_rst_n(dp_rst_n), .src_in({tag_r, ans_r}), .src_send(out_send_r),",
     "    .src_clk(dp_clk_i), .src_rst_n(dp_rst_n), .src_in({~tag_r, ans_r}), .src_send(out_send_r),",
     "[WIN] CTR closes DONE, not TIMEOUT"),
    ("an answer taken while the datapath waits", CDCW,
     "          end else if (!d_wait_i) begin",
     "          end else begin",
     "[WIN] ...and that word is not the empty one"),
    # #927: the split registers the EDIT record's capture-source word, which is
    # sound only while the window holds the fields a clock before req rises
    ("a request raised in the clock its fields load", CDCW,
     "        IDLE_S: if (in_p_w) st_r <= PRE_S;",
     "        IDLE_S: if (in_p_w) st_r <= REQ_S;",
     "[EDIT] phase 4: the next beat's held mapping 0 -> 0 is accepted"),
    ("the record's word registered a clock late", CMAPS,
     "    assign amap_edit_out_enc_w = enc_r;",
     "    logic [13:0] enc_q_r;\n"
     "    always_ff @(posedge axis_clk) enc_q_r <= enc_r;\n"
     "    assign amap_edit_out_enc_w = enc_q_r;",
     "[EDIT] phase 4: the next beat's held mapping 0 -> 0 is accepted"),
    ("the record's word encoded from its stream channel", CMAPS,
     "      else              enc_r <= amap_edit_out_encode(amap_edit_co_w,",
     "      else              enc_r <= amap_edit_out_encode(amap_edit_sc_w,",
     "[EDIT] the ADD writes cluster 2's word into channel 1"),
    ("a tap that hands out the media subtypes", CTLS,
     "  assign accept_w = ((etype_w == ET_1722_C)\n"
     "                     && ((subtype_w == ST_ADP_C) || (subtype_w == ST_AECP_C)\n"
     "                         || (subtype_w == ST_ACMP_C) || (subtype_w == ST_MAAP_C)))",
     "  assign accept_w = (etype_w == ET_1722_C)",
     "[RX] ...and the tap hands out no frame"),
    ("a serializer that drops a frame's last byte", CTLS,
     "  assign rx_last_o  = ser_busy_r & ser_last_r & (ser_idx_r == ser_top_w);",
     "  assign rx_last_o  = ser_busy_r & ser_last_r & (ser_idx_r == ser_top_w - 3'd1);",
     "[RX] its record's length is the frame's"),
    ("a packer that reverses the lanes", CTLS,
     "        txp_data_r[8*txp_idx_r +: 8] <= tx_data_i;",
     "        txp_data_r[8*(3'd7 - txp_idx_r) +: 8] <= tx_data_i;",
     "[TX] ...byte for byte"),
    ("two events of the crossing exchanged", CDC,
     "amap_wr: d_evt_i.amap_wr_p, asp_chg: d_evt_i.asp_chg_p,\n"
     "                             avb_chg: d_evt_i.avb_chg_p, ctr_chg: ctr_bit_w}};",
     "amap_wr: d_evt_i.amap_wr_p, asp_chg: d_evt_i.avb_chg_p,\n"
     "                             avb_chg: d_evt_i.asp_chg_p, ctr_chg: ctr_bit_w}};",
     "[EVT] a first grandmaster posts AVB_INFO_CHANGED with one change"),
    ("the grandmaster's domain taken from its id", CDC,
     "      ev_dom_r  <= d_evt_i.gptp_domain;",
     "      ev_dom_r  <= d_evt_i.gm_id[7:0];",
     "[EVT] a new grandmaster in a new domain posts GM, AVB_INFO_CHANGED and the interface's counters"),
    ("a new path that posts AVB_INFO as well", CDC,
     "avb_chg: d_evt_i.avb_chg_p,", "avb_chg: d_evt_i.avb_chg_p | d_evt_i.asp_chg_p,",
     "[EVT] a new path posts AS_PATH_CHANGED with one change"),
    ("a stream's counter change posted for the stream below it", CDC,
     "          ctr_bit_w[MBX_CTRCHG_FIRST_TBL_C[f] + 32'(d_evt_i.ctr_chg_index)] = 1'b1;",
     "          ctr_bit_w[MBX_CTRCHG_FIRST_TBL_C[f] + 32'(d_evt_i.ctr_chg_index & 16'hFFFE)] = 1'b1;",
     "[EVT] a counter of STREAM_INPUT 7 posts that descriptor"),
    ("a counter change posted until the next transfer", CDC,
     "      mc_pend_r       <= mc_pend_r & ~mc_pick_w;", "      mc_pend_r       <= mc_pend_r;",
     "[EVT] ...and the interface and the three streams post nothing more after a holdoff"),
    ("the LINK level held low", CDC,
     "      ev_hold_r <= '{link_up: d_evt_i.link_up, chg: ev_pend_r.chg | ev_new_w.chg};",
     "      ev_hold_r <= '{link_up: 1'b0, chg: ev_pend_r.chg | ev_new_w.chg};",
     "[LINK] the datapath's effective link reaches LINK.UP"),
    ("the Talker declaration published as FAILED", DP,
     "      assign pp_cd_srp_tk_decl_state_w[2*s +: 2] = {1'b0, i_ctl_pub.talker_decl[s]};",
     "      assign pp_cd_srp_tk_decl_state_w[2*s +: 2] = {i_ctl_pub.talker_decl[s], 1'b0};",
     "[PUB] TALKER_DECL.DECLARED reaches the declaration state as ADVERTISE"),
    ("a tap that refuses MSRP", CTLS,
     "                 || ((da_r == DA_MSRP_C) && (etype_w == ET_MSRP_C))",
     "                 || 1'b0",
     "[TAP] MSRP at 01-80-C2-00-00-0E is handed out whole, and counted"),
    ("a tap that refuses MVRP", CTLS,
     "                 || ((da_r == DA_MVRP_C) && (etype_w == ET_MVRP_C));",
     "                 || 1'b0;",
     "[TAP] MVRP at 01-80-C2-00-00-21 is handed out whole, and counted"),
    ("a tap that refuses MAAP", CTLS,
     "                         || (subtype_w == ST_ACMP_C) || (subtype_w == ST_MAAP_C)))",
     "                         || (subtype_w == ST_ACMP_C)))",
     "[TAP] MAAP (0x22F0, subtype 0xFE) is handed out whole, and counted"),
    ("a tap that takes MSRP at any address", CTLS,
     "                 || ((da_r == DA_MSRP_C) && (etype_w == ET_MSRP_C))",
     "                 || (etype_w == ET_MSRP_C)",
     "[TAP] MSRP's EtherType at MVRP's group address is refused"),
    ("a drop count read from the FIFO's tready", CTLS,
     "  assign drop_p_w = ff_overflow_w & last_kept_r;",
     "  assign drop_p_w = fw_valid_w & ~fw_ready_w;",
     "[TAP] a burst past the FIFO's 4,096 bytes counts the frames it lost"),
    ("a drop count that counts refused frames", CTLS,
     "  assign drop_p_w = ff_overflow_w & last_kept_r;",
     "  assign drop_p_w = ff_overflow_w;",
     "[TAP] ...and not the refused frames a full FIFO turns away"),
    ("a drop count that misses a frame kept at its second beat", CTLS,
     "      last_kept_r <= !rx_tuser_i && ((tap_r == TAP_BODY_S) || ((tap_r == TAP_HEAD1_S) && accept_w));",
     "      last_kept_r <= !rx_tuser_i && (tap_r == TAP_BODY_S);",
     "[TAP] every frame of the burst is handed out or counted lost"),
    ("a drop count that wraps", CTLS,
     "      if (drop_p_w & (rx_drops_o != 8'hFF))    rx_drops_o  <= rx_drops_o + 8'd1;",
     "      if (drop_p_w)                            rx_drops_o  <= rx_drops_o + 8'd1;",
     "[TAP] the count saturates at 255"),
    ("a drop count that counts runts", CTLS,
     "      last_kept_r <= !rx_tuser_i && ((tap_r == TAP_BODY_S) || ((tap_r == TAP_HEAD1_S) && accept_w));",
     "      last_kept_r <= !rx_tuser_i && ((tap_r == TAP_BODY_S) || ((tap_r == TAP_HEAD1_S) && accept_w)"
     " || (tap_r == TAP_HEAD0_S));",
     "[TAP] ...nor the one-beat runts a full FIFO turns away"),
    # #1035: a frame with a wrong FCS, handed out or counted as a control frame lost
    ("a drop count that counts frames with a wrong FCS", CTLS,
     "      last_kept_r <= !rx_tuser_i && ((tap_r == TAP_BODY_S) || ((tap_r == TAP_HEAD1_S) && accept_w));",
     "      last_kept_r <= (tap_r == TAP_BODY_S) || ((tap_r == TAP_HEAD1_S) && accept_w);",
     "[TAP] ...nor the frames with a wrong FCS a full FIFO turns away"),
    ("a tap that takes a frame with a wrong FCS", CTLS,
     "    fw_user_w  = rx_tuser_i;",
     "    fw_user_w  = 1'b0;",
     "[TAP] a control frame with a wrong FCS is refused"),
    ("the datapath's bad-frame mark not wired to the tap", DP,
     "  assign rx_axis_from_mac.tuser  = s_axis_mac_rx_tuser;",
     "  assign rx_axis_from_mac.tuser  = 1'b0;",
     "[RX] an ADP ENTITY_DISCOVER with a wrong FCS reaches no ring"),
    ("the datapath's drop count tied off", DP,
     "      .rx_drops_o       (pp_rx_drops_w),\n      .tx_frames_o      (pp_tx_frames_w)\n    );",
     "      .rx_drops_o       (),\n      .tx_frames_o      (pp_tx_frames_w)\n    );\n"
     "    assign pp_rx_drops_w = 8'd0;",
     "[RX] a burst at the MAC past the tap's FIFO is counted in the datapath's drop count"),
    ("the control lane past the station MAC transmit gate", DP,
     "  assign pp_tx_tvalid_w    = pp_txs_tvalid_w   & tx_sa_ok_w;\n"
     "  assign pp_txs_tready_w   = pp_tx_tready_w    & tx_sa_ok_w;",
     "  assign pp_tx_tvalid_w    = pp_txs_tvalid_w;\n"
     "  assign pp_txs_tready_w   = pp_tx_tready_w;",
     "[TX] the gate holds the committed frame before the station MAC is written (#839)"),
    ("the station MAC transmit gate opened by one half", DP,
     "  assign tx_sa_ok_w = mac_alo_wr_r & mac_ahi_wr_r;",
     "  assign tx_sa_ok_w = mac_alo_wr_r | mac_ahi_wr_r;",
     "[TX] ...and with its low half alone"),
    # #1115: the control lane's frame FIFO cut through, so a frame reaches the
    # trunk at its packer's pace and holds it for the whole fill
    ("the control lane's frame FIFO cut through", CTXF,
     "    .FRAME_FIFO          (1),\n    .DROP_OVERSIZE_FRAME (1),",
     "    .FRAME_FIFO          (0),\n    .DROP_OVERSIZE_FRAME (0),",
     "[TX] ...its beats on consecutive cycles, stored whole ahead of the trunk (#1115)"),
    # #1135: the frame FIFO pausing a clock once a refused beat is taken, every
    # octet kept (the second review's plant), and the MAC boundary ranking the
    # control lane above class A
    ("the control lane's frame FIFO pausing on resuming a refused frame", CTXF,
     (trunk.M_TOP, trunk.M_PORTS),
     (trunk.M_TOP + trunk.PAUSE_LOGIC.format(pause="refused_q && m_tvalid && m_tready && !m_tlast"),
      trunk.M_PAUSED),
     "[CLA] 1 Gb/s: the control frame's valid holds from its first beat to its last, and its refused beat is "
     "unchanged"),
    ("the MAC boundary ranking the control lane above class A", DP,
     "  adp_tx_arbiter #(.DATA_WIDTH(TDATA_WIDTH), .HI_SRC_P(1'b0), .DRAIN_ABORT_P(GPTP_MII_SWITCH_P), "
     ".TO_LOG2_P(19)) adp_tx_mux (",
     "  adp_tx_arbiter #(.DATA_WIDTH(TDATA_WIDTH), .HI_SRC_P(1'b1), .DRAIN_ABORT_P(GPTP_MII_SWITCH_P), "
     ".TO_LOG2_P(19)) adp_tx_mux (",
     "[CLA] 100 Mb/s: class A takes the contested boundary, ahead of the control frame the FIFO held"),
    # the flip's version chain (#665): the placement must reach milan_csr's VERSION
    ("a split datapath whose CSR keeps the all-fabric VERSION", DP,
     "    .CTRL_SPLIT_P(CTRL_SPLIT_P)",
     "    .CTRL_SPLIT_P(0)",
     "[ID] the split datapath reads VERSION major 0x0003 (VERSION >> 16)"),
    # the datapath's millisecond, which only KL_reboot_ctrl counts in the split, and that controller's pins
    ("a millisecond tick that never comes", DP,
     "      amr_tick_r <= (32'(amr_ms_r) == AMR_MS_CYC_P - 1);",
     "      amr_tick_r <= 1'b0;",
     "[RBT] a request holds the PHY on the second tick it can count, to the clock"),
    ("a millisecond one clock short", DP,
     "      amr_tick_r <= (32'(amr_ms_r) == AMR_MS_CYC_P - 1);\n"
     "      amr_ms_r   <= (32'(amr_ms_r) == AMR_MS_CYC_P - 1) ? '0",
     "      amr_tick_r <= (32'(amr_ms_r) == AMR_MS_CYC_P - 2);\n"
     "      amr_ms_r   <= (32'(amr_ms_r) == AMR_MS_CYC_P - 2) ? '0",
     "[RBT] CSIB falls once the hold's milliseconds are over, to the clock"),
    ("a tick one clock early in a whole millisecond", DP,
     "      amr_tick_r <= (32'(amr_ms_r) == AMR_MS_CYC_P - 1);",
     "      amr_tick_r <= (32'(amr_ms_r) == AMR_MS_CYC_P - 2);",
     "[RBT] a request holds the PHY on the second tick it can count, to the clock"),
    ("a millisecond that a reset does not restart", DP,
     "begin : amr_ms_tick\n    if (!axis_resetn) begin",
     "begin : amr_ms_tick\n    if (1'b0) begin",
     "[RBT] after a reset, the hold rises on the second tick of the restarted millisecond"),
    ("the platform's reboot request tied off", DP,
     "    assign pp_reboot_req_w      = i_reboot_req;",
     "    assign pp_reboot_req_w      = 1'b0;",
     "[RBT] a request holds the PHY on the second tick it can count, to the clock"),
    ("the platform's reboot request tied on", DP,
     "    assign pp_reboot_req_w      = i_reboot_req;",
     "    assign pp_reboot_req_w      = 1'b1;",
     "[RBT] no request: over two ticks the PHY is not held and CSIB stays high"),
    ("the platform's reboot request inverted", DP,
     "    assign pp_reboot_req_w      = i_reboot_req;",
     "    assign pp_reboot_req_w      = ~i_reboot_req;",
     "[RBT] no request: over two ticks the PHY is not held and CSIB stays high"),
    ("a reboot controller that no reset reaches", DP,
     "      .rst_n           (axis_resetn),\n      .ms_tick_i       (amr_tick_r),",
     "      .rst_n           (1'b1),\n      .ms_tick_i       (amr_tick_r),",
     "[RBT] a reset in the hold ends it, and both pins are idle from the reset's first clock to its last"),
    ("a PHY released while the reload words go out", DP,
     "      .phy_hold_o      (o_reboot_phy_hold),\n      .icap_csib_o     (o_icap_csib),\n"
     "      .icap_i_o        (o_icap_i)\n    );",
     "      .phy_hold_o      (rbt_hold_w),\n      .icap_csib_o     (o_icap_csib),\n"
     "      .icap_i_o        (o_icap_i)\n    );\n"
     "  wire rbt_hold_w;\n  assign o_reboot_phy_hold = rbt_hold_w & o_icap_csib;",
     "[RBT] ...and the PHY stays held from there on, through the reload"),
    # the TX checks have set tx_sa_ok_w and the reset clears it, so only the first hold drops
    ("a first hold that ends before the reset", DP,
     "      .phy_hold_o      (o_reboot_phy_hold),\n      .icap_csib_o     (o_icap_csib),\n"
     "      .icap_i_o        (o_icap_i)\n    );",
     "      .phy_hold_o      (rbt_hold_w),\n      .icap_csib_o     (o_icap_csib),\n"
     "      .icap_i_o        (o_icap_i)\n    );\n  wire rbt_hold_w;\n"
     "  assign o_reboot_phy_hold = rbt_hold_w & ~(tx_sa_ok_w && (32'(amr_ms_r) >= 10_000));",
     "[RBT] ...and it stays held until the reset"),
    ("a CSIB that is low while the reset lasts", DP,
     "      .icap_csib_o     (o_icap_csib),\n      .icap_i_o        (o_icap_i)\n    );",
     "      .icap_csib_o     (rbt_csib_w),\n      .icap_i_o        (o_icap_i)\n    );\n"
     "  wire rbt_csib_w;\n  logic [1:0] rbt_rst_r;\n"
     "  always_ff @(posedge axis_clk) rbt_rst_r <= {rbt_rst_r[0], axis_resetn};\n"
     "  assign o_icap_csib = rbt_csib_w & (axis_resetn | rbt_rst_r[1]);",
     "[RBT] a reset in the hold ends it, and both pins are idle from the reset's first clock to its last"),
    ("a CSIB that falls on a tick before the hold", DP,
     "      .icap_csib_o     (o_icap_csib),\n      .icap_i_o        (o_icap_i)\n    );",
     "      .icap_csib_o     (rbt_csib_w),\n      .icap_i_o        (o_icap_i)\n    );\n"
     "  wire rbt_csib_w;\n  assign o_icap_csib = rbt_csib_w & ~(amr_tick_r & pp_reboot_req_w & ~o_reboot_phy_hold);",
     "[RBT] ...and CSIB stays high up to there and into the hold"),
    # F_NVM.OWED, the writer's need of the flash, from the firmware's word to the hold (#1210)
    ("a hold that never learns of the writer's need", DP,
     "      .nvm_owed_i      (pp_nvm_owed_w),",
     "      .nvm_owed_i      (pp_nvm_owed_w & 1'b0),",
     "[RBT] F_NVM.OWED holds the reload back: two ticks past the hold's milliseconds CSIB is high"),
    ("a hold that reads IMG_VALID as the writer's need", DP,
     "    assign pp_nvm_img_valid_w      = i_ctl_face.nvm.img_valid;\n"
     "    assign pp_nvm_owed_w           = i_ctl_face.nvm.owed;",
     "    assign pp_nvm_img_valid_w      = i_ctl_face.nvm.owed;\n"
     "    assign pp_nvm_owed_w           = i_ctl_face.nvm.img_valid;",
     "[RBT] F_NVM.OWED holds the reload back: two ticks past the hold's milliseconds CSIB is high"),
    ("a hold's limit fixed at the default", DP,
     "      .T_HOLD_MAX_MS_P  (REBOOT_HOLD_MAX_MS_P),",
     "      .T_HOLD_MAX_MS_P  (12_000),",
     "[RBT] F_NVM.OWED high throughout: CSIB falls once the hold's limit is over, to the clock"),
    ("a hold one clock late while the flash is owed", DP,
     "      .phy_hold_o      (o_reboot_phy_hold),\n      .icap_csib_o     (o_icap_csib),\n"
     "      .icap_i_o        (o_icap_i)\n    );",
     "      .phy_hold_o      (rbt_hold_w),\n      .icap_csib_o     (o_icap_csib),\n"
     "      .icap_i_o        (o_icap_i)\n    );\n  wire rbt_hold_w;\n  logic rbt_hold_r;\n"
     "  always_ff @(posedge axis_clk) rbt_hold_r <= rbt_hold_w;\n"
     "  assign o_reboot_phy_hold = rbt_hold_w & (rbt_hold_r | ~pp_nvm_owed_w);",
     "[RBT] ...and the PHY is held on its tick and up to there"),
    ("reload words sent twice at the hold's limit", DP,
     "      .icap_csib_o     (o_icap_csib),\n      .icap_i_o        (o_icap_i)\n    );",
     "      .icap_csib_o     (rbt_csib_w),\n      .icap_i_o        (o_icap_i)\n    );\n"
     "  wire rbt_csib_w;\n  logic [15:0] rbt_past_r;\n"
     "  always_ff @(posedge axis_clk) rbt_past_r <= {rbt_past_r[14:0], rbt_csib_w | ~pp_nvm_owed_w};\n"
     "  assign o_icap_csib = rbt_csib_w & rbt_past_r[15];",
     "[RBT] ...and CSIB is low for eight clocks in a row, once, at the limit too"),
)


def build_and_run(mdir: Path, overrides: dict[str, Path]) -> tuple[int, str]:
    """make build-split into mdir with the overrides, then run the leg: (rc, output)."""
    args = ["make", "-s", "--no-print-directory", "-C", str(HERE), "build-split", f"SPLIT_MDIR={mdir}"]
    args += [f"{var}={path}" for var, path in overrides.items()]
    built = subprocess.run(args, capture_output=True, text=True, env=dict(os.environ))
    if built.returncode:
        return -1, built.stdout[-3000:] + built.stderr[-3000:]
    ran = subprocess.run([str(mdir / "Vmilan_dp_split")], capture_output=True, text=True, cwd=HERE)
    return ran.returncode, ran.stdout + ran.stderr


def main() -> int:
    """Every arm, or --only one, or --list them; the exit status is the verdict."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--only")
    args = ap.parse_args()
    if args.list:
        print("\n".join(name for name, *_ in ARMS))
        return 0
    arms = [a for a in ARMS if args.only in (None, a[0])]
    if not arms:
        print(f"no arm named {args.only!r}")
        return 2
    work = Path(mutant_stage.mkdtemp("split-mutants-", parent=HERE))
    bad = 0
    try:
        rc, out = build_and_run(work / "clean", {})
        if rc != 0 or "failures: 0" not in out:
            print(f"FAIL control: the tracked sources must pass the split leg (rc {rc})\n{out[-2000:]}")
            return 1
        print("ok   control: the tracked sources pass the split leg")
        for name, src, old, new, label in arms:
            text = src.read_text()
            olds, news = (old, new) if isinstance(old, tuple) else ((old,), (new,))
            if any(text.count(o) != 1 for o in olds):
                print(f"FAIL {name}: its anchor is not in {src.name} once")
                bad += 1
                continue
            for o, n in zip(olds, news):
                text = text.replace(o, n)
            copy = work / name.replace(" ", "_").replace("'", "") / src.name
            copy.parent.mkdir(parents=True)
            copy.write_text(text)
            rc, out = build_and_run(copy.parent / "obj", {VAR[src]: copy})
            caught = rc > 0 and any(line.startswith(f"FAIL {label}") for line in out.splitlines())
            verdict = f"caught by {label}" if caught else f"rc {rc}, not caught by {label}"
            print(f"{'ok  ' if caught else 'FAIL'} {name}: {verdict}")
            if not caught:
                print("\n".join(line for line in out.splitlines() if line.startswith("FAIL") or "error" in line)[:2000])
            bad += not caught
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(f"split mutants: {len(arms) - bad} of {len(arms)} caught by the check each names")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
