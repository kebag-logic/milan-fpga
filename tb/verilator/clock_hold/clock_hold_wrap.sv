// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0

/*
 * clock_hold_wrap: a listener's media clock and presentation, bound as milan_datapath binds them, for the rule on
 * uncertain PTP time (#1335; docs/design/MEDIA_CLOCK_FOLLOWING.md, "Uncertain time").
 *
 * Real RTL: the depacketizer, the AAF meter, the CRF receiver, the servo, the media event of the clock domain, the
 * presentation queue and our own verdict on PTP time. ../follow_ring/dp_glue.py takes these pieces out of
 * milan_datapath.sv, so a fault in one of them shows here:
 *
 *   clock_hold_glue.svh    the choice of the reference, the lock of the clock domain, the hold with its gates
 *   servo_ref.svh          what the servo gets of the reference
 *   depkt_out.svh          the depacketizer's outputs
 *   queue_hdr.svh          the queue's header inputs: the timestamp, tu or the hold, and sequence_num
 *   queue_pcm.svh          the queue's samples and their stream number
 *
 * The other connections are written again; ../milan_dp_mclk, --hold, runs the whole datapath. Left out: the packet
 * grid and the loopback ring, which ../follow_ring grades.
 *
 * Two Stream Inputs, and the bench binds the second: a wrong stream number would put its samples into the first.
 *
 * Scaled, as ../follow_ring does it: clk_i is a sixteenth of the shipping 50 MHz and the audio clock is 384 kHz with
 * one phase step per ppm. All times that the rule counts run on real time.
 */

`default_nettype none

module clock_hold_wrap #(
  parameter int unsigned CLK_HZ_P    = 3_125_000, //! clk_i in Hz
  parameter int unsigned TICK_CYC_P  = 384,       //! cycles of clk_audio_i in a servo tick of 1 ms
  parameter int unsigned FRAME_DIV_P = 8,         //! cycles of clk_audio_i in a frame
  parameter int unsigned N_CH_P      = 2          //! channels of a stream
)(
  input  wire         clk_i,
  input  wire         rst_n,
  input  wire         clk_audio_i,
  input  wire         ps_clk_i,
  input  wire [63:0]  ptp_now_i,       //! our PTP time in ns

  //! --- the clock source: at most one of the two is 1 ----------------------
  input  wire         sel_aaf_i,       //! follow the AAF stream
  input  wire         sel_crf_i,       //! follow the CRF stream

  //! --- our gPTP plane's word -----------------------------------------------
  input  wire         own_sync_i,      //! synchronised to a grandmaster, or grandmaster ourselves
  input  wire         own_disc_p_i,    //! pulse: a discontinuity of our PTP time

  //! --- the talker's PDUs as the parser gives them ---------------------------
  input  wire         aaf_p_i,
  input  wire [7:0]   aaf_seq_i,
  input  wire [31:0]  aaf_ts_i,
  input  wire         aaf_tu_i,
  input  wire         crf_p_i,
  input  wire [7:0]   crf_seq_i,
  input  wire [63:0]  crf_ts_i,
  input  wire         crf_tu_i,

  //! --- the AAF frames from the MAC, and the monitor's word on each -------------
  input  wire [63:0]  rx_tdata_i,
  input  wire [7:0]   rx_tkeep_i,
  input  wire         rx_tvalid_i,
  input  wire         rx_tlast_i,
  input  wire         pdu_p_i,         //! pulse, 3 cycles after the last beat: the bound input gets this PDU

  //! --- the MMCM ------------------------------------------------------------------
  output wire [6:0]   drp_addr_o,
  output wire         drp_en_o,
  output wire         drp_we_o,
  output wire [15:0]  drp_di_o,
  input  wire [15:0]  drp_do_i,
  input  wire         drp_rdy_i,
  output wire         mmcm_rst_o,
  input  wire         mmcm_locked_i,
  output wire         ps_en_o,
  output wire         ps_incdec_o,
  input  wire         ps_done_i,

  //! --- what the bench grades -------------------------------------------------------
  output wire [31:0]  servo_status_o,
  output wire         servo_win_p_o,   //! pulse: a window of the servo has ended
  output wire         own_tu_o,        //! our own verdict, also the tu bit of what we send
  output wire         qtick_o,         //! pulse: a quarter of a second, as the hold counts it
  output wire         domain_locked_o, //! the lock that the clock domain counts
  output wire         hold_o,          //! the trim is held
  output wire         lost_o,          //! the hold was too long
  output wire         frame_p_o,       //! pulse: a frame starts, and the queue is read once
  output wire         pop_p_o,         //! pulse: that read found a sample
  output wire [63:0]  render_tdata_o,
  output wire         render_tvalid_o,
  output wire [15:0]  late_o,
  output wire [15:0]  early_o,
  output wire [15:0]  untimed_o,
  output wire [15:0]  slips_o
);

  localparam int unsigned N_STREAMS = 2;
  localparam int unsigned BOUND_C   = 1;          //! the Stream Input that the bench binds

  // The names that the datapath's glue reads
  localparam int unsigned NSIDX_W_FOLLOW_C = 1;
  wire axis_clk    = clk_i;
  wire axis_resetn = rst_n;
  logic crf_clk_selected_r;
  logic aaf_clk_selected_r;
  logic follow_sel_r;
  wire [NSIDX_W_FOLLOW_C-1:0] aaf_follow_idx_r = '0;
  always_ff @(posedge clk_i) begin : source
    if (!rst_n) begin
      crf_clk_selected_r <= 1'b0;
      aaf_clk_selected_r <= 1'b0;
      follow_sel_r       <= 1'b0;
    end else begin
      crf_clk_selected_r <= sel_crf_i;
      aaf_clk_selected_r <= sel_aaf_i;
      follow_sel_r       <= sel_crf_i || sel_aaf_i;
    end
  end : source

  wire               aafm_locked_w;
  wire signed [31:0] aafm_rate_w;
  wire               aafm_rate_valid_w;
  wire               crf_locked_w;
  wire signed [31:0] crf_rate_w;
  wire               crf_rate_valid_w;
  wire               crf_ts_p_w;
  wire [63:0]        crf_ts_w;
  wire               crf_mr_toggle_p_w;
  wire               mcsrv_locked_w;
  wire               clkv_tu_w;
  wire               clkv_qtick_w;
  wire               aafm_tu_w;
  wire               crf_tu_w;
  wire               dom_live_w;

  `include "clock_hold_glue.svh"

  assign own_tu_o        = clkv_tu_w;
  assign qtick_o         = clkv_qtick_w;
  assign domain_locked_o = ctr_mclk_lock_w;
  assign hold_o          = mclk_hold_w;
  assign lost_o          = mclk_lost_w;

  // Our own verdict. The parameters that the datapath leaves alone are left alone here too
  KL_ptp_clock_validity #(
    .QTICK_CYC_P   (CLK_HZ_P / 4),
    .FABRIC_GPTP_P (1'b1)
  ) ptp_clock_validity (
    .clk_i (clk_i), .rst_n (rst_n),
    .fabric_sync_ok_i (own_sync_i), .fabric_as_cap_i (1'b1), .fabric_disc_p_i (own_disc_p_i),
    .phc_load_p_i (1'b0), .phc_adj_p_i (1'b0), .gm_id_i (64'd1),
    .ts_uncertain_o (clkv_tu_w), .qtick_o (clkv_qtick_w), .as_capable_o (), .stat_o (), .tu_ivals_o ()
  );

  // The two measurements of the talker's media clock
  localparam logic [63:0] STREAM_C = 64'd1;
  KL_aaf_clock_meter #(
    .CLK_FREQ_HZ_P (CLK_HZ_P), .N_LISTENERS_P (1)
  ) aaf_clock_meter (
    .clk_i (clk_i), .rst_n (rst_n),
    .en_i (aaf_clk_selected_r), .follow_idx_i (1'b0), .bind_rise_i (1'b0), .stopped_i (1'b0),
    .match_p_i (aaf_p_i), .match_idx_i (1'b0), .subtype_i (8'h02),
    .tv_i (1'b1), .tu_i (aaf_tu_i), .mr_i (1'b0), .seq_i (aaf_seq_i), .ts_ns_i (aaf_ts_i),
    //! 32-bit samples at 48 kHz, six of each channel in a PDU
    .fsh_i ({8'h02, 4'h5, 2'b00, 10'(N_CH_P), 8'd32, 16'(24 * N_CH_P), 16'd0}),
    .locked_o (aafm_locked_w), .rate_ns_o (aafm_rate_w), .rate_valid_o (aafm_rate_valid_w),
    .tu_o (aafm_tu_w),
    .disrupt_p_o (), .mr_toggle_p_o (), .max_dev_ns_o (), .status_o ()
  );
  KL_crf_rx #(
    .CLK_FREQ_HZ_P (CLK_HZ_P)
  ) crf_rx (
    .clk_i (clk_i), .rst_n (rst_n),
    .frame_p_i (crf_p_i), .subtype_i (8'h04), .seq_i (crf_seq_i), .sid_frame_i (STREAM_C),
    .pullbase_i (32'd48000), .fsh_i ({16'd8, 16'd96, crf_ts_i[63:32]}), .fsh2_i ({crf_ts_i[31:0], 32'd0}),
    .type_i (8'd1), .mr_i (1'b0), .tu_i (crf_tu_i), .ptp_now_i (ptp_now_i),
    .en_i (1'b1), .sid_i (STREAM_C), .stop_i (1'b0),
    .delta_o (), .rate_o (crf_rate_w), .rate_valid_o (crf_rate_valid_w),
    .pdu_count_o (), .fmt_err_o (), .seq_err_o (), .mr_cnt_o (), .tu_cnt_o (), .late_cnt_o (), .early_cnt_o (),
    .locked_o (crf_locked_w), .cnt_locked_o (), .cnt_unlocked_o (), .cnt_intr_o (), .dirty_p_o (),
    .mr_toggle_p_o (crf_mr_toggle_p_w), .ts_p_o (crf_ts_p_w), .ts_o (crf_ts_w), .tu_o (crf_tu_w)
  );

  // The depacketizer. The bench stands for the parser and the monitor
  localparam int unsigned RENDER_PAY_LEAD_C = 16;
  wire [63:0] dpkt_pcm_tdata_w;
  wire        dpkt_pcm_tvalid_w;
  wire        dpkt_pcm_tlast_w;
  wire [3:0]  dpkt_pcm_tuser_w;
  wire        dpkt_pcm_tready_w = 1'b1;
  wire        dpkt_hdr_p_w;
  wire [31:0] dpkt_hdr_ts_w;
  wire        dpkt_hdr_tv_w;
  wire        dpkt_hdr_tu_w;
  wire [7:0]  dpkt_hdr_seq_w;
  KL_aaf_rx_depacketizer #(
    .N_STREAMS_P (N_STREAMS), .PAY_LEAD_CYC_P (RENDER_PAY_LEAD_C)
  ) aaf_rx_depkt (
    .clk_i (clk_i), .rst_n (rst_n),
    .s_tdata_i (rx_tdata_i), .s_tkeep_i (rx_tkeep_i), .s_tvalid_i (rx_tvalid_i), .s_tready_i (1'b1),
    .s_tlast_i (rx_tlast_i),
    .pdu_enq_p_i (pdu_p_i), .pdu_done_p_i (pdu_p_i), .pdu_done_mask_i (N_STREAMS'(1) << BOUND_C),
    `include "depkt_out.svh"
    .pdus_o (), .drops_o (), .pdu_out_p_o (), .pdu_out_idx_o (), .drop_p_o (), .drop_mask_o ()
  );

  // The frames at the audio pins: a strobe every FRAME_DIV_P cycles of the audio clock, brought into clk_i
  logic [$clog2(FRAME_DIV_P)-1:0] fdiv_r;
  logic                           frame_tgl_r;
  logic [1:0]                     arst_sync_r;
  always_ff @(posedge clk_audio_i) begin : pin_frames
    arst_sync_r <= {arst_sync_r[0], rst_n};
    if (!arst_sync_r[1]) begin
      fdiv_r      <= '0;
      frame_tgl_r <= 1'b0;
    end else begin
      fdiv_r <= fdiv_r + 1'b1;
      if (fdiv_r == '1) frame_tgl_r <= ~frame_tgl_r;
    end
  end : pin_frames
  if (FRAME_DIV_P != (1 << $clog2(FRAME_DIV_P))) begin : g_chk_div
    $error("clock_hold_wrap: FRAME_DIV_P=%0d must be a power of two", FRAME_DIV_P);
  end : g_chk_div
  logic [2:0] frame_sync_r;
  always_ff @(posedge clk_i) begin : frame_cdc
    if (!rst_n) frame_sync_r <= '0;
    else        frame_sync_r <= {frame_sync_r[1:0], frame_tgl_r};
  end : frame_cdc
  //! the strobe comes three cycles after its frame has started
  localparam int unsigned MARK_LAT_NS_C = 3 * (1_000_000_000 / CLK_HZ_P);

  wire        dom_ev_p_w;
  wire [63:0] dom_ns_w;
  KL_media_domain_event #(
    .MARK_LAT_NS_P (MARK_LAT_NS_C), .TIMEOUT_CYC_P (4 * (CLK_HZ_P / 48_000))
  ) media_domain_event (
    .clk_i (clk_i), .rst_n (rst_n),
    .mark_i (frame_sync_r[2] ^ frame_sync_r[1]), .alt_i (1'b0), .ptp_ns_i (ptp_now_i),
    .ev_p_o (dom_ev_p_w), .ev_ns_o (dom_ns_w), .mark_ns_o (), .live_o (dom_live_w)
  );
  assign frame_p_o = dom_ev_p_w;

  KL_mmcm_drp_servo #(
    .CLK_FREQ_HZ_P (CLK_HZ_P), .TICK_CYC_P (TICK_CYC_P), .WIN_LOG2_P (9), .GAIN_NUM_P (1)
  ) mmcm_servo (
    .clk_i (clk_i), .rst_n (rst_n), .clk_audio_i (clk_audio_i), .ps_clk_i (ps_clk_i),
    .ptp_now_i (ptp_now_i), .phc_slew_active_i (1'b0),
    .sel_i (follow_sel_r),
    `include "servo_ref.svh"
    .auto_repair_i (1'b0), .ps_invert_i (1'b0),
    .drp_addr_o (drp_addr_o), .drp_en_o (drp_en_o), .drp_we_o (drp_we_o), .drp_di_o (drp_di_o),
    .drp_do_i (drp_do_i), .drp_rdy_i (drp_rdy_i), .mmcm_rst_o (mmcm_rst_o), .mmcm_locked_i (mmcm_locked_i),
    .ps_en_o (ps_en_o), .ps_incdec_o (ps_incdec_o), .ps_done_i (ps_done_i),
    .status_o (servo_status_o), .phase_o (), .locked_o (mcsrv_locked_w), .ph_settled_o ()
  );
  assign servo_win_p_o = (mmcm_servo.pp_seq_r == 3'd7);

  wire [N_STREAMS*4-1:0] mon_wire_chans_all_w = {N_STREAMS{4'(N_CH_P)}};
  wire [N_STREAMS-1:0]   rq_pop_p_w;
  wire                   rq_tvalid_w;
  wire [3:0]             rq_tuser_w;
  assign pop_p_o         = rq_pop_p_w[BOUND_C];
  assign render_tvalid_o = rq_tvalid_w && (rq_tuser_w == 4'(BOUND_C));
  KL_render_queue #(
    .N_STREAMS_P (N_STREAMS), .N_CH_P (N_CH_P), .FS_HZ_P (48_000), .MAX_HOLD_NS_P (2_126_000),
    .EV_LAT_NS_P (MARK_LAT_NS_C), .N_IF_P (1), .IF_LEAD_P (32'd2), .PAY_LEAD_CYC_P (RENDER_PAY_LEAD_C),
    .CLK_FREQ_HZ_P (CLK_HZ_P)
  ) render_queue (
    .clk_i (clk_i), .rst_n (rst_n),
    `include "queue_hdr.svh"
    .s_tdata_i (dpkt_pcm_tdata_w),
    `include "queue_pcm.svh"
    .ev_p_i (dom_ev_p_w), .ev_ns_i (dom_ns_w[31:0]), .flush_i ('0),
    .m_tdata_o (render_tdata_o), .m_tvalid_o (rq_tvalid_w), .m_tlast_o (), .m_tuser_o (rq_tuser_w),
    .m_wire_chans_o (), .render_tick_p_o (), .pop_p_o (rq_pop_p_w), .lead_o (), .idle_o (), .converged_o (),
    .late_o (late_o), .early_o (early_o), .refused_o (), .untimed_o (untimed_o), .slips_o (slips_o)
  );

endmodule

`default_nettype wire
