/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
/*
 * KL_mbx_wb: connects a Wishbone host to the mailbox's host port, one transfer at a time.
 *
 * CYC and STB make one request. ACK and the read data come in the same cycle as the host port's answer. The address
 * counts words. The adapter passes the low ADDR_W_P bits; the SoC decodes the others.
 *
 * The adapter has no rule of its own. What a register means, and that a partial byte select is refused, is decided
 * behind the host port. So a host sees the same window here and through KL_mbx_axil (docs/design/MAILBOX_SPLIT.md,
 * "Bus adapters and the hard core").
 */

`default_nettype none

module KL_mbx_wb
  import KL_mbx_pkg::*;
#(
  //! word address bits the adapter passes on: the mailbox's window by default; KL_chi_core builds it wider (#1096)
  parameter int unsigned ADDR_W_P = MBX_ADDR_W_C
) (
  input  wire                       clk_i,         //! the mailbox clock
  input  wire                       rst_n,         //! synchronous active-low reset

  input  wire                       wb_cyc_i,      //! Wishbone CYC
  input  wire                       wb_stb_i,      //! Wishbone STB
  input  wire                       wb_we_i,       //! Wishbone WE
  input  wire  [29:0]               wb_adr_i,      //! Wishbone word address
  input  wire  [31:0]               wb_dat_i,      //! Wishbone write data
  input  wire  [3:0]                wb_sel_i,      //! Wishbone byte selects
  output logic                      wb_ack_o,      //! Wishbone ACK
  output logic [31:0]               wb_dat_o,      //! Wishbone read data, valid with ACK
  output logic                      wb_err_o,      //! Wishbone ERR, never raised: a refusal is counted in BUS_ERR

  output logic                      host_req_o,    //! KL_mbx host port: a request this cycle
  output logic                      host_we_o,     //! the request is a write
  output logic [ADDR_W_P-1:0]       host_addr_o,   //! word address inside the window
  output logic [31:0]               host_wdata_o,  //! write data
  output logic [3:0]                host_be_o,     //! byte strobes
  input  wire                       host_ack_i,    //! the request completed; an ack in the request's own cycle is lost
  input  wire  [31:0]               host_rdata_i   //! read data, valid with host_ack_i
);

  logic busy_r;   //! a request is in flight; its ACK has not been given

  assign host_req_o   = wb_cyc_i && wb_stb_i && !busy_r;
  assign host_we_o    = wb_we_i;
  assign host_addr_o  = wb_adr_i[ADDR_W_P-1:0];
  assign host_wdata_o = wb_dat_i;
  assign host_be_o    = wb_sel_i;
  assign wb_ack_o     = busy_r && host_ack_i;
  assign wb_dat_o     = host_rdata_i;
  assign wb_err_o     = 1'b0;

  always_ff @(posedge clk_i) begin : track
    if (!rst_n) busy_r <= 1'b0;
    else if (host_req_o) busy_r <= 1'b1;
    else if (host_ack_i) busy_r <= 1'b0;
  end : track

  logic unused_adr_w;
  assign unused_adr_w = ^wb_adr_i[29:ADDR_W_P];

endmodule : KL_mbx_wb

`default_nettype wire
