/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * KL_tdm_capture_master: receives audio from a TDM bus and drives the bus clocks itself.
 *
 * bclk     SLOTS_P x WORD_BITS_P x sample rate: 12.288 MHz for TDM8 with 32-bit slots at 48 kHz, half of the
 *          24.576 MHz audio clock. bclk is a signal, not a clock net: the flops here run on clk_audio_i and act on the
 *          clock before a bclk edge.
 * fsync    High for one bclk period at the start of a frame. It changes on the falling edge, so the rising edge, on
 *          which a receiver samples, has half a period on either side (#452).
 * Data     Sampled on the rising edge, the most significant bit first. DATA_DELAY_P puts the first bit of slot 0 on
 *          the rising edge that sees fsync (0) or on the next one (1).
 * Output   Pair k holds slots 2k (left) and 2k + 1 (right), 24 bits each. cdc_pair_fifo carries it to clk_i.
 * Reset    bclk stays low and fsync high. The first rising edge afterwards is the first frame's sync. A receiver that
 *          waits for the edge of fsync starts one frame later.
 *
 * The render side of the same bus (KL_tdm_render_master) must not make a frame timing of its own. It takes this one
 * from bclk_rise_o, bclk_fall_o and frame_pos_o. A bench that plays a receiver must read the pins instead.
 *
 * The slave with the same output, for a bus that a codec drives, is KL_tdm_capture. docs/CHANNEL_MAP_64.md describes
 * the timing at the pins.
 */

`default_nettype none

module KL_tdm_capture_master #(
  parameter int unsigned SLOTS_P      = 8,    //! slots in a frame: 8, 16 or 32
  parameter int unsigned WORD_BITS_P  = 32,   //! bits in a slot: 16, 24 or 32
  //! half a bclk period, in clk_audio_i cycles
  parameter int unsigned BCLK_HALF_P  = 1,
  parameter bit          DATA_DELAY_P = 1'b1  //! bclk periods from fsync to the first bit: 0 (DSP B) or 1 (DSP A)
)(
  input  wire         clk_i,             //! datapath clock
  input  wire         rst_n,  //! reset for both domains, active low; synchronized to clk_audio_i inside
  input  wire         clk_audio_i,       //! clock of the bus side, 2 x BCLK_HALF_P x bclk

  // ---- bus pins ----
  output wire         tdm_mclk_o,        //! clk_audio_i / 2, a master clock for the codec
  output wire         tdm_bclk_o,  //! bit clock; low during reset
  output wire         tdm_fsync_o,  //! frame sync, high across the one bclk rise that starts a frame
  input  wire         tdm_data_i,  //! serial data, first bit is the highest

  // ---- timing for the render side, in the domain of clk_audio_i ----
  output wire         bclk_rise_o,       //! bclk rises at the end of this clock
  output wire         bclk_fall_o,       //! bclk falls at the end of this clock
  //! bit periods since the frame began, before the rise that bclk_rise_o announces. fsync is high on the rise at 0
  output wire [$clog2(SLOTS_P*WORD_BITS_P)-1:0] frame_pos_o,

  // ---- pairs, in the domain of clk_i ----
  output logic        pair_valid_o,      //! pulse: a pair
  output logic [3:0]  pair_slot_o,  //! number of the pair in its frame
  output logic [23:0] pair_l_o,  //! sample of the pair's first slot
  output logic [23:0] pair_r_o,  //! sample of its second slot

  output logic [31:0] pairs_captured_o   //! pairs since reset
);

  localparam int unsigned BW_C     = $clog2(WORD_BITS_P);
  localparam int unsigned SW_C     = $clog2(SLOTS_P);
  localparam int unsigned FRAME_C  = SLOTS_P * WORD_BITS_P;   //! bits in a frame

  if (BCLK_HALF_P < 1) begin : g_bclk_div_guard
    $error("KL_tdm_capture_master: BCLK_HALF_P=%0d must be >= 1 (clk_audio_i cycles per bclk half period; bclk = SLOTS_P*WORD_BITS_P*sample_rate).",
           BCLK_HALF_P);
  end : g_bclk_div_guard

  // ---- bus clocks, in the domain of clk_audio_i --------------------------------------------------------------------
  logic [1:0] arst_n_r;
  always_ff @(posedge clk_audio_i) arst_n_r <= {arst_n_r[0], rst_n};
  wire arst_n_w = arst_n_r[1];

  // mdiv_r feeds itself back, so it cannot move into the output flop of its pin. To constrain tdm_mclk_o to that flop,
  // split it into two flops as bclk is below (#475).
  logic mdiv_r;
  always_ff @(posedge clk_audio_i) begin : t_mclk_div
    if (!arst_n_w) mdiv_r <= 1'b0;
    else           mdiv_r <= !mdiv_r;
  end : t_mclk_div
  assign tdm_mclk_o = mdiv_r;

  // Two flops make bclk. bclk_r sits in the output flop of the pin, which has no inverter and no way back into the
  // fabric. So it only copies bclk_n_r, which toggles in the fabric, is always the opposite of bclk_r and serves all
  // logic here. Nothing but the pin may read bclk_r (#452).
  // With BCLK_HALF_P above 1, bclk_r holds between two edges. This must become a clock enable: a feedback through
  // logic would read bclk_r, and the build would stop (#475).
  localparam int unsigned PHW_C = (BCLK_HALF_P <= 1) ? 1 : $clog2(BCLK_HALF_P);
  logic [PHW_C-1:0] phase_r;
  logic             bclk_r;
  logic             bclk_n_r;
  wire              tick_w  = (32'(phase_r) == BCLK_HALF_P - 1);
  wire              brise_w = tick_w && bclk_n_r;

  always_ff @(posedge clk_audio_i) begin : t_bclk_gen
    if (!arst_n_w) begin
      phase_r  <= '0;
      bclk_r   <= 1'b0;
      bclk_n_r <= 1'b1;
    end else if (tick_w) begin
      phase_r  <= '0;
      bclk_r   <= bclk_n_r;
      bclk_n_r <= !bclk_n_r;
    end else begin
      phase_r <= phase_r + 1'b1;
    end
  end : t_bclk_gen
  assign tdm_bclk_o = bclk_r;

  wire              bfall_w = tick_w && !bclk_n_r;

  // fpos_r counts the rising edges in a frame. The falling edge at position 0 comes half a period before the rising
  // edge that ends this position, and there fsync goes high.
  logic [$clog2(FRAME_C)-1:0] fpos_r;
  logic                       fsync_r;
  always_ff @(posedge clk_audio_i) begin : t_frame
    if (!arst_n_w) begin
      fpos_r  <= '0;
      fsync_r <= 1'b1;
    end else begin
      if (brise_w)
        fpos_r  <= (32'(fpos_r) == FRAME_C - 1) ? '0 : fpos_r + 1'b1;
      if (bfall_w) fsync_r <= (32'(fpos_r) == 0);
    end
  end : t_frame
  assign tdm_fsync_o = fsync_r;

  assign bclk_rise_o = brise_w;
  assign bclk_fall_o = bfall_w;
  assign frame_pos_o = fpos_r;

  // ---- slots, in the domain of clk_audio_i -------------------------------------------------------------------------
  logic                   startp_r;     //! the last rising edge was at position 0
  logic [BW_C-1:0]        bit_r;        //! bit in the slot
  logic [SW_C-1:0]        slot_r;
  logic [WORD_BITS_P-2:0] shift_r;      //! the slot's bits before the present one
  logic [23:0]            lhold_r;      //! left sample, waits for the right one
  logic                   cap_wen_r;
  logic [3:0]             cap_slot_r;
  logic [23:0]            cap_l_r, cap_r_r;
  wire                    cap_full_w;

  wire start_w = (32'(fpos_r) == 0);
  wire sol_w   = DATA_DELAY_P ? startp_r : start_w;   //! this rising edge samples the first bit of slot 0

  wire [SW_C-1:0] eslot_w = sol_w ? '0 : slot_r;
  wire [BW_C-1:0] ebit_w  = sol_w ? '0 : bit_r;
  wire [WORD_BITS_P-1:0] word_w = {shift_r, tdm_data_i};
  //! the upper 24 bits of the slot; a shorter slot gets zeros below
  wire [WORD_BITS_P+23:0] wext_w = {word_w, 24'b0};
  wire [23:0]             smp_w  = 24'(wext_w >> WORD_BITS_P);

  always_ff @(posedge clk_audio_i) begin : t_deser
    if (!arst_n_w) begin
      startp_r <= 1'b0;
      bit_r <= '0; slot_r <= '0; shift_r <= '0; lhold_r <= '0;
      cap_wen_r <= 1'b0; cap_slot_r <= '0; cap_l_r <= '0; cap_r_r <= '0;
    end else begin
      cap_wen_r <= 1'b0;
      if (brise_w) begin
        startp_r <= start_w;
        shift_r  <= {shift_r[WORD_BITS_P-3:0], tdm_data_i};
        if (32'(ebit_w) == WORD_BITS_P - 1) begin
          if (!eslot_w[0]) lhold_r <= smp_w;
          else begin
            cap_slot_r <= 4'(eslot_w >> 1);
            cap_l_r    <= lhold_r;
            cap_r_r    <= smp_w;
            cap_wen_r  <= !cap_full_w;
          end
          bit_r  <= '0;
          slot_r <= (32'(eslot_w) == SLOTS_P - 1) ? '0 : eslot_w + 1'b1;
        end else begin
          bit_r  <= ebit_w + 1'b1;
          slot_r <= eslot_w;
        end
      end
    end
  end : t_deser

  // ---- pairs into the domain of clk_i ------------------------------------------------------------------------------
  wire        cap_rempty_w;
  wire [51:0] cap_pair_w;
  logic       cap_ren_r;
  cdc_pair_fifo #(.WIDTH(52), .LOG2D(3)) u_tcdc (
    .wclk_i  (clk_audio_i),
    .wrst_n  (arst_n_w),
    .wen_i   (cap_wen_r),
    .wdata_i ({cap_slot_r, cap_l_r, cap_r_r}),
    .wfull_o (cap_full_w),
    .rclk_i  (clk_i),
    .rrst_n  (rst_n),
    .ren_i   (cap_ren_r),
    .rdata_o (cap_pair_w),
    .rempty_o(cap_rempty_w)
  );

  // The FIFO shows a pair in the clock after cap_ren_r and keeps it until the next read, so the outputs come straight
  // from it.
  always_ff @(posedge clk_i) begin : t_pop
    if (!rst_n) begin
      pair_valid_o <= 1'b0; cap_ren_r <= 1'b0;
      pairs_captured_o <= '0;
    end else begin
      pair_valid_o <= cap_ren_r;
      cap_ren_r <= !cap_rempty_w && !cap_ren_r && !pair_valid_o;
      if (pair_valid_o) pairs_captured_o <= pairs_captured_o + 1'b1;
    end
  end : t_pop

  always_comb begin : t_pair_out
    pair_slot_o = cap_pair_w[51:48];
    pair_l_o    = cap_pair_w[47:24];
    pair_r_o    = cap_pair_w[23:0];
  end : t_pair_out

endmodule

`default_nettype wire
