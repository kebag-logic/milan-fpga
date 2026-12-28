/*
 * SPDX-FileCopyrightText: 2025 Oguz Kahraman <oguz.kahraman@kebag-logic.com>
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 *
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * ptp_ts_core: takes the time of each gPTP event frame that passes, on the receive or on the transmit side.
 *
 * Frames pass through unchanged and without delay. At the first beat of each frame the module keeps the PHC's time.
 * When the frame ends and was an event message (Sync, Delay_Req, Pdelay_Req, Pdelay_Resp), it sends a record of two
 * beats:
 *   beat 0   the time, ns
 *   beat 1   [23:8] sequenceId, [7:4] messageType, [1] always 1, [0] 1 for transmit
 * Bit 1 tells a reader that polls the two words that beat 1 has come and the record is complete.
 *
 * Latency  The first beat is not the start-of-frame delimiter at the pins. On receive the delimiter came earlier, on
 *          transmit it follows. lat_corr_i is that interval in ns, and the module subtracts or adds it. The interval
 *          is measured, nothing here can see the pins.
 * C-tag    A tagged gPTP frame counts too; its fields come four octets later.
 * Queue    Two records can wait behind the one that is being sent. One more would be lost. A record is two beats,
 *          less than a gPTP frame, so this is enough while the reader takes them.
 *
 * ts_in must belong to ts_dst_clk. The time is then taken with the frame's own first beat and cannot go to another
 * frame.
 * The product does not build this module today: the gPTP plane takes the times of its own frames.
 */

`include "ethernet_packet_pkg.sv"
import ethernet_packet_pkg::*;

`default_nettype none

module ptp_ts_core #(
  parameter int IS_TX = 1,                 //! 1: transmit, 0: receive
  parameter int TDATA_WIDTH = 64,
  parameter int TS_WIDTH = 64,             //! width of a time
  parameter int METADATA_TDATA_WIDTH = 64, //! bits in a beat of a record
  parameter bit BIG_ENDIAN = 0,            //! 0: the first octet is in the lowest byte of a beat; 1: in the highest
  parameter bit [15:0] ETH_TYPE = 'h88F7
)(
  //! not used; they keep the ports as they were
  input wire ts_src_clk,
  input wire ts_src_resetn,
  //! clock and reset of everything here, ts_in included
  input wire ts_dst_clk,
  input wire ts_dst_resetn,
  //! the PHC's time, timestamp_out of timestamp_counter
  input wire [TS_WIDTH-1:0] ts_in,
  //! latency of this direction, ns; 0 corrects nothing
  input wire [31:0] lat_corr_i,

  //! frames in. Single signals, not an interface: sv2v 0.0.12 and 0.0.13 lose the connection of an interface port
  //! inside ptp_ts_top
  input  wire [TDATA_WIDTH-1:0] s_axis_tdata,
  input  wire                   s_axis_tvalid,
  output wire                   s_axis_tready,
  input  wire                   s_axis_tlast,
  input  wire [(TDATA_WIDTH/8)-1:0] s_axis_tkeep,

  //! the same frames out
  output wire [TDATA_WIDTH-1:0] m_axis_tdata,
  output wire                   m_axis_tvalid,
  input  wire                   m_axis_tready,
  output wire                   m_axis_tlast,
  output wire [(TDATA_WIDTH/8)-1:0] m_axis_tkeep,

  //! records
  output wire [METADATA_TDATA_WIDTH-1:0] ts_m_axis_tdata,
  output wire                            ts_m_axis_tvalid,
  input  wire                            ts_m_axis_tready,
  output wire                            ts_m_axis_tlast,
  output wire [(METADATA_TDATA_WIDTH/8)-1:0] ts_m_axis_tkeep
);

localparam int BEAT_BYTES = TDATA_WIDTH / BYTE_TO_BIT;

// Offset in the frame, octets, of the beat that holds a field. They fit beats of 8 octets.
//   without a tag   beat  8: EtherType (12, 13), messageType (14).  Beat 40: sequenceId (44, 45)
//   with a C-tag    beat  8: 0x8100 (12, 13).  Beat 16: EtherType (16, 17), messageType (18).
//                   Beat 48: sequenceId (48, 49)
localparam int ETHTYPE_BEAT_OFF     = 8;
localparam int SEQID_BEAT_OFF       = 40;
localparam int TAG_ETHTYPE_BEAT_OFF = 16;
localparam int TAG_SEQID_BEAT_OFF   = 48;

// Lowest bit, in its beat, of each octet. These are constants and not a function of BIG_ENDIAN, because Vivado worked
// such a function out wrongly.
localparam int LANE12 = BIG_ENDIAN ? 8*(BEAT_BYTES-1-4) : 8*4;
localparam int LANE13 = BIG_ENDIAN ? 8*(BEAT_BYTES-1-5) : 8*5;
localparam int LANE14 = BIG_ENDIAN ? 8*(BEAT_BYTES-1-6) : 8*6;
localparam int LANE44 = BIG_ENDIAN ? 8*(BEAT_BYTES-1-4) : 8*4;
localparam int LANE45 = BIG_ENDIAN ? 8*(BEAT_BYTES-1-5) : 8*5;
// octets 0, 1 and 2 of a beat: 16, 17, 18 and 48, 49 of a tagged frame
localparam int LANE_B0 = BIG_ENDIAN ? 8*(BEAT_BYTES-1-0) : 8*0;
localparam int LANE_B1 = BIG_ENDIAN ? 8*(BEAT_BYTES-1-1) : 8*1;
localparam int LANE_B2 = BIG_ENDIAN ? 8*(BEAT_BYTES-1-2) : 8*2;

//! the next beat is the first of a frame
logic start_packet = 1'b1;
//! offset of the present beat; it stops behind the last field
logic [$clog2(TAG_SEQID_BEAT_OFF + 2*BEAT_BYTES):0] byte_counter;
//! time of the present frame
logic [TS_WIDTH-1:0] ts_sop;

logic        eth_match;
logic        eth_type_valid = 1'b0;
logic [3:0]  msg_type;
logic [15:0] ptp_seq_id;
logic        ptp_seq_id_valid = 1'b0;
//! the frame has a C-tag
logic        vlan_tagged = 1'b0;

wire beat_acc = s_axis_tvalid && s_axis_tready;
//! event messages are the types 0 to 3 (IEEE 1588-2019 Table 36). Types 4 to 7 are reserved and have no time
wire is_ptp_event = eth_type_valid && eth_match &&
                    ptp_seq_id_valid && (msg_type[3:2] == 2'b00);

assign m_axis_tdata  = s_axis_tdata;
assign m_axis_tvalid = s_axis_tvalid;
assign m_axis_tkeep  = s_axis_tkeep;
assign m_axis_tlast  = s_axis_tlast;
assign s_axis_tready = m_axis_tready;

wire [TS_WIDTH-1:0] lat_corr_w = {{(TS_WIDTH-32){1'b0}}, lat_corr_i};
wire [TS_WIDTH-1:0] ts_corrected = IS_TX ? (ts_in + lat_corr_w)
                                         : (ts_in - lat_corr_w);

always_ff @(posedge ts_dst_clk) begin : sop_and_counter
  if (!ts_dst_resetn) begin
    start_packet <= 1'b1;
    byte_counter <= '0;
  end
  else if (beat_acc) begin
    if (s_axis_tlast) begin
      start_packet <= 1'b1;
      byte_counter <= '0;
    end
    else begin
      start_packet <= 1'b0;
      if (byte_counter <= TAG_SEQID_BEAT_OFF)
        byte_counter <= byte_counter + BEAT_BYTES;
    end
    if (start_packet)
      ts_sop <= ts_corrected;
  end
end

wire [7:0] et_hi = s_axis_tdata[LANE12 +: 8];
wire [7:0] et_lo = s_axis_tdata[LANE13 +: 8];
wire [7:0] mt_b  = s_axis_tdata[LANE14 +: 8];
wire [7:0] sq_hi = s_axis_tdata[LANE44 +: 8];
wire [7:0] sq_lo = s_axis_tdata[LANE45 +: 8];
// the same fields in a tagged frame
wire [7:0] tet_hi = s_axis_tdata[LANE_B0 +: 8];
wire [7:0] tet_lo = s_axis_tdata[LANE_B1 +: 8];
wire [7:0] tmt_b  = s_axis_tdata[LANE_B2 +: 8];
wire [7:0] tsq_hi = s_axis_tdata[LANE_B0 +: 8];
wire [7:0] tsq_lo = s_axis_tdata[LANE_B1 +: 8];

always_ff @(posedge ts_dst_clk) begin : field_extraction
  if (!ts_dst_resetn) begin
    eth_match        <= 1'b0;
    msg_type         <= '0;
    ptp_seq_id       <= '0;
    eth_type_valid   <= 1'b0;
    ptp_seq_id_valid <= 1'b0;
    vlan_tagged      <= 1'b0;
  end
  else if (beat_acc) begin
    if (!start_packet && byte_counter == ETHTYPE_BEAT_OFF) begin
      vlan_tagged <= ({et_hi, et_lo} == ETH_TYPE_VLAN);
      if ({et_hi, et_lo} != ETH_TYPE_VLAN) begin
        eth_match <= ({et_hi, et_lo} == ETH_TYPE);
        msg_type <= mt_b[3:0];
        eth_type_valid <= 1'b1;
      end
    end
    if (!start_packet && vlan_tagged && byte_counter == TAG_ETHTYPE_BEAT_OFF) begin
      eth_match <= ({tet_hi, tet_lo} == ETH_TYPE);
      msg_type <= tmt_b[3:0];
      eth_type_valid <= 1'b1;
    end
    if (!start_packet && !vlan_tagged && byte_counter == SEQID_BEAT_OFF) begin
      ptp_seq_id <= {sq_hi, sq_lo};
      ptp_seq_id_valid <= 1'b1;
    end
    if (!start_packet && vlan_tagged && byte_counter == TAG_SEQID_BEAT_OFF) begin
      ptp_seq_id <= {tsq_hi, tsq_lo};
      ptp_seq_id_valid <= 1'b1;
    end
    if (s_axis_tlast) begin
      eth_type_valid   <= 1'b0;
      eth_match        <= 1'b0;
      ptp_seq_id_valid <= 1'b0;
      vlan_tagged      <= 1'b0;
    end
  end
end

// ---- queue of two records, q0 is the first --------------------------------------------------------------------------
// Registers, not an array: as an array it became distributed RAM, and Vivado connected the data of sequenceId and
// messageType wrongly.
logic [TS_WIDTH-1:0] q0_ts, q1_ts;
logic [15:0]         q0_seq, q1_seq;
logic [3:0]          q0_mt, q1_mt;
logic [1:0]          rec_lvl;                  // records in the queue
wire rec_empty = rec_lvl == 2'd0;
wire rec_full  = rec_lvl == 2'd2;
wire rec_push  = beat_acc && s_axis_tlast && is_ptp_event && !rec_full;
wire rec_pop;

always_ff @(posedge ts_dst_clk) begin : record_queue
  if (!ts_dst_resetn) begin
    rec_lvl <= 2'd0;
  end
  else begin
    case ({rec_push, rec_pop})
      2'b10: rec_lvl <= rec_lvl + 2'd1;
      2'b01: rec_lvl <= rec_lvl - 2'd1;
      default: ;
    endcase
    if (rec_push && (rec_lvl == 2'd0 || (rec_lvl == 2'd1 && rec_pop))) begin
      q0_ts <= ts_sop; q0_seq <= ptp_seq_id; q0_mt <= msg_type;
    end
    else if (rec_push) begin
      q1_ts <= ts_sop; q1_seq <= ptp_seq_id; q1_mt <= msg_type;
    end
    else if (rec_pop && rec_lvl == 2'd2) begin
      q0_ts <= q1_ts; q0_seq <= q1_seq; q0_mt <= q1_mt;
    end
  end
end

// ---- sending a record ----------------------------------------------------------------------------------------------
typedef enum logic [1:0] {
  IDLE_S,
  SEND_HIGH_S, //! beat 0
  SEND_LOW_S   //! beat 1
} ts_state_t;

ts_state_t ts_state;
logic [TS_WIDTH-1:0] cur_ts;
logic [15:0]         cur_seq;
logic [3:0]          cur_mt;
logic pop_r;
assign rec_pop = pop_r;

assign ts_m_axis_tvalid = (ts_state != IDLE_S);
assign ts_m_axis_tlast  = (ts_state == SEND_LOW_S);
assign ts_m_axis_tkeep  = (ts_state == SEND_LOW_S) ? 8'h07 : 8'hFF;
assign ts_m_axis_tdata  = (ts_state == SEND_LOW_S)
                          ? {40'd0, cur_seq, cur_mt, 2'd0, 1'b1, IS_TX[0]}
                          : cur_ts;

always_ff @(posedge ts_dst_clk) begin : timestamp_record_stream_logic
  if (!ts_dst_resetn) begin
    ts_state <= IDLE_S;
    pop_r    <= 1'b0;
  end
  else begin
    pop_r <= 1'b0;
    case (ts_state)
      IDLE_S: begin
        if (!rec_empty) begin
          cur_ts   <= q0_ts;
          cur_seq  <= q0_seq;
          cur_mt   <= q0_mt;
          pop_r    <= 1'b1;
          ts_state <= SEND_HIGH_S;
        end
      end

      SEND_HIGH_S: begin
        if (ts_m_axis_tready)
          ts_state <= SEND_LOW_S;
      end

      SEND_LOW_S: begin
        if (ts_m_axis_tready) begin
          if (!rec_empty) begin
            cur_ts   <= q0_ts;
            cur_seq  <= q0_seq;
            cur_mt   <= q0_mt;
            pop_r    <= 1'b1;
            ts_state <= SEND_HIGH_S;
          end
          else begin
            ts_state <= IDLE_S;
          end
        end
      end

      default: ts_state <= IDLE_S;
    endcase
  end
end

endmodule

`default_nettype wire
