/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 *
 * The MAC's lower-frame gate, KL_mac_tx_gate.sv (#1118), alone: its contract,
 * at most one lower frame inside the MAC, the position count, its recovery
 * inputs, the timer and the quarantine. Built with -GTO_CYC_P=64 -GCNT_MAX_P=3,
 * so the timeout and the saturation are reachable in a few hundred clocks. "Class A" below is any
 * frame taken with mac_took_lo_i low.
 *
 *   G1  open out of reset
 *   G2  a class A frame taken leaves it open; a lower frame taken closes it,
 *       and its end, through the toggle's synchroniser, opens it again
 *   G3  two class A frames ahead of a lower one: closed until the third end
 *   G4  a class A frame behind the lower one: the lower frame's end opens
 *       the gate while the class A frame is still counted (a lower frame may
 *       start behind class A: it delays none)
 *   G5  an end with nothing counted never wraps the counts: the next lower
 *       frame closes the gate until its own end
 *   G6  THE TIMER NEVER OPENS IT. Closed TO_CYC_P clocks without its end:
 *       to_evt_o pulses once on exactly that clock and stuck_o rises; the
 *       gate stays closed for three timeouts more, and the late end opens it
 *       and drops stuck_o. Its end on the last clock short of the timeout
 *       opens it with no pulse; on the first clock past it, the pulse, then
 *       the opening
 *   G7  frame ends do not restart the timer: class A frames ahead ending
 *       inside TO_CYC_P each, the pulse comes TO_CYC_P clocks after the close,
 *       and the gate stays closed until the lower frame's own end
 *   G8  A FULL RECOVERY (recovery_i, drop_i and forget_i together, the
 *       guard's reset with its eth side): closed on its first clock, on an
 *       open gate too, and on the clock it falls (no fresh grant on either),
 *       and through it; open the clock after, with the counts cleared; a
 *       frame taken inside it is not counted; a timeout on its first clock
 *       raises no pulse; a stuck gate is cleared by it
 *   G9  the count saturates at CNT_MAX_P: more class A frames than that ahead
 *       of a lower one open the gate early, never late
 *   G10 a lower frame taken on the clock an end reaches the count: the end
 *       is the oldest frame's, not counted ahead of it
 *   G11 a class A frame taken on the clock an end reaches the count: the
 *       count stays, so a lower frame taken next waits for the class A
 *       frame's end and then its own, neither one early nor one late
 *   G12 THE CROSSING'S LAG: drop_i two clocks past a full recovery. Closed
 *       on both and the clock after, open the next; a class A frame taken
 *       on either is not counted, so the next lower frame opens the gate
 *       at its own end
 *   G13 THE QUARANTINE, after a sys-only reset (recovery_i, drop_i and
 *       reinit_i, no forget_i): the gate stays closed although its lower
 *       frame ended inside the reset, with stuck_o at once and one to_evt_o
 *       pulse; neither an end nor a second sys-only reset opens it; the next
 *       full recovery does, and the gate then works as before
 *   G14 NO QUARANTINE: forget_i on the reset's second clock only; forget_i
 *       first, then the reset level alone, then its release; a one-clock full
 *       reset; a flushed frame's discard (recovery_i and drop_i, no reinit_i),
 *       inside which an end is counted and past which a lower frame still in
 *       the MAC holds the gate; and a sys-only reset after them is still
 *       quarantined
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
        position_cases();
        timeout_cases();
        recovery_cases();
        count_cases();
        lag_cases();
        quarantine_cases();
        no_quarantine_cases();
        return report();
    }

 private:
    //! G1-G5: the gate tracks the lower frame's position among the MAC's frames
    void position_cases() {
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
    }

    //! G6-G7: the timer pulses once and never reopens the gate; ends never restart it
    void timeout_cases() {
        // G6: the close is the clock after the take; to_evt_o is read after
        // each clock, so the pulse is the TO_CYC_P-th clock of the closure
        to_evts = 0;
        take(1, true);
        run(kToCyc - 2);
        ck("G6 no pulse a clock short of the timeout", to_evts, 0);
        ck("G6 and not stuck", dut->stuck_o, 0);
        run(1);
        ck("G6 the pulse on the timeout's clock", to_evts, 1);
        ck("G6 stuck_o rises", dut->stuck_o, 1);
        ck("G6 the timeout leaves it closed", dut->open_o, 0);
        run(3 * kToCyc);
        ck("G6 closed three timeouts on", dut->open_o, 0);
        ck("G6 one pulse a closure", to_evts, 1);
        frame_end();
        ck("G6 the late end opens it", dut->open_o, 1);
        ck("G6 and drops stuck_o", dut->stuck_o, 0);
        // its end reaching the count on the last clock short of the timeout
        to_evts = 0;
        take(1, true);
        run(kToCyc - 4);
        flip();
        run(3);
        ck("G6 its end on the last clock short of it opens it", dut->open_o, 1);
        ck("G6 with no pulse", to_evts, 0);
        // ...and on the first clock past it
        take(1, true);
        run(kToCyc - 3);
        flip();
        run(2);
        ck("G6 a clock past it: closed", dut->open_o, 0);
        ck("G6 the pulse first", to_evts, 1);
        run(1);
        ck("G6 then its end opens it", dut->open_o, 1);

        to_evts = 0;
        take(3, false);
        take(1, true);
        for (int i = 0; i < 3; i++) {
            run(kToCyc / 3 - kSyncCyc - 2);
            frame_end();
        }
        ck("G7 closed after three ends inside the timeout", dut->open_o, 0);
        run(kToCyc / 3);
        ck("G7 the ends did not restart it: the pulse at the timeout", to_evts, 1);
        ck("G7 and it stays closed", dut->open_o, 0);
        frame_end();
        ck("G7 the lower frame's own end opens it", dut->open_o, 1);
    }

    //! G8: a recovery closes the gate from its first clock and opens it empty the clock after
    void recovery_cases() {
        // G8: recovery rises on an open gate: closed on that clock, the
        // lower lane granted nothing into a MAC being emptied
        full(true);
        dut->eval();
        ck("G8 recovery closes an open gate on its first clock", dut->open_o, 0);
        run(1);
        full(false);
        run(1);
        ck("G8 and it opens the clock after it falls", dut->open_o, 1);
        // G8: recovery rises with a lower frame and two class A frames counted
        take(2, false);
        take(1, true);
        full(true);
        dut->eval();
        ck("G8 closed on recovery's first clock", dut->open_o, 0);
        run(1);
        take(1, true);
        take(1, false);
        frame_end();
        ck("G8 closed through it", dut->open_o, 0);
        full(false);
        dut->eval();
        ck("G8 closed on the clock it falls", dut->open_o, 0);
        run(1);
        ck("G8 open the clock after, the counts cleared", dut->open_o, 1);
        take(1, true);
        frame_end();
        ck("G8 the frames taken inside it are not counted", dut->open_o, 1);
        // a closure reaching its timeout on recovery's first clock
        to_evts = 0;
        take(1, true);
        run(kToCyc - 2);
        full(true);
        run(2);
        full(false);
        run(2);
        ck("G8 a timeout on recovery's first clock raises no pulse", to_evts, 0);
        ck("G8 and leaves it open after", dut->open_o, 1);
        // a stuck gate
        take(1, true);
        run(kToCyc + 4);
        ck("G8 stuck before the recovery", dut->stuck_o, 1);
        full(true);
        run(1);
        full(false);
        run(2);
        ck("G8 a recovery clears a stuck gate", dut->stuck_o, 0);
        ck("G8 and opens it after", dut->open_o, 1);
        frame_end();
        ck("G8 the lost frame's late end leaves it open", dut->open_o, 1);
    }

    //! G9-G11: the bounded count, and a take and an end on the same clock
    void count_cases() {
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

        // G11: class A frame A1 in the MAC; its end reaches the count on the
        // clock A2's last beat is taken; then lower frame L1
        take(1, false);
        flip();
        run(2);
        dut->mac_took_i = 1;
        step();
        dut->mac_took_i = 0;
        run(kSyncCyc);
        take(1, true);
        ck("G11 a lower frame behind a class A frame taken on an end: closed", dut->open_o, 0);
        frame_end();
        ck("G11 the class A frame's end leaves it closed (no count lost)", dut->open_o, 0);
        frame_end();
        ck("G11 its own end opens it (no count gained)", dut->open_o, 1);
    }

    //! G12: the crossing into the MAC stays in reset two clocks past the guard's
    void lag_cases() {
        full(true);
        run(4);
        full(false);
        dut->drop_i = 1;
        dut->eval();
        ck("G12 closed on the crossing's first clock past the reset", dut->open_o, 0);
        dut->mac_took_i = 1;             // a class A frame's last beat, destroyed
        step();
        ck("G12 closed on its second", dut->open_o, 0);
        step();                          // and another
        dut->mac_took_i = 0;
        dut->drop_i = 0;
        dut->eval();
        ck("G12 closed on the clock after it", dut->open_o, 0);
        step();
        ck("G12 open the next", dut->open_o, 1);
        take(1, true);
        frame_end();
        ck("G12 the class A frames it destroyed are not counted", dut->open_o, 1);
    }

    //! G13: after a reset of the sys side alone no end is evidence; only a full recovery opens the gate
    void quarantine_cases() {
        take(1, true);
        to_evts = 0;
        sys_only(true);
        run(8);
        frame_end();
        ck("G13 no pulse inside a sys-only reset", to_evts, 0);
        sys_only(false);
        run(1);
        ck("G13 stuck_o on the clock after it", dut->stuck_o, 1);
        run(2);
        ck("G13 closed after it, though its frame ended inside it", dut->open_o, 0);
        run(3 * kToCyc);
        ck("G13 one pulse", to_evts, 1);
        frame_end();
        ck("G13 an end after it opens nothing", dut->open_o, 0);
        take(1, false);
        frame_end();
        ck("G13 nor does a class A frame's", dut->open_o, 0);
        sys_only(true);
        run(4);
        sys_only(false);
        run(2);
        ck("G13 nor does a second sys-only reset", dut->open_o, 0);
        ck("G13 and it stays stuck", dut->stuck_o, 1);
        full(true);
        run(1);
        full(false);
        run(2);
        ck("G13 the next full recovery clears it", dut->stuck_o, 0);
        ck("G13 and opens it", dut->open_o, 1);
        take(1, true);
        ck("G13 a lower frame then closes it", dut->open_o, 0);
        frame_end();
        ck("G13 and its end opens it", dut->open_o, 1);
    }

    //! G14: a reset with forget_i anywhere inside it, or no reset at all, leaves no quarantine
    void no_quarantine_cases() {
        to_evts = 0;
        sys_only(true);
        run(1);
        full(true);
        run(1);
        sys_only(true);
        run(1);
        sys_only(false);
        run(2);
        ck("G14 forget_i on the reset's second clock: open after it", dut->open_o, 1);
        full(true);
        run(4);
        sys_only(true);
        run(8);
        sys_only(false);
        run(2);
        ck("G14 forget_i first, then the reset level alone: open after it", dut->open_o, 1);
        full(true);
        run(1);
        full(false);
        run(2);
        ck("G14 a one-clock full reset: open after it", dut->open_o, 1);
        take(1, true);
        discard(true);
        run(4);
        frame_end();
        discard(false);
        run(2);
        ck("G14 an end inside a discard is counted: open after it", dut->open_o, 1);
        take(1, true);
        discard(true);
        run(4);
        discard(false);
        run(2);
        ck("G14 a lower frame still in the MAC holds the gate past a discard", dut->open_o, 0);
        frame_end();
        ck("G14 and its end opens it", dut->open_o, 1);
        ck("G14 none of them raises a pulse", to_evts, 0);
        ck("G14 nor stuck_o", dut->stuck_o, 0);
        sys_only(true);
        run(4);
        sys_only(false);
        run(2);
        ck("G14 a sys-only reset after them is still quarantined", dut->open_o, 0);
        full(true);
        run(1);
        full(false);
        run(2);
        ck("G14 and a full recovery opens it", dut->open_o, 1);
    }

    //! the guard's reset with its eth side: every input of the recovery
    void full(bool on) {
        dut->recovery_i = on;
        dut->drop_i = on;
        dut->forget_i = on;
        dut->reinit_i = on;
    }
    //! the sys side alone (LINK_CTRL[1] with the guard off): nothing forgotten
    void sys_only(bool on) {
        full(on);
        dut->forget_i = 0;
    }
    //! a flushed frame's suffix discarded: neither MAC side is in reset
    void discard(bool on) {
        dut->recovery_i = on;
        dut->drop_i = on;
        dut->forget_i = 0;
        dut->reinit_i = 0;
    }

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
        full(false);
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
    //! one flip of the end toggle, no clock
    void flip() {
        tgl = !tgl;
        dut->mac_txend_tgl_i = tgl;
    }
    //! one frame's last octet reaches the PHY: one flip, then the synchroniser
    void frame_end() {
        flip();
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
