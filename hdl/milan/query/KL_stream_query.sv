`default_nettype none
// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_stream_query: answers the processor's GET_STREAM_INFO, GET_AVB_INFO and GET_AS_PATH reads, one 64-bit word at a
// time, and judges the format of a SET_STREAM_FORMAT.
//
// The processor gives a kind (0 stream info, 1 AVB info, 2 AS path), a descriptor {type, index}, a selector and an
// ordinal. Kind 0, selector 15 is the verdict on the format in pp_gsi_prop_fmt_w. The values come from milan_datapath;
// kept here are the snapshots for GET_AVB_INFO and GET_AS_PATH and the result of the map scan, which can be up to two
// passes old.
//
// Timing: a new request is answered by its fourth clock; the verdict also waits for a running restore of the maps.
// pp_gsi_wait_w is high until the answer is there.
// The ports have the names of milan_datapath's nets. How it works: doc/KL_stream_query.md.
module KL_stream_query #(
  parameter int          N_STREAMS,
  parameter int          ACMP_SRC_C,
  parameter int          ACMP_SINKS_C,
  parameter int          CRF_SNK_IDX_C,
  parameter int          CRF_TUID_C,
  parameter int unsigned ASP_SLOTS_C,
  parameter int          ADP_DMAP_IN_KEYS_C,
  parameter int          ADP_STRIN_NFMT_C,
  parameter int          ADP_STROUT_NFMT_C,
  parameter logic [63:0] ADP_STRIN_FMT_C [0:ADP_STRIN_NFMT_C-1],
  parameter logic [63:0] ADP_STROUT_FMT_C [0:ADP_STROUT_NFMT_C-1],
  parameter logic [63:0] ADP_CRF_FMT_C,
  parameter logic [63:0] ADP_CRF_OUT_FMT_C
) (
  //! the datapath's stream clock and its active-low reset
  input  wire                        axis_clk,
  input  wire                        axis_resetn,
  //! the processor's Milan-info read face: the request, then the answer
  input  wire                        pp_gsi_req_w,
  input  wire  [1:0]                 pp_gsi_kind_w,
  input  wire [15:0]                 pp_gsi_desc_type_w,
  input  wire [15:0]                 pp_gsi_desc_index_w,
  input  wire  [3:0]                 pp_gsi_sel_w,
  input  wire  [7:0]                 pp_gsi_ord_w,
  input  wire [63:0]                 pp_gsi_prop_fmt_w,
  output wire [63:0]                 pp_gsi_data_w,
  output wire                        pp_gsi_wait_w,
  //! the processor's binding and SRP views of each input
  input  wire [ACMP_SINKS_C-1:0]     pp_cd_acmp_bound_w,
  input  wire [ACMP_SINKS_C*64-1:0]  pp_cd_acmp_bound_sid_w,
  input  wire [ACMP_SINKS_C*48-1:0]  pp_cd_acmp_bound_dmac_w,
  input  wire [ACMP_SINKS_C*12-1:0]  pp_cd_acmp_bound_vlan_w,
  input  wire [ACMP_SINKS_C*2-1:0]   pp_cd_srp_tk_reg_state_w,
  input  wire [ACMP_SINKS_C*32-1:0]  pp_cd_srp_acc_latency_w,
  input  wire [ACMP_SINKS_C-1:0]     pp_aecp_strm_started_w,
  //! the processor's declaring and SRP views of each output
  input  wire [ACMP_SRC_C-1:0]       pp_cd_acmp_declaring_w,
  input  wire [ACMP_SRC_C*64-1:0]    pp_cd_src_stream_id_w,
  input  wire [ACMP_SRC_C*2-1:0]     pp_cd_srp_lstn_reg_state_w,
  input  wire [ACMP_SRC_C*2-1:0]     pp_cd_srp_tk_decl_state_w,
  input  wire [ACMP_SRC_C*8-1:0]     pp_cd_srp_src_fail_code_w,
  input  wire [ACMP_SRC_C*64-1:0]    pp_cd_srp_src_fail_bridge_w,
  //! the SR class A priority and VLAN the processor publishes
  input  wire  [2:0]                 pp_cd_srp_class_a_prio_w,
  input  wire [11:0]                 pp_cd_srp_class_a_vid_w,
  //! each row's format as SET_STREAM_FORMAT stored it, and its valid bit
  input  wire [ACMP_SINKS_C*64-1:0]  pp_aecp_fmt_in_w,
  input  wire [ACMP_SINKS_C-1:0]     pp_aecp_fmt_in_v_w,
  input  wire [ACMP_SRC_C*64-1:0]    pp_aecp_fmt_out_w,
  input  wire [ACMP_SRC_C-1:0]       pp_aecp_fmt_out_v_w,
  //! the two audio maps the verdict reads: input store and capture map
  input  wire [ADP_DMAP_IN_KEYS_C*8-1:0] amap_in_store_r,
  input  wire [N_STREAMS*8*13-1:0]   cmap_flat_w,
  //! the map restore's run level, which holds the verdict
  input  wire                        amr_rs_run_w,
  //! each output's presentation offset, and the CRF output's as applied
  input  wire [16*32-1:0]            aecp_pres_offset,
  input  wire [31:0]                 pres_crf_rb_ns_w,
  //! the claimed MAAP block
  input  wire [47:0]                 maap_addr,
  input  wire                        maap_addr_valid,
  //! the gPTP values GET_AVB_INFO serves, and the link
  input  wire [63:0]                 cfg_adp_gptp_gm,
  input  wire [31:0]                 eff_gptp_pdelay_w,
  input  wire  [7:0]                 cfg_adp_gptp_domain,
  input  wire                        clkv_as_cap_w,
  input  wire                        eff_link_w,
  //! the selected owner's live path: head, count and entries
  input  wire [63:0]                 asp_live_head_w,
  input  wire  [3:0]                 asp_live_count_w,
  input  wire [7*64-1:0]             asp_live_path_w
);
  import KL_query_pkg::*;

  //! The CRF input is the row after the AAF inputs, so there are N_STREAMS rows or one more. N_STREAMS is the larger of
  //! the listener and talker counts: with fewer listeners than talkers the CRF input would accept no format.
  //! One format string each: $error takes every later argument as a value.
  if (ACMP_SINKS_C != N_STREAMS && ACMP_SINKS_C != N_STREAMS + 1) begin : gen_guard_sink_rows
    $error("KL_stream_query: ACMP_SINKS_C=%0d is neither N_STREAMS (%0d) nor N_STREAMS+1, so the CRF input is not the row after the AAF inputs.",
           ACMP_SINKS_C, N_STREAMS);
  end
  if (CRF_SNK_IDX_C != ((ACMP_SINKS_C > N_STREAMS) ? N_STREAMS : 0)) begin : gen_guard_crf_index
    $error("KL_stream_query: CRF_SNK_IDX_C=%0d is not the CRF input's row: it is N_STREAMS (%0d) when ACMP_SINKS_C (%0d) is above it, else 0.",
           CRF_SNK_IDX_C, N_STREAMS, ACMP_SINKS_C);
  end

  //! ---- what the processor does itself for a STREAM_INPUT (#508, #708, #790) ----
  //! It never asks for selector 5 (the bridge that failed) or 7 (probing and ACMP status). It puts in the failure code
  //! of selector 4 and the VLAN of selector 6. A sink counts as settled here once its binding has a stream_id, also if
  //! it is probing again; the processor then clears id, address, VLAN and their flags (Milan 5.4.2.10.1, Table 5.9).

  //! at least 1 bit wide, also with one stream
  localparam int GSI_SNK_W_C = (ACMP_SINKS_C > 1) ? $clog2(ACMP_SINKS_C) : 1;
  localparam int GSI_SRC_W_C = (ACMP_SRC_C  > 1) ? $clog2(ACMP_SRC_C)  : 1;
  wire [3:0]             gsi_ix_w  = pp_gsi_desc_index_w[3:0];
  wire [GSI_SNK_W_C-1:0] gsi_six_w = pp_gsi_desc_index_w[GSI_SNK_W_C-1:0];
  //! the copy of the request, the serve flags and the stored answer, as in KL_counter_query
  logic  [1:0] gsiq_kind_r;
  logic [15:0] gsiq_type_r, gsiq_index_r;
  logic  [3:0] gsiq_sel_r;
  logic  [7:0] gsiq_ord_r;
  logic        gsi_srv1_r, gsi_srv2_r;
  logic [63:0] gsi_data_r;
  logic [63:0] gsi_ans_raw_w;   //! driven by gsi_answer below
  //! Snapshots for GET_AVB_INFO and GET_AS_PATH. One response takes many requests; its values are captured at the first
  //! one, so a change in between cannot mix two states.
  logic        gsi_req_q_r;
  logic [63:0] asp_resp_head_r;
  logic [3:0]  asp_resp_count_r;
  logic [7*64-1:0] asp_resp_path_r;
  logic [63:0] gsi_gm_snap_r;
  logic [31:0] gsi_pdelay_snap_r;
  logic  [7:0] gsi_domain_snap_r;
  logic        gsi_link_snap_r, gsi_ascap_snap_r;
  logic  [2:0] gsi_prio_snap_r;
  logic [11:0] gsi_vid_snap_r;
  //! public: a bench publishes a new path between this capture and the rest of the response
  wire asp_resp_capture_w /* verilator public_flat_rd */ =
       pp_gsi_req_w && !gsi_req_q_r && (pp_gsi_kind_w == 2'd2)
       && (pp_gsi_sel_w == 4'd0);
  wire gsi_avb_capture_w = pp_gsi_req_w && !gsi_req_q_r
       && (pp_gsi_kind_w == 2'd1) && (pp_gsi_sel_w == 4'd0);
  //! public, for the same test: the publish has to be over before the first entry is asked for
  wire asp_resp_entry_w /* verilator public_flat_rd */ =
       pp_gsi_req_w && (pp_gsi_kind_w == 2'd2) && (pp_gsi_sel_w == 4'd8);
  wire gsi_sel_match_w = (gsiq_kind_r  == pp_gsi_kind_w)
                      && (gsiq_type_r  == pp_gsi_desc_type_w)
                      && (gsiq_index_r == pp_gsi_desc_index_w)
                      && (gsiq_sel_r   == pp_gsi_sel_w)
                      && (gsiq_ord_r   == pp_gsi_ord_w);
  always_ff @(posedge axis_clk or negedge axis_resetn) begin : gsi_answer_srv
    if (!axis_resetn) begin
      gsiq_kind_r <= 2'd0;  gsiq_type_r <= 16'd0; gsiq_index_r <= 16'd0;
      gsiq_sel_r  <= 4'd0;  gsiq_ord_r  <= 8'd0;
      gsi_srv1_r  <= 1'b0;  gsi_srv2_r  <= 1'b0;  gsi_data_r <= 64'd0;
      gsi_req_q_r <= 1'b0;
      asp_resp_head_r <= 64'd0;
      asp_resp_count_r <= 4'd0;
      asp_resp_path_r <= '0;
      gsi_gm_snap_r     <= 64'd0;
      gsi_pdelay_snap_r <= 32'd0;
      gsi_domain_snap_r <= 8'd0;
      gsi_link_snap_r   <= 1'b0;
      gsi_ascap_snap_r  <= 1'b0;
      gsi_prio_snap_r   <= 3'd0;
      gsi_vid_snap_r    <= 12'd0;
    end else begin
      gsi_req_q_r  <= pp_gsi_req_w;
      gsiq_kind_r  <= pp_gsi_kind_w;
      gsiq_type_r  <= pp_gsi_desc_type_w;
      gsiq_index_r <= pp_gsi_desc_index_w;
      gsiq_sel_r   <= pp_gsi_sel_w;
      gsiq_ord_r   <= pp_gsi_ord_w;
      gsi_srv1_r   <= pp_gsi_req_w && gsi_sel_match_w;
      gsi_srv2_r   <= pp_gsi_req_w && gsi_sel_match_w && gsi_srv1_r;
      gsi_data_r   <= gsi_ans_raw_w;
      if (asp_resp_capture_w) begin
        asp_resp_head_r  <= asp_live_head_w;
        asp_resp_count_r <= asp_live_count_w;
        asp_resp_path_r  <= asp_live_path_w;
      end
      if (gsi_avb_capture_w) begin
        gsi_gm_snap_r     <= cfg_adp_gptp_gm;
        gsi_pdelay_snap_r <= eff_gptp_pdelay_w;
        gsi_domain_snap_r <= cfg_adp_gptp_domain;
        gsi_link_snap_r   <= eff_link_w;
        gsi_ascap_snap_r  <= clkv_as_cap_w;
        gsi_prio_snap_r   <= pp_cd_srp_class_a_prio_w;
        gsi_vid_snap_r    <= pp_cd_srp_class_a_vid_w;
      end
    end
  end

  wire [GSI_SRC_W_C-1:0] gsi_oix_w = gsiq_index_r[GSI_SRC_W_C-1:0];
  wire        gsi_in_w   = (gsiq_type_r == DESC_STREAM_INPUT_C)
                           && (32'(gsiq_index_r) < ACMP_SINKS_C);
  wire        gsi_out_w  = (gsiq_type_r == DESC_STREAM_OUTPUT_C)
                           && (32'(gsiq_index_r) < ACMP_SRC_C);
  //! the CRF output, where the shape has one
  wire        gsi_crf_out_w = gsi_out_w && (32'(gsiq_index_r) == CRF_TUID_C);
  wire        gsi_bnd_w  = gsi_in_w && pp_cd_acmp_bound_w[gsi_six_w];
  wire [63:0] gsi_sid_w  = pp_cd_acmp_bound_sid_w[64*gsi_six_w +: 64];
  wire        gsi_setl_w = gsi_bnd_w && (gsi_sid_w != 64'd0);
  wire [1:0]  gsi_tkreg_w = pp_cd_srp_tk_reg_state_w[2*gsi_six_w +: 2];
  wire        gsi_tkfail_w = gsi_in_w && (gsi_tkreg_w == 2'd2);
  wire        gsi_reging_w = gsi_in_w && (gsi_tkreg_w != 2'd0);
  wire        gsi_decl_w  = gsi_out_w && pp_cd_acmp_declaring_w[gsi_oix_w];
  wire [1:0]  gsi_lreg_w  = pp_cd_srp_lstn_reg_state_w[2*gsi_oix_w +: 2];
  wire [1:0]  gsi_tkdcl_w = pp_cd_srp_tk_decl_state_w[2*gsi_oix_w +: 2];
  wire        gsi_oreging_w = gsi_decl_w && (gsi_lreg_w != 2'd0);
  wire        gsi_ofail_w   = gsi_out_w && (gsi_tkdcl_w == 2'd2);

  //! flags: Milan Tables 5.9 (input) and 5.11 (output); flags_ex: Tables 5.10 and 5.12
  logic [31:0] gsi_flags_w, gsi_flags_ex_w;
  always_comb begin : gsi_flag_law
    gsi_flags_w    = 32'd0;
    gsi_flags_ex_w = 32'd0;
    if (gsi_in_w) begin
      gsi_flags_w = {1'b1,                    // STREAM_FORMAT_VALID
                     gsi_setl_w,              // STREAM_ID_VALID
                     gsi_reging_w,            // MSRP_ACC_LAT_VALID
                     gsi_setl_w,              // STREAM_DEST_MAC_VALID
                     gsi_tkfail_w,            // MSRP_FAILURE_VALID
                     gsi_bnd_w,               // BOUND
                     gsi_setl_w,              // STREAM_VLAN_ID_VALID
                     18'd0,
                     gsi_tkfail_w,            // REGISTERING_FAILED
                     2'b0,
                     //! 1: bound and stopped, 0: bound and started (Table 5.9, bit 28)
                     gsi_bnd_w && !pp_aecp_strm_started_w[gsi_six_w],
                     gsi_bnd_w,               // SAVED_STATE (recommended)
                     gsi_bnd_w,               // FAST_CONNECT (= bound, T5.9)
                     1'b0};                   // CLASS_B
      gsi_flags_ex_w = {31'd0, gsi_reging_w}; // REGISTERING
    end else if (gsi_out_w) begin
      gsi_flags_w = {1'b1,                    // STREAM_FORMAT_VALID
                     gsi_decl_w,              // STREAM_ID_VALID
                     1'b1,                    // MSRP_ACC_LAT_VALID (always)
                     gsi_decl_w,              // STREAM_DEST_MAC_VALID
                     gsi_ofail_w,             // MSRP_FAILURE_VALID
                     1'b0,                    // BOUND (outputs: always 0)
                     gsi_decl_w,              // STREAM_VLAN_ID_VALID
                     18'd0,
                     gsi_decl_w && (gsi_lreg_w == 2'd1),  // REGISTERING_FAILED
                     6'd0};
      gsi_flags_ex_w = {31'd0, gsi_oreging_w};
    end
  end : gsi_flag_law

  //! an output's address, base plus index as KL_pp_maap_shim gives it, and its current id (1722.1-2021 7.4.16.2):
  //! a conflict on an ID that has been declared schedules a move at the next grant
  wire [47:0] gsi_odmac_w = maap_addr + 48'(gsi_ix_w);
  wire [63:0] gsi_osid_w  = pp_cd_src_stream_id_w[64*gsi_oix_w +: 64];

  //! ---- the verdict on a SET_STREAM_FORMAT (Milan 5.4.2.7) ----
  //! Bit 0: this build can serve the format. Bit 1: every channel that a mapping of the stream uses still exists in it.
  //! The processor refuses the command unless both are 1.
  //!   AAF input   its declared format, with 1, 2, 4, 6 or 8 channels
  //!   AAF output  exactly its declared format, because the framer sends nothing else
  //!   CRF         exactly its CRF format
  //! channels_per_frame is at [31:22]. The ut bit, [52], must be clear: a command names one format, not a family.
  localparam logic [63:0] SFMT_VAR_MASK_C = (64'h3FF << 22) | (64'h1 << 52);
  wire [63:0] sfv_prop_w  = pp_gsi_prop_fmt_w;
  wire [9:0]  sfv_ch_w    = sfv_prop_w[31:22];
  //! the declared format of the row that is asked for; zero for a row that does not exist
  logic [63:0] sfv_decl_in_w, sfv_decl_out_w;
  always_comb begin : sfv_decl_rows
    sfv_decl_in_w  = 64'd0;
    sfv_decl_out_w = 64'd0;
    for (int r = 0; r < ADP_STRIN_NFMT_C; r++)
      if (gsiq_index_r == 16'(r)) sfv_decl_in_w = ADP_STRIN_FMT_C[r];
    for (int r = 0; r < ADP_STROUT_NFMT_C; r++)
      if (gsiq_index_r == 16'(r)) sfv_decl_out_w = ADP_STROUT_FMT_C[r];
  end
  wire [63:0] sfv_decl_w = gsi_in_w ? sfv_decl_in_w
                         : gsi_out_w ? sfv_decl_out_w : 64'd0;
  wire sfv_base_ok_w = ((sfv_prop_w & ~SFMT_VAR_MASK_C)
                        == (sfv_decl_w & ~SFMT_VAR_MASK_C))
                       && !sfv_prop_w[52];
  wire sfv_fam_ch_w  = (sfv_ch_w == 10'd1) || (sfv_ch_w == 10'd2)
                    || (sfv_ch_w == 10'd4) || (sfv_ch_w == 10'd6)
                    || (sfv_ch_w == 10'd8);
  wire sfv_crf_row_w = (gsi_in_w  && (32'(gsiq_index_r) == CRF_SNK_IDX_C)
                        && (ACMP_SINKS_C > N_STREAMS))
                    || (gsi_out_w && (32'(gsiq_index_r) == CRF_TUID_C));
  wire sfv_supported_w =
      sfv_crf_row_w ? (sfv_prop_w == (gsi_out_w ? ADP_CRF_OUT_FMT_C
                                                : ADP_CRF_FMT_C))
    : gsi_in_w      ? (sfv_base_ok_w && sfv_fam_ch_w)
    : gsi_out_w     ? (sfv_base_ok_w
                       && (sfv_ch_w == sfv_decl_w[31:22]))
                    : 1'b0;
  //! channels that the mappings of each input and output need; driven below, declared before their first reader (#193)
  logic [3:0] sfv_need_in_r [N_STREAMS];
  logic [ACMP_SRC_C*4-1:0] sfv_need_out_w;
  //! a CRF row has no audio mappings, so it needs no channel
  wire [3:0] sfv_need_w = sfv_crf_row_w ? 4'd0
                        : gsi_in_w  ? sfv_need_in_r[gsi_six_w]
                        : gsi_out_w ? sfv_need_out_w[4*gsi_oix_w +: 4]
                                    : 4'd0;
  wire sfv_survives_w = 32'(sfv_need_w) <= 32'(sfv_ch_w);
  wire [63:0] sfv_verdict_w = {62'd0, sfv_survives_w, sfv_supported_w};

  //! Inputs. The map is kept by cluster, so a scan looks at one key in a clock and keeps the highest channel of each
  //! stream. The result is published after each pass, so a change of the map is in it after two passes at the latest.
  //! An entry is {enable, source, stream[2:0], channel[2:0]}.
  localparam int SFV_KEYS_C = ADP_DMAP_IN_KEYS_C;
  localparam int SFV_KW_C = (SFV_KEYS_C <= 2) ? 1 : $clog2(SFV_KEYS_C);
  logic [SFV_KW_C-1:0] sfv_cur_r;
  logic [3:0] sfv_acc_r     [N_STREAMS];
  logic [3:0] sfv_nxt_w     [N_STREAMS];
  wire  [7:0] sfv_ent_w = amap_in_store_r[32'(sfv_cur_r)*8 +: 8];
  wire  [3:0] sfv_ent_need_w = {1'b0, sfv_ent_w[2:0]} + 4'd1;
  always_comb begin : sfv_in_next
    for (int s = 0; s < N_STREAMS; s++) begin
      sfv_nxt_w[s] = sfv_acc_r[s];
      if (sfv_ent_w[7] && !sfv_ent_w[6] && (32'(sfv_ent_w[5:3]) == s)
          && (sfv_ent_need_w > sfv_acc_r[s]))
        sfv_nxt_w[s] = sfv_ent_need_w;
    end
  end
  always_ff @(posedge axis_clk or negedge axis_resetn) begin : sfv_in_sweep
    if (!axis_resetn) begin
      sfv_cur_r <= '0;
      for (int s = 0; s < N_STREAMS; s++) begin
        sfv_acc_r[s]     <= 4'd0;
        sfv_need_in_r[s] <= 4'd0;
      end
    end else if (32'(sfv_cur_r) == SFV_KEYS_C - 1) begin
      sfv_cur_r <= '0;
      for (int s = 0; s < N_STREAMS; s++) begin
        sfv_need_in_r[s] <= sfv_nxt_w[s];
        sfv_acc_r[s]     <= 4'd0;
      end
    end else begin
      sfv_cur_r <= sfv_cur_r + SFV_KW_C'(1);
      for (int s = 0; s < N_STREAMS; s++)
        sfv_acc_r[s] <= sfv_nxt_w[s];
    end
  end
  //! Outputs. The map is kept by stream and channel, so the highest enabled channel is read directly. A CRF row has 0.
  always_comb begin : sfv_out_need
    sfv_need_out_w = '0;
    for (int s = 0; s < N_STREAMS; s++)
      for (int c = 0; c < 8; c++)
        if (cmap_flat_w[(s*8 + c)*13 + 12])
          sfv_need_out_w[4*s +: 4] = 4'(c + 1);
  end

  //! ---- GET_AS_PATH (Milan 5.4.2.24) ----
  //! Entry 0 is the head of the path as it was received (802.1AS-2011 10.3.10.2.1 d)) or this clock itself, never the
  //! grandmaster's identity put in its place.
  wire [3:0] asp_served_count_w = asp_resp_count_r;
  logic [63:0] asp_served_entry_w;
  always_comb begin : asp_entry_pick
    asp_served_entry_w = 64'd0;
    if (32'(gsiq_ord_r) < 32'(asp_served_count_w)) begin
      if (gsiq_ord_r == 8'd0) asp_served_entry_w = asp_resp_head_r;
      else
        for (int unsigned k = 1; k < ASP_SLOTS_C + 1; k++)
          if (32'(gsiq_ord_r) == k)
            asp_served_entry_w = asp_resp_path_r[64*(k-1) +: 64];
    end
  end : asp_entry_pick

  always_comb begin : gsi_answer
    gsi_ans_raw_w = 64'd0;
    unique case (gsiq_kind_r)
      2'd0: begin                            // ---- GET_STREAM_INFO ----
        unique case (gsiq_sel_r)
          4'd0: gsi_ans_raw_w = {32'd0, gsi_flags_w};
          //! the stored format if there is one, else the declared one; a CRF row has only the declared one
          4'd1: gsi_ans_raw_w =
                    gsi_in_w
                      ? (sfv_crf_row_w ? ADP_CRF_FMT_C
                         : pp_aecp_fmt_in_v_w[gsi_six_w]
                           ? pp_aecp_fmt_in_w[64*gsi_six_w +: 64]
                           : sfv_decl_in_w)
                  : gsi_out_w
                      ? (sfv_crf_row_w ? ADP_CRF_OUT_FMT_C
                         : pp_aecp_fmt_out_v_w[gsi_oix_w]
                           ? pp_aecp_fmt_out_w[64*gsi_oix_w +: 64]
                           : sfv_decl_out_w)
                      : 64'd0;
          4'd2: gsi_ans_raw_w = gsi_in_w  ? gsi_sid_w
                              : gsi_decl_w ? gsi_osid_w : 64'd0;
          //! an output's latency is the offset its framer adds now (Milan 5.4.2.10.2). CRF reports the rounded offset,
          //! capped at 0xFFFFFFFF (#632)
          4'd3: gsi_ans_raw_w = gsi_in_w
                              ? {32'd0, gsi_reging_w
                                 ? pp_cd_srp_acc_latency_w[32*gsi_six_w +: 32]
                                 : 32'd0}
                              : {32'd0, !gsi_out_w ? 32'd0
                                        : gsi_crf_out_w ? pres_crf_rb_ns_w
                                        : aecp_pres_offset[32*gsi_oix_w +: 32]};
          //! [15:8] of an input: the processor puts the failure code in
          4'd4: gsi_ans_raw_w = gsi_setl_w
                              ? {pp_cd_acmp_bound_dmac_w[48*gsi_six_w +: 48],
                                 16'd0}
                              : gsi_decl_w
                              ? {(maap_addr_valid ? gsi_odmac_w : 48'd0),
                                 gsi_ofail_w
                                 ? pp_cd_srp_src_fail_code_w[8*gsi_oix_w +: 8]
                                 : 8'd0, 8'd0}
                              : 64'd0;
          //! an output's own failure; never asked for an input
          4'd5: gsi_ans_raw_w = gsi_ofail_w
                              ? pp_cd_srp_src_fail_bridge_w[64*gsi_oix_w +: 64]
                              : 64'd0;
          //! [63:48] of an input: the processor puts the VLAN in, all 16 bits as received
          4'd6: gsi_ans_raw_w = {gsi_setl_w
                                 ? {4'd0, pp_cd_acmp_bound_vlan_w[12*gsi_six_w +: 12]}
                                 : gsi_decl_w
                                 ? {4'd0, pp_cd_srp_class_a_vid_w}
                                 : 16'd0,
                                 16'd0, gsi_flags_ex_w};
          //! SET_STREAM_FORMAT's verdict on the proposed format (issue #67)
          4'd15: gsi_ans_raw_w = sfv_verdict_w;
          //! selector 7 too: never asked for an input, zero for an output
          default: gsi_ans_raw_w = 64'd0;
        endcase
      end
      2'd1: begin                            // ---- GET_AVB_INFO ----
        unique case (gsiq_sel_r)
          4'd0: gsi_ans_raw_w = gsi_gm_snap_r;
          4'd1: gsi_ans_raw_w = {gsi_pdelay_snap_r,
                                 gsi_domain_snap_r,
                                 {3'd0, 1'b1, !gsi_link_snap_r, 1'b1, 1'b1,
                                  gsi_ascap_snap_r},
                                 16'd1};     // one msrp mapping: class A
          4'd8: gsi_ans_raw_w = (gsiq_ord_r == 8'd0)
                              ? {32'd0, 8'd6,       // SRclassID A
                                 {5'd0, gsi_prio_snap_r},
                                 {4'd0, gsi_vid_snap_r}}
                              : 64'd0;
          default: gsi_ans_raw_w = 64'd0;
        endcase
      end
      default: begin                         // ---- GET_AS_PATH ----
        unique case (gsiq_sel_r)
          4'd0: gsi_ans_raw_w = {60'd0, asp_served_count_w};
          4'd8: gsi_ans_raw_w = asp_served_entry_w;
          default: gsi_ans_raw_w = 64'd0;
        endcase
      end
    endcase
  end : gsi_answer
  assign pp_gsi_data_w = gsi_data_r;
  //! The live request is compared too, for the reason in KL_counter_query. amr_rs_run_w holds the verdict while the maps
  //! are restored (#637). Release does not wait for a fresh scan, so the first verdict after it can use the channels of
  //! the map before (#1208). Run and not hold: the processor's own restore needs this verdict before run rises, and
  //! waiting on hold would stall it.
  assign pp_gsi_wait_w = pp_gsi_req_w
                         && (!(gsi_srv2_r && gsi_sel_match_w)
                             || (amr_rs_run_w && (pp_gsi_kind_w == 2'd0)
                                 && (pp_gsi_sel_w == 4'd15)));
endmodule
`default_nettype wire
