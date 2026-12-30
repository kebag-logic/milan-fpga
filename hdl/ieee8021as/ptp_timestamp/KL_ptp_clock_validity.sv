/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 *
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
/*
 * KL_ptp_clock_validity: decides whether the presentation times this end station sends can be trusted.
 *
 * Its verdict is the AVTP bit tu, "timestamp uncertain" (IEEE 1722-2016 4.4.4.7), for the Stream Outputs. A talker
 * whose clock is wrong may not stop its streams (Milan v1.2 5.3.7.3) and may not clear tv (IEEE 1722-2016 7.5), so tu
 * is how it tells the listeners (Milan v1.2 4.3.5.2).
 *
 * tu is 1 while one of these holds:
 *   no sync        the gPTP engine is not synchronised to a grandmaster. A build without the engine has nobody who
 *                  could know, so tu is always 1 there and asCapable always 0.
 *   discontinuity  the PHC was set or stepped, or the grandmaster changed. tu is 1 from that clock on, and then for
 *                  HOLD_QTICK_P quarter seconds. A new grandmaster's rate and offset need about 2 s to
 *                  settle, and until then the time is uncertain (IEEE 1722-2016 4.4.4.7).
 *
 * The verdict needs the engine's word. A timestamp is the low 32 bits of a time in ns and repeats after 4.29 s, so
 * nobody can see from the stream alone how far the clock is off (docs/design/PRESENTATION_TIME_WRAP.md). There is no
 * input for software to claim sync or asCapable.
 */

`default_nettype none

module KL_ptp_clock_validity #(
  //! clocks in a quarter of a second. Benches make it small
  parameter int unsigned QTICK_CYC_P  = 25_000_000,
  //! quarter seconds of tu after a discontinuity. The quarters run freely, so the first one is cut short: 9 gives
  //! 2 to 2.25 s
  parameter int unsigned HOLD_QTICK_P = 9,
  //! 1: this build has the gPTP engine
  parameter bit FABRIC_GPTP_P = 1'b0
) (
  input  wire        clk_i,  //! datapath clock
  input  wire        rst_n,  //! synchronous reset, active low

  //! from the gPTP engine
  input  wire        fabric_sync_ok_i,//! synchronised to a grandmaster
  input  wire        fabric_as_cap_i, //! asCapable (IEEE 802.1AS-2020 10.2.5.1)
  input  wire        fabric_disc_p_i, //! pulse: grandmaster changed or sync lost, one clock before
                                      //! fabric_sync_ok_i and gm_id_i show it

  //! steps of the PHC, and the grandmaster
  input  wire        phc_load_p_i,    //! pulse: the PHC is set
  input  wire        phc_adj_p_i,     //! pulse: the PHC is stepped by an offset
  input  wire [63:0] gm_id_i,         //! clockIdentity of the grandmaster; a change is a discontinuity

  output wire        ts_uncertain_o,  //! the talkers' tu bit: 1 without sync, and in the holdover after a discontinuity
  output wire        qtick_o,         //! one-cycle pulse: a quarter of a second has passed
  output wire        as_capable_o,    //! asCapable for GET_AVB_INFO and its notification
  output wire [31:0] stat_o,          //! register CLKV_STAT
  output wire [31:0] tu_ivals_o       //! register CLKV_TUCNT: TIMESTAMP_UNCERTAIN (Milan v1.2 Table 5.4)
);

  // Quarter seconds, for the holdover and for the counter.
  localparam int unsigned QTICK_MAX_C = (QTICK_CYC_P < 2) ? 2 : QTICK_CYC_P;
  localparam int unsigned QDIV_W_C    = $clog2(QTICK_MAX_C);

  logic [QDIV_W_C-1:0] qdiv_r;
  logic                qtick_w;

  assign qtick_w = (qdiv_r == QDIV_W_C'(QTICK_MAX_C - 1));
  assign qtick_o = qtick_w;

  always_ff @(posedge clk_i) begin : p_prescale
    if (!rst_n) qdiv_r <= '0;
    else        qdiv_r <= qtick_w ? '0 : (qdiv_r + QDIV_W_C'(1));
  end

  // Without the engine both levels are 0, whatever the inputs say.
  wire sync_ok_w = FABRIC_GPTP_P ? fabric_sync_ok_i : 1'b0;
  wire as_cap_w  = FABRIC_GPTP_P ? fabric_as_cap_i  : 1'b0;

  // Discontinuity and its holdover.
  localparam int unsigned HOLD_MAX_C = (HOLD_QTICK_P < 1) ? 1 : HOLD_QTICK_P;
  localparam int unsigned HOLD_W_C   = $clog2(HOLD_MAX_C + 1);

  logic [63:0]          gm_r;
  logic [HOLD_W_C-1:0]  hold_r;
  logic                 disc_p_w;
  logic                 hold_w;

  // gm_r starts at 0, so the first grandmaster counts as a change too: before it, nobody was known.
  assign disc_p_w = phc_load_p_i | phc_adj_p_i |
                    (FABRIC_GPTP_P &
                     (fabric_disc_p_i | (gm_id_i != gm_r)));
  assign hold_w   = (hold_r != '0);

  always_ff @(posedge clk_i) begin : p_hold
    if (!rst_n) begin
      gm_r   <= 64'd0;
      hold_r <= '0;
    end else begin
      gm_r <= gm_id_i;
      if (disc_p_w)                 hold_r <= HOLD_W_C'(HOLD_MAX_C);
      else if (qtick_w && hold_w)   hold_r <= hold_r - HOLD_W_C'(1);
    end
  end

  // disc_p_w stands here beside the holdover, because a frame can take tu on the clock of the discontinuity itself,
  // when hold_r does not show it yet.
  assign ts_uncertain_o = (~sync_ok_w) | hold_w | disc_p_w;

  // TIMESTAMP_UNCERTAIN: counts the intervals of one second (four quarters) in which tu was 1 at least once. Milan
  // allows no longer interval.
  logic [1:0]  ival_r;
  logic        tu_seen_r;
  logic [31:0] tu_ivals_r;

  always_ff @(posedge clk_i) begin : p_ival
    if (!rst_n) begin
      ival_r     <= 2'd0;
      tu_seen_r  <= 1'b0;
      tu_ivals_r <= 32'd0;
    end else begin
      if (ts_uncertain_o) tu_seen_r <= 1'b1;
      if (qtick_w) begin
        ival_r <= ival_r + 2'd1;
        if (ival_r == 2'd3) begin
          if (tu_seen_r || ts_uncertain_o) tu_ivals_r <= tu_ivals_r + 32'd1;
          tu_seen_r <= 1'b0;
        end
      end
    end
  end

  assign tu_ivals_o = tu_ivals_r;

  assign as_capable_o = as_cap_w;

  // CLKV_STAT: [0] tu, [1] in sync, [3] holdover runs, [16] asCapable. The other bits are always 0.
  assign stat_o = {15'd0, as_cap_w, 12'd0, hold_w, 1'b0, sync_ok_w,
                   ts_uncertain_o};

endmodule

`default_nettype wire
