/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
//---------------------------------------------------------------------------//
//  File        : tb_chi_core_axil.sv
//  Project     : Milan FPGA Platform (control host interface suite, #1096)
//
//  Description : The AXI4-Lite form of the control host interface wrapper's
//                core, for the open-toolchain portability gate
//                (syn/yosys/run.sh). That gate builds every top at its
//                parameter defaults, and the Wishbone form has its own row
//                with the mailbox (tb_chi_top_soft). This row covers the
//                other adapter: KL_chi_core with BUS_P = CHI_BUS_AXI4_LITE_C
//                and every optional block built (the mover with its
//                registers in the window, the PHY pins, the reload request),
//                at the tracked mailbox's one interface, which the core
//                requires of INTERFACES_P. The mailbox is the same in both
//                forms and has its own row.
//
//                Its outside is the AXI4-Lite slave, the interrupt and the
//                reload request; every other input of the core is tied off,
//                so nothing it drives is left undriven.
//---------------------------------------------------------------------------//

`default_nettype none

module tb_chi_core_axil
  import KL_chi_pkg::*;
(
  input  wire         clk_i,        //! the control clock
  input  wire         rst_n,        //! synchronous active-low reset
  input  wire         s_awvalid_i,  //! AXI4-Lite AWVALID
  output logic        s_awready_o,  //! AXI4-Lite AWREADY
  input  wire  [31:0] s_awaddr_i,   //! AXI4-Lite AWADDR
  input  wire         s_wvalid_i,   //! AXI4-Lite WVALID
  output logic        s_wready_o,   //! AXI4-Lite WREADY
  input  wire  [31:0] s_wdata_i,    //! AXI4-Lite WDATA
  input  wire  [3:0]  s_wstrb_i,    //! AXI4-Lite WSTRB
  output logic        s_bvalid_o,   //! AXI4-Lite BVALID
  input  wire         s_bready_i,   //! AXI4-Lite BREADY
  output logic [1:0]  s_bresp_o,    //! AXI4-Lite BRESP
  input  wire         s_arvalid_i,  //! AXI4-Lite ARVALID
  output logic        s_arready_o,  //! AXI4-Lite ARREADY
  input  wire  [31:0] s_araddr_i,   //! AXI4-Lite ARADDR
  output logic        s_rvalid_o,   //! AXI4-Lite RVALID
  input  wire         s_rready_i,   //! AXI4-Lite RREADY
  output logic [31:0] s_rdata_o,    //! AXI4-Lite RDATA
  output logic [1:0]  s_rresp_o,    //! AXI4-Lite RRESP
  output logic        irq_o,        //! the window's interrupt
  output logic        reload_p_o    //! the reload request
);

  KL_chi_core #(
    .BUS_P(CHI_BUS_AXI4_LITE_C), .CPU_P(CHI_CPU_ZYNQ_PS_C), .DMA_P(1'b1), .MOVER_P(1'b1), .PHY_PINS_P(1'b1),
    .RELOAD_P(1'b1), .INTERFACES_P(1)
  ) u_core (
    .clk_i, .rst_n,
    .wb_cyc_i(1'b0), .wb_stb_i(1'b0), .wb_we_i(1'b0), .wb_adr_i(30'h0), .wb_dat_i(32'h0), .wb_sel_i(4'h0),
    .wb_ack_o(), .wb_dat_o(), .wb_err_o(),
    .s_awvalid_i, .s_awready_o, .s_awaddr_i, .s_wvalid_i, .s_wready_o, .s_wdata_i, .s_wstrb_i,
    .s_bvalid_o, .s_bready_i, .s_bresp_o, .s_arvalid_i, .s_arready_o, .s_araddr_i,
    .s_rvalid_o, .s_rready_i, .s_rdata_o, .s_rresp_o,
    .mbx_req_o(), .mbx_we_o(), .mbx_addr_o(), .mbx_wdata_o(), .mbx_be_o(), .mbx_ack_i(1'b0),
    .mbx_rdata_i(32'h0), .mbx_irq_i(1'b0),
    .m_csr_awvalid_o(), .m_csr_awready_i(1'b0), .m_csr_awaddr_o(), .m_csr_awprot_o(), .m_csr_wvalid_o(),
    .m_csr_wready_i(1'b0), .m_csr_wdata_o(), .m_csr_wstrb_o(), .m_csr_bvalid_i(1'b0), .m_csr_bready_o(),
    .m_csr_bresp_i(2'b00), .m_csr_arvalid_o(), .m_csr_arready_i(1'b0), .m_csr_araddr_o(), .m_csr_arprot_o(),
    .m_csr_rvalid_i(1'b0), .m_csr_rready_o(), .m_csr_rdata_i(32'h0), .m_csr_rresp_i(2'b00), .csr_irq_i(1'b0),
    .mover_cfg_i(32'h0), .mover_mem_i(32'h0), .mover_cmd_i(32'h0), .mover_start_p_i(1'b0), .mover_busy_o(),
    .mover_err_o(),
    .dma_awvalid_o(), .dma_awready_i(1'b0), .dma_awid_o(), .dma_awaddr_o(), .dma_awlen_o(), .dma_awsize_o(),
    .dma_awburst_o(), .dma_awlock_o(), .dma_awcache_o(), .dma_awprot_o(), .dma_awqos_o(), .dma_wvalid_o(),
    .dma_wready_i(1'b0), .dma_wdata_o(), .dma_wstrb_o(), .dma_wlast_o(), .dma_bvalid_i(1'b0), .dma_bready_o(),
    .dma_bid_i(4'h0), .dma_bresp_i(2'b00), .dma_arvalid_o(), .dma_arready_i(1'b0), .dma_arid_o(),
    .dma_araddr_o(), .dma_arlen_o(), .dma_arsize_o(), .dma_arburst_o(), .dma_arlock_o(), .dma_arcache_o(),
    .dma_arprot_o(), .dma_arqos_o(), .dma_rvalid_i(1'b0), .dma_rready_o(), .dma_rid_i(4'h0),
    .dma_rdata_i(32'h0), .dma_rresp_i(2'b00), .dma_rlast_i(1'b0),
    .ms_tick_p_i(1'b0), .irq_o, .reload_p_o,
    .phy_mdc_o(), .phy_mdio_o(), .phy_mdio_oe_o(), .phy_mdio_i(1'b0), .phy_rst_o(), .phy_int_i(1'b0)
  );

endmodule : tb_chi_core_axil

`default_nettype wire
