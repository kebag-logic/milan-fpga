/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * KL_chan_map_capture: chooses for every channel of every talker which sound it sends.
 *
 * Map: one entry for each channel of the pair slots of KL_aaf_packetizer, two for a slot:
 *   {en[12], half[11], src[10:8], idxh[7:4], idx[3:0]}
 *   en    0: the channel is silent
 *   src   0 silence, 1 the I2S pair, 2 the TDM pair idx, 4 the test tone, 5 the channel pair idx of the
 *         received stream idxh, 6 the same from the input buffer (INPUT_LOOPBACK_P); any other: silence
 *   half  0 the left sample of the pair, 1 the right one
 *
 * Walk: at every media tick, once per sample, the module goes through all slots and gives out one pair each, also for
 * a silent channel: a talker starts at its first pair and completes a sample at its last; a pair missing before that
 * leaves old samples. The walk must end before the next tick, 1041 cycles at 50 MHz. With the default sizes it takes
 * 866, 1 + (LB_PAIRS_C + 1) + N_SLOTS_P * (GAP_CYC_P + 2); INPUT_LOOPBACK_P adds 2 a slot.
 *
 * TDM: the pairs of a frame arrive one after the other, but all channels of a sample must be of one
 * instant (IEEE 1722-2016 7.3.5). So a frame is gathered in tdm_stage_r, moved as a whole to tdm_frame_r
 * when its last pair comes, and copied to tdm_walk_r at the tick (#617).
 *
 * LOOP, the way of a received stream back to a talker: a PDU brings six samples at once and the walk
 * takes one at a tick, so each pair of channels has a queue of 16. An empty queue repeats its last sample
 * (lb_dup_cnt_o), a full one loses its oldest (lb_skip_cnt_o).
 *
 * Recentre: after a change of the clock a queue may stay nearly empty or nearly full. A pulse on
 * lb_recentre_i brings it back to the middle at the next PDU (#645).
 *
 * There is one clock: every source has crossed into clk_i before.
 *
 * Reasons: docs/design/TALKER_PATH.md; for TDM also docs/design/TIME_SYNC.md, "Talker capture handoff",
 * and for the recentre docs/design/MEDIA_CLOCK_FOLLOWING.md, "Settle recentre".
 */

`default_nettype none

module KL_chan_map_capture #(
  parameter int INPUT_LOOPBACK_P = 0,      //! 1: src 6 reads the input buffer, on two extended ports
  parameter int unsigned N_SLOTS_P = 32,   //! pair slots
  parameter int unsigned N_TDM_P   = 8,    //! TDM channels kept
  //! pairs in a TDM frame, 1 to N_TDM_P/2 (#617)
  parameter int unsigned TDM_FRAME_PAIRS_P = (N_TDM_P < 2) ? 1 : N_TDM_P / 2,
  //! the pair of the frame that arrives last: the last one on a TDM bus, pair 0 where the I2S pair takes
  //! its place (#632, close_slot() of KL_media_if_latency_pkg)
  parameter int unsigned TDM_CLOSE_SLOT_P = TDM_FRAME_PAIRS_P - 1,
  parameter int unsigned GAP_CYC_P = 24,   //! cycles between two pairs, for the packetizer
  parameter int unsigned N_LB_STREAMS_P = 8, //! LOOP: received streams kept; 1 without a listener
  parameter int unsigned N_LB_CH_P      = 8  //! LOOP: channels kept of each; 2 without a listener
)(
  input  wire         clk_i,             //! the only clock
  input  wire         rst_n,             //! synchronous reset, active low

  //! --- writing the map ------------------------------------------------------
  input  wire         map_wr_en_i,       //! one-cycle strobe
  input  wire [$clog2(2*N_SLOTS_P)-1:0] map_wr_addr_i, //! the channel: {slot, 0 left or 1 right}
  input  wire [12:0]  map_wr_data_i,     //! its entry
  //! --- reading the map -------------------------------------------------------
  input  wire         map_rd_en_i,       //! one-cycle strobe
  input  wire [$clog2(2*N_SLOTS_P)-1:0] map_rd_addr_i, //! the channel
  //! {loop_fed[14], loop_mapped[13], entry[12:0]}. loop_mapped: some channel uses LOOP. loop_fed: a
  //! payload has arrived since the reset. Mapped but not fed is a fault; without the two bits it would
  //! look like a quiet stream
  output logic [14:0] map_rd_data_o,
  output logic        map_rd_valid_o,    //! map_rd_data_o is the answer, one cycle after the strobe
  //! all entries side by side, for the answer to GET_AUDIO_MAP
  output logic [2*N_SLOTS_P*13-1:0] map_flat_o,

  //! --- the I2S pair -----------------------------------------------------------
  input  wire         i2s_pair_valid_i,  //! pulse: a new pair
  input  wire [23:0]  i2s_l_i,
  input  wire [23:0]  i2s_r_i,

  //! --- the TDM pairs, those of a frame in the order of their number -----------
  //! The benches read this port to see that it is driven at all: on a bus that is quiet, the registers
  //! behind it look the same with and without a feed
  input  wire         tdm_pair_valid_i /* verilator public_flat_rd */,  //! latch pulse
  input  wire [3:0]   tdm_pair_slot_i,   //! number of the pair in the frame
  input  wire [23:0]  tdm_l_i,
  input  wire [23:0]  tdm_r_i,
  //! with the last pair of a frame: the time at which the frame began at the media interface, gPTP ns,
  //! low 32 bits (#632). It goes with the frame to tdm_walk_ns_o
  input  wire [31:0]  tdm_close_ns_i = 32'd0,

  //! --- the test tone, for both halves -------------------------------------------
  input  wire [23:0]  tone_smp_i,

  //! --- LOOP: the payload of the received streams, from KL_aaf_rx_depacketizer --
  //! Only watched, so lb_tvalid_i must be the accepted beats of that link (tvalid and tready). Without a
  //! listener the defaults stay and LOOP is silent
  input  wire [63+24*(INPUT_LOOPBACK_P != 0):0] lb_tdata_i  = 64'd0, //! two samples, first octet in [7:0];
                                         //! [87:64], with INPUT_LOOPBACK_P: the input buffer's sample
  input  wire         lb_tvalid_i = 1'b0,
  input  wire         lb_tlast_i  = 1'b0, //! end of the PDU
  input  wire [3:0]   lb_tuser_i  = 4'd0, //! the received stream
  //! per stream: channels in its frames, 4 bits each; 0 means 2
  input  wire [N_LB_STREAMS_P*4-1:0] lb_wire_chans_i = '0,
  //! per stream, pulse: it was unbound. Its queues are emptied, so that no old samples are sent
  input  wire [N_LB_STREAMS_P-1:0] lb_flush_i = '0,
  //! per stream, pulse: bring its queues back to the middle at the next PDU (#645)
  input  wire [N_LB_STREAMS_P-1:0] lb_recentre_i = '0,

  //! --- the media tick, once per sample: it starts a walk --------------------------
  input  wire         tick_i,

  //! --- the pairs, to KL_aaf_packetizer ---------------------------------------------
  output logic        pair_valid_o,      //! one-cycle pulse per pair
  output logic [4:0]  pair_slot_o,       //! its pair slot
  output logic [23:0] pair_l_o,
  output logic [23:0] pair_r_o,

  //! --- samples repeated and lost; both counts stop at 65535 ----------------------
  output logic [15:0] lb_dup_cnt_o,      //! LOOP: a queue was empty at a tick
  output logic [15:0] lb_skip_cnt_o,     //! LOOP: a sample was lost, in a full queue or before it
  output logic [15:0] tdm_dup_cnt_o,     //! TDM: a tick found no new frame
  output logic [15:0] tdm_skip_cnt_o,    //! TDM: a frame was replaced before a tick took it
  //! [31:0] tdm_close_ns_i of the frame in this walk. [39:32], with INPUT_LOOPBACK_P: the input buffer's
  //! {claim, read, address[5:0]}
  output logic [31+8*(INPUT_LOOPBACK_P != 0):0] tdm_walk_ns_o
);

  // ---------------------------------------------------------------------- //
  // Sizes                                                                   //
  // ---------------------------------------------------------------------- //
  localparam int unsigned SLOTW_C      = $clog2(N_SLOTS_P);
  localparam int unsigned N_TDM_PAIRS_C = (N_TDM_P < 2) ? 1 : N_TDM_P / 2;
  localparam int unsigned TDMPW_C      = (N_TDM_PAIRS_C <= 1) ? 1
                                                      : $clog2(N_TDM_PAIRS_C);
  //! LOOP: pairs per stream, pairs in all
  localparam int unsigned LB_PPS_C     = (N_LB_CH_P < 2) ? 1 : N_LB_CH_P / 2;
  localparam int unsigned LB_PAIRS_C   = N_LB_STREAMS_P * LB_PPS_C;
  localparam int unsigned LBPW_C       = (LB_PAIRS_C <= 1) ? 1
                                                      : $clog2(LB_PAIRS_C);
  //! a PDU's 6 samples and room for 10 more, against its late or early arrival
  localparam int unsigned LB_QDEPTH_C  = 16;
  localparam int unsigned LB_QPTRW_C   = $clog2(LB_QDEPTH_C);
  //! the fill after a PDU that a recentre aims at, the middle: then 5 samples are left when the next PDU's
  //! first one comes (#645)
  localparam int unsigned LB_TARGET_C  = (LB_QDEPTH_C + 6) / 2;
  //! that is, so many are left when a PDU begins
  localparam int unsigned LB_LEFT_C    = LB_TARGET_C - 6;
  //! width of the number of samples to repeat
  localparam int unsigned LB_HOLDW_C   = $clog2(LB_LEFT_C + 1);
  //! width of the number of samples to drop
  localparam int unsigned LB_DROPW_C   = $clog2(LB_QDEPTH_C - LB_LEFT_C + 1);
  //! {pair, place} can be a bit wider than this; that bit is then always 0
  localparam int unsigned LB_QAW_C     = $clog2(LB_PAIRS_C * LB_QDEPTH_C);
  localparam int unsigned LB_SKID_C    = 4;
  //! 0 to LB_PAIRS_C: the last one lets the last read arrive
  localparam int unsigned LB_POPW_C    = $clog2(LB_PAIRS_C + 1);

  //! src of a map entry
  localparam logic [2:0] SRC_ZERO_C = 3'd0, SRC_I2S_C = 3'd1, SRC_TDM_C = 3'd2,
                         SRC_TONE_C = 3'd4,
                         SRC_LOOP_C = 3'd5;

  // ---------------------------------------------------------------------- //
  // The map                                                                 //
  // ---------------------------------------------------------------------- //
  logic [12:0] map_r [2*N_SLOTS_P];

  for (genvar gmf = 0; gmf < 2*N_SLOTS_P; gmf++) begin : g_map_flat
    assign map_flat_o[gmf*13 +: 13] = map_r[gmf];
  end

  always_ff @(posedge clk_i) begin : map_write_port
    if (!rst_n) begin
      for (int s = 0; s < 2*N_SLOTS_P; s++) map_r[s] <= 13'h0000;
    end
    else if (map_wr_en_i) begin
      map_r[map_wr_addr_i] <= map_wr_data_i;
    end
  end : map_write_port

  //! some channel uses LOOP
  logic loop_mapped_w;
  always_comb begin : loop_mapped_scan
    loop_mapped_w = 1'b0;
    for (int s = 0; s < 2*N_SLOTS_P; s++) begin
      if (map_r[s][12] && (map_r[s][10:8] == SRC_LOOP_C)) loop_mapped_w = 1'b1;
    end
  end : loop_mapped_scan

  //! a payload has arrived since the reset. A flush does not clear it: it says that the listener is
  //! connected, not that a stream is there
  logic loop_fed_r;

  always_ff @(posedge clk_i) begin : map_read_port
    if (!rst_n) begin
      map_rd_data_o  <= 15'h0000;
      map_rd_valid_o <= 1'b0;
    end
    else begin
      map_rd_valid_o <= 1'b0;
      if (map_rd_en_i) begin
        map_rd_data_o  <= {loop_fed_r, loop_mapped_w,
                           map_r[map_rd_addr_i]};
        map_rd_valid_o <= 1'b1;
      end
    end
  end : map_read_port

  //! the last pair must be one that is kept
  if (TDM_FRAME_PAIRS_P < 1 || TDM_FRAME_PAIRS_P > N_TDM_PAIRS_C ||
      TDM_CLOSE_SLOT_P >= TDM_FRAME_PAIRS_P)
  begin : g_tdm_frame_guard
    $error("KL_chan_map_capture: TDM_FRAME_PAIRS_P=%0d must be 1..%0d (N_TDM_P/2) and TDM_CLOSE_SLOT_P=%0d below it. The strobe of a frame's closing pair closes it, so that pair must be one the TDM bucket keeps.",
           TDM_FRAME_PAIRS_P, N_TDM_PAIRS_C, TDM_CLOSE_SLOT_P);
  end : g_tdm_frame_guard

  // ---------------------------------------------------------------------- //
  // The I2S pair and the TDM frame                                          //
  // ---------------------------------------------------------------------- //
  logic [47:0] i2s_hold_r;               //! the newest I2S pair
  //! the frame that arrives
  logic [47:0] tdm_stage_r [N_TDM_PAIRS_C];
  //! the newest complete frame, and the time at which it began
  logic [47:0] tdm_frame_r [N_TDM_PAIRS_C] /* verilator public_flat_rd */;
  logic [31:0] tdm_frame_ns_r;

  wire [47:0] tdm_pair_w  = {tdm_l_i, tdm_r_i};
  wire        tdm_stage_w = tdm_pair_valid_i &&
                            (32'(tdm_pair_slot_i) < N_TDM_PAIRS_C);
  //! the last pair of a frame
  wire        tdm_close_w = tdm_pair_valid_i &&
                            (32'(tdm_pair_slot_i) == TDM_CLOSE_SLOT_P);

  always_ff @(posedge clk_i) begin : source_latch
    if (!rst_n) begin
      i2s_hold_r <= '0;
      for (int t = 0; t < N_TDM_PAIRS_C; t++) begin
        tdm_stage_r[t] <= '0;
        tdm_frame_r[t] <= '0;
      end
      tdm_frame_ns_r <= '0;
    end
    else begin
      if (i2s_pair_valid_i) i2s_hold_r <= {i2s_l_i, i2s_r_i};
      if (tdm_stage_w) tdm_stage_r[tdm_pair_slot_i[TDMPW_C-1:0]] <= tdm_pair_w;
      //! the last pair goes in directly, beside the ones before it
      if (tdm_close_w) begin
        for (int t = 0; t < N_TDM_PAIRS_C; t++)
          tdm_frame_r[t] <= (t == int'(TDM_CLOSE_SLOT_P)) ? tdm_pair_w
                                                          : tdm_stage_r[t];
        tdm_frame_ns_r <= tdm_close_ns_i;
      end
    end
  end : source_latch

  // ---------------------------------------------------------------------- //
  // LOOP, first part: two samples of a beat become pairs {left, right}      //
  // ---------------------------------------------------------------------- //
  //! The samples of a frame go through the channels in turn, starting again with every PDU (IEEE
  //! 1722-2016 7.3.5). A channel's number says whether it is left (even) or right (odd). A last left
  //! channel without a right one makes a pair with silence. KL_chan_map_render counts in the same way.
  //! Channels from N_LB_CH_P on are counted and not kept.
  logic [3:0]  lb_chpos_r;               //! channel of the beat's first sample

  //! channels of the stream; 0, before its first accepted PDU, means 2
  logic [3:0] lb_chans_raw_w;
  always_comb begin : lb_chans_lookup
    lb_chans_raw_w = 4'd0;
    for (int s = 0; s < N_LB_STREAMS_P; s++) begin
      if (32'(lb_tuser_i) == s) lb_chans_raw_w = lb_wire_chans_i[s*4 +: 4];
    end
  end : lb_chans_lookup
  wire [3:0] lb_chans_w = (lb_chans_raw_w == 4'd0) ? 4'd2 : lb_chans_raw_w;

  //! the next channel
  function automatic logic [3:0] lb_chwrap(input logic [3:0] ch,
                                           input logic [3:0] chans);
    lb_chwrap = ((4'(ch + 4'd1)) == chans) ? 4'd0 : 4'(ch + 4'd1);
  endfunction

  //! the queue of a stream's channel
  function automatic logic [LBPW_C-1:0] lb_addr(input logic [3:0] s,
                                                input logic [3:0] c);
    lb_addr = LBPW_C'(32'(s) * LB_PPS_C + (32'(c) >> 1));
  endfunction

  //! the two samples: 24 bits, the first octet on the wire is the highest; the fourth is empty
  wire [23:0] lb_smp0_w = {lb_tdata_i[7:0],   lb_tdata_i[15:8],
                           lb_tdata_i[23:16]};
  wire [23:0] lb_smp1_w = {lb_tdata_i[39:32], lb_tdata_i[47:40],
                           lb_tdata_i[55:48]};
  wire [3:0]  lb_ch0_w  = lb_chpos_r;
  wire [3:0]  lb_ch1_w  = lb_chwrap(lb_ch0_w, lb_chans_w);

  wire lb_ok_w = lb_tvalid_i && (32'(lb_tuser_i) < N_LB_STREAMS_P);
  wire lb_w0_w = lb_ok_w && (32'(lb_ch0_w) < N_LB_CH_P);
  wire lb_w1_w = lb_ok_w && (32'(lb_ch1_w) < N_LB_CH_P);

  //! Every index into a memory is a wire out here. As a variable inside the clocked block, Vivado tied one
  //! to a register's value of another cycle, though the simulation was right; on hardware the samples
  //! then went to the channel beside.
  wire [LBPW_C-1:0] lb_a0_w  = lb_addr(lb_tuser_i, lb_ch0_w);
  wire [LBPW_C-1:0] lb_a1_w  = lb_addr(lb_tuser_i, lb_ch1_w);
  wire [3:0]        lb_nxt_w = lb_tlast_i ? 4'd0
                                          : lb_chwrap(lb_ch1_w, lb_chans_w);

  //! a left sample that waits for its right one in the next beat. One is enough, as PDUs do not mix, and it
  //! never outlives its PDU
  logic        stash_vld_r;
  logic [23:0] stash_val_r;
  logic [3:0]  stash_strm_r;

  //! is it the frame's last channel?
  wire lb_last0_w = (32'(lb_ch0_w) == 32'(lb_chans_w) - 1);
  wire lb_last1_w = (32'(lb_ch1_w) == 32'(lb_chans_w) - 1);
  //! the first sample completes a pair: it is a right one, or a left one without a right
  wire cm0_v_w    = lb_w0_w && (lb_ch0_w[0] || lb_last0_w);
  wire [23:0] cm0_l_w = stash_vld_r ? stash_val_r : 24'd0;
  //! a pair is one of four combinations of the beat's {waiting left sample or 0, first, second}
  localparam logic [1:0] CF_STASH_SMP0_C = 2'd0,   //! {waiting, first}
                         CF_SMP0_ZERO_C  = 2'd1,   //! {first, 0}
                         CF_SMP0_SMP1_C  = 2'd2,   //! {first, second}
                         CF_SMP1_ZERO_C  = 2'd3;   //! {second, 0}
  wire [1:0] cm0_form_w = lb_ch0_w[0] ? CF_STASH_SMP0_C : CF_SMP0_ZERO_C;
  wire [LBPW_C-1:0] cm0_addr_w = lb_a0_w;
  //! the second sample goes with the first, or makes a pair with silence, or waits for the next beat
  wire lb_pair01_w = lb_w0_w && lb_w1_w && !lb_ch0_w[0] && !lb_last0_w;
  wire cm1_solo_v_w = !lb_pair01_w && lb_w1_w && !lb_ch1_w[0]
                      && (lb_last1_w || lb_tlast_i);
  wire cm1_v_w    = lb_pair01_w || cm1_solo_v_w;
  wire [1:0] cm1_form_w = lb_pair01_w ? CF_SMP0_SMP1_C : CF_SMP1_ZERO_C;
  wire [LBPW_C-1:0] cm1_addr_w = lb_pair01_w ? lb_a0_w : lb_a1_w;
  wire stash_open_w = !lb_pair01_w && lb_w1_w && !lb_ch1_w[0]
                      && !lb_last1_w && !lb_tlast_i;

  //! the waiting sample's stream is flushed
  logic stash_flush_w;
  always_comb begin : stash_flush_scan
    stash_flush_w = 1'b0;
    for (int s = 0; s < N_LB_STREAMS_P; s++) begin
      if (lb_flush_i[s] && (32'(stash_strm_r) == s)) stash_flush_w = 1'b1;
    end
  end : stash_flush_scan

  //! this beat's stream is flushed: its pairs must not enter the queue just emptied
  logic beat_flush_w;
  always_comb begin : beat_flush_scan
    beat_flush_w = 1'b0;
    for (int s = 0; s < N_LB_STREAMS_P; s++) begin
      if (lb_flush_i[s] && (32'(lb_tuser_i) == s)) beat_flush_w = 1'b1;
    end
  end : beat_flush_scan

  always_ff @(posedge clk_i) begin : loopback_deinterleave
    if (!rst_n) begin
      lb_chpos_r   <= 4'd0;
      loop_fed_r   <= 1'b0;
      stash_vld_r  <= 1'b0;
      stash_val_r  <= 24'd0;
      stash_strm_r <= 4'd0;
    end
    else begin
      //! any beat counts, also of a stream that is not kept
      if (lb_tvalid_i) loop_fed_r <= 1'b1;
      //! the channel moves on with every beat, also of a stream that is not kept
      if (lb_tvalid_i) begin
        lb_chpos_r  <= lb_nxt_w;
        stash_vld_r <= stash_open_w;
        if (stash_open_w) begin
          stash_val_r  <= lb_smp1_w;
          stash_strm_r <= lb_tuser_i;
        end
      end
      if (stash_flush_w) stash_vld_r <= 1'b0;
    end
  end : loopback_deinterleave

  // ---------------------------------------------------------------------- //
  // LOOP, second part: one queue for each pair of channels                  //
  // ---------------------------------------------------------------------- //
  logic [47:0] lb_q_r [LB_PAIRS_C * LB_QDEPTH_C]; //! all queues; read only what was written: no reset
  logic [LB_QPTRW_C-1:0] q_wr_r  [LB_PAIRS_C];
  logic [LB_QPTRW_C-1:0] q_rd_r  [LB_PAIRS_C];
  logic [LB_QPTRW_C:0]   q_cnt_r [LB_PAIRS_C];
  logic [LB_PAIRS_C-1:0] q_fed_r;                //! a sample has come since the last flush
  logic [LB_PAIRS_C-1:0] q_primed_r;             //! a whole PDU has come: samples may be taken
  logic [47:0] lb_hold_r [LB_PAIRS_C];           //! the sample that this walk sends
  //! the recentre: decided for a stream when a PDU begins, carried out for each pair by the next walks
  logic [N_LB_STREAMS_P-1:0] rc_arm_r;           //! asked for; waits for a PDU
  logic [N_LB_STREAMS_P-1:0] rc_dec_r;           //! decided; waits for a walk
  logic [LB_HOLDW_C-1:0]     rc_hold_r [N_LB_STREAMS_P]; //! too few: samples to repeat
  logic [LB_DROPW_C-1:0] rc_drop_r [N_LB_STREAMS_P]; //! too many: samples to drop
  logic [LB_HOLDW_C-1:0]     act_hold_r [LB_PAIRS_C]; //! still to repeat, one each walk
  logic [LB_DROPW_C-1:0] act_drop_r [N_LB_STREAMS_P]; //! to drop in this walk

  //! ---- before the queues ------------------------------------------------
  //! A beat can complete two pairs, and the memory takes one a cycle, so they wait here. An entry says which
  //! of the four combinations a pair is and of which beat; the beat itself is stored once.
  logic [1:0]        skid_form_r [LB_SKID_C];
  logic [1:0]        skid_beat_r [LB_SKID_C];
  logic [LBPW_C-1:0] skid_addr_r [LB_SKID_C];
  logic [3:0]        skid_strm_r [LB_SKID_C];
  logic [LB_SKID_C-1:0] skid_v_r;
  logic [1:0]        skid_wp_r, skid_rp_r;
  logic [2:0]        skid_cnt_r;
  //! the beats: {waiting left sample or 0, first, second}. No reset: a beat is read only through an entry
  //! written with it. A new beat never takes the place of one in use, for each has an entry and there
  //! are as many places as entries.
  logic [71:0]       beat_bank_r [LB_SKID_C];
  logic [1:0]        beat_wp_r;

  //! one entry leaves each cycle; one that a flush has struck out writes nothing
  wire skid_drain_w = (skid_cnt_r != 3'd0);
  wire push_ram_w   = skid_drain_w && skid_v_r[skid_rp_r];
  wire [LBPW_C-1:0] push_pair_w = skid_addr_r[skid_rp_r];
  wire [71:0]       head_beat_w = beat_bank_r[skid_beat_r[skid_rp_r]];
  logic [47:0]      push_data_w;
  always_comb begin : head_commit_word
    unique case (skid_form_r[skid_rp_r])
      CF_STASH_SMP0_C : push_data_w = {head_beat_w[71:48], head_beat_w[47:24]};
      CF_SMP0_ZERO_C  : push_data_w = {head_beat_w[47:24], 24'd0};
      CF_SMP0_SMP1_C  : push_data_w = {head_beat_w[47:24], head_beat_w[23:0]};
      default         : push_data_w = {head_beat_w[23:0],  24'd0};
    endcase
  end : head_commit_word

  //! Is there room for the beat's pairs? If not the new ones are lost and counted. That needs beats less
  //! than eight cycles apart, which a MAC does not make. Pairs lost to a flush are not counted.
  wire [2:0] skid_free_w = 3'(LB_SKID_C) - skid_cnt_r
                           + (skid_drain_w ? 3'd1 : 3'd0);
  wire skid_acc0_w = cm0_v_w && !beat_flush_w && (skid_free_w >= 3'd1);
  wire skid_acc1_w = cm1_v_w && !beat_flush_w
                     && (skid_free_w >= (cm0_v_w ? 3'd2 : 3'd1));
  wire skid_ovf0_w = cm0_v_w && !beat_flush_w && !skid_acc0_w;
  wire skid_ovf1_w = cm1_v_w && !beat_flush_w && !skid_acc1_w;
  //! the first place takes the first sample's pair, or else the second's
  wire enq0_v_w = cm0_v_w ? skid_acc0_w : skid_acc1_w;
  wire [1:0]        enq0_form_w = cm0_v_w ? cm0_form_w : cm1_form_w;
  wire [LBPW_C-1:0] enq0_addr_w = cm0_v_w ? cm0_addr_w : cm1_addr_w;
  wire enq1_v_w = cm0_v_w && skid_acc1_w;
  wire [1:0] skid_wp0_w = skid_wp_r;
  wire [1:0] skid_wp1_w = skid_wp_r + 2'd1;
  wire [1:0] skid_enq_n_w = 2'(enq0_v_w) + 2'(enq1_v_w);

  //! entries that a flush strikes out
  logic [LB_SKID_C-1:0] skid_kill_w;
  always_comb begin : skid_kill_scan
    skid_kill_w = '0;
    for (int k = 0; k < int'(LB_SKID_C); k++) begin
      for (int s = 0; s < N_LB_STREAMS_P; s++) begin
        if (skid_v_r[k] && lb_flush_i[s] && (32'(skid_strm_r[k]) == s))
          skid_kill_w[k] = 1'b1;
      end
    end
  end : skid_kill_scan

  // ---- the walk's states -------------------------------------------------- //
  typedef enum logic [1:0] {
    CM_IDLE_S,     //! waits for a media tick
    CM_POP_S,      //! takes one sample from every LOOP queue
    CM_STEP_S,     //! gives out the pair of a slot
    CM_GAP_S       //! waits GAP_CYC_P cycles
  } cstate_t;

  cstate_t                st_r;
  logic                   tick_pend_r;   //! a tick waits for its walk
  logic                   tick_late_r;   //! it came during the walk before
  logic [LB_POPW_C-1:0]   pop_idx_r;     //! the queue whose turn it is
  wire  [LBPW_C-1:0]      pop_pair_w = pop_idx_r[LBPW_C-1:0];
  wire pop_visit_w = (st_r == CM_POP_S) && (32'(pop_idx_r) < LB_PAIRS_C);
  //! A queue gives nothing before its stream's first whole PDU: taken earlier, the samples would run out
  //! while the PDU still arrives
  wire [LB_QPTRW_C:0] pop_cnt_w = q_cnt_r[pop_pair_w];
  //! a recentre repeats: nothing is taken, and no count moves
  wire pop_hold_w = pop_visit_w && (act_hold_r[pop_pair_w] != '0);
  wire pop_act_w = pop_visit_w && q_primed_r[pop_pair_w]
                   && (pop_cnt_w != '0) && !pop_hold_w;
  //! a recentre drops, but never the queue's last sample
  wire [LB_QPTRW_C:0] pop_drop_n_w =
      ((LB_QPTRW_C+1)'(act_drop_r[32'(pop_pair_w) / LB_PPS_C]) < pop_cnt_w)
          ? (LB_QPTRW_C+1)'(act_drop_r[32'(pop_pair_w) / LB_PPS_C]) : pop_cnt_w - 1'b1;
  //! empty at a tick: the last sample is repeated and counted
  wire pop_dup_w = pop_visit_w && q_primed_r[pop_pair_w]
                   && q_fed_r[pop_pair_w] && (pop_cnt_w == '0) && !pop_hold_w;
  //! where to read, and how many samples leave
  wire [LB_QPTRW_C-1:0] pop_rd_w = q_rd_r[pop_pair_w]
                                   + LB_QPTRW_C'(pop_drop_n_w);
  wire [LB_QPTRW_C:0]   pop_n_w  = (LB_QPTRW_C+1)'(1)
                                   + pop_drop_n_w;
  wire [LBPW_C+LB_QPTRW_C-1:0] pop_raddr_w  = {pop_pair_w, pop_rd_w};
  wire [LBPW_C+LB_QPTRW_C-1:0] push_waddr_w = {push_pair_w,
                                               q_wr_r[push_pair_w]};

  //! a sample arrives, counted after the one taken in the same cycle from the same queue
  wire push_same_w = push_ram_w && pop_act_w && (push_pair_w == pop_pair_w);
  wire [LB_QPTRW_C:0] push_pop_n_w = push_same_w ? pop_n_w : '0;
  wire [LB_QPTRW_C:0] push_cnt1_w = q_cnt_r[push_pair_w] - push_pop_n_w;
  wire push_drop_w = push_ram_w && (32'(push_cnt1_w) == LB_QDEPTH_C);
  wire [LB_QPTRW_C-1:0] push_rd1_w = q_rd_r[push_pair_w]
                                     + LB_QPTRW_C'(push_pop_n_w);

  //! a PDU of the stream has ended
  logic [LB_PAIRS_C-1:0] prime_set_w;
  always_comb begin : prime_set_scan
    prime_set_w = '0;
    for (int pp = 0; pp < int'(LB_PAIRS_C); pp++) begin
      if (lb_ok_w && lb_tlast_i && (32'(lb_tuser_i) == pp / int'(LB_PPS_C)))
        prime_set_w[pp] = 1'b1;
    end
  end : prime_set_scan

  logic [LB_PAIRS_C-1:0] flush_clr_w;
  always_comb begin : flush_clr_scan
    flush_clr_w = '0;
    for (int pp = 0; pp < int'(LB_PAIRS_C); pp++) begin
      for (int s = 0; s < N_LB_STREAMS_P; s++) begin
        if (lb_flush_i[s] && (s == pp / int'(LB_PPS_C)))
          flush_clr_w[pp] = 1'b1;
      end
    end
  end : flush_clr_scan

  //! The recentre is decided at a PDU's first beat, by what is left of the PDU before: a walk during the
  //! new one then cannot disturb the count. The stream's first pair decides for all its pairs, so they
  //! stay together.
  logic lb_sof_r;                                //! the next beat begins a PDU
  wire [LBPW_C-1:0]   rc_pair_w  = lb_addr(lb_tuser_i, 4'd0);
  wire [LB_QPTRW_C:0] rc_left_w  = q_cnt_r[rc_pair_w];
  wire rc_pdu_start_w = lb_ok_w && lb_sof_r;
  wire rc_short_w     = (32'(rc_left_w) < LB_LEFT_C);
  wire rc_over_w      = (32'(rc_left_w) > LB_LEFT_C);
  wire [LB_HOLDW_C-1:0] rc_hold_n_w = rc_short_w
                          ? LB_HOLDW_C'(LB_LEFT_C - 32'(rc_left_w)) : '0;
  wire [LB_DROPW_C-1:0] rc_drop_n_w = rc_over_w
                          ? LB_DROPW_C'(32'(rc_left_w) - LB_LEFT_C) : '0;
  //! all pairs of a stream act in the same walks
  wire walk_start_w = (st_r == CM_IDLE_S) && tick_pend_r;

  //! up to three samples can be lost in a cycle: one from a full queue, two before it
  wire [1:0] skip_inc_w = 2'(push_drop_w) + 2'(skid_ovf0_w)
                          + 2'(skid_ovf1_w);
  wire [16:0] skip_sum_w = 17'(lb_skip_cnt_o) + 17'(skip_inc_w);
  wire [16:0] dup_sum_w  = 17'(lb_dup_cnt_o) + 17'(pop_dup_w);

  always_ff @(posedge clk_i) begin : beat_bank_write
    if (enq0_v_w) beat_bank_r[beat_wp_r] <= {cm0_l_w, lb_smp0_w, lb_smp1_w};
  end : beat_bank_write

  //! a sample read from the memory arrives one cycle later
  logic [47:0]       q_rdata_r;
  logic              pop_ret_v_r;
  logic [LBPW_C-1:0] pop_ret_pair_r;

  always_ff @(posedge clk_i) begin : loop_queue_engine
    if (!rst_n) begin
      for (int pp = 0; pp < int'(LB_PAIRS_C); pp++) begin
        q_wr_r[pp]     <= '0;
        q_rd_r[pp]     <= '0;
        q_cnt_r[pp]    <= '0;
        lb_hold_r[pp]  <= 48'd0;
        act_hold_r[pp] <= '0;
      end
      for (int s = 0; s < N_LB_STREAMS_P; s++) begin
        rc_hold_r[s] <= '0;
        rc_drop_r[s] <= '0;
        act_drop_r[s] <= '0;
      end
      q_fed_r        <= '0;
      q_primed_r     <= '0;
      lb_sof_r       <= 1'b1;
      rc_arm_r       <= '0;
      rc_dec_r       <= '0;
      skid_v_r       <= '0;
      //! read only when written, so no reset is needed; but without one Verilator 5.050 fails with an
      //! internal error (V3Gate.cpp:986) when LOOP is not connected
      for (int k = 0; k < int'(LB_SKID_C); k++) begin
        skid_form_r[k] <= '0;
        skid_beat_r[k] <= '0;
      end
      beat_wp_r      <= 2'd0;
      skid_wp_r      <= 2'd0;
      skid_rp_r      <= 2'd0;
      skid_cnt_r     <= 3'd0;
      q_rdata_r      <= 48'd0;
      pop_ret_v_r    <= 1'b0;
      pop_ret_pair_r <= '0;
      lb_dup_cnt_o   <= 16'd0;
      lb_skip_cnt_o  <= 16'd0;
    end
    else begin
      //! ---- up to two entries come, one leaves ----------------------------
      if (enq0_v_w) begin
        skid_form_r[skid_wp0_w] <= enq0_form_w;
        skid_beat_r[skid_wp0_w] <= beat_wp_r;
        skid_addr_r[skid_wp0_w] <= enq0_addr_w;
        skid_strm_r[skid_wp0_w] <= lb_tuser_i;
        beat_wp_r               <= beat_wp_r + 2'd1;
      end
      if (enq1_v_w) begin
        skid_form_r[skid_wp1_w] <= cm1_form_w;
        skid_beat_r[skid_wp1_w] <= beat_wp_r;
        skid_addr_r[skid_wp1_w] <= cm1_addr_w;
        skid_strm_r[skid_wp1_w] <= lb_tuser_i;
      end
      skid_wp_r  <= skid_wp_r + 2'(skid_enq_n_w);
      skid_rp_r  <= skid_rp_r + (skid_drain_w ? 2'd1 : 2'd0);
      skid_cnt_r <= skid_cnt_r + 3'(skid_enq_n_w)
                    - (skid_drain_w ? 3'd1 : 3'd0);
      //! first the one that leaves, then the flush, then the new ones, which may take the same place
      skid_v_r <= ((skid_v_r
                    & ~(skid_drain_w ? (LB_SKID_C)'(1) << skid_rp_r : '0)
                    & ~skid_kill_w)
                   | (enq0_v_w ? (LB_SKID_C)'(1) << skid_wp0_w : '0)
                   | (enq1_v_w ? (LB_SKID_C)'(1) << skid_wp1_w : '0));

      //! ---- the memory: one write, one read ---------------------------------
      if (push_ram_w) lb_q_r[LB_QAW_C'(push_waddr_w)] <= push_data_w;
      q_rdata_r      <= lb_q_r[LB_QAW_C'(pop_raddr_w)];
      pop_ret_v_r    <= pop_act_w && !flush_clr_w[pop_pair_w];
      pop_ret_pair_r <= pop_pair_w;

      //! ---- first a sample leaves, then one arrives --------------------------
      if (pop_act_w) begin
        q_rd_r[pop_pair_w]  <= pop_rd_w + 1'b1;
        q_cnt_r[pop_pair_w] <= pop_cnt_w - pop_n_w;
      end
      if (push_ram_w) begin
        q_wr_r[push_pair_w] <= q_wr_r[push_pair_w] + 1'b1;
        if (push_drop_w) q_rd_r[push_pair_w] <= push_rd1_w + 1'b1;
        q_cnt_r[push_pair_w] <= push_drop_w ? push_cnt1_w
                                            : push_cnt1_w + 1'b1;
        q_fed_r[push_pair_w] <= 1'b1;
      end
      q_primed_r <= (q_primed_r | prime_set_w) & ~flush_clr_w;

      //! ---- the recentre -----------------------------------------------------
      //! A pulse on a PDU's first beat waits for the next one. A stream without a whole PDU ignores it
      if (lb_tvalid_i) lb_sof_r <= lb_tlast_i;
      for (int s = 0; s < N_LB_STREAMS_P; s++) begin
        if (rc_arm_r[s] && rc_pdu_start_w && (32'(lb_tuser_i) == s)) begin
          rc_arm_r[s]  <= 1'b0;
          rc_dec_r[s]  <= 1'b1;
          rc_hold_r[s] <= rc_hold_n_w;
          rc_drop_r[s] <= rc_drop_n_w;
        end else if (walk_start_w) begin
          rc_dec_r[s]  <= 1'b0;
        end
        if (walk_start_w) act_drop_r[s] <= rc_dec_r[s] ? rc_drop_r[s] : '0;
        if (lb_recentre_i[s] && q_primed_r[s * LB_PPS_C]) rc_arm_r[s] <= 1'b1;
        if (lb_flush_i[s]) begin
          rc_arm_r[s] <= 1'b0;
          rc_dec_r[s] <= 1'b0;
          act_drop_r[s] <= '0;
        end
      end
      if (walk_start_w) begin
        for (int pp = 0; pp < int'(LB_PAIRS_C); pp++) begin
          if (rc_dec_r[pp / int'(LB_PPS_C)]) begin
            act_hold_r[pp] <= rc_hold_r[pp / int'(LB_PPS_C)];
          end
        end
      end
      if (pop_hold_w) act_hold_r[pop_pair_w] <= act_hold_r[pop_pair_w] - 1'b1;

      if (pop_ret_v_r) lb_hold_r[pop_ret_pair_r] <= q_rdata_r;

      lb_dup_cnt_o  <= dup_sum_w[16]  ? 16'hFFFF : dup_sum_w[15:0];
      lb_skip_cnt_o <= skip_sum_w[16] ? 16'hFFFF : skip_sum_w[15:0];

      //! ---- a flush, last so that it wins -------------------------------------
      for (int pp = 0; pp < int'(LB_PAIRS_C); pp++) begin
        if (flush_clr_w[pp]) begin
          q_wr_r[pp]    <= '0;
          q_rd_r[pp]    <= '0;
          q_cnt_r[pp]   <= '0;
          q_fed_r[pp]   <= 1'b0;
          lb_hold_r[pp] <= 48'd0;
          act_hold_r[pp] <= '0;
        end
      end
    end
  end : loop_queue_engine

  // ---------------------------------------------------------------------- //
  // TDM: the frame of a walk, and frames repeated or lost                    //
  // ---------------------------------------------------------------------- //
  logic [SLOTW_C-1:0] slot_r;            //! the slot whose turn it is

  //! the frame is taken in the cycle of the tick; for a tick that came during a walk, when its own begins
  wire tdm_snap_w = (st_r == CM_IDLE_S) && (tick_pend_r ? tick_late_r : tick_i);

  //! A frame that completes and one that is taken, each marks its side of the crossing between the bus
  //! and the media clock. Taken twice is a repeat, completed twice is a loss. In the same cycle the
  //! older frame is taken and the new one waits, so a phase that trembles around the tick counts nothing
  //! (#74). Nothing counts before the first frame. docs/design/TIME_SYNC.md, "Talker capture handoff".
  logic tdm_fed_r        /* verilator public_flat_rd */;
  logic tdm_frame_pend_r /* verilator public_flat_rd */;

  always_ff @(posedge clk_i) begin : tdm_slip_count
    if (!rst_n) begin
      tdm_fed_r        <= 1'b0;
      tdm_frame_pend_r <= 1'b0;
      tdm_dup_cnt_o    <= 16'd0;
      tdm_skip_cnt_o   <= 16'd0;
    end
    else begin
      unique case ({tdm_close_w, tdm_snap_w})
        2'b10: begin
          tdm_fed_r        <= 1'b1;
          tdm_frame_pend_r <= 1'b1;
          if (tdm_frame_pend_r && tdm_skip_cnt_o != 16'hFFFF)
            tdm_skip_cnt_o <= tdm_skip_cnt_o + 16'd1;
        end
        2'b01: begin
          tdm_frame_pend_r <= 1'b0;
          if (tdm_fed_r && !tdm_frame_pend_r && tdm_dup_cnt_o != 16'hFFFF)
            tdm_dup_cnt_o <= tdm_dup_cnt_o + 16'd1;
        end
        2'b11: begin
          tdm_fed_r        <= 1'b1;
          tdm_frame_pend_r <= tdm_frame_pend_r;
        end
        default: ;
      endcase
    end
  end : tdm_slip_count

  //! The walk's own copy, so that a frame completed during the walk does not mix with it. If no frame waits
  //! and one completes in the very cycle of the tick, that one is taken a cycle later, still long before
  //! the first slot. The counts above follow the same rule.
  logic [47:0] tdm_walk_r [N_TDM_PAIRS_C];
  logic        tdm_snap_late_r;          //! the frame comes a cycle later
  wire         tdm_snap_take_w = tdm_snap_w && tdm_close_w && !tdm_frame_pend_r;

  always_ff @(posedge clk_i) begin : tdm_walk_snapshot
    if (!rst_n) begin
      tdm_snap_late_r <= 1'b0;
      for (int t = 0; t < N_TDM_PAIRS_C; t++) tdm_walk_r[t] <= '0;
      tdm_walk_ns_o[31:0] <= '0;
    end
    else begin
      tdm_snap_late_r <= tdm_snap_take_w;
      //! the time goes with its frame (#632)
      if ((tdm_snap_w && !tdm_snap_take_w) || tdm_snap_late_r) begin
        for (int t = 0; t < N_TDM_PAIRS_C; t++) tdm_walk_r[t] <= tdm_frame_r[t];
        tdm_walk_ns_o[31:0] <= tdm_frame_ns_r;
      end
    end
  end : tdm_walk_snapshot

  // ---------------------------------------------------------------------- //
  // What the slot's two channels send                                       //
  // ---------------------------------------------------------------------- //
  wire [12:0] ent_l_w = map_r[{slot_r, 1'b0}];
  wire [12:0] ent_r_w = map_r[{slot_r, 1'b1}];

  //! Every sample a channel can send, in one table: 0 silence, 1 and 2 the I2S pair, 3 the tone, then the
  //! TDM pairs, then the LOOP pairs. A map entry becomes one row number, so a channel is one selection
  //! and not three behind each other.
  localparam int unsigned CAND_TDM_C  = 4;                     //! the first TDM row
  localparam int unsigned CAND_LOOP_C = CAND_TDM_C + 2 * N_TDM_PAIRS_C;
  localparam int unsigned N_CAND_C    = CAND_LOOP_C + 2 * LB_PAIRS_C;
  localparam int unsigned CANDW_C     = $clog2(N_CAND_C);
  logic [23:0] cand_w [N_CAND_C];
  always_comb begin : source_table
    cand_w[0] = 24'd0;
    {cand_w[1], cand_w[2]} = i2s_hold_r;
    cand_w[3] = tone_smp_i;
    for (int p = 0; p < int'(N_TDM_PAIRS_C); p++)
      {cand_w[CAND_TDM_C + 2*p], cand_w[CAND_TDM_C + 2*p + 1]} = tdm_walk_r[p];
    for (int q = 0; q < int'(LB_PAIRS_C); q++)
      {cand_w[CAND_LOOP_C + 2*q], cand_w[CAND_LOOP_C + 2*q + 1]} = lb_hold_r[q];
  end : source_table

  //! the row of a map entry; silence for an entry that is off, or names what this build does not have
  function automatic logic [CANDW_C-1:0] source_row(input logic [12:0] e);
    logic        half_f;
    logic [3:0]  idxh_f, idx_f;
    logic        lbok_f;
    begin
      half_f = e[11]; idxh_f = e[7:4]; idx_f = e[3:0];
      lbok_f = (32'(idxh_f) < N_LB_STREAMS_P) && (32'(idx_f) < LB_PPS_C);
      unique case (e[12] ? e[10:8] : 3'd0)
        SRC_I2S_C : source_row = CANDW_C'(1 + 32'(half_f));
        SRC_TDM_C : source_row = (32'(idx_f) < N_TDM_PAIRS_C)
                                 ? CANDW_C'(CAND_TDM_C + 2 * 32'(idx_f)
                                            + 32'(half_f))
                                 : '0;
        SRC_TONE_C: source_row = CANDW_C'(3);
        SRC_LOOP_C: source_row = lbok_f
                                 ? CANDW_C'(CAND_LOOP_C
                                            + 2 * (32'(idxh_f) * LB_PPS_C
                                                   + 32'(idx_f))
                                            + 32'(half_f))
                                 : '0;
        default   : source_row = '0;
      endcase
    end
  endfunction

  wire [CANDW_C-1:0] row_l_w = source_row(ent_l_w);
  wire [CANDW_C-1:0] row_r_w = source_row(ent_r_w);
  wire [23:0] out_l_w = (32'(row_l_w) < N_CAND_C) ? cand_w[row_l_w] : 24'd0;
  wire [23:0] out_r_w = (32'(row_r_w) < N_CAND_C) ? cand_w[row_r_w] : 24'd0;

  wire input_step_done_w;
  wire [23:0] input_pair_l_w, input_pair_r_w;
  //! With INPUT_LOOPBACK_P a slot has two more steps, one read of the input buffer for each half. The buffer
  //! is on the upper bits of lb_tdata_i and tdm_walk_ns_o, so that a build without it keeps its ports.
  if (INPUT_LOOPBACK_P != 0) begin : g_input_loopback
    wire [23:0] input_sample_i = lb_tdata_i[87:64];
    wire input_capture_o, input_read_o;
    wire [5:0] input_addr_o;
    assign tdm_walk_ns_o[39:32] = {input_capture_o, input_read_o, input_addr_o};
    typedef enum logic [1:0] { INPUT_REQ_S, INPUT_LEFT_S, INPUT_RIGHT_S } input_state_t;
    input_state_t input_state_r;
    logic [23:0] input_left_r, input_right_r;
    logic input_left_select_r, input_right_select_r;
    logic [5:0] input_right_addr_r;
    wire input_right_w = (input_state_r == INPUT_LEFT_S);
    assign input_step_done_w = (input_state_r == INPUT_RIGHT_S);
    assign input_pair_l_w = input_left_r;
    assign input_pair_r_w = input_right_select_r ? input_sample_i : input_right_r;
    assign input_capture_o = (st_r == CM_POP_S) && (pop_idx_r == '0);
    assign input_read_o = (st_r == CM_STEP_S) && !input_step_done_w;
    assign input_addr_o = input_right_w ? input_right_addr_r
        : {ent_l_w[6:4], ent_l_w[1:0], ent_l_w[11]};
    always_ff @(posedge clk_i) begin : input_pair_read
      if (!rst_n) begin
        input_state_r <= INPUT_REQ_S;
        input_left_r <= '0;
        input_right_r <= '0;
        input_right_addr_r <= '0;
        input_left_select_r <= 1'b0;
        input_right_select_r <= 1'b0;
      end else if (st_r == CM_STEP_S) begin
        case (input_state_r)
          INPUT_REQ_S: begin
            input_left_r <= out_l_w;
            input_right_r <= out_r_w;
            input_right_addr_r <= {ent_r_w[6:4], ent_r_w[1:0], ent_r_w[11]};
            input_left_select_r <= ent_l_w[12] && (ent_l_w[10:8] == 3'd6)
                                   && !ent_l_w[7] && (ent_l_w[3:2] == '0);
            input_right_select_r <= ent_r_w[12] && (ent_r_w[10:8] == 3'd6)
                                    && !ent_r_w[7] && (ent_r_w[3:2] == '0);
            input_state_r <= INPUT_LEFT_S;
          end
          INPUT_LEFT_S: begin
            if (input_left_select_r) input_left_r <= input_sample_i;
            input_state_r <= INPUT_RIGHT_S;
          end
          default: input_state_r <= INPUT_REQ_S;
        endcase
      end
    end : input_pair_read
  end else begin : g_no_input_loopback
    assign input_step_done_w = 1'b1;
    assign input_pair_l_w = '0;
    assign input_pair_r_w = '0;
  end

  logic [$clog2(GAP_CYC_P+1)-1:0] gap_r;
  wire  last_slot_w = (32'(slot_r) == N_SLOTS_P - 1);

  always_ff @(posedge clk_i) begin : emit_engine
    if (!rst_n) begin
      st_r         <= CM_IDLE_S;
      tick_pend_r  <= 1'b0;
      tick_late_r  <= 1'b0;
      slot_r       <= '0;
      pop_idx_r    <= '0;
      gap_r        <= '0;
      pair_valid_o <= 1'b0;
      pair_slot_o  <= '0;
      pair_l_o     <= '0;
      pair_r_o     <= '0;
    end
    else begin
      unique case (st_r)
        CM_IDLE_S : begin
          pair_valid_o <= 1'b0;
          if (tick_pend_r) begin
            tick_pend_r <= 1'b0;           //! a tick in this cycle sets it again below
            slot_r      <= '0;
            pop_idx_r   <= '0;
            st_r        <= CM_POP_S;
          end
        end

        //! one queue a cycle, and one cycle for the last sample to arrive
        CM_POP_S : begin
          if (32'(pop_idx_r) == LB_PAIRS_C) st_r <= CM_STEP_S;
          else                              pop_idx_r <= pop_idx_r + 1'b1;
        end

        //! every slot, also a silent one: a talker starts at its first pair and completes a sample at its last;
        //! a pair missing before that leaves old samples. Milan v1.2 5.3.7.3 wants a bound output to stream
        CM_STEP_S : begin
          pair_valid_o <= 1'b1;
          pair_slot_o  <= 5'(slot_r);
          pair_l_o     <= out_l_w;
          pair_r_o     <= out_r_w;
          gap_r        <= ($clog2(GAP_CYC_P+1))'(GAP_CYC_P);
          st_r         <= CM_GAP_S;
          if (INPUT_LOOPBACK_P != 0) begin
            if (input_step_done_w) begin
              pair_l_o <= input_pair_l_w;
              pair_r_o <= input_pair_r_w;
            end else begin
              pair_valid_o <= 1'b0;
              pair_slot_o <= pair_slot_o;
              pair_l_o <= pair_l_o;
              pair_r_o <= pair_r_o;
              gap_r <= gap_r;
              st_r <= CM_STEP_S;
            end
          end
        end
        CM_GAP_S : begin
          pair_valid_o <= 1'b0;
          if (gap_r == '0) begin
            if (last_slot_w) st_r <= CM_IDLE_S;
            else begin
              slot_r <= slot_r + 1'b1;
              st_r   <= CM_STEP_S;
            end
          end
          else gap_r <= gap_r - 1'b1;
        end

        default : st_r <= CM_IDLE_S;
      endcase

      //! after the case, so that a tick is never lost. A tick is late when a walk runs or another tick waits

      if (tick_i) begin
        tick_pend_r <= 1'b1;
        tick_late_r <= (st_r != CM_IDLE_S) || tick_pend_r;
      end
    end
  end : emit_engine


endmodule

`default_nettype wire
