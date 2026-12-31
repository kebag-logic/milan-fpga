/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 *
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * KL_mac_rmon_events: makes the pulses for the statistics counters from what the MAC shows at its boundary.
 *
 *   event                    comes from
 *   TX_FIFO_GOOD_FRAME       last beat of a frame that the MAC takes
 *   RX_FIFO_GOOD_FRAME       last beat of a received frame, without the MAC's error flag; every frame, if the MAC has
 *                            no such flag
 *   RX_FIFO_BAD_FRAME        the same, with the error flag         (HAS_RX_ERR_FLAG_P)
 *   RX_ERROR_BAD_FCS         the MAC's count of FCS errors rose    (HAS_FCS_CHECK_P)
 *   RX_ERROR_BAD_FRAME       its count of preamble errors rose     (HAS_ALIGN_CHECK_P)
 *   TX_ERROR_UNDERFLOW, TX_FIFO_OVERFLOW, TX_FIFO_BAD_FRAME, RX_FIFO_OVERFLOW
 *                            never: they happen inside the MAC, which does not report them
 *
 * cap_o says which events have a source in this build. Software must read a count without one as "not known", not as
 * "none" (register STATS_CAP). Do not make an overflow out of a waiting receive beat: that is only its first sign.
 *
 * milan_datapath counts good frames at its own ports and ignores the two good-frame events from here.
 *
 * Each event crosses to dp_clk_i in a cdc_pulse of its own. Two pulses must be about four clocks of dp_clk_i apart.
 * There is at most one for a frame. The closest FCS errors are two fragments of 1 octet in a row: 21 octets apart on
 * the wire with preamble and gap, 168 ns at 1 Gb/s. Preamble errors can come closer: a carrier of 1 octet and the gap
 * are 13 octets, 104 ns. Four clocks at 50 MHz are 80 ns.
 */

`default_nettype none

`include "ethernet_events.svh"

module KL_mac_rmon_events #(
  //! the MAC checks the FCS and counts the errors
  parameter bit HAS_FCS_CHECK_P   = 1'b1,
  //! the MAC checks the preamble and counts the errors
  parameter bit HAS_ALIGN_CHECK_P = 1'b1,
  //! the MAC flags a bad frame on its last beat
  parameter bit HAS_RX_ERR_FLAG_P = 1'b1
)(
  // ---- at the MAC, in the domain of mac_clk_i ----
  input  wire        mac_clk_i,  //! clock of the MAC's frame ports
  input  wire        mac_rst_n,  //! synchronous reset, active low
  input  wire        attached_i,       //! 1: there is a MAC; 0: no events, and cap_o is 0
  //! frames to the MAC
  input  wire        mac_tx_tvalid_i,
  input  wire        mac_tx_tready_i,
  input  wire        mac_tx_tlast_i,
  //! frames from the MAC
  input  wire        mac_rx_tvalid_i,
  input  wire        mac_rx_tready_i,
  input  wire        mac_rx_tlast_i,
  input  wire        mac_rx_err_i,     //! with the last beat: the frame is bad
  //! the MAC's counts since its reset
  input  wire [31:0] fcs_err_cnt_i,
  input  wire [31:0] align_err_cnt_i,

  // ---- at the counters, in the domain of dp_clk_i ----
  input  wire        dp_clk_i,  //! clock of the counters
  input  wire        dp_rst_n,  //! reset of the counters' side, active low
  output wire [_ETH_EVENT_COUNTER-1:0] events_o,  //! pulses, in the order of ethernet_events_t
  output wire [_ETH_EVENT_COUNTER-1:0] cap_o      //! bit n: event n has a source; constant
);

  localparam int NEV_C = _ETH_EVENT_COUNTER;
  localparam logic [NEV_C-1:0] CAP_SUPPORTED_C =
      (1 << TX_FIFO_GOOD_FRAME)
    | (1 << RX_FIFO_GOOD_FRAME)
    | (HAS_FCS_CHECK_P   ? (1 << RX_ERROR_BAD_FCS)   : 0)
    | (HAS_ALIGN_CHECK_P ? (1 << RX_ERROR_BAD_FRAME) : 0)
    | (HAS_RX_ERR_FLAG_P ? (1 << RX_FIFO_BAD_FRAME)  : 0);

  assign cap_o = attached_i ? CAP_SUPPORTED_C : '0;

  // ---- events, in the domain of mac_clk_i --------------------------------------------------------------------------
  wire tx_eof_w = mac_tx_tvalid_i & mac_tx_tready_i & mac_tx_tlast_i;
  wire rx_eof_w = mac_rx_tvalid_i & mac_rx_tready_i & mac_rx_tlast_i;
  wire rx_bad_w = rx_eof_w &  mac_rx_err_i & HAS_RX_ERR_FLAG_P;
  wire rx_good_w = rx_eof_w & ~rx_bad_w;

  // A count that falls means that the MAC was reset, not that there was an error. So the error at which the count wraps
  // to 0 is lost (#1299).
  logic [31:0] fcs_cnt_r, align_cnt_r;
  logic        fcs_evt_r, align_evt_r;
  always_ff @(posedge mac_clk_i) begin : mac_err_delta
    if (!mac_rst_n) begin
      fcs_cnt_r   <= 32'd0;
      align_cnt_r <= 32'd0;
      fcs_evt_r   <= 1'b0;
      align_evt_r <= 1'b0;
    end
    else begin
      fcs_cnt_r   <= fcs_err_cnt_i;
      align_cnt_r <= align_err_cnt_i;
      fcs_evt_r   <= HAS_FCS_CHECK_P   & attached_i & (fcs_err_cnt_i   > fcs_cnt_r);
      align_evt_r <= HAS_ALIGN_CHECK_P & attached_i & (align_err_cnt_i > align_cnt_r);
    end
  end : mac_err_delta

  logic [_ETH_EVENT_COUNTER-1:0] src_evt_w;
  always_comb begin : src_event_map
    src_evt_w                       = '0;
    src_evt_w[TX_FIFO_GOOD_FRAME]   = tx_eof_w  & attached_i;
    src_evt_w[RX_FIFO_GOOD_FRAME]   = rx_good_w & attached_i;
    src_evt_w[RX_FIFO_BAD_FRAME]    = rx_bad_w  & attached_i;
    src_evt_w[RX_ERROR_BAD_FCS]     = fcs_evt_r;
    src_evt_w[RX_ERROR_BAD_FRAME]   = align_evt_r;
  end : src_event_map

  // ---- to the domain of dp_clk_i -----------------------------------------------------------------------------------
  genvar gi;
  generate
    for (gi = 0; gi < _ETH_EVENT_COUNTER; gi++) begin : gen_evt_cdc
      if (CAP_SUPPORTED_C[gi]) begin : gen_live_lane
        cdc_pulse #(.DEST_SYNC_FF(2)) evt_cdc (
          .src_clk    (mac_clk_i),
          .src_rst_n  (mac_rst_n),
          .src_pulse  (src_evt_w[gi]),
          .dest_clk   (dp_clk_i),
          .dest_rst_n (dp_rst_n),
          .dest_pulse (events_o[gi])
        );
      end
      else begin : gen_dead_lane
        assign events_o[gi] = 1'b0;
      end
    end : gen_evt_cdc
  endgenerate

endmodule

`default_nettype wire
