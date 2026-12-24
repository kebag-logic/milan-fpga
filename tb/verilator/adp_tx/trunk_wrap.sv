// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// The last two merges of milan_datapath's MAC TX trunk, ranked as the product
// ranks them (#1106), for sim_trunk.cpp: gptp_ctl_mux puts the gPTP plane
// (s_adp) above the control lane (s_data), and adp_tx_mux puts the class A
// lane (s_data) above that result (s_adp). The control lane enters as
// ctl_tx_mux's output and passes the product's frame FIFO (#1115) and IFG
// gasket first. The gasket's output and the inner merge's are ports too, so
// the harness can time the control lane's eligibility and grade the
// boundaries the inner merge decides, and both merges keep the product's
// watchdog windows, whose verdicts are ports as well.

`default_nettype none

module adp_tx_trunk #(
    parameter int DATA_WIDTH = 64,
    parameter int KEEP_WIDTH = DATA_WIDTH / 8
)(
    input  wire                  clk_i,
    input  wire                  rst_n,

    input  wire [DATA_WIDTH-1:0] a_tdata,   //! class A lane (AAF and CRF)
    input  wire [KEEP_WIDTH-1:0] a_tkeep,
    input  wire                  a_tvalid,
    input  wire                  a_tlast,
    output wire                  a_tready,

    input  wire [DATA_WIDTH-1:0] g_tdata,   //! gPTP plane
    input  wire [KEEP_WIDTH-1:0] g_tkeep,
    input  wire                  g_tvalid,
    input  wire                  g_tlast,
    output wire                  g_tready,

    input  wire [DATA_WIDTH-1:0] c_tdata,   //! control lane, ctl_tx_mux's output
    input  wire [KEEP_WIDTH-1:0] c_tkeep,
    input  wire                  c_tvalid,
    input  wire                  c_tlast,
    output wire                  c_tready,

    output wire [DATA_WIDTH-1:0] cg_tdata,  //! the gasket's output, observed
    output wire                  cg_tvalid,

    output wire [DATA_WIDTH-1:0] gc_tdata,  //! gptp_ctl_mux's output, observed
    output wire                  gc_tvalid,
    output wire                  gc_tready,

    output wire [DATA_WIDTH-1:0] m_tdata,   //! to the MAC
    output wire [KEEP_WIDTH-1:0] m_tkeep,
    output wire                  m_tvalid,
    output wire                  m_tlast,
    input  wire                  m_tready,

    output wire                  gc_abort_o, //! gptp_ctl_mux's watchdog verdicts
    output wire                  gc_stall_o,
    output wire                  m_abort_o,  //! adp_tx_mux's
    output wire                  m_stall_o
);

  wire [KEEP_WIDTH-1:0] gc_tkeep;
  wire                  gc_tlast;

  //! the control lane's frame FIFO and IFG gasket, as milan_datapath builds
  //! them (256 beats, whole frames; 512 idle cycles after each frame). The
  //! product carries a beat's highest lane in tuser; keep serves here
  wire [DATA_WIDTH-1:0] cf_tdata;
  wire [KEEP_WIDTH-1:0] cf_tkeep, cg_tkeep;
  wire                  cf_tvalid, cf_tlast, cf_tready, cg_tlast, cg_tready;
  axis_fifo #(
    .DEPTH (256 * KEEP_WIDTH), .DATA_WIDTH (DATA_WIDTH), .KEEP_ENABLE (1), .KEEP_WIDTH (KEEP_WIDTH),
    .LAST_ENABLE (1), .ID_ENABLE (0), .DEST_ENABLE (0), .USER_ENABLE (0), .FRAME_FIFO (1),
    .DROP_OVERSIZE_FRAME (1), .DROP_BAD_FRAME (0), .DROP_WHEN_FULL (0)
  ) ctl_tx_fifo (
    .clk (clk_i), .rst (~rst_n),
    .s_axis_tdata (c_tdata), .s_axis_tkeep (c_tkeep), .s_axis_tvalid (c_tvalid),
    .s_axis_tready (c_tready), .s_axis_tlast (c_tlast),
    .s_axis_tid ('0), .s_axis_tdest ('0), .s_axis_tuser ('0),
    .m_axis_tdata (cf_tdata), .m_axis_tkeep (cf_tkeep), .m_axis_tvalid (cf_tvalid),
    .m_axis_tready (cf_tready), .m_axis_tlast (cf_tlast),
    .m_axis_tid (), .m_axis_tdest (), .m_axis_tuser (),
    .status_depth (), .status_depth_commit (), .status_overflow (), .status_bad_frame (),
    .status_good_frame (), .pause_req (1'b0), .pause_ack ()
  );
  tx_ifg_gasket #(.DATA_WIDTH(DATA_WIDTH), .GAP_CYCLES(512)) ctl_ifg (
    .clk_i (clk_i), .rst_n (rst_n),
    .s_tdata (cf_tdata), .s_tkeep (cf_tkeep),
    .s_tvalid(cf_tvalid), .s_tlast (cf_tlast), .s_tready(cf_tready),
    .m_tdata (cg_tdata), .m_tkeep (cg_tkeep),
    .m_tvalid(cg_tvalid), .m_tlast (cg_tlast), .m_tready(cg_tready)
  );

  adp_tx_arbiter #(.DATA_WIDTH(DATA_WIDTH), .HI_SRC_P(1'b1), .TO_LOG2_P(16)) gptp_ctl_mux (
    .clk_i (clk_i), .rst_n (rst_n), .recovery_i(1'b0),
    .s_data_tdata (cg_tdata), .s_data_tkeep (cg_tkeep),
    .s_data_tvalid(cg_tvalid), .s_data_tlast (cg_tlast), .s_data_tready(cg_tready),
    .s_adp_tdata (g_tdata), .s_adp_tkeep (g_tkeep),
    .s_adp_tvalid(g_tvalid), .s_adp_tlast (g_tlast), .s_adp_tready(g_tready),
    .m_tdata (gc_tdata), .m_tkeep (gc_tkeep),
    .m_tvalid(gc_tvalid), .m_tlast (gc_tlast), .m_tready(gc_tready),
    .diag_locked_o(), .abort_evt_o(gc_abort_o), .stall_evt_o(gc_stall_o)
  );

  adp_tx_arbiter #(.DATA_WIDTH(DATA_WIDTH), .HI_SRC_P(1'b0), .TO_LOG2_P(17)) adp_tx_mux (
    .clk_i (clk_i), .rst_n (rst_n), .recovery_i(1'b0),
    .s_data_tdata (a_tdata), .s_data_tkeep (a_tkeep),
    .s_data_tvalid(a_tvalid), .s_data_tlast (a_tlast), .s_data_tready(a_tready),
    .s_adp_tdata (gc_tdata), .s_adp_tkeep (gc_tkeep),
    .s_adp_tvalid(gc_tvalid), .s_adp_tlast (gc_tlast), .s_adp_tready(gc_tready),
    .m_tdata (m_tdata), .m_tkeep (m_tkeep),
    .m_tvalid(m_tvalid), .m_tlast (m_tlast), .m_tready(m_tready),
    .diag_locked_o(), .abort_evt_o(m_abort_o), .stall_evt_o(m_stall_o)
  );

endmodule

`default_nettype wire
