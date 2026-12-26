`default_nettype none
// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_counter_query: the GET_COUNTERS answer face of milan_datapath.
//
// The processor asks for one quadlet at a time: a descriptor {type, index}
// and a word, 0..31 for the counters_block quadlet at block byte 4*n and 32
// for the counters_valid mask. This block registers that selector, picks
// the quadlet from the counters the datapath keeps, and registers the
// answer. It answers STREAM_INPUT (the AAF inputs through the stream
// monitor's read port, then the CRF input), STREAM_OUTPUT, AVB_INTERFACE 0
// and CLOCK_DOMAIN 0. Anything else is zero data under an empty mask.
//
// Clock and reset: axis_clk; axis_resetn, asynchronous, active low, clears
// the selector copy, the two serve flags and the answer register.
// Latency: a new selector held with the request is taken on the fourth
// clock. It registers on the first edge; the answer, computed from that
// copy, and the first serve flag register on the second; the second flag
// on the third. Wait is then low while the live selector equals the copy,
// and a selector change raises it on the clock the change appears. A repeat
// of the copied selector, after a clock without a request, finds its answer
// ready and is taken on the third clock.
// Stores: the selector copy, the two serve flags and the answer register,
// owned here only. The counters it reads stay in the datapath.
//
// The parameters are the top's numbers and the ports the top's nets, each
// under the top's name, so the moved text reads unchanged. Two outputs
// differ: the moved text declares ctrq_index_r and mon_diag_col_w itself,
// so they leave through ctrq_index_o and mon_diag_col_o. N_STREAMS is the
// AAF inputs, ACMP_SINKS_C the inputs with the CRF input, CRF_SNK_IDX_C
// the CRF input's index and ACMP_SRC_C the outputs. None has a default, so
// an instance must name every one. The descriptor types are KL_query_pkg's.
// The page is doc/KL_counter_query.md.
module KL_counter_query #(
  parameter int N_STREAMS,
  parameter int ACMP_SRC_C,
  parameter int ACMP_SINKS_C,
  parameter int CRF_SNK_IDX_C
) (
  //! the datapath's stream clock and its active-low reset
  input  wire             axis_clk,
  input  wire             axis_resetn,
  //! the processor's GET_COUNTERS read face: the selector, then the answer
  input  wire             pp_ctr_req_w,
  input  wire [15:0]      pp_ctr_desc_type_w,
  input  wire [15:0]      pp_ctr_desc_index_w,
  input  wire  [5:0]      pp_ctr_word_w,
  output wire [31:0]      pp_ctr_data_w,
  output wire             pp_ctr_wait_w,
  //! the stream monitor's one-counter read: sink and column out, value in
  output wire  [3:0]      aecp_diag_idx_w,
  output wire  [3:0]      mon_diag_col_o,
  input  wire [31:0]      mon_diag_q_w,
  //! the talker diagnostics' read index and their five counters
  output wire [15:0]      ctrq_index_o,
  input  wire [5*32-1:0]  tkdiag_cnt_w,
  //! the AVB_INTERFACE 0 and CLOCK_DOMAIN 0 counters the datapath keeps
  input  wire [31:0]      ctr_linkup_r,
  input  wire [31:0]      ctr_linkdn_r,
  input  wire [31:0]      ctr_gmchg_r,
  input  wire [31:0]      ctr_mlock_r,
  input  wire [31:0]      ctr_munlock_r,
  //! the CRF input's ten tallies, KL_crf_rx's
  input  wire [31:0]      crf_lockcnt_w,
  input  wire [31:0]      crf_unlockcnt_w,
  input  wire [31:0]      crf_intrcnt_w,
  input  wire [31:0]      crf_seqerr_w,
  input  wire [31:0]      crf_mrcnt_w,
  input  wire [31:0]      crf_tucnt_w,
  input  wire [31:0]      crf_fmterr_w,
  input  wire [31:0]      crf_latecnt_w,
  input  wire [31:0]      crf_earlycnt_w,
  input  wire [31:0]      crf_pducnt_w
);
  import KL_query_pkg::*;

  //! ELABORATION GUARDS. The CRF input is the row after the AAF inputs, so
  //! a shape has N_STREAMS input rows, or one more. N_STREAMS is the larger
  //! of the listener and talker counts: a shape with fewer listeners than
  //! talkers breaks this, and its CRF input would answer no counters.
  //! One format string each: $error takes every later argument as a value.
  if (ACMP_SINKS_C != N_STREAMS && ACMP_SINKS_C != N_STREAMS + 1) begin : gen_guard_sink_rows
    $error("KL_counter_query: ACMP_SINKS_C=%0d is neither N_STREAMS (%0d) nor N_STREAMS+1, so the CRF input is not the row after the AAF inputs.",
           ACMP_SINKS_C, N_STREAMS);
  end
  if (CRF_SNK_IDX_C != ((ACMP_SINKS_C > N_STREAMS) ? N_STREAMS : 0)) begin : gen_guard_crf_index
    $error("KL_counter_query: CRF_SNK_IDX_C=%0d is not the CRF input's row: it is N_STREAMS (%0d) when ACMP_SINKS_C (%0d) is above it, else 0.",
           CRF_SNK_IDX_C, N_STREAMS, ACMP_SINKS_C);
  end

  // ------------------------------------------------------------------------
  //  GET_COUNTERS (1722.1-2021 7.4.42, Milan v1.2 5.4.2.25 / Table 5.16)
  // ------------------------------------------------------------------------
  //! The processor parses the command and lays out the response; THIS file
  //! says what the numbers mean, because the events Table 5.6 counts happen
  //! here. One quadlet is asked for at a time on ctr_word_o: 0..31 is the
  //! Table 7-157 counters_block quadlet at block byte 4*n, and 32 is the
  //! counters_valid mask itself.
  //!
  //! TWO ORDERS, AND THEY DIFFER. KL_avtp_rx_monitor_ctx publishes its twelve
  //! tallies in its OWN order (its C_*_C localparams: ..., UF, LT, ET, FRX,
  //! then TV, TNV last, because the tv pair was added after the rest). The
  //! standard interleaves them: TIMESTAMP_VALID and TIMESTAMP_NOT_VALID sit
  //! at offsets 24 and 28, BEFORE UNSUPPORTED_FORMAT at 32. The case below is
  //! written in the standard's offset order with the monitor's own symbol
  //! names on the right, so the two orderings are visible side by side rather
  //! than fused into a transcribed table of numbers.
  //!
  //! MASK BIT == QUADLET INDEX. Table 7-156 numbers MEDIA_LOCKED bit #31 and
  //! Table 7-157 puts it at offset 0; TIMESTAMP_VALID is bit #25 at offset
  //! 24. So the table's bit # is 31 - n and its weight is 2^n, which makes
  //! the counters_valid bit for quadlet n exactly bit n of a conventional
  //! LSB-0 word. 0xFFF is quadlets 0..11 = every counter Table 7-157 defines
  //! for a STREAM_INPUT before the reserved span at offset 48.
  //!
  //! ALL TWELVE, not the ten Milan makes mandatory. Milan v1.2 Table 5.6
  //! does not require TIMESTAMP_VALID / TIMESTAMP_NOT_VALID (they are an IEEE
  //! set Milan declines to compel, NOT a Milan addition), but this monitor
  //! genuinely counts them per sink, and 7.4.42.2's bit means "this counter
  //! exists and is valid". Claiming a counter we keep is honest; the failure
  //! mode this face exists to avoid is the reverse - a mask of ones over a
  //! block that never moves.
  localparam int MON_ML_C  = 0, MON_MU_C  = 1, MON_SI_C = 2, MON_SM_C  = 3,
                 MON_MR_C  = 4, MON_TU_C  = 5, MON_UF_C = 6, MON_LT_C  = 7,
                 MON_ET_C  = 8, MON_FRX_C = 9, MON_TV_C = 10, MON_TNV_C = 11;
  localparam logic [31:0] CTR_VALID_SIN_C = 32'h0000_0FFF;

  //! WHICH OBJECT WE ARE ALLOWED TO ANSWER FOR. There is no NO_SUCH_DESCRIPTOR
  //! arm on this face - it carries data and a mask, nothing else - so an
  //! index the monitor has no context for MUST come back as an empty mask
  //! rather than as some other sink's numbers. aecp_diag_idx_w is only four
  //! bits and KL_avtp_rx_monitor_ctx CLAMPS an out-of-range value to 0, so
  //! feeding it ctr_desc_index_o unguarded would answer a GET_COUNTERS for
  //! STREAM_INPUT 9 with sink 0's counters under a full mask: a wrong-object
  //! answer, which is the same class of lie as an advertised zero. The guard
  //! is the reason the index is qualified before it is narrowed.
  //!
  //! N_STREAMS is the monitor's N_LISTENERS_P. The CRF sink appended after the
  //! AAF inputs has no monitor context, so this guard stops below it; its row
  //! is KL_crf_rx's and is served by ctr_crf_w further down.
  //! -------------------------------------------------------------------
  //! REGISTERED ANSWER SERVER (USER 2026-08-15: pipeline the failing
  //! endpoints). The v48 route failed at WNS -1.7 on ONE cone: the engine's
  //! captured selectors left the processor, ran the answer muxes below
  //! combinationally (the audio-map page scans and the Tables 5.9-5.12 flag
  //! terms are over a nanosecond deep), and landed back in the engine's
  //! gather register in the same cycle. The faces' OWN wait contract is the
  //! cut: selectors register HERE, the deep mux computes from the REGISTERED
  //! copy into a data register, and wait holds each beat until it is there:
  //! the header's Latency paragraph counts the clocks. The engine's gather
  //! beats are HOLD-tolerant by design (the integrator-hold checks in the
  //! harnesses), and the per-beat cost is a few clocks against millisecond
  //! commands.
  wire  [31:0] ctr_ans_raw_w;
  logic [15:0] ctrq_type_r, ctrq_index_r;
  logic  [5:0] ctrq_word_r;
  logic        ctr_srv1_r, ctr_srv2_r;
  logic [31:0] ctr_data_r;
  wire ctr_sel_match_w = (ctrq_type_r  == pp_ctr_desc_type_w)
                      && (ctrq_index_r == pp_ctr_desc_index_w)
                      && (ctrq_word_r  == pp_ctr_word_w);
  always_ff @(posedge axis_clk or negedge axis_resetn) begin : ctr_answer_srv
    if (!axis_resetn) begin
      ctrq_type_r <= 16'd0; ctrq_index_r <= 16'd0; ctrq_word_r <= 6'd0;
      ctr_srv1_r  <= 1'b0;  ctr_srv2_r   <= 1'b0;  ctr_data_r  <= 32'd0;
    end else begin
      ctrq_type_r  <= pp_ctr_desc_type_w;
      ctrq_index_r <= pp_ctr_desc_index_w;
      ctrq_word_r  <= pp_ctr_word_w;
      ctr_srv1_r   <= pp_ctr_req_w && ctr_sel_match_w;
      ctr_srv2_r   <= pp_ctr_req_w && ctr_sel_match_w && ctr_srv1_r;
      ctr_data_r   <= ctr_ans_raw_w;
    end
  end

  wire ctr_sin_w = (ctrq_type_r == DESC_STREAM_INPUT_C)
                && (ctrq_index_r < 16'(N_STREAMS));

  assign aecp_diag_idx_w = ctr_sin_w ? ctrq_index_r[3:0] : 4'd0;

  //! The quadlet names a monitor COLUMN, and the monitor reads that one
  //! counter of the sink (#640 M6: one table read, no word multiplexer).
  logic [3:0]  mon_diag_col_w;
  logic        ctr_col_v_w;   //! the quadlet is one of the twelve counters
  always_comb begin
    ctr_col_v_w = 1'b1;
    unique case (ctrq_word_r)
      6'd0    : mon_diag_col_w = 4'(MON_ML_C);  // @0   MEDIA_LOCKED
      6'd1    : mon_diag_col_w = 4'(MON_MU_C);  // @4   MEDIA_UNLOCKED
      6'd2    : mon_diag_col_w = 4'(MON_SI_C);  // @8   STREAM_INTERRUPTED
      6'd3    : mon_diag_col_w = 4'(MON_SM_C);  // @12  SEQ_NUM_MISMATCH
      6'd4    : mon_diag_col_w = 4'(MON_MR_C);  // @16  MEDIA_RESET
      6'd5    : mon_diag_col_w = 4'(MON_TU_C);  // @20  TIMESTAMP_UNCERTAIN
      6'd6    : mon_diag_col_w = 4'(MON_TV_C);  // @24  TIMESTAMP_VALID
      6'd7    : mon_diag_col_w = 4'(MON_TNV_C); // @28  TIMESTAMP_NOT_VALID
      6'd8    : mon_diag_col_w = 4'(MON_UF_C);  // @32  UNSUPPORTED_FORMAT
      6'd9    : mon_diag_col_w = 4'(MON_LT_C);  // @36  LATE_TIMESTAMP
      6'd10   : mon_diag_col_w = 4'(MON_ET_C);  // @40  EARLY_TIMESTAMP
      6'd11   : mon_diag_col_w = 4'(MON_FRX_C); // @44  FRAMES_RX
      default : begin              // counters_valid, @48..@92 reserved,
        mon_diag_col_w = 4'(MON_ML_C);  // @96.. ENTITY_SPECIFIC
        ctr_col_v_w    = 1'b0;
      end
    endcase
  end
  logic [31:0] ctr_blk_w;
  assign ctr_blk_w = ctr_col_v_w              ? mon_diag_q_w
                   : (ctrq_word_r == 6'd32)   ? CTR_VALID_SIN_C   // counters_valid
                   : 32'd0;
  //! Table 7-158 numbers LINK_UP bit #31 (quadlet 0), LINK_DOWN #30 (1),
  //! GPTP_GM_CHANGED #26 (5, block byte 20); Table 7-160 LOCKED #31 (0),
  //! UNLOCKED #30 (1). Mask bit n = quadlet n, LSB-0 (the Table 7-156
  //! arithmetic in the Stream Input section above).
  localparam logic [31:0] CTR_VALID_AVB_C  = 32'h0000_0023;
  localparam logic [31:0] CTR_VALID_CKD_C  = 32'h0000_0003;
  //! ONE interface and ONE clock domain in every shipped shape, so index 0
  //! is the only object either family can answer for - the same
  //! wrong-object rule as the Stream Input clamp above: any other index is
  //! an EMPTY mask over a zero block, never quadlets that belong to 0.
  wire ctr_avb_w = (ctrq_type_r == DESC_AVB_INTERFACE_C)
                && (ctrq_index_r == 16'd0);
  wire ctr_ckd_w = (ctrq_type_r == DESC_CLOCK_DOMAIN_C)
                && (ctrq_index_r == 16'd0);

  logic [31:0] ctr_avb_blk_w;
  always_comb begin
    unique case (ctrq_word_r)
      6'd0    : ctr_avb_blk_w = ctr_linkup_r;    // @0   LINK_UP
      6'd1    : ctr_avb_blk_w = ctr_linkdn_r;    // @4   LINK_DOWN
      6'd5    : ctr_avb_blk_w = ctr_gmchg_r;     // @20  GPTP_GM_CHANGED
      6'd32   : ctr_avb_blk_w = CTR_VALID_AVB_C; //      counters_valid
      default : ctr_avb_blk_w = 32'd0;  // FRAMES_TX/RX + RX_CRC_ERROR live
                                        // in mac_rmon's domain: unclaimed
                                        // here rather than claimed-zero
    endcase
  end

  logic [31:0] ctr_ckd_blk_w;
  always_comb begin
    unique case (ctrq_word_r)
      6'd0    : ctr_ckd_blk_w = ctr_mlock_r;     // @0   LOCKED
      6'd1    : ctr_ckd_blk_w = ctr_munlock_r;   // @4   UNLOCKED
      6'd32   : ctr_ckd_blk_w = CTR_VALID_CKD_C; //      counters_valid
      default : ctr_ckd_blk_w = 32'd0;
    endcase
  end

  //! Stream Output uses Milan Table 5.17, not IEEE Table 7-159. Milan removes
  //! three IEEE counters and compacts the surviving five into quadlets 0..4.
  localparam logic [31:0] CTR_VALID_SOUT_C = 32'h0000_001F;
  wire ctr_sout_w = (ctrq_type_r == DESC_STREAM_OUTPUT_C)
                 && (32'(ctrq_index_r) < ACMP_SRC_C);
  logic [31:0] ctr_sout_blk_w;
  always_comb begin
    unique case (ctrq_word_r)
      6'd0    : ctr_sout_blk_w = tkdiag_cnt_w[0*32 +: 32]; // STREAM_START
      6'd1    : ctr_sout_blk_w = tkdiag_cnt_w[1*32 +: 32]; // STREAM_STOP
      6'd2    : ctr_sout_blk_w = tkdiag_cnt_w[2*32 +: 32]; // MEDIA_RESET
      6'd3    : ctr_sout_blk_w = tkdiag_cnt_w[3*32 +: 32]; // TIMESTAMP_UNCERTAIN
      6'd4    : ctr_sout_blk_w = tkdiag_cnt_w[4*32 +: 32]; // FRAMES_TX
      6'd32   : ctr_sout_blk_w = CTR_VALID_SOUT_C;
      default : ctr_sout_blk_w = 32'd0;
    endcase
  end

  //! THE CRF MEDIA CLOCK INPUT (#529). The shape appends it as the Stream
  //! Input at CRF_SNK_IDX_C = N_STREAMS, and Milan 5.3.8.10 owes it the
  //! Table 5.6 counters "for each Stream Input" with no CRF exemption, so
  //! Table 5.16 applies to it as to any AAF input. Its ten tallies are
  //! KL_crf_rx's, 32-bit and wrapping (gh #61). Milan keeps the IEEE Table
  //! 7-157 offsets for a Stream Input (only Table 5.17 compacts, and only for
  //! Stream Outputs), so the quadlets below are the AAF rows' and only the
  //! mask differs. 0xF3F claims the ten and leaves TIMESTAMP_VALID and
  //! TIMESTAMP_NOT_VALID (quadlets 6 and 7) unclaimed: the CRF engine keeps
  //! no tally for them, and claiming a counter nothing moves is the lie this
  //! face exists to prevent. A shape that declares no CRF sink has no such
  //! row, and the guard keeps the neighbouring index from answering for it.
  localparam logic [31:0] CTR_VALID_CRF_C = 32'h0000_0F3F;
  wire ctr_crf_w = (ACMP_SINKS_C > N_STREAMS)
                && (ctrq_type_r == DESC_STREAM_INPUT_C)
                && (32'(ctrq_index_r) == CRF_SNK_IDX_C);
  logic [31:0] ctr_crf_blk_w;
  always_comb begin : ctr_crf_block
    unique case (ctrq_word_r)
      6'd0    : ctr_crf_blk_w = crf_lockcnt_w;   // @0   MEDIA_LOCKED
      6'd1    : ctr_crf_blk_w = crf_unlockcnt_w; // @4   MEDIA_UNLOCKED
      6'd2    : ctr_crf_blk_w = crf_intrcnt_w;   // @8   STREAM_INTERRUPTED
      6'd3    : ctr_crf_blk_w = crf_seqerr_w;    // @12  SEQ_NUM_MISMATCH
      6'd4    : ctr_crf_blk_w = crf_mrcnt_w;     // @16  MEDIA_RESET
      6'd5    : ctr_crf_blk_w = crf_tucnt_w;     // @20  TIMESTAMP_UNCERTAIN
      6'd8    : ctr_crf_blk_w = crf_fmterr_w;    // @32  UNSUPPORTED_FORMAT
      6'd9    : ctr_crf_blk_w = crf_latecnt_w;   // @36  LATE_TIMESTAMP
      6'd10   : ctr_crf_blk_w = crf_earlycnt_w;  // @40  EARLY_TIMESTAMP
      6'd11   : ctr_crf_blk_w = crf_pducnt_w;    // @44  FRAMES_RX
      6'd32   : ctr_crf_blk_w = CTR_VALID_CRF_C; //      counters_valid
      default : ctr_crf_blk_w = 32'd0;  // @24/@28 unclaimed, @48.. reserved
    endcase
  end : ctr_crf_block

  //! Everything else, including ENTITY and out-of-range indices, answers zero data
  //! AND an empty mask on the same term, so the two can never disagree.
  assign ctr_ans_raw_w = ctr_sin_w ? ctr_blk_w
                       : ctr_crf_w ? ctr_crf_blk_w
                       : ctr_sout_w ? ctr_sout_blk_w
                       : ctr_avb_w ? ctr_avb_blk_w
                       : ctr_ckd_w ? ctr_ckd_blk_w
                       : 32'd0;
  //! HOLD per the face contract while the registered server settles (the
  //! header's Latency paragraph), then the answer is stable in ctr_data_r.
  assign pp_ctr_data_w = ctr_data_r;
  //! the LIVE match term closes the stale-beat window: the engine may
  //! advance its selector in the same cycle it consumes a beat, and srv2
  //! stays high one cycle past the change - without this term that one
  //! cycle accepted the NEW word with the OLD answer
  assign pp_ctr_wait_w = pp_ctr_req_w && !(ctr_srv2_r && ctr_sel_match_w);

  //! the two nets the datapath reads back, under their port names
  assign ctrq_index_o   = ctrq_index_r;
  assign mon_diag_col_o = mon_diag_col_w;
endmodule
`default_nettype wire
