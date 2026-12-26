// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_map_query self-checking harness: the GET_AUDIO_MAP answer face of
// milan_datapath (IEEE 1722.1-2021 7.4.44, Milan v1.2 5.4.2.26), driven at
// its own ports through tb_map_query.sv.
//
// The bench plays the processor (a request {type, index, page, selector,
// record} and req) and the stores the face walks: the input map, the capture
// map, each capture entry's owner port and cluster, and the map restore's
// hold. Its reference is written from the face's contract as the module
// states it:
//   - selector 0 answers the port's number_of_maps; selector 1 the page's
//     number_of_maps and number_of_mappings; selector 2 the page's n-th
//     mapping {stream_index, stream_channel, cluster_offset, 0}, or zero past
//     the last one; selector 3 zero;
//   - an input port's page holds its clusters page * PAGE_LEN on, each mapped
//     when its entry is enabled and of source 0; an output port's one page
//     holds every capture entry the port owns at a cluster it has;
//   - a port past the shape, a static port, another descriptor type or
//     another page answers no mapping;
//   - the walk reads one slot of the live stores per clock, slot n on the
//     (n+2)-th clock of the request. A mapped output port has one slot per
//     capture key, any other request one per page entry. The beat is taken
//     three clocks after the last slot is read;
//   - wait is low on a clock exactly when req is high, the request has been
//     the same that long, req or not, and the map restore holds nothing;
//   - the data is registered: it keeps the last answer until the next walk
//     ends, and a reset clears it.
//
// Graded, each by its own labelled checks:
//   A0  after a reset with no request, wait is low and the answer is zero
//   A1  number_of_maps of every port
//   A2  every page's count and every record, over random stores
//   A3  the entries that are not mappings: disabled, of another source,
//       without an owner, of another port, past the port's clusters
//   A4  the objects and pages with no mapping, and the unlisted selector
//   A5  the clock a beat is taken on, per direction, and after a gap in req
//   A6  a request change on the accepting edge, in any of its five fields,
//       raises wait on the clock it appears; its beat carries its own answer
//   A7  each slot is read on its own clock of the walk
//   A8  the map restore's hold
//   A9  a reset during a beat
//   R1  random requests, gaps, store writes, holds and resets: every beat
//       taken carries the map as the walk read it, none is early, none late
//   R0  on every clock of every case, every output equals the reference's
//
// The shape comes from the Makefile's leg. The descriptor types and the
// record layout are written here as independent literals.

#include "Vtb_map_query.h"
#include "verilated.h"
#include "../../common/verilator_harness.hpp"

#include <array>
#include <cstdint>
#include <cstdio>
#include <functional>
#include <optional>
#include <random>
#include <type_traits>
#include <vector>

#if !defined(N_STREAMS) || !defined(PAGE_LEN) || !defined(MAP_KEYS)
#error "N_STREAMS, PAGE_LEN and MAP_KEYS: the leg's shape, from the Makefile"
#endif
#if !defined(IN_PORTS) || !defined(IN_CLUSTERS) || !defined(IN_STEP) || !defined(IN_MASK)
#error "IN_PORTS, IN_CLUSTERS, IN_STEP and IN_MASK: the leg's input ports, from the Makefile"
#endif
#if !defined(OUT_PORTS) || !defined(OUT_CLUSTERS) || !defined(OUT_STEP) || !defined(OUT_MASK)
#error "OUT_PORTS, OUT_CLUSTERS, OUT_STEP and OUT_MASK: the leg's output ports, from the Makefile"
#endif

namespace {

constexpr unsigned kPage = PAGE_LEN;
constexpr unsigned kInKeys = MAP_KEYS;
constexpr unsigned kOutKeys = N_STREAMS * 8;
constexpr unsigned kInPorts = IN_PORTS;
constexpr unsigned kOutPorts = OUT_PORTS;

constexpr uint16_t kPortInput = 0x000E;    //! STREAM_PORT_INPUT, IEEE 1722.1-2021 Table 7-1
constexpr uint16_t kPortOutput = 0x000F;   //! STREAM_PORT_OUTPUT

//! Each port's geometry, by tb_map_query.sv's rule.
constexpr unsigned in_clusters(unsigned p) { return IN_CLUSTERS - p * IN_STEP; }
constexpr unsigned out_clusters(unsigned p) { return OUT_CLUSTERS + p * OUT_STEP; }
constexpr unsigned in_base(unsigned p) { return p == 0 ? 0 : in_base(p - 1) + in_clusters(p - 1); }
constexpr unsigned in_maps(unsigned p) { return (in_clusters(p) + kPage - 1) / kPage; }
static_assert(in_base(kInPorts) == kInKeys, "the leg's KEYS_N is not its input ports' clusters together");
static_assert(kOutKeys < 256, "a page's record ordinal is eight bits");

bool in_dynamic(unsigned p) { return p < kInPorts && ((static_cast<uint64_t>(IN_MASK) >> p) & 1u); }
bool out_dynamic(unsigned p) { return p < kOutPorts && ((static_cast<uint64_t>(OUT_MASK) >> p) & 1u); }

//! What the processor presents on one clock, the request level apart.
struct Request {
    uint16_t type = 0;
    uint16_t index = 0;
    uint16_t page = 0;
    unsigned sel = 0;
    unsigned rec = 0;
    bool operator==(const Request& o) const {
        return type == o.type && index == o.index && page == o.page && sel == o.sel && rec == o.rec;
    }
};

//! One capture entry: its source word, and the port and cluster that own it.
struct Capture {
    uint16_t word = 0;
    bool owned = false;
    uint16_t port = 0;
    uint16_t cluster = 0;
};

//! The stores the face walks, and the restore's hold.
struct Stores {
    std::array<uint8_t, kInKeys> input{};   //! [key] {en, src, stream[2:0], channel[2:0]}
    std::array<Capture, kOutKeys> capture{};
    bool hold = false;
};

using Slot = std::optional<uint64_t>;

uint64_t mapping(unsigned stream, unsigned channel, unsigned cluster) {
    return (static_cast<uint64_t>(stream) << 48) | (static_cast<uint64_t>(channel) << 32) |
           (static_cast<uint64_t>(cluster) << 16);
}

bool walks_output(const Request& r) { return r.type == kPortOutput && out_dynamic(r.index); }
unsigned slots(const Request& r) { return walks_output(r) ? kOutKeys : kPage; }
//! The 1-based clock a new request, held with req, is taken on.
unsigned taken_on(const Request& r) { return slots(r) + 4; }

unsigned number_of_maps(const Request& r) {
    if (r.type == kPortInput && in_dynamic(r.index)) return in_maps(r.index);
    return walks_output(r) ? 1 : 0;
}

//! Slot n of the page a request names, off the live stores: its mapping, if it holds one.
Slot slot(const Request& r, unsigned n, const Stores& s) {
    if (r.page >= number_of_maps(r)) return std::nullopt;
    if (walks_output(r)) {
        const Capture& c = s.capture[n];
        if (!c.owned || c.port != r.index || c.cluster >= out_clusters(r.index)) return std::nullopt;
        return mapping(n / 8, n % 8, c.cluster);
    }
    const unsigned offset = r.page * kPage + n;
    if (offset >= in_clusters(r.index)) return std::nullopt;
    const uint8_t e = s.input[in_base(r.index) + offset];
    if ((e & 0xC0) != 0x80) return std::nullopt;
    return mapping((e >> 3) & 7, e & 7, offset);
}

//! The word a request answers, from the mappings its walk found, in order.
uint64_t answer(const Request& r, const std::vector<uint64_t>& found) {
    const uint64_t maps = number_of_maps(r);
    switch (r.sel) {
        case 0: return maps;
        case 1: return (maps << 16) | found.size();
        case 2: return r.rec < found.size() ? found[r.rec] : 0;
        default: return 0;
    }
}

//! Every mapping of a request's page, off stores that do not move.
std::vector<uint64_t> page_of(const Request& r, const Stores& s) {
    std::vector<uint64_t> found;
    for (unsigned n = 0; n < slots(r); ++n)
        if (const Slot m = slot(r, n, s)) found.push_back(*m);
    return found;
}

//! One clock's outputs.
struct Outputs {
    uint64_t data = 0;
    bool wait = false;
    bool operator==(const Outputs& o) const { return data == o.data && wait == o.wait; }
};

//! The face as its contract states it: the registered request, the walk's
//! place and what it found, the answer and whether it is served.
class Reference {
 public:
    void reset() { *this = Reference{}; }
    Outputs outputs(bool req, const Request& live, const Stores& s) const {
        return {data_, req && (s.hold || !served_ || !(live == request_))};
    }
    void clock(const Request& live, const Stores& s) {
        const bool same = live == request_;
        served_ = same && done_;
        if (!same) {
            request_ = live;
            read_ = 0;
            done_ = false;
            found_.clear();
            last_ = std::nullopt;
        } else if (done_) {
            data_ = answer(request_, found_);
        } else {
            walk(s);
        }
    }

 private:
    //! one clock of the walk: the slot read on the last clock is kept, the next one read
    void walk(const Stores& s) {
        if (last_) found_.push_back(*last_);
        last_ = std::nullopt;
        if (read_ == slots(request_)) done_ = true;
        else last_ = slot(request_, read_++, s);
    }
    Request request_{};
    unsigned read_ = 0;
    bool done_ = false;
    bool served_ = false;
    Slot last_{};
    std::vector<uint64_t> found_{};
    uint64_t data_ = 0;
};

//! Writes `width` bits of `value` at `lsb` of a port, scalar or wide.
template <typename T>
void put(T& port, unsigned lsb, unsigned width, uint64_t value) {
    for (unsigned b = 0; b < width; ++b) {
        const unsigned bit = lsb + b;
        const bool one = (value >> b) & 1u;
        if constexpr (std::is_integral_v<T>) {
            const T m = static_cast<T>(static_cast<T>(1) << bit);
            port = static_cast<T>(one ? (port | m) : (port & static_cast<T>(~m)));
        } else {
            const uint32_t m = 1u << (bit % 32);
            if (one) port[bit / 32] |= m;
            else port[bit / 32] &= ~m;
        }
    }
}

class MapBench {
 public:
    int execute();

 private:
    void drive(bool req, const Request& r);
    Outputs clock(bool req, const Request& r);
    void reset();
    void randomise(std::mt19937& rng);
    void randomise_entry(std::mt19937& rng);
    uint64_t take(const Request& r, long& clocks);
    uint64_t ask(const Request& r);
    void idle_after_reset();
    void port_maps();
    void pages_and_records();
    void entries_not_mapped();
    void no_mapping();
    void latency();
    void change_on_accept();
    void slot_clocks();
    void restore_hold();
    void reset_mid_beat();
    void random_traffic();

    milan::tb::Model<Vtb_map_query> dut_;
    milan::tb::Checker check_{"map_query"};
    Reference ref_;
    Stores s_;
    long clocks_ = 0;
    long mismatches_ = 0;   //! clocks whose outputs differ from the reference's
};

//! Every dynamic port of the shape, both directions, at page 0.
std::vector<Request> dynamic_ports() {
    std::vector<Request> ports;
    for (unsigned p = 0; p < kInPorts; ++p)
        if (in_dynamic(p)) ports.push_back({kPortInput, static_cast<uint16_t>(p), 0, 0, 0});
    for (unsigned p = 0; p < kOutPorts; ++p)
        if (out_dynamic(p)) ports.push_back({kPortOutput, static_cast<uint16_t>(p), 0, 0, 0});
    return ports;
}

Request at(Request r, uint16_t page, unsigned sel, unsigned rec = 0) {
    r.page = page;
    r.sel = sel;
    r.rec = rec;
    return r;
}

void MapBench::drive(bool req, const Request& r) {
    auto& d = *dut_;
    d.pp_amap_req_w = req;
    d.pp_amap_desc_type_w = r.type;
    d.pp_amap_desc_index_w = r.index;
    d.pp_amap_map_index_w = r.page;
    d.pp_amap_sel_w = r.sel;
    d.pp_amap_rec_w = r.rec;
    for (unsigned k = 0; k < kInKeys; ++k) put(d.amap_in_store_r, 8 * k, 8, s_.input[k]);
    for (unsigned k = 0; k < kOutKeys; ++k) {
        put(d.cmap_flat_w, 13 * k, 13, s_.capture[k].word);
        put(d.amap_out_owner_v_r, k, 1, s_.capture[k].owned);
        put(d.amap_out_owner_r, 16 * k, 16, s_.capture[k].port);
        put(d.amap_out_cluster_r, 16 * k, 16, s_.capture[k].cluster);
    }
    d.amr_rs_hold_r = s_.hold;
}

//! One clock: the inputs are driven, the outputs read and compared before
//! the rising edge, and the reference takes the same edge.
Outputs MapBench::clock(bool req, const Request& r) {
    drive(req, r);
    dut_->eval();
    const Outputs got{dut_->pp_amap_data_w, dut_->pp_amap_wait_w != 0};
    if (!(got == ref_.outputs(req, r, s_))) ++mismatches_;
    dut_->axis_clk = 1;
    dut_->eval();
    dut_->axis_clk = 0;
    dut_->eval();
    ref_.clock(r, s_);
    ++clocks_;
    return got;
}

//! Two clocks in reset with a request held, which it must not serve. The
//! reset is asynchronous, so the reference is cleared before each clock's
//! outputs are compared as well as after its edge.
void MapBench::reset() {
    dut_->axis_resetn = 0;
    for (int i = 0; i < 2; ++i) {
        ref_.reset();
        clock(true, {kPortInput, 0, 0, 1, 0});
        ref_.reset();
    }
    dut_->axis_resetn = 1;
}

//! One random entry of each store. Most owners and clusters are ones the
//! shape has, and a few are not; two input entries in three are mappings.
void MapBench::randomise_entry(std::mt19937& rng) {
    const uint8_t e = static_cast<uint8_t>(rng());
    s_.input[rng() % kInKeys] = rng() % 3 != 0 ? static_cast<uint8_t>(0x80 | (e & 0x3F)) : e;
    Capture& c = s_.capture[rng() % kOutKeys];
    c.word = rng() & 0x1FFF;
    c.owned = rng() % 4 != 0;
    c.port = static_cast<uint16_t>(rng() % (kOutPorts + 1));
    c.cluster = static_cast<uint16_t>(rng() % (out_clusters(kOutPorts - 1) + 2));
}

void MapBench::randomise(std::mt19937& rng) {
    for (unsigned n = 0; n < 4 * (kInKeys + kOutKeys); ++n) randomise_entry(rng);
}

//! Holds `r` with the request until a clock takes it (wait low), at most two
//! walks; `clocks` is the 1-based clock it was taken on, 0 if none was.
uint64_t MapBench::take(const Request& r, long& clocks) {
    for (long c = 1; c <= 2 * static_cast<long>(kOutKeys + kPage) + 8; ++c) {
        const Outputs got = clock(true, r);
        if (!got.wait) {
            clocks = c;
            return got.data;
        }
    }
    clocks = 0;
    return ~0ull;
}

uint64_t MapBench::ask(const Request& r) {
    long clocks = 0;
    return take(r, clocks);
}

//! A0: quiet after a reset.
void MapBench::idle_after_reset() {
    reset();
    long busy = 0;
    for (unsigned c = 0; c < kPage + 8; ++c) {
        const Outputs got = clock(false, Request{});
        if (got.wait || got.data != 0) ++busy;
    }
    check_.dec("A0 after a reset with no request, wait is low and the answer is zero", busy, 0);
}

//! A1: number_of_maps, by port.
void MapBench::port_maps() {
    long wrong = 0;
    for (const Request& p : dynamic_ports())
        if (ask(p) != (p.type == kPortInput ? in_maps(p.index) : 1)) ++wrong;
    check_.dec("A1 selector 0 answers each dynamic port's number_of_maps", wrong, 0);
}

//! A2: every page of every dynamic port, on four random maps.
void MapBench::pages_and_records() {
    std::mt19937 rng(0x4d41);
    long counts = 0;
    long in_records = 0;
    long out_records = 0;
    long past = 0;
    for (int round = 0; round < 4; ++round) {
        randomise(rng);
        for (const Request& p : dynamic_ports()) {
            for (unsigned page = 0; page < number_of_maps(p); ++page) {
                const Request geometry = at(p, static_cast<uint16_t>(page), 1);
                const std::vector<uint64_t> want = page_of(geometry, s_);
                if (ask(geometry) != ((static_cast<uint64_t>(number_of_maps(p)) << 16) | want.size())) ++counts;
                for (unsigned n = 0; n < want.size(); ++n)
                    if (ask(at(p, static_cast<uint16_t>(page), 2, n)) != want[n])
                        ++(p.type == kPortInput ? in_records : out_records);
                if (ask(at(p, static_cast<uint16_t>(page), 2, static_cast<unsigned>(want.size()))) != 0) ++past;
            }
        }
    }
    check_.dec("A2 selector 1 answers number_of_maps and each page's number_of_mappings", counts, 0);
    check_.dec("A2 selector 2 answers each mapping of each input page, in cluster order", in_records, 0);
    check_.dec("A2 selector 2 answers each mapping an output port owns, in stream channel order", out_records, 0);
    check_.dec("A2 a record past the page's last mapping answers zero", past, 0);
}

//! A3: one entry of a dynamic port, made not a mapping one way at a time.
void MapBench::entries_not_mapped() {
    long in_wrong = 0;
    long out_wrong = 0;
    for (const Request& p : dynamic_ports()) {
        const Request count = at(p, 0, 1);
        const uint64_t none = static_cast<uint64_t>(number_of_maps(p)) << 16;
        s_ = Stores{};
        if (p.type == kPortInput) {
            uint8_t& entry = s_.input[in_base(p.index)];
            for (unsigned e : {0xAAu, 0x2Au, 0xEAu, 0x6Au}) {
                entry = static_cast<uint8_t>(e);
                ask(at(p, 0, 0));   //! another request, so the walk below is fresh
                if (ask(count) != none + (e == 0xAA ? 1 : 0)) ++in_wrong;
            }
            continue;
        }
        const uint16_t own = p.index;
        const uint16_t end = static_cast<uint16_t>(out_clusters(own));
        const std::array<Capture, 4> tries = {{{0x1FFF, true, own, static_cast<uint16_t>(end - 1)},
                                               {0x1FFF, false, own, 0},
                                               {0x1FFF, true, static_cast<uint16_t>(own + 1), 0},
                                               {0x1FFF, true, own, end}}};
        for (unsigned t = 0; t < tries.size(); ++t) {
            s_.capture[kOutKeys - 1] = tries[t];
            ask(at(p, 0, 0));
            if (ask(count) != none + (t == 0 ? 1 : 0)) ++out_wrong;
        }
    }
    check_.dec("A3 an input entry is a mapping only when enabled and of source 0", in_wrong, 0);
    check_.dec("A3 a capture entry is a port's mapping only when owned by it at a cluster it has", out_wrong, 0);
}

//! A4: every store full, asked at the objects and pages that have no mapping.
void MapBench::no_mapping() {
    s_ = Stores{};
    s_.input.fill(0x80);
    std::vector<Request> holes;
    for (unsigned p = 0; p <= 65; ++p) {
        const uint16_t index = static_cast<uint16_t>(p);
        if (!in_dynamic(p)) holes.push_back({kPortInput, index, 0, 0, 0});
        if (!out_dynamic(p)) holes.push_back({kPortOutput, index, 0, 0, 0});
    }
    for (uint16_t t : {0x0000, 0x0005, 0x0006, 0x000D, 0x0010, 0xFFFF}) holes.push_back({t, 0, 0, 0, 0});
    long nonzero = 0;
    for (const Request& h : holes) {
        for (Capture& c : s_.capture) c = {0x1FFF, true, h.index, 0};
        for (unsigned sel = 0; sel < 4; ++sel)
            if (ask(at(h, 0, sel)) != 0) ++nonzero;
    }
    long past = 0;
    long unlisted = 0;
    for (const Request& p : dynamic_ports()) {
        const uint64_t maps = number_of_maps(p);
        for (Capture& c : s_.capture) c = {0x1FFF, true, p.index, 0};
        for (uint16_t page : {static_cast<uint16_t>(maps), static_cast<uint16_t>(maps + 1), uint16_t{0xFFFF}})
            if (ask(at(p, page, 1)) != maps << 16 || ask(at(p, page, 2)) != 0) ++past;
        if (ask(at(p, 0, 3)) != 0) ++unlisted;
    }
    check_.dec("A4 a port past the shape, a static port and another type answer zero", nonzero, 0);
    check_.dec("A4 a page past number_of_maps answers number_of_maps and no mapping", past, 0);
    check_.dec("A4 selector 3, which nothing lists, answers zero", unlisted, 0);
}

//! A5: the clock a beat is taken on.
void MapBench::latency() {
    long in_wrong = 0;
    long out_wrong = 0;
    long gap_wrong = 0;
    for (const Request& p : dynamic_ports()) {
        long first = 0;
        long again = 0;
        take(at(p, 0, 1), first);   //! the first beat of this port
        take(at(p, 0, 2), first);
        const long want = p.type == kPortInput ? static_cast<long>(kPage) + 4 : static_cast<long>(kOutKeys) + 4;
        if (first != want) ++(p.type == kPortInput ? in_wrong : out_wrong);
        clock(false, at(p, 0, 2));
        take(at(p, 0, 2), again);
        if (again != 1) ++gap_wrong;
    }
    check_.dec("A5 a new request of an input port is taken four clocks after its page's length", in_wrong, 0);
    check_.dec("A5 a new request of an output port is taken four clocks after the capture keys", out_wrong, 0);
    check_.dec("A5 after a gap in req alone, the same request is taken at once", gap_wrong, 0);
}

//! A6: the processor moves its request on the edge that takes a beat.
void MapBench::change_on_accept() {
    std::mt19937 rng(0x4158);
    randomise(rng);
    const std::array<std::function<void(Request&)>, 5> moves = {
        [](Request& r) { r.type ^= 1; }, [](Request& r) { r.index += 1; }, [](Request& r) { r.page += 1; },
        [](Request& r) { r.sel ^= 2; }, [](Request& r) { r.rec += 1; }};
    long not_raised = 0;
    long wrong = 0;
    for (const Request& p : dynamic_ports()) {
        for (const auto& move : moves) {
            const Request from = at(p, 0, 1);
            Request to = from;
            move(to);
            ask(from);
            ask(from);   //! a second beat, so the change meets a steady request
            if (!clock(true, to).wait) ++not_raised;
            long clocks = 0;
            const uint64_t data = take(to, clocks);
            if (data != answer(to, page_of(to, s_)) || clocks != static_cast<long>(taken_on(to)) - 1) ++wrong;
        }
    }
    check_.dec("A6 a request change on the accepting edge raises wait on the clock it appears", not_raised, 0);
    check_.dec("A6 and its beat is taken on its own clock with the new request's answer", wrong, 0);
}

//! A7: an entry written just before its slot's clock counts; one written on the clock after does not.
void MapBench::slot_clocks() {
    long wrong = 0;
    for (const Request& p : dynamic_ports()) {
        const bool in = p.type == kPortInput;
        const unsigned length = in ? (kPage < in_clusters(p.index) ? kPage : in_clusters(p.index)) : kOutKeys;
        for (unsigned n = 0; n < length; ++n) {
            for (unsigned late = 0; late < 2; ++late) {
                s_ = Stores{};
                ask(at(p, 0, 0));
                for (unsigned c = 0; c < n + 1 + late; ++c) clock(true, at(p, 0, 1));
                if (in) s_.input[in_base(p.index) + n] = 0x80;
                else s_.capture[n] = {0x1000, true, p.index, 0};
                const uint64_t count = ask(at(p, 0, 1)) & 0xFFFF;
                if (count != (late ? 0 : 1)) ++wrong;
            }
        }
    }
    check_.dec("A7 the walk reads each slot once, on that slot's own clock", wrong, 0);
}

//! A8: the map restore holds every answer. The walk does not wait for it.
void MapBench::restore_hold() {
    std::mt19937 rng(0x4844);
    randomise(rng);
    long served = 0;
    long after = 0;
    for (const Request& p : dynamic_ports()) {
        const Request r = at(p, 0, 1);
        const uint64_t want = answer(r, page_of(r, s_));
        ask(at(p, 0, 0));
        s_.hold = true;
        for (unsigned c = 0; c < 2 * taken_on(r); ++c)
            if (!clock(true, r).wait) ++served;
        s_.hold = false;
        const Outputs first = clock(true, r);
        if (first.wait || first.data != want) ++after;
    }
    check_.dec("A8 no beat is taken while the map restore holds the maps", served, 0);
    check_.dec("A8 a beat walked under the hold is taken on the first clock after it", after, 0);
}

//! A9: a reset on the clock before a beat would be taken.
void MapBench::reset_mid_beat() {
    long left = 0;
    long restarted = 0;
    for (const Request& p : dynamic_ports()) {
        const Request r = at(p, 0, 0);   //! a nonzero answer
        ask(at(p, 0, 3));
        ask(r);
        for (unsigned c = 0; c < taken_on(r) - 1; ++c) clock(true, at(p, 0, 1));
        dut_->axis_resetn = 0;
        ref_.reset();
        const Outputs held = clock(true, r);
        ref_.reset();
        dut_->axis_resetn = 1;
        if (!held.wait || held.data != 0) ++left;
        long clocks = 0;
        take(r, clocks);
        if (clocks != static_cast<long>(taken_on(r))) ++restarted;
    }
    check_.dec("A9 a reset during a beat clears the answer", left, 0);
    check_.dec("A9 and the next beat is walked from its first slot", restarted, 0);
}

//! R1: a processor that walks ports, pages and holes, drops its request, and
//! meets store writes, holds and resets, graded beat by beat against the
//! contract: `age` is the clocks its request has been the same, and `read`
//! the page's slots, each kept on its own clock.
void MapBench::random_traffic() {
    std::mt19937 rng(0x7341);
    randomise(rng);
    long wrong = 0;
    long early = 0;
    long late = 0;
    Request r{};
    unsigned age = 1;   //! the reset below leaves the all-zero request registered
    std::vector<uint64_t> read;
    reset();
    for (long c = 0; c < 60000; ++c) {
        if (c % 9001 == 9000) {
            reset();
            r = Request{};
            age = 1;
            read.clear();
        }
        Request next = r;
        if (rng() % (age >= taken_on(r) ? 3 : 200) == 0) {
            next.type = rng() % 16 == 0 ? static_cast<uint16_t>(rng() % 0x12) : rng() % 2 ? kPortInput : kPortOutput;
            next.index = static_cast<uint16_t>(rng() % ((kInPorts > kOutPorts ? kInPorts : kOutPorts) + 1));
            next.page = rng() % 3 == 0 ? static_cast<uint16_t>(rng() % 4) : 0;
            next.sel = rng() % 8 == 0 ? rng() % 4 : 1 + rng() % 2;
            next.rec = rng() % 6;
        }
        age = next == r ? age + 1 : 1;
        if (age == 1) read.clear();
        r = next;
        if (rng() % 8 == 0) randomise_entry(rng);
        if (rng() % (s_.hold ? 30 : 400) == 0) s_.hold = !s_.hold;
        const bool req = rng() % 8 != 0;
        const bool due = age >= taken_on(r) && !s_.hold;
        if (age >= 2 && age - 2 < slots(r))
            if (const Slot m = slot(r, age - 2, s_)) read.push_back(*m);
        const Outputs got = clock(req, r);
        if (req && !got.wait && got.data != answer(r, read)) ++wrong;
        if (req && !got.wait && !due) ++early;
        if (req && got.wait && due) ++late;
    }
    s_.hold = false;
    check_.dec("R1 random: every beat taken carries the map as its walk read it", wrong, 0);
    check_.dec("R1 random: no beat is taken before its walk is served, or under the hold", early, 0);
    check_.dec("R1 random: no beat is held once it is", late, 0);
}

int MapBench::execute() {
    std::printf("== KL_map_query: %u input ports, %u keys, pages of %u; %u output ports, %u capture keys ==\n", kInPorts,
                kInKeys, kPage, kOutPorts, kOutKeys);
    dut_->axis_clk = 0;
    idle_after_reset();
    port_maps();
    pages_and_records();
    entries_not_mapped();
    no_mapping();
    latency();
    change_on_accept();
    slot_clocks();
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
    MapBench bench;
    return bench.execute();
}
