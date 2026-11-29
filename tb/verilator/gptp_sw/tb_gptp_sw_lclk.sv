// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// tb_gptp_sw_lclk.sv - PROTOTYPE of design (b) of #962 round 1 (docs/design/SECOND_MAC.md): the fabric half of
// the two-interface closed loop with ONE free-running LocalClock and a rate and offset stage an interface, in place
// of tb_gptp_sw.sv's PHC an interface. Every other block is tb_gptp_sw.sv's, unchanged: the launch observer, the
// timestamp unit and the control tap an interface. The units stamp on the LocalClock, whose controls are constant,
// so their PHC history guard never trips; each stage gives its interface's gPTP time (phc_ns_o, the bench's
// "PHC" read from outside) and the anchor its firmware converts the stamps with. sim_main.cpp built with
// -DGPTP_SW_LCLK drives it: the servo's addend and step go to the stage, the stamps reach the firmware's port
// through the conversion (lclk_conv.c).
`default_nettype none
module tb_gptp_sw_lclk #(
  parameter int N_IF = 2
) (
  input  wire                 dp_clk_i, dp_rst_n,
  input  wire                 eth_clk_i, eth_rst_n,
  input  wire [N_IF-1:0]      gmii_tvalid_i,
  input  wire [N_IF*8-1:0]    gmii_tdata_i,
  input  wire [N_IF*64-1:0]   rx_tdata_i,
  input  wire [N_IF*8-1:0]    rx_tkeep_i,
  input  wire [N_IF-1:0]      rx_tvalid_i,
  input  wire [N_IF-1:0]      rx_tlast_i,
  // each stage's controls (the CSR's per-interface rate block, already in this clock)
  input  wire [N_IF*32-1:0]   phc_adj_i,
  input  wire [N_IF*64-1:0]   phc_offset_i,
  input  wire [N_IF-1:0]      phc_adjust_i,
  input  wire [N_IF-1:0]      anchor_i,
  // each interface's gPTP time, and the LocalClock
  output wire [N_IF*64-1:0]   phc_ns_o,
  output wire [63:0]          lc_ns_o,
  // each stage's anchor
  output wire [N_IF*64-1:0]   anc_lc_o,
  output wire [N_IF*88-1:0]   anc_r_o,
  output wire [N_IF*8-1:0]    anc_gen_o,
  output wire [N_IF-1:0]      ts_valid_o,
  output wire [N_IF*86-1:0]   ts_data_o,
  input  wire [N_IF-1:0]      ts_take_i,
  output wire [N_IF*16-1:0]   ts_drop_o, ts_lost_o,
  output wire [N_IF-1:0]      s_rx_valid_o,
  output wire [N_IF*8-1:0]    s_rx_data_o,
  output wire [N_IF-1:0]      s_rx_last_o,
  input  wire [N_IF-1:0]      s_rx_ready_i,
  output wire [N_IF*8-1:0]    s_rx_drops_o
);
  localparam logic [31:0] INCR_C = 32'(20 << 24);   // 20 ns a tick: the 50 MHz clock, a whole number of ns

  // THE LocalClock: the PHC counter with every control constant
  wire [63:0] lc_w;
  timestamp_counter u_lc (
    .clk(dp_clk_i), .resetn(dp_rst_n), .enable_i(1'b1), .incr_i(INCR_C), .adj_i(32'sd0),
    .tod_wr_i(64'd0), .cmd_load_i(1'b0), .offset_i(64'sd0), .cmd_adjust_i(1'b0), .cmd_snapshot_i(1'b0),
    .pps_enable_i(1'b0), .pps_target_ns_i(64'd0), .pps_arm_i(1'b0), .timestamp_out(lc_w), .tod_snapshot_o(),
    .tod_snapshot_valid_o(), .pps_o(), .pps_target_ns_o());
  assign lc_ns_o = lc_w;

  for (genvar i = 0; i < N_IF; i++) begin : g_if
    wire [63:0] g_w;
    KL_ptp_rate_stage u_stage (
      .clk_i(dp_clk_i), .rst_n(dp_rst_n), .lc_ns_i(lc_w), .lc_frac_i(24'd0),
      .adj_i(signed'(phc_adj_i[32*i +: 32])), .offset_i(signed'(phc_offset_i[64*i +: 64])),
      .step_i(phc_adjust_i[i]), .anchor_i(anchor_i[i]), .ns_o(g_w),
      .anc_lc_o(anc_lc_o[64*i +: 64]), .anc_r_o(anc_r_o[88*i +: 88]), .anc_gen_o(anc_gen_o[8*i +: 8]));
    assign phc_ns_o[64*i +: 64] = g_w;

    wire        rec_valid, rec_kind, rec_abort, seal_req, seal_ack;
    wire [11:0] rec_oidx;
    wire [3:0]  rec_gen, rec_type, seal_gen;
    wire [15:0] rec_seq;
    wire [7:0]  rec_delta;
    KL_gptp_gmii_launch u_obs (
      .eth_clk_i, .eth_rst_n, .gmii_tvalid_i(gmii_tvalid_i[i]), .gmii_tready_i(1'b1),
      .gmii_tdata_i(gmii_tdata_i[8*i +: 8]), .dp_clk_i, .dp_rst_n,
      .rec_valid_o(rec_valid), .rec_kind_o(rec_kind), .rec_oidx_o(rec_oidx), .rec_gen_o(rec_gen),
      .rec_type_o(rec_type), .rec_seq_o(rec_seq), .rec_delta_o(rec_delta), .rec_abort_o(rec_abort),
      .seal_req_i(seal_req), .seal_gen_i(seal_gen), .seal_ack_o(seal_ack), .dbg_overrun_o());

    // the unit stamps on the LocalClock: its effective controls are the LocalClock's, all constant
    wire [63:0] rx_stamp_w;
    wire        rx_event_w;
    KL_gptp_tsu #(.PHC_CLK_HZ_P(50_000_000)) u_tsu (
      .clk_i(dp_clk_i), .rst_n(dp_rst_n),
      .rx_tdata_i(rx_tdata_i[64*i +: 64]), .rx_tkeep_i(rx_tkeep_i[8*i +: 8]), .rx_tvalid_i(rx_tvalid_i[i]),
      .rx_tready_i(1'b1), .rx_tlast_i(rx_tlast_i[i]),
      .phc_ns_i(lc_w), .phc_en_eff_i(1'b1), .phc_incr_eff_ns_i(INCR_C), .phc_adj_eff_ns_i(32'sd0),
      .phc_load_eff_i(1'b0), .phc_adjust_eff_i(1'b0),
      .rec_valid_i(rec_valid), .rec_kind_i(rec_kind), .rec_oidx_i(rec_oidx), .rec_gen_i(rec_gen),
      .rec_type_i(rec_type), .rec_seq_i(rec_seq), .rec_delta_i(rec_delta), .rec_abort_i(rec_abort),
      .seal_req_o(seal_req), .seal_gen_o(seal_gen), .seal_ack_i(seal_ack),
      .rx_stamp_o(rx_stamp_w), .rx_event_o(rx_event_w),
      .ts_valid_o(ts_valid_o[i]), .ts_data_o(ts_data_o[86*i +: 86]), .ts_take_p_i(ts_take_i[i]),
      .dbg_drop_o(ts_drop_o[16*i +: 16]), .dbg_lost_o(ts_lost_o[16*i +: 16]));

    wire [63:0] tx_tdata_w;
    wire [7:0]  tx_tkeep_w;
    wire        tx_tvalid_w, tx_tlast_w, tx_ready_w;
    wire [15:0] rx_frames_w, tx_frames_w;
    KL_ctrl_split #(.TDATA_WIDTH_P(64), .GPTP_P(1'b1)) u_tap (
      .clk_i(dp_clk_i), .rst_n(dp_rst_n),
      .rx_tdata_i(rx_tdata_i[64*i +: 64]), .rx_tkeep_i(rx_tkeep_i[8*i +: 8]), .rx_tvalid_i(rx_tvalid_i[i]),
      .rx_tready_i(1'b1), .rx_tlast_i(rx_tlast_i[i]),
      .rx_stamp_i(rx_stamp_w), .rx_event_i(rx_event_w),
      .rx_valid_o(s_rx_valid_o[i]), .rx_data_o(s_rx_data_o[8*i +: 8]), .rx_last_o(s_rx_last_o[i]),
      .rx_ready_i(s_rx_ready_i[i]),
      .tx_valid_i(1'b0), .tx_data_i(8'd0), .tx_last_i(1'b0), .tx_ready_o(tx_ready_w),
      .m_axis_tx_tdata(tx_tdata_w), .m_axis_tx_tkeep(tx_tkeep_w), .m_axis_tx_tvalid(tx_tvalid_w),
      .m_axis_tx_tlast(tx_tlast_w), .m_axis_tx_tready(1'b1),
      .rx_frames_o(rx_frames_w), .rx_drops_o(s_rx_drops_o[8*i +: 8]), .tx_frames_o(tx_frames_w));
    wire unused_w = ^{tx_tdata_w, tx_tkeep_w, tx_tvalid_w, tx_tlast_w, tx_ready_w, rx_frames_w, tx_frames_w};
  end
endmodule
`default_nettype wire
