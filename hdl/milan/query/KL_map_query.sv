`default_nettype none
// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_map_query: answers the processor's GET_AUDIO_MAP reads, one 64-bit word at a time.
//
// The processor gives a STREAM_PORT {type, index}, a page (map_index), a selector and, for a mapping, its ordinal in
// the page. Selector 0 is the port's number of pages, 1 that number and the page's number of mappings, 2 one mapping.
// milan_datapath keeps the maps. This module walks one, a slot in a clock, counts the mappings and keeps the one asked
// for. A port or page that does not exist is empty.
//
// Timing: a new request is answered on clock S + 4. S is AMAP_OUT_KEYS_C for a dynamic output port and AMAP_PAGE_C
// otherwise.
// pp_amap_wait_w is high until then, and while a restore holds the maps.
// The ports have the names of milan_datapath's nets. How it works: doc/KL_map_query.md.
module KL_map_query #(
  parameter int          AMAP_IN_PORTS_C,
  parameter int          AMAP_IN_KEYS_C,
  parameter int          AMAP_OUT_PORTS_C,
  parameter int          AMAP_OUT_KEYS_C,
  parameter int          AMAP_OUT_KEY_W_C,
  parameter logic [15:0] DESC_STREAM_PORT_IN_C,
  parameter logic [15:0] DESC_STREAM_PORT_OUT_C,
  parameter int          ADP_DMAP_IN_PAGE_C,
  parameter logic [63:0] ADP_DMAP_IN_MASK_C,
  parameter logic [63:0] ADP_DMAP_OUT_MASK_C,
  parameter logic  [6:0] ADP_DMAP_IN_PBASE_C [0:AMAP_IN_PORTS_C-1],
  parameter logic  [6:0] ADP_DMAP_IN_PCLS_C [0:AMAP_IN_PORTS_C-1],
  parameter logic  [6:0] ADP_DMAP_IN_PNMAPS_C [0:AMAP_IN_PORTS_C-1],
  parameter logic  [6:0] ADP_DMAP_OUT_PCLS_C [0:AMAP_OUT_PORTS_C-1]
) (
  //! the datapath's stream clock and its active-low reset
  input  wire                           axis_clk,
  input  wire                           axis_resetn,
  //! the processor's GET_AUDIO_MAP read face: the request, then the answer
  input  wire                           pp_amap_req_w,
  input  wire [15:0]                    pp_amap_desc_type_w,
  input  wire [15:0]                    pp_amap_desc_index_w,
  input  wire [15:0]                    pp_amap_map_index_w,
  input  wire  [1:0]                    pp_amap_sel_w,
  input  wire  [7:0]                    pp_amap_rec_w,
  output wire [63:0]                    pp_amap_data_w,
  output wire                           pp_amap_wait_w,
  //! the input map: one {en, src, stream, channel} byte per cluster key
  input  wire [AMAP_IN_KEYS_C*8-1:0]    amap_in_store_r,
  //! the port and cluster that own each capture entry, and its valid bit
  input  wire [AMAP_OUT_KEYS_C-1:0]     amap_out_owner_v_r,
  input  wire [AMAP_OUT_KEYS_C*16-1:0]  amap_out_owner_r,
  input  wire [AMAP_OUT_KEYS_C*16-1:0]  amap_out_cluster_r,
  //! the map restore holds the maps, and so every answer
  input  wire                           amr_rs_hold_r
);
  //! AMAP_OUT_KEYS_C also sizes the walk's cursors. The guard limits the input page to the output key count so its last
  //! slot always fits. With too narrow a key an output port would read another key's owner.
  if (ADP_DMAP_IN_PAGE_C > AMAP_OUT_KEYS_C) begin : gen_guard_page_walk
    $error("KL_map_query: ADP_DMAP_IN_PAGE_C=%0d is longer than AMAP_OUT_KEYS_C (%0d), which sizes the walk's cursors: the walk of an input page would not end.",
           ADP_DMAP_IN_PAGE_C, AMAP_OUT_KEYS_C);
  end
  //! Yosys, after sv2v, first reads this file with every parameter 0: a module
  //! without keys is one that no instance has sized yet, and it passes.
  if (AMAP_OUT_KEYS_C > 0
      && (AMAP_OUT_KEY_W_C < 1 || (AMAP_OUT_KEYS_C - 1) >> AMAP_OUT_KEY_W_C != 0)) begin : gen_guard_key_width
    $error("KL_map_query: AMAP_OUT_KEY_W_C=%0d bits cannot name each of the %0d capture keys, so an output port would read another key's owner.",
           AMAP_OUT_KEY_W_C, AMAP_OUT_KEYS_C);
  end

  localparam int AMAP_PAGE_C     = ADP_DMAP_IN_PAGE_C;
  //! the copy of the request, which the walk works on, and the stored answer
  logic [15:0] amapq_type_r, amapq_index_r, amapq_map_r;
  logic  [1:0] amapq_sel_r;
  logic  [7:0] amapq_rec_r;
  logic [63:0] amap_data_r;
  logic [63:0] amap_ans_raw_w;  //! written by the amap_answer comb block
  wire amap_sel_match_w = (amapq_type_r  == pp_amap_desc_type_w)
                       && (amapq_index_r == pp_amap_desc_index_w)
                       && (amapq_map_r   == pp_amap_map_index_w)
                       && (amapq_sel_r   == pp_amap_sel_w)
                       && (amapq_rec_r   == pp_amap_rec_w);
  //! The walk: one slot in a clock, because looking at a whole page at once is too slow. Stage A reads the entry of a
  //! slot, stage B checks it one clock later.
  localparam int AMAP_WALK_W_C = (AMAP_OUT_KEYS_C <= 2)
                                ? 1 : $clog2(AMAP_OUT_KEYS_C + 1);
  logic [AMAP_WALK_W_C-1:0] amap_walk_j_r;  //! the slot that stage A reads
  logic [AMAP_WALK_W_C-1:0] amap_walk_jq_r; //! the slot that stage B checks
  logic        amap_stageb_v_r;    //! stage B has an entry
  logic [7:0]  amap_in_ent_q_r;    //! input port: the entry
  logic        amap_out_owner_v_q_r;
  logic [15:0] amap_out_owner_q_r;
  logic [15:0] amap_out_cluster_q_r;
  logic        amap_done_r;
  logic [7:0]  amap_seen_r;
  logic [15:0] amap_cnt_r;
  logic [63:0] amap_rec_r2;
  //! Driven further down and declared here, before their first reader, because Vivado asks for that (#193).
  //! What stage A reads: the entry of an input port; owner valid, owner and cluster of an output port's key
  logic [7:0] amap_in_ent_w;
  logic        amap_out_owner_v_w;
  logic [15:0] amap_out_owner_w;
  logic [15:0] amap_out_cluster_w;
  //! what stage B finds: the slot is a mapping, and its record
  wire        amap_slot_hit_w;
  wire [63:0] amap_slot_rec_w;
  //! the request is for an output port with a dynamic map
  wire amap_spo_w;
  always_ff @(posedge axis_clk or negedge axis_resetn) begin : amap_answer_srv
    if (!axis_resetn) begin
      amapq_type_r <= 16'd0; amapq_index_r <= 16'd0; amapq_map_r <= 16'd0;
      amapq_sel_r  <= 2'd0;  amapq_rec_r   <= 8'd0;
      amap_walk_j_r <= '0; amap_walk_jq_r <= '0; amap_done_r <= 1'b0;
      amap_stageb_v_r <= 1'b0; amap_in_ent_q_r <= 8'd0;
      amap_out_owner_v_q_r <= 1'b0; amap_out_owner_q_r <= 16'd0;
      amap_out_cluster_q_r <= 16'd0;
      amap_seen_r <= 8'd0; amap_cnt_r <= 16'd0; amap_rec_r2 <= 64'd0;
      amap_data_r <= 64'd0;
    end else begin
      amapq_type_r  <= pp_amap_desc_type_w;
      amapq_index_r <= pp_amap_desc_index_w;
      amapq_map_r   <= pp_amap_map_index_w;
      amapq_sel_r   <= pp_amap_sel_w;
      amapq_rec_r   <= pp_amap_rec_w;
      if (!amap_sel_match_w) begin
        //! a new request: start again
        amap_walk_j_r <= '0;
        amap_walk_jq_r <= '0;
        amap_stageb_v_r <= 1'b0;
        amap_done_r   <= 1'b0;
        amap_seen_r   <= 8'd0;
        amap_cnt_r    <= 16'd0;
        amap_rec_r2   <= 64'd0;
      end else if (!amap_done_r) begin
        //! stage A
        amap_in_ent_q_r  <= amap_in_ent_w;
        amap_out_owner_v_q_r <= amap_out_owner_v_w;
        amap_out_owner_q_r <= amap_out_owner_w;
        amap_out_cluster_q_r <= amap_out_cluster_w;
        amap_walk_jq_r   <= amap_walk_j_r;
        amap_stageb_v_r  <= 1'b1;
        //! stage B
        if (amap_stageb_v_r && amap_slot_hit_w) begin
          if (amap_seen_r == amapq_rec_r) amap_rec_r2 <= amap_slot_rec_w;
          amap_seen_r <= amap_seen_r + 8'd1;
          amap_cnt_r  <= amap_cnt_r + 16'd1;
        end
        if (amap_stageb_v_r
            && (((!amap_spo_w)
                 && (32'(amap_walk_jq_r) == AMAP_PAGE_C - 1))
                || (amap_spo_w
                    && (32'(amap_walk_jq_r) == AMAP_OUT_KEYS_C - 1))))
          amap_done_r <= 1'b1;
        if (((!amap_spo_w) && (32'(amap_walk_j_r) < AMAP_PAGE_C))
            || (amap_spo_w && (32'(amap_walk_j_r) < AMAP_OUT_KEYS_C)))
          amap_walk_j_r <= amap_walk_j_r + AMAP_WALK_W_C'(1);
      end else begin
        amap_data_r <= amap_ans_raw_w;
      end
    end
  end
  //! the answer is stored one clock after the walk ends
  logic amap_srv_r;
  always_ff @(posedge axis_clk or negedge axis_resetn) begin : amap_srv_track
    if (!axis_resetn) amap_srv_r <= 1'b0;
    else amap_srv_r <= amap_done_r && amap_sel_match_w;
  end

  logic [6:0] amap_in_pbase_w, amap_in_pcls_w, amap_in_nmaps_w;
  always_comb begin : amap_in_port_shape
    amap_in_pbase_w = 7'd0;
    amap_in_pcls_w = 7'd0;
    amap_in_nmaps_w = 7'd0;
    for (int p = 0; p < AMAP_IN_PORTS_C; p++) begin
      if (amapq_index_r == 16'(p)) begin
        amap_in_pbase_w = ADP_DMAP_IN_PBASE_C[p];
        amap_in_pcls_w = ADP_DMAP_IN_PCLS_C[p];
        amap_in_nmaps_w = ADP_DMAP_IN_PNMAPS_C[p];
      end
    end
  end : amap_in_port_shape

  wire amap_spi_w = (amapq_type_r == DESC_STREAM_PORT_IN_C)
                 && (32'(amapq_index_r) < AMAP_IN_PORTS_C)
                 && (amapq_index_r < 16'd64)
                 && ADP_DMAP_IN_MASK_C[amapq_index_r[5:0]];
  wire amap_page_ok_w = amap_spi_w
                     && (32'(amapq_map_r) < 32'(amap_in_nmaps_w));

  //! Stage A, input port. Page P has the port's clusters from P * AMAP_PAGE_C on; the port's first key added gives the
  //! key in the map.
  always_comb begin : amap_page_slot
    int unsigned off_c, g_c;
    off_c = (amap_page_ok_w ? 32'(amapq_map_r) : 32'd0)
            * AMAP_PAGE_C + 32'(amap_walk_j_r);
    g_c   = 32'(amap_in_pbase_w) + off_c;
    //! a slot that does not exist reads 0: not enabled, so no mapping
    amap_in_ent_w = (amap_page_ok_w && (32'(amap_walk_j_r) < AMAP_PAGE_C)
                     && (off_c < 32'(amap_in_pcls_w))
                     && (g_c < AMAP_IN_KEYS_C))
                    ? amap_in_store_r[g_c*8 +: 8] : 8'd0;
  end : amap_page_slot

  //! Stage B, input port. The entry is {enable, source, stream[2:0], channel[2:0]}. Source 0 is a received stream; no
  //! other source is a mapping (the GET_AUDIO_MAP comment in milan_datapath).
  logic        amap_in_hit_w;
  logic [63:0] amap_in_rec_w;
  always_comb begin : amap_page_fmt
    int unsigned offq_c;
    amap_in_hit_w = 1'b0;
    amap_in_rec_w = 64'd0;
    offq_c = (amap_page_ok_w ? 32'(amapq_map_r) : 32'd0)
             * AMAP_PAGE_C + 32'(amap_walk_jq_r);
    if (amap_in_ent_q_r[7] && !amap_in_ent_q_r[6]) begin
      amap_in_hit_w = 1'b1;
      amap_in_rec_w = {13'd0, amap_in_ent_q_r[5:3], // mapping_stream_index
                       13'd0, amap_in_ent_q_r[2:0], // mapping_stream_channel
                       16'(offq_c),                 // mapping_cluster_offset
                       16'd0};                      // mapping_cluster_channel
    end
  end : amap_page_fmt

  //! an output port has one page: a Stream Output has at most eight audio channels
  localparam int AMAP_OUT_NMAPS_C = 1;

  wire amap_opage_ok_w = amap_spo_w
                      && (amapq_map_r == 16'd0);
  always_comb begin : amap_answer
    unique case (amapq_sel_r)
      2'd0:    amap_ans_raw_w = {48'd0,
                                 amap_spi_w ? {9'd0, amap_in_nmaps_w}
                               : amap_spo_w ? 16'(AMAP_OUT_NMAPS_C)
                                            : 16'd0};
      2'd1:    amap_ans_raw_w = {32'd0,
                                 amap_spi_w ? {9'd0, amap_in_nmaps_w}
                               : amap_spo_w ? 16'(AMAP_OUT_NMAPS_C) : 16'd0,
                                 (amap_page_ok_w || amap_opage_ok_w)
                                   ? amap_cnt_r : 16'd0};
      2'd2:    amap_ans_raw_w = (amap_page_ok_w || amap_opage_ok_w)
                                   ? amap_rec_r2 : 64'd0;
      default: amap_ans_raw_w = 64'd0;
    endcase
  end : amap_answer
  //! ---- output port ----
  //! Its map is kept by stream channel: does a port own the channel, which port, and which of its clusters. So the walk
  //! goes over all stream channels and takes those of this port.
  assign amap_spo_w = (amapq_type_r == DESC_STREAM_PORT_OUT_C)
                   && (32'(amapq_index_r) < AMAP_OUT_PORTS_C)
                   && (amapq_index_r < 16'd64)
                   && ADP_DMAP_OUT_MASK_C[amapq_index_r[5:0]];
  //! stage A, output port
  always_comb begin : amap_out_slot
    amap_out_owner_v_w = (amap_opage_ok_w
                           && (32'(amap_walk_j_r) < AMAP_OUT_KEYS_C))
                          ? amap_out_owner_v_r[
                              amap_walk_j_r[AMAP_OUT_KEY_W_C-1:0]] : 1'b0;
    amap_out_owner_w = (amap_opage_ok_w
                        && (32'(amap_walk_j_r) < AMAP_OUT_KEYS_C))
                       ? amap_out_owner_r[32'(amap_walk_j_r) * 16 +: 16]
                       : 16'd0;
    amap_out_cluster_w = (amap_opage_ok_w
                          && (32'(amap_walk_j_r) < AMAP_OUT_KEYS_C))
                         ? amap_out_cluster_r[32'(amap_walk_j_r) * 16 +: 16]
                         : 16'd0;
  end : amap_out_slot

  //! stage B, output port: a mapping if this port owns the channel and has the cluster (7.4.44.2.1)
  logic        amap_out_hit_w;
  logic [63:0] amap_out_rec_w;
  always_comb begin : amap_out_fmt
    logic port_cluster_ok_c;
    amap_out_hit_w = 1'b0;
    amap_out_rec_w = 64'd0;
    port_cluster_ok_c = 1'b0;
    for (int p = 0; p < AMAP_OUT_PORTS_C; p++) begin
      if ((amapq_index_r == 16'(p))
          && (32'(amap_out_cluster_q_r)
              < 32'(ADP_DMAP_OUT_PCLS_C[p])))
        port_cluster_ok_c = 1'b1;
    end
    if (amap_out_owner_v_q_r && (amap_out_owner_q_r == amapq_index_r)
        && port_cluster_ok_c) begin
      amap_out_hit_w = 1'b1;
      amap_out_rec_w = {16'(32'(amap_walk_jq_r) / 8), // stream_index
                        16'(32'(amap_walk_jq_r) % 8), // stream_channel
                        amap_out_cluster_q_r,    // cluster_offset
                        16'd0};                  // cluster_channel
    end
  end : amap_out_fmt

  assign      amap_slot_hit_w = amap_spi_w ? amap_in_hit_w
                              : amap_spo_w ? amap_out_hit_w : 1'b0;
  assign      amap_slot_rec_w = amap_spi_w ? amap_in_rec_w : amap_out_rec_w;

  assign pp_amap_data_w = amap_data_r;
  //! The live request is compared too, for the reason in KL_counter_query. While a restore holds the maps (#637)
  //! nothing is answered, so no half restored map is read.
  assign pp_amap_wait_w = pp_amap_req_w
                          && (amr_rs_hold_r || !(amap_srv_r && amap_sel_match_w));
endmodule
`default_nettype wire
