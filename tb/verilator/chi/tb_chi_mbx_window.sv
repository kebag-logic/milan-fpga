/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
//---------------------------------------------------------------------------//
//  File        : tb_chi_mbx_window.sv
//  Project     : Milan FPGA Platform (control host interface suite, #1096)
//
//  Description : The mailbox suite's addresses placed in the control host
//                interface window. tb/verilator/mbx/tb_mbx_top builds this
//                beside KL_chi_top in its WRAP_P form: its bench addresses
//                the mailbox from register 0, and the window holds the
//                mailbox at the MBX block's offset. The block is aligned to
//                its size, so the offset ORed onto the mailbox's address bits
//                is the address in the window.
//
//                It lives here, not in tb_mbx_top, because it reads the CHI
//                package, which the mailbox suite's own builds do not
//                compile. It also checks that the bench's HOST_P values are
//                the CHI_HOST.BUS values tb_mbx_top passes to KL_chi_top.
//---------------------------------------------------------------------------//

`default_nettype none

module tb_chi_mbx_window
  import KL_mbx_pkg::*;
  import KL_chi_pkg::*;
#(
  parameter int unsigned HOST_P = 0  //! the bench's adapter: 0 Wishbone, 1 AXI4-Lite
) (
  input  wire  [29:0]             wb_adr_i,    //! the bench's Wishbone word address in the mailbox
  input  wire  [MBX_ADDR_W_C+1:0] s_awaddr_i,  //! the bench's AXI4-Lite write byte address in the mailbox
  input  wire  [MBX_ADDR_W_C+1:0] s_araddr_i,  //! the bench's AXI4-Lite read byte address in the mailbox
  output logic [29:0]             wb_adr_o,    //! that Wishbone word address in the window
  output logic [31:0]             s_awaddr_o,  //! that AXI4-Lite write byte address in the window
  output logic [31:0]             s_araddr_o   //! that AXI4-Lite read byte address in the window
);

  if (HOST_P != (HOST_P == 0 ? CHI_BUS_WISHBONE_C : CHI_BUS_AXI4_LITE_C)) begin : g_bad_host
    $error("tb_chi_mbx_window: the bench's HOST_P %0d is not that bus's CHI_HOST.BUS value", HOST_P);
  end : g_bad_host

  assign wb_adr_o   = 30'(CHI_BLK_MBX_OFFSET_C / 4) | 30'(wb_adr_i[MBX_ADDR_W_C-1:0]);
  assign s_awaddr_o = CHI_BLK_MBX_OFFSET_C | 32'(s_awaddr_i);
  assign s_araddr_o = CHI_BLK_MBX_OFFSET_C | 32'(s_araddr_i);

  logic unused_w;  //! the Wishbone address bits above the mailbox's, which the mailbox alone ignores too
  assign unused_w = ^wb_adr_i[29:MBX_ADDR_W_C];

endmodule : tb_chi_mbx_window

`default_nettype wire
