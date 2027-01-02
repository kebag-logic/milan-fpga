// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// suite.hpp - the packet-mailbox checks, written once against the contract
// and run on every bench that answers the same calls (#665 lane F0):
//
//   * mbx_tb::Bench (bench.hpp): the RTL, KL_mbx behind KL_mbx_wb or
//     KL_mbx_axil, cycle by cycle (sim_main.cpp, both adapters);
//   * mbx_tb::ModelBench (sw/firmware/ctrl/test/model_bench.hpp): the C model
//     of the fabric side the firmware's host tests run against.
//
// So the model is not graded against itself: a behaviour where the model and
// the RTL differ fails one of the runs. The register offsets and field
// positions are the generated contract (mbx_contract.h); the frames are
// written from the clauses (frames.hpp); the expectations are the contract's
// sentences: byte k of a frame in ring word k/4 at bits 8*(k%4), a record
// committed whole or not at all, a drop never touching an unread record,
// every source coalesced, the interrupt the OR of the enabled levels.
//
// A bench provides: reset, idle(n), ms(n), set_link(mask), set_gm, gm_change,
// send_frame, drain_rx, wait_tx(n), tx_ready_pattern, read, write(off, v,
// strobes), irq(), pub(iface) (what the publication block drives into that
// interface's datapath), and the members tx_frames and bus_timeouts.

#ifndef MBX_SUITE_HPP
#define MBX_SUITE_HPP

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <set>
#include <string>
#include <utility>
#include <vector>

#include "../../common/verilator_harness.hpp"
#include "frames.hpp"
#include "mbx_contract.h"

namespace mbx_tb {

inline constexpr std::uint64_t kOwnEid = 0x0011223344556677ull;
inline constexpr std::uint64_t kForeignEid = 0x7766554433221100ull;
inline constexpr std::uint32_t kAdp = MBX_CH_ADP;

struct EventRecord;   // suite_evt.hpp

//! One RX record as the core reads it.
struct Record {
    std::uint32_t w0 = 0;
    std::uint32_t w1 = 0;
    std::vector<std::uint8_t> bytes;
};

inline std::uint32_t field(std::uint32_t word, std::uint32_t lsb, std::uint32_t width) {
    const std::uint32_t mask = width >= 32u ? 0xFFFFFFFFu : ((1u << width) - 1u);
    return (word >> lsb) & mask;
}

inline std::uint32_t ch_reg(std::uint32_t ch, std::uint32_t reg) { return MBX_CH_BASE + MBX_CH_STRIDE * ch + reg; }
inline std::uint32_t iff_reg(std::uint32_t i, std::uint32_t reg) { return MBX_IFF_BASE + MBX_IFF_STRIDE * i + reg; }
//! Register `reg` of entry e of interface i's bound-talker table.
inline std::uint32_t bnd_reg(std::uint32_t i, std::uint32_t e, std::uint32_t reg) {
    return MBX_BND_BASE + MBX_BND_STRIDE * i + MBX_BND_ENTRY_STRIDE * e + reg;
}

//! Register `reg` of interface i's publication block, of its source s's entry, and of its sink k's entry.
inline std::uint32_t pub_reg(std::uint32_t i, std::uint32_t reg) { return MBX_PUB_BASE + MBX_PUB_STRIDE * i + reg; }
inline std::uint32_t pub_src_reg(std::uint32_t i, std::uint32_t s, std::uint32_t reg) {
    return pub_reg(i, MBX_PUB_SRC_BASE + MBX_PUB_SRC_STRIDE * s + reg);
}
inline std::uint32_t pub_sink_reg(std::uint32_t i, std::uint32_t k, std::uint32_t reg) {
    return pub_reg(i, MBX_PUB_SINK_BASE + MBX_PUB_SINK_STRIDE * k + reg);
}
//! The interface blocks the window holds below the first ring above it: the
//! contract's interfaces, then blocks of interfaces no build of it has.
inline constexpr std::uint32_t kPubBlocks = 4;
static_assert(MBX_PUB_BASE + kPubBlocks * MBX_PUB_STRIDE <= MBX_CH_ADP_RX_BASE,
              "the suite writes the publication block of every interface index below the adp receive ring");

//! The interface indices the ingress stream can name: every configured
//! interface and, where the index is wider, ones with no interface behind them.
inline constexpr std::uint32_t kIfIndices = 1u << MBX_IF_W;

struct FaceWord;   // suite_face.hpp

//! The checks are graded by `Check`: milan::tb::Checker on the RTL benches,
//! and on the host model a GoogleTest adapter (sw/firmware/ctrl/test/
//! model_suite.cpp), which runs each group as a test of its own. A Check
//! answers hex(), dec() and that() as Checker does.
template <class Bench, class Check = milan::tb::Checker>
class Suite {
 public:
    Suite(Bench& bench, Check& check)
        : b_(bench), ck_(check), sources_(bench.sources()), sinks_(bench.sinks()),
          bound_(std::min<std::uint32_t>(bench.sinks(), MBX_N_BOUND)) {}

    //! The groups run() runs, in its order.
    static constexpr unsigned kGroups = 26;
    static constexpr const char* kGroupNames[kGroups] = {
        "ResetIdentityAndRegisterMasks", "PartialStrobeRefused", "AdpFilter", "Classification",
        "DropNeverTouchesAnUnreadRecord", "RateLimit", "TxMerge", "TxCommitOrder", "TxRefusals",
        "BadHostCounters", "LinkAndGmEvents", "Timers", "Tick", "GmSnapshot",
        // lane FC: the full-tuple filter (REQUIREMENTS.md section 1, NFR-SCOUT-08)
        "TupleControls", "TupleRejections", "StreamDataNeverDelivered", "AecpBothDirections",
        "OwnMacPerInterface", "FilterMismatchCount", "TokensApartFromTheFilter",
        // lane FC round 2: the MAAP DEFEND to own unicast (IEEE 1722-2016 B.2.1)
        "MaapDefendToOwnUnicast",
        // lane F3 round 2: the adp channel's bound talkers (#665, comment 6029368753)
        "AdpBoundTalkers",
        // lane F-INT: the publication block (#665, comment 6088423771)
        "Publication",
        // contract 2.3: the face block (#665)
        "Face",
        // #917: a frame the bucket has no token for is held, not dropped
        "HeldNotDropped"};

    void run() {
        for (unsigned g = 0; g < kGroups; ++g) {
            const auto checks_before = ck_.checks();
            run_group(g);
            if (ck_.checks() > checks_before) {
                std::printf("[CASE] %s\n", kGroupNames[g]);
            }
        }
        ck_.dec("no bus access went unanswered", b_.bus_timeouts, 0);
    }

    //! The entries that the contract has and this image has not (#1431). An image with every entry has nothing
    //! to ask here, and says so by no check at all.
    void run_missing_entries() {
        if (sources_ < MBX_N_PUB_SOURCES || sinks_ < MBX_N_PUB_SINKS) {
            restart();
            check_missing_entries();
        }
    }

    //! The fabric's own timing around the bound-talker table (lane F3 round 3):
    //! a frame stalled inside its identity, and the copier beside the host,
    //! which only a cycle-by-cycle bench shows. sim_main runs it after run();
    //! the model, whose frames arrive whole, never does.
    void run_bound_timing() {
        restart();
        check_bound_timing();
        check_bound_verdict_interface();
        ck_.dec("no bus access went unanswered in the timing checks", b_.bus_timeouts, 0);
    }

    //! The merge's record boundary (#1109): an SRP record committed while
    //! another channel's frame is part sent waits for that frame's last byte,
    //! which only a cycle-by-cycle bench shows. sim_main runs it after run();
    //! the model, whose frames leave whole, never does.
    void run_tx_timing() {
        restart();
        check_srp_behind_a_part_sent_frame();
        check_reset_during_a_part_sent_frame();
        ck_.dec("no bus access went unanswered in the merge timing checks", b_.bus_timeouts, 0);
    }

    //! Between the choice of an event and its record, and around the check of a transmit record (#1417), clock by
    //! clock (suite_evt.hpp). sim_main runs it; the model, which has no clocks, never does.
    void run_event_timing() {
        restart_link_down();
        check_event_clocks();
        check_second_pulses();
        check_another_source_at_the_post();
        check_timer_commands();
        check_tick_switched_off();
        check_epoch_end();
        check_counter_changes_at_the_post();
        check_event_room();
        check_event_order();
        check_event_wraps();
        check_event_reset();
        check_passed_deadlines();
        check_tx_record_clocks();
        check_tx_committed_words();
        ck_.dec("no bus access went unanswered in the event timing checks", b_.bus_timeouts, 0);
    }

    //! The room that a frame finds in its receive ring, clock by clock (#1424, suite_room.hpp). sim_main runs it; the
    //! model never does.
    void run_room_timing() {
        check_room_edges();
        check_room_within_a_frame();
        check_room_of_the_channel();
        check_tail_range_of_the_channel();
        check_tail_at_the_last_word();
        check_frame_clocks();
        check_room_decided_by_the_last_byte();
        ck_.dec("no bus access went unanswered in the room checks", b_.bus_timeouts, 0);
    }

    //! The face block's timing (contract 2.3): its wait bounds to the cycle and
    //! a commit held as long as its acknowledgement takes, which only a
    //! cycle-by-cycle bench shows. sim_main runs it after run(); the model,
    //! transaction-level, never does.
    void run_face_timing() {
        restart();
        check_face_timing();
        ck_.dec("no bus access went unanswered in the face timing checks", b_.bus_timeouts, 0);
    }

    //! The held record's timing (#917): a refill landing in each clock from
    //! the verdict to the clock after the header writes, which only a
    //! cycle-by-cycle bench shows; then, over every clock of every check run
    //! before, no channel holding a frame while its bucket holds a token (B6).
    //! sim_main runs it after run_face_timing(); the model never does.
    void run_hold_timing() {
        check_refill_at_the_header();
        ck_.dec("B6 no channel holds a frame while its bucket holds a token, over every clock of every check",
                b_.hold_with_token, 0);
        ck_.that("B6 the checks held frames", b_.hold_cycles > 0);
        ck_.dec("no bus access went unanswered in the hold timing checks", b_.bus_timeouts, 0);
    }

    //! The receive side and the register read across their timing cuts (#870),
    //! which only a cycle-by-cycle bench shows: GM_LO and the GM_HI snapshot it
    //! takes, sampled in one cycle whichever cycle the identity changes in; the
    //! ring write port carrying a word it does not write (W0); frames back to
    //! back across the registered verdict (V0, V1); and every word of the host
    //! window read through the AND-OR read multiplexer (S0); and registers
    //! written and read as close together as the bus allows, and across a reset
    //! (Y1 to Y4, #1321). Then, over every
    //! clock of every check run before, these included: no receive ring word
    //! written under the head the core saw that cycle (U0), and no register
    //! read answered with two of the multiplexer's selects set (S0). sim_main
    //! runs it last; the model never does.
    void run_read_timing() {
        restart();
        check_gm_coherent();
        restart();
        check_ring_port_unwritten();
        restart();
        check_verdict_back_to_back();
        restart();
        check_read_mux_onehot();
        restart();
        check_register_runs();
        check_register_reset();
        check_error_meets_its_clear();
        ck_.dec("U0 no receive ring word is written under the head the core sees", b_.writes_under_head, 0);
        ck_.that("U0 the checks wrote ring words and moved heads", b_.ring_writes > 0 && b_.heads_moved > 0);
        ck_.dec("S0 no register read of any check sets two selects of the read multiplexer", b_.reg_reads_multi, 0);
        ck_.dec("no bus access went unanswered in the read timing checks", b_.bus_timeouts, 0);
    }

    //! One group: the first on the bench's reset, every later one on a restart.
    void run_group(unsigned g) {
        if (g == 0) {
            b_.reset();
            check_reset_and_identity();
            check_register_masks();
            return;
        }
        restart();
        switch (g) {
        case 1: check_partial_strobe_refused(); break;
        case 2: check_adp_filter(); break;
        case 3: check_classification(); break;
        case 4: check_drop_never_touches_an_unread_record(); break;
        case 5: check_rate_limit(); break;
        case 6: check_tx_merge(); break;
        case 7: check_tx_commit_order(); break;
        case 8: check_tx_refusals(); break;
        case 9: check_bad_host_counters(); break;
        case 10: check_link_and_gm_events(); break;
        case 11: check_timers(); break;
        case 12: check_tick(); break;
        case 13: check_gm_snapshot(); break;
        case 14: check_tuple_controls(); break;
        case 15: check_tuple_rejections(); break;
        case 16: check_stream_data(); break;
        case 17: check_aecp_both_directions(); break;
        case 18: check_own_mac_per_interface(); break;
        case 19: check_filter_mismatch_count(); break;
        case 20:
            check_tokens_apart();
            restart();
            check_counters_of_every_channel();
            break;
        case 21: check_maap_defend(); break;
        case 22: check_adp_bound_talkers(); break;
        case 23: check_publication(); break;
        case 24: check_face(); break;
        default: check_held_not_dropped(); break;
        }
    }

 private:
    void restart() {
        b_.reset();
        rx_tail_.assign(MBX_N_CH, 0);
        evt_tail_ = 0;
        b_.tx_frames.clear();
        b_.tx_ready_pattern(0xFF);
        tx_seq_ = 0;
    }

    std::uint32_t rd(std::uint32_t off) { return b_.read(off); }
    void wr(std::uint32_t off, std::uint32_t v) { b_.write(off, v); }

    //! OWN_MAC of interface i, as the firmware writes it.
    void set_own_mac(std::uint32_t i, std::uint64_t mac) {
        wr(iff_reg(i, MBX_IFF_REG_OWN_MAC_LO), static_cast<std::uint32_t>(mac));
        wr(iff_reg(i, MBX_IFF_REG_OWN_MAC_HI), static_cast<std::uint32_t>(mac >> 32) & 0xFFFFu);
    }

    //! Entry e of interface i's bound-talker table, as the firmware writes it:
    //! BOUND_EN cleared first, then the identity, then BOUND_EN.
    void set_bound(std::uint32_t i, std::uint32_t e, std::uint64_t eid, bool en) {
        wr(bnd_reg(i, e, MBX_BND_REG_BOUND_EN), 0u);
        wr(bnd_reg(i, e, MBX_BND_REG_BOUND_EID_LO), static_cast<std::uint32_t>(eid));
        wr(bnd_reg(i, e, MBX_BND_REG_BOUND_EID_HI), static_cast<std::uint32_t>(eid >> 32));
        wr(bnd_reg(i, e, MBX_BND_REG_BOUND_EN), en ? 1u : 0u);
    }

    //! The firmware's bring-up order: identities first (OWN_EID, and interface
    //! i's own MAC, kOwnMac + i), then the channels.
    void open(std::uint32_t mask) {
        wr(MBX_REG_OWN_EID_LO, static_cast<std::uint32_t>(kOwnEid));
        wr(MBX_REG_OWN_EID_HI, static_cast<std::uint32_t>(kOwnEid >> 32));
        for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
            set_own_mac(i, kOwnMac + i);
        }
        wr(MBX_REG_FILTER_EN, mask);
    }

    std::uint32_t rx_head(std::uint32_t ch) { return rd(ch_reg(ch, MBX_CH_REG_RX_HEAD)); }
    std::uint32_t rx_pass(std::uint32_t ch) { return rd(ch_reg(ch, MBX_CH_REG_RX_PASS)); }
    std::uint32_t mismatches() { return rd(MBX_REG_FILTER_MISMATCH); }

    //! Where one offered frame went: the channel whose ring it reached
    //! (MBX_N_CH: none, no RX_HEAD and no RX_PASS moved anywhere), the record,
    //! and how much FILTER_MISMATCH moved.
    struct Verdict {
        std::uint32_t channel = MBX_N_CH;
        Record record;
        std::uint32_t mismatched = 0;
    };

    //! Offer one frame on interface `iface`, release what it committed, then
    //! give every token bucket a refill, so a run of offers grades the filter
    //! and never the rate limiter (TokensApartFromTheFilter grades that).
    Verdict offer(const std::vector<std::uint8_t>& f, unsigned iface = 0) {
        std::vector<std::uint32_t> pass;
        std::vector<std::uint32_t> head;
        for (std::uint32_t c = 0; c < MBX_N_CH; ++c) {
            pass.push_back(rx_pass(c));
            head.push_back(rx_head(c));
        }
        const std::uint32_t before = mismatches();
        b_.send_frame(f, iface);
        b_.drain_rx();
        Verdict v;
        v.mismatched = (mismatches() - before) & 0xFFFFu;
        for (std::uint32_t c = 0; c < MBX_N_CH; ++c) {
            if (rx_pass(c) != pass[c] || rx_head(c) != head[c]) {
                v.channel = v.channel == MBX_N_CH ? c : MBX_N_CH + 1u;   // two channels: never a channel
            }
        }
        if (v.channel < MBX_N_CH) {
            v.record = peek(v.channel);
            release(v.channel, v.record);
        }
        b_.ms(kRefillMs);
        return v;
    }

    //! offer() on interface `iface`, with the stream stalled after the
    //! frame's first `cut` bytes while `during` runs (the cycle-by-cycle bench
    //! only).
    template <class During>
    Verdict offer_stalled(const std::vector<std::uint8_t>& f, std::size_t cut, During during, unsigned iface = 0) {
        std::vector<std::uint32_t> pass;
        std::vector<std::uint32_t> head;
        for (std::uint32_t c = 0; c < MBX_N_CH; ++c) {
            pass.push_back(rx_pass(c));
            head.push_back(rx_head(c));
        }
        const std::uint32_t before = mismatches();
        b_.send_bytes(std::vector<std::uint8_t>(f.begin(), f.begin() + static_cast<std::ptrdiff_t>(cut)), iface, false);
        b_.drain_rx();
        during();
        b_.send_bytes(std::vector<std::uint8_t>(f.begin() + static_cast<std::ptrdiff_t>(cut), f.end()), iface, true);
        b_.drain_rx();
        Verdict v;
        v.mismatched = (mismatches() - before) & 0xFFFFu;
        for (std::uint32_t c = 0; c < MBX_N_CH; ++c) {
            if (rx_pass(c) != pass[c] || rx_head(c) != head[c]) {
                v.channel = v.channel == MBX_N_CH ? c : MBX_N_CH + 1u;
            }
        }
        if (v.channel < MBX_N_CH) {
            v.record = peek(v.channel);
            release(v.channel, v.record);
        }
        b_.ms(kRefillMs);
        return v;
    }

    //! Every channel's refill period at most: one token for every bucket.
    static constexpr std::uint32_t kRefillMs = 20;

    //! The record at the harness's tail of channel `ch`, read word by word.
    Record peek(std::uint32_t ch) {
        static const std::uint32_t base[MBX_N_CH] = MBX_CH_RX_BASE_TBL;
        static const std::uint32_t words[MBX_N_CH] = MBX_CH_RX_WORDS_TBL;
        auto word = [&](std::uint32_t i) { return rd(base[ch] + 4u * ((rx_tail_[ch] + i) & (words[ch] - 1u))); };
        Record r;
        r.w0 = word(0);
        r.w1 = word(1);
        const std::uint32_t len = field(r.w0, MBX_RXREC_W0_LEN_LSB, MBX_RXREC_W0_LEN_WIDTH);
        std::uint32_t lanes = 0;
        for (std::uint32_t k = 0; k < len && k < 2048u; ++k) {
            if (k % 4u == 0u) {
                lanes = word(2u + k / 4u);
            }
            r.bytes.push_back(static_cast<std::uint8_t>(lanes >> (8u * (k % 4u))));
        }
        return r;
    }

    //! Release the record at the tail (the RX doorbell).
    void release(std::uint32_t ch, const Record& r) {
        const std::uint32_t len = field(r.w0, MBX_RXREC_W0_LEN_LSB, MBX_RXREC_W0_LEN_WIDTH);
        rx_tail_[ch] = (rx_tail_[ch] + 2u + (len + 3u) / 4u) & 0xFFFFu;
        wr(ch_reg(ch, MBX_CH_REG_RX_TAIL), rx_tail_[ch]);
    }

    bool same_bytes(const std::vector<std::uint8_t>& a, const std::vector<std::uint8_t>& b) { return a == b; }

    void check_reset_and_identity();
    void check_register_masks();
    void check_partial_strobe_refused();
    void check_adp_filter();
    void check_adp_terms();
    void check_classification();
    void check_classification_avtp();
    void check_classification_other();
    void check_drop_never_touches_an_unread_record();
    void check_rate_limit();
    void check_tx_merge();
    void check_tx_commit_order();
    void check_tx_mrp_first();
    void check_srp_behind_a_part_sent_frame();
    void check_reset_during_a_part_sent_frame();
    void check_tx_refusals();
    void check_bad_host_counters();
    void check_link_and_gm_events();
    void check_event_clocks();
    void check_second_pulses();
    void check_another_source_at_the_post();
    void check_timer_commands();
    void check_tick_switched_off();
    void check_epoch_end();
    void check_counter_changes_at_the_post();
    void check_event_room();
    void check_event_order();
    void check_event_wraps();
    void check_event_reset();
    void check_passed_deadlines();
    void check_tx_record_clocks();
    void check_tx_committed_words();
    void put_record(std::uint32_t ch, std::uint32_t at, const std::vector<std::uint8_t>& frame, std::uint32_t seq);
    //! Clocks from the posting clock that a command or a write must have been made in.
    static constexpr int kAroundThePost[] = {-2, -1, 0, 1, 2};
    template <class Inputs>
    auto traced(unsigned clocks, Inputs inputs, int write_at = -1, std::uint32_t off = 0, std::uint32_t value = 0);
    template <class Trace>
    void expect_records(const std::string& what, const Trace& trace, const std::vector<EventRecord>& want);
    auto avb_change_at(unsigned at, unsigned iface);
    auto tick_at(unsigned at);
    void restart_link_down();
    void check_room_edges();
    void check_room_within_a_frame();
    void check_room_of_the_channel();
    void check_tail_range_of_the_channel();
    void check_tail_at_the_last_word();
    void check_frame_clocks();
    void check_room_decided_by_the_last_byte();
    void leave_room(std::uint32_t ch, std::uint32_t room);
    std::vector<std::uint32_t> unread_words(std::uint32_t ch, std::uint32_t count);
    bool took(std::uint32_t ch, std::uint32_t passed, std::uint32_t dropped, std::uint32_t record);
    std::vector<std::uint8_t> frame_of_channel(std::uint32_t ch);
    //! Clocks from a write's request to the frame's last byte that the write must have been made in.
    static constexpr int kAroundTheLastByte[] = {-2, -1, 0, 1, 2, 3, 4};
    void check_timers();
    void check_tick();
    void check_gm_snapshot();
    void check_gm_coherent();
    void check_ring_port_unwritten();
    void check_verdict_back_to_back();
    void check_read_mux_onehot();
    void check_register_runs();
    void check_register_reset();
    void check_error_meets_its_clear();
    void check_tuple_controls();
    void check_tuple_rejections();
    void check_rejected(const std::string& what, const std::vector<std::uint8_t>& f, std::uint32_t counted);
    void check_stream_data();
    void check_aecp_both_directions();
    void check_own_mac_per_interface();
    void check_filter_mismatch_count();
    void check_tokens_apart();
    void check_counters_of_every_channel();
    void check_held_not_dropped();
    void check_held_space_and_refusals();
    void check_refill_at_the_header();
    //! One AECP READ_DESCRIPTOR command for this entity from another controller, its sequence_id `seq`.
    static std::vector<std::uint8_t> aecp_read(std::uint16_t seq) {
        auto f = mbx_tb::aecp(0, kOwnEid, kForeignEid, kOwnMac, kReadDescriptor);
        mbx_tb::put_be(f, 34, seq, 2);
        return f;
    }
    //! Offer AECP commands one in flight, #917's workload (a controller may also
    //! pipeline, IEEE 1722.1-2021 9.2.2; behind a held command those are
    //! refused): each at line rate as soon as the one before it is delivered,
    //! or, with `paced`, a millisecond after the one before it was sent when it
    //! was delivered at once. The bench's deadline is next-refill delivery: a
    //! command not delivered within one refill period of its last byte ends the
    //! run (not the controller's 250 ms timeout, 9.3.2.6, which it would cost).
    struct InFlight {
        std::uint32_t delivered = 0;   //!< commands delivered
        std::uint32_t at_once = 0;     //!< of them, delivered with no millisecond waited
        std::uint32_t longest = 0;     //!< the most milliseconds one waited
        bool in_order = true;          //!< every record is its command, byte for byte, in order
    };
    InFlight one_in_flight(std::uint32_t n, std::uint16_t first_seq, bool paced);
    void check_maap_defend();
    void check_adp_bound_talkers();
    void check_bound_table_per_interface();
    void check_bound_identity_bytes();
    void check_bound_reset();
    void check_bound_timing();
    void check_bound_verdict_interface();
    void clear_bound();
    void check_publication();
    void check_pub_masks();
    void check_pub_outputs();
    void check_pub_sid_valid();
    void check_pub_out_of_window();
    void check_pub_reset();
    void check_face();
    void check_face_masks();
    void check_face_outputs();
    void check_face_commit();
    void check_face_window(unsigned w);
    void check_face_out_of_window();
    void check_face_events();
    void check_face_counter_events();
    void check_face_reset();
    void check_face_timing();
    //! Every face register of every interface, each status and answer included, as the host reads it.
    std::vector<std::uint32_t> face_regs_now();
    //! The face block's view of every interface.
    std::vector<FaceView> face_views();
    //! Every face register the firmware writes, of the entries that the image has.
    std::vector<FaceWord> face_words() const;
    void check_missing_entries();
    //! Each register of each entry the image has not, as its offset in the window.
    std::vector<std::uint32_t> missing_registers() const;
    //! Each register of each bound-talker entry the image has, as the host reads it.
    std::vector<std::uint32_t> bound_words();
    //! The view of an interface whose every face port is 0.
    static FaceView face_zero();
    //! Every setting, request and entry register of every interface written with a value of its own.
    void fill_face(std::uint32_t seed);
    //! The view fill_face(seed) leaves on interface i.
    FaceView face_expected(std::uint32_t i, std::uint32_t seed);
    //! The fields of the face register at `off` inside an interface's block.
    std::uint32_t face_words_mask(std::uint32_t off);
    //! Every publication register of every interface written with a value
    //! of its own (`seed` varies them), as read back from then on.
    void fill_pub(std::uint32_t seed);
    //! Every publication register of every interface, as the host reads it.
    std::vector<std::uint32_t> pub_words();
    //! The datapath's view of every interface.
    std::vector<PubView> pub_views();
    //! The view of an interface whose every field is 0.
    static PubView pub_zero() {
        PubView v;
        v.src_sid.assign(MBX_N_PUB_SOURCES, 0);
        v.sid.assign(MBX_N_PUB_SINKS, 0);
        return v;
    }
    static std::uint32_t ones(std::uint32_t lsb, std::uint32_t width) {
        return (width >= 32u ? 0xFFFFFFFFu : ((1u << width) - 1u)) << lsb;
    }
    //! fill_pub's SRC_SID_LO and SRC_SID_HI of source s for seed t: a value
    //! of each source, interface and half, so an index or a half read from
    //! another entry shows.
    static std::uint32_t pub_src_lo(std::uint32_t t, std::uint32_t s) { return 0x51D00000u + 0x100u * t + s; }
    static std::uint32_t pub_src_hi(std::uint32_t t, std::uint32_t s) { return 0x0A5C0000u + 0x100u * t + s; }
    //! fill_pub's SR_DOMAIN for seed t: VID[2:0] and PRIORITY always differ,
    //! so a field read from the other's bits shows.
    static std::uint32_t pub_domain(std::uint32_t t) {
        return ((0x120u + t) << MBX_SR_DOMAIN_VID_LSB) | (((t + 5u) & 7u) << MBX_SR_DOMAIN_PRIORITY_LSB) |
               ((t & 1u) << MBX_SR_DOMAIN_ADOPTED_LSB);
    }

    //! One row of the owner's table (REQUIREMENTS.md section 1): its valid
    //! frame, the channel it must reach, and whether it carries an AVTP subtype.
    struct Row {
        const char* name;
        std::uint32_t channel;
        std::vector<std::uint8_t> frame;
        bool avtp;
    };
    std::vector<Row> table_rows();
    void filter_up();
    void send_tx(std::uint32_t ch, const std::vector<std::uint8_t>& frame, std::uint32_t w0, std::uint32_t w1);
    void send_tx_seq(std::uint32_t ch, const std::vector<std::uint8_t>& frame, std::uint32_t seq);
    std::vector<std::uint32_t> take_event();
    void fill_event_ring_with_expiries();

    Bench& b_;
    Check& ck_;
    // the entries that the image has, as the bench was told when it was built
    const std::uint32_t sources_;
    const std::uint32_t sinks_;
    const std::uint32_t bound_;   //!< bound-talker entries: one for each sink
    //! How long after a write the entry that it changed is copied, at the latest: the copier looks at the other
    //! entries that the image has, one a clock, and then copies eight bytes. Q24 holds the circuit to this.
    unsigned copy_clocks() const { return MBX_N_IF * bound_ - 1u + MBX_TERM_FIELD_BYTES; }
    std::vector<std::uint32_t> rx_tail_ = std::vector<std::uint32_t>(MBX_N_CH, 0);
    std::vector<std::uint32_t> tx_head_ = std::vector<std::uint32_t>(MBX_N_CH, 0);
    std::uint32_t evt_tail_ = 0;
    std::uint32_t tx_seq_ = 0;   //!< the commit count send_tx stamps into SEQ, as the driver does
};

template <class Bench, class Check>
void Suite<Bench, Check>::check_reset_and_identity() {
    const std::uint32_t id = rd(MBX_REG_ID);
    ck_.hex("R0 ID.MAGIC", field(id, MBX_ID_MAGIC_LSB, MBX_ID_MAGIC_WIDTH), MBX_MAGIC);
    ck_.hex("R0 ID.MAJOR", field(id, MBX_ID_MAJOR_LSB, MBX_ID_MAJOR_WIDTH), MBX_VERSION_MAJOR);
    ck_.hex("R0 ID.MINOR", field(id, MBX_ID_MINOR_LSB, MBX_ID_MINOR_WIDTH), MBX_VERSION_MINOR);
    const std::uint32_t caps = rd(MBX_REG_CAPS);
    ck_.dec("R0 CAPS.N_CH", field(caps, MBX_CAPS_N_CH_LSB, MBX_CAPS_N_CH_WIDTH), MBX_N_CH);
    ck_.dec("R0 CAPS.N_IF", field(caps, MBX_CAPS_N_IF_LSB, MBX_CAPS_N_IF_WIDTH), MBX_N_IF);
    ck_.dec("R0 CAPS.N_TIMERS", field(caps, MBX_CAPS_N_TIMERS_LSB, MBX_CAPS_N_TIMERS_WIDTH), MBX_N_TIMERS);
    ck_.dec("R0 CAPS.EVT_WORDS", 1u << field(caps, MBX_CAPS_EVT_WORDS_LOG2_LSB, MBX_CAPS_EVT_WORDS_LOG2_WIDTH),
            MBX_EVT_WORDS);
    const std::uint32_t zero_regs[] = {MBX_REG_IRQ_STATUS, MBX_REG_IRQ_ENABLE, MBX_REG_NOW_MS, MBX_REG_TICK_CTL,
                                       MBX_REG_OWN_EID_LO, MBX_REG_OWN_EID_HI, MBX_REG_FILTER_EN,
                                       MBX_REG_MAAP_COUNT, MBX_REG_EVT_HEAD, MBX_REG_EVT_TAIL, MBX_REG_BUS_ERR,
                                       MBX_REG_FILTER_MISMATCH};
    bool all_zero = true;
    for (std::uint32_t off : zero_regs) {
        all_zero = all_zero && rd(off) == 0u;
    }
    ck_.that("R0 every status, enable and counter register reads 0 after reset", all_zero);
    bool mac_zero = true;
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        mac_zero = mac_zero && rd(iff_reg(i, MBX_IFF_REG_OWN_MAC_LO)) == 0u && rd(iff_reg(i, MBX_IFF_REG_OWN_MAC_HI)) == 0u;
    }
    ck_.that("R0 every interface's OWN_MAC reads 0 after reset", mac_zero);
    bool bound_zero = true;
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        for (std::uint32_t e = 0; e < bound_; ++e) {
            bound_zero = bound_zero && rd(bnd_reg(i, e, MBX_BND_REG_BOUND_EID_LO)) == 0u &&
                         rd(bnd_reg(i, e, MBX_BND_REG_BOUND_EID_HI)) == 0u &&
                         rd(bnd_reg(i, e, MBX_BND_REG_BOUND_EN)) == 0u;
        }
    }
    ck_.that("R0 every entry of every interface's bound-talker table reads 0 after reset", bound_zero);
    bool ch_zero = true;
    for (std::uint32_t c = 0; c < MBX_N_CH; ++c) {
        for (std::uint32_t r = 0; r < MBX_CH_STRIDE; r += 4u) {
            ch_zero = ch_zero && rd(ch_reg(c, r)) == 0u;
        }
    }
    ck_.that("R0 every channel register reads 0 after reset", ch_zero);
    ck_.dec("R0 the interrupt is low after reset", b_.irq(), 0);
    b_.ms(3);
    ck_.dec("R0 NOW_MS counts the millisecond pulse", rd(MBX_REG_NOW_MS), 3);
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_register_masks() {
    struct Rw {
        std::uint32_t off;
        std::uint32_t mask;
        const char* what;
    };
    const Rw regs[] = {
        {MBX_REG_IRQ_ENABLE, 0x800001FFu, "R1 IRQ_ENABLE keeps RX[7:0], EVT and ERR only"},
        {MBX_REG_TICK_CTL, 0x00000001u, "R1 TICK_CTL keeps EN only"},
        {MBX_REG_OWN_EID_LO, 0xFFFFFFFFu, "R1 OWN_EID_LO keeps every bit"},
        {MBX_REG_OWN_EID_HI, 0xFFFFFFFFu, "R1 OWN_EID_HI keeps every bit"},
        {MBX_REG_MAAP_BASE_LO, 0xFFFFFFFFu, "R1 MAAP_BASE_LO keeps every bit"},
        {MBX_REG_MAAP_BASE_HI, 0x0000FFFFu, "R1 MAAP_BASE_HI keeps address bits 47:32 only"},
        {MBX_REG_MAAP_COUNT, 0x0000FFFFu, "R1 MAAP_COUNT keeps 16 bits"},
        {MBX_REG_TMR_DEADLINE, 0xFFFFFFFFu, "R1 TMR_DEADLINE keeps every bit"},
    };
    for (const Rw& r : regs) {
        wr(r.off, 0xFFFFFFFFu);
        ck_.hex(r.what, rd(r.off), r.mask);
        wr(r.off, 0u);
    }
    wr(MBX_REG_FILTER_EN, 0xFFFFFFFFu);
    ck_.hex("R1 FILTER_EN keeps OPEN[7:0] only", rd(MBX_REG_FILTER_EN), 0xFFu);
    wr(MBX_REG_FILTER_EN, 0u);
    wr(MBX_REG_NOW_MS, 0x12345678u);
    wr(MBX_REG_ID, 0u);
    wr(MBX_REG_FILTER_MISMATCH, 0x5555u);
    ck_.that("R1 a write to a read-only register changes nothing",
             rd(MBX_REG_NOW_MS) < 100u && field(rd(MBX_REG_ID), MBX_ID_MAGIC_LSB, MBX_ID_MAGIC_WIDTH) == MBX_MAGIC &&
                 rd(MBX_REG_FILTER_MISMATCH) == 0u);
    // each interface's own MAC, in its own block: interface i's write lands
    // in interface i's registers only
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        wr(iff_reg(i, MBX_IFF_REG_OWN_MAC_LO), 0xFFFFFFF0u + i);
        wr(iff_reg(i, MBX_IFF_REG_OWN_MAC_HI), 0xFFFFFFFFu - i);
    }
    bool own = true;
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        own = own && rd(iff_reg(i, MBX_IFF_REG_OWN_MAC_LO)) == 0xFFFFFFF0u + i &&
              rd(iff_reg(i, MBX_IFF_REG_OWN_MAC_HI)) == ((0xFFFFFFFFu - i) & 0xFFFFu);
        set_own_mac(i, 0);
    }
    ck_.that("R1 OWN_MAC_LO keeps every bit and OWN_MAC_HI keeps MAC[47:32] only, per interface", own);
    // each bound-talker entry in its own registers: entry (i, e)'s write lands
    // there only, BOUND_EID keeps every bit and BOUND_EN keeps EN only
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        for (std::uint32_t e = 0; e < bound_; ++e) {
            const std::uint32_t k = i * bound_ + e;
            wr(bnd_reg(i, e, MBX_BND_REG_BOUND_EID_LO), 0xA5A50000u + k);
            wr(bnd_reg(i, e, MBX_BND_REG_BOUND_EID_HI), 0x5A5A0000u + k);
            wr(bnd_reg(i, e, MBX_BND_REG_BOUND_EN), 0xFFFFFFFEu | (k & 1u));
        }
    }
    bool bound = true;
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        for (std::uint32_t e = 0; e < bound_; ++e) {
            const std::uint32_t k = i * bound_ + e;
            bound = bound && rd(bnd_reg(i, e, MBX_BND_REG_BOUND_EID_LO)) == 0xA5A50000u + k &&
                    rd(bnd_reg(i, e, MBX_BND_REG_BOUND_EID_HI)) == 0x5A5A0000u + k &&
                    rd(bnd_reg(i, e, MBX_BND_REG_BOUND_EN)) == (k & 1u);
            set_bound(i, e, 0, false);
        }
    }
    ck_.that("R1 each bound-talker entry keeps BOUND_EID's every bit and BOUND_EN's EN only, per interface and entry",
             bound);
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_partial_strobe_refused() {
    b_.write(MBX_REG_OWN_EID_LO, 0xA5A5A5A5u, 0x3);
    ck_.hex("R2 a write with a partial strobe leaves the register", rd(MBX_REG_OWN_EID_LO), 0);
    ck_.dec("R2 the refusal counts in BUS_ERR", rd(MBX_REG_BUS_ERR), 1);
    ck_.dec("R2 the refusal sets IRQ_STATUS.ERR",
            field(rd(MBX_REG_IRQ_STATUS), MBX_IRQ_STATUS_ERR_LSB, MBX_IRQ_STATUS_ERR_WIDTH), 1);
    b_.idle(2);
    ck_.dec("R2 a cause that is not enabled leaves the line low", b_.irq(), 0);
    wr(MBX_REG_IRQ_ENABLE, 1u << MBX_IRQ_ENABLE_ERR_LSB);
    b_.idle(2);
    ck_.dec("R2 an enabled ERR raises the interrupt", b_.irq(), 1);
    wr(MBX_REG_IRQ_STATUS, 1u << MBX_IRQ_STATUS_ERR_LSB);
    b_.idle(2);
    ck_.dec("R2 writing 1 to ERR clears it", field(rd(MBX_REG_IRQ_STATUS), MBX_IRQ_STATUS_ERR_LSB, 1), 0);
    ck_.dec("R2 and the interrupt falls", b_.irq(), 0);
    wr(MBX_REG_TMR_CMD, (3u << MBX_TMR_CMD_OP_LSB) | 1u);
    wr(MBX_REG_TMR_CMD, (1u << MBX_TMR_CMD_OP_LSB) | MBX_N_TIMERS);
    ck_.dec("R2 a TMR_CMD with no op, or naming no slot, counts in BUS_ERR", rd(MBX_REG_BUS_ERR), 3);
    ck_.dec("R2 a write that reaches no register is still answered", b_.bus_timeouts, 0);
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_adp_filter() {
    const auto discover0 = mbx_tb::adpdu(2, 0);
    b_.send_frame(discover0, 0);
    b_.drain_rx();
    ck_.dec("F0 a closed channel stores nothing", rx_head(kAdp), 0);
    ck_.dec("F0 and counts nothing", rd(ch_reg(kAdp, MBX_CH_REG_RX_DROP)) + rd(ch_reg(kAdp, MBX_CH_REG_RATE_DROP)), 0);
    open(1u << kAdp);
    b_.ms(7);
    b_.send_frame(discover0, 0);
    b_.drain_rx();
    ck_.dec("F1 ENTITY_DISCOVER for entity_id 0 is committed whole", rx_head(kAdp), 2u + 82u / 4u + 1u);
    ck_.dec("F1 RX_PASS counts it", rx_pass(kAdp), 1);
    ck_.dec("F1 IRQ_STATUS.RX shows the channel", field(rd(MBX_REG_IRQ_STATUS), MBX_IRQ_STATUS_RX_LSB, 8),
            1u << kAdp);
    const Record r = peek(kAdp);
    ck_.dec("F1 record LEN", field(r.w0, MBX_RXREC_W0_LEN_LSB, MBX_RXREC_W0_LEN_WIDTH), 82);
    ck_.dec("F1 record KIND", field(r.w0, MBX_RXREC_W0_KIND_LSB, MBX_RXREC_W0_KIND_WIDTH), MBX_RX_KIND);
    ck_.dec("F1 record IF", field(r.w0, MBX_RXREC_W0_IF_LSB, MBX_RXREC_W0_IF_WIDTH), 0);
    ck_.dec("F1 record ARRIVAL_MS is NOW_MS at the last byte", r.w1, 7);
    ck_.that("F1 frame byte k is ring word 2 + k/4, bits 8*(k%4) (little-endian lanes)",
             same_bytes(r.bytes, discover0));
    wr(MBX_REG_IRQ_ENABLE, 1u << kAdp);
    b_.idle(2);
    ck_.dec("F1 an enabled RX level raises the interrupt", b_.irq(), 1);
    release(kAdp, r);
    b_.idle(2);
    ck_.dec("F1 releasing the record (RX_TAIL) drops the level and the line", b_.irq(), 0);
    check_adp_terms();
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_adp_terms() {
    b_.send_frame(mbx_tb::adpdu(2, kOwnEid), 0);
    b_.drain_rx();
    ck_.dec("F2 ENTITY_DISCOVER for this entity passes", rx_pass(kAdp), 2);
    release(kAdp, peek(kAdp));
    b_.send_frame(mbx_tb::adpdu(2, kForeignEid), 0);
    b_.send_frame(mbx_tb::adpdu(0, 0), 0);
    b_.send_frame(mbx_tb::adpdu(0, kOwnEid), 0);
    b_.send_frame(mbx_tb::adpdu(1, kOwnEid), 0);
    b_.drain_rx();
    ck_.dec("F2 ENTITY_DISCOVER for another entity, and AVAILABLE or DEPARTING, are not passed", rx_pass(kAdp), 2);
    ck_.dec("F2 and are dropped uncounted (not addressed to this entity)",
            rd(ch_reg(kAdp, MBX_CH_REG_RX_DROP)) + rd(ch_reg(kAdp, MBX_CH_REG_RATE_DROP)), 0);
    b_.send_frame(mbx_tb::adpdu(2, 0, 25), 0);
    b_.drain_rx();
    ck_.dec("F2 a DISCOVER truncated inside its entity_id field is not passed", rx_pass(kAdp), 2);
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_classification() {
    open((1u << MBX_N_CH) - 1u);
    wr(MBX_REG_MAAP_BASE_LO, 0x00000100u);
    wr(MBX_REG_MAAP_BASE_HI, 0x91E0u);
    wr(MBX_REG_MAAP_COUNT, 8u);
    check_classification_avtp();
    check_classification_other();
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_classification_avtp() {
    b_.send_frame(mbx_tb::acmpdu(0, kOwnEid, kForeignEid), 0);
    b_.send_frame(mbx_tb::acmpdu(2, kForeignEid, kOwnEid), 0);
    b_.send_frame(mbx_tb::acmpdu(2, kForeignEid, kForeignEid), 0);
    b_.drain_rx();
    ck_.dec("C0 ACMP to this talker or this listener passes; to neither does not", rx_pass(MBX_CH_ACMP), 2);
    ck_.dec("C0 no ACMP frame lands in the ADP ring", rx_pass(kAdp), 0);
    b_.send_frame(mbx_tb::aecpdu(kOwnEid), 0);
    b_.send_frame(mbx_tb::aecpdu(kForeignEid), 0);
    b_.drain_rx();
    ck_.dec("C1 AECP to this entity passes; to another does not", rx_pass(MBX_CH_AECP), 1);
    const std::uint64_t base = 0x91E000000100ull;
    b_.send_frame(mbx_tb::maap(1, base + 6, 4), 0);
    b_.send_frame(mbx_tb::maap(2, base - 2, 3), 0);
    b_.send_frame(mbx_tb::maap(3, base + 7, 1), 0);
    b_.send_frame(mbx_tb::maap(1, base + 8, 4), 0);
    b_.send_frame(mbx_tb::maap(1, base - 4, 4), 0);
    b_.send_frame(mbx_tb::maap(1, base + 2, 0), 0);
    b_.send_frame(mbx_tb::maap(0, base + 2, 2), 0);
    b_.drain_rx();
    ck_.dec("C2 MAAP PROBE/DEFEND/ANNOUNCE overlapping this range pass; adjacent, empty or other types do not",
            rx_pass(MBX_CH_MAAP), 3);
    // The range is the last thing in this frame, so its verdict comes as soon after the field as it can (#1316).
    auto short_probe = mbx_tb::maap(1, base + 6, 4);
    short_probe.resize(34);
    b_.send_frame(short_probe, 0);
    b_.drain_rx();
    ck_.dec("C2 a MAAP PROBE that ends with its overlapping range passes", rx_pass(MBX_CH_MAAP), 4);
    // A count of 0 means no range, wherever MAAP_BASE points.
    wr(MBX_REG_MAAP_COUNT, 0u);
    b_.send_frame(mbx_tb::maap(1, base - 2, 4), 0);
    b_.drain_rx();
    ck_.dec("C2 no MAAP frame passes while MAAP_COUNT is 0", rx_pass(MBX_CH_MAAP), 4);
    wr(MBX_REG_MAAP_BASE_LO, 0u);
    wr(MBX_REG_MAAP_BASE_HI, 0u);
    b_.send_frame(mbx_tb::maap(1, base, 4), 0);
    b_.drain_rx();
    ck_.dec("C2 no MAAP frame passes with the range registers at their reset values", rx_pass(MBX_CH_MAAP), 4);
    // With seven of its eight bytes in, this frame's field reads as the start 0x0091E0000001.
    wr(MBX_REG_MAAP_BASE_LO, 0xE0000001u);
    wr(MBX_REG_MAAP_BASE_HI, 0x0091u);
    wr(MBX_REG_MAAP_COUNT, 8u);
    b_.send_frame(mbx_tb::maap(1, base + 0x20, 4), 0);
    b_.drain_rx();
    ck_.dec("C2 a MAAP PROBE whose range overlaps only while half received does not pass", rx_pass(MBX_CH_MAAP), 4);
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_classification_other() {
    const std::vector<std::uint8_t> body = {0x01, 0x22, 0x04, 0x00, 0x00};
    b_.send_frame(mbx_tb::mrp(mbx_tb::kEtherMsrp, body), 0);
    b_.send_frame(mbx_tb::mrp(mbx_tb::kEtherMvrp, body), 0);
    b_.drain_rx();
    ck_.dec("C3 every MSRP and MVRP PDU reaches the SRP ring", rx_pass(MBX_CH_SRP), 2);
    const Record r = peek(MBX_CH_SRP);
    ck_.that("C3 the MRPDU is frame bytes 14.. of the record, ProtocolVersion first (lwSRP's mrp_rx input)",
             r.bytes.size() == 20u && r.bytes[14] == 0x00u && r.bytes[15] == 0x01u && r.bytes[16] == 0x22u);
    auto tagged = mbx_tb::adpdu(2, 0, 86);
    for (std::size_t i = 85; i >= 16; --i) {
        tagged[i] = tagged[i - 4];
    }
    tagged[12] = 0x81;
    tagged[13] = 0x00;
    b_.send_frame(tagged, 0);
    b_.send_frame(mbx_tb::eth(0x91E0F0010000ull, 0x88F7, 64), 0);
    auto short_frame = mbx_tb::adpdu(2, 0, 14);
    b_.send_frame(short_frame, 0);
    b_.drain_rx();
    std::uint32_t total = 0;
    for (std::uint32_t c = 0; c < MBX_N_CH; ++c) {
        total += rx_pass(c);
    }
    ck_.dec("C4 a tagged frame, a foreign EtherType and a frame ending before the subtype pass nowhere", total, 9);
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_drop_never_touches_an_unread_record() {
    open(1u << kAdp);
    static const std::uint32_t words[MBX_N_CH] = MBX_CH_RX_WORDS_TBL;
    const std::uint32_t per = 2u + 21u;
    const std::uint32_t fit = words[kAdp] / per;
    std::vector<std::vector<std::uint8_t>> sent;
    for (std::uint32_t i = 0; i < fit; ++i) {
        auto f = mbx_tb::adpdu(2, 0);
        f[60] = static_cast<std::uint8_t>(i + 1u);
        sent.push_back(f);
        b_.send_frame(f, 0);
        b_.drain_rx();
        b_.ms(MBX_CH_ADP_RATE_REFILL_MS);
    }
    ck_.dec("D0 records fill the ring to the last whole one", rx_pass(kAdp), fit);
    auto extra = mbx_tb::adpdu(2, 0);
    extra[60] = 0xEE;
    b_.send_frame(extra, 0);
    b_.drain_rx();
    ck_.dec("D0 a frame the free space cannot hold counts in RX_DROP", rd(ch_reg(kAdp, MBX_CH_REG_RX_DROP)), 1);
    ck_.dec("D0 and is not committed", rx_pass(kAdp), fit);
    bool intact = true;
    for (std::uint32_t i = 0; i < fit; ++i) {
        const Record r = peek(kAdp);
        intact = intact && same_bytes(r.bytes, sent[i]);
        release(kAdp, r);
    }
    ck_.that("D0 every unread record survives the dropped frame byte for byte", intact);
    b_.send_frame(extra, 0);
    b_.drain_rx();
    ck_.dec("D0 once released, the space takes the next frame", rx_pass(kAdp), fit + 1u);
    b_.send_frame(mbx_tb::adpdu(2, 0, MBX_CH_ADP_MAX_FRAME_BYTES + 2u), 0);
    b_.drain_rx();
    ck_.dec("D1 a frame over max_frame_bytes counts in RX_DROP", rd(ch_reg(kAdp, MBX_CH_REG_RX_DROP)), 2);
    ck_.dec("D1 and sets IRQ_STATUS.ERR", field(rd(MBX_REG_IRQ_STATUS), MBX_IRQ_STATUS_ERR_LSB, 1), 1);
    ck_.that("D1 the record after it is still the next frame's", same_bytes(peek(kAdp).bytes, extra));
}

// The token bucket (NFR-SCOUT-02) and its refusal (#917; #665 ruling item 2):
// the burst passes at once, the frame past it is held and
// committed at the next refill, which it spends, and only a frame behind a
// held one is refused, in RATE_DROP. Each frame carries its index at byte 60,
// so the order and the bytes of every record are graded.
template <class Bench, class Check>
void Suite<Bench, Check>::check_rate_limit() {
    open(1u << kAdp);
    const std::uint32_t burst = MBX_CH_ADP_RATE_BURST;
    const std::uint32_t refill = MBX_CH_ADP_RATE_REFILL_MS;
    std::uint32_t sent = 0;
    auto frame = [&]() {
        auto f = mbx_tb::adpdu(2, kOwnEid);
        f[60] = static_cast<std::uint8_t>(++sent);
        return f;
    };
    std::vector<std::vector<std::uint8_t>> frames;
    for (std::uint32_t i = 0; i < burst + 2u; ++i) {
        frames.push_back(frame());
        b_.send_frame(frames.back(), 0);
    }
    b_.drain_rx(40000);
    const std::uint32_t arrived_ms = rd(MBX_REG_NOW_MS);
    const std::uint32_t words = 2u + static_cast<std::uint32_t>(frames[0].size() + 3u) / 4u;   // one record
    ck_.dec("T0 a burst of the bucket's depth passes", rx_pass(kAdp), burst);
    ck_.dec("T0 the frame past it is held: RX_HEAD covers the burst only", rx_head(kAdp), burst * words);
    ck_.dec("T0 only the frame behind the held one counts in RATE_DROP", rd(ch_reg(kAdp, MBX_CH_REG_RATE_DROP)), 1);
    ck_.dec("T0 and nothing in RX_DROP", rd(ch_reg(kAdp, MBX_CH_REG_RX_DROP)), 0);
    bool in_order = true;
    for (std::uint32_t i = 0; i < burst; ++i) {
        const Record r = peek(kAdp);
        in_order = in_order && same_bytes(r.bytes, frames[i]);
        release(kAdp, r);
    }
    ck_.that("T0 the burst's records are its frames, byte for byte, in order", in_order);
    b_.ms(refill - 1u);
    ck_.dec("T0 the held frame waits for the refill", rx_pass(kAdp), burst);
    b_.ms(1);
    ck_.dec("T0 the next refill commits the held frame", rx_pass(kAdp), burst + 1u);
    ck_.dec("T0 and RX_HEAD then covers the held record", rx_head(kAdp), (burst + 1u) * words);
    const Record held = peek(kAdp);
    ck_.that("T0 the held record is the frame past the burst, byte for byte", same_bytes(held.bytes, frames[burst]));
    ck_.dec("T0 and keeps the NOW_MS its last byte arrived at", held.w1, arrived_ms);
    release(kAdp, held);
    frames.push_back(frame());
    b_.send_frame(frames.back(), 0);
    b_.drain_rx();
    ck_.dec("T0 the held frame took the refill's token: the next frame is held in its turn", rx_pass(kAdp),
            burst + 1u);
    ck_.dec("T0 and not refused", rd(ch_reg(kAdp, MBX_CH_REG_RATE_DROP)), 1);
    b_.ms(refill);
    ck_.dec("T0 and committed at the refill after", rx_pass(kAdp), burst + 2u);
    ck_.that("T0 its record is that frame", same_bytes(peek(kAdp).bytes, frames.back()));
    release(kAdp, peek(kAdp));
    b_.ms(refill);
    for (std::uint32_t i = 0; i < 3u; ++i) {
        frames.push_back(frame());
        b_.send_frame(frames.back(), 0);
    }
    b_.drain_rx();
    ck_.dec("T1 one refill period buys exactly one more frame", rx_pass(kAdp), burst + 3u);
    ck_.dec("T1 the next is held and the one behind it refused again", rd(ch_reg(kAdp, MBX_CH_REG_RATE_DROP)), 2);
    ck_.that("T1 the frame bought is the first of the three", same_bytes(peek(kAdp).bytes, frames[frames.size() - 3u]));
    release(kAdp, peek(kAdp));
    b_.ms(refill);
    ck_.dec("T1 the held one is committed at the next refill", rx_pass(kAdp), burst + 4u);
    ck_.that("T1 its record is the second of the three", same_bytes(peek(kAdp).bytes, frames[frames.size() - 2u]));
    release(kAdp, peek(kAdp));
    b_.ms(2u * refill);
    ck_.dec("T1 the refused one never reaches the ring", rx_pass(kAdp), burst + 4u);
    ck_.dec("T1 RX_HEAD has nothing past the tail", rx_head(kAdp), rx_tail_[kAdp]);
}

//! Commit one TX record; word 1 is `w1` with the next commit count in SEQ.
template <class Bench, class Check>
void Suite<Bench, Check>::send_tx(std::uint32_t ch, const std::vector<std::uint8_t>& frame, std::uint32_t w0, std::uint32_t w1) {
    static const std::uint32_t base[MBX_N_CH] = MBX_CH_TX_BASE_TBL;
    static const std::uint32_t words[MBX_N_CH] = MBX_CH_TX_WORDS_TBL;
    auto put = [&](std::uint32_t i, std::uint32_t v) { wr(base[ch] + 4u * ((tx_head_[ch] + i) & (words[ch] - 1u)), v); };
    put(0, w0);
    put(1, w1 | ((tx_seq_ & 0xFFFFu) << MBX_TXREC_W1_SEQ_LSB));
    tx_seq_ = (tx_seq_ + 1u) & 0xFFFFu;
    for (std::size_t k = 0; k < frame.size(); k += 4) {
        std::uint32_t w = 0;
        for (std::size_t j = 0; j < 4 && k + j < frame.size(); ++j) {
            w |= static_cast<std::uint32_t>(frame[k + j]) << (8u * j);
        }
        put(2u + static_cast<std::uint32_t>(k / 4), w);
    }
    tx_head_[ch] = (tx_head_[ch] + 2u + static_cast<std::uint32_t>((frame.size() + 3u) / 4u)) & 0xFFFFu;
    wr(ch_reg(ch, MBX_CH_REG_TX_HEAD), tx_head_[ch]);
}

inline std::uint32_t tx_w0(std::size_t len, std::uint32_t iface, std::uint32_t kind) {
    return (static_cast<std::uint32_t>(len) << MBX_TXREC_W0_LEN_LSB) | (iface << MBX_TXREC_W0_IF_LSB) |
           (kind << MBX_TXREC_W0_KIND_LSB);
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_tx_merge() {
    tx_head_.assign(MBX_N_CH, 0);
    b_.tx_ready_pattern(0x5A);
    auto a = mbx_tb::adpdu(0, kOwnEid);
    a[40] = 0x3C;
    auto m = mbx_tb::maap(1, 0x91E000000100ull, 8);
    send_tx(kAdp, a, tx_w0(a.size(), 0, MBX_TX_KIND), 0);
    send_tx(MBX_CH_MAAP, m, tx_w0(m.size(), 0, MBX_TX_KIND), 0);
    send_tx(kAdp, m, tx_w0(m.size(), 0, MBX_TX_KIND), 0);
    ck_.that("X0 three committed records leave as three frames under backpressure", b_.wait_tx(3));
    if (b_.tx_frames.size() >= 3) {
        ck_.that("X0 the first frame leaves byte for byte, wire order", same_bytes(b_.tx_frames[0].bytes, a));
        ck_.dec("X0 with its channel", b_.tx_frames[0].channel, kAdp);
        ck_.dec("X0 commit order: the other channel's record goes next", b_.tx_frames[1].channel, MBX_CH_MAAP);
        ck_.that("X0 and its bytes are its own", same_bytes(b_.tx_frames[1].bytes, m));
        ck_.dec("X0 then the first channel's second record", b_.tx_frames[2].channel, kAdp);
    }
    b_.idle(8);
    ck_.dec("X0 TX_TAIL reaches TX_HEAD once the frames have left", rd(ch_reg(kAdp, MBX_CH_REG_TX_TAIL)),
            tx_head_[kAdp]);
    ck_.dec("X0 no record was refused", rd(ch_reg(kAdp, MBX_CH_REG_TX_ERR)), 0);
}

//! A well-formed TX record of channel `ch` whose SEQ is `seq`, not the commit count.
template <class Bench, class Check>
void Suite<Bench, Check>::send_tx_seq(std::uint32_t ch, const std::vector<std::uint8_t>& frame, std::uint32_t seq) {
    const std::uint32_t keep = tx_seq_;
    tx_seq_ = seq;
    send_tx(ch, frame, tx_w0(frame.size(), 0, MBX_TX_KIND), 0);
    tx_seq_ = keep;
}

//! The channels the frames left on, in order.
inline std::vector<std::uint32_t> channels_of(const std::vector<TxFrame>& frames) {
    std::vector<std::uint32_t> out;
    for (const TxFrame& f : frames) {
        out.push_back(f.channel);
    }
    return out;
}

// Records leave MRP first, then in commit order across the other channels
// (#1109; the #653 case: an ACMP response before the AECP notification it
// causes), whichever channel the merge served last and however long the sink
// stalled.
template <class Bench, class Check>
void Suite<Bench, Check>::check_tx_commit_order() {
    tx_head_.assign(MBX_N_CH, 0);
    const std::uint32_t acmp = MBX_CH_ACMP;
    const std::uint32_t aecp = MBX_CH_AECP;
    const auto r1 = mbx_tb::acmpdu(1, kOwnEid, kForeignEid);
    const auto r2 = mbx_tb::acmpdu(7, kOwnEid, kForeignEid);
    const auto note = mbx_tb::aecpdu(kForeignEid);
    b_.tx_ready_pattern(0x00);
    send_tx(acmp, r1, tx_w0(r1.size(), 0, MBX_TX_KIND), 0);
    b_.idle(40);
    send_tx(acmp, r2, tx_w0(r2.size(), 0, MBX_TX_KIND), 0);
    send_tx(aecp, note, tx_w0(note.size(), 0, MBX_TX_KIND), 0);
    b_.idle(40);
    b_.tx_ready_pattern(0xFF);
    ck_.that("X2 three records committed behind a stalled sink all leave", b_.wait_tx(3));
    ck_.that("X2 ACMP, ACMP, then AECP committed behind a stalled ACMP frame leave as 1, 1, 2",
             channels_of(b_.tx_frames) == std::vector<std::uint32_t>{acmp, acmp, aecp});
    if (b_.tx_frames.size() == 3) {
        ck_.that("X2 each with its own bytes", same_bytes(b_.tx_frames[0].bytes, r1) &&
                 same_bytes(b_.tx_frames[1].bytes, r2) && same_bytes(b_.tx_frames[2].bytes, note));
    }

    // From another origin: the merge served SRP last, and AECP, ACMP and
    // ADP are committed in that order, which is not the channel order.
    b_.tx_frames.clear();
    const auto s = mbx_tb::mrp(mbx_tb::kEtherMsrp, std::vector<std::uint8_t>(20, 0));
    const auto a = mbx_tb::adpdu(0, kOwnEid);
    b_.tx_ready_pattern(0x00);
    send_tx(MBX_CH_SRP, s, tx_w0(s.size(), 0, MBX_TX_KIND), 0);
    b_.idle(40);
    send_tx(aecp, note, tx_w0(note.size(), 0, MBX_TX_KIND), 0);
    send_tx(acmp, r1, tx_w0(r1.size(), 0, MBX_TX_KIND), 0);
    send_tx(kAdp, a, tx_w0(a.size(), 0, MBX_TX_KIND), 0);
    b_.idle(40);
    b_.tx_ready_pattern(0xFF);
    ck_.that("X2 after an SRP frame, AECP, ACMP and ADP leave in the order they were committed",
             b_.wait_tx(4) && channels_of(b_.tx_frames) ==
                                  std::vector<std::uint32_t>{MBX_CH_SRP, aecp, acmp, kAdp});

    // Across the 16-bit wrap of SEQ, 0xFFFF comes before 0x0000. A first
    // record (SEQ 0xFFFE) holds the stalled sink, so the merge chooses
    // between the two with both committed.
    b_.tx_frames.clear();
    b_.tx_ready_pattern(0x00);
    send_tx_seq(MBX_CH_SRP, s, 0xFFFEu);
    b_.idle(40);
    send_tx_seq(aecp, note, 0x0000u);
    send_tx_seq(acmp, r1, 0xFFFFu);
    b_.idle(40);
    b_.tx_ready_pattern(0xFF);
    ck_.that("X2 SEQ 0xFFFF leaves before SEQ 0x0000 (modulo 2^16)",
             b_.wait_tx(3) && channels_of(b_.tx_frames) == std::vector<std::uint32_t>{MBX_CH_SRP, acmp, aecp});

    // Equal SEQs leave by channel index, not round-robin: after an ACMP
    // frame (channel 1), ADP (channel 0) goes before MAAP (channel 3), where
    // the channel after the one served last would be MAAP.
    b_.tx_frames.clear();
    b_.tx_ready_pattern(0x00);
    send_tx_seq(acmp, r1, 0x00FFu);
    b_.idle(40);
    send_tx_seq(MBX_CH_MAAP, mbx_tb::maap(1, 0x91E000000100ull, 8), 0x0100u);
    send_tx_seq(kAdp, a, 0x0100u);
    b_.idle(40);
    b_.tx_ready_pattern(0xFF);
    ck_.that("X2 equal SEQs leave by channel index, not from the channel served last",
             b_.wait_tx(3) && channels_of(b_.tx_frames) == std::vector<std::uint32_t>{acmp, kAdp, MBX_CH_MAAP});
    check_tx_mrp_first();
    b_.idle(8);
    bool drained = true;
    for (std::uint32_t c = 0; c < MBX_N_CH; ++c) {
        drained = drained && rd(ch_reg(c, MBX_CH_REG_TX_TAIL)) == tx_head_[c];
    }
    ck_.that("X2 every TX_TAIL reaches its TX_HEAD", drained);
}

// MRP first at a contested record boundary (#1109): an ACMP frame leaves
// into a slow sink, which then stalls; behind it another ACMP response, an
// AECP notification, a MAAP and two SRP records are committed in that order,
// then an ADP. The SRP records leave next, in their ring's order, and the
// rest in commit order, so the ACMP response still leaves before the AECP
// notification committed after it. No frame is cut. (On the model the first
// frame leaves whole at its commit: the order is the same.) It runs inside
// check_tx_commit_order, on that group's ring counters.
template <class Bench, class Check>
void Suite<Bench, Check>::check_tx_mrp_first() {
    const std::uint32_t acmp = MBX_CH_ACMP;
    const std::uint32_t aecp = MBX_CH_AECP;
    const auto r1 = mbx_tb::acmpdu(1, kOwnEid, kForeignEid);
    const auto r2 = mbx_tb::acmpdu(7, kOwnEid, kForeignEid);
    const auto note = mbx_tb::aecpdu(kForeignEid);
    const auto s = mbx_tb::mrp(mbx_tb::kEtherMsrp, std::vector<std::uint8_t>(20, 0));
    const auto a = mbx_tb::adpdu(0, kOwnEid);
    const auto m = mbx_tb::maap(1, 0x91E000000100ull, 8);
    const auto s2 = mbx_tb::mrp(mbx_tb::kEtherMsrp, std::vector<std::uint8_t>(36, 0x5A));
    b_.tx_frames.clear();
    b_.tx_ready_pattern(0x01);
    send_tx(acmp, r1, tx_w0(r1.size(), 0, MBX_TX_KIND), 0);
    b_.idle(40);
    b_.tx_ready_pattern(0x00);
    ck_.that("X2 the first ACMP frame has started before the others are committed",
             b_.tx_frames.size() == 1 && b_.tx_frames[0].channel == acmp);
    send_tx(acmp, r2, tx_w0(r2.size(), 0, MBX_TX_KIND), 0);
    send_tx(aecp, note, tx_w0(note.size(), 0, MBX_TX_KIND), 0);
    send_tx(MBX_CH_MAAP, m, tx_w0(m.size(), 0, MBX_TX_KIND), 0);
    send_tx(MBX_CH_SRP, s, tx_w0(s.size(), 0, MBX_TX_KIND), 0);
    send_tx(MBX_CH_SRP, s2, tx_w0(s2.size(), 0, MBX_TX_KIND), 0);
    send_tx(kAdp, a, tx_w0(a.size(), 0, MBX_TX_KIND), 0);
    b_.idle(40);
    b_.tx_ready_pattern(0x5A);
    ck_.that("X2 MRP first at a record boundary, then ACMP, AECP, MAAP and ADP as committed",
             b_.wait_tx(7) && channels_of(b_.tx_frames) ==
                                  std::vector<std::uint32_t>{acmp, MBX_CH_SRP, MBX_CH_SRP, acmp, aecp,
                                                             MBX_CH_MAAP, kAdp});
    if (b_.tx_frames.size() == 7) {
        ck_.that("X2 every frame whole, the frame in flight not cut for MRP",
                 same_bytes(b_.tx_frames[0].bytes, r1) && same_bytes(b_.tx_frames[1].bytes, s) &&
                 same_bytes(b_.tx_frames[2].bytes, s2) && same_bytes(b_.tx_frames[3].bytes, r2) &&
                 same_bytes(b_.tx_frames[4].bytes, note) && same_bytes(b_.tx_frames[5].bytes, m) &&
                 same_bytes(b_.tx_frames[6].bytes, a));
    }
}

// An SRP record committed while an AECP frame is part sent waits for that
// frame's last byte and then goes before the ACMP record committed ahead of
// it: the sink takes a few of the AECP frame's bytes and then stalls it.
template <class Bench, class Check>
void Suite<Bench, Check>::check_srp_behind_a_part_sent_frame() {
    tx_head_.assign(MBX_N_CH, 0);
    const std::uint32_t acmp = MBX_CH_ACMP;
    const std::uint32_t aecp = MBX_CH_AECP;
    const auto r1 = mbx_tb::acmpdu(1, kOwnEid, kForeignEid);
    const auto note = mbx_tb::aecpdu(kForeignEid);
    const auto s = mbx_tb::mrp(mbx_tb::kEtherMsrp, std::vector<std::uint8_t>(20, 0));
    b_.tx_frames.clear();
    b_.tx_ready_pattern(0x00);
    send_tx(aecp, note, tx_w0(note.size(), 0, MBX_TX_KIND), 0);
    send_tx(acmp, r1, tx_w0(r1.size(), 0, MBX_TX_KIND), 0);
    b_.idle(40);
    b_.tx_ready_pattern(0x01);
    b_.idle(40);
    b_.tx_ready_pattern(0x00);
    send_tx(MBX_CH_SRP, s, tx_w0(s.size(), 0, MBX_TX_KIND), 0);
    b_.idle(40);
    ck_.that("X3 the AECP frame is part sent when the SRP record is committed",
             b_.tx_open() && b_.tx_frames.size() == 1 && b_.tx_frames[0].channel == aecp &&
                 !b_.tx_frames[0].bytes.empty() && b_.tx_frames[0].bytes.size() < note.size());
    b_.tx_ready_pattern(0xFF);
    ck_.that("X3 an SRP record committed during an AECP frame leaves after it and before the ACMP committed earlier",
             b_.wait_tx(3) && channels_of(b_.tx_frames) == std::vector<std::uint32_t>{aecp, MBX_CH_SRP, acmp});
    if (b_.tx_frames.size() == 3) {
        ck_.that("X3 the part-sent AECP frame is whole", same_bytes(b_.tx_frames[0].bytes, note));
    }
    b_.idle(8);
    bool drained = true;
    for (std::uint32_t c = 0; c < MBX_N_CH; ++c) {
        drained = drained && rd(ch_reg(c, MBX_CH_REG_TX_TAIL)) == tx_head_[c];
    }
    ck_.that("X3 every TX_TAIL reaches its TX_HEAD", drained);
}

// A reset while an AECP frame is part sent cuts it and empties every ring. The
// merge keeps nothing of it: no byte of the cut frame leaves again, and the
// order holds at once. An ADP frame part sent after the reset, then ACMP and
// SRP records committed behind it, leave as ADP, SRP and ACMP, each whole.
template <class Bench, class Check>
void Suite<Bench, Check>::check_reset_during_a_part_sent_frame() {
    restart();
    tx_head_.assign(MBX_N_CH, 0);
    const std::uint32_t acmp = MBX_CH_ACMP;
    const std::uint32_t aecp = MBX_CH_AECP;
    const auto r1 = mbx_tb::acmpdu(1, kOwnEid, kForeignEid);
    const auto note = mbx_tb::aecpdu(kForeignEid);
    const auto s = mbx_tb::mrp(mbx_tb::kEtherMsrp, std::vector<std::uint8_t>(20, 0));
    const auto a = mbx_tb::adpdu(0, kOwnEid);
    b_.tx_frames.clear();
    b_.tx_ready_pattern(0x00);
    send_tx(aecp, note, tx_w0(note.size(), 0, MBX_TX_KIND), 0);
    b_.idle(40);
    b_.tx_ready_pattern(0x01);
    b_.idle(40);
    ck_.that("X3 the AECP frame is part sent when the reset comes",
             b_.tx_open() && b_.tx_frames.size() == 1 && b_.tx_frames[0].channel == aecp &&
                 !b_.tx_frames[0].bytes.empty() && b_.tx_frames[0].bytes.size() < note.size());
    restart();
    tx_head_.assign(MBX_N_CH, 0);
    b_.idle(400);
    ck_.that("X3 after the reset nothing leaves until a record is committed", b_.tx_frames.empty());
    b_.tx_ready_pattern(0x00);
    send_tx(kAdp, a, tx_w0(a.size(), 0, MBX_TX_KIND), 0);
    b_.idle(40);
    b_.tx_ready_pattern(0x01);
    b_.idle(24);
    b_.tx_ready_pattern(0x00);
    send_tx(acmp, r1, tx_w0(r1.size(), 0, MBX_TX_KIND), 0);
    send_tx(MBX_CH_SRP, s, tx_w0(s.size(), 0, MBX_TX_KIND), 0);
    b_.idle(40);
    b_.tx_ready_pattern(0xFF);
    ck_.that("X3 after a reset mid-frame, ADP, then SRP before the ACMP committed ahead of it, and nothing else",
             b_.wait_tx(3) && !b_.wait_tx(4, 400) &&
                 channels_of(b_.tx_frames) == std::vector<std::uint32_t>{kAdp, MBX_CH_SRP, acmp});
    if (b_.tx_frames.size() == 3) {
        ck_.that("X3 every frame after the reset whole", same_bytes(b_.tx_frames[0].bytes, a) &&
                                                          same_bytes(b_.tx_frames[1].bytes, s) &&
                                                          same_bytes(b_.tx_frames[2].bytes, r1));
    }
    bool drained = true;
    for (std::uint32_t c = 0; c < MBX_N_CH; ++c) {
        drained = drained && rd(ch_reg(c, MBX_CH_REG_TX_TAIL)) == tx_head_[c];
    }
    ck_.that("X3 after the reset every TX_TAIL reaches its TX_HEAD", drained);
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_tx_refusals() {
    tx_head_.assign(MBX_N_CH, 0);
    const auto a = mbx_tb::adpdu(0, kOwnEid);
    struct Bad {
        std::uint32_t w0;
        std::uint32_t w1;
    };
    const Bad bad[] = {
        {tx_w0(a.size(), 0, MBX_RX_KIND), 0},
        {tx_w0(a.size(), 0, MBX_TX_KIND), 1u << MBX_TXREC_W1_RSVD_LSB},
        {tx_w0(a.size(), MBX_N_IF, MBX_TX_KIND), 0},
        {tx_w0(13, 0, MBX_TX_KIND), 0},
        {tx_w0(MBX_CH_ADP_MAX_FRAME_BYTES + 2u, 0, MBX_TX_KIND), 0},
    };
    std::uint32_t n = 0;
    for (const Bad& x : bad) {
        send_tx(kAdp, a, x.w0, x.w1);
        b_.idle(40);
        ++n;
        ck_.dec("X1 a malformed TX record counts once in TX_ERR", rd(ch_reg(kAdp, MBX_CH_REG_TX_ERR)), n);
        ck_.dec("X1 and flushes the ring to TX_HEAD", rd(ch_reg(kAdp, MBX_CH_REG_TX_TAIL)), tx_head_[kAdp]);
    }
    ck_.dec("X1 no malformed record reached the wire", b_.tx_frames.size(), 0);
    static const std::uint32_t base[MBX_N_CH] = MBX_CH_TX_BASE_TBL;
    wr(base[kAdp] + 4u * (tx_head_[kAdp] & (MBX_CH_ADP_TX_WORDS - 1u)), tx_w0(a.size(), 0, MBX_TX_KIND));
    wr(base[kAdp] + 4u * ((tx_head_[kAdp] + 1u) & (MBX_CH_ADP_TX_WORDS - 1u)), 0);
    tx_head_[kAdp] = (tx_head_[kAdp] + 2u) & 0xFFFFu;
    wr(ch_reg(kAdp, MBX_CH_REG_TX_HEAD), tx_head_[kAdp]);
    b_.idle(40);
    ck_.dec("X1 a header whose payload lies past TX_HEAD is refused, not read", rd(ch_reg(kAdp, MBX_CH_REG_TX_ERR)),
            n + 1u);
    send_tx(kAdp, a, tx_w0(a.size(), 0, MBX_TX_KIND), 0);
    ck_.that("X1 the ring carries the next good record after the refusals", b_.wait_tx(1) &&
             same_bytes(b_.tx_frames[0].bytes, a));
}

// A wrong host counter (a partial reset, a driver bug) never lets the fabric
// write over a ring: an RX_TAIL or EVT_TAIL out of range leaves no free word,
// and a TX_HEAD more than the ring ahead of TX_TAIL is refused.
template <class Bench, class Check>
void Suite<Bench, Check>::check_bad_host_counters() {
    open(1u << kAdp);
    const auto d = mbx_tb::adpdu(2, 0);
    wr(ch_reg(kAdp, MBX_CH_REG_RX_TAIL), 40u);
    b_.send_frame(d, 0);
    (void)b_.drain_rx();
    ck_.dec("H0 an RX_TAIL ahead of RX_HEAD stores nothing: RX_HEAD stays", rx_head(kAdp), 0);
    ck_.dec("H0 and the frame counts in RX_DROP", rd(ch_reg(kAdp, MBX_CH_REG_RX_DROP)), 1);
    wr(ch_reg(kAdp, MBX_CH_REG_RX_TAIL), 0u);
    b_.send_frame(d, 0);
    (void)b_.drain_rx();
    ck_.that("H0 back in range, the next frame is stored", rx_head(kAdp) != 0u);

    // A whole, valid record at TX_TAIL, and a TX_HEAD a ring further on.
    static const std::uint32_t base[MBX_N_CH] = MBX_CH_TX_BASE_TBL;
    const auto a = mbx_tb::adpdu(0, kOwnEid);
    const std::uint32_t rec = MBX_TX_HDR_WORDS + static_cast<std::uint32_t>((a.size() + 3u) / 4u);
    wr(base[kAdp], tx_w0(a.size(), 0, MBX_TX_KIND));
    wr(base[kAdp] + 4u, 0u);
    for (std::size_t k = 0; k < a.size(); k += 4) {
        std::uint32_t w = 0;
        for (std::size_t j = 0; j < 4 && k + j < a.size(); ++j) {
            w |= static_cast<std::uint32_t>(a[k + j]) << (8u * j);
        }
        wr(base[kAdp] + 4u * (MBX_TX_HDR_WORDS + static_cast<std::uint32_t>(k / 4)), w);
    }
    wr(ch_reg(kAdp, MBX_CH_REG_TX_HEAD), rec + MBX_CH_ADP_TX_WORDS);
    b_.idle(60);
    ck_.dec("H1 a TX_HEAD more than the ring ahead of TX_TAIL is refused: TX_ERR counts it",
            rd(ch_reg(kAdp, MBX_CH_REG_TX_ERR)), 1);
    ck_.dec("H1 and nothing reaches the wire", b_.tx_frames.size(), 0);

    const std::uint32_t head = rd(MBX_REG_EVT_HEAD) & 0xFFFFu;
    wr(MBX_REG_EVT_TAIL, (head + 8u) & 0xFFFFu);
    wr(MBX_REG_TMR_DEADLINE, rd(MBX_REG_NOW_MS));
    wr(MBX_REG_TMR_CMD, (1u << MBX_TMR_CMD_OP_LSB) | (0x55u << MBX_TMR_CMD_TAG_LSB) | 2u);
    b_.ms(2);
    ck_.dec("H2 an EVT_TAIL ahead of EVT_HEAD posts nothing: EVT_HEAD stays", rd(MBX_REG_EVT_HEAD) & 0xFFFFu, head);
    wr(MBX_REG_EVT_TAIL, head);
    b_.ms(2);
    ck_.dec("H2 back in range, the waiting expiry posts", rd(MBX_REG_EVT_HEAD) & 0xFFFFu, (head + MBX_EV_WORDS) & 0xFFFFu);
}

template <class Bench, class Check>
std::vector<std::uint32_t> Suite<Bench, Check>::take_event() {
    std::vector<std::uint32_t> w;
    if ((rd(MBX_REG_EVT_HEAD) & 0xFFFFu) == evt_tail_) {
        return w;
    }
    for (std::uint32_t i = 0; i < MBX_EV_WORDS; ++i) {
        w.push_back(rd(MBX_EVT_BASE + 4u * ((evt_tail_ + i) & (MBX_EVT_WORDS - 1u))));
    }
    evt_tail_ = (evt_tail_ + MBX_EV_WORDS) & 0xFFFFu;
    wr(MBX_REG_EVT_TAIL, evt_tail_);
    return w;
}

inline std::uint32_t ev_type(const std::vector<std::uint32_t>& e) {
    return e.empty() ? 0u : field(e[0], MBX_EVREC_W0_TYPE_LSB, MBX_EVREC_W0_TYPE_WIDTH);
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_link_and_gm_events() {
    ck_.that("E0 no event before anything changes", take_event().empty());
    wr(MBX_REG_IRQ_ENABLE, 1u << MBX_IRQ_ENABLE_EVT_LSB);
    b_.ms(2);
    b_.set_link(1);
    b_.idle(8);
    ck_.dec("E0 an enabled event level raises the interrupt", b_.irq(), 1);
    auto e = take_event();
    ck_.dec("E0 a link rise posts a LINK event", ev_type(e), MBX_EV_TYPE_LINK);
    ck_.dec("E0 carrying the level", e.size() == 4 ? field(e[1], MBX_EV_LINK_W1_UP_LSB, 1) : 9u, 1);
    ck_.dec("E0 and NOW_MS", e.size() == 4 ? e[3] : 0u, 2);
    b_.idle(2);
    ck_.dec("E0 consuming it (EVT_TAIL) drops the line", b_.irq(), 0);
    b_.gm_change(0, 0xA1A2A3A4A5A6A7A8ull, 7);
    b_.idle(8);
    e = take_event();
    ck_.dec("E1 a grandmaster change posts a GM event", ev_type(e), MBX_EV_TYPE_GM);
    ck_.hex("E1 GM ID_LO", e.size() == 4 ? e[1] : 0u, 0xA5A6A7A8u);
    ck_.hex("E1 GM ID_HI", e.size() == 4 ? e[2] : 0u, 0xA1A2A3A4u);
    ck_.dec("E1 GM DOMAIN", e.size() == 4 ? field(e[3], MBX_EV_GM_W3_DOMAIN_LSB, 8) : 0u, 7);
    ck_.dec("E1 SEQ counts the postings", e.size() == 4 ? field(e[0], MBX_EVREC_W0_SEQ_LSB, 16) : 0u, 1);
    fill_event_ring_with_expiries();
    b_.set_link(0);
    b_.idle(30);
    b_.set_link(1);
    b_.idle(30);
    b_.set_link(0);
    b_.idle(30);
    std::uint32_t links = 0;
    std::uint32_t last_up = 9;
    std::uint32_t taken = 0;   // a ring that never empties fails the checks behind the loop
    for (std::vector<std::uint32_t> x = take_event(); !x.empty() && taken < 2u * MBX_EVT_WORDS; x = take_event()) {
        ++taken;
        if (ev_type(x) == MBX_EV_TYPE_LINK) {
            ++links;
            last_up = field(x[1], MBX_EV_LINK_W1_UP_LSB, 1);
        }
        b_.idle(8);
    }
    ck_.dec("E2 a link that flapped while the ring was full posts once", links, 1);
    ck_.dec("E2 with its level at posting time", last_up, 0);
    bool levels = true;
    for (std::uint32_t mask = 1u << MBX_N_IF; mask-- > 0;) {   // down to 0: the link is down behind it, as before it
        b_.set_link(mask);
        b_.idle(8);
        levels = levels && field(rd(MBX_REG_LINK), MBX_LINK_UP_LSB, MBX_LINK_UP_WIDTH) == mask;
    }
    ck_.that("E3 LINK reads the level of every interface, each up and down", levels);
}

template <class Bench, class Check>
void Suite<Bench, Check>::fill_event_ring_with_expiries() {
    const std::uint32_t now = rd(MBX_REG_NOW_MS);
    for (std::uint32_t s = 0; s < MBX_EVT_WORDS / MBX_EV_WORDS; ++s) {
        wr(MBX_REG_TMR_DEADLINE, now);
        wr(MBX_REG_TMR_CMD, (1u << MBX_TMR_CMD_OP_LSB) | ((0x100u + s) << MBX_TMR_CMD_TAG_LSB) | (s % MBX_N_TIMERS));
        b_.idle(MBX_N_TIMERS + 8u);
    }
    ck_.dec("E2 the ring is full of expiries", (rd(MBX_REG_EVT_HEAD) - evt_tail_) & 0xFFFFu, MBX_EVT_WORDS);
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_timers() {
    const std::uint32_t now = rd(MBX_REG_NOW_MS);
    auto arm = [&](std::uint32_t slot, std::uint32_t tag, std::uint32_t dl) {
        wr(MBX_REG_TMR_DEADLINE, dl);
        wr(MBX_REG_TMR_CMD, (1u << MBX_TMR_CMD_OP_LSB) | (tag << MBX_TMR_CMD_TAG_LSB) | slot);
    };
    arm(3, 0x1234, now + 5u);
    arm(4, 0x4444, now + 3u);
    wr(MBX_REG_TMR_CMD, (2u << MBX_TMR_CMD_OP_LSB) | 4u);
    arm(5, 0x0001, now + 4u);
    arm(5, 0x0002, now + 6u);
    b_.ms(4);
    ck_.that("M0 no event by +4 ms: slot 3 not before its deadline, slot 4 cancelled, slot 5 re-armed",
             take_event().empty());
    b_.ms(1);
    auto e = take_event();
    ck_.dec("M0 slot 3 expires at its deadline", ev_type(e), MBX_EV_TYPE_TIMER);
    ck_.hex("M0 with the tag of its arm", e.size() == 4 ? field(e[1], MBX_EV_TIMER_W1_TAG_LSB, 16) : 0u, 0x1234);
    ck_.dec("M0 and its slot", e.size() == 4 ? field(e[1], MBX_EV_TIMER_W1_SLOT_LSB, 8) : 0u, 3);
    ck_.dec("M0 and its deadline", e.size() == 4 ? e[2] : 0u, now + 5u);
    b_.ms(1);
    e = take_event();
    ck_.hex("M1 a re-armed slot expires once, with the second arm's tag",
            e.size() == 4 ? field(e[1], MBX_EV_TIMER_W1_TAG_LSB, 16) : 0u, 0x0002);
    b_.ms(5);
    ck_.that("M1 a cancelled slot and the replaced arm post nothing", take_event().empty());
    arm(6, 0x0066, rd(MBX_REG_NOW_MS) - 1u);
    b_.idle(MBX_N_TIMERS + 8u);
    e = take_event();
    ck_.hex("M2 a deadline already past expires at once",
            e.size() == 4 ? field(e[1], MBX_EV_TIMER_W1_TAG_LSB, 16) : 0u, 0x0066);
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_tick() {
    b_.ms(25);
    ck_.that("K0 no TICK while TICK_CTL.EN is clear", take_event().empty());
    wr(MBX_REG_TICK_CTL, 1);
    b_.ms(MBX_TICK_MS - 1u);
    ck_.that("K0 no TICK before one period", take_event().empty());
    b_.ms(1);
    auto e = take_event();
    ck_.dec("K0 one period posts a TICK", ev_type(e), MBX_EV_TYPE_TICK);
    ck_.dec("K0 counting one tick", e.size() == 4 ? field(e[1], MBX_EV_TICK_W1_COUNT_LSB, 16) : 0u, 1);
    fill_event_ring_with_expiries();
    b_.ms(5u * MBX_TICK_MS);
    std::uint32_t ticks = 0;
    std::uint32_t records = 0;
    std::uint32_t taken = 0;   // a ring that never empties fails the checks behind the loop
    for (std::vector<std::uint32_t> x = take_event(); !x.empty() && taken < 2u * MBX_EVT_WORDS; x = take_event()) {
        ++taken;
        if (ev_type(x) == MBX_EV_TYPE_TICK) {
            ticks += field(x[1], MBX_EV_TICK_W1_COUNT_LSB, 16);
            ++records;
        }
        b_.idle(8);
    }
    ck_.dec("K1 ticks counted while the ring was full are posted as one record", records, 1);
    ck_.dec("K1 carrying every tick", ticks, 5);
    wr(MBX_REG_TICK_CTL, 0);
    b_.ms(3u * MBX_TICK_MS);
    ck_.that("K2 clearing EN stops the ticks", take_event().empty());
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_gm_snapshot() {
    b_.set_gm(0, 0x1111111122222222ull, 3);
    b_.idle(2);
    const std::uint32_t lo = rd(MBX_IF_BASE + MBX_IF_REG_GM_LO);
    b_.set_gm(0, 0x3333333344444444ull, 9);
    b_.idle(2);
    const std::uint32_t hi = rd(MBX_IF_BASE + MBX_IF_REG_GM_HI);
    const std::uint32_t dom = rd(MBX_IF_BASE + MBX_IF_REG_DOMAIN);
    ck_.hex("G0 GM_LO reads the live identity", lo, 0x22222222u);
    ck_.hex("G0 GM_HI reads the snapshot GM_LO took", hi, 0x11111111u);
    ck_.dec("G0 DOMAIN reads the same snapshot", dom, 3);
}

//! GM_LO's word and the GM_HI snapshot it takes are one identity whichever
//! cycle the identity changes in: the change lands after edge k of the GM_LO
//! read, k from 0 (before it) to 7, through either adapter. The sweep must see
//! GM_LO take both identities, or it never crossed the sample.
template <class Bench, class Check>
void Suite<Bench, Check>::check_gm_coherent() {
    constexpr std::uint64_t kOld = 0x1111111122222222ull;
    constexpr std::uint64_t kNew = 0x3333333344444444ull;
    unsigned torn = 0;
    unsigned saw_old = 0;
    unsigned saw_new = 0;
    for (unsigned k = 0; k < 8; ++k) {
        b_.set_gm(0, kOld, 3);
        b_.idle(2);
        unsigned edges = 0;
        if (k == 0) {
            b_.set_gm(0, kNew, 9);
        }
        b_.on_clock = [&] {
            if (++edges == k) {
                b_.set_gm(0, kNew, 9);
            }
        };
        const std::uint32_t lo = rd(MBX_IF_BASE + MBX_IF_REG_GM_LO);
        b_.on_clock = nullptr;
        const std::uint64_t got = (static_cast<std::uint64_t>(rd(MBX_IF_BASE + MBX_IF_REG_GM_HI)) << 32) | lo;
        torn += (got != kOld && got != kNew) ? 1u : 0u;
        saw_old += lo == static_cast<std::uint32_t>(kOld) ? 1u : 0u;
        saw_new += lo == static_cast<std::uint32_t>(kNew) ? 1u : 0u;
    }
    ck_.dec("G1 GM_LO and GM_HI read one identity, whichever cycle it changes in", torn, 0);
    ck_.that("G1 the change fell both before and after GM_LO's sample", saw_old > 0 && saw_new > 0);
}

// ---- lane FC: the full-tuple filter -------------------------------------------
//
// The owner's table (#664, comment 6014311316; REQUIREMENTS.md section 1,
// NFR-SCOUT-08, the FR_NFR.md section 3.4.2 hooks): each channel matches its
// exact tuple (VLAN tag absent, destination MAC, EtherType, AVTP subtype), then
// its identity term. The frames are the clauses' (frames.hpp), never the
// contract's tables.

//! Every channel open, the identities written, the MAAP range 8 addresses at
//! 91:E0:00:00:01:00.
template <class Bench, class Check>
void Suite<Bench, Check>::filter_up() {
    open((1u << MBX_N_CH) - 1u);
    wr(MBX_REG_MAAP_BASE_LO, 0x00000100u);
    wr(MBX_REG_MAAP_BASE_HI, 0x91E0u);
    wr(MBX_REG_MAAP_COUNT, 8u);
}

template <class Bench, class Check>
std::vector<typename Suite<Bench, Check>::Row> Suite<Bench, Check>::table_rows() {
    const std::vector<std::uint8_t> mrpdu = {0x00, 0x01, 0x22, 0x04, 0x00, 0x00};
    return {
        {"adp", MBX_CH_ADP, mbx_tb::adpdu(2, 0), true},
        {"acmp, multicast", MBX_CH_ACMP, mbx_tb::acmpdu(0, kOwnEid, kForeignEid), true},
        {"acmp, own unicast", MBX_CH_ACMP, mbx_tb::to(mbx_tb::acmpdu(0, kOwnEid, kForeignEid), kOwnMac), true},
        {"aecp, command", MBX_CH_AECP, mbx_tb::aecp(0, kOwnEid, kForeignEid), true},
        {"aecp, response", MBX_CH_AECP, mbx_tb::aecp(1, kForeignEid, kOwnEid, kOwnMac, kControllerAvailable), true},
        {"maap", MBX_CH_MAAP, mbx_tb::maap(1, 0x91E000000100ull + 6u, 4), true},
        {"maap, DEFEND to own unicast", MBX_CH_MAAP, mbx_tb::to(mbx_tb::maap(2, 0x91E000000100ull, 8), kOwnMac), true},
        {"srp MSRP", MBX_CH_SRP, mbx_tb::mrp(mbx_tb::kEtherMsrp, mrpdu), false},
        {"srp MVRP", MBX_CH_SRP, mbx_tb::mrp(mbx_tb::kEtherMvrp, mrpdu), false},
    };
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_tuple_controls() {
    filter_up();
    for (const Row& r : table_rows()) {
        const Verdict v = offer(r.frame);
        const std::string row = std::string(" (") + r.name + ")";
        ck_.dec(("Q0 a valid frame reaches its channel" + row).c_str(), v.channel, r.channel);
        ck_.that(("Q0 its record is the frame, byte for byte" + row).c_str(), same_bytes(v.record.bytes, r.frame));
        ck_.dec(("Q0 a valid frame never counts in FILTER_MISMATCH" + row).c_str(), v.mismatched, 0);
    }
    ck_.dec("Q0 and sets no IRQ_STATUS.ERR", field(rd(MBX_REG_IRQ_STATUS), MBX_IRQ_STATUS_ERR_LSB, 1), 0);
}

//! A frame that must reach no channel (no RX record, no RX_PASS) and move
//! FILTER_MISMATCH by `counted`.
template <class Bench, class Check>
void Suite<Bench, Check>::check_rejected(const std::string& what, const std::vector<std::uint8_t>& f,
                                         std::uint32_t counted) {
    const Verdict v = offer(f);
    ck_.dec((what + ": no RX record, no delivery").c_str(), v.channel, MBX_N_CH);
    ck_.dec((what + (counted != 0u ? ": FILTER_MISMATCH counts it once" : ": FILTER_MISMATCH does not count it"))
                .c_str(),
            v.mismatched, counted);
}

// Each tuple element changed alone, per row. A tag, or a refused identity,
// counts nothing; a destination, EtherType or subtype that leaves no tuple
// holding counts once.
template <class Bench, class Check>
void Suite<Bench, Check>::check_tuple_rejections() {
    filter_up();
    for (const Row& r : table_rows()) {
        const std::string row = std::string(" (") + r.name + ")";
        check_rejected("Q1 tagged, it" + row, mbx_tb::tagged(r.frame), 0);
        std::uint64_t other = kForeignMac;                  // a unicast nobody here owns: flooded traffic
        if (r.channel == MBX_CH_ADP) {
            other = mbx_tb::kIdentifyMac;                   // the other ATDECC multicast address
        } else if (r.channel == MBX_CH_MAAP && (r.frame[0] & 0x01u) != 0u) {
            other = mbx_tb::kAdpAcmpMac;                    // the multicast row; the DEFEND row keeps kForeignMac
        } else if (r.channel == MBX_CH_SRP) {               // each MRP application at the other's address
            other = r.frame[5] == 0x0Eu ? mbx_tb::kMvrpMac : mbx_tb::kMsrpMac;
        }
        check_rejected("Q2 to another destination MAC, it" + row, mbx_tb::to(r.frame, other), 1);
        const std::uint16_t et = r.avtp ? mbx_tb::kEtherMvrp
                                        : (r.frame[5] == 0x0Eu ? mbx_tb::kEtherMvrp : mbx_tb::kEtherMsrp);
        check_rejected("Q3 under another control EtherType, it" + row, mbx_tb::with_ethertype(r.frame, et), 1);
        if (r.avtp) {
            check_rejected("Q4 with an unassigned AVTP subtype, it" + row,
                           mbx_tb::with_subtype(r.frame, mbx_tb::kSubReserved), 1);
        } else {
            // MSRP and MVRP read no subtype: AVTP at their address selects no channel, whatever byte 14 holds
            const auto avtp = mbx_tb::with_ethertype(r.frame, mbx_tb::kEtherAvtp);
            check_rejected("Q4 as AVTP, a wrong AVTP subtype cannot select srp" + row, avtp, 1);
            check_rejected("Q4 as AVTP with the ADP subtype, it cannot select srp" + row,
                           mbx_tb::with_subtype(avtp, mbx_tb::kSubAdp), 1);
        }
    }
    check_rejected("Q3 under a non-control EtherType (gPTP), an ADPDU",
                   mbx_tb::with_ethertype(mbx_tb::adpdu(2, 0), mbx_tb::kEtherPtp), 0);
    // the identity term, each refusal uncounted: the tuple held
    check_rejected("Q5 ENTITY_DISCOVER for another entity", mbx_tb::adpdu(2, kForeignEid), 0);
    check_rejected("Q5 ENTITY_AVAILABLE of this entity", mbx_tb::adpdu(0, kOwnEid), 0);
    check_rejected("Q5 ACMP for neither this talker nor this listener", mbx_tb::acmpdu(0, kForeignEid, kForeignEid), 0);
    check_rejected("Q5 an AECP command for another target, even with this controller",
                   mbx_tb::aecp(0, kForeignEid, kOwnEid), 0);
    check_rejected("Q5 an AECP response for another controller, even to this target",
                   mbx_tb::aecp(1, kOwnEid, kForeignEid), 0);
    check_rejected("Q5 a MAAP PROBE beside this entity's range", mbx_tb::maap(1, 0x91E000000100ull + 8u, 4), 0);
    ck_.dec("Q5 no frame was refused for size, space or rate", rd(ch_reg(kAdp, MBX_CH_REG_RX_DROP)) +
            rd(ch_reg(kAdp, MBX_CH_REG_RATE_DROP)) + rd(ch_reg(MBX_CH_AECP, MBX_CH_REG_RATE_DROP)), 0);
}

// AAF and CRF have no channel (#664: the SR class VLAN carries them). Stray
// untagged ones are control-EtherType frames no tuple holds: never delivered,
// counted once; the tagged media the fabric carries count nothing.
template <class Bench, class Check>
void Suite<Bench, Check>::check_stream_data() {
    filter_up();
    check_rejected("Q6 untagged AAF to a stream address", mbx_tb::stream_pdu(mbx_tb::kSubAaf), 1);
    check_rejected("Q6 untagged CRF to a stream address", mbx_tb::stream_pdu(mbx_tb::kSubCrf), 1);
    check_rejected("Q6 untagged AAF to the ADP and ACMP address",
                   mbx_tb::stream_pdu(mbx_tb::kSubAaf, mbx_tb::kAdpAcmpMac), 1);
    check_rejected("Q6 untagged CRF to this interface's own MAC", mbx_tb::stream_pdu(mbx_tb::kSubCrf, kOwnMac), 1);
    check_rejected("Q6 tagged AAF, the media path's", mbx_tb::tagged(mbx_tb::stream_pdu(mbx_tb::kSubAaf)), 0);
    check_rejected("Q6 tagged CRF, the media path's", mbx_tb::tagged(mbx_tb::stream_pdu(mbx_tb::kSubCrf)), 0);
}

// Two-sided AECP (Milan v1.2 5.4.5.3; IEEE 1722.1-2021 Table 9-1, 9.2.2.7 and
// 9.2.2.8): a command passes on target_entity_id, a response on
// controller_entity_id, whatever the other identity holds.
template <class Bench, class Check>
void Suite<Bench, Check>::check_aecp_both_directions() {
    filter_up();
    const auto reply = mbx_tb::aecp(1, kForeignEid, kOwnEid, kOwnMac, kControllerAvailable);
    const Verdict v = offer(reply);
    ck_.dec("Q7 the CONTROLLER_AVAILABLE response for this controller reaches the AECP ring", v.channel,
            MBX_CH_AECP);
    ck_.that("Q7 its record is the response, byte for byte", same_bytes(v.record.bytes, reply));
    check_rejected("Q7 a CONTROLLER_AVAILABLE response for another controller",
                   mbx_tb::aecp(1, kOwnEid, kForeignEid, kOwnMac, kControllerAvailable), 0);
    std::uint32_t commands = 0;
    std::uint32_t responses = 0;
    std::uint32_t wrong_way = 0;
    for (std::uint8_t mt = 0; mt < 16u; ++mt) {
        // Table 9-1: a command is even, its response the next odd value
        const bool command = (mt & 1u) == 0u;
        const Verdict to_target = offer(mbx_tb::aecp(mt, kOwnEid, kForeignEid));
        const Verdict to_controller = offer(mbx_tb::aecp(mt, kForeignEid, kOwnEid));
        commands += command && to_target.channel == MBX_CH_AECP ? 1u : 0u;
        responses += !command && to_controller.channel == MBX_CH_AECP ? 1u : 0u;
        wrong_way += (command ? to_controller.channel : to_target.channel) != MBX_N_CH ? 1u : 0u;
        wrong_way += to_target.mismatched + to_controller.mismatched;
    }
    ck_.dec("Q7 every command type (even) for this target passes", commands, 8);
    ck_.dec("Q7 every response type (odd) for this controller passes", responses, 8);
    ck_.dec("Q7 no command passes on its controller, no response on its target, none counted", wrong_way, 0);
}

// Own unicast is the arrival interface's OWN_MAC, never any unicast: each
// interface index the stream can name, against each interface's MAC, for
// every `own` tuple (AECP, the ACMP tolerance, the MAAP DEFEND). An index with
// no interface behind it has no own MAC.
template <class Bench, class Check>
void Suite<Bench, Check>::check_own_mac_per_interface() {
    filter_up();
    std::uint32_t right = 0;
    std::uint32_t wrong = 0;
    std::uint32_t counted = 0;
    std::uint32_t indexed = 0;
    for (std::uint32_t r = 0; r < kIfIndices; ++r) {
        for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
            const auto cmd = mbx_tb::aecp(0, kOwnEid, kForeignEid, kOwnMac + i);
            const auto tol = mbx_tb::to(mbx_tb::acmpdu(0, kOwnEid, kForeignEid), kOwnMac + i);
            const auto defend = mbx_tb::to(mbx_tb::maap(2, 0x91E000000100ull, 8), kOwnMac + i);
            const Verdict a = offer(cmd, r);
            const Verdict b = offer(tol, r);
            const Verdict d = offer(defend, r);
            if (r == i) {
                right += (a.channel == MBX_CH_AECP ? 1u : 0u) + (b.channel == MBX_CH_ACMP ? 1u : 0u) +
                         (d.channel == MBX_CH_MAAP ? 1u : 0u);
                indexed += field(a.record.w0, MBX_RXREC_W0_IF_LSB, MBX_RXREC_W0_IF_WIDTH) == r ? 1u : 0u;
                indexed += field(d.record.w0, MBX_RXREC_W0_IF_LSB, MBX_RXREC_W0_IF_WIDTH) == r ? 1u : 0u;
            } else {
                wrong += (a.channel != MBX_N_CH ? 1u : 0u) + (b.channel != MBX_N_CH ? 1u : 0u) +
                         (d.channel != MBX_N_CH ? 1u : 0u);
                counted += a.mismatched + b.mismatched + d.mismatched;
            }
        }
    }
    const std::uint32_t pairs = kIfIndices * MBX_N_IF - MBX_N_IF;
    ck_.dec("Q8 each interface's own MAC passes AECP, the ACMP tolerance and a MAAP DEFEND on that interface", right,
            3u * MBX_N_IF);
    ck_.dec("Q8 with the record's IF the arrival interface", indexed, 2u * MBX_N_IF);
    ck_.dec("Q8 another interface's own MAC, or one on an index with no interface, reaches no ring", wrong, 0);
    ck_.dec("Q8 and counts once each in FILTER_MISMATCH", counted, 3u * pairs);
    check_rejected("Q8 a MAC differing from OWN_MAC in MAC[47:32] only",
                   mbx_tb::aecp(0, kOwnEid, kForeignEid, kOwnMac ^ 0x020000000000ull), 1);
    check_rejected("Q8 a MAC differing from OWN_MAC in MAC[31:0] only",
                   mbx_tb::aecp(0, kOwnEid, kForeignEid, kOwnMac ^ 0x000000000100ull), 1);
    set_own_mac(0, kOwnMac + 0x10000u);
    check_rejected("Q8 rewritten, the old own MAC", mbx_tb::aecp(0, kOwnEid, kForeignEid), 1);
    ck_.dec("Q8 rewritten, the new own MAC passes",
            offer(mbx_tb::aecp(0, kOwnEid, kForeignEid, kOwnMac + 0x10000u)).channel, MBX_CH_AECP);
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_filter_mismatch_count() {
    // closed channels: the counter judges the tuple, not FILTER_EN
    check_rejected("Q9 with every channel closed, a valid ADPDU", mbx_tb::adpdu(2, 0), 0);
    check_rejected("Q9 with every channel closed, an untagged AAF", mbx_tb::stream_pdu(mbx_tb::kSubAaf), 1);
    ck_.dec("Q9 a mismatch sets IRQ_STATUS.ERR", field(rd(MBX_REG_IRQ_STATUS), MBX_IRQ_STATUS_ERR_LSB, 1), 1);
    wr(MBX_REG_IRQ_STATUS, 1u << MBX_IRQ_STATUS_ERR_LSB);
    filter_up();
    for (unsigned k = 0; k < 5u; ++k) {
        b_.send_frame(mbx_tb::to(mbx_tb::adpdu(2, 0), mbx_tb::kIdentifyMac), 0);
    }
    b_.drain_rx(8000);
    ck_.dec("Q9 five tuple failures in a row count five", mismatches(), 6);
    wr(MBX_REG_IRQ_STATUS, 1u << MBX_IRQ_STATUS_ERR_LSB);
    for (const Row& r : table_rows()) {
        static_cast<void>(offer(r.frame));
        static_cast<void>(offer(mbx_tb::tagged(r.frame)));
    }
    static_cast<void>(offer(mbx_tb::adpdu(2, kForeignEid)));
    static_cast<void>(offer(mbx_tb::eth(mbx_tb::kAdpAcmpMac, mbx_tb::kEtherAvtp, 14)));
    ck_.dec("Q9 valid, tagged and identity-refused frames, and one that ends before byte 14, leave it", mismatches(),
            6);
    ck_.dec("Q9 and set no IRQ_STATUS.ERR", field(rd(MBX_REG_IRQ_STATUS), MBX_IRQ_STATUS_ERR_LSB, 1), 0);
}

// The token buckets stay (NFR-SCOUT-02), and a refusal by the filter takes no
// token: the bucket is observed apart from the tuple and the identity term.
template <class Bench, class Check>
void Suite<Bench, Check>::check_tokens_apart() {
    filter_up();
    const std::uint32_t burst = MBX_CH_ADP_RATE_BURST;
    for (std::uint32_t k = 0; k < 2u * burst; ++k) {
        b_.send_frame(mbx_tb::to(mbx_tb::adpdu(2, 0), mbx_tb::kIdentifyMac), 0);
        b_.send_frame(mbx_tb::adpdu(2, kForeignEid), 0);
    }
    b_.drain_rx(40000);
    for (std::uint32_t k = 0; k < burst + 2u; ++k) {
        b_.send_frame(mbx_tb::adpdu(2, kOwnEid), 0);
    }
    b_.drain_rx(40000);
    ck_.dec("Q10 refusals by the filter take no token: a full burst still passes after them", rx_pass(kAdp), burst);
    ck_.dec("Q10 the bucket holds the frame past it and refuses the one behind that in RATE_DROP",
            rd(ch_reg(kAdp, MBX_CH_REG_RATE_DROP)), 1);
    ck_.dec("Q10 and FILTER_MISMATCH counts the tuple failures only", mismatches(), 2u * burst);
}

// Every channel's four counters by value (#1321). No two counters of a channel
// hold the same count, so one read at the address of another of its channel
// shows. RX_PASS is the same for some channels: exchanged there, it does not.
template <class Bench, class Check>
void Suite<Bench, Check>::check_counters_of_every_channel() {
    static const std::uint32_t kBurst[MBX_N_CH] = MBX_CH_RATE_BURST_TBL;
    const auto tx_err = [](std::uint32_t c) { return 1u + c; };
    const auto rate_drop = [](std::uint32_t c) { return 10u + c; };
    const auto rx_drop = [](std::uint32_t c) { return 20u + c; };
    const auto rx_pass = [&](std::uint32_t c) { return kBurst[c] + 1u; };
    tx_head_.assign(MBX_N_CH, 0);
    filter_up();
    const auto rows = table_rows();
    for (std::uint32_t c = 0; c < MBX_N_CH; ++c) {
        const auto row = std::find_if(rows.begin(), rows.end(), [&](const Row& r) { return r.channel == c; });
        const auto send = [&](std::uint32_t n) {
            for (std::uint32_t k = 0; k < n; ++k) {
                b_.send_frame(row->frame, 0);
                b_.drain_rx();
            }
        };
        wr(ch_reg(c, MBX_CH_REG_RX_TAIL), (rx_tail_[c] + 1u) & 0xFFFFu);   // ahead of RX_HEAD: no free word
        send(rx_drop(c));
        wr(ch_reg(c, MBX_CH_REG_RX_TAIL), rx_tail_[c]);
        for (std::uint32_t k = 0; k < kBurst[c]; ++k) {
            send(1);
            release(c, peek(c));
        }
        send(1u + rate_drop(c));   // the first is held, and passes at the refill below
        for (std::uint32_t k = 0; k < tx_err(c); ++k) {
            send_tx(c, row->frame, tx_w0(row->frame.size(), 0, MBX_RX_KIND), 0);
            b_.idle(40);
        }
    }
    b_.ms(kRefillMs);
    for (std::uint32_t c = 0; c < MBX_N_CH; ++c) {
        const std::string of = " of channel " + std::to_string(c);
        const std::set<std::uint32_t> counts{rx_drop(c), rate_drop(c), tx_err(c), rx_pass(c)};
        ck_.dec(("N0 different counts" + of).c_str(), static_cast<std::uint32_t>(counts.size()), 4);
        ck_.dec(("N0 RX_DROP" + of).c_str(), rd(ch_reg(c, MBX_CH_REG_RX_DROP)), rx_drop(c));
        ck_.dec(("N0 RATE_DROP" + of).c_str(), rd(ch_reg(c, MBX_CH_REG_RATE_DROP)), rate_drop(c));
        ck_.dec(("N0 TX_ERR" + of).c_str(), rd(ch_reg(c, MBX_CH_REG_TX_ERR)), tx_err(c));
        ck_.dec(("N0 RX_PASS" + of).c_str(), rd(ch_reg(c, MBX_CH_REG_RX_PASS)), rx_pass(c));
    }
}

template <class Bench, class Check>
typename Suite<Bench, Check>::InFlight Suite<Bench, Check>::one_in_flight(std::uint32_t n, std::uint16_t first_seq,
                                                                          bool paced) {
    const std::uint32_t ch = MBX_CH_AECP;
    InFlight run;
    for (std::uint32_t k = 0; k < n; ++k) {
        const auto f = aecp_read(static_cast<std::uint16_t>(first_seq + k));
        const std::uint32_t before = rx_pass(ch);
        b_.send_frame(f, 0);
        b_.drain_rx();
        std::uint32_t waited = 0;
        while (rx_pass(ch) == before && waited <= MBX_CH_AECP_RATE_REFILL_MS) {
            b_.ms(1);
            ++waited;
        }
        if (rx_pass(ch) == before) {
            break;
        }
        const Record r = peek(ch);
        run.in_order = run.in_order && same_bytes(r.bytes, f);
        release(ch, r);
        ++run.delivered;
        run.at_once += waited == 0u ? 1u : 0u;
        run.longest = waited > run.longest ? waited : run.longest;
        if (paced && waited == 0u) {
            b_.ms(1);
        }
    }
    return run;
}

// #917 (#665 ruling item 2): a frame the bucket has no token for is held and
// committed at the next refill; only a passing frame that fits behind a held
// one is dropped, and RATE_DROP counts it. On the AECP channel, with the
// workload #917 measured: a controller that keeps one command in flight, which
// a dropped command costs a timeout and a retry (IEEE 1722.1-2021 9.3.2.6,
// 9.3.6).
template <class Bench, class Check>
void Suite<Bench, Check>::check_held_not_dropped() {
    const std::uint32_t ch = MBX_CH_AECP;
    const std::uint32_t burst = MBX_CH_AECP_RATE_BURST;
    const std::uint32_t refill = MBX_CH_AECP_RATE_REFILL_MS;
    auto dropped = [&]() { return rd(ch_reg(ch, MBX_CH_REG_RATE_DROP)) + rd(ch_reg(ch, MBX_CH_REG_RX_DROP)); };
    auto err = [&]() { return field(rd(MBX_REG_IRQ_STATUS), MBX_IRQ_STATUS_ERR_LSB, 1); };
    open(1u << ch);
    const InFlight h0 = one_in_flight(50, 0x4000, false);
    ck_.dec("B0 fifty AECP commands, each sent at line rate as the one before it is delivered, are all delivered",
            h0.delivered, 50);
    ck_.that("B0 in order, byte for byte", h0.in_order);
    ck_.dec("B0 none counts in RATE_DROP or RX_DROP", dropped(), 0);
    ck_.dec("B0 the bucket's burst is delivered at once", h0.at_once, burst);
    ck_.that("B0 and every command after it within one refill period", h0.longest >= 1u && h0.longest <= refill);
    ck_.dec("B0 and holding a command sets no IRQ_STATUS.ERR", err(), 0);

    b_.ms(refill);   // one token
    const auto a = aecp_read(0x5001);
    const auto b = aecp_read(0x5002);
    const auto c = aecp_read(0x5003);
    const std::uint32_t pass0 = rx_pass(ch);
    b_.send_frame(a, 0);
    b_.send_frame(b, 0);
    b_.send_frame(c, 0);
    b_.drain_rx();
    ck_.dec("B1 of three commands back to back on one token, the first is delivered at once", rx_pass(ch) - pass0, 1);
    ck_.dec("B1 the third, behind the held second, is dropped and counted in RATE_DROP",
            rd(ch_reg(ch, MBX_CH_REG_RATE_DROP)), 1);
    ck_.dec("B1 and the drop sets IRQ_STATUS.ERR", err(), 1);
    const Record ra = peek(ch);
    release(ch, ra);
    b_.ms(refill);
    ck_.dec("B1 the held second is delivered at the next refill", rx_pass(ch) - pass0, 2);
    const Record rb = peek(ch);
    release(ch, rb);
    ck_.that("B1 the records are the first and the second, byte for byte, in order",
             same_bytes(ra.bytes, a) && same_bytes(rb.bytes, b));
    b_.ms(2u * refill);
    ck_.dec("B1 the third never reaches the ring", rx_pass(ch) - pass0, 2);
    ck_.dec("B1 RATE_DROP counts it once", rd(ch_reg(ch, MBX_CH_REG_RATE_DROP)), 1);

    // the hardware finding of #917: a controller at about 1 kHz lost about one
    // command in 21 once the burst was spent
    restart();
    open(1u << ch);
    const InFlight h2 = one_in_flight(100, 0x6000, true);
    ck_.dec("B2 a controller sending a command a millisecond, one in flight, loses none of a hundred", h2.delivered,
            100);
    ck_.that("B2 in order, byte for byte", h2.in_order);
    ck_.dec("B2 none counts in RATE_DROP or RX_DROP", dropped(), 0);
    ck_.that("B2 the commands past what the bucket holds wait for a refill", h2.at_once < 100u && h2.longest >= 1u);

    restart();
    open(1u << ch);
    for (std::uint32_t k = 0; k < burst + 1u; ++k) {
        b_.send_frame(aecp_read(static_cast<std::uint16_t>(0x7000u + k)), 0);
    }
    b_.drain_rx(40000);
    ck_.dec("B3 the command past the burst is held", rx_pass(ch), burst);
    restart();
    open(1u << ch);
    b_.ms(refill);
    ck_.dec("B3 a reset forgets the held command: no record at the next refill", rx_pass(ch) + rx_head(ch), 0);
    for (std::uint32_t k = 0; k < burst; ++k) {
        b_.send_frame(aecp_read(static_cast<std::uint16_t>(0x7100u + k)), 0);
    }
    b_.drain_rx(40000);
    ck_.dec("B3 and the bucket is full again: a burst passes", rx_pass(ch), burst);
    ck_.dec("B3 none refused", dropped(), 0);

    // RX_TAIL (mailbox.yaml): a value ahead of RX_HEAD leaves no free word,
    // and one inside the held record is ahead of RX_HEAD
    restart();
    open(1u << ch);
    std::vector<std::uint8_t> held;
    for (std::uint32_t k = 0; k < burst + 1u; ++k) {
        held = aecp_read(static_cast<std::uint16_t>(0x7200u + k));
        b_.send_frame(held, 0);
    }
    b_.drain_rx(40000);
    for (std::uint32_t k = 0; k < burst; ++k) {
        release(ch, peek(ch));
    }
    wr(ch_reg(ch, MBX_CH_REG_RX_TAIL), (rx_tail_[ch] + 1u) & 0xFFFFu);
    b_.send_frame(aecp_read(0x7300), 0);
    b_.drain_rx();
    ck_.dec("B4 a tail ahead of RX_HEAD, inside the held record, leaves no free word: the next frame counts in RX_DROP",
            rd(ch_reg(ch, MBX_CH_REG_RX_DROP)), 1);
    ck_.dec("B4 and not in RATE_DROP", rd(ch_reg(ch, MBX_CH_REG_RATE_DROP)), 0);
    wr(ch_reg(ch, MBX_CH_REG_RX_TAIL), rx_tail_[ch]);
    b_.ms(refill);
    ck_.dec("B4 back in range, the held record is committed at the refill", rx_pass(ch), burst + 1u);
    ck_.that("B4 whole, byte for byte", same_bytes(peek(ch).bytes, held));
    release(ch, peek(ch));
    check_held_space_and_refusals();
}

// #917, what a held record leaves for the frames behind it: the free space
// past it, the frames the filter refuses behind it and a channel
// closed while it is held.
template <class Bench, class Check>
void Suite<Bench, Check>::check_held_space_and_refusals() {
    const std::uint32_t ch = MBX_CH_AECP;
    const std::uint32_t burst = MBX_CH_AECP_RATE_BURST;
    const std::uint32_t refill = MBX_CH_AECP_RATE_REFILL_MS;
    auto dropped = [&]() { return rd(ch_reg(ch, MBX_CH_REG_RATE_DROP)) + rd(ch_reg(ch, MBX_CH_REG_RX_DROP)); };
    auto err = [&]() { return field(rd(MBX_REG_IRQ_STATUS), MBX_IRQ_STATUS_ERR_LSB, 1); };
    // The free space is the write head's (KL_mbx_rx.sv, the one decision that
    // matters): a ring with room for one more record, which the held record
    // takes, has none for the frame behind it, which counts in RX_DROP, and no
    // unread record and not the held one is touched.
    restart();
    open(1u << ch);
    const std::uint32_t rec = 2u + static_cast<std::uint32_t>(aecp_read(0).size() + 3u) / 4u;
    const std::uint32_t fill = MBX_CH_AECP_RX_WORDS / rec - 1u;   // leaves room for one record, not two
    std::vector<std::vector<std::uint8_t>> unread;
    for (std::uint32_t k = 0; k < fill; ++k) {
        if (k >= burst) {
            b_.ms(refill);   // one token for each record past the burst
        }
        unread.push_back(aecp_read(static_cast<std::uint16_t>(0x7600u + k)));
        b_.send_frame(unread.back(), 0);
        b_.drain_rx();
    }
    const auto last = aecp_read(0x7700);
    b_.send_frame(last, 0);
    b_.send_frame(aecp_read(0x7701), 0);
    b_.drain_rx();
    ck_.dec("B7 the records fill the ring but one record's room", rx_pass(ch), fill);
    ck_.dec("B7 with the ring holding room for one record, the held one takes it: the next frame counts in RX_DROP",
            rd(ch_reg(ch, MBX_CH_REG_RX_DROP)), 1);
    ck_.dec("B7 and not in RATE_DROP", rd(ch_reg(ch, MBX_CH_REG_RATE_DROP)), 0);
    bool untouched = true;
    for (const auto& f : unread) {
        const Record r = peek(ch);
        untouched = untouched && same_bytes(r.bytes, f);
        release(ch, r);
    }
    ck_.that("B7 every unread record survives the held record and the frame behind it, byte for byte", untouched);
    b_.ms(refill);
    ck_.dec("B7 the held record is committed at the refill", rx_pass(ch), fill + 1u);
    ck_.that("B7 whole, byte for byte", same_bytes(peek(ch).bytes, last));

    // Only a frame that passes the filter and fits is refused behind a held
    // one: a frame the identity term refuses, a frame cut inside its identity
    // and one that ends before the subtype count nowhere, as anywhere else.
    restart();
    open(1u << ch);
    std::vector<std::uint8_t> kept;
    for (std::uint32_t k = 0; k < burst + 1u; ++k) {
        kept = aecp_read(static_cast<std::uint16_t>(0x7800u + k));
        b_.send_frame(kept, 0);
    }
    auto cut = aecp_read(0x7900);
    cut.resize(22);   // inside target_entity_id (bytes 18 to 25)
    auto stub = aecp_read(0x7901);
    stub.resize(14);  // ends before the subtype
    b_.send_frame(mbx_tb::aecp(0, kForeignEid, kForeignEid), 0);
    b_.send_frame(cut, 0);
    b_.send_frame(stub, 0);
    b_.drain_rx(40000);
    ck_.dec("B8 a frame the filter refuses behind a held one counts nowhere",
            rd(ch_reg(ch, MBX_CH_REG_RATE_DROP)) + rd(ch_reg(ch, MBX_CH_REG_RX_DROP)) + mismatches(), 0);
    ck_.dec("B8 and sets no IRQ_STATUS.ERR", err(), 0);
    for (std::uint32_t k = 0; k < burst; ++k) {
        release(ch, peek(ch));
    }
    b_.ms(refill);
    ck_.dec("B8 the held record is committed at the refill", rx_pass(ch), burst + 1u);
    ck_.that("B8 whole, byte for byte", same_bytes(peek(ch).bytes, kept));

    // A frame held when its channel closes passed the filter while it was open:
    // the refill still commits it (MAILBOX_SPLIT.md, The held frame), and the
    // closed channel takes nothing more.
    restart();
    open(1u << ch);
    for (std::uint32_t k = 0; k < burst + 1u; ++k) {
        kept = aecp_read(static_cast<std::uint16_t>(0x7A00u + k));
        b_.send_frame(kept, 0);
    }
    b_.drain_rx(40000);
    wr(MBX_REG_FILTER_EN, 0u);
    b_.send_frame(aecp_read(0x7B00), 0);
    b_.drain_rx();
    for (std::uint32_t k = 0; k < burst; ++k) {
        release(ch, peek(ch));
    }
    ck_.dec("B9 the frame held when its channel closes waits for the refill", rx_pass(ch), burst);
    b_.ms(refill);
    ck_.dec("B9 a frame held when its channel closes is still committed at the next refill", rx_pass(ch), burst + 1u);
    ck_.that("B9 whole, byte for byte", same_bytes(peek(ch).bytes, kept));
    release(ch, peek(ch));
    b_.ms(2u * refill);
    ck_.dec("B9 and the closed channel takes nothing more", rx_pass(ch), burst + 1u);
    ck_.dec("B9 nor counts what it does not take", dropped() + mismatches(), 0);
}

// #917, at the clock: a refill that lands between a stored frame's verdict
// and its header writes commits it at once, and one in the clock after a
// held frame's header writes commits it then, so a channel never holds a
// frame beside a token (B6 counts that over every clock).
template <class Bench, class Check>
void Suite<Bench, Check>::check_refill_at_the_header() {
    const std::uint32_t ch = MBX_CH_AECP;
    const std::uint32_t burst = MBX_CH_AECP_RATE_BURST;
    const std::uint32_t refill = MBX_CH_AECP_RATE_REFILL_MS;
    static const char* const kWhere[3] = {"in the clock of its first header word", "in the clock of its second",
                                          "the clock after its header words, the frame held"};
    for (unsigned k = 1; k <= 3u; ++k) {
        restart();
        open(1u << ch);
        for (std::uint32_t i = 0; i < burst; ++i) {
            b_.send_frame(aecp_read(static_cast<std::uint16_t>(0x7400u + i)), 0);
        }
        b_.drain_rx(40000);
        b_.ms(refill - 1u);   // the next pulse completes the refill period
        const auto f = aecp_read(static_cast<std::uint16_t>(0x7500u + k));
        const bool landed = b_.send_frame_tick_after_verdict(f, 0, k);
        const std::string where = std::string("B5 a refill ") + kWhere[k - 1u];
        ck_.that((where + " lands as placed").c_str(), landed);
        ck_.dec((where + " commits the frame then").c_str(), rx_pass(ch), burst + 1u);
        ck_.dec((where + ": nothing refused").c_str(), rd(ch_reg(ch, MBX_CH_REG_RATE_DROP)), 0);
        for (std::uint32_t i = 0; i < burst; ++i) {
            release(ch, peek(ch));
        }
        ck_.that((where + ": the record is the frame").c_str(), same_bytes(peek(ch).bytes, f));
        b_.ms(refill);
        ck_.dec((where + ": and it is committed once").c_str(), rx_pass(ch), burst + 1u);
    }
}

// The MAAP DEFEND (IEEE 1722-2016 B.2.1): PROBE and ANNOUNCE go to the MAAP
// multicast address, a DEFEND to the source MAC of the PROBE it answers, so
// to this interface's own MAC when this entity probed. Only a DEFEND passes
// there, a tuple failure like any other counts once, and the identity term
// (the requested range overlaps this entity's, B.3.5.6) still follows.
template <class Bench, class Check>
void Suite<Bench, Check>::check_maap_defend() {
    filter_up();
    const std::uint64_t base = 0x91E000000100ull;                  // filter_up()'s range, 8 addresses
    auto own = [&](std::uint8_t mt) { return mbx_tb::to(mbx_tb::maap(mt, base, 8), kOwnMac); };
    const auto defend = own(2);
    const Verdict v = offer(defend);
    ck_.dec("Q11 a DEFEND to this interface's own MAC reaches the MAAP ring", v.channel, MBX_CH_MAAP);
    ck_.that("Q11 its record is the DEFEND, byte for byte", same_bytes(v.record.bytes, defend));
    ck_.dec("Q11 and FILTER_MISMATCH does not count it", v.mismatched, 0);
    check_rejected("Q11 a PROBE to this interface's own MAC", own(1), 1);
    check_rejected("Q11 an ANNOUNCE to this interface's own MAC", own(3), 1);
    std::uint32_t reached = 0;
    std::uint32_t counted = 0;
    for (std::uint8_t mt = 0; mt < 16u; ++mt) {
        if (mt < 1u || mt > 3u) {                                  // Table B.1: reserved
            const Verdict o = offer(own(mt));
            reached += o.channel != MBX_N_CH ? 1u : 0u;
            counted += o.mismatched;
        }
    }
    ck_.dec("Q11 no reserved message_type to this interface's own MAC reaches a ring", reached, 0);
    ck_.dec("Q11 and each counts once in FILTER_MISMATCH", counted, 13);
    check_rejected("Q11 a DEFEND to a unicast MAC no interface owns", mbx_tb::to(mbx_tb::maap(2, base, 8), kForeignMac),
                   1);
    check_rejected("Q11 a DEFEND to this interface's own MAC for a range beside this entity's",
                   mbx_tb::to(mbx_tb::maap(2, base + 8u, 4), kOwnMac), 0);
    ck_.dec("Q11 a DEFEND to the MAAP multicast address still passes", offer(mbx_tb::maap(2, base, 8)).channel,
            MBX_CH_MAAP);
    // the message_type is byte 15's low nibble: a frame that ends at byte 14
    // has none, so no DEFEND, and one that ends at byte 15 carries no range
    auto cut = defend;
    cut.resize(MBX_MSG_TYPE_BYTE);
    check_rejected("Q11 a DEFEND to this interface's own MAC that ends at byte 14, before its message_type", cut, 1);
    cut = defend;
    cut.resize(MBX_MSG_TYPE_BYTE + 1u);
    check_rejected("Q11 a DEFEND to this interface's own MAC that ends at byte 15, before its range", cut, 0);
    ck_.dec("Q11 the DEFEND after them still reaches the MAAP ring", offer(defend).channel, MBX_CH_MAAP);
    ck_.dec("Q11 no frame was refused for size, space or rate",
            rd(ch_reg(MBX_CH_MAAP, MBX_CH_REG_RX_DROP)) + rd(ch_reg(MBX_CH_MAAP, MBX_CH_REG_RATE_DROP)), 0);
}

// The adp channel's bound talkers (#665, comment 6029368753; Milan v1.2
// 5.6.4.1): an ENTITY_AVAILABLE or ENTITY_DEPARTING passes when its
// entity_id is an enabled entry of the arrival interface's bound-talker
// table. Anything else the term refuses is dropped uncounted, as every
// identity refusal is: the tuple held.
template <class Bench, class Check>
void Suite<Bench, Check>::check_adp_bound_talkers() {
    filter_up();
    const std::uint64_t talker = 0x0A0B0C0D0E0F1011ull;
    const std::uint64_t other = 0x0A0B0C0D0E0F1012ull;
    check_rejected("Q12 with the bound-talker table empty, an ENTITY_AVAILABLE", mbx_tb::adpdu(0, talker), 0);
    set_bound(0, 0, talker, true);
    const auto available = mbx_tb::adpdu(0, talker);
    const Verdict a = offer(available);
    ck_.dec("Q12 an ENTITY_AVAILABLE of a bound talker reaches the adp ring", a.channel, kAdp);
    ck_.that("Q12 its record is the ADPDU, byte for byte", same_bytes(a.record.bytes, available));
    ck_.dec("Q12 and FILTER_MISMATCH does not count it", a.mismatched, 0);
    ck_.dec("Q12 an ENTITY_DEPARTING of a bound talker reaches the adp ring", offer(mbx_tb::adpdu(1, talker)).channel,
            kAdp);
    check_rejected("Q12 an ENTITY_AVAILABLE of a talker no entry holds", mbx_tb::adpdu(0, other), 0);
    check_rejected("Q12 an ENTITY_DEPARTING of a talker no entry holds", mbx_tb::adpdu(1, other), 0);
    check_rejected("Q12 an entity_id differing from the entry in [63:32] only",
                   mbx_tb::adpdu(0, talker ^ 0x0000000100000000ull), 0);
    check_rejected("Q12 an entity_id differing from the entry in [31:0] only", mbx_tb::adpdu(0, talker ^ 1u), 0);
    std::uint32_t reached = 0;
    for (std::uint8_t mt = 2; mt < 16u; ++mt) {
        reached += offer(mbx_tb::adpdu(mt, talker)).channel != MBX_N_CH ? 1u : 0u;
    }
    ck_.dec("Q12 no other message_type of a bound talker passes on its entity_id, ENTITY_DISCOVER included", reached,
            0);
    ck_.dec("Q12 ENTITY_DISCOVER for every entity and for this one still pass",
            (offer(mbx_tb::adpdu(2, 0)).channel == kAdp ? 1u : 0u) +
                (offer(mbx_tb::adpdu(2, kOwnEid)).channel == kAdp ? 1u : 0u),
            2);
    // the field must be whole: a frame that ends inside entity_id has none,
    // even when the bytes it carries, right-aligned, are an enabled entry
    set_bound(0, 1, talker >> 8, true);
    check_rejected("Q12 an ENTITY_AVAILABLE of a bound talker that ends inside its entity_id",
                   mbx_tb::adpdu(0, talker, MBX_CH_ADP_T2_OFFSET + MBX_TERM_FIELD_BYTES - 1u), 0);
    set_bound(0, 1, 0, false);
    ck_.dec("Q12 one that ends with its entity_id passes",
            offer(mbx_tb::adpdu(0, talker, MBX_CH_ADP_T2_OFFSET + MBX_TERM_FIELD_BYTES)).channel, kAdp);
    // an entry takes part only while BOUND_EN is set, and every entry does
    set_bound(0, 0, talker, false);
    check_rejected("Q12 an entry with BOUND_EN clear, its identity still written", available, 0);
    set_bound(0, bound_ - 1u, talker, true);
    ck_.dec("Q12 the last entry passes its talker", offer(available).channel, kAdp);
    set_bound(0, bound_ - 1u, other, true);
    check_rejected("Q12 rewritten, the entry's old talker", available, 0);
    ck_.dec("Q12 rewritten, the entry's new talker passes", offer(mbx_tb::adpdu(0, other)).channel, kAdp);
    std::uint32_t every = 0;
    for (std::uint32_t e = 0; e < bound_; ++e) {
        set_bound(0, e, talker + 0x100u * e, true);
    }
    for (std::uint32_t e = 0; e < bound_; ++e) {
        every += offer(mbx_tb::adpdu(e & 1u, talker + 0x100u * e)).channel == kAdp ? 1u : 0u;
    }
    ck_.dec("Q12 with every entry enabled, each entry's talker passes", every, bound_);
    ck_.dec("Q12 no frame was refused for size, space or rate",
            rd(ch_reg(kAdp, MBX_CH_REG_RX_DROP)) + rd(ch_reg(kAdp, MBX_CH_REG_RATE_DROP)), 0);
    check_bound_table_per_interface();
    check_bound_identity_bytes();
    check_bound_reset();
}

// The table read is the arrival interface's: a talker bound on interface i
// passes only on i, and an index with no interface behind it has no table.
template <class Bench, class Check>
void Suite<Bench, Check>::check_bound_table_per_interface() {
    const std::uint64_t talker = 0x0A0B0C0D0E0F2000ull;
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        for (std::uint32_t e = 0; e < bound_; ++e) {
            set_bound(i, e, 0, false);
        }
    }
    std::uint32_t right = 0;
    std::uint32_t wrong = 0;
    std::uint32_t indexed = 0;
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        set_bound(i, i, talker + i, true);
    }
    for (std::uint32_t r = 0; r < kIfIndices; ++r) {
        for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
            const Verdict v = offer(mbx_tb::adpdu(0, talker + i), r);
            if (r == i) {
                right += v.channel == kAdp ? 1u : 0u;
                indexed += field(v.record.w0, MBX_RXREC_W0_IF_LSB, MBX_RXREC_W0_IF_WIDTH) == r ? 1u : 0u;
            } else {
                wrong += (v.channel != MBX_N_CH ? 1u : 0u) + v.mismatched;
            }
        }
    }
    ck_.dec("Q13 a talker bound on interface i passes on interface i", right, MBX_N_IF);
    ck_.dec("Q13 with the record's IF the arrival interface", indexed, MBX_N_IF);
    ck_.dec("Q13 on another interface, or an index with no interface, it reaches no ring and counts nothing", wrong, 0);
}

//! Every entry of every interface's table cleared, as the firmware unbinds.
template <class Bench, class Check>
void Suite<Bench, Check>::clear_bound() {
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        for (std::uint32_t e = 0; e < bound_; ++e) {
            set_bound(i, e, 0, false);
        }
    }
}

// The match is the frame's own, byte by byte (lane F3 round 3: the table is
// compared as the identity arrives): each identity byte is compared at its own
// position, nothing of one frame's comparison carries into the next, and a
// word rewritten while BOUND_EN stays set takes effect as well.
template <class Bench, class Check>
void Suite<Bench, Check>::check_bound_identity_bytes() {
    const std::uint64_t talker = 0x0A0B0C0D0E0F1011ull;   // eight distinct bytes
    clear_bound();
    set_bound(0, 0, talker, true);
    check_rejected("Q14 another talker's ENTITY_AVAILABLE", mbx_tb::adpdu(0, talker ^ 0x0101010101010101ull), 0);
    ck_.dec("Q14 the bound talker's right after it passes", offer(mbx_tb::adpdu(0, talker)).channel, kAdp);
    check_rejected("Q14 right after that, one differing from it in the first identity byte only",
                   mbx_tb::adpdu(0, talker ^ 0xFF00000000000000ull), 0);
    ck_.dec("Q14 and the bound talker's after that passes", offer(mbx_tb::adpdu(0, talker)).channel, kAdp);
    std::uint32_t refused = 0;
    for (std::uint32_t b = 0; b < MBX_TERM_FIELD_BYTES; ++b) {
        const std::uint64_t one = talker ^ (0xA5ull << (8u * (MBX_TERM_FIELD_BYTES - 1u - b)));
        refused += offer(mbx_tb::adpdu(0, one)).channel == MBX_N_CH ? 1u : 0u;
    }
    ck_.dec("Q15 an entity_id differing from the entry in one identity byte is refused, for each of the eight",
            refused, MBX_TERM_FIELD_BYTES);
    const std::uint64_t low = (talker & 0xFFFFFFFF00000000ull) | 0x21222324u;
    wr(bnd_reg(0, 0, MBX_BND_REG_BOUND_EID_LO), static_cast<std::uint32_t>(low));
    check_rejected("Q16 BOUND_EID_LO rewritten while BOUND_EN stays set: the old talker", mbx_tb::adpdu(0, talker), 0);
    ck_.dec("Q16 the new talker passes", offer(mbx_tb::adpdu(0, low)).channel, kAdp);
    const std::uint64_t high = 0x3132333400000000ull | (low & 0xFFFFFFFFu);
    wr(bnd_reg(0, 0, MBX_BND_REG_BOUND_EID_HI), static_cast<std::uint32_t>(high >> 32));
    check_rejected("Q16 then BOUND_EID_HI rewritten: the talker before", mbx_tb::adpdu(0, low), 0);
    ck_.dec("Q16 the newest talker passes", offer(mbx_tb::adpdu(0, high)).channel, kAdp);
}

// A reset clears the table, wherever the fabric keeps it: every entry reads
// 0 again, an entry enabled with no identity written since holds talker 0,
// and one with one word written holds that word and 0.
template <class Bench, class Check>
void Suite<Bench, Check>::check_bound_reset() {
    const std::uint64_t talker = 0x0A0B0C0D0E0F1011ull;
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        for (std::uint32_t e = 0; e < bound_; ++e) {
            set_bound(i, e, talker + e, true);
        }
    }
    restart();
    filter_up();
    bool zero = true;
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        for (std::uint32_t e = 0; e < bound_; ++e) {
            zero = zero && rd(bnd_reg(i, e, MBX_BND_REG_BOUND_EID_LO)) == 0u &&
                   rd(bnd_reg(i, e, MBX_BND_REG_BOUND_EID_HI)) == 0u && rd(bnd_reg(i, e, MBX_BND_REG_BOUND_EN)) == 0u;
        }
    }
    ck_.that("Q17 after a reset every entry of every interface's table reads 0 again", zero);
    wr(bnd_reg(0, 0, MBX_BND_REG_BOUND_EN), 1u);
    check_rejected("Q17 an entry enabled after the reset with no identity written: its old talker",
                   mbx_tb::adpdu(0, talker), 0);
    ck_.dec("Q17 it holds talker 0, whose ENTITY_AVAILABLE passes", offer(mbx_tb::adpdu(0, 0)).channel, kAdp);
    wr(bnd_reg(0, 0, MBX_BND_REG_BOUND_EN), 0u);
    // in the table's second entry, or in its only one: no identity was written there either
    const std::uint32_t second = std::min<std::uint32_t>(1u, bound_ - 1u);
    const std::uint64_t old = talker + second;
    wr(bnd_reg(0, second, MBX_BND_REG_BOUND_EID_HI), static_cast<std::uint32_t>(old >> 32));
    wr(bnd_reg(0, second, MBX_BND_REG_BOUND_EN), 1u);
    ck_.hex("Q17 with BOUND_EID_HI alone written since, BOUND_EID_LO reads 0",
            rd(bnd_reg(0, second, MBX_BND_REG_BOUND_EID_LO)), 0u);
    ck_.dec("Q17 and the entry holds that word and 0, whose ENTITY_AVAILABLE passes",
            offer(mbx_tb::adpdu(0, old & 0xFFFFFFFF00000000ull)).channel, kAdp);
    check_rejected("Q17 its old talker", mbx_tb::adpdu(0, old), 0);
}

// The fabric copies an entry into its compare bytes when BOUND_EN is set, or
// a word written while it is (lane F3 round 3); an entry takes part only
// while it is set and no copy is owed, from the frame's first identity byte
// to its verdict. A frame stalled inside its identity shows that, and the
// copier must give way to the host's reads and start over on a rewrite.
template <class Bench, class Check>
void Suite<Bench, Check>::check_bound_timing() {
    const unsigned settle = copy_clocks();
    const std::uint64_t talker = 0x0A0B0C0D0E0F1011ull;
    const std::uint64_t other = 0x1112131415161718ull;
    const std::uint32_t en = bnd_reg(0, 0, MBX_BND_REG_BOUND_EN);
    const auto available = mbx_tb::adpdu(0, talker);
    const std::size_t cut = MBX_CH_ADP_T2_OFFSET + 2u;   // two identity bytes taken, then the stream stalls
    filter_up();
    set_bound(0, 0, talker, true);
    b_.idle(settle);
    ck_.dec("Q18 a bound talker's ENTITY_AVAILABLE stalled inside its identity passes",
            offer_stalled(available, cut, [&] { b_.idle(settle); }).channel, kAdp);
    ck_.dec("Q18 one stalled while BOUND_EN is cleared and set again, the identity unchanged, reaches no ring",
            offer_stalled(available, cut, [&] {
                wr(en, 0u);
                wr(en, 1u);
                b_.idle(settle);
            }).channel,
            MBX_N_CH);
    ck_.dec("Q18 the next one passes", offer(available).channel, kAdp);
    ck_.dec("Q19 one stalled while BOUND_EN is set again alone, its copy made meanwhile, reaches no ring",
            offer_stalled(available, cut, [&] {
                wr(en, 1u);
                b_.idle(settle);
            }).channel,
            MBX_N_CH);
    ck_.dec("Q19 the next one passes", offer(available).channel, kAdp);
    // the host's reads of the table come first; the copy waits for them. A table of one entry has no other to read
    const std::uint32_t second = std::min<std::uint32_t>(1u, bound_ - 1u);
    const std::uint64_t held = second != 0u ? other : talker;
    set_bound(0, second, held, true);
    b_.idle(settle);
    set_bound(0, 0, talker, true);
    bool read = true;
    for (unsigned k = 0; k < 2u * MBX_TERM_FIELD_BYTES; ++k) {
        read = read && rd(bnd_reg(0, second, MBX_BND_REG_BOUND_EID_LO)) == static_cast<std::uint32_t>(held) &&
               rd(bnd_reg(0, second, MBX_BND_REG_BOUND_EID_HI)) == static_cast<std::uint32_t>(held >> 32);
    }
    ck_.that("Q20 another entry's words read back while an entry is copied", read);
    b_.idle(settle);
    ck_.dec("Q20 the entry copied meanwhile passes its talker", offer(available).channel, kAdp);
    ck_.dec("Q20 and the entry read meanwhile its own", offer(mbx_tb::adpdu(0, held)).channel, kAdp);
    // a word rewritten at each clock of a running copy: the copy starts over
    const std::uint64_t low = (talker & 0xFFFFFFFF00000000ull) | 0x21222324u;
    std::uint32_t newer = 0;
    std::uint32_t older = 0;
    for (unsigned d = 0; d < 32u; ++d) {
        set_bound(0, 0, talker, true);
        b_.idle(settle);
        wr(en, 1u);
        b_.idle(d);
        wr(bnd_reg(0, 0, MBX_BND_REG_BOUND_EID_LO), static_cast<std::uint32_t>(low));
        b_.idle(settle);
        newer += offer(mbx_tb::adpdu(0, low)).channel == kAdp ? 1u : 0u;
        older += offer(available).channel == MBX_N_CH ? 1u : 0u;
    }
    ck_.dec("Q21 BOUND_EID_LO rewritten at each of 32 clocks after BOUND_EN is set again: the new talker passes",
            newer, 32);
    ck_.dec("Q21 and the old one never does", older, 32);
    // a frame waits in front of its identity while its talker is enabled, wherever the copier stands: the copy is
    // made in time only when the copier goes round the entries that the image has, and no further
    const std::uint32_t round = MBX_N_IF * bound_;
    std::uint32_t in_time = 0;
    for (std::uint32_t d = 0; d < 2u * round; ++d) {
        set_bound(0, 0, talker, false);
        in_time += offer_stalled(available, MBX_CH_ADP_T2_OFFSET, [&] {
                       b_.idle(d);
                       wr(en, 1u);
                       b_.idle(settle);
                   }).channel == kAdp ? 1u : 0u;
    }
    ck_.dec("Q24 a talker enabled while its frame waits is compared after one round of the image's own table", in_time,
            2u * round);
}

// The verdict reads the table of the interface the frame arrived on while the
// next frame is already presented, and the owed copy gates the entries of
// that interface, every interface's (lane F3 round 4, R530-2-F1).
template <class Bench, class Check>
void Suite<Bench, Check>::check_bound_verdict_interface() {
    const unsigned settle = copy_clocks();
    const std::uint64_t talker = 0x0A0B0C0D0E0F1011ull;
    const std::uint64_t other = 0x1112131415161718ull;
    const auto available = mbx_tb::adpdu(0, talker);
    // the next frame, another talker's on another index, right behind a bound
    // talker's: the verdict, after the last identity byte, reads the table of
    // the interface the first frame arrived on
    clear_bound();
    std::uint32_t alone = 0;
    std::uint32_t own_if = 0;
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        set_bound(i, 0, talker, true);
        b_.idle(settle);
        const std::uint32_t before = rx_pass(kAdp);
        b_.send_frame(available, i);
        b_.send_frame(mbx_tb::adpdu(0, other), (i + 1u) % kIfIndices);
        b_.drain_rx();
        const std::uint32_t got = (rx_pass(kAdp) - before) & 0xFFFFu;
        alone += got == 1u ? 1u : 0u;
        for (std::uint32_t k = 0; k < got; ++k) {
            const Record r = peek(kAdp);
            own_if += k == 0u && field(r.w0, MBX_RXREC_W0_IF_LSB, MBX_RXREC_W0_IF_WIDTH) == i ? 1u : 0u;
            release(kAdp, r);
        }
        b_.ms(kRefillMs);
        set_bound(i, 0, 0, false);
    }
    ck_.dec("Q22 a bound talker's ENTITY_AVAILABLE with the next frame, on another index, right behind it passes alone",
            alone, MBX_N_IF);
    ck_.dec("Q22 its record's IF the arrival interface", own_if, MBX_N_IF);
#if MBX_N_IF >= 2
    // the owed copy gates the entry of the frame's own interface: Q19 on
    // every interface past the first
    const std::size_t cut = MBX_CH_ADP_T2_OFFSET + 2u;
    std::uint32_t stalled = 0;
    std::uint32_t next = 0;
    for (std::uint32_t i = 1; i < MBX_N_IF; ++i) {
        clear_bound();
        set_bound(i, 0, talker, true);
        b_.idle(settle);
        const std::uint32_t en_i = bnd_reg(i, 0, MBX_BND_REG_BOUND_EN);
        stalled += offer_stalled(available, cut, [&] {
                       wr(en_i, 1u);
                       b_.idle(settle);
                   }, i).channel == MBX_N_CH ? 1u : 0u;
        next += offer(available, i).channel == kAdp ? 1u : 0u;
    }
    ck_.dec("Q23 on each interface past the first, one stalled while BOUND_EN is set again alone reaches no ring",
            stalled, MBX_N_IF - 1u);
    ck_.dec("Q23 the next one on that interface passes", next, MBX_N_IF - 1u);
#endif
}

// ---- lane F-INT: the publication block (#665, comment 6088423771) ------------
// The firmware owner writes the class-D state the datapath reads in the split
// placement; the fabric holds it and drives it out on KL_mbx's pub_o.
// Every register reads back as written within its fields, each lands in its
// own interface, source and sink only, every field reaches its own output, a
// sink's stream id reaches the datapath only while SID_VALID is set, nothing
// outside the registers takes a write, a partial strobe is refused, and a
// reset clears the whole block. The source entries (contract 2.4, #799) carry
// each source's current stream_id, which the talkers stamp.
template <class Bench, class Check>
void Suite<Bench, Check>::check_publication() {
    bool zero = true;
    for (std::uint32_t w : pub_words()) {
        zero = zero && w == 0u;
    }
    ck_.that("P0 every publication register of every interface reads 0 after reset", zero);
    bool idle = true;
    for (const PubView& v : pub_views()) {
        idle = idle && same_pub(v, pub_zero());
    }
    ck_.that("P0 and the datapath sees no gate open, no slope, the Domain 0, no declaration, no source stream_id, "
             "no sink bound or started and no stream_id",
             idle);
    check_pub_masks();
    check_pub_outputs();
    check_pub_sid_valid();
    check_pub_out_of_window();
    check_pub_reset();
}

template <class Bench, class Check>
std::vector<std::uint32_t> Suite<Bench, Check>::pub_words() {
    std::vector<std::uint32_t> out;
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        for (std::uint32_t r : {MBX_PUB_REG_DA_GATE, MBX_PUB_REG_LICENCE, MBX_PUB_REG_IDLE_SLOPE, MBX_PUB_REG_SR_DOMAIN,
                                MBX_PUB_REG_TALKER_DECL}) {
            out.push_back(rd(pub_reg(i, r)));
        }
        for (std::uint32_t s = 0; s < sources_; ++s) {
            for (std::uint32_t r : {MBX_PUB_SRC_REG_SRC_SID_LO, MBX_PUB_SRC_REG_SRC_SID_HI}) {
                out.push_back(rd(pub_src_reg(i, s, r)));
            }
        }
        for (std::uint32_t k = 0; k < sinks_; ++k) {
            for (std::uint32_t r : {MBX_PUB_SINK_REG_SID_LO, MBX_PUB_SINK_REG_SID_HI, MBX_PUB_SINK_REG_BINDING}) {
                out.push_back(rd(pub_sink_reg(i, k, r)));
            }
        }
    }
    return out;
}

template <class Bench, class Check>
std::vector<PubView> Suite<Bench, Check>::pub_views() {
    std::vector<PubView> out;
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        out.push_back(b_.pub(i));
    }
    return out;
}

template <class Bench, class Check>
void Suite<Bench, Check>::fill_pub(std::uint32_t seed) {
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        const std::uint32_t t = seed + 0x10u * i;
        wr(pub_reg(i, MBX_PUB_REG_DA_GATE), 0x0101u * (t + 1u));
        wr(pub_reg(i, MBX_PUB_REG_LICENCE), 0x0202u * (t + 3u));
        wr(pub_reg(i, MBX_PUB_REG_IDLE_SLOPE), 0x01000193u * (t + 5u));
        wr(pub_reg(i, MBX_PUB_REG_SR_DOMAIN), pub_domain(t));
        wr(pub_reg(i, MBX_PUB_REG_TALKER_DECL), 0x0303u * (t + 7u));
        for (std::uint32_t s = 0; s < sources_; ++s) {
            wr(pub_src_reg(i, s, MBX_PUB_SRC_REG_SRC_SID_LO), pub_src_lo(t, s));
            wr(pub_src_reg(i, s, MBX_PUB_SRC_REG_SRC_SID_HI), pub_src_hi(t, s));
        }
        for (std::uint32_t k = 0; k < sinks_; ++k) {
            wr(pub_sink_reg(i, k, MBX_PUB_SINK_REG_SID_LO), 0xC0DE0000u + 0x100u * t + k);
            wr(pub_sink_reg(i, k, MBX_PUB_SINK_REG_SID_HI), 0x5EED0000u + 0x100u * t + k);
            wr(pub_sink_reg(i, k, MBX_PUB_SINK_REG_BINDING), t + k);
        }
    }
}

// P1: every register keeps its own fields and every bit of them, at its own
// interface and sink.
template <class Bench, class Check>
void Suite<Bench, Check>::check_pub_masks() {
    const std::uint32_t domain = ones(MBX_SR_DOMAIN_VID_LSB, MBX_SR_DOMAIN_VID_WIDTH) |
                                 ones(MBX_SR_DOMAIN_PRIORITY_LSB, MBX_SR_DOMAIN_PRIORITY_WIDTH) |
                                 ones(MBX_SR_DOMAIN_ADOPTED_LSB, MBX_SR_DOMAIN_ADOPTED_WIDTH);
    const std::uint32_t binding = ones(MBX_BINDING_BOUND_LSB, MBX_BINDING_BOUND_WIDTH) |
                                  ones(MBX_BINDING_SID_VALID_LSB, MBX_BINDING_SID_VALID_WIDTH) |
                                  ones(MBX_BINDING_STARTED_LSB, MBX_BINDING_STARTED_WIDTH);
    bool masked = true;
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        for (std::uint32_t r : {MBX_PUB_REG_DA_GATE, MBX_PUB_REG_LICENCE, MBX_PUB_REG_IDLE_SLOPE, MBX_PUB_REG_SR_DOMAIN,
                                MBX_PUB_REG_TALKER_DECL}) {
            wr(pub_reg(i, r), 0xFFFFFFFFu);
        }
        masked = masked && rd(pub_reg(i, MBX_PUB_REG_DA_GATE)) == ones(MBX_DA_GATE_OPEN_LSB, MBX_DA_GATE_OPEN_WIDTH) &&
                 rd(pub_reg(i, MBX_PUB_REG_LICENCE)) == ones(MBX_LICENCE_ACTIVE_LSB, MBX_LICENCE_ACTIVE_WIDTH) &&
                 rd(pub_reg(i, MBX_PUB_REG_IDLE_SLOPE)) == 0xFFFFFFFFu &&
                 rd(pub_reg(i, MBX_PUB_REG_SR_DOMAIN)) == domain &&
                 rd(pub_reg(i, MBX_PUB_REG_TALKER_DECL)) ==
                     ones(MBX_TALKER_DECL_DECLARED_LSB, MBX_TALKER_DECL_DECLARED_WIDTH);
        for (std::uint32_t k = 0; k < sinks_; ++k) {
            wr(pub_sink_reg(i, k, MBX_PUB_SINK_REG_BINDING), 0xFFFFFFFFu);
            masked = masked && rd(pub_sink_reg(i, k, MBX_PUB_SINK_REG_BINDING)) == binding;
        }
    }
    ck_.that("P1 DA_GATE keeps OPEN, LICENCE ACTIVE, IDLE_SLOPE every bit, SR_DOMAIN VID, PRIORITY and ADOPTED, "
             "TALKER_DECL DECLARED, BINDING BOUND, SID_VALID and STARTED only, per interface and sink",
             masked);
    fill_pub(0x21u);
    bool own = true;
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        const std::uint32_t t = 0x21u + 0x10u * i;
        own = own && rd(pub_reg(i, MBX_PUB_REG_DA_GATE)) == ((0x0101u * (t + 1u)) & 0xFFFFu) &&
              rd(pub_reg(i, MBX_PUB_REG_LICENCE)) == ((0x0202u * (t + 3u)) & 0xFFFFu) &&
              rd(pub_reg(i, MBX_PUB_REG_IDLE_SLOPE)) == 0x01000193u * (t + 5u) &&
              rd(pub_reg(i, MBX_PUB_REG_SR_DOMAIN)) == pub_domain(t) &&
              rd(pub_reg(i, MBX_PUB_REG_TALKER_DECL)) == ((0x0303u * (t + 7u)) & 0xFFFFu);
        for (std::uint32_t k = 0; k < sinks_; ++k) {
            own = own && rd(pub_sink_reg(i, k, MBX_PUB_SINK_REG_SID_LO)) == 0xC0DE0000u + 0x100u * t + k &&
                  rd(pub_sink_reg(i, k, MBX_PUB_SINK_REG_SID_HI)) == 0x5EED0000u + 0x100u * t + k &&
                  rd(pub_sink_reg(i, k, MBX_PUB_SINK_REG_BINDING)) == ((t + k) & binding);
        }
    }
    ck_.that("P1 each interface's registers and each sink's entry read back what was written to them, and only that",
             own);
    bool src = true;
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        const std::uint32_t t = 0x21u + 0x10u * i;
        for (std::uint32_t s = 0; s < sources_; ++s) {
            src = src && rd(pub_src_reg(i, s, MBX_PUB_SRC_REG_SRC_SID_LO)) == pub_src_lo(t, s) &&
                  rd(pub_src_reg(i, s, MBX_PUB_SRC_REG_SRC_SID_HI)) == pub_src_hi(t, s);
        }
    }
    ck_.that("P1 each source's entry reads back the stream_id written to it, at its own interface, and only that",
             src);
}

// P2: each field reaches its own output, of its own interface and sink.
template <class Bench, class Check>
void Suite<Bench, Check>::check_pub_outputs() {
    bool fields = true;
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        const std::uint32_t t = 0x21u + 0x10u * i;
        const std::uint32_t dom = pub_domain(t);
        const PubView v = b_.pub(i);
        std::uint32_t bound = 0;
        std::uint32_t started = 0;
        bool sid = true;
        for (std::uint32_t k = 0; k < sinks_; ++k) {
            const std::uint32_t b = t + k;
            bound |= ((b >> MBX_BINDING_BOUND_LSB) & 1u) << k;
            started |= ((b >> MBX_BINDING_STARTED_LSB) & 1u) << k;
            const std::uint64_t want = ((b >> MBX_BINDING_SID_VALID_LSB) & 1u) != 0u
                                           ? (std::uint64_t{0x5EED0000u + 0x100u * t + k} << 32) | (0xC0DE0000u + 0x100u * t + k)
                                           : 0u;
            sid = sid && v.sid.at(k) == want;
        }
        fields = fields && v.da_gate == ((0x0101u * (t + 1u)) & 0xFFFFu) &&
                 v.licence == ((0x0202u * (t + 3u)) & 0xFFFFu) && v.idle_slope_bps == 0x01000193u * (t + 5u) &&
                 v.vid == field(dom, MBX_SR_DOMAIN_VID_LSB, MBX_SR_DOMAIN_VID_WIDTH) &&
                 v.priority == field(dom, MBX_SR_DOMAIN_PRIORITY_LSB, MBX_SR_DOMAIN_PRIORITY_WIDTH) &&
                 v.adopted == field(dom, MBX_SR_DOMAIN_ADOPTED_LSB, MBX_SR_DOMAIN_ADOPTED_WIDTH) &&
                 v.talker_decl == ((0x0303u * (t + 7u)) & 0xFFFFu) && v.bound == bound && v.started == started && sid;
    }
    ck_.that("P2 every field reaches the datapath on its own output, for its own interface and sink", fields);
    bool src = true;
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        const std::uint32_t t = 0x21u + 0x10u * i;
        const PubView v = b_.pub(i);
        for (std::uint32_t s = 0; s < sources_; ++s) {
            src = src && v.src_sid.at(s) == ((std::uint64_t{pub_src_hi(t, s)} << 32) | pub_src_lo(t, s));
        }
    }
    ck_.that("P2 each source's SRC_SID_HI:SRC_SID_LO reaches the datapath on pub_src_sid_o, for its own interface "
             "and source",
             src);
    // one bit at a time: a gate, a licence, a declaration, a bound or a
    // started level moves its own bit only
    bool single = true;
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        for (std::uint32_t r : {MBX_PUB_REG_DA_GATE, MBX_PUB_REG_LICENCE, MBX_PUB_REG_TALKER_DECL}) {
            wr(pub_reg(i, r), 0u);
        }
        for (std::uint32_t k = 0; k < sinks_; ++k) {
            wr(pub_sink_reg(i, k, MBX_PUB_SINK_REG_BINDING), 0u);
        }
    }
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        for (std::uint32_t s = 0; s < MBX_N_PUB_SOURCES; ++s) {
            const std::uint32_t d = (s + MBX_N_PUB_SOURCES / 2u) % MBX_N_PUB_SOURCES;
            wr(pub_reg(i, MBX_PUB_REG_DA_GATE), 1u << s);
            wr(pub_reg(i, MBX_PUB_REG_LICENCE), 1u << (MBX_N_PUB_SOURCES - 1u - s));
            wr(pub_reg(i, MBX_PUB_REG_TALKER_DECL), 1u << d);
            const std::vector<PubView> v = pub_views();
            for (std::uint32_t j = 0; j < MBX_N_IF; ++j) {
                single = single && v[j].da_gate == (j == i ? 1u << s : 0u) &&
                         v[j].licence == (j == i ? 1u << (MBX_N_PUB_SOURCES - 1u - s) : 0u) &&
                         v[j].talker_decl == (j == i ? 1u << d : 0u);
            }
        }
        wr(pub_reg(i, MBX_PUB_REG_DA_GATE), 0u);
        wr(pub_reg(i, MBX_PUB_REG_LICENCE), 0u);
        wr(pub_reg(i, MBX_PUB_REG_TALKER_DECL), 0u);
        for (std::uint32_t k = 0; k < sinks_; ++k) {
            wr(pub_sink_reg(i, k, MBX_PUB_SINK_REG_BINDING), 1u << MBX_BINDING_BOUND_LSB);
            std::vector<PubView> v = pub_views();
            for (std::uint32_t j = 0; j < MBX_N_IF; ++j) {
                single = single && v[j].bound == (j == i ? 1u << k : 0u) && v[j].started == 0u;
            }
            wr(pub_sink_reg(i, k, MBX_PUB_SINK_REG_BINDING), 1u << MBX_BINDING_STARTED_LSB);
            v = pub_views();
            for (std::uint32_t j = 0; j < MBX_N_IF; ++j) {
                single = single && v[j].started == (j == i ? 1u << k : 0u) && v[j].bound == 0u;
            }
            wr(pub_sink_reg(i, k, MBX_PUB_SINK_REG_BINDING), 0u);
        }
    }
    ck_.that("P2 source s's DA_GATE, LICENCE and TALKER_DECL bits and sink k's BOUND and STARTED move their own "
             "output bit only",
             single);
}

// P3: the stream_id reaches the datapath only while SID_VALID is set, and
// rewritten in the firmware's order it is never seen half written.
template <class Bench, class Check>
void Suite<Bench, Check>::check_pub_sid_valid() {
    const std::uint32_t i = MBX_N_IF - 1u;
    const std::uint32_t k = sinks_ - 1u;
    const std::uint32_t bound = 1u << MBX_BINDING_BOUND_LSB;
    const std::uint32_t valid = 1u << MBX_BINDING_SID_VALID_LSB;
    for (std::uint32_t j = 0; j < sinks_; ++j) {
        wr(pub_sink_reg(i, j, MBX_PUB_SINK_REG_BINDING), 0u);
    }
    wr(pub_sink_reg(i, k, MBX_PUB_SINK_REG_BINDING), bound);
    wr(pub_sink_reg(i, k, MBX_PUB_SINK_REG_SID_LO), 0x89ABCDEFu);
    wr(pub_sink_reg(i, k, MBX_PUB_SINK_REG_SID_HI), 0x01234567u);
    PubView v = b_.pub(i);
    ck_.hex("P3 with SID_VALID clear the datapath reads the stream_id as 0, SID_LO and SID_HI written", v.sid.at(k), 0);
    ck_.hex("P3 and BOUND alone is on its output", v.bound, 1u << k);
    wr(pub_sink_reg(i, k, MBX_PUB_SINK_REG_BINDING), bound | valid);
    v = b_.pub(i);
    ck_.hex("P3 with SID_VALID set the datapath reads SID_HI:SID_LO", v.sid.at(k), 0x0123456789ABCDEFull);
    bool others = true;
    for (std::uint32_t j = 0; j + 1u < sinks_; ++j) {
        others = others && v.sid.at(j) == 0u;
    }
    ck_.that("P3 and no other sink's stream_id moves", others);
    wr(pub_sink_reg(i, k, MBX_PUB_SINK_REG_BINDING), valid);
    v = b_.pub(i);
    ck_.that("P3 BOUND and SID_VALID are independent: BOUND clear, the stream_id stays",
             v.bound == 0u && v.sid.at(k) == 0x0123456789ABCDEFull);
    // the firmware's order: SID_VALID cleared, both words, SID_VALID set
    bool never_half = true;
    wr(pub_sink_reg(i, k, MBX_PUB_SINK_REG_BINDING), bound);
    never_half = never_half && b_.pub(i).sid.at(k) == 0u;
    wr(pub_sink_reg(i, k, MBX_PUB_SINK_REG_SID_LO), 0x76543210u);
    never_half = never_half && b_.pub(i).sid.at(k) == 0u;
    wr(pub_sink_reg(i, k, MBX_PUB_SINK_REG_SID_HI), 0xFEDCBA98u);
    never_half = never_half && b_.pub(i).sid.at(k) == 0u;
    wr(pub_sink_reg(i, k, MBX_PUB_SINK_REG_BINDING), bound | valid);
    ck_.that("P3 rewritten in the firmware's order, the datapath sees 0, then the whole new stream_id",
             never_half && b_.pub(i).sid.at(k) == 0xFEDCBA9876543210ull);
    // the firmware's started move: one write of BINDING that keeps SID_VALID
    const std::uint32_t started = 1u << MBX_BINDING_STARTED_LSB;
    bool kept = true;
    wr(pub_sink_reg(i, k, MBX_PUB_SINK_REG_BINDING), bound | valid | started);
    kept = kept && b_.pub(i).started == 1u << k && b_.pub(i).sid.at(k) == 0xFEDCBA9876543210ull;
    wr(pub_sink_reg(i, k, MBX_PUB_SINK_REG_BINDING), bound | valid);
    kept = kept && b_.pub(i).started == 0u && b_.pub(i).bound == 1u << k &&
           b_.pub(i).sid.at(k) == 0xFEDCBA9876543210ull;
    ck_.that("P3 STARTED moves on its own output; the stream_id and BOUND stay through a write that keeps SID_VALID",
             kept);
    wr(pub_sink_reg(i, k, MBX_PUB_SINK_REG_BINDING), 0u);
    ck_.that("P3 SID_VALID cleared takes the stream_id off the datapath; SID_LO and SID_HI still read as written",
             b_.pub(i).sid.at(k) == 0u && rd(pub_sink_reg(i, k, MBX_PUB_SINK_REG_SID_LO)) == 0x76543210u &&
                 rd(pub_sink_reg(i, k, MBX_PUB_SINK_REG_SID_HI)) == 0xFEDCBA98u);
}

// P4: outside its registers the block takes no write and reads 0, also right
// after ID, which is never 0: the holes of an interface block, the fourth word
// of a sink entry and the blocks of interface indices this build does not
// have. A partial strobe is refused.
// The source entries fill the space below the sink entries, so they hold no
// hole; their words are registers. An entry that only this image has not is
// check_missing_entries' own.
template <class Bench, class Check>
void Suite<Bench, Check>::check_pub_out_of_window() {
    fill_pub(0x47u);
    const std::vector<std::uint32_t> words = pub_words();
    const std::vector<PubView> views = pub_views();
    const std::uint32_t err_before = rd(MBX_REG_BUS_ERR);
    bool holes_zero = true;
    bool id_first = true;   // the answer before each hole's was not 0
    for (std::uint32_t i = 0; i < kPubBlocks; ++i) {
        for (std::uint32_t off = 0; off < MBX_PUB_STRIDE; off += 4u) {
            const bool sink = off >= MBX_PUB_SINK_BASE;
            const bool src = !sink && off >= MBX_PUB_SRC_BASE;
            const std::uint32_t in = sink ? (off - MBX_PUB_SINK_BASE) % MBX_PUB_SINK_STRIDE
                                     : src ? (off - MBX_PUB_SRC_BASE) % MBX_PUB_SRC_STRIDE
                                           : off;
            const bool named = i < MBX_N_IF &&
                               (sink ? (in == MBX_PUB_SINK_REG_SID_LO || in == MBX_PUB_SINK_REG_SID_HI ||
                                        in == MBX_PUB_SINK_REG_BINDING)
                                : src ? ((off - MBX_PUB_SRC_BASE) / MBX_PUB_SRC_STRIDE < MBX_N_PUB_SOURCES &&
                                         (in == MBX_PUB_SRC_REG_SRC_SID_LO || in == MBX_PUB_SRC_REG_SRC_SID_HI))
                                      : (in == MBX_PUB_REG_DA_GATE || in == MBX_PUB_REG_LICENCE ||
                                         in == MBX_PUB_REG_IDLE_SLOPE || in == MBX_PUB_REG_SR_DOMAIN ||
                                         in == MBX_PUB_REG_TALKER_DECL));
            if (!named) {
                wr(pub_reg(i, off), 0xFFFFFFFFu);
                id_first = id_first && rd(MBX_REG_ID) != 0u;
                holes_zero = holes_zero && rd(pub_reg(i, off)) == 0u;
            }
        }
    }
    ck_.that("P4 every hole of every interface block, and every word of an interface the build does not have, "
             "reads 0 after a write",
             id_first && holes_zero);
    bool kept = pub_words() == words;
    const std::vector<PubView> after = pub_views();
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        kept = kept && same_pub(after[i], views[i]);
    }
    ck_.that("P4 and none of those writes moved a register or an output of an interface the build has", kept);
    ck_.dec("P4 a write outside the registers is not a refusal", rd(MBX_REG_BUS_ERR), err_before);
    b_.write(pub_reg(0, MBX_PUB_REG_IDLE_SLOPE), 0u, 0x3);
    b_.write(pub_sink_reg(0, 0, MBX_PUB_SINK_REG_BINDING), 0u, 0xE);
    ck_.that("P4 a write with a partial strobe leaves the register and the output",
             pub_words() == words && same_pub(b_.pub(0), views[0]));
    ck_.dec("P4 and counts in BUS_ERR", rd(MBX_REG_BUS_ERR), err_before + 2u);
}

// P5: a reset clears the whole block and every output.
template <class Bench, class Check>
void Suite<Bench, Check>::check_pub_reset() {
    fill_pub(0x5Au);
    b_.reset();
    bool zero = true;
    for (std::uint32_t w : pub_words()) {
        zero = zero && w == 0u;
    }
    for (const PubView& v : pub_views()) {
        zero = zero && same_pub(v, pub_zero());
    }
    ck_.that("P5 a reset clears every publication register and every output of every interface", zero);
}

//! W0 (#870): only the ring write port's enable carries the write decision.
//! With the adp ring filled to its last whole record, a frame the free space
//! cannot hold is drained word by word all the same: each word the ring does
//! not take reaches the port at its slot (head + 2 + its index), unwritten. A
//! port whose address and word the decision zeroes shows none of them.
template <class Bench, class Check>
void Suite<Bench, Check>::check_ring_port_unwritten() {
    open(1u << kAdp);
    static const std::uint32_t words[MBX_N_CH] = MBX_CH_RX_WORDS_TBL;
    const std::uint32_t per = 2u + 21u;
    const std::uint32_t fit = words[kAdp] / per;
    for (std::uint32_t i = 0; i < fit; ++i) {
        b_.send_frame(mbx_tb::adpdu(2, 0), 0);
        b_.drain_rx();
        b_.ms(MBX_CH_ADP_RATE_REFILL_MS);
    }
    const std::uint32_t head = rx_head(kAdp);
    const std::uint32_t free_words = words[kAdp] - ((head - rx_tail_[kAdp]) & 0xFFFFu);
    auto extra = mbx_tb::adpdu(2, 0);
    for (std::size_t k = 26; k < extra.size(); ++k) {
        extra[k] = static_cast<std::uint8_t>(0xA0u + k);   // every word its own
    }
    b_.port_trace.clear();
    b_.port_trace_on = true;
    b_.send_frame(extra, 0);
    b_.drain_rx();
    b_.port_trace_on = false;
    ck_.dec("W0 the frame the free space cannot hold counts in RX_DROP", rd(ch_reg(kAdp, MBX_CH_REG_RX_DROP)), 1);
    // the words past the free space, each (slot, word), in drain order
    std::vector<std::pair<std::uint32_t, std::uint32_t>> want;
    for (std::uint32_t k = 0; 4u * k < extra.size(); ++k) {
        if (k + 2u < free_words) {
            continue;   // written: it fits the free space
        }
        std::uint32_t w = 0;
        for (std::uint32_t j = 0; j < 4u && 4u * k + j < extra.size(); ++j) {
            w |= static_cast<std::uint32_t>(extra[4u * k + j]) << (8u * j);
        }
        want.push_back({(head + 2u + k) & (words[kAdp] - 1u), w});
    }
    std::size_t seen = 0;
    for (const auto& at : b_.port_trace) {
        seen += (seen < want.size() && at == want[seen]) ? 1u : 0u;
    }
    ck_.that("W0 the frame has words past the free space", want.size() > 4u);
    ck_.dec("W0 every word the ring does not take reaches the write port at its slot, unwritten", seen,
            want.size());
}

//! V0, V1 (#870): the receive verdict is taken once the last byte's word has
//! drained and acts a mailbox clock later, from registers. Twelve frames are
//! queued back to back, every verdict among them (committed, RX_DROP for
//! max_frame_bytes, FILTER_MISMATCH, refused by its identity term, RATE_DROP),
//! so each frame's first byte is offered in both cycles of the verdict before
//! it. V0: none is lost and none counted twice. V1: the receiver takes the
//! next frame's first byte 6 clocks after a committed frame's last byte (the
//! verdict taken, acting, two header words, then RECV) and 4 after any other
//! frame's, one clock more than an unregistered verdict.
template <class Bench, class Check>
void Suite<Bench, Check>::check_verdict_back_to_back() {
    open(1u << kAdp);
    std::vector<std::pair<std::vector<std::uint8_t>, bool>> frames;   // the frame; it is committed
    std::uint32_t passing = 0;
    auto pass = [&](std::uint64_t eid) {
        auto f = mbx_tb::adpdu(2, eid);
        f[60] = static_cast<std::uint8_t>(++passing);
        frames.push_back({f, true});
    };
    pass(kOwnEid);
    frames.push_back({mbx_tb::adpdu(2, 0, MBX_CH_ADP_MAX_FRAME_BYTES + 2u), false});
    pass(0);
    frames.push_back({mbx_tb::to(mbx_tb::adpdu(2, 0), mbx_tb::kIdentifyMac), false});
    frames.push_back({mbx_tb::adpdu(2, kForeignEid), false});
    while (passing < MBX_CH_ADP_RATE_BURST) {
        pass(kOwnEid);
    }
    pass(kOwnEid);                                           // past the bucket: held (#917), stored like the rest
    frames.push_back({mbx_tb::adpdu(2, kOwnEid), false});   // behind the held one: refused
    const auto verdicts = b_.verdicts;
    const auto offered = b_.verdict_offered;
    b_.clear_rx_gaps();
    for (const auto& f : frames) {
        b_.send_frame(f.first, 0);
    }
    b_.drain_rx(40000);
    ck_.dec("V0 frames back to back across each verdict: a verdict for every one", b_.verdicts - verdicts,
            frames.size());
    ck_.dec("V0 the next frame's first byte offered in both cycles of every verdict before it",
            b_.verdict_offered - offered, 2u * (frames.size() - 1u));
    ck_.dec("V0 every frame that passes is committed once, the held one at the refill", rx_pass(kAdp), passing - 1u);
    ck_.dec("V0 the oversized one counts once in RX_DROP", rd(ch_reg(kAdp, MBX_CH_REG_RX_DROP)), 1);
    ck_.dec("V0 the one behind the held one counts once in RATE_DROP", rd(ch_reg(kAdp, MBX_CH_REG_RATE_DROP)), 1);
    ck_.dec("V0 the one no tuple takes counts once in FILTER_MISMATCH", mismatches(), 1);
    b_.ms(MBX_CH_ADP_RATE_REFILL_MS);
    ck_.dec("V0 the refill commits the held one", rx_pass(kAdp), passing);
    bool intact = true;
    for (const auto& f : frames) {
        if (f.second) {
            const Record r = peek(kAdp);
            intact = intact && same_bytes(r.bytes, f.first);
            release(kAdp, r);
        }
    }
    ck_.that("V0 the ring holds each committed frame once, byte for byte, in order, and nothing else",
             intact && rx_head(kAdp) == rx_tail_[kAdp]);
    std::uint64_t after_pass = 6;
    std::uint64_t after_other = 4;
    for (std::size_t k = 0; k + 1u < frames.size() && k < b_.rx_gaps.size(); ++k) {
        std::uint64_t& slot = frames[k].second ? after_pass : after_other;
        slot = (slot == (frames[k].second ? 6u : 4u)) ? b_.rx_gaps[k] : slot;
    }
    ck_.dec("V1 a gap for every frame but the last", b_.rx_gaps.size(), frames.size() - 1u);
    ck_.dec("V1 the next frame's first byte is taken 6 clocks after a committed frame's last byte", after_pass, 6);
    ck_.dec("V1 and 4 clocks after any other frame's", after_other, 4);
}

//! S0 (#870): the register read multiplexer is the AND-OR of one-hot selects,
//! which the address map's disjointness allows. Every word of the host window
//! is read: none sets two selects, registers set one and holes none. The
//! count over every read of every check is graded at the end of
//! run_read_timing.
template <class Bench, class Check>
void Suite<Bench, Check>::check_read_mux_onehot() {
    const auto reads = b_.reg_reads;
    const auto hits = b_.reg_reads_hit;
    const auto multi = b_.reg_reads_multi;
    for (std::uint32_t off = 0; off < MBX_WINDOW_BYTES; off += 4u) {
        static_cast<void>(rd(off));
    }
    ck_.dec("S0 no word of the host window sets two selects of the read multiplexer", b_.reg_reads_multi - multi, 0);
    ck_.that("S0 the window's registers set one select and its holes none",
             b_.reg_reads_hit - hits > 0u && b_.reg_reads - reads > b_.reg_reads_hit - hits);
}

}  // namespace mbx_tb

#include "suite_face.hpp"
#include "suite_entries.hpp"
#include "suite_access.hpp"
#include "suite_evt.hpp"
#include "suite_room.hpp"

#endif  // MBX_SUITE_HPP
