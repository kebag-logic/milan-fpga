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
  parameter int NUM_QUEUES  = 5,             //! number of queues that have words at 0x400; CAP reports it. No queue is built
  parameter int ADDR_WIDTH  = 16,            //! width of a byte address; 16 gives a window of 64 KB
  parameter int N_LISTENERS_P = 1,           //! listener streams that the 0x800 window can select
  parameter int N_TALKERS_P   = 1,           //! talker streams that it can select
  parameter int unsigned SRP_LSN0_ROW_P = 0, //! the SRP row of listener stream 0; 0: it has no row of its own
  //! which channel-map RAMs can be read back: [0] render, [1] capture. The parent sets it, since only it knows which
  //! read ports it connects. CHMAP_SNAP[9:8] reports it, so that software sees "not supported" and not a 0.
  parameter int unsigned CHMAP_RDBK_P = 0,
  //! frequency of the clock that the PHC, the device's gPTP time, counts. One period of it is PTP_INCR's reset value
  parameter int unsigned MILAN_CLK_FREQ_HZ_P = 125_000_000,
  //! 1: the gPTP engine is built and owns the grandmaster, parent, path and delay words. 0: they read 0
  parameter bit GPTP_PLANE_EN_P = 1'b0,
  //! 1: the comparator for a pulse per second is built. PTP_PPS_CTRL[16] reports it, so that software can tell
  //! "not built" from "switched off"
  parameter bit PPS_P = 1'b0,
  //! width of that pulse in clock cycles, not seconds; PTP_PPS_WIDTH reports it
  parameter int unsigned PPS_WIDTH_CYC_P = 125_000,
  //! the VERSION register: [31:16] counts redesigns, [15:0] every change of the registers' meaning. CHANGELOG.md
  //! says what each brought. The firmware version that ATDECC controllers read is made from this number.
  parameter logic [31:0] VERSION = 32'h0002_0060,
  //! VERSION[31:16] of an image whose firmware runs the control protocols (#665). VERSION[15:0] is common to both
  parameter logic [15:0] VERSION_SPLIT_MAJOR = 16'h0003,
  //! 1: this is such an image. Only VERSION depends on it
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
  //! which of the nine counters have a source in this build (STATS_CAP): bit n is counter n. Without it, "no errors"
  //! and "no counter" would read the same
  input  wire [31:0]             i_stats_cap,

  // The queue words at 0x300 and 0x400 have no ports: nothing reads them.

  // ---- PTP hardware clock (REQ-PTP-01, 02) ----
  output wire                    o_ptp_enable,      //! PTP counter enable (PTP_CTRL[0])
  output wire [31:0]             o_ptp_incr,        //! Nominal per-tick increment, ns.frac (PTP_INCR)
  output wire [31:0]             o_ptp_adj,         //! Signed adjfine addend added each tick (PTP_ADJ)
  output wire [63:0]             o_ptp_tod_wr,      //! settime target TOD {PTP_TOD_WR_HI, PTP_TOD_WR_LO}
  output wire [63:0]             o_ptp_offset,      //! adjtime signed delta {PTP_OFFSET_HI, PTP_OFFSET_LO}
  output wire                    o_ptp_cmd_load,    //! settime apply strobe (1-cycle pulse, PTP_CMD[0])
  output wire                    o_ptp_cmd_adjust,  //! adjtime apply strobe (1-cycle pulse, PTP_CMD[1])
  output wire                    o_ptp_cmd_snapshot,//! gettime latch strobe (1-cycle pulse, PTP_CMD[2])
  // PTP_INGRESS_LAT and PTP_EGRESS_LAT (0x540, 0x544) have no ports: the gPTP engine has its own corrections.
  input  wire [63:0]             i_ptp_tod,         //! gettime snapshot value from the PHC (gtx_clk, synchronised)
  input  wire                    i_ptp_tod_valid,   //! 1-cycle pulse: latch i_ptp_tod into PTP_TOD_RD (REQ-PTP-03/CSR-03)
  // ---- a pulse per second (0x548 to 0x55C, #260); dead when PPS_P is 0 ----
  output wire                    o_pps_enable,      //! PTP_PPS_CTRL[0] AND PPS_P: runtime PPS enable
  output wire [63:0]             o_pps_target_ns,      //! PTP_PPS_TGT_{HI,LO}: absolute target to arm, ns
  output wire                    o_pps_arm,         //! PTP_PPS_CTRL[1] W1S: load the target (1 aclk pulse)
  input  wire [63:0]             i_pps_target_rd_ns,   //! Live target published back by the PHC (PTP_PPS_RD_{LO,HI})

  // ---- the entity (0x600). The protocol processor advertises it ----
  output wire                    o_adp_enable,        //! ADP advertising enable (ADP_CTRL[0])
  output wire [4:0]              o_adp_valid_time,    //! ADP valid_time, units of 2 s (ADP_CTRL[12:8]); no reader
  output wire [63:0]             o_adp_entity_id,     //! Entity ID (EUI-64) {ADP_EID_HI, ADP_EID_LO}
  output wire [63:0]             o_adp_entity_model_id, //! Entity model ID (EUI-64) {ADP_MID_HI, ADP_MID_LO}
  output wire [31:0]             o_adp_entity_caps,   //! entity_capabilities (ADP_ECAPS); no reader
  output wire [15:0]             o_adp_talker_sources,//! talker_stream_sources (ADP_TALK[15:0], RO = ADP_TALKER_SRC_C, from the config)
  output wire [15:0]             o_adp_talker_caps,   //! talker_capabilities (ADP_TALK[31:16], RO = ADP_TALKER_CAPS_C, from the config)
  output wire [15:0]             o_adp_listener_sinks,//! listener_stream_sinks (ADP_LIST[15:0], RO = ADP_LISTENER_SINK_C, from the config)
  output wire [15:0]             o_adp_listener_caps, //! listener_capabilities (ADP_LIST[31:16], RO = ADP_LISTENER_CAPS_C, from the config)
  output wire [31:0]             o_adp_controller_caps, //! controller_capabilities (ADP_CCAPS); no reader
  input  wire [63:0]             i_gptp_gm_id,        //! clockIdentity of the gPTP grandmaster
  input  wire [63:0]             i_gptp_parent_id,    //! clockIdentity of the gPTP parent
  input  wire [31:0]             i_gptp_pdelay_ns,    //! propagation delay to the neighbour, in ns
  input  wire [7*64-1:0]         i_gptp_asp_path,     //! entries 1 to 7 of the path trace, the clocks that gPTP time came through
  input  wire [3:0]              i_gptp_asp_count,    //! number of its entries, entry 0 included
  input  wire [3:0]              i_gptp_asp_gen,      //! goes up when the path changes
  input  wire [15:0]             i_gptp_tap_drop,     //! gPTP frames lost before the engine's parser (free-running, wraps)
  input  wire [15:0]             i_gptp_rx_drop,      //! gPTP frames that its parser refused (free-running, wraps)
  input  wire [15:0]             i_gptp_ev_drop,      //! events lost at its queue (free-running, wraps)
  //! sent gPTP frames for which no transmit time could be found, for any reason (#360). Free-running, wraps
  input  wire [15:0]             i_gptp_txts_lost,
  //! the corrections that the gPTP engine applies to its timestamps, in ns (#358): {ingress[31:16], egress[15:0]}.
  //! They come from the board's configuration, and software reads here what is really in force
  input  wire [31:0]             i_gptp_lat_ns,
  input  wire [31:0]             i_acmpl_dbg,         //! ACMPL_DBG (0x6E8); no source
  input  wire [31:0]             i_avtprx_tsd,        //! AVTPRX_TSD (0x6EC): last ts_delta that the monitor accepted
  input  wire [31:0]             i_i2spb_dbg,         //! I2SPB_DBG (0x6F0): last left half-frame sent to the DAC
  input  wire [31:0]             i_ctlr_diag,         //! CTLR_DIAG (0x6F4); no source (#548)
  output wire [7:0]              o_adp_gptp_domain,   //! gptp_domain_number (ADP_DOMAIN[7:0])
  output wire [15:0]             o_adp_current_config,//! current_configuration_index (ADP_IDX0[15:0])
  output wire [15:0]             o_adp_identify_index,//! identify_control_index (ADP_IDX0[31:16])
  output wire [15:0]             o_adp_interface_index, //! interface_index (ADP_IDX1[15:0]); no reader
  output wire [63:0]             o_adp_association_id,//! association_id {ADP_ASSOC_HI, ADP_ASSOC_LO}; no reader
  output wire                    o_adp_advertise_p,   //! 1-cycle: advertise now (ADP_CMD[0]); no reader
  output wire                    o_adp_depart_p,      //! 1-cycle: send ENTITY_DEPARTING (ADP_CMD[1]); no reader
  // the nine i_adp_* below fill ADP_DIAG, ADP_DIAG2 and ADP_STATUS; only available_index has a source
  input  wire [7:0]              i_adp_depart_cnt,    //! DIAG: depart events taken (A_ADP_DIAG[7:0])
  input  wire [7:0]              i_adp_rearm_cnt,     //! DIAG: dormancy self-re-arms (A_ADP_DIAG[15:8])
  input  wire [1:0]              i_adp_depart_src,    //! DIAG: last depart cause {shutdown, link_down} (A_ADP_DIAG[17:16])
  input  wire [31:0]             i_adp_available_index, //! current available_index from the advertiser (ADP_STATUS)
  input  wire [7:0]              i_adp_sent_cnt,      //! DIAG2: ADPDUs egressed (A_ADP_DIAG2[7:0])
  input  wire [7:0]              i_adp_disc_rx_cnt,   //! DIAG2: ENTITY_DISCOVERs accepted for us (A_ADP_DIAG2[15:8])
  input  wire                    i_adp_disc_seen_p,   //! DIAG2: 1-cycle, any ENTITY_DISCOVER on the wire -> counted at A_ADP_DIAG2[23:16]
  input  wire [3:0]              i_adp_last_msg,      //! DIAG2: message_type of the last ADPDU sent (A_ADP_DIAG2[27:24])
  input  wire [3:0]              i_adp_state,         //! DIAG2: {send_pending, busy, disc_pend, available} (A_ADP_DIAG2[31:28])
  // ---- AECP, ACMP and the AAF talker (0x648 to 0x670). The counts and the configuration have no source ----
  input  wire                    i_aecp_locked,         //! a controller holds the entity locked (LOCK_ENTITY)
  input  wire [15:0]             i_aecp_current_config, //! current_configuration_index
  input  wire [15:0]             i_aecp_cmd_count,      //! AECP commands accepted
  input  wire [15:0]             i_aecp_resp_count,     //! AECP responses sent
  input  wire [15:0]             i_acmp_cmd_count,      //! ACMP commands accepted (0x650)
  input  wire [15:0]             i_acmp_resp_count,     //! ACMP responses sent (0x650)
  output wire                    o_aaf_enable,          //! AAF talker enable (AAF_CTRL[0])
  output wire                    o_aaf_bypass,          //! AAF_CTRL[1]: 1 = send without waiting for a connected listener or a reservation
  output wire [47:0]             o_aaf_dest_mac,        //! AAF stream DMAC {DMHI[15:0],DMLO}
  output wire [11:0]             o_aaf_vid,             //! AAF SR VID (AAF_CTRL[27:16])
  output wire                    o_acmp_lobs,           //! ACMP_LOBS[0]: 1 = act as if a listener had been seen
  input  wire                    i_acmp_probe_armed,    //! a probe is open (ACMP_TALKER[0]); no source
  input  wire                    i_acmp_talker_active,  //! ACMP lets talker stream 0 send (ACMP_TALKER[1])
  // the next four: bit j is talker stream j, for the window's STATE word
  input  wire [7:0]              i_tlk_gate_v,          //! the stream may send
  input  wire [7:0]              i_tlk_active_v,        //! ACMP lets it send
  input  wire [7:0]              i_tlk_probe_v,         //! a probe is open; no source
  input  wire [7:0]              i_tlk_lobs_v,          //! a listener has been seen
  input  wire                    i_aaf_gate,            //! resolved AAF gate
  input  wire [31:0]             i_aaf_frames,          //! AAF frames sent (RO, 0x660)
  input  wire [31:0]             i_aaf_pairs,           //! AAF I2S pairs captured (RO, 0x664)

  // ---- SRP settings and status (0x680) ----
  output wire                    o_lwsrp_enable,        //! LWSRP_CTRL[0]: 1 = a talker sends only with a reservation
  output wire                    o_lwsrp_talker_en,     //! LWSRP_CTRL[1]: with [0], the same for the CRF talker
  output wire                    o_lwsrp_decl_bypass,   //! LWSRP_CTRL[5]; no reader
  output wire [11:0]             o_lwsrp_vid,           //! LWSRP_VID[11:0] SR VID
  output wire [47:0]             o_lwsrp_dest_mac,      //! stream DMAC {DMHI[15:0], DMLO}; no reader
  output wire [15:0]             o_lwsrp_max_frame,     //! LWSRP_TSPEC[15:0] MaxFrameSize; no reader
  output wire [15:0]             o_lwsrp_interval,      //! LWSRP_TSPEC[31:16] MaxIntervalFrames; no reader
  output wire [31:0]             o_lwsrp_latency,       //! LWSRP_LATENCY AccumulatedLatency (ns)
  input  wire [31:0]             i_lwsrp_dom,           //! the SRP domain in use (LWSRP_DOM, Milan 4.2.7.2.1): {7'0, adopt_valid, op_prio[7:0], 4'0, op_vid[11:0]}
  input  wire [31:0]             i_lwsrp_status,        //! packed SRP status (RO 0x694)
  input  wire [31:0]             i_lwsrp_slope,         //! granted idleSlope bps (RO 0x698)
  input  wire [31:0]             i_lwsrp_cnt,           //! {rx_pdus[31:16], tx_pdus[15:0]} (RO 0x69C)

  // ---- ACMP listener and stream receiver, Stream Input 0 (0x6A4) ----
  input  wire [31:0]             i_acmpl_state,         //! packed listener status (RO 0x6A4)
  input  wire [31:0]             i_acmpl_talker_lo,     //! bound talker EID (RO 0x6A8)
  input  wire [31:0]             i_acmpl_talker_hi,     //! (RO 0x6AC)
  input  wire [31:0]             i_acmpl_cnt,           //! {probes[31:16], cmds[15:0]} (RO 0x6B0)
  input  wire [31:0]             i_acmpl_tuid,          //! {fail_code[23:16], tuid[15:0]} (RO 0x6B4)
  input  wire [31:0]             i_avtprx_stat,         //! AVTP RX monitor status (RO 0x6B8)
  input  wire [31:0]             i_avtprx_frx,          //! STREAM_INPUT FRAMES_RX (RO 0x6BC)
  input  wire [31:0]             i_avtprx_err,          //! packed error counters (RO 0x6C0)
  //! the ten STREAM_INPUT counters of listener stream 0 at full width, counter k at [k*32 +: 32]. From k = 0:
  //! MEDIA_LOCKED, MEDIA_UNLOCKED, STREAM_INTERRUPTED, SEQ_NUM_MISMATCH, MEDIA_RESET, TIMESTAMP_UNCERTAIN,
  //! UNSUPPORTED_FORMAT, LATE, EARLY, FRAMES_RX (IEEE 1722.1-2021 Table 7-157). The words at 0x6B8 and 0x6C0 show
  //! some of them in 8 or 16 bits and stop at the top.
  input  wire [32*10-1:0]        i_avtprx_cnt10,
  input  wire [31:0]             i_pcmrx_cnt,           //! {drops[31:16], pdus[15:0]} (RO 0x6C4)
  input  wire [31:0]             i_pcmrx_ts,            //! last accepted avtp_ts (RO 0x6C8)
  input  wire [31:0]             i_i2spb_stat,          //! {underruns, overruns} (RO/W1C 0x6D8)
  output wire                    o_i2spb_clr_under,     //! 1-cycle: clear the underruns, after a write with any of [31:16] set
  output wire                    o_i2spb_clr_over,      //! 1-cycle: clear the overruns, after a write with any of [15:0] set
  input  wire [31:0]             i_i2spb_trim,          //! {servo trim, fifo fill} (RO 0x6E0)
  input  wire [31:0]             i_maap_stat0,          //! {conflicts, defends, offset} (RO 0x6D0)
  input  wire [31:0]             i_maap_stat1,          //! {addr_valid, state} (RO 0x6D4)
  output wire                    o_maap_enable,         //! MAAP engine enable
  output wire                    o_maap_seed_valid,     //! first probe uses seed
  output wire [7:0]              o_maap_count,          //! number of addresses to claim (MAAP_CTRL[15:8])
  output wire [15:0]             o_maap_seed_offset,    //! where the first probe starts (MAAP_CTRL[31:16])
  output wire                    o_tone_enable,         //! TONE_CTRL[0]: the test tone, 1 kHz
  output wire [2:0]              o_tone_att,            //! TONE_CTRL[3:1]: its attenuation, in steps of 6 dB

  // ---- link, playback, CRF input, media clock, latency taps ----
  output wire                    o_sw_link,           //! LINK_CTRL[0]: firmware link qualification
  output wire                    o_mac_reinit,        //! LINK_CTRL[1]: manual MAC sys-side reset
  output wire [63:0]             o_entity_name8,      //! ENT_NAME, characters 0 to 7; no reader
  output wire                    o_lpf_enable,        //! LPF_CTRL[0]: the playback low-pass filter
  output wire                    o_crf_en,            //! CRF sink enable (0x738)
  output wire [63:0]             o_crf_sid,           //! CRF stream_id (0x73C/0x740)
  input  wire [31:0]             i_crf_delta,         //! RO 0x744
  input  wire [31:0]             i_crf_rate,          //! RO 0x748
  input  wire [31:0]             i_crf_status,        //! RO 0x74C {pdu16,fmt8,seq8}
  input  wire                    i_crf_locked,        //! CRF_CTRL[31]: the CRF clock is locked
  input  wire [31:0]             i_mcsrv_stat,        //! RO 0x8F8: MMCM-DRP media-clock servo status
  //! the AAF clock meter (#629, KL_aaf_clock_meter): both words are 0 without an AAF CLOCK_SOURCE
  input  wire [31:0]             i_aafm_stat,         //! RO 0x8E0: {max_dev16, restarts8, idx4, 0, en, rate_valid, locked}
  input  wire [31:0]             i_aafm_rate,         //! RO 0x8E4: signed rate, KL_crf_rx rate_o units (CRF_RATE 0x748)
  output wire                    o_mcsrv_ps_invert,   //! MCSRV_CTRL 0x8FC[0]: PS direction flip
  output wire                    o_mcsrv_auto_repair, //! MCSRV_CTRL 0x8FC[1]: 1 = the servo may repair the divider over DRP
  input  wire [16*32-1:0]        i_ltap_regs,         //! RO 0x874-0x8B0: 16 packed readback words (KL_aaf_latency_taps)
  input  wire [31:0]             i_ltap_status,       //! RO 0x870 status field (active/stage; enable OR-ed in here)
  output wire                    o_ltap_en,           //! LTAP_CTRL[1]: measurement enable (default 1)
  output wire                    o_ltap_clr,          //! LTAP_CTRL[0] W1S: 1-cycle stats clear
  input  wire [5*32-1:0]         i_aprb_regs,         //! RO 0x8B4-0x8C4: what the stream parser saw, before any stream is matched
  // frames that KL_chan_map_capture skipped or repeated (#390). They stop at the top and are never cleared:
  // read twice and take the difference
  input  wire [31:0]             i_slip_lb,           //! RO 0x8D4, at the loopback: {lb_skip16, lb_dup16}
  input  wire [31:0]             i_slip_tdm,          //! RO 0x8D8, at the TDM input: {tdm_skip16, tdm_dup16}
  //! RO 0x8DC: the render state of each listener stream, {rails16, 6'd0, converged, prefill, fill_events8}
  input  wire [N_LISTENERS_P*32-1:0] i_render_status,

  // ---- channel-map RAMs (0x900, docs/CHANNEL_MAP_64.md section 6) ----
  output wire                    o_chmap_enable,      //! CHMAP_CTRL[0]: opens the write port below. On a shape with fixed maps it also puts the maps into the audio path
  output wire                    o_chmap_wr_en,       //! one-cycle map-word write strobe (gated by CHMAP_CTRL[0])
  output wire                    o_chmap_wr_side,     //! CHMAP_SEL[8]: 0 = RMAP (render), 1 = CMAP (capture)
  output wire [5:0]              o_chmap_wr_addr,     //! CHMAP_SEL[5:0]: map entry index
  output wire [15:0]             o_chmap_wr_data,     //! CHMAP_WORD[15:0]: the map word
  // The read port. The request stays up, with side and address, until i_chmap_rd_valid. A valid in its first cycle
  // is ignored: it can belong to the request before.
  output wire                    o_chmap_rd_en,       //! held readback request (level)
  output wire                    o_chmap_rd_side,     //! 0 = RMAP (render), 1 = CMAP (capture)
  output wire [5:0]              o_chmap_rd_addr,     //! map entry index
  input  wire [15:0]             i_chmap_rd_data,     //! the RAM's word. Capture: {0, loop_fed, loop_mapped, entry[12:0]}; render: {8'd0, entry[7:0]}
  input  wire                    i_chmap_rd_valid,    //! rd_data is the answer
  // ---- CRF talker (0x750) and more status ----
  output wire                    o_crft_en,           //! CRF talker enable (0x750)
  output wire                    o_crft_class_a,      //! CRFT_CTRL[1]; no reader: the reservation decides whether the stream is tagged
  output wire [63:0]             o_crft_sid,          //! CRF talker stream_id (0x754/0x758)
  output wire [47:0]             o_crft_dest_mac,     //! CRF talker DMAC (0x75C/0x760)
  input  wire [31:0]             i_crft_stat,         //! live 0x750[31:2] status
  input  wire [31:0]             i_crft_count,        //! RO 0x764: CRF PDUs emitted
  input  wire [31:0]             i_bdbg0,             //! BDBG0 to BDBG2 (0x768 to 0x770); no source
  input  wire [31:0]             i_bdbg1,
  input  wire [31:0]             i_bdbg2,
  input  wire [31:0]             i_linkg_stat,        //! RO 0x774: link-guard status
  // CLKV_CTRL (0x778) has no port: only the gPTP engine can say that the clock is valid.
  input  wire [31:0]             i_clkv_stat,         //! RO 0x77C: is the clock valid, and why not
  input  wire [31:0]             i_clkv_tucnt,        //! RO 0x780: TIMESTAMP_UNCERTAIN of the talkers (Milan Table 5.4)
  input  wire [31:0]             i_txarb_diag,        //! RO 0x784, the transmit arbiters' locks: {tag 0xA7, stall-sticky[7:0], abort-sticky[7:0], locked[7:0]}
  input  wire                    i_mac_reinit,        //! the MAC is in reset; the end of it clears the statistics snapshot
  output wire                    o_linkg_dis,         //! LINK_CTRL[2]: 1 = link guard disabled
  output wire                    o_linkg_freeze,      //! LINK_CTRL[3]: test, as if the Ethernet clock had stopped
  // ---- RX destination-address filter (0x700, REQ-MAC-02) ----
  output wire                    o_tcam_default_pass, //! accept frames that miss the TCAM (TCAM_CTRL[0])
  output wire                    o_tcam_addr_filt_en, //! apply the 802.3 station address filter on a TCAM miss (TCAM_CTRL[1], REQ-MAC-02)
  output wire                    o_tcam_wr_en,        //! 1-cycle: commit an entry write to the TCAM
  output wire [4:0]              o_tcam_wr_index,     //! entry index (TCAM_CMD[4:0])
  output wire                    o_tcam_wr_valid,     //! 1 = add/update, 0 = remove (TCAM_CMD[8])
  output wire [47:0]             o_tcam_wr_key,       //! match key {TCAM_KEY_HI[15:0], TCAM_KEY_LO}
  output wire [47:0]             o_tcam_wr_mask,      //! care mask {TCAM_MASK_HI[15:0], TCAM_MASK_LO}
  output wire [7:0]              o_tcam_wr_action,    //! action/tag (TCAM_ACTION[7:0])

  // ---- the 0x800 window: RAMs of the stream engines, and per-stream control state ----
  // An engine's RAM has one read port, and the engine gives it away only when it is idle itself. Therefore:
  //   read      rd_en stays up and rd_addr steady until rd_valid. A valid in the first 4 cycles is ignored: it can
  //             belong to the address before. rd_data keeps its value until the next valid.
  //   write     wr_p stays up, address and data steady, until wr_rdy. No AXI write is taken meanwhile.
  //   snapshot  snap_req stays up for as long as the snapshot reads.
  // Without an engine, tie rd_data to 0 and rd_valid, wr_rdy and snap_ok to 1.
  // o_lctx_*: listener streams, KL_avtp_rx_monitor_ctx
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
  // o_tctx_*: talker streams, KL_aaf_packetizer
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
  // ACMP state of the selected listener stream. Nothing answers, so the window's binding words read 0.
  output wire                    o_acmp_tbl_req,
  output wire [3:0]              o_acmp_tbl_idx,
  input  wire                    i_acmp_tbl_gnt,
  input  wire [316:0]            i_acmp_tbl_ctx,
  // ACMP restore (0x7A0). Nothing answers, so a commit stays busy for ever. The request stays up until the ack, and
  // the status counts with it: 0 restored, 1 the listener was bound already, 2 no such listener.
  output wire                    o_acmp_rest_req,
  output wire [3:0]              o_acmp_rest_idx,
  output wire [63:0]             o_acmp_rest_talker,
  output wire [15:0]             o_acmp_rest_tuid,
  output wire [63:0]             o_acmp_rest_ctlr,
  output wire [15:0]             o_acmp_rest_flags,
  input  wire                    i_acmp_rest_ack,
  // Restore of a saved image (0x7B8); no reader and no source.
  output wire                    o_jnl_start,
  output wire                    o_jnl_wr,
  output wire [31:0]             o_jnl_data,
  output wire                    o_jnl_end,
  output wire                    o_jnl_abort,
  input  wire [31:0]             i_jnl_stat,
  input  wire [31:0]             i_jnl_seq,
  // Restore of names, formats and other settings (0x7C8); no reader and no source.
  output wire [31:0]             o_aemp_wdata,
  output wire                    o_aemp_sel_p,
  output wire                    o_aemp_field_p,
  output wire                    o_aemp_data_p,
  output wire                    o_aemp_commit_p,
  output wire                    o_aemp_abort_p,
  input  wire [31:0]             i_aemp_stat,
  input  wire [1:0]              i_acmp_rest_status,
  // The path trace of the gPTP engine; 0 without the engine.
  output wire [7*64-1:0]         o_asp_path,          //! published pathTrace entries 1..7
  output wire [3:0]              o_asp_count,         //! published path length (entries incl entry 0)
  output wire [3:0]              o_asp_gen,           //! generation (bumps when published path changes)
  // SRP rows of the window's streams. No grant ever comes, so a written row lands nowhere and a status reads 0.
  // Rows: listener stream i has row i, talker stream i has row N_LISTENERS_P - 1 + i. Stream 0 of both has no row
  // here, except a listener stream 0 with SRP_LSN0_ROW_P.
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
  //! another master had the port for one grant: what i_srp_ctx_rd_* show is not the row selected here
  input  wire                    i_srp_ctx_stolen,
  input  wire [63:0]             i_srp_ctx_rd_sid,
  input  wire [15:0]             i_srp_ctx_rd_stat, //! {valid,dir,declared,reg,ready,failed,decl[1:0],code[7:0]}

  // ---- protocol-processor control plane (0x920 window) ----
  output wire                    o_pp_enable,       //! PP_CTRL[0]: start the entity
  output wire                    o_pp_restore_go,   //! PP_CTRL[1]: start to restore the saved state
  // Access to the processor's own registers. One at a time: an AXI read must not wait for the processor, so
  // software writes the address, polls PP_STAT[0] and then reads the word.
  output wire                    o_pp_req,          //! single-cycle request strobe
  output wire                    o_pp_we,           //! 1 = write
  output wire [19:0]             o_pp_addr,         //! 20-bit side-port WORD address
  output wire [31:0]             o_pp_wdata,        //! write data
  input  wire [31:0]             i_pp_rdata,        //! read data, valid with ack
  input  wire                    i_pp_ack,          //! completion strobe
  input  wire                    i_pp_err,          //! access refused (with ack)
  // Restoring the saved state (docs/design/SAVED_STATE_MATERIALIZATION.md). Busy, done, fail and blank cover the
  // processor's restore and that of the channel maps (#637).
  input  wire                    i_pp_restore_busy,   //! it runs
  input  wire                    i_pp_restore_done,   //! it ended, also when there was nothing to restore
  input  wire                    i_pp_restore_fail,   //! it failed, or ran without a memory
  input  wire                    i_pp_nvm_backed,     //! there is a memory for the saved state
  input  wire                    i_pp_nvm_blank,      //! it holds no valid record
  input  wire                    i_pp_restore_closed, //! PP_STAT[16]: given up; the entity stays off until a reset
  input  wire                    i_pp_restore_rb,     //! PP_STAT[17]: rolled back to the defaults
  input  wire [2:0]              i_pp_rs_cause,       //! PP_STAT[20:18]: why the restore of the settings failed
  input  wire [1:0]              i_pp_restore_cause,  //! PP_STAT[22:21]: why the restore of the bindings failed
  input  wire                    i_pp_nvm_alarm,      //! PP_STAT[4], a producer ran out of write attempts
  // Is the state saved? Yes, when backed is 1 and dirty, stale and pend are 0
  // (docs/design/SAVED_STATE_SNAPSHOT_OWNERSHIP.md section 6.1).
  input  wire                    i_pp_nvm_dirty,      //! PP_STAT[8]: the image in memory holds changes that the flash does not
  input  wire                    i_pp_nvm_stale,      //! PP_STAT[9]: a lost write has not been made good
  input  wire                    i_pp_nvm_img_valid,  //! PP_STAT[10]: the firmware has checked the image
  input  wire                    i_pp_nvm_pend,       //! PP_STAT[11]: an accepted change has not reached the image; 1 after reset until the image is loaded
  input  wire [3:0]              i_pp_nvm_verdict,    //! PP_STAT[15:12]
  // The words of the saved-state backend, chosen by PP_NVM_SEL. A read is answered in the same cycle.
  output wire                    o_pp_nvm_csr_sel,    //! control-face access
  output wire                    o_pp_nvm_csr_we,     //! 1 = write
  output wire [5:0]              o_pp_nvm_csr_addr,   //! the backend word index
  output wire [31:0]             o_pp_nvm_csr_wdata,  //! write data
  input  wire [31:0]             i_pp_nvm_csr_rdata,  //! read data, the same cycle
  input  wire [15:0]             i_pp_rx_frames,    //! control frames handed to the PP
  input  wire [7:0]              i_pp_rx_drops,     //! control frames lost to a full FIFO, or longer than the FIFO
  input  wire [15:0]             i_pp_tx_frames,    //! frames the PP WOULD have sent

  // ---- interrupt (REQ-CSR-04). IRQ_STATUS[0] has no event and stays 0 ----
  input  wire                    i_evt_link_change,   //! Event: link/speed change (sets IRQ_STATUS[1])
  input  wire                    i_evt_rmon_rollover, //! Event: RMON counter rollover (sets IRQ_STATUS[2])
  output wire                    o_eth_guard,         //! ETH_GUARD (0x7D8): 1 = PHY_RESET and LINK_CTRL[1] are closed to software. The SoC does not use the port yet (#797)
  output wire                    o_irq                //! Level interrupt to PS = |(IRQ_STATUS & IRQ_MASK)
);

  localparam int NS = 9;                         //! Number of RMON statistics counters
  localparam int QW = (NUM_QUEUES <= 1) ? 1 : $clog2(NUM_QUEUES); //! Queue-index width

  // Byte addresses of the registers. REGISTER_MAP.md has the fields; a name that ends in _BASE or _END bounds a range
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
    // a pulse per second (#260)
    A_PPS_CTRL    = 'h548, A_PPS_TGLO= 'h54C, A_PPS_TGHI = 'h550,
    A_PPS_RDLO    = 'h554, A_PPS_RDHI= 'h558, A_PPS_WIDTH= 'h55C,
    // the entity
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
    // SRP
    A_LWSRP_CTRL  = 'h680, A_LWSRP_VID = 'h684, A_LWSRP_DMLO = 'h688,
    A_LWSRP_DMHI  = 'h68C, A_LWSRP_TSPEC = 'h690,
    A_LWSRP_STATUS= 'h694, A_LWSRP_SLOPE = 'h698, A_LWSRP_CNT = 'h69C,
    A_LWSRP_LAT   = 'h6A0,
    // ACMP listener and stream receiver (RO)
    A_ACMPL_STATE = 'h6A4, A_ACMPL_TKLO = 'h6A8, A_ACMPL_TKHI = 'h6AC,
    A_ACMPL_CNT   = 'h6B0, A_ACMPL_TUID = 'h6B4,
    A_AVTPRX_STAT = 'h6B8, A_AVTPRX_FRX = 'h6BC, A_AVTPRX_ERR = 'h6C0,
    A_PCMRX_CNT   = 'h6C4, A_PCMRX_TS   = 'h6C8,
    A_MAAP_CTRL   = 'h6CC, A_MAAP_STAT0 = 'h6D0, A_MAAP_STAT1 = 'h6D4,
    A_I2SPB_STAT  = 'h6D8, A_TONE_CTRL = 'h6DC, A_I2SPB_TRIM = 'h6E0,
    A_GPTP_PDELAY = 'h6E4,   //! propagation delay to the gPTP neighbour
    A_ACMPL_DBG   = 'h6E8,   //! no source
    A_AVTPRX_TSD  = 'h6EC,   //! RO live: signed ts_delta at last accepted PDU
    A_I2SPB_DBG   = 'h6F0,   //! RO live: the 32 bits of the last left half-frame at the DAC pin
    A_CTLR_DIAG   = 'h6F4,   //! no source (#548). 0x6F8 and 0x6FC are the last free words here
    // ---- 0x700 RX dest-MAC TCAM filter ----
    A_TCAM_CTRL   = 'h700, A_TCAM_KLO = 'h704, A_TCAM_KHI = 'h708, A_TCAM_MLO  = 'h70C,
    A_TCAM_MHI    = 'h710, A_TCAM_ACT = 'h714, A_TCAM_CMD = 'h718;
  localparam [ADDR_WIDTH-1:0] A_LINK_CTRL = 'h71C;   //! [0] firmware link qualification, [1] manual MAC reinit
  localparam [ADDR_WIDTH-1:0] A_RST_EPOCH = 'h720;   //! RO live: how often this block came out of reset
  localparam [ADDR_WIDTH-1:0] A_ENT_NAME_LO = 'h724; //! entity_name chars 0-3 (board name; 0 = ROM name)
  localparam [ADDR_WIDTH-1:0] A_ENT_NAME_HI = 'h728; //! entity_name chars 4-7
  localparam [ADDR_WIDTH-1:0] A_LPF_CTRL   = 'h72C;  //! [0] playback biquad LPF enable (default 1)
  localparam [ADDR_WIDTH-1:0] A_AS2_LO     = 'h730;  //! clockIdentity of the gPTP parent [31:0]
  localparam [ADDR_WIDTH-1:0] A_AS2_HI     = 'h734;  //! ...[63:32]
  localparam [ADDR_WIDTH-1:0] A_CRF_CTRL   = 'h738;  //! [0] CRF sink en; RO [31] locked
  localparam [ADDR_WIDTH-1:0] A_CRF_SIDLO  = 'h73C;  //! CRF stream_id [31:0]
  localparam [ADDR_WIDTH-1:0] A_CRF_SIDHI  = 'h740;  //! CRF stream_id [63:32]
  localparam [ADDR_WIDTH-1:0] A_CRF_DELTA  = 'h744;  //! RO signed crf_ts - ptp_now
  localparam [ADDR_WIDTH-1:0] A_CRF_RATE   = 'h748;  //! RO signed ns err / 512 ms
  localparam [ADDR_WIDTH-1:0] A_CRF_STATUS = 'h74C;  //! RO {pdu16, fmt_err8, seq_err8}
  localparam [ADDR_WIDTH-1:0] A_CRFT_CTRL  = 'h750;  //! [1:0] RW, status above them
  localparam [ADDR_WIDTH-1:0] A_CRFT_SIDLO = 'h754;  //! CRF talker stream_id [31:0]
  localparam [ADDR_WIDTH-1:0] A_CRFT_SIDHI = 'h758;  //! CRF talker stream_id [63:32]
  localparam [ADDR_WIDTH-1:0] A_CRFT_DMLO  = 'h75C;  //! CRF talker DMAC [31:0]
  localparam [ADDR_WIDTH-1:0] A_CRFT_DMHI  = 'h760;  //! CRF talker DMAC [47:32]
  localparam [ADDR_WIDTH-1:0] A_CRFT_COUNT = 'h764;  //! RO live: CRF PDUs emitted
  localparam [ADDR_WIDTH-1:0] A_BDBG0 = 'h768;  //! BDBG0 to BDBG2: no source
  localparam [ADDR_WIDTH-1:0] A_BDBG1 = 'h76C;
  localparam [ADDR_WIDTH-1:0] A_BDBG2 = 'h770;
  localparam [ADDR_WIDTH-1:0] A_LINKG_STAT = 'h774;  //! RO live: link guard {bounce16, flags, alive}
  localparam [ADDR_WIDTH-1:0] A_CLKV_CTRL  = 'h778;  //! reads 0, and a write does nothing
  localparam [ADDR_WIDTH-1:0] A_CLKV_STAT  = 'h77C;  //! RO live: is the clock valid
  localparam [ADDR_WIDTH-1:0] A_CLKV_TUCNT = 'h780;  //! RO live: TIMESTAMP_UNCERTAIN (Milan Table 5.4), counted in 1 s intervals in which tu was set
  localparam [ADDR_WIDTH-1:0] A_TXARB_DIAG = 'h784;  //! RO live: locks of the transmit arbiters {0xA7, stall8, abort8, locked8}
  localparam [ADDR_WIDTH-1:0] A_LWSRP_DOM = 'h788;   //! RO live: the SRP domain in use; [24] = 0: the defaults, no neighbour has declared one
  // ACMP restore. No reader: a commit stays busy for ever
  localparam [ADDR_WIDTH-1:0] A_REST_TKLO = 'h7A0;   //! saved talker_entity_id [31:0]
  localparam [ADDR_WIDTH-1:0] A_REST_TKHI = 'h7A4;   //! saved talker_entity_id [63:32]
  localparam [ADDR_WIDTH-1:0] A_REST_META = 'h7A8;   //! {vlan[27:16] informational (ignored on load), tuid[15:0]}
  localparam [ADDR_WIDTH-1:0] A_REST_CTLO = 'h7AC;   //! saved controller_entity_id [31:0]
  localparam [ADDR_WIDTH-1:0] A_REST_CTHI = 'h7B0;   //! saved controller_entity_id [63:32]
  localparam [ADDR_WIDTH-1:0] A_REST_CMD  = 'h7B4;   //! W: [31] W1S commit, [23:8] binding flags, [3:0] sink idx; R live: {[31] busy, [30] done, [9:8] status, [3:0] idx}
  // Restore of a saved image. No reader
  localparam [ADDR_WIDTH-1:0] A_JNL_CTRL = 'h7B8;   //! W1S: [0] start, [1] end, [2] abort; R: {stat[31:30], 0}
  localparam [ADDR_WIDTH-1:0] A_JNL_DATA = 'h7BC;   //! W: next 32-bit image word (write-only)
  localparam [ADDR_WIDTH-1:0] A_JNL_STAT = 'h7C0;   //! RO live: engine status/verdict word
  localparam [ADDR_WIDTH-1:0] A_JNL_SEQ  = 'h7C4;   //! RO live: last ACCEPTED image's SEQ watermark
  // Restore of names, formats and other settings. No reader
  localparam [ADDR_WIDTH-1:0] A_AEMP_SEL   = 'h7C8;  //! W: {desc_type[31:16], index[15:0]}
  localparam [ADDR_WIDTH-1:0] A_AEMP_FIELD = 'h7CC;  //! W: [2:0] 0 format, 1 sampling rate, 2 clock source
  localparam [ADDR_WIDTH-1:0] A_AEMP_DATA  = 'h7D0;  //! W: payload word, MSW first (write-only)
  localparam [ADDR_WIDTH-1:0] A_AEMP_CTRL  = 'h7D4;  //! W1S: [0] commit, [1] abort; R live: engine status/verdict
  //! Ethernet guard. While [0] is 1, software cannot reset the PHY or the MAC and so cannot stop the streams by
  //! accident. Writing 32'h554E_4C4B ("UNLK") opens it; any other write closes it. The hardware's own link guard
  //! does not ask it.
  localparam [ADDR_WIDTH-1:0] A_ETH_GUARD  = 'h7D8;
  // The path trace. Reads show count and generation; the two address words are kept and read 0
  localparam [ADDR_WIDTH-1:0] A_ASP_LO  = 'h7DC;
  localparam [ADDR_WIDTH-1:0] A_ASP_HI  = 'h7E0;
  localparam [ADDR_WIDTH-1:0] A_ASP_CMD = 'h7E4;
  // What the gPTP engine lost (#207): counters that wrap, so read twice and take the difference
  localparam [ADDR_WIDTH-1:0] A_GPTP_DROPW = 'h7E8;  //! RO live {tap_drop16, rx_drop16}
  localparam [ADDR_WIDTH-1:0] A_GPTP_DROPE = 'h7EC;  //! RO live {txts_lost16, ev_drop16}
  localparam [ADDR_WIDTH-1:0] A_GPTP_LAT   = 'h7F0;  //! RO live {ingress_ns16, egress_ns16}: the corrections in force (#358)

  // From 0x800 on a word has no copy in the block RAM, so a register needs an arm of its own in read_mux and a term
  // in rd_in_window. Without the term it reads 0.
  localparam [ADDR_WIDTH-1:0] A_MCSRV_STAT = 'h8F8;  //! RO live: media-clock servo {trim16, flags, state3}
  localparam [ADDR_WIDTH-1:0] A_MCSRV_CTRL = 'h8FC;  //! RW: [0] ps_invert, [1] auto_repair
  localparam [ADDR_WIDTH-1:0] A_LTAP_CTRL = 'h870;   //! RW: [1] enable (def 1); W1S [0] clear stats. RO: {stage/active status}
  localparam [ADDR_WIDTH-1:0] A_LTAP_BASE = 'h874;   //! first of the 16 words of the latency taps
  localparam [ADDR_WIDTH-1:0] A_LTAP_END  = 'h8B4;
  localparam [ADDR_WIDTH-1:0] A_APRB_BASE = 'h8B4;   //! first of the 5 words of the stream parser
  localparam [ADDR_WIDTH-1:0] A_APRB_END  = 'h8C8;
  // three words of a removed block; they read 0
  localparam [ADDR_WIDTH-1:0] A_RSVD_GAP_BASE = 'h8C8;
  localparam [ADDR_WIDTH-1:0] A_RSVD_GAP_END  = 'h8D4;
  localparam [ADDR_WIDTH-1:0] A_SLIP_LB  = 'h8D4;   //! RO live: {lb_skip16, lb_dup16}
  localparam [ADDR_WIDTH-1:0] A_SLIP_TDM = 'h8D8;   //! RO live: {tdm_skip16, tdm_dup16}
  localparam logic [ADDR_WIDTH-1:0] A_RENDER_STAT = 'h8DC; //! RO live: #443 render state
  localparam logic [ADDR_WIDTH-1:0] A_AAFM_STAT = 'h8E0; //! RO live: AAF clock meter (#629)
  localparam logic [ADDR_WIDTH-1:0] A_AAFM_RATE = 'h8E4; //! RO live: its rate
  // Channel-map RAMs (docs/CHANNEL_MAP_64.md section 6)
  localparam [ADDR_WIDTH-1:0] A_CHMAP_CTRL = 'h900;  //! RW: [0] opens the write port
  localparam [ADDR_WIDTH-1:0] A_CHMAP_SEL  = 'h904;  //! RW: [5:0] entry idx, [8] side (0=render,1=capture)
  localparam [ADDR_WIDTH-1:0] A_CHMAP_WORD = 'h908;  //! RW: [15:0] map word; a write goes into the RAM. A read gives the last word written here, not the RAM
  localparam [ADDR_WIDTH-1:0] A_CHMAP_STAT = 'h90C;  //! RO: [15:0] commits, [23:16] refused
  localparam [ADDR_WIDTH-1:0] A_CHMAP_SNAP = 'h910;  //! W1S [0]: read the RAM's entry that SEL names; R: status
  localparam [ADDR_WIDTH-1:0] A_CHMAP_LOOP = 'h914;  //! RO: the entry that was read, or CHMAP_LOOP_POISON_C
  // The protocol processor. PP_STAT[31:24] is a constant, so a 0 there means that the block is not built
  localparam [ADDR_WIDTH-1:0] A_PP_CTRL   = 'h920;  //! RW: [0] enable (entity_enable), [1] restore_go
  localparam [ADDR_WIDTH-1:0] A_PP_STAT   = 'h924;
  localparam [ADDR_WIDTH-1:0] A_PP_SPADDR = 'h928;  //! RW: [19:0] word address in the processor; a write starts a read of it
  localparam [ADDR_WIDTH-1:0] A_PP_SPDATA = 'h92C;  //! RW: read = what the last read brought; write = write to that address
  localparam [ADDR_WIDTH-1:0] A_PP_DIAG   = 'h930;  //! RO: {tx_frames[15:0], drops[7:0], rx_frames[7:0]}
  // The saved-state backend. docs/design/SAVED_STATE_SNAPSHOT_OWNERSHIP.md section 5.1 has its words
  localparam [ADDR_WIDTH-1:0] A_PP_NVM_SEL  = 'h934;  //! RW: [5:0] backend word index
  localparam [ADDR_WIDTH-1:0] A_PP_NVM_DATA = 'h938;  //! RW: the word SEL names
  localparam [ADDR_WIDTH-1:0] A_PP_NVM_STAT = 'h93C;  //! R: status word; W1P: strobes
  localparam [5:0] PP_NVM_W_STAT_C = 6'd3;  //! the backend's status word index
  localparam [5:0] PP_NVM_W_ACK_C  = 6'd4;  //! the backend's strobe word index
  localparam logic [7:0] PP_PRESENT_TAG_C = 8'h5B;
  //! How long to wait for the map RAM's answer. It comes one cycle after the request; the limit is there for a read
  //! port that CHMAP_RDBK_P promises and nobody connected.
  localparam logic [3:0] CHMAP_RD_WDOG_C = 4'd15;
  localparam logic [1:0] CHMAP_RDBK_C = 2'(CHMAP_RDBK_P);
  localparam logic [7:0] CHMAP_SNAP_TAG_C = 8'hC5;  //! CHMAP_SNAP[31:24], constant for the same reason
  localparam logic [31:0] CHMAP_LOOP_POISON_C = 32'hDEAD_DEAD;  //! "nothing was read": 0 would be a valid map entry
  // The window: STRM_SEL names one stream, and the words from 0x810 on show it. For stream 0 they are the flat
  // registers of older firmware under a second address. A stream that does not exist reads 0 and ignores writes.
  localparam [ADDR_WIDTH-1:0] A_STRM_SEL     = 'h800; //! RW live: [3:0] idx, [8] dir (0=listener, 1=talker), [9] SRP row of listener stream 0 (see strm_lsn0_r)
  localparam [ADDR_WIDTH-1:0] A_STRM_SNAP    = 'h804; //! W1S [0]: latch STATE, CNT0..9 and PDUS together; R [0] busy
  localparam [ADDR_WIDTH-1:0] A_STRMW_CTRL   = 'h810; //! [0] en, [2:1] route (listener) / [0] en (talker, idx0 = AAF_CTRL[0] alias)
  localparam [ADDR_WIDTH-1:0] A_STRMW_SID_LO = 'h814; //! stream_id (talker RW / listener-bound RO)
  localparam [ADDR_WIDTH-1:0] A_STRMW_SID_HI = 'h818;
  localparam [ADDR_WIDTH-1:0] A_STRMW_DMAC_LO= 'h81C; //! stream DMAC (talker idx0 = AAF_DMLO/HI alias)
  localparam [ADDR_WIDTH-1:0] A_STRMW_DMAC_HI= 'h820;
  localparam [ADDR_WIDTH-1:0] A_STRMW_FMT_LO = 'h824; //! current stream format (LCTX w2/w3)
  localparam [ADDR_WIDTH-1:0] A_STRMW_FMT_HI = 'h828;
  localparam [ADDR_WIDTH-1:0] A_STRMW_STATE  = 'h82C; //! RO (snap-latched): packed per-stream state
  localparam [ADDR_WIDTH-1:0] A_STRMW_CNT0   = 'h830; //! RO (snap-latched): the ten counters of IEEE 1722.1 Table 7-157
  localparam [ADDR_WIDTH-1:0] A_STRMW_CNT_END= 'h858;
  localparam [ADDR_WIDTH-1:0] A_STRMW_PDUS   = 'h858; //! RO (snap-latched): {drops,pdus} (listener) / frames_sent (talker)
  localparam [ADDR_WIDTH-1:0] A_STRMW_SRP    = 'h85C; //! RO live: per-stream SRP status (idx0 = 0x694 alias)
  localparam [ADDR_WIDTH-1:0] A_STRMW_CTLR_LO= 'h860; //! CTLR and BIND: no source
  localparam [ADDR_WIDTH-1:0] A_STRMW_CTLR_HI= 'h864;
  localparam [ADDR_WIDTH-1:0] A_STRMW_BIND   = 'h868;
  localparam [ADDR_WIDTH-1:0] A_STRMW_END    = 'h870;
  localparam [ADDR_WIDTH-1:0] A_STATS_BASE = 'h210;                        //! STAT0 base; STAT0..8 at stride 4
  localparam [ADDR_WIDTH-1:0] A_CBS_BASE   = 'h400;                        //! CBS queue 0 base; stride 0x20
  localparam [ADDR_WIDTH-1:0] A_STATS_END  = A_STATS_BASE + ADDR_WIDTH'(NS*4);          //! One past last STAT
  localparam [ADDR_WIDTH-1:0] A_CBS_END    = A_CBS_BASE   + ADDR_WIDTH'(NUM_QUEUES*32); //! One past last CBS reg

  // ==========================================================================
  //  AXI4-Lite handshake: one read and one write at a time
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
  logic        lctx_wr_p_r;              //! a write to the listener engine waits
  logic [7:0]  lctx_wr_addr_r;
  logic [31:0] lctx_wr_data_r;
  logic        tctx_wr_p_r;              //! a write to the talker engine waits
  logic [6:0]  tctx_wr_addr_r;
  logic [31:0] tctx_wr_data_r;
  logic        snap_busy_r;              //! SNAP burst in flight
  logic        rds_busy_r;               //! a read of an engine's RAM waits
  logic        rds_dir_r;
  logic [1:0]  rds_cyc_r;
  //! the selected stream exists. If not, the window reads 0 and ignores writes
  wire win_in_range_w = strm_dir_r ? (32'(strm_idx_r) < N_TALKERS_P)
                                   : (32'(strm_idx_r) < N_LISTENERS_P);

  // A write to an engine must be taken before the next AXI write comes, or that one would replace it
  wire wr_fire = s_axi_awvalid && s_axi_wvalid && !b_valid && !sweep_busy &&
                 !lctx_wr_p_r && !tctx_wr_p_r;
  wire rd_fire = s_axi_arvalid && !r_valid && !rd_pend && !rd_pend2 && !rds_busy_r &&
                 !sweep_busy;
  wire [ADDR_WIDTH-1:0] wr_addr = s_axi_awaddr;             //! Decoded write address
  wire [ADDR_WIDTH-1:0] rd_addr = s_axi_araddr;             //! Decoded read address

  // The words that an engine's RAM answers. During a snapshot they read 0: software waits for STRM_SNAP[0] first
  wire rd_win_w = (rd_addr >= A_STRM_SEL) && (rd_addr < A_STRMW_END);
  wire rd_is_slow_w = rd_win_w && win_in_range_w && !snap_busy_r &&
      (!strm_dir_r
        ? (rd_addr == A_STRMW_CTRL || rd_addr == A_STRMW_FMT_LO ||
           rd_addr == A_STRMW_FMT_HI)
        : ((strm_idx_r != 4'd0) &&
           (rd_addr == A_STRMW_CTRL || rd_addr == A_STRMW_DMAC_LO ||
            rd_addr == A_STRMW_DMAC_HI)));
  // An engine's answer counts only after 4 cycles (see the ports)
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
  //! quasi_static: software writes the register before it starts what the register sets, and seldom later, and its
  //! readers take it as a level. The tag gives its value four clocks to arrive (sw/litex/clock_constraints.tcl), so
  //! its bits may arrive in different cycles. Never tag a strobe, a handshake, an event bit, or a value that is
  //! compared with a frame or counted: a half-changed value would look like an event. In doubt, no tag.
  (* quasi_static = "yes" *) logic [31:0] mac_ifg;   //! MAC_IFG: inter-frame gap (bytes)
  (* quasi_static = "yes" *) logic [31:0] mac_alo;   //! MAC_ADDR_LO: station MAC [31:0]
  (* quasi_static = "yes" *) logic [31:0] mac_ahi;   //! MAC_ADDR_HI: station MAC [47:32]
  (* quasi_static = "yes" *) logic [31:0] mc_lo;     //! MC_HASH_LO: multicast hash [31:0]
  (* quasi_static = "yes" *) logic [31:0] mc_hi;     //! MC_HASH_HI: multicast hash [63:32]
  logic [31:0] phy_rst;                  //! PHY_RESET: PHY reset (active-low bit 0)
  logic        eth_guard;                //! ETH_GUARD[0]: 1 = CPU eth levers refused
  logic [31:0] ptp_ctrl;                 //! PTP_CTRL: PTP clock enable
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
  logic pps_arm_p;                       //! PPS target arm strobe (1 cycle)

  // ADP advertiser identity/control registers (0x600 group)
  logic [31:0] adp_ctrl;                 //! ADP_CTRL: [0]=enable, [12:8]=valid_time
  logic [7:0]  adp_disc_seen_cnt_r;      //! A_ADP_DIAG2[23:16]: ENTITY_DISCOVERs seen on the wire (any target)
  logic [31:0] aaf_ctrl, aaf_dmlo, aaf_dmhi; //! AAF talker: ctrl {vid[27:16], bypass[1], en[0]}, DMAC
  logic [31:0] acmp_lobs;                    //! A_ACMP_LOBS: [0] listener_observed override
  logic [31:0] lwsrp_ctrl;               //! LWSRP_CTRL: [0]=en, [1]=talker, [4:2]=classA queue, [5]=declare-always bypass (reset 0)
  logic [31:0] maap_ctrl;
  // Off until the firmware has set them: it knows the VID and how many addresses this device needs
  localparam logic [31:0] AAF_CTRL_RST_C = 32'd0;
  localparam logic [31:0] MAAP_CTRL_RST_C = 32'd0;
  logic [31:0] link_ctrl;               //! LINK_CTRL: [0] sw_link
  logic [31:0] ent_name_lo, ent_name_hi; //! board-name overlay chars
  logic [31:0] lpf_ctrl;                 //! LPF_CTRL
  logic [31:0] crf_ctrl, crf_sidlo, crf_sidhi;   //! CRF sink CSRs
  logic [31:0] crft_ctrl, crft_sidlo, crft_sidhi, crft_dmlo, crft_dmhi;  //! CRF talker CSRs
  //! TONE_CTRL: [0] on, [3:1] attenuation in steps of 6 dB, from full scale
  logic [31:0] tone_ctrl;
  logic [31:0] mcsrv_ctrl;               //! MCSRV_CTRL 0x8FC: [0]=ps_invert, [1]=auto_repair enable
  logic        ltap_en_r;                //! LTAP_CTRL[1]: latency-tap measurement enable (reset 1)
  logic        ltap_clr_p;               //! LTAP_CTRL[0] W1S: 1-cycle stats-clear strobe
  logic [31:0] chmap_ctrl;               //! CHMAP_CTRL 0x900: [0]=write port open
  logic [31:0] chmap_sel;                //! CHMAP_SEL 0x904: [5:0]=idx, [8]=side
  logic [31:0] chmap_word;               //! CHMAP_WORD 0x908: the last word written
  logic [15:0] chmap_commits;            //! CHMAP_STAT[15:0]: committed CSR writes (wraps)
  logic [7:0]  chmap_refused;            //! CHMAP_STAT[23:16]: refused writes (saturates)
  logic        chmap_wr_p;               //! one-cycle map-word write strobe
  // Reading a channel-map RAM (chmap_rd_S)
  logic        cmrd_busy_r;              //! a readback request is in flight
  logic        cmrd_flush_r;             //! first cycle: a valid can still belong to the request before
  logic        cmrd_valid_r;             //! the last read brought an entry
  logic        cmrd_to_r;                //! it got no answer
  logic        cmrd_unsup_r;             //! it was refused: this RAM has no read port here
  logic        cmrd_armed_r;             //! there was a read since reset
  logic        cmrd_side_r;              //! side latched at arm time
  logic [5:0]  cmrd_addr_r;              //! entry index latched at arm time
  logic [15:0] cmrd_data_r;              //! the fabric's map word (valid only with cmrd_valid_r)
  logic [3:0]  cmrd_wd_r;                //! handshake watchdog

  wire [31:0] chmap_snap_rd_w = {CHMAP_SNAP_TAG_C,              // [31:24]
                                 1'b0,                          // [23]
                                 cmrd_side_r, cmrd_addr_r,      // [22:16]
                                 6'd0,                          // [15:10]
                                 CHMAP_RDBK_C,                  // [9:8]
                                 3'd0,                          // [7:5]
                                 cmrd_armed_r, cmrd_unsup_r,    // [4:3]
                                 cmrd_to_r, cmrd_valid_r,       // [2:1]
                                 cmrd_busy_r};                  // [0]
  //! CHMAP_LOOP 0x914 read view.
  //! 0 is a valid entry, so without one the word is CHMAP_LOOP_POISON_C. [26] is 1 on each entry that was read.
  //! [18] suspect: some channel plays the loopback, and no sample has ever come over it. Only the capture RAM knows
  //! that, so [18:16] mean something only where [27] is 1.
  wire [31:0] chmap_loop_rd_w = cmrd_valid_r
      ? {4'd0,                                                  // [31:28]
         cmrd_side_r & CHMAP_RDBK_C[1],                         // [27] mask_valid
         1'b1,                                                  // [26] valid
         cmrd_addr_r, cmrd_side_r,                              // [25:19]
         cmrd_data_r[13] & ~cmrd_data_r[14],                    // [18] suspect
         cmrd_data_r[14], cmrd_data_r[13],                      // [17] fed, [16] mapped
         cmrd_data_r}                                           // [15:0] raw
      : CHMAP_LOOP_POISON_C;
  // A clockIdentity has two halves and changes at any time. The first half that is read keeps the whole, in either
  // order, for the read of the other half (gptp_live_read_snapshot).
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
  // ADP_TALK and ADP_LIST have no register: the numbers of streams are fixed when the device is built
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
  // The builder writes both files from the end station's configuration: the reset values of the SRP words, and the
  // numbers of streams. milan_datapath includes the second too, so the device announces the streams that it has.
  `include "gen/lwsrp_csr_defaults.svh"

  `include "gen/adp_shape_defaults.svh"

  localparam logic [31:0] ADP_TALK_C = {ADP_TALKER_CAPS_C,
                                        16'(ADP_TALKER_SRC_C)};
  localparam logic [31:0] ADP_LIST_C = {ADP_LISTENER_CAPS_C,
                                        16'(ADP_LISTENER_SINK_C)};

  logic        strm_lsn0_r;             //! STRM_SEL[9]: the SRP row of listener stream 0. Not simply dir 0 with idx 0: STRM_SEL holds that while nobody uses the window
  logic [31:0] stg_sid_lo_r, stg_sid_hi_r;   //! window write staging: stream_id
  logic [31:0] stg_dmac_lo_r, stg_dmac_hi_r; //! window write staging: DMAC
  // One staging set serves all streams, so stg_sel_r names the stream it was written for. A CTRL write uses it only
  // for that stream, and a word for another stream clears the other three words. Otherwise a stream could start
  // with the stream_id of another one.
  logic [4:0]  stg_sel_r;
  logic        stg_vld_r;
  // SRP row of the selected stream (strm_srp_master_S)
  logic        srp_wr_pend_r;            //! a row write awaits its grant
  logic        srp_wr_valid_r;           //! record valid (CTRL.en at commit)
  logic        srp_wr_dir_r;             //! ctx encoding (0=talker,1=listener)
  logic [4:0]  srp_wr_row_r;
  logic [63:0] srp_wr_sid_r;
  logic [47:0] srp_wr_dmac_r;
  logic        srp_cmd_was_wr_r;         //! the request that is granted now was a write
  logic        srp_fresh_r;              //! i_srp_ctx_rd_* match the selection
  // ACMP state of the selected listener stream (strm_acmp_master_S)
  logic        acmp_fresh_r;
  logic [63:0] acmp_sid_q_r;
  logic [47:0] acmp_dmac_q_r;
  logic [2:0]  acmp_state_q_r;
  logic [1:0]  acmp_probing_q_r;
  logic [4:0]  acmp_status_q_r;
  logic [63:0] acmp_ctlr_q_r;
  logic [15:0] acmp_flags_q_r;
  logic [15:0] acmp_tuid_q_r;
  // Restore groups: 0x7B8, 0x7C8 and 0x7A0
  logic        jnl_start_p, jnl_wr_p, jnl_end_p, jnl_abort_p;
  logic [31:0] jnl_data_r;
  logic        aemp_sel_p, aemp_field_p, aemp_data_p;
  logic        aemp_commit_p, aemp_abort_p;
  logic [31:0] aemp_wdata_r;
  logic [31:0] rest_tklo, rest_tkhi, rest_meta, rest_ctlo, rest_cthi;
  logic        rest_pend_r, rest_done_r;
  logic [1:0]  rest_stat_r;
  logic [3:0]  rest_idx_r;
  logic [15:0] rest_flags_r;
  // What the last snapshot caught: [0] STATE, [1] to [10] the counters, [11] PDUS. A counter word is stored as it
  // came; its kind says how it reads.
  logic [31:0] snap_shadow_r [0:11];
  localparam logic [1:0] SK_ZERO_C   = 2'd0;  //! reads 0 (reset, out-of-range SNAP)
  localparam logic [1:0] SK_RAW_C    = 2'd1;  //! reads the stored word
  localparam logic [1:0] SK_POISON_C = 2'd2;  //! reads 0xDEADDEAD: a talker has no such counters
  //! kinds of the words [1] to [10]; [0] and [11] stay SK_ZERO_C and are not used
  logic [1:0]  snap_kind_r [0:11];
  logic [2:0]  snap_st_r;                //! 0 idle,1 done-pulse,2 wait-free,3 arm,4 fetch
  logic        snap_dir_r;
  logic [3:0]  snap_idx_r;
  logic [3:0]  snap_wi_r;                //! burst word index
  logic [1:0]  snap_cyc_r;               //! per-word port-B latency count
  logic [4:0]  snap_word_r;              //! current engine word address
  logic        snap_req_r;               //! o_*_snap_req (dir-steered)
  logic        snap_rden_r;              //! o_*_rd_en during the burst
  logic [31:0] snap_m8_r;                //! LCTX w8 hold (STATE compose)
  // Reading one word of an engine's RAM (strm_slow_rd_S)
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
  localparam bit [4:0] CBS_EN_RST   = 5'b00000;

  integer i;                             //! Loop index for reset/stats iteration

  // The MAC can be reset without this block. Its counts from before are then wrong, so the end of its reset clears
  // the statistics snapshot (register_write).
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

  //! the staging set was written for the selected stream
  wire       stg_hit_w     = stg_vld_r && (stg_sel_r == {strm_dir_r,
                                                         strm_idx_r});

  // Register writes. The order decides when two things meet in one cycle: an event is stored after the write that
  // clears it, so it is not lost, and the end of a MAC reset comes after a statistics snapshot.
  always_ff @(posedge aclk) begin : register_write
    if (!aresetn) begin
      scratch <= 32'h0; irq_mask <= 32'h0; irq_status <= 32'h0;
      mac_ctrl <= 32'h13; mac_ifg <= 32'h0C; mac_alo <= 32'h0; mac_ahi <= 32'h0;
      mc_lo <= 32'h0; mc_hi <= 32'h0; phy_rst <= 32'h1;
      eth_guard <= 1'b1;
      ptp_ctrl <= 32'h1; ptp_incr <= PTP_INCR_RST_C; ptp_adj <= 32'h0;
      ptp_twlo <= 32'h0; ptp_twhi <= 32'h0; ptp_oflo <= 32'h0; ptp_ofhi <= 32'h0;
      pps_ctrl <= 32'h0; pps_tglo <= 32'h0; pps_tghi <= 32'h0;
      ptp_tod_rd <= 64'h0;
      for (i = 0; i < NS; i = i + 1) stat_snap[i] <= 32'h0;
      adp_ctrl <= 32'h0000_0A00;   // enable=0, valid_time=10 (Milan 5.6.2 "shall be set to 10"; validity 20 s)
      aaf_ctrl <= AAF_CTRL_RST_C;
      acmp_lobs <= 32'h0;
      aaf_dmlo <= 32'hF000_FE01;   // MAAP-range default 91:E0:F0:00:FE:01
      aaf_dmhi <= 32'h0000_91E0;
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
      // Its neighbours have no reset; this strobe crosses into the PHC's clock and must not start unknown there.
      pps_arm_p <= 1'b0;
    end else begin
      // command strobes are single-cycle: default low, pulsed by writes below
      stats_snap_p <= 1'b0; stats_rst_p <= 1'b0;
      i2spb_clru_p <= 1'b0; i2spb_clro_p <= 1'b0;
      ptp_load_p <= 1'b0; ptp_adj_p <= 1'b0; ptp_snap_p <= 1'b0;
      pps_arm_p <= 1'b0;
      adp_adv_p <= 1'b0; adp_dep_p <= 1'b0;
      tcam_wr_p <= 1'b0;
      ltap_clr_p <= 1'b0;
      chmap_wr_p <= 1'b0;
      jnl_start_p <= 1'b0; jnl_wr_p <= 1'b0; jnl_end_p <= 1'b0;
      jnl_abort_p <= 1'b0;
      aemp_sel_p <= 1'b0; aemp_field_p <= 1'b0; aemp_data_p <= 1'b0;
      aemp_commit_p <= 1'b0; aemp_abort_p <= 1'b0;
      // These stay up until the engine takes them.
      if (i_lctx_wr_rdy) lctx_wr_p_r <= 1'b0;
      if (i_tctx_wr_rdy) tctx_wr_p_r <= 1'b0;

      // the PHC's answer to PTP_CMD[2], from another clock (REQ-PTP-03, REQ-CSR-03)
      if (i_ptp_tod_valid) ptp_tod_rd <= i_ptp_tod;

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
          // guard closed: the write does nothing, and still answers OKAY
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
          // [1] loads the target, [0] stays. Both may come in one write: the comparator waits for a target, so an
          // enable that arrives first makes no pulse.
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
          // guard closed: the MAC reset, [1], is stored as 0
          A_LINK_CTRL:  link_ctrl  <= eth_guard
                            ? {s_axi_wdata[31:2], 1'b0, s_axi_wdata[0]}
                            : s_axi_wdata;
          A_ETH_GUARD:  eth_guard  <= (s_axi_wdata != 32'h554E_4C4B);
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
          // Refused and counted while the write port is closed, or while a controller holds the entity locked: then
          // Milan 5.4.2.27 and 5.4.2.28 let nobody else change a map.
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
          // a bit in one half clears that half's counter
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
          A_ADP_CCAPS:  adp_ccaps <= s_axi_wdata;
          A_ADP_IDX0:   adp_idx0  <= s_axi_wdata;
          A_ADP_IDX1:   adp_idx1  <= s_axi_wdata;
          A_ADP_ASLO:   adp_aslo  <= s_axi_wdata;
          A_ADP_ASHI:   adp_ashi  <= s_axi_wdata;
          A_ADP_CMD: begin // W1S self-clearing strobes
            if (s_axi_wdata[0]) adp_adv_p <= 1'b1; // advertise now + bump available_index
            if (s_axi_wdata[1]) adp_dep_p <= 1'b1; // send ENTITY_DEPARTING
          end
          // The window. A write goes to the engine that holds the word; for talker stream 0 the flat AAF registers do.
          // stream_id and address are staged as well, and a CTRL write sends them to the SRP row.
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
            if (!stg_hit_w) begin        // the set was another stream's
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
          // saved image (0x7B8)
          A_JNL_CTRL: begin
            jnl_start_p <= s_axi_wdata[0];
            jnl_end_p   <= s_axi_wdata[1];
            jnl_abort_p <= s_axi_wdata[2];
          end
          A_JNL_DATA: begin
            jnl_wr_p   <= 1'b1;
            jnl_data_r <= s_axi_wdata;
          end
          // settings (0x7C8). They do not read back, so nobody can take a refused word for a stored one
          A_AEMP_SEL:   begin aemp_wdata_r <= s_axi_wdata; aemp_sel_p   <= 1'b1; end
          A_AEMP_FIELD: begin aemp_wdata_r <= s_axi_wdata; aemp_field_p <= 1'b1; end
          A_AEMP_DATA:  begin aemp_wdata_r <= s_axi_wdata; aemp_data_p  <= 1'b1; end
          A_AEMP_CTRL: begin
            aemp_commit_p <= s_axi_wdata[0];
            aemp_abort_p  <= s_axi_wdata[1];
          end
          // ACMP restore (0x7A0): a commit is taken only when none is running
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
          default: ;
        endcase
      end

      if (i_acmp_rest_ack && rest_pend_r) begin
        rest_pend_r <= 1'b0;
        rest_done_r <= 1'b1;
        rest_stat_r <= i_acmp_rest_status;
      end

      // Events after the write above: they win over a write that clears them (REQ-CSR-04).
      if (i_evt_link_change)   irq_status[1] <= 1'b1;
      if (i_evt_rmon_rollover) irq_status[2] <= 1'b1;

      if (mac_reinit_rel_w)
        for (i = 0; i < NS; i = i + 1) stat_snap[i] <= 32'h0;
    end
  end

  // ==========================================================================
  //  The stored words' copy in block RAM, and its reset values
  // ==========================================================================

  localparam logic [31:0] VERSION_C = (CTRL_SPLIT_P != 0) ? {VERSION_SPLIT_MAJOR, VERSION[15:0]}
                                                          : VERSION;

  //! the reset value of each word below 0x800. It must agree with register_write; scripts/gen_register_reference.py
  //! refuses a difference
  function automatic [31:0] csr_default(input [10:0] a);
    csr_default = 32'h0;
    unique case (a)
      A_ID[10:0]:         csr_default = 32'h4D49_4C4E;      // "MILN"
      A_VERSION[10:0]:    csr_default = VERSION_C;
      // [8] is 0: there is no queue shaper. [3:0] is the number of queues that have words at 0x400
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
      A_PTP_INCR[10:0]:   csr_default = PTP_INCR_RST_C;
      A_ADP_CTRL[10:0]:   csr_default = 32'h0000_0A00;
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

  //! the word reads back as it was written, so its copy in the block RAM answers it
  function automatic logic is_plain_rw(input [ADDR_WIDTH-1:0] a);
    is_plain_rw = 1'b0;
    unique case (a)
      A_SCRATCH, A_IRQ_MASK,
      A_MAC_CTRL, A_MAC_IFG, A_MAC_ALO, A_MAC_AHI, A_MC_LO, A_MC_HI,
      // Not here: PHY_RST and LINK_CTRL, because the guard can refuse a write, and PPS_CTRL and CRFT_CTRL, because
      // they have live bits
      A_CLS_CTRL, A_CLS_DPCP, A_CLS_MAP, A_CLS_REGEN, A_CLS_TCQ,
      A_PTP_CTRL, A_PTP_INCR, A_PTP_ADJ, A_PTP_TWLO, A_PTP_TWHI,
      A_PTP_OFLO, A_PTP_OFHI, A_PTP_ILAT, A_PTP_ELAT,
      A_PPS_TGLO, A_PPS_TGHI,
      A_ADP_CTRL, A_ADP_EIDLO, A_ADP_EIDHI, A_ADP_MIDLO, A_ADP_MIDHI,
      A_ADP_ECAPS, A_ADP_CCAPS, A_ADP_IDX0, A_ADP_IDX1, A_ADP_ASLO, A_ADP_ASHI,
      A_AAF_CTRL, A_AAF_DMLO, A_AAF_DMHI, A_ACMP_LOBS,
      A_LWSRP_CTRL, A_LWSRP_VID, A_LWSRP_DMLO, A_LWSRP_DMHI,
      A_LWSRP_TSPEC, A_LWSRP_LAT,
      A_TCAM_CTRL, A_TCAM_KLO, A_TCAM_KHI, A_TCAM_MLO, A_TCAM_MHI, A_TCAM_ACT,
      A_MAAP_CTRL, A_TONE_CTRL,
      A_ENT_NAME_LO, A_ENT_NAME_HI, A_LPF_CTRL,
      A_CRF_SIDLO, A_CRF_SIDHI,
      A_CRFT_SIDLO, A_CRFT_SIDHI, A_CRFT_DMLO, A_CRFT_DMHI,
      A_REST_TKLO, A_REST_TKHI, A_REST_META, A_REST_CTLO, A_REST_CTHI:
        is_plain_rw = 1'b1;
      default:
        if (a >= A_CBS_BASE && a < A_CBS_END)
          is_plain_rw = (a[4:0] == 5'h00) || (a[4:0] == 5'h04) ||
                        (a[4:0] == 5'h08) || (a[4:0] == 5'h0C);
    endcase
  endfunction

  // Only bit 0 of CBS_CTRL reads back.
  wire is_cbs_en_wr = (wr_addr >= A_CBS_BASE) && (wr_addr < A_CBS_END) &&
                      (wr_addr[4:0] == 5'h0C);
  wire [31:0] shadow_wval = is_cbs_en_wr ? {31'h0, s_axi_wdata[0]} : s_axi_wdata;

  // Three words of the window are flat AAF registers under a second address: the copy at the flat one must follow.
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

  // One write port, chosen here. Two `if` arms with different addresses would count as two ports, and the memory
  // would be built from LUTs (Synth 8-6849).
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
  //  The protocol processor's words (0x920)
  // ==========================================================================
  // A request that comes while one is running is ignored, so software never takes the answer of one address for
  // that of another.
  logic [31:0] pp_rd_data_w;
  logic        pp_rd_hit_w;

  // the block only gives these registers a scope of their own
  if (1) begin : g_pp_csr
    logic [31:0] pp_ctrl_r;
    logic [19:0] pp_spaddr_r;
    logic [31:0] pp_sprdata_r;
    logic        pp_busy_r, pp_err_r;
    logic        pp_req_r, pp_we_r;
    logic [31:0] pp_wdata_r;
    logic [5:0]  pp_nvm_sel_r;
    //! one write to the backend: to the word SEL names, or to the strobe word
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
            // writing the address reads that word
            A_PP_SPADDR: begin
              pp_spaddr_r <= s_axi_wdata[19:0];
              if (!pp_busy_r) begin
                pp_req_r  <= 1'b1;
                pp_we_r   <= 1'b0;
                pp_busy_r <= 1'b1;
                pp_err_r  <= 1'b0;
              end
            end
            // writing data writes it to that address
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

    // The backend answers a read in the same cycle.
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
  //  Live words
  // ==========================================================================
  logic [31:0] live_mux;
  logic [31:0] strm_mux;
  logic        strm_hit;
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
      // which counters have a source: elsewhere a 0 says nothing
      A_STATS_CAP:  live_mux = i_stats_cap;
      A_PTP_TRLO:   live_mux = ptp_tod_rd[31:0];
      A_PTP_TRHI:   live_mux = ptp_tod_rd[63:32];
      // [16]: the comparator is built; [0]: it is switched on
      A_PPS_CTRL:   live_mux = {15'h0, PPS_P, 14'h0, 1'b0, pps_ctrl[0] & PPS_P};
      // the target in use: it moves by one second with each pulse
      A_PPS_RDLO:   live_mux = i_pps_target_rd_ns[31:0];
      A_PPS_RDHI:   live_mux = i_pps_target_rd_ns[63:32];
      A_PPS_WIDTH:  live_mux = PPS_P ? 32'(PPS_WIDTH_CYC_P) : 32'h0;
      A_ADP_STATUS: live_mux = i_adp_available_index;       // RO available_index
      // Without the gPTP engine these read 0, whatever was written: software cannot make up a grandmaster.
      A_ADP_GMLO: begin
        if (GPTP_PLANE_EN_P) live_mux = gptp_gm_rd_snap_r[31:0];
        else                 live_mux = 32'd0;
      end
      A_ADP_GMHI: begin
        if (GPTP_PLANE_EN_P) live_mux = gptp_gm_rd_snap_r[63:32];
        else                 live_mux = 32'd0;
      end
      // the engine knows only domain 0 (IEEE 802.1AS 8.1)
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
      A_ADP_DIAG2:  live_mux = {i_adp_state, i_adp_last_msg, adp_disc_seen_cnt_r,
                                i_adp_disc_rx_cnt, i_adp_sent_cnt};
      A_AECP_STAT0: live_mux = {15'd0, i_aecp_locked, i_aecp_cmd_count};
      A_AECP_STAT1: live_mux = {i_aecp_resp_count, i_aecp_current_config};
      A_ACMP_STAT:  live_mux = {i_acmp_resp_count, i_acmp_cmd_count};
      // the registers themselves: a write that the guard refused must not read back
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
      A_CRFT_CTRL:  live_mux = {i_crft_stat[31:2], crft_ctrl[1:0]};
      A_JNL_CTRL:   live_mux = {i_jnl_stat[31:30], 30'd0};
      A_JNL_STAT:   live_mux = i_jnl_stat;
      A_JNL_SEQ:    live_mux = i_jnl_seq;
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
      A_LTAP_CTRL:  live_mux = i_ltap_status | {30'd0, ltap_en_r, 1'b0};
      A_CHMAP_CTRL: live_mux = chmap_ctrl;
      A_CHMAP_SEL:  live_mux = chmap_sel;
      A_CHMAP_WORD: live_mux = {16'd0, chmap_word[15:0]};
      A_CHMAP_STAT: live_mux = {8'd0, chmap_refused, chmap_commits};
      A_CHMAP_SNAP: live_mux = chmap_snap_rd_w;
      A_CHMAP_LOOP: live_mux = chmap_loop_rd_w;
      A_I2SPB_DBG:  live_mux = i_i2spb_dbg;
      A_CTLR_DIAG:  live_mux = i_ctlr_diag;
      A_REST_CMD:   live_mux = {rest_pend_r, rest_done_r, 20'd0,
                                rest_stat_r, 4'd0, rest_idx_r};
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
          live_mux = strm_mux;
        else
          live_hit = 1'b0;                //! -> shadow (or 0 above the window)
      end
    endcase
    // After the case, because these addresses lie in the channel-map range above, which would answer 0.
    if (pp_rd_hit_w) begin
      live_mux = pp_rd_data_w;
      live_hit = 1'b1;
    end
  end

  // ==========================================================================
  //  Words of the 0x800 window that need no engine's RAM
  // ==========================================================================
  //! the station's address in the order of the wire; the stream_id of talker stream 0 starts with it
  wire [47:0] mac_wire_w = {mac_alo[7:0], mac_alo[15:8], mac_alo[23:16],
                            mac_alo[31:24], mac_ahi[7:0], mac_ahi[15:8]};
  //! listener stream 0 is selected by its own SRP row, and it has one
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
        // a talker's format is AECP's; a listener's comes from the engine (strm_slow_rd_S)
        A_STRMW_FMT_LO, A_STRMW_FMT_HI:
          if (strm_dir_r) strm_mux = 32'hDEAD_DEAD;
        A_STRMW_SRP:
          // stream 0 shows 0x694, unless its own SRP row is selected
          strm_mux = ((strm_idx_r == 4'd0) && !srp_idx0_ls_w)
                     ? i_lwsrp_status                        // = 0x694
                     : (srp_fresh_r ? {16'd0, i_srp_ctx_rd_stat} : 32'd0);
        A_STRMW_CTLR_LO:
          strm_mux = !strm_dir_r
              ? (acmp_fresh_r ? acmp_ctlr_q_r[31:0] : 32'd0)
              : 32'hDEAD_DEAD;           // a talker has no such word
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
            unique case (snap_kind_r[1 + 32'(coff[5:2])])
              SK_RAW_C:    strm_mux = snap_shadow_r[1 + 32'(coff[5:2])];
              SK_POISON_C: strm_mux = 32'hDEAD_DEAD;
              default:     strm_mux = 32'h0;
            endcase
          else if (rd_addr_q == ADDR_WIDTH'('h86C))
            strm_mux = 32'hDEAD_DEAD;    // no such word
      endcase
    end
  end

  //! the live words from 0x800 on that may answer, beside the window. One that is missing here reads 0
  wire rd_in_window = ~|rd_addr_q[ADDR_WIDTH-1:11] ||
                      (rd_addr_q == A_MCSRV_STAT) ||
                      (rd_addr_q == A_MCSRV_CTRL) ||
                      ((rd_addr_q >= A_LTAP_CTRL) && (rd_addr_q < A_LTAP_END)) ||
                      ((rd_addr_q >= A_APRB_BASE) && (rd_addr_q < A_APRB_END)) ||
                      ((rd_addr_q >= A_RSVD_GAP_BASE)
                       && (rd_addr_q < A_RSVD_GAP_END)) ||
                      (rd_addr_q == A_SLIP_LB) ||
                      (rd_addr_q == A_SLIP_TDM) ||
                      (rd_addr_q == A_RENDER_STAT) ||
                      (rd_addr_q == A_AAFM_STAT) ||
                      (rd_addr_q == A_AAFM_RATE) ||
                      (rd_addr_q >= A_CHMAP_CTRL &&
                       rd_addr_q <  A_CHMAP_CTRL + 16'h40);
  // First stage, block RAM: its word, or 0 where a live word answers. The reset is synchronous, so the RAM's own
  // output register can be used.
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
      // First stage, live words: 0 for an address that rd_in_window does not name.
      if (rd_pend)
        live_mux_q <= (strm_hit || rd_in_window) ? live_mux : 32'h0;
      // Second stage.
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
  // The speed that the MAC reports, unless MAC_CTRL[5] is set (REQ-MAC-03). MAC_CTRL[4] alone will not do: it
  // starts as 1 Gb/s, and on a 100 Mb/s port SRP would then admit ten times too much.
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

  assign o_pps_enable       = pps_ctrl[0] & PPS_P;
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
  //  Reading a channel-map RAM
  // ==========================================================================
  // CHMAP_SEL names the entry, writing 1 to CHMAP_SNAP[0] reads it, CHMAP_SNAP[0] is 1 meanwhile, and CHMAP_LOOP has
  // the result. Without a read port the request is refused, and without an answer it times out. Software sees both
  // in CHMAP_SNAP, never a 0 that looks like an entry.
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
      cmrd_armed_r <= 1'b1;
      cmrd_valid_r <= 1'b0;
      cmrd_to_r    <= 1'b0;
      cmrd_side_r  <= chmap_sel[8];
      cmrd_addr_r  <= chmap_sel[5:0];
      cmrd_unsup_r <= !cmrd_cap_w;
      if (cmrd_cap_w) begin
        cmrd_busy_r  <= 1'b1;
        cmrd_flush_r <= 1'b1;
        cmrd_wd_r    <= CHMAP_RD_WDOG_C;
      end
    end else if (cmrd_busy_r) begin
      if (cmrd_flush_r) begin
        cmrd_flush_r <= 1'b0;
        cmrd_wd_r    <= cmrd_wd_r - 4'd1;
      end else if (i_chmap_rd_valid) begin
        cmrd_data_r  <= i_chmap_rd_data;
        cmrd_valid_r <= 1'b1;
        cmrd_busy_r  <= 1'b0;
      end else if (cmrd_wd_r == 4'd0) begin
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
  // Counts how often the reset ended. The block RAM looks the same after an unnoticed reset as after a wanted one, so
  // software compares this number. It has no reset clause on purpose and starts from the bitstream
  // (CONTRIBUTING.md, reset_less).
  logic     rstn_seen_r = 1'b0;
  always_ff @(posedge aclk) begin : epoch_cnt
    rstn_seen_r <= aresetn;
    if (aresetn && !rstn_seen_r) rst_epoch_r <= rst_epoch_r + 8'd1;
  end : epoch_cnt

  always_ff @(posedge aclk) begin : adp_disc_seen_cnt
    if (!aresetn) adp_disc_seen_cnt_r <= 8'd0;
    else if (i_adp_disc_seen_p) adp_disc_seen_cnt_r <= adp_disc_seen_cnt_r + 8'd1;
  end : adp_disc_seen_cnt

  // character 0 of the name first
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
  assign o_adp_gptp_domain     = 8'd0;
  assign o_adp_current_config  = adp_idx0[15:0];
  assign o_adp_identify_index  = adp_idx0[31:16];
  assign o_adp_interface_index = adp_idx1[15:0];
  assign o_adp_association_id  = {adp_ashi, adp_aslo};
  assign o_adp_advertise_p     = adp_adv_p;
  assign o_adp_depart_p        = adp_dep_p;

  assign o_tcam_default_pass = tcam_ctrl[0];
  assign o_tcam_addr_filt_en = tcam_ctrl[1];
  assign o_tcam_wr_en        = tcam_wr_p;
  assign o_tcam_wr_index     = tcam_wr_index;
  assign o_tcam_wr_valid     = tcam_wr_valid_r;
  assign o_tcam_wr_key       = {tcam_khi[15:0], tcam_klo};
  assign o_tcam_wr_mask      = {tcam_mhi[15:0], tcam_mlo};
  assign o_tcam_wr_action    = tcam_act[7:0];

  // ==========================================================================
  //  The 0x800 window: snapshot, engine reads, SRP row, ACMP state
  // ==========================================================================
  localparam logic [2:0] SN_IDLE_C = 3'd0, SN_DONE_C = 3'd1, SN_WAIT_C = 3'd2,
                         SN_ARM_C  = 3'd3, SN_FETCH_C = 3'd4;

  wire snap_go_w  = wr_fire && (wr_addr == A_STRM_SNAP) && s_axi_wdata[0] &&
                    !snap_busy_r;
  wire sel_wr_w   = wr_fire && (wr_addr == A_STRM_SEL);
  //! STATE[27:19]: the low bits of the stream's SRP status
  wire [8:0] snap_srp9_w = (snap_idx_r == 4'd0) ? i_lwsrp_status[8:0]
                         : (srp_fresh_r ? i_srp_ctx_rd_stat[8:0] : 9'd0);

  // A snapshot of STATE, the counters and PDUS. Stream 0 has them in registers, so they are of one cycle. Those of
  // another stream come from the engine's RAM one after the other, each while the engine is idle.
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
            // The counters are latched for a talker too; their kind below makes them read as poison.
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
              for (int w = 1; w < 11; w++) snap_kind_r[w] <= SK_POISON_C;
              snap_shadow_r[11] <= i_aaf_frames;                  // = 0x660
            end
            snap_st_r <= SN_DONE_C;
          end else begin
            // a talker has no such counters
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
          // each word: 4 cycles, then the engine's valid
          if (snap_cyc_r != 2'd0) snap_cyc_r <= snap_cyc_r - 2'd1;
          else if (!(snap_dir_r ? i_tctx_rd_valid : i_lctx_rd_valid)) begin
            //! engine busy: hold rd_en/addr, wait for its idle slot
          end
          else if (snap_dir_r) begin
            // a talker needs one word; its STATE comes from the ports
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
              // a design with one listener stream never gets here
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

  // One word of an engine's RAM, for a read that rd_is_slow_w names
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

  // The SRP row of the selected stream: read again and again, and written after a CTRL write
  wire       srp_poll_w    = win_in_range_w &&
                             ((strm_idx_r != 4'd0) || srp_idx0_ls_w);
  wire [4:0] srp_sel_row_w = strm_dir_r
      ? 5'((N_LISTENERS_P - 1) + 32'(strm_idx_r))
      : (srp_idx0_ls_w ? 5'(SRP_LSN0_ROW_P) : {1'b0, strm_idx_r});
  wire       srp_prov_w    = wr_fire && (wr_addr == A_STRMW_CTRL) &&
                             win_in_range_w &&
                             ((strm_idx_r != 4'd0) || srp_idx0_ls_w);
  // A CTRL write takes the staged stream_id if it was staged for this stream, else 0. The set is not used up, so
  // switching a stream off and on keeps its stream_id.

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
          srp_fresh_r   <= 1'b0;          //! what was read is older than the write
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
      // Last, so that it wins over the grant above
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
  // One traffic specification and latency for all streams
  assign o_srp_ctx_max_frame = lwsrp_tspec[15:0];
  assign o_srp_ctx_interval  = lwsrp_tspec[31:16];
  assign o_srp_ctx_latency   = lwsrp_lat;

  // The ACMP state of the selected listener stream, read again and again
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

  assign o_acmp_rest_req    = rest_pend_r;
  assign o_jnl_start = jnl_start_p;
  assign o_jnl_wr    = jnl_wr_p;
  assign o_jnl_data  = jnl_data_r;
  assign o_jnl_end   = jnl_end_p;
  assign o_jnl_abort = jnl_abort_p;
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

  // A snapshot and a single read never meet: during a snapshot rd_is_slow_w is 0, and a snapshot waits in SN_WAIT_C
  // for a read that is running.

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
