// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_mmcm_drp_servo unit harness against the behavioral MMCME2 model
// (mmcm_model.h: DRDY latency, 12-PSCLK PSDONE, step physics 16.9 ps =
// 1/(56*F_VCO) at the silicon VCO 1056.7568 MHz).
//
// Cases:
//   U0  deselected (sel_i 0) -> ZERO DRP and ZERO PS activity
//   U1  activation         -> DRP read-VERIFY only (2 reads, 0 writes)
//   U2  lock from +100 ppm -> LOCKED, effective clock within 3 ppm of talker
//   U3  bounded step       -> per-window trim delta <= SLEW_MAX, PS protocol clean
//   U4  step response      -> talker step re-locks per the PI constants
//   U5  holdover           -> CRF unlock freezes trim, keeps the held rate
//   U6  lock from -100 ppm (fresh engage, opposite sign)
//   U7  auto_repair OFF    -> mismatch flagged, 0 writes, still locks
//   U8  auto_repair ON     -> XAPP888 sequence: PS quiesced, RST held around
//       power+RMW writes, reserved bits preserved, relock waited
//   U9  ps_invert knob     -> locks vs inverted-polarity MMCM; control never locks
//   U10 local ptp step     -> stepped ptp_now windows DISCARDED (trim held,
//       stays LOCKED), one step or a sustained storm of them; each step is
//       counted as its sample is staged, which only the PHC step guard
//       does (#539)
//   U11 implausible rate   -> the 1024 ppm guard discards; the 4th in a row
//       re-bases the window one tick late; trim and LOCKED hold
//   U12 discard bookkeeping -> a PHC step restarts the guard's streak; a
//       step with no window open is not counted; the MCSRV_STAT[15:10]
//       tally saturates at 63 and IDLE clears it
//   U13 invalid CRF rate -> trim and lock held; valid rate resumes PI
//   U16 a switch between two followed sources with sel_i held (#629 W2):
//       the reference reads unlocked for ONE cycle, so the servo passes
//       HOLDOVER with the trim and integrator kept into ACQUIRE with its
//       lock count cleared, then LOCKED on the new reference
//
// Sim-compressed servo params (-G): 125 us tick, 4 ms window; the ns/512ms
// CSR unit scale is preserved by NORM_SHIFT so ref_rate_ns_i uses REAL units.

#include "VKL_mmcm_drp_servo.h"
#include "verilated.h"
#include "../../common/verilator_harness.hpp"
#include "mmcm_model.h"
#include <cstdio>
#include <cstdint>
#include <cmath>
#include <limits>
#include <vector>

namespace {

//! The whole unit harness in one object: the Verilated model, the behavioral
//! MMCM it is wired to, the check counters and the femtosecond clock wheel -
//! all of which used to be this file's mutable file scope (I.2) - with one
//! member function per case (F.3).
class MmcmServoUnitHarness {
 public:
    //! What `main` used to be: bring the DUT up, run every case in order,
    //! print the tally.
    int run() {
        configure_model_and_release_reset();
        prove_inert_while_deselected();
        prove_activation_read_verifies_only();
        prove_lock_from_plus_100ppm_with_bounded_step();
        prove_step_response_relocks();
        prove_holdover_freezes_trim();
        prove_switch_with_the_select_held();
        prove_fresh_lock_from_minus_100ppm();
        prove_mismatch_is_informative_with_repair_off();
        prove_auto_repair_runs_the_safe_sequence();
        prove_ps_invert_knob_matches_an_inverted_mmcm();
        prove_local_ptp_step_windows_are_discarded();
        prove_implausible_windows_meet_the_guard();
        prove_step_restarts_the_guard_streak();
        prove_slew_restarts_the_guard_streak();
        prove_step_with_no_window_open_is_not_counted();
        prove_invalid_remote_sample_holds_the_loop();
        prove_tally_saturates_and_idle_clears_it();
        prove_slew_reset_and_saturation();
        return report();
    }

 private:
    void ck(const char* w, long got, long exp) {
        checks++;
        if (got != exp) { fails++; printf("  [FAIL] %-52s got=%ld exp=%ld\n", w, got, exp); }
        else            printf("  [ ok ] %-52s = %ld\n", w, got);
    }
    void ckr(const char* w, double got, double lo, double hi) {
        checks++;
        if (got < lo || got > hi) { fails++; printf("  [FAIL] %-52s got=%.3f exp=[%.3f,%.3f]\n", w, got, lo, hi); }
        else            printf("  [ ok ] %-52s = %.3f\n", w, got);
    }
    void ckin(const char* w, long got, long lo, long hi) {
        checks++;
        if (got < lo || got > hi) { fails++; printf("  [FAIL] %-52s got=%ld exp=[%ld,%ld]\n", w, got, lo, hi); }
        else            printf("  [ ok ] %-52s = %ld\n", w, got);
    }

    int state() const  { return static_cast<int>(dut->status_o & 7); }
    int16_t trim() const { return static_cast<int16_t>(dut->status_o >> 16); }
    int disc_cnt() const { return static_cast<int>((dut->status_o >> 10) & 0x3F); }

    void tick_one() {
        if (next_i <= next_p && next_i <= next_a) {
            t_fs = next_i; next_i += HALF_I;
            dut->clk_i ^= 1;
            if (dut->clk_i) {
                dut->ptp_now_i = static_cast<uint64_t>(t_fs / 1e6 + ptp_step_ns);
                clk_rises++;
            }
            dut->eval();
            if (dut->clk_i) {   // registered model side of the DRP/reset
                mm.dclk_edge(dut->drp_addr_o, dut->drp_en_o, dut->drp_we_o,
                             dut->drp_di_o, dut->mmcm_rst_o);
                dut->drp_do_i      = mm.dout;
                dut->drp_rdy_i     = mm.drdy;
                dut->mmcm_locked_i = mm.locked;
            }
        } else if (next_p <= next_a) {
            t_fs = next_p; next_p += HALF_P;
            dut->ps_clk_i ^= 1;
            dut->eval();
            if (dut->ps_clk_i) {
                mm.psclk_edge(dut->ps_en_o, dut->ps_incdec_o, dut->mmcm_rst_o);
                dut->ps_done_i = mm.psdone;
            }
        } else {
            t_fs = next_a;
            base_a += HALF_A0;
            next_a = base_a + mm.audio_adj_fs;    // PS steps shift every edge
            if (next_a <= t_fs) next_a = t_fs + 1e3;
            dut->clk_audio_i ^= 1;
            dut->eval();
        }
    }
    void run_ms(double ms) {
        double te = t_fs + ms * 1e12;
        while (t_fs < te) tick_one();
    }
    //! Advance through the next clk_i rising edge: the edge that stages
    //! whatever ptp_step_ns now holds.
    void clk_rise() {
        const long r0 = clk_rises;
        while (clk_rises == r0) tick_one();
    }
    //! clk_i edges from a PHC step until the tally counts it, the edge that
    //! stages the stepped sample being the first; 0 if not within `limit`.
    //! The PHC step guard counts on the 2nd: its verdict rides with that
    //! sample. The 1024 ppm guard can count no sooner than the 6th: a window
    //! boundary must snapshot the stepped sample, and its verdict is four
    //! micro-sequence cycles after that boundary.
    long edges_until_counted(int disc0, long limit) {
        for (long e = 1; e <= limit; e++) {
            clk_rise();
            if (disc_cnt() != disc0) return e;
        }
        return 0;
    }
    //! Run up to `ms`, noting the time of every discard the tally counts;
    //! stop early once `at_fs` holds `stop_at` of them.
    void run_noting_discards(double ms, size_t stop_at, std::vector<double>& at_fs) {
        const double te = t_fs + ms * 1e12;
        int seen = disc_cnt();
        while (t_fs < te && at_fs.size() < stop_at) {
            tick_one();
            const int now = disc_cnt();
            for (; seen < now; seen++) at_fs.push_back(t_fs);
            seen = now;
        }
    }
    //! Whole ticks from discard `i` to discard `i + 1` (-1 if `i + 1` was not
    //! counted). A tick is TICK_CYC_P = 3072 audio cycles, 125 us; the trim
    //! moves it by 2e-4 at most, so a 33-tick gap reads 33.
    static long ticks_after(const std::vector<double>& at_fs, size_t i) {
        if (i + 1 >= at_fs.size()) return -1;
        return llround((at_fs[i + 1] - at_fs[i]) / TICK_FS);
    }
    static void print_gaps(const std::vector<double>& at_fs) {
        printf("  info: %zu discards, ticks between them:", at_fs.size());
        for (size_t i = 0; i + 1 < at_fs.size(); i++) printf(" %ld", ticks_after(at_fs, i));
        printf("\n");
    }
    static int32_t rate_for_ppm(double ppm) {   // KL_crf_rx rate_o for a talker offset
        return static_cast<int32_t>(llround(512e6 * (1.0 / (1.0 + ppm * 1e-6) - 1.0)));
    }
    // effective audio clock offset vs nominal, measured from the model physics
    double eff_ppm_meas(double ms) {
        double a0 = mm.audio_adj_fs;
        double t0 = t_fs;
        run_ms(ms);
        return BASE_PPM - 1e6 * (mm.audio_adj_fs - a0) / (t_fs - t0);
    }

    void configure_model_and_release_reset() {
        // expected CLKOUT0 config in the model (matches the servo defaults)
        mm.regs[0x08] = 0x1556;
        mm.regs[0x09] = 0x0180;

        dut->rst_n = 0; dut->sel_i = 0; dut->ref_locked_i = 0;
        dut->ref_rate_valid_i = 1; // synthetic rate input is valid
        dut->phc_slew_active_i = 0;
        //! the select is one bit since #629 (sel_i): the index-to-source
        //! decode moved to milan_datapath's media_clk_resolve, which reads
        //! the generated per-index table and is graded at the root
        dut->ref_rate_ns_i = 0; dut->auto_repair_i = 0; dut->ps_invert_i = 0;
        dut->mmcm_locked_i = 1;
        run_ms(0.01);
        dut->rst_n = 1;
    }

    void prove_inert_while_deselected() {
        printf("[U0] deselected (sel_i = 0): fully inert\n");
        run_ms(10);
        ck("[U0] state IDLE", state(), 0);
        ck("[U0] zero DRP accesses", mm.drp_reads + mm.drp_writes, 0);
        ck("[U0] zero PS operations", mm.ps_ops, 0);
        ck("[U0] trim 0", trim(), 0);
    }

    void prove_activation_read_verifies_only() {
        printf("[U1] activation: DRP read-verify only\n");
        dut->sel_i = 1; dut->ref_locked_i = 1;
        dut->ref_rate_ns_i = rate_for_ppm(+100.0);      // talker +100 ppm
        run_ms(1);
        ck("[U1] verify reads = 2", mm.drp_reads, 2);
        ck("[U1] verify writes = 0", mm.drp_writes, 0);
        ck("[U1] verified flag", (dut->status_o >> 3) & 1, 1);
        ck("[U1] no mismatch", (dut->status_o >> 4) & 1, 0);
    }

    void prove_lock_from_plus_100ppm_with_bounded_step() {
        printf("[U2] lock from +100 ppm talker\n");
        // track per-window trim slew while acquiring (U3 evidence)
        int16_t tprev = trim();
        long max_dtrim = 0;
        double tmark = t_fs;
        long guard = 0;
        while (state() != 4 && guard < 200) {   // LOCKED
            run_ms(1);
            if (t_fs - tmark >= 4e12) {         // once per 4 ms window
                long d = labs(static_cast<long>(trim()) - static_cast<long>(tprev));
                if (d > max_dtrim) max_dtrim = d;
                tprev = trim(); tmark = t_fs;
            }
            guard++;
        }
        ck("[U2] reached LOCKED", state(), 4);
        double eff = eff_ppm_meas(20.0);
        ckr("[U2] effective clock ppm ~ talker (+100)", eff, 97.0, 103.0);
        ckr("[U2] trim readout ~ +110.6 ppm (x16)", trim(), 1600.0, 1950.0);
        printf("[U3] bounded step + PS protocol\n");
        ck("[U3] per-window trim step <= SLEW (100 ppm x16)", max_dtrim <= 1600 + 64, 1);
        ck("[U3] no PSEN while shift in flight", mm.ps_viol, 0);
        ck("[U3] no PS during DRP reset", mm.ps_during_drp_rst, 0);
    }

    void prove_step_response_relocks() {
        printf("[U4] step response: talker +100 -> +80 ppm\n");
        dut->ref_rate_ns_i = rate_for_ppm(+80.0);
        long guard = 0;
        run_ms(8);                               // leave the settled point
        while (state() != 4 && guard < 100) { run_ms(1); guard++; }
        ck("[U4] re-locked after step", state(), 4);
        ck("[U4] re-lock within PI budget (<48 ms = 12 windows)", guard < 48, 1);
        double eff = eff_ppm_meas(20.0);
        ckr("[U4] effective clock ppm ~ talker (+80)", eff, 77.0, 83.0);
    }

    void prove_holdover_freezes_trim() {
        printf("[U5] holdover on CRF unlock\n");
        dut->ref_locked_i = 0;
        run_ms(6);
        ck("[U5] state HOLDOVER", state(), 5);
        int16_t t0 = trim();
        double eff = eff_ppm_meas(20.0);
        ck("[U5] trim frozen across holdover", trim(), t0);
        ckr("[U5] held rate ~ last talker (+80)", eff, 76.0, 84.0);
        dut->ref_locked_i = 1;
        long guard = 0;
        while (state() != 4 && guard < 100) { run_ms(1); guard++; }
        ck("[U5] relock after CRF returns", state(), 4);
    }

    //! one clk_i rising edge, however many other events precede it
    void clk_edge() {
        const long r0 = clk_rises;
        while (clk_rises == r0) tick_one();
    }

    //! #629 decision D3 = W2: a switch between two followed sources keeps
    //! sel_i high, and the datapath presents the reference unlocked for one
    //! cycle on the change. A switch through IDLE (W1) would clear the trim
    //! and the integrator, stepping the audio clock to the bare plan.
    void prove_switch_with_the_select_held() {
        printf("[U16] reference switch with the select held (W2)\n");
        ck("[U16] LOCKED on the first reference", state(), 4);
        const int16_t t0 = trim();
        ck("[U16] the held trim is not the bare plan", t0 != 0 ? 1 : 0, 1);
        dut->ref_locked_i = 0;                 // the one-cycle presentation
        dut->ref_rate_ns_i = rate_for_ppm(+70.0);
        clk_edge();
        ck("[U16] the switch passes HOLDOVER", state(), 5);
        dut->ref_locked_i = 1;                 // the new reference, locked
        clk_edge();
        ck("[U16] ...into ACQUIRE", state(), 3);
        ck("[U16] the integrator is kept through the switch (trim unchanged)", trim(), t0);
        long guard = 0;
        while (state() != 4 && guard < 100) { run_ms(1); guard++; }
        ck("[U16] LOCKED on the new reference", state(), 4);
        ck("[U16] the lock count restarted: no LOCKED before four windows",
           guard >= 4 * 4 ? 1 : 0, 1);
        const double eff = eff_ppm_meas(20.0);
        ckr("[U16] effective clock ppm ~ the new talker (+70)", eff, 67.0, 73.0);
        dut->ref_rate_ns_i = rate_for_ppm(+80.0);
        guard = 0;
        run_ms(8);
        while (state() != 4 && guard < 100) { run_ms(1); guard++; }
        ck("[U16] back on the +80 ppm talker for the cases after", state(), 4);
    }

    void prove_fresh_lock_from_minus_100ppm() {
        printf("[U6] deselect + fresh lock from -100 ppm\n");
        dut->sel_i = 0;
        run_ms(3);
        ck("[U6] back to IDLE", state(), 0);
        ck("[U6] trim 0 in IDLE", trim(), 0);
        long ops0 = mm.ps_ops;
        run_ms(5);
        ck("[U6] PS silent in IDLE", mm.ps_ops - ops0, 0);
        dut->ref_rate_ns_i = rate_for_ppm(-100.0);
        dut->sel_i = 1;
        long guard = 0;
        while (state() != 4 && guard < 200) { run_ms(1); guard++; }
        ck("[U6] locked from -100 ppm", state(), 4);
        double eff = eff_ppm_meas(20.0);
        ckr("[U6] effective clock ppm ~ talker (-100)", eff, -103.0, -97.0);
        ckr("[U6] trim ~ -89.4 ppm (x16)", trim(), -1600.0, -1250.0);
    }

    void prove_mismatch_is_informative_with_repair_off() {
        printf("[U7] config mismatch, auto_repair OFF: informative only\n");
        dut->sel_i = 0; run_ms(3);
        mm.regs[0x08] = 0x1234;                  // corrupt HIGH/LOW cone
        long w0 = mm.drp_writes;
        dut->sel_i = 1;
        run_ms(2);
        ck("[U7] mismatch flagged", (dut->status_o >> 4) & 1, 1);
        ck("[U7] verified NOT set", (dut->status_o >> 3) & 1, 0);
        ck("[U7] zero DRP writes", mm.drp_writes - w0, 0);
        long guard = 0;
        while (state() != 4 && guard < 200) { run_ms(1); guard++; }
        ck("[U7] PS servo still locks on the live config", state(), 4);
    }

    void prove_auto_repair_runs_the_safe_sequence() {
        printf("[U8] auto_repair ON: full XAPP888 safe sequence\n");
        dut->sel_i = 0; run_ms(3);
        // corrupt the fields AND set bits that the RMW must preserve: the
        // RESERVED ones (ClkReg1 [12], ClkReg2 [15] - XAPP888 Tables 1/2)
        // and MX = 01, without which the repaired clock cannot be steered
        mm.regs[0x08] = 0x1234;
        mm.regs[0x09] = 0x0140 | 0x8000;
        mm.regs[0x28] = 0x0000;
        long w0 = mm.drp_writes;
        long ops0 = mm.ps_ops;
        dut->auto_repair_i = 1;
        dut->sel_i = 1;
        long guard = 0;
        while (state() != 3 && state() != 4 && guard < 400) { run_ms(1); guard++; }
        ck("[U8] repair completed (ACQUIRE/LOCKED)", state() == 3 || state() == 4, 1);
        ck("[U8] power reg written 0xFFFF (XAPP888 T14)", mm.regs[0x28], 0xFFFF);
        ck("[U8] ClkReg1 repaired, RESERVED[12] preserved", mm.regs[0x08], 0x1556);
        ck("[U8] ClkReg2 repaired, RESERVED[15] and MX preserved", mm.regs[0x09], 0x0180 | 0x8000);
        ck("[U8] writes under reset only (safe seq)", mm.writes_wo_rst, 0);
        ck("[U8] no PS during reconfiguration", mm.ps_during_drp_rst, 0);
        ck("[U8] mmcm reset released", dut->mmcm_rst_o, 0);
        ck("[U8] relock seen (LOCKED synced)", (dut->status_o >> 5) & 1, 1);
        (void)w0; (void)ops0;
        while (state() != 4 && guard < 600) { run_ms(1); guard++; }
        ck("[U8] locks after repair", state(), 4);
    }

    // ---------------------------------------------------------------- //
    // U9: ps_invert knob (MCSRV_CTRL 0x8FC[0]) - with an MMCM whose fine-
    //     PS polarity is OPPOSITE the UG472 reading (the 2026-07-23 mf51
    //     silicon: rails 25x worse under the servo), setting the knob
    //     restores convergence. Symmetric-proof: model.invert ^ knob.
    // ---------------------------------------------------------------- //
    void prove_ps_invert_knob_matches_an_inverted_mmcm() {
        printf("[U9] ps_invert knob vs an inverted-polarity MMCM\n");
        dut->sel_i = 0; run_ms(3);
        ck("[U9] back to IDLE", state(), 0);
        mm.invert = true;
        dut->ps_invert_i = 1;
        dut->sel_i = 1;
        int guard = 0;
        while (state() != 4 && guard < 900) { run_ms(1); guard++; }
        ck("[U9] locks with knob vs inverted MMCM", state(), 4);
        // control: knob off against the inverted model must NOT relock
        dut->sel_i = 0; run_ms(3);
        dut->ps_invert_i = 0;
        dut->sel_i = 1;
        guard = 0;
        while (state() != 4 && guard < 300) { run_ms(1); guard++; }
        ck("[U9] control: wrong polarity never locks", state() == 4 ? 1 : 0, 0);
        mm.invert = false; dut->ps_invert_i = 0;
    }

    // ---------------------------------------------------------------- //
    // U10: local-clock (ptp_now) step robustness - 2026-07-23 silicon:
    //      a GM reboot made the active gPTP plane step/slew the PHC hard; ONE
    //      window measured against the stepped span wound the PI integ
    //      straight to the -200 ppm output clamp (trim 0xF380 = -3200)
    //      and it STAYED railed (state ACQUIRE) until an IDLE bounce +
    //      owner restart. ref_rate_ns_i stayed healthy (+6.7 ppm) the whole
    //      time - so step ONLY the TB ptp timeline, leave ref_rate_ns_i on
    //      the old (still-true) talker rate.
    //      Guard = discard any window with |ew| > 1<<19 (1024 ppm) like
    //      a win_skip window; 4 consecutive discards resync win_start.
    //      PRE-GUARD RTL (recorded before the fix, base b4b450f): the
    //      +50 ms step alone kicked trim 1519 -> 2059 (|d|=540 vs <=48
    //      allowed) and dropped state to 3 (ACQUIRE); the slew storm
    //      railed trim 1539 -> 3200 = the 200 ppm output clamp (the
    //      silicon signature, sign per step direction) in state 3.
    //      3 checks failed; all green with the guard.
    //      Since #539 every one of these JUMPS is the PHC step guard's: the
    //      window is abandoned on the cycle the stepped sample is staged,
    //      before the 1024 ppm guard sees it, so this leg proves the step
    //      guard rides out a sustained storm (each step abandons the window
    //      it lands in). At this compressed scale the 1024 ppm guard would
    //      catch every one of these windows too, so trim, LOCKED and the
    //      count cannot tell the two guards apart. What only the step guard
    //      does is count a step two clk_i edges after it lands; the 1024 ppm
    //      guard counts it at the window's close, six edges on at the
    //      soonest. So the step and each storm step must be counted within
    //      three edges, and the storm counts once per step.
    //      U11 is the 1024 ppm guard's own arm; sim_phc_step.cpp proves the
    //      step guard at the silicon window scale.
    //      The step check reads an ENVELOPE, not one sample: locked at +80
    //      ppm this bench's trim already cycles 1499..1579 window to window
    //      (the +-2-clk tick sampling jitter x128 NORM_SHIFT), so one sample
    //      three windows on lands wherever that cycle's phase puts it, and
    //      the re-base a step causes moves the phase. Every window after the
    //      step must sit inside the pre-step envelope +-48.
    // ---------------------------------------------------------------- //
    //! the locked trim's range over `ms`, sampled every 1 ms (a window is 4),
    //! noting each discard's time in `disc_at` when one is given
    void trim_range(double ms, int& lo, int& hi, std::vector<double>* disc_at = nullptr) {
        lo = hi = trim();
        for (double t = 0; t < ms; t += 1.0) {
            if (disc_at) run_noting_discards(1.0, std::numeric_limits<size_t>::max(), *disc_at);
            else         run_ms(1);
            if (trim() < lo) lo = trim();
            if (trim() > hi) hi = trim();
        }
    }

    void prove_local_ptp_step_windows_are_discarded() {
        printf("[U10] local ptp step: bad window discarded, no rail-out\n");
        dut->sel_i = 0; run_ms(3);
        ck("[U10] back to IDLE", state(), 0);
        dut->ref_rate_ns_i = rate_for_ppm(+80.0);
        dut->sel_i = 1;
        long guard = 0;
        while (state() != 4 && guard < 300) { run_ms(1); guard++; }
        ck("[U10] locked before the step", state(), 4);
        run_ms(4);                           // settle well inside LOCKED
        int env_lo = 0;
        int env_hi = 0;
        trim_range(16.0, env_lo, env_hi);    // 4 windows: the locked envelope
        const int disc0 = disc_cnt();
        ptp_step_ns += 50e6;                 // gPTP-owner STEP: +50 ms, once
        ckin("[U10] step counted as it lands (edges; guard: >= 6)",
             edges_until_counted(disc0, 64), 1, 3);
        int lo = 0;
        int hi = 0;
        trim_range(12.0, lo, hi);            // 3 windows on the new timeline
        printf("  info: locked trim envelope [%d, %d], after the step [%d, %d] state=%d\n",
               env_lo, env_hi, lo, hi, state());
        ck("[U10] trim held across the step (3 win inside envelope +-48)",
           lo >= env_lo - 48 && hi <= env_hi + 48, 1);
        ck("[U10] the step counted once", disc_cnt() - disc0, 1);
        run_ms(28);                          // 10 windows total since step
        ck("[U10] still LOCKED 10 windows after the step", state(), 4);
        // sustained slew storm: every window implausible for 6 windows
        // (the servo must ride it out - silicon railed to trim -3200 in
        // state ACQUIRE here and never came back)
        int16_t t1 = trim();
        const int disc1 = disc_cnt();
        long landed = 0;
        for (int i = 0; i < 6; i++) {
            ptp_step_ns += 8e6;
            const long e = edges_until_counted(disc_cnt(), 64);
            if (e >= 1 && e <= 3) landed++;
            run_ms(4);
        }
        printf("  info: trim pre-storm=%d in-storm=%d state=%d\n",
               t1, trim(), state());
        ck("[U10] storm: every step counted as it lands (<= 3 edges)", landed, 6);
        ck("[U10] storm: one discard per step", disc_cnt() - disc1, 6);
        ck("[U10] still LOCKED through the slew storm", state(), 4);
        ck("[U10] trim held through the storm (|d|<=48)",
           labs(static_cast<long>(trim()) - static_cast<long>(t1)) <= 48, 1);
        run_ms(40);                          // slew over, normal windows
        printf("  info: trim post-recovery=%d state=%d\n", trim(), state());
        ck("[U10] LOCKED after the storm ends", state(), 4);
        // post-recovery tolerance = the compressed-TB steady-state wobble
        // (+-2-clk tick sampling jitter x128 NORM_SHIFT ~ 10 ppm = 160
        // readout units - same scale LOCK_THR is widened for); the rail
        // signature this leg hunts is |d| ~ 1700 (the 200 ppm clamp)
        ck("[U10] trim near pre-storm after recovery (|d|<=160)",
           labs(static_cast<long>(trim()) - static_cast<long>(t1)) <= 160, 1);
        double eff = eff_ppm_meas(20.0);
        ckr("[U10] effective clock still ~ talker (+80)", eff, 77.0, 83.0);
    }

    // ---------------------------------------------------------------- //
    // U11: the 1024 ppm guard's own arm (#539 moved every ptp_now JUMP to
    //      the step guard, so U10 no longer reaches it). A broken rate
    //      measurement - ref_rate_ns_i 2 ms off for seven windows - makes every
    //      window's |ew| implausible with no jump anywhere; it is
    //      snapshotted whole at each boundary, so no window sees part of it.
    //      Every window is discarded, trim and LOCKED hold, and the loop
    //      resumes after. The 4th consecutive discard re-bases (DISC_MAX_C):
    //      the window its boundary opened is dropped and the next tick opens
    //      a fresh one, so the next boundary, and the 5th discard with it,
    //      lands one tick late. Discards 1 to 4 and 5 to 6
    //      are 32 ticks apart, and 4 to 5 is 33; without the re-base every
    //      gap is 32.
    // ---------------------------------------------------------------- //
    void prove_implausible_windows_meet_the_guard() {
        printf("[U11] implausible CRF rate: the 1024 ppm guard and its re-base\n");
        ck("[U11] LOCKED before", state(), 4);
        int env_lo = 0;
        int env_hi = 0;
        trim_range(16.0, env_lo, env_hi);
        std::vector<double> at;
        dut->ref_rate_ns_i = rate_for_ppm(+80.0) + 2'000'000;
        int lo = 0;
        int hi = 0;
        trim_range(28.0, lo, hi, &at);
        dut->ref_rate_ns_i = rate_for_ppm(+80.0);
        printf("  info: locked trim envelope [%d, %d], through it [%d, %d] state=%d\n",
               env_lo, env_hi, lo, hi, state());
        print_gaps(at);
        ck("[U11] >= 6 windows discarded", at.size() >= 6, 1);
        ck("[U11] discards 1 to 4 one window (32 ticks) apart",
           ticks_after(at, 0) == 32 && ticks_after(at, 1) == 32 && ticks_after(at, 2) == 32, 1);
        ck("[U11] the 4th re-bases: 5th is 33 ticks on", ticks_after(at, 3), 33);
        ck("[U11] then 32 ticks apart again (5th to 6th)", ticks_after(at, 4), 32);
        ck("[U11] still LOCKED through it", state(), 4);
        ck("[U11] trim held (inside envelope +-48)",
           lo >= env_lo - 48 && hi <= env_hi + 48, 1);
        run_ms(40);
        ck("[U11] LOCKED after the measurement recovers", state(), 4);
        double eff = eff_ppm_meas(20.0);
        ckr("[U11] effective clock still ~ talker (+80)", eff, 77.0, 83.0);
    }

    // ---------------------------------------------------------------- //
    // U12: the discard bookkeeping. The RTL restarts the 1024 ppm guard's
    //      streak on a PHC step, and counts a step only when it lands in an
    //      open window. REGISTER_MAP 0x8F8 documents [15:10] as saturating
    //      at 63 and cleared in IDLE.
    //      Streak: two guard discards open a streak (2 of DISC_MAX_C), then
    //      a step lands mid-window. If the step restarts the streak, the
    //      re-base (U11's 33-tick gap) follows the 4th guard discard after
    //      the step; if it does not, it follows the 2nd.
    // ---------------------------------------------------------------- //
    void prove_step_restarts_the_guard_streak() {
        printf("[U12] a PHC step restarts the 1024 ppm guard's streak\n");
        ck("[U12] LOCKED before", state(), 4);
        std::vector<double> before;
        dut->ref_rate_ns_i = rate_for_ppm(+80.0) + 2'000'000;
        run_noting_discards(12.0, 2, before);
        ck("[U12] arm: two guard discards open a streak", static_cast<long>(before.size()), 2);
        run_ms(2);                               // half a window on: mid-window
        const int d0 = disc_cnt();
        ptp_step_ns += 8e6;
        ckin("[U12] arm: the step counted as it lands (edges)",
             edges_until_counted(d0, 64), 1, 3);
        std::vector<double> after;
        run_noting_discards(40.0, 5, after);
        dut->ref_rate_ns_i = rate_for_ppm(+80.0);
        print_gaps(after);
        ck("[U12] guard discards 1 to 4 after the step 32 ticks apart",
           ticks_after(after, 0) == 32 && ticks_after(after, 1) == 32 &&
           ticks_after(after, 2) == 32, 1);
        ck("[U12] the 4th after the step re-bases: 33 ticks", ticks_after(after, 3), 33);
        run_ms(24);
        ck("[U12] LOCKED after the streak", state(), 4);
    }

    //! A slew window is not an offset measurement. Four new guard trips
    //! must follow it before another re-base, observed as U11's 33-tick gap.
    void prove_slew_restarts_the_guard_streak() {
        ck("[U15] LOCKED before", state(), 4);
        std::vector<double> before;
        dut->ref_rate_ns_i = rate_for_ppm(+80.0) + 2'000'000;
        // One guard trip plus two tainted windows cannot wrap a four-trip
        // streak to zero and hide a regression that counts slew discards.
        run_noting_discards(12.0, 1, before);
        ck("[U15] arm: one guard discard opens a streak", before.size(), 1);
        dut->phc_slew_active_i = 1;
        std::vector<double> during;
        run_noting_discards(8.0, 1, during);
        ck("[U15] arm: slew window discarded", during.size(), 1);
        dut->phc_slew_active_i = 0;
        // The shared endpoint also taints the following partial window.
        std::vector<double> tail;
        run_noting_discards(8.0, 1, tail);
        ck("[U15] arm: partial tail discarded", tail.size(), 1);
        std::vector<double> after;
        run_noting_discards(40.0, 5, after);
        dut->ref_rate_ns_i = rate_for_ppm(+80.0);
        print_gaps(after);
        ck("[U15] four fresh guard trips precede re-base",
           ticks_after(after, 0) == 32 && ticks_after(after, 1) == 32 &&
           ticks_after(after, 2) == 32 && ticks_after(after, 3) == 33, 1);
        run_ms(24);
        ck("[U15] LOCKED after the streak", state(), 4);
    }

    //! Two steps one clk_i edge apart: the first abandons its window, so the
    //! second lands with no window open, and the tally counts one.
    void prove_step_with_no_window_open_is_not_counted() {
        printf("[U12] a step with no window open is not counted\n");
        run_ms(8);
        const int d0 = disc_cnt();
        ptp_step_ns += 8e6;
        clk_rise();                              // the first step is staged
        ptp_step_ns += 8e6;                      // the second, one edge later
        run_ms(1);
        ck("[U12] two steps one edge apart counted once", disc_cnt() - d0, 1);
        ck("[U12] still LOCKED", state(), 4);
    }

    //! 64 steps two ticks apart, each in the window the one before re-based,
    //! take the tally past 63 from below: it holds at 63, never wraps.
    void prove_tally_saturates_and_idle_clears_it() {
        printf("[U12] the discard tally saturates at 63; IDLE clears it\n");
        const int d0 = disc_cnt();
        ck("[U12] arm: tally below 63 before the burst", d0 < 63, 1);
        for (int i = 0; i < 64; i++) {
            ptp_step_ns += 8e6;
            run_ms(0.25);
        }
        printf("  info: tally %d before 64 steps, %d after\n", d0, disc_cnt());
        ck("[U12] tally after 64 steps (saturated)", disc_cnt(), 63);
        ck("[U12] still LOCKED after the burst", state(), 4);
        dut->sel_i = 0;
        run_ms(3);
        ck("[U12] back to IDLE", state(), 0);
        ck("[U12] IDLE clears the tally", disc_cnt(), 0);
    }

    //! The value on an invalid sample bus is deliberately plausible but
    //! wrong: below the guard, large enough to kick PI if valid is ignored.
    void prove_invalid_remote_sample_holds_the_loop() {
        ck("[U13] LOCKED before invalid remote sample", state(), 4);
        const int16_t before = trim();
        const auto clean = dut->ref_rate_ns_i;
        dut->ref_rate_valid_i = 0;
        dut->ref_rate_ns_i = clean + 150000;
        run_ms(24);
        ck("[U13] invalid remote sample holds trim", trim(), before);
        ck("[U13] invalid remote sample holds LOCKED", state(), 4);
        dut->ref_rate_ns_i = clean;
        dut->ref_rate_valid_i = 1;
        run_ms(24);
        ck("[U13] clean remote sample resumes locked", state(), 4);
        // A +10 ppm talker offset stays within the 16 ppm unit lock band.
        // Demand >5 ppm trim movement, beyond the unit's sampling ripple;
        // a PI loop latched off during invalidity must fail this check.
        const int16_t resumed = trim();
        dut->ref_rate_ns_i = rate_for_ppm(+90.0);
        run_ms(24);
        ck("[U13] valid offset resumes PI trim", trim() > resumed + 5 * 16, 1);
        ck("[U13] valid offset stays LOCKED", state(), 4);
        dut->ref_rate_ns_i = clean;
        run_ms(24);
        ck("[U13] original rate recovers LOCKED", state(), 4);
    }

    //! Short windows exercise tally saturation, reset during a correction,
    //! and a step replacing that correction without waiting minutes.
    void prove_slew_reset_and_saturation() {
        dut->sel_i = 1;
        run_ms(60);
        ck("[U14] slew starts LOCKED", state(), 4);
        dut->phc_slew_active_i = 1;
        const int16_t before = trim();
        run_ms(270);
        ck("[U14] long slew holds trim", trim(), before);
        ck("[U14] long slew keeps LOCKED", state(), 4);
        ck("[U14] slew tally saturates", disc_cnt(), 63);
        dut->rst_n = 0;
        run_ms(0.01);
        ck("[U14] reset clears tally during slew", disc_cnt(), 0);
        ck("[U14] reset clears trim during slew", trim(), 0);
        dut->phc_slew_active_i = 0;
        dut->rst_n = 1;
        run_ms(100);
        ck("[U14] reset permits fresh acquisition", state(), 4);
        dut->phc_slew_active_i = 1;
        run_ms(0.5);
        const int d0 = disc_cnt();
        ptp_step_ns += 150000;
        run_ms(0.01);
        ck("[U14] mid-window step abandons one slew window", disc_cnt() - d0, 1);
        dut->phc_slew_active_i = 0;
        run_ms(12);
        ck("[U14] step after slew retains LOCKED", state(), 4);
    }

    int report() const {
        printf("======================================================================\n");
        printf("KL_mmcm_drp_servo: %ld checks, %ld failures\n", checks, fails);
        return fails ? 1 : 0;
    }

    const milan::tb::Model<VKL_mmcm_drp_servo> model_{};
    VKL_mmcm_drp_servo* dut = model_.get();
    MmcmModel mm{};
    long checks = 0;
    long fails = 0;

    // ---- clocks (femtosecond wheel) ------------------------------------------
    double t_fs = 0;
    long clk_rises = 0;                    // clk_i rising edges so far
    double ptp_step_ns = 0;                // U10, U12: injected local-PHC step
    double next_i = 10000e3;
    double next_p = 2500e3;
    double next_a = 12345e3;
    static constexpr double HALF_I = 10000e3;      // clk_i 50 MHz
    static constexpr double HALF_P = 2500e3;       // ps_clk 200 MHz
    // audio base: 24.576 MHz - 10.64 ppm (the integer two-stage MMCM plan)
    static constexpr double BASE_PPM = -10.64;
    static constexpr double HALF_A0 = 0.5 * (1e15 / 24.576e6) * (1.0 - BASE_PPM * 1e-6);
    // one servo tick: TICK_CYC_P = 3072 nominal audio cycles (125 us)
    static constexpr double TICK_FS = 3072.0 * 1e15 / 24.576e6;
    double base_a = 12345e3;               // un-shifted audio edge grid
};

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    MmcmServoUnitHarness harness;
    return harness.run();
}
