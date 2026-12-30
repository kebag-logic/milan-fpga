// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// The listener under clock_hold_wrap.sv, its talker, the MMCM and the clocks; and what the listener was seen to do.
#pragma once

#include "Vclock_hold_wrap.h"
#include "../mmcm_servo/mmcm_model.h"
#include "ptp_story.hpp"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <deque>
#include <random>

constexpr double kClkHz = CLK_HZ_TB;
constexpr double kHalfClkFs = 0.5e15 / kClkHz;
constexpr double kAudioHz = 48000.0 * FRAME_DIV_TB;
constexpr double kHalfPsFs = 0.5e15 / 500e3;
constexpr double kPduNs = 125e3;              //! 6 samples at 48 kHz
constexpr double kCrfNs = 2e6;                //! 96 samples
constexpr double kPresentationNs = 2e6;       //! a timestamp is this much after its sample
constexpr double kLatencyNs = 200e3;          //! from the talker's sample to our depacketizer
constexpr int kFramesPerPdu = 6;
constexpr int kHeaderLeadCyc = 16;            //! the header comes this many cycles before the first beat
constexpr int kLocked = 4;                    //! the servo's state LOCKED
constexpr double kServoWindow = 0.512;        //! s: 512 ticks of 1 ms of our audio clock

//! What the row grades, from its start on
struct Seen {
    double off_ppm = 0.0;         //! largest distance of our audio clock from the talker's media clock
    int slips = 0;                //! times the sound moved by whole frames
    long slip_frames = 0;         //! frames of all these moves
    long silent = 0;              //! frames without a sample
    int unlocks = 0;              //! unlocks that the clock domain counts
    double unlock_s = -1.0;       //! the first of them
    double lock_s = -1.0;         //! the last lock after it
    double hold_from_s = -1.0;
    double hold_until_s = -1.0;
    double own_tu_until_s = -1.0; //! our own verdict falls the last time
    int gone_pdus = 0;            //! PDUs that were lost or came too late to be placed
    unsigned late = 0;
    unsigned early = 0;
    unsigned untimed = 0;
    bool locked = false;          //! the clock domain is locked at the end
    bool done = false;
};

class Bench {
 public:
    Bench(Vclock_hold_wrap* d, double talker_ppm, double our_ppm)
        : dut_(d), talker_ppm_(talker_ppm), half_audio_fs_(0.5e15 / kAudioHz / (1.0 + our_ppm * 1e-6)),
          next_audio_fs_(half_audio_fs_), base_audio_fs_(half_audio_fs_) {}

    story::Story story;

    void reset() {
        mmcm_.regs[0x08] = 0x1556;            // the divider that the servo expects, with the fine phase shift on
        mmcm_.regs[0x09] = 0x0180;
        mmcm_.step_fs = 1e6;                  // 1 ns: one step a tick is 1 ppm
        mmcm_.ps_lat = 2;
        dut_->mmcm_locked_i = 1;
        dut_->own_sync_i = 1;
        run_for(20e-6);
        dut_->rst_n = 1;
        run_for(10e-6);
    }
    //! the talker's first sample is taken now
    void start_talker() {
        media0_ns_ = now_ns();
        aaf_next_fs_ = (media_ns(0, kPduNs) + kLatencyNs) * 1e6;
        crf_next_fs_ = aaf_next_fs_;
        talking_ = true;
    }
    void follow(bool crf) {
        dut_->sel_crf_i = crf;
        dut_->sel_aaf_i = !crf;
    }
    void run_for(double s) {
        const double until = t_fs_ + s * 1e15;
        while (t_fs_ < until) step();
    }
    //! to the end of a servo window, and `part` of a window further
    void run_to_window(double part) {
        while (!dut_->servo_win_p_o) step();
        run_for(part * kServoWindow);
    }
    //! true when the servo locked within `limit_s`
    bool run_to_lock(double limit_s) {
        const double until = t_fs_ + limit_s * 1e15;
        while (t_fs_ < until && (dut_->servo_status_o & 7) != kLocked) step();
        return (dut_->servo_status_o & 7) == kLocked;
    }
    double now_ns() const { return t_fs_ * 1e-6; }
    //! the PDU of the AAF stream whose sample is taken at `t_ns`
    uint64_t pdu_at(double t_ns) const {
        return static_cast<uint64_t>((t_ns - media0_ns_) / kPduNs * (1.0 + talker_ppm_ * 1e-6));
    }

    //! grade from now on
    void start_grading() {
        seen = Seen{};
        from_ns_ = now_ns();
        grading_ = true;
        domain_q_ = dut_->domain_locked_o;
        late0_ = dut_->late_o;
        early0_ = dut_->early_o;
        untimed0_ = dut_->untimed_o;
        audio_ppm();
        next_rate_fs_ = t_fs_ + kRateFs;
    }
    Seen result() {
        seen.late = dut_->late_o - late0_;
        seen.early = dut_->early_o - early0_;
        seen.untimed = dut_->untimed_o - untimed0_;
        seen.locked = dut_->domain_locked_o;
        seen.done = true;
        return seen;
    }
    Seen seen;

 private:
    static constexpr double kRateFs = 100e12;  //! the audio clock's rate is read every 100 ms

    Vclock_hold_wrap* dut_;
    MmcmModel mmcm_{};
    double talker_ppm_;
    double t_fs_ = 0.0;
    double next_clk_fs_ = kHalfClkFs;
    double next_ps_fs_ = kHalfPsFs;
    double half_audio_fs_;
    double next_audio_fs_;
    double base_audio_fs_;

    // the talker
    bool talking_ = false;
    double media0_ns_ = 0.0;
    uint64_t aaf_n_ = 0;
    uint64_t crf_n_ = 0;
    double aaf_next_fs_ = 0.0;
    double crf_next_fs_ = 0.0;
    std::mt19937 dice_{1335};
    struct Delivery { double at_fs; uint64_t pdu; };
    std::deque<Delivery> wire_;                //! PDUs on their way, in the order of arrival
    int lead_cyc_ = -1;                        //! cycles until the first beat of the PDU that is being given out
    int beat_ = -1;
    uint64_t beat_pdu_ = 0;
    size_t breaks_done_ = 0;

    // the observers
    bool grading_ = false;
    double from_ns_ = 0.0;
    uint64_t audio_edges_ = 0;
    uint64_t audio_edges_q_ = 0;
    double audio_edge_fs_ = 0.0;
    double audio_edge_fs_q_ = 0.0;
    double next_rate_fs_ = 0.0;
    bool domain_q_ = false;
    bool own_tu_q_ = false;
    unsigned late0_ = 0, early0_ = 0, untimed0_ = 0;
    int64_t frame_ = 0;
    bool popped_ = true;
    bool beat_first_ = true;
    uint32_t first_sample_ = 0;
    bool placed_ = false;
    int64_t place_ = 0;                        //! frame number less sample number: it changes when the sound slips

    double since_s() const { return (now_ns() - from_ns_) * 1e-9; }
    double media_ns(uint64_t n, double spacing_ns) const {
        return media0_ns_ + static_cast<double>(n) * spacing_ns / (1.0 + talker_ppm_ * 1e-6);
    }
    double stamp(double media) const { return std::floor(story.talker.at(media) + kPresentationNs); }

    double audio_ppm() {
        const double ppm = (static_cast<double>(audio_edges_ - audio_edges_q_) * 0.5e15 / kAudioHz /
                            (audio_edge_fs_ - audio_edge_fs_q_) - 1.0) * 1e6;
        audio_edges_q_ = audio_edges_;
        audio_edge_fs_q_ = audio_edge_fs_;
        return ppm;
    }

    void step() {
        if (next_clk_fs_ <= next_ps_fs_ && next_clk_fs_ <= next_audio_fs_) {
            t_fs_ = next_clk_fs_;
            next_clk_fs_ += kHalfClkFs;
            dut_->clk_i ^= 1;
            if (dut_->clk_i) drive();
            dut_->eval();
            if (dut_->clk_i) observe();
        } else if (next_ps_fs_ <= next_audio_fs_) {
            t_fs_ = next_ps_fs_;
            next_ps_fs_ += kHalfPsFs;
            dut_->ps_clk_i ^= 1;
            dut_->eval();
            if (dut_->ps_clk_i) {
                mmcm_.psclk_edge(dut_->ps_en_o, dut_->ps_incdec_o, dut_->mmcm_rst_o);
                dut_->ps_done_i = mmcm_.psdone;
            }
        } else {
            t_fs_ = next_audio_fs_;
            ++audio_edges_;
            audio_edge_fs_ = t_fs_;
            base_audio_fs_ += half_audio_fs_;
            next_audio_fs_ = std::max(base_audio_fs_ + mmcm_.audio_adj_fs, t_fs_ + 1e3);
            dut_->clk_audio_i ^= 1;
            dut_->eval();
        }
    }

    //! the inputs of the coming rising edge
    void drive() {
        const double t = now_ns();
        dut_->ptp_now_i = static_cast<uint64_t>(story.ours.at(t));
        dut_->own_sync_i = !story.no_sync.holds(t);
        dut_->own_disc_p_i = breaks_done_ < story.breaks_ns.size() && t >= story.breaks_ns[breaks_done_];
        if (dut_->own_disc_p_i) ++breaks_done_;
        dut_->aaf_p_i = 0;
        dut_->crf_p_i = 0;
        dut_->hdr_p_i = 0;
        dut_->pcm_tvalid_i = 0;
        if (!talking_) return;
        if (t_fs_ >= aaf_next_fs_) send_aaf();
        if (t_fs_ >= crf_next_fs_) send_crf();
        if (beat_ >= 0) {
            give_beat();
        } else if (lead_cyc_ > 0) {
            if (--lead_cyc_ == 0) beat_ = 0;
        } else if (!wire_.empty() && t_fs_ >= wire_.front().at_fs) {
            receive(wire_.front().pdu);
            wire_.pop_front();
        }
    }

    //! the talker's next AAF PDU, through what the network does to it
    void send_aaf() {
        const uint64_t n = aaf_n_++;
        const double at = aaf_next_fs_;
        aaf_next_fs_ = (media_ns(aaf_n_, kPduNs) + kLatencyNs) * 1e6;
        const auto fault = story.faults.find(n);
        const auto before = story.faults.find(n - 1);
        if (story.rare_loss.holds(now_ns()) && dice_() % 1000 == 0) {
            ++seen.gone_pdus;
            return;
        }
        if (fault != story.faults.end() && fault->second == story::Fault::LOSE) {
            ++seen.gone_pdus;
            return;
        }
        if (fault != story.faults.end() && fault->second == story::Fault::SWAP) {
            ++seen.gone_pdus;
            return;
        }
        wire_.push_back({at, n});
        if (fault != story.faults.end() && fault->second == story::Fault::REPEAT)
            wire_.push_back({at + 0.4 * kPduNs * 1e6, n});
        if (before != story.faults.end() && before->second == story::Fault::SWAP)
            wire_.push_back({at + 0.4 * kPduNs * 1e6, n - 1});
    }

    void receive(uint64_t n) {
        const double media = media_ns(n, kPduNs);
        const bool tu = story.talker_tu.holds(media);
        const auto ts = static_cast<uint32_t>(static_cast<uint64_t>(stamp(media)));
        dut_->aaf_p_i = 1;
        dut_->aaf_seq_i = static_cast<uint8_t>(n);
        dut_->aaf_ts_i = ts;
        dut_->aaf_tu_i = tu;
        dut_->hdr_p_i = 1;
        dut_->hdr_seq_i = static_cast<uint8_t>(n);
        dut_->hdr_ts_i = ts;
        dut_->hdr_tu_i = tu;
        lead_cyc_ = kHeaderLeadCyc;
        beat_pdu_ = n;
    }

    //! two channels: a beat is one frame. The sample is {frame number[19:0], channel}
    void give_beat() {
        uint64_t beat = 0;
        for (uint32_t ch = 0; ch < 2; ++ch) {
            const uint32_t v = static_cast<uint32_t>((beat_pdu_ * kFramesPerPdu + static_cast<uint64_t>(beat_)) & 0xFFFFF) << 4 | ch;
            beat |= static_cast<uint64_t>((v & 0xFF) << 16 | (v & 0xFF00) | (v >> 16 & 0xFF)) << (32 * ch);
        }
        dut_->pcm_tdata_i = beat;
        dut_->pcm_tvalid_i = 1;
        dut_->pcm_tlast_i = beat_ == kFramesPerPdu - 1;
        if (++beat_ == kFramesPerPdu) {
            beat_ = -1;
            lead_cyc_ = -1;
        }
    }

    void send_crf() {
        const uint64_t n = crf_n_++;
        const double media = media_ns(n, kCrfNs);
        crf_next_fs_ = (media_ns(crf_n_, kCrfNs) + kLatencyNs) * 1e6;
        if (story.rare_loss.holds(now_ns()) && dice_() % 1000 == 0) return;
        dut_->crf_p_i = 1;
        dut_->crf_seq_i = static_cast<uint8_t>(n);
        dut_->crf_ts_i = static_cast<uint64_t>(stamp(media));
        dut_->crf_tu_i = story.talker_tu.holds(media);
    }

    void observe() {
        mmcm_.dclk_edge(dut_->drp_addr_o, dut_->drp_en_o, dut_->drp_we_o, dut_->drp_di_o, dut_->mmcm_rst_o);
        dut_->drp_do_i = mmcm_.dout;
        dut_->drp_rdy_i = mmcm_.drdy;
        dut_->mmcm_locked_i = mmcm_.locked;
        observe_sound();
        if (!grading_) return;
        if (dut_->hold_o) {
            if (seen.hold_from_s < 0.0) seen.hold_from_s = since_s();
            seen.hold_until_s = since_s();
        }
        if (own_tu_q_ && !dut_->own_tu_o) seen.own_tu_until_s = since_s();
        own_tu_q_ = dut_->own_tu_o;
        if (domain_q_ && !dut_->domain_locked_o) {
            ++seen.unlocks;
            if (seen.unlock_s < 0.0) seen.unlock_s = since_s();
        }
        if (!domain_q_ && dut_->domain_locked_o) seen.lock_s = since_s();
        domain_q_ = dut_->domain_locked_o;
        if (t_fs_ >= next_rate_fs_) {
            next_rate_fs_ += kRateFs;
            const double off = audio_ppm() - talker_ppm_;
            if (std::fabs(off) > std::fabs(seen.off_ppm)) seen.off_ppm = off;
        }
    }

    //! each frame is one read of the queue: it finds the next sample, another one, or none
    void observe_sound() {
        if (dut_->frame_p_o) {
            if (grading_ && placed_ && !popped_) ++seen.silent;
            popped_ = false;
            ++frame_;
        }
        if (dut_->render_tvalid_o && beat_first_) {
            const uint64_t d = dut_->render_tdata_o;
            first_sample_ = static_cast<uint32_t>((d & 0xFF) << 16 | (d & 0xFF00) | (d >> 16 & 0xFF)) >> 4;
        }
        beat_first_ = !dut_->render_tvalid_o;
        if (!dut_->pop_p_o) return;
        popped_ = true;
        int64_t place = (frame_ - static_cast<int64_t>(first_sample_)) & 0xFFFFF;
        if (placed_ && place != place_ && grading_) {
            int64_t moved = std::abs(place - place_);
            moved = std::min<int64_t>(moved, 0x100000 - moved);
            ++seen.slips;
            seen.slip_frames += moved;
        }
        placed_ = true;
        place_ = place;
    }
};
