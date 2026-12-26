// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_stream_query self-checking harness: the GET_STREAM_INFO, GET_AVB_INFO
// and GET_AS_PATH answer face of milan_datapath (Milan v1.2 5.4.2.10,
// 5.4.2.23, 5.4.2.24), and its SET_STREAM_FORMAT verdict, driven at its own
// ports through tb_stream_query.sv.
//
// The bench plays the processor (a request {kind, type, index, selector,
// ordinal}, the proposed format, and req) and every net of the datapath the
// face reads: the processor's binding and SRP views, the stored formats, the
// two audio maps, the map restore's run level, the presentation offsets, the
// MAAP block, the gPTP values and the selected owner's path. Its reference
// is written from the face's contract as the module states it:
//   - kind 0 answers Milan Tables 5.9 and 5.11 (flags) and each selector's
//     field, selector 15 the verdict: bit 0 a format this row can serve,
//     bit 1 every channel its audio maps use survives;
//   - kind 1 answers from a snapshot taken at a fresh selector-0 request,
//     kind 2 from a snapshot of the path taken at a fresh count request;
//   - wait is low on a clock exactly when the request is high on it and the
//     two clocks before and the request is the same on it and the three
//     clocks before, except that the verdict also waits while the map
//     restore runs;
//   - the data is the answer of the request of two clocks before, from the
//     nets of the clock before; a reset clears it and both snapshots;
//   - the verdict reads each input stream's need from a rolling scan of the
//     input map, one key a clock, published when the scan wraps.
// The input-side reads take the live index's low bits and the outputs'
// destination address the live index's low nibble, as the module does; on a
// beat that is taken the live and registered requests are the same. The one
// read past its array, the input needs at an index of N_STREAMS or more (the
// lint waiver's), takes the index's low bits as Verilator truncates it, and
// zero past the array; the verdict never uses it on a beat that is taken.
//
// Graded, each by its own labelled checks:
//   A0  after a reset with no request, wait is low and the answer is zero
//   A1  every row the shape has answers every kind-0 selector as stated, and
//       after a reset its own direction's declared format
//   A2  objects with no row, and unlisted selectors, answer zero (the
//       verdict judges nothing supported)
//   A3  GET_AVB_INFO serves its snapshot: taken at a fresh selector 0 only
//   A4  GET_AS_PATH serves its snapshot: taken at a fresh count request only
//   A5  a new request held is taken on the fourth clock; after a one-clock
//       gap in the request, on the third
//   A6  a request change on the accepting edge, in any of its five fields,
//       raises wait on the clock it appears; its beat is the fourth clock's
//   A7  the verdict: the input family, an output's own count, the CRF rows'
//       own formats, each row's own base, each direction's own declaration,
//       and the channels the maps use
//   A8  a change of the input map's last key reaches the verdict within one
//       scan, a capture map change on the next clock
//   A9  the verdict waits out the map restore; nothing else does
//   A10 a reset during a beat clears the answer and both snapshots
//   R1  random requests, views, proposals, restores and resets: every beat
//       taken carries its answer, none is taken early, none is held late
//   R0  on every clock of every case, every output equals the reference's
//
// The shape comes from the Makefile's leg. The descriptor types, the flag
// positions and the formats are written here as independent literals.

#include "Vtb_stream_query.h"
#include "verilated.h"
#include "../../common/verilator_harness.hpp"

#include <array>
#include <cstdint>
#include <cstdio>
#include <random>
#include <type_traits>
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
#ifndef MAP_KEYS
#error "MAP_KEYS: the leg's input map keys, from the Makefile"
#endif

namespace {

constexpr unsigned kStreams = N_STREAMS;
constexpr unsigned kOutputs = ACMP_SRC;
constexpr unsigned kSinks = ACMP_SINKS;
constexpr unsigned kCrfIn = CRF_SNK_IDX;
constexpr unsigned kCrfOut = N_STREAMS;      //! the CRF output's talker_unique_id
constexpr unsigned kKeys = MAP_KEYS;
constexpr bool kHasCrfIn = kSinks > kStreams;
constexpr bool kHasCrfOut = kOutputs > kStreams;
constexpr unsigned kSlots = 7;               //! path entries after the head
static_assert(kCrfIn == (kHasCrfIn ? kStreams : 0), "the leg's CRF index is not the builder's");
static_assert(kSinks <= 16 && kOutputs <= 16, "the offsets port holds 16 rows");

constexpr unsigned clog2(unsigned n) {
    unsigned w = 0;
    while ((1u << w) < n) ++w;
    return w;
}
//! the width of the input-side read index, clamped to one bit
constexpr unsigned kSinkBits = kSinks > 1 ? clog2(kSinks) : 1;
//! the bits of it the input needs' index keeps: one need per AAF input
constexpr unsigned kNeedMask = (1u << (kStreams > 1 ? clog2(kStreams) : 1)) - 1;

constexpr uint16_t kStreamInput = 0x0005;    //! IEEE 1722.1-2021 Table 7-4
constexpr uint16_t kStreamOutput = 0x0006;
constexpr uint64_t kInputBase = 0x0205022002006000ull;    //! tb_stream_query.sv's FMT_IN_BASE_P
constexpr uint64_t kOutputBase = 0x0205021802006000ull;   //! its FMT_OUT_BASE_P
constexpr uint64_t kCrfFmt = 0x041060010000BB80ull;    //! its CRF_FMT_P
constexpr uint64_t kCrfOutFmt = 0x041060010000BB81ull; //! its CRF_OUT_FMT_P
constexpr std::array<unsigned, 5> kFamily = {1, 2, 4, 6, 8};   //! Milan 6.2's 48 kHz channel family

//! The format fields the verdict reads: channels_per_frame and the ut bit.
constexpr unsigned kChShift = 22;
constexpr uint64_t kChMask = 0x3FFull << kChShift;
constexpr uint64_t kUtBit = 1ull << 52;

uint64_t with_channels(uint64_t fmt, unsigned ch) {
    return (fmt & ~kChMask) | (static_cast<uint64_t>(ch & 0x3FF) << kChShift);
}
unsigned channels(uint64_t fmt) { return static_cast<unsigned>((fmt & kChMask) >> kChShift); }

//! Input row r's declared format, as tb_stream_query.sv builds it.
uint64_t input_format(unsigned r) {
    return with_channels(kInputBase ^ (static_cast<uint64_t>(r & 0xFF) << 40), kFamily[r % 5]);
}
//! Output row r's: another base and another channel count than input r's.
uint64_t output_format(unsigned r) {
    return with_channels(kOutputBase ^ (static_cast<uint64_t>(r & 0xFF) << 40), kFamily[(r + 2) % 5]);
}

//! Milan Tables 5.9 and 5.11 flags, by the bit each occupies in the word.
constexpr uint32_t kFormatValid = 1u << 31;
constexpr uint32_t kIdValid = 1u << 30;
constexpr uint32_t kAccLatValid = 1u << 29;
constexpr uint32_t kDestMacValid = 1u << 28;
constexpr uint32_t kFailureValid = 1u << 27;
constexpr uint32_t kBound = 1u << 26;
constexpr uint32_t kVlanValid = 1u << 25;
constexpr uint32_t kRegisteringFailed = 1u << 6;
constexpr uint32_t kStopped = 1u << 3;       //! Milan Table 5.9 bit 28
constexpr uint32_t kSavedState = 1u << 2;
constexpr uint32_t kFastConnect = 1u << 1;

//! What the processor presents on one clock, the request level apart.
struct Request {
    unsigned kind = 0;
    uint16_t type = 0;
    uint16_t index = 0;
    unsigned sel = 0;
    unsigned ord = 0;
    bool operator==(const Request& o) const {
        return kind == o.kind && type == o.type && index == o.index && sel == o.sel && ord == o.ord;
    }
};

Request info(uint16_t type, uint16_t index, unsigned sel) { return {0, type, index, sel, 0}; }
Request avb(unsigned sel, unsigned ord = 0) { return {1, 0x0009, 0, sel, ord}; }
Request path(unsigned sel, unsigned ord = 0) { return {2, 0x0009, 0, sel, ord}; }

//! The path the selected owner publishes.
struct Path {
    uint64_t head = 0;
    unsigned count = 0;
    std::array<uint64_t, kSlots> tail{};
};

//! Every net of the datapath the face reads, and the proposal.
struct View {
    std::array<bool, 16> bound{}, started{}, fmt_in_v{};
    std::array<uint64_t, 16> bound_sid{}, bound_dmac{}, fmt_in{};
    std::array<unsigned, 16> bound_vlan{}, tk_reg{};
    std::array<uint32_t, 16> acc_lat{};
    std::array<bool, 16> declaring{}, fmt_out_v{};
    std::array<uint64_t, 16> src_sid{}, fail_bridge{}, fmt_out{};
    std::array<unsigned, 16> lstn_reg{}, tk_decl{}, fail_code{};
    unsigned prio = 0;
    unsigned vid = 0;
    std::array<uint8_t, 64> in_map{};                //! [key] {en, src, stream[2:0], channel[2:0]}
    std::array<std::array<bool, 8>, 16> out_map{};   //! [stream][channel] enabled
    bool restore = false;
    std::array<uint32_t, 16> offset{};
    uint32_t crf_offset = 0;
    uint64_t maap = 0;
    bool maap_valid = false;
    uint64_t gm = 0;
    uint32_t pdelay = 0;
    unsigned domain = 0;
    bool as_capable = false;
    bool link = false;
    Path live_path;
    uint64_t proposal = 0;
};

//! The GET_AVB_INFO values a fresh selector 0 snapshots.
struct AvbSnapshot {
    uint64_t gm = 0;
    uint32_t pdelay = 0;
    unsigned domain = 0;
    unsigned prio = 0;
    unsigned vid = 0;
    bool link = false;
    bool as_capable = false;
};

//! One input stream's need: the highest channel any enabled map entry of
//! it reads, plus one; 0 when none does.
unsigned output_need(const View& v, unsigned stream) {
    unsigned need = 0;
    if (stream >= kStreams) return 0;
    for (unsigned c = 0; c < 8; ++c)
        if (v.out_map[stream][c]) need = c + 1;
    return need;
}

//! The shared state a request is answered from.
struct State {
    AvbSnapshot avb;
    Path path;
    std::array<unsigned, 16> need_in{};   //! the last published scan
};

//! The row a request names, per direction.
struct Row {
    bool in = false;
    bool out = false;
    bool crf = false;
    unsigned in_row = 0;    //! the live index's low bits, as the module reads them
};

Row row_of(const Request& c, uint16_t live_index) {
    Row r;
    r.in = c.type == kStreamInput && c.index < kSinks;
    r.out = c.type == kStreamOutput && c.index < kOutputs;
    r.crf = (r.in && kHasCrfIn && c.index == kCrfIn) || (r.out && c.index == kCrfOut);
    r.in_row = live_index & ((1u << kSinkBits) - 1);
    return r;
}

//! A lookup past the shape's rows reads zero.
template <typename T>
T at(const std::array<T, 16>& a, unsigned i, unsigned rows) { return i < rows ? a[i] : T{}; }

uint64_t declared(const Request& c, const Row& r) {
    if (r.in) return c.index < kStreams ? input_format(c.index) : 0;
    if (r.out) return c.index < kStreams ? output_format(c.index) : 0;
    return 0;
}

uint32_t verdict(const Request& c, const Row& r, const View& v, const State& s) {
    const uint64_t p = v.proposal;
    const uint64_t decl = declared(c, r);
    const uint64_t fixed = ~(kChMask | kUtBit);
    const bool base_ok = (p & fixed) == (decl & fixed) && !(p & kUtBit);
    bool family = false;
    for (unsigned ch : kFamily) family |= channels(p) == ch;
    bool supported = false;
    if (r.crf) supported = p == (r.out ? kCrfOutFmt : kCrfFmt);
    else if (r.in) supported = base_ok && family;
    else if (r.out) supported = base_ok && channels(p) == channels(decl);
    unsigned need = 0;
    if (!r.crf && r.in) need = at(s.need_in, r.in_row & kNeedMask, kStreams);
    if (!r.crf && !r.in && r.out) need = output_need(v, c.index);
    const bool survives = need <= channels(p);
    return (survives ? 2u : 0u) | (supported ? 1u : 0u);
}

uint32_t input_flags(const View& v, const Row& r) {
    const unsigned i = r.in_row;
    const bool bound = at(v.bound, i, kSinks);
    const bool settled = bound && at(v.bound_sid, i, kSinks) != 0;
    const unsigned reg = at(v.tk_reg, i, kSinks);
    uint32_t f = kFormatValid;
    if (settled) f |= kIdValid | kDestMacValid | kVlanValid;
    if (reg != 0) f |= kAccLatValid;
    if (reg == 2) f |= kFailureValid | kRegisteringFailed;
    if (bound) f |= kBound | kSavedState | kFastConnect;
    if (bound && !at(v.started, i, kSinks)) f |= kStopped;
    return f;
}

uint32_t output_flags(const View& v, unsigned o) {
    const bool decl = v.declaring[o];
    uint32_t f = kFormatValid | kAccLatValid;
    if (decl) f |= kIdValid | kDestMacValid | kVlanValid;
    if (v.tk_decl[o] == 2) f |= kFailureValid;
    if (decl && v.lstn_reg[o] == 1) f |= kRegisteringFailed;
    return f;
}

//! GET_STREAM_INFO's word for selector c.sel.
uint64_t stream_info(const Request& c, uint16_t live_index, const View& v, const State& s) {
    const Row r = row_of(c, live_index);
    const unsigned i = r.in_row;
    const unsigned o = c.index;
    const bool settled = r.in && at(v.bound, i, kSinks) && at(v.bound_sid, i, kSinks) != 0;
    const bool reging = r.in && at(v.tk_reg, i, kSinks) != 0;
    const bool decl = r.out && v.declaring[o];
    const bool ofail = r.out && v.tk_decl[o] == 2;
    const uint32_t ex = r.in ? (reging ? 1u : 0u) : (decl && v.lstn_reg[o] != 0) ? 1u : 0u;
    switch (c.sel) {
        case 0: return r.in ? input_flags(v, r) : r.out ? output_flags(v, o) : 0;
        case 1:
            if (r.in) return r.crf ? kCrfFmt : at(v.fmt_in_v, i, kSinks) ? at(v.fmt_in, i, kSinks) : declared(c, r);
            if (r.out) return r.crf ? kCrfOutFmt : v.fmt_out_v[o] ? v.fmt_out[o] : declared(c, r);
            return 0;
        case 2: return r.in ? at(v.bound_sid, i, kSinks) : decl ? v.src_sid[o] : 0;
        case 3:
            if (r.in) return reging ? at(v.acc_lat, i, kSinks) : 0;
            if (r.out) return (kHasCrfOut && o == kCrfOut) ? v.crf_offset : v.offset[o];
            return 0;
        case 4:
            if (settled) return at(v.bound_dmac, i, kSinks) << 16;
            if (decl) {
                const uint64_t da = v.maap_valid ? (v.maap + (live_index & 0xF)) & 0xFFFFFFFFFFFFull : 0;
                return (da << 16) | (static_cast<uint64_t>(ofail ? v.fail_code[o] : 0) << 8);
            }
            return 0;
        case 5: return ofail ? v.fail_bridge[o] : 0;
        case 6: {
            const uint64_t vlan = settled ? at(v.bound_vlan, i, kSinks) : decl ? v.vid : 0;
            return (vlan << 48) | ex;
        }
        case 15: return verdict(c, r, v, s);
        default: return 0;
    }
}

//! GET_AVB_INFO's word, from the snapshot.
uint64_t avb_info(const Request& c, const AvbSnapshot& a) {
    switch (c.sel) {
        case 0: return a.gm;
        case 1: {
            const uint64_t flags = 0x10u | (a.link ? 0u : 0x08u) | 0x04u | 0x02u | (a.as_capable ? 1u : 0u);
            return (static_cast<uint64_t>(a.pdelay) << 32) | (static_cast<uint64_t>(a.domain) << 24) |
                   (flags << 16) | 1u;   //! one MSRP mapping: class A
        }
        case 8: return c.ord == 0 ? (6ull << 24) | (static_cast<uint64_t>(a.prio) << 16) | a.vid : 0;
        default: return 0;
    }
}

//! GET_AS_PATH's word, from the snapshot.
uint64_t as_path(const Request& c, const Path& p) {
    if (c.sel == 0) return p.count;
    if (c.sel != 8 || c.ord >= p.count) return 0;
    if (c.ord == 0) return p.head;
    return c.ord <= kSlots ? p.tail[c.ord - 1] : 0;
}

uint64_t answer(const Request& c, uint16_t live_index, const View& v, const State& s) {
    if (c.kind == 0) return stream_info(c, live_index, v, s);
    if (c.kind == 1) return avb_info(c, s.avb);
    return as_path(c, s.path);
}

//! One clock's outputs.
struct Outputs {
    uint64_t data = 0;
    bool wait = false;
    bool operator==(const Outputs& o) const { return data == o.data && wait == o.wait; }
};

bool judged(const Request& r) { return r.kind == 0 && r.sel == 15; }

//! The face as its contract states it: the last three clocks' requests,
//! the answer registered at the last edge, the snapshots and the scan.
class Reference {
 public:
    void reset() {
        past_ = {};
        data_ = 0;
        state_ = {};
        cursor_ = 0;
        acc_ = {};
    }
    Outputs outputs(bool req, const Request& live, const View& v) const {
        const bool steady = past_[0].req && past_[1].req && live == past_[0].request &&
                            past_[0].request == past_[1].request && past_[1].request == past_[2].request;
        return {data_, req && (!steady || (v.restore && judged(live)))};
    }
    //! the answer the live request would register at this edge
    uint64_t expect(const Request& live, const View& v) const { return answer(live, live.index, v, state_); }
    void clock(bool req, const Request& live, const View& v) {
        data_ = answer(past_[0].request, live.index, v, state_);
        const bool fresh = req && !past_[0].req;
        if (fresh && live.kind == 1 && live.sel == 0)
            state_.avb = {v.gm, v.pdelay, v.domain, v.prio, v.vid, v.link, v.as_capable};
        if (fresh && live.kind == 2 && live.sel == 0) state_.path = v.live_path;
        scan(v);
        past_ = {Clock{req, live}, past_[0], past_[1]};
    }

 private:
    //! one key of the input map a clock; the needs are published at the wrap
    void scan(const View& v) {
        const uint8_t e = v.in_map[cursor_];
        std::array<unsigned, 16> next = acc_;
        for (unsigned s = 0; s < kStreams; ++s)
            if ((e & 0x80) && !(e & 0x40) && ((e >> 3) & 7) == s && (e & 7) + 1u > acc_[s]) next[s] = (e & 7) + 1u;
        if (cursor_ == kKeys - 1) {
            cursor_ = 0;
            state_.need_in = next;
            acc_ = {};
        } else {
            ++cursor_;
            acc_ = next;
        }
    }
    struct Clock {
        bool req = false;
        Request request{};
    };
    std::array<Clock, 3> past_{};   //! one, two and three clocks ago
    uint64_t data_ = 0;
    State state_{};
    unsigned cursor_ = 0;
    std::array<unsigned, 16> acc_{};
};

//! Writes `width` bits of `value` at `lsb` of a port, scalar or wide.
template <typename T>
void put(T& port, unsigned lsb, unsigned width, uint64_t value) {
    if constexpr (std::is_integral_v<T>) {
        const uint64_t mask = width >= 64 ? ~0ull : (1ull << width) - 1;
        const uint64_t was = static_cast<uint64_t>(port);
        port = static_cast<T>((was & ~(mask << lsb)) | ((value & mask) << lsb));
    } else {
        for (unsigned b = 0; b < width; ++b) {
            const unsigned bit = lsb + b;
            const uint32_t m = 1u << (bit % 32);
            if ((value >> b) & 1u) port[bit / 32] |= m;
            else port[bit / 32] &= ~m;
        }
    }
}

//! Every row the shape has, by family, at one selector.
struct Rows {
    std::vector<uint16_t> inputs;
    std::vector<uint16_t> outputs;
};

Rows rows() {
    Rows r;
    for (unsigned i = 0; i < kStreams; ++i) r.inputs.push_back(static_cast<uint16_t>(i));
    for (unsigned i = 0; i < kStreams && i < kOutputs; ++i) r.outputs.push_back(static_cast<uint16_t>(i));
    return r;
}

class StreamBench {
 public:
    int execute();

 private:
    void drive(bool req, const Request& r);
    Outputs clock(bool req, const Request& r);
    void reset();
    void settle();
    uint64_t any_proposal(std::mt19937& rng);
    void randomise(std::mt19937& rng);
    uint64_t take(const Request& r, long& clocks);
    uint64_t ask(const Request& r);
    long wrong_selectors(uint16_t type, const std::vector<uint16_t>& indices);
    void idle_after_reset();
    void rows_answer();
    void directions_apart();
    void no_row_answers();
    void avb_snapshot();
    void path_snapshot();
    void latency();
    void change_on_accept();
    void verdict_formats();
    void verdict_needs();
    void scan_reach();
    void restore_hold();
    void reset_mid_beat();
    void random_traffic();

    milan::tb::Model<Vtb_stream_query> dut_;
    milan::tb::Checker check_{"stream_query"};
    Reference ref_;
    View v_;
    long clocks_ = 0;
    long mismatches_ = 0;   //! clocks whose outputs differ from the reference's
};

//! Every input of the face from the bench's view and request.
void StreamBench::drive(bool req, const Request& r) {
    auto& d = *dut_;
    d.pp_gsi_req_w = req;
    d.pp_gsi_kind_w = r.kind;
    d.pp_gsi_desc_type_w = r.type;
    d.pp_gsi_desc_index_w = r.index;
    d.pp_gsi_sel_w = r.sel;
    d.pp_gsi_ord_w = r.ord;
    d.pp_gsi_prop_fmt_w = v_.proposal;
    for (unsigned s = 0; s < kSinks; ++s) {
        put(d.pp_cd_acmp_bound_w, s, 1, v_.bound[s]);
        put(d.pp_cd_acmp_bound_sid_w, 64 * s, 64, v_.bound_sid[s]);
        put(d.pp_cd_acmp_bound_dmac_w, 48 * s, 48, v_.bound_dmac[s]);
        put(d.pp_cd_acmp_bound_vlan_w, 12 * s, 12, v_.bound_vlan[s]);
        put(d.pp_cd_srp_tk_reg_state_w, 2 * s, 2, v_.tk_reg[s]);
        put(d.pp_cd_srp_acc_latency_w, 32 * s, 32, v_.acc_lat[s]);
        put(d.pp_aecp_strm_started_w, s, 1, v_.started[s]);
        put(d.pp_aecp_fmt_in_w, 64 * s, 64, v_.fmt_in[s]);
        put(d.pp_aecp_fmt_in_v_w, s, 1, v_.fmt_in_v[s]);
    }
    for (unsigned o = 0; o < kOutputs; ++o) {
        put(d.pp_cd_acmp_declaring_w, o, 1, v_.declaring[o]);
        put(d.pp_cd_src_stream_id_w, 64 * o, 64, v_.src_sid[o]);
        put(d.pp_cd_srp_lstn_reg_state_w, 2 * o, 2, v_.lstn_reg[o]);
        put(d.pp_cd_srp_tk_decl_state_w, 2 * o, 2, v_.tk_decl[o]);
        put(d.pp_cd_srp_src_fail_code_w, 8 * o, 8, v_.fail_code[o]);
        put(d.pp_cd_srp_src_fail_bridge_w, 64 * o, 64, v_.fail_bridge[o]);
        put(d.pp_aecp_fmt_out_w, 64 * o, 64, v_.fmt_out[o]);
        put(d.pp_aecp_fmt_out_v_w, o, 1, v_.fmt_out_v[o]);
    }
    d.pp_cd_srp_class_a_prio_w = v_.prio;
    d.pp_cd_srp_class_a_vid_w = v_.vid;
    for (unsigned k = 0; k < kKeys; ++k) put(d.amap_in_store_r, 8 * k, 8, v_.in_map[k]);
    for (unsigned s = 0; s < kStreams; ++s)
        for (unsigned c = 0; c < 8; ++c) put(d.cmap_flat_w, (s * 8 + c) * 13, 13, v_.out_map[s][c] ? 0x1000u : 0u);
    d.amr_rs_run_w = v_.restore;
    for (unsigned o = 0; o < 16; ++o) put(d.aecp_pres_offset, 32 * o, 32, v_.offset[o]);
    d.pres_crf_rb_ns_w = v_.crf_offset;
    d.maap_addr = v_.maap;
    d.maap_addr_valid = v_.maap_valid;
    d.cfg_adp_gptp_gm = v_.gm;
    d.eff_gptp_pdelay_w = v_.pdelay;
    d.cfg_adp_gptp_domain = v_.domain;
    d.clkv_as_cap_w = v_.as_capable;
    d.eff_link_w = v_.link;
    d.asp_live_head_w = v_.live_path.head;
    d.asp_live_count_w = v_.live_path.count;
    for (unsigned k = 0; k < kSlots; ++k) put(d.asp_live_path_w, 64 * k, 64, v_.live_path.tail[k]);
}

//! One clock: the inputs are driven, the outputs read and compared before
//! the rising edge, and the reference takes the same edge.
Outputs StreamBench::clock(bool req, const Request& r) {
    drive(req, r);
    dut_->eval();
    const Outputs got{dut_->pp_gsi_data_w, dut_->pp_gsi_wait_w != 0};
    if (!(got == ref_.outputs(req, r, v_))) ++mismatches_;
    dut_->axis_clk = 1;
    dut_->eval();
    dut_->axis_clk = 0;
    dut_->eval();
    ref_.clock(req, r, v_);
    ++clocks_;
    return got;
}

//! Two clocks in reset with a request held, which it must not serve. The
//! reset is asynchronous, so the reference is cleared before each clock's
//! outputs are compared as well as after its edge.
void StreamBench::reset() {
    dut_->axis_resetn = 0;
    for (int i = 0; i < 2; ++i) {
        ref_.reset();
        clock(true, avb(0));
        ref_.reset();
    }
    dut_->axis_resetn = 1;
}

//! Long enough with no request for the scan to publish the maps twice.
void StreamBench::settle() {
    for (unsigned c = 0; c < 2 * kKeys + 2; ++c) clock(false, Request{});
}

//! A proposal on some row's declared base, of either direction.
uint64_t StreamBench::any_proposal(std::mt19937& rng) {
    const unsigned row = rng() % 8;
    const uint64_t base = rng() % 2 == 0 ? input_format(row) : output_format(row);
    return with_channels(base, rng() % 10);
}

//! Every net a new random value; a third of the inputs bound with a zero
//! stream_id, so settled and bound differ.
void StreamBench::randomise(std::mt19937& rng) {
    auto bit = [&rng](unsigned one_in) { return rng() % one_in == 0; };
    auto wide = [&rng] { return (static_cast<uint64_t>(rng()) << 32) | rng(); };
    for (unsigned s = 0; s < 16; ++s) {
        v_.bound[s] = !bit(3);
        v_.bound_sid[s] = bit(3) ? 0 : wide();
        v_.bound_dmac[s] = wide() & 0xFFFFFFFFFFFFull;
        v_.bound_vlan[s] = rng() & 0xFFF;
        v_.tk_reg[s] = rng() & 3;
        v_.acc_lat[s] = rng();
        v_.started[s] = !bit(3);
        v_.fmt_in[s] = wide();
        v_.fmt_in_v[s] = bit(2);
        v_.declaring[s] = !bit(3);
        v_.src_sid[s] = wide();
        v_.lstn_reg[s] = rng() & 3;
        v_.tk_decl[s] = rng() & 3;
        v_.fail_code[s] = rng() & 0xFF;
        v_.fail_bridge[s] = wide();
        v_.fmt_out[s] = wide();
        v_.fmt_out_v[s] = bit(2);
        v_.offset[s] = rng();
        for (unsigned c = 0; c < 8; ++c) v_.out_map[s][c] = bit(4);
    }
    for (auto& e : v_.in_map) e = static_cast<uint8_t>(rng());
    v_.prio = rng() & 7;
    v_.vid = rng() & 0xFFF;
    v_.crf_offset = rng();
    v_.maap = wide() & 0xFFFFFFFFFFFFull;
    v_.maap_valid = !bit(4);
    v_.gm = wide();
    v_.pdelay = rng();
    v_.domain = rng() & 0xFF;
    v_.as_capable = bit(2);
    v_.link = bit(2);
    v_.live_path.head = wide();
    v_.live_path.count = rng() % 9;
    for (auto& t : v_.live_path.tail) t = wide();
    v_.proposal = bit(2) ? any_proposal(rng) : wide();
}

//! Holds `r` with the request until a clock takes it (wait low), at most 16
//! clocks; `clocks` is the 1-based clock it was taken on, 0 if none was.
uint64_t StreamBench::take(const Request& r, long& clocks) {
    for (long c = 1; c <= 16; ++c) {
        const Outputs got = clock(true, r);
        if (!got.wait) {
            clocks = c;
            return got.data;
        }
    }
    clocks = 0;
    return ~0ull;
}

//! A fresh request: one clock without it, then the beat.
uint64_t StreamBench::ask(const Request& r) {
    clock(false, r);
    long clocks = 0;
    return take(r, clocks);
}

//! How many (index, selector) pairs of one descriptor type answer other
//! than the reference: each selector is asked fresh on a settled view.
long StreamBench::wrong_selectors(uint16_t type, const std::vector<uint16_t>& indices) {
    long wrong = 0;
    for (uint16_t index : indices) {
        for (unsigned sel = 0; sel < 16; ++sel) {
            const Request r = info(type, index, sel);
            const uint64_t want = ref_.expect(r, v_);
            if (ask(r) != want) ++wrong;
        }
    }
    return wrong;
}

//! A0: quiet after a reset.
void StreamBench::idle_after_reset() {
    reset();
    long busy = 0;
    for (int c = 0; c < 8; ++c) {
        const Outputs got = clock(false, Request{});
        if (got.wait || got.data != 0) ++busy;
    }
    check_.dec("A0 after a reset with no request, wait is low and the answer is zero", busy, 0);
}

//! A1: every row, every kind-0 selector, on three views.
void StreamBench::rows_answer() {
    std::mt19937 rng(0x5153);
    const Rows r = rows();
    long in = 0;
    long out = 0;
    long crf_in = 0;
    long crf_out = 0;
    for (int view = 0; view < 3; ++view) {
        randomise(rng);
        settle();
        in += wrong_selectors(kStreamInput, r.inputs);
        out += wrong_selectors(kStreamOutput, r.outputs);
        if (kHasCrfIn) crf_in += wrong_selectors(kStreamInput, {static_cast<uint16_t>(kCrfIn)});
        if (kHasCrfOut) crf_out += wrong_selectors(kStreamOutput, {static_cast<uint16_t>(kCrfOut)});
    }
    check_.dec("A1 every AAF STREAM_INPUT row answers its flags and each field as stated", in, 0);
    check_.dec("A1 every AAF STREAM_OUTPUT row answers its flags and each field as stated", out, 0);
    check_.dec("A1 the CRF input, where the shape has one, answers as stated", crf_in, 0);
    check_.dec("A1 the CRF output, where the shape has one, answers as stated", crf_out, 0);
}

//! A1 and A7: the two directions of one index declare different formats. After
//! a reset, with no format stored, each answers its own, and the verdict
//! accepts its own and refuses the other's.
void StreamBench::directions_apart() {
    v_ = View{};
    reset();
    long answers = 0;
    long verdicts = 0;
    auto grade = [&](uint16_t type, uint16_t index, uint64_t own, uint64_t other) {
        if (ask(info(type, index, 1)) != own) ++answers;
        v_.proposal = own;
        if ((ask(info(type, index, 15)) & 1u) != 1) ++verdicts;
        v_.proposal = other;
        if ((ask(info(type, index, 15)) & 1u) != 0) ++verdicts;
    };
    for (uint16_t i : rows().inputs) grade(kStreamInput, i, input_format(i), output_format(i));
    for (uint16_t o : rows().outputs) grade(kStreamOutput, o, output_format(o), input_format(o));
    check_.dec("A1 after a reset, each AAF row answers its own direction's declared format", answers, 0);
    check_.dec("A7 each AAF row accepts its own direction's declared format and refuses the other's", verdicts, 0);
}

//! A2: objects with no row, and the selectors no table lists.
void StreamBench::no_row_answers() {
    std::mt19937 rng(0x4e52);
    randomise(rng);
    settle();
    std::vector<Request> holes;
    for (unsigned i = kSinks; i <= 16; ++i) holes.push_back(info(kStreamInput, static_cast<uint16_t>(i), 0));
    holes.push_back(info(kStreamInput, 0xFFFF, 0));
    for (unsigned i = kOutputs; i <= 16; ++i) holes.push_back(info(kStreamOutput, static_cast<uint16_t>(i), 0));
    holes.push_back(info(kStreamOutput, 0xFFFF, 0));
    for (uint16_t t : {0x0000, 0x0001, 0x0004, 0x0007, 0x0024, 0xFFFF}) holes.push_back(info(t, 0, 0));
    long nonzero = 0;
    long judged_something = 0;
    for (Request h : holes) {
        for (unsigned sel = 0; sel < 16; ++sel) {
            h.sel = sel;
            const uint64_t got = ask(h);
            if (sel == 15 && got != 2) ++judged_something;
            if (sel != 15 && got != 0) ++nonzero;
        }
    }
    check_.dec("A2 an object with no row answers zero on every selector but the verdict", nonzero, 0);
    check_.dec("A2 and its verdict supports nothing (survives only, 0b10)", judged_something, 0);
    long unlisted = 0;
    for (unsigned sel = 0; sel < 16; ++sel) {
        if (sel != 0 && sel != 1 && sel != 8 && ask(avb(sel)) != 0) ++unlisted;
        if (sel != 0 && sel != 8 && ask(path(sel)) != 0) ++unlisted;
    }
    if (ask(avb(8, 1)) != 0) ++unlisted;
    check_.dec("A2 every GET_AVB_INFO and GET_AS_PATH selector no table lists answers zero", unlisted, 0);
}

//! A3: the GET_AVB_INFO snapshot.
void StreamBench::avb_snapshot() {
    std::mt19937 rng(0x4156);
    randomise(rng);
    const View first = v_;
    const uint64_t gm = ask(avb(0));
    const uint64_t domain = ask(avb(1));
    randomise(rng);   //! every live value moves
    v_.link = !first.link;
    v_.as_capable = !first.as_capable;
    const uint64_t later = ask(avb(1));
    const uint64_t srp = ask(avb(8));
    check_.that("A3 a fresh selector 0 answers the grandmaster it snapshots", gm == first.gm);
    check_.that("A3 selectors 1 and 8 asked after it serve that snapshot, not the live values",
                later == domain && srp == ((6ull << 24) | (static_cast<uint64_t>(first.prio) << 16) | first.vid));
    long clocks = 0;
    take(avb(1), clocks);
    take(avb(0), clocks);   //! reached with the request held
    const uint64_t held = take(avb(1), clocks);
    check_.that("A3 selector 0 reached with the request held captures nothing", held == domain);
    const uint64_t fresh = ask(avb(0));
    const uint64_t now = ask(avb(1));
    check_.that("A3 the next fresh selector 0 captures the live values", fresh == v_.gm && now != domain);
}

//! A4: the GET_AS_PATH snapshot.
void StreamBench::path_snapshot() {
    std::mt19937 rng(0x4153);
    randomise(rng);
    v_.live_path.count = 3;
    const Path first = v_.live_path;
    const uint64_t count = ask(path(0));
    v_.live_path.head ^= 0x1111;
    v_.live_path.count = 5;
    for (auto& t : v_.live_path.tail) t ^= 0x2222;   //! a publish after the count
    long wrong = 0;
    long clocks = 0;
    for (unsigned ord = 0; ord < 9; ++ord) {
        const uint64_t want = ord == 0 ? first.head : ord < first.count ? first.tail[ord - 1] : 0;
        if (take(path(8, ord), clocks) != want) ++wrong;   //! held: only the ordinal moves
    }
    check_.that("A4 a fresh count request answers the count it snapshots", count == first.count);
    check_.dec("A4 a gather's entries come from that snapshot, past its count zero, not from a later publish",
               wrong, 0);
    v_.live_path.count = 8;
    const Path full = v_.live_path;
    ask(path(0));
    long tail_wrong = 0;
    for (unsigned ord = 0; ord < 12; ++ord) {
        const uint64_t want = ord == 0 ? full.head : ord <= kSlots ? full.tail[ord - 1] : 0;
        if (take(path(8, ord), clocks) != want) ++tail_wrong;
    }
    check_.dec("A4 at a full path, entry 0 is the head and entries 1 to 7 the tail, in order", tail_wrong, 0);
}

//! A5: the clock a beat is taken on.
void StreamBench::latency() {
    long fresh = 0;
    take(info(kStreamOutput, 0, 0), fresh);
    take(info(kStreamOutput, 0, 2), fresh);
    check_.dec("A5 a new request held with req is taken on the fourth clock", fresh, 4);
    clock(false, info(kStreamOutput, 0, 2));
    long gap = 0;
    take(info(kStreamOutput, 0, 2), gap);
    check_.dec("A5 after a one-clock gap in req, the same request is taken on the third clock", gap, 3);
}

//! A6: the processor moves its request on the edge that takes a beat.
void StreamBench::change_on_accept() {
    struct Move {
        Request from, to;
    };
    const Move moves[] = {
        {info(kStreamOutput, 0, 0), info(kStreamOutput, 0, 1)},   //! the selector
        {path(8, 0), path(8, 1)},                                 //! the ordinal
        {info(kStreamOutput, 0, 1), {1, kStreamOutput, 0, 1, 0}}, //! the kind
        {info(kStreamInput, 0, 2), info(kStreamInput, 1, 2)},     //! the index
        {info(kStreamInput, 0, 0), info(kStreamOutput, 0, 0)},    //! the type
    };
    long not_raised = 0;
    long wrong = 0;
    for (const Move& m : moves) {
        long clocks = 0;
        take(m.from, clocks);
        take(m.from, clocks);   //! a second beat, so the change meets a steady request
        if (!clock(true, m.to).wait) ++not_raised;
        const uint64_t want = ref_.expect(m.to, v_);
        const uint64_t data = take(m.to, clocks);
        if (data != want || clocks != 3) ++wrong;
    }
    check_.dec("A6 a request change on the accepting edge raises wait on the clock it appears", not_raised, 0);
    check_.dec("A6 and its beat is taken on the fourth clock with the new request's answer", wrong, 0);
}

//! A7: what the verdict supports, on empty maps.
void StreamBench::verdict_formats() {
    v_ = View{};
    settle();
    auto judge = [this](uint16_t type, uint16_t index, uint64_t proposal) {
        v_.proposal = proposal;
        return ask(info(type, index, 15)) & 1u;
    };
    long family = 0;
    long own = 0;
    long crf = 0;
    long base = 0;
    for (uint16_t i : rows().inputs) {
        for (unsigned ch = 0; ch < 12; ++ch) {
            const bool member = ch == 1 || ch == 2 || ch == 4 || ch == 6 || ch == 8;
            if (judge(kStreamInput, i, with_channels(input_format(i), ch)) != (member ? 1u : 0u)) ++family;
        }
        if (judge(kStreamInput, i, input_format(i) | kUtBit) != 0) ++family;
        if (judge(kStreamInput, i, input_format(i + 1)) != 0) ++base;   //! the next row's base
    }
    for (uint16_t o : rows().outputs) {
        for (unsigned ch = 0; ch < 12; ++ch)
            if (judge(kStreamOutput, o, with_channels(output_format(o), ch)) !=
                (ch == channels(output_format(o)) ? 1u : 0u))
                ++own;
        if (judge(kStreamOutput, o, output_format(o + 1)) != 0) ++base;
    }
    if (kHasCrfIn) {
        crf += judge(kStreamInput, kCrfIn, kCrfFmt) != 1;
        crf += judge(kStreamInput, kCrfIn, kCrfOutFmt) != 0;
        crf += judge(kStreamInput, kCrfIn, input_format(0)) != 0;
    }
    if (kHasCrfOut) {
        crf += judge(kStreamOutput, kCrfOut, kCrfOutFmt) != 1;
        crf += judge(kStreamOutput, kCrfOut, kCrfFmt) != 0;
        crf += judge(kStreamOutput, kCrfOut, output_format(0)) != 0;
    }
    check_.dec("A7 an input supports its own base at 1, 2, 4, 6 or 8 channels with the ut bit clear, and no other",
               family, 0);
    check_.dec("A7 an output supports exactly its declared format's channel count", own, 0);
    check_.dec("A7 a CRF row supports exactly its own CRF format", crf, 0);
    check_.dec("A7 each row's verdict base is its own declared format, not another row's", base, 0);
}

//! A7: what survives, against the channels the maps use.
void StreamBench::verdict_needs() {
    v_ = View{};
    long in_wrong = 0;
    long out_wrong = 0;
    for (unsigned need = 1; need <= 8; ++need) {
        const unsigned stream = need % kStreams;
        v_.in_map = {};
        v_.in_map[need % kKeys] = static_cast<uint8_t>(0x80 | (stream << 3) | (need - 1));
        v_.out_map = {};
        if (stream < kOutputs) v_.out_map[stream][need - 1] = true;
        settle();
        for (unsigned ch : kFamily) {
            const bool survives = ch >= need;
            v_.proposal = with_channels(input_format(stream), ch);
            if (((ask(info(kStreamInput, static_cast<uint16_t>(stream), 15)) >> 1) & 1u) != (survives ? 1u : 0u))
                ++in_wrong;
            v_.proposal = with_channels(output_format(stream), ch);
            if (stream < kOutputs &&
                ((ask(info(kStreamOutput, static_cast<uint16_t>(stream), 15)) >> 1) & 1u) != (survives ? 1u : 0u))
                ++out_wrong;
        }
    }
    check_.dec("A7 an input's proposal survives only with the channels its render map uses", in_wrong, 0);
    check_.dec("A7 an output's proposal survives only with the channels its capture map uses", out_wrong, 0);
}

//! A8: how soon a map change reaches a verdict held on every clock. The last
//! key is read just before the scan publishes, so its change has the shortest
//! bound; a key the scan has just passed waits for the next scan to reach it
//! and wrap (R0 compares every phase with the reference).
void StreamBench::scan_reach() {
    v_ = View{};
    v_.proposal = with_channels(input_format(0), 4);
    settle();
    long clocks = 0;
    const Request in = info(kStreamInput, 0, 15);
    take(in, clocks);
    v_.in_map[kKeys - 1] = 0x80 | 7;   //! stream 0 now needs eight channels
    long reach = 0;
    for (long c = 1; c <= 4 * static_cast<long>(kKeys) && reach == 0; ++c)
        if (!((clock(true, in).data >> 1) & 1u)) reach = c;
    check_.that("A8 a change of the input map's last key reaches the verdict within one scan and two clocks",
                reach >= 1 && reach <= static_cast<long>(kKeys) + 2);
    const Request out = info(kStreamOutput, 0, 15);
    take(out, clocks);
    take(out, clocks);
    v_.out_map[0][7] = true;
    const bool before = (clock(true, out).data >> 1) & 1u;
    const bool after = (clock(true, out).data >> 1) & 1u;
    check_.that("A8 a capture map change reaches the verdict on the next clock", before && !after);
}

//! A9: the verdict waits out the map restore, and only the verdict does.
void StreamBench::restore_hold() {
    v_ = View{};
    v_.restore = true;
    long served = 0;
    const Request judge = info(kStreamInput, 0, 15);
    for (int c = 0; c < 40; ++c)
        if (!clock(true, judge).wait) ++served;
    check_.dec("A9 the verdict waits for the whole map restore", served, 0);
    long flags = 0;
    long avb15 = 0;
    take(info(kStreamInput, 0, 0), flags);
    take(avb(15), avb15);
    check_.that("A9 every other selector, a GET_AVB_INFO selector 15 included, is served on its fourth clock",
                flags == 4 && avb15 == 4);
    for (int c = 0; c < 4; ++c) clock(true, judge);
    v_.restore = false;
    const Outputs first = clock(true, judge);
    check_.that("A9 the held verdict is taken on the first clock the restore is over", !first.wait);
}

//! A10: a reset on the third clock of a beat.
void StreamBench::reset_mid_beat() {
    std::mt19937 rng(0x5253);
    randomise(rng);
    ask(avb(0));
    ask(path(0));
    const Request r = info(kStreamOutput, 0, 2);
    clock(false, r);
    clock(true, r);
    clock(true, r);
    dut_->axis_resetn = 0;
    ref_.reset();
    const Outputs held = clock(true, r);
    ref_.reset();
    dut_->axis_resetn = 1;
    check_.that("A10 a reset during a beat clears the answer", held.wait && held.data == 0);
    long clocks = 0;
    const uint64_t srp = take(avb(8), clocks);
    const uint64_t entry = take(path(8, 0), clocks);
    check_.that("A10 and both snapshots: AVB_INFO's SR class and the path's first entry read zero",
                srp == (6ull << 24) && entry == 0);
}

//! R1: a processor that walks rows and holes over all three kinds, drops its
//! request, and meets moving nets, proposals, restores and resets, graded
//! beat by beat against the contract.
void StreamBench::random_traffic() {
    std::mt19937 rng(0x7351);
    randomise(rng);
    std::vector<Request> pool;
    for (unsigned i = 0; i <= kSinks; ++i)
        for (unsigned sel : {0u, 1u, 2u, 3u, 4u, 6u, 15u}) pool.push_back(info(kStreamInput, static_cast<uint16_t>(i), sel));
    for (unsigned i = 0; i <= kOutputs; ++i)
        for (unsigned sel : {0u, 1u, 2u, 3u, 4u, 5u, 6u, 15u})
            pool.push_back(info(kStreamOutput, static_cast<uint16_t>(i), sel));
    for (unsigned sel : {0u, 1u, 8u, 9u}) pool.push_back(avb(sel));
    for (unsigned ord = 0; ord < 10; ++ord) pool.push_back(path(8, ord));
    pool.push_back(path(0));
    pool.push_back({3, 0, 0, 0, 0});
    std::array<Request, 4> seen{};   //! the request on this clock and the three before
    std::array<bool, 3> asked{};     //! req on this clock and the two before
    uint64_t want = 0;               //! what the steady request registered at the last edge
    long wrong = 0;
    long early = 0;
    long late = 0;
    Request r = pool[0];
    for (long c = 0; c < 60000; ++c) {
        if (c % 7001 == 7000) {
            reset();
            seen = {};
            asked = {};
            continue;
        }
        if (rng() % 5 == 0) r = pool[rng() % pool.size()];
        const bool req = rng() % 8 != 0;
        if (rng() % 40 == 0) randomise(rng);
        if (rng() % 7 == 0) v_.proposal = any_proposal(rng);
        if (rng() % 97 == 0) v_.restore = !v_.restore;
        seen = {r, seen[0], seen[1], seen[2]};
        asked = {req, asked[0], asked[1]};
        const bool steady = asked[0] && asked[1] && asked[2] && seen[0] == seen[1] && seen[1] == seen[2] &&
                            seen[2] == seen[3];
        const bool due = steady && !(v_.restore && judged(r));
        const uint64_t next = ref_.expect(r, v_);
        const Outputs got = clock(req, r);
        if (req && !got.wait && got.data != want) ++wrong;
        if (req && !got.wait && !due) ++early;
        if (due && got.wait) ++late;
        want = next;
    }
    check_.dec("R1 random: every beat taken carries its answer, from the nets one clock earlier", wrong, 0);
    check_.dec("R1 random: no beat is taken before three clocks of req and four of one request", early, 0);
    check_.dec("R1 random: no beat is held once it has had them, the verdict during a restore apart", late, 0);
}

int StreamBench::execute() {
    std::printf("== KL_stream_query: %u AAF inputs, %s, %u outputs, %s, %u input map keys ==\n", kStreams,
                kHasCrfIn ? "a CRF input" : "no CRF input", kOutputs, kHasCrfOut ? "a CRF output" : "no CRF output",
                kKeys);
    dut_->axis_clk = 0;
    idle_after_reset();
    rows_answer();
    directions_apart();
    no_row_answers();
    avb_snapshot();
    path_snapshot();
    latency();
    change_on_accept();
    verdict_formats();
    verdict_needs();
    scan_reach();
    restore_hold();
    reset_mid_beat();
    random_traffic();
    std::printf("  [i]    %ld clocks compared with the reference\n", clocks_);
    check_.dec("R0 on every clock of every case, every output equals the reference's", mismatches_, 0);
    return check_.report();
}

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    StreamBench bench;
    return bench.execute();
}
