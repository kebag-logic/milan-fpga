// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// sz_a_if.sv - SIZING SKETCH, not shipping RTL (#962 round 1, docs/design/SECOND_MAC.md, design (a)).
//
// What a second interface adds under design (a), a full second PHC and timestamp unit, besides its MAC and its
// launch observer (both designs add those, priced apart): the PTP block's CSR face, its crossing (ptp_csr_sync),
// the PHC (timestamp_counter) and the timestamp unit (KL_gptp_tsu) on the PHC's live controls, as
// milan_datapath's g_gptp_sw arm wires them. The face is a plain register file standing for milan_csr's PTP words
// (PTP_CTRL, PTP_INCR, PTP_ADJ, PTP_TOD_WR, PTP_OFFSET, PTP_CMD, PTP_TOD_RD); sz_b_if.sv prices its own face in
// the same style, so the two compare like for like.
`default_nettype none
module sz_a_if (
  input  wire        aclk, aresetn,        // the CSR's clock
  input  wire        ts_clk, ts_resetn,    // the PHC's clock, the datapath's
  input  wire        wr_i,
  input  wire [3:0]  wr_addr_i,
  input  wire [31:0] wr_data_i,
  input  wire [3:0]  rd_addr_i,
  output logic [31:0] rd_data_o,
  input  wire [63:0] rx_tdata_i,
  input  wire [7:0]  rx_tkeep_i,
  input  wire        rx_tvalid_i, rx_tready_i, rx_tlast_i,
  input  wire        rec_valid_i, rec_kind_i, rec_abort_i,
  input  wire [11:0] rec_oidx_i,
  input  wire [3:0]  rec_gen_i, rec_type_i,
  input  wire [15:0] rec_seq_i,
  input  wire [7:0]  rec_delta_i,
  output wire        seal_req_o,
  output wire [3:0]  seal_gen_o,
  input  wire        seal_ack_i,
  output wire [63:0] phc_ns_o,             // the interface's time, to its consumers
  output wire [63:0] rx_stamp_o,
  output wire        rx_event_o,
  output wire        ts_valid_o,
  output wire [85:0] ts_data_o,
  input  wire        ts_take_p_i,
  output wire [15:0] dbg_drop_o, dbg_lost_o
);
  // ---- the face
  logic        en_r;
  logic [31:0] incr_r, adj_r;
  logic [63:0] tod_wr_r, offset_r;
  logic        load_p_r, adjust_p_r, snap_p_r;
  logic [63:0] tod_rd_r;
  wire  [63:0] tod_rd_w;
  wire         tod_rd_v_w;
  always_ff @(posedge aclk) begin : face
    if (!aresetn) begin
      en_r <= 1'b1; incr_r <= 32'(20 << 24); adj_r <= '0; tod_wr_r <= '0; offset_r <= '0;
      load_p_r <= 1'b0; adjust_p_r <= 1'b0; snap_p_r <= 1'b0; tod_rd_r <= '0; rd_data_o <= '0;
    end else begin
      load_p_r <= 1'b0; adjust_p_r <= 1'b0; snap_p_r <= 1'b0;
      if (wr_i) begin
        case (wr_addr_i)
          4'd0: en_r <= wr_data_i[0];
          4'd1: incr_r <= wr_data_i;
          4'd2: adj_r <= wr_data_i;
          4'd3: tod_wr_r[31:0] <= wr_data_i;
          4'd4: tod_wr_r[63:32] <= wr_data_i;
          4'd5: offset_r[31:0] <= wr_data_i;
          4'd6: offset_r[63:32] <= wr_data_i;
          4'd7: begin load_p_r <= wr_data_i[0]; adjust_p_r <= wr_data_i[1]; snap_p_r <= wr_data_i[2]; end
          default: ;
        endcase
      end
      if (tod_rd_v_w) tod_rd_r <= tod_rd_w;
      case (rd_addr_i)
        4'd0: rd_data_o <= {31'd0, en_r};
        4'd1: rd_data_o <= incr_r;
        4'd2: rd_data_o <= adj_r;
        4'd8: rd_data_o <= tod_rd_r[31:0];
        4'd9: rd_data_o <= tod_rd_r[63:32];
        default: rd_data_o <= '0;
      endcase
    end
  end : face

  // ---- the crossing and the PHC
  wire        t_en, t_load, t_adjust, t_snap, t_snap_v;
  wire [31:0] t_incr, t_adj;
  wire [63:0] t_tod_wr, t_offset, t_snap_ns;
  ptp_csr_sync #(.TS_WIDTH(64), .INCR_WIDTH(32), .PPS_P(1'b0)) u_sync (
    .aclk, .aresetn, .a_enable(en_r), .a_incr(incr_r), .a_adj(adj_r), .a_tod_wr(tod_wr_r), .a_offset(offset_r),
    .a_cmd_load(load_p_r), .a_cmd_adjust(adjust_p_r), .a_cmd_snapshot(snap_p_r), .a_tod_rd(tod_rd_w),
    .a_tod_rd_valid(tod_rd_v_w), .a_pps_enable(1'b0), .a_pps_target_ns(64'd0), .a_pps_arm(1'b0),
    .a_pps_target_rd_ns(),
    .ts_clk, .ts_resetn, .t_enable(t_en), .t_incr(t_incr), .t_adj(t_adj), .t_tod_wr(t_tod_wr),
    .t_cmd_load(t_load), .t_offset(t_offset), .t_cmd_adjust(t_adjust), .t_cmd_snapshot(t_snap),
    .t_tod_snapshot(t_snap_ns), .t_tod_snapshot_valid(t_snap_v), .t_pps_enable(), .t_pps_target_ns(),
    .t_pps_arm(), .t_pps_target_live_ns(64'd0));
  //! the sign in a declaration, not a cast in a port connection (CODE_QUALITY Rule 4)
  wire signed [31:0] t_adj_s = t_adj;
  wire signed [63:0] t_offset_s = t_offset;
  wire [63:0] phc_w;
  timestamp_counter #(.COUNTER_WIDTH(64), .INCR_WIDTH(32), .FRAC_WIDTH(24), .PPS_P(1'b0)) u_phc (
    .clk(ts_clk), .resetn(ts_resetn), .enable_i(t_en), .incr_i(t_incr), .adj_i(t_adj_s),
    .tod_wr_i(t_tod_wr), .cmd_load_i(t_load), .offset_i(t_offset_s), .cmd_adjust_i(t_adjust),
    .cmd_snapshot_i(t_snap), .pps_enable_i(1'b0), .pps_target_ns_i(64'd0), .pps_arm_i(1'b0),
    .timestamp_out(phc_w), .tod_snapshot_o(t_snap_ns), .tod_snapshot_valid_o(t_snap_v), .pps_o(),
    .pps_target_ns_o());
  assign phc_ns_o = phc_w;

  // ---- the timestamp unit on the PHC's own effective controls (milan_datapath g_gptp_sw)
  KL_gptp_tsu #(.PHC_CLK_HZ_P(50_000_000)) u_tsu (
    .clk_i(ts_clk), .rst_n(ts_resetn),
    .rx_tdata_i, .rx_tkeep_i, .rx_tvalid_i, .rx_tready_i, .rx_tlast_i,
    .phc_ns_i(phc_w), .phc_en_eff_i(t_en), .phc_incr_eff_ns_i(t_incr), .phc_adj_eff_ns_i(t_adj_s),
    .phc_load_eff_i(t_load), .phc_adjust_eff_i(t_adjust),
    .rec_valid_i, .rec_kind_i, .rec_oidx_i, .rec_gen_i, .rec_type_i, .rec_seq_i, .rec_delta_i, .rec_abort_i,
    .seal_req_o, .seal_gen_o, .seal_ack_i, .rx_stamp_o, .rx_event_o,
    .ts_valid_o, .ts_data_o, .ts_take_p_i, .dbg_drop_o, .dbg_lost_o);
endmodule
`default_nettype wire
