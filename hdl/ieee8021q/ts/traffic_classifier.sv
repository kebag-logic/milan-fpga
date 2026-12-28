/*
 * SPDX-FileCopyrightText: 2025 Oguz Kahraman <oguz.kahraman@kebag-logic.com>
 *
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * traffic_classifier: gives each Ethernet frame the number of its egress queue.
 *
 * The number leaves on m_axis.tdest, and m_axis.tuser[0] says whether the frame may be dropped first. Both are right
 * from the first beat and stay to the last, so the demultiplexer behind never splits a frame. The frame itself does
 * not change.
 *
 * Two paths run side by side:
 *   data       The beats go through a FIFO.
 *   header     The first 18 octets, a header with a tag, go to traffic_class_map, which chooses the queue. The result
 *              is one entry in tq_mem.
 * The first beat of a frame waits for the entry, and the last beat takes it away.
 *
 * Each frame makes exactly one entry, also one that ends before its header is complete. It then gets some queue and
 * some tuser[0]; without an entry it would take those of the next frame. Frames may follow each other without a gap
 * (REQ-CLS-06). docs/findings/CBS_DATAPATH_BUG.md tells what went wrong with a fixed delay in
 * the place of tq_mem.
 *
 * Limits: TDATA_WIDTH must be that of ethernet_packet_pkg, as the header buffer has its size from there. tq_mem has no
 * "full": the data FIFO, FIFO_DEPTH octets, must with its output registers not hold more than TQ_DEPTH beats.
 *
 * The product does not build this module today; its senders are arbitrated in milan_datapath.
 */

`include "ethernet_packet_pkg.sv"
import ethernet_packet_pkg::*;

`default_nettype none

module traffic_classifier #(
  parameter int TDATA_WIDTH = 64,      //! bits of a beat; see the limits above
  parameter bit BIG_ENDIAN = 1,        //! 1: the first octet of a beat is at the top; 0: at the bottom
  parameter int NUMBER_OF_QUEUES = 5,  //! egress queues
  parameter int FIFO_DEPTH = 64        //! size of the data FIFO; see the limits above
)(
  input wire clk,                  //! clock of both streams and the configuration
  input wire resetn,               //! synchronous, active low

  // ---- configuration, passed on to traffic_class_map (REQ-CLS-01 to 04) ----
  input wire        use_pcp_i,      //! 1: tables; 0: EtherType
  input wire        dmac_check_i,   //! 1: gPTP needs its reserved address too (REQ-CLS-07)
  input wire        ctrl_class_i,   //! 1: control frames have their own queue (REQ-CLS-10)
  input wire [2:0]  default_pcp_i,  //! priority of a frame without a tag
  input wire [23:0] pcp_tc_map_i,   //! priority to traffic class, 8 entries of 3 bits
  input wire [23:0] prio_regen_i,   //! priority to regenerated priority, 8 entries of 3 bits
  input wire [31:0] tc_queue_map_i, //! traffic class to queue, 8 entries of clog2(NUMBER_OF_QUEUES) bits

  axi_stream_if.slave s_axis,      //! the frames, not changed on their way
  axi_stream_if.master m_axis      //! the frames again; tdest: the queue, tuser[0]: may be dropped first
);

// ---- data ----
axi_stream_if #(.TDATA_WIDTH_P(TDATA_WIDTH)) m_axis_fifo();
axis_fifo #(
   .DEPTH(FIFO_DEPTH),
   .DATA_WIDTH(TDATA_WIDTH),
   .KEEP_ENABLE(1),
   .KEEP_WIDTH(TDATA_WIDTH/8),
   .LAST_ENABLE(1),
   .ID_ENABLE(0),
   .DEST_ENABLE(0),
   .USER_ENABLE(0),
   .FRAME_FIFO(0)
)
eth_packet_buffer(
  .clk(clk),
  .rst(~resetn),

  .s_axis_tdata(s_axis.tdata),
  .s_axis_tkeep(s_axis.tkeep),
  .s_axis_tvalid(s_axis.tvalid),
  .s_axis_tready(s_axis.tready),
  .s_axis_tlast(s_axis.tlast),
  .s_axis_tid('0),
  .s_axis_tdest('0),
  .s_axis_tuser('0),

  .m_axis_tdata(m_axis_fifo.tdata),
  .m_axis_tkeep(m_axis_fifo.tkeep),
  .m_axis_tvalid(m_axis_fifo.tvalid),
  .m_axis_tready(m_axis_fifo.tready),
  .m_axis_tlast(m_axis_fifo.tlast),
  .m_axis_tid(),
  .m_axis_tdest(),
  .m_axis_tuser(),

  .pause_req(1'b0),
  .pause_ack(),
  .status_depth(),
  .status_depth_commit(),
  .status_overflow(),
  .status_bad_frame(),
  .status_good_frame()
);

// ---- header ----
//! the 18 octets have been taken in
logic header_ready;
//! the first beats of the frame. When it is complete, the first octet is at the top
logic [ETH_HEADER_BUFFER_WIDTH-1:0] eth_header;
//! octets in eth_header, whole beats
logic [$clog2(ETH_HEADER_WIDTH):0] byte_counter;
//! the two octets behind the addresses: the EtherType, or 0x8100 if a tag follows
logic [ETH_TYPE_BIT_WIDTH-1:0] eth_type_raw;

// ---- one entry a frame: {may be dropped, queue} ----
localparam int TQ_DEPTH = 32;   //! power of two, not less than the beats in the data FIFO: a frame can be one beat long
localparam int TQW = (NUMBER_OF_QUEUES <= 1) ? 1 : $clog2(NUMBER_OF_QUEUES);
logic [TQW:0] tq_mem [0:TQ_DEPTH-1];
logic [$clog2(TQ_DEPTH):0] tq_wr, tq_rd;
wire tq_empty = (tq_wr == tq_rd);
wire [$clog2(TQ_DEPTH)-1:0] tq_wr_idx = tq_wr[$clog2(TQ_DEPTH)-1:0];
wire [$clog2(TQ_DEPTH)-1:0] tq_rd_idx = tq_rd[$clog2(TQ_DEPTH)-1:0];
//! the frame that comes in has its entry
logic tq_pushed;

wire in_acc = s_axis.tvalid && s_axis.tready;
//! the beat with its first octet at the top
wire [TDATA_WIDTH-1:0] beat_be = BIG_ENDIAN ? s_axis.tdata
                                            : reorder_endian_func(s_axis.tdata, TDATA_WIDTH);
//! eth_header with this beat
wire [ETH_HEADER_BUFFER_WIDTH-1:0] hdr_shifted =
      {eth_header[ETH_HEADER_BUFFER_WIDTH-TDATA_WIDTH-1:0], beat_be};
//! this beat completes the header
wire completes_now = !header_ready &&
      (byte_counter + (TDATA_WIDTH / BYTE_TO_BIT) >= ETH_HEADER_WIDTH);
//! writes the entry: when the header is complete, or at the end of a frame that is too short
wire do_push = in_acc && !tq_pushed && (completes_now || s_axis.tlast);
wire [ETH_HEADER_BUFFER_WIDTH-1:0] hdr_eff = header_ready ? eth_header : hdr_shifted;

ethernet_vlan_hdr_t eth_packet;

wire        vlan_valid = (eth_packet.vlan_tpid == ETH_TYPE_VLAN);
wire [2:0]  frame_pcp  = eth_packet.vlan_tci[VLAN_TCI_BIT_WIDTH-1 -: PCP_BIT_WIDTH];
wire        frame_dei  = eth_packet.vlan_tci[VLAN_TCI_BIT_WIDTH-1-PCP_BIT_WIDTH];
//! may be dropped first (REQ-CLS-05; 802.1Q 6.9.1, 6.9.3). Without a tag there is no such bit, only data in its place
wire        frame_de   = vlan_valid && frame_dei;
wire [$clog2(NUMBER_OF_QUEUES)-1:0] network_priority;
//! compared in traffic_class_map only, which has the one table of reserved addresses
wire [MAC_ADDR_BIT_WIDTH-1:0] frame_dmac = eth_packet.eth_common_hdr.dst_mac;

assign header_ready = (byte_counter >= ETH_HEADER_WIDTH);

// ---- output: a frame waits for its entry ----
assign m_axis.tdata  = m_axis_fifo.tdata;
assign m_axis.tkeep  = m_axis_fifo.tkeep;
assign m_axis.tvalid = m_axis_fifo.tvalid && !tq_empty;
assign m_axis.tlast  = m_axis_fifo.tlast;
assign m_axis.tdest  = tq_mem[tq_rd_idx][TQW-1:0];
//! traffic_queues does not carry this bit on: a policer belongs before the queues (REQ-CLS-09)
assign m_axis.tuser  = tq_mem[tq_rd_idx][TQW];
assign m_axis_fifo.tready = m_axis.tready && !tq_empty;

traffic_class_map #(
  .NUMBER_OF_QUEUES(NUMBER_OF_QUEUES)
) class_map (
  .use_pcp_i     (use_pcp_i),
  .default_pcp_i (default_pcp_i),
  .pcp_tc_map_i  (pcp_tc_map_i),
  .prio_regen_i  (prio_regen_i),
  .tc_queue_map_i(tc_queue_map_i),
  .dmac_check_i  (dmac_check_i),
  .ctrl_class_en_i(ctrl_class_i),
  .vlan_valid_i  (vlan_valid),
  .pcp_i         (frame_pcp),
  .dei_i         (frame_dei),
  .dmac_i        (frame_dmac),
  .eth_type_i    (eth_packet.eth_common_hdr.eth_type),
  .tdest_o       (network_priority)
);


//! Every last beat starts the parser again, whether or not the header was complete.
always_ff @(posedge clk)begin : data_slice
  if(!resetn)begin
    byte_counter <= 'd0;
    eth_header <= 'd0;
  end
  else if (in_acc) begin
    if (s_axis.tlast)
      byte_counter <= 'd0;
    else if (!header_ready)
      byte_counter <= byte_counter + (TDATA_WIDTH / BYTE_TO_BIT);
    if (!header_ready)
      eth_header <= hdr_shifted;
  end
end

always_ff @(posedge clk)begin : tdest_sideband
  if(!resetn) begin
    tq_wr <= '0;
    tq_rd <= '0;
    tq_pushed <= 1'b0;
  end
  else begin
    if (do_push) begin
      tq_mem[tq_wr_idx] <= {frame_de, network_priority};
      tq_wr <= tq_wr + 1'b1;
    end
    if (in_acc)
      tq_pushed <= s_axis.tlast ? 1'b0 : (tq_pushed || do_push);
    if (m_axis.tvalid && m_axis.tready && m_axis.tlast)
      tq_rd <= tq_rd + 1'b1;
  end
end

always_comb begin : parse_eth_header
  eth_packet = '0;
  eth_type_raw = '0;

  eth_packet.eth_common_hdr.dst_mac =
    hdr_eff[ETH_HEADER_BUFFER_WIDTH-1 -: MAC_ADDR_BIT_WIDTH];
  eth_packet.eth_common_hdr.src_mac =
    hdr_eff[ETH_HEADER_BUFFER_WIDTH-MAC_ADDR_BIT_WIDTH-1 -: MAC_ADDR_BIT_WIDTH];
  eth_type_raw =
    hdr_eff[ETH_HEADER_BUFFER_WIDTH-(2*MAC_ADDR_BIT_WIDTH)-1 -: ETH_TYPE_BIT_WIDTH];
  if(eth_type_raw == ETH_TYPE_VLAN)begin
    eth_packet.vlan_tpid = eth_type_raw;
    eth_packet.vlan_tci = hdr_eff[ETH_HEADER_BUFFER_WIDTH-(2*MAC_ADDR_BIT_WIDTH)-
                            ETH_TYPE_BIT_WIDTH-1 -: VLAN_TCI_BIT_WIDTH];
    eth_packet.eth_common_hdr.eth_type = hdr_eff[ETH_HEADER_BUFFER_WIDTH-(2*MAC_ADDR_BIT_WIDTH)-
                            ETH_TYPE_BIT_WIDTH-VLAN_TCI_BIT_WIDTH-1 -: ETH_TYPE_BIT_WIDTH];
  end
  else begin
    eth_packet.eth_common_hdr.eth_type = eth_type_raw;
  end
end

endmodule

`default_nettype wire
