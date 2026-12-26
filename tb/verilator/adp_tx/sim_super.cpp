/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 *
 * Lock-supervision harness for adp_tx_arbiter.sv — the 07-29 silicon TX
 * wedge class. Built with -GTO_LOG2_P=7 (128-cycle window) so the watchdog
 * verdicts are reachable in simulation.
 *
 * Cases:
 *   1. no false fire — frames with mid-frame tvalid gaps SHORTER than the
 *      window and ordinary back-pressure complete byte-exact, with zero
 *      abort/stall events
 *   2. source abandons a frame (tvalid drops mid-frame, never returns):
 *      abort_evt_o pulses once, the arbiter closes the frame with ONE
 *      injected zero-data all-keep tlast beat, releases the lock, and the
 *      OTHER source's queued frame then flows byte-exact (the trunk
 *      survives). The ADP driver deasserts tvalid on its accepted beat
 *      (AXIS) — a held tvalid would be re-accepted every cycle and hide
 *      the very release being proven.
 *   3. downstream refusal (m_tready held 0 with a beat presented):
 *      stall_evt_o pulses, NOTHING is released or injected, and when
 *      tready returns the stalled frame completes byte-exact (a stall
 *      verdict must not corrupt a live frame)
 *   4. diag_locked_o tracks the held grant
 *   5. the gate (lo_open_i, #1118): closed at a frame boundary it holds the
 *      lower source's first beat while the higher source's frame passes and
 *      reports no stall; closed mid-frame it never cuts the lower frame in
 *      flight, and holds that source's next frame until it opens again
 *   6. recovery_i (a reset the datapath holds the MAC in): a refused beat
 *      raises no stall for three windows; a source silent in its locked
 *      frame is still closed after one window (one abort), its close beat
 *      parked at a refusing MAC raises no stall either, and once the
 *      recovery ends the beat leaves, the lock frees and the source's next
 *      frame flows whole (DRAIN_ABORT_P = 0: nothing of it is drained)
 * then the strict-priority cases (strict_priority_cases.hpp) on this build,
 * whose higher source is s_adp (HI_SRC_P = 1, the Makefile's SUPER_HI), the
 * opposite of sim_main.cpp's.
 *
 * All source-accept decisions sample the PRE-edge handshake captured inside
 * step() (post-edge tready reads race the legal beat advance — the same
 * trap sim_main.cpp:136 avoids and the first draft of this file hit).
 *
 * Exit 0 = pass, non-zero = fail.
 */

#include "Vadp_tx_arbiter.h"
#include "verilated.h"
#include "../../common/verilator_harness.hpp"
#include "strict_priority_cases.hpp"
#include <cstdio>
#include <cstdint>
#include <vector>

struct Beat { uint64_t data; uint8_t keep; bool last; };

//! Clock edges applied while rst_n is held low.
constexpr int kResetCycles = 3;
//! Mid-frame tvalid gap used by case 1: shorter than the 128-cycle window, so
//! the watchdog must NOT fire.
constexpr int kLegalGapCycles = 100;
//! Case 2: cycles spent waiting for the abort verdict, the injected close beat
//! and the released source's frame. Longer than one window.
constexpr int kAbortWaitCycles = 400;
//! Case 3: cycles spent with m_tready held low and a beat presented. Longer
//! than one window, so the stall verdict is reachable.
constexpr int kRefusalCycles = 300;

namespace {

//! The lock-supervision harness: it owns the Verilated model, the sink, the
//! verdict census and the pre-edge accept flags, so the state every case
//! reads lives with the code that reads it rather than at file scope
//! (Core Guidelines I.2).
class AdpTxLockSupervisionHarness {
 public:
    int run_cases() {
        reset_dut();

        printf("== adp_tx_arbiter lock supervision (TO_LOG2_P=7 -> 128-cycle window) ==\n");

        no_false_fire_on_legal_gaps();
        abandoned_frame_is_closed_and_the_trunk_survives();
        downstream_refusal_is_reported_never_recovered();
        the_gate_holds_a_first_beat_and_never_cuts_a_frame();
        recovery_pauses_the_stall_verdict_only();
        adp_tx_prio::StrictPriorityCases<Vadp_tx_arbiter>(dut, checks, fails).run_all();
        return report();
    }

 private:
    void ck(const char* what, long got, long exp) {
        checks++;
        if (got != exp) { fails++; printf("  [FAIL] %-44s got=%ld exp=%ld\n", what, got, exp); }
        else            printf("  [ ok ] %-44s = %ld\n", what, got);
    }

    void step() {
        dut->clk_i = 0; dut->eval();
        d_acc = dut->s_data_tvalid && dut->s_data_tready;
        a_acc = dut->s_adp_tvalid  && dut->s_adp_tready;
        if (dut->m_tvalid && dut->m_tready) {
            Beat b;
            b.data = dut->m_tdata;
            b.keep = dut->m_tkeep;
            b.last = dut->m_tlast;
            sink.push_back(b);
        }
        dut->clk_i = 1; dut->eval();
        if (dut->abort_evt_o) aborts++;
        if (dut->stall_evt_o) stalls++;
    }
    void run(int n) { for (int i = 0; i < n; i++) step(); }

    // drive one full frame on the data source, honouring tready (pre-edge accept),
    // with an optional tvalid gap of `gap` cycles before beat `gap_at`
    void send_data_frame(uint8_t tag, int len, int gap_at = -1, int gap = 0) {
        for (int b = 0; b < len; b++) {
            if (b == gap_at) {
                dut->s_data_tvalid = 0;
                run(gap);
            }
            dut->s_data_tdata  = (static_cast<uint64_t>(tag) << 56) | static_cast<uint64_t>(b);
            dut->s_data_tkeep  = 0xFF;
            dut->s_data_tlast  = (b == len - 1);
            dut->s_data_tvalid = 1;
            do { step(); } while (!d_acc);
        }
        dut->s_data_tvalid = 0; dut->s_data_tlast = 0;
    }

    void reset_dut() {
        dut->rst_n = 0;
        dut->s_data_tvalid = 0;
        dut->s_adp_tvalid = 0;
        dut->m_tready = 1;
        dut->lo_open_i = 1;
        dut->recovery_i = 0;
        run(kResetCycles);
        dut->rst_n = 1; run(2);
    }

    // ---- case 1: legal gaps + back-pressure never fire the watchdog --------
    void no_false_fire_on_legal_gaps() {
        sink.clear();
        send_data_frame(0xC1, 6, /*gap_at=*/3, /*gap=*/kLegalGapCycles);   // gap < 128 window
        run(4);
        ck("c1: frame delivered whole", static_cast<long>(sink.size()), 6);
        ck("c1: tlast on final beat only",
           (sink.size() == 6 && sink.back().last &&
            !sink[4].last && !sink[0].last) ? 1 : 0, 1);
        ck("c1: no abort fired", aborts, 0);
        ck("c1: no stall fired", stalls, 0);
    }

    // ---- case 2: source abandons mid-frame; trunk must survive -------------
    void abandoned_frame_is_closed_and_the_trunk_survives() {
        sink.clear(); aborts = stalls = 0;
        // present 3 beats of a "5-beat" frame, then go silent forever
        for (int b = 0; b < 3; b++) {
            dut->s_data_tdata  = (static_cast<uint64_t>(0xC2) << 56) | static_cast<uint64_t>(b);
            dut->s_data_tkeep  = 0xFF;
            dut->s_data_tlast  = 0;
            dut->s_data_tvalid = 1;
            do { step(); } while (!d_acc);
        }
        dut->s_data_tvalid = 0;
        // the OTHER source queues ONE single-beat frame behind the held lock;
        // its tvalid drops on the pre-edge accept like a real AXIS source
        dut->s_adp_tdata = (static_cast<uint64_t>(0xA2) << 56);
        dut->s_adp_tkeep = 0xFF;
        dut->s_adp_tlast = 1;
        dut->s_adp_tvalid = 1;
        ck("c2: lock held while abandoned", static_cast<long>(dut->diag_locked_o), 1);
        for (int i = 0; i < kAbortWaitCycles; i++) {
            step();
            if (a_acc) { dut->s_adp_tvalid = 0; dut->s_adp_tlast = 0; }
        }
        ck("c2: abort verdict fired once", aborts, 1);
        ck("c2: no stall verdict", stalls, 0);
        // sink saw: 3 real beats + 1 injected close beat + the adp frame
        ck("c2: closed + released (3+1+1 beats)", static_cast<long>(sink.size()), 5);
        if (sink.size() >= 5) {
            ck("c2: injected beat closes the frame", sink[3].last ? 1 : 0, 1);
            ck("c2: injected beat keep all-set", static_cast<long>(sink[3].keep), 0xFF);
            ck("c2: injected beat data zeroed", sink[3].data == 0 ? 1 : 0, 1);
            ck("c2: adp frame flowed after release",
               ((sink[4].data >> 56) == 0xA2 && sink[4].last) ? 1 : 0, 1);
        } else {
            // the point of the case — losing these checks must fail the run
            fails += 4; checks += 4;
            printf("  [FAIL] c2: sink too short, injected-beat checks forced red\n");
        }
        run(2);
        ck("c2: lock free after service", static_cast<long>(dut->diag_locked_o), 0);
    }

    // ---- case 3: downstream refusal is reported, never "recovered" ---------
    void downstream_refusal_is_reported_never_recovered() {
        sink.clear(); aborts = stalls = 0;
        dut->m_tready = 0;
        dut->s_data_tdata  = (static_cast<uint64_t>(0xC3) << 56);
        dut->s_data_tkeep  = 0xFF;
        dut->s_data_tlast  = 0;
        dut->s_data_tvalid = 1;
        run(kRefusalCycles);                  // > one window, beat presented
        ck("c3: stall verdict fired", stalls >= 1 ? 1 : 0, 1);
        ck("c3: no abort under refusal", aborts, 0);
        ck("c3: nothing accepted while refused", static_cast<long>(sink.size()), 0);
        // accept-locking never locks a frame the downstream refuses outright -
        // the stall verdict above comes from the watchdog's presented-beat arm
        ck("c3: no lock formed under pure refusal", static_cast<long>(dut->diag_locked_o), 0);
        // downstream returns: the SAME frame completes exactly
        dut->m_tready = 1;
        do { step(); } while (!d_acc);
        dut->s_data_tdata = (static_cast<uint64_t>(0xC3) << 56) | 1; dut->s_data_tlast = 1;
        do { step(); } while (!d_acc);
        dut->s_data_tvalid = 0;
        dut->s_data_tlast = 0;
        run(2);
        ck("c3: stalled frame completed whole", static_cast<long>(sink.size()), 2);
        if (sink.size() == 2) {
            ck("c3: frame content intact",
               (sink[0].data == (static_cast<uint64_t>(0xC3) << 56) && !sink[0].last &&
                sink[1].data == ((static_cast<uint64_t>(0xC3) << 56) | 1) && sink[1].last) ? 1 : 0, 1);
        }
        ck("c3: lock free after completion", static_cast<long>(dut->diag_locked_o), 0);
    }

    // ---- case 5: the gate acts on a first beat only (#1118) ----------------
    //! step until the given pre-edge accept flag is seen, at most one watchdog
    //! window and a margin, so a planted gate that stalls a frame fails a
    //! check instead of hanging the run
    void wait_accept(const bool& acc) {
        for (int i = 0; i < kAbortWaitCycles; i++) {
            step();
            if (acc) return;
        }
    }

    void the_gate_holds_a_first_beat_and_never_cuts_a_frame() {
        sink.clear(); aborts = stalls = 0;
        // closed at a boundary: s_data (the lower source here) presents its first beat
        dut->lo_open_i = 0;
        dut->s_data_tdata  = (static_cast<uint64_t>(0xC5) << 56);
        dut->s_data_tkeep  = 0xFF;
        dut->s_data_tlast  = 1;
        dut->s_data_tvalid = 1;
        run(kRefusalCycles);  // longer than one watchdog window
        ck("c5: closed gate holds the lower first beat", static_cast<long>(sink.size()), 0);
        ck("c5: a closed gate is no stall here", stalls, 0);
        // the higher source is never gated
        dut->s_adp_tdata  = (static_cast<uint64_t>(0xA5) << 56);
        dut->s_adp_tkeep  = 0xFF;
        dut->s_adp_tlast  = 1;
        dut->s_adp_tvalid = 1;
        wait_accept(a_acc);
        dut->s_adp_tvalid = 0; dut->s_adp_tlast = 0;
        run(2);
        ck("c5: the higher frame passes a closed gate",
           (sink.size() == 1 && (sink[0].data >> 56) == 0xA5) ? 1 : 0, 1);
        // opened: the held frame leaves
        dut->lo_open_i = 1;
        wait_accept(d_acc);
        dut->s_data_tvalid = 0; dut->s_data_tlast = 0;
        run(2);
        ck("c5: the held frame leaves once open",
           (sink.size() == 2 && (sink[1].data >> 56) == 0xC5) ? 1 : 0, 1);
        // closed mid-frame: the frame in flight completes, the next one waits
        sink.clear();
        for (int b = 0; b < 4; b++) {
            dut->s_data_tdata  = (static_cast<uint64_t>(0xC6) << 56) | static_cast<uint64_t>(b);
            dut->s_data_tlast  = (b == 3);
            dut->s_data_tvalid = 1;
            wait_accept(d_acc);
            if (b == 0) dut->lo_open_i = 0;
        }
        dut->s_data_tdata  = (static_cast<uint64_t>(0xC7) << 56);
        dut->s_data_tlast  = 1;
        run(kLegalGapCycles);
        ck("c5: closing mid-frame never cuts the frame",
           (sink.size() == 4 && sink[3].last && (sink[3].data >> 56) == 0xC6) ? 1 : 0, 1);
        ck("c5: the next lower frame waits for the gate", static_cast<long>(sink.size()), 4);
        dut->lo_open_i = 1;
        wait_accept(d_acc);
        dut->s_data_tvalid = 0; dut->s_data_tlast = 0;
        run(2);
        ck("c5: and leaves once open", static_cast<long>(sink.size()), 5);
        ck("c5: no abort, no stall", aborts + stalls, 0);
    }

    // ---- case 6: under recovery only the abort is timed --------------------
    void recovery_pauses_the_stall_verdict_only() {
        sink.clear(); aborts = stalls = 0;
        // a refused beat under recovery: no verdict at all
        dut->recovery_i = 1;
        dut->m_tready = 0;
        dut->s_data_tdata  = (static_cast<uint64_t>(0xC8) << 56);
        dut->s_data_tkeep  = 0xFF;
        dut->s_data_tlast  = 1;
        dut->s_data_tvalid = 1;
        run(3 * kRefusalCycles);
        ck("c6: a refusal under recovery is no stall", stalls, 0);
        ck("c6: and no abort", aborts, 0);
        dut->recovery_i = 0;
        dut->m_tready = 1;
        wait_accept(d_acc);
        dut->s_data_tvalid = 0; dut->s_data_tlast = 0;
        run(2);
        // a frame torn as the recovery starts: two beats taken, then silence
        sink.clear(); aborts = stalls = 0;
        for (int b = 0; b < 2; b++) {
            dut->s_data_tdata  = (static_cast<uint64_t>(0xC9) << 56) | static_cast<uint64_t>(b);
            dut->s_data_tlast  = 0;
            dut->s_data_tvalid = 1;
            wait_accept(d_acc);
        }
        dut->s_data_tvalid = 0;
        dut->recovery_i = 1;
        dut->m_tready = 0;
        run(kRefusalCycles);
        ck("c6: a source silent in its locked frame is closed under recovery", aborts, 1);
        run(3 * kRefusalCycles);
        ck("c6: its close beat parked at a refusing MAC is no stall", stalls, 0);
        ck("c6: one abort", aborts, 1);
        dut->recovery_i = 0;
        dut->m_tready = 1;
        run(2);
        ck("c6: the close beat leaves once the recovery ends",
           (sink.size() == 3 && sink[2].last && sink[2].data == 0) ? 1 : 0, 1);
        ck("c6: the lock frees", static_cast<long>(dut->diag_locked_o), 0);
        // the same source's next frame, whole: nothing of it is drained
        sink.clear();
        send_data_frame(0xCA, 3);
        run(2);
        ck("c6: the source's next frame flows whole",
           (sink.size() == 3 && (sink[0].data >> 56) == 0xCA && sink[2].last) ? 1 : 0, 1);
        ck("c6: no stall", stalls, 0);
    }

    int report() {
        printf("--------------------------------------------------------------\n");
        printf("checks: %ld   failures: %ld\n", checks, fails);
        printf("RESULT: %s\n", fails ? "FAIL" : "PASS");
        return fails ? 1 : 0;
    }

    const milan::tb::Model<Vadp_tx_arbiter> model;
    Vadp_tx_arbiter* dut = model.get();

    long checks = 0;
    long fails = 0;

    std::vector<Beat> sink;     // accepted output beats
    long aborts = 0;
    long stalls = 0;
    bool d_acc = false;  // pre-edge data-source accept, last step
    bool a_acc = false;  // pre-edge adp-source accept, last step
};

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    AdpTxLockSupervisionHarness harness;
    return harness.run_cases();
}
