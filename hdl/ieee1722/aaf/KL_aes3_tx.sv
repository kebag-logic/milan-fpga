/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * KL_aes3_tx: sends pairs of samples as an AES3 or S/PDIF line; the other side of KL_aes3_rx.
 *
 * Use: no datapath builds it yet. It takes pairs as the other render front ends do (doc/audio_frontend_family.md).
 *
 * Clock: clk_audio_i sets the rate. A unit interval (UI) is OVERSAMPLE_P cycles, a frame is 128 UI, so 48 kHz needs
 * 24.576 MHz with OVERSAMPLE_P = 4. A FIFO of 8 pairs crosses from clk_i.
 *
 * Line (AES3-2009 4.1): biphase mark. The line changes at the start of each data bit, and in the middle too for a '1'.
 * The preambles are the same as in KL_aes3_rx: Z starts a block of 192 frames, X the other left subframes, Y the right
 * ones.
 *
 * Subframe (AES3-2009 Table 2), bit 0 first: [3:0] preamble, [27:4] sample, [28] V = smp_invalid_i, [29] U = 0,
 * [30] C, [31] P (even parity over [31:4]). C is bit n of cs_bits_i in frame n of the block and 0 from frame 32 on, the
 * same left and right. So the CRC that the professional format has in byte 23 is sent as 0.
 *
 * No new pair at the start of a frame: the last one is sent again and underrun_o counts it. A gap would cost the
 * receiver its lock. The first frame after a reset is always such a frame, with samples of 0.
 */

`default_nettype none

module KL_aes3_tx #(
  parameter int unsigned OVERSAMPLE_P = 4,    //! cycles of clk_audio_i per UI
  parameter int unsigned WORD_BITS_P  = 24,   //! bits sent of each sample, from the top: 16, 20 or 24; the rest is 0
  parameter bit          CONSUMER_P   = 1'b0  //! changes nothing here: the format is what cs_bits_i says
)(
  input  wire         clk_i,             //! clock of the pairs and the counters
  input  wire         rst_n,             //! active low, synchronous to clk_i
  input  wire         clk_audio_i,       //! clock of the line

  // ---- pairs in ----
  input  wire         pair_valid_i,      //! one cycle per pair; without pair_ready_o the pair is lost and not counted
  input  wire [23:0]  pair_l_i,          //! left sample
  input  wire [23:0]  pair_r_i,          //! right sample
  input  wire         smp_invalid_i,     //! the V bit now, a level: it does not go through the FIFO with a pair
  output wire         pair_ready_o,      //! 1 = the FIFO has room

  // ---- channel status ----
  input  wire [31:0]  cs_bits_i,         //! bits 0 to 31. Read once a block without a synchroniser, so keep them stable

  // ---- line and counters; frames_o wraps, the others stop at 65535 ----
  output wire         aes_tx_o,          //! the line
  output logic [31:0] frames_o,          //! frames started
  output logic [15:0] blocks_o,          //! blocks started
  output logic [15:0] underrun_o         //! frames that sent the last pair again
);

  // ---- constants ----
  localparam int unsigned BLOCK_FRAMES_C = 192;  //! frames of a block (AES3-2009 4.3)
  localparam int unsigned CS_SRC_BITS_C  = 32;   //! bits of cs_bits_i
  localparam int unsigned SUB_UI_C       = 64;   //! UI of a subframe
  localparam int unsigned PRE_UI_C       = 8;    //! UI of its preamble
  localparam int unsigned OSW_C          = (OVERSAMPLE_P < 2)
                                           ? 1 : $clog2(OVERSAMPLE_P);

  //! preambles: bit i = 1 changes the line at the start of UI i
  localparam logic [7:0] PRE_X_C = 8'b1100_1001;  //! runs 3-3-1-1
  localparam logic [7:0] PRE_Y_C = 8'b0110_1001;  //! runs 3-2-1-2
  localparam logic [7:0] PRE_Z_C = 8'b0011_1001;  //! runs 3-1-1-3

  // ---- pairs into clk_audio_i ----
  logic [1:0] arst_n_r;
  always_ff @(posedge clk_audio_i) begin : t_arst
    arst_n_r <= {arst_n_r[0], rst_n};
  end : t_arst
  wire arst_n_w = arst_n_r[1];

  wire         src_full_w;
  wire         src_empty_w;
  wire [47:0]  src_pair_w;
  logic        src_ren_r;
  cdc_pair_fifo #(.WIDTH(48), .LOG2D(3)) u_scdc (
    .wclk_i  (clk_i),
    .wrst_n  (rst_n),
    .wen_i   (pair_valid_i && !src_full_w),
    .wdata_i ({pair_l_i, pair_r_i}),
    .wfull_o (src_full_w),
    .rclk_i  (clk_audio_i),
    .rrst_n  (arst_n_w),
    .ren_i   (src_ren_r),
    .rdata_o (src_pair_w),
    .rempty_o(src_empty_w)
  );
  assign pair_ready_o = !src_full_w;

  //! smp_invalid_i in clk_audio_i
  logic [1:0] inv_s_r;

  // ---- clk_audio_i: the line ----
  logic [OSW_C-1:0] uicnt_r;             //! cycle of this UI
  logic [6:0]       uidx_r;              //! UI of this subframe, 0 to 63
  logic             subb_r;              //! 0 = left subframe, 1 = right
  logic [7:0]       fidx_r;              //! frame of the block, 0 to 191
  logic [23:0]      lcur_r, rcur_r;      //! the pair being sent
  logic [23:0]      lnxt_r, rnxt_r;      //! the pair for the next frame
  logic             nxt_vld_r;           //! it is there
  logic             src_rvld_r;          //! the FIFO's output is the pair just read
  logic             line_r;
  logic             csinit_r;            //! cs_bits_i was read since the reset
  logic             frame_p_r, block_p_r, under_p_r;

  wire ui_last_w  = (32'(uicnt_r) == OVERSAMPLE_P - 1);
  wire ui_first_w = (uicnt_r == '0);
  //! a frame starts
  wire frame_top_w = ui_first_w && (uidx_r == '0) && !subb_r;

  wire [23:0] smp_w = subb_r ? rcur_r : lcur_r;
  logic [CS_SRC_BITS_C-1:0] cs_lat_r;    //! cs_bits_i for this block
  wire  cs_bit_w = (32'(fidx_r) < CS_SRC_BITS_C) ? cs_lat_r[fidx_r[4:0]] : 1'b0;

  //! the subframe; [3:0] is not sent from here, the preamble is
  logic [31:0] sub_w;
  always_comb begin : t_subframe
    sub_w         = 32'h0;
    sub_w[27 -: WORD_BITS_P] = smp_w[23 -: WORD_BITS_P];
    sub_w[28]     = inv_s_r[1];          //! V
    sub_w[29]     = 1'b0;                //! U
    sub_w[30]     = cs_bit_w;            //! C
    sub_w[31]     = ^sub_w[30:4];        //! P
  end : t_subframe

  wire [7:0] pre_w = subb_r ? PRE_Y_C
                            : ((fidx_r == 8'd0) ? PRE_Z_C : PRE_X_C);

  //! data bit and half of it
  wire [6:0] duidx_w = uidx_r - 7'(PRE_UI_C);
  wire [4:0] cell_w  = 5'(duidx_w >> 1);
  wire       half_w  = duidx_w[0];
  wire [4:0] bidx_w  = cell_w + 5'd4;    //! its place in the subframe
  wire       bit_w   = sub_w[bidx_w];

  //! 1 = the line changes at the start of this UI
  wire tog_w = (32'(uidx_r) < PRE_UI_C) ? pre_w[uidx_r[2:0]]
                                        : (!half_w || bit_w);

  always_ff @(posedge clk_audio_i) begin : t_serial
    if (!arst_n_w) begin
      inv_s_r    <= '0;
      cs_lat_r   <= '0;
      csinit_r   <= 1'b0;
      uicnt_r    <= '0;
      uidx_r     <= '0;
      subb_r     <= 1'b0;
      fidx_r     <= '0;
      lcur_r     <= '0;
      rcur_r     <= '0;
      lnxt_r     <= '0;
      rnxt_r     <= '0;
      nxt_vld_r  <= 1'b0;
      line_r     <= 1'b0;
      src_ren_r  <= 1'b0;
      src_rvld_r <= 1'b0;
      frame_p_r  <= 1'b0;
      block_p_r  <= 1'b0;
      under_p_r  <= 1'b0;
    end else begin
      inv_s_r   <= {inv_s_r[0], smp_invalid_i};
      frame_p_r <= 1'b0;
      block_p_r <= 1'b0;
      under_p_r <= 1'b0;

      if (ui_first_w) line_r <= line_r ^ tog_w;

      //! a frame starts: take the next pair or send the last one again
      if (frame_top_w) begin
        frame_p_r <= 1'b1;
        if (fidx_r == 8'd0) block_p_r <= 1'b1;
        //! read at the last frame of a block, so frame 0 of the next one has the new bits
        if (!csinit_r || (32'(fidx_r) == BLOCK_FRAMES_C - 1)) begin
          cs_lat_r <= cs_bits_i;
          csinit_r <= 1'b1;
        end
        if (nxt_vld_r) begin
          lcur_r    <= lnxt_r;
          rcur_r    <= rnxt_r;
          nxt_vld_r <= 1'b0;
        end else begin
          under_p_r <= 1'b1;             //! lcur_r and rcur_r stay
        end
      end

      //! Get the next pair. The FIFO's output holds it one cycle after src_ren_r. A pair that comes in the cycle of a
      //! frame start is for the frame after.
      src_ren_r  <= !nxt_vld_r && !src_empty_w && !src_ren_r && !src_rvld_r;
      src_rvld_r <= src_ren_r;
      if (src_rvld_r) begin
        lnxt_r    <= src_pair_w[47:24];
        rnxt_r    <= src_pair_w[23:0];
        nxt_vld_r <= 1'b1;
      end

      if (ui_last_w) begin
        uicnt_r <= '0;
        if (32'(uidx_r) == SUB_UI_C - 1) begin
          uidx_r <= '0;
          subb_r <= !subb_r;
          if (subb_r) fidx_r <= (32'(fidx_r) == BLOCK_FRAMES_C - 1)
                                ? 8'd0 : fidx_r + 1'b1;
        end else begin
          uidx_r <= uidx_r + 1'b1;
        end
      end else begin
        uicnt_r <= uicnt_r + 1'b1;
      end
    end
  end : t_serial

  assign aes_tx_o = line_r;

  // ---- counters in clk_i ----
  wire frm_p_w, blk_p_w, und_p_w;
  cdc_pulse u_p_frm (.src_clk(clk_audio_i), .src_rst_n(arst_n_w),
                     .src_pulse(frame_p_r), .dest_clk(clk_i),
                     .dest_rst_n(rst_n), .dest_pulse(frm_p_w));
  cdc_pulse u_p_blk (.src_clk(clk_audio_i), .src_rst_n(arst_n_w),
                     .src_pulse(block_p_r), .dest_clk(clk_i),
                     .dest_rst_n(rst_n), .dest_pulse(blk_p_w));
  cdc_pulse u_p_und (.src_clk(clk_audio_i), .src_rst_n(arst_n_w),
                     .src_pulse(under_p_r), .dest_clk(clk_i),
                     .dest_rst_n(rst_n), .dest_pulse(und_p_w));

  always_ff @(posedge clk_i) begin : t_census
    if (!rst_n) begin
      frames_o   <= '0;
      blocks_o   <= '0;
      underrun_o <= '0;
    end else begin
      if (frm_p_w)                    frames_o   <= frames_o + 1'b1;
      if (blk_p_w && !(&blocks_o))    blocks_o   <= blocks_o + 1'b1;
      if (und_p_w && !(&underrun_o))  underrun_o <= underrun_o + 1'b1;
    end
  end : t_census

endmodule

`default_nettype wire
