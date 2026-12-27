/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 *
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

//---------------------------------------------------------------------------//
/*
------------------------------------------------------------------------------
  File        : KL_crf_rx.sv
  Description : Milan CRF Media Clock Input engine (measurement half).

                Consumes the avtp_stream_parser's per-frame pulse and
                validates Avnu Pro Audio CRF Media Clock Stream PDUs
                (Milan v1.2 7.3.2 / IEEE 1722-2016 Clause 10): subtype 4,
                type CRF_AUDIO_SAMPLE (1), pull 0, base_frequency 48000,
                timestamps_per_pdu 1 (crf_data_length 8),
                timestamp_interval 96 => 500 PDUs/s, one 64-bit gPTP-ns
                reference timestamp per PDU.

                Outputs (CSR-read, all captured per accepted PDU):
                  delta_o : crf_ts - ptp_now (signed 32) - the phase error
                            the fabric media-clock servo consumes (same
                            contract as the AAF ts_delta CSR 0x6EC).
                  rate_o  : accumulated (crf_ts[n] - crf_ts[n-256]) minus
                            nominal 256*2ms, signed ns per 512 ms window -
                            the frequency error input. Updates one clk after
                            the accepted PDU (the 256-entry ts history lives
                            in a single-port READ_FIRST BRAM ring; the read
                            lands the cycle after the accept - a fixed +1
                            clk skew, invisible to the ms-scale CSR poll).
                            Holds the last clean value while rate_valid_o
                            is low after tu edges, timestamp jumps or gaps.
                  locked_o: 8 clean consecutive PDUs consumed while started
                            establish lock; drops after 100 ms
                            without a consumed accepted PDU, or at once on
                            an unbind, each scoring one unlock (mirrors the
                            AAF media-lock contract). A profile validation
                            error breaks settling but retains an existing
                            lock and does not refresh the timeout. It counts
                            in UNSUPPORTED_FORMAT at the observation-interval
                            commit: fmt_err_o, full-width via GET_COUNTERS,
                            low 8 bits at CRF_STATUS[15:8] (0x74C).
                  lock/unlock event counters: this Stream Input's Table
                            5.6 MEDIA_LOCKED / MEDIA_UNLOCKED.

                COUNTER SEMANTICS split per Milan v1.2 Table 5.6, exactly
                (5.3.8.10 keeps the Stream Input counters "for each Stream
                Input" with no CRF exemption, and 5.4.2.25 Table 5.16
                makes ALL TEN mandatory "for each Stream Input" - so the
                0x0F3F mask milan_datapath serves on GET_COUNTERS for the
                CRF Media Clock Input (#529) stays whole and every bit in
                it has to be a MEASUREMENT, never a constant):

                * cnt_locked / cnt_unlocked / cnt_intr (STREAM_INTERRUPTED)
                  are EVENT counters ("incremented each time ...") - per
                  event.
                * pdu_count (FRAMES_RX) counts each accepted AVTPDU,
                  with 32-bit wrap, per IEEE 1722.1-2021 Table 7.157.
                  Issue #726 ruling 6125741685 (2026-10-12) applies.
                * fmt_err (UNSUPPORTED_FORMAT),
                  seq_err (SEQ_NUM_MISMATCH), mr_cnt (MEDIA_RESET), tu_cnt
                  (TIMESTAMP_UNCERTAIN), late_cnt (LATE_TIMESTAMP) and
                  early_cnt (EARLY_TIMESTAMP) are OBSERVATION-INTERVAL
                  counters: "incremented at the end of every observation
                  interval during which ..." where "the duration of the
                  observation interval is implementation-specific and shall
                  be less than or equal to 1 second". A PDU verdict only
                  SETS a seen flag; the tick derived from CLK_FREQ_HZ_P
                  (IVAL_CYC_P, default = the 1 s clause ceiling) commits +1
                  per flagged counter, so N events inside one interval move
                  a counter by AT MOST ONE. The per-frame reading is IEEE
                  1722.1-2021 Table 7-153's, not Milan's, and serving it
                  read ~500x high at the 500 PDU/s CRF cadence.

                THE CRF READING of the five counters that used to be
                advertised-but-constant (traceability AVTP-5t):

                * STREAM_INTERRUPTED "each time the stream playback is
                  interrupted for any reason other than a Controller Unbind
                  operation ... this can include the loss of several
                  AVTPDUs". The CRF sink's "playback" is media-clock
                  recovery and the clause's own example is the trigger: an
                  accepted PDU whose sequence_num shows >= 2 lost PDUs
                  (INTR_MIN_LOST_C, the KL_avtp_rx_monitor law verbatim).
                  The 100 ms silence timeout of a started, bound, locked
                  sink is the other trigger (#762): the first PDU after it
                  re-seeds the sequence, so the silence is counted at its
                  own unlock, once. A Controller Unbind drops en_i, so no
                  PDU is accepted and its unlock counts nothing - the
                  clause's exclusion holds structurally. A STOPPED sink's
                  timeout unlocks without counting it, and its sequence
                  gaps count SEQ_NUM_MISMATCH but not it: a stopped input
                  has no playback to interrupt (5.3.8.7, #762).
                * MEDIA_RESET "the 'mr' bit was toggled in any of the
                  received Stream Data AVTPDUs" - the RECEIVED bit of the
                  CRF PDU (mr_i, frame byte O+1 bit 3; IEEE 1722-2016
                  10.4.3 gives CRF the same mr as 4.4.4.3 and holds it >= 8
                  PDUs), so only the EDGE counts. The era's first accepted
                  PDU SEEDS the reference without counting; a bind edge or
                  a 100 ms silence re-seeds, so a new talker's mr level is
                  never scored as this stream's toggle (the 4d31ecfb rule).
                  THE SAME EDGE LEAVES THIS MODULE as mr_toggle_p_o: 10.4.3
                  gives the received bit a SECOND duty beyond the counter -
                  "toggle the mr bit in any outgoing media streams that are
                  deriving timestamps from the CRF stream" - and a counter
                  cannot serve it (the interval fold collapses N toggles to
                  one increment and delays it up to a second). See that
                  port's own note (gh #62 H2a).
                * TIMESTAMP_UNCERTAIN "the 'tu' bit was set in any of the
                  received Stream Data AVTPDUs" - tu_i. NOTE the CRF
                  ALTERNATIVE header (1722-2016 10.4.5) carries tu at byte
                  O+1 bit 0, where the common stream header carries tv;
                  byte O+3 is the CRF `type` field, so the common-header tu
                  extraction reads a CRF PDU's type LSB and would report
                  tu=1 on every conformant CRF_AUDIO_SAMPLE PDU.
                * LATE_TIMESTAMP / EARLY_TIMESTAMP "an AVTP timestamp field
                  that was in the past" / "too far in the future to
                  process", applied to the CRF reference timestamp - the
                  only timestamp a CRF PDU carries, and the one 1722-2016
                  10.6 says the Listener "can simply compare to the local
                  gPTP clock". 10.7 sets T_CRF = source + Max Transit Time,
                  so the delta is nominally POSITIVE and bounded by TTmax;
                  10.6 says an UNRESERVED CRF stream can deliver a
                  timestamp already in the past, and Milan 7.3.3 mandates a
                  Class A reservation - so a past timestamp is exactly the
                  fault LATE_TIMESTAMP names, and further ahead than
                  MAXTT_NS_P + EARLY_MARGIN_NS_P is "too far in the future"
                  (the KL_avtp_rx_monitor pres_ofs + margin shape,
                  EARLY_MARGIN_NS_P).

                No Table 5.16 bit is dropped: the clause exempts nothing,
                and every one of the ten now moves off a measured event.

                THE ERA RULE (5.3.8.10, the sentence that closes Table 5.6):
                "The PAAD-AE shall reset all of these counters to zero each
                time the Stream Input changes its state from not bound to
                bound", and expressly NOT the other way - "the PAAD-AE does
                not reset these counters when the Stream Input changes its
                state from bound to not bound". en_i IS that bound state
                (milan_datapath: ACMP sink-1 bind | bench CSR lever), so its
                RISING edge wipes all ten tallies, the interval seen flags
                and locked_o. locked_o falls WITHOUT scoring an unlock:
                MEDIA_LOCKED = MEDIA_UNLOCKED = 0 is Table 5.6's own reading
                of "not synchronized", and a +1 into a zeroed MEDIA_UNLOCKED
                would strand the sink at UNLOCKED = LOCKED + 1, which is
                neither of the two states the clause allows. The FALLING
                edge resets nothing; while locked it drops locked_o and
                scores the one unlock a Controller Unbind is, as the AAF
                inputs do (task #32), so the pair reads MEDIA_LOCKED =
                MEDIA_UNLOCKED from the unbind on (#653).

                The stream to follow is selected by sid_i/en_i: the
                processor's ACMP bind of the CRF sink, ORed in
                milan_datapath with the CSR pair as the bench lever.

  Spec refs   : Milan v1.2 7.3.2-7.3.4, 5.3.8.10 Table 5.6, 5.4.2.25
                Table 5.16; IEEE 1722-2016 Clause 10 (10.4.3 mr, 10.4.5 tu,
                10.6/10.7 CRF timestamp placement)
  Company     : Kebag Logic
  Project     : Milan AVB endstation
------------------------------------------------------------------------------
*/
//---------------------------------------------------------------------------//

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
  output logic [63:0] ts_o            //! its timestamp, valid with ts_p_o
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

  //! ring of accepted ts (the 512 ms frequency-error window) in ONE
  //! single-port READ_FIRST block RAM - never a multi-read-port LUTRAM
  //! replica structure (the 0x4B read-port-divergence rule). The only
  //! access the algorithm needs is read-old + write-new at hidx_r on an
  //! accepted PDU; same-port READ_FIRST returns the pre-write content, so
  //! both happen in one well-defined access. Entries keep ts[31:0] only:
  //! rate_o is a 32-bit truncation and subtraction is congruent mod 2^32,
  //! so the high half can never influence the result (bit-exact vs 64-bit
  //! storage for all inputs; the flop-file original was pruned the same
  //! way by synthesis).
  (* ram_style = "block" *)
  logic [31:0] ts_hist_r [0:(1<<RATE_LOG2_C)-1];
  logic [31:0] hist_old_r;   //! the timestamp of 256 PDUs ago
  logic [31:0] ts_new_r;     //! the new timestamp, in the same cycle as hist_old_r
  logic [63:0] prev_ts_ns_r;  //! all 64 bits, so that a step of 2^32 ns shows too
  logic        prev_tu_r;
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
