// SPDX-License-Identifier: CERN-OHL-W-2.0
#include "Vswitch_pads.h"
#include <algorithm>
#include <cstdio>
#include <vector>
#include "../../common/verilator_harness.hpp"

// The producer pauses after eight words of a longer frame. After recovery
// it supplies the rest, then eight complete frames back-to-back.
static bool transition(bool initial_mii, unsigned pause_ns, unsigned expected_aborts) {
    const milan::tb::Model<Vswitch_pads> model;
    auto& mac = *model;
    unsigned accepted = 0, frames = 0, idle = 0, shortest_gap = ~0u;
    std::vector<unsigned> symbols;
    bool payload_ok = true;
    const unsigned start = initial_mii ? 43000000 : 1000;
    unsigned aborts = 0;
    for (unsigned ns = 0; ns < start + std::max(42800000u, pause_ns + 150000u); ns += 2) {
        mac.speed = (ns < start + 4000 ? initial_mii : !initial_mii) ? 1 : 2;
        const unsigned period = mac.mii ? 40 : 8;
        mac.sys_rst = mac.dp_rst = mac.eth_phy_rst = ns < 500;
        mac.dp_tvalid = ns >= start && (accepted < 8 || (ns >= start + pause_ns && accepted < 88));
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
        if (ns % 20 == 10 && mac.abort_evt) ++aborts;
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
    std::printf("pause %u ns, aborts %u/%u, good %u/8, in flight %u/0\n",
                pause_ns, aborts, expected_aborts, mac.good_count, mac.in_flight);
    return aborts == expected_aborts && mac.good_count == 8 && mac.in_flight == 0 &&
           accepted == 88 && frames == 8 && payload_ok && shortest_gap >= required_gap;
}

int main() {
    const bool short_pause = transition(false, 50000, 0);
    // A pause shorter than the watchdog window (2^17 clocks, 2.62 ms) spans
    // the switch's recovery and is not aborted.
    const bool within = transition(false, 2400000, 0);
    // A silence longer than the window is timed through the recovery and
    // closed inside it (#1137): its close beat and the resumed suffix are
    // dropped, and the eight frames after it leave whole.
    const bool down = transition(false, 3100000, 1);
    const bool up = transition(true, 3100000, 1);
    const bool aborted = transition(false, 48000000, 1);
    return short_pause && within && down && up && aborted ? 0 : 1;
}
