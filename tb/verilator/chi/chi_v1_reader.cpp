// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// chi_v1_reader.cpp - a host of contract 1.0 (chi_v1_reader.hpp says why).
// Every number comes from contract 1.0's header, never from this tree's.

#include "chi_v1_reader.hpp"

#include "v1/chi_contract.h"

static_assert(CHI_MAJOR == 1u, "v1/chi_contract.h must be contract 1.0's header");

namespace chi_v1 {
namespace {

std::uint32_t field(std::uint32_t word, std::uint32_t lsb, std::uint32_t width) {
    return (word >> lsb) & ((1u << width) - 1u);
}

}  // namespace

bool accepts(std::uint32_t id) {
    return field(id, CHI_ID_MAGIC_LSB, CHI_ID_MAGIC_WIDTH) == CHI_MAGIC
        && field(id, CHI_ID_MAJOR_LSB, CHI_ID_MAJOR_WIDTH) == CHI_MAJOR;
}

std::uint32_t own_id() {
    return (CHI_MAGIC << CHI_ID_MAGIC_LSB) | (CHI_MAJOR << CHI_ID_MAJOR_LSB) | (CHI_MINOR << CHI_ID_MINOR_LSB);
}

std::uint32_t interfaces(std::uint32_t shape) {
    return field(shape, CHI_SHAPE_INTERFACES_LSB, CHI_SHAPE_INTERFACES_WIDTH);
}

}  // namespace chi_v1
