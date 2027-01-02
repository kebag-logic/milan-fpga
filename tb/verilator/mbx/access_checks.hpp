// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// The register access of KL_mbx at its host port, clock by clock (#1321).
//
// A write is decoded in the clock of its request and done in the next one (#1424), and a
// read is decoded one clock after its request. These checks put requests on successive
// clocks, closer than a bus adapter can, and require that no access sees the one
// before it half done. Each has a verdict of its own:
//   L1  a register written and read at the next clock gives the new value
//   L2  writes at every clock each land, in the rising order of the registers and in
//       the falling one, and the later of two to one register stays
//   L3  a write that opens, refuses, clears or releases shows in the status read
//       at the next clock. A GO that is refused and a write with a strobe missing, one
//       clock apart, count twice
//   L4  a write asked for in any clock of a reset, or in the last one before it,
//       is gone after it, and one in the first clock after it lands
//   L5  irq_o rises three clocks after the write that sets its cause or its enable, and
//       falls three clocks after the one that clears it. The contract gives no number:
//       the register changes at the end of the clock after the write's, and irq_o has a
//       register behind it. One clock more would be a new stage
//   L6  a MAAP frame that ends with its range is judged by the range as written up
//       to the clock before its last byte; a write in the clock of that byte is too late
//   L7  a write moves its own register only, whether the others hold zeros or ones and
//       whether it writes zeros or ones: no word that stores nothing moves a register,
//       and no stored register moves another. The registers are read after each group
//       of writes, not after each write. A write to a stored register does nothing that
//       a command does. A write with a strobe missing moves nothing and gives no command,
//       whichever strobes are there. A read of any word moves no register and gives no
//       command, and a word without a register answers 0 right after another answer
//   P   a stored register read behind a read of any other gives its own word alone:
//       one holds ones and each other every second bit, for every ordered pair. The
//       answer is the OR of several registers, and one that keeps an older word would
//       show in it, also one that keeps it only while a word that is not zero is read
//   Z   a reset of one clock clears the answer, whichever register was read before it: the
//       data port gives 0 from that clock's edge until something is asked for again
#pragma once

#include <array>
#include <cstdint>
#include <iterator>
#include <vector>

#include "decode_table.hpp"
#include "frames.hpp"

template <class Bench, class Tally>
class AccessChecks {
public:
    explicit AccessChecks(Bench& b) : b_(b) {}

    bool run() {
        read_after_write();
        writes_every_clock();
        status_after_write();
        reset_meets_write();
        interrupt_follows();
        range_meets_verdict();
        each_write_moves_its_own();
        read_behind_read();
        reset_clears_the_answer();
        bool ok = true;
        for (const Tally& t : tallies_) ok = t.report() && ok;
        return ok;
    }

private:
    // A pattern of its own for every register and use, in the register's stored bits only.
    static std::uint32_t pattern(unsigned k, std::uint32_t salt) {
        return (0x9E3779B9u * (k + 1u)) ^ salt;
    }

    void write(unsigned offset, std::uint32_t value, unsigned strobes = 0xFu) {
        b_.request(offset, true, value, strobes);
        b_.tick();
    }

    // A write with no access near it, for a check that is not about accesses close together.
    void set_up(unsigned offset, std::uint32_t value) {
        write(offset, value);
        b_.tick();
        b_.tick();
    }

    // Asked for at once; the value is on the port two clocks after its request.
    std::uint32_t read(unsigned offset) {
        b_.request(offset, false, 0u);
        b_.tick();
        b_.tick();
        now_->expect(b_.answered(), offset, "the answer two clocks after a register read", b_.answered(), 1u);
        const std::uint32_t value = b_.answer();
        b_.tick();
        return value;
    }

    void expect_value(unsigned offset, std::uint32_t want, const char* what) {
        const std::uint32_t got = read(offset);
        now_->expect(got == want, offset, what, got, want);
    }

    void expect_stored(unsigned k, std::uint32_t written, const char* what) {
        expect_value(STORED[k].offset, written & STORED[k].mask, what);
    }

    void expect_bit(unsigned offset, std::uint32_t bit, bool want, const char* what) {
        const bool got = (read(offset) & bit) != 0u;
        now_->expect(got == want, offset, what, got, want);
    }

    void read_after_write() {
        now_ = &tallies_[0];
        b_.reset();
        for (const std::uint32_t salt : {0u, 0xFFFFFFFFu}) {
            for (unsigned k = 0; k < STORED_WORDS; ++k) {
                now_->attempt(2u * k + (salt & 1u));
                write(STORED[k].offset, pattern(k, salt));
                expect_stored(k, pattern(k, salt), "L1 a register read one clock after its write");
            }
        }
    }

    void writes_every_clock() {
        now_ = &tallies_[1];
        b_.reset();
        for (unsigned k = 0; k < STORED_WORDS; ++k) write(STORED[k].offset, pattern(k, 0x5A5A5A5Au));
        for (unsigned k = 0; k < STORED_WORDS; ++k) {
            now_->attempt(2u * k);
            expect_stored(k, pattern(k, 0x5A5A5A5Au), "L2 a register written in a run of writes at every clock");
        }
        for (unsigned k = STORED_WORDS; k-- > 0;) write(STORED[k].offset, ~pattern(k, 0x5A5A5A5Au));
        for (unsigned k = 0; k < STORED_WORDS; ++k) {
            now_->attempt(2u * STORED_WORDS + k);
            expect_stored(k, ~pattern(k, 0x5A5A5A5Au), "L2 a register written in a run of writes in the falling order");
        }
        for (unsigned k = 0; k < STORED_WORDS; ++k) {
            now_->attempt(2u * k + 1u);
            write(STORED[k].offset, pattern(k, 0u));
            write(STORED[k].offset, ~pattern(k, 0u));
            expect_stored(k, ~pattern(k, 0u), "L2 a register written at two successive clocks");
        }
    }

    void status_after_write() {
        now_ = &tallies_[2];
        unsigned number = 0;   // of the case
        for (const Commit& c : COMMITS) {
            now_->attempt(number++);
            b_.reset();
            write(c.go, c.go_bit);
            expect_bit(c.status, c.busy_bit, true, "L3 BUSY one clock after its GO");
            now_->attempt(number++);
            b_.reset();
            write(c.go, c.go_bit);
            write(c.go, c.go_bit);   // refused: the first one holds
            expect_value(BUS_ERR, 1u, "L3 BUS_ERR after a GO at each of two clocks");
            now_->attempt(number++);
            b_.reset();
            write(c.go, c.go_bit);
            write(c.go, c.go_bit);
            write(STORED[0].offset, 0u, 0x3u);
            expect_value(BUS_ERR, 2u, "L3 BUS_ERR after a refused GO and, a clock later, a partial strobe");
        }
        b_.reset();
        now_->attempt(number++);
        write(STORED[0].offset, 0u, 0x3u);
        expect_bit(IRQ_STATUS, ERR_BIT, true, "L3 ERR one clock after a partial strobe");
        now_->attempt(number++);
        write(IRQ_STATUS, ERR_BIT);
        expect_bit(IRQ_STATUS, ERR_BIT, false, "L3 ERR one clock after its clear");
        now_->attempt(number++);
        write(EVT_TAIL, 1u);
        expect_bit(IRQ_STATUS, EVT_BIT, true, "L3 EVT one clock after the tail left the head");
        now_->attempt(number++);
        write(EVT_TAIL, 0u);
        expect_bit(IRQ_STATUS, EVT_BIT, false, "L3 EVT one clock after the tail met the head");
    }

    // Clock 0 is the last one before a reset of RESET clocks, clock RESET + 1 the first one after it.
    void reset_meets_write() {
        now_ = &tallies_[3];
        constexpr unsigned RESET = 3;
        unsigned number = 0;   // of the case
        for (unsigned at = 0; at <= RESET + 1u; ++at) {
            const bool lands = at == RESET + 1u;
            for (unsigned k = 0; k < STORED_WORDS; ++k) {
                now_->attempt(number++);
                write_around_a_reset(STORED[k].offset, 0xFFFFFFFFu, at, RESET);
                expect_stored(k, lands ? 0xFFFFFFFFu : 0u, "L4 a register written in a clock of a reset");
            }
            for (const Commit& c : COMMITS) {
                now_->attempt(number++);
                write_around_a_reset(c.go, c.go_bit, at, RESET);
                expect_bit(c.status, c.busy_bit, lands, "L4 BUSY after a reset");
            }
            now_->attempt(number++);
            write_around_a_reset(STORED[0].offset, 0xFFFFFFFFu, at, RESET, 0x3u);
            expect_value(BUS_ERR, lands ? 1u : 0u, "L4 BUS_ERR after a reset");
        }
    }

    void write_around_a_reset(unsigned offset, std::uint32_t value, unsigned at, unsigned length,
                              unsigned strobes = 0xFu) {
        for (unsigned clock = 0; clock <= length + 1u; ++clock) {
            b_.hold_reset(clock >= 1u && clock <= length);
            if (clock == at) b_.request(offset, true, value, strobes);
            b_.tick();
        }
    }

    void interrupt_follows() {
        now_ = &tallies_[4];
        constexpr std::uint32_t PARTIAL = 0x3u;   // strobes that the mailbox refuses, which sets ERR
        b_.reset();
        set_up(IRQ_ENABLE, ERR_BIT);
        irq_after(0u, true, STORED[0].offset, 0u, PARTIAL, "L5 the clocks from the write that sets the cause");
        irq_after(1u, false, IRQ_STATUS, ERR_BIT, 0xFu, "L5 the clocks from the write that clears the cause");
        irq_after(2u, true, STORED[0].offset, 0u, PARTIAL, "L5 the clocks from the write that sets the cause again");
        irq_after(3u, false, IRQ_ENABLE, 0u, 0xFu, "L5 the clocks from the write that takes the enable away");
        irq_after(4u, true, IRQ_ENABLE, ERR_BIT, 0xFu, "L5 the clocks from the write that gives the enable");
    }

    // irq_o has the other level before this write, and `level` three clocks after its request.
    void irq_after(unsigned number, bool level, unsigned offset, std::uint32_t value, unsigned strobes,
                   const char* what) {
        now_->attempt(number);
        now_->expect(b_.irq() != level, offset, "L5 irq_o before the write", b_.irq(), !level);
        b_.request(offset, true, value, strobes);
        unsigned clocks = 0;
        while (b_.irq() != level && clocks < 10u) {
            b_.tick();
            ++clocks;
        }
        now_->expect(clocks == 3u, offset, what, clocks, 3u);
        for (int i = 0; i < 4; ++i) b_.tick();
        now_->expect(b_.irq() == level, offset, "L5 irq_o some clocks later", b_.irq(), level);
    }

    // One write of the range at each clock around the frame's last byte: it takes the range away, or gives it.
    // Two registers stand between the write and the range test: the write's own (#1424) and the range's. One more
    // stands between that test and the verdict (#1316).
    void range_meets_verdict() {
        now_ = &tallies_[5];
        constexpr int AROUND = 6;
        constexpr int LAST_IN_TIME = -1;   // the clock before the last byte
        constexpr std::uint32_t COUNT = 8;
        const int last_byte = probe_beside_write(NO_WRITE, COUNT, COUNT).last_byte;
        now_->expect(last_byte > AROUND, MAAP_COUNT, "L6 the frame's last byte is taken", last_byte > AROUND, 1u);
        unsigned number = 0;   // of the case
        for (const bool gives : {false, true}) {
            for (int at = -AROUND; at <= AROUND; ++at) {
                now_->attempt(number++);
                const Probe probe = probe_beside_write(last_byte + at, gives ? 0u : COUNT, gives ? COUNT : 0u);
                const std::uint32_t want = (at <= LAST_IN_TIME) == gives ? 1u : 0u;
                now_->expect(probe.last_byte == last_byte, MAAP_COUNT, "L6 the clock of the last byte",
                              static_cast<std::uint32_t>(probe.last_byte), static_cast<std::uint32_t>(last_byte));
                now_->expect(probe.passed == want, MAAP_COUNT,
                              gives ? "L6 frames passed, the range given beside the last byte"
                                    : "L6 frames passed, the range taken away beside the last byte",
                              probe.passed, want);
            }
        }
    }

    // Four rounds: the registers hold zeros or ones, and the writes carry zeros or ones. So a write that sets another
    // register shows, one that clears it does too, in a register of one bit as well.
    void each_write_moves_its_own() {
        now_ = &tallies_[6];
        unsigned first_case = 0;
        for (const std::uint32_t held : {0u, 0xFFFFFFFFu}) {
            for (const std::uint32_t data : {0u, 0xFFFFFFFFu}) {
                each_write_beside(held, data, first_case);
                first_case += 4u * WORDS + 5u * STORED_WORDS;
                stored_writes_give_no_command(held, data, first_case);
                first_case += WORDS;
            }
            for (unsigned strobes = 0; strobes < 0xFu; ++strobes) {
                refused_writes(held, strobes, first_case);
                first_case += STORED_WORDS + static_cast<unsigned>(std::size(COMMITS)) + 2u;
            }
        }
    }

    // Every register that a write does not set, ERR among them, stays as it was. The doorbells are left out: a tail
    // or a head that moves has its effect on the status by right.
    void stored_writes_give_no_command(std::uint32_t held, std::uint32_t data, unsigned first) {
        std::vector<bool> stores(WORDS);
        for (const Stored& s : STORED) stores[s.offset / 4u] = true;
        fill(held);
        write(STORED[0].offset, held, 0x3u);   // refused: it sets ERR
        std::vector<std::uint32_t> before(WORDS);
        for (unsigned word = 0; word < WORDS; ++word)
            if (NAMED[word].readable && !stores[word]) before[word] = read(word * 4u);
        now_->attempt(first + IRQ_STATUS / 4u);
        now_->expect((before[IRQ_STATUS / 4u] & ERR_BIT) != 0u, IRQ_STATUS, "L7 ERR before the writes",
                     before[IRQ_STATUS / 4u], ERR_BIT);
        for (const Stored& s : STORED)
            if (!s.doorbell) set_up(s.offset, data);
        for (unsigned word = 0; word < WORDS; ++word) {
            if (!NAMED[word].readable || stores[word]) continue;
            now_->attempt(first + word);
            expect_value(word * 4u, before[word], "L7 a status after writes to the stored registers");
        }
    }

    // Each stored register, each GO and the timer's command are written with these strobes only. A timer armed here
    // would expire at once: its deadline is now, or lies behind. Its event shows while the registers hold zeros; with
    // ones EVT_TAIL leaves the event ring no room.
    void refused_writes(std::uint32_t held, unsigned strobes, unsigned first) {
        fill(held);
        unsigned refused = 0;
        const auto refuse = [&](unsigned offset, std::uint32_t value) {
            write(offset, value, strobes);
            ++refused;
        };
        for (const Stored& s : STORED) refuse(s.offset, ~held);
        for (const Commit& c : COMMITS) refuse(c.go, c.go_bit);
        refuse(TMR_CMD, ARM_TIMER_0);
        for (unsigned k = 0; k < STORED_WORDS; ++k) {
            now_->attempt(first++);
            expect_stored(k, held, "L7 a stored register after a write with a strobe missing");
        }
        for (const Commit& c : COMMITS) {
            now_->attempt(first++);
            expect_bit(c.status, c.busy_bit, false, "L7 BUSY after a GO with a strobe missing");
        }
        now_->attempt(first++);
        expect_value(EVT_HEAD, 0u, "L7 EVT_HEAD after a timer's command with a strobe missing");
        now_->attempt(first);
        expect_value(BUS_ERR, refused, "L7 BUS_ERR after writes with a strobe missing");
    }

    // Reads every word, with `data` on the write port. A word without a register has to answer 0: ID, which is never 0,
    // is read right before it, so an answer kept from the read before shows.
    void read_every_word(std::uint32_t data, unsigned first) {
        for (unsigned word = 0; word < WORDS; ++word) {
            const bool empty = !NAMED[word].readable && NAMED[word].read < 0;
            now_->attempt(first + word);
            if (empty) {
                const std::uint32_t id = read(ID);
                now_->expect(id != 0u, ID, "L7 ID, read before a word without a register", id, 1u);
            }
            b_.request(word * 4u, false, data);
            b_.tick();
            b_.tick();
            if (empty) now_->expect(b_.answer() == 0u, word * 4u, "L7 a word without a register", b_.answer(), 0u);
            b_.tick();
        }
    }

    // One round. Its cases are numbered from `first` on: each word's write, the falling writes of the stored registers,
    // each word's look, four looks at each stored register, each word's read, and each word's look after the reads.
    void each_write_beside(std::uint32_t held, std::uint32_t data, unsigned first) {
        const unsigned falling = first + WORDS;
        const unsigned looks = falling + STORED_WORDS;
        const unsigned stored_looks = looks + WORDS;
        const unsigned reads = stored_looks + 4u * STORED_WORDS;
        const unsigned looks_after_reads = reads + WORDS;
        std::vector<bool> stores(WORDS), acts(WORDS);
        for (const Stored& s : STORED) stores[s.offset / 4u] = true;
        for (const unsigned offset : ACTING) acts[offset / 4u] = true;

        fill(held);
        write(STORED[0].offset, held, 0x3u);   // refused: it sets ERR
        std::vector<std::uint32_t> before(WORDS);
        for (unsigned word = 0; word < WORDS; ++word) before[word] = NAMED[word].readable ? read(word * 4u) : 0u;
        now_->attempt(looks_after_reads + IRQ_STATUS / 4u);
        now_->expect((before[IRQ_STATUS / 4u] & ERR_BIT) != 0u, IRQ_STATUS, "L7 ERR before the reads",
                     before[IRQ_STATUS / 4u], ERR_BIT);
        for (unsigned k = 0; k < STORED_WORDS; ++k) {
            now_->attempt(stored_looks + 3u * STORED_WORDS + k);
            const unsigned offset = STORED[k].offset;
            now_->expect(before[offset / 4u] == (held & STORED[k].mask), offset,
                         "L7 a stored register before the reads", before[offset / 4u], held & STORED[k].mask);
        }
        read_every_word(data, reads);
        for (unsigned word = 0; word < WORDS; ++word) {
            if (!NAMED[word].readable) continue;
            now_->attempt(looks_after_reads + word);
            expect_value(word * 4u, before[word], "L7 a register after a read of every word");
        }
        for (unsigned word = 0; word < WORDS; ++word)
            if (!stores[word] && !acts[word]) write_one(word, data, first + word);
        for (unsigned word = 0; word < WORDS; ++word) {
            if (!NAMED[word].readable) continue;
            now_->attempt(looks + word);
            expect_value(word * 4u, before[word], "L7 a register after writes to every hole and read-only word");
        }
        for (unsigned word = 0; word < WORDS; ++word)
            if (acts[word]) write_one(word, data, first + word);
        for (unsigned k = 0; k < STORED_WORDS; ++k) {
            now_->attempt(stored_looks + k);
            expect_stored(k, held, "L7 a stored register after writes to every command");
        }

        // In the rising order a register that an earlier one moved shows, in the falling order one that a later one
        // did.
        for (const bool rising : {true, false}) {
            fill(held);
            for (unsigned n = 0; n < STORED_WORDS; ++n) {
                const unsigned k = rising ? n : STORED_WORDS - 1u - n;
                now_->attempt(stored_looks + (rising ? 1u : 2u) * STORED_WORDS + k);
                expect_stored(k, held, "L7 a stored register before its own write");
                write_one(STORED[k].offset / 4u, data, rising ? first + STORED[k].offset / 4u : falling + k);
            }
        }
    }

    // One register at a time holds ones, and each other one is read right behind a read of it. Bit 0 is clear in the
    // others, so that a flag of one bit shows, too, when it stays.
    void read_behind_read() {
        now_ = &tallies_[7];
        constexpr std::uint32_t REST = 0xAAAAAAAAu;
        fill(REST);
        unsigned number = 0;   // of the case
        for (unsigned first = 0; first < STORED_WORDS; ++first) {
            set_up(STORED[first].offset, 0xFFFFFFFFu);
            for (unsigned second = 0; second < STORED_WORDS; ++second) {
                if (second == first) continue;
                now_->attempt(number++);
                expect_stored(first, 0xFFFFFFFFu, "P the register that holds ones");
                expect_stored(second, REST, "P a register read behind the one that holds ones");
            }
            set_up(STORED[first].offset, REST);
        }
    }

    // Each register in turn gives ones as the last answer before the reset, so each group of the answer does.
    void reset_clears_the_answer() {
        now_ = &tallies_[8];
        constexpr int CLOCKS_AFTER = 3;   // as many as an answer needs that is still under way, and one more
        const auto expect_nothing = [&](unsigned offset) {
            now_->expect(b_.answer() == 0u, offset, "Z the data port after a reset", b_.answer(), 0u);
        };
        b_.reset();
        for (unsigned k = 0; k < STORED_WORDS; ++k) {
            now_->attempt(k);
            set_up(STORED[k].offset, 0xFFFFFFFFu);
            expect_stored(k, 0xFFFFFFFFu, "Z the last register read before the reset");
            b_.hold_reset(true);
            b_.tick();
            expect_nothing(STORED[k].offset);
            b_.hold_reset(false);
            for (int clock = 0; clock < CLOCKS_AFTER; ++clock) {
                b_.tick();
                expect_nothing(STORED[k].offset);
            }
        }
    }

    // After a reset every stored register holds this.
    void fill(std::uint32_t value) {
        b_.reset();
        for (const Stored& s : STORED) set_up(s.offset, value);
    }

    void write_one(unsigned word, std::uint32_t data, unsigned number_of_the_case) {
        now_->attempt(number_of_the_case);
        write(word * 4u, data);
        now_->expect(b_.answered(), word * 4u, "L7 the answer to a write", b_.answered(), 1u);
        b_.tick();
    }

    static constexpr int NO_WRITE = -1;

    struct Probe {
        int last_byte;          // the clock in which the mailbox took the frame's last byte, -1 when it never did
        std::uint32_t passed;   // RX_PASS after it, the count of frames that passed
    };

    // A MAAP probe of this range, cut behind its count, each byte held until it is taken.
    // MAAP_COUNT goes from `before` to `after` in clock `write_clock` of the frame.
    Probe probe_beside_write(int write_clock, std::uint32_t before, std::uint32_t after) {
        constexpr std::uint64_t START = 0x91E000000100ull;
        constexpr std::size_t BYTES = 34;
        constexpr int CLOCKS = 80;   // the frame, its waits and its way into the ring
        const std::vector<std::uint8_t> frame = mbx_tb::maap(1, START, 4);
        b_.reset();
        set_up(MAAP_BASE_LO, static_cast<std::uint32_t>(START));
        set_up(MAAP_BASE_HI, static_cast<std::uint32_t>(START >> 32));
        set_up(MAAP_COUNT, before);
        set_up(FILTER_EN, ALL_OPEN);
        int last_byte = -1;
        std::size_t sent = 0;
        for (int clock = 0; clock < CLOCKS; ++clock) {
            if (clock == write_clock) b_.request(MAAP_COUNT, true, after);
            if (sent < BYTES && b_.offer(frame[sent], sent == BYTES - 1)) {
                if (++sent == BYTES) last_byte = clock;
            }
            b_.tick();
        }
        return {last_byte, read(MAAP_RX_PASS)};
    }

    Bench& b_;
    std::array<Tally, 9> tallies_{Tally{"L1 a read right behind a write gives the new value"},
                                  Tally{"L2 writes at every clock each land"},
                                  Tally{"L3 a status read right behind its write shows it"},
                                  Tally{"L4 a write in a reset is gone after it"},
                                  Tally{"L5 irq_o follows its cause and its enable"},
                                  Tally{"L6 a MAAP frame is judged by the range in time"},
                                  Tally{"L7 a write moves its own register only"},
                                  Tally{"P a read gives its own register's word, whichever was read before it"},
                                  Tally{"Z a reset clears the answer of the last read"}};
    Tally* now_ = tallies_.data();   // the running check's
};
