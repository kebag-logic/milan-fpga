// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// sz_tsu_lc.sv - SIZING SKETCH, not shipping RTL (#962 round 1, docs/design/SECOND_MAC.md).
//
// The timestamp unit as design (b) wires it: on the LocalClock, whose effective controls are constant (enabled,
// the nominal increment, no addend, no settime, no step). Beside the KL_gptp_tsu row on live controls, the
// difference is what the PHC history guard costs when the clock it stamps on can move.
`default_nettype none
module sz_tsu_lc (
  input  wire        clk_i, rst_n,
  input  wire [63:0] lc_ns_i,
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
  output wire [63:0] rx_stamp_o,
  output wire        rx_event_o,
  output wire        ts_valid_o,
  output wire [85:0] ts_data_o,
  input  wire        ts_take_p_i,
  output wire [15:0] dbg_drop_o, dbg_lost_o
);
  KL_gptp_tsu #(.PHC_CLK_HZ_P(50_000_000)) u_tsu (
    .clk_i, .rst_n, .rx_tdata_i, .rx_tkeep_i, .rx_tvalid_i, .rx_tready_i, .rx_tlast_i,
    .phc_ns_i(lc_ns_i), .phc_en_eff_i(1'b1), .phc_incr_eff_ns_i(32'(20 << 24)), .phc_adj_eff_ns_i(32'sd0),
    .phc_load_eff_i(1'b0), .phc_adjust_eff_i(1'b0),
    .rec_valid_i, .rec_kind_i, .rec_oidx_i, .rec_gen_i, .rec_type_i, .rec_seq_i, .rec_delta_i, .rec_abort_i,
    .seal_req_o, .seal_gen_o, .seal_ack_i, .rx_stamp_o, .rx_event_o,
    .ts_valid_o, .ts_data_o, .ts_take_p_i, .dbg_drop_o, .dbg_lost_o);
endmodule
`default_nettype wire
