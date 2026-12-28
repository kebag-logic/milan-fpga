/*
 * SPDX-FileCopyrightText: 2025 Oguz Kahraman <oguz.kahraman@kebag-logic.com>
 *
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * ptp_ts_top: a PTP clock with two ptp_ts_core, one for each direction, whose records leave on one stream.
 *
 * Author: Oguz Kahraman, 2025.
 *
 * Use: only benches build it, not the product. Clocks: gtx_clk and axis_clk must be the same clock, since the cores
 * read the counter without a crossing. How it works: doc/ptp_ts_top.md.
 */

`default_nettype none

module ptp_ts_top#(
  parameter int TDATA_WIDTH = 64,          //! bits of a beat of the frames
  parameter int TS_WIDTH = 64,             //! bits of a time
  parameter int INCR_WIDTH = 32,           //! bits of i_ptp_incr and i_ptp_adj
  parameter int FRAC_WIDTH = 24,           //! bits of the fraction among them
  parameter int METADATA_TDATA_WIDTH = 64, //! bits of a beat of the records; must be TDATA_WIDTH
  parameter bit BIG_ENDIAN = 0,            //! 0 = first byte of a frame in tdata[7:0]
  parameter bit [15:0] ETH_TYPE = 'h88F7  //! EtherType of the frames to time
)(

  //! clock of the counter
  input  wire gtx_clk,
  //! reset of the counter
  input  wire gtx_resetn,
  //! clock of the frames, the records and the control; the same clock as gtx_clk
  input  wire axis_clk,
  //! reset of everything in axis_clk
  input  wire axis_resetn,

  //! control of the counter, in axis_clk (REQ-PTP-01 to 04)
  input  wire                 i_ptp_enable,       //! 1 = the counter runs
  input  wire [INCR_WIDTH-1:0] i_ptp_incr,        //! ns added in each cycle, with FRAC_WIDTH bits of fraction
  input  wire [INCR_WIDTH-1:0] i_ptp_adj,         //! correction of it, signed, ns with the same fraction
  input  wire [TS_WIDTH-1:0]  i_ptp_tod_wr,       //! time to set, ns
  input  wire [TS_WIDTH-1:0]  i_ptp_offset,       //! step, signed, ns
  input  wire                 i_ptp_cmd_load,     //! one cycle: set the time
  input  wire                 i_ptp_cmd_adjust,   //! one cycle: do the step
  input  wire                 i_ptp_cmd_snapshot, //! one cycle: read the time
  input  wire [31:0]          i_ptp_ingress_lat,  //! ns taken off the times of received frames (REQ-PTP-06)
  input  wire [31:0]          i_ptp_egress_lat,   //! ns added to the times of sent frames (REQ-PTP-06)
  output wire [TS_WIDTH-1:0]  o_ptp_tod_rd,       //! the time read, ns
  output wire                 o_ptp_tod_rd_valid, //! one cycle: it is there
  output wire                 o_tx_ts_ready,      //! one cycle: the record of a sent frame is complete
  output wire [TS_WIDTH-1:0]  o_ptp_now,          //! the time now, in gtx_clk

  //! frames to send, in
  input  wire [TDATA_WIDTH-1:0] s_axis_tx_tdata,
  input  wire s_axis_tx_tvalid,
  output wire s_axis_tx_tready,
  input  wire s_axis_tx_tlast,
  input  wire [(TDATA_WIDTH/8)-1:0] s_axis_tx_tkeep,

  //! the same frames, out
  output wire [TDATA_WIDTH-1:0] m_axis_tx_tdata,
  output wire m_axis_tx_tvalid,
  input  wire m_axis_tx_tready,
  output wire m_axis_tx_tlast,
  output wire [(TDATA_WIDTH/8)-1:0] m_axis_tx_tkeep,

  //! received frames, in
  input  wire [TDATA_WIDTH-1:0] s_axis_rx_tdata,
  input  wire s_axis_rx_tvalid,
  output wire s_axis_rx_tready,
  input  wire s_axis_rx_tlast,
  input  wire [(TDATA_WIDTH/8)-1:0] s_axis_rx_tkeep,

  //! the same frames, out
  output wire [TDATA_WIDTH-1:0] m_axis_rx_tdata,
  output wire m_axis_rx_tvalid,
  input  wire m_axis_rx_tready,
  output wire m_axis_rx_tlast,
  output wire [(TDATA_WIDTH/8)-1:0] m_axis_rx_tkeep,

  //! records of both directions; ptp_ts_core has the format
  output wire [METADATA_TDATA_WIDTH-1:0] ts_m_axis_tdata,
  output wire ts_m_axis_tvalid,
  input  wire ts_m_axis_tready,
  output wire ts_m_axis_tlast,
  output wire [(METADATA_TDATA_WIDTH/8)-1:0] ts_m_axis_tkeep

);

  axi_stream_if #(.TDATA_WIDTH_P(TDATA_WIDTH)) s_axis_tx();
  axi_stream_if #(.TDATA_WIDTH_P(TDATA_WIDTH)) s_axis_rx();

  axi_stream_if #(.TDATA_WIDTH_P(TDATA_WIDTH)) m_axis_tx();
  axi_stream_if #(.TDATA_WIDTH_P(TDATA_WIDTH)) m_axis_rx();
  
  axi_stream_if #(.TDATA_WIDTH_P(METADATA_TDATA_WIDTH)) ts_m_axis_tx();
  axi_stream_if #(.TDATA_WIDTH_P(METADATA_TDATA_WIDTH)) ts_m_axis_rx();

  axi_stream_if #(.TDATA_WIDTH_P(METADATA_TDATA_WIDTH)) ts_tx_buffered();
  axi_stream_if #(.TDATA_WIDTH_P(METADATA_TDATA_WIDTH)) ts_rx_buffered();

  axi_stream_if #(.TDATA_WIDTH_P(METADATA_TDATA_WIDTH)) ts_switch_to_fifo();

  wire[TS_WIDTH-1:0] timestamp;

  // the control of the counter in gtx_clk
  wire                  ptp_enable_ts;
  wire [INCR_WIDTH-1:0] ptp_incr_ts;
  wire [INCR_WIDTH-1:0] ptp_adj_ts;
  wire [TS_WIDTH-1:0]   ptp_tod_wr_ts;
  wire                  ptp_cmd_load_ts;
  wire [TS_WIDTH-1:0]   ptp_offset_ts;
  wire                  ptp_cmd_adjust_ts;
  wire                  ptp_cmd_snapshot_ts;
  wire [TS_WIDTH-1:0]   ptp_tod_snapshot_ts;
  wire                  ptp_tod_snapshot_valid_ts;

  assign s_axis_tx.tdata = s_axis_tx_tdata;
  assign s_axis_tx.tvalid = s_axis_tx_tvalid;
  assign s_axis_tx_tready = s_axis_tx.tready;
  assign s_axis_tx.tlast = s_axis_tx_tlast;
  assign s_axis_tx.tkeep = s_axis_tx_tkeep;

  assign s_axis_rx.tdata = s_axis_rx_tdata;
  assign s_axis_rx.tvalid = s_axis_rx_tvalid;
  assign s_axis_rx_tready = s_axis_rx.tready;
  assign s_axis_rx.tlast = s_axis_rx_tlast;
  assign s_axis_rx.tkeep = s_axis_rx_tkeep;

  assign m_axis_tx_tdata = m_axis_tx.tdata;
  assign m_axis_tx_tvalid = m_axis_tx.tvalid;
  assign m_axis_tx.tready = m_axis_tx_tready;
  assign m_axis_tx_tlast = m_axis_tx.tlast;
  assign m_axis_tx_tkeep = m_axis_tx.tkeep;

  assign m_axis_rx_tdata = m_axis_rx.tdata;
  assign m_axis_rx_tvalid = m_axis_rx.tvalid;
  assign m_axis_rx.tready = m_axis_rx_tready;
  assign m_axis_rx_tlast = m_axis_rx.tlast;
  assign m_axis_rx_tkeep = m_axis_rx.tkeep;


  // ---- the clock ----

  ptp_csr_sync #(
    .TS_WIDTH(TS_WIDTH),
    .INCR_WIDTH(INCR_WIDTH)
  ) ptp_sync (
    .aclk           (axis_clk),
    .aresetn        (axis_resetn),
    .a_enable       (i_ptp_enable),
    .a_incr         (i_ptp_incr),
    .a_adj          (i_ptp_adj),
    .a_tod_wr       (i_ptp_tod_wr),
    .a_offset       (i_ptp_offset),
    .a_cmd_load     (i_ptp_cmd_load),
    .a_cmd_adjust   (i_ptp_cmd_adjust),
    .a_cmd_snapshot (i_ptp_cmd_snapshot),
    .a_tod_rd       (o_ptp_tod_rd),
    .a_tod_rd_valid (o_ptp_tod_rd_valid),
    // no PPS output here (#260)
    .a_pps_enable   (1'b0),
    .a_pps_target_ns   ('0),
    .a_pps_arm      (1'b0),
    .a_pps_target_rd_ns(),

    .ts_clk         (gtx_clk),
    .ts_resetn      (gtx_resetn),
    .t_enable       (ptp_enable_ts),
    .t_incr         (ptp_incr_ts),
    .t_adj          (ptp_adj_ts),
    .t_tod_wr       (ptp_tod_wr_ts),
    .t_cmd_load     (ptp_cmd_load_ts),
    .t_offset       (ptp_offset_ts),
    .t_cmd_adjust   (ptp_cmd_adjust_ts),
    .t_cmd_snapshot (ptp_cmd_snapshot_ts),
    .t_tod_snapshot       (ptp_tod_snapshot_ts),
    .t_tod_snapshot_valid (ptp_tod_snapshot_valid_ts),
    // no PPS output here (#260)
    .t_pps_enable         (),
    .t_pps_target_ns         (),
    .t_pps_arm            (),
    .t_pps_target_live_ns    ('0)
  );

  timestamp_counter #(
    .COUNTER_WIDTH(TS_WIDTH),
    .INCR_WIDTH(INCR_WIDTH),
    .FRAC_WIDTH(FRAC_WIDTH)
  )
  ts_counter(
    .clk(gtx_clk),
    .resetn(gtx_resetn),
    .enable_i(ptp_enable_ts),
    .incr_i(ptp_incr_ts),
    .adj_i(ptp_adj_ts),
    .tod_wr_i(ptp_tod_wr_ts),
    .cmd_load_i(ptp_cmd_load_ts),
    .offset_i(ptp_offset_ts),
    .cmd_adjust_i(ptp_cmd_adjust_ts),
    .cmd_snapshot_i(ptp_cmd_snapshot_ts),
    // no PPS output here (#260)
    .pps_enable_i(1'b0),
    .pps_target_ns_i('0),
    .pps_arm_i(1'b0),
    .timestamp_out(timestamp),
    .tod_snapshot_o(ptp_tod_snapshot_ts),
    .tod_snapshot_valid_o(ptp_tod_snapshot_valid_ts),
    // no PPS output here (#260)
    .pps_o(),
    .pps_target_ns_o()
  );

  // ---- one core for each direction ----
  ptp_ts_core #(
    .IS_TX(1),
    .TDATA_WIDTH(TDATA_WIDTH),
    .TS_WIDTH(TS_WIDTH),
    .METADATA_TDATA_WIDTH(TDATA_WIDTH),
    .BIG_ENDIAN(BIG_ENDIAN),
    .ETH_TYPE(ETH_TYPE)
  )
  ptp_ts_tx(
    .ts_src_clk(gtx_clk),
    .ts_src_resetn(gtx_resetn),

    .ts_dst_clk(axis_clk),
    .ts_dst_resetn(axis_resetn),
    .ts_in(timestamp),
    .lat_corr_i(i_ptp_egress_lat),

    .s_axis_tdata  (s_axis_tx.tdata),
    .s_axis_tvalid (s_axis_tx.tvalid),
    .s_axis_tready (s_axis_tx.tready),
    .s_axis_tlast  (s_axis_tx.tlast),
    .s_axis_tkeep  (s_axis_tx.tkeep),
    .m_axis_tdata  (m_axis_tx.tdata),
    .m_axis_tvalid (m_axis_tx.tvalid),
    .m_axis_tready (m_axis_tx.tready),
    .m_axis_tlast  (m_axis_tx.tlast),
    .m_axis_tkeep  (m_axis_tx.tkeep),
    .ts_m_axis_tdata  (ts_m_axis_tx.tdata),
    .ts_m_axis_tvalid (ts_m_axis_tx.tvalid),
    .ts_m_axis_tready (ts_m_axis_tx.tready),
    .ts_m_axis_tlast  (ts_m_axis_tx.tlast),
    .ts_m_axis_tkeep  (ts_m_axis_tx.tkeep)
  );

  ptp_ts_core #(
    .IS_TX(0),
    .TDATA_WIDTH(TDATA_WIDTH),
    .TS_WIDTH(TS_WIDTH),
    .METADATA_TDATA_WIDTH(TDATA_WIDTH),
    .BIG_ENDIAN(BIG_ENDIAN),
    .ETH_TYPE(ETH_TYPE)
  )
  ptp_ts_rx(
    .ts_src_clk(gtx_clk),
    .ts_src_resetn(gtx_resetn),

    .ts_dst_clk(axis_clk),
    .ts_dst_resetn(axis_resetn),
    .ts_in(timestamp),
    .lat_corr_i(i_ptp_ingress_lat),

    .s_axis_tdata  (s_axis_rx.tdata),
    .s_axis_tvalid (s_axis_rx.tvalid),
    .s_axis_tready (s_axis_rx.tready),
    .s_axis_tlast  (s_axis_rx.tlast),
    .s_axis_tkeep  (s_axis_rx.tkeep),
    .m_axis_tdata  (m_axis_rx.tdata),
    .m_axis_tvalid (m_axis_rx.tvalid),
    .m_axis_tready (m_axis_rx.tready),
    .m_axis_tlast  (m_axis_rx.tlast),
    .m_axis_tkeep  (m_axis_rx.tkeep),
    .ts_m_axis_tdata  (ts_m_axis_rx.tdata),
    .ts_m_axis_tvalid (ts_m_axis_rx.tvalid),
    .ts_m_axis_tready (ts_m_axis_rx.tready),
    .ts_m_axis_tlast  (ts_m_axis_rx.tlast),
    .ts_m_axis_tkeep  (ts_m_axis_rx.tkeep)
  );

  // the last beat of a record goes into tx_ts_buffer (REQ-PTP-04)
  logic tx_ts_ready_r;
  always_ff @(posedge axis_clk) begin : tx_ts_ready_pulse
    if (!axis_resetn)
      tx_ts_ready_r <= 1'b0;
    else
      tx_ts_ready_r <= ts_m_axis_tx.tvalid && ts_m_axis_tx.tready && ts_m_axis_tx.tlast;
  end
  assign o_tx_ts_ready = tx_ts_ready_r;

  // ---- a FIFO for each direction. DEPTH counts bytes: 16 are the two beats of one record ----
  axis_fifo #(
    .DEPTH(16),
    .DATA_WIDTH(METADATA_TDATA_WIDTH),
    .KEEP_ENABLE(1), .KEEP_WIDTH(METADATA_TDATA_WIDTH/8),
    .LAST_ENABLE(1), .ID_ENABLE(0), .DEST_ENABLE(0), .USER_ENABLE(0), .FRAME_FIFO(0)
  )
  tx_ts_buffer(
   .clk(axis_clk),
   .rst(~axis_resetn),

   .s_axis_tdata(ts_m_axis_tx.tdata),
   .s_axis_tkeep(ts_m_axis_tx.tkeep),
   .s_axis_tvalid(ts_m_axis_tx.tvalid),
   .s_axis_tready(ts_m_axis_tx.tready),
   .s_axis_tlast(ts_m_axis_tx.tlast),
   .s_axis_tid('0), .s_axis_tdest('0), .s_axis_tuser('0),

   .m_axis_tdata(ts_tx_buffered.tdata),
   .m_axis_tkeep(ts_tx_buffered.tkeep),
   .m_axis_tvalid(ts_tx_buffered.tvalid),
   .m_axis_tready(ts_tx_buffered.tready),
   .m_axis_tlast(ts_tx_buffered.tlast),
   .m_axis_tid(), .m_axis_tdest(), .m_axis_tuser(),

   .pause_req(1'b0), .pause_ack(),
   .status_depth(), .status_depth_commit(),
   .status_overflow(), .status_bad_frame(), .status_good_frame()
  );

  axis_fifo #(
    .DEPTH(16),
    .DATA_WIDTH(METADATA_TDATA_WIDTH),
    .KEEP_ENABLE(1), .KEEP_WIDTH(METADATA_TDATA_WIDTH/8),
    .LAST_ENABLE(1), .ID_ENABLE(0), .DEST_ENABLE(0), .USER_ENABLE(0), .FRAME_FIFO(0)
  )
  rx_ts_buffer(
   .clk(axis_clk),
   .rst(~axis_resetn),

   .s_axis_tdata(ts_m_axis_rx.tdata),
   .s_axis_tkeep(ts_m_axis_rx.tkeep),
   .s_axis_tvalid(ts_m_axis_rx.tvalid),
   .s_axis_tready(ts_m_axis_rx.tready),
   .s_axis_tlast(ts_m_axis_rx.tlast),
   .s_axis_tid('0), .s_axis_tdest('0), .s_axis_tuser('0),

   .m_axis_tdata(ts_rx_buffered.tdata),
   .m_axis_tkeep(ts_rx_buffered.tkeep),
   .m_axis_tvalid(ts_rx_buffered.tvalid),
   .m_axis_tready(ts_rx_buffered.tready),
   .m_axis_tlast(ts_rx_buffered.tlast),
   .m_axis_tid(), .m_axis_tdest(), .m_axis_tuser(),

   .pause_req(1'b0), .pause_ack(),
   .status_depth(), .status_depth_commit(),
   .status_overflow(), .status_bad_frame(), .status_good_frame()
  );

  // ---- both on one stream, record by record, in turn ----
  axis_mux_rr_2in_1out #(
  .TDATA_WIDTH(METADATA_TDATA_WIDTH)
  ) axis_tx_rx_ts_switch_rr(
    .clk(axis_clk),
    .rst_n(axis_resetn),

    .s0_tdata(ts_rx_buffered.tdata),
    .s0_tvalid(ts_rx_buffered.tvalid),
    .s0_tready(ts_rx_buffered.tready),
    .s0_tlast(ts_rx_buffered.tlast),
    .s0_tkeep(ts_rx_buffered.tkeep),

    .s1_tdata(ts_tx_buffered.tdata),
    .s1_tvalid(ts_tx_buffered.tvalid),
    .s1_tready(ts_tx_buffered.tready),
    .s1_tlast(ts_tx_buffered.tlast),
    .s1_tkeep(ts_tx_buffered.tkeep),

    .m_tdata(ts_switch_to_fifo.tdata),
    .m_tvalid(ts_switch_to_fifo.tvalid),
    .m_tready(ts_switch_to_fifo.tready),
    .m_tlast(ts_switch_to_fifo.tlast),
    .m_tkeep(ts_switch_to_fifo.tkeep)
);

  // ---- a FIFO for one record at the output ----
  axis_fifo #(
    .DEPTH(16),
    .DATA_WIDTH(METADATA_TDATA_WIDTH),
    .KEEP_ENABLE(1), .KEEP_WIDTH(METADATA_TDATA_WIDTH/8),
    .LAST_ENABLE(1), .ID_ENABLE(0), .DEST_ENABLE(0), .USER_ENABLE(0), .FRAME_FIFO(0)
  )
  ts_metadata_drain_fifo(
   .clk(axis_clk),
   .rst(~axis_resetn),

   .s_axis_tdata(ts_switch_to_fifo.tdata),
   .s_axis_tkeep(ts_switch_to_fifo.tkeep),
   .s_axis_tvalid(ts_switch_to_fifo.tvalid),
   .s_axis_tready(ts_switch_to_fifo.tready),
   .s_axis_tlast(ts_switch_to_fifo.tlast),
   .s_axis_tid('0), .s_axis_tdest('0), .s_axis_tuser('0),

   .m_axis_tdata(ts_m_axis_tdata),
   .m_axis_tkeep(ts_m_axis_tkeep),
   .m_axis_tvalid(ts_m_axis_tvalid),
   .m_axis_tready(ts_m_axis_tready),
   .m_axis_tlast(ts_m_axis_tlast),
   .m_axis_tid(), .m_axis_tdest(), .m_axis_tuser(),

   .pause_req(1'b0), .pause_ack(),
   .status_depth(), .status_depth_commit(),
   .status_overflow(), .status_bad_frame(), .status_good_frame()
  );


  assign o_ptp_now = timestamp;

endmodule

`default_nettype wire
