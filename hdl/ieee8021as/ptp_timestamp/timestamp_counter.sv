/*
 * SPDX-FileCopyrightText: 2025 Oguz Kahraman <oguz.kahraman@kebag-logic.com>
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 *
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * timestamp_counter: the PTP hardware clock (PHC), a counter of nanoseconds that software and the servo can steer.
 *
 * Each clock adds incr_i + adj_i. Both have FRAC_WIDTH bits of a nanosecond behind the point, so the rate can change
 * in very small steps. All inputs must belong to clk already (ptp_csr_sync).
 *   set      cmd_load_i sets the time to tod_wr_i and drops the fraction
 *   step     cmd_adjust_i adds offset_i once
 *   read     cmd_snapshot_i keeps the time in tod_snapshot_o
 *
 * PPS      With PPS_P = 1, pps_o rises once a second, to compare this clock with another one on an oscilloscope
 *          (#260). Software writes the time of the first edge, a whole second, with pps_arm_i. Each edge moves the
 *          target on by exactly 1,000,000,000 ns, so an edge comes less than one step of the counter late and this
 *          error does not add up. The register at the pin adds one clock. The gPTP engine must not make this pulse: its
 *          program would add microseconds that change from edge to edge.
 *          A target in the past makes pps_o stay high until the target has caught up, a second on each clock.
 */

`default_nettype none

module timestamp_counter #(
  parameter int COUNTER_WIDTH = 64, //! width of the time
  parameter int INCR_WIDTH    = 32, //! bits of incr_i and adj_i
  parameter int FRAC_WIDTH    = 24, //! bits of a nanosecond behind the point
  parameter bit PPS_P         = 1'b0,   //! 1: with PPS; 0: pps_o is always 0
  parameter int PPS_WIDTH_CYC_P = 125000 //! length of the PPS pulse in clock cycles; 1 ms at 125 MHz
)(
  input  wire clk,  //! clock of the counter
  input  wire resetn,  //! synchronous reset, active low

  input  wire enable_i,                         //! 0: the time runs no more; set and step still work
  input  wire [INCR_WIDTH-1:0]        incr_i,   //! ns for a clock
  input  wire signed [INCR_WIDTH-1:0] adj_i,    //! correction of the rate, ns for a clock
  input  wire [COUNTER_WIDTH-1:0]     tod_wr_i, //! time to set, ns
  input  wire                         cmd_load_i,  //! pulse: take tod_wr_i
  input  wire signed [COUNTER_WIDTH-1:0] offset_i,  //! step, ns
  input  wire                         cmd_adjust_i,  //! pulse: add offset_i once
  input  wire                         cmd_snapshot_i,  //! pulse: keep the time in tod_snapshot_o

  //! PPS
  input  wire                         pps_enable_i, //! 0: no new edge; a pulse under way ends as usual
  input  wire [COUNTER_WIDTH-1:0]     pps_target_ns_i, //! time of the first edge, ns, a multiple of 1e9
  input  wire                         pps_arm_i,    //! pulse: take the target

  output wire [COUNTER_WIDTH-1:0] timestamp_out,      //! the time
  output wire [COUNTER_WIDTH-1:0] tod_snapshot_o,     //! the time that cmd_snapshot_i kept
  output wire                     tod_snapshot_valid_o,//! pulse: tod_snapshot_o is new
  output wire                     pps_o,              //! rises on a whole second
  output wire [COUNTER_WIDTH-1:0] pps_target_ns_o        //! time of the next edge, ns
);

  localparam int ACC_WIDTH = COUNTER_WIDTH + FRAC_WIDTH;
  localparam logic [COUNTER_WIDTH-1:0] PPS_PERIOD_NS_C = COUNTER_WIDTH'(64'd1_000_000_000);
  localparam int PPS_CNT_W = (PPS_WIDTH_CYC_P <= 2) ? 1 : $clog2(PPS_WIDTH_CYC_P);

  //! the time: nanoseconds above, fraction below
  logic [ACC_WIDTH-1:0] acc;
  logic [COUNTER_WIDTH-1:0] tod_snapshot;
  logic tod_snapshot_valid;

  wire signed [ACC_WIDTH-1:0] tick_step =
      ACC_WIDTH'($signed({1'b0, incr_i})) + ACC_WIDTH'($signed(adj_i));

  wire signed [ACC_WIDTH-1:0] offset_acc =
      ACC_WIDTH'($signed(offset_i)) <<< FRAC_WIDTH;

  assign timestamp_out        = acc[ACC_WIDTH-1 -: COUNTER_WIDTH];
  assign tod_snapshot_o       = tod_snapshot;
  assign tod_snapshot_valid_o = tod_snapshot_valid;

  // A set wins over a step in the same clock.
  always_ff @(posedge clk) begin : tod_accumulator
    if (!resetn) begin
      acc <= '0;
    end
    else if (cmd_load_i) begin
      acc <= {tod_wr_i, {FRAC_WIDTH{1'b0}}};
    end
    else begin
      logic signed [ACC_WIDTH-1:0] next;
      next = $signed(acc);
      if (enable_i)     next = next + tick_step;
      if (cmd_adjust_i) next = next + offset_acc;
      acc <= next;
    end
  end

  always_ff @(posedge clk) begin : snapshot_latch
    if (!resetn) begin
      tod_snapshot       <= '0;
      tod_snapshot_valid <= 1'b0;
    end
    else begin
      tod_snapshot_valid <= cmd_snapshot_i;
      if (cmd_snapshot_i)
        tod_snapshot <= acc[ACC_WIDTH-1 -: COUNTER_WIDTH];
    end
  end

  generate
    if (PPS_P) begin : g_pps
      logic [COUNTER_WIDTH-1:0] pps_target_r;
      logic [PPS_CNT_W-1:0]     pps_cnt_r;     //! clocks left of the pulse
      logic                     pps_r;
      //! A target was given. One write can set pps_enable_i and pps_arm_i, and the enable comes into this clock
      //! first. Without this bit it would meet the target 0 of the reset and give a false edge.
      logic                     pps_armed_r;

      // Not "==": the counter steps over the second and hardly ever hits it.
      wire pps_hit_w = pps_enable_i && pps_armed_r && (timestamp_out >= pps_target_r);

      always_ff @(posedge clk) begin : pps_alarm
        if (!resetn) begin
          pps_target_r <= '0;
          pps_cnt_r    <= '0;
          pps_r        <= 1'b0;
          pps_armed_r  <= 1'b0;
        end
        else if (pps_arm_i) begin
          // A new target ends a pulse, so the next edge is the one that software asked for.
          pps_target_r <= pps_target_ns_i;
          pps_cnt_r    <= '0;
          pps_r        <= 1'b0;
          pps_armed_r  <= 1'b1;
        end
        else if (pps_hit_w) begin
          // From the last target, not from the present time: otherwise the errors would add up.
          pps_target_r <= pps_target_r + PPS_PERIOD_NS_C;
          pps_cnt_r    <= PPS_CNT_W'(PPS_WIDTH_CYC_P - 1);
          pps_r        <= 1'b1;
        end
        else if (pps_cnt_r != '0) begin
          pps_cnt_r <= pps_cnt_r - 1'b1;
        end
        else begin
          pps_r <= 1'b0;
        end
      end : pps_alarm

      assign pps_o           = pps_r;
      assign pps_target_ns_o = pps_target_r;
    end : g_pps
    else begin : g_pps_parked
      assign pps_o           = 1'b0;
      assign pps_target_ns_o = '0;
      wire _unused_pps = &{1'b0, pps_enable_i, pps_target_ns_i, pps_arm_i, 1'b0};
    end : g_pps_parked
  endgenerate

endmodule

`default_nettype wire
