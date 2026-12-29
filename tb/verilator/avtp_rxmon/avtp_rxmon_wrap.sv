/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

//! Verilator harness wrapper: avtp_stream_parser (1-entry table = the bound
//! stream) feeding KL_avtp_rx_monitor — the exact milan_datapath pairing.

`default_nettype none

module avtp_rxmon_wrap #(
  parameter int unsigned CLK_FREQ_HZ_P = 10000   //! scaled: 100 ms = 1000 cyc
)(
  input  wire        clk,
  input  wire        resetn,

  input  wire [63:0] cfg_sid_i,        //! bound stream_id (match table entry)
  input  wire        bound_i,          //! listener bound (enables the match)
  input  wire [63:0] fmt_i,            //! current STREAM_INPUT[0] format u64
  input  wire [31:0] ptp_now_i,        //! PHC ns (LATE/EARLY compare)
  input  wire [31:0] pres_ofs_i,       //! presentation offset ns
  input  wire [15:0] clk_src_i,        //! live clock_source_index
  input  wire        servo_conv_i,     //! media-clock servo converged

  input  wire [63:0] s_tdata_i,
  input  wire [7:0]  s_tkeep_i,
  input  wire        s_tvalid_i,
  input  wire        s_tlast_i,
  input  wire        s_tuser_i,       //! with the last beat: the frame is bad

  output wire [31:0] cnt_media_locked_o,
  output wire [31:0] cnt_media_unlocked_o,
  output wire [31:0] cnt_stream_interrupted_o,
  output wire [31:0] cnt_seq_mismatch_o,
  output wire [31:0] cnt_ts_uncertain_o,
  output wire [31:0] cnt_unsupported_fmt_o,
  output wire [31:0] cnt_frames_rx_o,
  output wire [31:0] cnt_media_reset_o,
  output wire [31:0] cnt_late_ts_o,
  output wire [31:0] cnt_early_ts_o,
  output wire        media_locked_o,
  output wire        dirty_p_o,
  output wire        pdu_accept_p_o,
  output wire [31:0] last_ts_o,
  output wire [31:0] last_tsd_o,
  output wire        match_o,          //! ONE-CYCLE match pulse (not sticky)

  //! the parser's own free-running counters - the sources milan_datapath
  //! publishes as APRB_PARSED 0x8B4 / APRB_MATCHED 0x8B8. They are the only
  //! PRE-match observables here: every other counter below exists solely
  //! because a frame already matched, so on a listener that accepts nothing
  //! they all read 0 and say nothing about why.
  output wire [31:0] par_parsed_o,     //! AVTP stream frames the parser parsed
  output wire [31:0] par_matched_o,    //! of those, frames that MATCHED

  //! PCM payload out (KL_aaf_rx_depacketizer, the datapath pairing)
  output wire [63:0] pcm_tdata_o,
  output wire        pcm_tvalid_o,
  output wire        pcm_tlast_o,
  input  wire        pcm_tready_i,
  output wire [15:0] pcm_pdus_o,
  output wire [15:0] pcm_drops_o
);

  wire        match_w, tu_w, mr_w;
  wire [7:0]  subtype_w, seq_w;
  wire [31:0] ts_w;
  wire [63:0] fsh_w;

  avtp_stream_parser #(
    .TDATA_WIDTH (64), .BIG_ENDIAN (0), .N_STREAMS (1)
  ) u_par (
    .clk (clk), .resetn (resetn),
    .cfg_stream_id_i (cfg_sid_i),
    .cfg_stream_en_i (bound_i),
    .s_tdata_i (s_tdata_i), .s_tkeep_i (s_tkeep_i),
    .s_tvalid_i (s_tvalid_i), .s_tready_i (1'b1), .s_tlast_i (s_tlast_i),
    .s_tuser_i (s_tuser_i),
    .match_valid_o (match_w),
    .match_index_o (), .stream_id_o (), .avtp_ts_o (ts_w),
    .subtype_o (subtype_w), .ts_valid_o (),
    .media_restart_o (mr_w),
    .seq_num_o (seq_w), .ts_uncertain_o (tu_w), .fsh_o (fsh_w),
    .avtp_frames_o (par_parsed_o), .matched_frames_o (par_matched_o)
  );

  KL_avtp_rx_monitor #(.CLK_FREQ_HZ_P(CLK_FREQ_HZ_P)) u_mon (
    .clk_i (clk), .rst_n (resetn),
    .match_valid_i (match_w), .subtype_i (subtype_w), .seq_num_i (seq_w),
    .ts_uncertain_i (tu_w), .avtp_ts_i (ts_w), .fsh_i (fsh_w),
    .media_restart_i (mr_w),
    .bound_i (bound_i), .fmt_i (fmt_i),
    .ptp_now_i (ptp_now_i), .pres_ofs_i (pres_ofs_i),
    .clk_src_i       (clk_src_i),
    .servo_conv_i    (servo_conv_i),
    .cnt_media_locked_o (cnt_media_locked_o),
    .cnt_media_unlocked_o (cnt_media_unlocked_o),
    .cnt_stream_interrupted_o (cnt_stream_interrupted_o),
    .cnt_seq_mismatch_o (cnt_seq_mismatch_o),
    .cnt_ts_uncertain_o (cnt_ts_uncertain_o),
    .cnt_unsupported_fmt_o (cnt_unsupported_fmt_o),
    .cnt_frames_rx_o (cnt_frames_rx_o),
    .cnt_media_reset_o (cnt_media_reset_o),
    .cnt_late_ts_o (cnt_late_ts_o),
    .cnt_early_ts_o (cnt_early_ts_o),
    .media_locked_o (media_locked_o),
    .dirty_p_o (dirty_p_o),
    .pdu_accept_p_o (pdu_accept_p_o),
    .last_ts_o (last_ts_o), .last_tsd_o (last_tsd_o)
  );

  KL_aaf_rx_depacketizer u_depkt (
    .clk_i (clk), .rst_n (resetn),
    .s_tdata_i (s_tdata_i), .s_tkeep_i (s_tkeep_i),
    .s_tvalid_i (s_tvalid_i), .s_tready_i (1'b1), .s_tlast_i (s_tlast_i),
    //! the flat monitor's accept lands in the frame's flight and is its
    //! one verdict: it queues the PDU and completes it at once, the one
    //! input accepting (#948's verdict protocol at N=1)
    .pdu_enq_p_i (pdu_accept_p_o), .pdu_done_p_i (pdu_accept_p_o),
    .pdu_done_mask_i (1'b1),
    .m_axis_tdata (pcm_tdata_o), .m_axis_tkeep (),
    .m_axis_tvalid (pcm_tvalid_o), .m_axis_tlast (pcm_tlast_o),
    .m_axis_tuser (),
    .m_axis_tready (pcm_tready_i),
    .pdus_o (pcm_pdus_o), .drops_o (pcm_drops_o),
    .pdu_out_p_o (), .pdu_out_idx_o (), .drop_p_o (), .drop_mask_o ()
  );

  assign match_o = match_w;

endmodule

`default_nettype wire
