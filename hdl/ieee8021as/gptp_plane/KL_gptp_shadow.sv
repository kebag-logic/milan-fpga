/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
/*
 * KL_gptp_shadow: connects the gPTP processor (KL_gptp_engine, a submodule) to the datapath.
 *
 *   receive    copies the gPTP frames (EtherType 0x88F7) out of the MAC's stream and feeds them to the engine byte by
 *              byte, each with the time at which its first beat came
 *   send       packs the engine's bytes into words and gives the MAC whole frames
 *   send time  the engine asks when a frame left. KL_gptp_txticket notes each frame the engine sends,
 *              KL_gptp_gmii_launch, beside the MAC, reports each frame that left, and KL_gptp_txret joins the two in
 *              order and computes the time
 *   clock      passes the engine's corrections on to timestamp_counter
 *   publish    all values for the registers and the protocol processor change in one clock
 *
 * The received stream cannot be stopped, so a frame without room is dropped whole and counted.
 * How it works: docs/design/GPTP_PLANE.md.
 */
`default_nettype none

module KL_gptp_shadow #(
    parameter int unsigned TDATA_WIDTH_P   = 64,
    parameter int unsigned CLK_HZ_P        = 100_000_000,
    parameter string       UCODE_HEX_P     = "gptp_ucode.hex",
    parameter int unsigned RX_FIFO_BYTES_P = 2048,
    parameter int unsigned TX_FIFO_BYTES_P = 2048,
    parameter int unsigned TS_FIFO_LOG2_P  = 5,
    //! frames that may be on their way at once: the depth of the ledger and of the result queue
    parameter int unsigned TXTS_CAP_N_P    = 8,
    parameter int unsigned MAND_RSV_C      = 4,
    parameter int unsigned TXTS_OIDX_W_P   = 12,
    parameter int unsigned TXTS_GEN_W_P    = 4,
    parameter int unsigned TXTS_DELTA_W_P  = 8,
    //! period of the transmit clock at the observer, ns: 8 for GMII at 1 Gb/s, 40 for MII at 100 Mb/s. The physical
    //! calibration at 100 Mb/s is open (#583)
    parameter int unsigned ETH_TICK_NS_P   = 8,
    //! transmit clocks for one octet at the observer: 1 on GMII, 2 on MII
    parameter int unsigned ETH_CYC_PER_OCTET_P = 1,
    //! ns that the PHC advances in one clock of this module; 0 takes it from CLK_HZ_P. A bench whose counter runs at
    //! another rate gives it here
    parameter int unsigned PHC_TICK_NS_P   = 0,
    //! Latency of the board's receive and transmit path, ns (#358). The receive time is late by the first, so it is
    //! subtracted; the send time is early by the second, so it is added. They are applied here only: the registers
    //! PTP_INGRESS_LAT and PTP_EGRESS_LAT (0x540, 0x544) only read back what was written
    parameter int unsigned INGRESS_LAT_NS_P = 0,
    parameter int unsigned EGRESS_LAT_NS_P  = 0,
    //! 1: the MAC runs GMII or MII by the speed of the link (#1032), mii_i says which, and with MII the two latencies
    //! below apply. 0: mii_i is not read
    parameter bit          MII_SWITCH_P        = 1'b0,
    parameter int unsigned INGRESS_LAT_MII_NS_P = 0,
    parameter int unsigned EGRESS_LAT_MII_NS_P  = 0
) (
    input  wire clk_i,                    //! axis_clk
    input  wire rst_n,                    //! active-low reset
    //! the bus runs MII now; in this clock's domain
    input  wire mii_i,

    //! ---- the MAC's received stream, only read: a beat counts when tvalid and tready are 1 (#65) ----
    input  wire [TDATA_WIDTH_P-1:0]   rx_tdata_i,   //! little lane order
    input  wire [TDATA_WIDTH_P/8-1:0] rx_tkeep_i,  //! per-lane byte enables
    input  wire                       rx_tvalid_i, //! the tap's valid
    input  wire                       rx_tready_i, //! the consumer's ready
    input  wire                       rx_tlast_i,  //! last beat of a frame
    input  wire                       rx_tuser_i,  //! with the last beat: the frame is bad (wrong FCS or too short)

    //! live PHC value for ingress timestamp capture
    input  wire [63:0] phc_ns_i,

    //! ---- what the PHC did ----
    //! The counter's own controls, behind its synchronizers. A send time is computed back over a short interval, and
    //! that is right only if the rate held in it. The registers and phc_adj_o change earlier than the counter does
    input  wire        phc_en_eff_i,
    input  wire [31:0] phc_incr_eff_ns_i,    //! Q8.24 nominal step, ns
    input  wire signed [31:0] phc_adj_eff_ns_i, //! Q8.24 signed addend, ns
    input  wire        phc_load_eff_i,       //! settime applied here
    input  wire        phc_adjust_eff_i,     //! adjtime applied here

    //! ---- corrections of the PHC: a rate that stays, a step of the phase as a pulse ----
    output logic signed [31:0] phc_adj_o,
    output logic               phc_step_we_o,
    output logic        [63:0] phc_step_o,
    //! the engine slews. It rises before the new rate and falls one clock before phc_adj_o has the rate that ends it.
    //! A consumer adds that clock and the delay of its own pipeline
    output wire                phc_slew_active_o,

    //! ---- frames to send, given out whole ----
    output wire [TDATA_WIDTH_P-1:0]   tx_tdata_o,
    output wire [TDATA_WIDTH_P/8-1:0] tx_tkeep_o,
    output wire                       tx_tvalid_o,
    output wire                       tx_tlast_o,
    input  wire                       tx_tready_i,

    //! ---- reports of KL_gptp_gmii_launch, one for each frame that left the MAC, in this clock's domain ----
    input  wire                      rec_valid_i,
    input  wire                      rec_kind_i,    //! 0 = frame, 1 = echo
    input  wire [TXTS_OIDX_W_P-1:0]  rec_oidx_i,   //! observer position
    input  wire  [TXTS_GEN_W_P-1:0]  rec_gen_i,    //! adopted generation
    input  wire                [3:0] rec_type_i,   //! messageType, a nibble
    input  wire               [15:0] rec_seq_i,    //! the frame's sequenceId
    input  wire [TXTS_DELTA_W_P-1:0] rec_delta_i,  //! measured cycle distance
    input  wire                      rec_abort_i,  //! no measurement here

    //! ---- a new generation for the observer ----
    //! only the echo says that it was taken; seal_ack_i does not
    output wire                     seal_req_o,
    output wire [TXTS_GEN_W_P-1:0]  seal_gen_o,
    input  wire                     seal_ack_i,

    //! resets of the MAC by the link guard; a rising edge of either raises a barrier (KL_gptp_txret)
    input  wire mac_reinit_i,
    input  wire mac_eth_rst_i,
    //! the guard's recovery episode, and a request for one. The resets above look the same in a completed and in an
    //! aborted episode, and only a completed one has destroyed the frames in the MAC
    input  wire epi_start_i,
    input  wire epi_done_i,
    input  wire epi_busy_i,
    input  wire epi_dis_i,
    output wire recov_req_o,

    //! portEnabled (802.1AS-2011 10.2.4.11): the link is up and the port is enabled, in this clock's domain. While it
    //! is 0 the engine starts no frame; one that has started is finished ("Port enable" in GPTP_PLANE.md)
    input  wire port_enabled_i,

    //! ---- published values; they change together, with pub_commit_o ----
    output logic [63:0] pub_gm_id_o,
    output logic [63:0] pub_parent_id_o,
    output logic [31:0] pub_flags_o,      //! b0 present, b1 gm, b2 asCap, b3 sync
    output logic [31:0] pub_pdelay_ns_o,
    output logic [31:0] pub_offset_ns_o,      //! local time minus the grandmaster's, ns, signed; before the correction
    output logic [63:0] pub_offset_time_ns_o, //! the PHC when pub_offset_ns_o was published; it stands while no Sync is used
    output logic [63:0] pub_annq_o,
    output logic  [3:0] pub_path_count_o, //! pathTrace entries published, 0..8
    output logic [8*64-1:0] pub_path_o,   //! pathTrace entries 0..7, entry k at 64*k
    output logic  [3:0] pub_path_gen_o,  //! counts the changes of the path
    output logic        pub_commit_o,
    //! 1 in the clock before a new grandmaster or a loss of synchronization shows on the outputs above
    output wire         pub_disc_o,

    //! diagnostics
    output logic [15:0] dbg_tap_drop_o,   //! frames lost at the tap FIFO
    output logic [15:0] dbg_rx_drop_o,    //! frames the parser refused
    output logic [15:0] dbg_ev_drop_o,    //! events lost at the queue
    output logic        dbg_busy_o,
    output wire  [63:0] dbg_rx_ts_o,      //! the ts entry feeding the engine
    output wire         dbg_tspush_v_o,   //! bench probes: side-FIFO push
    output wire  [63:0] dbg_tspush_o,
    output wire         dbg_tspop_v_o,    //! side-FIFO pop (engine sof)
    output wire  [15:0] dbg_txts_lost_o,  //! egress results retired without
                                          //! a measurement, wrapping
    output wire  [15:0] dbg_txts_disc_o,  //! launch records discarded
    output wire  [15:0] dbg_txts_barr_o,  //! barriers raised
    output wire  [15:0] dbg_txts_stall_o, //! head-entry age expiries
    output wire  [15:0] dbg_txts_phcl_o,  //! results refused by the PHC
                                          //! history guard
    output wire   [7:0] dbg_txts_dirt_cyc_o, //! eligible cycles still owed
    output wire  [15:0] dbg_txts_state_o, //! seal, echo, generation, depths
    output logic [15:0] dbg_txts_torn_o   //! frames the fence tore and this
                                          //! plane discarded locally
);

  localparam int unsigned KEEP_W_C = TDATA_WIDTH_P / 8;
  localparam logic [15:0] ET_GPTP_C = 16'h88F7;

  //! The two FIFOs keep no byte enables, so a word of 64 bits fits in a block RAM of 72 (#640). Receive keeps the lane
  //! of the last byte, which is all the serializer needs, and send the number of bytes, which are always the first
  //! ones.
  localparam int unsigned LANE_W_C = 3;  //! ser_idx_r's width
  localparam int unsigned CNT_W_C  = 4;
  localparam int unsigned RX_FIFO_BEATS_C = RX_FIFO_BYTES_P / KEEP_W_C;
  localparam int unsigned TX_FIFO_BEATS_C = TX_FIFO_BYTES_P / KEEP_W_C;

  //! width of a count of frames, the same in all modules here
  localparam int unsigned OCC_W_C = $clog2(TXTS_CAP_N_P + 1) + 1;
  //! what the PHC advances in a clock, ns
  localparam int unsigned DP_TICK_NS_C =
      (PHC_TICK_NS_P != 0) ? PHC_TICK_NS_P : 1_000_000_000 / CLK_HZ_P;

  //! words in the send FIFO; axis_fifo rounds its depth up to a power of two
  localparam int unsigned TXF_BEATS_C =
      2 ** $clog2(TX_FIFO_BYTES_P / KEEP_W_C);
  //! the longest frame in words; the engine's package has the limit
  localparam int unsigned PLANE_BEATS_C =
      (gptp_ucpu_pkg::TXSLOT_BYTES_C + KEEP_W_C - 1) / KEEP_W_C;

  //! one format string each: $error takes every later argument as a value
  if ((KEEP_W_C < 1) || (KEEP_W_C > (1 << LANE_W_C))) begin : g_refuse_lanes
    $error("KL_gptp_shadow: TDATA_WIDTH_P=%0d gives %0d byte lanes; the byte serializer and the frame FIFOs' lane fields cover 1 to 8 lanes.",
           TDATA_WIDTH_P, KEEP_W_C);
  end else if (TXTS_CAP_N_P * PLANE_BEATS_C > TXF_BEATS_C) begin : g_refuse_txfifo
    $error("KL_gptp_shadow: the plane transmit FIFO holds %0d beats and TXTS_CAP_N_P=%0d maximum plane frames need %0d. Admission is bounded by the ledger, not by this FIFO, so a FIFO that cannot hold the admitted frames would back-pressure the engine byte face - which stalls the very dispatch that releases the previous result.",
           TXF_BEATS_C, TXTS_CAP_N_P, TXTS_CAP_N_P * PLANE_BEATS_C);
  end else if ((PHC_TICK_NS_P == 0) && (DP_TICK_NS_C * CLK_HZ_P != 1_000_000_000))
  begin : g_refuse_tick
    $error("KL_gptp_shadow: CLK_HZ_P=%0d does not divide 1 GHz into whole nanoseconds (nearest tick %0d ns). The egress reconstruction subtracts whole ticks of this period, so a rounded tick would be a silent bias on every timestamp; state the shape through PHC_TICK_NS_P if the counter really runs at another rate.",
           CLK_HZ_P, DP_TICK_NS_C);
  end else if ((INGRESS_LAT_NS_P > 16'hFFFF) || (EGRESS_LAT_NS_P > 16'hFFFF) ||
               (INGRESS_LAT_MII_NS_P > 16'hFFFF) || (EGRESS_LAT_MII_NS_P > 16'hFFFF))
  begin : g_refuse_lat
    //! the parent shows both in one register of 16 bits each; a larger number would be applied but shown cut
    $error("KL_gptp_shadow: INGRESS_LAT_NS_P=%0d and EGRESS_LAT_NS_P=%0d must each fit 16 bits (0..65535 ns). The parent publishes both in one read-only word at that width, so a wider value would be applied and read back truncated.",
           INGRESS_LAT_NS_P, EGRESS_LAT_NS_P);
  end

  // ---- receive: find the gPTP frames ----
  logic beat_w;
  assign beat_w = rx_tvalid_i & rx_tready_i;

  //! bytes 12 and 13 of the frame are lanes 4 and 5 of its second beat
  logic [15:0] etype_w;
  assign etype_w = {rx_tdata_i[39:32], rx_tdata_i[47:40]};

  typedef enum logic [1:0] {FW_HEAD0, FW_HEAD1, FW_BODY, FW_SKIP} fw_state_e;
  fw_state_e fw_S;
  //! this frame is dropped whole: there was no room for its time when it began (#122)
  logic shed_r;

  logic                     fw_valid_w, fw_last_w, fw_user_w;
  logic [TDATA_WIDTH_P-1:0] fw_data_w;
  logic [LANE_W_C-1:0]      fw_top_w;    //! highest enabled lane
  logic                     fw_ready_w;

  //! the lane of the last byte; 0 if no byte is enabled
  always_comb begin : rx_top_lane
    fw_top_w = '0;
    for (int unsigned i = 0; i < KEEP_W_C; i++) begin
      if (rx_tkeep_i[i]) fw_top_w = LANE_W_C'(i);
    end
  end : rx_top_lane

  logic accept_w;
  assign accept_w = (etype_w == ET_GPTP_C);

  //! driven further down and declared here, before their first reader, because Vivado asks for that
  logic full_w;
  logic ff_bad_w;

  always_comb begin
    fw_valid_w = 1'b0;
    fw_data_w  = rx_tdata_i;
    fw_last_w  = rx_tlast_i;
    fw_user_w  = rx_tuser_i;               // the FIFO drops a bad frame at its last beat (#1035)
    unique case (fw_S)
      FW_HEAD0: begin
        // The EtherType comes with the next beat, so this one goes in; a frame that ends here is bad and the FIFO drops
        // it. Without room for its time nothing of the frame goes in.
        fw_valid_w = beat_w & ~full_w;
        fw_user_w  = rx_tlast_i;
      end
      FW_HEAD1: begin
        fw_valid_w = beat_w & ~shed_r;
        if (!accept_w & ~shed_r) begin
          fw_last_w = 1'b1;
          fw_user_w = 1'b1;                  // not gPTP: the FIFO drops it
        end
      end
      FW_BODY: fw_valid_w = beat_w;
      default: fw_valid_w = 1'b0;            // FW_SKIP
    endcase
  end

  //! when the frame came: the PHC now, less the board's receive latency (#358)
  logic [63:0] ts_arr_r;
  //! the PHC takes a step at the end of this clock, by the servo or by software
  logic        phc_step_eff_w;
  assign phc_step_eff_w = phc_load_eff_i | phc_adjust_eff_i;
  logic [63:0] ts_arr_corr_w;
  assign ts_arr_corr_w = phc_ns_i - ((MII_SWITCH_P && mii_i) ? 64'(INGRESS_LAT_MII_NS_P) : 64'(INGRESS_LAT_NS_P));

  always_ff @(posedge clk_i) begin
    if (!rst_n) begin
      fw_S     <= FW_HEAD0;
      ts_arr_r <= 64'd0;
      shed_r   <= 1'b0;
    end else if (beat_w) begin
      unique case (fw_S)
        FW_HEAD0: begin
          ts_arr_r <= ts_arr_corr_w;
          // a dropped frame of one beat is not counted: its EtherType never comes
          shed_r   <= full_w & ~rx_tlast_i;
          fw_S     <= rx_tlast_i ? FW_HEAD0 : FW_HEAD1;
        end
        FW_HEAD1: fw_S <= rx_tlast_i ? FW_HEAD0
                                     : ((shed_r | ~accept_w) ? FW_SKIP : FW_BODY);
        FW_BODY:  if (rx_tlast_i) fw_S <= FW_HEAD0;
        default:  if (rx_tlast_i) fw_S <= FW_HEAD0;
      endcase
    end
  end

  //! Good gPTP frames lost for want of room, counted at their last beat; one with a wrong FCS is no loss (#1035).
  //! Without room for its time a frame is shed (#122); its EtherType comes with the second beat. A full FIFO drops
  //! whole frames, stays ready and tells of it one clock after the last beat.
  logic        ff_ovf_w, last_good_r, shed_gptp_r, shed_gptp_w, drop_evt_w;
  logic [15:0] tap_drop_r;
  assign shed_gptp_w = shed_gptp_r | ((fw_S == FW_HEAD1) & shed_r & accept_w);
  assign drop_evt_w  = (ff_ovf_w & last_good_r) | (beat_w & rx_tlast_i & ~rx_tuser_i & shed_gptp_w);
  always_ff @(posedge clk_i) begin : count_drops
    if (!rst_n) {tap_drop_r, last_good_r, shed_gptp_r} <= '0;
    else begin
      last_good_r <= fw_valid_w & fw_last_w & ~fw_user_w;
      if (beat_w) shed_gptp_r <= shed_gptp_w & ~rx_tlast_i;
      if (drop_evt_w) tap_drop_r <= tap_drop_r + 16'd1;
    end
  end
  assign dbg_tap_drop_o = tap_drop_r;

  logic [TDATA_WIDTH_P-1:0] ff_data_w;
  logic [LANE_W_C-1:0]      ff_top_w;
  logic                     ff_valid_w, ff_last_w, ff_ready_w;
  logic                     ff_good_w;
  //! a delivered frame is never bad: the FIFO drops bad frames whole
  logic                     ff_user_unused_w;

  //! tuser carries {highest lane, bad}; only bit 0 judges the frame
  axis_fifo #(
    .DEPTH               (RX_FIFO_BEATS_C),
    .DATA_WIDTH          (TDATA_WIDTH_P),
    .KEEP_ENABLE         (0),
    .KEEP_WIDTH          (KEEP_W_C),
    .LAST_ENABLE         (1),
    .ID_ENABLE           (0),
    .DEST_ENABLE         (0),
    .USER_ENABLE         (1),
    .USER_WIDTH          (LANE_W_C + 1),
    .FRAME_FIFO          (1),
    .USER_BAD_FRAME_VALUE((LANE_W_C + 1)'(1)),
    .USER_BAD_FRAME_MASK ((LANE_W_C + 1)'(1)),
    .DROP_BAD_FRAME      (1),
    .DROP_OVERSIZE_FRAME (1),
    .DROP_WHEN_FULL      (1)
  ) rx_fifo (
    .clk                (clk_i),
    .rst                (~rst_n),
    .s_axis_tdata       (fw_data_w),
    .s_axis_tkeep       ('1),
    .s_axis_tvalid      (fw_valid_w),
    .s_axis_tready      (fw_ready_w),
    .s_axis_tlast       (fw_last_w),
    .s_axis_tid         ('0),
    .s_axis_tdest       ('0),
    .s_axis_tuser       ({fw_top_w, fw_user_w}),
    .m_axis_tdata       (ff_data_w),
    .m_axis_tkeep       (),
    .m_axis_tvalid     (ff_valid_w),
    .m_axis_tready      (ff_ready_w),
    .m_axis_tlast       (ff_last_w),
    .m_axis_tid         (),
    .m_axis_tdest       (),
    .m_axis_tuser       ({ff_top_w, ff_user_unused_w}),
    .status_overflow    (ff_ovf_w),
    .status_bad_frame   (ff_bad_w),
    .status_good_frame  (ff_good_w),
    .status_depth       (),
    .status_depth_commit(),
    .pause_req          (1'b0),
    .pause_ack          ()
  );

  // ---- the arrival times, one for each frame in the FIFO ----
  localparam int unsigned TSD_C = 1 << TS_FIFO_LOG2_P;
  logic [63:0] tsf_r [0:TSD_C-1];
  //! one bit more than the index, so that the difference of the two is the number of entries
  logic [TS_FIFO_LOG2_P:0] tsf_wp_r, tsf_rp_r;
  logic tsf_pop_w, tsf_take_w;
  //! without the test a pointer that passes the other would look like a full ring for ever
  assign tsf_take_w = tsf_pop_w & (tsf_wp_r != tsf_rp_r);
  //! The engine must know of each arrival time whether the PHC has stepped since (#1337). The times from before the last
  //! step are always the oldest in the ring, so their number is enough. ts_stale_r says the same of ts_arr_r.
  logic                    ts_stale_r;
  logic [TS_FIFO_LOG2_P:0] tsf_stale_r;

  //! Is there room for one more time (#122)? A time goes in when the FIFO has the whole frame, some clocks after the
  //! frame began, so frames on their way in count too. They count until the FIFO has settled them: good, bad or
  //! overflown. Counting them until their time is taken out would be wrong, since a frame that the FIFO drops never
  //! has one.
  logic fifo_enter_w, fifo_resolve_w;
  //! a frame's FIRST beat being written IS the frame entering the FIFO
  assign fifo_enter_w   = fw_valid_w & fw_ready_w & (fw_S == FW_HEAD0);
  assign fifo_resolve_w = ff_good_w | ff_bad_w | ff_ovf_w;
  //! frames on their way in; never more than TSD_C, because none enters at that number
  logic [TS_FIFO_LOG2_P:0] unres_r;
  //! The difference is taken in a net as wide as the pointers. Inside the wider sum it would be computed at the width
  //! of the sum, and be wrong whenever only one pointer has wrapped.
  logic [TS_FIFO_LOG2_P:0]   ring_occ_w;
  logic [TS_FIFO_LOG2_P+1:0] occ_w;
  assign ring_occ_w = tsf_wp_r - tsf_rp_r;
  assign occ_w  = {1'b0, ring_occ_w} + {1'b0, unres_r};
  //! A frame that the FIFO refuses gives its place back in the cycle in which the FIFO says so. The next frame can begin
  //! in that cycle, and must not be shed because of one that is dropped (#1035).
  assign full_w = (occ_w >= (TS_FIFO_LOG2_P+2)'(TSD_C)) & ~(ff_bad_w | ff_ovf_w);

  always_ff @(posedge clk_i) begin
    if (!rst_n) begin
      tsf_wp_r <= '0;
      tsf_rp_r <= '0;
      unres_r  <= '0;
      {ts_stale_r, tsf_stale_r} <= '0;
    end else begin
      if (phc_step_eff_w | (beat_w & (fw_S == FW_HEAD0))) ts_stale_r <= phc_step_eff_w;
      if (phc_step_eff_w | (ff_good_w & ts_stale_r))
        tsf_stale_r <= ring_occ_w + (TS_FIFO_LOG2_P+1)'(ff_good_w) - (TS_FIFO_LOG2_P+1)'(tsf_take_w);
      else if (tsf_take_w & (|tsf_stale_r)) tsf_stale_r <= tsf_stale_r - 1'b1;
      if (ff_good_w) begin
        tsf_r[tsf_wp_r[TS_FIFO_LOG2_P-1:0]] <= ts_arr_r;
        tsf_wp_r                            <= tsf_wp_r + 1'b1;
      end
      if (tsf_take_w) tsf_rp_r <= tsf_rp_r + 1'b1;
      if (fifo_enter_w & ~fifo_resolve_w) begin
        if (~&unres_r) unres_r <= unres_r + 1'b1;
      end else if (~fifo_enter_w & fifo_resolve_w) begin
        if (|unres_r)  unres_r <= unres_r - 1'b1;
      end
    end
  end

  logic [63:0] rx_ts_w;
  assign rx_ts_w = tsf_r[tsf_rp_r[TS_FIFO_LOG2_P-1:0]];
  assign dbg_rx_ts_o = rx_ts_w;
  assign dbg_tspush_v_o = ff_good_w;
  assign dbg_tspush_o   = ts_arr_r;
  assign dbg_tspop_v_o  = tsf_pop_w;

  // ---- bytes to the engine, one word after the other; the first byte takes the arrival time out ----
  logic [TDATA_WIDTH_P-1:0] ser_data_r;
  logic [LANE_W_C-1:0]      ser_top_r;   //! the word's highest enabled lane
  logic                     ser_last_r, ser_busy_r, ser_sof_r;
  logic [2:0]               ser_idx_r;

  logic [2:0] ser_top_w;
  assign ser_top_w = ser_top_r;

  assign ff_ready_w = ~ser_busy_r;

  logic       eng_rx_valid_w, eng_rx_sof_w, eng_rx_eof_w;
  logic [7:0] eng_rx_data_w;
  assign eng_rx_valid_w = ser_busy_r;
  assign eng_rx_data_w  = ser_data_r[8*ser_idx_r +: 8];
  assign eng_rx_sof_w   = ser_busy_r & ser_sof_r & (ser_idx_r == 3'd0);
  assign eng_rx_eof_w   = ser_busy_r & ser_last_r & (ser_idx_r == ser_top_w);

  assign tsf_pop_w = eng_rx_valid_w & eng_rx_sof_w;

  always_ff @(posedge clk_i) begin
    if (!rst_n) begin
      ser_busy_r <= 1'b0;
      ser_idx_r  <= 3'd0;
      ser_data_r <= '0;
      ser_top_r  <= '0;
      ser_last_r <= 1'b0;
      ser_sof_r  <= 1'b1;
    end else if (!ser_busy_r) begin
      if (ff_valid_w) begin
        ser_data_r <= ff_data_w;
        ser_top_r  <= ff_top_w;
        ser_last_r <= ff_last_w;
        ser_idx_r  <= 3'd0;
        ser_busy_r <= 1'b1;
      end
    end else begin
      if (ser_idx_r == ser_top_w) begin
        ser_busy_r <= 1'b0;
        ser_sof_r  <= ser_last_r;      // next word starts a frame iff eof
      end else begin
        ser_idx_r <= ser_idx_r + 3'd1;
        if (ser_idx_r == 3'd0) ser_sof_r <= 1'b0;
      end
    end
  end

  // ---- the engine ----
  logic       eng_tx_valid_w, eng_tx_sof_w, eng_tx_eof_w, eng_tx_ready_w;
  logic [7:0] eng_tx_data_w;
  logic       adj_we_w;
  //! the send times, from KL_gptp_txret below
  logic        eng_txts_valid_w, eng_txts_ready_w, eng_txts_ok_w;
  logic [63:0] eng_txts_ns_w;
  logic [15:0] eng_txts_seq_w;
  logic  [3:0] eng_txts_type_w;
  logic [TXTS_GEN_W_P-1:0] eng_txts_gen_w;
  logic        eng_tx_credit_w;
  logic [31:0] adj_val_w;
  logic [63:0] pub_gm_raw_w, pub_parent_raw_w, pub_annq_raw_w;
  logic [31:0] pub_flags_raw_w, pub_pdelay_raw_w, pub_offset_raw_w;
  logic  [3:0] pub_path_count_raw_w;
  logic [8*64-1:0] pub_path_raw_w;
  logic        pub_commit_raw_w;

  //! The path to the grandmaster. Without a grandmaster there is none; with one it is the engine's. The engine keeps
  //! the last path while Announce messages come without one (802.1AS-2011 10.3.10.2.1 d)), so grandmaster and path
  //! change independently, and pub_path_gen_o counts only changes of the path.
  logic [3:0] pub_path_count_next_w;
  logic [8*64-1:0] pub_path_next_w;
  always_comb begin : canonical_public_path
    pub_path_count_next_w = 4'd0;
    pub_path_next_w       = '0;
    if (|pub_gm_raw_w) begin
      //! at most eight entries, and zero past the count, so that a change of unused bytes is no change of the path
      pub_path_count_next_w = (pub_path_count_raw_w > 4'd8) ? 4'd8
          : pub_path_count_raw_w;
      for (int unsigned pk = 0; pk < 8; pk++) begin
        if (4'(pk + 1) <= pub_path_count_next_w)
          pub_path_next_w[64*pk +: 64] = pub_path_raw_w[64*pk +: 64];
      end
    end
  end : canonical_public_path
  wire pub_path_changed_w = (pub_path_count_next_w != pub_path_count_o)
      || (pub_path_next_w != pub_path_o);

  //! AVTP talkers have to mark their time uncertain from this clock on, one clock before the outputs below change.
  //! Other changes are no break of the time.
  assign pub_disc_o = pub_commit_raw_w &&
                      ((pub_gm_raw_w != pub_gm_id_o) ||
                       (pub_flags_o[3] && !pub_flags_raw_w[3]));

  KL_gptp_engine #(
      .UCODE_HEX_P (UCODE_HEX_P),
      .CLK_HZ_P    (CLK_HZ_P)
  ) u_engine (
      .clk_i              (clk_i),
      .rst_n              (rst_n),
      .rx_valid_i         (eng_rx_valid_w),
      .rx_data_i          (eng_rx_data_w),
      .rx_sof_i           (eng_rx_sof_w),
      .rx_eof_i           (eng_rx_eof_w),
      .rx_err_i           (1'b0),
      .rx_ts_i            (rx_ts_w),
      .rx_ts_stale_i      (|tsf_stale_r),
      .tx_valid_o         (eng_tx_valid_w),
      .tx_data_o          (eng_tx_data_w),
      .tx_sof_o           (eng_tx_sof_w),
      .tx_eof_o           (eng_tx_eof_w),
      .tx_ready_i         (eng_tx_ready_w),
      .txts_valid_i       (eng_txts_valid_w),
      .txts_ready_o       (eng_txts_ready_w),
      .txts_ns_i          (eng_txts_ns_w),
      .txts_seq_i         (eng_txts_seq_w),
      .txts_type_i        (eng_txts_type_w),
      .txts_ok_i          (eng_txts_ok_w),
      .txts_gen_i         (eng_txts_gen_w),
      .tx_credit_i        (eng_tx_credit_w),
      .port_enabled_i     (port_enabled_i),
      .phc_addend_we_o    (adj_we_w),
      .phc_addend_o       (adj_val_w),
      .phc_step_we_o      (phc_step_we_o),
      .phc_step_eff_i     (phc_step_eff_w),
      .phc_step_o         (phc_step_o),
      .phc_slew_active_o  (phc_slew_active_o),
      .pub_gm_id_o        (pub_gm_raw_w),
      .pub_parent_id_o    (pub_parent_raw_w),
      .pub_flags_o        (pub_flags_raw_w),
      .pub_pdelay_ns_o    (pub_pdelay_raw_w),
      .pub_offset_o       (pub_offset_raw_w),
      .pub_annq_o         (pub_annq_raw_w),
      .pub_path_count_o   (pub_path_count_raw_w),
      .pub_path_o         (pub_path_raw_w),
      .pub_commit_o       (pub_commit_raw_w),
      .eff_nvm_stb_o      (),
      .eff_nvm_mark_o     (),
      .eff_notify_stb_o   (),
      .eff_notify_class_o (),
      .dbg_rx_drop_o      (dbg_rx_drop_o),
      .dbg_ev_drop_o      (dbg_ev_drop_o),
      .dbg_busy_o         (dbg_busy_o),
      .dbg_status_o       ()
  );

  //! The engine writes a rate for each Sync and Follow_Up that it uses as a slave, and one when it becomes grandmaster.
  //! So a commit after a rate, not as grandmaster, brings a new offset (#1007). Other commits repeat the last one.
  logic rate_written_r;
  always_ff @(posedge clk_i) begin : offset_time
    if (!rst_n) begin
      rate_written_r    <= 1'b0;
      pub_offset_time_ns_o <= '0;
    end else begin
      if (adj_we_w)              rate_written_r <= 1'b1;
      else if (pub_commit_raw_w) rate_written_r <= 1'b0;
      if (pub_commit_raw_w && rate_written_r && !pub_flags_raw_w[1]) pub_offset_time_ns_o <= phc_ns_i;
    end
  end : offset_time

  //! the engine changes its words one after the other and ends with a commit; only then they go out, all together
  always_ff @(posedge clk_i) begin : publication_commit
    if (!rst_n) begin
      pub_gm_id_o     <= '0;
      pub_parent_id_o <= '0;
      pub_flags_o     <= '0;
      pub_pdelay_ns_o <= '0;
      pub_offset_ns_o <= '0;
      pub_annq_o      <= '0;
      pub_path_count_o <= '0;
      pub_path_o       <= '0;
      pub_path_gen_o   <= '0;
      pub_commit_o    <= 1'b0;
    end else begin
      pub_commit_o <= pub_commit_raw_w;
      if (pub_commit_raw_w) begin
        pub_gm_id_o     <= pub_gm_raw_w;
        pub_parent_id_o <= pub_parent_raw_w;
        pub_flags_o     <= pub_flags_raw_w;
        // The engine's delay is signed, and a little below 0 is noise. The register and GET_AVB_INFO carry it unsigned,
        // where -1 ns would read as 4.29 s, so it is cut at 0.
        pub_pdelay_ns_o <= pub_pdelay_raw_w[31] ? 32'd0
                                                : pub_pdelay_raw_w;
        pub_offset_ns_o <= pub_offset_raw_w;
        pub_annq_o      <= pub_annq_raw_w;
        pub_path_count_o <= pub_path_count_next_w;
        pub_path_o       <= pub_path_next_w;
        if (pub_path_changed_w)
          pub_path_gen_o <= pub_path_gen_o + 4'd1;
      end
    end
  end : publication_commit

  //! the engine gives a new rate as a pulse, the counter takes a level
  always_ff @(posedge clk_i) begin : adj_latch
    if (!rst_n)        phc_adj_o <= '0;
    else if (adj_we_w) phc_adj_o <= $signed(adj_val_w);
  end

  // ---- send: bytes into words ----
  logic [TDATA_WIDTH_P-1:0] gb_data_r;
  logic [2:0]               gb_idx_r;

  logic                     gbo_valid_w, gbo_last_w, gbo_ready_w;
  logic [TDATA_WIDTH_P-1:0] gbo_data_w;
  logic [CNT_W_C-1:0]       gbo_cnt_w;

  //! a byte is taken while the finished word is free or goes into the FIFO; the FIFO gives out whole frames only
  assign eng_tx_ready_w = gbo_ready_w | ~gbo_valid_w;

  logic beat_full_w, tx_byte_w;
  assign tx_byte_w   = eng_tx_valid_w & eng_tx_ready_w;
  assign beat_full_w = tx_byte_w & ((gb_idx_r == 3'd7) | eng_tx_eof_w);

  //! the finished word
  logic                     st_valid_r, st_last_r;
  logic [TDATA_WIDTH_P-1:0] st_data_r;
  //! the number of its bytes, always from lane 0 on
  logic [CNT_W_C-1:0]       st_cnt_r;

  assign gbo_valid_w = st_valid_r;
  assign gbo_data_w  = st_data_r;
  assign gbo_cnt_w   = st_cnt_r;
  assign gbo_last_w  = st_last_r;

  always_ff @(posedge clk_i) begin
    if (!rst_n) begin
      gb_data_r  <= '0;
      gb_idx_r   <= 3'd0;
      st_valid_r <= 1'b0;
      st_data_r  <= '0;
      st_cnt_r   <= '0;
      st_last_r  <= 1'b0;
    end else begin
      if (st_valid_r && gbo_ready_w) st_valid_r <= 1'b0;
      if (tx_byte_w) begin
        gb_data_r[8*gb_idx_r +: 8] <= eng_tx_data_w;
        if ((gb_idx_r == 3'd7) || eng_tx_eof_w) begin
          st_data_r  <= gb_data_r;
          st_data_r[8*gb_idx_r +: 8] <= eng_tx_data_w;
          st_cnt_r   <= CNT_W_C'(gb_idx_r) + CNT_W_C'(1);
          st_last_r  <= eng_tx_eof_w;
          st_valid_r <= 1'b1;
          gb_idx_r   <= 3'd0;
        end else begin
          gb_idx_r <= gb_idx_r + 3'd1;
        end
      end
    end
  end

  logic txf_out_last_w, txf_out_valid_w, txf_out_ready_w;
  logic [CNT_W_C-1:0] txf_cnt_w;

  //! tuser is the number of bytes; tkeep is made from it below
  axis_fifo #(
    .DEPTH               (TX_FIFO_BEATS_C),
    .DATA_WIDTH          (TDATA_WIDTH_P),
    .KEEP_ENABLE         (0),
    .KEEP_WIDTH          (KEEP_W_C),
    .LAST_ENABLE         (1),
    .ID_ENABLE           (0),
    .DEST_ENABLE         (0),
    .USER_ENABLE         (1),
    .USER_WIDTH          (CNT_W_C),
    .FRAME_FIFO          (1),
    .DROP_BAD_FRAME      (0),
    .DROP_OVERSIZE_FRAME (0),
    .DROP_WHEN_FULL      (0)
  ) tx_fifo (
    .clk                (clk_i),
    .rst                (~rst_n),
    .s_axis_tdata       (gbo_data_w),
    .s_axis_tkeep       ('1),
    .s_axis_tvalid      (gbo_valid_w),
    .s_axis_tready      (gbo_ready_w),
    .s_axis_tlast       (gbo_last_w),
    .s_axis_tid         ('0),
    .s_axis_tdest       ('0),
    .s_axis_tuser       (gbo_cnt_w),
    .m_axis_tdata       (tx_tdata_o),
    .m_axis_tkeep       (),
    .m_axis_tvalid      (txf_out_valid_w),
    //! the fence decides, not only tx_tready_i
    .m_axis_tready      (txf_out_ready_w),
    .m_axis_tlast       (txf_out_last_w),
    .m_axis_tid         (),
    .m_axis_tdest       (),
    .m_axis_tuser       (txf_cnt_w),
    .status_overflow    (),
    .status_bad_frame   (),
    .status_good_frame  (),
    .status_depth       (),
    .status_depth_commit(),
    .pause_req          (1'b0),
    .pause_ack          ()
  );

  //! byte enables from the number of bytes
  logic [KEEP_W_C-1:0] txf_keep_w;
  always_comb begin : tx_keep_decode
    for (int unsigned i = 0; i < KEEP_W_C; i++)
      txf_keep_w[i] = (CNT_W_C'(i) < txf_cnt_w);
  end : tx_keep_decode
  assign tx_tkeep_o = txf_keep_w;

  //! the next beat begins a frame
  logic txo_sof_r;
  always_ff @(posedge clk_i) begin : lane_sof
    if (!rst_n)                                   txo_sof_r <= 1'b1;
    else if (txf_out_valid_w && txf_out_ready_w)  txo_sof_r <= txf_out_last_w;
  end : lane_sof

  // ---- the fence ----
  //! A barrier (KL_gptp_txret) gives up the frames that the MAC already has, because a recovery of the MAC destroys
  //! them. Those that are still in this module leave later. The fence draws the line between the two.
  //!
  //! Between two frames it stops the output. If a frame has begun to leave, its rest is discarded here and it counts as
  //! left: a MAC in reset may never take the rest, and its reset may be what raised the barrier.
  //!
  //! gptp_ctl_mux, behind this module, then has a frame without an end, and its watchdog closes it. What that costs is
  //! in GPTP_PLANE.md, "A torn frame" (#1152).
  typedef enum logic [1:0] {FN_OPEN, FN_DISCARD, FN_HELD} fn_state_e;
  fn_state_e fn_S;
  logic fence_held_w;
  logic egress_hold_w;

  //! After this clock the output stands between two frames. A beat can still leave in the clock in which the hold
  //! comes: a first beat then tears its frame, a last beat completes it.
  logic txo_sof_next_w;
  assign txo_sof_next_w = (txf_out_valid_w && txf_out_ready_w) ? txf_out_last_w : txo_sof_r;

  assign fence_held_w = (fn_S == FN_HELD);
  assign txf_out_ready_w = (fn_S == FN_DISCARD) ? 1'b1
                         : ((fn_S == FN_HELD)   ? 1'b0 : tx_tready_i);
  assign tx_tvalid_o = txf_out_valid_w & (fn_S == FN_OPEN);
  assign tx_tlast_o  = txf_out_last_w;

  always_ff @(posedge clk_i) begin : departure_fence
    if (!rst_n) begin
      fn_S            <= FN_OPEN;
      dbg_txts_torn_o <= 16'd0;
    end else begin
      unique case (fn_S)
        FN_OPEN: begin
          if (egress_hold_w) begin
            fn_S <= txo_sof_next_w ? FN_HELD : FN_DISCARD;
            if (!txo_sof_next_w) dbg_txts_torn_o <= dbg_txts_torn_o + 16'd1;
          end
        end
        FN_DISCARD: begin
          if (txf_out_valid_w && txf_out_last_w) fn_S <= FN_HELD;
        end
        default: begin   //! FN_HELD
          if (!egress_hold_w) fn_S <= FN_OPEN;
        end
      endcase
    end
  end : departure_fence

  // ---- frames handed to the MAC ----
  //! frames that have left and have no send time yet; a report is taken only for one of these
  logic [OCC_W_C-1:0] n_dep_r;
  logic dep_add_w, dep_take_w;
  //! a frame whose rest the fence discarded counts too
  assign dep_add_w = txf_out_valid_w & txf_out_ready_w & txf_out_last_w;

  always_ff @(posedge clk_i) begin : departures
    if (!rst_n) begin
      n_dep_r <= '0;
    end else if (dep_add_w & ~dep_take_w) begin
      n_dep_r <= n_dep_r + 1'b1;
    end else if (~dep_add_w & dep_take_w) begin
      if (|n_dep_r) n_dep_r <= n_dep_r - 1'b1;
    end
  end : departures

  // ---- the send times ----
  logic       alloc_w, alloc_tag_w;
  logic [3:0] alloc_type_w;
  logic [15:0] alloc_seq_w;
  logic [11:0] alloc_aidx_w;
  logic [OCC_W_C-1:0] outstanding_w;
  logic       res_accept_w, credit_hold_w;
  logic [15:0] dbg_alloc_ovf_w;

  KL_gptp_txticket #(
      .TXTS_CAP_N_P  (TXTS_CAP_N_P),
      .MAND_RSV_C    (MAND_RSV_C),
      .TXTS_AIDX_W_P (12)
  ) u_txticket (
      .clk_i           (clk_i),
      .rst_n           (rst_n),
      .tx_valid_i      (eng_tx_valid_w),
      .tx_ready_i      (eng_tx_ready_w),
      .tx_sof_i        (eng_tx_sof_w),
      .tx_eof_i        (eng_tx_eof_w),
      .tx_data_i       (eng_tx_data_w),
      .alloc_o         (alloc_w),
      .alloc_type_o    (alloc_type_w),
      .alloc_seq_o     (alloc_seq_w),
      .alloc_tagged_o  (alloc_tag_w),
      .alloc_aidx_o    (alloc_aidx_w),
      .res_accept_i    (res_accept_w),
      .credit_hold_i   (credit_hold_w),
      .tx_credit_o     (eng_tx_credit_w),
      .outstanding_o   (outstanding_w),
      .dbg_alloc_ovf_o (dbg_alloc_ovf_w)
  );

  KL_gptp_txret #(
      .TXTS_CAP_N_P   (TXTS_CAP_N_P),
      .TXTS_OIDX_W_P  (TXTS_OIDX_W_P),
      .TXTS_GEN_W_P   (TXTS_GEN_W_P),
      .TXTS_DELTA_W_P (TXTS_DELTA_W_P),
      .ETH_TICK_NS_P  (ETH_TICK_NS_P),
      .ETH_CYC_PER_OCTET_P(ETH_CYC_PER_OCTET_P),
      .TXTS_DELTA_EXP_P(45 * ETH_CYC_PER_OCTET_P),
      .DP_TICK_NS_P   (DP_TICK_NS_C),
      .PHC_CLK_HZ_P   (CLK_HZ_P),
      .EGRESS_LAT_NS_P(EGRESS_LAT_NS_P),
      .MII_SWITCH_P   (MII_SWITCH_P),
      .EGRESS_LAT_MII_NS_P(EGRESS_LAT_MII_NS_P)
  ) u_txret (
      .clk_i            (clk_i),
      .rst_n            (rst_n),
      .mii_i            (mii_i),
      .phc_ns_i         (phc_ns_i),
      .phc_en_eff_i     (phc_en_eff_i),
      .phc_incr_eff_ns_i   (phc_incr_eff_ns_i),
      .phc_adj_eff_ns_i    (phc_adj_eff_ns_i),
      .phc_load_eff_i   (phc_load_eff_i),
      .phc_adjust_eff_i (phc_adjust_eff_i),
      .alloc_i       (alloc_w),
      .alloc_type_i  (alloc_type_w),
      .alloc_seq_i   (alloc_seq_w),
      .alloc_tagged_i(alloc_tag_w),
      .outstanding_i (outstanding_w),
      .rec_valid_i   (rec_valid_i),
      .rec_kind_i    (rec_kind_i),
      .rec_oidx_i    (rec_oidx_i),
      .rec_gen_i     (rec_gen_i),
      .rec_type_i    (rec_type_i),
      .rec_seq_i     (rec_seq_i),
      .rec_delta_i   (rec_delta_i),
      .rec_abort_i   (rec_abort_i),
      .n_dep_i       (n_dep_r),
      .dep_take_o    (dep_take_w),
      .egress_hold_o (egress_hold_w),
      .fence_held_i  (fence_held_w),
      .seal_req_o    (seal_req_o),
      .seal_gen_o    (seal_gen_o),
      .seal_ack_i    (seal_ack_i),
      .mac_reinit_i  (mac_reinit_i),
      .mac_eth_rst_i (mac_eth_rst_i),
      .epi_start_i   (epi_start_i),
      .epi_done_i    (epi_done_i),
      .epi_busy_i    (epi_busy_i),
      .epi_dis_i     (epi_dis_i),
      .recov_req_o   (recov_req_o),
      .txts_valid_o  (eng_txts_valid_w),
      .txts_ready_i  (eng_txts_ready_w),
      .txts_ns_o     (eng_txts_ns_w),
      .txts_seq_o    (eng_txts_seq_w),
      .txts_type_o   (eng_txts_type_w),
      .txts_ok_o     (eng_txts_ok_w),
      .txts_gen_o    (eng_txts_gen_w),
      .credit_hold_o (credit_hold_w),
      .res_accept_o  (res_accept_w),
      .dbg_lost_o    (dbg_txts_lost_o),
      .dbg_disc_o    (dbg_txts_disc_o),
      .dbg_barrier_o (dbg_txts_barr_o),
      .dbg_stall_o   (dbg_txts_stall_o),
      .dbg_phc_lost_o(dbg_txts_phcl_o),
      .dbg_phc_dirty_cyc_o(dbg_txts_dirt_cyc_o),
      .dbg_state_o   (dbg_txts_state_o)
  );

  //! nothing reads alloc_aidx_w and dbg_alloc_ovf_w today
  logic unused_w;
  assign unused_w = ^{alloc_aidx_w, dbg_alloc_ovf_w, txo_sof_r};

endmodule : KL_gptp_shadow
`default_nettype wire
