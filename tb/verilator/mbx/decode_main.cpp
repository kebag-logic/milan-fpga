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
//      of a ring that the host reads must not reach and every other word must,
//   S  the read multiplexer's selects in that cycle: the one the contract gives
//      this word, and no other.
// W and R compare the decodes of the bound-talker, publication and face blocks,
// and a decode's fields only where it names a register; outside they are free.
// W also compares the write port of each transmit ring.
// Then the accesses themselves, one a clock: access_checks.hpp. At every edge of
// all of it
//   L8 the answer comes in its own clock: one after the request of a write or of
//      a ring's read, two after a register's read, and in no other.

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

struct Tally {
    const char* name;
    unsigned cases = 0;
    unsigned checked = 0;
    unsigned failed = 0;
    std::vector<bool> seen{};   // the cases tried, by number

    // decode_check.py knows from the contract how many different cases each check has, whatever the design answers.
    void attempt(std::size_t which) {
        if (which >= seen.size()) seen.resize(which + 1u);
        cases += seen[which] ? 0u : 1u;
        seen[which] = true;
    }

    void expect(bool ok, unsigned offset, const char* what, unsigned got, unsigned want) {
        ++checked;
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

    bool answered() const { return top_->host_ack_o; }
    std::uint32_t answer() const { return top_->host_rdata_o; }
    bool irq() const { return top_->irq_o; }

    // One edge; then the request is gone and the port's fields carry what no access may use.
    void tick() {
        const bool asked = top_->host_req_i && top_->rst_n;
        const unsigned word = top_->host_addr_i;
        const bool register_read = asked && !top_->host_we_i && !NAMED[word].ring;
        const bool due = top_->rst_n && ((asked && !register_read) || read_waits_);
        read_waits_ = register_read;
        top_->clk_i = 1;
        top_->eval();
        answers_.attempt(edges_++);
        answers_.expect(top_->host_ack_o == due, word * 4u, "the answer after this clock's edge", top_->host_ack_o, due);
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

private:
    std::unique_ptr<VKL_mbx> top_;
    Tally answers_{"L8 every request is answered in its own clock, and nothing else is"};
    std::size_t edges_ = 0;
    bool read_waits_ = false;   // a register's read had its first edge
};

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    Bench b;
    Tally write_side{"W the write side names what the contract says"};
    Tally read_side{"R the read side names what the contract says"};
    Tally selects{"S each read select is set at its register's offsets only"};

    // An identity word reads 0 until it is written, and its select says so: write them all first.
    for (unsigned word = 0; word < WORDS; ++word) {
        const Named& want = NAMED[word];
        if (want.block != BOUND) continue;
        b.request(word * 4u, true, 1u);
        b.tick();
        b.tick();
    }

    for (unsigned word = 0; word < WORDS; ++word) {
        const unsigned offset = word * 4u;
        const Named& want = NAMED[word];
        write_side.attempt(word);
        b.request(offset, true, 0u);
        compare(write_side, offset, write_side_of(b.root()), want);
        for (int c = 0; c < CHANNELS; ++c) {
            const RingWrite got = ring_write(b.root(), c);
            write_side.expect(got.enable == (want.written == c), offset, "a transmit ring's write enable", got.enable,
                              want.written == c);
            if (want.written == c) write_side.expect(got.word == want.word, offset, "its word", got.word, want.word);
        }
        read_side.attempt(word);
        b.request(offset, false, 0u);
        b.tick();
        const bool answered = b.root()->KL_mbx__DOT__rd_q_r;
        read_side.expect(answered != want.ring, offset, "a register read in its second clock", answered, !want.ring);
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
        b.tick();
    }

    AccessChecks<Bench, Tally> access{b};
    bool ok = write_side.report();
    ok = read_side.report() && ok;
    ok = selects.report() && ok;
    ok = access.run() && ok;
    ok = b.answers().report() && ok;
    return ok ? 0 : 1;
}
