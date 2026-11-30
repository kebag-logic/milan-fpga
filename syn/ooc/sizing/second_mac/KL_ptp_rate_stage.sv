// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_ptp_rate_stage.sv - SIZING SKETCH, not shipping RTL (#962 round 1, docs/design/SECOND_MAC.md, design (b)).
//
// One interface's gPTP time as a rate and offset stage over the time-aware system's one LocalClock. The
// LocalClock is a free-running counter (timestamp_counter with its controls tied off): never stepped, never
// trimmed, so every event-message stamp of every interface is taken on it (IEEE 802.1AS-2020's LocalClock;
// 11.2.19.3.3: peer delay runs on it). Each interface's time is the LocalClock plus this stage's
// offset R, which gains the signed rate addend each tick and a step's delta once:
//
//   G_k     = L_k + R_k                       (integer ns out; R and L carry FRAC_W_P fractional bits)
//   R_(k+1) = R_k + adj_k + (step_k ? offset_k : 0)
//
// so G ticks at incr + adj a tick, exactly as timestamp_counter does with the same addend: the firmware's HAL
// (an addend and a step) is unchanged. What is new is THE ANCHOR. The edge after any change of the addend, any
// step, or an anchor strobe, the stage latches the pair (L, R) of that edge and moves ANC_GEN. Between two
// changes R is linear in the LocalClock, so the firmware converts a stamp L* taken on or after an anchor exactly:
//
//   G(L*) = L* + R_anc + (L* - L_anc) * adj / incr
//
// and a stamp taken before the latest anchor with the anchor before it. No stamp is ever invalidated by the servo,
// because no stamp is taken on a clock the servo moves.
`default_nettype none
module KL_ptp_rate_stage #(
  parameter int unsigned FRAC_W_P = 24       //! the fractional ns bits of R and of the LocalClock (Q8.24 addend)
) (
  input  wire                    clk_i,      //! the LocalClock's clock
  input  wire                    rst_n,      //! synchronous, active low
  input  wire [63:0]             lc_ns_i,    //! the LocalClock, integer ns
  input  wire [FRAC_W_P-1:0]     lc_frac_i,  //! its fraction; 0 when the tick is whole nanoseconds
  input  wire signed [31:0]      adj_i,      //! the rate: Q8.24 ns a tick beside the LocalClock's own (a level)
  input  wire signed [63:0]      offset_i,   //! a step, ns, applied with step_i
  input  wire                    step_i,     //! one cycle: R gains offset_i
  input  wire                    anchor_i,   //! one cycle: latch an anchor with no change
  output wire [63:0]             ns_o,       //! this interface's gPTP time, integer ns, for its consumers
  output logic [63:0]            anc_lc_o,   //! the anchor: the LocalClock, integer ns, on the anchor's edge
  output logic [63+FRAC_W_P:0]   anc_r_o,    //! and R on that edge, Q64.FRAC_W_P two's complement
  output logic [7:0]             anc_gen_o   //! moves by one at each anchor
);
  localparam int unsigned AW_C = 64 + FRAC_W_P;

  logic signed [AW_C-1:0] r_r;
  logic signed [31:0]     adj_q_r;    //! the addend in effect the cycle before: a change is a landing
  logic                   pend_r;     //! a change landed on this edge: latch the anchor on the next

  wire signed [AW_C-1:0] adj_w  = AW_C'(adj_i);
  wire signed [AW_C-1:0] step_w = AW_C'(offset_i) <<< FRAC_W_P;
  wire                   chg_w  = (adj_i != adj_q_r) || step_i || anchor_i;

  //! the full sum: the fraction's carry reaches the integer ns
  wire [AW_C-1:0] g_w = {lc_ns_i, lc_frac_i} + r_r;
  assign ns_o = g_w[AW_C-1 -: 64];
  //! the sum's fraction is not an output: consumers take whole nanoseconds, as timestamp_out gives them
  wire unused_w = ^g_w[FRAC_W_P-1:0];

  always_ff @(posedge clk_i) begin : stage
    if (!rst_n) begin
      r_r       <= '0;
      adj_q_r   <= '0;
      pend_r    <= 1'b0;
      anc_lc_o  <= '0;
      anc_r_o   <= '0;
      anc_gen_o <= '0;
    end else begin
      r_r     <= r_r + adj_w + (step_i ? step_w : '0);
      adj_q_r <= adj_i;
      pend_r  <= chg_w;
      //! the pair of the first edge on the new segment: R_(k+1) and L_(k+1), both registered values now
      if (pend_r) begin
        anc_lc_o  <= lc_ns_i;
        anc_r_o   <= r_r;
        anc_gen_o <= anc_gen_o + 8'd1;
      end
    end
  end : stage
endmodule
`default_nettype wire
