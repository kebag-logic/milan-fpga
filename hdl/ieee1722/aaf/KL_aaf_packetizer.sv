/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
------------------------------------------------------------------------------
  File        : KL_aaf_packetizer.sv
  Author      : Kebag Logic

  Date        : 2026-07-22
  Description : Shared NxN AAF talker packetizer (docs/fpga/FPGA_DESIGN.md
                section 2): ONE framer/serializer, N talker
                contexts in a BRAM-backed context RAM (TCTX) + a double-
                banked sample staging RAM. Consumes the {slot, L, R} pair
                stream from the physical capture front-end
                (KL_aaf_capture_i2s today, item-4 TDM ser/des later) and
                emits IEEE 1722 AAF-PCM class-A frames (VLAN-tagged, 6
                samples/ch per PDU) on a 64-bit AXIS master.

                TCTX record (spec §2.2, address {t[2:0], word[3:0]}):
                  w0 CTRL   {en[0], chans[4:1], vlan_vid[16:5]}
                  w1 DMAC_LO[31:0]
                  w2 {UID[31:16], DMAC_HI[15:0]}   (stream_id = {mac, uid}
                                                    with SID_PP_P = 0)
                  w3 SEQ_TS  {sequence_num[7:0]}
                  w4 TS      latched presentation time (ptp_ns + transit
                             + the LEAD_P lead, at first-sample capture)
                  w5 FRAMES  frames_sent counter

                MULTI-CHANNEL (item-4): w0.chans = channels_per_frame,
                CONSUMED for every talker (t0 included; reset default =
                WIRE_CHANS_P, the build's wire-channel constant, itself
                defaulting to 2 - never write it and the wire is
                byte-identical to the stereo shape). Supported values:
                even 2..8 (the pair stream is 2-channel-granular); a TCTX
                WRITE clamps 0/1 to 2, odd to the next even and > 8 to 8,
                but WIRE_CHANS_P is checked and rejected rather than
                rounded - an elaboration value is a build decision, and
                silently rounding one is how a declaration stops matching
                the wire. A flop mirror snoops CTRL writes so
                admission never waits on a BRAM read. The pair-slot space
                is partitioned by a prefix sum of chans/2: talker t owns
                pair slots [sum(chans/2 below t), +chans/2) - exactly the
                slot k = talker k mapping when every talker is stereo.
                Changing chans while a stream is enabled/mid-epoch is not
                supported (reconfigure disabled).

                Sample staging: double-banked RAM, 6 samples x up to 4
                pairs per bank per stream, addressed {t, bank, sample[2:0],
                chpair[1:0]} - channel alignment is slot-structural (an
                overrun drop can never skew channels). The bank swap IS
                the epoch boundary (spec §2.2). Scheduling = round-robin
                over pending banks (spec §2.3's epoch walk; pairs of all
                streams share the media clock, so pends land on the same
                6-sample cadence).

                Talker 0 aliases the legacy CSR config inputs (dest_mac /
                vlan_vid / uid 0 / chans 2) - the no-regression axiom: at
                N=1 the wire bytes equal aaf_talker_i2s's exactly (golden
                byte-compare TB). Talkers > 0 read CFG from TCTX
                (CSR-window-written, P11).

                RAM house rules: each RAM has ONE sync write process and
                ONE explicit sync read port (defect-4 lineage); the window
                port shares TCTX's ports in idle slots.

                AAF header math (IEEE 1722-2016, pdftotext-verified):
                channels_per_frame is the 10-bit field of Figure 26
                spanning fsd1 bytes {[1:0] high bits, byte 2} = frame
                bytes 35/36 here (7.3.3: "the number of audio channels
                represented in the audio sample frame"); payload =
                6 samples x C channels x 4 octets (format INT_32BIT,
                7.3.5 chronological interleave, network byte order), so
                stream_data_length (4.4.4.10) = 24*C and the frame is
                42 + 24*C bytes == 2 (mod 8): the last AXIS beat always
                keeps exactly 2 bytes and the beat count is 3*C + 6.
                C = 2 emits the historical 90-byte shape byte-identically
                (golden byte-compare gated).

  Company     : Kebag Logic
  Project     : Milan AVTP
------------------------------------------------------------------------------
*/

//! Shared NxN AAF packetizer (NXN §2.1-§2.3 / P4): one framer, N talker
//! contexts (TCTX: seq/ts/frames + CFG for t>0), double-banked staging RAM,
//! round-robin epoch scheduler, t0 = legacy CSR alias (bit-exact vs
//! aaf_talker_i2s at N=1 - golden byte-compare gated).

`default_nettype none

module KL_aaf_packetizer #(
  parameter int unsigned N_TALKERS_P = 1,  //! number of talkers
  //! channels per frame of every talker after reset; even, 2 to 8. It is a parameter so that the build
  //! can hold it against the format that the entity advertises
  parameter int unsigned WIRE_CHANS_P = 2,
  //! 1: ptp_ns_i is the time at which the frame's first sample passed the media interface, and the
  //! timestamp adds the lead of Milan v1.2 5.3.7.6 (#773). 0: ptp_ns_i is the time now, without a lead
  parameter bit          LEAD_P   = 1'b0,
  parameter int unsigned FS_HZ_P  = 48_000,      //! sample rate in Hz, for the lead
  parameter int unsigned CLK_HZ_P = 50_000_000,  //! clk_i in Hz, for the lead
  //! ns from the end of a PDU's samples at the media interface to its last pair here, at worst.
  //! Negative when that pair comes before the end, as an inner pair of TDM32 does
  parameter int          IN_LATE_NS_P  = 0,
  //! 1: the stream_id is stream_id_i, the one the protocol processor declares; it changes after a MAAP
  //! conflict (#202 of the processor). 0, for benches without a processor: {station_mac_i, unique_id}
  parameter bit          SID_PP_P      = 1'b0
)(
  input  wire         clk_i,             //! the only clock
  input  wire         rst_n,             //! synchronous reset, active low; the RAMs have none

  //! --- the pairs of samples ------------------------------------------------
  input  wire         pair_valid_i,      //! one-cycle pulse per pair
  input  wire [4:0]   pair_slot_i,       //! its pair slot, which names the talker and the channels
  input  wire [23:0]  pair_l_i,
  input  wire [23:0]  pair_r_i,

  //! --- per talker: it may send ----------------------------------------------
  input  wire [N_TALKERS_P-1:0] stream_en_i,

  //! --- addresses and VLAN ----------------------------------------------------
  input  wire [47:0]  dest_mac_i,        //! destination of talker 0; talker t has this plus t
  input  wire [47:0]  station_mac_i,     //! source address of all talkers
  input  wire [11:0]  vlan_vid_i,        //! VLAN of all talkers whose record names none
  input  wire [2:0]   vlan_pcp_i,        //! priority of all talkers, in the VLAN tag
  //! 1: every talker uses vlan_vid_i, whatever its record says. Set when the network's Domain is
  //! adopted (Milan v1.2 4.2.7.2.1): the reservations are made for that VLAN
  input  wire         dom_ovr_i,
  //! per talker: its stream_id, with SID_PP_P = 1
  input  wire [N_TALKERS_P*64-1:0] stream_id_i = '0,
  //! per talker: ns from the first sample to its presentation, the talker's max transit time
  input  wire [N_TALKERS_P*32-1:0] transit_ns_i,
  //! gPTP time in ns; LEAD_P says of which moment
  input  wire [63:0]  ptp_ns_i,
  //! tu: the time may not be gPTP time (IEEE 1722-2016 4.4.4.7, Milan v1.2 4.3.5.2). Taken when the
  //! frame starts and kept to its end
  input  wire         ts_uncertain_i,
  //! per talker, mr: a level that toggles at a media clock restart (IEEE 1722-2016 4.4.4.3). Its
  //! source, KL_media_clock_restart, holds each level for 8 PDUs. Taken when the frame starts
  input  wire [N_TALKERS_P-1:0] mr_i,

  //! --- software's window on the RAM -------------------------------------------
  input  wire         tctx_wr_en_i,      //! write request; hold it until tctx_wr_rdy_o
  input  wire [6:0]   tctx_wr_addr_i,    //! {talker[2:0], word[3:0]}
  input  wire [31:0]  tctx_wr_data_i,
  output logic        tctx_wr_rdy_o,     //! the write is taken in this cycle
  input  wire         tctx_rd_en_i,      //! read request; hold it and the address until tctx_rd_valid_o
  input  wire [6:0]   tctx_rd_addr_i,
  output logic [31:0] tctx_rd_data_o,
  output logic        tctx_rd_valid_o,

  //! --- the frames --------------------------------------------------------------
  output logic [63:0] m_axis_tdata,
  output logic [7:0]  m_axis_tkeep,
  output logic        m_axis_tvalid,
  output logic        m_axis_tlast,
  input  wire         m_axis_tready,

  //! --- for the counters of Milan v1.2 Table 5.4, in KL_talker_diag_ctx --------
  output logic [31:0] frames_sent_o,     //! frames sent by talker 0
  output logic        frame_p_o,         //! one-cycle pulse per frame sent
  output logic [3:0]  frame_idx_o,       //! its talker
  output logic        frame_tu_o,        //! the tu bit that it carried
  output logic        frame_mr_o         //! the mr bit that it carried
);

  localparam int unsigned SAMPLES_PER_FRAME_C = 6;
  localparam int unsigned MAX_CHANS_C = 8;
  localparam int unsigned MAX_PAIRS_C = MAX_CHANS_C/2;
  //! refused, not rounded: a rounded number would no longer be the one that is advertised
  if (WIRE_CHANS_P < 2 || WIRE_CHANS_P > MAX_CHANS_C ||
      (WIRE_CHANS_P % 2) != 0)
    $error("KL_aaf_packetizer: WIRE_CHANS_P=%0d is not an even 2..%0d. This is the channels_per_frame the framer emits (IEEE 1722-2016 7.3.3); the pair stream is 2-channel-granular so odd widths cannot be produced.",
           WIRE_CHANS_P, MAX_CHANS_C);
  localparam logic [3:0] WIRE_CHANS_C = 4'(WIRE_CHANS_P);
  //! the longest frame; the one being sent ends after ebeats_w beats
  localparam int unsigned FRAME_BYTES_C = 14 + 4 + 24 + 24*MAX_CHANS_C;
  localparam int unsigned NUM_BEATS_C   = (FRAME_BYTES_C + 7) / 8;
  //! 42 + 24*C leaves 2 octets in the last beat for every C
  localparam int unsigned LAST_KEEP_C   = 2;
  //! The lead (LEAD_P). PIPE_CYC_C is the time from a frame's last pair to its last beat, with 8 channels
  //! and a MAC that is ready: 4 cycles to start, one for each pair, the beats, and 3 more for the
  //! record of a talker other than 0. capture_coherence measures it.
  localparam int unsigned PIPE_CYC_C = 4 + ((N_TALKERS_P > 1) ? 3 : 0)
                                     + SAMPLES_PER_FRAME_C * MAX_PAIRS_C + NUM_BEATS_C - 1;
  localparam longint LATE_NS_C = longint'(IN_LATE_NS_P)
                               + (64'(PIPE_CYC_C) * 64'd1_000_000_000 + 64'(CLK_HZ_P) - 64'd1)
                                 / 64'(CLK_HZ_P);
  localparam longint DELAY_PER_C = (!LEAD_P || LATE_NS_C <= 0) ? 64'd0
      : (LATE_NS_C * 64'(FS_HZ_P) + 64'd999_999_999) / 64'd1_000_000_000;
  //! the samples' own time plus the fixed delay, both whole sample periods, in ns, rounded up
  localparam longint unsigned LEAD_NS_C = !LEAD_P ? 64'd0
      : ((64'(SAMPLES_PER_FRAME_C) + 64'(DELAY_PER_C)) * 64'd1_000_000_000
         + 64'(FS_HZ_P) - 64'd1) / 64'(FS_HZ_P);
  if (LEAD_P && (FS_HZ_P == 0 || CLK_HZ_P == 0)) begin : g_lead_clocks
    $error("KL_aaf_packetizer: LEAD_P needs the media clock FS_HZ_P=%0d and clk_i's CLK_HZ_P=%0d.",
           FS_HZ_P, CLK_HZ_P);
  end : g_lead_clocks
  if (LEAD_P && FS_HZ_P != 0 && DELAY_PER_C * 64'd1_000_000_000 > 64'd125_000 * 64'(FS_HZ_P))
  begin : g_lead_delay
    $error("KL_aaf_packetizer: the fixed delay this talker needs, %0d periods of %0d Hz for a hand-over up to %0d ns after its crossing estimate, exceeds the 0 to 125 us Milan v1.2 5.3.7.6 allows: refused.",
           DELAY_PER_C, FS_HZ_P, LATE_NS_C);
  end : g_lead_delay

  localparam int unsigned TIDXW_C = (N_TALKERS_P <= 1) ? 1
                                                       : $clog2(N_TALKERS_P);
  localparam int unsigned TAW_C   = TIDXW_C + 4;      //! {talker, word}
  //! {talker, bank, sample[2:0], pair of the frame[1:0]}
  localparam int unsigned SAW_C   = TIDXW_C + 1 + 3 + 2;

  //! word numbers of the record
  localparam logic [3:0] TW_CTRL_C = 4'd0, TW_DML_C = 4'd1, TW_DMH_C = 4'd2,
                         TW_SEQ_C  = 4'd3, TW_TS_C  = 4'd4, TW_FRM_C = 4'd5;

  function automatic [TAW_C-1:0] taddr(input [TIDXW_C-1:0] t, input [3:0] w);
    taddr = {t, w};
  endfunction

  // ======================================================================
  //  The records: one write port, one read port
  // ======================================================================
  logic [31:0]      tctx_r [(1 << TAW_C)];
  logic             tram_we_w;
  logic [TAW_C-1:0] tram_waddr_w, tram_raddr_w;
  logic [31:0]      tram_wdata_w;
  logic [31:0]      tram_q_r;

  always_ff @(posedge clk_i) begin : tctx_write_port
    if (tram_we_w) tctx_r[tram_waddr_w] <= tram_wdata_w;
  end : tctx_write_port

  always_ff @(posedge clk_i) begin : tctx_read_port
    tram_q_r <= tctx_r[tram_raddr_w];
  end : tctx_read_port

  // ======================================================================
  //  The banks of samples: one write port, one read port
  // ======================================================================
  logic [47:0]      stg_r [(1 << SAW_C)];
  logic             stg_we_w;
  logic [SAW_C-1:0] stg_waddr_w, stg_raddr_w;
  logic [47:0]      stg_wdata_w;
  logic [47:0]      stg_q_r;

  always_ff @(posedge clk_i) begin : stg_write_port
    if (stg_we_w) stg_r[stg_waddr_w] <= stg_wdata_w;
  end : stg_write_port

  always_ff @(posedge clk_i) begin : stg_read_port
    stg_q_r <= stg_r[stg_raddr_w];
  end : stg_read_port

  // ======================================================================
  //  Pairs arrive
  // ======================================================================
  logic [2:0] nsamp_r  [N_TALKERS_P];   //! complete samples in the bank that fills
  logic       wbank_r  [N_TALKERS_P];   //! the bank that fills
  logic       pend_r   [N_TALKERS_P];   //! the other bank is full: a frame is due
  //! An enabled talker starts with the first pair of a sample. Started with a later one, the frame
  //! would have no presentation time of its first sample (IEEE 1722-2016 7.5)
  logic       started_r [N_TALKERS_P];

  //! channels of each talker: a copy of w0, taken at every write, so that no pair waits for a RAM read
  function automatic [3:0] chn_clamp(input [3:0] c);
    chn_clamp = (c < 4'd2) ? 4'd2
              : (c >= 4'd8) ? 4'd8
              : (c[0] ? (c + 4'd1) : c);
  endfunction

  logic [3:0] chans_r [N_TALKERS_P];

  //! the first pair slot of each talker: all channels of the talkers before it, by twos
  logic [5:0] pbase_w [N_TALKERS_P+1];
  always_comb begin : pair_base
    pbase_w[0] = '0;
    for (int t = 0; t < N_TALKERS_P; t++)
      pbase_w[t+1] = pbase_w[t] + 6'(chans_r[t][3:1]);
  end : pair_base

  //! the talker that owns the slot, at most one
  logic               pown_v_w;
  logic [TIDXW_C-1:0] pown_t_w;
  logic [1:0]         pown_o_w;         //! number of the pair in the frame
  always_comb begin : slot_own
    pown_v_w = 1'b0;
    pown_t_w = '0;
    pown_o_w = '0;
    for (int t = 0; t < N_TALKERS_P; t++)
      if ((6'(pair_slot_i) >= pbase_w[t]) &&
          (6'(pair_slot_i) <  pbase_w[t+1])) begin
        pown_v_w = 1'b1;
        pown_t_w = TIDXW_C'(t);
        pown_o_w = 2'(6'(pair_slot_i) - pbase_w[t]);
      end
  end : slot_own

  wire [1:0] own_pairs_w = 2'(chans_r[pown_t_w][3:1] - 3'd1); //! number of the last pair
  wire       own_last_w  = (pown_o_w == own_pairs_w);
  //! Is the pair taken? When both banks are full, only the pair that would complete the second is
  //! refused: the bank stays open, and the channels stay in place
  wire pair_ok_w = pair_valid_i && pown_v_w && stream_en_i[pown_t_w] &&
                   (started_r[pown_t_w] || pown_o_w == '0) &&
                   !(pend_r[pown_t_w] && own_last_w &&
                     (32'(nsamp_r[pown_t_w]) == SAMPLES_PER_FRAME_C - 1));

  assign stg_we_w    = pair_ok_w;
  assign stg_waddr_w = {pown_t_w, wbank_r[pown_t_w],
                        nsamp_r[pown_t_w], pown_o_w};
  assign stg_wdata_w = {pair_l_i, pair_r_i};

  //! the presentation time waits here until the RAM's write port is free
  logic        tsw_pend_r;
  logic [TIDXW_C-1:0] tsw_t_r;
  logic [31:0] tsw_val_r;

  // ======================================================================
  //  A frame is sent
  // ======================================================================
  typedef enum logic [2:0] {
    E_IDLE_S,      //! picks the next talker with a frame due
    E_CRD_S,       //! talker > 0: reads w0, w1, w2
    E_DRD_S,       //! reads w3, w4 and the samples
    E_SEND_S,      //! the beats go out
    E_WBR_S,       //! writes w3 plus one, reads w5
    E_WBW_S        //! writes w5 plus one
  } estate_t;

  estate_t           est_r;
  logic [TIDXW_C-1:0] et_r;             //! the talker
  logic               ebank_r;          //! the bank that is sent
  logic [3:0]        fph_r;             //! step within E_CRD_S and E_DRD_S; stays at 2
  logic [4:0]        beat_r;
  logic [TIDXW_C-1:0] rr_r;             //! the talker served last

  //! the walk over the samples, one pair a cycle in the order of the frame; a pair arrives one cycle
  //! after its read
  logic [4:0]        eiss_r;            //! pairs read
  logic [4:0]        ecap_r;            //! pairs arrived
  logic [2:0]        esmp_r;            //! sample of the next read
  logic [1:0]        eo_r;              //! its pair

  //! what the frame carries
  logic [7:0]  eseq_r;
  logic [31:0] ets_r;
  //! tu, taken when the frame starts and not at its first sample: a step of the gPTP time between the two
  //! already spoils the timestamp
  logic        etu_r;
  logic        emr_r;
  logic [47:0] edmac_r;
  logic [15:0] euid_r;
  logic [11:0] evid_r;
  logic [23:0] buf_l_r [SAMPLES_PER_FRAME_C*MAX_PAIRS_C];
  logic [23:0] buf_r_r [SAMPLES_PER_FRAME_C*MAX_PAIRS_C];

  wire [3:0] echn_w   = chans_r[et_r];
  wire [2:0] epairs_w = echn_w[3:1];
  wire [4:0] np_w     = 5'(SAMPLES_PER_FRAME_C * 32'(epairs_w)); //! pairs in the frame
  wire [4:0] ebeats_w = np_w + 5'd6;    //! its beats: (42 + 8*np + 7) / 8

  //! the next talker after the last one served
  logic               grant_v_w;
  logic [TIDXW_C-1:0] grant_t_w;
  always_comb begin : rr_pick
    grant_v_w = 1'b0;
    grant_t_w = '0;
    for (int k = N_TALKERS_P-1; k >= 0; k--) begin
      int t;
      t = (32'(rr_r) + k + 1) % N_TALKERS_P;
      if (pend_r[t]) begin
        grant_v_w = 1'b1;
        grant_t_w = TIDXW_C'(t);
      end
    end
  end : rr_pick

  // ----------------------------------------------------------------------
  //  The frame, octet by octet
  // ----------------------------------------------------------------------
  //! Destination, VLAN and unique_id of talker t > 0 are dest_mac_i + t, vlan_vid_i and t, as the
  //! reservation and ACMP also give them. A word that software has written goes before; zero means "not
  //! written", for none of the three can be zero for such a talker.
  wire [47:0] eff_dmac_w = (et_r == '0) ? dest_mac_i
                         : (|edmac_r ? edmac_r : dest_mac_i + 48'(et_r));
  wire [11:0] eff_vid_w  = dom_ovr_i     ? vlan_vid_i
                         : (et_r == '0)  ? vlan_vid_i
                         : (|evid_r  ? evid_r  : vlan_vid_i);
  wire [15:0] eff_uid_w  = (et_r == '0) ? 16'd0
                         : (|euid_r  ? euid_r  : 16'(et_r));
  wire [63:0] stream_id_w = SID_PP_P ? stream_id_i[64*32'(et_r) +: 64]
                                     : {station_mac_i, eff_uid_w};

  logic [7:0] fb [0:NUM_BEATS_C*8-1];
  always_comb begin : frame_bytes
    for (int k = 0; k < NUM_BEATS_C*8; k++) fb[k] = 8'h00;
    // Ethernet and VLAN tag
    {fb[0],fb[1],fb[2],fb[3],fb[4],fb[5]} = eff_dmac_w;
    {fb[6],fb[7],fb[8],fb[9],fb[10],fb[11]} = station_mac_i;
    fb[12]=8'h81; fb[13]=8'h00;
    fb[14]={vlan_pcp_i, 1'b0, eff_vid_w[11:8]}; fb[15]=eff_vid_w[7:0];
    fb[16]=8'h22; fb[17]=8'hF0;
    // AVTPDU (IEEE 1722-2016 clause 7)
    fb[18]=8'h02;                       // subtype AAF
    // sv=1, version=0, mr (4.4.4.3), reserved[1:0], tv=1
    fb[19]={1'b1, 3'b000, emr_r, 2'b00, 1'b1};
    fb[20]=eseq_r;                      // sequence_num
    fb[21]={7'h00, etu_r};              // reserved[7:1], tu (4.4.4.7)
    {fb[22],fb[23],fb[24],fb[25],fb[26],fb[27],fb[28],fb[29]} = stream_id_w;
    {fb[30],fb[31],fb[32],fb[33]} = ets_r;                 // avtp_timestamp
    fb[34]=8'h02;                       // format = INT_32BIT
    // nsr = 5: 48 kHz (Table 11); channels_per_frame has 10 bits, over octets 35 and 36 (7.3.3)
    fb[35]={4'h5, 2'b00, 2'b00};        // cpf[9:8] = 0 (C <= 8)
    fb[36]={4'h0, echn_w};              // cpf[7:0] = C (2 = legacy shape)
    fb[37]=8'h20;                       // bit_depth = 32 (7.3.4)
    // stream_data_length (4.4.4.10): 24*C octets
    fb[38]=8'h00; fb[39]={np_w, 3'b000};
    fb[40]=8'h00;                       // sp=0 (normal), evt=0
    fb[41]=8'h00;                       // reserved
    // the samples (7.3.5): 24 bits, in the upper octets of 32; pair j at octets 42 + 8j
    for (int j = 0; j < int'(SAMPLES_PER_FRAME_C*MAX_PAIRS_C); j++)
      if (32'(j) < 32'(np_w)) begin
        fb[42+j*8+0]=buf_l_r[j][23:16]; fb[42+j*8+1]=buf_l_r[j][15:8];
        fb[42+j*8+2]=buf_l_r[j][7:0];   fb[42+j*8+3]=8'h00;
        fb[42+j*8+4]=buf_r_r[j][23:16]; fb[42+j*8+5]=buf_r_r[j][15:8];
        fb[42+j*8+6]=buf_r_r[j][7:0];   fb[42+j*8+7]=8'h00;
      end
  end : frame_bytes

  logic [63:0] w_beat_w;
  always_comb
    for (int l = 0; l < 8; l++) w_beat_w[8*l +: 8] = fb[{27'd0, beat_r}*8 + l];

  assign m_axis_tdata  = w_beat_w;
  assign m_axis_tvalid = (est_r == E_SEND_S);
  assign m_axis_tlast  = (est_r == E_SEND_S) && (beat_r == ebeats_w - 5'd1);
  assign m_axis_tkeep  = (beat_r == ebeats_w - 5'd1)
                         ? 8'((1 << LAST_KEEP_C) - 1) : 8'hFF;

  // ----------------------------------------------------------------------
  //  The records' write port: a presentation time, then the engine, then software
  // ----------------------------------------------------------------------
  wire wb_seq_w = (est_r == E_WBR_S);
  wire wb_frm_w = (est_r == E_WBW_S);
  //! the engine waits a cycle for a presentation time
  wire wb_stall_w = tsw_pend_r;

  always_comb begin : tctx_wmux
    tram_we_w    = 1'b0;
    tram_waddr_w = '0;
    tram_wdata_w = '0;
    tctx_wr_rdy_o = 1'b0;
    if (tsw_pend_r) begin
      tram_we_w    = 1'b1;
      tram_waddr_w = taddr(tsw_t_r, TW_TS_C);
      tram_wdata_w = tsw_val_r;
    end
    else if (wb_seq_w) begin
      tram_we_w    = 1'b1;
      tram_waddr_w = taddr(et_r, TW_SEQ_C);
      tram_wdata_w = {24'd0, eseq_r + 8'd1};
    end
    else if (wb_frm_w) begin
      tram_we_w    = 1'b1;
      tram_waddr_w = taddr(et_r, TW_FRM_C);
      tram_wdata_w = tram_q_r + 32'd1;
    end
    else if (tctx_wr_en_i) begin
      tram_we_w     = 1'b1;
      tram_waddr_w  = tctx_wr_addr_i[TAW_C-1:0];
      tram_wdata_w  = tctx_wr_data_i;
      tctx_wr_rdy_o = 1'b1;
    end
  end : tctx_wmux

  //! software reads when the engine does not: nothing is due, or the beats go out
  wire ext_trd_go_w = tctx_rd_en_i &&
                      ((est_r == E_IDLE_S && !grant_v_w) ||
                       (est_r == E_SEND_S));

  //! the first read is already issued in the cycle of the pick
  always_comb begin : tctx_rmux
    tram_raddr_w = taddr(et_r, TW_SEQ_C);
    unique case (est_r)
      E_CRD_S : tram_raddr_w = taddr(et_r, (fph_r == 4'd0) ? TW_DML_C
                                         : (fph_r == 4'd1) ? TW_DMH_C
                                                           : TW_SEQ_C);
      E_DRD_S : tram_raddr_w = taddr(et_r, (fph_r == 4'd0) ? TW_TS_C
                                                           : TW_SEQ_C);
      E_WBR_S : tram_raddr_w = taddr(et_r, TW_FRM_C);
      E_WBW_S : tram_raddr_w = taddr(et_r, TW_FRM_C);  //! held, as the write may wait
      default : tram_raddr_w = ext_trd_go_w
                  ? tctx_rd_addr_i[TAW_C-1:0]
                  : taddr(grant_t_w, (grant_t_w == '0) ? TW_SEQ_C
                                                       : TW_CTRL_C);
    endcase
  end : tctx_rmux

  always_comb begin : stg_rmux
    stg_raddr_w = {et_r, ebank_r, esmp_r, eo_r};
    if (est_r != E_DRD_S) stg_raddr_w = {et_r, ebank_r, 3'd0, 2'd0};
  end : stg_rmux

  // ----------------------------------------------------------------------
  //  The registers of all of it
  // ----------------------------------------------------------------------
  logic ext_trd_q_r;                    //! software's read was issued in the last cycle

  always_ff @(posedge clk_i) begin : pkt_engine
    if (!rst_n) begin
      est_r   <= E_IDLE_S;
      et_r    <= '0;
      ebank_r <= 1'b0;
      fph_r   <= '0;
      beat_r  <= '0;
      rr_r    <= '0;
      eseq_r  <= '0;
      ets_r   <= '0;
      etu_r   <= 1'b0;
      emr_r   <= 1'b0;
      edmac_r <= '0;
      euid_r  <= '0;
      evid_r  <= '0;
      tsw_pend_r <= 1'b0;
      tsw_t_r    <= '0;
      tsw_val_r  <= '0;
      eiss_r <= '0;
      ecap_r <= '0;
      esmp_r <= '0;
      eo_r   <= '0;
      for (int i = 0; i < int'(SAMPLES_PER_FRAME_C*MAX_PAIRS_C); i++) begin
        buf_l_r[i] <= '0;
        buf_r_r[i] <= '0;
      end
      for (int t = 0; t < N_TALKERS_P; t++) begin
        nsamp_r[t] <= '0;
        wbank_r[t] <= 1'b0;
        pend_r[t]  <= 1'b0;
        started_r[t] <= 1'b0;
        chans_r[t] <= WIRE_CHANS_C;
      end
      frames_sent_o   <= '0;
      frame_p_o       <= 1'b0;
      frame_idx_o     <= 4'd0;
      frame_tu_o      <= 1'b0;
      frame_mr_o      <= 1'b0;
      tctx_rd_data_o  <= '0;
      tctx_rd_valid_o <= 1'b0;
      ext_trd_q_r     <= 1'b0;
    end
    else begin
      tctx_rd_valid_o <= 1'b0;
      frame_p_o       <= 1'b0;
      if (tsw_pend_r) tsw_pend_r <= 1'b0;   //! it goes first, so it is written now

      // ---- a frame is sent ------------------------------------------------
      unique case (est_r)
        E_IDLE_S : begin
          fph_r  <= '0;
          eiss_r <= '0;
          ecap_r <= '0;
          esmp_r <= '0;
          eo_r   <= '0;
          if (grant_v_w) begin
            et_r    <= grant_t_w;
            etu_r   <= ts_uncertain_i;
            emr_r   <= mr_i[grant_t_w];
            ebank_r <= !wbank_r[grant_t_w];   //! the bank that filled last
            rr_r    <= grant_t_w;
            //! talker 0 has its address on ports
            est_r <= (grant_t_w == '0) ? E_DRD_S : E_CRD_S;
          end
        end

        E_CRD_S : begin
          //! each step takes the word that the step before has read: w0, w1, w2
          unique case (fph_r)
            4'd0 : evid_r <= tram_q_r[16:5];
            4'd1 : edmac_r[31:0] <= tram_q_r;
            default : begin
              edmac_r[47:32] <= tram_q_r[15:0];
              euid_r         <= tram_q_r[31:16];
            end
          endcase
          if (fph_r == 4'd2) begin
            fph_r <= '0;
            est_r <= E_DRD_S;
          end
          else fph_r <= fph_r + 4'd1;
        end

        E_DRD_S : begin
          //! Ordering: IDLE/E_CRD tail issued the SEQ read; fph0 captures
          //! SEQ (rmux issues TS this cycle); fph1 captures TS and starts
          //! the staging walk - one pair read per cycle in payload order
          //! ({esmp, eo}, eo fastest), captures lagging one cycle
          //! (eiss > ecap <=> stg_q_r holds pair ecap). C = 2 walks the
          //! exact fph1..6-issue / fph2..7-capture cadence of the stereo
          //! shape (golden byte-compare timing preserved).
          if (fph_r == 4'd0)      eseq_r <= tram_q_r[7:0];
          else if (fph_r == 4'd1) ets_r  <= tram_q_r;
          if (fph_r != 4'd0) begin
            if (eiss_r != np_w) begin
              eiss_r <= eiss_r + 5'd1;
              if (32'(eo_r) == 32'(epairs_w) - 1) begin
                eo_r   <= '0;
                esmp_r <= esmp_r + 3'd1;
              end
              else eo_r <= eo_r + 2'd1;
            end
            if (ecap_r != eiss_r) begin
              buf_l_r[ecap_r] <= stg_q_r[47:24];
              buf_r_r[ecap_r] <= stg_q_r[23:0];
              ecap_r <= ecap_r + 5'd1;
              if (ecap_r == np_w - 5'd1) begin
                beat_r <= '0;
                est_r  <= E_SEND_S;
              end
            end
          end
          if (fph_r != 4'd2) fph_r <= fph_r + 4'd1;
        end

        E_SEND_S : begin
          if (m_axis_tready) begin
            if (beat_r == ebeats_w - 5'd1) begin
              pend_r[et_r] <= 1'b0;
              est_r <= E_WBR_S;
            end
            else beat_r <= beat_r + 5'd1;
          end
        end

        E_WBR_S : begin
          if (!wb_stall_w) est_r <= E_WBW_S;
        end

        E_WBW_S : begin
          if (!wb_stall_w) begin
            if (et_r == '0) frames_sent_o <= tram_q_r + 32'd1;
            frame_p_o   <= 1'b1;
            frame_idx_o <= 4'(et_r);
            frame_tu_o  <= etu_r;
            frame_mr_o  <= emr_r;
            est_r <= E_IDLE_S;
          end
        end

        default : est_r <= E_IDLE_S;
      endcase

      // ---- a pair arrives. After the block above, so that a frame that falls due in the cycle in which
      //      the last one ends stays due ------------------------------------
      if (pair_ok_w) begin
        started_r[pown_t_w] <= 1'b1;
        //! the last pair of a sample completes it, the last sample the bank
        if (own_last_w) begin
          if (32'(nsamp_r[pown_t_w]) == SAMPLES_PER_FRAME_C - 1) begin
            nsamp_r[pown_t_w] <= '0;
            wbank_r[pown_t_w] <= !wbank_r[pown_t_w];
            pend_r[pown_t_w]  <= 1'b1;
          end
          else nsamp_r[pown_t_w] <= nsamp_r[pown_t_w] + 3'd1;
        end
        if (nsamp_r[pown_t_w] == '0 && pown_o_w == '0) begin
          //! the first pair of a bank: the frame's presentation time
          tsw_pend_r <= 1'b1;
          tsw_t_r    <= pown_t_w;
          tsw_val_r  <= ptp_ns_i[31:0]
                        + transit_ns_i[32*(32'(pown_t_w)) +: 32]
                        + 32'(LEAD_NS_C);
        end
      end
      // ---- the copy of chans ----------------------------------------------
      if (tram_we_w && (tram_waddr_w[3:0] == TW_CTRL_C))
        chans_r[TIDXW_C'(tram_waddr_w >> 4)] <= chn_clamp(tram_wdata_w[4:1]);
      //! a disabled talker forgets what it has gathered
      for (int t = 0; t < N_TALKERS_P; t++) begin
        if (!stream_en_i[t]) begin
          started_r[t] <= 1'b0;
          nsamp_r[t] <= '0;
          pend_r[t]  <= 1'b0;
        end
      end

      // ---- the answer to software's read ----------------------------------

      ext_trd_q_r <= ext_trd_go_w && !ext_trd_q_r;
      if (ext_trd_q_r) begin
        tctx_rd_data_o  <= tram_q_r;
        tctx_rd_valid_o <= 1'b1;
      end
    end
  end : pkt_engine

endmodule

`default_nettype wire
