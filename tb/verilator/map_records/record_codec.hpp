// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// The saved record of one Stream Port, and what a restore of a memory full of
// them must do. Both are written from the record's description in the
// module's text, not from its logic: the harness compares the bytes the
// module writes with encode(), and the maps, flags and steps of its restore
// with restore_of().
//
// A record is {magic 0x1722, layout 2, record id, payload length, crc16} and
// the payload, big-endian. The crc is CCITT-FALSE over the header without the
// crc and the payload. The payload is the port's mappings, 8 bytes each, then
// entries of eight 0xFF up to the port's capacity.

#ifndef MAP_RECORDS_RECORD_CODEC_HPP
#define MAP_RECORDS_RECORD_CODEC_HPP

#include <cstdint>
#include <map>
#include <optional>
#include <vector>

#include "shape.hpp"

namespace map_records {

using Bytes = std::vector<uint8_t>;
using Memory = std::map<uint8_t, Bytes>;   //! by record id; a record that is absent is erased

inline uint16_t crc16(const Bytes& bytes) {
    uint16_t crc = 0xFFFF;
    for (std::size_t i = 0; i < bytes.size(); ++i) {
        if (i == 6 || i == 7) continue;   //! the crc's own place
        crc = static_cast<uint16_t>(crc ^ (bytes[i] << 8));
        for (int b = 0; b < 8; ++b)
            crc = static_cast<uint16_t>((crc & 0x8000u) ? (crc << 1) ^ 0x1021u : crc << 1);
    }
    return crc;
}

//! Puts the right crc in a record's header.
inline void seal(Bytes& record) {
    const uint16_t crc = crc16(record);
    record[6] = static_cast<uint8_t>(crc >> 8);
    record[7] = static_cast<uint8_t>(crc);
}

inline void put_entry(Bytes& record, unsigned entry, const Mapping& m) {
    const uint8_t bytes[8] = {0, static_cast<uint8_t>(m.stream), 0, static_cast<uint8_t>(m.channel),
                              0, static_cast<uint8_t>(m.cluster), 0, 0};
    std::copy(std::begin(bytes), std::end(bytes), record.begin() + 8 + 8 * entry);
}

inline Bytes encode(const Port& p, const Set& set) {
    Bytes record(p.record_bytes(), 0xFF);
    const unsigned payload = p.record_bytes() - 8;
    record[0] = 0x17;
    record[1] = 0x22;
    record[2] = 0x02;
    record[3] = p.record_id();
    record[4] = static_cast<uint8_t>(payload >> 8);
    record[5] = static_cast<uint8_t>(payload);
    for (unsigned e = 0; e < set.size(); ++e) put_entry(record, e, set[e]);
    seal(record);
    return record;
}

//! What a restore makes of one record.
struct Decoded {
    bool validated = false;     //! framed, named and crc-clean, whatever its entries say
    std::optional<Set> set{};   //! the port's set, when every entry is one it can hold
};

inline bool in_range(const Port& p, const Mapping& m) {
    return m.channel < 8 && m.cluster < p.clusters() && m.stream < (p.output ? kStreams : 8u);
}

inline Decoded decode(const Port& p, const Bytes& record) {
    Bytes header = encode(p, {});
    header.resize(6);
    if (!std::equal(header.begin(), header.end(), record.begin())) return {};
    if (((record[6] << 8) | record[7]) != crc16(record)) return {};
    Decoded out{true, std::nullopt};
    Maps maps{};
    bool ended = false;
    for (unsigned e = 0; e < p.capacity(); ++e) {
        const auto at = record.begin() + 8 + 8 * e;
        if (std::all_of(at, at + 8, [](uint8_t b) { return b == 0xFF; })) {
            ended = true;
            continue;
        }
        const Mapping m{at[1], at[3], at[5]};
        const bool reserved = at[0] || at[2] || at[4] || at[6] || at[7];
        if (ended || reserved || !in_range(p, m) || !can_add(maps, p, m)) return out;
        write_mapping(maps, p, m, false);
    }
    out.set = set_of(p, maps);
    return out;
}

inline Decoded decode(const Port& p, const Memory& memory) {
    const auto record = memory.find(p.record_id());
    return record == memory.end() ? Decoded{} : decode(p, record->second);
}

//! One step of a restore that is seen at the module's ports.
struct Step {
    enum class Kind { read, add, remove } kind = Kind::read;
    Port port{};
    bool refused = false;   //! the edit ended in an abort
    Set set{};              //! the mappings an accepted edit moved
    bool operator==(const Step& o) const {
        return kind == o.kind && port == o.port && refused == o.refused && set == o.set;
    }
};

//! An edit the datapath refuses for its own reason, a stream format for
//! example: the nth ADD, or the nth REMOVE, of a port.
struct Refusal {
    Port port{};
    bool remove = false;
    unsigned nth = 0;
    bool at_commit = false;   //! refused at the commit, not at the last mapping
};

struct Restored {
    Maps maps{};
    bool failed = false;
    bool validated = false;
    std::vector<Step> steps{};
};

//! The restore of a memory over the reset maps, step by step.
class Restore {
 public:
    Restore(const Memory& memory, const Maps& reset, const std::optional<Refusal>& refusal,
            const std::optional<Port>& unreadable)
        : memory_(memory), reset_(reset), refusal_(refusal), unreadable_(unreadable) {
        out_.maps = reset;
    }

    Restored run() {
        const std::vector<Port> ports = dynamic_ports();
        std::vector<Port> refused;
        for (const Port& p : ports)
            if (!edit(p, set_of(p, reset_), true)) return rolled_back();
        for (const Port& p : ports) {
            out_.steps.push_back({Step::Kind::read, p, false, {}});
            if (unreadable_ && *unreadable_ == p) return rolled_back();
            const Decoded record = decode(p, memory_);
            out_.validated |= record.validated;
            if (!record.set || !edit(p, *record.set, false)) refused.push_back(p);
        }
        for (const Port& p : refused)
            if (!edit(p, set_of(p, reset_), false)) return rolled_back();
        return out_;
    }

 private:
    //! Moves a whole set or nothing; an empty set moves nothing and always succeeds.
    bool edit(const Port& p, const Set& set, bool remove) {
        if (set.empty()) return true;
        const Step::Kind kind = remove ? Step::Kind::remove : Step::Kind::add;
        bool taken = !refused_here(p, remove);
        for (const Mapping& m : set)
            taken = taken && (remove ? holds(out_.maps, p, m) : can_add(out_.maps, p, m));
        out_.steps.push_back({kind, p, !taken, taken ? set : Set{}});
        if (taken)
            for (const Mapping& m : set) write_mapping(out_.maps, p, m, remove);
        return taken;
    }
    bool refused_here(const Port& p, bool remove) {
        if (!refusal_ || !(refusal_->port == p) || refusal_->remove != remove) return false;
        return seen_++ == refusal_->nth;
    }
    Restored rolled_back() {
        out_.maps = reset_;
        out_.failed = true;
        return out_;
    }

    const Memory& memory_;
    const Maps& reset_;
    const std::optional<Refusal>& refusal_;
    const std::optional<Port>& unreadable_;
    unsigned seen_ = 0;
    Restored out_{};
};

}  // namespace map_records

#endif  // MAP_RECORDS_RECORD_CODEC_HPP
