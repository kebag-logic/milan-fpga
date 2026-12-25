/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 *
 * A gPTP frame torn by the shadow's departure fence as the link guard's reset
 * starts (#1137), on torn_wrap.sv: gptp_ctl_mux, the MAC's lower-frame gate and
 * adp_tx_mux wired as milan_datapath wires them. The fence consumes the torn
 * frame's suffix itself, so no merge ever sees its last beat. Built twice, for
 * the fixed-rate crossing (SWITCH_P = 0) and the gmii_mii boundary
 * (SWITCH_P = 1), at the product's windows (2^18, 2^19).
 *
 * The MAC model. Its input crossing resets with the guard's reset and releases
 * two clocks after it (the crossing reset, xing_rst_i, on edges +0 and +1). On
 * the fixed-rate build the crossing takes every beat, in reset too, and
 * destroys what it takes there; a frame whose head it destroyed and whose last
 * beat it keeps reaches the line headless. On gmii_mii the boundary
 * (milan_soc.py, _mac_tx_boundary) refuses every beat while the crossing is in
 * reset, and discards the suffix of a frame the reset cut. Whatever the sys
 * side holds at a reset is destroyed; the eth side keeps its frames through a
 * reset of the sys side alone and loses them in its own (eth_rst_i). Each
 * frame on the line ends after its line time, and the MAC flips the gate's
 * end toggle.
 *
 *   E1 a completed episode (41.9 ms at 50 MHz): gptp_ctl_mux closes the torn
 *      frame inside the reset, nothing of it leaves, no all-zero frame leaves,
 *      and control offered inside the reset leaves within 16 clocks of the
 *      release; class A offered 5 clocks after the release leaves within 8
 *      of its offer
 *   E2 the same with gPTP's next frame offered 3 clocks after the release: it
 *      leaves whole (gptp_ctl_mux drains nothing after its abort)
 *   E3 (fixed-rate) the release placed so that the close beat reaches the
 *      crossing on edge d = -1 to +3 of it: destroyed and uncounted up to +1;
 *      from +2 sent as one all-zero frame and counted, and the gate opens at
 *      that frame's end
 *   E4 a reset that ends 1,000 clocks after the tear (LINK_CTRL[1] with the
 *      guard off): adp_tx_mux stays locked, class A's first beat comes by the
 *      tear + 2^18 + 2, after exactly one all-zero frame on the fixed-rate
 *      build and none on gmii_mii
 *   E5 (gmii_mii) a sys-only reset with a control frame in the MAC's eth side
 *      and a class A frame mid-boundary: the boundary discards its suffix,
 *      and the gate holds the next control frame past the first one's end,
 *      until a full episode; it leaves within 16 clocks of that release
 *   S  gptp_ctl_mux's DRAIN_ABORT_P in milan_datapath.sv (or the copy
 *      +datapath= names) is this build's GC_DRAIN_P, so E2 grades the product
 * In every case neither merge reports a stall, and adp_tx_mux reports no
 * abort: gptp_ctl_mux closes the frame first.
 *
 * Exit 0 = pass, non-zero = fail.
 */

#include "Vadp_tx_torn.h"
#include "verilated.h"
#include "../../common/verilator_harness.hpp"
#include <cstdint>
#include <cstdio>
#include <deque>
#include <fstream>
#include <memory>
#include <regex>
#include <sstream>
#include <string>
#include <vector>

namespace {

constexpr long kGcWindow = 1L << 18;     //! gptp_ctl_mux's watchdog window (the wrapper's GC_TO_P)
constexpr long kTear = 1000;             //! the guard's reset rises; the fence tears the gPTP frame
constexpr long kEpisode = 2097152 + 64;  //! a completed episode's reset: SETTLE and a short HOLD
constexpr long kLineCyc = 24;            //! a frame's line time on top of a clock a beat

//! a frame offered by one source: its beats (each one's tag in [15:8]) and its first clock
struct Offer {
    std::vector<std::uint64_t> beats;
    long at;
};

std::vector<std::uint64_t> frame(std::uint8_t tag, int beats) {
    std::vector<std::uint64_t> f;
    for (int k = 0; k < beats; ++k) f.push_back(static_cast<std::uint64_t>(tag) << 8 | static_cast<std::uint64_t>(k));
    return f;
}

//! a source: frames offered in order, each from its clock
struct Source {
    std::deque<Offer> q;
    std::size_t pos = 0;
    long tear_at = -1;   //! the clock the fence tears the head frame: the rest of it is never offered
    bool valid(long cyc) const { return !q.empty() && cyc >= q.front().at; }
    std::uint64_t data() const { return q.front().beats[pos]; }
    bool last() const { return pos + 1 == q.front().beats.size(); }
    void taken() {
        if (++pos == q.front().beats.size()) { q.pop_front(); pos = 0; }
    }
    void tear(long cyc) {
        if (tear_at >= 0 && cyc == tear_at && !q.empty() && pos > 0) { q.pop_front(); pos = 0; }
    }
};

//! milan_datapath.sv, or the copy +datapath= names (mutants.py's planted one)
std::string datapath_text() {
    const std::string arg = Verilated::commandArgsPlusMatch("datapath=");
    const std::string key = "+datapath=";
    std::ifstream in(arg.rfind(key, 0) == 0 ? arg.substr(key.size()) : "../../../hdl/milan/milan_datapath.sv");
    std::stringstream ss;
    ss << in.rdbuf();
    return ss.str();
}

struct LineFrame {
    long at;                              //! the clock its last beat reached the MAC
    std::vector<std::uint64_t> beats;
    bool headless;
};

struct Case {
    const char* name;
    long rel;              //! the reset's release, the first clock it is low
    bool eth = true;       //! the reset holds the eth side too (half of it)
    bool control = true;   //! a control frame offered inside the reset
    long succ = -1;        //! gPTP's next frame, offered this many clocks after the release
    long a_after = -1;     //! class A, offered this many clocks after the release
};

struct Outcome {
    std::vector<LineFrame> line;
    long gc_abort = -1;
    long gc_stalls = 0;
    long m_aborts = 0;
    long m_stalls = 0;
    long c_first = -1;
    long a_first = -1;   //! the first beat each class put on the line
    long zero_at = -1;                 //! the clock the close beat reached the MAC port
    long zero_end = -1;                //! and the end of the all-zero frame it made, if one left
    long open_after = -1;              //! the first clock from the release the gate was open
    long open_past_zero = -1;          //! the first clock after the close beat's the gate was open
    int zeros = 0;
    bool succ_whole = false;
    int succ_beats = 0;
};

class TornHarness {
 public:
    int run() {
        printf("== a gPTP frame torn as the guard's reset starts (%s, gptp_ctl_mux window 2^18) ==\n",
               kSwitch ? "gmii_mii boundary" : "fixed-rate crossing");
        product_drain();
        completed_episode();
        close_beat_edges();
        short_reset();
        if (kSwitch) sys_only_reset();
        printf("--------------------------------------------------------------\n");
        printf("checks: %ld   failures: %ld\n", checks_, fails_);
        printf("RESULT: %s\n", fails_ ? "FAIL" : "PASS");
        return fails_ ? 1 : 0;
    }

 private:
#ifdef TORN_SWITCH
    static constexpr bool kSwitch = true;
#else
    static constexpr bool kSwitch = false;
#endif

    //! S: the wrapper's gptp_ctl_mux drains after an abort exactly where the product's does
    void product_drain() {
        const milan::tb::Model<Vadp_tx_torn> model;
        model.get()->eval();
        const std::string dp = datapath_text();
        std::smatch m;
        const bool found = std::regex_search(
            dp, m, std::regex(R"(\.DRAIN_ABORT_P\(([^)\n]*)\)[^\n]*\)\s+gptp_ctl_mux\s*\()"));
        const std::string text = found ? m[1].str() : "absent";
        const long product = text == "1'b0" ? 0 : text == "GPTP_MII_SWITCH_P" ? (kSwitch ? 1 : 0) : -1;
        ck("S gptp_ctl_mux drains after an abort as milan_datapath's does", model.get()->gc_drain_o, product);
    }

    //! one run from reset: a 12-beat gPTP frame offered 2 clocks before the tear, torn after 2 beats
    Outcome simulate(const Case& c) {
        const milan::tb::Model<Vadp_tx_torn> model;
        Vadp_tx_torn* d = model.get();
        Source g, ctl, a;
        g.q.push_back({frame(0x11, 12), kTear - 2});
        g.tear_at = kTear;
        if (c.succ >= 0) g.q.push_back({frame(0x33, 12), c.rel + c.succ});
        if (c.control) ctl.q.push_back({frame(0x22, 8), kTear + 100});
        if (c.a_after >= 0) a.q.push_back({frame(0x44, 8), c.rel + c.a_after});
        Outcome o;
        bool q0 = false;
        bool q1 = false;
        bool partial = false;
        bool discard = false;
        bool tgl = false;
        bool lost = false;
        bool mid = false;
        std::vector<std::uint64_t> kept;
        std::deque<long> ends;
        long line_free = 0;
        d->rst_n = 0;
        for (int k = 0; k < 4; ++k) { d->clk_i = 0; d->eval(); d->clk_i = 1; d->eval(); }
        d->rst_n = 1;
        const long end = std::max(c.rel, kTear + kGcWindow) + 4000;
        const long eth_to = kTear + (c.rel - kTear) / 2;
        for (long cyc = 0; cyc < end; ++cyc) {
            const bool reinit = cyc >= kTear && cyc < c.rel;
            const bool eth = c.eth && cyc >= kTear && cyc < eth_to;
            const bool xrst = reinit || q1;
            g.tear(cyc);
            d->g_tvalid = g.valid(cyc); d->g_tdata = d->g_tvalid ? g.data() : 0; d->g_tlast = d->g_tvalid && g.last();
            d->c_tvalid = ctl.valid(cyc); d->c_tdata = d->c_tvalid ? ctl.data() : 0;
            d->c_tlast = d->c_tvalid && ctl.last();
            d->a_tvalid = a.valid(cyc); d->a_tdata = d->a_tvalid ? a.data() : 0; d->a_tlast = d->a_tvalid && a.last();
            d->reinit_i = reinit; d->eth_rst_i = eth; d->xing_rst_i = xrst;
            d->discard_i = discard;
            d->m_tready = kSwitch ? !xrst : 1;
            d->mac_txend_tgl_i = tgl;
            d->clk_i = 0; d->eval();
            const bool gt = d->g_tvalid && d->g_tready;
            const bool ct = d->c_tvalid && d->c_tready;
            const bool at = d->a_tvalid && d->a_tready;
            const bool mb = d->m_tvalid && d->m_tready;
            const std::uint64_t md = d->m_tdata;
            const bool ml = d->m_tlast;
            const bool open = d->gate_open_o;
            d->clk_i = 1; d->eval();
            if (gt) g.taken();
            if (ct) ctl.taken();
            if (at) a.taken();
            if (d->gc_abort_o && o.gc_abort < 0) o.gc_abort = cyc;
            o.gc_stalls += d->gc_stall_o; o.m_aborts += d->m_abort_o; o.m_stalls += d->m_stall_o;
            if (cyc >= c.rel && open && o.open_after < 0) o.open_after = cyc - c.rel;
            if (o.zero_at >= 0 && cyc > o.zero_at && open && o.open_past_zero < 0) o.open_past_zero = cyc;
            if (mb && md == 0 && ml && o.zero_at < 0) o.zero_at = cyc;
            // the MAC: what its sys side holds at a reset is destroyed
            bool to_mac = mb;
            if (kSwitch) {
                to_mac = mb && !discard;
                if (xrst && partial) discard = true;
                if (mb) { partial = !ml; if (ml) discard = false; }
            }
            if (mb && !to_mac && ml) {
                // the boundary discarded the cut frame's suffix, through its last beat: nothing of it is left
                kept.clear();
                lost = mid = false;
            } else if (xrst) {
                if (!kept.empty() || mid) lost = true;
                kept.clear();
                if (mb) { mid = !ml; lost = !ml || lost; if (ml) lost = false; }
            } else if (to_mac) {
                kept.push_back(md);
                mid = !ml;
                if (ml) {
                    o.line.push_back({cyc, kept, lost});
                    const LineFrame& f = o.line.back();
                    bool zero = true;
                    for (auto b : f.beats) zero = zero && b == 0;
                    line_free = std::max(line_free, cyc) + static_cast<long>(f.beats.size()) + kLineCyc;
                    ends.push_back(line_free);
                    if (zero) { ++o.zeros; o.zero_end = line_free; }
                    for (auto b : f.beats) {
                        if ((b >> 8) == 0x22 && o.c_first < 0) o.c_first = cyc - static_cast<long>(f.beats.size()) + 1;
                        if ((b >> 8) == 0x44 && o.a_first < 0) o.a_first = cyc - static_cast<long>(f.beats.size()) + 1;
                        o.succ_beats += (b >> 8) == 0x33;
                    }
                    bool whole = f.beats.size() == 12 && !f.headless;
                    for (std::size_t k = 0; whole && k < 12; ++k) whole = f.beats[k] == (0x3300u | k);
                    o.succ_whole = o.succ_whole || whole;
                    kept.clear();
                    lost = false;
                }
            }
            if (eth) { ends.clear(); line_free = cyc; }
            if (!ends.empty() && cyc >= ends.front()) { ends.pop_front(); tgl = !tgl; }
            q1 = reinit || q0;
            q0 = reinit;
        }
        return o;
    }

    void ck(const std::string& what, long got, long exp) {
        ++checks_;
        if (got != exp) { ++fails_; printf("  [FAIL] %-70s got=%ld exp=%ld\n", what.c_str(), got, exp); }
        else            printf("  [ ok ] %-70s = %ld\n", what.c_str(), got);
    }
    void that(const std::string& what, bool ok) { ck(what, ok ? 1 : 0, 1); }
    void quiet(const std::string& tag, const Outcome& o) {
        ck(tag + " no merge reports a stall", o.gc_stalls + o.m_stalls, 0);
        ck(tag + " adp_tx_mux reports no abort: gptp_ctl_mux closes the frame", o.m_aborts, 0);
        int torn = 0;
        for (const auto& f : o.line) for (auto b : f.beats) torn += (b >> 8) == 0x11;
        ck(tag + " nothing of the torn frame leaves", torn, 0);
    }
    void report(const std::string& tag, const Case& c, const Outcome& o) {
        printf("%s release %ld: gptp_ctl_mux abort %+ld of the tear, close beat at %+ld of the release; %d all-zero "
               "frames; control first beat %+ld, class A %+ld of the release; gate open from %+ld\n", tag.c_str(),
               c.rel, o.gc_abort - kTear, o.zero_at < 0 ? -1 : o.zero_at - c.rel, o.zeros,
               o.c_first < 0 ? -1 : o.c_first - c.rel, o.a_first < 0 ? -1 : o.a_first - c.rel, o.open_after);
    }

    void completed_episode() {
        const Case e1{"E1", kTear + kEpisode, true, true, -1, 5};
        const Outcome o = simulate(e1);
        report("E1", e1, o);
        that("E1 gptp_ctl_mux closes the torn frame inside the reset", o.gc_abort > kTear && o.gc_abort < e1.rel);
        ck("E1 no all-zero frame leaves", o.zeros, 0);
        that("E1 control offered inside the reset leaves within 16 clocks of the release",
             o.c_first >= e1.rel && o.c_first - e1.rel <= 16);
        that("E1 class A offered 5 clocks after the release leaves within 8 of its offer",
             o.a_first >= e1.rel + 5 && o.a_first - (e1.rel + 5) <= 8);
        quiet("E1", o);
        const Case e2{"E2", kTear + kEpisode, true, true, 3, 5};
        const Outcome o2 = simulate(e2);
        report("E2", e2, o2);
        that("E2 gPTP's next frame, offered 3 clocks after the release, leaves whole", o2.succ_whole);
        ck("E2 and only once", o2.succ_beats, 12);
        that("E2 class A at +5 within 24 of its offer, behind gPTP's 12 beats",
             o2.a_first >= e2.rel + 5 && o2.a_first - (e2.rel + 5) <= 24);
        quiet("E2", o2);
    }

    void close_beat_edges() {
        if (kSwitch) return;
        // the close beat's clock at the MAC port, from a probe run with the reset still held
        const Outcome probe = simulate({"probe", kTear + kEpisode, true, false});
        const long z = probe.zero_at;
        that("E3 the probe finds the close beat at the MAC port", z > kTear);
        for (int dge = -1; dge <= 3 && z > kTear; ++dge) {
            const Case c{"E3", z - dge, true, true};
            const Outcome o = simulate(c);
            const std::string tag = std::string("E3 close beat at ") + (dge < 0 ? "" : "+") + std::to_string(dge);
            report(tag, c, o);
            ck(tag + ": it lands on that edge", o.zero_at - c.rel, dge);
            if (dge <= 1) {
                ck(tag + ": destroyed, no all-zero frame leaves", o.zeros, 0);
                ck(tag + ": uncounted, the gate opens on +3", o.open_after, 3);
            } else {
                ck(tag + ": sent as one all-zero frame", o.zeros, 1);
                that(tag + ": counted, the gate opens at that frame's end",
                     o.open_past_zero > o.zero_end && o.open_past_zero - o.zero_end <= 6);
                that(tag + ": control follows it", o.c_first > o.zero_end);
            }
            quiet(tag, o);
        }
    }

    void short_reset() {
        const Case c{"E4", kTear + 1000, false, true, -1, 5};
        const Outcome o = simulate(c);
        report("E4", c, o);
        ck("E4 all-zero frames on the line", o.zeros, kSwitch ? 0 : 1);
        that("E4 class A's first beat by the tear + 2^18 + 2", o.a_first > 0 && o.a_first <= kTear + kGcWindow + 2);
        quiet("E4", o);
    }

    //! E5, gmii_mii: a sys-only reset with a control frame in the eth side and class A mid-boundary
    void sys_only_reset() {
        const milan::tb::Model<Vadp_tx_torn> model;
        Vadp_tx_torn* d = model.get();
        Source ctl, a;
        ctl.q.push_back({frame(0x22, 8), 10});
        ctl.q.push_back({frame(0x23, 8), 40});
        a.q.push_back({frame(0x44, 8), 30});
        constexpr long kSlowEnd = 3000;   //! the first control frame's end: the eth side is slow
        //! the sys-only reset: class A is mid-boundary at its start
        constexpr long kFrom = 33;
        constexpr long kTo = 60;
        //! and the full episode after it, its eth side released half-way
        constexpr long kFullFrom = 4500;
        constexpr long kFullTo = 4700;
        bool q0 = false;
        bool q1 = false;
        bool partial = false;
        bool discard = false;
        bool tgl = false;
        bool ended = false;
        bool discarded = false;
        long second_at = -1;
        d->rst_n = 0;
        for (int k = 0; k < 4; ++k) { d->clk_i = 0; d->eval(); d->clk_i = 1; d->eval(); }
        d->rst_n = 1;
        for (long cyc = 0; cyc < 6000; ++cyc) {
            const bool full = cyc >= kFullFrom && cyc < kFullTo;
            const bool reinit = (cyc >= kFrom && cyc < kTo) || full;
            const bool xrst = reinit || q1;
            d->g_tvalid = 0; d->g_tdata = 0; d->g_tlast = 0;
            d->c_tvalid = ctl.valid(cyc); d->c_tdata = d->c_tvalid ? ctl.data() : 0;
            d->c_tlast = d->c_tvalid && ctl.last();
            d->a_tvalid = a.valid(cyc); d->a_tdata = d->a_tvalid ? a.data() : 0; d->a_tlast = d->a_tvalid && a.last();
            d->reinit_i = reinit; d->eth_rst_i = full && cyc < (kFullFrom + kFullTo) / 2;
            d->xing_rst_i = xrst; d->discard_i = discard;
            d->m_tready = !xrst;
            if (cyc == kSlowEnd) { tgl = !tgl; ended = true; }
            d->mac_txend_tgl_i = tgl;
            d->clk_i = 0; d->eval();
            const bool ct = d->c_tvalid && d->c_tready;
            const bool at = d->a_tvalid && d->a_tready;
            const bool mb = d->m_tvalid && d->m_tready;
            const std::uint64_t md = d->m_tdata;
            const bool ml = d->m_tlast;
            d->clk_i = 1; d->eval();
            if (ct) ctl.taken();
            if (at) a.taken();
            if (mb && (md >> 8) == 0x23 && second_at < 0) second_at = cyc;
            if (mb && discard && (md >> 8) == 0x44) discarded = true;
            if (xrst && partial) discard = true;
            if (mb) { partial = !ml; if (ml) discard = false; }
            q1 = reinit || q0;
            q0 = reinit;
        }
        printf("E5 sys-only reset %ld..%ld: the class A suffix discarded %d; the second control frame at the MAC "
               "port %ld, the first one's end %ld, the full episode %ld..%ld\n", kFrom, kTo, discarded, second_at,
               kSlowEnd, kFullFrom, kFullTo);
        that("E5 the boundary discards the class A suffix", discarded);
        that("E5 the first control frame's end comes", ended);
        that("E5 the gate holds the second control frame past the first one's end",
             second_at < 0 || second_at >= kFullFrom);
        that("E5 and it leaves within 16 clocks of a full episode's release",
             second_at >= kFullTo && second_at - kFullTo <= 16);
    }

    long checks_ = 0;
    long fails_ = 0;
};

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    TornHarness h;
    return h.run();
}
