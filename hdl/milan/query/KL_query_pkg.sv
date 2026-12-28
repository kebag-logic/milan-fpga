`default_nettype none
// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_query_pkg: the fixed layouts milan_datapath's query faces share.
//
// The descriptor types of IEEE 1722.1-2021 Table 7-4 that the GET_COUNTERS
// face (KL_counter_query) answers for and the change arbiter
// (KL_ctr_change_arb, through the datapath's parameters) offers. The stream
// face (KL_stream_query) answers for the first and the last. They moved
// here from milan_datapath unchanged. A layout that one module alone uses
// stays in that module. The page is doc/KL_counter_query.md.
package KL_query_pkg;
  localparam logic [15:0] DESC_STREAM_INPUT_C = 16'h0005;  //! Table 7-4
  localparam logic [15:0] DESC_AVB_INTERFACE_C = 16'h0009;  //! Table 7-4
  localparam logic [15:0] DESC_CLOCK_DOMAIN_C  = 16'h0024;  //! Table 7-4
  localparam logic [15:0] DESC_STREAM_OUTPUT_C = 16'h0006; //! Table 7-4
endpackage : KL_query_pkg
`default_nettype wire
