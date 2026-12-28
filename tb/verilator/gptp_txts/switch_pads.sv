// SPDX-License-Identifier: CERN-OHL-W-2.0
// Producer -> shipping packet arbiter -> supervised MAC crossing -> PHY pads.
`include "ethernet_events.svh"
module switch_pads (
    input wire sys_clk, sys_rst, dp_clk, dp_rst, eth_tx_clk, eth_rx_clk, eth_phy_rst,
    input wire [1:0] speed,
    input wire [63:0] dp_tdata,
    input wire [7:0] dp_tkeep,
    input wire dp_tvalid, dp_tlast,
    output wire dp_tready, mii, gmii_tx_en, abort_evt,
    output wire [7:0] gmii_tx_data,
    output wire [15:0] good_count,
    output wire [15:0] in_flight
);
  wire request, grant, reinit, eth_rst, mode_rst, mode_reinit;
  logic [1:0] request_dp, grant_sys, busy_sys;
  logic rx_toggle, tx_toggle;
  always_ff @(posedge eth_rx_clk) rx_toggle <= !rx_toggle;
  always_ff @(posedge eth_tx_clk) tx_toggle <= !tx_toggle;
  always_ff @(posedge dp_clk) request_dp <= {request_dp[0], request};
  always_ff @(posedge sys_clk) begin
    grant_sys <= {grant_sys[0], grant};
    busy_sys <= {busy_sys[0], reinit};
  end
  mac_mode mode (.sys_clk, .sys_rst, .link_up(1'b1), .full_duplex(1'b1), .speed,
                 .grant(grant_sys[1]), .busy(busy_sys[1]), .guard_request(request),
                 .mii, .mode_rst, .mode_reinit, .link_up_o());
  KL_link_guard guard (
      .clk_i(dp_clk), .rst_n(!dp_rst), .rx_tgl_i(rx_toggle), .tx_tgl_i(tx_toggle),
      .act_tgl_i(1'b0), .dis_i(1'b0), .freeze_i(1'b0), .man_reinit_i(1'b0),
      .mode_hold_i(request_dp[1]), .mode_grant_o(grant), .reinit_o(reinit), .eth_rst_o(eth_rst),
      .link_est_o(), .stat_o(), .epi_start_o(), .epi_done_o(), .epi_busy_o());
  wire [63:0] data;
  wire [7:0] keep;
  wire valid, last, ready;
  adp_tx_arbiter #(.DRAIN_ABORT_P(1)) arb (
      .recovery_i(reinit),
      .lo_open_i (1'b1),
      .lo_last_o (),
      .clk_i(dp_clk), .rst_n(!dp_rst),
      .s_data_tdata(dp_tdata), .s_data_tkeep(dp_tkeep), .s_data_tvalid(dp_tvalid),
      .s_data_tlast(dp_tlast), .s_data_tready(dp_tready),
      .s_adp_tdata('0), .s_adp_tkeep('0), .s_adp_tvalid(1'b0), .s_adp_tlast(1'b0), .s_adp_tready(),
      .m_tdata(data), .m_tkeep(keep), .m_tvalid(valid), .m_tlast(last), .m_tready(ready),
      .diag_locked_o(), .abort_evt_o(abort_evt), .stall_evt_o());
  wire discard;
  wire phy_valid, phy_ready, phy_last;
  mac_tx_chain_gmii_mii mac (
      .sys_clk, .sys_rst, .dp_clk, .dp_rst, .eth_tx_clk, .eth_rx_clk, .eth_phy_rst,
      .tx_discard(discard), .mii, .reinit, .mode_reinit, .eth_rst, .mode_rst, .loopback(1'b0),
      .dp_tdata(data), .dp_tkeep(keep), .dp_tvalid(valid), .dp_tready(ready), .dp_tlast(last),
      .gmii_tx_en, .gmii_tx_data, .gmii_tx_er(), .phy_sink_valid(phy_valid), .phy_sink_ready(phy_ready),
      .phy_sink_last(phy_last), .phy_sink_data(), .maceth_tx_rst());
  wire beat = valid && ready;
  wire frame = beat && last;
  wire [_ETH_EVENT_COUNTER-1:0] events = _ETH_EVENT_COUNTER'(mac_tx_good_frame(frame, discard))
                                         << TX_FIFO_GOOD_FRAME;
  wire [16*_ETH_EVENT_COUNTER-1:0] counts;
  ethernet_events #(.WIDTH(16)) counters (
      .clk(dp_clk), .resetn(!dp_rst), .stats_reset(1'b0), .events, .counts_o(counts), .rollover_o());
  assign good_count = counts[16*TX_FIFO_GOOD_FRAME +: 16];
  logic tx_end;
  always_ff @(posedge eth_tx_clk) if (phy_valid && phy_ready && phy_last) tx_end <= !tx_end;
  KL_reboot_ctrl reboot (
      .clk_i(dp_clk), .rst_n(!dp_rst), .ms_tick_i(1'b0), .reboot_req_i(1'b0),
      .nvm_backed_i(1'b0), .nvm_dirty_i(1'b0), .nvm_pend_i(1'b0), .nvm_owed_i(1'b0),
      .mac_tx_beat_i(beat), .mac_tx_frame_i(frame), .mac_txend_tgl_i(tx_end),
      .mac_flush_i((reinit && eth_rst) || discard), .phy_hold_o(), .icap_csib_o(), .icap_i_o());
  assign in_flight = reboot.fly_r;
endmodule
