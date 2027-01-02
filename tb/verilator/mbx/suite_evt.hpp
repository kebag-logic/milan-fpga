// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// suite_evt.hpp - what happens between the choice of an event and its record, and around the check of a transmit
// record (#1417), clock by clock.
//
//   J0  one cause, one record: its clocks, its ring words, and EVT_HEAD after the last one
//   J1  a link that changes back right after its choice
//   J2  a pulse in the choice clock, in the posting clock and in the one after
//   J3  another source, interface or slot that comes up in the posting clock
//   J4  a timer cancelled or armed again in each clock around the choice and the post
//   J5  the tick switched off there
//   J6  the holdoff epoch that ends there, and the same or another descriptor that changes there
//   J7  EVT_TAIL written there, out of the ring's range and in it
//   J8  a reset there
//   J9  which deadlines passed
//   J10 the order of the records, if several sources wait or come up together
//   J11 SEQ, EVT_HEAD and the room in the ring over their wraps
//   X4  a transmit record: the clock of its first byte, on every channel, and a second commit while it is checked
//   X5  a transmit record that is not wholly committed, and a ring that is full to its last word
//
// The clocks are counted from the cause at the mailbox's own pins. A pulse in clock c is a count in clock c + 1. The
// source is chosen there, posts in c + 2, and its four words are written in c + 3 to c + 6. A link level has no flag:
// it is chosen in the clock it changes in, one clock earlier. After the last word one clock chooses again, so records
// back to back are six clocks apart. A bus write has the clock in which the mailbox takes it.
// suite.hpp includes this file; sim_main runs it, the host model does not.
#pragma once

namespace mbx_tb {

//! One event record as the ring's write port shows it.
struct EventRecord {
    unsigned clock;                        //!< the clock of its first word
    std::array<std::uint32_t, 4> words;
    bool operator==(const EventRecord& o) const { return clock == o.clock && words == o.words; }
};
using EventRecords = std::vector<EventRecord>;

inline std::uint32_t ev_word0(std::uint32_t type, std::uint32_t iface, std::uint32_t seq) {
    return (type << MBX_EVREC_W0_TYPE_LSB) | (iface << MBX_EVREC_W0_IF_LSB) | (seq << MBX_EVREC_W0_SEQ_LSB);
}
inline std::uint32_t timer_command(std::uint32_t op, std::uint32_t slot, std::uint32_t tag) {
    return (op << MBX_TMR_CMD_OP_LSB) | (slot << MBX_TMR_CMD_SLOT_LSB) | (tag << MBX_TMR_CMD_TAG_LSB);
}
inline std::uint32_t timer_word1(std::uint32_t slot, std::uint32_t tag) {
    return (tag << MBX_EV_TIMER_W1_TAG_LSB) | (slot << MBX_EV_TIMER_W1_SLOT_LSB);
}

//! The first clock of the trace in which `holds` is true; the trace's length if there is none.
template <class Trace, class Holds>
unsigned first_clock(const Trace& trace, Holds holds) {
    return static_cast<unsigned>(std::find_if(trace.begin(), trace.end(), holds) - trace.begin());
}

//! The records of a trace, in order. `whole` is false if a record is not four words in four clocks at the ring's next
//! four indices, or if EVT_HEAD moves at another time than after the fourth.
template <class Trace>
EventRecords records_of(const Trace& trace, bool& whole) {
    EventRecords found;
    whole = true;
    for (std::size_t c = 0; c < trace.size(); ++c) {
        const bool head_moves = c > 0 && trace[c].evt_head != trace[c - 1].evt_head;
        const bool after_a_record = !found.empty() && c == found.back().clock + 4u;
        whole = whole && head_moves == after_a_record;
        if (!trace[c].evt_wr) {
            continue;
        }
        if (found.empty() || c >= found.back().clock + 4u) {
            found.push_back({static_cast<unsigned>(c), {}});
        }
        const unsigned k = static_cast<unsigned>(c) - found.back().clock;
        found.back().words[k] = trace[c].evt_data;
        whole = whole && trace[c].evt_addr == ((trace[c].evt_head + k) & (MBX_EVT_WORDS - 1u));
        whole = whole && (k == 0 || trace[c - 1].evt_wr);
    }
    return found;
}

//! Runs `clocks` clocks and returns the trace. `inputs(c)` sets what the mailbox sees in clock c beside the bus. With a
//! `write_at`, a bus write of `value` to `off` starts in that clock.
template <class Bench, class Check>
template <class Inputs>
auto Suite<Bench, Check>::traced(unsigned clocks, Inputs inputs, int write_at, std::uint32_t off, std::uint32_t value) {
    b_.trace.clear();
    b_.trace_on = true;
    inputs(0u);
    b_.on_clock = [&] { inputs(static_cast<unsigned>(b_.trace.size())); };
    if (write_at >= 0) {
        b_.idle(static_cast<unsigned>(write_at));
        wr(off, value);
    }
    while (b_.trace.size() < clocks) {
        b_.idle(1);
    }
    b_.on_clock = nullptr;
    b_.trace_on = false;
    return b_.trace;
}

//! The records of `trace` are `want`: each word of each, in its clock, and no other.
template <class Bench, class Check>
template <class Trace>
void Suite<Bench, Check>::expect_records(const std::string& what, const Trace& trace, const EventRecords& want) {
    bool whole = false;
    const EventRecords got = records_of(trace, whole);
    ck_.that(what.c_str(), whole && got == want);
    if (whole && got == want) {
        return;
    }
    for (const auto& [name, list] : {std::pair{"written", &got}, std::pair{"expected", &want}}) {
        for (const EventRecord& r : *list) {
            std::printf("    %s in clock %u: %08X %08X %08X %08X\n", name, r.clock, r.words[0], r.words[1], r.words[2],
                        r.words[3]);
        }
    }
}

//! An AVB_INFO change on interface `iface` in clock `at`.
template <class Bench, class Check>
auto Suite<Bench, Check>::avb_change_at(unsigned at, unsigned iface) {
    return [this, at, iface](unsigned c) {
        if (c == at) {
            b_.raise_face_event(1, iface);
        }
    };
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_event_clocks() {
    const std::uint32_t i = MBX_N_IF - 1u;
    const std::uint32_t avb = MBX_EV_TYPE_AVB_INFO_CHANGED;
    const std::uint32_t link = MBX_EV_TYPE_LINK;
    expect_records("J0 an AVB_INFO change in clock 40 is written in clocks 43 to 46, and nothing else",
                   traced(100, avb_change_at(40, i)), {{43, {ev_word0(avb, i, 0), 1, 0, 0}}});
    restart_link_down();
    expect_records("J0 a link rise in clock 40 is written in clocks 42 to 45, and nothing else",
                   traced(100, [&](unsigned c) { b_.set_link(c >= 40 ? 1u << i : 0u); }),
                   {{42, {ev_word0(link, i, 0), 1, 0, 0}}});

    restart_link_down();
    expect_records("J1 a link that is up for clock 40 only posts both changes, each with the level it had, six clocks "
                   "apart",
                   traced(100, [&](unsigned c) { b_.set_link(c == 40 ? 1u << i : 0u); }),
                   {{42, {ev_word0(link, i, 0), 1, 0, 0}}, {48, {ev_word0(link, i, 1), 0, 0, 0}}});
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_second_pulses() {
    const std::uint32_t i = MBX_N_IF - 1u;
    const std::uint32_t types[3] = {MBX_EV_TYPE_AVB_INFO_CHANGED, MBX_EV_TYPE_AS_PATH_CHANGED,
                                    MBX_EV_TYPE_AMAP_LIVE_WRITE};
    for (unsigned kind = 1; kind <= 3; ++kind) {
        const std::uint32_t w0 = ev_word0(types[kind - 1u], i, 0);
        const std::uint32_t next_w0 = ev_word0(types[kind - 1u], i, 1);
        const std::string source = " (source " + std::to_string(kind) + ")";
        const auto two = [&](unsigned second) {
            restart_link_down();
            return traced(100, [&](unsigned c) {
                if (c == 40 || c == second) {
                    b_.raise_face_event(kind, i);
                }
            });
        };
        expect_records("J2 a second pulse in the choice clock counts in the record" + source, two(41),
                       {{43, {w0, 2, 0, 0}}});
        expect_records("J2 a second pulse in the posting clock counts in the next record" + source, two(42),
                       {{43, {w0, 1, 0, 0}}, {49, {next_w0, 1, 0, 0}}});
        expect_records("J2 a second pulse in the clock after the post counts in the next record" + source, two(43),
                       {{43, {w0, 1, 0, 0}}, {49, {next_w0, 1, 0, 0}}});
    }

    const std::uint32_t gm = MBX_EV_TYPE_GM;
    const auto two_gms = [&](unsigned second) {
        restart_link_down();
        return traced(100, [&](unsigned c) {
            if (c == 40 || c == second) {
                b_.set_gm(i, c == 40 ? 0x1111111122222222ull : 0x3333333344444444ull, c == 40 ? 3 : 9);
                b_.raise_gm_change(i);
            }
        });
    };
    expect_records("J2 a second grandmaster in the choice clock is the one in the record, and the only one",
                   two_gms(41), {{43, {ev_word0(gm, i, 0), 0x44444444u, 0x33333333u, 9}}});
    expect_records("J2 a second grandmaster in the clock after the post has a record of its own", two_gms(43),
                   {{43, {ev_word0(gm, i, 0), 0x22222222u, 0x11111111u, 3}},
                    {49, {ev_word0(gm, i, 1), 0x44444444u, 0x33333333u, 9}}});
    expect_records("J2 a second grandmaster in the posting clock is in both records", two_gms(42),
                   {{43, {ev_word0(gm, i, 0), 0x44444444u, 0x33333333u, 9}},
                    {49, {ev_word0(gm, i, 1), 0x44444444u, 0x33333333u, 9}}});
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_another_source_at_the_post() {
    const std::uint32_t i = MBX_N_IF - 1u;
    const std::uint32_t avb = MBX_EV_TYPE_AVB_INFO_CHANGED;
    const std::uint32_t link = MBX_EV_TYPE_LINK;
    const auto avb_and_link = [&](unsigned link_at) {
        restart_link_down();
        return traced(100, [&](unsigned c) {
            avb_change_at(40, i)(c);
            b_.set_link(c >= link_at ? 1u << i : 0u);
        });
    };
    expect_records("J3 a link rise in the choice clock of an AVB_INFO change goes first", avb_and_link(41),
                   {{43, {ev_word0(link, i, 0), 1, 0, 0}}, {49, {ev_word0(avb, i, 1), 1, 0, 0}}});
    expect_records("J3 a link rise in the posting clock of an AVB_INFO change goes second", avb_and_link(42),
                   {{43, {ev_word0(avb, i, 0), 1, 0, 0}}, {49, {ev_word0(link, i, 1), 1, 0, 0}}});
#if MBX_N_IF > 1
    restart_link_down();
    expect_records("J3 a change on interface 0 that is seen in the posting clock of interface 1 goes second",
                   traced(100,
                          [&](unsigned c) {
                              avb_change_at(40, 1)(c);
                              avb_change_at(41, 0)(c);
                          }),
                   {{43, {ev_word0(avb, 1, 0), 1, 0, 0}}, {49, {ev_word0(avb, 0, 1), 1, 0, 0}}});
#endif

    // The module looks at one slot a clock, so slot 0 expires in the clock after slot 15, which is the posting clock of
    // slot 15, but for the one phase of that walk in which the deadline comes at slot 0.
    const std::uint32_t last = MBX_N_TIMERS - 1u;
    unsigned last_first = 0;
    unsigned zero_first = 0;
    for (unsigned phase = 0; phase < MBX_N_TIMERS; ++phase) {
        restart_link_down();
        wr(MBX_REG_TMR_DEADLINE, 1);
        wr(MBX_REG_TMR_CMD, timer_command(MBX_TMR_OP_ARM, 0, 0xA0));
        wr(MBX_REG_TMR_CMD, timer_command(MBX_TMR_OP_ARM, last, 0xAF));
        bool whole = false;
        const EventRecords got = records_of(traced(100, tick_at(40 + phase)), whole);
        const auto is = [&](std::size_t n, std::uint32_t slot, std::uint32_t tag) {
            return whole && got.size() == 2 && got[n].words[0] == ev_word0(MBX_EV_TYPE_TIMER, 0, n) &&
                   got[n].words[1] == timer_word1(slot, tag) && got[n].words[2] == 1 && got[n].words[3] == 1;
        };
        last_first += is(0, last, 0xAF) && is(1, 0, 0xA0) && got[1].clock == got[0].clock + 6u;
        zero_first += is(0, 0, 0xA0) && is(1, last, 0xAF);
    }
    ck_.dec("J3 a slot that expires in the posting clock of another goes second, each with its own tag", last_first,
            MBX_N_TIMERS - 1u);
    ck_.dec("J3 and the deadline that comes at slot 0 posts slot 0 first", zero_first, 1);
}

//! restart() with every link down, which a reset alone does not do: the level is an input.
template <class Bench, class Check>
void Suite<Bench, Check>::restart_link_down() {
    b_.set_link(0);
    restart();
}

//! A millisecond's pulse in clock `at`.
template <class Bench, class Check>
auto Suite<Bench, Check>::tick_at(unsigned at) {
    return [this, at](unsigned c) {
        if (c == at) {
            b_.raise_ms_tick();
        }
    };
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_timer_commands() {
    constexpr std::uint32_t kSlot = 2;
    constexpr std::uint32_t kOldTag = 0x0A01;
    constexpr std::uint32_t kNewTag = 0x0B02;
    const std::uint32_t w0 = ev_word0(MBX_EV_TYPE_TIMER, 0, 0);
    const std::uint32_t next_w0 = ev_word0(MBX_EV_TYPE_TIMER, 0, 1);
    // the first arm's deadline is 1 and comes with the pulse in clock 40; a second arm's is 3
    const auto run = [&](int write_at, std::uint32_t op) {
        restart_link_down();
        wr(MBX_REG_TMR_DEADLINE, 1);
        wr(MBX_REG_TMR_CMD, timer_command(MBX_TMR_OP_ARM, kSlot, kOldTag));
        wr(MBX_REG_TMR_DEADLINE, 3);
        return traced(160, [&](unsigned c) {
            if (c == 40 || c == 90 || c == 91) {
                b_.raise_ms_tick();
            }
        }, write_at, MBX_REG_TMR_CMD, timer_command(op, kSlot, kNewTag));
    };
    bool whole = false;
    const EventRecords alone = records_of(run(-1, 0), whole);
    const bool one = whole && alone.size() == 1 && alone[0].words == std::array<std::uint32_t, 4>{
                                                                         w0, timer_word1(kSlot, kOldTag), 1, 1};
    // NOW_MS is 1 from clock 41 on, and the walk over the slots is at this one within MBX_N_TIMERS clocks
    ck_.that("J4 with no command the expiry posts within one walk over the slots",
             one && alone[0].clock >= 44u && alone[0].clock < 44u + MBX_N_TIMERS);
    if (!one) {
        return;
    }
    const unsigned written = alone[0].clock;
    const unsigned posting = written - 1u;
    for (const std::uint32_t op : {MBX_TMR_OP_CANCEL, MBX_TMR_OP_ARM}) {
        const bool rearm = op == MBX_TMR_OP_ARM;
        std::set<int> met;   // the command's clock, from the posting clock
        bool right = true;
        for (unsigned write_at = written - 20u; write_at <= written + 2u; ++write_at) {
            const auto trace = run(static_cast<int>(write_at), op);
            const unsigned taken = first_clock(trace, [](const auto& t) { return t.tmr_cmd; });
            met.insert(static_cast<int>(taken) - static_cast<int>(posting));
            const EventRecords got = records_of(trace, whole);
            const bool old_posts = taken >= posting;
            const std::size_t olds = old_posts ? 1u : 0u;
            bool good = whole && got.size() == olds + (rearm ? 1u : 0u);
            good = good && (!old_posts || got[0] == alone[0]);
            good = good && (!rearm || (got[olds].clock > 91u && got[olds].words == std::array<std::uint32_t, 4>{
                                           old_posts ? next_w0 : w0, timer_word1(kSlot, kNewTag), 3, 3}));
            right = right && good;
        }
        const std::string name = rearm ? "J4 a second arm" : "J4 a cancel";
        ck_.that((name + " up to the choice clock takes the record back, one from the posting clock on leaves it "
                         "whole, with its old tag").c_str(), right);
        ck_.that((name + " was made in every clock from two before the post to two after").c_str(),
                 std::all_of(std::begin(kAroundThePost), std::end(kAroundThePost),
                             [&](int d) { return met.count(d) != 0; }));
    }
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_tick_switched_off() {
    // the pulse in clock 40 completes the tick: count in 41, post in 42, words from 43 on
    constexpr unsigned kPosting = 42;
    std::set<int> met;
    bool right = true;
    for (unsigned write_at = 20; write_at <= 46; ++write_at) {
        restart_link_down();
        wr(MBX_REG_TICK_CTL, 1u << MBX_TICK_CTL_EN_LSB);
        const auto trace = traced(100, [&](unsigned c) {
            if (c <= 40 && c + MBX_TICK_MS > 40) {
                b_.raise_ms_tick();
            }
        }, static_cast<int>(write_at), MBX_REG_TICK_CTL, 0);
        const unsigned off = first_clock(trace, [](const auto& t) { return !t.tick_en; });
        met.insert(static_cast<int>(off) - static_cast<int>(kPosting));
        bool whole = false;
        const EventRecords got = records_of(trace, whole);
        const EventRecords tick = {{43, {ev_word0(MBX_EV_TYPE_TICK, 0, 0), 1, 0, MBX_TICK_MS}}};
        right = right && whole && got == (off >= kPosting ? tick : EventRecords{});
    }
    ck_.that("J5 the tick switched off up to the choice clock posts nothing, from the posting clock on its record "
             "stands", right);
    ck_.that("J5 it was switched off in every clock from two before the post to two after",
             std::all_of(std::begin(kAroundThePost), std::end(kAroundThePost),
                         [&](int d) { return met.count(d) != 0; }));
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_epoch_end() {
    const std::uint32_t i = MBX_N_IF - 1u;
    const std::uint32_t type = MBX_EV_TYPE_COUNTERS_CHANGED;
    const std::uint32_t which = (MBX_CTRCHG_STREAM_INPUT_TYPE << MBX_EV_COUNTERS_CHANGED_W1_TYPE_LSB) |
                                (3u << MBX_EV_COUNTERS_CHANGED_W1_INDEX_LSB);
    // All but one millisecond of an epoch first. The descriptor changes in clocks 1050 and 1070, the epoch ends in
    // clock `end`, the next one in clock 1199 + MBX_CTRCHG_HOLDOFF_MS.
    for (unsigned end = 1049; end <= 1055; ++end) {
        restart_link_down();
        const auto trace = traced(1250 + MBX_CTRCHG_HOLDOFF_MS, [&](unsigned c) {
            if (c < MBX_CTRCHG_HOLDOFF_MS - 1u || c == end || (c >= 1200 && c < 1200 + MBX_CTRCHG_HOLDOFF_MS)) {
                b_.raise_ms_tick();
            }
            if (c == 1050 || c == 1070) {
                b_.raise_face_event(0, i, MBX_CTRCHG_STREAM_INPUT_TYPE, 3);
            }
        });
        const std::uint32_t before = MBX_CTRCHG_HOLDOFF_MS - 1u;
        const EventRecord first = {1053, {ev_word0(type, i, 0), which, 0, end < 1052 ? before + 1u : before}};
        // ended by the posting clock, the epoch of the record is the new one: the second change waits for the one after
        const EventRecord second = end <= 1052
            ? EventRecord{1202 + MBX_CTRCHG_HOLDOFF_MS, {ev_word0(type, i, 1), which, 0, 2u * MBX_CTRCHG_HOLDOFF_MS}}
            : EventRecord{1073, {ev_word0(type, i, 1), which, 0, before + 1u}};
        expect_records("J6 an epoch that ends " + std::to_string(static_cast<int>(end) - 1052) +
                           " clocks from the post: one record of the descriptor in each epoch",
                       trace, {first, second});
    }
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_counter_changes_at_the_post() {
    // descriptor 3 changes in clock 40 and posts in clock 42; the epoch ends in clock 99 + MBX_CTRCHG_HOLDOFF_MS
    const std::uint32_t i = MBX_N_IF - 1u;
    constexpr unsigned kPosting = 42;
    const auto record = [&](unsigned clock, std::uint32_t seq, std::uint32_t index, std::uint32_t now) {
        return EventRecord{clock, {ev_word0(MBX_EV_TYPE_COUNTERS_CHANGED, i, seq),
                                   (MBX_CTRCHG_STREAM_INPUT_TYPE << MBX_EV_COUNTERS_CHANGED_W1_TYPE_LSB) |
                                       (index << MBX_EV_COUNTERS_CHANGED_W1_INDEX_LSB), 0, now}};
    };
    const auto then = [&](unsigned at, std::uint32_t index) {
        restart_link_down();
        return traced(200 + MBX_CTRCHG_HOLDOFF_MS, [&](unsigned c) {
            if (c >= 100 && c < 100 + MBX_CTRCHG_HOLDOFF_MS) {
                b_.raise_ms_tick();
            }
            if (c == 40 || c == at) {
                b_.raise_face_event(0, i, MBX_CTRCHG_STREAM_INPUT_TYPE, c == 40 ? 3u : index);
            }
        });
    };
    const EventRecord next_epoch = record(102 + MBX_CTRCHG_HOLDOFF_MS, 1, 3, MBX_CTRCHG_HOLDOFF_MS);
    expect_records("J6 the same descriptor again in the clock before its post: in this record, and none follows",
                   then(kPosting - 1u, 3), {record(43, 0, 3, 0)});
    expect_records("J6 the same descriptor again in its posting clock: one more record, in the next epoch",
                   then(kPosting, 3), {record(43, 0, 3, 0), next_epoch});
    expect_records("J6 the same descriptor again in the clock after its post: one more record, in the next epoch",
                   then(kPosting + 1u, 3), {record(43, 0, 3, 0), next_epoch});
    for (unsigned at = kPosting - 1u; at <= kPosting + 1u; ++at) {
        expect_records("J6 another descriptor " + std::to_string(static_cast<int>(at) - static_cast<int>(kPosting)) +
                           " clocks from the post: one record each, six clocks apart, and none in the next epoch",
                       then(at, 2), {record(43, 0, 3, 0), record(49, 1, 2, 0)});
    }
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_event_room() {
    const std::uint32_t i = MBX_N_IF - 1u;
    const auto tail_is = [](std::uint32_t tail) { return [tail](const auto& t) { return t.evt_tail == tail; }; };
    // a link rise in clock 40 posts in clock 41, and EVT_TAIL jumps ahead of EVT_HEAD around it
    std::set<int> met;
    bool right = true;
    bool corrected = true;
    for (unsigned write_at = 20; write_at <= 45; ++write_at) {
        restart_link_down();
        const auto trace = traced(100, [&](unsigned c) { b_.set_link(c >= 40 ? 1u << i : 0u); },
                                  static_cast<int>(write_at), MBX_REG_EVT_TAIL, 8);
        const unsigned bad = first_clock(trace, tail_is(8));
        met.insert(static_cast<int>(bad) - 41);
        bool whole = false;
        const EventRecord rise = {42, {ev_word0(MBX_EV_TYPE_LINK, i, 0), 1, 0, 0}};
        right = right && records_of(trace, whole) == (bad <= 41 ? EventRecords{} : EventRecords{rise}) && whole;
        const auto after = traced(100, [](unsigned) {}, 10, MBX_REG_EVT_TAIL, 0);
        const EventRecord late = {first_clock(after, tail_is(0)) + 2u, rise.words};
        corrected = corrected && records_of(after, whole) == (bad <= 41 ? EventRecords{late} : EventRecords{}) && whole;
    }
    ck_.that("J7 an EVT_TAIL out of range up to the posting clock: no word is written; later: the record is whole",
             right);
    ck_.that("J7 back in range, the record that waited is written two clocks later, and only that one", corrected);
    ck_.that("J7 it went out of range in every clock from two before the post to two after",
             std::all_of(std::begin(kAroundThePost), std::end(kAroundThePost),
                         [&](int d) { return met.count(d) != 0; }));

    // a full ring of sixteen records, and three sources that wait
    restart_link_down();
    fill_event_ring_with_expiries();
    for (unsigned kind = 1; kind <= 3; ++kind) {
        b_.face_event(kind, i);
    }
    const auto release = [&](std::uint32_t tail) { return traced(60, [](unsigned) {}, 10, MBX_REG_EVT_TAIL, tail); };
    expect_records("J7 three free words: nothing is written", release(3), {});
    auto trace = release(4);
    unsigned freed = first_clock(trace, tail_is(4));
    expect_records("J7 four free words: one record two clocks later, the audio map's, and no second", trace,
                   {{freed + 2u, {ev_word0(MBX_EV_TYPE_AMAP_LIVE_WRITE, i, 16), 1, 0, 0}}});
    trace = release(12);
    freed = first_clock(trace, tail_is(12));
    expect_records("J7 eight free words: two records back to back, in their order", trace,
                   {{freed + 2u, {ev_word0(MBX_EV_TYPE_AVB_INFO_CHANGED, i, 17), 1, 0, 0}},
                    {freed + 8u, {ev_word0(MBX_EV_TYPE_AS_PATH_CHANGED, i, 18), 1, 0, 0}}});

    // a tick that waits for room, and a second one that completes around its post. A bus write takes the same clocks
    // each time, so a first one tells when the room comes.
    restart_link_down();
    const unsigned release_clock = first_clock(traced(80, [](unsigned) {}, 20, MBX_REG_EVT_TAIL, 4), tail_is(4));
    for (int d = -2; d <= 2; ++d) {
        restart_link_down();
        fill_event_ring_with_expiries();
        wr(MBX_REG_TICK_CTL, 1u << MBX_TICK_CTL_EN_LSB);
        b_.ms(MBX_TICK_MS);
        const unsigned second = static_cast<unsigned>(static_cast<int>(release_clock) + 1 + d);
        const auto got = traced(80, [&](unsigned c) {
            if (c <= second && c + MBX_TICK_MS > second) {
                b_.raise_ms_tick();
            }
        }, 20, MBX_REG_EVT_TAIL, 4);
        const unsigned posting = first_clock(got, tail_is(4)) + 1u;
        ck_.dec("J7 the room comes in the clock that the second tick was placed from", posting, release_clock + 1u);
        const int late = std::max(0, d + 1);   // milliseconds of the second tick in the posting clock and after it
        const std::uint32_t now = 2u * MBX_TICK_MS - static_cast<std::uint32_t>(late);
        expect_records("J7 a tick " + std::to_string(d) + " clocks from the post of a waiting one counts once", got,
                       {{posting + 1u, {ev_word0(MBX_EV_TYPE_TICK, 0, 16), d < 0 ? 2u : 1u, 0, now}}});
        const auto rest = release(8);
        freed = first_clock(rest, tail_is(8));
        expect_records("J7 and the next record has what is left of it", rest,
                       d < 0 ? EventRecords{}
                             : EventRecords{{freed + 2u, {ev_word0(MBX_EV_TYPE_TICK, 0, 17), 1, 0, 2u * MBX_TICK_MS}}});
    }
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_event_order() {
    const auto counters = [](std::uint32_t index) {
        return (MBX_CTRCHG_STREAM_INPUT_TYPE << MBX_EV_COUNTERS_CHANGED_W1_TYPE_LSB) |
               (index << MBX_EV_COUNTERS_CHANGED_W1_INDEX_LSB);
    };
    // the ring is full, and every source gets something to post, the last of the order first
    const std::uint32_t i = MBX_N_IF - 1u;
    restart_link_down();
    fill_event_ring_with_expiries();
    b_.face_event(0, i, MBX_CTRCHG_STREAM_INPUT_TYPE, 3);
    b_.face_event(0, i, MBX_CTRCHG_STREAM_INPUT_TYPE, 2);
    for (const unsigned kind : {2u, 1u, 3u}) {   // AS_PATH, AVB_INFO, the audio map
        b_.face_event(kind, i);
    }
    wr(MBX_REG_TICK_CTL, 1u << MBX_TICK_CTL_EN_LSB);
    b_.ms(MBX_TICK_MS);
    wr(MBX_REG_TMR_DEADLINE, MBX_TICK_MS);
    wr(MBX_REG_TMR_CMD, timer_command(MBX_TMR_OP_ARM, 9, 0xB9));
    b_.idle(MBX_N_TIMERS + 2u);   // slot 9 is marked before slot 5 is armed
    wr(MBX_REG_TMR_CMD, timer_command(MBX_TMR_OP_ARM, 5, 0xB5));
    b_.idle(MBX_N_TIMERS + 2u);
    b_.gm_change(i, 0x1111111122222222ull, 3);
    b_.set_link(1u << i);
    b_.idle(4);
    const auto trace = traced(100, [](unsigned) {}, 10, MBX_REG_EVT_TAIL, MBX_EVT_WORDS);
    const unsigned freed = first_clock(trace, [](const auto& t) { return t.evt_tail == MBX_EVT_WORDS; });
    const std::array<std::uint32_t, 4> waiting[] = {
        {ev_word0(MBX_EV_TYPE_LINK, i, 16), 1, 0, MBX_TICK_MS},
        {ev_word0(MBX_EV_TYPE_GM, i, 17), 0x22222222u, 0x11111111u, 3},
        {ev_word0(MBX_EV_TYPE_TIMER, 0, 18), timer_word1(5, 0xB5), MBX_TICK_MS, MBX_TICK_MS},
        {ev_word0(MBX_EV_TYPE_TIMER, 0, 19), timer_word1(9, 0xB9), MBX_TICK_MS, MBX_TICK_MS},
        {ev_word0(MBX_EV_TYPE_TICK, 0, 20), 1, 0, MBX_TICK_MS},
        {ev_word0(MBX_EV_TYPE_AMAP_LIVE_WRITE, i, 21), 1, 0, MBX_TICK_MS},
        {ev_word0(MBX_EV_TYPE_AVB_INFO_CHANGED, i, 22), 1, 0, MBX_TICK_MS},
        {ev_word0(MBX_EV_TYPE_AS_PATH_CHANGED, i, 23), 1, 0, MBX_TICK_MS},
        {ev_word0(MBX_EV_TYPE_COUNTERS_CHANGED, i, 24), counters(2), 0, MBX_TICK_MS},
        {ev_word0(MBX_EV_TYPE_COUNTERS_CHANGED, i, 25), counters(3), 0, MBX_TICK_MS}};
    EventRecords in_order;
    for (const auto& words : waiting) {
        in_order.push_back({freed + 2u + 6u * static_cast<unsigned>(in_order.size()), words});
    }
    expect_records("J10 all that waited for room posts in the order of the sources, the lower slot and the lower "
                   "descriptor first", trace, in_order);
#if MBX_N_IF > 1
    const auto both = [&](const std::string& what, unsigned first, const std::array<std::uint32_t, 4>& zero,
                          const std::array<std::uint32_t, 4>& one, auto change) {
        restart_link_down();
        expect_records("J10 a change on both interfaces in one clock posts interface 0 first: " + what,
                       traced(100, [&](unsigned c) {
                           if (c == 40) {
                               change(0u);
                               change(1u);
                           }
                       }), {{first, zero}, {first + 6u, one}});
    };
    std::uint32_t links = 0;
    both("link", 42, {ev_word0(MBX_EV_TYPE_LINK, 0, 0), 1, 0, 0}, {ev_word0(MBX_EV_TYPE_LINK, 1, 1), 1, 0, 0},
         [&](unsigned iface) { b_.set_link(links |= 1u << iface); });
    both("grandmaster", 43, {ev_word0(MBX_EV_TYPE_GM, 0, 0), 0x0000A0A0u, 0, 3},
         {ev_word0(MBX_EV_TYPE_GM, 1, 1), 0x0000A0A1u, 0, 4}, [&](unsigned iface) {
             b_.set_gm(iface, 0xA0A0u + iface, static_cast<std::uint8_t>(3u + iface));
             b_.raise_gm_change(iface);
         });
    both("counters", 43, {ev_word0(MBX_EV_TYPE_COUNTERS_CHANGED, 0, 0), counters(3), 0, 0},
         {ev_word0(MBX_EV_TYPE_COUNTERS_CHANGED, 1, 1), counters(2), 0, 0},
         [&](unsigned iface) { b_.raise_face_event(0, iface, MBX_CTRCHG_STREAM_INPUT_TYPE, 3u - iface); });
    const std::pair<std::uint32_t, const char*> counted[] = {{MBX_EV_TYPE_AVB_INFO_CHANGED, "AVB_INFO"},
                                                             {MBX_EV_TYPE_AS_PATH_CHANGED, "AS_PATH"},
                                                             {MBX_EV_TYPE_AMAP_LIVE_WRITE, "audio map"}};
    for (unsigned kind = 1; kind <= 3; ++kind) {
        const auto& [type, name] = counted[kind - 1u];
        both(name, 43, {ev_word0(type, 0, 0), 1, 0, 0}, {ev_word0(type, 1, 1), 1, 0, 0},
             [&](unsigned iface) { b_.raise_face_event(kind, iface); });
    }
#endif
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_event_wraps() {
    const std::uint32_t i = MBX_N_IF - 1u;
    constexpr std::uint32_t kReleased = MBX_EVT_WORDS / MBX_EV_WORDS / 2u;   // records: half a ring
    // a bus write takes the same clocks each time, so a first one tells when the room comes
    restart_link_down();
    const unsigned freed = first_clock(traced(40, [](unsigned) {}, 0, MBX_REG_EVT_TAIL, 4),
                                       [](const auto& t) { return t.evt_tail == 4; });
    // The ring is full and one change waits. Each release of half a ring gets that one and seven more, back to back,
    // and a last change that finds the ring full again and waits for the next release.
    restart_link_down();
    fill_event_ring_with_expiries();
    b_.face_event(1, i);
    std::uint32_t seq = MBX_EVT_WORDS / MBX_EV_WORDS;
    std::uint32_t tail = 0;
    bool right = true;
    while (seq < 0x10000u + 2u * kReleased) {
        tail = (tail + kReleased * MBX_EV_WORDS) & 0xFFFFu;
        const auto trace = traced(freed + 6u * kReleased + 8u, [&](unsigned c) {
            if (c > freed && c <= freed + 6u * kReleased && (c - freed) % 6u == 5u) {
                b_.raise_face_event(1, i);
            }
        }, 0, MBX_REG_EVT_TAIL, tail);
        EventRecords want;
        for (std::uint32_t k = 0; k < kReleased; ++k, ++seq) {
            want.push_back({freed + 2u + 6u * k, {ev_word0(MBX_EV_TYPE_AVB_INFO_CHANGED, i, seq & 0xFFFFu), 1, 0, 0}});
        }
        bool whole = false;
        right = right && records_of(trace, whole) == want && whole;
    }
    ck_.that("J11 more than 2^16 records, always into a ring just full: SEQ and EVT_HEAD go on from 0 after their "
             "wrap, and no record is written without room", right);
    ck_.dec("J11 EVT_HEAD has counted their words modulo 2^16", rd(MBX_REG_EVT_HEAD) & 0xFFFFu,
            (seq * MBX_EV_WORDS) & 0xFFFFu);
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_event_reset() {
    const std::uint32_t i = MBX_N_IF - 1u;
    const std::uint32_t type = MBX_EV_TYPE_AMAP_LIVE_WRITE;
    // a map write in clock 40: choice in 41, post in 42, words in 43 to 46; the reset starts in `cut`
    for (unsigned cut = 40; cut <= 47; ++cut) {
        restart_link_down();
        const auto trace = traced(120, [&](unsigned c) {
            if (c == 40 || c == 80) {
                b_.raise_face_event(3, i);
            }
            b_.hold_reset(c == cut || c == cut + 1u);
        });
        std::vector<unsigned> written;
        for (unsigned c = 0; c < 80; ++c) {
            if (trace[c].evt_wr) {
                written.push_back(c);
            }
        }
        std::vector<unsigned> want;
        for (unsigned c = 43; c <= std::min(cut, 46u); ++c) {
            want.push_back(c);
        }
        const std::string at = " (reset " + std::to_string(static_cast<int>(cut) - 42) + " clocks from the post)";
        ck_.that(("J8 no word is written after the reset starts" + at).c_str(), written == want);
        bool whole = false;
        const EventRecords after = records_of(std::vector(trace.begin() + 60, trace.end()), whole);
        ck_.that(("J8 the next record is the first of a new ring, with its own count" + at).c_str(),
                 whole && after == EventRecords{{83 - 60, {ev_word0(type, i, 0), 1, 0, 0}}});
    }
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_passed_deadlines() {
    constexpr std::uint32_t kNow = 5;
    constexpr std::uint32_t kHalf = 0x80000000u;
    const std::pair<std::uint32_t, bool> deadlines[] = {
        {kNow, true},          {kNow + 1u, false},          {kNow - 1u, true},          {0, true},
        {0xFFFFFFFFu, true},   {kHalf - 1u, false},         {kHalf, false},             {kNow + kHalf - 1u, false},
        {kNow + kHalf, false}, {kNow + kHalf + 1u, true},   {0xFFFFFFFFu - kNow, true}, {kNow + 0x100u, false}};
    bool right = true;
    for (const auto& [deadline, passed] : deadlines) {
        restart_link_down();
        b_.ms(kNow);
        wr(MBX_REG_TMR_DEADLINE, deadline);
        wr(MBX_REG_TMR_CMD, timer_command(MBX_TMR_OP_ARM, 1, 0xD1));
        b_.idle(MBX_N_TIMERS + 8u);
        const auto e = take_event();
        const std::vector<std::uint32_t> record = {ev_word0(MBX_EV_TYPE_TIMER, 0, 0), timer_word1(1, 0xD1), deadline,
                                                   kNow};
        right = right && e == (passed ? record : std::vector<std::uint32_t>{});
    }
    // and on both sides of a carry between the halves of NOW_MS
    constexpr std::uint32_t kAbove = 0x10005;
    const std::pair<std::uint32_t, bool> around_the_halves[] = {
        {kAbove, true},          {kAbove + 1u, false},        {0xFFFF, true}, {0x20000, false},
        {kAbove + kHalf, false}, {kAbove + kHalf + 1u, true}, {0x5, true}};
    restart_link_down();
    b_.ms_each_clock(kAbove);
    std::uint32_t seq = 0;
    for (const auto& [deadline, passed] : around_the_halves) {
        wr(MBX_REG_TMR_DEADLINE, deadline);
        wr(MBX_REG_TMR_CMD, timer_command(MBX_TMR_OP_ARM, 1, 0xD1));
        b_.idle(MBX_N_TIMERS + 8u);
        const auto e = take_event();
        const std::vector<std::uint32_t> record = {ev_word0(MBX_EV_TYPE_TIMER, 0, seq), timer_word1(1, 0xD1), deadline,
                                                   kAbove};
        right = right && e == (passed ? record : std::vector<std::uint32_t>{});
        seq += passed;
    }
    ck_.that("J9 a deadline passed if it is less than 2^31 ms behind NOW_MS, modulo 2^32: nineteen deadlines", right);
}

//! Writes a record into the ring of `ch` from word `at` on. TX_HEAD stays.
template <class Bench, class Check>
void Suite<Bench, Check>::put_record(std::uint32_t ch, std::uint32_t at, const std::vector<std::uint8_t>& frame,
                                     std::uint32_t seq) {
    static const std::uint32_t base[MBX_N_CH] = MBX_CH_TX_BASE_TBL;
    wr(base[ch] + 4u * at, tx_w0(frame.size(), 0, MBX_TX_KIND));
    wr(base[ch] + 4u * (at + 1u), seq << MBX_TXREC_W1_SEQ_LSB);
    for (std::uint32_t k = 0; 4u * k < frame.size(); ++k) {
        std::uint32_t word = 0;
        for (std::uint32_t j = 0; j < 4 && 4u * k + j < frame.size(); ++j) {
            word |= static_cast<std::uint32_t>(frame[4u * k + j]) << (8u * j);
        }
        wr(base[ch] + 4u * (at + MBX_TX_HDR_WORDS + k), word);
    }
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_tx_record_clocks() {
    // TX_HEAD stands in clock h: one clock to see it, one for each channel and one for the last comparison, one to pick
    // the record, three for its two header words and the first word of the frame
    const unsigned first_byte = 1u + MBX_N_CH + 1u + 1u + 3u;
    const std::vector<std::uint8_t> frame = mbx_tb::mrp(mbx_tb::kEtherMsrp, std::vector<std::uint8_t>(20, 0x5A));
    const auto head_at = [](std::uint32_t ch, std::uint32_t head) {
        return [ch, head](const auto& t) { return t.tx_head[ch] == head; };
    };
    bool at_once = true;
    for (std::uint32_t ch = 0; ch < MBX_N_CH; ++ch) {
        restart_link_down();
        tx_head_.assign(MBX_N_CH, 0);
        b_.trace.clear();
        b_.trace_on = true;
        send_tx(ch, frame, tx_w0(frame.size(), 0, MBX_TX_KIND), 0);
        const bool sent = b_.wait_tx(1, 400);
        b_.trace_on = false;
        const unsigned seen = first_clock(b_.trace, head_at(ch, tx_head_[ch]));
        at_once = at_once && sent && same_bytes(b_.tx_frames[0].bytes, frame) &&
                  first_clock(b_.trace, [](const auto& t) { return t.tx_valid; }) == seen + first_byte;
    }
    ck_.that("X4 a record's first byte comes as many clocks after TX_HEAD as its reads take, on every channel",
             at_once);

    // two whole records stand in the ring; the second is committed while the first one is scanned, read and checked
    const std::uint32_t ch = MBX_CH_ACMP;
    const std::uint32_t record = MBX_TX_HDR_WORDS + static_cast<std::uint32_t>((frame.size() + 3u) / 4u);
    std::set<unsigned> met;
    bool both = true;
    for (unsigned apart = 0; apart <= 14; ++apart) {
        restart_link_down();
        for (std::uint32_t n = 0; n < 2; ++n) {
            put_record(ch, n * record, frame, n);
        }
        b_.trace.clear();
        b_.trace_on = true;
        wr(ch_reg(ch, MBX_CH_REG_TX_HEAD), record);
        b_.idle(apart);
        wr(ch_reg(ch, MBX_CH_REG_TX_HEAD), 2u * record);
        both = both && b_.wait_tx(2, 1000);
        b_.idle(4);
        b_.trace_on = false;
        met.insert(first_clock(b_.trace, head_at(ch, 2u * record)) - first_clock(b_.trace, head_at(ch, record)));
        both = both && b_.tx_frames.size() == 2 && same_bytes(b_.tx_frames[0].bytes, frame) &&
               same_bytes(b_.tx_frames[1].bytes, frame) && rd(ch_reg(ch, MBX_CH_REG_TX_ERR)) == 0 &&
               rd(ch_reg(ch, MBX_CH_REG_TX_TAIL)) == 2u * record;
    }
    ck_.that("X4 a second commit on the channel while its record is checked: both frames leave whole, none refused",
             both);
    // the first header word arrives eight clocks after TX_HEAD stands, and the check is in the clock after
    ck_.that("X4 the second commit came in the clocks of both header words",
             met.count(first_byte - 3u) != 0 && met.count(first_byte - 2u) != 0);
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_tx_committed_words() {
    static const std::uint32_t words[MBX_N_CH] = MBX_CH_TX_WORDS_TBL;
    const std::vector<std::uint8_t> frame = mbx_tb::mrp(mbx_tb::kEtherMsrp, std::vector<std::uint8_t>(20, 0x5A));
    const std::uint32_t record = MBX_TX_HDR_WORDS + static_cast<std::uint32_t>((frame.size() + 3u) / 4u);
    bool refused = true;
    for (std::uint32_t ch = 0; ch < MBX_N_CH; ++ch) {
        for (std::uint32_t missing = 1; missing <= 2; ++missing) {
            restart_link_down();
            put_record(ch, 0, frame, 0);   // all its words are there, TX_HEAD does not cover them
            wr(ch_reg(ch, MBX_CH_REG_TX_HEAD), record - missing);
            b_.wait_tx(1, 400);
            refused = refused && b_.tx_frames.empty() && rd(ch_reg(ch, MBX_CH_REG_TX_ERR)) == 1 &&
                      rd(ch_reg(ch, MBX_CH_REG_TX_TAIL)) == record - missing;
        }
    }
    ck_.that("X5 a record of one or two words more than were committed is refused once, and no byte leaves, on every "
             "channel", refused);

    constexpr std::uint32_t kRecord = 8;   // divides every ring
    bool whole = true;
    for (std::uint32_t ch = 0; ch < MBX_N_CH; ++ch) {
        restart_link_down();
        std::vector<std::vector<std::uint8_t>> frames;
        for (std::uint32_t at = 0; at < words[ch]; at += kRecord) {
            const auto n = static_cast<std::uint8_t>(frames.size());
            frames.push_back(mbx_tb::mrp(mbx_tb::kEtherMsrp, std::vector<std::uint8_t>(9, n)));
            put_record(ch, at, frames.back(), n);
        }
        wr(ch_reg(ch, MBX_CH_REG_TX_HEAD), words[ch]);
        whole = whole && b_.wait_tx(frames.size()) && b_.tx_frames.size() == frames.size();
        for (std::size_t n = 0; whole && n < frames.size(); ++n) {
            whole = frames[n].size() == 4u * (kRecord - MBX_TX_HDR_WORDS) &&
                    same_bytes(b_.tx_frames[n].bytes, frames[n]);
        }
        b_.idle(8);
        whole = whole && rd(ch_reg(ch, MBX_CH_REG_TX_ERR)) == 0 && rd(ch_reg(ch, MBX_CH_REG_TX_TAIL)) == words[ch];
    }
    ck_.that("X5 a ring filled to its last word and committed at once: every frame leaves whole, in order, on every "
             "channel", whole);
}

}  // namespace mbx_tb
