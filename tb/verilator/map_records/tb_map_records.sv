`default_nettype none
// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// tb_map_records: the harness top around KL_map_records. Verilator sets only
// scalar parameters from its command line, and the module takes each port's
// geometry as arrays, so this wrapper builds them. Input port p holds
// IN_CL_P - p * IN_STEP_P clusters and its base is the clusters of the ports
// before it; output port p holds OUT_CL_P + p * OUT_STEP_P. Bit p of a mask
// is set when that port's mappings are dynamic. shape.hpp states the same
// geometry on its own. Every port is the module's, under its name, connected
// by .*. The deadlines' defaults are milan_datapath's.
module tb_map_records #(
  parameter int AMR_NI_C         = 8,
  parameter int AMR_NO_C         = 8,
  parameter int AMR_NR_C         = AMR_NI_C + AMR_NO_C,
  parameter int AMAP_IN_KEYS_C   = 8,
  parameter int N_STREAMS        = 8,
  parameter int AMAP_OUT_KEYS_C  = N_STREAMS * 8,
  parameter int ADP_TALKER_SRC_C = 9,
  parameter int IN_MASK_P        = 255,
  parameter int OUT_MASK_P       = 255,
  parameter int IN_CL_P          = 1,
  parameter int IN_STEP_P        = 0,
  parameter int OUT_CL_P         = 9,
  parameter int OUT_STEP_P       = 0,
  parameter int AMR_RS_TMO_MS_P  = 20,
  parameter int AMR_RS_AGG_MS_P  = 1000,
  parameter int AMR_MEM_TMO_MS_P = 1000
) (
  input  wire                           axis_clk,
  input  wire                           axis_resetn,
  input  wire                           amr_tick_r,
  input  wire                           pp_restore_go_w,
  input  wire                           pp_restore_done_w,
  input  wire                           pp_restore_closed_w,
  input  wire                           pp_restore_rb_w,
  input  wire  [2:0]                    pp_rs_cause_w,
  input  wire [AMAP_IN_KEYS_C*8-1:0]    amap_in_store_r,
  input  wire [AMAP_OUT_KEYS_C-1:0]     amap_out_owner_v_r,
  input  wire [AMAP_OUT_KEYS_C*16-1:0]  amap_out_owner_r,
  input  wire [AMAP_OUT_KEYS_C*16-1:0]  amap_out_cluster_r,
  input  wire [AMAP_IN_KEYS_C*8-1:0]    amap_in_boot_w,
  input  wire [AMAP_OUT_KEYS_C-1:0]     amap_out_boot_w,
  input  wire                           amap_sweep_busy_w,
  input  wire                           amap_edit_live_wr_p,
  input  wire [15:0]                    amap_edit_type_r,
  input  wire [15:0]                    amap_edit_index_r,
  input  wire                           amap_edit_txn_active_r,
  input  wire                           pp_amap_edit_req_w,
  input  wire  [0:0]                    pp_amap_edit_data_w,
  output wire                           amr_own_r,
  output wire                           amr_ed_req_r,
  output wire [2:0]                     amr_ed_phase_r,
  output wire                           amr_ed_remove_r,
  output wire [15:0]                    amr_ed_type_r,
  output wire [15:0]                    amr_ed_index_r,
  output wire [15:0]                    amr_ed_count_r,
  output wire [7:0]                     amr_ed_rec_r,
  output wire [63:0]                    amr_ed_record_r,
  output wire                           amr_rs_hold_r,
  output wire                           amr_rs_run_w,
  output wire                           amr_rb_r,
  output wire                           amr_rs_fail_r,
  output wire                           amr_rs_valid_r,
  output wire                           amr_req_r,
  output wire                           amr_we_r,
  output wire                           amr_abort_r,
  output wire [7:0]                     amr_rid_w,
  output wire [15:0]                    amr_plen_w,
  output wire                           amr_wvalid_w,
  output wire [7:0]                     amr_fbyte_w,
  output wire                           amr_rready_w,
  input  wire                           mrec_gnt_w,
  input  wire                           mrec_wready_w,
  input  wire                           mrec_rvalid_w,
  input  wire  [7:0]                    mrec_rdata_w,
  input  wire                           mrec_done_w,
  input  wire                           mrec_err_w,
  output wire [AMR_NR_C-1:0]            amr_dirty_r,
  output wire                           amr_alarm_r
);
  typedef logic [6:0] in_ports_t [0:AMR_NI_C-1];
  typedef logic [6:0] out_ports_t [0:AMR_NO_C-1];

  function automatic in_ports_t in_clusters();
    for (int p = 0; p < AMR_NI_C; p++) in_clusters[p] = 7'(IN_CL_P - p * IN_STEP_P);
  endfunction

  function automatic in_ports_t in_bases();
    int base;
    base = 0;
    for (int p = 0; p < AMR_NI_C; p++) begin
      in_bases[p] = 7'(base);
      base += IN_CL_P - p * IN_STEP_P;
    end
  endfunction

  function automatic out_ports_t out_clusters();
    for (int p = 0; p < AMR_NO_C; p++) out_clusters[p] = 7'(OUT_CL_P + p * OUT_STEP_P);
  endfunction

  localparam in_ports_t  IN_BASE_C = in_bases();
  localparam in_ports_t  IN_CLS_C  = in_clusters();
  localparam out_ports_t OUT_CLS_C = out_clusters();

  KL_map_records #(
      .AMR_NI_C               (AMR_NI_C),
      .AMR_NO_C               (AMR_NO_C),
      .AMR_NR_C               (AMR_NR_C),
      .AMAP_IN_KEYS_C         (AMAP_IN_KEYS_C),
      .AMAP_OUT_KEYS_C        (AMAP_OUT_KEYS_C),
      .N_STREAMS              (N_STREAMS),
      .ADP_TALKER_SRC_C       (ADP_TALKER_SRC_C),
      .DESC_STREAM_PORT_IN_C  (16'h000E),
      .DESC_STREAM_PORT_OUT_C (16'h000F),
      .ADP_DMAP_IN_MASK_C     (64'(IN_MASK_P)),
      .ADP_DMAP_OUT_MASK_C    (64'(OUT_MASK_P)),
      .ADP_DMAP_IN_PBASE_C    (IN_BASE_C),
      .ADP_DMAP_IN_PCLS_C     (IN_CLS_C),
      .ADP_DMAP_OUT_PCLS_C    (OUT_CLS_C),
      .AMR_RS_TMO_MS_P        (AMR_RS_TMO_MS_P),
      .AMR_RS_AGG_MS_P        (AMR_RS_AGG_MS_P),
      .AMR_MEM_TMO_MS_P       (AMR_MEM_TMO_MS_P)
    ) u_map_records (.*);
endmodule
`default_nettype wire
