/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
//---------------------------------------------------------------------------//
//  File        : KL_chi_core.sv
//  Project     : Milan FPGA Platform (control host interface, #1096)
//
//  Description : The hand-written half of the control host interface
//                wrapper: the window a control CPU maps (sw/chi/chi.yaml,
//                docs/reference/CHI_CONTRACT.md) up to the mailbox's host
//                port. The generated KL_chi_top instantiates it beside
//                KL_mbx.
//
//                One bus slave, chosen by BUS_P: the Wishbone adapter
//                (KL_mbx_wb) or the AXI4-Lite adapter (KL_mbx_axil), built
//                at the whole window's width; the other is not built and its
//                inputs are not read. Behind it, one access at a time is
//                decoded by block on the high address bits:
//                  CSR    an AXI4-Lite master toward milan_csr (the shell
//                         keeps the crossing into the datapath's clock)
//                  MBX    the mailbox's host port, passed through in the
//                         request's own cycle, so the mailbox sees exactly
//                         the accesses and the timing it sees without the
//                         wrapper; through the record mover (KL_mbx_dma)
//                         when DMA_P, as the soft-core SoC has it today
//                  MOVER  the record mover's four registers, when MOVER_P;
//                         without it the mover takes its operands from the
//                         SoC's own register bank (mover_*_i)
//                  CHI    KL_chi_regs
//                Any other address is a hole: it reads 0, ignores a write
//                and is answered the next cycle. An absent block is a hole.
//
//                Every access is answered with ACK or OKAY (the RESPONSE
//                rule). A write with a partial byte strobe to the CSR block
//                or the mover is refused here, changes nothing and is
//                counted in CHI_BUS_ERR; the mailbox and the CHI block
//                refuse their own (PARTIAL_WRITE).
//
//                The one decision that matters: the core holds no transfer
//                across a reset. Its CSR master's outputs are registers that
//                reset low, and a B or R that arrives while no CSR access is
//                open is accepted and dropped, so a reset with a CSR access
//                half taken leaves no handshake stuck on either side
//                (CHI-W08). BREADY and RREADY are always high.
//                That holds only if the CSR target, and any crossing in front
//                of it, reset with the core: an answer the target still owes
//                from before a reset of the core alone arrives once the next
//                access is open and is taken for that access's answer, which
//                the core cannot tell apart. So the shell resets them
//                together, as the soft-core SoC does (MAILBOX_SPLIT.md, the
//                soft-core SoC's control host interface).
//---------------------------------------------------------------------------//

`default_nettype none

module KL_chi_core
  import KL_chi_pkg::*;
  import KL_mbx_pkg::*;
#(
  parameter int unsigned BUS_P             = CHI_BUS_WISHBONE_C,   //! the bus slave: Wishbone or AXI4-Lite
  parameter int unsigned CPU_P             = CHI_CPU_VEXIIRISCV_C, //! CHI_HOST.CPU: the control CPU kind
  parameter int unsigned CTRL_MHZ_P        = 100,                  //! CHI_HOST.CTRL_MHZ: the control clock, MHz
  parameter bit          DMA_P             = 1'b0,  //! the record mover (KL_mbx_dma) sits on the mailbox port
  parameter bit          MOVER_P           = 1'b0,  //! its registers are the window's MOVER block (needs DMA_P)
  parameter bit          SW_GPTP_P         = 1'b0,  //! the mailbox carries the software gPTP channel
  parameter bit          ALL_FABRIC_P      = 1'b0,  //! the image carries the all-fabric protocol processor
  parameter bit          PHY_PINS_P        = 1'b0,  //! the PHY management pins are wired to the PHYs
  parameter bit          PHC_HOST_ADJUST_P = 1'b0,  //! the host may write the PHC rate and step registers
  parameter bit          RELOAD_P          = 1'b0,  //! the shell maps reload_p_o to a reconfiguration
  parameter int unsigned STREAM_IN_P       = 1,     //! CHI_SHAPE.STREAM_IN: stream inputs
  parameter int unsigned STREAM_OUT_P      = 1,     //! CHI_SHAPE.STREAM_OUT: stream outputs
  parameter int unsigned INTERFACES_P      = MBX_N_IF_C,  //! CHI_SHAPE.INTERFACES: the mailbox's interfaces
  parameter logic [63:0] BUILD_P           = '0     //! CHI_BUILD_HI:CHI_BUILD_LO, the image identity
) (
  input  wire                       clk_i,           //! the control clock
  input  wire                       rst_n,           //! synchronous active-low reset

  // the Wishbone slave (BUS_P = CHI_BUS_WISHBONE_C)
  input  wire                       wb_cyc_i,        //! Wishbone CYC
  input  wire                       wb_stb_i,        //! Wishbone STB
  input  wire                       wb_we_i,         //! Wishbone WE
  input  wire  [29:0]               wb_adr_i,        //! Wishbone word address; the window's bits are its low ones
  input  wire  [31:0]               wb_dat_i,        //! Wishbone write data
  input  wire  [3:0]                wb_sel_i,        //! Wishbone byte selects
  output logic                      wb_ack_o,        //! Wishbone ACK
  output logic [31:0]               wb_dat_o,        //! Wishbone read data, valid with ACK
  output logic                      wb_err_o,        //! Wishbone ERR, never raised

  // the AXI4-Lite slave (BUS_P = CHI_BUS_AXI4_LITE_C)
  input  wire                       s_awvalid_i,     //! AXI4-Lite AWVALID
  output logic                      s_awready_o,     //! AXI4-Lite AWREADY
  input  wire  [31:0]               s_awaddr_i,      //! AXI4-Lite AWADDR, byte address; the window's bits are its low ones
  input  wire                       s_wvalid_i,      //! AXI4-Lite WVALID
  output logic                      s_wready_o,      //! AXI4-Lite WREADY
  input  wire  [31:0]               s_wdata_i,       //! AXI4-Lite WDATA
  input  wire  [3:0]                s_wstrb_i,       //! AXI4-Lite WSTRB
  output logic                      s_bvalid_o,      //! AXI4-Lite BVALID
  input  wire                       s_bready_i,      //! AXI4-Lite BREADY
  output logic [1:0]                s_bresp_o,       //! AXI4-Lite BRESP, always OKAY
  input  wire                       s_arvalid_i,     //! AXI4-Lite ARVALID
  output logic                      s_arready_o,     //! AXI4-Lite ARREADY
  input  wire  [31:0]               s_araddr_i,      //! AXI4-Lite ARADDR, byte address; the window's bits are its low ones
  output logic                      s_rvalid_o,      //! AXI4-Lite RVALID
  input  wire                       s_rready_i,      //! AXI4-Lite RREADY
  output logic [31:0]               s_rdata_o,       //! AXI4-Lite RDATA
  output logic [1:0]                s_rresp_o,       //! AXI4-Lite RRESP, always OKAY

  // the mailbox's host port (KL_mbx, or KL_mbx_dma's CPU side)
  output logic                      mbx_req_o,       //! a request this cycle
  output logic                      mbx_we_o,        //! the request is a write
  output logic [MBX_ADDR_W_C-1:0]   mbx_addr_o,      //! word address inside the mailbox
  output logic [31:0]               mbx_wdata_o,     //! write data
  output logic [3:0]                mbx_be_o,        //! byte strobes
  input  wire                       mbx_ack_i,       //! the request completed
  input  wire  [31:0]               mbx_rdata_i,     //! read data, valid with mbx_ack_i
  input  wire                       mbx_irq_i,       //! the mailbox's interrupt line

  // the CSR block: an AXI4-Lite master toward milan_csr, in clk_i
  output logic                      m_csr_awvalid_o, //! AWVALID
  input  wire                       m_csr_awready_i, //! AWREADY
  output logic [15:0]               m_csr_awaddr_o,  //! AWADDR, byte offset inside the CSR block
  output logic [2:0]                m_csr_awprot_o,  //! AWPROT, 0: an unprivileged secure data access
  output logic                      m_csr_wvalid_o,  //! WVALID
  input  wire                       m_csr_wready_i,  //! WREADY
  output logic [31:0]               m_csr_wdata_o,   //! WDATA
  output logic [3:0]                m_csr_wstrb_o,   //! WSTRB, always all four lanes
  input  wire                       m_csr_bvalid_i,  //! BVALID
  output logic                      m_csr_bready_o,  //! BREADY, always high
  input  wire  [1:0]                m_csr_bresp_i,   //! BRESP, not read: every access answers OKAY
  output logic                      m_csr_arvalid_o, //! ARVALID
  input  wire                       m_csr_arready_i, //! ARREADY
  output logic [15:0]               m_csr_araddr_o,  //! ARADDR, byte offset inside the CSR block
  output logic [2:0]                m_csr_arprot_o,  //! ARPROT, 0
  input  wire                       m_csr_rvalid_i,  //! RVALID
  output logic                      m_csr_rready_o,  //! RREADY, always high
  input  wire  [31:0]               m_csr_rdata_i,   //! RDATA
  input  wire  [1:0]                m_csr_rresp_i,   //! RRESP, not read
  input  wire                       csr_irq_i,       //! milan_csr's interrupt line

  // the record mover's operands from outside the window (DMA_P and not MOVER_P): the SoC's own
  // register bank, in the words of the MOVER block (sw/firmware/ctrl/plat/mbx_dma.h)
  input  wire  [31:0]               mover_cfg_i,     //! CFG: [15:0] ring word 0, [31:16] ring words less one
  input  wire  [31:0]               mover_mem_i,     //! MEM: the memory side's first byte, on a word
  input  wire  [31:0]               mover_cmd_i,     //! CMD: [15:0] ring index, [27:16] length, [31] to the ring (the CMD register)
  input  wire                       mover_start_p_i, //! one-cycle pulse: start the transfer CMD describes
  output logic                      mover_busy_o,    //! STATUS.BUSY
  output logic                      mover_err_o,     //! STATUS.ERR

  // the record mover's DMA port (DMA_P): an AXI4 master toward the CPU's coherent memory port
  output logic                      dma_awvalid_o,   //! AWVALID
  input  wire                       dma_awready_i,   //! AWREADY
  output logic [3:0]                dma_awid_o,      //! AWID
  output logic [31:0]               dma_awaddr_o,    //! AWADDR
  output logic [7:0]                dma_awlen_o,     //! AWLEN
  output logic [2:0]                dma_awsize_o,    //! AWSIZE
  output logic [1:0]                dma_awburst_o,   //! AWBURST
  output logic                      dma_awlock_o,    //! AWLOCK
  output logic [3:0]                dma_awcache_o,   //! AWCACHE
  output logic [2:0]                dma_awprot_o,    //! AWPROT
  output logic [3:0]                dma_awqos_o,     //! AWQOS
  output logic                      dma_wvalid_o,    //! WVALID
  input  wire                       dma_wready_i,    //! WREADY
  output logic [31:0]               dma_wdata_o,     //! WDATA
  output logic [3:0]                dma_wstrb_o,     //! WSTRB
  output logic                      dma_wlast_o,     //! WLAST
  input  wire                       dma_bvalid_i,    //! BVALID
  output logic                      dma_bready_o,    //! BREADY
  input  wire  [3:0]                dma_bid_i,       //! BID
  input  wire  [1:0]                dma_bresp_i,     //! BRESP
  output logic                      dma_arvalid_o,   //! ARVALID
  input  wire                       dma_arready_i,   //! ARREADY
  output logic [3:0]                dma_arid_o,      //! ARID
  output logic [31:0]               dma_araddr_o,    //! ARADDR
  output logic [7:0]                dma_arlen_o,     //! ARLEN
  output logic [2:0]                dma_arsize_o,    //! ARSIZE
  output logic [1:0]                dma_arburst_o,   //! ARBURST
  output logic                      dma_arlock_o,    //! ARLOCK
  output logic [3:0]                dma_arcache_o,   //! ARCACHE
  output logic [2:0]                dma_arprot_o,    //! ARPROT
  output logic [3:0]                dma_arqos_o,     //! ARQOS
  input  wire                       dma_rvalid_i,    //! RVALID
  output logic                      dma_rready_o,    //! RREADY
  input  wire  [3:0]                dma_rid_i,       //! RID
  input  wire  [31:0]               dma_rdata_i,     //! RDATA
  input  wire  [1:0]                dma_rresp_i,     //! RRESP
  input  wire                       dma_rlast_i,     //! RLAST

  input  wire                       ms_tick_p_i,     //! one-cycle pulse per millisecond of clk_i
  output logic                      irq_o,           //! the window's one interrupt line
  output logic                      reload_p_o,      //! one-cycle pulse: a host wrote the reload key (RELOAD_P)

  output logic [INTERFACES_P-1:0]   phy_mdc_o,       //! MDC per interface
  output logic [INTERFACES_P-1:0]   phy_mdio_o,      //! MDIO level driven per interface
  output logic [INTERFACES_P-1:0]   phy_mdio_oe_o,   //! 1 drives MDIO per interface
  input  wire  [INTERFACES_P-1:0]   phy_mdio_i,      //! MDIO pin per interface (asynchronous)
  output logic [INTERFACES_P-1:0]   phy_rst_o,       //! 1 holds the PHY in reset, per interface
  input  wire  [INTERFACES_P-1:0]   phy_int_i        //! PHY interrupt asserted, per interface (asynchronous)
);

  localparam int unsigned WIN_W_C = CHI_ADDR_W_C - 2;                 //! word address bits of the window
  localparam int unsigned CSR_W_C = $clog2(CHI_BLK_CSR_BYTES_C / 4);  //! word address bits of the CSR block

  //! The record mover's registers, one word each from its block's base, in the order
  //! sw/litex/milan_soc.py CTRL_MBX_DMA_REGISTERS and sw/firmware/ctrl/plat/mbx_dma.h give them.
  localparam int unsigned MOVER_CFG_C = 0, MOVER_MEM_C = 1, MOVER_CMD_C = 2, MOVER_STATUS_C = 3;

  // ---- elaboration checks -------------------------------------------------
  if (BUS_P != CHI_BUS_WISHBONE_C && BUS_P != CHI_BUS_AXI4_LITE_C) begin : g_bad_bus
    $error("KL_chi_core: BUS_P is neither CHI_BUS_WISHBONE_C nor CHI_BUS_AXI4_LITE_C");
  end : g_bad_bus
  // SHAPE.INTERFACES is what a host selects a PHY slot, a link and a face by, so it is the mailbox's own count.
  if (INTERFACES_P != MBX_N_IF_C) begin : g_bad_if
    $error("KL_chi_core: INTERFACES_P is not the mailbox's interface count (KL_mbx_pkg MBX_N_IF_C)");
  end : g_bad_if
  if ((1 << (MBX_ADDR_W_C + 2)) != CHI_BLK_MBX_BYTES_C) begin : g_bad_mbx
    $error("KL_chi_core: the mailbox's window (KL_mbx_pkg) is not the MBX block's size (KL_chi_pkg)");
  end : g_bad_mbx
  if (MOVER_P && !DMA_P) begin : g_bad_mover
    $error("KL_chi_core: MOVER_P puts the record mover's registers in the window, so it needs DMA_P");
  end : g_bad_mover
  if (CHI_BLK_CSR_BYTES_C != (1 << 16)) begin : g_bad_csr
    $error("KL_chi_core: the CSR master's 16-bit address does not cover the CSR block");
  end : g_bad_csr

  // ---- the one bus slave -------------------------------------------------------
  logic               f_req_w;    //! the adapter's request: one cycle per access
  logic               f_we_w;     //! the request is a write
  logic [WIN_W_C-1:0] f_addr_w;   //! its word address inside the window
  logic [31:0]        f_wdata_w;  //! its write data
  logic [3:0]         f_be_w;     //! its byte strobes
  logic               f_ack_w;    //! the access completed
  logic [31:0]        f_rdata_w;  //! the read data, valid with f_ack_w

  if (BUS_P == CHI_BUS_WISHBONE_C) begin : g_wb
    KL_mbx_wb #(.ADDR_W_P(WIN_W_C)) u_wb (
      .clk_i, .rst_n,
      .wb_cyc_i, .wb_stb_i, .wb_we_i, .wb_adr_i, .wb_dat_i, .wb_sel_i, .wb_ack_o, .wb_dat_o, .wb_err_o,
      .host_req_o(f_req_w), .host_we_o(f_we_w), .host_addr_o(f_addr_w), .host_wdata_o(f_wdata_w),
      .host_be_o(f_be_w), .host_ack_i(f_ack_w), .host_rdata_i(f_rdata_w));
    assign {s_awready_o, s_wready_o, s_bvalid_o, s_bresp_o, s_arready_o, s_rvalid_o, s_rdata_o, s_rresp_o} = '0;
    logic unused_axil_w;  //! the AXI4-Lite slave is not built
    assign unused_axil_w = ^{s_awvalid_i, s_awaddr_i, s_wvalid_i, s_wdata_i, s_wstrb_i, s_bready_i,
                             s_arvalid_i, s_araddr_i, s_rready_i};
  end : g_wb
  else begin : g_axil
    KL_mbx_axil #(.ADDR_W_P(WIN_W_C)) u_axil (
      .clk_i, .rst_n,
      .s_awvalid_i, .s_awready_o, .s_awaddr_i(s_awaddr_i[CHI_ADDR_W_C-1:0]), .s_wvalid_i, .s_wready_o, .s_wdata_i,
      .s_wstrb_i, .s_bvalid_o, .s_bready_i, .s_bresp_o, .s_arvalid_i, .s_arready_o,
      .s_araddr_i(s_araddr_i[CHI_ADDR_W_C-1:0]),
      .s_rvalid_o, .s_rready_i, .s_rdata_o, .s_rresp_o,
      .host_req_o(f_req_w), .host_we_o(f_we_w), .host_addr_o(f_addr_w), .host_wdata_o(f_wdata_w),
      .host_be_o(f_be_w), .host_ack_i(f_ack_w), .host_rdata_i(f_rdata_w));
    assign {wb_ack_o, wb_dat_o, wb_err_o} = '0;
    logic unused_wb_w;  //! the Wishbone slave is not built, and the AXI address bits above the window
    assign unused_wb_w = ^{wb_cyc_i, wb_stb_i, wb_we_i, wb_adr_i, wb_dat_i, wb_sel_i,
                           s_awaddr_i[31:CHI_ADDR_W_C], s_araddr_i[31:CHI_ADDR_W_C]};
  end : g_axil

  // ---- the block decode ----------------------------------------------------------
  //! Whether word address `a` falls in the block at byte `offset` of `bytes` (a power of two, aligned).
  function automatic logic in_block(input logic [WIN_W_C-1:0] a, input int unsigned offset,
                                    input int unsigned bytes);
    return (32'(a) >> $clog2(bytes / 4)) == ((offset / 4) >> $clog2(bytes / 4));
  endfunction

  typedef enum logic [2:0] {
    SEL_HOLE_S, SEL_CSR_S, SEL_MBX_S, SEL_MOVER_S, SEL_CHI_S
  } sel_e;

  sel_e sel_w;   //! the block the request addresses
  always_comb begin : decode
    if (in_block(f_addr_w, CHI_BLK_CSR_OFFSET_C, CHI_BLK_CSR_BYTES_C))                  sel_w = SEL_CSR_S;
    else if (in_block(f_addr_w, CHI_BLK_MBX_OFFSET_C, CHI_BLK_MBX_BYTES_C))             sel_w = SEL_MBX_S;
    else if (MOVER_P && in_block(f_addr_w, CHI_BLK_MOVER_OFFSET_C, CHI_BLK_MOVER_BYTES_C)) sel_w = SEL_MOVER_S;
    else if (in_block(f_addr_w, CHI_BLK_CHI_OFFSET_C, CHI_BLK_CHI_BYTES_C))             sel_w = SEL_CHI_S;
    else                                                                                sel_w = SEL_HOLE_S;
  end : decode

  logic part_w;     //! the request is a write with a partial strobe
  logic refused_w;  //! a partial write to the CSR block or the mover: refused here and counted
  assign part_w    = f_req_w && f_we_w && (f_be_w != 4'hF);
  assign refused_w = part_w && (sel_w == SEL_CSR_S || sel_w == SEL_MOVER_S);

  sel_e pend_r;     //! the block of the open access, from its request until its answer
  logic local_ack_r;  //! the answer of a hole, a refusal or a mover register, the cycle after the request
  logic [31:0] local_rdata_r;  //! its read data
  always_ff @(posedge clk_i) begin : pending
    if (!rst_n) pend_r <= SEL_HOLE_S;
    else if (f_req_w) pend_r <= sel_w;
  end : pending

  // ---- MBX: passed through in the request's own cycle, by the mover when DMA_P ----------
  logic        cpu_req_w;    //! the window's request to the mailbox
  logic        cpu_ack_w;    //! its answer
  logic [31:0] cpu_rdata_w;  //! its read data
  assign cpu_req_w = f_req_w && (sel_w == SEL_MBX_S);

  logic [31:0] mv_cfg_w, mv_mem_w, mv_cmd_w;  //! the mover's operand words: the window's or the SoC's
  logic        mv_start_w;                    //! its start pulse
  logic        mv_busy_w, mv_err_w;           //! its status
  if (DMA_P) begin : g_dma
    KL_mbx_dma #(.ID_W_P(4)) u_dma (
      .clk_i, .rst_n,
      .ring_base_i(mv_cfg_w[MBX_ADDR_W_C-1:0]), .ring_mask_i(mv_cfg_w[31:16]), .ring_index_i(mv_cmd_w[15:0]),
      .mem_addr_i(mv_mem_w), .len_bytes_i(mv_cmd_w[27:16]), .to_ring_i(mv_cmd_w[31]), .start_p_i(mv_start_w),
      .busy_o(mv_busy_w), .err_o(mv_err_w),
      .cpu_req_i(cpu_req_w), .cpu_we_i(f_we_w), .cpu_addr_i(f_addr_w[MBX_ADDR_W_C-1:0]),
      .cpu_wdata_i(f_wdata_w), .cpu_be_i(f_be_w), .cpu_ack_o(cpu_ack_w), .cpu_rdata_o(cpu_rdata_w),
      .host_req_o(mbx_req_o), .host_we_o(mbx_we_o), .host_addr_o(mbx_addr_o), .host_wdata_o(mbx_wdata_o),
      .host_be_o(mbx_be_o), .host_ack_i(mbx_ack_i), .host_rdata_i(mbx_rdata_i),
      .axi_awvalid_o(dma_awvalid_o), .axi_awready_i(dma_awready_i), .axi_awid_o(dma_awid_o),
      .axi_awaddr_o(dma_awaddr_o), .axi_awlen_o(dma_awlen_o), .axi_awsize_o(dma_awsize_o),
      .axi_awburst_o(dma_awburst_o), .axi_awlock_o(dma_awlock_o), .axi_awcache_o(dma_awcache_o),
      .axi_awprot_o(dma_awprot_o), .axi_awqos_o(dma_awqos_o),
      .axi_wvalid_o(dma_wvalid_o), .axi_wready_i(dma_wready_i), .axi_wdata_o(dma_wdata_o),
      .axi_wstrb_o(dma_wstrb_o), .axi_wlast_o(dma_wlast_o),
      .axi_bvalid_i(dma_bvalid_i), .axi_bready_o(dma_bready_o), .axi_bid_i(dma_bid_i), .axi_bresp_i(dma_bresp_i),
      .axi_arvalid_o(dma_arvalid_o), .axi_arready_i(dma_arready_i), .axi_arid_o(dma_arid_o),
      .axi_araddr_o(dma_araddr_o), .axi_arlen_o(dma_arlen_o), .axi_arsize_o(dma_arsize_o),
      .axi_arburst_o(dma_arburst_o), .axi_arlock_o(dma_arlock_o), .axi_arcache_o(dma_arcache_o),
      .axi_arprot_o(dma_arprot_o), .axi_arqos_o(dma_arqos_o),
      .axi_rvalid_i(dma_rvalid_i), .axi_rready_o(dma_rready_o), .axi_rid_i(dma_rid_i),
      .axi_rdata_i(dma_rdata_i), .axi_rresp_i(dma_rresp_i), .axi_rlast_i(dma_rlast_i));
    logic unused_operand_w;  //! the reserved bits of CFG (above the ring's word address) and of CMD [30:28]
    assign unused_operand_w = ^{mv_cfg_w[15:MBX_ADDR_W_C], mv_cmd_w[30:28]};
  end : g_dma
  else begin : g_no_dma
    assign mbx_req_o   = cpu_req_w;
    assign mbx_we_o    = f_we_w;
    assign mbx_addr_o  = f_addr_w[MBX_ADDR_W_C-1:0];
    assign mbx_wdata_o = f_wdata_w;
    assign mbx_be_o    = f_be_w;
    assign cpu_ack_w   = mbx_ack_i;
    assign cpu_rdata_w = mbx_rdata_i;
    assign {mv_busy_w, mv_err_w} = 2'b00;
    assign {dma_awvalid_o, dma_awid_o, dma_awaddr_o, dma_awlen_o, dma_awsize_o, dma_awburst_o, dma_awlock_o,
            dma_awcache_o, dma_awprot_o, dma_awqos_o, dma_wvalid_o, dma_wdata_o, dma_wstrb_o, dma_wlast_o,
            dma_bready_o, dma_arvalid_o, dma_arid_o, dma_araddr_o, dma_arlen_o, dma_arsize_o, dma_arburst_o,
            dma_arlock_o, dma_arcache_o, dma_arprot_o, dma_arqos_o, dma_rready_o} = '0;
    logic unused_dma_w;  //! an image without the mover reads none of its port
    assign unused_dma_w = ^{dma_awready_i, dma_wready_i, dma_bvalid_i, dma_bid_i, dma_bresp_i, dma_arready_i,
                            dma_rvalid_i, dma_rid_i, dma_rdata_i, dma_rresp_i, dma_rlast_i,
                            mv_cfg_w, mv_mem_w, mv_cmd_w, mv_start_w};
  end : g_no_dma

  // ---- CHI ---------------------------------------------------------------------------
  localparam int unsigned CHI_W_C = $clog2(CHI_BLK_CHI_BYTES_C / 4);  //! word address bits of the CHI block
  logic        chi_ack_w;    //! the CHI block's answer
  logic [31:0] chi_rdata_w;  //! its read data
  KL_chi_regs #(
    .BUS_P(BUS_P), .CPU_P(CPU_P), .CTRL_MHZ_P(CTRL_MHZ_P), .MOVER_P(MOVER_P), .SW_GPTP_P(SW_GPTP_P),
    .ALL_FABRIC_P(ALL_FABRIC_P), .PHY_PINS_P(PHY_PINS_P), .PHC_HOST_ADJUST_P(PHC_HOST_ADJUST_P),
    .RELOAD_P(RELOAD_P), .STREAM_IN_P(STREAM_IN_P), .STREAM_OUT_P(STREAM_OUT_P),
    .INTERFACES_P(INTERFACES_P), .BUILD_P(BUILD_P)
  ) u_regs (
    .clk_i, .rst_n,
    .req_i(f_req_w && sel_w == SEL_CHI_S), .we_i(f_we_w), .addr_i(f_addr_w[CHI_W_C-1:0]),
    .wdata_i(f_wdata_w), .be_i(f_be_w), .ack_o(chi_ack_w), .rdata_o(chi_rdata_w),
    .refused_p_i(refused_w), .ms_tick_p_i, .irq_mbx_i(mbx_irq_i), .irq_csr_i(csr_irq_i), .irq_o, .reload_p_o,
    .phy_mdc_o, .phy_mdio_o, .phy_mdio_oe_o, .phy_mdio_i, .phy_rst_o, .phy_int_i);

  // ---- CSR: one AXI4-Lite access at a time --------------------------------------------
  logic        csr_go_w;     //! the request starts a CSR access
  logic        csr_open_r;   //! a CSR access is open: its answer has not come
  logic        csr_we_r;     //! the open access is a write
  logic        csr_ack_r;    //! the CSR access's answer, the cycle after its B or R
  logic [31:0] csr_rdata_r;  //! its read data
  assign csr_go_w = f_req_w && (sel_w == SEL_CSR_S) && !refused_w;

  always_ff @(posedge clk_i) begin : csr_master
    if (!rst_n) begin
      csr_open_r      <= 1'b0;
      csr_we_r        <= 1'b0;
      csr_ack_r       <= 1'b0;
      csr_rdata_r     <= '0;
      m_csr_awvalid_o <= 1'b0;
      m_csr_awaddr_o  <= '0;
      m_csr_wvalid_o  <= 1'b0;
      m_csr_wdata_o   <= '0;
      m_csr_arvalid_o <= 1'b0;
      m_csr_araddr_o  <= '0;
    end else begin
      csr_ack_r <= 1'b0;
      if (csr_go_w) begin
        csr_open_r <= 1'b1;
        csr_we_r   <= f_we_w;
        if (f_we_w) begin
          m_csr_awvalid_o <= 1'b1;
          m_csr_awaddr_o  <= {f_addr_w[CSR_W_C-1:0], 2'b00};
          m_csr_wvalid_o  <= 1'b1;
          m_csr_wdata_o   <= f_wdata_w;
        end else begin
          m_csr_arvalid_o <= 1'b1;
          m_csr_araddr_o  <= {f_addr_w[CSR_W_C-1:0], 2'b00};
        end
      end else begin
        if (m_csr_awvalid_o && m_csr_awready_i) m_csr_awvalid_o <= 1'b0;
        if (m_csr_wvalid_o && m_csr_wready_i)   m_csr_wvalid_o  <= 1'b0;
        if (m_csr_arvalid_o && m_csr_arready_i) m_csr_arvalid_o <= 1'b0;
        // a B or R with no access open (one left from before a reset) is taken and dropped
        if (csr_open_r && csr_we_r && m_csr_bvalid_i) begin
          csr_open_r <= 1'b0;
          csr_ack_r  <= 1'b1;
        end
        if (csr_open_r && !csr_we_r && m_csr_rvalid_i) begin
          csr_open_r  <= 1'b0;
          csr_ack_r   <= 1'b1;
          csr_rdata_r <= m_csr_rdata_i;
        end
      end
    end
  end : csr_master

  assign m_csr_awprot_o = 3'b000;
  assign m_csr_arprot_o = 3'b000;
  assign m_csr_wstrb_o  = 4'hF;
  assign m_csr_bready_o = 1'b1;
  assign m_csr_rready_o = 1'b1;
  logic unused_resp_w;  //! the responses are not read: every access answers OKAY
  assign unused_resp_w = ^{m_csr_bresp_i, m_csr_rresp_i};

  // ---- MOVER registers, holes and refusals: answered the next cycle --------------------
  logic [31:0] mover_cfg_r, mover_mem_r, mover_cmd_r;  //! CFG, MEM, CMD as last written
  logic        mover_start_r;                           //! the start pulse
  logic        mover_wr_w;                              //! a whole-word write to the mover block
  logic [1:0]  mover_reg_w;                             //! which of its four registers
  logic        mover_mapped_w;                          //! the offset is one of the four
  assign mover_wr_w     = f_req_w && f_we_w && !part_w && (sel_w == SEL_MOVER_S);
  assign mover_reg_w    = f_addr_w[1:0];
  assign mover_mapped_w = (f_addr_w[$clog2(CHI_BLK_MOVER_BYTES_C / 4)-1:2] == '0);

  always_ff @(posedge clk_i) begin : local_answer
    if (!rst_n) begin
      local_ack_r   <= 1'b0;
      local_rdata_r <= '0;
      mover_cfg_r   <= '0;
      mover_mem_r   <= '0;
      mover_cmd_r   <= '0;
      mover_start_r <= 1'b0;
    end else begin
      local_ack_r   <= f_req_w && (sel_w == SEL_HOLE_S || sel_w == SEL_MOVER_S || refused_w);
      local_rdata_r <= '0;
      mover_start_r <= mover_wr_w && mover_mapped_w && (mover_reg_w == 2'(MOVER_CMD_C));
      if (f_req_w && !f_we_w && sel_w == SEL_MOVER_S && mover_mapped_w) begin
        case (mover_reg_w)
          2'(MOVER_CFG_C):    local_rdata_r <= mover_cfg_r;
          2'(MOVER_MEM_C):    local_rdata_r <= mover_mem_r;
          2'(MOVER_CMD_C):    local_rdata_r <= mover_cmd_r;
          default:            local_rdata_r <= {30'd0, mv_err_w, mv_busy_w};  // STATUS: [1] ERR, [0] BUSY
        endcase
      end
      if (mover_wr_w && mover_mapped_w) begin
        case (mover_reg_w)
          2'(MOVER_CFG_C): mover_cfg_r <= f_wdata_w;
          2'(MOVER_MEM_C): mover_mem_r <= f_wdata_w;
          2'(MOVER_CMD_C): mover_cmd_r <= f_wdata_w;
          default:         ;  // STATUS is read-only
        endcase
      end
    end
  end : local_answer

  // The mover's operands: the window's registers when MOVER_P, else the SoC's own bank.
  assign mv_cfg_w     = MOVER_P ? mover_cfg_r : mover_cfg_i;
  assign mv_mem_w     = MOVER_P ? mover_mem_r : mover_mem_i;
  assign mv_cmd_w     = MOVER_P ? mover_cmd_r : mover_cmd_i;
  assign mv_start_w   = MOVER_P ? mover_start_r : mover_start_p_i;
  assign mover_busy_o = mv_busy_w;
  assign mover_err_o  = mv_err_w;

  // ---- the answer ----------------------------------------------------------------------
  // One access is open at a time and every block answers at the earliest the cycle after its
  // request, so pend_r names the block whose answer this is.
  assign f_ack_w = local_ack_r || chi_ack_w || csr_ack_r || (pend_r == SEL_MBX_S && cpu_ack_w);
  always_comb begin : answer
    case (pend_r)
      SEL_MBX_S:   f_rdata_w = cpu_rdata_w;
      SEL_CHI_S:   f_rdata_w = chi_rdata_w;
      SEL_CSR_S:   f_rdata_w = csr_rdata_r;
      default:     f_rdata_w = local_rdata_r;
    endcase
  end : answer

endmodule : KL_chi_core

`default_nettype wire
