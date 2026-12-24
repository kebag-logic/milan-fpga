// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_mmcm_drp_servo: the phase runner's seam, clock by clock.
//
// The phase runner (ps_runner, the PSCLK side of u_batch_hs) is due to move
// into its own module, with its reset synchroniser left in the servo. This
// bench records what the servo and the MMCM see of the runner before it
// moves, so that the change that moves it shows the same PSEN, PSDONE and
// status on the same clocks. It reads only ports and the servo's own
// registers (ps_seam_probes.vlt), never the runner's, so it runs unchanged
// after the move.
//
//   PS1  the PSCLK phase swept against clk_i, two batches at each phase,
//        sixteen phases for each of three PSCLKs: the product's 200 MHz
//        idelay clock, an unrelated 197 MHz clock whose phase slides, and an
//        unrelated 83 MHz clock slower than clk_i. The second batch is sent
//        as soon as the first's handshake returns. Busy rises one PSCLK
//        after the handshake's acknowledge, and both cross into clk_i, so
//        only a PSCLK slower than clk_i lets the servo see the acknowledge a
//        clock before busy: that batch is sent while the runner is busy and
//        waits in the runner's pending slot. A zero-delay simulation sees
//        only the order of the edges, so phases between the same two edges
//        behave alike.
//   PS2  a reset with a batch in the handshake, in the middle of a batch,
//        and with a batch in the pending slot.
//   PS3  PSDONE on the watchdog's last PSCLK, then one PSCLK later.
//   PS4  a batch still running when a repair starts; the lock back on the
//        relock deadline's clock, then one clock later.
//
// clk_i runs at the product's 100 MHz, and the servo at its silicon
// parameters otherwise: the window is 512 ms, so the PI
// does not move the trim while the bench works. The bench writes the batch
// accumulator (acc_r) itself, to send a batch of the size and on the clock
// it chooses. The last line before the tally is a digest of every port the
// runner drives or reads, and of the status word, on every clock edge.

#include "VKL_mmcm_drp_servo.h"
#include "VKL_mmcm_drp_servo___024root.h"
#include "verilated.h"
#include "../../common/verilator_harness.hpp"
#include "mmcm_model.h"
#include <cstdio>
#include <cstdint>
#include <functional>
#include <utility>
#include <vector>

namespace {

constexpr double kHalfClkFs = 5000e3;             //! clk_i 100 MHz
constexpr double kHalfIdelayFs = 2500e3;          //! the idelay PSCLK, 200 MHz
constexpr double kHalfLooseFs = 0.5e15 / 197e6;   //! a PSCLK unrelated to clk_i
constexpr double kHalfSlowFs = 0.5e15 / 83e6;     //! one slower than clk_i
constexpr double kBasePpm = -10.64;
constexpr double kHalfAudioFs = 0.5 * (1e15 / 24.576e6) * (1.0 - kBasePpm * 1e-6);
//! PS1 steps the PSCLK phase through one PSCLK period in this many steps,
//! for each PSCLK
constexpr int kPhases = 16;
constexpr double kPs1HalfFs[] = {kHalfIdelayFs, kHalfLooseFs, kHalfSlowFs};
constexpr int kPs1Runs = kPhases * 3;
//! the servo's states (status_o[2:0]) and DRP states (dstate_r) the bench waits on
constexpr int kStIdle = 0;
constexpr int kStRepair = 2;
constexpr int kStAcquire = 3;
constexpr int kStFault = 6;
constexpr int kDQuiesce = 5;
constexpr int kDRelock = 9;
//! a batch is {PSINCDEC, count[13:0]}; the servo sends its count << 9
constexpr int kAccShift = 9;
constexpr long kGuardClocks = 1L << 20;

//! what the runner did, in PSCLK edges counted from the start of the run,
//! and what the servo sent it, in clk_i edges
struct Trace {
    std::vector<long> psen_at;     //! the PSCLK edge of each PSEN
    std::vector<int> psen_dir;     //! its PSINCDEC
    std::vector<long> done_at;     //! each PSCLK edge the runner sees PSDONE on
    std::vector<long> sent_ps;     //! the PSCLK count at each batch the servo sent
    std::vector<uint32_t> sent;    //! that batch, {PSINCDEC, count}
    long sent_steps = 0;
    std::vector<std::pair<long, bool> > busy_at;   //! the PSCLK count and busy, each clk_i edge
    long wide = 0;                 //! PSEN high on two PSCLK edges running
    long rst_rise_ps = -1;         //! the PSCLK count when mmcm_rst_o rose
    long owed() const { return sent_steps - static_cast<long>(done_at.size()); }
};

class PsSeamHarness {
 public:
    explicit PsSeamHarness(VKL_mmcm_drp_servo* model) : dut(model) {}
    int run();

 private:
    void ck(const char* w, long got, long exp);

    // ---- the clock wheel and what it records ------------------------
    void tick_one();
    void on_clk_rise();
    void on_ps_rise();
    void fold(uint64_t v);
    void clk_rise();
    void clocks(long n) { for (long i = 0; i < n; i++) clk_rise(); }
    bool clock_until(const std::function<bool()>& at, long budget);

    // ---- the servo ---------------------------------------------------
    VKL_mmcm_drp_servo___024root* root() const { return dut->rootp; }
    int state() const { return static_cast<int>(dut->status_o & 7u); }
    bool busy() const { return ((dut->status_o >> 6) & 1u) != 0; }
    bool fault() const { return ((dut->status_o >> 7) & 1u) != 0; }
    bool drp_fault() const { return ((dut->status_o >> 8) & 1u) != 0; }
    bool verified() const { return ((dut->status_o >> 3) & 1u) != 0; }
    bool sending() const { return root()->KL_mmcm_drp_servo__DOT__hs_send_r != 0; }
    int dstate() const { return root()->KL_mmcm_drp_servo__DOT__dstate_r; }
    long relock_left() const { return root()->KL_mmcm_drp_servo__DOT__relock_r; }
    bool lock_seen() const { return (root()->KL_mmcm_drp_servo__DOT__locked_sync_r >> 1) & 1u; }

    void reset_servo(double phase_fs, double half_ps = kHalfIdelayFs);
    void set_config(bool good);
    bool engage(bool repair, bool good_config);
    void send_now(int steps);
    void arm(int steps);
    bool run_until_quiet();
    long busy_gaps(const Trace& t) const;
    void apply_reset();

    // ---- the cases ---------------------------------------------------
    struct PhaseRun {
        bool raced = false;
        bool batches_ok = false;
        long gap_between = -1;
        std::vector<long> gaps_within;
    };
    PhaseRun run_phase(double phase_fs, double half_ps);
    void phase_swept();
    double raced_phase_fs = 0;
    double raced_half_ps = kHalfIdelayFs;
    long reset_case(const char* tag, const std::function<void()>& aim);
    void reset_with_a_batch_pending();
    void watchdog_boundary();
    void batch_running_when_a_repair_starts();
    struct RelockTry {
        long first_seen_left = -1;   //! relock_r on the clock the lock was first seen
        bool seen_at_deadline = false;
    };
    RelockTry relock_try(long lead);
    void relock_deadline();

    VKL_mmcm_drp_servo* dut;
    MmcmModel mm;
    Trace tr;
    long checks = 0;
    long fails = 0;
    uint64_t digest = 0xcbf29ce484222325ull;   //! FNV-1a 64

    double t_fs = 0;
    double next_i = kHalfClkFs;
    double half_ps_fs = kHalfIdelayFs;
    //! busy crosses into clk_i through two flops: a batch's busy is graded
    //! from this many PSCLK edges, two clk_i periods, after its first PSEN
    long sync_ps_edges = 4;
    double next_p = kHalfIdelayFs;
    double next_a = 12345e3;
    double base_a = 12345e3;
    long clk_edges = 0;
    long ps_edges = 0;
    bool lock_cut = false;          //! the bench holds LOCKED low
    bool prev_psen = false;
    bool prev_send = false;
    bool prev_rst = false;
    std::function<void()> before_clk_rise;
};

void PsSeamHarness::ck(const char* w, long got, long exp) {
    checks++;
    if (got != exp) { fails++; printf("  [FAIL] %s got=%ld exp=%ld\n", w, got, exp); }
    else            printf("  [ ok ] %s = %ld\n", w, got);
}

void PsSeamHarness::fold(uint64_t v) {
    for (int i = 0; i < 8; i++) {
        digest ^= (v >> (8 * i)) & 0xFFu;
        digest *= 0x100000001b3ull;
    }
}

//! one clk_i rising edge, after the servo has taken it: the batches it
//! sent, whether busy covered every step owed, and the MMCM reset
void PsSeamHarness::on_clk_rise() {
    clk_edges++;
    mm.dclk_edge(dut->drp_addr_o, dut->drp_en_o, dut->drp_we_o, dut->drp_di_o,
                 dut->mmcm_rst_o);
    dut->drp_do_i = mm.dout;
    dut->drp_rdy_i = mm.drdy;
    dut->mmcm_locked_i = mm.locked && !lock_cut;
    if (sending() && !prev_send) {
        const uint32_t b = root()->KL_mmcm_drp_servo__DOT__hs_data_r;
        tr.sent.push_back(b);
        tr.sent_ps.push_back(ps_edges);
        tr.sent_steps += b & 0x3FFFu;
    }
    prev_send = sending();
    tr.busy_at.emplace_back(ps_edges, busy());
    if (dut->mmcm_rst_o && !prev_rst) tr.rst_rise_ps = ps_edges;
    prev_rst = dut->mmcm_rst_o;
    fold((1ull << 40) | (static_cast<uint64_t>(dut->status_o & 0x3FFu))
         | (static_cast<uint64_t>(dut->mmcm_rst_o) << 10) | (static_cast<uint64_t>(sending()) << 11));
}

//! one PSCLK rising edge, after the runner has taken it: its PSEN and the
//! PSDONE it saw on this edge
void PsSeamHarness::on_ps_rise() {
    ps_edges++;
    if (dut->ps_en_o) {
        tr.psen_at.push_back(ps_edges);
        tr.psen_dir.push_back(dut->ps_incdec_o);
        if (prev_psen) tr.wide++;
    }
    prev_psen = dut->ps_en_o;
    fold((2ull << 40) | (static_cast<uint64_t>(dut->ps_en_o) << 2)
         | (static_cast<uint64_t>(dut->ps_incdec_o) << 1) | dut->ps_done_i);
    mm.psclk_edge(dut->ps_en_o, dut->ps_incdec_o, dut->mmcm_rst_o);
    dut->ps_done_i = mm.psdone;
}

void PsSeamHarness::tick_one() {
    if (next_i <= next_p && next_i <= next_a) {
        t_fs = next_i;
        next_i += kHalfClkFs;
        if (!dut->clk_i && before_clk_rise) before_clk_rise();
        dut->clk_i ^= 1;
        if (dut->clk_i) dut->ptp_now_i = static_cast<uint64_t>(t_fs / 1e6);
        dut->eval();
        if (dut->clk_i) on_clk_rise();
    } else if (next_p <= next_a) {
        t_fs = next_p;
        next_p += half_ps_fs;
        dut->ps_clk_i ^= 1;
        //! the runner takes ps_done_i as the model left it on the last edge
        if (dut->ps_clk_i && dut->ps_done_i) tr.done_at.push_back(ps_edges + 1);
        dut->eval();
        if (dut->ps_clk_i) on_ps_rise();
    } else {
        t_fs = next_a;
        base_a += kHalfAudioFs;
        next_a = base_a + mm.audio_adj_fs;
        if (next_a <= t_fs) next_a = t_fs + 1e3;
        dut->clk_audio_i ^= 1;
        dut->eval();
    }
}

void PsSeamHarness::clk_rise() {
    const long e = clk_edges;
    while (clk_edges == e) tick_one();
}

bool PsSeamHarness::clock_until(const std::function<bool()>& at, long budget) {
    for (long c = 0; c < budget; c++) {
        if (at()) return true;
        clk_rise();
    }
    return at();
}

//! the servo and the runner in reset, PSCLK moved to rise `phase_fs` after
//! clk_i, then released. The phase moves while both are held, so the jump
//! in PSCLK is never seen.
void PsSeamHarness::reset_servo(double phase_fs, double half_ps) {
    dut->rst_n = 0;
    dut->sel_i = 0;
    dut->ref_locked_i = 0;
    lock_cut = false;
    mm.ps_lat = kPsdonePsclkCycles;
    clocks(8);
    dut->ps_clk_i = 0;
    dut->eval();
    half_ps_fs = half_ps;
    sync_ps_edges = static_cast<long>(2 * kHalfClkFs / half_ps + 0.999);
    next_p = t_fs + 2 * half_ps + phase_fs;
    clocks(8);
    dut->rst_n = 1;
    clocks(4);
}

//! CLKOUT0 as the servo expects it, or a wrong divider a repair rewrites
void PsSeamHarness::set_config(bool good) {
    mm.regs[0x08] = good ? 0x0595 : 0x1234;
    mm.regs[0x09] = good ? 0x0080 : 0x8700;
}

//! select a locked reference and wait for ACQUIRE; whether it came
bool PsSeamHarness::engage(bool repair, bool good_config) {
    set_config(good_config);
    dut->auto_repair_i = repair;
    dut->sel_i = 1;
    dut->ref_locked_i = 1;
    return clock_until([this] { return state() == kStAcquire || state() == kStFault; },
                       kGuardClocks) && state() == kStAcquire;
}

//! the servo sends a batch of `steps` (a negative count increments) on the
//! next clock it may, and the bench clocks until it has
void PsSeamHarness::send_now(int steps) {
    const size_t n = tr.sent.size();
    clock_until([this] { return !sending() && !busy(); }, kGuardClocks);
    arm(steps);
    clock_until([this, n] { return tr.sent.size() > n; }, kGuardClocks);
}

//! load the accumulator so that the servo sends `steps` on the first clock
//! its handshake and the runner's busy allow
void PsSeamHarness::arm(int steps) {
    root()->KL_mmcm_drp_servo__DOT__acc_r = static_cast<uint32_t>(steps * (1 << kAccShift));
}

//! clock until every step sent is done and busy has stayed low 16 clocks
bool PsSeamHarness::run_until_quiet() {
    long low = 0;
    for (long c = 0; c < kGuardClocks; c++) {
        low = (tr.owed() <= 0 && !busy() && !sending()) ? low + 1 : 0;
        if (low >= 16) return true;
        clk_rise();
    }
    return false;
}

//! clk_i edges inside a batch that read MCSRV_STAT busy low: from
//! sync_ps_edges after the batch's first PSEN to its last PSDONE
long PsSeamHarness::busy_gaps(const Trace& t) const {
    long gaps = 0;
    size_t first = 0;
    for (uint32_t b : t.sent) {
        const size_t n = b & 0x3FFFu;
        if (n == 0 || first + n > t.psen_at.size() || first + n > t.done_at.size()) break;
        const long from = t.psen_at[first] + sync_ps_edges;
        const long to = t.done_at[first + n - 1];
        for (const auto& [ps, high] : t.busy_at) gaps += (ps >= from && ps <= to && !high) ? 1 : 0;
        first += n;
    }
    return gaps;
}

void PsSeamHarness::apply_reset() {
    dut->rst_n = 0;
    clocks(8);
    dut->rst_n = 1;
}

// ================================================================== //
// PS1  the PSCLK phase swept                                          //
// ================================================================== //
PsSeamHarness::PhaseRun PsSeamHarness::run_phase(double phase_fs, double half_ps) {
    PhaseRun r;
    reset_servo(phase_fs, half_ps);
    tr = Trace();
    if (!engage(false, true)) return r;
    send_now(3);
    arm(-2);
    clock_until([this] { return tr.sent.size() >= 2; }, kGuardClocks);
    const bool quiet = run_until_quiet();
    const std::vector<int> dirs = {0, 0, 0, 1, 1};
    r.batches_ok = quiet && tr.psen_dir == dirs && tr.wide == 0 && tr.done_at.size() == 5;
    if (!r.batches_ok) return r;
    r.raced = tr.sent_ps[1] < tr.done_at[2];
    for (int i : {0, 1, 3}) r.gaps_within.push_back(tr.psen_at[i + 1] - tr.done_at[i]);
    r.gap_between = tr.psen_at[3] - tr.done_at[2];
    return r;
}

void PsSeamHarness::phase_swept() {
    printf("[PS1] the PSCLK phase swept: two batches, the second sent as soon as it may\n");
    const long viol0 = mm.ps_viol;
    int ok = 0;
    int raced = 0;
    long gaps_off = 0;
    long busy_low = 0;
    for (int k = 0; k < kPs1Runs; k++) {
        const double half = kPs1HalfFs[k / kPhases];
        const double phase = 2 * half * (k % kPhases) / kPhases;
        const PhaseRun r = run_phase(phase, half);
        printf("  [i]    PSCLK %3.0f MHz %+5.0f ps: %s, sent to first PSEN %ld PSCLK, "
               "gaps %ld %ld %ld, between %ld\n", 0.5e9 / half, phase / 1e3,
               r.raced ? "raced" : "apart",
               tr.psen_at.empty() || tr.sent_ps.empty() ? -1 : tr.psen_at[0] - tr.sent_ps[0],
               r.gaps_within.size() == 3 ? r.gaps_within[0] : -1,
               r.gaps_within.size() == 3 ? r.gaps_within[1] : -1,
               r.gaps_within.size() == 3 ? r.gaps_within[2] : -1, r.gap_between);
        ok += r.batches_ok ? 1 : 0;
        busy_low += busy_gaps(tr);
        for (long g : r.gaps_within) gaps_off += (g == 1) ? 0 : 1;
        if (r.raced) {
            if (raced == 0) {
                raced_phase_fs = phase;
                raced_half_ps = half;
            }
            raced++;
        }
    }
    ck("[PS1] at some phases the second batch is sent while the runner is busy, "
       "at others not (premise)", raced > 0 && raced < kPs1Runs, 1);
    ck("[PS1] every phase: five PSEN, each one PSCLK wide, in the batches' directions", ok,
       kPs1Runs);
    ck("[PS1] every phase: no PSEN while a shift is in flight", mm.ps_viol - viol0, 0);
    ck("[PS1] every phase: each next PSEN of a batch comes on the PSCLK after its PSDONE",
       gaps_off, 0);
    ck("[PS1] every phase: MCSRV_STAT busy covers each batch to its last PSDONE", busy_low, 0);
}

// ================================================================== //
// PS2  a reset with a batch pending                                   //
// ================================================================== //
//! aim, reset, then a fresh batch; returns the PSEN the runner gave after
//! the reset had crossed into PSCLK (its synchroniser passes two edges)
long PsSeamHarness::reset_case(const char* tag, const std::function<void()>& aim) {
    char w[200];
    const long viol0 = mm.ps_viol;
    aim();
    const long reset_ps = ps_edges;
    apply_reset();
    //! the status flops are reset with the servo, so four clocks on busy
    //! and fault read only what the runner has done since
    clocks(4);
    snprintf(w, sizeof w, "[PS2] %s: busy and fault read 0 after the reset", tag);
    ck(w, static_cast<long>(busy() || fault()), 0);
    clocks(12);
    long late = 0;
    for (long at : tr.psen_at) late += (at > reset_ps + 2) ? 1 : 0;
    tr = Trace();
    const bool up = engage(false, true);
    send_now(3);
    const bool quiet = run_until_quiet();
    snprintf(w, sizeof w, "[PS2] %s: a fresh batch after the reset runs whole", tag);
    ck(w, static_cast<long>(up && quiet && tr.psen_at.size() == 3
                            && mm.ps_viol == viol0), 1);
    return late;
}

void PsSeamHarness::reset_with_a_batch_pending() {
    printf("[PS2] a reset with a batch in the handshake, mid-batch, and in the slot\n");
    bool in_flight = false;
    long late = reset_case("a batch in the handshake", [this, &in_flight] {
        reset_servo(0);
        tr = Trace();
        engage(false, true);
        send_now(3);
        clocks(1);   //! the request toggles the clock after the batch is sent
        in_flight = sending() && tr.psen_at.empty();
    });
    ck("[PS2] a batch in the handshake: it was sent and not yet answered when the reset "
       "came (premise)", static_cast<long>(in_flight), 1);
    ck("[PS2] a batch in the handshake: no PSEN once the reset reached the runner", late, 0);
    late = reset_case("mid-batch", [this] {
        reset_servo(0);
        tr = Trace();
        engage(false, true);
        send_now(8);
        clock_until([this] { return tr.psen_at.size() >= 2; }, kGuardClocks);
    });
    ck("[PS2] mid-batch: no PSEN once the reset reached the runner", late, 0);
    bool slotted = false;
    late = reset_case("a batch in the pending slot", [this, &slotted] {
        reset_servo(raced_phase_fs, raced_half_ps);
        tr = Trace();
        engage(false, true);
        send_now(3);
        arm(-2);
        clock_until([this] { return tr.sent.size() >= 2 && !sending(); }, kGuardClocks);
        clocks(2);
        slotted = tr.owed() > 2;
    });
    ck("[PS2] a batch in the pending slot: the first batch still ran when the reset came "
       "(premise)", static_cast<long>(slotted), 1);
    ck("[PS2] a batch in the pending slot: no PSEN once the reset reached the runner", late, 0);
}

// ================================================================== //
// PS3  PSDONE at the watchdog                                         //
// ================================================================== //
void PsSeamHarness::watchdog_boundary() {
    printf("[PS3] PSDONE on the watchdog's last PSCLK, then one PSCLK later\n");
    const long tout = root()->KL_mmcm_drp_servo__DOT__PS_TOUT_CYC_P;
    reset_servo(0);
    tr = Trace();
    engage(false, true);
    mm.ps_lat = static_cast<int>(tout);
    send_now(3);
    run_until_quiet();
    ck("[PS3] PSDONE on the watchdog's last PSCLK: all three steps", static_cast<long>(tr.psen_at.size()), 3);
    ck("[PS3] PSDONE on the watchdog's last PSCLK: no fault", static_cast<long>(fault()), 0);
    tr = Trace();
    mm.ps_lat = static_cast<int>(tout) + 1;
    send_now(3);
    clocks(4 * (tout + 32));
    ck("[PS3] PSDONE one PSCLK later: the batch ends at its first step",
       static_cast<long>(tr.psen_at.size()), 1);
    ck("[PS3] PSDONE one PSCLK later: MCSRV_STAT[7] reads the fault", static_cast<long>(fault()), 1);
    ck("[PS3] PSDONE one PSCLK later: busy falls", static_cast<long>(busy()), 0);
    tr = Trace();
    mm.ps_lat = kPsdonePsclkCycles;
    send_now(3);
    clocks(256);
    ck("[PS3] after the fault the runner still runs a batch, and the fault holds",
       static_cast<long>(tr.psen_at.size() == 3 && fault()), 1);
    apply_reset();
    clocks(16);
    ck("[PS3] a reset clears the fault", static_cast<long>(fault()), 0);
}

// ================================================================== //
// PS4  the runner against a repair                                    //
// ================================================================== //
void PsSeamHarness::batch_running_when_a_repair_starts() {
    printf("[PS4] a batch still running when a repair starts\n");
    constexpr int kSteps = 300;
    reset_servo(0);
    tr = Trace();
    engage(false, true);
    const long rst0 = mm.ps_during_drp_rst;
    send_now(kSteps);
    clocks(4);
    dut->sel_i = 0;
    clock_until([this] { return state() == kStIdle; }, 64);
    long quiesce_ps = -1;
    before_clk_rise = [this, &quiesce_ps] {
        if (quiesce_ps < 0 && dstate() == kDQuiesce) quiesce_ps = ps_edges;
    };
    const bool up = engage(true, false);
    before_clk_rise = nullptr;
    const long last_done = tr.done_at.empty() ? -1 : tr.done_at.back();
    ck("[PS4] the repair began while the batch ran (premise)",
       static_cast<long>(quiesce_ps >= 0 && quiesce_ps < last_done), 1);
    ck("[PS4] the batch ran whole", static_cast<long>(tr.psen_at.size()), kSteps);
    ck("[PS4] the MMCM reset rose only after the batch's last PSDONE",
       static_cast<long>(tr.rst_rise_ps > last_done), 1);
    ck("[PS4] no PSEN while the MMCM is held in reset", mm.ps_during_drp_rst - rst0, 0);
    ck("[PS4] the repair then completes: verified, ACQUIRE", static_cast<long>(up && verified()), 1);
}

//! a repair whose relock the bench holds off, and lets come `lead` clocks
//! before relock_r reaches 0
PsSeamHarness::RelockTry PsSeamHarness::relock_try(long lead) {
    RelockTry r;
    reset_servo(0);
    tr = Trace();
    lock_cut = true;
    set_config(false);
    dut->auto_repair_i = 1;
    dut->sel_i = 1;
    dut->ref_locked_i = 1;
    clock_until([this, lead] { return dstate() == kDRelock && relock_left() <= lead; },
                kGuardClocks);
    lock_cut = false;
    before_clk_rise = [this, &r] {
        if (dstate() != kDRelock) return;
        if (r.first_seen_left < 0 && lock_seen()) r.first_seen_left = relock_left();
        if (relock_left() == 0) r.seen_at_deadline = lock_seen();
    };
    clock_until([this] { return state() != kStRepair; }, kGuardClocks);
    before_clk_rise = nullptr;
    return r;
}

void PsSeamHarness::relock_deadline() {
    printf("[PS4] the lock back on the relock deadline's clock, then one clock later\n");
    long lead = 8;
    RelockTry r = relock_try(lead);
    if (r.first_seen_left >= 0) lead -= r.first_seen_left;
    r = relock_try(lead);
    printf("  [i]    the lock let back %ld clocks before the deadline is first seen with "
           "%ld clocks left\n", lead, r.first_seen_left);
    ck("[PS4] the lock first seen on the relock deadline's clock (premise)",
       static_cast<long>(r.first_seen_left == 0 && r.seen_at_deadline), 1);
    ck("[PS4] lock on the deadline's clock: verified, no DRP fault, ACQUIRE",
       static_cast<long>(verified() && !drp_fault() && state() == kStAcquire), 1);
    relock_try(lead - 1);
    ck("[PS4] lock one clock late: DRP fault, FAULT state",
       static_cast<long>(drp_fault() && state() == kStFault), 1);
}

int PsSeamHarness::run() {
    dut->ref_rate_valid_i = 1;
    dut->phc_slew_active_i = 0;
    dut->ref_rate_ns_i = 0;
    dut->ps_invert_i = 0;
    dut->mmcm_locked_i = 1;
    reset_servo(0);
    phase_swept();
    reset_with_a_batch_pending();
    watchdog_boundary();
    batch_running_when_a_repair_starts();
    relock_deadline();
    printf("-- [PSSEAM] digest 0x%016llx over %ld clk_i and %ld PSCLK edges\n",
           static_cast<unsigned long long>(digest), clk_edges, ps_edges);
    printf("======================================================================\n");
    printf("KL_mmcm_drp_servo phase runner seam: %ld checks, %ld failures\n", checks, fails);
    return fails ? 1 : 0;
}

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    const milan::tb::Model<VKL_mmcm_drp_servo> model;
    PsSeamHarness harness(model.get());
    return harness.run();
}
