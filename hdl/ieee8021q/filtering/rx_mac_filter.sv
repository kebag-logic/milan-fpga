/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
/*
 * rx_mac_filter: passes or drops each received frame by its destination address (REQ-MAC-02).
 *
 * The address stands in the first beat, so the decision falls there and no frame is stored. The first rule that fits
 * decides:
 *   1. The first beat is also the last: drop. No Ethernet frame is that short.
 *   2. promisc_i: pass, even against an entry that drops.
 *   3. The address matches an entry of the table (tcam): pass, or drop if bit 0 of the entry's action is 1.
 *   4. addr_filter_en_i: pass the station's own address, broadcast, and the group addresses that software chose;
 *      drop every other.
 *   5. Without addr_filter_en_i: pass if default_pass_i is 1.
 *
 * A dropped frame is taken from the MAC at full speed and never shows at the output.
 *
 * Known fault: while the first beat waits for m_tready, a write to the table or to the configuration still changes the
 * decision. m_tvalid can then fall without a transfer, which AXI4-Stream forbids. The bench rx_filter holds this
 * behaviour fixed until it is changed.
 */

`default_nettype none

module rx_mac_filter #(
    parameter int TDATA_WIDTH  = 64,    //! bits in a beat, at least the 48 of an address
    parameter int NUM_ENTRIES  = 16,    //! entries of the table
    parameter int ACTION_WIDTH = 8,     //! bits of an entry's action
    parameter int IDX_WIDTH    = (NUM_ENTRIES <= 1) ? 1 : $clog2(NUM_ENTRIES)
)(
    input  wire                     clk_i,  //! clock of all ports
    input  wire                     rst_n,  //! synchronous reset, active low

    // ---- address filter (registers TCAM_CTRL, MAC_CTRL, MAC_ADDR_*, MC_HASH_*) ----
    input  wire                     addr_filter_en_i, //! 1: rule 4 applies
    input  wire                     promisc_i,        //! pass every frame
    input  wire                     allmulti_i,       //! pass every group address
    input  wire [47:0]              station_mac_i,    //! own address, first octet at the top
    input  wire [63:0]              mc_hash_i,        //! group addresses that pass, one bit for each value of mc_index

    input  wire                     default_pass_i,   //! 1: pass a frame under rule 5

    // ---- write port of the table ----
    //! The entry is written on the edge with tcam_wr_en_i = 1. It counts from the next frame on, and for a first beat
    //! that still waits.
    input  wire                     tcam_wr_en_i,
    input  wire [IDX_WIDTH-1:0]     tcam_wr_index_i,
    input  wire                     tcam_wr_valid_i,
    input  wire [47:0]              tcam_wr_key_i,
    input  wire [47:0]              tcam_wr_mask_i,
    input  wire [ACTION_WIDTH-1:0]  tcam_wr_action_i,

    //! frames from the MAC (AXI4-Stream), first octet in the lowest byte
    input  wire [TDATA_WIDTH-1:0]   s_tdata,
    input  wire [TDATA_WIDTH/8-1:0] s_tkeep,
    input  wire                     s_tvalid,
    input  wire                     s_tlast,
    input  wire                     s_tuser,          //! with the last beat: the frame is bad (wrong FCS or too short)
    output wire                     s_tready,

    //! frames that passed, beat for beat as they came
    output wire [TDATA_WIDTH-1:0]   m_tdata,
    output wire [TDATA_WIDTH/8-1:0] m_tkeep,
    output wire                     m_tvalid,
    output wire                     m_tlast,
    output wire                     m_tuser,
    input  wire                     m_tready,

    // ---- the frame that passes through now, from its first beat to its last; to observe, too late to stop it ----
    output wire [ACTION_WIDTH-1:0]  frame_action_o, //! action of the entry it matched; bits 7:1 are to steer the frame
    output wire                     frame_match_o,  //! it matched an entry
    output wire                     frame_dropped_o //! it is dropped
);

  // Each message is one string: $error takes what follows as values, so a wrapped message would print numbers.
  if (TDATA_WIDTH < 48) begin : gen_guard_dmac_in_beat0
    $error("rx_mac_filter: TDATA_WIDTH=%0d cannot carry the 48-bit destination address in one beat, and the first-beat compare this module is built on would read past the end of s_tdata and filter on undefined bits. The 802.3 destination address is 6 bytes (IEEE 802.3 3.2.3), so the RX datapath must be at least 48 bits wide.",
           TDATA_WIDTH);
  end
  else if ((TDATA_WIDTH % 8) != 0) begin : gen_guard_byte_lanes
    $error("rx_mac_filter: TDATA_WIDTH=%0d is not a whole number of bytes, so s_tkeep (TDATA_WIDTH/8) cannot describe the beat it qualifies and the final beat's byte count would be unrepresentable.",
           TDATA_WIDTH);
  end
  else if (NUM_ENTRIES < 1) begin : gen_guard_tcam_entries
    $error("rx_mac_filter: NUM_ENTRIES=%0d leaves the TCAM with no entry to program, so every frame takes the default_pass_i path and the stream-drop shield cannot exist. Prune the filter at its instantiation instead of sizing it to zero.",
           NUM_ENTRIES);
  end
  else if (ACTION_WIDTH < 1) begin : gen_guard_action_width
    $error("rx_mac_filter: ACTION_WIDTH=%0d cannot carry a match action, so frame_action_o would be empty and every hit would be indistinguishable from every other hit.",
           ACTION_WIDTH);
  end

  //! destination address, first octet at the top
  wire [47:0] dmac = { s_tdata[7:0],   s_tdata[15:8],  s_tdata[23:16],
                       s_tdata[31:24], s_tdata[39:32], s_tdata[47:40] };

  //! group address: the lowest bit of the first octet
  wire dmac_group = dmac[40];
  wire dmac_bcast = &dmac;
  //! bit of mc_hash_i for a group address: its eight parts of six bits, XORed. The firmware that fills MC_HASH must
  //! use the same function
  wire [5:0] mc_index = dmac[47:42] ^ dmac[41:36] ^ dmac[35:30] ^ dmac[29:24]
                      ^ dmac[23:18] ^ dmac[17:12] ^ dmac[11:6]  ^ dmac[5:0];
  wire mc_hit = mc_hash_i[mc_index];
  wire addr_pass = dmac_bcast ? 1'b1
                 : dmac_group ? (allmulti_i | mc_hit)
                              : (dmac == station_mac_i);
  wire miss_pass = addr_filter_en_i ? addr_pass : default_pass_i;

  wire                    tcam_match;
  wire [ACTION_WIDTH-1:0] tcam_action;

  tcam #(
    .KEY_WIDTH(48), .NUM_ENTRIES(NUM_ENTRIES), .ACTION_WIDTH(ACTION_WIDTH)
  ) mac_cam (
    .clk_i(clk_i),
    .rst_n(rst_n),
    .wr_en_i(tcam_wr_en_i),
    .wr_index_i(tcam_wr_index_i),
    .wr_valid_i(tcam_wr_valid_i),
    .wr_key_i(tcam_wr_key_i),
    .wr_mask_i(tcam_wr_mask_i),
    .wr_action_i(tcam_wr_action_i),
    .lookup_key_i(dmac),
    .match_o(tcam_match),
    // only the action of the entry matters here, not which entry it was
    .match_index_o(),
    .match_vec_o(),
    .match_action_o(tcam_action)
  );

  // ---- decision for the frame, taken on the first beat and kept to the last ----------------------------------------
  logic                    in_frame;
  logic                    pass_r;
  logic [ACTION_WIDTH-1:0] action_r;
  logic                    match_r;

  wire sof       = s_tvalid && !in_frame;
  wire runt_sof  = sof && s_tlast;
  wire pass_sof  = runt_sof  ? 1'b0
                 : promisc_i ? 1'b1
                 : tcam_match ? ~tcam_action[0] : miss_pass;
  wire pass_now  = sof ? pass_sof : pass_r;

  assign m_tvalid = s_tvalid & pass_now;
  assign m_tdata  = s_tdata;
  assign m_tkeep  = s_tkeep;
  assign m_tlast  = s_tlast;
  assign m_tuser  = s_tuser;
  assign s_tready = pass_now ? m_tready : 1'b1;

  wire beat_acc = s_tvalid & s_tready;

  always_ff @(posedge clk_i) begin : frame_fsm
    if (!rst_n) begin
      in_frame <= 1'b0; pass_r <= 1'b0; action_r <= '0; match_r <= 1'b0;
    end else if (beat_acc) begin
      if (sof) begin
        pass_r   <= pass_sof;
        action_r <= tcam_action;
        match_r  <= tcam_match;
      end
      in_frame <= ~s_tlast;
    end
  end

  assign frame_action_o  = sof ? tcam_action : action_r;
  assign frame_match_o   = sof ? tcam_match  : match_r;
  assign frame_dropped_o = ~pass_now;

endmodule

`default_nettype wire
