// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// tb_gptp_tsu.sv: the timestamp unit KL_gptp_tsu (#884) beside the plane's KL_gptp_txret, both on the same launch
// reports and the same PHC.
//   s   the shape that switches between GMII and MII (#1032), with a latency of its own for each direction and speed
//   m   the fixed MII shape, without a receive latency, and with a transmit latency longer than the interval that its
//       times go back, so that its correction is negative. It gets mii_i too, which it must not read
//   q   a clock of 10 ns by its parameters, on the same clock as the others. Only the time in which a report behind an
//       echo gets no time is read from it
// The reports come from sim_main.cpp, or (real_i) from the plane's observer KL_gptp_gmii_launch, which reads the
// transmit bytes that sim_main.cpp drives on a second clock. The observer takes its generation from unit s.
`default_nettype none
module tb_gptp_tsu
  import KL_gptp_tsu_pkg::*;
#(
  parameter int unsigned IN_LAT_C      = 656,
  parameter int unsigned OUT_LAT_C     = 219,
  parameter int unsigned IN_LAT_MII_C  = 912,
  parameter int unsigned OUT_LAT_MII_C = 340,
  parameter int unsigned OUT_LAT_M_C   = 4000
) (
  input  wire        clk_i,
  input  wire        rst_n,          //! the units
  input  wire        ref_rst_n,      //! the two KL_gptp_txret
  input  wire        mii_i,
  input  wire [63:0] rx_tdata_i,
  input  wire        rx_tvalid_i, rx_tready_i, rx_tlast_i, rx_tuser_i,
  input  wire [63:0] phc_ns_i,
  input  wire        phc_en_i,
  input  wire [31:0] phc_incr_i,
  input  wire [31:0] phc_adj_i,
  input  wire        phc_load_i, phc_adjust_i,
  // reports driven by the bench; unit m sees its own distance
  input  wire        real_i,
  input  wire        rec_valid_i, rec_kind_i, rec_abort_i,
  input  wire [11:0] rec_oidx_i,
  input  wire [3:0]  rec_gen_i, rec_type_i,
  input  wire [15:0] rec_seq_i,
  input  wire [7:0]  rec_delta_s_i, rec_delta_m_i,
  // the observer's side
  input  wire        eth_clk_i, eth_rst_n,
  input  wire        obs_dp_rst_n,   //! the observer's registers in clk_i; the units stop the run if it is not rst_n
  input  wire        eth_mii_i,
  input  wire        gmii_valid_i, gmii_ready_i,
  input  wire [7:0]  gmii_data_i,
  output wire [15:0] obs_overrun_o,
  output wire        obs_valid_o, obs_kind_o,   //! its reports
  output wire        obs_toggle_o,   //! the request's toggle of the crossing that brings them
  // unit s
  output wire        s_seal_req_o,
  output wire [3:0]  s_seal_gen_o,
  output wire        s_rx_event_o, s_rx_ok_o,
  output wire [63:0] s_rx_stamp_o,
  output wire        s_valid_o, s_missed_o, s_ok_o,
  output wire [3:0]  s_type_o,
  output wire [15:0] s_seq_o,
  output wire [63:0] s_ns_o,
  input  wire        s_take_i,
  output wire [15:0] s_drop_o, s_lost_o,
  // unit m
  output wire        m_rx_event_o, m_rx_ok_o,
  output wire [63:0] m_rx_stamp_o,
  output wire        m_valid_o, m_missed_o, m_ok_o,
  output wire [3:0]  m_type_o,
  output wire [15:0] m_seq_o,
  output wire [63:0] m_ns_o,
  input  wire        m_take_i,
  // unit q
  output wire        q_valid_o, q_ok_o,
  // the two KL_gptp_txret: a frame announced, the recovery that opens them, their answers
  input  wire        alloc_i,
  input  wire        epi_start_i, epi_busy_i, epi_done_i,
  output wire        ref_open_o,
  output wire        rs_valid_o, rs_ok_o, rm_valid_o, rm_ok_o,
  output wire [15:0] rs_seq_o, rm_seq_o,
  output wire [63:0] rs_ns_o, rm_ns_o
);

  // ---- the reports ----
  wire        obs_valid_w, obs_kind_w, obs_abort_w;
  wire [11:0] obs_oidx_w;
  wire [3:0]  obs_gen_w, obs_type_w;
  wire [15:0] obs_seq_w;
  wire [7:0]  obs_delta_w;
  wire        seal_ack_w;
  KL_gptp_gmii_launch #(.MII_SWITCH_P(1'b1)) u_obs (
    .eth_clk_i, .eth_rst_n, .mii_i(eth_mii_i),
    .gmii_tvalid_i(gmii_valid_i), .gmii_tready_i(gmii_ready_i), .gmii_tdata_i(gmii_data_i),
    .dp_clk_i(clk_i), .dp_rst_n(obs_dp_rst_n),
    .rec_valid_o(obs_valid_w), .rec_kind_o(obs_kind_w), .rec_oidx_o(obs_oidx_w), .rec_gen_o(obs_gen_w),
    .rec_type_o(obs_type_w), .rec_seq_o(obs_seq_w), .rec_delta_o(obs_delta_w), .rec_abort_o(obs_abort_w),
    .seal_req_i(s_seal_req_o), .seal_gen_i(s_seal_gen_o), .seal_ack_o(seal_ack_w), .dbg_overrun_o(obs_overrun_o));

  assign {obs_valid_o, obs_kind_o} = {obs_valid_w, obs_kind_w};
  assign obs_toggle_o = u_obs.u_rec_cdc.req_tog;

  wire        v_w     = real_i ? obs_valid_w : rec_valid_i;
  wire        kind_w  = real_i ? obs_kind_w  : rec_kind_i;
  wire        abort_w = real_i ? obs_abort_w : rec_abort_i;
  wire [11:0] oidx_w  = real_i ? obs_oidx_w  : rec_oidx_i;
  wire [3:0]  gen_w   = real_i ? obs_gen_w   : rec_gen_i;
  wire [3:0]  type_w  = real_i ? obs_type_w  : rec_type_i;
  wire [15:0] seq_w   = real_i ? obs_seq_w   : rec_seq_i;
  wire [7:0]  dels_w  = real_i ? obs_delta_w : rec_delta_s_i;
  wire [7:0]  delm_w  = real_i ? obs_delta_w : rec_delta_m_i;

  // ---- the units ----
  gptp_tx_stamp_t s_w, m_w;
  assign {s_missed_o, s_ok_o, s_type_o, s_seq_o, s_ns_o} = {s_w.missed, s_w.ok, s_w.msg_type, s_w.sequence_id, s_w.stamp_ns};
  assign {m_missed_o, m_ok_o, m_type_o, m_seq_o, m_ns_o} = {m_w.missed, m_w.ok, m_w.msg_type, m_w.sequence_id, m_w.stamp_ns};
  KL_gptp_tsu #(.INGRESS_LAT_NS_P(IN_LAT_C), .EGRESS_LAT_NS_P(OUT_LAT_C), .MII_SWITCH_P(1'b1),
                .INGRESS_LAT_MII_NS_P(IN_LAT_MII_C), .EGRESS_LAT_MII_NS_P(OUT_LAT_MII_C)) u_s (
    .clk_i, .rst_n, .obs_dp_rst_n, .obs_eth_rst_n(eth_rst_n), .mii_i, .rx_tdata_i, .rx_tvalid_i, .rx_tready_i, .rx_tlast_i, .rx_tuser_i,
    .phc_ns_i, .phc_en_eff_i(phc_en_i), .phc_incr_eff_ns_i(phc_incr_i), .phc_adj_eff_ns_i(signed'(phc_adj_i)),
    .phc_load_eff_i(phc_load_i), .phc_adjust_eff_i(phc_adjust_i),
    .rec_valid_i(v_w), .rec_kind_i(kind_w), .rec_oidx_i(oidx_w), .rec_gen_i(gen_w), .rec_type_i(type_w),
    .rec_seq_i(seq_w), .rec_delta_i(dels_w), .rec_abort_i(abort_w),
    .seal_req_o(s_seal_req_o), .seal_gen_o(s_seal_gen_o), .seal_ack_i(seal_ack_w),
    .rx_event_o(s_rx_event_o), .rx_ok_o(s_rx_ok_o), .rx_stamp_ns_o(s_rx_stamp_o),
    .tx_valid_o(s_valid_o), .tx_stamp_o(s_w), .tx_take_i(s_take_i), .dbg_drop_o(s_drop_o), .dbg_lost_o(s_lost_o));
  wire        m_seal_req_w;
  wire [3:0]  m_seal_gen_w;
  wire [15:0] m_drop_w, m_lost_w;
  KL_gptp_tsu #(.ETH_TICK_NS_P(40), .ETH_CYC_PER_OCTET_P(2), .TXTS_DELTA_EXP_P(90), .EGRESS_LAT_NS_P(OUT_LAT_M_C)) u_m (
    .clk_i, .rst_n, .obs_dp_rst_n, .obs_eth_rst_n(eth_rst_n), .mii_i, .rx_tdata_i, .rx_tvalid_i, .rx_tready_i, .rx_tlast_i, .rx_tuser_i,
    .phc_ns_i, .phc_en_eff_i(phc_en_i), .phc_incr_eff_ns_i(phc_incr_i), .phc_adj_eff_ns_i(signed'(phc_adj_i)),
    .phc_load_eff_i(phc_load_i), .phc_adjust_eff_i(phc_adjust_i),
    .rec_valid_i(v_w), .rec_kind_i(kind_w), .rec_oidx_i(oidx_w), .rec_gen_i(gen_w), .rec_type_i(type_w),
    .rec_seq_i(seq_w), .rec_delta_i(delm_w), .rec_abort_i(abort_w),
    .seal_req_o(m_seal_req_w), .seal_gen_o(m_seal_gen_w), .seal_ack_i(1'b0),
    .rx_event_o(m_rx_event_o), .rx_ok_o(m_rx_ok_o), .rx_stamp_ns_o(m_rx_stamp_o),
    .tx_valid_o(m_valid_o), .tx_stamp_o(m_w), .tx_take_i(m_take_i), .dbg_drop_o(m_drop_w), .dbg_lost_o(m_lost_w));

  gptp_tx_stamp_t q_w;
  assign q_ok_o = q_w.ok;
  wire        q_seal_req_w, q_rx_event_w, q_rx_ok_w;
  wire [3:0]  q_seal_gen_w;
  wire [63:0] q_rx_stamp_w;
  wire [15:0] q_drop_w, q_lost_w;
  KL_gptp_tsu #(.DP_TICK_NS_P(10), .PHC_CLK_HZ_P(100_000_000)) u_q (
    .clk_i, .rst_n, .obs_dp_rst_n, .obs_eth_rst_n(eth_rst_n), .mii_i(1'b0), .rx_tdata_i, .rx_tvalid_i(1'b0), .rx_tready_i, .rx_tlast_i, .rx_tuser_i,
    .phc_ns_i, .phc_en_eff_i(1'b1), .phc_incr_eff_ns_i(32'd10 << 24), .phc_adj_eff_ns_i(32'sd0),
    .phc_load_eff_i(1'b0), .phc_adjust_eff_i(1'b0),
    .rec_valid_i(v_w), .rec_kind_i(kind_w), .rec_oidx_i(oidx_w), .rec_gen_i(gen_w), .rec_type_i(type_w),
    .rec_seq_i(seq_w), .rec_delta_i(dels_w), .rec_abort_i(abort_w),
    .seal_req_o(q_seal_req_w), .seal_gen_o(q_seal_gen_w), .seal_ack_i(1'b0),
    .rx_event_o(q_rx_event_w), .rx_ok_o(q_rx_ok_w), .rx_stamp_ns_o(q_rx_stamp_w),
    .tx_valid_o(q_valid_o), .tx_stamp_o(q_w), .tx_take_i(1'b1), .dbg_drop_o(q_drop_w), .dbg_lost_o(q_lost_w));

  // ---- the plane's module, one a shape: what KL_gptp_txticket and the guard give it is counted or driven here ----
  logic [4:0] dep_s_r, dep_m_r, out_s_r, out_m_r;
  wire        take_s_w, take_m_w, acc_s_w, acc_m_w, hold_s_w, hold_m_w;
  always_ff @(posedge clk_i) begin : occupancy
    if (!ref_rst_n) {dep_s_r, dep_m_r, out_s_r, out_m_r} <= '0;
    else begin
      dep_s_r <= dep_s_r + 5'(alloc_i) - 5'(take_s_w);
      dep_m_r <= dep_m_r + 5'(alloc_i) - 5'(take_m_w);
      out_s_r <= out_s_r + 5'(alloc_i) - 5'(acc_s_w);
      out_m_r <= out_m_r + 5'(alloc_i) - 5'(acc_m_w);
    end
  end : occupancy
  assign ref_open_o = ~hold_s_w & ~hold_m_w;
  KL_gptp_txret #(.EGRESS_LAT_NS_P(OUT_LAT_C), .MII_SWITCH_P(1'b1), .EGRESS_LAT_MII_NS_P(OUT_LAT_MII_C)) u_ref_s (
    .clk_i, .rst_n(ref_rst_n), .mii_i, .phc_ns_i, .phc_en_eff_i(phc_en_i), .phc_incr_eff_ns_i(phc_incr_i),
    .phc_adj_eff_ns_i(signed'(phc_adj_i)), .phc_load_eff_i(phc_load_i), .phc_adjust_eff_i(phc_adjust_i),
    .alloc_i, .alloc_type_i(rec_type_i), .alloc_seq_i(rec_seq_i), .alloc_tagged_i(1'b1), .outstanding_i(out_s_r),
    .rec_valid_i(v_w), .rec_kind_i(kind_w), .rec_oidx_i(oidx_w), .rec_gen_i(gen_w), .rec_type_i(type_w),
    .rec_seq_i(seq_w), .rec_delta_i(dels_w), .rec_abort_i(abort_w),
    .n_dep_i(dep_s_r), .dep_take_o(take_s_w), .egress_hold_o(), .fence_held_i(1'b1),
    .seal_req_o(), .seal_gen_o(), .seal_ack_i(1'b0), .mac_reinit_i(1'b0), .mac_eth_rst_i(1'b0),
    .epi_start_i, .epi_done_i, .epi_busy_i, .epi_dis_i(1'b0), .recov_req_o(),
    .txts_valid_o(rs_valid_o), .txts_ready_i(1'b1), .txts_ns_o(rs_ns_o), .txts_seq_o(rs_seq_o), .txts_type_o(),
    .txts_ok_o(rs_ok_o), .txts_gen_o(), .credit_hold_o(hold_s_w), .res_accept_o(acc_s_w), .dbg_lost_o(),
    .dbg_disc_o(), .dbg_barrier_o(), .dbg_stall_o(), .dbg_phc_lost_o(), .dbg_phc_dirty_cyc_o(), .dbg_state_o());
  KL_gptp_txret #(.ETH_TICK_NS_P(40), .ETH_CYC_PER_OCTET_P(2), .TXTS_DELTA_EXP_P(90), .EGRESS_LAT_NS_P(OUT_LAT_M_C)) u_ref_m (
    .clk_i, .rst_n(ref_rst_n), .mii_i(1'b0), .phc_ns_i, .phc_en_eff_i(phc_en_i), .phc_incr_eff_ns_i(phc_incr_i),
    .phc_adj_eff_ns_i(signed'(phc_adj_i)), .phc_load_eff_i(phc_load_i), .phc_adjust_eff_i(phc_adjust_i),
    .alloc_i, .alloc_type_i(rec_type_i), .alloc_seq_i(rec_seq_i), .alloc_tagged_i(1'b1), .outstanding_i(out_m_r),
    .rec_valid_i(v_w), .rec_kind_i(kind_w), .rec_oidx_i(oidx_w), .rec_gen_i(gen_w), .rec_type_i(type_w),
    .rec_seq_i(seq_w), .rec_delta_i(delm_w), .rec_abort_i(abort_w),
    .n_dep_i(dep_m_r), .dep_take_o(take_m_w), .egress_hold_o(), .fence_held_i(1'b1),
    .seal_req_o(), .seal_gen_o(), .seal_ack_i(1'b0), .mac_reinit_i(1'b0), .mac_eth_rst_i(1'b0),
    .epi_start_i, .epi_done_i, .epi_busy_i, .epi_dis_i(1'b0), .recov_req_o(),
    .txts_valid_o(rm_valid_o), .txts_ready_i(1'b1), .txts_ns_o(rm_ns_o), .txts_seq_o(rm_seq_o), .txts_type_o(),
    .txts_ok_o(rm_ok_o), .txts_gen_o(), .credit_hold_o(hold_m_w), .res_accept_o(acc_m_w), .dbg_lost_o(),
    .dbg_disc_o(), .dbg_barrier_o(), .dbg_stall_o(), .dbg_phc_lost_o(), .dbg_phc_dirty_cyc_o(), .dbg_state_o());

  wire unused_w = ^{m_seal_req_w, m_seal_gen_w, m_drop_w, m_lost_w, q_seal_req_w, q_rx_event_w, q_rx_ok_w, q_seal_gen_w,
                    q_rx_stamp_w, q_drop_w, q_lost_w};
endmodule
`default_nettype wire
