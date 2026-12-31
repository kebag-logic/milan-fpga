`default_nettype none
// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_chan_maps: the channel maps of the entity. They say which channel of which stream plays on which cluster of a
// Stream Port, and which cluster feeds which channel of a talker (IEEE 1722.1-2021 7.4.44 to 7.4.46).
//
// A map lives in two places: here, where it can be read back and checked, and in the map RAM of a crossbar, where the
// sound follows it. The input maps are here in full (amap_in_store_r). Of an output map only the owner and its cluster
// are here; its word is read back from the capture crossbar (cmap_flat_w).
//
// Four writers, one at a time:
//   the power-on walk    from the reset until the processor's restore has ended, and one pass more
//   the saved maps       after it, all-fabric build only: KL_map_records, through the edit face. If its restore fails,
//                        the power-on maps come back
//   a controller's edit  waits for the two above, then checks a whole command before it writes any of it
//   software's write     the register window 0x900. Refused while one of the others is at work, and while a controller
//                        holds the entity's lock (cfg_chmap_take_w)
// All four reach the crossbars' RAMs through o_render_wr and o_capture_wr. A word of the last two is in the RAM one
// clock after it is in the store.
//
// Clock and reset: axis_clk; axis_resetn, asynchronous, active low. The reset gives the stores the power-on maps:
// channel c of each stream on cluster c of its own port, as far as the stream's default format and the port have both.
// INPUT_LOOPBACK_P adds the loopback clusters.
//
// The two builds: with CTRL_SPLIT_P = 0 KL_map_records keeps the maps over a power cycle. With 1 the firmware does,
// that module is not built, and the outputs of its face are 0.
//
// Above 600 lines, because one block (amap_edit_commit) holds the stores for all writers, and the check of a command
// reads them in the same clock. A cut between check and stores would make a port of every map and every claim.
//
// None of the parameters has a default, so an instance names each one. A port has the name of its net in
// milan_datapath, except the struct ports, which are taken apart once, below the port list.
// How it works: doc/KL_chan_maps.md.
module KL_chan_maps import KL_mbx_pkg::*, KL_map_pkg::*; #(
  parameter int          N_STREAMS,
  parameter int          CTRL_SPLIT_P,
  parameter int          INPUT_LOOPBACK_P,
  parameter int          INPUT_LOOP_FIRST_C,
  parameter int          ACMP_SINKS_C,
  parameter int          ACMP_SRC_C,
  parameter int          ADP_TALKER_SRC_C,
  parameter int          AMR_RS_TMO_MS_P,
  parameter int          AMR_RS_AGG_MS_P,
  parameter int          AMR_MEM_TMO_MS_P,
  parameter int          ADP_DMAP_IN_KEYS_C,
  parameter int          ADP_DMAP_IN_PAGE_C,
  parameter int          ADP_DMAP_IN_NPORTS_C,
  parameter int          ADP_DMAP_IN_NSTRIN_C,
  parameter int          ADP_DMAP_OUT_NPORTS_C,
  parameter int          ADP_DMAP_OUT_NSRC_C,
  parameter int          ADP_STRIN_NFMT_C,
  parameter int          ADP_STROUT_NFMT_C,
  parameter logic [63:0] ADP_DMAP_IN_MASK_C,
  parameter logic [63:0] ADP_DMAP_OUT_MASK_C,
  parameter logic  [6:0] ADP_DMAP_IN_PBASE_C [0:ADP_DMAP_IN_NPORTS_C-1],
  parameter logic  [6:0] ADP_DMAP_IN_PCLS_C [0:ADP_DMAP_IN_NPORTS_C-1],
  parameter logic  [6:0] ADP_DMAP_IN_PNMAPS_C [0:ADP_DMAP_IN_NPORTS_C-1],
  parameter logic  [6:0] ADP_DMAP_IN_RPHYS_C [0:ADP_DMAP_IN_KEYS_C-1],
  parameter logic        ADP_DMAP_IN_SAAF_C [0:ADP_DMAP_IN_NSTRIN_C-1],
  parameter logic  [9:0] ADP_DMAP_IN_SCH_C [0:ADP_DMAP_IN_NSTRIN_C-1],
  parameter logic  [6:0] ADP_DMAP_OUT_PCLS_C [0:ADP_DMAP_OUT_NPORTS_C-1],
  parameter logic  [7:0] ADP_DMAP_OUT_PCBASE_C [0:ADP_DMAP_OUT_NPORTS_C-1],
  parameter logic  [9:0] ADP_DMAP_OUT_SCH_C [0:ADP_DMAP_OUT_NPORTS_C-1],
  parameter logic [12:0] ADP_DMAP_OUT_CSRC_C [0:ADP_DMAP_OUT_NSRC_C-1],
  parameter logic [63:0] ADP_STRIN_FMT_C [0:ADP_STRIN_NFMT_C-1],
  parameter logic [63:0] ADP_STROUT_FMT_C [0:ADP_STROUT_NFMT_C-1]
) (
  //! the datapath's stream clock and its active-low reset
  input  wire                                                  axis_clk,
  input  wire                                                  axis_resetn,
  //! GET_AUDIO_MAP: the question, and its answer
  input  wire mbx_amap_dp_req_t                                i_amap_req,
  output wire mbx_amap_dp_ans_t                                o_amap_ans,
  //! ADD_AUDIO_MAPPINGS and REMOVE_AUDIO_MAPPINGS: one step of a transaction, and its answer. Nothing reads q.value
  input  wire mbx_edit_dp_req_t                                i_edit_req,
  output wire mbx_edit_dp_ans_t                                o_edit_ans,
  //! software's write to a map, register window 0x900
  input  wire map_csr_wr_t                                     i_csr_wr,
  //! one write to the map RAM of the render crossbar, and of the capture crossbar
  output wire map_render_wr_t                                  o_render_wr,
  output wire map_capture_wr_t                                 o_capture_wr,
  //! one clock: an edit changed a map, whoever asked for it but KL_map_records' restore
  output wire                                                  amap_edit_live_wr_p,
  //! a controller holds the entity's lock: software's writes do nothing
  input  wire                                                  aecp_locked,
  //! the capture crossbar's words, which are the output maps
  input  wire [N_STREAMS*8*13-1:0]                             cmap_flat_w,
  //! which talkers send
  input  wire [ACMP_SRC_C-1:0]                                 tkd_streaming_w,
  //! the format that each stream has now, and whether one is set
  input  wire [ACMP_SINKS_C-1:0]                               pp_aecp_fmt_in_v_w,
  input  wire [ACMP_SINKS_C*64-1:0]                            pp_aecp_fmt_in_w,
  input  wire [ACMP_SRC_C-1:0]                                 pp_aecp_fmt_out_v_w,
  input  wire [ACMP_SRC_C*64-1:0]                              pp_aecp_fmt_out_w,
  //! the input maps
  output logic [ADP_DMAP_IN_KEYS_C*8-1:0]                      amap_in_store_r,
  //! talkers that an open transaction keeps from starting
  output logic [N_STREAMS-1:0]                                 amap_edit_out_resv_r,
  //! INPUT_LOOPBACK_P only: an input map changed in the clock before
  output wire                                                  input_loop_invalidate_w,
  //! how the processor's own restore stands; the firmware's in the split build. done or closed ends the power-on walk
  input  wire                                                  pp_restore_busy_w,
  input  wire                                                  pp_restore_done_w,
  input  wire                                                  pp_restore_fail_w,
  input  wire                                                  pp_restore_blank_w,
  input  wire                                                  pp_restore_closed_w,
  //! PP_STAT's bits for both restores together
  output wire                                                  pp_stat_busy_w,
  output wire                                                  pp_stat_done_w,
  output wire                                                  pp_stat_fail_w,
  output wire                                                  pp_stat_blank_w,
  //! the saved maps, all-fabric build only: these go when KL_map_records goes. In the split build the outputs are 0
  input  wire                                                  amr_tick_r,       //! one clock in each millisecond
  //! go: software has started the processor's restore. rb: the settings went back to their defaults after an error.
  //! cause: why the restore of the settings failed, 0 when it did not
  input  wire                                                  pp_restore_go_w,
  input  wire                                                  pp_restore_rb_w,
  input  wire [2:0]                                            pp_rs_cause_w,
  //! hold: from the reset to the end of the maps' restore. run: the part of it after the processor's own restore
  output wire                                                  amr_rs_hold_r,
  output wire                                                  amr_rs_run_w,
  //! a record on its way to the saved-state memory or from it, through KL_pp_shadow
  output wire                                                  amr_req_r,
  output wire                                                  amr_we_r,
  output wire                                                  amr_abort_r,
  output wire [7:0]                                            amr_rid_w,
  output wire [15:0]                                           amr_plen_w,
  output wire                                                  amr_wvalid_w,
  output wire [7:0]                                            amr_fbyte_w,
  output wire                                                  amr_rready_w,
  input  wire                                                  mrec_gnt_w,
  input  wire                                                  mrec_wready_w,
  input  wire                                                  mrec_rvalid_w,
  input  wire [7:0]                                            mrec_rdata_w,
  input  wire                                                  mrec_done_w,
  input  wire                                                  mrec_err_w,
  //! ports whose change is not saved yet, and a record given up
  output wire [ADP_DMAP_IN_NPORTS_C+ADP_DMAP_OUT_NPORTS_C-1:0] amr_dirty_r,
  output wire                                                  amr_alarm_r
);
  // ---- the struct ports, taken apart ----
  wire        pp_amap_req_w        = i_amap_req.req;
  wire [15:0] pp_amap_desc_type_w  = i_amap_req.q.desc_type;
  wire [15:0] pp_amap_desc_index_w = i_amap_req.q.desc_index;
  wire [15:0] pp_amap_map_index_w  = i_amap_req.q.map_index;
  wire  [1:0] pp_amap_sel_w        = i_amap_req.q.sel;
  wire  [7:0] pp_amap_rec_w        = i_amap_req.q.rec;
  wire [63:0] pp_amap_data_w;
  wire        pp_amap_wait_w;
  assign o_amap_ans.waiting = pp_amap_wait_w;
  assign o_amap_ans.data    = pp_amap_data_w;

  wire        ppo_amap_edit_req_w        = i_edit_req.req;
  wire  [2:0] ppo_amap_edit_phase_w      = i_edit_req.q.phase;
  wire        ppo_amap_edit_remove_w     = i_edit_req.q.remove;
  wire [15:0] ppo_amap_edit_desc_type_w  = i_edit_req.q.desc_type;
  wire [15:0] ppo_amap_edit_desc_index_w = i_edit_req.q.desc_index;
  wire [15:0] ppo_amap_edit_count_w      = i_edit_req.q.count;
  wire  [7:0] ppo_amap_edit_rec_w        = i_edit_req.q.rec;
  wire [63:0] ppo_amap_edit_record_w     = i_edit_req.q.record;
  logic [63:0] pp_amap_edit_data_w;
  wire        pp_amap_edit_wait_w;
  assign o_edit_ans.waiting = pp_amap_edit_wait_w;
  assign o_edit_ans.data    = pp_amap_edit_data_w;

  wire        cfg_chmap_wr_en   = i_csr_wr.en;
  wire        cfg_chmap_wr_side = i_csr_wr.side;
  wire  [5:0] cfg_chmap_wr_addr = i_csr_wr.addr;
  wire [15:0] cfg_chmap_wr_data = i_csr_wr.data;

  //! the writes to the crossbars' map RAMs, from the block amap_edit_commit
  logic        amap_edit_iwr_p_r;
  logic  [5:0] amap_edit_iwr_addr_r;
  logic  [7:0] amap_edit_iwr_word_r;
  assign o_render_wr.p    = amap_edit_iwr_p_r;
  assign o_render_wr.addr = amap_edit_iwr_addr_r;
  assign o_render_wr.word = amap_edit_iwr_word_r;
  logic        amap_edit_owr_p_r;
  logic  [5:0] amap_edit_owr_slot_r;
  logic [12:0] amap_edit_owr_word_r;
  assign o_capture_wr.p    = amap_edit_owr_p_r;
  assign o_capture_wr.slot = amap_edit_owr_slot_r;
  assign o_capture_wr.word = amap_edit_owr_word_r;

  logic amap_edit_txn_active_r;
  //! 1 from the reset until the maps have their boot values: the register window cannot write then (amap_boot_walk,
  //! #658)
  logic amap_boot_busy_w;

  //! 1: AECP can change the maps of that side, inputs or outputs, in this build. Constants; milan_datapath has the
  //! same two lines for the crossbars and the registers, so change both
  wire aecp_dmap_dyn_w  = |ADP_DMAP_IN_MASK_C;
  wire aecp_odmap_dyn_w = |ADP_DMAP_OUT_MASK_C;

  //! read only so that lint does not report them: nothing uses the edit's value
  wire unused_edit_value_w = ^i_edit_req.q.value;
  if (CTRL_SPLIT_P != 0) begin : g_sp_unused_restore
    //! the split build has no KL_map_records, which reads these
    wire unused_restore_w = ^{amr_tick_r, pp_restore_go_w, pp_restore_rb_w, pp_rs_cause_w};
  end

  //! ADD_AUDIO_MAPPINGS and REMOVE_AUDIO_MAPPINGS. The processor drives the ppo_ signals, and the server below reads
  //! the pp_ ones. While the restore of the saved maps has the face (amr_own_r), those come from it, and the processor
  //! waits. So a saved map passes the same checks as one from a controller (#637).
  wire        pp_amap_edit_req_w;
  wire  [2:0] pp_amap_edit_phase_w;
  wire        pp_amap_edit_remove_w;
  wire [15:0] pp_amap_edit_desc_type_w, pp_amap_edit_desc_index_w;
  wire [15:0] pp_amap_edit_count_w;
  wire  [7:0] pp_amap_edit_rec_w;
  wire [63:0] pp_amap_edit_record_w;
  //! the restore's side, from KL_map_records
  logic        amr_own_r;
  //! for one cycle, every map goes back to its reset value
  logic        amr_rb_r;
  logic        amr_ed_req_r;
  logic  [2:0] amr_ed_phase_r;
  logic        amr_ed_remove_r;
  logic [15:0] amr_ed_type_r, amr_ed_index_r, amr_ed_count_r;
  logic  [7:0] amr_ed_rec_r;
  logic [63:0] amr_ed_record_r;
  assign pp_amap_edit_req_w    = amr_own_r ? amr_ed_req_r : ppo_amap_edit_req_w;
  assign pp_amap_edit_phase_w  = amr_own_r ? amr_ed_phase_r : ppo_amap_edit_phase_w;
  assign pp_amap_edit_remove_w = amr_own_r ? amr_ed_remove_r : ppo_amap_edit_remove_w;
  assign pp_amap_edit_desc_type_w  = amr_own_r ? amr_ed_type_r
                                               : ppo_amap_edit_desc_type_w;
  assign pp_amap_edit_desc_index_w = amr_own_r ? amr_ed_index_r
                                               : ppo_amap_edit_desc_index_w;
  assign pp_amap_edit_count_w  = amr_own_r ? amr_ed_count_r : ppo_amap_edit_count_w;
  assign pp_amap_edit_rec_w    = amr_own_r ? amr_ed_rec_r : ppo_amap_edit_rec_w;
  assign pp_amap_edit_record_w = amr_own_r ? amr_ed_record_r : ppo_amap_edit_record_w;

  // ---- the channel maps, and GET_AUDIO_MAP ----
  //! A mapping joins one channel of a stream to one cluster of a Stream Port (IEEE 1722.1-2021 7.4.44). The input maps
  //! are amap_in_store_r. The output maps are the capture crossbar's words (cmap_flat_w) with their owners, amap_out_*.
  //!
  //! amap_in_store_r has one byte for each input cluster of the entity, at its port's first cluster (PBASE) plus its
  //! number in the port: [7] mapped, [6] 0 for a stream, [5:3] the stream, [2:0] its channel. An entry with [6] set
  //! reads as not mapped. Every cluster has one channel, number 0. The render crossbar's RAM holds a copy, for the
  //! clusters that it renders (ADP_DMAP_IN_RPHYS_C).
  //!
  //! The sizes come from the entity's shape. The processor looks for the port in the entity's descriptors first, so a
  //! port that is not there never gets this far.
  localparam int AMAP_IN_PORTS_C = ADP_DMAP_IN_NPORTS_C;
  localparam int AMAP_IN_KEYS_C  = ADP_DMAP_IN_KEYS_C;
  localparam int AMAP_IN_KEY_W_C = (AMAP_IN_KEYS_C <= 2)
                                  ? 1 : $clog2(AMAP_IN_KEYS_C);
  localparam logic [15:0] DESC_STREAM_PORT_IN_C = 16'h000E;  //! Table 7-1

  localparam int AMAP_OUT_KEYS_C = N_STREAMS * 8;
  localparam int AMAP_OUT_KEY_W_C = (AMAP_OUT_KEYS_C <= 2)
                                   ? 1 : $clog2(AMAP_OUT_KEYS_C);
  localparam int AMAP_OUT_PORTS_C = ADP_DMAP_OUT_NPORTS_C;
  localparam logic [15:0] DESC_STREAM_PORT_OUT_C = 16'h000F;

  //! Each place of the output maps, one for each channel of each stream: mapped or not, the port that owns it, and the
  //! cluster's number in that port. Only the bits that such a number can have are stored (#1316). An owner is a port, or
  //! a stream when software or the power-on maps wrote the place. A cluster is one that its port has: an edit with
  //! another one is refused. In the split build that relies on the window's steady fields (g_sp_amap_enc below, #927).
  function automatic int amap_out_clusters_max();
    int m;
    m = 2;  // one bit at least
    for (int p = 0; p < AMAP_OUT_PORTS_C; p++)
      if (32'(ADP_DMAP_OUT_PCLS_C[p]) > m) m = 32'(ADP_DMAP_OUT_PCLS_C[p]);
    return m;
  endfunction
  localparam int AMAP_OUT_OWNERS_C    = (N_STREAMS > AMAP_OUT_PORTS_C) ? N_STREAMS : AMAP_OUT_PORTS_C;
  localparam int AMAP_OUT_OWNER_W_C   = (AMAP_OUT_OWNERS_C <= 2) ? 1 : $clog2(AMAP_OUT_OWNERS_C);
  localparam int AMAP_OUT_CLUSTER_W_C = $clog2(amap_out_clusters_max());
  if ((N_STREAMS > 2**AMAP_OUT_OWNER_W_C) || (AMAP_OUT_PORTS_C > 2**AMAP_OUT_OWNER_W_C)) begin : g_amap_owner_check
    $error("KL_chan_maps: %0d bits do not hold every owner of an output map's place", AMAP_OUT_OWNER_W_C);
  end
  for (genvar gp = 0; gp < AMAP_OUT_PORTS_C; gp++) begin : g_amap_cluster_check
    if (32'(ADP_DMAP_OUT_PCLS_C[gp]) > 2**AMAP_OUT_CLUSTER_W_C) begin : g_too_narrow
      $error("KL_chan_maps: %0d bits do not hold every cluster of output port %0d", AMAP_OUT_CLUSTER_W_C, gp);
    end
  end

  logic [AMAP_OUT_KEYS_C-1:0]                      amap_out_owner_v_r;
  logic [AMAP_OUT_KEYS_C*AMAP_OUT_OWNER_W_C-1:0]   amap_out_owner_r;
  logic [AMAP_OUT_KEYS_C*AMAP_OUT_CLUSTER_W_C-1:0] amap_out_cluster_r;
  //! the same owners and clusters as the 16-bit numbers of a command, for every reader, benches too
  wire [AMAP_OUT_KEYS_C*16-1:0] amap_out_owner_w;
  wire [AMAP_OUT_KEYS_C*16-1:0] amap_out_cluster_w;
  for (genvar gk = 0; gk < AMAP_OUT_KEYS_C; gk++) begin : g_amap_out_numbers
    assign amap_out_owner_w[gk*16 +: 16]   = 16'(amap_out_owner_r[gk*AMAP_OUT_OWNER_W_C +: AMAP_OUT_OWNER_W_C]);
    assign amap_out_cluster_w[gk*16 +: 16] = 16'(amap_out_cluster_r[gk*AMAP_OUT_CLUSTER_W_C +: AMAP_OUT_CLUSTER_W_C]);
  end : g_amap_out_numbers

  //! Which cluster of the port a capture word means, for a word that software writes over the CSR; top bit: found. The
  //! first match in the port's table counts. A source that this build does not have has bit 12 clear, and matches
  //! nothing.
  function automatic logic [AMAP_OUT_CLUSTER_W_C:0] amap_out_cluster(
      input logic [12:0] e, input logic [15:0] port_i);
    logic [AMAP_OUT_CLUSTER_W_C:0] r;
    begin
      r = '0;
      for (int p = 0; p < AMAP_OUT_PORTS_C; p++) begin
        if (port_i == 16'(p)) begin
          for (int c = 0; c < ADP_DMAP_OUT_NSRC_C; c++) begin
            if (!r[AMAP_OUT_CLUSTER_W_C]
                && (c >= 32'(ADP_DMAP_OUT_PCBASE_C[p]))
                && (c < (32'(ADP_DMAP_OUT_PCBASE_C[p])
                         + 32'(ADP_DMAP_OUT_PCLS_C[p])))
                && e[12] && (ADP_DMAP_OUT_CSRC_C[c] == e))
              r = {1'b1, AMAP_OUT_CLUSTER_W_C'(c - 32'(ADP_DMAP_OUT_PCBASE_C[p]))};
          end
        end
      end
      amap_out_cluster = r;
    end
  endfunction

  KL_map_query #(
      .AMAP_IN_PORTS_C        (AMAP_IN_PORTS_C),
      .AMAP_IN_KEYS_C         (AMAP_IN_KEYS_C),
      .AMAP_OUT_PORTS_C       (AMAP_OUT_PORTS_C),
      .AMAP_OUT_KEYS_C        (AMAP_OUT_KEYS_C),
      .AMAP_OUT_KEY_W_C       (AMAP_OUT_KEY_W_C),
      .DESC_STREAM_PORT_IN_C  (DESC_STREAM_PORT_IN_C),
      .DESC_STREAM_PORT_OUT_C (DESC_STREAM_PORT_OUT_C),
      .ADP_DMAP_IN_PAGE_C     (ADP_DMAP_IN_PAGE_C),
      .ADP_DMAP_IN_MASK_C     (ADP_DMAP_IN_MASK_C),
      .ADP_DMAP_OUT_MASK_C    (ADP_DMAP_OUT_MASK_C),
      .ADP_DMAP_IN_PBASE_C    (ADP_DMAP_IN_PBASE_C),
      .ADP_DMAP_IN_PCLS_C     (ADP_DMAP_IN_PCLS_C),
      .ADP_DMAP_IN_PNMAPS_C   (ADP_DMAP_IN_PNMAPS_C),
      .ADP_DMAP_OUT_PCLS_C    (ADP_DMAP_OUT_PCLS_C)
    ) u_map_query (
      .axis_clk             (axis_clk),
      .axis_resetn          (axis_resetn),
      .pp_amap_req_w        (pp_amap_req_w),
      .pp_amap_desc_type_w  (pp_amap_desc_type_w),
      .pp_amap_desc_index_w (pp_amap_desc_index_w),
      .pp_amap_map_index_w  (pp_amap_map_index_w),
      .pp_amap_sel_w        (pp_amap_sel_w),
      .pp_amap_rec_w        (pp_amap_rec_w),
      .pp_amap_data_w       (pp_amap_data_w),
      .pp_amap_wait_w       (pp_amap_wait_w),
      .amap_in_store_r      (amap_in_store_r),
      .amap_out_owner_v_r   (amap_out_owner_v_r),
      .amap_out_owner_r     (amap_out_owner_w),
      .amap_out_cluster_r   (amap_out_cluster_w),
      .amr_rs_hold_r        (amr_rs_hold_r)
    );

  // ---- ADD_AUDIO_MAPPINGS and REMOVE_AUDIO_MAPPINGS ----
  //! One command is one transaction on the edit face, in phases:
  //!   0  open
  //!   4  judge one mapping
  //!   1  all have passed: is none of the command's output streams sending? If so, keep them from starting
  //!   5  write one mapping
  //!   2  finish, and answer whether a map changed
  //!   3  give up
  //! Nothing is written before every mapping has passed. A mapping that passes leaves a claim, the value that its place
  //! will have, and the command's later mappings are judged against it: two that want different values in one place are
  //! refused, and a REMOVE may name a mapping twice.
  //!
  //! While a transaction is open, software's map writes over the CSR do nothing, so no map changes between the check
  //! and the write. The face waits only for the power-on maps and for the restore of the saved ones. When both have
  //! ended they do not start again, so a command never waits between two writes. If the processor's restore never
  //! ends, the face waits until the next reset.
  logic        amap_edit_seen_r;
  logic  [2:0] amap_edit_seen_phase_r;
  logic  [7:0] amap_edit_seen_rec_r;
  logic        amap_edit_remove_r;
  logic [15:0] amap_edit_type_r, amap_edit_index_r, amap_edit_count_r;
  logic        amap_edit_changed_r;
  logic [AMAP_IN_KEYS_C-1:0] amap_edit_iclaim_v_r;
  logic [AMAP_IN_KEYS_C*8-1:0] amap_edit_iclaim_word_r;
  logic [AMAP_IN_KEYS_C*8-1:0] amap_edit_iclaim_expect_r;
  logic [N_STREAMS*8-1:0] amap_edit_oclaim_v_r;
  //! Arrays, not one long vector: as a vector, synthesis made an enable for each word and bit (832 at 8x8, 3,300 LUTs).
  //! The words come from ADP_DMAP_OUT_CSRC_C: a bit that is 0 in the whole table needs no register (4 of 13 at 8x8).
  logic [12:0] amap_edit_oclaim_word_r [N_STREAMS*8];
  logic [12:0] amap_edit_oclaim_expect_r [N_STREAMS*8];
  logic [AMAP_OUT_KEYS_C*AMAP_OUT_CLUSTER_W_C-1:0] amap_edit_oclaim_cluster_r;
  wire [N_STREAMS-1:0] amap_edit_out_claim_stream_w;
  for (genvar ar = 0; ar < N_STREAMS; ar++) begin : g_amap_edit_resv
    assign amap_edit_out_claim_stream_w[ar] =
        |amap_edit_oclaim_v_r[ar*8 +: 8];
  end

  wire [15:0] amap_edit_si_w = pp_amap_edit_record_w[63:48];
  wire [15:0] amap_edit_sc_w = pp_amap_edit_record_w[47:32];
  wire [15:0] amap_edit_co_w = pp_amap_edit_record_w[31:16];
  wire [15:0] amap_edit_cc_w = pp_amap_edit_record_w[15:0];

  //! The capture word of one cluster of a port; [13] = the port has that cluster. Bit 12 is 0 if this build does not
  //! have the source: the mapping is stored and reads back all the same.
  function automatic logic [13:0] amap_edit_out_encode(
      input logic [15:0] off_i, input logic [15:0] port_i);
    logic [13:0] r;
    begin
      r = 14'd0;
      for (int p = 0; p < AMAP_OUT_PORTS_C; p++) begin
        if ((port_i == 16'(p))
            && (32'(off_i) < 32'(ADP_DMAP_OUT_PCLS_C[p]))) begin
          for (int c = 0; c < ADP_DMAP_OUT_NSRC_C; c++) begin
            if (c == (32'(ADP_DMAP_OUT_PCBASE_C[p]) + 32'(off_i)))
              r = {1'b1, ADP_DMAP_OUT_CSRC_C[c]};
          end
        end
      end
      amap_edit_out_encode = r;
    end
  endfunction

  logic        amap_edit_context_w, amap_edit_dynamic_w;
  logic        amap_edit_commit_ok_w;
  logic        amap_edit_accept_w, amap_edit_in_key_v_w, amap_edit_out_key_v_w;
  logic [AMAP_IN_KEY_W_C-1:0]  amap_edit_in_key_w;
  logic [AMAP_OUT_KEY_W_C-1:0] amap_edit_out_key_w;
  logic  [7:0] amap_edit_in_word_w, amap_edit_in_live_w;
  logic [12:0] amap_edit_out_word_w, amap_edit_out_live_w;
  logic        amap_edit_out_owner_v_w;
  logic [15:0] amap_edit_out_owner_w;
  logic [15:0] amap_edit_out_cluster_w;
  logic [13:0] amap_edit_out_enc_w;

  //! The word depends on the request alone, and its search is the slowest part of judging a mapping (#927). The
  //! processor may raise req in the cycle in which the fields change, so there it is combinational. KL_mbx_cdc_window
  //! has the fields steady one clock before req, so the split build registers the word and loses no cycle.
  generate if (CTRL_SPLIT_P == 0) begin : g_af_amap_enc
    assign amap_edit_out_enc_w = amap_edit_out_encode(amap_edit_co_w,
                                                      pp_amap_edit_desc_index_w);
  end else begin : g_sp_amap_enc
    logic [13:0] enc_r;
    always_ff @(posedge axis_clk or negedge axis_resetn) begin : amap_edit_enc_reg
      if (!axis_resetn) enc_r <= 14'd0;
      else              enc_r <= amap_edit_out_encode(amap_edit_co_w,
                                                      pp_amap_edit_desc_index_w);
    end : amap_edit_enc_reg
    assign amap_edit_out_enc_w = enc_r;
  end endgenerate

  always_comb begin : amap_edit_validate
    int unsigned ikey_c, okey_c, ipbase_c, ipcls_c;
    logic [7:0] ibase_c, iexpect_c;
    logic [12:0] obase_c, oexpect_c;
    logic [15:0] obase_cluster_c;
    logic istream_ok_c, ostream_ok_c, ostreaming_c;
    logic iclaim_c, oclaim_c;

    pp_amap_edit_data_w = 64'd0;
    amap_edit_dynamic_w = 1'b0;
    amap_edit_context_w = amap_edit_txn_active_r
                          && (pp_amap_edit_remove_w == amap_edit_remove_r)
                          && (pp_amap_edit_desc_type_w == amap_edit_type_r)
                          && (pp_amap_edit_desc_index_w == amap_edit_index_r)
                          && (pp_amap_edit_count_w == amap_edit_count_r);
    amap_edit_commit_ok_w = amap_edit_context_w;
    if (pp_amap_edit_desc_type_w == DESC_STREAM_PORT_OUT_C) begin
      amap_edit_commit_ok_w = amap_edit_context_w
                              && (32'(pp_amap_edit_desc_index_w)
                                  < AMAP_OUT_PORTS_C);
      for (int k = 0; k < N_STREAMS*8; k++) begin
        if (amap_edit_oclaim_v_r[k]
            && tkd_streaming_w[k/8])
          amap_edit_commit_ok_w = 1'b0;
      end
    end
    amap_edit_accept_w = 1'b0;
    amap_edit_in_key_v_w = 1'b0;
    amap_edit_out_key_v_w = 1'b0;
    amap_edit_in_key_w = '0;
    amap_edit_out_key_w = '0;
    amap_edit_in_word_w = {1'b1, 1'b0, amap_edit_si_w[2:0],
                           amap_edit_sc_w[2:0]};
    amap_edit_out_word_w = amap_edit_out_enc_w[12:0];
    amap_edit_in_live_w = 8'd0;
    amap_edit_out_live_w = 13'd0;
    amap_edit_out_owner_v_w = 1'b0;
    amap_edit_out_owner_w = 16'd0;
    amap_edit_out_cluster_w = 16'd0;
    ikey_c = 0;
    okey_c = 0;
    ipbase_c = 0;
    ipcls_c = 0;
    ibase_c = 8'd0;
    iexpect_c = 8'd0;
    obase_c = 13'd0;
    oexpect_c = 13'd0;
    obase_cluster_c = 16'd0;
    istream_ok_c = 1'b0;
    ostream_ok_c = 1'b0;
    ostreaming_c = 1'b0;
    iclaim_c = 1'b0;
    oclaim_c = 1'b0;

    for (int p = 0; p < AMAP_IN_PORTS_C; p++) begin
      if (pp_amap_edit_desc_index_w == 16'(p)) begin
        ipbase_c = 32'(ADP_DMAP_IN_PBASE_C[p]);
        ipcls_c = 32'(ADP_DMAP_IN_PCLS_C[p]);
      end
    end
    //! A channel must exist in the build (SCH) and in the format that the stream has now (IEEE 1722.1-2021 7.4.45.2,
    //! #67). Without the second, a mapping could name a channel that an earlier SET_STREAM_FORMAT took away.
    for (int s = 0; s < ADP_DMAP_IN_NSTRIN_C; s++) begin
      if ((amap_edit_si_w == 16'(s)) && ADP_DMAP_IN_SAAF_C[s]
          && (32'(amap_edit_sc_w) < 32'(ADP_DMAP_IN_SCH_C[s]))
          && ((s >= ACMP_SINKS_C) || !pp_aecp_fmt_in_v_w[s]
              || (32'(amap_edit_sc_w)
                  < 32'(pp_aecp_fmt_in_w[64*s + 22 +: 10]))))
        istream_ok_c = 1'b1;
    end
    for (int s = 0; s < AMAP_OUT_PORTS_C; s++) begin
      if ((amap_edit_si_w == 16'(s))
          && (32'(amap_edit_sc_w) < 32'(ADP_DMAP_OUT_SCH_C[s]))
          && ((s >= ACMP_SRC_C) || !pp_aecp_fmt_out_v_w[s]
              || (32'(amap_edit_sc_w)
                  < 32'(pp_aecp_fmt_out_w[64*s + 22 +: 10]))))
        ostream_ok_c = 1'b1;
    end
    for (int s = 0; s < N_STREAMS; s++) begin
      if (amap_edit_si_w == 16'(s))
        ostreaming_c = tkd_streaming_w[s];
    end

    if ((pp_amap_edit_desc_type_w == DESC_STREAM_PORT_IN_C)
        && (32'(pp_amap_edit_desc_index_w) < AMAP_IN_PORTS_C)
        && (pp_amap_edit_desc_index_w < 16'd64)) begin
      amap_edit_dynamic_w =
          ADP_DMAP_IN_MASK_C[pp_amap_edit_desc_index_w[5:0]];
    end else if ((pp_amap_edit_desc_type_w == DESC_STREAM_PORT_OUT_C)
                 && (32'(pp_amap_edit_desc_index_w) < AMAP_OUT_PORTS_C)
                 && (pp_amap_edit_desc_index_w < 16'd64)) begin
      amap_edit_dynamic_w =
          ADP_DMAP_OUT_MASK_C[pp_amap_edit_desc_index_w[5:0]];
    end

    if ((pp_amap_edit_desc_type_w == DESC_STREAM_PORT_IN_C)
        && amap_edit_dynamic_w && (amap_edit_cc_w == 16'd0)
        && (32'(amap_edit_co_w) < ipcls_c)
        && istream_ok_c
        && (amap_edit_si_w < 16'd8) && (amap_edit_sc_w < 16'd8)) begin
      ikey_c = ipbase_c + 32'(amap_edit_co_w);
      if (ikey_c < AMAP_IN_KEYS_C) begin
        amap_edit_in_key_v_w = 1'b1;
        amap_edit_in_key_w = AMAP_IN_KEY_W_C'(ikey_c);
        amap_edit_in_live_w = amap_in_store_r[ikey_c*8 +: 8];
        iclaim_c = amap_edit_iclaim_v_r[ikey_c];
        ibase_c = iclaim_c ? amap_edit_iclaim_word_r[ikey_c*8 +: 8]
                           : amap_in_store_r[ikey_c*8 +: 8];
        iexpect_c = amap_edit_iclaim_expect_r[ikey_c*8 +: 8];
        if (!pp_amap_edit_remove_w)
          amap_edit_accept_w = iclaim_c
                               ? (ibase_c == amap_edit_in_word_w)
                               : (!ibase_c[7]
                                  || (ibase_c == amap_edit_in_word_w));
        else
          amap_edit_accept_w = iclaim_c
                               ? ((ibase_c == 8'd0)
                                  && (iexpect_c == amap_edit_in_word_w))
                               : (ibase_c == amap_edit_in_word_w);
      end
    end else if ((pp_amap_edit_desc_type_w == DESC_STREAM_PORT_OUT_C)
                 && amap_edit_dynamic_w && amap_edit_out_enc_w[13]
                 && (amap_edit_cc_w == 16'd0)
                 && (32'(amap_edit_si_w) < N_STREAMS)
                 && (amap_edit_sc_w < 16'd8) && ostream_ok_c) begin
      okey_c = 32'(amap_edit_si_w) * 8 + 32'(amap_edit_sc_w);
      if (okey_c < N_STREAMS*8) begin
        amap_edit_out_key_v_w = 1'b1;
        amap_edit_out_key_w = AMAP_OUT_KEY_W_C'(okey_c);
        amap_edit_out_live_w = cmap_flat_w[okey_c*13 +: 13];
        amap_edit_out_owner_v_w = amap_out_owner_v_r[okey_c];
        amap_edit_out_owner_w = amap_out_owner_w[okey_c*16 +: 16];
        amap_edit_out_cluster_w = amap_out_cluster_w[okey_c*16 +: 16];
        oclaim_c = amap_edit_oclaim_v_r[okey_c];
        obase_c = oclaim_c ? amap_edit_oclaim_word_r[okey_c]
                           : cmap_flat_w[okey_c*13 +: 13];
        obase_cluster_c = oclaim_c
                          ? 16'(amap_edit_oclaim_cluster_r[okey_c*AMAP_OUT_CLUSTER_W_C +: AMAP_OUT_CLUSTER_W_C])
                          : amap_out_cluster_w[okey_c*16 +: 16];
        oexpect_c = amap_edit_oclaim_expect_r[okey_c];
        if (!pp_amap_edit_remove_w)
          amap_edit_accept_w = !ostreaming_c
                               && (oclaim_c
                               ? ((obase_c == amap_edit_out_word_w)
                                  && (obase_cluster_c == amap_edit_co_w))
                               : (!amap_edit_out_owner_v_w
                                  || (amap_edit_out_owner_v_w
                                      && (amap_edit_out_owner_w
                                          == pp_amap_edit_desc_index_w)
                                      && (amap_edit_out_cluster_w
                                          == amap_edit_co_w)
                                      && (obase_c == amap_edit_out_word_w))));
        else
          amap_edit_accept_w = !ostreaming_c
                               && (oclaim_c
                               ? ((obase_c == 13'd0)
                                  && (oexpect_c == amap_edit_out_word_w)
                                  && (obase_cluster_c == amap_edit_co_w))
                               : (amap_edit_out_owner_v_w
                                  && (amap_edit_out_owner_w
                                      == pp_amap_edit_desc_index_w)
                                  && (amap_edit_out_cluster_w
                                      == amap_edit_co_w)
                                  && (obase_c == amap_edit_out_word_w)));
      end
    end

    unique case (pp_amap_edit_phase_w)
      3'd0: pp_amap_edit_data_w[0] = amap_edit_dynamic_w;
      3'd1: pp_amap_edit_data_w[0] = amap_edit_commit_ok_w;
      3'd2: pp_amap_edit_data_w[0] = amap_edit_context_w
                                            && amap_edit_changed_r;
      3'd3: pp_amap_edit_data_w[0] = 1'b1;
      3'd4: pp_amap_edit_data_w[0] = amap_edit_context_w
                                            && (pp_amap_edit_rec_w
                                                < amap_edit_count_r[7:0])
                                            && amap_edit_accept_w;
      3'd5: pp_amap_edit_data_w[0] = amap_edit_context_w;
      default: pp_amap_edit_data_w = 64'd0;
    endcase
  end : amap_edit_validate

  assign pp_amap_edit_wait_w = amap_boot_busy_w;

  //! A new step of the face: req rises, or the phase or the mapping's number changes while it stands.
  logic amap_edit_beat_w;
  logic amap_edit_in_change_w, amap_edit_out_change_w;
  assign amap_edit_beat_w = pp_amap_edit_req_w
                           && (!amap_edit_seen_r
                               || (amap_edit_seen_phase_r != pp_amap_edit_phase_w)
                               || (amap_edit_seen_rec_r != pp_amap_edit_rec_w));
  assign amap_edit_in_change_w = amap_edit_in_key_v_w
      && amap_edit_iclaim_v_r[amap_edit_in_key_w]
      && (amap_edit_in_live_w
          != amap_edit_iclaim_word_r[amap_edit_in_key_w*8 +: 8]);
  assign amap_edit_out_change_w = amap_edit_out_key_v_w
      && amap_edit_oclaim_v_r[amap_edit_out_key_w]
      && ((amap_edit_out_live_w
           != amap_edit_oclaim_word_r[amap_edit_out_key_w])
          || (amap_edit_out_owner_v_w != !amap_edit_remove_r)
          || (!amap_edit_remove_r
              && ((amap_edit_out_owner_w != amap_edit_index_r)
                  || (amap_edit_out_cluster_w
                      != 16'(amap_edit_oclaim_cluster_r[
                           amap_edit_out_key_w*AMAP_OUT_CLUSTER_W_C +: AMAP_OUT_CLUSTER_W_C])))));
  //! an edit changed a map. What KL_map_records restores does not count; what the split build's firmware replays does
  assign amap_edit_live_wr_p = axis_resetn && amap_edit_beat_w && !amr_own_r
      && (pp_amap_edit_phase_w == 3'd5) && amap_edit_context_w
      && (amap_edit_in_change_w || amap_edit_out_change_w);

  //! Software's write is taken or refused here, for the store and the crossbar together (#1330). When it is taken, the
  //! walk is over and no request stands, so nothing else fills amap_edit_iwr_* or amap_edit_owr_* in that clock.
  wire cfg_chmap_take_w = cfg_chmap_wr_en && !pp_amap_edit_req_w && !amap_edit_txn_active_r
      && !amap_boot_busy_w && !aecp_locked;
  wire cfg_chmap_in_w  = cfg_chmap_take_w && !cfg_chmap_wr_side && (32'(cfg_chmap_wr_addr) < AMAP_IN_KEYS_C);
  wire cfg_chmap_out_w = cfg_chmap_take_w && cfg_chmap_wr_side && (32'(cfg_chmap_wr_addr) < AMAP_OUT_KEYS_C);
  wire [AMAP_IN_KEY_W_C-1:0] cfg_chmap_in_key_w = AMAP_IN_KEY_W_C'(cfg_chmap_wr_addr);
  //! Its word has 16 bits (docs/CHANNEL_MAP_64.md). An input's place keeps {mapped, source, stream, channel} of them,
  //! an output's {enable, half, source, index}.
  wire  [7:0] cfg_rmap_entry_w = {cfg_chmap_wr_data[15], cfg_chmap_wr_data[12],
                                  cfg_chmap_wr_data[6:4], cfg_chmap_wr_data[2:0]};
  wire [12:0] cfg_cmap_entry_w = {cfg_chmap_wr_data[15], cfg_chmap_wr_data[8],
                                  cfg_chmap_wr_data[14:12], cfg_chmap_wr_data[7:4], cfg_chmap_wr_data[3:0]};
  wire [15:0] cfg_cmap_port_w = 16'(32'(cfg_chmap_wr_addr) / 8);
  wire [AMAP_OUT_CLUSTER_W_C:0] cfg_cmap_cluster_w = amap_out_cluster(cfg_cmap_entry_w,
                                                                     cfg_cmap_port_w);

  // ---- the maps at power-on (#658) ----
  //! At power-on, channel c of each stream maps to cluster c of its own port, as far as the stream, the port and the
  //! format have both. A controller could have added each of these mappings. They are the stores' reset value.
  //!
  //! amap_boot_r is 1 from the reset until the processor's restore has ended. Until then the stores follow the formats:
  //! if a restored format has fewer channels, the mappings of the missing ones go away (Milan v1.2 5.4.2.7). No
  //! controller can be registered yet, so nobody is told, and nothing is saved. A restore that never ends, or never
  //! starts, keeps the maps in this state until the next reset. In the split build the firmware reports that end
  //! (i_ctl_face.restore), so it must not wait for the maps first.
  //!
  //! amap_boot_walk copies the stores to the crossbars' RAMs, one place a cycle, over and over, and once more after
  //! that end. Meanwhile edits wait and software's map writes do nothing, so stores and RAMs agree before the first
  //! edit. The restore of the saved maps (KL_map_records) follows and holds both off in the same way.

  //! the channels of a stream's default format; 0 for a stream that is not there
  function automatic logic [9:0] amap_decl_ch(input logic out_i,
                                              input int s_i);
    logic [9:0] r;
    r = 10'd0;
    for (int k = 0; k < ADP_STRIN_NFMT_C; k++)
      if (!out_i && (k == s_i)) r = ADP_STRIN_FMT_C[k][31:22];
    for (int k = 0; k < ADP_STROUT_NFMT_C; k++)
      if (out_i && (k == s_i)) r = ADP_STROUT_FMT_C[k][31:22];
    return r;
  endfunction

  //! the input maps at power-on
  function automatic logic [AMAP_IN_KEYS_C*8-1:0] amap_in_image();
    logic [AMAP_IN_KEYS_C*8-1:0] r;
    r = '0;
    for (int p = 0; p < AMAP_IN_PORTS_C; p++)
      for (int c = 0; c < 8; c++)
        if (ADP_DMAP_IN_MASK_C[p] && (p < 8) && (p < ADP_DMAP_IN_NSTRIN_C)
            && ADP_DMAP_IN_SAAF_C[p]
            && (c < 32'(ADP_DMAP_IN_PCLS_C[p]))
            && (c < 32'(ADP_DMAP_IN_SCH_C[p]))
            && (c < 32'(amap_decl_ch(1'b0, p)))
            && ((32'(ADP_DMAP_IN_PBASE_C[p]) + c) < AMAP_IN_KEYS_C))
          r[(32'(ADP_DMAP_IN_PBASE_C[p]) + c)*8 +: 8] = {2'b10, 3'(p), 3'(c)};
    if (INPUT_LOOPBACK_P != 0)
      for (int p = 0; p < AMAP_IN_PORTS_C; p++)
        for (int c = 0; c < 8; c++)
          if ((INPUT_LOOP_FIRST_C + 8*p + c < AMAP_IN_KEYS_C)
              && (c < 32'(ADP_DMAP_IN_SCH_C[p]))
              && (c < 32'(amap_decl_ch(1'b0, p))))
            r[(INPUT_LOOP_FIRST_C + 8*p + c)*8 +: 8] = {2'b10, 3'(p), 3'(c)};
    return r;
  endfunction

  //! the output places that are mapped at power-on
  function automatic logic [AMAP_OUT_KEYS_C-1:0] amap_out_image();
    logic [AMAP_OUT_KEYS_C-1:0] r;
    r = '0;
    for (int p = 0; p < AMAP_OUT_PORTS_C; p++)
      for (int c = 0; c < 8; c++)
        if (ADP_DMAP_OUT_MASK_C[p] && (p < N_STREAMS)
            && (c < 32'(ADP_DMAP_OUT_PCLS_C[p]))
            && (c < 32'(ADP_DMAP_OUT_SCH_C[p]))
            && (c < 32'(amap_decl_ch(1'b1, p)))
            && ((32'(ADP_DMAP_OUT_PCBASE_C[p]) + c) < ADP_DMAP_OUT_NSRC_C))
          r[p*8 + c] = 1'b1;
    return r;
  endfunction

  //! their capture words
  function automatic logic [AMAP_OUT_KEYS_C*13-1:0] amap_out_words();
    logic [AMAP_OUT_KEYS_C*13-1:0] r;
    r = '0;
    for (int p = 0; p < AMAP_OUT_PORTS_C; p++)
      for (int c = 0; c < 8; c++)
        if ((p < N_STREAMS)
            && ((32'(ADP_DMAP_OUT_PCBASE_C[p]) + c) < ADP_DMAP_OUT_NSRC_C))
          r[(p*8 + c)*13 +: 13] =
              ADP_DMAP_OUT_CSRC_C[32'(ADP_DMAP_OUT_PCBASE_C[p]) + c];
    return r;
  endfunction

  localparam logic [AMAP_IN_KEYS_C*8-1:0] AMAP_IN_IMAGE_C = amap_in_image();
  localparam logic [AMAP_OUT_KEYS_C-1:0] AMAP_OUT_IMAGE_C = amap_out_image();
  localparam logic [AMAP_OUT_KEYS_C*13-1:0] AMAP_OUT_WORDS_C = amap_out_words();

  //! the port and the cluster of each mapped output place; 0 for the others
  function automatic logic [AMAP_OUT_KEYS_C*AMAP_OUT_OWNER_W_C-1:0] amap_out_owner_of(
      input logic [AMAP_OUT_KEYS_C-1:0] v_i);
    logic [AMAP_OUT_KEYS_C*AMAP_OUT_OWNER_W_C-1:0] r;
    for (int k = 0; k < AMAP_OUT_KEYS_C; k++)
      r[k*AMAP_OUT_OWNER_W_C +: AMAP_OUT_OWNER_W_C] = v_i[k] ? AMAP_OUT_OWNER_W_C'(k / 8) : '0;
    return r;
  endfunction
  function automatic logic [AMAP_OUT_KEYS_C*AMAP_OUT_CLUSTER_W_C-1:0] amap_out_cluster_of(
      input logic [AMAP_OUT_KEYS_C-1:0] v_i);
    logic [AMAP_OUT_KEYS_C*AMAP_OUT_CLUSTER_W_C-1:0] r;
    for (int k = 0; k < AMAP_OUT_KEYS_C; k++)
      r[k*AMAP_OUT_CLUSTER_W_C +: AMAP_OUT_CLUSTER_W_C] = v_i[k] ? AMAP_OUT_CLUSTER_W_C'(k % 8) : '0;
    return r;
  endfunction

  //! each stream's channels in the format that it has now
  logic [9:0] amap_in_ch_w  [AMAP_IN_PORTS_C];
  logic [9:0] amap_out_ch_w [N_STREAMS];
  always_comb begin : amap_boot_channels
    for (int s = 0; s < AMAP_IN_PORTS_C; s++) begin
      amap_in_ch_w[s] = amap_decl_ch(1'b0, s);
      if ((s < ACMP_SINKS_C) && pp_aecp_fmt_in_v_w[s])
        amap_in_ch_w[s] = pp_aecp_fmt_in_w[64*s + 22 +: 10];
    end
    for (int s = 0; s < N_STREAMS; s++) begin
      amap_out_ch_w[s] = amap_decl_ch(1'b1, s);
      if ((s < ACMP_SRC_C) && pp_aecp_fmt_out_v_w[s])
        amap_out_ch_w[s] = pp_aecp_fmt_out_w[64*s + 22 +: 10];
    end
  end : amap_boot_channels

  //! the power-on maps, less the channels that these formats do not have
  logic [AMAP_IN_KEYS_C*8-1:0] amap_in_boot_w;
  logic [AMAP_OUT_KEYS_C-1:0]  amap_out_boot_w;
  always_comb begin : amap_boot_clip
    amap_in_boot_w = '0;
    for (int k = 0; k < AMAP_IN_KEYS_C; k++)
      for (int s = 0; s < AMAP_IN_PORTS_C; s++)
        if (AMAP_IN_IMAGE_C[k*8 + 7]
            && (32'(AMAP_IN_IMAGE_C[k*8 + 3 +: 3]) == s)
            && (32'(AMAP_IN_IMAGE_C[k*8 +: 3]) < 32'(amap_in_ch_w[s])))
          amap_in_boot_w[k*8 +: 8] = AMAP_IN_IMAGE_C[k*8 +: 8];
    amap_out_boot_w = '0;
    for (int k = 0; k < AMAP_OUT_KEYS_C; k++)
      if (AMAP_OUT_IMAGE_C[k] && ((k % 8) < 32'(amap_out_ch_w[k / 8])))
        amap_out_boot_w[k] = 1'b1;
  end : amap_boot_clip

  //! The walk over the places: amap_boot_r until the restore's end, amap_boot_last_r for one more pass from 0, and
  //! amap_boot_drain_r for the cycle in which the last write reaches the RAM.
  localparam int AMAP_BOOT_KEYS_C = (AMAP_IN_KEYS_C > AMAP_OUT_KEYS_C)
                                  ? AMAP_IN_KEYS_C : AMAP_OUT_KEYS_C;
  localparam int AMAP_BOOT_KW_C = (AMAP_BOOT_KEYS_C <= 2)
                                ? 1 : $clog2(AMAP_BOOT_KEYS_C);
  logic                      amap_boot_r, amap_boot_last_r, amap_boot_drain_r;
  logic [AMAP_BOOT_KW_C-1:0] amap_boot_k_r;
  wire amap_boot_wrap_w = (32'(amap_boot_k_r) == AMAP_BOOT_KEYS_C - 1);
  wire amap_boot_wr_w   = amap_boot_r || amap_boot_last_r;
  //! edits wait for the walk, and then for the restore of the saved maps
  wire amap_sweep_busy_w = amap_boot_wr_w || amap_boot_drain_r;
  assign amap_boot_busy_w = amap_sweep_busy_w || amr_rs_hold_r;

  always_ff @(posedge axis_clk or negedge axis_resetn) begin : amap_boot_walk
    if (!axis_resetn) begin
      amap_boot_r       <= 1'b1;
      amap_boot_last_r  <= 1'b0;
      amap_boot_drain_r <= 1'b0;
      amap_boot_k_r     <= '0;
    end else begin
      amap_boot_drain_r <= amap_boot_last_r && amap_boot_wrap_w;
      if (amap_boot_r && (pp_restore_done_w || pp_restore_closed_w)) begin
        amap_boot_r      <= 1'b0;
        amap_boot_last_r <= 1'b1;
        amap_boot_k_r    <= '0;
      end else if (amr_rb_r) begin
        //! the stores go back to the power-on maps in this cycle (#637), so one more pass takes them to the RAMs
        amap_boot_k_r    <= '0;
        amap_boot_last_r <= amr_rb_r;
      end else if (amap_boot_wr_w) begin
        amap_boot_k_r <= amap_boot_wrap_w ? '0
                                          : amap_boot_k_r + AMAP_BOOT_KW_C'(1);
        if (amap_boot_wrap_w) amap_boot_last_r <= 1'b0;
      end
    end
  end : amap_boot_walk

  //! what the walk writes: an input to its place in the render RAM, if it has one; an output's capture word, 0 if not
  //! mapped
  logic        amap_boot_iwr_w, amap_boot_owr_w;
  logic  [5:0] amap_boot_iaddr_w;
  logic  [7:0] amap_boot_iword_w;
  logic [12:0] amap_boot_oword_w;
  always_comb begin : amap_boot_slot
    amap_boot_iwr_w = 1'b0;
    amap_boot_iaddr_w = 6'd0;
    amap_boot_iword_w = 8'd0;
    amap_boot_owr_w = 1'b0;
    amap_boot_oword_w = 13'd0;
    for (int k = 0; k < AMAP_IN_KEYS_C; k++)
      if ((32'(amap_boot_k_r) == k) && aecp_dmap_dyn_w
          && ADP_DMAP_IN_RPHYS_C[k][6]) begin
        amap_boot_iwr_w = 1'b1;
        amap_boot_iaddr_w = ADP_DMAP_IN_RPHYS_C[k][5:0];
        amap_boot_iword_w = amap_in_store_r[k*8 +: 8];
      end
    for (int k = 0; k < AMAP_OUT_KEYS_C; k++)
      if ((32'(amap_boot_k_r) == k) && aecp_odmap_dyn_w) begin
        amap_boot_owr_w = 1'b1;
        amap_boot_oword_w = amap_out_owner_v_r[k]
                          ? AMAP_OUT_WORDS_C[k*13 +: 13] : 13'd0;
      end
  end : amap_boot_slot

  if (INPUT_LOOPBACK_P != 0) begin : g_input_invalidation
    logic invalidate_r;
    wire edit_change_w = pp_amap_edit_req_w && amap_edit_beat_w
        && (pp_amap_edit_phase_w == 3'd5)
        && amap_edit_context_w && amap_edit_in_change_w;
    wire direct_change_w = cfg_chmap_in_w
        && (amap_in_store_r[32'(cfg_chmap_wr_addr)*8 +: 8] != cfg_rmap_entry_w);
    wire restore_change_w = (amap_boot_r || amr_rb_r)
        && (amap_in_store_r != amap_in_boot_w);
    always_ff @(posedge axis_clk or negedge axis_resetn) begin : invalidate_input
      if (!axis_resetn) invalidate_r <= 1'b1;
      else invalidate_r <= edit_change_w || direct_change_w || restore_change_w;
    end : invalidate_input
    assign input_loop_invalidate_w = invalidate_r;
  end else begin : g_no_input_invalidation
    assign input_loop_invalidate_w = 1'b0;
  end

  always_ff @(posedge axis_clk or negedge axis_resetn) begin : amap_edit_commit
    if (!axis_resetn) begin
      amap_edit_seen_r <= 1'b0;
      amap_edit_seen_phase_r <= 3'd0;
      amap_edit_seen_rec_r <= 8'd0;
      amap_edit_txn_active_r <= 1'b0;
      amap_edit_remove_r <= 1'b0;
      amap_edit_type_r <= 16'd0;
      amap_edit_index_r <= 16'd0;
      amap_edit_count_r <= 16'd0;
      amap_edit_changed_r <= 1'b0;
      amap_edit_iclaim_v_r <= '0;
      amap_edit_iclaim_word_r <= '0;
      amap_edit_iclaim_expect_r <= '0;
      amap_edit_oclaim_v_r <= '0;
      amap_edit_oclaim_word_r <= '{default: '0};
      amap_edit_oclaim_expect_r <= '{default: '0};
      amap_edit_oclaim_cluster_r <= '0;
      amap_edit_out_resv_r <= '0;
      amap_in_store_r <= AMAP_IN_IMAGE_C;
      amap_out_owner_v_r <= AMAP_OUT_IMAGE_C;
      amap_out_owner_r <= amap_out_owner_of(AMAP_OUT_IMAGE_C);
      amap_out_cluster_r <= amap_out_cluster_of(AMAP_OUT_IMAGE_C);
      amap_edit_iwr_p_r <= 1'b0;
      amap_edit_iwr_addr_r <= 6'd0;
      amap_edit_iwr_word_r <= 8'd0;
      amap_edit_owr_p_r <= 1'b0;
      amap_edit_owr_slot_r <= 6'd0;
      amap_edit_owr_word_r <= 13'd0;
    end else begin
      amap_edit_iwr_p_r <= 1'b0;
      amap_edit_owr_p_r <= 1'b0;
      //! the walk of the power-on maps; edits wait meanwhile
      if (amap_boot_wr_w && amap_boot_iwr_w) begin
        amap_edit_iwr_p_r <= 1'b1;
        amap_edit_iwr_addr_r <= amap_boot_iaddr_w;
        amap_edit_iwr_word_r <= amap_boot_iword_w;
      end
      if (amap_boot_wr_w && amap_boot_owr_w) begin
        amap_edit_owr_p_r <= 1'b1;
        amap_edit_owr_slot_r <= 6'(amap_boot_k_r);
        amap_edit_owr_word_r <= amap_boot_oword_w;
      end
      if (!pp_amap_edit_req_w) begin
        amap_edit_seen_r <= 1'b0;
      end else if (amap_edit_beat_w) begin
        amap_edit_seen_r <= 1'b1;
        amap_edit_seen_phase_r <= pp_amap_edit_phase_w;
        amap_edit_seen_rec_r <= pp_amap_edit_rec_w;
        unique case (pp_amap_edit_phase_w)
          3'd0: begin
            amap_edit_txn_active_r <= amap_edit_dynamic_w;
            amap_edit_remove_r <= pp_amap_edit_remove_w;
            amap_edit_type_r <= pp_amap_edit_desc_type_w;
            amap_edit_index_r <= pp_amap_edit_desc_index_w;
            amap_edit_count_r <= pp_amap_edit_count_w;
            amap_edit_changed_r <= 1'b0;
            amap_edit_iclaim_v_r <= '0;
            amap_edit_iclaim_word_r <= '0;
            amap_edit_iclaim_expect_r <= '0;
            amap_edit_oclaim_v_r <= '0;
            amap_edit_oclaim_word_r <= '{default: '0};
            amap_edit_oclaim_expect_r <= '{default: '0};
            amap_edit_oclaim_cluster_r <= '0;
            amap_edit_out_resv_r <= '0;
          end
          3'd1: begin
            if (amap_edit_commit_ok_w
                && (amap_edit_type_r == DESC_STREAM_PORT_OUT_C))
              amap_edit_out_resv_r <= amap_edit_out_claim_stream_w;
            else
              amap_edit_out_resv_r <= '0;
          end
          3'd2, 3'd3: begin
            amap_edit_txn_active_r <= 1'b0;
            amap_edit_out_resv_r <= '0;
          end
          3'd4: begin
            if (amap_edit_context_w && amap_edit_accept_w
                && (pp_amap_edit_rec_w < amap_edit_count_r[7:0])) begin
              if (amap_edit_in_key_v_w
                  && !amap_edit_iclaim_v_r[amap_edit_in_key_w]) begin
                amap_edit_iclaim_v_r[amap_edit_in_key_w] <= 1'b1;
                amap_edit_iclaim_expect_r[amap_edit_in_key_w*8 +: 8]
                  <= amap_edit_in_word_w;
                amap_edit_iclaim_word_r[amap_edit_in_key_w*8 +: 8]
                  <= amap_edit_remove_r ? 8'd0 : amap_edit_in_word_w;
              end else if (amap_edit_out_key_v_w
                           && !amap_edit_oclaim_v_r[amap_edit_out_key_w]) begin
                amap_edit_oclaim_v_r[amap_edit_out_key_w] <= 1'b1;
                amap_edit_oclaim_expect_r[amap_edit_out_key_w]
                  <= amap_edit_out_word_w;
                amap_edit_oclaim_word_r[amap_edit_out_key_w]
                  <= amap_edit_remove_r ? 13'd0 : amap_edit_out_word_w;
                amap_edit_oclaim_cluster_r[amap_edit_out_key_w*AMAP_OUT_CLUSTER_W_C +: AMAP_OUT_CLUSTER_W_C]
                  <= AMAP_OUT_CLUSTER_W_C'(amap_edit_co_w);
              end
            end
          end
          3'd5: begin
            if (amap_edit_context_w && amap_edit_in_change_w) begin
              amap_in_store_r[amap_edit_in_key_w*8 +: 8]
                <= amap_edit_iclaim_word_r[amap_edit_in_key_w*8 +: 8];
              if (ADP_DMAP_IN_RPHYS_C[amap_edit_in_key_w][6]) begin
                amap_edit_iwr_p_r <= 1'b1;
                amap_edit_iwr_addr_r
                  <= ADP_DMAP_IN_RPHYS_C[amap_edit_in_key_w][5:0];
                amap_edit_iwr_word_r
                  <= amap_edit_iclaim_word_r[amap_edit_in_key_w*8 +: 8];
              end
              amap_edit_changed_r <= 1'b1;
            end else if (amap_edit_context_w && amap_edit_out_change_w) begin
              amap_edit_owr_p_r <= 1'b1;
              amap_edit_owr_slot_r <= 6'(amap_edit_out_key_w);
              amap_edit_owr_word_r
                <= amap_edit_oclaim_word_r[amap_edit_out_key_w];
              amap_out_owner_v_r[amap_edit_out_key_w]
                <= !amap_edit_remove_r;
              amap_out_owner_r[amap_edit_out_key_w*AMAP_OUT_OWNER_W_C +: AMAP_OUT_OWNER_W_C]
                <= amap_edit_remove_r ? '0 : AMAP_OUT_OWNER_W_C'(amap_edit_index_r);
              amap_out_cluster_r[amap_edit_out_key_w*AMAP_OUT_CLUSTER_W_C +: AMAP_OUT_CLUSTER_W_C]
                <= amap_edit_remove_r ? '0
                                      : amap_edit_oclaim_cluster_r[
                                          amap_edit_out_key_w*AMAP_OUT_CLUSTER_W_C +: AMAP_OUT_CLUSTER_W_C];
              amap_edit_changed_r <= 1'b1;
            end
          end
          default: ;
        endcase
      end
      if (cfg_chmap_out_w) begin
        amap_edit_owr_p_r <= 1'b1;
        amap_edit_owr_slot_r <= cfg_chmap_wr_addr;
        amap_edit_owr_word_r <= cfg_cmap_entry_w;
        amap_out_owner_v_r[
          cfg_chmap_wr_addr[AMAP_OUT_KEY_W_C-1:0]]
          <= cfg_cmap_cluster_w[AMAP_OUT_CLUSTER_W_C];
        amap_out_owner_r[32'(cfg_chmap_wr_addr)*AMAP_OUT_OWNER_W_C +: AMAP_OUT_OWNER_W_C]
          <= AMAP_OUT_OWNER_W_C'(32'(cfg_chmap_wr_addr) / 8);
        amap_out_cluster_r[32'(cfg_chmap_wr_addr)*AMAP_OUT_CLUSTER_W_C +: AMAP_OUT_CLUSTER_W_C]
          <= cfg_cmap_cluster_w[AMAP_OUT_CLUSTER_W_C-1:0];
      end
      if (cfg_chmap_in_w) begin
        amap_in_store_r[32'(cfg_chmap_wr_addr)*8 +: 8] <= cfg_rmap_entry_w;
        if (ADP_DMAP_IN_RPHYS_C[cfg_chmap_in_key_w][6]) begin
          amap_edit_iwr_p_r <= 1'b1;
          amap_edit_iwr_addr_r <= ADP_DMAP_IN_RPHYS_C[cfg_chmap_in_key_w][5:0];
          amap_edit_iwr_word_r <= cfg_rmap_entry_w;
        end
      end
      //! the power-on maps; amr_rb_r puts them back when the restore of the saved maps fails (#637)
      if (amap_boot_r || amr_rb_r) begin
        amap_in_store_r <= amap_in_boot_w;
        amap_out_owner_v_r <= amap_out_boot_w;
        amap_out_owner_r <= amap_out_owner_of(amap_out_boot_w);
        amap_out_cluster_r <= amap_out_cluster_of(amap_out_boot_w);
      end
    end
  end : amap_edit_commit

  // ---- saved maps (#637) ----
  localparam int AMR_NI_C = AMAP_IN_PORTS_C;
  localparam int AMR_NO_C = AMAP_OUT_PORTS_C;
  localparam int AMR_NR_C = AMR_NI_C + AMR_NO_C;
  //! KL_map_records has the same check, but the split build does not have KL_map_records.
  if ((AMAP_OUT_KEYS_C > 127) || (AMR_NO_C > 127) || (ADP_TALKER_SRC_C < N_STREAMS)
      || (AMR_RS_TMO_MS_P > 2000) || (AMR_RS_AGG_MS_P > 2000)
      || (AMR_MEM_TMO_MS_P > 2000)) begin : g_amr_shape_check
    $error("KL_chan_maps: a channel-map set this shape allows would not fit its record or the map writer's cursors, or a map writer deadline exceeds its 11-bit millisecond count");
  end
  //! the restore failed and every map went back; it read at least one valid record
  logic        amr_rs_fail_r, amr_rs_valid_r;
  //! In the split build the firmware keeps the maps and their saved state, and writes them through the edit face
  //! (#665), so this engine is not built. The maps still wait for the power-on walk above.
  generate if (CTRL_SPLIT_P == 0) begin : g_af_amr
  KL_map_records #(
      .AMR_NI_C               (AMR_NI_C),
      .AMR_NO_C               (AMR_NO_C),
      .AMR_NR_C               (AMR_NR_C),
      .AMAP_IN_KEYS_C         (AMAP_IN_KEYS_C),
      .AMAP_OUT_KEYS_C        (AMAP_OUT_KEYS_C),
      .N_STREAMS              (N_STREAMS),
      .ADP_TALKER_SRC_C       (ADP_TALKER_SRC_C),
      .DESC_STREAM_PORT_IN_C  (DESC_STREAM_PORT_IN_C),
      .DESC_STREAM_PORT_OUT_C (DESC_STREAM_PORT_OUT_C),
      .ADP_DMAP_IN_MASK_C     (ADP_DMAP_IN_MASK_C),
      .ADP_DMAP_OUT_MASK_C    (ADP_DMAP_OUT_MASK_C),
      .ADP_DMAP_IN_PBASE_C    (ADP_DMAP_IN_PBASE_C),
      .ADP_DMAP_IN_PCLS_C     (ADP_DMAP_IN_PCLS_C),
      .ADP_DMAP_OUT_PCLS_C    (ADP_DMAP_OUT_PCLS_C),
      .AMR_RS_TMO_MS_P        (AMR_RS_TMO_MS_P),
      .AMR_RS_AGG_MS_P        (AMR_RS_AGG_MS_P),
      .AMR_MEM_TMO_MS_P       (AMR_MEM_TMO_MS_P)
    ) u_map_records (
      .axis_clk               (axis_clk),
      .axis_resetn            (axis_resetn),
      .amr_tick_r             (amr_tick_r),
      .pp_restore_go_w        (pp_restore_go_w),
      .pp_restore_done_w      (pp_restore_done_w),
      .pp_restore_closed_w    (pp_restore_closed_w),
      .pp_restore_rb_w        (pp_restore_rb_w),
      .pp_rs_cause_w          (pp_rs_cause_w),
      .amap_in_store_r        (amap_in_store_r),
      .amap_out_owner_v_r     (amap_out_owner_v_r),
      .amap_out_owner_r       (amap_out_owner_w),
      .amap_out_cluster_r     (amap_out_cluster_w),
      .amap_in_boot_w         (amap_in_boot_w),
      .amap_out_boot_w        (amap_out_boot_w),
      .amap_sweep_busy_w      (amap_sweep_busy_w),
      .amap_edit_live_wr_p    (amap_edit_live_wr_p),
      .amap_edit_type_r       (amap_edit_type_r),
      .amap_edit_index_r      (amap_edit_index_r),
      .amap_edit_txn_active_r (amap_edit_txn_active_r),
      .pp_amap_edit_req_w     (pp_amap_edit_req_w),
      .pp_amap_edit_data_w    (pp_amap_edit_data_w[0]),
      .amr_own_r              (amr_own_r),
      .amr_ed_req_r           (amr_ed_req_r),
      .amr_ed_phase_r         (amr_ed_phase_r),
      .amr_ed_remove_r        (amr_ed_remove_r),
      .amr_ed_type_r          (amr_ed_type_r),
      .amr_ed_index_r         (amr_ed_index_r),
      .amr_ed_count_r         (amr_ed_count_r),
      .amr_ed_rec_r           (amr_ed_rec_r),
      .amr_ed_record_r        (amr_ed_record_r),
      .amr_rs_hold_r          (amr_rs_hold_r),
      .amr_rs_run_w           (amr_rs_run_w),
      .amr_rb_r               (amr_rb_r),
      .amr_rs_fail_r          (amr_rs_fail_r),
      .amr_rs_valid_r         (amr_rs_valid_r),
      .amr_req_r              (amr_req_r),
      .amr_we_r               (amr_we_r),
      .amr_abort_r            (amr_abort_r),
      .amr_rid_w              (amr_rid_w),
      .amr_plen_w             (amr_plen_w),
      .amr_wvalid_w           (amr_wvalid_w),
      .amr_fbyte_w            (amr_fbyte_w),
      .amr_rready_w           (amr_rready_w),
      .mrec_gnt_w             (mrec_gnt_w),
      .mrec_wready_w          (mrec_wready_w),
      .mrec_rvalid_w          (mrec_rvalid_w),
      .mrec_rdata_w           (mrec_rdata_w),
      .mrec_done_w            (mrec_done_w),
      .mrec_err_w             (mrec_err_w),
      .amr_dirty_r            (amr_dirty_r),
      .amr_alarm_r            (amr_alarm_r)
    );
  end else begin : g_sp_amr
    assign amr_rs_hold_r = 1'b0;
    assign amr_rs_fail_r = 1'b0;
    assign amr_rs_valid_r = 1'b0;
    assign amr_rb_r = 1'b0;
    assign amr_own_r = 1'b0;
    assign amr_req_r = 1'b0;
    assign amr_we_r = 1'b0;
    assign amr_abort_r = 1'b0;
    assign amr_ed_req_r = 1'b0;
    assign amr_ed_phase_r = 3'd0;
    assign amr_ed_remove_r = 1'b0;
    assign amr_ed_type_r = 16'd0;
    assign amr_ed_index_r = 16'd0;
    assign amr_ed_count_r = 16'd0;
    assign amr_ed_rec_r = 8'd0;
    assign amr_ed_record_r = 64'd0;
    assign amr_dirty_r = '0;
    assign amr_alarm_r = 1'b0;
    assign amr_rs_run_w = 1'b0;
    //! nothing reads these here
    assign amr_rid_w = 8'd0;
    assign amr_plen_w = 16'd0;
    assign amr_wvalid_w = 1'b0;
    assign amr_fbyte_w = 8'd0;
    assign amr_rready_w = 1'b0;
    //! read only so that lint does not report them
    wire unused_record_face_w;
    assign unused_record_face_w = ^{amr_rid_w, amr_plen_w, amr_wvalid_w, amr_fbyte_w, amr_rready_w,
                                    mrec_gnt_w, mrec_wready_w, mrec_rvalid_w, mrec_rdata_w,
                                    mrec_done_w, mrec_err_w};
  end endgenerate

  //! PP_STAT's restore bits cover both restores, the processor's and the one of the maps (#637). done waits for the
  //! second, so what software reads is final. The register's causes are the processor's alone. blank says that both
  //! ended, neither failed and neither found a valid record, so a memory error never looks like a first boot.
  assign pp_stat_busy_w  = pp_restore_busy_w || (pp_restore_done_w && amr_rs_hold_r);
  assign pp_stat_done_w  = pp_restore_done_w && !amr_rs_hold_r;
  assign pp_stat_fail_w  = pp_restore_fail_w || amr_rs_fail_r;
  assign pp_stat_blank_w = pp_restore_blank_w && !amr_rs_hold_r
                           && !amr_rs_fail_r && !amr_rs_valid_r;
endmodule
`default_nettype wire
