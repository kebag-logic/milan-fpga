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
//        behave alike. Every run's edges at the seam are compared with the
//        ones recorded before the move (ps_seam_ps1.txt).
//   PS2  a reset with a batch in the handshake, three and two PSCLK edges
//        before a PSEN in the middle of a batch, and with a batch in the
//        pending slot.
//   PS3  PSDONE on the watchdog's last PSCLK, then one PSCLK later.
//   PS4  a batch still running when a repair starts; the lock back on the
//        relock deadline's clock, then one clock later.
//
// clk_i runs at the product's 100 MHz, and the servo at its silicon
// parameters otherwise: the window is 512 ms, so the PI does not move the
// trim while the bench works. The bench writes the batch accumulator
// (acc_r) itself, to send a batch of the size and on the clock it chooses.
// The last check compares a digest with the one recorded before the move:
// on every clk_i edge the whole status word, mmcm_rst_o, the handshake's
// send and its payload; on every PSCLK edge PSEN, PSINCDEC and PSDONE.

#include "VKL_mmcm_drp_servo.h"
#include "VKL_mmcm_drp_servo___024root.h"
#include "verilated.h"
#include "../../common/verilator_harness.hpp"
#include "mmcm_model.h"
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdint>
#include <fstream>
#include <functional>
#include <map>
#include <sstream>
#include <string>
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
constexpr int kRates = 3;
constexpr double kPs1HalfFs[kRates] = {kHalfIdelayFs, kHalfLooseFs, kHalfSlowFs};
constexpr int kPs1Runs = kPhases * kRates;
//! the servo's states (status_o[2:0]) and the DRP state (dstate_r) the bench waits on
constexpr int kStIdle = 0;
constexpr int kStRepair = 2;
constexpr int kStAcquire = 3;
constexpr int kStFault = 6;
constexpr int kDQuiesce = 5;

//! MCSRV_STAT's fields, decoded from a saved word so a check can judge the
//! edge it was sampled on rather than the bench's current one
int status_state(uint32_t status) { return static_cast<int>(status & 7u); }
bool status_verified(uint32_t status) { return ((status >> 3) & 1u) != 0; }
bool status_drp_fault(uint32_t status) { return ((status >> 8) & 1u) != 0; }
//! a relock the wait accepted: ACQUIRE, verified, no DRP fault
bool relocked(uint32_t status) {
    return status_state(status) == kStAcquire && status_verified(status) && !status_drp_fault(status);
}
//! a relock the wait gave up on: FAULT, with the DRP fault
bool relock_failed(uint32_t status) { return status_state(status) == kStFault && status_drp_fault(status); }
//! a batch is {PSINCDEC, count[13:0]}; the servo sends its count << 9
constexpr int kAccShift = 9;
constexpr uint32_t kIncrement = 1u << 14;
//! PS1's two batches: three steps down, then two up
constexpr uint32_t kBatchA = 3;
constexpr uint32_t kBatchB = kIncrement | 2;
constexpr long kGuardClocks = 1L << 20;
//! RELOCK_TOUT_P's default in the servo's parameter list: the specified
//! post-repair wait for LOCKED, which the bench counts itself
constexpr long kRelockClocks = 1L << 17;
//! the PSCLK side's reset reaches the runner on the third PSCLK edge after
//! rst_n falls: the two flops of its synchroniser, then the runner's own edge
constexpr long kResetPsEdges = 3;
//! the digest of the run before the move, Verilator 5.050 (README)
constexpr uint64_t kRecordedDigest = 0x71a18b4430f56e2cull;

using Levels = std::vector<std::pair<long, bool> >;   //! a level per clk_i edge, with its PSCLK count

//! what the runner did, in PSCLK edges counted from the start of the run,
//! and what the servo sent it and read back, on each clk_i edge
struct Trace {
    std::vector<long> psen_at;     //! the PSCLK edge of each PSEN
    std::vector<int> psen_dir;     //! its PSINCDEC
    std::vector<long> done_at;     //! each PSCLK edge the runner sees PSDONE on
    std::vector<long> sent_ps;     //! the PSCLK count at each batch the servo sent
    std::vector<uint32_t> sent;    //! that batch, {PSINCDEC, count}
    std::vector<long> ack_ps;      //! the PSCLK count at each handshake acknowledge
    long sent_steps = 0;
    Levels busy_at;                //! MCSRV_STAT[6], each clk_i edge
    Levels fault_at;               //! MCSRV_STAT[7], each clk_i edge
    //! the clk_i side's edges in order, each with the PSCLK count before it
    std::vector<std::pair<long, std::string> > clk_events;
    long wide = 0;                 //! PSEN high on two PSCLK edges running
    std::vector<long> rst_rise_ps; //! the PSCLK count at each rise of mmcm_rst_o
    long rst_fall_clk = -1;        //! the clk_i edge mmcm_rst_o last fell on
    long rst_owed_clocks = 0;      //! clk_i edges with mmcm_rst_o high and steps owed
    long owed() const { return sent_steps - static_cast<long>(done_at.size()); }
};

//! the index of the `k`-th clk_i edge (from 1) after PSCLK edge `ps`: a
//! clk_i edge that carries a PSCLK count of `ps` or more came after it
long nth_clk_after(const Levels& levels, long ps, int k) {
    for (size_t i = 0; i < levels.size(); i++)
        if (levels[i].first >= ps && --k == 0) return static_cast<long>(i);
    return -1;
}

//! the index of the first clk_i edge from `from` whose level is `high`
long first_level(const Levels& levels, long from, bool high) {
    for (size_t i = static_cast<size_t>(std::max(from, 0L)); i < levels.size(); i++)
        if (levels[i].second == high) return static_cast<long>(i);
    return -1;
}

class PsSeamHarness {
 public:
    explicit PsSeamHarness(VKL_mmcm_drp_servo* model) : dut(model) {}
    int run();

 private:
    void ck(const std::string& w, long got, long exp);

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
    int state() const { return status_state(dut->status_o); }
    bool busy() const { return ((dut->status_o >> 6) & 1u) != 0; }
    bool fault() const { return ((dut->status_o >> 7) & 1u) != 0; }
    bool drp_fault() const { return status_drp_fault(dut->status_o); }
    bool verified() const { return status_verified(dut->status_o); }
    bool sending() const { return root()->KL_mmcm_drp_servo__DOT__hs_send_r != 0; }
    int dstate() const { return root()->KL_mmcm_drp_servo__DOT__dstate_r; }
    bool lock_seen() const { return (root()->KL_mmcm_drp_servo__DOT__locked_sync_r >> 1) & 1u; }

    void reset_servo(double phase_fs, double half_ps = kHalfIdelayFs);
    void set_config(bool good);
    bool engage(bool repair, bool good_config);
    void send_now(int steps);
    void arm(int steps);
    bool run_until_quiet();
    long busy_gaps(const Trace& t) const;
    void apply_reset();
    void reset_after_ps(long drop_ps);

    // ---- PS1 and its record ------------------------------------------
    struct PhaseRun {
        bool raced = false;
        bool batches_ok = false;
        long gap_between = -1;
        std::vector<long> gaps_within;
    };
    PhaseRun run_phase(double phase_fs, double half_ps);
    static std::string run_key(double half_ps, double phase_fs);
    std::string timeline(const Trace& t) const;
    std::map<std::string, std::string> read_timelines(const std::string& path);
    bool write_timelines(const std::string& path,
                         const std::vector<std::pair<std::string, std::string> >& runs);
    long grade_timelines(const std::vector<std::pair<std::string, std::string> >& runs);
    void phase_swept();
    double raced_phase_fs = 0;
    double raced_half_ps = kHalfIdelayFs;
    bool raced_found = false;

    // ---- PS2 to PS4 ----------------------------------------------------
    long reset_case(const char* tag, const std::function<long()>& aim);
    long mid_batch_case(const char* tag, long before, long* due, bool* aimed);
    void reset_with_a_batch_pending();
    void watchdog_boundary();
    void fault_holds_to_the_reset(long tout);
    void batch_running_when_a_repair_starts();
    struct RelockTry {
        long release_clk = -1;   //! the clk_i edge that released the MMCM reset
        long deadline_clk = -1;  //! D: the relock wait's last clk_i edge
        long seen_clk = -1;      //! the first clk_i edge the servo sees the lock on
        long exit_clk = -1;      //! the clk_i edge the servo left REPAIR on
        uint32_t on_exit = 0;    //! MCSRV_STAT as that edge left it
        uint32_t after_exit = 0; //! and as the next edge left it
    };
    RelockTry relock_try(long late);
    void relock_deadline();

    VKL_mmcm_drp_servo* dut;
    MmcmModel mm;
    Trace tr;
    Trace reset_trace;              //! the trace of PS2's last aim, up to its fresh batch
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
    long lock_release_clk = -1;     //! ...until after this clk_i edge
    long rst_drop_ps = -1;          //! the bench drops rst_n just after this PSCLK edge
    long rst_dropped_ps = -1;       //! ...and did, after this one
    bool prev_psen = false;
    bool prev_send = false;
    bool prev_rst = false;
    bool prev_busy = false;
    std::function<void()> before_clk_rise;
};

void PsSeamHarness::ck(const std::string& w, long got, long exp) {
    checks++;
    if (got != exp) { fails++; printf("  [FAIL] %s got=%ld exp=%ld\n", w.c_str(), got, exp); }
    else            printf("  [ ok ] %s = %ld\n", w.c_str(), got);
}

void PsSeamHarness::fold(uint64_t v) {
    for (int i = 0; i < 8; i++) {
        digest ^= (v >> (8 * i)) & 0xFFu;
        digest *= 0x100000001b3ull;
    }
}

//! one clk_i rising edge, after the servo has taken it: the MMCM model, the
//! batches the servo sent and their acknowledges, its status, and the MMCM
//! reset against the steps still owed
void PsSeamHarness::on_clk_rise() {
    clk_edges++;
    mm.dclk_edge(dut->drp_addr_o, dut->drp_en_o, dut->drp_we_o, dut->drp_di_o,
                 dut->mmcm_rst_o);
    dut->drp_do_i = mm.dout;
    dut->drp_rdy_i = mm.drdy;
    if (lock_release_clk == clk_edges) lock_cut = false;
    dut->mmcm_locked_i = mm.locked && !lock_cut;
    const uint32_t payload = root()->KL_mmcm_drp_servo__DOT__hs_data_r;
    if (sending() && !prev_send) {
        char token[16];
        snprintf(token, sizeof token, "s=%04x", payload);
        tr.sent.push_back(payload);
        tr.sent_ps.push_back(ps_edges);
        tr.sent_steps += payload & 0x3FFFu;
        tr.clk_events.emplace_back(ps_edges, token);
    }
    if (!sending() && prev_send) {
        tr.ack_ps.push_back(ps_edges);
        tr.clk_events.emplace_back(ps_edges, "a");
    }
    prev_send = sending();
    if (busy() != prev_busy) tr.clk_events.emplace_back(ps_edges, busy() ? "B" : "b");
    prev_busy = busy();
    tr.busy_at.emplace_back(ps_edges, busy());
    tr.fault_at.emplace_back(ps_edges, fault());
    if (dut->mmcm_rst_o && !prev_rst) tr.rst_rise_ps.push_back(ps_edges);
    if (!dut->mmcm_rst_o && prev_rst) tr.rst_fall_clk = clk_edges;
    if (dut->mmcm_rst_o && tr.owed() > 0) tr.rst_owed_clocks++;
    prev_rst = dut->mmcm_rst_o;
    fold((1ull << 56) | (static_cast<uint64_t>(payload & 0x7FFFu) << 34)
         | (static_cast<uint64_t>(sending()) << 33) | (static_cast<uint64_t>(dut->mmcm_rst_o) << 32)
         | dut->status_o);
}

//! one PSCLK rising edge, after the runner has taken it: its PSEN and the
//! PSDONE it saw on this edge; then rst_n, when the bench aims a reset here
void PsSeamHarness::on_ps_rise() {
    ps_edges++;
    if (dut->ps_en_o) {
        tr.psen_at.push_back(ps_edges);
        tr.psen_dir.push_back(dut->ps_incdec_o);
        if (prev_psen) tr.wide++;
    }
    prev_psen = dut->ps_en_o;
    fold((2ull << 56) | (static_cast<uint64_t>(dut->ps_en_o) << 2)
         | (static_cast<uint64_t>(dut->ps_incdec_o) << 1) | dut->ps_done_i);
    mm.psclk_edge(dut->ps_en_o, dut->ps_incdec_o, dut->mmcm_rst_o);
    dut->ps_done_i = mm.psdone;
    if (rst_drop_ps == ps_edges) {
        dut->rst_n = 0;
        rst_dropped_ps = ps_edges;
    }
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
    lock_release_clk = -1;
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

//! hold the servo in reset for eight clk_i edges, rst_n dropped just after
//! PSCLK edge `drop_ps`, or just after the next one when that has passed
void PsSeamHarness::reset_after_ps(long drop_ps) {
    rst_drop_ps = std::max(drop_ps, ps_edges + 1);
    while (dut->rst_n) tick_one();
    rst_drop_ps = -1;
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
    //! the race is read before any other verdict, so a defect elsewhere
    //! does not move the aim of PS2's slot case
    r.raced = tr.sent.size() >= 2 && tr.done_at.size() >= 3 && tr.sent_ps[1] < tr.done_at[2];
    const std::vector<int> dirs = {0, 0, 0, 1, 1};
    r.batches_ok = quiet && tr.sent == std::vector<uint32_t>{kBatchA, kBatchB}
                   && tr.psen_dir == dirs && tr.wide == 0 && tr.done_at.size() == 5;
    if (!r.batches_ok) return r;
    for (int i : {0, 1, 3}) r.gaps_within.push_back(tr.psen_at[i + 1] - tr.done_at[i]);
    r.gap_between = tr.psen_at[3] - tr.done_at[2];
    return r;
}

//! a PS1 run's name in the record: its PSCLK in MHz and its phase in ps
std::string PsSeamHarness::run_key(double half_ps, double phase_fs) {
    char key[32];
    snprintf(key, sizeof key, "%.0f %+ld", 0.5e9 / half_ps, std::lround(phase_fs / 1e3));
    return key;
}

//! one run's edges at the seam, in the order they happened, each a letter
//! and its PSCLK count from the first batch's send: s a batch sent (with
//! its payload), a its acknowledge, e a PSEN, d a PSDONE, B and b MCSRV_STAT
//! busy rising and falling. A clk_i edge's event carries the count of the
//! PSCLK edges before it, so it sorts after the PSCLK edge of that count
std::string PsSeamHarness::timeline(const Trace& t) const {
    if (t.sent_ps.empty()) return "none";
    const long base = t.sent_ps[0];
    std::vector<std::pair<long, std::string> > all;
    for (long at : t.psen_at) all.emplace_back(2 * at, "e");
    for (long at : t.done_at) all.emplace_back(2 * at, "d");
    for (const auto& [ps, token] : t.clk_events)
        if (ps >= base) all.emplace_back(2 * ps + 1, token);
    std::stable_sort(all.begin(), all.end(),
                     [](const auto& a, const auto& b) { return a.first < b.first; });
    std::string line;
    for (const auto& [key, token] : all) {
        const long at = key / 2 - base;
        line += (line.empty() ? "" : " ") + token.substr(0, 1) + std::to_string(at) + token.substr(1);
    }
    return line;
}

//! the path a +name=PATH argument gives, or empty when there is none
std::string plus_path(const std::string& name) {
    const std::string arg = Verilated::commandArgsPlusMatch((name + "=").c_str());
    return arg.empty() ? arg : arg.substr(name.size() + 2);
}

//! the timelines in a record file, by run; empty when it cannot be read
std::map<std::string, std::string> PsSeamHarness::read_timelines(const std::string& path) {
    std::map<std::string, std::string> recorded;
    std::ifstream in(path);
    std::string line;
    while (std::getline(in, line)) {
        if (line.empty() || line[0] == '#') continue;
        std::istringstream words(line);
        std::string mhz;
        std::string phase;
        words >> mhz >> phase;
        std::string rest;
        std::getline(words, rest);
        recorded[mhz + " " + phase] = rest.empty() ? rest : rest.substr(1);
    }
    return recorded;
}

//! write `runs` to `path` as the new record; false when the file could not
//! be opened, written or closed
bool PsSeamHarness::write_timelines(const std::string& path,
                                    const std::vector<std::pair<std::string, std::string> >& runs) {
    std::ofstream out(path);
    out << "# sim_ps_seam PS1: the phase runner's seam edges at each PSCLK (MHz) and phase (ps),\n"
           "# recorded before plan M4 moves the runner (+ps1_record=). The move must reproduce them.\n";
    for (const auto& [key, line] : runs) out << key << " " << line << "\n";
    out.close();
    return static_cast<bool>(out);
}

//! the runs whose timeline is not the recorded one, per PSCLK, each checked
//! by name; the first mismatch of each PSCLK is printed. The record is the
//! file +ps1_expect= names; with +ps1_record=FILE the runs are written there
//! first and graded against the file read back, so a failed write fails PS1
long PsSeamHarness::grade_timelines(const std::vector<std::pair<std::string, std::string> >& runs) {
    const std::string rec = plus_path("ps1_record");
    if (!rec.empty() && !write_timelines(rec, runs))
        printf("  [i]    the PS1 record could not be written to %s\n", rec.c_str());
    const std::map<std::string, std::string> recorded =
        read_timelines(rec.empty() ? plus_path("ps1_expect") : rec);
    long off_total = 0;
    for (int rate = 0; rate < kRates; rate++) {
        long off = 0;
        for (int k = rate * kPhases; k < (rate + 1) * kPhases; k++) {
            const auto it = recorded.find(runs[k].first);
            if (it != recorded.end() && it->second == runs[k].second) continue;
            if (off++ == 0)
                printf("  [i]    PSCLK %s ps: %s\n         recorded: %s\n", runs[k].first.c_str(),
                       runs[k].second.c_str(), it == recorded.end() ? "none" : it->second.c_str());
        }
        char w[160];
        snprintf(w, sizeof w, "[PS1] %.0f MHz: every phase's sends, acknowledges, PSEN, PSDONE "
                 "and busy edges are the recorded ones", 0.5e9 / kPs1HalfFs[rate]);
        ck(w, off, 0);
        off_total += off;
    }
    return off_total;
}

void PsSeamHarness::phase_swept() {
    printf("[PS1] the PSCLK phase swept: two batches, the second sent as soon as it may\n");
    const long viol0 = mm.ps_viol;
    int ok = 0;
    int raced = 0;
    long gaps_off = 0;
    long busy_low = 0;
    std::vector<std::pair<std::string, std::string> > runs;
    for (int k = 0; k < kPs1Runs; k++) {
        const double half = kPs1HalfFs[k / kPhases];
        const double phase = 2 * half * (k % kPhases) / kPhases;
        const PhaseRun r = run_phase(phase, half);
        runs.emplace_back(run_key(half, phase), timeline(tr));
        ok += r.batches_ok ? 1 : 0;
        busy_low += busy_gaps(tr);
        for (long g : r.gaps_within) gaps_off += (g == 1) ? 0 : 1;
        if (r.raced && !raced_found) {
            raced_phase_fs = phase;
            raced_half_ps = half;
            raced_found = true;
        }
        raced += r.raced ? 1 : 0;
    }
    ck("[PS1] at some phases the second batch is sent while the runner is busy, "
       "at others not (premise)", raced > 0 && raced < kPs1Runs, 1);
    ck("[PS1] every phase: five PSEN, each one PSCLK wide, in the batches' directions", ok,
       kPs1Runs);
    ck("[PS1] every phase: no PSEN while a shift is in flight", mm.ps_viol - viol0, 0);
    ck("[PS1] every phase: each next PSEN of a batch comes on the PSCLK after its PSDONE",
       gaps_off, 0);
    ck("[PS1] every phase: MCSRV_STAT busy covers each batch to its last PSDONE", busy_low, 0);
    grade_timelines(runs);
}

// ================================================================== //
// PS2  a reset with a batch pending                                   //
// ================================================================== //
//! aim, then reset with rst_n dropped just after the PSCLK edge `aim`
//! returns, then a fresh batch. Returns how many PSEN came once the reset
//! had reached the runner, kResetPsEdges PSCLK edges after rst_n fell;
//! reset_trace keeps the aim's trace
long PsSeamHarness::reset_case(const char* tag, const std::function<long()>& aim) {
    const std::string p = std::string("[PS2] ") + tag + ": ";
    const long viol0 = mm.ps_viol;
    reset_after_ps(aim());
    //! the status flops are reset with the servo, so four clocks on busy
    //! and fault read only what the runner has done since
    clocks(4);
    ck(p + "busy and fault read 0 after the reset", static_cast<long>(busy() || fault()), 0);
    clocks(12);
    long late = 0;
    for (long at : tr.psen_at) late += (at >= rst_dropped_ps + kResetPsEdges) ? 1 : 0;
    reset_trace = tr;
    tr = Trace();
    const bool up = engage(false, true);
    send_now(3);
    const bool quiet = run_until_quiet();
    ck(p + "a fresh batch after the reset runs whole",
       static_cast<long>(up && quiet && tr.psen_at.size() == 3 && mm.ps_viol == viol0), 1);
    return late;
}

//! an eight-step batch whose third PSEN is due on PSCLK edge `*due`, one
//! step period after its second; rst_n is dropped just after edge
//! *due - `before`. *aimed says the batch was sent whole and had run its
//! second step, with its third still owed, before that edge
long PsSeamHarness::mid_batch_case(const char* tag, long before, long* due, bool* aimed) {
    return reset_case(tag, [this, before, due, aimed] {
        reset_servo(0);
        tr = Trace();
        const bool up = engage(false, true);
        send_now(8);
        const bool second = clock_until([this] { return tr.psen_at.size() >= 2; }, kGuardClocks);
        *due = second ? 2 * tr.psen_at[1] - tr.psen_at[0] : -1;
        *aimed = up && second && tr.sent == std::vector<uint32_t>{8} && tr.psen_at.size() == 2
                 && ps_edges < *due - before;
        return *due - before;
    });
}

void PsSeamHarness::reset_with_a_batch_pending() {
    printf("[PS2] a reset with a batch in the handshake, mid-batch, and in the slot\n");
    bool aimed = false;
    long late = reset_case("a batch in the handshake", [this, &aimed] {
        reset_servo(0);
        tr = Trace();
        const bool up = engage(false, true);
        send_now(3);
        clocks(1);   //! the request toggles the clock after the batch is sent
        aimed = up && tr.sent == std::vector<uint32_t>{kBatchA} && sending() && tr.psen_at.empty();
        return -1L;
    });
    ck("[PS2] a batch in the handshake: it was sent and not yet answered when the reset "
       "came (premise)", static_cast<long>(aimed), 1);
    ck("[PS2] a batch in the handshake: no PSEN once the reset reached the runner", late, 0);
    long due = -1;
    late = mid_batch_case("mid-batch, rst_n three PSCLK edges before a PSEN", kResetPsEdges,
                          &due, &aimed);
    ck("[PS2] mid-batch, rst_n three PSCLK edges before a PSEN: an eight-step batch had run "
       "two steps (premise)", static_cast<long>(aimed), 1);
    ck("[PS2] mid-batch, rst_n three PSCLK edges before a PSEN: that PSEN and every later "
       "one never come", late, 0);
    late = mid_batch_case("mid-batch, rst_n two PSCLK edges before a PSEN", kResetPsEdges - 1,
                          &due, &aimed);
    const bool came = std::count(reset_trace.psen_at.begin(), reset_trace.psen_at.end(), due) == 1;
    ck("[PS2] mid-batch, rst_n two PSCLK edges before a PSEN: an eight-step batch had run "
       "two steps (premise)", static_cast<long>(aimed), 1);
    ck("[PS2] mid-batch, rst_n two PSCLK edges before a PSEN: that PSEN still comes, and "
       "no later one", static_cast<long>(came && late == 0), 1);
    late = reset_case("a batch in the pending slot", [this, &aimed] {
        reset_servo(raced_phase_fs, raced_half_ps);
        tr = Trace();
        const bool up = engage(false, true);
        send_now(3);
        arm(-2);
        const bool both = clock_until([this] { return tr.sent.size() >= 2 && !sending(); },
                                      kGuardClocks);
        clocks(2);
        aimed = up && both && raced_found && tr.sent == std::vector<uint32_t>{kBatchA, kBatchB}
                && tr.ack_ps.size() == 2 && tr.done_at.size() < 3;
        return -1L;
    });
    ck("[PS2] a batch in the pending slot: both batches sent and acknowledged, the first "
       "unfinished, when the reset came (premise)", static_cast<long>(aimed), 1);
    ck("[PS2] a batch in the pending slot: no PSEN once the reset reached the runner", late, 0);
}

// ================================================================== //
// PS3  PSDONE at the watchdog                                         //
// ================================================================== //
//! After the late PSDONE the runner's watchdog fires on PSCLK edge
//! PSEN + tout + 1, and the runner idles on the edge after; each crosses
//! into clk_i through two flops, so MCSRV_STAT shows it on the second clk_i
//! edge after. Then a later batch, and MCSRV_STAT[7] must read the fault on
//! every clk_i edge from its rise to the reset that clears it
void PsSeamHarness::fault_holds_to_the_reset(long tout) {
    tr = Trace();
    mm.ps_lat = static_cast<int>(tout) + 1;
    send_now(3);
    clocks(4 * (tout + 32));
    const long psen = tr.psen_at.empty() ? -1 : tr.psen_at[0];
    const long fire = psen + tout + 1;
    ck("[PS3] PSDONE one PSCLK later: it came tout + 2 PSCLKs after the PSEN (premise)",
       static_cast<long>(!tr.done_at.empty() && tr.done_at[0] - psen == tout + 2), 1);
    ck("[PS3] PSDONE one PSCLK later: the batch ends at its first step",
       static_cast<long>(tr.psen_at.size()), 1);
    const long fault_rise = first_level(tr.fault_at, 0, true);
    ck("[PS3] PSDONE one PSCLK later: MCSRV_STAT[7] rises on the second clk_i edge after the "
       "watchdog's PSCLK edge", static_cast<long>(fault_rise >= 0
                                                 && fault_rise == nth_clk_after(tr.fault_at, fire, 2)), 1);
    const long busy_fall = first_level(tr.busy_at, nth_clk_after(tr.busy_at, psen, 1), false);
    ck("[PS3] PSDONE one PSCLK later: busy falls on the second clk_i edge after the runner "
       "idles", static_cast<long>(busy_fall >= 0
                                  && busy_fall == nth_clk_after(tr.busy_at, fire + 1, 2)), 1);
    mm.ps_lat = kPsdonePsclkCycles;
    send_now(3);
    clocks(256);
    ck("[PS3] after the fault the runner still runs a batch whole",
       static_cast<long>(tr.psen_at.size() == 4 && tr.done_at.size() >= 4), 1);
    long lows = 0;
    for (size_t i = static_cast<size_t>(std::max(fault_rise, 0L)); i < tr.fault_at.size(); i++)
        lows += tr.fault_at[i].second ? 0 : 1;
    ck("[PS3] MCSRV_STAT[7] reads the fault on every clk_i edge from its rise to the reset",
       fault_rise >= 0 ? lows : -1, 0);
    apply_reset();
    clocks(16);
    ck("[PS3] a reset clears the fault", static_cast<long>(fault()), 0);
}

void PsSeamHarness::watchdog_boundary() {
    printf("[PS3] PSDONE on the watchdog's last PSCLK, then one PSCLK later\n");
    const long tout = root()->KL_mmcm_drp_servo__DOT__PS_TOUT_CYC_P;
    reset_servo(0);
    tr = Trace();
    const bool up = engage(false, true);
    mm.ps_lat = static_cast<int>(tout);
    send_now(3);
    const bool quiet = run_until_quiet();
    long on_time = 0;
    for (size_t i = 0; i < tr.psen_at.size() && i < tr.done_at.size(); i++)
        on_time += (tr.done_at[i] - tr.psen_at[i] == tout + 1) ? 1 : 0;
    ck("[PS3] PSDONE on the watchdog's last PSCLK: tout + 1 PSCLKs after each PSEN (premise)",
       on_time, 3);
    ck("[PS3] PSDONE on the watchdog's last PSCLK: the batch finishes, all three steps",
       static_cast<long>(up && quiet && tr.psen_at.size() == 3 && tr.done_at.size() == 3), 1);
    long faulted = 0;
    for (const auto& [ps, high] : tr.fault_at) faulted += high ? 1 : 0;
    ck("[PS3] PSDONE on the watchdog's last PSCLK: no fault on any clk_i edge", faulted, 0);
    fault_holds_to_the_reset(tout);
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
    ck("[PS4] the batch ran whole: 300 PSEN, each answered",
       static_cast<long>(tr.psen_at.size() == kSteps && tr.done_at.size() == kSteps), 1);
    ck("[PS4] the MMCM reset rose once, after the batch's last PSDONE",
       static_cast<long>(tr.rst_rise_ps.size() == 1 && tr.rst_rise_ps[0] > last_done), 1);
    ck("[PS4] no clk_i edge holds the MMCM in reset with steps owed", tr.rst_owed_clocks, 0);
    ck("[PS4] no PSEN while the MMCM is held in reset", mm.ps_during_drp_rst - rst0, 0);
    ck("[PS4] the repair then completes: verified, ACQUIRE", static_cast<long>(up && verified()), 1);
}

//! a repair whose relock the bench gives back on its own count. The relock
//! wait's last clk_i edge D is kRelockClocks + 1 edges after the edge that
//! released the MMCM reset. LOCKED crosses into the servo through two flops,
//! so given back after edge D - 3 it is first seen on edge D; `late` 1 gives
//! it back one edge later
PsSeamHarness::RelockTry PsSeamHarness::relock_try(long late) {
    RelockTry r;
    reset_servo(0);
    tr = Trace();
    lock_cut = true;
    set_config(false);
    dut->auto_repair_i = 1;
    dut->sel_i = 1;
    dut->ref_locked_i = 1;
    if (!clock_until([this] { return tr.rst_fall_clk >= 0; }, kGuardClocks)) return r;
    r.release_clk = tr.rst_fall_clk;
    r.deadline_clk = r.release_clk + 1 + kRelockClocks;
    lock_release_clk = r.deadline_clk - 3 + late;
    before_clk_rise = [this, &r] {
        if (r.seen_clk < 0 && lock_seen()) r.seen_clk = clk_edges + 1;
    };
    clock_until([this] { return state() != kStRepair; }, 2 * kRelockClocks);
    r.exit_clk = clk_edges;
    r.on_exit = dut->status_o;
    clk_rise();
    r.after_exit = dut->status_o;
    clocks(3);
    before_clk_rise = nullptr;
    return r;
}

void PsSeamHarness::relock_deadline() {
    printf("[PS4] the lock back on the relock deadline's clock, then one clock later\n");
    const RelockTry r = relock_try(0);
    printf("  [i]    the MMCM reset released on clk_i edge %ld, the deadline D on %ld, the lock "
           "seen on %ld, REPAIR left on %ld\n", r.release_clk, r.deadline_clk, r.seen_clk, r.exit_clk);
    ck("[PS4] lock on the deadline's clock: the servo first sees it on edge D (premise)",
       static_cast<long>(r.release_clk >= 0 && r.seen_clk == r.deadline_clk), 1);
    ck("[PS4] lock on the deadline's clock: ACQUIRE on edges D and D + 1, verified, no DRP fault",
       static_cast<long>(r.exit_clk == r.deadline_clk && relocked(r.on_exit) && relocked(r.after_exit)), 1);
    const RelockTry late = relock_try(1);
    ck("[PS4] lock one clock late: the servo first sees it on edge D + 1 (premise)",
       static_cast<long>(late.release_clk >= 0 && late.seen_clk == late.deadline_clk + 1), 1);
    ck("[PS4] lock one clock late: FAULT on edges D and D + 1, with the DRP fault",
       static_cast<long>(late.exit_clk == late.deadline_clk && relock_failed(late.on_exit)
                         && relock_failed(late.after_exit)), 1);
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
    ck("[PSSEAM] the digest over every edge is the one recorded before the move",
       static_cast<long>(digest == kRecordedDigest), 1);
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
