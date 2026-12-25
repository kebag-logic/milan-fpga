/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
//---------------------------------------------------------------------------//
//  File        : KL_ctl_tx_fifo.sv
//  Project     : Milan AVTP
//
//  Description : The control lane's frame FIFO (#1115), between ctl_tx_mux
//                and the IFG gasket in milan_datapath. A packer feeds a
//                control frame one octet a clock, nine clocks a beat, so cut
//                through to the trunk a frame held adp_tx_mux for its whole
//                fill. Stored whole here, a frame holds the trunk only for its
//                beats, one a clock as the MAC takes them.
//
//                The FIFO keeps no keep lanes: a beat carries its highest
//                valid lane in tuser (every beat but a frame's last is full,
//                its keep contiguous from lane 0), as the gPTP plane's FIFOs
//                do, so a beat is 64 + 1 + 3 bits and 256 beats fit one
//                RAMB36. The output's keep is lanes 0 to that lane.
//
//                BEATS_P must hold the longest control frame with
//                ctl_tx_mux's closing beat (the elaboration check below). A
//                longer frame is dropped whole and pulses overflow_o. Nothing
//                is dropped for space: while a frame has no room, the input
//                waits.
//---------------------------------------------------------------------------//

`default_nettype none

module KL_ctl_tx_fifo #(
    parameter int unsigned DATA_WIDTH = 64,
    parameter int unsigned BEATS_P    = 256,  //! frame FIFO depth in beats
    //! the longest frame any control source offers, without FCS: IEEE
    //! 802.3-2022 3.2.7's 1,518-octet untagged maximum less its FCS (the
    //! mailbox contract's MBX_FRAME_BYTES_MAX, the processor's largest slot)
    parameter int unsigned FRAME_OCTETS_MAX_P = 1514
)(
    //! the control lane's clock and its active-low reset
    input  wire                                clk_i,
    input  wire                                rst_n,

    //! a control frame from ctl_tx_mux: every beat but its last full, the
    //! last's keep contiguous from lane 0; s_tready is low while the frame
    //! has no room
    input  wire [DATA_WIDTH-1:0]               s_tdata,
    input  wire [DATA_WIDTH/8-1:0]             s_tkeep,
    input  wire                                s_tvalid,
    input  wire                                s_tlast,
    output wire                                s_tready,

    //! a whole stored frame towards the IFG gasket: no beat is offered until
    //! its frame's last beat is held, and m_tkeep is lanes 0 to the beat's
    //! highest valid lane
    output wire [DATA_WIDTH-1:0]               m_tdata,
    output wire [DATA_WIDTH/8-1:0]             m_tkeep,
    output wire                                m_tvalid,
    output wire                                m_tlast,
    input  wire                                m_tready,

    //! beats held in the RAM, a frame's from its first
    output wire [$clog2(BEATS_P):0]            depth_o,
    //! a frame longer than BEATS_P was dropped
    output wire                                overflow_o
);

  localparam int unsigned LANES_C  = DATA_WIDTH / 8;
  localparam int unsigned LANE_W_C = (LANES_C > 1) ? $clog2(LANES_C) : 1;

  if (BEATS_P * LANES_C < FRAME_OCTETS_MAX_P + LANES_C) begin : g_refuse_depth
    $error("KL_ctl_tx_fifo: %0d beats hold %0d octets, short of a %0d-octet frame and its closing beat.",
           BEATS_P, BEATS_P * LANES_C, FRAME_OCTETS_MAX_P);
  end

  //! the highest lane a beat carries (keep is contiguous from lane 0)
  logic [LANE_W_C-1:0] s_top_w;
  always_comb begin : top_lane
    s_top_w = '0;
    for (int unsigned i = 0; i < LANES_C; i++) begin
      if (s_tkeep[i]) s_top_w = LANE_W_C'(i);
    end
  end : top_lane

  wire [LANE_W_C-1:0] m_top_w;
  //! lanes 0 to the beat's highest
  assign m_tkeep = {LANES_C{1'b1}} >> (LANE_W_C'(LANES_C - 1) - m_top_w);

  axis_fifo #(
    .DEPTH               (BEATS_P),
    .DATA_WIDTH          (DATA_WIDTH),
    .KEEP_ENABLE         (0),
    .KEEP_WIDTH          (LANES_C),
    .LAST_ENABLE         (1),
    .ID_ENABLE           (0),
    .DEST_ENABLE         (0),
    .USER_ENABLE         (1),
    .USER_WIDTH          (LANE_W_C),
    .FRAME_FIFO          (1),
    .DROP_OVERSIZE_FRAME (1),
    .DROP_WHEN_FULL      (0),
    //! tuser carries the lane, so no frame is judged bad
    .USER_BAD_FRAME_VALUE(LANE_W_C'(0)),
    .USER_BAD_FRAME_MASK (LANE_W_C'(0)),
    .DROP_BAD_FRAME      (0)
  ) u_fifo (
    .clk                (clk_i),
    .rst                (~rst_n),
    .s_axis_tdata       (s_tdata),
    .s_axis_tkeep       ('1),
    .s_axis_tvalid      (s_tvalid),
    .s_axis_tready      (s_tready),
    .s_axis_tlast       (s_tlast),
    .s_axis_tid         ('0),
    .s_axis_tdest       ('0),
    .s_axis_tuser       (s_top_w),
    .m_axis_tdata       (m_tdata),
    .m_axis_tkeep       (),
    .m_axis_tvalid      (m_tvalid),
    .m_axis_tready      (m_tready),
    .m_axis_tlast       (m_tlast),
    .m_axis_tid         (),
    .m_axis_tdest       (),
    .m_axis_tuser       (m_top_w),
    .status_depth       (depth_o),
    .status_depth_commit(),
    .status_overflow    (overflow_o),
    .status_bad_frame   (),
    .status_good_frame  (),
    .pause_req          (1'b0),
    .pause_ack          ()
  );

endmodule

`default_nettype wire
