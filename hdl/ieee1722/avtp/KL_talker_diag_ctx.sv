/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * KL_talker_diag_ctx: the diagnostic counters of each Stream Output (Milan v1.2 5.3.7.7, Table 5.4).
 *
 *   STREAM_START, STREAM_STOP         edges of streaming_i. Both come from one signal, so START is equal to STOP, or
 *                                     one more while the output streams.
 *   FRAMES_TX                         every packet that was sent (#726)
 *   MEDIA_RESET, TIMESTAMP_UNCERTAIN  observation intervals in which a sent packet had a changed mr, or tu = 1
 *
 * A start sets the last three to 0. A packet in the clock of a start is the first one of the new run.
 *
 * Interval An event in the clock that ends an interval belongs to that interval. The interval logic reads the event
 *          itself and not only the flag, as the flag is cleared in the same clock and the event would be lost.
 * mr       frame_mr_i is the bit in the packet, and the module looks for a change of it. A pulse "mr changed" would be
 *          a port that somebody can tie to 0, and then the counter would read 0 without a reason.
 *
 * milan_datapath builds it once, with a context for each AAF output and one for the CRF output when there is one.
 */

`default_nettype none

module KL_talker_diag_ctx #(
  parameter int unsigned N_CTX_P       = 2,           //! Stream Outputs, 1 to 16
  //! observation interval, clocks; one second at most
  parameter int unsigned TICK_CYC_P    = 100_000_000
)(
  input  wire                clk_i,
  input  wire                rst_n,

  //! 1: the output may send and does, one bit each
  input  wire [N_CTX_P-1:0]  streaming_i,
  //! pulse: a packet was sent, and by which output
  input  wire                frame_p_i,
  input  wire [3:0]          frame_idx_i,
  //! tu bit of that packet
  input  wire                tu_i,
  //! mr bit of that packet (IEEE 1722-2016 4.4.4.3)
  input  wire                frame_mr_i,

  //! read port, combinational: the counters of one output. A number that does not exist reads output 0
  input  wire [3:0]          rd_idx_i,
  output logic [31:0]        rd_start_o,
  output logic [31:0]        rd_stop_o,
  output logic [31:0]        rd_mreset_o,
  output logic [31:0]        rd_tu_o,
  output logic [31:0]        rd_ftx_o,

  //! pulse: a counter of this output changed, FRAMES_TX included. Milan v1.2 Table 5.22 sends the counters then; the
  //! limit of one message a second is with the sender
  output logic [N_CTX_P-1:0] dirty_p_o
);

  if (N_CTX_P < 1 || N_CTX_P > 16)
    $error("KL_talker_diag_ctx: N_CTX_P=%0d outside 1..16 (the 4-bit index feeds).",
           N_CTX_P);

  localparam int unsigned IXW_C = $clog2(N_CTX_P == 1 ? 2 : N_CTX_P);

  localparam int unsigned TICKW_C = $clog2(TICK_CYC_P);
  logic [TICKW_C-1:0] tick_cnt_r;
  logic               tick_p_r;
  always_ff @(posedge clk_i) begin : diag_tick
    if (!rst_n) begin
      tick_cnt_r <= '0;
      tick_p_r   <= 1'b0;
    end else if (32'(tick_cnt_r) == TICK_CYC_P - 1) begin
      tick_cnt_r <= '0;
      tick_p_r   <= 1'b1;
    end else begin
      tick_cnt_r <= tick_cnt_r + 1'b1;
      tick_p_r   <= 1'b0;
    end
  end : diag_tick

  // The bench milan_dp writes a different value into each context and reads it back through GET_COUNTERS, to find an
  // index that goes wrong.
  logic [31:0] start_r  [N_CTX_P] /* verilator public_flat_rw */;
  logic [31:0] stop_r   [N_CTX_P] /* verilator public_flat_rw */;
  logic [31:0] mreset_r [N_CTX_P] /* verilator public_flat_rw */;
  logic [31:0] tuiv_r   [N_CTX_P] /* verilator public_flat_rw */;
  logic [31:0] ftx_r    [N_CTX_P] /* verilator public_flat_rw */;
  logic [N_CTX_P-1:0] seen_tu_r;   //! in this interval, a packet had tu = 1
  logic [N_CTX_P-1:0] seen_mr_r;   //! in this interval, mr changed
  logic [N_CTX_P-1:0] strm_q_r;    //! streaming_i, a clock before
  //! mr of the last packet sent. 0 after reset, as on the wire: a first packet with mr = 1 follows a restart and counts
  logic [N_CTX_P-1:0] mr_q_r;

  //! events of this clock: a packet, with tu = 1, with a changed mr
  logic [N_CTX_P-1:0] ev_f_w, ev_tu_w, ev_mr_w;
  always_comb begin : diag_events
    ev_f_w  = '0;
    ev_tu_w = '0;
    ev_mr_w = '0;
    if (frame_p_i && (32'(frame_idx_i) < N_CTX_P)) begin
      ev_f_w[frame_idx_i[IXW_C-1:0]] = 1'b1;
      if (tu_i)
        ev_tu_w[frame_idx_i[IXW_C-1:0]] = 1'b1;
      if (frame_mr_i != mr_q_r[frame_idx_i[IXW_C-1:0]])
        ev_mr_w[frame_idx_i[IXW_C-1:0]] = 1'b1;
    end
  end : diag_events

  always_ff @(posedge clk_i) begin : diag_track
    if (!rst_n) begin
      for (int c = 0; c < N_CTX_P; c++) begin
        start_r[c]  <= '0;
        stop_r[c]   <= '0;
        mreset_r[c] <= '0;
        tuiv_r[c]   <= '0;
        ftx_r[c]    <= '0;
      end
      seen_tu_r <= '0;
      seen_mr_r <= '0;
      strm_q_r  <= '0;
      mr_q_r    <= '0;
      dirty_p_o <= '0;
    end else begin
      dirty_p_o <= '0;
      for (int c = 0; c < N_CTX_P; c++) begin
        if (ev_f_w[c]) begin
          ftx_r[c] <= ftx_r[c] + 32'd1;
          dirty_p_o[c] <= 1'b1;
        end
      end
      seen_tu_r <= seen_tu_r | ev_tu_w;
      seen_mr_r <= seen_mr_r | ev_mr_w;
      if (frame_p_i && (32'(frame_idx_i) < N_CTX_P))
        mr_q_r[frame_idx_i[IXW_C-1:0]] <= frame_mr_i;

      // the interval ends
      if (tick_p_r) begin
        for (int c = 0; c < N_CTX_P; c++) begin
          if (seen_tu_r[c] | ev_tu_w[c]) tuiv_r[c]   <= tuiv_r[c] + 32'd1;
          if (seen_mr_r[c] | ev_mr_w[c]) mreset_r[c] <= mreset_r[c] + 32'd1;
          if ((seen_tu_r[c] | ev_tu_w[c]) |
              (seen_mr_r[c] | ev_mr_w[c]))
            dirty_p_o[c] <= 1'b1;
        end
        seen_tu_r <= '0;
        seen_mr_r <= '0;
      end

      // last, so that a start wins over the counts above
      strm_q_r <= streaming_i;
      for (int c = 0; c < N_CTX_P; c++) begin
        if (streaming_i[c] && !strm_q_r[c]) begin : g_start
          start_r[c]  <= start_r[c] + 32'd1;
          mreset_r[c] <= '0;
          tuiv_r[c]   <= '0;
          ftx_r[c]    <= {31'd0, ev_f_w[c]};
          // what came before the start does not count for the new run, but a packet of this clock does
          seen_tu_r[c] <= ev_tu_w[c];
          seen_mr_r[c] <= ev_mr_w[c];
          dirty_p_o[c] <= 1'b1;
        end
        else if (!streaming_i[c] && strm_q_r[c]) begin : g_stop
          stop_r[c]    <= stop_r[c] + 32'd1;
          dirty_p_o[c] <= 1'b1;
        end : g_stop
      end
    end
  end : diag_track

  wire [IXW_C-1:0] ridx_w = (32'(rd_idx_i) < N_CTX_P)
                            ? rd_idx_i[IXW_C-1:0]
                            : '0;
  always_comb begin : diag_read
    rd_start_o  = start_r[ridx_w];
    rd_stop_o   = stop_r[ridx_w];
    rd_mreset_o = mreset_r[ridx_w];
    rd_tu_o     = tuiv_r[ridx_w];
    rd_ftx_o    = ftx_r[ridx_w];
  end : diag_read

endmodule

`default_nettype wire
