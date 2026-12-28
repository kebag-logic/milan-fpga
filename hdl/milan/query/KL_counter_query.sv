`default_nettype none
// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_counter_query: answers the processor's GET_COUNTERS reads, one 32-bit word at a time.
//
// The processor gives a descriptor {type, index} and a word: 0 to 31 is the counter at byte 4*n of the counters_block,
// 32 is counters_valid, the mask of the counters that exist. The counters are kept elsewhere; this module picks one.
// A descriptor it does not know gets zero and an empty mask.
//
// Timing: a new request is answered by its fourth clock. pp_ctr_wait_w is high until the answer is there.
// The ports have the names of milan_datapath's nets. How it works: doc/KL_counter_query.md.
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

  //! The CRF input is the row after the AAF inputs, so there are N_STREAMS rows or one more. N_STREAMS is the larger of
  //! the listener and talker counts: with fewer listeners than talkers the CRF input would answer no counters.
  //! One format string each: $error takes every later argument as a value.
  if (ACMP_SINKS_C != N_STREAMS && ACMP_SINKS_C != N_STREAMS + 1) begin : gen_guard_sink_rows
    $error("KL_counter_query: ACMP_SINKS_C=%0d is neither N_STREAMS (%0d) nor N_STREAMS+1, so the CRF input is not the row after the AAF inputs.",
           ACMP_SINKS_C, N_STREAMS);
  end
  if (CRF_SNK_IDX_C != ((ACMP_SINKS_C > N_STREAMS) ? N_STREAMS : 0)) begin : gen_guard_crf_index
    $error("KL_counter_query: CRF_SNK_IDX_C=%0d is not the CRF input's row: it is N_STREAMS (%0d) when ACMP_SINKS_C (%0d) is above it, else 0.",
           CRF_SNK_IDX_C, N_STREAMS, ACMP_SINKS_C);
  end

  //! ---- STREAM_INPUT (1722.1-2021 7.4.42, Table 7-157; Milan 5.4.2.25, Table 5.16) ----
  //! The columns of the stream monitor, in the monitor's own order. The case below has the standard's order.
  localparam int MON_ML_C  = 0, MON_MU_C  = 1, MON_SI_C = 2, MON_SM_C  = 3,
                 MON_MR_C  = 4, MON_TU_C  = 5, MON_UF_C = 6, MON_LT_C  = 7,
                 MON_ET_C  = 8, MON_FRX_C = 9, MON_TV_C = 10, MON_TNV_C = 11;
  //! Bit n stands for word n; the standard counts its bits from the other end. The monitor also counts
  //! TIMESTAMP_VALID and TIMESTAMP_NOT_VALID, which Milan does not ask for, so all twelve are claimed.
  localparam logic [31:0] CTR_VALID_SIN_C = 32'h0000_0FFF;

  //! The request is copied, the answer is picked from the copy and stored. Picking it from the live request within one
  //! clock is too slow.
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

  //! any other request reads sink 0 too; ctr_sin_w keeps that value out of the answer
  assign aecp_diag_idx_w = ctr_sin_w ? ctrq_index_r[3:0] : 4'd0;

  //! the monitor reads one counter of one sink: word to column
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
  //! ---- AVB_INTERFACE (Table 7-158) and CLOCK_DOMAIN (Table 7-160) ----
  localparam logic [31:0] CTR_VALID_AVB_C  = 32'h0000_0023;
  localparam logic [31:0] CTR_VALID_CKD_C  = 32'h0000_0003;
  //! there is one of each, so another index gets an empty mask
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
      default : ctr_avb_blk_w = 32'd0;  // the frame and CRC counters are not kept here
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

  //! ---- STREAM_OUTPUT: Milan's Table 5.17, five counters in words 0 to 4, not the standard's Table 7-159 ----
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

  //! ---- the CRF input ----
  //! It owes the same counters at the same words as an AAF input (Milan 5.3.8.10, #529). KL_crf_rx has no
  //! TIMESTAMP_VALID and no TIMESTAMP_NOT_VALID, so words 6 and 7 are not claimed.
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

  //! anything else: zero, and an empty mask
  assign ctr_ans_raw_w = ctr_sin_w ? ctr_blk_w
                       : ctr_crf_w ? ctr_crf_blk_w
                       : ctr_sout_w ? ctr_sout_blk_w
                       : ctr_avb_w ? ctr_avb_blk_w
                       : ctr_ckd_w ? ctr_ckd_blk_w
                       : 32'd0;
  assign pp_ctr_data_w = ctr_data_r;
  //! The live request is compared too: the processor may ask for the next word in the clock it takes this one, and
  //! ctr_srv2_r is still high then. Without the comparison the new word would get the old answer.
  assign pp_ctr_wait_w = pp_ctr_req_w && !(ctr_srv2_r && ctr_sel_match_w);

  //! which sink index and which column the talker diagnostics and the stream monitor read
  assign ctrq_index_o   = ctrq_index_r;
  assign mon_diag_col_o = mon_diag_col_w;
endmodule
`default_nettype wire
