/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * aaf_talker_i2s: reads a stereo I2S ADC and sends its samples as one AAF stream (IEEE 1722-2016 clause 7).
 *
 * Use: no datapath builds it. It is the reference of the bench "aaf", which holds the pair KL_aaf_capture_i2s and
 * KL_aaf_packetizer, the split form of this module, to the same frames.
 *
 * Clocks: the I2S side runs in clk_audio_i, 24.576 MHz, and drives the bus: MCLK is clk_audio_i / 2, SCLK / 8 (64 per
 * sample period), LRCK / 512, so 48.000 kHz. A FIFO of 8 pairs crosses into clk_i.
 *
 * Frame: 90 bytes in 12 beats, 6 samples of each channel, so one frame every 125 us.
 *   Ethernet 14 bytes, VLAN tag 4 (PCP 3), AAF header 24, samples 48 (32 bits each, the low 8 are 0)
 * Its timestamp is the PTP time at its first pair plus transit_ns_i.
 *
 * A pair that arrives while a complete frame waits or is being sent is dropped.
 */

`default_nettype none

module aaf_talker_i2s #(
    parameter int MCLK_DIV_LOG2 = 2   //! log2 of the clk_i cycles in a period of MCLK. Not used
) (
    input  wire         clk_i,
    input  wire         rst_n,
    input  wire         adv_i,             //! not used
    input  wire         clk_audio_i,       //! 24.576 MHz

    // ---- control (CSR 0x654 group) -------------------------------------
    input  wire         enable_i,
    input  wire [47:0]  dest_mac_i,        //! stream DMAC ([47:40] first on wire)
    input  wire [47:0]  station_mac_i,     //! src MAC; stream_id = {mac, 16'd0}
    input  wire [31:0]  transit_ns_i,      //! added to the PTP time: the presentation offset
    input  wire [11:0]  vlan_vid_i,        //! VLAN ID of the stream
    input  wire [63:0]  ptp_ns_i,          //! PTP time now, ns
    //! the "tu" bit (IEEE 1722-2016 4.4.4.7, Milan v1.2 4.3.5.2): 1 = the timestamps may not follow gPTP time. Read
    //! when the sending of a frame starts
    input  wire         ts_uncertain_i,
    //! 1: tone_smp_i replaces the ADC's samples on both channels. Both are read in clk_audio_i without a synchroniser
    input  wire         tone_en_i,
    input  wire [23:0]  tone_smp_i,

    // ---- I2S bus to the ADC; this module drives its clocks --------------
    output wire         i2s_mclk_o,
    output wire         i2s_sclk_o,
    output wire         i2s_lrck_o,
    input  wire         i2s_sdout_i,       //! ADC serial data

    // ---- AAF frames out; the first byte is in m_axis_tdata[7:0] ---------
    output logic [63:0] m_axis_tdata,
    output logic [7:0]  m_axis_tkeep,
    output logic        m_axis_tvalid,
    output logic        m_axis_tlast,
    input  wire         m_axis_tready,

    // ---- counters; both wrap ----------------------------------------------
    output logic [31:0] frames_sent_o,     //! frames sent
    output logic [31:0] pairs_captured_o   //! pairs that crossed into clk_i, also those then dropped
);

  localparam int SAMPLES_PER_FRAME = 6;       //! per channel
  localparam int FRAME_BYTES = 14 + 4 + 24 + 48;  //! eth+vlan+aaf hdr+payload = 90
  localparam int NUM_BEATS   = (FRAME_BYTES + 7) / 8;              //! 12
  localparam int LAST_KEEP   = FRAME_BYTES - (NUM_BEATS-1)*8;      //! 2

  // ---- I2S clocks ----
  //! Bits of one counter, so their edges have no jitter of their own. A clock made by a fractional divider moved by a
  //! cycle and distorted the recording of the CS5343 ADC (THD+N of -4.5 dB).
  logic [1:0] tarst_n_r;                //! rst_n in clk_audio_i
  always_ff @(posedge clk_audio_i) begin : t_audio_rst
    tarst_n_r <= {tarst_n_r[0], rst_n};
  end : t_audio_rst

  logic [8:0] tdiv_r;
  always_ff @(posedge clk_audio_i) begin : t_audio_div
    if (!tarst_n_r[1]) tdiv_r <= '0;
    else               tdiv_r <= tdiv_r + 1'b1;
  end : t_audio_div
  assign i2s_mclk_o = tdiv_r[0];
  assign i2s_sclk_o = tdiv_r[2];
  assign i2s_lrck_o = tdiv_r[8];

  //! SCLK rises after this cycle; SDOUT is sampled here
  wire tsclk_rise_w = (tdiv_r[2:0] == 3'b011);
  logic        tlrck_q_r;
  logic [31:0] tshift_r;
  logic [23:0] tsample_l_r;
  logic [23:0] cap_l_r, cap_r_r;
  logic        cap_wen_r;
  wire         cap_full_w;

  always_ff @(posedge clk_audio_i) begin : t_audio_cap
    if (!tarst_n_r[1]) begin
      tlrck_q_r <= 1'b0; tshift_r <= '0; tsample_l_r <= '0;
      cap_l_r <= '0; cap_r_r <= '0; cap_wen_r <= 1'b0;
    end else begin
      cap_wen_r <= 1'b0;
      if (tsclk_rise_w) begin
        if (i2s_lrck_o != tlrck_q_r) begin
          // the half that just ended; LRCK low is the left one
          if (!tlrck_q_r) tsample_l_r <= tone_en_i ? tone_smp_i : tshift_r[30:7];
          else begin
            //! with the tone both channels carry the same sample
            cap_l_r   <= tsample_l_r;
            cap_r_r   <= tone_en_i ? tsample_l_r : tshift_r[30:7];
            cap_wen_r <= !cap_full_w;
          end
          tshift_r <= {31'd0, i2s_sdout_i};
        end else begin
          tshift_r <= {tshift_r[30:0], i2s_sdout_i};
        end
        tlrck_q_r <= i2s_lrck_o;
      end
    end
  end : t_audio_cap

  //! pairs into clk_i; one that finds the FIFO full is lost and not counted
  wire        cap_rempty_w;
  wire [47:0] cap_pair_w;
  logic       cap_ren_r;
  cdc_pair_fifo #(.WIDTH(48), .LOG2D(3)) u_tcdc (
    .wclk_i  (clk_audio_i),
    .wrst_n  (tarst_n_r[1]),
    .wen_i   (cap_wen_r),
    .wdata_i ({cap_l_r, cap_r_r}),
    .wfull_o (cap_full_w),
    .rclk_i  (clk_i),
    .rrst_n  (rst_n),
    .ren_i   (cap_ren_r),
    .rdata_o (cap_pair_w),
    .rempty_o(cap_rempty_w)
  );

  //! One pair is read at a time. rdata_o changes on the edge that takes ren_i, so the pair is there in the next cycle,
  //! with pair_valid_r. A copy taken with ren_i would be the pair before (#632).
  logic [23:0] sample_l_w, sample_r_w;
  logic        pair_valid_r;
  always_ff @(posedge clk_i or negedge rst_n) begin
    if (!rst_n) begin
      pair_valid_r <= 1'b0; cap_ren_r <= 1'b0;
    end else begin
      pair_valid_r <= cap_ren_r;        //! the pair is there one cycle after ren_i
      cap_ren_r <= !cap_rempty_w && !cap_ren_r && !pair_valid_r;
    end
  end
  always_comb begin
    sample_l_w = cap_pair_w[47:24];
    sample_r_w = cap_pair_w[23:0];
  end

  // ---- samples of the next frame; its timestamp is taken at the first pair ----
  logic [23:0] buf_l [0:SAMPLES_PER_FRAME-1];
  logic [23:0] buf_r [0:SAMPLES_PER_FRAME-1];
  logic [2:0]  nsamp_r;
  logic [31:0] ts_r;
  logic [7:0]  seq_r;
  logic        tu_r;   //! tu of the frame being sent
  logic        frame_pend_r;              //! a complete frame waits or is being sent

  // ---- bytes of the frame, in wire order ----
  logic [7:0] fb [0:NUM_BEATS*8-1];
  wire [63:0] stream_id = {station_mac_i, 16'd0};
  always_comb begin
    for (int k = 0; k < NUM_BEATS*8; k++) fb[k] = 8'h00;
    // Ethernet with a VLAN tag: PCP 3, DEI 0
    {fb[0],fb[1],fb[2],fb[3],fb[4],fb[5]} = dest_mac_i;
    {fb[6],fb[7],fb[8],fb[9],fb[10],fb[11]} = station_mac_i;
    fb[12]=8'h81; fb[13]=8'h00;
    fb[14]={3'd3, 1'b0, vlan_vid_i[11:8]}; fb[15]=vlan_vid_i[7:0];
    fb[16]=8'h22; fb[17]=8'hF0;
    // AAF PCM header
    fb[18]=8'h02;                       // subtype AAF
    fb[19]=8'h81;                       // sv=1, ver=0, mr=0, tv=1
    fb[20]=seq_r;                       // sequence_num
    fb[21]={7'h00, tu_r};               // reserved[7:1], tu (4.4.4.7)
    {fb[22],fb[23],fb[24],fb[25],fb[26],fb[27],fb[28],fb[29]} = stream_id;
    {fb[30],fb[31],fb[32],fb[33]} = ts_r;                  // avtp_timestamp
    fb[34]=8'h02;                       // format = INT_32BIT
    fb[35]={4'h5, 4'h0};                // nsr = 48 kHz, rsvd
    fb[36]=8'h02;                       // channels_per_frame = 2 (10 bits w/ [35] low)
    fb[37]=8'h20;                       // bit_depth = 32
    fb[38]=8'h00; fb[39]=8'h30;         // stream_data_length = 48
    fb[40]=8'h00;                       // sp=0 (normal), evt=0
    fb[41]=8'h00;                       // reserved
    // samples: 6 times left, right; 24 bits, then a byte of 0
    for (int i = 0; i < SAMPLES_PER_FRAME; i++) begin
      fb[42+i*8+0]=buf_l[i][23:16]; fb[42+i*8+1]=buf_l[i][15:8];
      fb[42+i*8+2]=buf_l[i][7:0];   fb[42+i*8+3]=8'h00;
      fb[42+i*8+4]=buf_r[i][23:16]; fb[42+i*8+5]=buf_r[i][15:8];
      fb[42+i*8+6]=buf_r[i][7:0];   fb[42+i*8+7]=8'h00;
    end
  end

  // ---- sending: 12 beats, two bytes in the last ----
  typedef enum logic [0:0] { IDLE_S, SEND_S } st_t;
  st_t st_r;
  logic [3:0] beat_r;
  logic [63:0] w_beat;
  always_comb
    for (int l = 0; l < 8; l++) w_beat[8*l +: 8] = fb[{28'd0, beat_r}*8 + l];

  assign m_axis_tdata  = w_beat;
  assign m_axis_tvalid = (st_r == SEND_S);
  assign m_axis_tlast  = (st_r == SEND_S) && (beat_r == NUM_BEATS-1);
  assign m_axis_tkeep  = (beat_r == NUM_BEATS-1) ? 8'((1 << LAST_KEEP) - 1) : 8'hFF;

  always_ff @(posedge clk_i or negedge rst_n) begin
    if (!rst_n) begin
      st_r <= IDLE_S; beat_r <= '0; nsamp_r <= '0; seq_r <= '0; tu_r <= 1'b0;
      ts_r <= '0; frame_pend_r <= 1'b0; frames_sent_o <= '0; pairs_captured_o <= '0;
      for (int i = 0; i < SAMPLES_PER_FRAME; i++) begin
        buf_l[i] <= '0; buf_r[i] <= '0;
      end
    end else begin
      if (pair_valid_r) pairs_captured_o <= pairs_captured_o + 1'b1; //! also while a frame waits
      // take the pair, or drop it while a frame waits or is being sent
      if (enable_i && pair_valid_r && !frame_pend_r) begin
        buf_l[nsamp_r] <= sample_l_w;
        buf_r[nsamp_r] <= sample_r_w;
        if (nsamp_r == 0)
          ts_r <= ptp_ns_i[31:0] + transit_ns_i;
        if (nsamp_r == SAMPLES_PER_FRAME-1) begin
          nsamp_r      <= '0;
          frame_pend_r <= 1'b1;
        end else
          nsamp_r <= nsamp_r + 1'b1;
      end
      if (!enable_i) begin
        nsamp_r <= '0; frame_pend_r <= 1'b0;
      end

      case (st_r)
        IDLE_S: if (frame_pend_r) begin
          beat_r <= '0; tu_r <= ts_uncertain_i; st_r <= SEND_S;
        end
        SEND_S: if (m_axis_tready) begin
          if (beat_r == NUM_BEATS-1) begin
            st_r <= IDLE_S; frame_pend_r <= 1'b0;
            seq_r <= seq_r + 1'b1;
            frames_sent_o <= frames_sent_o + 1'b1;
          end else
            beat_r <= beat_r + 1'b1;
        end
        default: st_r <= IDLE_S;
      endcase
    end
  end

endmodule

`default_nettype wire
