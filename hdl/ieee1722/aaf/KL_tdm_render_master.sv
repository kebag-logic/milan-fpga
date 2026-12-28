/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * KL_tdm_render_master: sends the rendered samples on the TDM bus, MSB first, when this device drives bclk and
 * fsync (#447).
 *
 * Timing: KL_tdm_capture_master owns the one bclk and the one fsync of the bus. This module runs in the same
 * clock and uses its enables and its frame position. bclk is a signal here, never a clock.
 *
 * Bit schedule: bit b of slot k is on the pin in bit period 1 + SLOT_BITS_P * k + b. On the rise with frame
 * position p the bit for period p + 1 is chosen, and it goes out on the fall after it. A receiver samples it on
 * the next rise, half a bit period later. It sees fsync high one rise before the MSB of slot 0.
 *
 * Path: slot bank -> FIFO of whole frames -> next frame -> active frame -> pin.
 *   a newer frame is there     the older waiting one is dropped     skips_o
 *   no new frame               the last one is sent again           underruns_o
 *   the FIFO is full           the commit is dropped                overruns_o
 *
 * Epoch: after a reset or a bind loss both sides of the FIFO start again together. clk_tdm_i can stand still, so
 * levels cross between the clocks, not pulses, and each side waits for the other:
 *   epoch_req_r   clk_i       a new epoch is asked for
 *   ser_flush_r   clk_tdm_i   this side is flushed, the FIFO's read side is in reset
 *   ser_ack_r     clk_tdm_i   the request is seen
 *   ser_rst_r     clk_tdm_i   this side was reset and has seen no request since
 *   commit_en_r   clk_i       frames may be written
 * A bind loss lets the frame on the wire end, then sends silence. A reset cuts the frame.
 *
 * Reasons: docs/CHANNEL_MAP_64.md, "The TDM render lane on a master bus".
 */

`default_nettype none

module KL_tdm_render_master #(
  parameter int unsigned SLOTS_P       = 8,  //! slots with audio, the first of the bus frame
  //! slots of the bus frame, a power of two; those after SLOTS_P carry zero (#584)
  parameter int unsigned BUS_SLOTS_P   = SLOTS_P,
  //! bit clocks per slot, a power of two, so that slot and bit number are slices of frame_pos_i
  parameter int unsigned SLOT_BITS_P   = 32,
  parameter int unsigned FIFO_LOG2_P   = 2,  //! the FIFO holds 2^FIFO_LOG2_P frames; at least 2
  parameter int unsigned FRAME_POS_W_P = 8   //! width of frame_pos_i: $clog2(BUS_SLOTS_P * SLOT_BITS_P)
)(
  input  wire         clk_i,             //! datapath clock
  input  wire         rst_n,             //! synchronous reset, active low, in clk_i

  // --- samples (clk_i) ---------------------------------------------------
  input  wire         smp_wr_en_i,       //! high for one cycle per slot: write the sample
  input  wire [((SLOTS_P <= 1) ? 1 : $clog2(SLOTS_P))-1:0] smp_wr_slot_i, //! its slot
  input  wire [23:0]  smp_wr_data_i,     //! the sample
  input  wire         tick_i,            //! one-cycle pulse: commit the slots written before this cycle as a frame

  // --- epoch (clk_i) -----------------------------------------------------
  input  wire         epoch_evt_i,       //! one-cycle pulse: a stream of this lane has lost its binding
  input  wire         fresh_i,           //! every stream of this lane has played a sample since the flush
  output wire         commit_en_o,       //! frames may be written and committed

  // --- TDM bus (clk_tdm_i), timed by KL_tdm_capture_master ----------------
  input  wire         clk_tdm_i,         //! the clock of the timing owner
  input  wire         bclk_rise_i,       //! its bclk_rise_o: one cycle per rise of bclk
  input  wire         bclk_fall_i,       //! its bclk_fall_o: one cycle per fall
  input  wire [FRAME_POS_W_P-1:0] frame_pos_i, //! its frame_pos_o: the bit period that ends with the rise
  output logic        tdm_dout_o,        //! serial data, MSB first; changes on the fall of bclk

  // --- for latency measurements (clk_tdm_i); no logic uses them -----------
  output wire         frame_start_o,     //! one-cycle pulse: a bus frame starts
  output wire         adopt_p_o,         //! one-cycle pulse: it starts with a new frame

  // --- counters (clk_i), all stop at 65535 --------------------------------
  output wire  [15:0] frames_o,          //! bus frames, the silent ones too
  output wire  [15:0] underruns_o,       //! frame starts without a new frame; the last one is sent again
  output wire  [15:0] skips_o,           //! frames dropped because a newer one was there
  output wire  [15:0] overruns_o,        //! commits dropped because the FIFO was full
  output wire  [15:0] epochs_o           //! epochs started again
);

  //! width of the bus's slot number, not the lane's (#584)
  localparam int unsigned SW_C    = $clog2(BUS_SLOTS_P);
  localparam int unsigned SBW_C   = $clog2(SLOT_BITS_P);   //! width of the bit number
  localparam int unsigned DBITS_C =
      (SLOT_BITS_P < 24) ? SLOT_BITS_P : 24;               //! sample bits in a slot
  localparam int unsigned FRAME_BITS_C = SLOTS_P * 24;     //! a frame in the FIFO
  localparam int unsigned FRAME_C = BUS_SLOTS_P * SLOT_BITS_P;  //! bit clocks per bus frame

  if (SLOT_BITS_P != (1 << SBW_C)) begin : g_slot_bits_guard
    $error("KL_tdm_render_master: SLOT_BITS_P=%0d must be a power of two (the bit schedule is a slice of the timing owner's frame position).",
           SLOT_BITS_P);
  end : g_slot_bits_guard
  if (32'(FRAME_POS_W_P) != $clog2(FRAME_C)) begin : g_frame_pos_guard
    $error("KL_tdm_render_master: FRAME_POS_W_P=%0d does not match $clog2(BUS_SLOTS_P*SLOT_BITS_P)=%0d, so the exported frame position is not the one this schedule slices.",
           FRAME_POS_W_P, $clog2(FRAME_C));
  end : g_frame_pos_guard
  if ((BUS_SLOTS_P != (1 << SW_C)) || (SLOTS_P < 1)
      || (SLOTS_P > BUS_SLOTS_P)) begin : g_bus_slots_guard
    $error("KL_tdm_render_master: SLOTS_P=%0d, BUS_SLOTS_P=%0d. The bus slot count must be a power of two and the rendered slots 1..BUS_SLOTS_P (the first SLOTS_P slots of the bus frame).",
           SLOTS_P, BUS_SLOTS_P);
  end : g_bus_slots_guard

  // Levels between the two clocks
  logic [1:0] srst_n_r;                  //! rst_n in clk_tdm_i
  always_ff @(posedge clk_tdm_i) srst_n_r <= {srst_n_r[0], rst_n};
  wire srst_n_w = srst_n_r[1];

  logic       epoch_req_r;               //! clk_i: a new epoch is asked for
  logic       epoch_pend_r;              //! clk_i: an event waits for the handshake
  logic       commit_en_r;               //! clk_i: frames may be written
  logic       ser_flush_r;               //! clk_tdm_i: flushed
  logic       ser_ack_r;                 //! clk_tdm_i: the request is seen
  logic       ser_rst_r;                 //! clk_tdm_i: was reset, and has seen no request since

  logic [1:0] req_s_r;                   //! epoch_req_r in clk_tdm_i
  always_ff @(posedge clk_tdm_i) begin : t_req_sync
    if (!srst_n_w) req_s_r <= 2'b11;     //! a reset asks for a new epoch
    else           req_s_r <= {req_s_r[0], epoch_req_r};
  end : t_req_sync
  wire req_s_w = req_s_r[1];

  //! No decision below depends on which of these two arrives first. So the reset is a level of its own: built here
  //! from flush and acknowledge, it could ask for a new epoch each time one ends.
  logic [1:0] rst_s_r, ack_s_r;
  always_ff @(posedge clk_i) begin : t_ser_sync
    if (!rst_n) begin
      rst_s_r <= 2'b11;                  //! assume the serial side has reset
      ack_s_r <= 2'b00;                  //! and acknowledged nothing
    end else begin
      rst_s_r <= {rst_s_r[0], ser_rst_r};
      ack_s_r <= {ack_s_r[0], ser_ack_r};
    end
  end : t_ser_sync
  wire rst_s_w = rst_s_r[1];
  wire ack_s_w = ack_s_r[1];

  // The epoch on clk_i:
  //   phase 1   a bind loss, or a reset of the other side, raises epoch_req_r and stops the commits
  //   phase 2   the acknowledge takes the request away
  //   phase 3   the acknowledge has fallen and fresh_i is high: commits go on
  // A new request waits for the end of the last handshake. The old acknowledge would clear it after one cycle, and
  // clk_tdm_i could miss it. Events in that time are kept as one in epoch_pend_r.
  wire ser_reset_w   = rst_s_w;
  wire epoch_close_w = epoch_evt_i || ser_reset_w;
  wire hs_free_w     = !epoch_req_r && !ack_s_w;

  always_ff @(posedge clk_i) begin : t_epoch_producer
    if (!rst_n) begin
      epoch_req_r  <= 1'b1;              //! reset IS an epoch event
      epoch_pend_r <= 1'b0;
      commit_en_r  <= 1'b0;
    end else begin
      //! the commits stop at once; only the request waits
      if (epoch_close_w) commit_en_r <= 1'b0;
      if (hs_free_w) begin
        if (epoch_close_w || epoch_pend_r) begin
          epoch_req_r  <= 1'b1;          //! phase 1
          epoch_pend_r <= 1'b0;
          commit_en_r  <= 1'b0;
        end else if (fresh_i) begin
          commit_en_r  <= 1'b1;          //! phase 3
        end
      end else begin
        //! ser_rst_r is a level and asks again by itself, so only the pulse is kept
        if (epoch_evt_i) epoch_pend_r <= 1'b1;
        if (ack_s_w) begin
          epoch_req_r <= 1'b0;           //! phase 2
          commit_en_r <= 1'b0;
        end
      end
    end
  end : t_epoch_producer

  assign commit_en_o = commit_en_r;

  // The slot bank and the commit of a frame
  logic [23:0]            bank_r [SLOTS_P];
  logic [15:0]            overruns_r;
  wire  [FRAME_BITS_C-1:0] bank_flat_w;
  wire                     wfull_w;

  genvar gs;
  generate
    for (gs = 0; gs < SLOTS_P; gs++) begin : g_pack
      assign bank_flat_w[gs*24 +: 24] = bank_r[gs];
    end
  endgenerate

  wire fifo_wen_w = tick_i && commit_en_r && !wfull_w;

  always_ff @(posedge clk_i) begin : t_producer
    if (!rst_n) begin
      overruns_r <= '0;
      for (int i = 0; i < SLOTS_P; i++) bank_r[i] <= '0;
    end else begin
      if (smp_wr_en_i) bank_r[smp_wr_slot_i] <= smp_wr_data_i;
      if (tick_i && commit_en_r && wfull_w)
        overruns_r <= (&overruns_r) ? overruns_r : overruns_r + 16'd1;
    end
  end : t_producer

  // Whole frames from clk_i to clk_tdm_i, so no frame is mixed. Both resets come from the epoch: both pointers are
  // zero before the first commit. Distributed RAM, because the write data of a block RAM needs a longer hold time,
  // which left almost no margin here (#927).
  wire [FRAME_BITS_C-1:0] rdata_w;
  wire                    rempty_w;
  logic                   ren_r;

  cdc_pair_fifo #(.WIDTH(FRAME_BITS_C), .LOG2D(FIFO_LOG2_P), .DIST_RAM_P(1)) u_fcdc (
    .wclk_i  (clk_i),
    .wrst_n  (rst_n && !epoch_req_r),
    .wen_i   (fifo_wen_w),
    .wdata_i (bank_flat_w),
    .wfull_o (wfull_w),
    .rclk_i  (clk_tdm_i),
    .rrst_n  (srst_n_w && !ser_flush_r),
    .ren_i   (ren_r),
    .rdata_o (rdata_w),
    .rempty_o(rempty_w)
  );

  // The serial side: newest frame, epoch and bits
  logic [FRAME_BITS_C-1:0] active_r;     //! the frame on the wire
  logic [FRAME_BITS_C-1:0] next_r;       //! the frame after it
  logic                    have_next_r;  //! next_r holds a new frame
  logic                    fetch_v_r;    //! rdata_w is valid
  logic                    dout_nxt_r;   //! the bit for the next fall
  logic [15:0]             frames_b_r, unders_b_r, skips_b_r, epochs_b_r;

  wire frame_start_w = bclk_rise_i && (32'(frame_pos_i) == 0);

  //! new frames at hand; with two, the older one is dropped
  wire [1:0] avail_w = {1'b0, fetch_v_r} + {1'b0, have_next_r};
  wire [FRAME_BITS_C-1:0] fresh_frame_w = fetch_v_r ? rdata_w : next_r;

  //! the frame of bit period frame_pos_i + 1
  wire [FRAME_BITS_C-1:0] frame_sel_w =
      !frame_start_w ? active_r
      : ser_flush_r  ? '0
      : (avail_w != 2'd0) ? fresh_frame_w
      : active_r;

  assign frame_start_o = frame_start_w;
  assign adopt_p_o     = frame_start_w && !ser_flush_r && (avail_w != 2'd0);

  //! slot and bit of bit period frame_pos_i + 1; slot 0 starts in period 1
  wire [SW_C-1:0]  bit_slot_w = frame_pos_i[FRAME_POS_W_P-1 -: SW_C];
  wire [SBW_C-1:0] bit_idx_w  = frame_pos_i[SBW_C-1 : 0];
  wire [23:0]      bit_smp_w;
  if (BUS_SLOTS_P == SLOTS_P) begin : g_full_lane
    assign bit_smp_w = frame_sel_w[24*bit_slot_w +: 24];
  end : g_full_lane
  else begin : g_narrow_lane
    assign bit_smp_w = (32'(bit_slot_w) < SLOTS_P)
                     ? frame_sel_w[24*32'(bit_slot_w) % FRAME_BITS_C +: 24]
                     : 24'd0;
  end : g_narrow_lane
  //! MSB first; the bits after the sample are zero
  wire [4:0]       didx_w     = 5'd23 - 5'(bit_idx_w);
  wire             dbit_w     = (32'(bit_idx_w) < DBITS_C) ? bit_smp_w[didx_w]
                                                           : 1'b0;

  always_ff @(posedge clk_tdm_i) begin : t_ser
    if (!srst_n_w) begin
      //! a reset cuts the frame on the wire
      ser_flush_r <= 1'b1;
      ser_ack_r   <= 1'b0;
      ser_rst_r   <= 1'b1;
      active_r    <= '0;
      next_r      <= '0;
      have_next_r <= 1'b0;
      ren_r       <= 1'b0;
      fetch_v_r   <= 1'b0;
      dout_nxt_r  <= 1'b0;
      tdm_dout_o  <= 1'b0;
      frames_b_r  <= '0;
      unders_b_r  <= '0;
      skips_b_r   <= '0;
      epochs_b_r  <= '0;
    end else begin
      // read as long as the FIFO has frames, so that the newest one is sent
      ren_r     <= 1'b0;
      fetch_v_r <= ren_r;
      if (!ser_flush_r && !ren_r && !fetch_v_r && !rempty_w) ren_r <= 1'b1;

      if (!ser_flush_r) begin
        if (avail_w == 2'd2)
          skips_b_r <= (&skips_b_r) ? skips_b_r : skips_b_r + 16'd1;
        if (frame_start_w) begin
          have_next_r <= 1'b0;
          if (avail_w != 2'd0) active_r <= fresh_frame_w;
          else unders_b_r <= (&unders_b_r) ? unders_b_r : unders_b_r + 16'd1;
        end else if (fetch_v_r) begin
          next_r      <= rdata_w;
          have_next_r <= 1'b1;
        end
      end

      // a flush lets the frame on the wire end
      if (frame_start_w) begin
        frames_b_r <= (&frames_b_r) ? frames_b_r : frames_b_r + 16'd1;
        if (ser_flush_r) begin
          active_r    <= '0;
          have_next_r <= 1'b0;
        end
      end

      // The epoch. This stands last, so it wins over the frames above
      if (req_s_w) begin
        ser_flush_r <= 1'b1;
        ser_ack_r   <= 1'b1;
        //! in the same cycle as ser_ack_r, see rst_s_r
        ser_rst_r   <= 1'b0;
        next_r      <= '0;
        have_next_r <= 1'b0;
      end else if (ser_flush_r && ser_ack_r && frame_start_w) begin
        //! the request is gone: start again with this frame
        ser_flush_r <= 1'b0;
        ser_ack_r   <= 1'b0;
        epochs_b_r  <= (&epochs_b_r) ? epochs_b_r : epochs_b_r + 16'd1;
      end

      // chosen on the rise, sent on the fall
      if (bclk_rise_i) dout_nxt_r <= dbit_w;
      if (bclk_fall_i) tdm_dout_o <= dout_nxt_r;
    end
  end : t_ser

  // The counters go to clk_i in Gray code, each from a register. One bit changes per step, so a value taken during
  // a step is the old or the new one.
  function automatic logic [15:0] bin2gray16(input logic [15:0] b);
    bin2gray16 = b ^ (b >> 1);
  endfunction

  function automatic logic [15:0] gray2bin16(input logic [15:0] g);
    logic [15:0] b;
    b = g;
    for (int i = 1; i < 16; i++) b = b ^ (g >> i);
    gray2bin16 = b;
  endfunction

  logic [15:0] fr_g_r, un_g_r, sk_g_r, ep_g_r;
  always_ff @(posedge clk_tdm_i) begin : t_cnt_gray
    if (!srst_n_w) begin
      fr_g_r <= '0; un_g_r <= '0; sk_g_r <= '0; ep_g_r <= '0;
    end else begin
      fr_g_r <= bin2gray16(frames_b_r);
      un_g_r <= bin2gray16(unders_b_r);
      sk_g_r <= bin2gray16(skips_b_r);
      ep_g_r <= bin2gray16(epochs_b_r);
    end
  end : t_cnt_gray

  logic [15:0] fr_1_r, fr_2_r, un_1_r, un_2_r;
  logic [15:0] sk_1_r, sk_2_r, ep_1_r, ep_2_r;
  always_ff @(posedge clk_i) begin : t_cnt_sync
    if (!rst_n) begin
      fr_1_r <= '0; fr_2_r <= '0; un_1_r <= '0; un_2_r <= '0;
      sk_1_r <= '0; sk_2_r <= '0; ep_1_r <= '0; ep_2_r <= '0;
    end else begin
      {fr_2_r, fr_1_r} <= {fr_1_r, fr_g_r};
      {un_2_r, un_1_r} <= {un_1_r, un_g_r};
      {sk_2_r, sk_1_r} <= {sk_1_r, sk_g_r};
      {ep_2_r, ep_1_r} <= {ep_1_r, ep_g_r};
    end
  end : t_cnt_sync

  assign frames_o    = gray2bin16(fr_2_r);
  assign underruns_o = gray2bin16(un_2_r);
  assign skips_o     = gray2bin16(sk_2_r);
  assign epochs_o    = gray2bin16(ep_2_r);
  assign overruns_o  = overruns_r;

endmodule

`default_nettype wire
