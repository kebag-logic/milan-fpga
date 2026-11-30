// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// sz_b_if.sv - SIZING SKETCH, not shipping RTL (#962 round 1, docs/design/SECOND_MAC.md, design (b)).
//
// What each interface carries under design (b), one free-running LocalClock and a rate and offset stage an
// interface, besides its MAC and its launch observer (priced apart): the stage's CSR face (the addend, a step's
// offset, the step and anchor strobes, the anchor read back), its crossing (ptp_csr_sync with what the stage does
// not use tied off: no settime, no snapshot payload, a constant increment), the anchor's return crossing
// (cdc_handshake), the stage (KL_ptp_rate_stage), and the timestamp unit (KL_gptp_tsu) on the LocalClock, whose
// effective controls are constant. The LocalClock itself is sz_b_lc.sv, one a system.
`default_nettype none
module sz_b_if (
  input  wire        aclk, aresetn,
  input  wire        ts_clk, ts_resetn,
  input  wire        wr_i,
  input  wire [3:0]  wr_addr_i,
  input  wire [31:0] wr_data_i,
  input  wire [3:0]  rd_addr_i,
  output logic [31:0] rd_data_o,
  input  wire [63:0] lc_ns_i,              // the system's LocalClock (sz_b_lc)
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
  localparam logic [31:0] INCR_C = 32'(20 << 24);
  localparam int unsigned ANC_W_C = 8 + 64 + 88;

  // ---- the face
  logic [31:0]        adj_r;
  logic [63:0]        offset_r;
  logic               step_p_r, anchor_p_r;
  logic [ANC_W_C-1:0] anc_a_r;    // the anchor, in this clock
  wire  [ANC_W_C-1:0] anc_a_w;
  wire                anc_a_v_w;
  always_ff @(posedge aclk) begin : face
    if (!aresetn) begin
      adj_r <= '0; offset_r <= '0; step_p_r <= 1'b0; anchor_p_r <= 1'b0; anc_a_r <= '0; rd_data_o <= '0;
    end else begin
      step_p_r <= 1'b0; anchor_p_r <= 1'b0;
      if (wr_i) begin
        case (wr_addr_i)
          4'd2: adj_r <= wr_data_i;
          4'd5: offset_r[31:0] <= wr_data_i;
          4'd6: offset_r[63:32] <= wr_data_i;
          4'd7: begin step_p_r <= wr_data_i[1]; anchor_p_r <= wr_data_i[3]; end
          default: ;
        endcase
      end
      if (anc_a_v_w) anc_a_r <= anc_a_w;
      case (rd_addr_i)
        4'd2:  rd_data_o <= adj_r;
        4'd8:  rd_data_o <= anc_a_r[88 +: 32];          // the anchor's LocalClock, low
        4'd9:  rd_data_o <= anc_a_r[120 +: 32];         // and high
        4'd10: rd_data_o <= anc_a_r[0 +: 32];           // R, low: its fraction and the ns's low byte
        4'd11: rd_data_o <= anc_a_r[32 +: 32];
        4'd12: rd_data_o <= {8'd0, anc_a_r[64 +: 24]};
        4'd13: rd_data_o <= {24'd0, anc_a_r[152 +: 8]}; // the generation
        default: rd_data_o <= '0;
      endcase
    end
  end : face

  // ---- the crossing: the addend, the step and the anchor strobe; nothing else of the PTP block
  wire        t_adjust, t_anchor;
  wire [31:0] t_adj;
  wire [63:0] t_offset;
  ptp_csr_sync #(.TS_WIDTH(64), .INCR_WIDTH(32), .PPS_P(1'b0)) u_sync (
    .aclk, .aresetn, .a_enable(1'b1), .a_incr(INCR_C), .a_adj(adj_r), .a_tod_wr(64'd0), .a_offset(offset_r),
    .a_cmd_load(1'b0), .a_cmd_adjust(step_p_r), .a_cmd_snapshot(anchor_p_r), .a_tod_rd(), .a_tod_rd_valid(),
    .a_pps_enable(1'b0), .a_pps_target_ns(64'd0), .a_pps_arm(1'b0), .a_pps_target_rd_ns(),
    .ts_clk, .ts_resetn, .t_enable(), .t_incr(), .t_adj(t_adj), .t_tod_wr(), .t_cmd_load(), .t_offset(t_offset),
    .t_cmd_adjust(t_adjust), .t_cmd_snapshot(t_anchor), .t_tod_snapshot(64'd0), .t_tod_snapshot_valid(1'b0),
    .t_pps_enable(), .t_pps_target_ns(), .t_pps_arm(), .t_pps_target_live_ns(64'd0));

  // ---- the stage; the sign in a declaration, not a cast in a port connection (CODE_QUALITY Rule 4)
  wire signed [31:0] t_adj_s = t_adj;
  wire signed [63:0] t_offset_s = t_offset;
  wire [63:0] anc_lc_w;
  wire [87:0] anc_r_w;
  wire [7:0]  anc_gen_w;
  KL_ptp_rate_stage u_stage (
    .clk_i(ts_clk), .rst_n(ts_resetn), .lc_ns_i, .lc_frac_i(24'd0), .adj_i(t_adj_s),
    .offset_i(t_offset_s), .step_i(t_adjust), .anchor_i(t_anchor), .ns_o(phc_ns_o),
    .anc_lc_o(anc_lc_w), .anc_r_o(anc_r_w), .anc_gen_o(anc_gen_w));

  // ---- the anchor back to the CSR's clock: a held copy, sent once a generation
  logic [ANC_W_C-1:0] anc_hold_r;
  logic [7:0]         sent_gen_r;
  logic               send_r;
  wire                rcv_w;
  always_ff @(posedge ts_clk) begin : anchor_out
    if (!ts_resetn) begin
      anc_hold_r <= '0; sent_gen_r <= '0; send_r <= 1'b0;
    end else if (!send_r) begin
      if (anc_gen_w != sent_gen_r) begin
        anc_hold_r <= {anc_gen_w, anc_lc_w, anc_r_w};
        send_r     <= 1'b1;
      end
    end else if (rcv_w) begin
      send_r     <= 1'b0;
      sent_gen_r <= anc_hold_r[152 +: 8];
    end
  end : anchor_out
  cdc_handshake #(.WIDTH(ANC_W_C)) u_anc_cdc (
    .src_clk(ts_clk), .src_rst_n(ts_resetn), .src_in(anc_hold_r), .src_send(send_r), .src_rcv(rcv_w),
    .dest_clk(aclk), .dest_rst_n(aresetn), .dest_out(anc_a_w), .dest_req(anc_a_v_w));

  // ---- the timestamp unit on the LocalClock: every effective control constant, so its history guard folds away
  KL_gptp_tsu #(.PHC_CLK_HZ_P(50_000_000)) u_tsu (
    .clk_i(ts_clk), .rst_n(ts_resetn),
    .rx_tdata_i, .rx_tkeep_i, .rx_tvalid_i, .rx_tready_i, .rx_tlast_i,
    .phc_ns_i(lc_ns_i), .phc_en_eff_i(1'b1), .phc_incr_eff_ns_i(INCR_C), .phc_adj_eff_ns_i(32'sd0),
    .phc_load_eff_i(1'b0), .phc_adjust_eff_i(1'b0),
    .rec_valid_i, .rec_kind_i, .rec_oidx_i, .rec_gen_i, .rec_type_i, .rec_seq_i, .rec_delta_i, .rec_abort_i,
    .seal_req_o, .seal_gen_o, .seal_ack_i, .rx_stamp_o, .rx_event_o,
    .ts_valid_o, .ts_data_o, .ts_take_p_i, .dbg_drop_o, .dbg_lost_o);
endmodule
`default_nettype wire
