/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 *
 * The MAC's lower-frame gate, KL_mac_tx_gate.sv (#1118), alone: the
 * position count and the rules that make it fail open. Built with
 * -GTO_CYC_P=64 -GCNT_MAX_P=3, so the timeout and the saturation are
 * reachable in a few hundred clocks. "Class A" below is any frame taken with
 * mac_took_lo_i low.
 *
 *   G1  open out of reset
 *   G2  a class A frame taken leaves it open; a lower frame taken closes it,
 *       and its end, through the toggle's synchroniser, opens it again
 *   G3  two class A frames ahead of a lower one: closed until the third end
 *   G4  a class A frame behind the lower one: the lower frame's end opens
 *       the gate while the class A frame is still counted
 *   G5  an end with nothing counted never wraps the counts: the next lower
 *       frame closes the gate until its own end
 *   G6  closed for TO_CYC_P clocks: both counts are cleared, the gate opens,
 *       to_evt_o pulses once; a late end then leaves it open, and the next
 *       lower frame opens it at its own end
 *   G7  frame ends do not restart the timeout: class A frames ahead ending
 *       inside TO_CYC_P each, the lower frame's end past it, open at the
 *       timeout
 *   G8  a flush clears the counts
 *   G9  the count saturates at CNT_MAX_P: more class A frames than that ahead
 *       of a lower one open the gate early, never late
 *   G10 a lower frame taken on the clock an end reaches the count: the end
 *       is the oldest frame's, not counted ahead of it
 *
 * Exit 0 = pass, non-zero = fail.
 */

#include "VKL_mac_tx_gate.h"
#include "verilated.h"
#include "../../common/verilator_harness.hpp"
#include <cstdio>

namespace {

//! the build's -GTO_CYC_P and -GCNT_MAX_P (Makefile, gate-build)
constexpr int kToCyc = 64;
constexpr int kCntMax = 3;
//! clocks from a toggle flip to the count: the three synchroniser stages
//! and the count's own register
constexpr int kSyncCyc = 4;

class MacTxGateHarness {
 public:
    int run_cases() {
        printf("== KL_mac_tx_gate (TO_CYC_P=%d, CNT_MAX_P=%d) ==\n", kToCyc, kCntMax);
        reset();
        ck("G1 open out of reset", dut->open_o, 1);

        take(1, false);
        ck("G2 a class A frame taken leaves it open", dut->open_o, 1);
        frame_end();
        take(1, true);
        ck("G2 a lower frame taken closes the gate", dut->open_o, 0);
        frame_end();
        ck("G2 its end opens it", dut->open_o, 1);

        take(2, false);
        take(1, true);
        frame_end();
        frame_end();
        ck("G3 closed while the two class A frames end", dut->open_o, 0);
        frame_end();
        ck("G3 open at the lower frame's end", dut->open_o, 1);

        take(1, true);
        take(1, false);
        frame_end();
        ck("G4 open at the lower end, class A still counted", dut->open_o, 1);
        frame_end();

        frame_end();
        ck("G5 an end with nothing counted leaves it open", dut->open_o, 1);
        take(1, true);
        ck("G5 the next lower frame closes the gate (no wrap)", dut->open_o, 0);
        frame_end();
        ck("G5 and its end opens it", dut->open_o, 1);

        take(1, true);
        to_evts = 0;
        run(kToCyc - kSyncCyc);
        ck("G6 still closed short of the timeout", dut->open_o, 0);
        run(2 * kSyncCyc + 2);
        ck("G6 the timeout opens it", dut->open_o, 1);
        ck("G6 to_evt_o pulsed once", to_evts, 1);
        frame_end();
        ck("G6 a late end leaves it open", dut->open_o, 1);
        take(1, true);
        ck("G6 the next lower frame closes it", dut->open_o, 0);
        frame_end();
        ck("G6 and opens it at its own end", dut->open_o, 1);

        to_evts = 0;
        take(3, false);
        take(1, true);
        for (int i = 0; i < 3; i++) {
            run(kToCyc / 3 - kSyncCyc - 2);
            frame_end();
        }
        ck("G7 closed after three ends inside the timeout", dut->open_o, 0);
        run(kToCyc / 3);
        ck("G7 the ends did not restart it: open at the timeout", dut->open_o, 1);
        ck("G7 to_evt_o pulsed once", to_evts, 1);

        take(2, false);
        take(1, true);
        dut->mac_flush_i = 1;
        run(1);
        dut->mac_flush_i = 0;
        run(1);
        ck("G8 a flush clears the counts", dut->open_o, 1);
        take(1, true);
        frame_end();
        ck("G8 the next lower frame ends with nothing ahead", dut->open_o, 1);

        take(kCntMax + 2, false);
        take(1, true);
        for (int i = 0; i < kCntMax; i++) frame_end();
        ck("G9 closed one end short of CNT_MAX_P + 1", dut->open_o, 0);
        frame_end();
        ck("G9 open after CNT_MAX_P + 1 ends, early", dut->open_o, 1);
        frame_end();
        frame_end();
        frame_end();

        take(1, false);
        tgl = !tgl;
        dut->mac_txend_tgl_i = tgl;
        run(2);
        dut->mac_took_i = 1;
        dut->mac_took_lo_i = 1;
        step();
        dut->mac_took_i = 0;
        dut->mac_took_lo_i = 0;
        run(kSyncCyc);
        ck("G10 a lower frame taken with an end: closed", dut->open_o, 0);
        frame_end();
        ck("G10 its own end, the next, opens it", dut->open_o, 1);
        return report();
    }

 private:
    void ck(const char* what, long got, long exp) {
        checks++;
        if (got != exp) { fails++; printf("  [FAIL] %-50s got=%ld exp=%ld\n", what, got, exp); }
        else            printf("  [ ok ] %-50s = %ld\n", what, got);
    }
    void step() {
        dut->clk_i = 0; dut->eval();
        dut->clk_i = 1; dut->eval();
        if (dut->to_evt_o) to_evts++;
    }
    void run(int n) { for (int i = 0; i < n; i++) step(); }
    void reset() {
        dut->rst_n = 0;
        dut->mac_took_i = 0;
        dut->mac_took_lo_i = 0;
        dut->mac_txend_tgl_i = 0;
        dut->mac_flush_i = 0;
        run(3);
        dut->rst_n = 1;
        run(kSyncCyc);
    }
    //! the MAC port admits n frames' last beats, one a clock, lower or not
    void take(int n, bool lower) {
        for (int i = 0; i < n; i++) {
            dut->mac_took_i = 1;
            dut->mac_took_lo_i = lower;
            step();
        }
        dut->mac_took_i = 0;
        dut->mac_took_lo_i = 0;
        step();
    }
    //! one frame's last octet reaches the PHY: one flip, then the synchroniser
    void frame_end() {
        tgl = !tgl;
        dut->mac_txend_tgl_i = tgl;
        run(kSyncCyc);
    }
    int report() {
        printf("--------------------------------------------------------------\n");
        printf("checks: %ld   failures: %ld\n", checks, fails);
        printf("RESULT: %s\n", fails ? "FAIL" : "PASS");
        return fails ? 1 : 0;
    }

    const milan::tb::Model<VKL_mac_tx_gate> model;
    VKL_mac_tx_gate* dut = model.get();
    long checks = 0;
    long fails = 0;
    long to_evts = 0;
    bool tgl = false;
};

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    MacTxGateHarness harness;
    return harness.run_cases();
}
