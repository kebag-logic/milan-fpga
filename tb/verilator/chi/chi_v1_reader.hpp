// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// chi_v1_reader.hpp - a host built against contract 1.0 of the control host
// interface (#1096): the identity check and the SHAPE decode such a host
// makes, compiled in chi_v1_reader.cpp against contract 1.0's own header
// (v1/chi_contract.h, the header of sw/chi/chi.yaml at major 1, frozen).
//
// Why it exists. Major 2 widened SHAPE.INTERFACES from 3 bits to 4. A host of
// major 1 that read an image of major 2 would decode 8 interfaces as 0, so
// the version rule makes it refuse the ID first. regs_main.cpp checks that it
// does, against the RTL's own ID, and that it accepts a 1.0 ID.
//
// The two headers define the same macro names, so the 1.0 header is only
// ever included in chi_v1_reader.cpp; this interface names none of them.

#ifndef CHI_V1_READER_HPP
#define CHI_V1_READER_HPP

#include <cstdint>

namespace chi_v1 {

//! Whether a host of contract 1.0 accepts `id` (CHI_ID): its MAGIC and its MAJOR.
bool accepts(std::uint32_t id);

//! The ID an image of contract 1.0 presents: its MAGIC, major 1 and minor 0.
std::uint32_t own_id();

//! SHAPE.INTERFACES as a host of contract 1.0 decodes `shape`: its field's lsb and width.
std::uint32_t interfaces(std::uint32_t shape);

}  // namespace chi_v1

#endif  // CHI_V1_READER_HPP
