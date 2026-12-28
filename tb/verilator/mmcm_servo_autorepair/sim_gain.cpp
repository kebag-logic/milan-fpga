// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// The servo's gain at its silicon tick for the division it is built for (#1192).
//
// 1 ppm of a 1 ms tick is 1 ns. A fine phase step is 1/56 of a VCO period
// (UG472), and the VCO runs at the division times 24.576 MHz:
//   43: 1056.768 MHz, 59.18 steps per ns     44: 1081.344 MHz, 60.56 steps per ns
//
// G1 reads the parameter. G2 and G3 count the steps that leave the servo in one
// tick while a reference 300 ppm off holds the trim at its limit of 200 ppm: 200
// times the gain, later for a slow reference and earlier for a fast one.

#include "VKL_mmcm_drp_servo.h"
#include "VKL_mmcm_drp_servo___024root.h"
#include "../../common/verilator_harness.hpp"
#include "drp_model.h"
#include <cstdint>
#include <cstdio>

namespace {

static_assert(DIVISION_TB == 43 || DIVISION_TB == 44, "no gain is written down for this division");
constexpr int     GAIN             = DIVISION_TB == 43 ? 59 : 61;
constexpr int     TRIM_LIMIT_PPM   = 200;
constexpr int32_t REFERENCE_300PPM = 300 * 512;    // ns in 512 ms
constexpr int     SETTLE_TICKS     = 32;           // 8 windows of 4 ticks; the trim moves 100 ppm in one

// half periods in femtoseconds
constexpr int64_t HALF_CLK   = 10'000'000;         // 50 MHz
constexpr int64_t HALF_PS    = 2'500'000;          // 200 MHz
constexpr int64_t HALF_AUDIO = 20'345'052;         // 24.576 MHz

class GainHarness {
 public:
    explicit GainHarness(VKL_mmcm_drp_servo* model) : dut(model) {}
    int run();

 private:
    void check(const char* what, long got, long want);
    void advance_one_edge();
    void run_until_steps_end();
    long steps_in_one_tick(int32_t reference_ns);

    VKL_mmcm_drp_servo* dut;
    DrpMmcmModel mmcm;
    int64_t next_clk = HALF_CLK;
    int64_t next_ps = HALF_PS;
    int64_t next_audio = HALF_AUDIO;
    int checks = 0;
    int failures = 0;
};

void GainHarness::check(const char* what, long got, long want) {
    checks++;
    failures += got != want;
    printf("  [%s] %s: %ld, want %ld\n", got == want ? " ok " : "FAIL", what, got, want);
}

void GainHarness::advance_one_edge() {
    if (next_clk <= next_ps && next_clk <= next_audio) {
        dut->clk_i ^= 1;
        if (dut->clk_i) dut->ptp_now_i = static_cast<uint64_t>(next_clk / 1'000'000);
        dut->eval();
        if (dut->clk_i) {
            mmcm.dclk_edge(dut->drp_addr_o, dut->drp_en_o, dut->drp_we_o, dut->drp_di_o, dut->mmcm_rst_o);
            dut->drp_do_i = mmcm.dout;
            dut->drp_rdy_i = mmcm.drdy;
        }
        next_clk += HALF_CLK;
    } else if (next_ps <= next_audio) {
        dut->ps_clk_i ^= 1;
        dut->eval();
        if (dut->ps_clk_i) {
            mmcm.psclk_edge(dut->ps_en_o, dut->ps_incdec_o, dut->mmcm_rst_o);
            dut->ps_done_i = mmcm.psdone;
        }
        next_ps += HALF_PS;
    } else {
        dut->clk_audio_i ^= 1;
        dut->eval();
        next_audio += HALF_AUDIO;
    }
}

// the servo sends the steps of one tick as one batch: wait for the end of the next one, 3 ticks at most
void GainHarness::run_until_steps_end() {
    const int64_t limit = next_clk + 3 * 1'000'000'000'000;
    bool was_busy = false;
    while (next_clk < limit) {
        const bool busy = (dut->status_o >> 6) & 1;
        if (was_busy && !busy) return;
        was_busy = busy;
        advance_one_edge();
    }
}

long GainHarness::steps_in_one_tick(int32_t reference_ns) {
    dut->ref_rate_ns_i = reference_ns;
    for (int tick = 0; tick < SETTLE_TICKS; tick++) run_until_steps_end();
    const int64_t before = mmcm.net_steps;
    run_until_steps_end();
    return mmcm.net_steps - before;
}

int GainHarness::run() {
    check("[G1] steps per ns, rounded", dut->rootp->KL_mmcm_drp_servo__DOT__GAIN_NUM_P, GAIN);
    dut->mmcm_locked_i = 1;
    mmcm.regs[DrpMmcmModel::CLKREG2_ADDR] = DrpMmcmModel::MX_FINE_PHASE;   // else no step moves the clock
    for (int edge = 0; edge < 100; edge++) advance_one_edge();
    dut->rst_n = 1;
    dut->ref_rate_valid_i = 1;
    dut->ref_locked_i = 1;
    dut->sel_i = 1;
    check("[G2] steps later in a tick, trim at -200 ppm", steps_in_one_tick(REFERENCE_300PPM), TRIM_LIMIT_PPM * GAIN);
    check("[G3] steps later in a tick, trim at +200 ppm", steps_in_one_tick(-REFERENCE_300PPM), -TRIM_LIMIT_PPM * GAIN);
    printf("KL_mmcm_drp_servo gain, division %d: %d checks, %d failures\n", DIVISION_TB, checks, failures);
    return failures ? 1 : 0;
}

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    const milan::tb::Model<VKL_mmcm_drp_servo> model;
    GainHarness harness(model.get());
    return harness.run();
}
