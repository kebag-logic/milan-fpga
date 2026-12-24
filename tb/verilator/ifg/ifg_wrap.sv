// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// tx_ifg_gasket at each gap the datapath can build, side by side for
// sim_main.cpp: 0 (the gasket a wire), 1, and the shipping 512
// (CTL_IFG_GAP_CYCLES_P, milan_datapath.sv). sel_i routes the stimulus to one
// of them and its output back; gap_o is that one's GAP_CYCLES.

`default_nettype none

module ifg_wrap (
    input  wire        clk_i,
    input  wire        rst_n,
    input  wire [1:0]  sel_i,
    output wire [15:0] gap_o,

    input  wire [63:0] s_tdata,
    input  wire [7:0]  s_tkeep,
    input  wire        s_tvalid,
    input  wire        s_tlast,
    output wire        s_tready,

    output wire [63:0] m_tdata,
    output wire [7:0]  m_tkeep,
    output wire        m_tvalid,
    output wire        m_tlast,
    input  wire        m_tready
);

  localparam int N_C = 3;
  localparam int GAPS_C [N_C] = '{0, 1, 512};

  wire [63:0] md [N_C];
  wire [7:0]  mk [N_C];
  wire        mv [N_C];
  wire        ml [N_C];
  wire        sr [N_C];

  for (genvar k = 0; k < N_C; k++) begin : g_gap
    tx_ifg_gasket #(.DATA_WIDTH(64), .GAP_CYCLES(GAPS_C[k])) gasket (
      .clk_i (clk_i), .rst_n (rst_n),
      .s_tdata (s_tdata), .s_tkeep (s_tkeep),
      .s_tvalid(s_tvalid && sel_i == 2'(k)), .s_tlast (s_tlast), .s_tready(sr[k]),
      .m_tdata (md[k]), .m_tkeep (mk[k]),
      .m_tvalid(mv[k]), .m_tlast (ml[k]), .m_tready(m_tready && sel_i == 2'(k))
    );
  end

  wire [1:0] k_w = (sel_i < 2'(N_C)) ? sel_i : 2'd0;
  assign gap_o    = 16'(GAPS_C[k_w]);
  assign s_tready = sr[k_w];
  assign m_tdata  = md[k_w];
  assign m_tkeep  = mk[k_w];
  assign m_tvalid = mv[k_w];
  assign m_tlast  = ml[k_w];

endmodule

`default_nettype wire
