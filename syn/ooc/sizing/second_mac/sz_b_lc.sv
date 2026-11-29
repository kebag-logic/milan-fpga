// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// sz_b_lc.sv - SIZING SKETCH, not shipping RTL (#962 round 1, docs/design/SECOND_MAC.md, design (b)).
//
// The one LocalClock of design (b): today's PTP block with what a LocalClock never does removed. It is never
// stepped, never trimmed and never set, so its face keeps PTP_CTRL, PTP_INCR (the firmware reads the clock's rate
// from its reset value), the gettime snapshot and PTP_TOD_RD; the crossing carries the enable, the increment and
// the snapshot strobe; the counter is timestamp_counter with the addend, the offset and the settime tied off.
`default_nettype none
module sz_b_lc (
  input  wire        aclk, aresetn,
  input  wire        ts_clk, ts_resetn,
  input  wire        wr_i,
  input  wire [3:0]  wr_addr_i,
  input  wire [31:0] wr_data_i,
  input  wire [3:0]  rd_addr_i,
  output logic [31:0] rd_data_o,
  output wire [63:0] lc_ns_o
);
  logic        en_r;
  logic [31:0] incr_r;
  logic        snap_p_r;
  logic [63:0] tod_rd_r;
  wire  [63:0] tod_rd_w;
  wire         tod_rd_v_w;
  always_ff @(posedge aclk) begin : face
    if (!aresetn) begin
      en_r <= 1'b1; incr_r <= 32'(20 << 24); snap_p_r <= 1'b0; tod_rd_r <= '0; rd_data_o <= '0;
    end else begin
      snap_p_r <= 1'b0;
      if (wr_i) begin
        case (wr_addr_i)
          4'd0: en_r <= wr_data_i[0];
          4'd1: incr_r <= wr_data_i;
          4'd7: snap_p_r <= wr_data_i[2];
          default: ;
        endcase
      end
      if (tod_rd_v_w) tod_rd_r <= tod_rd_w;
      case (rd_addr_i)
        4'd0: rd_data_o <= {31'd0, en_r};
        4'd1: rd_data_o <= incr_r;
        4'd8: rd_data_o <= tod_rd_r[31:0];
        4'd9: rd_data_o <= tod_rd_r[63:32];
        default: rd_data_o <= '0;
      endcase
    end
  end : face

  wire        t_en, t_snap, t_snap_v;
  wire [31:0] t_incr;
  wire [63:0] t_snap_ns;
  ptp_csr_sync #(.TS_WIDTH(64), .INCR_WIDTH(32), .PPS_P(1'b0)) u_sync (
    .aclk, .aresetn, .a_enable(en_r), .a_incr(incr_r), .a_adj(32'd0), .a_tod_wr(64'd0), .a_offset(64'd0),
    .a_cmd_load(1'b0), .a_cmd_adjust(1'b0), .a_cmd_snapshot(snap_p_r), .a_tod_rd(tod_rd_w),
    .a_tod_rd_valid(tod_rd_v_w), .a_pps_enable(1'b0), .a_pps_target_ns(64'd0), .a_pps_arm(1'b0),
    .a_pps_target_rd_ns(),
    .ts_clk, .ts_resetn, .t_enable(t_en), .t_incr(t_incr), .t_adj(), .t_tod_wr(), .t_cmd_load(), .t_offset(),
    .t_cmd_adjust(), .t_cmd_snapshot(t_snap), .t_tod_snapshot(t_snap_ns), .t_tod_snapshot_valid(t_snap_v),
    .t_pps_enable(), .t_pps_target_ns(), .t_pps_arm(), .t_pps_target_live_ns(64'd0));
  timestamp_counter #(.COUNTER_WIDTH(64), .INCR_WIDTH(32), .FRAC_WIDTH(24), .PPS_P(1'b0)) u_lc (
    .clk(ts_clk), .resetn(ts_resetn), .enable_i(t_en), .incr_i(t_incr), .adj_i(32'sd0), .tod_wr_i(64'd0),
    .cmd_load_i(1'b0), .offset_i(64'sd0), .cmd_adjust_i(1'b0), .cmd_snapshot_i(t_snap), .pps_enable_i(1'b0),
    .pps_target_ns_i(64'd0), .pps_arm_i(1'b0), .timestamp_out(lc_ns_o), .tod_snapshot_o(t_snap_ns),
    .tod_snapshot_valid_o(t_snap_v), .pps_o(), .pps_target_ns_o());
endmodule
`default_nettype wire
