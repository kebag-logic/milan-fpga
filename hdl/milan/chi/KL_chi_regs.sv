/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
//---------------------------------------------------------------------------//
//  File        : KL_chi_regs.sv
//  Project     : Milan FPGA Platform (control host interface, #1096)
//
//  Description : The CHI block of the control host interface window
//                (sw/chi/chi.yaml, docs/reference/CHI_CONTRACT.md): the
//                block a host reads first to learn what the image carries.
//                It holds the identity, the host kind, the feature bits, the
//                shape, the image identity, the directory of the window's
//                blocks, the interrupt summary, the guarded reload request,
//                the host liveness pair, the window's refusal counter and
//                the PHY management pins of each interface.
//
//                Every value it reads comes from KL_chi_pkg (generated from
//                chi.yaml) and this module's parameters; nothing is written
//                by hand (CHI-W06). A block's directory entry is PRESENT when
//                its FEATURE is feature_always or names a feature bit that is
//                set, so the directory and CHI_FEATURES cannot disagree.
//
//                The host port is KL_mbx's: a request in one cycle, its
//                answer (ack_o and rdata_o) in the next. A write with a
//                partial byte strobe changes nothing and is counted in
//                BUS_ERR; so is each refusal the window's decode reports for
//                the CSR block and the mover (refused_p_i), and a write of a
//                wrong reload key. Offsets the block maps to nothing read 0
//                and ignore writes (the HOLES rule).
//
//                The one decision that matters: with PHY_PINS_P = 0 no pin
//                is read or driven. The slots read 0, ignore writes, their
//                outputs stay 0 and the PHY interrupt source stays low, and
//                no synchroniser is built, so an image without the pins
//                carries no crossing for them.
//---------------------------------------------------------------------------//

`default_nettype none

module KL_chi_regs
  import KL_chi_pkg::*;
#(
  parameter int unsigned BUS_P             = CHI_BUS_WISHBONE_C,   //! CHI_HOST.BUS: the window's bus kind
  parameter int unsigned CPU_P             = CHI_CPU_VEXIIRISCV_C, //! CHI_HOST.CPU: the control CPU kind
  parameter int unsigned CTRL_MHZ_P        = 100,                  //! CHI_HOST.CTRL_MHZ: the control clock, MHz
  parameter bit          MOVER_P           = 1'b0,  //! the record mover's registers are the window's MOVER block
  parameter bit          SW_GPTP_P         = 1'b0,  //! the mailbox carries the software gPTP channel
  parameter bit          ALL_FABRIC_P      = 1'b0,  //! the image carries the all-fabric protocol processor
  parameter bit          PHY_PINS_P        = 1'b0,  //! the PHY management pins are wired to the PHYs
  parameter bit          PHC_HOST_ADJUST_P = 1'b0,  //! the host may write the PHC rate and step registers
  parameter bit          RELOAD_P          = 1'b0,  //! the shell maps reload_p_o to a reconfiguration
  parameter int unsigned STREAM_IN_P       = 1,     //! CHI_SHAPE.STREAM_IN: stream inputs
  parameter int unsigned STREAM_OUT_P      = 1,     //! CHI_SHAPE.STREAM_OUT: stream outputs
  parameter int unsigned INTERFACES_P      = 1,     //! CHI_SHAPE.INTERFACES: AVB interfaces, 1 to CHI_PHY_SLOTS_C
  parameter logic [63:0] BUILD_P           = '0     //! CHI_BUILD_HI:CHI_BUILD_LO, the image identity
) (
  input  wire                     clk_i,           //! the control clock
  input  wire                     rst_n,           //! synchronous active-low reset

  input  wire                     req_i,           //! a request this cycle
  input  wire                     we_i,            //! the request is a write
  input  wire  [$clog2(CHI_BLK_CHI_BYTES_C/4)-1:0] addr_i,  //! word address inside the block
  input  wire  [31:0]             wdata_i,         //! write data
  input  wire  [3:0]              be_i,            //! byte strobes
  output logic                    ack_o,           //! the request completed (the cycle after req_i)
  output logic [31:0]             rdata_o,         //! read data, valid with ack_o

  input  wire                     refused_p_i,     //! the window refused a write to the CSR block or the mover
  input  wire                     ms_tick_p_i,     //! one-cycle pulse per millisecond of clk_i
  input  wire                     irq_mbx_i,       //! the mailbox's interrupt line
  input  wire                     irq_csr_i,       //! milan_csr's interrupt line
  output logic                    irq_o,           //! the window's one interrupt: OR of the enabled sources
  output logic                    reload_p_o,      //! one-cycle pulse: a host wrote the reload key (RELOAD_P)

  output logic [INTERFACES_P-1:0] phy_mdc_o,       //! MDC per interface
  output logic [INTERFACES_P-1:0] phy_mdio_o,      //! MDIO level driven per interface, while phy_mdio_oe_o
  output logic [INTERFACES_P-1:0] phy_mdio_oe_o,   //! 1 drives MDIO per interface
  input  wire  [INTERFACES_P-1:0] phy_mdio_i,      //! MDIO pin per interface (asynchronous)
  output logic [INTERFACES_P-1:0] phy_rst_o,       //! 1 holds the PHY in reset, per interface
  input  wire  [INTERFACES_P-1:0] phy_int_i        //! PHY interrupt asserted, per interface (asynchronous)
);


  localparam int unsigned ADDR_W_C   = $clog2(CHI_BLK_CHI_BYTES_C / 4);  //! word address bits of the block
  localparam int unsigned SLOTS_C    = CHI_PHY_SLOTS_C;                   //! PHY slots the block maps
  localparam int unsigned DIR_WORDS_C = CHI_DIR_STRIDE_C / 4;             //! words per directory entry
  localparam int unsigned DIR_SIZE_C = CHI_DIR_ENTRIES_C * DIR_WORDS_C;   //! words of the whole directory
  localparam int unsigned N_IRQ_C    = 3;                                 //! MBX, CSR, PHY: IRQ_STATUS bits 0 to 2

  // ---- elaboration checks -------------------------------------------------
  if (INTERFACES_P < 1 || INTERFACES_P > SLOTS_C) begin : g_bad_interfaces
    $error("KL_chi_regs: INTERFACES_P must be 1 to CHI_PHY_SLOTS_C");
  end : g_bad_interfaces
  if (STREAM_IN_P >= (1 << CHI_SHAPE_STREAM_IN_WIDTH_C) ||
      STREAM_OUT_P >= (1 << CHI_SHAPE_STREAM_OUT_WIDTH_C) ||
      CTRL_MHZ_P >= (1 << CHI_HOST_CTRL_MHZ_WIDTH_C)) begin : g_bad_field
    $error("KL_chi_regs: a CHI_SHAPE or CHI_HOST parameter does not fit its field");
  end : g_bad_field
  if (CHI_PHY_STRIDE_C != 4 || (CHI_PHY_BASE_C / 4) % SLOTS_C != 0 || (SLOTS_C & (SLOTS_C - 1)) != 0 ||
      (DIR_SIZE_C & (DIR_SIZE_C - 1)) != 0 || (CHI_DIR_BASE_C / 4) % DIR_SIZE_C != 0) begin : g_bad_layout
    // The decode takes a slot's and a directory word's index from the low address bits, so each region is
    // a power of two of words aligned to its size; chi.yaml keeps it so, and this refuses one that does not.
    $error("KL_chi_regs: the PHY slots or the directory are not power-of-two words aligned to their size");
  end : g_bad_layout

  // ---- the read-only words, from the package and the parameters ----------
  localparam logic [31:0] ID_C =
      (32'(CHI_MAGIC_C) << CHI_ID_MAGIC_LSB_C) | (32'(CHI_MAJOR_C) << CHI_ID_MAJOR_LSB_C) |
      (32'(CHI_MINOR_C) << CHI_ID_MINOR_LSB_C);
  localparam logic [31:0] HOST_C =
      (32'(BUS_P) << CHI_HOST_BUS_LSB_C) | (32'(CPU_P) << CHI_HOST_CPU_LSB_C) |
      (32'(CTRL_MHZ_P) << CHI_HOST_CTRL_MHZ_LSB_C);
  localparam logic [31:0] FEATURES_C =
      (32'(MOVER_P) << CHI_FEATURES_MOVER_LSB_C) | (32'(SW_GPTP_P) << CHI_FEATURES_SW_GPTP_LSB_C) |
      (32'(ALL_FABRIC_P) << CHI_FEATURES_ALL_FABRIC_LSB_C) | (32'(PHY_PINS_P) << CHI_FEATURES_PHY_PINS_LSB_C) |
      (32'(PHC_HOST_ADJUST_P) << CHI_FEATURES_PHC_HOST_ADJUST_LSB_C) |
      (32'(RELOAD_P) << CHI_FEATURES_RELOAD_LSB_C);
  localparam logic [31:0] SHAPE_C =
      (32'(STREAM_IN_P) << CHI_SHAPE_STREAM_IN_LSB_C) | (32'(STREAM_OUT_P) << CHI_SHAPE_STREAM_OUT_LSB_C) |
      (32'(INTERFACES_P) << CHI_SHAPE_INTERFACES_LSB_C);

  //! The directory, every word of every entry, word 0 of entry 0 lowest. Entry n describes block n of
  //! chi.yaml; it is PRESENT when its FEATURE is feature_always or names a set bit of FEATURES_C. Words
  //! past the used entries, and the fourth word of each entry, read 0.
  function automatic logic [DIR_SIZE_C*32-1:0] dir_table();
    logic [DIR_SIZE_C*32-1:0] t;
    logic                     present;
    t = '0;
    for (int n = 0; n < CHI_N_BLOCKS_C; n++) begin
      present = (CHI_BLK_FEATURE_TBL_C[n] == CHI_FEATURE_ALWAYS_C) || FEATURES_C[CHI_BLK_FEATURE_TBL_C[n] % 32];
      t[(n * DIR_WORDS_C + CHI_DIR_REG_BLOCK_C / 4) * 32 +: 32] =
          (32'(present) << CHI_DIR_BLOCK_PRESENT_LSB_C) |
          (32'(CHI_BLK_FEATURE_TBL_C[n]) << CHI_DIR_BLOCK_FEATURE_LSB_C) |
          (32'(CHI_BLK_IDENT_TBL_C[n]) << CHI_DIR_BLOCK_IDENT_LSB_C);
      t[(n * DIR_WORDS_C + CHI_DIR_REG_OFFSET_C / 4) * 32 +: 32] = 32'(CHI_BLK_OFFSET_TBL_C[n]);
      t[(n * DIR_WORDS_C + CHI_DIR_REG_BYTES_C / 4) * 32 +: 32]  = 32'(CHI_BLK_BYTES_TBL_C[n]);
    end
    return t;
  endfunction
  localparam logic [DIR_SIZE_C*32-1:0] DIR_C = dir_table();

  // ---- state ----------------------------------------------------------------
  logic [N_IRQ_C-1:0]                   irq_enable_r;  //! CHI_IRQ_ENABLE
  logic [31:0]                          alive_r;       //! CHI_HOST_ALIVE, the last value written
  logic [CHI_HOST_AGE_MS_WIDTH_C-1:0]   age_ms_r;      //! CHI_HOST_AGE: ms since that write, saturating
  logic [CHI_BUS_ERR_COUNT_WIDTH_C-1:0] bus_err_r;     //! CHI_BUS_ERR: refusals, saturating
  logic                                 ack_r;         //! the answer to last cycle's request
  logic [31:0]                          rdata_r;       //! its read data
  logic                                 reload_r;      //! the reload pulse
  //! The driven PHY pins, one bit per slot; a slot past INTERFACES_P is never written, so it stays 0.
  logic [SLOTS_C-1:0]                   mdc_r, mdio_r, mdio_oe_r, rst_r;
  logic [SLOTS_C-1:0]                   mdio_in_w, int_in_w;  //! the read PHY pins, synchronised, per slot

  // ---- the PHY pins ----------------------------------------------------------
  if (PHY_PINS_P) begin : g_phy_sync
    (* ASYNC_REG = "TRUE" *) logic [INTERFACES_P-1:0] mdio_meta_r, mdio_sync_r;  //! MDIO pins, two flops
    (* ASYNC_REG = "TRUE" *) logic [INTERFACES_P-1:0] int_meta_r, int_sync_r;    //! PHY interrupts, two flops
    always_ff @(posedge clk_i) begin : sync
      if (!rst_n) begin
        mdio_meta_r <= '0;
        mdio_sync_r <= '0;
        int_meta_r  <= '0;
        int_sync_r  <= '0;
      end else begin
        mdio_meta_r <= phy_mdio_i;
        mdio_sync_r <= mdio_meta_r;
        int_meta_r  <= phy_int_i;
        int_sync_r  <= int_meta_r;
      end
    end : sync
    assign mdio_in_w = SLOTS_C'(mdio_sync_r);
    assign int_in_w  = SLOTS_C'(int_sync_r);
  end : g_phy_sync
  else begin : g_no_phy
    assign mdio_in_w = '0;
    assign int_in_w  = '0;
    logic unused_pins_w;  //! an image without the pins reads none of them
    assign unused_pins_w = ^{phy_mdio_i, phy_int_i};
  end : g_no_phy

  assign phy_mdc_o     = mdc_r[INTERFACES_P-1:0];
  assign phy_mdio_o    = mdio_r[INTERFACES_P-1:0];
  assign phy_mdio_oe_o = mdio_oe_r[INTERFACES_P-1:0];
  assign phy_rst_o     = rst_r[INTERFACES_P-1:0];

  // ---- the interrupt summary -----------------------------------------------
  logic [N_IRQ_C-1:0] irq_status_w;  //! CHI_IRQ_STATUS: each source's level
  always_comb begin : irq_sources
    irq_status_w = '0;
    irq_status_w[CHI_IRQ_STATUS_MBX_LSB_C] = irq_mbx_i;
    irq_status_w[CHI_IRQ_STATUS_CSR_LSB_C] = irq_csr_i;
    irq_status_w[CHI_IRQ_STATUS_PHY_LSB_C] = |int_in_w;
  end : irq_sources
  assign irq_o = |(irq_status_w & irq_enable_r);

  // ---- the access decode -----------------------------------------------------
  localparam logic [ADDR_W_C-1:0] A_RELOAD_C = ADDR_W_C'(CHI_REG_RELOAD_C / 4);
  localparam logic [ADDR_W_C-1:0] A_ENABLE_C = ADDR_W_C'(CHI_REG_IRQ_ENABLE_C / 4);
  localparam logic [ADDR_W_C-1:0] A_ALIVE_C  = ADDR_W_C'(CHI_REG_HOST_ALIVE_C / 4);
  localparam logic [ADDR_W_C-1:0] A_PHY_C    = ADDR_W_C'(CHI_PHY_BASE_C / 4);
  localparam logic [ADDR_W_C-1:0] A_DIR_C    = ADDR_W_C'(CHI_DIR_BASE_C / 4);

  logic                          wr_w;       //! a whole-word write
  logic                          part_w;     //! a write with a partial strobe: refused
  logic                          key_w;      //! a whole-word write of the reload key
  logic                          bad_key_w;  //! a whole-word write of anything else to CHI_RELOAD: refused
  logic                          is_phy_w;   //! the address is the slot of an interface the image has
  logic                          is_dir_w;   //! the address is inside the directory
  logic [$clog2(SLOTS_C)-1:0]    slot_w;     //! which PHY slot: the address's own bits (one word per slot)
  logic [$clog2(DIR_SIZE_C)-1:0] dir_w;      //! which directory word: the address's own bits
  assign wr_w      = req_i && we_i && (be_i == 4'hF);
  assign part_w    = req_i && we_i && (be_i != 4'hF);
  assign key_w     = wr_w && (addr_i == A_RELOAD_C) && (wdata_i == CHI_RELOAD_KEY_C);
  assign bad_key_w = wr_w && (addr_i == A_RELOAD_C) && (wdata_i != CHI_RELOAD_KEY_C);
  assign slot_w    = addr_i[$clog2(SLOTS_C)-1:0];
  assign dir_w     = addr_i[$clog2(DIR_SIZE_C)-1:0];
  assign is_phy_w  = PHY_PINS_P && (addr_i >= A_PHY_C) && (addr_i < A_PHY_C + ADDR_W_C'(INTERFACES_P));
  assign is_dir_w  = (addr_i >= A_DIR_C) && (addr_i < A_DIR_C + ADDR_W_C'(DIR_SIZE_C));

  //! The word a read of `addr_i` answers.
  logic [31:0] read_w;
  always_comb begin : read_mux
    read_w = 32'd0;
    if (is_dir_w) begin
      read_w = DIR_C[dir_w * 32 +: 32];
    end else if (is_phy_w) begin
      read_w[CHI_PHY_MDC_LSB_C]     = mdc_r[slot_w];
      read_w[CHI_PHY_MDIO_O_LSB_C]  = mdio_r[slot_w];
      read_w[CHI_PHY_MDIO_OE_LSB_C] = mdio_oe_r[slot_w];
      read_w[CHI_PHY_MDIO_I_LSB_C]  = mdio_in_w[slot_w];
      read_w[CHI_PHY_PHY_RST_LSB_C] = rst_r[slot_w];
      read_w[CHI_PHY_PHY_INT_LSB_C] = int_in_w[slot_w];
    end else begin
      case (addr_i)
        ADDR_W_C'(CHI_REG_ID_C / 4):         read_w = ID_C;
        ADDR_W_C'(CHI_REG_HOST_C / 4):       read_w = HOST_C;
        ADDR_W_C'(CHI_REG_FEATURES_C / 4):   read_w = FEATURES_C;
        ADDR_W_C'(CHI_REG_SHAPE_C / 4):      read_w = SHAPE_C;
        ADDR_W_C'(CHI_REG_BUILD_LO_C / 4):   read_w = BUILD_P[31:0];
        ADDR_W_C'(CHI_REG_BUILD_HI_C / 4):   read_w = BUILD_P[63:32];
        ADDR_W_C'(CHI_REG_DIR_COUNT_C / 4):  read_w = 32'(CHI_N_BLOCKS_C) << CHI_DIR_COUNT_COUNT_LSB_C;
        ADDR_W_C'(CHI_REG_IRQ_STATUS_C / 4): read_w = 32'(irq_status_w);
        A_ENABLE_C:                          read_w = 32'(irq_enable_r);
        A_ALIVE_C:                           read_w = alive_r;
        ADDR_W_C'(CHI_REG_HOST_AGE_C / 4):   read_w = 32'(age_ms_r) << CHI_HOST_AGE_MS_LSB_C;
        ADDR_W_C'(CHI_REG_BUS_ERR_C / 4):    read_w = 32'(bus_err_r) << CHI_BUS_ERR_COUNT_LSB_C;
        default:                             read_w = 32'd0;  // CHI_RELOAD is write-only; holes read 0
      endcase
    end
  end : read_mux

  // ---- the registers ---------------------------------------------------------
  logic refuse_w;  //! one refusal to count this cycle: one access at a time reaches the window
  assign refuse_w = part_w || bad_key_w || refused_p_i;

  always_ff @(posedge clk_i) begin : regs
    if (!rst_n) begin
      irq_enable_r <= '0;
      alive_r      <= '0;
      age_ms_r     <= '1;
      bus_err_r    <= '0;
      ack_r        <= 1'b0;
      rdata_r      <= '0;
      reload_r     <= 1'b0;
      mdc_r        <= '0;
      mdio_r       <= '0;
      mdio_oe_r    <= '0;
      rst_r        <= '0;
    end else begin
      ack_r    <= req_i;
      rdata_r  <= (req_i && !we_i) ? read_w : 32'd0;
      reload_r <= key_w && RELOAD_P;
      if (refuse_w && bus_err_r != '1) bus_err_r <= bus_err_r + 1'b1;
      if (wr_w && addr_i == A_ENABLE_C) irq_enable_r <= wdata_i[N_IRQ_C-1:0];
      if (wr_w && addr_i == A_ALIVE_C) begin
        alive_r  <= wdata_i;
        age_ms_r <= '0;
      end else if (ms_tick_p_i && age_ms_r != '1) begin
        age_ms_r <= age_ms_r + 1'b1;
      end
      if (wr_w && is_phy_w) begin
        mdc_r[slot_w]     <= wdata_i[CHI_PHY_MDC_LSB_C];
        mdio_r[slot_w]    <= wdata_i[CHI_PHY_MDIO_O_LSB_C];
        mdio_oe_r[slot_w] <= wdata_i[CHI_PHY_MDIO_OE_LSB_C];
        rst_r[slot_w]     <= wdata_i[CHI_PHY_PHY_RST_LSB_C];
      end
    end
  end : regs

  assign ack_o      = ack_r;
  assign rdata_o    = rdata_r;
  assign reload_p_o = reload_r;

endmodule : KL_chi_regs

`default_nettype wire
