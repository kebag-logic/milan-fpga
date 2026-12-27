// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
/*
 * KL_media_grid_align: makes the packet side's sample tick follow the audio side's frames.
 *
 * The audio interface and the packets both run at 48 kHz, but from different dividers: KL_media_nco gives exactly
 * 48 kHz, the pins of the AX7101 build 47,999.49 Hz. Left alone, they drift apart by a whole sample about every two
 * seconds, and KL_chan_map_capture repeats or drops one. This loop trims the NCO so that each audio frame comes at the
 * same time after a tick.
 *
 * Measure   A counter gives the clocks since the last tick. Its value at an audio frame, less the reference, is the
 *           error, with a resolution of one clock.
 * Reference The counter at the frame that closes the loop. A frame right on a tick would be a bad one: a little jitter
 *           would put it before the tick or after it. So the reference stays LOCK_KEEPOFF_CYC_P away from both ticks,
 *           and the loop pulls a frame that came nearer.
 * Control   Proportional and integral part once a frame. The integral part and the sum are limited to U_LIM_PPM16_P.
 * Open loop With sel_i = 0 or without audio frames the trim is 0, and the NCO runs at its nominal rate. The next frame
 *           closes the loop with a new reference. The loop is closed at INTERNAL too (#629).
 *
 * The chain: a followed clock source steers the audio clock (KL_mmcm_drp_servo), its frames steer the tick here.
 * Phase budget and measurements: docs/design/TIME_SYNC.md, "The guarded crossing".
 */

`default_nettype none

module KL_media_grid_align #(
  parameter int unsigned CLK_FREQ_HZ_P = 100_000_000, //! datapath clock, Hz
  parameter int unsigned FS_HZ_P       = 48_000,      //! sample rate, Hz
  //! proportional part: trim = -error x 2^KP_LOG2_P
  parameter int unsigned KP_LOG2_P     = 2,
  //! integral part: trim = -(sum of the errors) / 2^KI_LOG2_P
  parameter int unsigned KI_LOG2_P     = 12,
  //! limit of the trim, 1/16 ppm: 3200 is 200 ppm
  parameter int unsigned U_LIM_PPM16_P       = 3200,
  //! least distance of the reference from a tick, clocks. The default is 1/128 of a sample; 0 switches it off
  parameter int unsigned LOCK_KEEPOFF_CYC_P  = (CLK_FREQ_HZ_P / FS_HZ_P) / 128
)(
  input  wire                 clk_i,  //! datapath clock
  input  wire                 rst_n,  //! synchronous reset, active low
  input  wire                 sel_i,     //! 1: follow the audio frames. 0 only for a clock source outside the table
  input  wire                 frame_ev_i,//! pulse: audio frame
  input  wire                 tick_i,    //! pulse: sample tick of KL_media_nco
  //! trim for KL_media_nco in the step of U_LIM_PPM16_P; positive makes the tick faster
  output logic signed [15:0]  u_o,
  output logic                engaged_o, //! the loop is closed
  //! error in clocks; positive: the ticks are ahead of the frames
  output logic signed [15:0]  err_cyc_o
);

  //! clocks in a sample
  localparam int unsigned DIV_C     = CLK_FREQ_HZ_P / FS_HZ_P;
  localparam int unsigned TSTW_C    = $clog2(2 * DIV_C);
  //! no frame for four samples: the audio side has stopped
  localparam int unsigned TIMEOUT_C = 4 * DIV_C;
  localparam int unsigned TOW_C     = $clog2(TIMEOUT_C + 1);
  //! most whole samples counted in slip_r, so that the error fits err_cyc_o
  localparam int signed   SLIP_LIM_C = 8;
  localparam int unsigned ACCW_C    = 32;

  if (DIV_C < 16)
    $error("KL_media_grid_align: CLK_FREQ_HZ_P/FS_HZ_P = %0d leaves the detector under 4 bits of sub-sample resolution - this loop cannot bound phase inside a sample there.", DIV_C);
  if ((SLIP_LIM_C + 2) * DIV_C > 32767)
    $error("KL_media_grid_align: DIV_C=%0d puts the saturated fold plus the capture span past err_cyc_o's 16-bit range - the truncation would wrap the error sign. Lower SLIP_LIM_C or widen err_cyc_o.", DIV_C);
  if (U_LIM_PPM16_P > 32767 - (2 * DIV_C << KP_LOG2_P))
    $error("KL_media_grid_align: U_LIM_PPM16_P=%0d cannot absorb a pre-clamp proportional term of +/-%0d without widening u_o.", U_LIM_PPM16_P, 2 * DIV_C << KP_LOG2_P);
  if (2 * LOCK_KEEPOFF_CYC_P >= DIV_C)
    $error("KL_media_grid_align: LOCK_KEEPOFF_CYC_P=%0d leaves no lock target between the ticks of a %0d-cycle sample.", LOCK_KEEPOFF_CYC_P, DIV_C);

  // ---- error ----------------------------------------------------------------------------------------------------
  // The counter starts again at each tick, so the bare difference jumps by a sample when a frame passes a tick.
  // slip_r counts those whole samples. At each frame it goes down, stays or goes up, whichever brings the error
  // nearest to the last one, because between two frames the true error moves by far less than half a sample. The order
  // of the pulses cannot decide it: a frame and a tick may fall on the same clock.
  logic [TSTW_C-1:0]        tst_r;       //! clocks since the last tick, at most two samples
  logic [TSTW_C-1:0]        ref_r;       //! reference
  logic signed [4:0]        slip_r;      //! whole samples in the error
  logic [TOW_C-1:0]         quiet_r;     //! clocks since the last frame
  logic                     engaged_r;

  assign engaged_o = engaged_r;

  wire [TSTW_C-1:0] tst_next_w = tick_i ? '0
                               : (tst_r == TSTW_C'(2 * DIV_C - 1))
                                 ? tst_r : tst_r + 1'b1;

  //! the reference that a frame on this clock would give
  localparam logic [TSTW_C-1:0] KEEP_LO_C = TSTW_C'(LOCK_KEEPOFF_CYC_P);
  localparam logic [TSTW_C-1:0] KEEP_HI_C = TSTW_C'(DIV_C - LOCK_KEEPOFF_CYC_P);
  wire [TSTW_C-1:0] ref_keep_w = (tst_next_w < KEEP_LO_C) ? KEEP_LO_C
                               : (tst_next_w > KEEP_HI_C) ? KEEP_HI_C
                                                          : tst_next_w;

  logic signed [15:0] err_r;
  assign err_cyc_o = err_r;

  // ---- control ---------------------------------------------------------------------------------------------------
  logic signed [ACCW_C-1:0] acc_r;       //! sum of the errors

  function automatic logic signed [15:0] clamp_u(input logic signed [31:0] v);
    begin
      if      (v >  32'(signed'(U_LIM_PPM16_P))) clamp_u =  16'(signed'(U_LIM_PPM16_P));
      else if (v < -32'(signed'(U_LIM_PPM16_P))) clamp_u = -16'(signed'(U_LIM_PPM16_P));
      else                                 clamp_u = 16'(v);
    end
  endfunction

  //! the integral part alone may reach the limit of the trim, but not pass it
  localparam logic signed [ACCW_C-1:0] ACC_LIM_C =
      ACCW_C'(signed'(U_LIM_PPM16_P)) <<< KI_LOG2_P;
  function automatic logic signed [ACCW_C-1:0]
      clamp_acc(input logic signed [ACCW_C-1:0] v);
    begin
      if      (v >  ACC_LIM_C) clamp_acc =  ACC_LIM_C;
      else if (v < -ACC_LIM_C) clamp_acc = -ACC_LIM_C;
      else                     clamp_acc = v;
    end
  endfunction

  wire signed [31:0] fine_w = 32'(signed'({1'b0, tst_next_w}))
                            - 32'(signed'({1'b0, ref_r}));
  wire signed [31:0] base_w  = 32'(slip_r) * 32'(signed'(DIV_C)) + fine_w;
  wire signed [31:0] diff_w  = base_w - 32'(err_r);
  wire fold_dn_w = (diff_w >  32'(signed'(DIV_C / 2)))
                   && (slip_r > -5'(signed'(SLIP_LIM_C)));
  wire fold_up_w = (diff_w < -32'(signed'(DIV_C / 2)))
                   && (slip_r <  5'(signed'(SLIP_LIM_C)));
  wire signed [31:0] err_w = fold_dn_w ? base_w - 32'(signed'(DIV_C))
                           : fold_up_w ? base_w + 32'(signed'(DIV_C))
                                       : base_w;

  always_ff @(posedge clk_i) begin : align_loop
    if (!rst_n) begin
      tst_r     <= '0;
      ref_r     <= '0;
      slip_r    <= '0;
      quiet_r   <= '0;
      engaged_r <= 1'b0;
      err_r     <= '0;
      acc_r     <= '0;
      u_o       <= '0;
    end
    else if (!sel_i) begin
      // open: the clock source is outside the table
      tst_r     <= tst_next_w;
      slip_r    <= '0;
      quiet_r   <= '0;
      engaged_r <= 1'b0;
      err_r     <= '0;
      acc_r     <= '0;
      u_o       <= '0;
    end
    else if (!engaged_r || quiet_r >= TOW_C'(TIMEOUT_C)) begin
      // open: not closed yet, or the frames stopped. The next frame closes the loop
      tst_r     <= tst_next_w;
      slip_r    <= '0;
      quiet_r   <= frame_ev_i ? '0
                 : (quiet_r >= TOW_C'(TIMEOUT_C)) ? quiet_r : quiet_r + 1'b1;
      engaged_r <= frame_ev_i;
      err_r     <= '0;
      acc_r     <= '0;
      u_o       <= '0;
      if (frame_ev_i) ref_r <= ref_keep_w;
    end
    else begin
      tst_r   <= tst_next_w;
      quiet_r <= frame_ev_i ? '0 : quiet_r + 1'b1;
      if (frame_ev_i) begin
        if      (fold_dn_w) slip_r <= slip_r - 1'b1;
        else if (fold_up_w) slip_r <= slip_r + 1'b1;
        err_r <= 16'(err_w);
        // The integral part stops while the trim is at its limit and the error asks for more. Otherwise it would
        // have to run back through all it collected before the loop could recover.
        if (!((u_o == -16'(signed'(U_LIM_PPM16_P)) && err_w > 0)
              || (u_o == 16'(signed'(U_LIM_PPM16_P)) && err_w < 0)))
          acc_r <= clamp_acc(acc_r + ACCW_C'(err_w));
        // Minus: ticks that are ahead must slow down.
        u_o   <= clamp_u((err_w <<< KP_LOG2_P) * -1
                         - 32'(acc_r >>> KI_LOG2_P));
      end
    end
  end : align_loop

endmodule

`default_nettype wire
