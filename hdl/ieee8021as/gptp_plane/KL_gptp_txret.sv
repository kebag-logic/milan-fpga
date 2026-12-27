/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
/*
 * KL_gptp_txret: tells the gPTP engine when each of its frames left. Every frame gets exactly one answer, a time or
 * "no time", unless a reset of this module comes first.
 *
 * The ledger   KL_gptp_txticket puts an entry in for each frame, in the order of sending. KL_gptp_gmii_launch reports
 *              the frames that left the MAC, in the same order, because one FIFO path without a drop lies in between.
 *              So a report belongs to the oldest entry. Type and sequenceId only check that; two frames on their way
 *              can have the same ones.
 * The time     is the PHC at the arrival of the report, less the interval since the frame left, plus the latency of the
 *              board to the wire. GMII and MII each have their own interval and latency. Half a clock of the interval
 *              is an estimate, because the report crosses between two clocks.
 * A barrier    comes when a reset of the MAC begins or a report does not match: some frames may be lost, and nobody
 *              knows which. The module is then "sealed": a report of a frame still moves the expected position, but
 *              takes no entry from the ledger. The engine gets no credit, and the fence in KL_gptp_shadow stops the
 *              output. The frames that the MAC already has get "no time", and the seal is lifted, when all of this
 *              holds, in whatever order it comes:
 *                - the output stands, so the number of those frames is known,
 *                - the link guard has completed a recovery that began with the barrier or after it, and both resets of
 *                  the MAC are over, so those frames are destroyed,
 *                - the observer has answered the new generation with an echo, so the next number is known.
 *
 * An entry leaves the ledger only with its own report or as one of those frames, never by its age: a late frame could
 * still leave, and its report would then meet the entry of another one.
 *
 * The time is that of the first symbol after the start-of-frame delimiter (IEEE 802.1AS-2020 11.3.9).
 * The error budget is in docs/design/GPTP_PLANE.md, the clocks are in docs/litex/CLOCK_DOMAINS.md.
 */

`default_nettype none

module KL_gptp_txret #(
    //! frames that may be on their way at once
    parameter int unsigned TXTS_CAP_N_P     = 8,
    parameter int unsigned TXTS_OIDX_W_P    = 12,
    parameter int unsigned TXTS_GEN_W_P     = 4,
    parameter int unsigned TXTS_DELTA_W_P   = 8,
    //! period of the transmit clock, ns: 8 for GMII at 1 Gb/s, 40 for MII at 100 Mb/s
    parameter int unsigned ETH_TICK_NS_P    = 8,
    //! transmit clocks for one octet at the observer: 1 on GMII, 2 on MII. MII counts the octet with the second clock,
    //! so its first symbol left this many clocks less one earlier
    parameter int unsigned ETH_CYC_PER_OCTET_P = 1,
    //! period of this module's clock, ns
    parameter int unsigned DP_TICK_NS_P     = 20,
    //! transmit clocks from the last octet of sequenceId to the report in the crossing's source register
    parameter int unsigned OBS_LAT_E_CYC_P  = 2,
    //! clocks of this module from the synchronized request to the edge that takes the PHC
    parameter int unsigned CDC_LAT_D_CYC_P  = 2,
    //! delta of a whole frame, transmit clocks
    parameter int unsigned TXTS_DELTA_EXP_P = 45,
    //! clocks for which the PHC must have run evenly before a report arrives, so that the interval is right. It covers
    //! the interval and the synchronizers; a longer interval raises it (RECON_GUARD_CYC_C)
    parameter int unsigned RECON_GUARD_CYC_P = 64,
    //! largest difference of rate, ppm, that the error budget allows. A design limit, not a property of any
    //! oscillator; a larger correction of the PHC gives "no time"
    parameter int unsigned RECON_REL_PPM_P  = 200,
    //! frequency of this module's clock, Hz. The limit for the PHC's correction is computed from it in the same way as
    //! the limit of the engine's servo, so a steady rate that the servo may ask for is never refused here
    parameter int unsigned PHC_CLK_HZ_P     = 50_000_000,
    //! clocks with an entry in the ledger and no report used that count as a stall; nothing else follows from it
    parameter int unsigned STALL_AGE_CYC_P  = 1_000_000,
    //! until the echo comes, the request to the observer changes its level each time this many clocks and one more have
    //! passed, and each rising edge is a request. An observer in reset does not see one
    parameter int unsigned SEAL_RETRY_CYC_P = 256,
    //! latency of the board from the observed register to the wire, ns (#358). The frame reaches the wire that much
    //! later, so it is added
    parameter int unsigned EGRESS_LAT_NS_P = 0,
    //! 1: the MAC runs GMII or MII by the speed of the link (#1032) and mii_i says which. 0: mii_i is not read
    // The parameters above are for GMII. With MII an octet takes two clocks of 40 ns (IEEE 802.3 22.2.2.1), the
    // expected delta doubles and EGRESS_LAT_MII_NS_P applies.
    parameter bit          MII_SWITCH_P     = 1'b0,
    parameter int unsigned EGRESS_LAT_MII_NS_P = 0,
    //! clocks to wait after a request for a recovery before the next one. The guard takes a rising edge and may be busy
    //! or masked by the firmware, so the request is repeated. That this time has passed proves nothing
    parameter int unsigned RECOV_RETRY_CYC_P = 1024
) (
    input  wire clk_i,                 //! plane clock (axis_clk)
    input  wire rst_n,                 //! synchronous active-low reset
    //! the bus runs MII now; in this clock's domain
    input  wire mii_i,

    //! the live PHC, in this clock's domain
    input  wire [63:0] phc_ns_i,

    //! ---- what the PHC did ----
    //! The nets that drive timestamp_counter, behind their synchronizers. The registers and the engine's rate change
    //! earlier than the counter does
    input  wire        phc_en_eff_i,        //! counter enable, effective
    input  wire [31:0] phc_incr_eff_ns_i,   //! Q8.24 nominal step, ns
    input  wire signed [31:0] phc_adj_eff_ns_i, //! Q8.24 signed addend, ns
    input  wire        phc_load_eff_i,      //! settime applied here
    input  wire        phc_adjust_eff_i,    //! adjtime applied here

    //! ---- a new entry, one for each frame ----
    input  wire        alloc_i,
    input  wire  [3:0] alloc_type_i,
    input  wire [15:0] alloc_seq_i,
    input  wire        alloc_tagged_i,
    //! the count that KL_gptp_txticket has; only checked
    input  wire [$clog2(TXTS_CAP_N_P + 1):0] outstanding_i,

    //! ---- reports of KL_gptp_gmii_launch, in this clock's domain ----
    input  wire                      rec_valid_i,
    input  wire                      rec_kind_i,   //! 0 = frame, 1 = echo
    input  wire [TXTS_OIDX_W_P-1:0]  rec_oidx_i,   //! observer position
    input  wire  [TXTS_GEN_W_P-1:0]  rec_gen_i,    //! adopted generation
    input  wire                [3:0] rec_type_i,   //! messageType, a nibble
    input  wire               [15:0] rec_seq_i,    //! the frame's sequenceId
    input  wire [TXTS_DELTA_W_P-1:0] rec_delta_i,  //! measured cycle distance
    input  wire                      rec_abort_i,  //! no measurement here

    //! frames handed to the MAC that still have an entry
    input  wire [$clog2(TXTS_CAP_N_P + 1):0] n_dep_i,
    //! pulse: one of them got its answer
    output logic dep_take_o,

    //! ---- the fence in KL_gptp_shadow ----
    //! egress_hold_o stops the output, fence_held_i says that it stands. A torn frame counts as handed over
    output logic egress_hold_o,
    input  wire  fence_held_i,

    //! ---- a new generation for the observer; only the echo says that it was taken, seal_ack_i does not ----
    output logic                    seal_req_o,
    output logic [TXTS_GEN_W_P-1:0] seal_gen_o,
    input  wire                     seal_ack_i,

    //! ---- the resets of the MAC and the guard's recovery episode ----
    //! The levels raise a barrier. They cannot tell a completed episode from an aborted one, since the firmware drives
    //! mac_reinit_i too; the episode signals can
    input  wire mac_reinit_i,
    input  wire mac_eth_rst_i,
    input  wire epi_start_i,
    input  wire epi_done_i,
    input  wire epi_busy_i,
    //! the guard is off. It would refuse a request, which would only disturb the MAC, so none is sent
    input  wire epi_dis_i,
    //! pulse: asks the guard for a recovery
    output logic recov_req_o,

    //! ---- the answer to the engine, held until it is taken ----
    output logic        txts_valid_o,
    input  wire         txts_ready_i,
    output logic [63:0] txts_ns_o,
    output logic [15:0] txts_seq_o,
    output logic  [3:0] txts_type_o,
    output logic        txts_ok_o,
    output logic [TXTS_GEN_W_P-1:0] txts_gen_o,

    //! sealed: no credit for the engine. It stops only frames that ask for credit (KL_gptp_txticket)
    output wire  credit_hold_o,
    //! pulse: the engine took an answer
    output wire  res_accept_o,

    //! answers without a time, for any reason
    output logic [15:0] dbg_lost_o,
    //! reports that were not used
    output logic [15:0] dbg_disc_o,
    //! barriers
    output logic [15:0] dbg_barrier_o,
    //! stalls; one that lasts is counted again and again
    output logic [15:0] dbg_stall_o,
    //! answers without a time because the PHC did not run evenly
    output logic [15:0] dbg_phc_lost_o,
    //! clocks for which the PHC still has to run evenly before a time can be given
    output wire   [7:0] dbg_phc_dirty_cyc_o,
    //! {sealed, echo, recovery owed, recovery done, generation, answers waiting, entries}; a count of 16 reads 0
    output wire  [15:0] dbg_state_o
);

  // ---- constants ----
  //! from the first symbol of a frame to the edge that takes the PHC, ns; half a clock is the mean of the crossing's
  //! phase
  localparam int unsigned TXTS_CORR_NS_P =
      (TXTS_DELTA_EXP_P + OBS_LAT_E_CYC_P + ETH_CYC_PER_OCTET_P - 1) * ETH_TICK_NS_P
    + CDC_LAT_D_CYC_P * DP_TICK_NS_P
    + DP_TICK_NS_P / 2;
  //! the same with MII: an octet takes two clocks of 40 ns (25 MHz)
  localparam int unsigned MII_TICK_NS_C = 40;
  localparam int unsigned TXTS_CORR_MII_NS_C =
      (2 * TXTS_DELTA_EXP_P + OBS_LAT_E_CYC_P + 1) * MII_TICK_NS_C
    + CDC_LAT_D_CYC_P * DP_TICK_NS_P
    + DP_TICK_NS_P / 2;
  //! the longer of the two
  localparam int unsigned TXTS_CORR_MAX_NS_C =
      (MII_SWITCH_P && TXTS_CORR_MII_NS_C > TXTS_CORR_NS_P) ? TXTS_CORR_MII_NS_C : TXTS_CORR_NS_P;
  //! the interval in clocks, and fifteen for the synchronizers; with MII that is more than RECON_GUARD_CYC_P (#829)
  localparam int unsigned RECON_NEED_CYC_C = TXTS_CORR_MAX_NS_C / DP_TICK_NS_P + 15;
  localparam int unsigned RECON_GUARD_CYC_C =
      (RECON_NEED_CYC_C > RECON_GUARD_CYC_P) ? RECON_NEED_CYC_C : RECON_GUARD_CYC_P;
  //! what is subtracted: the interval less the board's latency, signed because the latency can be the longer one
  localparam longint signed TXTS_NET_NS_C =
      longint'(TXTS_CORR_NS_P) - longint'(EGRESS_LAT_NS_P);
  localparam longint signed TXTS_NET_MII_NS_C =
      longint'(TXTS_CORR_MII_NS_C) - longint'(EGRESS_LAT_MII_NS_P);
  //! the values for the speed in use
  logic                      mii_w;
  logic [TXTS_DELTA_W_P-1:0] delta_exp_w;
  logic [63:0]               net_ns_w;
  assign mii_w       = MII_SWITCH_P && mii_i;
  assign delta_exp_w = mii_w ? TXTS_DELTA_W_P'(2 * TXTS_DELTA_EXP_P) : TXTS_DELTA_W_P'(TXTS_DELTA_EXP_P);
  assign net_ns_w    = mii_w ? 64'(TXTS_NET_MII_NS_C) : 64'(TXTS_NET_NS_C);

  localparam int unsigned PTR_W_C = $clog2(TXTS_CAP_N_P);
  localparam int unsigned OCC_W_C = $clog2(TXTS_CAP_N_P + 1) + 1;
  localparam int unsigned AGE_W_C = $clog2(STALL_AGE_CYC_P + 1);
  localparam int unsigned SRT_W_C = $clog2(SEAL_RETRY_CYC_P + 1);
  localparam int unsigned RTW_C   = $clog2(RECOV_RETRY_CYC_P + 1);
  localparam int unsigned GDW_C   = $clog2(RECON_GUARD_CYC_C + 1);
  //! what the counter adds in a clock at its nominal rate, Q8.24 ns
  localparam logic [31:0] PHC_INCR_NOM_C = 32'(DP_TICK_NS_P << 24);
  //! RECON_REL_PPM_P in units of the counter's correction, 2^-24 ns per clock. Computed and rounded like the limit in
  //! the generator of the engine's program, so that the two are equal. 64 bits, because the product needs more than
  //! 32.
  localparam longint unsigned PHC_ADJ_MAX_C =
      (longint'(RECON_REL_PPM_P) * (longint'(1) << 24) * 1000
       + longint'(PHC_CLK_HZ_P) / 2) / longint'(PHC_CLK_HZ_P);

  //! one format string each: $error takes every later argument as a value
  if (MII_SWITCH_P && (ETH_CYC_PER_OCTET_P != 1 || ETH_TICK_NS_P != 8)) begin : g_refuse_switch
    $error("KL_gptp_txret: MII_SWITCH_P switches a GMII bus (one 8 ns clock an octet) to MII and back; ETH_CYC_PER_OCTET_P=%0d at ETH_TICK_NS_P=%0d is another shape.",
           ETH_CYC_PER_OCTET_P, ETH_TICK_NS_P);
  end else if (TXTS_CAP_N_P < 6 || TXTS_CAP_N_P > 16) begin : g_refuse_cap
    $error("KL_gptp_txret: TXTS_CAP_N_P=%0d is outside the supported 6..16. The ledger and the result queue are both this deep and the conservation equation sizes them together.",
           TXTS_CAP_N_P);
  end else if (DP_TICK_NS_P == 0 || ETH_TICK_NS_P == 0)
  begin : g_refuse_ticks
    $error("KL_gptp_txret: ETH_TICK_NS_P=%0d and DP_TICK_NS_P=%0d must both be non-zero; the reconstruction is a sum of clock periods and a zero period would silently drop its whole term.",
           ETH_TICK_NS_P, DP_TICK_NS_P);
  end else if (TXTS_GEN_W_P < 2) begin : g_refuse_gen
    $error("KL_gptp_txret: TXTS_GEN_W_P=%0d leaves no non-zero generation to adopt; generation 0 is reserved for a crossing whose source was reset.",
           TXTS_GEN_W_P);
  end else if ((longint'(PHC_INCR_NOM_C) >> 24) != longint'(DP_TICK_NS_P))
  begin : g_refuse_incr
    $error("KL_gptp_txret: the derived nominal increment 0x%08x is not DP_TICK_NS_P=%0d nanoseconds in Q8.24. The eligibility test compares the counter's own increment against this value, so a mismatch would call every cycle ineligible and refuse every timestamp.",
           PHC_INCR_NOM_C, DP_TICK_NS_P);
  end else if (PHC_ADJ_MAX_C == 0) begin : g_refuse_envelope
    $error("KL_gptp_txret: the derived addend envelope is zero at PHC_CLK_HZ_P=%0d and RECON_REL_PPM_P=%0d, so any applied rate correction at all would be refused.",
           PHC_CLK_HZ_P, RECON_REL_PPM_P);
  end

  // ---- declared before their first reader, because Vivado asks for that ----
  //! The ledger and the queue of answers are distributed RAM (#640), written at the tail and read at the head. A reset
  //! does not clear them, because an entry is only read after it was written. led_live_r is in flip-flops: a barrier
  //! clears all of it at once.
  (* ram_style = "distributed" *) logic  [3:0] led_type_r [0:TXTS_CAP_N_P-1];
  (* ram_style = "distributed" *) logic [15:0] led_seq_r  [0:TXTS_CAP_N_P-1];
  (* ram_style = "distributed" *) logic        led_tag_r  [0:TXTS_CAP_N_P-1];
  logic        led_live_r [0:TXTS_CAP_N_P-1];
  logic [PTR_W_C-1:0] led_head_r;
  logic [OCC_W_C-1:0] n_led_r;
  //! the oldest entry
  logic  [3:0] led_head_type_w;
  logic [15:0] led_head_seq_w;
  logic        led_head_tag_w;
  assign led_head_type_w = led_type_r[led_head_r];
  assign led_head_seq_w  = led_seq_r [led_head_r];
  assign led_head_tag_w  = led_tag_r [led_head_r];

  (* ram_style = "distributed" *) logic [63:0] res_ns_r   [0:TXTS_CAP_N_P-1];
  (* ram_style = "distributed" *) logic [15:0] res_seq_r  [0:TXTS_CAP_N_P-1];
  (* ram_style = "distributed" *) logic  [3:0] res_type_r [0:TXTS_CAP_N_P-1];
  (* ram_style = "distributed" *) logic        res_ok_r   [0:TXTS_CAP_N_P-1];
  (* ram_style = "distributed" *) logic [TXTS_GEN_W_P-1:0] res_gen_r [0:TXTS_CAP_N_P-1];
  logic [PTR_W_C-1:0] res_head_r;
  logic [OCC_W_C-1:0] n_res_r;

  logic                      cap_v_r;
  logic                      cap_kind_r;
  logic [TXTS_OIDX_W_P-1:0]  cap_oidx_r;
  logic  [TXTS_GEN_W_P-1:0]  cap_gen_r;
  logic                [3:0] cap_type_r;
  logic               [15:0] cap_seq_r;
  logic [TXTS_DELTA_W_P-1:0] cap_delta_r;
  logic                      cap_abort_r;
  logic               [63:0] cap_phc_r;
  //! the PHC ran evenly for long enough before the report
  logic                      cap_elig_r;
  logic [GDW_C-1:0]          phc_dirty_r;
  logic                      phc_en_d_r;
  logic [31:0]               phc_incr_d_r;
  logic signed [31:0]        phc_adj_d_r;
  logic                      elig_d_r;
  logic [GDW_C-1:0]          dirty_d_r;

  logic [TXTS_GEN_W_P-1:0]  gen_r;
  logic [TXTS_OIDX_W_P-1:0] exp_oidx_r;
  logic                     seal_r;
  logic                     echo_ok_r;
  //! how many frames the MAC had when the fence closed, and whether that is known yet
  logic [OCC_W_C-1:0]       n_pre_r;
  logic                     n_pre_v_r;
  logic                     fence_held_r;
  //! the recovery that the last barrier needs
  logic                     demand_r;    //! it is needed
  logic                     epi_cover_r; //! an episode that began after the barrier runs
  logic                     destroyed_r; //! and has completed
  logic [RTW_C-1:0]         retry_r;
  logic                     eth_rst_r;
  logic [SRT_W_C-1:0]       seal_tmr_r;
  logic [AGE_W_C-1:0]       age_r;
  logic                     mac_rst_r;

  logic barrier_w;
  logic resolve_w;
  logic push_res_w;
  logic [63:0] res_ns_w;
  logic        res_ok_w;

  // ---- the tails of the two queues; the capacity need not be a power of two ----
  logic [PTR_W_C:0] led_tail_sum_w;
  logic [PTR_W_C-1:0] led_tail_w;
  assign led_tail_sum_w = {1'b0, led_head_r} + (PTR_W_C+1)'(n_led_r);
  assign led_tail_w = (led_tail_sum_w >= (PTR_W_C+1)'(TXTS_CAP_N_P))
                      ? PTR_W_C'(led_tail_sum_w - (PTR_W_C+1)'(TXTS_CAP_N_P))
                      : PTR_W_C'(led_tail_sum_w);

  logic [PTR_W_C:0] res_tail_sum_w;
  logic [PTR_W_C-1:0] res_tail_w;
  assign res_tail_sum_w = {1'b0, res_head_r} + (PTR_W_C+1)'(n_res_r);
  assign res_tail_w = (res_tail_sum_w >= (PTR_W_C+1)'(TXTS_CAP_N_P))
                      ? PTR_W_C'(res_tail_sum_w - (PTR_W_C+1)'(TXTS_CAP_N_P))
                      : PTR_W_C'(res_tail_sum_w);

  // ---- did the PHC run evenly? ----
  //! Subtracting a fixed interval is only right if the counter ran at its nominal rate, with a small correction and
  //! without a step, in the whole of it. phc_dirty_r starts again at each change and at each clock outside these
  //! limits, and counts down only while all is well. At 0 a time can be given.
  logic signed [31:0] adj_eff_w;
  logic [31:0]        adj_abs_w;
  assign adj_eff_w = phc_adj_eff_ns_i;
  assign adj_abs_w = adj_eff_w[31] ? unsigned'(-adj_eff_w) : unsigned'(adj_eff_w);

  logic elig_now_w, phc_chg_w;
  assign elig_now_w = phc_en_eff_i
                   && (phc_incr_eff_ns_i == PHC_INCR_NOM_C)
                   && (longint'(adj_abs_w) <= PHC_ADJ_MAX_C);
  assign phc_chg_w  = (phc_en_eff_i   != phc_en_d_r)
                   || (phc_incr_eff_ns_i != phc_incr_d_r)
                   || (phc_adj_eff_ns_i  != phc_adj_d_r)
                   || phc_load_eff_i || phc_adjust_eff_i;

  always_ff @(posedge clk_i) begin : phc_history
    if (!rst_n) begin
      phc_dirty_r  <= GDW_C'(RECON_GUARD_CYC_C);
      phc_en_d_r   <= 1'b0;
      phc_incr_d_r <= 32'd0;
      phc_adj_d_r  <= 32'sd0;
      elig_d_r     <= 1'b0;
      dirty_d_r    <= GDW_C'(RECON_GUARD_CYC_C);
    end else begin
      phc_en_d_r   <= phc_en_eff_i;
      phc_incr_d_r <= phc_incr_eff_ns_i;
      phc_adj_d_r  <= phc_adj_eff_ns_i;
      elig_d_r     <= elig_now_w & ~phc_chg_w;
      dirty_d_r    <= phc_dirty_r;

      if (!elig_now_w || phc_chg_w)  phc_dirty_r <= GDW_C'(RECON_GUARD_CYC_C);
      else if (|phc_dirty_r)         phc_dirty_r <= phc_dirty_r - GDW_C'(1);

`ifndef SYNTHESIS
      if (!elig_d_r && (phc_dirty_r != GDW_C'(RECON_GUARD_CYC_C)))
        $error("KL_gptp_txret: the PHC history guard did not reload while ineligible");
      if (!elig_d_r && (phc_dirty_r < dirty_d_r))
        $error("KL_gptp_txret: the PHC history guard decremented while ineligible");
`endif
    end
  end : phc_history

  // ---- take the report ----
  //! The report and the PHC are taken at the same edge. Another register here would make the interval a clock longer
  //! (CDC_LAT_D_CYC_P).
  always_ff @(posedge clk_i) begin : record_capture
    if (!rst_n) begin
      cap_v_r     <= 1'b0;
      cap_kind_r  <= 1'b0;
      cap_oidx_r  <= '0;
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
        cap_oidx_r  <= rec_oidx_i;
        cap_gen_r   <= rec_gen_i;
        cap_type_r  <= rec_type_i;
        cap_seq_r   <= rec_seq_i;
        cap_delta_r <= rec_delta_i;
        cap_abort_r <= rec_abort_i;
        cap_phc_r   <= phc_ns_i;
      end
`ifndef SYNTHESIS
      if (rec_valid_i && cap_v_r)
        $error("KL_gptp_txret: a launch record arrived while the previous one was still being processed");
`endif
    end
  end : record_capture

  // ---- does the report belong to the oldest entry? ----
  //! The right generation, not 0 as after a reset of the observer; the next number; an entry whose frame has been
  //! handed over; and the same type and sequenceId, unless the report has abort.
  logic gen_ok_w, oidx_ok_w, have_entry_w, departed_w, tag_ok_w;
  assign gen_ok_w     = (cap_gen_r != '0) && (cap_gen_r == gen_r);
  assign oidx_ok_w    = (cap_oidx_r == exp_oidx_r);
  assign have_entry_w = (n_led_r != OCC_W_C'(0));
  assign departed_w   = (n_dep_i != '0);
  assign tag_ok_w     = cap_abort_r
                     || ((cap_type_r == led_head_type_w) &&
                         (cap_seq_r  == led_head_seq_w));

  logic frame_rec_w, echo_rec_w;
  assign frame_rec_w = cap_v_r & ~cap_kind_r;
  assign echo_rec_w  = cap_v_r &  cap_kind_r;

  //! the echo gives the next number
  logic echo_take_w;
  assign echo_take_w = echo_rec_w & seal_r & (cap_gen_r == gen_r) &
                       (cap_gen_r != '0);

  assign resolve_w = frame_rec_w & ~seal_r & gen_ok_w & oidx_ok_w &
                     have_entry_w & departed_w & tag_ok_w;

  //! The frames that the MAC had at the fence are answered with "no time", in order, once it is certain that they are
  //! destroyed:
  //!  - a recovery that began with the barrier or after it has completed (destroyed_r),
  //!  - both resets are over; the firmware may still hold one with LINK_CTRL[1],
  //!  - the number of these frames is known,
  //!  - the observer has answered this generation.
  logic destroyed_w, pre_resolve_w;
  assign destroyed_w   = destroyed_r & ~mac_reinit_i & ~mac_eth_rst_i &
                         n_pre_v_r & echo_ok_r;
  assign pre_resolve_w = seal_r & destroyed_w & (n_pre_r != OCC_W_C'(0)) &
                         have_entry_w & departed_w;

  //! Any other report is counted and not used; one of a frame that contradicts the order raises a barrier. An echo
  //! while not sealed does not: a repeated request may still be on its way when the seal is lifted.
  logic disc_w, mismatch_w;
  assign disc_w     = cap_v_r & ~resolve_w & ~echo_take_w;
  assign mismatch_w = frame_rec_w & ~seal_r &
                      (~gen_ok_w | ~oidx_ok_w | ~have_entry_w | ~tag_ok_w);

  // ---- the time ----
  //! only for an entry that no barrier has marked, of a frame with a sequenceId, and a report with the right delta
  assign res_ok_w = resolve_w & led_live_r[led_head_r] & led_head_tag_w &
                    ~cap_abort_r & cap_elig_r &
                    (cap_delta_r == delta_exp_w);
  //! no time only because the PHC did not run evenly
  logic phc_lost_w;
  assign phc_lost_w = resolve_w & led_live_r[led_head_r] & led_head_tag_w &
                      ~cap_abort_r & ~cap_elig_r &
                      (cap_delta_r == delta_exp_w);
  //! modulo 2^64, like the PHC
  assign res_ns_w = res_ok_w ? (cap_phc_r - net_ns_w) : 64'd0;

  assign push_res_w = resolve_w | pre_resolve_w;

  // ---- the barrier ----
  logic mac_rst_w;
  assign mac_rst_w = mac_reinit_i | mac_eth_rst_i;

  //! While sealed a reset is no new barrier: nothing has left since the last one. It may even be the recovery that was
  //! asked for, which would then ask for the next one for ever.
  assign barrier_w = (~seal_r & (mac_rst_w & ~mac_rst_r)) | mismatch_w;

  // ---- the ledger ----
  logic led_we_w;
  assign led_we_w = alloc_i && (n_led_r != OCC_W_C'(TXTS_CAP_N_P));

  always_ff @(posedge clk_i) begin : ledger_ram
    if (rst_n && led_we_w) begin
      led_type_r[led_tail_w] <= alloc_type_i;
      led_seq_r [led_tail_w] <= alloc_seq_i;
      led_tag_r [led_tail_w] <= alloc_tagged_i;
    end
  end : ledger_ram

  always_ff @(posedge clk_i) begin : ledger
    if (!rst_n) begin
      led_head_r <= '0;
      n_led_r    <= OCC_W_C'(0);
      for (int unsigned li = 0; li < TXTS_CAP_N_P; li++)
        led_live_r[li] <= 1'b0;
    end else begin
      //! a barrier marks the entries that exist and removes none; each still gets its answer
      if (barrier_w) begin
        for (int unsigned li = 0; li < TXTS_CAP_N_P; li++) led_live_r[li] <= 1'b0;
      end

      //! A new entry is not marked, also in the clock of a barrier: its frame has not left and will leave after the
      //! seal is lifted.
      if (led_we_w) led_live_r[led_tail_w] <= 1'b1;

      //! an answer takes the oldest entry out
      if (resolve_w || pre_resolve_w) begin
        led_head_r <= (led_head_r == PTR_W_C'(TXTS_CAP_N_P - 1))
                      ? PTR_W_C'(0) : led_head_r + PTR_W_C'(1);
      end

      if (alloc_i && !(resolve_w || pre_resolve_w)) begin
        if (n_led_r != OCC_W_C'(TXTS_CAP_N_P)) n_led_r <= n_led_r + OCC_W_C'(1);
      end else if (!alloc_i && (resolve_w || pre_resolve_w)) begin
        n_led_r <= n_led_r - OCC_W_C'(1);
      end

`ifndef SYNTHESIS
      if (alloc_i && (n_led_r == OCC_W_C'(TXTS_CAP_N_P)))
        $error("KL_gptp_txret: an allocation arrived with the ledger full");
      if (outstanding_i != (n_led_r + n_res_r))
        $error("KL_gptp_txret: outstanding is not the ledger plus the result queue");
      if (n_dep_i > n_led_r)
        $error("KL_gptp_txret: more frames have departed than the ledger holds");
`endif
    end
  end : ledger

  // ---- the answers ----
  assign res_accept_o = txts_valid_o & txts_ready_i;

  always_ff @(posedge clk_i) begin : result_ram
    if (rst_n && push_res_w) begin
      res_ns_r  [res_tail_w] <= res_ns_w;
      res_seq_r [res_tail_w] <= led_head_seq_w;
      res_type_r[res_tail_w] <= led_head_type_w;
      res_ok_r  [res_tail_w] <= res_ok_w;
      res_gen_r [res_tail_w] <= gen_r;
    end
  end : result_ram

  always_ff @(posedge clk_i) begin : result_queue
    if (!rst_n) begin
      res_head_r <= '0;
      n_res_r    <= OCC_W_C'(0);
    end else begin
      if (res_accept_o) begin
        res_head_r <= (res_head_r == PTR_W_C'(TXTS_CAP_N_P - 1))
                      ? PTR_W_C'(0) : res_head_r + PTR_W_C'(1);
      end
      if (push_res_w && !res_accept_o) begin
        n_res_r <= n_res_r + OCC_W_C'(1);
      end else if (!push_res_w && res_accept_o) begin
        n_res_r <= n_res_r - OCC_W_C'(1);
      end
`ifndef SYNTHESIS
      //! never full: KL_gptp_txticket admits no more frames than there are places
      if (push_res_w && (n_res_r == OCC_W_C'(TXTS_CAP_N_P)))
        $error("KL_gptp_txret: a resolution found the result queue full");
      if (push_res_w && res_ok_w && !cap_elig_r)
        $error("KL_gptp_txret: a measurement was published across an ineligible PHC window");
`endif
    end
  end : result_queue

  assign txts_valid_o = (n_res_r != OCC_W_C'(0));
  assign txts_ns_o    = res_ns_r  [res_head_r];
  assign txts_seq_o   = res_seq_r [res_head_r];
  assign txts_type_o  = res_type_r[res_head_r];
  assign txts_ok_o    = res_ok_r  [res_head_r];
  assign txts_gen_o   = res_gen_r [res_head_r];

  assign dep_take_o    = resolve_w | pre_resolve_w;
  assign dbg_phc_dirty_cyc_o = 8'(phc_dirty_r);
  assign credit_hold_o = seal_r;

  // ---- the seal ----
  always_ff @(posedge clk_i) begin : seal_state
    if (!rst_n) begin
      gen_r      <= TXTS_GEN_W_P'(1);
      exp_oidx_r <= '0;
      seal_r     <= 1'b1;
      echo_ok_r  <= 1'b0;
      seal_tmr_r <= '0;
      seal_req_o <= 1'b0;
      seal_gen_o <= TXTS_GEN_W_P'(1);
      mac_rst_r  <= 1'b0;
      //! After a reset the module is sealed too: the observer had no reset and counts on, and the MAC may still have
      //! frames from before. Their entries are gone, so they get no answer.
      egress_hold_o <= 1'b1;
      n_pre_r       <= OCC_W_C'(0);
      n_pre_v_r     <= 1'b1;
      fence_held_r  <= 1'b0;
      demand_r     <= 1'b1;
      epi_cover_r  <= 1'b0;
      destroyed_r  <= 1'b0;
      retry_r      <= '0;
      recov_req_o  <= 1'b0;
      eth_rst_r    <= 1'b0;
    end else begin
      mac_rst_r    <= mac_rst_w;
      fence_held_r <= fence_held_i;
      eth_rst_r    <= mac_eth_rst_i;
      recov_req_o  <= 1'b0;

      // ---- the recovery ----
      //! an episode that ended without completing proves nothing. This line comes first, so that the two below win.
      if (!epi_busy_i && !epi_done_i)     epi_cover_r <= 1'b0;
      //! an episode counts if it begins with the barrier or after it; an older one may have reset the MAC too early
      if (epi_start_i && demand_r)        epi_cover_r <= 1'b1;
      if (epi_done_i && epi_cover_r) begin
        destroyed_r <= 1'b1;
        epi_cover_r <= 1'b0;
      end
      //! this reset also clears the observer, so its echo is needed again
      if (seal_r && mac_eth_rst_i && !eth_rst_r) echo_ok_r <= 1'b0;

      //! ask for a recovery: one clock high, then low for a while, so that the guard sees a new edge each time
      if (|retry_r) begin
        retry_r <= retry_r - RTW_C'(1);
      end else if (demand_r && !destroyed_r && !epi_cover_r && !epi_busy_i &&
                   !epi_dis_i) begin
        recov_req_o <= 1'b1;
        retry_r     <= RTW_C'(RECOV_RETRY_CYC_P);
      end

      //! the next number follows every report, also one that is not used, so that a lost one shows
      if (frame_rec_w) exp_oidx_r <= cap_oidx_r + TXTS_OIDX_W_P'(1);

      if (barrier_w) begin
        //! 1 to the maximum, never 0
        gen_r      <= (gen_r == {TXTS_GEN_W_P{1'b1}}) ? TXTS_GEN_W_P'(1)
                                                      : gen_r + TXTS_GEN_W_P'(1);
        seal_r     <= 1'b1;
        echo_ok_r  <= 1'b0;
        seal_req_o <= 1'b0;
        seal_tmr_r <= '0;
        //! everything known from an earlier barrier is void: more frames may have left since then
        egress_hold_o <= 1'b1;
        n_pre_v_r     <= 1'b0;
        n_pre_r       <= OCC_W_C'(0);
        demand_r      <= 1'b1;
        epi_cover_r   <= epi_start_i;
        destroyed_r   <= 1'b0;
        retry_r       <= '0;
      end else begin
        //! the output stands: the MAC has this many frames, a torn one included
        if (fence_held_i && !fence_held_r && !n_pre_v_r) begin
          n_pre_r   <= n_dep_i;
          n_pre_v_r <= 1'b1;
        end
        if (pre_resolve_w && (n_pre_r != OCC_W_C'(0)))
          n_pre_r <= n_pre_r - OCC_W_C'(1);
        if (echo_take_w) begin
          exp_oidx_r <= cap_oidx_r;
          echo_ok_r  <= 1'b1;
        end

        //! repeat the generation until the echo comes, low in between because the crossing takes a rising edge
        if (seal_r && !echo_ok_r) begin
          seal_gen_o <= gen_r;
          if (seal_tmr_r == SRT_W_C'(SEAL_RETRY_CYC_P)) begin
            seal_tmr_r <= '0;
            seal_req_o <= ~seal_req_o;
          end else begin
            seal_tmr_r <= seal_tmr_r + SRT_W_C'(1);
          end
        end else begin
          seal_req_o <= 1'b0;
          seal_tmr_r <= '0;
        end

        //! lift the seal; the frames that were held back leave now
        if (seal_r && destroyed_w &&
            (n_pre_r == OCC_W_C'(0)) && !pre_resolve_w) begin
          seal_r        <= 1'b0;
          egress_hold_o <= 1'b0;
          demand_r      <= 1'b0;
          destroyed_r   <= 1'b0;
        end
      end
    end
  end : seal_state

  // ---- counters ----
  logic age_hit_w;
  assign age_hit_w = (n_led_r != OCC_W_C'(0)) &&
                     (age_r == AGE_W_C'(STALL_AGE_CYC_P));

  always_ff @(posedge clk_i) begin : diagnostics
    if (!rst_n) begin
      age_r         <= '0;
      dbg_lost_o    <= 16'd0;
      dbg_disc_o    <= 16'd0;
      dbg_barrier_o <= 16'd0;
      dbg_stall_o    <= 16'd0;
      dbg_phc_lost_o <= 16'd0;
    end else begin
      if (phc_lost_w) dbg_phc_lost_o <= dbg_phc_lost_o + 16'd1;
      if (resolve_w || (n_led_r == OCC_W_C'(0)) || age_hit_w) age_r <= '0;
      else if (n_led_r != OCC_W_C'(0))                        age_r <= age_r + AGE_W_C'(1);

      if (age_hit_w)             dbg_stall_o   <= dbg_stall_o + 16'd1;
      if (push_res_w && !res_ok_w) dbg_lost_o  <= dbg_lost_o + 16'd1;
      if (disc_w)                dbg_disc_o    <= dbg_disc_o + 16'd1;
      if (barrier_w)             dbg_barrier_o <= dbg_barrier_o + 16'd1;
    end
  end : diagnostics

  assign dbg_state_o = {seal_r, echo_ok_r, demand_r, destroyed_r, 4'(gen_r),
                        4'(n_res_r), 4'(n_led_r)};

  //! not used: only the echo says that a generation was taken
  logic unused_w;
  assign unused_w = seal_ack_i;

endmodule : KL_gptp_txret

`default_nettype wire
