/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 *
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * KL_crf_rx: the CRF Media Clock Input. It measures a talker's media clock from its CRF stream (Milan v1.2
 * 7.3.2, IEEE 1722-2016 clause 10) and keeps the ten counters of this Stream Input (Milan v1.2 Table 5.16).
 *
 * Accepted PDU: one of the followed stream with the Milan profile: CRF_AUDIO_SAMPLE, pull 0, 48 kHz, one
 * timestamp per PDU, 96 samples from one timestamp to the next. That is one PDU every 2 ms. Any other PDU
 * with that stream_id is refused and counts as UNSUPPORTED_FORMAT.
 *
 * Rate: how much longer or shorter the last 256 PDUs took on the talker's clock than their nominal 512 ms.
 * A ring holds their timestamps. A break in them (a step, a lost PDU, a change of tu) starts the ring again;
 * rate_o keeps its last value and rate_valid_o is low until 256 new intervals are in. The lock stays.
 *
 * Lock: set by 8 accepted PDUs in sequence, not counting one that shows a gap. 100 ms without an accepted
 * PDU, or an unbind, clears it and counts one unlock. A refused PDU leaves the lock and restarts the
 * count of 8.
 *
 * Stopped input (stop_i, Milan v1.2 5.3.8.7): PDUs are still judged and counted, but the lock, the timing
 * point and the restart pulse do not see them.
 *
 * Bind: the rising edge of en_i clears the ten counters and the lock (Milan v1.2 5.3.8.10). The falling edge
 * clears no counter.
 *
 * Reasons: docs/design/MEDIA_CLOCK_PATH.md, "The CRF receiver".
 */

`default_nettype none

module KL_crf_rx #(
  parameter int CLK_FREQ_HZ_P = 50_000_000,       //! clk_i in Hz
  //! clk_i cycles of the interval in which each of the six interval counters adds at most one. Milan v1.2
  //! Table 5.6 allows at most 1 second, which is the default
  parameter int unsigned IVAL_CYC_P = CLK_FREQ_HZ_P,
  //! the longest transit time in ns that a talker adds to its timestamps (IEEE 1722-2016 10.7): 2 ms for the
  //! Class A reservation that Milan v1.2 7.3.3 wants
  parameter int unsigned MAXTT_NS_P = 2_000_000,
  //! ns above MAXTT_NS_P from which a timestamp counts as EARLY_TIMESTAMP
  parameter int unsigned EARLY_MARGIN_NS_P = 10_000_000
)(
  input  wire         clk_i,          //! the only clock
  input  wire         rst_n,          //! synchronous reset, active low

  //! --- the parsed PDU, valid with frame_p_i ---------------------------------
  input  wire         frame_p_i,      //! one-cycle pulse: a frame of any stream was parsed
  input  wire [7:0]   subtype_i,      //! AVTP subtype; CRF is 4
  input  wire [7:0]   seq_i,          //! sequence_num
  input  wire [63:0]  sid_frame_i,    //! stream_id of the frame
  input  wire [31:0]  pullbase_i,     //! {pull[31:29], base_frequency[28:0]}
  input  wire [63:0]  fsh_i,          //! {crf_data_length, timestamp_interval, timestamp[63:32]}
  input  wire [63:0]  fsh2_i,         //! {timestamp[31:0], not used}
  input  wire [7:0]   type_i,         //! CRF type
  //! media clock restart: a level that the talker toggles and then holds for at least 8 PDUs (IEEE
  //! 1722-2016 10.4.3)
  input  wire         mr_i,
  //! timestamp uncertain. A CRF header has it where the common header has tv (IEEE 1722-2016 10.4.5), so
  //! the caller connects the parser's tv here
  input  wire         tu_i,

  input  wire [63:0]  ptp_now_i,      //! gPTP time in ns

  //! --- the input's state ----------------------------------------------------
  input  wire         en_i,           //! the input is bound
  input  wire [63:0]  sid_i,          //! stream_id to follow
  input  wire         stop_i,         //! bound but stopped (Milan v1.2 5.3.8.7)

  //! --- the measurement ------------------------------------------------------
  output logic signed [31:0] delta_o, //! the last timestamp minus ptp_now_i
  //! ns: 256 PDU intervals of the talker's clock minus their nominal 512 ms; 1 ppm is 512
  output logic signed [31:0] rate_o,
  //! rate_o comes from 256 intervals without a break. It falls in the cycle of the PDU that shows the break
  output wire         rate_valid_o,

  //! --- the counters of Milan v1.2 Table 5.6, 32 bits each, wrapping -----------
  output logic [31:0] pdu_count_o,    //! FRAMES_RX: accepted PDUs
  output logic [31:0] fmt_err_o,      //! UNSUPPORTED_FORMAT: intervals with a refused PDU
  output logic [31:0] seq_err_o,      //! SEQ_NUM_MISMATCH: intervals with a gap in sequence_num
  output logic [31:0] mr_cnt_o,       //! MEDIA_RESET: intervals with a toggle of mr
  output logic [31:0] tu_cnt_o,       //! TIMESTAMP_UNCERTAIN: intervals with tu set
  output logic [31:0] late_cnt_o,     //! LATE_TIMESTAMP: intervals with a timestamp in the past
  output logic [31:0] early_cnt_o,    //! EARLY_TIMESTAMP: intervals with a timestamp too far ahead
  output logic        locked_o,       //! the lock, see the banner
  output logic [31:0] cnt_locked_o,   //! MEDIA_LOCKED: times the lock was set
  output logic [31:0] cnt_unlocked_o, //! MEDIA_UNLOCKED: times it was lost
  output logic [31:0] cnt_intr_o,     //! STREAM_INTERRUPTED: gaps of 2 or more PDUs, and a lock lost by silence
  //! one-cycle pulse: a counter changed, so the controllers may be told (Milan v1.2 5.4.5.2, Table 5.22)
  output logic        dirty_p_o,

  //! --- to the media clock ----------------------------------------------------
  //! one-cycle pulse: mr toggled on an accepted PDU. Streams that take their time from this clock must
  //! toggle theirs (IEEE 1722-2016 10.4.3)
  output logic        mr_toggle_p_o,
  output logic        ts_p_o,         //! one-cycle pulse: a timing point for the servo (IEEE 1722-2016 10.8)
  output logic [63:0] ts_o,           //! its timestamp, valid with ts_p_o
  output wire         tu_o            //! tu of the last accepted PDU
);

  //! the profile of Milan v1.2 7.3.2
  localparam [7:0]  CRF_SUBTYPE_C  = 8'h04;
  localparam [7:0]  CRF_TYPE_AS_C  = 8'h01;   //! CRF_AUDIO_SAMPLE
  localparam [28:0] CRF_BASEHZ_C   = 29'd48000;
  localparam [15:0] CRF_DLEN_C     = 16'd8;   //! octets: one timestamp per PDU
  localparam [15:0] CRF_IVAL_C     = 16'd96;  //! samples from one timestamp to the next

  localparam logic [31:0] NOM_PDU_NS_C  = 32'd2_000_000;  //! 96 samples at 48 kHz
  localparam int unsigned RATE_LOG2_C   = 8;   //! 256 PDUs in the ring
  localparam logic [63:0] NOM_WIN_NS_C  = 64'(NOM_PDU_NS_C) << RATE_LOG2_C;

  //! A step between two timestamps that no healthy talker makes. In 2 ms the two clocks drift apart by up to
  //! 601 ns (200 ppm of gPTP trim and 100 ppm of oscillator), and each timestamp is up to 384 ns coarse. The sum,
  //! 1369 ns, is rounded up to 2048 ns. Derivation: docs/design/TIME_SYNC.md, "Media boundary".
  localparam int unsigned RATE_DRIFT_NS_C =
    (NOM_PDU_NS_C * (200 + 100) + (1_000_000 - 100) - 1)
      / (1_000_000 - 100);
  localparam logic [63:0] TS_JUMP_NS_C =
    64'd1 << $clog2(RATE_DRIFT_NS_C + 2 * 384);

  //! the lock: PDUs that set it, cycles of silence that clear it
  localparam int unsigned SETTLE_C   = 8;
  localparam int unsigned TOUT_CYC_C = CLK_FREQ_HZ_P / 10;

  //! "the loss of several AVTPDUs" (Milan v1.2 Table 5.6, STREAM_INTERRUPTED), as KL_avtp_rx_monitor_ctx counts it
  localparam int unsigned INTR_MIN_LOST_C = 2;
  //! ns ahead of gPTP time from which a timestamp is too early
  localparam logic [31:0] EARLY_LIMIT_C = 32'(MAXTT_NS_P)
                                        + 32'(EARLY_MARGIN_NS_P);

  //! The subtype is not checked here but in w_fmt_ok: an AAF PDU with this stream_id was received on this input,
  //! so it is a wrong format, not a foreign PDU (#765)
  wire w_hit = frame_p_i && en_i && (sid_frame_i == sid_i);

  wire w_fmt_ok = (subtype_i == CRF_SUBTYPE_C)
               && (type_i == CRF_TYPE_AS_C)
               && (pullbase_i[31:29] == 3'd0)
               && (pullbase_i[28:0]  == CRF_BASEHZ_C)
               && (fsh_i[63:48] == CRF_DLEN_C)
               && (fsh_i[47:32] == CRF_IVAL_C);

  wire [63:0] w_crf_ts = {fsh_i[31:0], fsh2_i[63:32]};

  //! The ring: one block RAM with one port, which gives out the old entry and takes the new one in the same cycle.
  //! 32 bits are enough, because rate_o is a difference modulo 2^32.
  (* ram_style = "block" *)
  logic [31:0] ts_hist_r [0:(1<<RATE_LOG2_C)-1];
  logic [31:0] hist_old_r;   //! the timestamp of 256 PDUs ago
  logic [31:0] ts_new_r;     //! the new timestamp, in the same cycle as hist_old_r
  logic [63:0] prev_ts_ns_r;  //! all 64 bits, so that a step of 2^32 ns shows too
  logic        prev_tu_r;
  assign tu_o = prev_tu_r;
  logic        rate_seeded_r;  //! the two before hold a PDU since the last bind or silence
  logic        rate_valid_r;
  logic        rate_pend_r;  //! the ring was full: the rate follows in the next cycle
  logic [RATE_LOG2_C-1:0] hidx_r;
  logic [8:0]  hfill_r;                           //! timestamps in the ring, at most 256
  logic [7:0]  exp_seq_r;
  logic        have_seq_r;
  logic [2:0]  settle_r;
  logic [$clog2(TOUT_CYC_C+1)-1:0] tout_r;
  //! the level of mr to compare with, once a PDU has given it
  logic        prev_mr_r;
  logic        mr_seeded_r;
  logic        en_q;                              //! en_i one cycle ago

  wire w_acc = w_hit && w_fmt_ok;
  //! accepted, and the input is not stopped: only these reach the media clock
  wire w_acc_run_w = w_acc && !stop_i;

  wire signed [31:0] w_tsd = 32'(signed'(w_crf_ts - ptp_now_i));
  //! Only a stream without a reservation may arrive late (IEEE 1722-2016 10.6), and Milan v1.2 7.3.3 reserves
  //! this one. So each of the two is a fault to count.
  wire w_late_w  = w_tsd < 0;
  wire w_early_w = !w_late_w && (unsigned'(w_tsd) > EARLY_LIMIT_C);
  //! PDUs lost before this one, modulo 256
  wire [7:0] w_lost_w = seq_i - exp_seq_r;

  //! What this PDU adds to the interval counters. A refused PDU counts as a wrong format and as nothing else.
  wire w_ev_uf_w = w_hit && !w_fmt_ok;
  wire w_ev_sm_w = w_acc && have_seq_r && (seq_i != exp_seq_r);
  wire w_ev_mr_w = w_acc && mr_seeded_r && (mr_i != prev_mr_r);
  wire w_ev_tu_w = w_acc && tu_i;
  wire w_ev_lt_w = w_acc && w_late_w;
  wire w_ev_et_w = w_acc && w_early_w;
  //! STREAM_INTERRUPTED is PER-EVENT (no interval flag). A stopped input plays nothing that could be interrupted
  //! (#762)
  wire w_ev_si_w = w_ev_sm_w && (w_lost_w >= 8'(INTR_MIN_LOST_C)) && !stop_i;
  //! the input was bound
  wire w_bind_rise_w = en_i && !en_q;
  //! the input was unbound
  wire w_bind_fall_w = !en_i && en_q;

  //! What breaks the ring. Both edges of tu count, because the talker's time may have moved at either; a tu that
  //! stays set does not, so the clock can still be followed.
  wire [63:0] ts_spacing_ns_w = w_crf_ts - prev_ts_ns_r;
  wire ts_jump_w = (ts_spacing_ns_w < (64'(NOM_PDU_NS_C) - TS_JUMP_NS_C))
                || (ts_spacing_ns_w > (64'(NOM_PDU_NS_C) + TS_JUMP_NS_C));
  wire tu_change_w = tu_i != prev_tu_r;
  wire rate_break_w = w_acc && rate_seeded_r &&
    (tu_change_w || ts_jump_w || (have_seq_r && (seq_i != exp_seq_r)));
  //! Low already in the cycle that finds the break: the servo may read the rate in that very cycle.
  assign rate_valid_o = rate_valid_r && en_i && !stop_i &&
                        !w_bind_rise_w && !rate_break_w;

  // The interval of the interval counters
  localparam int unsigned IVALW_C = (IVAL_CYC_P <= 2) ? 1
                                                      : $clog2(IVAL_CYC_P);
  logic [IVALW_C-1:0] iv_div_r;
  logic               iv_tick_r;
  //! seen in this interval: refused, gap, mr, tu, late, early
  logic               iv_uf_r, iv_sm_r;
  logic               iv_mr_r, iv_tu_r, iv_lt_r, iv_et_r;

  always_ff @(posedge clk_i) begin : iv_tick_gen
    if (!rst_n) begin
      iv_div_r  <= '0;
      iv_tick_r <= 1'b0;
    end else if (32'(iv_div_r) >= IVAL_CYC_P - 1) begin
      iv_div_r  <= '0;
      iv_tick_r <= 1'b1;
    end else begin
      iv_div_r  <= iv_div_r + 1'b1;
      iv_tick_r <= 1'b0;
    end
  end : iv_tick_gen

  //! no reset: a block RAM has none, and hfill_r keeps an old entry from use
  always_ff @(posedge clk_i) begin : ts_hist_port
    if (w_acc) begin
      ts_hist_r[hidx_r] <= w_crf_ts[31:0];
      hist_old_r        <= ts_hist_r[hidx_r];
    end
  end : ts_hist_port

  always_ff @(posedge clk_i) begin : engine
    if (!rst_n) begin
      delta_o <= '0; rate_o <= '0;
      pdu_count_o <= '0; fmt_err_o <= '0; seq_err_o <= '0;
      mr_cnt_o <= '0; tu_cnt_o <= '0; late_cnt_o <= '0; early_cnt_o <= '0;
      locked_o <= 1'b0; cnt_locked_o <= '0; cnt_unlocked_o <= '0;
      cnt_intr_o <= '0;
      dirty_p_o <= 1'b0;
      mr_toggle_p_o <= 1'b0;
      ts_p_o <= 1'b0; ts_o <= '0;
      hidx_r <= '0; hfill_r <= '0;
      exp_seq_r <= '0; have_seq_r <= 1'b0;
      settle_r <= '0; tout_r <= '0;
      ts_new_r <= '0; rate_pend_r <= 1'b0;
      prev_ts_ns_r <= '0; prev_tu_r <= 1'b0;
      rate_seeded_r <= 1'b0; rate_valid_r <= 1'b0;
      prev_mr_r <= 1'b0; mr_seeded_r <= 1'b0; en_q <= 1'b0;
      iv_uf_r <= 1'b0; iv_sm_r <= 1'b0;
      iv_mr_r <= 1'b0; iv_tu_r <= 1'b0; iv_lt_r <= 1'b0; iv_et_r <= 1'b0;
    end else begin
      en_q <= en_i;
      dirty_p_o <= 1'b0;
      mr_toggle_p_o <= w_ev_mr_w & ~w_bind_rise_w & ~stop_i;
      ts_p_o <= w_acc_run_w;
      if (w_acc_run_w) ts_o <= w_crf_ts;
      //! FRAMES_RX counts each PDU at once (IEEE 1722.1-2021 Table 7-157, #726)
      if (w_acc) begin
        pdu_count_o <= pdu_count_o + 32'd1;
        dirty_p_o <= 1'b1;
      end
      //! The end of an interval: one more for each kind seen. A PDU in this very cycle belongs to the old interval.
      if (iv_tick_r) begin
        if (iv_uf_r || w_ev_uf_w)
          fmt_err_o <= fmt_err_o + 32'd1;
        if (iv_sm_r || w_ev_sm_w)
          seq_err_o <= seq_err_o + 32'd1;
        if (iv_mr_r || w_ev_mr_w) mr_cnt_o    <= mr_cnt_o    + 32'd1;
        if (iv_tu_r || w_ev_tu_w) tu_cnt_o    <= tu_cnt_o    + 32'd1;
        if (iv_lt_r || w_ev_lt_w) late_cnt_o  <= late_cnt_o  + 32'd1;
        if (iv_et_r || w_ev_et_w) early_cnt_o <= early_cnt_o + 32'd1;
        if ((iv_uf_r || w_ev_uf_w) || (iv_sm_r || w_ev_sm_w) ||
            (iv_mr_r || w_ev_mr_w) || (iv_tu_r || w_ev_tu_w) ||
            (iv_lt_r || w_ev_lt_w) || (iv_et_r || w_ev_et_w))
          dirty_p_o <= 1'b1;
        iv_uf_r  <= 1'b0;
        iv_sm_r  <= 1'b0;
        iv_mr_r  <= 1'b0;
        iv_tu_r  <= 1'b0;
        iv_lt_r  <= 1'b0;
        iv_et_r  <= 1'b0;
      end else begin
        iv_uf_r  <= iv_uf_r  | w_ev_uf_w;
        iv_sm_r  <= iv_sm_r  | w_ev_sm_w;
        iv_mr_r  <= iv_mr_r  | w_ev_mr_w;
        iv_tu_r  <= iv_tu_r  | w_ev_tu_w;
        iv_lt_r  <= iv_lt_r  | w_ev_lt_w;
        iv_et_r  <= iv_et_r  | w_ev_et_w;
      end

      if (w_ev_si_w) begin
        cnt_intr_o <= cnt_intr_o + 32'd1;
        dirty_p_o  <= 1'b1;
      end

      //! One cycle after the PDU, when the RAM has given out the old timestamp. This stands before the code for a new
      //! PDU, which may ask for the next rate in the same cycle.
      if (rate_pend_r && !rate_break_w) begin
        rate_o      <= 32'(signed'(ts_new_r - hist_old_r
                                   - NOM_WIN_NS_C[31:0]));
        rate_pend_r <= 1'b0;
        rate_valid_r <= 1'b1;
      end

      //! 100 ms without an accepted PDU; a stopped input counts as silent
      if (w_acc_run_w) begin
        tout_r <= '0;
      end else if (tout_r == TOUT_CYC_C[$clog2(TOUT_CYC_C+1)-1:0]) begin
        if (locked_o) begin
          locked_o       <= 1'b0;
          cnt_unlocked_o <= cnt_unlocked_o + 32'd1;
          dirty_p_o      <= 1'b1;
          //! the silence interrupts what a started input plays (Milan v1.2 Table 5.6, #762)
          if (en_i && !stop_i) cnt_intr_o <= cnt_intr_o + 32'd1;
        end
        settle_r <= '0;
        //! After real silence the next PDU may come from another talker, so nothing is compared with the old one. On
        //! a stopped input PDUs may still arrive, and a reset here would count a gap and a restart that never
        //! happened.
        if (!stop_i) begin
          have_seq_r <= 1'b0;
          hfill_r  <= '0;
          rate_seeded_r <= 1'b0;
          rate_valid_r <= 1'b0;
          rate_pend_r <= 1'b0;
          mr_seeded_r <= 1'b0;
        end
      end else begin
        tout_r <= tout_r + 1'b1;
      end

      if (w_hit) begin
        if (!w_fmt_ok) begin
          //! a refused PDU leaves the lock and restarts the count of 8
          settle_r  <= '0;
          //! It was received all the same, so the next PDU in order shows no gap (#775). It does not start the
          //! sequence: only an accepted PDU sets have_seq_r.
          exp_seq_r <= seq_i + 8'd1;
        end else begin
          if (have_seq_r && (seq_i != exp_seq_r)) begin
            settle_r  <= '0;
          end else if (stop_i) begin
            //! a stopped input does not come nearer to the lock
          end else if (settle_r != 3'(SETTLE_C - 1)) begin
            settle_r <= settle_r + 3'd1;
          end else if (!locked_o) begin
            locked_o     <= 1'b1;
            cnt_locked_o <= cnt_locked_o + 32'd1;
            dirty_p_o    <= 1'b1;
          end
          exp_seq_r  <= seq_i + 8'd1;
          have_seq_r <= 1'b1;
          prev_mr_r   <= mr_i;
          mr_seeded_r <= 1'b1;

          delta_o <= w_tsd;

          ts_new_r    <= w_crf_ts[31:0];
          prev_ts_ns_r <= w_crf_ts;
          prev_tu_r <= tu_i;
          rate_seeded_r <= 1'b1;
          rate_pend_r <= (hfill_r == 9'(1 << RATE_LOG2_C)) && !rate_break_w;
          if (rate_break_w) begin
            //! This PDU is the first of a new ring. The RAM is not cleared: every old entry is overwritten before it
            //! could be read.
            hfill_r <= 9'd1;
            rate_valid_r <= 1'b0;
          end else if (hfill_r != 9'(1 << RATE_LOG2_C)) begin
            hfill_r <= hfill_r + 9'd1;
          end
          hidx_r <= hidx_r + 1'b1;
        end
      end

      //! An unbind while locked counts one unlock at once, as an AAF input does (#653). Then MEDIA_LOCKED equals
      //! MEDIA_UNLOCKED, which Milan v1.2 Table 5.6 reads as "not synchronized". A timeout in this same cycle writes
      //! the same values, so it counts once.
      if (w_bind_fall_w && locked_o) begin
        locked_o       <= 1'b0;
        cnt_unlocked_o <= cnt_unlocked_o + 32'd1;
        dirty_p_o      <= 1'b1;
      end

      //! not-bound -> bound: nothing of the old binding may count for the new one, neither its mr level nor its
      //! sequence. This stands last, so it wins over everything above.
      if (w_bind_rise_w) begin
        hfill_r <= '0;
        rate_pend_r <= 1'b0;
        rate_seeded_r <= 1'b0;
        rate_valid_r <= 1'b0;
        mr_seeded_r <= 1'b0;
        have_seq_r  <= 1'b0;
        settle_r    <= '0;
        //! all ten counters start at zero with each binding (Milan v1.2 5.3.8.10)
        pdu_count_o    <= '0;
        fmt_err_o      <= '0;
        seq_err_o      <= '0;
        mr_cnt_o       <= '0;
        tu_cnt_o       <= '0;
        late_cnt_o     <= '0;
        early_cnt_o    <= '0;
        cnt_locked_o   <= '0;
        cnt_unlocked_o <= '0;
        cnt_intr_o     <= '0;
        //! a kind seen before the bind would add one to a new counter
        iv_uf_r  <= 1'b0;
        iv_sm_r  <= 1'b0;
        iv_mr_r  <= 1'b0;
        iv_tu_r  <= 1'b0;
        iv_lt_r  <= 1'b0;
        iv_et_r  <= 1'b0;
        //! The lock falls without counting an unlock: both counters are 0 now, and Table 5.6 allows MEDIA_UNLOCKED to
        //! be equal to MEDIA_LOCKED or one less, never more
        locked_o <= 1'b0;
        //! the counters changed, so the controllers are told
        dirty_p_o <= 1'b1;
      end
    end
  end : engine

endmodule

`default_nettype wire
