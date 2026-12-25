// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_ctr_change_arb self-checking harness: the GET_COUNTERS change arbiter
// of milan_datapath (Milan v1.2 Table 5.22), driven at its own ports.
//
// The bench numbers the sources as the arbiter's contract does: the
// STREAM_INPUT rows, then the STREAM_OUTPUT rows, then AVB_INTERFACE 0, then
// CLOCK_DOMAIN 0. Its reference model is written from that contract, not
// from the RTL: a pending bit per source, set by a pulse; on each clock the
// first pending source at or after the pointer, in that order and wrapping,
// is offered, its bit clears and the pointer moves to the source after it.
// Every clock of every case compares the offer with the reference.
//
// Graded, each by its own labelled checks:
//   A0  after a reset with no pulse, nothing is offered
//   A1  a lone pulse of each kind is offered once, on the next clock, as
//       its own descriptor type and index
//   A2  every source pulsed on one clock is offered once in the next N
//       clocks, in round-robin order from the pointer, from pointer 0 and
//       from a pointer past the middle
//   A3  the first two sources pulsing on every clock starve no other source
//   A4  a pulse while its source is pending, or on the clock its source is
//       offered, adds no second offer
//   A5  a reset clears every pending source, on the clock after they were
//       all pulsed
//   A6  with the pointer past the middle, a lone pulse below it is offered
//       on the next clock: the pick wraps
//   R1  random pulses and resets: every pulse is offered within N clocks
//       of it, graded on every clock and not only when the offer comes; no
//       source is offered without a pulse since its last offer; and none is
//       left unoffered after N quiet clocks
//   R0  on every clock of every case, the offer equals the reference's
//
// N is the number of sources, PP_CTR_SIN_N_C + ACMP_SRC_C + 2. The shape
// comes from the Makefile's leg; the descriptor types are written here as
// independent literals (IEEE 1722.1-2021 Table 7-4).

#include "VKL_ctr_change_arb.h"
#include "verilated.h"
#include "../../common/verilator_harness.hpp"

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <random>
#include <string>
#include <vector>

#ifndef SIN_N
#error "SIN_N: the leg's STREAM_INPUT rows, from the Makefile"
#endif
#ifndef SRC_N
#error "SRC_N: the leg's STREAM_OUTPUT rows, from the Makefile"
#endif

namespace {

constexpr unsigned kSinN = SIN_N;
constexpr unsigned kSrcN = SRC_N;
constexpr unsigned kAvb = kSinN + kSrcN;   //! AVB_INTERFACE 0's source number
constexpr unsigned kCkd = kAvb + 1;        //! CLOCK_DOMAIN 0's, the last
constexpr unsigned kN = kCkd + 1;
static_assert(kN <= 32, "the bench keeps the sources in one 32-bit mask");

constexpr uint16_t kStreamInput = 0x0005;
constexpr uint16_t kStreamOutput = 0x0006;
constexpr uint16_t kAvbInterface = 0x0009;
constexpr uint16_t kClockDomain = 0x0024;

constexpr uint32_t bit(unsigned s) { return 1u << s; }
constexpr uint32_t kAll = (kN == 32) ? ~0u : bit(kN) - 1u;

//! One clock's offer at the arbiter's outputs.
struct Offer {
    bool valid = false;
    uint16_t type = 0;
    uint16_t index = 0;
    bool operator==(const Offer& o) const {
        return valid == o.valid && type == o.type && index == o.index;
    }
};

//! The descriptor the contract names for source `s`.
Offer offer_of(unsigned s) {
    if (s < kSinN) return {true, kStreamInput, static_cast<uint16_t>(s)};
    if (s < kAvb) return {true, kStreamOutput, static_cast<uint16_t>(s - kSinN)};
    if (s == kAvb) return {true, kAvbInterface, 0};
    return {true, kClockDomain, 0};
}

//! The source an offer names, or kN for an offer the contract does not name.
unsigned source_of(const Offer& o) {
    for (unsigned s = 0; s < kN; ++s)
        if (offer_of(s) == o) return s;
    return kN;
}

//! The arbiter as its contract states it.
class Reference {
 public:
    void reset() {
        pending_ = 0;
        next_ = 0;
    }
    Offer offer() const {
        for (unsigned k = 0; k < kN; ++k) {
            const unsigned s = (next_ + k) % kN;
            if (pending_ & bit(s)) return offer_of(s);
        }
        return {};
    }
    //! the clock edge: pulses set their bits, and the offered source's clears
    void clock(uint32_t pulses) {
        const Offer o = offer();
        pending_ |= pulses;
        if (o.valid) {
            const unsigned s = source_of(o);
            pending_ &= ~bit(s);
            next_ = (s + 1) % kN;
        }
    }
    unsigned next() const { return next_; }

 private:
    uint32_t pending_ = 0;
    unsigned next_ = 0;
};

class ArbBench {
 public:
    int execute();

 private:
    Offer clock(uint32_t pulses);
    void reset();
    long offers_in(long clocks);
    void lone_pulses();
    void all_at_once(const char* from, unsigned pointer);
    void starvation();
    void absorption();
    void reset_clears();
    void wrap_below();
    void random_pulses();

    milan::tb::Model<VKL_ctr_change_arb> dut_;
    milan::tb::Checker check_{"ctr_change_arb"};
    Reference ref_;
    long clocks_ = 0;
    long mismatches_ = 0;   //! clocks whose offer differs from the reference's
};

//! One clock: the pulses are driven, the offer is read and compared before
//! the rising edge, and the reference takes the same edge.
Offer ArbBench::clock(uint32_t pulses) {
    dut_->pp_ctr_sin_dirty_w = pulses & (bit(kSinN) - 1u);
    dut_->tkd_dirty_p_w = (pulses >> kSinN) & (bit(kSrcN) - 1u);
    dut_->ctr_avb_dirty_w = (pulses >> kAvb) & 1u;
    dut_->ctr_ckd_dirty_w = (pulses >> kCkd) & 1u;
    dut_->eval();
    const Offer got{dut_->pp_ctr_evt_valid_w != 0, static_cast<uint16_t>(dut_->pp_ctr_evt_type_w),
                    static_cast<uint16_t>(dut_->pp_ctr_evt_index_w)};
    if (!(got == ref_.offer())) ++mismatches_;
    dut_->axis_clk = 1;
    dut_->eval();
    dut_->axis_clk = 0;
    dut_->eval();
    ref_.clock(pulses);
    ++clocks_;
    return got;
}

//! Two clocks in reset with a pulse on every source, which it must ignore.
//! The reset is asynchronous, so the reference is cleared before each
//! clock's offer is compared as well as after its edge.
void ArbBench::reset() {
    dut_->axis_resetn = 0;
    for (int i = 0; i < 2; ++i) {
        ref_.reset();
        clock(kAll);
        ref_.reset();
    }
    dut_->axis_resetn = 1;
}

//! How many of the next `clocks` quiet clocks carry an offer.
long ArbBench::offers_in(long clocks) {
    long offers = 0;
    for (long c = 0; c < clocks; ++c) offers += clock(0).valid ? 1 : 0;
    return offers;
}

//! A1: each source alone, from a quiet arbiter.
void ArbBench::lone_pulses() {
    long wrong[4] = {0, 0, 0, 0};   //! inputs, outputs, AVB_INTERFACE, CLOCK_DOMAIN
    for (unsigned s = 0; s < kN; ++s) {
        const unsigned kind = (s < kSinN) ? 0 : (s < kAvb) ? 1 : (s == kAvb) ? 2 : 3;
        const bool early = clock(bit(s)).valid;
        const bool next = clock(0) == offer_of(s);
        const long more = offers_in(2 * kN);
        if (early || !next || more != 0) ++wrong[kind];
    }
    check_.dec("A1 a lone STREAM_INPUT pulse is offered once, on the next clock, as itself", wrong[0], 0);
    check_.dec("A1 a lone STREAM_OUTPUT pulse is offered once, on the next clock, as itself", wrong[1], 0);
    check_.dec("A1 a lone AVB_INTERFACE pulse is offered once, on the next clock, as itself", wrong[2], 0);
    check_.dec("A1 a lone CLOCK_DOMAIN pulse is offered once, on the next clock, as itself", wrong[3], 0);
}

//! A2: every source on one clock, with the pointer at `pointer`; `from`
//! names the case in its labels.
void ArbBench::all_at_once(const char* from, unsigned pointer) {
    const std::string tag = std::string("A2 from ") + from + ": ";
    check_.dec((tag + "the pointer is where the case put it (premise)").c_str(), ref_.next(), pointer);
    clock(kAll);
    uint32_t seen = 0;
    long out_of_order = 0;
    for (unsigned k = 0; k < kN; ++k) {
        const unsigned s = source_of(clock(0));
        if (s < kN) seen |= bit(s);
        if (s != (pointer + k) % kN) ++out_of_order;
    }
    check_.hex((tag + "every source pulsed on one clock is offered in the next N clocks").c_str(), seen, kAll);
    check_.dec((tag + "in round-robin order from the pointer").c_str(), out_of_order, 0);
    check_.dec((tag + "and nothing after them").c_str(), offers_in(2 * kN), 0);
}

//! A3: sources 0 and 1 pulse on every clock. One alone could not starve
//! anything: its offer absorbs that clock's pulse, so every other clock is
//! free. Two take every clock from a pick that always starts at 0. Every
//! other source pulses once, one after another, and each must be offered
//! within N clocks.
void ArbBench::starvation() {
    const uint32_t storm = bit(0) | bit(1);
    long late = 0;
    for (unsigned s = 2; s < kN; ++s) {
        clock(storm | bit(s));
        long waited = 0;
        while (waited < static_cast<long>(kN) && !(clock(storm) == offer_of(s))) ++waited;
        if (waited >= static_cast<long>(kN)) ++late;
    }
    check_.dec("A3 the first two sources pulsing on every clock: each other source is offered within N clocks",
               late, 0);
    clock(0);
    offers_in(2 * kN);
}

//! A4: the last source pulses again while it waits behind the others, and
//! the first pulses again on the clock it is offered.
void ArbBench::absorption() {
    reset();
    clock(kAll);
    long last = 0;
    long first = 0;
    for (unsigned k = 0; k < kN; ++k) {
        const unsigned s = source_of(clock(k == 0 ? bit(0) : (k == 1 ? bit(kCkd) : 0)));
        if (s == kCkd) ++last;
        if (s == 0) ++first;
    }
    const long after = offers_in(2 * kN);
    check_.dec("A4 a pulse while its source is pending adds no second offer", last, 1);
    check_.dec("A4 a pulse on the clock its source is offered adds no second offer", first + after, 1);
}

//! A5: a reset on the clock after every source was pulsed, so every pending
//! bit is still set when it comes, the first source's included.
void ArbBench::reset_clears() {
    clock(kAll);
    reset();
    check_.dec("A5 a reset clears every pending source: nothing is offered after it", offers_in(2 * kN), 0);
}

//! A6: the pointer is moved past the middle, then source 0 pulses alone.
void ArbBench::wrap_below() {
    const unsigned mid = kN / 2;
    clock(bit(mid - 1));
    clock(0);
    check_.dec("A6 the pointer is past the middle (premise)", ref_.next(), mid);
    clock(bit(0));
    check_.that("A6 with the pointer past the middle, a lone pulse below it is offered on the next clock",
                clock(0) == offer_of(0));
    offers_in(2 * kN);
}

//! R1's bookkeeping, kept apart from the reference: the clock of each
//! source's oldest pulse not yet offered, and the ways the contract breaks.
class Deadlines {
 public:
    //! one clock: its pulses and what it offered. A pulse on the clock its
    //! source is offered is absorbed, as the contract allows.
    void clock(long now, uint32_t pulses, const Offer& got) {
        const unsigned s = source_of(got);
        if (got.valid && (s == kN || owed_[s] < 0)) ++spurious;
        if (s < kN) {
            owed_[s] = -1;
            overdue_[s] = false;
        }
        for (unsigned p = 0; p < kN; ++p)
            if ((pulses & bit(p)) && p != s && owed_[p] < 0) owed_[p] = now;
        age(now);
    }
    //! a reset drops every pending pulse, so nothing is owed after it
    void clear() {
        std::fill(owed_.begin(), owed_.end(), -1);
        std::fill(overdue_.begin(), overdue_.end(), false);
    }
    long left() const {
        return std::count_if(owed_.begin(), owed_.end(), [](long o) { return o >= 0; });
    }
    long late = 0;       //! pulses still unoffered N clocks after them, each counted once
    long spurious = 0;   //! offers with no pulse since the source's last offer

 private:
    //! after clock `now`, a source owed since N clocks ago can no longer be on time
    void age(long now) {
        for (unsigned p = 0; p < kN; ++p)
            if (owed_[p] >= 0 && !overdue_[p] && now - owed_[p] >= static_cast<long>(kN)) {
                overdue_[p] = true;
                ++late;
            }
    }
    std::vector<long> owed_ = std::vector<long>(kN, -1);
    std::vector<bool> overdue_ = std::vector<bool>(kN, false);
};

//! R1: random pulses at three densities, with an occasional reset, graded
//! against the contract's bound without the reference. The quiet clocks at
//! the end are graded the same way.
void ArbBench::random_pulses() {
    std::mt19937 rng(0x6b6c);
    Deadlines due;
    const unsigned dens[3] = {16, 4, 2};   //! one source in this many pulses per clock
    for (long c = 0; c < 60000; ++c) {
        if (c % 7919 == 7918) {
            reset();
            due.clear();
            continue;
        }
        const unsigned d = dens[(c / 5000) % 3];
        uint32_t pulses = 0;
        for (unsigned s = 0; s < kN; ++s)
            if (rng() % d == 0) pulses |= bit(s);
        const long now = clocks_;
        due.clock(now, pulses, clock(pulses));
    }
    for (unsigned k = 0; k < kN; ++k) {
        const long now = clocks_;
        due.clock(now, 0, clock(0));
    }
    check_.dec("R1 random pulses: every pulse is offered within N clocks of it", due.late, 0);
    check_.dec("R1 random pulses: no source is offered without a pulse since its last offer", due.spurious, 0);
    check_.dec("R1 random pulses: none is left unoffered after N quiet clocks", due.left(), 0);
}

int ArbBench::execute() {
    std::printf("== KL_ctr_change_arb: %u STREAM_INPUT, %u STREAM_OUTPUT, %u sources ==\n", kSinN, kSrcN, kN);
    dut_->axis_clk = 0;
    reset();
    check_.dec("A0 after a reset with no pulse, nothing is offered", offers_in(4 * kN), 0);
    lone_pulses();
    reset();
    all_at_once("pointer 0", 0);
    const unsigned mid = kN / 2;
    clock(bit(mid - 1));
    clock(0);
    all_at_once("a pointer past the middle", mid);
    starvation();
    absorption();
    reset_clears();
    wrap_below();
    random_pulses();
    std::printf("  [i]    %ld clocks compared with the reference\n", clocks_);
    check_.dec("R0 on every clock of every case, the offer equals the reference's", mismatches_, 0);
    return check_.report();
}

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    ArbBench bench;
    return bench.execute();
}
