// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// milan_datapath with the protocol processor as THE control plane — the
// SUBSTITUTION harness.
//
// THE PREMISE INVERTED (2026-08-13). This file used to grade "shadow
// discipline": the processor was elaborated beside a live legacy 1722.1/SRP
// plane with tx_drain_i = 1, and the safety property was that the MAC TX port
// stayed SILENT no matter how hard the processor wanted to transmit. That
// plane is deleted. milan_datapath instantiates KL_pp_shadow unconditionally,
// ties tx_drain_i to 0 and merges the processor's packed TX with MAAP's
// through ctl_tx_mux, so the property is now the exact opposite and sections
// D and F grade it that way: the processor's frames MUST reach the MAC.
//
// What this suite proves, and why each check exists:
//
//   A. The plane is THERE and the CSR window decodes it. PP_STAT carries a
//      constant 0x5B tag, so a structural zero (the answer every undecoded
//      address gives) can never be mistaken for "present and idle".
//
//   B. The RX path works end to end: MAC AXIS beat -> aligned-lane classifier
//      -> control-frame FIFO -> byte serializer -> the processor's own
//      validator. The counter only moves when the processor ACCEPTED a whole
//      frame, so it is evidence about the processor, not about the wrapper.
//
//   C. The classifier REJECTS non-control traffic. This is the check that
//      protects the board: the serializer runs at 1 B/clk = 100 MB/s against
//      gigabit's 125 MB/s, so an unfiltered tap would lag and corrupt rather
//      than drop. A frame that should not enter must not enter.
//
//   D. SUBSTITUTION — the processor OWNS THE WIRE. It is driven until its own
//      TX frame counter moves, and frames must EGRESS at the MAC TX boundary
//      over the same window. This is the check that would catch a build that
//      left tx_drain_i asserted, or a ctl_tx_mux leg that was never connected:
//      with the legacy plane deleted, a drained processor is a device that
//      answers nothing at all.
//
//   E. The side port answers over the CSR bridge with the processor's OWN
//      magic word ("KLPP") and its shape. That word is generated inside
//      protocol_processor_top, so reading it is proof the fabric is alive and
//      clocked, not that the bridge returns a plausible constant.
//
//   F. THE ADP ADVERTISEMENT IS DECODED, NOT COUNTED. A frame census is weak
//      evidence - it cannot tell an ENTITY_AVAILABLE from a runt. The ADPDU
//      that egresses is rebuilt byte for byte from the 0x600 CSR identity
//      group (entity_id, entity_model_id, capabilities, the RO 0x618/0x61C
//      shape words, the gPTP pair) and compared against the wire, every byte
//      except the available_index, which is graded separately for strict
//      growth. That comparison is also the sharpest available corruption
//      detector for the shared control lane: one spliced MAAP beat and the
//      compare fails.
//
//   G. The CLASS-D FABRIC FACE is reachable AND LIVE. A port read once at
//      reset proves only that a wire exists; adp_next_avail_index_o is read
//      before the processor has ever advertised (must be 0) and again after
//      its compressed ADP cadence has fired (must have grown), so the check
//      is about a moving engine and not about a constant.
//
//   H. The MAAP ADAPTER REFUSES SAFELY. With no claimed block the shim must
//      still ACCEPT every request and ANSWER it — ok = 0 — because the
//      processor's allocator-busy flag is cleared only by a response: accept
//      once without answering and that source never allocates again. So the
//      graded invariant is accepted == answered, globally, plus "the DA gate
//      stayed shut" and "the plane kept serving" (side port still answers,
//      control frames still accepted). This is the regression test for the
//      one hazard this adapter can create.
//
//   I. The MAAP ADAPTER GRANTS. With KL_maap in ANNOUNCE the same request is
//      answered ok = 1 with base + source_index, and the processor's
//      per-source DA gate (acmp_declaring_o — reachable ONLY through an
//      ALLOC_DA success) goes HIGH. The granted address is checked against
//      the pool base and the offset KL_maap publishes in MAAP_STAT0, so a
//      shim that answered a plausible constant fails.
//
//   K. THE SHARED CONTROL LANE. ctl_tx_mux merges the processor's packed TX
//      with KL_maap's PROBE/ANNOUNCE PDUs. Both sources must be REPRESENTED
//      at the MAC boundary (an interleave test where only one side ever
//      transmits proves nothing), every frame must be WELL FORMED (its
//      declared control_data_length must account for its actual length, and
//      no beat before the last may carry a partial tkeep), and the TX-trunk
//      arbiters must show no abort and no stall: an abort is the watchdog
//      injecting a close beat, which IS a corrupted frame on the wire.
//      A_TXARB_DIAG's lane map is LSB-first 0 ctl_tx, 1 aaf_final, 2 crf_dp,
//      3 adp_tx, and bits 7:4 are a documented structural zero.
//
//   J. The global anti-wedge invariant: accepted == answered over every cycle.
//
//   DR. A control frame LOST TO A FULL FIFO IS COUNTED (#854). The tap cannot
//      backpressure the MAC and its FIFO drops a whole frame it has no room
//      for while holding tready high, so the drop count must come from the
//      FIFO's own overflow indication. 100 back-to-back 64-byte ADP frames
//      (and eight of 16 bytes, kept at their second beat) outrun the
//      serializer, which drains eight bytes every nine cycles (one byte a
//      cycle while it holds a word, one cycle to pop each word); the harness
//      counts every frame the serializer hands to the processor, whole and in
//      order, and requires the frames offered less the frames handed out to
//      equal PP_DIAG[15:8]. A refused frame that meets the full FIFO loses no
//      control frame and is not counted. A one-beat runt is not counted
//      either: rx_mac_filter ahead of the tap drops every runt, and a build
//      that prunes the filter (RXFILT_P = 0, RXFILT_PRUNED here, which
//      drops_mutant.py builds) lets runts meet the full FIFO. A frame as long
//      as the FIFO (4,096 bytes) fits; one byte longer, the FIFO drops it
//      even when empty, and it is lost and counted. The count saturates at
//      255.
//
// The talker source enable is NOT a -G any more: KL_pp_shadow's SRC_EN_MASK_P
// is deleted and milan_datapath drives cfg_src_en_i from the entity shape
// ({ACMP_SRC_C{1'b1}}), so every declared STREAM_OUTPUT is live on every
// build. There is no "no source enabled" arm left to select.
//
// Frames are injected LITTLE-LANE (tdata[7:0] = first wire byte). That is the
// silicon convention of the RX tap: KL_maap.sv (function lane) reads it so and tests the
// EtherType at lanes 4/5. The vlan_frame() helper in milan_dp/sim_main.cpp
// packs the OTHER way for the TX classifier path; copying it here would feed
// the processor byte-swapped frames and every accept check would read a
// silent zero.

#include "Vmilan_datapath.h"
#include "Vmilan_datapath___024root.h"
#include "verilated.h"
#include "../../common/verilator_harness.hpp"
#include <cstdio>
#include <cstring>
#include <cstdint>
#include <set>
#include <vector>
#include <array>
#include <deque>
#include <algorithm>

// The ADPDU's entity_capabilities is the ENGINE's own constant. The Makefile
// reads it out of pp_adp_pkg.sv and passes it here, so this harness cannot
// grade the wire against a word it wrote into a CSR itself (#398, #465). A
// build that does not supply it is a build whose expected frame would be
// invented, so it fails here rather than defaulting to anything.
#ifndef PP_ADP_ENTITY_CAPS_C
#error "PP_ADP_ENTITY_CAPS_C must come from pp_adp_pkg::ADP_ENTITY_CAPS_C"
#endif

#ifndef DECLARATION_OUTPUTS
#define DECLARATION_OUTPUTS 1
#endif

//! 1 in a build of milan_datapath with RXFILT_P = 0 (the Makefile's RXFILT=0,
//! which drops_mutant.py builds): no rx_mac_filter ahead of the tap, so a
//! one-beat runt reaches it (#854)
#ifndef RXFILT_PRUNED
#define RXFILT_PRUNED 0
#endif

namespace {

//! Everything the substitution harness owns: the Verilated model it
//! observes, the check tally, the free-running MAC TX census, the two
//! memory models behind the descriptor and response-buffer faces, and the
//! graded phases that used to be one 1 369-line `main` (I.2, F.3).
class PpShadowHarness {
 public:
    //! the model is owned for the whole of `run()`: the destructor runs
    //! `final()` and frees it on every path out, so there is no teardown at
    //! the bottom of this function to skip (R.11, R.20, C.149)
    int run(bool pending_only, bool first_probe_only, bool crf_stop_only,
            bool reboot_only, bool drops_only) {
        const milan::tb::Model<Vmilan_datapath> model;
        dut = model.get();                  // the harness's observing pointer

        printf("=== milan_datapath + the protocol processor AS the control plane ===\n");
        //! the descriptor image must be in "memory" BEFORE the first clock: the
        //! store's boot walk (header probe -> index map) starts out of reset
        build_desc_image();
        do_reset();

        if (reboot_only) {
            grade_reboot_resets_the_end_station();
        } else if (drops_only) {
            grade_control_frames_lost_to_a_full_fifo_are_counted();
        } else if (first_probe_only) {
            provision_the_identity_before_enable();
            enable_the_entity_and_read_the_class_d_baseline();
            grade_maap_refuses_without_wedging();
            grade_maap_grants_and_opens_the_da_gate();
        } else if (crf_stop_only) {
            grade_crf_stop_regression();
        } else if (!pending_only) {
            grade_declaration_reset_and_rx();
            grade_plane_presence_and_csr_window();
            provision_the_identity_before_enable();
            grade_absent_backend_reports_no_restore();
            grade_control_face_and_liveness();
            const uint32_t aidx0 = enable_the_entity_and_read_the_class_d_baseline();
            grade_side_port_answers_with_the_processor_magic();
            grade_control_frame_reaches_the_validator();
            grade_non_control_traffic_is_rejected();
            grade_the_wire_carries_the_processor();
            grade_class_d_face_moves(aidx0);
            grade_adp_advertisement_is_byte_exact();
            grade_maap_refuses_without_wedging();
            grade_maap_grants_and_opens_the_da_gate();
            grade_maap_output_boundaries();
            grade_the_device_answers_aecp();
            grade_descriptor_memory_withdrawn();
            grade_response_buffer_memory();
            grade_shared_control_lane();
            grade_global_anti_wedge_invariant();
            grade_a_registered_listener_as_a_controller_reads_it();
            grade_sampling_rate_as_a_controller_sets_it();
            grade_a_registered_talker_as_a_bound_sink_reads_it();
            grade_stream_fields_only_while_settled();
            grade_heal_before_answer();
            grade_backend_rejection_reaches_the_processor();
            grade_generated_domain_binding();
            //! after every check that reads the drop count as 0
            grade_control_frames_lost_to_a_full_fifo_are_counted();
        }
        if (!first_probe_only && !crf_stop_only && !reboot_only && !drops_only) {
            grade_pending_live_writes();
#if DECLARATION_OUTPUTS == 2
            if (!pending_only) grade_crf_stop_regression();
#endif
            //! LAST: an accepted REBOOT ends the processor's service until reset
            if (!pending_only) grade_reboot_resets_the_end_station();
        }

        printf("----------------------------------------------------------------\n");
        printf("pp_shadow: %ld checks, %ld failures\n", checks, fails);
        printf("RESULT: %s\n", fails ? "FAIL" : "PASS");
        return fails ? 1 : 0;
    }

 private:
    Vmilan_datapath* dut = nullptr;
    uint64_t cycle_count = 0;
    long checks = 0;
    long fails = 0;

    // ---- free-running observers -------------------------------------------------
    // Sampled on EVERY simulated cycle (from lo(), the settled pre-edge state), so
    // nothing that happens between two CSR reads can be missed. The maap face is
    // two cycles wide per transaction; polling it from the check sites would grade
    // whatever the sampling happened to land on.
    //
    // The class-D levels and the maap face are read through Verilator's flat root
    // handle. They are datapath NETS marked `verilator public_flat_rd` — the same
    // mechanism media_tick_p / aaf_stream_en_w already use — and NOT a CSR window:
    // no software reads this state yet, and inventing a CSR for it would be a
    // VERSION story for a register with no consumer.
    struct MaapObs {
        long accepted   = 0;   // req_valid && req_ready — the shim took a request
        long answered   = 0;   // rsp_valid              — the shim completed one
        long granted    = 0;   // rsp_valid && rsp_ok    — with an address
        long released   = 0;   // req_valid && req_release — a RELEASE_DA offered
        // The response has no source tag. Pair it with the accepted request.
        unsigned pending_source = 0;
        bool response_pending = false;
        bool pending_release = false;
        long unpaired_responses = 0;
        std::array<long, DECLARATION_OUTPUTS> source_grants{};
        std::array<long, DECLARATION_OUTPUTS> source_refusals{};
        std::array<uint64_t, DECLARATION_OUTPUTS> source_da{};
        long declaring_cycles = 0;  // cycles acmp_declaring_o[0] was high
    };
    MaapObs mo;

    // ---- MAC TX frame census, whole frames, byte for byte ----------------------
    // The old census kept only a destination MAC per frame, because the graded
    // property was "no frame at all". Now that the processor owns the wire the
    // frame CONTENT is the evidence, so every egressed frame is retained.
    struct TxFrame {
        std::vector<uint8_t> bytes;
        uint64_t start_cycle = 0;
        uint64_t end_cycle = 0;
        int  beats      = 0;
        bool short_beat = false;   // a non-final beat with a partial tkeep
    };
    std::vector<TxFrame> tx_frames;
    bool     tx_open = false;
    long     tx_bad_keep = 0;      // partial tkeep before tlast, any frame
    long     tx_beats_total = 0;

    static constexpr uint64_t MAAP_DST = 0x91E0F000FF00ull;  // KL_maap's own TX DA

    std::vector<std::vector<uint8_t>> rx_fabric_frames;
    std::vector<uint8_t> rx_fabric_open;

    void observe() {
        auto* rp = dut->rootp;
        if (dut->axis_resetn && rp->milan_datapath__DOT__rx_fabric_valid_w) {
            for (int lane = 0; lane < 8; ++lane)
                if ((rp->milan_datapath__DOT__rx_fabric_keep_w >> lane) & 1)
                    rx_fabric_open.push_back(static_cast<uint8_t>(
                        rp->milan_datapath__DOT__rx_fabric_data_w >> (8 * lane)));
            if (rp->milan_datapath__DOT__rx_fabric_last_w) {
                rx_fabric_frames.push_back(rx_fabric_open);
                rx_fabric_open.clear();
            }
        }
        if (rp->milan_datapath__DOT__pp_maap_req_valid_w
            && rp->milan_datapath__DOT__pp_maap_req_ready_w) {
            mo.accepted++;
            mo.pending_source = rp->milan_datapath__DOT__pp_maap_req_src_w;
            mo.response_pending = true;
            mo.pending_release = rp->milan_datapath__DOT__pp_maap_req_release_w;
        }
        if (rp->milan_datapath__DOT__pp_maap_req_valid_w
            && rp->milan_datapath__DOT__pp_maap_req_release_w) mo.released++;
        if (rp->milan_datapath__DOT__pp_maap_rsp_valid_w) {
            mo.answered++;
            if (!mo.response_pending) ++mo.unpaired_responses;
            if (rp->milan_datapath__DOT__pp_maap_rsp_ok_w) {
                mo.granted++;
                if (mo.response_pending && mo.pending_source < mo.source_grants.size()) {
                    ++mo.source_grants[mo.pending_source];
                    mo.source_da[mo.pending_source] = rp->milan_datapath__DOT__pp_maap_rsp_da_w;
                } else {
                    ++mo.unpaired_responses;
                }
            }
            if (mo.response_pending && !mo.pending_release
                && !rp->milan_datapath__DOT__pp_maap_rsp_ok_w
                && mo.pending_source < mo.source_refusals.size())
                ++mo.source_refusals[mo.pending_source];
            mo.response_pending = false;
        }
        if (rp->milan_datapath__DOT__pp_cd_acmp_declaring_w & 1u) mo.declaring_cycles++;

        if (dut->m_axis_mac_tx_tvalid && dut->m_axis_mac_tx_tready) {
            if (!tx_open) {
                tx_frames.push_back(TxFrame());
                tx_frames.back().start_cycle = cycle_count;
                tx_open = true;
            }
            TxFrame& f = tx_frames.back();
            const uint8_t keep = static_cast<uint8_t>(dut->m_axis_mac_tx_tkeep);
            const uint64_t d   = dut->m_axis_mac_tx_tdata;
            for (int l = 0; l < 8; l++)
                if ((keep >> l) & 1) f.bytes.push_back(static_cast<uint8_t>((d >> (8 * l)) & 0xFF));
            f.beats++;
            tx_beats_total++;
            if (!dut->m_axis_mac_tx_tlast && keep != 0xFF) {
                f.short_beat = true; tx_bad_keep++;
            }
            if (dut->m_axis_mac_tx_tlast) {
                f.end_cycle = cycle_count;
                tx_open = false;
                mac.queue.emplace_back(cycle_count + kMacSfCycles, f.bytes);
            }
        }
        mac_step();
        reboot_observe();
    }

    // ---- [RB]'s MAC: the transmit side behind the datapath's MAC port -----
    // THE WIRE, NOT THE PORT (#787). On silicon a REBOOT's ENTITY_DEPARTING
    // reached the datapath's MAC port and never the wire: the SoC's MilanMAC
    // (sw/litex/milan_soc.py) still held it in its crossing and its
    // store-and-forward FIFO when the PHY reset arrived. This model is that
    // shape. A frame may leave kMacSfCycles after its last beat entered;
    // frames leave in order, each taking its preamble and start delimiter,
    // its bytes padded to 60, its FCS and the inter-frame gap at
    // mac.octet_cycles clocks per octet. Its wire-side output is the graded
    // seam: every frame is recorded with the clocks its first and last octet
    // left. It flips i_ethtxend_tgl on each last octet, as MilanMAC's toggle
    // does at phy.sink, and that toggle survives every reset like the real
    // one. kMacHoldCycles after o_reboot_phy_hold rises the PHY is in reset
    // (MilanMAC's two-flop crossing and the PHY reset storage): the frame on
    // the wire is cut there and every frame still queued is lost. A frame
    // that enters afterwards is counted apart: it was offered to a MAC whose
    // PHY was already held, as at a cut. `dead` stops the transmit clock.
    static constexpr uint64_t kMacSfCycles   = 8;
    static constexpr uint64_t kMacHoldCycles = 3;
    static constexpr uint64_t kMacGapOctets  = 12;
    struct WireFrame {
        std::vector<uint8_t> bytes;
        uint64_t start = 0;
        uint64_t end = 0;
    };
    struct MacModel {
        uint64_t octet_cycles = 1;
        bool dead = false;
        bool tgl = false;
        uint64_t hold_cycles = 0;
        std::deque<std::pair<uint64_t, std::vector<uint8_t>>> queue;
        bool busy = false;
        std::vector<uint8_t> cur;
        uint64_t cur_start = 0;
        uint64_t left = 0;
        uint64_t gap = 0;
        std::vector<WireFrame> wire;
        std::vector<std::vector<uint8_t>> cut;    //! on the wire when the PHY reset hit
        std::vector<std::vector<uint8_t>> lost;   //! in the MAC then
        bool in_reset = false;
        long late = 0;                            //! entered while the PHY was held
    };
    MacModel mac;

    //! the reset the SoC's MAC shares with the datapath: everything it held
    //! is gone, the toggle is not
    void mac_reset() {
        mac.queue.clear();
        mac.busy = false;
        mac.cur.clear();
        mac.left = mac.gap = 0;
        mac.hold_cycles = 0;
        mac.in_reset = false;
    }

    void mac_step() {
        MacModel& m = mac;
        m.hold_cycles = dut->o_reboot_phy_hold ? m.hold_cycles + 1 : 0;
        if (m.hold_cycles >= kMacHoldCycles) {
            if (!m.in_reset) {
                if (m.busy) m.cut.push_back(m.cur);
                for (auto& q : m.queue) m.lost.push_back(std::move(q.second));
            } else {
                m.late += static_cast<long>(m.queue.size());
            }
            m.in_reset = true;
            m.queue.clear();
            m.busy = false;
            m.gap = 0;
        } else if (!m.dead) {
            m.in_reset = false;
            if (m.busy) {
                if (--m.left == 0) {
                    m.wire.push_back({m.cur, m.cur_start, cycle_count});
                    m.tgl = !m.tgl;
                    m.busy = false;
                    m.gap = kMacGapOctets * m.octet_cycles;
                }
            } else if (m.gap != 0) {
                --m.gap;
            } else if (!m.queue.empty() && m.queue.front().first <= cycle_count) {
                m.cur = std::move(m.queue.front().second);
                m.queue.pop_front();
                m.busy = true;
                m.cur_start = cycle_count;
                m.left = (8 + std::max<uint64_t>(m.cur.size(), 60) + 4) * m.octet_cycles;
            }
        }
        dut->i_ethtxend_tgl = m.tgl;
    }

    //! [RB]'s evidence: the reset outputs at the datapath ports, on every
    //! cycle of the run. Before the [RB] REBOOT is sent no cycle may hold the
    //! PHY or drop CSIB; after it, the request's rise, the hold's rise and
    //! every word the ICAPE2 port carries are recorded with their cycle.
    struct RebootObs {
        bool armed = false;
        long early_hold = 0;
        long early_csib = 0;
        bool req_seen = false;
        bool start_seen = false;    //! the reset controller left its idle phase
        bool hold_seen = false;
        bool hold_dropped = false;
        bool backed_at_req = true;
        uint64_t req_rise = 0;
        uint64_t start_at = 0;
        uint64_t hold_rise = 0;
        std::vector<std::pair<uint64_t, uint32_t>> words;
    };
    RebootObs rb;

    void reboot_observe() {
        const auto* rp = dut->rootp;
        const bool hold = dut->o_reboot_phy_hold;
        const bool csib_low = !dut->o_icap_csib;
        if (!rb.armed) {
            if (hold) ++rb.early_hold;
            if (csib_low) ++rb.early_csib;
            return;
        }
        if (!rb.req_seen && rp->milan_datapath__DOT__pp_reboot_req_w) {
            rb.req_seen = true;
            rb.req_rise = cycle_count;
            rb.backed_at_req = rp->milan_datapath__DOT__pp_nvm_backed_w;
        }
        if (!rb.start_seen && rp->milan_datapath__DOT__reboot_ctrl__DOT__state_r != 0) {
            rb.start_seen = true;
            rb.start_at = cycle_count;
        }
        if (!rb.hold_seen && hold) {
            rb.hold_seen = true;
            rb.hold_rise = cycle_count;
        }
        if (rb.hold_seen && !hold) rb.hold_dropped = true;
        if (csib_low) rb.words.emplace_back(cycle_count, dut->o_icap_i);
    }

    //! K10/K12 use real microprograms and real parent map storage. The
    //! observer runs on every accepting edge, including the program tail.
    //! No sampled RTL value supplies an expected value.
    struct PendingObs {
        bool armed = false;
        bool unsaved = false;
        bool watching = false;
        std::vector<uint8_t> before;
        unsigned changes = 0;
        bool map_held = false;
        long cycle = 0;
        long first_write = -1;
        long first_mark = -1;
        unsigned names = 0;
        unsigned maps = 0;
        unsigned marks = 0;
        unsigned wrong_group = 0;
        unsigned durable_cycles = 0;
        unsigned missing_pending = 0;
        unsigned mark_group = 0;
    };
    PendingObs pending;

    template <class T>
    static void pending_append(std::vector<uint8_t>& bytes, const T& value) {
        const auto* data = reinterpret_cast<const uint8_t*>(&value);
        bytes.insert(bytes.end(), data, data + sizeof(T));
    }

    std::vector<uint8_t> pending_live_state() {
        const auto* rp = dut->rootp;
        std::vector<uint8_t> state;
        pending_append(state, rp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__u_pp__DOT__u_aecp__DOT__u_store__DOT__name_r);
        pending_append(state, rp->milan_datapath__DOT__amap_in_store_r);
        pending_append(state, rp->milan_datapath__DOT__u_chan_maps__DOT__amap_out_owner_v_r);
        pending_append(state, rp->milan_datapath__DOT__u_chan_maps__DOT__amap_out_owner_r);
        pending_append(state, rp->milan_datapath__DOT__u_chan_maps__DOT__amap_out_cluster_r);
        pending_append(state, rp->milan_datapath__DOT__cmap_flat_w);
        return state;
    }

    void pending_pre_edge() {
        if (!pending.armed || !dut->axis_resetn) return;
        ++pending.cycle;
        if (pending.watching) pending.before = pending_live_state();
        const auto* rp = dut->rootp;
        const bool name = rp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__aecp_name_wr_w;
        const bool map = rp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__amap_edit_req_o
            && rp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__amap_edit_phase_o == 5;
        pending.names += name;
        pending.maps += map && !pending.map_held;
        pending.map_held = map;
        if (rp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__aecp_nvm_stb_w) {
            ++pending.marks;
            pending.wrong_group +=
                rp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__aecp_nvm_mark_w
                != pending.mark_group;
            if (pending.first_mark < 0) pending.first_mark = pending.cycle;
        }
    }

    void pending_post_edge() {
        if (!pending.armed || !pending.watching || !dut->axis_resetn) return;
        // The storage transition, not either pending trigger, starts the
        // unsaved interval. It includes the capture map's later write edge.
        if (pending_live_state() != pending.before) {
            ++pending.changes;
            pending.unsaved = true;
            if (pending.first_write < 0) pending.first_write = pending.cycle;
        }
        if (!pending.unsaved) return;
        const auto* rp = dut->rootp;
        const bool pend = rp->milan_datapath__DOT__pp_nvm_pend_w;
        pending.missing_pending += !pend;
        pending.durable_cycles += rp->milan_datapath__DOT__pp_nvm_backed_w
            && !rp->milan_datapath__DOT__pp_nvm_dirty_w
            && !rp->milan_datapath__DOT__pp_nvm_stale_w && !pend;
    }

    // ---- frame classification, off the captured bytes --------------------------
    enum FrClass { FR_SHORT, FR_ADP, FR_AECP, FR_ACMP, FR_MAAP, FR_AVTP_OTHER,
                   FR_MSRP, FR_MVRP, FR_ALIEN };

    FrClass classify(const TxFrame& f) {
        if (f.bytes.size() < 15) return FR_SHORT;
        const unsigned et = (static_cast<unsigned>(f.bytes[12]) << 8) | f.bytes[13];
        if (et == 0x22EA) return FR_MSRP;
        if (et == 0x88F5) return FR_MVRP;
        if (et != 0x22F0) return FR_ALIEN;
        switch (f.bytes[14]) {
            case 0xFA: return FR_ADP;
            case 0xFB: return FR_AECP;
            case 0xFC: return FR_ACMP;
            case 0xFE: return FR_MAAP;
            default:   return FR_AVTP_OTHER;
        }
    }

    // An AVTP control PDU declares its own length: control_data_length is 11 bits
    // spread over wire bytes 16[2:0] and 17, and the payload it counts starts at
    // wire byte 26 (after the 12-byte AVTP control header). So the frame is
    // 14 + 12 + cdl octets, padded up to the 60-octet Ethernet minimum. A frame
    // whose actual length disagrees with the length it declares is corrupt -
    // which is exactly what a beat spliced in from the other leg of ctl_tx_mux
    // would produce.
    bool avtp_len_consistent(const TxFrame& f, size_t* want_out) {
        if (f.bytes.size() < 18) return false;
        const size_t cdl  = ((static_cast<size_t>(f.bytes[16]) & 0x7) << 8) | f.bytes[17];
        size_t want = 14 + 12 + cdl;
        if (want < 60) want = 60;
        if (want_out) *want_out = want;
        return f.bytes.size() == want;
    }

    void ck(const char* what, uint32_t got, uint32_t exp) {
        checks++;
        bool ok = (got == exp);
        if (!ok) fails++;
        printf("  [%s] %-42s got=0x%08X exp=0x%08X\n", ok ? "PASS" : "FAIL", what, got, exp);
    }

    void ck_true(const char* what, bool cond, const char* detail) {
        checks++;
        if (!cond) fails++;
        printf("  [%s] %-42s %s\n", cond ? "PASS" : "FAIL", what, detail);
    }

    // ---- the DESCRIPTOR MEMORY the AECP store fetches from ----------------------
    // milan_datapath grew nine top-level ports for it (o_desc_mem_req_valid /
    // i_desc_mem_req_ready / o_desc_mem_req_addr / o_desc_mem_req_beats /
    // i_desc_mem_rsp_valid / o_desc_mem_rsp_ready / i_desc_mem_rsp_data /
    // i_desc_mem_rsp_last / i_desc_mem_rsp_err), because the entity model is far
    // too large to spend RAMB tiles on and lives in the integrator's main memory
    // at the compile-time PP_DESC_BASE_P.
    //
    // A HARNESS THAT LEAVES i_desc_mem_req_ready AT 0 IS NOT NEUTRAL. It is the
    // documented degrade path: KL_aecp_desc_store's watchdog abandons the burst,
    // the image never validates, every locate answers err and READ_DESCRIPTOR
    // comes back NO_SUCH_DESCRIPTOR. That is legal behaviour and section [M]
    // below drives it ON PURPOSE and says so — but it is not a test of
    // READ_DESCRIPTOR, and leaving it accidental is how "the device answers AECP"
    // would go ungraded while the suite exited 0.
    //
    // So this model serves a REAL, VALID image: one outstanding request, in-order
    // beats, `last` on the final one, `rsp_ready` tied 1 by the store.
    static constexpr uint32_t DESC_BASE = 0x20000000u;

    std::vector<uint8_t> desc_img;      // the AEMI image, byte for byte
    bool     mem_answering = true;      // section [M] turns this off
    bool     mem_busy      = false;
    uint32_t mem_cur       = 0;         // byte address of the next beat
    int      mem_left      = 0;         // beats still owed
    long     mem_reqs      = 0;         // bursts accepted, for the record

    uint64_t desc_beat(uint32_t byte_addr) {
        uint64_t v = 0;
        for (int i = 0; i < 8; i++) {          // big-endian: byte n at [63-8n-:8]
            const uint32_t off = byte_addr - DESC_BASE + static_cast<uint32_t>(i);
            const uint8_t  b   = (off < desc_img.size()) ? desc_img[off] : 0;
            v = (v << 8) | b;
        }
        return v;
    }

    // driven BEFORE eval, off state settled at the previous edge
    void mem_drive() {
        dut->i_desc_mem_req_ready = (mem_answering && !mem_busy) ? 1 : 0;
        dut->i_desc_mem_rsp_valid = mem_busy ? 1 : 0;
        dut->i_desc_mem_rsp_data  = mem_busy ? desc_beat(mem_cur) : 0;
        dut->i_desc_mem_rsp_last  = (mem_busy && mem_left == 1) ? 1 : 0;
        dut->i_desc_mem_rsp_err   = 0;
    }

    // sampled AFTER eval with clk still low: this is what the coming edge commits
    void mem_edge() {
        if (!mem_busy) {
            if (dut->o_desc_mem_req_valid && dut->i_desc_mem_req_ready) {
                mem_cur  = dut->o_desc_mem_req_addr;
                mem_left = static_cast<int>(dut->o_desc_mem_req_beats);
                mem_busy = (mem_left > 0);
                mem_reqs++;
            }
        } else if (dut->o_desc_mem_rsp_ready) {
            mem_cur += 8;
            if (--mem_left <= 0) mem_busy = false;
        }
    }

    // ---- the AECP RESPONSE BUFFER's memory (a SECOND, read+write master) -------
    // milan_datapath grew sixteen more top-level ports (o_resp_mem_req_* /
    // i_resp_mem_rsp_* / o_resp_mem_wr_* / i_resp_mem_wr_done / _wr_err) because
    // the response an AECP command builds is up to 592 bytes and, held as fabric
    // flops, it was 5,079 of them - the state the placer could not pack on a die
    // whose block RAM was already 100% used.
    //
    // THE SAME "NOT NEUTRAL" RULE AS THE DESCRIPTOR FACE, and here it bites
    // harder: leaving i_resp_mem_req_ready / i_resp_mem_wr_ready at 0 makes the
    // buffer's watchdog void EVERY response and KL_aecp_engine answer
    // ENTITY_MISBEHAVING to every command - a legal degrade that section [N]
    // drives on purpose, and a silent gutting of section [L] if left accidental.
    //
    // This model is the bridge contract, enforced rather than assumed:
    //   * ONE outstanding read burst, beats IN ORDER, `last` on the final one;
    //   * rsp_ready is REAL BACKPRESSURE - the beat is HELD until it is taken;
    //   * ONE outstanding single-beat write; byte `addr + n` is wr_data
    //     [63-8n -: 8] and A ZERO-STROBE BYTE IS NOT MODIFIED (the model leaves
    //     those bytes alone, so a bridge that clobbered them would be visible);
    //   * wr_done is a ONE-CYCLE pulse issued STRICTLY AFTER the wr_ready that
    //     accepted the write - the acknowledged bridge, which is what
    //     sw/litex/milan_soc.py builds.
    static constexpr uint32_t RESP_BASE  = 0x20100000u;   // PP_RESP_BASE_P default
    static constexpr uint32_t RESP_BYTES = 592u;          // 16 + PP_DESC_LINE_BYTES_P

    uint8_t  rmem[RESP_BYTES] = {};
    bool     rmem_answering = true;     // section [N] turns this off
    bool     rm_busy   = false;         // read burst in flight
    uint32_t rm_cur    = 0;
    int      rm_left   = 0;
    bool     rm_wpend  = false;         // write accepted, commits this cycle
    uint32_t rm_waddr  = 0;
    uint64_t rm_wdata  = 0;
    uint32_t rm_wstrb  = 0;
    long     rm_reqs   = 0;             // read bursts accepted
    long     rm_writes = 0;             // lane writes committed

    uint64_t rmem_beat(uint32_t byte_addr) {
        uint64_t v = 0;
        for (int i = 0; i < 8; i++) {          // big-endian: byte n at [63-8n-:8]
            const uint32_t off = byte_addr - RESP_BASE + static_cast<uint32_t>(i);
            const uint8_t  b   = (off < RESP_BYTES) ? rmem[off] : 0;
            v = (v << 8) | b;
        }
        return v;
    }

    void rmem_drive() {
        dut->i_resp_mem_req_ready = (rmem_answering && !rm_busy) ? 1 : 0;
        dut->i_resp_mem_rsp_valid = rm_busy ? 1 : 0;
        dut->i_resp_mem_rsp_data  = rm_busy ? rmem_beat(rm_cur) : 0;
        dut->i_resp_mem_rsp_last  = (rm_busy && rm_left == 1) ? 1 : 0;
        dut->i_resp_mem_rsp_err   = 0;
        // a write is accepted on one edge and COMMITTED on the next: wr_done can
        // never coincide with the wr_ready that took it, which is the only shape
        // KL_aecp_resp_buf's R_FLUSH arm accepts (it sets wbusy_r on the ready and
        // only THEN looks for the done)
        dut->i_resp_mem_wr_ready  = (rmem_answering && !rm_wpend) ? 1 : 0;
        dut->i_resp_mem_wr_done   = rm_wpend ? 1 : 0;
        dut->i_resp_mem_wr_err    = 0;
    }

    void rmem_edge() {
        if (!rm_busy) {
            if (dut->o_resp_mem_req_valid && dut->i_resp_mem_req_ready) {
                rm_cur  = dut->o_resp_mem_req_addr;
                rm_left = static_cast<int>(dut->o_resp_mem_req_beats);
                rm_busy = (rm_left > 0);
                rm_reqs++;
            }
        } else if (dut->o_resp_mem_rsp_ready) {   // REAL backpressure: only then
            rm_cur += 8;
            if (--rm_left <= 0) rm_busy = false;
        }
        if (rm_wpend) {
            for (int i = 0; i < 8; i++) {
                if ((rm_wstrb >> i) & 1) {       // a 0 strobe leaves the byte alone
                    const uint32_t k = rm_waddr - RESP_BASE + static_cast<uint32_t>(i);
                    if (k < RESP_BYTES) rmem[k] = static_cast<uint8_t>(rm_wdata >> (56 - 8 * i));
                }
            }
            rm_writes++;
            rm_wpend = false;
        } else if (dut->o_resp_mem_wr_valid && dut->i_resp_mem_wr_ready) {
            rm_waddr = dut->o_resp_mem_wr_addr;
            rm_wdata = dut->o_resp_mem_wr_data;
            rm_wstrb = dut->o_resp_mem_wr_strb;
            rm_wpend = true;
        }
    }

    // ---- clocking (single domain, as milan_dp drives it) ----
    void lo() { dut->axis_clk = 0; dut->gtx_clk = 0; dut->clk_audio_i = 0; dut->clk_tdm_i = 0; mem_drive(); rmem_drive(); dut->eval(); observe(); mem_edge(); rmem_edge(); }
    void hi() { ++cycle_count; pending_pre_edge(); dut->axis_clk = 1; dut->gtx_clk = 1; dut->clk_audio_i = 1; dut->clk_tdm_i = 1; dut->eval(); pending_post_edge(); }
    void step() { lo(); hi(); }

    // ---- AXI4-Lite BFM (identical protocol/timing to the milan_dp harness) ----
    //! Cycles the BFM waits for one handshake before giving up. A bounded wait, so
    //! a channel that never asserts ready fails the check that reads the result
    //! rather than hanging the suite.
    static constexpr int kAxiHandshakeGuard = 2048;

    void axi_write(uint16_t a, uint32_t d) {
        dut->s_axi_awaddr = a; dut->s_axi_awvalid = 1;
        dut->s_axi_wdata = d;  dut->s_axi_wstrb = 0xF; dut->s_axi_wvalid = 1;
        dut->s_axi_bready = 1;
        for (int g = 0; g < kAxiHandshakeGuard; g++) {
            lo();
            bool acc = dut->s_axi_awready && dut->s_axi_wready;   // settled, pre-edge
            hi();
            if (acc) break;
        }
        dut->s_axi_awvalid = 0; dut->s_axi_wvalid = 0;
        for (int g = 0; g < kAxiHandshakeGuard; g++) {
            lo();
            bool bv = dut->s_axi_bvalid;
            hi();
            if (bv) break;
        }
        dut->s_axi_bready = 0;
    }

    uint32_t axi_read(uint16_t a) {
        dut->s_axi_araddr = a; dut->s_axi_arvalid = 1; dut->s_axi_rready = 1;
        for (int g = 0; g < kAxiHandshakeGuard; g++) {
            lo();
            bool acc = dut->s_axi_arready;
            hi();
            if (acc) break;
        }
        dut->s_axi_arvalid = 0;
        uint32_t d = 0;
        for (int g = 0; g < kAxiHandshakeGuard; g++) {
            lo();
            bool rv = dut->s_axi_rvalid;
            if (rv) d = dut->s_axi_rdata;
            hi();
            if (rv) break;
        }
        dut->s_axi_rready = 0;
        return d;
    }

    // The CSR window, as byte offsets. A block of `constexpr` values rather than
    // an `enum class` (Enum.5): every one of these is handed straight to
    // axi_read()/axi_write() as the plain address it is, and an enum class would
    // need a cast at each of those call sites - the construct ES.49 exists to
    // remove. `uint16_t` is the BFM's own address width, so there is no narrowing
    // left to hide either.
    static constexpr uint16_t A_ID          = 0x000;
    static constexpr uint16_t A_VERSION     = 0x004;
    static constexpr uint16_t A_MAC_ALO     = 0x108;
    static constexpr uint16_t A_MAC_AHI     = 0x10C;
    static constexpr uint16_t A_ADP_CTRL    = 0x600;
    static constexpr uint16_t A_ADP_EIDLO   = 0x604;
    static constexpr uint16_t A_ADP_EIDHI   = 0x608;
    static constexpr uint16_t A_ADP_MDLLO   = 0x60C;
    static constexpr uint16_t A_ADP_MDLHI   = 0x610;
    // 0x614 (ADP_CAPS) is deliberately absent: nothing in this harness reads
    // or writes it, because nothing in the design does (#398, #465).
    static constexpr uint16_t A_ADP_TALK    = 0x618;
    static constexpr uint16_t A_ADP_LIST    = 0x61C;
    static constexpr uint16_t A_ADP_GMLO    = 0x624;
    static constexpr uint16_t A_ADP_GMHI    = 0x628;
    static constexpr uint16_t A_ADP_GDOM    = 0x62C;
    static constexpr uint16_t A_LWSRP_STATUS = 0x694;
    static constexpr uint16_t A_ACMPL_STATE = 0x6A4;
    static constexpr uint16_t A_ACMPL_TUID  = 0x6B4;
    static constexpr uint16_t A_MAAP_CTRL   = 0x6CC;
    static constexpr uint16_t A_MAAP_STAT0  = 0x6D0;
    static constexpr uint16_t A_MAAP_STAT1  = 0x6D4;
    static constexpr uint16_t A_TXARB_DIAG  = 0x784;
    static constexpr uint16_t A_PP_CTRL     = 0x920;
    static constexpr uint16_t A_PP_STAT     = 0x924;
    static constexpr uint16_t A_PP_SPADDR   = 0x928;
    static constexpr uint16_t A_PP_SPDATA   = 0x92C;
    static constexpr uint16_t A_PP_DIAG     = 0x930;
    static constexpr uint16_t A_PP_NVM_SEL  = 0x934;
    static constexpr uint16_t A_PP_NVM_DATA = 0x938;
    static constexpr uint16_t A_PP_NVM_STAT = 0x93C;

    // The entity_id this harness provisions. NOT zero on purpose: the processor's
    // talker matches a PROBE_TX on target_eid == own entity_id, and against a zero
    // entity_id a frame whose bytes never arrived would match just as well.
    static constexpr uint64_t TEST_EID   = 0x001BC50CAC000001ull;
    static constexpr uint64_t TEST_MODEL = 0x001BC5441BC55569ull;

    // The station MAC this harness programs, in the CSR's platform LSB-first
    // packing (ALO[7:0] = the FIRST wire byte). KL_pp_shadow takes the byte
    // REVERSED numeric EUI-48, so the ADPDU's source address must come out
    // 02:00:00:00:00:01 on the wire — the swapped form is 01:.. = a multicast
    // source address, which every bridge drops.
    static constexpr uint32_t STA_MAC_LO = 0x00000002u;   // wire bytes 0..3 = 02 00 00 00
    static constexpr uint32_t STA_MAC_HI = 0x00000100u;   // wire bytes 4..5 = 00 01
    static constexpr uint8_t  STA_MAC[6] = {
        0x02, 0x00, 0x00, 0x00, 0x00, 0x01};

    // KL_maap's pool: 91:E0:F0:00 + a 16-bit offset (KL_maap.sv POOL_BASE_HI_C).
    static constexpr uint64_t MAAP_POOL_BASE = 0x91E0F0000000ull;

    // side-port windows implemented by protocol_processor_top (tb/pp_top README)
    static constexpr uint32_t SP_SNAPSHOT = 0x20000;   // word 0 = magic "KLPP"

    //! Cycles both resets are held asserted, and cycles the design is clocked
    //! afterwards before the first CSR access.
    static constexpr int kResetHoldCycles   = 8;
    static constexpr int kResetSettleCycles = 16;

    void do_reset() {
        dut->axis_resetn = 0; dut->gtx_resetn = 0;
        dut->s_axi_awvalid = dut->s_axi_wvalid = dut->s_axi_arvalid = 0;
        dut->s_axi_bready = dut->s_axi_rready = 0;
        dut->s_axis_mac_rx_tvalid = 0;
        dut->m_axis_mac_tx_tready = 1;
        dut->i_mac_speed = 2; dut->i_link_up = 1; dut->i_full_duplex = 1; dut->i_mac_events = 0;
        mac_reset();
        for (int i = 0; i < kResetHoldCycles; i++) step();
        dut->axis_resetn = 1; dut->gtx_resetn = 1;
        for (int i = 0; i < kResetSettleCycles; i++) step();
    }

    void grade_rx_destinations(const char* posture) {
        const uint32_t low = axi_read(0x108), high = axi_read(0x10c);
        const uint8_t station[6] = {static_cast<uint8_t>(low),
            static_cast<uint8_t>(low >> 8), static_cast<uint8_t>(low >> 16),
            static_cast<uint8_t>(low >> 24), static_cast<uint8_t>(high),
            static_cast<uint8_t>(high >> 8)};
        for (int kind = 0; kind < 4; ++kind) {
            std::vector<uint8_t> frame(60, 0);
            for (int n = 0; n < 6; ++n) frame[n] = station[n];
            if (kind == 1) frame[5] ^= 0x40;       // foreign unicast
            if (kind == 2) for (int n = 0; n < 6; ++n) frame[n] = 0xff;
            if (kind == 3) { frame[0] = 0x91; frame[5] ^= 0x20; }
            frame[6] = 2; frame[11] = 0x79;
            frame[12] = 0x88; frame[13] = 0xb5;    // experimental EtherType
            for (int n = 14; n < 60; ++n) frame[n] = static_cast<uint8_t>(n + kind);
            const size_t before = rx_fabric_frames.size();
            inject_rx(frame.data(), frame.size(), 200);
            char label[120];
            snprintf(label, sizeof label, "#403 %s destination %d post-filter frame", posture, kind);
            ck(label, static_cast<uint32_t>(rx_fabric_frames.size() - before), 1);
            if (rx_fabric_frames.size() > before)
                ck(label, rx_fabric_frames[before] == frame, 1);
        }
    }

    void grade_declaration_reset_and_rx() {
        ck("#403 AAF reset readback is neutral", axi_read(0x654), 0);
        ck("#403 MAAP reset readback is neutral", axi_read(0x6cc), 0);
        ck("#403 reset TCAM bypass is explicit", axi_read(0x700), 1);
        grade_rx_destinations("reset");
        axi_write(0x100, axi_read(0x100) | 8);
        axi_write(0x700, 1);
        grade_rx_destinations("boot");
    }

    void grade_generated_domain_binding() {
        // run-base uses VID 2; run-vid73 uses the builder's emitter with
        // fixtures/vid73.yaml. Both run from the default target.
#ifndef DECLARATION_VID
#define DECLARATION_VID 2
#endif
        const uint32_t link = axi_read(0x71c);
        axi_write(0x71c, link | 4);
        dut->i_link_up = 0; run_idle(100);
        dut->i_link_up = 1; run_idle(200);
        ck("#400 generated parent/wrapper/top/child startup VID",
           axi_read(0x788), 0x00030000u | DECLARATION_VID);
        // Separate diagnostic overrides must not replace the engine default.
        axi_write(0x684, 19);
        axi_write(0x654, 23u << 16);
        ck("#400 diagnostic writes preserve Domain default",
           axi_read(0x788), 0x00030000u | DECLARATION_VID);
        uint8_t dm[60] = {};
        const std::array<uint8_t, 6> da{1, 0x80, 0xc2, 0, 0, 0x0e};
        memcpy(dm, da.data(), da.size()); dm[6] = 2; dm[11] = 0x76;
        dm[12] = 0x22; dm[13] = 0xea;
        dm[15] = 4; dm[16] = 4; dm[18] = 9; dm[20] = 1;
        dm[21] = 6; dm[22] = 3; dm[24] = 5; dm[25] = 36;
        inject_rx(dm, sizeof dm, 2000);
        ck("#400 network Domain adoption stays live", axi_read(0x788), 0x01030005);
        ck("#400 adoption leaves diagnostic LWSRP VID", axi_read(0x684), 19);
        ck("#400 adoption leaves diagnostic AAF VID", axi_read(0x654), 23u << 16);
        dut->i_link_up = 0; run_idle(100);
        dut->i_link_up = 1; run_idle(200);
        ck("#400 link cycle restores generated default", axi_read(0x788),
           0x00030000u | DECLARATION_VID);
        axi_write(0x71c, link);
    }

    // ---- inject one little-lane frame on the MAC RX port ----
    void inject_rx(const uint8_t* f, size_t len, int tail_cycles) {
        // Begin observation before any command byte enters the DUT. Boot
        // and control-face preloads establish the baseline outside #502.
        if (pending.armed) pending.watching = true;
        size_t beats = (len + 7) / 8;
        std::vector<uint64_t> bw(beats, 0);
        std::vector<uint8_t>  bk(beats, 0);
        for (size_t i = 0; i < len; i++) {
            bw[i / 8] |= static_cast<uint64_t>(f[i]) << (8 * (i % 8));
            bk[i / 8] |= static_cast<uint8_t>(1u << (i % 8));
        }
        size_t idx = 0;
        dut->m_axis_mac_tx_tready = 1;
        for (int c = 0; c < static_cast<int>(beats) + tail_cycles; c++) {
            if (idx < beats) {
                dut->s_axis_mac_rx_tdata  = bw[idx];
                dut->s_axis_mac_rx_tkeep  = bk[idx];
                dut->s_axis_mac_rx_tvalid = 1;
                dut->s_axis_mac_rx_tlast  = (idx == beats - 1);
            } else {
                dut->s_axis_mac_rx_tvalid = 0; dut->s_axis_mac_rx_tlast = 0;
            }
            lo();
            bool in_acc = dut->s_axis_mac_rx_tvalid && dut->s_axis_mac_rx_tready;
            hi();
            if (in_acc) idx++;
        }
        dut->s_axis_mac_rx_tvalid = 0;
    }

    // run free cycles with the MAC TX sink always ready
    void run_idle(int cycles) {
        dut->m_axis_mac_tx_tready = 1;
        for (int c = 0; c < cycles; c++) { lo(); hi(); }
    }

    // ---- posted side-port access over the CSR bridge ----
    //! Polls of PP_STAT[0] a posted side-port read is given before it is reported
    //! as a timeout (`*ok = false`) rather than waited on for ever.
    static constexpr int kSpBusyPollGuard = 4096;

    uint32_t sp_read(uint32_t word_addr, bool* ok) {
        axi_write(A_PP_SPADDR, word_addr);            // arm: posts the read
        for (int g = 0; g < kSpBusyPollGuard; g++) {
            if ((axi_read(A_PP_STAT) & 1u) == 0) {    // STAT[0] = sp_busy
                if (ok) *ok = true;
                return axi_read(A_PP_SPDATA);
            }
            step();
        }
        if (ok) *ok = false;
        return 0;
    }

    // ---- frame builders (wire order, byte 0 = first DA octet) ----
    static constexpr uint8_t OUR_MAC[6] = {
        0x00, 0x1B, 0xC5, 0x0C, 0xAC, 0x00};

    //! An ADPDU on the wire: 14 B Ethernet + a 68 B ADPDU. The length rule this
    //! repo enforces, and the one number the discover builder, the expected-frame
    //! model and the byte-exact compare below must all agree on.
    static constexpr uint32_t kAdpduWireBytes = 82;

    // ADP ENTITY_DISCOVER: DA 91:E0:F0:01:00:00, EtherType 0x22F0, subtype 0xFA,
    // msg_type 2. 82 bytes on the wire (the ADPDU rule this repo enforces) = 14 B
    // Ethernet + a 68 B ADPDU, i.e. control_data_length 56.
    //
    // CORRECTED 2026-08-12. This builder used to put the message_type in wire byte
    // 16 and leave byte 15 at 0. Byte 15 is sv/version/MESSAGE_TYPE and byte 16 is
    // valid_time + control_data_length[10:8], so the frame declared msg_type 0
    // (ENTITY_AVAILABLE) with control_data_length 512 against a 68 B payload — the
    // processor's V1 length rule threw it away, every time. Nothing caught it
    // because rx_frames_o counts frames the WRAPPER handed to the processor, not
    // frames the processor accepted: the count moved and the check read green
    // while the engine behind it never saw a valid ADPDU. The class-D
    // available_index check below is what finally made it visible — a level that
    // only moves when the ADP engine actually TRANSMITS cannot be satisfied by a
    // frame the ADP engine never accepted.
    size_t build_adp_discover(uint8_t* f) {
        memset(f, 0, kAdpduWireBytes);
        const uint8_t da[6] = {
            0x91, 0xE0, 0xF0, 0x01, 0x00, 0x00};
        const uint8_t sa[6] = {
            0x02, 0x11, 0x22, 0x33, 0x44, 0x55};
        memcpy(f, da, 6); memcpy(f + 6, sa, 6);
        f[12] = 0x22; f[13] = 0xF0;          // EtherType
        f[14] = 0xFA;                        // subtype ADP
        f[15] = 0x02;                        // sv=0, version=0, msg_type=ENTITY_DISCOVER
        f[16] = 0x00; f[17] = 56;            // valid_time 0, control_data_length 56
        // target entity_id at @4 (wire bytes 18..25) stays 0 = discover everybody
        return kAdpduWireBytes;
    }

    void put64be(uint8_t* p, uint64_t v) {
        for (int i = 0; i < 8; i++) p[i] = static_cast<uint8_t>(v >> (8 * (7 - i)));
    }
    void put32be(uint8_t* p, uint32_t v) {
        for (int i = 0; i < 4; i++) p[i] = static_cast<uint8_t>(v >> (8 * (3 - i)));
    }
    void put16be(uint8_t* p, uint16_t v) {
        p[0] = static_cast<uint8_t>(v >> 8);
        p[1] = static_cast<uint8_t>(v);
    }

    uint64_t get_be(const std::vector<uint8_t>& b, size_t off, size_t n) {
        uint64_t v = 0;
        for (size_t i = 0; i < n; i++) v = (v << 8) | b[off + i];
        return v;
    }

    // Milan PROBE_TX = IEEE 1722.1 CONNECT_TX_COMMAND (ACMP message_type 0),
    // aimed at OUR OWN talker source `uid`. 70 bytes on the wire: 14 B Ethernet +
    // a 56 B ACMPDU (control_data_length 44) — the length rule this repo pins
    // after the 68-byte listener-deafness finding.
    //
    // Two offsets are load-bearing and easy to get wrong:
    //   * @20 talker_entity_id (wire 34..41) is what the TALKER discriminates on.
    //     protocol_processor_top's ACMP steer PREFETCHES those eight bytes out of
    //     the RX slot and REWRITES txn.target_eid with them, precisely because the
    //     validator's generic extraction puts the ACMPDU's @4 stream_id there.
    //     Setting only @4 leaves the talker deaf with no counter moving anywhere.
    //   * @36 talker_unique_id (wire 50..51) selects the source; the validator
    //     takes @36 for message types 0..5 and @38 for the listener's 6..11.
    size_t build_probe_tx(uint8_t* f, uint64_t eid, uint16_t uid) {
        memset(f, 0, 70);
        const uint8_t da[6] = {
            0x91, 0xE0, 0xF0, 0x01, 0x00, 0x00};
        const uint8_t sa[6] = {
            0x02, 0x11, 0x22, 0x33, 0x44, 0x55};
        memcpy(f, da, 6); memcpy(f + 6, sa, 6);
        f[12] = 0x22; f[13] = 0xF0;      // EtherType 1722
        f[14] = 0xFC;                    // subtype ACMP
        f[15] = 0x00;                    // sv=0, version=0, message_type=0
        f[16] = 0x00; f[17] = 44;        // status 0, control_data_length 44
        put64be(f + 18, eid);                        // @4  stream_id
        put64be(f + 26, 0xC0FFEE00DEADBEEFull);      // @12 controller_entity_id
        put64be(f + 34, eid);                        // @20 talker_entity_id
        put64be(f + 42, 0x2222222222222222ull);      // @28 listener_entity_id
        f[50] = static_cast<uint8_t>(uid >> 8);              // @36 talker_unique_id
        f[51] = static_cast<uint8_t>(uid);
        f[52] = 0x00; f[53] = 0x00;                          // @38 listener_unique_id
        f[62] = 0x00; f[63] = 0x01;                          // @48 sequence_id
        return 70;
    }

    // Milan GET_TX_STATE (ACMP message_type 4) to OUR talker source `uid`: the
    // PROBE_TX frame above with the same two load-bearing offsets, the
    // listener fields zero and a caller's sequence_id.
    size_t build_get_tx_state(uint8_t* f, uint16_t uid, uint16_t seq) {
        const size_t n = build_probe_tx(f, TEST_EID, uid);
        f[15] = 0x04;                                // message_type GET_TX_STATE
        put64be(f + 42, 0);                          // @28 listener_entity_id
        put16be(f + 62, seq);                        // @48 sequence_id
        return n;
    }

    // One MSRP Listener attribute (IEEE 802.1Q 10.8.1.2 MRPDU, 35.2.2): a
    // bridge port declaring `decl` (35.2.2.7.4 FourPackedEvents: 1 Asking
    // Failed, 2 Ready, 3 Ready Failed) for `sid` with the three-packed
    // attribute event `ev` (35.2.2.7.2: 1 JoinIn, 5 Lv). One vector of one
    // value, padded to the 60-octet minimum; the two EndMarks frame the PDU.
    size_t build_msrp_listener(uint8_t* f, uint64_t sid, int ev, int decl) {
        memset(f, 0, 60);
        const uint8_t da[6] = {
            0x01, 0x80, 0xC2, 0x00, 0x00, 0x0E};  // the Nearest Bridge group
        const uint8_t sa[6] = {
            0x02, 0x0B, 0x21, 0x00, 0x00, 0x0E};  // the bridge port
        memcpy(f, da, 6); memcpy(f + 6, sa, 6);
        f[12] = 0x22; f[13] = 0xEA;                  // EtherType MSRP
        f[14] = 0x00;                                // ProtocolVersion
        f[15] = 3;                                   // AttributeType Listener
        f[16] = 8;                                   // AttributeLength
        put16be(f + 17, 14);                         // AttributeListLength: 12 + EndMark
        put16be(f + 19, 1);                          // LeaveAllEvent 0, NumberOfValues 1
        put64be(f + 21, sid);                        // FirstValue: the StreamID
        f[29] = static_cast<uint8_t>(ev * 36);       // ThreePackedEvents {ev, 0, 0}
        f[30] = static_cast<uint8_t>(decl << 6);     // FourPackedEvents {decl, 0, 0, 0}
        return 60;                                   // @31, @33: the two EndMarks
    }

    // One MSRP Talker attribute for `sid`: Talker Advertise (AttributeType 1,
    // FirstValue 25 octets, IEEE 802.1Q 35.2.2.8.1) or Talker Failed
    // (AttributeType 2, 34 octets = the same 25 + FailureInformation's
    // BridgeID 8 + FailureCode 1, 35.2.2.8.6), with the three-packed
    // attribute event `ev` (1 JoinIn, 5 Lv). The FirstValue's
    // DataFrameParameters MUST carry the destination address and VLAN the
    // sink was bound with: the processor's registrar matches the exact
    // {stream_id, DA, VID} triple (KL_srp_listener_fsm reg_rx_hit_w), so a
    // frame that got any one of the three wrong would register nothing and
    // the group below would read its zeros as a passing "not registered".
    // There are no FourPackedEvents on a Talker attribute - that field is
    // the Listener's alone - so the vector is FirstValue + ThreePacked, and
    // AttributeListLength counts the 2-octet VectorHeader, the FirstValue,
    // the ThreePackedEvents octet and the two EndMark octets.
    size_t build_msrp_talker(uint8_t* f, uint64_t sid, int ev, bool failed) {
        memset(f, 0, 60);
        const uint8_t da[6] = {
            0x01, 0x80, 0xC2, 0x00, 0x00, 0x0E};  // the Nearest Bridge group
        const uint8_t sa[6] = {
            0x02, 0x0B, 0x21, 0x00, 0x00, 0x0E};  // the bridge port
        memcpy(f, da, 6); memcpy(f + 6, sa, 6);
        f[12] = 0x22; f[13] = 0xEA;                  // EtherType MSRP
        f[14] = 0x00;                                // ProtocolVersion
        f[15] = static_cast<uint8_t>(failed ? 2 : 1);   // AttributeType
        f[16] = static_cast<uint8_t>(failed ? 34 : 25); // AttributeLength
        put16be(f + 17, static_cast<uint16_t>(failed ? 39 : 30));
        put16be(f + 19, 1);                          // LeaveAll 0, NumberOfValues 1
        put64be(f + 21, sid);                        // FirstValue @0  StreamID
        memcpy(f + 29, U_DMAC, 6);                   //            @8  Destination_Address
        put16be(f + 35, U_VID);                      //            @14 VLAN_Identifier
        put16be(f + 37, 128);                        //            @16 MaxFrameSize
        put16be(f + 39, 1);                          //            @18 MaxIntervalFrames
        f[41] = 0x60;                                //            @20 PriorityAndRank (3)
        put16be(f + 42, 0); put16be(f + 44, 5000);   //            @21 AccumulatedLatency
        if (failed) {
            put64be(f + 46, 0x0000020B21000000ull);  //            @25 BridgeID
            f[54] = 1;                               //            @33 FailureCode
            f[55] = static_cast<uint8_t>(ev * 36);   // ThreePackedEvents {ev, 0, 0}
        } else {
            f[46] = static_cast<uint8_t>(ev * 36);   // ThreePackedEvents {ev, 0, 0}
        }
        return 60;                                   // the zero pad carries both EndMarks
    }

    // ---- the AEM descriptor image (hdl/aecp/desc/gen_desc_image.py layout) -----
    // Built here rather than shelled out to the generator so the harness OWNS the
    // bytes it will compare the wire against: an image produced by the same tool
    // the DUT trusts, compared against itself, proves only that the tool is
    // self-consistent. Everything is big-endian, the 1722.1 wire order.
    //
    //   header @0x00   32 B, four 64-bit beats; the eight u32 words must sum to
    //                  0xFFFFFFFF or KL_aecp_desc_store refuses the whole image
    //   index  @0x20   6 x 16 B, sorted by (config, type)
    //   descs  @0x80   ENTITY[0] 40 B, then CONFIGURATION[0..1] 24 B each, the
    //                  STREAM_INPUT, STREAM_PORT_INPUT and STREAM_OUTPUT, and
    //                  AUDIO_UNIT[0] last
    //
    // CONFIGURATION carries TWO descriptors on purpose: index 1 can only be
    // answered correctly if the store applies elem_off + index*elem_stride, so a
    // store that ignored the index would return CONFIGURATION[0]'s bytes and fail
    // the byte-exact compare.
    static constexpr uint16_t DTY_ENTITY_C = 0x0000;
    static constexpr uint16_t DTY_CONFIG_C = 0x0001;
    //! AUDIO_UNIT (0x0002): only index 0 is in this image, so index 7 is the
    //! INDEX miss [L3] asks for: the index map carries the type and the
    //! index is beyond its count
    static constexpr uint16_t DTY_IDX_MISS_C = 0x0002;
    //! STREAM_PORT_OUTPUT (Table 7-1 0x000F): this image carries none, so it
    //! is the TYPE miss [L3t] asks for: no index-map entry matches at all
    static constexpr uint16_t DTY_ABSENT_C = 0x000F;
    //! AUDIO_UNIT[0], the target group [R] sets and reads the sampling rate
    //! of. IEEE 1722.1-2021 Table 7-5 body with the rate list the shipping
    //! image of the shape this suite elaborates carries:
    //! endstation_arty_current.yaml's audio_unit_rates_hz [48000, 96000,
    //! 192000] and sampling_rate_hz 48000, which the builder writes through
    //! avdecc/aem_descriptors.py d_audio_unit (sampling_rates_offset 144)
    static constexpr uint16_t DTY_AU_C     = 0x0002;
    static constexpr uint32_t AU_RATES_C[3] = {
        48000u, 96000u, 192000u};
    static constexpr uint32_t AU_CUR_RATE_C = 48000u;
    //! STREAM_PORT_INPUT (Table 7-1 0x000E), ONE of them - the 1x1 shape's
    //! listener port, and the object GET_AUDIO_MAP's locate must find: the image
    //! is the EXISTENCE authority (index 1 answers NO_SUCH_DESCRIPTOR because
    //! it is absent HERE, whatever the fabric's port constants say)
    static constexpr uint16_t DTY_SPI_C    = 0x000E;
    //! STREAM_INPUT (0x0005), ONE of them - the counters strictness round made
    //! the image the EXISTENCE authority for GET_COUNTERS too, so the object
    //! whose 0xFFF mask the L5 series grades must exist here and index 9 must
    //! not
    static constexpr uint16_t DTY_STRIN_C  = 0x0005;
    //! STREAM_OUTPUT (0x0006), ONE of them - the 1x1 shape's talker source.
    //! GET_STREAM_INFO takes the image as its EXISTENCE authority and gathers
    //! every field from this repository's faces, so group [T] can read Stream
    //! Output 0 only if the image carries it
    static constexpr uint16_t DTY_STROUT_C = 0x0006;
    static constexpr size_t   ENT_LEN_C    = 40;
    static constexpr size_t   CFG_LEN_C    = 24;
    static constexpr size_t   SPI_LEN_C    = 20;                 // Table 7-23
    static constexpr size_t   STRIN_LEN_C  = 24;                 // existence is enough
    static constexpr size_t   STROUT_LEN_C = 24;                 // existence is enough
    static constexpr size_t   AU_LEN_C     = 144 + 4 * 3;        // Table 7-5, 3 rates
    static constexpr uint32_t ENT_OFF_C    = 0x80;               // 6 index entries now
    static constexpr uint32_t CFG_OFF_C    = ENT_OFF_C + 40;     // 0xA8
    static constexpr uint32_t STRIN_OFF_C  = CFG_OFF_C + 2 * 24; // 0xD8
    static constexpr uint32_t SPI_OFF_C    = STRIN_OFF_C + 24;   // 0xF0
    static constexpr uint32_t STROUT_OFF_C = SPI_OFF_C + 24;     // 0x108
    static constexpr uint32_t AU_OFF_C     = STROUT_OFF_C + 24;  // 0x120
    static constexpr uint32_t IMG_END_C    = AU_OFF_C + 160;     // 0x1C0 (8-aligned)

    void put32be_v(std::vector<uint8_t>& v, size_t off, uint32_t x) {
        for (int i = 0; i < 4; i++) v[off + i] = static_cast<uint8_t>(x >> (8 * (3 - i)));
    }
    void put16be_v(std::vector<uint8_t>& v, size_t off, uint16_t x) {
        v[off] = static_cast<uint8_t>(x >> 8); v[off + 1] = static_cast<uint8_t>(x);
    }

    // the descriptor bytes this harness expects back on the wire
    std::vector<uint8_t> desc_bytes(uint16_t type, uint16_t index) {
        const size_t n = (type == DTY_ENTITY_C) ? ENT_LEN_C
                       : (type == DTY_SPI_C)    ? SPI_LEN_C
                       : (type == DTY_STRIN_C)  ? STRIN_LEN_C
                       : (type == DTY_STROUT_C) ? STROUT_LEN_C
                       : (type == DTY_AU_C)     ? AU_LEN_C : CFG_LEN_C;
        std::vector<uint8_t> d(n, 0);
        put16be_v(d, 0, type);
        put16be_v(d, 2, index);
        if (type == DTY_AU_C) {
            put32be_v(d, 136, AU_CUR_RATE_C);        // current_sampling_rate
            put16be_v(d, 140, 144);                  // sampling_rates_offset
            put16be_v(d, 142, 3);                    // sampling_rates_count
            for (size_t k = 0; k < 3; k++)
                put32be_v(d, 144 + 4 * k, AU_RATES_C[k]);
            return d;
        }
        if (type == DTY_SPI_C) {
            // a REAL Table 7-23 body, CONSISTENT with the elaborated shape: this
            // suite includes endstation_arty_current's generated header, whose
            // STREAM_INPUT[0] format carries channels_per_frame = 2, so the
            // fabric's audio-map geometry is 2 clusters at base 0 (one page).
            // number_of_maps 0 is the 7.2.13 dynamic-mapping declaration this
            // whole face serves.
            put16be_v(d, 12, 2);                     // number_of_clusters
            put16be_v(d, 14, 0);                     // base_cluster
            put16be_v(d, 16, 0);                     // number_of_maps: dynamic
            return d;
        }
        const uint8_t seed = static_cast<uint8_t>(0xA0 + 0x10 * type + 0x08 * index);
        for (size_t i = 4; i < n; i++) d[i] = static_cast<uint8_t>(seed + i);
        return d;
    }

    void build_desc_image() {
        desc_img.assign(IMG_END_C, 0);
        // --- index map @0x20 ---------------------------------------------------
        // {cfg, type, count, elem_len, elem_off, name_base, elem_stride}
        put16be_v(desc_img, 0x20 + 0x0, 0);              // configuration_index
        put16be_v(desc_img, 0x20 + 0x2, DTY_ENTITY_C);
        put16be_v(desc_img, 0x20 + 0x4, 1);              // count
        put16be_v(desc_img, 0x20 + 0x6, static_cast<uint16_t>(ENT_LEN_C));
        put32be_v(desc_img, 0x20 + 0x8, ENT_OFF_C);
        put16be_v(desc_img, 0x20 + 0xC, 0xFFFF);         // unnamed
        put16be_v(desc_img, 0x20 + 0xE, static_cast<uint16_t>(ENT_LEN_C));   // stride (8-aligned)
        put16be_v(desc_img, 0x30 + 0x0, 0);
        put16be_v(desc_img, 0x30 + 0x2, DTY_CONFIG_C);
        put16be_v(desc_img, 0x30 + 0x4, 2);              // TWO of them
        put16be_v(desc_img, 0x30 + 0x6, static_cast<uint16_t>(CFG_LEN_C));
        put32be_v(desc_img, 0x30 + 0x8, CFG_OFF_C);
        put16be_v(desc_img, 0x30 + 0xC, 0xFFFF);
        put16be_v(desc_img, 0x30 + 0xE, static_cast<uint16_t>(CFG_LEN_C));
        // sorted by (config, type): 0x0002 sits between CONFIG and STREAM_INPUT
        put16be_v(desc_img, 0x40 + 0x0, 0);
        put16be_v(desc_img, 0x40 + 0x2, DTY_AU_C);
        put16be_v(desc_img, 0x40 + 0x4, 1);              // AUDIO_UNIT[0] only
        put16be_v(desc_img, 0x40 + 0x6, static_cast<uint16_t>(AU_LEN_C));
        put32be_v(desc_img, 0x40 + 0x8, AU_OFF_C);
        put16be_v(desc_img, 0x40 + 0xC, 0xFFFF);
        put16be_v(desc_img, 0x40 + 0xE, 160);            // stride (8-aligned)
        // ...0x0005 between AUDIO_UNIT and SPI
        put16be_v(desc_img, 0x50 + 0x0, 0);
        put16be_v(desc_img, 0x50 + 0x2, DTY_STRIN_C);
        put16be_v(desc_img, 0x50 + 0x4, 1);              // STREAM_INPUT[0] only
        put16be_v(desc_img, 0x50 + 0x6, static_cast<uint16_t>(STRIN_LEN_C));
        put32be_v(desc_img, 0x50 + 0x8, STRIN_OFF_C);
        put16be_v(desc_img, 0x50 + 0xC, 0xFFFF);
        put16be_v(desc_img, 0x50 + 0xE, 24);             // stride (8-aligned)
        // ...and 0x0006 between STREAM_INPUT and SPI
        put16be_v(desc_img, 0x60 + 0x0, 0);
        put16be_v(desc_img, 0x60 + 0x2, DTY_STROUT_C);
        put16be_v(desc_img, 0x60 + 0x4, 1);              // STREAM_OUTPUT[0] only
        put16be_v(desc_img, 0x60 + 0x6, static_cast<uint16_t>(STROUT_LEN_C));
        put32be_v(desc_img, 0x60 + 0x8, STROUT_OFF_C);
        put16be_v(desc_img, 0x60 + 0xC, 0xFFFF);
        put16be_v(desc_img, 0x60 + 0xE, 24);             // stride (8-aligned)
        put16be_v(desc_img, 0x70 + 0x0, 0);
        put16be_v(desc_img, 0x70 + 0x2, DTY_SPI_C);
        put16be_v(desc_img, 0x70 + 0x4, 1);              // the 1x1 listener port
        put16be_v(desc_img, 0x70 + 0x6, static_cast<uint16_t>(SPI_LEN_C));
        put32be_v(desc_img, 0x70 + 0x8, SPI_OFF_C);
        put16be_v(desc_img, 0x70 + 0xC, 0xFFFF);
        put16be_v(desc_img, 0x70 + 0xE, 24);             // stride (8-aligned)
        // --- descriptors -------------------------------------------------------
        {
            auto e = desc_bytes(DTY_ENTITY_C, 0);
            memcpy(&desc_img[ENT_OFF_C], e.data(), e.size());
            auto c0 = desc_bytes(DTY_CONFIG_C, 0);
            memcpy(&desc_img[CFG_OFF_C], c0.data(), c0.size());
            auto c1 = desc_bytes(DTY_CONFIG_C, 1);
            memcpy(&desc_img[CFG_OFF_C + CFG_LEN_C], c1.data(), c1.size());
            auto t0 = desc_bytes(DTY_STRIN_C, 0);
            memcpy(&desc_img[STRIN_OFF_C], t0.data(), t0.size());
            auto s0 = desc_bytes(DTY_SPI_C, 0);
            memcpy(&desc_img[SPI_OFF_C], s0.data(), s0.size());
            auto o0 = desc_bytes(DTY_STROUT_C, 0);
            memcpy(&desc_img[STROUT_OFF_C], o0.data(), o0.size());
            auto a0 = desc_bytes(DTY_AU_C, 0);
            memcpy(&desc_img[AU_OFF_C], a0.data(), a0.size());
        }
        // --- header @0x00, checksum LAST ---------------------------------------
        put32be_v(desc_img, 0x00, 0x41454D49u);          // "AEMI"
        put16be_v(desc_img, 0x04, 1);                    // layout_version
        put16be_v(desc_img, 0x06, 1);                    // n_config
        put16be_v(desc_img, 0x08, 6);                    // n_entries
        put16be_v(desc_img, 0x0A, 0);                    // n_names
        put32be_v(desc_img, 0x0C, 0x20);                 // index_off
        put32be_v(desc_img, 0x10, IMG_END_C);            // names_off (empty)
        put32be_v(desc_img, 0x14, IMG_END_C);            // image_bytes
        put16be_v(desc_img, 0x18, static_cast<uint16_t>(AU_LEN_C));   // desc_max_len
        put16be_v(desc_img, 0x1A, 0);                    // reserved
        uint32_t sum = 0;
        for (int w = 0; w < 7; w++)
            sum += (static_cast<uint32_t>(desc_img[4*w])   << 24)
                 | (static_cast<uint32_t>(desc_img[4*w+1]) << 16)
                 | (static_cast<uint32_t>(desc_img[4*w+2]) <<  8)
                 |  static_cast<uint32_t>(desc_img[4*w+3]);
        put32be_v(desc_img, 0x1C, 0xFFFFFFFFu - sum);
    }

    // ---- an AECP AEM command on the wire ---------------------------------------
    // IEEE 1722.1-2021 9.2.1: 14 B Ethernet + the 24 B AECPDU header + payload.
    // `control_data_length` is this architecture's offset-from-@12 convention, so
    // it is 12 + payload. UNICAST to the station MAC — KL_pp_shadow accepts any DA
    // carrying EtherType 0x22F0 and lets the processor's own validator judge.
    static constexpr uint8_t CTLR_MAC[6] = {
        0x02, 0x11, 0x22, 0x33, 0x44, 0x55};
    static constexpr uint64_t CTLR_EID   = 0xC0FFEE00DEADBEEFull;

    size_t build_aecp(uint8_t* f, uint8_t msg_type, uint64_t target_eid,
                             uint16_t opcode, uint16_t seq,
                             const uint8_t* pld, size_t pld_len) {
        return build_aecp_as(f, CTLR_MAC, CTLR_EID, msg_type, target_eid,
                             opcode, seq, pld, pld_len);
    }
    //! the same command from a named controller: group [R] registers a SECOND
    //! one, because an unsolicited notification never goes to its requester
    size_t build_aecp_as(uint8_t* f, const uint8_t* sa, uint64_t ctlr_eid,
                         uint8_t msg_type, uint64_t target_eid,
                         uint16_t opcode, uint16_t seq,
                         const uint8_t* pld, size_t pld_len) {
        const size_t len = 14 + 24 + pld_len;
        memset(f, 0, len);
        memcpy(f, STA_MAC, 6);                       // DA: the entity
        memcpy(f + 6, sa, 6);                        // SA: the controller
        f[12] = 0x22; f[13] = 0xF0;
        f[14] = 0xFB;                                // AVTP subtype AECP
        f[15] = static_cast<uint8_t>(msg_type & 0x0F);          // sv=0, version=0
        const uint16_t cdl = static_cast<uint16_t>(12 + pld_len);
        f[16] = static_cast<uint8_t>((cdl >> 8) & 0x07);        // status 0 on a command
        f[17] = static_cast<uint8_t>(cdl & 0xFF);
        put64be(f + 18, target_eid);
        put64be(f + 26, ctlr_eid);
        put16be(f + 34, seq);
        put16be(f + 36, opcode);                     // u = 0
        if (pld_len) memcpy(f + 38, pld, pld_len);
        return len;
    }

    // READ_DESCRIPTOR payload: configuration_index, reserved, type, index
    size_t build_read_desc(uint8_t* f, uint16_t cfg, uint16_t type,
                                  uint16_t index, uint16_t seq) {
        uint8_t pl[8];
        put16be(pl + 0, cfg); put16be(pl + 2, 0);
        put16be(pl + 4, type); put16be(pl + 6, index);
        return build_aecp(f, 0 /* AEM_COMMAND */, TEST_EID, 0x0004, seq, pl, 8);
    }

    // A frame the classifier must REJECT: plain IPv4, EtherType 0x0800.
    size_t build_ipv4(uint8_t* f) {
        memset(f, 0, 64);
        const uint8_t da[6] = {
            0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
        memcpy(f, da, 6); memcpy(f + 6, OUR_MAC, 6);
        f[12] = 0x08; f[13] = 0x00;
        for (int i = 14; i < 64; i++) f[i] = static_cast<uint8_t>(i);
        return 64;
    }

    // The ADPDU this build MUST emit, assembled from the CSR identity group alone
    // (KL_adp_engine's frame_byte_f, F04.5). available_index (wire 50..53) is left
    // zero here and excluded from the compare — it is the one field that moves.
    void expected_adpdu(uint8_t* e, uint32_t talk_w, uint32_t list_w,
                               uint32_t caps_w, uint64_t gm, uint8_t dom) {
        memset(e, 0, kAdpduWireBytes);
        const uint8_t da[6] = {
            0x91, 0xE0, 0xF0, 0x01, 0x00, 0x00};
        memcpy(e, da, 6);
        memcpy(e + 6, STA_MAC, 6);
        e[12] = 0x22; e[13] = 0xF0;
        e[14] = 0xFA;                       // subtype ADP
        e[15] = 0x00;                       // sv=0 version=0 ENTITY_AVAILABLE
        // valid_time is ADP_VALID_TIME_C inside the engine and NOT a CSR field, so
        // it is filled in by the caller from the observed frame rather than
        // asserted here; cdl is fixed at 56.
        e[17] = 56;
        put64be(e + 18, TEST_EID);
        put64be(e + 26, TEST_MODEL);
        put32be(e + 34, caps_w);
        put16be(e + 38, static_cast<uint16_t>(talk_w & 0xFFFFu));
        put16be(e + 40, static_cast<uint16_t>(talk_w >> 16));
        put16be(e + 42, static_cast<uint16_t>(list_w & 0xFFFFu));
        put16be(e + 44, static_cast<uint16_t>(list_w >> 16));
        // 46..49 controller_capabilities = 0, 50..53 available_index (excluded)
        put64be(e + 54, gm);
        e[62] = dom;
        // 63 reserved, 64..65 current_configuration, 66..67 identify_control_index,
        // 68..69 interface_index, 70..81 association_id + reserved: all zero in
        // this fixture before any AECP setters are issued.
    }

    // ---- A. the plane is present and its window decodes -------------------
    void grade_plane_presence_and_csr_window() {
        printf("[A] presence + CSR window\n");
        ck("ID == 'MILN'", axi_read(A_ID), 0x4D494C4E);
        uint32_t stat = axi_read(A_PP_STAT);
        ck("PP_STAT tag == 0x5B (plane present)", (stat >> 24) & 0xFF, 0x5B);
        ck("PP_DIAG clean at reset", axi_read(A_PP_DIAG), 0x00000000);
        // The TX-trunk supervisor decodes, and its four unused lanes are a
        // STRUCTURAL ZERO by construction (the cascade collapsed from 8 muxes to
        // 4 when the legacy plane's five control legs were deleted), not four
        // arbiters that happen never to have locked.
        ck("TXARB_DIAG tag == 0xA7 (window decodes)",
           axi_read(A_TXARB_DIAG) >> 24, 0xA7);
        ck("TXARB_DIAG lanes 7:4 are a structural zero",
           (axi_read(A_TXARB_DIAG) >> 4) & 0xF, 0x0);
    }

    // Provision the identity BEFORE the plane is enabled: entity_id is the
    // discriminator the talker matches a PROBE_TX against and the field the
    // ADPDU decode below rebuilds from, and the CSR resets it to zero.
    void provision_the_identity_before_enable() {
        axi_write(A_MAC_ALO, STA_MAC_LO);
        axi_write(A_MAC_AHI, STA_MAC_HI);
        axi_write(A_ADP_EIDLO, static_cast<uint32_t>(TEST_EID & 0xFFFFFFFFu));
        axi_write(A_ADP_EIDHI, static_cast<uint32_t>(TEST_EID >> 32));
        axi_write(A_ADP_MDLLO, static_cast<uint32_t>(TEST_MODEL & 0xFFFFFFFFu));
        axi_write(A_ADP_MDLHI, static_cast<uint32_t>(TEST_MODEL >> 32));
        // ADP_CAPS (0x614) is NOT provisioned (#398, #465). The engine sends
        // pp_adp_pkg::ADP_ENTITY_CAPS_C and nothing reads that CSR, so writing
        // it and then rebuilding the expected frame from the readback graded
        // the wire against a value this harness had written itself. Leaving
        // the register at its reset value is what makes the byte-exact check
        // below evidence that the PACKAGE constant reaches the wire.
    }

    //! A separate image gives the pending cases two real map ports and
    //! an ENTITY name. Existing descriptor-response fixtures stay unchanged.
    void build_pending_image() {
        build_desc_image();
        const auto original = desc_img;
        const uint32_t port_off = IMG_END_C + 16;
        const uint32_t entity_off = port_off + 24;
        const uint32_t names_off = entity_off + 248;
        desc_img.resize(names_off + 128, 0);
        std::copy(original.begin() + 0x80, original.end(), desc_img.begin() + 0x90);
        for (unsigned row = 0; row < 6; ++row) {
            const size_t at = 0x20 + row * 16;
            put32be_v(desc_img, at + 8,
                      static_cast<uint32_t>(get_be(original, at + 8, 4)) + 16);
        }
        put16be_v(desc_img, 0x2c, 0); // ENTITY name ordinals 0 and 1
        put16be_v(desc_img, 0x26, 248); // includes both complete name fields
        put16be_v(desc_img, 0x2e, 248);
        put32be_v(desc_img, 0x28, entity_off);
        std::copy(original.begin() + ENT_OFF_C,
                  original.begin() + ENT_OFF_C + ENT_LEN_C,
                  desc_img.begin() + entity_off);
        put16be_v(desc_img, 24, 248);
        put16be_v(desc_img, 0x80, 0);
        put16be_v(desc_img, 0x82, 0x000f);
        put16be_v(desc_img, 0x84, 1);
        put16be_v(desc_img, 0x86, 24);
        put32be_v(desc_img, 0x88, port_off);
        put16be_v(desc_img, 0x8c, 0xffff);
        put16be_v(desc_img, 0x8e, 24);
        const auto port = desc_bytes(DTY_SPI_C, 0);
        std::copy(port.begin(), port.end(), desc_img.begin() + port_off);
        put16be_v(desc_img, port_off, 0x000f);
        put16be_v(desc_img, 8, 7);
        put16be_v(desc_img, 10, 2);
        put32be_v(desc_img, 16, names_off);
        put32be_v(desc_img, 20, names_off + 128);
        uint32_t sum = 0;
        for (unsigned word = 0; word < 7; ++word)
            sum += static_cast<uint32_t>(get_be(desc_img, word * 4, 4));
        put32be_v(desc_img, 28, 0xffffffffu - sum);
    }

    void pending_boot(unsigned group) {
        pending = PendingObs{};
        mem_busy = false;
        rm_wpend = false;
        build_pending_image();
        do_reset();
        provision_the_identity_before_enable();
        // The control-face writer claims a loaded window. No name/map
        // materializer exists; this test never claims those records persist.
        axi_write(A_PP_NVM_SEL, 0);
        axi_write(A_PP_NVM_DATA, 0x20200000);
        axi_write(A_PP_NVM_SEL, 1);
        axi_write(A_PP_NVM_DATA, 0x10000);
        axi_write(A_PP_NVM_STAT, 0x40); // accepted boot RELOAD
        axi_write(A_PP_NVM_SEL, 3);
        axi_write(A_PP_NVM_DATA, 0x10); // validated image
        axi_write(A_PP_NVM_STAT, 1);    // live writer
        // PP_CTRL[1] starts the boot restore walk before the enable, as
        // nvm_boot() does: since processor pin d352bbaa AECP is held from reset
        // until the D3 walk's terminal. Nothing answers behind the backend's
        // configured window in this bench, so each walk ends on its per-wait
        // deadline (NVM_RS_TMO_CYC_P, derived from the clock): the binding walk
        // fails, and the D3 walk proves the image, reads nothing and ends
        // DEFAULTS, about 4.0 M cycles in all at this bench's 100 MHz.
        axi_write(A_PP_CTRL, 0x2);
        uint32_t walk = 0;
        for (int i = 0; i < 6000 && !(walk & ((1u << 2) | (1u << 16))); ++i) {
            run_idle(1000);
            walk = axi_read(A_PP_STAT);
        }
        ck("K boot: the restore walk ended DEFAULTS on its deadlines (done 1, fail 1, "
           "CLOSED 0)", walk & ((1u << 2) | (1u << 3) | (1u << 16)), (1u << 2) | (1u << 3));
        axi_write(A_PP_CTRL, 1);
        run_idle(2000);
        clear_the_power_on_maps();
        ck("K control: reset/load permits durable status",
           axi_read(A_PP_STAT) & 0xb40u, 0x40u);
        ck("K control: backend pending agrees after reset/load",
           (axi_read(A_PP_NVM_STAT) >> 22) & 1u, 0);
        pending.armed = true;
        pending.mark_group = group;
    }

    std::vector<uint8_t> pending_command(uint16_t opcode,
                                         const std::vector<uint8_t>& payload,
                                         uint16_t seq, unsigned status = 0,
                                         const char* tag = "K command") {
        uint8_t frame[160];
        const size_t at = tx_frames.size();
        const size_t bytes = build_aecp(frame, 0, TEST_EID, opcode, seq,
                                        payload.data(), payload.size());
        inject_rx(frame, bytes, 400);
        run_idle(12000);
        const int k = last_aecp(at);
        const std::vector<uint8_t> response = k >= 0 ? tx_frames[k].bytes
                                                   : std::vector<uint8_t>{};
        ck("K command: matching response completes",
           response.size() >= 38 && get_be(response, 34, 2) == seq
               && get_be(response, 36, 2) == opcode, 1);
        char label[128];
        snprintf(label, sizeof label, "%s: response status", tag);
        ck(label, response.size() >= 38
           ? (response[16] >> 3) & 31u : 255u, status);
        return response;
    }

    void pending_report(const char* tag, unsigned names, unsigned maps,
                        unsigned marks) {
        char label[128];
        snprintf(label, sizeof label, "%s no_durable_claim_over_unsaved", tag);
        ck(label, pending.durable_cycles, 0);
        snprintf(label, sizeof label, "%s pending_from_accepting_edge", tag);
        ck(label, pending.missing_pending, 0);
        ck("K accepted name lanes", pending.names, names);
        ck("K accepted map records", pending.maps, maps);
        ck("K command marks", pending.marks, marks);
        ck("K mark group", pending.wrong_group, 0);
        if (marks != 0) {
            ck("K real program tail separates first write and mark",
               pending.first_write >= 0 && pending.first_mark > pending.first_write, 1);
            printf("  [i] %s first write %ld, mark %ld, tail %ld cycles\n",
                   tag, pending.first_write, pending.first_mark,
                   pending.first_mark - pending.first_write);
        }
        const bool changed = names != 0 || marks != 0;
        snprintf(label, sizeof label, "%s live_state_changed", tag);
        ck(label, pending.changes != 0, changed);
        snprintf(label, sizeof label, "%s sticky_pending_PP_STAT", tag);
        ck(label, (axi_read(A_PP_STAT) >> 11) & 1u, changed);
        snprintf(label, sizeof label, "%s sticky_pending_PP_NVM_STAT", tag);
        ck(label, (axi_read(A_PP_NVM_STAT) >> 22) & 1u, changed);
    }

    //! #658: a dynamic port powers up with the identity map. K12 grades a
    //! map edit from EMPTY, so every boot clears both directions through the
    //! CSR window: 64 keys a side covers every shape this harness builds, and
    //! the RTL drops a key past its own. That window is no live write, so the
    //! durable status the next check reads stays untouched.
    void clear_the_power_on_maps() {
        axi_write(A_CHMAP_CTRL, 1);
        for (uint32_t k = 0; k < 64; ++k) {
            axi_write(A_CHMAP_SEL, k);
            axi_write(A_CHMAP_WORD, 0);
            axi_write(A_CHMAP_SEL, 0x100 | k);
            axi_write(A_CHMAP_WORD, 0);
        }
        axi_write(A_CHMAP_CTRL, 0);
        run_idle(200);
    }

    void pending_commit_control() {
        // A completed snapshot acknowledgement cannot retire producer work.
        axi_write(A_PP_NVM_STAT, 8); // ARM
        ck("K capture ARM accepted", (axi_read(A_PP_NVM_STAT) >> 16) & 0x21u, 1);
        axi_write(A_PP_NVM_SEL, 5);
        const uint32_t id = axi_read(A_PP_NVM_DATA);
        axi_write(A_PP_NVM_STAT, 16); // ATTEST
        ck("K capture ATTEST accepted", (axi_read(A_PP_NVM_STAT) >> 19) & 1u, 1);
        axi_write(A_PP_NVM_STAT, 4);  // COMMIT_START
        axi_write(A_PP_NVM_STAT, (id << 16) | 2); // ACK
        const uint32_t stat = axi_read(A_PP_NVM_STAT);
        ck("K capture ACK accepted", (stat >> 20) & 1u, 0);
        ck("K capture closed", (stat >> 16) & 1u, 0);
        ck("K commit preserves unmaterialized pending", (stat >> 22) & 1u, 1);
    }

    void pending_map_value(uint16_t type, unsigned count, uint16_t seq,
                           const char* tag) {
        std::vector<uint8_t> get(8, 0);
        put16be(get.data(), type);
        const auto response = pending_command(0x002b, get, seq, 0, tag);
        char label[128];
        snprintf(label, sizeof label, "%s GET_AUDIO_MAP record count", tag);
        ck(label, response.size() >= 48
           ? get_be(response, 46, 2) : 0xffffu, count);
        if (count != 0) {
            snprintf(label, sizeof label, "%s GET_AUDIO_MAP exact record", tag);
            ck(label, response.size() >= 58
               && get_be(response, 50, 8) == 0, 1);
        }
    }

    void pending_preload_map(uint16_t type, const char* tag) {
        // A control-face load establishes a present mapping while durable.
        // Its persistence is outside this command-reporting test's claim.
        axi_write(A_CHMAP_CTRL, 1);
        axi_write(A_CHMAP_SEL, type == 0xe ? 0 : 0x100);
        // REGISTER_MAP CHMAP_WORD: input listener 0/channel 0; output
        // fixture cluster 0 is capture source 2, left half, index 0.
        axi_write(A_CHMAP_WORD, type == 0xe ? 0x8000 : 0xa000);
        axi_write(A_CHMAP_CTRL, 0);
        run_idle(200);
        pending_map_value(type, 1, 0x5080, tag);
        ck("K12 preloaded baseline durable", axi_read(A_PP_STAT) & 0xb40u, 0x40u);
    }

    void pending_map_commands(uint16_t type) {
        pending_boot(6);
        pending_map_value(type, 0, 0x5029,
                          type == 0xe ? "K12 boot: the input map starts empty"
                                      : "K12 boot: the output map starts empty");
        std::vector<uint8_t> map(8, 0);
        put16be(map.data(), type);
        pending_command(0x002c, map, static_cast<uint16_t>(0x5030 + type));
        pending_report("K12 zero records", 0, 0, 0);
        map.resize(16, 0);
        put16be(map.data() + 4, 1); // stream 0/channel 0/cluster 0

        pending_boot(6);
        auto bad = map;
        put16be(bad.data() + 8, 0x7fff); // refused at record validation
        const char* refused_tag = type == 0xe ? "K12 refused record input"
                                             : "K12 refused record output";
        pending_command(0x002c, bad, static_cast<uint16_t>(0x5038 + type),
                        7, refused_tag);
        pending_map_value(type, 0, 0x5039, refused_tag);
        pending_report(refused_tag, 0, 0, 0);

        pending_boot(6);
        auto partial = map;
        partial.resize(24, 0);
        put16be(partial.data() + 4, 2);
        // Record 0 claims key 0. Record 1 conflicts with that claim:
        // input changes the channel; output changes the cluster.
        put16be(partial.data() + (type == 0xe ? 18 : 20), 1);
        const char* partial_tag = type == 0xe ? "K12 partial refusal input"
                                             : "K12 partial refusal output";
        pending_command(0x002c, partial, static_cast<uint16_t>(0x5048 + type),
                        7, partial_tag);
        pending_map_value(type, 0, 0x5049, partial_tag);
        pending_report(partial_tag, 0, 0, 0);

        pending_boot(6);
        pending_command(0x002c, map, static_cast<uint16_t>(0x5040 + type));
        pending_commit_control();
        pending_map_value(type, 1, 0x5050,
                          type == 0xe ? "K12 input" : "K12 output");
        pending_report(type == 0xe ? "K12 input" : "K12", 0, 1, 1);

        pending_boot(6);
        const char* duplicate_tag = type == 0xe ? "K12 duplicate input"
                                               : "K12 duplicate output";
        pending_preload_map(type, duplicate_tag);
        pending_command(0x002c, map, static_cast<uint16_t>(0x5060 + type));
        pending_map_value(type, 1, 0x5061, duplicate_tag);
        pending_report(duplicate_tag, 0, 1, 0);

        pending_boot(6);
        const char* remove_tag = type == 0xe ? "K12 remove input"
                                            : "K12 remove output";
        pending_preload_map(type, remove_tag);
        pending_command(0x002d, map, static_cast<uint16_t>(0x5070 + type));
        pending_commit_control();
        pending_map_value(type, 0, 0x5071, remove_tag);
        pending_report(remove_tag, 0, 1, 1);
    }

    void grade_pending_live_writes() {
        printf("[K10/K12] pending from accepted live writes (#502)\n");
        pending_boot(7);
        std::vector<uint8_t> name(72, 0);
        pending_command(0x0010, name, 0x5020); // unchanged boot name
        pending_report("K10 unchanged", 0, 0, 0);
        for (unsigned i = 8; i < 72; ++i) name[i] = static_cast<uint8_t>('A' + i % 26);
        auto response = pending_command(0x0010, name, 0x5021);
        ck("K10 SET_NAME returns all changed lanes", response.size() >= 110
           && std::equal(name.begin() + 8, name.end(), response.begin() + 46), 1);
        pending_commit_control();
        pending_report("K10", 8, 0, 1);
        pending_command(0x0010, name, 0x5022); // repeated command writes nothing
        pending_report("K10 repeat", 8, 0, 1);
        response = pending_command(0x0011, std::vector<uint8_t>(8, 0), 0x5023);
        ck("K10 GET_NAME observes the accepted value", response.size() >= 110
           && std::equal(name.begin() + 8, name.end(), response.begin() + 46), 1);

        for (uint16_t type : {uint16_t{0x000e}, uint16_t{0x000f}}) {
            pending_boot(6); // resets the name source before testing maps
#ifndef PENDING_OUTPUT_DYNAMIC
            if (type == 0xf) {
                std::vector<uint8_t> unsupported(8, 0);
                put16be(unsupported.data(), type);
                pending_command(0x002c, unsupported, 0x5090, 11,
                                "K12 static output refused");
                pending_report("K12 static output refused", 0, 0, 0);
                continue;
            }
#endif
            pending_map_commands(type);
        }
        pending_boot(7);
        pending_report("K reset", 0, 0, 0);
        pending.armed = false;
    }

    // ---- P. SAVED STATE: an unconfigured backend may not report a restore -
    // Milan v1.2 puts unconditional SHALLs on non-volatile state: 5.3.8.2
    // "The current bound state shall be saved in a non-volatile memory and
    // restored after a power cycle", 5.3.8.3 the four binding parameters,
    // 5.3.8.7 the started/stopped state, with 5.5.2.4 fixing WHEN the
    // Listener writes them. This build cannot meet them yet: KL_pp_shadow
    // answers the class-F device face with KL_nvm_backend, and until firmware
    // has configured AND validated a record image through PP_NVM_SEL/DATA
    // (nothing in this harness does) the backend answers blank flash (reads
    // 0xFF, discards writes), so no binding survives a power cycle.
    // WHAT IS GRADED HERE IS NOT PERSISTENCE. It is that PP_STAT never
    // reports a restore that did not happen. The failure mode being closed is
    // a checklist that reads a clean restore verdict off a device with no
    // media, passes, and then fails on a bench where the power is cycled.
    // Runs BEFORE the entity enable below, which is the boot order Milan
    // 5.5.3.5.2 requires of a real restore.
    void grade_absent_backend_reports_no_restore() {
        printf("[P] saved state: an absent backend must not report a restore\n");
        axi_write(A_PP_CTRL, 0x2);                       // restore_go, pre-enable
        bool p_done = false;
        for (int i = 0; i < 200 && !p_done; i++) {
            run_idle(64);
            p_done = (axi_read(A_PP_STAT) >> 2) & 1;     // STAT[2] restore_done
        }
        const uint32_t rstat = axi_read(A_PP_STAT);
        printf("  [i]    PP_STAT 0x924 = 0x%08X (backed %u blank %u alarm %u "
               "fail %u done %u)\n", rstat, (rstat >> 6) & 1, (rstat >> 7) & 1,
               (rstat >> 4) & 1, (rstat >> 3) & 1, (rstat >> 2) & 1);
        ck_true("the restore walk terminates", p_done,
                p_done ? "restore_done set" : "restore_done never set");
        // The verdict every decoder that predates the backed/blank bits computes:
        // PP_STAT has carried {alarm, fail, done} since the group was defined, so
        // a completed walk with neither flag raised IS a successful restore to
        // anything already reading this register. That is the encoding the
        // absent-backend case has to land in, rather than a new code nothing
        // downstream understands.
        const bool legacy_success = ((rstat >> 2) & 1) && !((rstat >> 3) & 1)
                                                       && !((rstat >> 4) & 1);
        ck_true("a build with NO backend does not report a successful restore",
                !legacy_success,
                legacy_success ? "PP_STAT claims a restore that never happened"
                               : "reported not-successful");
        // ...and the two bits that keep the three outcomes apart, so "no media
        // behind the port" is never confused with "media that happened to be
        // blank" nor with "a restore that genuinely put bindings back".
        ck("PP_STAT[6] nvm_backed == 0 (no writer has answered behind the device face)",
           (rstat >> 6) & 1, 0u);
        ck("PP_STAT[7] nvm_blank == 1 (the walk validated zero records)",
           (rstat >> 7) & 1, 1u);
        ck("PP_STAT[3] restore_fail == 1 (an absent backend is not a success)",
           (rstat >> 3) & 1, 1u);
        ck("PP_STAT[4] nvm_alarm == 0 (nothing was committed, so nothing retried)",
           (rstat >> 4) & 1, 0u);
        ck("the presence tag is unchanged by the verdict bits",
           (rstat >> 24) & 0xFF, 0x5Bu);
        // The bits the backing store added (REGISTER_MAP PP_STAT [8]..[15:12]):
        // nothing was configured, so nothing is dirty, stale, valid or judged.
        ck("PP_STAT[8] nvm_dirty == 0 (no change was accepted)",
           (rstat >> 8) & 1, 0u);
        ck("PP_STAT[9] nvm_stale == 0 (never backed is not stale)",
           (rstat >> 9) & 1, 0u);
        ck("PP_STAT[10] nvm_img_valid == 0 (no image was validated)",
           (rstat >> 10) & 1, 0u);
        ck("PP_STAT[15:12] nvm_verdict == 0 (no image was offered)",
           (rstat >> 12) & 0xF, 0u);
    }

    // ---- P2. THE CONTROL FACE, AND THE FALSE SUCCESS ONE LEVEL UP ---------
    // PP_NVM_SEL/DATA/STAT (0x934-0x93C) reach KL_nvm_backend through
    // milan_csr and KL_pp_shadow. The sequence word is firmware's to keep and
    // inert to the fabric, so it is the one word this harness may write
    // without configuring an image: an image LENGTH would make the backend
    // wait on a memory bridge this harness does not model, and stall every
    // NVM write the processor issues afterwards.
    // Then a firmware heartbeat: it makes the writer LIVE (nvm_backed = 1)
    // and nothing else. The walk in [P] ran with no validated image behind
    // the face, and liveness arriving afterwards restores nothing, so fail
    // MUST stay raised. A verdict read off the live level instead of the
    // walk's own evidence would flip to "restored" here: that is the false
    // success issue #70 exists to remove, moved up one level.
    void grade_control_face_and_liveness() {
        printf("[P2] saved state: the control face answers, liveness heals no walk\n");
        axi_write(A_PP_NVM_SEL, 2u);
        ck("PP_NVM_SEL reads back the index", axi_read(A_PP_NVM_SEL) & 0x3Fu, 2u);
        axi_write(A_PP_NVM_DATA, 0xA5C30001u);
        ck("PP_NVM_DATA reads back the backend's word 2 (sequence)",
           axi_read(A_PP_NVM_DATA), 0xA5C30001u);
        //! Since #637 the parent's map restore reads records 0x60 and 0x70
        //! once the D3 walk has ended; on this unconfigured backend each
        //! read is the blank answer, so the device face is busy for a few
        //! hundred clocks after restore_done. Those reads must END, within a
        //! bound, before the face can read idle.
        long busy_for = 0;
        while ((busy_for < 2000) && (axi_read(A_PP_NVM_STAT) & (1u << 4))) {
            run_idle(10);
            busy_for += 10;
        }
        ck_true("PP_NVM_STAT[4]: the map restore's blank reads end within 2,000 clocks",
                busy_for < 2000,
                busy_for < 2000 ? "the device face went idle"
                                : "an operation is still in flight");
        const uint32_t nstat = axi_read(A_PP_NVM_STAT);
        ck("PP_NVM_STAT: not configured, not backed, no operation in flight",
           nstat & ((1u << 6) | (1u << 5) | (1u << 4)), 0u);

        axi_write(A_PP_NVM_STAT, 1u << 0);                // heartbeat strobe
        run_idle(8);
        const uint32_t hstat = axi_read(A_PP_STAT);
        printf("  [i]    PP_STAT 0x924 = 0x%08X after a heartbeat\n", hstat);
        ck("PP_STAT[6] nvm_backed == 1 after a firmware heartbeat (live evidence)",
           (hstat >> 6) & 1, 1u);
        ck("PP_NVM_STAT[6] agrees with PP_STAT[6]",
           (axi_read(A_PP_NVM_STAT) >> 6) & 1, 1u);
        ck("PP_STAT[3] restore_fail STAYS 1: a blind walk is not healed by liveness",
           (hstat >> 3) & 1, 1u);
        ck("PP_STAT[7] nvm_blank stays 1 (the walk still validated zero records)",
           (hstat >> 7) & 1, 1u);
        ck("PP_STAT[2] restore_done stays 1 (the walk did complete)",
           (hstat >> 2) & 1, 1u);
    }

    // class-D baseline, taken before the processor has ever advertised
    uint32_t enable_the_entity_and_read_the_class_d_baseline() {
        const uint32_t aidx0 = dut->rootp->milan_datapath__DOT__pp_cd_adp_avail_index_w;
        axi_write(A_PP_CTRL, 0x1);                       // entity_enable
        ck("PP_CTRL reads back", axi_read(A_PP_CTRL) & 0x3, 0x1);
        return aidx0;
    }

    // ---- E. the side port answers with the processor's own magic ----------
    void grade_side_port_answers_with_the_processor_magic() {
        printf("[E] side-port bridge -> the processor's snapshot window\n");
        bool ok = false;
        uint32_t magic = sp_read(SP_SNAPSHOT + 0, &ok);
        ck_true("side-port access completed", ok, ok ? "ack seen" : "TIMED OUT waiting on sp_busy");
        ck("snapshot[0] magic == 'KLPP'", magic, 0x4B4C5050);
        uint32_t shape = sp_read(SP_SNAPSHOT + 1, &ok);
        ck_true("snapshot[1] shape non-zero", shape != 0, shape ? "shape word present" : "read 0");
    }

    // ---- B. a control frame reaches the processor -------------------------
    void grade_control_frame_reaches_the_validator() {
        printf("[B] RX classify -> FIFO -> serializer -> the processor's validator\n");
        uint8_t f[128];
        size_t n = build_adp_discover(f);
        uint32_t before = axi_read(A_PP_DIAG) & 0xFF;
        inject_rx(f, n, 400);                            // tail: drain the serializer
        run_idle(400);
        uint32_t after = axi_read(A_PP_DIAG) & 0xFF;
        ck("ADP DISCOVER accepted (rx_frames +1)", after - before, 1);
        ck("no frame lost to a full FIFO", (axi_read(A_PP_DIAG) >> 8) & 0xFF, 0);
    }

    // ---- C. non-control traffic is rejected by the classifier -------------
    void grade_non_control_traffic_is_rejected() {
        printf("[C] the filter that keeps a 1 B/clk serializer ahead of the wire\n");
        uint8_t f[128];
        size_t n = 0;
        uint32_t before = axi_read(A_PP_DIAG) & 0xFF;
        uint32_t after = 0;
        for (int i = 0; i < 8; i++) { n = build_ipv4(f); inject_rx(f, n, 40); }
        run_idle(400);
        after = axi_read(A_PP_DIAG) & 0xFF;
        ck("8 IPv4 frames REJECTED (rx_frames flat)", after - before, 0);
        ck("and none of them was counted as a drop", (axi_read(A_PP_DIAG) >> 8) & 0xFF, 0);
    }

    // ---- DR. a control frame lost to a full FIFO is counted (#854) --------
    //! What the harness saw leave the tap's serializer, and the FIFO's own
    //! overflow strobes, over one burst.
    struct TapTally {
        std::vector<std::vector<uint8_t>> handed;   //!< whole frames, in order
        std::vector<uint8_t> partial;               //!< the frame being serialized
        unsigned overflows = 0;                     //!< status_overflow cycles
    };

    //! one cycle's view of the serializer's byte stream into the processor
    void tap_sample(TapTally& t) {
        const auto* rp = dut->rootp;
        if (rp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__ff_overflow_w) t.overflows++;
        if (!rp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__pp_rx_valid_w) return;
        t.partial.push_back(rp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__pp_rx_data_w);
        if (rp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__pp_rx_last_w) {
            t.handed.push_back(t.partial);
            t.partial.clear();
        }
    }

    //! Every frame back to back on the MAC RX port, one beat a cycle while
    //! the port is ready, then `tail` idle cycles for the serializer to
    //! drain; the tap is sampled on every cycle of both. The MAC marks the
    //! last beat of each frame whose number is in `bad_fcs`.
    TapTally inject_burst(const std::vector<std::vector<uint8_t>>& frames, int tail,
                          const std::set<size_t>& bad_fcs = {}) {
        std::vector<uint64_t> bw;
        std::vector<uint8_t> bk, bl, bu;
        for (size_t n = 0; n < frames.size(); n++) {
            const auto& f = frames[n];
            const size_t beats = (f.size() + 7) / 8;
            for (size_t b = 0; b < beats; b++) {
                uint64_t w = 0;
                uint8_t k = 0;
                for (size_t i = 8 * b; i < f.size() && i < 8 * b + 8; i++) {
                    w |= static_cast<uint64_t>(f[i]) << (8 * (i % 8));
                    k |= static_cast<uint8_t>(1u << (i % 8));
                }
                bw.push_back(w); bk.push_back(k); bl.push_back(b == beats - 1);
                bu.push_back(b == beats - 1 && bad_fcs.count(n) != 0);
            }
        }
        TapTally t;
        dut->m_axis_mac_tx_tready = 1;
        size_t idx = 0;
        int idle = 0;
        while (idle < tail) {
            if (idx < bw.size()) {
                dut->s_axis_mac_rx_tdata  = bw[idx];
                dut->s_axis_mac_rx_tkeep  = bk[idx];
                dut->s_axis_mac_rx_tvalid = 1;
                dut->s_axis_mac_rx_tlast  = bl[idx];
                dut->s_axis_mac_rx_tuser  = bu[idx];
            } else {
                dut->s_axis_mac_rx_tvalid = 0; dut->s_axis_mac_rx_tlast = 0;
                dut->s_axis_mac_rx_tuser  = 0;
                idle++;
            }
            lo();
            tap_sample(t);
            const bool in_acc = dut->s_axis_mac_rx_tvalid && dut->s_axis_mac_rx_tready;
            hi();
            if (in_acc) idx++;
        }
        dut->s_axis_mac_rx_tvalid = 0;
        return t;
    }

    //! An ADP ENTITY_DISCOVER header cut to `len` bytes, its last byte the tag
    //! that tells the frames of a burst apart.
    std::vector<uint8_t> drop_adp(size_t len, uint8_t tag) {
        std::vector<uint8_t> f(kAdpduWireBytes);
        build_adp_discover(f.data());
        f.resize(len);
        f[len - 1] = tag;
        return f;
    }

    //! true when every frame handed out is an offered frame, whole and in order
    bool handed_in_order(const TapTally& t, const std::vector<std::vector<uint8_t>>& offered) {
        size_t at = 0;
        for (const auto& h : t.handed) {
            while (at < offered.size() && offered[at] != h) at++;
            if (at == offered.size()) return false;
            at++;
        }
        return t.partial.empty();
    }

    //! The FIFO holds RX_FIFO_BYTES_P (4,096) and drains one word every nine
    //! cycles, so this many idle cycles empties it from full with margin.
    static constexpr int kDrainCycles = 8000;

    //! whether a one-beat runt offered at the MAC reaches the tap in this build
    static constexpr bool kRuntsReachTheTap = RXFILT_PRUNED != 0;

    uint32_t drop_count() { return (axi_read(A_PP_DIAG) >> 8) & 0xFF; }

    //! One-beat runts between kept frames, in the refused burst's shape: 100
    //! frames of 64 bytes fill the FIFO, then each 8-byte runt follows a
    //! 16-byte frame. rx_mac_filter drops every runt ahead of the tap, so in a
    //! filtered build none reaches the FIFO; with the filter pruned
    //! (RXFILT_PRUNED) runts meet the full FIFO, and a runt is never a control
    //! frame lost. Returns the kept frames lost.
    uint32_t grade_runts_at_a_full_fifo_are_not_counted() {
        char det[128];
        std::vector<std::vector<uint8_t>> runted, runted_kept;
        for (unsigned n = 0; n < 100; n++) {
            runted_kept.push_back(drop_adp(64, static_cast<uint8_t>(n)));
            runted.push_back(runted_kept.back());
        }
        for (unsigned n = 0; n < 100; n++) {
            runted_kept.push_back(drop_adp(16, static_cast<uint8_t>(0x80 + n)));
            runted.push_back(runted_kept.back());
            runted.push_back(drop_adp(8, static_cast<uint8_t>(0xC0 + (n & 0x3F))));
        }
        const uint32_t before_r = drop_count();
        TapTally r = inject_burst(runted, kDrainCycles);
        const uint32_t lost_r = static_cast<uint32_t>(runted_kept.size() - r.handed.size());
        const uint32_t count_r = drop_count() - before_r;
        snprintf(det, sizeof det, "100 runts offered, %u kept lost, count +%u, %u FIFO overflows",
                 lost_r, count_r, r.overflows);
        printf("  DR runt burst (%s): %s\n", kRuntsReachTheTap ? "rx_mac_filter pruned" : "filtered", det);
        ck_true("DR the runt burst loses kept frames", lost_r > 0, det);
        if (kRuntsReachTheTap) {
            ck_true("DR with the filter pruned the runts meet the full FIFO", r.overflows > lost_r, det);
        } else {
            ck("DR the filter drops every runt ahead of the tap: one overflow per kept frame lost",
               r.overflows, lost_r);
        }
        ck("DR ...and runts are not counted: the kept frames lost equal the count", count_r, lost_r);
        ck_true("DR ...the kept frames of the runt burst handed out whole and in order",
                handed_in_order(r, runted_kept), "against the offered kept sequence");
        return lost_r;
    }

    //! Frames with a wrong FCS (#1035): the tap never hands one out, and one
    //! that the full FIFO turns away is no control frame lost. In the burst
    //! each follows a 16-byte frame, as in the refused burst above. Returns
    //! the good frames lost.
    uint32_t grade_frames_with_a_wrong_fcs_are_dropped_and_not_counted() {
        char det[128];
        const uint32_t before_w = drop_count();
        const std::vector<std::vector<uint8_t>> pair{drop_adp(64, 0x61), drop_adp(64, 0x62)};
        TapTally p = inject_burst(pair, kDrainCycles, {0});
        snprintf(det, sizeof det, "a bad and a good frame offered, %zu handed out", p.handed.size());
        ck_true("DR a control frame with a wrong FCS is not handed out, the good one behind it is",
                p.handed.size() == 1 && p.handed[0] == pair[1] && p.partial.empty(), det);
        ck("DR ...and is not counted", drop_count() - before_w, 0);

        // just enough to fill the FIFO, so that the count stays below 255
        constexpr unsigned kFill = 74, kPairs = 24;
        std::vector<std::vector<uint8_t>> mixed, good;
        std::set<size_t> bad;
        for (unsigned n = 0; n < kFill; n++) {
            good.push_back(drop_adp(64, static_cast<uint8_t>(n)));
            mixed.push_back(good.back());
        }
        for (unsigned n = 0; n < kPairs; n++) {
            good.push_back(drop_adp(16, static_cast<uint8_t>(0x80 + n)));
            mixed.push_back(good.back());
            bad.insert(mixed.size());
            mixed.push_back(drop_adp(64, static_cast<uint8_t>(n)));
        }
        TapTally w = inject_burst(mixed, kDrainCycles, bad);
        const uint32_t lost_w = static_cast<uint32_t>(good.size() - w.handed.size());
        const uint32_t count_w = drop_count() - before_w;
        snprintf(det, sizeof det, "%u good lost, count +%u, %u FIFO overflows", lost_w, count_w, w.overflows);
        printf("  DR wrong FCS burst: %s\n", det);
        ck_true("DR the frames with a wrong FCS met the full FIFO", w.overflows > lost_w, det);
        ck("DR ...and frames with a wrong FCS are not counted: the good frames lost equal the count",
           count_w, lost_w);
        ck_true("DR ...the good frames handed out whole and in order", handed_in_order(w, good),
                "against the offered good sequence");
        return lost_w;
    }

    //! A frame as long as the FIFO (4,096 bytes, 512 words) fits in it empty
    //! and is handed out whole; one byte longer, the FIFO drops it by itself
    //! although it is empty (DROP_OVERSIZE_FRAME), so it is lost and counted,
    //! and the frame behind it still gets through. Returns the frames lost.
    uint32_t grade_a_frame_longer_than_the_fifo_is_counted() {
        char det[128];
        const uint32_t before_e = drop_count();
        const std::vector<std::vector<uint8_t>> fits{drop_adp(4096, 0x5A)};
        TapTally e = inject_burst(fits, kDrainCycles);
        snprintf(det, sizeof det, "%zu of 1 handed out, %u FIFO overflows, count +%u",
                 e.handed.size(), e.overflows, drop_count() - before_e);
        printf("  DR 4,096-byte frame: %s\n", det);
        ck_true("DR a frame as long as the FIFO is kept and handed out whole",
                e.overflows == 0 && handed_in_order(e, fits) && e.handed.size() == 1, det);
        ck("DR ...and is not counted", drop_count() - before_e, 0);
        const std::vector<std::vector<uint8_t>> longer{drop_adp(4097, 0x5B), drop_adp(64, 0x5C)};
        TapTally g = inject_burst(longer, kDrainCycles);
        const uint32_t count_g = drop_count() - before_e;
        snprintf(det, sizeof det, "2 offered, %zu handed out, %u FIFO overflows, count +%u",
                 g.handed.size(), g.overflows, count_g);
        printf("  DR 4,097-byte frame, then 64 bytes: %s\n", det);
        ck_true("DR a frame longer than the FIFO is lost and the frame behind it handed out",
                g.overflows == 1 && g.handed.size() == 1 && g.handed[0] == longer[1] && g.partial.empty(), det);
        ck("DR the frame longer than the FIFO is counted", count_g, 1);
        return static_cast<uint32_t>(fits.size() - e.handed.size()) +
               static_cast<uint32_t>(longer.size() - g.handed.size());
    }

    void grade_control_frames_lost_to_a_full_fifo_are_counted() {
        printf("[DR] a control frame lost to a full FIFO is counted (#854)\n");
        run_idle(kDrainCycles);
        ck("DR the drop count reads 0 while nothing was lost", drop_count(), 0);

        // 100 back-to-back 64-byte ADP frames, then eight of 16 bytes that the
        // tap keeps at their second beat: 6,528 bytes at a 4,096-byte FIFO
        std::vector<std::vector<uint8_t>> kept;
        for (unsigned n = 0; n < 100; n++) kept.push_back(drop_adp(64, static_cast<uint8_t>(n)));
        for (unsigned n = 0; n < 8; n++) kept.push_back(drop_adp(16, static_cast<uint8_t>(0x80 + n)));
        TapTally a = inject_burst(kept, kDrainCycles);
        const uint32_t lost_a = static_cast<uint32_t>(kept.size() - a.handed.size());
        const uint32_t count_a = drop_count();
        char det[128];
        snprintf(det, sizeof det, "%zu offered, %zu handed out, %u lost, count %u",
                 kept.size(), a.handed.size(), lost_a, count_a);
        printf("  DR burst: %s\n", det);
        ck_true("DR a burst past the FIFO loses frames and counts them", lost_a > 0 && count_a > 0, det);
        ck("DR the burst's lost frames equal the drop count", count_a, lost_a);
        ck_true("DR ...each frame handed out whole and in order", handed_in_order(a, kept),
                "against the offered sequence");
        ck_true("DR ...and the FIFO holds 4,096 bytes of it before it loses one",
                a.handed.size() >= 4096u / 64u, det);

        // refused frames between kept ones, turned away by the full FIFO: none
        // of them is a control frame lost. A frame behind one the FIFO dropped
        // finds that frame's words reclaimed, so it meets a FIFO that is full
        // only behind a kept frame that took its last words: 100 frames of 64
        // bytes fill it, then each refused frame follows a 16-byte frame, which
        // commits whenever two words are free
        std::vector<std::vector<uint8_t>> mixed, mixed_kept;
        for (unsigned n = 0; n < 100; n++) {
            mixed_kept.push_back(drop_adp(64, static_cast<uint8_t>(n)));
            mixed.push_back(mixed_kept.back());
        }
        for (unsigned n = 0; n < 100; n++) {
            mixed_kept.push_back(drop_adp(16, static_cast<uint8_t>(0x80 + n)));
            mixed.push_back(mixed_kept.back());
            std::vector<uint8_t> ip(64);
            build_ipv4(ip.data());
            ip[63] = static_cast<uint8_t>(n);
            mixed.push_back(ip);
        }
        TapTally b = inject_burst(mixed, kDrainCycles);
        const uint32_t lost_b = static_cast<uint32_t>(mixed_kept.size() - b.handed.size());
        const uint32_t count_b = drop_count() - count_a;
        snprintf(det, sizeof det, "%u kept lost, count +%u, %u FIFO overflows", lost_b, count_b, b.overflows);
        printf("  DR refused burst: %s\n", det);
        ck_true("DR the refused frames met the full FIFO", b.overflows > lost_b, det);
        ck("DR ...and are not counted: the kept frames lost equal the count", count_b, lost_b);
        ck_true("DR ...the kept frames handed out whole and in order", handed_in_order(b, mixed_kept),
                "against the offered kept sequence");

        const uint32_t lost_r = grade_runts_at_a_full_fifo_are_not_counted();
        const uint32_t lost_w = grade_frames_with_a_wrong_fcs_are_dropped_and_not_counted();
        const uint32_t lost_e = grade_a_frame_longer_than_the_fifo_is_counted();

        // 400 more: past 255 lost in all, and the count holds at 255
        std::vector<std::vector<uint8_t>> flood;
        for (unsigned n = 0; n < 400; n++) flood.push_back(drop_adp(64, static_cast<uint8_t>(n)));
        TapTally d = inject_burst(flood, kDrainCycles);
        const uint32_t lost_all = lost_a + lost_b + lost_r + lost_w + lost_e +
                                  static_cast<uint32_t>(flood.size() - d.handed.size());
        snprintf(det, sizeof det, "%u frames lost in all", lost_all);
        printf("  DR flood: %s\n", det);
        ck_true("DR the bursts lose more than 255 frames in all", lost_all > 255, det);
        ck("DR the count saturates at 255", drop_count(), 255);
        run_idle(kDrainCycles);
        ck("DR ...and holds there", drop_count(), 255);
    }

    // ---- D. SUBSTITUTION: it transmits, and the wire CARRIES it ------------
    // INVERTED 2026-08-13. This used to be "shadow discipline: the MAC TX port
    // must stay SILENT". tx_drain_i is 0 now and the processor's packed TX is
    // this device's control egress, so a silent MAC over a window in which the
    // processor completed frames is the FAILURE - it means the drain is still
    // on, or the ctl_tx_mux leg is not connected, and with the legacy plane
    // deleted this device would answer nothing at all.
    //
    // MAAP is still disabled here (MAAP_CTRL.en resets to 0), so every frame
    // in this window came from the processor. The interleave case is section K.
    void grade_the_wire_carries_the_processor() {
        printf("[D] substitution — the processor transmits AND the wire carries it\n");
        const size_t tx_frames_at_d0 = tx_frames.size();
        for (int r = 0; r < 40; r++) run_idle(2000);
        uint32_t diag = axi_read(A_PP_DIAG);
        uint32_t pp_tx = (diag >> 16) & 0xFFFF;
        ck_true("the processor SENT (tx_frames > 0)", pp_tx > 0,
                pp_tx ? "its TX lanes produced frames" : "no TX attempt seen - check the time compression");
        const size_t d_frames = tx_frames.size() - tx_frames_at_d0;
        char ddet[96];
        snprintf(ddet, sizeof ddet, "%zu frame(s) egressed at the MAC boundary", d_frames);
        ck_true("MAC TX CARRIED them (the drain is off)", d_frames > 0, ddet);
        // ...and every one of them was the processor's, because nothing else on
        // this build can reach the control lane yet.
        long foreign = 0;
        for (size_t i = tx_frames_at_d0; i < tx_frames.size(); i++) {
            const FrClass c = classify(tx_frames[i]);
            if (c == FR_ALIEN || c == FR_SHORT || c == FR_MAAP) foreign++;
        }
        ck("every frame in the window was a processor control PDU",
           static_cast<uint32_t>(foreign), 0u);
    }

    // ---- G. the class-D fabric face is REACHABLE and LIVE ------------------
    // A port that is only ever read at reset proves a wire exists, nothing
    // more. adp_next_avail_index_o is the class-D level with an engine behind
    // it that moves on its own: KL_adp_engine publishes the PRE-increment
    // index, so it reads 0 before the first ENTITY_AVAILABLE and counts up
    // with every advertisement the compressed cadence fires.
    //
    // The wait below is not padding. Milan 5.6.3.5.2 makes the first
    // advertisement wait T-ADP-DELAY-START, a PRNG draw of 0..2000 ms, so at
    // this suite's compressed millisecond (100 clk) the engine can legitimately
    // sit in ADP_ADV_DELAY for 200,000 cycles. Poll instead of guessing a cycle
    // count, and keep it bounded so a real stall still fails instead of hanging.
    void grade_class_d_face_moves(uint32_t aidx0) {
        printf("[G] class-D fabric face — reachable, and it MOVES\n");
        ck("adp_next_avail_index read 0 before any advertisement", aidx0, 0u);
        uint32_t aidx1 = dut->rootp->milan_datapath__DOT__pp_cd_adp_avail_index_w;
        for (int r = 0; r < 200 && aidx1 == aidx0; r++) {
            run_idle(2000);
            aidx1 = dut->rootp->milan_datapath__DOT__pp_cd_adp_avail_index_w;
        }
        ck_true("adp_next_avail_index CHANGED (the engine drives it)", aidx1 > aidx0,
                aidx1 > aidx0 ? "index advanced with the first ENTITY_AVAILABLE"
                              : "STILL 0 - the class-D net is not connected to the engine");
    }

    // ---- F. the ADP advertisement, DECODED at the MAC boundary -------------
    // A frame count is weak evidence. This rebuilds the whole 82-byte ADPDU
    // from the CSR identity group and compares it against the wire byte for
    // byte, so an engine that egressed a plausible-looking runt, or a control
    // lane that spliced a MAAP beat into it, fails here.
    void grade_adp_advertisement_is_byte_exact() {
        printf("[F] the ENTITY_AVAILABLE the processor emits, decoded byte-exact\n");
        const uint32_t talk_w = axi_read(A_ADP_TALK);
        const uint32_t list_w = axi_read(A_ADP_LIST);
        // ... and the capability word from the PACKAGE, not from the CSR
        // readback: it is pp_adp_pkg::ADP_ENTITY_CAPS_C that the engine
        // sends, the Makefile reads it out of that file, and nothing here
        // writes 0x614 at all (#398, #465).
        const uint32_t caps_w = PP_ADP_ENTITY_CAPS_C;
        const uint64_t gm = (static_cast<uint64_t>(axi_read(A_ADP_GMHI)) << 32)
                          | axi_read(A_ADP_GMLO);
        const uint8_t  dom = static_cast<uint8_t>(axi_read(A_ADP_GDOM) & 0xFF);

        std::vector<size_t> adp_idx;
        for (size_t i = 0; i < tx_frames.size(); i++)
            if (classify(tx_frames[i]) == FR_ADP) adp_idx.push_back(i);

        char det[128];
        snprintf(det, sizeof det, "%zu ADPDU(s) at the MAC boundary of %zu frames",
                 adp_idx.size(), tx_frames.size());
        ck_true("an ADP frame reached the MAC TX boundary", !adp_idx.empty(), det);

        if (!adp_idx.empty()) {
            const TxFrame& a = tx_frames[adp_idx.front()];
            ck("ADPDU is 82 octets on the wire", static_cast<uint32_t>(a.bytes.size()),
               kAdpduWireBytes);
            ck("ADPDU DA == 91:E0:F0:01:00:00",
               static_cast<uint32_t>(get_be(a.bytes, 0, 4)), 0x91E0F001u);
            ck("ADPDU EtherType 0x22F0 + subtype 0xFA",
               static_cast<uint32_t>(get_be(a.bytes, 12, 3)), 0x22F0FAu);
            ck("ADPDU sv=0 version=0 message_type=ENTITY_AVAILABLE",
               a.bytes.size() > 15 ? a.bytes[15] : 0xFFu, 0x00u);
            ck("ADPDU control_data_length == 56",
               static_cast<uint32_t>(((static_cast<unsigned>(a.bytes[16]) & 7) << 8) | a.bytes[17]), 56u);
            ck("ADPDU entity_id == the 0x604/0x608 pair",
               static_cast<uint32_t>(get_be(a.bytes, 18, 4)), static_cast<uint32_t>(TEST_EID >> 32));
            ck("ADPDU entity_id low half",
               static_cast<uint32_t>(get_be(a.bytes, 22, 4)), static_cast<uint32_t>(TEST_EID & 0xFFFFFFFFu));
            ck("ADPDU entity_model_id == the 0x60C/0x610 pair",
               static_cast<uint32_t>(get_be(a.bytes, 26, 4)), static_cast<uint32_t>(TEST_MODEL >> 32));
            // The advertised SHAPE against the same numbers milan_csr serves at
            // 0x618/0x61C over a different path. A shape that reaches one and
            // not the other is the 2026-07-27 silicon defect (a boot script
            // frozen at 1x1 while the 8x8 board advertised the wrong count).
            // This law used to be graded in milan_dp; the advertiser there is
            // the processor now and its cadence is unreachable at real-time
            // clocking, so the check lives HERE, where time is compressed.
            ck("ADPDU talker_stream_sources == 0x618",
               static_cast<uint32_t>(get_be(a.bytes, 38, 2)), talk_w & 0xFFFFu);
            ck("ADPDU talker_capabilities == 0x618",
               static_cast<uint32_t>(get_be(a.bytes, 40, 2)), talk_w >> 16);
            ck("ADPDU listener_stream_sinks == 0x61C",
               static_cast<uint32_t>(get_be(a.bytes, 42, 2)), list_w & 0xFFFFu);
            ck("ADPDU listener_capabilities == 0x61C",
               static_cast<uint32_t>(get_be(a.bytes, 44, 2)), list_w >> 16);

            // ...and now the WHOLE frame, byte for byte. valid_time (byte 16's
            // top five bits) is the engine's own constant rather than a CSR
            // field, so it is copied from the observed frame; available_index
            // (50..53) is the one moving field and is graded on its own below.
            uint8_t exp[kAdpduWireBytes];
            expected_adpdu(exp, talk_w, list_w, caps_w, gm, dom);
            exp[16] = static_cast<uint8_t>((a.bytes[16] & 0xF8) | ((56 >> 8) & 0x7));
            memcpy(exp + 50, &a.bytes[50], 4);
            long diffs = 0;
            int firstdiff = -1;
            for (size_t i = 0; i < kAdpduWireBytes && i < a.bytes.size(); i++)
                if (a.bytes[i] != exp[i]) {
                    diffs++;
                    if (firstdiff < 0) firstdiff = static_cast<int>(i);
                }
            char bdet[128];
            snprintf(bdet, sizeof bdet,
                     "%ld differing octet(s); first at wire byte %d", diffs, firstdiff);
            ck_true("ADPDU is byte-exact against the CSR identity group",
                    diffs == 0 && a.bytes.size() == kAdpduWireBytes, bdet);

            // available_index: strictly increasing across the advertisements
            // that egressed, and the class-D face agrees with the wire.
            long nonmono = 0;
            uint32_t prev = 0;
            bool first = true;
            for (size_t k : adp_idx) {
                const uint32_t ai = static_cast<uint32_t>(get_be(tx_frames[k].bytes, 50, 4));
                if (!first && ai <= prev) nonmono++;
                prev = ai; first = false;
            }
            ck("available_index strictly increases across ADPDUs",
               static_cast<uint32_t>(nonmono), 0u);
            ck_true("class-D available_index >= the last one on the wire",
                    dut->rootp->milan_datapath__DOT__pp_cd_adp_avail_index_w >= prev,
                    "the published index tracks the wire");
        }
    }

    // ---- H. the MAAP adapter REFUSES SAFELY (no block claimed yet) ---------
    // MAAP_CTRL.en is 0 out of reset, so KL_maap holds no block and the shim
    // can grant nothing. The processor must be told so — and told PROMPTLY —
    // rather than left with a stuck allocator-busy flag.
    void grade_maap_refuses_without_wedging() {
        printf("[H] maap adapter with NO allocator: refuse, never wedge\n");
        ck("KL_maap holds no block (MAAP_STAT1.addr_valid = 0)",
           (axi_read(A_MAAP_STAT1) >> 2) & 1u, 0u);
        MaapObs h0 = mo;
        uint8_t pf[128];
        size_t pn = build_probe_tx(pf, TEST_EID, 0);
        uint32_t rxf0 = axi_read(A_PP_DIAG) & 0xFF;
        inject_rx(pf, pn, 400);
        // T-ACMP-DA-RETRY is 100 ms, then a bounded source sweep.
        // A probe inside an attempted round cannot force another allocation.
        run_idle(kAcquisitionCycles);
        drain_maap_response();
        uint32_t rxf1 = axi_read(A_PP_DIAG) & 0xFF;
        long h_acc = mo.accepted - h0.accepted;
        long h_ans = mo.answered - h0.answered;
        long h_gr  = mo.granted  - h0.granted;
        ck_true("the processor ASKED and the shim ACCEPTED", h_acc > 0,
                h_acc ? "ALLOC_DA taken" : "no request seen - is a source enabled?");
        ck_true("every accepted request was ANSWERED", h_acc == h_ans,
                h_acc == h_ans ? "accepted == answered"
                               : "an accepted request went unanswered - allocator-busy STICKS");
        ck("and every answer refused (ok = 0)", static_cast<uint32_t>(h_gr), 0u);
        ck("the DA gate stayed SHUT (acmp_declaring = 0)",
           dut->rootp->milan_datapath__DOT__pp_cd_acmp_declaring_w & 1u, 0u);
        ck("the ACMP PROBE_TX still reached the processor", rxf1 - rxf0, 1u);
        bool okh = false;
        ck("the plane KEEPS SERVING (side port still answers 'KLPP')",
           sp_read(SP_SNAPSHOT + 0, &okh), 0x4B4C5050);
        // ...and the refusal is VISIBLE ON THE WIRE: a PROBE_TX against a source
        // that holds no destination address is answered TALKER_DEST_MAC_FAILED(3),
        // not SUCCESS. This is the honest answer, and it is the answer milan_dp
        // now records too (MAAP cannot reach ANNOUNCE at real-time clocking).
        int found = -1;
        for (size_t i = tx_frames.size(); i-- > 0; )
            if (classify(tx_frames[i]) == FR_ACMP
                && tx_frames[i].bytes.size() >= 18
                && (tx_frames[i].bytes[15] & 0xF) == 1) { found = static_cast<int>(i); break; }
        ck_true("a CONNECT_TX_RESPONSE came back", found >= 0,
                found >= 0 ? "response on the wire" : "no ACMP response egressed");
        if (found >= 0)
            ck("...with status TALKER_DEST_MAC_FAILED(3) — no DA to hand out",
               (tx_frames[found].bytes[16] >> 3) & 0x1F, 3u);
    }

    // ---- I. the MAAP adapter GRANTS, and the DA gate OPENS -----------------
    // Enable KL_maap and let it walk IDLE -> 3x PROBE -> ANNOUNCE. From here
    // on the FABRIC's own MAAP engine transmits too, which is what makes the
    // shared-lane section K possible at all.
    static constexpr int kAcquisitionCycles =
        100 * PP_MS_CYCLES + DECLARATION_OUTPUTS * (1024 + 64);

    void drain_maap_response() {
        for (int c = 0; c < 4 && mo.response_pending; ++c) step();
        ck("MAAP response finishes within four clocks", mo.response_pending, 0);
    }

    void grade_maap_grants_and_opens_the_da_gate() {
        printf("[I] maap adapter with a claimed block: grant + first probe\n");
        constexpr unsigned outputs = DECLARATION_OUTPUTS;
        ck("#403 declared output count", axi_read(A_ADP_TALK) & 0xffff, outputs);
        // Count from enable: grants during ANNOUNCE polling also count.
        const MaapObs i0 = mo;
        for (unsigned source = 0; source < outputs; ++source) {
            char label[96];
            snprintf(label, sizeof label, "#606 source %u startup allocation was refused", source);
            ck_true(label, i0.source_refusals[source] > 0, "no block was valid at acceptance");
        }
        axi_write(A_MAAP_CTRL, (outputs << 8) | 1);
        ck("#403 exact MAAP boot count readback", axi_read(A_MAAP_CTRL),
           (outputs << 8) | 1);
        bool announced = false;
        for (int r = 0; r < 200 && !announced; r++) {
            run_idle(2000);
            announced = ((axi_read(A_MAAP_STAT1) >> 2) & 1u) != 0;
        }
        ck_true("KL_maap reached ANNOUNCE (a block is claimed)", announced,
                announced ? "addr_valid asserted" : "TIMED OUT - check MAAP_CLK_HZ_P");
        const uint32_t maap_off = axi_read(A_MAAP_STAT0) & 0xFFFF;
        run_idle(kAcquisitionCycles);
        drain_maap_response();
        ck("every accepted request was ANSWERED", mo.answered - i0.answered,
           mo.accepted - i0.accepted);
        ck("every response has its accepted source", mo.unpaired_responses, 0);
        for (unsigned source = 0; source < outputs; ++source) {
            char label[128];
            snprintf(label, sizeof label, "#606 source %u auto-acquired before first probe", source);
            ck(label, mo.source_grants[source] - i0.source_grants[source], 1);
            const uint64_t expected_da = MAAP_POOL_BASE | ((maap_off + source) & 0xffff);
            snprintf(label, sizeof label, "[I] source %u grant equals MAAP base plus index", source);
            ck_true(label, mo.source_da[source] == expected_da, "accepted request identifies the response");
            grade_first_probe(source, expected_da);
        }
        ck("the per-source DA GATE is OPEN (acmp_declaring = 1)",
           dut->rootp->milan_datapath__DOT__pp_cd_acmp_declaring_w & 1u, 1u);
        ck_true("and it was held, not a one-cycle blip", mo.declaring_cycles > 100,
                mo.declaring_cycles > 100 ? "gate held" : "gate did not hold");
    }

    // #606: refused startup, late real MAAP claim, then one acquisition bound.
    // The first query must succeed; no second query repairs the observation.
    void grade_first_probe(unsigned source, uint64_t expected_da) {
        uint8_t frame[128];
        const size_t frames_before = tx_frames.size();
        const long grants_before = mo.source_grants[source];
        const size_t bytes = build_probe_tx(frame, TEST_EID, source);
        inject_rx(frame, bytes, 400);
        run_idle(8000);
        int found = -1;
        for (size_t i = frames_before; i < tx_frames.size(); ++i) {
            const auto& b = tx_frames[i].bytes;
            if (classify(tx_frames[i]) == FR_ACMP && b.size() >= 70
                && (b[15] & 15) == 1 && get_be(b, 50, 2) == source)
                found = static_cast<int>(i);
        }
        ck_true("#606 first probe response arrived", found >= 0, "bounded command service");
        if (found < 0) return;
        const auto& b = tx_frames[found].bytes;
        ck("#606 first probe after acquisition bound succeeds", (b[16] >> 3) & 31, 0);
        ck_true("#606 first probe names the source SID",
                get_be(b, 18, 8) == (0x0200000000010000ULL | source), "station MAC and source UID");
        ck_true("#606 first probe names the acquired destination",
                get_be(b, 54, 6) == expected_da, "real MAAP base plus source");
        ck("#606 first probe names the configured VID", get_be(b, 66, 2), DECLARATION_VID);
        ck("#606 first probe needs no new allocation", mo.source_grants[source], grants_before);
        printf("FIRST_PROBE source=%u status=%u DA=%012llx\n", source,
               (b[16] >> 3) & 31, static_cast<unsigned long long>(get_be(b, 54, 6)));
    }

    // #608 uses the product CRF framer and Table 5.4 counter wiring.
    // Audio and axis have equal clocks here: 512 * 96 clocks per PDU.
    // Protocol milliseconds remain compressed to PP_MS_CYCLES clocks.
    static constexpr int kCrfPeriodCycles = 512 * 96;
    static constexpr uint64_t kCrfSid = 0x0200000000010001ULL;

    uint32_t processor_ms() const {
        return dut->rootp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__u_pp__DOT__now_ms_w;
    }

    uint32_t own_leaveall_deadline_ms() const {
        return dut->rootp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__u_pp__DOT__u_srp__DOT__cad_dl_r[3];
    }

    unsigned crf_stream_stops() const {
#if DECLARATION_OUTPUTS == 2
        return dut->rootp->milan_datapath__DOT__talker_diag__DOT__stop_r[1];
#else
        return 0;
#endif
    }

    bool crf_frame(const TxFrame& frame) {
        const auto& b = frame.bytes;
        return frame.end_cycle != 0 && b.size() >= 46
            && get_be(b, 12, 2) == 0x8100 && get_be(b, 16, 2) == 0x22f0
            && b[18] == 4 && b[21] == 1 && get_be(b, 22, 8) == kCrfSid
            && get_be(b, 34, 2) == 8 && get_be(b, 36, 2) == 96;
    }

    size_t crf_frame_count() {
        size_t count = 0;
        for (const auto& frame : tx_frames) if (crf_frame(frame)) ++count;
        return count;
    }

    void crf_listener(int event) {
        uint8_t frame[64];
        const size_t bytes = build_msrp_listener(frame, kCrfSid, event, 2);
        inject_rx(frame, bytes, 400);
    }

    void crf_probe() {
        uint8_t frame[128];
        const size_t bytes = build_probe_tx(frame, TEST_EID, 1);
        inject_rx(frame, bytes, 400);
        run_idle(kAcquisitionCycles);
    }

    void crf_start_and_measure() {
        crf_listener(0); // New / Ready, through the real byte-stream decoder.
        const size_t before = crf_frame_count();
        const size_t at = tx_frames.size();
        run_idle(3 * kCrfPeriodCycles);
        ck_true("#608 CRF actually transmits before withdrawal",
                crf_frame_count() >= before + 2, "at least two complete tagged CRF PDUs");
        ck("#608 CRF licence is active", (axi_read(0x750) >> 7) & 1u, 1);
        uint64_t previous = 0;
        unsigned periods = 0;
        for (size_t i = at; i < tx_frames.size(); ++i) {
            const auto& frame = tx_frames[i];
            if (!crf_frame(frame)) continue;
            if (previous && frame.end_cycle - previous == kCrfPeriodCycles) ++periods;
            previous = frame.end_cycle;
        }
        ck_true("#608 observed CRF cadence equals one PDU period", periods > 0,
                "independent 512 * 96 audio-clock cadence");
    }

    void crf_withdraw_and_grade(const char* phase) {
        const unsigned stops = crf_stream_stops();
        const uint64_t withdrawal_cycle = cycle_count;
        const size_t at = tx_frames.size();
        crf_listener(5); // Lv while IN: Milan 4.2.7.2.2, not the LV policy.
        while (cycle_count < withdrawal_cycle + kCrfPeriodCycles) step();
        ck("#608 withdrawal closes the CRF licence within one PDU",
           dut->rootp->milan_datapath__DOT__crft_emit_en_w, 0);
        ck("#608 STREAM_STOP counts this withdrawal exactly once", crf_stream_stops(), stops + 1);
        run_idle(2000 * PP_MS_CYCLES);
        unsigned late_frames = 0;
        unsigned tail_frames = 0;
        for (size_t i = at; i < tx_frames.size(); ++i) {
            if (!crf_frame(tx_frames[i])) continue;
            if (tx_frames[i].end_cycle > withdrawal_cycle + kCrfPeriodCycles) ++late_frames;
            else ++tail_frames;
        }
        ck("#608 no CRF frame after the one-PDU withdrawal bound", late_frames, 0);
        ck_true("#608 at most one in-flight PDU completes", tail_frames <= 1,
                "a started PDU may drain without truncation");
        ck("#608 hold creates no duplicate STREAM_STOP", crf_stream_stops(), stops + 1);
        printf("CRF_STOP phase=%s withdrawal_cycle=%llu period_cycles=%d "
               "late_frames=%u tail_frames=%u stop_before=%u stop_after=%u\n",
               phase, static_cast<unsigned long long>(withdrawal_cycle), kCrfPeriodCycles,
               late_frames, tail_frames, stops, crf_stream_stops());
    }

    void crf_wait_for_expiry_window() {
        // Anchor the stimulus to the real timer deadline, never to LV entry.
        // Refresh while waiting so an unrelated LeaveTime cannot stop the stream.
        const uint32_t deadline = own_leaveall_deadline_ms();
        ck_true("#608 own LeaveAll deadline is still ahead",
                deadline > processor_ms() + 500, "deadline captured before its timer fires");
        for (int poll = 0; poll < 30 && processor_ms() + 1000 < deadline; ++poll) {
            crf_listener(1); // JoinIn / Ready
            crf_probe();
            run_idle(500 * PP_MS_CYCLES);
        }
        crf_listener(1);
        const uint32_t target = deadline + 1;
        for (int c = 0; c < 1100 * PP_MS_CYCLES && processor_ms() < target; ++c) step();
        ck("#608 expiry-window stimulus reaches deadline + 1 ms", processor_ms(), target);
        const unsigned registrar =
            (dut->rootp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__u_pp__DOT__u_srp__DOT__u_talker__DOT__reg_r >> 2) & 3;
        ck("#608 timer expiry preserves IN until own transmit action", registrar, 1);
        printf("CRF_STOP own_deadline_ms=%u withdrawal_ms=%u registrar=%u\n",
               deadline, processor_ms(), registrar);
    }

    void grade_crf_stop_regression() {
#if DECLARATION_OUTPUTS == 2
        printf("[CRF_STOP] #608 IN withdrawal, own LeaveAll expiry and restart\n");
        pending = PendingObs{};
        mem_busy = false;
        rm_wpend = false;
        build_desc_image();
        do_reset();
        mo = MaapObs{};
        tx_frames.clear();
        tx_open = false;
        provision_the_identity_before_enable();
        enable_the_entity_and_read_the_class_d_baseline();
        axi_write(A_MAAP_CTRL, (2u << 8) | 1u);
        bool claimed = false;
        for (int i = 0; i < 200 && !claimed; ++i) {
            run_idle(2000);
            claimed = (axi_read(A_MAAP_STAT1) & 4u) != 0;
        }
        ck("#608 real MAAP block claimed", claimed, 1);
        // Two setup probes let the old pin acquire too. This isolates #608
        // from #606; the graded event is the later Listener withdrawal.
        crf_probe();
        crf_probe();
        axi_write(0x680, 3); // lwSRP enabled with talker policing
        axi_write(0x654, DECLARATION_VID << 16); // AAF bypass is off
        axi_write(0x750, 1); // CRF enable, real licence still required
        ck("#608 no Listener means no CRF licence", (axi_read(0x750) >> 7) & 1u, 0);
        crf_start_and_measure();
        crf_withdraw_and_grade("ordinary-IN");
        crf_start_and_measure();
        crf_wait_for_expiry_window();
        crf_withdraw_and_grade("own-expiry-before-transmit");
        crf_start_and_measure();
        crf_withdraw_and_grade("reconnected-IN");
        ck("#608 three withdrawals count three stops", crf_stream_stops(), 3);
#else
        ck_true("#608 requires the CRF-output fixture", false, "use run-crf");
#endif
    }

    void grade_maap_output_boundaries() {
        constexpr unsigned outputs = DECLARATION_OUTPUTS;
        const unsigned base = axi_read(A_MAAP_STAT0) & 0xffff;
        uint8_t frame[128];
        // The first valid probe may initiate asynchronous allocation; the
        // second must return the held address. The invalid source never asks.
        for (unsigned uid : {outputs - 1, outputs}) {
            const MaapObs before = mo;
            int status = -1;
            uint64_t da = 0;
            for (int attempt = 0; attempt < 2; ++attempt) {
                const size_t start = tx_frames.size();
                const size_t size = build_probe_tx(frame, TEST_EID, uid);
                inject_rx(frame, size, 400);
                run_idle(8000);
                for (size_t i = start; i < tx_frames.size(); ++i) {
                    const auto& b = tx_frames[i].bytes;
                    if (classify(tx_frames[i]) == FR_ACMP && b.size() >= 70
                        && (b[15] & 15) == 1 && get_be(b, 50, 2) == uid) {
                        status = (b[16] >> 3) & 31;
                        da = get_be(b, 54, 6);
                    }
                }
            }
            ck("#403 boundary ACMP response status", status,
               uid < outputs ? 0 : 2);
            if (uid < outputs) {
                ck_true("#403 highest valid source gets base + index",
                        da == (MAAP_POOL_BASE | ((base + uid) & 0xffff)),
                        "wire destination checked against allocator base");
            } else {
                ck("#403 first invalid source makes no allocator request",
                   mo.accepted - before.accepted, 0);
            }
        }
    }

    // ---- L. THE DEVICE ANSWERS AECP ---------------------------------------
    // "No AECP" was true of the first substitution build and is DEAD as a
    // premise: the processor carries a µCPU (KL_aecp_ucpu) running the
    // hdl/aecp/ucode image against KL_aecp_desc_store, and the entity model
    // it serves lives in the integrator's memory behind the nine desc_mem
    // ports this harness now backs.
    //
    // EVERY CHECK BELOW DECODES THE RESPONSE FRAME. A counter that moved
    // cannot tell a conformant AECPDU from a runt, and this is exactly the
    // place where the difference matters: a controller (Hive, la_avdecc)
    // enumerates by READ_DESCRIPTOR and gives up on the first malformed or
    // missing answer.
    //
    // The wire layout being graded (IEEE 1722.1-2021 9.2.1 + F06.14's
    // offset-from-@12 control_data_length):
    //   14        Ethernet, DA = the requester's SA, SA = the station MAC
    //   +0  0xFB  subtype AECP
    //   +1        sv/version/message_type — the COMMAND's type + 1
    //   +2..3     status[4:0] then control_data_length[10:0] = 12 + payload
    //   +4..11    target_entity_id  = ours
    //   +12..19   controller_entity_id = the command's, echoed
    //   +20..21   sequence_id, echoed
    //   +22..23   u=0 + command_type, echoed
    //   +24..     payload
    void grade_the_device_answers_aecp() {
        printf("[L] AECP: the device ANSWERS — decoded, not counted\n");
        grade_read_descriptor_hit();
        grade_read_descriptor_index_stride();
        grade_read_descriptor_locate_miss(
            "L3", "L3 READ_DESCRIPTOR(index beyond the count) was ANSWERED",
            DTY_IDX_MISS_C, 0x0103);
        grade_read_descriptor_locate_miss(
            "L3t", "L3t READ_DESCRIPTOR(absent type) was ANSWERED",
            DTY_ABSENT_C, 0x0113);
        grade_read_descriptor_bad_configuration();
        grade_unassigned_opcode_echoes();
        grade_get_counters_for_a_live_sink();
        grade_get_counters_for_an_absent_sink();
        grade_padded_get_counters_ignores_the_tail();
        grade_get_counters_for_an_unsupported_type();
        grade_get_audio_map_from_the_render_ram();
        grade_get_audio_map_page_rule();
        grade_get_audio_map_absent_port();
        grade_get_audio_map_output_port();
        grade_identify_notification_as_command();
        grade_silent_refusal_leaves_the_plane_serving();
        grade_acquire_entity_is_refused();
    }

    // helper: the newest AECP frame at the MAC boundary past `from`
    int last_aecp(size_t from) {
        for (size_t i = tx_frames.size(); i-- > from; )
            if (classify(tx_frames[i]) == FR_AECP) return static_cast<int>(i);
        return -1;
    }

    // helper: the fields every response shares, graded once per case
    void grade_common(const std::vector<uint8_t>& b, const char* tag,
                      uint16_t opcode, uint16_t seq, uint8_t mt) {
        char w[96];
        snprintf(w, sizeof w, "%s: message_type = command + 1", tag);
        ck(w, b[15] & 0x0F, mt);
        snprintf(w, sizeof w, "%s: sv/version nibble is zero", tag);
        ck(w, (b[15] >> 4) & 0x0F, 0u);
        snprintf(w, sizeof w, "%s: target_entity_id is OURS", tag);
        ck(w, static_cast<uint32_t>(get_be(b, 18, 4)), static_cast<uint32_t>(TEST_EID >> 32));
        snprintf(w, sizeof w, "%s: controller_entity_id echoed", tag);
        ck(w, static_cast<uint32_t>(get_be(b, 26, 4)), static_cast<uint32_t>(CTLR_EID >> 32));
        snprintf(w, sizeof w, "%s: sequence_id echoed", tag);
        ck(w, static_cast<uint32_t>(get_be(b, 34, 2)), seq);
        snprintf(w, sizeof w, "%s: command_type echoed, u = 0", tag);
        ck(w, static_cast<uint32_t>(get_be(b, 36, 2)), opcode);
        snprintf(w, sizeof w, "%s: unicast back to the requester", tag);
        ck(w, static_cast<uint32_t>(get_be(b, 0, 4)),
           static_cast<uint32_t>((CTLR_MAC[0] << 24) | (CTLR_MAC[1] << 16)
                      | (CTLR_MAC[2] << 8) | CTLR_MAC[3]));
        snprintf(w, sizeof w, "%s: source address is the station MAC", tag);
        ck(w, static_cast<uint32_t>(get_be(b, 6, 4)),
           static_cast<uint32_t>((STA_MAC[0] << 24) | (STA_MAC[1] << 16)
                      | (STA_MAC[2] << 8) | STA_MAC[3]));
    }

    // helper: cdl vs the frame's real length, the malformed-frame trap
    void grade_len(const std::vector<uint8_t>& b, const char* tag,
                   size_t pld) {
        char w[96];
        size_t want = 38 + pld;
        if (want < 60) want = 60;
        snprintf(w, sizeof w, "%s: control_data_length = 12 + payload", tag);
        ck(w, static_cast<uint32_t>(((static_cast<unsigned>(b[16]) & 7) << 8) | b[17]),
           static_cast<uint32_t>(12 + pld));
        snprintf(w, sizeof w, "%s: frame length matches (60-octet min)", tag);
        ck(w, static_cast<uint32_t>(b.size()), static_cast<uint32_t>(want));
    }

    // --- L1. READ_DESCRIPTOR that HITS: SUCCESS + the descriptor -------
    // The store must have validated the image out of reset (magic +
    // layout version + checksum) and walked the index map, or this comes
    // back NO_SUCH_DESCRIPTOR — which is why mem_reqs is graded too: a
    // model that never got asked is a model that proved nothing.
    void grade_read_descriptor_hit() {
        uint8_t cf[128];
        size_t  cn = 0;
        ck_true("the store FETCHED from descriptor memory", mem_reqs > 0,
                mem_reqs ? "bursts served" : "no memory request ever issued");
        // ...and it ACCEPTED the image. protocol_processor_top publishes the
        // store's verdict in snapshot word 34:
        //   [0] img_valid, [4:1] fault (1 magic, 2 version, 3 checksum,
        //   4 n_entries, 5 n_names, 6 desc_max_len, 7 mem err, 8 timeout),
        //   [9:5] the last response's status, [20:10] its AECPDU length.
        // Reading it here means a rejected image is diagnosed rather than
        // showing up only as an unexplained BAD_ARGUMENTS three checks later.
        {
            bool spok = false;
            const uint32_t w34 = sp_read(SP_SNAPSHOT + 34, &spok);
            printf("  [i]    desc-store word34 = 0x%08X (%ld burst(s))\n",
                   w34, mem_reqs);
            ck("the descriptor image VALIDATED (magic+version+checksum)",
               w34 & 1u, 1u);
            ck("...with no header fault", (w34 >> 1) & 0xFu, 0u);
        }
        {
            size_t at = tx_frames.size();
            cn = build_read_desc(cf, 0, DTY_ENTITY_C, 0, 0x0101);
            inject_rx(cf, cn, 400);
            run_idle(20000);
            int k = last_aecp(at);
            ck_true("L1 READ_DESCRIPTOR(ENTITY,0) was ANSWERED", k >= 0,
                    k >= 0 ? "an AECPDU egressed" : "SILENCE - no response frame");
            if (k >= 0) {
                const std::vector<uint8_t>& b = tx_frames[k].bytes;
                grade_common(b, "L1", 0x0004, 0x0101, 1);
                grade_len(b, "L1", 4 + ENT_LEN_C);
                ck("L1: status SUCCESS(0)", (b[16] >> 3) & 0x1F, 0u);
                ck("L1: configuration_index @24 echoed",
                   static_cast<uint32_t>(get_be(b, 38, 2)), 0u);
                ck("L1: reserved @26 is zero", static_cast<uint32_t>(get_be(b, 40, 2)), 0u);
                // the descriptor itself, byte for byte against the image
                auto want = desc_bytes(DTY_ENTITY_C, 0);
                long bad = 0;
                for (size_t i = 0; i < want.size(); i++)
                    if (42 + i >= b.size() || b[42 + i] != want[i]) bad++;
                ck("L1: the DESCRIPTOR bytes @28 are the image's, exactly",
                   static_cast<uint32_t>(bad), 0u);
            }
        }
    }

    // --- L2. the SAME type at index 1: proves the stride arithmetic ----
    void grade_read_descriptor_index_stride() {
        uint8_t cf[128];
        size_t  cn = 0;
        size_t at = tx_frames.size();
        cn = build_read_desc(cf, 0, DTY_CONFIG_C, 1, 0x0102);
        inject_rx(cf, cn, 400);
        run_idle(20000);
        int k = last_aecp(at);
        ck_true("L2 READ_DESCRIPTOR(CONFIGURATION,1) was ANSWERED", k >= 0,
                k >= 0 ? "an AECPDU egressed" : "SILENCE");
        if (k >= 0) {
            const std::vector<uint8_t>& b = tx_frames[k].bytes;
            grade_len(b, "L2", 4 + CFG_LEN_C);
            ck("L2: status SUCCESS(0)", (b[16] >> 3) & 0x1F, 0u);
            auto want = desc_bytes(DTY_CONFIG_C, 1);
            long bad = 0;
            for (size_t i = 0; i < want.size(); i++)
                if (42 + i >= b.size() || b[42 + i] != want[i]) bad++;
            ck("L2: index 1 served at elem_off + 1*elem_stride",
               static_cast<uint32_t>(bad), 0u);
            ck("L2: ...and it is NOT index 0's descriptor",
               static_cast<uint32_t>(get_be(b, 44, 2)), 1u);   // descriptor_index field
        }
    }

    // --- L3, L3t. a locate MISS: NO_SUCH_DESCRIPTOR + the §7.4.5 stub --
    // Two different branches of the table walk, one probe each: [L3] names
    // a type the index map carries with an index beyond its count, [L3t]
    // a type no entry matches. The type AND the index are both NON-ZERO on
    // purpose: a stub check against {0, 0} would be satisfied by the zero
    // padding of a frame that never wrote a stub at all.
    void grade_read_descriptor_locate_miss(const char* tag,
                                           const char* answered,
                                           uint16_t dtype, uint16_t seq) {
        uint8_t cf[128];
        size_t  cn = 0;
        size_t at = tx_frames.size();
        cn = build_read_desc(cf, 0, dtype, 7, seq);
        inject_rx(cf, cn, 400);
        run_idle(20000);
        int k = last_aecp(at);
        ck_true(answered, k >= 0,
                k >= 0 ? "an AECPDU egressed" : "SILENCE");
        if (k >= 0) {
            const std::vector<uint8_t>& b = tx_frames[k].bytes;
            char w[96];
            grade_common(b, tag, 0x0004, seq, 1);
            grade_len(b, tag, 8);           // cfg + reserved + the 4 B stub
            snprintf(w, sizeof w, "%s: status NO_SUCH_DESCRIPTOR(2)", tag);
            ck(w, (b[16] >> 3) & 0x1F, 2u);
            snprintf(w, sizeof w,
                     "%s: the IEEE 7.4.5 stub names the descriptor_type", tag);
            ck(w, static_cast<uint32_t>(get_be(b, 42, 2)), dtype);
            snprintf(w, sizeof w, "%s: ...and the descriptor_index", tag);
            ck(w, static_cast<uint32_t>(get_be(b, 44, 2)), 7u);
        }
    }

    // --- L4. a bad configuration_index: BAD_ARGUMENTS, not a miss ------
    // The µprogram range-checks against configurations_count out of the
    // store's region 0xD before it ever locates, so the two failures stay
    // distinguishable — which is what a controller needs to tell "wrong
    // configuration" from "no such descriptor".
    void grade_read_descriptor_bad_configuration() {
        uint8_t cf[128];
        size_t  cn = 0;
        size_t at = tx_frames.size();
        // again a non-zero {type, index}, and a type that EXISTS in the
        // image: the only thing wrong with this command is the
        // configuration index, so a BAD_ARGUMENTS here cannot be a
        // mislabelled locate miss.
        cn = build_read_desc(cf, 5, DTY_CONFIG_C, 1, 0x0104);
        inject_rx(cf, cn, 400);
        run_idle(20000);
        int k = last_aecp(at);
        ck_true("L4 READ_DESCRIPTOR(bad config) was ANSWERED", k >= 0,
                k >= 0 ? "an AECPDU egressed" : "SILENCE");
        if (k >= 0) {
            const std::vector<uint8_t>& b = tx_frames[k].bytes;
            grade_len(b, "L4", 8);
            ck("L4: status BAD_ARGUMENTS(7), NOT NO_SUCH_DESCRIPTOR",
               (b[16] >> 3) & 0x1F, 7u);
            ck("L4: the stub still names the type", static_cast<uint32_t>(get_be(b, 42, 2)),
               DTY_CONFIG_C);
            ck("L4: ...and the index", static_cast<uint32_t>(get_be(b, 44, 2)), 1u);
            ck("L4: configuration_index @24 is the BAD one, echoed",
               static_cast<uint32_t>(get_be(b, 38, 2)), 5u);
        }
    }

    // --- L5. an unimplemented opcode: a CONFORMANT NOT_IMPLEMENTED -----
    // IEEE 1722.1 9.3.5.3.3 / F06.14 "echo command": the command comes
    // back with message_type + 1, status NOT_IMPLEMENTED, its OWN payload
    // copied through and its own length declared. Never silence, never a
    // malformed frame.
    //
    // THE OPCODE IS UNASSIGNED ON PURPOSE. This arm used to send 0x0029
    // GET_COUNTERS, under a comment calling it "a Milan-mandatory opcode
    // this build does not serve". The processor now serves it for real
    // (L5b below), and these four checks went red the moment it did: an
    // exemplar chosen because a feature was MISSING expires when the
    // feature lands, and it expires as a test failure rather than as a
    // note. 0x7FFE is outside 1722.1-2021 Table 7-140's assigned range,
    // so nothing can ever implement it and this arm grades the echo law
    // itself for as long as the law stands.
    void grade_unassigned_opcode_echoes() {
        uint8_t cf[128];
        size_t  cn = 0;
        uint8_t pl[8] = {
            0x00, 0x05, 0x00, 0x00, 0xDE, 0xAD, 0xBE, 0xEF};
        size_t at = tx_frames.size();
        cn = build_aecp(cf, 0, TEST_EID, 0x7FFE, 0x0105, pl, sizeof pl);
        inject_rx(cf, cn, 400);
        run_idle(20000);
        int k = last_aecp(at);
        ck_true("L5 an unassigned opcode was ANSWERED, not dropped",
                k >= 0, k >= 0 ? "an AECPDU egressed"
                               : "SILENCE - an unimplemented opcode must ECHO");
        if (k >= 0) {
            const std::vector<uint8_t>& b = tx_frames[k].bytes;
            grade_common(b, "L5", 0x7FFE, 0x0105, 1);
            grade_len(b, "L5", sizeof pl);
            ck("L5: status NOT_IMPLEMENTED(1)", (b[16] >> 3) & 0x1F, 1u);
            long bad = 0;
            for (size_t i = 0; i < sizeof pl; i++)
                if (38 + i >= b.size() || b[38 + i] != pl[i]) bad++;
            ck("L5: the command's payload is ECHOED back", static_cast<uint32_t>(bad), 0u);
        }
    }

    // --- L5b. GET_COUNTERS answered for real, through the wired face ---
    // IEEE 1722.1-2021 7.4.42.2 response payload: descriptor_type @0,
    // descriptor_index @2, counters_valid @4, then THIRTY-TWO quadlets of
    // counters_block @8. Payload byte 0 is frame byte 38, so the mask is
    // at 42 and the block runs 46..173.
    //
    // WHAT THIS SECTION IS FOR. The processor lays the block out; THIS
    // repository decides what the numbers mean, by driving ctr_data_i
    // from KL_avtp_rx_monitor_ctx (milan_datapath's Table 7-157 mux).
    // Those six ports were briefly left unconnected, on the reasoning
    // that an unwired face answers zero with an empty mask and is
    // therefore safe. It is not available as a choice here - this suite
    // is warnings-are-errors, so six unconnected pins are six fatal
    // PINMISSING - and the checks below exist so the WIRING is graded and
    // not just the elaboration.
    static constexpr size_t CTR_PLD_C = 2 + 2 + 4 + 128;     // 136, 7.4.42.2
    void grade_get_counters_for_a_live_sink() {
        uint8_t cf[128];
        size_t  cn = 0;
        // descriptor_type STREAM_INPUT (Table 7-4 0x0005), index 0: the
        // one sink this 1x1 shape elaborates.
        uint8_t pl[4] = {
            0x00, 0x05, 0x00, 0x00};
        size_t at = tx_frames.size();
        cn = build_aecp(cf, 0, TEST_EID, 0x0029, 0x0130, pl, sizeof pl);
        inject_rx(cf, cn, 400);
        run_idle(20000);
        int k = last_aecp(at);
        ck_true("L5b GET_COUNTERS(STREAM_INPUT 0) was ANSWERED", k >= 0,
                k >= 0 ? "an AECPDU egressed" : "SILENCE");
        if (k >= 0) {
            const std::vector<uint8_t>& b = tx_frames[k].bytes;
            grade_common(b, "L5b", 0x0029, 0x0130, 1);
            grade_len(b, "L5b", CTR_PLD_C);
            ck("L5b: status SUCCESS(0), not NOT_IMPLEMENTED",
               (b[16] >> 3) & 0x1F, 0u);
            ck("L5b: descriptor_type echoed @0", static_cast<uint32_t>(get_be(b, 38, 2)),
               0x0005u);
            ck("L5b: descriptor_index echoed @2",
               static_cast<uint32_t>(get_be(b, 40, 2)), 0u);
            // 0xFFF = quadlets 0..11, every counter Table 7-157 defines
            // for a STREAM_INPUT before the reserved span at offset 48.
            // Table 7-156 numbers MEDIA_LOCKED bit #31 at offset 0 and
            // TIMESTAMP_VALID bit #25 at offset 24, so the mask bit for
            // quadlet n is bit n of a conventional LSB-0 word.
            ck("L5b: counters_valid @4 is the twelve we keep (0xFFF)",
               static_cast<uint32_t>(get_be(b, 42, 4)), 0x0000'0FFFu);
            // Table 7-157 reserves offsets 48..92 and gives 96.. to the
            // ENTITY_SPECIFIC set. This build claims none of them, and a
            // claimed-zero is the lie this face exists to prevent, so
            // they must be BOTH unclaimed in the mask and zero in the
            // block. The mask check above covers the first half.
            long dirty = 0;
            for (int q = 12; q < 32; q++)
                if (get_be(b, 46 + 4 * static_cast<size_t>(q), 4) != 0) dirty++;
            ck("L5b: the unclaimed quadlets 12..31 are zero",
               static_cast<uint32_t>(dirty), 0u);
            ck_true("L5b: the block is a full 32 quadlets",
                    b.size() == 46 + 128, "the frame ends at 174");
        }
    }

    // THE WRONG-OBJECT ANSWER, upgraded by the counters strictness
    // round: the engine's store locate now refuses an index the
    // image lacks with NO_SUCH_DESCRIPTOR (Table 7-141: "A
    // descriptor with the descriptor_type and descriptor_index
    // specified does not exist") while still carrying the fixed
    // 7.4.42.2 body, all zero. The fabric's clamp-guard on the face
    // stays as the second line of defense - a full mask over sink
    // 0's numbers remains the failure this block exists to catch.
    void grade_get_counters_for_an_absent_sink() {
        uint8_t cf[128];
        size_t  cn = 0;
        uint8_t pl[4] = {
            0x00, 0x05, 0x00, 0x09};   // STREAM_INPUT 9
        size_t at = tx_frames.size();
        cn = build_aecp(cf, 0, TEST_EID, 0x0029, 0x0131, pl, sizeof pl);
        inject_rx(cf, cn, 400);
        run_idle(20000);
        int k = last_aecp(at);
        ck_true("L5c GET_COUNTERS(STREAM_INPUT 9) was ANSWERED", k >= 0,
                k >= 0 ? "an AECPDU egressed" : "SILENCE");
        if (k >= 0) {
            const std::vector<uint8_t>& b = tx_frames[k].bytes;
            grade_len(b, "L5c", CTR_PLD_C);
            ck("L5c: status NO_SUCH_DESCRIPTOR(2) - the image rules",
               static_cast<uint32_t>((b[16] >> 3) & 0x1F), 2u);
            ck("L5c: descriptor_index 9 echoed, not clamped to 0",
               static_cast<uint32_t>(get_be(b, 40, 2)), 9u);
            ck("L5c: counters_valid is EMPTY - no such sink here",
               static_cast<uint32_t>(get_be(b, 42, 4)), 0u);
            long dirty = 0;
            for (int q = 0; q < 32; q++)
                if (get_be(b, 46 + 4 * static_cast<size_t>(q), 4) != 0) dirty++;
            ck("L5c: ...and the block is all zeros, not sink 0's numbers",
               static_cast<uint32_t>(dirty), 0u);
        }
    }

    // THE PADDED-COMMAND GUARD, and it is the engine's, not this
    // repository's. KL_aecp_engine walks the AECPDU into ONE pair of
    // registers for two incompatible payload shapes: 7.4.42.1 puts
    // GET_COUNTERS' {descriptor_type, descriptor_index} at @24 and
    // @26 and stops, while 7.4.5.1 puts READ_DESCRIPTOR's at @28 and
    // @30. Walk arms 6..9 therefore carry `if (!ctrs_r)`, under a
    // comment that says guarding both directions matters.
    //
    // Nothing exercised it. A GET_COUNTERS whose payload stops at
    // four octets never reaches @28, so the guard could be deleted
    // with every suite still green. This command is eight octets and
    // its tail is shaped like a READ_DESCRIPTOR for a DIFFERENT
    // object: without the guard the engine would answer about ENTITY
    // 9 while the controller asked about Stream Input 0, and the mask
    // would collapse to empty on the way past.
    void grade_padded_get_counters_ignores_the_tail() {
        uint8_t cf[128];
        size_t  cn = 0;
        uint8_t pl[8] = {0x00, 0x05,   // @24 descriptor_type STREAM_INPUT
                         0x00, 0x00,   // @26 descriptor_index 0
                         0x00, 0x00,   // @28 = READ_DESCRIPTOR's type
                         0x00, 0x09};  // @30 = READ_DESCRIPTOR's index
        size_t at = tx_frames.size();
        cn = build_aecp(cf, 0, TEST_EID, 0x0029, 0x0133, pl, sizeof pl);
        inject_rx(cf, cn, 400);
        run_idle(20000);
        int k = last_aecp(at);
        ck_true("L5e a PADDED GET_COUNTERS was ANSWERED", k >= 0,
                k >= 0 ? "an AECPDU egressed" : "SILENCE");
        if (k >= 0) {
            const std::vector<uint8_t>& b = tx_frames[k].bytes;
            grade_len(b, "L5e", CTR_PLD_C);
            ck("L5e: the type is @24's, NOT the padding at @28",
               static_cast<uint32_t>(get_be(b, 38, 2)), 0x0005u);
            ck("L5e: the index is @26's, NOT the padding at @30",
               static_cast<uint32_t>(get_be(b, 40, 2)), 0u);
            ck("L5e: ...so the mask is still Stream Input 0's",
               static_cast<uint32_t>(get_be(b, 42, 4)), 0x0000'0FFFu);
        }
    }

    // THE WRONG-TYPE ANSWER, re-sized by the r49a bench round:
    // ENTITY counters are Table 7-155's ENTITY_SPECIFIC_1..8, this
    // build keeps none, and the refusal is Table 7-141's
    // NOT_SUPPORTED carried in the FULL fixed 7.4.42.2 body (zero
    // mask, zero block, cdl 148) - la_avdecc's checkResponsePayload
    // reflects ONLY NOT_IMPLEMENTED at command length and sizes
    // every other non-success answer against the response form; the
    // old 4-byte echo here was exactly its "Incorrect payload size"
    // complaint on the wire.
    void grade_get_counters_for_an_unsupported_type() {
        uint8_t cf[128];
        size_t  cn = 0;
        uint8_t pl[4] = {
            0x00, 0x00, 0x00, 0x00};   // ENTITY 0
        size_t at = tx_frames.size();
        cn = build_aecp(cf, 0, TEST_EID, 0x0029, 0x0132, pl, sizeof pl);
        inject_rx(cf, cn, 400);
        run_idle(20000);
        int k = last_aecp(at);
        ck_true("L5d GET_COUNTERS(ENTITY) was ANSWERED", k >= 0,
                k >= 0 ? "an AECPDU egressed" : "SILENCE");
        if (k >= 0) {
            const std::vector<uint8_t>& b = tx_frames[k].bytes;
            grade_len(b, "L5d", CTR_PLD_C);
            ck("L5d: status NOT_SUPPORTED(11) - no ENTITY counters here",
               static_cast<uint32_t>((b[16] >> 3) & 0x1F), 11u);
            ck("L5d: descriptor_type ENTITY echoed",
               static_cast<uint32_t>(get_be(b, 38, 2)), 0u);
            ck("L5d: counters_valid ZERO in the full body",
               static_cast<uint32_t>(get_be(b, 42, 4)), 0u);
            long dirty = 0;
            for (int q = 0; q < 32; q++)
                if (get_be(b, 46 + 4 * static_cast<size_t>(q), 4) != 0) dirty++;
            ck("L5d: ...and the block is all zeros", static_cast<uint32_t>(dirty), 0u);
        }
    }

    // --- L5e. GET_AUDIO_MAP answered for real, from the RENDER MAP RAM -
    // IEEE 1722.1-2021 7.4.44.2 response payload: descriptor_type @0,
    // descriptor_index @2, map_index @4, number_of_maps @6,
    // number_of_mappings @8, reserved @10, then 8-byte records @12.
    // Milan v1.2 5.3.3.9 makes every Stream Port Input dynamic, so this
    // command is the ONLY window a controller has onto an input's
    // mappings - a NOT_IMPLEMENTED here is "no mappings at all" to a
    // strict la_avdecc and fails its enumeration.
    //
    // WHAT THIS SECTION IS FOR: the processor lays the response out;
    // THIS repository decides what a mapping IS, by answering the
    // amap_* face from KL_chan_map_render's map RAM under the 0x001C
    // index law (global cluster index == render RAM address). The map
    // is provisioned through the CSR 0x900 debug window - the same
    // write port the AEM projector owned - and the GET must read back
    // exactly what was committed, with the reserved source encoding
    // (src = 1) EXCLUDED: it is not a STREAM_INPUT and 7.4.44.2.1 has
    // no words for it.
    //
    // THE GEOMETRY IS THE ELABORATED SHAPE'S: this suite includes the
    // endstation_arty_current header (channels_per_frame = 2), so the
    // port's window is clusters 0..1 in one page - which is exactly why
    // both provisioned slots sit inside it.

    // the 0x900 debug window's own offsets, `constexpr` for the same
    // reason the CSR block above is: they are addresses, not a closed
    // set, and each one goes straight into the BFM
    static constexpr uint16_t A_CHMAP_CTRL = 0x900;
    static constexpr uint16_t A_CHMAP_SEL  = 0x904;
    static constexpr uint16_t A_CHMAP_WORD = 0x908;
    static constexpr uint16_t A_CHMAP_SNAP = 0x910;
    static constexpr uint16_t A_CHMAP_LOOP = 0x914;

    // The section is one fixture read four ways: the map is provisioned
    // once, an independent CSR reader confirms what landed in the flops,
    // the wire answer is graded against it, and the map is then MOVED to
    // prove the answer tracks the RAM rather than a snapshot of it.
    void grade_get_audio_map_from_the_render_ram() {
        arm_the_render_map_through_the_csr_window();
        grade_the_render_ram_through_its_other_reader();
        grade_get_audio_map_page_zero();
        grade_get_audio_map_sees_the_added_mapping();
    }

    // arm the CSR write port, commit two entries, restore the arm
    // (the RAM keeps its contents; CHMAP_CTRL[0] only gates the
    // bring-up bypass and the write strobe, not the state)
    void arm_the_render_map_through_the_csr_window() {
        axi_write(A_CHMAP_CTRL, 0x1);
        // cluster 0 <- {en, src 0, stream 0, ch 1}: §5 word en[15],
        // src[12], stream[6:4], ch[2:0]
        axi_write(A_CHMAP_SEL, 0);
        axi_write(A_CHMAP_WORD, 0x8001);
        // cluster 1 <- {en, reserved src 1, index 2}: the encoding renders
        // silence and must not appear in the AEM dynamic-map response
        axi_write(A_CHMAP_SEL, 1);
        axi_write(A_CHMAP_WORD, 0x9002);
        axi_write(A_CHMAP_CTRL, 0x0);
    }

    // one cluster word, read back through the CHMAP_LOOP snapshot port
    uint32_t chmap_loop_read(uint32_t k) {
        axi_write(A_CHMAP_SEL, k);        // side 0 = RMAP
        axi_write(A_CHMAP_SNAP, 1);       // W1S arm
        for (int g = 0; g < 64; g++) {
            if ((axi_read(A_CHMAP_SNAP) & 1) == 0) break;
            run_idle(4);
        }
        return axi_read(A_CHMAP_LOOP);
    }

    // the OTHER reader first: CHMAP_LOOP 0x914 reads the render RAM
    // through its own port, so the wire answer below and this word
    // are two independent readers of the same flops - agreement of
    // the GET with a reader that shares its mux would prove nothing
    void grade_the_render_ram_through_its_other_reader() {
        ck("L5e0: CHMAP_LOOP reads cluster 0 back as {en, avb 0.1}",
           chmap_loop_read(0) & 0xFFFFu, 0x0081u);
        ck("L5e0: CHMAP_LOOP reads cluster 1 back as {en, reserved src 2}",
           chmap_loop_read(1) & 0xFFFFu, 0x00C2u);
    }

    // the wire answer for page 0, graded field by field against what the
    // CSR window committed and the loop port read back
    void grade_get_audio_map_page_zero() {
        uint8_t cf[128];
        size_t  cn = 0;
        uint8_t pl[8] = {
            0x00, 0x0E, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00};
        size_t at = tx_frames.size();
        cn = build_aecp(cf, 0, TEST_EID, 0x002B, 0x0140, pl, sizeof pl);
        inject_rx(cf, cn, 400);
        run_idle(20000);
        int k = last_aecp(at);
        ck_true("L5e GET_AUDIO_MAP(SPI 0, page 0) was ANSWERED", k >= 0,
                k >= 0 ? "an AECPDU egressed" : "SILENCE");
        if (k >= 0) {
            const std::vector<uint8_t>& b = tx_frames[k].bytes;
            grade_common(b, "L5e", 0x002B, 0x0140, 1);
            grade_len(b, "L5e", 12 + 8 * 1);
            ck("L5e: status SUCCESS(0), not NOT_IMPLEMENTED",
               (b[16] >> 3) & 0x1F, 0u);
            ck("L5e: descriptor_type echoed @0",
               static_cast<uint32_t>(get_be(b, 38, 2)), 0x000Eu);
            ck("L5e: descriptor_index echoed @2",
               static_cast<uint32_t>(get_be(b, 40, 2)), 0u);
            ck("L5e: map_index echoed @4", static_cast<uint32_t>(get_be(b, 42, 2)), 0u);
            // 2 clusters, page 2 -> ONE fixed partition (Milan 5.4.2.26)
            ck("L5e: number_of_maps @6 is the fixed partition count",
               static_cast<uint32_t>(get_be(b, 44, 2)), 1u);
            ck("L5e: number_of_mappings @8 counts the AVB entry only - "
               "the reserved-source cluster 1 is not a mapping",
               static_cast<uint32_t>(get_be(b, 46, 2)), 1u);
            ck("L5e: reserved @10 is zero", static_cast<uint32_t>(get_be(b, 48, 2)), 0u);
            // mono clusters: cluster_channel 0, and cluster_offset IS
            // the RAM address (base_cluster 0 on port 0)
            ck("L5e: record 0 = {stream 0, ch 1, cluster 0, chan 0}",
               static_cast<uint32_t>(get_be(b, 50, 4)), 0x00000001u);
            ck("L5e: record 0 offset half",
               static_cast<uint32_t>(get_be(b, 54, 4)), 0x00000000u);
        }
    }

    // ...and ADDITION is visible: the ring slot becomes an AVB
    // mapping {stream 0, ch 0} and the count moves 1 -> 2
    void grade_get_audio_map_sees_the_added_mapping() {
        uint8_t cf[128];
        size_t  cn = 0;
        uint8_t pl[8] = {
            0x00, 0x0E, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00};
        axi_write(A_CHMAP_CTRL, 0x1);
        axi_write(A_CHMAP_SEL, 1);
        axi_write(A_CHMAP_WORD, 0x8000);
        axi_write(A_CHMAP_CTRL, 0x0);
        size_t at = tx_frames.size();
        cn = build_aecp(cf, 0, TEST_EID, 0x002B, 0x0141, pl, sizeof pl);
        inject_rx(cf, cn, 400);
        run_idle(20000);
        int k = last_aecp(at);
        ck_true("L5e2 the re-read was ANSWERED", k >= 0,
                k >= 0 ? "an AECPDU egressed" : "SILENCE");
        if (k >= 0) {
            const std::vector<uint8_t>& b = tx_frames[k].bytes;
            grade_len(b, "L5e2", 12 + 8 * 2);
            ck("L5e2: number_of_mappings rose to 2",
               static_cast<uint32_t>(get_be(b, 46, 2)), 2u);
            ck("L5e2: record 1 is cluster 1's {stream 0, ch 0}",
               static_cast<uint32_t>(get_be(b, 58, 4)), 0x00000000u);
            ck("L5e2: record 1 offset half",
               static_cast<uint32_t>(get_be(b, 62, 4)), 0x00010000u);
        }
    }

    // --- L5f. the 7.4.44.1 page rule: map_index >= N is BAD_ARGUMENTS --
    // ...and the refusal still carries the full fixed part with the REAL
    // number_of_maps over an empty page (Milan 5.4.2.26: always N)
    void grade_get_audio_map_page_rule() {
        uint8_t cf[128];
        size_t  cn = 0;
        uint8_t pl[8] = {
            0x00, 0x0E, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00};
        size_t at = tx_frames.size();
        cn = build_aecp(cf, 0, TEST_EID, 0x002B, 0x0142, pl, sizeof pl);
        inject_rx(cf, cn, 400);
        run_idle(20000);
        int k = last_aecp(at);
        ck_true("L5f GET_AUDIO_MAP(page 1 of 1) was ANSWERED", k >= 0,
                k >= 0 ? "an AECPDU egressed" : "SILENCE");
        if (k >= 0) {
            const std::vector<uint8_t>& b = tx_frames[k].bytes;
            grade_len(b, "L5f", 12);
            ck("L5f: status BAD_ARGUMENTS(7) - 7.4.44.1's page rule",
               (b[16] >> 3) & 0x1F, 7u);
            ck("L5f: number_of_maps still tells the real N",
               static_cast<uint32_t>(get_be(b, 44, 2)), 1u);
            ck("L5f: number_of_mappings 0 - an empty page, no records",
               static_cast<uint32_t>(get_be(b, 46, 2)), 0u);
        }
    }

    // --- L5g. an index past the image: NO_SUCH_DESCRIPTOR --------------
    // The IMAGE is the existence authority - the processor locates
    // STREAM_PORT_INPUT[1] in the same store READ_DESCRIPTOR serves and
    // misses, whatever the fabric's port constants would have said
    void grade_get_audio_map_absent_port() {
        uint8_t cf[128];
        size_t  cn = 0;
        uint8_t pl[8] = {
            0x00, 0x0E, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00};
        size_t at = tx_frames.size();
        cn = build_aecp(cf, 0, TEST_EID, 0x002B, 0x0143, pl, sizeof pl);
        inject_rx(cf, cn, 400);
        run_idle(20000);
        int k = last_aecp(at);
        ck_true("L5g GET_AUDIO_MAP(SPI 1) was ANSWERED", k >= 0,
                k >= 0 ? "an AECPDU egressed" : "SILENCE");
        if (k >= 0) {
            const std::vector<uint8_t>& b = tx_frames[k].bytes;
            grade_len(b, "L5g", 12);
            ck("L5g: status NO_SUCH_DESCRIPTOR(2)",
               (b[16] >> 3) & 0x1F, 2u);
            ck("L5g: descriptor_index 1 echoed, not clamped",
               static_cast<uint32_t>(get_be(b, 40, 2)), 1u);
        }
    }

    // --- L5h. STREAM_PORT_OUTPUT: SERVED since the P5 landing ----------
    // Milan 5.4.2.26's second half runs through the same program with
    // the capture-side type constant, and EXISTENCE stays the image's:
    // this harness's hand image declares NO STREAM_PORT_OUTPUT, so the
    // honest answer is NO_SUCH_DESCRIPTOR carrying the full 7.4.44.2
    // fixed part (cdl 24) with the addressed type echoed - never the
    // old NOT_IMPLEMENTED echo and never an invented page
    void grade_get_audio_map_output_port() {
        uint8_t cf[128];
        size_t  cn = 0;
        uint8_t pl[8] = {
            0x00, 0x0F, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00};
        size_t at = tx_frames.size();
        cn = build_aecp(cf, 0, TEST_EID, 0x002B, 0x0144, pl, sizeof pl);
        inject_rx(cf, cn, 400);
        run_idle(20000);
        int k = last_aecp(at);
        ck_true("L5h GET_AUDIO_MAP(STREAM_PORT_OUTPUT) was ANSWERED",
                k >= 0, k >= 0 ? "an AECPDU egressed" : "SILENCE");
        if (k >= 0) {
            const std::vector<uint8_t>& b = tx_frames[k].bytes;
            grade_common(b, "L5h", 0x002B, 0x0144, 1);
            grade_len(b, "L5h", 12);
            ck("L5h: status NO_SUCH_DESCRIPTOR(2) - the image rules the "
               "served OUTPUT side too",
               (b[16] >> 3) & 0x1F, 2u);
            ck("L5h: the addressed type is in the fixed part",
               static_cast<uint32_t>(get_be(b, 38, 2)), 0x000Fu);
        }
    }

    // --- L6. IDENTIFY_NOTIFICATION as a COMMAND: BAD_ARGUMENTS ---------
    // IEEE 1722.1 7.4.39.2 makes 0x0026 a NOTIFICATION only; sent as a
    // command it is BAD_ARGUMENTS, and that opcode-specific rule beats
    // 9.3.5.3.3's NOT_IMPLEMENTED fallback. The two statuses are the
    // whole point of the check: a build that answered NOT_IMPLEMENTED
    // here would be applying the general rule to a specified case.
    void grade_identify_notification_as_command() {
        uint8_t cf[128];
        size_t  cn = 0;
        uint8_t pl[4] = {
            0x00, 0x01, 0x00, 0x00};
        size_t at = tx_frames.size();
        cn = build_aecp(cf, 0, TEST_EID, 0x0026, 0x0106, pl, sizeof pl);
        inject_rx(cf, cn, 400);
        run_idle(20000);
        int k = last_aecp(at);
        ck_true("L6 IDENTIFY_NOTIFICATION-as-command was ANSWERED", k >= 0,
                k >= 0 ? "an AECPDU egressed" : "SILENCE");
        if (k >= 0) {
            const std::vector<uint8_t>& b = tx_frames[k].bytes;
            grade_common(b, "L6", 0x0026, 0x0106, 1);
            grade_len(b, "L6", sizeof pl);
            ck("L6: status BAD_ARGUMENTS(7) — 7.4.39.2 beats 9.3.5.3.3",
               (b[16] >> 3) & 0x1F, 7u);
        }
    }

    // --- L7. SILENT REFUSAL, and only where the standard allows it -----
    // Two inputs get no reply at all: a command aimed at somebody else's
    // entity_id, and an AECP RESPONSE arriving as input (answering a
    // response is how a control plane builds a storm). Both must leave
    // the plane SERVING — the follow-up command below is what separates
    // "correctly ignored" from "wedged".
    void grade_silent_refusal_leaves_the_plane_serving() {
        uint8_t cf[128];
        size_t  cn = 0;
        size_t at = tx_frames.size();
        cn = build_read_desc(cf, 0, DTY_ENTITY_C, 0, 0x0107);
        put64be(cf + 18, TEST_EID ^ 0xFFull);        // somebody else
        inject_rx(cf, cn, 400);
        run_idle(20000);
        ck("L7a: a command for ANOTHER entity gets no reply",
           static_cast<uint32_t>(last_aecp(at) >= 0 ? 1 : 0), 0u);

        at = tx_frames.size();
        cn = build_read_desc(cf, 0, DTY_ENTITY_C, 0, 0x0108);
        cf[15] = 0x01;                               // AEM_RESPONSE as input
        inject_rx(cf, cn, 400);
        run_idle(20000);
        ck("L7b: an AECP RESPONSE arriving as input gets no reply",
           static_cast<uint32_t>(last_aecp(at) >= 0 ? 1 : 0), 0u);

        at = tx_frames.size();
        cn = build_read_desc(cf, 0, DTY_CONFIG_C, 0, 0x0109);
        inject_rx(cf, cn, 400);
        run_idle(20000);
        int k = last_aecp(at);
        ck_true("L7c: ...and the AECP plane is still SERVING after both",
                k >= 0 && (tx_frames[k].bytes[16] >> 3) == 0,
                k >= 0 ? "a following command answered SUCCESS"
                       : "the plane went silent - it was WEDGED, not refusing");
    }

    // --- L8. Milan delta 7 ACQUIRE_ENTITY refusal ---------------------
    // Milan 5.4.2.1 requires NOT_SUPPORTED, never SUCCESS. The response
    // keeps the 7.4.1 body with owner_id zero. This used to be printed as
    // an unconditional gap after the processor had already landed the
    // registered ACQUIRE re-dispatch, which made a closed requirement
    // look open while leaving the real wire behavior ungraded.
    void grade_acquire_entity_is_refused() {
        uint8_t cf[128];
        size_t  cn = 0;
        uint8_t pl[16] = {};  // flags, owner_id, ENTITY type and index
        size_t at = tx_frames.size();
        cn = build_aecp(cf, 0, TEST_EID, 0x0000, 0x010A, pl, sizeof pl);
        inject_rx(cf, cn, 400);
        run_idle(20000);
        int k = last_aecp(at);
        ck_true("L8 ACQUIRE_ENTITY was ANSWERED", k >= 0,
                k >= 0 ? "an AECPDU egressed" : "SILENCE");
        if (k >= 0) {
            const std::vector<uint8_t>& b = tx_frames[k].bytes;
            grade_common(b, "L8", 0x0000, 0x010A, 1);
            grade_len(b, "L8", sizeof pl);
            ck("L8: status NOT_SUPPORTED(11), never SUCCESS",
               (b[16] >> 3) & 0x1F, 11u);
            ck("L8: flags remain zero", static_cast<uint32_t>(get_be(b, 38, 4)), 0u);
            ck("L8: owner_id high remains zero",
               static_cast<uint32_t>(get_be(b, 42, 4)), 0u);
            ck("L8: owner_id low remains zero",
               static_cast<uint32_t>(get_be(b, 46, 4)), 0u);
            ck("L8: ENTITY descriptor target remains zero",
               static_cast<uint32_t>(get_be(b, 50, 4)), 0u);
        }
    }

    // ---- M. NO DESCRIPTOR MEMORY: the DOCUMENTED degrade path --------------
    // An integration that offers the store nothing must not hang the µCPU.
    // KL_aecp_desc_store's watchdog abandons the burst, the image goes
    // invalid, and READ_DESCRIPTOR degrades to a well-formed
    // NO_SUCH_DESCRIPTOR. This is driven DELIBERATELY - the harness stops
    // answering - rather than being what a forgotten tie-off happens to do.
    void grade_descriptor_memory_withdrawn() {
        printf("[M] descriptor memory withdrawn: degrade, never wedge\n");
        mem_answering = false;
        // MEM_TIMEOUT_CYC_P defaults to 4096; the locate re-arms the header
        // probe every time, so one command pays one watchdog.
        uint8_t cf[128];
        size_t at = tx_frames.size();
        size_t cn = build_read_desc(cf, 0, DTY_ENTITY_C, 0, 0x0201);
        inject_rx(cf, cn, 400);
        for (int r = 0; r < 8; r++) run_idle(20000);
        int k = -1;
        for (size_t i = tx_frames.size(); i-- > at; )
            if (classify(tx_frames[i]) == FR_AECP) { k = static_cast<int>(i); break; }
        ck_true("M: with no memory, READ_DESCRIPTOR still gets an ANSWER",
                k >= 0, k >= 0 ? "the watchdog degraded cleanly"
                               : "the uCPU HUNG on an absent bridge");
        if (k >= 0) {
            const std::vector<uint8_t>& b = tx_frames[k].bytes;
            ck("M: status NO_SUCH_DESCRIPTOR(2)", (b[16] >> 3) & 0x1F, 2u);
            ck("M: control_data_length = 12 + the 8-byte stub payload",
               static_cast<uint32_t>(((static_cast<unsigned>(b[16]) & 7) << 8) | b[17]), 20u);
            ck("M: the frame is still padded to the Ethernet minimum",
               static_cast<uint32_t>(b.size()), 60u);
        }
        // ...and the store RECOVERS from the abandoned burst without a reset.
        // Note precisely what this does and does not prove: the header was
        // already validated before the memory was withdrawn, so the fetch
        // timeout marks the LOCATE as a miss and leaves img_valid standing —
        // it is the fetch path recovering, not the header probe re-arming.
        // (The re-arm arm is reachable only from a never-validated image, and
        // it answers BAD_ARGUMENTS rather than NO_SUCH_DESCRIPTOR because the
        // µprogram range-checks configurations_count — which reads 0 while the
        // image is invalid — before it ever locates.) What is graded is the
        // one thing a wedged store could not do: serve the next command.
        mem_answering = true;
        at = tx_frames.size();
        cn = build_read_desc(cf, 0, DTY_ENTITY_C, 0, 0x0202);
        inject_rx(cf, cn, 400);
        for (int r = 0; r < 4; r++) run_idle(20000);
        k = -1;
        for (size_t i = tx_frames.size(); i-- > at; )
            if (classify(tx_frames[i]) == FR_AECP) { k = static_cast<int>(i); break; }
        ck_true("M: the image HEALS when memory returns (no reset)",
                k >= 0 && (tx_frames[k].bytes[16] >> 3) == 0,
                k >= 0 ? "SUCCESS again" : "still refusing after the load");
    }

    // ---- N. THE RESPONSE BUFFER'S MEMORY: it is USED, and it degrades -------
    // Section [L] graded byte-exact SUCCESS responses; every one of those was
    // assembled through this master, so the first two checks are what separate
    // "the buffer is in main memory" from "the harness happens to answer a
    // face nobody drives". Then the same discipline as [M]: withdraw the
    // memory ON PURPOSE and prove the documented degrade. The buffer's
    // watchdog VOIDS the response and KL_aecp_engine answers a well-formed
    // ENTITY_MISBEHAVING (1722.1 Table 7-127 status 10) instead of hanging,
    // going silent, or - the one that would actually hurt a controller -
    // putting a half-written response on the wire.
    void grade_response_buffer_memory() {
        printf("[N] response-buffer memory: exercised, then withdrawn\n");
        printf("  [i]    resp-buffer traffic so far: %ld lane write(s), "
               "%ld read burst(s)\n", rm_writes, rm_reqs);
        ck_true("N: the buffer WROTE its lanes to main memory", rm_writes > 0,
                rm_writes > 0 ? "lane writes committed"
                              : "no write ever left the buffer - the response "
                                "is still fabric state");
        ck_true("N: ...and READ them back to build the frame", rm_reqs > 0,
                rm_reqs > 0 ? "read bursts served"
                            : "no read burst - the frame builder was fed from "
                              "somewhere else");

        rmem_answering = false;
        uint8_t cf[128];
        size_t at = tx_frames.size();
        size_t cn = build_read_desc(cf, 0, DTY_ENTITY_C, 0, 0x0301);
        inject_rx(cf, cn, 400);
        for (int r = 0; r < 8; r++) run_idle(20000);
        int k = -1;
        for (size_t i = tx_frames.size(); i-- > at; )
            if (classify(tx_frames[i]) == FR_AECP) { k = static_cast<int>(i); break; }
        ck_true("N: with no memory, the command still gets an ANSWER", k >= 0,
                k >= 0 ? "the watchdog voided the response cleanly"
                       : "the uCPU HUNG on an absent bridge");
        if (k >= 0) {
            const std::vector<uint8_t>& b = tx_frames[k].bytes;
            ck("N: status ENTITY_MISBEHAVING(10)", (b[16] >> 3) & 0x1F, 10u);
            ck("N: the response carries NO payload it could not build",
               static_cast<uint32_t>(((static_cast<unsigned>(b[16]) & 7) << 8) | b[17]), 12u);
            ck("N: the frame is still padded to the Ethernet minimum",
               static_cast<uint32_t>(b.size()), 60u);
            ck("N: ...and it is still addressed back to the requester",
               (static_cast<uint32_t>(b[0]) << 24) | (static_cast<uint32_t>(b[1]) << 16)
                   | (static_cast<uint32_t>(b[2]) << 8) | b[3], 0x02112233u);
        }
        // ...and it HEALS: a voided response is per-command, not sticky. The
        // buffer clears its fault on the next `open_i`, so the very next
        // command must be SUCCESS again with no reset anywhere.
        rmem_answering = true;
        at = tx_frames.size();
        cn = build_read_desc(cf, 0, DTY_ENTITY_C, 0, 0x0302);
        inject_rx(cf, cn, 400);
        for (int r = 0; r < 4; r++) run_idle(20000);
        k = -1;
        for (size_t i = tx_frames.size(); i-- > at; )
            if (classify(tx_frames[i]) == FR_AECP) { k = static_cast<int>(i); break; }
        ck_true("N: the buffer HEALS when memory returns (no reset)",
                k >= 0 && (tx_frames[k].bytes[16] >> 3) == 0,
                k >= 0 ? "SUCCESS again"
                       : "still misbehaving after the memory came back");
    }

    // ---- K. THE SHARED CONTROL LANE (ctl_tx_mux) ---------------------------
    // Both legs must have transmitted, every frame must be well formed, and
    // the arbiters must never have fired their watchdogs. An abort is the
    // watchdog injecting a close beat into a stalled frame - a runt on the
    // wire - and a stall is the same event one level down, so a clean
    // A_TXARB_DIAG over a window in which BOTH legs transmitted is the
    // interleave evidence a frame count cannot give.
    void grade_shared_control_lane() {
        printf("[K] ctl_tx_mux — the processor and MAAP share one lane, cleanly\n");
        run_idle(40000);
        long n_adp = 0;
        long n_acmp = 0;
        long n_aecp = 0;
        long n_maap = 0;
        long n_msrp = 0;
        long n_mvrp = 0;
        long n_alien = 0;
        long n_short = 0;
        long n_badlen = 0;
        for (const TxFrame& fr : tx_frames) {
            switch (classify(fr)) {
                case FR_ADP:  n_adp++;  break;
                case FR_AECP: n_aecp++; break;
                case FR_ACMP: n_acmp++; break;
                case FR_MAAP: n_maap++; break;
                case FR_MSRP: n_msrp++; break;
                case FR_MVRP: n_mvrp++; break;
                case FR_SHORT: n_short++; break;
                default: n_alien++; break;
            }
            const FrClass c = classify(fr);
            if (c == FR_ADP || c == FR_AECP || c == FR_ACMP || c == FR_MAAP
                || c == FR_AVTP_OTHER)
                if (!avtp_len_consistent(fr, nullptr)) n_badlen++;
        }
        printf("  [i]    MAC TX census: %zu frames / %ld beats — ADP %ld, AECP %ld, "
               "ACMP %ld, MAAP %ld, MSRP %ld, MVRP %ld, alien %ld, short %ld\n",
               tx_frames.size(), tx_beats_total, n_adp, n_aecp, n_acmp, n_maap,
               n_msrp, n_mvrp, n_alien, n_short);
        ck_true("the PROCESSOR leg transmitted",
                (n_adp + n_aecp + n_acmp + n_msrp + n_mvrp) > 0,
                (n_adp + n_aecp + n_acmp + n_msrp + n_mvrp) > 0
                    ? "processor PDUs on the wire" : "nothing from the processor");
        //! ...and the AECP leg specifically, which section [L] put there: the
        //! length rule below now covers AECPDUs too, so a response that was
        //! well formed in isolation but corrupted by the shared lane fails here
        ck_true("the AECP leg was represented on the shared lane", n_aecp > 0,
                n_aecp > 0 ? "AECP responses on the wire" : "no AECPDU egressed");
        ck_true("the MAAP leg transmitted", n_maap > 0,
                n_maap > 0 ? "MAAP PDUs on the wire" : "no MAAP PDU egressed");
        ck("no frame on the wire was too short to classify", static_cast<uint32_t>(n_short), 0u);
        ck("no frame carried an unknown EtherType", static_cast<uint32_t>(n_alien), 0u);
        ck("every AVTP PDU's length matches the length it declares",
           static_cast<uint32_t>(n_badlen), 0u);
        ck("no beat before tlast carried a partial tkeep", static_cast<uint32_t>(tx_bad_keep), 0u);
        // the MAAP frames really are KL_maap's, not a mislabelled fragment
        long maap_wrong_da = 0;
        for (const TxFrame& fr : tx_frames)
            if (classify(fr) == FR_MAAP && get_be(fr.bytes, 0, 6) != MAAP_DST)
                maap_wrong_da++;
        ck("every MAAP PDU carried KL_maap's own DA", static_cast<uint32_t>(maap_wrong_da), 0u);

        const uint32_t d = axi_read(A_TXARB_DIAG);
        printf("  [i]    TXARB 0x784 = 0x%08X (stall %02X abort %02X locked %02X)\n",
               d, (d >> 16) & 0xFF, (d >> 8) & 0xFF, d & 0xFF);
        ck("ctl_tx_mux (lane 0) never aborted a frame", (d >> 8) & 0x1, 0u);
        ck("the MAC-boundary mux (lane 3) never aborted a frame",
           (d >> 8) & 0x8, 0u);
        ck("no TX-trunk arbiter ever stalled", (d >> 16) & 0xF, 0u);
    }

    // ---- the global anti-wedge invariant, over the WHOLE run --------------
    // The hazard the adapter can create is exactly one: take a request and
    // never answer it. Graded once, over every cycle simulated.
    void grade_global_anti_wedge_invariant() {
        printf("[J] global invariant: no accepted maap request was ever dropped\n");
        ck_true("accepted == answered across the entire run",
                mo.accepted == mo.answered,
                mo.accepted == mo.answered ? "balanced" : "UNBALANCED - a source is stranded");
        // ...and the OTHER half of the face is unreachable in this shape, on
        // purpose: milan_datapath ties cfg_src_en_i to all-ones, so no talker
        // source can ever leave the configuration and no RELEASE_DA can ever be
        // issued. That is why the owed-release law (a release booked per source
        // and retried until the face ACCEPTS it, ahead of any ALLOC_DA) is proven
        // in protocol-processor/tb/acmp_talker section L and not here. Graded
        // rather than assumed: wire cfg_src_en_i to anything live and this goes
        // red, which is the reminder to bring that path under test HERE too.
        ck("no RELEASE_DA is reachable while every source is pinned enabled",
           static_cast<uint32_t>(mo.released), 0u);
    }

    // ---- T. A REGISTERED LISTENER, AS A CONTROLLER READS IT ----------------
    // The processor publishes the Listener attribute registered against each
    // talker source as a two-bit class-D word, lstn_reg_state (snapshot word
    // 13 [1:0] for source 0 in this shape). Its codes are the SRP engine's own
    // FourPackedEvents (802.1Q 35.2.2.7.4, the processor's srp_decl_e):
    // 1 Asking Failed, 2 Ready, 3 Ready Failed. This group puts a real MSRP
    // Listener declaration for source 0's stream on the MAC RX port, lets the
    // processor's SRP engine register it, and reads back what a controller
    // and software see:
    //   * ACMP GET_TX_STATE (Milan 5.5.4.3), answered INSIDE the processor:
    //     REGISTERING_FAILED (0x0040) iff a Listener Asking Failed is
    //     registered (protocol-processor #46: its talker keyed on the code
    //     the engine publishes for Ready Failed);
    //   * AECP GET_STREAM_INFO on STREAM_OUTPUT 0 (Milan 5.4.2.10), whose
    //     flags THIS repository gathers (milan_datapath gsi_flag_law):
    //     REGISTERING_FAILED iff declaring and Asking Failed, flags_ex
    //     REGISTERING iff declaring and any Listener;
    //   * LWSRP_STATUS (0x694) [3:0], GRADED since #471/#472 decided what the
    //     nibble describes: ONE subject, this same registered attribute.
    //     [1:0] is its four-packed value, [2] "a Listener attribute is
    //     registered" is that value != none WITH Asking Failed counted in,
    //     and [3] "listener ready" is the Ready/Ready Failed pair. Until this
    //     lane, [2] read bit 1 of the value (so the Asking Failed arm below
    //     reported "nobody wants this stream" to exactly the Listener that is
    //     asking) and [1:0]/[3] described sink 0's own declaration instead.
    // It runs after [J] and before [M2]: a Ready Listener lets the
    // reservation go ACTIVE and stream frames onto the wire, which [K]'s
    // census must not count, and [M2]'s reset wipes whatever this leaves.
    static constexpr uint64_t SRC0_SID = 0x0200000000010000ull;  // {station MAC, uid 0}

    void grade_a_registered_listener_as_a_controller_reads_it() {
        printf("[T] a registered Listener, as a controller reads it\n");
        reopen_source_0();
        struct Arm { const char* what; int decl; bool rf; uint16_t seq; };
        const Arm arms[] = {
            {"Asking Failed", 1, true,  0x0401},
            {"Ready Failed",  3, false, 0x0402},
            {"Ready",         2, false, 0x0403},
        };
        for (const Arm& a : arms) {
            register_listener(1, a.decl);                // JoinIn
            grade_listener_arm(a.what, a.decl, a.rf, a.seq);
        }
        register_listener(5, 1);                         // Lv
        grade_listener_arm("left", 0, false, 0x0404);
    }

    //! a fresh PROBE_TX restarts source 0's T-SRP-DAFRESH window, so the DA
    //! gate is open and the SRP engine declares Talker Advertise for its
    //! stream whatever time the groups above spent
    void reopen_source_0() {
        uint8_t pf[128];
        const size_t pn = build_probe_tx(pf, TEST_EID, 0);
        inject_rx(pf, pn, 400);
        run_idle(8000);
        ck("T: source 0's DA gate is open (acmp_declaring = 1)",
           dut->rootp->milan_datapath__DOT__pp_cd_acmp_declaring_w & 1u, 1u);
        uint32_t w13 = 0;
        for (int r = 0; r < 100; r++) {
            bool ok = false;
            w13 = sp_read(SP_SNAPSHOT + 13, &ok);
            if (ok && ((w13 >> 16) & 3u) == 1u) break;
            run_idle(1000);
        }
        ck("T: source 0 declares Talker Advertise (word 13 [17:16])",
           (w13 >> 16) & 3u, 1u);
        ck("T: no Listener is registered yet (word 13 [1:0])", w13 & 3u, 0u);
    }

    void register_listener(int ev, int decl) {
        uint8_t mf[64];
        const size_t mn = build_msrp_listener(mf, SRC0_SID, ev, decl);
        inject_rx(mf, mn, 400);
        run_idle(3000);                                  // 30 ms
    }

    //! GET_TX_STATE to source 0: the SUCCESS response's flags word, or ~0
    //! when none egressed
    uint32_t get_tx_state_flags(uint16_t seq) {
        uint8_t cf[128];
        const size_t at = tx_frames.size();
        const size_t cn = build_get_tx_state(cf, 0, seq);
        inject_rx(cf, cn, 400);
        run_idle(8000);
        for (size_t i = tx_frames.size(); i-- > at; ) {
            const std::vector<uint8_t>& b = tx_frames[i].bytes;
            if (classify(tx_frames[i]) == FR_ACMP && b.size() >= 70
                && (b[15] & 0xF) == 5 && get_be(b, 62, 2) == static_cast<uint64_t>(seq)
                && ((b[16] >> 3) & 0x1F) == 0)
                return static_cast<uint32_t>(get_be(b, 64, 2));
        }
        return 0xFFFFFFFFu;
    }

    //! GET_STREAM_INFO on STREAM_OUTPUT 0 (the Milan 80-byte body: flags @28,
    //! flags_ex @72); true when a SUCCESS answer egressed
    bool get_stream_info_output0(uint16_t seq, uint32_t* flags, uint32_t* flags_ex) {
        uint8_t cf[128];
        const uint8_t pl[4] = {
            0x00, 0x06, 0x00, 0x00};                     // STREAM_OUTPUT 0
        const size_t at = tx_frames.size();
        const size_t cn = build_aecp(cf, 0, TEST_EID, 0x000F, seq, pl, sizeof pl);
        inject_rx(cf, cn, 400);
        run_idle(20000);
        const int k = last_aecp(at);
        if (k < 0) return false;
        const std::vector<uint8_t>& b = tx_frames[k].bytes;
        if (b.size() < 90 || ((b[16] >> 3) & 0x1F) != 0 || get_be(b, 36, 2) != 0x000F)
            return false;
        *flags = static_cast<uint32_t>(get_be(b, 42, 4));
        *flags_ex = static_cast<uint32_t>(get_be(b, 86, 4));
        return true;
    }

    void grade_listener_arm(const char* what, int decl, bool rf, uint16_t seq) {
        char w[112];
        bool ok = false;
        const uint32_t w13 = sp_read(SP_SNAPSHOT + 13, &ok);
        snprintf(w, sizeof w, "T %s: the engine publishes lstn_reg_state %d", what, decl);
        ck(w, ok ? (w13 & 3u) : 0xFFu, static_cast<uint32_t>(decl));
        snprintf(w, sizeof w, "T %s: GET_TX_STATE flags (REGISTERING_FAILED)", what);
        ck(w, get_tx_state_flags(seq), rf ? 0x0040u : 0u);
        uint32_t gsi_flags = 0;
        uint32_t gsi_flags_ex = 0;
        const bool gsi_ok = get_stream_info_output0(static_cast<uint16_t>(seq + 0x10),
                                                    &gsi_flags, &gsi_flags_ex);
        snprintf(w, sizeof w, "T %s: GET_STREAM_INFO(STREAM_OUTPUT 0) SUCCESS", what);
        ck_true(w, gsi_ok, gsi_ok ? "answered" : "no SUCCESS answer");
        snprintf(w, sizeof w, "T %s: GET_STREAM_INFO REGISTERING_FAILED", what);
        ck(w, gsi_flags & 0x00000040u, rf ? 0x40u : 0u);
        snprintf(w, sizeof w, "T %s: GET_STREAM_INFO flags_ex REGISTERING", what);
        ck(w, gsi_flags_ex & 1u, decl != 0 ? 1u : 0u);
        //! LWSRP_STATUS[3:0], GRADED (#471, #472). The whole nibble describes
        //! ONE subject - the Listener attribute REGISTERED on source 0 - so
        //! all three fields are read off the SAME arm: [1:0] the registered
        //! four-packed value, [2] "a Listener attribute is registered" with
        //! AskingFailed INCLUDED (the level a talker must keep declaring for,
        //! or the asking Listener can never become Ready), [3] the Milan
        //! v1.2 5.3.7.3 Ready/ReadyFailed pair. Each is a separate check so a
        //! failure names the field, and the printed word stays as context.
        const uint32_t st = axi_read(A_LWSRP_STATUS);
        printf("  [i]    T %s: LWSRP_STATUS 0x694 = 0x%08X\n", what, st);
        snprintf(w, sizeof w, "T %s: LWSRP_STATUS[1:0] = the registered four-pack", what);
        ck(w, st & 3u, static_cast<uint32_t>(decl));
        snprintf(w, sizeof w, "T %s: LWSRP_STATUS[2] listener registered", what);
        ck(w, (st >> 2) & 1u, decl != 0 ? 1u : 0u);
        snprintf(w, sizeof w, "T %s: LWSRP_STATUS[3] listener ready", what);
        ck(w, (st >> 3) & 1u, (decl == 2 || decl == 3) ? 1u : 0u);
    }

    // ---- R. the sampling rate, as a controller sets and reads it ----------
    // protocol-processor #51: the processor's SET_SAMPLING_RATE stored ANY
    // rate, answered SUCCESS and announced it, although the AUDIO_UNIT's
    // sampling_rates list is the authority on what the unit supports (Milan
    // v1.2 5.3.3.3, 5.4.2.13; IEEE 1722.1-2021 7.4.21). This group asks the
    // processor inside the product wiring, against AUDIO_UNIT[0] as the
    // shipping image of this shape lists it (48000, 96000, 192000; current
    // 48000), what a controller would see:
    //   * 44100, a rate the list does not hold: BAD_ARGUMENTS carrying the
    //     CURRENT 48000 (cdl 20), GET still 48000, and nothing announced to a
    //     second registered controller;
    //   * 96000, a listed rate: SUCCESS carrying 96000, GET 96000, and exactly
    //     one unsolicited SET_SAMPLING_RATE carrying 96000 at the second
    //     controller.
    // And what the FABRIC does with either: nothing. The fabric has no dedicated
    // sampling-rate output from the processor, and KL_media_nco is
    // elaborated at FS_HZ_P = 48000, so the media grid on media_lrclk_o, the
    // one external view of it, is counted over the same window before and
    // after each SET and must not move. An accepted rate is therefore a claim
    // the processor makes to controllers, never an action this fabric takes.
    // It runs after [T] and before [M2], whose reset wipes what it leaves.
    static constexpr uint8_t  C2_MAC[6] = {
        0x02, 0x11, 0x22, 0x33, 0x44, 0x66};
    static constexpr uint64_t C2_EID    = 0xC0FFEE00DEADBEF0ull;
    static constexpr int      kGridWindowCycles = 200000;   // ~96 grid toggles

    void grade_sampling_rate_as_a_controller_sets_it() {
        printf("[R] SET_SAMPLING_RATE against the shipping AUDIO_UNIT list\n");
        ck("R1: GET_SAMPLING_RATE reads the image's current 48000",
           get_sampling_rate(0x0501), AU_CUR_RATE_C);
        register_c2(0x0024, 0x0502);
        const uint32_t grid0 = media_grid_toggles();
        printf("  [i]    R: media_lrclk_o toggles per %d cycles before any SET = %u\n",
               kGridWindowCycles, grid0);

        size_t at = tx_frames.size();
        uint32_t carried = 0;
        ck("R2: SET_SAMPLING_RATE(44100), not on the list, is BAD_ARGUMENTS",
           set_sampling_rate(44100u, 0x0503, &carried), 7u);
        ck("R2b: ...and the refusal carries the CURRENT 48000", carried, 48000u);
        ck("R3: GET_SAMPLING_RATE still reads 48000",
           get_sampling_rate(0x0504), 48000u);
        ck("R4: nothing was announced to the second controller",
           unsolicited_rates_to_c2(at), 0u);
        const uint32_t grid1 = media_grid_toggles();
        printf("  [i]    R: media_lrclk_o toggles after SET(44100) = %u\n", grid1);
        ck_true("R5: the media grid did not move", grid_same(grid0, grid1),
                "counted over the same window");

        at = tx_frames.size();
        ck("R6: SET_SAMPLING_RATE(96000), listed, is SUCCESS",
           set_sampling_rate(96000u, 0x0505, &carried), 0u);
        ck("R6b: ...carrying the 96000 it stored", carried, 96000u);
        ck("R7: GET_SAMPLING_RATE reads 96000",
           get_sampling_rate(0x0506), 96000u);
        uint32_t uns_rate = 0;
        ck("R8: exactly one unsolicited SET_SAMPLING_RATE reached the second "
           "controller", unsolicited_rates_to_c2(at, &uns_rate), 1u);
        ck("R8b: ...announcing 96000", uns_rate, 96000u);
        const uint32_t grid2 = media_grid_toggles();
        printf("  [i]    R: media_lrclk_o toggles after SET(96000) = %u\n", grid2);
        ck_true("R9: the media grid did not move for an accepted rate either",
                grid_same(grid0, grid2), "the fabric runs 48 kHz by elaboration");

        set_sampling_rate(48000u, 0x0507, &carried);  // leave it as found
        register_c2(0x0025, 0x0508);
    }

    //! REGISTER (0x0024) or DEREGISTER (0x0025)_UNSOLICITED_NOTIFICATION
    //! from the second controller
    void register_c2(uint16_t opcode, uint16_t seq) {
        uint8_t cf[128];
        const uint8_t fl0[4] = {
            0, 0, 0, 0};
        const size_t cn = build_aecp_as(cf, C2_MAC, C2_EID, 0, TEST_EID, opcode,
                                        seq, fl0, opcode == 0x0024 ? 4 : 0);
        inject_rx(cf, cn, 400);
        run_idle(20000);
    }

    //! the rate a SUCCESS GET_SAMPLING_RATE response carries, ~0 when none
    uint32_t get_sampling_rate(uint16_t seq) {
        uint8_t cf[128];
        const uint8_t pl[4] = {
            0x00, 0x02, 0x00, 0x00};                     // AUDIO_UNIT 0
        const size_t at = tx_frames.size();
        const size_t cn = build_aecp(cf, 0, TEST_EID, 0x0015, seq, pl, sizeof pl);
        inject_rx(cf, cn, 400);
        run_idle(20000);
        const int k = last_aecp(at);
        if (k < 0) return 0xFFFFFFFFu;
        const std::vector<uint8_t>& b = tx_frames[k].bytes;
        if (b.size() < 46 || ((b[16] >> 3) & 0x1F) != 0 || get_be(b, 34, 2) != seq)
            return 0xFFFFFFFFu;
        return static_cast<uint32_t>(get_be(b, 42, 4));
    }

    //! SET_SAMPLING_RATE: the response status, and the rate it carries in
    //! `*carried`; ~0 when no well-formed cdl-20 response to `seq` egressed
    uint32_t set_sampling_rate(uint32_t rate, uint16_t seq, uint32_t* carried) {
        uint8_t cf[128];
        uint8_t pl[8] = {
            0x00, 0x02, 0x00, 0x00, 0, 0, 0, 0};         // AUDIO_UNIT 0, rate
        for (int i = 0; i < 4; i++) pl[4 + i] = static_cast<uint8_t>(rate >> (8 * (3 - i)));
        const size_t at = tx_frames.size();
        const size_t cn = build_aecp(cf, 0, TEST_EID, 0x0014, seq, pl, sizeof pl);
        inject_rx(cf, cn, 400);
        run_idle(20000);
        *carried = 0xFFFFFFFFu;
        for (size_t i = at; i < tx_frames.size(); i++) {
            const std::vector<uint8_t>& b = tx_frames[i].bytes;
            if (classify(tx_frames[i]) != FR_AECP || b.size() < 46
                || memcmp(&b[0], CTLR_MAC, 6) != 0 || get_be(b, 34, 2) != seq)
                continue;
            const size_t cdl = ((static_cast<size_t>(b[16]) & 0x7) << 8) | b[17];
            if (cdl != 20) return 0xFFFFFFFFu;
            *carried = static_cast<uint32_t>(get_be(b, 42, 4));
            return (b[16] >> 3) & 0x1Fu;
        }
        return 0xFFFFFFFFu;
    }

    //! unsolicited SET_SAMPLING_RATE responses addressed to the second
    //! controller past `from`; the last one's rate in `*rate`
    uint32_t unsolicited_rates_to_c2(size_t from, uint32_t* rate = nullptr) {
        uint32_t n = 0;
        for (size_t i = from; i < tx_frames.size(); i++) {
            const std::vector<uint8_t>& b = tx_frames[i].bytes;
            if (classify(tx_frames[i]) != FR_AECP || b.size() < 46
                || memcmp(&b[0], C2_MAC, 6) != 0
                || get_be(b, 36, 2) != (0x8000u | 0x0014u))
                continue;
            n++;
            if (rate) *rate = static_cast<uint32_t>(get_be(b, 42, 4));
        }
        return n;
    }

    //! toggles of media_lrclk_o over kGridWindowCycles: the media grid at the
    //! one pin that shows it, a square wave of half the sample rate
    uint32_t media_grid_toggles() {
        dut->m_axis_mac_tx_tready = 1;
        uint32_t n = 0;
        uint8_t prev = dut->media_lrclk_o;
        for (int c = 0; c < kGridWindowCycles; c++) {
            lo(); hi();
            if (dut->media_lrclk_o != prev) { n++; prev = dut->media_lrclk_o; }
        }
        return n;
    }
    static bool grid_same(uint32_t a, uint32_t b) {
        return (a > b ? a - b : b - a) <= 1u;
    }

    // ---- U. a registered Talker attribute, as a bound sink reads it -------
    // ACMPL_STATE (0x6A4) bit 6 is named "TalkerAdvertise registered", and it
    // is the sink-side twin of [T]: the processor publishes the Talker
    // attribute REGISTERED against each bound sink as a two-bit class-D word,
    // tk_reg_state, whose codes are 0 NONE / 1 ADVERTISE / 2 FAILED
    // (protocol-processor hdl/srp/KL_srp_top.sv:211 tk_reg_state_o). It is a CODE, not a
    // one-hot, so the bit-1 read this repository used reported a registered
    // Talker FAILED as an ADVERTISE and a registered ADVERTISE as nothing
    // (#472) - and the register map called the field a structural zero, so
    // neither the documentation nor the RTL was right about it.
    //
    // The registration is REAL, on the MAC RX port, and it needs a real bind
    // first: a sink reports a Talker registration only once it is armed and
    // settled on the exact {stream_id, DA, VID}; since processor #212 a value
    // the port registered before the settle is applied at the settle. So this
    // group binds STREAM_INPUT 0 over ACMP as a controller does - BIND_RX, then
    // play the talker that answers the listener's probe - and only then
    // declares attributes for that stream from the bridge port. It runs after
    // [R] and before [M2], whose reset wipes both the bind and the registration.
    static constexpr uint64_t U_TALKER_EID = 0x001BC50CAC000002ull;
    static constexpr uint64_t U_SID        = 0x0200000000020000ull;
    static constexpr uint16_t U_VID        = 2;      // the only SR VID here
    static constexpr uint8_t  U_DMAC[6]    = {
        0x91, 0xE0, 0xF0, 0x00, 0x2A, 0x02};

    void grade_a_registered_talker_as_a_bound_sink_reads_it() {
        printf("[U] a registered Talker attribute, as a bound sink reads it\n");
        bind_sink_zero_over_acmp();
        //! the armed, unregistered baseline: both registrar bits clear, so
        //! the ADVERTISE arm below cannot pass on a stuck-at-1
        grade_talker_arm("armed, nothing registered", 0);
        register_talker(1, false);                   // JoinIn, Talker Advertise
        grade_talker_arm("Advertise", 1);
        register_talker(1, true);                    // JoinIn, Talker Failed
        grade_talker_arm("Failed", 2);
        register_talker(1, false);                   // back to Advertise
        grade_talker_arm("Advertise again", 1);
    }

    //! BIND_RX (CONNECT_RX_COMMAND, msg 6) for STREAM_INPUT 0, then the
    //! talker half: the CONNECT_TX_RESPONSE that answers the listener's probe
    //! names the stream_id, destination MAC and VLAN the sink settles with,
    //! which is exactly what arms the SRP registrar for that sink.
    void bind_sink_zero_over_acmp() {
        uint8_t f[70];
        memset(f, 0, sizeof f);
        const uint8_t mc[6] = {
            0x91, 0xE0, 0xF0, 0x01, 0x00, 0x00};
        memcpy(f, mc, 6);
        const uint8_t csrc[6] = {
            0x02, 0x11, 0x22, 0x33, 0x44, 0x55};
        memcpy(f + 6, csrc, 6);
        f[12] = 0x22; f[13] = 0xF0; f[14] = 0xFC; f[15] = 0x06;   // BIND_RX
        f[16] = 0x00; f[17] = 44;                                 // status, cdl
        put64be(f + 26, 0xC0FFEE00DEADBEEFull);      // @12 controller
        put64be(f + 34, U_TALKER_EID);               // @20 talker
        put64be(f + 42, TEST_EID);                   // @28 listener = us
        put16be(f + 50, 0);                          // @36 talker unique id
        put16be(f + 52, 0);                          // @38 listener unique id
        put16be(f + 62, 0x0501);                     // @48 sequence_id
        const size_t at = tx_frames.size();
        inject_rx(f, 70, 400);
        run_idle(20000);
        //! the listener's own probe at the named talker: a CONNECT_TX_COMMAND
        //! (msg 0) this harness must echo the sequence_id of, or the response
        //! is not the answer to this probe and the bind never settles
        int pk = -1;
        for (size_t i = tx_frames.size(); i-- > at; ) {
            const std::vector<uint8_t>& b = tx_frames[i].bytes;
            if (classify(tx_frames[i]) == FR_ACMP && b.size() >= 70
                && (b[15] & 0xF) == 0 && get_be(b, 34, 8) == U_TALKER_EID) {
                pk = static_cast<int>(i);
                break;
            }
        }
        ck_true("U: the listener launched a probe at the named talker",
                pk >= 0, pk >= 0 ? "CONNECT_TX_COMMAND seen" : "no probe egressed");
        const uint16_t pseq = (pk >= 0)
            ? static_cast<uint16_t>(get_be(tx_frames[pk].bytes, 62, 2)) : 0;
        memset(f, 0, sizeof f);
        memcpy(f, mc, 6);
        const uint8_t tsrc[6] = {
            0x02, 0x00, 0x00, 0x00, 0x00, 0x02};
        memcpy(f + 6, tsrc, 6);
        f[12] = 0x22; f[13] = 0xF0; f[14] = 0xFC; f[15] = 0x01;   // CONNECT_TX_RESPONSE
        f[16] = 0x00; f[17] = 44;                                 // SUCCESS, cdl
        put64be(f + 18, U_SID);                      // @4  stream_id
        put64be(f + 26, 0xC0FFEE00DEADBEEFull);      // @12 controller
        put64be(f + 34, U_TALKER_EID);               // @20 talker
        put64be(f + 42, TEST_EID);                   // @28 listener = us
        put16be(f + 50, 0);                          // @36 talker unique id
        put16be(f + 52, 0);                          // @38 listener unique id
        memcpy(f + 54, U_DMAC, 6);                   // @40 stream_dest_mac
        put16be(f + 62, pseq);                       // @48 echo the probe's seq
        put16be(f + 66, U_VID);                      // @52 stream_vlan_id
        inject_rx(f, 70, 400);
        run_idle(20000);
        const uint32_t st = axi_read(A_ACMPL_STATE);
        ck("U: the sink is BOUND (0x6A4[3], the class-D record)",
           (st >> 3) & 1u, 1u);
        ck("U: ...and settled on the VLAN this harness named (0x6A4[27:16])",
           (st >> 16) & 0xFFFu, static_cast<uint32_t>(U_VID));
    }

    //! one MSRP Talker attribute for the bound stream, from the bridge port
    void register_talker(int ev, bool failed) {
        uint8_t mf[64];
        const size_t mn = build_msrp_talker(mf, U_SID, ev, failed);
        inject_rx(mf, mn, 400);
        run_idle(3000);                                  // 30 ms
    }

    //! `code` is the processor's tk_reg_state for sink 0 (0 NONE, 1 ADVERTISE,
    //! 2 FAILED); ACMPL_STATE[6] is TRUE for ADVERTISE alone and [7], the
    //! registered-Failed bit beside it, for FAILED alone.
    void grade_talker_arm(const char* what, int code) {
        char w[112];
        const uint32_t st = axi_read(A_ACMPL_STATE);
        printf("  [i]    U %s: ACMPL_STATE 0x6A4 = 0x%08X\n", what, st);
        snprintf(w, sizeof w, "U %s: ACMPL_STATE[6] TalkerAdvertise registered", what);
        ck(w, (st >> 6) & 1u, code == 1 ? 1u : 0u);
        snprintf(w, sizeof w, "U %s: ACMPL_STATE[7] TalkerFailed registered", what);
        ck(w, (st >> 7) & 1u, code == 2 ? 1u : 0u);
        snprintf(w, sizeof w, "U %s: ACMPL_TUID[23:16] MSRP failure code", what);
        ck(w, (axi_read(A_ACMPL_TUID) >> 16) & 0xFFu, code == 2 ? 1u : 0u);
    }

    // ---- GSI. #790: an input's stream fields only while it is settled ------
    // Milan v1.2 5.4.2.10.1, Table 5.9: a Stream Input's stream_id,
    // stream_dest_mac and stream_vlan_id, and STREAM_ID_VALID,
    // STREAM_DEST_MAC_VALID and STREAM_VLAN_ID_VALID, are valid if, and only
    // if, the input is settled: probing_status PROBING_COMPLETED (5.3.8.5,
    // Table 5.5). milan_datapath folds those words from the processor's
    // binding view, which keeps a stream's identity from settle to unbind, so
    // the processor gates them on its committed status (processor #206).
    //
    // The group runs after [U]: it releases [U]'s binding, then drives sink 0
    // over real ACMP through four cases. Bound and probing, before the first
    // answer. Settled. Back in PROBING_PASSIVE after TMR_NO_TK (10 s from the
    // settle, 5.5.3.5.18) with no Talker attribute registered for the stream
    // and the talker never discovered (5.5.3.5.36), the settled stream still
    // in the binding view (ACMPL_STATE 0x6A4: [3] bound, [27:16] its VLAN).
    // Unbound. [M2]'s reset follows.
    //! the stream sink 0 settles on here: no Talker attribute names it
    static constexpr uint64_t G_SID = 0x0200000000020790ull;
    static constexpr uint64_t G_DMAC = 0x91E0F0002A90ull;
    static constexpr uint16_t G_VID = 2;
    //! STREAM_ID_VALID, STREAM_DEST_MAC_VALID and STREAM_VLAN_ID_VALID: byte
    //! 42 of the big-endian flags dword (0x52000000)
    static constexpr uint32_t G_STREAM_FLAGS = 0x52u;
    //! TMR_NO_TK, 10 s (Milan v1.2 5.5.3.5.18 step 4), and a margin
    static constexpr uint64_t G_NO_TK_CYC = 10100ull * PP_MS_CYCLES;
    //! the longest this group waits for any one answer: 200 ms
    static constexpr int G_ANSWER_POLLS = 200;

    //! the index of the latest ACMP frame since `from` with message_type
    //! `msg` about the talker, or -1
    int gsi_last_acmp(size_t from, unsigned msg) {
        for (size_t i = tx_frames.size(); i-- > from; ) {
            const std::vector<uint8_t>& b = tx_frames[i].bytes;
            if (tx_frames[i].end_cycle != 0 && classify(tx_frames[i]) == FR_ACMP
                && b.size() >= 70 && (b[15] & 0xFu) == msg && get_be(b, 34, 8) == U_TALKER_EID)
                return static_cast<int>(i);
        }
        return -1;
    }

    //! BIND_RX (6) or UNBIND_RX (8) for sink 0 at the talker, from the
    //! controller; the response's status, 0xFF when none egressed
    uint32_t gsi_acmp_rx(uint8_t msg, uint16_t seq) {
        uint8_t f[70];
        memset(f, 0, sizeof f);
        put64be(f, 0x91E0F0010000ull << 16);         // DA, the ACMP multicast
        memcpy(f + 6, CTLR_MAC, 6);
        f[12] = 0x22; f[13] = 0xF0; f[14] = 0xFC; f[15] = msg;
        f[17] = 44;                                  // control_data_length
        put64be(f + 26, CTLR_EID);                   // @12 controller
        put64be(f + 34, U_TALKER_EID);               // @20 talker
        put64be(f + 42, TEST_EID);                   // @28 listener = us
        put16be(f + 62, seq);                        // @48 sequence_id
        const size_t at = tx_frames.size();
        inject_rx(f, 70, 400);
        for (int n = 0; n < G_ANSWER_POLLS; n++) {
            run_idle(PP_MS_CYCLES);
            for (size_t i = at; i < tx_frames.size(); i++) {
                const std::vector<uint8_t>& b = tx_frames[i].bytes;
                if (tx_frames[i].end_cycle != 0 && classify(tx_frames[i]) == FR_ACMP
                    && b.size() >= 70 && (b[15] & 0xFu) == static_cast<unsigned>(msg + 1)
                    && get_be(b, 62, 2) == seq)
                    return (b[16] >> 3) & 0x1Fu;
            }
        }
        return 0xFFu;
    }

    //! the talker's SUCCESS CONNECT_TX_RESPONSE to sink 0's latest probe,
    //! naming the stream it settles on
    void gsi_answer_probe(uint16_t pseq) {
        uint8_t f[70];
        memset(f, 0, sizeof f);
        put64be(f, 0x91E0F0010000ull << 16);
        const uint8_t tsrc[6] = {
            0x02, 0x00, 0x00, 0x00, 0x00, 0x02};
        memcpy(f + 6, tsrc, 6);
        f[12] = 0x22; f[13] = 0xF0; f[14] = 0xFC; f[15] = 0x01;   // CONNECT_TX_RESPONSE
        f[17] = 44;                                               // SUCCESS, cdl
        put64be(f + 18, G_SID);                      // @4  stream_id
        put64be(f + 26, CTLR_EID);                   // @12 controller
        put64be(f + 34, U_TALKER_EID);               // @20 talker
        put64be(f + 42, TEST_EID);                   // @28 listener = us
        put64be(f + 54, G_DMAC << 16);               // @40 stream_dest_mac
        put16be(f + 62, pseq);                       // @48 echo the probe's seq
        put16be(f + 66, G_VID);                      // @52 stream_vlan_id
        inject_rx(f, 70, 400);
        run_idle(30 * PP_MS_CYCLES);
    }

    //! GET_STREAM_INFO on STREAM_INPUT 0, solicited: the response, or an
    //! empty frame when none egressed within 200 ms
    std::vector<uint8_t> gsi_input0(uint16_t seq) {
        uint8_t cf[128];
        const uint8_t pl[4] = {
            0x00, 0x05, 0x00, 0x00};                     // STREAM_INPUT 0
        const size_t at = tx_frames.size();
        const size_t cn = build_aecp(cf, 0, TEST_EID, 0x000F, seq, pl, sizeof pl);
        inject_rx(cf, cn, 400);
        for (int n = 0; n < G_ANSWER_POLLS; n++) {
            run_idle(PP_MS_CYCLES);
            for (size_t i = at; i < tx_frames.size(); i++) {
                const std::vector<uint8_t>& b = tx_frames[i].bytes;
                if (tx_frames[i].end_cycle != 0 && classify(tx_frames[i]) == FR_AECP
                    && b.size() >= 42 && get_be(b, 36, 2) == 0x000F && get_be(b, 34, 2) == seq)
                    return b;
            }
        }
        return std::vector<uint8_t>();
    }

    //! one case: probing_status, BOUND, the three flags and their fields
    void grade_gsi_case(const char* tag, uint16_t seq, unsigned pbsta, bool bound, bool settled) {
        char w[160];
        char d[96];
        const std::vector<uint8_t> b = gsi_input0(seq);
        const bool ok = b.size() >= 94 && ((b[16] >> 3) & 0x1Fu) == 0;
        snprintf(w, sizeof w, "[GSI] %s: GET_STREAM_INFO(STREAM_INPUT 0) SUCCESS", tag);
        snprintf(d, sizeof d, "%zu bytes, status %u", b.size(),
                 b.size() > 16 ? static_cast<unsigned>(b[16] >> 3) : 0xFFu);
        ck_true(w, ok, d);
        if (!ok) {
            printf("  [i]    ");
            for (size_t i = 0; i < b.size(); i++) printf("%02X%s", b[i], (i % 16 == 15) ? "\n  [i]    " : " ");
            printf("\n");
            return;
        }
        snprintf(w, sizeof w, "[GSI] %s: probing_status", tag);
        ck(w, b[90] >> 5, pbsta);
        snprintf(w, sizeof w, "[GSI] %s: acmp_status", tag);
        ck(w, b[90] & 0x1Fu, 0u);
        snprintf(w, sizeof w, "[GSI] %s: BOUND", tag);
        ck(w, (b[42] >> 2) & 1u, bound ? 1u : 0u);
        snprintf(w, sizeof w, "[GSI] %s: STREAM_ID_VALID, STREAM_DEST_MAC_VALID and "
                 "STREAM_VLAN_ID_VALID %s", tag, settled ? "set" : "clear");
        ck(w, b[42] & G_STREAM_FLAGS, settled ? G_STREAM_FLAGS : 0u);
        const uint64_t sid = get_be(b, 54, 8);
        snprintf(w, sizeof w, "[GSI] %s: stream_id %s", tag, settled ? "is the talker's" : "is zero");
        snprintf(d, sizeof d, "got 0x%016llX", static_cast<unsigned long long>(sid));
        ck_true(w, sid == (settled ? G_SID : 0), d);
        const uint64_t dmac = get_be(b, 66, 6);
        snprintf(w, sizeof w, "[GSI] %s: stream_dest_mac %s", tag, settled ? "is the talker's" : "is zero");
        snprintf(d, sizeof d, "got 0x%012llX", static_cast<unsigned long long>(dmac));
        ck_true(w, dmac == (settled ? G_DMAC : 0), d);
        snprintf(w, sizeof w, "[GSI] %s: stream_vlan_id %s", tag, settled ? "is the talker's" : "is zero");
        ck(w, static_cast<uint32_t>(get_be(b, 82, 2)), settled ? G_VID : 0u);
    }

    void grade_stream_fields_only_while_settled() {
        printf("[GSI] #790: an input's stream_id, dest MAC and VLAN and their flags only while settled\n");
        ck("[GSI] [U]'s binding released: UNBIND_RX SUCCESS", gsi_acmp_rx(0x08, 0x0790), 0u);

        const size_t at = tx_frames.size();
        ck("[GSI] BIND_RX SUCCESS", gsi_acmp_rx(0x06, 0x0791), 0u);
        grade_gsi_case("sink 0 bound and probing, before the first answer", 0x0792, 2, true, false);
        const int pk = gsi_last_acmp(at, 0x0);
        ck_true("[GSI] the listener probed the talker", pk >= 0,
                pk >= 0 ? "CONNECT_TX_COMMAND seen" : "no probe egressed");
        gsi_answer_probe(pk >= 0 ? static_cast<uint16_t>(get_be(tx_frames[pk].bytes, 62, 2)) : 0);
        const uint64_t t_settle = cycle_count;
        grade_gsi_case("sink 0 settled", 0x0793, 3, true, true);
        uint32_t st = axi_read(A_ACMPL_STATE);
        ck("[GSI] settled: the binding view names the stream's VLAN (0x6A4[27:16])",
           (st >> 16) & 0xFFFu, G_VID);

        while (cycle_count - t_settle < G_NO_TK_CYC) run_idle(10000);
        const size_t at2 = tx_frames.size();
        grade_gsi_case("sink 0 back in PROBING_PASSIVE after TMR_NO_TK, the stale ID", 0x0794, 1,
                       true, false);
        st = axi_read(A_ACMPL_STATE);
        ck("[GSI] passive: still BOUND (0x6A4[3])", (st >> 3) & 1u, 1u);
        ck("[GSI] passive: the binding view still names the settled stream's VLAN (0x6A4[27:16])",
           (st >> 16) & 0xFFFu, G_VID);
        ck_true("[GSI] passive: no talker discovered, so no new probe", gsi_last_acmp(at2, 0x0) < 0,
                "no CONNECT_TX_COMMAND since the timeout");

        ck("[GSI] UNBIND_RX SUCCESS", gsi_acmp_rx(0x08, 0x0795), 0u);
        grade_gsi_case("sink 0 unbound after it settled", 0x0796, 0, false, false);
        st = axi_read(A_ACMPL_STATE);
        ck("[GSI] unbound: the binding view is cleared (0x6A4[3], [27:16])",
           st & 0x0FFF0008u, 0u);
    }

    // ---- M2. HEAL BEFORE ANSWER: the silicon arrangement, end to end ------
    // (r49a/w3a, 2026-08-15: the store parks at boot - pre-handover the DFI
    //  gate refuses the memory - and the loader lands the image AFTER. On
    //  the old order the FIRST wire command answered its miss from the
    //  parked state and only the SECOND was served: a first READ_DESCRIPTOR
    //  came back BAD_ARGUMENTS on w3a, a first GET_COUNTERS came back
    //  NO_SUCH_DESCRIPTOR on r49a. No suite ever built this arrangement -
    //  the image was always in memory before the first clock - which is why
    //  sim stayed green while silicon raced. This section IS the silicon
    //  sequence: park, hand the memory over, then demand the FIRST
    //  locate-bearing command be served.)
    void grade_heal_before_answer() {
        printf("[M2] heal-before-answer: park, hand over, first command serves\n");
        mem_answering = false;                 // pre-handover: memory refused
        do_reset();                            // the boot walk parks
        // re-provision (the reset wiped the CSR plane)
        axi_write(A_MAC_ALO, STA_MAC_LO);
        axi_write(A_MAC_AHI, STA_MAC_HI);
        axi_write(A_ADP_EIDLO, static_cast<uint32_t>(TEST_EID & 0xFFFFFFFFu));
        axi_write(A_ADP_EIDHI, static_cast<uint32_t>(TEST_EID >> 32));
        axi_write(A_ADP_MDLLO, static_cast<uint32_t>(TEST_MODEL & 0xFFFFFFFFu));
        axi_write(A_ADP_MDLHI, static_cast<uint32_t>(TEST_MODEL >> 32));
        axi_write(A_PP_CTRL, 0x1);             // entity_enable
        // let the walk burn its watchdog into the parked fault
        for (int r = 0; r < 6; r++) run_idle(20000);
        mem_answering = true;                  // HANDOVER: memory + image now
        // the firmware starts the restore walk once the image is in place
        // (the AEM image before nvm_boot()); since processor pin d352bbaa AECP
        // is held until the D3 walk's terminal, and that walk's LOCATE proves
        // the image the store parked on, so the store heals before any wire
        // command can reach it
        ck_true("M2: the restore walk after the handover proves the image and sequences",
                restore_walk_completes(), "restore_done");
        // the FIRST locate-bearing command after the handover must SERVE
        uint8_t cf[128];
        size_t at = tx_frames.size();
        size_t cn = build_read_desc(cf, 0, DTY_ENTITY_C, 0, 0x0301);
        inject_rx(cf, cn, 400);
        for (int r = 0; r < 4; r++) run_idle(20000);
        int k = -1;
        for (size_t i = tx_frames.size(); i-- > at; )
            if (classify(tx_frames[i]) == FR_AECP) { k = static_cast<int>(i); break; }
        ck_true("M2: the FIRST post-handover command was answered", k >= 0,
                k >= 0 ? "an AECPDU egressed" : "SILENCE");
        if (k >= 0) {
            const std::vector<uint8_t>& b = tx_frames[k].bytes;
            ck("M2: ...and SERVED, not sacrificed to the re-arm (status)",
               (b[16] >> 3) & 0x1F, 0u);
            ck("M2: the ENTITY descriptor's cdl (12 + 4 + 40)",
               static_cast<uint32_t>(((static_cast<unsigned>(b[16]) & 7) << 8) | b[17]), 56u);
            //! the hand image's ENTITY body is the seed pattern (desc_bytes:
            //! seed 0xA0, byte i = seed + i), so descriptor bytes 4..7 on
            //! the wire (frame 46..49) must read A4 A5 A6 A7 - the IMAGE'S
            //! OWN bytes, proving the walk that served this command is the
            //! one that read the freshly handed-over memory
            ck("M2: the served bytes are the image's (seed body @4..7)",
               static_cast<uint32_t>(get_be(b, 46, 4)), 0xA4A5A6A7u);
        }
        // the SECOND command serves too, and the counters path is sane
        at = tx_frames.size();
        {
            uint8_t pl[4] = {
                0x00, 0x05, 0x00, 0x00};   // STREAM_INPUT 0
            cn = build_aecp(cf, 0, TEST_EID, 0x0029, 0x0302, pl, sizeof pl);
            inject_rx(cf, cn, 400);
            for (int r = 0; r < 4; r++) run_idle(20000);
        }
        k = -1;
        for (size_t i = tx_frames.size(); i-- > at; )
            if (classify(tx_frames[i]) == FR_AECP) { k = static_cast<int>(i); break; }
        ck_true("M2: the second command (GET_COUNTERS) answered", k >= 0,
                k >= 0 ? "an AECPDU egressed" : "SILENCE");
        if (k >= 0) {
            const std::vector<uint8_t>& b = tx_frames[k].bytes;
            ck("M2: GET_COUNTERS STREAM_INPUT 0 is SUCCESS",
               (b[16] >> 3) & 0x1F, 0u);
            ck("M2: ...with the twelve-counter mask, not a raced zero",
               static_cast<uint32_t>(get_be(b, 42, 4)), 0x00000FFFu);
        }
    }

    //! Arms a restore walk and waits for PP_STAT[2] restore_done, on the same
    //! budget [P] gives its own walk. Returns false when the walk never
    //! terminates, so a wedged walk is a graded failure and not a hang. The
    //! entity enable, PP_CTRL[0], is left as it stands.
    bool restore_walk_completes() {
        axi_write(A_PP_CTRL, axi_read(A_PP_CTRL) | 0x2u);  // restore_go
        for (int i = 0; i < 200; i++) {
            run_idle(64);
            if ((axi_read(A_PP_STAT) >> 2) & 1) return true;
        }
        return false;
    }

    // ---- P3. THE DEVICE ERROR WIRE, WHICH ONLY THIS TOP CAN SEE -----------
    // KL_nvm_backend refuses a record that does not fit the CONFIGURED image
    // span (S_IDLE goes to S_ERR when span_ok_w is low) and
    // answers with dev_err_o. KL_pp_shadow carries that pulse on nvm_err_w
    // into the processor's nvm_dev_err_i, and the port turns it
    // into the one terminal result the restore walk retires on.
    //
    // NOTHING ELSE GRADES THAT CONNECTION. The donor's tb/nvm_port drives a
    // synthetic device, tb/verilator/nvm_backend drives the backend as its own
    // top, and neither elaborates this wrapper, so a build with
    // `.nvm_dev_err_i` tied low is invisible to both. It is invisible to the
    // sections above too: they never configure an image, so the backend never
    // reaches its span check and never has an error to deliver. Removing that
    // one connection leaves every standing check in this file green.
    //
    // THE PROVOCATION IS A ONE-BYTE IMAGE. Writing PP_NVM_SEL = 1 selects the
    // backend's IMG_LEN register and PP_NVM_DATA = 1 gives it a length of one
    // byte: configured (img_configured_w high) but far too small to hold any framed
    // record, so the FIRST record the walk asks for fails span_ok_w in S_IDLE
    // and is refused before any main-memory access. That matters here, because
    // this harness models no bridge on the backend's memory face - the reason
    // [P2] says an image LENGTH is the one word it must not write - and a
    // rejection that needed one would stall instead of answering.
    //
    // WHY IT RUNS LAST. It leaves a configured length behind and it resets the
    // plane twice, so every phase that needs the provisioned CSR window must
    // already have run.
    //
    // WHAT IT DOES NOT DECIDE. Until processor pin d352bbaa a completed walk
    // that validated zero records reported blank and fail together, whatever
    // ended it (the donor #20 collapse). Since that pin the processor's
    // combined restore_blank_o never reads 1 with its fail, so the refusal
    // reads fail and NOT blank, while empty media behind no validated image
    // still reads blank beside the wrapper's blind-walk fail. This phase
    // defines no error-status policy of its own. What it grades is delivery
    // and retirement: the refusal must ARRIVE, the walk must terminate rather
    // than wedge, the result must not read as a successful restore, and the
    // shared reset must retire it and leave a legitimate blank READ usable.
    void grade_backend_rejection_reaches_the_processor() {
        printf("[P3] saved state: a real backend refusal must reach the processor\n");
        do_reset();
        axi_write(A_PP_NVM_SEL, 1u);                     // backend register 1 = IMG_LEN
        axi_write(A_PP_NVM_DATA, 1u);                    // one byte: configured, unusable
        ck("PP_NVM_SEL reads back the IMG_LEN index",
           axi_read(A_PP_NVM_SEL) & 0x3Fu, 1u);
        ck("PP_NVM_DATA reads back the one-byte image length",
           axi_read(A_PP_NVM_DATA), 1u);
        ck("P3: the reset retired [M2]'s walk, so this result is a NEW one",
           (axi_read(A_PP_STAT) >> 2) & 1, 0u);

        const bool refused_walk_done = restore_walk_completes();
        const uint32_t xstat = axi_read(A_PP_STAT);
        printf("  [i]    PP_STAT 0x924 = 0x%08X after a refused image (backed %u "
               "blank %u alarm %u fail %u done %u)\n", xstat, (xstat >> 6) & 1,
               (xstat >> 7) & 1, (xstat >> 4) & 1, (xstat >> 3) & 1, (xstat >> 2) & 1);
        //! THE NAMED COMPLETION OBLIGATION. Tie `.nvm_dev_err_i` low in
        //! KL_pp_shadow and the refusal never arrives: the walk stops with
        //! restore_done clear and this check is the one that goes red.
        ck_true("P3: the backend refusal reaches the processor and retires the walk",
                refused_walk_done,
                refused_walk_done ? "restore_done set" : "restore_done never set");
        ck("P3: a refused image is NOT reported as a successful restore",
           (xstat >> 3) & 1, 1u);
        //! the combined blank never reads 1 with the processor's fail (processor
        //! pin d352bbaa): a refusal that loses the saved record is not a clean
        //! first boot
        ck("P3: ...and does not read blank (fail, not an empty first boot)",
           (xstat >> 7) & 1, 0u);
        ck("P3: nothing was committed, so nothing is dirty",
           (xstat >> 8) & 1, 0u);

        // The shared reset is the one both children take (u_pp and u_nvm
        // in KL_pp_shadow.sv), so it must retire the failed operation on both ends and
        // leave the device face serviceable.
        do_reset();
        ck("P3: the shared reset retires the terminal result",
           (axi_read(A_PP_STAT) >> 2) & 1, 0u);
        const bool blank_walk_done = restore_walk_completes();
        ck_true("P3: a legitimate blank READ still completes after the reset",
                blank_walk_done,
                blank_walk_done ? "restore_done set" : "restore_done never set");
        ck("P3: ...and that walk is blank, not a restore",
           (axi_read(A_PP_STAT) >> 7) & 1, 1u);
    }

    // ---- RB. THE END-STATION RESET ON AN AECP REBOOT (#787) ----------------
    // The whole request-to-reset path on the real wiring: a controller's
    // REBOOT of ENTITY 0 on the MAC RX port; the processor's SUCCESS
    // response, its notification to the other registered controller and,
    // where advertising, ENTITY_DEPARTING (IEEE 1722.1-2021 7.4.43, Milan
    // v1.2 5.6.3.3, 5.6.3.5.8); its reboot_req_o through KL_pp_shadow into
    // milan_datapath; and KL_reboot_ctrl's PHY hold and IPROG words at the
    // datapath's own ports (docs/design/REBOOT_RESET.md). The frames are
    // graded where they leave the MAC model above, not at the datapath's
    // port: each must be whole on the wire before the PHY hold. Four
    // REBOOTs, each from reset:
    //   advertising, a second controller registered: the response, the
    //     notification and ENTITY_DEPARTING in that order, then the hold, the
    //     IPROG words and their retry. KL_maap probes throughout, a source
    //     the processor's own transmit gate does not stop.
    //   not advertising: no DEPARTING, and the hold still waits for the last
    //     frame the port started.
    //   a dead transmit clock: nothing leaves, and the hold still rises, at
    //     the egress bound.
    //   an open capture: the firmware may be writing the flash, so the IPROG
    //     words wait for the end of that capture (#1210).
    // This harness has no flash writer, so nvm_backed is 0 and the drain ends
    // at once; the drain's other arms are tb/verilator/reboot_ctrl's. The
    // waits are the shipping ones (3,500 ms of hold) at the harness
    // millisecond of PP_MS_CYCLES clocks, which is also the datapath tick's
    // (AMR_MS_CYC_P = PP_TIM_DIV_US_P x PP_TIM_DIV_MS_P). A REBOOT the
    // processor refuses must reset nothing.
    //! the documented hold (docs/design/REBOOT_RESET.md), an independent literal
    static constexpr uint64_t RB_HOLD_MS = 3500;
    //! the egress bound milan_datapath's default MAC statement derives with
    //! its control frame FIFO (#1115), an independent literal: 32,768 octets
    //! in the MAC and 25,344 ahead of it (256 beats, each 8 octets, an
    //! 84-octet envelope and the gasket's 512 clocks at 100 MHz, 7 octet
    //! times at 10 Mb/s) at 10 Mb/s: 464,896 bits at 10,000 bits per
    //! millisecond is 47 ms rounded up, plus the quiet millisecond
    static constexpr uint64_t RB_EGRESS_MS = 48;
    //! the model's line in [RB]: a control frame stays in the MAC for longer
    //! than the two ticks an egress wait that ignored the MAC would last
    static constexpr uint64_t RB_OCTET_CYCLES = 4;
    //! the IPROG words, each byte bit-reversed for ICAPE2's X32 bus: dummy,
    //! sync, NOOP, write WBSTAR, 0, write CMD, IPROG, NOOP (0xFFFFFFFF,
    //! 0xAA995566, 0x20000000, 0x30020001, 0, 0x30008001, 0xF, 0x20000000)
    static constexpr uint32_t RB_WORDS[8] = {
        0xFFFFFFFFu, 0x5599AA66u, 0x04000000u, 0x0C400080u,
        0x00000000u, 0x0C000180u, 0x000000F0u, 0x04000000u};

    //! REBOOT `seq`'s answer: an AEM_RESPONSE with command_type REBOOT and
    //! u = 0, so neither the command nor the notification
    bool is_reboot_answer(const TxFrame& t, uint16_t seq) {
        return classify(t) == FR_AECP && t.bytes.size() >= 38 && (t.bytes[15] & 0x0F) == 1
            && get_be(t.bytes, 34, 2) == seq && get_be(t.bytes, 36, 2) == 0x002A;
    }

    //! The processor raises its request once the response has left it, and the
    //! control frame FIFO and the gasket's gap (#1115) can still hold the
    //! response then: it is waited for at the port until the PHY hold.
    std::vector<uint8_t> reboot_command(uint16_t index, uint16_t seq) {
        uint8_t frame[96];
        uint8_t pl[4];
        put16be(pl + 0, 0x0000);                 // descriptor_type ENTITY
        put16be(pl + 2, index);                  // descriptor_index
        const size_t at = tx_frames.size();
        const size_t n = build_aecp(frame, 0, TEST_EID, 0x002A, seq, pl, sizeof pl);
        inject_rx(frame, n, 400);
        for (int i = 0; i < 400 && !rb.hold_seen; ++i) {
            run_idle(64);
            for (size_t k = at; k < tx_frames.size(); ++k)
                if (is_reboot_answer(tx_frames[k], seq)) return tx_frames[k].bytes;
        }
        return {};
    }

    //! REBOOT `seq`'s answer at the port, among the frames from `at` on: it
    //! comes once, and before the PHY hold where the REBOOT is accepted
    void grade_reboot_answered_once(const char* tag, size_t at, uint16_t seq, bool accepted) {
        unsigned answers = 0;
        uint64_t end = 0;
        for (size_t k = at; k < tx_frames.size(); ++k) {
            if (!is_reboot_answer(tx_frames[k], seq)) continue;
            ++answers;
            end = tx_frames[k].end_cycle;
        }
        char w[160];
        snprintf(w, sizeof w, "RB %s: the REBOOT is answered exactly once at the port", tag);
        ck(w, answers, 1u);
        if (!accepted) return;
        snprintf(w, sizeof w, "RB %s: ...and the answer ends before the PHY hold rises", tag);
        ck_true(w, end != 0 && rb.hold_seen && end < rb.hold_rise, "order");
    }

    //! the [RB] REBOOT's three frames as the wire carried them, in the
    //! frames the MAC model sent from `from` on
    struct RbWire {
        uint64_t resp_end = 0;   //! the SUCCESS response's last octet
        uint64_t ntf_end = 0;    //! the REBOOT notification to C2's
        uint64_t dep_end = 0;    //! the first ENTITY_DEPARTING's
        unsigned deps = 0;       //! ENTITY_DEPARTINGs on the wire
        uint64_t last_end = 0;   //! the last octet before the PHY hold
    };
    RbWire reboot_wire(size_t from, uint16_t seq) {
        RbWire r;
        for (size_t k = from; k < mac.wire.size(); ++k) {
            const WireFrame& w = mac.wire[k];
            TxFrame t;
            t.bytes = w.bytes;
            const FrClass c = classify(t);
            if (is_reboot_answer(t, seq) && r.resp_end == 0) r.resp_end = w.end;
            //! command_type REBOOT with u = 1: the notification
            if (c == FR_AECP && t.bytes.size() >= 38 && get_be(t.bytes, 36, 2) == 0x802A
                && memcmp(t.bytes.data(), C2_MAC, 6) == 0 && r.ntf_end == 0)
                r.ntf_end = w.end;
            if (c == FR_ADP && (t.bytes[15] & 0x0F) == 1) {
                ++r.deps;
                if (r.dep_end == 0) r.dep_end = w.end;
            }
            if (!rb.hold_seen || w.end < rb.hold_rise) r.last_end = std::max(r.last_end, w.end);
        }
        return r;
    }

    //! the order and completeness every REBOOT owes the wire before the PHY
    //! hold, and the hold's distance from the last frame
    void grade_reboot_on_the_wire(const char* tag, const RbWire& r, size_t cut_at,
                                  size_t lost_at, bool advertising) {
        char w[160];
        const uint64_t hold = rb.hold_rise;
        snprintf(w, sizeof w, "RB %s: the PHY hold rises", tag);
        ck_true(w, rb.hold_seen, "o_reboot_phy_hold");
        snprintf(w, sizeof w, "RB %s: the PHY hold follows the processor's REBOOT request", tag);
        ck_true(w, rb.req_seen && rb.hold_seen && hold > rb.req_rise, "order");
        //! the controller's request is the processor's, which rises once the
        //! last frame has left the processor: its wait never starts earlier
        snprintf(w, sizeof w, "RB %s: the reset controller starts on the processor's request, not before",
                 tag);
        ck_true(w, rb.req_seen && rb.start_seen && rb.start_at >= rb.req_rise, "order");
        snprintf(w, sizeof w, "RB %s: the SUCCESS response leaves the MAC whole before the PHY hold", tag);
        ck_true(w, r.resp_end != 0 && r.resp_end < hold, "on the wire");
        snprintf(w, sizeof w, "RB %s: the notification to the other registered controller "
                 "leaves after it, before the PHY hold", tag);
        ck_true(w, r.ntf_end > r.resp_end && r.ntf_end < hold, "on the wire");
        if (advertising) {
            snprintf(w, sizeof w, "RB %s: ENTITY_DEPARTING leaves after the notification, "
                     "before the PHY hold", tag);
            ck_true(w, r.dep_end > r.ntf_end && r.dep_end < hold, "on the wire");
        } else {
            snprintf(w, sizeof w, "RB %s: no ENTITY_DEPARTING reaches the wire", tag);
            ck(w, r.deps, 0u);
        }
        snprintf(w, sizeof w, "RB %s: the PHY hold cuts no frame on the wire", tag);
        ck(w, static_cast<uint32_t>(mac.cut.size() - cut_at), 0u);
        snprintf(w, sizeof w, "RB %s: ...and leaves none in the MAC", tag);
        ck(w, static_cast<uint32_t>(mac.lost.size() - lost_at), 0u);
        printf("  [i]    RB %s: request %llu, last frame off the wire %llu, PHY hold %llu\n", tag,
               static_cast<unsigned long long>(rb.req_rise),
               static_cast<unsigned long long>(r.last_end),
               static_cast<unsigned long long>(hold));
        snprintf(w, sizeof w, "RB %s: the PHY hold rises more than one millisecond after the "
                 "last frame left the MAC", tag);
        ck_true(w, rb.hold_seen && r.last_end != 0 && hold > r.last_end + PP_MS_CYCLES, "quiet");
        snprintf(w, sizeof w, "RB %s: ...and at most two ticks and eight clocks after it", tag);
        ck_true(w, rb.hold_seen && hold <= r.last_end + 2 * PP_MS_CYCLES + 8, "observed");
        snprintf(w, sizeof w, "RB %s: ...and inside the egress bound of the request", tag);
        ck_true(w, rb.hold_seen && hold <= rb.req_rise + (RB_EGRESS_MS + 1) * PP_MS_CYCLES + 4,
                "bound");
    }

    void grade_reboot_burst(const char* tag, size_t first, uint64_t entry,
                            uint64_t hold_cycles_min, uint64_t hold_cycles_max) {
        char w[160];
        snprintf(w, sizeof w, "RB %s: eight IPROG words are recorded", tag);
        const bool present = rb.words.size() >= first + 8;
        ck_true(w, present, present ? "eight words" : "fewer than eight words");
        if (!present) return;
        bool consecutive = true;
        bool exact = true;
        for (size_t k = 0; k < 8; ++k) {
            consecutive = consecutive && rb.words[first + k].first == rb.words[first].first + k;
            exact = exact && rb.words[first + k].second == RB_WORDS[k];
        }
        snprintf(w, sizeof w, "RB %s: CSIB is low for exactly eight consecutive clocks", tag);
        ck_true(w, consecutive && (rb.words.size() == first + 8
                                   || rb.words[first + 8].first > rb.words[first].first + 8),
                "eight in a row");
        snprintf(w, sizeof w, "RB %s: dummy, sync, NOOP, WBSTAR, 0, CMD, IPROG, NOOP, "
                 "bits reversed per byte", tag);
        ck_true(w, exact, exact ? "the sequence" : "a word differs");
        const uint64_t hold = rb.words[first].first - entry;
        printf("  [i]    RB %s: %llu clocks of PHY hold before the words, bound (%llu, %llu]\n",
               tag, static_cast<unsigned long long>(hold),
               static_cast<unsigned long long>(hold_cycles_min),
               static_cast<unsigned long long>(hold_cycles_max));
        snprintf(w, sizeof w, "RB %s: the PHY is held more than 3,500 ms before the words", tag);
        ck_true(w, hold > hold_cycles_min, "the hold");
        snprintf(w, sizeof w, "RB %s: ...and at most one tick more", tag);
        ck_true(w, hold <= hold_cycles_max, "the hold");
    }

    //! a fresh entity for each [RB] REBOOT: reset, identity, the boot restore
    //! walk, then the MAC model's [RB] line and a new observation
    bool reboot_from_reset(const char* tag, bool with_image = false) {
        do_reset();
        mac.octet_cycles = RB_OCTET_CYCLES;
        rb = RebootObs{};
        provision_the_identity_before_enable();
        if (with_image) load_a_one_byte_image();
        const bool walk = restore_walk_completes();
        char w[160];
        snprintf(w, sizeof w, "RB %s: the boot restore walk ends, so AECP serves", tag);
        ck_true(w, walk, walk ? "restore_done set" : "restore_done never set");
        return walk;
    }

    void grade_reboot_resets_the_end_station() {
        printf("[RB] AECP REBOOT -> reboot_req -> every frame on the wire -> PHY hold -> "
               "IPROG on the ICAPE2 port\n");
        ck("RB no cycle of the run before the REBOOT held the PHY",
           static_cast<uint32_t>(rb.early_hold), 0u);
        ck("RB no cycle of the run before the REBOOT dropped CSIB",
           static_cast<uint32_t>(rb.early_csib), 0u);
        reboot_from_reset("advertising");
        //! advertising, so the REBOOT's SHUTDOWN sends ENTITY_DEPARTING
        axi_write(A_PP_CTRL, 0x1);
        const uint64_t rb_enable_at = cycle_count;
        const size_t adv_at = tx_frames.size();
        bool advertised = false;
        for (uint64_t c = 0; c < 4000 * PP_MS_CYCLES && !advertised; c += 64) {
            run_idle(64);
            for (size_t k = adv_at; k < tx_frames.size(); ++k)
                advertised = advertised || (classify(tx_frames[k]) == FR_ADP
                                            && (tx_frames[k].bytes[15] & 0x0F) == 0);
        }
        printf("  [i]    RB first ENTITY_AVAILABLE %llu clocks after the enable\n",
               static_cast<unsigned long long>(cycle_count - rb_enable_at));
        ck_true("RB the entity advertises before the REBOOT", advertised, "ENTITY_AVAILABLE");
        //! the notification's recipient (an unsolicited notification never
        //! goes to its requester), and a frame source the processor's own
        //! transmit gate does not stop: KL_maap's probes, which the egress
        //! account must count like any other frame
        register_c2(0x0024, 0x0B10);
        axi_write(A_MAAP_CTRL, (DECLARATION_OUTPUTS << 8) | 1);
        rb.armed = true;

        // a REBOOT the processor refuses resets nothing
        const size_t refused_at = tx_frames.size();
        const std::vector<uint8_t> refused = reboot_command(1, 0x0B01);
        ck("RB REBOOT of ENTITY 1 is answered NO_SUCH_DESCRIPTOR",
           refused.size() >= 38 ? (refused[16] >> 3) & 31u : 255u, 2u);
        run_idle(50 * PP_MS_CYCLES);
        ck("RB ...and raises no request", rb.req_seen, 0u);
        ck("RB ...and holds no PHY", rb.hold_seen, 0u);
        ck("RB ...and sends no IPROG word", static_cast<uint32_t>(rb.words.size()), 0u);

        // the REBOOT of ENTITY 0
        const size_t at = tx_frames.size();
        const size_t wire_at = mac.wire.size();
        const size_t cut_at = mac.cut.size();
        const size_t lost_at = mac.lost.size();
        const std::vector<uint8_t> resp = reboot_command(0, 0x0B02);
        const bool answered = resp.size() >= 42;
        ck_true("RB REBOOT of ENTITY 0 is answered", answered, answered ? "response" : "none");
        if (answered) {
            grade_common(resp, "RB SUCCESS", 0x002A, 0x0B02, 1);
            ck("RB SUCCESS: status SUCCESS", (resp[16] >> 3) & 31u, 0u);
            grade_len(resp, "RB SUCCESS", 4);
            ck("RB SUCCESS: {ENTITY, 0} echoed",
               static_cast<uint32_t>(get_be(resp, 38, 4)), 0u);
        }
        const uint64_t limit = (2 * (RB_HOLD_MS + 1) + RB_EGRESS_MS + 100) * PP_MS_CYCLES;
        for (uint64_t c = 0; c < limit && rb.words.size() < 16; c += 64) run_idle(64);

        //! the refused REBOOT's count ends here too: a second answer to it
        //! can come during the accepted one
        grade_reboot_answered_once("refused", refused_at, 0x0B01, false);
        grade_reboot_answered_once("advertising", at, 0x0B02, true);
        uint64_t resp_end = 0;
        uint64_t dep_end = 0;
        for (size_t k = at; k < tx_frames.size(); ++k) {
            const TxFrame& t = tx_frames[k];
            if (is_reboot_answer(t, 0x0B02)) resp_end = t.end_cycle;
            if (classify(t) == FR_ADP && (t.bytes[15] & 0x0F) == 1 && dep_end == 0)
                dep_end = t.end_cycle;
        }
        ck_true("RB the processor raises its REBOOT request", rb.req_seen, "reboot_req_o");
        ck_true("RB at the port: the request follows the SUCCESS response's last byte",
                resp_end != 0 && rb.req_rise > resp_end, "order");
        //! the request can rise while ENTITY_DEPARTING is still stored whole in
        //! the control frame FIFO ahead of the port (#1115); the egress wait
        //! counts it there, so it reaches the port before the hold
        ck_true("RB at the port: ENTITY_DEPARTING leaves the port before the PHY hold",
                dep_end != 0 && rb.hold_seen && dep_end < rb.hold_rise, "order");
        ck("RB no flash writer is live in this harness (nvm_backed 0)", rb.backed_at_req, 0u);
        grade_reboot_on_the_wire("advertising", reboot_wire(wire_at, 0x0B02), cut_at, lost_at,
                                 true);
        grade_reboot_burst("first IPROG", 0, rb.hold_rise, RB_HOLD_MS * PP_MS_CYCLES,
                           (RB_HOLD_MS + 1) * PP_MS_CYCLES);
        if (rb.words.size() >= 16)
            grade_reboot_burst("retry", 8, rb.words[0].first + 8, RB_HOLD_MS * PP_MS_CYCLES,
                               (RB_HOLD_MS + 1) * PP_MS_CYCLES);
        else
            ck_true("RB retry: the words repeat after another hold", false, "no second burst");
        ck("RB the PHY hold stays up to the end of the run", rb.hold_dropped, 0u);

        grade_reboot_without_advertising();
        grade_reboot_with_a_dead_transmit_clock();
        grade_reboot_during_a_save();
    }

    //! Milan v1.2 Table 5.51: an entity that does not advertise sends no
    //! ENTITY_DEPARTING, and the PHY hold still waits for the frames the
    //! port has started
    void grade_reboot_without_advertising() {
        reboot_from_reset("not advertising");
        register_c2(0x0024, 0x0B20);
        rb.armed = true;
        const size_t at = tx_frames.size();
        const size_t wire_at = mac.wire.size();
        const size_t cut_at = mac.cut.size();
        const size_t lost_at = mac.lost.size();
        const std::vector<uint8_t> resp = reboot_command(0, 0x0B21);
        ck("RB not advertising: REBOOT of ENTITY 0 is answered SUCCESS",
           resp.size() >= 38 ? (resp[16] >> 3) & 31u : 255u, 0u);
        const uint64_t limit = (RB_EGRESS_MS + 10) * PP_MS_CYCLES;
        for (uint64_t c = 0; c < limit && !rb.hold_seen; c += 16) run_idle(16);
        run_idle(10 * PP_MS_CYCLES);
        grade_reboot_answered_once("not advertising", at, 0x0B21, true);
        ck_true("RB not advertising: the processor raises its REBOOT request", rb.req_seen,
                "reboot_req_o");
        unsigned port_deps = 0;
        size_t last_started = tx_frames.size();
        for (size_t k = at; k < tx_frames.size(); ++k) {
            if (classify(tx_frames[k]) == FR_ADP && (tx_frames[k].bytes[15] & 0x0F) == 1)
                ++port_deps;
            if (rb.hold_seen && tx_frames[k].start_cycle < rb.hold_rise) last_started = k;
        }
        ck("RB not advertising: no ENTITY_DEPARTING at the port either", port_deps, 0u);
        const RbWire r = reboot_wire(wire_at, 0x0B21);
        grade_reboot_on_the_wire("not advertising", r, cut_at, lost_at, false);
        //! the last frame the port started is the last one the wire carried
        bool sent = false;
        if (last_started < tx_frames.size())
            for (size_t k = wire_at; k < mac.wire.size(); ++k)
                sent = sent || (mac.wire[k].bytes == tx_frames[last_started].bytes
                                && mac.wire[k].end == r.last_end);
        ck_true("RB not advertising: the PHY hold waits for the last frame the port started",
                sent, "its last octet is the last before the hold");
    }

    //! a MAC whose transmit clock has stopped never sends what it holds: the
    //! egress wait ends at its bound, and the PHY hold still rises
    void grade_reboot_with_a_dead_transmit_clock() {
        reboot_from_reset("dead transmit clock");
        rb.armed = true;
        mac.dead = true;
        const size_t at = tx_frames.size();
        const size_t wire_at = mac.wire.size();
        const std::vector<uint8_t> resp = reboot_command(0, 0x0B31);
        ck("RB dead transmit clock: REBOOT of ENTITY 0 is answered SUCCESS at the port",
           resp.size() >= 38 ? (resp[16] >> 3) & 31u : 255u, 0u);
        const uint64_t limit = (RB_EGRESS_MS + 10) * PP_MS_CYCLES;
        for (uint64_t c = 0; c < limit && !rb.hold_seen; c += 16) run_idle(16);
        run_idle(10 * PP_MS_CYCLES);
        grade_reboot_answered_once("dead transmit clock", at, 0x0B31, true);
        mac.dead = false;
        ck_true("RB dead transmit clock: the processor raises its REBOOT request", rb.req_seen,
                "reboot_req_o");
        ck("RB dead transmit clock: nothing reaches the wire",
           static_cast<uint32_t>(mac.wire.size() - wire_at), 0u);
        ck_true("RB dead transmit clock: the PHY hold still rises", rb.hold_seen,
                "o_reboot_phy_hold");
        const uint64_t waited = rb.hold_rise - rb.req_rise;
        printf("  [i]    RB dead transmit clock: %llu clocks from the request to the PHY hold, "
               "bound (%llu, %llu]\n", static_cast<unsigned long long>(waited),
               static_cast<unsigned long long>(RB_EGRESS_MS * PP_MS_CYCLES),
               static_cast<unsigned long long>((RB_EGRESS_MS + 1) * PP_MS_CYCLES + 4));
        ck_true("RB dead transmit clock: ...more than the 48 ms egress bound after the request",
                rb.hold_seen && waited > RB_EGRESS_MS * PP_MS_CYCLES, "the bound");
        ck_true("RB dead transmit clock: ...and at most one tick and four clocks more",
                rb.hold_seen && waited <= (RB_EGRESS_MS + 1) * PP_MS_CYCLES + 4, "the bound");
    }

    //! the writer's boot load, which a capture needs, over the smallest image:
    //! every record the walk asks for is past its end, so nothing reaches the
    //! memory face, which this harness does not model ([P3])
    void load_a_one_byte_image() {
        axi_write(A_PP_NVM_SEL, 0u);
        axi_write(A_PP_NVM_DATA, 0x1000u);
        axi_write(A_PP_NVM_SEL, 1u);
        axi_write(A_PP_NVM_DATA, 1u);
        axi_write(A_PP_NVM_SEL, 3u);
        axi_write(A_PP_NVM_DATA, 1u << 4);               // the image is valid
        axi_write(A_PP_NVM_STAT, 1u << 6);               // RELOAD
    }

    //! the writer holds a capture open while it writes the flash, and the
    //! reload reads the flash: no IPROG word before the capture's end (#1210)
    void grade_reboot_during_a_save() {
        reboot_from_reset("open capture", true);
        axi_write(A_PP_NVM_STAT, 1u << 3);               // ARM
        ck("RB open capture: the backend holds it", (axi_read(A_PP_NVM_STAT) >> 16) & 1, 1u);
        rb.armed = true;
        const std::vector<uint8_t> resp = reboot_command(0, 0x0B41);
        ck("RB open capture: REBOOT of ENTITY 0 is answered SUCCESS",
           resp.size() >= 38 ? (resp[16] >> 3) & 31u : 255u, 0u);
        const uint64_t limit = (RB_EGRESS_MS + 10) * PP_MS_CYCLES;
        for (uint64_t c = 0; c < limit && !rb.hold_seen; c += 16) run_idle(16);
        ck_true("RB open capture: the PHY hold rises", rb.hold_seen, "o_reboot_phy_hold");
        run_idle((RB_HOLD_MS + 20) * PP_MS_CYCLES);
        ck("RB open capture: no IPROG word 20 ms after the hold's 3,500 ms",
           static_cast<uint32_t>(rb.words.size()), 0u);
        axi_write(A_PP_NVM_STAT, 1u << 5);               // RELEASE
        const uint64_t released = cycle_count;
        run_idle(2 * PP_MS_CYCLES);
        ck_true("RB open capture: its RELEASE lets the words go on the next tick",
                rb.words.size() == 8 && rb.words[0].first <= released + PP_MS_CYCLES + 4,
                "the next tick");
        ck("RB open capture: the PHY hold stays up throughout", rb.hold_dropped, 0u);
    }
};

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    PpShadowHarness harness;
    return harness.run(argc == 2 && std::strcmp(argv[1], "--pending-only") == 0,
                       argc == 2 && std::strcmp(argv[1], "--first-probe-only") == 0,
                       argc == 2 && std::strcmp(argv[1], "--crf-stop-only") == 0,
                       argc == 2 && std::strcmp(argv[1], "--reboot-only") == 0,
                       argc == 2 && std::strcmp(argv[1], "--drops-only") == 0);
}
