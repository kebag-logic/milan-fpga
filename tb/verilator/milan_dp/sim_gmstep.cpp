// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// Issues #387 and #602: a grandmaster change steps the PHC by more than
// one second while an AAF stream is bound and locked under CRF selection.
// The #602 ruling (5859297355) keeps mr and MEDIA_RESET unchanged for this
// PHC-only event. tu rises on the commit edge and clears after the step's
// holdover, transport and listener lock continue, and the render
// presentation stage takes no re-base: the PDUs the peer stamped in GM B's
// time and this listener placed before its own step are refused, counted once
// each, their frames are one counted slip, and every other PDU keeps its
// presentation offset across the event (#632).
// Independent controls require a real source change and selected-CRF mr
// propagation to toggle outgoing mr. gmstep_mutants.py proves these checks
// reject restored PHC restart coupling and missing legitimate triggers.
// A final phase sweeps software settime against received CRF mr, including
// an observed same-cycle overlap: every trial must transmit exactly one toggle.
//
// What this leg does NOT grade: the grid aligner (the TDM clocks are held),
// the CRF servo (the DRP answers zero; #539), an lwSRP licence (the talker is
// opened by the escape bit), pending genuine mr requests (tb/verilator/tkdiag
// T17 and T18 grade the unchanged restart engine PDU by PDU), and the
// physical re-base (#117). Its negative controls are
// ../milan_dp_gm_steps/gmstep_mutants.py, and that suite runs this leg.
//
// Elaboration: the `gptp` leg's (AX7101 1x1 TDM8 entity, fabric gPTP ON, the
// fabric clock compressed to 2 MHz so the plane's real timers fit a runnable
// window, the PHC programmed at 8 ns per cycle, CLKV quarter-tick 131072
// cycles). Everything below is in fabric cycles and PHC nanoseconds of this
// model; nothing is scaled back to wall time.
//
// Peer: one link partner at a 600 ns one-way delay. Its Pdelay answers use
// an independent LocalClock driven by fabric cycles. Request launch records
// identify physical time without importing the DUT's stepped epoch. Sync origins
// come from an INDEPENDENT grandmaster timeline, gm(c) = 8 c + epoch: GM A's
// epoch puts it seconds ahead of the reset PHC (the link-up pair steps), and
// the change to GM B moves the epoch by kGmStepNs. Nothing about the new
// timeline is read from the DUT, so a DUT that failed to step would keep
// seeing the whole offset.
//
// Media: the listener is bound through the 0x800 bench window and fed eight
// channel AAF PDUs on the packet grid's own cadence (6 media ticks = 250
// cycles); the CRF sink is provisioned and fed at 2 ms; the media clock source
// is set to the CRF by SET_CLOCK_SOURCE over AECP; the talker is opened by the
// documented AAF_CTRL[1] escape, NOT an lwSRP licence (no SRP peer exists
// here). The peer's media timestamps follow its own PHC, which steps when it
// sends its first GM B Sync, a moment before this DUT steps on consuming it.
// The TDM clocks are held: the grid aligner has no PHC input and stays
// disengaged on a dead feed, which keeps the packet grid exactly nominal.
//
// The presentation law (#632) is graded at KL_render_queue's output: every
// sample names its PDU's sequence number, event and channel, and the event
// handed to the TDM lane's crossbar at each media event is decoded off the
// stage's first beat. In this compressed model the stage counts one frame per
// media tick (41.7 cycles) but divides timestamp differences by the true 48
// kHz period, so the peer's 2 ms presentation offset puts every PDU a fixed
// 96 frames after the frame it arrives in: the presentation INSTANT is graded
// at the true clock ratio by milan_dp's aclk leg and by milan_dp_render, and
// here what is graded is that every PDU keeps that one offset across the
// event. Between the peer's step (at its first GM B Sync) and this listener's
// (when it consumes the pair) the peer's PDUs carry GM B's time while the PHC
// still reads GM A's: each lands 1.5 s ahead and is refused as too early
// (KL_render_queue, STEP), counted once; their frames are one gap, one slip.
// The talker's own cadence in this compressed model is not the product's, so
// its stream is graded against its own baseline: no sequence gap, the same
// rate, no pause beyond four of its intervals, counting the silence from its
// last PDU to the end of the graded window.
//
// The peer's AAF and CRF PDUs carry a VLAN tag, as class A streams do on the
// wire. Of the frames this peer sends, the processor's receive tap
// (KL_pp_shadow) keeps only the untagged AECP commands, so its FIFO holds no
// stream PDU. Each command is sent once; one that is not answered fails a
// check that names it.
//
// Issue #621: after the GM change a further phase steps the grandmaster by
// +10 ms and -10 ms under CRF and then INTERNAL selection, and grades
// asCapable, the published link delay, tu, the public counters and media
// continuity across several Pdelay intervals of each step.
//
// FPGA-gPTP #82: the station is its own grandmaster from boot, so GM A is a
// grandmaster change, not an acquisition. The baseline records that the
// datapath's GM-change detector pulses once, at this station's own identity
// -> GM A, and that the talker, opened after it, still streams.
//
// Usage: Vmilan_dp_gmstep <aem image> [feed delay] [--no-small-steps]. The
// optional feed delay (fabric cycles, default 0) idles before the peer's
// media feed starts, which moves the accept phase against the media tick; a
// correct datapath passes at every delay. --no-small-steps leaves the #621
// phase out, and nothing else: the sweep runs its gmstep_mutants.py controls
// that way, because none of their named checks is in that phase, and runs
// the clean leg once with it. Exit 0 only when every check passes.

#include "../../common/verilator_harness.hpp"
#include "../../common/gptp_launch_observer.hpp"
#include "Vmilan_datapath.h"
#include "Vmilan_datapath___024root.h"
#include <verilated.h>

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <deque>
#include <fstream>
#include <iterator>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#ifndef CLKV_QTICK_CYC_TB
#error "Makefile must couple CLKV_QTICK_CYC_TB to GCLKV_QTICK_CYC_P"
#endif

namespace {

constexpr uint64_t kPeer = 0x0080E1FFFE112233ULL;
constexpr uint64_t kGmA = 0x00AACCFFFE010203ULL;
constexpr uint64_t kGmB = 0x00BBDDFFFE040506ULL;
//! thisClock of this leg's gptp_ucode.hex (the generator's default MAC
//! 02:A1:B2:C3:D4:E5). Since FPGA-gPTP #82 the station is its own
//! grandmaster from boot and publishes this identity until a peer wins.
constexpr uint64_t kThisClock = 0x02A1B2FFFEC3D4E5ULL;
//! The AX7101 station MAC and its MAC-derived entity_id (#840): the identity
//! of the shipping image this leg loads, so the MAC and ADP registers and
//! the AECP target agree with the ENTITY descriptor it serves.
constexpr uint64_t kStationMac = 0x024B4C4B4C01ULL;
constexpr uint64_t kEntityId = 0x024B4CFFFE4B4C01ULL;
//! Octet k of the station MAC in wire order, the first octet at k = 0.
constexpr uint32_t mac_octet(unsigned k) {
    return static_cast<uint32_t>(kStationMac >> (40 - 8 * k)) & 0xFFu;
}
constexpr uint8_t kPriorityA = 100;
constexpr uint8_t kPriorityB = 50;             //! better: the change is real
constexpr uint64_t kClkHz = 2000000;
constexpr uint64_t kPhcTickNs = 8;
constexpr uint64_t kEpochANs = 3000000000ULL;  //! GM A ahead of the reset PHC
constexpr uint64_t kGmStepNs = 1500000000ULL;  //! GM B ahead of GM A
constexpr int64_t kLinkNs = 600;               //! one-way link delay
constexpr uint64_t kPresentationNs = 2000000;  //! peer talker's offset
constexpr uint64_t kAafPeriodCyc = kClkHz / 8000;
constexpr uint64_t kCrfPeriodCyc = kClkHz / 500;
constexpr uint64_t kSyncPeriodCyc = kClkHz / 8;
constexpr uint64_t kAnnouncePeriodCyc = kClkHz;
//! the first GM B Sync this long after its Announce: longer than a quarter
//! tick, so a holdover armed by the commit alone ends visibly before a
//! holdover re-armed by the step
constexpr uint64_t kGmSyncDelayCyc = 160000;
constexpr uint64_t kQtickCyc = CLKV_QTICK_CYC_TB;
//! KL_ptp_clock_validity's HOLD_QTICK_P: tu stays 1 for eight whole quarters and a part of the ninth
constexpr uint64_t kHoldQuarters = 9;
//! #632 presentation law under test: a class-A PDU of six events, every one
//! presented once, in order, all of a PDU's within this many cycles of its
//! send (the 96-frame offset is 4000 cycles here; a wire sequence number
//! repeats only after 256 PDUs, 64,000 cycles)
constexpr unsigned kRenderPduEvt = 6;
constexpr uint64_t kPresentWindowCyc = 8000;
//! every presented PDU's send-to-presentation offset inside two media ticks
//! of every other's: one offset, kept across the event
constexpr uint64_t kOffsetSpreadCyc = 2 * kClkHz / 48000;
//! a running talker never pauses longer than this many of its own intervals
constexpr uint64_t kTalkerPauseIntervals = 4;
constexpr uint16_t kCrfClockSource = 1;        //! AX 1x1: INTERNAL 0, CRF 1
//! the Stream Input counters_valid bits this leg reads: MEDIA_UNLOCKED (1)
//! and FRAMES_RX (11), Milan Table 5.6
constexpr uint32_t kSinCountersUsed = (1u << 1) | (1u << 11);
//! frames other than AAF start only this far ahead of the next AAF slot
constexpr uint64_t kSlotGuardCyc = 64;
//! a talker PDU granted before an edge may still carry the old verdict
constexpr uint64_t kWireSettleCyc = 2 * kAafPeriodCyc;

struct Frame {
    std::vector<uint8_t> b;
    void u8(uint8_t v) { b.push_back(v); }
    void u16(uint16_t v) { u8(static_cast<uint8_t>(v >> 8)); u8(static_cast<uint8_t>(v)); }
    void u32(uint32_t v) { u16(static_cast<uint16_t>(v >> 16)); u16(static_cast<uint16_t>(v)); }
    void u48(uint64_t v) { u16(static_cast<uint16_t>(v >> 32)); u32(static_cast<uint32_t>(v)); }
    void u64(uint64_t v) { u32(static_cast<uint32_t>(v >> 32)); u32(static_cast<uint32_t>(v)); }
    void ts(uint64_t ns) { u48(ns / 1000000000ULL); u32(static_cast<uint32_t>(ns % 1000000000ULL)); }
};

uint64_t be(const std::vector<uint8_t>& b, size_t off, size_t n) {
    if (off + n > b.size()) return UINT64_MAX;
    uint64_t v = 0;
    for (size_t i = 0; i < n; ++i) v = (v << 8) | b[off + i];
    return v;
}

Frame ptp(uint8_t type, uint16_t seq, uint16_t flags, uint16_t body) {
    Frame f;
    f.u48(0x0180C200000EULL); f.u48(0x0080E1112233ULL); f.u16(0x88F7);
    f.u8(static_cast<uint8_t>(0x10 | type)); f.u8(2);
    f.u16(static_cast<uint16_t>(34 + body));
    f.u16(0); f.u16(flags); f.u64(0); f.u32(0);
    f.u64(kPeer); f.u16(1); f.u16(seq); f.u8(5); f.u8(0x7F);
    return f;
}

Frame announce(uint16_t seq, uint64_t gm, uint8_t priority1) {
    Frame f = ptp(0xB, seq, 0x0008, 30 + 4 + 16);
    for (int i = 0; i < 10; ++i) f.u8(0);
    f.u16(0xFFC4); f.u8(0);
    f.u8(priority1); f.u32(0xF8FE436A); f.u8(248); f.u64(gm);
    f.u16(1); f.u8(0xA0);
    f.u16(0x0008); f.u16(16); f.u64(gm); f.u64(kPeer);
    return f;
}

Frame follow_up(uint16_t seq, uint64_t origin) {
    Frame f = ptp(0x8, seq, 0x0008, 42);
    f.ts(origin); f.u16(0x0003); f.u16(28);
    f.u48(0x0080C2000001ULL); f.u32(0); f.u16(0);
    f.u64(0); f.u32(0); f.u32(0);
    return f;
}

//! a class A stream's VLAN tag: PCP 3, DEI 0 and VID 2, the entity's
constexpr uint16_t kStreamTci = 0x6002;

//! the peer talker's eight-channel PDU; the listener grades none of the
//! samples here, only the accept instant
Frame aaf_pdu(uint8_t seq, uint64_t gm_ns) {
    Frame f;
    f.u48(0x91E0F0002A02ULL); f.u48(0x020000000002ULL);
    f.u16(0x8100); f.u16(kStreamTci); f.u16(0x22F0);
    f.u8(0x02); f.u8(0x81); f.u8(seq); f.u8(0);
    f.u64(0x0200000000020000ULL);
    f.u32(static_cast<uint32_t>(gm_ns + kPresentationNs));
    f.u8(0x02); f.u8(0x50); f.u8(8); f.u8(32); f.u16(192); f.u16(0);
    //! every sample names its PDU and event: {1, seq[7:0], event, channel},
    //! S32BE with the pad byte zero (the marker bit keeps it non-zero)
    for (unsigned i = 0; i < 48; ++i)
        f.u32((0x800000u | (uint32_t{seq} << 8) | ((i / 8) << 4) | (i % 8)) << 8);
    return f;
}

Frame crf_pdu(uint8_t seq, uint64_t gm_ns, bool mr) {
    Frame f;
    f.u48(0x91E0F0002A03ULL); f.u48(0x020000000002ULL);
    f.u16(0x8100); f.u16(kStreamTci); f.u16(0x22F0);
    f.u8(0x04); f.u8(mr ? 0x88 : 0x80); f.u8(seq); f.u8(0x01);
    f.u64(0x0200000000020001ULL);
    f.u32(0x0000BB80); f.u16(8); f.u16(96);
    f.u64(gm_ns + kPresentationNs);
    while (f.b.size() < 64) f.u8(0);
    return f;
}

Frame aecp(uint16_t command, uint16_t seq, const std::vector<uint8_t>& payload) {
    Frame f;
    f.u48(kStationMac); f.u48(0x6805CA95B2D1ULL); f.u16(0x22F0);
    f.u8(0xFB); f.u8(0x00);
    f.u16(static_cast<uint16_t>(12 + payload.size()));
    f.u64(kEntityId); f.u64(0x6805CAFFFE95B2D1ULL);
    f.u16(seq); f.u16(command);
    for (uint8_t v : payload) f.u8(v);
    while (f.b.size() < 60) f.u8(0);
    return f;
}

//! One PDU the DUT's AAF talker put on the wire.
struct TxPdu {
    uint64_t cyc = 0;
    uint8_t seq = 0;
    bool tu = false;
    bool mr = false;
};

//! A frame the peer sends, built at the instant its first beat can go, so
//! every time it carries is the time of that instant.
enum class Kind { Aaf, Crf, Announce, Sync, FollowUp, PdelayResp, PdelayRespFu, Aecp };

struct Outgoing {
    Kind kind = Kind::Aaf;
    uint16_t seq = 0;
    uint64_t value = 0;                 //! origin, t1 or t3, per kind
    std::vector<uint8_t> tail;          //! requesting port, or AECP payload
    uint16_t command = 0;
    uint64_t not_before = 0;
};

//! What one run of the GM change looked like, sampled every cycle.
struct Trace {
    uint64_t steps = 0;                 //! PHC discontinuities seen
    uint64_t step_pulses = 0;           //! the plane's phc_step_we_o pulses
    uint64_t step_cyc = 0;              //! the last discontinuity
    uint64_t step_pulse_cyc = 0;        //! the last step pulse
    int64_t step_ns = 0;
    bool tu_prev = true;                //! tu at the previous sample
    uint64_t tu_rise_cyc = 0;
    uint64_t tu_fall_cyc = 0;
    uint64_t identity_cyc = 0;          //! first cycle the bank named GM B
    bool tu_at_identity = false;
    uint64_t tu_rises = 0;
    uint64_t incapable_cycles = 0;
    uint64_t bad_delay_cycles = 0;
    uint64_t servo_locked_cycles = 0;
};

//! One pulse of the datapath's GM-change detector (milan_datapath.sv
//! g_gm_recentre): its cycle, the identity it left and the one it names.
struct GmPulse {
    uint64_t cyc = 0;
    uint64_t from = 0;
    uint64_t to = 0;
};

//! One AAF PDU the peer sent: its cycle and wire sequence number.
struct SentPdu {
    uint64_t cyc = 0;
    uint8_t seq = 0;
};

//! One event the render stage handed the TDM lane: its cycle and identity.
struct Presented {
    uint64_t cyc = 0;
    uint8_t seq = 0;
    uint8_t event = 0;
};

//! The render stage's refusal and slip counters at one instant.
struct RenderCounts {
    uint32_t refused = 0;               //! late, too early and untimed
    uint32_t slips = 0;
};

//! What a window of sent PDUs looked like at the render stage's output.
struct RenderGrade {
    size_t graded = 0;                  //! PDUs graded
    size_t presented = 0;               //! ...whose six events were presented once, in order
    size_t refused = 0;                 //! ...none of whose events was presented
    size_t partial = 0;                 //! ...presented in part, out of order or twice
    size_t disorder = 0;                //! PDUs presented before the one sent before them
    uint64_t offset_lo = ~uint64_t{0};  //! send-to-presentation, presented PDUs
    uint64_t offset_hi = 0;
    uint64_t refused_lo = ~uint64_t{0}; //! the refused PDUs' send cycles
    uint64_t refused_hi = 0;
};

//! The AXI4-Lite handshakes of one cycle, sampled before its edge.
struct AxiFires {
    bool aw = false;
    bool w = false;
    bool b = false;
    bool ar = false;
    bool r = false;
    uint32_t data = 0;
};

class GmStepHarness {
 public:
    GmStepHarness(std::vector<uint8_t> image, uint64_t feed_delay, bool small_steps)
        : descriptor_(std::move(image)), feed_delay_(feed_delay), small_steps_(small_steps) {
        check_.echo_passes();
    }
    int run();

 private:
    milan::tb::Model<Vmilan_datapath> model_;
    Vmilan_datapath* dut_ = model_.get();
    milan::tb::Checker check_{"gmstep"};
    std::vector<uint8_t> descriptor_;
    uint64_t feed_delay_ = 0;                  //! idle before the media feed
    bool small_steps_ = true;                  //! run the #621 phase
    milan::tb::GptpLaunchObserver observer_{kPhcTickNs};
    uint64_t cyc_ = 0;
    uint64_t phc_prev_ = 0;
    uint64_t gm_epoch_ = kEpochANs;
    uint64_t media_epoch_ = kEpochANs;         //! the peer talker's own PHC
    bool slew_probe_ = false;
    bool slew_origin_override_ = false;
    int64_t slew_offset_ns_ = 0;
    uint64_t phc_fraction_prev_ = 0;
    uint64_t slew_increment_ = 0;
    unsigned slew_tail_samples_ = 0;
    unsigned slew_alignment_errors_ = 0;
    unsigned slew_high_samples_ = 0;
    unsigned slew_falls_ = 0;
    bool slew_previous_ = false;
    bool media_follows_sync_ = false;          //! steps with the next Sync
    uint64_t media_step_cyc_ = 0;              //! the peer's media time last stepped
    double talker_interval_ = 0;               //! baseline cycles per PDU
    uint64_t gm_id_ = kGmA;
    uint8_t gm_priority_ = kPriorityA;
    AxiFires fires_;

    // the peer's schedule
    bool peer_on_ = false;
    bool media_on_ = false;
    uint64_t next_aaf_ = 0;
    uint64_t next_crf_ = 0;
    uint64_t next_sync_ = 0;
    uint64_t next_announce_ = 0;
    uint16_t sync_seq_ = 0;
    uint16_t announce_seq_ = 0;
    uint8_t aaf_seq_ = 0;
    uint8_t crf_seq_ = 0;
    bool crf_mr_ = false;
    bool received_crf_mr_ = false;
    uint64_t crf_start_cyc_ = 0;
    unsigned crf_toggle_pulses_ = 0;
    unsigned settime_pulses_ = 0;
    unsigned coincident_pulses_ = 0;
    std::deque<Outgoing> control_;
    std::vector<uint8_t> rx_;
    Outgoing rx_what_;
    size_t rx_off_ = 0;
    bool rx_busy_ = false;

    // what the DUT sent
    std::vector<uint8_t> tx_cur_;
    std::vector<std::vector<uint8_t>> tx_frames_;
    std::vector<TxPdu> talker_;
    size_t pd_scan_ = 0;

    // what the observers saw
    Trace trace_;
    //! every GM-change detector pulse from reset, and the identity the
    //! detector holds and the one it held before (kept across acquire())
    std::vector<GmPulse> gm_pulses_;
    uint64_t gm_held_ = 0;
    uint64_t gm_left_ = 0;
    //! the listener monitor's accept pulses, by cycle
    std::vector<uint64_t> accepts_;
    //! the AAF PDUs sent, and the events the render stage presented
    std::vector<SentPdu> sent_;
    std::vector<Presented> presented_;
    uint32_t rq_first_ = 0;                    //! lane 0 of the read's first beat
    bool rq_valid_q_ = false;
    //! accepts seen before and after each Stream Input GET_COUNTERS
    std::pair<size_t, size_t> sin0_accepts_{0, 0};
    std::pair<size_t, size_t> sin1_accepts_{0, 0};

    // the model's two memory faces and the DRP responder
    std::array<uint8_t, 592> rmem_{};
    bool rm_busy_ = false;
    bool rm_done_ = false;
    uint32_t rm_addr_ = 0;
    unsigned rm_left_ = 0;
    bool dm_busy_ = false;
    uint32_t dm_addr_ = 0;
    unsigned dm_left_ = 0;
    unsigned dm_wait_ = 0;
    unsigned drp_lat_ = 0;

    uint64_t phc_ns() const;
    uint64_t gm_ns(uint64_t cycle) const { return cycle * kPhcTickNs + gm_epoch_; }
    uint64_t media_ns(uint64_t cycle) const { return cycle * kPhcTickNs + media_epoch_; }
    void tick();
    void run_cycles(uint64_t n) { while (n--) tick(); }
    void memory_drive();
    void memory_edge();
    void drp_edge();
    void schedule();
    void start_frame(Outgoing what);
    std::vector<uint8_t> build(const Outgoing& what);
    void rx_drive();
    void rx_accepted();
    void tx_edge();
    void complete_tx();
    void service_pdelay();
    void observe();
    void write(uint16_t addr, uint32_t value);
    uint32_t read(uint16_t addr);
    std::vector<uint8_t> aecp_transaction(uint16_t command, uint16_t seq,
                                          const std::vector<uint8_t>& payload);
    std::vector<uint8_t> counters(uint16_t seq, uint16_t descriptor_type);
    static uint32_t counter_word(const std::vector<uint8_t>& response, unsigned word);

    void reset();
    void acquire();
    void start_the_boot_restore_walk();
    void provision_media();
    void baseline();
    void change_grandmaster();
    void check_small_grandmaster_steps();
    void check_slew_connection();
    void check_offset_registers();
    void check_crf_restart();
    void check_coincident_restart();
    size_t mr_toggles_since(size_t first) const;
    void observe_slew_alignment(bool raw, uint64_t increment);
    void grade_the_event(const std::vector<uint8_t>& sout0, const std::vector<uint8_t>& sout_mid,
                         uint64_t mid_cyc, const std::vector<uint8_t>& sin0,
                         const RenderCounts& render0, size_t sent0, size_t talker0);
    void grade_uncertainty(size_t talker0);
    void grade_the_licence(size_t talker0, const std::vector<uint8_t>& sin0,
                           const std::vector<uint8_t>& sin1);
    RenderCounts render_counts() const;
    RenderGrade grade_presentation(size_t first, size_t last) const;
    void report_presentation(const char* tag, const RenderGrade& g) const;
    void grade_the_render(const RenderCounts& render0, size_t sent0);
    void grade_the_restart(size_t talker0, const std::vector<uint8_t>& sout0,
                           const std::vector<uint8_t>& sout_mid,
                           const std::vector<uint8_t>& sout1);
};

//! The PHC this cycle, read where the plane reads it: the integer field of
//! the counter's accumulator (`timestamp_counter.sv`).
uint64_t GmStepHarness::phc_ns() const {
    const auto& acc = dut_->rootp->milan_datapath__DOT__ts_counter__DOT__acc;
    return (static_cast<uint64_t>(acc[2]) << 40)
         | (static_cast<uint64_t>(acc[1]) << 8)
         | (acc[0] >> 24);
}

void GmStepHarness::tick() {
    schedule();
    rx_drive();
    dut_->axis_clk = 0; dut_->gtx_clk = 0;
    memory_drive();
    dut_->eval();
    const bool rx_fire = dut_->s_axis_mac_rx_tvalid && dut_->s_axis_mac_rx_tready;
    fires_.aw = dut_->s_axi_awvalid && dut_->s_axi_awready;
    fires_.w = dut_->s_axi_wvalid && dut_->s_axi_wready;
    fires_.b = dut_->s_axi_bvalid && dut_->s_axi_bready;
    fires_.ar = dut_->s_axi_arvalid && dut_->s_axi_arready;
    fires_.r = dut_->s_axi_rvalid && dut_->s_axi_rready;
    fires_.data = dut_->s_axi_rdata;
    const uint64_t phc = phc_ns();
    if (cyc_ != 0 && (phc - phc_prev_ > 64 || phc < phc_prev_)) {
        ++trace_.steps;
        trace_.step_cyc = cyc_;
        trace_.step_ns = static_cast<int64_t>(phc - phc_prev_ - kPhcTickNs);
    }
    phc_prev_ = phc;
    tx_edge();
    observer_.edge(dut_, cyc_, phc);
    drp_edge();
    memory_edge();
    const bool raw_slew = dut_->rootp->milan_datapath__DOT__gptp_slew_active_w;
    // The servo samples the current PHC on the next edge. Measure the
    // advance into that sample, including fractional ns, before the edge.
    const auto& acc = dut_->rootp->milan_datapath__DOT__ts_counter__DOT__acc;
    const uint64_t fraction = (static_cast<uint64_t>(acc[1]) << 32) | acc[0];
    const uint64_t increment = fraction - phc_fraction_prev_;
    phc_fraction_prev_ = fraction;
    dut_->axis_clk = 1; dut_->gtx_clk = 1;
    dut_->eval();
    observe_slew_alignment(raw_slew, increment);
    if (rx_fire) rx_accepted();
    ++cyc_;
    observe();
}

//! Observe the servo's staged input, not a parallel harness connection.
//! After release, the last measured slew increment identifies samples still
//! carrying the correction. No assumed pipeline depth enters this oracle.
void GmStepHarness::observe_slew_alignment(bool raw, uint64_t increment) {
    const bool sampled = dut_->rootp->milan_datapath__DOT__g_mmcm_servo__DOT__mmcm_servo__DOT__phc_slew_q_r;
    if (slew_probe_) {
        if (raw) slew_increment_ = increment;
        const bool tail = !raw && increment == slew_increment_;
        slew_alignment_errors_ += (raw || tail) && !sampled;
        slew_tail_samples_ += tail;
        slew_high_samples_ += sampled;
        slew_falls_ += slew_previous_ && !raw;
    }
    slew_previous_ = raw;
}

void GmStepHarness::observe() {
    auto* root = dut_->rootp;
    // The receiver's accepted level survives a removed propagation wire.
    // This feed starts at zero and stays bound and started throughout.
    const bool received_mr = root->milan_datapath__DOT__crf_rx__DOT__prev_mr_r;
    const bool crf_toggle = received_mr != received_crf_mr_;
    received_crf_mr_ = received_mr;
    const bool settime = root->milan_datapath__DOT__csr__DOT__ptp_load_p;
    crf_toggle_pulses_ += crf_toggle;
    settime_pulses_ += settime;
    coincident_pulses_ += crf_toggle && settime;
    const bool tu = root->milan_datapath__DOT__clkv_tu_w;
    if (tu && !trace_.tu_prev) { trace_.tu_rise_cyc = cyc_; ++trace_.tu_rises; }
    if (!tu && trace_.tu_prev) trace_.tu_fall_cyc = cyc_;
    //! both are read after the same edge: the bank's identity and the tu every
    //! talker stamps during the cycle that follows it
    if (!trace_.identity_cyc && root->milan_datapath__DOT__gptp_pub_gm_w == kGmB) {
        trace_.identity_cyc = cyc_;
        trace_.tu_at_identity = tu;
    }
    trace_.tu_prev = tu;
    //! the detector's own register and pulse (gmstep_probes.vlt): both
    //! change on the same edge, so the identity it left is the one held
    //! before this sample
    const uint64_t gm_held = root->milan_datapath__DOT__gm_recentre_q_r;
    if (gm_held != gm_held_) { gm_left_ = gm_held_; gm_held_ = gm_held; }
    if (root->milan_datapath__DOT__gm_recentre_p_r)
        gm_pulses_.push_back({cyc_, gm_left_, gm_held});
    if (!(root->milan_datapath__DOT__gptp_pub_flags_w & 4)) ++trace_.incapable_cycles;
    trace_.servo_locked_cycles += (root->milan_datapath__DOT__mcsrv_stat_w & 7) == 4;
    const uint32_t delay = root->milan_datapath__DOT__gptp_pub_pdelay_w;
    if (delay < kLinkNs - 16 || delay > kLinkNs + 16) ++trace_.bad_delay_cycles;
    if (root->milan_datapath__DOT__gptp_step_we_w) {
        ++trace_.step_pulses;
        trace_.step_pulse_cyc = cyc_;
    }
    if (root->milan_datapath__DOT__avtprx_accept_p) accepts_.push_back(cyc_);
    //! the render stage's read is its pairs' beats back to back, lane 0 on
    //! the first; its pulse says interface 0 was handed an event with a
    //! sample
    const bool v = (root->milan_datapath__DOT__rq_tvalid_w & 1) != 0;
    if (v && !rq_valid_q_) {
        const uint64_t d = root->milan_datapath__DOT__rq_tdata_w;
        rq_first_ = (static_cast<uint32_t>(d & 0xFF) << 16) |
                    (static_cast<uint32_t>((d >> 8) & 0xFF) << 8) |
                    static_cast<uint32_t>((d >> 16) & 0xFF);
    }
    rq_valid_q_ = v;
    if (root->milan_datapath__DOT__rq_pop_p_w & 1)
        presented_.push_back({cyc_, static_cast<uint8_t>(rq_first_ >> 8),
                              static_cast<uint8_t>((rq_first_ >> 4) & 0xF)});
}

void GmStepHarness::memory_drive() {
    uint64_t data = 0;
    for (unsigned i = 0; i < 8; ++i) {
        const uint32_t off = rm_addr_ - 0x20100000u + i;
        data = (data << 8) | (off < rmem_.size() ? rmem_[off] : 0);
    }
    dut_->i_resp_mem_req_ready = !rm_busy_;
    dut_->i_resp_mem_rsp_valid = rm_busy_;
    dut_->i_resp_mem_rsp_data = data;
    dut_->i_resp_mem_rsp_last = rm_busy_ && rm_left_ == 1;
    dut_->i_resp_mem_rsp_err = 0;
    dut_->i_resp_mem_wr_ready = !rm_done_;
    dut_->i_resp_mem_wr_done = rm_done_;
    dut_->i_resp_mem_wr_err = 0;
    uint64_t desc = 0;
    for (unsigned i = 0; i < 8; ++i) {
        const uint32_t off = dm_addr_ - 0x20000000u + i;
        desc = (desc << 8) | (off < descriptor_.size() ? descriptor_[off] : 0);
    }
    dut_->i_desc_mem_req_ready = !dm_busy_;
    dut_->i_desc_mem_rsp_valid = dm_busy_ && dm_wait_ == 0;
    dut_->i_desc_mem_rsp_data = desc;
    dut_->i_desc_mem_rsp_last = dm_busy_ && dm_left_ == 1;
    dut_->i_desc_mem_rsp_err = 0;
}

void GmStepHarness::memory_edge() {
    if (rm_busy_ && dut_->o_resp_mem_rsp_ready) {
        rm_addr_ += 8;
        if (--rm_left_ == 0) rm_busy_ = false;
    } else if (!rm_busy_ && dut_->o_resp_mem_req_valid) {
        rm_addr_ = dut_->o_resp_mem_req_addr;
        rm_left_ = dut_->o_resp_mem_req_beats;
        rm_busy_ = rm_left_ != 0;
    }
    if (rm_done_) rm_done_ = false;
    else if (dut_->o_resp_mem_wr_valid) {
        for (unsigned i = 0; i < 8; ++i) {
            const uint32_t off = dut_->o_resp_mem_wr_addr - 0x20100000u + i;
            if (off < rmem_.size() && (dut_->o_resp_mem_wr_strb & (1u << i)))
                rmem_[off] = static_cast<uint8_t>(dut_->o_resp_mem_wr_data >> (56 - 8 * i));
        }
        rm_done_ = true;
    }
    if (!dm_busy_ && dut_->o_desc_mem_req_valid) {
        dm_addr_ = dut_->o_desc_mem_req_addr;
        dm_left_ = dut_->o_desc_mem_req_beats;
        dm_busy_ = dm_left_ != 0;
        dm_wait_ = 12;
    } else if (dm_busy_ && dm_wait_) {
        --dm_wait_;
    } else if (dm_busy_ && dut_->o_desc_mem_rsp_ready) {
        dm_addr_ += 8;
        if (--dm_left_ == 0) dm_busy_ = false;
    }
}

//! The MMCM DRP port answers a few cycles after each request with data 0;
//! the servo's own suite owns the ClkReg contents (tb/verilator/mmcm_servo).
void GmStepHarness::drp_edge() {
    dut_->i_mmcm_drp_rdy = 0;
    if (drp_lat_ && --drp_lat_ == 0) dut_->i_mmcm_drp_rdy = 1;
    if (dut_->o_mmcm_drp_en) drp_lat_ = 3;
    dut_->i_mmcm_drp_do = 0;
}

//! Decide what the peer sends next. AAF owns its slots; everything else
//! starts only with room before the next one, so the listener's accept
//! instant keeps one phase against the media tick.
void GmStepHarness::schedule() {
    if (peer_on_ && cyc_ >= next_sync_) {
        control_.push_back({Kind::Sync, sync_seq_++, 0, {}, 0, cyc_});
        next_sync_ = cyc_ + kSyncPeriodCyc;
    }
    if (peer_on_ && cyc_ >= next_announce_) {
        control_.push_back({Kind::Announce, announce_seq_++, 0, {}, 0, cyc_});
        next_announce_ = cyc_ + kAnnouncePeriodCyc;
    }
    if (rx_busy_) return;
    if (media_on_ && cyc_ >= next_aaf_) {
        sent_.push_back({cyc_, aaf_seq_});
        start_frame({Kind::Aaf, aaf_seq_++, 0, {}, 0, 0});
        next_aaf_ += kAafPeriodCyc;
        return;
    }
    const bool room = !media_on_ || next_aaf_ >= cyc_ + kSlotGuardCyc;
    if (!room) return;
    if (media_on_ && cyc_ >= next_crf_) {
        start_frame({Kind::Crf, crf_seq_++, 0, {}, 0, 0});
        next_crf_ += kCrfPeriodCyc;
        return;
    }
    for (auto it = control_.begin(); it != control_.end(); ++it) {
        if (it->not_before > cyc_) continue;
        Outgoing what = *it;
        control_.erase(it);
        start_frame(what);
        return;
    }
}

//! Responder timestamps follow physical cycles, independent of DUT steps.
//! Scheduling jitter changes residence time, never the physical link delay.
void GmStepHarness::start_frame(Outgoing what) {
    if (what.kind == Kind::Crf) crf_start_cyc_ = cyc_;
    if (what.kind == Kind::PdelayResp) {
        const uint64_t t2 = what.value + 20000000000ULL;
        const uint64_t t3 = 20000000000ULL + cyc_ * kPhcTickNs - kLinkNs;
        control_.push_back({Kind::PdelayRespFu, what.seq, t3, what.tail, 0, cyc_ + 16});
        what.value = t2;
    }
    if (what.kind == Kind::Sync && media_follows_sync_) {
        media_epoch_ = gm_epoch_;
        media_follows_sync_ = false;
        media_step_cyc_ = cyc_;
    }
    rx_ = build(what);
    rx_what_ = std::move(what);
    rx_off_ = 0;
    rx_busy_ = true;
}

std::vector<uint8_t> GmStepHarness::build(const Outgoing& what) {
    switch (what.kind) {
    case Kind::Aaf: return aaf_pdu(static_cast<uint8_t>(what.seq), media_ns(cyc_)).b;
    case Kind::Crf: return crf_pdu(static_cast<uint8_t>(what.seq), media_ns(cyc_), crf_mr_).b;
    case Kind::Announce: return announce(what.seq, gm_id_, gm_priority_).b;
    case Kind::Sync: {
        Frame f = ptp(0x0, what.seq, 0x0208, 10);
        f.ts(0);
        return f.b;
    }
    case Kind::FollowUp: return follow_up(what.seq, what.value).b;
    case Kind::PdelayResp:
    case Kind::PdelayRespFu: {
        const bool resp = what.kind == Kind::PdelayResp;
        Frame f = ptp(resp ? 0x3 : 0xA, what.seq, resp ? 0x0200 : 0x0000, 20);
        f.ts(what.value);
        for (uint8_t v : what.tail) f.u8(v);
        return f.b;
    }
    case Kind::Aecp: return aecp(what.command, what.seq, what.tail).b;
    }
    return {};
}

void GmStepHarness::rx_drive() {
    dut_->s_axis_mac_rx_tvalid = rx_busy_;
    dut_->s_axis_mac_rx_tlast = rx_busy_ && rx_off_ + 8 >= rx_.size();
    uint64_t data = 0;
    uint8_t keep = 0;
    for (size_t i = 0; rx_busy_ && i < 8 && rx_off_ + i < rx_.size(); ++i) {
        data |= static_cast<uint64_t>(rx_[rx_off_ + i]) << (8 * i);
        keep = static_cast<uint8_t>(keep | (1u << i));
    }
    dut_->s_axis_mac_rx_tdata = data;
    dut_->s_axis_mac_rx_tkeep = keep;
}

//! One receive beat went in. The first beat of a Sync is the instant the DUT
//! stamps, so the Follow_Up's origin is the grandmaster's time at that
//! instant less the link. Pdelay uses the independent peer LocalClock.
void GmStepHarness::rx_accepted() {
    const bool first = rx_off_ == 0;
    rx_off_ += 8;
    if (first && rx_what_.kind == Kind::Sync) {
        const uint64_t origin = slew_origin_override_
            ? static_cast<uint64_t>(static_cast<int64_t>(phc_ns()) - kLinkNs - slew_offset_ns_)
            : gm_ns(cyc_) - static_cast<uint64_t>(kLinkNs);
        control_.push_back({Kind::FollowUp, rx_what_.seq, origin, {}, 0, cyc_ + 200});
    }
    if (rx_off_ >= rx_.size()) rx_busy_ = false;
}

void GmStepHarness::tx_edge() {
    if (!dut_->m_axis_mac_tx_tvalid) return;
    for (unsigned i = 0; i < 8; ++i)
        if (dut_->m_axis_mac_tx_tkeep & (1u << i))
            tx_cur_.push_back(static_cast<uint8_t>(dut_->m_axis_mac_tx_tdata >> (8 * i)));
    if (!dut_->m_axis_mac_tx_tlast) return;
    complete_tx();
    tx_cur_.clear();
}

void GmStepHarness::complete_tx() {
    observer_.offer(tx_cur_, cyc_);
    const auto& f = tx_cur_;
    if (f.size() > 21 && be(f, 12, 2) == 0x8100 && be(f, 16, 2) == 0x22F0 && f[18] == 0x02)
        talker_.push_back({cyc_, f[20], (f[21] & 1) != 0, (f[19] & 0x08) != 0});
    tx_frames_.push_back(f);
    if (peer_on_) service_pdelay();
}

//! Queue an answer to every Pdelay_Req once its launch has been reported
//! (#360); start_frame() supplies independent peer LocalClock timestamps.
void GmStepHarness::service_pdelay() {
    while (pd_scan_ < tx_frames_.size()) {
        const std::vector<uint8_t>& req = tx_frames_[pd_scan_];
        if (req.size() < 54 || be(req, 12, 2) != 0x88F7 || (req[14] & 0xF) != 0x2) {
            ++pd_scan_;
            continue;
        }
        uint64_t t1 = 0;
        uint64_t at_cycle = 0;
        if (!observer_.t1_of(0x2, static_cast<unsigned>(be(req, 44, 2)), &t1, &at_cycle)) return;
        const uint64_t t2 = at_cycle * kPhcTickNs - observer_.correction_ns() + kLinkNs;
        Outgoing resp{Kind::PdelayResp, static_cast<uint16_t>(be(req, 44, 2)), t2,
                      std::vector<uint8_t>(req.begin() + 34, req.begin() + 44), 0, cyc_ + 300};
        control_.push_back(resp);
        ++pd_scan_;
    }
}

void GmStepHarness::write(uint16_t addr, uint32_t value) {
    dut_->s_axi_awaddr = addr; dut_->s_axi_awvalid = 1;
    dut_->s_axi_wdata = value; dut_->s_axi_wstrb = 0xF; dut_->s_axi_wvalid = 1;
    dut_->s_axi_bready = 1;
    for (unsigned g = 0; g < 2048; ++g) {
        tick();
        if (fires_.aw) dut_->s_axi_awvalid = 0;
        if (fires_.w) dut_->s_axi_wvalid = 0;
        if (fires_.b) { dut_->s_axi_bready = 0; return; }
    }
    throw std::runtime_error("AXI write response timeout");
}

uint32_t GmStepHarness::read(uint16_t addr) {
    dut_->s_axi_araddr = addr; dut_->s_axi_arvalid = 1; dut_->s_axi_rready = 1;
    for (unsigned g = 0; g < 2048; ++g) {
        tick();
        if (fires_.ar) dut_->s_axi_arvalid = 0;
        if (fires_.r) { dut_->s_axi_rready = 0; return fires_.data; }
    }
    throw std::runtime_error("AXI read response timeout");
}

//! One command, sent once, and its answer: the solicited response, u = 0. None
//! fails a check of its own, since a pair of lost counter reads shows no change.
std::vector<uint8_t> GmStepHarness::aecp_transaction(uint16_t command, uint16_t seq,
                                                     const std::vector<uint8_t>& payload) {
    const size_t first = tx_frames_.size();
    control_.push_back({Kind::Aecp, seq, 0, payload, command, cyc_});
    for (uint64_t n = 0; n < 400000; ++n) {
        tick();
        for (size_t i = first; i < tx_frames_.size(); ++i) {
            const auto& f = tx_frames_[i];
            if (f.size() > 37 && be(f, 12, 2) == 0x22F0 && f[14] == 0xFB
                    && (f[15] & 0xF) == 1 && be(f, 34, 2) == seq
                    && be(f, 36, 2) == command)
                return f;
        }
    }
    char name[64];
    snprintf(name, sizeof name, "AECP command 0x%04X, sequence 0x%04X, is answered", command, seq);
    check_.that(name, false);
    return {};
}

std::vector<uint8_t> GmStepHarness::counters(uint16_t seq, uint16_t descriptor_type) {
    return aecp_transaction(0x0029, seq, {static_cast<uint8_t>(descriptor_type >> 8),
                                          static_cast<uint8_t>(descriptor_type), 0, 0});
}

//! One GET_COUNTERS quadlet: word 32 is counters_valid, 0..31 the block. A
//! missing answer validates nothing and reads a marker in every counter.
uint32_t GmStepHarness::counter_word(const std::vector<uint8_t>& response, unsigned word) {
    if (response.size() < 174 || word > 32) return word == 32 ? 0u : 0xDEADBEEFu;
    return static_cast<uint32_t>(be(response, word == 32 ? 42u : 46u + 4u * word, 4));
}

void GmStepHarness::reset() {
    dut_->axis_resetn = 0; dut_->gtx_resetn = 0;
    dut_->s_axi_awvalid = 0; dut_->s_axi_wvalid = 0; dut_->s_axi_arvalid = 0;
    dut_->s_axi_bready = 0; dut_->s_axi_rready = 0;
    dut_->m_axis_mac_tx_tready = 1;
    dut_->i_mac_speed = 2; dut_->i_link_up = 1; dut_->i_full_duplex = 1;
    dut_->i_mac_events = 0;
    dut_->i_mmcm_locked = 1;
    dut_->i_mmcm_ps_done = 0; dut_->i_mmcm_drp_rdy = 0; dut_->i_mmcm_drp_do = 0;
    dut_->i2s_sdout_i = 0; dut_->tdm_data_i = 0;
    dut_->tdm_bclk_i = 0; dut_->tdm_fsync_i = 0;
    dut_->clk_audio_i = 0; dut_->clk_tdm_i = 0;
    milan::tb::GptpLaunchObserver::tie_off(dut_);
    run_cycles(16);
    dut_->axis_resetn = 1; dut_->gtx_resetn = 1;
    run_cycles(64);
    // MAC_ADDR_LO/HI carry the wire bytes LSB-first (REGISTER_MAP 0x108).
    write(0x108, mac_octet(0) | (mac_octet(1) << 8) | (mac_octet(2) << 16) | (mac_octet(3) << 24));
    write(0x10C, mac_octet(4) | (mac_octet(5) << 8));
    write(0x608, static_cast<uint32_t>(kEntityId >> 32));
    write(0x604, static_cast<uint32_t>(kEntityId));
    write(0x504, static_cast<uint32_t>(kPhcTickNs << 24));
    run_cycles(256);
}

//! Pdelay until asCapable, GM A's Announce and Sync until the fabric verdict
//! is healthy. GM A is seconds ahead of the reset PHC, so the first pair
//! after asCapable rises is a link-up pair above 20 us: one step.
void GmStepHarness::acquire() {
    trace_ = Trace{};
    peer_on_ = true;
    next_sync_ = cyc_; next_announce_ = cyc_;
    uint32_t stat = 0;
    for (unsigned poll = 0; poll < 200; ++poll) {
        run_cycles(kClkHz / 20);
        stat = read(0x77C);
        if ((stat & 0x10003) == 0x10002) break;
    }
    check_.hex("acquisition: CLKV healthy (asCapable, sync, tu clear)", stat & 0x10003, 0x10002);
    check_.dec("acquisition: the link-up pair stepped the PHC once", trace_.step_pulses, 1);
    check_.dec("acquisition: the counter saw exactly that step", trace_.steps, 1);
    check_.that("acquisition: that step exceeds the 20 us link-up threshold",
                trace_.step_ns > 20000 || trace_.step_ns < -20000);
    check_.hex("acquisition: the published grandmaster is GM A",
               (uint64_t(read(0x628)) << 32) | read(0x624), kGmA);
}

//! The boot restore walk, as the firmware's nvm_boot() starts it on every
//! boot. Since processor pin d352bbaa AECP is held from reset until the D3
//! walk's terminal, and PP_CTRL[1] starts it; the AEM image is served from
//! reset, so the walk proves it and ends COMPLETE (done 1, CLOSED 0) before
//! the first AECP command below.
void GmStepHarness::start_the_boot_restore_walk() {
    constexpr uint16_t kPpCtrl = 0x920;
    constexpr uint16_t kPpStat = 0x924;
    constexpr uint32_t kDone = 1u << 2;
    constexpr uint32_t kClosed = 1u << 16;
    write(kPpCtrl, read(kPpCtrl) | 0x2u);
    uint32_t stat = 0;
    for (unsigned r = 0; r < 400 && !(stat & (kDone | kClosed)); ++r) {
        run_cycles(64);
        stat = read(kPpStat);
    }
    check_.hex("[BOOT] PP_STAT the restore walk sequenced (done 1, CLOSED 0)",
               stat & (kDone | kClosed), kDone);
}

//! CRF sink, listener, talker and the clock source, then the two feeds.
void GmStepHarness::provision_media() {
    write(0x73C, 0x00020001); write(0x740, 0x02000000); write(0x738, 0x1);
    write(0x800, 0);
    write(0x814, 0x00020000); write(0x818, 0x02000000);
    write(0x824, 0x02006000); write(0x828, 0x02050220);
    write(0x810, 1);
    write(0x900, 1);
    for (unsigned ch = 0; ch < 8; ++ch) {
        write(0x904, 0x100 | ch);
        write(0x908, 0xD000 | ((ch & 1) << 8) | (ch / 2));
    }
    write(0x654, 0x00020003);
    run_cycles(feed_delay_);
    media_on_ = true;
    next_aaf_ = cyc_ + kAafPeriodCyc;
    next_crf_ = cyc_ + kSlotGuardCyc;
    run_cycles(kClkHz / 20);
    const size_t source_talker0 = talker_.size();
    const auto set = aecp_transaction(0x0016, 0x7301, {0x00, 0x24, 0x00, 0x00,
                                                        0x00, kCrfClockSource, 0x00, 0x00});
    check_.dec("media: SET_CLOCK_SOURCE to the CRF answers SUCCESS",
               set.size() > 16 ? set[16] >> 3 : 255, 0);
    run_cycles(kClkHz / 10);
    check_.that("source control: PDUs bracket the source change",
                source_talker0 > 0 && talker_.size() > source_talker0 + 8);
    check_.dec("source control: a real source change toggles mr once",
               mr_toggles_since(source_talker0), 1);
    check_.dec("media: the root resolves the CRF selection",
               dut_->rootp->milan_datapath__DOT__crf_clk_selected_r, 1);
    check_.dec("media: the CRF sink is locked", read(0x738) >> 31, 1);
    check_.hex("media: the talker gate is open", read(0x66C) & 8, 8);
}

void GmStepHarness::baseline() {
    const size_t accepts0 = accepts_.size();
    const size_t sent0 = sent_.size();
    const size_t talker0 = talker_.size();
    const RenderCounts render0 = render_counts();
    run_cycles(kClkHz / 5);
    check_.that("baseline: the listener accepted PDUs", accepts_.size() - accepts0 > 100);
    const RenderGrade g = grade_presentation(sent0, sent_.size());
    report_presentation("baseline", g);
    const RenderCounts render1 = render_counts();
    check_.that("baseline: PDUs graded at the render stage's output", g.graded > 100);
    check_.dec("baseline: every PDU's six events presented once, in order",
               g.graded - g.presented + g.disorder, 0);
    check_.that("baseline: every PDU presented one offset after its send",
                g.offset_hi - g.offset_lo <= kOffsetSpreadCyc);
    check_.dec("baseline: the render stage refused nothing", render1.refused - render0.refused, 0);
    check_.dec("baseline: the render stage slipped nothing", render1.slips - render0.slips, 0);
    size_t uncertain = 0;
    for (size_t i = talker0; i < talker_.size(); ++i) uncertain += talker_[i].tu;
    check_.that("baseline: the talker streams", talker_.size() - talker0 > 100);
    //! FPGA-gPTP #82: the station is its own grandmaster from boot, so the
    //! step from its own identity to GM A is a grandmaster change (IEEE
    //! 802.1AS-2011 9.6.2.1: gmIdentity is the current grandmaster's whenever
    //! gmPresent, 10.2.3.13, is TRUE). The detector pulses once there; only
    //! 0 -> id is exempt. The talker opens after it and still streams.
    for (const GmPulse& p : gm_pulses_)
        printf("GMDET: pulse at cycle %llu, %016llx -> %016llx\n",
               static_cast<unsigned long long>(p.cyc),
               static_cast<unsigned long long>(p.from),
               static_cast<unsigned long long>(p.to));
    check_.that("boot grandmaster: the detector pulsed once, at this station's own identity -> GM A, "
                "and the baseline talker streams after it",
                gm_pulses_.size() == 1 && gm_pulses_[0].from == kThisClock &&
                gm_pulses_[0].to == kGmA && talker_.size() - talker0 > 100 &&
                talker_[talker0].cyc > gm_pulses_[0].cyc);
    if (talker_.size() > talker0 + 1)
        talker_interval_ = double(talker_.back().cyc - talker_[talker0].cyc)
                         / double(talker_.size() - talker0 - 1);
    printf("TALKER: baseline interval %.1f cycles\n", talker_interval_);
    check_.dec("baseline: no talker PDU carries tu", uncertain, 0);
}

//! GM B, 1.5 s ahead of GM A, is announced through the same parent and its
//! first Sync follows kGmSyncDelayCyc later. The peer's media timestamps
//! follow its grandmaster from the Announce on. Between the commit and the
//! step the talker's counters are read once more. Neither event may add
//! MEDIA_RESET when the media source remains unchanged (#602).
void GmStepHarness::change_grandmaster() {
    const auto sout0 = counters(0x7310, 0x0006);
    sin0_accepts_.first = accepts_.size();
    const auto sin0 = counters(0x7311, 0x0005);
    sin0_accepts_.second = accepts_.size();
    const RenderCounts render0 = render_counts();
    const size_t sent0 = sent_.size();
    const size_t talker0 = talker_.size();
    trace_ = Trace{};
    trace_.tu_prev = dut_->rootp->milan_datapath__DOT__clkv_tu_w;
    check_.dec("event: tu is clear before the change", trace_.tu_prev, 0);
    gm_id_ = kGmB; gm_priority_ = kPriorityB; gm_epoch_ += kGmStepNs;
    media_follows_sync_ = true;
    next_announce_ = cyc_;
    next_sync_ = cyc_ + kGmSyncDelayCyc;
    const uint64_t announced = cyc_;
    printf("EVENT: GM B announced at cycle %llu\n", static_cast<unsigned long long>(cyc_));
    while (!trace_.identity_cyc && cyc_ < announced + kGmSyncDelayCyc / 2) tick();
    const auto sout_mid = counters(0x7314, 0x0006);
    const uint64_t mid_cyc = cyc_;
    const uint64_t end = announced + kGmSyncDelayCyc + (2 * kHoldQuarters + 5) * kQtickCyc;
    if (cyc_ < end) run_cycles(end - cyc_);
    grade_the_event(sout0, sout_mid, mid_cyc, sin0, render0, sent0, talker0);
}

//! Issue #621: observe several complete Pdelay intervals after both signs.
//! The public GET_COUNTERS responses grade effects at their consumer boundary.
void GmStepHarness::check_small_grandmaster_steps() {
    for (const bool internal : {false, true}) {
        const uint8_t source = internal ? 0 : kCrfClockSource;
        const auto selected = aecp_transaction(0x0016, 0x7410, {0x00, 0x24, 0x00, 0x00,
                                                              0x00, source, 0x00, 0x00});
        check_.dec("621: clock selection succeeds", selected.size() > 16 ? selected[16] >> 3 : 255, 0);
        run_cycles(3 * kClkHz);
        check_.dec("621: root resolves selected clock source",
                   dut_->rootp->milan_datapath__DOT__crf_clk_selected_r, !internal);
        for (const int64_t delta : {10000000LL, -10000000LL}) {
            const auto avb0 = counters(0x7400, 0x0009);
            const auto domain0 = counters(0x7401, 0x0024);
            const auto sout0 = counters(0x7402, 0x0006);
            sin0_accepts_.first = accepts_.size();
            const auto sin0 = counters(0x7403, 0x0005);
            sin0_accepts_.second = accepts_.size();
            const size_t talker0 = talker_.size();
            trace_ = Trace{};
            trace_.tu_prev = dut_->rootp->milan_datapath__DOT__clkv_tu_w;
            check_.dec("621: tu clear before the step", trace_.tu_prev, 0);
            gm_id_ += 1; --gm_priority_; gm_epoch_ += delta;
            media_follows_sync_ = true;
            next_announce_ = cyc_; next_sync_ = cyc_ + kGmSyncDelayCyc;
            run_cycles(4 * kClkHz);
            const auto avb1 = counters(0x7404, 0x0009);
            const auto domain1 = counters(0x7405, 0x0024);
            const auto sout1 = counters(0x7406, 0x0006);
            sin1_accepts_.first = accepts_.size();
            const auto sin1 = counters(0x7407, 0x0005);
            sin1_accepts_.second = accepts_.size();
            printf("621: %s signed step %lld, tu episodes %llu\n", internal ? "INTERNAL" : "CRF",
                   static_cast<long long>(delta),
                   static_cast<unsigned long long>(trace_.tu_rises));
            check_.dec("621: exactly one step", trace_.step_pulses, 1);
            check_.that("621: signed 10 ms PHC step", trace_.step_ns > delta - 1000 && trace_.step_ns < delta + 1000);
            check_.dec("621: asCapable held every cycle", trace_.incapable_cycles, 0);
            check_.dec("621: valid link delay every cycle", trace_.bad_delay_cycles, 0);
            check_.dec("621: one tu episode", trace_.tu_rises, 1);
            check_.dec("621: tu clears again", dut_->rootp->milan_datapath__DOT__clkv_tu_w, 0);
            check_.dec("621: one GPTP_GM_CHANGED", counter_word(avb1, 5) - counter_word(avb0, 5), 1);
            // The existing compressed-clock model leaves the CRF servo unlocked.
            // Under #629 C1 this keeps CLOCK_DOMAIN unlocked while following.
            // At INTERNAL, the same tu episode must produce one public edge pair.
            check_.dec("621: CRF servo remains unlocked throughout", trace_.servo_locked_cycles, 0);
            check_.dec("621: CLOCK_DOMAIN UNLOCKED delta", counter_word(domain1, 1) - counter_word(domain0, 1), internal ? 1 : 0);
            check_.dec("621: CLOCK_DOMAIN LOCKED delta", counter_word(domain1, 0) - counter_word(domain0, 0), internal ? 1 : 0);
            check_.dec("621: no outgoing mr change", mr_toggles_since(talker0), 0);
            check_.dec("621: no MEDIA_RESET", counter_word(sout1, 2) - counter_word(sout0, 2), 0);
            grade_the_licence(talker0, sin0, sin1);
        }
    }
    const auto restored = aecp_transaction(0x0016, 0x7411, {0x00, 0x24, 0x00, 0x00,
                                                          0x00, kCrfClockSource, 0x00, 0x00});
    check_.dec("621: restore CRF selection succeeds", restored.size() > 16 ? restored[16] >> 3 : 255, 0);
    run_cycles(kClkHz / 10);
    check_.dec("621: CRF source restored", dut_->rootp->milan_datapath__DOT__crf_clk_selected_r, 1);
}

void GmStepHarness::grade_the_event(const std::vector<uint8_t>& sout0,
                                    const std::vector<uint8_t>& sout_mid, uint64_t mid_cyc,
                                    const std::vector<uint8_t>& sin0,
                                    const RenderCounts& render0, size_t sent0, size_t talker0) {
    printf("EVENT: identity %llu, counters read %llu, step pulse %llu, step %llu (%lld ns), "
           "tu rise %llu fall %llu\n",
           static_cast<unsigned long long>(trace_.identity_cyc),
           static_cast<unsigned long long>(mid_cyc),
           static_cast<unsigned long long>(trace_.step_pulse_cyc),
           static_cast<unsigned long long>(trace_.step_cyc),
           static_cast<long long>(trace_.step_ns),
           static_cast<unsigned long long>(trace_.tu_rise_cyc),
           static_cast<unsigned long long>(trace_.tu_fall_cyc));
    check_.that("event: the published grandmaster became GM B", trace_.identity_cyc != 0);
    check_.dec("event: the plane stepped the PHC exactly once", trace_.step_pulses, 1);
    check_.dec("event: the counter saw exactly that step", trace_.steps, 1);
    check_.that("event: the step is the 1.5 s between the grandmasters, within 1 us",
                trace_.step_ns > int64_t(kGmStepNs) - 1000
                && trace_.step_ns < int64_t(kGmStepNs) + 1000);
    check_.that("event: the step follows the commit", trace_.step_cyc > trace_.identity_cyc);
    check_.that("event: the counters were read between the commit and the step",
                mid_cyc > trace_.identity_cyc && mid_cyc < trace_.step_pulse_cyc);
    grade_uncertainty(talker0);
    const auto sout1 = counters(0x7312, 0x0006);
    sin1_accepts_.first = accepts_.size();
    const auto sin1 = counters(0x7313, 0x0005);
    sin1_accepts_.second = accepts_.size();
    grade_the_licence(talker0, sin0, sin1);
    grade_the_render(render0, sent0);
    grade_the_restart(talker0, sout0, sout_mid, sout1);
}

//! REQ-PTP-08 and Milan Annex B.1.1: tu is already set in the first cycle
//! the bank names GM B, and clears only a holdover after the step.
void GmStepHarness::grade_uncertainty(size_t talker0) {
    check_.dec("tu: set in the first cycle the bank names GM B", trace_.tu_at_identity, 1);
    check_.that("tu: cleared after the step", trace_.tu_fall_cyc > trace_.step_cyc);
    const uint64_t held = trace_.tu_fall_cyc - trace_.step_cyc;
    printf("TU: held %llu cycles after the step (quarter tick %llu)\n",
           static_cast<unsigned long long>(held), static_cast<unsigned long long>(kQtickCyc));
    check_.that("tu: held at least the 2 s holdover after the step", held >= (kHoldQuarters - 1) * kQtickCyc);
    check_.that("tu: cleared within the holdover's bound", held <= (kHoldQuarters + 1) * kQtickCyc);
    check_.dec("tu: clear at the end of the window", dut_->rootp->milan_datapath__DOT__clkv_tu_w, 0);
    size_t wrong = 0;
    size_t graded_hold = 0;
    size_t graded_after = 0;
    for (size_t i = talker0; i < talker_.size(); ++i) {
        const TxPdu& p = talker_[i];
        const bool in_hold = p.cyc > trace_.identity_cyc + kWireSettleCyc
                          && p.cyc + kWireSettleCyc < trace_.tu_fall_cyc;
        const bool after = p.cyc > trace_.tu_fall_cyc + kWireSettleCyc;
        if (!in_hold && !after) continue;
        graded_hold += in_hold;
        graded_after += after;
        if (p.tu != in_hold) ++wrong;
    }
    check_.that("tu: talker PDUs graded inside the hold", graded_hold > 100);
    check_.that("tu: talker PDUs graded after tu clears", graded_after > 100);
    check_.dec("tu: every talker PDU carries the verdict of its instant", wrong, 0);
}

//! REQ-PTP-08: uncertainty never stops a stream. The talker keeps its gate
//! and its cadence to the end of the graded window, which ends here: the
//! silence after its last PDU counts as a pause. The listener keeps its lock.
void GmStepHarness::grade_the_licence(size_t talker0, const std::vector<uint8_t>& sin0,
                                      const std::vector<uint8_t>& sin1) {
    check_.hex("licence: the talker gate is open after the event", read(0x66C) & 8, 8);
    if (talker_.size() <= talker0) {
        check_.fail("licence: the talker sent PDUs across the event");
        return;
    }
    const uint64_t window_end = cyc_;
    size_t gaps = 0;
    uint64_t longest = window_end - talker_.back().cyc;
    for (size_t i = talker0 + 1; i < talker_.size(); ++i) {
        if (talker_[i].seq != uint8_t(talker_[i - 1].seq + 1)) ++gaps;
        longest = std::max(longest, talker_[i].cyc - talker_[i - 1].cyc);
    }
    check_.dec("licence: no talker sequence gap across the event", gaps, 0);
    const uint64_t span = window_end - talker_[talker0].cyc;
    const uint64_t sent = talker_.size() - talker0 - 1;
    const double expected = double(span) / talker_interval_;
    printf("TALKER: %llu PDUs over %llu cycles to the window end (baseline rate: %.0f), "
           "longest pause %llu, last PDU %llu cycles before the end\n",
           static_cast<unsigned long long>(sent), static_cast<unsigned long long>(span),
           expected, static_cast<unsigned long long>(longest),
           static_cast<unsigned long long>(window_end - talker_.back().cyc));
    check_.that("licence: the talker never pauses beyond four of its intervals",
                double(longest) <= kTalkerPauseIntervals * talker_interval_);
    check_.that("licence: the talker keeps its baseline rate within 1%",
                double(sent) > 0.99 * expected && double(sent) < 1.01 * expected);
    //! FRAMES_RX moved by the accepts between the two snapshots, each taken
    //! somewhere inside its own transaction
    const uint64_t frames = counter_word(sin1, 11) - counter_word(sin0, 11);
    const size_t fewest = sin1_accepts_.first - sin0_accepts_.second;
    const size_t most = sin1_accepts_.second - sin0_accepts_.first;
    printf("LISTENER: counters valid 0x%x / 0x%x, EARLY_TIMESTAMP +%u, LATE_TIMESTAMP +%u, "
           "FRAMES_RX +%llu (accepts seen %zu..%zu)\n", counter_word(sin0, 32),
           counter_word(sin1, 32), counter_word(sin1, 10) - counter_word(sin0, 10),
           counter_word(sin1, 9) - counter_word(sin0, 9),
           static_cast<unsigned long long>(frames), fewest, most);
    check_.hex("licence: both Stream Input answers carry MEDIA_UNLOCKED and FRAMES_RX",
               counter_word(sin0, 32) & counter_word(sin1, 32) & kSinCountersUsed,
               kSinCountersUsed);
    check_.that("licence: FRAMES_RX advances by the PDUs the listener accepted",
                frames >= fewest && frames <= most && fewest > 100);
    check_.dec("licence: the listener stays locked (MEDIA_UNLOCKED unchanged)",
               counter_word(sin1, 1) - counter_word(sin0, 1), 0);
}

RenderCounts GmStepHarness::render_counts() const {
    const auto* root = dut_->rootp;
    RenderCounts c;
    c.refused = static_cast<uint32_t>(root->milan_datapath__DOT__rq_late_w) +
                static_cast<uint32_t>(root->milan_datapath__DOT__rq_early_w) +
                static_cast<uint32_t>(root->milan_datapath__DOT__rq_untimed_w);
    c.slips = root->milan_datapath__DOT__rq_slips_w;
    return c;
}

//! The PDUs sent [first, last), less those sent within kPresentWindowCyc of
//! now (their events may not be presented yet): each one's events are found
//! by its sequence number among those presented inside kPresentWindowCyc of
//! its send.
RenderGrade GmStepHarness::grade_presentation(size_t first, size_t last) const {
    RenderGrade g;
    uint64_t prev_last = 0;
    for (size_t j = first; j < last && j < sent_.size(); ++j) {
        const SentPdu& p = sent_[j];
        if (p.cyc + kPresentWindowCyc > cyc_) break;
        ++g.graded;
        const auto from = std::lower_bound(
            presented_.begin(), presented_.end(), p.cyc,
            [](const Presented& e, uint64_t c) { return e.cyc < c; });
        std::vector<const Presented*> mine;
        for (auto it = from; it != presented_.end() && it->cyc < p.cyc + kPresentWindowCyc; ++it)
            if (it->seq == p.seq) mine.push_back(&*it);
        if (mine.empty()) {
            ++g.refused;
            g.refused_lo = std::min(g.refused_lo, p.cyc);
            g.refused_hi = std::max(g.refused_hi, p.cyc);
            continue;
        }
        bool in_order = mine.size() == kRenderPduEvt;
        for (size_t k = 0; in_order && k < mine.size(); ++k) in_order = mine[k]->event == k;
        if (!in_order) { ++g.partial; continue; }
        ++g.presented;
        if (mine.front()->cyc <= prev_last) ++g.disorder;
        prev_last = mine.back()->cyc;
        const uint64_t offset = mine.front()->cyc - p.cyc;
        g.offset_lo = std::min(g.offset_lo, offset);
        g.offset_hi = std::max(g.offset_hi, offset);
    }
    return g;
}

void GmStepHarness::report_presentation(const char* tag, const RenderGrade& g) const {
    printf("RENDER: %s: %zu PDUs graded, %zu presented once in order, %zu refused, %zu in part,"
           " %zu out of order; send-to-presentation %llu..%llu cycles\n",
           tag, g.graded, g.presented, g.refused, g.partial, g.disorder,
           static_cast<unsigned long long>(g.presented ? g.offset_lo : 0),
           static_cast<unsigned long long>(g.offset_hi));
}

//! The presentation stage takes no re-base (#632): the PDUs stamped in GM B's
//! time and placed before this listener's step are refused and counted, their
//! frames one slip, and every other PDU keeps the baseline's one offset.
void GmStepHarness::grade_the_render(const RenderCounts& render0, size_t sent0) {
    const RenderGrade g = grade_presentation(sent0, sent_.size());
    report_presentation("across the event", g);
    const RenderCounts render1 = render_counts();
    printf("RENDER: the peer's media step at cycle %llu, the PHC's at %llu; refused PDUs sent "
           "%llu..%llu; the stage counted %u refused, %u slips\n",
           static_cast<unsigned long long>(media_step_cyc_),
           static_cast<unsigned long long>(trace_.step_cyc),
           static_cast<unsigned long long>(g.refused ? g.refused_lo : 0),
           static_cast<unsigned long long>(g.refused_hi),
           render1.refused - render0.refused, render1.slips - render0.slips);
    check_.that("render: PDUs graded across the event", g.graded > 100);
    check_.that("render: PDUs stamped in GM B's time before this listener's step were refused",
                g.refused >= 1);
    check_.that("render: ...and only those: every refused PDU was sent between the two steps",
                g.refused == 0 || (g.refused_lo >= media_step_cyc_ && g.refused_hi < trace_.step_cyc));
    check_.dec("render: every PDU not presented was refused by the stage and counted once",
               render1.refused - render0.refused, g.refused);
    check_.dec("render: every other PDU's six events presented once, in order",
               g.partial + g.disorder, 0);
    check_.dec("render: the refused PDUs' frames are one counted slip",
               render1.slips - render0.slips, 1);
    check_.that("render: nothing re-centres: every presented PDU keeps one offset across the event",
                g.offset_hi - g.offset_lo <= kOffsetSpreadCyc);
}

//! Count wire transitions including the first PDU after the stimulus.
size_t GmStepHarness::mr_toggles_since(size_t first) const {
    size_t toggles = 0;
    for (size_t i = std::max(size_t{1}, first); i < talker_.size(); ++i)
        if (talker_[i].mr != talker_[i - 1].mr) ++toggles;
    return toggles;
}

//! #602: a PHC-only re-base never requests 4.4.4.3 mr. Table 5.4
//! MEDIA_RESET reports transmitted toggles, so the step adds none.
void GmStepHarness::grade_the_restart(size_t talker0, const std::vector<uint8_t>& sout0,
                                      const std::vector<uint8_t>& sout_mid,
                                      const std::vector<uint8_t>& sout1) {
    check_.dec("restart: a PHC-only step leaves outgoing mr unchanged",
               mr_toggles_since(talker0), 0);
    check_.hex("restart: the Stream Output counters are valid before the change",
               counter_word(sout0, 32), 0x1F);
    check_.hex("restart: the Stream Output counters are valid between commit and step",
               counter_word(sout_mid, 32), 0x1F);
    check_.hex("restart: the Stream Output counters are valid after the event",
               counter_word(sout1, 32), 0x1F);
    check_.dec("restart: MEDIA_RESET does not move between the commit and the step",
               counter_word(sout_mid, 2) - counter_word(sout0, 2), 0);
    check_.dec("restart: a PHC-only step adds no MEDIA_RESET",
               counter_word(sout1, 2) - counter_word(sout0, 2), 0);
}

//! IEEE 1722-2016 10.4.3 remains mandatory after the PHC-only exclusion.
void GmStepHarness::check_crf_restart() {
    const size_t first = talker_.size();
    const unsigned steps0 = trace_.steps;
    check_.dec("CRF control: the selected sink starts locked", read(0x738) >> 31, 1);
    crf_mr_ = !crf_mr_;
    run_cycles(16 * kCrfPeriodCyc);
    check_.that("CRF control: outgoing PDUs bracket the received toggle",
                first > 0 && talker_.size() > first + 8);
    check_.dec("CRF control: selected CRF mr propagates exactly once",
               mr_toggles_since(first), 1);
    check_.dec("CRF control: the sink stays locked", read(0x738) >> 31, 1);
    check_.dec("CRF control: no PHC step supplies the restart", trace_.steps - steps0, 0);
}

//! Sweep the two real input paths, never forcing an internal request. The
//! receive pulse and CSR load must overlap on at least one observed cycle,
//! so a one-cycle PHC veto cannot survive merely by missing the stimulus.
//! Each trial allows more than eight outgoing AAF PDUs before the next one.
//! Pending requests merge, so these trials grade suppression. The isolated
//! PHC-step checks grade an added restart request.
void GmStepHarness::check_coincident_restart() {
    constexpr unsigned kPhases = 32;
    constexpr uint64_t kTrialCyc = 4 * kCrfPeriodCyc;
    const uint64_t steps0 = trace_.steps;
    const unsigned loads0 = settime_pulses_;
    const unsigned received0 = crf_toggle_pulses_;
    const unsigned overlap0 = coincident_pulses_;
    unsigned wrong_toggles = 0;
    unsigned short_windows = 0;
    unsigned unlocked = 0;
    // Postpone new Sync pairs until all trials finish. CRF and AAF keep
    // flowing; only software settime may step the PHC in this phase.
    next_sync_ = cyc_ + kPhases * (kTrialCyc + kCrfPeriodCyc);
    for (unsigned delay = 0; delay < kPhases; ++delay) {
        const uint64_t target = phc_ns() + 10000;
        write(0x510, static_cast<uint32_t>(target));
        write(0x514, static_cast<uint32_t>(target >> 32));
        const size_t first = talker_.size();
        const uint64_t begin = cyc_;
        const unsigned overlap_before = coincident_pulses_;
        crf_mr_ = !crf_mr_;
        while (crf_start_cyc_ < begin && cyc_ < begin + 2 * kCrfPeriodCyc) tick();
        check_.that("coincident: the toggled CRF PDU starts within its bound",
                    crf_start_cyc_ >= begin);
        run_cycles(delay);
        write(0x520, 1);
        run_cycles(kTrialCyc);
        const size_t toggles = mr_toggles_since(first);
        wrong_toggles += toggles != 1;
        short_windows += first == 0 || talker_.size() <= first + 8;
        unlocked += !dut_->rootp->milan_datapath__DOT__crf_locked_w;
        printf("COINCIDENT: delay %u, overlap %u, outgoing toggles %zu\n",
               delay, coincident_pulses_ - overlap_before, toggles);
    }
    check_.dec("coincident: every trial consumes one received CRF toggle",
               crf_toggle_pulses_ - received0, kPhases);
    check_.dec("coincident: every trial issues one software settime",
               settime_pulses_ - loads0, kPhases);
    check_.dec("coincident: every settime actually steps the PHC", trace_.steps - steps0, kPhases);
    check_.that("coincident: received CRF mr overlaps the PHC re-base pulse",
                coincident_pulses_ > overlap0);
    check_.dec("coincident: PDUs bracket every trial and complete the hold", short_windows, 0);
    check_.dec("coincident: the selected CRF sink stays locked", unlocked, 0);
    check_.dec("coincident: a PHC step does not suppress the CRF restart", wrong_toggles, 0);
}

//! Wire-driven policy verdict from the real engine through the actual
//! shadow/datapath/servo port. Unit tests grade lock and rate integration;
//! this compressed-clock leg grades transport and every release-tail edge.
void GmStepHarness::check_slew_connection() {
    slew_origin_override_ = true;
    slew_offset_ns_ = 0;
    run_cycles(3 * kSyncPeriodCyc);
    check_.dec("slew path: in-band pairs clear the plane level",
               dut_->rootp->milan_datapath__DOT__gptp_slew_active_w, 0);
    const unsigned steps0 = trace_.steps;
    slew_probe_ = true;
    slew_offset_ns_ = 90000;
    run_cycles(kSyncPeriodCyc + 10000);
    const int32_t offset = static_cast<int32_t>(dut_->rootp->milan_datapath__DOT__gptp_pub_offset_w);
    check_.that("slew path: consumed offset is between 80 and 100 us",
                offset > 80000 && offset < 100000);
    check_.dec("slew path: the plane raises its level",
               dut_->rootp->milan_datapath__DOT__gptp_slew_active_w, 1);
    check_.that("slew path: the actual servo receives the level", slew_high_samples_ > 100);
    slew_offset_ns_ = 0;
    run_cycles(3 * kSyncPeriodCyc);
    check_.dec("slew path: measured completion lowers the level",
               dut_->rootp->milan_datapath__DOT__gptp_slew_active_w, 0);
    check_.dec("slew path: completion happened once", slew_falls_, 1);
    check_.that("slew path: PHC advances witness the release tail", slew_tail_samples_ > 0);
    check_.dec("slew path: every staged sample covers the PHC tail", slew_alignment_errors_, 0);
    check_.dec("slew path: servo clears after the PHC tail",
               dut_->rootp->milan_datapath__DOT__g_mmcm_servo__DOT__mmcm_servo__DOT__phc_slew_q_r, 0);
    check_.dec("slew path: a policy slew never steps the PHC", trace_.steps - steps0, 0);
    slew_probe_ = false;
}

//! #1007: the three offset words, read over the bus while the real engine follows a grandmaster. The time is read
//! only after a newer pair, so it must be the one that the read of the offset kept.
void GmStepHarness::check_offset_registers() {
    constexpr uint16_t kOffset = 0x7F4;
    constexpr uint16_t kTimeLow = 0x7F8;
    constexpr uint16_t kTimeHigh = 0x7FC;
    const auto* root = dut_->rootp;
    slew_offset_ns_ = -90000;
    run_cycles(kSyncPeriodCyc + 10000);
    const uint32_t engine_offset = root->milan_datapath__DOT__gptp_pub_offset_w;
    const uint64_t engine_time = root->milan_datapath__DOT__gptp_pub_offset_time_w;
    const uint32_t offset = read(kOffset);
    check_.that("offset words: a clock behind its grandmaster reads -100 to -80 us",
                static_cast<int32_t>(offset) > -100000 && static_cast<int32_t>(offset) < -80000);
    check_.dec("offset words: the register is the engine's offset", offset, engine_offset);
    slew_offset_ns_ = 0;
    run_cycles(kSyncPeriodCyc);
    check_.that("offset words: a newer pair moves the plane's time",
                root->milan_datapath__DOT__gptp_pub_offset_time_w > engine_time);
    const uint64_t low = read(kTimeLow);
    const uint64_t kept = static_cast<uint64_t>(read(kTimeHigh)) << 32 | low;
    check_.dec("offset words: a time read later still belongs to that offset", kept, engine_time);
    run_cycles(3 * kSyncPeriodCyc);
    read(kOffset);
    check_.that("offset words: the next read of the offset keeps a newer time", read(kTimeLow) != low);
    printf("OFFSET WORDS: %d ns at %llu ns\n", static_cast<int32_t>(offset), static_cast<unsigned long long>(kept));
}

int GmStepHarness::run() {
    printf("gmstep: 2 MHz fabric, 8 ns PHC, quarter tick %llu cycles\n",
           static_cast<unsigned long long>(kQtickCyc));
    try {
        reset();
        acquire();
        start_the_boot_restore_walk();
        provision_media();
        baseline();
        change_grandmaster();
        if (small_steps_) check_small_grandmaster_steps();
        else printf("gmstep: the #621 small-step phase is left out (--no-small-steps)\n");
        check_crf_restart();
        check_slew_connection();
        check_offset_registers();
        check_coincident_restart();
    } catch (const std::exception& e) {
        check_.fail(e.what());
        printf("NOT RUN: the remaining phases after a bounded transport failure\n");
    }
    printf("simulated_cycles=%llu\n", static_cast<unsigned long long>(cyc_));
    return check_.report();
}

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    setvbuf(stdout, nullptr, _IOLBF, 0);
    std::vector<std::string> args(argv + 1, argv + argc);
    const auto skip = std::find(args.begin(), args.end(), "--no-small-steps");
    const bool small_steps = skip == args.end();
    if (!small_steps) args.erase(skip);
    const bool option = std::any_of(args.begin(), args.end(),
                                    [](const std::string& a) { return a.rfind("--", 0) == 0; });
    if (args.empty() || args.size() > 2 || option) {
        fprintf(stderr, "usage: %s <aem image> [feed delay cycles] [--no-small-steps]\n", argv[0]);
        return 2;
    }
    uint64_t feed_delay = 0;
    if (args.size() == 2) {
        const std::string& text = args[1];
        if (text.empty() || text.find_first_not_of("0123456789") != std::string::npos
                || text.size() > 6) {
            fprintf(stderr, "gmstep: the feed delay %s is not a cycle count below 10^6\n", text.c_str());
            return 2;
        }
        feed_delay = std::stoull(text);
    }
    std::ifstream file(args[0], std::ios::binary);
    std::vector<uint8_t> image{std::istreambuf_iterator<char>(file),
                               std::istreambuf_iterator<char>()};
    if (image.empty()) {
        fprintf(stderr, "gmstep: the AEM image %s is missing or empty\n", args[0].c_str());
        return 2;
    }
    printf("gmstep: feed delay %llu cycles\n", static_cast<unsigned long long>(feed_delay));
    GmStepHarness harness(std::move(image), feed_delay, small_steps);
    return harness.run();
}
