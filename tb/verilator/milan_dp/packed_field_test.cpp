// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// tb/common/packed_field.hpp on a stand-in for the model: each entry of a field and nothing else is
// written, in the field's own port, and an entry that the field does not have is refused. The seam
// bench is built after it. Two builds must not compile: -DPLANT_ENTRY=n, unless n is an entry of
// the mask, and -DPLANT_WORDS=n, unless n is the publication port's number of words.
#include <array>
#include <cstdint>
#include <cstdio>
#include <stdexcept>

#include "../../common/mbx_dp_fields.hpp"

namespace {

using milan::tb::Field;
using Amap = milan::tb::mbx_amap_dp_req_t;
using Ctr = milan::tb::mbx_ctr_dp_req_t;
using Pub = milan::tb::mbx_pub_t;

#ifndef PLANT_WORDS
#define PLANT_WORDS 69
#endif

//! Ports of the datapath as Verilator shows them: 2192 bits in 32-bit words, 39 and 59 bits in one integer.
struct Model {
    std::array<std::uint32_t, PLANT_WORDS> i_ctl_pub{};
    std::uint64_t i_ctl_ctr_req = 0;
    std::uint64_t i_ctl_amap_req = 0;
};

int g_failures = 0;

void check(const char* what, bool held) {
    std::printf("[%s] %s\n", held ? "PASS" : "FAIL", what);
    g_failures += held ? 0 : 1;
}

//! The number of bits the publication port has set.
int bits_set(const Model& model) {
    int count = 0;
    for (std::uint32_t word : model.i_ctl_pub) {
        for (; word != 0; word &= word - 1) {
            ++count;
        }
    }
    return count;
}

//! Whether neither put() nor get() takes an entry, and the port stays as it is.
bool refused(const Field<Pub>& field, int entry) {
    Model model;
    int refusals = 0;
    try {
        milan::tb::put(&model, field, 1, entry);
    } catch (const std::out_of_range&) {
        ++refusals;
    }
    try {
        static_cast<void>(milan::tb::get(&model, field, entry));
    } catch (const std::out_of_range&) {
        ++refusals;
    }
    return refusals == 2 && bits_set(model) == 0;
}

//! Whether every entry of a field takes all its bits, gives them back, and touches no other bit.
bool every_entry(const Field<Pub>& field) {
    bool held = true;
    const std::uint64_t ones = field.width == 64 ? ~std::uint64_t{0} : (std::uint64_t{1} << field.width) - 1;
    for (int entry = 0; entry < field.entries; ++entry) {
        Model model;
        milan::tb::put(&model, field, ~std::uint64_t{0}, entry);
        held = held && milan::tb::get(&model, field, entry) == ones && bits_set(model) == field.width;
    }
    return held;
}

//! Whether a field of each of two types, whose ports are both one 64-bit integer, is in its own port.
bool own_port() {
    Model model;
    milan::tb::put(&model, Ctr::req, 1);
    const bool ctr = model.i_ctl_ctr_req == std::uint64_t{1} << 38 && model.i_ctl_amap_req == 0;
    milan::tb::put(&model, Ctr::req, 0);
    milan::tb::put(&model, Amap::req, 1);
    return ctr && model.i_ctl_amap_req == std::uint64_t{1} << 58 && model.i_ctl_ctr_req == 0;
}

}  // namespace

int main() {
    check("each entry of an array", every_entry(Pub::sid));
    check("a mask, one entry", every_entry(Pub::bound));
    check("a flag, one entry", every_entry(Pub::dom_adopted));
    check("entry 1 of a mask refused", refused(Pub::bound, 1));
    check("the entry after an array's last refused", refused(Pub::sid, Pub::sid.entries));
    check("a negative entry refused", refused(Pub::sid, -1));
    check("each field in the port of its own type", own_port());
#ifdef PLANT_ENTRY
    Model planted;
    milan::tb::put<Pub::bound, PLANT_ENTRY>(&planted, 1);
    check("the constant entry of a mask", milan::tb::get(&planted, Pub::bound) == 1);
#endif
    std::printf("packed_field: %d failure(s)\n", g_failures);
    return g_failures == 0 ? 0 : 1;
}
