/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * KL_avtp_rx_monitor: checks each packet of one received audio stream and counts what it finds, frame by frame.
 *
 * It is for the benches. The product builds KL_avtp_rx_monitor_ctx, which serves all streams and is stricter on the
 * number of channels (see fmt_ok). The counts differ too. This module counts every packet that shows a fault. The other
 * one counts most faults once for each observation interval (Milan v1.2 Table 5.6). This module's page has the list.
 *
 * avtp_stream_parser finds the packets of the stream and gives their fields with match_valid_i. While the input is
 * bound, each packet goes this way:
 *   format      Another format than fmt_i: count UNSUPPORTED_FORMAT and nothing else.
 *   accepted    Count FRAMES_RX and pulse pdu_accept_p_o: KL_aaf_rx_depacketizer then takes the audio.
 *   lock        The first accepted packet locks. The next eight only give the sequence number to go on from, as the
 *               first packets after a bind may have a gap. 100 ms without an accepted packet unlock.
 *   sequence    Then each number must follow the last. Otherwise count SEQ_NUM_MISMATCH, and STREAM_INTERRUPTED too if
 *               two or more are missing, modulo 256. A packet that comes twice or late counts in both.
 *   time        LATE_TIMESTAMP and EARLY_TIMESTAMP, TIMESTAMP_UNCERTAIN (tu) and MEDIA_RESET (mr changed).
 *
 * A bind sets all counters and the lock to 0 (Milan v1.2 Table 5.6). An unbind does not: the lock ends 100 ms after
 * the last accepted packet.
 * The lock says that the stream arrives and can be placed in time, with any clock source (Milan v1.2 5.3.8.10). A
 * disturbed clock does not end it (4.4.2.3).
 * The length in the header is not compared with the frame's.
 */

`default_nettype none

module KL_avtp_rx_monitor #(
  parameter int unsigned CLK_FREQ_HZ_P = 50_000_000  //! frequency of clk_i, Hz; gives the 100 ms
)(
  input  wire         clk_i,             //! clock of all ports
  input  wire         rst_n,             //! synchronous reset, active low

  // ---- a packet of the stream, from avtp_stream_parser ----
  input  wire         match_valid_i,     //! pulse: the fields below hold a packet
  input  wire [7:0]   subtype_i,         //! AVTP subtype
  input  wire [7:0]   seq_num_i,         //! sequence number
  input  wire         ts_uncertain_i,    //! tu bit: the talker does not trust its time
  //! mr bit: the talker changes it at a media clock restart and keeps it for eight packets or more (IEEE 1722-2016
  //! 4.4.4.3). So only the change counts
  input  wire         media_restart_i,
  input  wire [31:0]  avtp_ts_i,         //! presentation time, on the scale of ptp_now_i
  input  wire [63:0]  fsh_i,             //! octets 16 to 23 of the AVTP header, first one at the top

  // ---- the stream input ----
  input  wire         bound_i,           //! 1: bound
  input  wire [63:0]  fmt_i,             //! its current format
  input  wire [31:0]  ptp_now_i,         //! the PHC's time, ns, lower 32 bits
  input  wire [31:0]  pres_ofs_i,        //! presentation offset, ns; a time is early beyond it and 10 ms more
  input  wire [15:0]  clk_src_i,         //! not used
  input  wire         servo_conv_i,      //! not used

  // ---- counters of the STREAM_INPUT descriptor, with their bit in counters_valid ----
  output logic [31:0] cnt_media_locked_o,       //! MEDIA_LOCKED (bit 0)
  output logic [31:0] cnt_media_unlocked_o,     //! MEDIA_UNLOCKED (bit 1)
  output logic [31:0] cnt_stream_interrupted_o, //! STREAM_INTERRUPTED (bit 2)
  output logic [31:0] cnt_seq_mismatch_o,       //! SEQ_NUM_MISMATCH (bit 3)
  output logic [31:0] cnt_ts_uncertain_o,       //! TIMESTAMP_UNCERTAIN (bit 5)
  output logic [31:0] cnt_unsupported_fmt_o,    //! UNSUPPORTED_FORMAT (bit 8)
  output logic [31:0] cnt_frames_rx_o,          //! FRAMES_RX (bit 11)
  output logic [31:0] cnt_media_reset_o,        //! MEDIA_RESET (bit 4)
  output logic [31:0] cnt_late_ts_o,            //! LATE_TIMESTAMP (bit 9)
  output logic [31:0] cnt_early_ts_o,           //! EARLY_TIMESTAMP (bit 10)

  output logic        media_locked_o,    //! 1: locked
  output logic        dirty_p_o,         //! pulse: a counter other than FRAMES_RX changed, or a bind
  output logic        pdu_accept_p_o,    //! pulse: the packet is accepted
  output logic [7:0]  wire_chans_o,      //! channels of the last accepted packet; 0 before the first
  output logic [31:0] last_ts_o,         //! presentation time of the last accepted packet
  output logic [31:0] last_tsd_o         //! that time less ptp_now_i, signed, taken when it came
);

  //! 100 ms
  localparam int unsigned UNLOCK_CYCLES_C = CLK_FREQ_HZ_P / 10;
  //! packets after a lock whose sequence number is not checked
  localparam int unsigned SETTLE_C = 8;
  //! packets missing at once that make an interruption
  localparam int unsigned INTERRUPT_MIN_LOST_C = 2;
  //! Our own choice: the standard names the counter and gives no limit.
  localparam logic [31:0] EARLY_MARGIN_NS_C = 32'd10_000_000;

  // ---- fields of the format, and of the packet ----------------------------------------------------------------------
  wire [7:0] f_subtype = fmt_i[63:56];
  wire [3:0] f_nsr     = fmt_i[51:48];
  wire [7:0] f_format  = fmt_i[47:40];
  wire [7:0] f_depth   = fmt_i[39:32];

  wire [7:0] p_format  = fsh_i[63:56];   // octet 16
  wire [3:0] p_nsr     = fsh_i[55:52];   // octet 17, [7:4]
  wire [7:0] p_chans   = fsh_i[47:40];   // octet 18: channels_per_frame, lower eight bits
  wire [7:0] p_depth   = fsh_i[39:32];   // octet 19
  wire       p_sp      = fsh_i[12];      // octet 22, bit 4: sparse timestamps

  //! Any number of channels passes here if its lower eight bits are not 0, so that a bench can send others than the
  //! format's. The product's module refuses another number than the format's (#765, FR-STR-03; Milan v1.2 4.4.2.2).
  wire fmt_ok = (subtype_i == f_subtype) &&
                (p_format  == f_format)  &&
                (p_nsr     == f_nsr)     &&
                (p_depth   == f_depth)   &&
                (p_chans   != 8'd0)      &&
                (p_sp      == 1'b0);

  // ---- state ---------------------------------------------------------------
  logic        bound_q;
  logic [7:0]  prev_seq_r;
  logic [3:0]  settle_r;
  logic [31:0] silence_r;
  //! mr of the last accepted packet. The first one after a bind has nothing to compare with.
  logic        prev_mr_r;
  logic        mr_seeded_r;

  wire bound_rise = bound_i && !bound_q;
  // Late: the time has passed when the packet comes. A signed difference is right across the wrap of 32 bits.
  wire signed [31:0] ts_delta_w = avtp_ts_i - ptp_now_i;
  wire late_w  = ts_delta_w < 0;
  wire early_w = !late_w &&
                 (unsigned'(ts_delta_w) > (pres_ofs_i + EARLY_MARGIN_NS_C));
  wire       mr_toggle_w = mr_seeded_r && (media_restart_i != prev_mr_r);
  wire [7:0] expected_w = prev_seq_r + 8'd1;
  wire [7:0] lost_w     = seq_num_i - expected_w;
  wire       silence_hit = media_locked_o && (silence_r >= UNLOCK_CYCLES_C);

  always_ff @(posedge clk_i) begin : monitor_logic
    if (!rst_n) begin
      bound_q                  <= 1'b0;
      prev_seq_r               <= '0;
      settle_r                 <= '0;
      silence_r                <= '0;
      prev_mr_r                <= 1'b0;
      mr_seeded_r              <= 1'b0;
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
      media_locked_o           <= 1'b0;
      dirty_p_o                <= 1'b0;
      pdu_accept_p_o           <= 1'b0;
      wire_chans_o             <= '0;
      last_ts_o                <= '0;
      last_tsd_o               <= '0;
    end
    else begin
      bound_q        <= bound_i;
      dirty_p_o      <= 1'b0;
      pdu_accept_p_o <= 1'b0;

      // clocks since the last accepted packet
      if (media_locked_o && !(&silence_r))
        silence_r <= silence_r + 32'd1;
      if (silence_hit) begin
        cnt_media_unlocked_o <= cnt_media_unlocked_o + 32'd1;
        media_locked_o       <= 1'b0;
        silence_r            <= '0;
        dirty_p_o            <= 1'b1;
      end

      if (match_valid_i && bound_i) begin
        if (!fmt_ok) begin
          cnt_unsupported_fmt_o <= cnt_unsupported_fmt_o + 32'd1;
          dirty_p_o             <= 1'b1;
        end
        else begin
          cnt_frames_rx_o <= cnt_frames_rx_o + 32'd1;
          silence_r       <= '0;
          // Not for FRAMES_RX: a healthy stream would then report a change all the time.
          if (mr_toggle_w | late_w | early_w | ts_uncertain_i)
            dirty_p_o <= 1'b1;
          pdu_accept_p_o  <= 1'b1;
          wire_chans_o    <= p_chans;
          if (mr_toggle_w) cnt_media_reset_o <= cnt_media_reset_o + 32'd1;
          prev_mr_r       <= media_restart_i;
          mr_seeded_r     <= 1'b1;
          last_ts_o       <= avtp_ts_i;
          last_tsd_o      <= unsigned'(ts_delta_w);
          if (late_w)  cnt_late_ts_o  <= cnt_late_ts_o  + 32'd1;
          if (early_w) cnt_early_ts_o <= cnt_early_ts_o + 32'd1;
          if (ts_uncertain_i)
            cnt_ts_uncertain_o <= cnt_ts_uncertain_o + 32'd1;

          if (!media_locked_o) begin
            cnt_media_locked_o <= cnt_media_locked_o + 32'd1;
            media_locked_o     <= 1'b1;
            dirty_p_o          <= 1'b1;
            prev_seq_r         <= seq_num_i;
            settle_r           <= 4'(SETTLE_C);
          end
          else if (settle_r != '0) begin
            settle_r   <= settle_r - 4'd1;
            prev_seq_r <= seq_num_i;
          end
          else begin
            if (seq_num_i != expected_w) begin
              cnt_seq_mismatch_o <= cnt_seq_mismatch_o + 32'd1;
              if (lost_w >= 8'(INTERRUPT_MIN_LOST_C))
                cnt_stream_interrupted_o <= cnt_stream_interrupted_o + 32'd1;
              dirty_p_o <= 1'b1;
            end
            prev_seq_r <= seq_num_i;
          end
        end
      end

      // last, so that a bind wins
      if (bound_rise) begin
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
        media_locked_o           <= 1'b0;
        settle_r                 <= '0;
        silence_r                <= '0;
        prev_mr_r                <= 1'b0;
        mr_seeded_r              <= 1'b0;
        dirty_p_o                <= 1'b1;
      end
    end
  end : monitor_logic

endmodule

`default_nettype wire
