`default_nettype none
// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// tb_stream_query: the harness top around KL_stream_query. Verilator sets
// only scalar parameters from its command line, and the module takes each
// direction's declared formats as an array, so this wrapper builds them. Row
// r's format is its direction's base with octet [47:40] XOR r, so no two rows
// share a base, and channels_per_frame ([31:22]) is the r-th member of
// {1, 2, 4, 6, 8} for an input, the (r+2)-th for an output. The two directions
// of one index therefore differ in base and in channels, as a shape's listeners
// and talkers may: an answer from the wrong array shows. sim_main.cpp's
// input_format() and output_format() state the same rule on their own. Every
// port is the module's, under its name, connected by .*.
module tb_stream_query #(
  parameter int          N_STREAMS          = 8,
  parameter int          ACMP_SRC_C         = 9,
  parameter int          ACMP_SINKS_C       = 9,
  parameter int          CRF_SNK_IDX_C      = 8,
  parameter int          CRF_TUID_C         = 8,
  parameter int          ADP_DMAP_IN_KEYS_C = 8,
  parameter int          NFMT_IN_P          = 8,
  parameter int          NFMT_OUT_P         = 8,
  parameter logic [63:0] FMT_IN_BASE_P      = 64'h0205022002006000,
  parameter logic [63:0] FMT_OUT_BASE_P     = 64'h0205021802006000,
  parameter logic [63:0] CRF_FMT_P          = 64'h041060010000BB80,
  parameter logic [63:0] CRF_OUT_FMT_P      = 64'h041060010000BB81
) (
  input  wire                        axis_clk,
  input  wire                        axis_resetn,
  input  wire                        pp_gsi_req_w,
  input  wire  [1:0]                 pp_gsi_kind_w,
  input  wire [15:0]                 pp_gsi_desc_type_w,
  input  wire [15:0]                 pp_gsi_desc_index_w,
  input  wire  [3:0]                 pp_gsi_sel_w,
  input  wire  [7:0]                 pp_gsi_ord_w,
  input  wire [63:0]                 pp_gsi_prop_fmt_w,
  output wire [63:0]                 pp_gsi_data_w,
  output wire                        pp_gsi_wait_w,
  input  wire [ACMP_SINKS_C-1:0]     pp_cd_acmp_bound_w,
  input  wire [ACMP_SINKS_C*64-1:0]  pp_cd_acmp_bound_sid_w,
  input  wire [ACMP_SINKS_C*48-1:0]  pp_cd_acmp_bound_dmac_w,
  input  wire [ACMP_SINKS_C*12-1:0]  pp_cd_acmp_bound_vlan_w,
  input  wire [ACMP_SINKS_C*2-1:0]   pp_cd_srp_tk_reg_state_w,
  input  wire [ACMP_SINKS_C*32-1:0]  pp_cd_srp_acc_latency_w,
  input  wire [ACMP_SINKS_C-1:0]     pp_aecp_strm_started_w,
  input  wire [ACMP_SRC_C-1:0]       pp_cd_acmp_declaring_w,
  input  wire [ACMP_SRC_C*64-1:0]    pp_cd_src_stream_id_w,
  input  wire [ACMP_SRC_C*2-1:0]     pp_cd_srp_lstn_reg_state_w,
  input  wire [ACMP_SRC_C*2-1:0]     pp_cd_srp_tk_decl_state_w,
  input  wire [ACMP_SRC_C*8-1:0]     pp_cd_srp_src_fail_code_w,
  input  wire [ACMP_SRC_C*64-1:0]    pp_cd_srp_src_fail_bridge_w,
  input  wire  [2:0]                 pp_cd_srp_class_a_prio_w,
  input  wire [11:0]                 pp_cd_srp_class_a_vid_w,
  input  wire [ACMP_SINKS_C*64-1:0]  pp_aecp_fmt_in_w,
  input  wire [ACMP_SINKS_C-1:0]     pp_aecp_fmt_in_v_w,
  input  wire [ACMP_SRC_C*64-1:0]    pp_aecp_fmt_out_w,
  input  wire [ACMP_SRC_C-1:0]       pp_aecp_fmt_out_v_w,
  input  wire [ADP_DMAP_IN_KEYS_C*8-1:0] amap_in_store_r,
  input  wire [N_STREAMS*8*13-1:0]   cmap_flat_w,
  input  wire                        amr_rs_run_w,
  input  wire [16*32-1:0]            aecp_pres_offset,
  input  wire [31:0]                 pres_crf_rb_ns_w,
  input  wire [47:0]                 maap_addr,
  input  wire                        maap_addr_valid,
  input  wire [63:0]                 cfg_adp_gptp_gm,
  input  wire [31:0]                 eff_gptp_pdelay_w,
  input  wire  [7:0]                 cfg_adp_gptp_domain,
  input  wire                        clkv_as_cap_w,
  input  wire                        eff_link_w,
  input  wire [63:0]                 asp_live_head_w,
  input  wire  [3:0]                 asp_live_count_w,
  input  wire [7*64-1:0]             asp_live_path_w
);
  typedef logic [63:0] fmts_in_t [0:NFMT_IN_P-1];
  typedef logic [63:0] fmts_out_t [0:NFMT_OUT_P-1];

  //! row r's format on a direction's base: its own octet, and the family's
  //! member-th channel count
  function automatic logic [63:0] declared(logic [63:0] base, int r, int member);
    logic [9:0] channels;
    case (member % 5)
      0: channels = 10'd1;
      1: channels = 10'd2;
      2: channels = 10'd4;
      3: channels = 10'd6;
      default: channels = 10'd8;
    endcase
    declared = base ^ (64'(r & 8'hFF) << 40);
    declared[31:22] = channels;
  endfunction

  function automatic fmts_in_t in_formats();
    for (int r = 0; r < NFMT_IN_P; r++) in_formats[r] = declared(FMT_IN_BASE_P, r, r);
  endfunction

  function automatic fmts_out_t out_formats();
    for (int r = 0; r < NFMT_OUT_P; r++) out_formats[r] = declared(FMT_OUT_BASE_P, r, r + 2);
  endfunction

  localparam fmts_in_t  FMT_IN_C  = in_formats();
  localparam fmts_out_t FMT_OUT_C = out_formats();

  KL_stream_query #(
      .N_STREAMS          (N_STREAMS),
      .ACMP_SRC_C         (ACMP_SRC_C),
      .ACMP_SINKS_C       (ACMP_SINKS_C),
      .CRF_SNK_IDX_C      (CRF_SNK_IDX_C),
      .CRF_TUID_C         (CRF_TUID_C),
      .ASP_SLOTS_C        (7),
      .ADP_DMAP_IN_KEYS_C (ADP_DMAP_IN_KEYS_C),
      .ADP_STRIN_NFMT_C   (NFMT_IN_P),
      .ADP_STROUT_NFMT_C  (NFMT_OUT_P),
      .ADP_STRIN_FMT_C    (FMT_IN_C),
      .ADP_STROUT_FMT_C   (FMT_OUT_C),
      .ADP_CRF_FMT_C      (CRF_FMT_P),
      .ADP_CRF_OUT_FMT_C  (CRF_OUT_FMT_P)
    ) u_stream_query (.*);
endmodule
`default_nettype wire
