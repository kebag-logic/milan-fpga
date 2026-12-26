// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// Reads every word of milan_csr after a reset. reset_sweep.py builds this
// harness, generates inputs.h for the build, and judges what is printed here,
// one line a word:
//
//   <address> <first read> <second read> <bits an input sets>
//
// The two reads come from two models whose flops start at different random
// values, the second one reset eighteen times. For the last column every input is
// driven for the one clock edge at which the read samples it. A register that
// an event sets on that edge is too late to show in this read, so the column
// holds only the bits that an input feeds directly.
//
// Usage: Vcsr_page [<address>:<edge>]...   the edge, counted from the accepted
// address, at which a read of that word samples its inputs; 1 when not named.

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <random>

#include "../../common/verilator_harness.hpp"
#include "Vmilan_csr.h"
#include "inputs.h"
#include "verilated.h"

namespace {

constexpr uint32_t MAP_BYTES = 0x1000;
constexpr int RESET_CLOCKS = 8;
// After a reset the block writes the 512 defaults into its store, a clock each.
constexpr int STORE_FILL_CLOCKS = 600;
// RST_EPOCH counts the resets: 0x12 differs from the first model's 0x01 in both digits.
constexpr int MANY_RESETS = 18;
constexpr int READ_LIMIT = 1000;
constexpr int PULSES = 16;
constexpr int NO_PULSE = -1;

class Bench {
 public:
    Bench(int seed, int resets) : model_((start_values(seed), "csr")), values_(seed) {
        idle();
        for (int n = 0; n < resets; n++) {
            dut().aresetn = 0;
            clocks(RESET_CLOCKS);
            dut().aresetn = 1;
            clocks(STORE_FILL_CLOCKS);
        }
    }

    // One AXI read; the inputs are driven for the clock edge `pulse` alone.
    uint32_t read(uint32_t address, int pulse = NO_PULSE, bool all_ones = false) {
        dut().s_axi_araddr = address;
        dut().s_axi_arvalid = 1;
        dut().eval();
        wait_for(dut().s_axi_arready, address);
        for (int edge = 0; edge == 0 || !dut().s_axi_rvalid; edge++) {
            if (edge == pulse) {
                drive_inputs(dut(), [&] { return all_ones ? ~uint64_t{0} : values_(); });
            }
            clock();
            idle_inputs();
            dut().s_axi_arvalid = 0;
            dut().eval();
            limit(edge, address);
        }
        const uint32_t word = dut().s_axi_rdata;
        dut().s_axi_rready = 1;
        clock();
        dut().s_axi_rready = 0;
        clock();
        return word;
    }

    // The bits of a word that change with the inputs at the edge it samples them.
    uint32_t set_by_inputs(uint32_t address, int edge) {
        uint32_t moved = 0;
        for (int n = 0; n < PULSES; n++) {
            const uint32_t before = read(address);
            moved |= before ^ read(address, edge, n == 0);
        }
        return moved;
    }

 private:
    static void start_values(int seed) {
        Verilated::randReset(2);
        Verilated::randSeed(seed);
    }

    Vmilan_csr& dut() { return *model_; }

    void clock() {
        dut().aclk = 0;
        dut().eval();
        dut().aclk = 1;
        dut().eval();
    }

    void clocks(int count) {
        for (int n = 0; n < count; n++) {
            clock();
        }
    }

    void idle_inputs() {
        drive_inputs(dut(), [] { return uint64_t{0}; });
    }

    void idle() {
        dut().s_axi_awvalid = 0;
        dut().s_axi_wvalid = 0;
        dut().s_axi_awaddr = 0;
        dut().s_axi_wdata = 0;
        dut().s_axi_wstrb = 0;
        dut().s_axi_bready = 1;
        dut().s_axi_arvalid = 0;
        dut().s_axi_araddr = 0;
        dut().s_axi_rready = 0;
        hold_ready(dut());
        idle_inputs();
    }

    void wait_for(const CData& ready, uint32_t address) {
        for (int n = 0; !ready; n++) {
            clock();
            limit(n, address);
        }
    }

    static void limit(int clocks_waited, uint32_t address) {
        if (clocks_waited > READ_LIMIT) {
            std::fprintf(stderr, "the read of 0x%03x is not answered\n", address);
            std::exit(2);
        }
    }

    milan::tb::Model<Vmilan_csr> model_;
    std::mt19937_64 values_;
};

}  // namespace

int main(int argc, char** argv) {
    std::map<uint32_t, int> edges;
    for (int n = 1; n < argc; n++) {
        unsigned address = 0;
        int edge = 0;
        if (std::sscanf(argv[n], "%x:%d", &address, &edge) != 2) {
            std::fprintf(stderr, "not <address>:<edge>: %s\n", argv[n]);
            return 2;
        }
        edges[address] = edge;
    }
    Bench first(1, 1);
    Bench second(2, MANY_RESETS);
    Bench pulsed(3, 1);
    for (uint32_t address = 0; address < MAP_BYTES; address += 4) {
        const int edge = edges.count(address) != 0 ? edges[address] : 1;
        std::printf("%03x %08x %08x %08x\n", address, first.read(address), second.read(address),
                    pulsed.set_by_inputs(address, edge));
    }
    return 0;
}
