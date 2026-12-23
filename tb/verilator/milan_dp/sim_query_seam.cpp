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
//           accepting edge
//   [AMAP]  GET_AUDIO_MAP: the same, over the page walk
//   [GSI]   GET_STREAM_INFO, GET_AVB_INFO and the format judge: the same
//   [EVT]   a link edge: one counter-change event naming AVB_INTERFACE 0, and
//           the LINK_UP / LINK_DOWN counters it moves
//   [EDIT]  ADD/REMOVE_AUDIO_MAPPINGS: a duplicate REMOVE, conflicting claims in
//           one command on the channel it freed, and a phase-5 beat held for 16 clocks
//
// The last line before the tally is a digest of every window output and every
// event output on every clock. Two builds that answer alike print the same
// digest; a move compares the parent's against its own.
//
// Each failing check prints FAIL with its label; the tally line is the verdict.

#include <cstdint>
#include <cstdio>
#include <memory>
#include <utility>
#include <vector>

#include "Vmilan_datapath.h"
#include "verilated.h"

#ifndef QSEAM_N_STREAMS
#error "the Makefile passes the shape's N_STREAMS as QSEAM_N_STREAMS"
#endif
#ifndef QSEAM_IN_PAGE
#error "the Makefile passes the shape's ADP_DMAP_IN_PAGE_C as QSEAM_IN_PAGE"
#endif

namespace {

using Dut = Vmilan_datapath;

//! Descriptor types of IEEE 1722.1-2021 Table 7-1.
constexpr std::uint16_t kEntity = 0x0000;
constexpr std::uint16_t kStreamInput = 0x0005;
constexpr std::uint16_t kStreamOutput = 0x0006;
constexpr std::uint16_t kAvbInterface = 0x0009;
constexpr std::uint16_t kStreamPortIn = 0x000E;
constexpr std::uint16_t kStreamPortOut = 0x000F;
constexpr std::uint16_t kClockDomain = 0x0024;

//! i_ctl_restore = {RB, CLOSED, BLANK, FAIL, DONE, BUSY}: the firmware's restore is done,
//! so the boot map writer sweeps once and releases the edit window.
constexpr std::uint8_t kRestoreDone = 0x02;

//! The longest any single wait below may last, in clocks: far above every measured one.
constexpr int kBound = 2000;

class Tb {
 public:
    explicit Tb(Dut* d) : d_(d) {}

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

    //! The rising edge. The outputs seen just before it are folded into the digest.
    void edge() {
        settle();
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
        d_->i_ctl_restore = kRestoreDone;
        run(20);
        d_->axis_resetn = 1;
        d_->gtx_resetn = 1;
        run(20);
    }

    void check(const char* label, bool ok) {
        ++checks_;
        if (!ok) {
            ++fail_;
            std::printf("FAIL %s\n", label);
        }
    }
    void check_eq(const char* label, std::uint64_t got, std::uint64_t want) {
        ++checks_;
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
    //! FNV-1a over one value's eight bytes.
    void fold(std::uint64_t v) {
        for (int i = 0; i < 8; ++i) {
            digest_ ^= (v >> (8 * i)) & 0xFFu;
            digest_ *= 0x100000001B3ull;
        }
    }
    void fold_outputs() {
        fold(d_->o_ctl_ctr_data);
        fold(d_->o_ctl_amap_data);
        fold(d_->o_ctl_edit_data);
        fold(d_->o_ctl_gsi_data);
        fold((std::uint64_t{d_->o_ctl_ctr_wait} << 0) | (std::uint64_t{d_->o_ctl_amap_wait} << 1) |
             (std::uint64_t{d_->o_ctl_edit_wait} << 2) | (std::uint64_t{d_->o_ctl_gsi_wait} << 3) |
             (std::uint64_t{d_->o_ctl_ctr_chg_valid} << 4) | (std::uint64_t{d_->o_ctl_avb_chg_p} << 5) |
             (std::uint64_t{d_->o_ctl_asp_chg_p} << 6) | (std::uint64_t{d_->o_ctl_amap_wr_p} << 7) |
             (std::uint64_t{d_->o_ctl_ctr_chg_type} << 16) | (std::uint64_t{d_->o_ctl_ctr_chg_index} << 32));
    }

    Dut* d_;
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
        d->i_ctl_ctr_type = s.type;
        d->i_ctl_ctr_index = s.index;
        d->i_ctl_ctr_word = s.word;
    }
    static void req(Dut* d, bool on) { d->i_ctl_ctr_req = on; }
    static bool wait(const Dut* d) { return d->o_ctl_ctr_wait; }
    static std::uint64_t data(const Dut* d) { return d->o_ctl_ctr_data; }
    //! the selector registers, then two serve stages: asked fresh, wait falls on the third clock
    static int latency(const Sel&) { return 2; }
    static std::vector<Sel> candidates() {
        return {{kStreamInput, 0, 32}, {kAvbInterface, 0, 32}, {kClockDomain, 0, 32},
                {kStreamOutput, 0, 32}, {kEntity, 0, 0},        {kStreamInput, 0, 11}};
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
        d->i_ctl_amap_type = s.type;
        d->i_ctl_amap_index = s.index;
        d->i_ctl_amap_map_index = s.map;
        d->i_ctl_amap_sel = s.sel;
        d->i_ctl_amap_rec = s.rec;
    }
    static void req(Dut* d, bool on) { d->i_ctl_amap_req = on; }
    static bool wait(const Dut* d) { return d->o_ctl_amap_wait; }
    static std::uint64_t data(const Dut* d) { return d->o_ctl_amap_data; }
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

//! GET_STREAM_INFO (kind 0), GET_AVB_INFO (kind 1) and GET_AS_PATH (kind 2); kind 0
//! selector 15 is the SET_STREAM_FORMAT judge of the proposal on prop.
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
        d->i_ctl_gsi_kind = s.kind;
        d->i_ctl_gsi_type = s.type;
        d->i_ctl_gsi_index = s.index;
        d->i_ctl_gsi_sel = s.sel;
        d->i_ctl_gsi_ord = s.ord;
        d->i_ctl_gsi_prop = s.prop;
    }
    static void req(Dut* d, bool on) { d->i_ctl_gsi_req = on; }
    static bool wait(const Dut* d) { return d->o_ctl_gsi_wait; }
    static std::uint64_t data(const Dut* d) { return d->o_ctl_gsi_data; }
    static int latency(const Sel&) { return 2; }
    //! The judge's proposals are the stream's own current format (selector 1), read first,
    //! and that format with bit 52 set, which no row supports. The proposal is not one of
    //! the fields the live match compares, so two judge selectors that differ in the
    //! proposal alone never sit side by side here (check_judge_hold says why).
    static std::vector<Sel> candidates(std::uint64_t in_fmt, std::uint64_t out_fmt) {
        return {{0, kStreamInput, 0, 0, 0, 0},  {0, kStreamInput, 0, 15, 0, in_fmt},
                {0, kStreamInput, 0, 1, 0, 0},  {0, kStreamOutput, 0, 1, 0, 0},
                {0, kStreamOutput, 0, 0, 0, 0}, {1, kAvbInterface, 0, 1, 0, 0},
                {0, kStreamOutput, 0, 15, 0, out_fmt ^ (1ull << 52)}};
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
//! neighbour's answer is visible; each answer is graded against its fresh latency.
template <class F>
std::vector<std::pair<typename F::Sel, std::uint64_t>> distinct_answers(Tb& tb,
                                                                        const std::vector<typename F::Sel>& cands) {
    std::vector<std::pair<typename F::Sel, std::uint64_t>> kept;
    char label[160];
    for (const auto& s : cands) {
        const Beat b = ask<F>(tb, s);
        std::snprintf(label, sizeof label, "%s a selector asked once is answered on its fixed clock", F::kTag);
        tb.check_eq(label, static_cast<std::uint64_t>(b.waited), static_cast<std::uint64_t>(F::latency(s)));
        bool fresh = true;
        for (const auto& k : kept) fresh = fresh && k.second != b.data;
        if (fresh) kept.emplace_back(s, b.data);
    }
    return kept;
}

//! The held gather: each beat carries its own selector's settled answer, and after each
//! accepting edge wait rises again for one clock more than a fresh ask waits.
template <class F>
void grade_held(Tb& tb, const std::vector<std::pair<typename F::Sel, std::uint64_t>>& ref) {
    char label[160];
    std::snprintf(label, sizeof label, "%s at least three selectors answer differently (vacuity guard)", F::kTag);
    tb.check(label, ref.size() >= 3);
    std::vector<typename F::Sel> order;
    for (int lap = 0; lap < 2; ++lap)
        for (const auto& r : ref) order.push_back(r.first);
    const std::vector<Beat> beats = ask_held<F>(tb, order);
    for (std::size_t i = 0; i < beats.size(); ++i) {
        const auto& want = ref[i % ref.size()];
        std::snprintf(label, sizeof label, "%s a held gather's beat carries its own selector's answer (beat %zu)",
                      F::kTag, i);
        tb.check_eq(label, beats[i].data, want.second);
        const int fresh = F::latency(want.first) + (i ? 1 : 0);
        std::snprintf(label, sizeof label, "%s a held gather's beat waits for its own selector (beat %zu)", F::kTag,
                      i);
        tb.check_eq(label, static_cast<std::uint64_t>(beats[i].waited), static_cast<std::uint64_t>(fresh));
    }
}

template <class F>
void check_window(Tb& tb, const std::vector<typename F::Sel>& cands) {
    const auto ref = distinct_answers<F>(tb, cands);
    std::printf("-- %s %zu of %zu selectors answer differently\n", F::kTag, ref.size(), cands.size());
    grade_held<F>(tb, ref);
}

//! The judge reads the proposal live, beside the registered selector, so the proposal is
//! not part of the live match: between two proposals a requester drops req, as the
//! mailbox crossing does, or moves a matched field. Moved alone with req held, the next
//! beat is taken at once with the previous proposal's verdict. Reported, not graded; the
//! digest carries it, so a move that changed it would show there.
void report_judge_hold(Tb& tb, std::uint64_t in_fmt) {
    const GsiFace::Sel ok{0, kStreamInput, 0, 15, 0, in_fmt};
    GsiFace::Sel bad = ok;
    bad.prop ^= 1ull << 52;
    const std::vector<Beat> held = ask_held<GsiFace>(tb, {ok, bad});
    const Beat alone = ask<GsiFace>(tb, bad);
    std::printf("  [i]    [GSI] the judge, its proposal moved alone with req held: 0x%llx, then 0x%llx after %d "
                "clocks; that proposal asked alone: 0x%llx\n",
                static_cast<unsigned long long>(held[0].data), static_cast<unsigned long long>(held[1].data),
                held[1].waited, static_cast<unsigned long long>(alone.data));
}

void check_gsi(Tb& tb) {
    const std::uint64_t in_fmt = ask<GsiFace>(tb, {0, kStreamInput, 0, 1, 0, 0}).data;
    const std::uint64_t out_fmt = ask<GsiFace>(tb, {0, kStreamOutput, 0, 1, 0, 0}).data;
    check_window<GsiFace>(tb, GsiFace::candidates(in_fmt, out_fmt));
    report_judge_hold(tb, in_fmt);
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
        if (d->o_ctl_ctr_chg_valid) {
            const bool avb = d->o_ctl_ctr_chg_type == kAvbInterface && d->o_ctl_ctr_chg_index == 0;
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

void check_events(Tb& tb) {
    const std::uint64_t up0 = counter(tb, 0);
    const std::uint64_t down0 = counter(tb, 1);
    tb.check("[EVT] at rest LINK_UP is LINK_DOWN + 1 (Milan v1.2 5.3.6.3)", up0 == down0 + 1);
    check_link_event(tb, false, up0, down0);
    check_link_event(tb, true, up0, down0 + 1);
}

// ---- the map edit -------------------------------------------------------------------------

//! One ADD or REMOVE_AUDIO_MAPPINGS command on STREAM_PORT_OUTPUT 0.
struct Edit {
    bool remove;
    std::uint16_t count;
};

//! A mapping as the record carries it: {stream_index, stream_channel, cluster_offset, cluster_channel}.
std::uint64_t record(std::uint16_t sc, std::uint16_t co) {
    return (std::uint64_t{sc} << 32) | (std::uint64_t{co} << 16);
}

//! One beat: the fields on a clock with req low (the split registers the capture-source
//! word of the record's cluster), req for `hold` clocks, then low again. Returns the
//! verdict bit and the live-write pulses the beat raised.
struct EditBeat {
    unsigned verdict;
    int writes;
};
EditBeat edit_beat(Tb& tb, const Edit& e, unsigned phase, unsigned rec, std::uint64_t rec_word, int hold = 1) {
    Dut* d = tb.dut();
    d->i_ctl_edit_type = kStreamPortOut;
    d->i_ctl_edit_index = 0;
    d->i_ctl_edit_remove = e.remove;
    d->i_ctl_edit_count = e.count;
    d->i_ctl_edit_phase = phase;
    d->i_ctl_edit_rec = rec;
    d->i_ctl_edit_record = rec_word;
    tb.edge();
    d->i_ctl_edit_req = 1;
    tb.settle();
    EditBeat b{static_cast<unsigned>(d->o_ctl_edit_data & 1u), 0};
    for (int c = 0; c < hold; ++c) {
        tb.settle();
        b.writes += d->o_ctl_amap_wr_p;
        tb.edge();
    }
    d->i_ctl_edit_req = 0;
    tb.edge();
    return b;
}

void wait_edit_ready(Tb& tb) {
    int n = 0;
    for (tb.settle(); tb.dut()->o_ctl_edit_wait && n < kBound; ++n) tb.edge();
    tb.check("[EDIT] the boot map writer releases the edit window", n < kBound);
}

//! A REMOVE naming the power-on mapping of stream channel 1 to cluster 1 twice, committed:
//! both records are accepted, the first commit beat writes the live map once and the
//! duplicate's writes nothing. Channel 1 is free afterwards.
void check_duplicate_remove(Tb& tb) {
    const Edit rm{true, 2};
    const std::uint64_t one = record(1, 1);
    tb.check_eq("[EDIT] remove: phase 0 opens a REMOVE", edit_beat(tb, rm, 0, 0, 0).verdict, 1);
    tb.check_eq("[EDIT] remove: the live mapping is accepted", edit_beat(tb, rm, 4, 0, one).verdict, 1);
    tb.check_eq("[EDIT] remove: the duplicate record is accepted", edit_beat(tb, rm, 4, 1, one).verdict, 1);
    tb.check_eq("[EDIT] remove: phase 1 can commit", edit_beat(tb, rm, 1, 0, 0).verdict, 1);
    tb.check_eq("[EDIT] remove: the first commit beat writes the live map once",
                static_cast<std::uint64_t>(edit_beat(tb, rm, 5, 0, one).writes), 1);
    tb.check_eq("[EDIT] remove: the duplicate's commit beat writes nothing",
                static_cast<std::uint64_t>(edit_beat(tb, rm, 5, 1, one).writes), 0);
    tb.check_eq("[EDIT] remove: phase 2 reports the change", edit_beat(tb, rm, 2, 0, 0).verdict, 1);
}

//! Three records of one ADD on the freed channel 1: the same mapping twice is one claim,
//! and the claimed channel to another cluster is refused, though the live map alone would
//! take it. The command is then dropped. Clusters 5 and 6 exist on both shapes' port 0.
void check_conflicting_claims(Tb& tb) {
    const Edit add{false, 3};
    tb.check_eq("[EDIT] claims: phase 0 opens an ADD on the dynamic port", edit_beat(tb, add, 0, 0, 0).verdict, 1);
    tb.check_eq("[EDIT] claims: a free channel's first mapping is accepted",
                edit_beat(tb, add, 4, 0, record(1, 5)).verdict, 1);
    tb.check_eq("[EDIT] claims: the same mapping again is accepted",
                edit_beat(tb, add, 4, 1, record(1, 5)).verdict, 1);
    tb.check_eq("[EDIT] claims: the claimed channel to another cluster is refused",
                edit_beat(tb, add, 4, 2, record(1, 6)).verdict, 0);
    tb.check_eq("[EDIT] claims: phase 3 drops the command", edit_beat(tb, add, 3, 0, 0).verdict, 1);
}

//! An ADD puts channel 1's power-on mapping back. Its phase-5 beat is held for 16 clocks
//! while the live map catches up, and writes once all the same.
void check_held_commit_beat(Tb& tb) {
    const Edit add{false, 1};
    const std::uint64_t one = record(1, 1);
    tb.check_eq("[EDIT] put back: phase 0 opens an ADD", edit_beat(tb, add, 0, 0, 0).verdict, 1);
    tb.check_eq("[EDIT] put back: the mapping is accepted", edit_beat(tb, add, 4, 0, one).verdict, 1);
    tb.check_eq("[EDIT] put back: phase 1 can commit", edit_beat(tb, add, 1, 0, 0).verdict, 1);
    tb.check_eq("[EDIT] put back: a commit beat held for 16 clocks writes once",
                static_cast<std::uint64_t>(edit_beat(tb, add, 5, 0, one, 16).writes), 1);
    tb.check_eq("[EDIT] put back: phase 2 reports the change", edit_beat(tb, add, 2, 0, 0).verdict, 1);
}

}  // namespace

int main(int argc, char** argv) {
    auto ctx = std::make_unique<VerilatedContext>();
    ctx->commandArgs(argc, argv);
    auto dut = std::make_unique<Dut>(ctx.get());
    Tb tb(dut.get());
    tb.reset();
    wait_edit_ready(tb);
    check_window<CtrFace>(tb, CtrFace::candidates());
    check_window<AmapFace>(tb, AmapFace::candidates());
    check_gsi(tb);
    check_events(tb);
    check_duplicate_remove(tb);
    check_conflicting_claims(tb);
    check_held_commit_beat(tb);
    std::printf("ran %llu datapath clocks\n", static_cast<unsigned long long>(tb.cycles()));
    dut->final();
    return tb.finish();
}
