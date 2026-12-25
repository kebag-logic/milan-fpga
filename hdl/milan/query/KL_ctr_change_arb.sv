`default_nettype none
// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_ctr_change_arb: the GET_COUNTERS change arbiter of milan_datapath.
//
// The processor takes one changed descriptor {type, index} per clock and
// keeps its own dirty bit per descriptor, so this block only has to hand
// over every change at least once. Each source pulse sets a pending bit:
// one per served STREAM_INPUT, one per STREAM_OUTPUT, AVB_INTERFACE 0 and
// CLOCK_DOMAIN 0. A round-robin pick names one pending bit per clock, and
// the bit it names clears on that clock's edge. So simultaneous changes are
// all delivered, a busy low index cannot starve a higher one, and a pulse
// while pending is absorbed (the processor re-reads the current counters).
//
// Clock and reset: axis_clk; axis_resetn, asynchronous, active low, clears
// every pending bit and the pointer.
// Latency: a pulse on clock n is pending from edge n+1. The pick is
// combinational from the pending bits, so the event is offered from edge
// n+1, with no handshake: the consumer takes it on the clock it is offered.
// Stores: the pending bits and the round-robin pointer, owned here only.
//
// The parameters are the top's numbers and the ports the top's nets, each
// under the top's name (so _w, not _i or _o), so the moved text reads
// unchanged. PP_CTR_SIN_N_C is the served STREAM_INPUT rows (the AAF
// inputs, then the CRF input when the shape declares it), ACMP_SRC_C the
// STREAM_OUTPUT rows, and the DESC_* the descriptor types of IEEE
// 1722.1-2021 Table 7-4. None has a default, so an instance must name every
// one. The page is doc/KL_ctr_change_arb.md.
module KL_ctr_change_arb #(
  parameter int unsigned  PP_CTR_SIN_N_C,
  parameter int           ACMP_SRC_C,
  parameter logic [15:0]  DESC_STREAM_INPUT_C,
  parameter logic [15:0]  DESC_STREAM_OUTPUT_C,
  parameter logic [15:0]  DESC_AVB_INTERFACE_C,
  parameter logic [15:0]  DESC_CLOCK_DOMAIN_C
) (
  //! the datapath's stream clock and its active-low reset
  input  wire                      axis_clk,
  input  wire                      axis_resetn,
  //! the source pulses, one clock each
  input  wire [PP_CTR_SIN_N_C-1:0] pp_ctr_sin_dirty_w,
  input  wire [ACMP_SRC_C-1:0]     tkd_dirty_p_w,
  input  wire                      ctr_avb_dirty_w,
  input  wire                      ctr_ckd_dirty_w,
  //! the descriptor offered on this clock
  output logic                     pp_ctr_evt_valid_w,
  output logic [15:0]              pp_ctr_evt_type_w,
  output logic [15:0]              pp_ctr_evt_index_w
);
  localparam int unsigned PP_CTR_EVT_N_C = PP_CTR_SIN_N_C + ACMP_SRC_C + 2;
  localparam int unsigned PP_CTR_RR_W_C = (PP_CTR_EVT_N_C > 1)
                                         ? $clog2(PP_CTR_EVT_N_C) : 1;
  logic [PP_CTR_SIN_N_C-1:0] pp_ctr_sin_pend_r, pp_ctr_sin_pend_n;
  logic [ACMP_SRC_C-1:0] pp_ctr_sout_pend_r, pp_ctr_sout_pend_n;
  logic pp_ctr_avb_pend_r, pp_ctr_avb_pend_n;
  logic pp_ctr_ckd_pend_r, pp_ctr_ckd_pend_n;
  logic [PP_CTR_RR_W_C-1:0] pp_ctr_rr_r;
  logic [PP_CTR_EVT_N_C-1:0] pp_ctr_all_pend_w;

  assign pp_ctr_all_pend_w = {pp_ctr_ckd_pend_r, pp_ctr_avb_pend_r,
                              pp_ctr_sout_pend_r, pp_ctr_sin_pend_r};

  always_comb begin : pp_ctr_event_pick
    int unsigned pick;
    pp_ctr_evt_valid_w = 1'b0;
    pp_ctr_evt_type_w  = 16'd0;
    pp_ctr_evt_index_w = 16'd0;
    for (int unsigned off = 0; off < PP_CTR_EVT_N_C; off++) begin
      pick = 32'(pp_ctr_rr_r) + off;
      if (pick >= PP_CTR_EVT_N_C) pick = pick - PP_CTR_EVT_N_C;
      if (!pp_ctr_evt_valid_w && pp_ctr_all_pend_w[pick]) begin
        pp_ctr_evt_valid_w = 1'b1;
        if (pick < PP_CTR_SIN_N_C) begin
          pp_ctr_evt_type_w  = DESC_STREAM_INPUT_C;
          pp_ctr_evt_index_w = 16'(pick);
        end else if (pick < (PP_CTR_SIN_N_C + ACMP_SRC_C)) begin
          pp_ctr_evt_type_w  = DESC_STREAM_OUTPUT_C;
          pp_ctr_evt_index_w = 16'(pick - PP_CTR_SIN_N_C);
        end else if (pick == (PP_CTR_SIN_N_C + ACMP_SRC_C)) begin
          pp_ctr_evt_type_w  = DESC_AVB_INTERFACE_C;
        end else begin
          pp_ctr_evt_type_w  = DESC_CLOCK_DOMAIN_C;
        end
      end
    end
  end : pp_ctr_event_pick

  always_comb begin : pp_ctr_event_next
    pp_ctr_sin_pend_n  = pp_ctr_sin_pend_r  | pp_ctr_sin_dirty_w;
    pp_ctr_sout_pend_n = pp_ctr_sout_pend_r | tkd_dirty_p_w;
    pp_ctr_avb_pend_n  = pp_ctr_avb_pend_r  | ctr_avb_dirty_w;
    pp_ctr_ckd_pend_n  = pp_ctr_ckd_pend_r  | ctr_ckd_dirty_w;
    for (int unsigned s = 0; s < PP_CTR_SIN_N_C; s++) begin
      if (pp_ctr_evt_valid_w
          && (pp_ctr_evt_type_w == DESC_STREAM_INPUT_C)
          && (pp_ctr_evt_index_w == 16'(s))) pp_ctr_sin_pend_n[s] = 1'b0;
    end
    for (int unsigned s = 0; s < ACMP_SRC_C; s++) begin
      if (pp_ctr_evt_valid_w
          && (pp_ctr_evt_type_w == DESC_STREAM_OUTPUT_C)
          && (pp_ctr_evt_index_w == 16'(s))) pp_ctr_sout_pend_n[s] = 1'b0;
    end
    if (pp_ctr_evt_valid_w && (pp_ctr_evt_type_w == DESC_AVB_INTERFACE_C))
      pp_ctr_avb_pend_n = 1'b0;
    if (pp_ctr_evt_valid_w && (pp_ctr_evt_type_w == DESC_CLOCK_DOMAIN_C))
      pp_ctr_ckd_pend_n = 1'b0;
  end : pp_ctr_event_next

  always_ff @(posedge axis_clk or negedge axis_resetn) begin : pp_ctr_event_queue
    if (!axis_resetn) begin
      pp_ctr_sin_pend_r  <= '0;
      pp_ctr_sout_pend_r <= '0;
      pp_ctr_avb_pend_r  <= 1'b0;
      pp_ctr_ckd_pend_r  <= 1'b0;
      pp_ctr_rr_r        <= '0;
    end else begin
      pp_ctr_sin_pend_r  <= pp_ctr_sin_pend_n;
      pp_ctr_sout_pend_r <= pp_ctr_sout_pend_n;
      pp_ctr_avb_pend_r  <= pp_ctr_avb_pend_n;
      pp_ctr_ckd_pend_r  <= pp_ctr_ckd_pend_n;
      //! the round-robin pointer moves past whatever was just delivered
      if (pp_ctr_evt_valid_w) begin
        if (pp_ctr_evt_type_w == DESC_CLOCK_DOMAIN_C)
          pp_ctr_rr_r <= '0;
        else if (pp_ctr_evt_type_w == DESC_STREAM_INPUT_C)
          pp_ctr_rr_r <= PP_CTR_RR_W_C'(32'(pp_ctr_evt_index_w) + 1);
        else if (pp_ctr_evt_type_w == DESC_STREAM_OUTPUT_C)
          pp_ctr_rr_r <= PP_CTR_RR_W_C'(PP_CTR_SIN_N_C
                                        + 32'(pp_ctr_evt_index_w) + 1);
        else
          pp_ctr_rr_r <= PP_CTR_RR_W_C'(PP_CTR_SIN_N_C + ACMP_SRC_C + 1);
      end
    end
  end : pp_ctr_event_queue
endmodule
`default_nettype wire
