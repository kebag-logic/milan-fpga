/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * traffic_class_map: chooses the egress queue of a frame. Combinational.
 *
 * The first rule that fits decides:
 *   1. gPTP     EtherType 0x88F7, with or without a tag; with dmac_check_i also the address 01-80-C2-00-00-0E, which a
 *               forged frame may lack.
 *   2. control  An untagged frame to a reserved group address of CTRL_DMAC_TBL, or an untagged AVTP frame to a single
 *               station, which is AECP. ctrl_class_en_i = 0 switches this rule off.
 *   3. tables   With use_pcp_i, as IEEE 802.1Q has it: the priority, or default_pcp_i without a tag, goes through the
 *               regeneration table to a traffic class and from there to a queue.
 *   4. EtherType  Without use_pcp_i: tagged AVTP is class A, untagged AVTP is control, the rest is best effort.
 *
 * Why rule 2: control frames have no tag and so no priority, and the tables would treat them all as default_pcp_i.
 * A tagged AVTP frame is a stream. It must not meet rule 2, or it would leave its shaped queue.
 * Rule 1 comes first because gPTP and MSRP share one address.
 *
 * gPTP stands below the two shaped queues on purpose: credit-based shaping expects them on top. A frame that waits
 * loses nothing, as its time is taken when it leaves. docs/reference/EGRESS_QUEUE_MAP.md has the queues.
 * The product does not build this module today; its senders are arbitrated in milan_datapath.
 */

`include "ethernet_packet_pkg.sv"
import ethernet_packet_pkg::*;

`default_nettype none

module traffic_class_map #(
  parameter int NUMBER_OF_QUEUES = 5,
  parameter int TDEST_WIDTH = $clog2(NUMBER_OF_QUEUES)   //! bits of a queue number
)(
  //! configuration
  input  wire        use_pcp_i,        //! 1: tables; 0: EtherType
  input  wire [2:0]  default_pcp_i,    //! priority of a frame without a tag
  input  wire [23:0] pcp_tc_map_i,     //! priority to traffic class, 8 entries of 3 bits
  input  wire [23:0] prio_regen_i,     //! priority to regenerated priority, 8 entries of 3 bits
  input  wire [31:0] tc_queue_map_i,   //! traffic class to queue, 8 entries of TDEST_WIDTH bits

  input  wire        dmac_check_i,     //! 1: gPTP needs its reserved address too
  input  wire        ctrl_class_en_i,  //! 1: control frames have their own queue

  //! the frame
  input  wire        vlan_valid_i,     //! it has a C-tag
  input  wire [2:0]  pcp_i,            //! priority in the tag
  input  wire        dei_i,            //! drop eligible, from the tag (802.1Q 6.9.1, 6.9.3); it does not choose a queue
  input  wire [MAC_ADDR_BIT_WIDTH-1:0] dmac_i, //! destination address, first octet at the top
  input  wire [15:0] eth_type_i,       //! EtherType behind the tag

  output logic [TDEST_WIDTH-1:0] tdest_o  //! number of the queue
);

  logic [2:0] eff_pcp;
  logic [2:0] regen_prio;
  logic [2:0] traffic_class;
  logic [TDEST_WIDTH-1:0] queue_sel_raw;
  logic [TDEST_WIDTH-1:0] queue_sel;

  network_priority_t legacy_priority;

  wire _unused_dei = dei_i;

  // ---- reserved addresses of control protocols ---------------------------------------------------------------------
  // For a new protocol, add its address and raise CTRL_DMAC_N. Do not ask for an EtherType as well: some protocols,
  // RSTP for one, have none.
  localparam int CTRL_DMAC_N = 4;
  localparam int CTRL_ROW_NEAREST_BRIDGE = 0;
  localparam logic [MAC_ADDR_BIT_WIDTH-1:0] CTRL_DMAC_TBL [CTRL_DMAC_N] = '{
    MAC_DST_NEAREST_BRIDGE,  //!< 01-80-C2-00-00-0E  gPTP (q2) *and* MSRP (q1)
    MAC_DST_MVRP,            //!< 01-80-C2-00-00-21  MVRP
    MAC_DST_ATDECC,          //!< 91-E0-F0-01-00-00  1722.1 ADP / ACMP
    MAC_DST_MAAP             //!< 91-E0-F0-00-FF-00  1722 MAAP
  };

  wire [CTRL_DMAC_N-1:0] dmac_hit;
  for (genvar g = 0; g < CTRL_DMAC_N; g++) begin : g_ctrl_dmac
    assign dmac_hit[g] = (dmac_i == CTRL_DMAC_TBL[g]);
  end

  wire dmac_ctrl = |dmac_hit;
  //! group address, not a single station's
  wire dmac_group = dmac_i[MAC_IG_BIT];
  wire untagged = !vlan_valid_i;

  wire gptp_frame = (eth_type_i == ETH_TYPE_PTP) &&
                    (!dmac_check_i || dmac_hit[CTRL_ROW_NEAREST_BRIDGE]);

  wire ctrl_reserved = dmac_ctrl;

  // AECP has no group address: its frames go to the other station. So this is the one control rule that rests on the
  // EtherType. A forged frame gains little, the control queue stands below gPTP and the streams.
  wire ctrl_unicast = !dmac_group && (eth_type_i == ETH_TYPE_AVTP);

  wire control_frame = ctrl_class_en_i && untagged && (ctrl_reserved || ctrl_unicast);

  always_comb begin : classify
    eff_pcp       = vlan_valid_i ? pcp_i : default_pcp_i;
    regen_prio    = prio_regen_i[eff_pcp*3 +: 3];
    traffic_class = pcp_tc_map_i[regen_prio*3 +: 3];
    queue_sel_raw = tc_queue_map_i[traffic_class*TDEST_WIDTH +: TDEST_WIDTH];

    // A queue that does not exist becomes best effort: axis_demux would drop the frame without a trace.
    queue_sel     = (32'(queue_sel_raw) >= NUMBER_OF_QUEUES)
                    ? TDEST_WIDTH'(BEST_EFFORT) : queue_sel_raw;

    unique case (1'b1)
      gptp_frame:
        legacy_priority = GPTP_CLASS;
      (vlan_valid_i && (eth_type_i == ETH_TYPE_AVTP)):
        legacy_priority = SRA_CLASS;
      ((eth_type_i == ETH_TYPE_AVTP) && !vlan_valid_i):
        legacy_priority = CONTROL_CLASS;
      default:
        legacy_priority = BEST_EFFORT;
    endcase

    if (gptp_frame)
      tdest_o = TDEST_WIDTH'(GPTP_CLASS);
    else if (control_frame)
      tdest_o = TDEST_WIDTH'(CONTROL_CLASS);
    else if (use_pcp_i)
      tdest_o = queue_sel;
    else
      tdest_o = legacy_priority[TDEST_WIDTH-1:0];
  end

endmodule

`default_nettype wire
