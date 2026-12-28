/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * KL_aes3_rx: reads an AES3 or S/PDIF line and gives its audio as pairs of samples in clk_i.
 *
 * Use: no datapath builds it yet. Pairs come out as from the other capture front ends (doc/audio_frontend_family.md).
 *
 * Line (AES3-2009 4.1, IEC 60958-3 4.2): biphase mark, read by oversampling in clk_audio_i. Only the time between two
 * edges counts, so an inverted line reads the same. Each run is put into a class of 1, 2 or 3 unit intervals (UI), with
 * limits at 0.5, 1.5, 2.5 and 3.5.
 *   data bit   2 UI: one run of 2 = '0', two runs of 1 = '1'
 *   preamble   8 UI, four runs: Z 3-1-1-3 (left, starts a block), X 3-3-1-1 (left), Y 3-2-1-2 (right)
 * The UI is measured, no rate is set: first the shortest of HUNT_RUNS_P runs, then each run of 1 UI moves it by a
 * quarter of the difference. It is measured anew only after a reset or a dead line.
 *
 * Subframe (AES3-2009 Table 2), bit 0 first: [3:0] preamble, [27:4] sample, [28] V, [29] U, [30] C, [31] P (even
 * parity over [31:4]).
 *
 * Lock: pairs come out only while locked. It takes LOCK_BLOCKS_P blocks in a row without an error; a block is what
 * stands between two Z, its 192 frames are not counted. Lost at once by a parity error, a run that is not allowed in a
 * subframe, a wrong preamble, or a line without an edge for 2**RUN_W_P - 1 cycles.
 * A sample marked invalid (V = 1) costs neither the lock nor the pair; invalid_o counts it.
 *
 * Limits:
 *   At 4 or fewer, or at 8, cycles of clk_audio_i per UI a little jitter is enough to keep it from locking. At 4 and at
 *   8 pairs can be lost while locked_o stays 1 and no error is counted, at 8 without jitter too (#1256).
 *   A pair that finds the FIFO of 8 full is lost and not counted.
 *   Of the channel status only the first 32 bits of the left subframes come out. The CRC of the professional format is
 *   not checked, and the user bits U are not given out.
 */

`default_nettype none

module KL_aes3_rx #(
  parameter bit          CONSUMER_P    = 1'b0, //! format of the channel status: 0 = AES3 professional, 1 = S/PDIF
  parameter int unsigned WORD_BITS_P   = 24,   //! bits taken of each sample, from the top: 16, 20 or 24
  parameter int unsigned LOCK_BLOCKS_P = 2,    //! blocks in a row without an error before it locks
  parameter int unsigned HUNT_RUNS_P   = 64,   //! runs for the first measure of the UI; the first does not count
  parameter int unsigned RUN_W_P       = 12    //! width of the counter of cycles between two edges
)(
  input  wire         clk_i,             //! clock of all outputs
  input  wire         rst_n,             //! active low, synchronous to clk_i
  input  wire         clk_audio_i,       //! samples the line; for the rate see Limits above
  input  wire         aes_rx_i,          //! the line, asynchronous

  // ---- pairs out ----
  output logic        pair_valid_o,      //! one cycle per pair
  output logic [3:0]  pair_slot_o,       //! always 0
  output logic [23:0] pair_l_o,          //! left sample, from the top bit down, the rest 0
  output logic [23:0] pair_r_o,          //! right sample, the same
  output logic [31:0] pairs_captured_o,  //! pairs given out; wraps

  // ---- lock and channel status ----
  output logic        locked_o,          //! 1 = locked
  output logic        cs_valid_o,        //! 1 from the end of the first block on, also after the lock is lost
  output logic [31:0] cs_bits_o,         //! of the last block, which may have had errors
  output logic        cs_pro_o,          //! 1 = the source says professional
  output logic [3:0]  cs_fs_code_o,      //! code of the sample rate
  output logic [2:0]  cs_emphasis_o,     //! code of the emphasis
  output logic        cs_mismatch_o,     //! 1 = not the format CONSUMER_P sets; the audio goes on

  // ---- counters; they stop at 65535 and count without lock too, but for sync_loss_o ----
  output logic [15:0] blocks_o,          //! Z preambles
  output logic [15:0] parity_err_o,      //! subframes with a parity error
  output logic [15:0] invalid_o,         //! subframes with V = 1
  output logic [15:0] sync_loss_o        //! times the lock was lost
);

  // ---- constants ----
  localparam int unsigned BLOCK_FRAMES_C = 192; //! frames of a block (AES3-2009 4.3)
  localparam int unsigned CS_SNAP_BITS_C = 32;  //! bits of channel status given out
  localparam int unsigned SUB_CELLS_C    = 28;  //! bits of a subframe after its preamble
  localparam int unsigned RW_C           = RUN_W_P + 3; //! room for 3.5 UI
  localparam int unsigned LKW_C          = $clog2(LOCK_BLOCKS_P + 2);
  localparam int unsigned HTW_C          = $clog2(HUNT_RUNS_P + 1);

  //! classes of a run
  localparam logic [1:0] CL_BAD_C = 2'd0;  //! too short or too long
  localparam logic [1:0] CL_1UI_C = 2'd1;
  localparam logic [1:0] CL_2UI_C = 2'd2;
  localparam logic [1:0] CL_3UI_C = 2'd3;  //! only in a preamble

  //! a preamble is known by the class of its second run
  localparam logic [1:0] PRE_Z_C = 2'd1;   //! 3-1-1-3
  localparam logic [1:0] PRE_Y_C = 2'd2;   //! 3-2-1-2
  localparam logic [1:0] PRE_X_C = 2'd3;   //! 3-3-1-1

  typedef enum logic [1:0] { HUNT_S, SYNC_S, PRE_S, DATA_S } rstate_t;

  // ---- clk_audio_i: the line ----
  logic [1:0] arst_n_r;                  //! rst_n in clk_audio_i
  always_ff @(posedge clk_audio_i) begin : t_arst
    arst_n_r <= {arst_n_r[0], rst_n};
  end : t_arst
  wire arst_n_w = arst_n_r[1];

  //! two stages of synchroniser, a third to see an edge
  logic [2:0]         rxs_r;
  logic [RUN_W_P-1:0] ecnt_r;            //! cycles since the last edge
  logic [RUN_W_P-1:0] ui_r;              //! the UI as measured, in cycles
  logic [RUN_W_P-1:0] hmin_r;            //! HUNT_S: the shortest run so far
  logic [HTW_C-1:0]   hcnt_r;            //! HUNT_S: runs seen
  rstate_t            st_r;
  logic [1:0]         pidx_r;            //! which run of the preamble, 1 to 3
  logic [1:0]         ptype_r;           //! PRE_Z_C / PRE_Y_C / PRE_X_C
  logic [1:0]         pr2_r;             //! class of the second run, for the check of the fourth
  logic               half_r;            //! the first half of a '1' was seen
  logic [4:0]         cell_r;            //! data bits of this subframe so far
  logic [31:0]        sub_r;             //! the subframe so far
  logic [7:0]         fidx_r;            //! frame of the block, 0 to 191
  logic               have_a_r;          //! the left subframe of this frame is there
  logic [23:0]        lhold_r;           //! its sample
  logic [CS_SNAP_BITS_C-1:0] csacc_r;    //! channel status of this block so far
  logic [CS_SNAP_BITS_C-1:0] cssnap_r;   //! channel status of the block before
  logic               sawz_r;            //! a Z was seen: the next one ends a block
  logic               blkclean_r;        //! no error in this block so far
  logic [LKW_C-1:0]   clean_r;           //! blocks in a row without an error
  logic               locked_r;

  //! events for the counters
  logic parity_p_r, invalid_p_r, syncloss_p_r, block_p_r, csnew_p_r;

  //! FIFO write side
  logic        cap_wen_r;
  logic [47:0] cap_data_r;
  wire         cap_full_w;

  wire edge_w    = rxs_r[2] ^ rxs_r[1];
  wire estall_w  = &ecnt_r;              //! dead line: no edge until the counter is full

  //! the run that ends at this edge
  wire [RW_C-1:0] run_w = RW_C'(ecnt_r);
  wire [RW_C-1:0] ui_w  = RW_C'(ui_r);
  //! limits of the classes: 0.5, 1.5, 2.5 and 3.5 UI, halves cut off
  wire [RW_C-1:0] thr_lo_w = ui_w >> 1;
  wire [RW_C-1:0] thr_12_w = ui_w + (ui_w >> 1);
  wire [RW_C-1:0] thr_23_w = (ui_w << 1) + (ui_w >> 1);
  wire [RW_C-1:0] thr_hi_w = (ui_w << 1) + ui_w + (ui_w >> 1);
  wire [1:0] cls_w = (run_w <= thr_lo_w) ? CL_BAD_C :
                     (run_w <  thr_12_w) ? CL_1UI_C :
                     (run_w <  thr_23_w) ? CL_2UI_C :
                     (run_w <  thr_hi_w) ? CL_3UI_C : CL_BAD_C;
  //! a quarter of the way to the last run; both quarters are cut to whole cycles (#1256)
  wire [RUN_W_P-1:0] ui_blend_w = (ui_r - (ui_r >> 2)) + (ecnt_r >> 2);

  //! the sample of the subframe: the top WORD_BITS_P bits of [27:4]
  wire [23:0] smp_w = 24'({sub_r[27 -: WORD_BITS_P],
                           {(24 - WORD_BITS_P){1'b0}}});

  //! a data bit ends. A run of 2 UI after the first half of a '1' is an error, not the end of a bit
  wire cell_done_w = ((cls_w == CL_2UI_C) && !half_r)
                  || ((cls_w == CL_1UI_C) &&  half_r);
  wire cell_bit_w  = (cls_w == CL_1UI_C);
  wire [4:0] cell_idx_w = cell_r + 5'd4;   //! its place in the subframe

  //! all three preambles have 1 UI as third run, and their second and fourth make 4 UI
  wire pre_ok_w = (pidx_r == 2'd1) ? (cls_w != CL_BAD_C)
                : (pidx_r == 2'd2) ? (cls_w == CL_1UI_C)
                : ((3'(pr2_r) + 3'(cls_w)) == 3'd4);

  //! the errors that cost the lock, at an edge
  wire pre_bad_w  = (st_r == PRE_S) && !pre_ok_w;
  wire data_bad_w = (st_r == DATA_S)
                 && ((cls_w == CL_BAD_C) || (cls_w == CL_3UI_C)
                     || ((cls_w == CL_2UI_C) && half_r));
  wire sub_end_w  = (st_r == DATA_S) && cell_done_w
                 && (32'(cell_r) == SUB_CELLS_C - 1);
  //! P itself is not in sub_r yet
  wire par_bad_w  = sub_end_w && (^{sub_r[30:4], cell_bit_w});
  wire err_w      = edge_w && (pre_bad_w || data_bad_w || par_bad_w);
  //! the fourth run ends a preamble
  wire pre_end_w  = edge_w && (st_r == PRE_S) && pre_ok_w && (pidx_r == 2'd3);

  always_ff @(posedge clk_audio_i) begin : t_recover
    if (!arst_n_w) begin
      rxs_r        <= '0;
      ecnt_r       <= '0;
      ui_r         <= '0;
      hmin_r       <= '1;
      hcnt_r       <= '0;
      st_r         <= HUNT_S;
      pidx_r       <= '0;
      ptype_r      <= '0;
      pr2_r        <= '0;
      half_r       <= 1'b0;
      cell_r       <= '0;
      sub_r        <= '0;
      fidx_r       <= '0;
      have_a_r     <= 1'b0;
      lhold_r      <= '0;
      csacc_r      <= '0;
      cssnap_r     <= '0;
      sawz_r       <= 1'b0;
      blkclean_r   <= 1'b0;
      clean_r      <= '0;
      locked_r     <= 1'b0;
      parity_p_r   <= 1'b0;
      invalid_p_r  <= 1'b0;
      syncloss_p_r <= 1'b0;
      block_p_r    <= 1'b0;
      csnew_p_r    <= 1'b0;
      cap_wen_r    <= 1'b0;
      cap_data_r   <= '0;
    end else begin
      rxs_r        <= {rxs_r[1:0], aes_rx_i};
      parity_p_r   <= 1'b0;
      invalid_p_r  <= 1'b0;
      syncloss_p_r <= 1'b0;
      block_p_r    <= 1'b0;
      csnew_p_r    <= 1'b0;
      cap_wen_r    <= 1'b0;

      if (edge_w)          ecnt_r <= {{(RUN_W_P-1){1'b0}}, 1'b1};
      else if (!estall_w)  ecnt_r <= ecnt_r + 1'b1;

      if (estall_w && !edge_w) begin
        // a dead line: measure the UI anew
        if (locked_r) syncloss_p_r <= 1'b1;
        locked_r <= 1'b0;
        clean_r  <= '0;
        st_r     <= HUNT_S;
        hmin_r   <= '1;
        hcnt_r   <= '0;
        half_r   <= 1'b0;
        have_a_r <= 1'b0;
        sawz_r   <= 1'b0;
      end else if (edge_w) begin
        if ((st_r != HUNT_S) && (cls_w == CL_1UI_C)) ui_r <= ui_blend_w;

        unique case (st_r)
          // measure the UI
          HUNT_S: begin
            //! The first run began before this state, so it can be too short.
            if ((hcnt_r != '0) && (ecnt_r < hmin_r)) hmin_r <= ecnt_r;
            hcnt_r <= hcnt_r + 1'b1;
            if (32'(hcnt_r) == HUNT_RUNS_P - 1) begin
              ui_r <= (ecnt_r < hmin_r) ? ecnt_r : hmin_r;
              st_r <= SYNC_S;
            end
          end

          // wait for the run of 3 UI that opens a preamble; other runs are no error here
          SYNC_S: begin
            if (cls_w == CL_3UI_C) begin
              st_r   <= PRE_S;
              pidx_r <= 2'd1;
            end
          end

          // the other three runs of the preamble
          PRE_S: begin
            if (!pre_ok_w) begin
              st_r <= SYNC_S;
            end else begin
              if (pidx_r == 2'd1) begin
                ptype_r <= cls_w;
                pr2_r   <= cls_w;
              end
              pidx_r <= pidx_r + 1'b1;
              if (pidx_r == 2'd3) begin
                st_r   <= DATA_S;
                half_r <= 1'b0;
                cell_r <= '0;
                sub_r  <= '0;
              end
            end
          end

          // the 28 data bits
          DATA_S: begin
            if (data_bad_w) begin
              //! a run of 3 UI can be the start of the next preamble
              half_r <= 1'b0;
              pidx_r <= 2'd1;
              st_r   <= (cls_w == CL_3UI_C) ? PRE_S : SYNC_S;
            end else if (!cell_done_w) begin
              half_r <= 1'b1;
            end else begin
              half_r          <= 1'b0;
              sub_r[cell_idx_w] <= cell_bit_w;
              if (32'(cell_r) == SUB_CELLS_C - 1) st_r   <= SYNC_S;
              else                                cell_r <= cell_r + 1'b1;
            end
          end
          default: st_r <= HUNT_S;
        endcase

        // the end of a preamble: count frames and blocks
        if (pre_end_w) begin
          if (ptype_r == PRE_Z_C) begin
            block_p_r <= 1'b1;
            sawz_r    <= 1'b1;
            if (sawz_r) begin
              //! a block ends: give out its channel status, count it for the lock
              cssnap_r  <= csacc_r;
              csnew_p_r <= 1'b1;
              if (blkclean_r) begin
                if (32'(clean_r) < LOCK_BLOCKS_P) clean_r <= clean_r + 1'b1;
                if (32'(clean_r) + 1 >= LOCK_BLOCKS_P) locked_r <= 1'b1;
              end else begin
                clean_r <= '0;
              end
            end
            blkclean_r <= 1'b1;
            csacc_r    <= '0;
            fidx_r     <= '0;
            have_a_r   <= 1'b0;
          end else if (ptype_r == PRE_X_C) begin
            fidx_r   <= (32'(fidx_r) == BLOCK_FRAMES_C - 1)
                        ? 8'd0 : fidx_r + 1'b1;
            have_a_r <= 1'b0;
          end
        end

        // the end of a subframe
        if (sub_end_w) begin
          if (sub_r[28]) invalid_p_r <= 1'b1;
          if (par_bad_w) parity_p_r  <= 1'b1;
          if (ptype_r == PRE_Y_C) begin
            //! the right one ends the frame
            if (have_a_r && locked_r && !cap_full_w && !par_bad_w) begin
              cap_wen_r  <= 1'b1;
              cap_data_r <= {lhold_r, smp_w};
            end
            have_a_r <= 1'b0;
          end else begin
            lhold_r  <= smp_w;
            have_a_r <= 1'b1;
            if (32'(fidx_r) < CS_SNAP_BITS_C) csacc_r[fidx_r[4:0]] <= sub_r[30];
          end
        end

        // an error
        if (err_w) begin
          if (locked_r) syncloss_p_r <= 1'b1;
          locked_r   <= 1'b0;
          clean_r    <= '0;
          blkclean_r <= 1'b0;
          have_a_r   <= 1'b0;
        end
      end
    end
  end : t_recover

  // ---- pairs into clk_i ----
  wire        cap_rempty_w;
  wire [47:0] cap_pair_w;
  logic       cap_ren_r;
  cdc_pair_fifo #(.WIDTH(48), .LOG2D(3)) u_acdc (
    .wclk_i  (clk_audio_i),
    .wrst_n  (arst_n_w),
    .wen_i   (cap_wen_r),
    .wdata_i (cap_data_r),
    .wfull_o (cap_full_w),
    .rclk_i  (clk_i),
    .rrst_n  (rst_n),
    .ren_i   (cap_ren_r),
    .rdata_o (cap_pair_w),
    .rempty_o(cap_rempty_w)
  );

  //! One pair is read at a time. rdata_o holds until the next ren_i, so the outputs take it as it is.
  always_ff @(posedge clk_i) begin : t_pop
    if (!rst_n) begin
      pair_valid_o     <= 1'b0;
      cap_ren_r        <= 1'b0;
      pairs_captured_o <= '0;
    end else begin
      pair_valid_o <= cap_ren_r;
      cap_ren_r    <= !cap_rempty_w && !cap_ren_r && !pair_valid_o;
      if (pair_valid_o) pairs_captured_o <= pairs_captured_o + 1'b1;
    end
  end : t_pop

  always_comb begin : t_pair_out
    pair_slot_o = 4'd0;
    pair_l_o    = cap_pair_w[47:24];
    pair_r_o    = cap_pair_w[23:0];
  end : t_pair_out

  // ---- counters and channel status in clk_i ----
  wire par_p_w, inv_p_w, los_p_w, blk_p_w, csn_p_w;
  cdc_pulse u_p_par (.src_clk(clk_audio_i), .src_rst_n(arst_n_w),
                     .src_pulse(parity_p_r), .dest_clk(clk_i),
                     .dest_rst_n(rst_n), .dest_pulse(par_p_w));
  cdc_pulse u_p_inv (.src_clk(clk_audio_i), .src_rst_n(arst_n_w),
                     .src_pulse(invalid_p_r), .dest_clk(clk_i),
                     .dest_rst_n(rst_n), .dest_pulse(inv_p_w));
  cdc_pulse u_p_los (.src_clk(clk_audio_i), .src_rst_n(arst_n_w),
                     .src_pulse(syncloss_p_r), .dest_clk(clk_i),
                     .dest_rst_n(rst_n), .dest_pulse(los_p_w));
  cdc_pulse u_p_blk (.src_clk(clk_audio_i), .src_rst_n(arst_n_w),
                     .src_pulse(block_p_r), .dest_clk(clk_i),
                     .dest_rst_n(rst_n), .dest_pulse(blk_p_w));
  cdc_pulse u_p_csn (.src_clk(clk_audio_i), .src_rst_n(arst_n_w),
                     .src_pulse(csnew_p_r), .dest_clk(clk_i),
                     .dest_rst_n(rst_n), .dest_pulse(csn_p_w));

  //! locked_r in clk_i
  logic [1:0] lock_s_r;

  always_ff @(posedge clk_i) begin : t_census
    if (!rst_n) begin
      lock_s_r     <= '0;
      blocks_o     <= '0;
      parity_err_o <= '0;
      invalid_o    <= '0;
      sync_loss_o  <= '0;
      cs_valid_o   <= 1'b0;
      cs_bits_o    <= '0;
    end else begin
      lock_s_r <= {lock_s_r[0], locked_r};
      if (blk_p_w && !(&blocks_o))     blocks_o     <= blocks_o + 1'b1;
      if (par_p_w && !(&parity_err_o)) parity_err_o <= parity_err_o + 1'b1;
      if (inv_p_w && !(&invalid_o))    invalid_o    <= invalid_o + 1'b1;
      if (los_p_w && !(&sync_loss_o))  sync_loss_o  <= sync_loss_o + 1'b1;
      //! cssnap_r changes together with its event and then holds for a block, so it is stable when the event is here.
      if (csn_p_w) begin
        cs_bits_o  <= cssnap_r;
        cs_valid_o <= 1'b1;
      end
    end
  end : t_census

  assign locked_o = lock_s_r[1];

  //! CONSUMER_P changes nothing but this
  always_comb begin : t_cs_decode
    cs_pro_o      = cs_bits_o[0];
    cs_mismatch_o = cs_valid_o && (cs_bits_o[0] == CONSUMER_P);
    if (CONSUMER_P) begin
      cs_emphasis_o = cs_bits_o[5:3];             //! byte 0, bits 5:3
      cs_fs_code_o  = cs_bits_o[27:24];           //! byte 3, bits 3:0
    end else begin
      cs_emphasis_o = cs_bits_o[4:2];             //! byte 0, bits 4:2
      cs_fs_code_o  = {2'b00, cs_bits_o[7:6]};    //! byte 0, bits 7:6
    end
  end : t_cs_decode

endmodule

`default_nettype wire
