/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * KL_tdm_render: sends one frame of samples, SLOTS_P slots of 24 bits, on a TDM bus whose clocks come from the codec.
 *
 * Use: milan_datapath builds it for a bus that the codec drives. On a bus that this design drives it builds
 * KL_tdm_render_master (docs/CHANNEL_MAP_64.md).
 *
 * Way of a sample: smp_wr_* writes it into a bank with one word per slot; tick_i sends the whole bank through a FIFO of
 * frames into tdm_bclk_i. There one frame is on the bus and one waits, so a write never changes a frame that is being
 * sent.
 *
 * Bus: data changes at the falling edge of the bit clock, top bit first, slot 0 first; bits after the 24th are 0. Only
 * the rise of tdm_fsync_i counts, so a pulse and a clock of half and half both work; the first rise counts only after a
 * low level was seen. The top bit of slot 0 goes out at the falling edge after the rising edge that sees fsync high.
 * That is what KL_tdm_capture reads with DATA_DELAY_P = 1, its default.
 *
 * Too slow and too fast: with no new frame at a frame start the last one is sent again (underruns_o). A tick_i that
 * finds the FIFO full is lost (overruns_o).
 */

`default_nettype none

module KL_tdm_render #(
  parameter int unsigned SLOTS_P     = 8,   //! slots per frame: 8, 16 or 32
  parameter int unsigned SLOT_BITS_P = 32,  //! bits per slot: 16, 24 or 32
  parameter int unsigned FIFO_LOG2_P = 2    //! the FIFO holds 2**N frames; 2 or more
)(
  input  wire         clk_i,             //! clock of the samples and the counters
  input  wire         rst_n,             //! active low, synchronous to clk_i

  // ---- samples in ----
  input  wire         smp_wr_en_i,       //! writes one sample into the bank
  input  wire [$clog2(SLOTS_P)-1:0] smp_wr_slot_i, //! its slot
  input  wire [23:0]  smp_wr_data_i,     //! the sample; with slots of 16 bits the top 16 go out
  input  wire         tick_i,            //! sends the bank; a write in the same cycle is not in it

  // ---- TDM bus ----
  input  wire         tdm_bclk_i,        //! bit clock from the codec
  input  wire         tdm_fsync_i,       //! frame sync from the codec
  output logic        tdm_dout_o,        //! data to the codec

  // ---- counters; the first two wrap, overruns_o stops at 65535 ----
  output wire  [15:0] frames_o,          //! frames started on the bus
  output wire  [15:0] underruns_o,       //! frames that sent the last frame again
  output wire  [15:0] overruns_o         //! frames lost at a full FIFO
);

  localparam int unsigned SW = $clog2(SLOTS_P);      //! width of a slot number
  localparam int unsigned BW = $clog2(SLOT_BITS_P);  //! width of a bit number
  localparam int unsigned DBITS =
      (SLOT_BITS_P < 24) ? SLOT_BITS_P : 24;         //! bits of the sample in a slot
  localparam int unsigned FRAME_BITS = SLOTS_P * 24; //! bits of a frame in the FIFO

  // ---- clk_i: the bank ----
  logic [23:0]            bank_r [SLOTS_P];  //! one sample per slot
  logic [15:0]            overruns_r;
  wire  [FRAME_BITS-1:0]  bank_flat_w;
  wire                    wfull_w;

  genvar gs;
  generate
    for (gs = 0; gs < SLOTS_P; gs++) begin : g_pack
      assign bank_flat_w[gs*24 +: 24] = bank_r[gs];
    end
  endgenerate

  wire fifo_wen_w = tick_i && !wfull_w;

  always_ff @(posedge clk_i) begin : producer
    if (!rst_n) begin
      overruns_r <= '0;
      for (int i = 0; i < SLOTS_P; i++) bank_r[i] <= '0;
    end else begin
      if (smp_wr_en_i) bank_r[smp_wr_slot_i] <= smp_wr_data_i;
      if (tick_i && wfull_w)
        overruns_r <= (&overruns_r) ? overruns_r : overruns_r + 16'd1;
    end
  end : producer

  // ---- frames into tdm_bclk_i ----
  logic [1:0]            brst_n_r;        //! rst_n in tdm_bclk_i
  wire  [FRAME_BITS-1:0] rdata_w;
  wire                   rempty_w;
  logic                  ren_r;

  always_ff @(posedge tdm_bclk_i) begin : t_bclk_rst
    brst_n_r <= {brst_n_r[0], rst_n};
  end : t_bclk_rst

  cdc_pair_fifo #(.WIDTH(FRAME_BITS), .LOG2D(FIFO_LOG2_P)) u_fcdc (
    .wclk_i  (clk_i),
    .wrst_n  (rst_n),
    .wen_i   (fifo_wen_w),
    .wdata_i (bank_flat_w),
    .wfull_o (wfull_w),
    .rclk_i  (tdm_bclk_i),
    .rrst_n  (brst_n_r[1]),
    .ren_i   (ren_r),
    .rdata_o (rdata_w),
    .rempty_o(rempty_w)
  );

  // ---- tdm_bclk_i: the bus ----
  logic                   fsync_q_r;   //! tdm_fsync_i at the last rising edge
  logic                   armed_r;     //! tdm_fsync_i was low since the reset
  logic                   run_r;       //! a frame start has been seen
  logic [SW-1:0]          slot_r;
  logic [BW-1:0]          bit_r;
  logic [FRAME_BITS-1:0]  active_r;    //! the frame on the bus
  logic [FRAME_BITS-1:0]  next_r;      //! the frame that waits
  logic                   have_next_r; //! it is there
  logic                   fetch_v_r;   //! rdata_w is the frame just read
  logic                   dout_nxt_r;  //! goes out at the next falling edge
  logic [15:0]            frames_b_r;  //! frames_o in tdm_bclk_i
  logic [15:0]            unders_b_r;  //! underruns_o in tdm_bclk_i

  //! a frame starts
  wire                  start_w = tdm_fsync_i && !fsync_q_r && armed_r;
  wire                  sol_w   = start_w;
  //! the bit of this edge; a frame start sets it to 0
  wire [SW-1:0]         eslot_w = sol_w ? '0 : slot_r;
  wire [BW-1:0]         ebit_w  = sol_w ? '0 : bit_r;
  //! the first bit of a new frame comes from next_r, since active_r takes the frame only at this edge
  wire                  adopt_w = sol_w && have_next_r;
  wire [FRAME_BITS-1:0] frame_sel_w = adopt_w ? next_r : active_r;
  wire [23:0]           smp_w   = frame_sel_w[24*eslot_w +: 24];
  //! top bit first, 0 after the DBITS bits of the sample
  wire [4:0]            didx_w  = 5'd23 - ebit_w[4:0];
  wire                  dbit_w  = (32'(ebit_w) < DBITS) ? smp_w[didx_w] : 1'b0;

  always_ff @(posedge tdm_bclk_i) begin : t_ser
    if (!brst_n_r[1]) begin
      fsync_q_r <= 1'b0; armed_r <= 1'b0; run_r <= 1'b0;
      slot_r <= '0; bit_r <= '0;
      active_r <= '0; next_r <= '0; have_next_r <= 1'b0;
      ren_r <= 1'b0; fetch_v_r <= 1'b0; dout_nxt_r <= 1'b0;
      frames_b_r <= '0; unders_b_r <= '0;
    end else begin
      fsync_q_r <= tdm_fsync_i;
      if (!tdm_fsync_i) armed_r <= 1'b1;

      // get the next frame; the FIFO gives it one cycle after ren_r
      ren_r <= 1'b0;
      if (!have_next_r && !ren_r && !fetch_v_r && !rempty_w) ren_r <= 1'b1;
      fetch_v_r <= ren_r;
      if (fetch_v_r) begin
        next_r      <= rdata_w;
        have_next_r <= 1'b1;
      end

      // a frame starts: take the frame that waits, or send the last one again. A frame that comes from the FIFO in this
      // very cycle is for the next start
      if (sol_w) begin
        frames_b_r <= frames_b_r + 16'd1;
        if (have_next_r) begin
          active_r    <= next_r;
          have_next_r <= 1'b0;             //! the next one can come
        end else begin
          unders_b_r  <= unders_b_r + 16'd1;  //! active_r stays
        end
      end

      // the next bit; without a new frame start the counters begin again after a full frame
      if (run_r || sol_w) begin
        run_r      <= 1'b1;
        dout_nxt_r <= dbit_w;
        if (32'(ebit_w) == SLOT_BITS_P - 1) begin
          bit_r  <= '0;
          slot_r <= (32'(eslot_w) == SLOTS_P - 1) ? '0 : eslot_w + 1'b1;
        end else begin
          bit_r  <= ebit_w + 1'b1;
          slot_r <= eslot_w;
        end
      end
    end
  end : t_ser

  //! The falling edge puts the bit out, half a bit clock after the rising edge that chose it. So the codec reads it at
  //! the next rising edge: this is the delay of one bit clock, and no other register may add to it.
  logic [1:0] nrst_n_r;
  always_ff @(negedge tdm_bclk_i) begin : t_dout
    nrst_n_r <= {nrst_n_r[0], rst_n};
    if (!nrst_n_r[1]) tdm_dout_o <= 1'b0;
    else              tdm_dout_o <= dout_nxt_r;
  end : t_dout

  // ---- two counters into clk_i, bit by bit: a value read while it changes can be wrong ----
  logic [15:0] fr_m_r, fr_s_r, un_m_r, un_s_r;
  always_ff @(posedge clk_i) begin : t_cnt_sync
    {fr_s_r, fr_m_r} <= {fr_m_r, frames_b_r};
    {un_s_r, un_m_r} <= {un_m_r, unders_b_r};
  end : t_cnt_sync

  assign frames_o    = fr_s_r;
  assign underruns_o = un_s_r;
  assign overruns_o  = overruns_r;

endmodule

`default_nettype wire
