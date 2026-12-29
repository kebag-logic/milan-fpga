// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// The calls of the traced functions, off the CPU's commits (sim_main.cpp's SPAN lines).
#pragma once
#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>

template <std::size_t n>
class Spans {
public:
    struct Call { bool active; std::uint32_t ret; std::uint64_t sys, cpu; };

    explicit Spans(const std::uint32_t (&entries)[n]) : entries_(entries) {}

    // One commit: its pc, and ra as it holds then. A call starts at its function's entry and ends at the first commit
    // of its return address, ra at the entry. So a function another one's last jump entered ends with that one.
    // returned(s, call) takes each call that ends here, s its function's index.
    template <class Returned>
    void commit(std::uint32_t pc, std::uint32_t ra, std::uint64_t sys, std::uint64_t cpu, Returned&& returned) {
        for (std::size_t s = 0; s < n; ++s) {
            auto& call = calls_[s];
            if (call.active && pc == call.ret) {
                returned(s, call);
                call.active = false;
            }
            if (pc == entries_[s]) {
                lost_ += call.active;
                call = {true, ra, sys, cpu};
            }
        }
    }

    // The calls whose return no commit showed: those their function was entered again in, and those still open.
    std::uint64_t lost() const {
        const auto open = std::count_if(calls_.begin(), calls_.end(), [](const Call& call) { return call.active; });
        return lost_ + static_cast<std::uint64_t>(open);
    }

private:
    const std::uint32_t (&entries_)[n];
    std::array<Call, n> calls_{};
    std::uint64_t lost_ = 0;
};
