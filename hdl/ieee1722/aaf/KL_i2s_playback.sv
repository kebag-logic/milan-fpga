/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * KL_i2s_playback: plays two channels of the received audio on an I2S DAC (Pmod I2S2, CS4344), without the CPU.
 *
 *   clk_i         frames of 32-bit samples -> pairs (left, right) of 24 bits -> main FIFO -> cdc_pair_fifo
 *   clk_audio_i   cdc_pair_fifo -> serializer, 64 bits a frame, 48 kHz
 *
 * It only watches the audio stream and never holds it up.
 *
 * Clock    MCLK, SCLK and LRCK are clk_audio_i divided by 2, 8 and 512. Do not make them with a fractional
 *          accumulator: its edges move by a period of clk_i, and the DAC turned that into strong distortion
 *          at every level (THD+N -4.5 dB).
 * Fill     The main FIFO starts to give pairs when it holds SETPOINT_P of them. cdc_pair_fifo then takes four and
 *          stays full while it plays. The delay is the fill of both FIFOs, and the target counts both (#1245). It moves
 *          with the difference of the two clocks, and only these three correct it:
 *            empty        the main FIFO fills up to the target again before it gives the next pair. When cdc_pair_fifo
 *                         is empty too, the DAC gets the last pair again and again, one underrun for each frame.
 *            full         the queue in front of it fills too, then new pairs are lost, an overrun
 *            recenter_p_i when the fill is off the target, the main FIFO is emptied and fills up to it again. The
 *                         delay is then the same as after the start. A request that comes while the FIFOs fill waits
 *                         until they have
 *          "On the target" allows one pair to either side. That fits a feed of one pair for each audio frame, as the
 *          channel map gives it. With several pairs at once the fill is often further off, and a recentre is a gap.
 */

`default_nettype none

module KL_i2s_playback #(
  parameter int MCLK_DIV_LOG2 = 2,      //! not used; keeps the interface as it was
  parameter int CLK_FREQ_HZ   = 50_000_000, //! frequency of clk_i, Hz; gives the millisecond of converged_o
  parameter int FIFO_LOG2     = 9,      //! the main FIFO holds 2^FIFO_LOG2 pairs
  parameter int SETPOINT_P    = 0       //! target fill of both FIFOs, pairs, below 2^FIFO_LOG2; 0: half of that
)(
  input  wire         clk_i,            //! clock of the audio stream, the FIFO and the status
  input  wire         rst_n,            //! synchronous reset, active low, in clk_i
  input  wire         clk_audio_i,      //! audio clock, 24.576 MHz from an MMCM
  input  wire         servo_en_i,       //! not used: KL_mmcm_drp_servo steers the audio clock

  // ---- the audio stream, watched: a beat counts when valid and ready are 1 ----
  //! two words of 32 bits, first octet in the lowest byte; the upper 24 bits of a word are played
  input  wire [63:0]  pcm_tdata_i,
  input  wire         pcm_tvalid_i,
  input  wire         pcm_tready_i,
  input  wire         pcm_tlast_i,       //! end of a packet, which holds whole frames
  // ---- pairs from the low-pass filter (KL_pcm_lpf), in the same layout ----
  input  wire [63:0]  lpf_tdata_i,       //! one pair: left in the lower word, right in the upper one
  input  wire         lpf_tvalid_i,      //! a pair is there; it is taken when lpf_active_i is 1, nothing holds it back
  input  wire         lpf_active_i,      //! 1: play these pairs, not the audio stream
  //! channels of a frame, 1 to 8; any other value counts as 2. Channel 0 is played left and channel 1 right, the others
  //! are skipped. With one channel the right side is 0
  input  wire [7:0]   wire_chans_i,

  // ---- to the DAC, in the domain of clk_audio_i ----
  output logic        i2s_mclk_o,        //! master clock, clk_audio_i / 2
  output logic        i2s_sclk_o,        //! bit clock, clk_audio_i / 8
  output logic        i2s_lrck_o,        //! frame clock, clk_audio_i / 512; 0: left, 1: right
  output logic        i2s_sdin_o,        //! serial data, highest bit first, one SCLK after LRCK

  // ---- status, in the domain of clk_i (registers I2SPB_STAT, I2SPB_TRIM, I2SPB_DBG) ----
  input  wire         clr_under_i,       //! pulse: underruns_o starts again
  input  wire         clr_over_i,        //! pulse: overruns_o starts again
  output logic [15:0] underruns_o,       //! audio frames without a new pair; stops at 0xFFFF
  output logic [15:0] overruns_o,        //! clocks in which a pair was lost; stops at 0xFFFF
  output logic signed [15:0] trim_o,     //! always 0; the register stays
  //! pulse: a new grandmaster. Off the target, playback starts again with the target's delay: one gap. On it, no change
  input  wire         recenter_p_i,
  //! pairs that wait to be played, in both FIFOs. During a prefill without those still left from before it: 0 can then
  //! mean up to 4 pairs that still go out
  output logic [15:0] fill_o,
  output logic        media_reset_p_o,   //! pulse: an overrun, a recentre, or the main FIFO ran empty
  output logic        converged_o,       //! fill_o was near the target for 100 ms; 0 again when far off (RESET_BAND_C)
  //! the 32 bits that went out in the last left half, to check the serial line without a scope. The sample is
  //! (dbg_frame_o >> 7) & 0xFFFFFF, as I2S sends it one bit late
  output logic [31:0] dbg_frame_o
);

  assign trim_o = 16'sd0;

  // ---- pairs out of the audio stream --------------------------------------------------------------------------------
  // A beat holds two samples. pos_r counts the samples modulo the channels, so one counter serves every width from 1 to
  // 8 (8 is 0 in three bits, and pos_r wraps there). With an odd number of channels, a frame can start in the upper
  // half of a beat: lhold_r keeps that sample until the next beat brings channel 1. With one channel, a beat gives two
  // pairs.
  wire        pcm_acc_w  = pcm_tvalid_i && pcm_tready_i;
  wire [2:0]  c_eff_w    = (wire_chans_i == 8'd0 || wire_chans_i > 8'd8)
                           ? 3'd2 : 3'(wire_chans_i);
  logic [2:0] pos_r;                     //! channel of the lower sample
  logic [23:0] lhold_r;                  //! channel 0, waits for channel 1

  wire [23:0] s0_w = {pcm_tdata_i[7:0],  pcm_tdata_i[15:8],
                      pcm_tdata_i[23:16]};  // lower sample
  wire [23:0] s1_w = {pcm_tdata_i[39:32], pcm_tdata_i[47:40],
                      pcm_tdata_i[55:48]};  // upper sample

  // channel of the lower sample, of the upper one, and of the next beat's lower one
  wire [2:0] p0_w = pos_r;
  wire [2:0] p1_w = (pos_r + 3'd1 == c_eff_w) ? 3'd0 : pos_r + 3'd1;
  wire [2:0] pn_w = (p1_w  + 3'd1 == c_eff_w) ? 3'd0 : p1_w  + 3'd1;

  wire [23:0] lpf_l_w = {lpf_tdata_i[7:0],  lpf_tdata_i[15:8],
                         lpf_tdata_i[23:16]};
  wire [23:0] lpf_r_w = {lpf_tdata_i[39:32], lpf_tdata_i[47:40],
                         lpf_tdata_i[55:48]};

  //! queue of four pairs in front of the main FIFO: up to two pairs come in a clock, one goes on
  logic [47:0] stg_r [0:3];
  logic [1:0]  stg_wp_r, stg_rp_r;
  logic [2:0]  stg_cnt_r;

  // ---- main FIFO and its target fill --------------------------------------------------------------------------------
  logic [47:0] fifo_r [0:(1<<FIFO_LOG2)-1];
  logic [FIFO_LOG2:0] wptr_r, rptr_r;
  wire  [FIFO_LOG2:0] fill_w  = wptr_r - rptr_r;
  wire                full_w  = fill_w[FIFO_LOG2];
  wire                empty_w = (fill_w == '0);
  localparam logic [FIFO_LOG2:0] MID_C = 1 << (FIFO_LOG2 - 1);
  //! The target is low, so the delay is short. The rest of the FIFO takes the fill's movements.
  localparam logic [FIFO_LOG2:0] SETPOINT_C =
      (SETPOINT_P == 0) ? MID_C : (FIFO_LOG2+1)'(SETPOINT_P);
  //! converged_o: 1 needs a fill less than CONV_BAND_C pairs off the target, 0 one more than RESET_BAND_C off
  localparam logic [FIFO_LOG2:0] CONV_BAND_C =
      (SETPOINT_P == 0) ? (FIFO_LOG2+1)'(64)  : (FIFO_LOG2+1)'(12);
  localparam logic [FIFO_LOG2:0] RESET_BAND_C =
      (SETPOINT_P == 0) ? (FIFO_LOG2+1)'(128) : (FIFO_LOG2+1)'(24);
  //! 0 when the band reaches below an empty FIFO. RESET_LO_C = 0: no low fill clears converged_o, not even 0
  localparam logic [FIFO_LOG2:0] CONV_LO_C =
      (SETPOINT_C > CONV_BAND_C)  ? (SETPOINT_C - CONV_BAND_C)  : '0;
  localparam logic [FIFO_LOG2:0] RESET_LO_C =
      (SETPOINT_C > RESET_BAND_C) ? (SETPOINT_C - RESET_BAND_C) : '0;
  localparam logic [FIFO_LOG2:0] PREFILL_LVL_C = SETPOINT_C;
  //! size of cdc_pair_fifo. It is full while it plays, so that many of the target's pairs always wait there. A size
  //! near the target would take them all, and the main FIFO would run empty in a healthy stream (#1245)
  localparam int CDC_LOG2_C = 2;
  logic prefill_r;   //! nothing leaves the main FIFO until it holds the target: one gap, not one at every sample
  //! pairs that cdc_pair_fifo took since the prefill, at most its size: from then on it stays full while it plays. The
  //! pairs it still holds from before the prefill are not counted
  logic [CDC_LOG2_C:0] crossed_r;
  wire  [FIFO_LOG2:0]  held_w = fill_w + (FIFO_LOG2+1)'(crossed_r);
  assign fill_o = 16'(held_w);
  //! one pair to either side: in each frame a pair comes and one leaves, at different moments
  wire on_target_w = (held_w + (FIFO_LOG2+1)'(1) >= SETPOINT_C) && (held_w <= SETPOINT_C + (FIFO_LOG2+1)'(1));

  //! write side of cdc_pair_fifo
  logic        cdc_wen_r;
  logic [47:0] cdc_wdata_r;
  wire         cdc_wfull_w;

  localparam int MS_DIV_C = CLK_FREQ_HZ / 1000;
  logic [$clog2(MS_DIV_C)-1:0] ms_div_r;
  logic [6:0]  conv_ms_r;      //! milliseconds near the target
  logic        was_filled_r;   //! the main FIFO held a pair since it last ran empty; recentre needs it
  logic        recenter_wait_r;  //! a request came while the FIFOs filled; it is judged when settled_w is 1
  wire         recenter_w = recenter_p_i || recenter_wait_r;
  wire         settled_w  = !prefill_r && crossed_r[CDC_LOG2_C] && was_filled_r;  //! playing, with cdc_pair_fifo full

  //! the pairs of this clock, A before B
  logic        pushA_w, pushB_w;
  logic [47:0] pairA_w, pairB_w;

  always_comb begin : walker_sel
    pushA_w = 1'b0; pushB_w = 1'b0;
    pairA_w = '0;   pairB_w = '0;
    if (lpf_active_i) begin
      pushA_w = lpf_tvalid_i;
      pairA_w = {lpf_l_w, lpf_r_w};
    end
    else if (pcm_acc_w) begin
      if (c_eff_w == 3'd1) begin
        pushA_w = 1'b1; pairA_w = {s0_w, 24'h0};
        pushB_w = 1'b1; pairB_w = {s1_w, 24'h0};
      end
      else if (p0_w == 3'd0) begin
        pushA_w = 1'b1; pairA_w = {s0_w, s1_w};
      end
      else if (p0_w == 3'd1) begin
        pushA_w = 1'b1; pairA_w = {lhold_r, s0_w};
      end
    end
  end : walker_sel

  wire        stg_drain_w = (stg_cnt_r != 3'd0) && !full_w;
  wire [2:0]  stg_space_w = 3'd4 - stg_cnt_r + (stg_drain_w ? 3'd1 : 3'd0);
  wire        wA_ok_w     = pushA_w && (stg_space_w >= 3'd1);
  wire        wB_ok_w     = pushB_w && (stg_space_w >= (pushA_w ? 3'd2 : 3'd1));
  wire [1:0]  stg_wr_n_w  = {1'b0, wA_ok_w} + {1'b0, wB_ok_w};
  wire        stg_drop_w  = (pushA_w && !wA_ok_w) || (pushB_w && !wB_ok_w);

  always_ff @(posedge clk_i) begin : producer_side
    if (!rst_n) begin
      pos_r <= '0; lhold_r <= '0; wptr_r <= '0; rptr_r <= '0;
      stg_wp_r <= '0; stg_rp_r <= '0; stg_cnt_r <= '0;
      overruns_o <= '0; cdc_wen_r <= 1'b0; cdc_wdata_r <= '0;
      ms_div_r <= '0; conv_ms_r <= '0; converged_o <= 1'b0;
      media_reset_p_o <= 1'b0; was_filled_r <= 1'b0;
      prefill_r <= 1'b1; crossed_r <= '0; recenter_wait_r <= 1'b0;
    end
    else begin
      media_reset_p_o <= 1'b0;

      if (pcm_acc_w) begin
        pos_r <= pcm_tlast_i ? 3'd0 : pn_w;
        if (p1_w == 3'd0 && c_eff_w != 3'd1) lhold_r <= s1_w;
      end

      // into the queue, and from the queue into the main FIFO
      if (wA_ok_w) stg_r[stg_wp_r] <= pairA_w;
      if (wB_ok_w) stg_r[wA_ok_w ? 2'(stg_wp_r + 2'd1) : stg_wp_r] <= pairB_w;
      stg_wp_r  <= stg_wp_r + 2'(stg_wr_n_w);
      stg_cnt_r <= stg_cnt_r + 3'(stg_wr_n_w) - (stg_drain_w ? 3'd1 : 3'd0);
      if (stg_drain_w) begin
        fifo_r[wptr_r[FIFO_LOG2-1:0]] <= stg_r[stg_rp_r];
        stg_rp_r <= stg_rp_r + 2'd1;
        wptr_r   <= wptr_r + 1'b1;
      end
      if (stg_drop_w) begin
        media_reset_p_o <= was_filled_r;
        was_filled_r    <= 1'b0;
      end
      // a clear in the clock of a loss starts at 1, so that this loss counts
      if (clr_over_i)      overruns_o <= stg_drop_w ? 16'd1 : 16'd0;
      else if (stg_drop_w) overruns_o <= (&overruns_o) ? overruns_o
                                                       : overruns_o + 16'd1;
      if (!empty_w) was_filled_r <= 1'b1;

      if (!prefill_r && empty_w && was_filled_r) begin
        prefill_r       <= 1'b1;
        media_reset_p_o <= 1'b1;
        was_filled_r    <= 1'b0;
      end
      else if (prefill_r && fill_w >= PREFILL_LVL_C) prefill_r <= 1'b0;

      // from the main FIFO into cdc_pair_fifo
      cdc_wen_r <= 1'b0;
      if (!empty_w && !prefill_r && !cdc_wfull_w && !cdc_wen_r) begin
        cdc_wdata_r <= fifo_r[rptr_r[FIFO_LOG2-1:0]];
        rptr_r      <= rptr_r + 1'b1;
        cdc_wen_r   <= 1'b1;
      end
      // Pairs from before the prefill can still wait behind the crossing when the audio clock stands. It is then full
      // before it took four new ones.
      if (prefill_r) crossed_r <= '0;
      else if (!crossed_r[CDC_LOG2_C]) begin
        if (cdc_wfull_w)                 crossed_r <= (CDC_LOG2_C+1)'(1 << CDC_LOG2_C);
        else if (!empty_w && !cdc_wen_r) crossed_r <= crossed_r + 1'b1;
      end

      // Once a millisecond. Between the two limits neither the count nor converged_o changes.
      ms_div_r <= (ms_div_r == MS_DIV_C - 1) ? '0 : ms_div_r + 1'b1;
      if (ms_div_r == MS_DIV_C - 1) begin
        if (held_w > CONV_LO_C &&
            held_w < SETPOINT_C + CONV_BAND_C) begin
          if (conv_ms_r != 7'd100) conv_ms_r <= conv_ms_r + 7'd1;
          else                     converged_o <= 1'b1;
        end
        else if ((RESET_LO_C != 0 && held_w < RESET_LO_C) ||
                 held_w > SETPOINT_C + RESET_BAND_C) begin
          conv_ms_r   <= '0;
          converged_o <= 1'b0;
        end
      end

      // This must stay last: its rptr_r wins over the step of the read above. On the target there is nothing to
      // correct. Otherwise the waiting pairs go and the prefill starts again, a gap of the target's length. While the
      // FIFOs fill, the fill does not tell the delay yet, so the request waits. converged_o waits for the next tick; a
      // tick in this clock still sees the old fill, and can clear it.
      recenter_wait_r <= recenter_w && !settled_w;
      if (recenter_w && settled_w && !on_target_w) begin
        rptr_r          <= wptr_r;
        prefill_r       <= 1'b1;
        was_filled_r    <= 1'b0;
        media_reset_p_o <= 1'b1;
        conv_ms_r       <= '0;
      end
    end
  end : producer_side

  // ---- from clk_i to clk_audio_i ------------------------------------------------------------------------------------
  logic [1:0] arst_n_r;                  //! rst_n in clk_audio_i
  wire        rd_empty_w;
  wire [47:0] rd_pair_w;
  logic       rd_en_r;

  cdc_pair_fifo #(.WIDTH(48), .LOG2D(CDC_LOG2_C)) u_cdc (
    .wclk_i  (clk_i),
    .wrst_n  (rst_n),
    .wen_i   (cdc_wen_r),
    .wdata_i (cdc_wdata_r),
    .wfull_o (cdc_wfull_w),
    .rclk_i  (clk_audio_i),
    .rrst_n  (arst_n_r[1]),
    .ren_i   (rd_en_r),
    .rdata_o (rd_pair_w),
    .rempty_o(rd_empty_w)
  );

  always_ff @(posedge clk_audio_i) begin : audio_rst_sync
    arst_n_r <= {arst_n_r[0], rst_n};
  end : audio_rst_sync

  //! clr_under_i in clk_audio_i
  wire clr_under_a_w;

  cdc_pulse u_clr_under_cdc (
    .src_clk    (clk_i),
    .src_rst_n  (rst_n),
    .src_pulse  (clr_under_i),
    .dest_clk   (clk_audio_i),
    .dest_rst_n (arst_n_r[1]),
    .dest_pulse (clr_under_a_w)
  );

  // ---- the clocks of the DAC and the serializer, in clk_audio_i -----------------------------------------------------
  logic [8:0]  adiv_r;                   //! counts one audio frame
  wire         mclk_w = adiv_r[0];
  wire         sclk_w = adiv_r[2];
  wire         lrck_w = adiv_r[8];
  //! SCLK falls: the data changes
  wire         sclk_fall_w = (adiv_r[2:0] == 3'b111);
  wire         frame_start_w = (adiv_r == 9'h1FF);   //! last clock of a frame

  logic [31:0] shift_r;                  //! bits still to send in this half
  logic [31:0] dbg_sh_r, dbg_frame_a_r;  //! bits sent: collecting, and the last left half
  logic [23:0] pend_right_r;             //! right sample of the frame
  logic [15:0] underrun_a_r;             //! underruns, in clk_audio_i
  logic [5:0]  bit_r;                    //! bits sent in this frame

  always_ff @(posedge clk_audio_i) begin : audio_engine
    if (!arst_n_r[1]) begin
      adiv_r <= '0; shift_r <= '0; pend_right_r <= '0;
      dbg_sh_r <= '0; dbg_frame_a_r <= '0;
      rd_en_r <= 1'b0;
      underrun_a_r <= '0; bit_r <= '0;
      i2s_mclk_o <= 1'b0; i2s_sclk_o <= 1'b0; i2s_lrck_o <= 1'b0;
      i2s_sdin_o <= 1'b0;
    end
    else begin
      adiv_r <= adiv_r + 1'b1;
      i2s_mclk_o <= mclk_w;
      i2s_sclk_o <= sclk_w;
      i2s_lrck_o <= lrck_w;
      rd_en_r <= 1'b0;

      // a clear in the clock of an underrun starts at 1, so that this frame counts
      if (clr_under_a_w)
        underrun_a_r <= (frame_start_w && rd_empty_w) ? 16'd1 : 16'd0;
      else if (frame_start_w && rd_empty_w)
        underrun_a_r <= (&underrun_a_r) ? underrun_a_r
                                        : underrun_a_r + 16'd1;

      // One pair for a frame. rd_pair_w keeps the last pair when the FIFO is empty, so the DAC gets it again.
      if (frame_start_w) begin
        if (!rd_empty_w) begin
          rd_en_r <= 1'b1;               // this pair goes out in the next frame
        end
        shift_r  <= {rd_pair_w[47:24], 8'h00};
        pend_right_r <= rd_pair_w[23:0];
        bit_r <= 6'd0;
      end
      else if (sclk_fall_w) begin
        bit_r <= bit_r + 6'd1;
        if (bit_r < 6'd32) dbg_sh_r <= {dbg_sh_r[30:0], i2s_sdin_o};
        if (bit_r == 6'd32) dbg_frame_a_r <= dbg_sh_r;
        // I2S wants the highest bit one SCLK after LRCK. LRCK changes when the half starts, and this first fall of SCLK
        // comes one SCLK later. One more bit in front would put the sign where the next bit belongs.
        if (bit_r == 6'd32) begin        // the right half starts
          i2s_sdin_o <= pend_right_r[23];
          shift_r    <= {pend_right_r[22:0], 9'h000};
        end
        else begin
          i2s_sdin_o <= shift_r[31];
          shift_r    <= {shift_r[30:0], 1'b0};
        end
      end
    end
  end : audio_engine

  // Each bit crosses to clk_i by itself, so a read can catch a value in the middle of a change. These two are for a
  // person who looks at the trend, not for logic.
  logic [15:0] under_meta_r, under_sync_r;
  logic [31:0] dbgf_meta_r, dbgf_sync_r;
  always_ff @(posedge clk_i) begin : under_cdc
    {under_sync_r, under_meta_r} <= {under_meta_r, underrun_a_r};
    {dbgf_sync_r, dbgf_meta_r}   <= {dbgf_meta_r, dbg_frame_a_r};
  end : under_cdc
  assign underruns_o = under_sync_r;
  assign dbg_frame_o = dbgf_sync_r;

  wire _unused_ok = &{1'b0, servo_en_i, MCLK_DIV_LOG2[0], pcm_tlast_i, 1'b0};

endmodule

`default_nettype wire
