/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * KL_media_nco: the datapath's sample grid. It gives one tick per audio sample, and its rate can be steered.
 * Capture and render move on this one tick.
 *
 * Period: DIV_C + (REM_C + trim) / DEN_C cycles of clk_i on average, with DIV_C = clock / sample rate, REM_C
 * the rest of that division and DEN_C the sample rate. Each period is a whole number of cycles. The fraction
 * is carried into the next one, so no error adds up.
 *
 * Trim: one step changes the rate by 1 / CLK_FREQ_HZ_P, that is 0.01 ppm at 100 MHz and 0.02 ppm at 50 MHz.
 * A positive trim makes the grid slower. At most TRIM_MAX_P steps are applied, about 320 ppm.
 *
 * Servo input: the command of KL_media_grid_align, in 1/16 ppm. There positive means faster, so this module
 * changes the sign and the scale.
 *
 * Without servo and with trim_i = 0 the grid runs freely at its nominal rate.
 *
 * Reasons: docs/design/MEDIA_CLOCK_PATH.md, "The sample grid".
 */

`default_nettype none

module KL_media_nco #(
  parameter int unsigned CLK_FREQ_HZ_P = 100_000_000, //! clk_i in Hz
  parameter int unsigned FS_HZ_P       = 48_000,      //! nominal sample rate in Hz
  //! largest trim, in steps of 1/CLK_FREQ_HZ_P. The default is the most that one correction of the fraction
  //! can take: 32000 at 100 MHz and 16000 at 50 MHz, 320 ppm in both cases. More is refused below
  parameter int unsigned TRIM_MAX_P    = FS_HZ_P - (CLK_FREQ_HZ_P % FS_HZ_P),
  parameter int unsigned TRIMW_P       = 16,          //! width of trim_i, with its sign
  parameter int unsigned PPM_LSB_P     = CLK_FREQ_HZ_P / 1_000_000 //! trim steps per ppm
)(
  input  wire                     clk_i,   //! the only clock
  input  wire                     rst_n,   //! synchronous reset, active low
  //! trim while servo_en_i is low, in steps of 1/CLK_FREQ_HZ_P (0.01 ppm at 100 MHz); positive is slower
  input  wire signed [TRIMW_P-1:0] trim_i,
  input  wire signed [15:0]        servo_trim_i, //! the servo's command in 1/16 ppm; positive is faster
  input  wire                      servo_en_i,   //! 1: follow servo_trim_i, 0: follow trim_i
  output logic                    tick_o,  //! one-cycle pulse per sample
  //! the fraction carried into the next period, in 1/FS_HZ_P of a cycle. For benches: it shows a small trim
  //! at once, tick_o only after many periods
  output logic [$clog2(FS_HZ_P)-1:0] phase_o
);

  localparam int unsigned DIV_C   = CLK_FREQ_HZ_P / FS_HZ_P;
  localparam int unsigned REM_C   = CLK_FREQ_HZ_P % FS_HZ_P;
  localparam int unsigned DEN_C   = FS_HZ_P;
  localparam int unsigned FRACW_C = $clog2(DEN_C);
  localparam int unsigned CNTW_C  = $clog2(DIV_C + 2);
  //! holds sum_w, from REM_C - TRIM_MAX_P to DEN_C - 1 + REM_C + TRIM_MAX_P
  localparam int unsigned SUMW_C  = $clog2(2*DEN_C + TRIM_MAX_P + 2) + 1;

  //! one correction must bring the fraction back into its range, or a sample is lost
  if (REM_C + TRIM_MAX_P > DEN_C) begin : gen_guard_hi
    $error("KL_media_nco: REM_C=%0d + TRIM_MAX_P=%0d exceeds DEN_C=%0d, so the accumulator can reach 2*DEN_C and one subtraction no longer re-normalises it - the grid would silently drop a sample. Leave TRIM_MAX_P at its derived default (%0d LSB here) or lower it.",
           REM_C, TRIM_MAX_P, DEN_C, DEN_C - REM_C);
  end
  else if (TRIM_MAX_P >= REM_C + DEN_C) begin : gen_guard_lo
    $error("KL_media_nco: TRIM_MAX_P=%0d can drive the accumulator below -DEN_C=%0d, so one addition no longer re-normalises it. Lower TRIM_MAX_P.",
           TRIM_MAX_P, DEN_C);
  end
  else if (DIV_C < 2) begin : gen_guard_div
    $error("KL_media_nco: CLK_FREQ_HZ_P=%0d / FS_HZ_P=%0d = %0d leaves no room for the borrowed cycle (a trim that shortens the period needs DIV_C >= 2). This grid needs a faster datapath clock.",
           CLK_FREQ_HZ_P, FS_HZ_P, DIV_C);
  end

  logic [CNTW_C-1:0]  cnt_r;
  logic [FRACW_C-1:0] frac_r;

  //! PPM_LSB_P is a constant, so a few adders do the product. A DSP block would add about 5 ns here.
  (* use_dsp = "no" *)
  wire signed [31:0] servo_lsb_w =
      -(($signed(32'(servo_trim_i)) * $signed(32'(PPM_LSB_P))) >>> 4);

  wire signed [31:0] trim_sel_w = servo_en_i ? servo_lsb_w : 32'(trim_i);

  //! limited after the choice, so neither source can lose a sample
  wire signed [SUMW_C-1:0] trim_cl_w =
      (trim_sel_w >  $signed(32'(TRIM_MAX_P)))  ?  SUMW_C'(signed'(TRIM_MAX_P))
    : (trim_sel_w < -$signed(32'(TRIM_MAX_P)))  ? -SUMW_C'(signed'(TRIM_MAX_P))
                                                :  SUMW_C'(trim_sel_w);

  //! The register cuts the path from the servo's command to the counter, which is too long for one 10 ns cycle.
  //! A trim may change in any cycle, see media_grid.
  logic signed [SUMW_C-1:0] trim_r;
  always_ff @(posedge clk_i) begin : trim_pipe
    if (!rst_n) trim_r <= '0;
    else        trim_r <= trim_cl_w;
  end : trim_pipe

  //! The same two comparisons choose the length of the period and correct the fraction.
  wire signed [SUMW_C-1:0] sum_w = SUMW_C'(signed'({1'b0, frac_r}))
                                 + SUMW_C'(signed'(REM_C))
                                 + trim_r;
  wire ov_w = (sum_w >= SUMW_C'(signed'(DEN_C)));   //! one cycle longer
  wire un_w = (sum_w <  SUMW_C'(signed'(0)));       //! one cycle shorter

  wire [31:0] end_w = 32'(DIV_C) - 32'd1
                    + (ov_w ? 32'd1 : 32'd0)
                    - (un_w ? 32'd1 : 32'd0);

  //! TERMINAL COMPARE (#617): the period ends on the first cycle the count
  //! REACHES OR PASSES end_w, never on equality alone. end_w follows trim_r
  //! live, so a trim update landing on the cycle the count sits at the old
  //! end, and lowering the end (a lent cycle withdrawn, a borrowed one
  //! taken), put the count one past it; an == compare then ran the count to
  //! its CNTW_C-bit wrap and back, and the grid lost two ticks (a 3,089-cycle
  //! period at 50 MHz). What this guarantees, whatever cycle a trim lands on:
  //!   * one tick per period, never lost and never doubled, and the count
  //!     never passes DIV_C, so it never wraps;
  //!   * an update that lowers the end below the count ends the period on
  //!     that cycle: no longer than the old trim set it, one cycle past the
  //!     new end (two for a step of more than DEN_C LSB, beyond the servo's
  //!     +/-200 ppm authority). The accumulator books the trim in force on
  //!     the period's last cycle, the new one, so from then on the grid runs
  //!     that one (two) cycle(s) behind its account: a one-time phase step
  //!     the steering loop absorbs, never a lost sample and never a rate
  //!     change;
  //!   * at a steady trim the count meets the end exactly, so the grid is
  //!     bit-for-bit what the == compare made (the rate, phase and legacy
  //!     checks of tb/verilator/media_nco), and the disengaged free-run with it.
  //! tb/verilator/media_nco check 10 moves the trim on every cycle around
  //! the terminal count, both shapes, every end move.
  always_ff @(posedge clk_i) begin : media_grid
    if (!rst_n) begin
      cnt_r  <= '0;
      frac_r <= '0;
      tick_o <= 1'b0;
    end
    else if (32'(cnt_r) >= end_w) begin
      cnt_r  <= '0;
      frac_r <= ov_w ? FRACW_C'(sum_w - SUMW_C'(signed'(DEN_C)))
              : un_w ? FRACW_C'(sum_w + SUMW_C'(signed'(DEN_C)))
                     : FRACW_C'(sum_w);
      tick_o <= 1'b1;
    end
    else begin
      cnt_r  <= cnt_r + 1'b1;
      tick_o <= 1'b0;
    end
  end : media_grid

  assign phase_o = frac_r;

endmodule

`default_nettype wire
