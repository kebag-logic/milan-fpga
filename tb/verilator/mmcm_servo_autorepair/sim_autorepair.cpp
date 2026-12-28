// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_mmcm_drp_servo auto_repair REPAIR-path unit harness.
//
// The shared mmcm_servo TB (sim_main.cpp U7/U8) proves the servo's PS lock
// loop end-to-end; THIS harness covers the XAPP888 DRP read-modify-write that
// repairs a mis-programmed CLKOUT0 divider, and pins the EXACT DRP transaction
// sequence. Software allows the repair with MCSRV_CTRL[1], 0 after reset.
//
//  A DRP-slave model (drp_model.h) is planted with a WRONG CLKOUT0 divider
//  (0x08/0x09) plus bits that are not the divider's and must be kept: the
//  XAPP888 "RESERVED - retain previous value" ones (ClkReg1[12],
//  ClkReg2[15]), a static phase (ClkReg1[15:13]), MX = 01, the fine phase
//  shift (ClkReg2[9:8]), and a pattern in the fractional and delay fields
//  (ClkReg2[14:10] and [5:0]). Cases:
//
//   AR0  auto_repair_i = 0 (the default, NEGATIVE CONTROL):
//        the mismatch is FLAGGED but the servo issues ZERO DRP writes and
//        runs the PS loop on the live config.
//   AR1  auto_repair_i = 1 (the REPAIR path): the servo detects the
//        mismatch and emits the documented safe sequence -
//          w0: PowerReg 0x28 <- 0xFFFF   (XAPP888 Table 14, under RST)
//          w1: ClkReg1  0x08 <- RMW      (HIGH_TIME/LOW_TIME of the division,
//                                         [15:12] preserved)
//          w2: ClkReg2  0x09 <- RMW      (EDGE=1 only when it is odd, NO_COUNT=0,
//                                         RESERVED[15] and MX preserved)
//        every write lands while mmcm_rst is high; no PS fires during
//        reconfiguration; RST is released, and on no clk_i edge is the servo
//        in ACQUIRE or LOCKED before the MMCM has relocked.
//   AR2  auto_repair_i = 1 against a CORRECT live config: the repair NEVER
//        fires (0 writes) - a matching live clock is never disturbed.
//   AR3  auto_repair_i = 0 with the registers of the SoC's OTHER clock plan:
//        flagged, so the servo expects its own division and no other (#1192).
//   AR4  after a repair the clock still follows the phase steps, and the
//        status keeps the mismatch beside the verified bit, also through a
//        loss of the reference, until the source goes back to INTERNAL: both
//        read 0 there. Selected again, it reads verified alone.
//   AR5  each bit of each correct word, wrong alone: the servo flags the
//        divider's bits and no other, and a repair rewrites the divider's
//        bits and keeps every other one as it was read (#1192).
//   AR6  the source deselected on every clock of a repair, for good or for 1,
//        2 or 14 clocks: a repair that has started ends under reset and the
//        MMCM locks again, and none starts after the deselection (#1198).
//   AR7  the source deselected in a repair whose relock never comes: the words
//        are right, the reset is released, and the state passes FAULT to IDLE.
//   AR8  an MMCM that stops answering at each access of the read-verify and of
//        the repair: FAULT with status[8], the reset released, also over a
//        deselection and a new selection. A reset of the datapath leaves it (#1227).
//   AR9  one answer around the limit or after it: taken in time, or never taken
//        for the answer of another access (#1227).
//
//  The Makefile builds and runs the harness once per clock plan of
//  sw/litex/milan_soc.py: DIVISION_TB is 43 or 44.
//
// Sim-compressed servo -G params (same scale as the shared TB) keep the
// ns/512ms CSR units real; only timing is compressed.

#include "VKL_mmcm_drp_servo.h"
#include "verilated.h"
#include "../../common/verilator_harness.hpp"
#include "drp_model.h"
#include <cstdio>
#include <cstdint>

namespace {

// ---- the CLKOUT0 registers of the two divisions, written down and not
//      computed as the servo computes them. The split of an odd division is
//      the one of the vendor's divider function: XAPP888 gives /3 as 1 high,
//      2 low and EDGE. The words are the ones read on a Zynq-7020 with the
//      fine phase shift on: MX = 01 stands in 0x09, and the servo's own
//      expectation has no say in it (#1192) ----------------------------------
struct Division {
    uint16_t clkreg1;
    uint16_t clkreg2;
    int high;
    int low;
    int edge;
};
constexpr Division DIV_43 = {0x1556, 0x0180, 21, 22, 1};
constexpr Division DIV_44 = {0x1596, 0x0100, 22, 22, 0};
static_assert(DIVISION_TB == 43 || DIVISION_TB == 44, "no registers are written down for this division");
constexpr Division OWN   = DIVISION_TB == 43 ? DIV_43 : DIV_44;
constexpr Division OTHER = DIVISION_TB == 43 ? DIV_44 : DIV_43;

constexpr uint16_t CFG_C0R1  = OWN.clkreg1;
constexpr uint16_t MASK_C0R1 = 0x0FFF;        // HIGH and LOW
constexpr uint16_t CFG_C0R2  = OWN.clkreg2;
constexpr uint16_t MASK_C0R2 = 0x00C0;        // EDGE and NO_COUNT
uint16_t rmw(uint16_t cur, uint16_t exp, uint16_t mask) {
    return static_cast<uint16_t>((cur & ~mask) | (exp & mask));
}

// ---- clock wheel (femtosecond grid, mirrors sim_main.cpp) -----------------
constexpr double HALF_I = 10000e3;            // clk_i 50 MHz
constexpr double HALF_P = 2500e3;             // ps_clk 200 MHz
constexpr double BASE_PPM = -10.64;
constexpr double HALF_A0 = 0.5 * (1e15 / 24.576e6) * (1.0 - BASE_PPM * 1e-6);

constexpr long ENGAGE_GUARD_STEPS = 2000;     // 2000 * 0.05 ms = 100 ms cap
constexpr double STEERING_MS = 40;            // ten rate windows, time for a first correction
constexpr double REF_LOSS_MS = 2;             // time for HOLDOVER, and for the way out of it
constexpr double IDLE_MS = 2;                 // time for the way back to IDLE
constexpr double IDLE_SHORT_MS = 0.01;        // the same, where many selections follow each other
constexpr int    WORD_BITS = 16;
constexpr long   REPAIR_MAX_CLOCKS = 5000;    // far above a repair and its relock
constexpr long   GAPS[] = {1, 2, 14};         // clocks without a source: in one DRP access, and past its end
constexpr long   RELOCK_TIMEOUT_CLOCKS = 20000;   // RELOCK_TOUT_P in the Makefile
constexpr long   DRP_LIMIT_CLOCKS = 1024;     // DRP_TOUT_CYC_P's default, written down here
constexpr long   LATE_FIRST = 1001;           // clocks to an answer, on both sides of the limit
constexpr long   LATE_LAST = 1141;
constexpr long   LATE_STEP = 4;
constexpr int    VERIFY_ACCESSES = 2;         // reads of 0x08 and 0x09
constexpr int    REPAIR_ACCESSES = 5;         // the power write, then a read and a write of each word

// The DRP-slave model, the clock wheel that drives it and the cases.
class AutoRepairHarness {
 public:
    explicit AutoRepairHarness(VKL_mmcm_drp_servo* model) : dut(model) {}

    int run();

 private:
    void ck(const char* w, long got, long exp);
    void ckx(const char* w, long got, long exp);   // hex report

    void tick_one();
    void run_ms(double ms);
    void run_clocks(long clocks);
    long clocks_until(int wanted_state);

    int state() const;
    int mismatch() const;
    int verified() const;

    // drive the servo back to IDLE, then engage a followed source (sel_i)
    void deselect(double idle_ms = IDLE_MS);
    void engage_until_active();
    void engage_on(uint16_t clkreg1, uint16_t clkreg2, bool repair);

    void reset_and_defaults();
    void repair_off_flags_the_mismatch_and_writes_nothing();
    void repair_on_emits_the_xapp888_rmw_sequence();
    void repair_on_never_disturbs_a_correct_config();
    void the_other_plans_registers_are_flagged();
    void a_repaired_clock_follows_the_phase_steps();
    void each_bit_alone_is_the_dividers_or_is_kept();
    void a_deselection_waits_for_the_end_of_the_repair();
    void a_relock_that_never_comes_ends_at_idle();
    void reach_the_unanswered_access(int access, int late_lat);
    bool fault_with_a_running_clock() const;
    void reset_the_datapath();
    void a_late_answer_is_never_taken_for_another();
    void an_mmcm_that_never_answers_ends_at_fault();
    void select_a_wrong_divider();

    VKL_mmcm_drp_servo* dut;
    DrpMmcmModel mm;
    long checks = 0;
    long fails = 0;
    long unlocked_steering = 0;   // clk_i edges in ACQUIRE or LOCKED while the MMCM is not locked

    double t_fs = 0;
    double next_i = 10000e3;
    double next_p = 2500e3;
    double next_a = 12345e3;
    double base_a = 12345e3;

    // corrupt values: every divider field WRONG, and set bits around them
    // that the RMW must retain
    const uint16_t WRONG08 = 0xF234;   // [12] RESERVED, [15:13] the static phase
    const uint16_t WRONG09 =           // [15] RESERVED, a fraction, MX = 01, NO_COUNT, a delay, the other EDGE
        static_cast<uint16_t>(0xF555 | ((CFG_C0R2 ^ 0x0080) & 0x0080));
    const uint16_t EXP08   = rmw(WRONG08, CFG_C0R1, MASK_C0R1);
    const uint16_t EXP09   = rmw(WRONG09, CFG_C0R2, MASK_C0R2);
};

void AutoRepairHarness::ck(const char* w, long got, long exp) {
    checks++;
    if (got != exp) { fails++; printf("  [FAIL] %-54s got=%ld exp=%ld\n", w, got, exp); }
    else            printf("  [ ok ] %-54s = %ld\n", w, got);
}
void AutoRepairHarness::ckx(const char* w, long got, long exp) {   // hex report
    checks++;
    if (got != exp) { fails++; printf("  [FAIL] %-54s got=0x%04lX exp=0x%04lX\n", w, got, exp); }
    else            printf("  [ ok ] %-54s = 0x%04lX\n", w, got);
}

void AutoRepairHarness::tick_one() {
    if (next_i <= next_p && next_i <= next_a) {
        t_fs = next_i; next_i += HALF_I;
        dut->clk_i ^= 1;
        if (dut->clk_i) dut->ptp_now_i = static_cast<uint64_t>(t_fs / 1e6);
        dut->eval();
        if (dut->clk_i) {
            mm.dclk_edge(dut->drp_addr_o, dut->drp_en_o, dut->drp_we_o,
                         dut->drp_di_o, dut->mmcm_rst_o);
            dut->drp_do_i      = mm.dout;
            dut->drp_rdy_i     = mm.drdy;
            dut->mmcm_locked_i = mm.locked;
            if (!mm.locked && (state() == 3 || state() == 4)) unlocked_steering++;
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
        next_a = base_a + mm.audio_adj_fs;
        if (next_a <= t_fs) next_a = t_fs + 1e3;
        dut->clk_audio_i ^= 1;
        dut->eval();
    }
}
void AutoRepairHarness::run_ms(double ms) { double te = t_fs + ms * 1e12; while (t_fs < te) tick_one(); }

// up to and with that many rising edges of clk_i
void AutoRepairHarness::run_clocks(long clocks) {
    while (clocks > 0) {
        const int before = dut->clk_i;
        tick_one();
        if (!before && dut->clk_i) clocks--;
    }
}
// the clocks until the servo is in this state, REPAIR_MAX_CLOCKS when it does not get there
long AutoRepairHarness::clocks_until(int wanted_state) {
    long clocks = 0;
    while (state() != wanted_state && clocks < REPAIR_MAX_CLOCKS) { run_clocks(1); clocks++; }
    return clocks;
}

int AutoRepairHarness::state()    const { return static_cast<int>(dut->status_o & 7); }
int AutoRepairHarness::mismatch() const { return static_cast<int>((dut->status_o >> 4) & 1); }
int AutoRepairHarness::verified() const { return static_cast<int>((dut->status_o >> 3) & 1); }

// drive the servo back to IDLE, then engage a followed source (sel_i)
void AutoRepairHarness::deselect(double idle_ms) { dut->sel_i = 0; run_ms(idle_ms); }
void AutoRepairHarness::engage_until_active() {
    dut->sel_i = 1; dut->ref_locked_i = 1;
    long guard = 0;
    while (!(state() == 3 || state() == 4) && guard < ENGAGE_GUARD_STEPS) { run_ms(0.05); guard++; }
}

// engage on an MMCM that came up with these two words
void AutoRepairHarness::engage_on(uint16_t clkreg1, uint16_t clkreg2, bool repair) {
    deselect(IDLE_SHORT_MS);
    mm.regs[0x08] = clkreg1; mm.regs[0x09] = clkreg2;
    dut->auto_repair_i = repair;
    engage_until_active();
}

void AutoRepairHarness::reset_and_defaults() {
    dut->rst_n = 0; dut->sel_i = 0; dut->ref_locked_i = 0;
    dut->ref_rate_valid_i = 1; // synthetic rate input is valid
    dut->phc_slew_active_i = 0;
    //! the select is one bit since #629 (sel_i): the index-to-source
    //! decode moved to milan_datapath's media_clk_resolve, which reads
    //! the generated per-index table and is graded at the root
    dut->ref_rate_ns_i = 0; dut->auto_repair_i = 0; dut->ps_invert_i = 0;
    dut->mmcm_locked_i = 1;
    run_ms(0.02);
    dut->rst_n = 1;
    run_ms(0.05);
}

// ================================================================== //
// AR0  auto_repair OFF - NEGATIVE CONTROL (the default)               //
// ================================================================== //
void AutoRepairHarness::repair_off_flags_the_mismatch_and_writes_nothing() {
    printf("[AR0] auto_repair_i=0: mismatch flagged, ZERO DRP writes (safe default)\n");
    {
        deselect();
        mm.regs[0x08] = WRONG08; mm.regs[0x09] = WRONG09; mm.regs[0x28] = 0x0000;
        dut->auto_repair_i = 0;
        long r0 = mm.drp_reads;
        long w0 = mm.drp_writes;
        long wl0 = mm.wlog_n;
        engage_until_active();
        ck ("[AR0] mismatch flagged",                 mismatch(), 1);
        ck ("[AR0] verified NOT set",                 verified(), 0);
        ck ("[AR0] read-verify issued 2 reads",       mm.drp_reads - r0, 2);
        ck ("[AR0] ZERO DRP writes (silicon-safe)",   mm.drp_writes - w0, 0);
        ck ("[AR0] ZERO write-log entries",           mm.wlog_n - wl0, 0);
        ck ("[AR0] MMCM never held in reset",         static_cast<long>(dut->mmcm_rst_o), 0);
        ck ("[AR0] servo runs on live config (ACQUIRE/LOCKED)",
            state() == 3 || state() == 4, 1);
        ck ("[AR0] live registers untouched (0x08)",  mm.regs[0x08], WRONG08);
        ck ("[AR0] live registers untouched (0x09)",  mm.regs[0x09], WRONG09);
    }
}

// ================================================================== //
// AR1  auto_repair ON - the REPAIR path (exact DRP RMW sequence)      //
// ================================================================== //
void AutoRepairHarness::repair_on_emits_the_xapp888_rmw_sequence() {
    printf("[AR1] auto_repair_i=1: detect + XAPP888 read-modify-write REPAIR\n");
    {
        deselect();
        mm.regs[0x08] = WRONG08; mm.regs[0x09] = WRONG09; mm.regs[0x28] = 0x0000;
        dut->auto_repair_i = 1;
        long r0 = mm.drp_reads;
        long w0 = mm.drp_writes;
        int  wl0 = mm.wlog_n;
        long rst0 = mm.writes_wo_rst;
        long psr0 = mm.ps_during_drp_rst;
        long psv0 = mm.ps_viol;
        long us0 = unlocked_steering;
        engage_until_active();

        // exact write sequence: power, then RMW 0x08, then RMW 0x09
        int nw = mm.wlog_n - wl0;
        ck ("[AR1] mismatch was flagged",             mismatch(), 1);
        ck ("[AR1] exactly 3 DRP writes",             mm.drp_writes - w0, 3);
        ck ("[AR1] write-log has 3 entries",          nw, 3);
        // verify + RMW reads: 2 (verify) + 1 (0x08) + 1 (0x09) = 4
        ck ("[AR1] read count (2 verify + 2 RMW)",    mm.drp_reads - r0, 4);
        if (nw == 3) {
            printf("  seq: w0=(0x%02X<-0x%04X rst=%d) w1=(0x%02X<-0x%04X rst=%d) "
                   "w2=(0x%02X<-0x%04X rst=%d)\n",
                   mm.wlog_addr[wl0+0], mm.wlog_data[wl0+0], mm.wlog_rst[wl0+0],
                   mm.wlog_addr[wl0+1], mm.wlog_data[wl0+1], mm.wlog_rst[wl0+1],
                   mm.wlog_addr[wl0+2], mm.wlog_data[wl0+2], mm.wlog_rst[wl0+2]);
            // w0: PowerReg
            ck ("[AR1] w0 addr = PowerReg 0x28",      mm.wlog_addr[wl0+0], 0x28);
            ckx("[AR1] w0 data = 0xFFFF (XAPP888 T14)",mm.wlog_data[wl0+0], 0xFFFF);
            ck ("[AR1] w0 under MMCM reset",          mm.wlog_rst[wl0+0], 1);
            // w1: ClkReg1 RMW
            ck ("[AR1] w1 addr = ClkReg1 0x08",       mm.wlog_addr[wl0+1], 0x08);
            ckx("[AR1] w1 data = RMW (HT/LT, [15:12] kept)",
                mm.wlog_data[wl0+1], EXP08);
            ck ("[AR1] w1 under MMCM reset",          mm.wlog_rst[wl0+1], 1);
            // w2: ClkReg2 RMW
            ck ("[AR1] w2 addr = ClkReg2 0x09",       mm.wlog_addr[wl0+2], 0x09);
            ckx("[AR1] w2 data = RMW (EDGE, RES[15] and MX kept)",
                mm.wlog_data[wl0+2], EXP09);
            ck ("[AR1] w2 under MMCM reset",          mm.wlog_rst[wl0+2], 1);

            // decode the repaired ClkReg fields against the banner
            uint16_t d1 = mm.wlog_data[wl0+1];
            uint16_t d2 = mm.wlog_data[wl0+2];
            ck ("[AR1]   HIGH_TIME[11:6]",            (d1 >> 6) & 0x3F, OWN.high);
            ck ("[AR1]   LOW_TIME [5:0]",             d1 & 0x3F, OWN.low);
            ck ("[AR1]   ClkReg1 RESERVED[12] preserved",
                (d1 >> 12) & 1, (WRONG08 >> 12) & 1);
            ck ("[AR1]   divider bits set to expected", d1 & MASK_C0R1, CFG_C0R1 & MASK_C0R1);
            ck ("[AR1]   EDGE[7], set when odd",      (d2 >> 7) & 1, OWN.edge);
            ck ("[AR1]   NO_COUNT[6] = 0",            (d2 >> 6) & 1, 0);
            ck ("[AR1]   ClkReg2 RESERVED[15] preserved",
                (d2 >> 15) & 1, (WRONG09 >> 15) & 1);
            ck ("[AR1]   MX[9:8] = 01, the fine phase shift, preserved", (d2 >> 8) & 3, 1);
        }

        // safe-sequencing invariants
        ck ("[AR1] no writes outside MMCM reset",     mm.writes_wo_rst - rst0, 0);
        ck ("[AR1] no PS shifts during reconfig",     mm.ps_during_drp_rst - psr0, 0);
        ck ("[AR1] no PSEN protocol violations",      mm.ps_viol - psv0, 0);
        // registers land repaired, RST released, relock reached
        ckx("[AR1] reg 0x08 committed",               mm.regs[0x08], EXP08);
        ckx("[AR1] reg 0x09 committed",               mm.regs[0x09], EXP09);
        ckx("[AR1] reg 0x28 committed",               mm.regs[0x28], 0xFFFF);
        ck ("[AR1] MMCM reset released",              static_cast<long>(dut->mmcm_rst_o), 0);
        ck ("[AR1] never ACQUIRE before the relock",  unlocked_steering - us0, 0);
        ck ("[AR1] MMCM relocked (status[5])",        (dut->status_o >> 5) & 1, 1);
        ck ("[AR1] verified after repair",            verified(), 1);
        ck ("[AR1] no relock-timeout fault",          (dut->status_o >> 8) & 1, 0);
        ck ("[AR1] resumed servo (ACQUIRE/LOCKED)",   state() == 3 || state() == 4, 1);
    }
}

// ================================================================== //
// AR2  auto_repair ON, CORRECT config - repair must NOT fire          //
// ================================================================== //
void AutoRepairHarness::repair_on_never_disturbs_a_correct_config() {
    printf("[AR2] auto_repair_i=1 with a CORRECT config: repair never fires\n");
    {
        deselect();
        mm.regs[0x08] = CFG_C0R1; mm.regs[0x09] = CFG_C0R2; mm.regs[0x28] = 0x0000;
        dut->auto_repair_i = 1;
        long w0 = mm.drp_writes;
        int  wl0 = mm.wlog_n;
        engage_until_active();
        ck ("[AR2] verified set (match)",             verified(), 1);
        ck ("[AR2] no mismatch",                      mismatch(), 0);
        ck ("[AR2] ZERO DRP writes on a live match",  mm.drp_writes - w0, 0);
        ck ("[AR2] ZERO write-log entries",           mm.wlog_n - wl0, 0);
        ck ("[AR2] MMCM never held in reset",         static_cast<long>(dut->mmcm_rst_o), 0);
        ck ("[AR2] straight to servo (ACQUIRE/LOCKED)",
            state() == 3 || state() == 4, 1);
    }
}

// ================================================================== //
// AR3  the other clock plan's registers are not this division's (#1192) //
// ================================================================== //
void AutoRepairHarness::the_other_plans_registers_are_flagged() {
    printf("[AR3] the other clock plan's registers: flagged, ZERO DRP writes\n");
    deselect();
    mm.regs[0x08] = OTHER.clkreg1; mm.regs[0x09] = OTHER.clkreg2;
    dut->auto_repair_i = 0;
    const long w0 = mm.drp_writes;
    engage_until_active();
    ck ("[AR3] mismatch flagged",                 mismatch(), 1);
    ck ("[AR3] verified NOT set",                 verified(), 0);
    ck ("[AR3] ZERO DRP writes",                  mm.drp_writes - w0, 0);
}

// ================================================================== //
// AR4  the clock after a repair, and what the status keeps of it (#1192) //
// ================================================================== //
void AutoRepairHarness::a_repaired_clock_follows_the_phase_steps() {
    printf("[AR4] after a repair: the phase steps move the clock, the status keeps the mismatch\n");
    deselect();
    mm.regs[0x08] = WRONG08; mm.regs[0x09] = WRONG09;
    dut->auto_repair_i = 1;
    engage_until_active();
    const long    ops0 = mm.ps_ops;
    const long    lost0 = mm.ps_lost;
    const int64_t steps0 = mm.net_steps;
    run_ms(STEERING_MS);
    ck ("[AR4] the servo steps the phase",        mm.ps_ops > ops0, 1);
    ck ("[AR4] no step is lost to a cleared MX",  mm.ps_lost - lost0, 0);
    ck ("[AR4] the clock has moved",              mm.net_steps != steps0, 1);
    ck ("[AR4] verified after the repair",        verified(), 1);
    ck ("[AR4] the mismatch stays beside it",     mismatch(), 1);

    dut->ref_locked_i = 0;
    run_ms(REF_LOSS_MS);
    ck ("[AR4] reference lost: HOLDOVER",         state(), 5);
    ck ("[AR4] reference lost: the mismatch stays", mismatch(), 1);
    dut->ref_locked_i = 1;
    run_ms(REF_LOSS_MS);
    ck ("[AR4] reference back: steering again",   state() == 3 || state() == 4, 1);
    ck ("[AR4] reference back: the mismatch stays", mismatch(), 1);

    deselect();
    ck ("[AR4] back at INTERNAL: IDLE",           state(), 0);
    ck ("[AR4] back at INTERNAL: verified cleared", verified(), 0);
    ck ("[AR4] back at INTERNAL: mismatch cleared", mismatch(), 0);
    const long w0 = mm.drp_writes;
    engage_until_active();
    ck ("[AR4] selected again: verified",         verified(), 1);
    ck ("[AR4] selected again: no mismatch",      mismatch(), 0);
    ck ("[AR4] selected again: ZERO DRP writes",  mm.drp_writes - w0, 0);
}

// ================================================================== //
// AR5  each bit alone: the divider's, or kept (#1192)                 //
// ================================================================== //
void AutoRepairHarness::each_bit_alone_is_the_dividers_or_is_kept() {
    printf("[AR5] each bit wrong alone: the divider's are flagged and rewritten, every other is kept\n");
    uint16_t flagged08 = 0;
    uint16_t flagged09 = 0;
    uint16_t kept08 = 0;
    uint16_t kept09 = 0;
    long     moved = 0;   // repairs that changed a bit that is not the divider's and was not the toggled one
    for (int bit = 0; bit < WORD_BITS; bit++) {
        const auto one = static_cast<uint16_t>(1u << bit);
        const auto c0r1 = static_cast<uint16_t>(CFG_C0R1 ^ one);
        const auto c0r2 = static_cast<uint16_t>(CFG_C0R2 ^ one);

        engage_on(c0r1, CFG_C0R2, false);
        if (mismatch()) flagged08 |= one;
        engage_on(CFG_C0R1, c0r2, false);
        if (mismatch()) flagged09 |= one;

        // the other word is wrong, so the servo repairs both
        engage_on(c0r1, WRONG09, true);
        if ((mm.regs[0x08] ^ CFG_C0R1) & one) kept08 |= one;
        if ((mm.regs[0x08] ^ CFG_C0R1) & ~one) moved++;
        engage_on(WRONG08, c0r2, true);
        if ((mm.regs[0x09] ^ CFG_C0R2) & one) kept09 |= one;
        if ((mm.regs[0x09] ^ CFG_C0R2) & ~one) moved++;
    }
    ckx("[AR5] bits of 0x08 flagged: HIGH, LOW",       flagged08, MASK_C0R1);
    ckx("[AR5] bits of 0x09 flagged: EDGE, NO_COUNT",  flagged09, MASK_C0R2);
    ckx("[AR5] bits of 0x08 kept by a repair",         kept08, 0xF000);
    ckx("[AR5] bits of 0x09 kept by a repair",         kept09, 0xFF3F);
    ck ("[AR5] repairs that moved any other bit",      moved, 0);
}

// ================================================================== //
// AR6  a deselection on every clock of a repair (#1198)               //
// ================================================================== //
void AutoRepairHarness::select_a_wrong_divider() {
    deselect(IDLE_SHORT_MS);
    mm.regs[0x08] = WRONG08; mm.regs[0x09] = WRONG09;
    dut->auto_repair_i = 1;
    dut->sel_i = 1; dut->ref_locked_i = 1;
}
void AutoRepairHarness::a_deselection_waits_for_the_end_of_the_repair() {
    printf("[AR6] the source deselected on every clock of a repair\n");
    select_a_wrong_divider();
    const long length = clocks_until(3);
    ck ("[AR6] an undisturbed repair reaches ACQUIRE", length < REPAIR_MAX_CLOCKS, 1);

    const long unsafe0 = mm.writes_wo_rst;
    const long open0 = mm.den_while_open;
    long untouched = 0;      // deselected before the repair: both words as they were
    long repaired = 0;       // both words right
    long halfway = 0;        // anything else
    long late_start = 0;     // repairs that began after the deselection
    long unlocked = 0;
    long not_idle = 0;
    long not_steering = 0;   // selected again after a gap, and not back in ACQUIRE with the right words
    for (long at = 0; at < length; at++) {
        select_a_wrong_divider();
        run_clocks(at);
        const bool started = state() == 2;
        dut->sel_i = 0;
        run_clocks(1);
        clocks_until(0);
        run_clocks(length);
        const bool as_found = mm.regs[0x08] == WRONG08 && mm.regs[0x09] == WRONG09;
        const bool right = mm.regs[0x08] == EXP08 && mm.regs[0x09] == EXP09;
        if (as_found) untouched++;
        else if (right) repaired++;
        else halfway++;
        if (!started && !as_found) late_start++;
        if (!mm.locked || dut->mmcm_rst_o) unlocked++;
        if (state() != 0) not_idle++;

        for (const long gap : GAPS) {
            select_a_wrong_divider();
            run_clocks(at);
            dut->sel_i = 0;
            run_clocks(gap);
            dut->sel_i = 1;
            run_clocks(1);
            clocks_until(3);
            if (state() != 3 || !mm.locked || mm.regs[0x08] != EXP08 || mm.regs[0x09] != EXP09) not_steering++;
        }
    }
    printf("  %ld clocks: %ld deselected before the repair, %ld in it\n", length, untouched, repaired);
    ck ("[AR6] both cases are met",               untouched > 0 && repaired > 0, 1);
    ck ("[AR6] words left half repaired",         halfway, 0);
    ck ("[AR6] repairs begun after a deselection", late_start, 0);
    ck ("[AR6] MMCM left unlocked or in reset",   unlocked, 0);
    ck ("[AR6] not IDLE afterwards",              not_idle, 0);
    ck ("[AR6] DRP writes outside reset",         mm.writes_wo_rst - unsafe0, 0);
    ck ("[AR6] DRP accesses begun in an open one", mm.den_while_open - open0, 0);
    ck ("[AR6] selected again: not repaired and steering", not_steering, 0);
}

// ================================================================== //
// AR7  a relock that never comes, without a source (#1198)            //
// ================================================================== //
void AutoRepairHarness::a_relock_that_never_comes_ends_at_idle() {
    printf("[AR7] the source deselected in a repair whose relock never comes\n");
    const int relock_lat = mm.relock_lat;
    select_a_wrong_divider();
    clocks_until(2);
    mm.relock_lat = 0;       // the model then never locks
    dut->sel_i = 0;
    bool faulted = false;
    for (long clocks = 0; clocks < RELOCK_TIMEOUT_CLOCKS + REPAIR_MAX_CLOCKS; clocks++) {
        run_clocks(1);
        faulted |= state() == 6;
    }
    ck ("[AR7] the relock timeout passes FAULT",  faulted, 1);
    ck ("[AR7] IDLE at the end",                  state(), 0);
    ck ("[AR7] status[8] cleared in IDLE",        (dut->status_o >> 8) & 1, 0);
    ckx("[AR7] reg 0x08 repaired",                mm.regs[0x08], EXP08);
    ckx("[AR7] reg 0x09 repaired",                mm.regs[0x09], EXP09);
    ck ("[AR7] MMCM reset released",              static_cast<long>(dut->mmcm_rst_o), 0);
    ck ("[AR7] only status[5] tells it: not locked", (dut->status_o >> 5) & 1, 0);
    mm.relock_lat = relock_lat;
    mm.locked = true;
}

// ================================================================== //
// AR8  an MMCM that never answers, at each access (#1227)             //
// ================================================================== //
// the accesses before this one are answered in time, this one late or never
void AutoRepairHarness::reach_the_unanswered_access(int access, int late_lat) {
    mm.late_lat = late_lat;
    mm.answers_left = access - 1;
    for (long clocks = 0; !mm.unanswered && clocks < REPAIR_MAX_CLOCKS; clocks++) run_clocks(1);
}
bool AutoRepairHarness::fault_with_a_running_clock() const {
    return state() == 6 && ((dut->status_o >> 8) & 1) && !dut->mmcm_rst_o && mm.locked;
}
// without a source, as a reset of the datapath leaves it
void AutoRepairHarness::reset_the_datapath() {
    dut->rst_n = 0; dut->sel_i = 0;
    run_clocks(2);
    dut->rst_n = 1;
    mm.answer_every_access();
}
void AutoRepairHarness::an_mmcm_that_never_answers_ends_at_fault() {
    printf("[AR8] an MMCM that stops answering at each access of the read-verify and the repair\n");
    const long open0 = mm.den_while_open;
    char name[80];
    for (int access = 1; access <= VERIFY_ACCESSES + REPAIR_ACCESSES; access++) {
        select_a_wrong_divider();
        reach_the_unanswered_access(access, 0);
        const long waited = clocks_until(6);
        run_clocks(mm.relock_lat + DrpMmcmModel::DRP_LAT_CYC);
        snprintf(name, sizeof name, "[AR8] access %d: FAULT within the limit", access);
        ck (name, waited > DRP_LIMIT_CLOCKS && waited < DRP_LIMIT_CLOCKS + 100, 1);
        snprintf(name, sizeof name, "[AR8] access %d: status[8] set", access);
        ck (name, (dut->status_o >> 8) & 1, 1);
        snprintf(name, sizeof name, "[AR8] access %d: MMCM out of reset and locked", access);
        ck (name, !dut->mmcm_rst_o && mm.locked, 1);
        dut->sel_i = 0;
        run_clocks(3);
        dut->sel_i = 1;
        run_clocks(DRP_LIMIT_CLOCKS);
        snprintf(name, sizeof name, "[AR8] access %d: FAULT stays, no source and a new one", access);
        ck (name, fault_with_a_running_clock() && mm.den_while_open == open0, 1);

        reset_the_datapath();
        select_a_wrong_divider();
        reach_the_unanswered_access(access, 0);
        dut->sel_i = 0;
        clocks_until(6);
        run_clocks(mm.relock_lat + DrpMmcmModel::DRP_LAT_CYC);
        snprintf(name, sizeof name, "[AR8] access %d, deselected meanwhile: the same FAULT", access);
        ck (name, fault_with_a_running_clock(), 1);

        reset_the_datapath();
        dut->sel_i = 1;
        run_clocks(1);
        clocks_until(3);
        snprintf(name, sizeof name, "[AR8] access %d, answering after a reset: repaired", access);
        ck (name, state() == 3 && mm.regs[0x08] == EXP08 && mm.regs[0x09] == EXP09, 1);
    }
}

// ================================================================== //
// AR9  an answer that comes around the limit or after it (#1227)      //
// ================================================================== //
void AutoRepairHarness::a_late_answer_is_never_taken_for_another() {
    printf("[AR9] an answer from %ld to %ld clocks after its access\n", LATE_FIRST, LATE_LAST);
    const long open0 = mm.den_while_open;
    long in_time = 0;        // answered before the limit, and steering with the right words
    long given_up = 0;       // FAULT kept over a deselection and a new selection
    long neither = 0;
    for (int access = 1; access <= VERIFY_ACCESSES + REPAIR_ACCESSES; access++)
        for (long late = LATE_FIRST; late <= LATE_LAST; late += LATE_STEP) {
            select_a_wrong_divider();
            reach_the_unanswered_access(access, static_cast<int>(late));
            for (long clocks = 0; state() != 6 && state() != 3 && clocks < REPAIR_MAX_CLOCKS; clocks++) run_clocks(1);
            const bool faulted = state() == 6;
            dut->sel_i = 0;
            run_clocks(2);
            dut->sel_i = 1;
            run_clocks(1);
            if (!faulted) clocks_until(3);
            run_clocks(LATE_LAST);
            const bool right = mm.regs[0x08] == EXP08 && mm.regs[0x09] == EXP09;
            if (faulted && fault_with_a_running_clock()) given_up++;
            else if (!faulted && state() == 3 && right) in_time++;
            else neither++;
            reset_the_datapath();
        }
    printf("  %ld answers in time, %ld given up\n", in_time, given_up);
    ck ("[AR9] answers in time and too late both seen", in_time > 0 && given_up > 0, 1);
    ck ("[AR9] neither repaired nor in FAULT", neither, 0);
    ck ("[AR9] accesses begun in an open one", mm.den_while_open - open0, 0);
}

int AutoRepairHarness::run() {
    reset_and_defaults();

    repair_off_flags_the_mismatch_and_writes_nothing();
    repair_on_emits_the_xapp888_rmw_sequence();
    repair_on_never_disturbs_a_correct_config();
    the_other_plans_registers_are_flagged();
    a_repaired_clock_follows_the_phase_steps();
    each_bit_alone_is_the_dividers_or_is_kept();
    a_deselection_waits_for_the_end_of_the_repair();
    a_relock_that_never_comes_ends_at_idle();
    an_mmcm_that_never_answers_ends_at_fault();
    a_late_answer_is_never_taken_for_another();

    printf("======================================================================\n");
    printf("KL_mmcm_drp_servo auto_repair, division %d: %ld checks, %ld failures\n", DIVISION_TB, checks, fails);
    return fails ? 1 : 0;
}

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    const milan::tb::Model<VKL_mmcm_drp_servo> model;
    AutoRepairHarness harness(model.get());
    return harness.run();
}
