`default_nettype none
// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// tb_map_query: the harness top around KL_map_query. Verilator sets only
// scalar parameters from its command line, and the module takes each port's
// geometry as arrays, so this wrapper builds them. Input port p holds
// IN_CL_P - p * IN_STEP_P clusters, its base is the clusters of the ports
// before it, and it has one map per started page of ADP_DMAP_IN_PAGE_C
// clusters. Output port p holds OUT_CL_P + p * OUT_STEP_P clusters. Bit p of
// a mask is set when that port's mappings are dynamic. sim_main.cpp states
// the same geometry on its own (in_base() and its neighbours). Every port is
// the module's, under its name, connected by .*.
module tb_map_query #(
  parameter int AMAP_IN_PORTS_C    = 8,
  parameter int AMAP_IN_KEYS_C     = 8,
  parameter int AMAP_OUT_PORTS_C   = 8,
  parameter int AMAP_OUT_KEYS_C    = 64,
  parameter int ADP_DMAP_IN_PAGE_C = 1,
  parameter int IN_MASK_P          = 255,
  parameter int OUT_MASK_P         = 255,
  parameter int IN_CL_P            = 1,
  parameter int IN_STEP_P          = 0,
  parameter int OUT_CL_P           = 9,
  parameter int OUT_STEP_P         = 0,
  parameter int KEY_W_SHORT_P      = 0   // bits left off the key width: a refused shape alone sets it
) (
  input  wire                           axis_clk,
  input  wire                           axis_resetn,
  input  wire                           pp_amap_req_w,
  input  wire [15:0]                    pp_amap_desc_type_w,
  input  wire [15:0]                    pp_amap_desc_index_w,
  input  wire [15:0]                    pp_amap_map_index_w,
  input  wire  [1:0]                    pp_amap_sel_w,
  input  wire  [7:0]                    pp_amap_rec_w,
  output wire [63:0]                    pp_amap_data_w,
  output wire                           pp_amap_wait_w,
  input  wire [AMAP_IN_KEYS_C*8-1:0]    amap_in_store_r,
  input  wire [AMAP_OUT_KEYS_C*13-1:0]  cmap_flat_w,
  input  wire [AMAP_OUT_KEYS_C-1:0]     amap_out_owner_v_r,
  input  wire [AMAP_OUT_KEYS_C*16-1:0]  amap_out_owner_r,
  input  wire [AMAP_OUT_KEYS_C*16-1:0]  amap_out_cluster_r,
  input  wire                           amr_rs_hold_r
);
  typedef logic [6:0] in_ports_t [0:AMAP_IN_PORTS_C-1];
  typedef logic [6:0] out_ports_t [0:AMAP_OUT_PORTS_C-1];

  function automatic in_ports_t in_clusters();
    for (int p = 0; p < AMAP_IN_PORTS_C; p++) in_clusters[p] = 7'(IN_CL_P - p * IN_STEP_P);
  endfunction

  function automatic in_ports_t in_bases();
    int base;
    base = 0;
    for (int p = 0; p < AMAP_IN_PORTS_C; p++) begin
      in_bases[p] = 7'(base);
      base += IN_CL_P - p * IN_STEP_P;
    end
  endfunction

  function automatic in_ports_t in_maps();
    for (int p = 0; p < AMAP_IN_PORTS_C; p++)
      in_maps[p] = 7'((IN_CL_P - p * IN_STEP_P + ADP_DMAP_IN_PAGE_C - 1) / ADP_DMAP_IN_PAGE_C);
  endfunction

  function automatic out_ports_t out_clusters();
    for (int p = 0; p < AMAP_OUT_PORTS_C; p++) out_clusters[p] = 7'(OUT_CL_P + p * OUT_STEP_P);
  endfunction

  localparam in_ports_t  IN_BASE_C = in_bases();
  localparam in_ports_t  IN_CLS_C  = in_clusters();
  localparam in_ports_t  IN_MAPS_C = in_maps();
  localparam out_ports_t OUT_CLS_C = out_clusters();

  KL_map_query #(
      .AMAP_IN_PORTS_C        (AMAP_IN_PORTS_C),
      .AMAP_IN_KEYS_C         (AMAP_IN_KEYS_C),
      .AMAP_OUT_PORTS_C       (AMAP_OUT_PORTS_C),
      .AMAP_OUT_KEYS_C        (AMAP_OUT_KEYS_C),
      .AMAP_OUT_KEY_W_C       ($clog2(AMAP_OUT_KEYS_C) - KEY_W_SHORT_P),
      .DESC_STREAM_PORT_IN_C  (16'h000E),
      .DESC_STREAM_PORT_OUT_C (16'h000F),
      .ADP_DMAP_IN_PAGE_C     (ADP_DMAP_IN_PAGE_C),
      .ADP_DMAP_IN_MASK_C     (64'(IN_MASK_P)),
      .ADP_DMAP_OUT_MASK_C    (64'(OUT_MASK_P)),
      .ADP_DMAP_IN_PBASE_C    (IN_BASE_C),
      .ADP_DMAP_IN_PCLS_C     (IN_CLS_C),
      .ADP_DMAP_IN_PNMAPS_C   (IN_MAPS_C),
      .ADP_DMAP_OUT_PCLS_C    (OUT_CLS_C)
    ) u_map_query (.*);
endmodule
`default_nettype wire
