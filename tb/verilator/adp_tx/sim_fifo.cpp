/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 *
 * KL_ctl_tx_fifo, the control lane's frame FIFO (#1115), as milan_datapath
 * builds it: 64-bit beats, 256 of them. Every frame offered is tracked
 * through to the output: each beat's data, keep and last must be the beat
 * offered, frames leave in order, and a run ends only with the FIFO empty.
 *
 *   F1  mixed traffic: frames of 1 to 1,514 octets and closing beats, the
 *       input at a packer's pace or one beat a clock, the output refusing at
 *       random; no frame's first beat leaves before its last beat is in
 *   F2  full on a held last beat: a 190-beat frame and 68 beats of a 69-beat
 *       one fill the 256 beats of RAM and the two output registers, so the
 *       last beat waits for room and is neither lost nor repeated
 *   F3  minimum frames across the wrap: 600 one-beat frames, every keep; a
 *       held output takes 258 of them, then waits
 *   F4  reset with two frames queued and one partial: nothing leaves, the
 *       depth reads zero, and the next frame leaves alone and whole
 *   F5  ctl_tx_mux's closing beat (zero data, full keep, last) after five
 *       beats of an abandoned frame, then an intact frame: both as offered
 *   F6  the drops: a 257-beat frame is dropped whole with one overflow pulse,
 *       none of its beats refused, and the next frames leave whole: 191 beats
 *       (a maximum frame and a closing beat), 256 beats and one of 64 octets
 *   F7  the depth holds the mailbox contract's largest frame: the module's
 *       FRAME_OCTETS_MAX_P is no less than MBX_FRAME_BYTES_MAX_C
 *
 * In every scenario the output keeps two rules on every clock. Inside a frame,
 * from its first transfer to its last, the output is valid: the frame moves
 * one beat on every clock the output takes one, which #1121's T_egress counts
 * on. A refused beat is held, its valid, data, keep and last unchanged until it
 * is taken (AXI4-Stream's rule).
 *
 * Exit 0 = pass, non-zero = fail.
 */

#include "VKL_ctl_tx_fifo.h"
#include "verilated.h"
#include "../../common/verilator_harness.hpp"
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <random>
#include <regex>
#include <sstream>
#include <string>
#include <vector>

namespace {

constexpr int kBeats = 256;             //! the depth milan_datapath builds
constexpr int kMaxCtlBytes = 1514;      //! the longest control frame, without FCS
//! beats held past the RAM: the RAM's output pipeline register and the
//! output register (axis_fifo, RAM_PIPELINE 1). They hold beats of committed
//! frames only, so the depth reads the RAM alone
constexpr int kPipeBeats = 2;
constexpr long kStuckCycles = 20000;    //! a scenario that has not finished by now has hung

struct Beat { uint64_t data; uint8_t keep; bool last; };
using Frame = std::vector<Beat>;

int beats_of(int bytes) { return (bytes + 7) / 8; }

//! a frame of `bytes` octets, its beats numbered and tagged with the frame
Frame make_frame(int id, int bytes) {
    Frame f;
    const int n = beats_of(bytes);
    for (int b = 0; b < n; b++) {
        const int tail = bytes - 8 * b;
        const uint8_t keep = uint8_t(tail >= 8 ? 0xFFu : (1u << tail) - 1u);
        f.push_back({(uint64_t(0xC7) << 56) | (uint64_t(id & 0xFFFFFF) << 24) | uint64_t(b), keep, b == n - 1});
    }
    return f;
}

//! the closing beat ctl_tx_mux injects after five beats of an abandoned frame
Frame closed_frame(int id) {
    Frame f = make_frame(id, 64);
    f.resize(5);
    f.push_back({0, 0xFF, true});
    return f;
}

std::string read_text(const char* path) {
    std::ifstream in(path);
    std::stringstream ss;
    ss << in.rdbuf();
    return ss.str();
}

class FifoHarness {
 public:
    int run() {
        grade_mixed();
        grade_full_on_last();
        grade_wrap();
        grade_reset();
        grade_closing_beat();
        grade_drops();
        grade_contract();
        return chk_.report();
    }

 private:
    //! one offered frame, and the cycle its last beat went in
    struct Sent { Frame f; long last_in = -1; };

    void edge() { dut_->clk_i = 0; dut_->eval(); dut_->clk_i = 1; dut_->eval(); }

    void reset() {
        dut_->s_tvalid = 0;
        dut_->m_tready = 0;
        dut_->rst_n = 0;
        for (int i = 0; i < 3; i++) edge();
        dut_->rst_n = 1;
        edge();
        in_.clear();
        in_beat_ = beat_in_ = 0;
        out_beat_ = beat_out_ = 0;
        pace_left_ = 0;
        broken_ = early_ = overflows_ = refused_ = refused_long_ = 0;
        gaps_ = unheld_ = 0;
        open_ = false;
        held_ = Held{};
        delivered_ = 0;
        cycle_ = 0;
    }

    void offer(const Frame& f) { in_.push_back({f}); }

    //! one clock: offer the next beat (when `pace` cycles have passed since the
    //! last one), take one when `ready`, and check every beat taken
    void step(int pace, bool ready) {
        const bool offering = in_beat_ < frames_in() && pace_left_ == 0;
        if (offering) {
            const Beat& b = in_[in_beat_].f[beat_in_];
            dut_->s_tdata = b.data;
            dut_->s_tkeep = b.keep;
            dut_->s_tlast = b.last;
        }
        dut_->s_tvalid = offering;
        dut_->m_tready = ready;
        dut_->clk_i = 0;
        dut_->eval();
        const bool took_in = offering && dut_->s_tready;
        if (offering && !dut_->s_tready) {
            refused_++;
            if (in_[in_beat_].f.size() > size_t(kBeats)) refused_long_++;
        }
        watch();
        if (dut_->m_tvalid && dut_->m_tready) sink();
        dut_->clk_i = 1;
        dut_->eval();
        overflows_ += dut_->overflow_o;
        if (pace_left_ > 0) pace_left_--;
        if (took_in) {
            pace_left_ = pace - 1;
            if (++beat_in_ == in_[in_beat_].f.size()) {
                in_[in_beat_].last_in = cycle_;
                beat_in_ = 0;
                in_beat_++;
            }
        }
        cycle_++;
    }

    size_t frames_in() const { return in_.size(); }

    //! the output's two rules on this clock: valid inside an open frame, and a
    //! beat refused on the clock before held as it was
    void watch() {
        if (open_ && !dut_->m_tvalid) gaps_++;
        if (held_.last >= 0 && !(dut_->m_tvalid && dut_->m_tdata == held_.data && dut_->m_tkeep == held_.keep &&
                                 int(dut_->m_tlast) == held_.last))
            unheld_++;
        held_ = Held{};
        if (dut_->m_tvalid && !dut_->m_tready)
            held_ = {dut_->m_tdata, uint8_t(dut_->m_tkeep), int(dut_->m_tlast)};
        if (dut_->m_tvalid && dut_->m_tready) open_ = !dut_->m_tlast;
    }

    void sink() {
        //! skip the frames the FIFO drops
        while (out_beat_ < in_.size() && dropped(out_beat_)) out_beat_++;
        if (out_beat_ >= in_.size()) { broken_++; return; }
        const Sent& s = in_[out_beat_];
        if (beat_out_ == 0 && (s.last_in < 0 || s.last_in >= cycle_)) early_++;
        const Beat& b = s.f[beat_out_];
        if (dut_->m_tdata != b.data || dut_->m_tkeep != b.keep || bool(dut_->m_tlast) != b.last) {
            if (broken_ < 4)
                printf("  frame %zu beat %zu: got %016llx/%02x/%d exp %016llx/%02x/%d\n", out_beat_, beat_out_,
                       static_cast<unsigned long long>(dut_->m_tdata), dut_->m_tkeep, dut_->m_tlast,
                       static_cast<unsigned long long>(b.data), b.keep, b.last);
            broken_++;
        }
        if (++beat_out_ == s.f.size()) {
            beat_out_ = 0;
            out_beat_++;
            delivered_++;
        }
    }

    bool dropped(size_t k) const { return in_[k].f.size() > size_t(kBeats); }

    //! run until every frame is in and out, then idle a while: the FIFO must
    //! offer nothing more and read empty
    void drain(int pace, double p_ready, const char* tag) {
        std::bernoulli_distribution ready(p_ready);
        const long stop = cycle_ + kStuckCycles * long(in_.size() + 1);
        while ((in_beat_ < frames_in() || out_beat_ < frames_in()) && cycle_ < stop) {
            step(pace, ready(rng_));
            while (out_beat_ < in_.size() && in_beat_ > out_beat_ && dropped(out_beat_)) out_beat_++;
        }
        for (int i = 0; i < 600; i++) step(pace, true);
        char what[160];
        snprintf(what, sizeof what, "%s every beat as offered: data, keep and last", tag);
        chk_.dec(what, broken_, 0);
        snprintf(what, sizeof what, "%s every frame offered leaves, in order, none more", tag);
        chk_.dec(what, delivered_, expected_delivered());
        snprintf(what, sizeof what, "%s no frame's first beat leaves before its last is in", tag);
        chk_.dec(what, early_, 0);
        snprintf(what, sizeof what, "%s the path is empty at the end: nothing offered, depth 0", tag);
        chk_.that(what, !dut_->m_tvalid && dut_->depth_o == 0);
        snprintf(what, sizeof what, "%s inside a frame the output is valid on every clock, its first transfer to its last",
                 tag);
        chk_.dec(what, gaps_, 0);
        snprintf(what, sizeof what, "%s a refused beat is held: valid, data, keep and last unchanged until it is taken",
                 tag);
        chk_.dec(what, unheld_, 0);
    }

    uint64_t expected_delivered() const {
        uint64_t n = 0;
        for (size_t k = 0; k < in_.size(); k++) n += !dropped(k);
        return n;
    }

    void grade_mixed() {
        reset();
        std::uniform_int_distribution<int> len(1, kMaxCtlBytes);
        const int edges[] = {1, 7, 8, 9, 15, 16, 17, 60, 64, 576, 1513, kMaxCtlBytes};
        int id = 0;
        for (int k = 0; k < 160; k++) {
            if (k % 13 == 5) offer(closed_frame(id++));
            else offer(make_frame(id++, k % 3 == 0 ? edges[(k / 3) % 12] : len(rng_)));
        }
        //! first at a packer's pace (nine clocks a beat) against a refusing
        //! output, then one beat a clock against it
        const size_t half = in_.size() / 2;
        std::bernoulli_distribution ready(0.6);
        while (in_beat_ < half) step(9, ready(rng_));
        drain(1, 0.4, "F1");
        chk_.dec("F1 nothing dropped, no overflow", overflows_, 0);
    }

    void grade_full_on_last() {
        reset();
        offer(make_frame(0, kMaxCtlBytes));     // 190 beats
        //! 69 beats: with the first frame's two leading beats in the output
        //! registers, its last beat finds the RAM's 256 beats held
        constexpr size_t kSecond = kBeats + kPipeBeats - 190 + 1;
        offer(make_frame(1, int(kSecond) * 8));
        long waited = 0;
        for (long c = 0; c < 2000; c++) {
            step(1, false);
            if (in_beat_ == 1 && beat_in_ == kSecond - 1 && !dut_->s_tready) waited++;
        }
        chk_.dec("F2 the output held: the RAM's 256 beats in", dut_->depth_o, kBeats);
        chk_.that("F2 the second frame's last beat waits for room",
                  waited > 1000 && in_beat_ == 1 && beat_in_ == kSecond - 1);
        drain(1, 1.0, "F2");
    }

    void grade_wrap() {
        reset();
        for (int k = 0; k < 600; k++) offer(make_frame(k, 1 + k % 8));
        drain(1, 0.7, "F3");
        //! held output: 256 one-beat frames go in, the next waits
        reset();
        for (int k = 0; k < 300; k++) offer(make_frame(k, 8));
        for (int c = 0; c < 400; c++) step(1, false);
        chk_.dec("F3 a held output takes 256 one-beat frames and two in its registers, then waits",
                 long(in_beat_), kBeats + kPipeBeats);
        drain(1, 1.0, "F3 held");
    }

    void grade_reset() {
        reset();
        offer(make_frame(0, 100));
        offer(make_frame(1, 200));
        offer(make_frame(2, 400));
        while (!(in_beat_ == 2 && beat_in_ == 20)) step(1, false);
        dut_->s_tvalid = 0;
        dut_->rst_n = 0;
        edge();
        edge();
        dut_->rst_n = 1;
        edge();
        long offered = 0;
        for (int c = 0; c < 50; c++) { dut_->m_tready = 1; edge(); offered += dut_->m_tvalid; }
        chk_.dec("F4 after the reset nothing leaves", offered, 0);
        chk_.dec("F4 ...and the depth reads zero", dut_->depth_o, 0);
        in_.clear();
        in_beat_ = beat_in_ = out_beat_ = beat_out_ = 0;
        delivered_ = 0;
        broken_ = early_ = 0;
        open_ = false;
        held_ = Held{};
        offer(make_frame(3, 300));
        drain(1, 1.0, "F4 the next frame");
    }

    void grade_closing_beat() {
        reset();
        offer(closed_frame(0));
        offer(make_frame(1, 90));
        drain(9, 1.0, "F5");
    }

    void grade_drops() {
        reset();
        offer(make_frame(0, 257 * 8));
        offer(make_frame(1, 191 * 8 - 6));
        offer(make_frame(2, kBeats * 8));
        offer(make_frame(3, 64));
        drain(1, 1.0, "F6");
        chk_.dec("F6 one overflow pulse, for the 257-beat frame", overflows_, 1);
        chk_.dec("F6 the 257-beat frame's input is never refused", refused_long_, 0);
        printf("  F6: %ld refused beats over the run\n", refused_);
    }

    void grade_contract() {
        const std::string pkg = read_text("../../../hdl/milan/mailbox/KL_mbx_pkg.sv");
        const std::string mod = read_text("../../../hdl/milan/KL_ctl_tx_fifo.sv");
        std::smatch a, b;
        const bool got_a = std::regex_search(pkg, a, std::regex(R"(MBX_FRAME_BYTES_MAX_C\s*=\s*32'd(\d+))"));
        const bool got_b = std::regex_search(mod, b, std::regex(R"(FRAME_OCTETS_MAX_P\s*=\s*(\d+))"));
        chk_.that("F7 both sizes read", got_a && got_b);
        if (got_a && got_b)
            chk_.that("F7 FRAME_OCTETS_MAX_P holds MBX_FRAME_BYTES_MAX_C", std::stoi(b[1]) >= std::stoi(a[1]));
    }

    const milan::tb::Model<VKL_ctl_tx_fifo> model_;
    VKL_ctl_tx_fifo* const dut_ = model_.get();
    milan::tb::Checker chk_{"ctl_tx_fifo"};
    std::mt19937 rng_{1115};
    std::vector<Sent> in_;
    size_t in_beat_ = 0;     //! the frame being offered
    size_t beat_in_ = 0;     //! ...its next beat
    size_t out_beat_ = 0;    //! the frame expected out
    size_t beat_out_ = 0;    //! ...its next beat
    int pace_left_ = 0;
    long broken_ = 0;
    long early_ = 0;
    long overflows_ = 0;
    long refused_ = 0;
    long refused_long_ = 0;   //! refused beats of frames longer than the FIFO
    //! a beat the output offered and was refused on the clock before; last -1: none
    struct Held { uint64_t data = 0; uint8_t keep = 0; int last = -1; };
    Held held_;
    bool open_ = false;       //! a frame's first beat has left and its last has not
    long gaps_ = 0;           //! clocks inside an open frame with the output not valid
    long unheld_ = 0;         //! refused beats not held on the next clock
    uint64_t delivered_ = 0;
    long cycle_ = 0;
};

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    FifoHarness harness;
    return harness.run();
}
