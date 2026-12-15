// SPDX-License-Identifier: CERN-OHL-W-2.0
#include "Vmac_tx_chain_gmii_mii.h"
#include <cstdio>
#include <vector>
#include "../../common/verilator_harness.hpp"

// The producer pauses after eight words of a longer frame. After recovery
// it supplies the rest, then eight complete frames back-to-back.
static bool transition(bool initial_mii) {
    const milan::tb::Model<Vmac_tx_chain_gmii_mii> model;
    auto& mac = *model;
    unsigned accepted = 0, frames = 0, idle = 0, shortest_gap = ~0u;
    std::vector<unsigned> symbols;
    bool payload_ok = true;
    for (unsigned ns = 0; ns < 240000; ++ns) {
        mac.mii = ns < 20000 ? initial_mii : !initial_mii;
        const unsigned period = mac.mii ? 40 : 8;
        mac.sys_rst = mac.dp_rst = mac.eth_phy_rst = ns < 500;
        mac.reinit = ns >= 5000 && ns < 65000;
        mac.eth_rst = ns >= 5000 && ns < 45000;
        mac.mode_rst = mac.eth_rst;
        mac.mode_reinit = mac.reinit;
        mac.loopback = 0;
        mac.dp_tvalid = ns >= 1000 && (accepted < 8 || (ns >= 66000 && accepted < 88));
        mac.dp_tlast = accepted == 23 || (accepted >= 24 && accepted % 8 == 7);
        mac.dp_tkeep = 255;
        const unsigned byte = accepted < 24 ? 0x80 : (accepted - 24) / 8;
        mac.dp_tdata = 0x0101010101010101ULL * byte;
        mac.eval();
        const bool fire = ns % 20 == 10 && mac.dp_tvalid && mac.dp_tready;
        mac.dp_clk = ns % 20 >= 10;
        mac.sys_clk = ns % 10 >= 5;
        mac.eth_tx_clk = mac.eth_rx_clk = ns % period >= period / 2;
        mac.eval();
        if (fire) ++accepted;
        if (ns % period != period / 2) continue;
        if (mac.gmii_tx_en) {
            if (symbols.empty() && frames && idle < shortest_gap) shortest_gap = idle;
            idle = 0;
            symbols.push_back(mac.gmii_tx_data);
        } else {
            if (!symbols.empty()) {
                const unsigned clocks_per_byte = mac.mii ? 2 : 1;
                payload_ok &= symbols.size() == (8 + 64 + 4) * clocks_per_byte;
                for (unsigned i = 8; i < 72 && (i + 1) * clocks_per_byte <= symbols.size(); ++i) {
                    const unsigned data = mac.mii ? symbols[2 * i] | (symbols[2 * i + 1] << 4) : symbols[i];
                    payload_ok &= data == frames;
                }
                ++frames;
                symbols.clear();
            }
            ++idle;
        }
    }
    const unsigned required_gap = initial_mii ? 12 : 24;
    std::printf("%s: accepted %u/88 beats, saw %u/8 intact frames, minimum gap %u (require %u clocks)\n",
                initial_mii ? "100 -> 1000" : "1000 -> 100", accepted, frames, shortest_gap, required_gap);
    return accepted == 88 && frames == 8 && payload_ok && shortest_gap >= required_gap;
}

int main() {
    const bool down = transition(false);
    const bool up = transition(true);
    return down && up ? 0 : 1;
}
