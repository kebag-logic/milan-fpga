// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// Reads and writes one field of a packed struct port. Verilator shows such a port to C++ as one
// plain vector: an integer up to 64 bits, an array of 32-bit words above. A generated header
// (mbx_dp_fields.hpp) says where each field sits; put() and get() do the shifting, so a bench
// names a field and never a bit.
//
//     put(dut->i_ctl_ctr_req, mbx_ctr_dp_req_t::q_word, 32);
//     const auto word = get(dut->o_ctl_ctr_ans, mbx_ctr_dp_ans_t::data);
//
// An array has an entry for each sink, a mask has one entry with a bit for each sink:
//
//     put(dut->i_ctl_pub, mbx_pub_t::sid, stream_id, 1);        // sink 1 of an array
//     put(dut->i_ctl_pub, mbx_pub_t::bound, 1u << 1);           // sink 1 in a mask
//     put<mbx_face_t::fmt_in, 1>(dut->i_ctl_face, format);      // a constant entry
//
// An entry that the field does not have would lie in the field above. A constant one does not
// compile, another one throws std::out_of_range.
#ifndef PACKED_FIELD_HPP
#define PACKED_FIELD_HPP

#include <cstdint>
#include <stdexcept>
#include <type_traits>

namespace milan::tb {

//! A field of a packed struct: its lowest bit, the bits of one entry (at most 64) and its entries.
struct Field {
    int lsb;
    int width;
    int entries;
};

namespace detail {

//! The lowest bit of one entry of a field.
constexpr int first_bit(const Field& field, int entry) {
    if (entry < 0 || entry >= field.entries) {
        throw std::out_of_range("packed_field: this field has no such entry");
    }
    return field.lsb + entry * field.width;
}

//! One bit of a port, by its number.
template <typename Port>
bool bit(const Port& port, int n) {
    if constexpr (std::is_integral_v<Port>) {
        return (static_cast<std::uint64_t>(port) >> n) & 1u;
    } else {
        return (port[n / 32] >> (n % 32)) & 1u;
    }
}

template <typename Port>
void set_bit(Port& port, int n, bool value) {
    if constexpr (std::is_integral_v<Port>) {
        const std::uint64_t mask = std::uint64_t{1} << n;
        port = static_cast<Port>(value ? (port | mask) : (port & ~mask));
    } else {
        const std::uint32_t mask = std::uint32_t{1} << (n % 32);
        port[n / 32] = value ? (port[n / 32] | mask) : (port[n / 32] & ~mask);
    }
}

}  // namespace detail

//! The value of a field, or of one entry of it.
template <typename Port>
std::uint64_t get(const Port& port, const Field& field, int entry = 0) {
    const int first = detail::first_bit(field, entry);
    std::uint64_t value = 0;
    for (int i = field.width - 1; i >= 0; --i) {
        value = (value << 1) | detail::bit(port, first + i);
    }
    return value;
}

//! Sets a field, or one entry of it; the bits of the value above the field's width are dropped.
template <typename Port>
void put(Port& port, const Field& field, std::uint64_t value, int entry = 0) {
    const int first = detail::first_bit(field, entry);
    for (int i = 0; i < field.width; ++i) {
        detail::set_bit(port, first + i, (value >> i) & 1u);
    }
}

//! Sets the entry ENTRY of a field; one that the field does not have does not compile.
template <const Field& FIELD, int ENTRY, typename Port>
void put(Port& port, std::uint64_t value) {
    static_assert(ENTRY >= 0 && ENTRY < FIELD.entries, "packed_field: this field has no such entry");
    put(port, FIELD, value, ENTRY);
}

}  // namespace milan::tb

#endif  // PACKED_FIELD_HPP
