/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 *
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
/*
 * KL_media_clock_hold: holds the followed media clock while PTP time is uncertain.
 *
 * The talker stamps its media clock in its PTP time, and we measure our audio clock in ours. While the two times
 * differ, following brings their difference into the sound. So the servo keeps its setting until both are certain
 * again (IEEE 1722-2016 4.4.4.7, Milan v1.2 Annex B.1.2; docs/design/MEDIA_CLOCK_FOLLOWING.md, Uncertain time).
 *
 *   FREE    the servo is not locked. Nothing is held, so a lock takes as long as without this module.
 *   FOLLOW  locked, and the time is certain
 *   HOLD    from an uncertain moment to HOLD_QTICK_P quarter seconds after the last one. The lock stays.
 *   LOST    HOLD was LOST_QTICK_P quarter seconds long, also when it would end with the last of them. The servo gets
 *           no reference, so the lock falls once: the servo gives it up in the first clock. LOST ends as HOLD does,
 *           and the servo locks anew.
 *
 * An uncertain moment is a clock in which src_tu_i or own_tu_i is 1, or falls. One that was 1 already when the servo
 * locked does not count until it falls: a talker that always sends tu, and a device without a grandmaster, can be
 * followed.
 */

`default_nettype none

module KL_media_clock_hold #(
  //! Quarter seconds from the last uncertain moment to the end of the hold. The quarters run freely, so the first one
  //! is cut short: 21 gives 5 to 5.25 s, the time of Milan v1.2 Annex B.1.2
  parameter int unsigned HOLD_QTICK_P = 21,
  //! quarter seconds of HOLD after which the reference is lost: 61 gives 15 to 15.25 s
  parameter int unsigned LOST_QTICK_P = 61
) (
  input  wire clk_i,
  input  wire rst_n,         //! synchronous reset, active low

  input  wire qtick_i,       //! one-cycle pulse: a quarter of a second has passed
  input  wire servo_lock_i,  //! the servo is locked to the followed stream
  input  wire ref_lock_i,    //! the followed stream is there; 0 for a cycle when the source changes
  input  wire src_tu_i,      //! tu of the followed stream's last PDU
  input  wire own_tu_i,      //! our own PTP time is uncertain

  output wire hold_o,        //! HOLD or LOST: keep the servo's setting, and place PDUs by the count
  output wire lost_o         //! LOST: the servo has no reference
);

  localparam int unsigned HOLD_W_C = $clog2(HOLD_QTICK_P + 1);
  localparam int unsigned LOST_W_C = $clog2(LOST_QTICK_P + 1);

  typedef enum logic [1:0] {FREE_S, FOLLOW_S, HOLD_S, LOST_S} state_t;
  state_t              state_r;
  logic [HOLD_W_C-1:0] left_r;             //! quarters until the hold ends
  logic [LOST_W_C-1:0] age_r;              //! quarters until the reference is lost
  logic                src_q_r, own_q_r;
  logic                src_old_r, own_old_r;  //! was 1 when the servo locked, and has not fallen since

  wire src_u_w = src_tu_i ? !src_old_r : src_q_r;
  wire own_u_w = own_tu_i ? !own_old_r : own_q_r;
  wire uncertain_w = src_u_w || own_u_w;

  assign hold_o = (state_r == HOLD_S) || (state_r == LOST_S);
  assign lost_o = (state_r == LOST_S);

  always_ff @(posedge clk_i) begin : hold_state
    if (!rst_n) begin
      state_r   <= FREE_S;
      left_r    <= '0;
      age_r     <= '0;
      src_q_r   <= 1'b0;
      own_q_r   <= 1'b0;
      src_old_r <= 1'b0;
      own_old_r <= 1'b0;
    end else begin
      src_q_r <= src_tu_i;
      own_q_r <= own_tu_i;
      if (!src_tu_i) src_old_r <= 1'b0;
      if (!own_tu_i) own_old_r <= 1'b0;

      if (uncertain_w)                       left_r <= HOLD_W_C'(HOLD_QTICK_P);
      else if (qtick_i && (left_r != '0))    left_r <= left_r - 1'b1;
      if (state_r != HOLD_S)                 age_r <= LOST_W_C'(LOST_QTICK_P);
      else if (qtick_i)                      age_r <= age_r - 1'b1;

      case (state_r)
        FREE_S: if (servo_lock_i && ref_lock_i) begin
          state_r   <= FOLLOW_S;
          src_old_r <= src_tu_i;
          own_old_r <= own_tu_i;
        end
        FOLLOW_S: if (uncertain_w)                          state_r <= HOLD_S;
        HOLD_S:   if (age_r == '0)                          state_r <= LOST_S;
                  else if ((left_r == '0) && !uncertain_w)  state_r <= FOLLOW_S;
        default:  if ((left_r == '0) && !uncertain_w)       state_r <= FREE_S;
      endcase
      //! the stream has stopped or is another one, or the servo gave up: as without a hold
      if (!ref_lock_i || (!servo_lock_i && (state_r != LOST_S))) state_r <= FREE_S;
    end
  end : hold_state

endmodule

`default_nettype wire
