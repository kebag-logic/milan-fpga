/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
/*
 * KL_gptp_tsu: gives the time of the IEEE 1588 event messages (messageType 0 to 3; IEEE 802.1AS uses 0, 2 and 3) that
 * one port receives or sends, for a gPTP that runs in firmware (#884). It runs no protocol. No product builds it yet:
 * the fabric plane (KL_gptp_shadow) owns gPTP.
 *
 * Receive   The time is the PHC at the first beat of the frame, less the board's receive latency. It comes at the last
 *           beat, together with the frame, so the two cannot be mixed up.
 * Transmit  KL_gptp_gmii_launch reports each gPTP frame whose sequenceId it saw leave the MAC. The time is the PHC at
 *           the arrival of the report, less the interval since the frame left, plus the board's latency to the wire.
 *           Such a launch of an event message puts one record into a queue.
 *
 * A record is the observation of a launch and not an answer to the firmware. A frame can leave without one, and two
 * frames can have the same messageType and sequenceId. doc/KL_gptp_tsu.md lists when no record comes, and what the
 * firmware must do so that it never takes the time of another frame.
 *
 * Both points, both corrections and the test that the PHC ran evenly are those of the plane (KL_gptp_shadow and
 * KL_gptp_txret), with the same names; the plane has no such test for a received frame. The error budget in
 * docs/design/GPTP_PLANE.md is for a report that went straight into the observer's crossing. The plane holds its
 * frames back until the echo is there, so none of its reports waits behind it. This module cannot hold a frame back.
 * So a report that can have waited behind an echo gets no time (ECHO_QUIET_CYC_C), and the budget holds for every time
 * given.
 *
 * Resets    rst_n and the observer's dp_rst_n are one signal, and that reset must take the observer's MAC side with it
 *           (obs_eth_rst_n): the observer's crossing (cdc_handshake) has a toggle on each side. After a reset of its bus
 *           side alone the two can disagree. Then it brings the last report again, as good as new, or it waits for
 *           ever and no report comes any more. When the MAC side leaves its reset first, up to three reports can wait
 *           for the end of this one, all of them late. So no record is made until the first request for the seal,
 *           SEAL_RETRY_CYC_P clocks later, when the observer's queue is empty.
 *           The MAC side alone may be reset at any time, by the link guard or a change of speed. A
 *           report that is crossing then is lost or damaged. Afterwards a report of zeros can come without a frame;
 *           that one makes no record but shows the reset. The seal is then asked for again, and until the echo a frame
 *           gets a record without a time. So the generation can always be 1.
 */

`default_nettype none

module KL_gptp_tsu
  import KL_gptp_tsu_pkg::*;
#(
    parameter int unsigned TDATA_WIDTH_P       = 64,
    //! places in the queue of transmit records, a power of two. The firmware's transmit ring holds 15 messages at most
    parameter int unsigned FIFO_DEPTH_P        = 32,
    //! ---- as in KL_gptp_txret ----
    parameter int unsigned TXTS_OIDX_W_P       = 12,
    parameter int unsigned TXTS_GEN_W_P        = 4,
    parameter int unsigned TXTS_DELTA_W_P      = 8,
    parameter int unsigned ETH_TICK_NS_P       = 8,
    parameter int unsigned ETH_CYC_PER_OCTET_P = 1,
    parameter int unsigned DP_TICK_NS_P        = 20,
    parameter int unsigned OBS_LAT_E_CYC_P     = 2,
    parameter int unsigned CDC_LAT_D_CYC_P     = 2,
    parameter int unsigned TXTS_DELTA_EXP_P    = 45,
    parameter int unsigned RECON_GUARD_CYC_P   = 64,
    parameter int unsigned RECON_REL_PPM_P     = 200,
    parameter int unsigned PHC_CLK_HZ_P        = 50_000_000,
    parameter int unsigned SEAL_RETRY_CYC_P    = 256,
    //! latencies of the board, ns (#358)
    parameter int unsigned INGRESS_LAT_NS_P    = 0,
    parameter int unsigned EGRESS_LAT_NS_P     = 0,
    // MII is 100 Mbit/s only: at 10 Mbit/s every time would be wrong, by 33 us, and nothing here can see that
    //! 1: the MAC runs GMII or MII by the speed of the link (#1032), mii_i says which, and with MII the expected delta
    //! doubles and the two latencies below apply. 0: mii_i is not read
    parameter bit          MII_SWITCH_P        = 1'b0,
    parameter int unsigned INGRESS_LAT_MII_NS_P = 0,
    parameter int unsigned EGRESS_LAT_MII_NS_P  = 0
) (
    input  wire                       clk_i,    //! the PHC's clock
    //! synchronous active-low reset; the same signal as dp_rst_n of KL_gptp_gmii_launch
    input  wire                       rst_n,
    input  wire                       obs_dp_rst_n,  //! that signal at the observer; only read in simulation, which stops if it differs
    //! eth_rst_n of the observer, only read in simulation. Each reset by rst_n must reset the MAC side too: that reset
    //! begins before rst_n ends, and lasts for 8 clocks of clk_i or more from when both are on. Simulation stops if not
    input  wire                       obs_eth_rst_n,
    //! the bus runs MII at 100 Mbit/s now; in this clock's domain
    input  wire                       mii_i,

    //! ---- the received frames, only read ----
    //! The stream must be the MAC's own, before any FIFO, and never be stopped at a frame's first beat: the time is
    //! taken when that beat is, so a stop would make it late without a sign.
    input  wire [TDATA_WIDTH_P-1:0]   rx_tdata_i,
    input  wire                       rx_tvalid_i,
    input  wire                       rx_tready_i,
    input  wire                       rx_tlast_i,
    input  wire                       rx_tuser_i,  //! with the last beat: the frame is bad (wrong FCS or too short)

    //! ---- the PHC and what it did, as in KL_gptp_txret ----
    input  wire [63:0]                phc_ns_i,
    input  wire                       phc_en_eff_i,
    input  wire [31:0]                phc_incr_eff_ns_i,
    input  wire signed [31:0]         phc_adj_eff_ns_i,
    input  wire                       phc_load_eff_i,
    input  wire                       phc_adjust_eff_i,

    //! ---- reports of KL_gptp_gmii_launch, in this clock's domain ----
    input  wire                       rec_valid_i,
    input  wire                       rec_kind_i,   //! 0 = frame, 1 = echo
    input  wire [TXTS_OIDX_W_P-1:0]   rec_oidx_i,   //! not used: the frame is found by type and sequenceId
    input  wire [TXTS_GEN_W_P-1:0]    rec_gen_i,  //! the generation that the observer has
    input  wire [3:0]                 rec_type_i,  //! messageType
    input  wire [15:0]                rec_seq_i,  //! sequenceId
    input  wire [TXTS_DELTA_W_P-1:0]  rec_delta_i,  //! the observer's clocks from the first octet to the sequenceId
    input  wire                       rec_abort_i,  //! the frame was cut short: no time

    //! ---- the generation for the observer ----
    output logic                      seal_req_o,
    output logic [TXTS_GEN_W_P-1:0]   seal_gen_o,
    input  wire                       seal_ack_i,   //! not used: only the echo says that the generation was taken

    //! ---- the time of the received frame ----
    //! high only in the clock that takes the last beat of a good frame with the header of an event message. Only the
    //! first 16 octets are looked at: the reader checks the length and the rest, as for any frame
    output logic                      rx_event_o,
    output logic                      rx_ok_o,  //! with rx_event_o: rx_stamp_ns_o is a time; 0: none can be given
    output logic [63:0]               rx_stamp_ns_o,  //! the PHC at the frame's first beat, less the receive latency

    //! ---- the transmit records, the oldest first, held until taken ----
    output logic                      tx_valid_o,
    output gptp_tx_stamp_t            tx_stamp_o,
    input  wire                       tx_take_i,

    output logic [15:0]               dbg_drop_o,    //! records for which the queue had no place
    output logic [15:0]               dbg_lost_o     //! launches of event messages reported here without a time
);

  // ---- constants, derived as in KL_gptp_txret ----
  localparam int unsigned TXTS_CORR_NS_C =
      (TXTS_DELTA_EXP_P + OBS_LAT_E_CYC_P + ETH_CYC_PER_OCTET_P - 1) * ETH_TICK_NS_P
    + CDC_LAT_D_CYC_P * DP_TICK_NS_P
    + DP_TICK_NS_P / 2;
  //! the same with MII: an octet takes two clocks of 40 ns (25 MHz)
  localparam int unsigned MII_TICK_NS_C = 40;
  localparam int unsigned TXTS_CORR_MII_NS_C =
      (2 * TXTS_DELTA_EXP_P + OBS_LAT_E_CYC_P + 1) * MII_TICK_NS_C
    + CDC_LAT_D_CYC_P * DP_TICK_NS_P
    + DP_TICK_NS_P / 2;
  localparam int unsigned TXTS_CORR_MAX_NS_C =
      (MII_SWITCH_P && TXTS_CORR_MII_NS_C > TXTS_CORR_NS_C) ? TXTS_CORR_MII_NS_C : TXTS_CORR_NS_C;
  //! never divide by 0: a tick of 0 is refused below with its own words
  localparam int unsigned DP_DIV_C = (DP_TICK_NS_P == 0) ? 1 : DP_TICK_NS_P;
  localparam int unsigned RECON_NEED_CYC_C = TXTS_CORR_MAX_NS_C / DP_DIV_C + 15;
  localparam int unsigned TX_GUARD_CYC_C =
      (RECON_NEED_CYC_C > RECON_GUARD_CYC_P) ? RECON_NEED_CYC_C : RECON_GUARD_CYC_P;
  //! a received frame's time goes back by the receive latency, so the PHC must have run evenly since then
  localparam int unsigned INGRESS_MAX_NS_C =
      (MII_SWITCH_P && INGRESS_LAT_MII_NS_P > INGRESS_LAT_NS_P) ? INGRESS_LAT_MII_NS_P : INGRESS_LAT_NS_P;
  localparam int unsigned RX_NEED_CYC_C = (INGRESS_MAX_NS_C + DP_DIV_C - 1) / DP_DIV_C + 1;
  //! one counter for both directions
  localparam int unsigned RECON_GUARD_CYC_C =
      (RX_NEED_CYC_C > TX_GUARD_CYC_C) ? RX_NEED_CYC_C : TX_GUARD_CYC_C;
  //! After an echo the observer's crossing is busy until its answer is back: 5 clocks at the MAC and 3 here before the
  //! next report comes, and one more of each if each synchroniser once takes a clock more. The MAC's clock is taken as
  //! that of MII, the slowest: 16 clocks of 20 ns. A report that waited for it is up to 260 ns late. Behind the report
  //! of another frame none can wait: a frame is longer.
  localparam int unsigned MAC_TICK_MAX_C = (ETH_TICK_NS_P > MII_TICK_NS_C) ? ETH_TICK_NS_P : MII_TICK_NS_C;
  localparam int unsigned ECHO_QUIET_CYC_C = (6 * MAC_TICK_MAX_C + DP_DIV_C - 1) / DP_DIV_C + 4;
  localparam longint signed TXTS_NET_NS_C =
      longint'(TXTS_CORR_NS_C) - longint'(EGRESS_LAT_NS_P);
  localparam longint signed TXTS_NET_MII_NS_C =
      longint'(TXTS_CORR_MII_NS_C) - longint'(EGRESS_LAT_MII_NS_P);
  localparam logic [31:0] PHC_INCR_NOM_C = 32'(DP_TICK_NS_P << 24);
  localparam longint unsigned PHC_ADJ_MAX_C =
      (longint'(RECON_REL_PPM_P) * (longint'(1) << 24) * 1000
       + longint'(PHC_CLK_HZ_P) / 2) / ((PHC_CLK_HZ_P == 0) ? 64'd1 : longint'(PHC_CLK_HZ_P));
  localparam int unsigned GDW_C   = $clog2(RECON_GUARD_CYC_C + 1);
  localparam int unsigned PTR_W_C = $clog2(FIFO_DEPTH_P);
  localparam int unsigned SRT_W_C = $clog2(SEAL_RETRY_CYC_P + 1);
  localparam int unsigned QUIET_W_C = $clog2(ECHO_QUIET_CYC_C + 1);
  //! never 0, which the observer has after its reset
  localparam logic [TXTS_GEN_W_P-1:0] GEN_C = TXTS_GEN_W_P'(1);

  //! destination address and EtherType of gPTP (IEEE 802.1AS-2020 11.3.4, Table 11-3)
  localparam logic [47:0] DA_GPTP_C = 48'h01_80_C2_00_00_0E;
  localparam logic [15:0] ET_GPTP_C = 16'h88F7;

  //! one format string each: $error takes every later argument as a value
  if (TDATA_WIDTH_P != 64) begin : g_refuse_width
    $error("KL_gptp_tsu: TDATA_WIDTH_P=%0d; the receive side reads lanes of a 64-bit stream.", TDATA_WIDTH_P);
  end else if (FIFO_DEPTH_P < 2 || (FIFO_DEPTH_P & (FIFO_DEPTH_P - 1)) != 0) begin : g_refuse_depth
    $error("KL_gptp_tsu: FIFO_DEPTH_P=%0d is not a power of two of at least 2.", FIFO_DEPTH_P);
  end else if (DP_TICK_NS_P == 0 || ETH_TICK_NS_P == 0 || PHC_CLK_HZ_P == 0) begin : g_refuse_ticks
    $error("KL_gptp_tsu: ETH_TICK_NS_P=%0d, DP_TICK_NS_P=%0d and PHC_CLK_HZ_P=%0d must not be 0; the interval is a sum of clock periods.",
           ETH_TICK_NS_P, DP_TICK_NS_P, PHC_CLK_HZ_P);
  end else if (MII_SWITCH_P && (ETH_CYC_PER_OCTET_P != 1 || ETH_TICK_NS_P != 8)) begin : g_refuse_switch
    $error("KL_gptp_tsu: MII_SWITCH_P switches a GMII bus (one 8 ns clock an octet) to MII and back; ETH_CYC_PER_OCTET_P=%0d at ETH_TICK_NS_P=%0d is another shape.",
           ETH_CYC_PER_OCTET_P, ETH_TICK_NS_P);
  end else if ((longint'(PHC_INCR_NOM_C) >> 24) != longint'(DP_TICK_NS_P) || PHC_ADJ_MAX_C == 0) begin : g_refuse_phc
    $error("KL_gptp_tsu: DP_TICK_NS_P=%0d at PHC_CLK_HZ_P=%0d gives no step or no range for the PHC's correction, so every time would be refused.",
           DP_TICK_NS_P, PHC_CLK_HZ_P);
  end

`ifndef SYNTHESIS
  always_ff @(posedge clk_i) begin : one_reset
    if (rst_n !== obs_dp_rst_n)
      $error("KL_gptp_tsu: rst_n and the observer's dp_rst_n differ; they must be one signal.");
  end : one_reset

  // The need is one period of the MAC's clock, 40 ns with MII. 8 clocks are 160 ns at 20 ns and 80 ns at 10 ns
  localparam int unsigned RST_BOTH_CYC_C = 8;
  logic       was_rst_r;    //! rst_n was low in the last clock
  logic       owed_r;       //! the MAC side has not yet had its part of this reset
  logic [3:0] both_r;       //! the clocks of the MAC side's reset since both were on
  always_ff @(posedge clk_i) begin : mac_side_too
    was_rst_r <= !rst_n;
    if (!rst_n && was_rst_r !== 1'b1) begin
      owed_r <= 1'b1;
      both_r <= {3'b0, !obs_eth_rst_n};
    end else if (owed_r === 1'b1) begin
      if (rst_n && (obs_eth_rst_n || both_r == 4'd0))
        $error("KL_gptp_tsu: a reset by rst_n must reset the observer's MAC side too, for %0d clocks; without that its crossing can stand still for ever.",
               RST_BOTH_CYC_C);
      both_r <= obs_eth_rst_n ? 4'd0 : both_r + 4'd1;
      if (!obs_eth_rst_n && both_r == 4'(RST_BOTH_CYC_C - 1)) owed_r <= 1'b0;
    end
  end : mac_side_too
`endif

  //! the values for the speed in use
  logic                      mii_w;
  logic [TXTS_DELTA_W_P-1:0] delta_exp_w;
  logic [63:0]               net_ns_w;
  assign mii_w       = MII_SWITCH_P && mii_i;
  assign delta_exp_w = mii_w ? TXTS_DELTA_W_P'(2 * TXTS_DELTA_EXP_P) : TXTS_DELTA_W_P'(TXTS_DELTA_EXP_P);
  assign net_ns_w    = mii_w ? 64'(TXTS_NET_MII_NS_C) : 64'(TXTS_NET_NS_C);

  // ---- receive ----
  logic beat_w;
  assign beat_w = rx_tvalid_i & rx_tready_i;

  logic        rx_first_r;    //! the next beat is the first of a frame
  logic        rx_second_r;   //! the next beat is the second of a frame
  logic        rx_cand_r;     //! it looks like an event message so far
  logic        rx_elig_w;     //! the PHC ran evenly since the frame's first symbol
  //! beat 0 has the destination address in lanes 0 to 5
  logic [47:0] da_w;
  assign da_w = {rx_tdata_i[7:0], rx_tdata_i[15:8], rx_tdata_i[23:16],
                 rx_tdata_i[31:24], rx_tdata_i[39:32], rx_tdata_i[47:40]};
  //! beat 1 has the EtherType in lanes 4 and 5, majorSdoId and messageType in lane 6
  logic event_hdr_w;
  assign event_hdr_w = ({rx_tdata_i[39:32], rx_tdata_i[47:40]} == ET_GPTP_C) &&
                       (rx_tdata_i[55:52] == 4'h1) && (rx_tdata_i[51:50] == 2'b00);

  always_ff @(posedge clk_i) begin : receive
    if (!rst_n) begin
      rx_first_r    <= 1'b1;
      rx_second_r   <= 1'b0;
      rx_cand_r     <= 1'b0;
      rx_stamp_ns_o <= 64'd0;
      rx_ok_o       <= 1'b0;
    end else if (beat_w) begin
      rx_first_r  <= rx_tlast_i;
      rx_second_r <= rx_first_r & ~rx_tlast_i;
      if (rx_first_r) begin
        rx_stamp_ns_o <= phc_ns_i - (mii_w ? 64'(INGRESS_LAT_MII_NS_P) : 64'(INGRESS_LAT_NS_P));
        rx_ok_o       <= rx_elig_w;
        rx_cand_r     <= (da_w == DA_GPTP_C) & ~rx_tlast_i;
      end else if (rx_second_r) begin
        rx_cand_r <= rx_cand_r & event_hdr_w;
      end
    end
  end : receive

  assign rx_event_o = rx_cand_r & ~rx_first_r & ~rx_second_r & beat_w & rx_tlast_i & ~rx_tuser_i;

  // ---- did the PHC run evenly? As in KL_gptp_txret ----
  logic [GDW_C-1:0]   phc_dirty_r;
  logic               phc_en_d_r;
  logic [31:0]        phc_incr_d_r;
  logic signed [31:0] phc_adj_d_r;
  logic signed [31:0] adj_eff_w;
  logic [31:0]        adj_abs_w;
  logic               elig_now_w, phc_chg_w;
  assign adj_eff_w  = phc_adj_eff_ns_i;
  assign adj_abs_w  = adj_eff_w[31] ? unsigned'(-adj_eff_w) : unsigned'(adj_eff_w);
  assign elig_now_w = phc_en_eff_i
                   && (phc_incr_eff_ns_i == PHC_INCR_NOM_C)
                   && (longint'(adj_abs_w) <= PHC_ADJ_MAX_C);
  assign phc_chg_w  = (phc_en_eff_i      != phc_en_d_r)
                   || (phc_incr_eff_ns_i != phc_incr_d_r)
                   || (phc_adj_eff_ns_i  != phc_adj_d_r)
                   || phc_load_eff_i || phc_adjust_eff_i;

  always_ff @(posedge clk_i) begin : phc_history
    if (!rst_n) begin
      phc_dirty_r  <= GDW_C'(RECON_GUARD_CYC_C);
      phc_en_d_r   <= 1'b0;
      phc_incr_d_r <= 32'd0;
      phc_adj_d_r  <= 32'sd0;
    end else begin
      phc_en_d_r   <= phc_en_eff_i;
      phc_incr_d_r <= phc_incr_eff_ns_i;
      phc_adj_d_r  <= phc_adj_eff_ns_i;
      if (!elig_now_w || phc_chg_w) phc_dirty_r <= GDW_C'(RECON_GUARD_CYC_C);
      else if (|phc_dirty_r)        phc_dirty_r <= phc_dirty_r - GDW_C'(1);
    end
  end : phc_history
  //! the counter goes down from RECON_GUARD_CYC_C, so this is at least RX_NEED_CYC_C clocks after the last change
  assign rx_elig_w = phc_dirty_r <= GDW_C'(RECON_GUARD_CYC_C - RX_NEED_CYC_C);

  // ---- take the report ----
  //! The report and the PHC are taken at the same edge. Another register here would make the interval a clock longer
  //! (CDC_LAT_D_CYC_P).
  logic                      cap_v_r, cap_kind_r, cap_abort_r, cap_elig_r;
  logic [TXTS_GEN_W_P-1:0]   cap_gen_r;
  logic [3:0]                cap_type_r;
  logic [15:0]               cap_seq_r;
  logic [TXTS_DELTA_W_P-1:0] cap_delta_r;
  logic [63:0]               cap_phc_r;
  always_ff @(posedge clk_i) begin : record_capture
    if (!rst_n) begin
      cap_v_r     <= 1'b0;
      cap_kind_r  <= 1'b0;
      cap_gen_r   <= '0;
      cap_type_r  <= 4'd0;
      cap_seq_r   <= 16'd0;
      cap_delta_r <= '0;
      cap_abort_r <= 1'b0;
      cap_phc_r   <= 64'd0;
      cap_elig_r  <= 1'b0;
    end else begin
      cap_v_r <= rec_valid_i;
      if (rec_valid_i) begin
        cap_elig_r  <= (phc_dirty_r == GDW_C'(0));
        cap_kind_r  <= rec_kind_i;
        cap_gen_r   <= rec_gen_i;
        cap_type_r  <= rec_type_i;
        cap_seq_r   <= rec_seq_i;
        cap_delta_r <= rec_delta_i;
        cap_abort_r <= rec_abort_i;
        cap_phc_r   <= phc_ns_i;
      end
    end
  end : record_capture

  // ---- the seal ----
  logic               settled_r;    //! the seal was asked for: what waited from before the reset has come
  logic               echo_ok_r;    //! the observer has taken the generation
  logic [SRT_W_C-1:0] seal_tmr_r;
  logic [QUIET_W_C-1:0] quiet_r;    //! not 0: a report can have waited behind the last echo
  logic               frame_rec_w, echo_rec_w;
  assign frame_rec_w = cap_v_r & ~cap_kind_r;
  assign echo_rec_w  = cap_v_r &  cap_kind_r;

  always_ff @(posedge clk_i) begin : seal_state
    if (!rst_n) begin
      settled_r  <= 1'b0;
      echo_ok_r  <= 1'b0;
      seal_req_o <= 1'b0;
      seal_tmr_r <= '0;
      quiet_r    <= '0;
    end else begin
      if (echo_rec_w)    quiet_r <= QUIET_W_C'(ECHO_QUIET_CYC_C);
      else if (|quiet_r) quiet_r <= quiet_r - QUIET_W_C'(1);
      if (seal_req_o)                          settled_r <= 1'b1;
      //! not before the request: an echo that came first would stop it, and settled_r would never come
      if (echo_rec_w && (cap_gen_r == GEN_C) && settled_r) echo_ok_r <= 1'b1;
      //! the observer had a reset
      if (frame_rec_w && (cap_gen_r != GEN_C)) echo_ok_r <= 1'b0;
      //! repeat the generation until the echo comes, low in between because the crossing takes a rising edge
      if (echo_ok_r) begin
        seal_req_o <= 1'b0;
        seal_tmr_r <= '0;
      end else if (seal_tmr_r == SRT_W_C'(SEAL_RETRY_CYC_P)) begin
        seal_req_o <= ~seal_req_o;
        seal_tmr_r <= '0;
      end else begin
        seal_tmr_r <= seal_tmr_r + SRT_W_C'(1);
      end
    end
  end : seal_state
  assign seal_gen_o = GEN_C;

  // ---- the record ----
  logic           blank_w, tx_event_w, tx_ok_w;
  gptp_tx_stamp_t tx_rec_w;
  //! zeros from the reset of the crossing: a frame's report has the full delta, or abort
  assign blank_w    = ~cap_abort_r & (cap_delta_r == '0);
  assign tx_event_w = frame_rec_w && settled_r && !blank_w && (cap_type_r[3:2] == 2'b00);
  assign tx_ok_w    = echo_ok_r && !(|quiet_r) && (cap_gen_r == GEN_C) && !cap_abort_r && cap_elig_r &&
                      (cap_delta_r == delta_exp_w);
  //! modulo 2^64, like the PHC
  assign tx_rec_w   = '{missed: missed_r, ok: tx_ok_w, msg_type: cap_type_r, sequence_id: cap_seq_r,
                        stamp_ns: tx_ok_w ? (cap_phc_r - net_ns_w) : 64'd0};

  // ---- the queue ----
  //! Distributed RAM. A reset does not clear it, because a place is only read after it was written.
  (* ram_style = "distributed" *) gptp_tx_stamp_t queue_r [0:FIFO_DEPTH_P-1];
  logic [PTR_W_C:0] wr_r, rd_r;
  logic             full_w, take_w, push_w;
  logic             missed_r;    //! a record has been dropped since the last one that found a place
  assign full_w = (wr_r - rd_r) == (PTR_W_C+1)'(FIFO_DEPTH_P);
  assign take_w = tx_valid_o & tx_take_i;
  assign push_w = tx_event_w & (~full_w | take_w);

  always_ff @(posedge clk_i) begin : queue_ram
    if (rst_n && push_w) queue_r[wr_r[PTR_W_C-1:0]] <= tx_rec_w;
  end : queue_ram

  always_ff @(posedge clk_i) begin : queue_state
    if (!rst_n) begin
      wr_r       <= '0;
      rd_r       <= '0;
      dbg_drop_o <= 16'd0;
      dbg_lost_o <= 16'd0;
      missed_r   <= 1'b0;
    end else begin
      if (tx_event_w)            missed_r   <= ~push_w;
      if (tx_event_w & ~push_w)  dbg_drop_o <= dbg_drop_o + 16'd1;
      if (push_w)                wr_r       <= wr_r + (PTR_W_C+1)'(1);
      if (take_w)                rd_r       <= rd_r + (PTR_W_C+1)'(1);
      if (tx_event_w & ~tx_ok_w) dbg_lost_o <= dbg_lost_o + 16'd1;
    end
  end : queue_state

  assign tx_valid_o = (wr_r != rd_r);
  assign tx_stamp_o = queue_r[rd_r[PTR_W_C-1:0]];

  logic unused_w;
  assign unused_w = ^{rec_oidx_i, seal_ack_i, rx_tdata_i[63:56], rx_tdata_i[49:48]};

endmodule : KL_gptp_tsu

`default_nettype wire
