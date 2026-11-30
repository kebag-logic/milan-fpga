// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// tb_gptp_sw_dp.sv - the gPTP closed loop on the PRODUCT datapath (#962 round 2; docs/design/SECOND_MAC.md,
// design (a)): milan_datapath itself, built as the split SoC builds it (CTRL_SPLIT_P = 1, GPTP_SW_EN_P = 1, no fabric
// plane), in place of tb_gptp_sw.sv's hand-assembled fabric. N_IF = 2 is the shapes that ship two AVB interfaces
// (N_IF_P = 2); N_IF = 1 is the one-interface datapath every other shape ships, the reference interface 0 is held
// to (make dp DP_IF=1). Each interface's PHC is the datapath's own, steered through milan_csr's PTP block of that interface over
// the CSR's AXI-lite port; each timestamp unit and control tap is the datapath's own; the firmware's frames enter
// through the datapath's control ports and leave on its MAC transmit streams. Beside it, as the SoC's MilanMAC has
// it, a launch observer (KL_gptp_gmii_launch) on each MAC's GMII transmit stream, whose records return to the
// datapath. sim_main.cpp built -DGPTP_SW_DP (make dp) drives it: the peers, the GMII serialisation of each MAC
// stream, the CSR writes the platform HAL makes (ctrl_plat_csr.c), and the mailbox model the firmware runs on.
//
// The blocks off the gPTP path are pruned (no latency taps, no I2S playback, no LPF, no media-clock servo, no MAAP,
// no probes, no receive filter): each is a parameter the shipping 8x8 shape sets, none is in the gPTP path, and
// pruning them keeps a ten-second run tractable. The receive filter is combinational off the first beat
// (rx_mac_filter.sv), so pruning it moves no stamp point.
`default_nettype none
module tb_gptp_sw_dp #(
  parameter int N_IF = 2
) (
  input  wire                 dp_clk_i, dp_rst_n,
  input  wire                 eth_clk_i, eth_rst_n,
  // each MAC's GMII transmit stream as the bench serialises it from the datapath's MAC stream
  input  wire [N_IF-1:0]      gmii_tvalid_i,
  input  wire [N_IF*8-1:0]    gmii_tdata_i,
  // each MAC's receive stream into the datapath
  input  wire [N_IF*64-1:0]   rx_tdata_i,
  input  wire [N_IF*8-1:0]    rx_tkeep_i,
  input  wire [N_IF-1:0]      rx_tvalid_i,
  input  wire [N_IF-1:0]      rx_tlast_i,
  // each MAC's transmit stream out of the datapath
  output wire [N_IF*64-1:0]   mac_tx_tdata_o,
  output wire [N_IF*8-1:0]    mac_tx_tkeep_o,
  output wire [N_IF-1:0]      mac_tx_tvalid_o,
  output wire [N_IF-1:0]      mac_tx_tlast_o,
  // the CSR, AXI-lite
  input  wire [15:0]          s_axi_awaddr,
  input  wire                 s_axi_awvalid,
  output wire                 s_axi_awready,
  input  wire [31:0]          s_axi_wdata,
  input  wire                 s_axi_wvalid,
  output wire                 s_axi_wready,
  output wire                 s_axi_bvalid,
  input  wire                 s_axi_bready,
  // each interface's PHC, read from outside
  output wire [N_IF*64-1:0]   phc_ns_o,
  // each interface's egress record FIFO head, and its take
  output wire [N_IF-1:0]      ts_valid_o,
  output wire [N_IF*86-1:0]   ts_data_o,
  input  wire [N_IF-1:0]      ts_take_i,
  output wire [N_IF*16-1:0]   ts_drop_o, ts_lost_o,
  // each interface's control frames to and from the mailbox
  output wire [N_IF-1:0]      s_rx_valid_o,
  output wire [N_IF*8-1:0]    s_rx_data_o,
  output wire [N_IF-1:0]      s_rx_last_o,
  input  wire [N_IF-1:0]      s_rx_ready_i,
  output wire [N_IF*8-1:0]    s_rx_drops_o,
  input  wire [N_IF-1:0]      ctl_tx_valid_i,
  input  wire [N_IF*8-1:0]    ctl_tx_data_i,
  input  wire [N_IF-1:0]      ctl_tx_last_i,
  output wire [N_IF-1:0]      ctl_tx_ready_o
);
  if (N_IF != 1 && N_IF != 2) begin : g_if_check
    $error("tb_gptp_sw_dp: the product datapath runs one or two interfaces, got %0d", N_IF);
  end
  // the bench's ports at two interfaces whatever N_IF: interface 1's half unused at one
  wire [127:0] rx_tdata_w, mac_tx_tdata_w;
  wire [15:0]  rx_tkeep_w, mac_tx_tkeep_w, gmii_tdata_w, s_rx_data_w, ctl_tx_data_w;
  wire [1:0]   rx_tvalid_w, rx_tlast_w, mac_tx_tvalid_w, mac_tx_tlast_w, gmii_tvalid_w, s_rx_valid_w, s_rx_last_w,
               s_rx_ready_w, ctl_tx_valid_w, ctl_tx_last_w, ctl_tx_ready_w, ts_valid_w, ts_take_w;
  wire [171:0] ts_data_w;
  assign rx_tdata_w = 128'(rx_tdata_i);
  assign rx_tkeep_w = 16'(rx_tkeep_i);
  assign rx_tvalid_w = 2'(rx_tvalid_i);
  assign rx_tlast_w = 2'(rx_tlast_i);
  assign gmii_tvalid_w = 2'(gmii_tvalid_i);
  assign gmii_tdata_w = 16'(gmii_tdata_i);
  assign s_rx_ready_w = 2'(s_rx_ready_i);
  assign ctl_tx_valid_w = 2'(ctl_tx_valid_i);
  assign ctl_tx_data_w = 16'(ctl_tx_data_i);
  assign ctl_tx_last_w = 2'(ctl_tx_last_i);
  assign ts_take_w = 2'(ts_take_i);
  assign mac_tx_tdata_o = mac_tx_tdata_w[N_IF*64-1:0];
  assign mac_tx_tkeep_o = mac_tx_tkeep_w[N_IF*8-1:0];
  assign mac_tx_tvalid_o = mac_tx_tvalid_w[N_IF-1:0];
  assign mac_tx_tlast_o = mac_tx_tlast_w[N_IF-1:0];
  assign s_rx_valid_o = s_rx_valid_w[N_IF-1:0];
  assign s_rx_data_o = s_rx_data_w[N_IF*8-1:0];
  assign s_rx_last_o = s_rx_last_w[N_IF-1:0];
  assign ctl_tx_ready_o = ctl_tx_ready_w[N_IF-1:0];
  assign ts_valid_o = ts_valid_w[N_IF-1:0];
  assign ts_data_o = ts_data_w[N_IF*86-1:0];
  // each launch observer's records, and the seal it is offered
  wire [1:0]  rec_valid, rec_kind, rec_abort, seal_req, seal_ack;
  wire [23:0] rec_oidx;
  wire [7:0]  rec_gen, rec_type, seal_gen;
  wire [31:0] rec_seq;
  wire [15:0] rec_delta;
  for (genvar i = 0; i < 2; i++) begin : g_obs
    KL_gptp_gmii_launch u_obs (
      .eth_clk_i, .eth_rst_n, .gmii_tvalid_i(gmii_tvalid_w[i]), .gmii_tready_i(1'b1),
      .gmii_tdata_i(gmii_tdata_w[8*i +: 8]), .dp_clk_i, .dp_rst_n,
      .rec_valid_o(rec_valid[i]), .rec_kind_o(rec_kind[i]), .rec_oidx_o(rec_oidx[12*i +: 12]),
      .rec_gen_o(rec_gen[4*i +: 4]), .rec_type_o(rec_type[4*i +: 4]), .rec_seq_o(rec_seq[16*i +: 16]),
      .rec_delta_o(rec_delta[8*i +: 8]), .rec_abort_o(rec_abort[i]),
      .seal_req_i(seal_req[i]), .seal_gen_i(seal_gen[4*i +: 4]), .seal_ack_o(seal_ack[i]), .dbg_overrun_o());
  end

  wire [31:0] axi_rdata_w;
  wire [1:0]  axi_rresp_w, axi_bresp_w;
  wire        axi_arready_w, axi_rvalid_w, mac_rx_ready0_w, mac_rx_ready1_w;
  wire [63:0] ptp1_now_w;
  milan_datapath #(
    .MILAN_CLK_FREQ_HZ(50_000_000), .CTRL_SPLIT_P(1), .GPTP_PLANE_EN_P(1'b0), .GPTP_SW_EN_P(1'b1), .N_IF_P(N_IF),
    .N_STREAMS(1), .RXFILT_P(0), .LTAP_P(0), .I2SPB_P(0), .LPF_P(0), .MCSERVO_P(0), .MAAP_P(0), .DPROBES_P(0)
  ) u_dp (
    .axis_clk(dp_clk_i), .axis_resetn(dp_rst_n), .gtx_clk(dp_clk_i), .gtx_resetn(dp_rst_n),
    .clk_audio_i(dp_clk_i), .clk_tdm_i(dp_clk_i), .i_ps_clk(dp_clk_i), .i_mmcm_locked(1'b1),
    .s_axis_mac_rx_tdata(rx_tdata_w[63:0]), .s_axis_mac_rx_tkeep(rx_tkeep_w[7:0]),
    .s_axis_mac_rx_tvalid(rx_tvalid_w[0]), .s_axis_mac_rx_tlast(rx_tlast_w[0]), .s_axis_mac_rx_tready(mac_rx_ready0_w),
    .m_axis_mac_tx_tdata(mac_tx_tdata_w[63:0]), .m_axis_mac_tx_tkeep(mac_tx_tkeep_w[7:0]),
    .m_axis_mac_tx_tvalid(mac_tx_tvalid_w[0]), .m_axis_mac_tx_tlast(mac_tx_tlast_w[0]), .m_axis_mac_tx_tready(1'b1),
    .i_mac_speed(2'd2), .i_link_up(1'b1), .i_full_duplex(1'b1),
    .s_axi_awaddr, .s_axi_awvalid, .s_axi_awready, .s_axi_wdata, .s_axi_wstrb(4'hF), .s_axi_wvalid, .s_axi_wready,
    .s_axi_bresp(axi_bresp_w), .s_axi_bvalid, .s_axi_bready, .s_axi_araddr(16'd0), .s_axi_arvalid(1'b0),
    .s_axi_arready(axi_arready_w), .s_axi_rdata(axi_rdata_w), .s_axi_rresp(axi_rresp_w), .s_axi_rvalid(axi_rvalid_w),
    .s_axi_rready(1'b1),
    .i_gptp_txrec_valid(rec_valid[0]), .i_gptp_txrec_kind(rec_kind[0]), .i_gptp_txrec_oidx(rec_oidx[11:0]),
    .i_gptp_txrec_gen(rec_gen[3:0]), .i_gptp_txrec_type(rec_type[3:0]), .i_gptp_txrec_seq(rec_seq[15:0]),
    .i_gptp_txrec_delta(rec_delta[7:0]), .i_gptp_txrec_abort(rec_abort[0]),
    .o_gptp_txseal_req(seal_req[0]), .o_gptp_txseal_gen(seal_gen[3:0]), .i_gptp_txseal_ack(seal_ack[0]),
    .o_ctl_rx_valid(s_rx_valid_w[0]), .o_ctl_rx_data(s_rx_data_w[7:0]), .o_ctl_rx_last(s_rx_last_w[0]),
    .i_ctl_rx_ready(s_rx_ready_w[0]),
    .i_ctl_tx_valid(ctl_tx_valid_w[0]), .i_ctl_tx_data(ctl_tx_data_w[7:0]), .i_ctl_tx_last(ctl_tx_last_w[0]),
    .o_ctl_tx_ready(ctl_tx_ready_w[0]),
    .i_ctl_gptp_pub('0), .i_ctl_gptp_pub_p(1'b0),
    .o_ctl_ts_valid(ts_valid_w[0]), .o_ctl_ts_data(ts_data_w[85:0]), .i_ctl_ts_take(ts_take_w[0]),
    // interface 1
    .m_axis_mac1_tx_tdata(mac_tx_tdata_w[127:64]), .m_axis_mac1_tx_tkeep(mac_tx_tkeep_w[15:8]),
    .m_axis_mac1_tx_tvalid(mac_tx_tvalid_w[1]), .m_axis_mac1_tx_tlast(mac_tx_tlast_w[1]),
    .m_axis_mac1_tx_tready(1'b1),
    .s_axis_mac1_rx_tdata(rx_tdata_w[127:64]), .s_axis_mac1_rx_tkeep(rx_tkeep_w[15:8]),
    .s_axis_mac1_rx_tvalid(rx_tvalid_w[1]), .s_axis_mac1_rx_tlast(rx_tlast_w[1]),
    .s_axis_mac1_rx_tready(mac_rx_ready1_w),
    .i_gptp1_txrec_valid(rec_valid[1]), .i_gptp1_txrec_kind(rec_kind[1]), .i_gptp1_txrec_oidx(rec_oidx[23:12]),
    .i_gptp1_txrec_gen(rec_gen[7:4]), .i_gptp1_txrec_type(rec_type[7:4]), .i_gptp1_txrec_seq(rec_seq[31:16]),
    .i_gptp1_txrec_delta(rec_delta[15:8]), .i_gptp1_txrec_abort(rec_abort[1]),
    .o_gptp1_txseal_req(seal_req[1]), .o_gptp1_txseal_gen(seal_gen[7:4]), .i_gptp1_txseal_ack(seal_ack[1]),
    .i_link1_up(1'b1),
    .o_ctl1_rx_valid(s_rx_valid_w[1]), .o_ctl1_rx_data(s_rx_data_w[15:8]), .o_ctl1_rx_last(s_rx_last_w[1]),
    .i_ctl1_rx_ready(s_rx_ready_w[1]),
    .i_ctl1_tx_valid(ctl_tx_valid_w[1]), .i_ctl1_tx_data(ctl_tx_data_w[15:8]), .i_ctl1_tx_last(ctl_tx_last_w[1]),
    .o_ctl1_tx_ready(ctl_tx_ready_w[1]),
    .o_ctl1_ts_valid(ts_valid_w[1]), .o_ctl1_ts_data(ts_data_w[171:86]), .i_ctl1_ts_take(ts_take_w[1]),
    .o_ptp1_now(ptp1_now_w));

  // read from outside, by the datapath's own nets: interface 0's PHC, interface 1's from its port
  if (N_IF == 2) begin : g_read2
    assign phc_ns_o = {ptp1_now_w, u_dp.ptp_now_w};
    assign ts_drop_o = {u_dp.g_if1.if1_ts_drop_w, u_dp.gptp_tap_drop_w};
    assign ts_lost_o = {u_dp.g_if1.if1_ts_lost_w, u_dp.gptp_txts_lost_w};
    assign s_rx_drops_o = {u_dp.g_if1.if1_rx_drops_w, u_dp.pp_rx_drops_w};
  end else begin : g_read1
    assign phc_ns_o = u_dp.ptp_now_w;
    assign ts_drop_o = u_dp.gptp_tap_drop_w;
    assign ts_lost_o = u_dp.gptp_txts_lost_w;
    assign s_rx_drops_o = u_dp.pp_rx_drops_w;
  end
  wire unused_w = ^{axi_rdata_w, axi_rresp_w, axi_bresp_w, axi_arready_w, axi_rvalid_w, mac_rx_ready0_w,
                    mac_rx_ready1_w, ptp1_now_w};
endmodule
`default_nettype wire
