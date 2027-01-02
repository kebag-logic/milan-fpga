// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// suite_access.hpp - registers written and read as close together as a bus
// adapter allows, and writes cut by a reset (#1321).
//
//   Y0  the accesses really are that close: each request's clock at the mailbox
//   Y1  a read right behind a write to the same register
//   Y2  writes in a row, to one register and to many, these in both orders
//   Y3  the status read right behind a commit, a refusal and a clear
//   Y4  a write cut by a reset in each of its clocks
//   Y5  ERR cleared in each clock around the one that sets it
//
// access_checks.hpp has the same cases at the mailbox's own port, where
// requests come closer together than either adapter can send them.
// suite.hpp includes this file; sim_main runs it, the host model does not.
#pragma once

namespace mbx_tb {

//! #1321: through this build's adapter, with the accesses as close together as the bus allows, no access may see the
//! one before it half done.
template <class Bench, class Check>
void Suite<Bench, Check>::check_register_runs() {
    bool read_back = true;
    bool later_stays = true;
    bool each_lands = true;
    bool close = true;
    // Clocks from one request to the next. A write is answered after one clock, a register read after two.
    // Wishbone asks again in the clock after the answer. The AXI4-Lite adapter first hands the answer on, and asks
    // again when its B slot is free. A read's address waits for the last response to be taken, and needs one clock
    // more to be held.
    const auto apart = [this](const typename Bench::Access& first, const typename Bench::Access& next) -> std::uint64_t {
        if (b_.host() == 0) return first.we ? 2u : 3u;
        if (next.we) return 3u;
        return first.we ? 4u : 5u;
    };
    const auto run = [&](const std::vector<typename Bench::Access>& accesses) {
        const auto answers = b_.run(accesses);
        close = close && accesses.size() > 1u && b_.run_requests.size() == accesses.size();
        for (std::size_t k = 1; close && k < accesses.size(); ++k) {
            close = b_.run_requests[k] - b_.run_requests[k - 1] == apart(accesses[k - 1], accesses[k]);
        }
        return answers;
    };
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        std::vector<typename Bench::Access> rising;
        std::vector<typename Bench::Access> falling;
        for (const FaceWord& w : face_words()) {
            const std::uint32_t reg = face_reg(i, w.off);
            const std::uint32_t value = face_value(i, w.off, 0x72u);
            read_back = run({{true, reg, value}, {false, reg}}).at(1) == (value & w.mask) && read_back;
            later_stays = run({{true, reg, value}, {true, reg, ~value}, {false, reg}}).at(2) == (~value & w.mask) &&
                          later_stays;
            rising.push_back({true, reg, value});
            falling.insert(falling.begin(), {true, reg, ~value});
        }
        static_cast<void>(run(rising));
        for (const FaceWord& w : face_words()) {
            each_lands = each_lands && rd(face_reg(i, w.off)) == (face_value(i, w.off, 0x72u) & w.mask);
        }
        static_cast<void>(run(falling));
        for (const FaceWord& w : face_words()) {
            each_lands = each_lands && rd(face_reg(i, w.off)) == (~face_value(i, w.off, 0x72u) & w.mask);
        }
        for (std::uint32_t e = 0; e < MBX_N_BOUND; ++e) {
            const std::uint32_t lo = bnd_reg(i, e, MBX_BND_REG_BOUND_EID_LO);
            const std::uint32_t hi = bnd_reg(i, e, MBX_BND_REG_BOUND_EID_HI);
            const auto got = run({{true, lo, 0x5A000000u + e}, {true, hi, 0xA5000000u + e}, {false, lo}, {false, hi}});
            read_back = read_back && got.at(2) == 0x5A000000u + e && got.at(3) == 0xA5000000u + e;
        }
        const std::uint32_t slope = pub_reg(i, MBX_PUB_REG_IDLE_SLOPE);
        read_back = run({{true, slope, 0x00123456u + i}, {false, slope}}).at(1) == 0x00123456u + i && read_back;
    }
    ck_.that("Y1 a register read right behind its write gives the new value", read_back);
    ck_.that("Y2 of two writes in a row to one register the later one stays", later_stays);
    ck_.that("Y2 a run of writes lands in every register it names", each_lands);

    constexpr std::uint32_t kGo = 1u << MBX_F_COMMIT_GO_LSB;
    constexpr std::uint32_t kErr = 1u << MBX_IRQ_STATUS_ERR_LSB;
    bool busy = true;
    bool refused = true;
    bool cleared = true;
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        restart();
        const std::uint32_t commit = face_reg(i, MBX_FACE_REG_F_COMMIT);
        const std::uint32_t status = face_reg(i, MBX_FACE_REG_F_STATUS);
        busy = (run({{true, commit, kGo}, {false, status}}).at(1) >> MBX_F_STATUS_BUSY_LSB & 1u) == 1u && busy;
        restart();
        const auto got = run({{true, commit, kGo}, {true, commit, kGo}, {false, MBX_REG_BUS_ERR},
                              {false, MBX_REG_IRQ_STATUS}, {true, MBX_REG_IRQ_STATUS, kErr}, {false, MBX_REG_IRQ_STATUS}});
        refused = refused && got.at(2) == 1u && (got.at(3) & kErr) != 0u;
        cleared = cleared && (got.at(5) & kErr) == 0u;
    }
    ck_.that("Y3 F_STATUS read right behind a commit says BUSY", busy);
    ck_.that("Y3 a commit right behind a commit is refused, and BUS_ERR and ERR say so in the next accesses", refused);
    ck_.that("Y3 ERR read right behind its clear is clear", cleared);
    ck_.that("Y0 each of these accesses reached the mailbox as early as this adapter allows, on every interface", close);
}

//! A write that a reset cuts in any of its clocks leaves nothing behind (#1321).
template <class Bench, class Check>
void Suite<Bench, Check>::check_register_reset() {
    constexpr unsigned kLongest = 8;         // clocks: longer than a write takes through either adapter
    const std::uint32_t setting = face_reg(0, face_words().front().off);
    const std::uint32_t mask = face_words().front().mask;
    const std::uint32_t commit = face_reg(0, MBX_FACE_REG_F_COMMIT);
    const std::uint32_t status = face_reg(0, MBX_FACE_REG_F_STATUS);
    restart();
    b_.hold_write(setting, 0xFFFFFFFFu, kLongest);
    b_.idle(kLongest);
    ck_.hex("Y4 without a reset the longest of these writes lands", rd(setting), mask);
    bool gone = true;
    for (unsigned clocks = 0; clocks <= kLongest; ++clocks) {
        b_.hold_write(setting, 0xFFFFFFFFu, clocks);
        b_.reset();
        gone = gone && rd(setting) == 0u;
        b_.hold_write(commit, 1u << MBX_F_COMMIT_GO_LSB, clocks);
        b_.reset();
        gone = gone && (rd(status) >> MBX_F_STATUS_BUSY_LSB & 1u) == 0u && rd(MBX_REG_BUS_ERR) == 0u;
    }
    ck_.that("Y4 a write cut by a reset in any of its clocks is gone after it", gone);
    restart();
}

//! An error that comes in the clock of a clear is not lost (#1424). A frame that no tuple takes sets ERR. irq_o rises
//! three clocks after the request of a write that sets its cause (L5), so its rise tells the clock of the error: a
//! clear asked for three clocks before the rise acts in that same clock.
template <class Bench, class Check>
void Suite<Bench, Check>::check_error_meets_its_clear() {
    constexpr std::uint32_t kErr = 1u << MBX_IRQ_STATUS_ERR_LSB;
    constexpr int kToTheLine = 3;
    const auto frame = mbx_tb::to(mbx_tb::mrp(mbx_tb::kEtherMsrp, {0x00}), kOwnMac);
    const auto offer_at = [&] {
        restart();
        filter_up();
        wr(MBX_REG_IRQ_ENABLE, kErr);
        b_.idle(8);
        b_.send_frame(frame, 0);
        return b_.cycles();
    };
    std::uint64_t rose = 0;
    const std::uint64_t alone = offer_at();
    b_.on_clock = [&] {
        if (rose == 0u && b_.irq()) rose = b_.cycles();
    };
    b_.drain_rx();
    b_.on_clock = nullptr;
    const int error = static_cast<int>(rose - alone) - kToTheLine;
    ck_.that("Y5 without a clear the frame raises the interrupt", rose != 0u);

    std::set<int> seen;
    bool right = true;
    for (unsigned wait = 0; wait < 24u; ++wait) {
        const std::uint64_t start = offer_at();
        b_.idle(wait);
        b_.run({{true, MBX_REG_IRQ_STATUS, kErr}});
        b_.drain_rx();
        const int late = static_cast<int>(b_.run_requests.at(0) - start) - error;
        seen.insert(late);
        right = ((rd(MBX_REG_IRQ_STATUS) & kErr) != 0u) == (late <= 0) && rd(MBX_REG_FILTER_MISMATCH) == 1u && right;
    }
    ck_.that("Y5 ERR set in the clock of its clear or later stays, and set before it is cleared", right);
    ck_.that("Y5 it was cleared in the clock of the error and in the two on each side",
             seen.count(-2) && seen.count(-1) && seen.count(0) && seen.count(1) && seen.count(2));
}

}  // namespace mbx_tb
