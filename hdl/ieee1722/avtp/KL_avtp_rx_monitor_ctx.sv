/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * KL_avtp_rx_monitor_ctx: judges every AVTPDU for the Stream Inputs it is meant for, and keeps their
 * counters (Milan v1.2 5.3.8.10, Table 5.6). One engine serves N inputs, here "contexts".
 *
 * Verdict: a PDU is accepted by an input when its format and its frame size are those of the input's
 * current format. KL_aaf_rx_depacketizer passes on only what was accepted. An input's first accepted
 * PDU locks it. 100 ms without one, or an unbind, unlocks it.
 *
 * Counters: MEDIA_LOCKED, MEDIA_UNLOCKED and STREAM_INTERRUPTED count events.
 * SEQ_NUM_MISMATCH, MEDIA_RESET, TIMESTAMP_UNCERTAIN, UNSUPPORTED_FORMAT, LATE_TIMESTAMP and
 * EARLY_TIMESTAMP count the observation intervals in which the thing was seen at least once.
 * FRAMES_RX counts every accepted PDU and is brought up to date at the end of an interval. Only a new
 * bind of the input clears its counters.
 *
 * LCTX, the record of a context: 32 words of a block RAM, address {context, word}.
 *   w0-w3   SID_LO, SID_HI, FMT_LO, FMT_HI: the bound stream and the current format
 *   w4      CTRL {route[2:1], en[0]}, written by software
 *   w8      MON_STATE {mr_seeded[23], prev_mr[22], wire_chans[21:14], unused[13], media_locked[12],
 *           settle[11:8], prev_seq[7:0]}
 *   w9 w10  timestamp of the last accepted PDU, and that timestamp minus the gPTP time
 *   w11     DEPKT_CNT {drops[31:16], pdus[15:0]} of the depacketizer; each half wraps
 *   w16-w25 the ten counters in the order of IEEE 1722.1-2021 Table 7-157
 *   w26 w27 TIMESTAMP_VALID and TIMESTAMP_NOT_VALID, read from flip-flops
 * Context 0 takes its format from fmt0_i, the others from w2 and w3.
 *
 * Walk: the RAM has one read and one write port, so the engine does one thing at a time, in the states
 * of mstate_t. Software reaches the RAM only when the engine leaves the port free: a reader holds
 * lctx_rd_en_i until lctx_rd_valid_o, a writer waits for lctx_wr_rdy_o.
 *
 * Reasons, and what differs from the flat KL_avtp_rx_monitor: docs/design/LISTENER_PATH.md.
 */

`default_nettype none

module KL_avtp_rx_monitor_ctx #(
  parameter int unsigned N_LISTENERS_P = 1,           //! contexts, one for each Stream Input
  parameter int unsigned CLK_FREQ_HZ_P = 50_000_000,  //! clk_i in Hz, for the 100 ms silence
  //! observation interval in clk_i cycles; Milan v1.2 Table 5.6 allows at most 1 second
  parameter int unsigned IVAL_CYC_P    = CLK_FREQ_HZ_P
)(
  input  wire         clk_i,             //! the only clock
  input  wire         rst_n,             //! synchronous reset, active low; the RAM has none

  //! --- the parsed PDU, valid with match_valid_i --------------------------
  input  wire         match_valid_i,     //! one-cycle pulse per matched frame
  //! the contexts whose stream_id the frame has: one stream may be bound to several inputs
  //! (IEEE 1722.1-2021 8.2), and each bound one gets a verdict of its own (#948)
  input  wire [N_LISTENERS_P-1:0] match_vec_i,
  input  wire [7:0]   subtype_i,         //! AVTP subtype
  input  wire [7:0]   seq_num_i,         //! sequence_num
  input  wire         ts_uncertain_i,    //! tu bit
  input  wire         ts_valid_i,        //! tv bit: avtp_ts_i has a meaning
  input  wire         media_restart_i,   //! mr bit, a level (IEEE 1722-2016 4.4.4.3); a toggle counts
  input  wire [31:0]  avtp_ts_i,         //! presentation time, gPTP ns
  input  wire [63:0]  fsh_i,             //! octets 16 to 23 of the PDU, the first in [63:56]

  //! --- the bindings, from KL_stream_table ---------------------------------
  input  wire [N_LISTENERS_P-1:0] bound_i,      //! per context: it is bound
  input  wire [N_LISTENERS_P-1:0] bind_rise_i,  //! per context, pulse: it was bound; clears its counters
  input  wire [N_LISTENERS_P-1:0] bind_fall_i,  //! per context, pulse: it was unbound; unlocks it
  //! per context: bound and stopped (Milan v1.2 5.3.8.7). Nothing plays, so a silence or a gap in
  //! the sequence is no interruption (#762)
  input  wire [N_LISTENERS_P-1:0] stopped_i,

  //! --- context 0's binding, for software that knows one input -------------
  input  wire [63:0]  sid0_i,            //! stream_id bound to context 0, copied into w0 and w1
  input  wire [63:0]  fmt0_i,            //! current format of context 0

  //! --- media clock and playback --------------------------------------------
  input  wire [31:0]  ptp_now_i,         //! gPTP time, ns
  input  wire [31:0]  pres_ofs_i,        //! presentation offset, ns; EARLY_TIMESTAMP starts 10 ms after it
  input  wire [15:0]  clk_src_i,         //! index of the clock source; not used
  input  wire         servo_conv_i,      //! the playback clock has converged; not used
  input  wire [3:0]   render_sel_i,      //! the context that is played, for wire_chans_o

  //! --- what became of each accepted PDU, counted in w11 --------------------
  input  wire         depkt_pdu_p_i,     //! pulse: the depacketizer gave out a PDU's payload
  input  wire [3:0]   depkt_pdu_idx_i,   //! its context
  input  wire         depkt_drop_p_i,    //! pulse: the depacketizer lost an accepted PDU
  input  wire [N_LISTENERS_P-1:0] depkt_drop_mask_i, //! the contexts that lost it

  //! --- software's window on the RAM -----------------------------------------
  input  wire         lctx_wr_en_i,      //! write request; hold it until lctx_wr_rdy_o
  input  wire [7:0]   lctx_wr_addr_i,    //! {context[2:0], word[4:0]}
  input  wire [31:0]  lctx_wr_data_i,
  output logic        lctx_wr_rdy_o,     //! the write is taken in this cycle
  input  wire         lctx_rd_en_i,      //! read request; hold it and the address until lctx_rd_valid_o
  input  wire [7:0]   lctx_rd_addr_i,
  output logic [31:0] lctx_rd_data_o,
  output logic        lctx_rd_valid_o,   //! one cycle: lctx_rd_data_o is the answer

  //! --- context 0's counters, for the CSR group at 0x6B8 --------------------
  output logic [31:0] cnt_media_locked_o,
  output logic [31:0] cnt_media_unlocked_o,
  output logic [31:0] cnt_stream_interrupted_o,
  output logic [31:0] cnt_seq_mismatch_o,
  output logic [31:0] cnt_ts_uncertain_o,
  output logic [31:0] cnt_unsupported_fmt_o,
  output logic [31:0] cnt_frames_rx_o,
  output logic [31:0] cnt_media_reset_o,
  output logic [31:0] cnt_late_ts_o,
  output logic [31:0] cnt_early_ts_o,
  //! context 0's TIMESTAMP_VALID and TIMESTAMP_NOT_VALID (IEEE 1722.1-2021 Table 7-157). They count
  //! at the verdict, so for up to an interval their sum is ahead of FRAMES_RX
  output wire [31:0] cnt_ts_valid_o,
  output wire [31:0] cnt_ts_not_valid_o,
  output logic        media_locked_o,    //! context 0 is locked
  //! per context, one cycle: one of its counters changed (Milan v1.2 5.4.5.2 Table 5.22). The
  //! notification scheduler merges and spaces them (#726)
  output logic [N_LISTENERS_P-1:0] dirty_p_o,
  output logic        pdu_accept_p_o,    //! pulse: a context accepted a PDU
  output logic [3:0]  pdu_accept_idx_o,  //! that context
  //! the verdicts for the depacketizer (#948). pdu_enq_p_o: the PDU matched one cycle earlier is in the
  //! queue. pdu_done_p_o: the oldest queued PDU has all its verdicts, and the mask names who accepted it
  output logic        pdu_enq_p_o,
  output logic        pdu_done_p_o,
  output logic [N_LISTENERS_P-1:0] pdu_done_mask_o,
  output logic [7:0]  wire_chans_o,      //! channels per frame of the context that is played
  //! channels per frame of every context, 4 bits each: 0 before the first PDU, 15 for 15 or more
  output logic [N_LISTENERS_P*4-1:0] wire_chans_all_o,

  //! --- one counter of any input, for GET_COUNTERS (Milan v1.2 5.4.2.25) -----
  //! Combinational. The number of the counter is its word minus 16, so 10 and 11 are the tv counts
  input  wire [3:0]                  diag_idx_i,
  input  wire [3:0]                  diag_col_i,  //! the counter, 0 to 11
  output logic [31:0]                diag_q_o,    //! its value
  output logic [31:0] last_ts_o,         //! context 0: timestamp of the last accepted PDU
  output logic [31:0] last_tsd_o         //! context 0: that timestamp minus the gPTP time, signed ns
);

  localparam int unsigned SETTLE_C             = 8;            //! PDUs after a lock in which no gap counts
  localparam int unsigned INTERRUPT_MIN_LOST_C = 2;            //! a gap of so many PDUs is an interruption
  localparam logic [31:0] EARLY_MARGIN_NS_C    = 32'd10_000_000;
  localparam int unsigned UNLOCK_MS_C          = 100;
  localparam int unsigned MS_DIV_C             = CLK_FREQ_HZ_P / 1000;
  localparam int unsigned IDXW_C = (N_LISTENERS_P <= 1) ? 1
                                                        : $clog2(N_LISTENERS_P);
  localparam int unsigned AW_C   = IDXW_C + 5;                 //! {context, word}

  //! word numbers of the record
  localparam logic [4:0] W_SID_LO_C = 5'd0,  W_SID_HI_C = 5'd1;
  localparam logic [4:0] W_FMT_LO_C = 5'd2,  W_FMT_HI_C = 5'd3;
  localparam logic [4:0] W_MONST_C  = 5'd8,  W_LTS_C    = 5'd9;
  localparam logic [4:0] W_LTSD_C   = 5'd10, W_DEPKT_C  = 5'd11;
  localparam logic [4:0] W_CNT0_C   = 5'd16;                   //! the first counter
  //! counter numbers: word 16 + number. The two tv counts stand last, not at their place in Table 7-157
  localparam logic [3:0] C_ML_C = 4'd0, C_MU_C = 4'd1, C_SI_C = 4'd2,
                         C_SM_C = 4'd3, C_MR_C = 4'd4, C_TU_C = 4'd5,
                         C_UF_C = 4'd6, C_LT_C = 4'd7, C_ET_C = 4'd8,
                         C_FRX_C = 4'd9,
                         C_TV_C = 4'd10, C_TNV_C = 4'd11;

  function automatic [AW_C-1:0] laddr(input [IDXW_C-1:0] s, input [4:0] w);
    laddr = {s, w};
  endfunction

  // ======================================================================
  //  The queued PDU and the states of the walk
  // ======================================================================
  typedef struct packed {
    logic [IDXW_C-1:0] s;
    logic [7:0]        subtype;
    logic [7:0]        seq;
    logic              tu;
    logic              tv;
    logic              mr;
    logic [31:0]       ts;
    logic [63:0]       fsh;
    logic [31:0]       tsd;
    logic              late;
    logic              early;
  } pdu_evt_t;

  typedef enum logic [3:0] {
    M_IDLE_S,      //! picks the next work; reads FMT_LO, or MON_STATE for context 0
    M_PFRD2_S,     //! PDU, context > 0: takes FMT_LO, reads FMT_HI
    M_PFRD3_S,     //! PDU: takes FMT_HI (context > 0), reads MON_STATE
    M_PDEC_S,      //! PDU: the verdict
    M_PWR_S,       //! PDU, accepted: writes MON_STATE and the two timestamp words
    M_INC_S,       //! counters, one read and one write each; also w11, unlock and clearing at a bind
    M_BRD_S,       //! bind: MON_STATE is being read
    M_BDEC_S,      //! bind: writes MON_STATE, for context 0 also w0 to w3
    M_EXTRD_S,     //! answers software's read
    M_PSEQ_S       //! PDU, refused: writes prev_seq (#775)
  } mstate_t;

  mstate_t           mst_r;
  //! The PDUs that wait, at most two, and the one in service share a ring of four entries. A PDU is
  //! written once and never copied; cur_idx_r names the one in service. The next free entry is never that
  //! one: with at most one waiting it is one or two places behind it. No reset, so that it can be
  //! distributed RAM: an entry is read only after its PDU was written.
  localparam int unsigned PQ_DEPTH_C = 4;
  pdu_evt_t          pq_ring_r [PQ_DEPTH_C];
  //! the contexts of each entry: bound, and the stream_id is theirs (#948)
  logic [N_LISTENERS_P-1:0] pq_v_r [PQ_DEPTH_C];
  //! of the PDU in service: the contexts that still wait for their verdict, and those that accepted it
  logic [N_LISTENERS_P-1:0] rem_r, acc_r;
  logic [1:0]        pq_wp_r, pq_rp_r, cur_idx_r;
  logic [1:0]        pq_cnt_r;
  //! the two tv counts, in flip-flops: the walk is too slow to add them for each PDU
  logic [31:0]       tv_cnt_r  [N_LISTENERS_P];
  logic [31:0]       tnv_cnt_r [N_LISTENERS_P];
  pdu_evt_t          cur_w;                     //! the PDU in service
  logic [IDXW_C-1:0] ev_s_r;
  logic [63:0]       fmt_r;
  logic [21:0]       flen_r;    //! frame size of the context's format, octets
  logic [31:0]       monst_r;
  logic [3:0]        wrph_r;
  logic [11:0]       inc_list_r;
  logic [3:0]        zero_idx_r;
  logic              inc_rd_q_r;
  logic              bind_zero_r;
  logic              w11_mode_r;
  logic              sil_mode_r;
  logic [15:0]       dpdu_add_r, ddrop_add_r;

  logic [N_LISTENERS_P-1:0] bind_pend_r;
  logic [N_LISTENERS_P-1:0] sil_pend_r;
  //! the unlock is due to silence and not to an unbind, so it also counts STREAM_INTERRUPTED (#762)
  logic [N_LISTENERS_P-1:0] sil_si_r;
  //! Payloads given out and lost, not yet in w11. A count that is half full is emptied before anything
  //! else, so it cannot overflow: a frame adds at most one and lasts longer than a walk.
  localparam int DEPKT_PEND_W_C = 6;
  logic [DEPKT_PEND_W_C-1:0] dpdu_pend_r  [N_LISTENERS_P];
  logic [DEPKT_PEND_W_C-1:0] ddrop_pend_r [N_LISTENERS_P];

  //! Milan Table 5.6 interval machinery: per-stream seen-flag masks in
  //! CNT-column format (only the six anomaly columns and FRAMES_RX are ever set, so
  //! synthesis prunes the rest) + the per-stream commit-pending bit
  logic [11:0]              iv_seen_r [N_LISTENERS_P];
  logic [N_LISTENERS_P-1:0] iv_pend_r;
  //! the rest of a walk over counters that a PDU has interrupted; it goes on after the PDU's own walk
  logic [11:0]       iv_res_list_r;
  logic [IDXW_C-1:0] iv_res_s_r;
  //! accepted PDUs since the last commit. 32 bits: a narrower count could fill up within an interval
  logic [31:0] frx_acc_r [N_LISTENERS_P];
  logic [31:0] frx_add_r;

  logic [N_LISTENERS_P-1:0] locked_sh_r;     //! copy of media_locked, w8[12]
  logic [7:0] chans_sh_r [N_LISTENERS_P];    //! copy of wire_chans, w8[21:14]
  always_comb begin : chans_fanout
    for (int c = 0; c < N_LISTENERS_P; c++)
      wire_chans_all_o[c*4 +: 4] =
          (chans_sh_r[c] > 8'd15) ? 4'd15 : chans_sh_r[c][3:0];
  end : chans_fanout
  logic [6:0] sil_ms_r   [N_LISTENERS_P];    //! ms since the last accepted PDU

  // ======================================================================
  //  The RAM: one write port, one read port
  // ======================================================================
  logic [31:0]      lctx_r [(1 << AW_C)];
  logic             ram_we_w;
  logic [AW_C-1:0]  ram_waddr_w, ram_raddr_w;
  logic [31:0]      ram_wdata_w;
  logic [31:0]      ram_q_r;

  always_ff @(posedge clk_i) begin : lctx_write_port
    if (ram_we_w) lctx_r[ram_waddr_w] <= ram_wdata_w;
  end : lctx_write_port

  always_ff @(posedge clk_i) begin : lctx_read_port
    ram_q_r <= lctx_r[ram_raddr_w];
  end : lctx_read_port

  // ======================================================================
  //  1 ms tick
  // ======================================================================
  logic [$clog2(MS_DIV_C)-1:0] ms_div_r;
  logic                        ms_tick_r;
  always_ff @(posedge clk_i) begin : ms_tick_gen
    if (!rst_n) begin
      ms_div_r  <= '0;
      ms_tick_r <= 1'b0;
    end
    else if (32'(ms_div_r) >= MS_DIV_C - 1) begin
      ms_div_r  <= '0;
      ms_tick_r <= 1'b1;
    end
    else begin
      ms_div_r  <= ms_div_r + 1'b1;
      ms_tick_r <= 1'b0;
    end
  end : ms_tick_gen

  // ======================================================================
  //  End of an observation interval. Table 5.6 limits its length, not where it starts
  // ======================================================================
  localparam int unsigned IVALW_C = (IVAL_CYC_P <= 2) ? 1
                                                      : $clog2(IVAL_CYC_P);
  logic [IVALW_C-1:0] iv_div_r;
  logic               iv_tick_r;
  always_ff @(posedge clk_i) begin : iv_tick_gen
    if (!rst_n) begin
      iv_div_r  <= '0;
      iv_tick_r <= 1'b0;
    end
    else if (32'(iv_div_r) >= IVAL_CYC_P - 1) begin
      iv_div_r  <= '0;
      iv_tick_r <= 1'b1;
    end
    else begin
      iv_div_r  <= iv_div_r + 1'b1;
      iv_tick_r <= 1'b0;
    end
  end : iv_tick_gen

  // ======================================================================
  //  A PDU arrives
  // ======================================================================
  wire signed [31:0] tsd_w   = avtp_ts_i - ptp_now_i;
  wire               late_w  = tsd_w < 0;
  wire               early_w = !late_w &&
                       (unsigned'(tsd_w) > (pres_ofs_i + EARLY_MARGIN_NS_C));
  wire [N_LISTENERS_P-1:0] mvec_w = match_vec_i & bound_i;
  wire               penq_w  = match_valid_i && (mvec_w != '0) &&
                               (pq_cnt_r != 2'd2);
  //! the lowest context of a set; contexts are served in this order
  function automatic [IDXW_C-1:0] lowest(input [N_LISTENERS_P-1:0] v);
    lowest = '0;
    for (int k = N_LISTENERS_P-1; k >= 0; k--) if (v[k]) lowest = IDXW_C'(k);
  endfunction
  function automatic [N_LISTENERS_P-1:0] onehot(input [IDXW_C-1:0] k);
    onehot = N_LISTENERS_P'(1) << k;
  endfunction
  pdu_evt_t          new_evt_w;
  always_comb begin : new_evt_pack
    new_evt_w = '{s: lowest(mvec_w), subtype: subtype_i, seq: seq_num_i,
                  tu: ts_uncertain_i, tv: ts_valid_i, mr: media_restart_i,
                  ts: avtp_ts_i,
                  fsh: fsh_i, tsd: unsigned'(tsd_w), late: late_w,
                  early: early_w};
  end : new_evt_pack

  wire [IDXW_C-1:0] rsel_w = render_sel_i[IDXW_C-1:0];

  logic depkt_any_w;
  logic depkt_urg_w;                      //! a count is half full
  always_comb begin : pend_scans
    depkt_any_w = 1'b0;
    depkt_urg_w = 1'b0;
    for (int s = 0; s < N_LISTENERS_P; s++) begin
      if (dpdu_pend_r[s] != '0 || ddrop_pend_r[s] != '0) depkt_any_w = 1'b1;
      if (dpdu_pend_r[s][DEPKT_PEND_W_C-1] || ddrop_pend_r[s][DEPKT_PEND_W_C-1])
        depkt_urg_w = 1'b1;
    end
  end : pend_scans

  //! What to do next. First the PDU in service, until every context of it has its verdict (#948)
  wire pcont_w = (mst_r == M_IDLE_S) && (rem_r != '0) && !depkt_urg_w;
  wire pdisp_w = (mst_r == M_IDLE_S) && (rem_r == '0) && (pq_cnt_r != '0) &&
                 !depkt_urg_w;
  //! an idle engine takes a new PDU in the cycle it comes
  wire pdisp_new_w = (mst_r == M_IDLE_S) && (rem_r == '0) && penq_w && !depkt_urg_w &&
                     (pq_cnt_r == '0);
  //! the commit of an interval. The FSM and the block that clears the marks both use this one wire, so
  //! they cannot disagree about the cycle
  wire iv_go_w = (mst_r == M_IDLE_S) && !pcont_w && !pdisp_w && !pdisp_new_w &&
                 (bind_pend_r == '0) && (sil_pend_r == '0) &&
                 !depkt_any_w &&
                 (iv_res_list_r == '0) && (iv_pend_r != '0);
  logic [IDXW_C-1:0] iv_s_w;
  always_comb begin : iv_pick
    iv_s_w = '0;
    for (int s = N_LISTENERS_P-1; s >= 0; s--)
      if (iv_pend_r[s]) iv_s_w = IDXW_C'(s);
  end : iv_pick
  //! software reads only when there is nothing else to do
  wire ext_rd_go_w = lctx_rd_en_i && (mst_r == M_IDLE_S) && !penq_w &&
                     (pq_cnt_r == '0) && (rem_r == '0) && (bind_pend_r == '0) &&
                     (sil_pend_r == '0) &&
                     (iv_pend_r == '0) && (iv_res_list_r == '0) &&
                     !depkt_any_w;
  //! the contexts of the PDU that is picked in this cycle, and the first of them
  wire [N_LISTENERS_P-1:0] disp_v_w = pcont_w     ? rem_r
                                    : pdisp_new_w ? mvec_w
                                    :               pq_v_r[pq_rp_r];
  wire [IDXW_C-1:0] disp_s_w = lowest(disp_v_w);

  //! the ring's one write port
  always_ff @(posedge clk_i) begin : pq_ring_write
    if (penq_w) pq_ring_r[pq_wp_r] <= new_evt_w;
  end : pq_ring_write
  assign cur_w = pq_ring_r[cur_idx_r];

  // ======================================================================
  //  The verdict, in M_PDEC_S: ram_q_r is MON_STATE
  // ======================================================================
  function automatic [7:0]  ms_prev(input [31:0] w);   ms_prev   = w[7:0];   endfunction
  function automatic [3:0]  ms_settle(input [31:0] w); ms_settle = w[11:8];  endfunction
  function automatic        ms_locked(input [31:0] w); ms_locked = w[12];    endfunction
  function automatic        ms_prevmr(input [31:0] w); ms_prevmr = w[22];    endfunction
  function automatic        ms_mrsd(input [31:0] w);   ms_mrsd   = w[23];    endfunction

  //! the current format, a 64-bit stream format (IEEE 1722-2016 I.2.4)
  wire [7:0] f_subtype_w = fmt_r[63:56];
  wire [3:0] f_nsr_w     = fmt_r[51:48];
  wire [7:0] f_format_w  = fmt_r[47:40];
  wire [7:0] f_depth_w   = fmt_r[39:32];
  wire [9:0] f_cpf_w     = fmt_r[31:22];   //! channels_per_frame
  wire [9:0] f_spf_w     = fmt_r[21:12];   //! samples_per_frame

  //! the PDU's own fields (IEEE 1722-2016 7.3 Figure 26)
  wire [7:0] p_format_w = cur_w.fsh[63:56];
  wire [3:0] p_nsr_w    = cur_w.fsh[55:52];
  wire [7:0] p_chans_w  = cur_w.fsh[47:40];
  wire [9:0] p_cpf_w    = cur_w.fsh[49:40];
  wire [7:0] p_depth_w  = cur_w.fsh[39:32];
  wire [15:0] p_len_w   = cur_w.fsh[31:16]; //! stream_data_length, octets
  wire       p_sp_w     = cur_w.fsh[12];

  //! Frame size of a format in octets: channels x samples x the octets of a sample (IEEE 1722-2016
  //! I.2.4.1, Table 9): 2 for INT_16BIT, 3 for INT_24BIT, else 4. USER and the reserved values fix no
  //! size and are taken as 4.
  function automatic [21:0] frame_octets(input [9:0] cpf, input [9:0] spf,
                                         input [7:0] format);
    logic [19:0] n;
    n = 20'(cpf) * 20'(spf);
    unique case (format)
      8'h03   : frame_octets = 22'(n) + 22'({n, 1'b0});
      8'h04   : frame_octets = 22'({n, 1'b0});
      default : frame_octets = 22'({n, 2'b00});
    endcase
  endfunction

  //! The PDU has the input's current format. If not, Milan v1.2 4.4.2.2 discards it and Table 5.6 counts
  //! UNSUPPORTED_FORMAT. The number of channels (#765) and the frame size (#948) belong to the format.
  //! A format without channels or samples accepts nothing, not even its equal.
  wire fmt_ok_w = (cur_w.subtype == f_subtype_w) &&
                  (p_format_w  == f_format_w)  &&
                  (p_nsr_w     == f_nsr_w)     &&
                  (p_depth_w   == f_depth_w)   &&
                  (p_cpf_w     == f_cpf_w)     &&
                  (p_cpf_w     != 10'd0)       &&
                  (22'(p_len_w) == flen_r)     &&
                  (flen_r      != 22'd0)       &&
                  (p_sp_w      == 1'b0);

  wire [7:0] expected_w = ms_prev(ram_q_r) + 8'd1;
  wire [7:0] lost_w     = cur_w.seq - expected_w;
  //! The first accepted PDU locks, whatever the clock source. A playback clock that has not converged,
  //! or a gPTP step, unlocks no stream (Milan v1.2 4.4.2.3)
  wire lock_ok_w  = 1'b1;
  wire lock_now_w = !ms_locked(ram_q_r) && lock_ok_w;
  wire seq_mm_w   = ms_locked(ram_q_r) && (ms_settle(ram_q_r) == '0) &&
                    (cur_w.seq != expected_w);
  //! MEDIA_RESET counts a toggle of mr (Table 5.6). The first accepted PDU after a bind only gives the
  //! level to compare with
  wire mr_toggle_w = ms_mrsd(ram_q_r) && (cur_w.mr != ms_prevmr(ram_q_r));

  //! MON_STATE after an accepted PDU
  logic [31:0] monst_next_w;
  always_comb begin : monst_calc
    monst_next_w        = ram_q_r;
    monst_next_w[21:14] = p_chans_w;                  // wire_chans
    monst_next_w[22]    = cur_w.mr;                   // prev_mr
    monst_next_w[23]    = 1'b1;                       // mr_seeded
    monst_next_w[7:0]   = cur_w.seq;                  // prev_seq
    if (!ms_locked(ram_q_r)) begin
      if (lock_ok_w) monst_next_w[12] = 1'b1;         // media_locked
      monst_next_w[11:8] = 4'(SETTLE_C);
    end
    else if (ms_settle(ram_q_r) != '0)
      monst_next_w[11:8] = ms_settle(ram_q_r) - 4'd1;
  end : monst_calc

  //! the next counter to add to: the lowest number first
  logic [3:0] inc_next_w;
  always_comb begin : inc_pick
    inc_next_w = 4'd15;
    for (int k = 11; k >= 0; k--)
      if (inc_list_r[k]) inc_next_w = 4'(k);
  end : inc_pick

  //! What this cycle's verdict marks in the interval, for each context: decoded once, so that a mark in the
  //! last cycle of an interval still counts in it. All of it comes from the PDU: the playback buffer's own
  //! trouble has its own CSR counts and is no MEDIA_RESET.
  logic [11:0] iv_set_w [N_LISTENERS_P];
  always_comb begin : iv_events
    for (int s = 0; s < N_LISTENERS_P; s++) iv_set_w[s] = '0;
    if (mst_r == M_PDEC_S) begin
      if (!fmt_ok_w)
        iv_set_w[ev_s_r] = 12'b1 << C_UF_C;
      else
        iv_set_w[ev_s_r] =
            (12'b1 << C_FRX_C)
          | (cur_w.tu     ? (12'b1 << C_TU_C) : 12'b0)
          | (cur_w.late   ? (12'b1 << C_LT_C) : 12'b0)
          | (cur_w.early  ? (12'b1 << C_ET_C) : 12'b0)
          | (seq_mm_w     ? (12'b1 << C_SM_C) : 12'b0)
          | (mr_toggle_w  ? (12'b1 << C_MR_C) : 12'b0);
    end
  end : iv_events

  // ======================================================================
  //  What the engine writes. It goes before software
  // ======================================================================
  logic            eng_we_w;
  logic [AW_C-1:0] eng_waddr_w;
  logic [31:0]     eng_wdata_w;

  always_comb begin : eng_write_mux
    eng_we_w    = 1'b0;
    eng_waddr_w = '0;
    eng_wdata_w = '0;
    unique case (mst_r)
      M_PWR_S : begin
        eng_we_w = 1'b1;
        unique case (wrph_r)
          4'd0 : begin
            eng_waddr_w = laddr(ev_s_r, W_MONST_C);
            eng_wdata_w = monst_r;
          end
          4'd1 : begin
            eng_waddr_w = laddr(ev_s_r, W_LTS_C);
            eng_wdata_w = cur_w.ts;
          end
          default : begin
            eng_waddr_w = laddr(ev_s_r, W_LTSD_C);
            eng_wdata_w = cur_w.tsd;
          end
        endcase
      end
      M_PSEQ_S : begin
        eng_we_w    = 1'b1;
        eng_waddr_w = laddr(ev_s_r, W_MONST_C);
        eng_wdata_w = monst_r;
      end
      M_INC_S : begin
        if (w11_mode_r) begin
          if (inc_rd_q_r) begin
            eng_we_w    = 1'b1;
            eng_waddr_w = laddr(ev_s_r, W_DEPKT_C);
            eng_wdata_w = {ram_q_r[31:16] + ddrop_add_r,
                           ram_q_r[15:0]  + dpdu_add_r};
          end
        end
        else if (sil_mode_r) begin
          if (wrph_r == 4'd1) begin
            eng_we_w    = 1'b1;
            eng_waddr_w = laddr(ev_s_r, W_CNT0_C | 5'(C_MU_C));
            eng_wdata_w = ram_q_r + 32'd1;
          end
          else if (wrph_r == 4'd3) begin
            eng_we_w    = 1'b1;
            eng_waddr_w = laddr(ev_s_r, W_MONST_C);
            eng_wdata_w = ram_q_r & ~32'h0000_1000;   // clear media_locked
          end
        end
        else if (bind_zero_r) begin
          eng_we_w    = 1'b1;
          eng_waddr_w = laddr(ev_s_r, W_CNT0_C | 5'(zero_idx_r));
          eng_wdata_w = 32'd0;
        end
        else if (inc_list_r != '0 && inc_rd_q_r) begin
          eng_we_w    = 1'b1;
          eng_waddr_w = laddr(ev_s_r, W_CNT0_C | 5'(inc_next_w));
          //! FRAMES_RX gets the interval's number of frames (#726), every other counter one
          eng_wdata_w = ram_q_r + ((5'(inc_next_w) == 5'(C_FRX_C))
                                   ? 32'(frx_add_r) : 32'd1);
        end
      end
      M_BDEC_S : begin
        unique case (wrph_r)
          4'd0 : begin
            eng_we_w    = 1'b1;
            eng_waddr_w = laddr(ev_s_r, W_MONST_C);
            //! prev_seq and wire_chans stay; the lock, the settle count and the mr level go. The
            //! level was the last talker's: kept, the new one's first PDU could count as a toggle
            eng_wdata_w = {ram_q_r[31:24], 2'b00, ram_q_r[21:14],
                           2'b00, 4'd0, ram_q_r[7:0]};
          end
          4'd1 : begin
            eng_we_w    = 1'b1;
            eng_waddr_w = laddr(ev_s_r, W_SID_LO_C);
            eng_wdata_w = sid0_i[31:0];
          end
          4'd2 : begin
            eng_we_w    = 1'b1;
            eng_waddr_w = laddr(ev_s_r, W_SID_HI_C);
            eng_wdata_w = sid0_i[63:32];
          end
          4'd3 : begin
            eng_we_w    = 1'b1;
            eng_waddr_w = laddr(ev_s_r, W_FMT_LO_C);
            eng_wdata_w = fmt0_i[31:0];
          end
          4'd4 : begin
            eng_we_w    = 1'b1;
            eng_waddr_w = laddr(ev_s_r, W_FMT_HI_C);
            eng_wdata_w = fmt0_i[63:32];
          end
          default : ;                               //! 5: context > 0, w0 to w3 are software's
        endcase
      end
      default : ;
    endcase
  end : eng_write_mux

  wire ext_wr_ok_w = lctx_wr_en_i && !eng_we_w;
  assign ram_we_w    = eng_we_w | ext_wr_ok_w;
  assign ram_waddr_w = eng_we_w ? eng_waddr_w : lctx_wr_addr_i[AW_C-1:0];
  assign ram_wdata_w = eng_we_w ? eng_wdata_w : lctx_wr_data_i;
  always_comb lctx_wr_rdy_o = ext_wr_ok_w;

  // ======================================================================
  //  What the engine reads. Software gets the port when the engine is idle
  // ======================================================================
  always_comb begin : rd_mux
    ram_raddr_w = laddr(ev_s_r, W_MONST_C);
    unique case (mst_r)
      M_IDLE_S  : ram_raddr_w = ext_rd_go_w
                    ? lctx_rd_addr_i[AW_C-1:0]
                    : laddr(disp_s_w, (disp_s_w == '0) ? W_MONST_C
                                                       : W_FMT_LO_C);
      M_PFRD2_S : ram_raddr_w = laddr(ev_s_r, W_FMT_HI_C);
      M_PFRD3_S : ram_raddr_w = laddr(ev_s_r, W_MONST_C);
      M_BRD_S   : ram_raddr_w = laddr(ev_s_r, W_MONST_C);
      M_INC_S   : begin
        if (w11_mode_r)
          ram_raddr_w = laddr(ev_s_r, W_DEPKT_C);
        else if (sil_mode_r)
          ram_raddr_w = (wrph_r == 4'd0)
                        ? laddr(ev_s_r, W_CNT0_C | 5'(C_MU_C))
                        : laddr(ev_s_r, W_MONST_C);
        else
          ram_raddr_w = laddr(ev_s_r, W_CNT0_C | 5'(inc_next_w));
      end
      default   : ram_raddr_w = laddr(ev_s_r, W_MONST_C);
    endcase
  end : rd_mux

  // ======================================================================
  //  Copies of the counters outside the RAM: context 0's outputs and the GET_COUNTERS table
  // ======================================================================
  //! any write to a record of context 0, the engine's or software's, also reaches its outputs
  wire        leg_hit_w  = ram_we_w && (ram_waddr_w[AW_C-1:5] == '0);
  wire [4:0]  leg_word_w = ram_waddr_w[4:0];

  //! The GET_COUNTERS table: every context's ten counters. It copies each write to the RAM, so the
  //! RAM's read port stays the engine's.
  //! NO reset ON PURPOSE: the mirror shadows a BRAM that has none either.
  //! Both power up all-zero (Xilinx GSR / Verilator zero-init), and every
  //! later word arrives by write-through, so a reset clause adds nothing -
  //! except that it FORBIDS distributed-RAM inference and turns the array
  //! into N x 10 x 32 fabric flops + a read mux (measured: +894 LUT /
  //! +2,560 FF on the 8x8, the DRC UTLZ-1 round of 2026-07-28).
  //! One write, and one read that names context and counter: all that a distributed RAM can do.
  wire cntw_hit_w = ram_we_w &&
                    (ram_waddr_w[4:0] >= W_CNT0_C) &&
                    (ram_waddr_w[4:0] < W_CNT0_C + 5'd10) &&
                    (32'(ram_waddr_w[AW_C-1:5]) < N_LISTENERS_P);
  wire [3:0] cntw_col_w = 4'(ram_waddr_w[4:0] - W_CNT0_C);

  //! a number of no context reads context 0
  wire [IDXW_C-1:0] diag_ridx_w = (32'(diag_idx_i) < N_LISTENERS_P)
                                  ? diag_idx_i[IDXW_C-1:0] : '0;

  localparam int unsigned MIRW_C = $clog2(N_LISTENERS_P * 16);
  (* ram_style = "distributed" *)
  logic [31:0] cnt_mirror_r [N_LISTENERS_P * 16];
  always_ff @(posedge clk_i) begin : mirror_wr
    if (cntw_hit_w)
      cnt_mirror_r[MIRW_C'(32'(ram_waddr_w[AW_C-1:5]) * 16 + 32'(cntw_col_w))]
        <= ram_wdata_w;
  end : mirror_wr
  always_comb begin : diag_read
    unique case (diag_col_i)
      C_TV_C  : diag_q_o = tv_cnt_r [diag_ridx_w];
      C_TNV_C : diag_q_o = tnv_cnt_r[diag_ridx_w];
      default : diag_q_o = cnt_mirror_r[MIRW_C'(32'(diag_ridx_w) * 16
                                                + 32'(diag_col_i))];
    endcase
  end : diag_read
  assign cnt_ts_valid_o     = tv_cnt_r [0];
  assign cnt_ts_not_valid_o = tnv_cnt_r[0];

  always_ff @(posedge clk_i) begin : ctx_walker
    if (!rst_n) begin
      mst_r       <= M_IDLE_S;
      pq_cnt_r    <= '0;
      pq_wp_r     <= '0;
      pq_rp_r     <= '0;
      cur_idx_r   <= '0;
      for (int q = 0; q < int'(PQ_DEPTH_C); q++) pq_v_r[q] <= '0;
      rem_r       <= '0;
      acc_r       <= '0;
      for (int s2 = 0; s2 < N_LISTENERS_P; s2++) begin
        tv_cnt_r[s2]  <= '0;
        tnv_cnt_r[s2] <= '0;
      end
      ev_s_r      <= '0;
      fmt_r       <= '0;
      flen_r      <= '0;
      monst_r     <= '0;
      wrph_r      <= '0;
      inc_list_r  <= '0;
      zero_idx_r  <= '0;
      inc_rd_q_r  <= 1'b0;
      bind_zero_r <= 1'b0;
      w11_mode_r  <= 1'b0;
      sil_mode_r  <= 1'b0;
      dpdu_add_r  <= '0;
      ddrop_add_r <= '0;
      bind_pend_r  <= '0;
      sil_pend_r   <= '0;
      sil_si_r     <= '0;
      iv_pend_r    <= '0;
      frx_add_r    <= '0;
      for (int s = 0; s < N_LISTENERS_P; s++) frx_acc_r[s] <= '0;
      iv_res_list_r <= '0;
      iv_res_s_r    <= '0;
      locked_sh_r  <= '0;
      for (int s = 0; s < N_LISTENERS_P; s++) begin
        chans_sh_r[s]    <= '0;
        sil_ms_r[s]      <= '0;
        iv_seen_r[s]     <= '0;
        dpdu_pend_r[s]   <= '0;
        ddrop_pend_r[s]  <= '0;
      end
      cnt_media_locked_o       <= '0;
      cnt_media_unlocked_o     <= '0;
      cnt_stream_interrupted_o <= '0;
      cnt_seq_mismatch_o       <= '0;
      cnt_ts_uncertain_o       <= '0;
      cnt_unsupported_fmt_o    <= '0;
      cnt_frames_rx_o          <= '0;
      cnt_media_reset_o        <= '0;
      cnt_late_ts_o            <= '0;
      cnt_early_ts_o           <= '0;
      media_locked_o   <= 1'b0;
      dirty_p_o        <= '0;
      pdu_accept_p_o   <= 1'b0;
      pdu_accept_idx_o <= '0;
      pdu_enq_p_o      <= 1'b0;
      pdu_done_p_o     <= 1'b0;
      pdu_done_mask_o  <= '0;
      wire_chans_o     <= '0;
      last_ts_o        <= '0;
      last_tsd_o       <= '0;
      lctx_rd_data_o   <= '0;
      lctx_rd_valid_o  <= 1'b0;
    end
    else begin
      dirty_p_o       <= '0;
      pdu_accept_p_o  <= 1'b0;
      pdu_done_p_o    <= 1'b0;
      pdu_enq_p_o     <= penq_w;
      lctx_rd_valid_o <= 1'b0;

      // ---- the queue of PDUs ---------------------------------------------
      //! a new PDU takes the write entry; the pick takes it at once or the oldest that waits, and either
      //! way the read pointer passes it
      if (penq_w) begin
        pq_v_r[pq_wp_r] <= mvec_w;
        pq_wp_r         <= pq_wp_r + 2'd1;
      end
      if (pdisp_new_w || pdisp_w) begin
        cur_idx_r <= pdisp_new_w ? pq_wp_r : pq_rp_r;
        pq_rp_r   <= pq_rp_r + 2'd1;
      end
      unique case ({penq_w && !pdisp_new_w, pdisp_w})
        2'b01   : pq_cnt_r <= pq_cnt_r - 2'd1;
        2'b10   : pq_cnt_r <= pq_cnt_r + 2'd1;
        default : ;                     //! 2'b11 (one in, one out) holds it
      endcase

      // ---- events that wait for the walk --------------------------------
      for (int s = 0; s < N_LISTENERS_P; s++) begin
        if (bind_rise_i[s]) bind_pend_r[s] <= 1'b1;
        //! an unbind unlocks through the same walk as a silence, so MEDIA_UNLOCKED counts it. The
        //! counters stay until the next bind, which clears both of the pair
        if (bind_fall_i[s] && locked_sh_r[s]) sil_pend_r[s] <= 1'b1;
        if (depkt_pdu_p_i && (32'(depkt_pdu_idx_i) == s) &&
            !(&dpdu_pend_r[s]))
          dpdu_pend_r[s] <= dpdu_pend_r[s] + DEPKT_PEND_W_C'(1);
        if (depkt_drop_p_i && depkt_drop_mask_i[s] &&
            !(&ddrop_pend_r[s]))
          ddrop_pend_r[s] <= ddrop_pend_r[s] + DEPKT_PEND_W_C'(1);
        if (ms_tick_r && locked_sh_r[s]) begin
          if (32'(sil_ms_r[s]) >= UNLOCK_MS_C - 1) begin
            sil_pend_r[s] <= 1'b1;
            sil_ms_r[s]   <= '0;
            //! an interruption needs a bound, started input. This edge decides: an unbind or a stop
            //! after it does not undo it (#762)
            if (bound_i[s] && !bind_fall_i[s] && !stopped_i[s])
              sil_si_r[s] <= 1'b1;
          end
          else sil_ms_r[s] <= sil_ms_r[s] + 7'd1;
        end
      end

      // ---- the walk -------------------------------------------------------
      unique case (mst_r)
        M_IDLE_S : begin
          inc_list_r  <= '0;
          bind_zero_r <= 1'b0;
          w11_mode_r  <= 1'b0;
          sil_mode_r  <= 1'b0;
          inc_rd_q_r  <= 1'b0;
          wrph_r      <= '0;
          zero_idx_r  <= '0;
          if (pcont_w || pdisp_new_w || pdisp_w) begin
            //! the PDU goes before a bind of the same cycle: the bind's walk then clears what it counted
            ev_s_r <= disp_s_w;
            rem_r  <= disp_v_w & ~onehot(disp_s_w);
            if (!pcont_w) acc_r <= '0;
            if (disp_s_w == '0) begin
              fmt_r <= fmt0_i;              //! stream-0 format alias
              mst_r <= M_PFRD3_S;           //! MON_STATE is already being read
            end
            else mst_r <= M_PFRD2_S;        //! FMT_LO is already being read
          end
          //! w11: a half-full count at once, the others when no bind or unlock waits
          else if (depkt_urg_w ||
                   ((bind_pend_r == '0) && (sil_pend_r == '0) && depkt_any_w)) begin
            for (int s = N_LISTENERS_P-1; s >= 0; s--)
              if (dpdu_pend_r[s] != '0 || ddrop_pend_r[s] != '0) begin
                ev_s_r      <= IDXW_C'(s);
                dpdu_add_r  <= 16'(dpdu_pend_r[s]);
                ddrop_add_r <= 16'(ddrop_pend_r[s]);
              end
            w11_mode_r <= 1'b1;
            mst_r      <= M_INC_S;
          end
          else if (bind_pend_r != '0) begin
            for (int s = N_LISTENERS_P-1; s >= 0; s--)
              if (bind_pend_r[s]) ev_s_r <= IDXW_C'(s);
            mst_r <= M_BRD_S;
          end
          else if (sil_pend_r != '0) begin
            for (int s = N_LISTENERS_P-1; s >= 0; s--)
              if (sil_pend_r[s]) ev_s_r <= IDXW_C'(s);
            sil_mode_r <= 1'b1;
            mst_r      <= M_INC_S;
          end
          else if (iv_res_list_r != '0) begin
            //! an interrupted walk goes on before a new interval's
            ev_s_r        <= iv_res_s_r;
            inc_list_r    <= iv_res_list_r;
            iv_res_list_r <= '0;
            mst_r         <= M_INC_S;
          end
          else if (iv_go_w) begin
            //! end of an interval; the last block below clears the marks in this same cycle
            ev_s_r     <= iv_s_w;
            inc_list_r <= iv_seen_r[iv_s_w];
            frx_add_r  <= frx_acc_r[iv_s_w];
            if (iv_seen_r[iv_s_w] != '0)
              dirty_p_o[iv_s_w] <= 1'b1;
            mst_r      <= M_INC_S;
          end
          else if (ext_rd_go_w) begin
            mst_r <= M_EXTRD_S;
          end
        end

        M_PFRD2_S : begin
          fmt_r[31:0] <= ram_q_r;
          mst_r       <= M_PFRD3_S;
        end
        M_PFRD3_S : begin
          if (ev_s_r != '0) fmt_r[63:32] <= ram_q_r;
          //! the format field may come from the PDU: the verdict demands that the two are equal
          flen_r <= frame_octets(f_cpf_w, f_spf_w, p_format_w);
          mst_r <= M_PDEC_S;
        end

        M_PDEC_S : begin
          if (!fmt_ok_w) begin
            //! UNSUPPORTED_FORMAT is marked by iv_events. The PDU was still received, so its
            //! sequence_num is kept and the next one shows no gap (#775). Nothing else changes
            monst_r <= {ram_q_r[31:8], cur_w.seq};
            mst_r   <= M_PSEQ_S;
            //! the PDU's last context
            if (rem_r == '0) begin
              pdu_done_p_o    <= 1'b1;
              pdu_done_mask_o <= acc_r;
            end
          end
          else begin
            pdu_accept_p_o     <= 1'b1;
            pdu_accept_idx_o   <= 4'(ev_s_r);
            acc_r              <= acc_r | onehot(ev_s_r);
            if (rem_r == '0) begin
              pdu_done_p_o    <= 1'b1;
              pdu_done_mask_o <= acc_r | onehot(ev_s_r);
            end
            chans_sh_r[ev_s_r] <= p_chans_w;
            sil_ms_r[ev_s_r]   <= '0;
            if (lock_now_w) locked_sh_r[ev_s_r] <= 1'b1;
            dirty_p_o[ev_s_r] <= 1'b1;
            monst_r <= monst_next_w;
            //! in flip-flops, because one more step of the walk for each PDU would delay every verdict
            if (cur_w.tv) tv_cnt_r[ev_s_r]  <= tv_cnt_r[ev_s_r]  + 32'd1;
            else          tnv_cnt_r[ev_s_r] <= tnv_cnt_r[ev_s_r] + 32'd1;
            //! a gap interrupts only an input that is started at this moment (#762)
            inc_list_r <=
                (lock_now_w  ? (12'b1 << C_ML_C) : 12'b0)
              | ((seq_mm_w && lost_w >= 8'(INTERRUPT_MIN_LOST_C)
                  && !stopped_i[ev_s_r])
                             ? (12'b1 << C_SI_C) : 12'b0);
            wrph_r <= '0;
            mst_r  <= M_PWR_S;
          end
        end

        M_PWR_S : begin
          if (wrph_r == 4'd2) begin
            wrph_r <= '0;
            mst_r  <= M_INC_S;
          end
          else wrph_r <= wrph_r + 4'd1;
        end

        M_PSEQ_S : mst_r <= M_IDLE_S;

        M_INC_S : begin
          if (w11_mode_r) begin
            if (!inc_rd_q_r) inc_rd_q_r <= 1'b1;
            else begin
              //! a pulse in this cycle is kept
              dpdu_pend_r[ev_s_r]  <= dpdu_pend_r[ev_s_r]
                                      - DEPKT_PEND_W_C'(dpdu_add_r)
                                      + ((depkt_pdu_p_i &&
                                          32'(depkt_pdu_idx_i) == 32'(ev_s_r))
                                         ? DEPKT_PEND_W_C'(1) : '0);
              ddrop_pend_r[ev_s_r] <= ddrop_pend_r[ev_s_r]
                                      - DEPKT_PEND_W_C'(ddrop_add_r)
                                      + ((depkt_drop_p_i &&
                                          depkt_drop_mask_i[ev_s_r])
                                         ? DEPKT_PEND_W_C'(1) : '0);
              inc_rd_q_r <= 1'b0;
              w11_mode_r <= 1'b0;
              mst_r      <= M_IDLE_S;
            end
          end
          else if (sil_mode_r) begin
            unique case (wrph_r)
              4'd0 : wrph_r <= 4'd1;              // MEDIA_UNLOCKED is being read
              4'd1 : begin                         // and written
                dirty_p_o[ev_s_r] <= 1'b1;
                wrph_r <= 4'd2;
              end
              4'd2 : wrph_r <= 4'd3;              // MON_STATE is being read
              default : begin                      // and written
                locked_sh_r[ev_s_r]  <= 1'b0;
                sil_ms_r[ev_s_r]     <= '0;
                sil_pend_r[ev_s_r]   <= 1'b0;
                sil_si_r[ev_s_r]     <= 1'b0;
                sil_mode_r <= 1'b0;
                wrph_r     <= '0;
                if (sil_si_r[ev_s_r]) begin
                  inc_list_r <= 12'b1 << C_SI_C;
                  mst_r      <= M_INC_S;
                end
                else mst_r <= M_IDLE_S;
              end
            endcase
          end
          else if (bind_zero_r) begin
            if (zero_idx_r == 4'd9) begin
              bind_zero_r <= 1'b0;
              zero_idx_r  <= '0;
              dirty_p_o[ev_s_r] <= 1'b1;
              mst_r <= M_IDLE_S;
            end
            else zero_idx_r <= zero_idx_r + 4'd1;
          end
          else if (inc_list_r == '0) begin
            mst_r <= M_IDLE_S;
          end
          else begin
            //! A PDU interrupts the walk over the counters, because only two PDUs can wait for their
            //! verdict. A counter that is being written is finished; the rest waits in iv_res_list_r.
            if (!inc_rd_q_r) begin
              if ((penq_w || pq_cnt_r != '0) && (iv_res_list_r == '0)) begin
                iv_res_list_r <= inc_list_r;
                iv_res_s_r    <= ev_s_r;
                inc_list_r    <= '0;
                mst_r         <= M_IDLE_S;
              end
              else inc_rd_q_r <= 1'b1;
            end
            else begin
              inc_list_r[inc_next_w] <= 1'b0;
              inc_rd_q_r <= 1'b0;
              if ((penq_w || pq_cnt_r != '0) && (iv_res_list_r == '0)) begin
                iv_res_list_r <= inc_list_r & ~(12'b1 << inc_next_w);
                iv_res_s_r    <= ev_s_r;
                inc_list_r    <= '0;
                mst_r         <= M_IDLE_S;
              end
            end
          end
        end

        M_BRD_S : mst_r <= M_BDEC_S;

        M_BDEC_S : begin
          if (wrph_r == 4'd0) begin
            locked_sh_r[ev_s_r] <= 1'b0;
            sil_ms_r[ev_s_r]    <= '0;
            tv_cnt_r[ev_s_r]    <= '0;
            tnv_cnt_r[ev_s_r]   <= '0;
            //! an unlock that still waits belongs to the last binding. Counted after the clear, it would
            //! leave MEDIA_UNLOCKED above MEDIA_LOCKED, which Table 5.6 does not allow
            sil_pend_r[ev_s_r]   <= 1'b0;
            sil_si_r[ev_s_r]     <= 1'b0;
            //! so does the rest of an interrupted walk
            if (iv_res_s_r == ev_s_r) iv_res_list_r <= '0;
            //! w0 to w3 of the other contexts are software's
            wrph_r <= (ev_s_r == '0) ? 4'd1 : 4'd5;
          end
          else if (wrph_r == 4'd4 || wrph_r == 4'd5) begin
            bind_pend_r[ev_s_r] <= 1'b0;
            bind_zero_r <= 1'b1;
            zero_idx_r  <= '0;
            wrph_r      <= '0;
            mst_r       <= M_INC_S;
          end
          else wrph_r <= wrph_r + 4'd1;
        end

        M_EXTRD_S : begin
          //! the context number is cut to the width in use: a higher one would read outside the arrays
          unique case (lctx_rd_addr_i[4:0])
            (W_CNT0_C | 5'(C_TV_C))  :
              lctx_rd_data_o <= tv_cnt_r [IDXW_C'(lctx_rd_addr_i[7:5])];
            (W_CNT0_C | 5'(C_TNV_C)) :
              lctx_rd_data_o <= tnv_cnt_r[IDXW_C'(lctx_rd_addr_i[7:5])];
            default : lctx_rd_data_o <= ram_q_r;
          endcase
          lctx_rd_valid_o <= 1'b1;
          mst_r <= M_IDLE_S;
        end

        default : mst_r <= M_IDLE_S;
      endcase

      // ---- the marks of the interval -------------------------------------
      //! The only writer. A mark in the cycle of the tick counts in the interval that ends, one in the cycle
      //! of the commit in the next. A bind clears the marks but keeps this cycle's own
      for (int s = 0; s < N_LISTENERS_P; s++) begin
        if ((mst_r == M_BDEC_S) && (wrph_r == 4'd0) && (32'(ev_s_r) == s))
        begin
          iv_seen_r[s] <= iv_set_w[s];
          iv_pend_r[s] <= 1'b0;
          frx_acc_r[s] <= {31'd0, iv_set_w[s][C_FRX_C]};
        end
        else begin
          if (iv_go_w && (32'(iv_s_w) == s)) begin
            iv_seen_r[s] <= iv_set_w[s];
            frx_acc_r[s] <= {31'd0, iv_set_w[s][C_FRX_C]};
          end
          else begin
            iv_seen_r[s] <= iv_seen_r[s] | iv_set_w[s];
            if (iv_set_w[s][C_FRX_C])
              frx_acc_r[s] <= frx_acc_r[s] + 32'd1;
          end
          if (iv_tick_r && ((iv_seen_r[s] | iv_set_w[s]) != '0))
            iv_pend_r[s] <= 1'b1;
          else if (iv_go_w && (32'(iv_s_w) == s))
            iv_pend_r[s] <= 1'b0;
        end
      end

      // ---- context 0's outputs --------------------------------------------
      if (leg_hit_w) begin
        unique case (leg_word_w)
          W_LTS_C                  : last_ts_o                <= ram_wdata_w;
          W_LTSD_C                 : last_tsd_o               <= ram_wdata_w;
          (W_CNT0_C | 5'(C_ML_C))  : cnt_media_locked_o       <= ram_wdata_w;
          (W_CNT0_C | 5'(C_MU_C))  : cnt_media_unlocked_o     <= ram_wdata_w;
          (W_CNT0_C | 5'(C_SI_C))  : cnt_stream_interrupted_o <= ram_wdata_w;
          (W_CNT0_C | 5'(C_SM_C))  : cnt_seq_mismatch_o       <= ram_wdata_w;
          (W_CNT0_C | 5'(C_MR_C))  : cnt_media_reset_o        <= ram_wdata_w;
          (W_CNT0_C | 5'(C_TU_C))  : cnt_ts_uncertain_o       <= ram_wdata_w;
          (W_CNT0_C | 5'(C_UF_C))  : cnt_unsupported_fmt_o    <= ram_wdata_w;
          (W_CNT0_C | 5'(C_LT_C))  : cnt_late_ts_o            <= ram_wdata_w;
          (W_CNT0_C | 5'(C_ET_C))  : cnt_early_ts_o           <= ram_wdata_w;
          (W_CNT0_C | 5'(C_FRX_C)) : cnt_frames_rx_o          <= ram_wdata_w;
          default : ;
        endcase
      end


      media_locked_o <= locked_sh_r[0];
      wire_chans_o   <= chans_sh_r[rsel_w];
    end
  end : ctx_walker

endmodule

`default_nettype wire
