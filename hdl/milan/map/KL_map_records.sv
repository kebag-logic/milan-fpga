`default_nettype none
// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_map_records: the saved channel maps of milan_datapath, written and
// restored.
//
// The writer keeps one dirty bit per Stream Port record. 500 ms after the
// first change it latches each dirty port's mappings, frames them with a
// crc and writes the record. The restore runs once, after the processor's
// own: it takes every reset mapping down, reads each record, applies the
// good ones through the map edit face and puts the reset set back for the
// others. A failed walk rolls every map back.
//
// Clock and reset: axis_clk; axis_resetn, asynchronous, active low, clears
// every register here and sets the restore's hold (amr_rs_hold_r).
// Requests: the record face takes amr_req_r on the clock mrec_gnt_w is high,
// then one byte per clock of valid and ready. An edit beat is on the face
// for one clock, and its verdict (pp_amap_edit_data_w bit 0) is read on it.
// Time: the deadlines, the debounce and the retry wait count amr_tick_r, the
// datapath's millisecond tick, which stays there: the reboot controller
// counts it too, in both placements.
// Stores, owned here only: the dirty bits, the latched mappings, the record
// in hand with its byte count and crc, the walk's stage and marked ports.
// The maps stay in the datapath, which writes them.
//
// All-fabric placement only: the split placement's firmware owns the saved
// maps, and no instance is built. That is why the file keeps the restore and
// the writer together, above 600 lines: they share one state register and
// one latch, and the module goes when the all-fabric placement does.
//
// The parameters are the top's numbers and the ports the top's nets, each
// under the top's name, so the moved text reads unchanged. None has a
// default, so an instance must name every one. The comments below the ports
// are the datapath's words, moved with the code: "this parent" and "above"
// mean milan_datapath. The page is doc/KL_map_records.md.
module KL_map_records #(
  parameter int          AMR_NI_C,
  parameter int          AMR_NO_C,
  parameter int          AMR_NR_C,
  parameter int          AMAP_IN_KEYS_C,
  parameter int          AMAP_OUT_KEYS_C,
  parameter int          N_STREAMS,
  parameter int          ADP_TALKER_SRC_C,
  parameter logic [15:0] DESC_STREAM_PORT_IN_C,
  parameter logic [15:0] DESC_STREAM_PORT_OUT_C,
  parameter logic [63:0] ADP_DMAP_IN_MASK_C,
  parameter logic [63:0] ADP_DMAP_OUT_MASK_C,
  parameter logic  [6:0] ADP_DMAP_IN_PBASE_C [0:AMR_NI_C-1],
  parameter logic  [6:0] ADP_DMAP_IN_PCLS_C [0:AMR_NI_C-1],
  parameter logic  [6:0] ADP_DMAP_OUT_PCLS_C [0:AMR_NO_C-1],
  parameter int          AMR_RS_TMO_MS_P,
  parameter int          AMR_RS_AGG_MS_P,
  parameter int          AMR_MEM_TMO_MS_P
) (
  //! the datapath's stream clock, its active-low reset and its millisecond tick
  input  wire                           axis_clk,
  input  wire                           axis_resetn,
  input  wire                           amr_tick_r,
  //! the processor's own restore: its start, its end and how it ended
  input  wire                           pp_restore_go_w,
  input  wire                           pp_restore_done_w,
  input  wire                           pp_restore_closed_w,
  input  wire                           pp_restore_rb_w,
  input  wire  [2:0]                    pp_rs_cause_w,
  //! the live maps, and the reset set of each clipped to the current formats
  input  wire [AMAP_IN_KEYS_C*8-1:0]    amap_in_store_r,
  input  wire [AMAP_OUT_KEYS_C-1:0]     amap_out_owner_v_r,
  input  wire [AMAP_OUT_KEYS_C*16-1:0]  amap_out_owner_r,
  input  wire [AMAP_OUT_KEYS_C*16-1:0]  amap_out_cluster_r,
  input  wire [AMAP_IN_KEYS_C*8-1:0]    amap_in_boot_w,
  input  wire [AMAP_OUT_KEYS_C-1:0]     amap_out_boot_w,
  input  wire                           amap_sweep_busy_w,
  //! the edit server: an accepted change and its port, an open transaction,
  //! the beat on the face and its verdict, bit 0 of the answer word
  input  wire                           amap_edit_live_wr_p,
  input  wire [15:0]                    amap_edit_type_r,
  input  wire [15:0]                    amap_edit_index_r,
  input  wire                           amap_edit_txn_active_r,
  input  wire                           pp_amap_edit_req_w,
  input  wire  [0:0]                    pp_amap_edit_data_w,
  //! the restore's own beats on the edit face, taken while amr_own_r is high
  output logic                          amr_own_r,
  output logic                          amr_ed_req_r,
  output logic [2:0]                    amr_ed_phase_r,
  output logic                          amr_ed_remove_r,
  output logic [15:0]                   amr_ed_type_r,
  output logic [15:0]                   amr_ed_index_r,
  output logic [15:0]                   amr_ed_count_r,
  output logic [7:0]                    amr_ed_rec_r,
  output logic [63:0]                   amr_ed_record_r,
  //! the restore: its hold on the maps, its run, the roll-back and the verdicts
  output logic                          amr_rs_hold_r,
  output wire                           amr_rs_run_w,
  output logic                          amr_rb_r,
  output logic                          amr_rs_fail_r,
  output logic                          amr_rs_valid_r,
  //! the record face of KL_pp_shadow: a command, then its payload and its end
  output logic                          amr_req_r,
  output logic                          amr_we_r,
  output logic                          amr_abort_r,
  output logic [7:0]                    amr_rid_w,
  output logic [15:0]                   amr_plen_w,
  output wire                           amr_wvalid_w,
  output logic [7:0]                    amr_fbyte_w,
  output wire                           amr_rready_w,
  input  wire                           mrec_gnt_w,
  input  wire                           mrec_wready_w,
  input  wire                           mrec_rvalid_w,
  input  wire  [7:0]                    mrec_rdata_w,
  input  wire                           mrec_done_w,
  input  wire                           mrec_err_w,
  //! the records still to be written, and the alarm of one given up
  output logic [AMR_NR_C-1:0]           amr_dirty_r,
  output logic                          amr_alarm_r
);
  //! ==== #637: the channel-map records ====================================
  //! THE OWNER (the processor's ruling on its issue 83, 2026-10-03; D3 15
  //! item 2, amended; the processor's 07 §5.1). The map plane is this
  //! parent's, so its records are too: 0x60 + p for STREAM_PORT_INPUT p and
  //! 0x70 + p for STREAM_PORT_OUTPUT p, written and restored here through
  //! KL_pp_shadow's record face (the backend's device face, shared with the
  //! processor's NVM port). Milan v1.2 5.3.9.1 and 5.3.10.1: each Stream
  //! Port's dynamic mapping list is saved in non-volatile memory and
  //! restored after a power cycle, the EMPTY list included. Only a dynamic
  //! port's record is ever written; a static port's stays erased, and its
  //! map is its descriptor's.
  //!
  //! THE RECORD (FASTCONNECT 4.2 and 6.1, D3 8.3; #637 changes neither).
  //! F07.8 framing {magic 0x1722, layout_version, record_id,
  //! payload_length, crc16 CCITT-FALSE over the header without its crc and
  //! the payload}, big-endian. The payload is the port's set as 8-byte
  //! mappings {stream_index, stream_channel, cluster_offset,
  //! cluster_channel} in GET_AUDIO_MAP order, then UNUSED entries of exactly
  //! eight 0xFF bytes up to the capacity: the port's cluster count for an
  //! input, max(clusters, STREAM_OUTPUT * 8) for a dynamic output (#501).
  //! The empty set is a framed record of UNUSED entries (V3g), never an
  //! erased span, so empty and erased stay apart.
  //!
  //! THE WRITER (D3 3 rules 2 to 4, 6.1, 7.1; DR2a to DR2c). One dirty bit
  //! per record, set by the accepted phase-5 change (amap_edit_live_wr_p,
  //! which an unchanged mapping never raises: DR2b) and reported to pend
  //! from that edge (KL_pp_shadow). A first-dirty window of 500 ms arms one
  //! burst that drains every dirty record in round-robin order. A record is
  //! LATCHED in one clock with no edit transaction open, so the latched set
  //! is one a completed command left; a change from that clock on TAINTS the
  //! write, whose done then clears nothing, and a change on the done edge
  //! wins. The write is one whole-record WRITE: the backend overwrites the
  //! record's span in place and closes it at the done. An attempt that errs
  //! or misses its deadline waits 500 ms and relatches; the third failure
  //! gives the record up with the reset-sticky alarm.
  //!
  //! THE RESTORE (D3 8.3, 8.4, 8.6, 8.8, 18.4; the processor's 07 §5.1). It
  //! runs after the D3 walk's COMPLETE terminal only: DEFAULTS, a D3 abort
  //! and CLOSED keep every reset set. It is one transaction over the map
  //! records alone, in three stages through the transaction server above:
  //!   0. every dynamic port's reset set (the #658 image clipped to the
  //!      formats the D3 walk restored) is REMOVEd;
  //!   1. each dynamic port's record is read whole, once. A well-formed
  //!      one's set is ADDed, judged by the ADD rule against those formats.
  //!      An erased or unframed record (magic, length), a framed one whose
  //!      layout, id, crc16, padding (UNUSED is eight 0xFF bytes, and nothing
  //!      but UNUSED follows one) or field ranges fail, and a set the ADD
  //!      rule refuses, each mark the port;
  //!   2. every marked port's reset set is ADDed back.
  //! So a saved set never meets another port's reset set: a key one port
  //! gave up and another took is free when the taker's set is ADDed,
  //! whatever the port order (Milan v1.2 5.3.10.1; #637 ruling, PR #768
  //! comment 6269988820). A failure of the walk (a device error, a short
  //! read, a wait past AMR_RS_TMO_MS_P, the aggregate AMR_RS_AGG_MS_P from
  //! PP_CTRL[1], a refused REMOVE, or a refused put-back) ROLLS BACK every
  //! map to its reset set, so no partial restore survives. One read pass is
  //! enough (the same ruling): this roll-back reaches every map, and the
  //! faces wait meanwhile (amap_boot_busy_w, pp_amap_wait_w, the format
  //! judge) and the entity enable is held, so no command edits or reads a
  //! map, and no ADPDU leaves, before the restore has ended. PP_STAT
  //! composes its verdicts with the processor's (pp_stat_*_w).
  //! wide enough to hold AMR_NR_C itself, the end of the walk
  localparam int AMR_RW_C = $clog2(AMR_NR_C + 1);
  //! KL_acmp_nvm_shadow's LAYOUT_VER_P, which the D3 writer shares; the
  //! record-space gate compares this literal with the donor's
  //! (scripts/check_nvm_record_space.py, check 15)
  localparam logic [7:0] AMR_LAYOUT_C = 8'h02;

  function automatic int amr_icl_max();
    int m;
    m = 1;
    for (int p = 0; p < AMR_NI_C; p++)
      if (32'(ADP_DMAP_IN_PCLS_C[p]) > m) m = 32'(ADP_DMAP_IN_PCLS_C[p]);
    return m;
  endfunction
  function automatic int amr_ocl_max();
    int m;
    m = 2;
    for (int p = 0; p < AMR_NO_C; p++)
      if (32'(ADP_DMAP_OUT_PCLS_C[p]) > m) m = 32'(ADP_DMAP_OUT_PCLS_C[p]);
    return m;
  endfunction
  //! the latch: an input port's clusters as {v, stream[2:0], channel[2:0]},
  //! an output's stream-channel keys as {v, cluster}
  localparam int AMR_ICL_C = amr_icl_max();
  localparam int AMR_OCW_C = $clog2(amr_ocl_max());
  localparam int AMR_OK_C  = AMAP_OUT_KEYS_C;
  //! an output key's owner register only ever holds a value below
  //! max(N_STREAMS, ports): a phase-5 commit writes an index below the port
  //! count (commit_ok), the CSR writer and the image a stream index. So its
  //! low AMR_PW_C bits name it, and on a one-port, one-stream shape no bit
  //! does and every owned key is the port's.
  localparam int AMR_PW_C  = $clog2((N_STREAMS > AMR_NO_C) ? N_STREAMS : AMR_NO_C);
  localparam int AMR_PWX_C = (AMR_PW_C > 0) ? AMR_PW_C : 1;
  function automatic logic amr_owned(input logic [15:0] owner_i,
                                     input logic [7:0] port_i);
    return (AMR_PW_C == 0)
           || (owner_i[AMR_PWX_C-1:0] == port_i[AMR_PWX_C-1:0]);
  endfunction

  //! The set always fits its record, so the over-capacity skip of D3 rule 9
  //! has no case here: an input store holds one mapping per cluster and the
  //! record one entry per cluster; an output store one per stream-channel
  //! key, N_STREAMS * 8, and the record max(clusters, STREAM_OUTPUT * 8).
  //! The cursors are eight bits wide.
  if ((AMR_ICL_C > 127) || (AMR_OK_C > 127) || (AMR_NO_C > 127)
      || (ADP_TALKER_SRC_C < N_STREAMS) || (AMR_RS_TMO_MS_P > 2000)
      || (AMR_RS_AGG_MS_P > 2000) || (AMR_MEM_TMO_MS_P > 2000)) begin : g_amr_shape_check
    $error("milan_datapath: a channel-map set this shape allows would not fit its record or the map writer's cursors, or a map writer deadline exceeds its 11-bit millisecond count");
  end

  //! ---- the record in hand: its port, id, length and key range ---------
  logic [AMR_RW_C-1:0] amr_r_r;
  logic        amr_out_w, amr_dyn_w;
  logic  [7:0] amr_port_w, amr_pcls_w, amr_keys_w;
  always_comb begin : amr_rec_shape
    amr_out_w  = 1'b0;
    amr_dyn_w  = 1'b0;
    amr_port_w = 8'd0;
    amr_rid_w  = 8'd0;
    amr_pcls_w = 8'd0;
    amr_keys_w = 8'd1;
    amr_plen_w = 16'd0;
    for (int p = 0; p < AMR_NI_C; p++)
      if (32'(amr_r_r) == p) begin
        amr_dyn_w  = (p < 64) && ADP_DMAP_IN_MASK_C[6'(p)];
        amr_port_w = 8'(p);
        amr_rid_w  = 8'h60 + 8'(p);
        amr_pcls_w = 8'(ADP_DMAP_IN_PCLS_C[p]);
        amr_keys_w = 8'(AMR_ICL_C);
        amr_plen_w = 16'(32'(ADP_DMAP_IN_PCLS_C[p]) * 8);
      end
    for (int p = 0; p < AMR_NO_C; p++)
      if (32'(amr_r_r) == AMR_NI_C + p) begin
        amr_out_w  = 1'b1;
        amr_dyn_w  = (p < 64) && ADP_DMAP_OUT_MASK_C[6'(p)];
        amr_port_w = 8'(p);
        amr_rid_w  = 8'h70 + 8'(p);
        amr_pcls_w = 8'(ADP_DMAP_OUT_PCLS_C[p]);
        amr_keys_w = 8'(AMR_OK_C);
        amr_plen_w = 16'(((32'(ADP_DMAP_OUT_PCLS_C[p]) > ADP_TALKER_SRC_C * 8)
                          ? 32'(ADP_DMAP_OUT_PCLS_C[p])
                          : ADP_TALKER_SRC_C * 8) * 8);
      end
  end : amr_rec_shape

  //! ---- one mapping at the cursor, from the latch or the clip (amr_src_r
  //! 0 or 1): the set the record holds, or the port's reset set, the #658
  //! image clipped to the current formats. The clip is every port's live
  //! set when stage 0 starts: the boot window held the stores at it to the
  //! terminal, and since then the edit face, the CSR writer and the format
  //! judge have all waited, so no store or format has moved. A REMOVE of a
  //! set the stores do not hold is refused, and the walk rolls back.
  logic [AMR_ICL_C*7-1:0]          amr_li_r;
  logic [AMR_OK_C*(1+AMR_OCW_C)-1:0] amr_lo_r;
  logic        amr_src_r;
  logic  [7:0] amr_k_r;
  logic        amr_sv_w;
  logic [63:0] amr_srec_w;
  always_comb begin : amr_src_slot
    logic [7:0] w_c;
    amr_sv_w   = 1'b0;
    amr_srec_w = 64'd0;
    w_c        = 8'd0;
    if (!amr_out_w) begin
      for (int p = 0; p < AMR_NI_C; p++)
        if (32'(amr_port_w) == p)
          for (int c = 0; c < AMR_ICL_C; c++)
            if ((32'(amr_k_r) == c) && (c < 32'(ADP_DMAP_IN_PCLS_C[p]))
                && ((32'(ADP_DMAP_IN_PBASE_C[p]) + c) < AMAP_IN_KEYS_C)) begin
              w_c = amr_src_r
                  ? amap_in_boot_w[(32'(ADP_DMAP_IN_PBASE_C[p]) + c)*8 +: 8]
                  : {amr_li_r[c*7 + 6], 1'b0, amr_li_r[c*7 +: 6]};
              amr_sv_w   = w_c[7] && !w_c[6];
              amr_srec_w = {13'd0, w_c[5:3], 13'd0, w_c[2:0], 16'(c), 16'd0};
            end
    end else begin
      for (int k = 0; k < AMR_OK_C; k++)
        if (32'(amr_k_r) == k) begin
          if (amr_src_r) begin
            amr_sv_w   = amap_out_boot_w[k] && ((k / 8) == 32'(amr_port_w));
            amr_srec_w = {16'(k / 8), 16'(k % 8), 16'(k % 8), 16'd0};
          end else begin
            amr_sv_w   = amr_lo_r[k*(1+AMR_OCW_C) + AMR_OCW_C];
            amr_srec_w = {16'(k / 8), 16'(k % 8),
                          16'(amr_lo_r[k*(1+AMR_OCW_C) +: AMR_OCW_C]), 16'd0};
          end
        end
    end
  end : amr_src_slot

  //! ---- the payload generator: the latch's mappings in key order, then
  //! UNUSED. amr_gk_r is where the next search starts, amr_ek_r the entry's
  //! key and amr_eu_r an UNUSED entry; the byte is amr_pbyte_w.
  logic  [7:0] amr_gk_r, amr_ek_r;
  logic        amr_eu_r;
  logic        amr_nxt_v_w;
  logic  [7:0] amr_nxt_k_w;
  logic [63:0] amr_erec_w;
  always_comb begin : amr_gen_next
    amr_nxt_v_w = 1'b0;
    amr_nxt_k_w = 8'd0;
    if (!amr_out_w) begin
      for (int c = AMR_ICL_C - 1; c >= 0; c--)
        if ((32'(amr_gk_r) <= c) && amr_li_r[c*7 + 6]) begin
          amr_nxt_v_w = 1'b1;
          amr_nxt_k_w = 8'(c);
        end
    end else begin
      for (int k = AMR_OK_C - 1; k >= 0; k--)
        if ((32'(amr_gk_r) <= k) && amr_lo_r[k*(1+AMR_OCW_C) + AMR_OCW_C]) begin
          amr_nxt_v_w = 1'b1;
          amr_nxt_k_w = 8'(k);
        end
    end
  end : amr_gen_next
  always_comb begin : amr_gen_entry
    amr_erec_w = 64'd0;
    if (!amr_out_w) begin
      for (int c = 0; c < AMR_ICL_C; c++)
        if (32'(amr_ek_r) == c)
          amr_erec_w = {13'd0, amr_li_r[c*7 + 3 +: 3], 13'd0, amr_li_r[c*7 +: 3],
                        16'(c), 16'd0};
    end else begin
      for (int k = 0; k < AMR_OK_C; k++)
        if (32'(amr_ek_r) == k)
          amr_erec_w = {16'(k / 8), 16'(k % 8),
                        16'(amr_lo_r[k*(1+AMR_OCW_C) +: AMR_OCW_C]), 16'd0};
    end
  end : amr_gen_entry

  //! the framed record's byte bi: the header, then the generated payload
  //! the record's byte counter: a record is at most 8 + 127 * 8 bytes
  logic [10:0] amr_bi_r;
  logic [15:0] amr_crc_r;
  wire  [10:0] amr_plen_b_w = amr_plen_w[10:0];
  always_comb begin : amr_frame_byte
    unique case (amr_bi_r)
      11'd0:   amr_fbyte_w = 8'h17;
      11'd1:   amr_fbyte_w = 8'h22;
      11'd2:   amr_fbyte_w = AMR_LAYOUT_C;
      11'd3:   amr_fbyte_w = amr_rid_w;
      11'd4:   amr_fbyte_w = amr_plen_w[15:8];
      11'd5:   amr_fbyte_w = amr_plen_w[7:0];
      11'd6:   amr_fbyte_w = amr_crc_r[15:8];
      11'd7:   amr_fbyte_w = amr_crc_r[7:0];
      default: amr_fbyte_w = amr_eu_r ? 8'hFF
                                      : amr_erec_w[63 - 8*32'(amr_bi_r[2:0]) -: 8];
    endcase
  end : amr_frame_byte

  //! crc16 CCITT-FALSE, the byte step KL_aecp_nvm_writer and
  //! KL_acmp_nvm_shadow take (07 §5.2)
  function automatic logic [15:0] amr_crc16(input logic [15:0] c,
                                            input logic [7:0] d);
    logic [15:0] x;
    x = c ^ {d, 8'h00};
    for (int unsigned i = 0; i < 8; i++)
      x = x[15] ? ((x << 1) ^ 16'h1021) : (x << 1);
    return x;
  endfunction

  //! ---- the latch: the port's live set, in one clock ---------------------
  logic [AMR_ICL_C*7-1:0]            amr_li_live_w;
  logic [AMR_OK_C*(1+AMR_OCW_C)-1:0] amr_lo_live_w;
  always_comb begin : amr_latch_live
    amr_li_live_w = '0;
    amr_lo_live_w = '0;
    for (int p = 0; p < AMR_NI_C; p++)
      if (!amr_out_w && (32'(amr_port_w) == p))
        for (int c = 0; c < AMR_ICL_C; c++)
          if ((c < 32'(ADP_DMAP_IN_PCLS_C[p]))
              && ((32'(ADP_DMAP_IN_PBASE_C[p]) + c) < AMAP_IN_KEYS_C))
            amr_li_live_w[c*7 +: 7] =
                {amap_in_store_r[(32'(ADP_DMAP_IN_PBASE_C[p]) + c)*8 + 7]
                   && !amap_in_store_r[(32'(ADP_DMAP_IN_PBASE_C[p]) + c)*8 + 6],
                 amap_in_store_r[(32'(ADP_DMAP_IN_PBASE_C[p]) + c)*8 +: 6]};
    if (amr_out_w)
      for (int k = 0; k < AMR_OK_C; k++)
        amr_lo_live_w[k*(1+AMR_OCW_C) +: (1+AMR_OCW_C)] =
            {amap_out_owner_v_r[k]
               && amr_owned(amap_out_owner_r[k*16 +: 16], amr_port_w),
             amap_out_cluster_r[k*16 +: AMR_OCW_C]};
  end : amr_latch_live

  //! ---- the live change that names a record (D3 3.1: group AND index) ---
  logic [AMR_NR_C-1:0] amr_set_w;
  always_comb begin : amr_set_decode
    amr_set_w = '0;
    for (int p = 0; p < AMR_NI_C; p++)
      if (amap_edit_live_wr_p && (amap_edit_type_r == DESC_STREAM_PORT_IN_C)
          && (amap_edit_index_r == 16'(p)))
        amr_set_w[p] = 1'b1;
    for (int p = 0; p < AMR_NO_C; p++)
      if (amap_edit_live_wr_p && (amap_edit_type_r == DESC_STREAM_PORT_OUT_C)
          && (amap_edit_index_r == 16'(p)))
        amr_set_w[AMR_NI_C + p] = 1'b1;
  end : amr_set_decode
  //! the record in hand as a one-hot mask, and a change that names it
  wire [AMR_NR_C-1:0] amr_rmask_w = AMR_NR_C'(1) << amr_r_r;
  wire amr_set_r_w = |(amr_set_w & amr_rmask_w);

  //! ---- deadlines, in milliseconds: the wait in hand, and the restore's
  //! aggregate from the accepted PP_CTRL[1]
  logic [10:0] amr_wd_r, amr_agg_r;
  logic        amr_go_r, amr_agg_x_r;

  typedef enum logic [4:0] {
    AS_BOOT, AS_RNEXT, AS_RREQ, AS_RRD, AS_RJDG,
    AS_ECNT, AS_EP0, AS_EP0W, AS_ESCAN, AS_EBW, AS_EP1, AS_EP1W, AS_EP2,
    AS_EP3, AS_EEND, AS_RB, AS_RB2,
    AS_SVC, AS_WLAT, AS_WCRC, AS_WREQ, AS_WSTR, AS_WWAIT, AS_WBACK, AS_WBWAIT
  } amr_st_e;
  amr_st_e amr_st_r;

  //! the restore's read: the header judged as it streams (magic and length
  //! frame the record, layout and id name it), its crc, and the entry
  //! being parsed
  logic        amr_hframe_r, amr_hid_r;
  logic [15:0] amr_hcrc_r;
  logic        amr_e_ff_r, amr_e_z_r;
  logic  [7:0] amr_e_b1_r, amr_e_b3_r, amr_e_b5_r;
  logic        amr_unused_r, amr_malformed_r, amr_refuse_r;
  //! the walk's stage (0 take every reset set down, 1 read and apply the
  //! records, 2 put reset sets back) and the ports stage 2 serves
  logic  [1:0] amr_stage_r;
  logic [AMR_NR_C-1:0] amr_pb_r;
  //! the transaction in hand: its step (0 REMOVE the live set, 1 ADD the
  //! saved set, 2 ADD the reset set back), phase, ordinal and count
  logic  [1:0] amr_step_r;
  logic        amr_ph5_r;
  logic  [7:0] amr_idx_r;
  logic        amr_ok_r;
  //! the writer: dirty bits, the record's taint, attempts, the alarm, the
  //! debounce window and the round-robin scan
  logic        amr_taint_r, amr_armed_r, amr_deb_r;
  logic  [1:0] amr_fails_r;
  logic  [9:0] amr_mscnt_r;
  logic [AMR_RW_C:0] amr_scan_r;

  //! the running count of a transaction's mappings (AS_ECNT)
  wire [7:0] amr_cnt_w = amr_idx_r + {7'd0, amr_sv_w};
  //! the walk's event of this cycle: what restarts its wait count
  wire amr_prog_w = mrec_gnt_w || mrec_done_w || mrec_err_w
                    || (mrec_rvalid_w && amr_rready_w)
                    || (amr_wvalid_w && mrec_wready_w);
  wire amr_waiting_w = (amr_st_r == AS_RREQ) || (amr_st_r == AS_RRD)
                       || (amr_st_r == AS_WREQ) || (amr_st_r == AS_WSTR)
                       || (amr_st_r == AS_WWAIT);
  wire amr_rs_w = amr_rs_hold_r;
  wire amr_expire_w = amr_waiting_w && !amr_prog_w
      && ((32'(amr_wd_r) > (amr_rs_w ? AMR_RS_TMO_MS_P : AMR_MEM_TMO_MS_P))
          || (amr_rs_w && amr_agg_x_r));
  //! one crc16 step, on the byte the restore reads or the writer frames
  wire [15:0] amr_crc_nx_w = amr_crc16(amr_crc_r, (amr_st_r == AS_RRD)
                                                  ? mrec_rdata_w : amr_fbyte_w);

  assign amr_rs_run_w = amr_rs_hold_r && (amr_st_r != AS_BOOT);
  assign amr_wvalid_w = (amr_st_r == AS_WSTR);
  assign amr_rready_w = (amr_st_r == AS_RRD);

  always_ff @(posedge axis_clk or negedge axis_resetn) begin : amr_deadlines
    if (!axis_resetn) begin
      amr_wd_r    <= '0;
      amr_agg_r   <= '0;
      amr_go_r    <= 1'b0;
      amr_agg_x_r <= 1'b0;
    end else begin
      if (!amr_waiting_w || amr_prog_w) amr_wd_r <= '0;
      else if (amr_tick_r && (amr_wd_r != 11'h7FF)) amr_wd_r <= amr_wd_r + 11'd1;
      //! the aggregate counts from the accepted restore start, as the
      //! processor's NVM_RS_AGG_CYC_P does, and holds once past its bound
      if (pp_restore_go_w) amr_go_r <= 1'b1;
      if (amr_go_r && !amr_agg_x_r && amr_tick_r) begin
        if (32'(amr_agg_r) >= AMR_RS_AGG_MS_P) amr_agg_x_r <= 1'b1;
        else amr_agg_r <= amr_agg_r + 11'd1;
      end
    end
  end : amr_deadlines

  always_ff @(posedge axis_clk or negedge axis_resetn) begin : amr_fsm
    if (!axis_resetn) begin
      amr_st_r        <= AS_BOOT;
      amr_rs_hold_r   <= 1'b1;
      amr_rs_fail_r   <= 1'b0;
      amr_rs_valid_r  <= 1'b0;
      amr_stage_r     <= 2'd0;
      amr_pb_r        <= '0;
      amr_rb_r        <= 1'b0;
      amr_own_r       <= 1'b0;
      amr_r_r         <= '0;
      amr_src_r       <= 1'b0;
      amr_k_r         <= 8'd0;
      amr_li_r        <= '0;
      amr_lo_r        <= '0;
      amr_gk_r        <= 8'd0;
      amr_ek_r        <= 8'd0;
      amr_eu_r        <= 1'b1;
      amr_bi_r        <= 11'd0;
      amr_crc_r       <= 16'hFFFF;
      amr_req_r       <= 1'b0;
      amr_we_r        <= 1'b0;
      amr_abort_r     <= 1'b0;
      amr_hframe_r    <= 1'b0;
      amr_hid_r       <= 1'b0;
      amr_hcrc_r      <= 16'd0;
      amr_e_ff_r      <= 1'b1;
      amr_e_z_r       <= 1'b1;
      amr_e_b1_r      <= 8'd0;
      amr_e_b3_r      <= 8'd0;
      amr_e_b5_r      <= 8'd0;
      amr_unused_r    <= 1'b0;
      amr_malformed_r <= 1'b0;
      amr_refuse_r    <= 1'b0;
      amr_step_r      <= 2'd0;
      amr_ph5_r       <= 1'b0;
      amr_idx_r       <= 8'd0;
      amr_ok_r        <= 1'b0;
      amr_ed_req_r    <= 1'b0;
      amr_ed_phase_r  <= 3'd0;
      amr_ed_remove_r <= 1'b0;
      amr_ed_type_r   <= 16'd0;
      amr_ed_index_r  <= 16'd0;
      amr_ed_count_r  <= 16'd0;
      amr_ed_rec_r    <= 8'd0;
      amr_ed_record_r <= 64'd0;
      amr_dirty_r     <= '0;
      amr_taint_r     <= 1'b0;
      amr_alarm_r     <= 1'b0;
      amr_armed_r     <= 1'b0;
      amr_deb_r       <= 1'b0;
      amr_fails_r     <= 2'd0;
      amr_mscnt_r     <= 10'd0;
      amr_scan_r      <= '0;
    end else begin
      amr_rb_r    <= 1'b0;
      amr_abort_r <= 1'b0;
      //! every accepted change marks its record; only a done or the last
      //! attempt clears it, and a change on that edge wins (below)
      amr_dirty_r <= amr_dirty_r | amr_set_w;
      if (amr_set_r_w) amr_taint_r <= 1'b1;

      unique case (amr_st_r)
        //! ---- the restore ----------------------------------------------
        AS_BOOT: begin
          if (pp_restore_closed_w
              || (pp_restore_done_w && (pp_restore_rb_w || (pp_rs_cause_w != 3'd0)))) begin
            //! nothing to restore: the reset sets stand, released on the
            //! clock the boot window ends
            amr_rs_hold_r <= 1'b0;
            amr_st_r      <= AS_SVC;
          end else if (pp_restore_done_w) begin
            //! the walk owns the edit face from here: the processor's beats
            //! wait (amap_boot_busy_w) and the server sees none of them
            amr_own_r   <= 1'b1;
            amr_r_r     <= '0;
            amr_stage_r <= 2'd0;
            amr_pb_r    <= '0;
            amr_st_r    <= AS_RNEXT;
          end
        end
        AS_RNEXT: begin
          if (32'(amr_r_r) >= AMR_NR_C) begin
            amr_r_r <= '0;
            if (amr_stage_r == 2'd2) begin
              amr_own_r     <= 1'b0;
              amr_rs_hold_r <= 1'b0;
              amr_st_r      <= AS_SVC;
            end else begin
              amr_stage_r <= amr_stage_r + 2'd1;
            end
          end else if (!amr_dyn_w
                       || ((amr_stage_r == 2'd2) && !(|(amr_pb_r & amr_rmask_w)))) begin
            amr_r_r <= amr_r_r + AMR_RW_C'(1);
          end else if (amr_stage_r != 2'd1) begin
            //! stage 0 REMOVEs the port's reset set, stage 2 ADDs it back,
            //! once the sweep after the terminal has left the crossbar RAMs
            //! equal to the stores
            if (!amap_sweep_busy_w) begin
              amr_step_r <= (amr_stage_r == 2'd0) ? 2'd0 : 2'd2;
              amr_src_r  <= 1'b1;
              amr_k_r    <= 8'd0;
              amr_idx_r  <= 8'd0;
              amr_st_r   <= AS_ECNT;
            end
          end else begin
            amr_req_r       <= 1'b1;
            amr_we_r        <= 1'b0;
            amr_bi_r        <= 11'd0;
            amr_crc_r       <= 16'hFFFF;
            amr_li_r        <= '0;
            amr_lo_r        <= '0;
            amr_e_ff_r      <= 1'b1;
            amr_e_z_r       <= 1'b1;
            amr_unused_r    <= 1'b0;
            amr_malformed_r <= 1'b0;
            amr_refuse_r    <= 1'b0;
            amr_st_r        <= AS_RREQ;
          end
        end
        AS_RREQ: begin
          if (mrec_gnt_w) begin
            amr_req_r <= 1'b0;
            amr_st_r  <= AS_RRD;
          end else if (amr_expire_w) begin
            amr_req_r   <= 1'b0;
            amr_abort_r <= 1'b1;
            amr_st_r    <= AS_RB;
          end
        end
        AS_RRD: begin
          if (mrec_rvalid_w) begin
            amr_bi_r <= amr_bi_r + 11'd1;
            if ((amr_bi_r < 11'd6) || (amr_bi_r >= 11'd8))
              amr_crc_r <= amr_crc_nx_w;
            unique case (amr_bi_r)
              11'd0: amr_hframe_r <= (mrec_rdata_w == 8'h17);
              11'd1: amr_hframe_r <= amr_hframe_r && (mrec_rdata_w == 8'h22);
              11'd2: amr_hid_r    <= (mrec_rdata_w == AMR_LAYOUT_C);
              11'd3: amr_hid_r    <= amr_hid_r && (mrec_rdata_w == amr_rid_w);
              11'd4: amr_hframe_r <= amr_hframe_r && (mrec_rdata_w == amr_plen_w[15:8]);
              11'd5: amr_hframe_r <= amr_hframe_r && (mrec_rdata_w == amr_plen_w[7:0]);
              11'd6: amr_hcrc_r[15:8] <= mrec_rdata_w;
              11'd7: amr_hcrc_r[7:0]  <= mrec_rdata_w;
              default: begin
                //! one byte of entry (bi - 8) / 8
                if (amr_bi_r[2:0] != 3'd7) begin
                  amr_e_ff_r <= amr_e_ff_r && (mrec_rdata_w == 8'hFF);
                  if (!amr_bi_r[0])
                    amr_e_z_r <= amr_e_z_r && (mrec_rdata_w == 8'd0);
                  if (amr_bi_r[2:0] == 3'd1) amr_e_b1_r <= mrec_rdata_w;
                  if (amr_bi_r[2:0] == 3'd3) amr_e_b3_r <= mrec_rdata_w;
                  if (amr_bi_r[2:0] == 3'd5) amr_e_b5_r <= mrec_rdata_w;
                end else begin
                  //! the entry's last byte: UNUSED, a hole, or a mapping
                  amr_e_ff_r <= 1'b1;
                  amr_e_z_r  <= 1'b1;
                  if (amr_e_ff_r && (mrec_rdata_w == 8'hFF)) begin
                    amr_unused_r <= 1'b1;
                  end else if (amr_unused_r) begin
                    amr_malformed_r <= 1'b1;
                  end else if (!amr_e_z_r || (mrec_rdata_w != 8'd0)
                               || (amr_e_b3_r >= 8'd8)
                               || (amr_e_b5_r >= amr_pcls_w)
                               || (!amr_out_w && (amr_e_b1_r >= 8'd8))
                               || (amr_out_w && (32'(amr_e_b1_r) >= N_STREAMS))) begin
                    //! outside every range an ADD accepts
                    amr_refuse_r <= 1'b1;
                  end else if (!amr_out_w) begin
                    for (int c = 0; c < AMR_ICL_C; c++)
                      if (32'(amr_e_b5_r) == c) begin
                        if (amr_li_r[c*7 + 6]
                            && (amr_li_r[c*7 +: 6] != {amr_e_b1_r[2:0], amr_e_b3_r[2:0]}))
                          amr_refuse_r <= 1'b1;   //! one cluster, two mappings
                        else
                          amr_li_r[c*7 +: 7] <= {1'b1, amr_e_b1_r[2:0], amr_e_b3_r[2:0]};
                      end
                  end else begin
                    for (int k = 0; k < AMR_OK_C; k++)
                      if ((32'(amr_e_b1_r) * 8 + 32'(amr_e_b3_r)) == k) begin
                        if (amr_lo_r[k*(1+AMR_OCW_C) + AMR_OCW_C]
                            && (amr_lo_r[k*(1+AMR_OCW_C) +: AMR_OCW_C]
                                != amr_e_b5_r[AMR_OCW_C-1:0]))
                          amr_refuse_r <= 1'b1;   //! one stream channel, two clusters
                        else
                          amr_lo_r[k*(1+AMR_OCW_C) +: (1+AMR_OCW_C)]
                            <= {1'b1, amr_e_b5_r[AMR_OCW_C-1:0]};
                      end
                  end
                end
              end
            endcase
          end
          if (mrec_err_w || (mrec_done_w && (amr_bi_r != amr_plen_b_w + 11'd8))
              || amr_expire_w) begin
            //! a device error, a short read or a deadline: roll back
            amr_abort_r <= amr_expire_w;
            amr_st_r    <= AS_RB;
          end else if (mrec_done_w) begin
            amr_st_r <= AS_RJDG;
          end
        end
        AS_RJDG: begin
          //! a framed, crc-clean record is a validated one (D3 8.7), whatever
          //! its value rule then says
          if (amr_hframe_r && amr_hid_r && (amr_hcrc_r == amr_crc_r))
            amr_rs_valid_r <= 1'b1;
          if (!amr_hframe_r || !amr_hid_r || (amr_hcrc_r != amr_crc_r)
              || amr_malformed_r || amr_refuse_r) begin
            //! erased, unframed, or refused before the port is touched: the
            //! port's reset set comes back in stage 2
            amr_pb_r <= amr_pb_r | amr_rmask_w;
            amr_r_r  <= amr_r_r + AMR_RW_C'(1);
            amr_st_r <= AS_RNEXT;
          end else begin
            //! well formed: ADD the saved set to the port stage 0 emptied
            amr_step_r <= 2'd1;
            amr_src_r  <= 1'b0;
            amr_k_r    <= 8'd0;
            amr_idx_r  <= 8'd0;
            amr_st_r   <= AS_ECNT;
          end
        end

        //! ---- one transaction through the server above -----------------
        AS_ECNT: begin
          //! count the source's mappings: phase 0 carries the count
          amr_idx_r <= amr_cnt_w;
          if (amr_k_r == amr_keys_w - 8'd1) begin
            amr_k_r <= 8'd0;
            if (amr_cnt_w == 8'd0) begin
              amr_ok_r <= 1'b1;
              amr_st_r <= AS_EEND;       //! nothing to move: done
            end else begin
              amr_ed_count_r <= {8'd0, amr_cnt_w};
              amr_st_r       <= AS_EP0;
            end
          end else begin
            amr_k_r <= amr_k_r + 8'd1;
          end
        end
        AS_EP0: begin
          amr_ed_req_r    <= 1'b1;
          amr_ed_phase_r  <= 3'd0;
          amr_ed_remove_r <= (amr_step_r == 2'd0);
          amr_ed_type_r   <= amr_out_w ? DESC_STREAM_PORT_OUT_C : DESC_STREAM_PORT_IN_C;
          amr_ed_index_r  <= 16'(amr_port_w);
          amr_ed_rec_r    <= 8'd0;
          amr_ed_record_r <= 64'd0;
          amr_st_r        <= AS_EP0W;
        end
        AS_EP0W: begin
          amr_k_r   <= 8'd0;
          amr_idx_r <= 8'd0;
          amr_ph5_r <= 1'b0;
          amr_st_r  <= pp_amap_edit_data_w[0] ? AS_ESCAN : AS_EP3;
        end
        AS_ESCAN: begin
          if (amr_sv_w) begin
            amr_ed_phase_r  <= amr_ph5_r ? 3'd5 : 3'd4;
            amr_ed_rec_r    <= amr_idx_r;
            amr_ed_record_r <= amr_srec_w;
            amr_st_r        <= AS_EBW;
          end else if (amr_k_r == amr_keys_w - 8'd1) begin
            amr_st_r <= amr_ph5_r ? AS_EP2 : AS_EP1;
          end else begin
            amr_k_r <= amr_k_r + 8'd1;
          end
        end
        AS_EBW: begin
          //! the beat is on the face this clock; a validation reads its verdict
          if (!amr_ph5_r && !pp_amap_edit_data_w[0]) begin
            amr_st_r <= AS_EP3;
          end else begin
            amr_idx_r <= amr_idx_r + 8'd1;
            if (amr_k_r == amr_keys_w - 8'd1) begin
              amr_st_r <= amr_ph5_r ? AS_EP2 : AS_EP1;
            end else begin
              amr_k_r  <= amr_k_r + 8'd1;
              amr_st_r <= AS_ESCAN;
            end
          end
        end
        AS_EP1: begin
          amr_ed_phase_r  <= 3'd1;
          amr_ed_rec_r    <= 8'd0;
          amr_ed_record_r <= 64'd0;
          amr_st_r        <= AS_EP1W;
        end
        AS_EP1W: begin
          amr_k_r   <= 8'd0;
          amr_idx_r <= 8'd0;
          amr_ph5_r <= 1'b1;
          amr_st_r  <= pp_amap_edit_data_w[0] ? AS_ESCAN : AS_EP3;
        end
        AS_EP2: begin
          amr_ed_phase_r <= 3'd2;
          amr_ed_rec_r   <= 8'd0;
          amr_ok_r       <= 1'b1;
          amr_st_r       <= AS_EEND;
        end
        AS_EP3: begin
          amr_ed_phase_r <= 3'd3;
          amr_ed_rec_r   <= 8'd0;
          amr_ok_r       <= 1'b0;
          amr_st_r       <= AS_EEND;
        end
        AS_EEND: begin
          //! the finish or abort beat is on the face this clock; then the
          //! face is idle for at least one clock before the next opens
          amr_ed_req_r <= 1'b0;
          amr_k_r      <= 8'd0;
          amr_idx_r    <= 8'd0;
          if (amr_ok_r || (amr_step_r == 2'd1)) begin
            //! taken down, applied or put back; a refused saved set marks
            //! its port for stage 2
            if (!amr_ok_r) amr_pb_r <= amr_pb_r | amr_rmask_w;
            amr_r_r  <= amr_r_r + AMR_RW_C'(1);
            amr_st_r <= AS_RNEXT;
          end else begin
            amr_st_r <= AS_RB;   //! a refused take-down or put-back
          end
        end
        AS_RB: begin
          //! the walk failed: every map back to its reset set. amr_rb_r takes
          //! the stores on the next clock and starts a sweep of the crossbar
          //! RAMs from it, and the hold falls on that same clock, so the
          //! sweep's busy follows it with no clock between
          amr_rb_r      <= 1'b1;
          amr_rs_fail_r <= 1'b1;
          amr_ed_req_r  <= 1'b0;
          amr_st_r      <= AS_RB2;
        end
        AS_RB2: begin
          amr_own_r     <= 1'b0;
          amr_rs_hold_r <= 1'b0;
          amr_r_r       <= '0;
          amr_st_r      <= AS_SVC;
        end

        //! ---- the writer -----------------------------------------------
        AS_SVC: begin
          //! the first dirty record opens the window, its close arms one
          //! burst, and a lap that finds nothing dirty disarms it
          if (!amr_armed_r && !amr_deb_r && (|amr_dirty_r)) begin
            amr_deb_r   <= 1'b1;
            amr_mscnt_r <= 10'd0;
          end else if (amr_deb_r && amr_tick_r) begin
            if (amr_mscnt_r == 10'd500) begin
              amr_deb_r   <= 1'b0;
              amr_armed_r <= 1'b1;
              amr_scan_r  <= '0;
            end else begin
              amr_mscnt_r <= amr_mscnt_r + 10'd1;
            end
          end
          if (amr_armed_r) begin
            if (32'(amr_scan_r) >= AMR_NR_C) begin
              amr_armed_r <= 1'b0;
            end else if (|(amr_dirty_r & amr_rmask_w)) begin
              amr_fails_r <= 2'd0;
              amr_scan_r  <= '0;
              amr_st_r    <= AS_WLAT;
            end else begin
              amr_scan_r <= amr_scan_r + 1'b1;
              amr_r_r    <= (32'(amr_r_r) >= AMR_NR_C - 1) ? '0 : amr_r_r + AMR_RW_C'(1);
            end
          end
        end
        AS_WLAT: begin
          //! one clock with no edit transaction open: the set a completed
          //! command left; a change on this clock taints it (above)
          if (!amap_edit_txn_active_r && !pp_amap_edit_req_w) begin
            amr_li_r    <= amr_li_live_w;
            amr_lo_r    <= amr_lo_live_w;
            amr_taint_r <= amr_set_r_w;
            amr_gk_r    <= 8'd0;
            amr_eu_r    <= 1'b1;
            amr_bi_r    <= 11'd0;
            amr_crc_r   <= 16'hFFFF;
            amr_st_r    <= AS_WCRC;
          end
        end
        AS_WCRC: begin
          //! the crc over the header without its crc and the payload
          amr_crc_r <= amr_crc_nx_w;
          if (amr_bi_r == 11'd5) begin
            amr_bi_r <= 11'd8;
          end else if (amr_bi_r == amr_plen_b_w + 11'd7) begin
            amr_bi_r <= 11'd0;
            amr_req_r <= 1'b1;
            amr_we_r  <= 1'b1;
            amr_st_r  <= AS_WREQ;
          end else begin
            amr_bi_r <= amr_bi_r + 11'd1;
          end
          if ((amr_bi_r == 11'd5) || ((amr_bi_r >= 11'd8) && (amr_bi_r[2:0] == 3'd7))) begin
            //! the next entry: the next mapping in key order, else UNUSED
            amr_ek_r <= amr_nxt_k_w;
            amr_eu_r <= !amr_nxt_v_w;
            if (amr_nxt_v_w) amr_gk_r <= amr_nxt_k_w + 8'd1;
            else             amr_gk_r <= amr_keys_w;
          end
          if (amr_bi_r == amr_plen_b_w + 11'd7) begin
            amr_gk_r <= 8'd0;
            amr_eu_r <= 1'b1;
          end
        end
        AS_WREQ: begin
          if (mrec_gnt_w) begin
            amr_req_r <= 1'b0;
            amr_st_r  <= AS_WSTR;
          end else if (amr_expire_w) begin
            amr_req_r   <= 1'b0;
            amr_abort_r <= 1'b1;
            amr_st_r    <= AS_WBACK;
          end
        end
        AS_WSTR: begin
          if (mrec_wready_w) begin
            amr_bi_r <= amr_bi_r + 11'd1;
            if ((amr_bi_r == 11'd7) || ((amr_bi_r >= 11'd8) && (amr_bi_r[2:0] == 3'd7))) begin
              amr_ek_r <= amr_nxt_k_w;
              amr_eu_r <= !amr_nxt_v_w;
              if (amr_nxt_v_w) amr_gk_r <= amr_nxt_k_w + 8'd1;
              else             amr_gk_r <= amr_keys_w;
            end
            if (amr_bi_r == amr_plen_b_w + 11'd7) amr_st_r <= AS_WWAIT;
          end
          if (mrec_err_w || amr_expire_w) begin
            amr_abort_r <= amr_expire_w;
            amr_st_r    <= AS_WBACK;
          end
        end
        AS_WWAIT: begin
          if (mrec_done_w) begin
            //! the backend holds the record from this done (D3 7.1); an
            //! untainted write clears it, a change on this edge wins
            if (!amr_taint_r && !amr_set_r_w)
              amr_dirty_r <= (amr_dirty_r | amr_set_w) & ~amr_rmask_w;
            amr_r_r  <= (32'(amr_r_r) >= AMR_NR_C - 1) ? '0 : amr_r_r + AMR_RW_C'(1);
            amr_st_r <= AS_SVC;
          end else if (mrec_err_w || amr_expire_w) begin
            amr_abort_r <= amr_expire_w;
            amr_st_r    <= AS_WBACK;
          end
        end
        AS_WBACK: begin
          //! a failed attempt (DR2c): the third gives the record up with
          //! the alarm, the first two wait 500 ms and relatch
          if (amr_fails_r == 2'd2) begin
            if (!amr_set_r_w)
              amr_dirty_r <= (amr_dirty_r | amr_set_w) & ~amr_rmask_w;
            amr_alarm_r <= 1'b1;
            amr_r_r  <= (32'(amr_r_r) >= AMR_NR_C - 1) ? '0 : amr_r_r + AMR_RW_C'(1);
            amr_st_r <= AS_SVC;
          end else begin
            amr_fails_r <= amr_fails_r + 2'd1;
            amr_mscnt_r <= 10'd0;
            amr_st_r    <= AS_WBWAIT;
          end
        end
        AS_WBWAIT: begin
          //! at least 500 ms after the failure, holding neither the face nor
          //! the port, then a fresh latch
          if (amr_tick_r) begin
            if (amr_mscnt_r == 10'd500) amr_st_r <= AS_WLAT;
            else amr_mscnt_r <= amr_mscnt_r + 10'd1;
          end
        end
        default: amr_st_r <= AS_SVC;
      endcase
    end
  end : amr_fsm
endmodule
`default_nettype wire
