/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 *
 * Strict-priority cases for adp_tx_arbiter.sv (#1106), shared by both
 * harnesses of this suite. sim_main.cpp runs them on a build whose higher
 * source is s_data, sim_super.cpp on one whose higher source is s_adp; the
 * Makefile sets HI_SRC_P and ADP_TX_HI_SRC from one variable each, so the
 * harness always knows which input the build ranks first.
 *
 * Each case drives two queues of frames, one per input, each frame with
 * the cycle it is released. The sink grades every output frame:
 *   - it comes whole from one source (beat index 0..len-1, tlast on the last
 *     beat and on no other), and P1 to P3 and P5 end with both queues empty
 *     and no frame open, so a missing tail cannot pass;
 *   - at every contested frame boundary (both inputs presenting a first beat
 *     on the cycle a frame's first beat is taken) the higher source wins;
 *   - each source's frames leave in order.
 * Cases:
 *   P1  both sources backlogged from the start, with and without
 *       back-pressure: every boundary is contested and the higher source
 *       wins all of them, so its frames all leave before the lower's, and
 *       the lower source waits exactly one back-to-back run of the higher
 *       (MAAP's bound behind the processor at ctl_tx_mux);
 *   P2  a higher frame released while a lower frame is in flight waits for
 *       that frame's last beat and is never spliced into it;
 *   P3  a lower first beat presented under back-pressure loses the boundary
 *       to a higher frame that arrives before the downstream takes a beat;
 *   P4  the higher source at the maximum admitted class A load (75% of each
 *       interval, released as one burst at the interval start) and the lower
 *       source always backlogged: the lower source keeps leaving, every lower
 *       frame starts within the one-merge form of the bound milan_datapath
 *       states beside the talker terms (the downstream always ready), and
 *       every higher burst leaves within its own length plus one lower frame
 *       in flight (sim_trunk.cpp grades the cascade at line rate);
 *   P5  ctl_tx_mux's case: the downstream refuses for a gap after every
 *       frame, as the control lane's IFG gasket does. A higher source that
 *       has its next frame ready when each gap ends takes every boundary, so
 *       the lower source waits for the whole run; one that leaves a boundary
 *       free after every third frame lets the lower source out there, each
 *       lower frame waiting for the gap after its own previous frame and one
 *       run of three.
 */

#ifndef ADP_TX_STRICT_PRIORITY_CASES_HPP
#define ADP_TX_STRICT_PRIORITY_CASES_HPP

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <deque>
#include <vector>

#ifndef ADP_TX_HI_SRC
#error "the Makefile must set ADP_TX_HI_SRC beside -GHI_SRC_P"
#endif

namespace adp_tx_prio {

//! the input HI_SRC_P names: 0 = s_data, 1 = s_adp
constexpr int kHi = ADP_TX_HI_SRC;
constexpr int kLo = 1 - kHi;
constexpr uint8_t kTag[2] = {0xD0, 0xA0};   //! data tag per input, as sim_main.cpp

//! P4: the class A interval, the higher source's admitted share of it, its
//! frame length, and the lower source's frame (the frame in flight F)
constexpr long kIntervalCyc = 400;
constexpr long kHiBurstFrames = 6;
constexpr long kHiFrameBeats = 50;            //! 6 x 50 = 300 = 75% of 400
constexpr long kLoFrameBeats = 40;
constexpr long kAdmittedPct = 75;
constexpr long kLoadIntervals = 20;

//! W, the smallest solution of W = F + (floor(W / T) + 1) x 0.75 T: the
//! lower lane's bound as milan_datapath states it, in cycles at one beat
//! per cycle
constexpr long lower_bound_cyc(long frame, long interval, long pct) {
    long w = frame + interval * pct / 100;
    for (int i = 0; i < 64; i++) {
        long next = frame + (w / interval + 1) * interval * pct / 100;
        if (next == w) break;
        w = next;
    }
    return w;
}

//! P5: the gap the downstream holds after every frame, and the higher run
constexpr long kGapCyc = 16;
constexpr int kRunFrames = 3;

struct Pending { int fidx; int len; long release; };

//! One input's port, so a case names "the higher source" rather than a port
struct Port {
    uint64_t* tdata; uint8_t* tkeep; uint8_t* tvalid; uint8_t* tlast; uint8_t* tready;
};

template <class Dut>
class StrictPriorityCases {
 public:
    StrictPriorityCases(Dut* dut, long& checks, long& fails)
        : dut_(dut), checks_(checks), fails_(fails) {
        port_[0] = {&dut->s_data_tdata, &dut->s_data_tkeep, &dut->s_data_tvalid,
                    &dut->s_data_tlast, &dut->s_data_tready};
        port_[1] = {&dut->s_adp_tdata, &dut->s_adp_tkeep, &dut->s_adp_tvalid,
                    &dut->s_adp_tlast, &dut->s_adp_tready};
    }

    void run_all() {
        printf("== strict priority (#1106): higher source = %s ==\n", kHi ? "s_adp" : "s_data");
        contested_boundaries(false);
        contested_boundaries(true);
        frame_in_flight_is_never_cut();
        stall_time_arrival_takes_the_boundary();
        lower_source_progress_under_admitted_load();
        a_higher_run_holds_the_lower_source_off(false);
        a_higher_run_holds_the_lower_source_off(true);
    }

 private:
    struct Source {
        std::deque<Pending> q;
        int beat = 0;
        long head_since = -1;   //! cycle the head frame's first beat was first presented
    };
    struct Sent { int src; int fidx; long start; long wait; bool contested; };

    void ck(const char* what, long got, long exp) {
        checks_++;
        if (got != exp) { fails_++; printf("  [FAIL] %-56s got=%ld exp=%ld\n", what, got, exp); }
        else            printf("  [ ok ] %-56s = %ld\n", what, got);
    }

    void reset() {
        for (auto& p : port_) { *p.tvalid = 0; *p.tlast = 0; }
        dut_->m_tready = 1;
        dut_->rst_n = 0;
        for (int i = 0; i < 3; i++) edge();
        dut_->rst_n = 1;
        edge();
        for (auto& s : src_) s = Source{};
        sent_.clear();
        cur_.clear();
        lens_[0].clear();
        lens_[1].clear();
        broken_ = 0;
        cycle_ = 0;
        gap_left_ = 0;
    }

    void edge() { dut_->clk_i = 0; dut_->eval(); dut_->clk_i = 1; dut_->eval(); }

    void present(int i) {
        Source& s = src_[i];
        const Port& p = port_[i];
        if (s.q.empty() || s.q.front().release > cycle_) { *p.tvalid = 0; *p.tlast = 0; return; }
        const Pending& f = s.q.front();
        *p.tdata  = (uint64_t(kTag[i]) << 56) | (uint64_t(f.fidx) << 16) | uint64_t(s.beat);
        *p.tkeep  = 0xFF;
        *p.tlast  = (s.beat == f.len - 1);
        *p.tvalid = 1;
        if (s.beat == 0 && s.head_since < 0) s.head_since = cycle_;
    }

    //! one cycle with m_tready as given; the sink and the sources read the
    //! pre-edge handshake (sim_super.cpp's rule)
    void step(bool ready) {
        present(0);
        present(1);
        dut_->m_tready = ready;
        dut_->clk_i = 0; dut_->eval();
        bool acc[2] = {*port_[0].tvalid && *port_[0].tready, *port_[1].tvalid && *port_[1].tready};
        bool first[2] = {*port_[0].tvalid && src_[0].beat == 0, *port_[1].tvalid && src_[1].beat == 0};
        tlast_taken_ = dut_->m_tvalid && dut_->m_tready && dut_->m_tlast;
        if (dut_->m_tvalid && dut_->m_tready) sink(first);
        dut_->clk_i = 1; dut_->eval();
        for (int i = 0; i < 2; i++) {
            if (!acc[i]) continue;
            Source& s = src_[i];
            if (++s.beat == s.q.front().len) { s.beat = 0; s.q.pop_front(); s.head_since = -1; }
        }
        cycle_++;
    }

    void sink(const bool first[2]) {
        uint64_t d = dut_->m_tdata;
        int src = ((d >> 56) & 0xFF) == kTag[1] ? 1 : 0;
        int fidx = int((d >> 16) & 0xFFFF);
        int beat = int(d & 0xFFFF);
        if (cur_.empty()) {
            long wait = cycle_ - src_[src].head_since;
            sent_.push_back({src, fidx, cycle_, wait, first[0] && first[1]});
        }
        const Sent& open = sent_.back();
        if (src != open.src || fidx != open.fidx || beat != int(cur_.size())) broken_++;
        //! tlast exactly on the frame's last beat: an early tlast cuts the
        //! frame, a missing one splices the next frame into it
        const bool known = fidx < int(lens_[src].size());
        if (!known || bool(dut_->m_tlast) != (beat == lens_[src][fidx] - 1)) broken_++;
        cur_.push_back(d);
        if (dut_->m_tlast) cur_.clear();
    }

    void queue(int i, int fidx, int len, long release) {
        src_[i].q.push_back({fidx, len, release});
        if (int(lens_[i].size()) <= fidx) lens_[i].resize(fidx + 1, 0);
        lens_[i][fidx] = len;
    }

    bool drained() const { return src_[0].q.empty() && src_[1].q.empty() && cur_.empty(); }

    void run_until_drained(long limit, bool (*ready)(long)) {
        for (long c = 0; c < limit && !drained(); c++) step(ready(cycle_));
    }

    //! contested boundaries the higher source lost: strict priority allows none
    long contested_lost_by_hi() const {
        return std::count_if(sent_.begin(), sent_.end(),
                             [](const Sent& s) { return s.contested && s.src != kHi; });
    }
    long contested() const {
        return std::count_if(sent_.begin(), sent_.end(), [](const Sent& s) { return s.contested; });
    }
    long frames_of(int who) const {
        return std::count_if(sent_.begin(), sent_.end(), [who](const Sent& s) { return s.src == who; });
    }
    bool in_order(int who) const {
        int next = 0;
        for (const Sent& s : sent_) if (s.src == who && s.fidx != next++) return false;
        return true;
    }

    static bool always(long) { return true; }
    static bool toggled(long c) { return c % 3 != 0; }

    // ---- P1 -------------------------------------------------------------
    void contested_boundaries(bool backpressure) {
        reset();
        const int lens[4] = {4, 1, 7, 3};
        for (int k = 0; k < 4; k++) { queue(kHi, k, lens[k], 0); queue(kLo, k, lens[3 - k], 0); }
        run_until_drained(400, backpressure ? toggled : always);
        printf(" P1 both backlogged%s\n", backpressure ? ", back-pressure" : "");
        ck("P1 both sources drained, no frame open", drained(), 1);
        ck("P1 every frame delivered", long(sent_.size()), 8);
        ck("P1 frame in flight never cut", broken_, 0);
        ck("P1 contested boundaries seen", contested(), 4);
        ck("P1 every contested boundary granted to the higher source", contested_lost_by_hi(), 0);
        bool hi_first = sent_.size() == 8;
        for (size_t k = 0; hi_first && k < 4; k++) hi_first = sent_[k].src == kHi;
        ck("P1 the higher source's frames all leave first", hi_first, 1);
        ck("P1 each source in order", in_order(kHi) && in_order(kLo), 1);
        //! the bound ctl_tx_mux states for MAAP: one back-to-back run of the
        //! processor, here the higher source's 4 + 1 + 7 + 3 beats
        if (!backpressure)
            ck("P1 the lower source waits one back-to-back run of the higher",
               sent_.size() == 8 ? sent_[4].wait : -1, 15);
    }

    // ---- P2 -------------------------------------------------------------
    void frame_in_flight_is_never_cut() {
        reset();
        queue(kLo, 0, 12, 0);
        queue(kHi, 0, 5, 3);     //! released with the lower frame three beats in
        queue(kLo, 1, 2, 3);
        run_until_drained(200, always);
        printf(" P2 higher frame arrives mid-frame\n");
        ck("P2 both sources drained, no frame open", drained(), 1);
        ck("P2 every frame delivered", long(sent_.size()), 3);
        ck("P2 frame in flight never cut", broken_, 0);
        bool order = sent_.size() == 3 && sent_[0].src == kLo && sent_[1].src == kHi
                     && sent_[2].src == kLo;
        ck("P2 the lower frame finishes, then the higher one", order, 1);
        ck("P2 the higher frame waits only for the frame in flight",
           sent_.size() > 1 ? sent_[1].wait : -1, 12 - 3);
    }

    // ---- P3 -------------------------------------------------------------
    static bool late_ready(long c) { return c >= 10; }
    void stall_time_arrival_takes_the_boundary() {
        reset();
        queue(kLo, 0, 3, 0);     //! presented into a refusing downstream
        queue(kHi, 0, 3, 5);     //! arrives during the refusal
        run_until_drained(100, late_ready);
        printf(" P3 higher frame arrives while a lower first beat is refused\n");
        ck("P3 both sources drained, no frame open", drained(), 1);
        ck("P3 every frame delivered", long(sent_.size()), 2);
        ck("P3 frame in flight never cut", broken_, 0);
        ck("P3 stall-time arrival takes the boundary", sent_.empty() ? -1 : sent_[0].src, kHi);
        ck("P3 contested boundaries seen", contested(), 1);
        ck("P3 every contested boundary granted to the higher source", contested_lost_by_hi(), 0);
    }

    // ---- P4: the one-merge form of the bound, the downstream always ready --
    void lower_source_progress_under_admitted_load() {
        reset();
        int hf = 0;
        for (long n = 0; n < kLoadIntervals; n++)
            for (long k = 0; k < kHiBurstFrames; k++) queue(kHi, hf++, kHiFrameBeats, n * kIntervalCyc);
        for (int k = 0; k < 400; k++) queue(kLo, k, kLoFrameBeats, 0);
        const long end = kLoadIntervals * kIntervalCyc;
        for (long c = 0; c < end; c++) step(true);
        //! frames the lower source started: the open one counts
        const long lo = frames_of(kLo);
        const long bound = lower_bound_cyc(kLoFrameBeats, kIntervalCyc, kAdmittedPct);
        long lo_wait = 0;
        for (const Sent& s : sent_) if (s.src == kLo) lo_wait = std::max(lo_wait, s.wait);
        //! the last higher frame of each burst against its release
        long burst_late = 0;
        for (const Sent& s : sent_)
            if (s.src == kHi && s.fidx % kHiBurstFrames == kHiBurstFrames - 1) {
                long done = s.start + kHiFrameBeats - (s.fidx / kHiBurstFrames) * kIntervalCyc;
                burst_late = std::max(burst_late, done - kHiBurstFrames * kHiFrameBeats);
            }
        printf(" P4 higher at %ld%% of each %ld-cycle interval, lower always backlogged: "
               "%ld lower frames, worst lower wait %ld (bound %ld)\n",
               kAdmittedPct, kIntervalCyc, lo, lo_wait, bound);
        ck("P4 frame in flight never cut", broken_, 0);
        ck("P4 every higher frame delivered", frames_of(kHi), kLoadIntervals * kHiBurstFrames);
        //! the 100 free cycles of an interval hold two whole lower frames
        ck("P4 lower source progress under full admitted load",
           lo >= kLoadIntervals * 2, 1);
        ck("P4 lower source wait within the bound", lo_wait <= bound, 1);
        ck("P4 higher burst late by at most one lower frame in flight",
           burst_late < kLoFrameBeats, 1);
        ck("P4 each source in order", in_order(kHi) && in_order(kLo), 1);
    }

    // ---- P5 -------------------------------------------------------------
    //! one cycle behind a gasket: after every accepted tlast the downstream
    //! refuses for kGapCyc cycles, so the next boundary is the gap's end
    void step_gapped() {
        const bool ready = gap_left_ == 0;
        if (gap_left_ > 0) gap_left_--;
        step(ready);
        if (tlast_taken_) gap_left_ = kGapCyc;
    }

    void a_higher_run_holds_the_lower_source_off(bool free_boundary) {
        reset();
        const int len = 4;
        const int runs = 4;
        const int n_hi = runs * kRunFrames;
        //! one higher frame per frame plus gap, each ready by the cycle the
        //! gap ends; with free_boundary each run of three is followed by one
        //! empty pitch, a boundary the higher source leaves free
        const long pitch = len + kGapCyc;
        for (int k = 0; k < n_hi; k++) {
            long at = k * pitch;
            if (free_boundary) at = (k / kRunFrames) * (kRunFrames + 1) * pitch + (k % kRunFrames) * pitch;
            queue(kHi, k, len, at);
        }
        for (int k = 0; k < runs; k++) queue(kLo, k, len, 0);
        for (long c = 0; c < 4000 && !drained(); c++) step_gapped();
        long first_lo = -1;
        long lo_wait = 0;
        for (size_t k = 0; k < sent_.size(); k++)
            if (sent_[k].src == kLo) {
                if (first_lo < 0) first_lo = long(k);
                lo_wait = std::max(lo_wait, sent_[k].wait);
            }
        printf(" P5 behind a %ld-cycle gap, the higher source %s: first lower frame at "
               "position %ld, worst lower wait %ld\n", kGapCyc,
               free_boundary ? "leaves every third boundary free" : "always ready",
               first_lo, lo_wait);
        ck("P5 both sources drained, no frame open", drained(), 1);
        ck("P5 frame in flight never cut", broken_, 0);
        ck("P5 each source in order", in_order(kHi) && in_order(kLo), 1);
        ck("P5 every contested boundary granted to the higher source", contested_lost_by_hi(), 0);
        if (!free_boundary) {
            //! strict priority: the whole run first, then the lower source
            ck("P5 an always-ready higher source holds the lower source off for its whole run",
               first_lo, n_hi);
        } else {
            //! the lower source leaves at each free boundary, one per run
            bool one_per_run = long(sent_.size()) == n_hi + runs;
            for (int r = 0; one_per_run && r < runs; r++)
                one_per_run = sent_[size_t(r * (kRunFrames + 1) + kRunFrames)].src == kLo;
            ck("P5 the lower source leaves at the first free boundary after each run", one_per_run, 1);
            //! the gap after its own previous frame, then one run of three
            ck("P5 each lower frame waits one gap and one higher run",
               lo_wait, kGapCyc + kRunFrames * pitch);
        }
    }

    Dut* dut_;
    long& checks_;
    long& fails_;
    Port port_[2];
    Source src_[2];
    std::vector<Sent> sent_;
    std::vector<uint64_t> cur_;
    std::vector<int> lens_[2];   //! each queued frame's length, by source and index
    long broken_ = 0;
    long cycle_ = 0;
    long gap_left_ = 0;
    bool tlast_taken_ = false;   //! the last step's handshake took a tlast
};

}  // namespace adp_tx_prio

#endif  // ADP_TX_STRICT_PRIORITY_CASES_HPP
