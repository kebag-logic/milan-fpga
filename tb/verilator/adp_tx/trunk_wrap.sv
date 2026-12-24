// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// The last two merges of milan_datapath's MAC TX trunk, ranked as the product
// ranks them (#1106), for sim_trunk.cpp: gptp_ctl_mux puts the gPTP plane
// (s_adp) above the control lane (s_data), and adp_tx_mux puts the class A
// lane (s_data) above that result (s_adp). The inner merge's output is a port
// too, so the harness can grade the boundaries it decides, and both merges
// keep the product's watchdog windows, whose verdicts are ports as well.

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

    input  wire [DATA_WIDTH-1:0] c_tdata,   //! control lane, after its IFG gasket
    input  wire [KEEP_WIDTH-1:0] c_tkeep,
    input  wire                  c_tvalid,
    input  wire                  c_tlast,
    output wire                  c_tready,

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

  adp_tx_arbiter #(.DATA_WIDTH(DATA_WIDTH), .HI_SRC_P(1'b1), .TO_LOG2_P(16)) gptp_ctl_mux (
    .clk_i (clk_i), .rst_n (rst_n), .recovery_i(1'b0),
    .s_data_tdata (c_tdata), .s_data_tkeep (c_tkeep),
    .s_data_tvalid(c_tvalid), .s_data_tlast (c_tlast), .s_data_tready(c_tready),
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
