// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// The servo's gain at its silicon tick for the division it is built for (#1192).
//
// 1 ppm of a 1 ms tick is 1 ns. A fine phase step is 1/56 of a VCO period
// (UG472), and the VCO runs at the division times 24.576 MHz:
//   43: 1056.768 MHz, 59.18 steps per ns     44: 1081.344 MHz, 60.56 steps per ns

#include "VKL_mmcm_drp_servo.h"
#include "VKL_mmcm_drp_servo___024root.h"
#include "../../common/verilator_harness.hpp"
#include <cstdio>

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    static_assert(DIVISION_TB == 43 || DIVISION_TB == 44, "no gain is written down for this division");
    constexpr unsigned EXPECTED = DIVISION_TB == 43 ? 59 : 61;
    const milan::tb::Model<VKL_mmcm_drp_servo> model;
    const unsigned gain = model->rootp->KL_mmcm_drp_servo__DOT__GAIN_NUM_P;
    const bool ok = gain == EXPECTED;
    printf("  [%s] [G1] steps per ns, rounded: %u, want %u\n", ok ? " ok " : "FAIL", gain, EXPECTED);
    printf("KL_mmcm_drp_servo gain, division %d: 1 checks, %d failures\n", DIVISION_TB, ok ? 0 : 1);
    return ok ? 0 : 1;
}
