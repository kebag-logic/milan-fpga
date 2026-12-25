// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// milan_datapath's MAC TX trunk from the control merge down, ranked as the
// product ranks it (#1106), for sim_trunk.cpp: ctl_tx_mux puts the protocol
// processor's stream (s_data) above the fabric MAAP lane (s_adp); the
// control lane then passes the product's frame FIFO (KL_ctl_tx_fifo, #1115)
// and IFG gasket; gptp_ctl_mux puts the gPTP plane (s_adp) above the control
// lane (s_data), and adp_tx_mux puts the class A lane (s_data) above that
// result (s_adp). The gasket's output and the inner merge's are ports too, so
// the harness can time the control lane's eligibility and grade the
// boundaries the inner merge decides. Each merge's watchdog window is a
// parameter the harness reads back from a port and checks against the
// product's, and every verdict is a port as well. GATE_P = 1 puts the
// product's lower-frame gate (KL_mac_tx_gate, #1118) on adp_tx_mux's lower
// lane, counted from the frame-end toggle the harness's MAC model flips and
// resynchronised by the recovery the harness drives. Its timeout and count
// top are derived as milan_datapath derives them, from the image's MAC
// figures (the Makefile takes them from the builder's statement of each
// shipping image, gate_export.py); sim_trunk.cpp requires the three
// expressions to read as milan_datapath's.

`default_nettype none

module adp_tx_trunk #(
    parameter int DATA_WIDTH = 64,
    parameter int KEEP_WIDTH = DATA_WIDTH / 8,
    //! the windows, log2 cycles, and the gap, as milan_datapath builds them
    parameter int CT_TO_P    = 18,   //! ctl_tx_mux
    parameter int GC_TO_P    = 18,   //! gptp_ctl_mux
    parameter int M_TO_P     = 19,   //! adp_tx_mux
    parameter int GAP_P      = 512,  //! CTL_IFG_GAP_CYCLES_P
    parameter bit GATE_P     = 1'b1, //! MAC_GATE_P
    //! the image's datapath clock and MAC figures, by milan_datapath's names
    parameter int unsigned MILAN_CLK_FREQ_HZ      = 50_000_000,
    parameter int          REBOOT_MAC_TX_OCTETS_P = 11_656,
    parameter int          REBOOT_MAC_MIN_MBPS_P  = 1000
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

    input  wire [DATA_WIDTH-1:0] c_tdata,   //! the protocol processor's packed TX
    input  wire [KEEP_WIDTH-1:0] c_tkeep,
    input  wire                  c_tvalid,
    input  wire                  c_tlast,
    output wire                  c_tready,

    input  wire [DATA_WIDTH-1:0] q_tdata,   //! the fabric MAAP lane
    input  wire [KEEP_WIDTH-1:0] q_tkeep,
    input  wire                  q_tvalid,
    input  wire                  q_tlast,
    output wire                  q_tready,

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

    output wire                  ct_abort_o, //! ctl_tx_mux's watchdog verdicts
    output wire                  ct_stall_o,
    output wire                  gc_abort_o, //! gptp_ctl_mux's
    output wire                  gc_stall_o,
    output wire                  m_abort_o,  //! adp_tx_mux's
    output wire                  m_stall_o,
    output wire                  overflow_o, //! the frame FIFO dropped a frame (lane 5's abort)
    output wire [8:0]            depth_o,    //! the frame FIFO's held beats

    output wire [7:0]            ct_to_o,    //! the windows and the gap built
    output wire [7:0]            gc_to_o,
    output wire [7:0]            m_to_o,
    output wire [15:0]           gap_o,

    //! the MAC flips it on the last octet of every frame it sends
    input  wire                  mac_txend_tgl_i,
    input  wire                  recovery_i,  //! the link guard's reset, the MAC flushed
    output wire                  gate_open_o, //! KL_mac_tx_gate's verdict, observed
    output wire                  gate_to_o,
    output wire                  gate_stuck_o,
    output wire [31:0]           gate_to_cyc_o,  //! the timeout and count top built
    output wire [15:0]           gate_cnt_max_o,
    output wire [15:0]           min_mbps_o      //! the image's slowest MAC rate
);

  localparam int unsigned MAC_GATE_FRAME_OCTETS_C = 2_000 + 8 + 12;
  localparam int unsigned MAC_GATE_TO_US_C  =
      (REBOOT_MAC_TX_OCTETS_P + MAC_GATE_FRAME_OCTETS_C) * 8 / REBOOT_MAC_MIN_MBPS_P + 1;
  localparam int unsigned MAC_GATE_TO_CYC_C =
      int'((longint'(MILAN_CLK_FREQ_HZ) * MAC_GATE_TO_US_C + 999_999) / 1_000_000);
  localparam int unsigned MAC_GATE_CNT_MAX_C = REBOOT_MAC_TX_OCTETS_P / 84 + 2;
  assign gate_to_cyc_o  = 32'(MAC_GATE_TO_CYC_C);
  assign gate_cnt_max_o = 16'(MAC_GATE_CNT_MAX_C);
  assign min_mbps_o     = 16'(REBOOT_MAC_MIN_MBPS_P);

  assign ct_to_o = 8'(CT_TO_P);
  assign gc_to_o = 8'(GC_TO_P);
  assign m_to_o  = 8'(M_TO_P);
  assign gap_o   = 16'(GAP_P);

  wire [DATA_WIDTH-1:0] ch_tdata, cf_tdata;
  wire [KEEP_WIDTH-1:0] ch_tkeep, cf_tkeep, cg_tkeep, gc_tkeep;
  wire                  ch_tvalid, ch_tlast, ch_tready;
  wire                  cf_tvalid, cf_tlast, cf_tready, cg_tlast, cg_tready, gc_tlast;

  adp_tx_arbiter #(.DATA_WIDTH(DATA_WIDTH), .HI_SRC_P(1'b0), .TO_LOG2_P(CT_TO_P)) ctl_tx_mux (
    .clk_i (clk_i), .rst_n (rst_n), .recovery_i(1'b0), .lo_open_i(1'b1), .lo_last_o(),
    .s_data_tdata (c_tdata), .s_data_tkeep (c_tkeep),
    .s_data_tvalid(c_tvalid), .s_data_tlast (c_tlast), .s_data_tready(c_tready),
    .s_adp_tdata (q_tdata), .s_adp_tkeep (q_tkeep),
    .s_adp_tvalid(q_tvalid), .s_adp_tlast (q_tlast), .s_adp_tready(q_tready),
    .m_tdata (ch_tdata), .m_tkeep (ch_tkeep),
    .m_tvalid(ch_tvalid), .m_tlast (ch_tlast), .m_tready(ch_tready),
    .diag_locked_o(), .abort_evt_o(ct_abort_o), .stall_evt_o(ct_stall_o)
  );

  KL_ctl_tx_fifo #(.DATA_WIDTH(DATA_WIDTH), .BEATS_P(256)) ctl_tx_fifo (
    .clk_i (clk_i), .rst_n (rst_n),
    .s_tdata (ch_tdata), .s_tkeep (ch_tkeep),
    .s_tvalid(ch_tvalid), .s_tlast (ch_tlast), .s_tready(ch_tready),
    .m_tdata (cf_tdata), .m_tkeep (cf_tkeep),
    .m_tvalid(cf_tvalid), .m_tlast (cf_tlast), .m_tready(cf_tready),
    .depth_o (depth_o), .overflow_o(overflow_o)
  );

  tx_ifg_gasket #(.DATA_WIDTH(DATA_WIDTH), .GAP_CYCLES(GAP_P)) ctl_ifg (
    .clk_i (clk_i), .rst_n (rst_n),
    .s_tdata (cf_tdata), .s_tkeep (cf_tkeep),
    .s_tvalid(cf_tvalid), .s_tlast (cf_tlast), .s_tready(cf_tready),
    .m_tdata (cg_tdata), .m_tkeep (cg_tkeep),
    .m_tvalid(cg_tvalid), .m_tlast (cg_tlast), .m_tready(cg_tready)
  );

  adp_tx_arbiter #(.DATA_WIDTH(DATA_WIDTH), .HI_SRC_P(1'b1), .TO_LOG2_P(GC_TO_P)) gptp_ctl_mux (
    .clk_i (clk_i), .rst_n (rst_n), .recovery_i(1'b0), .lo_open_i(1'b1), .lo_last_o(),
    .s_data_tdata (cg_tdata), .s_data_tkeep (cg_tkeep),
    .s_data_tvalid(cg_tvalid), .s_data_tlast (cg_tlast), .s_data_tready(cg_tready),
    .s_adp_tdata (g_tdata), .s_adp_tkeep (g_tkeep),
    .s_adp_tvalid(g_tvalid), .s_adp_tlast (g_tlast), .s_adp_tready(g_tready),
    .m_tdata (gc_tdata), .m_tkeep (gc_tkeep),
    .m_tvalid(gc_tvalid), .m_tlast (gc_tlast), .m_tready(gc_tready),
    .diag_locked_o(), .abort_evt_o(gc_abort_o), .stall_evt_o(gc_stall_o)
  );

  wire lo_last_w;  //! adp_tx_mux closed a lower frame at the MAC port
  if (GATE_P) begin : g_gate
    KL_mac_tx_gate #(.TO_CYC_P(MAC_GATE_TO_CYC_C), .CNT_MAX_P(MAC_GATE_CNT_MAX_C)) mac_gate (
      .clk_i (clk_i), .rst_n (rst_n),
      .mac_took_i (m_tvalid & m_tready & m_tlast), .mac_took_lo_i (lo_last_w),
      .mac_txend_tgl_i (mac_txend_tgl_i),
      // the harness's recovery is the guard's whole reset: both MAC sides, so it drops and forgets too
      .recovery_i (recovery_i), .drop_i (recovery_i), .forget_i (recovery_i),
      .reinit_i (recovery_i),
      .open_o (gate_open_o), .to_evt_o (gate_to_o), .stuck_o (gate_stuck_o)
    );
  end else begin : g_no_gate
    assign gate_open_o  = 1'b1;
    assign gate_to_o    = 1'b0;
    assign gate_stuck_o = 1'b0;
  end

  adp_tx_arbiter #(.DATA_WIDTH(DATA_WIDTH), .HI_SRC_P(1'b0), .TO_LOG2_P(M_TO_P)) adp_tx_mux (
    .clk_i (clk_i), .rst_n (rst_n), .recovery_i(1'b0), .lo_open_i(gate_open_o), .lo_last_o(lo_last_w),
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
