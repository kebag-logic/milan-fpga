/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 *
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

//---------------------------------------------------------------------------//
/*
------------------------------------------------------------------------------
  File        : KL_crf_tx.sv
  Description : Milan CRF Media Clock Output engine (talker half).

                Emits the Avnu Pro Audio CRF Media Clock Stream (Milan v1.2
                7.3.1 / IEEE 1722-2016 Clause 10): subtype 4, type
                CRF_AUDIO_SAMPLE (1), pull 0, base_frequency 48000,
                crf_data_length 8 (one 64-bit timestamp per PDU),
                timestamp_interval 96 => one PDU per 96 media-clock events
                = 500 PDUs/s.

                The timestamp grid is the REAL media clock, PHASED: the
                clock domain's own media event (KL_media_domain_event, #632)
                marks each frame of the domain's grid with the instant it
                started at the media interface, and every 96th one is a CRF
                timing point stamped with that instant. The stream therefore
                carries the actual audio-MMCM rate as seen by the PHC - a
                listener's KL_crf_rx measures the true media-clock/gPTP
                ratio, not a synthetic 2 ms accumulator - AND the grid's
                phase. This replaced a free /512 /96 divider of clk_audio_i
                whose phase against the frame grid was whatever reset left
                (#764 measured the DUT's AAF stream 0.46 Ps away from this
                output): the AAF talkers stamp the same events, so both
                outputs of the one clock domain stamp one grid's instants
                (IEEE 1722-2016 4.3.5), each plus its own offset (this one
                in whole periods, an AAF talker's as set, #632), and the
                servo's phase term holds them on the followed stream's
                timing points (10.8).

                Milan applies the stream PRESENTATION TIME OFFSET to CRF
                timestamps exactly as it does to media streams (USER
                2026-07-20; Milan 7.3.2 profiles [AVTP Clause 10]): each
                emitted timestamp = event gPTP time + the Max Transit Time
                offset, so the listener steers its 48 kHz recovery clock
                against future-dated targets in the same ts_delta regime as
                AAF (with TC_P, Equation 14's TC as well, #773). transit_ns_i
                is the SAME offset source as the AAF framer
                (SET_STREAM_INFO MSRP_ACC_LAT / MTT 0x4C-0x4D; reset 2 ms) -
                but unlike AAF it is not stamped raw: 10.7 Equation 14 rounds
                it UP to a whole number of media clock periods first (see the
                Equation 14 block below).

                An event that lands while the previous frame still waits on
                the AXIS master is skipped whole: the NEXT emitted PDU still
                carries a real event time, so the receiver's rate window
                (ts-field derived) stays truthful; only the PDU cadence
                stretches. sequence_num increments per EMITTED PDU (no rx
                seq_err on a skip).

                THE mr BIT (IEEE 1722-2016 10.4.3). mr is a LEVEL a CRF
                Talker toggles when the source of the media clock providing
                the samples changes, and it "shall remain in its new state
                for a minimum of eight (8) CRF AVTPDUs for a given continuous
                stream". Neither the toggle policy nor the hold lives here:
                one engine (KL_media_clock_restart) owns the whole 4.4.4.3 /
                10.4.3 family for every Stream Output this device has, CRF
                included, because every restart of the media clock must
                reach every stream while the hold, and whether a restart is
                still pending, is per stream (#387). This module's contract
                is only the two halves that are wire facts: mr_i is stamped
                into the alternative header, latched at launch so a level change
                cannot splice a frame, and mr_last_o reports the level the
                last COMPLETED PDU carried, which is the only thing the
                eight-PDU hold may count (2026-08-08, gh #62 H2b).

                SR CLASS A TAGGING (vlan_en_i, 2026-07-28). The frame has
                TWO shapes, both exactly 60 octets before the FCS (the
                802.3 minimum, 64 on the wire) and both 8 AXIS beats - the
                tag replaces pad, it does not resize the frame:

                  vlan_en_i = 0  DA SA | 22F0 | CRF AVTPDU(28) | pad(18)
                  vlan_en_i = 1  DA SA | 8100 TCI | 22F0 | AVTPDU(28) | pad(14)

                The tagged shape is the 802.1Q C-TAG: TPID 0x8100 then the
                TCI {PCP[15:13], DEI[12], VID[11:0]}, with PCP = the SR
                class A priority (3) and VID = the SR VID that the MSRP
                Talker Advertise for this same stream declares in its
                DataFrameParameters - one wire feeds both, so the
                declaration and the frame can never disagree.

                *** vlan_en_i IS NOT A FREE SWITCH - AND THE OLD REASON
                GIVEN HERE WAS WRONG. *** This header used to say "an
                SR-tagged unregistered stream is pruned to zero ports by an
                AVB bridge". The bench measured the opposite and the repo
                already records it (docs/limitations/TROUBLESHOOTING.md,
                "Related bench fact worth knowing before blaming the
                board"): "An unregistered VLAN-2 stream DMAC is FLOODED by
                the bridge - a stream nobody registered still reaches every
                port at full rate, while a REGISTERED but listener-less
                stream is pruned." That is 802.1Q behaving as specified:
                pruning is what an MSRP registration BUYS (35.1.2 - a
                declared stream is forwarded only toward registered
                Listeners); with no registration the DMAC is just ordinary
                multicast and floods.

                So the real hazard of tagging alone is not disappearance,
                it is that the stream is moved INTO the reserved SR VLAN
                while still holding no reservation - unshaped, unaccounted,
                and now competing with real class A traffic - and it still
                floods, just to the SR VLAN's member ports. The reservation
                is what stops the flood; the tag is what makes the
                reservation apply to these frames. NEITHER HALF WORKS
                ALONE, so vlan_en_i must be derived FROM the declaration.
                milan_datapath ties it to the CRF stream's provisioned
                lwSRP talker row (crft_class_a_w), which makes the
                tagged-but-undeclared state unreachable rather than merely
                discouraged; the untagged shape stays the reset behaviour.

                vlan_en_i is LATCHED at frame launch beside ts_r/tu_r/mr_r: a
                mid-frame layout change would emit a spliced frame.

  Spec refs   : Milan v1.2 7.3.1; IEEE 1722-2016 Clause 10 (10.4.3 mr,
                10.4.5 tu, 10.7 Equation 14 + PICS Table F.16 CRF-3/5/19,
                10.8 Equation 15), 4.3.5;
                IEEE 802.1Q C-TAG format + PCP encoding; SR class A
                priority (default PCP 3)
  Company     : Kebag Logic
  Project     : Milan AVB endstation
------------------------------------------------------------------------------
*/
//---------------------------------------------------------------------------//

`default_nettype none

module KL_crf_tx #(
  //! 1: this module rounds transit_ns_i up to whole media clock periods. 0: the caller has done it, as
  //! milan_datapath does with KL_mtt_round, and the divider is not built
  parameter bit ROUND_MTT_P = 1'b1,
  //! 1: the timestamp includes T_C, in whole periods so that it stays on the grid (#773).
  //! GET_STREAM_INFO reports the offset without it
  parameter bit          TC_P     = 1'b0,
  parameter int unsigned CLK_HZ_P = 50_000_000,  //! clk_i in Hz, for T_C
  parameter int unsigned EV_LATE_NS_P  = 0       //! ns from an event's time to its pulse here, for T_C
)(
  input  wire         clk_i,             //! the only clock
  input  wire         rst_n,             //! asynchronous reset, active low
  input  wire         ev_p_i,            //! one-cycle pulse: a media event, one per audio frame
  input  wire [63:0]  ev_ns_i,           //! its time in gPTP ns, when the frame started at the audio pins

  //! --- what to send; hold the three addresses while enable_i is high ----------
  input  wire         enable_i,          //! a PDU that has started still ends when this falls
  input  wire [63:0]  sid_i,             //! stream_id
  input  wire [47:0]  dest_mac_i,        //! destination address
  input  wire [47:0]  station_mac_i,     //! source address; [47:40] goes first
  //! the Max Transit Time in ns, or with ROUND_MTT_P = 0 its rounded value. It may change at any time
  input  wire [31:0]  transit_ns_i,
  //! bit 32 of the rounded value: rounding up can pass 2^32 - 1 ns (#632). Not used with ROUND_MTT_P = 1
  input  wire         transit_c_i = 1'b0,
  input  wire         ts_uncertain_i,    //! tu: the gPTP time is uncertain (IEEE 1722-2016 10.4.5)

  //! --- media clock restart (IEEE 1722-2016 10.4.3) ----------------------------
  //! the level of mr to send. KL_media_clock_restart decides when it toggles and keeps it for 8 PDUs
  input  wire         mr_i,
  output logic        tu_last_o,         //! tu of the last PDU sent, for the diagnostic counters
  //! mr of the last PDU sent. The 8 PDUs are counted with it, because a PDU on its way when mr_i toggles
  //! still has the old level
  output logic        mr_last_o,

  //! --- VLAN tag -----------------------------------------------------------------
  //! 1: send the tag. Set it only while the stream's Talker Advertise is declared, see the page
  input  wire         vlan_en_i,
  input  wire [2:0]   vlan_pcp_i,        //! priority; 3 for Class A (Milan v1.2 4.2.7.2.1)
  input  wire [11:0]  vlan_vid_i,        //! VLAN, the one that the Talker Advertise names

  //! --- the frames, 64-bit AXI stream --------------------------------------------
  output logic [63:0] m_axis_tdata,      //! first octet in [7:0]
  output logic [7:0]  m_axis_tkeep,      //! one bit per octet; the last beat has 4
  output logic        m_axis_tvalid,     //! high from the first beat to the last
  output logic        m_axis_tlast,      //! the last beat
  input  wire         m_axis_tready,     //! the receiver takes the beat

  output logic [31:0] tx_count_o,        //! PDUs sent
  //! MaxFrameSize of this stream's TSpec: the PDU plus one (Milan v1.2 4.3.3.2, Table 4.4). The caller
  //! declares it, so the reservation follows the frame built here (#774)
  output logic [15:0] tspec_max_frame_o
);

  //! the profile of Milan v1.2 7.3.1; KL_crf_rx has the same
  localparam [28:0] CRF_BASEHZ_C = 29'd48000;
  //! octets: one timestamp per PDU
  localparam [15:0] CRF_DLEN_C   = 16'd8;
  localparam [15:0] CRF_IVAL_C   = 16'd96;  //! samples from one timestamp to the next

  //! Octets of the header before crf_data. The size cast in the next line stays: a test of the frame size reads
  //! the expression (#774).
  localparam int CRF_HDR_C   = 20;
  localparam int CRF_PDU_C   = CRF_HDR_C + 32'(CRF_DLEN_C);    //! the PDU, 28 octets
  localparam int ETH_HDR_C   = 14;                      //! addresses and EtherType
  localparam int VTAG_C      = 4;                        //! the VLAN tag (IEEE 802.1Q 9.5)
  //! 60 octets, the least that Ethernet allows, for both shapes
  localparam int FRAME_BYTES = ETH_HDR_C + CRF_PDU_C + 18;     //! 60
  localparam int NUM_BEATS   = (FRAME_BYTES + 7) / 8;   //! 8
  localparam int LAST_KEEP   = FRAME_BYTES - (NUM_BEATS-1)*8;  //! 4
  //! The PDU and one octet (Milan v1.2 Table 4.4). The padding is not in it: the rule for the bandwidth adds it.
  assign tspec_max_frame_o = 16'(CRF_PDU_C + 1);

  // The transit time in whole media clock periods P (IEEE 1722-2016 10.7, Equation 14):
  //   periods   = ceil(transit / P)     offset in ns = ceil(periods * P)
  // P is 62500/3 ns at 48 kHz, so both steps use the exact fraction and round up.
  localparam int unsigned NS_PER_S_C = 1_000_000_000;
  //! P = MCLK_NUM_C / MCLK_DEN_C ns; the divisor must fit both numbers, or P is wrong
  localparam int unsigned MCLK_RED_C = 16_000;
  localparam int unsigned MCLK_NUM_C = NS_PER_S_C / MCLK_RED_C;            //! 62500
  localparam int unsigned MCLK_DEN_C = 32'(CRF_BASEHZ_C) / MCLK_RED_C;     //! 3

  if ((NS_PER_S_C % MCLK_RED_C) != 0 || (32'(CRF_BASEHZ_C) % MCLK_RED_C) != 0)
    begin : g_mclk_rational
      $error("KL_crf_tx: MCLK_RED_C=%0d does not divide BOTH 1e9 and base_frequency=%0d exactly, so MCLK_NUM_C/MCLK_DEN_C would not be the 10.7 media clock period.",
             MCLK_RED_C, CRF_BASEHZ_C);
    end : g_mclk_rational

  //! T_C: the fewest whole periods that cover the way from the event to the last beat. Here that is NUM_BEATS + 1
  //! cycles, and EV_LATE_NS_P comes on top. At 48 kHz two periods are 41667 ns.
  localparam int unsigned PIPE_CYC_C = NUM_BEATS + 1;
  localparam longint unsigned LATE_NS_C = 64'(EV_LATE_NS_P)
      + (64'(PIPE_CYC_C) * 64'(NS_PER_S_C) + 64'(CLK_HZ_P) - 64'd1) / 64'(CLK_HZ_P);
  localparam longint unsigned TC_PER_C = !TC_P ? 64'd0
      : (LATE_NS_C * 64'(MCLK_DEN_C) + 64'(MCLK_NUM_C) - 64'd1) / 64'(MCLK_NUM_C);
  localparam longint unsigned TC_NS_C  = (TC_PER_C * 64'(MCLK_NUM_C) + 64'(MCLK_DEN_C) - 64'd1)
                                         / 64'(MCLK_DEN_C);
  if (TC_P && CLK_HZ_P == 0) begin : g_tc_clock
    $error("KL_crf_tx: TC_P needs clk_i's CLK_HZ_P.");
  end : g_tc_clock

  //! widths for the largest transit time in both steps
  localparam longint unsigned TT_MAX_C   = 64'hFFFF_FFFF;
  localparam longint unsigned NUM1_MAX_C = TT_MAX_C * 64'(MCLK_DEN_C)
                                         + 64'(MCLK_NUM_C) - 64'd1;
  localparam longint unsigned PER_MAX_C  = NUM1_MAX_C / 64'(MCLK_NUM_C);
  localparam longint unsigned NUM2_MAX_C = PER_MAX_C * 64'(MCLK_NUM_C)
                                         + 64'(MCLK_DEN_C) - 64'd1;
  localparam int unsigned DIVW_C  = $clog2(((NUM1_MAX_C > NUM2_MAX_C)
                                             ? NUM1_MAX_C : NUM2_MAX_C) + 64'd1);
  localparam int unsigned PERW_C  = $clog2(PER_MAX_C + 64'd1);
  //! the remainder stays below twice the divisor
  localparam int unsigned REMW_C  = $clog2(MCLK_NUM_C + 1) + 1;
  localparam int unsigned STEPW_C = $clog2(DIVW_C + 1);

  //! More than 32 bits, because rounding up can pass 2^32 - 1 ns. Cut to 32 bits, the timestamp would be 4.29 s
  //! early.
  logic [DIVW_C-1:0]  mtt_ofs_r;    //! the rounded transit time in ns

  if (ROUND_MTT_P != 0) begin : g_round
  wire                _unused_c_ok = &{1'b0, transit_c_i, 1'b0};
  logic [31:0]        mtt_seen_r;   //! the transit_ns_i that is converted
  logic               mtt_valid_r;  //! the first conversion is done

  //! one divider, one bit per cycle, used for both steps
  logic [DIVW_C-1:0]  dv_num_r;
  logic [DIVW_C-1:0]  dv_quot_r;
  logic [REMW_C-1:0]  dv_rem_r;
  logic [REMW_C-1:0]  dv_div_r;
  logic [STEPW_C-1:0] dv_step_r;
  logic               dv_busy_r;
  logic               dv_pass2_r;   //! 0: transit time to periods, 1: periods to ns

  wire [REMW_C-1:0] dv_rsh_w = {dv_rem_r[REMW_C-2:0], dv_num_r[DIVW_C-1]};
  wire              dv_ge_w  = (dv_rsh_w >= dv_div_r);

  always_ff @(posedge clk_i or negedge rst_n) begin : mtt_round
    if (!rst_n) begin
      mtt_ofs_r   <= '0;
      mtt_seen_r  <= '0;
      mtt_valid_r <= 1'b0;
      dv_num_r    <= '0;
      dv_quot_r   <= '0;
      dv_rem_r    <= '0;
      dv_div_r    <= '0;
      dv_step_r   <= '0;
      dv_busy_r   <= 1'b0;
      dv_pass2_r  <= 1'b0;
    end
    else if (!dv_busy_r) begin
      //! A new transit time, or the first after reset. mtt_ofs_r is 0 until the first result, about 70 cycles; the
      //! first PDU is due 2 ms later.
      if (!mtt_valid_r || (transit_ns_i != mtt_seen_r)) begin
        mtt_seen_r <= transit_ns_i;
        dv_num_r   <= DIVW_C'(transit_ns_i) * DIVW_C'(MCLK_DEN_C)
                    + DIVW_C'(MCLK_NUM_C - 1);
        dv_div_r   <= REMW_C'(MCLK_NUM_C);
        dv_quot_r  <= '0;
        dv_rem_r   <= '0;
        dv_step_r  <= STEPW_C'(DIVW_C);
        dv_pass2_r <= 1'b0;
        dv_busy_r  <= 1'b1;
      end
    end
    else if (dv_step_r != '0) begin
      dv_rem_r  <= dv_ge_w ? (dv_rsh_w - dv_div_r) : dv_rsh_w;
      dv_quot_r <= {dv_quot_r[DIVW_C-2:0], dv_ge_w};
      dv_num_r  <= {dv_num_r[DIVW_C-2:0], 1'b0};
      dv_step_r <= dv_step_r - 1'b1;
    end
    else if (!dv_pass2_r) begin
      //! the number of periods is known; now back to ns
      dv_num_r   <= DIVW_C'(dv_quot_r[PERW_C-1:0]) * DIVW_C'(MCLK_NUM_C)
                  + DIVW_C'(MCLK_DEN_C - 1);
      dv_div_r   <= REMW_C'(MCLK_DEN_C);
      dv_quot_r  <= '0;
      dv_rem_r   <= '0;
      dv_step_r  <= STEPW_C'(DIVW_C);
      dv_pass2_r <= 1'b1;
    end
    else begin
      //! until here every PDU has the old value, never a half-made one
      mtt_ofs_r   <= dv_quot_r;
      mtt_valid_r <= 1'b1;
      dv_busy_r   <= 1'b0;
    end
  end : mtt_round
  end : g_round
  else begin : g_applied
  always_ff @(posedge clk_i or negedge rst_n) begin : mtt_take
    if (!rst_n) mtt_ofs_r <= '0;
    else        mtt_ofs_r <= DIVW_C'({transit_c_i, transit_ns_i});
  end : mtt_take
  end : g_applied

  // Every 96th event is a timing point (timestamp_interval, IEEE 1722-2016 10.4.12)
  logic [6:0]  evt_cnt_r;               //! events since the last timing point, 0 to 95
  wire         evt_take_w = ev_p_i && (evt_cnt_r == 7'(CRF_IVAL_C - 1));
  always_ff @(posedge clk_i or negedge rst_n) begin : evt_grid
    if (!rst_n) begin
      evt_cnt_r <= '0;
    end
    else if (ev_p_i) begin
      evt_cnt_r <= evt_take_w ? '0 : evt_cnt_r + 1'b1;
    end
  end : evt_grid

  // The PDU and its frame
  logic [63:0] ts_r;
  logic [7:0]  seq_r;
  logic        frame_pend_r;
  logic        tu_r;      //! tu, mr and the tag as they were at the timing point
  logic        mr_r;
  logic        vln_r;
  logic [2:0]  vpcp_r;
  logic [11:0] vvid_r;

  logic [7:0] pdu [0:CRF_PDU_C-1];
  always_comb begin : crf_pdu_bytes
    pdu[0]=8'h04;                       //! subtype CRF
    //! sv = 1, version 0, mr, fs = 0, tu (IEEE 1722-2016 10.4)
    pdu[1]={1'b1, 3'd0, mr_r, 2'b00, tu_r};
    pdu[2]=seq_r;                       //! sequence_num
    pdu[3]=8'h01;                       //! CRF_AUDIO_SAMPLE
    {pdu[4],pdu[5],pdu[6],pdu[7],pdu[8],pdu[9],pdu[10],pdu[11]} = sid_i;
    {pdu[12],pdu[13],pdu[14],pdu[15]} = {3'd0, CRF_BASEHZ_C};  //! pull 0, 48 kHz
    {pdu[16],pdu[17]} = CRF_DLEN_C;     //! crf_data_length
    {pdu[18],pdu[19]} = CRF_IVAL_C;     //! timestamp_interval
    {pdu[20],pdu[21],pdu[22],pdu[23],pdu[24],pdu[25],pdu[26],pdu[27]} = ts_r;
  end : crf_pdu_bytes

  logic [7:0] fb [0:NUM_BEATS*8-1];
  always_comb begin : frame_bytes
    for (int k = 0; k < NUM_BEATS*8; k++) fb[k] = 8'h00;
    {fb[0],fb[1],fb[2],fb[3],fb[4],fb[5]} = dest_mac_i;
    {fb[6],fb[7],fb[8],fb[9],fb[10],fb[11]} = station_mac_i;
    if (vln_r) begin
      // the tag: 8100, then PCP, DEI = 0, VID (IEEE 802.1Q 9.6)
      fb[12]=8'h81; fb[13]=8'h00;
      fb[14]={vpcp_r, 1'b0, vvid_r[11:8]}; fb[15]=vvid_r[7:0];
      fb[16]=8'h22; fb[17]=8'hF0;
      for (int k = 0; k < CRF_PDU_C; k++) fb[ETH_HDR_C+VTAG_C+k] = pdu[k];
    end
    else begin
      fb[12]=8'h22; fb[13]=8'hF0;
      for (int k = 0; k < CRF_PDU_C; k++) fb[ETH_HDR_C+k] = pdu[k];
    end
  end : frame_bytes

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

  always_ff @(posedge clk_i or negedge rst_n) begin : engine
    if (!rst_n) begin
      st_r <= IDLE_S; beat_r <= '0;
      ts_r <= '0; seq_r <= '0; frame_pend_r <= 1'b0; tu_r <= 1'b0;
      vln_r <= 1'b0; vpcp_r <= 3'd0; vvid_r <= 12'd0;
      mr_r <= 1'b0; tu_last_o <= 1'b0; mr_last_o <= 1'b0;
      tx_count_o <= '0;
    end
    else begin
      if (evt_take_w && enable_i && !frame_pend_r && (st_r == IDLE_S)) begin
        ts_r         <= ev_ns_i + 64'(mtt_ofs_r) + TC_NS_C;
        tu_r         <= ts_uncertain_i;
        mr_r         <= mr_i;
        vln_r        <= vlan_en_i;
        vpcp_r       <= vlan_pcp_i;
        vvid_r       <= vlan_vid_i;
        frame_pend_r <= 1'b1;
      end
      if (!enable_i) begin
        frame_pend_r <= 1'b0;
      end

      case (st_r)
        IDLE_S: if (frame_pend_r) begin beat_r <= '0; st_r <= SEND_S; end
        SEND_S: if (m_axis_tready) begin
          if (beat_r == NUM_BEATS-1) begin
            st_r <= IDLE_S; frame_pend_r <= 1'b0;
            seq_r <= seq_r + 1'b1;
            tx_count_o <= tx_count_o + 1'b1;
            tu_last_o <= tu_r;
            mr_last_o <= mr_r;
          end
          else begin
            beat_r <= beat_r + 1'b1;
          end
        end
        default: st_r <= IDLE_S;
      endcase
    end
  end : engine

endmodule

`default_nettype wire
