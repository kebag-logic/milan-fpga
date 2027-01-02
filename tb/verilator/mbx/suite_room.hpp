// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// suite_room.hpp - the room a frame finds in its receive ring (#1424).
//
//   I0  the last record that fits and the first that does not, on every channel
//   I1  a frame that meets the end of the room in any of its words, and one that a reset cuts there
//   I2  the room is that of the frame's own channel, and of the head behind the frame before it
//   I3  RX_TAIL written at each clock around a frame's last byte
//   I4  the clocks a frame takes
//   I5  the room of a frame that its last byte decides, right behind another one
//
// The contract gives the numbers: a record is two header words and the frame's bytes in whole words, and a ring has
// room for it if it has that many words that are not between RX_TAIL and RX_HEAD. hdl/milan/mailbox/doc/KL_mbx_rx.md
// gives the clocks.
// suite.hpp includes this file; sim_main runs it, the host model does not.
#pragma once

namespace mbx_tb {

//! The words of a record that holds this frame.
inline std::uint32_t record_words(const std::vector<std::uint8_t>& frame) {
    return 2u + (static_cast<std::uint32_t>(frame.size()) + 3u) / 4u;
}

//! Every channel open, and RX_TAIL of channel `ch` where it leaves `room` words: what lies before it is unread.
template <class Bench, class Check>
void Suite<Bench, Check>::leave_room(std::uint32_t ch, std::uint32_t room) {
    static const std::uint32_t words[MBX_N_CH] = MBX_CH_RX_WORDS_TBL;
    rx_tail_[ch] = (rx_head(ch) + room - words[ch]) & 0xFFFFu;
    wr(ch_reg(ch, MBX_CH_REG_RX_TAIL), rx_tail_[ch]);
}

//! The unread words of channel `ch`, from RX_TAIL on.
template <class Bench, class Check>
std::vector<std::uint32_t> Suite<Bench, Check>::unread_words(std::uint32_t ch, std::uint32_t count) {
    static const std::uint32_t base[MBX_N_CH] = MBX_CH_RX_BASE_TBL;
    static const std::uint32_t words[MBX_N_CH] = MBX_CH_RX_WORDS_TBL;
    std::vector<std::uint32_t> got;
    for (std::uint32_t k = 0; k < count; ++k) {
        got.push_back(rd(base[ch] + 4u * ((rx_tail_[ch] + k) & (words[ch] - 1u))));
    }
    return got;
}

//! Channel `ch` has taken `passed` frames and dropped `dropped` since the reset, and RX_HEAD says the same.
template <class Bench, class Check>
bool Suite<Bench, Check>::took(std::uint32_t ch, std::uint32_t passed, std::uint32_t dropped, std::uint32_t record) {
    const bool right = rx_pass(ch) == passed && rd(ch_reg(ch, MBX_CH_REG_RX_DROP)) == dropped &&
                       rx_head(ch) == passed * record;
    if (!right) {
        std::printf("    channel %u: RX_PASS %u, RX_DROP %u, RX_HEAD %u; expected %u, %u, %u\n", ch, rx_pass(ch),
                    rd(ch_reg(ch, MBX_CH_REG_RX_DROP)), rx_head(ch), passed, dropped, passed * record);
    }
    return right;
}

template <class Bench, class Check>
std::vector<std::uint8_t> Suite<Bench, Check>::frame_of_channel(std::uint32_t ch) {
    const auto rows = table_rows();
    return std::find_if(rows.begin(), rows.end(), [&](const Row& r) { return r.channel == ch; })->frame;
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_room_edges() {
    static const std::uint32_t words[MBX_N_CH] = MBX_CH_RX_WORDS_TBL;
    for (std::uint32_t ch = 0; ch < MBX_N_CH; ++ch) {
        const auto frame = frame_of_channel(ch);
        const std::uint32_t record = record_words(frame);
        bool stored = true;
        bool refused = true;
        bool untouched = true;
        for (const std::uint32_t room : {0u, 1u, 2u, 3u, record - 1u, record, record + 1u, words[ch]}) {
            restart();
            filter_up();
            leave_room(ch, room);
            const auto before = unread_words(ch, words[ch] - room);
            b_.send_frame(frame, 0);
            b_.drain_rx();
            const bool fits = room >= record;
            (fits ? stored : refused) &= took(ch, fits ? 1u : 0u, fits ? 0u : 1u, record);
            untouched = untouched && unread_words(ch, words[ch] - room) == before;
            if (fits) {
                rx_tail_[ch] = 0;
                stored = stored && same_bytes(peek(ch).bytes, frame);
            }
        }
        const std::string of = " on channel " + std::to_string(ch);
        ck_.that(("I0 a record with exactly its room, one word more or a whole ring is stored" + of).c_str(), stored);
        ck_.that(("I0 a record with one word too few, or with 0 to 3 words, counts in RX_DROP" + of).c_str(), refused);
        ck_.that(("I0 and no unread word changes" + of).c_str(), untouched);
    }
}

// The room ends before word k of the frame. Released before that word comes, the frame is stored; released after it
// and before the next, the frame is dropped whole.
template <class Bench, class Check>
void Suite<Bench, Check>::check_room_within_a_frame() {
    constexpr std::size_t kDecided = 16;   // bytes until the channel is known
    const auto frame = frame_of_channel(kAdp);
    const std::uint32_t record = record_words(frame);
    bool in_time = true;
    bool too_late = true;
    for (std::uint32_t k = 0; 4u * (k + 1u) < frame.size(); ++k) {
        for (const bool late : {false, true}) {
            restart();
            filter_up();
            leave_room(kAdp, 2u + k);
            const std::size_t cut = late ? std::max<std::size_t>(4u * (k + 1u), kDecided) : 4u * k;
            b_.send_bytes({frame.begin(), frame.begin() + static_cast<std::ptrdiff_t>(cut)}, 0, false);
            b_.drain_rx();
            rx_tail_[kAdp] = 0;
            wr(ch_reg(kAdp, MBX_CH_REG_RX_TAIL), 0u);
            b_.send_bytes({frame.begin() + static_cast<std::ptrdiff_t>(cut), frame.end()}, 0, true);
            b_.drain_rx();
            (late ? too_late : in_time) &= took(kAdp, late ? 0u : 1u, late ? 1u : 0u, record);
            in_time = in_time && (late || same_bytes(peek(kAdp).bytes, frame));
        }
    }
    restart();
    filter_up();
    leave_room(kAdp, 0);
    b_.send_bytes({frame.begin(), frame.begin() + kDecided + 4}, 0, false);
    b_.drain_rx();
    restart();
    filter_up();
    b_.send_frame(frame, 0);
    b_.drain_rx();
    ck_.that("I1 a frame that found no room and is cut by a reset leaves the next one its room",
             took(kAdp, 1, 0, record) && same_bytes(peek(kAdp).bytes, frame));
    ck_.that("I1 a frame whose room ends before any of its words is stored if it is released before that word", in_time);
    ck_.that("I1 and dropped once if it is released after that word, before the frame ends", too_late);
}

// Frames back to back, so that each finds the block as the one before it left it.
template <class Bench, class Check>
void Suite<Bench, Check>::check_room_of_the_channel() {
    static const std::uint32_t words[MBX_N_CH] = MBX_CH_RX_WORDS_TBL;
    bool stored = true;
    bool refused = true;
    bool untouched = true;
    for (std::uint32_t full = 0; full < MBX_N_CH; ++full) {
        const std::uint32_t empty = (full + 1u) % MBX_N_CH;
        for (const bool full_first : {false, true}) {
            restart();
            filter_up();
            leave_room(full, 0);
            const auto before = unread_words(full, words[full]);
            const auto frame = frame_of_channel(empty);
            b_.send_frame(frame_of_channel(full_first ? full : empty), 0);
            b_.send_frame(frame_of_channel(full_first ? empty : full), 0);
            b_.drain_rx();
            stored = took(empty, 1, 0, record_words(frame)) && same_bytes(peek(empty).bytes, frame) && stored;
            refused = took(full, 0, 1, 0) && refused;
            untouched = untouched && unread_words(full, words[full]) == before;
        }
    }
    ck_.that("I2 a frame right behind or before one for a full channel is stored in its own", stored);
    ck_.that("I2 the one for the full channel counts there in RX_DROP", refused);
    ck_.that("I2 and no unread word of the full ring changes", untouched);

    const auto frame = frame_of_channel(kAdp);
    const std::uint32_t record = record_words(frame);
    bool second = true;
    for (const std::uint32_t room : {2u * record - 1u, 2u * record}) {
        restart();
        filter_up();
        leave_room(kAdp, room);
        b_.send_frame(frame, 0);
        b_.send_frame(frame, 0);
        b_.drain_rx();
        second = took(kAdp, room / record, 2u - room / record, record) && second;
    }
    ck_.that("I2 of two frames back to back the second has the room that the first left", second);
}

// RX_TAIL of the aecp channel lies inside its held record, which leaves no room there. Frames back to back for it and
// for the adp channel, each judged by its own channel's tail.
template <class Bench, class Check>
void Suite<Bench, Check>::check_tail_range_of_the_channel() {
    const auto frame = frame_of_channel(kAdp);
    restart();
    filter_up();
    for (std::uint32_t k = 0; k <= MBX_CH_AECP_RATE_BURST; ++k) {
        b_.send_frame(aecp_read(static_cast<std::uint16_t>(k)), 0);
        b_.drain_rx();
    }
    const std::uint32_t passed = rx_pass(MBX_CH_AECP);
    wr(ch_reg(MBX_CH_AECP, MBX_CH_REG_RX_TAIL), rx_head(MBX_CH_AECP) + 1u);
    for (const auto& f : {frame, aecp_read(0x100), frame}) {
        b_.send_frame(f, 0);
    }
    b_.drain_rx();
    ck_.dec("I2 the last aecp command is held", passed, MBX_CH_AECP_RATE_BURST);
    ck_.that("I2 a frame right behind one for a channel whose RX_TAIL is out of range is stored",
             took(kAdp, 2, 0, record_words(frame)));
    ck_.dec("I2 a frame for that channel right behind a stored one counts in RX_DROP",
            rd(ch_reg(MBX_CH_AECP, MBX_CH_REG_RX_DROP)), 1);
}

// The room is one word short until RX_TAIL is written. A word is judged two clocks after the request of the last write
// that counts for it, and for the last word that is the clock of the last byte.
template <class Bench, class Check>
void Suite<Bench, Check>::check_tail_at_the_last_word() {
    constexpr int kClocksBefore = 2;
    const auto frame = frame_of_channel(kAdp);
    const std::uint32_t record = record_words(frame);
    std::set<int> seen;
    bool right = true;
    for (unsigned wait = 0; wait < 16u; ++wait) {
        restart();
        filter_up();
        leave_room(kAdp, record - 1u);
        b_.send_frame(frame, 0);
        b_.idle(static_cast<unsigned>(frame.size()) - 8u + wait);
        b_.run({{true, ch_reg(kAdp, MBX_CH_REG_RX_TAIL), (rx_tail_[kAdp] + 1u) & 0xFFFFu}});
        b_.drain_rx();
        const int before = static_cast<int>(b_.last_frame_end()) - static_cast<int>(b_.run_requests.at(0));
        seen.insert(before);
        const bool stored = before >= kClocksBefore;
        right = took(kAdp, stored ? 1u : 0u, stored ? 0u : 1u, record) && right;
    }
    ck_.that("I3 the missing word released two clocks before the last byte counts, and later does not", right);
    ck_.that("I3 it was released in each clock from four before the last byte to two after it",
             std::all_of(std::begin(kAroundTheLastByte), std::end(kAroundTheLastByte),
                         [&](int at) { return seen.count(at) != 0u; }));
}

template <class Bench, class Check>
void Suite<Bench, Check>::check_frame_clocks() {
    constexpr std::uint64_t kWaits = 2;   // after the byte that decides the channel
    restart();
    filter_up();
    for (std::uint32_t ch = 0; ch < MBX_N_CH; ++ch) {
        const auto frame = frame_of_channel(ch);
        b_.idle(20);
        const std::uint64_t first = b_.cycles();
        b_.send_frame(frame, 0);
        b_.drain_rx();
        ck_.dec(("I4 a frame is taken in a clock for each byte and two more, on channel " + std::to_string(ch)).c_str(),
                b_.last_frame_end() - first + 1u, frame.size() + kWaits);
    }
}

// Frames of 15 and 16 bytes: no byte comes behind the one that decides the channel. Only the srp channel takes them.
// The rules of the others need later bytes, so their frame counts nowhere, but the room of its channel was the last one
// asked for.
template <class Bench, class Check>
void Suite<Bench, Check>::check_room_decided_by_the_last_byte() {
    static const std::uint32_t words[MBX_N_CH] = MBX_CH_RX_WORDS_TBL;
    constexpr std::size_t kLengths[] = {15, 16};
    const auto msrpdu = [](std::size_t bytes) {
        return mbx_tb::mrp(mbx_tb::kEtherMsrp, std::vector<std::uint8_t>(bytes - 15u, 0xA5));
    };
    bool stored = true;
    bool refused = true;
    bool untouched = true;
    bool second_right = true;
    for (const std::size_t first : kLengths) {
        for (const std::size_t second : kLengths) {
            const auto frame = msrpdu(second);
            const std::uint32_t record = record_words(frame);
            for (std::uint32_t other = 0; other < MBX_N_CH; ++other) {
                if (other == MBX_CH_SRP) continue;
                auto before = frame_of_channel(other);
                before.resize(first);
                for (const std::uint32_t full : {other, std::uint32_t{MBX_CH_SRP}}) {
                    restart();
                    filter_up();
                    leave_room(full, 0);
                    const auto unread = unread_words(full, words[full]);
                    b_.send_frame(before, 0);
                    b_.send_frame(frame, 0);
                    b_.drain_rx();
                    if (full == other) {
                        stored = took(MBX_CH_SRP, 1, 0, record) && same_bytes(peek(MBX_CH_SRP).bytes, frame) && stored;
                    } else {
                        refused = took(MBX_CH_SRP, 0, 1, record) && refused;
                    }
                    untouched = unread_words(full, words[full]) == unread && untouched;
                }
            }
            for (const std::uint32_t room : {2u * record - 1u, 2u * record}) {
                restart();
                filter_up();
                leave_room(MBX_CH_SRP, room);
                b_.send_frame(msrpdu(first), 0);
                b_.send_frame(frame, 0);
                b_.drain_rx();
                second_right = took(MBX_CH_SRP, room / record, 2u - room / record, record) && second_right;
            }
        }
    }
    bool in_range = true;
    for (const std::size_t bytes : kLengths) {
        restart();
        filter_up();
        for (std::uint32_t k = 0; k <= MBX_CH_ADP_RATE_BURST; ++k) {   // the last one is held
            b_.send_frame(frame_of_channel(kAdp), 0);
            b_.drain_rx();
        }
        wr(ch_reg(kAdp, MBX_CH_REG_RX_TAIL), rx_head(kAdp) + 1u);
        const auto frame = msrpdu(bytes);
        b_.send_frame(frame_of_channel(kAdp), 0);
        b_.send_frame(frame, 0);
        b_.drain_rx();
        in_range = rd(ch_reg(kAdp, MBX_CH_REG_RX_DROP)) == 1u && took(MBX_CH_SRP, 1, 0, record_words(frame)) &&
                   same_bytes(peek(MBX_CH_SRP).bytes, frame) && in_range;
    }
    ck_.that("I5 a frame of 15 or 16 bytes right behind one for a full channel is stored in its own", stored);
    ck_.that("I5 one for a full channel right behind one for a channel with room counts in RX_DROP", refused);
    ck_.that("I5 and no unread word of the full ring changes", untouched);
    ck_.that("I5 of two such frames the second has the room that the first left", second_right);
    ck_.that("I5 such a frame right behind one that found its channel's RX_TAIL out of range is stored", in_range);
}

}  // namespace mbx_tb
