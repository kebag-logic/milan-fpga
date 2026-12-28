/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 *
 * The lower classes' bound at the MAC TX trunk (#1106, #1118), graded on the
 * trunk from the control merge down as milan_datapath ranks it
 * (trunk_wrap.sv): ctl_tx_mux puts the protocol processor above MAAP, the
 * control lane passes the product's frame FIFO (KL_ctl_tx_fifo, #1115) and
 * IFG gasket, gptp_ctl_mux puts gPTP above the control lane and adp_tx_mux
 * puts class A above both, its lower lane behind the product's lower-frame
 * gate (KL_mac_tx_gate, #1118). docs/fpga/FPGA_DESIGN.md, "How long a gPTP
 * or control frame waits", states the terms and the bounds; its section 1.2
 * states the watchdog windows and their margins.
 *
 * Time is 50 MHz datapath cycles; T, the class A interval, is 125 us. One
 * model is built for each shipping image's MAC figures (the AX7101's and the
 * Arty's, from the builder's export through gate_export.py), and each runs
 * the rates its image carries. The MAC is modelled as its store-and-forward
 * FIFO is built (sw/litex/milan_soc.py, LiteX PacketFIFO): ten frame slots
 * (its param_depth of eight, PacketFIFO's one and the buffered output
 * register) and 513 beats of payload. A frame takes a slot on its last beat
 * and holds it until its line time ends; while all ten are taken the MAC
 * refuses every beat, a first beat or not. A beat is charged when the MAC takes it and
 * freed for every eight payload octets sent after the preamble and start
 * delimiter. A frame is sent only once all of it is in, and each costs its
 * octets plus the FCS, preamble, start delimiter and gap at the line rate.
 * When a frame's line time ends the model flips the gate's frame-end toggle.
 *
 * The sources, each one at 1 Gb/s and 100 Mb/s:
 *   class A  138-octet frames, as many as fit in 75% of T on the line (the
 *            builder's admission, 74.6% and 72.6% here), one beat a cycle;
 *   control  the processor, backlogged, fed one octet a cycle into 8-octet
 *            beats (nine cycles a beat, the mailbox and processor packers),
 *            and MAAP, 64-octet frames below it at ctl_tx_mux; the frame FIFO
 *            offers each frame whole, one beat a cycle, and the gasket holds
 *            512 cycles after each frame;
 *   gPTP     90-octet frames, one beat a cycle (the plane's frame FIFO).
 * The runs, each at both rates:
 *   T  class A at every interval start; the processor a long-to-short mix
 *      of 1,518, 576, 1,518 and 64 octets, MAAP every fourth interval; gPTP
 *      every other interval at a phase that sweeps it;
 *   W  thirteen 576-octet control frames, then 1,514-octet ones. On the cycle
 *      after the first of those starts into the MAC, one gPTP frame is
 *      offered and the class A releases begin. Without the gate the short
 *      frames filled the MAC ahead of both lower classes;
 *   O  T's lower sources, and class A as an adversary: a 60-octet frame on
 *      the cycle after the gate opens, while the interval's admission lasts.
 *      A gate that counted class A frames would stay shut;
 *   B  the review's trace (#1135 round 1): the MAC empty, eleven 384-octet
 *      then six 1,514-octet processor frames from cycle 0, nine cycles a
 *      beat between frames too; at cycle 7,002 one gPTP frame and the first
 *      of fourteen class A releases 6,250 cycles apart, four 234-octet frames
 *      each. The frame FIFO fills and holds ctl_tx_mux's beat for the wait
 *      of the frame at its head.
 *   R  the MAC takes every beat it is offered; the processor backlogged with
 *      1,514-octet frames, one class A frame an interval at a phase that
 *      sweeps it, and one released the cycle after the MAC takes a control
 *      frame's first beat. Class A must wait at most one lower frame's
 *      beats, one a cycle: the frame FIFO stores each control frame whole,
 *      so a frame in flight holds the trunk for its 190 beats and not its
 *      1,702-cycle fill.
 *   P  as R, the processor one beat a cycle: the gasket's 512 cycles after
 *      each frame fill the frame FIFO, which refuses ctl_tx_mux, and class A
 *      arrives during that backpressure;
 *   A  the class A bursts of both shipping shapes behind a maximum lower
 *      frame that has just started into an empty MAC: 1x1, one CRF PDU (8
 *      beats) and one AAF PDU (30 beats); 8x8, one CRF and eight AAF PDUs.
 *      Each PDU's hand-over is graded against the same burst alone: every
 *      PDU of both shapes waits at most the lower frame's beats;
 *   A9 A with nine slots, one short of the MAC's, as a stress case: 8x8 is
 *      then ten frames for nine slots, so its last AAF PDU waits for the
 *      lower frame's slot, inside the AAF spare at 1 Gb/s and past it at
 *      100 Mb/s, where the row is not covered;
 *   K  the MAC's capacity: the line held, twelve CRF PDUs back to back. The
 *      MAC takes ten whole and refuses the next one's first beat; then the
 *      line runs and every PDU leaves;
 *   V  the link guard's reset while a lower frame is whole in the MAC: a
 *      recovery of at least 1,000 clocks that loses the MAC's frames, so the
 *      lower frame's end never comes. The gate is closed on every clock of
 *      it, no lower frame starts in it, class A is not gated, and the gate
 *      opens on the clock after it with no frame end.
 *   M  T_egress (#1121): a record committed behind everything that can be ahead
 *      of it. First a run of maximum control frames, so that at 100 Mb/s the
 *      last of them is in the MAC at the commit, behind class A; then the
 *      frame FIFO full of the shortest records the mailbox driver sends, one
 *      more it refuses, a maximum record behind that, and the rings: for an
 *      SRP record the rest of its own ring in the shortest; for another
 *      channel's, committed last, the whole SRP ring, the SRP records MRP
 *      allows during the wait, each a maximum frame, and every other channel's
 *      ring in its sender's shortest. Class A comes at every interval start,
 *      in the frame size that fills its admission best, at 125 phases, and
 *      the gPTP plane's six frames from the commit. The record's last octet
 *      must leave the line within CTRL_LOOP_T_EGRESS_<rate>_US, or
 *      CTRL_LOOP_T_EGRESS_OTHER_<rate>_US, of the commit. The rings, the
 *      senders' shortest records and both figures are read from the
 *      firmware's headers. +fifo_record= fills the FIFO with shorter records,
 *      as if one of its writers sent them. +no_egress leaves this run out, and
 *      the output says so.
 *   N  a counters notice behind the mailbox (#1252): alone in an idle path, and
 *      behind the frame FIFO full of the shortest records the mailbox driver
 *      sends, class A and gPTP as in M. Two notices are a second apart on the
 *      line if the second wait is not shorter than the first by more than
 *      AECP_COUNTERS_WAIT_MS leaves over a second and the ms that a departure
 *      stamp leaves out. The wait runs from the notice's last beat into the
 *      control path to its last octet on the line. +notice_apart= grades another
 *      wait than the firmware's.
 * Each gPTP and control frame waits from the cycle its first beat is valid at
 * gptp_ctl_mux (a control frame's at the gasket's output) to the cycle the
 * MAC takes that beat, and must start within
 *   gPTP     W = S + D + (floor(W / T) + 1) x 0.75 T
 *   control  W = S + D + G + (floor(W / T) + 1) x 0.75 T,
 * D the lower frame the gate lets ahead of it: a maximum frame's line time,
 * its fill, one beat a cycle, and the gate's opening after it (the frame-end
 * toggle's synchroniser, the fill of an 8-channel AAF PDU, the largest class
 * A frame, into an empty MAC, and the grant); G six gPTP frames, each with
 * its line time, fill and opening; and S the class A that can still be
 * queued from earlier intervals when the wait starts. S is C - 0.75 T, C the
 * class A ahead of a lower frame when the gate admits it, the smallest
 * solution of C = (floor((C + D) / T) + 1) x 0.75 T; at 1 Gb/s it is 0. The
 * bounds #1112 gave, the MAC's whole buffer as backlog, are printed beside.
 *
 * Every frame is tracked from the cycle its first beat is accepted: each beat
 * the MAC takes must be that frame's beat, data, keep and last, every frame
 * accepted must leave, in order, and a run ends only with the path empty
 * (the frame FIFO, the gasket and both merges offer nothing). Also graded in
 * every run: class A takes every contested boundary at adp_tx_mux and gPTP
 * every one at gptp_ctl_mux, the control lane keeps leaving, and no watchdog
 * (ctl_tx_mux, gptp_ctl_mux, adp_tx_mux) reports a stall or closes a frame;
 * at 100 Mb/s a wait runs across more than one class A release; the MAC
 * never holds a second lower frame, the gate opens within its lag of a lower
 * frame's end and never before it, and the gate never times out or sticks,
 * its timeout over the run's longest stay. Once, from the windows the wrapper
 * is built with: they are the ones milan_datapath builds, the gasket's gap is
 * its default, each window is over the longest stretch a legal load makes at
 * its merge at both rates, and adp_tx_mux's is over gptp_ctl_mux's (the
 * stagger of two merges that share an open frame); the gate's timeout, count
 * top and frame are derived as milan_datapath derives them, and the slots and
 * payload are milan_soc.py's depths.
 *
 * Exit 0 = pass, non-zero = fail.
 */

#include "Vadp_tx_trunk.h"
#include "verilated.h"
#include "../../common/verilator_harness.hpp"
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <deque>
#include <fstream>
#include <regex>
#include <sstream>
#include <string>
#include <vector>

namespace {

constexpr long kIntervalCyc = 6250;     //! T, 125 us at 50 MHz
constexpr long kCycPerUs = 50;
constexpr long kAdmittedPct = 75;       //! the class A admission
constexpr long kIntervals = 48;         //! intervals with releases
constexpr long kDrainCyc = 40 * kIntervalCyc;
constexpr int kMaxFrameBytes = 1518;    //! a maximum tagged frame less its FCS
constexpr int kLongCtlBytes = 1514;     //! the processor's largest slot
constexpr int kMidCtlBytes = 576;
constexpr int kSmallCtlBytes = 64;
constexpr int kMaapBytes = 64;
constexpr int kClassABytes = 138;
constexpr int kTinyClassABytes = 60;    //! O's adversary, a minimum frame
constexpr int kAafBytes = 240;          //! an 8-channel AAF PDU, 30 beats
constexpr int kCrfBytes = 64;           //! a CRF PDU, 8 beats
constexpr int kGptpBytes = 90;          //! the plane's longest, Announce or Follow_Up
constexpr int kWarmFrames = 13;         //! W's 576-octet frames ahead of the long ones
constexpr int kCtlFrames = 400;
constexpr long kPackerCycPerBeat = 9;   //! eight octets a cycle each, then the hand-off
constexpr int kGptpPerWait = 6;         //! G's frame count
//! the store-and-forward FIFO as LiteX builds it: _MAC_TX_SF_PARAM_DEPTH
//! frames, plus PacketFIFO's one and the buffered FIFO's output register,
//! and _MAC_TX_SF_PAYLOAD_DEPTH beats plus that register's (milan_soc.py's
//! _mac_tx_egress_octets counts both so; S reads both depths there)
constexpr size_t kMacSlots = 8 + 2;
constexpr long kMacPayloadBeats = 512 + 1;
//! the nine slots the bench modelled before (#1137 round 1): a conservative
//! stress case, one slot short of the MAC's, run beside A's bursts only
constexpr size_t kStressSlots = kMacSlots - 1;
//! cycles from a lower frame's last octet to the gate open: the frame-end
//! toggle's three synchroniser stages and the gate's register
constexpr long kGateLagCyc = 4;
//! #773's spares (MEDIA_CLOCK_FOLLOWING.md), in cycles: AAF and CRF at 8x8
constexpr long kAafSpare8Cyc = 18912 / 20;
constexpr long kCrfSpare8Cyc = 15326 / 20;
constexpr long kOctetUnits = 16;        //! line accounting in sixteenths of an octet
//! B: the review's trace
constexpr int kTraceMidFrames = 11;
constexpr int kTraceMidBytes = 384;
constexpr int kTraceLongFrames = 6;
constexpr long kTraceStart = 7002;
constexpr long kTraceReleases = 14;
constexpr long kTraceFramesPerRelease = 4;
constexpr int kTraceClassABytes = 234;
//! V: the recovery's shortest length, 20 us
constexpr long kRecoveryCyc = 1000;
//! M: the class A phases it sweeps, the maximum control frames ahead of the
//! FIFO's fill, the FIFO's beats, and the SRP records MRP allows in one wait
//! (egress_bound.py, SRP_COMMITS: three a participant, two applications on two
//! interfaces)
constexpr long kPhases = 125;
constexpr int kLongFirst = 8;
constexpr long kFifoBeats = 256;
constexpr size_t kSrpCommits = 12;
constexpr int kNoticeBytes = 174;       //! a GET_COUNTERS response, 32 counters

//! E, _mac_tx_egress_octets(8, crossed): every beat the MAC's buffers hold
//! (its datapath crossing, the store-and-forward FIFO and the core's crossing
//! and stages, each output register included), the framing of every frame
//! those beats can belong to, and one maximum envelope frame on the line.
//! #1112's bounds took it all as backlog; with the gate it is not a term of
//! the bounds, and the bounds below are printed beside the ones it gave. It
//! is still the longest the MAC can refuse a beat, adp_tx_mux's stretch
constexpr long kCdcBeats = 16 + 1;
constexpr long kSfBeats = 512 + 1;
constexpr long kCoreBeats = 32 + 2;
constexpr long kBacklogFrames = kCdcBeats + 8 + 2 + kCoreBeats;
constexpr long kBacklogOctets = (kCdcBeats + kSfBeats + kCoreBeats) * 8
                                + kBacklogFrames * (60 + 4 + 8 + 12) + (2000 + 8 + 12);
static_assert(kBacklogOctets == 11656, "E as milan_soc.py states it at 8-octet beats");

//! a rate's line in sixteenths of an octet a cycle (2.5 and 0.25 octets), and
//! M's class A frame at it: whole frames of it come nearest the
//! admission, and leave the gate the fewest openings
struct Rate { const char* name; long units_per_cycle; long mbps; int a_bytes; };
constexpr Rate kRates[] = {{"1 Gb/s", 40, 1000, kAafBytes}, {"100 Mb/s", 4, 100, 1147}};

//! the rates a MAC runs, by its slowest: GMII's 1000 Mb/s alone, MII's 10 and
//! 100, a crossed 10/100/1000 MAC's 100 and 1000 (milan_soc.py's
//! _PHY_MODEL_MIN_MBPS)
bool mac_runs(long min_mbps, const Rate& r) {
    const bool mii = min_mbps < 100;
    return r.mbps >= min_mbps && !(mii && r.mbps > 100);
}

enum Src { kA = 0, kG = 1, kC = 2, kQ = 3, kSrcs = 4 };
constexpr uint8_t kTag[kSrcs] = {0xAA, 0x66, 0xCC, 0x99};
const char* const kName[kSrcs] = {"class A", "gPTP", "control", "MAAP"};

long line_units(int bytes) { return (std::max(bytes, 60) + 4 + 8 + 12) * kOctetUnits; }
double line_cyc(int bytes, const Rate& r) { return double(line_units(bytes)) / double(r.units_per_cycle); }
int beats_of(int bytes) { return (bytes + 7) / 8; }
uint8_t keep_of(int bytes, int beat) {
    const int tail = bytes - 8 * beat;
    return uint8_t(tail >= 8 ? 0xFFu : (1u << tail) - 1u);
}

//! W, the smallest solution of W = D + (floor(W / T) + 1) x 0.75 T
double bound_cyc(double d) {
    const double a = double(kIntervalCyc * kAdmittedPct) / 100.0;
    double w = d + a;
    for (int i = 0; i < 1000; i++) {
        const double next = d + (std::floor(w / double(kIntervalCyc)) + 1.0) * a;
        if (next == w) break;
        w = next;
    }
    return w;
}

//! the gate's opening after a lower frame: its lag, the fill of the largest
//! class A frame the datapath sends (an 8-channel AAF PDU) into an empty MAC,
//! and the grant
double opening() { return double(kGateLagCyc + beats_of(kAafBytes) + 1); }

//! S, the class A queued from earlier intervals when a wait starts: C less
//! one interval's admission, C the smallest solution of
//! C = (floor((C + D) / T) + 1) x 0.75 T
double spill(double d) {
    const double a = double(kIntervalCyc * kAdmittedPct) / 100.0;
    double c = a;
    for (int i = 0; i < 1000; i++) {
        const double next = (std::floor((c + d) / double(kIntervalCyc)) + 1.0) * a;
        if (next == c) break;
        c = next;
    }
    return c - a;
}

//! E at a rate, in cycles
double backlog_cyc(const Rate& r) { return double(kBacklogOctets * kOctetUnits) / double(r.units_per_cycle); }

//! the two bounds at a rate, in cycles, the gate's and #1112's, and the spill
struct Bounds { long gptp; long ctl; long gptp_1112; long ctl_1112; double spill; };
Bounds bounds_at(const Rate& r) {
    const double d = line_cyc(kMaxFrameBytes, r) + beats_of(kMaxFrameBytes) + opening();
    const double g = kGptpPerWait * (line_cyc(kGptpBytes, r) + beats_of(kGptpBytes) + opening());
    const double s = spill(d);
    //! #1112's: E, a maximum frame's line time, the six gPTP frames' line
    //! time and H, the idle while one-beat-a-cycle frames fill
    const double e = backlog_cyc(r);
    const double b_line = line_cyc(kMaxFrameBytes, r);
    const double g_line = kGptpPerWait * line_cyc(kGptpBytes, r);
    const double h = 2.0 * beats_of(kMaxFrameBytes);
    return {long(std::ceil(bound_cyc(s + d))), long(std::ceil(bound_cyc(s + d + g))),
            long(std::ceil(bound_cyc(e + b_line + h))), long(std::ceil(bound_cyc(e + b_line + g_line + h))), s};
}

//! milan_datapath.sv, or the copy +datapath= names (mutants.py's planted ones)
std::string datapath_path() {
    const std::string arg = Verilated::commandArgsPlusMatch("datapath=");
    const std::string key = "+datapath=";
    return arg.rfind(key, 0) == 0 ? arg.substr(key.size()) : "../../../hdl/milan/milan_datapath.sv";
}

std::string read_text(const char* path) {
    std::ifstream in(path);
    std::stringstream ss;
    ss << in.rdbuf();
    return ss.str();
}

//! an unsigned the firmware's header states, or -1
long header_value(const char* path, const std::string& name) {
    const std::string text = read_text(path);
    std::smatch m;
    return std::regex_search(text, m, std::regex("\n#define " + name + " (\\d+)u")) ? std::stol(m[1]) : -1;
}

//! the octets of the records that fill the frame FIFO in M: the driver's
//! floor, or a shorter one of one writer's (+fifo_record=)
long fifo_record(long least) {
    const std::string arg = Verilated::commandArgsPlusMatch("fifo_record=");
    const std::string key = "+fifo_record=";
    return arg.rfind(key, 0) == 0 ? std::stol(arg.substr(key.size())) : least;
}

//! the ms from a counters notice's departure stamp to the next one's, which N
//! grades: the firmware's, or another (+notice_apart=)
long notice_apart() {
    const std::string arg = Verilated::commandArgsPlusMatch("notice_apart=");
    const std::string key = "+notice_apart=";
    return arg.rfind(key, 0) == 0 ? std::stol(arg.substr(key.size()))
                                  : header_value("../../../sw/firmware/ctrl/aecp/aecp.h", "AECP_COUNTERS_WAIT_MS");
}

//! whether M runs: always, unless +no_egress leaves it out
bool egress_runs() {
    return std::string(Verilated::commandArgsPlusMatch("no_egress")).empty();
}

struct Frame { int id; int bytes; long release; };
struct MacFrame { int bytes; bool complete; bool lower; long whole_at; };
struct Shape { const char* name; int aaf; };
constexpr Shape kShapes[] = {{"1x1", 1}, {"8x8", 8}};

class TrunkBoundHarness {
 public:
    int run() {
        dut_->eval();
        printf("the image's MAC: slowest rate %u Mb/s; gate timeout %u cycles (%u us), count top %u\n",
               unsigned(dut_->min_mbps_o), unsigned(dut_->gate_to_cyc_o),
               unsigned(dut_->gate_to_cyc_o / kCycPerUs), unsigned(dut_->gate_cnt_max_o));
        const bool egress = egress_runs();
        if (!egress) printf("run M is off (+no_egress): T_egress is not graded\n");
        grade_windows();
        for (const Rate& r : kRates) {
            if (!mac_runs(dut_->min_mbps_o, r)) continue;
            grade_full_load(r);
            grade_warm_up(r);
            grade_adversary(r);
            grade_trace(r);
            grade_ready_mac(r, "R", kPackerCycPerBeat);
            grade_ready_mac(r, "P", 1);
            grade_fill(r);
            grade_recovery(r);
            if (egress) grade_egress(r);
            grade_notice(r);
            for (const Shape& sh : kShapes) {
                grade_burst(r, sh, kMacSlots);
                grade_burst(r, sh, kStressSlots);
            }
        }
        printf("--------------------------------------------------------------\n");
        printf("checks: %ld   failures: %ld\n", checks_, fails_);
        printf("RESULT: %s\n", fails_ ? "FAIL" : "PASS");
        return fails_ ? 1 : 0;
    }

 private:
    struct Source {
        std::deque<Frame> q;
        int beat = 0;
        long ready_at = 0;      //! cycle the next beat is ready
        long head_since = -1;   //! cycle the head frame's first beat was first valid
        long pace = 1;          //! cycles a beat
        bool paced_between = false;  //! the pace holds between frames too
    };
    struct Port { uint64_t* tdata; uint8_t* tkeep; uint8_t* tvalid; uint8_t* tlast; uint8_t* tready; };

    void ck(const char* what, long got, long exp) {
        checks_++;
        if (got != exp) { fails_++; printf("  [FAIL] %-72s got=%ld exp=%ld\n", what, got, exp); }
        else if (!quiet_) printf("  [ ok ] %-72s = %ld\n", what, got);
    }
    void ck_label(const Rate& r, const char* what, long got, long exp) {
        char label[192];
        snprintf(label, sizeof label, "%s %s %s", run_, r.name, what);
        ck(label, got, exp);
    }

    void edge() { dut_->clk_i = 0; dut_->eval(); dut_->clk_i = 1; dut_->eval(); }

    void reset(const Rate& r, const char* run) {
        rate_ = &r;
        run_ = run;
        for (auto& p : port_) { *p.tvalid = 0; *p.tlast = 0; }
        dut_->m_tready = 0;
        dut_->mac_txend_tgl_i = 0;
        dut_->recovery_i = 0;
        dut_->rst_n = 0;
        for (int i = 0; i < 3; i++) edge();
        dut_->rst_n = 1;
        edge();
        for (auto& s : src_) s = Source{};
        src_[kC].pace = kPackerCycPerBeat;
        src_[kQ].pace = kPackerCycPerBeat;
        for (auto& l : lens_) l.clear();
        for (auto& d : delivered_) d.clear();
        for (auto& w : worst_) w = 0;
        for (auto& n : started_) n = 0;
        a_taken_.clear();
        mac_.clear();
        payload_ = 0;
        sending_ = false;
        txend_ = false;
        released_ = 0;
        open_src_ = -1;
        open_beat_ = 0;
        broken_ = outer_lost_ = inner_lost_ = outer_seen_ = inner_seen_ = 0;
        ct_abort_ = ct_stall_ = gc_abort_ = gc_stall_ = m_abort_ = m_stall_ = overflow_ = 0;
        ctl_refused_ = ctl_refused_a_ = ctl_refused_run_ = ctl_refused_run_max_ = 0;
        max_lower_ = 0;
        lower_end_ = -1;
        worst_lag_ = 0;
        early_open_ = 0;
        gate_to_ = 0;
        gate_stuck_ = 0;
        worst_stay_ = 0;
        slots_ = kMacSlots;
        line_held_ = false;
        first_refusal_whole_ = -1;
        first_refusal_beat_ = -1;
        rec_ = false;
        rec_from_ = rec_min_end_ = rec_end_ = -1;
        rec_open_ = 0;
        rec_lower_taken_ = 0;
        rec_a_taken_ = 0;
        open_dropped_ = false;
        rec_straddled_ = 0;
        rec_flushed_lower_ = 0;
        rec_reopen_ = -1;
        was_open_ = true;
        adversary_ = false;
        adv_interval_ = -1;
        adv_left_ = 0;
        c_first_taken_ = -1;
        long_started_ = -1;
        mrpdu_ = -1;
        mrpdu_started_ = -1;
        ctl_since_ = -1;
        mac_always_ready_ = false;
        a_on_ctl_grant_ = false;
        ctl_cutoff_ = kIntervals * kIntervalCyc;
        cycle_ = 0;
    }

    void queue(int s, int bytes, long release) {
        const int id = int(lens_[s].size());
        src_[s].q.push_back({id, bytes, release});
        lens_[s].push_back(bytes);
    }

    void present(int i) {
        Source& s = src_[i];
        const Port& p = port_[i];
        //! past the cutoff the processor offers no new frame; one already
        //! offered stays valid until it is taken, as AXI4-Stream requires
        const bool admitted = i != kC || s.beat > 0 || s.head_since >= 0 || cycle_ < ctl_cutoff_;
        const bool ready = admitted && !s.q.empty() && s.q.front().release <= cycle_
                           && cycle_ >= s.ready_at;
        if (!ready) { *p.tvalid = 0; *p.tlast = 0; return; }
        const Frame& f = s.q.front();
        const int beats = beats_of(f.bytes);
        *p.tdata = (uint64_t(kTag[i]) << 56) | (uint64_t(f.id & 0xFFFF) << 24) | uint64_t(s.beat);
        *p.tkeep = keep_of(f.bytes, s.beat);
        *p.tlast = s.beat == beats - 1;
        *p.tvalid = 1;
        if (s.beat == 0 && s.head_since < 0) s.head_since = cycle_;
    }

    static int src_of(uint64_t d) {
        const uint8_t tag = uint8_t(d >> 56);
        for (int i = 0; i < kSrcs; i++) if (tag == kTag[i]) return i;
        return -1;
    }
    static bool first_beat(uint64_t d) { return (d & 0xFFFFFF) == 0; }
    static bool is_control(int s) { return s == kC || s == kQ; }

    //! PacketFIFO: every beat waits while the payload is full or all its
    //! slots hold whole frames; a MAC in the recovery's reset takes every
    //! beat and keeps none
    size_t whole_in_mac() const {
        return mac_.size() - ((!mac_.empty() && !mac_.back().complete) ? 1 : 0);
    }
    bool mac_ready() const {
        if (mac_always_ready_ || rec_) return true;
        if (payload_ >= kMacPayloadBeats) return false;
        return whole_in_mac() < slots_;
    }

    long lower_in_mac() const {
        long n = 0;
        for (const MacFrame& f : mac_) n += f.lower;
        return n;
    }

    //! V's recovery, the link guard's reset: from rec_from_ until
    //! rec_min_end_ and no frame open at the MAC port. Its first clock resets
    //! the MAC, so the frames in it are lost and their ends never come; the
    //! MAC takes every beat through it and keeps none.
    void recovery_step() {
        if (rec_from_ >= 0 && !rec_ && rec_end_ < 0 && cycle_ >= rec_from_) {
            rec_ = true;
            if (open_src_ >= 0) rec_straddled_++;
            for (const MacFrame& f : mac_) rec_flushed_lower_ += f.lower;
            mac_.clear();
            payload_ = 0;
            released_ = 0;
            sending_ = false;
            lower_end_ = -1;
        } else if (rec_ && cycle_ >= rec_min_end_ && open_src_ < 0) {
            rec_ = false;
            rec_end_ = cycle_;
        }
        dut_->recovery_i = rec_;
    }

    void line_step() {
        if (line_held_) return;
        if (!sending_ && !mac_.empty() && mac_.front().complete) {
            sending_ = true;
            released_ = 0;
            line_left_ = line_units(mac_.front().bytes);
        }
        if (!sending_) return;
        const MacFrame& f = mac_.front();
        line_left_ -= rate_->units_per_cycle;
        const long sent = (line_units(f.bytes) - line_left_) / kOctetUnits;
        const long freed = std::min(long(beats_of(f.bytes)), std::max(0L, (sent - 8) / 8));
        payload_ -= freed - released_;
        released_ = freed;
        if (line_left_ <= 0) {
            payload_ -= beats_of(f.bytes) - released_;
            if (f.lower) {
                lower_end_ = cycle_;
                worst_stay_ = std::max(worst_stay_, cycle_ - f.whole_at);
            }
            mac_.pop_front();
            sending_ = false;
            //! the frame's last octet has left: the MAC's frame-end toggle
            txend_ = !txend_;
            dut_->mac_txend_tgl_i = txend_;
        }
    }

    //! O's class A: one minimum frame on the cycle after the gate opens,
    //! while the interval's admission lasts
    void adversary_step() {
        const long n = cycle_ / kIntervalCyc;
        if (n != adv_interval_) {
            adv_interval_ = n;
            adv_left_ = n < kIntervals ? a_frames(*rate_, kTinyClassABytes) : 0;
        }
        if (dut_->gate_open_o && !was_open_ && adv_left_ > 0) {
            queue(kA, kTinyClassABytes, cycle_ + 1);
            adv_left_--;
        }
    }

    void step() {
        for (int i = 0; i < kSrcs; i++) present(i);
        recovery_step();
        dut_->m_tready = mac_ready();
        dut_->clk_i = 0; dut_->eval();
        //! the first beat the MAC refuses, and how many whole frames it held
        if (dut_->m_tvalid && !dut_->m_tready && first_refusal_whole_ < 0) {
            first_refusal_whole_ = long(whole_in_mac());
            first_refusal_beat_ = open_src_ < 0 ? 0 : open_beat_;
        }
        //! the gate as adp_tx_mux samples it this clock: closed through a
        //! recovery, and its first opening after one
        if (rec_) rec_open_ += dut_->gate_open_o;
        else if (rec_end_ >= 0 && rec_reopen_ < 0 && dut_->gate_open_o) rec_reopen_ = cycle_ - rec_end_;
        if (rec_ && dut_->m_tvalid && dut_->m_tready && first_beat(dut_->m_tdata)) {
            if (src_of(dut_->m_tdata) == kA) rec_a_taken_++;
            else rec_lower_taken_++;
        }
        bool acc[kSrcs];
        for (int i = 0; i < kSrcs; i++) acc[i] = *port_[i].tvalid && *port_[i].tready;
        if (dut_->c_tvalid && !dut_->c_tready && !dut_->q_tvalid) {
            ctl_refused_++;
            ctl_refused_a_ += dut_->a_tvalid;
            ctl_refused_run_max_ = std::max(ctl_refused_run_max_, ++ctl_refused_run_);
        } else {
            ctl_refused_run_ = 0;
        }
        const bool a_first = dut_->a_tvalid && src_[kA].beat == 0;
        const bool g_first = dut_->g_tvalid && src_[kG].beat == 0;
        //! the control lane's frame is offered at gptp_ctl_mux by the gasket
        const bool c_first = dut_->cg_tvalid && first_beat(dut_->cg_tdata);
        if (c_first && ctl_since_ < 0) ctl_since_ = cycle_;
        //! gptp_ctl_mux's boundary: its output takes a first beat
        if (dut_->gc_tvalid && dut_->gc_tready && first_beat(dut_->gc_tdata) && g_first && c_first) {
            inner_seen_++;
            if (src_of(dut_->gc_tdata) != kG) inner_lost_++;
        }
        if (dut_->m_tvalid && dut_->m_tready) {
            const uint64_t d = dut_->m_tdata;
            if (first_beat(d) && a_first && dut_->gc_tvalid && first_beat(dut_->gc_tdata)) {
                outer_seen_++;
                if (src_of(d) != kA) outer_lost_++;
            }
            sink(d);
        }
        dut_->clk_i = 1; dut_->eval();
        ct_abort_ += dut_->ct_abort_o;
        ct_stall_ += dut_->ct_stall_o;
        gc_abort_ += dut_->gc_abort_o;
        gc_stall_ += dut_->gc_stall_o;
        m_abort_ += dut_->m_abort_o;
        m_stall_ += dut_->m_stall_o;
        overflow_ += dut_->overflow_o;
        gate_to_ += dut_->gate_to_o;
        gate_stuck_ += dut_->gate_stuck_o;
        //! the gate opens only once the lower frame has left, and soon after
        if (dut_->gate_open_o && !was_open_) {
            if (lower_in_mac() > 0) early_open_++;
            else if (lower_end_ >= 0) worst_lag_ = std::max(worst_lag_, cycle_ - lower_end_);
        }
        if (adversary_) adversary_step();
        was_open_ = dut_->gate_open_o;
        //! the line runs in R and P too: the gate counts its frame ends
        line_step();
        for (int i = 0; i < kSrcs; i++) {
            if (!acc[i]) continue;
            Source& s = src_[i];
            if (s.beat == 0) started_[i]++;
            s.ready_at = cycle_ + s.pace;
            if (++s.beat == beats_of(s.q.front().bytes)) {
                s.beat = 0;
                s.q.pop_front();
                s.head_since = -1;
                if (!s.paced_between) s.ready_at = cycle_ + 1;
            }
        }
        cycle_++;
    }

    void sink(uint64_t d) {
        const int s = src_of(d);
        const int id = int((d >> 24) & 0xFFFF);
        const int beat = int(d & 0xFFFFFF);
        if (open_src_ < 0) open_dropped_ = rec_;
        if (!open_dropped_) payload_++;
        if (open_src_ < 0) {
            if (s < 0 || beat != 0 || id >= int(lens_[s].size())) { broken_++; return; }
            //! the frame's wait: its first beat valid at gptp_ctl_mux (class A:
            //! at adp_tx_mux) to taken here
            const long since = is_control(s) ? ctl_since_ : src_[s].head_since;
            if (is_control(s)) ctl_since_ = -1;
            worst_[s] = std::max(worst_[s], cycle_ - since);
            open_src_ = s; open_id_ = id; open_beat_ = 0;
            if (!open_dropped_) mac_.push_back({lens_[s][id], false, s != kA, -1});
            max_lower_ = std::max(max_lower_, lower_in_mac());
            if (s == kA) a_taken_.push_back(cycle_);
            if (s == kC && c_first_taken_ < 0) c_first_taken_ = cycle_;
            if (s == kC && lens_[s][id] == kLongCtlBytes && long_started_ < 0) long_started_ = cycle_;
            if (s == kC && id == mrpdu_) mrpdu_started_ = cycle_;
            //! a class A frame released the cycle after a control frame's grant
            if (a_on_ctl_grant_ && s == kC && src_[kA].q.empty()) queue(kA, kClassABytes, cycle_ + 1);
        }
        const int bytes = lens_[open_src_][open_id_];
        if (s != open_src_ || id != open_id_ || beat != open_beat_) broken_++;
        else if (dut_->m_tkeep != keep_of(bytes, beat)) broken_++;
        const bool last = open_beat_ == beats_of(bytes) - 1;
        if (bool(dut_->m_tlast) != last) broken_++;
        open_beat_++;
        if (dut_->m_tlast) {
            if (!open_dropped_) {
                mac_.back().complete = true;
                mac_.back().whole_at = cycle_;
            }
            delivered_[open_src_].push_back(open_id_);
            open_src_ = -1;
        }
    }

    bool in_order(int s) const {
        for (size_t k = 0; k < delivered_[s].size(); k++)
            if (delivered_[s][k] != int(k)) return false;
        return true;
    }

    bool closed() const {
        for (const Source& s : src_) if (s.beat != 0 || s.head_since >= 0) return false;
        return open_src_ < 0;
    }

    //! nothing left between the sources and the MAC
    bool path_empty() const {
        return dut_->depth_o == 0 && !dut_->cg_tvalid && !dut_->gc_tvalid && !dut_->m_tvalid && open_src_ < 0;
    }

    static long a_frames(const Rate& r, int bytes = kClassABytes) {
        const double a_cyc = double(kIntervalCyc * kAdmittedPct) / 100.0;
        return long(a_cyc * double(r.units_per_cycle)) / line_units(bytes);
    }

    //! the checks every run makes: the frames, the boundaries and the watchdogs
    void grade_path(const Rate& r) {
        ck_label(r, "every frame whole: data, keep and last as offered", broken_, 0);
        ck_label(r, "every frame closed when the run stops", closed(), 1);
        ck_label(r, "the path is empty when the run stops", path_empty(), 1);
        for (int s = 0; s < kSrcs; s++) {
            char what[96];
            snprintf(what, sizeof what, "%s frames in order", kName[s]);
            ck_label(r, what, in_order(s), 1);
            snprintf(what, sizeof what, "every %s frame accepted leaves", kName[s]);
            ck_label(r, what, long(delivered_[s].size()), started_[s]);
        }
        ck_label(r, "no watchdog closes a frame on a legal wait", ct_abort_ + gc_abort_ + m_abort_, 0);
        ck_label(r, "ctl_tx_mux's watchdog reports no stall", ct_stall_, 0);
        ck_label(r, "gptp_ctl_mux's watchdog reports no stall", gc_stall_, 0);
        ck_label(r, "adp_tx_mux's watchdog reports no stall", m_stall_, 0);
        ck_label(r, "the frame FIFO drops nothing", overflow_, 0);
        grade_gate(r);
    }

    //! the gate's own invariants, on every run
    void grade_gate(const Rate& r) {
        ck_label(r, "the MAC never holds a second lower frame", max_lower_ <= 1, 1);
        ck_label(r, "the gate never opens before the lower frame has left", early_open_, 0);
        ck_label(r, "the gate opens within its lag of a lower frame's end", worst_lag_ <= kGateLagCyc, 1);
        ck_label(r, "the gate never times out", gate_to_, 0);
        ck_label(r, "the gate is never stuck", gate_stuck_, 0);
        if (!quiet_)
            printf(" %s %s: the longest a lower frame stayed in the MAC, whole to its end: %ld of the timeout's %u "
                   "cycles\n", run_, r.name, worst_stay_, unsigned(dut_->gate_to_cyc_o));
        ck_label(r, "the timeout is over the longest a lower frame stays in the MAC",
                 worst_stay_ < long(dut_->gate_to_cyc_o), 1);
    }

    //! run until the releases are out and the path is empty, then grade
    void finish(const Rate& r) {
        const long end = ctl_cutoff_ + kDrainCyc;
        while (cycle_ < end && !(cycle_ >= ctl_cutoff_ && src_[kA].q.empty() && src_[kG].q.empty()
                                 && src_[kQ].q.empty() && closed() && path_empty()))
            step();

        const Bounds w = bounds_at(r);
        printf(" %s %s: %ld class A frames per interval; worst gPTP wait %ld of %ld cycles (#1112: %ld), "
               "worst control wait %ld (MAAP %ld) of %ld (#1112: %ld), spill %.0f; %ld control frames left; "
               "watchdog stall reports: ctl_tx_mux %ld, gptp_ctl_mux %ld, adp_tx_mux %ld\n",
               run_, r.name, adversary_ ? a_frames(r, kTinyClassABytes) : a_frames(r), worst_[kG], w.gptp,
               w.gptp_1112, worst_[kC], worst_[kQ], w.ctl, w.ctl_1112, w.spill, long(delivered_[kC].size()),
               ct_stall_, gc_stall_, m_stall_);
        grade_path(r);
        ck_label(r, "contested boundaries seen at adp_tx_mux", outer_seen_ > 0, 1);
        ck_label(r, "class A takes every contested boundary at adp_tx_mux", outer_lost_, 0);
        ck_label(r, "class A frames all delivered", long(delivered_[kA].size()), long(lens_[kA].size()));
        ck_label(r, "gPTP frames all delivered", long(delivered_[kG].size()), long(lens_[kG].size()));
        ck_label(r, "every gPTP frame starts within its bound", worst_[kG] <= w.gptp, 1);
        ck_label(r, "every control frame starts within its bound",
                 std::max(worst_[kC], worst_[kQ]) <= w.ctl, 1);
        if (r.units_per_cycle < 40 && run_[0] != 'B')
            ck_label(r, "a wait runs across more than one class A release",
                     std::max(worst_[kG], worst_[kC]) > kIntervalCyc, 1);
    }

    //! T: every source at its ceiling
    void grade_full_load(const Rate& r) {
        reset(r, "T");
        for (long n = 0; n < kIntervals; n++) {
            for (long k = 0; k < a_frames(r); k++) queue(kA, kClassABytes, n * kIntervalCyc);
            if (n % 2 == 1) queue(kG, kGptpBytes, n * kIntervalCyc + (n * 1597) % kIntervalCyc);
            if (n % 4 == 2) queue(kQ, kMaapBytes, n * kIntervalCyc + (n * 2711) % kIntervalCyc);
        }
        const int mix[4] = {kMaxFrameBytes, kMidCtlBytes, kMaxFrameBytes, kSmallCtlBytes};
        for (int k = 0; k < kCtlFrames; k++) queue(kC, mix[k % 4], 0);
        finish(r);
        ck_label(r, "contested boundaries seen at gptp_ctl_mux", inner_seen_ > 0, 1);
        ck_label(r, "gPTP takes every contested boundary at gptp_ctl_mux", inner_lost_, 0);
        ck_label(r, "the control lane keeps leaving under full admitted load",
                 long(delivered_[kC].size()) >= kIntervals / 8, 1);
        ck_label(r, "MAAP frames all delivered", long(delivered_[kQ].size()), long(lens_[kQ].size()));
    }

    //! W: control first, then gPTP and class A arrive behind it
    void grade_warm_up(const Rate& r) {
        reset(r, "W");
        for (int k = 0; k < kCtlFrames; k++) queue(kC, k < kWarmFrames ? kMidCtlBytes : kLongCtlBytes, 0);
        ctl_cutoff_ = kDrainCyc;
        while (long_started_ < 0 && cycle_ < kDrainCyc) step();
        const long t0 = long_started_ + 1;
        queue(kG, kGptpBytes, t0);
        for (long n = 0; n < kIntervals; n++)
            for (long k = 0; k < a_frames(r); k++) queue(kA, kClassABytes, t0 + n * kIntervalCyc);
        ctl_cutoff_ = t0 + kIntervals * kIntervalCyc;
        finish(r);
    }

    //! O: T's lower sources, class A released as the gate opens
    void grade_adversary(const Rate& r) {
        reset(r, "O");
        adversary_ = true;
        for (long n = 0; n < kIntervals; n++) {
            if (n % 2 == 1) queue(kG, kGptpBytes, n * kIntervalCyc + (n * 1597) % kIntervalCyc);
            if (n % 4 == 2) queue(kQ, kMaapBytes, n * kIntervalCyc + (n * 2711) % kIntervalCyc);
        }
        const int mix[4] = {kMaxFrameBytes, kMidCtlBytes, kMaxFrameBytes, kSmallCtlBytes};
        for (int k = 0; k < kCtlFrames; k++) queue(kC, mix[k % 4], 0);
        finish(r);
        ck_label(r, "the adversary's class A frames went out", long(delivered_[kA].size()) > kIntervals, 1);
    }

    //! B: the review's trace, the frame FIFO full behind a long wait
    void grade_trace(const Rate& r) {
        reset(r, "B");
        src_[kC].paced_between = true;
        for (int k = 0; k < kTraceMidFrames; k++) queue(kC, kTraceMidBytes, 0);
        for (int k = 0; k < kTraceLongFrames; k++) queue(kC, kLongCtlBytes, 0);
        queue(kG, kGptpBytes, kTraceStart);
        for (long n = 0; n < kTraceReleases; n++)
            for (long k = 0; k < kTraceFramesPerRelease; k++)
                queue(kA, kTraceClassABytes, kTraceStart + n * kIntervalCyc);
        ctl_cutoff_ = kTraceStart + kTraceReleases * kIntervalCyc;
        finish(r);
        ck_label(r, "every control frame of the trace leaves",
                 long(delivered_[kC].size()), kTraceMidFrames + kTraceLongFrames);
        printf(" B %s: longest stretch the frame FIFO refused ctl_tx_mux: %ld cycles (window %ld)\n",
               r.name, ctl_refused_run_max_, 1L << dut_->ct_to_o);
        if (r.units_per_cycle < 40)
            ck_label(r, "the frame FIFO refuses ctl_tx_mux while full", ctl_refused_ > 0, 1);
    }

    //! R and P: the MAC never refuses; class A behind backlogged maximum
    //! control frames, fed at `pace` cycles a beat
    void grade_ready_mac(const Rate& r, const char* run, long pace) {
        reset(r, run);
        mac_always_ready_ = true;
        a_on_ctl_grant_ = true;
        src_[kC].pace = pace;
        for (int k = 0; k < kCtlFrames; k++) queue(kC, kLongCtlBytes, 0);
        const long end = kIntervals * kIntervalCyc + kDrainCyc;
        //! each interval's frame is queued on the cycle it is released, so
        //! the frames a grant releases keep the queue in release order
        long n = 0;
        while (cycle_ < ctl_cutoff_) {
            if (n < kIntervals && cycle_ == n * kIntervalCyc + (n * 1597) % kIntervalCyc) {
                queue(kA, kClassABytes, cycle_);
                n++;
            }
            step();
        }
        a_on_ctl_grant_ = false;
        while (cycle_ < end && !(src_[kA].q.empty() && closed() && path_empty())) step();
        //! the control frame in flight when class A arrives: on a contested
        //! boundary class A takes the grant, so at worst it arrives on the
        //! clock after a control grant and waits that frame's other beats, one
        //! a clock; a clock of no beat inside the frame is over this
        const long most = beats_of(kLongCtlBytes) - 1;
        printf(" %s %s: worst class A wait %ld of %ld cycles behind %ld control frames; "
               "%ld cycles the frame FIFO refused ctl_tx_mux, %ld of them with class A offered\n",
               run_, r.name, worst_[kA], most, long(delivered_[kC].size()), ctl_refused_, ctl_refused_a_);
        grade_path(r);
        ck_label(r, "class A waits behind control frames", worst_[kA] > 0, 1);
        ck_label(r, "class A waits at most one lower frame's beats, one a cycle", worst_[kA] <= most, 1);
        if (pace == 1)
            ck_label(r, "class A arrives while the frame FIFO refuses ctl_tx_mux", ctl_refused_a_ > 0, 1);
    }

    //! one shape's class A burst from t0: CRF first, as crf_dp_mux ranks it,
    //! then the AAF PDUs; the cycles from t0 each PDU's first beat is taken
    std::vector<long> burst(const Shape& sh, bool behind_lower) {
        if (behind_lower) {
            queue(kC, kMaxFrameBytes, 0);
            while (c_first_taken_ < 0 && cycle_ < kDrainCyc) step();
        }
        const long t0 = cycle_ + 1;
        queue(kA, kCrfBytes, t0);
        for (int k = 0; k < sh.aaf; k++) queue(kA, kAafBytes, t0);
        while (cycle_ < t0 + kDrainCyc && !(src_[kA].q.empty() && closed() && path_empty())) step();
        std::vector<long> at;
        for (long c : a_taken_) at.push_back(c - t0);
        return at;
    }

    //! A: one shape's burst behind a maximum lower frame that has just
    //! started into an empty MAC, against the same burst alone
    void grade_burst(const Rate& r, const Shape& sh, size_t slots) {
        //! A at the MAC's slots; A9 at the stress case's nine
        snprintf(burst_run_, sizeof burst_run_, "%s %s", slots == kMacSlots ? "A" : "A9", sh.name);
        reset(r, burst_run_);
        slots_ = slots;
        const std::vector<long> alone = burst(sh, false);
        reset(r, burst_run_);
        slots_ = slots;
        const std::vector<long> behind = burst(sh, true);
        const long one_frame = beats_of(kMaxFrameBytes) + 1;
        long crf = 0;
        long aaf = 0;
        const size_t n = std::min(alone.size(), behind.size());
        for (size_t k = 0; k < n; k++) {
            const long delay = behind[k] - alone[k];
            if (k == 0) crf = delay;
            else aaf = std::max(aaf, delay);
        }
        printf(" %s %s: %zu PDUs; hand-over delay behind a maximum lower frame: CRF %ld, "
               "worst AAF %ld cycles; one lower frame's beats %ld, spares AAF %ld, CRF %ld (8x8)\n",
               run_, r.name, n, crf, aaf, one_frame, kAafSpare8Cyc, kCrfSpare8Cyc);
        ck_label(r, "every PDU delivered", long(n), long(1 + sh.aaf));
        grade_path(r);
        ck_label(r, "the CRF PDU waits at most one lower frame's beats", crf <= one_frame, 1);
        if (sh.aaf + 2 <= int(slots_)) {
            ck_label(r, "every AAF PDU waits at most one lower frame's beats", aaf <= one_frame, 1);
        } else {
            ck_label(r, "the slots bind: the last AAF PDU waits for the lower frame's", aaf > one_frame, 1);
            if (r.units_per_cycle >= 40)
                ck_label(r, "every AAF PDU is handed over inside the AAF spare", aaf <= kAafSpare8Cyc, 1);
            else
                ck_label(r, "not covered: the last AAF PDU waits past the AAF spare", aaf > kAafSpare8Cyc, 1);
        }
    }

    //! K: the MAC's capacity. The line held, class A offers two CRF PDUs
    //! more than the MAC's slots, back to back: the MAC takes its slots'
    //! frames whole and refuses the next one's first beat; then the line runs
    //! and every frame leaves.
    void grade_fill(const Rate& r) {
        reset(r, "K");
        line_held_ = true;
        for (size_t k = 0; k < kMacSlots + 2; k++) queue(kA, kCrfBytes, 0);
        while (first_refusal_whole_ < 0 && cycle_ < kDrainCyc) step();
        const long taken = long(delivered_[kA].size());
        line_held_ = false;
        while (cycle_ < kDrainCyc && !(src_[kA].q.empty() && closed() && path_empty() && mac_.empty())) step();
        printf(" K %s: the MAC first refused a beat holding %ld whole frames, on beat %ld of the next\n",
               r.name, first_refusal_whole_, first_refusal_beat_);
        ck_label(r, "the MAC takes its slots' frames whole before it refuses", first_refusal_whole_,
                 long(kMacSlots));
        ck_label(r, "no frame is taken past them", taken, long(kMacSlots));
        ck_label(r, "its first refusal is a frame's first beat", first_refusal_beat_, 0);
        ck_label(r, "every PDU delivered", long(delivered_[kA].size()), long(kMacSlots + 2));
        grade_path(r);
    }

    //! V: the link guard's reset while a lower frame is in the MAC. The
    //! processor backlogged with maximum frames, class A at every interval
    //! start and gPTP every other interval, as in T; from the third interval
    //! the first clock a lower frame is whole in the MAC, with no frame open
    //! at the MAC port and no class A offered, starts a recovery of at least
    //! kRecoveryCyc clocks, and a gPTP frame and a CRF PDU arrive on its next
    //! clock. The reset loses the MAC's frames, so the lower frame's end never
    //! comes: only the recovery reopens the gate.
    void grade_recovery(const Rate& r) {
        reset(r, "V");
        for (int k = 0; k < kCtlFrames; k++) queue(kC, kLongCtlBytes, 0);
        long n = 0;
        while (cycle_ < ctl_cutoff_) {
            if (n < kIntervals && cycle_ == n * kIntervalCyc) {
                for (long k = 0; k < a_frames(r); k++) queue(kA, kClassABytes, cycle_);
                if (n % 2 == 1) queue(kG, kGptpBytes, cycle_ + (n * 1597) % kIntervalCyc);
                n++;
            }
            const bool a_idle = src_[kA].beat == 0 && (src_[kA].q.empty() || src_[kA].q.front().release > cycle_);
            const bool g_idle = src_[kG].q.empty();
            if (rec_from_ < 0 && cycle_ >= 2 * kIntervalCyc && a_idle && g_idle && open_src_ < 0
                && lower_in_mac() == 1 && mac_.front().complete && mac_.front().lower) {
                rec_from_ = cycle_;
                rec_min_end_ = cycle_ + kRecoveryCyc;
                queue(kG, kGptpBytes, cycle_ + 1);
                queue(kA, kCrfBytes, cycle_ + 1);
            }
            step();
        }
        finish(r);
        printf(" V %s: recovery from cycle %ld to %ld; the gate first open %ld clocks after it\n", r.name,
               rec_from_, rec_end_, rec_reopen_);
        ck_label(r, "the recovery starts with a lower frame in the MAC", rec_flushed_lower_, 1);
        ck_label(r, "no frame is open at the MAC port across its edges", rec_straddled_, 0);
        ck_label(r, "the gate is closed on every clock of the recovery", rec_open_, 0);
        ck_label(r, "no lower frame starts inside it", rec_lower_taken_, 0);
        ck_label(r, "class A is not gated inside it", rec_a_taken_, 1);
        ck_label(r, "the gate opens on the clock after it, with no frame end", rec_reopen_, 1);
    }

    //! what M queues behind the maximum record in the packer: the records the
    //! rings hold ahead of the graded one, then that one
    struct Behind { const char* name; const char* figure; std::vector<int> ahead; int own; };

    //! M's records, an SRP one and another channel's in two orders of the
    //! maximum frames, from the firmware's headers; none where a header does
    //! not state a value
    static std::vector<Behind> egress_records(long least) {
        const char* const contract = "../../../sw/firmware/ctrl/mbx/mbx_contract.h";
        const std::string stack = "../../../third_party/tsn-c-stack/include/";
        struct Ring { const char* words; std::string header; const char* record; };
        const Ring others[] = {
            {"MBX_CH_ACMP_TX_WORDS", stack + "acmp.h", "ACMP_FRAME_BYTES"},
            {"MBX_CH_MAAP_TX_WORDS", stack + "maap.h", "MAAP_FRAME_BYTES"},
            {"MBX_CH_ADP_TX_WORDS", stack + "adp.h", "ADP_FRAME_BYTES"},
            {"MBX_CH_AECP_TX_WORDS", "../../../sw/firmware/ctrl/aecp/aecp_internal.h", "AECP_HEADER_BYTES"}};
        const long header = header_value(contract, "MBX_TX_HDR_WORDS");
        const long srp = header_value(contract, "MBX_CH_SRP_TX_WORDS");
        if (least < 0 || header < 0 || srp < 0) return {};
        const auto fits = [&](long words, long bytes) { return size_t(words / (header + (bytes + 3) / 4)); };
        Behind mrpdu{"an SRP record", "CTRL_LOOP_T_EGRESS_", {}, int(least)};
        mrpdu.ahead.assign(fits(srp, least) - 1, int(least));
        Behind other{"another channel's record", "CTRL_LOOP_T_EGRESS_OTHER_", {}, 0};
        for (const Ring& ring : others) {
            const long words = header_value(contract, ring.words);
            const long record = header_value(ring.header.c_str(), ring.record);
            if (words < 0 || record < 0) return {};
            other.ahead.insert(other.ahead.end(), fits(words, record), int(record));
        }
        other.own = other.ahead.back();
        other.ahead.pop_back();
        //! SRP's ring and its commits before them: the maximum frames all
        //! together, and each behind a short one, the order egress_bound.py's
        //! step makes the longest
        const size_t shorts = fits(srp, least);
        std::vector<int> together(kSrpCommits, kLongCtlBytes);
        together.insert(together.end(), shorts, int(least));
        std::vector<int> apart;
        for (size_t k = 0; k < kSrpCommits; k++) apart.insert(apart.end(), {int(least), kLongCtlBytes});
        apart.insert(apart.end(), shorts - kSrpCommits, int(least));
        Behind spread = other;
        spread.name = "another channel's record, the maximum frames apart";
        other.name = "another channel's record, the maximum frames together";
        other.ahead.insert(other.ahead.begin(), together.begin(), together.end());
        spread.ahead.insert(spread.ahead.begin(), apart.begin(), apart.end());
        return {mrpdu, other, spread};
    }

    //! M: the longest a record takes from its commit to its last octet on the
    //! line (egress_bound.py's bounds)
    void grade_egress(const Rate& r) {
        const long least = header_value("../../../sw/firmware/ctrl/mbx/mbx.h", "MBX_TX_LEAST_BYTES");
        const std::vector<Behind> records = egress_records(least);
        reset(r, "M");
        ck_label(r, "the firmware's headers state the floor, the rings and the records", long(records.size()), 3);
        for (const Behind& b : records) grade_egress_of(r, b, int(fifo_record(least)));
    }

    void grade_egress_of(const Rate& r, const Behind& b, int filler) {
        const long stated = header_value("../../../sw/firmware/ctrl/loop/ctrl_loop.h",
                                         b.figure + std::to_string(r.mbps) + "_US");
        //! the last maximum frame outlasts the FIFO's fill behind it, or not
        const long in_mac = line_cyc(kLongCtlBytes, r) > double(kFifoBeats * kPackerCycPerBeat);
        long worst = 0;
        long held = kFifoBeats;
        long lower = 1;
        quiet_ = true;
        for (long phase = 0; phase < kPhases; phase++) {
            reset(r, "M");
            src_[kC].paced_between = true;
            ctl_cutoff_ = kDrainCyc * 8;
            long n = 0;
            long commit = -1;
            long refused = -1;
            long left = -1;
            for (int k = 0; k < kLongFirst; k++) queue(kC, kLongCtlBytes, 0);
            while (cycle_ < ctl_cutoff_ && left < 0) {
                if (cycle_ == n * kIntervalCyc + phase * kIntervalCyc / kPhases) {
                    for (long k = 0; k < a_frames(r, r.a_bytes); k++) queue(kA, r.a_bytes, cycle_);
                    n++;
                }
                //! the maximum frames gone from it, the FIFO is filled until it
                //! refuses a beat: the record is committed there
                if (refused < 0 && long(delivered_[kC].size()) >= kLongFirst) refused = ctl_refused_;
                if (commit < 0 && src_[kC].q.empty()) queue(kC, filler, cycle_);
                if (commit < 0 && refused >= 0 && ctl_refused_ > refused) {
                    commit = cycle_;
                    held = std::min(held, long(dut_->depth_o));
                    lower = std::min(lower, lower_in_mac());
                    queue(kC, kLongCtlBytes, cycle_);
                    for (const int bytes : b.ahead) queue(kC, bytes, cycle_);
                    mrpdu_ = long(lens_[kC].size());
                    queue(kC, b.own, cycle_);
                    for (int k = 0; k < kGptpPerWait; k++) queue(kG, kGptpBytes, cycle_);
                }
                step();
                if (mrpdu_started_ >= 0 && lower_end_ > mrpdu_started_) left = lower_end_;
            }
            worst = std::max(worst, left < 0 ? cycle_ : left - commit);
            while (cycle_ < ctl_cutoff_ && !(src_[kA].q.empty() && closed() && path_empty())) step();
            grade_path(r);
            ck_label(r, "gPTP frames all delivered", long(delivered_[kG].size()), kGptpPerWait);
        }
        quiet_ = false;
        printf(" M %s: %s behind the frame FIFO's records of %d octets, a maximum one and %zu in the rings has left "
               "the line %ld cycles (%ld us) after its commit, of %ld us; class A in frames of %d octets, %ld phases\n",
               r.name, b.name, filler, b.ahead.size(), worst, worst / kCycPerUs, stated, r.a_bytes, kPhases);
        const std::string who = b.name;
        ck_label(r, (who + ": the frame FIFO is full at the commit").c_str(),
                 held > kFifoBeats - beats_of(filler) - 1, 1);
        ck_label(r, (who + ": a maximum frame is in the MAC at the commit, where it outlasts the fill").c_str(),
                 lower >= in_mac, 1);
        ck_label(r, (who + " leaves the line within T_egress of its commit").c_str(), worst <= stated * kCycPerUs, 1);
    }

    //! N: what two counters notices can lose of their distance behind the
    //! mailbox, against what the firmware's wait adds to a second
    void grade_notice(const Rate& r) {
        const long least = header_value("../../../sw/firmware/ctrl/mbx/mbx.h", "MBX_TX_LEAST_BYTES");
        const long apart = notice_apart();
        long worst = 0;
        quiet_ = true;
        for (long phase = 0; phase < kPhases; phase++) worst = std::max(worst, notice_wait(r, int(least), phase));
        const long alone = notice_wait(r, 0, 0);
        quiet_ = false;
        const long spare = (apart - 1001) * 1000;
        printf(" N %s: a notice behind the frame FIFO's records of %ld octets has left the line %ld us after the "
               "mailbox, one alone %ld us; %ld ms between their stamps leave %ld us for the difference; %ld phases\n",
               r.name, least, worst / kCycPerUs, alone / kCycPerUs, apart, spare, kPhases);
        ck_label(r, "a notice waits behind the frame FIFO's records", worst > kFifoBeats * kPackerCycPerBeat, 1);
        ck_label(r, "two counters notices are a second apart on the line", worst - alone <= spare * kCycPerUs, 1);
    }

    //! the cycles from a notice's last beat into the control path to its last
    //! octet on the line: alone, or behind the FIFO full of filler octets and
    //! under class A and gPTP
    long notice_wait(const Rate& r, int filler, long phase) {
        reset(r, "N");
        src_[kC].paced_between = true;
        ctl_cutoff_ = kDrainCyc * 8;
        long n = 0;
        long in = -1;
        long left = -1;
        if (filler == 0) {
            mrpdu_ = 0;
            queue(kC, kNoticeBytes, 0);
        }
        while (cycle_ < ctl_cutoff_ && left < 0) {
            if (filler != 0 && cycle_ == n * kIntervalCyc + phase * kIntervalCyc / kPhases) {
                for (long k = 0; k < a_frames(r, r.a_bytes); k++) queue(kA, r.a_bytes, cycle_);
                n++;
            }
            if (mrpdu_ < 0 && ctl_refused_ > 0) {
                mrpdu_ = long(lens_[kC].size());
                queue(kC, kNoticeBytes, cycle_);
                for (int k = 0; k < kGptpPerWait; k++) queue(kG, kGptpBytes, cycle_);
            } else if (mrpdu_ < 0 && src_[kC].q.empty()) {
                queue(kC, filler, cycle_);
            }
            step();
            if (in < 0 && mrpdu_ >= 0 && src_[kC].q.empty()) in = cycle_ - 1;
            if (mrpdu_started_ >= 0 && lower_end_ > mrpdu_started_) left = lower_end_;
        }
        ck_label(r, "the notice leaves the line", left >= 0, 1);
        while (cycle_ < ctl_cutoff_ && !(src_[kA].q.empty() && closed() && path_empty())) step();
        grade_path(r);
        return left - in;
    }

    //! the windows built against the product's and against the stretches
    void grade_windows() {
        run_ = "S";
        dut_->eval();
        const std::string dp = read_text(datapath_path().c_str());
        auto window_of = [&](const char* inst) -> long {
            std::smatch m;
            const std::regex re(std::string(R"(\.TO_LOG2_P\((\d+)\)\)\s+)") + inst + R"(\s*\()");
            return std::regex_search(dp, m, re) ? std::stol(m[1]) : -1;
        };
        std::smatch gap;
        const bool got_gap = std::regex_search(dp, gap, std::regex(R"(CTL_IFG_GAP_CYCLES_P\s*=\s*(\d+))"));
        const long ct = dut_->ct_to_o;
        const long gc = dut_->gc_to_o;
        const long m = dut_->m_to_o;
        const long g = dut_->gap_o;
        ck("S ctl_tx_mux's window is milan_datapath's (log2 cycles)", ct, window_of("ctl_tx_mux"));
        ck("S gptp_ctl_mux's window is milan_datapath's", gc, window_of("gptp_ctl_mux"));
        ck("S adp_tx_mux's window is milan_datapath's", m, window_of("adp_tx_mux"));
        ck("S the gasket's gap is milan_datapath's default", g, got_gap ? std::stol(gap[1]) : -1);
        ck("S adp_tx_mux's window is over gptp_ctl_mux's (the stagger)", m > gc, 1);
        //! the gate's timeout and count top, derived as milan_datapath derives
        //! them, and the MAC's slots and payload as milan_soc.py builds them
        const std::string wrap = read_text("trunk_wrap.sv");
        auto derived = [](const std::string& text, const char* name) -> std::string {
            std::smatch m;
            const std::regex re(std::string(R"(localparam\s+int\s+unsigned\s+)") + name + R"(\s*=\s*([^;]*);)");
            if (!std::regex_search(text, m, re)) return "absent";
            return std::regex_replace(std::string(m[1]), std::regex(R"(\s+)"), "");
        };
        for (const char* name : {"MAC_GATE_FRAME_OCTETS_C", "MAC_GATE_TO_US_C", "MAC_GATE_TO_CYC_C",
                                 "MAC_GATE_CNT_MAX_C"}) {
            char what[96];
            snprintf(what, sizeof what, "S %s reads as milan_datapath's", name);
            ck(what, derived(dp, name) != "absent" && derived(wrap, name) == derived(dp, name), 1);
        }
        const std::string soc = read_text("../../../sw/litex/milan_soc.py");
        auto depth_of = [&](const char* name) -> long {
            std::smatch m;
            const std::regex re(std::string("\n") + name + R"(\s*=\s*(\d+))");
            return std::regex_search(soc, m, re) ? std::stol(m[1]) : -1;
        };
        ck("S the MAC's slots are milan_soc.py's frames plus two", long(kMacSlots),
           depth_of("_MAC_TX_SF_PARAM_DEPTH") + 2);
        ck("S the MAC's payload is milan_soc.py's beats plus one", kMacPayloadBeats,
           depth_of("_MAC_TX_SF_PAYLOAD_DEPTH") + 1);
        //! the gate's frame, milan_soc.py's maximum envelope frame on the line
        std::smatch frame;
        const bool got_frame = std::regex_search(soc, frame, std::regex(R"(\n_ETH_MAX_FRAME_LINE_OCTETS\s*=\s*([^\n]*))"));
        ck("S the gate's frame is milan_soc.py's _ETH_MAX_FRAME_LINE_OCTETS",
           got_frame && std::regex_replace(derived(dp, "MAC_GATE_FRAME_OCTETS_C"), std::regex("_"), "") ==
                            std::regex_replace(std::string(frame[1]), std::regex(R"(\s+)"), ""), 1);
        for (const Rate& r : kRates) {
            const Bounds w = bounds_at(r);
            //! the longest no-progress stretch at each merge: at adp_tx_mux the
            //! MAC refuses only while full, and nothing enters while E drains;
            //! at gptp_ctl_mux a refused first beat waits at most the gPTP
            //! bound, since every frame it lets past is a beat handed on, and a
            //! locked frame the MAC refuses at most E; at ctl_tx_mux the frame
            //! FIFO is full until the frame at its head starts, the gasket's
            //! gap and the control bound
            const long s_m = long(std::ceil(backlog_cyc(r)));
            const long s_gc = std::max(w.gptp, s_m);
            const long s_ct = w.ctl + g;
            printf(" S %s: windows less stretches, ctl_tx %ld us, gptp_ctl %ld us, adp_tx %ld us\n", r.name,
                   ((1L << ct) - s_ct) / kCycPerUs, ((1L << gc) - s_gc) / kCycPerUs,
                   ((1L << m) - s_m) / kCycPerUs);
            ck_label(r, "ctl_tx_mux's window is over its longest stretch", (1L << ct) > s_ct, 1);
            ck_label(r, "gptp_ctl_mux's window is over its longest stretch", (1L << gc) > s_gc, 1);
            ck_label(r, "adp_tx_mux's window is over its longest stretch", (1L << m) > s_m, 1);
        }
    }

    const milan::tb::Model<Vadp_tx_trunk> model_;
    Vadp_tx_trunk* const dut_ = model_.get();
    Port port_[kSrcs] = {
        {&dut_->a_tdata, &dut_->a_tkeep, &dut_->a_tvalid, &dut_->a_tlast, &dut_->a_tready},
        {&dut_->g_tdata, &dut_->g_tkeep, &dut_->g_tvalid, &dut_->g_tlast, &dut_->g_tready},
        {&dut_->c_tdata, &dut_->c_tkeep, &dut_->c_tvalid, &dut_->c_tlast, &dut_->c_tready},
        {&dut_->q_tdata, &dut_->q_tkeep, &dut_->q_tvalid, &dut_->q_tlast, &dut_->q_tready},
    };
    const Rate* rate_ = nullptr;
    const char* run_ = "T";
    Source src_[kSrcs];
    std::vector<int> lens_[kSrcs];
    std::vector<int> delivered_[kSrcs];
    std::vector<long> a_taken_;     //! the cycle each class A frame's first beat was taken
    long started_[kSrcs] = {0, 0, 0, 0};  //! frames whose first beat a source handed over
    long worst_[kSrcs] = {0, 0, 0, 0};
    std::deque<MacFrame> mac_;
    long payload_ = 0;      //! beats the MAC holds, charged on taking, freed on sending
    long released_ = 0;     //! the frame on the line's beats already freed
    long line_left_ = 0;
    bool sending_ = false;
    bool txend_ = false;    //! the MAC's frame-end toggle
    int open_src_ = -1;
    int open_id_ = 0;
    int open_beat_ = 0;
    long broken_ = 0;
    long outer_lost_ = 0;   //! contested adp_tx_mux boundaries class A lost
    long inner_lost_ = 0;   //! contested gptp_ctl_mux boundaries gPTP lost
    long outer_seen_ = 0;
    long inner_seen_ = 0;
    long ct_abort_ = 0;
    long ct_stall_ = 0;
    long gc_abort_ = 0;
    long gc_stall_ = 0;
    long m_abort_ = 0;
    long m_stall_ = 0;
    long overflow_ = 0;
    long ctl_refused_ = 0;      //! cycles the frame FIFO refused the processor's beat
    long ctl_refused_a_ = 0;    //! ...with a class A frame offered at adp_tx_mux
    long ctl_refused_run_ = 0;  //! ...in a row, now
    long ctl_refused_run_max_ = 0;  //! ...in a row, the longest
    long max_lower_ = 0;        //! the most lower frames the MAC held at once
    long lower_end_ = -1;       //! the cycle the last lower frame's line time ended
    bool quiet_ = false;        //! M's checks a phase print only where they fail
    long worst_lag_ = 0;        //! the gate's longest opening after a lower frame's end
    long early_open_ = 0;       //! openings with a lower frame still in the MAC
    long gate_to_ = 0;          //! the gate's timeouts
    long gate_stuck_ = 0;       //! clocks the gate reported a lost frame
    long worst_stay_ = 0;       //! the longest a lower frame stayed in the MAC, whole to its end
    size_t slots_ = kMacSlots;  //! the MAC's frame slots in this run
    bool line_held_ = false;    //! K: the MAC sends nothing
    long first_refusal_whole_ = -1;  //! whole frames in the MAC at its first refusal
    long first_refusal_beat_ = -1;   //! the refused beat's index in its frame
    bool rec_ = false;          //! V: the recovery is on
    long rec_from_ = -1;        //! V: its first clock
    long rec_min_end_ = -1;     //! V: its shortest end
    long rec_end_ = -1;         //! V: the first clock after it
    long rec_open_ = 0;         //! V: clocks inside it the gate was open
    long rec_lower_taken_ = 0;  //! V: lower frames started inside it
    long rec_a_taken_ = 0;      //! V: class A frames started inside it
    long rec_straddled_ = 0;    //! V: frames open at the MAC port at its start
    long rec_flushed_lower_ = 0;  //! V: lower frames its reset lost from the MAC
    long rec_reopen_ = -1;      //! V: clocks from its end to the gate's first opening
    bool open_dropped_ = false; //! the frame open at the MAC port is lost in a recovery
    char burst_run_[16] = "A";  //! A's run name
    bool was_open_ = true;
    bool adversary_ = false;    //! O: class A released as the gate opens
    long adv_interval_ = -1;
    long adv_left_ = 0;         //! O: the interval's admission still unused, in frames
    long c_first_taken_ = -1;   //! A: the cycle the lower frame's first beat was taken
    long mrpdu_ = -1;           //! M: the MRPDU's frame, and the cycle the MAC takes its first beat
    long mrpdu_started_ = -1;
    long long_started_ = -1;    //! W: the cycle the first long control frame started into the MAC
    long ctl_since_ = -1;       //! the cycle the gasket first offered the next control frame
    bool mac_always_ready_ = false;  //! R and P: the MAC takes every beat
    bool a_on_ctl_grant_ = false;    //! R and P: class A follows a control frame's grant
    long ctl_cutoff_ = 0;       //! the processor offers no new frame from here on
    long cycle_ = 0;
    long checks_ = 0;
    long fails_ = 0;
};

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    TrunkBoundHarness harness;
    return harness.run();
}
