/*
 * SPDX-FileCopyrightText: 2025 Oguz Kahraman <oguz.kahraman@kebag-logic.com>
 *
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * ethernet_packet_pkg: sizes, addresses and types of Ethernet frames, and the egress queues with their default slopes.
 *
 * The queues belong to the blocks of hdl/ieee8021q/ts. The product does not build these today, but milan_csr still has
 * their registers and repeats the slopes and credits as reset values. sw/builder/test_builder.py compares the two.
 * docs/reference/EGRESS_QUEUE_MAP.md describes the queues.
 *
 * Names in _WIDTH count octets, names in _BIT_WIDTH bits, but for TDATA_WIDTH and ETH_HEADER_BUFFER_WIDTH, which count
 * bits.
 */

`include "parameters.svh"

`ifndef ETHERNET_PACKET_PKG_SV
`define ETHERNET_PACKET_PKG_SV

package ethernet_packet_pkg;

// ---- header sizes ----
parameter int BYTE_TO_BIT     = 8;

//! one beat of the packet streams
parameter int TDATA_WIDTH = `AXIS_DATA_WIDTH;

parameter int MAC_ADDR_WIDTH  = 6;
parameter int MAC_ADDR_BIT_WIDTH  = MAC_ADDR_WIDTH * BYTE_TO_BIT;

parameter int ETH_TYPE_WIDTH  = 2;
parameter int ETH_TYPE_BIT_WIDTH  = ETH_TYPE_WIDTH * BYTE_TO_BIT;

//! the C-tag: TPID and TCI
parameter int VLAN_TPID_WIDTH = 2;
parameter int VLAN_TPID_BIT_WIDTH = VLAN_TPID_WIDTH * BYTE_TO_BIT;
parameter int VLAN_TCI_WIDTH  = 2;
parameter int VLAN_TCI_BIT_WIDTH  = VLAN_TCI_WIDTH * BYTE_TO_BIT;

parameter int VLAN_TAG_WIDTH  = VLAN_TPID_WIDTH + VLAN_TCI_WIDTH;

//! the header of a frame with a tag
parameter int ETH_HEADER_WIDTH = (MAC_ADDR_WIDTH * 2) + ETH_TYPE_WIDTH + VLAN_TAG_WIDTH;
parameter int ETH_HEADER_BIT_WIDTH = ETH_HEADER_WIDTH * BYTE_TO_BIT;

//! the beats that hold this header, and their bits
parameter int ETH_HEADER_CHUNKS = (ETH_HEADER_BIT_WIDTH + TDATA_WIDTH - 1) / TDATA_WIDTH;
parameter int ETH_HEADER_BUFFER_WIDTH = ETH_HEADER_CHUNKS * TDATA_WIDTH;

//! the priority in the TCI
parameter int PCP_BIT_WIDTH = 3;

// ---- egress queues ----
//! q0 to q4. A higher number has the higher priority. Do not add a spare one: a queue costs about
//! 150 slices of an XC7A100T that is full (an estimate, docs/history/v1/NXN_ARCHITECTURE.md 6.3)
parameter int NUMBER_OF_QUEUES = 5;

parameter int PRIORITY_QUEUES_BIT_WIDTH = $clog2(NUMBER_OF_QUEUES);

// ---- headers ----
typedef struct packed {
  logic [MAC_ADDR_BIT_WIDTH-1:0] dst_mac;
  logic [MAC_ADDR_BIT_WIDTH-1:0] src_mac;
  logic [ETH_TYPE_BIT_WIDTH-1:0] eth_type;
} ethernet_hdr_t;

//! a header with a tag. The order is not that of the wire, where the tag stands before the EtherType: fill it field by
//! field
typedef struct packed {
  ethernet_hdr_t eth_common_hdr;
  logic [VLAN_TPID_BIT_WIDTH-1:0] vlan_tpid;
  logic [VLAN_TCI_BIT_WIDTH-1:0] vlan_tci;
} ethernet_vlan_hdr_t;

// ---- EtherTypes ----
parameter logic [ETH_TYPE_BIT_WIDTH-1:0] ETH_TYPE_VLAN = 16'h8100;
parameter logic [ETH_TYPE_BIT_WIDTH-1:0] ETH_TYPE_PTP = 16'h88F7;
parameter logic [ETH_TYPE_BIT_WIDTH-1:0] ETH_TYPE_AVTP = 16'h22F0;
parameter logic [ETH_TYPE_BIT_WIDTH-1:0] ETH_TYPE_MSRP = 16'h22EA;
parameter logic [ETH_TYPE_BIT_WIDTH-1:0] ETH_TYPE_MVRP = 16'h88F5;

// ---- reserved group addresses of the control protocols ----
// Control frames have no tag, so they have no priority. traffic_class_map knows them by these addresses. The first
// octet of the wire is at the top.
//! gPTP and MSRP share this one (802.1Q Table 8-1). The EtherType tells them apart, and they go to different queues
parameter logic [MAC_ADDR_BIT_WIDTH-1:0] MAC_DST_NEAREST_BRIDGE = 48'h0180_C200_000E;
//! MVRP
parameter logic [MAC_ADDR_BIT_WIDTH-1:0] MAC_DST_MVRP           = 48'h0180_C200_0021;
//! ADP and ACMP (IEEE 1722.1-2021 Table B.1)
parameter logic [MAC_ADDR_BIT_WIDTH-1:0] MAC_DST_ATDECC         = 48'h91E0_F001_0000;
//! MAAP (IEEE 1722-2016 Annex B)
parameter logic [MAC_ADDR_BIT_WIDTH-1:0] MAC_DST_MAAP           = 48'h91E0_F000_FF00;

//! the lowest bit of the first octet. 1: a group address, 0: a single station
parameter int MAC_IG_BIT = MAC_ADDR_BIT_WIDTH - BYTE_TO_BIT;

//! Reverses the order of the lowest `width` / 8 octets. `width` is a multiple of 8, at most TDATA_WIDTH. The bits
//! above are not set.
function automatic logic [TDATA_WIDTH-1:0] reorder_endian_func(
  input logic [TDATA_WIDTH-1:0] data_in,
  input int width
);
  logic [TDATA_WIDTH-1:0] data_out;
  for(int i=0; i < width/BYTE_TO_BIT; i++)begin
    data_out[i*BYTE_TO_BIT+:BYTE_TO_BIT] = data_in[(width - BYTE_TO_BIT*(i+1))+: BYTE_TO_BIT];
  end
  return data_out;
endfunction

/**
 * What each queue carries. The value is the number of the queue, so the order here is the order of the priorities.
 *
 * gPTP stands below the two shaped queues on purpose. Credit-based shaping expects these on top (IEEE 802.1Q-2018
 * 8.6.8.2): a queue above them could hold up a class A frame for longer than its credit allows for. A gPTP frame loses
 * nothing by waiting, as its time is taken when it leaves.
 */
typedef enum logic [PRIORITY_QUEUES_BIT_WIDTH-1:0] {
  BEST_EFFORT    = 3'd0, //!< all other frames
  CONTROL_CLASS  = 3'd1, //!< MAAP, MSRP, MVRP, ADP, ACMP, AECP
  GPTP_CLASS     = 3'd2, //!< gPTP
  SRB_CLASS      = 3'd3, //!< streams of class B; only the tables of traffic_class_map lead here
  SRA_CLASS      = 3'd4  //!< streams of class A
} network_priority_t;

//! The highest set bit of `req`, so the queue that goes first, or -1 if none is set.
function automatic int priority_encode(input logic [NUMBER_OF_QUEUES-1:0] req);
  int sel;
  sel = -1;
  for (int i = NUMBER_OF_QUEUES - 1; i >= 0; i--) begin
    if (req[i] && sel == -1) begin
      sel = i;
    end
  end
  return sel;
endfunction

// ---- default slopes and credits, entry 0 is q0 ----
//! idleSlope at 1 Gb/s, bits/s. The sum is 72.5 % of the link; 75 % is the most that may be given away (REQ-CBS-03).
//! The rest is free on purpose. After reset no queue is shaped
parameter int IDLE_SLOPE_1G [0:NUMBER_OF_QUEUES-1] = '{
   25_000_000,  //!< best effort, 2.5 %
   50_000_000,  //!< control, 5 %
   50_000_000,  //!< gPTP, 5 %
  150_000_000,  //!< class B, 15 %
  450_000_000   //!< class A, 45 %
};

//! the same shares at 100 Mb/s. No module reads it, only benches and test_builder.py
parameter int IDLE_SLOPE_100M [0:NUMBER_OF_QUEUES-1] = '{
   2_500_000,
   5_000_000,
   5_000_000,
  15_000_000,
  45_000_000
};

//! the largest frame, octets: 1500 of data, the header with a tag and the FCS
parameter int MAX_FRAME_SIZE = 1522;

//! hiCredit, octets: what a queue gains while one largest frame of another queue passes
function automatic int calc_hi_credit(
  input int idle_slope,
  input int port_rate
);
  longint tmp;
  tmp = (longint'(MAX_FRAME_SIZE) * longint'(idle_slope)) / longint'(port_rate);
  return int'(tmp);
endfunction

//! loCredit, octets, negative: what a queue loses by one largest frame of its own
function automatic int calc_lo_credit(
  input int idle_slope,
  input int port_rate
);
  longint tmp;
  tmp = (longint'(MAX_FRAME_SIZE) * (longint'(idle_slope) - longint'(port_rate))) / longint'(port_rate);
  return int'(tmp);
endfunction

//! the credits for IDLE_SLOPE_1G
parameter int HI_CREDIT [0:NUMBER_OF_QUEUES-1] = '{
  calc_hi_credit(IDLE_SLOPE_1G[0], 1_000_000_000),
  calc_hi_credit(IDLE_SLOPE_1G[1], 1_000_000_000),
  calc_hi_credit(IDLE_SLOPE_1G[2], 1_000_000_000),
  calc_hi_credit(IDLE_SLOPE_1G[3], 1_000_000_000),
  calc_hi_credit(IDLE_SLOPE_1G[4], 1_000_000_000)
};

parameter int LO_CREDIT [0:NUMBER_OF_QUEUES-1] = '{
  calc_lo_credit(IDLE_SLOPE_1G[0], 1_000_000_000),
  calc_lo_credit(IDLE_SLOPE_1G[1], 1_000_000_000),
  calc_lo_credit(IDLE_SLOPE_1G[2], 1_000_000_000),
  calc_lo_credit(IDLE_SLOPE_1G[3], 1_000_000_000),
  calc_lo_credit(IDLE_SLOPE_1G[4], 1_000_000_000)
};

// ---- the shapers ----
//! clock of traffic_shaping_core, Hz, which hands it to its shapers. Another clock needs another value here
parameter int CLK_FREQ_HZ = 100_000_000;

//! bits of the credit after the binary point
parameter int FP_DECIMAL_POINT = 16;

// ---- PTP ----
parameter int TIMESTAMP_BIT_WIDTH          = 64;

//! the fields of the PTP header, in the order of the wire
parameter int PTP_MSG_TYPE_WIDTH           = 1;
parameter int PTP_VERSION_WIDTH            = 1;
parameter int PTP_MSG_LENGTH_WIDTH         = 2;
parameter int PTP_DOMAIN_NUM_WIDTH         = 1;
parameter int PTP_RESERVED1_WIDTH          = 1;
parameter int PTP_FLAGS_WIDTH              = 2;
parameter int PTP_CORRECTION_FIELD_WIDTH   = 8;
parameter int PTP_RESERVED2_WIDTH          = 4;
parameter int PTP_CLK_IDENTITY_WIDTH       = 8;
parameter int PTP_SOURCE_PORT_ID_WIDTH     = 2;
parameter int PTP_SEQ_ID_WIDTH             = 2;
parameter int PTP_CONTROL_FIELD_WIDTH      = 1;
parameter int PTP_LOG_MSG_INTERVAL_WIDTH   = 1;

//! octets before sequenceId in the PTP message
parameter int PTP_SEQ_ID_OFFSET_IN_PTP =
  PTP_MSG_TYPE_WIDTH +
  PTP_VERSION_WIDTH +
  PTP_MSG_LENGTH_WIDTH +
  PTP_DOMAIN_NUM_WIDTH +
  PTP_RESERVED1_WIDTH +
  PTP_FLAGS_WIDTH +
  PTP_CORRECTION_FIELD_WIDTH +
  PTP_RESERVED2_WIDTH +
  PTP_CLK_IDENTITY_WIDTH +
  PTP_SOURCE_PORT_ID_WIDTH;

//! a header without a tag, and the octets before its EtherType
parameter int ETH_HEADER_NO_VLAN_WIDTH = (MAC_ADDR_WIDTH * 2) + ETH_TYPE_WIDTH;
parameter int ETH_HEADER_NO_VLAN_OFFSET = (MAC_ADDR_WIDTH * 2);

//! octets before sequenceId in a frame without a tag
parameter int PTP_SEQ_ID_OFFSET = ETH_HEADER_NO_VLAN_WIDTH + PTP_SEQ_ID_OFFSET_IN_PTP;

parameter int PTP_SEQ_ID_BIT_WIDTH = PTP_SEQ_ID_WIDTH * BYTE_TO_BIT;

endpackage

`endif // ETHERNET_PACKET_PKG_SV
