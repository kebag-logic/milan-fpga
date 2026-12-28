// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// torn_wrap.sv - the last two merges of milan_datapath's transmit trunk and the
// MAC's lower-frame gate between them, wired as milan_datapath wires them
// (#1137), for sim_torn.cpp: gptp_ctl_mux (gPTP over the control lane; in the
// guard's reset its stall verdict is paused and its abort still timed; it
// never drains after an abort), KL_mac_tx_gate (closed through the guard's
// reset and a flushed frame's discard, dropping what the MAC's input crossing
// takes in its own reset, forgetting only while both MAC sides are in reset,
// closed after a reset of one side until it does) and adp_tx_mux (class A
// over the lower lane, gated; its stall verdict paused, and draining, only on
// the switching build). SWITCH_P is GPTP_MII_SWITCH_P: 1 for the gmii_mii boundary, which
// discards a flushed frame's suffix, 0 for the fixed-rate crossing.
`default_nettype none
module adp_tx_torn #(
    parameter bit SWITCH_P   = 1'b0,
    parameter int GC_TO_P    = 18,
    parameter int M_TO_P     = 19,
    parameter bit GC_DRAIN_P = 1'b0,
    parameter int GATE_TO_P  = 5500,
    parameter int GATE_CNT_P = 140
) (
    input  wire        clk_i,
    input  wire        rst_n,
    input  wire [63:0] a_tdata, input wire a_tvalid, input wire a_tlast, output wire a_tready,  //! class A
    input  wire [63:0] g_tdata, input wire g_tvalid, input wire g_tlast, output wire g_tready,  //! gPTP
    input  wire [63:0] c_tdata, input wire c_tvalid, input wire c_tlast, output wire c_tready,  //! control
    output wire [63:0] m_tdata, output wire m_tvalid, output wire m_tlast, input wire m_tready,  //! the MAC port
    input  wire        reinit_i,         //! the link guard's reset (linkg_reinit_w)
    input  wire        eth_rst_i,        //! its eth-side reset (linkg_eth_rst_w)
    input  wire        xing_rst_i,       //! the MAC's input crossing in reset (i_mac_tx_xing_rst)
    input  wire        discard_i,        //! the boundary discards a flushed frame's suffix (i_mac_tx_discard)
    input  wire        mac_txend_tgl_i,  //! the MAC's frame-end toggle
    output wire        gc_abort_o, output wire gc_stall_o, output wire gc_locked_o,
    output wire        m_abort_o,  output wire m_stall_o,  output wire m_locked_o,
    output wire        gate_open_o, output wire gate_to_o, output wire gate_stuck_o,
    output wire        gc_drain_o        //! GC_DRAIN_P as built, for the product's row (sim_torn.cpp, S)
);
  assign gc_drain_o = GC_DRAIN_P;
  wire [63:0] gc_tdata;
  wire [7:0]  gc_tkeep, m_tkeep;
  wire        gc_tvalid, gc_tlast, gc_tready, lo_last_w;
  wire        discard_w = SWITCH_P & discard_i;

  adp_tx_arbiter #(.DATA_WIDTH(64), .HI_SRC_P(1'b1), .DRAIN_ABORT_P(GC_DRAIN_P), .TO_LOG2_P(GC_TO_P)) gptp_ctl_mux (
    .clk_i (clk_i), .rst_n (rst_n), .recovery_i(reinit_i), .lo_open_i(1'b1), .lo_last_o(),
    .s_data_tdata (c_tdata), .s_data_tkeep (8'hFF), .s_data_tvalid(c_tvalid), .s_data_tlast (c_tlast),
    .s_data_tready(c_tready),
    .s_adp_tdata  (g_tdata), .s_adp_tkeep  (8'hFF), .s_adp_tvalid (g_tvalid), .s_adp_tlast  (g_tlast),
    .s_adp_tready (g_tready),
    .m_tdata (gc_tdata), .m_tkeep (gc_tkeep), .m_tvalid (gc_tvalid), .m_tlast (gc_tlast), .m_tready (gc_tready),
    .diag_locked_o(gc_locked_o), .abort_evt_o(gc_abort_o), .stall_evt_o(gc_stall_o)
  );

  wire gate_recovery_w = reinit_i | discard_w;
  KL_mac_tx_gate #(.TO_CYC_P(GATE_TO_P), .CNT_MAX_P(GATE_CNT_P)) mac_gate (
    .clk_i (clk_i), .rst_n (rst_n),
    .mac_took_i (m_tvalid & m_tready & m_tlast & ~discard_w), .mac_took_lo_i (lo_last_w),
    .mac_txend_tgl_i (mac_txend_tgl_i),
    .recovery_i (gate_recovery_w), .drop_i (gate_recovery_w | xing_rst_i), .forget_i (reinit_i & eth_rst_i),
    .reinit_i (reinit_i),
    .open_o (gate_open_o), .to_evt_o (gate_to_o), .stuck_o (gate_stuck_o)
  );

  adp_tx_arbiter #(.DATA_WIDTH(64), .HI_SRC_P(1'b0), .DRAIN_ABORT_P(SWITCH_P), .TO_LOG2_P(M_TO_P)) adp_tx_mux (
    .clk_i (clk_i), .rst_n (rst_n), .recovery_i(SWITCH_P && reinit_i), .lo_open_i(gate_open_o),
    .lo_last_o(lo_last_w),
    .s_data_tdata (a_tdata),  .s_data_tkeep (8'hFF),    .s_data_tvalid(a_tvalid),  .s_data_tlast (a_tlast),
    .s_data_tready(a_tready),
    .s_adp_tdata  (gc_tdata), .s_adp_tkeep  (gc_tkeep), .s_adp_tvalid (gc_tvalid), .s_adp_tlast  (gc_tlast),
    .s_adp_tready (gc_tready),
    .m_tdata (m_tdata), .m_tkeep (m_tkeep), .m_tvalid (m_tvalid), .m_tlast (m_tlast), .m_tready (m_tready),
    .diag_locked_o(m_locked_o), .abort_evt_o(m_abort_o), .stall_evt_o(m_stall_o)
  );
endmodule
`default_nettype wire
