// The playback's delay at the product's target (#1245): SETPOINT_P = 16, clk_i 50 MHz, audio clock 24.576 MHz.
// A ramp comes in, and the I2S pins are decoded, so each sample has the time it came in and the time its last bit left.
// That difference is the delay a listener hears. In D1 to D5 the ramp comes as PDUs of six stereo pairs, one each 125 us
// of the talker's clock. In D6 to D9 it comes as the channel map gives it, one pair for each audio frame.
//   [D1] equal clocks: the delay after the start, and no media reset in a healthy stream
//   [D2] a recentre while playing gives the same delay as the start
//   [D3] a talker 300 ppm fast: the delay grows by the drift alone, and a recentre brings it back to the start's
//   [D4] a pause of the talker is one underrun and one media reset, and the delay after it is the start's again
//   [D5] fill_o tells the pairs that wait, those behind the clock crossing too, and converged_o rises by it
//   [D6] a recentre on the target changes nothing, at any phase of the frame
//   [D7] with the fill two pairs off the target, to either side, a recentre restarts the playback once, with the start's
//        delay
//   [D8] a request at each clock of the prefill's end: fill_o is right at each clock, and nothing restarts
//   [D9] such a request is kept: two pairs too many come with it, and the playback restarts once
// A stream that plays gives each sample once and in order: none held, gone back or skipped.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <vector>
#include "VKL_i2s_playback.h"
#include "verilated.h"
#include "../../common/verilator_harness.hpp"

namespace {

constexpr uint64_t kPsPerMs = 1000000000ull;
constexpr uint64_t kSysHalfPs = 10000;       // 50 MHz
constexpr uint64_t kAudioHalfPs = 20345;     // 24.576 MHz
constexpr uint64_t kPduPs = 125000000ull;    // six pairs at 48 kHz
constexpr int kPairsPerPdu = 6;
constexpr uint64_t kFramePs = 512 * 2 * kAudioHalfPs;
constexpr uint64_t kClockPs = 2 * kSysHalfPs;
constexpr int kSampleBits = 24;
constexpr uint32_t kSampleMask = 0xFFFFFF;
constexpr double kPairUs = 1000.0 / 48.0;
constexpr unsigned kTargetPairs = 16;        // SETPOINT_P
constexpr double kTargetUs = kTargetPairs * kPairUs;
// one PDU of ripple (six pairs come at once), the two pairs of the serializer and its shift register
constexpr double kRippleUs = 9 * kPairUs;

struct Feed {
  int pairs;                                   // that come at once
  uint64_t period_ps;
};
constexpr Feed kPdus = {kPairsPerPdu, kPduPs};
constexpr Feed kFrames = {1, kFramePs};

struct Delay {
  double low = 1e9;
  double high = 0;
  uint64_t samples = 0;
  uint64_t unsteady = 0;                       // samples held, gone back or skipped
  unsigned fill_low = 65535;                   // fill_o, in pairs
  unsigned fill_high = 0;
};

class SetpointHarness {
 public:
  int run() {
    for (const int ppm : {0, 300}) grade_a_stream(ppm);
    grade_one_pair_for_each_frame();
    std::printf("i2spb-setpoint: %d checks, %d failures\n", checks_, fails_);
    return fails_ ? 1 : 0;
  }

 private:
  void expect(const char *what, bool ok) {
    checks_++;
    if (!ok) fails_++;
    std::printf("  [%s] %s\n", ok ? " ok " : "FAIL", what);
  }

  void reset(const Feed &feed) {
    feed_ = feed;
    dut_->rst_n = 0;
    dut_->pcm_tvalid_i = 0;
    dut_->pcm_tready_i = 1;
    dut_->pcm_tlast_i = 0;
    dut_->wire_chans_i = 2;
    dut_->recenter_p_i = 0;
    came_.assign(1, now_);
    next_pdu_ = now_ + feed_.period_ps;
    owed_ = 0;
    last_ = 0;
    backwards_ = resets_ = 0;
    bit_ = -1;
    run_until(now_ + 2000000, 0);
    dut_->rst_n = 1;
  }

  // S32BE lanes: the left sample is the pair's number, the right one its complement
  void offer_a_pair() {
    const uint32_t left = static_cast<uint32_t>(came_.size()) & kSampleMask;
    const uint32_t right = ~left & kSampleMask;
    const auto lanes = [](uint32_t s) {
      return static_cast<uint64_t>(((s >> 16) & 0xFF) | (s & 0xFF00) | ((s & 0xFF) << 16));
    };
    dut_->pcm_tdata_i = lanes(left) | (lanes(right) << 32);
    dut_->pcm_tvalid_i = 1;
    dut_->pcm_tlast_i = owed_ == 1;
    came_.push_back(now_);
    owed_--;
  }

  void clock_the_datapath(int ppm) {
    if (dut_->media_reset_p_o) resets_++;
    if (!dut_->rst_n) return;
    if (now_ >= next_pdu_) {
      owed_ += feed_.pairs;
      next_pdu_ += feed_.period_ps - feed_.period_ps / 1000000 * static_cast<uint64_t>(ppm);
    }
    if (owed_ > 0 && !dut_->pcm_tvalid_i)
      offer_a_pair();
    else
      dut_->pcm_tvalid_i = 0;
  }

  // Philips I2S: the left half begins with LRCK low, its MSB one SCLK later
  void decode_the_pins(Delay *into) {
    if (dut_->i2s_sclk_o && !sclk_) {
      if (lrck_ && !dut_->i2s_lrck_o) {
        bit_ = 0;
        word_ = 0;
      } else if (bit_ >= 0) {
        bit_++;
        word_ = (word_ << 1) | (dut_->i2s_sdin_o & 1u);
        if (bit_ == kSampleBits) take_a_sample(into);
      }
      lrck_ = dut_->i2s_lrck_o;
    }
    sclk_ = dut_->i2s_sclk_o;
  }

  void take_a_sample(Delay *into) {
    bit_ = -1;
    if (word_ == 0 || word_ >= came_.size()) return;     // silence before the start
    if (word_ < last_) backwards_++;
    const bool in_order = last_ == 0 || word_ == last_ + 1;
    last_ = word_;
    if (!into) return;
    if (!in_order) into->unsteady++;
    const double us = static_cast<double>(now_ - came_[word_]) / 1e6;
    into->low = std::min(into->low, us);
    into->high = std::max(into->high, us);
    into->samples++;
    into->fill_low = std::min<unsigned>(into->fill_low, dut_->fill_o);
    into->fill_high = std::max<unsigned>(into->fill_high, dut_->fill_o);
  }

  void run_until(uint64_t end, int ppm, Delay *into = nullptr) {
    while (now_ < end) {
      if (next_sys_ <= next_audio_) {
        now_ = next_sys_;
        next_sys_ += kSysHalfPs;
        dut_->clk_i = !dut_->clk_i;
        dut_->eval();
        if (dut_->clk_i) clock_the_datapath(ppm);
      } else {
        now_ = next_audio_;
        next_audio_ += kAudioHalfPs;
        dut_->clk_audio_i = !dut_->clk_audio_i;
        dut_->eval();
        decode_the_pins(into);
      }
    }
  }

  void request_a_recentre(int ppm, Delay *into = nullptr) {
    dut_->recenter_p_i = 1;
    run_until(now_ + kClockPs, ppm, into);
    dut_->recenter_p_i = 0;
  }

  // A new grandmaster comes at any instant. So: twelve requests, each at another phase of the PDUs.
  void recentre_at_twelve_phases(int ppm) {
    for (int k = 0; k < 12; k++) {
      request_a_recentre(ppm);
      run_until(now_ + kPsPerMs + static_cast<uint64_t>(k) * 11000000ull, ppm);
    }
  }

  static bool at_the_target(const Delay &d) {
    return d.samples > 0 && d.low >= kTargetUs - kRippleUs && d.high <= kTargetUs + kRippleUs;
  }

  // The talker says nothing for 5 ms, so everything that waits is played out.
  void pause_the_talker(int ppm) {
    const uint64_t resets_before = resets_;
    const uint32_t underruns_before = dut_->underruns_o;
    next_pdu_ += 5 * kPsPerMs;
    run_until(now_ + 10 * kPsPerMs, ppm);
    Delay after;
    run_until(now_ + 15 * kPsPerMs, ppm, &after);
    std::printf("  after a pause of the talker %.0f to %.0f us, media resets %llu, underruns %u\n", after.low, after.high,
                static_cast<unsigned long long>(resets_ - resets_before),
                static_cast<unsigned>(dut_->underruns_o - underruns_before));
    expect("a pause of the talker is one media reset", resets_ - resets_before == 1);
    expect("the delay after the pause is the target's 16 pairs", at_the_target(after));
  }

  void grade_a_stream(int ppm) {
    Delay start, before, after;
    std::printf("talker %+d ppm\n", ppm);
    reset(kPdus);
    run_until(now_ + 5 * kPsPerMs, ppm);
    run_until(now_ + 15 * kPsPerMs, ppm, &start);
    const uint64_t resets_playing = resets_;
    run_until(now_ + 200 * kPsPerMs, ppm);
    run_until(now_ + 10 * kPsPerMs, ppm, &before);
    const bool converged = dut_->converged_o;
    recentre_at_twelve_phases(ppm);
    run_until(now_ + 15 * kPsPerMs, ppm, &after);
    std::printf("  delay after the start %.0f to %.0f us, before the recentre %.0f to %.0f, after it %.0f to %.0f\n",
                start.low, start.high, before.low, before.high, after.low, after.high);
    std::printf("  media resets in the first 20 ms %llu, samples played again %llu, underruns %u\n",
                static_cast<unsigned long long>(resets_playing), static_cast<unsigned long long>(backwards_),
                static_cast<unsigned>(dut_->underruns_o));
    std::printf("  fill_o %u to %u after the start\n", start.fill_low, start.fill_high);
    expect("the delay after the start is the target's 16 pairs", at_the_target(start));
    expect("fill_o tells the target's pairs, one PDU of ripple allowed",
           start.fill_low + kPairsPerPdu >= kTargetPairs && start.fill_high <= kTargetPairs + kPairsPerPdu);
    expect("converged_o has risen after 200 ms", converged);
    expect("a healthy stream gives no media reset", resets_playing == 0);
    expect("it plays each sample once and in order", start.unsteady + before.unsteady + after.unsteady == 0);
    expect("the delay after a recentre is the target's 16 pairs", at_the_target(after));
    expect("it is the start's delay, within one pair", std::fabs(after.low - start.low) <= kPairUs);
    pause_the_talker(ppm);
    expect("no sample is played again", backwards_ == 0);
  }

  // 131 requests over two frames, each 16 clocks later in the frame than the one before
  void recentre_on_the_target() {
    const uint64_t resets_before = resets_;
    const uint32_t underruns_before = dut_->underruns_o;
    Delay across;
    for (int k = 0; k < 131; k++) {
      request_a_recentre(0, &across);
      run_until(now_ + kFramePs + 15 * kClockPs, 0, &across);
    }
    std::printf("  131 recentres on the target: %.0f to %.0f us, fill_o %u to %u, media resets %llu, samples out of order %llu\n",
                across.low, across.high, across.fill_low, across.fill_high,
                static_cast<unsigned long long>(resets_ - resets_before), static_cast<unsigned long long>(across.unsteady));
    expect("a recentre on the target gives no media reset", resets_ == resets_before);
    expect("it holds and skips no sample", across.unsteady == 0 && dut_->underruns_o == underruns_before);
    expect("fill_o reads 15 to 17 in a stream of one pair a frame",
           across.fill_low + 1 >= kTargetPairs && across.fill_high <= kTargetPairs + 1);
  }

  void recentre_off_the_target(unsigned fill, const Delay &start) {
    const int pairs = static_cast<int>(fill) - static_cast<int>(start.fill_low);
    if (pairs > 0) owed_ += pairs;
    else next_pdu_ += static_cast<uint64_t>(-pairs) * kFramePs;
    run_until(now_ + 5 * kPsPerMs, 0);
    Delay off, after;
    run_until(now_ + 2 * kPsPerMs, 0, &off);
    const uint64_t resets_before = resets_;
    request_a_recentre(0);
    run_until(now_ + 5 * kPsPerMs, 0);
    run_until(now_ + 5 * kPsPerMs, 0, &after);
    std::printf("  fill_o %u to %u: %.0f to %.0f us; after a recentre %.0f to %.0f, media resets %llu\n", off.fill_low,
                off.fill_high, off.low, off.high, after.low, after.high, static_cast<unsigned long long>(resets_ - resets_before));
    expect("fill_o tells the delay, two pairs off the target",
           off.fill_low == fill && off.fill_high == fill && std::fabs(off.low - start.low - pairs * kPairUs) <= kPairUs / 2);
    expect("two pairs off, a recentre restarts the playback once", resets_ - resets_before == 1);
    expect("the delay is the start's again", std::fabs(after.low - start.low) <= kPairUs && after.unsteady == 0);
  }

  // The talker stops until everything is played, then the FIFO fills up. Returns when the target's last pair is offered:
  // the next clocks are the end of the prefill.
  void refill(unsigned *fill_when_empty) {
    next_pdu_ += 2 * kPsPerMs;
    run_until(next_pdu_ - kClockPs, 0);
    *fill_when_empty = dut_->fill_o;
    const size_t full = came_.size() + kTargetPairs;
    while (came_.size() < full) run_until(now_ + kClockPs, 0);
  }

  struct Refill {
    unsigned empty = 65535;                    // fill_o when everything was played
    unsigned low = 65535;                      // and from the prefill's end on
    unsigned high = 0;
    uint64_t resets = 0;
    Delay after;
  };

  // A request comes `clocks` after the target's last pair, and `extra` pairs more than the stream's own come with it.
  Refill request_at_the_end_of_a_prefill(int clocks, int extra) {
    Refill seen;
    refill(&seen.empty);
    const uint64_t resets_before = resets_;
    for (int c = 0; c < 40; c++) {
      if (c == clocks) owed_ += extra;
      if (c == clocks) request_a_recentre(0);
      else run_until(now_ + kClockPs, 0);
      if (c < 4) continue;                     // the last pair is still on its way into the FIFO
      seen.low = std::min<unsigned>(seen.low, dut_->fill_o);
      seen.high = std::max<unsigned>(seen.high, dut_->fill_o);
    }
    run_until(now_ + 2 * kPsPerMs, 0);
    run_until(now_ + kPsPerMs, 0, &seen.after);
    seen.resets = resets_ - resets_before;
    return seen;
  }

  void grade_the_end_of_a_prefill(const Delay &start) {
    Refill all;
    all.empty = 0;
    bool delay_kept = true;
    for (int clocks = 0; clocks < 24; clocks++) {
      const Refill one = request_at_the_end_of_a_prefill(clocks, 0);
      all.empty = std::max(all.empty, one.empty);
      all.low = std::min(all.low, one.low);
      all.high = std::max(all.high, one.high);
      all.resets += one.resets;
      delay_kept &= std::fabs(one.after.low - start.low) <= kPairUs && one.after.unsteady == 0;
    }
    std::printf("  a request at each of 24 clocks of a prefill's end: fill_o %u when empty, then %u to %u; media resets %llu\n",
                all.empty, all.low, all.high, static_cast<unsigned long long>(all.resets));
    expect("fill_o reads 0 when everything is played", all.empty == 0);
    expect("fill_o tells the target at each clock of a prefill's end",
           all.low + 1 >= kTargetPairs && all.high <= kTargetPairs + 1);
    expect("a request at a prefill's end restarts nothing", all.resets == 0);
    expect("the delay after it is the start's", delay_kept);
    const Refill kept = request_at_the_end_of_a_prefill(2, 2);
    std::printf("  with two pairs too many: media resets %llu, delay %.0f to %.0f us\n",
                static_cast<unsigned long long>(kept.resets), kept.after.low, kept.after.high);
    expect("a request at a prefill's end is kept until the fill tells the delay", kept.resets == 1);
  }

  void grade_one_pair_for_each_frame() {
    Delay start;
    std::printf("one pair for each audio frame\n");
    reset(kFrames);
    run_until(now_ + 5 * kPsPerMs, 0);
    run_until(now_ + 5 * kPsPerMs, 0, &start);
    std::printf("  delay after the start %.0f to %.0f us\n", start.low, start.high);
    expect("the delay after the start is the target's 16 pairs", at_the_target(start));
    recentre_on_the_target();
    recentre_off_the_target(kTargetPairs + 2, start);
    recentre_off_the_target(kTargetPairs - 2, start);
    grade_the_end_of_a_prefill(start);
  }

  const milan::tb::Model<VKL_i2s_playback> model_;
  VKL_i2s_playback *dut_ = model_.get();
  int checks_ = 0;
  int fails_ = 0;
  uint64_t now_ = 0;
  uint64_t next_sys_ = kSysHalfPs;
  uint64_t next_audio_ = kAudioHalfPs;
  std::vector<uint64_t> came_;               // the time each pair came in
  Feed feed_ = kPdus;
  uint64_t next_pdu_ = 0;
  int owed_ = 0;                             // pairs of the current PDU still to send
  uint32_t last_ = 0;
  uint64_t backwards_ = 0;
  uint64_t resets_ = 0;
  int sclk_ = 0;
  int lrck_ = 1;
  int bit_ = -1;
  uint32_t word_ = 0;
};

}  // namespace

int main(int argc, char **argv) {
  Verilated::commandArgs(argc, argv);
  return SetpointHarness().run();
}
