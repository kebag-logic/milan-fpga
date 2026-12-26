// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// The two neighbours KL_map_records talks to, as the harness plays them: the
// record memory behind the record face, and the datapath's map edit server.

#ifndef MAP_RECORDS_MODELS_HPP
#define MAP_RECORDS_MODELS_HPP

#include <cstdint>
#include <functional>
#include <optional>
#include <random>
#include <vector>

#include "record_codec.hpp"

namespace map_records {

//! What the module drives on the record face in one clock.
struct RecordOut {
    bool req = false;
    bool write = false;
    bool abort = false;
    uint8_t id = 0;
    uint16_t length = 0;
    bool wvalid = false;
    uint8_t wdata = 0;
    bool rready = false;
};

//! What the memory answers in one clock.
struct RecordIn {
    bool gnt = false;
    bool wready = false;
    bool rvalid = false;
    uint8_t rdata = 0;
    bool done = false;
    bool err = false;
};

//! How one command goes wrong.
struct Fault {
    enum class Kind {
        none,
        error,        //! err once `at` bytes have moved
        never_taken,  //! no grant
        silent,       //! nothing more once `at` bytes have moved
        short_read,   //! done once `at` bytes have moved
        slow          //! `at` clocks before each byte
    } kind = Kind::none;
    unsigned at = 0;
};

//! One command as the memory saw it.
struct Command {
    enum class End { open, done, error, aborted } end = End::open;
    bool write = false;
    uint8_t id = 0;
    uint16_t length = 0;
    long asked = 0;   //! the clock its request rose
    long moved = 0;   //! the clock of its last progress
    long ended = 0;
    Bytes bytes{};
};

//! The record memory: one command at a time, and a written record replaces
//! the old one when its command is done.
class RecordMemory {
 public:
    Memory records{};
    std::vector<Command> commands{};
    //! the fault of a command, by its direction, its record and how many
    //! commands came before it
    std::function<Fault(const Command&, std::size_t)> plan{};
    unsigned longest_gap = 0;   //! idle clocks before a grant, a byte or a done

    const RecordIn& answer() const { return in_; }
    bool idle() const { return state_ == State::idle; }
    //! The nth command, or a blank one when the module gave fewer.
    const Command& command(std::size_t n) const {
        static const Command none{};
        return n < commands.size() ? commands[n] : none;
    }
    const Command& latest() const { return command(commands.size() - 1); }
    //! bytes the open command has moved
    std::size_t moved() const { return latest().bytes.size(); }

    //! A power cut: the open command is lost, and a write leaves the part
    //! that had reached the memory.
    void power_cut() {
        if (state_ == State::moving && commands.back().write) {
            Bytes& record = records.try_emplace(commands.back().id, Bytes(commands.back().length, 0xFF)).first->second;
            std::copy(commands.back().bytes.begin(), commands.back().bytes.end(), record.begin());
        }
        state_ = State::idle;
        in_ = {};
    }

    //! The rising edge that ends clock `now`.
    void clock(const RecordOut& out, long now) {
        const RecordIn given = in_;
        in_ = {};
        if (out.abort) {
            if (state_ != State::idle) close(Command::End::aborted, now);
            return;
        }
        switch (state_) {
            case State::idle:
                if (out.req) open(out, now);
                break;
            case State::asked:
                if (fault_.kind == Fault::Kind::never_taken || wait()) break;
                in_.gnt = true;
                state_ = State::granted;
                commands.back().moved = now + 1;
                break;
            case State::granted:
                state_ = State::moving;
                pause();
                break;
            case State::moving:
                move(out, given, now);
                break;
        }
    }

 private:
    enum class State { idle, asked, granted, moving };

    void open(const RecordOut& out, long now) {
        Command c;
        c.write = out.write;
        c.id = out.id;
        c.length = out.length;
        c.asked = c.moved = now;
        fault_ = plan ? plan(c, commands.size()) : Fault{};
        commands.push_back(c);
        state_ = State::asked;
        pause();
    }

    void close(Command::End end, long now) {
        Command& c = commands.back();
        c.end = end;
        c.ended = now;
        if (end == Command::End::done && c.write) records[c.id] = c.bytes;
        state_ = State::idle;
    }

    void move(const RecordOut& out, const RecordIn& given, long now) {
        Command& c = commands.back();
        const bool taken = c.write ? (out.wvalid && given.wready) : (out.rready && given.rvalid);
        if (taken) {
            c.bytes.push_back(c.write ? out.wdata : given.rdata);
            c.moved = now;
            pause();
        }
        if (given.done || given.err) return close(given.done ? Command::End::done : Command::End::error, now);
        const bool struck = fault_.kind != Fault::Kind::slow && fault_.kind != Fault::Kind::none
                            && c.bytes.size() >= fault_.at;
        if (struck && fault_.kind == Fault::Kind::silent) return;
        if (struck) {
            in_.err = fault_.kind == Fault::Kind::error;
            in_.done = !in_.err;
            return;
        }
        if (!taken && (given.wready || given.rvalid)) {
            in_.wready = given.wready;
            in_.rvalid = given.rvalid;
            in_.rdata = given.rdata;
            return;
        }
        if (wait()) return;
        if (c.bytes.size() == c.length) in_.done = true;
        else if (c.write) in_.wready = true;
        else offer(c);
    }

    void offer(const Command& c) {
        const auto record = records.find(c.id);
        in_.rvalid = true;
        in_.rdata = record == records.end() ? uint8_t{0xFF} : record->second[c.bytes.size()];
    }

    void pause() {
        gap_ = fault_.kind == Fault::Kind::slow ? fault_.at
               : longest_gap == 0               ? 0
                                                : static_cast<unsigned>(rng_() % (longest_gap + 1));
    }
    bool wait() { return gap_ != 0 && gap_-- != 0; }

    State state_ = State::idle;
    RecordIn in_{};
    Fault fault_{};
    unsigned gap_ = 0;
    std::mt19937 rng_{0x4D52};
};

//! What the module drives on the edit face in one clock.
struct EditOut {
    bool req = false;
    unsigned phase = 0;
    bool remove = false;
    uint16_t type = 0;
    uint16_t index = 0;
    uint16_t count = 0;
    uint8_t record = 0;
    uint64_t mapping = 0;
};

//! The datapath's edit server: a transaction is opened (phase 0), each of its
//! mappings is judged (4), it is committed (1), each mapping is written (5)
//! and it is finished (2) or aborted (3). A beat is new when the request
//! rises or its phase or ordinal changes. The server also counts what a
//! well-formed client never does.
class EditServer {
 public:
    std::optional<Refusal> refusal{};
    std::vector<Step> steps{};
    long malformed = 0;

    void reset() {
        open_ = false;
        seen_ = false;
        asked_ = 0;
    }

    bool beat(const EditOut& e) const {
        return e.req && (!seen_ || last_.phase != e.phase || last_.record != e.record);
    }

    //! Bit 0 of the answer word, on the beat's own clock.
    bool verdict(const EditOut& e, const Maps& maps) const {
        const Port p = port(e);
        switch (e.phase) {
            case 0: return dynamic(p);
            case 1: return in_context(e) && !(refused_ && refusal->at_commit);
            case 4: return in_context(e) && !(refused_ && last_mapping(e)) && acceptable(e, maps);
            default: return in_context(e);
        }
    }

    //! The rising edge that ends a clock.
    void clock(const EditOut& e, Maps& maps) {
        const bool fresh = beat(e);
        const bool agreed = fresh && verdict(e, maps);
        const bool idle_before = !seen_;
        seen_ = e.req;
        if (!fresh) return;
        follow(e, agreed, idle_before);
        if (e.phase == 5 && agreed) write_mapping(maps, port(e), mapping(e), e.remove);
        last_ = e;
    }

 private:
    static Port port(const EditOut& e) { return {e.type == kPortOutput, e.index}; }
    static Mapping mapping(const EditOut& e) {
        return {static_cast<unsigned>(e.mapping >> 48), static_cast<unsigned>((e.mapping >> 32) & 0xFFFF),
                static_cast<unsigned>((e.mapping >> 16) & 0xFFFF)};
    }
    bool in_context(const EditOut& e) const {
        return open_ && e.remove == first_.remove && e.type == first_.type && e.index == first_.index
               && e.count == first_.count;
    }
    bool last_mapping(const EditOut& e) const { return !refusal->at_commit && e.record + 1u == e.count; }
    static bool acceptable(const EditOut& e, const Maps& maps) {
        if ((e.mapping & 0xFFFF) != 0) return false;   //! cluster_channel
        return e.remove ? holds(maps, port(e), mapping(e)) : can_add(maps, port(e), mapping(e));
    }

    //! Holds the client to the order of a transaction, and logs each one.
    void follow(const EditOut& e, bool agreed, bool idle_before) {
        if (e.phase == 0) {
            if (open_ || !idle_before) ++malformed;
            first_ = e;
            open_ = agreed;
            judged_.clear();
            written_.clear();
            committed_ = failed_ = false;
            refused_ = refusal && refusal->port == port(e) && refusal->remove == e.remove && asked_++ == refusal->nth;
        } else if (!in_context(e) || (failed_ && e.phase != 3)) {
            ++malformed;
        } else if (e.phase == 4) {
            if (committed_ || e.record != judged_.size()) ++malformed;
            judged_.push_back(mapping(e));
        } else if (e.phase == 1) {
            if (committed_ || judged_.size() != e.count) ++malformed;
            committed_ = true;
        } else if (e.phase == 5) {
            if (!committed_ || e.record != written_.size()) ++malformed;
            written_.push_back(mapping(e));
        } else {
            finish(e);
        }
        failed_ |= !agreed;
    }

    void finish(const EditOut& e) {
        const bool aborted = e.phase == 3;
        if (aborted != failed_ || (!aborted && !(written_ == judged_))) ++malformed;
        steps.push_back({e.remove ? Step::Kind::remove : Step::Kind::add, port(e), aborted, written_});
        open_ = false;
    }

    bool open_ = false;
    bool seen_ = false;
    bool committed_ = false;
    bool failed_ = false;
    bool refused_ = false;
    unsigned asked_ = 0;
    EditOut first_{};
    EditOut last_{};
    Set judged_{};
    Set written_{};
};

}  // namespace map_records

#endif  // MAP_RECORDS_MODELS_HPP
