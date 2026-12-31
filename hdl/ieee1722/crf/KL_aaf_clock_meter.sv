/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 *
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * KL_aaf_clock_meter: measures the media clock of one selected AAF Stream
 * Input from its presentation timestamps (IEEE 1722-2016 4.3.2). The rate has
 * the unit of KL_crf_rx's, so KL_mmcm_drp_servo follows either.
 *
 * Consumed PDU: one of the followed listener: AAF, tv set, INT_32BIT, 48 kHz,
 * sp clear, 6 samples. Neither the number of channels nor bit_depth is held to
 * the Base formats, because the clock does not depend on them.
 *
 * Group: 16 PDUs, 2 ms, those whose sequence_num modulo 16 runs from 0 to 15.
 * Its pick is the mean of its timestamps, referred to its first PDU.
 *
 * History: the picks since the last restart. One group in 256 leaves a
 * snapshot. The rate is the difference across 8 snapshots, 4.096 s. A tu edge,
 * or a timestamp or a pick too far from its place, restarts the history.
 *
 * Lost PDU: it voids its group and restarts nothing. The next pick is checked
 * across the one missing group; two missing groups restart the history.
 *
 * Era: the measurement of one stream. A new era clears the history, the
 * settle count and the references for mr and tu. It starts when AAF following
 * is selected, the followed listener changes or is bound, or no PDU was
 * consumed for 100 ms.
 *
 * Lock: set by 8 consumed PDUs in sequence, not counting one that shows a gap.
 * 100 ms without a consumed PDU clears it, and only that pulses disrupt_p_o. A
 * change of source clears it too; KL_media_clock_restart declares it.
 *
 * Reasons and numbers: docs/design/MEDIA_CLOCK_FOLLOWING.md, "Measuring an AAF
 * stream's media clock" (#629).
 */

`default_nettype none

module KL_aaf_clock_meter
  import avtp_subtype_pkg::*;
#(
  //! clk_i frequency in Hz, for the 100 ms timeout
  parameter int unsigned CLK_FREQ_HZ_P = 50_000_000,
  //! AAF listeners the parser's match index can name
  parameter int unsigned N_LISTENERS_P = 1,
  localparam int unsigned IDXW_P = (N_LISTENERS_P <= 1) ? 1 : $clog2(N_LISTENERS_P)
)(
  //! the only clock; every port is synchronous to it
  input  wire                     clk_i,
  //! synchronous reset, active low: clears every register but the snapshot ring
  input  wire                     rst_n,

  //! AAF following is selected; low holds the meter without lock, rate or pulse
  input  wire                     en_i,
  //! the followed AAF listener
  input  wire [IDXW_P-1:0]        follow_idx_i,
  //! per listener, one-cycle pulse: it was bound
  input  wire [N_LISTENERS_P-1:0] bind_rise_i,
  //! per listener, stopped (Milan v1.2 5.3.8.7): its PDUs are not consumed
  input  wire [N_LISTENERS_P-1:0] stopped_i,

  //! the parsed PDU, valid with match_p_i
  input  wire                     match_p_i,    //! one-cycle pulse: a frame matched the listener match_idx_i
  input  wire [IDXW_P-1:0]        match_idx_i,  //! the listener, valid with match_p_i
  //! AVTP subtype; only AAF is consumed
  input  wire [7:0]               subtype_i,
  input  wire                     tv_i,         //! timestamp valid
  input  wire                     tu_i,         //! timestamp uncertain, of the common header
  input  wire                     mr_i,         //! media clock restart
  input  wire [7:0]               seq_i,        //! sequence_num
  input  wire [31:0]              ts_ns_i,      //! avtp_timestamp (gPTP ns)
  //! AAF format-specific header, octet 16 of the PDU in [63:56] (IEEE 1722-2016 Figure 26)
  input  wire [63:0]              fsh_i,

  //! set by 8 consumed PDUs in sequence, cleared by 100 ms without one
  output logic                    locked_o,
  //! gPTP ns that 512 ms of the talker's media time take, minus 512 ms; the
  //! mean over 4.096 s. Valid only with rate_valid_o: it holds the last value
  output logic signed [31:0]      rate_ns_o,
  output wire                     rate_valid_o, //! the history is 4.096 s long
  output wire                     tu_o,         //! tu of the last consumed PDU
  //! one-cycle pulse: the 100 ms timeout cleared the lock
  output logic                    disrupt_p_o,
  //! one-cycle pulse: the received mr changed
  output logic                    mr_toggle_p_o,
  //! the largest deviation of a timestamp from its place in the group, in ns,
  //! up to 65535; cleared when an era starts
  output wire  [15:0]             max_dev_ns_o,
  //! [15:8] history restarts by a tu edge, a timestamp or a pick, wrapping;
  //! [7:4] followed listener; [2] selected; [1] rate valid; [0] locked
  output wire  [15:0]             status_o
);

  // ---- Constants of the format and of the group ----
  // IEEE 1722-2016 Table 9, INT_32BIT, and Table 11, 48 kHz
  localparam logic [7:0] AAF_FMT_INT32_C = 8'h02;
  localparam logic [3:0] AAF_NSR_48K_C   = 4'h5;
  // Milan v1.2 6.2
  localparam int unsigned FS_HZ_C          = 48_000;
  localparam int unsigned SMP_PER_PDU_C    = 6;
  localparam int unsigned SAMPLE_OCTETS_C  = 4;
  localparam int unsigned PDU_OCTETS_PER_CH_C = SMP_PER_PDU_C * SAMPLE_OCTETS_C;
  // 64 bits, because 6e9 does not fit in 32
  localparam longint unsigned SMP_NS_X_FS_C = 64'(SMP_PER_PDU_C) * 64'd1_000_000_000;
  localparam int unsigned PDU_NS_C = 32'(SMP_NS_X_FS_C / 64'(FS_HZ_C));
  // 16 PDUs hold 96 samples, the CRF timestamp_interval (Milan v1.2 7.3.2)
  localparam int unsigned GRP_LOG2_C = 4;
  localparam int unsigned GRP_NS_C   = PDU_NS_C << GRP_LOG2_C;
  // from the group's first PDU to its last
  localparam int unsigned GRP_LAST_NS_C = GRP_NS_C - PDU_NS_C;
  // a snapshot every 256 groups, 512 ms, the servo's window; 8 in the ring
  localparam int unsigned SNAP_LOG2_C = 8;
  localparam int unsigned RING_LOG2_C = 3;
  localparam logic [31:0] NOM_SNAP_NS_C = 32'(GRP_NS_C) << SNAP_LOG2_C;
  localparam logic [31:0] NOM_SPAN_NS_C = NOM_SNAP_NS_C << RING_LOG2_C;
  // The jump bound limits the distance of two picks, and each timestamp against
  // its place in the group. It is two picks, each off by up to TS_ERR_NS_C, and
  // the drift over one group at 200 ppm of trim of the local gPTP clock and
  // 100 ppm of oscillator margin, rounded up to a power of two. TS_ERR_NS_C is
  // 5 % of a sample period (IEEE 1722-2016 10.8, Equation (15)) and 384 ns for
  // the CRF timing points the talker follows.
  localparam int unsigned EQ15_NS_C   = (1_000_000_000 / FS_HZ_C + 19) / 20;
  localparam int unsigned TS_ERR_NS_C = EQ15_NS_C + 384;
  localparam int unsigned DRIFT_NS_C  =
    (GRP_NS_C * (200 + 100) + (1_000_000 - 100) - 1) / (1_000_000 - 100);
  localparam int unsigned JUMP_NS_C   =
    1 << $clog2(2 * TS_ERR_NS_C + DRIFT_NS_C);
  // the bound across one missing group: wide enough for the error above, and
  // small enough to catch a step of half a sample; g_gap_window checks both.
  // In its message k is the number of groups between the picks, J is
  // TS_ERR_NS_C and d is DRIFT_NS_C.
  localparam int unsigned GAP_NS_C    = 5120;
  localparam int unsigned HALF_SMP_NS_C = 1_000_000_000 / FS_HZ_C / 2;
  localparam int unsigned SETTLE_C    = 8;
  localparam int unsigned TOUT_CYC_C  = CLK_FREQ_HZ_P / 10;
  localparam int unsigned TOUTW_C     = $clog2(TOUT_CYC_C + 1);

  if (64'(PDU_NS_C) * 64'(FS_HZ_C) != SMP_NS_X_FS_C) begin : g_pdu_exact
    $error("KL_aaf_clock_meter: 6 samples at 48 kHz must be an exact whole number of ns per PDU.");
  end : g_pdu_exact
  if (!(2 * TS_ERR_NS_C + 2 * DRIFT_NS_C <= GAP_NS_C &&
        GAP_NS_C + 2 * TS_ERR_NS_C + 2 * DRIFT_NS_C < HALF_SMP_NS_C)) begin : g_gap_window
    $error("KL_aaf_clock_meter: GAP_NS_C=%0d is outside the k = 2 window [2J + 2d, half sample - 2J - 2d) = [%0d, %0d).",
           GAP_NS_C, 2 * TS_ERR_NS_C + 2 * DRIFT_NS_C,
           HALF_SMP_NS_C - 2 * TS_ERR_NS_C - 2 * DRIFT_NS_C);
  end : g_gap_window
  if (JUMP_NS_C >= HALF_SMP_NS_C) begin : g_jump_bound
    $error("KL_aaf_clock_meter: the jump bound %0d ns no longer catches a half-sample step.", JUMP_NS_C);
  end : g_jump_bound

  // ---- Measurement restart: when a new era starts ----
  wire               en_w = en_i;
  logic              en_q_r;
  logic [IDXW_P-1:0] idx_q_r;
  logic [TOUTW_C-1:0] tout_r;
  wire en_rise_w  = en_w && !en_q_r;
  wire en_fall_w  = !en_w && en_q_r;
  wire idx_chg_w  = en_w && en_q_r && (follow_idx_i != idx_q_r);
  // a loop, not a variable bit-select: an index past N_LISTENERS_P selects nothing
  logic bind_rise_sel_w, stopped_w;
  always_comb begin : follow_sel
    bind_rise_sel_w = 1'b0;
    stopped_w       = 1'b0;
    for (int unsigned k = 0; k < N_LISTENERS_P; k++) begin
      if (32'(follow_idx_i) == k) begin
        bind_rise_sel_w = bind_rise_i[k];
        stopped_w       = stopped_i[k];
      end
    end
  end : follow_sel
  wire bind_rise_w = en_w && bind_rise_sel_w;
  wire tout_fire_w = en_w && (tout_r == TOUTW_C'(TOUT_CYC_C));
  wire era_start_w = en_rise_w || idx_chg_w || bind_rise_w || tout_fire_w;
  // these clear a lock without disrupt_p_o; a bind clears none
  wire lock_clr_w  = en_rise_w || en_fall_w || idx_chg_w || !en_w;

  // ---- Which PDUs are consumed ----
  // The stream_data_length of a 6-sample PDU with cpf channels. Shifts and
  // adds, because a tool may spend a DSP on a multiplication.
  function automatic logic [15:0] sdl_for(input logic [9:0] cpf);
    logic [15:0] acc;
    acc = '0;
    for (int b = 0; b < 16; b++)
      if (PDU_OCTETS_PER_CH_C[b]) acc = acc + (16'(cpf) << b);
    return acc;
  endfunction
  wire [7:0] f_format_w = fsh_i[63:56];
  wire [3:0] f_nsr_w    = fsh_i[55:52];
  wire [9:0] f_cpf_w    = fsh_i[49:40];
  wire [15:0] f_sdl_w   = fsh_i[31:16];
  wire       f_sp_w     = fsh_i[12];
  wire fmt_ok_w = (subtype_i == 8'(AAF)) && tv_i
               && (f_format_w == AAF_FMT_INT32_C) && (f_nsr_w == AAF_NSR_48K_C)
               && !f_sp_w && (f_cpf_w != 10'd0)
               && (f_sdl_w == sdl_for(f_cpf_w));
  wire acc_w = en_w && match_p_i && (match_idx_i == follow_idx_i) && !stopped_w
            && fmt_ok_w && !era_start_w;

  // ---- Each PDU: S1 latch, S2 deviation, S3 state ----
  // PDUs are at least 2 cycles apart: S2 compares with registers that S3 writes
  logic        s1_v_r, s2_v_r;
  logic [7:0]  s1_seq_r, s2_seq_r;
  logic [31:0] s1_ts_r,  s2_ts_r;
  logic        s1_tu_r,  s2_tu_r;
  logic        s1_mr_r,  s2_mr_r;
  logic        s2_gap_r;
  logic signed [31:0] s2_dev_r;

  logic [7:0]  last_seq_r;
  logic        have_seq_r;
  logic [2:0]  settle_r;
  // the last mr and tu; the first PDU of an era sets them without an edge
  logic        prev_mr_r, mr_seeded_r;
  logic        prev_tu_r, tu_seeded_r;
  // The open group. grp_ref_r is the timestamp the next PDU should have, modulo
  // 2^32. It is loaded through an adder: a plain copy of s2_ts_r would have no
  // logic between two registers, and such a path can miss its hold time (#927).
  logic        grp_act_r;
  logic [31:0] grp_ref_r;
  logic signed [19:0] grp_sum_r;
  logic [3:0]  grp_id_r;
  // a complete group, for G1
  logic        pc_v_r;
  logic [31:0] pc_ts0_r;
  logic signed [19:0] pc_sum_r;
  logic [3:0]  pc_id_r;
  logic        pdu_restart_r;
  logic [15:0] max_dev_r;
  logic [7:0]  restart_cnt_r;

  wire [31:0] s1_dev_w = s1_ts_r - grp_ref_r;
  wire        s1_gap_w = have_seq_r && (s1_seq_r != last_seq_r + 8'd1);
  wire [31:0] s2_abs_w = s2_dev_r[31] ? 32'(-s2_dev_r) : 32'(s2_dev_r);
  wire        s2_in_bound_w = (s2_dev_r <= $signed(32'(JUMP_NS_C)))
                           && (s2_dev_r >= -$signed(32'(JUMP_NS_C)));
  wire [3:0]  s2_pos_w = s2_seq_r[3:0];
  wire [3:0]  s2_gid_w = s2_seq_r[7:4];
  wire        s2_tu_edge_w = tu_seeded_r && (s2_tu_r != prev_tu_r);

  // ---- Each group: G1 pick, G2 difference, G3 spacing, G4 snapshot, G5 and G6 rate ----
  // Two complete groups are 16 PDUs apart, so these stages never overlap.
  logic        g1_v_r, g2_v_r, g3_v_r;
  // public: the module's bench times each update of the rate by it
  logic        g5_v_r /* verilator public_flat_rd */;
  logic [31:0] g_pick_r;
  logic [3:0]  g_id_r;
  logic [3:0]  g_k_r;
  logic [31:0] g_diff_r;
  logic signed [31:0] g_sp_r;
  logic [31:0] g_mid_r;
  logic        g_first_r;      // the pick opens a history
  logic [31:0] g_snap_val_r;   // the new snapshot
  logic [31:0] g_snap_old_r;   // the one it replaced, 8 older
  logic        g_rate_go_r;    // the ring was full
  logic signed [31:0] g_rdiff_r;

  logic        have_pick_r;
  logic [31:0] last_pick_r;
  logic [3:0]  last_id_r;
  logic [11:0] hist_cnt_r;     // groups since the history started
  logic [RING_LOG2_C-1:0] ring_idx_r;
  logic [RING_LOG2_C:0]   ring_fill_r;
  logic        rate_valid_r;

  // The snapshot ring has no reset, so it can be distributed RAM. ring_fill_r
  // keeps an entry from use before it is written.
  logic [31:0] ring_r [0:(1 << RING_LOG2_C) - 1];

  // g_k_r: groups from the last pick to this one; 2 means one is missing
  wire        g3_k_ok_w    = (g_k_r == 4'd1) || (g_k_r == 4'd2);
  wire [31:0] g3_bound_w   = (g_k_r == 4'd2) ? 32'(GAP_NS_C) : 32'(JUMP_NS_C);
  wire        g3_sp_ok_w   = g3_k_ok_w && ($signed(g_sp_r) <= $signed(g3_bound_w))
                                       && ($signed(g_sp_r) >= -$signed(g3_bound_w));
  wire [11:0] g3_c1_w      = hist_cnt_r + 12'd1;
  wire [11:0] g3_c2_w      = hist_cnt_r + 12'd2;
  // a missing group that owes a snapshot gets the midpoint of its neighbours
  wire        g3_snap_mid_w  = (g_k_r == 4'd2) && (g3_c1_w[SNAP_LOG2_C-1:0] == '0);
  wire        g3_snap_pick_w = (g_k_r == 4'd2) ? (g3_c2_w[SNAP_LOG2_C-1:0] == '0)
                                               : (g3_c1_w[SNAP_LOG2_C-1:0] == '0);

  assign rate_valid_o = rate_valid_r && en_w;
  assign tu_o         = prev_tu_r;
  assign max_dev_ns_o = max_dev_r;
  assign status_o     = {restart_cnt_r, 4'(follow_idx_i), 1'b0, en_w,
                         rate_valid_o, locked_o};

  // G4 reads the old entry in the cycle that writes the new one
  logic        ring_we_w;
  logic [31:0] ring_wd_w;
  always_ff @(posedge clk_i) begin : ring_port
    if (ring_we_w) ring_r[ring_idx_r] <= ring_wd_w;
  end : ring_port

  always_comb begin : ring_write
    ring_we_w = 1'b0;
    ring_wd_w = g_pick_r;
    if (g3_v_r && !era_start_w && !pdu_restart_r) begin
      if (g_first_r || !g3_sp_ok_w) begin
        ring_we_w = 1'b1;
        ring_wd_w = g_pick_r;
      end else if (g3_snap_mid_w) begin
        ring_we_w = 1'b1;
        ring_wd_w = g_mid_r;
      end else if (g3_snap_pick_w) begin
        ring_we_w = 1'b1;
        ring_wd_w = g_pick_r;
      end
    end
  end : ring_write

  // The later of two assignments to one register wins, so the order counts: the
  // stages, then a restart of the history, then a new era.
  always_ff @(posedge clk_i) begin : meter_engine
    if (!rst_n) begin
      en_q_r <= 1'b0; idx_q_r <= '0; tout_r <= '0;
      s1_v_r <= 1'b0; s1_seq_r <= '0; s1_ts_r <= '0; s1_tu_r <= 1'b0;
      s1_mr_r <= 1'b0;
      s2_v_r <= 1'b0; s2_seq_r <= '0; s2_ts_r <= '0; s2_tu_r <= 1'b0;
      s2_mr_r <= 1'b0; s2_gap_r <= 1'b0; s2_dev_r <= '0;
      last_seq_r <= '0; have_seq_r <= 1'b0; settle_r <= '0;
      prev_mr_r <= 1'b0; mr_seeded_r <= 1'b0;
      prev_tu_r <= 1'b0; tu_seeded_r <= 1'b0;
      grp_act_r <= 1'b0; grp_ref_r <= '0; grp_sum_r <= '0;
      grp_id_r <= '0;
      pc_v_r <= 1'b0; pc_ts0_r <= '0; pc_sum_r <= '0; pc_id_r <= '0;
      pdu_restart_r <= 1'b0;
      max_dev_r <= '0; restart_cnt_r <= '0;
      g1_v_r <= 1'b0; g2_v_r <= 1'b0; g3_v_r <= 1'b0; g5_v_r <= 1'b0;
      g_pick_r <= '0; g_id_r <= '0; g_k_r <= '0; g_diff_r <= '0;
      g_sp_r <= '0; g_mid_r <= '0; g_first_r <= 1'b0;
      g_snap_val_r <= '0; g_snap_old_r <= '0; g_rate_go_r <= 1'b0;
      g_rdiff_r <= '0;
      have_pick_r <= 1'b0; last_pick_r <= '0; last_id_r <= '0;
      hist_cnt_r <= '0; ring_idx_r <= '0; ring_fill_r <= '0;
      rate_valid_r <= 1'b0; rate_ns_o <= '0;
      locked_o <= 1'b0; disrupt_p_o <= 1'b0; mr_toggle_p_o <= 1'b0;
    end else begin
      en_q_r  <= en_w;
      idx_q_r <= follow_idx_i;
      disrupt_p_o   <= 1'b0;
      mr_toggle_p_o <= 1'b0;
      pdu_restart_r <= 1'b0;

      if (!en_w || acc_w || era_start_w) tout_r <= '0;
      else                               tout_r <= tout_r + 1'b1;

      // S1: latch the consumed PDU
      s1_v_r   <= acc_w;
      if (acc_w) begin
        s1_seq_r <= seq_i;
        s1_ts_r  <= ts_ns_i;
        s1_tu_r  <= tu_i;
        s1_mr_r  <= mr_i;
      end

      // S2: gap and deviation
      s2_v_r <= s1_v_r;
      if (s1_v_r) begin
        s2_seq_r <= s1_seq_r;
        s2_ts_r  <= s1_ts_r;
        s2_tu_r  <= s1_tu_r;
        s2_mr_r  <= s1_mr_r;
        s2_gap_r <= s1_gap_w;
        s2_dev_r <= (s1_seq_r[3:0] == 4'd0) ? 32'sd0 : $signed(s1_dev_w);
      end

      // S3: lock, references and the open group
      pc_v_r <= 1'b0;
      if (s2_v_r) begin
        // a gap restarts the settle count, and never clears a lock
        if (s2_gap_r)                              settle_r <= '0;
        else if (settle_r != 3'(SETTLE_C - 1))     settle_r <= settle_r + 3'd1;
        else if (!locked_o)                        locked_o <= 1'b1;
        last_seq_r <= s2_seq_r;
        have_seq_r <= 1'b1;
        if (mr_seeded_r && (s2_mr_r != prev_mr_r)) mr_toggle_p_o <= 1'b1;
        prev_mr_r   <= s2_mr_r;
        mr_seeded_r <= 1'b1;
        prev_tu_r   <= s2_tu_r;
        tu_seeded_r <= 1'b1;

        // a tu edge on the first PDU still opens a group, the first of the new history
        if (s2_pos_w == 4'd0) begin
          grp_act_r <= 1'b1;
          grp_ref_r <= s2_ts_r + 32'(PDU_NS_C);
          grp_sum_r <= '0;
          grp_id_r  <= s2_gid_w;
        end else if (s2_gap_r || !grp_act_r || s2_tu_edge_w) begin
          grp_act_r <= 1'b0;
        end else begin
          if (s2_abs_w > 32'd65535)            max_dev_r <= 16'hFFFF;
          else if (16'(s2_abs_w) > max_dev_r)  max_dev_r <= 16'(s2_abs_w);
          if (!s2_in_bound_w) begin
            grp_act_r     <= 1'b0;
            pdu_restart_r <= 1'b1;
          end else if (s2_pos_w == 4'd15) begin
            grp_act_r <= 1'b0;
            pc_v_r    <= 1'b1;
            pc_ts0_r  <= grp_ref_r - 32'(GRP_LAST_NS_C);
            pc_sum_r  <= grp_sum_r + 20'(s2_dev_r);
            pc_id_r   <= grp_id_r;
          end else begin
            grp_sum_r <= grp_sum_r + 20'(s2_dev_r);
            grp_ref_r <= grp_ref_r + 32'(PDU_NS_C);
          end
        end
        if (s2_tu_edge_w) pdu_restart_r <= 1'b1;
      end

      // G1: the group's mean
      g1_v_r <= pc_v_r;
      if (pc_v_r) begin
        g_pick_r <= pc_ts0_r + 32'(pc_sum_r >>> GRP_LOG2_C);
        g_id_r   <= pc_id_r;
      end
      // G2: how many groups and how many ns since the last pick
      g2_v_r <= g1_v_r;
      if (g1_v_r) begin
        g_first_r <= !have_pick_r;
        g_k_r     <= g_id_r - last_id_r;
        g_diff_r  <= g_pick_r - last_pick_r;
      end
      // G3: the error of that distance, and the midpoint
      g3_v_r <= g2_v_r;
      if (g2_v_r) begin
        g_sp_r  <= $signed(g_diff_r
                   - ((g_k_r == 4'd2) ? 32'(2 * GRP_NS_C) : 32'(GRP_NS_C)));
        g_mid_r <= last_pick_r + {g_diff_r[31], g_diff_r[31:1]};
      end
      // G4: verdict, history and snapshot
      g_rate_go_r <= 1'b0;
      if (g3_v_r) begin
        if (g_first_r || !g3_sp_ok_w) begin
          // a new history, with this pick as its first snapshot; ring_idx_r runs
          // on, and ring_fill_r counts the entries of this history
          if (!g_first_r) restart_cnt_r <= restart_cnt_r + 8'd1;
          have_pick_r  <= 1'b1;
          hist_cnt_r   <= '0;
          ring_idx_r   <= ring_idx_r + 1'b1;
          ring_fill_r  <= (RING_LOG2_C+1)'(1);
          rate_valid_r <= 1'b0;
        end else begin
          hist_cnt_r <= (g_k_r == 4'd2) ? g3_c2_w : g3_c1_w;
          if (ring_we_w) begin
            ring_idx_r   <= ring_idx_r + 1'b1;
            g_snap_val_r <= ring_wd_w;
            g_snap_old_r <= ring_r[ring_idx_r];
            if (ring_fill_r == (RING_LOG2_C+1)'(1 << RING_LOG2_C))
              g_rate_go_r <= 1'b1;
            else
              ring_fill_r <= ring_fill_r + 1'b1;
          end
        end
        last_pick_r <= g_pick_r;
        last_id_r   <= g_id_r;
      end
      // G5, G6: the rate
      g5_v_r <= g_rate_go_r;
      if (g_rate_go_r) g_rdiff_r <= $signed(g_snap_val_r - g_snap_old_r - NOM_SPAN_NS_C);
      if (g5_v_r) begin
        rate_ns_o    <= g_rdiff_r >>> RING_LOG2_C;
        rate_valid_r <= 1'b1;
      end

      // a tu edge or a deviation restarts the history; the next pick opens the new one
      if (pdu_restart_r) begin
        restart_cnt_r <= restart_cnt_r + 8'd1;
        have_pick_r   <= 1'b0;
        rate_valid_r  <= 1'b0;
        ring_fill_r   <= '0;
        g1_v_r <= 1'b0; g2_v_r <= 1'b0; g3_v_r <= 1'b0; g5_v_r <= 1'b0;
        g_rate_go_r <= 1'b0;
      end

      // a new era, and the lock
      if (tout_fire_w && locked_o) begin
        disrupt_p_o <= 1'b1;
      end
      if (era_start_w || !en_w) begin
        settle_r     <= '0;
        have_seq_r   <= 1'b0;
        mr_seeded_r  <= 1'b0;
        tu_seeded_r  <= 1'b0;
        grp_act_r    <= 1'b0;
        have_pick_r  <= 1'b0;
        rate_valid_r <= 1'b0;
        ring_fill_r  <= '0;
        s1_v_r <= 1'b0; s2_v_r <= 1'b0; pc_v_r <= 1'b0;
        g1_v_r <= 1'b0; g2_v_r <= 1'b0; g3_v_r <= 1'b0; g5_v_r <= 1'b0;
        g_rate_go_r <= 1'b0;
        pdu_restart_r <= 1'b0;
        mr_toggle_p_o <= 1'b0;
        max_dev_r     <= '0;
      end
      if (tout_fire_w) locked_o <= 1'b0;
      if (lock_clr_w)  locked_o <= 1'b0;
      if (!en_w) disrupt_p_o <= 1'b0;
    end
  end : meter_engine

endmodule

`default_nettype wire
