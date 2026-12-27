// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_map_records self-checking harness: the saved channel maps of
// milan_datapath (Milan v1.2 5.3.9.1 and 5.3.10.1), written and restored,
// driven at the module's own ports through tb_map_records.sv.
//
//   shape.hpp         the leg's ports, clusters and maps
//   record_codec.hpp  a record's bytes, and what a restore of a memory gives
//   models.hpp        the record memory and the datapath's edit server
//   world.hpp         one clock of all of them around the module
//
// Graded, each by its own labelled checks:
//   A  the restore: when it runs, what it leaves, in which steps
//   B  a record it must not apply, one defect at a time
//   C  a walk that fails: every map returns to its reset set
//   D  the writer: when it writes, what, and in which order
//   E  a change that meets a write
//   F  a write that fails
//   G  power cycles: random ones over all of it, and one that tears a record
//   R  the rules of every clock

#include <algorithm>
#include <cstdio>
#include <random>
#include <string>

#include "world.hpp"

namespace {

using namespace map_records;

//! One way to spoil a valid record. `spoil` returns false when the port's
//! record cannot carry the defect.
struct Defect {
    const char* name;
    bool validated;   //! the record is still framed, named and crc-clean
    bool (*spoil)(const Port&, Bytes&);
};

//! Changes one header byte and puts the crc right, so only that byte is wrong.
template <unsigned kByte, unsigned kFlip>
bool spoil_header(const Port&, Bytes& record) {
    record[kByte] ^= kFlip;
    seal(record);
    return true;
}
template <unsigned kByte>
bool spoil_without_crc(const Port&, Bytes& record) {
    record[kByte] ^= 0x01;
    return true;
}
//! Sets one byte of the first entry, crc right.
template <unsigned kByte>
bool spoil_entry(const Port&, Bytes& record) {
    record[8 + kByte] = 0x01;
    seal(record);
    return true;
}
bool channel_past_the_stream(const Port&, Bytes& record) {
    record[8 + 3] = 8;
    seal(record);
    return true;
}
bool cluster_past_the_port(const Port& p, Bytes& record) {
    record[8 + 5] = static_cast<uint8_t>(p.clusters());
    seal(record);
    return true;
}
bool stream_past_the_entity(const Port& p, Bytes& record) {
    record[8 + 1] = static_cast<uint8_t>(p.output ? kStreams : 8);
    seal(record);
    return true;
}
bool hole(const Port& p, Bytes& record) {
    if (p.capacity() < 2) return false;
    std::copy(record.begin() + 8, record.begin() + 16, record.begin() + 16);
    std::fill(record.begin() + 8, record.begin() + 16, uint8_t{0xFF});
    seal(record);
    return true;
}
bool half_unused(const Port&, Bytes& record) {
    std::fill(record.begin() + 8, record.begin() + 15, uint8_t{0xFF});
    record[15] = 0xFE;
    seal(record);
    return true;
}
//! One cluster of an input, or one stream channel of an output, named twice.
bool named_twice(const Port& p, Bytes& record) {
    if (p.capacity() < 2 || p.clusters() < 2) return false;
    std::copy(record.begin() + 8, record.begin() + 16, record.begin() + 16);
    record[16 + (p.output ? 5 : 3)] ^= 0x01;
    seal(record);
    return true;
}

const Defect kDefects[] = {
    {"B1 another first magic byte", false, spoil_header<0, 0x01>},
    {"B1 another second magic byte", false, spoil_header<1, 0x01>},
    {"B1 another layout version", false, spoil_header<2, 0x01>},
    {"B1 another record's id", false, spoil_header<3, 0x01>},
    {"B1 another length, high byte", false, spoil_header<4, 0x80>},
    {"B1 another length, low byte", false, spoil_header<5, 0x08>},
    {"B1 a wrong crc, high byte", false, spoil_without_crc<6>},
    {"B1 a wrong crc, low byte", false, spoil_without_crc<7>},
    {"B1 a payload byte the crc does not cover", false, spoil_without_crc<9>},
    {"B2 a stream index above 255", true, spoil_entry<0>},
    {"B2 a stream channel above 255", true, spoil_entry<2>},
    {"B2 a cluster offset above 255", true, spoil_entry<4>},
    {"B2 a cluster channel above 255", true, spoil_entry<6>},
    {"B2 a cluster channel other than 0", true, spoil_entry<7>},
    {"B2 a stream the entity does not have", true, stream_past_the_entity},
    {"B2 a channel no stream has", true, channel_past_the_stream},
    {"B2 a cluster the port does not have", true, cluster_past_the_port},
    {"B2 a mapping after an unused entry", true, hole},
    {"B2 an entry of seven 0xFF bytes", true, half_unused},
    {"B2 one place with two mappings", true, named_twice},
};

class RecordsBench {
 public:
    int execute();

 private:
    Maps random_reset();
    Set random_set(const Maps& maps, const Port& p, unsigned percent);
    Maps random_maps(unsigned percent);
    void save(const Maps& maps);
    long wrong_restore(const Restored& expected, bool ended);
    void boot_erased();
    long write_deadline() const { return (kWindow + 3) * kTick + kRecords + 2 * longest_record(); }
    static long longest_record();
    bool quiet(long limit);
    bool settled(const Port& p);
    bool holds_record(const Port& p, const Bytes& bytes) const;

    void no_walk();
    void saved_sets();
    void erased_memory();
    void defects();
    void defects_beside_good_records();
    void refused_sets();
    void broken_reads();
    void read_deadlines();
    void refused_edits_of_the_walk();
    void first_write();
    void one_burst();
    void waits_for_the_edit();
    void another_source();
    void change_during_write();
    void change_around_the_latch();
    void failing_writes();
    void given_up_beside_a_change();
    void write_deadlines();
    void no_starvation();
    void power_cycles();
    void torn_record();
    void clock_rules();

    World w_;
    milan::tb::Checker check_{"map_records"};
    std::mt19937 rng_{0x4B4C};
};

long RecordsBench::longest_record() {
    long longest = 0;
    for (const Port& p : dynamic_ports()) longest = std::max<long>(longest, p.record_bytes());
    return longest;
}

//! The power-on image, channel c of a port's own stream at cluster c, less
//! some mappings its stream's restored format does not carry.
Maps RecordsBench::random_reset() {
    Maps maps{};
    for (const Port& p : dynamic_ports()) {
        if (p.output && p.index >= kStreams) continue;
        const unsigned channels = std::min(p.clusters(), 8u);
        const unsigned kept = 1 + static_cast<unsigned>(rng_() % channels);
        for (unsigned c = 0; c < kept; ++c) write_mapping(maps, p, {p.index, c, c}, false);
    }
    return maps;
}

//! A set the port can be given beside the other ports of `maps`.
Set RecordsBench::random_set(const Maps& maps, const Port& p, unsigned percent) {
    Maps next = maps;
    replace_set(next, p, {});
    const unsigned places = p.output ? kOutKeys : p.clusters();
    for (unsigned n = 0; n < places; ++n) {
        const Mapping m = p.output ? Mapping{n / 8, n % 8, static_cast<unsigned>(rng_() % p.clusters())}
                                   : Mapping{static_cast<unsigned>(rng_() % 8), static_cast<unsigned>(rng_() % 8), n};
        if (rng_() % 100 < percent && can_add(next, p, m)) write_mapping(next, p, m, false);
    }
    return set_of(p, next);
}

Maps RecordsBench::random_maps(unsigned percent) {
    Maps maps{};
    for (const Port& p : dynamic_ports()) replace_set(maps, p, random_set(maps, p, percent));
    return maps;
}

//! Puts every dynamic port's record in the memory.
void RecordsBench::save(const Maps& maps) {
    for (const Port& p : dynamic_ports()) w_.memory.records[p.record_id()] = encode(p, set_of(p, maps));
}

//! What a restore that ended left other than expected: maps, flags, steps.
long RecordsBench::wrong_restore(const Restored& expected, bool ended) {
    return !ended + !(w_.maps() == expected.maps) + (w_.failed() != expected.failed)
           + (w_.validated() != expected.validated) + !(w_.steps == expected.steps)
           + (w_.roll_backs() != (expected.failed ? 1 : 0));
}

//! A first boot, for the cases of the writer.
void RecordsBench::boot_erased() {
    w_.memory.records.clear();
    w_.memory.plan = nullptr;
    w_.server.refusal.reset();
    w_.power_up(random_reset());
    if (!w_.restore()) check_.fail("a first boot does not end");
}

//! Runs until no record waits and the memory rests.
bool RecordsBench::quiet(long limit) {
    const bool rests = w_.until([this] { return w_.dirty() == 0 && w_.memory.idle(); }, limit);
    w_.run(2 * kRecords);
    return rests && w_.dirty() == 0;
}

//! Whether the memory holds exactly these bytes as the port's record.
bool RecordsBench::holds_record(const Port& p, const Bytes& bytes) const {
    const auto record = w_.memory.records.find(p.record_id());
    return record != w_.memory.records.end() && record->second == bytes;
}

bool RecordsBench::settled(const Port& p) { return holds_record(p, encode(p, set_of(p, w_.maps()))); }

//! A1: the processor's own restore did not complete, so nothing is read.
void RecordsBench::no_walk() {
    long wrong = 0;
    for (const ProcessorEnd end : {ProcessorEnd::closed, ProcessorEnd::defaults, ProcessorEnd::rolled_back}) {
        save(random_maps(60));
        const Maps reset = random_reset();
        w_.power_up(reset, end);
        w_.run(1);
        wrong += w_.holding();
        w_.run(3000);
        wrong += !(w_.maps() == reset) + !w_.steps.empty() + w_.failed() + w_.validated();
    }
    check_.dec("A1 the reset sets stand, released on the next clock, when the processor's restore did not complete",
               wrong, 0);
}

//! A2 to A4: random saved sets, stream channels moved between ports included.
void RecordsBench::saved_sets() {
    long maps = 0;
    long steps = 0;
    long flags = 0;
    for (int round = 0; round < 24; ++round) {
        const Maps saved = random_maps(round == 0 ? 0 : round == 1 ? 100 : 60);
        save(saved);
        w_.memory.longest_gap = round % 3;
        w_.sweep_clocks = round % 4 == 3 ? 900 : 70;
        const Maps reset = random_reset();
        const Restored expected = Restore(w_.memory.records, reset, std::nullopt, std::nullopt).run();
        w_.power_up(reset);
        const bool ended = w_.restore();
        maps += !ended || !(w_.maps() == saved);
        steps += !(w_.steps == expected.steps);
        flags += w_.failed() || !w_.validated() || w_.roll_backs() != 0 || w_.dirty() != 0;
    }
    w_.memory.longest_gap = 0;
    w_.sweep_clocks = 70;
    check_.dec("A2 each port's map is its saved set, the empty one included", maps, 0);
    check_.dec("A3 every reset set is taken down first, then each record is read once and its set added", steps, 0);
    check_.dec("A4 a restore of good records reports a validated record, no failure and nothing to write", flags, 0);
}

//! A5: no record at all.
void RecordsBench::erased_memory() {
    w_.memory.records.clear();
    const Maps reset = random_reset();
    const Restored expected = Restore(w_.memory.records, reset, std::nullopt, std::nullopt).run();
    w_.power_up(reset);
    const bool ended = w_.restore();
    check_.dec("A5 an erased memory leaves the reset sets, and no record counts as validated",
               wrong_restore(expected, ended) + !(w_.maps() == reset) + w_.validated(), 0);
}

//! B1 and B2: one spoiled record in an erased memory.
void RecordsBench::defects() {
    for (const Defect& defect : kDefects) {
        long wrong = 0;
        for (const Port& p : dynamic_ports()) {
            const Mapping moved{p.output ? p.index % kStreams : (p.index + 1) % 8, 7, 0};
            Bytes record = encode(p, {moved});
            if (!defect.spoil(p, record)) continue;
            w_.memory.records.clear();
            w_.memory.records[p.record_id()] = record;
            const Maps reset = random_reset();
            w_.power_up(reset);
            wrong += !w_.restore() || !(w_.maps() == reset) || w_.failed() || w_.validated() != defect.validated;
        }
        check_.dec(defect.name, wrong, 0);
    }
}

//! B3: a spoiled record in a full memory, one port at a time: the records
//! behind it are judged afresh. No reset set, so its port ends empty.
void RecordsBench::defects_beside_good_records() {
    long wrong = 0;
    for (const Defect& defect : kDefects) {
        for (const Port& p : dynamic_ports()) {
            Bytes record = encode(p, {Mapping{p.output ? p.index % kStreams : (p.index + 1) % 8, 7, 0}});
            if (!defect.spoil(p, record)) continue;
            Maps saved = random_maps(100);
            save(saved);
            w_.memory.records[p.record_id()] = record;
            replace_set(saved, p, {});
            w_.power_up(Maps{});
            wrong += !w_.restore() || !(w_.maps() == saved) || w_.failed();
        }
    }
    check_.dec("B3 a record it must not apply leaves the good records of the other ports to be applied", wrong, 0);
}

//! A6 and A7: a good record whose set the datapath does not take.
void RecordsBench::refused_sets() {
    long wrong = 0;
    for (const Port& p : dynamic_ports()) {
        for (const bool at_commit : {false, true}) {
            w_.memory.records.clear();
            w_.memory.records[p.record_id()] = encode(p, random_set(Maps{}, p, 100));
            const Maps reset = random_reset();
            w_.server.refusal = Refusal{p, false, 0, at_commit};
            const Restored expected = Restore(w_.memory.records, reset, w_.server.refusal, std::nullopt).run();
            w_.power_up(reset);
            wrong += wrong_restore(expected, w_.restore()) + !(w_.maps() == reset) + !w_.validated();
        }
    }
    w_.server.refusal.reset();
    check_.dec("A6 a set the datapath refuses is aborted, and its port gets its reset set back", wrong, 0);

    long repeated = 0;
    for (const Port& p : dynamic_ports()) {
        if (p.capacity() < 2) continue;
        const Mapping m{p.output ? p.index % kStreams : 1, 5, 0};
        w_.memory.records.clear();
        w_.memory.records[p.record_id()] = encode(p, {m, m});
        const Maps reset{};
        w_.power_up(reset);
        repeated += !w_.restore() || !(set_of(p, w_.maps()) == Set{m}) || w_.failed();
    }
    check_.dec("A7 a mapping written twice alike is one mapping", repeated, 0);
}

//! C1: the memory reports an error or ends a read early.
void RecordsBench::broken_reads() {
    long wrong = 0;
    long aborts = 0;
    for (const Port& p : dynamic_ports()) {
        const unsigned whole = p.record_bytes();
        const Fault faults[] = {{Fault::Kind::error, 0},          {Fault::Kind::error, 9},
                                {Fault::Kind::error, whole},      {Fault::Kind::short_read, 0},
                                {Fault::Kind::short_read, whole - 1}};
        for (const Fault& fault : faults) {
            save(random_maps(60));
            w_.memory.plan = [&](const Command& c, std::size_t) { return c.id == p.record_id() ? fault : Fault{}; };
            const Maps reset = random_reset();
            const Restored expected = Restore(w_.memory.records, reset, std::nullopt, p).run();
            w_.power_up(reset);
            wrong += wrong_restore(expected, w_.restore()) + !(w_.maps() == reset);
            aborts += w_.aborts();
        }
    }
    w_.memory.plan = nullptr;
    check_.dec("C1 a device error or a short read rolls every map back to its reset set, once", wrong, 0);
    check_.dec("C1 a command the memory ended is not abandoned", aborts, 0);
}

//! C2 and C3: the memory does not answer, or answers too slowly in all.
void RecordsBench::read_deadlines() {
    long wrong = 0;
    long outside = 0;
    for (const Port& p : dynamic_ports()) {
        for (const Fault& fault :
             {Fault{Fault::Kind::never_taken, 0}, Fault{Fault::Kind::silent, 0}, Fault{Fault::Kind::silent, 11}}) {
            save(random_maps(60));
            w_.memory.plan = [&](const Command& c, std::size_t) { return c.id == p.record_id() ? fault : Fault{}; };
            const Maps reset = random_reset();
            const Restored expected = Restore(w_.memory.records, reset, std::nullopt, p).run();
            w_.power_up(reset);
            wrong += wrong_restore(expected, w_.restore()) + (w_.aborts() != 1);
            const Command& last = w_.memory.latest();
            const long waited = last.ended - last.moved;
            outside += waited < kRestoreWait * kTick || waited > (kRestoreWait + 2) * kTick;
        }
    }
    check_.dec("C2 a silent memory rolls every map back, and the command is abandoned once", wrong, 0);
    check_.dec("C2 the walk waits 20 ms for the memory's next move", outside, 0);

    save(random_maps(60));
    w_.memory.plan = [](const Command&, std::size_t) {
        return Fault{Fault::Kind::slow, static_cast<unsigned>((kRestoreWait - 5) * kTick)};
    };
    const Maps reset = random_reset();
    w_.power_up(reset);
    const bool ended = w_.restore();
    const long took = w_.now() - w_.restore_began();
    w_.memory.plan = nullptr;
    check_.dec("C3 a memory that keeps each wait but not the whole rolls every map back",
               !ended + !(w_.maps() == reset) + !w_.failed() + (w_.roll_backs() != 1), 0);
    check_.that("C3 the restore ends one second after the processor's began",
                took >= kRestoreAll * kTick && took <= (kRestoreAll + 3) * kTick);
}

//! C4: the datapath refuses a step that has no way back but the roll-back.
void RecordsBench::refused_edits_of_the_walk() {
    long down = 0;
    long back = 0;
    for (const Port& p : dynamic_ports()) {
        const Maps reset = random_reset();
        if (set_of(p, reset).empty()) continue;
        save(random_maps(60));
        w_.server.refusal = Refusal{p, true, 0, false};
        Restored expected = Restore(w_.memory.records, reset, w_.server.refusal, std::nullopt).run();
        w_.power_up(reset);
        down += wrong_restore(expected, w_.restore()) + !expected.failed;

        w_.memory.records.erase(p.record_id());
        w_.server.refusal = Refusal{p, false, 0, true};
        expected = Restore(w_.memory.records, reset, w_.server.refusal, std::nullopt).run();
        w_.power_up(reset);
        back += wrong_restore(expected, w_.restore()) + !expected.failed;
    }
    w_.server.refusal.reset();
    check_.dec("C4 a refused take-down of a reset set rolls every map back", down, 0);
    check_.dec("C4 a refused put-back of a reset set rolls every map back", back, 0);
}

//! D1 and D2: one change of one port, for each port: a set, the empty one and a full one.
void RecordsBench::first_write() {
    long bytes = 0;
    long early = 0;
    long late = 0;
    boot_erased();
    for (const Port& p : dynamic_ports()) {
        for (const unsigned percent : {60u, 0u, 100u}) {
            w_.memory.longest_gap = percent == 60 ? 3 : 0;
            const std::size_t before = w_.memory.commands.size();
            const long changed = w_.now();
            w_.change(p, random_set(w_.maps(), p, percent));
            const bool rests = quiet(4 * write_deadline());
            bytes += !rests || !settled(p) || w_.memory.commands.size() != before + 1;
            const long waited = rests ? w_.memory.latest().asked - changed : 0;
            early += waited < kWindow * kTick;
            late += waited > write_deadline();
        }
    }
    w_.memory.longest_gap = 0;
    check_.dec("D1 a change is written once, as the record of the whole set", bytes, 0);
    check_.dec("D2 no write starts within 500 ms of the first change", early, 0);
    check_.dec("D2 a write starts when the 500 ms have passed", late, 0);
}

//! D3: every port changed inside one window.
void RecordsBench::one_burst() {
    boot_erased();
    const std::size_t before = w_.memory.commands.size();
    const long changed = w_.now();
    for (const Port& p : dynamic_ports()) {
        w_.change(p, random_set(w_.maps(), p, 50));
        w_.run(37);
    }
    const bool rests = quiet(10 * write_deadline());
    long wrong = !rests || w_.memory.commands.size() != before + dynamic_ports().size();
    for (const Port& p : dynamic_ports()) wrong += !settled(p);
    for (std::size_t i = before + 1; i < w_.memory.commands.size(); ++i)
        wrong += w_.memory.command(i).id <= w_.memory.command(i - 1).id
                 || w_.memory.command(i).asked - w_.memory.command(i - 1).ended > kRecords + 2 * longest_record();
    check_.dec("D3 every record changed in one window is written in one burst, once each, in record order", wrong, 0);
    check_.that("D3 the window counts from the first of the changes",
                w_.memory.command(before).asked - changed <= write_deadline());
}

//! D4: a map is read only between two edits.
void RecordsBench::waits_for_the_edit() {
    long early = 0;
    long wrong = 0;
    for (bool World::* const hold : {&World::transaction_open, &World::edit_requested}) {
        boot_erased();
        const std::size_t before = w_.memory.commands.size();
        const Port p = dynamic_ports().back();
        w_.*hold = true;
        w_.change(p, random_set(w_.maps(), p, 60));
        w_.run(2 * write_deadline());
        early += w_.memory.commands.size() != before;
        w_.*hold = false;
        wrong += !quiet(write_deadline()) || !settled(p);
    }
    check_.dec("D4 no write starts while an edit is open or asked for", early, 0);
    check_.dec("D4 it starts when the edit ends", wrong, 0);
}

//! D6: an input cluster the CSR writer feeds from another source has no mapping to save.
void RecordsBench::another_source() {
    long wrong = 0;
    for (const Port& p : dynamic_ports()) {
        if (p.output) continue;
        boot_erased();
        w_.change(p, random_set(w_.maps(), p, 100));
        w_.feed_from_another_source(p, p.clusters() - 1);
        wrong += set_of(p, w_.maps()).size() != p.clusters() - 1 || !quiet(2 * write_deadline()) || !settled(p);
    }
    check_.dec("D6 an input cluster fed from another source is not saved as a mapping", wrong, 0);
}

//! E1 and E2: a second change while the first one's record moves, or on the clock of its done.
void RecordsBench::change_during_write() {
    long lost = 0;
    long lost_at_done = 0;
    for (const Port& p : dynamic_ports()) {
        for (const unsigned byte : {0u, 6u, p.record_bytes() - 1, p.record_bytes()}) {
            boot_erased();
            const std::size_t before = w_.memory.commands.size();
            w_.change(p, random_set(w_.maps(), p, 60));
            const bool at_done = byte == p.record_bytes();
            const bool reached = w_.until(
                [&] {
                    return w_.memory.commands.size() > before
                           && (at_done ? w_.memory.answer().done : w_.memory.moved() == byte);
                },
                2 * write_deadline());
            w_.change(p, random_set(w_.maps(), p, 60));
            const bool rests = quiet(4 * write_deadline());
            const bool kept = reached && rests && settled(p) && w_.memory.commands.size() == before + 2;
            (at_done ? lost_at_done : lost) += !kept;
        }
    }
    check_.dec("E1 a change during a write is written after it", lost, 0);
    check_.dec("E2 a change on the clock of the write's done is written after it", lost_at_done, 0);
}

//! E3: a second change on each clock from before the map is read to the request.
void RecordsBench::change_around_the_latch() {
    long lost = 0;
    const Port p = dynamic_ports().front();
    boot_erased();
    const long phase = (kTick - w_.now() % kTick) % kTick;
    w_.run(phase);
    long changed = w_.now();
    w_.change(p, random_set(w_.maps(), p, 60));
    lost += !quiet(2 * write_deadline());
    const long asked = w_.memory.latest().asked - changed;
    for (long offset = asked - static_cast<long>(p.record_bytes()) - 4; offset <= asked; ++offset) {
        boot_erased();
        w_.run((kTick - w_.now() % kTick) % kTick);
        changed = w_.now();
        w_.change(p, random_set(w_.maps(), p, 60));
        w_.run(changed + offset - w_.now());
        w_.change(p, random_set(w_.maps(), p, 60));
        lost += !quiet(4 * write_deadline()) || !settled(p);
    }
    check_.dec("E3 a change on any clock from before the map is read to the request is in the memory at the end", lost,
               0);
}

//! F1 to F4: attempts that fail.
void RecordsBench::failing_writes() {
    long retried = 0;
    long spacing = 0;
    long gave_up = 0;
    long after = 0;
    long late_change = 0;
    const std::vector<Port> ports = dynamic_ports();
    for (const unsigned failures : {1u, 2u, 3u}) {
        for (const Port& p : ports) {
            boot_erased();
            const std::size_t reads = w_.memory.commands.size();
            w_.memory.plan = [&](const Command& c, std::size_t n) {
                const Fault fault{Fault::Kind::error, failures == 1 ? p.record_bytes() : 5};
                return c.id == p.record_id() && n < reads + failures ? fault : Fault{};
            };
            w_.change(p, random_set(w_.maps(), p, 60));
            const bool rests = quiet(5 * write_deadline());
            const std::size_t attempts = w_.memory.commands.size() - reads;
            for (std::size_t n = reads + 1; n < w_.memory.commands.size(); ++n)
                spacing += w_.memory.command(n).asked - w_.memory.command(n - 1).ended < kWindow * kTick;
            if (failures < 3) {
                retried += !rests || attempts != failures + 1 || !settled(p) || w_.alarmed() || w_.aborts() != 0;
                continue;
            }
            w_.run(2 * write_deadline());
            gave_up += !rests || w_.memory.commands.size() != reads + 3 || !w_.alarmed();
            w_.memory.plan = nullptr;
            w_.change(p, random_set(w_.maps(), p, 60));
            w_.change(ports.front(), random_set(w_.maps(), ports.front(), 60));
            after += !quiet(4 * write_deadline()) || !settled(p) || !settled(ports.front()) || !w_.alarmed();
        }
    }
    check_.dec("F1 a write that fails once or twice is tried again, with no alarm", retried, 0);
    check_.dec("F1 two attempts are at least 500 ms apart", spacing, 0);
    check_.dec("F2 the third failure gives the record up and raises the alarm", gave_up, 0);
    check_.dec("F3 the next change is written all the same, and the alarm stays", after, 0);

    for (const Port& p : ports) {
        boot_erased();
        const std::size_t reads = w_.memory.commands.size();
        w_.memory.plan = [&](const Command&, std::size_t n) {
            return n < reads + 3 ? Fault{Fault::Kind::error, 5} : Fault{};
        };
        w_.change(p, random_set(w_.maps(), p, 60));
        const auto third_failed = [&] {
            return w_.memory.commands.size() == reads + 3 && w_.memory.latest().end == Command::End::error;
        };
        late_change += !w_.until(third_failed, 5 * write_deadline());
        w_.change(p, random_set(w_.maps(), p, 60));
        late_change += !quiet(4 * write_deadline()) || !settled(p) || !w_.alarmed();
    }
    w_.memory.plan = nullptr;
    check_.dec("F4 a change on the clock a record is given up is written", late_change, 0);
}

//! F7: a record is given up while another port's change waits in the same
//! burst, and that one's first attempt fails too.
void RecordsBench::given_up_beside_a_change() {
    long wrong = 0;
    const std::vector<Port> ports = dynamic_ports();
    for (std::size_t i = 0; i + 1 < ports.size(); ++i) {
        const Port& given_up = ports[i];
        const Port& other = ports.back();
        boot_erased();
        const std::size_t reads = w_.memory.commands.size();
        w_.memory.plan = [&](const Command&, std::size_t n) {
            return n < reads + 4 ? Fault{Fault::Kind::error, 5} : Fault{};
        };
        w_.change(given_up, random_set(w_.maps(), given_up, 60));
        w_.change(other, random_set(w_.maps(), other, 60));
        wrong += !quiet(8 * write_deadline()) || !w_.alarmed() || !settled(other)
                 || w_.memory.commands.size() != reads + 5;
        for (std::size_t n = reads; n < w_.memory.commands.size(); ++n)
            wrong += w_.memory.command(n).id != (n < reads + 3 ? given_up : other).record_id();
    }
    w_.memory.plan = nullptr;
    check_.dec("F7 a record given up leaves another port's change dirty, with three attempts of its own", wrong, 0);
}

//! F5 and F6: a memory that does not answer a write, and one that answers slowly.
void RecordsBench::write_deadlines() {
    long wrong = 0;
    long outside = 0;
    const Port p = dynamic_ports().front();
    for (const Fault& fault : {Fault{Fault::Kind::never_taken, 0}, Fault{Fault::Kind::silent, 0},
                               Fault{Fault::Kind::silent, 11}, Fault{Fault::Kind::silent, p.record_bytes()}}) {
        boot_erased();
        const std::size_t first = w_.memory.commands.size();
        w_.memory.plan = [&](const Command&, std::size_t n) { return n == first ? fault : Fault{}; };
        w_.change(p, random_set(w_.maps(), p, 60));
        wrong += !quiet(10 * write_deadline()) || !settled(p) || w_.aborts() != 1 || w_.alarmed();
        const Command& c = w_.memory.command(first);
        const long waited = c.ended - c.moved;
        outside += waited < kWriteWait * kTick || waited > (kWriteWait + 2) * kTick;
    }
    check_.dec("F5 a write the memory leaves is abandoned once, and tried again", wrong, 0);
    check_.dec("F5 it waits one second for the memory's next move", outside, 0);

    boot_erased();
    const std::size_t first = w_.memory.commands.size();
    w_.memory.plan = [](const Command&, std::size_t) {
        return Fault{Fault::Kind::slow, static_cast<unsigned>(kWriteWait * kTick / 4)};
    };
    w_.change(p, random_set(w_.maps(), p, 60));
    const bool rests = quiet(static_cast<long>(p.record_bytes() + 4) * kWriteWait * kTick / 2);
    w_.memory.plan = nullptr;
    check_.that("F6 a write that moves within each second is not abandoned, however long it takes",
                rests && settled(p) && w_.memory.commands.size() == first + 1 && w_.aborts() == 0);
}

//! D5: a port that changes during each of its writes does not keep another one out.
void RecordsBench::no_starvation() {
    const std::vector<Port> ports = dynamic_ports();
    if (ports.size() < 2) {
        check_.that("D5 a record that changes in each of its writes does not hold another one back", true);
        return;
    }
    boot_erased();
    const Port busy = ports.front();
    const Port other = ports.back();
    const std::size_t first = w_.memory.commands.size();
    w_.change(busy, random_set(w_.maps(), busy, 60));
    w_.change(other, random_set(w_.maps(), other, 60));
    long wrong = 0;
    for (std::size_t n = 0; n < 3; ++n) {
        wrong += !w_.until([&] { return w_.memory.commands.size() > first + n && w_.memory.moved() > 3; },
                           2 * write_deadline());
        const bool own = w_.memory.latest().id == busy.record_id();
        wrong += own != (n != 1);
        if (own) w_.change(busy, random_set(w_.maps(), busy, 60));
        w_.until([&] { return w_.memory.idle(); }, write_deadline());
    }
    wrong += !quiet(4 * write_deadline()) || !settled(busy) || !settled(other);
    check_.dec("D5 a record that changes in each of its writes does not hold another one back", wrong, 0);
}

//! G1 and G2: power cycles at any moment, over what the last one left.
void RecordsBench::power_cycles() {
    long restores = 0;
    long writes = 0;
    const std::vector<Port> ports = dynamic_ports();
    w_.memory.records.clear();
    for (int cycle = 0; cycle < 30; ++cycle) {
        w_.memory.longest_gap = static_cast<unsigned>(rng_() % 3);
        w_.memory.plan = nullptr;
        const Maps reset = random_reset();
        w_.power_up(reset);   //! first, for the cut leaves a torn record
        const Restored expected = Restore(w_.memory.records, reset, std::nullopt, std::nullopt).run();
        restores += wrong_restore(expected, w_.restore());
        w_.memory.plan = [&](const Command&, std::size_t n) {
            return n % 5 == 4 ? Fault{Fault::Kind::error, static_cast<unsigned>(n)} : Fault{};
        };
        std::vector<Port> changed;
        const int changes = 1 + static_cast<int>(rng_() % 12);
        for (int i = 0; i < changes; ++i) {
            const Port& p = ports[rng_() % ports.size()];
            w_.change(p, random_set(w_.maps(), p, static_cast<unsigned>(rng_() % 101)));
            changed.push_back(p);
            w_.run(static_cast<long>(rng_() % (rng_() % 3 == 0 ? 6000 : 300)));
        }
        if (cycle % 3 == 0) {
            w_.run(kWindow * kTick + static_cast<long>(rng_() % (2 * longest_record())));
            continue;   //! the next power-up cuts what is under way
        }
        writes += !quiet(static_cast<long>(4 * ports.size() + 4) * write_deadline());
        for (const Port& p : changed) writes += !settled(p);
    }
    w_.memory.plan = nullptr;
    w_.memory.longest_gap = 0;
    check_.dec("G1 every power cycle restores what the memory holds", restores, 0);
    check_.dec("G2 every changed map is in the memory once the writer rests", writes, 0);
}

//! G3: the power goes between the two bytes in which a new record differs
//! from the one it replaces. The new header and its crc are then in the
//! memory with one old byte behind them, an error every crc16 sees.
void RecordsBench::torn_record() {
    long untorn = 0;
    long applied = 0;
    for (const Port& p : dynamic_ports()) {
        const Set before{{0, 0, 0}};
        const Set after{p.output ? Mapping{0, 1, 1} : Mapping{1, 1, 0}};
        const Bytes old_record = encode(p, before);
        Bytes torn = encode(p, after);
        const std::size_t last = std::mismatch(torn.rbegin(), torn.rend(), old_record.rbegin()).first.base()
                                 - torn.begin() - 1;
        torn[last] = old_record[last];

        boot_erased();
        w_.change(p, before);
        untorn += !quiet(4 * write_deadline()) || !holds_record(p, old_record);
        const std::size_t writes = w_.memory.commands.size();
        w_.change(p, after);
        untorn += !w_.until([&] { return w_.memory.commands.size() > writes && w_.memory.moved() == last; },
                            2 * write_deadline());
        const Maps reset = random_reset();
        w_.power_up(reset);
        untorn += !holds_record(p, torn);
        applied += !w_.restore() || !(w_.maps() == reset) || w_.failed() || w_.validated();
    }
    check_.dec("G3 a power cut between two changed bytes leaves the new record with an old byte", untorn, 0);
    check_.dec("G3 a record torn by a power cut is refused, and its port gets its reset set", applied, 0);
}

void RecordsBench::clock_rules() {
    const Rules& r = w_.rules;
    check_.dec("R1 a reset clears every flag and request at once, and holds the maps", r.reset, 0);
    check_.dec("R2 the walk owns the edit face from its first clock to its last, and only then uses it", r.owner, 0);
    check_.dec("R3 no edit beat while the boot writer sweeps", r.sweep, 0);
    check_.dec("R4 every edit is a well-formed transaction, one beat a step", w_.server.malformed, 0);
    check_.dec("R5 every command names a dynamic port's record at its length, reads in the walk, writes after it, "
               "and stands until its grant",
               r.command + w_.memory.withdrawn, 0);
    check_.dec("R6 a dirty bit rises with each change of its port, and with nothing else", r.raised, 0);
    check_.dec("R7 a dirty bit falls only with the live set in the memory, or its record given up", r.cleared, 0);
}

int RecordsBench::execute() {
    std::printf("== KL_map_records: %u input ports, %u keys; %u output ports, %u stream channels; %zu records ==\n",
                kInPorts, kInKeys, kOutPorts, kOutKeys, dynamic_ports().size());
    no_walk();
    saved_sets();
    erased_memory();
    refused_sets();
    defects();
    defects_beside_good_records();
    broken_reads();
    read_deadlines();
    refused_edits_of_the_walk();
    first_write();
    one_burst();
    waits_for_the_edit();
    another_source();
    no_starvation();
    change_during_write();
    change_around_the_latch();
    failing_writes();
    given_up_beside_a_change();
    write_deadlines();
    power_cycles();
    torn_record();
    clock_rules();
    std::printf("  [i]    %ld clocks\n", w_.now());
    return check_.report();
}

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    RecordsBench bench;
    return bench.execute();
}
