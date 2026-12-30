// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// The register access of KL_mbx at its host port, clock by clock (#1321).
//
// A register takes a write at the end of the request's own clock, and a read is
// decoded one clock after its request. These checks put requests on successive
// clocks, closer than a bus adapter can, and require that no access sees the one
// before it half done. Each has a verdict of its own:
//   A1  a register written and read at the next clock gives the new value
//   A2  writes at every clock each land, and the later of two to one register stays
//   A3  a write that opens, refuses, clears or releases shows in the status read
//       at the next clock
//   A4  a write asked for in any clock of a reset, or in the last one before it,
//       is gone after it, and one in the first clock after it lands
//   A5  irq_o falls two clocks after the write that clears its cause
//   A6  a MAAP frame that ends with its range is judged by the range as written up
//       to the clock of its last byte; a write after that byte is too late
#pragma once

#include <array>
#include <cstdint>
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
        interrupt_falls();
        range_meets_verdict();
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
                write(STORED[k].offset, pattern(k, salt));
                expect_stored(k, pattern(k, salt), "A1 a register read one clock after its write");
            }
        }
    }

    void writes_every_clock() {
        now_ = &tallies_[1];
        b_.reset();
        for (unsigned k = 0; k < STORED_WORDS; ++k) write(STORED[k].offset, pattern(k, 0x5A5A5A5Au));
        for (unsigned k = 0; k < STORED_WORDS; ++k)
            expect_stored(k, pattern(k, 0x5A5A5A5Au), "A2 a register written in a run of writes at every clock");
        for (unsigned k = 0; k < STORED_WORDS; ++k) {
            write(STORED[k].offset, pattern(k, 0u));
            write(STORED[k].offset, ~pattern(k, 0u));
            expect_stored(k, ~pattern(k, 0u), "A2 a register written at two successive clocks");
        }
    }

    void status_after_write() {
        now_ = &tallies_[2];
        for (const Commit& c : COMMITS) {
            b_.reset();
            write(c.go, c.go_bit);
            expect_bit(c.status, c.busy_bit, true, "A3 BUSY one clock after its GO");
            b_.reset();
            write(c.go, c.go_bit);
            write(c.go, c.go_bit);   // refused: the first one holds
            expect_value(BUS_ERR, 1u, "A3 BUS_ERR after a GO at each of two clocks");
        }
        b_.reset();
        write(STORED[0].offset, 0u, 0x3u);
        expect_bit(IRQ_STATUS, ERR_BIT, true, "A3 ERR one clock after a partial strobe");
        write(IRQ_STATUS, ERR_BIT);
        expect_bit(IRQ_STATUS, ERR_BIT, false, "A3 ERR one clock after its clear");
        write(EVT_TAIL, 1u);
        expect_bit(IRQ_STATUS, EVT_BIT, true, "A3 EVT one clock after the tail left the head");
        write(EVT_TAIL, 0u);
        expect_bit(IRQ_STATUS, EVT_BIT, false, "A3 EVT one clock after the tail met the head");
    }

    // Clock 0 is the last one before a reset of RESET clocks, clock RESET + 1 the first one after it.
    void reset_meets_write() {
        now_ = &tallies_[3];
        constexpr unsigned RESET = 3;
        for (unsigned at = 0; at <= RESET + 1u; ++at) {
            const bool lands = at == RESET + 1u;
            for (unsigned k = 0; k < STORED_WORDS; ++k) {
                write_around_a_reset(STORED[k].offset, 0xFFFFFFFFu, at, RESET);
                expect_stored(k, lands ? 0xFFFFFFFFu : 0u, "A4 a register written in a clock of a reset");
            }
            for (const Commit& c : COMMITS) {
                write_around_a_reset(c.go, c.go_bit, at, RESET);
                expect_bit(c.status, c.busy_bit, lands, "A4 BUSY after a reset");
            }
            write_around_a_reset(STORED[0].offset, 0xFFFFFFFFu, at, RESET, 0x3u);
            expect_value(BUS_ERR, lands ? 1u : 0u, "A4 BUS_ERR after a reset");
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

    void interrupt_falls() {
        now_ = &tallies_[4];
        b_.reset();
        write(IRQ_ENABLE, ERR_BIT);
        write(STORED[0].offset, 0u, 0x3u);
        for (int i = 0; i < 4; ++i) b_.tick();
        now_->expect(b_.irq(), IRQ_STATUS, "A5 irq_o with ERR set and enabled", b_.irq(), 1u);
        b_.request(IRQ_STATUS, true, ERR_BIT);
        unsigned clocks = 0;
        while (b_.irq() && clocks < 10u) {
            b_.tick();
            ++clocks;
        }
        now_->expect(clocks == 2u, IRQ_STATUS, "A5 the clocks from the clearing write to irq_o low", clocks, 2u);
    }

    // One write of the range at each clock around the frame's last byte: it takes the range away, or gives it.
    // One register stands between the written range and the verdict, the range test's (#1316).
    void range_meets_verdict() {
        now_ = &tallies_[5];
        constexpr int AROUND = 6;
        constexpr int LAST_IN_TIME = 0;   // the clock of the last byte
        constexpr std::uint32_t COUNT = 8;
        const int last_byte = probe_beside_write(NO_WRITE, COUNT, COUNT).last_byte;
        for (const bool gives : {false, true}) {
            for (int at = -AROUND; at <= AROUND; ++at) {
                const Probe probe = probe_beside_write(last_byte + at, gives ? 0u : COUNT, gives ? COUNT : 0u);
                const bool want = (at <= LAST_IN_TIME) == gives;
                now_->expect(probe.last_byte == last_byte, MAAP_COUNT, "A6 the clock of the last byte",
                              static_cast<std::uint32_t>(probe.last_byte), static_cast<std::uint32_t>(last_byte));
                now_->expect(probe.passed == want, MAAP_COUNT,
                              gives ? "A6 frames passed, the range given beside the last byte"
                                    : "A6 frames passed, the range taken away beside the last byte",
                              probe.passed, want);
            }
        }
    }

    static constexpr int NO_WRITE = -1;

    struct Probe {
        int last_byte;   // the clock in which the mailbox took the frame's last byte
        bool passed;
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
        return {last_byte, read(MAAP_RX_PASS) == 1u};
    }

    Bench& b_;
    std::array<Tally, 6> tallies_{Tally{"A1 a read right behind a write gives the new value"},
                                  Tally{"A2 writes at every clock each land"},
                                  Tally{"A3 a status read right behind its write shows it"},
                                  Tally{"A4 a write in a reset is gone after it"},
                                  Tally{"A5 irq_o falls when its cause is cleared"},
                                  Tally{"A6 a MAAP frame is judged by the range in time"}};
    Tally* now_ = tallies_.data();   // the running check's
};
