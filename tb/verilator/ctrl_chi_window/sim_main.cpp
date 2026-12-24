// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// The testbench of the window simulation (#1097): chi_soc.py's test SoC runs probe.S from reset, and this
// observes it at every rising edge of the bus clock, which the split CPU runs on. It drives the clocks, the
// reset, the idle UART and the idle datapath side of the mailbox, and answers the CSR block's far side: a
// read at offset 0 returns csr_id, any other read csr_pattern | offset, and a write to csr_raise drives the
// CSR block's interrupt with its bit 0. Every line it prints is an observation, which run.py grades:
//
//   COMMIT <cycle> <pc>                                  an instruction committed
//   TRAP <cycle> <interrupt> <cause>                     a trap taken
//   REPORT <cycle> <offset> <data>                       a write to the report slave
//   WIN <cycle> <R|W> <address> <data> <sel> <err> <wait>  a window access answered: a write's data or a
//                                                        read's, and the cycles from its request to its answer
//   CSR <cycle> <R|W> <offset> <data> <sel>              an access on the CSR block's far side
//   MBX <cycle> <R|W> <offset> <data>                    an access KL_mbx's host port answered, by the
//                                                        window or the record mover: its byte offset in
//                                                        the MBX block, a write's data or a read's
//   IRQ <cycle> <level>                                  the mailbox's event changed
//   END <cycle> <DONE|HALT>                              the probe stored its end word to the report word
#include "Vsim.h"
#include "chi_config.hpp"
#include "verilator_harness.hpp"
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <stdexcept>

namespace {

unsigned long long ull(std::uint64_t value) { return value; }

class Bench {
public:
    // Sample the SoC just before a rising edge of the bus clock, and answer the CSR block's far side for it.
    void sample(Vsim& dut) {
        ++cycle_;
        if (commit_valid(dut)) std::printf("COMMIT %llu %08x\n", ull(cycle_), commit_pc(dut));
        if (trap_valid(dut))
            std::printf("TRAP %llu %u %u\n", ull(cycle_), unsigned(trap_interrupt(dut)), trap_cause(dut));
        report(dut);
        window(dut);
        csr(dut);
        mailbox(dut);
        if (dut.chi_irq_line != line_) {
            line_ = dut.chi_irq_line;
            std::printf("IRQ %llu %u\n", ull(cycle_), unsigned(line_));
        }
    }

    bool done() const { return done_; }

private:
    void report(const Vsim& dut) {
        if (!dut.report_valid) return;
        const unsigned offset = (dut.report_adr * 4u) % report_bytes;
        std::printf("REPORT %llu %03x %08x\n", ull(cycle_), offset, dut.report_dat_w);
        if (offset == 0 && (dut.report_dat_w == done_word || dut.report_dat_w == halt_word)) {
            std::printf("END %llu %s\n", ull(cycle_), dut.report_dat_w == done_word ? "DONE" : "HALT");
            done_ = true;
        }
    }

    void window(const Vsim& dut) {
        if (!(dut.win_cyc && dut.win_stb)) return;
        if (!win_open_) {
            win_open_ = true;
            win_at_ = cycle_;
        }
        if (!(dut.win_ack || dut.win_err)) return;
        const std::uint32_t address = dut.win_adr * 4u;
        std::printf("WIN %llu %c %08x %08x %x %u %llu\n", ull(cycle_), dut.win_we ? 'W' : 'R', address,
                    dut.win_we ? dut.win_dat_w : dut.win_dat_r, unsigned(dut.win_sel), unsigned(dut.win_err),
                    ull(cycle_ - win_at_));
        win_open_ = false;
    }

    // KL_mbx takes an access's address and direction with its request, one at a time, and answers it later.
    void mailbox(const Vsim& dut) {
        if (host_req(dut)) {
            mbx_we_ = host_we(dut);
            mbx_addr_ = host_addr(dut);
            mbx_wdata_ = host_wdata(dut);
        }
        if (!host_ack(dut)) return;
        std::printf("MBX %llu %c %05x %08x\n", ull(cycle_), mbx_we_ ? 'W' : 'R', mbx_addr_ * 4u,
                    mbx_we_ ? mbx_wdata_ : host_rdata(dut));
    }

    // One answer per request, the cycle it is presented, and none the cycle after an answer.
    void csr(Vsim& dut) {
        const bool request = dut.csr_cyc && dut.csr_stb && !dut.csr_ack;
        dut.csr_ack = request;
        if (!request) return;
        const std::uint32_t offset = (dut.csr_adr * 4u) % csr_bytes;
        if (dut.csr_we) {
            if (offset == csr_raise) dut.chi_irq_csr = dut.csr_dat_w & 1u;
            std::printf("CSR %llu W %04x %08x %x\n", ull(cycle_), offset, dut.csr_dat_w, unsigned(dut.csr_sel));
            return;
        }
        dut.csr_dat_r = offset == 0 ? csr_id : (csr_pattern | offset);
        std::printf("CSR %llu R %04x %08x %x\n", ull(cycle_), offset, dut.csr_dat_r, unsigned(dut.csr_sel));
    }

    std::uint64_t cycle_ = 0;
    std::uint64_t win_at_ = 0;
    bool win_open_ = false;
    bool line_ = false;
    bool done_ = false;
    bool mbx_we_ = false;
    std::uint32_t mbx_addr_ = 0;
    std::uint32_t mbx_wdata_ = 0;
};

void initialize(Vsim& dut) {
    dut.sys_reset = 1;
    dut.sys_clk = 0;
    dut.milan_clk = 0;
    dut.audio_clk = 0;
    dut.audio_tdm_clk = 0;
    dut.serial_sink_valid = 0;
    dut.serial_source_ready = 1;
    dut.mbx_rx_valid = 0;
    dut.mbx_tx_ready = 1;
    dut.mbx_link_up = 0;
    dut.mbx_gm_change = 0;
    dut.csr_ack = 0;
    dut.chi_irq_csr = 0;
    dut.eval();
}

// The CPU budget harness's clocking: aligned rising edges, the bus at sys_hz and the datapath's clock at
// milan_hz; the split CPU is on the bus clock, so the bench samples at its rising edges.
void simulate(Vsim& dut, Bench& bench) {
    const std::array<std::uint64_t, 2> frequency = {sys_hz, milan_hz};
    std::array<std::uint64_t, 2> edge = {1, 1};
    std::array<std::uint64_t, 2> next{};
    for (unsigned i = 0; i < next.size(); ++i) next[i] = 500000000000ULL / frequency[i];
    while (!Verilated::gotFinish() && !bench.done()) {
        const auto time_ps = *std::min_element(next.begin(), next.end());
        if (time_ps > sim_limit_ps) throw std::runtime_error("simulation exceeded its time limit");
        Verilated::threadContextp()->time(time_ps);
        if (next[0] == time_ps && !dut.sys_clk && !dut.sys_reset) bench.sample(dut);
        for (unsigned i = 0; i < next.size(); ++i) {
            if (next[i] != time_ps) continue;
            if (i == 0) dut.sys_clk = !dut.sys_clk;
            if (i == 1) dut.milan_clk = !dut.milan_clk;
            ++edge[i];
            next[i] = edge[i] * (500000000000ULL / frequency[i])
                + edge[i] * (500000000000ULL % frequency[i]) / frequency[i];
        }
        if (edge[0] > 128) dut.sys_reset = 0;
        dut.eval();
    }
}

}  // namespace

int main(int argc, char** argv) {
    std::setvbuf(stdout, nullptr, _IOFBF, 1 << 20);
    Verilated::commandArgs(argc, argv);
    milan::tb::Checker check{"ctrl_chi_window"};
    try {
        const milan::tb::Model<Vsim> model;
        auto& dut = *model.get();
        initialize(dut);
        Bench bench;
        simulate(dut, bench);
        check.that("the probe stored its end word", bench.done());
    } catch (const std::exception& error) {
        std::fflush(stdout);
        std::fprintf(stderr, "FAIL: %s\n", error.what());
        check.that("simulation completed without boundary failures", false);
    }
    std::fflush(stdout);
    return check.report();
}
