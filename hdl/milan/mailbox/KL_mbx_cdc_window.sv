// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
/*
 * KL_mbx_cdc_window: carries one window's requests from the mailbox clock (sys) to the datapath clock (dp), and the
 * answers back. KL_mbx_cdc has one for each window (docs/design/MAILBOX_SPLIT.md, "The crossing").
 *
 * A request crosses with its tag, and the answer comes back with the same tag. In between, the requester speaks the
 * processor's protocol: it raises req when wait is low, and takes the answer in the first cycle in which wait is low.
 *
 *   - The fields change only while req is low, one cycle before it rises at the latest. The datapath registers a word
 *     that it computes from the EDIT window's fields, and relies on this (#927).
 *   - The newest request wins. The mailbox closes a window that waits too long ("The face block" of that page) and may
 *     open the next one while the datapath still serves the old one. The requester then starts again with the new
 *     fields. An old answer that is already on its way has the old tag, and KL_mbx discards it.
 *   - Both sides must be reset together, as the SoC does. After a reset of one side alone the two handshakes can
 *     disagree, and then the window stops answering.
 */

`default_nettype none

module KL_mbx_cdc_window #(
  parameter int unsigned TAG_W_P = 4,    //! the window's tag
  parameter int unsigned RQ_W_P  = 38,   //! the request's fields
  parameter int unsigned ANS_W_P = 32    //! the answer
) (
  input  wire                sys_clk_i,     //! the mailbox's clock
  input  wire                sys_rst_n,     //! synchronous active-low reset, sys
  input  wire                dp_clk_i,      //! the datapath's clock
  input  wire                dp_rst_n,      //! synchronous active-low reset, dp
  // the mailbox side (sys)
  input  wire                m_req_i,       //! a request is open: tag and fields hold
  input  wire  [TAG_W_P-1:0] m_tag_i,       //! the request's tag, held with it
  input  wire  [RQ_W_P-1:0]  m_rq_i,        //! the request's fields, held with it
  output logic               m_ans_p_o,     //! one-cycle pulse: the answer
  output logic [TAG_W_P-1:0] m_ans_tag_o,   //! the tag it was asked under
  output logic [ANS_W_P-1:0] m_ans_data_o,  //! the answer, with m_ans_p_o
  // the datapath side (dp): the processor's request protocol
  output logic               d_req_o,       //! a request is up
  output logic [RQ_W_P-1:0]  d_rq_o,        //! its fields
  input  wire  [ANS_W_P-1:0] d_data_i,      //! the answer, valid when d_wait_i is low
  input  wire                d_wait_i       //! the datapath is not ready with the answer
);

  // ---- the request, on its way in ----
  logic m_req_q_r, m_send_r, m_rcv_w;
  always_ff @(posedge sys_clk_i) begin : m_in
    if (!sys_rst_n) begin
      m_req_q_r <= 1'b0;
      m_send_r  <= 1'b0;
    end else begin
      m_req_q_r <= m_req_i;
      // cdc_handshake sends on a rising edge: hold until it was taken, then go low
      if (m_send_r) begin
        if (m_rcv_w) m_send_r <= 1'b0;
      end else if (m_req_i && !m_req_q_r) begin
        m_send_r <= 1'b1;
      end
    end
  end : m_in

  logic [TAG_W_P+RQ_W_P-1:0] in_w;
  logic                      in_p_w;
  cdc_handshake #(.WIDTH(TAG_W_P + RQ_W_P)) u_in (
    .src_clk(sys_clk_i), .src_rst_n(sys_rst_n), .src_in({m_tag_i, m_rq_i}), .src_send(m_send_r),
    .src_rcv(m_rcv_w), .dest_clk(dp_clk_i), .dest_rst_n(dp_rst_n), .dest_out(in_w), .dest_req(in_p_w));

  // ---- the requester, in the datapath clock ----
  typedef enum logic [1:0] {IDLE_S, PRE_S, REQ_S, ANS_S} rq_state_e;
  rq_state_e          st_r;
  logic [TAG_W_P-1:0] tag_r;
  logic [RQ_W_P-1:0]  rq_r;
  logic [ANS_W_P-1:0] ans_r;
  logic               again_r, out_send_r, out_rcv_w;

  assign d_req_o = (st_r == REQ_S);
  assign d_rq_o  = rq_r;

  always_ff @(posedge dp_clk_i) begin : requester
    if (!dp_rst_n) begin
      st_r       <= IDLE_S;
      tag_r      <= '0;
      rq_r       <= '0;
      ans_r      <= '0;
      again_r    <= 1'b0;
      out_send_r <= 1'b0;
    end else begin
      if (in_p_w) begin
        tag_r <= in_w[RQ_W_P +: TAG_W_P];
        rq_r  <= in_w[RQ_W_P-1:0];
      end
      unique case (st_r)
        IDLE_S: if (in_p_w) st_r <= PRE_S;
        // req is low here for one cycle at least, so the datapath sees each request rise
        PRE_S:  if (in_p_w) st_r <= PRE_S; else if (!d_wait_i) st_r <= REQ_S;
        REQ_S: begin
          if (in_p_w) begin
            st_r <= PRE_S;
          end else if (!d_wait_i) begin
            ans_r      <= d_data_i;
            out_send_r <= 1'b1;
            st_r       <= ANS_S;
          end
        end
        default: begin   // ANS_S: the answer is on its way back; a request that comes now waits in rq_r
          if (in_p_w) again_r <= 1'b1;
          if (out_rcv_w) begin
            out_send_r <= 1'b0;
            again_r    <= 1'b0;
            st_r       <= (again_r || in_p_w) ? PRE_S : IDLE_S;
          end
        end
      endcase
    end
  end : requester

  // ---- the answer, on its way out; cdc_handshake keeps its own copy of tag_r, so a new request may change it ----
  logic [TAG_W_P+ANS_W_P-1:0] out_w;
  logic                       out_p_w;
  cdc_handshake #(.WIDTH(TAG_W_P + ANS_W_P)) u_out (
    .src_clk(dp_clk_i), .src_rst_n(dp_rst_n), .src_in({tag_r, ans_r}), .src_send(out_send_r),
    .src_rcv(out_rcv_w), .dest_clk(sys_clk_i), .dest_rst_n(sys_rst_n), .dest_out(out_w), .dest_req(out_p_w));

  assign m_ans_p_o    = out_p_w;
  assign m_ans_tag_o  = out_w[ANS_W_P +: TAG_W_P];
  assign m_ans_data_o = out_w[ANS_W_P-1:0];

endmodule

`default_nettype wire
