// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// tb/common/packed_field.hpp on the publication port: each entry of a field and nothing else is
// written, and an entry that the field does not have is refused. The seam bench is built after it.
// With -DPLANT_ENTRY=n it must not compile, unless n is an entry of the mask.
#include <array>
#include <cstdint>
#include <cstdio>
#include <stdexcept>

#include "../../common/mbx_dp_fields.hpp"

namespace {

using milan::tb::Field;
using Pub = milan::tb::mbx_pub_t;

//! mbx_pub_t as Verilator shows it: 2192 bits in 32-bit words.
using Port = std::array<std::uint32_t, 69>;

int g_failures = 0;

void check(const char* what, bool held) {
    std::printf("[%s] %s\n", held ? "PASS" : "FAIL", what);
    g_failures += held ? 0 : 1;
}

//! The number of bits a port has set.
int bits_set(const Port& port) {
    int count = 0;
    for (std::uint32_t word : port) {
        for (; word != 0; word &= word - 1) {
            ++count;
        }
    }
    return count;
}

//! Whether neither put() nor get() takes an entry, and the port stays as it is.
bool refused(const Field& field, int entry) {
    Port port{};
    int refusals = 0;
    try {
        milan::tb::put(port, field, 1, entry);
    } catch (const std::out_of_range&) {
        ++refusals;
    }
    try {
        static_cast<void>(milan::tb::get(port, field, entry));
    } catch (const std::out_of_range&) {
        ++refusals;
    }
    return refusals == 2 && bits_set(port) == 0;
}

//! Whether every entry of a field takes all its bits, gives them back, and touches no other bit.
bool every_entry(const Field& field) {
    bool held = true;
    const std::uint64_t ones = field.width == 64 ? ~std::uint64_t{0} : (std::uint64_t{1} << field.width) - 1;
    for (int entry = 0; entry < field.entries; ++entry) {
        Port port{};
        milan::tb::put(port, field, ~std::uint64_t{0}, entry);
        held = held && milan::tb::get(port, field, entry) == ones && bits_set(port) == field.width;
    }
    return held;
}

}  // namespace

int main() {
    check("each entry of an array", every_entry(Pub::sid));
    check("a mask, one entry", every_entry(Pub::bound));
    check("a flag, one entry", every_entry(Pub::dom_adopted));
    check("entry 1 of a mask refused", refused(Pub::bound, 1));
    check("the entry after an array's last refused", refused(Pub::sid, Pub::sid.entries));
    check("a negative entry refused", refused(Pub::sid, -1));
#ifdef PLANT_ENTRY
    Port planted{};
    milan::tb::put<Pub::bound, PLANT_ENTRY>(planted, 1);
    check("the constant entry of a mask", milan::tb::get(planted, Pub::bound) == 1);
#endif
    std::printf("packed_field: %d failure(s)\n", g_failures);
    return g_failures == 0 ? 0 : 1;
}
