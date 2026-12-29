// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// spans.hpp on commits read from the standard input, a pc and ra each: every call that returned, by its function's
// letter and its first and last commit's number, then the calls lost (selftest_proof.py).
#include "spans.hpp"
#include <iostream>

namespace {
constexpr std::uint32_t entries[] = {0x200u, 0x20cu};
}

int main() {
    Spans<2> spans{entries};
    std::uint32_t pc = 0, ra = 0;
    std::uint64_t at = 0;
    for (; std::cin >> std::hex >> pc >> ra; ++at)
        spans.commit(pc, ra, at, at, [at](std::size_t s, const Spans<2>::Call& call) {
            std::cout << "AB"[s] << std::dec << call.cpu << '-' << at << ' ';
        });
    std::cout << "lost " << std::dec << spans.lost() << '\n';
}
