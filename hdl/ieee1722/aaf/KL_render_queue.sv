/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * KL_render_queue: holds the received audio until its time comes, so that each sample reaches the pins at its
 * presentation time (IEEE 1722-2016 4.3.2, 7.5). One queue per Stream Input, between the AAF depacketizer and
 * the render crossbars.
 *
 * Frames: the media events of the clock domain (KL_media_domain_event) count them. Frame n starts at the pins at
 * ev_ns_i of event n. A row of a queue is one frame of one stream, at address frame number modulo ROWS_C.
 *
 * Write: a PDU's timestamp less ev_ns_i, divided by the sample period Ps and rounded, gives the frame of its
 * first audio event. Event k of the PDU goes k frames further.
 * Count: a PDU with hdr_count_i goes after the stream's last frame, further by the frames of the PDUs lost before it
 * (docs/design/MEDIA_CLOCK_FOLLOWING.md, "Uncertain time"). Dropped: a repeated or late PDU, in untimed_o, and one
 * beyond the queue, in early_o. When the queue has run empty the stream starts anew at R + NORMAL_C.
 *
 * Read: at media event n, interface i reads frame n + K_i (IF_LEAD_P): PAIRS_C beats per stream, zero in empty
 * lanes, then render_tick_p_o[i]. Then frame R = n + the smallest K is consumed, and its rows are cleared.
 *
 * Each audio event is judged alone, by its frame F:
 *   F <= R             late, dropped           late_o
 *   F >= R + ROWS_C    too early, dropped      early_o
 *   between them       written; an interface that has already read F gives silence there
 * A PDU counts once in each, and once in refused_o. One without a valid timestamp, or whose payload comes before
 * its frame is known, is not written and counts in untimed_o.
 *
 * Slip (slips_o): a playing stream has no sample for a frame, or two PDUs give the same frame. A lost PDU gives
 * one, and so does a talker whose media clock runs at another rate than ours.
 *
 * Flush: a bind loss or a reset clears all rows of a stream, which reads silence meanwhile.
 *
 * INPUT_LOOPBACK_P adds a RAM with mapped samples for the talkers: docs/design/INPUT_MAPPED_LOOPBACK.md.
 * Reasons: docs/design/MEDIA_CLOCK_FOLLOWING.md, "The listener: each sample at its presentation time".
 */

`default_nettype none

module KL_render_queue #(
  parameter int unsigned N_STREAMS_P   = 8,       //! Stream Inputs, 1 to 8
  parameter int unsigned N_CH_P        = 8,       //! channels kept per stream, 1 to 8; higher ones are dropped
  parameter int unsigned FS_HZ_P       = 48_000,  //! media rate in Hz; it must divide 3e9
  //! the longest time from arrival to presentation that the queue must hold, in ns (Milan v1.2 4.4.2.1)
  parameter int unsigned MAX_HOLD_NS_P = 2_126_000,
  parameter int unsigned EV_LAT_NS_P   = 20_964,  //! ns from the start of a frame at the pins to its ev_p_i
  parameter int unsigned N_IF_P        = 1,       //! audio interfaces, 1 to 4
  //! byte i is K_i, at least 1: frames from a read to the pins of interface i (KL_media_if_latency_pkg)
  parameter logic [31:0] IF_LEAD_P     = 32'h0000_0002,
  parameter int unsigned PAY_LEAD_CYC_P = 16,     //! fewest cycles from hdr_p_i to the PDU's first beat
  parameter int unsigned MAX_EV_P      = 504,     //! most audio events in one PDU
  parameter int unsigned INPUT_LOOPBACK_P = 0,    //! 1: build the loopback copy
  parameter int unsigned INPUT_KEYS_P = 64,       //! loopback: entries of the input map
  parameter int unsigned INPUT_FIRST_P = 1,       //! loopback: map entry of its first channel
  parameter int unsigned INPUT_CH_P = 63,         //! loopback: number of channels
  parameter int unsigned CLK_FREQ_HZ_P = 100_000_000 //! clk_i in Hz
)(
  input  wire                      clk_i,        //! the only clock
  input  wire                      rst_n,        //! synchronous reset, active low

  //! --- header of a PDU, from the depacketizer -----------------------------
  //! one-cycle pulse: a PDU starts, with the next four values; s_tuser_i has its stream from here to its last beat
  input  wire                      hdr_p_i,
  input  wire [31:0]               hdr_ts_ns_i,  //! avtp_timestamp in ns
  input  wire                      hdr_tv_i,     //! tv: the timestamp is valid
  input  wire                      hdr_count_i,  //! PTP time is uncertain: place this PDU by the count
  input  wire [7:0]                hdr_seq_i,    //! sequence_num

  //! --- payload, from the depacketizer; there is no backpressure -----------
  //! [63:0]: a pair of S32BE lanes, the first on the wire in the low half. Above: the loopback's map and controls
  input  wire [63+(INPUT_KEYS_P*8+41)*(INPUT_LOOPBACK_P != 0):0] s_tdata_i,
  input  wire                      s_tvalid_i,   //! high for one cycle per beat
  input  wire                      s_tlast_i,    //! last beat of the PDU
  input  wire [3:0]                s_tuser_i,    //! Stream Input of the PDU

  input  wire [N_STREAMS_P*4-1:0]  wire_chans_i, //! channels in each stream's PDUs, 4 bits each; 0 means 2

  //! --- media clock and binding --------------------------------------------
  input  wire                      ev_p_i,       //! one-cycle pulse: a media event, one per frame
  input  wire [31:0]               ev_ns_i,      //! its time in gPTP ns, held until the next
  input  wire [N_STREAMS_P-1:0]    flush_i,      //! one-cycle pulse per stream: the binding is lost

  //! --- to the render crossbars (KL_chan_map_render) -----------------------
  //! [63:0]: a pair of S32BE lanes, as at the input. With the loopback, [87:64] is its sample
  output logic [63+24*(INPUT_LOOPBACK_P != 0):0] m_tdata_o,
  output logic [N_IF_P-1:0]        m_tvalid_o,   //! one bit per interface: the beat is for it
  output logic                     m_tlast_o,    //! last beat of the audio event
  output logic [3:0]               m_tuser_o,    //! Stream Input of the beat
  output logic [N_STREAMS_P*4-1:0] m_wire_chans_o, //! lanes per event, 4 bits per stream: always 2 * PAIRS_C
  output logic [N_IF_P-1:0]        render_tick_p_o, //! one-cycle pulse per interface: its frame is complete

  //! --- status -------------------------------------------------------------
  output logic [N_STREAMS_P-1:0]   pop_p_o,      //! one-cycle pulse: interface 0 got a sample of this stream
  //! last frame less R, 8 bits per stream: 0 when none is queued, at most 255
  output logic [N_STREAMS_P*8-1:0] lead_o,
  output logic [N_STREAMS_P-1:0]   idle_o,       //! no sample in interface 0's last read, or none since a flush
  output logic [N_STREAMS_P-1:0]   converged_o,  //! the stream has played without a gap for the time of CONV_DWELL_C
  output logic [15:0]              late_o,       //! PDUs with a late event; all five counters stop at 65535
  output logic [15:0]              early_o,      //! PDUs with a too-early event
  output logic [15:0]              refused_o,    //! PDUs with a late or a too-early event
  output logic [15:0]              untimed_o,    //! PDUs without a frame
  output logic [15:0]              slips_o       //! gaps (a run of missing frames counts once) and double frames
);

  //! the sample period Ps in 1/3 ns, a whole number: 62500 at 48 kHz
  localparam longint unsigned PS3_L   = 64'd3_000_000_000 / 64'(FS_HZ_P);
  localparam int unsigned     PS3_C   = 32'(PS3_L);
  //! rows needed: the longest hold and the event's latency, plus two for the rounding and the consumed row
  localparam longint unsigned HOLD3_L = (64'(MAX_HOLD_NS_P) + 64'(EV_LAT_NS_P)) * 64'd3;
  localparam int unsigned     SPAN_C  = 32'((HOLD3_L + PS3_L - 64'd1) / PS3_L) + 2;
  localparam int unsigned     RW_C    = $clog2(SPAN_C);       //! row bits
  localparam int unsigned     ROWS_C  = 1 << RW_C;            //! rows per stream
  localparam int unsigned     PAIRS_C = (N_CH_P + 1) / 2;     //! beats per event
  localparam int unsigned     PST_C   = 1 << $clog2(PAIRS_C); //! pair stride
  localparam int unsigned     SPAN_C2 = ROWS_C * PST_C;       //! words per stream
  localparam int unsigned     DEPTH_C = N_STREAMS_P * SPAN_C2;
  localparam int unsigned     AW_C    = $clog2(DEPTH_C);      //! bank address

  //! The count: frames in a PDU of class A (125 us), the longest gap that is a loss (10 ms, the time after which a
  //! stream is interrupted), and the frames from R at which a stream starts when its count gives no place (1 ms)
  localparam int unsigned     PDU_FR_C   = FS_HZ_P / 8000;
  localparam int unsigned     LOST_MAX_C = 80;
  localparam int unsigned     NORMAL_C   = FS_HZ_P / 1000;

  //! K_i, the lead of interface i
  function automatic int unsigned if_lead(input int unsigned i);
    return 32'(IF_LEAD_P[8*i +: 8]);
  endfunction
  function automatic int unsigned lead_min();
    int unsigned m = 255;
    for (int unsigned i = 0; i < N_IF_P; i++) if (if_lead(i) < m) m = if_lead(i);
    return m;
  endfunction
  function automatic int unsigned lead_max();
    int unsigned m = 0;
    for (int unsigned i = 0; i < N_IF_P; i++) if (if_lead(i) > m) m = if_lead(i);
    return m;
  endfunction
  localparam int unsigned KMIN_C = lead_min();
  localparam int unsigned KMAX_C = lead_max();

  //! A timestamp up to LATE_C frames before the latest event is still divided, and its audio events are judged one
  //! by one. Further back all are late, because no PDU has more than MAX_EV_P. LATE_C is a multiple of 3, so
  //! LATE_C * Ps is a whole number of ns.
  localparam int unsigned     LATE_C  = 3 * ((MAX_EV_P + 1) / 3);
  localparam longint unsigned BIAS_L  = 64'(LATE_C) * PS3_L / 64'd3;
  //! LATE_C * Ps is added before the division, so that its input is not negative. A quotient above LATE_C + QMAX_C
  //! is too early in any case.
  localparam int unsigned     QMAX_C  = ROWS_C + KMAX_C + 1;
  localparam int unsigned     QW_C    = $clog2(LATE_C + QMAX_C + 1);
  localparam longint unsigned NMAX_L  = (64'(LATE_C) + 64'(QMAX_C) + 64'd1) * PS3_L;
  localparam int unsigned     NW_C    = $clog2(NMAX_L);
  //! the remainder, and the value from which the quotient is rounded up
  localparam int unsigned     PW_C    = $clog2(PS3_C);
  localparam int unsigned     RND_C   = PS3_C - PS3_C / 2;
  //! from this sum on, in ns, the PDU is too early
  localparam longint unsigned DEARLY_L = (NMAX_L - PS3_L / 2 + 64'd2) / 64'd3;
  //! Frame numbers wrap. FW_C is wide enough that each difference taken here stays inside half the range; the
  //! widest is a sample's frame less R, or a counted one after the longest loss.
  localparam int unsigned     DTIME_C = (LATE_C + KMAX_C + 2 > QMAX_C + 9) ? LATE_C + KMAX_C + 2
                                                                         : QMAX_C + 9;
  localparam int unsigned     DLOST_C = ROWS_C + (LOST_MAX_C + 1) * PDU_FR_C;
  localparam int unsigned     DMAX_C  = (DTIME_C > DLOST_C) ? DTIME_C : DLOST_C;
  localparam int unsigned     FW_C    = $clog2(DMAX_C + 1) + 1;
  //! for converged_o: cycles per ms, and the time in ms
  localparam int unsigned     MS_DIV_C     = CLK_FREQ_HZ_P / 1000;
  localparam int unsigned     CONV_DWELL_C = 100;

  // Parameter checks
  if (N_STREAMS_P < 1 || N_STREAMS_P > 8) begin : g_chk_streams
    $error("KL_render_queue: N_STREAMS_P=%0d must be 1..8 (the crossbar's 3-bit stream field)", N_STREAMS_P);
  end : g_chk_streams
  if (N_CH_P < 1 || N_CH_P > 8) begin : g_chk_chans
    $error("KL_render_queue: N_CH_P=%0d must be 1..8 (the crossbar's 3-bit channel field)", N_CH_P);
  end : g_chk_chans
  if (N_IF_P < 1 || N_IF_P > 4) begin : g_chk_if
    $error("KL_render_queue: N_IF_P=%0d must be 1..4 (IF_LEAD_P carries four leads)", N_IF_P);
  end : g_chk_if
  if (KMIN_C < 1) begin : g_chk_lead
    $error("KL_render_queue: every interface's out-lead in IF_LEAD_P=%0h must be at least one frame: a read at an event cannot reach the frame that event marks", IF_LEAD_P);
  end : g_chk_lead
  if ((64'd3_000_000_000 % 64'(FS_HZ_P)) != 0) begin : g_chk_fs
    $error("KL_render_queue: FS_HZ_P=%0d does not divide 3e9, so Ps is not a whole number of thirds of a nanosecond", FS_HZ_P);
  end : g_chk_fs
  //! the queue surely holds (K_min + ROWS_C - 1.5) * Ps - EV_LAT_NS_P
  if (((64'd2 * (64'(KMIN_C) + 64'(ROWS_C)) - 64'd3) * PS3_L) < (64'd6 * (64'(MAX_HOLD_NS_P) + 64'(EV_LAT_NS_P))))
  begin : g_chk_hold
    $error("KL_render_queue: %0d rows hold less than MAX_HOLD_NS_P=%0d ns at fs=%0d with out-lead %0d", ROWS_C, MAX_HOLD_NS_P, FS_HZ_P, KMIN_C);
  end : g_chk_hold
  if (KMAX_C + 2 >= ROWS_C) begin : g_chk_window
    $error("KL_render_queue: the out-lead %0d leaves no window in %0d rows", KMAX_C, ROWS_C);
  end : g_chk_window
  if (DMAX_C >= (1 << (FW_C - 1)) || FW_C < RW_C + 3) begin : g_chk_wrap
    $error("KL_render_queue: %0d-bit frame numbers do not hold the window's differences at out-lead %0d", FW_C, KMAX_C);
  end : g_chk_wrap
  if (NW_C > 31 || DEARLY_L > 64'h7FFF_FFFF || PW_C + QW_C < NW_C) begin : g_chk_div
    $error("KL_render_queue: the divider's %0d-bit numerator does not fit the 32-bit timestamp difference", NW_C);
  end : g_chk_div
  //! The frame is known QW_C + 4 cycles after hdr_p_i: the difference, times 3, one per quotient bit, the rounding,
  //! and for a counted PDU the check of its place.
  if (PAY_LEAD_CYC_P < QW_C + 4) begin : g_chk_lead_cyc
    $error("KL_render_queue: PAY_LEAD_CYC_P=%0d is under the %0d cycles the header's frame takes", PAY_LEAD_CYC_P, QW_C + 4);
  end : g_chk_lead_cyc
  if (NORMAL_C + PDU_FR_C >= ROWS_C) begin : g_chk_normal
    $error("KL_render_queue: a stream cannot start %0d frames into %0d rows", NORMAL_C, ROWS_C);
  end : g_chk_normal
  if (MAX_EV_P < 1) begin : g_chk_max_ev
    $error("KL_render_queue: MAX_EV_P=%0d: a PDU walks at least one event", MAX_EV_P);
  end : g_chk_max_ev
  if (CLK_FREQ_HZ_P < 2000) begin : g_chk_clk
    $error("KL_render_queue: CLK_FREQ_HZ_P=%0d cannot divide to a millisecond observer period", CLK_FREQ_HZ_P);
  end : g_chk_clk

  //! the next channel; 0 after the stream's last
  function automatic logic [3:0] chwrap(input logic [3:0] ch, input logic [3:0] chans);
    chwrap = ((4'(ch + 4'd1)) == chans) ? 4'd0 : 4'(ch + 4'd1);
  endfunction

  //! a word's address; the strides are powers of two, so the fields only stand side by side
  function automatic logic [AW_C-1:0] waddr(input logic [3:0] s,
                                            input logic [RW_C-1:0] row,
                                            input logic [3:0] pair);
    waddr = AW_C'((32'(s) * ROWS_C + 32'(row)) * PST_C + 32'(pair));
  endfunction

  // Two block RAMs hold the samples. A word is {valid, sample}, and a cleared word is zero, so an empty lane reads
  // zero. A sample is in bank lane[0] ^ row[0], at {stream, row, lane / 2}. The two samples of a beat are then
  // always in different banks and are written in one cycle, and two neighbouring lanes are read in one cycle.
  (* ram_style = "block" *) logic [24:0] bank0_r [DEPTH_C];
  (* ram_style = "block" *) logic [24:0] bank1_r [DEPTH_C];

  logic              we0_w, we1_w;
  logic [AW_C-1:0]   wa0_w, wa1_w, ra_w;
  logic [24:0]       wd0_w, wd1_w;
  logic [24:0]       rd0_r, rd1_r;
  logic              fl_rd_w;      //! the stream being read is flushing

  always_ff @(posedge clk_i) begin : bank0_write
    if (we0_w) bank0_r[wa0_w] <= wd0_w;
  end : bank0_write
  //! a stream that is flushing reads zero
  always_ff @(posedge clk_i) begin : bank0_read
    if (fl_rd_w) rd0_r <= '0;
    else         rd0_r <= bank0_r[ra_w];
  end : bank0_read
  always_ff @(posedge clk_i) begin : bank1_write
    if (we1_w) bank1_r[wa1_w] <= wd1_w;
  end : bank1_write
  always_ff @(posedge clk_i) begin : bank1_read
    if (fl_rd_w) rd1_r <= '0;
    else         rd1_r <= bank1_r[ra_w];
  end : bank1_read

  // Frame numbers
  logic [FW_C-1:0] n_r;        //! frame of the latest media event
  logic [FW_C-1:0] r_r;        //! R, the last frame that every interface has read
  //! ev_ns_i is already new in the cycle of ev_p_i, n_r is not
  wire  [FW_C-1:0] n_now_w = n_r + FW_C'(ev_p_i);

  always_ff @(posedge clk_i) begin : frame_count
    if (!rst_n) n_r <= '0;
    else if (ev_p_i) n_r <= n_r + 1'b1;
  end : frame_count

  // The frame of a PDU: the time difference divided by Ps, one quotient bit per cycle
  typedef enum logic [2:0] {
    P_NONE_S,     //! no header since the last PDU
    P_DIV_S,      //! dividing
    P_FIT_S,      //! a counted PDU: is its place in the queue?
    P_OK_S,       //! the frame is known
    P_LATE_S,     //! every event is late
    P_EARLY_S,    //! every event is too early
    P_UNTIMED_S   //! no valid timestamp
  } pstate_t;
  pstate_t pst_r;

  //! the divider: {remainder, bits still to divide, quotient bits so far}
  logic [PW_C+QW_C-1:0] ld_r;
  logic [$clog2(QW_C+1)-1:0] step_r;  //! quotient bits still to come
  logic            tri_r;      //! ld_r is still to be multiplied by 3
  logic [FW_C-1:0] f0_r;       //! frame of the next beat's first sample, once pst_r was P_OK_S

  //! the timestamp less ev_ns_i, modulo 2^32 (IEEE 1722-2016 4.4.4.9), plus LATE_C * Ps. Negative: all is late
  wire        [31:0] db_w     = hdr_ts_ns_i - ev_ns_i + 32'(BIAS_L);
  wire               d_late_w = db_w[31];
  wire               d_far_w  = !db_w[31] && (64'(db_w) >= DEARLY_L);
  //! one step of the division
  wire [PW_C:0]      lt_w     = ld_r[PW_C+QW_C-1:QW_C-1];
  wire               dge_w    = (lt_w >= (PW_C+1)'(PS3_C));
  wire [PW_C-1:0]    lr_w     = dge_w ? PW_C'(lt_w - (PW_C+1)'(PS3_C)) : lt_w[PW_C-1:0];
  //! the quotient is rounded up
  wire               rnd_w    = (ld_r[PW_C+QW_C-1:QW_C] >= PW_C'(RND_C));

  // The write side: each sample goes to the row of its own frame
  wire s_ok_w = s_tvalid_i && (32'(s_tuser_i) < N_STREAMS_P);

  logic [3:0] chans_in_raw_w;
  always_comb begin : in_lookup
    chans_in_raw_w = 4'd0;
    for (int unsigned s = 0; s < N_STREAMS_P; s++)
      if (32'(s_tuser_i) == s) chans_in_raw_w = wire_chans_i[s*4 +: 4];
  end : in_lookup
  wire [3:0] c_in_w = (chans_in_raw_w == 4'd0) ? 4'd2 : chans_in_raw_w;

  logic [3:0] chpos_r;         //! channel of the beat's first sample
  logic       sof_r;           //! the next beat starts a PDU
  logic       pdu_ok_r;        //! the frame of this PDU is known
  logic       pdu_late_r, pdu_early_r, pdu_untimed_r, pdu_slip_r;

  //! the first byte on the wire is the top byte, the fourth is padding
  wire [23:0] smp0_w = {s_tdata_i[7:0],   s_tdata_i[15:8],  s_tdata_i[23:16]};
  wire [23:0] smp1_w = {s_tdata_i[39:32], s_tdata_i[47:40], s_tdata_i[55:48]};
  wire [3:0]  ch0_w  = sof_r ? 4'd0 : chpos_r;
  wire [3:0]  ch1_w  = chwrap(ch0_w, c_in_w);
  wire        cmpl0_w = (ch0_w == 4'(c_in_w - 4'd1));
  wire        cmpl1_w = (ch1_w == 4'(c_in_w - 4'd1));

  //! the frame must be known at the first beat
  wire        place_w = sof_r ? (pst_r == P_OK_S) : pdu_ok_r;
  //! the frame of each sample; the second starts a new frame after the last channel
  wire [FW_C-1:0] fr0_w = f0_r;
  wire [FW_C-1:0] fr1_w = fr0_w + FW_C'(cmpl0_w);
  //! late at R or before, too early ROWS_C or more after it
  wire [FW_C-1:0] dr0_w = fr0_w - r_r;
  wire [FW_C-1:0] dr1_w = fr1_w - r_r;
  wire        late0_w  = dr0_w[FW_C-1] || (dr0_w == '0);
  wire        late1_w  = dr1_w[FW_C-1] || (dr1_w == '0);
  wire        early0_w = !late0_w && (32'(dr0_w) >= ROWS_C);
  wire        early1_w = !late1_w && (32'(dr1_w) >= ROWS_C);
  //! After a too-early event the rest of the PDU is refused with it, before the frame number of a long PDU could
  //! wrap.
  wire        far_in_w = !sof_r && pdu_early_r;

  //! With the loopback, a media clock that misses two events flushes every stream: the frame numbers stand still
  //! with it, and the rows would grow old.
  wire input_clock_flush_w;
  wire [N_STREAMS_P-1:0] flush_w = flush_i | {N_STREAMS_P{input_clock_flush_w}};
  logic [N_STREAMS_P-1:0] flpend_r;
  logic                   fl_busy_r;
  logic [3:0]             fl_s_r;
  logic                   fl_in_w;  //! the stream of this beat is flushing
  always_comb begin : fl_lookup
    fl_in_w = 1'b0;
    for (int unsigned s = 0; s < N_STREAMS_P; s++)
      if (32'(s_tuser_i) == s) fl_in_w = flpend_r[s] || (fl_busy_r && (32'(fl_s_r) == s));
  end : fl_lookup

  //! the verdicts on the PDU so far, with this beat; a channel that is not kept does not count
  wire        sto0_w = place_w && (32'(ch0_w) < N_CH_P);
  wire        sto1_w = place_w && (32'(ch1_w) < N_CH_P);
  wire        b_late_w    = (sof_r ? (pst_r == P_LATE_S) : pdu_late_r) ||
                            (!far_in_w && ((sto0_w && late0_w) || (sto1_w && late1_w)));
  wire        b_early_w   = (sof_r ? (pst_r == P_EARLY_S) : pdu_early_r) ||
                            (sto0_w && early0_w) || (sto1_w && early1_w);
  wire        b_untimed_w = sof_r ? !((pst_r == P_OK_S) || (pst_r == P_LATE_S) || (pst_r == P_EARLY_S))
                                  : pdu_untimed_r;
  logic       b_slip_w;
  //! counted once, at the PDU's last beat
  wire        pdu_end_w   = s_ok_w && s_tlast_i;
  wire        c_late_w    = pdu_end_w && b_late_w;
  wire        c_early_w   = pdu_end_w && b_early_w;
  wire        c_untimed_w = pdu_end_w && b_untimed_w;
  wire        c_olap_w    = pdu_end_w && b_slip_w;

  wire        st0_w = s_ok_w && place_w && !fl_in_w && (32'(ch0_w) < N_CH_P)
                      && !late0_w && !early0_w && !far_in_w;
  wire        st1_w = s_ok_w && place_w && !fl_in_w && (32'(ch1_w) < N_CH_P)
                      && !late1_w && !early1_w && !far_in_w;
  //! the bank of each sample
  wire        b0_w  = ch0_w[0] ^ fr0_w[0];
  wire        b1_w  = ch1_w[0] ^ fr1_w[0];
  wire [AW_C-1:0] pa0_w = waddr(s_tuser_i, fr0_w[RW_C-1:0], {1'b0, ch0_w[3:1]});
  wire [AW_C-1:0] pa1_w = waddr(s_tuser_i, fr1_w[RW_C-1:0], {1'b0, ch1_w[3:1]});
  //! at most one of the two samples goes to each bank
  wire        pw0_w = (st0_w && !b0_w) || (st1_w && !b1_w);
  wire        pw1_w = (st0_w &&  b0_w) || (st1_w &&  b1_w);

  // The count of a PDU with hdr_count_i
  logic            count_r;    //! this PDU goes by the count
  logic [7:0]      hseq_r;     //! its sequence_num
  logic            no_time_r;  //! its timestamp gives no frame
  logic            stale_r;    //! the gap is too long for a loss
  logic            has_last_r; //! the stream has a last frame
  logic [FW_C-1:0] acc_r;      //! lost PDUs, then their frames, then the frame of the count
  (* ram_style = "distributed" *) logic [7:0] lseq_r [N_STREAMS_P]; //! sequence_num of the last PDU before lw_r + 1
  //! PDUs in frames, as shifts and adds: a multiply would take a DSP
  function automatic [FW_C-1:0] in_frames(input [FW_C-1:0] pdus);
    in_frames = '0;
    for (int unsigned b = 0; b < FW_C; b++) if (PDU_FR_C[b]) in_frames += pdus << b;
  endfunction : in_frames

  localparam int unsigned SI_W_C = (N_STREAMS_P > 1) ? $clog2(N_STREAMS_P) : 1;
  wire [SI_W_C-1:0] si_w     = SI_W_C'(s_tuser_i);
  wire [7:0]       lost_w    = hseq_r - lseq_r[si_w] - 8'd1;
  //! The place, counted from the latest media event. Near: one more event can come before the payload, and an
  //! interface would then read the first frame before it is written. Far: a whole PDU of class A does not fit.
  wire [FW_C-1:0]  fit_w    = f0_r - n_r;
  wire             near_w   = fit_w[FW_C-1] || (32'(fit_w) < KMAX_C + 2);
  wire             far_w    = !fit_w[FW_C-1] && (32'(fit_w) >= KMIN_C + ROWS_C - PDU_FR_C);
  wire             beyond_w = (pst_r == P_FIT_S) && has_last_r && !stale_r && far_w;

  // State per stream
  logic [FW_C-1:0] lw_r   [N_STREAMS_P];  //! the last frame of the stream's last PDU
  logic            lwv_r  [N_STREAMS_P];  //! lw_r and lseq_r are known
  logic            live_r [N_STREAMS_P];  //! interface 0's last read found a sample
  logic [6:0]      conv_ms_r   [N_STREAMS_P];  //! ms without a gap, at most 100
  logic            converged_r [N_STREAMS_P];
  logic [FW_C-1:0] lead_s_w    [N_STREAMS_P];  //! lw_r - R

  logic [FW_C-1:0] lw_in_w;
  logic            lwv_in_w;
  always_comb begin : lw_lookup
    lw_in_w  = '0;
    lwv_in_w = 1'b0;
    for (int unsigned s = 0; s < N_STREAMS_P; s++)
      if (32'(s_tuser_i) == s) begin
        lw_in_w  = lw_r[s];
        lwv_in_w = lwv_r[s];
      end
  end : lw_lookup
  //! the PDU does not start after the stream's last one: one slip, and the later sample stays
  wire        first_ev_w = st0_w && sof_r;
  wire [FW_C-1:0] olap_w = lw_in_w - fr0_w;
  wire        overlap_w  = first_ev_w && lwv_in_w && !olap_w[FW_C-1];
  assign b_slip_w = (!sof_r && pdu_slip_r) || overlap_w;
  //! the last frame of this beat
  wire [FW_C-1:0] fnew_w = st1_w ? fr1_w : fr0_w;
  wire        lw_set_w   = st0_w || st1_w;

  always_ff @(posedge clk_i) begin : last_seq
    if (lw_set_w || beyond_w) lseq_r[si_w] <= hseq_r;
  end : last_seq

  // The read side: at each media event every interface reads every stream, then the consumed rows are cleared
  typedef enum logic [1:0] {
    S_IDLE_S,
    S_READ_S,
    S_SCRUB_S
  } sstate_t;
  sstate_t sst_r;

  logic [FW_C-1:0] served_r;   //! the last media event that is done
  logic [FW_C-1:0] sn_r;       //! the media event being served
  logic [1:0]      if_r;  //! interface
  logic [3:0]      slot_r;  //! stream
  logic [3:0]      beat_r;  //! pair of lanes

  wire last_beat_w = (32'(beat_r) == PAIRS_C - 1);
  wire last_slot_w = (32'(slot_r) == N_STREAMS_P - 1);
  wire last_if_w   = (32'(if_r) == N_IF_P - 1);
  //! the frame that interface if_r reads
  logic [7:0] lead_rd_w;
  always_comb begin : lead_lookup
    lead_rd_w = 8'(if_lead(0));
    for (int unsigned i = 0; i < N_IF_P; i++) if (32'(if_r) == i) lead_rd_w = 8'(if_lead(i));
  end : lead_lookup
  wire [FW_C-1:0] rd_fr_w = sn_r + FW_C'(lead_rd_w);
  //! the frame that this media event consumes
  wire [FW_C-1:0] cons_w  = sn_r + FW_C'(KMIN_C);

  //! clearing writes both banks, so it waits for a cycle without received samples
  wire copy_active_w;
  wire        both_free_w = !pw0_w && !pw1_w;
  wire        scrub_go_w  = (sst_r == S_SCRUB_S && !copy_active_w) && both_free_w;

  // The flush clears a stream word by word, when the consumed rows do not need the write ports
  logic [$clog2(SPAN_C2)-1:0] fl_a_r;  //! the word
  wire  fl_go_w   = fl_busy_r && both_free_w && !(sst_r == S_SCRUB_S && !copy_active_w);
  wire  fl_last_w = (32'(fl_a_r) == SPAN_C2 - 1);
  wire  [AW_C-1:0] fl_addr_w = AW_C'(32'(fl_s_r) * SPAN_C2 + 32'(fl_a_r));

  //! clearing writes zero to both banks, a received sample goes to one
  wire        inval_w = scrub_go_w || fl_go_w;
  always_comb begin : write_ports
    we0_w = pw0_w || inval_w;
    we1_w = pw1_w || inval_w;
    wa0_w = b0_w ? pa1_w : pa0_w;
    wa1_w = b1_w ? pa1_w : pa0_w;
    wd0_w = inval_w ? '0 : {1'b1, b0_w ? smp1_w : smp0_w};
    wd1_w = inval_w ? '0 : {1'b1, b1_w ? smp1_w : smp0_w};
    if (scrub_go_w) begin
      wa0_w = waddr(slot_r, cons_w[RW_C-1:0], beat_r);
      wa1_w = waddr(slot_r, cons_w[RW_C-1:0], beat_r);
    end else if (fl_go_w) begin
      wa0_w = fl_addr_w;
      wa1_w = fl_addr_w;
    end
  end : write_ports

  //! the read address
  wire rd_go_w = (sst_r == S_READ_S);
  wire [3:0] copy_stream_w;
  wire [2:0] copy_channel_w;
  wire copy_done_w;
  assign ra_w = copy_active_w
      ? waddr(copy_stream_w, cons_w[RW_C-1:0], {2'b00, copy_channel_w[2:1]})
      : waddr(slot_r, rd_fr_w[RW_C-1:0], beat_r);

  //! the beat being read, one cycle after its address
  logic       rv_r;            //! the RAMs' outputs hold a beat
  logic [1:0] rif_r;
  logic [3:0] rs_r;
  logic       rlast_r, rlastif_r;
  logic       rodd_r;          //! odd row: the even lane comes from bank 1
  logic       rany_r;          //! an earlier beat of this audio event had a sample

  wire  [24:0] even_w = rodd_r ? rd1_r : rd0_r;
  wire  [24:0] odd_w  = rodd_r ? rd0_r : rd1_r;
  //! the audio event has a sample
  wire         any_w  = rany_r || rd0_r[24] || rd1_r[24];

  assign m_tdata_o[63:0] = {8'h00, odd_w[7:0],  odd_w[15:8],  odd_w[23:16],
                      8'h00, even_w[7:0], even_w[15:8], even_w[23:16]};
  assign m_tlast_o = rlast_r;
  assign m_tuser_o = rs_r;
  always_comb begin : tvalid_fan
    for (int unsigned i = 0; i < N_IF_P; i++) m_tvalid_o[i] = rv_r && (32'(rif_r) == i);
  end : tvalid_fan

  always_comb begin : fl_rd_lookup
    fl_rd_w = 1'b0;
    for (int unsigned s = 0; s < N_STREAMS_P; s++)
      if (32'(copy_active_w ? copy_stream_w : slot_r) == s) fl_rd_w = flpend_r[s] || (fl_busy_r && (32'(fl_s_r) == s));
  end : fl_rd_lookup

  always_ff @(posedge clk_i) begin : schedule
    if (!rst_n) begin
      sst_r    <= S_IDLE_S;
      served_r <= '0;
      sn_r     <= '0;
      r_r      <= FW_C'(KMIN_C);
      if_r     <= '0;
      slot_r   <= '0;
      beat_r   <= '0;
      rv_r     <= 1'b0;
      rif_r    <= '0;
      rs_r     <= '0;
      rlast_r  <= 1'b0;
      rlastif_r <= 1'b0;
      rodd_r   <= 1'b0;
      rany_r   <= 1'b0;
      render_tick_p_o <= '0;
    end else begin
      rv_r      <= rd_go_w;
      rif_r     <= if_r;
      rs_r      <= slot_r;
      rlast_r   <= rd_go_w && last_beat_w;
      rlastif_r <= rd_go_w && last_beat_w && last_slot_w;
      rodd_r    <= rd_fr_w[0];
      if (rv_r) rany_r <= rlast_r ? 1'b0 : any_w;
      //! one cycle after the last beat, so that the crossbar has taken it
      render_tick_p_o <= '0;
      for (int unsigned i = 0; i < N_IF_P; i++)
        if (rv_r && rlastif_r && (32'(rif_r) == i)) render_tick_p_o[i] <= 1'b1;

      case (sst_r)
        S_IDLE_S: begin
          //! no media event is left out, so every consumed row is cleared
          if (served_r != n_r) begin
            sst_r  <= S_READ_S;
            sn_r   <= served_r + 1'b1;
            if_r   <= '0;
            slot_r <= '0;
            beat_r <= '0;
          end
        end
        S_READ_S: begin
          if (last_beat_w) begin
            beat_r <= '0;
            if (last_slot_w) begin
              slot_r <= '0;
              if (last_if_w) begin
                //! every interface has read: the frame is consumed
                sst_r <= S_SCRUB_S;
                r_r   <= cons_w;
              end else begin
                if_r <= if_r + 1'b1;
              end
            end else begin
              slot_r <= slot_r + 1'b1;
            end
          end else begin
            beat_r <= beat_r + 1'b1;
          end
        end
        S_SCRUB_S: begin
          if (scrub_go_w) begin
            if (last_beat_w) begin
              beat_r <= '0;
              if (last_slot_w) begin
                slot_r   <= '0;
                sst_r    <= S_IDLE_S;
                served_r <= sn_r;
              end else begin
                slot_r <= slot_r + 1'b1;
              end
            end else begin
              beat_r <= beat_r + 1'b1;
            end
          end
        end
        default: sst_r <= S_IDLE_S;
      endcase
    end
  end : schedule

  //! A page holds the mapped samples of one frame. A page that the capture side has claimed stays readable for the
  //! whole of its walk, also across the next media event: with eight pages and K_min up to 2, no copy reaches it.
  //! Only the page's entry is cleared, the RAM has no reset.
  if (INPUT_LOOPBACK_P != 0 && KMIN_C > 2) begin : g_input_loop_lead_refused
    $error("input loopback eight-page retention requires KMIN_C <= 2");
  end
  //! The loopback uses bits of the two data buses above bit 63, so without it the ports do not change. In
  //! s_tdata_i: {map, invalidate, claim, read, address, capture time}.
  if (INPUT_LOOPBACK_P != 0) begin : g_input_loopback
    wire [INPUT_KEYS_P*8-1:0] input_map_i = s_tdata_i[105 +: INPUT_KEYS_P*8];
    wire input_invalidate_i = s_tdata_i[104];
    wire input_capture_i = s_tdata_i[103];
    wire input_read_i = s_tdata_i[102];
    wire [5:0] input_addr_i = s_tdata_i[101:96];
    wire [31:0] input_capture_ns_i = s_tdata_i[95:64];
    wire [23:0] input_sample_o;
    assign m_tdata_o[87:64] = input_sample_o;
    localparam int SAMPLE_PAGES_C = 8;
    localparam int META_PAGES_C = 4;
    localparam int META_W_C = $clog2(META_PAGES_C);
    localparam int IDLE_CYC_C = 2 * (CLK_FREQ_HZ_P / FS_HZ_P);
    localparam int IDLE_W_C = $clog2(IDLE_CYC_C + 1);
    (* ram_style = "block" *) logic [23:0] samples_r [0:SAMPLE_PAGES_C*64-1];
    //! Four entries are enough for the frames not yet claimed; a claim keeps the page number in active_page_r.
    logic [META_PAGES_C-1:0] page_valid_r;
    logic [FW_C-1:0] page_frame_r [META_PAGES_C];
    logic [31:0] page_capture_ns_r [META_PAGES_C];
    logic [IDLE_W_C-1:0] idle_cyc_r;
    logic [6:0] cursor_r;
    logic return_r, return_bank_r, return_valid_r, bad_r;
    logic [5:0] return_addr_r;
    logic [23:0] read_data_r;
    logic read_valid_r;
    logic [META_W_C-1:0] read_page_w;
    logic [2:0] active_page_r;
    logic active_valid_r;
    localparam int STAMP_CYCLE_NS_C = (1_000_000_000 + CLK_FREQ_HZ_P - 1) / CLK_FREQ_HZ_P;
    localparam int STAMP_RATE_NS_C = int'(((64'(KMIN_C) + 1) * PS3_L + 2999) / 3000);
    localparam int STAMP_TOL_NS_C = 4 * STAMP_CYCLE_NS_C + STAMP_RATE_NS_C + 1;
    logic read_valid_w;
    wire [7:0] entry_w = input_map_i[(INPUT_FIRST_P + 32'(cursor_r[5:0]))*8 +: 8];
    logic copy_active_r;
    wire copy_w = copy_active_r;
    assign copy_active_w = copy_active_r;
    wire copy_issue_w = copy_w && (32'(cursor_r) < INPUT_CH_P);
    wire start_w = (sst_r == S_READ_S) && last_beat_w && last_slot_w && last_if_w;
    wire invalidate_w = input_invalidate_i || (|flush_i)
                         || (32'(idle_cyc_r) == IDLE_CYC_C);
    wire [FW_C-1:0] age_w = n_now_w - cons_w;
    wire [31:0] target_ns_w = ev_ns_i + 32'((64'(KMIN_C + 1) * PS3_L) / 3);
    wire [24:0] returned_w = return_bank_r ? rd1_r : rd0_r;
    assign input_clock_flush_w = (32'(idle_cyc_r) == IDLE_CYC_C);
    assign copy_stream_w = {1'b0, entry_w[5:3]};
    assign copy_channel_w = entry_w[2:0];
    assign copy_done_w = copy_w && (32'(cursor_r) == INPUT_CH_P);
    assign input_sample_o = (read_valid_r && !invalidate_w) ? read_data_r : 24'd0;

    function automatic logic stamp_matches(input logic [31:0] capture_ns,
                                            input logic [31:0] page_ns);
      logic signed [31:0] delta;
      begin
        delta = $signed(capture_ns - page_ns);
        stamp_matches = (delta >= -STAMP_TOL_NS_C) && (delta <= STAMP_TOL_NS_C);
      end
    endfunction

    //! The page is found by the time of the capture, not by a tick, whose phase is another. The tolerance is four
    //! clock cycles for the synchronizer and the rounding of the times, 1000 ppm over K_min + 1 periods, and 1 ns.
    //! It is below half a period, so at most one page fits.
    always_comb begin : select_page
      read_page_w = '0;
      read_valid_w = 1'b0;
      for (int p = 0; p < META_PAGES_C; p++) begin
        if (page_valid_r[p] && stamp_matches(input_capture_ns_i, page_capture_ns_r[p])) begin
          read_page_w = META_W_C'(p);
          read_valid_w = 1'b1;
        end
      end
    end : select_page

    always_ff @(posedge clk_i) begin : input_ram_write
      if (return_r)
        samples_r[{cons_w[2:0], return_addr_r}] <=
            (return_valid_r && returned_w[24]) ? returned_w[23:0] : 24'd0;
    end : input_ram_write
    always_ff @(posedge clk_i) begin : input_ram_read
      if (input_read_i) read_data_r <= samples_r[{active_page_r, input_addr_i}];
    end : input_ram_read

    always_ff @(posedge clk_i) begin : input_metadata
      if (!rst_n) begin
        page_valid_r <= '0;
        for (int p = 0; p < META_PAGES_C; p++) begin
          page_frame_r[p] <= '0;
          page_capture_ns_r[p] <= '0;
        end
        copy_active_r <= 1'b0;
        cursor_r <= '0;
        return_r <= 1'b0;
        return_bank_r <= 1'b0;
        return_valid_r <= 1'b0;
        return_addr_r <= '0;
        bad_r <= 1'b1;
        idle_cyc_r <= '0;
        read_valid_r <= 1'b0;
        active_page_r <= '0;
        active_valid_r <= 1'b0;
      end else begin
        if (ev_p_i) idle_cyc_r <= '0;
        else if (32'(idle_cyc_r) < IDLE_CYC_C) idle_cyc_r <= idle_cyc_r + 1'b1;
        read_valid_r <= input_read_i && active_valid_r && !invalidate_w
                         && (32'(input_addr_i) < INPUT_CH_P);
        return_r <= copy_issue_w;
        if (copy_issue_w) begin
          cursor_r <= cursor_r + 1'b1;
          return_addr_r <= cursor_r[5:0];
          return_bank_r <= copy_channel_w[0] ^ cons_w[0];
          return_valid_r <= entry_w[7] && !entry_w[6]
                            && (32'(copy_stream_w) < N_STREAMS_P)
                            && (32'(copy_channel_w) < N_CH_P);
        end
        //! too old; the entry is needed for a later frame
        for (int p = 0; p < META_PAGES_C; p++) begin
          if (ev_p_i && ((n_now_w - page_frame_r[p]) == FW_C'(2)))
            page_valid_r[p] <= 1'b0;
        end
        if (input_capture_i) begin
          active_page_r <= page_frame_r[read_page_w][2:0];
          active_valid_r <= read_valid_w && !invalidate_w;
          if (read_valid_w) page_valid_r[read_page_w] <= 1'b0;
        end
        if (copy_done_w) copy_active_r <= 1'b0;
        if (start_w) begin
          copy_active_r <= 1'b1;
          cursor_r <= '0;
          bad_r <= invalidate_w || (sn_r != n_r);
          page_valid_r[cons_w[META_W_C-1:0]] <= 1'b0;
          page_frame_r[cons_w[META_W_C-1:0]] <= cons_w;
          page_capture_ns_r[cons_w[META_W_C-1:0]] <= target_ns_w;
        end
        if (copy_done_w && !bad_r && !invalidate_w
            && (age_w[FW_C-1] || age_w == '0))
          page_valid_r[cons_w[META_W_C-1:0]] <= 1'b1;
        if (invalidate_w) begin
          page_valid_r <= '0;
          bad_r <= 1'b1;
          active_valid_r <= 1'b0;
          read_valid_r <= 1'b0;
        end
      end
    end : input_metadata
  end else begin : g_no_input_loopback
    assign input_clock_flush_w = 1'b0;
    assign copy_stream_w = '0;
    assign copy_channel_w = '0;
    assign copy_done_w = 1'b0;
    assign copy_active_w = 1'b0;
  end

  // From the header to the frame, and on from beat to beat
  always_ff @(posedge clk_i) begin : pdu_frame
    if (!rst_n) begin
      pst_r  <= P_NONE_S;
      ld_r   <= '0;
      step_r <= '0;
      tri_r  <= 1'b0;
      f0_r   <= '0;
      count_r    <= 1'b0;
      hseq_r     <= '0;
      no_time_r  <= 1'b0;
      stale_r    <= 1'b0;
      has_last_r <= 1'b0;
      acc_r      <= '0;
    end else begin
      if (pst_r == P_DIV_S) begin
        if (tri_r) begin
          //! now in 1/3 ns
          ld_r  <= (PW_C+QW_C)'({ld_r, 1'b0} + ld_r);
          tri_r <= 1'b0;
          acc_r <= FW_C'(lost_w);
        end else if (step_r != '0) begin
          ld_r   <= {lr_w, ld_r[QW_C-2:0], dge_w};
          step_r <= step_r - 1'b1;
          if (32'(step_r) == QW_C) begin
            stale_r <= (32'(acc_r) > LOST_MAX_C);
            acc_r   <= in_frames(acc_r);
          end
          if (32'(step_r) == QW_C - 1) acc_r <= acc_r + lw_in_w + 1'b1;
        end else begin
          //! event n, less LATE_C, plus the rounded quotient
          pst_r      <= count_r ? P_FIT_S : P_OK_S;
          has_last_r <= lwv_in_w;
          f0_r       <= (count_r && lwv_in_w) ? acc_r : f0_r + FW_C'(ld_r[QW_C-1:0]) + FW_C'(rnd_w);
        end
      end
      if (pst_r == P_FIT_S) begin
        pst_r <= (has_last_r && stale_r) ? P_UNTIMED_S : beyond_w ? P_EARLY_S : P_OK_S;
        if (near_w || (!has_last_r && (far_w || no_time_r))) f0_r <= r_r + FW_C'(NORMAL_C);
      end
      //! a header counts for one PDU
      if (s_ok_w && sof_r) pst_r <= P_NONE_S;
      if (s_ok_w) f0_r <= fr1_w + FW_C'(cmpl1_w);
      if (hdr_p_i) begin
        step_r <= ($clog2(QW_C+1))'(QW_C);
        tri_r  <= 1'b1;
        f0_r   <= n_now_w - FW_C'(LATE_C);
        ld_r   <= (PW_C+QW_C)'(db_w);
        count_r   <= hdr_count_i;
        hseq_r    <= hdr_seq_i;
        no_time_r <= !hdr_tv_i || d_late_w || d_far_w;
        pst_r  <= hdr_count_i ? P_DIV_S
                : !hdr_tv_i ? P_UNTIMED_S
                : d_late_w  ? P_LATE_S
                : d_far_w   ? P_EARLY_S
                :             P_DIV_S;
      end
    end
  end : pdu_frame

  always_ff @(posedge clk_i) begin : walker
    if (!rst_n) begin
      chpos_r       <= 4'd0;
      sof_r         <= 1'b1;
      pdu_ok_r      <= 1'b0;
      pdu_late_r    <= 1'b0;
      pdu_early_r   <= 1'b0;
      pdu_untimed_r <= 1'b0;
      pdu_slip_r    <= 1'b0;
    end else if (s_ok_w) begin
      chpos_r <= chwrap(ch1_w, c_in_w);
      sof_r   <= s_tlast_i;
      if (sof_r) pdu_ok_r <= (pst_r == P_OK_S);
      pdu_late_r    <= b_late_w;
      pdu_early_r   <= b_early_w;
      pdu_untimed_r <= b_untimed_w;
      pdu_slip_r    <= b_slip_w;
    end
  end : walker

  //! the lowest stream that waits for its flush
  logic [3:0] fl_low_w;
  always_comb begin : fl_low
    fl_low_w = 4'd0;
    for (int s = N_STREAMS_P - 1; s >= 0; s--) if (flpend_r[s]) fl_low_w = 4'(s);
  end : fl_low

  logic [$clog2(MS_DIV_C)-1:0] ms_div_r;
  wire  ms_p_w = (32'(ms_div_r) == MS_DIV_C - 1);
  //! interface 0 has read an audio event
  wire  rd0_end_w = rv_r && rlast_r && (rif_r == 2'd0);
  logic gap_w;

  always_ff @(posedge clk_i) begin : stream_state
    if (!rst_n) begin
      for (int unsigned s = 0; s < N_STREAMS_P; s++) begin
        lw_r[s]        <= '0;
        lwv_r[s]       <= 1'b0;
        live_r[s]      <= 1'b0;
        conv_ms_r[s]   <= 7'd0;
        converged_r[s] <= 1'b0;
      end
      //! the RAMs have no reset, so a reset flushes every stream
      flpend_r  <= '1;
      fl_busy_r <= 1'b0;
      fl_s_r    <= '0;
      fl_a_r    <= '0;
      pop_p_o   <= '0;
    end else begin
      pop_p_o <= '0;
      for (int unsigned s = 0; s < N_STREAMS_P; s++) begin : per_stream
        //! R is more than 2 * ROWS_C past the last frame
        if (lead_s_w[s][FW_C-1] && !(&lead_s_w[s][FW_C-2:RW_C+1])) lwv_r[s] <= 1'b0;
        if (lw_set_w && (32'(s_tuser_i) == s)) begin
          lw_r[s]  <= fnew_w;
          lwv_r[s] <= 1'b1;
        end
        if (rd0_end_w && (32'(rs_r) == s)) begin
          live_r[s] <= any_w;
          if (any_w) pop_p_o[s] <= 1'b1;
          if (!any_w) begin
            conv_ms_r[s]   <= 7'd0;
            converged_r[s] <= 1'b0;
          end
        end
        if (ms_p_w && live_r[s]) begin
          if (32'(conv_ms_r[s]) != CONV_DWELL_C) conv_ms_r[s] <= conv_ms_r[s] + 7'd1;
          else                                    converged_r[s] <= 1'b1;
        end
        if (flush_w[s]) begin
          flpend_r[s]    <= 1'b1;
          lwv_r[s]       <= 1'b0;
          live_r[s]      <= 1'b0;
          conv_ms_r[s]   <= 7'd0;
          converged_r[s] <= 1'b0;
        end
      end : per_stream

      //! One stream at a time. A flush that comes during the stream's own walk makes it walk again afterwards.
      if (!fl_busy_r) begin
        if (|flpend_r) begin
          fl_busy_r <= 1'b1;
          fl_s_r    <= fl_low_w;
          fl_a_r    <= '0;
          for (int unsigned s = 0; s < N_STREAMS_P; s++)
            if ((32'(fl_low_w) == s) && !flush_w[s]) flpend_r[s] <= 1'b0;
        end
      end else if (fl_go_w) begin
        fl_a_r <= fl_a_r + 1'b1;
        if (fl_last_w) fl_busy_r <= 1'b0;
      end
    end
  end : stream_state

  //! a playing stream has no sample for this frame: one slip
  always_comb begin : gap_detect
    gap_w = 1'b0;
    for (int unsigned s = 0; s < N_STREAMS_P; s++)
      if (rd0_end_w && !any_w && (32'(rs_r) == s) && live_r[s]) gap_w = 1'b1;
  end : gap_detect

  always_ff @(posedge clk_i) begin : counters
    if (!rst_n) begin
      ms_div_r  <= '0;
      late_o    <= 16'd0;
      early_o   <= 16'd0;
      refused_o <= 16'd0;
      untimed_o <= 16'd0;
      slips_o   <= 16'd0;
    end else begin
      ms_div_r <= ms_p_w ? '0 : ms_div_r + 1'b1;
      if (c_late_w    && !(&late_o))    late_o    <= late_o + 16'd1;
      if (c_early_w   && !(&early_o))   early_o   <= early_o + 16'd1;
      //! once, also when a long PDU has both
      if ((c_late_w || c_early_w) && !(&refused_o)) refused_o <= refused_o + 16'd1;
      if (c_untimed_w && !(&untimed_o)) untimed_o <= untimed_o + 16'd1;
      //! both kinds of slip can come in one cycle
      if ((gap_w || c_olap_w) && (slips_o < 16'hFFFE))
        slips_o <= slips_o + 16'(gap_w) + 16'(c_olap_w);
      else if (gap_w || c_olap_w)
        slips_o <= 16'hFFFF;
    end
  end : counters

  //! not used: the padding bytes, and the frame number's bits above the row
  wire _unused_ok = &{1'b0, s_tdata_i[63:56], s_tdata_i[31:24], rd_fr_w[FW_C-1:RW_C],
                      even_w[24], odd_w[24], 1'b0};

  always_comb begin : taps
    for (int unsigned s = 0; s < N_STREAMS_P; s++) begin
      lead_s_w[s]              = lw_r[s] - r_r;
      lead_o[s*8 +: 8]         = (!lwv_r[s] || lead_s_w[s][FW_C-1]) ? 8'd0
                               : (32'(lead_s_w[s]) > 255) ? 8'd255 : 8'(lead_s_w[s]);
      idle_o[s]                = !live_r[s];
      converged_o[s]           = converged_r[s];
      m_wire_chans_o[s*4 +: 4] = 4'(2 * PAIRS_C);
    end
  end : taps

endmodule

`default_nettype wire
