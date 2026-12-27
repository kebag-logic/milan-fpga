/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
/*
 * KL_gptp_txticket: notes each frame that the gPTP engine sends, for KL_gptp_txret, and tells the engine when it may
 * begin another one.
 *
 * A frame is noted when its last byte is taken. From there to the MAC the frames go through one FIFO path without a
 * drop, so their order is fixed. The engine holds the last byte while it has to wait; only a byte that is taken counts,
 * or one frame would be noted twice.
 *
 * The engine asks for credit before it begins a Pdelay_Req, a Sync or an Announce. Pdelay_Resp and the Follow_Up
 * messages do not ask, so they can begin without credit. Credit never stops a frame that has begun, because that would
 * also stop the part of the engine that takes the answers.
 *
 * outstanding_o goes up with a note and down when the engine takes the answer. So it is always the number of entries in
 * the ledger and in the queue of answers together, and TXTS_CAP_N_P places are enough for each.
 */

`default_nettype none

module KL_gptp_txticket #(
    //! frames that may be on their way at once
    parameter int unsigned TXTS_CAP_N_P  = 8,
    //! credit is given while at least this many places are free: one for the frame that gets it, and three for a
    //! Pdelay_Resp and two Follow_Up, which do not ask
    parameter int unsigned MAND_RSV_C    = 4,
    //! width of the number of the note
    parameter int unsigned TXTS_AIDX_W_P = 12,
    //! octet offsets of messageType and sequenceId in the frame (802.1AS-2020 10.6.2)
    parameter int unsigned TYPE_IDX_P    = 14,
    parameter int unsigned SEQ_IDX_HI_P  = 44,
    parameter int unsigned SEQ_IDX_LO_P  = 45
) (
    input  wire clk_i,               //! plane clock (axis_clk)
    input  wire rst_n,               //! synchronous active-low reset

    //! ---- the engine's TX byte face, only read: a beat counts when valid and ready are 1 ----
    input  wire       tx_valid_i,
    input  wire       tx_ready_i,
    input  wire       tx_sof_i,
    input  wire       tx_eof_i,
    input  wire [7:0] tx_data_i,

    //! ---- the note: one pulse for a frame, in the clock after its last byte ----
    output logic                     alloc_o,
    output logic               [3:0] alloc_type_o,
    output logic              [15:0] alloc_seq_o,
    //! 0: the frame ended before its sequenceId, which no gPTP frame does; it can only get "no time"
    output logic                     alloc_tagged_o,
    //! the number of the note; nothing reads it today
    output logic [TXTS_AIDX_W_P-1:0] alloc_aidx_o,

    //! pulse: the engine took an answer
    input  wire  res_accept_i,
    //! no credit: KL_gptp_txret is sealed
    input  wire  credit_hold_i,

    //! the engine may begin a frame that asks for credit
    output wire  tx_credit_o,
    //! frames that have no answer yet
    output wire [$clog2(TXTS_CAP_N_P + 1):0] outstanding_o,
    //! notes beyond the capacity; that cannot happen, and is counted if it does
    output logic [15:0] dbg_alloc_ovf_o
);

  //! one bit more than the count needs, so that the check for an overflow can see it
  localparam int unsigned OCC_W_C = $clog2(TXTS_CAP_N_P + 1) + 1;
  //! the counter stops after the last octet of sequenceId; nothing after it is read
  localparam int unsigned BCNT_W_C = $clog2(SEQ_IDX_LO_P + 2);
  localparam logic [BCNT_W_C-1:0] BCNT_MAX_C = BCNT_W_C'(SEQ_IDX_LO_P + 1);

  //! one format string each: $error takes every later argument as a value
  if (TXTS_CAP_N_P < MAND_RSV_C + 2 || TXTS_CAP_N_P > 16) begin : g_refuse_cap
    $error("KL_gptp_txticket: TXTS_CAP_N_P=%0d is outside MAND_RSV_C+2=%0d..16. Below the reserve plus one gated frame the admission bound does not hold and the un-gated mandatory frames could be refused capacity; above 16 the carried indices stop separating a live window from a wrapped one.",
           TXTS_CAP_N_P, MAND_RSV_C + 2);
  end else if (SEQ_IDX_LO_P != SEQ_IDX_HI_P + 1 || TYPE_IDX_P >= SEQ_IDX_HI_P)
  begin : g_refuse_offsets
    $error("KL_gptp_txticket: tag offsets TYPE_IDX_P=%0d, SEQ_IDX_HI_P=%0d, SEQ_IDX_LO_P=%0d are not the 802.1AS common header layout (messageType ahead of a contiguous big-endian sequenceId).",
           TYPE_IDX_P, SEQ_IDX_HI_P, SEQ_IDX_LO_P);
  end

  // ---- read type and sequenceId ----
  logic beat_w;
  assign beat_w = tx_valid_i & tx_ready_i;

  logic [BCNT_W_C-1:0] bcnt_r;
  logic [BCNT_W_C-1:0] bcnt_w;
  //! the number of the octet in this clock. The first one is 0 whatever came before, so an error does not spread
  assign bcnt_w = tx_sof_i ? BCNT_W_C'(0)
                           : ((bcnt_r == BCNT_MAX_C) ? BCNT_MAX_C
                                                     : bcnt_r + BCNT_W_C'(1));

  logic  [3:0] type_r;
  logic [15:0] seq_r;
  logic        tagged_r;
  //! the last octet of sequenceId is on the bus now
  logic seq_lo_w;
  assign seq_lo_w = (bcnt_w == BCNT_W_C'(SEQ_IDX_LO_P));

  always_ff @(posedge clk_i) begin : frame_parse
    if (!rst_n) begin
      bcnt_r   <= BCNT_W_C'(0);
      type_r   <= 4'd0;
      seq_r    <= 16'd0;
      tagged_r <= 1'b0;
    end else if (beat_w) begin
      bcnt_r <= bcnt_w;
      if (tx_sof_i) begin
        //! a new frame
        type_r   <= 4'd0;
        seq_r    <= 16'd0;
        tagged_r <= 1'b0;
      end
      //! messageType is the low nibble; the high one is transportSpecific
      if (bcnt_w == BCNT_W_C'(TYPE_IDX_P))   type_r      <= tx_data_i[3:0];
      if (bcnt_w == BCNT_W_C'(SEQ_IDX_HI_P)) seq_r[15:8] <= tx_data_i;
      if (seq_lo_w) begin
        seq_r[7:0] <= tx_data_i;
        tagged_r   <= 1'b1;
      end
    end
  end : frame_parse

  // ---- the note ----
  logic alloc_w;
  //! the last byte is taken
  assign alloc_w = beat_w & tx_eof_i;

  logic [TXTS_AIDX_W_P-1:0] aidx_r;

  always_ff @(posedge clk_i) begin : allocate
    if (!rst_n) begin
      alloc_o        <= 1'b0;
      alloc_type_o   <= 4'd0;
      alloc_seq_o    <= 16'd0;
      alloc_tagged_o <= 1'b0;
      alloc_aidx_o   <= '0;
      aidx_r         <= '0;
    end else begin
      alloc_o <= alloc_w;
      if (alloc_w) begin
        //! type and sequenceId may end with this very byte
        alloc_type_o   <= (bcnt_w == BCNT_W_C'(TYPE_IDX_P)) ? tx_data_i[3:0]
                                                            : type_r;
        alloc_seq_o    <= seq_lo_w ? {seq_r[15:8], tx_data_i} : seq_r;
        alloc_tagged_o <= tagged_r | seq_lo_w;
        alloc_aidx_o   <= aidx_r;
        aidx_r         <= aidx_r + TXTS_AIDX_W_P'(1);
      end
    end
  end : allocate

  // ---- how many are on their way ----
  logic [OCC_W_C-1:0] outst_r;
  assign outstanding_o = outst_r;

  //! stops at the capacity: after a wrap the engine would get credit just when a frame has been lost track of
  logic ovf_w;
  assign ovf_w = alloc_o & ~res_accept_i & (outst_r == OCC_W_C'(TXTS_CAP_N_P));

  always_ff @(posedge clk_i) begin : outstanding_count
    if (!rst_n) begin
      outst_r         <= OCC_W_C'(0);
      dbg_alloc_ovf_o <= 16'd0;
    end else begin
      if (ovf_w) dbg_alloc_ovf_o <= dbg_alloc_ovf_o + 16'd1;
      if (alloc_o & ~res_accept_i) begin
        if (!ovf_w) outst_r <= outst_r + OCC_W_C'(1);
      end else if (~alloc_o & res_accept_i) begin
        if (|outst_r) outst_r <= outst_r - OCC_W_C'(1);
      end
`ifndef SYNTHESIS
      if (outst_r > OCC_W_C'(TXTS_CAP_N_P))
        $error("KL_gptp_txticket: outstanding exceeded TXTS_CAP_N_P");
      if (res_accept_i && (outst_r == OCC_W_C'(0)))
        $error("KL_gptp_txticket: a result was accepted with nothing outstanding");
`endif
    end
  end : outstanding_count

  assign tx_credit_o = ~credit_hold_i &
                       (outst_r <= OCC_W_C'(TXTS_CAP_N_P - MAND_RSV_C));

endmodule : KL_gptp_txticket

`default_nettype wire
