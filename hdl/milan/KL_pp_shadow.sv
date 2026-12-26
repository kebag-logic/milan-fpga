/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 *
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

//---------------------------------------------------------------------------//
/*
------------------------------------------------------------------------------
  File        : KL_pp_shadow.sv
  Description : Consumer-side integration wrapper for the protocol-processor
                submodule (protocol_processor_top, architecture of record
                v2.0) — the scenario-B P5 seam. SUBSTITUTION LANDED: this
                wrapper IS this device's IEEE 1722.1 / SRP control plane.

                WHAT THIS REPLACED, AND WHAT IT DID NOT. The repository's own
                ADP advertiser, ACMP talker/listener, AECP/AEM engine and
                lwSRP applicant are DELETED (USER, explicit and repeated:
                "remove the old code AECP/ACMP/ADP the lwSRP shall be removed
                as well. Only use the uCPU code" / "do not leave the option,
                remove everything out of the code base that is legacy"). There
                is no parameter, no fallback and no shadow arm: this module is
                instantiated unconditionally and its TX rides the control lane.

                THE AECP COMMAND SURFACE IS ACTIVE (2026-08-17,
                VERSION 0x004F). This banner said "answers NO AECP/AEM command
                at all" from 2026-08-12 until the micro-coded uCPU landed
                inside protocol_processor_top; that sentence is retired. The
                EXTERNAL AECP pop face this wrapper exposes is still tied
                ready = 0 (see the tie-off below) and that is CORRECT: the
                engine pops that queue INSIDE the processor now, so a second
                consumer here would steal its commands.

                What this entity answers today includes discovery and
                enumeration, solicited counters, selected stream, clock, and
                configuration operations, Identify control, the unsolicited
                registration pair, GET/ADD/REMOVE_AUDIO_MAPPINGS,
                GET_DYNAMIC_INFO, and MVU
                GET_MILAN_INFO. The AUTHORITY is
                protocol-processor/hdl/aecp/KL_aecp_engine.sv's OP_*_C
                constants, never this comment.

                WHAT IS STILL OPEN, and is a compliance gap rather than a
                design choice: SET_STREAM_FORMAT, SET_STREAM_INFO, name access,
                and the parent's adoption of the names' saved state (the
                bindings, the scalar records since processor pin d352bbaa,
                and the channel maps since #637, written and restored by
                milan_datapath through the record face below, persist).
                The unsolicited-notification trigger set and the
                departing-controller monitor are SERVED since VERSION
                0x0055: the four trigger pins above carry the edges only
                the integrator can see, and the processor owns the registry,
                the exclusion rule and the rate limit. The current verdict is in
                docs/testing/MILAN_V12_AUDIT_2026-08-16.md. SET_CLOCK_SOURCE is accepted and
                stored by the processor, and this wrapper exports the selected
                value. The media plane does not consume it and therefore remains
                pinned at clock_source_index 0.

                RATE. protocol_processor_top eats a 1 byte/clk stream, which
                at 100 MHz is 100 MB/s against gigabit's 125 MB/s: a byte
                serializer fed from the raw tap CANNOT keep up with line rate,
                and would corrupt frames by lagging rather than by dropping
                them. So the tap is CLASSIFIED FIRST, at aligned beat/lane
                positions (the KL_aecp_ingress recipe), and only control
                frames enter a BRAM frame FIFO ahead of the serializer:
                EtherType 0x22F0 (any DA — the processor's own validator does
                the DA work), plus the two MRP pairs its V9 rule passes,
                DA 01-80-C2-00-00-0E + 0x22EA (MSRP) and
                DA 01-80-C2-00-00-21 + 0x88F5 (MVRP). Everything else is
                terminated into the FIFO after at most two words and reclaimed
                atomically by DROP_BAD_FRAME. Control traffic is orders of
                magnitude below the serializer's rate; a frame lost to a full
                FIFO, or longer than the FIFO, is COUNTED (drop counter,
                side-port diag), read from the FIFO's own overflow indication
                and saturating at 255, and never silently absorbed.

                TAP DISCIPLINE. Like every other plane here this is a pure
                monitor: it drives nothing back onto rx_axis. It qualifies on
                tvalid && tready — the gh #65 handshake hazard: a stalled
                downstream path parks a beat with tvalid held, and a
                tvalid-only tap re-eats it.

                NVM. The device face is answered by KL_nvm_backend, the
                shipping saved-state backing store
                (docs/design/SAVED_STATE_FASTCONNECT.md sections 4, 8, 9):
                record bytes move between the processor's port and a KLJ2
                image in the integrator's main memory over a THIRD memory
                master (nvm_mem_*), and the firmware that owns the flash
                validates that image, heartbeats and acknowledges commits
                through an indexed control face (nvm_csr_*). Until the
                firmware has configured AND validated an image the backend
                answers exactly what the deleted blank-flash responder did
                (reads 0xFF, writes accepted and discarded, erase completes),
                so a build whose firmware never speaks is the documented
                no-saved-binding path and nothing else.

                AND IT MUST SAY SO IN THE STATUS. Until 0x0045 it did not.
                Every arm of the processor's per-record vendor default
                (07 §5.3 F07.9) ends the walk with restore_done and no
                restore_fail, so a blank-flash responder produced the SAME
                status word a real restore of eight bindings produces: a
                device with no media reported a completed restore. A report
                of saved state that was never saved is worse than reporting
                none, because a Milan 5.3.8.2/5.3.8.3 checklist passes on it
                and the failure only appears on a bench that cycles the
                power. So the wrapper publishes, beside done/fail:

                  nvm_backed_o   LIVE EVIDENCE, never a knob: the backend
                                 raises it when the firmware answers and
                                 drops it when a deadline lapses (design
                                 page section 9.2). No CSR write can set it,
                                 the property the old localparam had, kept
                                 now that the level moves.
                  nvm_dirty_o    the image holds committable work no slot
                                 holds yet (section 9.1)
                  nvm_stale_o    a writer loss not yet made good (9.1, 9.2)
                  nvm_pend_o     accepted work that no verified slot holds
                                 and nvm_dirty does not report: a change the
                                 producer still holds, or a record whose
                                 logical write has not completed
                                 (SAVED_STATE_SNAPSHOT_OWNERSHIP.md 6.1)
                  nvm_verdict_o  the firmware's verdict on the last image
                  nvm_img_valid_o the firmware validated the image in place
                  restore_blank_o  the walk validated zero records - blank or
                                 unframed media - as opposed to a walk that
                                 put bindings back. Never with the
                                 processor's own fail; a BLIND walk (below)
                                 reports it beside fail.
                  restore_closed_o, restore_rb_o, rs_cause_o, restore_cause_o
                                 the D3 walk's CLOSED and roll-back terminals
                                 and both walks' abort causes.

                and restore_fail_o is RAISED on a completed walk that ran
                BLIND: at some cycle of the walk no validated image stood
                behind the device face, so the bytes it read were the blank
                answer and not saved state. That is latched per walk
                (walk_blind_r below) rather than read off the live level,
                because a firmware that validates the image AFTER the walk
                would otherwise turn a blank walk into a reported restore
                without a byte having been restored: the false success
                issue #70 exists to remove, one level up. Fail is the bit
                every existing decoder of this status already reads as "not
                successful", and landing in an encoding they understand
                beats inventing a code only new software can see. Blank
                media behind a validated image is not a failure (nothing was
                ever saved, which Milan permits): it reports blank, not fail.

                CLASS-D FABRIC FACE. Everything the processor knows used to be
                reachable only through a side-port READ TRANSACTION - a
                software-paced path. An integrating fabric consumes that state
                as WIRES, every clock: a talker gate is a per-cycle AND of the
                DA gate and the stream enable, a CBS slope MUX needs the
                granted idleSlope, an RX filter needs the bound stream's DMAC.
                So every class-D output protocol_processor_top publishes is
                republished here, 1:1, same names and same flat packing. This
                wrapper adds NO logic on that path and NO interpretation: it
                is a port list, and the point of it being a port list is that
                the two files read as one contract.

                ADDRESS ALLOCATION. The processor contains KL_pp_maap, but
                this integration holds it dark through cfg_maap_internal_i=0
                and uses the per-source ALLOC/RELEASE face instead. This
                fabric's selected allocator is KL_maap, which claims one BLOCK.
                KL_pp_maap_shim.sv bridges the two models and
                milan_datapath.sv wires it between them; the 10 maap pins here
                are a pass-through so the shim can live outside this wrapper,
                next to the engine it adapts. Note what depends on it: the DA
                gate (acmp_declaring_o) is reachable ONLY through an ALLOC_DA
                success, so with the face unconnected the processor's talker
                half is dead by construction.

  Interfaces  : monitor tap on the MAC RX AXIS stream (input only);
                a simple request/ack host bridge for the side port;
                the class-D status levels and the maap request face;
                a diagnostic bundle for the CSR.

  Parameters  : see below; N_STREAM_IN_P/N_STREAM_OUT_P size the processor's
                sink/source arrays and must not exceed what the entity model
                declares.
------------------------------------------------------------------------------
*/

`default_nettype none
//! The vendored Forencich .v sources carry a timescale; a build that mixes
//! them with timescale-less SystemVerilog is flagged (IEEE 1800-2023 3.14.2.3).
//! Simulation-only — synthesis ignores it.
`timescale 1ns/1ps

module KL_pp_shadow #(
    //! MAC RX AXIS data width (the datapath's TDATA_WIDTH). 64 only.
    parameter int unsigned TDATA_WIDTH_P  = 64,
    //! clk_i frequency in Hz. Feeds the processor's timer prescaler and its
    //! saved-state times (NVM_RS_TMO_CYC_P, NVM_RS_AGG_CYC_P,
    //! NVM_RETRY_BACKOFF_CYC_P), which it derives from this value
    parameter int unsigned CLK_HZ_P       = 100_000_000,
    //! processor sink/source array sizes (F01.5 P-N-STREAM-IN/OUT)
    parameter int unsigned N_STREAM_IN_P  = 8,
    parameter int unsigned N_STREAM_OUT_P = 8,
    //! Generated product startup VID; distinct values are test fixtures only.
    parameter logic [15:0] SRP_DOM_DEF_VID_P = 16'd2,
    //! control-frame FIFO, bytes. One 1522 B frame fits with margin for the
    //! serializer's lag; 4096 is one RAMB36 at 64 b.
    parameter int unsigned RX_FIFO_BYTES_P = 4096,
    //! Timer-prescaler pass-through (09 §3 TIM time compression). The defaults
    //! are REAL time and are what silicon builds use; a testbench overrides
    //! them so a 5 s ADP cadence is reachable in a simulation, exactly as the
    //! datapath already does for CLKV_QTICK_CYC_P / LDIAG_IVAL_CYC_P. They are
    //! DERIVED from CLK_HZ_P here, never mirrored as a second literal.
    parameter int unsigned TIM_DIV_US_P = CLK_HZ_P / 32'd1_000_000,
    parameter int unsigned TIM_DIV_MS_P = 1000,
    //! ACMP listener transition-ROM image (hdl/acmp/rom/gen_ltn_rom.py)
    parameter string       TROM_HEX_P      = "ltn_rom.hex",
    //! ---- AECP descriptor store (07 §3.3) ---------------------------------
    //! The uCPU microcode image, and the geometry of the entity-model image
    //! the store fetches from the integrator's main memory. DESC_BASE_P is a
    //! COMPILE-TIME base by design - the processor holds no base register, so
    //! there is nothing for software to get wrong at runtime - and the
    //! integrator overrides it to a region of ITS memory map that software
    //! reserves and loads. Passed straight through; this wrapper adds no
    //! policy.
    parameter string       UCODE_HEX_P         = "ucode.hex",
    parameter logic [31:0] DESC_BASE_P         = 32'h2000_0000,
    parameter int unsigned DESC_LINE_BYTES_P   = 576,
    parameter int unsigned DESC_IDX_ENTRIES_P  = 32,
    parameter int unsigned DESC_NAME_ENTRIES_P = 32,
    parameter int unsigned DESC_MEM_TMO_CYC_P  = 4096,
    //! ---- AECP response buffer, also in the integrator's main memory ------
    //! The response an AECP command builds (up to 16 + DESC_LINE_BYTES_P = 592
    //! bytes at the shipping geometry) is not fabric state either: held as
    //! flops it measured 5,079 FF / 3,495 LUT inside KL_aecp_engine and it was
    //! those flops the placer could not pack on a die whose 135 block-RAM tiles
    //! were 100% spoken for. Same rule as DESC_BASE_P - a COMPILE-TIME base,
    //! never a register - with ONE difference that the integrator owns: this
    //! region is WRITTEN by the processor, so it must be reserved for the
    //! processor ALONE and it must not overlap the descriptor image. Passed
    //! straight through; this wrapper adds no policy.
    parameter logic [31:0] RESP_BASE_P         = 32'h2010_0000,
    //! ---- saved-state record allocation shape (design page section 4.2) ---
    //! One channel-map record per STREAM_PORT in each direction, one
    //! sampling-rate record per AUDIO_UNIT, one clock-source and one
    //! media-clock-reference record per CLOCK_DOMAIN. The integrator derives
    //! them from the SAME generated header as the stream counts
    //! (hdl/common/gen/adp_shape_defaults.svh); these defaults are the 8x8
    //! bench shape, never the shipping board's.
    parameter int unsigned N_SPORT_IN_P        = 8,
    parameter int unsigned N_SPORT_OUT_P       = 8,
    parameter int unsigned N_AUDIO_UNIT_P      = 1,
    parameter int unsigned N_CLK_DOM_P         = 1,
    //! CONTROL descriptors in the same entity model; sizes processor state.
    parameter int unsigned N_CONTROL_P         = 1,
    //! derived source-index width for the maap face — do not override.
    //! CLAMPED exactly as protocol_processor_top clamps its own SRC_IDX_W_C,
    //! because the shipping board elaborates this at N_STREAM_OUT_P = 1 and
    //! an unclamped $clog2(1) declares [-1:0].
    localparam int unsigned SRC_IDX_W_C = (N_STREAM_OUT_P > 32'd1)
                                          ? $clog2(N_STREAM_OUT_P) : 32'd1
) (
    input  wire        clk_i,              //! axis_clk
    input  wire        rst_n,              //! active-low reset

    //! ---- quasi-static identity (from the CSR / entity model) ----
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

    //! ---- per-source quasi-static provisioning (the TALKER HALF's oxygen) --
    //! Both of these were tied off in the shadow landing PRECISELY because a
    //! shadow must not act, and both are load-bearing now that this wrapper
    //! IS the control plane.
    //!
    //! cfg_src_en_i, bit s = "source s exists in this configuration". The
    //! processor's talker walk is gated on it: with the mask at 0 no source
    //! ever allocates a DA, acmp_declaring_o is stuck 0 and NOTHING
    //! transmits. It is a PORT and not a parameter because the number it
    //! encodes belongs to the ENTITY MODEL - milan_datapath drives it from
    //! the generated shape header (ADP_TALKER_SRC_C), so the count a
    //! controller is told at 0x618 and the count of sources that can answer
    //! are one constant, derived and never mirrored.
    input  wire [N_STREAM_OUT_P-1:0]    cfg_src_en_i,
    //! per-source stream_id, flat [64*s +: 64] - the SAME packing the class-D
    //! outputs use. This is what the processor's SRP DECLARE_TALKER puts in
    //! its StreamID and what its ACMP answers a controller; tied '0 it would
    //! declare and answer stream_id 0 for every source. The {station MAC,
    //! talker_unique_id} law is the fabric's (KL_aaf_packetizer stamps the
    //! same 64 bits onto the wire), so the integrator computes it once and
    //! hands it here rather than this wrapper inventing a second copy.
    input  wire [N_STREAM_OUT_P*64-1:0] cfg_stream_id_i,
    //! per-source TSpec MaxFrameSize for the engine-driven DECLARE_TALKER
    //! (IEEE 802.1Q-2018 35.2.2.8.4 a)), flat [16*s +: 16] like
    //! cfg_stream_id_i. Milan v1.2 4.3.3.2 Table 4.4 makes it a function of
    //! each source's FORMAT: an AAF talker's channel count (24*C + 24 + 1), the
    //! CRF Media Clock Output's PDU (28 + 1). The integrator derives both for
    //! the framers, so they arrive here rather than being re-derived. One
    //! value for every source declared the AAF number for the CRF stream
    //! (#774). On the wire a zero MaxFrameSize is a reservation for zero
    //! bandwidth, which a bridge grants and a stream then overruns.
    input  wire [N_STREAM_OUT_P*16-1:0] cfg_tspec_max_frame_i,
    //! initial accumulated_latency for the Listener direction (802.1Q
    //! 35.2.2.8.4). Same story: tied 0 in shadow mode.
    input  wire [31:0]                  cfg_acc_lat_ns_i,
    //! port rate for the SRP admission ceiling (75% of it, 802.1Q 34.3.1)
    input  wire [31:0]                  port_rate_bps_i,

    //! ---- level controls ----
    input  wire        enable_i,           //! Milan 5.6.1 boot gate (CSR bit)
    //! start the NVM boot restore walk. REQUIRED ON EVERY BOOT since
    //! processor pin a8f8ce81 (its issue 92): the processor holds its ACMP
    //! listener from reset until the walk ends, so a boot that never starts
    //! it never answers a listener command. milan_datapath drives it from
    //! PP_CTRL[1], which the firmware's nvm_boot() sets.
    input  wire        restore_go_i,
    input  wire        link_up_i,          //! link status (already synced)
    input  wire        gm_change_i,        //! GM_CHANGE strobe from gptp
    input  wire [63:0] gm_id_i,            //! current gm_id
    input  wire [7:0]  gptp_domain_i,      //! current gptp domain number

    //! ---- MAC RX monitor tap (INPUT ONLY — never drives tready) ----
    input  wire [TDATA_WIDTH_P-1:0]     rx_tdata_i,  //! little lane order
    input  wire [TDATA_WIDTH_P/8-1:0]   rx_tkeep_i,  //! final-beat byte mask
    input  wire                         rx_tvalid_i, //! beat valid
    input  wire                         rx_tready_i, //! consumer accepts (gh #65)
    input  wire                         rx_tlast_i,  //! final beat of frame

    //! ---- GET_COUNTERS read face (1722.1-2021 7.4.42, Milan v1.2 5.4.2.25) ----
    //! Straight through to protocol_processor_top, names and directions
    //! unchanged. The processor parses the command and lays out Table 7-157's
    //! 32-quadlet block; THIS WRAPPER OWNS NOTHING about what the numbers
    //! mean, because the events Milan Table 5.6 counts happen in the
    //! integrator's stream datapath (milan_datapath drives it from
    //! KL_avtp_rx_monitor_ctx's diag_q_o).
    //!
    //! `ctr_wait_i` is a HOLD, not a ready: 0 means "the answer is on
    //! ctr_data_i now". The submodule banner offers an unwired face as the
    //! safe state, and in isolation that is true - it answers 0 with an empty
    //! mask. It is NOT available here: this tree's pp_shadow harness is
    //! warnings-are-errors (USER 2026-08-12), so six unconnected ports are six
    //! fatal PINMISSING and the unconnected state does not compile. Wiring is
    //! mandatory, not optional.
    output logic        ctr_req_o,          //! a quadlet is being asked for
    output logic [15:0] ctr_desc_type_o,    //! AECPDU @24
    output logic [15:0] ctr_desc_index_o,   //! AECPDU @26
    output logic  [5:0] ctr_word_o,         //! 0..31 = block quadlet, 32 = mask
    input  wire  [31:0] ctr_data_i,         //! that quadlet, 1722.1 value order
    input  wire         ctr_wait_i,         //! HOLD the beat (not a ready)

    //! ---- Table 5.22 GET_COUNTERS notification trigger (Milan 5.4.5.2) ----
    //! The read face above is a PULL: it answers whatever the integrator's
    //! counters hold when the processor asks. Nothing in it says WHEN a
    //! counter moved, so the processor cannot know it owes a push. These
    //! three pins are that missing edge, and they are a SCALAR face on
    //! purpose: one changed descriptor per cycle, named by the same
    //! {type, index} pair the read face uses. The integrator owns the
    //! serialisation (milan_datapath's round-robin over its per-descriptor
    //! dirty pulses), the processor owns the registry, the coalescing and
    //! the one-push-per-descriptor-per-second limit.
    input  wire         ctr_change_i,       //! one served descriptor's counters moved
    input  wire  [15:0] ctr_change_desc_type_i,  //! AECPDU @24 of that descriptor
    input  wire  [15:0] ctr_change_desc_index_i, //! AECPDU @26 of that descriptor

    //! ---- GET_AUDIO_MAP read face (1722.1-2021 7.4.44, Milan v1.2 5.4.2.26) ----
    //! Straight through to protocol_processor_top, names and directions
    //! unchanged - the counters bargain again. The processor parses the
    //! command, enforces the 7.4.44.1 page rule and lays out the response;
    //! THIS WRAPPER OWNS NOTHING about the mappings, because they live in
    //! the integrator's routing fabric (milan_datapath answers from the
    //! render crossbar's map RAM, the same flops CHMAP_LOOP 0x914 reads).
    //! Same warnings-are-errors rule as the counters face: wiring is
    //! mandatory, not optional - an unconnected pin is a fatal PINMISSING
    //! in this tree's pp_shadow harness.
    output logic        amap_req_o,         //! a word is being asked for
    output logic [15:0] amap_desc_type_o,   //! AECPDU @24 (STREAM_PORT_INPUT or _OUTPUT)
    output logic [15:0] amap_desc_index_o,  //! AECPDU @26
    output logic [15:0] amap_map_index_o,   //! AECPDU @28 - the page
    output logic  [1:0] amap_sel_o,         //! 0 NMAPS, 1 GEOM, 2 RECORD
    output logic  [7:0] amap_rec_o,         //! record ordinal within the page
    input  wire  [63:0] amap_data_i,        //! the word (upper 32 zero unless RECORD)
    input  wire         amap_wait_i,        //! HOLD the beat (not a ready)

    //! ---- ADD/REMOVE_AUDIO_MAPPINGS transaction face --------------------
    //! Straight through to protocol_processor_top. The integrator validates
    //! the full staged command before accepting any phase-5 write.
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
    //! One clk_i-cycle pulse from the parent's phase-5 live-map write enable.
    //! Sampled on the write edge; same clk_i/rst_n, low during reset.
    //! No pulse for unchanged/refused records or repeated held beats.
    input  wire         amap_live_wr_i,

    //! ---- channel-map record face (#637) ---------------------------------
    //! The channel maps are this parent's to persist (the processor's 07
    //! §5.1, the ruling on its issue 83; SAVED_STATE_MATERIALIZATION.md 15
    //! item 2, amended): milan_datapath's map record writer and restore reach
    //! KL_nvm_backend through this face. It is the backend's device face,
    //! with the same contract the processor's NVM port meets (request held
    //! until the grant, one byte per handshake, one done or err per
    //! command), shared with that port by the arbiter below. mrec_abort_i
    //! abandons the granted command: the arbiter drains a READ's bytes and
    //! never pads a WRITE (the processor port's containment rule). The
    //! backend ends a WRITE left with no byte after its T_WSTARVE_MS_P, and
    //! that err ends the drain.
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
    //! a map record holds an accepted change the window does not hold yet:
    //! its dirty bit, retired at the done of the record's untainted WRITE
    //! (D3 7.1). Same clk_i/rst_n.
    input  wire         amap_unflushed_i,
    //! the map writer gave a record up after its last attempt (DR2c):
    //! reset-sticky, ORed into the backend's alarm and nvm_alarm_o
    input  wire         amap_alarm_i,

    //! ---- Milan-info gather face (06 SS6.2/SS6.10) ----
    //! Straight through to protocol_processor_top: GET_STREAM_INFO /
    //! GET_AVB_INFO / GET_AS_PATH ask one word at a time and milan_datapath
    //! answers from its binding view, SRP registrars and gPTP plane - the
    //! same warnings-are-errors rule as the other faces, wiring mandatory.
    //! A STREAM_INPUT's selectors 5 and 7 never reach this face, and its
    //! selector 4 failure-code byte is replaced: the processor answers
    //! those from its own listener record and SRP registrar (#508).
    output logic        gsi_req_o,          //! a word is being asked for
    output logic [1:0]  gsi_kind_o,         //! 0 STRI / 1 AVB / 2 ASP
    output logic [15:0] gsi_desc_type_o,    //! addressed descriptor_type
    output logic [15:0] gsi_desc_index_o,   //! addressed descriptor_index
    output logic  [3:0] gsi_sel_o,          //! word selector within the kind
    output logic  [7:0] gsi_ord_o,          //! array ordinal (ASP path, AVB maps)
    //! the PROPOSED stream format while a SET_STREAM_FORMAT is in flight;
    //! kind 0 selector 15 asks the integrator to judge it (bit 0 supported,
    //! bit 1 every mapping-referenced channel survives, Milan §5.4.2.7)
    output logic [63:0] gsi_prop_fmt_o,
    input  wire  [63:0] gsi_data_i,         //! the word
    input  wire         gsi_wait_i,         //! HOLD the beat (not a ready)
    input  wire         gsi_avb_chg_i,      //! integrator-side AVB-info word changed
    //! integrator-side SERVED AS_PATH sequence changed. This is the processor's
    //! sole trigger: it MUST cover entry-0 grandmaster identity changes and
    //! active published tail/count changes, while suppressing only aliases of
    //! the selected owner. Option-off counts 0/1 alias under a stable GM;
    //! fabric counts 0/1 are the distinct empty and {thisClock} sequences:
    //! count one is this station's own path before a peer (FPGA-gPTP #82),
    //! and a received sequence gains thisClock, so an explicit one-entry [GM]
    //! PathTrace is count two (FPGA-gPTP #85). Every hidden tail while GM=0
    //! aliases to empty in either mode.
    //! milan_datapath drives it from one complete served-sequence comparator.
    input  wire         gsi_asp_chg_i,

    //! ---- side-port host bridge (CSR-driven, one outstanding access) ----
    input  wire        host_req_i,         //! single-cycle request strobe
    input  wire        host_we_i,          //! 1 = write
    input  wire [19:0] host_addr_i,        //! 20-bit WORD address
    input  wire [31:0] host_wdata_i,       //! write data
    output logic [31:0] host_rdata_o,      //! read data, valid with ack
    output logic       host_ack_o,         //! completion strobe
    output logic       host_err_o,         //! access refused (with ack)

    //! ---- MAC TX, packed to AXIS (the control-lane leg) ----
    //! The processor emits ONE merged byte stream for every protocol it
    //! owns; its per-protocol arbitration is internal. That stream carries
    //! ADP + ACMP + SRP — the AECP lanes are idle until P4 — and it rides
    //! the control cascade as the ONE control leg beside MAAP.
    output logic [TDATA_WIDTH_P-1:0]   m_axis_tx_tdata,  //! little lane order
    output logic [TDATA_WIDTH_P/8-1:0] m_axis_tx_tkeep,  //! contiguous from lane 0
    output logic                       m_axis_tx_tvalid,
    output logic                       m_axis_tx_tlast,
    input  wire                        m_axis_tx_tready,
    //! 1 = discard the processor's frames and count them; 0 = the packed
    //! AXIS port above is the real egress. milan_datapath drives it 0 — the
    //! drain survives only as the harness lever that lets a testbench count
    //! the processor's frames without standing up a MAC.
    input  wire                        tx_drain_i,

    //! ---- descriptor-image memory master (07 §3.3, READ-ONLY) ------------
    //! Straight through to protocol_processor_top, names and directions
    //! unchanged. THE INTEGRATOR OWNS THE BRIDGE: this repository's SoC wires
    //! it to LiteX main memory (sw/litex/milan_soc.py), because on this board
    //! the entity model lives in DDR3. Tying req_ready_i to 0 is legal and
    //! documented - the store's watchdog abandons the burst and every
    //! READ_DESCRIPTOR degrades to NO_SUCH_DESCRIPTOR rather than hanging -
    //! but it must be a DELIBERATE tie with a banner, never an oversight.
    output logic                       desc_mem_req_valid_o,
    input  wire                        desc_mem_req_ready_i,
    output logic [31:0]                desc_mem_req_addr_o,
    output logic [8:0]                 desc_mem_req_beats_o,
    input  wire                        desc_mem_rsp_valid_i,
    output logic                       desc_mem_rsp_ready_o,
    input  wire  [63:0]                desc_mem_rsp_data_i,
    input  wire                        desc_mem_rsp_last_i,
    input  wire                        desc_mem_rsp_err_i,

    //! ---- AECP response-buffer memory master (03 §7, READ + WRITE) -------
    //! A SECOND, INDEPENDENT main-memory master, straight through to
    //! protocol_processor_top with names and directions unchanged. It is not
    //! the descriptor face and it may not share one: both are watchdog-bounded
    //! clients with one outstanding transaction each, and merging them would
    //! mean an arbiter whose grant has to be released correctly on every
    //! timeout arm of BOTH. The integrator's memory system already arbitrates.
    //!
    //! THREE THINGS DIFFER FROM desc_mem_* ABOVE, and all three are the
    //! bridge's obligation (protocol_processor_top's banner is the contract):
    //!   * resp_mem_rsp_ready_o is REAL BACKPRESSURE - it is NOT tied 1 the way
    //!     the descriptor face's is, because the buffer takes a beat only once
    //!     the frame builder has spent the previous one. A bridge SHALL hold a
    //!     beat until it is taken.
    //!   * the WRITE channel is ONE outstanding SINGLE-BEAT write, 8-byte
    //!     aligned, big-endian lane (byte addr+n is wr_data[63-8n -: 8]),
    //!     wr_strb bit n enabling byte n - and a byte whose strobe is 0 SHALL
    //!     NOT be modified. wr_done_i is a ONE-CYCLE COMMIT PULSE, same cycle
    //!     as wr_ready_i for a posted bridge or any later cycle for an
    //!     acknowledged one; no further write is issued until it arrives.
    //!   * ORDERING: a read request accepted after a write reported done SHALL
    //!     observe that write.
    //! Tying req_ready_i and wr_ready_i to 0 is legal and documented - the
    //! buffer's watchdog voids the response and KL_aecp_engine answers a
    //! well-formed ENTITY_MISBEHAVING rather than hanging - but, exactly as for
    //! the descriptor face, it must be a DELIBERATE tie with a banner and never
    //! an oversight. This repository's SoC bridges it to LiteX main memory
    //! (sw/litex/milan_soc.py).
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

    //! ---- saved-state record image memory master (READ + WRITE) ----------
    //! A THIRD main-memory master, KL_nvm_backend's: the persisted record
    //! image lives in the integrator's main memory (design page section 8.1)
    //! and this face moves record bytes between the processor's NVM port and
    //! that image. SAME CONTRACT as resp_mem_* above, to the letter, and a
    //! separate face for the same reason: one-transaction clients, and the
    //! integrator's memory system as the arbiter. Tying req_ready_i and
    //! wr_ready_i to 0 is legal ONLY for an integration whose firmware never
    //! configures an image: an unconfigured backend never issues a
    //! transaction, a configured one waits for the bridge.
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

    //! ---- saved-state backend control face (design page section 8.2) -----
    //! The firmware's control tuple: image base and length, sequence number,
    //! verdict and validity, heartbeat and commit strobes, and the per-port
    //! channel-map record lengths. Straight through to KL_nvm_backend; record
    //! DATA never crosses here. A read is answered the same cycle.
    input  wire                        nvm_csr_sel_i,        //! control-face access
    input  wire                        nvm_csr_we_i,         //! 1 = write
    input  wire  [5:0]                 nvm_csr_addr_i,       //! word index (KL_nvm_backend's csr_addr_i)
    input  wire  [31:0]                nvm_csr_wdata_i,      //! write data
    output logic [31:0]                nvm_csr_rdata_o,      //! read data, the same cycle

    //! ---- maap face (02 §4.2) — THE ADDRESS ALLOCATOR SEAM ----
    //! Passed straight through to protocol_processor_top, names and
    //! directions unchanged. The fabric's allocator is a BLOCK allocator
    //! (KL_maap) and this is a PER-SOURCE face; KL_pp_maap_shim.sv bridges
    //! the two and milan_datapath.sv wires it between them. Leaving these
    //! unconnected is legal but structurally kills the talker half: the DA
    //! gate below is reachable only through an ALLOC_DA success, so
    //! acmp_declaring_o would be stuck at 0 and no source would ever declare
    //! a Talker attribute to SRP either.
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

    //! ---- the INTERNAL Annex B option (processor 11; quasi-static) ------
    //! The processor now carries its own MAAP engine (KL_pp_maap). With
    //! cfg_maap_internal_i = 0 (this fabric's shipping value) the engine is
    //! dark, the per-source face above stays the seam, and behaviour is
    //! byte-identical to the pre-engine top. 1 answers the talker from the
    //! processor's own Annex B claim and quiesces the external port group -
    //! the KL_maap-retirement option, taken only when the fabric's own
    //! allocator is REMOVED in the same build (two Annex B engines defending
    //! one wire is a protocol violation, not a redundancy).
    input  wire                        cfg_maap_internal_i,    //! 1 = internal allocator
    input  wire  [7:0]                 cfg_maap_count_i,       //! block size to claim
    input  wire  [15:0]                cfg_maap_seed_offset_i, //! preferred pool offset
    input  wire                        cfg_maap_seed_valid_i,  //! 1 = first walk probes the seed
    //! the internal claim, republished (KL_maap-compatible naming; all-zero
    //! while the internal engine is dark)
    output logic [47:0]                maap_addr_o,        //! claimed base DMAC (source 0)
    output logic                       maap_addr_valid_o,  //! 1 = Annex B DEFEND (claim held)
    output logic [1:0]                 maap_state_o,       //! 0 INITIAL / 1 PROBE / 2 DEFEND
    output logic [7:0]                 maap_conflicts_o,   //! re-address events (saturating)
    output logic [7:0]                 maap_defends_o,     //! DEFEND frames sent (saturating)

    //! ---- the AECP SETTINGS face (Milan §5.3.x) ------------------------
    //! NOT the whole dynamic store. It holds eight fields and exposes five.
    //! Absent because KL_aecp_dyn_state has no corresponding output:
    //! current_sampling_rate, which AECP serves, and both current_format
    //! fields, which no microprogram reads or writes yet. What IS below is
    //! republished 1:1 so the fabric can act on a
    //! setting rather than be told about it. Every one reads its reset
    //! default until a controller writes it, so a datapath that leaves these
    //! unread behaves exactly as it did before the store existed — which is
    //! how they land here ahead of their consumers.
    output logic [15:0]                aecp_cur_config_o,   //! ENTITY.current_configuration
    output logic  [7:0]                aecp_identify_o,     //! IDENTIFY, 0 or 255
    output logic [15:0]                aecp_clk_src_index_o,//! CLOCK_DOMAIN[0] clock source
    //! Per sink, 1 = started (Milan §5.3.8.7). LIVE since issue #78 and
    //! LOAD-BEARING: `milan_datapath` gates the listener accept pulse on it,
    //! so a bound sink reading 0 here receives, matches and counts its
    //! AVTPDUs and hands the media path nothing. Its source is the ACMP
    //! BINDING RECORD, not the AECP dynamic-state store - the store's
    //! selector 6 is retired, because the state is a property of the binding
    //! ("undefined when the Stream Input is not bound") and only the record
    //! has that lifecycle. The port name's `aecp_` prefix is historical: the
    //! AECP commands MOVE the bit, the record OWNS it.
    output logic [N_STREAM_IN_P-1:0]   aecp_strm_started_o,
    //! per-row settings, value beside its valid bit (offsets at [32k +: 32],
    //! formats at [64k +: 64]). A value whose valid bit is clear is a reset
    //! zero, not a setting - consumers fold, never read bare.
    output logic [N_STREAM_OUT_P*32-1:0] aecp_pt_offset_o,
    output logic [N_STREAM_OUT_P-1:0]    aecp_pt_offset_v_o,
    output logic [N_STREAM_IN_P*64-1:0]  aecp_fmt_in_o,
    output logic [N_STREAM_IN_P-1:0]     aecp_fmt_in_v_o,
    output logic [N_STREAM_OUT_P*64-1:0] aecp_fmt_out_o,
    output logic [N_STREAM_OUT_P-1:0]    aecp_fmt_out_v_o,
    output logic                       aecp_dyn_dirty_o,    //! a persisted field moved
    output logic                       aecp_lock_held_o,    //! LOCK_ENTITY ownership is live
    //! the processor's REBOOT request (#203): a level, 0 from reset, held
    //! until rst_n, rising once the SUCCESS response, the notifications
    //! and any ENTITY_DEPARTING have left (IEEE 1722.1-2021 7.4.43).
    //! milan_datapath resets the end station on it (#787)
    output logic                       reboot_req_o,

    //! ---- class-D SRP status levels (02 §6, F02.10) — THE FABRIC FACE ----
    //! Every one of these is a straight pass-through of the identically named
    //! protocol_processor_top output: same name, same width, same flat
    //! packing (index s at [W*s +: W]), so the two port lists read as ONE
    //! contract and a divergence is a compile error rather than a silent
    //! re-interpretation. They are combinational reads of clk_i-domain
    //! registers; a consumer in another clock domain owns its own 2FF
    //! synchroniser. Read protocol_processor_top.sv's own banner for what
    //! each level MEANS - it is not repeated here, because a second copy of
    //! that prose is a second copy that drifts.
    output logic [2:0]                   srp_class_a_prio_o,      //! SRclassPriority, DEFAULTS until adopted
    output logic [11:0]                  srp_class_a_vid_o,       //! SRclassVID, DEFAULTS until adopted
    output logic                         srp_domain_adopted_o,    //! 1 = adopted a bridge Domain
    output logic                         srp_domain_change_o,     //! one-cycle DOMAIN_CHANGE
    output logic [N_STREAM_OUT_P*2-1:0]  srp_tk_decl_state_o,     //! per-source self-declared Talker attr
    //! per-source registered Listener attr as its FourPackedEvents value
    //! (802.1Q 35.2.2.7.4, srp_pkg::srp_decl_e): 0 none/Ignore,
    //! 1 AskingFailed, 2 Ready, 3 ReadyFailed - a code, never a one-hot
    output logic [N_STREAM_OUT_P*2-1:0]  srp_lstn_reg_state_o,
    //! Processor ACTIVE: includes Listener registration and optimistic admission.
    //! Parent decision #551 deliberately qualifies this with srp_sr_admitted_o
    //! per source for every CRF/AAF licence; ACTIVE alone is insufficient.
    output logic [N_STREAM_OUT_P-1:0]    srp_active_o,
    //! Raw per-source grant, excluding optimism. Each declaration clears its
    //! grant until the current TSpec is evaluated (processor #112). Pending
    //! rounds hold other grants and the published slope sum and over-limit.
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

    //! ---- class-D ACMP / ADP status levels ----
    output logic [N_STREAM_OUT_P-1:0]    acmp_declaring_o,        //! per-source DA gate open (THE talker egress gate)
    //! per-source CURRENT stream_id, flat [64*s +: 64]: cfg_stream_id_i
    //! after reset, moved after a MAAP conflict (processor #202). The framers
    //! stamp it and GET_STREAM_INFO answers an output's stream_id with it.
    output logic [N_STREAM_OUT_P*64-1:0] src_stream_id_o,
    output logic [N_STREAM_IN_P-1:0]     acmp_bound_o,            //! per-sink binding installed, DEBOUNCED
    output logic [N_STREAM_IN_P*64-1:0]  acmp_bound_eid_o,        //! per-sink bound talker entity_id
    output logic [N_STREAM_IN_P*64-1:0]  acmp_bound_sid_o,        //! per-sink bound stream_id
    output logic [N_STREAM_IN_P*48-1:0]  acmp_bound_dmac_o,       //! per-sink bound stream destination MAC
    output logic [N_STREAM_IN_P*12-1:0]  acmp_bound_vlan_o,       //! per-sink bound stream VLAN id
    output logic [31:0]                  adp_next_avail_index_o,  //! available_index the NEXT ENTITY_AVAILABLE carries

    //! ---- observability ----
    output logic       restore_busy_o,     //! restore walk running
    output logic       restore_done_o,     //! restore sequencing complete (NOT a verdict)
    output logic       restore_fail_o,     //! the completed restore did NOT restore: torn read-back, or no backend at all
    output logic       nvm_backed_o,       //! LIVE: the firmware behind the device face answered in time (section 9.2)
    output logic       restore_blank_o,    //! the completed walk validated ZERO records
    //! The D3 walk's terminal and causes, straight through from
    //! protocol_processor_top (docs/design/SAVED_STATE_MATERIALIZATION.md 5.2,
    //! 8.7): CLOSED is fail and never done, AECP held until reset; roll-back is
    //! DEFAULTS after a pass-1 abort; rs_cause_o is the D3 walk's first abort
    //! cause and restore_cause_o the binding walk's, both valid with fail.
    output logic       restore_closed_o,   //! the D3 walk ended CLOSED
    output logic       restore_rb_o,       //! the D3 walk rolled back to DEFAULTS
    output logic [2:0] rs_cause_o,         //! D3 abort cause: 1 torn, 2 device, 3 deadline, 5 passes disagree, 6 descriptor, 7 image
    output logic [1:0] restore_cause_o,    //! binding walk cause: 1 torn, 2 device, 3 deadline
    output logic       nvm_alarm_o,        //! a record producer exhausted its write attempts
    output logic       nvm_dirty_o,        //! the image holds committable work no slot holds
    output logic       nvm_stale_o,        //! a writer loss that has not been made good
    output logic       nvm_pend_o,         //! accepted work no verified slot holds and nvm_dirty does not report (snapshot-ownership 6.1)
    output logic [3:0] nvm_verdict_o,      //! the firmware's verdict on the last image offered
    output logic       nvm_img_valid_o,    //! the firmware validated the image in the window
    output logic [15:0] rx_frames_o,       //! control frames handed to the PP
    output logic [7:0] rx_drops_o,         //! control frames lost to a full FIFO, or longer than the FIFO, saturating at 255
    output logic [15:0] tx_frames_o,       //! frames the PP WOULD have sent
    output logic [31:0] dbg_now_ms_o       //! the processor's ms timebase
);

  localparam int unsigned KEEP_W_C = TDATA_WIDTH_P/8;

  // V9 / EtherType constants — MUST match KL_pp_rx_validator's own
  // (DA_MSRP_C / DA_MVRP_C / ET_1722_C / ET_MSRP_C / ET_MVRP_C). A frame this
  // filter drops is a frame the processor can never see, so a divergence here
  // is silent starvation, not a wrong answer.
  localparam logic [47:0] DA_MSRP_C = 48'h01_80_C2_00_00_0E;
  localparam logic [47:0] DA_MVRP_C = 48'h01_80_C2_00_00_21;
  localparam logic [15:0] ET_1722_C = 16'h22F0;
  localparam logic [15:0] ET_MSRP_C = 16'h22EA;
  localparam logic [15:0] ET_MVRP_C = 16'h88F5;

  // ======================================================================= //
  //  RX classify + forward (aligned lanes only, no variable byte muxes)     //
  // ======================================================================= //
  //! A beat is consumed by the stream only when both sides handshake.
  logic beat_w;
  assign beat_w = rx_tvalid_i & rx_tready_i;

  //! beat 0: DA lanes 0-5. beat 1: EtherType lanes 4-5 (wire bytes 12,13).
  logic [47:0] da_num_w;
  logic [15:0] etype_w;
  assign da_num_w = {rx_tdata_i[7:0],   rx_tdata_i[15:8],
                     rx_tdata_i[23:16], rx_tdata_i[31:24],
                     rx_tdata_i[39:32], rx_tdata_i[47:40]};
  //! EtherType is wire bytes 12,13 = beat-1 LANES 4 and 5, i.e. tdata[39:32]
  //! and tdata[47:40] (lane j = tdata[8j +: 8]). Getting this one lane wrong
  //! reads bytes 13,14 instead and NOTHING is ever classified as control —
  //! the tap goes silently deaf, which is exactly how the pp_shadow suite
  //! found it: every accept check read a structural zero while the processor
  //! itself was demonstrably alive on the side port and transmitting.
  //! KL_maap.sv:275-277 is the silicon-proven reference: lane 4 == 0x22,
  //! lane 5 == 0xF0.
  assign etype_w  = {rx_tdata_i[39:32], rx_tdata_i[47:40]};

  typedef enum logic [1:0] {FW_HEAD0, FW_HEAD1, FW_BODY, FW_SKIP} fw_state_e;
  fw_state_e fw_S;

  logic [47:0] da_r;      //! DA latched at beat 0, tested at beat 1

  logic                     fw_valid_w, fw_last_w, fw_user_w;
  logic [TDATA_WIDTH_P-1:0] fw_data_w;
  logic [KEEP_W_C-1:0]      fw_keep_w;
  logic                     fw_ready_w;

  //! accept decision, evaluated at beat 1 against the latched DA
  logic accept_w;
  assign accept_w = (etype_w == ET_1722_C)
                 || ((da_r == DA_MSRP_C) && (etype_w == ET_MSRP_C))
                 || ((da_r == DA_MVRP_C) && (etype_w == ET_MVRP_C));

  always_comb begin
    fw_valid_w = 1'b0;
    fw_data_w  = rx_tdata_i;
    fw_keep_w  = rx_tkeep_i;
    fw_last_w  = rx_tlast_i;
    fw_user_w  = 1'b0;
    unique case (fw_S)
      FW_HEAD0: begin
        // Always write beat 0 — the decision is not available until beat 1.
        // A frame ending here is a runt (< 8 B): mark it bad.
        fw_valid_w = beat_w;
        fw_user_w  = rx_tlast_i;
      end
      FW_HEAD1: begin
        fw_valid_w = beat_w;
        // Reject: terminate the frame into the FIFO NOW (2 words spent,
        // reclaimed atomically) instead of streaming the whole thing.
        if (!accept_w) begin
          fw_last_w = 1'b1;
          fw_user_w = 1'b1;
        end
      end
      FW_BODY: begin
        fw_valid_w = beat_w;
      end
      default: begin  // FW_SKIP — the rest of a rejected frame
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

  //! A control frame the tap kept, lost to a full FIFO or longer than the
  //! FIFO (#854). The tap cannot backpressure the NIC, so the loss is
  //! counted, never hidden. With FRAME_FIFO, DROP_WHEN_FULL and
  //! DROP_OVERSIZE_FRAME the FIFO holds tready high and drops by itself a
  //! frame it has no room for, or one longer than its whole depth, raising
  //! status_overflow for the cycle after that frame's last beat
  //! (verilog-axis axis_fifo), so the
  //! count reads that indication, not the handshake. A runt or a refused
  //! frame ends marked bad and is reclaimed either way, so its overflow loses
  //! no control frame: the count takes an overflow only after the last beat
  //! of a frame the tap kept, as that beat records it.
  logic drop_evt_w, ff_overflow_w, last_kept_r;
  always_ff @(posedge clk_i or negedge rst_n) begin
    if (!rst_n) begin
      last_kept_r <= 1'b0;
    end else if (fw_valid_w && fw_ready_w && fw_last_w) begin
      last_kept_r <= (fw_S == FW_BODY) || ((fw_S == FW_HEAD1) && accept_w);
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

  // ======================================================================= //
  //  Byte serializer — 64 b words out of the FIFO, 1 B/clk into the PP      //
  // ======================================================================= //
  logic [TDATA_WIDTH_P-1:0] ser_data_r;
  logic [KEEP_W_C-1:0]      ser_keep_r;
  logic                     ser_last_r;
  logic                     ser_busy_r;
  logic [2:0]               ser_idx_r;

  //! last valid lane of the held word (keep is contiguous from lane 0)
  logic [2:0] ser_top_w;
  always_comb begin
    ser_top_w = 3'd0;
    for (int unsigned i = 0; i < KEEP_W_C; i++) begin
      if (ser_keep_r[i]) ser_top_w = 3'(i);
    end
  end

  //! pop only when idle: one word in flight at a time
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

  // ======================================================================= //
  //  Saved-state backing store (design page sections 4, 8 and 9)           //
  // ======================================================================= //
  //! KL_nvm_backend answers the processor's NVM device face out of the KLJ2
  //! record image in main memory and publishes the section 9 status and the
  //! snapshot-ownership contract of
  //! docs/design/SAVED_STATE_SNAPSHOT_OWNERSHIP.md. What this wrapper adds is
  //! exactly two things, both fabric evidence:
  //!
  //!   * pend: the backend's pend_i is a LEVEL (snapshot-ownership section
  //!     6.1), 1 while the producer holds accepted work it has not yet
  //!     written through the device face. Its producers are the record
  //!     writers: the binding manager's unflushed sinks, the D3 writer's
  //!     unflushed scalar and name records, and since #637 the parent's map
  //!     writer (amap_unflushed_i), each retired at the done of the
  //!     whole-record window write
  //!     (docs/design/SAVED_STATE_MATERIALIZATION.md 5.2 and 7.1). The
  //!     accepted live name writes are still held sticky beside them, because
  //!     the parent has not adopted the name stage (D3 18.3).
  //!     aecp_dyn_dirty_o LEFT pend_i with the D3 writer: it is set by any
  //!     persisted-row write since reset, a restore write included, and never
  //!     clears, so it would hold pend at 1 over every durable scalar. It stays
  //!     exported as a diagnostic.
  //!   * a blind walk: whether a validated image stood behind the device face
  //!     for EVERY cycle of the restore walk. Latched per walk, because the
  //!     verdict is about the bytes the walk read, not about the image's
  //!     state when someone reads the status later.
  logic        nvm_req_w, nvm_gnt_w, nvm_wvalid_w, nvm_wready_w;
  logic        nvm_rvalid_w, nvm_rready_w, nvm_busy_w, nvm_done_w, nvm_err_w;
  logic [1:0]  nvm_op_w;
  logic [7:0]  nvm_region_w, nvm_wdata_w, nvm_rdata_w;
  logic [15:0] nvm_offset_w, nvm_len_w;
  logic        nvm_backed_w, nvm_img_valid_w, nvm_pend_w, nvm_alarm_w;
  logic        restore_busy_q, walk_blind_r;

  //! Binding, scalar and map changes stay pending until their record
  //! completes or alarms. The parent has not adopted the name stage, so the
  //! accepted name writes keep their sticky source, cleared only at reset.
  //! The later class-6/7 marks still delimit command completion; waiting for
  //! those marks would claim durability over a live change.
  //!
  //! All events and the backend use clk_i and the shared rst_n. No CDC is
  //! introduced. Map phase 5 cannot stall after accepted phase 1. The
  //! accepting map pulse still feeds pend_i directly, because the backend
  //! registers that input on the SAME edge as the live write and the map
  //! writer's dirty bit reads 1 only from the next cycle (#637). The parent
  //! shares its actual write enable; unchanged maps raise nothing.
  logic [N_STREAM_IN_P-1:0] nvm_unflushed_w;
  logic                     d3_unflushed_w;
  logic                     aecp_name_wr_w;
  logic                     aecp_live_wr_w;
  logic                     aecp_live_pend_r;
  logic                     aecp_nvm_stb_w;
  logic [7:0]               aecp_nvm_mark_w;
  //! Command-completion marks remain available for future materialization.
  logic                     unused_aecp_marks_w;
  assign unused_aecp_marks_w = ^{aecp_nvm_stb_w, aecp_nvm_mark_w};

  assign aecp_live_wr_w = aecp_name_wr_w
                        | amap_live_wr_i;

  //! names only: the map writer's dirty bits own the map changes (#637)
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

  //! ---- the device face, shared (#637) ------------------------------------
  //! KL_nvm_backend has ONE device face and two initiators now: the
  //! processor's NVM port (its binding manager and D3 writer behind
  //! KL_pp_nvm_mgr_arb) and the parent's map record writer. The backend
  //! serves one command at a time and names none of its bytes, so the
  //! command it has accepted belongs to the side selected when it accepted
  //! it, until its done or err:
  //!   * the selection (da_map_r) moves only while the backend is idle with
  //!     no grant, done or err in the cycle, no drain, and the selected side
  //!     not requesting; then it goes to the other side if that one asks.
  //!     A side that keeps asking is never preempted, so the backend's
  //!     capture hold defers it without handing its grant away, and the
  //!     processor port's ERASE then WRITE stays one run. A tie goes to the
  //!     processor, as the selection resets to it;
  //!   * the processor port's grant contract holds: a grant comes at most
  //!     one cycle after the edge that sampled its request, from the
  //!     backend's own registered grant, because a request is presented only
  //!     while its side is selected;
  //!   * the map writer's abandon: a command the backend took for it (busy or
  //!     granted in the abort's cycle) is DRAINED here until the backend ends
  //!     it. A READ's bytes are swallowed; a WRITE gets no byte, and the
  //!     backend ends it with err once T_WSTARVE_MS_P has passed with no
  //!     byte and nothing owed by the memory, as it ends the processor
  //!     port's abandoned write. Every later request waits for that
  //!     terminal, or for a reset while the memory still owes a beat (D3
  //!     6.4, the drain; section 15 item 4, amended).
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
  //! informational at the port (its banner): done and err delimit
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
      //! no walk has run yet: a done with no walk behind it is blind
      walk_blind_r   <= 1'b1;
    end else begin
      restore_busy_q <= restore_busy_o;
      //! fresh evidence when a walk starts, then any blind cycle sticks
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
      //! one NAME record per name-store entry: the same count the processor's
      //! descriptor store is built with, so the two cannot disagree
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
      //! the per-record diagnostic is read on the backend's OWN status word,
      //! PP_NVM_STAT[23], and the writer prints the open ids from words 8..15
      //! (snapshot-ownership section 16, option A): the parent publishes the
      //! one summary bit and no shape-sized vector
      .nvm_unres_o     ()
  );

  assign nvm_img_valid_o = nvm_img_valid_w;
  assign nvm_alarm_o     = nvm_alarm_w | amap_alarm_i;

  // ======================================================================= //
  //  The processor                                                          //
  // ======================================================================= //
  logic        pp_tx_valid_w, pp_tx_eof_w;
  logic [7:0]  pp_tx_data_w;
  logic        pp_host_rvalid_w, pp_host_err_w;
  logic [31:0] pp_host_rdata_w;
  logic        pp_restore_done_w, pp_restore_fail_w, pp_restore_blank_w;

  //! one outstanding side-port access: hold the request until it completes
  logic        hb_pend_r, hb_we_r;
  logic [19:0] hb_addr_r;
  logic [31:0] hb_wdata_r;

  protocol_processor_top #(
      .N_STREAM_IN_P  (N_STREAM_IN_P),
      .N_STREAM_OUT_P (N_STREAM_OUT_P),
      //! Dynamic-state rows share the generated descriptor census.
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
      //! P-EN-IDENTIFY-NOTIFICATION stays 0 until a debounced board button is
      //! wired to identify_button_i (processor lane C6, manager ruling on protocol-processor #80)
      .EN_IDENTIFY_NOTIF_P (1'b0)
      //! NOT bound here, on purpose: NVM_RS_TMO_CYC_P (each restore wait's
      //! deadline), NVM_RS_AGG_CYC_P (the whole restore's, from restore_go_i)
      //! and NVM_RETRY_BACKOFF_CYC_P (the gap between record write attempts).
      //! The processor derives all three from the CLK_HZ_P bound above, which is
      //! this wrapper's clk_i frequency, so they follow the parent clock. A
      //! value or formula restated here would be a second copy of the DR3a
      //! and DR2c rulings (docs/design/SAVED_STATE_MATERIALIZATION.md 5.1,
      //! 15.1) that a clock change would leave behind.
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
      //! no identification button on this board yet: tied off, and never read
      //! while EN_IDENTIFY_NOTIF_P is 0 (IEEE 1722.1-2021 7.5.1, Milan 5.4.5.4)
      .identify_button_i   (1'b0),

      .entity_enable_i     (enable_i),
      .link_up_i           (link_up_i),
      .gm_change_i         (gm_change_i),
      .gm_id_i             (gm_id_i),
      .gptp_domain_i       (gptp_domain_i),

      //! SRP quasi-static. Milan mandates point-to-point.
      //!
      //! RANK IS 1, NOT 0. 802.1Q Table 35-6: the Rank bit of PriorityAndRank
      //! is 0 = EMERGENCY, 1 = non-emergency, and this device's declarations
      //! have always carried the non-emergency rank (the deleted lwsrp_pkg
      //! pinned PriorityAndRank at 0x70 = priority 3, rank 1). The 1'b0 here
      //! was a shadow-mode don't-care - a drained declaration can say
      //! anything - and would have put an emergency-rank Talker Advertise on
      //! the wire the moment the drain came off.
      .p2p_i               (1'b1),
      .cfg_rank_i          (1'b1),
      .cfg_acc_lat_ns_i    (cfg_acc_lat_ns_i),
      .port_rate_bps_i     (port_rate_bps_i),
      //! source s declares slot s (processor #190)
      .cfg_tspec_max_frame_i(cfg_tspec_max_frame_i),

      //! Which talker sources exist — straight from the port, which the
      //! integrator derives from the entity shape (see the port's banner).
      .cfg_src_en_i        (cfg_src_en_i),
      //! ONE AVB interface on this board, so every source sits on interface
      //! 0. This is not a placeholder: KL_acmp_talker SILENTLY IGNORES a
      //! PROBE_TX whose interface_index disagrees with the source's, and the
      //! processor's own rx_if_index is 0, so any other value here would make
      //! the talker deaf with no counter moving anywhere.
      .cfg_src_iface_i     ('0),
      //! the per-source stream_id the SRP DECLARE_TALKER and the ACMP talker
      //! answer with — the fabric's {station MAC, uid} law, computed once by
      //! the integrator and passed straight through (see the port's banner).
      .cfg_stream_id_i     (cfg_stream_id_i),

      .rx_valid_i          (pp_rx_valid_w),
      .rx_data_i           (pp_rx_data_w),
      .rx_last_i           (pp_rx_last_w),

      .tx_valid_o          (pp_tx_valid_w),
      .tx_sof_o            (),
      .tx_data_o           (pp_tx_data_w),
      .tx_eof_o            (pp_tx_eof_w),
      .tx_ready_i          (pp_tx_ready_w),

      //! P4 uCPU seam — unlanded at this pin, tied per the top's contract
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

      //! Dynamic state is served by AECP but is not consumed by this wrapper
      //! yet. Name every output explicitly so integration lint cannot mistake
      //! the deliberate boundary for an accidentally omitted connection.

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
      //! either processor record producer's reset-sticky alarm; alarm_i and
      //! nvm_alarm_o OR in the map writer's (#637)
      .nvm_alarm_o         (nvm_alarm_w),
      .nvm_unflushed_o     (nvm_unflushed_w),
      .d3_unflushed_o      (d3_unflushed_w),

      //! through the device-face arbiter above (#637)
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

      //! Reserved config-plane seam, held inactive. Bindings arrive over the
      //! wire (ACMP) and reservations follow them, which is the
      //! ATDECC-authoritative shape this device is built to.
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

      //! ---- class-D fabric face: straight through, 1:1 ------------------
      //! Deliberately NOT repacked, NOT reduced and NOT renamed. A consumer
      //! needs the per-index values (its CBS slope MUX reads one source's
      //! granted slope, its RX filter reads one sink's DMAC), and the flat
      //! [W*s +: W] packing is the same convention cfg_stream_id_i already
      //! uses in the other direction.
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

      //! ---- maap face: straight through to KL_pp_maap_shim outside -------
      //! descriptor-image master: straight through to the integrator
      .desc_mem_req_valid_o (desc_mem_req_valid_o),
      .desc_mem_req_ready_i (desc_mem_req_ready_i),
      .desc_mem_req_addr_o  (desc_mem_req_addr_o),
      .desc_mem_req_beats_o (desc_mem_req_beats_o),
      .desc_mem_rsp_valid_i (desc_mem_rsp_valid_i),
      .desc_mem_rsp_ready_o (desc_mem_rsp_ready_o),
      .desc_mem_rsp_data_i  (desc_mem_rsp_data_i),
      .desc_mem_rsp_last_i  (desc_mem_rsp_last_i),
      .desc_mem_rsp_err_i   (desc_mem_rsp_err_i),

      //! response-buffer master: straight through as well, read AND write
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

  // ======================================================================= //
  //  TX packer — the processor's 1 B/clk stream into 64 b AXIS beats        //
  // ======================================================================= //
  //! Little lane order, matching the RX tap and every plane on this board:
  //! wire byte n of a beat lands in lane n, tdata[8n +: 8].
  //!
  //! The processor offers at most one byte per clock and a beat carries
  //! eight, so a single beat register is always faster than the source; it
  //! only has to stall the processor while a completed beat waits for the
  //! arbiter. That stall is the whole backpressure story — there is no FIFO
  //! here and none is needed.
  //!
  //! In drain mode the packer still runs, so the frame COUNTER and the
  //! packing logic are exercised identically to the wired case; only the
  //! egress is thrown away. A drain that bypassed the packer would leave it
  //! untested until the day it first mattered. milan_datapath drives
  //! tx_drain_i = 0 - the drain is a harness lever now, not a mode.
  logic [TDATA_WIDTH_P-1:0]   txp_data_r;
  logic [KEEP_W_C-1:0]        txp_keep_r;
  logic                       txp_valid_r, txp_last_r;
  logic [2:0]                 txp_idx_r;

  //! a completed beat is consumed by the arbiter, or swallowed when draining
  logic txp_take_w;
  assign txp_take_w = txp_valid_r & (tx_drain_i | m_axis_tx_tready);

  //! room for another byte: only when no completed beat is waiting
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
        //! close the beat on the 8th byte OR at end of frame, whichever
        //! comes first — tkeep then marks exactly the bytes that are real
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

  //! tvalid is held low while draining, so a harness that drains cannot put a
  //! frame on the wire by accident: the drain is structural, not a
  //! convention. milan_datapath does not drain.
  assign m_axis_tx_tdata  = txp_data_r;
  assign m_axis_tx_tkeep  = txp_keep_r;
  assign m_axis_tx_tvalid = txp_valid_r & ~tx_drain_i;
  assign m_axis_tx_tlast  = txp_last_r;

  // ======================================================================= //
  //  Side-port host bridge                                                  //
  // ======================================================================= //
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

  // ======================================================================= //
  //  Shadow counters — the only evidence that the processor is alive        //
  // ======================================================================= //
  always_ff @(posedge clk_i or negedge rst_n) begin
    if (!rst_n) begin
      rx_frames_o <= 16'd0;
      rx_drops_o  <= 8'd0;
      tx_frames_o <= 16'd0;
    end else begin
      if (pp_rx_valid_w & pp_rx_last_w)      rx_frames_o <= rx_frames_o + 16'd1;
      if (drop_evt_w & (rx_drops_o != 8'hFF)) rx_drops_o <= rx_drops_o + 8'd1;
      //! count on the ACCEPTED final byte: the processor now sees real
      //! backpressure, so tx_valid alone no longer means the byte moved
      if (pp_tx_valid_w & pp_tx_ready_w & pp_tx_eof_w)
        tx_frames_o <= tx_frames_o + 16'd1;
    end
  end

  // ======================================================================= //
  //  Saved-state verdict (Milan v1.2 5.3.8.2/5.3.8.3/5.3.8.7)              //
  // ======================================================================= //
  //! done stays the SEQUENCING level the processor publishes: both walks ran
  //! to a COMPLETE or DEFAULTS terminal (CLOSED is fail and never done).
  //! Everything below is what the walk is allowed to CLAIM. milan_datapath
  //! sequences its #637 map restore from these levels and composes PP_STAT's
  //! busy, done, fail and blank with that restore's (pp_stat_*_w).
  assign restore_done_o  = pp_restore_done_w;
  assign nvm_backed_o    = nvm_backed_w;
  //! the processor's combined blank: both walks sequenced, neither failed and
  //! neither validated a record, so a device error that loses the one saved
  //! record never reads blank (docs/design/SAVED_STATE_MATERIALIZATION.md 5.2,
  //! H8). The blind-walk latch below is unchanged: a walk with no validated
  //! image behind the device face still reports fail beside its blank.
  assign restore_blank_o = pp_restore_blank_w;

  //! A completed walk that ran BLIND is a FAILED restore, not a successful
  //! one: with no validated image behind the device face the bytes it read
  //! were the blank answer, so the bound state Milan 5.3.8.2 requires to
  //! survive a power cycle was not restored. Raising the processor's own fail
  //! level is what puts it in the encoding existing readers of this status
  //! already treat as unsuccessful. It is gated on done so the verdict is a
  //! verdict: before a restore has run there is nothing to have failed. And
  //! it is the walk's OWN evidence, latched above, never the live image
  //! state: validating the image after the walk restores nothing.
  assign restore_fail_o  = pp_restore_fail_w
                         || (pp_restore_done_w && walk_blind_r);

endmodule

`default_nettype wire
