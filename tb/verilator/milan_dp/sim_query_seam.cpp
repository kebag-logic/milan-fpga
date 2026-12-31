// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// sim_query_seam.cpp - the datapath's answer windows at their seam, clock by clock.
//
// A characterisation bench: it records how the unchanged datapath answers, so
// that a later pull request which moves one of these services into a module of
// its own can show the same answers on the same clocks. The top is
// milan_datapath itself in the split placement (CTRL_SPLIT_P = 1), whose four
// windows are plain ports. The bench drives them as the all-fabric processor
// drives the same nets: req stays high and the selector moves on the very
// edge that takes a beat. The mailbox crossing never does that (it drops req
// between beats), so no other leg reaches the stale-beat window this bench is
// for.
//
//   [CTR]   GET_COUNTERS: every beat's value, and the clocks it waits, asked
//           once and asked back to back with the selector moved on the
//           accepting edge; then one descriptor's words walked with req held
//   [AMAP]  GET_AUDIO_MAP: the same, over the page walk
//   [GSI]   GET_STREAM_INFO, GET_AVB_INFO and the format judge: the same, and
//           the judge's proposal moved alone with req held (today's hazard)
//   [EVT]   a link edge: one counter-change event naming AVB_INTERFACE 0, and
//           the LINK_UP / LINK_DOWN counters it moves
//   [AVB]   the GET_AVB_INFO snapshot: taken when req rises on selector 0, and
//           only then
//   [EDIT]  ADD/REMOVE_AUDIO_MAPPINGS: a duplicate REMOVE, conflicting claims in
//           one command on each port kind, a phase-5 beat held for 16 clocks,
//           and the map read back after each command
//   [CSR]   software's write to a map (register window 0x900) on every clock around
//           an edit's open, an open that is refused, a give-up and an ADD that commits
//           another place: the crossbar's RAM and the store take it both or refuse it
//           both, and the ADD's own word is not lost (#1330)
//   [GM]    the plane-on leg's only section: the boot acquisition, which is
//           not counted, then one grandmaster change, won by a peer on the
//           link (qseam_gptp_peer.hpp): GET_AS_PATH walked entry by entry and
//           held across it, and both GSI change pulses and the AVB_INTERFACE
//           event timed against the served grandmaster's move
//
// The last line before the tally is a digest of every window output and every
// event output on every clock, and of every register word read. Two builds that answer alike print the same
// digest; a move compares the parent's against its own. The "--" lines before
// it list each window's settled answers, so a digest that moved can be traced.
//
// Each failing check prints FAIL with its label; the tally line is the verdict.

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <iterator>
#include <memory>
#include <utility>
#include <vector>

#include "../../common/mbx_dp_fields.hpp"
#include "Vmilan_datapath.h"
#include "qseam_gptp_peer.hpp"
#include "verilated.h"

#ifndef QSEAM_N_STREAMS
#error "the Makefile passes the shape's N_STREAMS as QSEAM_N_STREAMS"
#endif
#ifndef QSEAM_IN_PAGE
#error "the Makefile passes the shape's ADP_DMAP_IN_PAGE_C as QSEAM_IN_PAGE"
#endif
#ifndef QSEAM_GPTP_PLANE
#define QSEAM_GPTP_PLANE 0
#endif

namespace {

using Dut = Vmilan_datapath;

// The control ports are structs, one plain vector each in C++: put() and get() reach a field by
// the place the mailbox generator wrote for it.
using milan::tb::get;
using milan::tb::put;
using Face = milan::tb::mbx_face_t;
using CtrReq = milan::tb::mbx_ctr_dp_req_t;
using CtrAns = milan::tb::mbx_ctr_dp_ans_t;
using AmapReq = milan::tb::mbx_amap_dp_req_t;
using AmapAns = milan::tb::mbx_amap_dp_ans_t;
using EditReq = milan::tb::mbx_edit_dp_req_t;
using EditAns = milan::tb::mbx_edit_dp_ans_t;
using GsiReq = milan::tb::mbx_gsi_dp_req_t;
using GsiAns = milan::tb::mbx_gsi_dp_ans_t;
using Evt = milan::tb::mbx_evt_dp_t;

//! The plane-on leg (the gPTP plane elaborated, a peer on the link) runs the [GM] section
//! alone; the other legs run every other section.
constexpr bool kGptpPlane = QSEAM_GPTP_PLANE != 0;

//! Descriptor types of IEEE 1722.1-2021 Table 7-1.
constexpr std::uint16_t kEntity = 0x0000;
constexpr std::uint16_t kStreamInput = 0x0005;
constexpr std::uint16_t kStreamOutput = 0x0006;
constexpr std::uint16_t kAvbInterface = 0x0009;
constexpr std::uint16_t kStreamPortIn = 0x000E;
constexpr std::uint16_t kStreamPortOut = 0x000F;
constexpr std::uint16_t kClockDomain = 0x0024;

//! The longest any single wait below may last, in clocks: far above every measured one.
constexpr int kBound = 2000;

class Tb {
 public:
    //! list_checks: print "CHECK <label>" for every check run, so the plant driver can
    //! show that each one is refused by at least one planted defect.
    Tb(Dut* d, bool list_checks) : d_(d), list_checks_(list_checks) {}

    //! Every clock input on one clock, as the split SoC's one-clock shapes run.
    void set_clocks(bool level) {
        d_->axis_clk = level;
        d_->gtx_clk = level;
        d_->clk_audio_i = level;
        d_->clk_tdm_i = level;
        d_->i_ps_clk = level;
    }

    //! The inputs of this clock are set: evaluate them before the edge.
    void settle() {
        set_clocks(false);
        d_->eval();
    }

    //! Something to run on every clock, before its edge, in the order attached: the
    //! plane-on leg's link peer and its timeline.
    void attach(qseam::ClockHook<Dut>* hook) { hooks_.push_back(hook); }

    //! The rising edge. The outputs seen just before it are folded into the digest.
    void edge() {
        for (auto* hook : hooks_) hook->drive(d_, cycles_);
        settle();
        for (auto* hook : hooks_) hook->sample(d_, cycles_);
        fold_outputs();
        set_clocks(true);
        d_->eval();
        ++cycles_;
    }

    void run(int n) {
        for (int i = 0; i < n; ++i) edge();
    }

    void reset() {
        d_->axis_resetn = 0;
        d_->gtx_resetn = 0;
        d_->i_mmcm_locked = 1;
        d_->m_axis_mac_tx_tready = 1;
        d_->i_mac_speed = 2;
        d_->i_full_duplex = 1;
        d_->i_link_up = 1;
        d_->s_axi_bready = 1;
        d_->s_axi_rready = 1;
        d_->i_ctl_rx_ready = 1;
        // the firmware's restore is done: the boot map writer sweeps once and releases the edit window
        put(d_, Face::restore_done, 1);
        run(20);
        d_->axis_resetn = 1;
        d_->gtx_resetn = 1;
        run(20);
    }

    //! One AXI4-Lite register write, held until its response; false if none came.
    bool axi_write(std::uint16_t addr, std::uint32_t value) {
        d_->s_axi_awaddr = addr;
        d_->s_axi_awvalid = 1;
        d_->s_axi_wdata = value;
        d_->s_axi_wstrb = 0xF;
        d_->s_axi_wvalid = 1;
        for (int n = 0; n < kBound; ++n) {
            settle();
            const bool aw = d_->s_axi_awvalid && d_->s_axi_awready;
            const bool w = d_->s_axi_wvalid && d_->s_axi_wready;
            const bool b = d_->s_axi_bvalid && d_->s_axi_bready;
            edge();
            if (aw) d_->s_axi_awvalid = 0;
            if (w) d_->s_axi_wvalid = 0;
            if (b) return true;
        }
        return false;
    }

    //! One AXI4-Lite register read; all ones if no answer came.
    std::uint32_t axi_read(std::uint16_t addr) {
        d_->s_axi_araddr = addr;
        d_->s_axi_arvalid = 1;
        for (int n = 0; n < kBound; ++n) {
            settle();
            const bool taken = d_->s_axi_arvalid && d_->s_axi_arready;
            const bool answered = d_->s_axi_rvalid && d_->s_axi_rready;
            const std::uint32_t value = d_->s_axi_rdata;
            edge();
            if (taken) d_->s_axi_arvalid = 0;
            if (answered) return value;
        }
        return ~std::uint32_t{0};
    }

    //! Returns ok, so a case whose later checks need this one can stop on it.
    bool check(const char* label, bool ok) {
        count(label);
        if (!ok) {
            ++fail_;
            std::printf("FAIL %s\n", label);
        }
        return ok;
    }
    void check_eq(const char* label, std::uint64_t got, std::uint64_t want) {
        count(label);
        if (got != want) {
            ++fail_;
            std::printf("FAIL %s: got 0x%llx, want 0x%llx\n", label, static_cast<unsigned long long>(got),
                        static_cast<unsigned long long>(want));
        }
    }
    int finish() const {
        std::printf("[QSEAM] window digest 0x%016llx over %llu clocks\n", static_cast<unsigned long long>(digest_),
                    static_cast<unsigned long long>(cycles_));
        std::printf("checks: %d   failures: %d\n", checks_, fail_);
        return fail_ ? 1 : 0;
    }

    Dut* dut() { return d_; }
    std::uint64_t cycles() const { return cycles_; }

 private:
    void count(const char* label) {
        ++checks_;
        if (list_checks_) std::printf("CHECK %s\n", label);
    }
    //! FNV-1a over one value's eight bytes.
    void fold(std::uint64_t v) {
        for (int i = 0; i < 8; ++i) {
            digest_ ^= (v >> (8 * i)) & 0xFFu;
            digest_ *= 0x100000001B3ull;
        }
    }
    void fold_outputs() {
        fold(get(d_, CtrAns::data));
        fold(get(d_, AmapAns::data));
        fold(get(d_, EditAns::data));
        fold(get(d_, GsiAns::data));
        fold((get(d_, CtrAns::waiting) << 0) | (get(d_, AmapAns::waiting) << 1) |
             (get(d_, EditAns::waiting) << 2) | (get(d_, GsiAns::waiting) << 3) |
             (get(d_, Evt::ctr_chg_valid) << 4) | (get(d_, Evt::avb_chg_p) << 5) |
             (get(d_, Evt::asp_chg_p) << 6) | (get(d_, Evt::amap_wr_p) << 7) |
             (get(d_, Evt::ctr_chg_type) << 16) | (get(d_, Evt::ctr_chg_index) << 32));
        // The served grandmaster is graded on the plane-on leg only; the other legs' digests
        // stay what they were, so a move can still compare them with its parent's.
        if (kGptpPlane) fold(get(d_, Evt::gm_id));
        // a word read from a register: [CSR] sees the crossbars' RAMs through nothing else
        if (d_->s_axi_rvalid) fold(d_->s_axi_rdata);
    }

    Dut* d_;
    bool list_checks_;
    std::vector<qseam::ClockHook<Dut>*> hooks_;
    std::uint64_t cycles_ = 0;
    std::uint64_t digest_ = 0xCBF29CE484222325ull;
    int checks_ = 0;
    int fail_ = 0;
};

// ---- the three registered answer windows -------------------------------------------------

//! GET_COUNTERS: one quadlet of one descriptor's counters block (32 = counters_valid).
struct CtrFace {
    struct Sel {
        std::uint16_t type;
        std::uint16_t index;
        std::uint8_t word;
    };
    static constexpr const char* kTag = "[CTR]";
    static void drive(Dut* d, const Sel& s) {
        put(d, CtrReq::q_desc_type, s.type);
        put(d, CtrReq::q_desc_index, s.index);
        put(d, CtrReq::q_word, s.word);
    }
    static void req(Dut* d, bool on) { put(d, CtrReq::req, on); }
    static bool wait(const Dut* d) { return get(d, CtrAns::waiting); }
    static std::uint64_t data(const Dut* d) { return get(d, CtrAns::data); }
    //! the selector registers, then two serve stages: asked fresh, wait falls on the third clock
    static int latency(const Sel&) { return 2; }
    //! Every move between these changes the descriptor type, so the word walk below has the
    //! word-only moves to itself.
    static std::vector<Sel> candidates() {
        return {{kStreamInput, 0, 32}, {kAvbInterface, 0, 32}, {kClockDomain, 0, 32},
                {kStreamOutput, 0, 32}, {kEntity, 0, 0},        {kStreamInput, 0, 11}};
    }
    //! One descriptor, three words that answer differently before any link edge: counters_valid,
    //! LINK_UP and LINK_DOWN. Only the word moves, so only the word comparison holds a beat.
    static std::vector<Sel> word_walk() {
        return {{kAvbInterface, 0, 32}, {kAvbInterface, 0, 0}, {kAvbInterface, 0, 1}};
    }
};

//! GET_AUDIO_MAP: sel 0 = number_of_maps, 1 = {maps, mappings}, 2 = the rec-th mapping.
struct AmapFace {
    struct Sel {
        std::uint16_t type;
        std::uint16_t index;
        std::uint16_t map;
        std::uint8_t sel;
        std::uint8_t rec;
    };
    static constexpr const char* kTag = "[AMAP]";
    static void drive(Dut* d, const Sel& s) {
        put(d, AmapReq::q_desc_type, s.type);
        put(d, AmapReq::q_desc_index, s.index);
        put(d, AmapReq::q_map_index, s.map);
        put(d, AmapReq::q_sel, s.sel);
        put(d, AmapReq::q_rec, s.rec);
    }
    static void req(Dut* d, bool on) { put(d, AmapReq::req, on); }
    static bool wait(const Dut* d) { return get(d, AmapAns::waiting); }
    static std::uint64_t data(const Dut* d) { return get(d, AmapAns::data); }
    //! one slot of the page per clock through a two-stage pipeline, then the data register:
    //! an output port walks its N_STREAMS * 8 stream channels, anything else one input page
    static int latency(const Sel& s) {
        const int slots = (s.type == kStreamPortOut) ? QSEAM_N_STREAMS * 8 : QSEAM_IN_PAGE;
        return slots + 2;
    }
    static std::vector<Sel> candidates() {
        return {{kStreamPortIn, 0, 0, 0, 0},  {kStreamPortIn, 0, 0, 1, 0},  {kStreamPortIn, 0, 0, 2, 0},
                {kStreamPortIn, 0, 0, 2, 1},  {kStreamPortOut, 0, 0, 1, 0}, {kStreamPortOut, 0, 0, 2, 0},
                {kStreamPortOut, 0, 0, 2, 1}, {kEntity, 0, 0, 1, 0}};
    }
};

//! GET_STREAM_INFO (kind 0) and GET_AVB_INFO (kind 1); kind 0 selector 15 is the
//! SET_STREAM_FORMAT judge of the proposal on prop. GET_AS_PATH (kind 2) is not among
//! the candidates: with the gPTP plane off there is no grandmaster, so its count is always
//! zero. The plane-on leg asks it in [GM].
struct GsiFace {
    struct Sel {
        std::uint8_t kind;
        std::uint16_t type;
        std::uint16_t index;
        std::uint8_t sel;
        std::uint8_t ord;
        std::uint64_t prop;
    };
    static constexpr const char* kTag = "[GSI]";
    static void drive(Dut* d, const Sel& s) {
        put(d, GsiReq::q_kind, s.kind);
        put(d, GsiReq::q_desc_type, s.type);
        put(d, GsiReq::q_desc_index, s.index);
        put(d, GsiReq::q_sel, s.sel);
        put(d, GsiReq::q_ord, s.ord);
        put(d, GsiReq::q_prop, s.prop);
    }
    static void req(Dut* d, bool on) { put(d, GsiReq::req, on); }
    static bool wait(const Dut* d) { return get(d, GsiAns::waiting); }
    static std::uint64_t data(const Dut* d) { return get(d, GsiAns::data); }
    static int latency(const Sel&) { return 2; }
    //! The judge's proposals are the stream's own current format (selector 1), read first,
    //! and that format with bit 52 set, which no row supports. The proposal is not one of
    //! the fields the live match compares, so two judge selectors that differ in the
    //! proposal alone never sit side by side here (check_judge_hold says why). GET_AVB_INFO
    //! selector 0 comes first, so selector 1 serves a snapshot taken here, not the reset one.
    static std::vector<Sel> candidates(std::uint64_t in_fmt, std::uint64_t out_fmt) {
        return {{0, kStreamInput, 0, 0, 0, 0},  {0, kStreamInput, 0, 15, 0, in_fmt},
                {0, kStreamInput, 0, 1, 0, 0},  {0, kStreamOutput, 0, 1, 0, 0},
                {0, kStreamOutput, 0, 0, 0, 0}, {1, kAvbInterface, 0, 0, 0, 0},
                {1, kAvbInterface, 0, 1, 0, 0}, {0, kStreamOutput, 0, 15, 0, out_fmt ^ (1ull << 52)}};
    }
};

struct Beat {
    std::uint64_t data;
    int waited;  //!< clocks req was high before the one that took the beat; -1 = never taken
};

//! Hold req until wait is low, then take the beat on that edge.
template <class F>
Beat take_beat(Tb& tb) {
    Dut* d = tb.dut();
    for (int n = 0; n < kBound; ++n) {
        tb.settle();
        if (!F::wait(d)) {
            const Beat b{F::data(d), n};
            tb.edge();
            return b;
        }
        tb.edge();
    }
    return {0, -1};
}

//! One beat as the mailbox crossing asks it: the selector set on a clock with req low,
//! req raised on the next, and dropped again after the beat.
template <class F>
Beat ask(Tb& tb, const typename F::Sel& s) {
    F::drive(tb.dut(), s);
    tb.edge();
    F::req(tb.dut(), true);
    const Beat b = take_beat<F>(tb);
    F::req(tb.dut(), false);
    tb.edge();
    return b;
}

//! Every selector, back to back: req stays high and the next selector is driven on the
//! edge that takes the previous beat, as the all-fabric processor gathers a response.
template <class F>
std::vector<Beat> ask_held(Tb& tb, const std::vector<typename F::Sel>& sels) {
    std::vector<Beat> beats;
    F::drive(tb.dut(), sels.front());
    tb.edge();
    F::req(tb.dut(), true);
    for (std::size_t i = 0; i < sels.size(); ++i) {
        beats.push_back(take_beat<F>(tb));
        if (i + 1 < sels.size()) F::drive(tb.dut(), sels[i + 1]);
    }
    F::req(tb.dut(), false);
    tb.edge();
    return beats;
}

//! The candidates whose settled answers differ pairwise, so that a beat carrying its
//! neighbour's answer is visible; each answer is graded against its fresh latency and
//! listed, so that a digest which moved can be traced to the answer that moved it.
template <class F>
std::vector<std::pair<typename F::Sel, std::uint64_t>> distinct_answers(Tb& tb, const char* what,
                                                                        const std::vector<typename F::Sel>& cands) {
    std::vector<std::pair<typename F::Sel, std::uint64_t>> kept;
    char label[160];
    std::snprintf(label, sizeof label, "%s a selector asked once is answered on its fixed clock", F::kTag);
    for (std::size_t i = 0; i < cands.size(); ++i) {
        const Beat b = ask<F>(tb, cands[i]);
        tb.check_eq(label, static_cast<std::uint64_t>(b.waited), static_cast<std::uint64_t>(F::latency(cands[i])));
        const bool fresh = std::none_of(kept.begin(), kept.end(), [&](const auto& k) { return k.second == b.data; });
        std::printf("-- %s %s, candidate %zu answers 0x%llx%s\n", F::kTag, what, i,
                    static_cast<unsigned long long>(b.data), fresh ? "" : " (a repeat, left out)");
        if (fresh) kept.emplace_back(cands[i], b.data);
    }
    return kept;
}

//! The held gather: each beat carries its own selector's settled answer, and after each
//! accepting edge wait rises again for one clock more than a fresh ask waits. With fewer
//! than three distinct answers the gather would prove nothing, so it is not run.
template <class F>
void grade_held(Tb& tb, const char* what, const std::vector<std::pair<typename F::Sel, std::uint64_t>>& ref) {
    char label[160];
    std::snprintf(label, sizeof label, "%s %s: at least three selectors answer differently (vacuity guard)", F::kTag,
                  what);
    if (!tb.check(label, ref.size() >= 3)) return;
    std::vector<typename F::Sel> order;
    for (int lap = 0; lap < 2; ++lap)
        for (const auto& r : ref) order.push_back(r.first);
    const std::vector<Beat> beats = ask_held<F>(tb, order);
    for (std::size_t i = 0; i < beats.size(); ++i) {
        const auto& want = ref[i % ref.size()];
        std::snprintf(label, sizeof label, "%s %s: each beat carries its own selector's answer (beat %zu)", F::kTag,
                      what, i);
        tb.check_eq(label, beats[i].data, want.second);
        const int fresh = F::latency(want.first) + (i ? 1 : 0);
        std::snprintf(label, sizeof label, "%s %s: each beat waits for its own selector (beat %zu)", F::kTag, what, i);
        tb.check_eq(label, static_cast<std::uint64_t>(beats[i].waited), static_cast<std::uint64_t>(fresh));
    }
}

template <class F>
void check_window(Tb& tb, const char* what, const std::vector<typename F::Sel>& cands) {
    const auto ref = distinct_answers<F>(tb, what, cands);
    grade_held<F>(tb, what, ref);
}

//! The judge reads the proposal live, beside the registered selector, so the proposal is
//! not part of the live match: between two proposals a requester drops req, as the
//! mailbox crossing does, or moves a matched field. Moved alone with req held, the next
//! beat is taken at once with the previous proposal's verdict. That is today's behaviour
//! and these checks record it as such, so the move that changes it changes them on purpose.
void check_judge_hold(Tb& tb, std::uint64_t in_fmt) {
    const GsiFace::Sel ok{0, kStreamInput, 0, 15, 0, in_fmt};
    GsiFace::Sel bad = ok;
    bad.prop ^= 1ull << 52;
    const std::vector<Beat> held = ask_held<GsiFace>(tb, {ok, bad});
    const Beat alone = ask<GsiFace>(tb, bad);
    if (!tb.check("[GSI] judge: the unsupported proposal asked alone gets another verdict (vacuity guard)",
                  alone.data != held[0].data))
        return;
    tb.check_eq("[GSI] judge, proposal moved alone with req held: the beat is taken at once (today's hazard)",
                static_cast<std::uint64_t>(held[1].waited), 0);
    tb.check_eq("[GSI] judge, proposal moved alone with req held: the beat carries the previous verdict "
                "(today's hazard)",
                held[1].data, held[0].data);
}

void check_gsi(Tb& tb) {
    const std::uint64_t in_fmt = ask<GsiFace>(tb, {0, kStreamInput, 0, 1, 0, 0}).data;
    const std::uint64_t out_fmt = ask<GsiFace>(tb, {0, kStreamOutput, 0, 1, 0, 0}).data;
    check_window<GsiFace>(tb, "held gather", GsiFace::candidates(in_fmt, out_fmt));
    check_judge_hold(tb, in_fmt);
}

// ---- the counter-change events ----------------------------------------------------------

std::uint64_t counter(Tb& tb, std::uint8_t word) { return ask<CtrFace>(tb, {kAvbInterface, 0, word}).data; }

//! The events over the 64 clocks after a link move: those naming AVB_INTERFACE 0, any
//! other, and the clock of the first AVB_INTERFACE one (0 = the clock the link moved on).
struct EventCount {
    int avb = 0;
    int other = 0;
    int first = -1;
};
EventCount move_link(Tb& tb, bool up) {
    Dut* d = tb.dut();
    EventCount n;
    d->i_link_up = up;
    for (int c = 0; c < 64; ++c) {
        tb.settle();
        if (get(d, Evt::ctr_chg_valid)) {
            const bool avb = get(d, Evt::ctr_chg_type) == kAvbInterface &&
                             get(d, Evt::ctr_chg_index) == 0;
            (avb ? n.avb : n.other)++;
            if (avb && n.first < 0) n.first = c;
        }
        tb.edge();
    }
    return n;
}

void check_link_event(Tb& tb, bool up, std::uint64_t up0, std::uint64_t down0) {
    const char* what = up ? "[EVT] link up" : "[EVT] link down";
    const EventCount n = move_link(tb, up);
    char label[160];
    std::snprintf(label, sizeof label, "%s: one counter-change event names AVB_INTERFACE 0", what);
    tb.check_eq(label, static_cast<std::uint64_t>(n.avb), 1);
    std::snprintf(label, sizeof label, "%s: no other descriptor's counters change", what);
    tb.check_eq(label, static_cast<std::uint64_t>(n.other), 0);
    //! the edge is seen on the clock the link moves, its pending bit registers, and the
    //! pick offers it on the next clock
    std::snprintf(label, sizeof label, "%s: the event is on its fixed clock after the edge", what);
    tb.check_eq(label, static_cast<std::uint64_t>(n.first), 1);
    std::snprintf(label, sizeof label, "%s: LINK_UP moves by one on an up edge only", what);
    tb.check_eq(label, counter(tb, 0), up0 + (up ? 1 : 0));
    std::snprintf(label, sizeof label, "%s: LINK_DOWN moves by one on a down edge only", what);
    tb.check_eq(label, counter(tb, 1), down0 + (up ? 0 : 1));
}

//! Each link edge is graded against the counters read just before it, so a defect in one
//! direction's count does not also fail the other direction's check.
void check_events(Tb& tb) {
    const std::uint64_t up0 = counter(tb, 0);
    const std::uint64_t down0 = counter(tb, 1);
    tb.check("[EVT] at rest LINK_UP is LINK_DOWN + 1 (Milan v1.2 5.3.6.3)", up0 == down0 + 1);
    check_link_event(tb, false, up0, down0);
    const std::uint64_t up1 = counter(tb, 0);
    const std::uint64_t down1 = counter(tb, 1);
    check_link_event(tb, true, up1, down1);
}

// ---- the GET_AVB_INFO snapshot ------------------------------------------------------------

constexpr GsiFace::Sel kAvbCapture{1, kAvbInterface, 0, 0, 0, 0};  //!< selector 0, whose rising req captures
constexpr GsiFace::Sel kAvbFlags{1, kAvbInterface, 0, 1, 0, 0};    //!< selector 1, which carries the flags

//! Selector 1 is {pdelay, domain, flags, msrp mappings}; flags bit 3 is !link.
bool link_up_in(std::uint64_t flags_beat) { return ((flags_beat >> 19) & 1u) == 0; }

//! A gather as the all-fabric processor asks GET_AVB_INFO: req rises on selector 0 and
//! selector 1 follows with req held. Returns selector 1's beat.
std::uint64_t capture_avb(Tb& tb) { return ask_held<GsiFace>(tb, {kAvbCapture, kAvbFlags})[1].data; }

//! The link guard qualifies a raised link some thousands of clocks after the edge, so
//! the first capture is repeated until the snapshot says up, within a bound.
std::uint64_t capture_qualified_link(Tb& tb) {
    std::uint64_t beat = capture_avb(tb);
    for (int n = 0; !link_up_in(beat) && n < 64; ++n) {
        tb.run(256);
        beat = capture_avb(tb);
    }
    return beat;
}

//! The snapshot is taken on the clock req rises with selector 0, and on no other: a later
//! selector 1, or a selector 0 reached with req held, serves what that clock saw.
void check_avb_snapshot(Tb& tb) {
    Dut* d = tb.dut();
    const std::uint64_t up = capture_qualified_link(tb);
    std::printf("-- [AVB] the snapshot says link up by clock %llu: 0x%llx\n",
                static_cast<unsigned long long>(tb.cycles()), static_cast<unsigned long long>(up));
    if (!tb.check("[AVB] a fresh selector 0 captures the qualified link", link_up_in(up))) return;
    d->i_link_up = 0;
    tb.run(8);
    tb.check_eq("[AVB] selector 1 asked alone serves the snapshot, not the live link", ask<GsiFace>(tb, kAvbFlags).data,
                up);
    tb.check_eq("[AVB] selector 0 reached with req held captures nothing",
                ask_held<GsiFace>(tb, {kAvbFlags, kAvbCapture, kAvbFlags})[2].data, up);
    tb.check("[AVB] a fresh selector 0 captures the link gone down", !link_up_in(capture_avb(tb)));
    d->i_link_up = 1;
    capture_qualified_link(tb);
}

// ---- the map edit -------------------------------------------------------------------------

//! One ADD or REMOVE_AUDIO_MAPPINGS command on a STREAM_PORT_INPUT or _OUTPUT, port 0 if not said.
struct Edit {
    std::uint16_t type;
    bool remove;
    std::uint16_t count;
    std::uint16_t index = 0;
};

//! A mapping as the record and the map carry it: {stream_index 0, stream_channel, cluster_offset,
//! cluster_channel 0}.
std::uint64_t record(std::uint16_t sc, std::uint16_t co) {
    return (std::uint64_t{sc} << 32) | (std::uint64_t{co} << 16);
}

struct EditBeat {
    unsigned verdict;
    int writes;       //!< live-write pulses over the held clocks
    int first_write;  //!< the held clock of the first of them; -1 = none
};

//! The edit window's requester. A beat's fields are set on a clock with req low (the split
//! registers the capture-source word of the record's cluster), req is held for `hold`
//! clocks and dropped. The verdict is combinational, so the desk also counts the requested
//! clocks on which wait was high: once the boot writer is done there should be none.
class EditDesk {
 public:
    explicit EditDesk(Tb& tb) : tb_(tb) {}

    EditBeat beat(const Edit& e, unsigned phase, unsigned rec, std::uint64_t word, int hold = 1) {
        Dut* d = tb_.dut();
        put(d, EditReq::q_desc_type, e.type);
        put(d, EditReq::q_desc_index, e.index);
        put(d, EditReq::q_remove, e.remove);
        put(d, EditReq::q_count, e.count);
        put(d, EditReq::q_phase, phase);
        put(d, EditReq::q_rec, rec);
        put(d, EditReq::q_record, word);
        tb_.edge();
        put(d, EditReq::req, 1);
        tb_.settle();
        EditBeat b{static_cast<unsigned>(get(d, EditAns::data) & 1u), 0, -1};
        for (int c = 0; c < hold; ++c) {
            tb_.settle();
            waited_ += get(d, EditAns::waiting);
            if (get(d, Evt::amap_wr_p) && b.first_write < 0) b.first_write = c;
            b.writes += get(d, Evt::amap_wr_p);
            if (c == 0) first_asked_ = tb_.cycles();
            tb_.edge();
        }
        put(d, EditReq::req, 0);
        tb_.edge();
        return b;
    }
    unsigned verdict(const Edit& e, unsigned phase, unsigned rec = 0, std::uint64_t word = 0) {
        return beat(e, phase, rec, word).verdict;
    }
    int waited() const { return waited_; }
    //! the first clock of the last beat's request
    std::uint64_t first_asked() const { return first_asked_; }

 private:
    Tb& tb_;
    int waited_ = 0;
    std::uint64_t first_asked_ = 0;
};

void wait_edit_ready(Tb& tb) {
    int n = 0;
    for (tb.settle(); get(tb.dut(), EditAns::waiting) && n < kBound; ++n) tb.edge();
    tb.check("[EDIT] the boot map writer releases the edit window", n < kBound);
}

//! Port 0's map 0 as GET_AUDIO_MAP serves it: the count, then each mapping. The first ask
//! names number_of_maps, so the walk restarts on a selector of its own every time.
std::vector<std::uint64_t> read_map(Tb& tb, std::uint16_t type) {
    ask<AmapFace>(tb, {type, 0, 0, 0, 0});
    const std::uint64_t count = ask<AmapFace>(tb, {type, 0, 0, 1, 0}).data & 0xFFFFu;
    std::vector<std::uint64_t> map;
    for (std::uint64_t r = 0; r < count && r < 256; ++r)
        map.push_back(ask<AmapFace>(tb, {type, 0, 0, 2, static_cast<std::uint8_t>(r)}).data);
    return map;
}

void print_map(const char* what, const std::vector<std::uint64_t>& map) {
    std::printf("%s:", what);
    for (const std::uint64_t r : map) std::printf(" 0x%llx", static_cast<unsigned long long>(r));
    std::printf("\n");
}

void check_map(Tb& tb, const char* label, std::uint16_t type, const std::vector<std::uint64_t>& want) {
    const std::vector<std::uint64_t> got = read_map(tb, type);
    if (tb.check(label, got == want)) return;
    print_map("  got ", got);
    print_map("  want", want);
}

//! A port kind's edits. The claim is on an output's stream channel and on an input's
//! cluster: `claimed` is that side and mapping(k) pairs it with k on the other. `home`
//! is its power-on partner, so mapping(home) is a power-on mapping: stream channel 1 to
//! cluster 1 on the output, stream channel 0 to cluster 0 (the 8x8's only input
//! cluster) on the input.
struct Port {
    std::uint16_t type;
    const char* name;
    bool claim_on_cluster;
    std::uint16_t claimed;
    std::uint16_t home;
    std::uint64_t mapping(std::uint16_t k) const {
        return claim_on_cluster ? record(k, claimed) : record(claimed, k);
    }
};
constexpr Port kOutputPort{kStreamPortOut, "output", false, 1, 1};
constexpr Port kInputPort{kStreamPortIn, "input", true, 0, 0};

//! "[EDIT] <port> <what>", one label at a time.
class EditLabel {
 public:
    explicit EditLabel(const Port& p) : port_(p) {}
    const char* operator()(const char* what) {
        std::snprintf(buf_, sizeof buf_, "[EDIT] %s %s", port_.name, what);
        return buf_;
    }

 private:
    const Port& port_;
    char buf_[160];
};

//! A REMOVE naming mapping(home) twice, committed: both records are accepted, the first
//! commit beat writes the live map once and the duplicate's writes nothing.
void check_duplicate_remove(EditDesk& desk, Tb& tb, const Port& port) {
    EditLabel at(port);
    const Edit rm{port.type, true, 2};
    const std::uint64_t one = port.mapping(port.home);
    tb.check_eq(at("remove: phase 0 opens a REMOVE"), desk.verdict(rm, 0), 1);
    tb.check_eq(at("remove: the live mapping is accepted"), desk.verdict(rm, 4, 0, one), 1);
    tb.check_eq(at("remove: the duplicate record is accepted"), desk.verdict(rm, 4, 1, one), 1);
    tb.check_eq(at("remove: phase 1 can commit"), desk.verdict(rm, 1), 1);
    tb.check_eq(at("remove: the first commit beat writes the live map once"),
                static_cast<std::uint64_t>(desk.beat(rm, 5, 0, one).writes), 1);
    tb.check_eq(at("remove: the duplicate's commit beat writes nothing"),
                static_cast<std::uint64_t>(desk.beat(rm, 5, 1, one).writes), 0);
    tb.check_eq(at("remove: phase 2 reports the change"), desk.verdict(rm, 2), 1);
}

//! Three records of one ADD on the side the REMOVE freed: the same mapping twice is one
//! claim, and the claimed side mapped to another is refused, though the live map alone
//! would take it. The command is then dropped. Clusters 5 and 6 of port 0, and channels
//! 5 and 6 of stream 0, exist on both shapes.
void check_conflicting_claims(EditDesk& desk, Tb& tb, const Port& port) {
    EditLabel at(port);
    const Edit add{port.type, false, 3};
    tb.check_eq(at("claims: phase 0 opens an ADD on the dynamic port"), desk.verdict(add, 0), 1);
    tb.check_eq(at("claims: a free side's first mapping is accepted"), desk.verdict(add, 4, 0, port.mapping(5)), 1);
    tb.check_eq(at("claims: the same mapping again is accepted"), desk.verdict(add, 4, 1, port.mapping(5)), 1);
    tb.check_eq(at("claims: the claimed side to another is refused"), desk.verdict(add, 4, 2, port.mapping(6)), 0);
    tb.check_eq(at("claims: phase 3 drops the command"), desk.verdict(add, 3), 1);
}

//! An ADD puts mapping(home) back. Its phase-5 beat is held for 16 clocks while the live map
//! catches up, and writes once, on the beat's first clock, all the same.
void check_held_commit_beat(EditDesk& desk, Tb& tb, const Port& port) {
    EditLabel at(port);
    const Edit add{port.type, false, 1};
    const std::uint64_t one = port.mapping(port.home);
    tb.check_eq(at("put back: phase 0 opens an ADD"), desk.verdict(add, 0), 1);
    tb.check_eq(at("put back: the mapping is accepted"), desk.verdict(add, 4, 0, one), 1);
    tb.check_eq(at("put back: phase 1 can commit"), desk.verdict(add, 1), 1);
    const EditBeat held = desk.beat(add, 5, 0, one, 16);
    tb.check_eq(at("put back: a commit beat held for 16 clocks writes once"), static_cast<std::uint64_t>(held.writes),
                1);
    tb.check_eq(at("put back: that write is on the beat's first clock"), static_cast<std::uint64_t>(held.first_write),
                0);
    tb.check_eq(at("put back: phase 2 reports the change"), desk.verdict(add, 2), 1);
}

//! One port's three commands in order, its map read back from a fresh walk after each.
void check_port_edits(EditDesk& desk, Tb& tb, const Port& port) {
    EditLabel at(port);
    const std::vector<std::uint64_t> boot = read_map(tb, port.type);
    std::printf("-- %s", at("power-on map"));
    print_map("", boot);
    std::vector<std::uint64_t> freed = boot;
    freed.erase(std::remove(freed.begin(), freed.end(), port.mapping(port.home)), freed.end());
    if (!tb.check(at("map: power-on holds the mapping the REMOVE names (vacuity guard)"),
                  freed.size() + 1 == boot.size()))
        return;
    check_duplicate_remove(desk, tb, port);
    check_map(tb, at("remove: the map reads back without that mapping"), port.type, freed);
    check_conflicting_claims(desk, tb, port);
    check_map(tb, at("claims: the dropped command leaves the map as it was"), port.type, freed);
    check_held_commit_beat(desk, tb, port);
    check_map(tb, at("put back: the map reads back as at power-on"), port.type, boot);
}

void check_map_edits(Tb& tb) {
    EditDesk desk(tb);
    check_port_edits(desk, tb, kOutputPort);
    check_port_edits(desk, tb, kInputPort);
    tb.check_eq("[EDIT] once released, the edit window never waits a requested clock",
                static_cast<std::uint64_t>(desk.waited()), 0);
}

// ---- software's write against an edit (#1330) ----------------------------------------------

//! The register window of the maps: CHMAP_CTRL opens it, CHMAP_SEL names a place (bit 8: an
//! output), CHMAP_WORD writes the map there, and CHMAP_SNAP with CHMAP_LOOP read a crossbar's RAM.
constexpr std::uint16_t kChmapCtrl = 0x900;
constexpr std::uint16_t kChmapSel = 0x904;
constexpr std::uint16_t kChmapWord = 0x908;
constexpr std::uint16_t kChmapSnap = 0x910;
constexpr std::uint16_t kChmapLoop = 0x914;

//! One register write that begins on a chosen clock while the bench drives something else.
class TimedWrite : public qseam::ClockHook<Dut> {
 public:
    void arm(std::uint64_t at, std::uint16_t addr, std::uint32_t value) {
        at_ = at;
        addr_ = addr;
        value_ = value;
        armed_ = true;
    }
    void drive(Dut* d, std::uint64_t cyc) override {
        if (taken_) {
            d->s_axi_awvalid = 0;
            d->s_axi_wvalid = 0;
            taken_ = false;
        } else if (armed_ && cyc == at_) {
            d->s_axi_awaddr = addr_;
            d->s_axi_awvalid = 1;
            d->s_axi_wdata = value_;
            d->s_axi_wstrb = 0xF;
            d->s_axi_wvalid = 1;
        }
    }
    //! this slave takes the address and the data in one clock
    void sample(const Dut* d, std::uint64_t cyc) override {
        if (!armed_ || cyc < at_ || !d->s_axi_awready || !d->s_axi_wready) return;
        taken_ = true;
        armed_ = false;
        taken_at_ = cyc;
    }
    bool armed() const { return armed_; }
    //! the clock on which the maps see the write: the register block passes it on one clock after it took it
    std::uint64_t at_the_maps() const { return taken_at_ + 1; }

 private:
    std::uint64_t at_ = 0;
    std::uint16_t addr_ = 0;
    std::uint32_t value_ = 0;
    bool armed_ = false;
    bool taken_ = false;
    std::uint64_t taken_at_ = 0;
};

//! What one place holds: the crossbar's word, and the port's whole map from the store.
struct Held {
    std::uint32_t crossbar;
    std::vector<std::uint64_t> store;
    bool operator==(const Held& o) const { return crossbar == o.crossbar && store == o.store; }
};

//! A word for CHMAP_WORD, and what it must put into the crossbar and the store. All three are written by
//! hand below: a value that is read from the circuit would be wrong together with it.
struct MapWord {
    std::uint32_t csr;
    Held held;
};

//! One place of a map as software reaches it, with two words to write there in turn.
struct MapPlace {
    const char* side;
    std::uint16_t port;   //!< the kind of port whose GET_AUDIO_MAP reads the store
    std::uint32_t write;  //!< CHMAP_SEL for the write
    std::uint32_t read;   //!< CHMAP_SEL for the crossbar's RAM
    MapWord home;         //!< the word it has before each timed write
    MapWord other;        //!< the word of the timed write
    bool with_an_add;     //!< the side has a second place with a crossbar word, for an ADD to commit
};

//! The mapping that the ADD commits: stream channel 5 on cluster 5, a power-on mapping of the same port.
const std::uint64_t kAdded = record(5, 5);
//! Its place in the crossbar's RAM, and the word there as written by hand. An input's cluster c is
//! rendered at place c + 2. An output's word is half 1 of pair 2: of the TDM bus, source 2, on the 1x1,
//! and of the loopback, source 5 and not enabled, on the 8x8.
std::uint32_t added_select(const MapPlace& place) { return place.port == kStreamPortIn ? 7 : 0x105; }
std::uint32_t added_word(const MapPlace& place) {
    if (place.port == kStreamPortIn) return 0x85;
    return QSEAM_N_STREAMS == 1 ? 0x1A02 : 0x0502;
}

std::uint32_t crossbar_word(Tb& tb, std::uint32_t select) {
    tb.axi_write(kChmapSel, select);
    tb.axi_write(kChmapSnap, 1);
    for (int n = 0; n < kBound && (tb.axi_read(kChmapSnap) & 1u); ++n) {
    }
    return tb.axi_read(kChmapLoop) & 0x1FFFu;
}

Held held_at(Tb& tb, const MapPlace& place) { return {crossbar_word(tb, place.read), read_map(tb, place.port)}; }

//! A port's power-on map, stream channel c on cluster c for `size` clusters, with one mapping replaced.
std::vector<std::uint64_t> power_on_but(std::uint16_t size, std::size_t place, std::uint64_t mapping) {
    std::vector<std::uint64_t> map;
    for (std::uint16_t c = 0; c < size; ++c) map.push_back(record(c, c));
    map.at(place) = mapping;
    return map;
}

//! One step of a stretch: its phase, and the clocks that its request stands. A clock without a request
//! is before each step and after it.
struct Step {
    unsigned phase;
    int stands;
};

//! A stretch of the edit face that software's write is moved across, and the clocks on which a write
//! must be refused, which are those with a request or an open transaction. They count from the
//! stretch's first request, clock 0.
struct Stretch {
    const char* name;
    std::uint16_t index;
    std::vector<Step> steps;
    std::vector<int> refused;
};

//! No shape has a port of this number, so an open that names it is refused.
constexpr std::uint16_t kNoPort = 7777;
const Stretch kStretches[] = {
    // the request stands on clocks 0 to 5, the give-up's on clock 8, and the transaction is open between them
    {"an open", 0, {{0, 6}, {3, 1}}, {0, 1, 2, 3, 4, 5, 6, 7, 8}},
    // the same two requests, with no transaction open between them
    {"an open that is refused", kNoPort, {{0, 6}, {3, 1}}, {0, 1, 2, 3, 4, 5, 8}},
    // the open's request on clock 0, the give-up's on clocks 3 to 8, and the transaction between them
    {"a give-up", 0, {{0, 1}, {3, 6}}, {0, 1, 2, 3, 4, 5, 6, 7, 8}},
};
//! Open, check, "can commit", commit and close, on clocks 0, 3, 6, 9 and 12. The commit's clock is the one
//! on which a second writer would cost a word: the crossbar's write port has no arbiter.
const Stretch kAdd = {"an ADD that commits",
                      0,
                      {{0, 1}, {4, 1}, {1, 1}, {5, 1}, {2, 1}},
                      {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12}};

//! What the edit face saw of one stretch.
struct Played {
    std::uint64_t first_request;
    int writes;  //!< live-write pulses: one if the command changed the map
};

//! The stretch as a command with the one mapping kAdded, an ADD or a REMOVE. Every one leaves nothing open.
Played play(EditDesk& desk, std::uint16_t port, const Stretch& s, bool remove = false) {
    const Edit edit{port, remove, 1, s.index};
    Played played{0, 0};
    for (std::size_t n = 0; n < s.steps.size(); ++n) {
        played.writes += desk.beat(edit, s.steps[n].phase, 0, kAdded, s.steps[n].stands).writes;
        if (n == 0) played.first_request = desk.first_asked();
    }
    return played;
}

//! The mapping of the ADD is in the crossbar, by the word written by hand, and in the store.
bool has_added(Tb& tb, const MapPlace& place, const Held& got) {
    return crossbar_word(tb, added_select(place)) == added_word(place)
           && std::find(got.store.begin(), got.store.end(), kAdded) != got.store.end();
}

//! What became of software's writes, one on each clock from before the stretch to after it.
struct Tally {
    int taken = 0;
    std::vector<int> refused;  //!< the clocks of the writes that changed neither, from the first request on
    int split = 0;             //!< the crossbar has one word and the store the other
    int added = 0;             //!< the ADD's own word is in the crossbar and in the store
};

//! The writes of one sweep. The first come before the stretch and the last after it, so some are taken.
constexpr int kSpan = 30;

Tally sweep_writes(EditDesk& desk, Tb& tb, TimedWrite& csr, const MapPlace& place, const Stretch& s) {
    constexpr int kLead = 8;
    const bool adds = &s == &kAdd;
    Tally tally;
    for (int at = 0; at < kSpan; ++at) {
        tb.axi_write(kChmapSel, place.write);
        tb.axi_write(kChmapWord, place.home.csr);
        tb.run(4);
        // the ADD must find its place free, or it has nothing to write
        const bool freed = adds && play(desk, place.port, s, true).writes == 1;
        csr.arm(tb.cycles() + static_cast<std::uint64_t>(at), kChmapWord, place.other.csr);
        tb.run(kLead);
        const Played played = play(desk, place.port, s);
        // a write that is never accepted leaves an old clock, which no list has
        for (int n = 0; n < kBound && csr.armed(); ++n) tb.edge();
        tb.run(4);
        const Held got = held_at(tb, place);
        const int clock = static_cast<int>(csr.at_the_maps()) - static_cast<int>(played.first_request);
        if (freed && played.writes == 1 && has_added(tb, place, got)) ++tally.added;
        if (got == place.other.held) {
            ++tally.taken;
        } else if (got == place.home.held) {
            tally.refused.push_back(clock);
        } else {
            ++tally.split;
            std::printf("-- [CSR] %s, %s, the write on clock %d: crossbar 0x%x, store %s\n", place.side, s.name, clock,
                        got.crossbar, got.store == place.home.held.store ? "as before" : "changed");
        }
    }
    std::printf("-- [CSR] %s, %s: %d writes taken by both, %d by one only, refused by both on clock", place.side,
                s.name, tally.taken, tally.split);
    for (const int clock : tally.refused) std::printf(" %d", clock);
    std::printf("\n");
    return tally;
}

//! With no edit each word reaches both places. Then a write is moved across every stretch, a clock at a time.
void check_place(EditDesk& desk, Tb& tb, TimedWrite& csr, const MapPlace& place) {
    char label[160];
    const auto at = [&](const char* what, const char* name) {
        std::snprintf(label, sizeof label, "[CSR] %s%s%s: %s", place.side, *name ? ", " : "", name, what);
        return label;
    };
    const auto lands = [&](const MapWord& word) {
        tb.axi_write(kChmapSel, place.write);
        tb.axi_write(kChmapWord, word.csr);
        tb.run(4);
        const Held got = held_at(tb, place);
        if (got == word.held) return true;
        std::printf("-- [CSR] %s, word 0x%04x: crossbar 0x%x, not 0x%x, or another map\n", place.side, word.csr,
                    got.crossbar, word.held.crossbar);
        print_map("  got ", got.store);
        print_map("  want", word.held.store);
        return false;
    };
    const bool other_lands = lands(place.other);
    const bool home_lands = lands(place.home);
    if (!tb.check(at("with no edit the crossbar and the store hold each word as written by hand", ""),
                  other_lands && home_lands))
        return;
    const auto across = [&](const Stretch& s) {
        const Tally t = sweep_writes(desk, tb, csr, place, s);
        tb.check_eq(at("no write reaches only the crossbar or only the store", s.name),
                    static_cast<std::uint64_t>(t.split), 0);
        tb.check(at("a write is refused on the clocks of a request or an open transaction, and on no other", s.name),
                 t.refused == s.refused);
        return t;
    };
    for (const Stretch& s : kStretches) across(s);
    if (place.with_an_add) {
        const int added = across(kAdd).added;
        tb.check_eq(at("the ADD's own word is in the crossbar and in the store after every write", kAdd.name),
                    static_cast<std::uint64_t>(added), kSpan);
    }
    tb.axi_write(kChmapSel, place.write);
    tb.axi_write(kChmapWord, place.home.csr);
}

//! Input cluster 0, which both shapes render at the crossbar's place 2, on channel 0 or 3 of stream 0.
//! The 1x1 has eight input clusters in the port. The 8x8 has one, and renders no other port's, so no ADD
//! can write the crossbar beside software there.
MapPlace input_place() {
    constexpr std::uint16_t kClusters = (QSEAM_N_STREAMS == 1) ? 8 : 1;
    return {"input", kStreamPortIn, 0, 2,
            {0x8000, {0x80, power_on_but(kClusters, 0, record(0, 0))}},
            {0x8003, {0x83, power_on_but(kClusters, 0, record(3, 0))}},
            kClusters > 5};
}

//! Stream channel 1 of output 0. The crossbar's word is {enable, half, source[2:0], index[7:0]}. On the
//! 1x1 it is on its own cluster 1 or on cluster 0, the two halves of the TDM bus's pair 0 (source 2). On
//! the 8x8 it is on cluster 0, the pilot tone (source 4), or its word is not enabled: that is silence, and
//! the store then has no mapping for the channel.
MapPlace output_place() {
    const std::vector<std::uint64_t> other = power_on_but(8, 1, record(1, 0));
    std::vector<std::uint64_t> home = power_on_but(8, 1, record(1, 1));
    if (QSEAM_N_STREAMS != 1) home.erase(home.begin() + 1);
    if (QSEAM_N_STREAMS == 1)
        return {"output", kStreamPortOut, 0x101, 0x101, {0xA100, {0x1A00, home}}, {0xA000, {0x1200, other}}, true};
    return {"output", kStreamPortOut, 0x101, 0x101, {0x5000, {0x0500, home}}, {0xC000, {0x1400, other}}, true};
}

void check_software_writes(Tb& tb, TimedWrite& csr) {
    EditDesk desk(tb);
    tb.axi_write(kChmapCtrl, 1);
    check_place(desk, tb, csr, input_place());
    check_place(desk, tb, csr, output_place());
    tb.axi_write(kChmapCtrl, 0);
}

// ---- the grandmaster change (the plane-on leg) ---------------------------------------------

using Peer = qseam::GptpPeer<Dut>;

//! thisClock of the leg's gptp_ucode.hex (the generator's default MAC 02:A1:B2:C3:D4:E5),
//! the station's own grandmaster identity from boot (FPGA-gPTP #82).
constexpr std::uint64_t kThisClock = 0x02A1B2FFFEC3D4E5ull;
//! The grandmaster the peer announces, and a priority1 that beats the station's.
constexpr std::uint64_t kPeerGm = 0x00AACCFFFE010203ull;
constexpr std::uint8_t kPeerPriority1 = 100;

//! GET_AS_PATH: selector 0 is the count, whose rising req captures the path; selector 8
//! serves entry ord of what the last count captured, and zero beyond the count.
constexpr GsiFace::Sel kAspCount{2, kAvbInterface, 0, 0, 0, 0};
constexpr GsiFace::Sel asp_entry(std::uint8_t ord) { return {2, kAvbInterface, 0, 8, ord, 0}; }

//! GET_COUNTERS AVB_INTERFACE word 5, GPTP_GM_CHANGED.
constexpr std::uint8_t kGmChanged = 5;
//! PTP_INCR: the PHC's nanoseconds per cycle in bits 31:24. The leg's compressed clock
//! would otherwise advance it by the 2 MHz period, which no Pdelay peer could match.
constexpr std::uint16_t kPtpIncr = 0x504;

//! The longest the port may take to become asCapable, and the peer's grandmaster to be
//! published, in clocks of the 2 MHz model: several Pdelay and Announce intervals.
constexpr long kGptpBound = 16000000;
//! The clocks the gather is held after the grandmaster moves, for a second pulse or a late event.
constexpr long kAfterPulse = 4096;
//! Everything after the move is graded well inside the peer's grandmaster's lifetime, so
//! the station taking it back (qseam_gptp_peer.hpp) is never part of the graded stretch.
static_assert(kAfterPulse * 8 < static_cast<long>(Peer::kSyncReceiptTimeoutCyc),
              "the tail after the change must stay well under syncReceiptTimeout");

//! GET_AVB_INFO selector 1's flags: bit 0 is as_capable.
bool as_capable_in(std::uint64_t flags_beat) { return ((flags_beat >> 16) & 1u) != 0; }

//! Every clock of the plane-on leg, from the first clock of reset: where the served
//! grandmaster moved (o_ctl_evt.gm_id, the split output beside the windows), and where each
//! change output fired. A hook, so the boot stretch inside reset() is seen as well.
class Timeline : public qseam::ClockHook<Dut> {
 public:
    struct Move {
        std::uint64_t at;
        std::uint64_t from;
        std::uint64_t to;
    };
    //! What a stretch of clocks saw, each as the clocks it happened on.
    struct Stretch {
        std::vector<Move> moves;
        std::vector<std::uint64_t> avb;    //!< the GET_AVB_INFO change pulse
        std::vector<std::uint64_t> asp;    //!< the GET_AS_PATH change pulse
        std::vector<std::uint64_t> evt;    //!< a counter-change event naming AVB_INTERFACE 0
        std::vector<std::uint64_t> stray;  //!< one naming another AVB_INTERFACE
    };

    void drive(Dut*, std::uint64_t) override {}
    void sample(const Dut* d, std::uint64_t cyc) override {
        const std::uint64_t gm = get(d, Evt::gm_id);
        if (gm != gm_) {
            all_.moves.push_back({cyc, gm_, gm});
            gm_ = gm;
        }
        if (get(d, Evt::avb_chg_p)) all_.avb.push_back(cyc);
        if (get(d, Evt::asp_chg_p)) all_.asp.push_back(cyc);
        if (get(d, Evt::ctr_chg_valid) && get(d, Evt::ctr_chg_type) == kAvbInterface)
            (get(d, Evt::ctr_chg_index) == 0 ? all_.evt : all_.stray).push_back(cyc);
    }

    //! The clocks from `from` up to, not including, `to`.
    Stretch between(std::uint64_t from, std::uint64_t to) const {
        Stretch s;
        for (const Move& m : all_.moves)
            if (m.at >= from && m.at < to) s.moves.push_back(m);
        s.avb = within(all_.avb, from, to);
        s.asp = within(all_.asp, from, to);
        s.evt = within(all_.evt, from, to);
        s.stray = within(all_.stray, from, to);
        return s;
    }
    bool moved_since(std::uint64_t from) const { return !all_.moves.empty() && all_.moves.back().at >= from; }

 private:
    static std::vector<std::uint64_t> within(const std::vector<std::uint64_t>& at, std::uint64_t from,
                                             std::uint64_t to) {
        std::vector<std::uint64_t> kept;
        std::copy_if(at.begin(), at.end(), std::back_inserter(kept),
                     [&](std::uint64_t c) { return c >= from && c < to; });
        return kept;
    }

    std::uint64_t gm_ = 0;
    Stretch all_;
};

//! Clocks from `at` to the first of `fired`; all ones when it never fired.
std::uint64_t first_after(const std::vector<std::uint64_t>& fired, std::uint64_t at) {
    return fired.empty() ? ~std::uint64_t{0} : fired.front() - at;
}

void print_stretch(const char* what, const Timeline::Stretch& s) {
    std::printf("-- [GM] %s: grandmaster moves", what);
    for (const auto& m : s.moves)
        std::printf(" 0x%llx->0x%llx@%llu", static_cast<unsigned long long>(m.from),
                    static_cast<unsigned long long>(m.to), static_cast<unsigned long long>(m.at));
    std::printf("; AVB_INFO pulses %zu, AS_PATH pulses %zu, other-index events %zu; AVB_INTERFACE 0 events",
                s.avb.size(), s.asp.size(), s.stray.size());
    for (const std::uint64_t c : s.evt) std::printf(" @%llu", static_cast<unsigned long long>(c));
    std::printf("\n");
}

//! Each beat of one GET_AS_PATH or GET_AVB_INFO gather against what it should carry; the
//! first waits a fresh ask's clocks and each later one, its selector moved, one more.
void grade_beats(Tb& tb, const char* what, const std::vector<Beat>& beats, const std::vector<std::uint64_t>& want) {
    char label[160];
    for (std::size_t i = 0; i < want.size(); ++i) {
        const Beat b = i < beats.size() ? beats[i] : Beat{0, -1};
        std::snprintf(label, sizeof label, "[GM] %s: each beat carries its answer (beat %zu)", what, i);
        tb.check_eq(label, b.data, want[i]);
        std::snprintf(label, sizeof label, "[GM] %s: each beat waits for its own selector (beat %zu)", what, i);
        tb.check_eq(label, static_cast<std::uint64_t>(b.waited),
                    static_cast<std::uint64_t>(GsiFace::latency(kAspCount) + (i ? 1 : 0)));
    }
}

//! GET_AS_PATH as the processor asks it, req held: the count, then entries 0 to n-1.
std::vector<Beat> as_path_walk(Tb& tb, std::uint8_t entries) {
    std::vector<GsiFace::Sel> sels{kAspCount};
    for (std::uint8_t ord = 0; ord < entries; ++ord) sels.push_back(asp_entry(ord));
    return ask_held<GsiFace>(tb, sels);
}

//! Captures GET_AVB_INFO until the peer's Pdelay answers make the port asCapable.
bool wait_as_capable(Tb& tb) {
    for (long start = static_cast<long>(tb.cycles()); static_cast<long>(tb.cycles()) - start < kGptpBound;) {
        if (as_capable_in(capture_avb(tb))) return true;
        tb.run(65536);
    }
    return false;
}

//! Before the change: the station is its own grandmaster from boot, a one-entry path, and
//! that acquisition is not counted as a change; then the peer's Pdelay answers make the
//! port asCapable. Returns whether the change can be graded.
bool check_before_change(Tb& tb) {
    const bool incr_written = tb.axi_write(kPtpIncr, Peer::kPhcTickNs << 24);
    const std::uint64_t boot_gm = ask<GsiFace>(tb, kAvbCapture).data;
    tb.check_eq("[GM] from boot GET_AVB_INFO serves the station as grandmaster (vacuity guard)", boot_gm,
                kThisClock);
    if (boot_gm != kThisClock) return false;
    grade_beats(tb, "from boot GET_AS_PATH walks the station alone", as_path_walk(tb, 2), {1, kThisClock, 0});
    tb.check_eq("[GM] from boot GPTP_GM_CHANGED reads 0", counter(tb, kGmChanged), 0);
    const bool capable = incr_written && wait_as_capable(tb);
    if (capable) std::printf("-- [GM] asCapable by clock %llu\n", static_cast<unsigned long long>(tb.cycles()));
    return tb.check("[GM] with PTP_INCR written, the peer's Pdelay answers make the port asCapable", capable);
}

//! A gather opened on the count before the peer announces, req held on that selector until
//! the grandmaster has moved and kAfterPulse clocks more, then walked on: entry 0, the
//! count again and GET_AVB_INFO selector 0. Empty when the grandmaster never moved.
std::vector<Beat> hold_through_change(Tb& tb, Peer& peer, const Timeline& timeline) {
    Dut* d = tb.dut();
    std::vector<Beat> beats;
    GsiFace::drive(d, kAspCount);
    tb.edge();
    GsiFace::req(d, true);
    beats.push_back(take_beat<GsiFace>(tb));
    const std::uint64_t start = tb.cycles();
    peer.announce(kPeerGm, kPeerPriority1);
    while (tb.cycles() - start < kGptpBound && !timeline.moved_since(start)) tb.edge();
    const bool moved = timeline.moved_since(start);
    if (moved) tb.run(kAfterPulse);
    for (const GsiFace::Sel& s : {asp_entry(0), kAspCount, kAvbCapture}) {
        if (!moved) break;
        GsiFace::drive(d, s);
        beats.push_back(take_beat<GsiFace>(tb));
    }
    GsiFace::req(d, false);
    tb.edge();
    return moved ? beats : std::vector<Beat>{};
}

//! From reset to the announce, the grandmaster moves once, to the station, and that is an
//! acquisition: the only AVB_INTERFACE event is the link coming up out of reset, a clock
//! before it. From the announce to the end it moves once, to the peer's grandmaster, with
//! each change pulse on that clock and the AVB_INTERFACE event on its fixed clock after.
void grade_timeline(Tb& tb, const Timeline& timeline, std::uint64_t announced) {
    const Timeline::Stretch boot = timeline.between(0, announced);
    const Timeline::Stretch change = timeline.between(announced, tb.cycles());
    print_stretch("from boot to the announce", boot);
    print_stretch("from the announce", change);
    if (tb.check("[GM] from boot the served grandmaster moves once, to the station",
                 boot.moves.size() == 1 && boot.moves[0].to == kThisClock))
        tb.check("[GM] from boot the one AVB_INTERFACE event is the link's, before the grandmaster is published",
                 boot.evt.size() == 1 && boot.evt[0] < boot.moves[0].at);
    if (!tb.check("[GM] after the announce the served grandmaster moves once, from the station to the peer's",
                  change.moves.size() == 1 && change.moves[0].from == kThisClock && change.moves[0].to == kPeerGm))
        return;
    const std::uint64_t at = change.moves[0].at;
    tb.check_eq("[GM] the GET_AVB_INFO change pulse fires once", change.avb.size(), 1);
    tb.check_eq("[GM] the GET_AS_PATH change pulse fires once", change.asp.size(), 1);
    tb.check_eq("[GM] the GET_AVB_INFO change pulse is on the clock the grandmaster moves", first_after(change.avb, at),
                0);
    tb.check_eq("[GM] the GET_AS_PATH change pulse is on the clock the grandmaster moves", first_after(change.asp, at),
                0);
    tb.check_eq("[GM] one counter-change event names AVB_INTERFACE 0", change.evt.size(), 1);
    tb.check_eq("[GM] the event is on its fixed clock after the grandmaster moves", first_after(change.evt, at), 2);
    tb.check_eq("[GM] no counter-change event names another AVB_INTERFACE", boot.stray.size() + change.stray.size(),
                0);
}

//! The peer's grandmaster wins once. A gather held across the change still serves what was
//! captured before it, an entry asked alone after it too, and fresh captures then serve the
//! peer's: the grandmaster, and the path {grandmaster, peer, station} entry by entry.
void check_gm_change(Tb& tb, Peer& peer, const Timeline& timeline) {
    if (!check_before_change(tb)) return;
    const std::uint64_t changed0 = counter(tb, kGmChanged);
    ask<GsiFace>(tb, kAvbCapture);
    const std::uint64_t announced = tb.cycles();
    const std::vector<Beat> held = hold_through_change(tb, peer, timeline);
    if (!tb.check("[GM] once the peer announces, the served grandmaster moves within the bound", !held.empty()))
        return;
    grade_beats(tb, "a gather held across the change serves what was captured before it", held,
                {1, kThisClock, 1, kThisClock});
    tb.check_eq("[GM] after the change an entry asked alone serves the path the last count captured",
                ask<GsiFace>(tb, asp_entry(0)).data, kThisClock);
    tb.check_eq("[GM] a fresh GET_AVB_INFO selector 0 captures the new grandmaster", ask<GsiFace>(tb, kAvbCapture).data,
                kPeerGm);
    grade_beats(tb, "a fresh GET_AS_PATH walks the grandmaster, the peer and the station", as_path_walk(tb, 4),
                {3, kPeerGm, Peer::kClock, kThisClock, 0});
    tb.check_eq("[GM] GPTP_GM_CHANGED moves by one", counter(tb, kGmChanged), changed0 + 1);
    grade_timeline(tb, timeline, announced);
}

//! Every section but [GM], in order: the windows, the events, the snapshot, the edits and
//! software's writes against them.
void check_all_windows(Tb& tb, TimedWrite& csr) {
    wait_edit_ready(tb);
    check_window<CtrFace>(tb, "held gather", CtrFace::candidates());
    check_window<CtrFace>(tb, "held word walk", CtrFace::word_walk());
    check_window<AmapFace>(tb, "held gather", AmapFace::candidates());
    check_gsi(tb);
    check_events(tb);
    check_avb_snapshot(tb);
    check_map_edits(tb);
    check_software_writes(tb, csr);
}

}  // namespace

int main(int argc, char** argv) {
    auto ctx = std::make_unique<VerilatedContext>();
    ctx->commandArgs(argc, argv);
    auto dut = std::make_unique<Dut>(ctx.get());
    const bool list_checks = argc > 1 && std::strcmp(argv[1], "--list-checks") == 0;
    Tb tb(dut.get(), list_checks);
    Peer peer;
    Timeline timeline;
    TimedWrite csr_write;
    if (kGptpPlane) {
        tb.attach(&peer);
        tb.attach(&timeline);
        tb.reset();
        check_gm_change(tb, peer, timeline);
    } else {
        tb.attach(&csr_write);
        tb.reset();
        check_all_windows(tb, csr_write);
    }
    std::printf("ran %llu datapath clocks\n", static_cast<unsigned long long>(tb.cycles()));
    dut->final();
    return tb.finish();
}
