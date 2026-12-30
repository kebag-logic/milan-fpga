// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0

//! The fabric gPTP plane as milan_datapath wires it: the plane, the PHC with its crossing, the link guard, the launch
//! observer and the judge of the timestamps, at the product's clocks. The MAC and the wire are the bench's
//! (sim_main.cpp): it puts each received frame on the tap, and each frame of the plane on the GMII stream.
module tb_gptp_ab #(
    parameter int unsigned CLK_HZ_P    = 50_000_000,
    parameter string       UCODE_HEX_P = "gptp_ucode.hex",
    //! the guard's times, in clocks of clk_i. The product's are its own defaults, 4096 and 2097152
    parameter int unsigned DEAD_CYC_P   = 4096,
    parameter int unsigned SETTLE_CYC_P = 2097152
) (
    input  wire clk_i,          //! axis_clk
    input  wire rst_n,
    input  wire eth_clk_i,      //! the MAC's transmit clock, 125 MHz

    input  wire link_i,         //! the PHY's link, and its two clocks

    //! ---- the received stream, behind the MAC ----
    input  wire [63:0] rx_tdata_i,
    input  wire  [7:0] rx_tkeep_i,
    input  wire        rx_tvalid_i,
    input  wire        rx_tlast_i,

    //! ---- the plane's frames, before the MAC ----
    output wire [63:0] tx_tdata_o,
    output wire  [7:0] tx_tkeep_o,
    output wire        tx_tvalid_o,
    output wire        tx_tlast_o,

    //! ---- the transmit stream the observer watches ----
    input  wire        gmii_tvalid_i,
    input  wire  [7:0] gmii_tdata_i,
    output wire        eth_rst_o,      //! the guard holds the MAC in reset
    output wire        seal_req_o,     //! the observer is asked for a new generation: the transmit clock must run

    //! ---- what the bench reads ----
    output wire [63:0] phc_ns_o,
    output wire signed [31:0] phc_adj_o,   //! the rate that drives the PHC now, Q8.24 ns a clock
    output logic       phc_step_o,         //! pulse: the last edge stepped or set the PHC, one clock after the command
    output wire [63:0] gm_id_o,
    output wire [31:0] flags_o,            //! b0 present, b1 grandmaster, b2 asCapable, b3 synchronized
    output wire [31:0] pdelay_ns_o,
    output wire        tu_o,               //! the talkers' tu bit
    output wire [15:0] tap_drop_o,
    output wire [15:0] rx_drop_o,
    output wire [15:0] ev_drop_o,
    output wire        arrival_v_o,        //! pulse: a received frame has its stamp
    output wire [63:0] arrival_ns_o,       //! that stamp, a time of the PHC
    output wire        sent_v_o,           //! pulse: the engine takes the stamp of a frame that left
    output wire  [3:0] sent_type_o,        //! its messageType and sequenceId
    output wire [15:0] sent_seq_o,
    output wire [63:0] sent_ns_o,          //! that stamp, a time of the PHC
    output wire        sent_ok_o,          //! 0: no time can be given
    output wire        parse_v_o           //! pulse: the parser begins with the next of those frames
);
  //! 20 ns a clock at 50 MHz, Q8.24
  localparam logic [31:0] PHC_INCR_C = 32'((1_000_000_000 / CLK_HZ_P) << 24);

  wire signed [31:0] adj_w;
  wire               step_we_w;
  wire        [63:0] step_w;
  wire               en_ts_w, load_ts_w, adjust_ts_w, snap_ts_w;
  wire        [31:0] incr_ts_w, adj_ts_w;
  wire        [63:0] tod_ts_w, offset_ts_w, snapshot_w;
  wire               snapshot_v_w;

  ptp_csr_sync u_sync (
      .aclk(clk_i), .aresetn(rst_n),
      .a_enable(1'b1), .a_incr(PHC_INCR_C), .a_adj(adj_w), .a_tod_wr(64'd0), .a_offset(step_w),
      .a_cmd_load(1'b0), .a_cmd_adjust(step_we_w), .a_cmd_snapshot(1'b0),
      .a_tod_rd(), .a_tod_rd_valid(),
      .a_pps_enable(1'b0), .a_pps_target_ns(64'd0), .a_pps_arm(1'b0), .a_pps_target_rd_ns(),
      .ts_clk(clk_i), .ts_resetn(rst_n),
      .t_enable(en_ts_w), .t_incr(incr_ts_w), .t_adj(adj_ts_w), .t_tod_wr(tod_ts_w), .t_cmd_load(load_ts_w),
      .t_offset(offset_ts_w), .t_cmd_adjust(adjust_ts_w), .t_cmd_snapshot(snap_ts_w),
      .t_tod_snapshot(snapshot_w), .t_tod_snapshot_valid(snapshot_v_w),
      .t_pps_enable(), .t_pps_target_ns(), .t_pps_arm(), .t_pps_target_live_ns(64'd0)
  );

  timestamp_counter u_phc (
      .clk(clk_i), .resetn(rst_n),
      .enable_i(en_ts_w), .incr_i(incr_ts_w), .adj_i(adj_ts_w), .tod_wr_i(tod_ts_w), .cmd_load_i(load_ts_w),
      .offset_i(offset_ts_w), .cmd_adjust_i(adjust_ts_w), .cmd_snapshot_i(snap_ts_w),
      .pps_enable_i(1'b0), .pps_target_ns_i(64'd0), .pps_arm_i(1'b0),
      .timestamp_out(phc_ns_o), .tod_snapshot_o(snapshot_w), .tod_snapshot_valid_o(snapshot_v_w),
      .pps_o(), .pps_target_ns_o()
  );
  assign phc_adj_o  = adj_ts_w;
  always_ff @(posedge clk_i) begin : step_taken
    phc_step_o <= rst_n & (adjust_ts_w | load_ts_w);
  end : step_taken

  //! the PHY's clocks as the guard sees them: a bit that changes, or stands still without a link
  logic tgl_r;
  always_ff @(posedge clk_i) begin : phy_clocks
    if (!rst_n)      tgl_r <= 1'b0;
    else if (link_i) tgl_r <= ~tgl_r;
  end : phy_clocks

  wire reinit_w, link_est_w, epi_start_w, epi_done_w, epi_busy_w, recov_req_w;
  KL_link_guard #(.DEAD_CYC_C(DEAD_CYC_P), .SETTLE_CYC_C(SETTLE_CYC_P)) u_guard (
      .clk_i, .rst_n,
      .rx_tgl_i(tgl_r), .tx_tgl_i(tgl_r), .act_tgl_i(1'b0),
      .dis_i(1'b0), .freeze_i(1'b0), .mode_hold_i(1'b0), .mode_grant_o(), .man_reinit_i(recov_req_w),
      .reinit_o(reinit_w), .eth_rst_o(eth_rst_o), .link_est_o(link_est_w), .stat_o(),
      .epi_start_o(epi_start_w), .epi_done_o(epi_done_w), .epi_busy_o(epi_busy_w)
  );

  wire        rec_valid_w, rec_kind_w, rec_abort_w, seal_ack_w;
  wire [11:0] rec_oidx_w;
  wire  [3:0] rec_gen_w, rec_type_w, seal_gen_w;
  wire [15:0] rec_seq_w;
  wire  [7:0] rec_delta_w;
  KL_gptp_gmii_launch u_launch (
      .eth_clk_i, .eth_rst_n(rst_n & ~eth_rst_o), .mii_i(1'b0),
      .gmii_tvalid_i, .gmii_tready_i(1'b1), .gmii_tdata_i,
      .dp_clk_i(clk_i), .dp_rst_n(rst_n),
      .rec_valid_o(rec_valid_w), .rec_kind_o(rec_kind_w), .rec_oidx_o(rec_oidx_w), .rec_gen_o(rec_gen_w),
      .rec_type_o(rec_type_w), .rec_seq_o(rec_seq_w), .rec_delta_o(rec_delta_w), .rec_abort_o(rec_abort_w),
      .seal_req_i(seal_req_o), .seal_gen_i(seal_gen_w), .seal_ack_o(seal_ack_w), .dbg_overrun_o()
  );

  wire disc_w;
  KL_gptp_shadow #(.CLK_HZ_P(CLK_HZ_P), .UCODE_HEX_P(UCODE_HEX_P)) u_plane (
      .clk_i, .rst_n, .mii_i(1'b0),
      .rx_tdata_i, .rx_tkeep_i, .rx_tvalid_i, .rx_tready_i(1'b1), .rx_tlast_i, .rx_tuser_i(1'b0),
      .phc_ns_i(phc_ns_o),
      .phc_en_eff_i(en_ts_w), .phc_incr_eff_ns_i(incr_ts_w), .phc_adj_eff_ns_i(adj_ts_w),
      .phc_load_eff_i(load_ts_w), .phc_adjust_eff_i(adjust_ts_w),
      .phc_adj_o(adj_w), .phc_step_we_o(step_we_w), .phc_step_o(step_w), .phc_slew_active_o(),
      .tx_tdata_o, .tx_tkeep_o, .tx_tvalid_o, .tx_tlast_o, .tx_tready_i(1'b1),
      .rec_valid_i(rec_valid_w), .rec_kind_i(rec_kind_w), .rec_oidx_i(rec_oidx_w), .rec_gen_i(rec_gen_w),
      .rec_type_i(rec_type_w), .rec_seq_i(rec_seq_w), .rec_delta_i(rec_delta_w), .rec_abort_i(rec_abort_w),
      .seal_req_o, .seal_gen_o(seal_gen_w), .seal_ack_i(seal_ack_w),
      .mac_reinit_i(reinit_w), .mac_eth_rst_i(eth_rst_o),
      .epi_start_i(epi_start_w), .epi_done_i(epi_done_w), .epi_busy_i(epi_busy_w), .epi_dis_i(1'b0),
      .recov_req_o(recov_req_w),
      .port_enabled_i(link_i & link_est_w),
      .pub_gm_id_o(gm_id_o), .pub_parent_id_o(), .pub_flags_o(flags_o), .pub_pdelay_ns_o(pdelay_ns_o),
      .pub_offset_ns_o(), .pub_offset_time_ns_o(), .pub_annq_o(), .pub_path_count_o(), .pub_path_o(),
      .pub_path_gen_o(), .pub_commit_o(),
      .pub_disc_o(disc_w),
      .dbg_tap_drop_o(tap_drop_o), .dbg_rx_drop_o(rx_drop_o), .dbg_ev_drop_o(ev_drop_o), .dbg_busy_o(),
      .dbg_rx_ts_o(), .dbg_tspush_v_o(arrival_v_o), .dbg_tspush_o(arrival_ns_o), .dbg_tspop_v_o(parse_v_o),
      .dbg_txts_lost_o(), .dbg_txts_disc_o(), .dbg_txts_barr_o(), .dbg_txts_stall_o(),
      .dbg_txts_phcl_o(), .dbg_txts_dirt_cyc_o(), .dbg_txts_state_o(), .dbg_txts_torn_o()
  );

  //! the stamps of the frames that left, where the engine takes them
  assign sent_v_o    = u_plane.eng_txts_valid_w & u_plane.eng_txts_ready_w;
  assign sent_type_o = u_plane.eng_txts_type_w;
  assign sent_seq_o  = u_plane.eng_txts_seq_w;
  assign sent_ns_o   = u_plane.eng_txts_ns_w;
  assign sent_ok_o   = u_plane.eng_txts_ok_w;

  KL_ptp_clock_validity #(.QTICK_CYC_P(CLK_HZ_P / 4), .FABRIC_GPTP_P(1'b1)) u_validity (
      .clk_i, .rst_n,
      .fabric_sync_ok_i(flags_o[3]), .fabric_as_cap_i(flags_o[2]), .fabric_disc_p_i(disc_w),
      .phc_load_p_i(1'b0), .phc_adj_p_i(step_we_w), .gm_id_i(gm_id_o),
      .ts_uncertain_o(tu_o), .as_capable_o(), .stat_o(), .tu_ivals_o()
  );
endmodule : tb_gptp_ab
