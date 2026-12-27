/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
/*
 * KL_chan_map_render: connects any received stream channel to any physical output channel.
 *
 * Input    Beats of two 32-bit samples, one frame for each PDU or media event, its stream in s_tuser_i. The channels
 *          of a stream follow one another, wire_chans_i of them, and start again at each frame. There is no tready:
 *          s_tvalid_i must mean that the beat was accepted. The module keeps the latest sample of every channel, its
 *          upper 24 bits.
 * Map      One byte for each output: {en, src, stream[2:0], channel[2:0]}. src = 1 is reserved and gives silence, as
 *          do en = 0 and a stream or channel this build does not have. The fields limit N_STREAMS_P and N_CH_P to 8.
 * Output   On tick_i all outputs take their samples at once and phys_valid_o pulses, so a map written between two
 *          ticks never shows inside a sample.
 *
 * Instead of a wide multiplexer for each output, sel_r holds the sample its map byte points to. Only two events can
 * change that sample: a write of the map, which reads the new one through a single multiplexer, and a new sample of
 * that channel.
 */

`default_nettype none

module KL_chan_map_render #(
  parameter int unsigned N_STREAMS_P = 8,   //! received streams, up to 8
  parameter int unsigned N_CH_P      = 8,   //! channels kept for a stream, up to 8
  //! physical outputs; the default is I2S left and right (0, 1) and the eight slots of a TDM8 lane (2 to 9)
  parameter int unsigned N_PHYS_P    = 10
)(
  input  wire                        clk_i,  //! datapath clock
  input  wire                        rst_n,  //! synchronous reset, active low

  //! one beat: the earlier sample is the lower half and begins at [7:0], in the order of the wire
  input  wire [63:0]                 s_tdata_i,
  input  wire                        s_tvalid_i,
  input  wire                        s_tlast_i,
  input  wire [3:0]                  s_tuser_i,     //! stream

  //! channels of each stream on the input, 4 bits each; 0 counts as 2
  input  wire [N_STREAMS_P*4-1:0]    wire_chans_i,

  //! pulse: the outputs take their samples
  input  wire                        tick_i,

  //! map write; an address of N_PHYS_P or more is dropped
  input  wire                        map_wr_en_i,
  input  wire [$clog2(N_PHYS_P)-1:0] map_wr_addr_i,
  input  wire [7:0]                  map_wr_data_i,

  //! one byte of the map, in the same clock
  input  wire [$clog2(N_PHYS_P)-1:0] map_rd_addr_i,
  output logic [7:0]                 map_rd_data_o,

  //! the whole map in bytes, the entry of output p at [8*p +: 8]
  output logic [N_PHYS_P*8-1:0]      map_flat_o,

  //! samples, 24 bits for each output
  output logic [N_PHYS_P*24-1:0]     phys_smp_o,
  output logic                       phys_valid_o,
  //! output p has en = 1 and src = 0; whether this build has the stream and the channel is not checked
  output logic [N_PHYS_P-1:0]        mapped_mask_o
);

  //! bit positions in a map byte
  localparam int unsigned MAP_EN_B_C  = 7;
  localparam int unsigned MAP_SRC_B_C = 6;

  logic [7:0] map_r [N_PHYS_P];

  always_ff @(posedge clk_i) begin : map_write
    if (!rst_n) begin
      for (int p = 0; p < N_PHYS_P; p++) map_r[p] <= 8'h00;
    end
    else if (map_wr_en_i && (32'(map_wr_addr_i) < N_PHYS_P)) begin
      map_r[map_wr_addr_i] <= map_wr_data_i;
    end
  end : map_write

  always_comb begin : map_read
    map_rd_data_o = 8'h00;
    for (int p = 0; p < N_PHYS_P; p++) begin
      if (32'(map_rd_addr_i) == p) map_rd_data_o = map_r[p];
      mapped_mask_o[p]      = map_r[p][MAP_EN_B_C]
                              && !map_r[p][MAP_SRC_B_C];
      map_flat_o[p*8 +: 8]  = map_r[p];
    end
  end : map_read

  // ---- channel of each sample --------------------------------------------------------------------------------------
  logic [3:0] chpos_r;     //! channel of the first sample of the beat

  logic [3:0] chans_raw_w;
  always_comb begin : chans_lookup
    chans_raw_w = 4'd0;
    for (int s = 0; s < N_STREAMS_P; s++) begin
      if (32'(s_tuser_i) == s) chans_raw_w = wire_chans_i[s*4 +: 4];
    end
  end : chans_lookup
  wire [3:0] eff_chans_w = (chans_raw_w == 4'd0) ? 4'd2 : chans_raw_w;

  function automatic [3:0] chwrap(input [3:0] ch, input [3:0] chans);
    chwrap = ((4'(ch + 4'd1)) == chans) ? 4'd0 : 4'(ch + 4'd1);
  endfunction

  //! 24 bits of audio from each 32-bit sample; the last octet is padding
  wire [23:0] smp0_w = {s_tdata_i[7:0],   s_tdata_i[15:8],  s_tdata_i[23:16]};
  wire [23:0] smp1_w = {s_tdata_i[39:32], s_tdata_i[47:40], s_tdata_i[55:48]};
  wire [3:0]  ch0_w  = chpos_r;
  wire [3:0]  ch1_w  = chwrap(ch0_w, eff_chans_w);

  // ---- latest sample of every channel ------------------------------------------------------------------------------
  logic [23:0] cur_r [N_STREAMS_P][N_CH_P];

  always_ff @(posedge clk_i) begin : sample_latch
    if (!rst_n) begin
      chpos_r <= '0;
      for (int s = 0; s < N_STREAMS_P; s++) begin
        for (int c = 0; c < N_CH_P; c++) cur_r[s][c] <= 24'd0;
      end
    end
    else if (s_tvalid_i) begin
      if (32'(s_tuser_i) < N_STREAMS_P) begin
        // channels beyond N_CH_P are counted but not kept
        if (32'(ch0_w) < N_CH_P) cur_r[s_tuser_i[2:0]][ch0_w[2:0]] <= smp0_w;
        if (32'(ch1_w) < N_CH_P) cur_r[s_tuser_i[2:0]][ch1_w[2:0]] <= smp1_w;
      end
      chpos_r <= s_tlast_i ? 4'd0 : chwrap(ch1_w, eff_chans_w);
    end
  end : sample_latch

  // ---- sample of every output --------------------------------------------------------------------------------------
  // sel_r[p] is always the sample that map_r[p] points to.

  //! the sample at {src, stream, channel}
  function automatic logic [23:0] src_rd(input logic [6:0] a);
    if (a[MAP_SRC_B_C])
      src_rd = 24'd0;
    else
      src_rd = ((32'(a[5:3]) < N_STREAMS_P) && (32'(a[2:0]) < N_CH_P))
               ? cur_r[a[5:3]][a[2:0]] : 24'd0;
  endfunction

  wire        map_wr_ok_w = map_wr_en_i && (32'(map_wr_addr_i) < N_PHYS_P);
  wire [23:0] map_seed_w  = src_rd(map_wr_data_i[6:0]);

  //! the two samples that sample_latch stores in this clock, under the same conditions
  wire        avb_ok_w  = s_tvalid_i && (32'(s_tuser_i) < N_STREAMS_P);
  wire        w0_en_w   = avb_ok_w && (32'(ch0_w) < N_CH_P);
  wire        w1_en_w   = avb_ok_w && (32'(ch1_w) < N_CH_P);
  wire [6:0]  w0_addr_w = {1'b0, s_tuser_i[2:0], ch0_w[2:0]};
  wire [6:0]  w1_addr_w = {1'b0, s_tuser_i[2:0], ch1_w[2:0]};
  logic [23:0] sel_r [N_PHYS_P];

  always_ff @(posedge clk_i) begin : source_track
    if (!rst_n) begin
      for (int p = 0; p < N_PHYS_P; p++) sel_r[p] <= 24'd0;
    end
    else begin
      for (int p = 0; p < N_PHYS_P; p++) begin : track_one
        logic [6:0] a;
        // Compare with the new map byte, not the stored one: a sample for it may come in the clock that writes it, and
        // map_seed_w still reads the sample before.
        // The second sample goes first here, because it wins in sample_latch too: a stream of one channel writes both
        // samples of a beat to the same place.
        a = (map_wr_ok_w && (32'(map_wr_addr_i) == p)) ? map_wr_data_i[6:0]
                                                       : map_r[p][6:0];
        if      (w1_en_w && (a == w1_addr_w)) sel_r[p] <= smp1_w;
        else if (w0_en_w && (a == w0_addr_w)) sel_r[p] <= smp0_w;
        else if (map_wr_ok_w && (32'(map_wr_addr_i) == p))
          sel_r[p] <= map_seed_w;
      end : track_one
    end
  end : source_track

  always_ff @(posedge clk_i) begin : render_tick
    if (!rst_n) begin
      phys_smp_o   <= '0;
      phys_valid_o <= 1'b0;
    end
    else begin
      phys_valid_o <= tick_i;
      if (tick_i) begin
        for (int p = 0; p < N_PHYS_P; p++) begin
          phys_smp_o[p*24 +: 24] <= (map_r[p][MAP_EN_B_C]
                                             && !map_r[p][MAP_SRC_B_C])
                                      ? sel_r[p] : 24'd0;
        end
      end
    end
  end : render_tick

endmodule

`default_nettype wire
