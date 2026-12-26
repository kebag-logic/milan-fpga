`default_nettype none
// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_map_query: the GET_AUDIO_MAP answer face of milan_datapath.
//
// The processor asks for one 64-bit word at a time: a STREAM_PORT_INPUT or
// STREAM_PORT_OUTPUT {type, index}, a page (map_index), a selector (0 the
// port's number_of_maps, 1 the page's geometry, 2 one mapping record) and
// the record's ordinal. This block registers that request, walks the live
// map one slot per clock, counts the page's records, keeps the one asked
// for, and registers the answer.
//
// Clock and reset: axis_clk; axis_resetn, asynchronous, active low, clears
// every register here.
// Latency: a new request registers on its first edge. The walk then takes one
// clock per slot and one more to finish the last: AMAP_OUT_KEYS_C slots for
// an output port this shape maps, AMAP_PAGE_C for any other request. The
// answer and the serve flag register on the edge after, so a new request
// held with req is taken on clock AMAP_OUT_KEYS_C + 4 or AMAP_PAGE_C + 4.
// Wait is then low while the live request equals the copy, and a change
// raises it on the clock the change appears. Wait also stays high while the
// map restore holds the maps (amr_rs_hold_r).
// Stores, owned here only: the request copy, the walk's two cursors, the
// slot registers between its two stages, the record count, the record kept,
// the answer and the serve flag. The stores the walk reads stay in the
// datapath, which writes them: the input map (amap_in_store_r) and, per
// capture key, the owner port and cluster (amap_out_owner_v_r,
// amap_out_owner_r, amap_out_cluster_r). The walk also registers each key's
// source word (cmap_flat_w, KL_chan_map_capture's), which no answer reads.
//
// The parameters are the top's numbers and the ports the top's nets, each
// under the top's name, so the moved text reads unchanged. The AMAP_ numbers
// are the ports and keys of each direction, the DESC_ constants their
// descriptor types, and the ADP_ numbers the shape header's geometry. None
// has a default, so an instance must name every one. The map edits
// (ADD/REMOVE_AUDIO_MAPPINGS) stay in the datapath. The comments below the
// guards are the datapath's words, moved with the code: "above" and "the
// banner" mean milan_datapath, "the counters face" KL_counter_query, and
// their clock counts an older walk (Latency, here, is right). The page is
// doc/KL_map_query.md.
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
  //! the capture map: one source word per output stream channel
  input  wire [AMAP_OUT_KEYS_C*13-1:0]  cmap_flat_w,
  //! the port and cluster that own each capture entry, and its valid bit
  input  wire [AMAP_OUT_KEYS_C-1:0]     amap_out_owner_v_r,
  input  wire [AMAP_OUT_KEYS_C*16-1:0]  amap_out_owner_r,
  input  wire [AMAP_OUT_KEYS_C*16-1:0]  amap_out_cluster_r,
  //! the map restore holds the maps, and so every answer
  input  wire                           amr_rs_hold_r
);
  //! ELABORATION GUARDS, before the moved text. The walk's cursors are sized
  //! from the capture keys, and an input page walks them too: a longer page
  //! would wrap them, and the wait of an input request would never end. A key
  //! width that cannot count the keys would read another key's owner bit.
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
  //! WHICH OBJECT WE ARE ALLOWED TO ANSWER FOR - the counters-face rule
  //! restated: a port or page this fabric has no context for answers an
  //! EMPTY page (number_of_mappings 0, zero records), never another
  //! object's data. number_of_maps 0 for an unknown port is what lets the
  //! processor agree with its descriptor store instead of this guard.
  //! REGISTERED ANSWER SERVER - same cut as the counters face above (the
  //! v48 -1.7 ns cone): selectors register in, the page walks below compute
  //! from the registered copy, the answer lands in a register, wait holds
  //! two cycles per beat under the face's own HOLD contract.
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
  //! SEQUENTIAL page walk (v48b verdict: the 8-slot combinational scans -
  //! eight parallel indexed reads of the flat map exports - were the
  //! worst path at WNS -1.3 all by themselves; registering the selectors
  //! in front changed nothing about the scan's own depth). One slot per
  //! cycle under the face's hold: per-cycle logic is ONE indexed read plus
  //! an increment, and a beat costs ten cycles against ms-scale commands.
  localparam int AMAP_WALK_W_C = (AMAP_OUT_KEYS_C <= 2)
                                ? 1 : $clog2(AMAP_OUT_KEYS_C + 1);
  logic [AMAP_WALK_W_C-1:0] amap_walk_j_r;  //! stage-A slot cursor
  logic [AMAP_WALK_W_C-1:0] amap_walk_jq_r; //! stage-B cursor (one behind)
  logic        amap_stageb_v_r;    //! stage B holds a valid entry
  logic [7:0]  amap_in_ent_q_r;    //! stage-A registered render-map entry
  logic [12:0] amap_out_ent_q_r;   //! stage-A registered capture-map entry
  logic        amap_out_owner_v_q_r;
  logic [15:0] amap_out_owner_q_r;
  logic [15:0] amap_out_cluster_q_r;
  logic        amap_done_r;
  logic [7:0]  amap_seen_r;
  logic [15:0] amap_cnt_r;
  logic [63:0] amap_rec_r2;
  //! amap_in_ent_w: the stage-A render-map entry, declared ahead of the
  //! amap_answer_srv pipeline, its first reader (#193); driven by
  //! amap_page_slot below.
  logic [7:0] amap_in_ent_w;
  //! amap_out_ent_w/amap_out_owner_v_w/amap_out_owner_w/amap_out_cluster_w:
  //! the stage-A capture-map entry terms, declared ahead of
  //! amap_answer_srv, their first reader (#193); driven by amap_out_slot
  //! below.
  logic [12:0] amap_out_ent_w;
  logic        amap_out_owner_v_w;
  logic [15:0] amap_out_owner_w;
  logic [15:0] amap_out_cluster_w;
  //! amap_slot_hit_w/amap_slot_rec_w: the direction select the sequential
  //! accumulator consumes, declared ahead of amap_answer_srv, their first
  //! reader (#193); the expressions stay below, past the terms they read.
  wire        amap_slot_hit_w;
  wire [63:0] amap_slot_rec_w;
  //! amap_spo_w: the STREAM_PORT_OUTPUT selector, declared ahead of
  //! amap_answer_srv, its first reader (#193); the expression stays below
  //! with the OUTPUT-half constants it reads.
  wire amap_spo_w;
  always_ff @(posedge axis_clk or negedge axis_resetn) begin : amap_answer_srv
    if (!axis_resetn) begin
      amapq_type_r <= 16'd0; amapq_index_r <= 16'd0; amapq_map_r <= 16'd0;
      amapq_sel_r  <= 2'd0;  amapq_rec_r   <= 8'd0;
      amap_walk_j_r <= '0; amap_walk_jq_r <= '0; amap_done_r <= 1'b0;
      amap_stageb_v_r <= 1'b0; amap_in_ent_q_r <= 8'd0; amap_out_ent_q_r <= 13'd0;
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
        //! a fresh beat restarts the walk against the newly latched selector
        amap_walk_j_r <= '0;
        amap_walk_jq_r <= '0;
        amap_stageb_v_r <= 1'b0;
        amap_done_r   <= 1'b0;
        amap_seen_r   <= 8'd0;
        amap_cnt_r    <= 16'd0;
        amap_rec_r2   <= 64'd0;
      end else if (!amap_done_r) begin
        //! two-stage overlapped slot pipeline (v48c verdict: the per-slot
        //! logic alone - the 512-bit indexed read PLUS the resolver, range
        //! compares and record formatting - was still 0.7 ns over). Stage A
        //! registers the RAW entry for slot j; stage B, one cycle behind on
        //! j_q, formats and accumulates from the registered entry. The walk
        //! grows to nine cycles; the per-cycle depth halves.
        amap_in_ent_q_r  <= amap_in_ent_w;
        amap_out_ent_q_r <= amap_out_ent_w;
        amap_out_owner_v_q_r <= amap_out_owner_v_w;
        amap_out_owner_q_r <= amap_out_owner_w;
        amap_out_cluster_q_r <= amap_out_cluster_w;
        amap_walk_jq_r   <= amap_walk_j_r;
        amap_stageb_v_r  <= 1'b1;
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
  //! served = walked + one data-register cycle behind it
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

  //! the page walk, combinational over the flat map export: page P covers
  //! port-relative offsets [P*PAGE, min((P+1)*PAGE, clusters)); the generated
  //! base translates that offset into the model's global cluster key.
  //! At most PAGE (<= 8) candidate slots, so the popcount and the k-th
  //! select are a handful of LUTs, and the answer never holds the beat.
  //! per-slot terms of the SEQUENTIAL walk: slot j of the queried page,
  //! one indexed read per cycle (the whole point of the sequential form)
  //! stage A of the slot pipeline: the ADDRESS MATH and the 512-bit
  //! indexed read, nothing else - the result registers into
  //! amap_in_ent_q_r and stage B consumes it a cycle later
  //! (amap_in_ent_w is declared above amap_answer_srv, its first
  //! reader, #193)
  always_comb begin : amap_page_slot
    int unsigned off_c, g_c;
    off_c = (amap_page_ok_w ? 32'(amapq_map_r) : 32'd0)
            * AMAP_PAGE_C + 32'(amap_walk_j_r);
    g_c   = 32'(amap_in_pbase_w) + off_c;
    //! A slot outside the page, port or protocol store reads as
    //! UNMAPPED - its en bit is 0, so stage B cannot count or match it
    amap_in_ent_w = (amap_page_ok_w && (32'(amap_walk_j_r) < AMAP_PAGE_C)
                     && (off_c < 32'(amap_in_pcls_w))
                     && (g_c < AMAP_IN_KEYS_C))
                    ? amap_in_store_r[g_c*8 +: 8] : 8'd0;
  end : amap_page_slot

  //! stage B: hit + record formatting from the REGISTERED entry and the
  //! stage-B cursor. en && !src: an AVB listener mapping (the banner above)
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

  //! Output mappings need one fixed subset because a Stream Output has at
  //! most eight audio channels (the OUTPUT half of the answer is below);
  //! declared ahead of amap_answer, its first reader, because Vivado's
  //! front-end rejects a constant used before its declaration (#193).
  localparam int AMAP_OUT_NMAPS_C = 1;

  //! amap_opage_ok_w belongs to the OUTPUT half below; it is declared
  //! here because amap_answer is its first reader (#193).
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
  //! ---- the OUTPUT half of the same answer (Milan 5.4.2.26's second
  //! sentence: "for each Stream Port Output of the currently set
  //! Configuration"). The capture-side RAM is STREAM-channel indexed while
  //! the command names a port-relative cluster. The generated CSRC table is
  //! the exact bridge between those coordinate systems and is emitted from
  //! the same role pools as the descriptor image. Output mappings need one
  //! fixed subset because a Stream Output has at most eight audio channels.
  //! (amap_spo_w is declared above amap_answer_srv, its first reader, #193)
  assign amap_spo_w = (amapq_type_r == DESC_STREAM_PORT_OUT_C)
                   && (32'(amapq_index_r) < AMAP_OUT_PORTS_C)
                   && (amapq_index_r < 16'd64)
                   && ADP_DMAP_OUT_MASK_C[amapq_index_r[5:0]];
  //! (amap_opage_ok_w is declared above amap_answer, its first reader, #193)

  //! page walk over the port's 8 stream channels: a record exists where the
  //! entry is enabled, its source resolves to a cluster, and that cluster
  //! falls inside the queried page - 7.4.44.2.1 read back off live routing
  //! per-slot terms of the OUTPUT walk, same sequential form
  //! stage A, output side: the 13-bit indexed read only
  //! (amap_out_ent_w, amap_out_owner_v_w, amap_out_owner_w and
  //! amap_out_cluster_w are declared above amap_answer_srv, their first
  //! reader, #193)
  always_comb begin : amap_out_slot
    amap_out_ent_w = (amap_opage_ok_w
             && (32'(amap_walk_j_r) < AMAP_OUT_KEYS_C))
            ? cmap_flat_w[32'(amap_walk_j_r) * 13 +: 13]
            : 13'd0;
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

  //! stage B, output side: resolver + page range + record, off the
  //! registered entry and the stage-B cursor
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

  //! the direction select the sequential accumulator consumes
  //! (both nets are declared above amap_answer_srv, their first reader, #193)
  assign      amap_slot_hit_w = amap_spi_w ? amap_in_hit_w
                              : amap_spo_w ? amap_out_hit_w : 1'b0;
  assign      amap_slot_rec_w = amap_spi_w ? amap_in_rec_w : amap_out_rec_w;

  //! HOLD, not a ready - combinational flops again, never held
  assign pp_amap_data_w = amap_data_r;
  //! live-match: see the counters face. While the #637 map restore holds
  //! the maps a GET waits (the processor's 07 §5.1: held on the face's
  //! wait within the AECP watchdog), so it never reads a half-restored port.
  assign pp_amap_wait_w = pp_amap_req_w
                          && (amr_rs_hold_r || !(amap_srv_r && amap_sel_match_w));
endmodule
`default_nettype wire
