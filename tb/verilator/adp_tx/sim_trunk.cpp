/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 *
 * The lower classes' bound at the MAC TX trunk (#1106), graded on the last two
 * merges as milan_datapath ranks them (trunk_wrap.sv): gptp_ctl_mux puts gPTP
 * above the control lane, adp_tx_mux puts class A above both. The control
 * lane reaches gptp_ctl_mux through the product's frame FIFO (#1115) and IFG
 * gasket, both in the wrapper. The terms and the bounds are the ones
 * milan_datapath states beside the talker terms.
 *
 * Time is 50 MHz datapath cycles; T, the class A interval, is 125 us. The MAC
 * is modelled as its store-and-forward FIFO is built (sw/litex/milan_soc.py):
 * eight frame slots, counting the frame on the line and the one arriving, and
 * 512 beats of payload. A beat is charged when the MAC takes it and freed for
 * every eight payload octets sent after the preamble and start delimiter; a
 * slot is freed when its frame's line time ends. A frame is sent only once
 * all of it is in, and each costs its octets plus the FCS, preamble, start
 * delimiter and gap at the line rate.
 *
 * The sources, each one at 1 Gb/s and 100 Mb/s:
 *   class A  138-octet frames, as many as fit in 75% of T on the line (the
 *            builder's admission, 74.6% and 72.6% here), one beat a cycle;
 *   control  backlogged, fed one octet a cycle into 8-octet beats (nine
 *            cycles a beat, the mailbox and processor packers) into the
 *            frame FIFO, which offers each frame whole, one beat a cycle,
 *            and the gasket holds 512 cycles after each frame;
 *   gPTP     90-octet frames, one beat a cycle (the plane's frame FIFO).
 * Three runs at each rate:
 *   T  the MAC starts with all eight slots and all 512 beats full; class A at
 *      every interval start; control a long-to-short mix of 1,518, 576, 1,518
 *      and 64 octets; gPTP every other interval at a phase that sweeps it;
 *   W  the MAC starts empty and thirteen 576-octet control frames fill it,
 *      then 1,514-octet ones follow. On the cycle after the first of those
 *      starts into the MAC, one gPTP frame is offered and the class A
 *      releases begin, so the MAC's whole backlog is ahead of both lower
 *      classes when their wait starts.
 *   R  the MAC takes every beat it is offered; control backlogged with
 *      1,514-octet frames, and one class A frame an interval at a phase that
 *      sweeps it. Class A must wait at most one lower frame's beats, one a
 *      cycle: the frame FIFO stores each control frame whole, so a frame in
 *      flight holds the trunk for its 190 beats and not its 1,702-cycle fill.
 * Each gPTP and control frame waits from the cycle its first beat is valid at
 * gptp_ctl_mux (a control frame's at the gasket's output) to the cycle the
 * MAC takes that beat, and must start within
 *   gPTP     W = E + B + H + (floor(W / T) + 1) x 0.75 T
 *   control  W = E + B + G + H + (floor(W / T) + 1) x 0.75 T,
 * E the line time the MAC can owe when the wait starts (_mac_tx_egress_octets,
 * 8-octet beats, crossed), B a maximum control frame's line time,
 * G the line time of the six gPTP frames a wait may meet, and H the line's
 * idle while one-beat-a-cycle frames fill, under two maximum frames' fill.
 * Also graded: every frame whole and in order, every frame closed when the run
 * stops, class A takes every contested boundary at adp_tx_mux and gPTP every
 * one at gptp_ctl_mux, every class A and gPTP frame leaves, the control lane
 * keeps leaving, no watchdog closes a frame on a legal wait, adp_tx_mux's
 * watchdog stays quiet and gptp_ctl_mux's does at 1 Gb/s, at 100 Mb/s a wait
 * runs across more than one class A release, and W's gPTP wait is past F + B,
 * the allowance for one frame slot of backlog.
 *
 * Exit 0 = pass, non-zero = fail.
 */

#include "Vadp_tx_trunk.h"
#include "verilated.h"
#include "../../common/verilator_harness.hpp"
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <deque>
#include <vector>

namespace {

constexpr long kIntervalCyc = 6250;     //! T, 125 us at 50 MHz
constexpr long kAdmittedPct = 75;       //! the class A admission
constexpr long kIntervals = 48;         //! intervals with releases
constexpr long kDrainCyc = 40 * kIntervalCyc;
constexpr int kMaxFrameBytes = 1518;    //! a maximum tagged frame less its FCS
constexpr int kLongCtlBytes = 1514;     //! W's backlogged control frames
constexpr int kMidCtlBytes = 576;
constexpr int kSmallCtlBytes = 64;
constexpr int kClassABytes = 138;
constexpr int kGptpBytes = 90;          //! the plane's longest, Announce or Follow_Up
constexpr int kWarmFrames = 13;         //! W's 576-octet frames ahead of the long ones
constexpr int kCtlFrames = 400;
constexpr long kPackerCycPerBeat = 9;   //! eight octets a cycle each, then the hand-off
constexpr int kGptpPerWait = 6;         //! G's frame count
constexpr size_t kMacSlots = 8;         //! _MAC_TX_SF_PARAM_DEPTH
constexpr long kMacPayloadBeats = 512;  //! _MAC_TX_SF_PAYLOAD_DEPTH
constexpr int kFullStartBytes = 512;    //! T's starting frames: 8 x 64 beats fill both limits
constexpr long kOctetUnits = 16;        //! line accounting in sixteenths of an octet

//! E, _mac_tx_egress_octets(8, crossed): every beat the MAC's buffers hold
//! (its datapath crossing, the store-and-forward FIFO and the core's crossing
//! and stages, each output register included), the framing of every frame
//! those beats can belong to, and one maximum envelope frame on the line
constexpr long kCdcBeats = 16 + 1;
constexpr long kSfBeats = 512 + 1;
constexpr long kCoreBeats = 32 + 2;
constexpr long kBacklogFrames = kCdcBeats + 8 + 2 + kCoreBeats;
constexpr long kBacklogOctets = (kCdcBeats + kSfBeats + kCoreBeats) * 8
                                + kBacklogFrames * (60 + 4 + 8 + 12) + (2000 + 8 + 12);
static_assert(kBacklogOctets == 11656, "E as milan_soc.py states it at 8-octet beats");

struct Rate { const char* name; long units_per_cycle; };
constexpr Rate kRates[] = {{"1 Gb/s", 40}, {"100 Mb/s", 4}};   //! 2.5 and 0.25 octets a cycle

enum Src { kA = 0, kG = 1, kC = 2 };
constexpr uint8_t kTag[3] = {0xAA, 0x66, 0xCC};
const char* const kName[3] = {"class A", "gPTP", "control"};

long line_units(int bytes) { return (std::max(bytes, 60) + 4 + 8 + 12) * kOctetUnits; }
double line_cyc(int bytes, const Rate& r) { return double(line_units(bytes)) / double(r.units_per_cycle); }
int beats_of(int bytes) { return (bytes + 7) / 8; }

//! W, the smallest solution of W = D + (floor(W / T) + 1) x 0.75 T
double bound_cyc(double d) {
    const double a = double(kIntervalCyc * kAdmittedPct) / 100.0;
    double w = d + a;
    for (int i = 0; i < 1000; i++) {
        const double next = d + (std::floor(w / double(kIntervalCyc)) + 1.0) * a;
        if (next == w) break;
        w = next;
    }
    return w;
}

struct Frame { int id; int bytes; long release; };
struct MacFrame { int bytes; bool complete; };

class TrunkBoundHarness {
 public:
    int run() {
        for (const Rate& r : kRates) {
            grade_full_start(r);
            grade_warm_up(r);
            grade_ready_mac(r);
        }
        printf("--------------------------------------------------------------\n");
        printf("checks: %ld   failures: %ld\n", checks_, fails_);
        printf("RESULT: %s\n", fails_ ? "FAIL" : "PASS");
        return fails_ ? 1 : 0;
    }

 private:
    struct Source {
        std::deque<Frame> q;
        int beat = 0;
        long ready_at = 0;      //! cycle the next beat is ready
        long head_since = -1;   //! cycle the head frame's first beat was first valid
        long pace = 1;          //! cycles a beat
    };
    struct Port { uint64_t* tdata; uint8_t* tkeep; uint8_t* tvalid; uint8_t* tlast; uint8_t* tready; };

    void ck(const char* what, long got, long exp) {
        checks_++;
        if (got != exp) { fails_++; printf("  [FAIL] %-64s got=%ld exp=%ld\n", what, got, exp); }
        else            printf("  [ ok ] %-64s = %ld\n", what, got);
    }
    void ck_label(const Rate& r, const char* what, long got, long exp) {
        char label[160];
        snprintf(label, sizeof label, "%s %s %s", run_, r.name, what);
        ck(label, got, exp);
    }

    void edge() { dut_->clk_i = 0; dut_->eval(); dut_->clk_i = 1; dut_->eval(); }

    void reset(const Rate& r, const char* run, bool mac_full) {
        rate_ = &r;
        run_ = run;
        for (auto& p : port_) { *p.tvalid = 0; *p.tlast = 0; }
        dut_->m_tready = 0;
        dut_->rst_n = 0;
        for (int i = 0; i < 3; i++) edge();
        dut_->rst_n = 1;
        edge();
        for (auto& s : src_) s = Source{};
        src_[kC].pace = kPackerCycPerBeat;
        for (auto& l : lens_) l.clear();
        for (auto& d : delivered_) d.clear();
        for (auto& w : worst_) w = 0;
        mac_.clear();
        payload_ = 0;
        if (mac_full) {
            for (size_t k = 0; k < kMacSlots; k++) mac_.push_back({kFullStartBytes, true});
            payload_ = long(kMacSlots) * beats_of(kFullStartBytes);
        }
        sending_ = false;
        released_ = 0;
        open_src_ = -1;
        open_beat_ = 0;
        broken_ = outer_lost_ = inner_lost_ = outer_seen_ = inner_seen_ = 0;
        gc_abort_ = gc_stall_ = m_abort_ = m_stall_ = 0;
        long_started_ = -1;
        ctl_since_ = -1;
        mac_always_ready_ = false;
        ctl_cutoff_ = kIntervals * kIntervalCyc;
        cycle_ = 0;
    }

    void queue(int s, int bytes, long release) {
        const int id = int(lens_[s].size());
        src_[s].q.push_back({id, bytes, release});
        lens_[s].push_back(bytes);
    }

    void present(int i) {
        Source& s = src_[i];
        const Port& p = port_[i];
        //! past the cutoff no new control frame is offered; one already
        //! offered stays valid until it is taken, as AXI4-Stream requires
        const bool admitted = i != kC || s.beat > 0 || s.head_since >= 0 || cycle_ < ctl_cutoff_;
        const bool ready = admitted && !s.q.empty() && s.q.front().release <= cycle_
                           && cycle_ >= s.ready_at;
        if (!ready) { *p.tvalid = 0; *p.tlast = 0; return; }
        const Frame& f = s.q.front();
        const int beats = beats_of(f.bytes);
        const int tail = f.bytes - 8 * (beats - 1);
        *p.tdata = (uint64_t(kTag[i]) << 56) | (uint64_t(f.id & 0xFFFF) << 24) | uint64_t(s.beat);
        *p.tkeep = uint8_t(s.beat == beats - 1 ? (1u << tail) - 1u : 0xFFu);
        *p.tlast = s.beat == beats - 1;
        *p.tvalid = 1;
        if (s.beat == 0 && s.head_since < 0) s.head_since = cycle_;
    }

    static int src_of(uint64_t d) {
        const uint8_t tag = uint8_t(d >> 56);
        for (int i = 0; i < 3; i++) if (tag == kTag[i]) return i;
        return -1;
    }
    static bool first_beat(uint64_t d) { return (d & 0xFFFFFF) == 0; }

    //! the MAC takes a beat while it has payload room, and a first beat only
    //! while it also has a frame slot
    bool mac_ready() const {
        if (mac_always_ready_) return true;
        if (payload_ >= kMacPayloadBeats) return false;
        if (!mac_.empty() && !mac_.back().complete) return true;
        return mac_.size() < kMacSlots;
    }

    void line_step() {
        if (!sending_ && !mac_.empty() && mac_.front().complete) {
            sending_ = true;
            released_ = 0;
            line_left_ = line_units(mac_.front().bytes);
        }
        if (!sending_) return;
        const MacFrame& f = mac_.front();
        line_left_ -= rate_->units_per_cycle;
        const long sent = (line_units(f.bytes) - line_left_) / kOctetUnits;
        const long freed = std::min(long(beats_of(f.bytes)), std::max(0L, (sent - 8) / 8));
        payload_ -= freed - released_;
        released_ = freed;
        if (line_left_ <= 0) {
            payload_ -= beats_of(f.bytes) - released_;
            mac_.pop_front();
            sending_ = false;
        }
    }

    void step() {
        for (int i = 0; i < 3; i++) present(i);
        dut_->m_tready = mac_ready();
        dut_->clk_i = 0; dut_->eval();
        bool acc[3];
        for (int i = 0; i < 3; i++) acc[i] = *port_[i].tvalid && *port_[i].tready;
        const bool a_first = dut_->a_tvalid && src_[kA].beat == 0;
        const bool g_first = dut_->g_tvalid && src_[kG].beat == 0;
        //! the control lane's frame is offered at gptp_ctl_mux by the gasket
        const bool c_first = dut_->cg_tvalid && first_beat(dut_->cg_tdata);
        if (c_first && ctl_since_ < 0) ctl_since_ = cycle_;
        //! gptp_ctl_mux's boundary: its output takes a first beat
        if (dut_->gc_tvalid && dut_->gc_tready && first_beat(dut_->gc_tdata) && g_first && c_first) {
            inner_seen_++;
            if (src_of(dut_->gc_tdata) != kG) inner_lost_++;
        }
        if (dut_->m_tvalid && dut_->m_tready) {
            const uint64_t d = dut_->m_tdata;
            if (first_beat(d) && a_first && dut_->gc_tvalid && first_beat(dut_->gc_tdata)) {
                outer_seen_++;
                if (src_of(d) != kA) outer_lost_++;
            }
            sink(d);
        }
        dut_->clk_i = 1; dut_->eval();
        gc_abort_ += dut_->gc_abort_o;
        gc_stall_ += dut_->gc_stall_o;
        m_abort_ += dut_->m_abort_o;
        m_stall_ += dut_->m_stall_o;
        line_step();
        for (int i = 0; i < 3; i++) {
            if (!acc[i]) continue;
            Source& s = src_[i];
            s.ready_at = cycle_ + s.pace;
            if (++s.beat == beats_of(s.q.front().bytes)) {
                s.beat = 0;
                s.q.pop_front();
                s.head_since = -1;
                s.ready_at = cycle_ + 1;
            }
        }
        cycle_++;
    }

    void sink(uint64_t d) {
        const int s = src_of(d);
        const int id = int((d >> 24) & 0xFFFF);
        const int beat = int(d & 0xFFFFFF);
        payload_++;
        if (open_src_ < 0) {
            if (s < 0 || beat != 0 || id >= int(lens_[s].size())) { broken_++; return; }
            //! the frame's wait: its first beat valid at gptp_ctl_mux (class A:
            //! at adp_tx_mux) to taken here
            const long since = s == kC ? ctl_since_ : src_[s].head_since;
            if (s == kC) ctl_since_ = -1;
            worst_[s] = std::max(worst_[s], cycle_ - since);
            open_src_ = s; open_id_ = id; open_beat_ = 0;
            mac_.push_back({lens_[s][id], false});
            if (s == kC && lens_[s][id] == kLongCtlBytes && long_started_ < 0) long_started_ = cycle_;
        }
        if (s != open_src_ || id != open_id_ || beat != open_beat_) broken_++;
        const bool last = beat == beats_of(lens_[open_src_][open_id_]) - 1;
        if (bool(dut_->m_tlast) != last) broken_++;
        open_beat_++;
        if (dut_->m_tlast) {
            mac_.back().complete = true;
            delivered_[open_src_].push_back(open_id_);
            open_src_ = -1;
        }
    }

    bool in_order(int s) const {
        for (size_t k = 0; k < delivered_[s].size(); k++)
            if (delivered_[s][k] != int(k)) return false;
        return true;
    }

    bool closed() const {
        for (const Source& s : src_) if (s.beat != 0 || s.head_since >= 0) return false;
        return open_src_ < 0;
    }

    long a_frames(const Rate& r) const {
        const double a_cyc = double(kIntervalCyc * kAdmittedPct) / 100.0;
        return long(a_cyc * double(r.units_per_cycle)) / line_units(kClassABytes);
    }

    //! run until the releases are out and every frame is closed, then grade
    void finish(const Rate& r) {
        const long end = ctl_cutoff_ + kDrainCyc;
        while (cycle_ < end && !(cycle_ >= ctl_cutoff_ && src_[kA].q.empty() && src_[kG].q.empty() && closed()))
            step();

        const double e = double(kBacklogOctets * kOctetUnits) / double(r.units_per_cycle);
        const double b_line = line_cyc(kMaxFrameBytes, r);
        const double g = kGptpPerWait * line_cyc(kGptpBytes, r);
        const double h = 2.0 * beats_of(kMaxFrameBytes);
        const long w_gptp = long(std::ceil(bound_cyc(e + b_line + h)));
        const long w_ctl = long(std::ceil(bound_cyc(e + b_line + g + h)));
        printf(" %s %s: %ld class A frames per interval; worst gPTP wait %ld of %ld cycles, "
               "worst control wait %ld of %ld; %ld control frames left; watchdog stall reports: "
               "gptp_ctl_mux %ld, adp_tx_mux %ld\n",
               run_, r.name, a_frames(r), worst_[kG], w_gptp, worst_[kC], w_ctl,
               long(delivered_[kC].size()), gc_stall_, m_stall_);
        ck_label(r, "every frame whole, tlast on its last beat only", broken_, 0);
        ck_label(r, "every frame closed when the run stops", closed(), 1);
        for (int s = 0; s < 3; s++) {
            char what[96];
            snprintf(what, sizeof what, "%s frames in order", kName[s]);
            ck_label(r, what, in_order(s), 1);
        }
        ck_label(r, "contested boundaries seen at adp_tx_mux", outer_seen_ > 0, 1);
        ck_label(r, "class A takes every contested boundary at adp_tx_mux", outer_lost_, 0);
        ck_label(r, "contested boundaries seen at gptp_ctl_mux", inner_seen_ > 0, 1);
        ck_label(r, "gPTP takes every contested boundary at gptp_ctl_mux", inner_lost_, 0);
        ck_label(r, "every class A frame delivered", long(delivered_[kA].size()), long(lens_[kA].size()));
        ck_label(r, "every gPTP frame delivered", long(delivered_[kG].size()), long(lens_[kG].size()));
        ck_label(r, "the control lane keeps leaving under full admitted load",
                 long(delivered_[kC].size()) >= kIntervals / 8, 1);
        ck_label(r, "every gPTP frame starts within its bound", worst_[kG] <= w_gptp, 1);
        ck_label(r, "every control frame starts within its bound", worst_[kC] <= w_ctl, 1);
        ck_label(r, "no watchdog closes a frame on a legal wait", gc_abort_ + m_abort_, 0);
        ck_label(r, "adp_tx_mux's watchdog reports no stall", m_stall_, 0);
        if (r.units_per_cycle >= 40)
            ck_label(r, "gptp_ctl_mux's watchdog reports no stall", gc_stall_, 0);
        else
            ck_label(r, "a wait runs across more than one class A release",
                     std::max(worst_[kG], worst_[kC]) > kIntervalCyc, 1);
    }

    //! T: the MAC full at the start, every source at its ceiling
    void grade_full_start(const Rate& r) {
        reset(r, "T", true);
        for (long n = 0; n < kIntervals; n++) {
            for (long k = 0; k < a_frames(r); k++) queue(kA, kClassABytes, n * kIntervalCyc);
            if (n % 2 == 1) queue(kG, kGptpBytes, n * kIntervalCyc + (n * 1597) % kIntervalCyc);
        }
        const int mix[4] = {kMaxFrameBytes, kMidCtlBytes, kMaxFrameBytes, kSmallCtlBytes};
        for (int k = 0; k < kCtlFrames; k++) queue(kC, mix[k % 4], 0);
        finish(r);
    }

    //! R: the MAC never refuses; class A behind backlogged maximum control frames
    void grade_ready_mac(const Rate& r) {
        reset(r, "R", false);
        mac_always_ready_ = true;
        for (long n = 0; n < kIntervals; n++)
            queue(kA, kClassABytes, n * kIntervalCyc + (n * 1597) % kIntervalCyc);
        for (int k = 0; k < kCtlFrames; k++) queue(kC, kLongCtlBytes, 0);
        const long end = kIntervals * kIntervalCyc + kDrainCyc;
        while (cycle_ < end && !(src_[kA].q.empty() && closed())) step();
        //! the control frame in flight when class A arrives: its beats, one a
        //! cycle, and the grant's cycle
        const long most = beats_of(kLongCtlBytes) + 1;
        printf(" R %s: worst class A wait %ld of %ld cycles behind %ld control frames\n",
               r.name, worst_[kA], most, long(delivered_[kC].size()));
        ck_label(r, "every frame whole, tlast on its last beat only", broken_, 0);
        ck_label(r, "every class A frame delivered", long(delivered_[kA].size()), long(lens_[kA].size()));
        ck_label(r, "class A waits behind control frames", worst_[kA] > 0, 1);
        ck_label(r, "class A waits at most one lower frame's beats, one a cycle", worst_[kA] <= most, 1);
        ck_label(r, "no watchdog closes a frame on a legal wait", gc_abort_ + m_abort_, 0);
    }

    //! W: control fills an empty MAC, then gPTP and class A arrive behind it
    void grade_warm_up(const Rate& r) {
        reset(r, "W", false);
        for (int k = 0; k < kCtlFrames; k++) queue(kC, k < kWarmFrames ? kMidCtlBytes : kLongCtlBytes, 0);
        ctl_cutoff_ = kDrainCyc;
        while (long_started_ < 0 && cycle_ < kDrainCyc) step();
        const long t0 = long_started_ + 1;
        queue(kG, kGptpBytes, t0);
        for (long n = 0; n < kIntervals; n++)
            for (long k = 0; k < a_frames(r); k++) queue(kA, kClassABytes, t0 + n * kIntervalCyc);
        ctl_cutoff_ = t0 + kIntervals * kIntervalCyc;
        finish(r);
        //! the counterexample to an allowance of one frame slot (F + B)
        const double f_b = 2.0 * line_cyc(kMaxFrameBytes, r);
        if (r.units_per_cycle < 40)
            ck_label(r, "the gPTP wait is past F + B, one frame slot's allowance",
                     worst_[kG] > long(std::ceil(bound_cyc(f_b))), 1);
    }

    const milan::tb::Model<Vadp_tx_trunk> model_;
    Vadp_tx_trunk* const dut_ = model_.get();
    Port port_[3] = {
        {&dut_->a_tdata, &dut_->a_tkeep, &dut_->a_tvalid, &dut_->a_tlast, &dut_->a_tready},
        {&dut_->g_tdata, &dut_->g_tkeep, &dut_->g_tvalid, &dut_->g_tlast, &dut_->g_tready},
        {&dut_->c_tdata, &dut_->c_tkeep, &dut_->c_tvalid, &dut_->c_tlast, &dut_->c_tready},
    };
    const Rate* rate_ = nullptr;
    const char* run_ = "T";
    Source src_[3];
    std::vector<int> lens_[3];
    std::vector<int> delivered_[3];
    long worst_[3] = {0, 0, 0};
    std::deque<MacFrame> mac_;
    long payload_ = 0;      //! beats the MAC holds, charged on taking, freed on sending
    long released_ = 0;     //! the frame on the line's beats already freed
    long line_left_ = 0;
    bool sending_ = false;
    int open_src_ = -1;
    int open_id_ = 0;
    int open_beat_ = 0;
    long broken_ = 0;
    long outer_lost_ = 0;   //! contested adp_tx_mux boundaries class A lost
    long inner_lost_ = 0;   //! contested gptp_ctl_mux boundaries gPTP lost
    long outer_seen_ = 0;
    long inner_seen_ = 0;
    long gc_abort_ = 0;
    long gc_stall_ = 0;
    long m_abort_ = 0;
    long m_stall_ = 0;
    long long_started_ = -1;    //! W: the cycle the first long control frame started into the MAC
    long ctl_since_ = -1;       //! the cycle the gasket first offered the next control frame
    bool mac_always_ready_ = false;  //! R: the MAC takes every beat
    long ctl_cutoff_ = 0;       //! no control frame is offered from here on
    long cycle_ = 0;
    long checks_ = 0;
    long fails_ = 0;
};

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    TrunkBoundHarness harness;
    return harness.run();
}
