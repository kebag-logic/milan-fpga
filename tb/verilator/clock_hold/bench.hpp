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
#include <vector>

constexpr double kClkHz = CLK_HZ_TB;
constexpr double kHalfClkFs = 0.5e15 / kClkHz;
constexpr double kAudioHz = 48000.0 * FRAME_DIV_TB;
constexpr double kHalfPsFs = 0.5e15 / 500e3;
constexpr double kPduNs = 125e3;              //! 6 samples at 48 kHz
constexpr double kCrfNs = 2e6;                //! 96 samples
constexpr double kPresentationNs = 2e6;       //! a timestamp is this much after its sample
constexpr double kLatencyNs = 200e3;          //! from the talker's sample to our depacketizer
constexpr int kFramesPerPdu = 6;
constexpr double kFramesPerS = 48000.0;
constexpr uint32_t kFreshFrames = 960;        //! a sample older than this, 20 ms, is not the sound of now
constexpr int kVerdictCyc = 3;                //! the monitor's word comes this many cycles after the last beat
constexpr size_t kPcmOctets = kFramesPerPdu * 2 * 4;   //! two channels of 32 bits
constexpr int kLocked = 4;                    //! the servo's state LOCKED
constexpr double kReturnNs = 4e6;             //! a new place is heard after the 128 frames of the queue and one PDU at most
constexpr double kSettleNs = 2e9;             //! our own time is uncertain for so long after a discontinuity
constexpr double kQuarterNs = 0.25e9;
constexpr double kServoWindow = 0.512;        //! s: 512 ticks of 1 ms of our audio clock
//! The hold and the unlock come some clocks after what causes them: the receiver's, the hold's and the servo's
constexpr double kLagUs = 3.0;
constexpr int kHoldQuarters = 21;
constexpr int kLostQuarters = 61;

//! at the quarter that the rule names, and not later than the logic needs
inline bool in_lag(double lag_us) { return lag_us >= 0.0 && lag_us <= kLagUs; }
inline bool at_quarter(int got, int want, double lag_us) { return got == want && in_lag(lag_us); }

//! The queue reads two frames ahead of the pins (IF_LEAD_P). By its timestamp a sample goes to the nearest frame, and
//! the frame starts some clocks before the bench sees it
constexpr double kLeadFrames = 2.0;
constexpr double kPlaceSlack = 0.55;
inline bool placed_by_time(double ahead_frames) { return std::fabs(ahead_frames - kLeadFrames) <= kPlaceSlack; }

//! One hold against the uncertain moments that the bench made
struct Hold {
    double from_s = -1.0;
    double lag_us = -1.0;         //! from the first uncertain moment since the last hold to this one; -1: there was none
    int end_quarters = -1;        //! quarter seconds from the last uncertain moment to its end; -1: it has not ended
    double end_lag_us = -1.0;     //! from the last of these quarters to the end

    bool begins_right() const { return in_lag(lag_us); }
    bool ended() const { return end_quarters >= 0; }
    bool ends_right() const { return !ended() || at_quarter(end_quarters, kHoldQuarters, end_lag_us); }
};

//! What the row grades, from its start on
struct Seen {
    double off_ppm = 0.0;         //! largest distance of our audio clock from the talker's media clock
    int slips = 0;                //! times the sound moved by whole frames
    long slip_frames = 0;         //! frames of all these moves
    double held_slip_s = -1.0;    //! the first of them in a hold
    int return_slips = 0;         //! those just after a hold, when the timestamps are used again
    long frames = 0;              //! frames of the row
    long silent = 0;              //! frames without a sample
    long heard = 0;               //! frames with a sample that the talker sent just before
    double first_sample_s = -1.0; //! the first of them
    bool sounding = false;        //! the last frame before the row had one
    int unlocks = 0;              //! unlocks that the clock domain counts
    double unlock_s = -1.0;       //! the first of them
    double lock_s = -1.0;         //! the last lock after it
    double hold_from_s = -1.0;
    double hold_until_s = -1.0;
    int holds = 0;
    Hold last_hold;
    int bad_start = 0;            //! number of the first hold that began at a wrong moment, and that hold; 0: none did
    Hold bad_start_hold;
    int bad_end = 0;              //! the same for the first that ended at a wrong one
    Hold bad_end_hold;
    int unlock_quarters = -1;     //! quarter seconds from the begin of the hold to the unlock
    double unlock_lag_us = -1.0;  //! from the last of these quarters to the unlock
    double own_tu_until_s = -1.0; //! our own verdict falls the last time
    double bad_verdict_s = -1.0;  //! the first moment at which it was not what the bench's story asks for
    int gone_pdus = 0;            //! PDUs that were lost or came too late to be placed
    double ahead_frames = 0.0;    //! the last sample read: its presentation time less our time, in frames
    int bad_place = 0;            //! number of the first further hold that found the sound at another place, and how far ahead
    double bad_place_frames = 0.0;
    int back = 0;                 //! times a sample came that is older than the one before it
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
        break_ns_ = now_ns();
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
        tagged_ = !crf;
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
        seen.sounding = popped_;
        from_ns_ = now_ns();
        grading_ = true;
        own_tu_q_ = own_tu_begin_ = dut_->own_tu_o;
        src_tu_q_ = src_tu_begin_ = src_tu_;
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
        seen.ahead_frames = ahead_frames();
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
    bool tagged_ = false;                      //! the AAF frames have a VLAN tag
    std::vector<uint8_t> frame_octets_;        //! the frame that comes in, and how much of it has come
    size_t octet_ = 0;
    int verdict_cyc_ = -1;                     //! cycles until the monitor's word on it
    uint64_t rx_pdu_ = 0;
    size_t breaks_done_ = 0;
    double break_ns_ = 0.0;                    //! our plane's last discontinuity: its start is one
    bool synced_ = true;
    double synced_ns_ = 0.0;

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
    bool own_tu_begin_ = false;                //! our verdict, and tu of the followed stream, at the row's begin
    bool src_tu_begin_ = false;
    bool src_tu_ = false;                      //! tu of the followed stream's last PDU
    bool src_tu_q_ = false;
    bool own_moved_ = false;                   //! it has changed in the row, so it counts from then on
    bool src_moved_ = false;
    double uncertain_from_fs_ = -1.0;          //! the first uncertain moment since the last hold
    bool hold_q_ = false;
    double hold_end_ns_ = -INFINITY;
    int hold_quarters_ = 0;
    int certain_quarters_ = 0;
    double quarter_fs_ = 0.0;
    uint64_t given_ = 0;                       //! the last sample of the last PDU that came in
    unsigned late0_ = 0, early0_ = 0, untimed0_ = 0;
    int64_t frame_ = 0;
    bool popped_ = false;
    bool beat_first_ = true;
    uint32_t first_sample_ = 0;
    uint64_t last_sample_ = 0;                 //! the last sample read, and our time at the start of its frame
    double last_read_ns_ = 0.0;
    double frame_start_ns_ = 0.0;
    bool placed_ = false;
    int64_t place_ = 0;                        //! frame number less sample number: it changes when the sound slips

    double since_s() const { return (now_ns() - from_ns_) * 1e-9; }
    double media_ns(uint64_t n, double spacing_ns) const {
        return media0_ns_ + static_cast<double>(n) * spacing_ns / (1.0 + talker_ppm_ * 1e-6);
    }
    //! when the talker takes this sample of its AAF stream
    double sample_ns(uint64_t n) const {
        return media_ns(n / kFramesPerPdu, kPduNs) + static_cast<double>(n % kFramesPerPdu) * kPduNs / kFramesPerPdu;
    }
    double stamp(double media) const { return std::floor(story.talker.at(media) + kPresentationNs); }

    double ahead_frames() const { return (stamp(sample_ns(last_sample_)) - last_read_ns_) * kFramesPerS * 1e-9; }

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
        const bool synced = !story.no_sync.holds(t);
        if (synced && !synced_) synced_ns_ = t;
        synced_ = synced;
        dut_->own_sync_i = synced;
        dut_->own_disc_p_i = breaks_done_ < story.breaks_ns.size() && t >= story.breaks_ns[breaks_done_];
        if (dut_->own_disc_p_i) {
            ++breaks_done_;
            break_ns_ = t;
        }
        dut_->aaf_p_i = 0;
        dut_->crf_p_i = 0;
        dut_->pdu_p_i = 0;
        dut_->rx_tvalid_i = 0;
        if (!talking_) return;
        if (t_fs_ >= aaf_next_fs_) send_aaf();
        if (t_fs_ >= crf_next_fs_) send_crf();
        if (octet_ < frame_octets_.size()) {
            give_beat();
        } else if (verdict_cyc_ >= 0) {
            if (verdict_cyc_-- == 0) accept(rx_pdu_);
        } else if (!wire_.empty() && t_fs_ >= wire_.front().at_fs) {
            rx_pdu_ = wire_.front().pdu;
            wire_.pop_front();
            frame_octets_ = aaf_frame(rx_pdu_);
            octet_ = 0;
            verdict_cyc_ = kVerdictCyc - 1;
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

    static void put(std::vector<uint8_t>& to, uint64_t value, int octets) {
        for (int i = octets - 1; i >= 0; --i) to.push_back(static_cast<uint8_t>(value >> (8 * i)));
    }
    bool aaf_tu(uint64_t n) const { return story.talker_tu.holds(media_ns(n, kPduNs)); }
    uint32_t aaf_stamp(uint64_t n) const { return static_cast<uint32_t>(static_cast<uint64_t>(stamp(media_ns(n, kPduNs)))); }

    //! the Ethernet frame of PDU n (IEEE 1722-2016 4.4.4, 7.2); 32 bits a sample: {frame number[19:0], channel, 0}
    std::vector<uint8_t> aaf_frame(uint64_t n) const {
        std::vector<uint8_t> f;
        put(f, 0x91E0F0000001, 6);
        put(f, 0x020000000002, 6);
        if (tagged_) put(f, 0x81006002, 4);
        put(f, 0x22F0, 2);
        put(f, 0x0281, 2);                                     // AAF; sv and tv
        put(f, story.sequence_num(n), 1);
        put(f, aaf_tu(n), 1);
        put(f, 1, 8);                                          // stream_id
        put(f, aaf_stamp(n), 4);
        put(f, 0x02500220, 4);                                 // INT_32BIT, 48 kHz, 2 channels, 32 bits
        put(f, kPcmOctets, 2);
        put(f, 0, 2);
        for (uint64_t i = 0; i < kFramesPerPdu; ++i)
            for (uint64_t ch = 0; ch < 2; ++ch) put(f, (((n * kFramesPerPdu + i) & 0xFFFFF) << 4 | ch) << 8, 4);
        return f;
    }

    void give_beat() {
        uint64_t data = 0;
        uint8_t keep = 0;
        for (int i = 0; i < 8 && octet_ < frame_octets_.size(); ++i, ++octet_) {
            data |= static_cast<uint64_t>(frame_octets_[octet_]) << (8 * i);
            keep |= static_cast<uint8_t>(1 << i);
        }
        dut_->rx_tdata_i = data;
        dut_->rx_tkeep_i = keep;
        dut_->rx_tvalid_i = 1;
        dut_->rx_tlast_i = octet_ == frame_octets_.size();
    }

    //! what the parser and the monitor say about the frame that has come in
    void accept(uint64_t n) {
        dut_->pdu_p_i = 1;
        dut_->aaf_p_i = 1;
        dut_->aaf_seq_i = story.sequence_num(n);
        dut_->aaf_ts_i = aaf_stamp(n);
        dut_->aaf_tu_i = aaf_tu(n);
        if (dut_->sel_aaf_i) src_tu_ = aaf_tu(n);
        given_ = n * kFramesPerPdu + kFramesPerPdu - 1;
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
        if (dut_->sel_crf_i) src_tu_ = dut_->crf_tu_i;
    }

    void observe() {
        mmcm_.dclk_edge(dut_->drp_addr_o, dut_->drp_en_o, dut_->drp_we_o, dut_->drp_di_o, dut_->mmcm_rst_o);
        dut_->drp_do_i = mmcm_.dout;
        dut_->drp_rdy_i = mmcm_.drdy;
        dut_->mmcm_locked_i = mmcm_.locked;
        observe_sound();
        if (!grading_) return;
        observe_hold();
        if (dut_->hold_o) {
            if (seen.hold_from_s < 0.0) seen.hold_from_s = since_s();
            seen.hold_until_s = since_s();
        }
        if (own_tu_q_ && !dut_->own_tu_o) seen.own_tu_until_s = since_s();
        if (seen.bad_verdict_s < 0.0 && !verdict_right()) seen.bad_verdict_s = since_s();
        own_tu_q_ = dut_->own_tu_o;
        if (domain_q_ && !dut_->domain_locked_o) {
            ++seen.unlocks;
            if (seen.unlock_s < 0.0) {
                seen.unlock_s = since_s();
                seen.unlock_quarters = hold_quarters_;
                seen.unlock_lag_us = (t_fs_ - quarter_fs_) * 1e-9;
            }
        }
        if (!domain_q_ && dut_->domain_locked_o) seen.lock_s = since_s();
        domain_q_ = dut_->domain_locked_o;
        if (t_fs_ >= next_rate_fs_) {
            next_rate_fs_ += kRateFs;
            const double off = audio_ppm() - talker_ppm_;
            if (std::fabs(off) > std::fabs(seen.off_ppm)) seen.off_ppm = off;
        }
    }

    //! Our own verdict is 1 without a synchronised plane, and for 2 to 2.25 s after each break; else it is 0
    bool verdict_right() const {
        const double t = now_ns();
        const double settled = break_ns_ + kSettleNs;
        if (dut_->own_tu_o) return !synced_ || t <= std::max(settled + kQuarterNs, synced_ns_) + kLagUs * 1e3;
        return synced_ && (t >= settled || t <= break_ns_ + kLagUs * 1e3);
    }

    //! Each hold against what the bench gave: when it begins, and how many quarters it lasts. What was uncertain at the
    //! row's begin counts from its first change on. The first wrong hold is kept.
    void observe_hold() {
        const bool own = dut_->own_tu_o;
        const bool moved = own != own_tu_q_ || src_tu_ != src_tu_q_;
        own_moved_ |= own != own_tu_begin_;
        src_moved_ |= src_tu_ != src_tu_begin_;
        const bool uncertain = moved || (own_moved_ && own) || (src_moved_ && src_tu_);
        src_tu_q_ = src_tu_;

        const bool hold = dut_->hold_o;
        if (uncertain && !hold_q_ && uncertain_from_fs_ < 0.0) uncertain_from_fs_ = t_fs_;
        if (dut_->qtick_o) {
            quarter_fs_ = t_fs_;
            ++hold_quarters_;
            ++certain_quarters_;
        }
        if (uncertain) certain_quarters_ = 0;
        if (hold && !hold_q_) begin_hold();
        if (!hold && hold_q_) end_hold();
        hold_q_ = hold;
    }
    void begin_hold() {
        ++seen.holds;
        hold_quarters_ = 0;
        seen.last_hold = Hold{since_s(), uncertain_from_fs_ < 0.0 ? -1.0 : (t_fs_ - uncertain_from_fs_) * 1e-9};
        uncertain_from_fs_ = -1.0;
        if (seen.holds > 1 && !seen.bad_place && !placed_by_time(ahead_frames())) {
            seen.bad_place = seen.holds;
            seen.bad_place_frames = ahead_frames();
        }
        if (seen.bad_start || seen.last_hold.begins_right()) return;
        seen.bad_start = seen.holds;
        seen.bad_start_hold = seen.last_hold;
    }
    void end_hold() {
        hold_end_ns_ = now_ns();
        seen.last_hold.end_quarters = certain_quarters_;
        seen.last_hold.end_lag_us = (t_fs_ - quarter_fs_) * 1e-9;
        if (seen.bad_end || seen.last_hold.ends_right()) return;
        seen.bad_end = seen.holds;
        seen.bad_end_hold = seen.last_hold;
    }

    //! each frame is one read of the queue: it finds the next sample, another one, or none
    void observe_sound() {
        if (dut_->frame_p_o) {
            if (grading_) {
                ++seen.frames;
                if (!popped_) ++seen.silent;
            }
            popped_ = false;
            ++frame_;
            frame_start_ns_ = story.ours.at(now_ns());
        }
        if (dut_->render_tvalid_o && beat_first_) {
            const uint64_t d = dut_->render_tdata_o;
            first_sample_ = static_cast<uint32_t>((d & 0xFF) << 16 | (d & 0xFF00) | (d >> 16 & 0xFF)) >> 4;
        }
        beat_first_ = !dut_->render_tvalid_o;
        if (dut_->pop_p_o) observe_sample();
    }

    //! a read found first_sample_, 20 bits of its number: it is one of the last 2^20 that came in
    void observe_sample() {
        popped_ = true;
        const uint64_t age = (given_ - first_sample_) & 0xFFFFF;
        const uint64_t sample = given_ - age;
        const int64_t place = frame_ - static_cast<int64_t>(sample);
        if (grading_ && age < kFreshFrames) {
            ++seen.heard;
            if (seen.first_sample_s < 0.0) seen.first_sample_s = since_s();
        }
        if (grading_ && placed_) {
            if (sample <= last_sample_) ++seen.back;
            if (place != place_) {
                ++seen.slips;
                seen.slip_frames += std::abs(place - place_);
                if (hold_q_ && seen.held_slip_s < 0.0) seen.held_slip_s = since_s();
                if (!hold_q_ && now_ns() - hold_end_ns_ <= kReturnNs) ++seen.return_slips;
            }
        }
        placed_ = true;
        place_ = place;
        last_sample_ = sample;
        last_read_ns_ = frame_start_ns_;
    }
};
