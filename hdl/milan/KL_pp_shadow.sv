/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 *
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * KL_pp_shadow: connects the protocol processor (protocol_processor_top, a submodule) to the datapath.
 *
 * The processor is the control plane of the device: ADP, AECP, ACMP and SRP. "Shadow" is an old name: the module acts.
 * milan_datapath builds it only with CTRL_SPLIT_P = 0. With 1 the firmware is the control plane.
 *
 * Most ports go straight through to the processor; the top of protocol_processor_top.sv describes them. This module
 * adds:
 *   receive      picks frames by EtherType out of the MAC's stream and feeds them to the processor byte by byte
 *   send         packs the processor's bytes into words for the MAC
 *   saved state  puts KL_nvm_backend behind the processor's storage port and shares it with the map writer,
 *                KL_map_records in KL_chan_maps, which saves the channel maps
 *   verdict      reports a restore that read no valid image as failed
 *   side port    one register access at a time
 *
 * How it works: doc/KL_pp_shadow.md. FASTCONNECT and SNAPSHOT_OWNERSHIP below are docs/design/SAVED_STATE_<name>.md.
 */

`default_nettype none
//! The vendored Forencich .v sources carry a timescale; a build that mixes
//! them with timescale-less SystemVerilog is flagged (IEEE 1800-2023 3.14.2.3).
//! Simulation-only — synthesis ignores it.
`timescale 1ns/1ps

module KL_pp_shadow #(
    //! width of the MAC's streams; only 64 works
    parameter int unsigned TDATA_WIDTH_P  = 64,
    //! clock in Hz; the processor derives its timers and its saved-state times from it
    parameter int unsigned CLK_HZ_P       = 100_000_000,
    //! stream inputs and outputs that the processor serves
    parameter int unsigned N_STREAM_IN_P  = 8,
    parameter int unsigned N_STREAM_OUT_P = 8,
    //! VLAN of SR class A until the bridge's Domain is adopted
    parameter logic [15:0] SRP_DOM_DEF_VID_P = 16'd2,
    //! size of the FIFO for control frames, bytes; a longer frame is dropped and counted
    parameter int unsigned RX_FIFO_BYTES_P = 4096,
    //! the processor's timer divider: clocks for 1 us, and us for 1 ms. A bench sets less, so that time runs faster
    parameter int unsigned TIM_DIV_US_P = CLK_HZ_P / 32'd1_000_000,
    parameter int unsigned TIM_DIV_MS_P = 1000,
    //! ACMP listener transition-ROM image (hdl/acmp/rom/gen_ltn_rom.py)
    parameter string       TROM_HEX_P      = "ltn_rom.hex",
    //! ---- entity model in main memory (processor 07 3.3) ----
    //! DESC_BASE_P is where software puts it. It is no register, so software has to follow it
    parameter string       UCODE_HEX_P         = "ucode.hex",
    parameter logic [31:0] DESC_BASE_P         = 32'h2000_0000,
    parameter int unsigned DESC_LINE_BYTES_P   = 576,
    parameter int unsigned DESC_IDX_ENTRIES_P  = 32,
    parameter int unsigned DESC_NAME_ENTRIES_P = 32,
    parameter int unsigned DESC_MEM_TMO_CYC_P  = 4096,
    //! ---- buffer for AECP responses in main memory ----
    //! The processor writes here, 16 + DESC_LINE_BYTES_P bytes at most. Nothing else may use the region, nor may it
    //! overlap the entity model
    parameter logic [31:0] RESP_BASE_P         = 32'h2010_0000,
    //! ---- saved records of each kind, as the generated shape header counts them ----
    //! channel maps per STREAM_PORT, rates per AUDIO_UNIT, clock records per CLOCK_DOMAIN. The defaults are the 8x8
    //! shape of the benches
    parameter int unsigned N_SPORT_IN_P        = 8,
    parameter int unsigned N_SPORT_OUT_P       = 8,
    parameter int unsigned N_AUDIO_UNIT_P      = 1,
    parameter int unsigned N_CLK_DOM_P         = 1,
    //! CONTROL descriptors in the entity model
    parameter int unsigned N_CONTROL_P         = 1,
    //! width of a source index: at least 1 bit, also with one source. Do not override
    localparam int unsigned SRC_IDX_W_C = (N_STREAM_OUT_P > 32'd1)
                                          ? $clog2(N_STREAM_OUT_P) : 32'd1
) (
    input  wire        clk_i,              //! axis_clk
    input  wire        rst_n,              //! active-low reset

    //! ---- who this device is, from the registers and the entity model ----
    input  wire [63:0] entity_id_i,        //! own entity_id
    input  wire [63:0] entity_model_id_i,  //! entity_model_id
    input  wire [47:0] station_mac_i,      //! own unicast MAC, NUMERIC EUI-48
                                           //! ([47:40] = first wire byte)
    input  wire [15:0] talker_sources_i,   //! ADPDU talker_stream_sources
    input  wire [15:0] talker_caps_i,      //! ADPDU talker_capabilities
    input  wire [15:0] listener_sinks_i,   //! ADPDU listener_stream_sinks
    input  wire [15:0] listener_caps_i,    //! ADPDU listener_capabilities
    input  wire [15:0] current_cfg_i,      //! ADPDU current_configuration_index
    input  wire [15:0] identify_index_i,   //! ADPDU identify_control_index

    //! ---- the talker sources ----
    //! bit s = 1: source s exists. With 0 it gets no address and never sends. milan_datapath derives the mask from the
    //! entity model's number of talker sources
    input  wire [N_STREAM_OUT_P-1:0]    cfg_src_en_i,
    //! stream_id of source s after reset, at [64*s +: 64]: station MAC and unique id; CRFT_SID can replace the CRF
    //! source's. The current one is src_stream_id_o
    input  wire [N_STREAM_OUT_P*64-1:0] cfg_stream_id_i,
    //! TSpec MaxFrameSize of source s at [16*s +: 16] (802.1Q-2018 35.2.2.8.4, Milan 4.3.3.2). It follows the format:
    //! 24*C + 25 for AAF with C channels, 29 for CRF (#774). Zero under-reserves every AAF stream
    input  wire [N_STREAM_OUT_P*16-1:0] cfg_tspec_max_frame_i,
    //! accumulated latency a Talker declaration starts with, ns (802.1Q 35.2.2.8.6)
    input  wire [31:0]                  cfg_acc_lat_ns_i,
    //! rate of the port, bit/s; SRP grants 75 % of it at most (802.1Q 34.3.1)
    input  wire [31:0]                  port_rate_bps_i,

    //! ---- start and link ----
    input  wire        enable_i,           //! Milan 5.6.1 boot gate (CSR bit)
    //! starts the restore of the saved state, needed after every reset. Without a restore the processor sends no ADP
    //! and answers neither AECP nor an ACMP listener command. The firmware sets it: PP_CTRL[1]
    input  wire        restore_go_i,
    input  wire        link_up_i,          //! link status (already synced)
    input  wire        gm_change_i,        //! GM_CHANGE strobe from gptp
    input  wire [63:0] gm_id_i,            //! current gm_id
    input  wire [7:0]  gptp_domain_i,      //! current gptp domain number

    //! ---- the MAC's received stream, only read here ----
    input  wire [TDATA_WIDTH_P-1:0]     rx_tdata_i,  //! little lane order
    input  wire [TDATA_WIDTH_P/8-1:0]   rx_tkeep_i,  //! final-beat byte mask
    input  wire                         rx_tvalid_i, //! beat valid
    input  wire                         rx_tready_i, //! consumer accepts (gh #65)
    input  wire                         rx_tlast_i,  //! final beat of frame
    input  wire                         rx_tuser_i,  //! with the last beat: the frame is bad (wrong FCS or too short)

    //! ---- GET_COUNTERS (1722.1-2021 7.4.42, Milan 5.4.2.25) ----
    //! The processor asks for one word at a time and milan_datapath, which has the counters, answers. ctr_wait_i = 1
    //! holds the processor; with 0 the word stands on ctr_data_i now
    output logic        ctr_req_o,          //! a quadlet is being asked for
    output logic [15:0] ctr_desc_type_o,    //! AECPDU @24
    output logic [15:0] ctr_desc_index_o,   //! AECPDU @26
    output logic  [5:0] ctr_word_o,         //! 0..31 = block quadlet, 32 = mask
    input  wire  [31:0] ctr_data_i,         //! that quadlet, 1722.1 value order
    input  wire         ctr_wait_i,         //! HOLD the beat (not a ready)

    //! ---- a counter moved (Milan 5.4.5.2) ----
    //! One descriptor in a cycle. The processor sends the notification, at most one per descriptor and second
    input  wire         ctr_change_i,       //! one served descriptor's counters moved
    input  wire  [15:0] ctr_change_desc_type_i,  //! AECPDU @24 of that descriptor
    input  wire  [15:0] ctr_change_desc_index_i, //! AECPDU @26 of that descriptor

    //! ---- GET_AUDIO_MAP (1722.1-2021 7.4.44, Milan 5.4.2.26) ----
    //! The same exchange; milan_datapath has the maps
    output logic        amap_req_o,         //! a word is being asked for
    output logic [15:0] amap_desc_type_o,   //! AECPDU @24 (STREAM_PORT_INPUT or _OUTPUT)
    output logic [15:0] amap_desc_index_o,  //! AECPDU @26
    output logic [15:0] amap_map_index_o,   //! AECPDU @28 - the page
    output logic  [1:0] amap_sel_o,         //! 0 NMAPS, 1 GEOM, 2 RECORD
    output logic  [7:0] amap_rec_o,         //! record ordinal within the page
    input  wire  [63:0] amap_data_i,        //! the word (upper 32 zero unless RECORD)
    input  wire         amap_wait_i,        //! HOLD the beat (not a ready)

    //! ---- ADD_AUDIO_MAPPINGS and REMOVE_AUDIO_MAPPINGS ----
    //! milan_datapath checks all records of the command before it changes a map. Phases: 0 begin the check, 1 begin the
    //! change, 2 finish, 3 abort, 4 check a record, 5 change a record
    output logic        amap_edit_req_o,
    output logic  [2:0] amap_edit_phase_o,
    output logic        amap_edit_remove_o,
    output logic [15:0] amap_edit_desc_type_o,
    output logic [15:0] amap_edit_desc_index_o,
    output logic [15:0] amap_edit_count_o,
    output logic  [7:0] amap_edit_rec_o,
    output logic [63:0] amap_edit_record_o,
    output logic [63:0] amap_edit_value_o,
    input  wire  [63:0] amap_edit_data_i,
    input  wire         amap_edit_wait_i,
    //! one-cycle pulse: an entry of a map in use has changed
    input  wire         amap_live_wr_i,

    //! ---- records of the channel maps, saved by KL_map_records (#637) ----
    //! The storage port of KL_nvm_backend: the request is held until the grant, then the bytes go one by one, and one
    //! done or err ends the command. mrec_abort_i gives the granted command up. What is left of a READ is taken here.
    //! A WRITE gets no more bytes. Only a wait for another byte times out, after T_WSTARVE_MS_P: an outstanding memory
    //! write can block both clients until reset
    input  wire         mrec_req_i,       //! command request, held until mrec_gnt_o
    output logic        mrec_gnt_o,       //! the backend accepted the command
    input  wire  [1:0]  mrec_op_i,        //! READ 0 / WRITE 1
    input  wire  [7:0]  mrec_region_i,    //! record id
    input  wire  [15:0] mrec_offset_i,    //! byte offset in the record
    input  wire  [15:0] mrec_len_i,       //! byte count
    input  wire         mrec_wvalid_i,    //! write byte present
    output logic        mrec_wready_o,    //! the backend takes the write byte
    input  wire  [7:0]  mrec_wdata_i,     //! write byte
    output logic        mrec_rvalid_o,    //! read byte present
    output logic [7:0]  mrec_rdata_o,     //! read byte
    input  wire         mrec_rready_i,    //! the writer takes the read byte
    output logic        mrec_done_o,      //! one-cycle pulse: command complete
    output logic        mrec_err_o,       //! one-cycle pulse: command failed
    input  wire         mrec_abort_i,     //! one-cycle pulse: the command is abandoned
    //! 1: an accepted change of a map is not in the image yet
    input  wire         amap_unflushed_i,
    //! 1 until reset: the map writer gave a record up after its last attempt
    input  wire         amap_alarm_i,

    //! ---- GET_STREAM_INFO, GET_AVB_INFO, GET_AS_PATH ----
    //! One word at a time; milan_datapath answers. For a stream input the processor knows selectors 5 and 7 and the
    //! failure code of selector 4 itself (#508)
    output logic        gsi_req_o,          //! a word is being asked for
    output logic [1:0]  gsi_kind_o,         //! 0 STRI / 1 AVB / 2 ASP
    output logic [15:0] gsi_desc_type_o,    //! addressed descriptor_type
    output logic [15:0] gsi_desc_index_o,   //! addressed descriptor_index
    output logic  [3:0] gsi_sel_o,          //! word selector within the kind
    output logic  [7:0] gsi_ord_o,          //! array ordinal (ASP path, AVB maps)
    //! the format that a SET_STREAM_FORMAT asks for. With kind 0, selector 15 the answer says if it fits: bit 0 the
    //! format is supported, bit 1 no mapped channel is lost (Milan 5.4.2.7)
    output logic [63:0] gsi_prop_fmt_o,
    input  wire  [63:0] gsi_data_i,         //! the word
    input  wire         gsi_wait_i,         //! HOLD the beat (not a ready)
    input  wire         gsi_avb_chg_i,      //! integrator-side AVB-info word changed
    //! the answer to GET_AS_PATH changed: its head, which need not be the grandmaster, its count or its tail. The
    //! processor has no other sign of it, so milan_datapath compares the answer as a controller would get it
    input  wire         gsi_asp_chg_i,

    //! ---- side port of the processor, for the registers: one access at a time ----
    input  wire        host_req_i,         //! single-cycle request strobe
    input  wire        host_we_i,          //! 1 = write
    input  wire [19:0] host_addr_i,        //! 20-bit WORD address
    input  wire [31:0] host_wdata_i,       //! write data
    output logic [31:0] host_rdata_o,      //! read data, valid with ack
    output logic       host_ack_o,         //! completion strobe
    output logic       host_err_o,         //! access refused (with ack)

    //! ---- the processor's frames to the MAC: ADP, AECP, ACMP and SRP in one stream ----
    output logic [TDATA_WIDTH_P-1:0]   m_axis_tx_tdata,  //! little lane order
    output logic [TDATA_WIDTH_P/8-1:0] m_axis_tx_tkeep,  //! contiguous from lane 0
    output logic                       m_axis_tx_tvalid,
    output logic                       m_axis_tx_tlast,
    input  wire                        m_axis_tx_tready,
    //! 1: count the frames and drop them. Only for benches; milan_datapath ties it to 0
    input  wire                        tx_drain_i,

    //! ---- entity model in main memory, read only ----
    //! Without an answer the processor gives a read up after DESC_MEM_TMO_CYC_P clocks
    output logic                       desc_mem_req_valid_o,
    input  wire                        desc_mem_req_ready_i,
    output logic [31:0]                desc_mem_req_addr_o,
    output logic [8:0]                 desc_mem_req_beats_o,
    input  wire                        desc_mem_rsp_valid_i,
    output logic                       desc_mem_rsp_ready_o,
    input  wire  [63:0]                desc_mem_rsp_data_i,
    input  wire                        desc_mem_rsp_last_i,
    input  wire                        desc_mem_rsp_err_i,

    //! ---- buffer for AECP responses in main memory: one read and one write at a time ----
    //! - resp_mem_rsp_ready_o can be 0: hold the word until it is taken.
    //! - A write is one word. Strobe bit 0 enables its first byte, [63:56]; a byte without its strobe stays as it is.
    //! - resp_mem_wr_done_i is a pulse, together with resp_mem_wr_ready_i or later. The next write waits for it.
    //! - A read accepted after the pulse has to see what was written.
    output logic                       resp_mem_req_valid_o,
    input  wire                        resp_mem_req_ready_i,
    output logic [31:0]                resp_mem_req_addr_o,
    output logic [8:0]                 resp_mem_req_beats_o,
    input  wire                        resp_mem_rsp_valid_i,
    output logic                       resp_mem_rsp_ready_o,
    input  wire  [63:0]                resp_mem_rsp_data_i,
    input  wire                        resp_mem_rsp_last_i,
    input  wire                        resp_mem_rsp_err_i,
    output logic                       resp_mem_wr_valid_o,
    input  wire                        resp_mem_wr_ready_i,
    output logic [31:0]                resp_mem_wr_addr_o,
    output logic [63:0]                resp_mem_wr_data_o,
    output logic [7:0]                 resp_mem_wr_strb_o,
    input  wire                        resp_mem_wr_done_i,
    input  wire                        resp_mem_wr_err_i,

    //! ---- saved records in main memory, for KL_nvm_backend ----
    //! The rules of the response buffer. Nothing is asked before the firmware has set the length of the image
    output logic                       nvm_mem_req_valid_o,  //! read request, held until nvm_mem_req_ready_i
    input  wire                        nvm_mem_req_ready_i,  //! the bridge accepts the request
    output logic [31:0]                nvm_mem_req_addr_o,   //! lane address of the read, low three bits zero
    output logic [8:0]                 nvm_mem_req_beats_o,  //! lanes in the burst: this master asks for one
    input  wire                        nvm_mem_rsp_valid_i,  //! a response lane is present
    output logic                       nvm_mem_rsp_ready_o,  //! the backend takes the lane: REAL backpressure
    input  wire  [63:0]                nvm_mem_rsp_data_i,   //! the lane read, big-endian as the contract above
    input  wire                        nvm_mem_rsp_last_i,   //! final lane of the burst
    input  wire                        nvm_mem_rsp_err_i,    //! the read failed: the record operation aborts
    output logic                       nvm_mem_wr_valid_o,   //! write presented, held until nvm_mem_wr_ready_i
    input  wire                        nvm_mem_wr_ready_i,   //! the bridge accepts the write
    output logic [31:0]                nvm_mem_wr_addr_o,    //! lane address of the write, low three bits zero
    output logic [63:0]                nvm_mem_wr_data_o,    //! the lane to write, big-endian as the contract above
    output logic [7:0]                 nvm_mem_wr_strb_o,    //! lane enable, bit n for lane position n
    input  wire                        nvm_mem_wr_done_i,    //! one-cycle commit pulse, in or after the ready cycle
    input  wire                        nvm_mem_wr_err_i,     //! ...and the write failed: rides the done pulse

    //! ---- register window of KL_nvm_backend; a read is answered in the same cycle ----
    input  wire                        nvm_csr_sel_i,        //! control-face access
    input  wire                        nvm_csr_we_i,         //! 1 = write
    input  wire  [5:0]                 nvm_csr_addr_i,       //! word index (KL_nvm_backend's csr_addr_i)
    input  wire  [31:0]                nvm_csr_wdata_i,      //! write data
    output logic [31:0]                nvm_csr_rdata_o,      //! read data, the same cycle

    //! ---- stream addresses for the talker sources ----
    //! KL_pp_maap_shim answers here for KL_maap. A source without an address declares nothing
    output logic                       maap_req_valid_o,      //! ALLOC/RELEASE, held until ready
    input  wire                        maap_req_ready_i,      //! allocator accepts (0 = no allocator)
    output logic                       maap_req_release_o,    //! 0 = ALLOC_DA, 1 = RELEASE_DA
    output logic [SRC_IDX_W_C-1:0]     maap_req_src_o,        //! source index of the request
    input  wire                        maap_rsp_valid_i,      //! exactly one response per accepted request
    input  wire                        maap_rsp_ok_i,         //! ALLOC_DA succeeded (ignored on RELEASE_DA)
    input  wire  [47:0]                maap_rsp_da_i,         //! allocated stream destination MAC
    input  wire                        maap_conflict_valid_i, //! MAAP_CONFLICT{source}, sticky until acked
    input  wire  [SRC_IDX_W_C-1:0]     maap_conflict_src_i,   //! conflicted source
    output logic                       maap_conflict_ack_o,   //! event ack (combinational)

    //! ---- the processor's own MAAP engine, off in this device ----
    //! cfg_maap_internal_i = 1 uses it instead of the ports above. Never together with KL_maap: one network port would
    //! have two MAAP engines
    input  wire                        cfg_maap_internal_i,    //! 1 = internal allocator
    input  wire  [7:0]                 cfg_maap_count_i,       //! block size to claim
    input  wire  [15:0]                cfg_maap_seed_offset_i, //! preferred pool offset
    input  wire                        cfg_maap_seed_valid_i,  //! 1 = first walk probes the seed
    //! what that engine has claimed; all 0 while it is off
    output logic [47:0]                maap_addr_o,        //! claimed base DMAC (source 0)
    output logic                       maap_addr_valid_o,  //! 1 = Annex B DEFEND (claim held)
    output logic [1:0]                 maap_state_o,       //! 0 INITIAL / 1 PROBE / 2 DEFEND
    output logic [7:0]                 maap_conflicts_o,   //! re-address events (saturating)
    output logic [7:0]                 maap_defends_o,     //! DEFEND frames sent (saturating)

    //! ---- settings made over AECP (Milan 5.3) ----
    //! Each has its default until a controller or the restore writes it
    output logic [15:0]                aecp_cur_config_o,   //! ENTITY.current_configuration
    output logic  [7:0]                aecp_identify_o,     //! IDENTIFY, 0 or 255
    output logic [15:0]                aecp_clk_src_index_o,//! CLOCK_DOMAIN[0] clock source
    //! 1: the stream input is started (Milan 5.3.8.7). milan_datapath takes no media from an input with 0. The bit is
    //! part of the ACMP binding, so without a binding it means nothing
    output logic [N_STREAM_IN_P-1:0]   aecp_strm_started_o,
    //! values of row k, offsets at [32*k +: 32] and formats at [64*k +: 64]. Without its valid bit a value is not a
    //! setting
    output logic [N_STREAM_OUT_P*32-1:0] aecp_pt_offset_o,
    output logic [N_STREAM_OUT_P-1:0]    aecp_pt_offset_v_o,
    output logic [N_STREAM_IN_P*64-1:0]  aecp_fmt_in_o,
    output logic [N_STREAM_IN_P-1:0]     aecp_fmt_in_v_o,
    output logic [N_STREAM_OUT_P*64-1:0] aecp_fmt_out_o,
    output logic [N_STREAM_OUT_P-1:0]    aecp_fmt_out_v_o,
    output logic                       aecp_dyn_dirty_o,    //! only to look at: a saved setting was written since reset
    output logic                       aecp_lock_held_o,    //! LOCK_ENTITY ownership is live
    //! 1 until reset: a controller asked for a REBOOT, and the answer and the last messages have left (1722.1-2021
    //! 7.4.43). milan_datapath then resets the device (#787)
    output logic                       reboot_req_o,

    //! ---- state of SRP, index s at [W*s +: W] ----
    //! Levels of clk_i; another clock domain needs its own synchronizer
    output logic [2:0]                   srp_class_a_prio_o,      //! SRclassPriority, DEFAULTS until adopted
    output logic [11:0]                  srp_class_a_vid_o,       //! SRclassVID, DEFAULTS until adopted
    output logic                         srp_domain_adopted_o,    //! 1 = adopted a bridge Domain
    output logic                         srp_domain_change_o,     //! one-cycle DOMAIN_CHANGE
    output logic [N_STREAM_OUT_P*2-1:0]  srp_tk_decl_state_o,     //! per-source self-declared Talker attr
    //! registered Listener attribute per source (802.1Q 35.2.2.7.4): 0 none, 1 AskingFailed, 2 Ready, 3 ReadyFailed
    output logic [N_STREAM_OUT_P*2-1:0]  srp_lstn_reg_state_o,
    //! the source is declared, a listener is ready and the VLAN is joined (Milan 4.3.2). The bandwidth may still be
    //! under evaluation: normal reservation gating requires this and srp_sr_admitted_o (#551)
    output logic [N_STREAM_OUT_P-1:0]    srp_active_o,
    //! the bandwidth is granted. A new declaration takes the bit away until it is evaluated (processor #112)
    output logic [N_STREAM_OUT_P-1:0]    srp_sr_admitted_o,
    output logic [N_STREAM_OUT_P*32-1:0] srp_granted_slope_bps_o, //! per-source granted idleSlope
    output logic [N_STREAM_OUT_P*8-1:0]  srp_src_fail_code_o,     //! per-source self-declared Failed code
    output logic [N_STREAM_OUT_P*64-1:0] srp_src_fail_bridge_o,   //! per-source self-declared FailureInformation
    output logic [31:0]                  srp_sum_slope_bps_o,     //! Sigma granted idleSlope over admitted sources
    output logic                         srp_over_limit_o,        //! a source was refused against the port ceiling
    //! per-sink registered Talker attr, a code: 0 NONE, 1 ADVERTISE, 2 FAILED
    output logic [N_STREAM_IN_P*2-1:0]   srp_tk_reg_state_o,
    //! per-sink our Listener declaration: 0 NONE, 1 ASKING_FAILED, 2 READY
    output logic [N_STREAM_IN_P*2-1:0]   srp_lstn_decl_state_o,
    output logic [N_STREAM_IN_P*32-1:0]  srp_acc_latency_o,       //! per-sink registered accumulated_latency, ns, RAW
    output logic [N_STREAM_IN_P*8-1:0]   srp_snk_fail_code_o,     //! per-sink registered Failed code

    //! ---- state of ACMP and ADP ----
    output logic [N_STREAM_OUT_P-1:0]    acmp_declaring_o,        //! per source, has an address: one condition to send
    //! stream_id now, which the framers and GET_STREAM_INFO use: cfg_stream_id_i after reset. A conflict or a disable
    //! of a source whose ID has been declared schedules a move at the next grant (processor #202)
    output logic [N_STREAM_OUT_P*64-1:0] src_stream_id_o,
    output logic [N_STREAM_IN_P-1:0]     acmp_bound_o,            //! per sink, bound; no gap when it is replaced
    output logic [N_STREAM_IN_P*64-1:0]  acmp_bound_eid_o,        //! per-sink bound talker entity_id
    output logic [N_STREAM_IN_P*64-1:0]  acmp_bound_sid_o,        //! per-sink bound stream_id
    output logic [N_STREAM_IN_P*48-1:0]  acmp_bound_dmac_o,       //! per-sink bound stream destination MAC
    output logic [N_STREAM_IN_P*12-1:0]  acmp_bound_vlan_o,       //! per-sink bound stream VLAN id
    output logic [31:0]                  adp_next_avail_index_o,  //! available_index the NEXT ENTITY_AVAILABLE carries

    //! ---- observability ----
    output logic       restore_busy_o,     //! the restore is running
    output logic       restore_done_o,     //! the restore ended, good or not; stays 0 after CLOSED
    output logic       restore_fail_o,     //! the restore failed: an error, or no valid image to read
    output logic       nvm_backed_o,       //! a writer is there and answers in time (FASTCONNECT 9.2)
    output logic       restore_blank_o,    //! the restore ended without an error and found no valid record
    //! The restore has two parts: the bindings, then the settings. The next four say how each one ended, the causes
    //! give the first error (docs/design/SAVED_STATE_MATERIALIZATION.md 5.2 and 8.7)
    output logic       restore_closed_o,   //! settings: not usable; no ADP and no AECP until reset
    output logic       restore_rb_o,       //! settings: back to their defaults after an error
    output logic [2:0] rs_cause_o,         //! settings: 1 torn, 2 device, 3 timeout, 5 passes differ, 6 model, 7 image
    output logic [1:0] restore_cause_o,    //! bindings: 1 torn record, 2 device, 3 deadline
    output logic       nvm_alarm_o,        //! a record was given up after its last attempt
    output logic       nvm_dirty_o,        //! a completed record is not in a flash copy yet
    output logic       nvm_stale_o,        //! the writer was lost and has not made it good yet
    output logic       nvm_pend_o,         //! a producer holds a change, or a record is open (SNAPSHOT_OWNERSHIP 6.1)
    output logic       nvm_owed_o,         //! a capture is open: the firmware may be writing the flash
    output logic [3:0] nvm_verdict_o,      //! the firmware's last result (FASTCONNECT 6.2)
    output logic       nvm_img_valid_o,    //! the firmware marked the image valid
    output logic [15:0] rx_frames_o,       //! frames given to the processor, untagged streams too
    output logic [7:0] rx_drops_o,         //! accepted frames lost: FIFO full or too long; stops at 255
    output logic [15:0] tx_frames_o,       //! frames the processor sent
    output logic [31:0] dbg_now_ms_o       //! the processor's time, ms
);

  localparam int unsigned KEEP_W_C = TDATA_WIDTH_P/8;

  // the values of the processor's KL_pp_rx_validator; a frame dropped here never reaches it
  localparam logic [47:0] DA_MSRP_C = 48'h01_80_C2_00_00_0E;
  localparam logic [47:0] DA_MVRP_C = 48'h01_80_C2_00_00_21;
  localparam logic [15:0] ET_1722_C = 16'h22F0;
  localparam logic [15:0] ET_MSRP_C = 16'h22EA;
  localparam logic [15:0] ET_MVRP_C = 16'h88F5;

  // ---- receive: keep the frames with a control EtherType; the validator can discard streams among them ----
  //! a word counts only when the rest of the datapath takes it too (gh #65)
  logic beat_w;
  assign beat_w = rx_tvalid_i & rx_tready_i;

  //! word 0 has the destination address in lanes 0 to 5, word 1 the EtherType in lanes 4 and 5
  logic [47:0] da_num_w;
  logic [15:0] etype_w;
  assign da_num_w = {rx_tdata_i[7:0],   rx_tdata_i[15:8],
                     rx_tdata_i[23:16], rx_tdata_i[31:24],
                     rx_tdata_i[39:32], rx_tdata_i[47:40]};
  assign etype_w  = {rx_tdata_i[39:32], rx_tdata_i[47:40]};

  typedef enum logic [1:0] {FW_HEAD0, FW_HEAD1, FW_BODY, FW_SKIP} fw_state_e;
  fw_state_e fw_S;

  logic [47:0] da_r;      //! DA latched at beat 0, tested at beat 1

  logic                     fw_valid_w, fw_last_w, fw_user_w;
  logic [TDATA_WIDTH_P-1:0] fw_data_w;
  logic [KEEP_W_C-1:0]      fw_keep_w;
  logic                     fw_ready_w;

  //! the decision, valid in word 1
  logic accept_w;
  assign accept_w = (etype_w == ET_1722_C)
                 || ((da_r == DA_MSRP_C) && (etype_w == ET_MSRP_C))
                 || ((da_r == DA_MVRP_C) && (etype_w == ET_MVRP_C));

  always_comb begin
    fw_valid_w = 1'b0;
    fw_data_w  = rx_tdata_i;
    fw_keep_w  = rx_tkeep_i;
    fw_last_w  = rx_tlast_i;
    fw_user_w  = rx_tuser_i;  // the FIFO forgets a bad frame at its last beat (#1035)
    unique case (fw_S)
      FW_HEAD0: begin
        // the decision comes with word 1; a frame that ends here is broken
        fw_valid_w = beat_w;
        fw_user_w  = rx_tlast_i;
      end
      FW_HEAD1: begin
        fw_valid_w = beat_w;
        // not accepted: end it here as bad, and the FIFO forgets it
        if (!accept_w) begin
          fw_last_w = 1'b1;
          fw_user_w = 1'b1;
        end
      end
      FW_BODY: begin
        fw_valid_w = beat_w;
      end
      default: begin  // FW_SKIP: the rest of a refused frame
        fw_valid_w = 1'b0;
      end
    endcase
  end

  always_ff @(posedge clk_i or negedge rst_n) begin
    if (!rst_n) begin
      fw_S <= FW_HEAD0;
      da_r <= 48'd0;
    end else if (beat_w) begin
      unique case (fw_S)
        FW_HEAD0: begin
          da_r <= da_num_w;
          fw_S <= rx_tlast_i ? FW_HEAD0 : FW_HEAD1;
        end
        FW_HEAD1: fw_S <= rx_tlast_i ? FW_HEAD0
                                     : (accept_w ? FW_BODY : FW_SKIP);
        FW_BODY:  if (rx_tlast_i) fw_S <= FW_HEAD0;
        default:  if (rx_tlast_i) fw_S <= FW_HEAD0;  // FW_SKIP
      endcase
    end
  end

  //! A control frame is lost when the FIFO is full or the frame is longer than the FIFO (#854). The FIFO takes every
  //! word and reports a loss in the cycle after the last one. It can report a frame that was refused here too, or one
  //! with a wrong FCS, so a loss counts only after the last word of a kept, good frame
  logic drop_evt_w, ff_overflow_w, last_kept_r;
  always_ff @(posedge clk_i or negedge rst_n) begin
    if (!rst_n) begin
      last_kept_r <= 1'b0;
    end else if (fw_valid_w && fw_ready_w && fw_last_w) begin
      last_kept_r <= !rx_tuser_i && ((fw_S == FW_BODY) || ((fw_S == FW_HEAD1) && accept_w));
    end
  end
  assign drop_evt_w = ff_overflow_w & last_kept_r;

  logic [TDATA_WIDTH_P-1:0] ff_data_w;
  logic [KEEP_W_C-1:0]      ff_keep_w;
  logic                     ff_valid_w, ff_last_w, ff_ready_w;

  axis_fifo #(
    .DEPTH               (RX_FIFO_BYTES_P),
    .DATA_WIDTH          (TDATA_WIDTH_P),
    .KEEP_ENABLE         (1),
    .KEEP_WIDTH          (KEEP_W_C),
    .LAST_ENABLE         (1),
    .ID_ENABLE           (0),
    .DEST_ENABLE         (0),
    .USER_ENABLE         (1),
    .USER_WIDTH          (1),
    .FRAME_FIFO          (1),
    .USER_BAD_FRAME_VALUE(1'b1),
    .USER_BAD_FRAME_MASK (1'b1),
    .DROP_BAD_FRAME      (1),
    .DROP_OVERSIZE_FRAME (1),
    .DROP_WHEN_FULL      (1)
  ) ctl_fifo (
    .clk                (clk_i),
    .rst                (~rst_n),
    .s_axis_tdata       (fw_data_w),
    .s_axis_tkeep       (fw_keep_w),
    .s_axis_tvalid      (fw_valid_w),
    .s_axis_tready      (fw_ready_w),
    .s_axis_tlast       (fw_last_w),
    .s_axis_tid         ('0),
    .s_axis_tdest       ('0),
    .s_axis_tuser       (fw_user_w),
    .m_axis_tdata       (ff_data_w),
    .m_axis_tkeep       (ff_keep_w),
    .m_axis_tvalid      (ff_valid_w),
    .m_axis_tready      (ff_ready_w),
    .m_axis_tlast       (ff_last_w),
    .m_axis_tid         (),
    .m_axis_tdest       (),
    .m_axis_tuser       (),
    .status_overflow    (ff_overflow_w),
    .status_bad_frame   (),
    .status_good_frame  (),
    .status_depth       (),
    .status_depth_commit(),
    .pause_req          (1'b0),
    .pause_ack          ()
  );

  // ---- receive: words to bytes ----
  logic [TDATA_WIDTH_P-1:0] ser_data_r;
  logic [KEEP_W_C-1:0]      ser_keep_r;
  logic                     ser_last_r;
  logic                     ser_busy_r;
  logic [2:0]               ser_idx_r;

  //! the last valid lane of the word
  logic [2:0] ser_top_w;
  always_comb begin
    ser_top_w = 3'd0;
    for (int unsigned i = 0; i < KEEP_W_C; i++) begin
      if (ser_keep_r[i]) ser_top_w = 3'(i);
    end
  end

  //! one word at a time, with one clock without a byte between two words
  assign ff_ready_w = ~ser_busy_r;

  logic       pp_rx_valid_w;
  logic [7:0] pp_rx_data_w;
  logic       pp_rx_last_w;

  assign pp_rx_valid_w = ser_busy_r;
  assign pp_rx_data_w  = ser_data_r[8*ser_idx_r +: 8];
  assign pp_rx_last_w  = ser_busy_r & ser_last_r & (ser_idx_r == ser_top_w);

  always_ff @(posedge clk_i or negedge rst_n) begin
    if (!rst_n) begin
      ser_busy_r <= 1'b0;
      ser_idx_r  <= 3'd0;
      ser_data_r <= '0;
      ser_keep_r <= '0;
      ser_last_r <= 1'b0;
    end else if (!ser_busy_r) begin
      if (ff_valid_w) begin
        ser_data_r <= ff_data_w;
        ser_keep_r <= ff_keep_w;
        ser_last_r <= ff_last_w;
        ser_idx_r  <= 3'd0;
        ser_busy_r <= 1'b1;
      end
    end else begin
      if (ser_idx_r == ser_top_w) ser_busy_r <= 1'b0;
      else                        ser_idx_r  <= ser_idx_r + 3'd1;
    end
  end

  // ---- saved state ----
  logic        nvm_req_w, nvm_gnt_w, nvm_wvalid_w, nvm_wready_w;
  logic        nvm_rvalid_w, nvm_rready_w, nvm_busy_w, nvm_done_w, nvm_err_w;
  logic [1:0]  nvm_op_w;
  logic [7:0]  nvm_region_w, nvm_wdata_w, nvm_rdata_w;
  logic [15:0] nvm_offset_w, nvm_len_w;
  logic        nvm_backed_w, nvm_img_valid_w, nvm_pend_w, nvm_alarm_w;
  logic        restore_busy_q, walk_blind_r;

  //! Pending combines the registered producer indication with any open record. Check backed and dirty too. A writer
  //! may clear the record on success or give-up, and a give-up raises the alarm. A new change on that edge wins.
  //! After a give-up pending stays 1 only if the record is still open. A name write stays pending until reset, because
  //! this device does not claim yet that a name survives a power cycle (SAVED_STATE_MATERIALIZATION.md 18.3).
  //! A producer must cover the change edge itself: amap_live_wr_i does, as amap_unflushed_i rises one cycle later
  logic [N_STREAM_IN_P-1:0] nvm_unflushed_w;
  logic                     d3_unflushed_w;
  logic                     aecp_name_wr_w;
  logic                     aecp_live_wr_w;
  logic                     aecp_live_pend_r;
  logic                     aecp_nvm_stb_w;
  logic [7:0]               aecp_nvm_mark_w;
  //! ends of commands, not used here
  logic                     unused_aecp_marks_w;
  assign unused_aecp_marks_w = ^{aecp_nvm_stb_w, aecp_nvm_mark_w};

  assign aecp_live_wr_w = aecp_name_wr_w
                        | amap_live_wr_i;

  //! names only; the map writer has a bit of its own
  always_ff @(posedge clk_i) begin : latch_live_pending
    if (!rst_n) begin
      aecp_live_pend_r <= 1'b0;
    end else if (aecp_name_wr_w) begin
      aecp_live_pend_r <= 1'b1;
    end
  end : latch_live_pending

  assign nvm_pend_w = (|nvm_unflushed_w) | d3_unflushed_w
                    | amap_unflushed_i
                    | aecp_live_wr_w | aecp_live_pend_r;

  // ---- one storage port for two: the processor and the map writer (#637) ----
  //! da_map_r = 1 selects the map writer. It changes only while the backend is free and the selected side does not
  //! ask. So a command belongs to one side to its end, and a side that keeps asking keeps the port: the processor's
  //! ERASE and WRITE of a record stay together. da_drain_r = 1: the map writer gave its command up. A READ's bytes
  //! are taken here; a WRITE gets none. No new request passes before the backend ends the command, which it cannot
  //! do while the memory owes the answer to a write
  logic        pp_dev_req_w, pp_dev_gnt_w, pp_dev_wvalid_w, pp_dev_wready_w;
  logic        pp_dev_rvalid_w, pp_dev_rready_w, pp_dev_busy_w;
  logic        pp_dev_done_w, pp_dev_err_w;
  logic [1:0]  pp_dev_op_w;
  logic [7:0]  pp_dev_region_w, pp_dev_wdata_w;
  logic [15:0] pp_dev_offset_w, pp_dev_len_w;
  logic        da_map_r, da_drain_r;
  logic        da_free_w;

  assign da_free_w = !nvm_busy_w && !nvm_gnt_w && !nvm_done_w && !nvm_err_w
                   && !da_drain_r
                   && !(da_map_r ? mrec_req_i : pp_dev_req_w);

  always_ff @(posedge clk_i) begin : dev_face_arb
    if (!rst_n) begin
      da_map_r   <= 1'b0;
      da_drain_r <= 1'b0;
    end else begin
      if (nvm_done_w || nvm_err_w)
        da_drain_r <= 1'b0;
      else if (mrec_abort_i && da_map_r && (nvm_busy_w || nvm_gnt_w))
        da_drain_r <= 1'b1;
      if (da_free_w) begin
        if (da_map_r && pp_dev_req_w)     da_map_r <= 1'b0;
        else if (!da_map_r && mrec_req_i) da_map_r <= 1'b1;
      end
    end
  end : dev_face_arb

  assign nvm_req_w    = da_map_r ? (mrec_req_i && !da_drain_r) : pp_dev_req_w;
  assign nvm_op_w     = da_map_r ? mrec_op_i     : pp_dev_op_w;
  assign nvm_region_w = da_map_r ? mrec_region_i : pp_dev_region_w;
  assign nvm_offset_w = da_map_r ? mrec_offset_i : pp_dev_offset_w;
  assign nvm_len_w    = da_map_r ? mrec_len_i    : pp_dev_len_w;
  assign nvm_wvalid_w = da_map_r ? (mrec_wvalid_i && !da_drain_r)
                                 : pp_dev_wvalid_w;
  assign nvm_wdata_w  = da_map_r ? mrec_wdata_i  : pp_dev_wdata_w;
  assign nvm_rready_w = da_map_r ? (mrec_rready_i || da_drain_r)
                                 : pp_dev_rready_w;

  assign pp_dev_gnt_w    = !da_map_r && nvm_gnt_w;
  assign pp_dev_wready_w = !da_map_r && nvm_wready_w;
  assign pp_dev_rvalid_w = !da_map_r && nvm_rvalid_w;
  //! only information for the processor; done and err end a command
  assign pp_dev_busy_w   = nvm_busy_w || da_map_r;
  assign pp_dev_done_w   = !da_map_r && nvm_done_w;
  assign pp_dev_err_w    = !da_map_r && nvm_err_w;

  assign mrec_gnt_o    = da_map_r && !da_drain_r && nvm_gnt_w;
  assign mrec_wready_o = da_map_r && !da_drain_r && nvm_wready_w;
  assign mrec_rvalid_o = da_map_r && !da_drain_r && nvm_rvalid_w;
  assign mrec_rdata_o  = nvm_rdata_w;
  assign mrec_done_o   = da_map_r && !da_drain_r && nvm_done_w;
  assign mrec_err_o    = da_map_r && !da_drain_r && nvm_err_w;

  always_ff @(posedge clk_i or negedge rst_n) begin
    if (!rst_n) begin
      restore_busy_q <= 1'b0;
      //! no restore has run, so there is no proof of a valid image
      walk_blind_r   <= 1'b1;
    end else begin
      restore_busy_q <= restore_busy_o;
      //! fresh at each start; then one clock without a valid image is enough
      if (restore_busy_o && !restore_busy_q)       walk_blind_r <= ~nvm_img_valid_w;
      else if (restore_busy_o && !nvm_img_valid_w) walk_blind_r <= 1'b1;
    end
  end

  KL_nvm_backend #(
      .CLK_HZ_P        (CLK_HZ_P),
      .N_STREAM_IN_P   (N_STREAM_IN_P),
      .N_STREAM_OUT_P  (N_STREAM_OUT_P),
      .N_SPORT_IN_P    (N_SPORT_IN_P),
      .N_SPORT_OUT_P   (N_SPORT_OUT_P),
      .N_AUDIO_UNIT_P  (N_AUDIO_UNIT_P),
      .N_CLK_DOM_P     (N_CLK_DOM_P),
      //! the size of the processor's name store
      .N_NAME_P        (DESC_NAME_ENTRIES_P)
  ) u_nvm (
      .clk_i           (clk_i),
      .rst_n           (rst_n),
      .dev_req_i       (nvm_req_w),
      .dev_gnt_o       (nvm_gnt_w),
      .dev_op_i        (nvm_op_w),
      .dev_region_i    (nvm_region_w),
      .dev_offset_i    (nvm_offset_w),
      .dev_len_i       (nvm_len_w),
      .dev_wvalid_i    (nvm_wvalid_w),
      .dev_wready_o    (nvm_wready_w),
      .dev_wdata_i     (nvm_wdata_w),
      .dev_rvalid_o    (nvm_rvalid_w),
      .dev_rdata_o     (nvm_rdata_w),
      .dev_rready_i    (nvm_rready_w),
      .dev_busy_o      (nvm_busy_w),
      .dev_done_o      (nvm_done_w),
      .dev_err_o       (nvm_err_w),
      .mem_req_valid_o (nvm_mem_req_valid_o),
      .mem_req_ready_i (nvm_mem_req_ready_i),
      .mem_req_addr_o  (nvm_mem_req_addr_o),
      .mem_req_beats_o (nvm_mem_req_beats_o),
      .mem_rsp_valid_i (nvm_mem_rsp_valid_i),
      .mem_rsp_ready_o (nvm_mem_rsp_ready_o),
      .mem_rsp_data_i  (nvm_mem_rsp_data_i),
      .mem_rsp_last_i  (nvm_mem_rsp_last_i),
      .mem_rsp_err_i   (nvm_mem_rsp_err_i),
      .mem_wr_valid_o  (nvm_mem_wr_valid_o),
      .mem_wr_ready_i  (nvm_mem_wr_ready_i),
      .mem_wr_addr_o   (nvm_mem_wr_addr_o),
      .mem_wr_data_o   (nvm_mem_wr_data_o),
      .mem_wr_strb_o   (nvm_mem_wr_strb_o),
      .mem_wr_done_i   (nvm_mem_wr_done_i),
      .mem_wr_err_i    (nvm_mem_wr_err_i),
      .csr_sel_i       (nvm_csr_sel_i),
      .csr_we_i        (nvm_csr_we_i),
      .csr_addr_i      (nvm_csr_addr_i),
      .csr_wdata_i     (nvm_csr_wdata_i),
      .csr_rdata_o     (nvm_csr_rdata_o),
      .pend_i          (nvm_pend_w),
      .alarm_i         (nvm_alarm_w | amap_alarm_i),
      .nvm_backed_o    (nvm_backed_w),
      .nvm_dirty_o     (nvm_dirty_o),
      .nvm_stale_o     (nvm_stale_o),
      .nvm_verdict_o   (nvm_verdict_o),
      .img_valid_o     (nvm_img_valid_w),
      .nvm_pend_o      (nvm_pend_o),
      //! the firmware reads the open records in the register window
      .nvm_unres_o     (),
      .nvm_owed_o      (nvm_owed_o)
  );

  assign nvm_img_valid_o = nvm_img_valid_w;
  assign nvm_alarm_o     = nvm_alarm_w | amap_alarm_i;

  // ---- the processor ----
  logic        pp_tx_valid_w, pp_tx_eof_w;
  logic [7:0]  pp_tx_data_w;
  logic        pp_host_rvalid_w, pp_host_err_w;
  logic [31:0] pp_host_rdata_w;
  logic        pp_restore_done_w, pp_restore_fail_w, pp_restore_blank_w;

  //! the access of the side port, held until the processor answers
  logic        hb_pend_r, hb_we_r;
  logic [19:0] hb_addr_r;
  logic [31:0] hb_wdata_r;

  protocol_processor_top #(
      .N_STREAM_IN_P  (N_STREAM_IN_P),
      .N_STREAM_OUT_P (N_STREAM_OUT_P),
      .N_AUDIO_UNIT_P (N_AUDIO_UNIT_P),
      .N_CLK_DOMAIN_P (N_CLK_DOM_P),
      .N_CONTROL_P    (N_CONTROL_P),
      .SRP_DOM_DEF_VID_P (SRP_DOM_DEF_VID_P),
      .CLK_HZ_P       (CLK_HZ_P),
      .TIM_DIV_US_P   (TIM_DIV_US_P),
      .TIM_DIV_MS_P   (TIM_DIV_MS_P),
      .TROM_HEX_P     (TROM_HEX_P),
      .UCODE_HEX_P         (UCODE_HEX_P),
      .DESC_BASE_P         (DESC_BASE_P),
      .DESC_LINE_BYTES_P   (DESC_LINE_BYTES_P),
      .DESC_IDX_ENTRIES_P  (DESC_IDX_ENTRIES_P),
      .DESC_NAME_ENTRIES_P (DESC_NAME_ENTRIES_P),
      .DESC_MEM_TMO_CYC_P  (DESC_MEM_TMO_CYC_P),
      .RESP_BASE_P         (RESP_BASE_P),
      //! 0 until a board has a debounced identify button (1722.1-2021 7.5.1, Milan 5.4.5.4)
      .EN_IDENTIFY_NOTIF_P (1'b0)
      //! NVM_RS_TMO_CYC_P, NVM_RS_AGG_CYC_P and NVM_RETRY_BACKOFF_CYC_P are left out on purpose: the processor derives
      //! them from CLK_HZ_P
  ) u_pp (
      .clk_i               (clk_i),
      .rst_n               (rst_n),

      .aecp_cur_config_o   (aecp_cur_config_o),
      .aecp_identify_o     (aecp_identify_o),
      .aecp_clk_src_index_o(aecp_clk_src_index_o),
      .aecp_strm_started_o (aecp_strm_started_o),
      .aecp_pt_offset_o    (aecp_pt_offset_o),
      .aecp_pt_offset_v_o  (aecp_pt_offset_v_o),
      .aecp_fmt_in_o       (aecp_fmt_in_o),
      .aecp_fmt_in_v_o     (aecp_fmt_in_v_o),
      .aecp_fmt_out_o      (aecp_fmt_out_o),
      .aecp_fmt_out_v_o    (aecp_fmt_out_v_o),
      .aecp_dyn_dirty_o    (aecp_dyn_dirty_o),
      .aecp_name_wr_o      (aecp_name_wr_w),
      .aecp_nvm_stb_o      (aecp_nvm_stb_w),
      .aecp_nvm_mark_o     (aecp_nvm_mark_w),
      .aecp_lock_held_o    (aecp_lock_held_o),
      .reboot_req_o        (reboot_req_o),

      .entity_id_i         (entity_id_i),
      .entity_model_id_i   (entity_model_id_i),
      .own_mac_i           (station_mac_i),
      .talker_sources_i    (talker_sources_i),
      .talker_caps_i       (talker_caps_i),
      .listener_sinks_i    (listener_sinks_i),
      .listener_caps_i     (listener_caps_i),
      .current_cfg_i       (current_cfg_i),
      .identify_index_i    (identify_index_i),
      //! not read while EN_IDENTIFY_NOTIF_P is 0
      .identify_button_i   (1'b0),

      .entity_enable_i     (enable_i),
      .link_up_i           (link_up_i),
      .gm_change_i         (gm_change_i),
      .gm_id_i             (gm_id_i),
      .gptp_domain_i       (gptp_domain_i),

      //! Milan asks for a point-to-point port. Rank 1 is non-emergency (802.1Q Table 35-6)
      .p2p_i               (1'b1),
      .cfg_rank_i          (1'b1),
      .cfg_acc_lat_ns_i    (cfg_acc_lat_ns_i),
      .port_rate_bps_i     (port_rate_bps_i),
      .cfg_tspec_max_frame_i(cfg_tspec_max_frame_i),

      .cfg_src_en_i        (cfg_src_en_i),
      //! one AVB interface, number 0. With another number a source does not answer its PROBE_TX, and nothing counts it
      .cfg_src_iface_i     ('0),
      .cfg_stream_id_i     (cfg_stream_id_i),

      .rx_valid_i          (pp_rx_valid_w),
      .rx_data_i           (pp_rx_data_w),
      .rx_last_i           (pp_rx_last_w),

      .tx_valid_o          (pp_tx_valid_w),
      .tx_sof_o            (),
      .tx_data_o           (pp_tx_data_w),
      .tx_eof_o            (pp_tx_eof_w),
      .tx_ready_i          (pp_tx_ready_w),

      //! not used: the processor's AECP engine takes these commands itself
      .aecp_txn_valid_o    (),
      .aecp_txn_o          (),
      .aecp_txn_ready_i    (1'b0),
      .aecp_rxs_rd_slot_i  ('0),
      .aecp_rxs_rd_addr_i  ('0),
      .aecp_rxs_rd_en_i    (1'b0),
      .aecp_rxs_rd_data_o  (),
      .aecp_rxs_slot_len_o (),
      .aecp_rxs_free_i     (1'b0),
      .aecp_rxs_free_slot_i('0),

      .ctr_req_o           (ctr_req_o),
      .ctr_desc_type_o     (ctr_desc_type_o),
      .ctr_desc_index_o    (ctr_desc_index_o),
      .ctr_word_o          (ctr_word_o),
      .ctr_data_i          (ctr_data_i),
      .ctr_wait_i          (ctr_wait_i),
      .ctr_change_i        (ctr_change_i),
      .ctr_change_desc_type_i  (ctr_change_desc_type_i),
      .ctr_change_desc_index_i (ctr_change_desc_index_i),

      .amap_req_o          (amap_req_o),
      .amap_desc_type_o    (amap_desc_type_o),
      .amap_desc_index_o   (amap_desc_index_o),
      .amap_map_index_o    (amap_map_index_o),
      .amap_sel_o          (amap_sel_o),
      .amap_rec_o          (amap_rec_o),
      .amap_data_i         (amap_data_i),
      .amap_wait_i         (amap_wait_i),
      .amap_edit_req_o     (amap_edit_req_o),
      .amap_edit_phase_o   (amap_edit_phase_o),
      .amap_edit_remove_o  (amap_edit_remove_o),
      .amap_edit_desc_type_o(amap_edit_desc_type_o),
      .amap_edit_desc_index_o(amap_edit_desc_index_o),
      .amap_edit_count_o   (amap_edit_count_o),
      .amap_edit_rec_o     (amap_edit_rec_o),
      .amap_edit_record_o  (amap_edit_record_o),
      .amap_edit_value_o   (amap_edit_value_o),
      .amap_edit_data_i    (amap_edit_data_i),
      .amap_edit_wait_i    (amap_edit_wait_i),
      .gsi_req_o           (gsi_req_o),
      .gsi_kind_o          (gsi_kind_o),
      .gsi_desc_type_o     (gsi_desc_type_o),
      .gsi_desc_index_o    (gsi_desc_index_o),
      .gsi_sel_o           (gsi_sel_o),
      .gsi_ord_o           (gsi_ord_o),
      .gsi_prop_fmt_o      (gsi_prop_fmt_o),
      .gsi_data_i          (gsi_data_i),
      .gsi_wait_i          (gsi_wait_i),
      .gsi_avb_chg_i       (gsi_avb_chg_i),
      .gsi_asp_chg_i       (gsi_asp_chg_i),

      .restore_go_i        (restore_go_i),
      .restore_busy_o      (restore_busy_o),
      .restore_done_o      (pp_restore_done_w),
      .restore_fail_o      (pp_restore_fail_w),
      .restore_blank_o     (pp_restore_blank_w),
      .restore_closed_o    (restore_closed_o),
      .restore_rb_o        (restore_rb_o),
      .rs_cause_o          (rs_cause_o),
      .restore_cause_o     (restore_cause_o),
      //! alarm of the processor's writers; the map writer's is added above
      .nvm_alarm_o         (nvm_alarm_w),
      .nvm_unflushed_o     (nvm_unflushed_w),
      .d3_unflushed_o      (d3_unflushed_w),

      //! through the arbiter above
      .nvm_dev_req_o       (pp_dev_req_w),
      .nvm_dev_gnt_i       (pp_dev_gnt_w),
      .nvm_dev_op_o        (pp_dev_op_w),
      .nvm_dev_region_o    (pp_dev_region_w),
      .nvm_dev_offset_o    (pp_dev_offset_w),
      .nvm_dev_len_o       (pp_dev_len_w),
      .nvm_dev_wvalid_o    (pp_dev_wvalid_w),
      .nvm_dev_wready_i    (pp_dev_wready_w),
      .nvm_dev_wdata_o     (pp_dev_wdata_w),
      .nvm_dev_rvalid_i    (pp_dev_rvalid_w),
      .nvm_dev_rdata_i     (nvm_rdata_w),
      .nvm_dev_rready_o    (pp_dev_rready_w),
      .nvm_dev_busy_i      (pp_dev_busy_w),
      .nvm_dev_done_i      (pp_dev_done_w),
      .nvm_dev_err_i       (pp_dev_err_w),

      .host_req_valid_i    (hb_pend_r),
      .host_we_i           (hb_we_r),
      .host_addr_i         (hb_addr_r),
      .host_wdata_i        (hb_wdata_r),
      .host_rdata_o        (pp_host_rdata_w),
      .host_rvalid_o       (pp_host_rvalid_w),
      .host_err_o          (pp_host_err_w),

      //! not used: bindings come from controllers, over ACMP
      .svc_valid_i         (1'b0),
      .svc_ready_o         (),
      .svc_op_i            ('0),
      .svc_index_i         ('0),
      .svc_stream_id_i     ('0),
      .svc_da_i            ('0),
      .svc_vid_i           ('0),
      .svc_max_frame_i     ('0),
      .svc_lstn_state_i    ('0),
      .svc_rsp_valid_o     (),
      .svc_rsp_status_o    (),
      .svc_rsp_data_o      (),

      .srp_class_a_prio_o      (srp_class_a_prio_o),
      .srp_class_a_vid_o       (srp_class_a_vid_o),
      .srp_domain_adopted_o    (srp_domain_adopted_o),
      .srp_domain_change_o     (srp_domain_change_o),
      .srp_tk_decl_state_o     (srp_tk_decl_state_o),
      .srp_lstn_reg_state_o    (srp_lstn_reg_state_o),
      .srp_active_o            (srp_active_o),
      .srp_sr_admitted_o       (srp_sr_admitted_o),
      .srp_granted_slope_bps_o (srp_granted_slope_bps_o),
      .srp_src_fail_code_o     (srp_src_fail_code_o),
      .srp_src_fail_bridge_o   (srp_src_fail_bridge_o),
      .srp_sum_slope_bps_o     (srp_sum_slope_bps_o),
      .srp_over_limit_o        (srp_over_limit_o),
      .srp_tk_reg_state_o      (srp_tk_reg_state_o),
      .srp_lstn_decl_state_o   (srp_lstn_decl_state_o),
      .srp_acc_latency_o       (srp_acc_latency_o),
      .srp_snk_fail_code_o     (srp_snk_fail_code_o),
      .acmp_declaring_o        (acmp_declaring_o),
      .src_stream_id_o         (src_stream_id_o),
      .acmp_bound_o            (acmp_bound_o),
      .acmp_bound_eid_o        (acmp_bound_eid_o),
      .acmp_bound_sid_o        (acmp_bound_sid_o),
      .acmp_bound_dmac_o       (acmp_bound_dmac_o),
      .acmp_bound_vlan_o       (acmp_bound_vlan_o),
      .adp_next_avail_index_o  (adp_next_avail_index_o),

      .desc_mem_req_valid_o (desc_mem_req_valid_o),
      .desc_mem_req_ready_i (desc_mem_req_ready_i),
      .desc_mem_req_addr_o  (desc_mem_req_addr_o),
      .desc_mem_req_beats_o (desc_mem_req_beats_o),
      .desc_mem_rsp_valid_i (desc_mem_rsp_valid_i),
      .desc_mem_rsp_ready_o (desc_mem_rsp_ready_o),
      .desc_mem_rsp_data_i  (desc_mem_rsp_data_i),
      .desc_mem_rsp_last_i  (desc_mem_rsp_last_i),
      .desc_mem_rsp_err_i   (desc_mem_rsp_err_i),

      .resp_mem_req_valid_o (resp_mem_req_valid_o),
      .resp_mem_req_ready_i (resp_mem_req_ready_i),
      .resp_mem_req_addr_o  (resp_mem_req_addr_o),
      .resp_mem_req_beats_o (resp_mem_req_beats_o),
      .resp_mem_rsp_valid_i (resp_mem_rsp_valid_i),
      .resp_mem_rsp_ready_o (resp_mem_rsp_ready_o),
      .resp_mem_rsp_data_i  (resp_mem_rsp_data_i),
      .resp_mem_rsp_last_i  (resp_mem_rsp_last_i),
      .resp_mem_rsp_err_i   (resp_mem_rsp_err_i),
      .resp_mem_wr_valid_o  (resp_mem_wr_valid_o),
      .resp_mem_wr_ready_i  (resp_mem_wr_ready_i),
      .resp_mem_wr_addr_o   (resp_mem_wr_addr_o),
      .resp_mem_wr_data_o   (resp_mem_wr_data_o),
      .resp_mem_wr_strb_o   (resp_mem_wr_strb_o),
      .resp_mem_wr_done_i   (resp_mem_wr_done_i),
      .resp_mem_wr_err_i    (resp_mem_wr_err_i),

      .maap_req_valid_o        (maap_req_valid_o),
      .maap_req_ready_i        (maap_req_ready_i),
      .maap_req_release_o      (maap_req_release_o),
      .maap_req_src_o          (maap_req_src_o),
      .maap_rsp_valid_i        (maap_rsp_valid_i),
      .maap_rsp_ok_i           (maap_rsp_ok_i),
      .maap_rsp_da_i           (maap_rsp_da_i),
      .maap_conflict_valid_i   (maap_conflict_valid_i),
      .maap_conflict_src_i     (maap_conflict_src_i),
      .maap_conflict_ack_o     (maap_conflict_ack_o),

      .cfg_maap_internal_i     (cfg_maap_internal_i),
      .cfg_maap_count_i        (cfg_maap_count_i),
      .cfg_maap_seed_offset_i  (cfg_maap_seed_offset_i),
      .cfg_maap_seed_valid_i   (cfg_maap_seed_valid_i),
      .maap_addr_o             (maap_addr_o),
      .maap_addr_valid_o       (maap_addr_valid_o),
      .maap_state_o            (maap_state_o),
      .maap_conflicts_o        (maap_conflicts_o),
      .maap_defends_o          (maap_defends_o),

      .dbg_now_ms_o        (dbg_now_ms_o)
  );

  // ---- send: bytes to words ----
  //! Byte n of a word is lane n. One word of storage is enough: while a full word waits for the MAC, the processor
  //! waits. With tx_drain_i = 1 the words are packed all the same, so a bench can count frames without a MAC
  logic [TDATA_WIDTH_P-1:0]   txp_data_r;
  logic [KEEP_W_C-1:0]        txp_keep_r;
  logic                       txp_valid_r, txp_last_r;
  logic [2:0]                 txp_idx_r;

  //! the full word leaves, to the MAC or to nowhere
  logic txp_take_w;
  assign txp_take_w = txp_valid_r & (tx_drain_i | m_axis_tx_tready);

  //! no byte is taken while a full word waits
  logic pp_tx_ready_w;
  assign pp_tx_ready_w = ~txp_valid_r;

  always_ff @(posedge clk_i or negedge rst_n) begin
    if (!rst_n) begin
      txp_data_r  <= '0;
      txp_keep_r  <= '0;
      txp_valid_r <= 1'b0;
      txp_last_r  <= 1'b0;
      txp_idx_r   <= 3'd0;
    end else begin
      if (txp_take_w) begin
        txp_valid_r <= 1'b0;
        txp_keep_r  <= '0;
        txp_data_r  <= '0;
      end
      if (pp_tx_valid_w & pp_tx_ready_w) begin
        txp_data_r[8*txp_idx_r +: 8] <= pp_tx_data_w;
        txp_keep_r[txp_idx_r]        <= 1'b1;
        //! a word ends with its 8th byte or with the frame; tkeep has a 1 for each byte in it
        if (pp_tx_eof_w || (txp_idx_r == 3'd7)) begin
          txp_valid_r <= 1'b1;
          txp_last_r  <= pp_tx_eof_w;
          txp_idx_r   <= 3'd0;
        end else begin
          txp_idx_r <= txp_idx_r + 3'd1;
        end
      end
    end
  end

  assign m_axis_tx_tdata  = txp_data_r;
  assign m_axis_tx_tkeep  = txp_keep_r;
  assign m_axis_tx_tvalid = txp_valid_r & ~tx_drain_i;
  assign m_axis_tx_tlast  = txp_last_r;

  // ---- side port ----
  always_ff @(posedge clk_i or negedge rst_n) begin
    if (!rst_n) begin
      hb_pend_r    <= 1'b0;
      hb_we_r      <= 1'b0;
      hb_addr_r    <= 20'd0;
      hb_wdata_r   <= 32'd0;
      host_rdata_o <= 32'd0;
      host_ack_o   <= 1'b0;
      host_err_o   <= 1'b0;
    end else begin
      host_ack_o <= 1'b0;
      if (!hb_pend_r) begin
        if (host_req_i) begin
          hb_pend_r  <= 1'b1;
          hb_we_r    <= host_we_i;
          hb_addr_r  <= host_addr_i;
          hb_wdata_r <= host_wdata_i;
        end
      end else if (pp_host_rvalid_w) begin
        hb_pend_r    <= 1'b0;
        host_rdata_o <= pp_host_rdata_w;
        host_err_o   <= pp_host_err_w;
        host_ack_o   <= 1'b1;
      end
    end
  end

  // ---- counters ----
  always_ff @(posedge clk_i or negedge rst_n) begin
    if (!rst_n) begin
      rx_frames_o <= 16'd0;
      rx_drops_o  <= 8'd0;
      tx_frames_o <= 16'd0;
    end else begin
      if (pp_rx_valid_w & pp_rx_last_w)      rx_frames_o <= rx_frames_o + 16'd1;
      if (drop_evt_w & (rx_drops_o != 8'hFF)) rx_drops_o <= rx_drops_o + 8'd1;
      //! a frame counts when its last byte is taken
      if (pp_tx_valid_w & pp_tx_ready_w & pp_tx_eof_w)
        tx_frames_o <= tx_frames_o + 16'd1;
    end
  end

  // ---- what a finished restore may claim (Milan 5.3.8.2, 5.3.8.3 and 5.3.8.7) ----
  //! done says that the restore ended, not that it was good; CLOSED leaves it low. Only a clean completion of the
  //! settings starts the restore of the channel maps in KL_map_records; DEFAULTS leaves the reset maps. PP_STAT has
  //! both results together
  assign restore_done_o  = pp_restore_done_w;
  assign nvm_backed_o    = nvm_backed_w;
  //! nothing failed in the processor, and no record was valid
  assign restore_blank_o = pp_restore_blank_w;

  //! Without a valid image the restore read 0xFF and not the saved state. That is a failure (Milan 5.3.8.2), also if
  //! the image becomes valid later: walk_blind_r keeps what the restore itself met
  assign restore_fail_o  = pp_restore_fail_w
                         || (pp_restore_done_w && walk_blind_r);

endmodule

`default_nettype wire
