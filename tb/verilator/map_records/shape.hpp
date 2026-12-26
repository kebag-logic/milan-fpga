// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// The leg's shape, from the Makefile, and what follows from it: which Stream
// Ports have a record, how long it is and which mappings a port can hold.
// tb_map_records.sv builds the module's parameters from the same numbers by
// its own code.

#ifndef MAP_RECORDS_SHAPE_HPP
#define MAP_RECORDS_SHAPE_HPP

#include <algorithm>
#include <array>
#include <cstdint>
#include <vector>

#if !defined(STREAMS) || !defined(TALKER_SOURCES) || !defined(MAP_KEYS)
#error "STREAMS, TALKER_SOURCES and MAP_KEYS: the leg's shape, from the Makefile"
#endif
#if !defined(IN_PORTS) || !defined(IN_CLUSTERS) || !defined(IN_STEP) || !defined(IN_MASK)
#error "IN_PORTS, IN_CLUSTERS, IN_STEP and IN_MASK: the leg's input ports, from the Makefile"
#endif
#if !defined(OUT_PORTS) || !defined(OUT_CLUSTERS) || !defined(OUT_STEP) || !defined(OUT_MASK)
#error "OUT_PORTS, OUT_CLUSTERS, OUT_STEP and OUT_MASK: the leg's output ports, from the Makefile"
#endif

namespace map_records {

constexpr unsigned kStreams = STREAMS;
constexpr unsigned kInPorts = IN_PORTS;
constexpr unsigned kOutPorts = OUT_PORTS;
constexpr unsigned kInKeys = MAP_KEYS;
constexpr unsigned kOutKeys = kStreams * 8;
constexpr unsigned kRecords = kInPorts + kOutPorts;

constexpr uint16_t kPortInput = 0x000E;    //! STREAM_PORT_INPUT, IEEE 1722.1-2021 Table 7-1
constexpr uint16_t kPortOutput = 0x000F;   //! STREAM_PORT_OUTPUT

constexpr unsigned in_clusters(unsigned p) { return IN_CLUSTERS - p * IN_STEP; }
constexpr unsigned out_clusters(unsigned p) { return OUT_CLUSTERS + p * OUT_STEP; }
constexpr unsigned in_base(unsigned p) { return p == 0 ? 0 : in_base(p - 1) + in_clusters(p - 1); }
static_assert(in_base(kInPorts) == kInKeys, "the leg's KEYS_N is not its input ports' clusters together");

//! One Stream Port that can be mapped.
struct Port {
    bool output = false;
    unsigned index = 0;
    bool operator==(const Port& o) const { return output == o.output && index == o.index; }
    uint16_t type() const { return output ? kPortOutput : kPortInput; }
    unsigned clusters() const { return output ? out_clusters(index) : in_clusters(index); }
    //! its bit of the dirty register, and its place in a walk
    unsigned record() const { return output ? kInPorts + index : index; }
    uint8_t record_id() const { return static_cast<uint8_t>((output ? 0x70 : 0x60) + index); }
    //! the mappings its record has room for: an output's, one for each
    //! channel of each talker source, or its clusters when they are more
    unsigned capacity() const { return output ? std::max(clusters(), TALKER_SOURCES * 8u) : clusters(); }
    unsigned record_bytes() const { return 8 + 8 * capacity(); }
};

inline bool dynamic(const Port& p) {
    if (p.index >= (p.output ? kOutPorts : kInPorts)) return false;
    return (((p.output ? uint64_t{OUT_MASK} : uint64_t{IN_MASK}) >> p.index) & 1u) != 0;
}

//! Every port whose map is saved, in the order of the records.
inline std::vector<Port> dynamic_ports() {
    std::vector<Port> ports;
    for (unsigned p = 0; p < kInPorts; ++p)
        if (dynamic({false, p})) ports.push_back({false, p});
    for (unsigned p = 0; p < kOutPorts; ++p)
        if (dynamic({true, p})) ports.push_back({true, p});
    return ports;
}

//! One mapping of a port, IEEE 1722.1-2021 7.4.44.2.1; its cluster_channel is always 0.
struct Mapping {
    unsigned stream = 0;
    unsigned channel = 0;
    unsigned cluster = 0;
    bool operator==(const Mapping& o) const {
        return stream == o.stream && channel == o.channel && cluster == o.cluster;
    }
};
using Set = std::vector<Mapping>;

//! One stream channel of the output map.
struct OutKey {
    bool owned = false;
    unsigned port = 0;
    unsigned cluster = 0;
    bool operator==(const OutKey& o) const {
        return owned == o.owned && (!owned || (port == o.port && cluster == o.cluster));
    }
};

//! The live maps, as the datapath's stores hold them.
struct Maps {
    std::array<uint8_t, kInKeys> input{};   //! [cluster key] {valid, other source, stream[2:0], channel[2:0]}
    std::array<OutKey, kOutKeys> output{};  //! [stream * 8 + channel]
    bool operator==(const Maps& o) const { return input == o.input && output == o.output; }
};

constexpr uint8_t input_word(const Mapping& m) {
    return static_cast<uint8_t>(0x80u | (m.stream << 3) | m.channel);
}

//! A port's mappings in GET_AUDIO_MAP order: by cluster, or by stream
//! channel. An input entry fed by another source is not a mapping.
inline Set set_of(const Port& p, const Maps& maps) {
    Set set;
    if (p.output) {
        for (unsigned k = 0; k < kOutKeys; ++k)
            if (maps.output[k].owned && maps.output[k].port == p.index)
                set.push_back({k / 8, k % 8, maps.output[k].cluster});
        return set;
    }
    for (unsigned c = 0; c < p.clusters(); ++c) {
        const uint8_t word = maps.input[in_base(p.index) + c];
        if ((word & 0xC0u) == 0x80u) set.push_back({(word >> 3) & 7u, word & 7u, c});
    }
    return set;
}

//! What one ADD or REMOVE of a mapping leaves in the maps.
inline void write_mapping(Maps& maps, const Port& p, const Mapping& m, bool remove) {
    if (p.output)
        maps.output[m.stream * 8 + m.channel] = remove ? OutKey{} : OutKey{true, p.index, m.cluster};
    else
        maps.input[in_base(p.index) + m.cluster] = remove ? uint8_t{0} : input_word(m);
}

//! Gives a port exactly this set.
inline void replace_set(Maps& maps, const Port& p, const Set& set) {
    for (const Mapping& m : set_of(p, maps)) write_mapping(maps, p, m, true);
    for (const Mapping& m : set) write_mapping(maps, p, m, false);
}

//! Whether the maps can take a mapping: its place is free, or holds it already.
inline bool can_add(const Maps& maps, const Port& p, const Mapping& m) {
    if (m.channel >= 8 || m.cluster >= p.clusters()) return false;
    if (p.output) {
        if (m.stream >= kStreams) return false;
        const OutKey& key = maps.output[m.stream * 8 + m.channel];
        return !key.owned || key == OutKey{true, p.index, m.cluster};
    }
    if (m.stream >= 8) return false;
    const uint8_t word = maps.input[in_base(p.index) + m.cluster];
    return !(word & 0x80u) || word == input_word(m);
}

//! Whether the maps hold a mapping, so that a REMOVE can name it.
inline bool holds(const Maps& maps, const Port& p, const Mapping& m) {
    const Set set = set_of(p, maps);
    return std::find(set.begin(), set.end(), m) != set.end();
}

}  // namespace map_records

#endif  // MAP_RECORDS_SHAPE_HPP
