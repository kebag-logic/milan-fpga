/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * KL_aaf_rx_depacketizer: gives out the samples of the AAF PDUs that a Stream Input accepted.
 *
 * It watches the receive stream and never holds it. A frame is stored whole; when the monitor has its
 * verdicts, the payload is read out once for each Stream Input in pdu_done_mask_i. The datapath leaves
 * a stopped input out of it: its FRAMES_RX counts the PDU, but it gets no samples.
 *
 * Verdict: this module judges no PDU. KL_avtp_rx_monitor_ctx pulses pdu_enq_p_i when it has queued the
 * PDU of a frame, and later pdu_done_p_i when it has judged it (#948).
 *
 * Drop: a frame whose PDU was not queued is forgotten at its last beat. A frame that finds the store
 * full, or that ends before its payload does, is lost whole and counted in drops_o.
 *
 * Output: one AXI-Stream frame per PDU and input, tuser the input, samples in the order of the wire
 * (big-endian, channels interleaved). Every beat has eight octets; the last is filled up with zeros.
 * The payload starts at octet 38 of the frame, or 42 behind a VLAN tag, so each output beat is put
 * together from two stored words: the end of the last one, held in hold_r, and the next.
 *
 * Presentation time: hdr_p_o gives the timestamp before the samples, at least PAY_LEAD_CYC_P cycles
 * ahead, so that KL_render_queue can choose their place first (#632).
 *
 * Reasons, and how to change it: docs/design/LISTENER_PATH.md.
 */

`default_nettype none

module KL_aaf_rx_depacketizer #(
  parameter int N_STREAMS_P      = 1,     //! number of Stream Inputs
  parameter int FIFO_DEPTH_BYTES = 2048,  //! size of the frame store in octets
  parameter int PAY_LEAD_CYC_P   = 0      //! least number of cycles from hdr_p_o to the first
                                          //! beat of the payload; 0: no wait
)(
  input  wire         clk_i,              //! the only clock
  input  wire         rst_n,              //! synchronous reset, active low

  //! --- the receive stream, only watched ------------------------------------
  input  wire [63:0]  s_tdata_i,
  input  wire [7:0]   s_tkeep_i,
  input  wire         s_tvalid_i,
  input  wire         s_tready_i,
  input  wire         s_tlast_i,

  //! --- verdicts from the monitor -------------------------------------------
  input  wire         pdu_enq_p_i,        //! pulse, three cycles after a frame's eighth beat:
                                          //! its PDU is in the monitor's queue
  input  wire         pdu_done_p_i,       //! pulse: the oldest queued PDU has all its verdicts
  input  wire [N_STREAMS_P-1:0] pdu_done_mask_i, //! the inputs that get its payload

  //! --- the samples ----------------------------------------------------------
  output logic [63:0] m_axis_tdata,
  output logic [7:0]  m_axis_tkeep,
  output logic        m_axis_tvalid,
  output logic        m_axis_tlast,       //! last beat of a PDU
  // spec-fixed 4-bit stream index (upper bits structurally 0 below N=16)
  // verilator coverage_off
  output logic [3:0]  m_axis_tuser,       //! the input this PDU is for
  // verilator coverage_on
  input  wire         m_axis_tready,

  //! --- the presentation time, before the samples (#632) ---------------------
  output logic        hdr_p_o,            //! one cycle: the next two are valid, and
                                          //! m_axis_tuser too
  output logic [31:0] hdr_ts_o,           //! avtp_timestamp
  output logic        hdr_tv_o,           //! tv: the timestamp has a meaning

  //! --- counts ----------------------------------------------------------------
  output logic [15:0] pdus_o,             //! payloads given out; one per input
  output logic [15:0] drops_o,            //! frames lost: the store was full, or the frame
                                          //! ended before its payload did
  output logic        pdu_out_p_o,        //! pulse: a payload was given out
  // spec-fixed 4-bit stream index (upper bits structurally 0 below N=16)
  // verilator coverage_off
  output logic [3:0]  pdu_out_idx_o,      //! the input it was for
  // verilator coverage_on
  output logic        drop_p_o,           //! pulse: a frame with an accepted PDU was lost
  output logic [N_STREAMS_P-1:0] drop_mask_o //! the inputs that lost it
);

  // ------------------------------------------------------------------ //
  // Which frame a verdict is for                                         //
  // ------------------------------------------------------------------ //
  wire tap_acc_w = s_tvalid_i && s_tready_i;

  //! The parser matches on a frame's eighth beat, and pdu_enq_p_i follows 3 cycles after that beat. The
  //! next frame's eighth beat is at least 8 cycles away, so the pulse is for the frame that passed its
  //! own last. A frame may end on that beat (one channel at 48 kHz is 62 octets), so the store takes the
  //! stream 3 cycles late: then it knows whether the PDU was queued before it takes the frame's end.
  localparam int ENQ_LAT_C = 3;
  logic [3:0] tbc_r;                      //! beats of the frame on the stream, up to 8
  logic       taw_r;                      //! its pulse may still come
  logic       tq_r;                       //! its pulse has come
  wire        tp7_w     = tap_acc_w && (tbc_r == 4'd7);
  wire        enq_tap_w = pdu_enq_p_i && taw_r;

  always_ff @(posedge clk_i) begin : tap_attrib
    if (!rst_n) begin
      tbc_r <= '0;
      taw_r <= 1'b0;
      tq_r  <= 1'b0;
    end
    else begin
      if (enq_tap_w) begin
        taw_r <= 1'b0;
        tq_r  <= 1'b1;
      end
      if (tap_acc_w) begin
        if (tbc_r != 4'd8) tbc_r <= tbc_r + 4'd1;
        if (s_tlast_i)     tbc_r <= '0;
      end
      if (tp7_w) begin
        taw_r <= 1'b1;
        tq_r  <= 1'b0;
      end
    end
  end : tap_attrib

  //! the stream, ENQ_LAT_C cycles late. The data has no reset, so that it can be a shift register: it
  //! is read only with its valid bit
  logic [ENQ_LAT_C-1:0] dv_r;
  logic [ENQ_LAT_C-1:0] dl_r;
  logic [63:0]          dd_r [ENQ_LAT_C];
  logic [7:0]           dk_r [ENQ_LAT_C];
  always_ff @(posedge clk_i) begin : tap_delay_valid
    if (!rst_n) dv_r <= '0;
    else        dv_r <= {dv_r[ENQ_LAT_C-2:0], tap_acc_w};
  end : tap_delay_valid
  always_ff @(posedge clk_i) begin : tap_delay_data
    dl_r    <= {dl_r[ENQ_LAT_C-2:0], s_tlast_i};
    dd_r[0] <= s_tdata_i;
    dk_r[0] <= s_tkeep_i;
    for (int i = 1; i < ENQ_LAT_C; i++) begin
      dd_r[i] <= dd_r[i-1];
      dk_r[i] <= dk_r[i-1];
    end
  end : tap_delay_data
  wire        in_acc    = dv_r[ENQ_LAT_C-1];
  wire [63:0] w_tdata_w = dd_r[ENQ_LAT_C-1];
  wire [7:0]  w_tkeep_w = dk_r[ENQ_LAT_C-1];
  wire        w_tlast_w = dl_r[ENQ_LAT_C-1];

  // ------------------------------------------------------------------ //
  // Is the frame kept?                                                   //
  // ------------------------------------------------------------------ //
  logic [3:0] bc_r;                       //! beats of the frame at the store, up to 8
  logic       good_r;                     //! its PDU was queued
  wire        m7_w      = in_acc && (bc_r == 4'd7);
  wire        q7_w      = tq_r || enq_tap_w;
  wire        fw_good_w = good_r || (m7_w && q7_w);

  //! A frame is kept only with its whole payload (#948). data_len follows the VLAN flag, in beat 4;
  //! from there on wowe_r says how much is still to come. A frame with a queued PDU has at least eight
  //! beats, so its end is never before beat 4.
  logic        wvlan_r;                   //! the frame has a VLAN tag
  logic [16:0] wowe_r;                    //! octets of payload after the beats seen so far
  wire  [3:0]  wkeep_n_w = 4'(w_tkeep_w[0]) + 4'(w_tkeep_w[1]) +
                           4'(w_tkeep_w[2]) + 4'(w_tkeep_w[3]) +
                           4'(w_tkeep_w[4]) + 4'(w_tkeep_w[5]) +
                           4'(w_tkeep_w[6]) + 4'(w_tkeep_w[7]);
  wire  [15:0] wlen_w    = wvlan_r ? {w_tdata_w[55:48], w_tdata_w[63:56]}
                                   : {w_tdata_w[23:16], w_tdata_w[31:24]};
  wire         wshort_w  = (wowe_r > 17'(wkeep_n_w));

  always_ff @(posedge clk_i) begin : write_verdict
    if (!rst_n) begin
      bc_r    <= '0;
      good_r  <= 1'b0;
      wvlan_r <= 1'b0;
      wowe_r  <= '0;
    end
    else begin
      if (m7_w) good_r <= q7_w;
      if (in_acc) begin
        if (bc_r != 4'd8) bc_r <= bc_r + 4'd1;
        if (bc_r == 4'd1)
          wvlan_r <= (w_tdata_w[39:32] == 8'h81) && (w_tdata_w[47:40] == 8'h00);
        //! beat 4 has the octets 32 to 39 of the frame; the payload ends at 38 or 42 + data_len
        if (bc_r == 4'd4)
          wowe_r <= wvlan_r ? 17'(wlen_w) + 17'd2
                            : ((wlen_w > 16'd2) ? 17'(wlen_w) - 17'd2 : 17'd0);
        else if (bc_r > 4'd4)
          wowe_r <= (wowe_r > 17'd8) ? wowe_r - 17'd8 : 17'd0;
        if (w_tlast_w) begin
          bc_r    <= '0;
          good_r  <= 1'b0;
          wvlan_r <= 1'b0;
          wowe_r  <= '0;
        end
      end
    end
  end : write_verdict

  // ------------------------------------------------------------------ //
  // The frame store: a FIFO whose first frame can be read again          //
  // ------------------------------------------------------------------ //
  //! After a pass the read pointer goes back to the frame's start; the last pass frees its space. A
  //! word is {tlast, tdata}. The store, its read registers and the queues' masks have no reset, so that
  //! they can be RAM: each is read only where a pointer or a valid bit, which have one, allows it.
  localparam int FW_C = $clog2(FIFO_DEPTH_BYTES / 8);   //! word address bits
  localparam int FD_C = 1 << FW_C;
  logic [64:0]   fmem_r [FD_C];
  logic [FW_C:0] wp_r;                    //! the next word written
  logic [FW_C:0] wc_r;                    //! end of the last frame that was kept
  logic [FW_C:0] fs_r;                    //! start of the first frame
  logic [FW_C:0] rp_r;                    //! the next word read
  logic [FW_C:0] pn_r;                    //! words taken in this pass
  logic          drop_r;                  //! the frame that arrives is being dropped
  wire           full_w = (wp_r == {~fs_r[FW_C], fs_r[FW_C-1:0]});
  wire           wdrop_w = full_w || drop_r;
  wire           tl_w    = in_acc && w_tlast_w;
  //! the PDU was queued and its payload is not whole
  wire           trunc_w = tl_w && fw_good_w && !wdrop_w && wshort_w;
  wire           ovf_w   = tl_w && (wdrop_w || trunc_w);

  always_ff @(posedge clk_i) begin : store_write
    if (in_acc && !wdrop_w) fmem_r[wp_r[FW_C-1:0]] <= {w_tlast_w, w_tdata_w};
  end : store_write

  always_ff @(posedge clk_i) begin : store_write_ptr
    if (!rst_n) begin
      wp_r   <= '0;
      wc_r   <= '0;
      drop_r <= 1'b0;
    end
    else if (in_acc) begin
      if (wdrop_w) begin
        drop_r <= !w_tlast_w;
        if (w_tlast_w) wp_r <= wc_r;
      end
      else begin
        wp_r <= wp_r + 1'b1;
        if (w_tlast_w) begin
          if (fw_good_w && !wshort_w) wc_r <= wp_r + 1'b1;
          else                        wp_r <= wc_r;
        end
      end
    end
  end : store_write_ptr

  //! two registers behind the RAM: its own read register and the output's
  logic          ff_valid, ff_last, ff_ready;
  logic [63:0]   ff_data;
  logic [64:0]   qa_r, qb_r;
  logic          va_r, vb_r;
  logic          rewind_w, release_w;
  wire           adv_b_w = ff_ready || !vb_r;
  wire           adv_a_w = adv_b_w || !va_r;
  wire           fetch_w = adv_a_w && (rp_r != wc_r);
  assign ff_valid = vb_r;
  assign ff_data  = qb_r[63:0];
  assign ff_last  = qb_r[64];
  wire           pop_w  = ff_valid && ff_ready;

  always_ff @(posedge clk_i) begin : store_read_data
    if (adv_a_w) qa_r <= fmem_r[rp_r[FW_C-1:0]];
    if (adv_b_w) qb_r <= qa_r;
  end : store_read_data

  always_ff @(posedge clk_i) begin : store_read_ptr
    if (!rst_n) begin
      va_r <= 1'b0;
      vb_r <= 1'b0;
      rp_r <= '0;
      fs_r <= '0;
      pn_r <= '0;
    end
    else if (rewind_w) begin
      va_r <= 1'b0;
      vb_r <= 1'b0;
      rp_r <= fs_r;
      pn_r <= '0;
    end
    else begin
      if (adv_b_w) vb_r <= va_r;
      if (adv_a_w) va_r <= fetch_w;
      if (fetch_w) rp_r <= rp_r + 1'b1;
      if (release_w) begin
        fs_r <= fs_r + pn_r + 1'b1;
        pn_r <= '0;
      end
      else if (pop_w) pn_r <= pn_r + 1'b1;
    end
  end : store_read_ptr

  // ------------------------------------------------------------------ //
  // The queue of verdicts                                                //
  // ------------------------------------------------------------------ //
  //! One entry for each pdu_enq_p_i, in that order. It is done when both are known: whether the store kept
  //! the frame, and who gets its samples. The monitor has at most three PDUs without a verdict, and
  //! one more entry can wait a cycle to leave, so four are enough.
  localparam int RQ_LOG2_C = 2;
  logic [RQ_LOG2_C:0]       rq_ap_r, rq_vp_r, rq_rp_r;   //! next to take, to get its mask, to leave
  logic [(1 << RQ_LOG2_C)-1:0] rq_res_r;                 //! the store has decided
  logic [(1 << RQ_LOG2_C)-1:0] rq_com_r;                 //! ...the frame was kept
  logic [(1 << RQ_LOG2_C)-1:0] rq_drp_r;                 //! ...the frame was lost
  logic [N_STREAMS_P-1:0]   rq_msk_r [1 << RQ_LOG2_C];   //! the inputs that get the samples
  logic [RQ_LOG2_C:0]       te_r;                        //! the entry of the last pulse
  wire [RQ_LOG2_C-1:0]      rq_a_w = rq_ap_r[RQ_LOG2_C-1:0];
  wire [RQ_LOG2_C-1:0]      rq_h_w = rq_rp_r[RQ_LOG2_C-1:0];
  //! a frame with a queued PDU ends at the store
  wire                      fate_w = tl_w && fw_good_w;
  wire [RQ_LOG2_C-1:0]      fate_e_w = enq_tap_w ? rq_a_w : te_r[RQ_LOG2_C-1:0];
  wire                      retire_w = (rq_rp_r != rq_vp_r) && rq_res_r[rq_h_w];

  //! The inputs of every frame that was kept, in the order of the store. 64 entries are enough: such a
  //! frame has at least eight beats, so 2048 octets hold 32
  localparam int IDXQ_LOG2_C = 6;
  logic [N_STREAMS_P-1:0]   idxq_r [(1 << IDXQ_LOG2_C)];
  logic [IDXQ_LOG2_C-1:0]   idxq_wp_r, idxq_rp_r;
  logic                     idxq_pop_w;

  always_ff @(posedge clk_i) begin : verdict_queue
    if (!rst_n) begin
      rq_ap_r   <= '0;
      rq_vp_r   <= '0;
      rq_rp_r   <= '0;
      rq_res_r  <= '0;
      rq_com_r  <= '0;
      rq_drp_r  <= '0;
      te_r      <= '0;
      idxq_wp_r <= '0;
      idxq_rp_r <= '0;
      drop_p_o  <= 1'b0;
      drop_mask_o <= '0;
    end
    else begin
      drop_p_o <= 1'b0;
      //! a pulse without a frame cannot come from the monitor; its entry then leaves with nothing kept
      if (pdu_enq_p_i) begin
        rq_res_r[rq_a_w] <= !taw_r;
        rq_com_r[rq_a_w] <= 1'b0;
        rq_drp_r[rq_a_w] <= 1'b0;
        rq_ap_r          <= rq_ap_r + 1'b1;
        if (taw_r) te_r <= rq_ap_r;
      end
      if (fate_w) begin
        rq_res_r[fate_e_w] <= 1'b1;
        rq_com_r[fate_e_w] <= !wdrop_w && !wshort_w;
        rq_drp_r[fate_e_w] <= wdrop_w || wshort_w;
      end
      if (pdu_done_p_i) begin
        rq_msk_r[rq_vp_r[RQ_LOG2_C-1:0]] <= pdu_done_mask_i;
        rq_vp_r <= rq_vp_r + 1'b1;
      end
      if (retire_w) begin
        rq_rp_r <= rq_rp_r + 1'b1;
        //! the mask may be empty: then the reader skips the frame
        if (rq_com_r[rq_h_w]) begin
          idxq_r[idxq_wp_r] <= rq_msk_r[rq_h_w];
          idxq_wp_r         <= idxq_wp_r + 1'b1;
        end
        if (rq_drp_r[rq_h_w] && (rq_msk_r[rq_h_w] != '0)) begin
          drop_p_o    <= 1'b1;
          drop_mask_o <= rq_msk_r[rq_h_w];
        end
      end
      if (idxq_pop_w) idxq_rp_r <= idxq_rp_r + 1'b1;
    end
  end : verdict_queue

  // ------------------------------------------------------------------ //
  // Reading a frame: header, payload, rest                               //
  // ------------------------------------------------------------------ //
  typedef enum logic [1:0] {
    R_HDR_S,      //! up to the first octets of the payload
    R_PAY_S,      //! gives out the payload
    R_FLUSH_S     //! passes over the rest of the frame
  } rstate_t;

  rstate_t rstate_r;

  logic [2:0]  rbeat_r;       //! beat of the header
  logic        vlan_r;        //! the frame has a VLAN tag
  logic [15:0] remain_r;      //! octets of payload still to give out
  logic [63:0] hold_r;        //! the end of the last word, 2 octets or 6. 64 bits, or Vivado reports
                              //! a select out of range (8-524)

  //! so many octets of an output beat come from hold_r
  wire [2:0] k_w = vlan_r ? 3'd6 : 3'd2;

  //! octet j of a stored word
  function automatic [7:0] fbyte(input [63:0] w, input [2:0] j);
    fbyte = w[8*j +: 8];
  endfunction

  //! the last output beat needs no stored word: hold_r has all of it
  wire hold_only_w = (rstate_r == R_PAY_S) && (remain_r <= 16'(k_w));
  //! The frame's last word leaves the payload's end in hold_r. It is then taken not now but with that last
  //! beat, so the pass always ends on the beat with tlast (#948)
  wire keep_w      = ff_last && (remain_r > 16'd8) &&
                     (remain_r <= 16'd8 + 16'(k_w));
  logic lead_ok_w;
  wire emit_w      = (rstate_r == R_PAY_S) && lead_ok_w && (hold_only_w || ff_valid);
  wire last_beat_w = (remain_r <= 16'd8);

  //! the output beat: hold_r first, then the stored word, then zeros
  always_comb begin : out_assemble
    for (int j = 0; j < 8; j++) begin
      logic [7:0] b;
      if (3'(j) < k_w) b = hold_r[8*j +: 8];
      else             b = fbyte(ff_data, 3'(j) - k_w);
      m_axis_tdata[8*j +: 8] = (16'(j) < remain_r) ? b : 8'h00;
    end
  end : out_assemble

  assign m_axis_tvalid = emit_w;
  assign m_axis_tkeep  = 8'hFF;
  assign m_axis_tlast  = emit_w && last_beat_w;

  // ------------------------------------------------------------------ //
  // One pass for each input that gets the samples, the lowest first      //
  // ------------------------------------------------------------------ //
  logic                   pass_r;     //! the frame's inputs are taken from the queue
  logic [N_STREAMS_P-1:0] rmask_r;    //! the inputs still to serve, this one included
  logic [3:0]             rs_r;       //! this pass's input
  function automatic [3:0] lowest(input [N_STREAMS_P-1:0] v);
    lowest = '0;
    for (int k = N_STREAMS_P-1; k >= 0; k--) if (v[k]) lowest = 4'(k);
  endfunction
  wire [N_STREAMS_P-1:0]  sq_head_w = idxq_r[idxq_rp_r];
  wire                    sq_ne_w   = (idxq_wp_r != idxq_rp_r);
  //! the frame's first word
  wire                    first_w   = (rstate_r == R_HDR_S) && (rbeat_r == '0) && !pass_r;
  wire [N_STREAMS_P-1:0]  rnext_w   = rmask_r & ~(N_STREAMS_P'(1) << rs_r);
  //! the frame's last word
  wire                    fend_w    = ff_valid && ff_ready && ff_last;
  assign rewind_w   = fend_w && (rnext_w != '0);
  assign release_w  = fend_w && (rnext_w == '0);
  assign idxq_pop_w = ff_valid && ff_ready && first_w;
  assign m_axis_tuser = rs_r;

  always_ff @(posedge clk_i) begin : pass_ctl
    if (!rst_n) begin
      pass_r  <= 1'b0;
      rmask_r <= '0;
      rs_r    <= '0;
    end
    else if (idxq_pop_w && !fend_w) begin
      pass_r  <= 1'b1;
      rmask_r <= sq_head_w;
      rs_r    <= lowest(sq_head_w);
    end
    else if (fend_w) begin
      pass_r  <= (rnext_w != '0);
      rmask_r <= rnext_w;
      rs_r    <= lowest(rnext_w);
    end
  end : pass_ctl

  //! a stored word is taken: in the header when the frame's inputs are known, in the payload with its output
  //! beat, afterwards always
  assign ff_ready = (rstate_r == R_HDR_S && (pass_r || sq_ne_w)) ||
                    (rstate_r == R_FLUSH_S) ||
                    (rstate_r == R_PAY_S && lead_ok_w && m_axis_tready &&
                     (hold_only_w ? ff_last : !keep_w));

  // ------------------------------------------------------------------ //
  // The presentation time                                                //
  // ------------------------------------------------------------------ //
  //! The AVTP header starts at octet 14 of the frame, or 18 behind a VLAN tag. tv is in its octet 1, the
  //! timestamp in its octets 12 to 15 (IEEE 1722-2016 4.4.4), so a tag moves both by half a beat.
  logic        tv_r;
  logic [15:0] ts_hi_r;               //! with a tag: the timestamp's upper half, from the beat before
  //! the VLAN flag in beat 1 itself; vlan_r has it one beat later
  wire vlan_b1_w = (fbyte(ff_data, 3'd4) == 8'h81) && (fbyte(ff_data, 3'd5) == 8'h00);
  wire hdr_beat_w = (rstate_r == R_HDR_S) && pop_w &&
                    (((rbeat_r == 3'd3) && !vlan_r) || ((rbeat_r == 3'd4) && vlan_r));
  always_ff @(posedge clk_i) begin : hdr_fields
    if (!rst_n) begin
      tv_r    <= 1'b0;
      ts_hi_r <= '0;
    end else if ((rstate_r == R_HDR_S) && pop_w) begin
      if (rbeat_r == 3'd1) tv_r <= !vlan_b1_w && ff_data[56];
      if ((rbeat_r == 3'd2) && vlan_r) tv_r <= ff_data[24];
      if (rbeat_r == 3'd3) ts_hi_r <= {fbyte(ff_data, 3'd6), fbyte(ff_data, 3'd7)};
    end
  end : hdr_fields
  assign hdr_p_o  = hdr_beat_w;
  assign hdr_tv_o = tv_r;
  assign hdr_ts_o = vlan_r ? {ts_hi_r, fbyte(ff_data, 3'd0), fbyte(ff_data, 3'd1)}
                           : {fbyte(ff_data, 3'd2), fbyte(ff_data, 3'd3),
                              fbyte(ff_data, 3'd4), fbyte(ff_data, 3'd5)};

  generate if (PAY_LEAD_CYC_P > 0) begin : g_lead
    localparam int LW_C = $clog2(PAY_LEAD_CYC_P + 1);
    logic [LW_C-1:0] lead_r;          //! cycles still to wait
    always_ff @(posedge clk_i) begin : lead_count
      if (!rst_n)            lead_r <= '0;
      else if (hdr_beat_w)   lead_r <= LW_C'(PAY_LEAD_CYC_P - 1);
      else if (lead_r != '0) lead_r <= lead_r - 1'b1;
    end : lead_count
    //! no beat of the payload can leave in the cycle of hdr_p_o, so that cycle needs no gate
    assign lead_ok_w = (lead_r == '0);
  end else begin : g_no_lead
    assign lead_ok_w = 1'b1;
  end endgenerate

  always_ff @(posedge clk_i) begin : read_fsm
    if (!rst_n) begin
      rstate_r <= R_HDR_S;
      rbeat_r  <= '0;
      vlan_r   <= 1'b0;
      remain_r <= '0;
      hold_r   <= '0;
      pdus_o   <= '0;
      drops_o  <= '0;
      pdu_out_p_o   <= 1'b0;
      pdu_out_idx_o <= '0;
    end
    else begin
      pdu_out_p_o <= 1'b0;
      if (ovf_w) drops_o <= drops_o + 16'd1;

      case (rstate_r)
        R_HDR_S : begin
          if (pop_w) begin
            rbeat_r <= (rbeat_r == 3'd7) ? 3'd7 : rbeat_r + 3'd1;
            //! no input gets it
            if (first_w && (sq_head_w == '0)) rstate_r <= R_FLUSH_S;
            if (rbeat_r == 3'd1)
              vlan_r <= (fbyte(ff_data, 3'd4) == 8'h81) &&
                        (fbyte(ff_data, 3'd5) == 8'h00);
            if (rbeat_r == 3'd4) begin
              if (!vlan_r) begin
                //! data_len in octets 34 and 35, payload from 38
                remain_r <= {fbyte(ff_data, 3'd2), fbyte(ff_data, 3'd3)};
                hold_r   <= {48'h0, fbyte(ff_data, 3'd7),
                                    fbyte(ff_data, 3'd6)};
                rstate_r <= R_PAY_S;
              end
              else begin
                //! data_len in octets 38 and 39, payload from 42
                remain_r <= {fbyte(ff_data, 3'd6), fbyte(ff_data, 3'd7)};
              end
            end
            if (rbeat_r == 3'd5 && vlan_r) begin
              hold_r   <= {16'h0,
                           fbyte(ff_data, 3'd7), fbyte(ff_data, 3'd6),
                           fbyte(ff_data, 3'd5), fbyte(ff_data, 3'd4),
                           fbyte(ff_data, 3'd3), fbyte(ff_data, 3'd2)};
              rstate_r <= R_PAY_S;
            end
            //! cannot happen: a frame that was kept has at least eight beats
            // verilator coverage_off
            if (ff_last) begin
              rstate_r <= R_HDR_S;
              rbeat_r  <= '0;
            end
            // verilator coverage_on
          end
        end

        R_PAY_S : begin
          if (emit_w && m_axis_tready) begin
            if (!hold_only_w)
              hold_r <= vlan_r
                ? {16'h0,
                   fbyte(ff_data, 3'd7), fbyte(ff_data, 3'd6),
                   fbyte(ff_data, 3'd5), fbyte(ff_data, 3'd4),
                   fbyte(ff_data, 3'd3), fbyte(ff_data, 3'd2)}
                : {48'h0, fbyte(ff_data, 3'd7), fbyte(ff_data, 3'd6)};
            if (last_beat_w) begin
              pdus_o        <= pdus_o + 16'd1;
              pdu_out_p_o   <= 1'b1;
              pdu_out_idx_o <= rs_r;
              remain_r      <= '0;
              rbeat_r       <= '0;
              //! this beat may also have taken the frame's last word
              rstate_r <= (pop_w && ff_last) ? R_HDR_S : R_FLUSH_S;
            end
            else begin
              remain_r <= remain_r - 16'd8;
            end
          end
          //! cannot happen: a frame is kept only with its whole payload
          // verilator coverage_off
          if (pop_w && ff_last && !(emit_w && m_axis_tready && last_beat_w)) begin
            rstate_r <= R_HDR_S;
            rbeat_r  <= '0;
            remain_r <= '0;
          end
          // verilator coverage_on
        end

        R_FLUSH_S : begin
          if (pop_w && ff_last) begin
            rstate_r <= R_HDR_S;
            rbeat_r  <= '0;
          end
        end


        // verilator coverage_off
        default : begin
          rstate_r <= R_HDR_S;
        end
        // verilator coverage_on
      endcase
    end
  end : read_fsm

endmodule

`default_nettype wire
