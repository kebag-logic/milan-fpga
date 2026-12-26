// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// Reads every word of milan_csr after a reset. reset_sweep.py builds this
// harness, generates inputs.h for the build, and judges what is printed here,
// one line a word:
//
//   <address> <first read> <second read> <bits an input sets at edge 0> ... <at edge 4>
//
// The two reads come from two models whose flops start at different random
// values, the second one reset many times. For the last columns every input is
// driven for one clock edge of the read, counted from the accepted address.

#include <cstdint>
#include <cstdio>
#include <cstdlib>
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
// RST_EPOCH counts the resets: 0xFE differs from the first model's 0x01 in every bit.
constexpr int MANY_RESETS = 0xFE;
constexpr int READ_LIMIT = 1000;
constexpr int PULSES = 16;
constexpr int EDGES = 5;
constexpr int NO_PULSE = -1;

class Bench {
 public:
    Bench(int seed, int resets) : model_((start_values(seed), "csr")), values_(seed) {
        idle();
        for (int n = 0; n < resets; n++) {
            dut().aresetn = 0;
            ticks(RESET_CLOCKS);
            dut().aresetn = 1;
            ticks(STORE_FILL_CLOCKS);
        }
    }

    // One AXI read; the inputs are driven for the clock edge `pulse` alone.
    uint32_t read(uint32_t address, int pulse = NO_PULSE, bool all_ones = false) {
        dut().s_axi_araddr = address;
        dut().s_axi_arvalid = 1;
        dut().eval();
        wait_for(dut().s_axi_arready, address);
        for (edges_ = 0; edges_ == 0 || !dut().s_axi_rvalid; edges_++) {
            if (edges_ == pulse) {
                drive_inputs(dut(), [&] { return all_ones ? ~uint64_t{0} : values_(); });
            }
            tick();
            idle_inputs();
            dut().s_axi_arvalid = 0;
            dut().eval();
            limit(edges_, address);
        }
        const uint32_t word = dut().s_axi_rdata;
        dut().s_axi_rready = 1;
        tick();
        dut().s_axi_rready = 0;
        tick();
        return word;
    }

    // The bits of a word that change with the inputs at one edge of its read.
    uint32_t set_by_inputs(uint32_t address, int edge) {
        uint32_t moved = 0;
        for (int n = 0; n < PULSES; n++) {
            const uint32_t before = read(address);
            if (edge >= edges_) {
                break;  // the read is over before this edge
            }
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

    void tick() {
        dut().aclk = 0;
        dut().eval();
        dut().aclk = 1;
        dut().eval();
    }

    void ticks(int count) {
        for (int n = 0; n < count; n++) {
            tick();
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
            tick();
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
    int edges_ = 0;  // the clock edges that the last read took
};

}  // namespace

int main() {
    Bench first(1, 1);
    Bench second(2, MANY_RESETS);
    Bench pulsed(3, 1);
    for (uint32_t address = 0; address < MAP_BYTES; address += 4) {
        std::printf("%03x %08x %08x", address, first.read(address), second.read(address));
        for (int edge = 0; edge < EDGES; edge++) {
            std::printf(" %08x", pulsed.set_by_inputs(address, edge));
        }
        std::printf("\n");
    }
    return 0;
}
