/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 *
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * KL_mmcm_drp_servo: steers the audio clock so that it follows a talker's media clock (Milan v1.2 7.3.4, 7.6.1).
 *
 * Rate loop: every 512 ms it measures how much gPTP time 512 ticks of the audio clock took. The error is this
 * minus the same measure of the followed stream (ref_rate_ns_i); 512 units are 1 ppm, positive means that the
 * audio clock is slow. A PI controller makes the trim u from it; positive u makes the clock faster.
 *
 * Phase term: under a CRF source it also moves the clock domain's media events onto the talker's timing points
 * (IEEE 1722-2016 10.8). It works in LOCKED only. ph_hold_w has the cases that stop it.
 *
 * Actuator: the fine phase shift of the MMCM. One step moves the output by 1/(56*F_VCO), about 17 ps. A steady
 * row of steps is a steady change of frequency, without a glitch.
 *
 * Discarded window: no correction, trim and lock stay, and status_o[15:10] counts it. The causes are a step of
 * gPTP time (#539), a slew of it (#545), and an error above 1024 ppm. A window without a valid reference rate
 * changes nothing either and is not counted (#546).
 *
 * Divider check: on each start the servo compares the divider fields of CLKOUT0 with CLKOUT0_DIV_P. It writes them,
 * and no other field of CLKOUT0 (#1192), only with auto_repair_i. The MMCM is in reset then, the audio clock stops.
 *
 * States, status_o[2:0]:
 *   IDLE      no stream is followed; the trim is 0
 *   VERIFY    reads the divider             REPAIR    writes it; a deselection waits for both (#1198)
 *   ACQUIRE   steers                        LOCKED    LOCK_WIN_P windows with an error below LOCK_THR_P
 *   HOLDOVER  the reference lost its lock; the trim stays as it is
 *   FAULT     the MMCM did not answer an access, or did not lock again after a repair
 *
 * Clocks: clk_i for everything, with the divider port; clk_audio_i only for its ticks; ps_clk_i for the steps.
 *
 * Reasons: docs/design/MEDIA_CLOCK_PATH.md, "The servo", and MEDIA_CLOCK_FOLLOWING.md, "Phase alignment".
 */

`default_nettype none

module KL_mmcm_drp_servo #(
  parameter int unsigned CLK_FREQ_HZ_P    = 50_000_000,   //! clk_i in Hz; not used
  parameter int unsigned TICK_CYC_P       = 24576,        //! clk_audio_i cycles per tick, 1 ms at 24.576 MHz
  parameter int unsigned WIN_LOG2_P       = 9,            //! log2 of the ticks per window; 9 is 512 ms
  parameter longint unsigned NOM_WIN_NS_P = 64'd512_000_000, //! nominal length of a window in ns
  parameter int unsigned NORM_SHIFT_P     = 0,            //! log2(512 ms / window), brings e to its unit
  //! gains of the rate loop: each window the integrator takes e / 2^KI_SHIFT_P, and u adds e / 2^KP_SHIFT_P
  parameter int unsigned KI_SHIFT_P       = 1,
  parameter int unsigned KP_SHIFT_P       = 2,
  parameter int signed   U_MAX_P          = 102_400,      //! largest trim, 200 ppm in units of 1/512 ppm
  parameter int signed   SLEW_MAX_P       = 51_200,       //! largest change of u per window, 100 ppm
  parameter int signed   LOCK_THR_P       = 1_024,        //! largest error for the lock, 2 ppm
  parameter int unsigned LOCK_WIN_P       = 4,            //! windows below LOCK_THR_P that set LOCKED
  //! the division of CLKOUT0, the audio clock, from the MMCM's VCO: 43 or 44 in the SoC's two clock plans
  parameter int unsigned CLKOUT0_DIV_P    = 43,
  //! Phase steps per tick that make 1 ppm, rounded: u moves the clock by u * GAIN_NUM_P / 512 steps per tick.
  //! A tick is TICK_CYC_P audio cycles, each CLKOUT0_DIV_P VCO periods long, and a period has 56 steps (UG472)
  parameter int unsigned GAIN_NUM_P       = (56 * TICK_CYC_P * CLKOUT0_DIV_P + 500_000) / 1_000_000,
  parameter int unsigned PS_TOUT_CYC_P    = 255,          //! ps_clk_i cycles to wait for ps_done_i
  parameter int unsigned RELOCK_TOUT_P    = 1 << 17,      //! wait for the MMCM's lock after a repair, counted in clk_i
  //! clk_i cycles to wait for its answer to a register access (#1227). The vendor's MMCME2_ADV model needs 4
  parameter int unsigned DRP_TOUT_CYC_P   = 1024,
  //! all that the servo compares and writes: HIGH and LOW, then EDGE and NO_COUNT. MX must stay at 01, the fine
  //! phase shift: with 00 the steps do not move the clock (#1192)
  parameter logic [15:0] CFG_C0R1_MASK_P  = 16'h0FFF,
  parameter logic [15:0] CFG_C0R2_MASK_P  = 16'h00C0,
  parameter int unsigned FS_HZ_P          = 48_000,       //! sample rate in Hz; its period is Ps
  //! gain of the phase term: each window the integrator takes the phase of phase_o, times
  //! 2^PH_GAIN_LSH_P / 256
  parameter int unsigned PH_GAIN_LSH_P    = 1,
  parameter int unsigned PH_SLEW_NS_P     = 256,          //! most ns of phase to correct per window, 0.5 ppm
  parameter int unsigned PH_MIN_PDU_P     = 64,           //! fewest PDUs for a window's phase; 256 is full
  parameter int unsigned PH_SETTLE_WIN_P  = 4             //! windows inside +/-5 % of Ps that read settled
) (
  input  wire         clk_i,          //! the datapath's clock, also the clock of the divider port
  input  wire         rst_n,          //! synchronous reset, active low
  input  wire         clk_audio_i,    //! the steered clock, CLKOUT0 of the MMCM
  input  wire         ps_clk_i,       //! clock of the phase steps, PSCLK of the MMCM; 200 MHz in the SoC, at most 450

  input  wire [63:0]  ptp_now_i,      //! gPTP time in ns
  //! gPTP time is being slewed. High from the first to the last sample of ptp_now_i with the changed rate
  input  wire         phc_slew_active_i,

  //! --- the followed stream ----------------------------------------------------
  input  wire         sel_i,          //! 1: a stream is the clock source
  //! its measurement is locked. The caller holds it low for one cycle when the source changes, so that a
  //! change always passes HOLDOVER
  input  wire         ref_locked_i,
  input  wire         ref_rate_valid_i, //! ref_rate_ns_i comes from intervals without a break
  input  wire signed [31:0] ref_rate_ns_i, //! ns that 512 ms of its media clock take more or less

  //! --- the phase term (#632) ----------------------------------------------------
  //! 1: the stream has timing points to align to, and the domain's media events run. 0: rate loop only
  input  wire         ph_en_i,
  input  wire         dom_ev_p_i,         //! one-cycle pulse: a media event of the clock domain
  input  wire [31:0]  dom_ns_i,           //! its time, the low 32 bits of the gPTP ns
  input  wire         ref_ts_p_i,         //! one-cycle pulse: a timing point of the followed CRF stream
  input  wire [31:0]  ref_ts_ns_i,        //! its timestamp, the low 32 bits of the gPTP ns
  input  wire         ref_restart_p_i,    //! one-cycle pulse: the talker toggled mr

  //! 1: write the divider when the check fails (MCSRV_CTRL 0x8FC[1]). docs/design/CSR_REGISTER_NOTES.md: three
  //! checks come before it is set. A repair that has begun is finished, also when the source is deselected (#1198)
  input  wire         auto_repair_i,
  //! 1: exchange the two step directions (MCSRV_CTRL 0x8FC[0]), if a step moves the clock the other way than
  //! UG472 says. The benches' MMCM models step as UG472 says, so only a board can settle it
  input  wire         ps_invert_i,

  //! --- divider port of the MMCM (DRP), clk_i, at most 200 MHz ---------------------
  output logic [6:0]  drp_addr_o,     //! register
  output logic        drp_en_o,       //! one-cycle pulse: start an access
  output logic        drp_we_o,       //! with drp_en_o: a write
  output logic [15:0] drp_di_o,       //! data to write
  input  wire  [15:0] drp_do_i,       //! data read, valid with drp_rdy_i
  input  wire         drp_rdy_i,      //! one-cycle pulse: the access is done

  output logic        mmcm_rst_o,     //! reset of the MMCM, during a repair only
  input  wire         mmcm_locked_i,  //! LOCKED of the MMCM; asynchronous, synchronised here

  //! --- phase steps of the MMCM, ps_clk_i --------------------------------------------
  output logic        ps_en_o,        //! one-cycle pulse: make one step
  output logic        ps_incdec_o,    //! 1: delay the clock (slower), 0: advance it
  input  wire         ps_done_i,      //! one-cycle pulse: the step is done, 12 cycles after ps_en_o

  output logic [31:0] status_o,       //! MCSRV_STAT (0x8F8), fields at its assignment
  output logic [31:0] phase_o,        //! the last window's phase, fields at its assignment; for benches
  output wire         locked_o,       //! the state is LOCKED
  //! the phase term works, and for PH_SETTLE_WIN_P full windows the phase and each of its samples were inside
  //! +/-5 % of Ps (IEEE 1722-2016 10.8)
  output wire         ph_settled_o
);

  // Registers of the MMCM (XAPP888 Table 15). The loop filter and lock registers are not here: they change only
  // with the VCO's multiplier, which the servo never touches.
  localparam logic [6:0] DADDR_C0R1_C  = 7'h08;  //! CLKOUT0, ClkReg1
  localparam logic [6:0] DADDR_C0R2_C  = 7'h09;  //! CLKOUT0, ClkReg2
  localparam logic [6:0] DADDR_POWER_C = 7'h28;  //! PowerReg
  localparam logic [15:0] POWER_ALL_C  = 16'hFFFF;  //! needed for any write (XAPP888 Table 14)

  //! ClkReg1 holds the high time of CLKOUT0 in [11:6] and its low time in [5:0], in VCO periods. EDGE, bit 7 of
  //! ClkReg2, moves the falling edge half a period later. So an odd division has one more period low than high
  //! here, and an even duty cycle: 3 is 1 high, 2 low and EDGE (XAPP888)
  function automatic logic [15:0] clkreg1_of(input int unsigned division);
    return {4'd0, 6'(division / 2), 6'(division - division / 2)};
  endfunction
  //! ClkReg2: EDGE for an odd division. Fractional divide is off, as the fine phase shift needs it
  function automatic logic [15:0] clkreg2_of(input int unsigned division);
    return {8'd0, 1'(division % 2), 7'd0};
  endfunction
  localparam logic [15:0] C0R1_C = clkreg1_of(CLKOUT0_DIV_P);
  localparam logic [15:0] C0R2_C = clkreg2_of(CLKOUT0_DIV_P);
  //! 1 has its own bit in ClkReg2, and above 126 a half does not fit its six bits
  if (CLKOUT0_DIV_P < 2 || CLKOUT0_DIV_P > 126) begin : g_div_guard
    $error("KL_mmcm_drp_servo: CLKOUT0_DIV_P=%0d is outside 2..126, the divisions that the expected ClkReg1 and ClkReg2 are built for.", CLKOUT0_DIV_P);
  end : g_div_guard
  if (DRP_TOUT_CYC_P < 16) begin : g_drp_guard
    $error("KL_mmcm_drp_servo: DRP_TOUT_CYC_P=%0d is below 16, too near the MMCM's own answer time.", DRP_TOUT_CYC_P);
  end : g_drp_guard
  if (GAIN_NUM_P == 0) begin : g_gain_guard
    $error("KL_mmcm_drp_servo: TICK_CYC_P=%0d with CLKOUT0_DIV_P=%0d gives less than half a phase step per ppm and tick, so the servo could not steer. Use a longer tick or set GAIN_NUM_P.", TICK_CYC_P, CLKOUT0_DIV_P);
  end : g_gain_guard
  if (64'd56 * 64'(TICK_CYC_P) * 64'(CLKOUT0_DIV_P) + 64'd500_000 > 64'hFFFF_FFFF) begin : g_tick_guard
    $error("KL_mmcm_drp_servo: TICK_CYC_P=%0d with CLKOUT0_DIV_P=%0d overflows the 32 bits that GAIN_NUM_P is computed in. Use a shorter tick.", TICK_CYC_P, CLKOUT0_DIV_P);
  end : g_tick_guard

  localparam int unsigned WIN_TICKS_C = 1 << WIN_LOG2_P;
  localparam int signed   ECLAMP_C    = 32'sd1 << 20;  //! limit of the measured error, 2048 ppm
  //! 1024 ppm. An error above it is a wrong measurement: the trim is limited to 200 ppm
  localparam int signed   GUARD_THR_C = 32'sd1 << 19;
  localparam int unsigned DISC_MAX_C  = 4;  //! that many in a row start a new measurement
  //! A step of gPTP time, seen in one cycle of clk_i (#539). Without one, ptp_now_i moves by less than 384 ns per
  //! cycle; the smallest step that the gPTP plane makes is 20 us.
  localparam logic [31:0] STEP_DET_NS_C = 32'd4096;

  //! Bits of the integrator below 1. Without them each odd error would lose half a unit, and the phase
  //! would drift (#764).
  localparam int unsigned IF_C = 8;
  if (KI_SHIFT_P > IF_C) begin : g_ki_guard
    $error("KL_mmcm_drp_servo: KI_SHIFT_P=%0d exceeds the integrator's %0d fractional bits, so e / 2^KI_SHIFT_P would be floored again (#764).",
           KI_SHIFT_P, IF_C);
  end : g_ki_guard

  //! The sample period Ps is 62500/3 ns at 48 kHz. The phase counts in 1/3 ns, so that Ps is a whole number.
  localparam int unsigned PH_RED_C  = 16_000;
  localparam int unsigned PS_U_C    = 1_000_000_000 / PH_RED_C;
  localparam int unsigned PH_DEN_C  = FS_HZ_P / PH_RED_C;
  if ((1_000_000_000 % PH_RED_C) != 0 || (FS_HZ_P % PH_RED_C) != 0 ||
      PH_DEN_C == 0) begin : g_ps_guard
    $error("KL_mmcm_drp_servo: PH_RED_C=%0d does not divide both 1e9 and FS_HZ_P=%0d, so PS_U_C/PH_DEN_C is not the sample period.",
           PH_RED_C, FS_HZ_P);
  end : g_ps_guard
  //! A timing point further than 33.5 ms from the last event is not used. Inside that range, adding PH_OFS_C makes
  //! the number to divide positive without changing its remainder.
  localparam int unsigned PH_DLIM_LOG2_C = 25;
  localparam int unsigned PH_OFS_LOG2_C  = 11;
  localparam longint unsigned PH_OFS_C   = longint'(PS_U_C) << PH_OFS_LOG2_C;
  if (PH_OFS_C <= (longint'(PH_DEN_C) << PH_DLIM_LOG2_C)) begin : g_ofs_guard
    $error("KL_mmcm_drp_servo: the fold offset %0d does not cover PH_DEN_C * 2^%0d.",
           PH_OFS_C, PH_DLIM_LOG2_C);
  end : g_ofs_guard
  localparam int unsigned PH_NW_C = $clog2(PH_OFS_C + (longint'(PH_DEN_C) << PH_DLIM_LOG2_C));
  localparam int unsigned PH_RW_C = $clog2(PS_U_C) + 2;   //! the remainder
  localparam int unsigned PH_TW_C = 16;                    //! a phase, signed, +/-Ps/2
  //! a phase moved by whole periods, inside +/-Ps
  localparam int unsigned PH_UW_C = PH_TW_C + 2;
  localparam int unsigned PH_CW_C = 10;                    //! the number of samples in a window
  localparam int unsigned PH_SW_C = PH_TW_C + PH_CW_C;     //! their sum
  localparam int signed   PH_HALF_C  = PS_U_C / 2;
  //! 5 % of Ps (IEEE 1722-2016 10.8, Equation 15)
  localparam int signed   PH_BAND_C  = PS_U_C / 20;
  //! the phase at which the correction reaches PH_SLEW_NS_P
  localparam int signed   PH_CLAMP_C = (PH_SLEW_NS_P * 128) >> PH_GAIN_LSH_P;
  //! PDUs in a full window: 256, one per 96 samples. The sum is always divided by 256, a shift. A window with
  //! fewer PDUs corrects less, and never reads settled.
  localparam int unsigned  PH_CRF_IVAL_C = 96;
  localparam longint unsigned PH_PDU_NS_C = (longint'(PH_CRF_IVAL_C) * 64'd1_000_000_000) / longint'(FS_HZ_P);
  localparam int unsigned  PH_NOM_PDU_C  = int'(NOM_WIN_NS_P / PH_PDU_NS_C);
  localparam int unsigned  PH_NOM_LOG2_C = $clog2(PH_NOM_PDU_C);
  if ((NOM_WIN_NS_P % PH_PDU_NS_C) != 0 || (1 << PH_NOM_LOG2_C) != PH_NOM_PDU_C ||
      PH_NOM_PDU_C >= (1 << PH_CW_C) || PH_NOM_LOG2_C == 0) begin : g_nom_guard
    $error("KL_mmcm_drp_servo: a %0d ns window holds %0d ns CRF PDUs, not a power of two under 2^%0d, so its phase is no shift of its sum.",
           NOM_WIN_NS_P, PH_PDU_NS_C, PH_CW_C);
  end : g_nom_guard
  //! Most samples that a window adds up: 264. A talker that sends too fast cannot overflow the sum.
  localparam int unsigned  PH_CAP_C = PH_NOM_PDU_C + PH_NOM_PDU_C / 32;
  if ((longint'(PH_CAP_C) * PS_U_C) >= (longint'(1) << (PH_SW_C - 1)) ||
      ((longint'(PH_CAP_C) * PS_U_C) >> PH_NOM_LOG2_C) >= (longint'(1) << (PH_UW_C - 1)) ||
      PH_CAP_C >= (1 << PH_CW_C)) begin : g_cap_guard
    $error("KL_mmcm_drp_servo: %0d samples of up to Ps = %0d over %0d leave the %0d-bit window sum or the %0d-bit unwrapped phase.",
           PH_CAP_C, PS_U_C, PH_NOM_PDU_C, PH_SW_C, PH_UW_C);
  end : g_cap_guard
  //! one more move by Ps brings the window's phase into its 16 bits
  if (PS_U_C >= (1 << PH_TW_C) || ((longint'(PH_CAP_C) * PS_U_C) >> PH_NOM_LOG2_C) >=
      longint'(PS_U_C) + longint'(PH_HALF_C)) begin : g_refold_guard
    $error("KL_mmcm_drp_servo: one re-fold by Ps = %0d does not bring the window phase inside %0d bits.",
           PS_U_C, PH_TW_C);
  end : g_refold_guard
  if (PH_CLAMP_C <= 0 || PH_CLAMP_C >= PH_HALF_C) begin : g_clamp_guard
    $error("KL_mmcm_drp_servo: PH_SLEW_NS_P=%0d at PH_GAIN_LSH_P=%0d gives a phase clamp of %0d, outside (0, Ps/2 = %0d).",
           PH_SLEW_NS_P, PH_GAIN_LSH_P, PH_CLAMP_C, PH_HALF_C);
  end : g_clamp_guard

  // Ticks of the audio clock
  logic [1:0] arst_sync_r;               //! rst_n in clk_audio_i
  wire        arst_n_w = arst_sync_r[1];
  always_ff @(posedge clk_audio_i) begin : audio_rst_sync
    arst_sync_r <= {arst_sync_r[0], rst_n};
  end : audio_rst_sync

  logic [$clog2(TICK_CYC_P)-1:0] tick_div_r;
  logic                          tick_a_r;
  always_ff @(posedge clk_audio_i) begin : tick_div
    if (!arst_n_w) begin
      tick_div_r <= '0;
      tick_a_r   <= 1'b0;
    end else if (tick_div_r == $bits(tick_div_r)'(TICK_CYC_P - 1)) begin
      tick_div_r <= '0;
      tick_a_r   <= 1'b1;
    end else begin
      tick_div_r <= tick_div_r + 1'b1;
      tick_a_r   <= 1'b0;
    end
  end : tick_div

  wire tick_p_w;
  cdc_pulse u_tick_cdc (
    .src_clk    (clk_audio_i),
    .src_rst_n  (arst_n_w),
    .src_pulse  (tick_a_r),
    .dest_clk   (clk_i),
    .dest_rst_n (rst_n),
    .dest_pulse (tick_p_w)
  );

  // Levels from other clocks
  (* ASYNC_REG = "TRUE" *) logic [1:0] locked_sync_r;
  (* ASYNC_REG = "TRUE" *) logic [1:0] psbusy_sync_r;
  (* ASYNC_REG = "TRUE" *) logic [1:0] psfault_sync_r;
  logic ps_busy_ps_r;                  //! steps are still owed
  logic ps_fault_ps_r;                 //! ps_done_i did not come in time; stays until reset

  always_ff @(posedge clk_i) begin : in_syncs
    if (!rst_n) begin
      locked_sync_r  <= '0;
      psbusy_sync_r  <= '0;
      psfault_sync_r <= '0;
    end else begin
      locked_sync_r  <= {locked_sync_r[0],  mmcm_locked_i};
      psbusy_sync_r  <= {psbusy_sync_r[0],  ps_busy_ps_r};
      psfault_sync_r <= {psfault_sync_r[0], ps_fault_ps_r};
    end
  end : in_syncs

  wire mmcm_locked_s_w = locked_sync_r[1];
  wire ps_busy_s_w     = psbusy_sync_r[1];
  wire ps_fault_s_w    = psfault_sync_r[1];

  // State
  typedef enum logic [2:0] {
    IDLE_S     = 3'd0,
    VERIFY_S   = 3'd1,
    REPAIR_S   = 3'd2,
    ACQUIRE_S  = 3'd3,
    LOCKED_S   = 3'd4,
    HOLDOVER_S = 3'd5,
    FAULT_S    = 3'd6
  } servo_state_t;

  //! the accesses to the divider, for VERIFY and REPAIR
  typedef enum logic [3:0] {
    D_IDLE_S, D_RD_EN_S, D_RD_WAIT_S, D_WR_EN_S, D_WR_WAIT_S,
    D_QUIESCE_S, D_RSTON_S, D_PWR_EN_S, D_PWR_WAIT_S, D_RELOCK_S, D_GAVE_UP_S
  } drp_state_t;

  servo_state_t state_r;
  drp_state_t   dstate_r;

  wire servo_sel_w = sel_i;

  //! the open window
  logic [WIN_LOG2_P:0]      tick_cnt_r;
  logic [63:0]              win_start_r;
  logic                     win_valid_r;
  logic [1:0]               win_skip_r;   //! windows still to leave out after a start
  logic signed [31:0]       ew_r;         //! the last error
  logic [1:0]               disc_run_r;   //! windows above 1024 ppm in a row
  logic [5:0]               disc_cnt_r;   //! discarded windows, at most 63

  //! the controller
  logic signed [23:0]       integ_r, u_cmd_r;
  logic [IF_C-1:0]          integ_frac_r;  //! bits of integ_r below 1
  logic [$clog2(LOCK_WIN_P+1)-1:0] lock_cnt_r;

  //! One step of the controller per cycle; in a single cycle the path would be 22 ns long. T0 is the window's end,
  //! S1 to S7 are the values of pp_seq_r.
  logic [2:0]               pp_seq_r;     //! 0: idle
  logic                     pp_run_r;     //! this window may correct
  logic signed [63:0]       pp_d_r;       //! T0: gPTP time of the window
  logic signed [63:0]       pp_spann_r;   //! S1: minus the nominal time, in the unit of e
  logic signed [31:0]       pp_locerr_r;  //! S2: limited
  logic signed [31:0]       pp_rate_r;    //! T0: ref_rate_ns_i
  logic signed [31:0]       pp_isum_r;    //! S4: the new integrator, not limited
  logic [IF_C-1:0]          pp_ifr_r;     //! S4: its bits below 1
  logic signed [PH_TW_C-1:0] pp_ph_r;     //! T0: the phase to correct, limited; 0 when held
  logic                     pp_thr_r;     //! S4: the error is small enough for the lock
  logic signed [23:0]       pp_ig_r;      //! S5: the new integrator, limited
  logic [IF_C-1:0]          pp_igf_r;     //! S5: its bits below 1; 0 at the limit
  logic signed [31:0]       pp_un_r;      //! S5: the new trim, not limited
  logic signed [23:0]       pp_ut_r;      //! S6: limited
  logic signed [31:0]       pp_du_r;      //! S6: its change, not limited
  logic signed [31:0]       u_gain_r;     //! phase steps per tick, times 512

  //! phase steps owed, times 512, and the batch on its way to ps_clk_i
  logic signed [31:0]       acc_r;
  logic                     hs_send_r;
  logic [14:0]              hs_data_r;    //! {direction, number of steps}
  wire                      hs_rcv_w;
  logic                     ps_hold_r;    //! no steps, for a repair

  //! the divider check
  logic                     drp_pass_r;   //! all registers read so far are right
  logic                     rd_second_r;  //! 0: ClkReg1, 1: ClkReg2
  logic                     repairing_r;  //! a write follows each read
  logic [15:0]              rd_val_r;
  logic                     verified_r, mismatch_r, drp_fault_r;
  localparam int unsigned WAIT_MAX_C = (RELOCK_TOUT_P > DRP_TOUT_CYC_P) ? RELOCK_TOUT_P : DRP_TOUT_CYC_P;
  logic [$clog2(WAIT_MAX_C+1)-1:0] wait_r;     //! clocks left for the answer or the lock
  wire waiting_w  = dstate_r inside {D_RD_WAIT_S, D_PWR_WAIT_S, D_WR_WAIT_S, D_RELOCK_S};
  wire answered_w = (dstate_r == D_RELOCK_S) ? mmcm_locked_s_w : drp_rdy_i;
  logic [3:0]               rst_settle_r;

  wire [15:0] exp_val_w  = rd_second_r ? C0R2_C          : C0R1_C;
  wire [15:0] exp_mask_w = rd_second_r ? CFG_C0R2_MASK_P : CFG_C0R1_MASK_P;

  //! one register between the gPTP counter and the subtraction
  logic [63:0] ptp_q_r;
  always_ff @(posedge clk_i) begin : ptp_stage_S
    ptp_q_r <= ptp_now_i;
  end

  //! in step with ptp_q_r; win_slew_r keeps it to the end of the window
  logic phc_slew_q_r /* verilator public_flat_rd */;
  logic win_slew_r;
  always_ff @(posedge clk_i) begin : slew_sample_stage
    if (!rst_n) phc_slew_q_r <= 1'b0;
    else phc_slew_q_r <= phc_slew_active_i;
  end : slew_sample_stage

  //! In step with ptp_q_r. A step back gives a large positive difference, so it is found too. A step within 4 us
  //! of a multiple of 4.29 s is not; the limit of 1024 ppm then finds the window.
  logic ptp_jump_r;
  always_ff @(posedge clk_i) begin : ptp_jump_S
    if (!rst_n) ptp_jump_r <= 1'b0;
    else        ptp_jump_r <= (ptp_now_i[31:0] - ptp_q_r[31:0]) > STEP_DET_NS_C;
  end : ptp_jump_S

  //! Three causes to discard a window. The first can meet the others in one cycle, and both count
  wire guard_hit_w = (pp_seq_r == 3'd4) && pp_run_r &&
                     ((ew_r > GUARD_THR_C) || (ew_r < -GUARD_THR_C));
  wire step_hit_w  = ptp_jump_r && win_valid_r;
  wire slew_window_w = win_slew_r || phc_slew_q_r;
  //! not when a step already counts for the same window
  wire slew_hit_w = tick_p_w && win_valid_r &&
                    (tick_cnt_r == (WIN_LOG2_P+1)'(WIN_TICKS_C - 1)) &&
                    slew_window_w && !step_hit_w;

  function automatic logic signed [23:0] clamp_u(input logic signed [31:0] v);
    if (v > 32'(U_MAX_P))       return 24'(U_MAX_P);
    else if (v < -32'(U_MAX_P)) return 24'(-U_MAX_P);
    else                        return 24'(v);
  endfunction

  // the window ends in this cycle
  wire win_close_w = (state_r inside {ACQUIRE_S, LOCKED_S, HOLDOVER_S}) &&
                     tick_p_w && win_valid_r &&
                     (tick_cnt_r == (WIN_LOG2_P+1)'(WIN_TICKS_C - 1));
  //! What stops the phase term: not locked, switched off, the talker restarted its clock, its timestamps broke, or
  //! gPTP time steps or slews, on which the events are timed
  wire ph_hold_w = (state_r != LOCKED_S) || !ph_en_i || ref_restart_p_i ||
                   !ref_rate_valid_i || ptp_jump_r || phc_slew_q_r;

  logic [31:0]                 dom_ns_r;     //! time of the last event
  logic                        dom_fresh_r;  //! an event came since the last PDU
  //! The division by Ps, one bit per cycle; the remainder is the phase. PDUs are 2 ms apart; one that comes while
  //! it runs is not used.
  logic                        dv_busy_r;
  logic [PH_NW_C-1:0]          dv_num_r;
  logic [PH_RW_C-1:0]          dv_rem_r;
  logic [$clog2(PH_NW_C+1)-1:0] dv_cnt_r;
  //! The phase to compare a sample with: that of the last good window, or else the first sample. A phase near half
  //! a period reads as +Ps/2 or -Ps/2, and such samples would cancel; so each is first moved next to this one.
  logic signed [PH_TW_C-1:0]   ph_ref_r;
  logic                        ph_ref_v_r;
  //! the open window
  logic signed [PH_SW_C-1:0]   ph_sum_r;
  logic [PH_CW_C-1:0]          ph_cnt_r;
  logic                        ph_wok_r;     //! nothing held the term since it opened
  logic                        ph_allin_r;   //! every sample was inside 5 % of Ps
  //! the last window
  logic signed [PH_TW_C-1:0]   ph_theta_r /* verilator public_flat_rd */;
  logic                        ph_theta_v_r /* verilator public_flat_rd */;
  logic                        ph_wvalid_r;
  logic [8:0]                  ph_wcnt_r;
  logic [$clog2(PH_SETTLE_WIN_P+1)-1:0] ph_set_cnt_r;

  //! event minus timing point; 32 bits are exact up to 2^31 ns
  wire signed [31:0] ph_d_w = $signed(dom_ns_r - ref_ts_ns_i);
  wire ph_d_ok_w = (ph_d_w <  (32'sd1 <<< PH_DLIM_LOG2_C)) &&
                   (ph_d_w > -(32'sd1 <<< PH_DLIM_LOG2_C));
  //! three times that, plus the offset; positive inside the range
  wire [PH_NW_C+1:0] ph_num_w = (PH_NW_C+2)'(ph_d_w) * (PH_NW_C+2)'(PH_DEN_C)
                              + (PH_NW_C+2)'(PH_OFS_C);

  wire [PH_RW_C-1:0] dv_rsh_w = {dv_rem_r[PH_RW_C-2:0], dv_num_r[PH_NW_C-1]};
  wire               dv_ge_w  = (dv_rsh_w >= PH_RW_C'(PS_U_C));
  wire               dv_done_w = dv_busy_r && (dv_cnt_r == '0);

  //! the remainder, from [0, Ps) into [-Ps/2, Ps/2)
  wire signed [PH_TW_C-1:0] ph_fold_w =
      (dv_rem_r >= PH_RW_C'(PH_HALF_C)) ? PH_TW_C'($signed({1'b0, dv_rem_r}) - PS_U_C)
                                        : PH_TW_C'($signed({1'b0, dv_rem_r}));
  wire ph_acc_w = dv_done_w;
  wire ph_s_in_w = (ph_fold_w < PH_TW_C'(PH_BAND_C)) && (ph_fold_w > -PH_TW_C'(PH_BAND_C));

  //! The sample, moved by one period if that brings it nearer to ph_ref_r. Both lie in [-Ps/2, Ps/2), so one
  //! period is enough, and it goes towards the side of the reference.
  wire                      ph_ref_up_w = !ph_ref_r[PH_TW_C-1];
  wire signed [PH_TW_C:0]   ph_edge_w   = ph_ref_up_w ? (PH_TW_C+1)'(ph_ref_r) - (PH_TW_C+1)'(PH_HALF_C)
                                                      : (PH_TW_C+1)'(ph_ref_r) + (PH_TW_C+1)'(PH_HALF_C);
  wire                      ph_wrap_w   = ph_ref_v_r && (ph_ref_up_w ? ((PH_TW_C+1)'(ph_fold_w) <  ph_edge_w)
                                                                     : ((PH_TW_C+1)'(ph_fold_w) >= ph_edge_w));
  wire signed [PH_UW_C-1:0] ph_unw_w    = !ph_wrap_w  ? PH_UW_C'(ph_fold_w)
                                        : ph_ref_up_w ? PH_UW_C'(ph_fold_w) + PH_UW_C'(PS_U_C)
                                                      : PH_UW_C'(ph_fold_w) - PH_UW_C'(PS_U_C);

  //! the window's phase, brought back into [-Ps/2, Ps/2) so that it is corrected the short way
  wire signed [PH_UW_C-1:0] ph_wraw_w  = PH_UW_C'(ph_sum_r >>> PH_NOM_LOG2_C);
  wire signed [PH_TW_C-1:0] ph_wmean_w =
      (ph_wraw_w >= PH_UW_C'(PH_HALF_C))  ? PH_TW_C'(ph_wraw_w - PH_UW_C'(PS_U_C))
    : (ph_wraw_w < -PH_UW_C'(PH_HALF_C))  ? PH_TW_C'(ph_wraw_w + PH_UW_C'(PS_U_C))
                                          : PH_TW_C'(ph_wraw_w);
  //! It counts with enough PDUs and without a hold. For "settled" it must be full, less one PDU at the border, and
  //! every sample must be inside 5 %: a mean could hide samples outside.
  wire ph_wok_close_w = ph_wok_r && !ph_hold_w && (ph_cnt_r >= PH_CW_C'(PH_MIN_PDU_P));
  wire ph_wfull_w     = (ph_cnt_r >= PH_CW_C'(PH_NOM_PDU_C - 1));
  wire ph_inband_w    = (ph_wmean_w < PH_TW_C'(PH_BAND_C)) && (ph_wmean_w > -PH_TW_C'(PH_BAND_C))
                        && ph_allin_r;

  always_ff @(posedge clk_i) begin : phase_det
    if (!rst_n || state_r == IDLE_S) begin
      dom_ns_r    <= '0;  dom_fresh_r <= 1'b0;
      dv_busy_r   <= 1'b0; dv_num_r <= '0;   dv_rem_r <= '0;   dv_cnt_r <= '0;
      ph_ref_r    <= '0;   ph_ref_v_r <= 1'b0;
      ph_sum_r    <= '0;   ph_cnt_r  <= '0;   ph_wok_r <= 1'b0;  ph_allin_r <= 1'b0;
      ph_theta_r  <= '0;   ph_theta_v_r <= 1'b0;
      ph_wvalid_r <= 1'b0; ph_wcnt_r <= '0;   ph_set_cnt_r <= '0;
    end else begin
      if (dom_ev_p_i) begin
        dom_ns_r    <= dom_ns_i;
        dom_fresh_r <= 1'b1;
      end

      //! not without a new event (the grid stands still), nor out of range
      if (ref_ts_p_i) begin
        dom_fresh_r <= dom_ev_p_i;
        if (dom_fresh_r && ph_d_ok_w && !dv_busy_r) begin
          dv_busy_r <= 1'b1;
          dv_num_r  <= PH_NW_C'(ph_num_w);
          dv_rem_r  <= '0;
          dv_cnt_r  <= ($bits(dv_cnt_r))'(PH_NW_C);
        end
      end

      if (dv_busy_r) begin
        if (dv_cnt_r != '0) begin
          dv_rem_r <= dv_ge_w ? (dv_rsh_w - PH_RW_C'(PS_U_C)) : dv_rsh_w;
          dv_num_r <= {dv_num_r[PH_NW_C-2:0], 1'b0};
          dv_cnt_r <= dv_cnt_r - 1'b1;
        end else begin
          dv_busy_r <= 1'b0;
        end
      end

      //! A sample that is ready in the closing cycle belongs to the next window. Every sample counts for the 5 %,
      //! also those above the limit of 264.
      if (win_close_w) begin
        ph_wcnt_r    <= 9'(ph_cnt_r);             //! at most PH_CAP_C
        ph_wvalid_r  <= ph_wok_close_w;
        ph_theta_v_r <= ph_wok_close_w;
        if (ph_wok_close_w) begin
          ph_theta_r <= ph_wmean_w;
          ph_ref_r   <= ph_wmean_w;
          ph_ref_v_r <= 1'b1;
        end else if (ph_acc_w && !ph_ref_v_r) begin
          ph_ref_r   <= ph_fold_w;
          ph_ref_v_r <= 1'b1;
        end
        if (ph_wok_close_w && ph_wfull_w && ph_inband_w) begin
          if (ph_set_cnt_r != ($bits(ph_set_cnt_r))'(PH_SETTLE_WIN_P))
            ph_set_cnt_r <= ph_set_cnt_r + 1'b1;
        end else begin
          ph_set_cnt_r <= '0;
        end
        ph_sum_r   <= ph_acc_w ? PH_SW_C'(ph_unw_w) : '0;
        ph_cnt_r   <= ph_acc_w ? PH_CW_C'(1) : '0;
        ph_allin_r <= ph_acc_w ? ph_s_in_w : 1'b1;
        ph_wok_r   <= 1'b1;
      end else if (ph_acc_w) begin
        if (ph_cnt_r != PH_CW_C'(PH_CAP_C)) begin
          ph_sum_r <= ph_sum_r + PH_SW_C'(ph_unw_w);
          ph_cnt_r <= ph_cnt_r + 1'b1;
        end
        if (!ph_s_in_w) ph_allin_r <= 1'b0;
        if (!ph_ref_v_r) begin
          ph_ref_r   <= ph_fold_w;
          ph_ref_v_r <= 1'b1;
        end
      end

      //! A hold ends the correction and spoils the open window; the next sample is a new reference. This stands last,
      //! so it wins.
      if (ph_hold_w) begin
        ph_wok_r     <= 1'b0;
        ph_theta_v_r <= 1'b0;
        ph_set_cnt_r <= '0;
        ph_ref_v_r   <= 1'b0;
      end
    end
  end : phase_det

  //! integrator, half the error and the phase, all with IF_C bits below 1; 40 bits hold any error
  wire signed [39:0] pi_isum_x_w =
      40'(signed'({integ_r, integ_frac_r}))
    + (40'(ew_r) <<< (IF_C - KI_SHIFT_P))
    + (40'(pp_ph_r) <<< PH_GAIN_LSH_P);

  always_ff @(posedge clk_i) begin : servo_engine
    if (!rst_n) begin
      state_r  <= IDLE_S;   dstate_r <= D_IDLE_S;
      tick_cnt_r <= '0;     win_start_r <= '0;
      win_valid_r <= 1'b0;  win_skip_r <= '0;
      win_slew_r <= 1'b0;
      disc_run_r <= '0;     disc_cnt_r <= '0;
      ew_r <= '0;           integ_r <= '0;      u_cmd_r <= '0;
      integ_frac_r <= '0;
      lock_cnt_r <= '0;     acc_r <= '0;
      hs_send_r <= 1'b0;    hs_data_r <= '0;    ps_hold_r <= 1'b0;
      drp_addr_o <= '0;     drp_en_o <= 1'b0;   drp_we_o <= 1'b0;
      drp_di_o <= '0;       mmcm_rst_o <= 1'b0;
      drp_pass_r <= 1'b0;   rd_second_r <= 1'b0; repairing_r <= 1'b0;
      rd_val_r <= '0;       verified_r <= 1'b0; mismatch_r <= 1'b0;
      drp_fault_r <= 1'b0;  wait_r <= '0;       rst_settle_r <= '0;
      pp_seq_r <= '0;       pp_run_r <= 1'b0;
      pp_d_r <= '0;         pp_spann_r <= '0;   pp_locerr_r <= '0;
      pp_rate_r <= '0;      pp_isum_r <= '0;    pp_thr_r <= 1'b0;
      pp_ifr_r <= '0;       pp_ph_r <= '0;      pp_igf_r <= '0;
      pp_ig_r <= '0;        pp_un_r <= '0;      pp_ut_r <= '0;
      pp_du_r <= '0;        u_gain_r <= '0;
    end else begin
      drp_en_o <= 1'b0;
      drp_we_o <= 1'b0;
      if (hs_send_r && hs_rcv_w) hs_send_r <= 1'b0;
      //! a register of its own, so that the product and the sum are not one path
      u_gain_r <= 32'(u_cmd_r) * 32'(GAIN_NUM_P);

      // ---- the state ----
      unique case (state_r)
        IDLE_S: begin
          u_cmd_r <= '0; integ_r <= '0; acc_r <= '0;
          integ_frac_r <= '0;
          win_valid_r <= 1'b0; lock_cnt_r <= '0;
          disc_run_r <= '0; disc_cnt_r <= '0;
          verified_r <= 1'b0; mismatch_r <= 1'b0; drp_fault_r <= 1'b0;
          mmcm_rst_o <= 1'b0; ps_hold_r <= 1'b0;
          if (servo_sel_w && ref_locked_i) begin
            state_r     <= VERIFY_S;
            dstate_r    <= D_RD_EN_S;
            rd_second_r <= 1'b0;
            drp_pass_r  <= 1'b1;
            repairing_r <= 1'b0;
          end
        end

        //! The accesses below end both, and a deselection waits for that (#1198): stopped halfway, a repair leaves
        //! an open access and a half-written divider. ACQUIRE and FAULT then go to IDLE, but see D_GAVE_UP
        VERIFY_S, REPAIR_S: ;

        ACQUIRE_S, LOCKED_S: begin
          if (!servo_sel_w)          state_r <= IDLE_S;
          else if (!ref_locked_i)    state_r <= HOLDOVER_S;
          else if (state_r == ACQUIRE_S && lock_cnt_r >=
                   ($bits(lock_cnt_r))'(LOCK_WIN_P)) state_r <= LOCKED_S;
          else if (state_r == LOCKED_S && lock_cnt_r == '0)
                                     state_r <= ACQUIRE_S;
        end

        HOLDOVER_S: begin
          //! the trim stays, and the steps go on below
          if (!servo_sel_w)          state_r <= IDLE_S;
          else if (ref_locked_i) begin
            state_r    <= ACQUIRE_S;
            win_skip_r <= 2'd2;      //! the reference needs new intervals
            lock_cnt_r <= '0;
          end
        end

        FAULT_S: begin
          mmcm_rst_o <= 1'b0;
          if (!servo_sel_w && dstate_r != D_GAVE_UP_S) state_r <= IDLE_S;
        end

        default: state_r <= IDLE_S;
      endcase

      //! one slewed sample is enough. The sample at a border belongs to both windows
      if (!win_valid_r) win_slew_r <= 1'b0;
      else if (phc_slew_q_r) win_slew_r <= 1'b1;

      // ---- the window and the controller ----
      if (state_r inside {ACQUIRE_S, LOCKED_S, HOLDOVER_S}) begin
        if (tick_p_w) begin
          if (!win_valid_r) begin
            win_start_r <= ptp_q_r;
            win_valid_r <= 1'b1;
            win_slew_r <= phc_slew_q_r;
            tick_cnt_r  <= '0;
          end else if (tick_cnt_r == (WIN_LOG2_P+1)'(WIN_TICKS_C - 1)) begin
            //! T0
            tick_cnt_r  <= '0;
            win_start_r <= ptp_q_r;
            pp_d_r      <= $signed(ptp_q_r - win_start_r);
            pp_rate_r   <= ref_rate_ns_i;
            //! A hold in this very cycle clears ph_theta_v_r only in the next one, so it is asked for here too
            pp_ph_r     <= (!ph_theta_v_r || ph_hold_w) ? '0
                         : (ph_theta_r >  PH_TW_C'(PH_CLAMP_C)) ?  PH_TW_C'(PH_CLAMP_C)
                         : (ph_theta_r < -PH_TW_C'(PH_CLAMP_C)) ? -PH_TW_C'(PH_CLAMP_C)
                                                                 :  ph_theta_r;
            win_slew_r  <= phc_slew_q_r;
            pp_run_r    <= (win_skip_r == '0) && (state_r != HOLDOVER_S)
                           && !slew_window_w
                           && ref_rate_valid_i;
            pp_seq_r    <= 3'd1;
            if (win_skip_r != '0)
              win_skip_r <= win_skip_r - 2'd1;
          end else begin
            tick_cnt_r <= tick_cnt_r + 1'b1;
          end

        end

        unique case (pp_seq_r)
          3'd0: ;
          3'd1: begin : pi_norm_S
            pp_spann_r <= (pp_d_r - $signed(NOM_WIN_NS_P)) <<< NORM_SHIFT_P;
            pp_seq_r   <= 3'd2;
          end : pi_norm_S
          3'd2: begin : pi_eclamp_S
            //! an audio clock that has stopped must not overflow the sums
            pp_locerr_r <= (pp_spann_r >  64'(ECLAMP_C)) ?  ECLAMP_C
                         : (pp_spann_r < -64'(ECLAMP_C)) ? -ECLAMP_C
                         : 32'(pp_spann_r);
            pp_seq_r    <= 3'd3;
          end : pi_eclamp_S
          3'd3: begin : pi_err_S
            ew_r     <= pp_locerr_r - pp_rate_r;
            pp_seq_r <= 3'd4;
          end : pi_err_S
          3'd4: begin : pi_isum_S
            pp_isum_r <= 32'(pi_isum_x_w >>> IF_C);
            pp_ifr_r  <= pi_isum_x_w[IF_C-1:0];
            pp_thr_r  <= (ew_r < LOCK_THR_P) && (ew_r > -LOCK_THR_P);
            //! discarded; after DISC_MAX_C in a row the window starts anew, and the trim stays
            if (guard_hit_w) begin
              pp_run_r <= 1'b0;
              if (disc_run_r == 2'(DISC_MAX_C - 1)) begin
                win_valid_r <= 1'b0;
                disc_run_r  <= '0;
              end else begin
                disc_run_r <= disc_run_r + 2'd1;
              end
            end
            pp_seq_r  <= 3'd5;
          end : pi_isum_S
          3'd5: begin : pi_pterm_S
            pp_ig_r  <= clamp_u(pp_isum_r);
            pp_igf_r <= (32'(clamp_u(pp_isum_r)) == pp_isum_r) ? pp_ifr_r : '0;
            pp_un_r  <= 32'(clamp_u(pp_isum_r)) + (ew_r >>> KP_SHIFT_P);
            pp_seq_r <= 3'd6;
          end : pi_pterm_S
          3'd6: begin : pi_uclamp_S
            pp_ut_r  <= clamp_u(pp_un_r);
            pp_du_r  <= 32'(clamp_u(pp_un_r)) - 32'(u_cmd_r);
            pp_seq_r <= 3'd7;
          end : pi_uclamp_S
          3'd7: begin : pi_wb_S
            if (pp_run_r) begin
              disc_run_r <= '0;
              if (pp_du_r > 32'(SLEW_MAX_P))
                u_cmd_r <= u_cmd_r + 24'(SLEW_MAX_P);
              else if (pp_du_r < -32'(SLEW_MAX_P))
                u_cmd_r <= u_cmd_r - 24'(SLEW_MAX_P);
              else
                u_cmd_r <= pp_ut_r;
              integ_r <= pp_ig_r;
              integ_frac_r <= pp_igf_r;
              if (pp_thr_r) begin
                if (lock_cnt_r != ($bits(lock_cnt_r))'(LOCK_WIN_P))
                  lock_cnt_r <= lock_cnt_r + 1'b1;
              end else begin
                lock_cnt_r <= '0;
              end
            end
            pp_seq_r <= '0;
          end : pi_wb_S
          default: pp_seq_r <= '0;
        endcase

        //! The step lies in the open window, so the next tick starts a new one. If the window ended in this cycle,
        //! its sequence may not correct. One that began earlier ended before the step and goes on. This stands after
        //! both, so it wins.
        if (step_hit_w) begin
          win_valid_r <= 1'b0;
          disc_run_r  <= '0;
          if (pp_seq_r == '0) pp_run_r <= 1'b0;
        end

        if (slew_hit_w) disc_run_r <= '0;

        begin : disc_tally
          automatic logic [6:0] n_v;
          n_v = 7'(disc_cnt_r) + 7'(guard_hit_w) + 7'(step_hit_w) + 7'(slew_hit_w);
          disc_cnt_r <= (n_v > 7'h3F) ? 6'h3F : n_v[5:0];
        end : disc_tally

        //! Phase steps: each tick adds to those owed, and a batch takes its number away. Both can happen in one
        //! cycle, so there is one assignment.
        begin : dispatch
          automatic logic signed [31:0] a_v, b_v;
          a_v = acc_r;
          if (tick_p_w && !ps_hold_r)
            a_v = a_v + u_gain_r;
          if (!hs_send_r && !ps_busy_s_w && !ps_hold_r) begin
            b_v = acc_r >>> 9;
            if (b_v > 32'sd16383)  b_v = 32'sd16383;
            if (b_v < -32'sd16383) b_v = -32'sd16383;
            if (b_v != 0) begin
              //! faster means fewer delay steps, so the direction is 0 (UG472)
              hs_data_r <= (b_v > 0) ? {ps_invert_i,  14'(b_v)}
                                     : {~ps_invert_i, 14'(-b_v)};
              hs_send_r <= 1'b1;
              a_v       = a_v - (b_v <<< 9);
            end
          end
          acc_r <= a_v;
        end : dispatch
      end else begin
        //! only IDLE can interrupt a sequence, and it clears the trim anyway
        pp_seq_r <= '0;
      end

      // ---- the divider ----
      unique case (dstate_r)
        //! D_GAVE_UP: the access is still open in the MMCM, and its late answer would pass
        //! for the next one's. So none begins, and FAULT stays, until a reset (#1227)
        D_IDLE_S, D_GAVE_UP_S: ;

        D_RD_EN_S: begin
          drp_addr_o <= rd_second_r ? DADDR_C0R2_C : DADDR_C0R1_C;
          drp_en_o   <= 1'b1;
          wait_r     <= ($bits(wait_r))'(DRP_TOUT_CYC_P);
          dstate_r   <= D_RD_WAIT_S;
        end
        D_RD_WAIT_S: if (drp_rdy_i) begin
          rd_val_r <= drp_do_i;
          if ((drp_do_i & exp_mask_w) != (exp_val_w & exp_mask_w))
            drp_pass_r <= 1'b0;
          if (repairing_r) begin
            dstate_r <= D_WR_EN_S;
          end else if (!rd_second_r) begin
            rd_second_r <= 1'b1;
            dstate_r    <= D_RD_EN_S;
          end else if (drp_pass_r &&
                       ((drp_do_i & exp_mask_w) == (exp_val_w & exp_mask_w)))
          begin
            verified_r <= 1'b1;
            dstate_r   <= D_IDLE_S;
            state_r    <= ACQUIRE_S;
            win_valid_r <= 1'b0;
            win_skip_r  <= 2'd1;
          end else begin
            mismatch_r <= 1'b1;
            if (!servo_sel_w) begin        //! no repair begins without a source
              dstate_r    <= D_IDLE_S;
              state_r     <= IDLE_S;
            end else if (auto_repair_i) begin
              state_r     <= REPAIR_S;
              ps_hold_r   <= 1'b1;
              dstate_r    <= D_QUIESCE_S;
            end else begin
              //! the mismatch is only reported; the servo works with the divider as it is
              dstate_r    <= D_IDLE_S;
              state_r     <= ACQUIRE_S;
              win_valid_r <= 1'b0;
              win_skip_r  <= 2'd1;
            end
          end
        end

        //! The repair, in the order of XAPP888: no phase steps, reset on, PowerReg, read and write each register,
        //! reset off, wait for the lock
        D_QUIESCE_S: if (!ps_busy_s_w && !hs_send_r) begin
          mmcm_rst_o   <= 1'b1;
          rst_settle_r <= 4'd15;
          dstate_r     <= D_RSTON_S;
        end
        D_RSTON_S: begin
          if (rst_settle_r == '0) dstate_r <= D_PWR_EN_S;
          else                    rst_settle_r <= rst_settle_r - 4'd1;
        end
        D_PWR_EN_S: begin
          drp_addr_o <= DADDR_POWER_C;
          drp_di_o   <= POWER_ALL_C;
          drp_en_o   <= 1'b1;
          drp_we_o   <= 1'b1;
          wait_r     <= ($bits(wait_r))'(DRP_TOUT_CYC_P);
          dstate_r   <= D_PWR_WAIT_S;
        end
        D_PWR_WAIT_S: if (drp_rdy_i) begin
          rd_second_r <= 1'b0;
          dstate_r    <= D_RD_EN_S;
        end
        D_WR_EN_S: begin
          //! every bit outside the mask goes back as it was read
          drp_addr_o <= rd_second_r ? DADDR_C0R2_C : DADDR_C0R1_C;
          drp_di_o   <= (rd_val_r & ~exp_mask_w) | (exp_val_w & exp_mask_w);
          drp_en_o   <= 1'b1;
          drp_we_o   <= 1'b1;
          wait_r     <= ($bits(wait_r))'(DRP_TOUT_CYC_P);
          dstate_r   <= D_WR_WAIT_S;
        end
        D_WR_WAIT_S: if (drp_rdy_i) begin
          if (!rd_second_r) begin
            rd_second_r <= 1'b1;
            dstate_r    <= D_RD_EN_S;
          end else begin
            mmcm_rst_o <= 1'b0;
            wait_r     <= ($bits(wait_r))'(RELOCK_TOUT_P);
            dstate_r   <= D_RELOCK_S;
          end
        end
        D_RELOCK_S: begin
          if (answered_w) begin
            verified_r  <= 1'b1;
            ps_hold_r   <= 1'b0;
            dstate_r    <= D_IDLE_S;
            state_r     <= ACQUIRE_S;
            win_valid_r <= 1'b0;
            win_skip_r  <= 2'd1;
          end
        end

        default: dstate_r <= D_IDLE_S;
      endcase

      //! every wait ends (#1227), and FAULT then releases the MMCM's reset
      if (waiting_w && !answered_w) begin
        if (wait_r == '0) begin
          drp_fault_r <= 1'b1;
          ps_hold_r   <= 1'b0;
          dstate_r    <= (dstate_r == D_RELOCK_S) ? D_IDLE_S : D_GAVE_UP_S;
          state_r     <= FAULT_S;
        end else begin
          wait_r <= wait_r - 1'b1;
        end
      end

      if (state_r == REPAIR_S && dstate_r == D_QUIESCE_S)
        repairing_r <= 1'b1;
      if (state_r inside {IDLE_S, ACQUIRE_S})
        repairing_r <= 1'b0;
    end
  end : servo_engine

  // rst_n in ps_clk_i. ASYNC_REG keeps the two registers together, and the build cuts the path to the first
  // (#817).
  (* ASYNC_REG = "TRUE" *) logic [1:0] psrst_sync_r;
  wire        psrst_n_w = psrst_sync_r[1];
  always_ff @(posedge ps_clk_i) begin : ps_rst_sync
    psrst_sync_r <= {psrst_sync_r[0], rst_n};
  end : ps_rst_sync

  wire [14:0] ps_cmd_w;
  wire        ps_req_w;
  cdc_handshake #(.WIDTH(15)) u_batch_hs (
    .src_clk    (clk_i),
    .src_rst_n  (rst_n),
    .src_in     (hs_data_r),
    .src_send   (hs_send_r),
    .src_rcv    (hs_rcv_w),
    .dest_clk   (ps_clk_i),
    .dest_rst_n (psrst_n_w),
    .dest_out   (ps_cmd_w),
    .dest_req   (ps_req_w)
  );

  // The steps, one after the other: ps_en_o, then wait for ps_done_i. One batch can wait in pend_r, because the
  // servo may see the acknowledge of a batch before it sees "busy".
  typedef enum logic [1:0] { P_IDLE_S, P_EN_S, P_WAIT_S } ps_state_t;
  ps_state_t                    pstate_r;
  logic [13:0]                  ps_cnt_r;
  logic                         ps_dir_r;
  logic                         pend_v_r;
  logic [14:0]                  pend_r;
  logic [$clog2(PS_TOUT_CYC_P+1)-1:0] ps_wd_r;

  always_ff @(posedge ps_clk_i) begin : ps_runner
    if (!psrst_n_w) begin
      pstate_r <= P_IDLE_S;
      ps_en_o <= 1'b0; ps_incdec_o <= 1'b0;
      ps_cnt_r <= '0;  ps_dir_r <= 1'b0;
      pend_v_r <= 1'b0; pend_r <= '0;
      ps_busy_ps_r <= 1'b0; ps_fault_ps_r <= 1'b0;
      ps_wd_r <= '0;
    end else begin
      ps_en_o <= 1'b0;
      if (ps_req_w) begin
        pend_v_r <= 1'b1;
        pend_r   <= ps_cmd_w;
      end

      unique case (pstate_r)
        P_IDLE_S: begin
          ps_busy_ps_r <= pend_v_r || ps_req_w;
          if (pend_v_r) begin
            ps_dir_r <= pend_r[14];
            ps_cnt_r <= pend_r[13:0];
            pend_v_r <= ps_req_w;        //! consumed (unless refilled now)
            pstate_r <= P_EN_S;
          end
        end
        P_EN_S: begin
          ps_busy_ps_r <= 1'b1;
          //! one cycle per step (UG472)
          ps_en_o     <= 1'b1;
          ps_incdec_o <= ps_dir_r;
          ps_wd_r     <= ($bits(ps_wd_r))'(PS_TOUT_CYC_P);
          pstate_r    <= P_WAIT_S;
        end
        P_WAIT_S: begin
          if (ps_done_i) begin
            if (ps_cnt_r <= 14'd1) pstate_r <= P_IDLE_S;
            else begin
              ps_cnt_r <= ps_cnt_r - 14'd1;
              pstate_r <= P_EN_S;
            end
          end else if (ps_wd_r == '0) begin
            ps_fault_ps_r <= 1'b1;       //! sticky: PSDONE never came
            pstate_r      <= P_IDLE_S;
          end else begin
            ps_wd_r <= ps_wd_r - 1'b1;
          end
        end
        default: pstate_r <= P_IDLE_S;
      endcase
    end
  end : ps_runner

  // The status words
  wire signed [15:0] trim_w = 16'(u_cmd_r >>> 5);  //! in 1/16 ppm
  assign locked_o = (state_r == LOCKED_S);
  assign ph_settled_o = ph_theta_v_r &&
                        (ph_set_cnt_r == ($bits(ph_set_cnt_r))'(PH_SETTLE_WIN_P));
  assign phase_o = {ph_wcnt_r,                    //! [31:23] last window's PDUs
                    ph_wvalid_r,                  //! [22]    that window valid
                    ph_settled_o,                 //! [21]    settled (10.8 band)
                    ph_theta_v_r,                 //! [20]    engaged
                    20'(ph_theta_r)};             //! [19:0]  signed phase, 1/3 ns
  assign status_o = {trim_w,                       //! [31:16] signed trim
                     disc_cnt_r,                   //! [15:10] guard + step + slew discards
                     ph_settled_o,                 //! [9]     phase settled (#632)
                     drp_fault_r,                  //! [8]
                     ps_fault_s_w,                 //! [7]
                     (ps_busy_s_w | hs_send_r),    //! [6]
                     mmcm_locked_s_w,              //! [5]
                     mismatch_r,                   //! [4]
                     verified_r,                   //! [3]
                     state_r};                     //! [2:0]

endmodule

`default_nettype wire
