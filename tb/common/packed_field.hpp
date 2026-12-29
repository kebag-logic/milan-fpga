// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// Reads and writes one field of a packed struct port. Verilator shows such a port to C++ as one
// plain vector: an integer up to 64 bits, an array of 32-bit words above. A generated header
// (mbx_dp_fields.hpp) says in which port each field sits and where; put() and get() do the
// shifting, so a bench names a field of the model, and never a port or a bit.
//
//     put(dut, mbx_ctr_dp_req_t::q_word, 32);
//     const auto word = get(dut, mbx_ctr_dp_ans_t::data);
//
// An array has an entry for each sink, a mask has one entry with a bit for each sink:
//
//     put(dut, mbx_pub_t::sid, stream_id, 1);         // sink 1 of an array
//     put(dut, mbx_pub_t::bound, 1u << 1);            // sink 1 in a mask
//     put<mbx_face_t::fmt_in, 1>(dut, format);        // a constant entry
//
// An entry that the field does not have would lie in the field above. A constant one does not
// compile, another one throws std::out_of_range. A model whose port has another size than the
// field's type does not compile: one of the two is older than the contract.
#ifndef PACKED_FIELD_HPP
#define PACKED_FIELD_HPP

#include <cstddef>
#include <cstdint>
#include <stdexcept>
#include <type_traits>

namespace milan::tb {

//! A field of the packed struct Type: its lowest bit, the bits of one entry (at most 64) and its entries.
template <typename Type>
struct Field {
    int lsb;
    int width;
    int entries;
};

namespace detail {

//! The bytes Verilator holds a vector in: 1, 2, 4 or 8, and whole 32-bit words above 64 bits.
constexpr std::size_t bytes_of(int bits) {
    if (bits > 64) {
        return 4u * ((static_cast<std::size_t>(bits) + 31u) / 32u);
    }
    return bits > 32 ? 8u : bits > 16 ? 4u : bits > 8 ? 2u : 1u;
}

//! The model's port of a type.
template <typename Type, typename Dut>
auto& port_of(Dut& dut) {
    auto& port = Type::port(dut);
    static_assert(sizeof(port) == bytes_of(Type::kBits), "packed_field: this port has another size than its type");
    return port;
}

//! The lowest bit of one entry of a field.
template <typename Type>
constexpr int first_bit(const Field<Type>& field, int entry) {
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
template <typename Dut, typename Type>
std::uint64_t get(const Dut* dut, const Field<Type>& field, int entry = 0) {
    const auto& port = detail::port_of<Type>(*dut);
    const int first = detail::first_bit(field, entry);
    std::uint64_t value = 0;
    for (int i = field.width - 1; i >= 0; --i) {
        value = (value << 1) | detail::bit(port, first + i);
    }
    return value;
}

//! Sets a field, or one entry of it; the bits of the value above the field's width are dropped.
template <typename Dut, typename Type>
void put(Dut* dut, const Field<Type>& field, std::uint64_t value, int entry = 0) {
    auto& port = detail::port_of<Type>(*dut);
    const int first = detail::first_bit(field, entry);
    for (int i = 0; i < field.width; ++i) {
        detail::set_bit(port, first + i, (value >> i) & 1u);
    }
}

//! Sets the entry ENTRY of a field; one that the field does not have does not compile.
template <const auto& FIELD, int ENTRY, typename Dut>
void put(Dut* dut, std::uint64_t value) {
    static_assert(ENTRY >= 0 && ENTRY < FIELD.entries, "packed_field: this field has no such entry");
    put(dut, FIELD, value, ENTRY);
}

}  // namespace milan::tb

#endif  // PACKED_FIELD_HPP
