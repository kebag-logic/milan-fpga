/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
//---------------------------------------------------------------------------//
/*
------------------------------------------------------------------------------
  File        : KL_ctrl_if.sv
  Description : ONE AVB INTERFACE BEYOND THE FIRST, its time and its control
                frames, for the split placement with gPTP in firmware at the
                shapes that ship two interfaces (#962; docs/design/SECOND_MAC.md,
                design (a), the decision of 2026-11-29). Milan v1.2 8.3.4 runs one
                gPTP time-aware end station an AVB interface, so the interface has
                what interface 0 has in milan_datapath's g_gptp_sw arm, wired the
                same way and nothing else:
                  - its PHC: ptp_csr_sync from its own CSR PTP block (milan_csr's
                    second block, PTP1_P) and timestamp_counter, PPS pruned;
                  - its timestamp unit, KL_gptp_tsu, on the PHC's own effective
                    controls, fed by its MAC's receive stream and its launch
                    observer's records (KL_gptp_gmii_launch, in the SoC's MAC);
                  - its control tap, KL_ctrl_split with the gptp trailer, whose
                    receive side observes its MAC's receive stream (input only:
                    the tap never stalls the MAC) and whose transmit lane drives
                    its MAC directly: no stream, filter or gate shares that MAC.
                No media stream runs on this interface; the stream engines'
                redundancy is later work. The interface's time is an output for
                its future consumers.
  Spec refs   : Milan v1.2 8.3.4; IEEE Std 802.1AS-2020 11.3.9, 8.4.3;
                docs/design/GPTP_SOFTWARE.md; docs/design/SECOND_MAC.md
  Company     : Kebag Logic
  Project     : Milan AVB endstation
------------------------------------------------------------------------------
*/
//---------------------------------------------------------------------------//
`default_nettype none

module KL_ctrl_if #(
    parameter int unsigned TDATA_WIDTH_P       = 64,
    //! the timestamp unit's terms, as milan_datapath passes interface 0's
    parameter int unsigned ETH_TICK_NS_P       = 8,
    parameter int unsigned ETH_CYC_PER_OCTET_P = 1,
    parameter int unsigned DP_TICK_NS_P        = 20,
    parameter int unsigned PHC_CLK_HZ_P        = 50_000_000,
    parameter int unsigned INGRESS_LAT_NS_P    = 0,
    parameter int unsigned EGRESS_LAT_NS_P     = 0
) (
    input  wire                       clk_i,      //! the datapath's clock (axis_clk)
    input  wire                       rst_n,
    input  wire                       ts_clk_i,   //! the PHC's clock (gtx_clk, the same clock in every build)
    input  wire                       ts_rst_n,
    //! ---- the CSR's second PTP block, in clk_i
    input  wire                       ptp_enable_i,
    input  wire [31:0]                ptp_incr_i,
    input  wire [31:0]                ptp_adj_i,
    input  wire [63:0]                ptp_tod_wr_i,
    input  wire [63:0]                ptp_offset_i,
    input  wire                       ptp_cmd_load_i,
    input  wire                       ptp_cmd_adjust_i,
    input  wire                       ptp_cmd_snapshot_i,
    output wire [63:0]                ptp_tod_rd_o,
    output wire                       ptp_tod_rd_valid_o,
    //! ---- the interface's MAC
    input  wire [TDATA_WIDTH_P-1:0]   s_axis_rx_tdata,
    input  wire [TDATA_WIDTH_P/8-1:0] s_axis_rx_tkeep,
    input  wire                       s_axis_rx_tvalid,
    input  wire                       s_axis_rx_tlast,
    output wire                       s_axis_rx_tready,
    output wire [TDATA_WIDTH_P-1:0]   m_axis_tx_tdata,
    output wire [TDATA_WIDTH_P/8-1:0] m_axis_tx_tkeep,
    output wire                       m_axis_tx_tvalid,
    output wire                       m_axis_tx_tlast,
    input  wire                       m_axis_tx_tready,
    //! ---- its launch observer's records, already in clk_i, and the seal
    input  wire                       rec_valid_i,
    input  wire                       rec_kind_i,
    input  wire [11:0]                rec_oidx_i,
    input  wire [3:0]                 rec_gen_i,
    input  wire [3:0]                 rec_type_i,
    input  wire [15:0]                rec_seq_i,
    input  wire [7:0]                 rec_delta_i,
    input  wire                       rec_abort_i,
    output wire                       seal_req_o,
    output wire [3:0]                 seal_gen_o,
    input  wire                       seal_ack_i,
    //! ---- the mailbox's side of the interface (KL_mbx_cdc's datapath half)
    output wire                       ctl_rx_valid_o,
    output wire [7:0]                 ctl_rx_data_o,
    output wire                       ctl_rx_last_o,
    input  wire                       ctl_rx_ready_i,
    input  wire                       ctl_tx_valid_i,
    input  wire [7:0]                 ctl_tx_data_i,
    input  wire                       ctl_tx_last_i,
    output wire                       ctl_tx_ready_o,
    output wire                       ts_valid_o,
    output wire [85:0]                ts_data_o,
    input  wire                       ts_take_p_i,
    //! ---- the interface's time, and counters
    output wire [63:0]                phc_ns_o,
    output wire [15:0]                dbg_ts_drop_o,
    output wire [15:0]                dbg_ts_lost_o,
    output wire [15:0]                dbg_rx_frames_o,
    output wire [7:0]                 dbg_rx_drops_o,
    output wire [15:0]                dbg_tx_frames_o
);

  // ---- the PHC: the CSR crossing and the counter (milan_datapath's ptp_sync and ts_counter)
  wire        t_en, t_load, t_adjust, t_snap, t_snap_v;
  wire [31:0] t_incr, t_adj;
  wire [63:0] t_tod_wr, t_offset, t_snap_ns;
  ptp_csr_sync #(.TS_WIDTH(64), .INCR_WIDTH(32), .PPS_P(1'b0)) u_ptp_sync (
    .aclk (clk_i), .aresetn (rst_n),
    .a_enable (ptp_enable_i), .a_incr (ptp_incr_i), .a_adj (ptp_adj_i), .a_tod_wr (ptp_tod_wr_i),
    .a_offset (ptp_offset_i), .a_cmd_load (ptp_cmd_load_i), .a_cmd_adjust (ptp_cmd_adjust_i),
    .a_cmd_snapshot (ptp_cmd_snapshot_i), .a_tod_rd (ptp_tod_rd_o), .a_tod_rd_valid (ptp_tod_rd_valid_o),
    .a_pps_enable (1'b0), .a_pps_target_ns (64'd0), .a_pps_arm (1'b0), .a_pps_target_rd_ns (),
    .ts_clk (ts_clk_i), .ts_resetn (ts_rst_n),
    .t_enable (t_en), .t_incr (t_incr), .t_adj (t_adj), .t_tod_wr (t_tod_wr), .t_cmd_load (t_load),
    .t_offset (t_offset), .t_cmd_adjust (t_adjust), .t_cmd_snapshot (t_snap),
    .t_tod_snapshot (t_snap_ns), .t_tod_snapshot_valid (t_snap_v),
    .t_pps_enable (), .t_pps_target_ns (), .t_pps_arm (), .t_pps_target_live_ns (64'd0));

  //! the sign in a declaration, not a cast in a port connection (CODE_QUALITY Rule 4)
  wire signed [31:0] t_adj_s    = t_adj;
  wire signed [63:0] t_offset_s = t_offset;
  wire [63:0]        phc_w;
  timestamp_counter #(.COUNTER_WIDTH(64), .INCR_WIDTH(32), .FRAC_WIDTH(24), .PPS_P(1'b0)) u_phc (
    .clk (ts_clk_i), .resetn (ts_rst_n), .enable_i (t_en), .incr_i (t_incr), .adj_i (t_adj_s),
    .tod_wr_i (t_tod_wr), .cmd_load_i (t_load), .offset_i (t_offset_s), .cmd_adjust_i (t_adjust),
    .cmd_snapshot_i (t_snap), .pps_enable_i (1'b0), .pps_target_ns_i (64'd0), .pps_arm_i (1'b0),
    .timestamp_out (phc_w), .tod_snapshot_o (t_snap_ns), .tod_snapshot_valid_o (t_snap_v), .pps_o (),
    .pps_target_ns_o ());
  assign phc_ns_o = phc_w;

  // ---- the timestamp unit, on the PHC's own effective controls (milan_datapath's u_gptp_tsu)
  wire [63:0] rx_stamp_w;
  wire        rx_event_w;
  KL_gptp_tsu #(
      .TDATA_WIDTH_P      (TDATA_WIDTH_P),
      .ETH_TICK_NS_P      (ETH_TICK_NS_P),
      .ETH_CYC_PER_OCTET_P(ETH_CYC_PER_OCTET_P),
      .DP_TICK_NS_P       (DP_TICK_NS_P),
      .TXTS_DELTA_EXP_P   (45 * ETH_CYC_PER_OCTET_P),
      .PHC_CLK_HZ_P       (PHC_CLK_HZ_P),
      .INGRESS_LAT_NS_P   (INGRESS_LAT_NS_P),
      .EGRESS_LAT_NS_P    (EGRESS_LAT_NS_P)
  ) u_tsu (
      .clk_i, .rst_n,
      .rx_tdata_i (s_axis_rx_tdata), .rx_tkeep_i (s_axis_rx_tkeep), .rx_tvalid_i (s_axis_rx_tvalid),
      .rx_tready_i (1'b1), .rx_tlast_i (s_axis_rx_tlast),
      .phc_ns_i (phc_w), .phc_en_eff_i (t_en), .phc_incr_eff_ns_i (t_incr), .phc_adj_eff_ns_i (t_adj_s),
      .phc_load_eff_i (t_load), .phc_adjust_eff_i (t_adjust),
      .rec_valid_i, .rec_kind_i, .rec_oidx_i, .rec_gen_i, .rec_type_i, .rec_seq_i, .rec_delta_i, .rec_abort_i,
      .seal_req_o, .seal_gen_o, .seal_ack_i,
      .rx_stamp_o (rx_stamp_w), .rx_event_o (rx_event_w),
      .ts_valid_o, .ts_data_o, .ts_take_p_i,
      .dbg_drop_o (dbg_ts_drop_o), .dbg_lost_o (dbg_ts_lost_o));

  // ---- the control tap: observes the MAC's receive stream, drives its transmit stream
  assign s_axis_rx_tready = 1'b1;
  KL_ctrl_split #(.TDATA_WIDTH_P(TDATA_WIDTH_P), .GPTP_P(1'b1)) u_tap (
    .clk_i, .rst_n,
    .rx_tdata_i (s_axis_rx_tdata), .rx_tkeep_i (s_axis_rx_tkeep), .rx_tvalid_i (s_axis_rx_tvalid),
    .rx_tready_i (1'b1), .rx_tlast_i (s_axis_rx_tlast),
    .rx_stamp_i (rx_stamp_w), .rx_event_i (rx_event_w),
    .rx_valid_o (ctl_rx_valid_o), .rx_data_o (ctl_rx_data_o), .rx_last_o (ctl_rx_last_o),
    .rx_ready_i (ctl_rx_ready_i),
    .tx_valid_i (ctl_tx_valid_i), .tx_data_i (ctl_tx_data_i), .tx_last_i (ctl_tx_last_i),
    .tx_ready_o (ctl_tx_ready_o),
    .m_axis_tx_tdata (m_axis_tx_tdata), .m_axis_tx_tkeep (m_axis_tx_tkeep), .m_axis_tx_tvalid (m_axis_tx_tvalid),
    .m_axis_tx_tlast (m_axis_tx_tlast), .m_axis_tx_tready (m_axis_tx_tready),
    .rx_frames_o (dbg_rx_frames_o), .rx_drops_o (dbg_rx_drops_o), .tx_frames_o (dbg_tx_frames_o));

endmodule

`default_nettype wire
