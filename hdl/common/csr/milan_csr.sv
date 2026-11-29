/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
------------------------------------------------------------------------------
  File        : milan_csr.sv
  Author      : Kebag Logic

  Date        : 2026-07-01
  Description : AXI4-Lite control/status-register (CSR) block for the Milan TSN
                network interface. This is the memory-mapped control plane
                (REQUIREMENTS.md REQ-CSR-*) that bare-metal firmware uses; it
                turns the previously compile-time-only TSN knobs (MAC config,
                PTP clock control, the fabric media and protocol faces) into
                runtime-writable registers, and exposes MAC statistics, link
                status and interrupts back to software.

                THE 802.1Q CLASSIFIER / 802.1Qav CBS FACES ARE WRITE-ONLY
                SCRATCH SINCE VERSION 0x0002_0056. traffic_controller_802_1q
                and the ptp_ts_top record stampers are no longer instantiated
                by milan_datapath (their only input was the retired host
                plane's TX), so CLS_* (0x300) and the CBS window (0x400)
                still store and read back what software writes but reach
                no logic. PTP_INGRESS/EGRESS_LAT (0x540/0x544) are readable,
                inert scratch: plain RW with no timestamp-correction consumer
                at VERSION 0x0002_0057. CAP.CBS and
                IRQ_STATUS[0] tx_ts_ready are structural zero. The output
                ports that carried them are deleted, not tied.

                THE LEGACY 1722.1 / SRP GROUPS ARE INERT SINCE 2026-08-13.
                The RTL that consumed them - this repository's own ADP
                advertiser, AECP/AEM engine, ACMP talker and listener, and
                lwSRP applicant - is DELETED; the protocol-processor submodule
                is the control plane, reached through the 0x920 window. THE
                REGISTERS STAY, because the register map is an ABI and every
                board script writes it, but what they do changed and the
                change is not uniform. Three kinds, all recorded per word in
                docs/reference/REGISTER_MAP.md:

                  * STRUCTURAL ZERO - the status word's source is gone, so it
                    reads 0 and a reader must not mistake that for "idle":
                    the A_ADP_DIAG counters and advertiser state, every AECP
                    status word (lock, config, cmd/resp counts, BDBG 0x768,
                    AEMP 0x7C8 status), the ACMP listener's state-machine
                    fields and ACMPL_DBG, the ACMP cmd/resp counts, the lwSRP
                    MRPDU counters, the journal status/sequence (0x7B8), and
                    both 0x800-window context-table ports.
                  * ACCEPTED AND DISCARDED - the write lands nowhere and
                    nothing observable changes: the AEM patch port, AS_PATH
                    staging, the 0x7A0 bind-restore master, the journal
                    ingest, the lwSRP row-provisioning words, and the five
                    ADPDU fields the processor holds as internal constants
                    (entity_capabilities, valid_time, association_id,
                    controller_capabilities, interface_index).
                  * STILL LIVE, REPOINTED - available_index, ACMP talker
                    active and the listener BOUND record, the SRP Domain
                    pair, granted slope and over-limit bit: all republished
                    from the processor's class-D face.

                The full register map / ABI is documented in
                docs/reference/REGISTER_MAP.md and mirrored by the self-checking harness
                in tb/verilator/csr. Register groups:

                  0x000  ID / VERSION / CAPABILITIES / IRQ
                  0x100  MAC control + status
                  0x200  Statistics (RMON) snapshot window
                  0x300  802.1Q classifier (PCP->TC map; write-only scratch)
                  0x400  802.1Qav CBS, per queue (stride 0x20; write-only scratch)
                  0x500  PTP hardware clock (adjfine/adjtime/settime/gettime)

                Design notes:
                  * AXI4-Lite slave uses the combinational-ready, single-
                    outstanding pattern: a transfer commits on the same rising
                    edge that *READY is asserted, so a master that drops *VALID
                    right after the handshake still commits (no lost writes).
                  * Configuration values leave on flat o_* output ports for the
                    rest of milan_datapath to consume. Status (link, RMON counters,
                    PTP TOD) and event pulses arrive on i_* input ports.
                  * Command strobes (PTP settime/adjtime/snapshot, stats
                    snapshot/reset) are emitted as single-cycle o_*_cmd_* /
                    o_stats_* pulses. Fields consumed in the gtx_clk (PTP/TX)
                    domain must be CDC-synchronised at the consumer using these
                    apply strobes (REQ-CSR-03); this block is purely in the
                    aclk (AXI) domain.
                  * s_axi_wstrb is intentionally ignored: the ABI mandates full
                    32-bit register writes.

  Company     : Kebag Logic
  Project     : Milan FPGA Platform
------------------------------------------------------------------------------
*/

`default_nettype none

module milan_csr #(
  parameter int NUM_QUEUES  = 5,             //! Number of HW traffic-class queues (reported in CAP.num_queues); q4 = highest priority
  parameter int ADDR_WIDTH  = 16,            //! Byte-address width of the AXI-Lite window (16 => 64 KB)
  parameter int N_LISTENERS_P = 1,           //! listener stream contexts addressable by the 0x800 window (A_STRM_SEL dir=0); idx >= N reads 0 / writes ignored
  parameter int N_TALKERS_P   = 1,           //! talker stream contexts (A_STRM_SEL dir=1)
  parameter int unsigned SRP_LSN0_ROW_P = 0, //! dedicated listener-0 lwSRP ctx row (0 = feature absent: the legacy row-0 alias is all sink 0 has)
  //! chmap map-RAM READBACK capability, declared by the INSTANTIATOR because
  //! only the integration knows whether the RAM's read port is actually
  //! wired: [0] = render (RMAP, KL_chan_map_render) readback connected,
  //! [1] = capture (CMAP, KL_chan_map_capture) readback connected AND
  //! carrying the {loop_fed, loop_mapped} loopback mask. DEFAULT 0 = ABSENT,
  //! which is the honest default: an instantiation that does not connect
  //! o_chmap_rd_*/i_chmap_rd_* must not be able to report a map word. The
  //! value is published in CHMAP_SNAP[9:8] so software reads UNSUPPORTED
  //! instead of a structural zero (methodology R5; the STATS_CAP 0x204 rule).
  parameter int unsigned CHMAP_RDBK_P = 0,
  //! PHC clock frequency of the domain ptp_ts_top's counter ticks in.
  //! Sets the PTP_INCR RESET value = the true clock period in Q8.24 ns
  //! (derive, never mirror: the historic hardcoded 8.0 ns was the
  //! RGMII-era 125 MHz assumption and made every other domain's free-run
  //! PHC scale-wrong until software wrote PTP_INCR - the t532 wire-scale
  //! audit's in-tree find). The default keeps the standalone contract
  //! (125 MHz -> 0x08000000); milan_datapath overrides with its own
  //! MILAN_CLK_FREQ_HZ so the two can never disagree.
  parameter int unsigned MILAN_CLK_FREQ_HZ_P = 125_000_000,
  //! When set, the gPTP publication bank owns the legacy GM/parent/pdelay
  //! read addresses. Each 64-bit identity is snapshotted across a two-half
  //! read in either order. Default 0 retains the addresses as an ownerless,
  //! write-inert ABI; milan_datapath passes its product option.
  parameter bit GPTP_PLANE_EN_P = 1'b0,
  //! Declared by the INSTANTIATOR, like CHMAP_RDBK_P: 1 only when the PHC
  //! really elaborated the PPS comparator. It is published RO in
  //! PTP_PPS_CTRL[16] so software reads UNSUPPORTED instead of a structural
  //! zero, and so "not built" can never be mistaken for "built and idle".
  parameter bit PPS_P = 1'b0,
  //! PPS pulse width in PHC clock CYCLES (not seconds), published RO in
  //! PTP_PPS_WIDTH. The reader converts with the PHC frequency it already
  //! knows from PTP_INCR; nothing here mirrors a per-board constant.
  parameter int unsigned PPS_WIDTH_CYC_P = 125_000,
  //! A SECOND PTP BLOCK (0x560..0x594), interface 1's PHC, at the shapes that ship
  //! two AVB interfaces (#962; docs/design/SECOND_MAC.md, design (a)): one PHC an
  //! interface (Milan v1.2 8.3.4). The same words as the first block at 0x60 past
  //! it. 0 (every one-interface build) elaborates none of it: the addresses read 0
  //! and writes are inert, as before.
  parameter bit PTP1_P = 1'b0,
  //! Value returned by the read-only 32-bit VERSION register. [31:16] is the major
  //! redesign number; [15:0] is the flat, continuously increasing compliance
  //! revision. The ENTITY firmware_version renders this as major.minor.rev.
  //! 0x005C corrects what three RO status fields MEAN (#471, #472).
  //! LWSRP_STATUS 0x694 [3:0] describes ONE subject again - the Listener
  //! attribute registered on talker source 0 - so [1:0] is its four-packed
  //! value, [2] "registered" counts Asking Failed IN, and [3] "ready" is the
  //! Ready/Ready Failed pair; the substituted plane had [2] reading bit 1 of
  //! that value and [1:0]/[3] describing sink 0's own declaration instead.
  //! ACMPL_STATE 0x6A4 [6] "TalkerAdvertise registered" compares sink 0's
  //! registered Talker code against ADVERTISE, where it had taken bit 1, the
  //! FAILED bit. No CSR address, width or access moves: 0x005B's
  //! SET_SAMPLING_RATE list check is unchanged and this is a value change in
  //! four bits of two existing read-only words. The register occupies four
  //! bytes and no CSR addresses move.
  //!
  //! 0x005E (issue #358) ADDS ONE ADDRESS: `A_GPTP_LAT` at 0x7F0, RO live,
  //! writes inert, option OFF zero - the timestamp latency corrections the
  //! fabric gPTP plane is applying, {ingress_ns[31:16], egress_ns[15:0]}.
  //! Nothing else moves, and the ONLY live consumer of a latency correction
  //! remains the plane: 0x540 and 0x544 stay inert scratch. 0x005D was never
  //! released: a parallel lane held it and landed as 0x005F.
  //!
  //! 0x005F lands the saved-state SNAPSHOT OWNERSHIP contract (#484,
  //! docs/design/SAVED_STATE_SNAPSHOT_OWNERSHIP.md). PP_STAT 0x924 gains
  //! [11] nvm_pend: accepted work that no verified slot holds and nvm_dirty
  //! does not report - a change the producer still holds, or a record whose
  //! logical write has not completed - so the durable reading of the
  //! saved-state page's 9.3 becomes (backed 1, dirty 0, stale 0) AND pend 0.
  //! PP_STAT[11] read 0 before and was reserved. The backend's own status
  //! word behind PP_NVM_STAT 0x93C gains a constant contract tag 0xC3 in
  //! [31:24] and the capture face the contract defines - [23] unres, [22]
  //! nvm_pend, [21] arm refused, [20] ack refused, [19] attested, [18] valid,
  //! [17] hold, [16] open, [11] reload refused, [3] load pending, [2] load
  //! accepted - and PP_NVM_SEL 0x934 gains word 5, the capture identity, and
  //! words 8 to 15, the per-record ownership vector; [8] nvm_dirty there now
  //! means the COMMITTABLE image work that drives a commit. The strobe word
  //! gains [3] ARM, [4] ATTEST, [5] RELEASE and [6] RELOAD, and [1]'s
  //! acknowledgement must quote the capture identity in [31:16]. 0x005C's
  //! SRP status words are unchanged. No CSR ADDRESS, width or access moves:
  //! this is one new PP_STAT bit and new meaning inside the backend's
  //! existing indexed window. The register occupies four bytes.
  //!
  //! Historical 0x0060 behavior before #502's live-write correction:
  //! 0x0060 WIDENS what PP_STAT 0x924 [11] nvm_pend REPORTS (#496, and
  //! protocol-processor issue 90, merged). 0x005F defined the bit but could
  //! only raise it for a dynamic-state field held by the AECP store, because
  //! the pinned processor exported nothing else; two of its terms read a
  //! constant zero. The pinned processor now exports the binding manager's
  //! unflushed sinks and the AECP commit marks, so [11] also reads 1 while a
  //! binding accepted INSIDE the manager's debounce has not yet committed,
  //! and after a committed user name (SET_NAME) change, whose sticky source
  //! the parent still holds until reset (the name stage is not adopted); a
  //! channel-map (ADD/REMOVE_AUDIO_MAPPINGS) change clears when the parent's
  //! map writer has written its record (#637). For a controller host this
  //! makes the saved-state page's 9.3 durable reading - (backed 1, dirty 0,
  //! stale 0) AND pend 0 - honest for those three cases: a host that polled it over
  //! one of them was told durable while the change was not. Nothing here
  //! loosens the bit: 0 still means no accepted work is outstanding.
  //! #502 closes the original marks' program-tail window: accepted name
  //! writes and actual parent phase-5 map writes now raise pending.
  //! Unchanged maps raise nothing; marks still delimit command completion.
  //! No CSR address, width, access or OTHER field moves. PP_NVM_STAT
  //! 0x93C, PP_NVM_SEL 0x934 and 0x005C's SRP status words are unchanged.
  //! The register occupies four bytes.
  parameter logic [31:0] VERSION = 32'h0002_0060,
  //! The major a SPLIT image's VERSION reads (#665): major 0x0003
  //! identifies only images that run the split placement, and an all-fabric
  //! image keeps VERSION above (docs/ARCHITECTURE_HW_SW_SPLIT.md section 7).
  //! The minor stays VERSION[15:0], one flat ordinal across majors, so no
  //! minor is stated twice. Like VERSION, it is read only by csr_default, so
  //! it reaches the fabric as the defaults ROM's word for 0x004 alone.
  parameter logic [15:0] VERSION_SPLIT_MAJOR = 16'h0003,
  //! The datapath's control placement (milan_datapath CTRL_SPLIT_P, #665):
  //! 1 in a split image, where VERSION reads {VERSION_SPLIT_MAJOR,
  //! VERSION[15:0]}. Nothing else in this block reads it.
  parameter int unsigned CTRL_SPLIT_P = 0

)(
  input  wire                    aclk,           //! AXI-Lite clock (aclk / axis_clk domain)
  input  wire                    aresetn,        //! AXI-Lite active-low synchronous reset

  // ---- AXI4-Lite slave ----
  input  wire [ADDR_WIDTH-1:0]   s_axi_awaddr,   //! Write address (byte offset into the register window)
  input  wire                    s_axi_awvalid,  //! Write address valid
  output wire                    s_axi_awready,  //! Write address ready (combinational)
  input  wire [31:0]             s_axi_wdata,    //! Write data
  input  wire [3:0]              s_axi_wstrb,    //! Write byte strobes (ignored; full 32-bit writes only)
  input  wire                    s_axi_wvalid,   //! Write data valid
  output wire                    s_axi_wready,   //! Write data ready (combinational)
  output wire [1:0]              s_axi_bresp,    //! Write response (always OKAY)
  output wire                    s_axi_bvalid,   //! Write response valid
  input  wire                    s_axi_bready,   //! Write response ready
  input  wire [ADDR_WIDTH-1:0]   s_axi_araddr,   //! Read address (byte offset into the register window)
  input  wire                    s_axi_arvalid,  //! Read address valid
  output wire                    s_axi_arready,  //! Read address ready (combinational)
  output wire [31:0]             s_axi_rdata,    //! Read data
  output wire [1:0]              s_axi_rresp,    //! Read response (always OKAY)
  output wire                    s_axi_rvalid,   //! Read data valid
  input  wire                    s_axi_rready,   //! Read data ready

  // ---- MAC control / status (REQ-MAC-01..03) ----
  output wire                    o_mac_tx_en,    //! MAC transmit enable (MAC_CTRL[0])
  output wire                    o_mac_rx_en,    //! MAC receive enable (MAC_CTRL[1])
  output wire                    o_mac_promisc,  //! Promiscuous mode: accept all frames (MAC_CTRL[2])
  output wire                    o_mac_allmulti, //! Accept all multicast (MAC_CTRL[3])
  output wire                    o_mac_is_1g,    //! Link-rate select: 1 = 1 Gb/s, 0 = 100 Mb/s (from i_speed unless MAC_CTRL[5])
  output wire [7:0]              o_mac_ifg,      //! Inter-frame gap, bytes (MAC_IFG)
  output wire [47:0]             o_mac_addr,     //! Station MAC address {MAC_ADDR_HI[15:0], MAC_ADDR_LO}
  output wire [63:0]             o_mc_hash,      //! Multicast hash filter {MC_HASH_HI, MC_HASH_LO}
  output wire                    o_phy_reset_n,  //! PHY reset, active-low (PHY_RESET[0])
  input  wire                    i_link_up,      //! Link status from PHY/MAC (MAC_STATUS[0])
  input  wire [1:0]              i_speed,        //! Negotiated speed 0=10,1=100,2=1000 (MAC_STATUS[2:1])
  input  wire                    i_full_duplex,  //! Full-duplex indication (MAC_STATUS[3])

  // ---- Statistics / RMON (REQ-MAC-04) ----
  output wire                    o_stats_snapshot, //! 1-cycle pulse: latch live counters into the read window
  output wire                    o_stats_reset,    //! 1-cycle pulse: clear the external event counters
  input  wire [32*9-1:0]         i_stats,          //! Live RMON counters, packed {STAT8,...,STAT0}, 9x32b
  //! Per-lane CAPABILITY mask for the STAT window, published RO at 0x204
  //! (STATS_CAP). Bit n = 1: lane n at 0x210+4n has a real event source in
  //! this build. Bit n = 0: the lane is STRUCTURALLY silent - its zero is not
  //! a measurement. Without this, "0 errors" and "no counter" are the same
  //! read, which is exactly how the tied-off i_mac_events went unnoticed on
  //! silicon for months (docs/limitations/RECURRING_DEFECT_PATTERNS.md 1).
  input  wire [31:0]             i_stats_cap,

  // ---- 802.1Q classifier (0x300) and 802.1Qav CBS (0x400): NO PORTS.
  //      The words are write-only scratch - stored in the shadow, served
  //      with their documented reset values, consumed by nothing - since the
  //      classifier/queue/shaper chain left milan_datapath. A port carrying a
  //      value no module reads is the dead-face shape this block refuses.

  // ---- PTP hardware clock (REQ-PTP-01, 02) ----
  output wire                    o_ptp_enable,      //! PTP counter enable (PTP_CTRL[0])
  output wire [31:0]             o_ptp_incr,        //! Nominal per-tick increment, ns.frac (PTP_INCR)
  output wire [31:0]             o_ptp_adj,         //! Signed adjfine addend added each tick (PTP_ADJ)
  output wire [63:0]             o_ptp_tod_wr,      //! settime target TOD {PTP_TOD_WR_HI, PTP_TOD_WR_LO}
  output wire [63:0]             o_ptp_offset,      //! adjtime signed delta {PTP_OFFSET_HI, PTP_OFFSET_LO}
  output wire                    o_ptp_cmd_load,    //! settime apply strobe (1-cycle pulse, PTP_CMD[0])
  output wire                    o_ptp_cmd_adjust,  //! adjtime apply strobe (1-cycle pulse, PTP_CMD[1])
  output wire                    o_ptp_cmd_snapshot,//! gettime latch strobe (1-cycle pulse, PTP_CMD[2])
  //! PTP_INGRESS_LAT / PTP_EGRESS_LAT (0x540/0x544) are readable, inert scratch:
  //! plain RW with no timestamp-correction consumer at VERSION 0x0002_0057.
  //! They have no port: the ptp_ts_core record path left with the general-data chain.
  input  wire [63:0]             i_ptp_tod,         //! gettime snapshot value from the PHC (gtx_clk, synchronised)
  input  wire                    i_ptp_tod_valid,   //! 1-cycle pulse: latch i_ptp_tod into PTP_TOD_RD (REQ-PTP-03/CSR-03)
  //! --- PPS alarm (0x548..0x55C, #260). Inert unless the PHC elaborated it ---
  output wire                    o_pps_enable,      //! PTP_PPS_CTRL[0] AND PPS_P: runtime PPS enable
  output wire [63:0]             o_pps_target_ns,      //! PTP_PPS_TGT_{HI,LO}: absolute target to arm, ns
  output wire                    o_pps_arm,         //! PTP_PPS_CTRL[1] W1S: load the target (1 aclk pulse)
  input  wire [63:0]             i_pps_target_rd_ns,   //! Live target published back by the PHC (PTP_PPS_RD_{LO,HI})
  //! --- the second PTP block (0x560..0x594, PTP1_P): interface 1's PHC, the first block's words ---
  output wire                    o_ptp1_enable,      //! PTP1_CTRL[0]
  output wire [31:0]             o_ptp1_incr,        //! PTP1_INCR
  output wire [31:0]             o_ptp1_adj,         //! PTP1_ADJ
  output wire [63:0]             o_ptp1_tod_wr,      //! {PTP1_TOD_WR_HI, PTP1_TOD_WR_LO}
  output wire [63:0]             o_ptp1_offset,      //! {PTP1_OFFSET_HI, PTP1_OFFSET_LO}
  output wire                    o_ptp1_cmd_load,    //! PTP1_CMD[0], 1 aclk pulse
  output wire                    o_ptp1_cmd_adjust,  //! PTP1_CMD[1], 1 aclk pulse
  output wire                    o_ptp1_cmd_snapshot,//! PTP1_CMD[2], 1 aclk pulse
  input  wire [63:0]             i_ptp1_tod,         //! interface 1's gettime snapshot
  input  wire                    i_ptp1_tod_valid,   //! 1-cycle pulse: latch i_ptp1_tod into PTP1_TOD_RD

  // ---- ADP advertiser identity/control (IEEE 1722.1 / Milan v1.2, FR-DISC-*) ----
  output wire                    o_adp_enable,        //! ADP advertising enable (ADP_CTRL[0])
  output wire [4:0]              o_adp_valid_time,    //! ADP valid_time, units of 2 s (ADP_CTRL[12:8])
  output wire [63:0]             o_adp_entity_id,     //! Entity ID (EUI-64) {ADP_EID_HI, ADP_EID_LO}
  output wire [63:0]             o_adp_entity_model_id, //! Entity model ID (EUI-64) {ADP_MID_HI, ADP_MID_LO}
  output wire [31:0]             o_adp_entity_caps,   //! entity_capabilities (ADP_ECAPS)
  output wire [15:0]             o_adp_talker_sources,//! talker_stream_sources (ADP_TALK[15:0], RO = ADP_TALKER_SRC_C, from the config)
  output wire [15:0]             o_adp_talker_caps,   //! talker_capabilities (ADP_TALK[31:16], RO = ADP_TALKER_CAPS_C, from the config)
  output wire [15:0]             o_adp_listener_sinks,//! listener_stream_sinks (ADP_LIST[15:0], RO = ADP_LISTENER_SINK_C, from the config)
  output wire [15:0]             o_adp_listener_caps, //! listener_capabilities (ADP_LIST[31:16], RO = ADP_LISTENER_CAPS_C, from the config)
  output wire [31:0]             o_adp_controller_caps, //! controller_capabilities (ADP_CCAPS)
  input  wire [63:0]             i_gptp_gm_id,        //! fabric publication bank GM (live read when enabled)
  input  wire [63:0]             i_gptp_parent_id,    //! fabric publication bank parent clockIdentity
  input  wire [31:0]             i_gptp_pdelay_ns,    //! fabric publication bank neighbor delay
  input  wire [7*64-1:0]         i_gptp_asp_path,     //! fabric selected pathTrace entries 1..7
  input  wire [3:0]              i_gptp_asp_count,    //! fabric complete length incl entry 0
  input  wire [3:0]              i_gptp_asp_gen,      //! fabric served-tuple generation
  input  wire [15:0]             i_gptp_tap_drop,     //! frames lost at the plane's tap FIFO (free-running, wraps)
  input  wire [15:0]             i_gptp_rx_drop,      //! frames the plane's parser refused (free-running, wraps)
  input  wire [15:0]             i_gptp_ev_drop,      //! events lost at the plane's queue (free-running, wraps)
  //! egress launch records that closed with no timestamp (issue #360): a
  //! frame the plane admitted whose launch was never reconstructed, whether
  //! its entry was cancelled by a barrier, its record aborted by the
  //! observer, or its reconstruction refused because the PHC trajectory
  //! across the interval was outside the model. Free-running, wraps.
  input  wire [15:0]             i_gptp_txts_lost,
  //! THE TIMESTAMP LATENCY CORRECTIONS THE PLANE IS APPLYING (issue #358),
  //! nanoseconds: {ingress[31:16], egress[15:0]}. Elaboration constants the
  //! builder carried from the board configuration, republished so a
  //! controller host and the UART status can read what is actually applied
  //! rather than what a configuration file elsewhere claims. Option OFF
  //! reads zero, as every other plane publication does.
  input  wire [31:0]             i_gptp_lat_ns,
  input  wire [31:0]             i_acmpl_dbg,         //! listener walker forensics (RO 0x6E8)
  input  wire [31:0]             i_avtprx_tsd,        //! last accepted ts_delta (RO 0x6EC)
  input  wire [31:0]             i_i2spb_dbg,         //! DAC serial forensics (RO 0x6F0)
  //! CTLR_DIAG (RO 0x6F4): STRUCTURAL ZERO in milan_datapath (#548).
  //! The deleted local monitor's counters have no replacement CSR source.
  //! The processor owns departing-controller detection (Milan 5.4.5.3),
  //! but exports no probe, reply or eviction count. Zero is no measurement.
  input  wire [31:0]             i_ctlr_diag,
  output wire [7:0]              o_adp_gptp_domain,   //! gptp_domain_number (ADP_DOMAIN[7:0])
  output wire [15:0]             o_adp_current_config,//! current_configuration_index (ADP_IDX0[15:0])
  output wire [15:0]             o_adp_identify_index,//! identify_control_index (ADP_IDX0[31:16])
  output wire [15:0]             o_adp_interface_index, //! interface_index (ADP_IDX1[15:0])
  output wire [63:0]             o_adp_association_id,//! association_id {ADP_ASSOC_HI, ADP_ASSOC_LO}
  output wire                    o_adp_advertise_p,   //! 1-cycle: advertise now + bump available_index (ADP_CMD[0])
  output wire                    o_adp_depart_p,      //! 1-cycle: send ENTITY_DEPARTING (ADP_CMD[1])
  input  wire [7:0]              i_adp_depart_cnt,    //! DIAG: depart events taken (A_ADP_DIAG[7:0])
  input  wire [7:0]              i_adp_rearm_cnt,     //! DIAG: dormancy self-re-arms (A_ADP_DIAG[15:8])
  input  wire [1:0]              i_adp_depart_src,    //! DIAG: last depart cause {shutdown, link_down} (A_ADP_DIAG[17:16])
  input  wire [31:0]             i_adp_available_index, //! current available_index from the advertiser (ADP_STATUS)
  input  wire [7:0]              i_adp_sent_cnt,      //! DIAG2: ADPDUs egressed (A_ADP_DIAG2[7:0])
  input  wire [7:0]              i_adp_disc_rx_cnt,   //! DIAG2: ENTITY_DISCOVERs accepted for us (A_ADP_DIAG2[15:8])
  input  wire                    i_adp_disc_seen_p,   //! DIAG2: 1-cycle, any ENTITY_DISCOVER on the wire -> counted at A_ADP_DIAG2[23:16]
  input  wire [3:0]              i_adp_last_msg,      //! DIAG2: message_type of the last ADPDU sent (A_ADP_DIAG2[27:24])
  input  wire [3:0]              i_adp_state,         //! DIAG2: {send_pending, busy, disc_pend, available} (A_ADP_DIAG2[31:28])
  //! AECP/AEM listener status (KL_aecp_top) — read-only, 0x648/0x64C
  input  wire                    i_aecp_locked,         //! entity is LOCK_ENTITY-locked
  input  wire [15:0]             i_aecp_current_config, //! live current_configuration_index
  input  wire [15:0]             i_aecp_cmd_count,      //! AECP commands accepted
  input  wire [15:0]             i_aecp_resp_count,     //! AECP responses sent
  input  wire [15:0]             i_acmp_cmd_count,      //! ACMP commands accepted (0x650)
  input  wire [15:0]             i_acmp_resp_count,     //! ACMP responses sent (0x650)
  output wire                    o_aaf_enable,          //! AAF talker enable (AAF_CTRL[0])
  output wire                    o_aaf_bypass,          //! AAF gate bypass (AAF_CTRL[1]) — 1 = stream whenever enabled (legacy); 0 = Milan probe-gated
  output wire [47:0]             o_aaf_dest_mac,        //! AAF stream DMAC {DMHI[15:0],DMLO}
  output wire [11:0]             o_aaf_vid,             //! AAF SR VID (AAF_CTRL[27:16])
  output wire                    o_acmp_lobs,           //! listener_observed override (A_ACMP_LOBS[0], the lwSRP socket)
  input  wire                    i_acmp_probe_armed,    //! ACMP probe SM state (A_ACMP_TALKER RO)
  input  wire                    i_acmp_talker_active,
  //! per-stream talker truth vectors (2026-07-26 window honesty: the
  //! talker-dir SNAP STATE bits [3:0] at idx>0 were hardwired 0 while
  //! REGISTER_MAP documented them live - silicon-found). Zero-padded to 8
  //! by the datapath (8'(vec)); bit j = talker stream j.
  input  wire [7:0]              i_tlk_gate_v,          //! composed admission (aaf_stream_en)
  input  wire [7:0]              i_tlk_active_v,        //! ACMP talker_active per stream
  input  wire [7:0]              i_tlk_probe_v,         //! probe window open per stream
  input  wire [7:0]              i_tlk_lobs_v,          //! listener observed per stream
  input  wire                    i_aaf_gate,            //! resolved AAF gate
  input  wire [31:0]             i_aaf_frames,          //! AAF frames sent (RO, 0x660)
  input  wire [31:0]             i_aaf_pairs,           //! AAF I2S pairs captured (RO, 0x664)

  // ---- lwSRP engine (0x680 group, docs/LWSRP_FPGA_ARCHITECTURE.md) ----
  output wire                    o_lwsrp_enable,        //! LWSRP_CTRL[0] live admission enable
  output wire                    o_lwsrp_talker_en,     //! LWSRP_CTRL[1] live talker admission arm
  //! LWSRP_CTRL[4:2] (the class-A queue index) has no port: it selected the
  //! CBS slope MUX target, and there is no shaper to select a queue of
  output wire                    o_lwsrp_decl_bypass,   //! LWSRP_CTRL[5] declare-always bypass (reset 0: Milan 4.3.3.1 gates the TalkerAdvertise)
  output wire [11:0]             o_lwsrp_vid,           //! LWSRP_VID[11:0] SR VID
  output wire [47:0]             o_lwsrp_dest_mac,      //! stream DMAC {DMHI[15:0], DMLO}
  output wire [15:0]             o_lwsrp_max_frame,     //! LWSRP_TSPEC[15:0] MaxFrameSize
  output wire [15:0]             o_lwsrp_interval,      //! LWSRP_TSPEC[31:16] MaxIntervalFrames
  output wire [31:0]             o_lwsrp_latency,       //! LWSRP_LATENCY AccumulatedLatency (ns)
  input  wire [31:0]             i_lwsrp_dom,           //! LWSRP_DOM 0x788: {7'0, adopt_valid, op_prio[7:0], 4'0, op_vid[11:0]} (Milan 4.2.7.2.1)
  input  wire [31:0]             i_lwsrp_status,        //! packed engine status (RO 0x694)
  input  wire [31:0]             i_lwsrp_slope,         //! granted idleSlope bps (RO 0x698)
  input  wire [31:0]             i_lwsrp_cnt,           //! {rx_pdus[31:16], tx_pdus[15:0]} (RO 0x69C)

  // ---- ACMP listener SM (0x6A4 group, Milan v1.2 §5.5 listener) ----
  input  wire [31:0]             i_acmpl_state,         //! packed SM status (RO 0x6A4)
  input  wire [31:0]             i_acmpl_talker_lo,     //! bound talker EID (RO 0x6A8)
  input  wire [31:0]             i_acmpl_talker_hi,     //! (RO 0x6AC)
  input  wire [31:0]             i_acmpl_cnt,           //! {probes[31:16], cmds[15:0]} (RO 0x6B0)
  input  wire [31:0]             i_acmpl_tuid,          //! {fail_code[23:16], tuid[15:0]} (RO 0x6B4)
  input  wire [31:0]             i_avtprx_stat,         //! AVTP RX monitor status (RO 0x6B8)
  input  wire [31:0]             i_avtprx_frx,          //! STREAM_INPUT FRAMES_RX (RO 0x6BC)
  input  wire [31:0]             i_avtprx_err,          //! packed error counters (RO 0x6C0)
  //! FULL-WIDTH listener-context-0 STREAM_INPUT counters, Table 7-157 word
  //! order {FRAMES_RX, EARLY, LATE, UNSUPPORTED_FORMAT, TIMESTAMP_UNCERTAIN,
  //! MEDIA_RESET, SEQ_NUM_MISMATCH, STREAM_INTERRUPTED, MEDIA_UNLOCKED,
  //! MEDIA_LOCKED}, i.e. lane k at [k*32 +: 32]. The 0x800 window's index-0
  //! CNT words come from HERE, not from the packed 0x6B8/0x6C0 views: those
  //! are 8/16-bit summaries that SATURATE, so they can only ever be a floor
  //! (silicon 2026-07-26: SEQ_NUM_MISMATCH 51,523 was 79 % of the way to a
  //! 16-bit roll). This is the authoritative width - the widening the
  //! index-0 hard-alias branch below always promised.
  input  wire [32*10-1:0]        i_avtprx_cnt10,
  input  wire [31:0]             i_pcmrx_cnt,           //! {drops[31:16], pdus[15:0]} (RO 0x6C4)
  input  wire [31:0]             i_pcmrx_ts,            //! last accepted avtp_ts (RO 0x6C8)
  input  wire [31:0]             i_i2spb_stat,          //! {underruns, overruns} (RO/W1C 0x6D8)
  output wire                    o_i2spb_clr_under,     //! 1-cycle: W1C clear of the underrun rail
                                                        //! (write with any of [31:16] set)
  output wire                    o_i2spb_clr_over,      //! 1-cycle: W1C clear of the overrun rail
                                                        //! (write with any of [15:0] set)
  input  wire [31:0]             i_i2spb_trim,          //! {servo trim, fifo fill} (RO 0x6E0)
  input  wire [31:0]             i_maap_stat0,          //! {conflicts, defends, offset} (RO 0x6D0)
  input  wire [31:0]             i_maap_stat1,          //! {addr_valid, state} (RO 0x6D4)
  output wire                    o_maap_enable,         //! MAAP engine enable
  output wire                    o_maap_seed_valid,     //! first probe uses seed
  output wire [7:0]              o_maap_count,          //! block size (reset 8)
  output wire [15:0]             o_maap_seed_offset,    //! provisioning seed
  output wire                    o_tone_enable,
  output wire [2:0]              o_tone_att,          //! pilot-tone -6dB steps (TONE_CTRL[3:1])         //! 1 kHz 0 dBFS pilot tone

  // ---- RX dest-MAC TCAM filter programming (REQ-MAC-02) ----
  output wire                    o_sw_link,           //! LINK_CTRL[0]: firmware link qualification
  output wire                    o_mac_reinit,        //! LINK_CTRL[1]: manual MAC sys-side reset
  output wire [63:0]             o_entity_name8,      //! ENT_NAME chars 0-7 (board name overlay)
  output wire                    o_lpf_enable,
  output wire                    o_crf_en,            //! CRF sink enable (0x738)
  output wire [63:0]             o_crf_sid,           //! CRF stream_id (0x73C/0x740)
  input  wire [31:0]             i_crf_delta,         //! RO 0x744
  input  wire [31:0]             i_crf_rate,          //! RO 0x748
  input  wire [31:0]             i_crf_status,        //! RO 0x74C {pdu16,fmt8,seq8}
  input  wire                    i_crf_locked,        //! RO in 0x738 bit 31,        //! LPF_CTRL[0]: playback biquad
  input  wire [31:0]             i_mcsrv_stat,        //! RO 0x8F8: MMCM-DRP media-clock servo status
  //! the AAF clock meter (#629, KL_aaf_clock_meter): zero on a shape that
  //! offers no AAF CLOCK_SOURCE
  input  wire [31:0]             i_aafm_stat,         //! RO 0x8E0: {max_dev16, restarts8, idx4, 0, en, rate_valid, locked}
  input  wire [31:0]             i_aafm_rate,         //! RO 0x8E4: signed rate, KL_crf_rx rate_o units (CRF_RATE 0x748)
  output wire                    o_mcsrv_ps_invert,   //! MCSRV_CTRL 0x8FC[0]: PS direction flip
  output wire                    o_mcsrv_auto_repair, //! MCSRV_CTRL 0x8FC[1]: 1 = allow DRP divider repair (bench-gated, default 0)
  //! item-11 AAF per-stage latency taps (LTAP group, base 0x870)
  input  wire [16*32-1:0]        i_ltap_regs,         //! RO 0x874-0x8B0: 16 packed readback words (KL_aaf_latency_taps)
  input  wire [31:0]             i_ltap_status,       //! RO 0x870 status field (active/stage; enable OR-ed in here)
  output wire                    o_ltap_en,           //! LTAP_CTRL[1]: measurement enable (default 1)
  output wire                    o_ltap_clr,          //! LTAP_CTRL[0] W1S: 1-cycle stats clear
  //! RX stream-parser probe (APRB group, base 0x8B4) - the pre-match view
  input  wire [5*32-1:0]         i_aprb_regs,         //! RO 0x8B4-0x8C4: 5 packed readback words (avtp_stream_parser probe)
  //! media-boundary slip evidence (SLIP group, 0x8D4/0x8D8, #390): the
  //! KL_chan_map_capture loopback-ring and TDM-junction dup/skip counters,
  //! saturating, never cleared - a reader differences two reads
  input  wire [31:0]             i_slip_lb,           //! RO 0x8D4: {lb_skip16, lb_dup16}
  input  wire [31:0]             i_slip_tdm,          //! RO 0x8D8: {tdm_skip16, tdm_dup16}
  //! RO 0x8DC: one word per listener, selected by STRM_SEL idx/dir.
  //! Each word is {rails16, 6'd0, converged, prefill, fill_events8}.
  //! Same aclk domain; tie zero when the render stage is absent.
  input  wire [N_LISTENERS_P*32-1:0] i_render_status,

  //! chmap 0x900 window (docs/CHANNEL_MAP_64.md §6): render/capture map-RAM
  //! debug write port + fabric bypass arm. Default 0 = today's audio path.
  output wire                    o_chmap_enable,      //! CHMAP_CTRL 0x900[0]: DEBUG arm - routing lever on STATIC shapes only (0x002C: dynamic-map shapes route the crossbars by construction); always gates the 0x904 debug write window
  output wire                    o_chmap_wr_en,       //! one-cycle map-word write strobe (gated by CHMAP_CTRL[0])
  output wire                    o_chmap_wr_side,     //! CHMAP_SEL[8]: 0 = RMAP (render), 1 = CMAP (capture)
  output wire [5:0]              o_chmap_wr_addr,     //! CHMAP_SEL[5:0]: map entry index
  output wire [15:0]             o_chmap_wr_data,     //! CHMAP_WORD[15:0]: the §5 map word
  //! chmap map-RAM READBACK port (CHMAP_SNAP 0x910 / CHMAP_LOOP 0x914).
  //! LEVEL request, same shape as the LCTX/TCTX port-B contract above:
  //! o_chmap_rd_en is held with a stable o_chmap_rd_side/o_chmap_rd_addr
  //! until i_chmap_rd_valid, then dropped. The first busy cycle is a FLUSH
  //! (a valid still in flight for the PREVIOUS request is ignored) - the
  //! same stale-valid guard the 0x800 window needs. i_chmap_rd_data is the
  //! RAM's word as the fabric holds it; on the capture side (Lane 5's
  //! widening) it is {loop_fed[15], loop_mapped[14], 2'b0, entry[11:0]},
  //! on the render side {8'd0, entry[7:0]}. If the fabric does not answer
  //! within CHMAP_RD_WDOG_C clocks the request is abandoned and the data
  //! word POISONS - it never latches a bus value it did not see valid.
  output wire                    o_chmap_rd_en,       //! held readback request (level)
  output wire                    o_chmap_rd_side,     //! 0 = RMAP (render), 1 = CMAP (capture)
  output wire [5:0]              o_chmap_rd_addr,     //! map entry index
  input  wire [15:0]             i_chmap_rd_data,     //! RAM word (see contract)
  input  wire                    i_chmap_rd_valid,    //! rd_data is the answer
  output wire                    o_crft_en,           //! CRF talker enable (0x750)
  //! CRFT_CTRL[1]: make the CRF Media Clock Output a real SR class A stream
  //! (Milan v1.2 7.3.3) - provision its lwSRP Talker Advertise row AND tag
  //! its frames, in that order. ONE bit for BOTH because tagging without
  //! declaring is the pruned-to-zero state (802.1Q 35.1.2).
  output wire                    o_crft_class_a,
  output wire [63:0]             o_crft_sid,          //! CRF talker stream_id (0x754/0x758)
  output wire [47:0]             o_crft_dest_mac,     //! CRF talker DMAC (0x75C/0x760)
  input  wire [31:0]             i_crft_stat,         //! live 0x750[31:2] status
  input  wire [31:0]             i_crft_count,        //! RO 0x764: CRF PDUs emitted
  input  wire [31:0]             i_bdbg0,             //! RO 0x768-0x770: 0x4B scan forensics
  input  wire [31:0]             i_bdbg1,
  input  wire [31:0]             i_bdbg2,
  input  wire [31:0]             i_linkg_stat,        //! RO 0x774: link-guard status
  //! ---- 0x778 inert clock-validity compatibility address ----------------
  //! The address remains for compatibility and its readback is zero; it has
  //! NO output ports. Clock validity comes only from the fabric gPTP engine;
  //! an option-off build cannot manufacture an owner by writing.
  input  wire [31:0]             i_clkv_stat,         //! RO 0x77C: selected-owner validity status
  input  wire [31:0]             i_clkv_tucnt,        //! RO 0x780: Milan Table 5.4 TIMESTAMP_UNCERTAIN (talker)
  input  wire [31:0]             i_txarb_diag,        //! RO 0x784: TX-trunk arbiter lock supervision
                                                      //! {tag 0xA7, stall-sticky[7:0], abort-sticky[7:0], locked[7:0]}
  input  wire                    i_mac_reinit,        //! effective MAC-reset line (link guard |
                                                      //! LINK_CTRL[1]); its release invalidates
                                                      //! the STAT0-8 snapshot (stale-shadow fix)
  output wire                    o_linkg_dis,         //! LINK_CTRL[2]: 1 = link guard disabled
  output wire                    o_linkg_freeze,      //! LINK_CTRL[3]: test - fake eth clock death
  output wire                    o_tcam_default_pass, //! accept frames that miss the TCAM (TCAM_CTRL[0])
  output wire                    o_tcam_addr_filt_en, //! apply the 802.3 station address filter on a TCAM miss (TCAM_CTRL[1], REQ-MAC-02)
  output wire                    o_tcam_wr_en,        //! 1-cycle: commit an entry write to the TCAM
  output wire [4:0]              o_tcam_wr_index,     //! entry index (TCAM_CMD[4:0])
  output wire                    o_tcam_wr_valid,     //! 1 = add/update, 0 = remove (TCAM_CMD[8])
  output wire [47:0]             o_tcam_wr_key,       //! match key {TCAM_KEY_HI[15:0], TCAM_KEY_LO}
  output wire [47:0]             o_tcam_wr_mask,      //! care mask {TCAM_MASK_HI[15:0], TCAM_MASK_LO}
  output wire [7:0]              o_tcam_wr_action,    //! action/tag (TCAM_ACTION[7:0])

  // ---- P11 indexed per-stream CSR window (docs/reference/REGISTER_MAP.md) ----
  //! LCTX context-RAM port B (KL_avtp_rx_monitor_ctx window port; NORMATIVE
  //! contract, P12 shape): the engine arbitrates its single explicit RAM
  //! read port (T2 rule: registered BRAM output, ONE read port, no CSR-side
  //! mux widening) and serves a window read only in fully-idle slots. The
  //! CSR holds o_lctx_rd_en with a stable o_lctx_rd_addr = {s[2:0],
  //! word[4:0]} and completes on i_lctx_rd_valid — but only AFTER a 4-cycle
  //! flush window (the P11 fixed timing constant, kept as the stale-valid
  //! guard: a valid pulse in flight for a PREVIOUS address dies within 2
  //! cycles of its request dropping/changing, so any valid seen after the
  //! flush carries the CURRENT address's word). i_lctx_rd_data is REQUIRED
  //! to hold its value from one valid pulse to the next (the engine's
  //! registered read-data output does). Writes: o_lctx_wr_p is a REQUEST
  //! held (with stable addr/data) until the engine accepts it with a
  //! same-cycle i_lctx_wr_rdy; while a request is pending the AXI write
  //! channel is held off (wr_fire gate) so a request is never clobbered.
  //! o_lctx_snap_req/i_lctx_snap_ok stay a level handshake; the P12 engine
  //! grants immediately (see milan_datapath: the engine serves each burst
  //! word only when fully event-drained, so every WORD is event-atomic and
  //! the burst is bounded by its start/end engine state).
  //! TBs without an engine tie {rd_data=0, rd_valid=1, wr_rdy=1, snap_ok=1}
  //! (window engine words read 0 at the P11 fixed latency).
  output wire                    o_lctx_rd_en,      //! port-B fetch (level)
  output wire [7:0]              o_lctx_rd_addr,    //! {s[2:0], word[4:0]}
  input  wire [31:0]             i_lctx_rd_data,    //! held word (see contract)
  input  wire                    i_lctx_rd_valid,   //! rd_data is the answer
  output wire                    o_lctx_snap_req,   //! coherent-burst request
  input  wire                    i_lctx_snap_ok,    //! engine grant (level)
  output wire                    o_lctx_wr_p,       //! CFG-word write request (w0..w4; held until wr_rdy)
  output wire [7:0]              o_lctx_wr_addr,    //! {s[2:0], word[4:0]}
  output wire [31:0]             o_lctx_wr_data,
  input  wire                    i_lctx_wr_rdy,     //! engine accepted this cycle
  //! TCTX context-RAM port B (KL_aaf_packetizer window port, same contract)
  output wire                    o_tctx_rd_en,
  output wire [6:0]              o_tctx_rd_addr,    //! {t[2:0], word[3:0]}
  input  wire [31:0]             i_tctx_rd_data,
  input  wire                    i_tctx_rd_valid,
  output wire                    o_tctx_snap_req,
  input  wire                    i_tctx_snap_ok,
  output wire                    o_tctx_wr_p,       //! CFG-word write request (w0..w2; held until wr_rdy)
  output wire [6:0]              o_tctx_wr_addr,
  output wire [31:0]             o_tctx_wr_data,
  input  wire                    i_tctx_wr_rdy,
  //! ACMP context-table request/grant (KL_acmp_lstn_ctx tbl_* shape, RO):
  //! req held until the 1-cycle gnt; i_acmp_tbl_ctx (acmp_lstn_ctx_t
  //! flattened, 317 b) is valid WITH gnt and latched here. Tie {gnt=0,
  //! ctx=0} while the single-sink listener is instantiated (dir=0
  //! SID/DMAC/STATE-acmp fields read 0 — index-0 STATE keeps its hard
  //! alias onto the flat 0x6A4/0x6B8 inputs).
  output wire                    o_acmp_tbl_req,
  output wire [3:0]              o_acmp_tbl_idx,
  input  wire                    i_acmp_tbl_gnt,
  input  wire [316:0]            i_acmp_tbl_ctx,
  //! ACMP bind-restore master (E1). DEAD PORT at VERSION major 2: the ACMP
  //! listener context table this master injected into went with the legacy
  //! plane, so nothing is attached, i_acmp_rest_ack never asserts and a
  //! commit reads back busy forever. Status and the preserved register
  //! layout: docs/reference/REGISTER_MAP.md, group
  //! "0x7A0 - ACMP bind-restore". The interface is kept verbatim because
  //! the map is an ABI: a 0x7B4 commit holds o_acmp_rest_req until the
  //! engine's 1-cycle i_acmp_rest_ack; i_acmp_rest_status is valid WITH the
  //! ack (0 = injected, 1 = target occupied, 2 = bad index). Tie
  //! {ack=0, status=0} with no engine attached (software must probe
  //! VERSION first).
  output wire                    o_acmp_rest_req,
  output wire [3:0]              o_acmp_rest_idx,
  output wire [63:0]             o_acmp_rest_talker,
  output wire [15:0]             o_acmp_rest_tuid,
  output wire [63:0]             o_acmp_rest_ctlr,
  output wire [15:0]             o_acmp_rest_flags,
  input  wire                    i_acmp_rest_ack,
  //! persistence-journal ingest (E3, 0x7B8-0x7C4): 1-cycle command strobes
  //! + the image word; stat/seq are the engine's live words
  output wire                    o_jnl_start,
  output wire                    o_jnl_wr,
  output wire [31:0]             o_jnl_data,
  output wire                    o_jnl_end,
  output wire                    o_jnl_abort,
  input  wire [31:0]             i_jnl_stat,
  input  wire [31:0]             i_jnl_seq,
  //! AEM dynamic-state patch port (E4, 0x7C8-0x7D4): the boot-time restore
  //! master for the AEM store. Same shape as the journal group next door —
  //! one held data word plus one-cycle command strobes. The engine refuses
  //! every one of them while the ADP advertiser is up, which is what makes
  //! "replay before you advertise" structural rather than procedural.
  output wire [31:0]             o_aemp_wdata,
  output wire                    o_aemp_sel_p,
  output wire                    o_aemp_field_p,
  output wire                    o_aemp_data_p,
  output wire                    o_aemp_commit_p,
  output wire                    o_aemp_abort_p,
  input  wire [31:0]             i_aemp_stat,
  input  wire [1:0]              i_acmp_rest_status,
  //! AS_PATH public face (gh #64 J4, 0x7DC-0x7E4). The fabric engine's atomic
  //! selected PathTrace is the only owner. Legacy staging addresses remain
  //! mapped but read zero and ignore writes when no fabric owner exists.
  output wire [7*64-1:0]         o_asp_path,          //! published pathTrace entries 1..7
  output wire [3:0]              o_asp_count,         //! published path length (entries incl entry 0)
  output wire [3:0]              o_asp_gen,           //! generation (bumps when published path changes)
  //! lwSRP attribute-context provisioning port (KL_lwsrp_top ctx_* shape):
  //! window CTRL commits for idx>0 write a row (sid/dmac staged via the
  //! window SID/DMAC words, TSpec from the legacy 0x690/0x6A0 regs); reads
  //! poll the row status into the window SRP word. Row map: dir=0 -> row
  //! idx, dir=1 -> row N_LISTENERS_P-1+idx; idx 0 = legacy row 0 (RO,
  //! served by the flat 0x694 alias instead).
  output wire                    o_srp_ctx_req,
  output wire                    o_srp_ctx_we,
  output wire [4:0]              o_srp_ctx_idx,
  output wire                    o_srp_ctx_valid,
  output wire                    o_srp_ctx_dir,     //! ctx encoding: 0=talker,1=listener
  output wire [63:0]             o_srp_ctx_sid,
  output wire [47:0]             o_srp_ctx_dmac,
  output wire [7:0]              o_srp_ctx_prio_rank,
  output wire [15:0]             o_srp_ctx_max_frame,
  output wire [15:0]             o_srp_ctx_interval,
  output wire [31:0]             o_srp_ctx_latency,
  input  wire                    i_srp_ctx_gnt,
  //! ANOTHER master took the shared lwSRP ctx port for one service beat (the
  //! fabric's CRF Media Clock Output row). That beat overwrites the engine's
  //! ctx_rd_* snapshot registers with a row THIS window did not select, so
  //! the snapshot must be declared stale: the window then reads 0 ("not
  //! sampled yet", the existing srp_fresh_r contract) until its continuous
  //! poll refills it on the next beat, instead of returning another row's
  //! stream_id as if it were the selected one.
  input  wire                    i_srp_ctx_stolen,
  input  wire [63:0]             i_srp_ctx_rd_sid,
  input  wire [15:0]             i_srp_ctx_rd_stat, //! {valid,dir,declared,reg,ready,failed,decl[1:0],code[7:0]}

  // ---- protocol-processor control plane (0x920 window) ----
  //! Control levels out to KL_pp_shadow.
  output wire                    o_pp_enable,       //! PP_CTRL[0]: Milan 5.6.1 boot gate for the shadow
  output wire                    o_pp_restore_go,   //! PP_CTRL[1]: start the NVM boot-restore walk
  //! Side-port bridge: one outstanding access, ARM -> poll busy -> read, the
  //! 0x800/0x910 window discipline (an AXI read must never wait on a fabric
  //! walk, so the access is posted and its result latched).
  output wire                    o_pp_req,          //! single-cycle request strobe
  output wire                    o_pp_we,           //! 1 = write
  output wire [19:0]             o_pp_addr,         //! 20-bit side-port WORD address
  output wire [31:0]             o_pp_wdata,        //! write data
  input  wire [31:0]             i_pp_rdata,        //! read data, valid with ack
  input  wire                    i_pp_ack,          //! completion strobe
  input  wire                    i_pp_err,          //! access refused (with ack)
  //! Shadow observability (see KL_pp_shadow's banner for what each proves).
  //! busy, done, fail and blank arrive composed with the parent's map
  //! restore (milan_datapath pp_stat_*_w, #637).
  input  wire                    i_pp_restore_busy,
  input  wire                    i_pp_restore_done,
  input  wire                    i_pp_restore_fail,
  //! CONSTANT from the fabric: 1 = persistent media behind the processor's NVM
  //! device face, 0 = none in this build. Without it, restore_done cannot be
  //! read as a verdict, because a walk over an absent backend sets exactly the
  //! bits a walk over real media sets.
  input  wire                    i_pp_nvm_backed,
  //! the completed walk validated ZERO records (blank or unframed media);
  //! beside i_pp_restore_fail only for a walk that ran blind
  input  wire                    i_pp_nvm_blank,
  //! The D3 walk's terminals and both walks' abort causes
  //! (docs/design/SAVED_STATE_MATERIALIZATION.md 5.2, 8.7): CLOSED is fail and
  //! never done, with AECP held until reset; roll-back is DEFAULTS after a
  //! pass-1 abort. Each cause is valid with i_pp_restore_fail.
  input  wire                    i_pp_restore_closed, //! PP_STAT[16]
  input  wire                    i_pp_restore_rb,     //! PP_STAT[17]
  input  wire [2:0]              i_pp_rs_cause,       //! PP_STAT[20:18], the D3 walk's
  input  wire [1:0]              i_pp_restore_cause,  //! PP_STAT[22:21], the binding walk's
  input  wire                    i_pp_nvm_alarm,      //! PP_STAT[4], a producer ran out of write attempts
  //! The saved-state backend's section 9 bits and the firmware's verdict
  //! (docs/design/SAVED_STATE_FASTCONNECT.md 9.1): dirty = the image holds
  //! committed changes no slot holds; stale = a writer loss not yet made good;
  //! img_valid = the firmware validated the image in the window.
  input  wire                    i_pp_nvm_dirty,      //! PP_STAT[8]
  input  wire                    i_pp_nvm_stale,      //! PP_STAT[9]
  input  wire                    i_pp_nvm_img_valid,  //! PP_STAT[10]
  //! Accepted work that no verified slot holds and nvm_dirty does not report
  //! -- a change the producer still holds, or a record whose logical write
  //! has not completed, and from reset until the boot window load is accepted
  //! EVERY record, because none is known yet
  //! (docs/design/SAVED_STATE_SNAPSHOT_OWNERSHIP.md section 6.1). The durable
  //! reading of saved-state section 9.3 is (backed 1, dirty 0, stale 0) AND
  //! this bit 0.
  input  wire                    i_pp_nvm_pend,       //! PP_STAT[11]
  input  wire [3:0]              i_pp_nvm_verdict,    //! PP_STAT[15:12]
  //! The backend's indexed control face (section 8.2: a control tuple, never
  //! record data). PP_NVM_SEL names a word, PP_NVM_DATA reads or writes it,
  //! PP_NVM_STAT reads the backend's status word and strobes its heartbeat and
  //! commit bracket. A read presents the address and takes the answer in the
  //! same cycle; a write is one `sel & we` cycle.
  output wire                    o_pp_nvm_csr_sel,    //! control-face access
  output wire                    o_pp_nvm_csr_we,     //! 1 = write
  output wire [5:0]              o_pp_nvm_csr_addr,   //! the backend word index
  output wire [31:0]             o_pp_nvm_csr_wdata,  //! write data
  input  wire [31:0]             i_pp_nvm_csr_rdata,  //! read data, the same cycle
  input  wire [15:0]             i_pp_rx_frames,    //! control frames handed to the PP
  input  wire [7:0]              i_pp_rx_drops,     //! control frames lost to a full FIFO, or longer than the FIFO
  input  wire [15:0]             i_pp_tx_frames,    //! frames the PP WOULD have sent

  // ---- Interrupt (REQ-CSR-04) ----
  //! IRQ_STATUS[0] tx_ts_ready has no event input: the TX record stamper that
  //! pulsed it is gone with the general-data chain, so the bit is a
  //! structural zero (W1C of a bit that never sets)
  input  wire                    i_evt_link_change,   //! Event: link/speed change (sets IRQ_STATUS[1])
  input  wire                    i_evt_rmon_rollover, //! Event: RMON counter rollover (sets IRQ_STATUS[2])
  output wire                    o_eth_guard,         //! ETH GUARD (0x7D8): 1 = CPU eth-disruption levers refused (also gates phy_crg in the SoC)
  output wire                    o_irq                //! Level interrupt to PS = |(IRQ_STATUS & IRQ_MASK)
);

  // ==========================================================================
  //  Local parameters
  // ==========================================================================
  localparam int NS = 9;                         //! Number of RMON statistics counters
  localparam int QW = (NUM_QUEUES <= 1) ? 1 : $clog2(NUM_QUEUES); //! Queue-index width

  // --------------------------------------------------------------------------
  //  Register byte offsets (single HDL source of the map; see docs/reference/REGISTER_MAP.md)
  //
  //    0x000 ID          0x100 MAC_CTRL     0x300 CLS_CTRL     0x500 PTP_CTRL
  //    0x004 VERSION     0x104 MAC_IFG      0x304 CLS_DEF_PCP  0x504 PTP_INCR
  //    0x008 CAP         0x108 MAC_ADDR_LO  0x308 CLS_PCP_TC   0x508 PTP_ADJ
  //    0x00C SCRATCH     0x10C MAC_ADDR_HI  0x30C CLS_REGEN    0x510 PTP_TOD_WR_LO
  //    0x010 IRQ_STATUS  0x110 MAC_STATUS   0x310 CLS_TC_QUEUE 0x514 PTP_TOD_WR_HI
  //    0x014 IRQ_MASK    0x114 MC_HASH_LO                      0x518 PTP_OFFSET_LO
  //    0x018 IRQ_RAW     0x118 MC_HASH_HI   0x400+q*0x20 CBS:  0x51C PTP_OFFSET_HI
  //                      0x11C PHY_RESET      +0x00 IDLE_SLOPE 0x520 PTP_CMD
  //    0x200 STATS_CTRL  0x204 STATS_CAP      +0x04 HI_CREDIT  0x530 PTP_TOD_RD_LO
  //    0x210..0x230 STAT0..STAT8              +0x08 LO_CREDIT  0x534 PTP_TOD_RD_HI
  //                                           +0x0C CTRL       0x540 PTP_INGRESS_LAT
  //                                                            0x544 PTP_EGRESS_LAT
  //                                                            0x548 PTP_PPS_CTRL
  //                                                            0x54C PTP_PPS_TGT_LO
  //                                                            0x550 PTP_PPS_TGT_HI
  //                                                            0x554 PTP_PPS_RD_LO
  //                                                            0x558 PTP_PPS_RD_HI
  //                                                            0x55C PTP_PPS_WIDTH
  // --------------------------------------------------------------------------
  localparam [ADDR_WIDTH-1:0]
    A_ID          = 'h000, A_VERSION = 'h004, A_CAP     = 'h008, A_SCRATCH  = 'h00C,
    A_IRQ_STATUS  = 'h010, A_IRQ_MASK= 'h014, A_IRQ_RAW = 'h018,
    A_MAC_CTRL    = 'h100, A_MAC_IFG = 'h104, A_MAC_ALO = 'h108, A_MAC_AHI  = 'h10C,
    A_MAC_STATUS  = 'h110, A_MC_LO   = 'h114, A_MC_HI   = 'h118, A_PHY_RST  = 'h11C,
    A_STATS_CTRL  = 'h200, A_STATS_CAP = 'h204,   //! RO: which STAT lanes are real
    A_CLS_CTRL    = 'h300, A_CLS_DPCP= 'h304, A_CLS_MAP = 'h308, A_CLS_REGEN= 'h30C,
    A_CLS_TCQ     = 'h310,
    A_PTP_CTRL    = 'h500, A_PTP_INCR= 'h504, A_PTP_ADJ = 'h508,
    A_PTP_TWLO    = 'h510, A_PTP_TWHI= 'h514, A_PTP_OFLO= 'h518, A_PTP_OFHI = 'h51C,
    A_PTP_CMD     = 'h520, A_PTP_TRLO= 'h530, A_PTP_TRHI= 'h534,
    A_PTP_ILAT    = 'h540, A_PTP_ELAT= 'h544,
    //! ---- 0x548 PPS alarm (#260). The first free words of the 0x5xx block ----
    A_PPS_CTRL    = 'h548, A_PPS_TGLO= 'h54C, A_PPS_TGHI = 'h550,
    A_PPS_RDLO    = 'h554, A_PPS_RDHI= 'h558, A_PPS_WIDTH= 'h55C,
    //! ---- 0x560 the second PTP block (PTP1_P, #962): the first block's words, 0x60 past them ----
    A_PTP1_CTRL   = 'h560, A_PTP1_INCR= 'h564, A_PTP1_ADJ = 'h568,
    A_PTP1_TWLO   = 'h570, A_PTP1_TWHI= 'h574, A_PTP1_OFLO= 'h578, A_PTP1_OFHI = 'h57C,
    A_PTP1_CMD    = 'h580, A_PTP1_TRLO= 'h590, A_PTP1_TRHI= 'h594,
    // ---- 0x600 ADP advertiser (IEEE 1722.1 / Milan v1.2) ----
    A_ADP_CTRL    = 'h600, A_ADP_EIDLO= 'h604, A_ADP_EIDHI= 'h608, A_ADP_MIDLO = 'h60C,
    A_ADP_MIDHI   = 'h610, A_ADP_ECAPS= 'h614, A_ADP_TALK = 'h618, A_ADP_LIST  = 'h61C,
    A_ADP_CCAPS   = 'h620, A_ADP_GMLO = 'h624, A_ADP_GMHI = 'h628, A_ADP_DOMAIN= 'h62C,
    A_ADP_IDX0    = 'h630, A_ADP_IDX1 = 'h634, A_ADP_ASLO = 'h638, A_ADP_ASHI  = 'h63C,
    A_ADP_CMD     = 'h640, A_ADP_STATUS='h644,
    A_AECP_STAT0  = 'h648, A_AECP_STAT1='h64C,   //! AECP listener status (RO)
    A_ACMP_STAT   = 'h650,                        //! ACMP responder status (RO)
    A_AAF_CTRL    = 'h654, A_AAF_DMLO = 'h658, A_AAF_DMHI = 'h65C, //! AAF talker
    A_AAF_FRAMES  = 'h660, A_AAF_PAIRS = 'h664,   //! AAF talker status (RO)
    A_ADP_DIAG    = 'h668,                        //! ADP dormancy diagnostics (RO)
    A_ACMP_TALKER = 'h66C,                        //! Milan talker SM state (RO)
    A_ACMP_LOBS   = 'h670,                        //! listener_observed override (RW, lwSRP socket)
    A_ADP_DIAG2   = 'h674,                        //! ADP liveness + discover diagnostics (RO live)
    // ---- 0x680 lwSRP engine (re-homed from the stale 0x660 sketch) ----
    A_LWSRP_CTRL  = 'h680, A_LWSRP_VID = 'h684, A_LWSRP_DMLO = 'h688,
    A_LWSRP_DMHI  = 'h68C, A_LWSRP_TSPEC = 'h690,
    A_LWSRP_STATUS= 'h694, A_LWSRP_SLOPE = 'h698, A_LWSRP_CNT = 'h69C,
    A_LWSRP_LAT   = 'h6A0,
    // ---- 0x6A4 ACMP listener SM (RO) ----
    A_ACMPL_STATE = 'h6A4, A_ACMPL_TKLO = 'h6A8, A_ACMPL_TKHI = 'h6AC,
    A_ACMPL_CNT   = 'h6B0, A_ACMPL_TUID = 'h6B4,
    A_AVTPRX_STAT = 'h6B8, A_AVTPRX_FRX = 'h6BC, A_AVTPRX_ERR = 'h6C0,
    A_PCMRX_CNT   = 'h6C4, A_PCMRX_TS   = 'h6C8,
    A_MAAP_CTRL   = 'h6CC, A_MAAP_STAT0 = 'h6D0, A_MAAP_STAT1 = 'h6D4,
    A_I2SPB_STAT  = 'h6D8, A_TONE_CTRL = 'h6DC, A_I2SPB_TRIM = 'h6E0,
    A_GPTP_PDELAY = 'h6E4,   //! selected-owner neighbor propagation delay (fabric-live product; zero/inert option OFF; zero under --sw-gptp)
    A_ACMPL_DBG   = 'h6E8,   //! RO live: listener walker forensics {classify_cnt, fc_cnt, fc_flags, base_hits}
    A_AVTPRX_TSD  = 'h6EC,   //! RO live: signed ts_delta at last accepted PDU (stream-sync error signal)
    A_I2SPB_DBG   = 'h6F0,   //! RO live: exact 32 serial bits of the last LEFT half-frame at the DAC pin
    //! CTLR_DIAG (RO 0x6F4): STRUCTURAL ZERO (#548).
    //! Reads 0 because the local counter source was deleted.
    //! The processor owns the departing-controller monitor (Milan 5.4.5.3)
    //! but exports no replacement count. The address is kept for the ABI.
    //! Zero is no measurement.
    //! 0x6F8 and 0x6FC are the LAST free words of this group — reserved, do
    //! not guess at them without checking here first.
    A_CTLR_DIAG   = 'h6F4,
    // ---- 0x700 RX dest-MAC TCAM filter ----
    A_TCAM_CTRL   = 'h700, A_TCAM_KLO = 'h704, A_TCAM_KHI = 'h708, A_TCAM_MLO  = 'h70C,
    A_TCAM_MHI    = 'h710, A_TCAM_ACT = 'h714, A_TCAM_CMD = 'h718;
  localparam [ADDR_WIDTH-1:0] A_LINK_CTRL = 'h71C;   //! [0] firmware link qualification, [1] manual MAC reinit
  localparam [ADDR_WIDTH-1:0] A_RST_EPOCH = 'h720;   //! RO live: datapath reset-release count (shadow-lie canary)
  localparam [ADDR_WIDTH-1:0] A_ENT_NAME_LO = 'h724; //! entity_name chars 0-3 (board name; 0 = ROM name)
  localparam [ADDR_WIDTH-1:0] A_ENT_NAME_HI = 'h728; //! entity_name chars 4-7
  localparam [ADDR_WIDTH-1:0] A_LPF_CTRL   = 'h72C;  //! [0] playback biquad LPF enable (default 1)
  localparam [ADDR_WIDTH-1:0] A_AS2_LO     = 'h730;  //! 802.1AS parent bridge ckid [31:0] (zero under --sw-gptp)
  localparam [ADDR_WIDTH-1:0] A_AS2_HI     = 'h734;  //! ...[63:32] (0 = none/unknown)
  localparam [ADDR_WIDTH-1:0] A_CRF_CTRL   = 'h738;  //! [0] CRF sink en; RO [31] locked
  localparam [ADDR_WIDTH-1:0] A_CRF_SIDLO  = 'h73C;  //! CRF stream_id [31:0]
  localparam [ADDR_WIDTH-1:0] A_CRF_SIDHI  = 'h740;  //! CRF stream_id [63:32]
  localparam [ADDR_WIDTH-1:0] A_CRF_DELTA  = 'h744;  //! RO signed crf_ts - ptp_now
  localparam [ADDR_WIDTH-1:0] A_CRF_RATE   = 'h748;  //! RO signed ns err / 512 ms
  localparam [ADDR_WIDTH-1:0] A_CRF_STATUS = 'h74C;  //! RO {pdu16, fmt_err8, seq_err8}
  //! 0x750 CRFT_CTRL - live read (the A_CRF_CTRL pattern: stored control
  //! bits in the low lanes, live status above):
  //!   [0]     RW  CRF talker enable
  //!   [1]     RW  SR class A (declare the lwSRP TA row, then tag)
  //!   [4]     RO  the CRF talker row is PROVISIONED and the lwSRP
  //!               applicant is running = the Talker Advertise is declared
  //!   [5]     RO  frames are leaving 802.1Q-TAGGED right now
  //!   [6]     RO  the reservation is ACTIVE (bw-gate: declared + Listener
  //!               Ready + admitted under the 75 % ceiling)
  //!   [19:8]  RO  VID on the frames (= the declaration's, one wire)
  //!   [22:20] RO  PCP on the frames (SR class A = 3)
  localparam [ADDR_WIDTH-1:0] A_CRFT_CTRL  = 'h750;
  localparam [ADDR_WIDTH-1:0] A_CRFT_SIDLO = 'h754;  //! CRF talker stream_id [31:0]
  localparam [ADDR_WIDTH-1:0] A_CRFT_SIDHI = 'h758;  //! CRF talker stream_id [63:32]
  localparam [ADDR_WIDTH-1:0] A_CRFT_DMLO  = 'h75C;  //! CRF talker DMAC [31:0]
  localparam [ADDR_WIDTH-1:0] A_CRFT_DMHI  = 'h760;  //! CRF talker DMAC [47:32]
  localparam [ADDR_WIDTH-1:0] A_CRFT_COUNT = 'h764;  //! RO live: CRF PDUs emitted
  localparam [ADDR_WIDTH-1:0] A_BDBG0 = 'h768;  //! RO live: 0x4B scan forensics (hdr bytes as scanned)
  localparam [ADDR_WIDTH-1:0] A_BDBG1 = 'h76C;  //! RO live: {0, cmd15, dlen16}
  localparam [ADDR_WIDTH-1:0] A_BDBG2 = 'h770;  //! RO live: {ptr, end}
  localparam [ADDR_WIDTH-1:0] A_LINKG_STAT = 'h774;  //! RO live: link guard {bounce16, flags, alive}
  //! ---- 0x778 clock validity: the AVTP "tu" verdict -----------------------
  //! CLKV_CTRL is a retained, inert ABI word. Reads return zero and writes
  //! cannot assert sync, asCapable, discontinuity, or a lease.
  localparam [ADDR_WIDTH-1:0] A_CLKV_CTRL  = 'h778;
  localparam [ADDR_WIDTH-1:0] A_CLKV_STAT  = 'h77C;  //! RO live selected-owner status
  localparam [ADDR_WIDTH-1:0] A_CLKV_TUCNT = 'h780;  //! RO live: Milan Table 5.4 TIMESTAMP_UNCERTAIN - 1 s intervals in which tu was set
  localparam [ADDR_WIDTH-1:0] A_TXARB_DIAG = 'h784;  //! RO live: TX-trunk arbiter lock supervision {0xA7, stall8, abort8, locked8}
  //! lwSRP OPERATIONAL Domain (Milan 4.2.7.2.1 adoption, RO live):
  //!   [11:0]  operational SR class-A VID (the one every serializer and the
  //!           AAF/CRF C-TAG carry)
  //!   [23:16] operational SR class-A priority
  //!   [24]    adopt_valid - the pair above is a RECEIVED FirstValue; 0 =
  //!           the {3, LWSRP_VID} defaults are in force
  localparam [ADDR_WIDTH-1:0] A_LWSRP_DOM = 'h788;
  // ---- 0x7A0 ACMP bind-restore (E1). DEAD PORT at VERSION major 2: writes
  //  are accepted, the ack never asserts and nothing is ever restored. The
  //  listener ctx table it injected into was deleted with the legacy plane,
  //  and no bare-metal firmware consumer owns it.
  //  Status, the preserved layout, and the reason 0x7A0's write/readback
  //  feature probe must NOT be read as a licence to commit:
  //  docs/reference/REGISTER_MAP.md, group "0x7A0 - ACMP bind-restore".
  //  Plain-RW staging words, kept because the map is an ABI.
  localparam [ADDR_WIDTH-1:0] A_REST_TKLO = 'h7A0;   //! saved talker_entity_id [31:0]
  localparam [ADDR_WIDTH-1:0] A_REST_TKHI = 'h7A4;   //! saved talker_entity_id [63:32]
  localparam [ADDR_WIDTH-1:0] A_REST_META = 'h7A8;   //! {vlan[27:16] informational (ignored on load), tuid[15:0]}
  localparam [ADDR_WIDTH-1:0] A_REST_CTLO = 'h7AC;   //! saved controller_entity_id [31:0]
  localparam [ADDR_WIDTH-1:0] A_REST_CTHI = 'h7B0;   //! saved controller_entity_id [63:32]
  localparam [ADDR_WIDTH-1:0] A_REST_CMD  = 'h7B4;   //! W: [31] W1S commit, [23:8] binding flags, [3:0] sink idx; R live: {[31] busy, [30] done, [9:8] status, [3:0] idx}
  // ---- 0x7B8 persistence-journal ingest (E3). UNWIRED at VERSION major 2:
  //  writes are accepted and DISCARDED, and 0x7C0 / 0x7C4 read structural
  //  zeros. The journal engine and the testbench that was its executable
  //  spec were both deleted with the legacy plane, and the E1 port it drove
  //  is dead, so no image is verified and no binding is restored. Status,
  //  and the verification preserved as the specification a future
  //  implementation must satisfy: docs/reference/REGISTER_MAP.md, group
  //  "0x7B8 - Persistence-journal ingest". Milan v1.2 5.3.8.2 (the bound
  //  state SHALL be saved and restored after a power cycle) is NOT met by
  //  this build.
  localparam [ADDR_WIDTH-1:0] A_JNL_CTRL = 'h7B8;   //! W1S: [0] start, [1] end, [2] abort; R: {stat[31:30], 0}
  localparam [ADDR_WIDTH-1:0] A_JNL_DATA = 'h7BC;   //! W: next 32-bit image word (write-only)
  localparam [ADDR_WIDTH-1:0] A_JNL_STAT = 'h7C0;   //! RO live: engine status/verdict word
  localparam [ADDR_WIDTH-1:0] A_JNL_SEQ  = 'h7C4;   //! RO live: last ACCEPTED image's SEQ watermark
  // ---- 0x7C8 AEM dynamic-state patch port (E4). UNWIRED at VERSION major
  //  2: writes are accepted and DISCARDED and 0x7D4 reads a structural zero.
  //  The patch engine, the AEM store it wrote and the testbench that was its
  //  executable spec were all deleted; the current AECP uCPU owns volatile
  //  dynamic state and this port is not connected to it, so a write can
  //  neither replay a saved value nor change what a controller reads.
  //  Status and the preserved verdict codes: docs/reference/REGISTER_MAP.md,
  //  group "0x7C8 - AEM dynamic-state patch port". Milan v1.2 5.3.5.1 /
  //  5.3.7.1 / 5.3.8.1 / 5.3.11.1 (these fields SHALL be saved and restored
  //  after a power cycle) are NOT met by this build.
  localparam [ADDR_WIDTH-1:0] A_AEMP_SEL   = 'h7C8;  //! W: {desc_type[31:16], index[15:0]}
  localparam [ADDR_WIDTH-1:0] A_AEMP_FIELD = 'h7CC;  //! W: [2:0] 0 format, 1 sampling rate, 2 clock source
  localparam [ADDR_WIDTH-1:0] A_AEMP_DATA  = 'h7D0;  //! W: payload word, MSW first (write-only)
  localparam [ADDR_WIDTH-1:0] A_AEMP_CTRL  = 'h7D4;  //! W1S: [0] commit, [1] abort; R live: engine status/verdict
  //! ETHERNET GUARD (USER 2026-08-06: "a kill switch that should let the
  //! ethernet up on running until the software un-guards it"). Reset =
  //! GUARDED: while [0]=1 the CPU's eth-disruption levers are refused -
  //! A_PHY_RST writes are DROPPED, A_LINK_CTRL[1] (mac_reinit) is MASKED,
  //! and o_eth_guard gates the LiteX phy_crg_reset chain in milan_soc.py -
  //! so no bad firmware state or accidental CSR write can take the streams'
  //! MAC down. The fabric link guard's
  //! own auto-recovery is NOT gated: it is the trusted fabric plane.
  //! UNGUARD by writing the magic 32'h554E_4C4B ("UNLK"); ANY other write
  //! re-arms the guard. Software unguards once healthy and may re-arm
  //! before risky work - the lease idiom, not a boot-once flag.
  localparam [ADDR_WIDTH-1:0] A_ETH_GUARD  = 'h7D8;  //! [0] guarded (RW via magic)
  // ---- 0x7DC inert AS_PATH compatibility ABI ---------------------------
  localparam [ADDR_WIDTH-1:0] A_ASP_LO  = 'h7DC;
  localparam [ADDR_WIDTH-1:0] A_ASP_HI  = 'h7E0;
  localparam [ADDR_WIDTH-1:0] A_ASP_CMD = 'h7E4;
  //! gPTP plane drop diagnostics (issue #207): RO live, writes inert (not in
  //! is_plain_rw), option OFF reads zero. The three source counters are
  //! 16-bit free-running and wrap; software reads deltas. Each word serves
  //! its counts in ONE access, so a wire/event pair is coherent.
  localparam [ADDR_WIDTH-1:0] A_GPTP_DROPW = 'h7E8;  //! RO live {tap_drop16, rx_drop16}
  localparam [ADDR_WIDTH-1:0] A_GPTP_DROPE = 'h7EC;  //! RO live {txts_lost16, ev_drop16}
  //! The board's applied timestamp latency corrections (issue #358): RO
  //! live, writes inert, option OFF reads zero, the same contract as the
  //! two drop words above. One word so a reader gets both directions in one
  //! access and can never pair an ingress value with another build's
  //! egress. This is the ONLY live latency-correction publication: 0x540
  //! and 0x544 remain inert scratch with no timestamp consumer.
  localparam [ADDR_WIDTH-1:0] A_GPTP_LAT   = 'h7F0;  //! RO live {ingress_ns16, egress_ns16}
  //! MMCM-DRP media-clock servo status. Deliberately parked at the 0x8F8
  //! tail (after the 0x800-0x85C indexed window) so parallel feature lanes
  //! extending the 0x700 group cannot collide; 0x8FC stays reserved next
  //! to it for a future servo knob.
  localparam [ADDR_WIDTH-1:0] A_MCSRV_STAT = 'h8F8;  //! RO live: {trim16, flags, state3}
  localparam [ADDR_WIDTH-1:0] A_MCSRV_CTRL = 'h8FC;  //! RW: [0] ps_invert (bench sign knob, 2026-07-23); [1] auto_repair enable (bench-gated DRP divider repair, default 0)
  //! item-11 AAF per-stage latency taps (KL_aaf_latency_taps). Parked just
  //! ABOVE the 0x800 stream window (which ends at A_STRMW_END = 0x870): CTRL
  //! at 0x870 then 16 packed RO words at 0x874-0x8B0. Like the servo, the RO
  //! words need the >=0x800 rd_in_window carve-out below or they read 0.
  localparam [ADDR_WIDTH-1:0] A_LTAP_CTRL = 'h870;   //! RW: [1] enable (def 1); W1S [0] clear stats. RO: {stage/active status}
  localparam [ADDR_WIDTH-1:0] A_LTAP_BASE = 'h874;   //! first RO readback word (16 words, packed)
  localparam [ADDR_WIDTH-1:0] A_LTAP_END  = 'h8B4;   //! one past the last RO word (0x8B0)
  //! RX stream-parser probe: the ONLY view UPSTREAM of the stream-table
  //! match (every other RX counter only exists once a frame matched). Same
  //! >=0x800 carve-out rules as the LTAP group directly below it.
  localparam [ADDR_WIDTH-1:0] A_APRB_BASE = 'h8B4;   //! first RO word (5 packed words 0x8B4-0x8C4)
  localparam [ADDR_WIDTH-1:0] A_APRB_END  = 'h8C8;   //! one past the last RO word (0x8C4)
  //! Reserved inert CSR gap. Preserve the three addresses as zero-valued
  //! words so accesses cannot alias the shadow RAM.
  localparam [ADDR_WIDTH-1:0] A_RSVD_GAP_BASE = 'h8C8;
  localparam [ADDR_WIDTH-1:0] A_RSVD_GAP_END  = 'h8D4;
  //! media-boundary slip counters (#390, VERSION 0x0058): the first free
  //! pair above the retired gap. Live RO, no arm, no clear; the same
  //! >=0x800 carve-out as the servo word or they read 0.
  localparam [ADDR_WIDTH-1:0] A_SLIP_LB  = 'h8D4;   //! RO live: {lb_skip16, lb_dup16}
  localparam [ADDR_WIDTH-1:0] A_SLIP_TDM = 'h8D8;   //! RO live: {tdm_skip16, tdm_dup16}
  localparam logic [ADDR_WIDTH-1:0] A_RENDER_STAT = 'h8DC; //! RO live: #443 render state
  //! the AAF clock meter's two words (#629), the first free pair above the
  //! render word in the unmapped 0x8E0-0x8F4 window beside MCSRV_STAT. Live
  //! RO, writes inert, the same >=0x800 carve-out (else the 0x8F8 dead-read
  //! trap). VERSION stays 0x0060 as for #443's word: the release step owns
  //! the minor bump.
  localparam logic [ADDR_WIDTH-1:0] A_AAFM_STAT = 'h8E0; //! RO live: meter status
  localparam logic [ADDR_WIDTH-1:0] A_AAFM_RATE = 'h8E4; //! RO live: meter rate
  //! chmap map-RAM window (docs/CHANNEL_MAP_64.md §6). Same dedicated-arm
  //! carve-out as MCSRV (0x8F8/0x8FC): NOT in is_plain_rw (a 0x900 shadow
  //! write would alias word 0x100), a live read arm per word, and its own
  //! rd_in_window term (else every read here is the 0x8F8 dead-read trap).
  localparam [ADDR_WIDTH-1:0] A_CHMAP_CTRL = 'h900;  //! RW: [0] debug arm (static-shape routing + debug write window; no routing effect on dynamic-map shapes since 0x002C)
  localparam [ADDR_WIDTH-1:0] A_CHMAP_SEL  = 'h904;  //! RW: [5:0] entry idx, [8] side (0=render,1=capture)
  localparam [ADDR_WIDTH-1:0] A_CHMAP_WORD = 'h908;  //! RW: [15:0] §5 map word; write commits via the shared port (needs CTRL[0])
  localparam [ADDR_WIDTH-1:0] A_CHMAP_STAT = 'h90C;  //! RO: [15:0] commits, [23:16] refused
  //! map-RAM READBACK (the fabric's own contents, NOT the 0x908 shadow).
  //! SEL -> SNAP -> poll busy -> read, the 0x800 window discipline, with the
  //! 0x800 window's ONE trap fixed: the un-armed state is POISON, not zero.
  localparam [ADDR_WIDTH-1:0] A_CHMAP_SNAP = 'h910;  //! W1S [0] arm; R status+cap, [31:24] = 0xC5 tag
  localparam [ADDR_WIDTH-1:0] A_CHMAP_LOOP = 'h914;  //! RO: the latched map word + {fed,mapped,suspect}; 0xDEADDEAD = no measurement
  //! ---- protocol-processor control plane, 0x920-0x930 --------------------
  //! First window past CHMAP (0x914 was the highest decoded word in the map
  //! before this group). PRESENT is a CONSTANT tag in PP_STAT[31:24], so a
  //! read of 0 at 0x924 means "this build has no shadow plane" and can never
  //! be confused with "the plane is present and idle" - the STATS_CAP 0x204
  //! rule, and the reason PP_STAT is the register software must read FIRST.
  localparam [ADDR_WIDTH-1:0] A_PP_CTRL   = 'h920;  //! RW: [0] enable (entity_enable), [1] restore_go
  //! RO: [31:24] 0x5B tag, [15:12] nvm verdict, [11] nvm_pend, [10]
  //! nvm_img_valid, [9] nvm_stale, [8] nvm_dirty, [7] nvm_blank,
  //! [6] nvm_backed, [5] sp_err,
  //! [4:0] {alarm,fail,done,busy,sp_busy}. THE SAVED-STATE VERDICT IS FOUR
  //! BITS, NOT ONE: done says the boot walk sequenced, and every per-record
  //! vendor-default arm sets it, so done alone is identical on a device with
  //! real media, on one with erased media and on one with no media at all.
  //! backed + blank separate the three, and fail is raised on the last of them
  //! so that a reader who knows only the old bits still sees "not successful".
  localparam [ADDR_WIDTH-1:0] A_PP_STAT   = 'h924;
  localparam [ADDR_WIDTH-1:0] A_PP_SPADDR = 'h928;  //! RW: [19:0] side-port WORD address; a WRITE here posts a READ
  localparam [ADDR_WIDTH-1:0] A_PP_SPDATA = 'h92C;  //! RW: read = last posted read's data; write = side-port WRITE to SPADDR
  localparam [ADDR_WIDTH-1:0] A_PP_DIAG   = 'h930;  //! RO: {tx_frames[15:0], drops[7:0], rx_frames[7:0]} shadow evidence
  //! ---- the saved-state backend's control window, 0x934-0x93C --------------
  //! An INDEXED window (design page section 8.2): SEL names one of the
  //! backend's words - 0 image base, 1 image length, 2 sequence number,
  //! 3 status/verdict, 4 heartbeat and commit strobes, 5 the capture
  //! identity, 8-15 the record ownership vector (32 ids per word),
  //! 0x20-0x2F the input channel-map table, 0x30-0x3F the output one - and
  //! DATA reads or writes it. STAT is the backend's status word on read
  //! (word 3) and, on write, its strobe word (word 4): [0] heartbeat,
  //! [1] commit acknowledged with the capture identity in [31:16], [2] commit
  //! started, [3] ARM a capture, [4] ATTEST it, [5] RELEASE it, [6] RELOAD
  //! the window (docs/design/SAVED_STATE_SNAPSHOT_OWNERSHIP.md section 5.1).
  //! Record data never crosses here.
  localparam [ADDR_WIDTH-1:0] A_PP_NVM_SEL  = 'h934;  //! RW: [5:0] backend word index
  localparam [ADDR_WIDTH-1:0] A_PP_NVM_DATA = 'h938;  //! RW: the word SEL names
  localparam [ADDR_WIDTH-1:0] A_PP_NVM_STAT = 'h93C;  //! R: status word; W1P: strobes
  localparam [5:0] PP_NVM_W_STAT_C = 6'd3;  //! the backend's status word index
  localparam [5:0] PP_NVM_W_ACK_C  = 6'd4;  //! the backend's strobe word index
  //! PP_STAT[31:24]: a CONSTANT, so 0 at 0x924 = plane absent (see above).
  localparam logic [7:0] PP_PRESENT_TAG_C = 8'h5B;
  //! Watchdog on the readback handshake. The capture RAM answers one clock
  //! after en (registered read port) and the patched render side the same,
  //! so 15 is ~an order of magnitude of slack; its ONLY job is to make a
  //! declared-but-unwired port report TIMEOUT instead of hanging busy or
  //! latching a bus value it never saw valid.
  localparam logic [3:0] CHMAP_RD_WDOG_C = 4'd15;
  //! CHMAP_RDBK_P as a bit vector: [0] render side wired, [1] capture side
  //! wired (and carrying the {loop_fed, loop_mapped} mask).
  localparam logic [1:0] CHMAP_RDBK_C = 2'(CHMAP_RDBK_P);
  //! CHMAP_SNAP[31:24]: a CONSTANT, so a read of 0 at 0x910 means "this
  //! gateware predates the register" (0x910-0x93C used to read 0 as
  //! reserved). Same feature-probe idea as 0xA5C35A3C at A_REST_STAGE0.
  localparam logic [7:0] CHMAP_SNAP_TAG_C = 8'hC5;
  //! POISON for CHMAP_LOOP: the house "not-backed / not a measurement"
  //! sentinel already used by the 0x800 window's CNT words.
  localparam logic [31:0] CHMAP_LOOP_POISON_C = 32'hDEAD_DEAD;
  // ---- 0x800 indexed per-stream window (docs/reference/REGISTER_MAP.md).
  //  SEL picks {dir, idx}; the 0x810-0x85C word block then views ONE stream.
  //  Legacy flat registers stay the authority for index 0 (N=1 bit-compat
  //  axiom); idx >= N_LISTENERS_P/N_TALKERS_P reads 0 and ignores writes.
  localparam [ADDR_WIDTH-1:0] A_STRM_SEL     = 'h800; //! RW live: [3:0] idx, [8] dir (0=listener, 1=talker), [9] listener-0 lwSRP row select (overrides idx/dir for the SRP master)
  localparam [ADDR_WIDTH-1:0] A_STRM_SNAP    = 'h804; //! W1S [0]: latch STATE+CNT0..9+PDUS coherently; R [0] busy
  localparam [ADDR_WIDTH-1:0] A_STRMW_CTRL   = 'h810; //! [0] en, [2:1] route (listener) / [0] en (talker, idx0 = AAF_CTRL[0] alias)
  localparam [ADDR_WIDTH-1:0] A_STRMW_SID_LO = 'h814; //! stream_id (talker RW / listener-bound RO)
  localparam [ADDR_WIDTH-1:0] A_STRMW_SID_HI = 'h818;
  localparam [ADDR_WIDTH-1:0] A_STRMW_DMAC_LO= 'h81C; //! stream DMAC (talker idx0 = AAF_DMLO/HI alias)
  localparam [ADDR_WIDTH-1:0] A_STRMW_DMAC_HI= 'h820;
  localparam [ADDR_WIDTH-1:0] A_STRMW_FMT_LO = 'h824; //! current stream format (LCTX w2/w3)
  localparam [ADDR_WIDTH-1:0] A_STRMW_FMT_HI = 'h828;
  localparam [ADDR_WIDTH-1:0] A_STRMW_STATE  = 'h82C; //! RO (snap-latched): packed per-stream state
  localparam [ADDR_WIDTH-1:0] A_STRMW_CNT0   = 'h830; //! RO (snap-latched): 10 Table 7-157 counters, word offsets 0..36 preserved
  localparam [ADDR_WIDTH-1:0] A_STRMW_CNT_END= 'h858; //! one past CNT9 (0x854)
  localparam [ADDR_WIDTH-1:0] A_STRMW_PDUS   = 'h858; //! RO (snap-latched): {drops,pdus} (listener) / frames_sent (talker)
  localparam [ADDR_WIDTH-1:0] A_STRMW_SRP    = 'h85C; //! RO live: per-stream lwSRP status (idx0 = 0x694 alias)
  //  E2: the remaining 5.5.2.4/5.5.3.5.3 binding fields, from the same ACMP
  //  ctx snapshot as SID/DMAC. DEAD at VERSION major 2 for the same reason
  //  that snapshot is: there is no ACMP context table in this fabric any
  //  more, the window's grant never asserts and 0x860/0x864/0x868 read
  //  structural zeros. See docs/reference/REGISTER_MAP.md, group
  //  "0x800 - Indexed per-stream window".
  localparam [ADDR_WIDTH-1:0] A_STRMW_CTLR_LO= 'h860; //! RO: binding controller_entity_id [31:0] (listener dir only)
  localparam [ADDR_WIDTH-1:0] A_STRMW_CTLR_HI= 'h864; //! RO: controller_entity_id [63:32]
  localparam [ADDR_WIDTH-1:0] A_STRMW_BIND   = 'h868; //! RO: {flags[31:16] (bit 3 = STREAMING_WAIT), tuid[15:0]}
  localparam [ADDR_WIDTH-1:0] A_STRMW_END    = 'h870; //! one past the window (0x86C reads 0)
  localparam [ADDR_WIDTH-1:0] A_STATS_BASE = 'h210;                        //! STAT0 base; STAT0..8 at stride 4
  localparam [ADDR_WIDTH-1:0] A_CBS_BASE   = 'h400;                        //! CBS queue 0 base; stride 0x20
  localparam [ADDR_WIDTH-1:0] A_STATS_END  = A_STATS_BASE + ADDR_WIDTH'(NS*4);          //! One past last STAT
  localparam [ADDR_WIDTH-1:0] A_CBS_END    = A_CBS_BASE   + ADDR_WIDTH'(NUM_QUEUES*32); //! One past last CBS reg

  // ==========================================================================
  //  AXI4-Lite slave handshake (combinational-ready, single outstanding).
  //
  //  Area-70 config-in-RAM (USER directive 2026-07-15): reads of plain-RW
  //  configuration registers are served from a write-through SHADOW BRAM
  //  instead of the old ~90-entry combinational mux; only live/W1C/status
  //  registers keep a (much smaller) mux. Because BRAM cannot reset, a
  //  DEFAULTS ROM (config-time init) is swept into the shadow after every
  //  reset (513 cycles; AXI *READY is held low meanwhile), so soft-reset
  //  readback semantics are IDENTICAL to the register file. Reads take one
  //  extra cycle (BRAM latency) — AXI4-Lite handshake absorbs it.
  // ==========================================================================
  logic         b_valid;                 //! Write-response valid, held until BREADY
  logic         r_valid;                 //! Read-data valid, held until RREADY
  logic         rd_pend;                 //! BRAM read latency stage
  //! Second read stage (the mux-split pipeline, 2026-08-15): the v47 route
  //! put the 13-level live/stream read mux on the failing-endpoint list at
  //! 100 MHz (rd_addr_q -> r_data, WNS -0.089). The wide case trees now
  //! LAND in their own registers on rd_pend, and stage 2 (an OR of the two
  //! stage-1 words since lane M5 of #640) loads r_data a cycle later on
  //! rd_pend2 - the deep OR-trees and the AXI output flops no longer have
  //! to close in one cycle or one placement neighbourhood. One added cycle
  //! of CSR read latency; every AXI-Lite consumer in this tree waits on
  //! rvalid, and no read has a side effect keyed to the old timing.
  logic         rd_pend2;                //! staged-mux -> r_data stage
  //! Stage-1 words (lane M5 of #640). The live tree, which takes the 0x800
  //! window's word as one more range, lands in live_mux_q and reads 0 where
  //! it claims nothing. The shadow word lands in the block RAM's own output
  //! register, zeroed there unless the shadow serves the read. Stage 2 is
  //! then an OR, not a select, and needs no hit flags.
  logic [31:0]  live_mux_q, shadow_qq;
  logic [31:0]  r_data;                  //! Registered read data
  logic [ADDR_WIDTH-1:0] rd_addr_q;      //! Latched read address (decode stage)
  logic         sweep_busy;              //! defaults -> shadow copy after reset
  logic [9:0]   sweep_cnt;

  //! ------------------------------------------------------------------------
  //! Declared EARLY (#193): the decode-stage wires below (wr_fire, rd_fire,
  //! rd_is_slow_w, rds_valid_w, rds_done_w) read these registers, and
  //! Vivado's front-end rejects an identifier used before its declaration
  //! (VRFC 10-3380), which Verilator and sv2v accept. Each register is
  //! driven by its own machine further down, where its documentation lives;
  //! only the declarations moved.
  //! ------------------------------------------------------------------------
  logic        strm_dir_r;               //! A_STRM_SEL[8]: 0=listener, 1=talker
  logic [3:0]  strm_idx_r;               //! A_STRM_SEL[3:0]: stream index
  logic        lctx_wr_p_r;              //! LCTX CFG-word write pulse
  logic [7:0]  lctx_wr_addr_r;
  logic [31:0] lctx_wr_data_r;
  logic        tctx_wr_p_r;              //! TCTX CFG-word write pulse
  logic [6:0]  tctx_wr_addr_r;
  logic [31:0] tctx_wr_data_r;
  logic        snap_busy_r;              //! SNAP burst in flight
  logic        rds_busy_r;               //! slow engine-window read in flight
  logic        rds_dir_r;
  logic [1:0]  rds_cyc_r;
  //! P11 window selection range gate: out-of-range idx reads 0, writes are
  //! ignored, SNAP latches zeros (the defined out-of-range behaviour)
  wire win_in_range_w = strm_dir_r ? (32'(strm_idx_r) < N_TALKERS_P)
                                   : (32'(strm_idx_r) < N_LISTENERS_P);

  //! wr_fire additionally holds off while a P11 engine CFG-word write
  //! request is pending (held until i_*_wr_rdy): a second AXI write landing
  //! mid-request would clobber the held addr/data. The engine accepts
  //! within a bounded walk (a few tens of cycles worst case), invisible to
  //! software except as AWREADY backpressure.
  wire wr_fire = s_axi_awvalid && s_axi_wvalid && !b_valid && !sweep_busy &&
                 !lctx_wr_p_r && !tctx_wr_p_r;
  wire rd_fire = s_axi_arvalid && !r_valid && !rd_pend && !rd_pend2 && !rds_busy_r &&
                 !sweep_busy;
  wire [ADDR_WIDTH-1:0] wr_addr = s_axi_awaddr;             //! Decoded write address
  wire [ADDR_WIDTH-1:0] rd_addr = s_axi_araddr;             //! Decoded read address

  //! P11 window words backed by the LCTX/TCTX context-RAM port B are "slow"
  //! reads: the AXI read stretches >= 4 cycles through the strm_slow_rd_S fetch
  //! (T2 rule: the window is served from the RAM's second port, never a
  //! widened CSR mux). During a SNAP burst they fall back to the fast path
  //! and read 0 (poll A_STRM_SNAP.busy first — documented ABI).
  wire rd_win_w = (rd_addr >= A_STRM_SEL) && (rd_addr < A_STRMW_END);
  wire rd_is_slow_w = rd_win_w && win_in_range_w && !snap_busy_r &&
      (!strm_dir_r
        ? (rd_addr == A_STRMW_CTRL || rd_addr == A_STRMW_FMT_LO ||
           rd_addr == A_STRMW_FMT_HI)
        : ((strm_idx_r != 4'd0) &&
           (rd_addr == A_STRMW_CTRL || rd_addr == A_STRMW_DMAC_LO ||
            rd_addr == A_STRMW_DMAC_HI)));
  //! P12: an engine-backed fetch completes on the engine's rd_valid, but
  //! only after the 4-cycle flush window (stale-valid guard — see the port
  //! contract above). With rd_valid tied 1 (no-engine TBs) this is the P11
  //! fixed 4-cycle timing exactly.
  wire rds_valid_w = rds_dir_r ? i_tctx_rd_valid : i_lctx_rd_valid;
  wire rds_done_w  = rds_busy_r && (rds_cyc_r == 2'd0) && rds_valid_w;

  assign s_axi_awready = wr_fire;
  assign s_axi_wready  = wr_fire;
  assign s_axi_arready = rd_fire;
  assign s_axi_bvalid  = b_valid;
  assign s_axi_bresp   = 2'b00;
  assign s_axi_rvalid  = r_valid;
  assign s_axi_rdata   = r_data;
  assign s_axi_rresp   = 2'b00;

  //! AXI response-channel valids: raise on a transfer, clear when accepted
  always_ff @(posedge aclk) begin : axi_resp_fsm
    if (!aresetn) begin
      b_valid <= 1'b0; r_valid <= 1'b0; rd_pend <= 1'b0; rd_pend2 <= 1'b0;
      rd_addr_q <= '0;
    end else begin
      if (wr_fire)           b_valid <= 1'b1;
      else if (s_axi_bready) b_valid <= 1'b0;
      rd_pend  <= rd_fire && !rd_is_slow_w;
      rd_pend2 <= rd_pend;
      if (rd_fire)           rd_addr_q <= rd_addr;
      if (rd_pend2 || rds_done_w) r_valid <= 1'b1;
      else if (s_axi_rready)     r_valid <= 1'b0;
    end
  end

  // ==========================================================================
  //  Register storage
  // ==========================================================================
  logic [31:0] scratch;                  //! SCRATCH: R/W bus-liveness test register
  logic [31:0] irq_mask;                 //! IRQ_MASK: 1 = interrupt source enabled
  logic [31:0] irq_status;               //! IRQ_STATUS: W1C latched event bits
  logic [31:0] mac_ctrl;                 //! MAC_CTRL: tx/rx enable, promisc, allmulti, is_1g, speed_manual
  //! ------------------------------------------------------------------------
  //! QUASI-STATIC TAGGING (USER 2026-08-15: relax the placer by CLASS, never
  //! by per-endpoint analysis). A register marked (* quasi_static = "yes" *)
  //! is written by boot software before the plane it configures is enabled,
  //! changes rarely-to-never afterwards, and every consumer treats it as a
  //! LEVEL. One generic XDC rule in sw/litex/milan_soc.py gives every tagged
  //! cell set_multicycle_path 4 setup / 3 hold, pruning its whole fan-out
  //! cone from the single-cycle timing graph - tag once at the declaration
  //! and the constraint follows the register through every future sweep.
  //!
  //! TAGGING RULES, and they are load-bearing:
  //!   * NEVER tag a strobe/pulse (*_p), a handshake (r_valid, rd_pend, ...),
  //!     a W1C/W1S event register, or anything a counter or edge-detector
  //!     consumes - multicycle routing may deliver BITS in different cycles,
  //!     and a torn multi-bit value into a != compare mints phantom edges.
  //!     Publication identities are engine-owned live inputs and are never
  //!     quasi-static CSR state.
  //!   * NEVER tag a register whose value is compared against per-frame wire
  //!     data in the same cycle it can change (the TCAM entries are handled
  //!     by their own structural pipeline instead).
  //!   * A tag is a CLAIM the consumer tolerates 4-cycle skew between bits;
  //!     when in doubt, leave it untagged - the default is the safe side.
  //! ------------------------------------------------------------------------
  (* quasi_static = "yes" *) logic [31:0] mac_ifg;   //! MAC_IFG: inter-frame gap (bytes)
  (* quasi_static = "yes" *) logic [31:0] mac_alo;   //! MAC_ADDR_LO: station MAC [31:0]
  (* quasi_static = "yes" *) logic [31:0] mac_ahi;   //! MAC_ADDR_HI: station MAC [47:32]
  (* quasi_static = "yes" *) logic [31:0] mc_lo;     //! MC_HASH_LO: multicast hash [31:0]
  (* quasi_static = "yes" *) logic [31:0] mc_hi;     //! MC_HASH_HI: multicast hash [63:32]
  logic [31:0] phy_rst;                  //! PHY_RESET: PHY reset (active-low bit 0)
  logic        eth_guard;                //! ETH_GUARD[0]: 1 = CPU eth levers refused
  //! CLS_* (0x300) and the CBS window (0x400) have no flops: they are plain
  //! RW words served from the shadow RAM (reset image from csr_default) with
  //! no consumer - write-only scratch, see the header.
  logic [31:0] ptp_ctrl;                 //! PTP_CTRL: PTP clock enable
  //! PTP_INCR reset value: the clock period in Q8.24 ns, derived from the
  //! instantiator's declared PHC clock (never a mirrored per-board constant)
  localparam logic [31:0] PTP_INCR_RST_C =
      32'((64'd1_000_000_000 << 24) / 64'(MILAN_CLK_FREQ_HZ_P));
  logic [31:0] ptp_incr;                 //! PTP_INCR: nominal per-tick increment
  logic [31:0] ptp_adj;                  //! PTP_ADJ: signed adjfine addend
  logic [31:0] ptp_twlo;                 //! PTP_TOD_WR_LO: settime target low
  logic [31:0] ptp_twhi;                 //! PTP_TOD_WR_HI: settime target high
  logic [31:0] ptp_oflo;                 //! PTP_OFFSET_LO: adjtime delta low
  logic [31:0] ptp_ofhi;                 //! PTP_OFFSET_HI: adjtime delta high
  logic [63:0] ptp_tod_rd;               //! PTP_TOD_RD: TOD latched on snapshot (gettime)
  logic [31:0] pps_ctrl;                 //! PTP_PPS_CTRL: [0] runtime PPS enable
  logic [31:0] pps_tglo;                 //! PTP_PPS_TGT_LO: armed target low
  logic [31:0] pps_tghi;                 //! PTP_PPS_TGT_HI: armed target high
  logic [31:0] stat_snap [0:NS-1];       //! Coherent snapshot of the RMON counters

  logic stats_snap_p;                    //! Stats snapshot command strobe (1 cycle)
  logic stats_rst_p;                     //! Stats reset command strobe (1 cycle)
  logic i2spb_clru_p;                    //! I2SPB underrun-rail W1C strobe (1 cycle)
  logic i2spb_clro_p;                    //! I2SPB overrun-rail W1C strobe (1 cycle)
  logic ptp_load_p;                      //! PTP settime apply strobe (1 cycle)
  logic ptp_adj_p;                       //! PTP adjtime apply strobe (1 cycle)
  logic ptp_snap_p;                      //! PTP gettime snapshot strobe (1 cycle)
//! The second PTP block (PTP1_P, #962): interface 1's PHC, the first block's
//! words 0x60 past them. Without PTP1_P nothing writes or reads these, so they
//! prune, and its addresses decode as before (read 0, writes inert).
logic        ptp1_en;                  //! PTP1_CTRL[0]: interface 1's PHC enable
logic [31:0] ptp1_incr;                //! PTP1_INCR
logic [31:0] ptp1_adj;                 //! PTP1_ADJ
logic [31:0] ptp1_twlo, ptp1_twhi;     //! PTP1_TOD_WR_LO/HI
logic [31:0] ptp1_oflo, ptp1_ofhi;     //! PTP1_OFFSET_LO/HI
logic [63:0] ptp1_tod_rd;              //! PTP1_TOD_RD: interface 1's TOD on its snapshot
logic        ptp1_load_p, ptp1_adj_p, ptp1_snap_p;   //! PTP1_CMD strobes (1 cycle)
  logic pps_arm_p;                       //! PPS target arm strobe (1 cycle)

  // ADP advertiser identity/control registers (0x600 group)
  logic [31:0] adp_ctrl;                 //! ADP_CTRL: [0]=enable, [12:8]=valid_time
  logic [7:0]  adp_disc_seen_cnt_r;      //! A_ADP_DIAG2[23:16]: ENTITY_DISCOVERs seen on the wire (any target)
  logic [31:0] aaf_ctrl, aaf_dmlo, aaf_dmhi; //! AAF talker: ctrl {vid[27:16], bypass[1], en[0]}, DMAC
  logic [31:0] acmp_lobs;                    //! A_ACMP_LOBS: [0] listener_observed override
  logic [31:0] lwsrp_ctrl;               //! LWSRP_CTRL: [0]=en, [1]=talker, [4:2]=classA queue, [5]=declare-always bypass (reset 0)
  logic [31:0] maap_ctrl;
  //! Firmware owns active VID, enable and claim size for the built shape.
  localparam logic [31:0] AAF_CTRL_RST_C = 32'd0;
  localparam logic [31:0] MAAP_CTRL_RST_C = 32'd0;
  logic [31:0] link_ctrl;               //! LINK_CTRL: [0] sw_link
  logic [31:0] ent_name_lo, ent_name_hi; //! board-name overlay chars
  logic [31:0] lpf_ctrl;                 //! LPF_CTRL
  logic [31:0] crf_ctrl, crf_sidlo, crf_sidhi;   //! CRF sink CSRs
  logic [31:0] crft_ctrl, crft_sidlo, crft_sidhi, crft_dmlo, crft_dmhi;  //! CRF talker CSRs
  //! TONE_CTRL: [0]=en (pilot tone), [3:1]=att in -6 dB steps (0 = 0 dBFS
  //! full scale, 7 = -42 dB). The table is FULL SCALE; a capture at
  //! amplitude 0.25 means att=2, not a quarter-scale generator.
  logic [31:0] tone_ctrl;
  logic [31:0] mcsrv_ctrl;               //! MCSRV_CTRL 0x8FC: [0]=ps_invert, [1]=auto_repair enable
  logic        ltap_en_r;                //! LTAP_CTRL[1]: latency-tap measurement enable (reset 1)
  logic        ltap_clr_p;               //! LTAP_CTRL[0] W1S: 1-cycle stats-clear strobe
  logic [31:0] chmap_ctrl;               //! CHMAP_CTRL 0x900: [0]=debug arm (see port doc)
  logic [31:0] chmap_sel;                //! CHMAP_SEL 0x904: [5:0]=idx, [8]=side
  logic [31:0] chmap_word;               //! CHMAP_WORD 0x908: last committed §5 word
  logic [15:0] chmap_commits;            //! CHMAP_STAT[15:0]: committed CSR writes (wraps)
  logic [7:0]  chmap_refused;            //! CHMAP_STAT[23:16]: refused writes (saturates)
  logic        chmap_wr_p;               //! one-cycle map-word write strobe
  //! chmap map-RAM readback state (CHMAP_SNAP 0x910 / CHMAP_LOOP 0x914)
  logic        cmrd_busy_r;              //! a readback request is in flight
  logic        cmrd_flush_r;             //! first busy cycle: ignore a stale valid
  logic        cmrd_valid_r;             //! the LAST snapshot carries fabric data
  logic        cmrd_to_r;                //! the LAST snapshot timed out (declared, not wired)
  logic        cmrd_unsup_r;             //! the LAST snapshot was refused (no port in this build)
  logic        cmrd_armed_r;             //! a snapshot has been armed since reset
  logic        cmrd_side_r;              //! side latched at arm time
  logic [5:0]  cmrd_addr_r;              //! entry index latched at arm time
  logic [15:0] cmrd_data_r;              //! the fabric's map word (valid only with cmrd_valid_r)
  logic [3:0]  cmrd_wd_r;                //! handshake watchdog

  //! CHMAP_SNAP 0x910 read view. [31:24] is a CONSTANT tag: a gateware
  //! without this group leaves 0x910 in the reserved-reads-0 range, so
  //! "0x910 reads 0" is an unambiguous "not in this bitstream" probe (the
  //! 0xA5C35A3C feature-probe pattern at A_REST_STAGE0, same idea).
  wire [31:0] chmap_snap_rd_w = {CHMAP_SNAP_TAG_C,              // [31:24]
                                 1'b0,                          // [23]
                                 cmrd_side_r, cmrd_addr_r,      // [22:16]
                                 6'd0,                          // [15:10]
                                 CHMAP_RDBK_C,                  // [9:8]
                                 3'd0,                          // [7:5]
                                 cmrd_armed_r, cmrd_unsup_r,    // [4:3]
                                 cmrd_to_r, cmrd_valid_r,       // [2:1]
                                 cmrd_busy_r};                  // [0]
  //! CHMAP_LOOP 0x914 read view. Without a completed snapshot behind it the
  //! word is POISON - never 0, because 0 is a LEGAL map entry (EN = 0) and
  //! the whole defect being fixed here is a zero that could mean two things.
  //! With one, [18] LOOP_SUSPECT = mapped & ~fed is the register's reason to
  //! exist: a slot the map advertises that no audio has ever reached.
  //!
  //! The word is SELF-DESCRIBING so software never has to cross-read 0x910
  //! to know whether it is looking at a measurement:
  //!   [26] VALID     - 1 on every word that came from the fabric. It is the
  //!                    ONLY register bit that says "this is a measurement",
  //!                    and it makes even an all-zero map entry at index 0
  //!                    read as 0x04000000 rather than 0.
  //!   [27] MASK_VALID- 1 when [18:16] are a measurement. Only the CAPTURE
  //!                    side's readback carries {loop_fed, loop_mapped}; on
  //!                    the render side those three bits are structurally 0
  //!                    and MUST NOT be read as "unmapped, never fed" (the
  //!                    render entry's own EN bit is raw [7]). Same rule as
  //!                    STATS_CAP 0x204: a capability bit is what separates
  //!                    a silent lane from a measured zero.
  //! [31:28] = 0 on every valid word, so no valid word can alias the poison.
  wire [31:0] chmap_loop_rd_w = cmrd_valid_r
      ? {4'd0,                                                  // [31:28]
         cmrd_side_r & CHMAP_RDBK_C[1],                         // [27] mask_valid
         1'b1,                                                  // [26] valid
         cmrd_addr_r, cmrd_side_r,                              // [25:19]
         //! capture raw view is {0, loop_fed[14], loop_mapped[13],
         //! entry[12:0]} since the per-channel store (0x0027) - the
         //! canonical flag positions HERE ([18:16]) are the stable ABI
         cmrd_data_r[13] & ~cmrd_data_r[14],                    // [18] suspect
         cmrd_data_r[14], cmrd_data_r[13],                      // [17] fed, [16] mapped
         cmrd_data_r}                                           // [15:0] raw
      : CHMAP_LOOP_POISON_C;
  //! Fabric publication identities are live 64-bit values behind two 32-bit
  //! CSR addresses. Snapshot the whole pair on the first half read and hold
  //! it through the complementary half, in either order, so a publication
  //! commit between AXI transactions cannot fabricate a mixed identity.
  logic [63:0] gptp_gm_rd_snap_r, gptp_parent_rd_snap_r;
  logic        gptp_gm_rd_pending_r, gptp_parent_rd_pending_r;
  logic        gptp_gm_rd_first_hi_r, gptp_parent_rd_first_hi_r;
  logic [31:0] lwsrp_vid;                //! LWSRP_VID: [11:0] SR VID
  logic [31:0] lwsrp_dmlo, lwsrp_dmhi;   //! lwSRP stream DMAC {dmhi[15:0], dmlo}
  logic [31:0] lwsrp_tspec;              //! LWSRP_TSPEC: {interval[31:16], max_frame[15:0]}
  logic [31:0] lwsrp_lat;                //! LWSRP_LATENCY: AccumulatedLatency (ns)
  logic [31:0] adp_eidlo, adp_eidhi;     //! ADP_EID: entity_id (EUI-64)
  logic [31:0] adp_midlo, adp_midhi;     //! ADP_MID: entity_model_id (EUI-64)
  logic [31:0] adp_ecaps;                //! ADP_ECAPS: entity_capabilities
  //! ADP_TALK (0x618) / ADP_LIST (0x61C) have NO storage: they are RO shape
  //! words built from the elaboration parameters (see ADP_TALK_C/ADP_LIST_C
  //! below). There is deliberately no register here - a register is what let
  //! the 8x8 board advertise 1 source / 2 sinks for weeks.
  logic [31:0] adp_ccaps;                //! ADP_CCAPS: controller_capabilities
  logic [31:0] adp_idx0;                 //! ADP_IDX0: {identify_control_index[31:16], current_config[15:0]}
  logic [31:0] adp_idx1;                 //! ADP_IDX1: [15:0]=interface_index
  logic [31:0] adp_aslo, adp_ashi;       //! ADP_ASSOC: association_id
  logic adp_adv_p;                       //! ADP advertise/info-changed strobe (1 cycle)
  logic adp_dep_p;                       //! ADP depart strobe (1 cycle)

  // RX dest-MAC TCAM filter programming (0x700 group)
  logic [31:0] tcam_ctrl;                //! TCAM_CTRL: [0]=default_pass, [1]=addr_filter_en
  logic [31:0] tcam_klo, tcam_khi;       //! TCAM key {khi[15:0], klo}
  logic [31:0] tcam_mlo, tcam_mhi;       //! TCAM mask {mhi[15:0], mlo}
  logic [31:0] tcam_act;                 //! TCAM action ([7:0])
  logic        tcam_wr_p;                //! entry-commit strobe (1 cycle)
  logic [4:0]  tcam_wr_index;            //! latched entry index for the commit
  logic        tcam_wr_valid_r;          //! latched add(1)/remove(0) for the commit

  // ---- 0x800 indexed per-stream window state (P11) ----------------------
  //! acmp_lstn_ctx_t flattened-field LSB offsets (single source: acmp_pkg;
  //! kept as literals so milan_csr stays package-free for the yosys file
  //! lists — the layout is locked by the tbl-port TB in tb/verilator/csr)
  localparam int ACMP_CTX_CTLR_LO_C    = 0;    //! ctlr[63:0]
  localparam int ACMP_CTX_SID_LO_C     = 128;  //! sid[63:0]
  localparam int ACMP_CTX_DMAC_LO_C    = 192;  //! dmac[47:0]
  localparam int ACMP_CTX_FLAGS_LO_C   = 252;  //! flags[15:0]
  localparam int ACMP_CTX_TUID_LO_C    = 268;  //! tuid[15:0]
  localparam int ACMP_CTX_STATUS_LO_C  = 305;  //! status[4:0]
  localparam int ACMP_CTX_PROBING_LO_C = 310;  //! probing[1:0]
  localparam int ACMP_CTX_STATE_LO_C   = 314;  //! state[2:0]
  //! lwSRP deployment constants — the 0x680 group reset words and the
  //! PriorityAndRank byte — GENERATED from the declarative end-station config
  //! by sw/builder/endstation_builder.py (roadmap item 4). They were literals
  //! here up to 11944cd; including them keeps this block package-free while
  //! making the config their single source, so a config edit re-elaborates the
  //! CSR block instead of silently disagreeing with it. Resolved through
  //! +incdir/-I hdl/common/csr, like gen/aecp_aem_rom.svh next door.
  `include "gen/lwsrp_csr_defaults.svh"

  //! ADP SHAPE (READ-ONLY, CONFIG-DEFINED - 2026-07-27, VERSION 0x0015).
  //! ADP_TALKER_SRC_C / ADP_LISTENER_SINK_C / the two capability words are
  //! GENERATED from the declarative end-station config by
  //! sw/builder/endstation_builder.py, exactly like the 0x680 lwSRP words
  //! above: the config says how many streams this entity has, the builder
  //! turns that into the AEM descriptor set AND these constants in one pass,
  //! and milan_datapath sizes its ACMP context arrays from the SAME file - so
  //! the advertised range, the addressable range and the descriptor set
  //! cannot disagree. Nothing here is a parameter and nothing is a register:
  //! a stream count is not something an instantiation or a boot script gets
  //! to choose (docs/ENDSTATION_BUILDER.md).
  `include "gen/adp_shape_defaults.svh"

  //! The two RO words, assembled once and served from the defaults ROM like
  //! CAP and VERSION: no storage, no write arm.
  localparam logic [31:0] ADP_TALK_C = {ADP_TALKER_CAPS_C,
                                        16'(ADP_TALKER_SRC_C)};
  localparam logic [31:0] ADP_LIST_C = {ADP_LISTENER_CAPS_C,
                                        16'(ADP_LISTENER_SINK_C)};

  //! strm_dir_r is declared with the early block above wr_fire (#193)
  logic        strm_lsn0_r;             //! A_STRM_SEL[9]: select the DEDICATED
                                        //! listener-0 lwSRP row. Its own bit, not
                                        //! {dir=0, idx=0}: that pattern is the
                                        //! reset/park state every driver leaves
                                        //! behind, and treating it as a selection
                                        //! turned the idle window into a
                                        //! continuous row poll (milan_dp's qkill
                                        //! sweep caught the arbitration shift)
  //! strm_idx_r is declared with the early block above wr_fire (#193)
  logic [31:0] stg_sid_lo_r, stg_sid_hi_r;   //! window write staging: stream_id
  logic [31:0] stg_dmac_lo_r, stg_dmac_hi_r; //! window write staging: DMAC
  //! WHICH {dir, idx} THE STAGING SET BELONGS TO (2026-07-30). The four
  //! staging words above are ONE register set shared by every index, so a
  //! CTRL commit must only spend them when they were staged FOR THAT
  //! selection - exactly the guard milan_datapath's win_commit_glue already
  //! applies to the stream-table side of the same staging ABI (and the same
  //! defect shape as the VERSION 0x000F stream-table fix: staging for one
  //! index then committing another armed the second with the first's sid).
  //! The SRP provisioning record had no such guard, so ANY leftover staged
  //! sid was written into whatever row was next committed - a Talker
  //! Advertise for a stream this station does not emit, and (since the
  //! fabric requesters landed) a silent claim of a row the fabric owns.
  //! A staging write that rebinds the set to a different selection CLEARS
  //! the other three words rather than mixing two streams' halves.
  logic [4:0]  stg_sel_r;
  logic        stg_vld_r;
  //! the LCTX/TCTX CFG-word write request registers are declared with the
  //! early block above wr_fire (#193)
  //! SRP ctx master: one pending provisioning write + continuous status poll
  logic        srp_wr_pend_r;            //! a row write awaits its grant
  logic        srp_wr_valid_r;           //! record valid (CTRL.en at commit)
  logic        srp_wr_dir_r;             //! ctx encoding (0=talker,1=listener)
  logic [4:0]  srp_wr_row_r;
  logic [63:0] srp_wr_sid_r;
  logic [47:0] srp_wr_dmac_r;
  logic        srp_cmd_was_wr_r;         //! we at the engine's service cycle
  logic        srp_fresh_r;              //! i_srp_ctx_rd_* match the selection
  //! ACMP tbl master: continuous poll of the selected listener context
  logic        acmp_fresh_r;
  logic [63:0] acmp_sid_q_r;
  logic [47:0] acmp_dmac_q_r;
  logic [2:0]  acmp_state_q_r;
  logic [1:0]  acmp_probing_q_r;
  logic [4:0]  acmp_status_q_r;
  logic [63:0] acmp_ctlr_q_r;         //! E2: binding controller_entity_id
  logic [15:0] acmp_flags_q_r;        //! E2: binding flags (STREAMING_WAIT)
  logic [15:0] acmp_tuid_q_r;         //! E2: bound talker_unique_id
  //! E3 journal-ingest strobes + image word (0x7B8 group)
  logic        jnl_start_p, jnl_wr_p, jnl_end_p, jnl_abort_p;
  logic [31:0] jnl_data_r;
  //! E4 AEM-patch strobes + the written word (0x7C8 group)
  logic        aemp_sel_p, aemp_field_p, aemp_data_p;
  logic        aemp_commit_p, aemp_abort_p;
  logic [31:0] aemp_wdata_r;
  //! ACMP bind-restore commit state (E1): staging regs are plain-RW
  //! shadow-backed; the CMD holds the rest master req until the engine ack
  logic [31:0] rest_tklo, rest_tkhi, rest_meta, rest_ctlo, rest_cthi;
  logic        rest_pend_r, rest_done_r;
  logic [1:0]  rest_stat_r;
  logic [3:0]  rest_idx_r;
  logic [15:0] rest_flags_r;
  //! SNAP shadow: the ONE permitted window shadow ([M-5.4.2.25] coherent
  //! counter block): [0] STATE, [1..10] CNT0..9, [11] PDUS.
  //! The ten CNT words hold the RAW word their source answered (lane M5 of
  //! #640): a per-word kind, written in the same cycle as its word, says
  //! whether the window serves that word, a zero or POISON. A CNT word is
  //! therefore loaded straight from its one source, never through a per-bit
  //! select of constants, and the read applies the kind once, to the one
  //! word it serves.
  logic [31:0] snap_shadow_r [0:11];
  localparam logic [1:0] SK_ZERO_C   = 2'd0;  //! reads 0 (reset, out-of-range SNAP)
  localparam logic [1:0] SK_RAW_C    = 2'd1;  //! reads the stored word
  localparam logic [1:0] SK_POISON_C = 2'd2;  //! reads 0xDEADDEAD (talker: no Table 7-157 block)
  //! [1..10] are the CNT words' kinds; [0] and [11] (STATE, PDUS) carry no
  //! kind and hold SK_ZERO_C from reset, so the array spans the same twelve
  //! words as snap_shadow_r and no element of it is undriven
  logic [1:0]  snap_kind_r [0:11];
  //! snap_busy_r is declared with the early block above wr_fire (#193)
  logic [2:0]  snap_st_r;                //! 0 idle,1 done-pulse,2 wait-free,3 arm,4 fetch
  logic        snap_dir_r;
  logic [3:0]  snap_idx_r;
  logic [3:0]  snap_wi_r;                //! burst word index
  logic [1:0]  snap_cyc_r;               //! per-word port-B latency count
  logic [4:0]  snap_word_r;              //! current engine word address
  logic        snap_req_r;               //! o_*_snap_req (dir-steered)
  logic        snap_rden_r;              //! o_*_rd_en during the burst
  logic [31:0] snap_m8_r;                //! LCTX w8 hold (STATE compose)
  //! slow read: engine port-B backed window words (4-cycle fetch);
  //! rds_busy_r, rds_dir_r and rds_cyc_r are declared with the early block
  //! above wr_fire (#193)
  logic [4:0]  rds_word_r;
  logic [2:0]  rds_idx_r;               //! stream index latched at the fetch

  // CBS power-on defaults: slope/credit values mirror ethernet_packet_pkg SR
  // classes (idleSlopes sum to 725 Mb/s = 72.5 %, under the 75 % REQ-CBS-03 ceiling;
  // hi/lo credit are calc_hi/lo_credit(idleSlope, 1e9) for MAX_FRAME_SIZE = 1522) —
  // but NO queue is shaped at reset. CBS shapes RESERVED SR classes only, never
  // best-effort (REQ-CBS-02); software (SRP/AVDECC reservation, `tc ... cbs`) opts a
  // queue in by setting CBS_CTRL[0]. The old default 4'b0011 contradicted the default
  // class map: cls_tcq routes untagged/BE traffic to q0, so shaping q0 at
  // idleSlope 300 Mb/s silently paced ALL best-effort TX to ~250 Mbit/s — measured on
  // silicon 2026-07-07 (datapath-input stall 42 % -> 0.4 % and TX wall moved to the
  // CPU the moment q0's enable bit was cleared through the live CSR window).
  //
  // INDEXED BY QUEUE in the 802.1Q-order map, so entry 0 is q0 = BEST EFFORT
  // and entry 4 is q4 = SR class A (the array used to run the other way round,
  // because q0 used to be the highest-priority queue). The bandwidth follows
  // the priority: the two CBS-shaped classes take 45 % + 15 %, the strict-
  // priority remainder 5 % + 5 % + 2.5 %. The 5-queue map dropped the spare
  // queue and its 2.5 % with it - REQ-CBS-03 is a ceiling, so the freed share
  // is left unallocated rather than reassigned. MUST stay bit-identical to
  // ethernet_packet_pkg::IDLE_SLOPE_1G / HI_CREDIT / LO_CREDIT; the two are
  // pinned against each other by tb/verilator/csr and tb/verilator/shaper_core.
  localparam int CBS_IDLE_RST [0:4] = '{25_000_000, 50_000_000, 50_000_000,
                                        150_000_000, 450_000_000}; //! idleSlope bps, q0..q4
  localparam int CBS_HI_RST   [0:4] = '{38, 76, 76, 228, 684};              //! hiCredit bytes, q0..q4
  localparam int CBS_LO_RST   [0:4] = '{-1483, -1445, -1445, -1293, -837};  //! loCredit bytes, q0..q4
  localparam bit [4:0] CBS_EN_RST   = 5'b00000;                   //! ALL unshaped at reset (BE must never be CBS-paced)

  integer i;                             //! Loop index for reset/stats iteration

  //! MAC-reset snapshot invalidate (gaps 5 stale-shadow fix, 2026-07-22): a
  //! MAC reinit (link-guard episode or LINK_CTRL[1]) restarts the MAC path
  //! WITHOUT an aresetn event here, so a pre-reset STAT0-8 snapshot would
  //! keep serving stale counts - the 2026-07-19 "CSR plane lies until live
  //! counters tick" forensics. The reinit RELEASE edge zeroes the snapshot
  //! (0 = "no valid snapshot"); software re-arms it via STATS_CTRL[0].
  logic mac_reinit_q;
  always_ff @(posedge aclk) begin : mac_reinit_edge
    if (!aresetn) mac_reinit_q <= 1'b0;
    else          mac_reinit_q <= i_mac_reinit;
  end : mac_reinit_edge
  wire mac_reinit_rel_w = mac_reinit_q && !i_mac_reinit;

  always_ff @(posedge aclk) begin : gptp_live_read_snapshot
    if (!aresetn) begin
      gptp_gm_rd_snap_r         <= '0;
      gptp_parent_rd_snap_r     <= '0;
      gptp_gm_rd_pending_r      <= 1'b0;
      gptp_parent_rd_pending_r  <= 1'b0;
      gptp_gm_rd_first_hi_r     <= 1'b0;
      gptp_parent_rd_first_hi_r <= 1'b0;
    end else if (GPTP_PLANE_EN_P && rd_fire) begin
      if ((rd_addr == A_ADP_GMLO) || (rd_addr == A_ADP_GMHI)) begin
        if (!gptp_gm_rd_pending_r ||
            (gptp_gm_rd_first_hi_r == (rd_addr == A_ADP_GMHI))) begin
          gptp_gm_rd_snap_r     <= i_gptp_gm_id;
          gptp_gm_rd_first_hi_r <= (rd_addr == A_ADP_GMHI);
          gptp_gm_rd_pending_r  <= 1'b1;
        end else begin
          gptp_gm_rd_pending_r  <= 1'b0;
        end
      end
      if ((rd_addr == A_AS2_LO) || (rd_addr == A_AS2_HI)) begin
        if (!gptp_parent_rd_pending_r ||
            (gptp_parent_rd_first_hi_r == (rd_addr == A_AS2_HI))) begin
          gptp_parent_rd_snap_r     <= i_gptp_parent_id;
          gptp_parent_rd_first_hi_r <= (rd_addr == A_AS2_HI);
          gptp_parent_rd_pending_r  <= 1'b1;
        end else begin
          gptp_parent_rd_pending_r  <= 1'b0;
        end
      end
    end
  end : gptp_live_read_snapshot

  //! The staging set belongs to the CURRENT {dir, idx} selection (the
  //! ownership rule is documented with the lwSRP ctx master below, which
  //! commits it). Declared here ahead of the write path, its first reader
  //! (#193).
  wire       stg_hit_w     = stg_vld_r && (stg_sel_r == {strm_dir_r,
                                                         strm_idx_r});

  //! Register file write path: synchronous reset defaults, hardware event
  //! latching (before W1C), AXI-Lite register writes, W1C on IRQ_STATUS, and
  //! the single-cycle command strobes (stats snapshot/reset, PTP load/adjust/
  //! snapshot). Per-queue CBS registers live in the 0x400 window.
  always_ff @(posedge aclk) begin : register_write
    if (!aresetn) begin
      scratch <= 32'h0; irq_mask <= 32'h0; irq_status <= 32'h0;
      mac_ctrl <= 32'h13; mac_ifg <= 32'h0C; mac_alo <= 32'h0; mac_ahi <= 32'h0;
      mc_lo <= 32'h0; mc_hi <= 32'h0; phy_rst <= 32'h1;
      eth_guard <= 1'b1;                //! guarded from power-on (USER 08-06)
      // CLS_* and the CBS window: no flops. Their documented reset values
      // (CLS_CTRL 0x5, the identity PCP maps, the 5-queue TC map, the
      // CBS_*_RST tables) live in csr_default and are swept into the shadow.
      //! free-run increment = the TRUE clock period (see MILAN_CLK_FREQ_HZ_P)
      ptp_ctrl <= 32'h1; ptp_incr <= PTP_INCR_RST_C; ptp_adj <= 32'h0;
      ptp_twlo <= 32'h0; ptp_twhi <= 32'h0; ptp_oflo <= 32'h0; ptp_ofhi <= 32'h0;
      ptp1_en <= 1'b1; ptp1_incr <= PTP_INCR_RST_C; ptp1_adj <= 32'h0;
      ptp1_twlo <= 32'h0; ptp1_twhi <= 32'h0; ptp1_oflo <= 32'h0; ptp1_ofhi <= 32'h0;
      ptp1_tod_rd <= 64'h0;
      //! PPS resets DISABLED with a zero target: a build that elaborated the
      //! comparator must still be told to fire by software.
      pps_ctrl <= 32'h0; pps_tglo <= 32'h0; pps_tghi <= 32'h0;
      ptp_tod_rd <= 64'h0;
      for (i = 0; i < NS; i = i + 1) stat_snap[i] <= 32'h0;
      adp_ctrl <= 32'h0000_0A00;   // enable=0, valid_time=10 (Milan 5.6.2 "shall be set to 10"; validity 20 s)
      // Neutral disabled reset: enable=0, bypass=0, VID=0.
      // Firmware supplies the generated active AAF policy.
      aaf_ctrl <= AAF_CTRL_RST_C;
      acmp_lobs <= 32'h0;
      aaf_dmlo <= 32'hF000_FE01;   // MAAP-range default 91:E0:F0:00:FE:01
      aaf_dmhi <= 32'h0000_91E0;
      // lwSRP admission bits and diagnostic words come from the config.
      // Its startup VID is 2; the separate neutral AAF VID is 0.
      // MAAP resets disabled with count 0; firmware declares its count.
      lwsrp_ctrl <= LWSRP_CTRL_RST_C;
      maap_ctrl  <= MAAP_CTRL_RST_C;
      link_ctrl  <= 32'h0000_0001;      //! link assumed UP until firmware qualifies it otherwise
      ent_name_lo <= 32'h0; ent_name_hi <= 32'h0;
      lpf_ctrl    <= 32'h1;             //! LPF on by default
      crf_ctrl    <= 32'h0;
      crf_sidlo   <= 32'h0;
      crf_sidhi   <= 32'h0;
      crft_ctrl   <= 32'h0;
      crft_sidlo  <= 32'h0;
      crft_sidhi  <= 32'h0;
      crft_dmlo   <= 32'h0;
      crft_dmhi   <= 32'h0;
      tone_ctrl  <= 32'h0;
      mcsrv_ctrl <= 32'h0;
      ltap_en_r  <= 1'b1;   //! latency taps measure by default
      ltap_clr_p <= 1'b0;
      chmap_ctrl <= 32'h0; chmap_sel <= 32'h0; chmap_word <= 32'h0;
      chmap_commits <= 16'h0; chmap_refused <= 8'h0; chmap_wr_p <= 1'b0;
      lwsrp_vid  <= LWSRP_VID_RST_C;
      lwsrp_dmlo <= LWSRP_DMAC_LO_RST_C;
      lwsrp_dmhi <= LWSRP_DMAC_HI_RST_C;
      lwsrp_tspec<= LWSRP_TSPEC_RST_C;
      lwsrp_lat  <= LWSRP_LATENCY_RST_C;
      adp_eidlo <= 32'h0; adp_eidhi <= 32'h0; adp_midlo <= 32'h0; adp_midhi <= 32'h0;
      adp_ecaps <= 32'h0; adp_ccaps <= 32'h0;
      adp_idx0 <= 32'h0; adp_idx1 <= 32'h0; adp_aslo <= 32'h0; adp_ashi <= 32'h0;
      tcam_ctrl <= 32'h1;   // default_pass = 1 (accept-all until software programs entries)
      tcam_klo <= 32'h0; tcam_khi <= 32'h0; tcam_mlo <= 32'h0; tcam_mhi <= 32'h0;
      tcam_act <= 32'h0; tcam_wr_index <= 5'h0; tcam_wr_valid_r <= 1'b0;
      strm_dir_r <= 1'b0; strm_idx_r <= 4'd0; strm_lsn0_r <= 1'b0;
      stg_sid_lo_r <= 32'h0; stg_sid_hi_r <= 32'h0;
      stg_dmac_lo_r <= 32'h0; stg_dmac_hi_r <= 32'h0;
      stg_sel_r <= 5'h0; stg_vld_r <= 1'b0;
      lctx_wr_p_r <= 1'b0; lctx_wr_addr_r <= 8'h0; lctx_wr_data_r <= 32'h0;
      tctx_wr_p_r <= 1'b0; tctx_wr_addr_r <= 7'h0; tctx_wr_data_r <= 32'h0;
      rest_tklo <= 32'h0; rest_tkhi <= 32'h0; rest_meta <= 32'h0;
      rest_ctlo <= 32'h0; rest_cthi <= 32'h0;
      rest_pend_r <= 1'b0; rest_done_r <= 1'b0; rest_stat_r <= 2'd0;
      rest_idx_r <= 4'd0; rest_flags_r <= 16'h0;
      jnl_start_p <= 1'b0; jnl_wr_p <= 1'b0; jnl_end_p <= 1'b0;
      jnl_abort_p <= 1'b0; jnl_data_r <= 32'h0;
      aemp_sel_p <= 1'b0; aemp_field_p <= 1'b0; aemp_data_p <= 1'b0;
      aemp_commit_p <= 1'b0; aemp_abort_p <= 1'b0; aemp_wdata_r <= 32'h0;
      //! The PPS arm strobe IS reset here, unlike its older neighbours below:
      //! it crosses into the PHC domain, where an X out of reset would be a
      //! target load nobody asked for.
      pps_arm_p <= 1'b0;
      //! the second PTP block's strobes, for the same reason
      ptp1_load_p <= 1'b0; ptp1_adj_p <= 1'b0; ptp1_snap_p <= 1'b0;
    end else begin
      // command strobes are single-cycle: default low, pulsed by writes below
      stats_snap_p <= 1'b0; stats_rst_p <= 1'b0;
      i2spb_clru_p <= 1'b0; i2spb_clro_p <= 1'b0;
      ptp_load_p <= 1'b0; ptp_adj_p <= 1'b0; ptp_snap_p <= 1'b0;
      ptp1_load_p <= 1'b0; ptp1_adj_p <= 1'b0; ptp1_snap_p <= 1'b0;
      pps_arm_p <= 1'b0;
      adp_adv_p <= 1'b0; adp_dep_p <= 1'b0;
      tcam_wr_p <= 1'b0;
      ltap_clr_p <= 1'b0;
      chmap_wr_p <= 1'b0;
      jnl_start_p <= 1'b0; jnl_wr_p <= 1'b0; jnl_end_p <= 1'b0;
      jnl_abort_p <= 1'b0;
      aemp_sel_p <= 1'b0; aemp_field_p <= 1'b0; aemp_data_p <= 1'b0;
      aemp_commit_p <= 1'b0; aemp_abort_p <= 1'b0;
      //! P12: engine CFG-word write requests hold until the engine's
      //! same-cycle accept (the engines arbitrate their single RAM write
      //! port; a one-cycle pulse could be lost to an engine-write slot)
      if (i_lctx_wr_rdy) lctx_wr_p_r <= 1'b0;
      if (i_tctx_wr_rdy) tctx_wr_p_r <= 1'b0;

      // gettime result: latch the PHC snapshot when it returns (crosses CDC
      // asynchronously to the snapshot command, REQ-PTP-03/CSR-03).
      if (i_ptp_tod_valid) ptp_tod_rd <= i_ptp_tod;
      if (PTP1_P && i_ptp1_tod_valid) ptp1_tod_rd <= i_ptp1_tod;

      if (wr_fire) begin
        unique case (wr_addr)
          A_SCRATCH:   scratch  <= s_axi_wdata;
          A_IRQ_MASK:  irq_mask <= s_axi_wdata;
          A_IRQ_STATUS: begin // write-1-to-clear ([0] never sets: structural zero)
            if (s_axi_wdata[1]) irq_status[1] <= 1'b0;
            if (s_axi_wdata[2]) irq_status[2] <= 1'b0;
          end
          A_MAC_CTRL:  mac_ctrl <= s_axi_wdata;
          A_MAC_IFG:   mac_ifg  <= s_axi_wdata;
          A_MAC_ALO:   mac_alo  <= s_axi_wdata;
          A_MAC_AHI:   mac_ahi  <= s_axi_wdata;
          A_MC_LO:     mc_lo    <= s_axi_wdata;
          A_MC_HI:     mc_hi    <= s_axi_wdata;
          //! guarded: the write is DROPPED, not an error - the guard is a
          //! kill switch for effects, the bus contract stays boring
          A_PHY_RST:   if (!eth_guard) phy_rst <= s_axi_wdata;
          A_STATS_CTRL: begin
            if (s_axi_wdata[0]) begin // snapshot: latch all counters coherently
              stats_snap_p <= 1'b1;
              for (i = 0; i < NS; i = i + 1)
                stat_snap[i] <= i_stats[i*32 +: 32];
            end
            if (s_axi_wdata[1]) stats_rst_p <= 1'b1; // reset external counters
          end
          A_PTP_CTRL:  ptp_ctrl  <= s_axi_wdata;
          A_PTP_INCR:  ptp_incr  <= s_axi_wdata;
          A_PTP_ADJ:   ptp_adj   <= s_axi_wdata;
          A_PTP_TWLO:  ptp_twlo  <= s_axi_wdata;
          A_PTP_TWHI:  ptp_twhi  <= s_axi_wdata;
          A_PTP_OFLO:  ptp_oflo  <= s_axi_wdata;
          A_PTP_OFHI:  ptp_ofhi  <= s_axi_wdata;
          A_PTP_CMD: begin // command strobes, self-clearing (read back 0)
            if (s_axi_wdata[0]) ptp_load_p <= 1'b1;
            if (s_axi_wdata[1]) ptp_adj_p  <= 1'b1;
            if (s_axi_wdata[2]) ptp_snap_p <= 1'b1; // gettime; PTP_TOD_RD latched on i_ptp_tod_valid
          end
          //! the second PTP block (PTP1_P): the first block's words for interface 1
          A_PTP1_CTRL: if (PTP1_P) ptp1_en   <= s_axi_wdata[0];
          A_PTP1_INCR: if (PTP1_P) ptp1_incr <= s_axi_wdata;
          A_PTP1_ADJ:  if (PTP1_P) ptp1_adj  <= s_axi_wdata;
          A_PTP1_TWLO: if (PTP1_P) ptp1_twlo <= s_axi_wdata;
          A_PTP1_TWHI: if (PTP1_P) ptp1_twhi <= s_axi_wdata;
          A_PTP1_OFLO: if (PTP1_P) ptp1_oflo <= s_axi_wdata;
          A_PTP1_OFHI: if (PTP1_P) ptp1_ofhi <= s_axi_wdata;
          A_PTP1_CMD: if (PTP1_P) begin // command strobes, self-clearing (read back 0), PTP_CMD's bits
            if (s_axi_wdata[0]) ptp1_load_p <= 1'b1;
            if (s_axi_wdata[1]) ptp1_adj_p  <= 1'b1;
            if (s_axi_wdata[2]) ptp1_snap_p <= 1'b1;
          end
          //! PPS: [0] is a stored enable, [1] a self-clearing arm strobe that
          //! hands PPS_TGT_{HI,LO} to the comparator. Writing both in one word
          //! is the normal sequence (arm, then let it run), and it is SAFE in
          //! that order: the two bits take different crossings into the PHC
          //! domain and enable lands first, but the comparator there is gated
          //! on having been armed, so the lead cycles produce no pulse rather
          //! than a runt against an unloaded target.
          A_PPS_CTRL: begin
            pps_ctrl <= {s_axi_wdata[31:2], 1'b0, s_axi_wdata[0]};
            if (s_axi_wdata[1]) pps_arm_p <= 1'b1;
          end
          A_PPS_TGLO:  pps_tglo <= s_axi_wdata;
          A_PPS_TGHI:  pps_tghi <= s_axi_wdata;
          A_AAF_CTRL:   aaf_ctrl  <= s_axi_wdata;
          A_ACMP_LOBS:  acmp_lobs <= s_axi_wdata;
          A_LWSRP_CTRL: lwsrp_ctrl <= s_axi_wdata;
          A_MAAP_CTRL:  maap_ctrl  <= s_axi_wdata;
          //! guarded: [1] (mac_reinit) is masked; [0] (sw_link mirror) stays
          //! writable - it is telemetry into counters/ADP, not a reset lever
          A_LINK_CTRL:  link_ctrl  <= eth_guard
                            ? {s_axi_wdata[31:2], 1'b0, s_axi_wdata[0]}
                            : s_axi_wdata;
          A_ETH_GUARD:  eth_guard  <= (s_axi_wdata != 32'h554E_4C4B);
          //! CLKV_CTRL is now deliberately absent from the write case: its
          //! address remains valid, but no write can create a clock owner.
          A_ENT_NAME_LO: ent_name_lo <= s_axi_wdata;
          A_ENT_NAME_HI: ent_name_hi <= s_axi_wdata;
          A_LPF_CTRL:   lpf_ctrl <= s_axi_wdata;
          A_CRF_CTRL:   crf_ctrl  <= s_axi_wdata;
          A_CRF_SIDLO:  crf_sidlo <= s_axi_wdata;
          A_CRF_SIDHI:  crf_sidhi <= s_axi_wdata;
          A_CRFT_CTRL:  crft_ctrl  <= s_axi_wdata;
          A_CRFT_SIDLO: crft_sidlo <= s_axi_wdata;
          A_CRFT_SIDHI: crft_sidhi <= s_axi_wdata;
          A_CRFT_DMLO:  crft_dmlo  <= s_axi_wdata;
          A_CRFT_DMHI:  crft_dmhi  <= s_axi_wdata;
          A_TONE_CTRL:  tone_ctrl  <= s_axi_wdata;
          A_MCSRV_CTRL: mcsrv_ctrl <= s_axi_wdata;
          A_LTAP_CTRL: begin              //! [1] enable RW; [0] W1S stats clear
            ltap_en_r <= s_axi_wdata[1];
            if (s_axi_wdata[0]) ltap_clr_p <= 1'b1;
          end
          A_CHMAP_CTRL: chmap_ctrl <= s_axi_wdata;
          A_CHMAP_SEL:  chmap_sel  <= s_axi_wdata;
          //! §6: the map word commits through the shared write port only while
          //! the override is armed (CTRL[0]) and LOCK_ENTITY is not held.
          //! Milan 5.4.2.27 and 5.4.2.28 forbid this non-ATDECC writer while
          //! locked. Every refused write is counted and leaves the map intact.
          A_CHMAP_WORD: begin
            if (chmap_ctrl[0] && !i_aecp_locked) begin
              chmap_word    <= s_axi_wdata;
              chmap_wr_p    <= 1'b1;
              chmap_commits <= chmap_commits + 16'd1;
            end else begin
              chmap_refused <= (&chmap_refused) ? chmap_refused
                                                : chmap_refused + 8'd1;
            end
          end
          //! A_CHMAP_SNAP (0x910) is W1S and has NO storage here: the arm is
          //! decoded combinationally as cmrd_go_w and consumed by chmap_rd_S.
          //! It is deliberately absent from is_plain_rw (a 0x900-range shadow
          //! write would alias word 0x100) and from the shadow write enable
          //! (which already excludes every address with bit 11 set).
          //! I2SPB rail counters W1C (gaps 5b): each half clears on a write
          //! with any bit of that half set - the saturated-and-stuck-forever
          //! rail becomes re-armable without touching the other rail
          A_I2SPB_STAT: begin
            if (|s_axi_wdata[31:16]) i2spb_clru_p <= 1'b1;
            if (|s_axi_wdata[15:0])  i2spb_clro_p <= 1'b1;
          end
          A_LWSRP_VID:  lwsrp_vid  <= s_axi_wdata;
          A_LWSRP_DMLO: lwsrp_dmlo <= s_axi_wdata;
          A_LWSRP_DMHI: lwsrp_dmhi <= s_axi_wdata;
          A_LWSRP_TSPEC: lwsrp_tspec <= s_axi_wdata;
          A_LWSRP_LAT:  lwsrp_lat  <= s_axi_wdata;
          A_AAF_DMLO:   aaf_dmlo  <= s_axi_wdata;
          A_AAF_DMHI:   aaf_dmhi  <= s_axi_wdata;
          A_ADP_CTRL:   adp_ctrl  <= s_axi_wdata;
          A_ADP_EIDLO:  adp_eidlo <= s_axi_wdata;
          A_ADP_EIDHI:  adp_eidhi <= s_axi_wdata;
          A_ADP_MIDLO:  adp_midlo <= s_axi_wdata;
          A_ADP_MIDHI:  adp_midhi <= s_axi_wdata;
          A_ADP_ECAPS:  adp_ecaps <= s_axi_wdata;
          //! A_ADP_TALK / A_ADP_LIST: NO write arm. The shape is elaborated,
          //! not provisioned (VERSION 0x0015).
          A_ADP_CCAPS:  adp_ccaps <= s_axi_wdata;
          A_ADP_IDX0:   adp_idx0  <= s_axi_wdata;
          A_ADP_IDX1:   adp_idx1  <= s_axi_wdata;
          A_ADP_ASLO:   adp_aslo  <= s_axi_wdata;
          A_ADP_ASHI:   adp_ashi  <= s_axi_wdata;
          A_ADP_CMD: begin // W1S self-clearing strobes
            if (s_axi_wdata[0]) adp_adv_p <= 1'b1; // advertise now + bump available_index
            if (s_axi_wdata[1]) adp_dep_p <= 1'b1; // send ENTITY_DEPARTING
          end
          //! P11 indexed window (0x800): SEL picks the stream; word writes at
          //! idx 0 dir=talker hard-alias the flat AAF registers, engine-backed
          //! words forward to the LCTX/TCTX CFG write bundles, SID/DMAC writes
          //! additionally stage the lwSRP provisioning record (committed by
          //! the CTRL write, see strm_srp_master_S). Out-of-range: ignored.
          A_STRM_SEL: begin
            strm_dir_r <= s_axi_wdata[8];
            strm_idx_r <= s_axi_wdata[3:0];
            strm_lsn0_r <= s_axi_wdata[9];
          end
          A_STRMW_CTRL: if (win_in_range_w) begin
            if (!strm_dir_r) begin           // listener: LCTX w4 {route, en}
              lctx_wr_p_r    <= 1'b1;
              lctx_wr_addr_r <= {strm_idx_r[2:0], 5'd4};
              lctx_wr_data_r <= s_axi_wdata;
            end else if (strm_idx_r == 4'd0) begin
              aaf_ctrl <= {aaf_ctrl[31:1], s_axi_wdata[0]};  // = AAF_CTRL[0]
            end else begin                   // talker ctx: TCTX w0
              tctx_wr_p_r    <= 1'b1;
              tctx_wr_addr_r <= {strm_idx_r[2:0], 4'd0};
              tctx_wr_data_r <= s_axi_wdata;
            end
          end
          A_STRMW_SID_LO: if (win_in_range_w) begin
            stg_sid_lo_r <= s_axi_wdata;
            if (!stg_hit_w) begin        //! rebind: never mix two selections
              stg_sid_hi_r <= 32'h0;
              stg_dmac_lo_r <= 32'h0; stg_dmac_hi_r <= 32'h0;
            end
            stg_sel_r <= {strm_dir_r, strm_idx_r};
            stg_vld_r <= 1'b1;
            if (!strm_dir_r) begin
              lctx_wr_p_r    <= 1'b1;
              lctx_wr_addr_r <= {strm_idx_r[2:0], 5'd0};
              lctx_wr_data_r <= s_axi_wdata;
            end
          end
          A_STRMW_SID_HI: if (win_in_range_w) begin
            stg_sid_hi_r <= s_axi_wdata;
            if (!stg_hit_w) begin
              stg_sid_lo_r <= 32'h0;
              stg_dmac_lo_r <= 32'h0; stg_dmac_hi_r <= 32'h0;
            end
            stg_sel_r <= {strm_dir_r, strm_idx_r};
            stg_vld_r <= 1'b1;
            if (!strm_dir_r) begin
              lctx_wr_p_r    <= 1'b1;
              lctx_wr_addr_r <= {strm_idx_r[2:0], 5'd1};
              lctx_wr_data_r <= s_axi_wdata;
            end
          end
          A_STRMW_DMAC_LO: if (win_in_range_w) begin
            stg_dmac_lo_r <= s_axi_wdata;
            if (!stg_hit_w) begin
              stg_sid_lo_r <= 32'h0; stg_sid_hi_r <= 32'h0;
              stg_dmac_hi_r <= 32'h0;
            end
            stg_sel_r <= {strm_dir_r, strm_idx_r};
            stg_vld_r <= 1'b1;
            if (strm_dir_r) begin
              if (strm_idx_r == 4'd0) aaf_dmlo <= s_axi_wdata;  // = AAF_DMLO
              else begin
                tctx_wr_p_r    <= 1'b1;
                tctx_wr_addr_r <= {strm_idx_r[2:0], 4'd1};
                tctx_wr_data_r <= s_axi_wdata;
              end
            end
          end
          A_STRMW_DMAC_HI: if (win_in_range_w) begin
            stg_dmac_hi_r <= s_axi_wdata;
            if (!stg_hit_w) begin
              stg_sid_lo_r <= 32'h0; stg_sid_hi_r <= 32'h0;
              stg_dmac_lo_r <= 32'h0;
            end
            stg_sel_r <= {strm_dir_r, strm_idx_r};
            stg_vld_r <= 1'b1;
            if (strm_dir_r) begin
              if (strm_idx_r == 4'd0) aaf_dmhi <= s_axi_wdata;  // = AAF_DMHI
              else begin
                tctx_wr_p_r    <= 1'b1;
                tctx_wr_addr_r <= {strm_idx_r[2:0], 4'd2};
                tctx_wr_data_r <= s_axi_wdata;
              end
            end
          end
          A_STRMW_FMT_LO: if (win_in_range_w && !strm_dir_r) begin
            lctx_wr_p_r    <= 1'b1;      // talker format is AECP-owned: dir=1 ignored
            lctx_wr_addr_r <= {strm_idx_r[2:0], 5'd2};
            lctx_wr_data_r <= s_axi_wdata;
          end
          A_STRMW_FMT_HI: if (win_in_range_w && !strm_dir_r) begin
            lctx_wr_p_r    <= 1'b1;
            lctx_wr_addr_r <= {strm_idx_r[2:0], 5'd3};
            lctx_wr_data_r <= s_axi_wdata;
          end
          //! E3 journal-ingest group (0x7B8): 1-cycle command strobes +
          //! the write-only image word - persist_wrap.sv is the executable
          //! spec this decode must match strobe-for-strobe
          A_JNL_CTRL: begin
            jnl_start_p <= s_axi_wdata[0];
            jnl_end_p   <= s_axi_wdata[1];
            jnl_abort_p <= s_axi_wdata[2];
          end
          A_JNL_DATA: begin
            jnl_wr_p   <= 1'b1;
            jnl_data_r <= s_axi_wdata;
          end
          //! E4 AEM-patch group (0x7C8): one held data word + one-cycle
          //! strobes - aempatch_wrap.sv is the executable spec this decode
          //! must match strobe-for-strobe. NOTE none of these addresses is
          //! in is_plain_rw: the engine's state is not a shadow register,
          //! and a SEL that read back would invite software to believe a
          //! selection survived a refusal it did not survive.
          A_AEMP_SEL:   begin aemp_wdata_r <= s_axi_wdata; aemp_sel_p   <= 1'b1; end
          A_AEMP_FIELD: begin aemp_wdata_r <= s_axi_wdata; aemp_field_p <= 1'b1; end
          A_AEMP_DATA:  begin aemp_wdata_r <= s_axi_wdata; aemp_data_p  <= 1'b1; end
          A_AEMP_CTRL: begin
            aemp_commit_p <= s_axi_wdata[0];
            aemp_abort_p  <= s_axi_wdata[1];
          end
          //! E1 bind-restore group (0x7A0): plain-RW staging + the commit.
          //! A commit is only accepted while idle (busy readback covers the
          //! re-commit race); done/status stick until the next commit.
          A_REST_TKLO: rest_tklo <= s_axi_wdata;
          A_REST_TKHI: rest_tkhi <= s_axi_wdata;
          A_REST_META: rest_meta <= s_axi_wdata;
          A_REST_CTLO: rest_ctlo <= s_axi_wdata;
          A_REST_CTHI: rest_cthi <= s_axi_wdata;
          A_REST_CMD: begin
            if (s_axi_wdata[31] && !rest_pend_r) begin
              rest_pend_r  <= 1'b1;
              rest_done_r  <= 1'b0;
              rest_stat_r  <= 2'd0;
              rest_idx_r   <= s_axi_wdata[3:0];
              rest_flags_r <= s_axi_wdata[23:8];
            end
          end
          A_TCAM_CTRL: tcam_ctrl <= s_axi_wdata;
          A_TCAM_KLO:  tcam_klo  <= s_axi_wdata;
          A_TCAM_KHI:  tcam_khi  <= s_axi_wdata;
          A_TCAM_MLO:  tcam_mlo  <= s_axi_wdata;
          A_TCAM_MHI:  tcam_mhi  <= s_axi_wdata;
          A_TCAM_ACT:  tcam_act  <= s_axi_wdata;
          A_TCAM_CMD: begin // [4:0] index, [8] valid, [16] commit (W1S) -> pulse entry write
            if (s_axi_wdata[16]) begin
              tcam_wr_p       <= 1'b1;
              tcam_wr_index   <= s_axi_wdata[4:0];
              tcam_wr_valid_r <= s_axi_wdata[8];
            end
          end
          //! CLS_* and the 0x400 CBS window land in the shadow only
          //! (is_plain_rw): write-only scratch, no flop, no consumer.
          //! PTP_*_LAT are readable, inert scratch in the same shadow:
          //! plain RW, no timestamp-correction consumer at VERSION 0x0002_0057.
          default: ;
        endcase
      end

      // E1 bind-restore completion: the engine's 1-cycle ack ends the
      // commit; status is latched with it (0 injected / 1 occupied / 2 bad
      // idx). A CMD write can never coincide with an ack for the SAME
      // commit (the ack only follows a held req = an accepted commit).
      if (i_acmp_rest_ack && rest_pend_r) begin
        rest_pend_r <= 1'b0;
        rest_done_r <= 1'b1;
        rest_stat_r <= i_acmp_rest_status;
      end

      // Hardware-set event latches, applied AFTER the W1C write above so a
      // hardware event coincident with a software acknowledge is NOT lost: the
      // set wins the same-cycle race (REQ-CSR-04).
      if (i_evt_link_change)   irq_status[1] <= 1'b1;
      if (i_evt_rmon_rollover) irq_status[2] <= 1'b1;

      // MAC-reset snapshot invalidate, applied AFTER the write path so it
      // wins a coincident STATS_CTRL[0] latch: no stale pre-reset counts
      // can survive a MAC reinit into the read window.
      if (mac_reinit_rel_w)
        for (i = 0; i < NS; i = i + 1) stat_snap[i] <= 32'h0;
    end
  end

  // ==========================================================================
  //  Config-in-RAM read path (area-70): shadow BRAM + defaults ROM + sweep
  // ==========================================================================

  //! The VERSION this image reads at 0x004: a split image's major over the
  //! one minor, else VERSION as declared (#665).
  localparam logic [31:0] VERSION_C = (CTRL_SPLIT_P != 0) ? {VERSION_SPLIT_MAJOR, VERSION[15:0]}
                                                          : VERSION;

  //! reset/readback value per byte address — the single source shared by the
  //! defaults ROM init (must mirror the register_write reset block above)
  function automatic [31:0] csr_default(input [10:0] a);
    csr_default = 32'h0;
    unique case (a)
      A_ID[10:0]:         csr_default = 32'h4D49_4C4E;      // "MILN"
      A_VERSION[10:0]:    csr_default = VERSION_C;
      //! CAP[8] CBS = 0: no shaper is elaborated (REQ-CSR-05 - unsupported
      //! is explicit). [3:0] num_queues stays the 0x400 window's geometry.
      A_CAP[10:0]:        csr_default = { 8'h00, 8'd64,
                                          1'b0, 1'b1, 1'b1, 1'b1,
                                          1'b1, 1'b1, 1'b1, 1'b0,
                                          4'h0, 4'(NUM_QUEUES) };
      A_MAC_CTRL[10:0]:   csr_default = 32'h13;
      A_MAC_IFG[10:0]:    csr_default = 32'h0C;
      A_PHY_RST[10:0]:    csr_default = 32'h1;
      A_CLS_CTRL[10:0]:   csr_default = 32'h5;
      A_CLS_MAP[10:0]:    csr_default = 32'h00FAC688;
      A_CLS_REGEN[10:0]:  csr_default = 32'h00FAC688;
      A_CLS_TCQ[10:0]:    csr_default = 32'h004898C0;
      A_PTP_CTRL[10:0]:   csr_default = 32'h1;
      //! DERIVED, never mirrored: the write-reset at PTP_INCR uses
      //! PTP_INCR_RST_C, so this readback image must use the SAME
      //! localparam. It carried a hardcoded 0x0800_0000 (the 125 MHz
      //! period) while the flop already derived from the parameter, so on
      //! the shipping 100 MHz milan domain the PHC incremented correctly
      //! and the register REPORTED 8 ns instead of 10. The csr suite never
      //! passed MILAN_CLK_FREQ_HZ_P, so it elaborated at the 125 MHz
      //! default where the two agreed and nothing caught it.
      A_PTP_INCR[10:0]:   csr_default = PTP_INCR_RST_C;
      A_ADP_CTRL[10:0]:   csr_default = 32'h0000_0A00;
      //! RO shape words: the reset value IS the answer, forever (0x0015)
      A_ADP_TALK[10:0]:   csr_default = ADP_TALK_C;
      A_ADP_LIST[10:0]:   csr_default = ADP_LIST_C;
      A_ADP_DOMAIN[10:0]: csr_default = 32'd0;
      A_AAF_CTRL[10:0]:   csr_default = AAF_CTRL_RST_C;
      A_AAF_DMLO[10:0]:   csr_default = 32'hF000_FE01;
      A_AAF_DMHI[10:0]:   csr_default = 32'h0000_91E0;
      A_LWSRP_CTRL[10:0]: csr_default = LWSRP_CTRL_RST_C;
      A_LWSRP_VID[10:0]:  csr_default = LWSRP_VID_RST_C;
      A_LWSRP_DMLO[10:0]: csr_default = LWSRP_DMAC_LO_RST_C;
      A_LWSRP_DMHI[10:0]: csr_default = LWSRP_DMAC_HI_RST_C;
      A_LWSRP_TSPEC[10:0]: csr_default = LWSRP_TSPEC_RST_C;
      A_TCAM_CTRL[10:0]:  csr_default = 32'h1;
      A_LINK_CTRL[10:0]:  csr_default = 32'h1;   // link assumed up at boot
      A_LPF_CTRL[10:0]:   csr_default = 32'h1;   // playback LPF on by default
      A_MAAP_CTRL[10:0]:  csr_default = MAAP_CTRL_RST_C;
      default: begin
        if (a >= A_CBS_BASE[10:0] && a < A_CBS_END[10:0]) begin
          case (a[4:0])
            5'h00:   csr_default = CBS_IDLE_RST[a[5 +: QW]][31:0];
            5'h04:   csr_default = CBS_HI_RST[a[5 +: QW]][31:0];
            5'h08:   csr_default = CBS_LO_RST[a[5 +: QW]][31:0];
            5'h0C:   csr_default = {31'h0, CBS_EN_RST[a[5 +: QW]]}; // CTRL: en resets 0
            default: csr_default = 32'h0;
          endcase
        end
      end
    endcase
  endfunction

  //! plain-RW register (readback == stored word): served by the shadow.
  //! Strobe/W1C/live registers and unmapped addresses are NOT shadow-written.
  function automatic logic is_plain_rw(input [ADDR_WIDTH-1:0] a);
    is_plain_rw = 1'b0;
    unique case (a)
      A_SCRATCH, A_IRQ_MASK,
      A_MAC_CTRL, A_MAC_IFG, A_MAC_ALO, A_MAC_AHI, A_MC_LO, A_MC_HI,
      //! A_PHY_RST / A_LINK_CTRL are NOT here (ETH GUARD, USER 08-06): their
      //! writes gate on eth_guard, so the readback serves the FLOPS via
      //! live_mux - a refused write must never read back as accepted
      A_CLS_CTRL, A_CLS_DPCP, A_CLS_MAP, A_CLS_REGEN, A_CLS_TCQ,
      A_PTP_CTRL, A_PTP_INCR, A_PTP_ADJ, A_PTP_TWLO, A_PTP_TWHI,
      A_PTP_OFLO, A_PTP_OFHI, A_PTP_ILAT, A_PTP_ELAT,
      //! A_PPS_CTRL is NOT here: live read (the RO built bit and the
      //! self-clearing arm strobe sit above/beside the stored enable)
      A_PPS_TGLO, A_PPS_TGHI,
      A_ADP_CTRL, A_ADP_EIDLO, A_ADP_EIDHI, A_ADP_MIDLO, A_ADP_MIDHI,
      //! A_ADP_TALK / A_ADP_LIST are NOT here: RO shape (VERSION 0x0015)
      A_ADP_ECAPS, A_ADP_CCAPS, A_ADP_IDX0, A_ADP_IDX1, A_ADP_ASLO, A_ADP_ASHI,
      A_AAF_CTRL, A_AAF_DMLO, A_AAF_DMHI, A_ACMP_LOBS,
      A_LWSRP_CTRL, A_LWSRP_VID, A_LWSRP_DMLO, A_LWSRP_DMHI,
      A_LWSRP_TSPEC, A_LWSRP_LAT,
      A_TCAM_CTRL, A_TCAM_KLO, A_TCAM_KHI, A_TCAM_MLO, A_TCAM_MHI, A_TCAM_ACT,
      A_MAAP_CTRL, A_TONE_CTRL,
      A_ENT_NAME_LO, A_ENT_NAME_HI, A_LPF_CTRL,
      A_CRF_SIDLO, A_CRF_SIDHI,
      //! A_CRFT_CTRL is NOT here: live read (status above the RW bits)
      A_CRFT_SIDLO, A_CRFT_SIDHI, A_CRFT_DMLO, A_CRFT_DMHI,
      A_REST_TKLO, A_REST_TKHI, A_REST_META, A_REST_CTLO, A_REST_CTHI:
        is_plain_rw = 1'b1;
      default:
        if (a >= A_CBS_BASE && a < A_CBS_END)
          is_plain_rw = (a[4:0] == 5'h00) || (a[4:0] == 5'h04) ||
                        (a[4:0] == 5'h08) || (a[4:0] == 5'h0C);
    endcase
  endfunction

  //! CBS_CTRL readback is masked to bit 0: shadow stores the READBACK value
  wire is_cbs_en_wr = (wr_addr >= A_CBS_BASE) && (wr_addr < A_CBS_END) &&
                      (wr_addr[4:0] == 5'h0C);
  wire [31:0] shadow_wval = is_cbs_en_wr ? {31'h0, s_axi_wdata[0]} : s_axi_wdata;

  //! P11 window hard-alias writes (talker index 0): the window word IS the
  //! flat AAF register, so the flat address's shadow readback must follow —
  //! redirect the shadow write to the flat address with the merged value
  wire win_alias_ctrl_w = wr_fire && (wr_addr == A_STRMW_CTRL) &&
                          strm_dir_r && (strm_idx_r == 4'd0);
  wire win_alias_dmlo_w = wr_fire && (wr_addr == A_STRMW_DMAC_LO) &&
                          strm_dir_r && (strm_idx_r == 4'd0);
  wire win_alias_dmhi_w = wr_fire && (wr_addr == A_STRMW_DMAC_HI) &&
                          strm_dir_r && (strm_idx_r == 4'd0);
  wire win_alias_we_w   = win_alias_ctrl_w || win_alias_dmlo_w || win_alias_dmhi_w;

  (* ram_style = "block" *) logic [31:0] shadow_ram [0:511];
  (* ram_style = "block" *) logic [31:0] dflt_rom   [0:511];
  initial begin
    for (int k = 0; k < 512; k++) dflt_rom[k] = csr_default(11'(k * 4));
  end

  logic [31:0] shadow_q, dflt_q;
  wire         shadow_axi_we = wr_fire && !(|wr_addr[ADDR_WIDTH-1:11]) &&
                               is_plain_rw(wr_addr);
  //! sweep pipeline: ROM word for sweep_cnt lands one cycle later
  wire         sweep_wr = sweep_busy && (sweep_cnt >= 10'd1) && (sweep_cnt <= 10'd512);

  //! single muxed write port: two `if` arms with distinct address expressions
  //! infer TWO write ports and push the RAM to LUTRAM (Synth 8-6849 infeasible)
  wire         sh_we    = sweep_wr || shadow_axi_we || win_alias_we_w;
  wire [8:0]   sh_waddr = sweep_wr         ? 9'(sweep_cnt - 10'd1)
                        : win_alias_ctrl_w ? A_AAF_CTRL[10:2]
                        : win_alias_dmlo_w ? A_AAF_DMLO[10:2]
                        : win_alias_dmhi_w ? A_AAF_DMHI[10:2]
                        : wr_addr[10:2];
  wire [31:0]  sh_wdata = sweep_wr         ? dflt_q
                        : win_alias_ctrl_w ? {aaf_ctrl[31:1], s_axi_wdata[0]}
                        : shadow_wval;

  always_ff @(posedge aclk) begin : shadow_mem
    dflt_q <= dflt_rom[sweep_cnt[8:0]];
    if (sh_we)
      shadow_ram[sh_waddr] <= sh_wdata;
    shadow_q <= shadow_ram[rd_addr[10:2]];
  end

  always_ff @(posedge aclk) begin : shadow_sweep
    if (!aresetn) begin
      sweep_busy <= 1'b1;
      sweep_cnt  <= 10'd0;
    end else if (sweep_busy) begin
      sweep_cnt <= sweep_cnt + 10'd1;
      if (sweep_cnt == 10'd513) sweep_busy <= 1'b0;
    end
  end

  // ==========================================================================
  //  protocol-processor control plane window (0x920-0x930)
  // ==========================================================================
  //! The side port is a FABRIC walk behind a request/ack: an AXI read must
  //! never wait on it (the bus would stall for as long as the processor takes
  //! to answer), so the access is POSTED — write SPADDR to arm a read, poll
  //! PP_STAT[0] (sp_busy), then read SPDATA. A write to SPDATA posts a side-
  //! port WRITE to the address already in SPADDR. One access outstanding: a
  //! request offered while busy is REFUSED, not queued, so software can never
  //! read one address's answer believing it asked for another.
  logic [31:0] pp_rd_data_w;
  logic        pp_rd_hit_w;

  //! UNCONDITIONAL since the legacy 1722.1/SRP plane was deleted: the
  //! processor is not an option, it is the control plane, so there is no
  //! plane-absent arm to fold away and no parameter to elaborate it behind.
  if (1) begin : g_pp_csr
    logic [31:0] pp_ctrl_r;
    logic [19:0] pp_spaddr_r;
    logic [31:0] pp_sprdata_r;
    logic        pp_busy_r, pp_err_r;
    logic        pp_req_r, pp_we_r;
    logic [31:0] pp_wdata_r;
    logic [5:0]  pp_nvm_sel_r;
    //! one `sel & we` cycle toward the backend: the word SEL names for a
    //! DATA write, the strobe word for a STAT write
    logic        pp_nvm_we_r;
    logic [5:0]  pp_nvm_waddr_r;
    logic [31:0] pp_nvm_wdata_r;

    always_ff @(posedge aclk) begin : pp_regs
      if (!aresetn) begin
        pp_ctrl_r      <= 32'h0;
        pp_spaddr_r    <= 20'h0;
        pp_sprdata_r   <= 32'h0;
        pp_busy_r      <= 1'b0;
        pp_err_r       <= 1'b0;
        pp_req_r       <= 1'b0;
        pp_we_r        <= 1'b0;
        pp_wdata_r     <= 32'h0;
        pp_nvm_sel_r   <= 6'd0;
        pp_nvm_we_r    <= 1'b0;
        pp_nvm_waddr_r <= 6'd0;
        pp_nvm_wdata_r <= 32'h0;
      end else begin
        pp_req_r    <= 1'b0;            //! single-cycle strobe
        pp_nvm_we_r <= 1'b0;            //! single-cycle strobe
        if (wr_fire) begin
          unique case (wr_addr)
            A_PP_CTRL:   pp_ctrl_r <= s_axi_wdata;
            A_PP_NVM_SEL: pp_nvm_sel_r <= s_axi_wdata[5:0];
            A_PP_NVM_DATA: begin
              pp_nvm_we_r    <= 1'b1;
              pp_nvm_waddr_r <= pp_nvm_sel_r;
              pp_nvm_wdata_r <= s_axi_wdata;
            end
            A_PP_NVM_STAT: begin
              pp_nvm_we_r    <= 1'b1;
              pp_nvm_waddr_r <= PP_NVM_W_ACK_C;
              pp_nvm_wdata_r <= s_axi_wdata;
            end
            //! arming a read: latch the address AND post the request
            A_PP_SPADDR: begin
              pp_spaddr_r <= s_axi_wdata[19:0];
              if (!pp_busy_r) begin
                pp_req_r  <= 1'b1;
                pp_we_r   <= 1'b0;
                pp_busy_r <= 1'b1;
                pp_err_r  <= 1'b0;
              end
            end
            //! posting a write to the address already armed
            A_PP_SPDATA: begin
              if (!pp_busy_r) begin
                pp_wdata_r <= s_axi_wdata;
                pp_req_r   <= 1'b1;
                pp_we_r    <= 1'b1;
                pp_busy_r  <= 1'b1;
                pp_err_r   <= 1'b0;
              end
            end
            default: ;
          endcase
        end
        if (pp_busy_r && i_pp_ack) begin
          pp_busy_r    <= 1'b0;
          pp_err_r     <= i_pp_err;
          pp_sprdata_r <= i_pp_rdata;
        end
      end
    end

    assign o_pp_enable     = pp_ctrl_r[0];
    assign o_pp_restore_go = pp_ctrl_r[1];
    assign o_pp_req        = pp_req_r;
    assign o_pp_we         = pp_we_r;
    assign o_pp_addr       = pp_spaddr_r;
    assign o_pp_wdata      = pp_wdata_r;

    //! The backend's face: a write is the latched strobe cycle; a read
    //! presents the address the read decode below needs and takes the
    //! answer combinationally, the same cycle.
    logic pp_nvm_rd_w;
    assign pp_nvm_rd_w        = (rd_addr_q == A_PP_NVM_DATA)
                              || (rd_addr_q == A_PP_NVM_STAT);
    assign o_pp_nvm_csr_sel   = pp_nvm_we_r | pp_nvm_rd_w;
    assign o_pp_nvm_csr_we    = pp_nvm_we_r;
    assign o_pp_nvm_csr_addr  = pp_nvm_we_r ? pp_nvm_waddr_r
                              : (rd_addr_q == A_PP_NVM_STAT) ? PP_NVM_W_STAT_C
                              : pp_nvm_sel_r;
    assign o_pp_nvm_csr_wdata = pp_nvm_wdata_r;

    always_comb begin : pp_read
      pp_rd_hit_w  = 1'b1;
      pp_rd_data_w = 32'h0;
      unique case (rd_addr_q)
        A_PP_CTRL:   pp_rd_data_w = pp_ctrl_r;
        //! [15:12] verdict, [11] nvm_pend, [10] img_valid, [9] stale, [8]
        //! dirty: the section 9.1 bits beside the original [7:0]; nvm_backed
        //! is LIVE evidence now, not a constant (KL_pp_shadow's banner).
        //! [22:16] the D3 terminals and both walks' causes; [23] reserved 0
        A_PP_STAT:   pp_rd_data_w = {PP_PRESENT_TAG_C, 1'b0,
                                     i_pp_restore_cause, i_pp_rs_cause,
                                     i_pp_restore_rb, i_pp_restore_closed,
                                     i_pp_nvm_verdict, i_pp_nvm_pend,
                                     i_pp_nvm_img_valid, i_pp_nvm_stale,
                                     i_pp_nvm_dirty,
                                     i_pp_nvm_blank, i_pp_nvm_backed,
                                     pp_err_r,
                                     i_pp_nvm_alarm, i_pp_restore_fail,
                                     i_pp_restore_done, i_pp_restore_busy,
                                     pp_busy_r};
        A_PP_SPADDR: pp_rd_data_w = {12'd0, pp_spaddr_r};
        A_PP_SPDATA: pp_rd_data_w = pp_sprdata_r;
        A_PP_DIAG:   pp_rd_data_w = {i_pp_tx_frames, i_pp_rx_drops,
                                     i_pp_rx_frames[7:0]};
        A_PP_NVM_SEL:  pp_rd_data_w = {26'd0, pp_nvm_sel_r};
        A_PP_NVM_DATA: pp_rd_data_w = i_pp_nvm_csr_rdata;
        A_PP_NVM_STAT: pp_rd_data_w = i_pp_nvm_csr_rdata;
        default:     pp_rd_hit_w  = 1'b0;
      endcase
    end
  end

  // ==========================================================================
  //  Read decode — LIVE registers only (status/W1C/counters/windows); every
  //  plain-RW config register reads from the shadow BRAM.
  // ==========================================================================
  logic [31:0] live_mux;
  //! the 0x800 window's word and claim (strm_read_mux below drives them),
  //! declared here ahead of read_mux, their first reader (#193)
  logic [31:0] strm_mux;
  logic        strm_hit;
  //! Reset-epoch canary (documented with epoch_cnt below, which drives it):
  //! a flop WITHOUT a reset clause, bitstream-initialised. Declared here
  //! ahead of read_mux, its first reader (#193).
  logic [7:0] rst_epoch_r = 8'd0;
  logic        live_hit;

  always_comb begin : read_mux
    logic [ADDR_WIDTH-1:0] soff;         //! STAT window offset
    logic [ADDR_WIDTH-1:0] loff;         //! LTAP RO-word offset
    logic [ADDR_WIDTH-1:0] aoff;         //! APRB RO-word offset
    live_mux = 32'h0;
    live_hit = 1'b1;
    soff = rd_addr_q - A_STATS_BASE;
    loff = rd_addr_q - A_LTAP_BASE;
    aoff = rd_addr_q - A_APRB_BASE;
    unique case (rd_addr_q)
      A_IRQ_STATUS: live_mux = irq_status;
      A_IRQ_RAW:    live_mux = irq_status;
      A_MAC_STATUS: live_mux = { 28'h0, i_full_duplex, i_speed, i_link_up };
      //! RMON lane capability mask - read this BEFORE believing a zero STAT
      A_STATS_CAP:  live_mux = i_stats_cap;
      A_PTP_TRLO:   live_mux = ptp_tod_rd[31:0];
      A_PTP_TRHI:   live_mux = ptp_tod_rd[63:32];
      //! the second PTP block (PTP1_P): live words; without it each address is
      //! served as before, by the shadow, reading 0
      A_PTP1_CTRL:  begin live_mux = PTP1_P ? {31'h0, ptp1_en} : 32'h0; live_hit = PTP1_P; end
      A_PTP1_INCR:  begin live_mux = PTP1_P ? ptp1_incr : 32'h0;        live_hit = PTP1_P; end
      A_PTP1_ADJ:   begin live_mux = PTP1_P ? ptp1_adj : 32'h0;         live_hit = PTP1_P; end
      A_PTP1_TWLO:  begin live_mux = PTP1_P ? ptp1_twlo : 32'h0;        live_hit = PTP1_P; end
      A_PTP1_TWHI:  begin live_mux = PTP1_P ? ptp1_twhi : 32'h0;        live_hit = PTP1_P; end
      A_PTP1_OFLO:  begin live_mux = PTP1_P ? ptp1_oflo : 32'h0;        live_hit = PTP1_P; end
      A_PTP1_OFHI:  begin live_mux = PTP1_P ? ptp1_ofhi : 32'h0;        live_hit = PTP1_P; end
      A_PTP1_CMD:   begin live_mux = 32'h0;                             live_hit = PTP1_P; end
      A_PTP1_TRLO:  begin live_mux = PTP1_P ? ptp1_tod_rd[31:0] : 32'h0;  live_hit = PTP1_P; end
      A_PTP1_TRHI:  begin live_mux = PTP1_P ? ptp1_tod_rd[63:32] : 32'h0; live_hit = PTP1_P; end
      //! PPS alarm (#260). [16] is the ELABORATION fact and [0] the RUNTIME
      //! one, and they are deliberately different bits: a build that pruned
      //! the comparator reads 0 in [16] no matter what software writes to
      //! [0], so "no pulses" can be diagnosed without a scope.
      A_PPS_CTRL:   live_mux = {15'h0, PPS_P, 14'h0, 1'b0, pps_ctrl[0] & PPS_P};
      //! The LIVE target, not the armed one: it advances by exactly 1e9 per
      //! pulse, so reading it twice a second apart is the drift measurement.
      //! Structural zero when the comparator was never built.
      A_PPS_RDLO:   live_mux = i_pps_target_rd_ns[31:0];
      A_PPS_RDHI:   live_mux = i_pps_target_rd_ns[63:32];
      //! Pulse width in PHC CYCLES. Seconds = this / f_PHC, and f_PHC is
      //! the period PTP_INCR already reports - no board constant is mirrored.
      A_PPS_WIDTH:  live_mux = PPS_P ? 32'(PPS_WIDTH_CYC_P) : 32'h0;
      A_ADP_STATUS: live_mux = i_adp_available_index;       // RO available_index
      //! #116: the fabric publication bank is the sole runtime owner. These
      //! legacy addresses remain mapped, but option-off reads are structural
      //! zero and writes are ignored, so software cannot forge an owner.
      A_ADP_GMLO: begin
        if (GPTP_PLANE_EN_P) live_mux = gptp_gm_rd_snap_r[31:0];
        else                 live_mux = 32'd0;
      end
      A_ADP_GMHI: begin
        if (GPTP_PLANE_EN_P) live_mux = gptp_gm_rd_snap_r[63:32];
        else                 live_mux = 32'd0;
      end
      //! The engine-owned gPTP domain. The pinned fabric engine transmits and
      //! accepts only domain 0 (802.1AS 8.1: a single domain), so in fabric
      //! mode the served domain is that engine constant on EVERY public face:
      //! this readback, o_adp_gptp_domain (ADP, GET_AVB_INFO, notifications).
      A_ADP_DOMAIN: live_mux = 32'd0;
      A_GPTP_PDELAY: begin
        if (GPTP_PLANE_EN_P) live_mux = i_gptp_pdelay_ns;
        else                 live_mux = 32'd0;
      end
      A_AS2_LO: begin
        if (GPTP_PLANE_EN_P) live_mux = gptp_parent_rd_snap_r[31:0];
        else                 live_mux = 32'd0;
      end
      A_AS2_HI: begin
        if (GPTP_PLANE_EN_P) live_mux = gptp_parent_rd_snap_r[63:32];
        else                 live_mux = 32'd0;
      end
      A_ASP_LO, A_ASP_HI: live_mux = 32'd0;
      A_GPTP_DROPW: begin
        if (GPTP_PLANE_EN_P) live_mux = {i_gptp_tap_drop, i_gptp_rx_drop};
        else                 live_mux = 32'd0;
      end
      A_GPTP_LAT: begin
        if (GPTP_PLANE_EN_P) live_mux = i_gptp_lat_ns;
        else                 live_mux = 32'd0;
      end
      A_GPTP_DROPE: begin
        if (GPTP_PLANE_EN_P) live_mux = {i_gptp_txts_lost, i_gptp_ev_drop};
        else                 live_mux = 32'd0;
      end
      A_ADP_DIAG:   live_mux = {14'd0, i_adp_depart_src, i_adp_rearm_cnt, i_adp_depart_cnt};
      //! ADP liveness in ONE read (VERSION 0x001D): sent_cnt moving = the
      //! advertiser is emitting, state[0] = the available_r that 0x668 could
      //! only describe by its absence, disc_seen vs disc_rx = whether anyone
      //! is discovering and whether they mean us.
      A_ADP_DIAG2:  live_mux = {i_adp_state, i_adp_last_msg, adp_disc_seen_cnt_r,
                                i_adp_disc_rx_cnt, i_adp_sent_cnt};
      // AECP: [16]=locked, [15:0]=cmd_count | resp_count[31:16], current_config[15:0]
      A_AECP_STAT0: live_mux = {15'd0, i_aecp_locked, i_aecp_cmd_count};
      A_AECP_STAT1: live_mux = {i_aecp_resp_count, i_aecp_current_config};
      A_ACMP_STAT:  live_mux = {i_acmp_resp_count, i_acmp_cmd_count};
      //! ETH GUARD family: truth from the flops (see is_plain_rw carve-out)
      A_PHY_RST:    live_mux = phy_rst;
      A_LINK_CTRL:  live_mux = link_ctrl;
      A_ETH_GUARD:  live_mux = {31'd0, eth_guard};
      A_ACMP_TALKER: live_mux = {28'd0, i_aaf_gate, o_acmp_lobs, i_acmp_talker_active, i_acmp_probe_armed};
      A_AAF_FRAMES: live_mux = i_aaf_frames;
      A_AAF_PAIRS:  live_mux = i_aaf_pairs;
      A_LWSRP_STATUS: live_mux = i_lwsrp_status;
      A_LWSRP_SLOPE: live_mux = i_lwsrp_slope;
      A_LWSRP_CNT:  live_mux = i_lwsrp_cnt;
      A_LWSRP_DOM:  live_mux = i_lwsrp_dom;
      A_ACMPL_STATE: live_mux = i_acmpl_state;
      A_ACMPL_TKLO: live_mux = i_acmpl_talker_lo;
      A_ACMPL_TKHI: live_mux = i_acmpl_talker_hi;
      A_ACMPL_CNT:  live_mux = i_acmpl_cnt;
      A_ACMPL_TUID: live_mux = i_acmpl_tuid;
      A_AVTPRX_STAT: live_mux = i_avtprx_stat;
      A_AVTPRX_FRX:  live_mux = i_avtprx_frx;
      A_AVTPRX_ERR:  live_mux = i_avtprx_err;
      A_PCMRX_CNT:   live_mux = i_pcmrx_cnt;
      A_PCMRX_TS:    live_mux = i_pcmrx_ts;
      A_MAAP_STAT0:  live_mux = i_maap_stat0;
      A_MAAP_STAT1:  live_mux = i_maap_stat1;
      A_I2SPB_STAT:  live_mux = i_i2spb_stat;
      A_I2SPB_TRIM:  live_mux = i_i2spb_trim;
      A_ACMPL_DBG:  live_mux = i_acmpl_dbg;
      A_AVTPRX_TSD: live_mux = i_avtprx_tsd;
      A_RST_EPOCH:  live_mux = {24'd0, rst_epoch_r};
      A_CRF_CTRL:   live_mux = {i_crf_locked, 30'd0, crf_ctrl[0]};
      A_CRF_DELTA:  live_mux = i_crf_delta;
      A_CRF_RATE:   live_mux = i_crf_rate;
      A_CRF_STATUS: live_mux = i_crf_status;
      //! RW bits verbatim in [1:0], live class-A status above them
      A_CRFT_CTRL:  live_mux = {i_crft_stat[31:2], crft_ctrl[1:0]};
      //! E3 journal ingest: CTRL reads the verdict summary bits, STAT the
      //! engine's whole live word, SEQ the accepted-image watermark; DATA
      //! is write-only and falls through to 0
      A_JNL_CTRL:   live_mux = {i_jnl_stat[31:30], 30'd0};
      A_JNL_STAT:   live_mux = i_jnl_stat;
      A_JNL_SEQ:    live_mux = i_jnl_seq;
      //! E4 AEM patch: CTRL reads the engine's whole live status word;
      //! SEL/FIELD/DATA are write-only and fall through to 0
      A_AEMP_CTRL:  live_mux = i_aemp_stat;
      A_CRFT_COUNT: live_mux = i_crft_count;
      A_BDBG0:      live_mux = i_bdbg0;
      A_BDBG1:      live_mux = i_bdbg1;
      A_BDBG2:      live_mux = i_bdbg2;
      A_LINKG_STAT: live_mux = i_linkg_stat;
      A_CLKV_CTRL:  live_mux = 32'd0;       //! inert compatibility address
      A_CLKV_STAT:  live_mux = i_clkv_stat;
      A_CLKV_TUCNT: live_mux = i_clkv_tucnt;
      A_TXARB_DIAG: live_mux = i_txarb_diag;
      A_MCSRV_STAT: live_mux = i_mcsrv_stat;
      A_MCSRV_CTRL: live_mux = mcsrv_ctrl;
      //! junction slip counters: live, free-running from reset
      A_SLIP_LB:    live_mux = i_slip_lb;
      A_SLIP_TDM:   live_mux = i_slip_tdm;
      A_AAFM_STAT:  live_mux = i_aafm_stat;
      A_AAFM_RATE:  live_mux = i_aafm_rate;
      A_RENDER_STAT: begin
        live_mux = 32'd0;
        for (int unsigned s = 0; s < N_LISTENERS_P; s++) begin
          if (!strm_dir_r && (32'(strm_idx_r) == s))
            live_mux = i_render_status[s*32 +: 32];
        end
      end
      //! LTAP_CTRL: module status ({stage,active}) with enable OR-ed into [1]
      A_LTAP_CTRL:  live_mux = i_ltap_status | {30'd0, ltap_en_r, 1'b0};
      A_CHMAP_CTRL: live_mux = chmap_ctrl;
      A_CHMAP_SEL:  live_mux = chmap_sel;
      A_CHMAP_WORD: live_mux = {16'd0, chmap_word[15:0]};
      A_CHMAP_STAT: live_mux = {8'd0, chmap_refused, chmap_commits};
      //! map-RAM readback: status word (tagged, so 0 = "no such register")
      //! and the latched map word (POISON while there is no measurement).
      //! Both are explicit case arms, so they take priority over the
      //! reserved-chmap-words-read-0 branch in the default below.
      A_CHMAP_SNAP: live_mux = chmap_snap_rd_w;
      A_CHMAP_LOOP: live_mux = chmap_loop_rd_w;
      A_I2SPB_DBG:  live_mux = i_i2spb_dbg;
      //! CTLR_DIAG (RO 0x6F4): STRUCTURAL ZERO (#548).
      //! Reads 0 because the local counter source was deleted.
      //! The processor owns the departing-controller monitor (Milan 5.4.5.3)
      //! but exports no replacement count. The address is kept for the ABI.
      //! Zero is no measurement.
      A_CTLR_DIAG:  live_mux = i_ctlr_diag;
      //! E1 commit readback: {busy, done, 20'0, status, 4'0, idx}
      A_REST_CMD:   live_mux = {rest_pend_r, rest_done_r, 20'd0,
                                rest_stat_r, 4'd0, rest_idx_r};
      //! Selected-owner generation and path length. With no fabric owner the
      //! public path is empty and the status word is zero.
      A_ASP_CMD:    live_mux = {24'd0, o_asp_gen, o_asp_count};
      default: begin
        if (rd_addr_q >= A_STATS_BASE && rd_addr_q < A_STATS_END)
          live_mux = stat_snap[soff[2 +: 4]];
        else if (rd_addr_q >= A_LTAP_BASE && rd_addr_q < A_LTAP_END)
          live_mux = i_ltap_regs[32*32'(loff[5:2]) +: 32];  //! 16 packed RO words
        else if (rd_addr_q >= A_APRB_BASE && rd_addr_q < A_APRB_END)
          live_mux = i_aprb_regs[32*32'(aoff[4:2]) +: 32];  //! 5 packed RO words
        else if (rd_addr_q >= A_RSVD_GAP_BASE
                 && rd_addr_q < A_RSVD_GAP_END)
          live_mux = 32'd0;
        else if (rd_addr_q >= A_CHMAP_CTRL &&
                 rd_addr_q <  A_CHMAP_CTRL + 16'h40)
          live_mux = 32'h0;               //! reserved chmap words read 0 (never shadow)
        else if (strm_hit)
          //! the 0x800 window (0x800-0x86F) is ONE range of this tree: its
          //! own tree (strm_read_mux) selects the word, and this leaf lands
          //! it in the same stage-1 register (lane M5 of #640)
          live_mux = strm_mux;
        else
          live_hit = 1'b0;                //! -> shadow (or 0 above the window)
      end
    endcase
    //! The PP window (0x920-0x930) sits INSIDE the chmap 0x900-0x93F carve-out
    //! above, whose reserved arm answers 0 — so this override must come AFTER
    //! the case, not inside it, or every shadow-plane read is a structural
    //! zero indistinguishable from "plane absent". Folds to nothing when
    //! the PP window (pp_rd_hit_w).
    if (pp_rd_hit_w) begin
      live_mux = pp_rd_data_w;
      live_hit = 1'b1;
    end
  end

  // ==========================================================================
  //  P11 indexed per-stream window read view (fast words). Engine port-B
  //  backed words (CTRL/FMT listener side; CTRL/DMAC extra talker contexts)
  //  come through strm_slow_rd_S instead; STATE/CNT0..9/PDUS are served from
  //  the SNAP shadow (the one permitted shadow block); SID/DMAC (listener)
  //  from the ACMP tbl snapshot, SRP from the lwSRP ctx snapshot. Index 0
  //  words with a flat-register twin are HARD ALIASES of those registers.
  // ==========================================================================
  //! station MAC in wire order (first wire byte in [47:40]) — the talker
  //! stream_id derivation {mac, uid = 0} the fabric uses everywhere
  wire [47:0] mac_wire_w = {mac_alo[7:0], mac_alo[15:8], mac_alo[23:16],
                            mac_alo[31:24], mac_ahi[7:0], mac_ahi[15:8]};
  //! (strm_mux and strm_hit are declared with live_mux, above read_mux)
  //! listener idx 0 addresses the DEDICATED sink-0 row when this build has
  //! one (SRP_LSN0_ROW_P != 0) - the row-0 legacy pair keeps the talker-0
  //! side, so talker-dir idx 0 stays excluded (flat CSRs serve it).
  //! Declared here ahead of strm_read_mux, its first reader (#193); the
  //! lwSRP ctx master that consumes it alongside is further down.
  wire       srp_idx0_ls_w = strm_lsn0_r && (SRP_LSN0_ROW_P != 0);
  always_comb begin : strm_read_mux
    logic [ADDR_WIDTH-1:0] coff;         //! CNT word offset
    coff     = rd_addr_q - A_STRMW_CNT0;
    strm_hit = (rd_addr_q >= A_STRM_SEL) && (rd_addr_q < A_STRMW_END);
    strm_mux = 32'h0;
    if (rd_addr_q == A_STRM_SEL)
      strm_mux = {23'd0, strm_dir_r, 4'd0, strm_idx_r};
    else if (rd_addr_q == A_STRM_SNAP)
      strm_mux = {31'd0, snap_busy_r};
    else if (win_in_range_w) begin       //! out-of-range idx: reads 0
      case (rd_addr_q)
        A_STRMW_CTRL:
          if (strm_dir_r && strm_idx_r == 4'd0)
            strm_mux = {31'd0, aaf_ctrl[0]};              // = AAF_CTRL[0]
        A_STRMW_SID_LO:
          strm_mux = !strm_dir_r
              ? (acmp_fresh_r ? acmp_sid_q_r[31:0] : 32'd0)
              : (strm_idx_r == 4'd0 ? {mac_wire_w[15:0], 16'd0}
                 : (srp_fresh_r ? i_srp_ctx_rd_sid[31:0] : 32'd0));
        A_STRMW_SID_HI:
          strm_mux = !strm_dir_r
              ? (acmp_fresh_r ? acmp_sid_q_r[63:32] : 32'd0)
              : (strm_idx_r == 4'd0 ? mac_wire_w[47:16]
                 : (srp_fresh_r ? i_srp_ctx_rd_sid[63:32] : 32'd0));
        A_STRMW_DMAC_LO:
          if (!strm_dir_r)
            strm_mux = acmp_fresh_r ? acmp_dmac_q_r[31:0] : 32'd0;
          else if (strm_idx_r == 4'd0)
            strm_mux = aaf_dmlo;                          // = AAF_DMLO
        A_STRMW_DMAC_HI:
          if (!strm_dir_r)
            strm_mux = acmp_fresh_r ? {16'd0, acmp_dmac_q_r[47:32]} : 32'd0;
          else if (strm_idx_r == 4'd0)
            strm_mux = {16'd0, aaf_dmhi[15:0]};           // = AAF_DMHI[15:0]
        A_STRMW_STATE: strm_mux = snap_shadow_r[0];
        A_STRMW_PDUS:  strm_mux = snap_shadow_r[11];
        //! talker-side FMT is AECP-owned - POISON (not zero) marks the word
        //! as not-backed-at-this-dir (2026-07-26 rule; listener FMT is a
        //! slow engine read and never reaches this arm)
        A_STRMW_FMT_LO, A_STRMW_FMT_HI:
          if (strm_dir_r) strm_mux = 32'hDEAD_DEAD;
        A_STRMW_SRP:
          //! the idx-0 hard alias of 0x694 yields to the [9] listener-0 row
          //! select, which reads the DEDICATED row through the poll engine
          //! like any extension row
          strm_mux = ((strm_idx_r == 4'd0) && !srp_idx0_ls_w)
                     ? i_lwsrp_status                        // = 0x694
                     : (srp_fresh_r ? {16'd0, i_srp_ctx_rd_stat} : 32'd0);
        //! E2: the remaining persisted binding fields (5.5.2.4/5.5.3.5.3),
        //! listener contexts only — talker dir reads 0
        A_STRMW_CTLR_LO:
          strm_mux = !strm_dir_r
              ? (acmp_fresh_r ? acmp_ctlr_q_r[31:0] : 32'd0)
              : 32'hDEAD_DEAD;           //! talker dir: not backed - POISON
        A_STRMW_CTLR_HI:
          strm_mux = !strm_dir_r
              ? (acmp_fresh_r ? acmp_ctlr_q_r[63:32] : 32'd0)
              : 32'hDEAD_DEAD;
        A_STRMW_BIND:
          strm_mux = !strm_dir_r
              ? (acmp_fresh_r ? {acmp_flags_q_r, acmp_tuid_q_r} : 32'd0)
              : 32'hDEAD_DEAD;
        default:
          if (rd_addr_q >= A_STRMW_CNT0 && rd_addr_q < A_STRMW_CNT_END)
            //! the stored word with its kind applied (see snap_kind_r)
            unique case (snap_kind_r[1 + 32'(coff[5:2])])
              SK_RAW_C:    strm_mux = snap_shadow_r[1 + 32'(coff[5:2])];
              SK_POISON_C: strm_mux = 32'hDEAD_DEAD;
              default:     strm_mux = 32'h0;
            endcase
          else if (rd_addr_q == ADDR_WIDTH'('h86C))
            strm_mux = 32'hDEAD_DEAD;    //! window hole: POISON, not zero
      endcase
    end
  end

  //! Register read data one cycle after the AR handshake (BRAM latency);
  //! RDATA is held stable while RVALID is asserted. Slow (engine port-B)
  //! window reads latch on the fetch-done beat instead.
  //! reads at/above 0x800 return 0 unless a mapped block claims them: the
  //! 0x800 stream window (strm_hit, priority above) or the servo word at
  //! 0x8F8 (2026-07-23: this term was missing, so A_MCSRV_STAT read 0 on
  //! EVERY build while the servo ran fine - caught by the [SERVO] dp-TB leg)
  wire rd_in_window = ~|rd_addr_q[ADDR_WIDTH-1:11] ||
                      (rd_addr_q == A_MCSRV_STAT) ||
                      (rd_addr_q == A_MCSRV_CTRL) ||
                      //! item-11 LTAP group (CTRL 0x870 + 16 RO words) lives
                      //! >=0x800, so it needs the same carve-out as the servo
                      ((rd_addr_q >= A_LTAP_CTRL) && (rd_addr_q < A_LTAP_END)) ||
                      //! parser-probe group 0x8B4-0x8C4, same carve-out
                      ((rd_addr_q >= A_APRB_BASE) && (rd_addr_q < A_APRB_END)) ||
                      //! reserved inert gap 0x8C8-0x8D0 reads zero
                      ((rd_addr_q >= A_RSVD_GAP_BASE)
                       && (rd_addr_q < A_RSVD_GAP_END)) ||
                      //! slip counter pair 0x8D4/0x8D8, same carve-out
                      (rd_addr_q == A_SLIP_LB) ||
                      (rd_addr_q == A_SLIP_TDM) ||
                      (rd_addr_q == A_RENDER_STAT) ||
                      //! AAF clock meter pair 0x8E0/0x8E4, same carve-out
                      (rd_addr_q == A_AAFM_STAT) ||
                      (rd_addr_q == A_AAFM_RATE) ||
                      //! chmap 0x900-0x93F window (else the 0x8F8 dead-read trap)
                      (rd_addr_q >= A_CHMAP_CTRL &&
                       rd_addr_q <  A_CHMAP_CTRL + 16'h40);
  //! Stage 1 of the shadow word (lane M5 of #640): the block RAM's output
  //! register, zeroed unless the shadow serves this read - rd_in_window
  //! holds and no live arm, range or the window claims it. That was the old
  //! four-way select's shadow arm; the reset is synchronous, so the RAM
  //! absorbs it.
  wire shadow_rd_w = rd_in_window && !live_hit;
  always_ff @(posedge aclk) begin : shadow_out_reg
    if (!aresetn || (rd_pend && !shadow_rd_w))
      shadow_qq <= 32'h0;
    else if (rd_pend)
      shadow_qq <= shadow_q;
  end : shadow_out_reg

  always_ff @(posedge aclk) begin : read_data_reg
    if (!aresetn) begin
      r_data     <= 32'h0;
      live_mux_q <= 32'h0;
    end else begin
      //! stage 1: the wide case trees terminate HERE (their whole cost).
      //! live_mux reads 0 wherever live_hit is 0. The old select's order
      //! still gates it: the 0x800 window answers first, then an address
      //! outside rd_in_window reads 0. Every other live address at or above
      //! 0x800 is in that list today, and a live arm added there without a
      //! term still reads 0 (the 0x8F8 dead-read trap that milan_dp_mclk's
      //! read-window control plants).
      if (rd_pend)
        live_mux_q <= (strm_hit || rd_in_window) ? live_mux : 32'h0;
      //! stage 2: an OR of two registered words, at most one of them
      //! nonzero - shallow by construction, whatever the map grows to
      if (rd_pend2)
        r_data <= live_mux_q | shadow_qq;
      else if (rds_done_w)
        r_data <= rds_dir_r ? i_tctx_rd_data : i_lctx_rd_data;
    end
  end

  // ==========================================================================
  //  Output wiring (register fields -> flat config ports)
  // ==========================================================================
  assign o_mac_tx_en    = mac_ctrl[0];
  assign o_mac_rx_en    = mac_ctrl[1];
  assign o_mac_promisc  = mac_ctrl[2];
  assign o_mac_allmulti = mac_ctrl[3];
  //! REQ-MAC-03: the link rate now FOLLOWS the MAC's reported speed by default.
  //! It used to be MAC_CTRL[4] alone, whose reset is 1 - so on a 100 Mb/s port
  //! (the Arty MII DP83848, i_speed = 01) every is_1g consumer believed it was
  //! on a gigabit link until software wrote the register. That is not cosmetic:
  //! `is_1g` sets the lwSRP bandwidth gate's admission limit (750 Mb/s vs
  //! 75 Mb/s) and the CBS sendSlope denominator, so a 100 Mb/s port was
  //! admitting reservations against a 10x-too-large budget and computing
  //! sendSlope against the wrong line rate. MAC_CTRL[5] = speed_manual keeps
  //! the old behaviour available (1 = use MAC_CTRL[4] verbatim); reset 0 =
  //! follow the PHY/MAC. i_speed is already the CDC-synced value that
  //! MAC_STATUS reports, so the register and the datapath can no longer
  //! disagree about the link rate.
  assign o_mac_is_1g    = mac_ctrl[5] ? mac_ctrl[4] : (i_speed == 2'd2);
  assign o_mac_ifg      = mac_ifg[7:0];
  assign o_mac_addr     = {mac_ahi[15:0], mac_alo};
  assign o_mc_hash      = {mc_hi, mc_lo};
  assign o_phy_reset_n  = phy_rst[0];

  assign o_stats_snapshot = stats_snap_p;
  assign o_stats_reset    = stats_rst_p;

  assign o_ptp_enable       = ptp_ctrl[0];
  assign o_ptp_incr         = ptp_incr;
  assign o_ptp_adj          = ptp_adj;
  assign o_ptp_tod_wr       = {ptp_twhi, ptp_twlo};
  assign o_ptp_offset       = {ptp_ofhi, ptp_oflo};
  assign o_ptp_cmd_load     = ptp_load_p;
  assign o_ptp_cmd_adjust   = ptp_adj_p;
  assign o_ptp_cmd_snapshot = ptp_snap_p;

  //! PPS alarm face. The enable is ANDed with the elaboration parameter so an
  //! option-off build cannot be talked into driving a comparator it does not
  //! have, and the CSR's own readback above reports the same AND.
  assign o_pps_enable       = pps_ctrl[0] & PPS_P;
  //! the second PTP block's controls (PTP1_P): constant 0 without it
  assign o_ptp1_enable       = ptp1_en & PTP1_P;
  assign o_ptp1_incr         = PTP1_P ? ptp1_incr : 32'h0;
  assign o_ptp1_adj          = PTP1_P ? ptp1_adj : 32'h0;
  assign o_ptp1_tod_wr       = PTP1_P ? {ptp1_twhi, ptp1_twlo} : 64'h0;
  assign o_ptp1_offset       = PTP1_P ? {ptp1_ofhi, ptp1_oflo} : 64'h0;
  assign o_ptp1_cmd_load     = ptp1_load_p & PTP1_P;
  assign o_ptp1_cmd_adjust   = ptp1_adj_p & PTP1_P;
  assign o_ptp1_cmd_snapshot = ptp1_snap_p & PTP1_P;
  assign o_pps_target_ns       = {pps_tghi, pps_tglo};
  assign o_pps_arm          = pps_arm_p;

  assign o_aaf_enable          = aaf_ctrl[0];
  assign o_aaf_bypass          = aaf_ctrl[1];
  assign o_acmp_lobs           = acmp_lobs[0];
  assign o_tone_enable      = tone_ctrl[0];
  assign o_mcsrv_ps_invert  = mcsrv_ctrl[0];
  assign o_mcsrv_auto_repair = mcsrv_ctrl[1];
  assign o_ltap_en          = ltap_en_r;
  assign o_ltap_clr         = ltap_clr_p;
  assign o_chmap_enable   = chmap_ctrl[0];
  assign o_chmap_wr_en    = chmap_wr_p;
  assign o_chmap_wr_side  = chmap_sel[8];
  assign o_chmap_wr_addr  = chmap_sel[5:0];
  assign o_chmap_wr_data  = chmap_word[15:0];

  // ==========================================================================
  //  chmap map-RAM READBACK (CHMAP_SNAP 0x910 / CHMAP_LOOP 0x914)
  //
  //  WHY THIS EXISTS. CHMAP_WORD 0x908 reads back this block's OWN SHADOW of
  //  the last word software wrote. It has never been able to say what the map
  //  RAM holds, and until now nothing could: milan_datapath tied both RAMs'
  //  read ports off (map_rd_en_i = 1'b0, map_rd_data_o unconnected), so the
  //  AEM projector could rewrite the render map underneath software and the
  //  0x908 readback would not move, and a CAPTURE slot that is mapped but has
  //  never been fed emits 24'd0 - bit-identical to a working-and-quiet slot.
  //  That is the structural zero methodology R5 forbids, and it is why a
  //  mis-wired loopback on a board with no audio pins could only be guessed
  //  at from "frames counting but payload all zeros".
  //
  //  ORACLE: the fabric. The value reported here is the word the map RAM
  //  returned on its read port, or nothing at all - never a reconstruction.
  //
  //  DISCIPLINE: CHMAP_SEL 0x904 -> W1S CHMAP_SNAP 0x910 -> poll
  //  CHMAP_SNAP[0] busy -> read CHMAP_LOOP 0x914. That is the 0x800 window's
  //  SEL/SNAP/poll/read shape, deliberately, with its one trap fixed: the
  //  0x800 window's data words read ZERO before their SNAP is armed, which
  //  is indistinguishable from a dead block. CHMAP_LOOP reads
  //  0xDEADDEAD (the house not-a-measurement sentinel) whenever there is no
  //  completed snapshot behind it - un-armed, timed out, or refused.
  //
  //  ACCOUNTABILITY: CHMAP_RDBK_P is a DECLARATION by the instantiator and
  //  the watchdog is what holds it to the wire. Declared-absent -> the arm
  //  is refused outright (CHMAP_SNAP[3] unsup) and no request is issued.
  //  Declared-present but silent -> CHMAP_SNAP[2] timeout after
  //  CHMAP_RD_WDOG_C clocks, and the data word stays POISON. In neither case
  //  does a zero appear that software could mistake for a map entry.
  // ==========================================================================
  wire cmrd_go_w  = wr_fire && (wr_addr == A_CHMAP_SNAP) && s_axi_wdata[0] &&
                    !cmrd_busy_r;
  wire cmrd_cap_w = CHMAP_RDBK_C[chmap_sel[8]];  //! this side's port is wired

  always_ff @(posedge aclk) begin : chmap_rd_S
    if (!aresetn) begin
      cmrd_busy_r  <= 1'b0; cmrd_flush_r <= 1'b0; cmrd_valid_r <= 1'b0;
      cmrd_to_r    <= 1'b0; cmrd_unsup_r <= 1'b0; cmrd_armed_r <= 1'b0;
      cmrd_side_r  <= 1'b0; cmrd_addr_r  <= 6'd0; cmrd_data_r  <= 16'h0;
      cmrd_wd_r    <= 4'd0;
    end else if (cmrd_go_w) begin
      //! a new arm clears the PREVIOUS verdict: a stale valid must never be
      //! read as this snapshot's answer
      cmrd_armed_r <= 1'b1;
      cmrd_valid_r <= 1'b0;
      cmrd_to_r    <= 1'b0;
      cmrd_side_r  <= chmap_sel[8];
      cmrd_addr_r  <= chmap_sel[5:0];
      cmrd_unsup_r <= !cmrd_cap_w;
      if (cmrd_cap_w) begin
        cmrd_busy_r  <= 1'b1;
        cmrd_flush_r <= 1'b1;          //! ignore a valid in flight for the last request
        cmrd_wd_r    <= CHMAP_RD_WDOG_C;
      end
    end else if (cmrd_busy_r) begin
      if (cmrd_flush_r) begin
        cmrd_flush_r <= 1'b0;
        cmrd_wd_r    <= cmrd_wd_r - 4'd1;
      end else if (i_chmap_rd_valid) begin
        cmrd_data_r  <= i_chmap_rd_data;   //! the fabric's word, verbatim
        cmrd_valid_r <= 1'b1;
        cmrd_busy_r  <= 1'b0;
      end else if (cmrd_wd_r == 4'd0) begin
        //! declared but never answered: report it, do NOT latch the bus
        cmrd_to_r   <= 1'b1;
        cmrd_busy_r <= 1'b0;
      end else begin
        cmrd_wd_r <= cmrd_wd_r - 4'd1;
      end
    end
  end : chmap_rd_S

  assign o_chmap_rd_en   = cmrd_busy_r;
  assign o_chmap_rd_side = cmrd_side_r;
  assign o_chmap_rd_addr = cmrd_addr_r;

  assign o_i2spb_clr_under  = i2spb_clru_p;
  assign o_i2spb_clr_over   = i2spb_clro_p;
  assign o_tone_att         = tone_ctrl[3:1];
  //! Reset-epoch canary: counts datapath reset RELEASES in flops WITHOUT a
  //! reset clause (bitstream-init 0, survive axis resets). Software compares
  //! epochs to detect hidden fabric resets that the config shadow masks
  //! (the 2026-07-19 link-bounce forensics: CSR reads lied after a reset).
  //! rst_epoch_r is declared above read_mux, its first reader (#193)
  //! RESET-LESS BY CONSTRUCTION, and `always_ff` keeps it that way. The block
  //! has no reset clause on purpose - these two flops carry their bitstream
  //! init across every axis reset, which is the only reason the epoch can
  //! count resets at all. `always_ff` states the sequential intent and asks
  //! the tools to enforce a single driver; it does NOT add a reset, and one
  //! must never be added here (the reset_less rule in CONTRIBUTING.md).
  logic     rstn_seen_r = 1'b0;
  always_ff @(posedge aclk) begin : epoch_cnt
    rstn_seen_r <= aresetn;
    if (aresetn && !rstn_seen_r) rst_epoch_r <= rst_epoch_r + 8'd1;
  end : epoch_cnt

  //! ENTITY_DISCOVER witness counter (A_ADP_DIAG2[23:16]). The pulse arrives
  //! from KL_aecp_ingress in THIS clock (aclk == the datapath axis_clk in both
  //! integration - milan_datapath wires .aclk(axis_clk), so no
  //! CDC. It counts every ADP ENTITY_DISCOVER on the wire including the ones
  //! aimed at other entities, which is what makes "nobody is discovering"
  //! readable instead of inferable. Wraps at 256, like every other DIAG lane.
  always_ff @(posedge aclk) begin : adp_disc_seen_cnt
    if (!aresetn) adp_disc_seen_cnt_r <= 8'd0;
    else if (i_adp_disc_seen_p) adp_disc_seen_cnt_r <= adp_disc_seen_cnt_r + 8'd1;
  end : adp_disc_seen_cnt

  //! entity_name8: byte k of the name = the k-th ASCII char; the AEM store
  //! picks big-endian (byte 0 first), so map LO[7:0]=char0 .. HI[31:24]=char7
  assign o_entity_name8     = {ent_name_lo[7:0],  ent_name_lo[15:8],
                               ent_name_lo[23:16], ent_name_lo[31:24],
                               ent_name_hi[7:0],  ent_name_hi[15:8],
                               ent_name_hi[23:16], ent_name_hi[31:24]};
  assign o_lpf_enable       = lpf_ctrl[0];
  assign o_crf_en           = crf_ctrl[0];
  assign o_crf_sid          = {crf_sidhi, crf_sidlo};
  assign o_crft_en          = crft_ctrl[0];
  assign o_crft_class_a     = crft_ctrl[1];
  assign o_crft_sid         = {crft_sidhi, crft_sidlo};
  assign o_crft_dest_mac    = {crft_dmhi[15:0], crft_dmlo};
  //! Selected-owner PathTrace tail, flattened slot 1 first. Without the
  //! fabric engine there is no path owner; legacy writes remain inert.
  assign o_asp_path  = GPTP_PLANE_EN_P ? i_gptp_asp_path  : '0;
  assign o_asp_count = GPTP_PLANE_EN_P ? i_gptp_asp_count : 4'd0;
  assign o_asp_gen   = GPTP_PLANE_EN_P ? i_gptp_asp_gen   : 4'd0;
  assign o_sw_link          = link_ctrl[0];
  assign o_mac_reinit       = link_ctrl[1];
  assign o_linkg_dis        = link_ctrl[2];
  assign o_linkg_freeze     = link_ctrl[3];
  assign o_maap_enable      = maap_ctrl[0];
  assign o_maap_seed_valid  = maap_ctrl[1];
  assign o_maap_count       = maap_ctrl[15:8];
  assign o_maap_seed_offset = maap_ctrl[31:16];

  assign o_lwsrp_enable        = lwsrp_ctrl[0];
  assign o_lwsrp_talker_en     = lwsrp_ctrl[1];
  //! [5] declare-always bypass, reset 0 (the generated LWSRP_CTRL_RST_C
  //! never sets it): Milan 4.3.3.1 conditions the TalkerAdvertise on a
  //! PROBE_TX within 15 s or a registered Listener attribute; this bit is
  //! the bring-up escape back to the pre-gate always-declare posture
  assign o_lwsrp_decl_bypass   = lwsrp_ctrl[5];
  assign o_lwsrp_vid           = lwsrp_vid[11:0];
  assign o_lwsrp_dest_mac      = {lwsrp_dmhi[15:0], lwsrp_dmlo};
  assign o_lwsrp_max_frame     = lwsrp_tspec[15:0];
  assign o_lwsrp_interval      = lwsrp_tspec[31:16];
  assign o_lwsrp_latency       = lwsrp_lat;
  assign o_aaf_vid             = aaf_ctrl[27:16];
  assign o_aaf_dest_mac        = {aaf_dmhi[15:0], aaf_dmlo};
  assign o_adp_enable          = adp_ctrl[0];
  assign o_adp_valid_time      = adp_ctrl[12:8];
  assign o_adp_entity_id       = {adp_eidhi, adp_eidlo};
  assign o_adp_entity_model_id = {adp_midhi, adp_midlo};
  assign o_adp_entity_caps     = adp_ecaps;
  assign o_adp_talker_sources  = ADP_TALK_C[15:0];
  assign o_adp_talker_caps     = ADP_TALK_C[31:16];
  assign o_adp_listener_sinks  = ADP_LIST_C[15:0];
  assign o_adp_listener_caps   = ADP_LIST_C[31:16];
  assign o_adp_controller_caps = adp_ccaps;
  //! The engine speaks domain 0; option-off has no publication owner.
  assign o_adp_gptp_domain     = 8'd0;
  assign o_adp_current_config  = adp_idx0[15:0];
  assign o_adp_identify_index  = adp_idx0[31:16];
  assign o_adp_interface_index = adp_idx1[15:0];
  assign o_adp_association_id  = {adp_ashi, adp_aslo};
  assign o_adp_advertise_p     = adp_adv_p;
  assign o_adp_depart_p        = adp_dep_p;

  assign o_tcam_default_pass = tcam_ctrl[0];
  //! REQ-MAC-02: reset 0 (tcam_ctrl reset 0x1) so the RX path keeps the legacy
  //! blanket default_pass miss policy until software arms the address filter.
  assign o_tcam_addr_filt_en = tcam_ctrl[1];
  assign o_tcam_wr_en        = tcam_wr_p;
  assign o_tcam_wr_index     = tcam_wr_index;
  assign o_tcam_wr_valid     = tcam_wr_valid_r;
  assign o_tcam_wr_key       = {tcam_khi[15:0], tcam_klo};
  assign o_tcam_wr_mask      = {tcam_mhi[15:0], tcam_mlo};
  assign o_tcam_wr_action    = tcam_act[7:0];

  // ==========================================================================
  //  P11 indexed per-stream window engines (docs/reference/REGISTER_MAP.md)
  // ==========================================================================
  localparam logic [2:0] SN_IDLE_C = 3'd0, SN_DONE_C = 3'd1, SN_WAIT_C = 3'd2,
                         SN_ARM_C  = 3'd3, SN_FETCH_C = 3'd4;

  wire snap_go_w  = wr_fire && (wr_addr == A_STRM_SNAP) && s_axi_wdata[0] &&
                    !snap_busy_r;
  wire sel_wr_w   = wr_fire && (wr_addr == A_STRM_SEL);
  //! low 9 bits of the selected stream's SRP status word = the STATE[27:19]
  //! SRP summary (single documented rule for both the flat and ctx sources)
  wire [8:0] snap_srp9_w = (snap_idx_r == 4'd0) ? i_lwsrp_status[8:0]
                         : (srp_fresh_r ? i_srp_ctx_rd_stat[8:0] : 9'd0);

  //! SNAP: one coherent latch of {STATE, CNT0..9, PDUS} for the selection.
  //! Index 0 latches the flat-register hard aliases in a single cycle
  //! (coherent by construction); extra contexts run the engine-arbitrated
  //! port-B burst — the engine freezes the stream's words while snap_ok
  //! answers snap_req, which IS the [M-5.4.2.25] GET_COUNTERS atomicity.
  always_ff @(posedge aclk) begin : strm_snap_S
    if (!aresetn) begin
      snap_busy_r <= 1'b0; snap_st_r <= SN_IDLE_C;
      snap_dir_r  <= 1'b0; snap_idx_r <= 4'd0;
      snap_wi_r   <= 4'd0; snap_cyc_r <= 2'd0; snap_word_r <= 5'd0;
      snap_req_r  <= 1'b0; snap_rden_r <= 1'b0; snap_m8_r <= 32'h0;
      for (int w = 0; w < 12; w++) snap_shadow_r[w] <= 32'h0;
      for (int w = 0; w < 12; w++) snap_kind_r[w] <= SK_ZERO_C;
    end else begin
      unique case (snap_st_r)
        SN_IDLE_C: if (snap_go_w) begin
          snap_busy_r <= 1'b1;
          snap_dir_r  <= strm_dir_r;
          snap_idx_r  <= strm_idx_r;
          if (!win_in_range_w) begin     //! out-of-range: shadow zeros
            snap_shadow_r[0]  <= 32'h0;
            snap_shadow_r[11] <= 32'h0;
            for (int w = 1; w < 11; w++) snap_kind_r[w] <= SK_ZERO_C;
            snap_st_r <= SN_DONE_C;
          end else if (strm_idx_r == 4'd0) begin
            //! index 0 = flat hard alias, Table 7-157 offset order. STATE
            //! is still assembled from the flat status registers; the ten
            //! CNT words come from the monitor's full-width counters
            //! (i_avtprx_cnt10) - see the port doc.
            //! CNT0..9 = the FULL 32-bit counters (2026-07-26). They used
            //! to be re-derived from the packed 0x6B8/0x6C0 views, so the
            //! window inherited their 8/16-bit truncation and there was NO
            //! full-width path anywhere - the flat views' documented
            //! "read the window for the real number" was not true. MEDIA_
            //! RESET / LATE / EARLY_TIMESTAMP were hard 0 here while the
            //! monitor had been counting them all along.
            //! Both directions latch them in this one cycle; the talker's
            //! kind below is what makes them read POISON.
            for (int w = 0; w < 10; w++)
              snap_shadow_r[1+w] <= i_avtprx_cnt10[w*32 +: 32];
            if (!strm_dir_r) begin
              snap_shadow_r[0]  <= {4'd0, i_lwsrp_status[8:0], 8'd0,
                                    i_avtprx_stat[0],
                                    i_acmpl_state[12:8], i_acmpl_state[14:13],
                                    i_acmpl_state[2:0]};
              for (int w = 1; w < 11; w++) snap_kind_r[w] <= SK_RAW_C;
              snap_shadow_r[11] <= i_pcmrx_cnt;                   // = 0x6C4
            end else begin
              snap_shadow_r[0] <= {4'd0, i_lwsrp_status[8:0], 15'd0,
                                   i_aaf_gate, acmp_lobs[0],
                                   i_acmp_talker_active, i_acmp_probe_armed};
              //! talker CNT words don't exist (no Table 7-157 block):
              //! POISON, not zero, so software can discriminate
              //! "not-backed-here" from a true zero count (2026-07-26)
              for (int w = 1; w < 11; w++) snap_kind_r[w] <= SK_POISON_C;
              snap_shadow_r[11] <= i_aaf_frames;                  // = 0x660
            end
            snap_st_r <= SN_DONE_C;
          end else begin
            //! talker contexts have no Table 7-157 block: pre-POISON CNT
            //! (0xDEADDEAD = not-backed-at-this-index, 2026-07-26 rule)
            if (strm_dir_r)
              for (int w = 1; w < 11; w++) snap_kind_r[w] <= SK_POISON_C;
            snap_st_r <= SN_WAIT_C;
          end
        end
        SN_DONE_C: begin
          snap_busy_r <= 1'b0;
          snap_st_r   <= SN_IDLE_C;
        end
        SN_WAIT_C: if (!rds_busy_r) begin  //! yield the port to a read in flight
          snap_req_r <= 1'b1;
          snap_st_r  <= SN_ARM_C;
        end
        SN_ARM_C: if (snap_dir_r ? i_tctx_snap_ok : i_lctx_snap_ok) begin
          snap_rden_r <= 1'b1;
          snap_wi_r   <= 4'd0;
          snap_cyc_r  <= 2'd3;
          snap_word_r <= snap_dir_r ? 5'd5 : 5'd8;  //! TCTX w5 / LCTX w8 first
          snap_st_r   <= SN_FETCH_C;
        end
        SN_FETCH_C: begin
          //! per-word: 4-cycle flush window, then complete on the engine's
          //! rd_valid (P12 valid-driven contract; tied-1 = P11 timing)
          if (snap_cyc_r != 2'd0) snap_cyc_r <= snap_cyc_r - 2'd1;
          else if (!(snap_dir_r ? i_tctx_rd_valid : i_lctx_rd_valid)) begin
            //! engine busy: hold rd_en/addr, wait for its idle slot
          end
          else if (snap_dir_r) begin
            //! talker burst = ONE word: TCTX w5 FRAMES -> PDUS, then compose
            //! STATE with the LIVE per-stream truth vectors (bits [3:0] were
            //! hardwired 0 until 2026-07-26 - the window-honesty fix)
            snap_shadow_r[11] <= i_tctx_rd_data;
            snap_shadow_r[0]  <= {4'd0, snap_srp9_w, 15'd0,
                                  i_tlk_gate_v[snap_idx_r[2:0]],
                                  i_tlk_lobs_v[snap_idx_r[2:0]],
                                  i_tlk_active_v[snap_idx_r[2:0]],
                                  i_tlk_probe_v[snap_idx_r[2:0]]};
            snap_rden_r <= 1'b0; snap_req_r <= 1'b0;
            snap_st_r   <= SN_DONE_C;
          end else begin
            //! listener burst: w8 (state bits) -> w16..w25 (CNT) -> w11 (PDUS)
            unique case (snap_wi_r)
              4'd0:  snap_m8_r <= i_lctx_rd_data;
              4'd11: begin
                snap_shadow_r[11] <= i_lctx_rd_data;
                snap_shadow_r[0]  <= {4'd0, snap_srp9_w,
                                      snap_m8_r[21:14], snap_m8_r[12],
                                      acmp_fresh_r ? acmp_status_q_r  : 5'd0,
                                      acmp_fresh_r ? acmp_probing_q_r : 2'd0,
                                      acmp_fresh_r ? acmp_state_q_r   : 3'd0};
              end
              //! a listener burst runs only for an extra context, which a
              //! one-listener build cannot select: there a CNT word has
              //! the one source above (lane M5 of #640)
              default: if (N_LISTENERS_P > 1) begin
                snap_shadow_r[snap_wi_r] <= i_lctx_rd_data;
                snap_kind_r[snap_wi_r]   <= SK_RAW_C;
              end
            endcase
            if (snap_wi_r == 4'd11) begin
              snap_rden_r <= 1'b0; snap_req_r <= 1'b0;
              snap_st_r   <= SN_DONE_C;
            end else begin
              snap_wi_r   <= snap_wi_r + 4'd1;
              snap_word_r <= (snap_wi_r == 4'd0)  ? 5'd16
                           : (snap_wi_r == 4'd10) ? 5'd11
                           : snap_word_r + 5'd1;
              snap_cyc_r  <= 2'd3;
            end
          end
        end
        default: snap_st_r <= SN_IDLE_C;
      endcase
    end
  end : strm_snap_S

  //! slow window read: port-B fetch of an engine-backed word (>= 4 cycles:
  //! flush window + the engine's idle-slot grant, P12 valid-driven)
  always_ff @(posedge aclk) begin : strm_slow_rd_S
    if (!aresetn) begin
      rds_busy_r <= 1'b0; rds_dir_r <= 1'b0; rds_cyc_r <= 2'd0;
      rds_word_r <= 5'd0; rds_idx_r <= 3'd0;
    end else if (!rds_busy_r) begin
      if (rd_fire && rd_is_slow_w) begin
        rds_busy_r <= 1'b1;
        rds_dir_r  <= strm_dir_r;
        rds_idx_r  <= strm_idx_r[2:0];
        rds_cyc_r  <= 2'd3;
        rds_word_r <= !strm_dir_r
            ? ((rd_addr == A_STRMW_CTRL)   ? 5'd4 :
               (rd_addr == A_STRMW_FMT_LO) ? 5'd2 : 5'd3)
            : ((rd_addr == A_STRMW_CTRL)    ? 5'd0 :
               (rd_addr == A_STRMW_DMAC_LO) ? 5'd1 : 5'd2);
      end
    end else begin
      if (rds_cyc_r != 2'd0)   rds_cyc_r <= rds_cyc_r - 2'd1;
      else if (rds_valid_w)    rds_busy_r <= 1'b0;   //! engine answered
    end
  end : strm_slow_rd_S

  //! lwSRP ctx master: continuous status poll of the selected extra row +
  //! one-deep provisioning write queue (committed by a window CTRL write)
  //! (srp_idx0_ls_w, the listener idx-0 dedicated-row select, is declared
  //! above strm_read_mux, its first reader, #193)
  wire       srp_poll_w    = win_in_range_w &&
                             ((strm_idx_r != 4'd0) || srp_idx0_ls_w);
  wire [4:0] srp_sel_row_w = strm_dir_r
      ? 5'((N_LISTENERS_P - 1) + 32'(strm_idx_r))
      : (srp_idx0_ls_w ? 5'(SRP_LSN0_ROW_P) : {1'b0, strm_idx_r});
  wire       srp_prov_w    = wr_fire && (wr_addr == A_STRMW_CTRL) &&
                             win_in_range_w &&
                             ((strm_idx_r != 4'd0) || srp_idx0_ls_w);
  //! ...and the staging set is only spendable by a commit to the SAME
  //! selection it was staged for (see the stg_sel_r banner). A commit that
  //! names no stream_id of its own provisions the row with a ZERO sid, which
  //! is what hands an AAF talker row to the fabric requester that derives
  //! {station MAC, uid} for it - the CRFT_SID "non-zero wins" rule per row.
  //! Ownership is by SELECTION, not spent by the commit: repeated CTRL writes
  //! at the index a sid was staged for keep that sid, so a re-enable cannot
  //! change a running stream's declared identity underneath it.
  //! (stg_hit_w, the staging-set ownership compare, is declared above the
  //! register-file write path, its first reader, #193)

  always_ff @(posedge aclk) begin : strm_srp_master_S
    if (!aresetn) begin
      srp_wr_pend_r <= 1'b0; srp_wr_valid_r <= 1'b0; srp_wr_dir_r <= 1'b0;
      srp_wr_row_r  <= 5'd0; srp_wr_sid_r <= 64'h0; srp_wr_dmac_r <= 48'h0;
      srp_cmd_was_wr_r <= 1'b0; srp_fresh_r <= 1'b0;
    end else begin
      srp_cmd_was_wr_r <= o_srp_ctx_we;   //! command type at the service beat
      if (i_srp_ctx_gnt) begin
        if (srp_cmd_was_wr_r) begin
          srp_wr_pend_r <= 1'b0;
          srp_fresh_r   <= 1'b0;          //! snapshot predates the write: re-poll
        end else
          srp_fresh_r   <= 1'b1;
      end
      if (sel_wr_w) srp_fresh_r <= 1'b0;
      if (srp_prov_w) begin
        srp_wr_pend_r  <= 1'b1;
        srp_wr_valid_r <= s_axi_wdata[0];
        srp_wr_dir_r   <= ~strm_dir_r;    //! ctx encoding: 0=talker,1=listener
        srp_wr_row_r   <= srp_sel_row_w;
        srp_wr_sid_r   <= stg_hit_w ? {stg_sid_hi_r, stg_sid_lo_r} : 64'h0;
        srp_wr_dmac_r  <= stg_hit_w ? {stg_dmac_hi_r[15:0], stg_dmac_lo_r}
                                    : 48'h0;
        srp_fresh_r    <= 1'b0;
      end
      //! LAST, so it beats the grant above: a beat we did not win cannot
      //! leave a snapshot behind that looks like ours
      if (i_srp_ctx_stolen) srp_fresh_r <= 1'b0;
    end
  end : strm_srp_master_S

  assign o_srp_ctx_req       = srp_wr_pend_r || srp_poll_w;
  assign o_srp_ctx_we        = srp_wr_pend_r;
  assign o_srp_ctx_idx       = srp_wr_pend_r ? srp_wr_row_r : srp_sel_row_w;
  assign o_srp_ctx_valid     = srp_wr_valid_r;
  assign o_srp_ctx_dir       = srp_wr_pend_r ? srp_wr_dir_r : ~strm_dir_r;
  assign o_srp_ctx_sid       = srp_wr_sid_r;
  assign o_srp_ctx_dmac      = srp_wr_dmac_r;
  assign o_srp_ctx_prio_rank = LWSRP_PRIO_RANK_C;
  //! TSpec/latency: shared with the legacy attribute until per-stream TSpec
  //! window words exist (all streams are 48 kHz class A base formats today)
  assign o_srp_ctx_max_frame = lwsrp_tspec[15:0];
  assign o_srp_ctx_interval  = lwsrp_tspec[31:16];
  assign o_srp_ctx_latency   = lwsrp_lat;

  //! ACMP context-table master: continuous poll of the selected listener
  //! context (the engine grants when its RAM port is idle)
  always_ff @(posedge aclk) begin : strm_acmp_master_S
    if (!aresetn) begin
      acmp_fresh_r  <= 1'b0;
      acmp_sid_q_r  <= 64'h0; acmp_dmac_q_r <= 48'h0;
      acmp_state_q_r <= 3'd0; acmp_probing_q_r <= 2'd0; acmp_status_q_r <= 5'd0;
      acmp_ctlr_q_r <= 64'h0; acmp_flags_q_r <= 16'h0; acmp_tuid_q_r <= 16'h0;
    end else begin
      if (i_acmp_tbl_gnt) begin
        acmp_sid_q_r     <= i_acmp_tbl_ctx[ACMP_CTX_SID_LO_C     +: 64];
        acmp_dmac_q_r    <= i_acmp_tbl_ctx[ACMP_CTX_DMAC_LO_C    +: 48];
        acmp_state_q_r   <= i_acmp_tbl_ctx[ACMP_CTX_STATE_LO_C   +: 3];
        acmp_probing_q_r <= i_acmp_tbl_ctx[ACMP_CTX_PROBING_LO_C +: 2];
        acmp_status_q_r  <= i_acmp_tbl_ctx[ACMP_CTX_STATUS_LO_C  +: 5];
        acmp_ctlr_q_r    <= i_acmp_tbl_ctx[ACMP_CTX_CTLR_LO_C    +: 64];
        acmp_flags_q_r   <= i_acmp_tbl_ctx[ACMP_CTX_FLAGS_LO_C   +: 16];
        acmp_tuid_q_r    <= i_acmp_tbl_ctx[ACMP_CTX_TUID_LO_C    +: 16];
        acmp_fresh_r     <= 1'b1;
      end
      if (sel_wr_w) acmp_fresh_r <= 1'b0;
    end
  end : strm_acmp_master_S

  assign o_acmp_tbl_req = !strm_dir_r && win_in_range_w;
  assign o_acmp_tbl_idx = strm_idx_r;

  //! E1 bind-restore master: the commit holds the request until the ack
  assign o_acmp_rest_req    = rest_pend_r;
  //! E3 journal ingest
  assign o_jnl_start = jnl_start_p;
  assign o_jnl_wr    = jnl_wr_p;
  assign o_jnl_data  = jnl_data_r;
  assign o_jnl_end   = jnl_end_p;
  assign o_jnl_abort = jnl_abort_p;
  //! E4 AEM dynamic-state patch port
  assign o_aemp_wdata    = aemp_wdata_r;
  assign o_aemp_sel_p    = aemp_sel_p;
  assign o_aemp_field_p  = aemp_field_p;
  assign o_aemp_data_p   = aemp_data_p;
  assign o_aemp_commit_p = aemp_commit_p;
  assign o_aemp_abort_p  = aemp_abort_p;
  assign o_acmp_rest_idx    = rest_idx_r;
  assign o_acmp_rest_talker = {rest_tkhi, rest_tklo};
  assign o_acmp_rest_tuid   = rest_meta[15:0];
  assign o_acmp_rest_ctlr   = {rest_cthi, rest_ctlo};
  assign o_acmp_rest_flags  = rest_flags_r;

  //! engine port-B buses: the SNAP burst and the slow-read fetch never
  //! overlap (slow reads fall back to fast-0 during a snap; a snap yields
  //! in SN_WAIT until a fetch in flight completes)
  assign o_lctx_rd_en    = (snap_rden_r && !snap_dir_r) ||
                           (rds_busy_r  && !rds_dir_r);
  assign o_lctx_rd_addr  = (snap_rden_r && !snap_dir_r)
                         ? {snap_idx_r[2:0], snap_word_r}
                         : {rds_idx_r, rds_word_r};
  assign o_tctx_rd_en    = (snap_rden_r && snap_dir_r) ||
                           (rds_busy_r  && rds_dir_r);
  assign o_tctx_rd_addr  = (snap_rden_r && snap_dir_r)
                         ? {snap_idx_r[2:0], snap_word_r[3:0]}
                         : {rds_idx_r, rds_word_r[3:0]};
  assign o_lctx_snap_req = snap_req_r && !snap_dir_r;
  assign o_tctx_snap_req = snap_req_r &&  snap_dir_r;
  assign o_lctx_wr_p     = lctx_wr_p_r;
  assign o_lctx_wr_addr  = lctx_wr_addr_r;
  assign o_lctx_wr_data  = lctx_wr_data_r;
  assign o_tctx_wr_p     = tctx_wr_p_r;
  assign o_tctx_wr_addr  = tctx_wr_addr_r;
  assign o_tctx_wr_data  = tctx_wr_data_r;

  assign o_irq = |(irq_status & irq_mask);
  assign o_eth_guard = eth_guard;

  //! wstrb is intentionally ignored (ABI: full 32-bit writes); tie off to satisfy lint
  wire _unused_ok = &{1'b0, s_axi_wstrb};



endmodule

`default_nettype wire
