// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// The PHY of the split placement's benches (#919, #1268): an IEEE 802.3
// clause 22 peer on the MDIO pins of boot_soc.PhyBoundary at address
// kPhyAddress, 1000BASE-T full duplex negotiated. It launches bit k + 1 on
// MDC's rising edge k (22.3.4) and fails the run on a frame that is not a read
// driven then released or a write driven whole (22.2.4.5). A write at its
// address sets the register (#840's advertisement), register 0's restart and
// reset bits clearing themselves; it renegotiates at once, so its link is the
// bench's alone. It also reads what the firmware publishes: the link-status
// word and its write strobe.
//
// Output lines:
//   PHYF <first> <last> <addr> <reg> an MDIO frame: the cycles its pins left and returned to 0
//   PHYW <cycle> <addr> <reg> <value> a write frame's register and value, as the frame ends
//   PHYP <cycle> <word>             a write to milan_mac_link_status
//   PHYT <high> <low> <period>      MDC's shortest high and low times and period within a frame, in bus cycles
#pragma once
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <stdexcept>

namespace milan::tb {

//! The PHY's address: one past the first, so the boot's probe misses once.
inline constexpr unsigned kPhyAddress = 1u;

// The clause 22 peer on the MDIO pins (fw_service_budget/phy.hpp's, at kPhyAddress, with BMSR's latch).
class Phy {
public:
    //! `dut` is the CPU half's model, any with boot_soc.PhyBoundary's pads.
    template <class Dut>
    void sample(const Dut& dut, std::uint64_t cycle) {
        const unsigned pins = dut.phy_pins;
        if (pins != 0u && previous_ == 0u && bit_ == 0u) start_ = cycle;
        if ((pins & 1u) && !(previous_ & 1u)) {
            if (bit_ > 0u) {
                low_ = std::min(low_, cycle - fall_);
                period_ = std::min(period_, cycle - rose_);
            }
            rose_ = cycle;
            rise(pins, cycle);
        }
        if (!(pins & 1u) && (previous_ & 1u)) {
            high_ = std::min(high_, cycle - rose_);
            fall_ = cycle;
        }
        if (!(pins & 1u) && bit_ == 64u && pins == 0u) {
            std::printf("PHYF %llu %llu %u %u\n", ull(start_), ull(cycle), (command_ >> 5) & 31u, command_ & 31u);
            if ((command_ >> 10) == 5u) written(cycle);
            bit_ = 0;
            command_ = 0;
            data_ = 0;
            reply_ = 1;
        }
        previous_ = pins;
        if (dut.phy_publish) {
            word_ = dut.phy_status;
            std::printf("PHYP %llu %u\n", ull(cycle), word_);
            ++publications_;
        }
    }
    void report() const { std::printf("PHYT %llu %llu %llu\n", ull(high_), ull(low_), ull(period_)); }
    unsigned reply() const { return reply_; }
    unsigned word() const { return word_; }
    unsigned publications() const { return publications_; }
    //! An MDIO frame is on the pins: from their leaving 0 to their return after its last bit.
    bool busy() const { return previous_ != 0u || bit_ != 0u; }
    void latch() { latched_ = true; }
    void link(bool up) { up_ = up; }

private:
    static unsigned long long ull(std::uint64_t value) { return value; }
    void rise(unsigned pins, std::uint64_t cycle) {
        if (bit_ >= 64u) throw std::runtime_error("MDIO frame longer than 64 bit periods");
        if (bit_ < 46u) {
            if (!(pins & 2u)) throw std::runtime_error("MDIO preamble or command not driven");
            if (bit_ < 32u && !(pins & 4u)) throw std::runtime_error("MDIO preamble bit not one");
            if (bit_ >= 32u) command_ = (command_ << 1) | ((pins >> 2) & 1u);
            reply_ = 1;
        } else if ((command_ >> 10) == 5u) {
            if (!(pins & 2u)) throw std::runtime_error("MDIO write's turnaround or data not driven");
            data_ = ((data_ << 1) | ((pins >> 2) & 1u)) & 0x3ffffu;
            reply_ = 1;
        } else {
            if (pins & 2u) throw std::runtime_error("MDIO turnaround or data driven by the STA");
            if ((command_ >> 10) != 6u) throw std::runtime_error("MDIO frame not a clause 22 read or write");
            const bool addressed = ((command_ >> 5) & 31u) == kPhyAddress;
            if (bit_ == 46u) value_ = reg(command_ & 31u, addressed);
            reply_ = bit_ == 46u ? 0u : bit_ == 63u ? 1u : ((value_ >> (62u - bit_)) & 1u);
            if (!addressed) reply_ = 1;
        }
        (void)cycle;
        ++bit_;
    }
    unsigned reg(unsigned r, bool addressed) {
        // PHYSR, the RTL8211E's register 17: the link it resolved, 1000BASE-T full duplex while the link is up (the
        // split poll publishes that resolution, ctrl_plat_phy.h THE RESOLUTION)
        if (r == 17u) return up_ ? 0xac00u : 0u;
        if (r != 1u) return regs_[r];
        const bool latched = latched_ && addressed;
        if (latched) latched_ = false;
        return (up_ && !latched) ? 0x0124u : 0x0120u;
    }
    // A whole write: its turnaround 10, then the register set at the PHY's address.
    void written(std::uint64_t cycle) {
        if ((data_ >> 16) != 2u) throw std::runtime_error("MDIO write's turnaround not 10");
        const unsigned address = (command_ >> 5) & 31u, r = command_ & 31u, value = data_ & 0xffffu;
        std::printf("PHYW %llu %u %u %u\n", ull(cycle), address, r, value);
        if (address == kPhyAddress) regs_[r] = r == 0u ? value & ~0x8200u : value;
    }
    // 1000BASE-T full duplex negotiated: BMCR, PHYID1, the advertisement and the partner's, the 1000BASE-T pair and
    // the extended status, as the release's host test's PHY holds them
    std::array<unsigned, 32> regs_ = [] {
        std::array<unsigned, 32> r{};
        r[0] = 0x1000u;
        r[2] = 0x001cu;
        r[4] = 0x01e1u;
        r[5] = 0x01e1u;
        r[9] = 0x0300u;
        r[10] = 0x0c00u;
        r[15] = 0x3000u;
        return r;
    }();
    unsigned previous_ = 0, bit_ = 0, command_ = 0, reply_ = 1, value_ = 0, word_ = 13u, publications_ = 0, data_ = 0;
    std::uint64_t start_ = 0, rose_ = 0, fall_ = 0;
    std::uint64_t high_ = ~0ull, low_ = ~0ull, period_ = ~0ull;
    bool latched_ = false;
    bool up_ = true;
};

}  // namespace milan::tb
