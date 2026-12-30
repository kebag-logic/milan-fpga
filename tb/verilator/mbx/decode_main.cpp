// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// The register decode of KL_mbx against the contract, word by word (#1321).
//
// decode_check.py emits one contract's KL_mbx.sv and, from the same contract,
// decode_table.hpp: what each word of the host window must name. This bench
// puts every word address on the host port and compares
//   W  the write side's decode while a whole write stands there; the bench takes
//      the write away before the edge, so no command is given,
//   R  the read side's decode, in the cycle after a read's request, which a word
//      of a ring that the host reads must not reach and every other word must.
//      Such a word must go to that ring's read port, and to no other's, as that
//      ring's word; and the answer is what stands there. A word that names
//      nothing a host reads answers 0, right after an answer of all ones,
//   S  the read multiplexer's selects in that cycle: the one the contract gives
//      this word, and no other,
//   G  the snapshot behind GM_HI and DOMAIN: the grandmaster changes before each
//      read and each write of every word, and only a read of the interface's own
//      GM_LO takes the new one.
// W and R compare the decodes of the bound-talker, publication and face blocks,
// and a decode's fields only where it names a register; outside they are free.
// W also compares the write port of each transmit ring, which a read, and a
// write with a strobe missing, must leave alone. R does the same for a write,
// whole or with a strobe missing, at the read ports.
// Then the accesses themselves, one a clock: access_checks.hpp. At every edge of
// all of it
//   L8 the answer comes in its own clock: one after the request of a write or of
//      a ring's read, two after a register's read, and in no other.
// The edges are counted once more on their own, for the reader of the record.

#include <array>
#include <cstdint>
#include <cstdio>
#include <memory>
#include <vector>

#include "VKL_mbx.h"
#include "VKL_mbx___024root.h"
#include "access_checks.hpp"
#include "decode_table.hpp"
#include "verilated.h"

namespace {

constexpr unsigned MAX_PRINTED = 5;   // failures printed per check; all are counted
constexpr std::uint32_t ALL_ONES = 0xFFFFFFFFu;

struct Tally {
    const char* name;
    unsigned cases = 0;
    unsigned checked = 0;
    unsigned failed = 0;
    std::vector<bool> open{};   // by number: this case has begun and has compared nothing yet
    std::vector<bool> seen{};   // by number: this case has compared something
    std::size_t now = 0;

    // The comparisons from here on belong to this case. decode_check.py knows from the contract how many different
    // cases each check has, whatever the design answers.
    void attempt(std::size_t which) {
        if (which >= seen.size()) {
            open.resize(which + 1u);
            seen.resize(which + 1u);
        }
        open[which] = !seen[which];
        now = which;
    }

    void expect(bool ok, unsigned offset, const char* what, unsigned got, unsigned want) {
        ++checked;
        if (now < open.size() && open[now]) {
            open[now] = false;
            seen[now] = true;
            ++cases;
        }
        if (ok) return;
        if (++failed <= MAX_PRINTED)
            std::printf("  offset 0x%04x: %s is %u, wanted %u\n", offset, what, got, want);
    }

    bool report() const {
        std::printf("[%s] %s: %u cases, %u comparisons, %u wrong\n", failed ? "FAIL" : "PASS", name, cases, checked,
                    failed);
        return failed == 0;
    }
};

// One side's decode of the three blocks, as KL_mbx names it.
struct Decode {
    unsigned bnd_at, bnd_if, bnd_entry, bnd_reg;
    unsigned pub_at, pub_src, pub_sink, pub_if, pub_s, pub_k, pub_reg;
    unsigned face_at, face_area, face_if, face_s, face_k, face_reg;
};

Decode write_side_of(const VKL_mbx___024root* r) {
    return {r->KL_mbx__DOT__bnd_at_w,    r->KL_mbx__DOT__bnd_if_w,  r->KL_mbx__DOT__bnd_entry_w,
            r->KL_mbx__DOT__bnd_reg_w,   r->KL_mbx__DOT__pub_at_w,  r->KL_mbx__DOT__pub_src_w,
            r->KL_mbx__DOT__pub_sink_w,  r->KL_mbx__DOT__pub_if_w,  r->KL_mbx__DOT__pub_s_w,
            r->KL_mbx__DOT__pub_k_w,     r->KL_mbx__DOT__pub_reg_w, r->KL_mbx__DOT__face_at_w,
            r->KL_mbx__DOT__face_area_w, r->KL_mbx__DOT__face_if_w, r->KL_mbx__DOT__face_s_w,
            r->KL_mbx__DOT__face_k_w,    r->KL_mbx__DOT__face_reg_w};
}

Decode read_side_of(const VKL_mbx___024root* r) {
    return {r->KL_mbx__DOT__rd_bnd_at_w,    r->KL_mbx__DOT__rd_bnd_if_w,  r->KL_mbx__DOT__rd_bnd_entry_w,
            r->KL_mbx__DOT__rd_bnd_reg_w,   r->KL_mbx__DOT__rd_pub_at_w,  r->KL_mbx__DOT__rd_pub_src_w,
            r->KL_mbx__DOT__rd_pub_sink_w,  r->KL_mbx__DOT__rd_pub_if_w,  r->KL_mbx__DOT__rd_pub_s_w,
            r->KL_mbx__DOT__rd_pub_k_w,     r->KL_mbx__DOT__rd_pub_reg_w, r->KL_mbx__DOT__rd_face_at_w,
            r->KL_mbx__DOT__rd_face_area_w, r->KL_mbx__DOT__rd_face_if_w, r->KL_mbx__DOT__rd_face_s_w,
            r->KL_mbx__DOT__rd_face_k_w,    r->KL_mbx__DOT__rd_face_reg_w};
}

void compare(Tally& t, unsigned offset, const Decode& d, const Named& want) {
    t.expect(d.bnd_at == (want.block == BOUND), offset, "bnd_at", d.bnd_at, want.block == BOUND);
    t.expect(d.pub_at == (want.block == PUBLICATION), offset, "pub_at", d.pub_at, want.block == PUBLICATION);
    t.expect(d.face_at == (want.block == FACE), offset, "face_at", d.face_at, want.block == FACE);
    if (want.block == BOUND) {
        t.expect(d.bnd_if == want.interface, offset, "bnd_if", d.bnd_if, want.interface);
        t.expect(d.bnd_entry == want.entry, offset, "bnd_entry", d.bnd_entry, want.entry);
        t.expect(d.bnd_reg == want.reg, offset, "bnd_reg", d.bnd_reg, want.reg);
    } else if (want.block == PUBLICATION) {
        t.expect(d.pub_if == want.interface, offset, "pub_if", d.pub_if, want.interface);
        t.expect(d.pub_src == (want.area == SOURCE), offset, "pub_src", d.pub_src, want.area == SOURCE);
        t.expect(d.pub_sink == (want.area == SINK), offset, "pub_sink", d.pub_sink, want.area == SINK);
        t.expect(d.pub_reg == want.reg, offset, "pub_reg", d.pub_reg, want.reg);
        if (want.area == SOURCE) t.expect(d.pub_s == want.entry, offset, "pub_s", d.pub_s, want.entry);
        if (want.area == SINK) t.expect(d.pub_k == want.entry, offset, "pub_k", d.pub_k, want.entry);
    } else if (want.block == FACE) {
        t.expect(d.face_if == want.interface, offset, "face_if", d.face_if, want.interface);
        t.expect(d.face_area == want.area, offset, "face_area", d.face_area, want.area);
        t.expect(d.face_reg == want.reg, offset, "face_reg", d.face_reg, want.reg);
        if (want.area == SOURCE) t.expect(d.face_s == want.entry, offset, "face_s", d.face_s, want.entry);
        if (want.area == SINK) t.expect(d.face_k == want.entry, offset, "face_k", d.face_k, want.entry);
    }
}

// A value of its own for every word of every ring that the host reads.
std::uint32_t mark(unsigned ring, unsigned word) { return 0x9E3779B9u * ((ring + 1u) * WORDS + word); }

// An access stands on the port. Only a write with all its strobes may write a ring.
void compare_ring_writes(Tally& t, unsigned offset, const VKL_mbx___024root* r, bool whole_write, std::uint32_t data) {
    const Named& want = NAMED[offset / 4u];
    for (int c = 0; c < CHANNELS; ++c) {
        const RingPort got = ring_write(r, c);
        const bool here = whole_write && want.written == c;
        t.expect(got.enable == here, offset, "a transmit ring's write enable", got.enable, here);
        if (!here) continue;
        t.expect(got.word == want.word, offset, "its word", got.word, want.word);
        t.expect(got.data == data, offset, "its data", got.data, data);
    }
}

// An access stands on the port. Only a read may read a ring.
void compare_ring_reads(Tally& t, unsigned offset, const VKL_mbx___024root* r, bool reads) {
    const Named& want = NAMED[offset / 4u];
    for (int n = 0; n < READ_RINGS; ++n) {
        const RingPort got = ring_read(r, n);
        const bool here = reads && want.read == n;
        t.expect(got.enable == here, offset, "a ring's read enable", got.enable, here);
        if (here) t.expect(got.word == want.word, offset, "its word", got.word, want.word);
    }
}

class Bench {
public:
    Bench() : top_(std::make_unique<VKL_mbx>()) { reset(); }

    void reset() {
        hold_reset(true);
        for (int i = 0; i < 4; ++i) tick();
        hold_reset(false);
        tick();
    }

    void hold_reset(bool held) { top_->rst_n = !held; }

    VKL_mbx___024root* root() { return top_->rootp; }

    // The request stands on the port, the edge has not come yet.
    void request(unsigned offset, bool write, std::uint32_t data, unsigned strobes = 0xFu) {
        top_->host_req_i = 1;
        top_->host_we_i = write;
        top_->host_be_i = strobes;
        top_->host_addr_i = offset / 4u;
        top_->host_wdata_i = data;
        top_->eval();
    }

    // A frame's byte stands on the ingress stream until the edge; true when the mailbox takes it at that edge.
    bool offer(std::uint8_t byte, bool last) {
        top_->rx_valid_i = 1;
        top_->rx_data_i = byte;
        top_->rx_last_i = last;
        top_->eval();
        return top_->rx_ready_o;
    }

    // The grandmaster's identity and domain as the datapath holds them for one interface. No event comes with them.
    void show_grandmaster(unsigned interface, std::uint64_t identity, std::uint32_t domain) {
        for (unsigned k = 0; k < 64u; ++k) event_bit(GRANDMASTER[interface].identity_lsb + k, (identity >> k) & 1u);
        for (unsigned k = 0; k < DOMAIN_BITS; ++k) event_bit(GRANDMASTER[interface].domain_lsb + k, (domain >> k) & 1u);
        top_->eval();
    }

    bool answered() const { return top_->host_ack_o; }
    std::uint32_t answer() const { return top_->host_rdata_o; }
    bool irq() const { return top_->irq_o; }

    // One edge; then the request is gone and the port's fields carry what no access may use.
    void tick() {
        ++clocks_;
        const bool asked = top_->host_req_i && top_->rst_n;
        const unsigned word = top_->host_addr_i;
        const bool register_read = asked && !top_->host_we_i && NAMED[word].read < 0;
        const bool due = top_->rst_n && ((asked && !register_read) || read_waits_);
        read_waits_ = register_read;
        top_->clk_i = 1;
        top_->eval();
        answers_.attempt(edges_++);
        answers_.expect(top_->host_ack_o == due, word * 4u, "the answer after this clock's edge", top_->host_ack_o,
                        due);
        top_->clk_i = 0;
        top_->eval();
        top_->rx_valid_i = 0;
        top_->host_req_i = 0;
        top_->host_we_i = 1;
        top_->host_be_i = 0xF;
        top_->host_addr_i = ~top_->host_addr_i;
        top_->host_wdata_i = ~top_->host_wdata_i;
        top_->eval();
    }

    const Tally& answers() const { return answers_; }
    unsigned clocks() const { return clocks_; }

private:
    void event_bit(unsigned at, bool value) {
        const std::uint32_t bit = 1u << (at % 32u);
        top_->evt_i[at / 32u] = (top_->evt_i[at / 32u] & ~bit) | (value ? bit : 0u);
    }

    std::unique_ptr<VKL_mbx> top_;
    Tally answers_{"L8 every request is answered in its own clock, and nothing else is"};
    std::size_t edges_ = 0;
    unsigned clocks_ = 0;       // every edge, whether L8 looks at it or not
    bool read_waits_ = false;   // a register's read had its first edge
};

// One access, with no other near it: what a read gives.
std::uint32_t access_alone(Bench& b, unsigned offset, bool write) {
    b.request(offset, write, 0u);
    b.tick();
    b.tick();
    const std::uint32_t value = b.answer();
    b.tick();
    return value;
}

struct Identity {
    std::uint64_t id = 0;
    std::uint32_t domain = 0;
};

// G. Neither the identity nor the domain that comes is ever the one the snapshot holds.
void snapshots(Bench& b, Tally& t) {
    std::array<Identity, INTERFACES> now{}, held{};
    std::uint32_t changes = 0;
    const auto change = [&] {
        for (unsigned i = 0; i < INTERFACES; ++i) {
            ++changes;
            now[i] = {0x9E3779B97F4A7C15ull * changes, held[i].domain ^ (1u + changes % ((1u << DOMAIN_BITS) - 1u))};
            b.show_grandmaster(i, now[i].id, now[i].domain);
        }
    };
    b.reset();
    change();
    for (unsigned i = 0; i < INTERFACES; ++i) access_alone(b, GRANDMASTER[i].gm_lo, false);
    held = now;
    for (const bool write : {false, true}) {
        for (unsigned word = 0; word < WORDS; ++word) {
            const unsigned offset = word * 4u;
            t.attempt((write ? WORDS : 0u) + word);
            change();
            const std::uint32_t got = access_alone(b, offset, write);
            for (unsigned i = 0; i < INTERFACES; ++i) {
                const Grandmaster& at = GRANDMASTER[i];
                if (!write && offset == at.gm_lo) {
                    held[i] = now[i];
                    t.expect(got == static_cast<std::uint32_t>(now[i].id), offset, "GM_LO", got,
                             static_cast<std::uint32_t>(now[i].id));
                }
                const std::uint32_t high = access_alone(b, at.gm_hi, false);
                const std::uint32_t domain = access_alone(b, at.domain, false);
                t.expect(high == held[i].id >> 32, offset, "GM_HI after an access here", high,
                         static_cast<std::uint32_t>(held[i].id >> 32));
                t.expect(domain == held[i].domain, offset, "DOMAIN after an access here", domain, held[i].domain);
            }
        }
    }
}

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    Bench b;
    Tally write_side{"W the write side names what the contract says"};
    Tally read_side{"R the read side names what the contract says"};
    Tally selects{"S each read select is set at its register's offsets only"};
    Tally snapshot{"G only a read of GM_LO takes the grandmaster's snapshot"};

    // An identity word reads 0 until it is written, and its select says so: write them all first.
    for (unsigned word = 0; word < WORDS; ++word) {
        const Named& want = NAMED[word];
        if (want.block != BOUND) continue;
        b.request(word * 4u, true, 1u);
        b.tick();
        b.tick();
    }
    for (int ring = 0; ring < READ_RINGS; ++ring)
        for (unsigned word = 0; word < READ_RING_WORDS[ring]; ++word) ring_fill(b.root(), ring, word, mark(ring, word));
    b.request(OWN_EID_HI, true, ALL_ONES);
    b.tick();

    for (unsigned word = 0; word < WORDS; ++word) {
        const unsigned offset = word * 4u;
        const Named& want = NAMED[word];
        const bool answers_zero = !want.readable && want.read < 0;
        write_side.attempt(word);
        read_side.attempt(word);
        if (answers_zero) {
            const std::uint32_t before = access_alone(b, OWN_EID_HI, false);
            read_side.expect(before == ALL_ONES, OWN_EID_HI, "the answer ahead of an empty word's", before, ALL_ONES);
        }
        const std::uint32_t data = mark(0u, word);
        b.request(offset, true, data);
        compare(write_side, offset, write_side_of(b.root()), want);
        compare_ring_writes(write_side, offset, b.root(), true, data);
        compare_ring_reads(read_side, offset, b.root(), false);
        for (unsigned strobes = 0; strobes < 0xFu; ++strobes) {
            b.request(offset, true, data, strobes);
            compare_ring_writes(write_side, offset, b.root(), false, data);
            compare_ring_reads(read_side, offset, b.root(), false);
        }
        b.request(offset, false, data);
        compare_ring_writes(write_side, offset, b.root(), false, data);
        compare_ring_reads(read_side, offset, b.root(), true);
        b.tick();
        const bool answered = b.root()->KL_mbx__DOT__rd_q_r;
        read_side.expect(answered == (want.read < 0), offset, "a register read in its second clock", answered,
                         want.read < 0);
        if (want.read >= 0) {
            const std::uint32_t stands = mark(want.read, want.word);
            read_side.expect(b.answer() == stands, offset, "the answer, the ring's word", b.answer(), stands);
        }
        if (answered) compare(read_side, offset, read_side_of(b.root()), want);
        unsigned selected = 0;
        for (unsigned k = 0; k < TERMS; ++k) {
            const bool set = answered && ((b.root()->KL_mbx__DOT__rd_hit_w[k / 32u] >> (k % 32u)) & 1u);
            selected += set ? 1u : 0u;
            selects.attempt(std::size_t{word} * TERMS + k);
            selects.expect(set == (want.term == static_cast<int>(k)), offset, TERM_NAMES[k], set, !set);
        }
        selects.expect(selected == (want.readable ? 1u : 0u), offset, "the number of selects", selected, want.readable);
        b.tick();
        if (answers_zero) read_side.expect(b.answer() == 0u, offset, "the answer of an empty word", b.answer(), 0u);
        b.tick();
    }

    snapshots(b, snapshot);
    AccessChecks<Bench, Tally> access{b};
    bool ok = write_side.report();
    ok = read_side.report() && ok;
    ok = selects.report() && ok;
    ok = snapshot.report() && ok;
    ok = access.run() && ok;
    ok = b.answers().report() && ok;
    std::printf("clocks: %u\n", b.clocks());
    return ok ? 0 : 1;
}
