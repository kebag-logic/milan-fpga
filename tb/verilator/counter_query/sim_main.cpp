// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_counter_query self-checking harness: the GET_COUNTERS answer face of
// milan_datapath (IEEE 1722.1-2021 7.4.42, Milan v1.2 5.4.2.25), driven at
// its own ports.
//
// The bench plays the processor (one selector {type, index, word} and a
// request), the counters the datapath keeps, and the two read ports the
// face drives: the stream monitor (sink and column in, one counter out) and
// the talker diagnostics (index in, five counters out). Its reference is
// written from the face's contract, not from the RTL:
//   - the answer is the quadlet the standard's tables name: Table 7-157
//     for a STREAM_INPUT (the monitor's twelve, or the CRF input's ten),
//     Milan Table 5.17 for a STREAM_OUTPUT, Tables 7-158 and 7-160 for
//     AVB_INTERFACE 0 and CLOCK_DOMAIN 0, word 32 the counters_valid mask,
//     and zero data under an empty mask for anything else;
//   - wait is low on a clock exactly when the request is high on it and the
//     two clocks before, and the selector is the same on it and the three
//     clocks before;
//   - the data is the answer of the selector of two clocks before, from the
//     counters of the clock before; a reset clears it.
//
// Graded, each by its own labelled checks:
//   A0  after a reset with no request, wait is low and the answer is zero
//   A1  every row the shape has answers every word as its table says
//   A2  an index with no row, and any other descriptor type, answers zero
//       data under an empty mask on every word
//   A3  the read ports: the monitor's sink is the STREAM_INPUT index (0 for
//       any other row), its column follows the standard's quadlet order, and
//       the talker diagnostics read the selector's index
//   A4  a new selector held with the request is taken on the fourth clock;
//       after a one-clock gap in the request, on the third
//   A5  a selector change on the accepting edge, in its word, its index or
//       its type, raises wait on the clock it appears, and its beat is taken
//       on the fourth clock with the new selector's answer
//   A6  the answer is the counter's value on the clock before it is read
//   A7  a reset during a beat clears the answer and restarts the beat
//   R1  random selectors, requests, counters and resets: every beat taken
//       carries its answer, none is taken early, and none is held late
//   R0  on every clock of every case, every output equals the reference's
//
// The shape comes from the Makefile's leg. The descriptor types and the
// masks are written here as independent literals.

#include "VKL_counter_query.h"
#include "verilated.h"
#include "../../common/verilator_harness.hpp"

#include <array>
#include <cstdint>
#include <cstdio>
#include <random>
#include <string>
#include <vector>

#ifndef N_STREAMS
#error "N_STREAMS: the leg's AAF inputs, from the Makefile"
#endif
#ifndef ACMP_SRC
#error "ACMP_SRC: the leg's STREAM_OUTPUT rows, from the Makefile"
#endif
#ifndef ACMP_SINKS
#error "ACMP_SINKS: the leg's STREAM_INPUT rows with the CRF input, from the Makefile"
#endif
#ifndef CRF_SNK_IDX
#error "CRF_SNK_IDX: the leg's CRF input index, from the Makefile"
#endif

namespace {

constexpr unsigned kStreams = N_STREAMS;
constexpr unsigned kOutputs = ACMP_SRC;
constexpr unsigned kSinks = ACMP_SINKS;
constexpr unsigned kCrfIdx = CRF_SNK_IDX;
constexpr bool kHasCrf = kSinks > kStreams;
static_assert(kCrfIdx == (kHasCrf ? kStreams : 0), "the leg's CRF index is not the builder's");
static_assert(kStreams <= 16 && kOutputs <= 16, "the read ports take a 4-bit index");

constexpr uint16_t kStreamInput = 0x0005;   //! IEEE 1722.1-2021 Table 7-4
constexpr uint16_t kStreamOutput = 0x0006;
constexpr uint16_t kAvbInterface = 0x0009;
constexpr uint16_t kClockDomain = 0x0024;
constexpr unsigned kMaskWord = 32;          //! the counters_valid quadlet
constexpr unsigned kWords = 64;             //! the word is six bits

//! The monitor column of each Table 7-157 quadlet 0..11. The monitor keeps
//! its own order (ML MU SI SM MR TU UF LT ET FRX TV TNV), the standard puts
//! TIMESTAMP_VALID and TIMESTAMP_NOT_VALID at quadlets 6 and 7.
constexpr std::array<unsigned, 12> kMonColumn = {0, 1, 2, 3, 4, 5, 10, 11, 6, 7, 8, 9};
//! The CRF tally of each quadlet, in KL_crf_rx's ten (lock, unlock, interrupted,
//! sequence, media reset, uncertain, format, late, early, frames); -1 is unclaimed.
constexpr std::array<int, 12> kCrfTally = {0, 1, 2, 3, 4, 5, -1, -1, 6, 7, 8, 9};

//! What the processor presents on one clock, the request apart.
struct Selector {
    uint16_t type = 0;
    uint16_t index = 0;
    uint8_t word = 0;
    bool operator==(const Selector& o) const { return type == o.type && index == o.index && word == o.word; }
};

//! The counters the datapath keeps, as the face reads them.
struct Counters {
    std::array<std::array<uint32_t, 12>, 16> monitor{};   //! [sink][monitor column]
    std::array<std::array<uint32_t, 5>, 16> talker{};     //! [output][Table 5.17 quadlet]
    std::array<uint32_t, 10> crf{};
    uint32_t link_up = 0;
    uint32_t link_down = 0;
    uint32_t gm_changed = 0;
    uint32_t locked = 0;
    uint32_t unlocked = 0;
};

//! The quadlet the standard's tables name for `s`.
uint32_t answer(const Selector& s, const Counters& v) {
    const unsigned w = s.word;
    if (s.type == kStreamInput && s.index < kStreams) {
        if (w < 12) return v.monitor[s.index][kMonColumn[w]];
        return w == kMaskWord ? 0x0FFFu : 0u;
    }
    if (kHasCrf && s.type == kStreamInput && s.index == kCrfIdx) {
        if (w < 12 && kCrfTally[w] >= 0) return v.crf[kCrfTally[w]];
        return w == kMaskWord ? 0x0F3Fu : 0u;
    }
    if (s.type == kStreamOutput && s.index < kOutputs) {
        if (w < 5) return v.talker[s.index][w];
        return w == kMaskWord ? 0x001Fu : 0u;
    }
    if (s.type == kAvbInterface && s.index == 0) {
        switch (w) {
            case 0: return v.link_up;
            case 1: return v.link_down;
            case 5: return v.gm_changed;
            case kMaskWord: return 0x0023u;
            default: return 0u;
        }
    }
    if (s.type == kClockDomain && s.index == 0) {
        switch (w) {
            case 0: return v.locked;
            case 1: return v.unlocked;
            case kMaskWord: return 0x0003u;
            default: return 0u;
        }
    }
    return 0u;
}

//! The read-port outputs the contract names for the registered selector.
unsigned monitor_sink(const Selector& s) {
    return (s.type == kStreamInput && s.index < kStreams) ? s.index : 0u;
}
unsigned monitor_column(const Selector& s) { return s.word < 12 ? kMonColumn[s.word] : 0u; }

//! One clock's outputs.
struct Outputs {
    uint32_t data = 0;
    bool wait = false;
    unsigned sink = 0;
    unsigned column = 0;
    uint16_t index = 0;
    bool operator==(const Outputs& o) const {
        return data == o.data && wait == o.wait && sink == o.sink && column == o.column && index == o.index;
    }
};

//! The face as its contract states it: the last three clocks' requests and
//! selectors, and the answer registered at the last edge.
class Reference {
 public:
    void reset() {
        past_ = {};
        data_ = 0;
    }
    Outputs outputs(bool req, const Selector& live) const {
        const Selector& copy = past_[0].sel;
        const bool steady = past_[0].req && past_[1].req && live == past_[0].sel &&
                            past_[0].sel == past_[1].sel && past_[1].sel == past_[2].sel;
        return {data_, req && !steady, monitor_sink(copy), monitor_column(copy), copy.index};
    }
    //! the edge: the answer of the copy, from this clock's counters, registers
    void clock(bool req, const Selector& live, const Counters& now) {
        data_ = answer(past_[0].sel, now);
        past_ = {Clock{req, live}, past_[0], past_[1]};
    }

 private:
    struct Clock {
        bool req = false;
        Selector sel{};
    };
    std::array<Clock, 3> past_{};   //! one, two and three clocks ago
    uint32_t data_ = 0;
};

//! A selector the bench can name.
Selector sel(uint16_t type, uint16_t index, unsigned word) {
    return {type, index, static_cast<uint8_t>(word)};
}

//! Every row the shape has, by family.
struct Rows {
    std::vector<Selector> inputs;
    std::vector<Selector> crf;
    std::vector<Selector> outputs;
    std::vector<Selector> avb;
    std::vector<Selector> ckd;
};

Rows rows() {
    Rows r;
    for (unsigned i = 0; i < kStreams; ++i) r.inputs.push_back(sel(kStreamInput, i, 0));
    if (kHasCrf) r.crf.push_back(sel(kStreamInput, kCrfIdx, 0));
    for (unsigned i = 0; i < kOutputs; ++i) r.outputs.push_back(sel(kStreamOutput, i, 0));
    r.avb.push_back(sel(kAvbInterface, 0, 0));
    r.ckd.push_back(sel(kClockDomain, 0, 0));
    return r;
}

//! Objects with no row: indices past each family's rows, and other types.
struct NoRows {
    std::vector<Selector> inputs;
    std::vector<Selector> outputs;
    std::vector<Selector> single;   //! AVB_INTERFACE and CLOCK_DOMAIN above index 0
    std::vector<Selector> types;    //! descriptor types the face does not answer
};

NoRows no_rows() {
    NoRows r;
    for (unsigned i = kStreams + (kHasCrf ? 1 : 0); i <= 16; ++i) r.inputs.push_back(sel(kStreamInput, i, 0));
    r.inputs.push_back(sel(kStreamInput, 0xFFFF, 0));
    for (unsigned i = kOutputs; i <= 16; ++i) r.outputs.push_back(sel(kStreamOutput, i, 0));
    r.outputs.push_back(sel(kStreamOutput, 0xFFFF, 0));
    for (uint16_t t : {kAvbInterface, kClockDomain})
        for (uint16_t i : {1, 2, 0xFFFF}) r.single.push_back(sel(t, i, 0));
    for (uint16_t t : {0x0000, 0x0001, 0x0004, 0x0007, 0x0025, 0xFFFF}) r.types.push_back(sel(t, 0, 0));
    return r;
}

class QueryBench {
 public:
    int execute();

 private:
    Outputs clock(bool req, const Selector& s);
    void reset();
    void randomise(std::mt19937& rng);
    uint32_t take(const Selector& s, long& clocks);
    long wrong_words(const std::vector<Selector>& objects);
    void read_ports_check(const Selector& s, const Outputs& got);
    void idle_after_reset();
    void rows_answer();
    void no_row_answers();
    void latency();
    void change_on_accept();
    void counter_age();
    void reset_mid_beat();
    void random_traffic();

    milan::tb::Model<VKL_counter_query> dut_;
    milan::tb::Checker check_{"counter_query"};
    Reference ref_;
    Counters now_;
    long clocks_ = 0;
    long mismatches_ = 0;     //! clocks whose outputs differ from the reference's
    long wrong_sink_ = 0;     //! A3 tallies, kept while beats are taken
    long wrong_column_ = 0;
    long wrong_index_ = 0;
};

//! One clock: the selector and the counters are driven, the read ports are
//! served from the face's own outputs, the outputs are read and compared
//! before the rising edge, and the reference takes the same edge.
Outputs QueryBench::clock(bool req, const Selector& s) {
    dut_->pp_ctr_req_w = req;
    dut_->pp_ctr_desc_type_w = s.type;
    dut_->pp_ctr_desc_index_w = s.index;
    dut_->pp_ctr_word_w = s.word;
    dut_->ctr_linkup_r = now_.link_up;
    dut_->ctr_linkdn_r = now_.link_down;
    dut_->ctr_gmchg_r = now_.gm_changed;
    dut_->ctr_mlock_r = now_.locked;
    dut_->ctr_munlock_r = now_.unlocked;
    dut_->crf_lockcnt_w = now_.crf[0];
    dut_->crf_unlockcnt_w = now_.crf[1];
    dut_->crf_intrcnt_w = now_.crf[2];
    dut_->crf_seqerr_w = now_.crf[3];
    dut_->crf_mrcnt_w = now_.crf[4];
    dut_->crf_tucnt_w = now_.crf[5];
    dut_->crf_fmterr_w = now_.crf[6];
    dut_->crf_latecnt_w = now_.crf[7];
    dut_->crf_earlycnt_w = now_.crf[8];
    dut_->crf_pducnt_w = now_.crf[9];
    dut_->eval();
    const unsigned sink = dut_->aecp_diag_idx_w & 0xFu;
    const unsigned column = dut_->mon_diag_col_o & 0xFu;
    dut_->mon_diag_q_w = column < 12 ? now_.monitor[sink][column] : 0xC0DE0000u | column;
    const unsigned output = dut_->ctrq_index_o & 0xFu;
    for (unsigned k = 0; k < 5; ++k) dut_->tkdiag_cnt_w[k] = now_.talker[output][k];
    dut_->eval();
    const Outputs got{dut_->pp_ctr_data_w, dut_->pp_ctr_wait_w != 0, sink, column,
                      static_cast<uint16_t>(dut_->ctrq_index_o)};
    if (!(got == ref_.outputs(req, s))) ++mismatches_;
    dut_->axis_clk = 1;
    dut_->eval();
    dut_->axis_clk = 0;
    dut_->eval();
    ref_.clock(req, s, now_);
    ++clocks_;
    return got;
}

//! Two clocks in reset with a request held, which it must not serve. The
//! reset is asynchronous, so the reference is cleared before each clock's
//! outputs are compared as well as after its edge.
void QueryBench::reset() {
    dut_->axis_resetn = 0;
    for (int i = 0; i < 2; ++i) {
        ref_.reset();
        clock(true, sel(kAvbInterface, 0, 0));
        ref_.reset();
    }
    dut_->axis_resetn = 1;
}

//! Every counter a new random value.
void QueryBench::randomise(std::mt19937& rng) {
    for (auto& sink : now_.monitor)
        for (auto& c : sink) c = rng();
    for (auto& output : now_.talker)
        for (auto& c : output) c = rng();
    for (auto& c : now_.crf) c = rng();
    now_.link_up = rng();
    now_.link_down = rng();
    now_.gm_changed = rng();
    now_.locked = rng();
    now_.unlocked = rng();
}

//! Holds `s` with the request until a clock takes it (wait low), at most 16
//! clocks; `clocks` is the 1-based clock it was taken on, 0 if none was.
//! The read ports are graded on the clock it is taken.
uint32_t QueryBench::take(const Selector& s, long& clocks) {
    for (long c = 1; c <= 16; ++c) {
        const Outputs got = clock(true, s);
        if (!got.wait) {
            clocks = c;
            read_ports_check(s, got);
            return got.data;
        }
    }
    clocks = 0;
    return 0xFFFFFFFFu;
}

//! A3: the read-port outputs once `s` is the registered selector.
void QueryBench::read_ports_check(const Selector& s, const Outputs& got) {
    if (got.sink != monitor_sink(s)) ++wrong_sink_;
    if (got.column != monitor_column(s)) ++wrong_column_;
    if (got.index != s.index) ++wrong_index_;
}

//! How many (object, word) pairs of `objects` answer other than the table.
long QueryBench::wrong_words(const std::vector<Selector>& objects) {
    long wrong = 0;
    for (Selector s : objects) {
        for (unsigned w = 0; w < kWords; ++w) {
            s.word = static_cast<uint8_t>(w);
            long clocks = 0;
            if (take(s, clocks) != answer(s, now_) || clocks == 0) ++wrong;
        }
    }
    return wrong;
}

//! A0: quiet after a reset.
void QueryBench::idle_after_reset() {
    reset();
    long busy = 0;
    for (int c = 0; c < 8; ++c) {
        const Outputs got = clock(false, sel(0, 0, 0));
        if (got.wait || got.data != 0) ++busy;
    }
    check_.dec("A0 after a reset with no request, wait is low and the answer is zero", busy, 0);
}

//! A1: every row, every word.
void QueryBench::rows_answer() {
    const Rows r = rows();
    check_.dec("A1 every STREAM_INPUT row answers its monitor counters in the standard's order, under mask 0xFFF",
               wrong_words(r.inputs), 0);
    check_.dec("A1 the CRF input, where the shape has one, answers its ten tallies under mask 0xF3F",
               wrong_words(r.crf), 0);
    check_.dec("A1 every STREAM_OUTPUT row answers its five Table 5.17 counters under mask 0x1F",
               wrong_words(r.outputs), 0);
    check_.dec("A1 AVB_INTERFACE 0 answers LINK_UP, LINK_DOWN and GPTP_GM_CHANGED under mask 0x23",
               wrong_words(r.avb), 0);
    check_.dec("A1 CLOCK_DOMAIN 0 answers LOCKED and UNLOCKED under mask 0x3", wrong_words(r.ckd), 0);
}

//! A2: every object with no row, every word, zero.
void QueryBench::no_row_answers() {
    const NoRows r = no_rows();
    check_.dec("A2 a STREAM_INPUT index with no row answers zero data under an empty mask",
               wrong_words(r.inputs), 0);
    check_.dec("A2 a STREAM_OUTPUT index with no row answers zero data under an empty mask",
               wrong_words(r.outputs), 0);
    check_.dec("A2 AVB_INTERFACE and CLOCK_DOMAIN above index 0 answer zero data under an empty mask",
               wrong_words(r.single), 0);
    check_.dec("A2 any other descriptor type answers zero data under an empty mask", wrong_words(r.types), 0);
    check_.dec("A3 the monitor's sink is the STREAM_INPUT index, and 0 for any other row", wrong_sink_, 0);
    check_.dec("A3 the monitor's column follows the standard's quadlet order", wrong_column_, 0);
    check_.dec("A3 the talker diagnostics read the selector's index", wrong_index_, 0);
}

//! A4: the clock a beat is taken on.
void QueryBench::latency() {
    long fresh = 0;
    take(sel(kAvbInterface, 0, 0), fresh);
    take(sel(kClockDomain, 0, 1), fresh);
    check_.dec("A4 a new selector held with the request is taken on the fourth clock", fresh, 4);
    clock(false, sel(kClockDomain, 0, 1));
    long gap = 0;
    take(sel(kClockDomain, 0, 1), gap);
    check_.dec("A4 after a one-clock gap in the request, the same selector is taken on the third clock", gap, 3);
}

//! A5: the processor moves its selector on the edge that takes a beat.
void QueryBench::change_on_accept() {
    const Selector from = sel(kAvbInterface, 0, 0);
    const Selector to[3] = {sel(kAvbInterface, 0, 1), sel(kStreamOutput, 0, 0), sel(kClockDomain, 0, 0)};
    long not_raised = 0;
    long wrong = 0;
    for (const Selector& next : to) {
        long clocks = 0;
        take(from, clocks);
        take(from, clocks);   //! a second beat, so the change meets a steady selector
        if (!clock(true, next).wait) ++not_raised;
        const uint32_t data = take(next, clocks);
        if (data != answer(next, now_) || clocks != 3) ++wrong;
    }
    check_.dec("A5 a selector change on the accepting edge raises wait on the clock it appears", not_raised, 0);
    check_.dec("A5 and its beat is taken on the fourth clock with the new selector's answer", wrong, 0);
}

//! A6: a counter moves on the clock its quadlet is read.
void QueryBench::counter_age() {
    const Selector s = sel(kAvbInterface, 0, 0);
    long clocks = 0;
    take(s, clocks);
    const uint32_t before = now_.link_up;
    now_.link_up = before ^ 0x5A5A5A5Au;
    const Outputs moved = clock(true, s);
    const Outputs next = clock(true, s);
    check_.that("A6 the answer is the counter's value on the clock before it is read",
                !moved.wait && moved.data == before && !next.wait && next.data == now_.link_up);
}

//! A7: a reset on the third clock of a beat.
void QueryBench::reset_mid_beat() {
    long clocks = 0;
    take(sel(kStreamOutput, 0, 0), clocks);
    const Selector s = sel(kAvbInterface, 0, 1);
    clock(true, s);
    clock(true, s);
    dut_->axis_resetn = 0;
    ref_.reset();
    const Outputs held = clock(true, s);
    ref_.reset();
    dut_->axis_resetn = 1;
    check_.that("A7 a reset during a beat clears the answer", held.wait && held.data == 0);
    const uint32_t data = take(s, clocks);
    check_.that("A7 and restarts the beat: it is taken on the fourth clock after the reset",
                clocks == 4 && data == answer(s, now_));
}

//! R1: a processor that walks rows and holes, drops its request, and meets
//! counters that move and resets, graded beat by beat against the contract.
void QueryBench::random_traffic() {
    std::mt19937 rng(0x6371);
    const Rows r = rows();
    const NoRows holes = no_rows();
    std::vector<Selector> pool;
    for (const auto* family : {&r.inputs, &r.crf, &r.outputs, &r.avb, &r.ckd, &holes.inputs, &holes.types})
        pool.insert(pool.end(), family->begin(), family->end());
    std::array<Selector, 4> seen{};     //! the selector on this clock and the three before
    std::array<bool, 3> asked{};        //! the request on this clock and the two before
    Counters before = now_;
    long wrong = 0;
    long early = 0;
    long late = 0;
    Selector s = pool[0];
    for (long c = 0; c < 60000; ++c) {
        if (c % 6007 == 6006) {
            reset();
            seen = {};
            asked = {};
            continue;
        }
        if (rng() % 5 == 0) {
            s = pool[rng() % pool.size()];
            s.word = static_cast<uint8_t>(rng() % 4 == 0 ? kMaskWord : rng() % 12);
        }
        const bool req = rng() % 8 != 0;
        before = now_;
        if (rng() % 3 == 0) randomise(rng);
        seen = {s, seen[0], seen[1], seen[2]};
        asked = {req, asked[0], asked[1]};
        const bool due = asked[0] && asked[1] && asked[2] && seen[0] == seen[1] && seen[1] == seen[2] &&
                         seen[2] == seen[3];
        const Outputs got = clock(req, s);
        if (req && !got.wait && got.data != answer(s, before)) ++wrong;
        if (req && !got.wait && !due) ++early;
        if (due && got.wait) ++late;
    }
    check_.dec("R1 random: every beat taken carries its answer, from the counters one clock earlier", wrong, 0);
    check_.dec("R1 random: no beat is taken before three clocks of request and four of one selector", early, 0);
    check_.dec("R1 random: no beat is held once it has had them", late, 0);
}

int QueryBench::execute() {
    std::printf("== KL_counter_query: %u AAF inputs, %s, %u outputs ==\n", kStreams,
                kHasCrf ? "a CRF input" : "no CRF input", kOutputs);
    std::mt19937 rng(0x7175);
    randomise(rng);
    dut_->axis_clk = 0;
    idle_after_reset();
    rows_answer();
    no_row_answers();
    latency();
    change_on_accept();
    counter_age();
    reset_mid_beat();
    random_traffic();
    std::printf("  [i]    %ld clocks compared with the reference\n", clocks_);
    check_.dec("R0 on every clock of every case, every output equals the reference's", mismatches_, 0);
    return check_.report();
}

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    QueryBench bench;
    return bench.execute();
}
