// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// gPTP fabric slice: KL_gptp_shadow (tap + engine + lane + ticket +
// ledger) + the real timestamp_counter + the real KL_link_guard +
// KL_gptp_gmii_launch observing the wrapper's framed octet stream as the
// stand-in MAC -- the loop closes ENTIRELY in fabric. That observation
// point is the #360 repair: a time taken where the datapath hands a frame
// to the MAC is upstream of everything the MAC queues, so the egress time
// is RECONSTRUCTED from an observed launch rather than captured at the
// handover. Unlike tb/verilator/gptp_plane (byte faces, exact
// integer model), this bench drives the WIDE faces the datapath splice
// will connect and NO timestamp ever enters from the harness: ingress
// stamps ride the tap's commit-pulse side FIFO, egress results come from
// the launch observer through the ledger, and the pdelay/offset checks are
// RANGE assertions around harness-recorded fabric time.
//
//  1  boot -> Pdelay_Req appears on the wide lane, header byte-exact
//     through the gearbox; the boundary stamper supplies t1 by itself
//  2  a manual exchange: the responder computes its residence field
//     from observed fabric time so the measured delay lands ~600 ns;
//     asCapable stays low after one exchange
//  3  the auto-responder raises asCapable at the second exchange
//  4  announce -> adopt; sync pairs -> offset in range; a short closed
//     loop against a +100 ppm master locks the REAL counter
//  5  classify negatives: an AVTP ethertype frame between gPTP ones is
//     invisible; a runt is dropped harmlessly
//  6  an OVERSIZE gPTP frame (> the tap FIFO) is dropped inside the
//     FIFO -- the NEXT sync's ingress stamp must be its own (this is
//     the check that falsifies an accept-time ts push)
//  7  a back-to-back burst overflows the tap FIFO: drops are COUNTED,
//     and the plane keeps working afterwards

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>
#include <verilated.h>
#include "Vgptp_shadow_wrap.h"
#include "../../common/verilator_harness.hpp"
#include "../../common/gptp_tx_flags.hpp"

//! A PHC time whose upper half is not 0 (#1007).
constexpr uint64_t kPhcBeyond32Bits = 5ull << 32;
constexpr uint64_t OUR_CID = 0x02A1B2FFFEC3D4E5ull;
constexpr uint64_t PEER_CID = 0x0080E1FFFE112233ull;
//! This plane's clockQuality, from the build (#843): the Makefile reads the
//! generator's CQ_C, whose clockAccuracy is 0x22 since FPGA-gPTP #100. The
//! peer Announces below carry it too, so they tie the plane on clockQuality
//! and priority1 decides every contest.
#ifndef OUR_CQ_TB
#error "Makefile must pass OUR_CQ_TB, the clockQuality of the image it builds"
#endif
constexpr uint32_t OUR_CQ = OUR_CQ_TB;
constexpr uint64_t GMID = 0x00AACCFFFE010203ull;
constexpr uint64_t GMID2 = 0x00AACCFFFE010204ull;
constexpr uint64_t GMID_EMPTY = 0x00AACCFFFE010205ull;
constexpr uint64_t PEER2_CID = 0x0080E1FFFE112244ull;
constexpr uint64_t PATH_HOP = 0x00DDBBFFFE000001ull;
constexpr uint64_t PATH_HOP2 = 0x00DDBBFFFE000002ull;
constexpr uint64_t PATH_HOP3 = 0x00DDBBFFFE000003ull;
constexpr uint64_t PATH_HOP4 = 0x00DDBBFFFE000004ull;
constexpr uint64_t PATH_HOP5 = 0x00DDBBFFFE000005ull;
constexpr uint64_t PATH_HOP6 = 0x00DDBBFFFE000006ull;

constexpr uint32_t FL_PRESENT = 1;
constexpr uint32_t FL_AMGM = 2;
constexpr uint32_t FL_ASCAP = 4;
constexpr uint32_t FL_SYNCOK = 8;

//! The lane the tap and the transmitter share is 64 bits: eight bytes per
//! beat, one tkeep bit each, and eight bits per byte in the packer's shift.
constexpr size_t kLaneBytes = 8;
constexpr unsigned kByteBits = 8;
//! Clocks rst_n is held low, at boot and at every warm reset below.
constexpr int kResetTicks = 8;

//! The reconstruction this bench must reproduce EXACTLY. The mean-corrected
//! crossing phase leaves half a PHC tick (4 ns at the 8 ns shape this
//! bench's counter runs) and the wrapper's ordered record queue costs one
//! further tick before the plane captures, so a correct reconstruction
//! lands 12 ns after the framer's own launch reference. In the product that
//! queue does not exist and the residue is the half tick alone.
constexpr int64_t kReconNominalNs = 12;
//! The only term of the published error budget that is not deterministic
//! here: `timestamp_out` is the integer field of a Q(64).24 accumulator, so
//! once the servo applies a fractional addend the reported value trails the
//! accumulator by up to one integer nanosecond. Nothing else is allowed to
//! move, which is what makes a dropped register stage - a whole 8 ns tick -
//! a failure rather than noise.
constexpr int64_t kPhcTruncNs = 1;
//! The plane's own history window, in its own cycles, and an addend far
//! outside the declared envelope. The envelope is the producer's own
//! integrator clamp at this configuration; three times it is unambiguously
//! outside, whatever rounding either side uses.
constexpr int kReconGuardCyc = 64;
constexpr int32_t kAdjExcursion = 3 * 1677722;

struct Frame {
  std::vector<uint8_t> b;
  void u8(uint8_t v) { b.push_back(v); }
  void u16(uint16_t v) { u8(v >> 8); u8(v & 0xFF); }
  void u32(uint32_t v) { u16(v >> 16); u16(v & 0xFFFF); }
  void u48(uint64_t v) { u16((v >> 32) & 0xFFFF); u32(v & 0xFFFFFFFF); }
  void u64(uint64_t v) { u32(v >> 32); u32(v & 0xFFFFFFFF); }
  void ts(uint64_t ns) { u48(ns / 1000000000ull); u32(ns % 1000000000ull); }
};

static Frame ptp(uint8_t mtype, uint16_t seq, uint64_t corr,
                 uint16_t flags, uint16_t body_len,
                 uint64_t src = PEER_CID, uint16_t etype = 0x88F7) {
  Frame f;
  f.u48(0x0180C200000Eull);
  f.u48(0x0080E1112233ull);
  f.u16(etype);
  f.u8(0x10 | mtype); f.u8(0x02);
  f.u16(34 + body_len);
  f.u8(0); f.u8(0);
  f.u16(flags);
  f.u64(corr);
  f.u32(0);
  f.u64(src); f.u16(1);
  f.u16(seq);
  f.u8(0x05); f.u8(0x7F);
  return f;
}

//! A complete Follow_Up: 802.1AS-2011 Table 11-9 makes the information TLV
//! of 11.4.4.3 a FIELD of the 76-octet message (11.4.4.2.2 places it first
//! after the fixed fields), so the header's 34 octets, the 10-octet
//! preciseOriginTimestamp and this 32-octet TLV are the shortest legal
//! Follow_Up; the parser refuses anything shorter (FPGA-gPTP #11), which is
//! why the bench cannot send the 44-octet shape it used to.
static Frame follow_up(uint16_t seq, uint64_t origin_ns) {
  // flags: ptpTimescale, "Reserved as TRUE, ignored on reception" for
  // every message type (802.1AS-2011 Table 10-6, clause 10.5.2.2.6,
  // octet 1 bit 3), which is what wire.py sends too
  Frame g = ptp(0x8, seq, 0, 0x0008, 42);
  g.ts(origin_ns);
  g.u16(0x0003); g.u16(28);              // tlvType, lengthField (11.4.4.3.2/3)
  g.u8(0x00); g.u8(0x80); g.u8(0xC2);    // organizationId 00-80-C2
  g.u8(0x00); g.u8(0x00); g.u8(0x01);    // organizationSubType 1
  g.u32(0);                              // cumulativeScaledRateOffset
  g.u16(0);                              // gmTimeBaseIndicator
  g.u64(0); g.u32(0);                    // lastGmPhaseChange (12 octets)
  g.u32(0);                              // scaledLastGmFreqChange
  return g;
}

static uint64_t fld48(const std::vector<uint8_t> &f, size_t o) {
  uint64_t v = 0;
  for (int i = 0; i < 6; i++) v = (v << 8) | f[o + i];
  return v;
}
static uint16_t fld16(const std::vector<uint8_t> &f, size_t o) {
  return static_cast<uint16_t>((static_cast<uint16_t>(f[o]) << 8) | f[o + 1]);
}
static uint32_t fld32(const std::vector<uint8_t> &f, size_t o) {
  uint32_t v = 0;
  for (int i = 0; i < 4; i++) v = (v << 8) | f[o + i];
  return v;
}
static uint64_t fld64(const std::vector<uint8_t> &f, size_t o) {
  uint64_t v = 0;
  for (int i = 0; i < 8; i++) v = (v << 8) | f[o + i];
  return v;
}
static uint64_t timestamp_field_ns(const std::vector<uint8_t> &f, size_t o) {
  return fld48(f, o) * 1000000000ull + fld32(f, o + 6);
}

static bool near(int64_t v, int64_t c, int64_t tol) {
  return v >= c - tol && v <= c + tol;
}

namespace {

//! The whole bench: the fabric slice, the peer that answers its pdelay
//! exchanges, and the phases that prove the loop closes in fabric. Every
//! former file-scope variable is a member here, so no phase can be read
//! without the state it moves being in view (Core Guidelines I.2).
class GptpShadowHarness {
 public:
  //! Every phase, in order; what the body of `main` became. The
  //! single-argument `run(n)` below is the clock-stepping overload the
  //! phases call, and the two never collide: one takes a count.
  int run() {
    drive_boot_reset();
    const std::vector<uint8_t> req = check_boot_pdelay_request_is_exact();
    check_equal_sequence_request_collision(req);
    check_one_exchange_measures_the_delay();
    check_second_exchange_raises_capability();
    check_announce_adoption_and_path_trace();
    check_sync_offset_and_closed_loop_lock();
    check_the_offset_time_names_its_pair();
    check_gm_switch_marks_time_uncertain();
    check_foreign_ethertype_and_runt_are_invisible();
    check_oversize_frame_cannot_skew_the_next_stamp();
    check_wrong_fcs_frames_are_dropped();
    check_overflow_drops_are_counted();
    check_burst_never_laps_the_stamp_ring();
    check_fifo_drops_do_not_leak_ring_slots();
    check_wrong_fcs_frames_are_no_loss_when_full();
    check_wrong_fcs_frame_takes_no_place();
    check_shed_path_does_not_leak_across_bursts();
    check_long_frame_shed_stays_atomic();
    check_shed_count_is_ethertype_gated();
    const size_t master_mark = ride_quietly_to_grandmaster();
    check_master_sync_collision(master_mark);
    check_master_emits_all_three_types(master_mark);
    check_same_type_response_ownership();
    check_warm_reset_clears_the_request_owner();
    check_warm_reset_clears_the_sync_owner();
    check_every_stamp_names_its_own_frame();
    check_a_record_that_is_not_this_frames_is_refused();
    check_recovery_demand_survives_an_unaccepted_request();
    check_phc_trajectory_qualification();
    check_an_aged_head_is_not_retired();
    check_each_mastership_runs_on_this_oscillator();
    check_the_first_master_announce_leaves_at_once();
    check_withheld_credit_postpones_the_first_announce();
    check_sync_down_to_half_the_interval();
    check_the_link_delay_verdict();
    check_fence_on_a_beat_taken_with_the_hold(FenceArm::kFirstTaken);
    check_fence_on_a_beat_taken_with_the_hold(FenceArm::kLastTaken);
    check_fence_on_a_beat_taken_with_the_hold(FenceArm::kWaiting);
    check_the_offset_time_from_reset_to_reset();
    check_own_answer_across_the_servos_step();

    milan::tb::GptpTxFlags tx_flags;
    for (const auto& frame : txf) tx_flags.observe(frame);
    tx_flags.report([this](const char* name, uint64_t got, uint64_t expected) {
      expect(name, got, expected);
    }, milan::tb::GptpTxFlags::all_types);

    printf("%d checks: %d PASS, %d FAIL\n", checks, checks - fails, fails);
    return fails ? 1 : 0;
  }

 private:
  //! The Verilated model, owned for the harness's whole lifetime, and the
  //! observing pointer through which every phase drives it.
  const milan::tb::Model<Vgptp_shadow_wrap> model_;
  Vgptp_shadow_wrap *dut = model_.get();
  int checks = 0;
  int fails = 0;
  uint64_t cyc = 0;
  //! #214: every RESULT the engine accepted, in delivery order, with both
  //! of its tags. A result names the frame it belongs to by {sequenceId,
  //! messageType}; the sequence alone cannot, because a Pdelay_Req carries
  //! our own counter while a Pdelay_Resp echoes the peer's and the two can
  //! coincide. Since #360 the ledger delivers one result per admitted frame
  //! IN FRAME ORDER, so `stamps[k]` is frame `txf[k]`'s result and the
  //! pairing is positional rather than a tag lookup.
  struct Stamp { uint16_t seq; uint8_t type; uint64_t ns; uint8_t ok; };
  std::vector<Stamp> stamps;
  //! Every launch record the observer produced, in wire order.
  struct Rec { uint16_t seq; uint8_t type; uint16_t oidx; uint8_t delta;
               uint8_t abort; };
  std::vector<Rec> records;
  //! Per frame, in wire order: did the test-only record queue delay this
  //! frame's record? A delayed record is captured against a LATER PHC
  //! value, which is a fixture artefact rather than anything the wire can
  //! do, so the reconstruction VALUE law excludes exactly these frames and
  //! counts them. Their tag, position and ownership laws still apply.
  std::vector<uint8_t> rec_delayed;
  //! THE INDEPENDENT LAUNCH REFERENCE, one per framed frame in wire order:
  //! the PHC at the edge the bench framer launched frame octet 0. The
  //! reconstruction under test never touches it.
  std::vector<uint64_t> launch_ns;
  std::vector<std::vector<uint8_t>> txf;   // unpacked lane frames
  std::vector<uint64_t> txf_cyc;           // bench cycle of each frame's last beat
  std::vector<uint64_t> tx_sof_phc;        // phc at each frame's beat0
  //! every adjtime the counter took, the whole run (the #107 phases' step law)
  uint64_t phc_steps = 0;
  //! the clock whose edge last moved the PHC by more than its tick, read off the PHC itself (#1337)
  uint64_t phc_jump_cyc = 0;
  //! the clock each frame of `launch_ns` launched at
  std::vector<uint64_t> launch_cyc;
  //! the clocks the published master bit rose and fell at, the whole run
  std::vector<uint64_t> gm_rise_cyc;
  std::vector<uint64_t> gm_fall_cyc;
  bool gm_published = false;
  //! Phase 24's watch: `tick()` counts the clocks at which the plane named
  //! anything but GMID, asCapable and sync-ok. It starts at the first
  //! publication after `arm()`. No clock is left out, also not in a helper.
  struct SlaveWatch {
    bool armed = false;
    bool on = false;
    uint64_t first_cyc = 0;
    uint64_t gm_wrong = 0;
    uint64_t not_capable = 0;
    uint64_t no_sync = 0;
    void arm() { *this = SlaveWatch{}; armed = true; }
    void stop() { armed = on = false; }
  };
  SlaveWatch slave_watch;
  //! A root reset erases the ledger's transaction epoch: entries are
  //! dropped and no result is returned for them, which is the documented
  //! exception to one-result-per-frame. The run therefore checks that law
  //! PER EPOCH and keeps the totals across them, rather than pretending a
  //! reset never happened.
  size_t epoch_txf_base = 0;
  int law_frames = 0;
  int law_results = 0;
  int law_tag_wrong = 0;
  int law_seq_wrong = 0;
  int law_recon_wrong = 0;
  int law_type_mask = 0;
  int law_erased = 0;
  int law_recon_exempt = 0;
  std::vector<uint8_t> cur;
  bool in_tx = false;
  bool tx_first = true;

  //! The complete outward bank may change only with its commit pulse.
  bool pub_watch = false;
  uint64_t last_pub_gm = 0;
  uint64_t last_pub_parent = 0;
  uint64_t last_pub_annq = 0;
  uint64_t last_pub_path_head = 0;
  uint64_t last_pub_path_tail0 = 0;
  uint64_t last_pub_path_tail1 = 0;
  uint64_t last_pub_path_tail6 = 0;
  uint32_t last_pub_flags = 0;
  uint32_t last_pub_pdelay = 0;
  uint32_t last_pub_offset = 0;
  uint64_t last_pub_offset_time = 0;
  //! the PHC at the edge of the last commit, read here and not from the bank
  uint64_t commit_phc = 0;
  uint8_t last_pub_path_count = 0;
  uint8_t last_pub_path_gen = 0;
  unsigned pub_commits = 0;
  unsigned pub_changes = 0;
  unsigned pub_unguarded_changes = 0;

  //! issue #122: capture the ingress-ts ring push/pop stamps during a burst
  std::vector<uint64_t> g_pushed;
  std::vector<uint64_t> g_popped;
  bool g_ts_capture = false;
  //! While true, send_wide() marks each last beat, as the MAC does for a
  //! frame with a wrong FCS (#1035).
  bool wrong_fcs = false;

  // ---- the peer: answers pdelay with residence computed from observed
  // fabric time, so the measured delay lands near D_NOM. The harness's
  // own records give the EXPECTED delay exactly, up to the few-tick skew
  // between its observation points and the fabric latches ---------------
  static constexpr int64_t D_NOM = 600;
  size_t pd_seen = 0;
  bool pd_on = false;
  int64_t pd_target = D_NOM;             // may be legal negative noise
  int64_t pd_expect = 0;                // the last exchange's D
  //! The last exchange's expected delay is only a prediction when the
  //! fixture did NOT delay that request's record: a delayed record is
  //! captured against a later PHC, so the plane's own t1 legitimately sits
  //! after the launch the peer measured. Phases that grade the delay wait
  //! for an undelayed exchange rather than widening their tolerance.
  bool pd_expect_valid = false;
  int pd_answers = 0;                   // requests this peer answered
  //! Phase 22's peer answers so that the plane's own four stamps give
  //! exactly `pd_target`: see `answer_exactly`.
  bool pd_exact = false;

  size_t tx_seen = 0;

  //! Phase 14's two peer requests: the sequence, requesting clock identity
  //! and requesting port every step of the ownership proof compares to.
  static constexpr uint16_t Q1 = 0x1111;
  static constexpr uint16_t Q2 = 0x2222;
  static constexpr uint64_t C1 = PEER_CID;
  static constexpr uint64_t C2 = 0x001122FFFE334455ull;
  static constexpr uint16_t P1 = 1;
  static constexpr uint16_t P2 = 2;

  void expect(const char *what, uint64_t got, uint64_t exp) {
    checks++;
    if (got != exp) {
      fails++;
      printf("FAIL %-32s got %016llx exp %016llx\n", what,
             static_cast<unsigned long long>(got),
             static_cast<unsigned long long>(exp));
    }
  }

  uint64_t phc() { return dut->phc_ns_o; }

  //! The published bank may change only with its commit. This counts both and keeps the bank for the next edge.
  void watch_publication(uint64_t phc_at_edge) {
    if (!dut->rst_n) {
      // A later warm reset starts a new publication epoch.  Do not compare the
      // reset value against the pre-reset bank and call that reset transition an
      // uncommitted runtime publication.
      pub_watch = false;
    } else {
      if (!pub_watch) {
        pub_watch = true;
      } else {
        const bool changed = dut->pub_gm_id_o != last_pub_gm
                          || dut->pub_parent_id_o != last_pub_parent
                          || dut->pub_flags_o != last_pub_flags
                          || dut->pub_pdelay_ns_o != last_pub_pdelay
                          || dut->pub_offset_o != last_pub_offset
                          || dut->pub_offset_time_o != last_pub_offset_time
                          || dut->pub_annq_o != last_pub_annq
                          || dut->pub_path_count_o != last_pub_path_count
                          || dut->pub_path_head_o != last_pub_path_head
                          || dut->pub_path_tail0_o != last_pub_path_tail0
                          || dut->pub_path_tail1_o != last_pub_path_tail1
                          || dut->pub_path_tail6_o != last_pub_path_tail6
                          || dut->pub_path_gen_o != last_pub_path_gen;
        if (changed) {
          pub_changes++;
          if (!dut->pub_commit_o) pub_unguarded_changes++;
        }
      }
      if (dut->pub_commit_o) {
        pub_commits++;
        commit_phc = phc_at_edge;
      }
      last_pub_gm = dut->pub_gm_id_o;
      last_pub_parent = dut->pub_parent_id_o;
      last_pub_flags = dut->pub_flags_o;
      last_pub_pdelay = dut->pub_pdelay_ns_o;
      last_pub_offset = dut->pub_offset_o;
      last_pub_offset_time = dut->pub_offset_time_o;
      last_pub_annq = dut->pub_annq_o;
      last_pub_path_count = dut->pub_path_count_o;
      last_pub_path_head = dut->pub_path_head_o;
      last_pub_path_tail0 = dut->pub_path_tail0_o;
      last_pub_path_tail1 = dut->pub_path_tail1_o;
      last_pub_path_tail6 = dut->pub_path_tail6_o;
      last_pub_path_gen = dut->pub_path_gen_o;
    }
  }

  void tick() {
    dut->clk_i = 0; dut->eval();
    //! Sample the engine face immediately before the active edge: the tuple
    //! is consumed AT this edge and the queue head moves after it, so a
    //! post-edge read would miss the very delivery whose order this trace
    //! exists to prove.
    if (dut->dbg_eng_txts_v_o)
      stamps.push_back({static_cast<uint16_t>(dut->dbg_eng_txts_seq_o),
                        static_cast<uint8_t>(dut->dbg_eng_txts_type_o),
                        dut->dbg_eng_txts_ns_o,
                        static_cast<uint8_t>(dut->dbg_eng_txts_ok_o)});
    //! A transfer is the value presented immediately before the active edge.
    //! Sampling after the edge loses a last beat when a producer drops valid
    //! in response to that same handshake -- a distinction the backpressure
    //! phase deliberately exercises.
    if (dut->tx_tvalid_o && dut->tx_tready_i) {
      if (tx_first) {
        cur.clear();
        in_tx = true;
        tx_sof_phc.push_back(phc());
      }
      for (size_t i = 0; i < kLaneBytes; i++)
        if ((dut->tx_tkeep_o >> i) & 1)
          cur.push_back((dut->tx_tdata_o >> (kByteBits * i)) & 0xFF);
      if (dut->tx_tlast_o) {
        txf.push_back(cur);
        txf_cyc.push_back(cyc);
        in_tx = false;
        tx_first = true;
      } else {
        tx_first = false;
      }
    }
    const uint64_t phc_at_edge = phc();
    dut->clk_i = 1; dut->eval();
    watch_publication(phc_at_edge);
    if (g_ts_capture) {
      if (dut->dbg_tspush_v_o) g_pushed.push_back(dut->dbg_tspush_o);
      if (dut->dbg_tspop_v_o)  g_popped.push_back(dut->dbg_rx_ts_o);
    }
    //! the observer's own records and the framer's independent launch
    //! reference, both in wire order
    if (dut->dbg_launch_v_o) {
      launch_ns.push_back(dut->dbg_launch_phc_o);
      launch_cyc.push_back(cyc);
    }
    if (dut->dbg_rec_v_o && !dut->dbg_rec_kind_o)
      records.push_back({static_cast<uint16_t>(dut->dbg_rec_seq_o),
                         static_cast<uint8_t>(dut->dbg_rec_type_o),
                         static_cast<uint16_t>(dut->dbg_rec_oidx_o),
                         static_cast<uint8_t>(dut->dbg_rec_delta_o),
                         static_cast<uint8_t>(dut->dbg_rec_abort_o)});
    if (dut->dbg_dut_rec_v_o && !dut->dbg_dut_rec_kind_o)
      rec_delayed.push_back(
          static_cast<uint8_t>(dut->dbg_dut_rec_delayed_o));
    if (dut->dbg_phc_step_v_o) phc_steps++;
    if (!near(static_cast<int64_t>(phc() - phc_at_edge), kPhcTickNs, kPhcTickNs)) phc_jump_cyc = cyc;
    //! every published role change, to the clock (the #106 phases' instants)
    const bool gm_now_published = (dut->pub_flags_o & FL_AMGM) != 0;
    if (gm_now_published != gm_published) {
      (gm_now_published ? gm_rise_cyc : gm_fall_cyc).push_back(cyc);
      gm_published = gm_now_published;
    }
    watch_the_slave();
    cyc++;
  }

  void watch_the_slave() {
    if (slave_watch.armed && !slave_watch.on && dut->pub_commit_o) {
      slave_watch.on = true;
      slave_watch.first_cyc = cyc;
    }
    if (!slave_watch.on) return;
    const uint32_t flags = dut->pub_flags_o;
    slave_watch.gm_wrong += dut->pub_gm_id_o != GMID || !(flags & FL_PRESENT);
    slave_watch.not_capable += !(flags & FL_ASCAP);
    slave_watch.no_sync += !(flags & FL_SYNCOK);
  }

  void run(uint64_t n) { while (n--) tick(); }

  //! pack bytes into 64-bit beats and drive the tap (harness is the DMA
  //! consumer too: tready held high)
  void send_wide(const std::vector<uint8_t> &bytes) {
    size_t n = bytes.size();
    for (size_t off = 0; off < n; off += kLaneBytes) {
      uint64_t d = 0;
      uint8_t k = 0;
      for (size_t i = 0; i < kLaneBytes && off + i < n; i++) {
        d |= static_cast<uint64_t>(bytes[off + i]) << (kByteBits * i);
        k |= static_cast<uint8_t>(1u << i);
      }
      dut->rx_tdata_i = d;
      dut->rx_tkeep_i = k;
      dut->rx_tvalid_i = 1;
      dut->rx_tready_i = 1;
      dut->rx_tlast_i = (off + kLaneBytes >= n);
      dut->rx_tuser_i = wrong_fcs && dut->rx_tlast_i;
      tick();
    }
    dut->rx_tvalid_i = 0;
    dut->rx_tlast_i = 0;
    dut->rx_tuser_i = 0;
  }

  //! Answer the request whose result is `stamps[ei]` from a peer whose
  //! clock is this counter plus a constant. t1 is the plane's own result
  //! and t4 the stamp the tap pushed for the response, so t3 = t4 + K makes
  //! the neighborRateRatio window exactly 1 and t2 = t1 + K + 2 pd_target
  //! makes the delay exactly pd_target, whatever the servo is trimming.
  bool answer_exactly(uint16_t seq, size_t ei) {
    constexpr uint64_t kPeerAhead = 5000000ull;
    for (int w = 0; w < 4000 && stamps.size() <= ei; w++) tick();
    if (stamps.size() <= ei) return false;
    Frame f = ptp(0x3, seq, 0, 0x0200, 20);
    f.ts(stamps[ei].ns + kPeerAhead + static_cast<uint64_t>(2 * pd_target));
    f.u64(OUR_CID); f.u16(1);
    g_pushed.clear();
    g_ts_capture = true;
    send_wide(f.b);
    run(50);
    g_ts_capture = false;
    if (g_pushed.size() != 1) return false;
    Frame g = ptp(0xA, seq, 0, 0x0000, 20);
    g.ts(g_pushed[0] + kPeerAhead);
    g.u64(OUR_CID); g.u16(1);
    send_wide(g.b);
    run(50);
    return true;
  }

  void service_pdelay() {
    while (pd_seen < txf.size()) {
      size_t i = pd_seen;
      if (txf[i].size() <= 14 || (txf[i][14] & 0xF) != 0x2) {
        pd_seen++;
        continue;
      }
      pd_seen++;
      if (!pd_on) continue;
      uint16_t seq = static_cast<uint16_t>((txf[i][44] << 8) | txf[i][45]);
      //! THE PEER'S t1 IS THE HARNESS'S OWN LAUNCH REFERENCE, not the
      //! plane's computed one: the framer's PHC at the edge it launched
      //! this frame's octet 0. Since #360 the frame's timestamp point is
      //! its launch, so a peer that still used the lane's first accepted
      //! beat would be computing a delay against an instant the standard
      //! does not name - and would hide exactly the queueing error this
      //! work exists to remove.
      //! `launch_ns` and `rec_delayed` are per EPOCH - a root reset erases
      //! the plane's transaction epoch and the harness's view of it with
      //! the same edge - while `txf` is the whole run, so the frame's index
      //! inside its own epoch is what indexes them.
      if (i < epoch_txf_base) continue;
      const size_t ei = i - epoch_txf_base;
      for (int w = 0; w < 4000 && launch_ns.size() <= ei; w++) tick();
      if (launch_ns.size() <= ei) continue;
      uint64_t t1 = launch_ns[ei];
      pd_expect_valid = (ei >= rec_delayed.size()) || !rec_delayed[ei];
      run(300);                                // a real turnaround, > 2*D_NOM
      if (pd_exact) {
        if (!answer_exactly(seq, ei)) continue;
        pd_answers++;
        continue;
      }
      uint64_t t2 = 5000000ull + phc();
      Frame f = ptp(0x3, seq, 0, 0x0200, 20);
      f.ts(t2); f.u64(OUR_CID); f.u16(1);
      // residence = (fabric turnaround) - 2*D_NOM, computed at send time;
      // the tap stamps t4 within a beat of the first wide beat below
      int64_t resid = static_cast<int64_t>(phc() - t1) - 2 * pd_target;
      uint64_t t3 = t2 + static_cast<uint64_t>(resid);
      uint64_t t4_est = phc() + 8;             // the next tick's beat 0
      pd_expect = (static_cast<int64_t>(t4_est - t1) - resid) / 2;
      send_wide(f.b);
      run(50);
      Frame g = ptp(0xA, seq, 0, 0x0000, 20);
      g.ts(t3); g.u64(OUR_CID); g.u16(1);
      send_wide(g.b);
      run(50);
      pd_answers++;
    }
  }

  void run_svc(uint64_t n) {
    while (n--) { tick(); if ((n & 255) == 0) service_pdelay(); }
  }

  bool wait_flags(uint32_t mask, uint32_t want, uint64_t max_ticks) {
    for (uint64_t n = 0; n < max_ticks; n++) {
      if ((dut->pub_flags_o & mask) == want) return true;
      tick();
      if ((n & 255) == 0) service_pdelay();
    }
    return false;
  }

  std::vector<uint8_t> wait_tx(int mtype, uint64_t max_cycles,
                               size_t *idx_out = nullptr) {
    for (uint64_t n = 0; n < max_cycles; n++) {
      while (tx_seen < txf.size()) {
        size_t i = tx_seen++;
        if (mtype < 0 || (txf[i].size() > 14 && (txf[i][14] & 0xF) == mtype)) {
          if (idx_out) *idx_out = i;
          return txf[i];
        }
      }
      tick();
      if ((n & 255) == 0) service_pdelay();
    }
    printf("FAIL wait_tx type %d: timeout\n", mtype);
    fails++; checks++;
    return {};
  }

  //! Index in `txf` of the first frame of message type `mt` and sequence
  //! `seq` transmitted since `mark`, or -1 when the lane never carried it.
  int find_frame(size_t mark, uint8_t mt, uint16_t seq) const {
    for (size_t i = mark; i < txf.size(); i++)
      if (txf[i].size() > 45 && (txf[i][14] & 0xF) == mt &&
          fld16(txf[i], 44) == seq)
        return static_cast<int>(i);
    return -1;
  }

  //! build a minimal classifiable 0x88F7 (or foreign-ethertype) frame
  std::vector<uint8_t> tapframe(size_t len, bool gptp) {
      std::vector<uint8_t> f(len, 0);
    const std::array<uint8_t, 6> da = {0x01, 0x80, 0xC2, 0x00, 0x00, 0x0E};
    const std::array<uint8_t, 6> sa = {0x00, 0x80, 0xE1, 0x11, 0x22, 0x33};
      for (int i = 0; i < 6; i++) { f[i] = da[i]; f[6 + i] = sa[i]; }
      f[12] = gptp ? 0x88 : 0x22;
      f[13] = gptp ? 0xF7 : 0xF0;
      f[14] = 0x10; f[15] = 0x02;
      return f;
  }

  //! An Announce's logMessageInterval, frame octet 47 (802.1AS-2011 10.5.2.2.11).
  //! The bench's frames carry 0x7F, which the engine watches for 2^19
  //! intervals (FPGA-gPTP #100), so their port ages by the sync receipt
  //! timeout. The #106 phases send 0, a one-second interval, whose receipt
  //! watch is three intervals, 3 s (10.3.9.1).
  static constexpr size_t kLogIntervalOctet = 47;

  void announce(uint16_t seq, uint8_t p1, uint64_t gmid,
                uint64_t src = PEER_CID, uint8_t log_interval = 0x7F) {
    //! Present-PathTrace control: use three identities so this wide-face
    //! integration bench proves more than a reconstructed `{GM,parent}` path.
    Frame a = ptp(0xB, seq, 0, 0x0008, 58, src);
    a.b[kLogIntervalOctet] = log_interval;
    for (int i = 0; i < 10; i++) a.u8(0);
    a.u16(0xFFC4); a.u8(0);
    a.u8(p1); a.u32(OUR_CQ); a.u8(248);
    a.u64(gmid);
    a.u16(2); a.u8(0xA0);
    a.u16(0x0008); a.u16(24);
    a.u64(gmid); a.u64(PATH_HOP); a.u64(src);
    send_wide(a.b);
    run_svc(4000);
  }

  void announce_eight_path(uint16_t seq, uint8_t p1, uint64_t gmid,
                           uint64_t src = PEER_CID) {
    //! Exercise the parent's complete fixed-width ABI, including slot seven.
    //! A loop bound accidentally shortened to the smaller smoke-test path must
    //! fail even though the donor itself still publishes all eight entries.
    Frame a = ptp(0xB, seq, 0, 0x0008, 98, src);
    for (int i = 0; i < 10; i++) a.u8(0);
    a.u16(0xFFC4); a.u8(0);
    a.u8(p1); a.u32(OUR_CQ); a.u8(248);
    a.u64(gmid);
    a.u16(7); a.u8(0xA0);
    a.u16(0x0008); a.u16(64);
    a.u64(gmid); a.u64(PATH_HOP); a.u64(PATH_HOP2); a.u64(PATH_HOP3);
    a.u64(PATH_HOP4); a.u64(PATH_HOP5); a.u64(PATH_HOP6); a.u64(src);
    send_wide(a.b);
    run_svc(4000);
  }

  void announce_without_path(uint16_t seq, uint8_t p1, uint64_t gmid,
                             uint64_t src = PEER_CID) {
    //! An exact fixed Announce has no suffix. The donor publishes its selected
    //! GM/parent scalars and keeps the previous pathTrace (IEEE 802.1AS-2011
    //! 10.3.10.2.1 d), FPGA-gPTP #87).
    Frame a = ptp(0xB, seq, 0, 0x0008, 30, src);
    for (int i = 0; i < 10; i++) a.u8(0);
    a.u16(0xFFC4); a.u8(0);
    a.u8(p1); a.u32(OUR_CQ); a.u8(248);
    a.u64(gmid);
    a.u16(0); a.u8(0xA0);
    send_wide(a.b);
    run_svc(4000);
  }

  void announce_one_path(uint16_t seq, uint8_t p1, uint64_t gmid) {
    //! Explicit one-entry PathTrace from a directly connected GM. This is not
    //! the absent-TLV spelling: its served sequence is exactly `[GM]`.
    announce_path(seq, p1, gmid, gmid, {gmid});
  }

  void announce_path(uint16_t seq, uint8_t p1, uint64_t gmid, uint64_t src,
                     const std::vector<uint64_t> &path) {
    //! A present PathTrace TLV with exactly `path`, an empty one included
    //! (FPGA-gPTP #88): d) copies it as received, its head whatever it is.
    Frame a = ptp(0xB, seq, 0, 0x0008,
                  static_cast<uint16_t>(34 + 8 * path.size()), src);
    for (int i = 0; i < 10; i++) a.u8(0);
    a.u16(0xFFC4); a.u8(0);
    a.u8(p1); a.u32(OUR_CQ); a.u8(248);
    a.u64(gmid);
    a.u16(0); a.u8(0xA0);
    a.u16(0x0008); a.u16(static_cast<uint16_t>(8 * path.size()));
    for (uint64_t hop : path) a.u64(hop);
    send_wide(a.b);
    run_svc(4000);
  }

  void sync_pair(uint16_t seq, uint64_t origin_delta,
                 uint64_t *measured_at) {
    // origin = (tap-stamp-to-be) - origin_delta: the harness reads the
    // counter just before injecting; the tap stamps within a beat
    Frame f = ptp(0x0, seq, 0, 0x0208, 10);
    f.ts(0);
    uint64_t at = phc();
    send_wide(f.b);
    run(30);
    Frame g = follow_up(seq, at - origin_delta);
    send_wide(g.b);
    run(4000);
    if (measured_at) *measured_at = at;
  }

  //! The boot reset the whole run starts from: every input at its idle
  //! level while rst_n is held low for kResetTicks clocks.
  void drive_boot_reset() {
    dut->rst_n = 0;
    dut->rx_tvalid_i = 0; dut->rx_tlast_i = 0; dut->rx_tdata_i = 0;
    dut->rx_tkeep_i = 0; dut->rx_tready_i = 1;
    dut->tx_tready_i = 1;
    dut->rechold_en_i = 0; dut->rechold_type_i = 0;
    dut->rechold_release_i = 0;
    dut->recfault_en_i = 0; dut->recfault_mode_i = 0;
    dut->linkg_dis_i = 0; dut->linkg_freeze_i = 0;
    dut->cfg_mac_reinit_i = 0; dut->eth_alive_i = 1; dut->obs_rst_i = 0;
    //! the PHC's own controls at their product values: running, at the
    //! 8.0 ns Q8.24 step this bench's counter is sized for, with the
    //! plane's own servo owning the addend
    dut->phc_en_i = 1; dut->phc_incr_i = 0x08000000u;
    dut->phc_adj_ovr_en_i = 0; dut->phc_adj_ovr_i = 0;
    dut->phc_load_i = 0; dut->phc_tod_wr_i = 0;
    for (int i = 0; i < kResetTicks; i++) tick();
    dut->rst_n = 1;
  }

  //! Wait until the ledger has delivered the result for frame `idx`. Since
  //! #360 a result is not produced at the frame's first MAC beat any more:
  //! it waits for the frame to LAUNCH and for its record to cross back, so
  //! a phase that reads `stamps[idx]` has to wait for it rather than assume
  //! it is already there.
  bool wait_result(size_t idx, uint64_t max_cycles = 200000) {
    for (uint64_t k = 0; k < max_cycles && stamps.size() <= idx; k++) tick();
    return stamps.size() > idx;
  }

  //! Wait until the record queue's head is the one the hold gate selected.
  bool wait_rec_held(uint64_t max_cycles = 500000) {
    for (uint64_t k = 0; k < max_cycles && !dut->dbg_rec_held_o; k++) tick();
    return dut->dbg_rec_held_o != 0;
  }

  //! Fold the epoch that is ending into the whole-run laws and start a new
  //! one. Called before every root reset and once at the end.
  void close_epoch() {
    const size_t n_frame = txf.size() - epoch_txf_base;
    law_frames  += static_cast<int>(n_frame);
    law_results += static_cast<int>(stamps.size());
    if (stamps.size() < n_frame)
      law_erased += static_cast<int>(n_frame - stamps.size());
    for (size_t k = 0; k < stamps.size() && k < n_frame; k++) {
      const std::vector<uint8_t> &f = txf[epoch_txf_base + k];
      if (f.size() < 46) continue;
      const int ty = f[14] & 0xF;
      if (stamps[k].type != ty) law_tag_wrong++;
      if (stamps[k].seq !=
          static_cast<uint16_t>((f[44] << 8) | f[45])) law_seq_wrong++;
      // THE RECONSTRUCTION, against a reference the design never produced:
      // the PHC the framer sampled when it launched this frame's octet 0.
      // The crossing's sampling phase is exactly one fabric tick in this
      // single-clock bench, so the mean-corrected result sits half a tick
      // late by construction; anything beyond one tick is a dropped term.
      if (stamps[k].ok && k < launch_ns.size() && k < rec_delayed.size()) {
        if (rec_delayed[k]) {
          law_recon_exempt++;
        } else {
          const int64_t err = static_cast<int64_t>(stamps[k].ns) -
                              static_cast<int64_t>(launch_ns[k]);
          const int64_t dev = err - kReconNominalNs;
          if (dev < -kPhcTruncNs || dev > kPhcTruncNs) law_recon_wrong++;
        }
      }
      law_type_mask |= 1 << ty;
    }
    epoch_txf_base = txf.size();
    stamps.clear();
    records.clear();
    launch_ns.clear();
    launch_cyc.clear();
    rec_delayed.clear();
  }

  //! Release exactly one held record.
  void release_rec() {
    dut->rechold_release_i = 1;
    tick();
    dut->rechold_release_i = 0;
    tick();
  }

  // ---- 1: boot -> Pdelay_Req byte-exact through the gearbox -------------
  // Hold its REAL launch record so a same-sequence response is admitted
  // behind it. Nothing is fabricated: the held record is the observer's own
  // and only its arrival at the ledger is delayed.
  std::vector<uint8_t> check_boot_pdelay_request_is_exact() {
    dut->rechold_type_i = 0x2;
    dut->rechold_en_i = 1;
    size_t req_idx = 0;
    std::vector<uint8_t> req = wait_tx(0x2, 3200000, &req_idx);
    if (!req.empty()) {
      expect("pdreq length", req.size(), 68);
      expect("pdreq DA", fld48(req, 0), 0x0180C200000Eull);
      expect("pdreq etype+type",
             (static_cast<uint64_t>(req[12]) << 16) |
                 (static_cast<uint64_t>(req[13]) << 8) | req[14],
             0x88F712ull);
      expect("pdreq srcCID", fld48(req, 34), OUR_CID >> 16);
    }
    expect("asCapable low at boot", dut->pub_flags_o & FL_ASCAP, 0);
    if (!req.empty()) {
      uint16_t req_seq = static_cast<uint16_t>((req[44] << 8) | req[45]);
      expect("the request's launch record reaches the ledger head",
             wait_rec_held() ? 1 : 0, 1);
      expect("held record keeps sequenceId", dut->dbg_rec_held_seq_o, req_seq);
      expect("held record keeps messageType",
             dut->dbg_rec_held_type_o, static_cast<uint8_t>(req[14] & 0xF));
      // #214: the record names the frame by BOTH tags, read off the frame's
      // own octets at the wire. A Pdelay_Req is messageType 0x2
      // (802.1AS-2011 Table 11-3), the low nibble of wire byte 14.
      if (req_idx < records.size()) {
        expect("the req's record carries messageType 0x2",
               records[req_idx].type, static_cast<uint8_t>(req[14] & 0xF));
        expect("the req's record carries its own sequenceId",
               records[req_idx].seq, req_seq);
        // the whole-frame cycle distance, measured and not assumed: a
        // fragmented frame produces another value and aborts
        expect("the req's record measured the contracted cycle distance",
               records[req_idx].delta, 45);
        expect("the req's record is not an abort", records[req_idx].abort, 0);
        expect("the req's record takes the next observer position",
               records[req_idx].oidx, static_cast<uint16_t>(req_idx));
      }
      // nothing has been delivered while the record is held: the ledger is
      // ordered, so the frame behind it waits too
      expect("a held record delivers no result", stamps.size(), req_idx);
    }
    return req;
  }

  // ---- 1c: equal-sequence Req/Resp claims, ORDERED ownership ------------
  // Both endpoints' request counters start at zero. While our type-2 claim
  // waits on its held launch record, a peer request with the SAME sequence
  // draws a type-3 response onto the wire. Two frames are then live carrying
  // one 16-bit sequence, which is precisely the case a tag lookup cannot
  // resolve. The ledger resolves it by POSITION: nothing is delivered while
  // the older record is held, and on release each frame receives its own
  // result, in the order the frames left.
  //! ACCEPTANCE B5: two frames carrying the same legal sequenceId in one
  //! interval are both credited, each to its own transaction.
  void check_equal_sequence_request_collision(const std::vector<uint8_t> &req) {
    expect("boot request record is held for collision", dut->dbg_rec_held_o, 1);
    dut->rechold_en_i = 0;
    uint16_t boot_clash = req.empty() ? 0 :
        static_cast<uint16_t>((req[44] << 8) | req[45]);
    size_t boot_eng_mark = stamps.size();
    uint16_t boot_ev_drop = dut->dbg_ev_drop_o;
    size_t mark = txf.size();
    tx_seen = mark;
    {
      Frame rq = ptp(0x2, boot_clash, 0, 0x0000, 20, PEER_CID);
      rq.u64(0); rq.u64(0); rq.u32(0);
      send_wide(rq.b);
      size_t ri = 0;
      std::vector<uint8_t> rsp = wait_tx(0x3, 200000, &ri);
      expect("equal request sequences: the peer request is answered",
             rsp.empty() ? 0 : 1, 1);
      if (!rsp.empty())
        expect("equal request sequences: Resp echoes the common sequence",
               static_cast<uint16_t>((rsp[44] << 8) | rsp[45]), boot_clash);
      run(4000);
      // The response's OWN Follow_Up is built from the response's RESULT,
      // and that result sits behind the held record. A plane that answered
      // it anyway would be crediting the response with somebody else's time.
      expect("a held record delivers no result to the engine",
             stamps.size(), boot_eng_mark);
      expect("no Resp_Follow_Up can be built while the result is owed",
             find_frame(mark, 0xA, boot_clash) < 0 ? 1 : 0, 1);
      expect("the held record is still held", dut->dbg_rec_held_o, 1);
    }
    release_rec();
    run(4000);
    expect("the released record delivers the request and then the response",
           stamps.size() >= boot_eng_mark + 2 ? 1 : 0, 1);
    if (stamps.size() >= boot_eng_mark + 2) {
      expect("collision delivery 1 is the older Pdelay_Req",
             stamps[boot_eng_mark].type, 0x2);
      expect("collision delivery 2 is the Pdelay_Resp behind it",
             stamps[boot_eng_mark + 1].type, 0x3);
      for (size_t k = boot_eng_mark; k < boot_eng_mark + 2; k++)
        expect("both collision deliveries share the sequenceId",
               stamps[k].seq, boot_clash);
      expect("collision delivery 1 is a measurement",
             stamps[boot_eng_mark].ok, 1);
      expect("collision delivery 2 is a measurement",
             stamps[boot_eng_mark + 1].ok, 1);
      expect("the two deliveries carry DIFFERENT times",
             stamps[boot_eng_mark].ns != stamps[boot_eng_mark + 1].ns ? 1 : 0,
             1);
    }
    std::vector<uint8_t> rfu = wait_tx(0xA, 400000);
    expect("the response's own result builds its Resp_Follow_Up",
           rfu.empty() ? 0 : 1, 1);
    if (!rfu.empty() && stamps.size() >= boot_eng_mark + 2) {
      expect("Resp_FU echoes the common sequence",
             static_cast<uint16_t>((rfu[44] << 8) | rfu[45]), boot_clash);
      expect("Resp_FU carries the RESPONSE's time, not the request's",
             timestamp_field_ns(rfu, 48), stamps[boot_eng_mark + 1].ns);
    }
    expect("request collision changed no engine-event drop count",
           dut->dbg_ev_drop_o, boot_ev_drop);
    expect("request collision discarded no record", dut->dbg_txts_disc_o, 0);
    expect("request collision raised no barrier", dut->dbg_txts_barr_o, 0);
  }

  // ---- 2: fabric-timed exchanges; not capable at one --------------------
  //! ACCEPTANCE B4: a complete exchange through the real donor and the real return path
  //! yields the expected peer delay.
  void check_one_exchange_measures_the_delay() {
    pd_seen = 0;                      // answer the boot request too
    pd_on = true;
    service_pdelay();
    run_svc(8000);
    expect("one exchange not capable", dut->pub_flags_o & FL_ASCAP, 0);
    // The boot request's record was deliberately delayed by the collision
    // fixture above, so its t1 is not the launch the peer measured. Grade
    // the first exchange the fixture did not touch instead.
    for (uint64_t n = 0; n < 8000000ull &&
                         !(pd_expect_valid && dut->pub_pdelay_ns_o != 0); n++) {
      tick();
      if ((n & 255) == 0) service_pdelay();
    }
    expect("an undelayed exchange was graded", pd_expect_valid ? 1 : 0, 1);
    expect("pdelay matches the records",
           near(static_cast<int32_t>(dut->pub_pdelay_ns_o), pd_expect, 32), 1);
  }

  // ---- 3: the second exchange raises asCapable ---------------------------
  //! ACCEPTANCE B4: and establishes asCapable.
  void check_second_exchange_raises_capability() {
    expect("capable at the second exchange",
           wait_flags(FL_ASCAP, FL_ASCAP, 6000000ull), 1);

    // A symmetric exchange can legitimately measure a small negative delay.
    // The donor must retain that signed value for its acceptance decision (and
    // therefore keep asCapable), while the parent's unsigned public bank must
    // publish zero.  Removing the sign-bit clamp exposes ~2^32 ns here; forcing
    // every delay to zero instead fails the positive 600 ns phase above.
    pd_target = -40;
    for (uint64_t n = 0;
         n < 6000000ull && !(pd_expect < 0 && dut->pub_pdelay_ns_o == 0);
         n++) {
      tick();
      if ((n & 255) == 0) service_pdelay();
    }
    expect("negative pdelay exchange really measured below zero",
           pd_expect < 0, 1);
    expect("negative pdelay clamps at the unsigned publication boundary",
           dut->pub_pdelay_ns_o, 0);
    expect("negative pdelay noise preserves asCapable",
           dut->pub_flags_o & FL_ASCAP, FL_ASCAP);
    pd_target = D_NOM;
    for (uint64_t n = 0;
         n < 6000000ull && !(pd_expect > 0 && dut->pub_pdelay_ns_o > 0);
         n++) {
      tick();
      if ((n & 255) == 0) service_pdelay();
    }
    expect("positive pdelay resumes after the clamp probe",
           pd_expect > 0 && dut->pub_pdelay_ns_o > 0, 1);
  }

  //! FPGA-gPTP #88: an empty pathSequence is {thisClock}, and a path
  //! headed by another identity is served from that head. `gen_one` is the
  //! generation before; returns the one the last step spends.
  uint8_t check_the_path_is_served_from_its_head(uint8_t gen_one) {
    announce_path(16, 90, GMID_EMPTY, GMID_EMPTY, {});
    const uint8_t gen_self = static_cast<uint8_t>((gen_one + 1u) & 0xFu);
    expect("empty PathTrace publishes count one", dut->pub_path_count_o, 1);
    expect("empty PathTrace publishes thisClock at entry 0",
           dut->pub_path_head_o, OUR_CID);
    expect("explicit to empty path spends one path generation",
           dut->pub_path_gen_o, gen_self);
    announce_path(17, 90, GMID_EMPTY, GMID_EMPTY, {PATH_HOP, GMID_EMPTY});
    const uint8_t gen_head = static_cast<uint8_t>((gen_self + 1u) & 0xFu);
    expect("path headed elsewhere publishes count three",
           dut->pub_path_count_o, 3);
    expect("path headed elsewhere publishes the received head",
           dut->pub_path_head_o, PATH_HOP);
    expect("path headed elsewhere keeps the GM scalar",
           dut->pub_gm_id_o, GMID_EMPTY);
    expect("path headed elsewhere ends with thisClock",
           dut->pub_path_tail1_o, OUR_CID);
    expect("path headed elsewhere spends one path generation",
           dut->pub_path_gen_o, gen_head);
    //! Only entry 0 changes: the count and every tail are equal, so a
    //! generation comparator that skips entry 0 misses this path change.
    announce_path(18, 90, GMID_EMPTY, GMID_EMPTY, {PATH_HOP2, GMID_EMPTY});
    const uint8_t gen_entry0 =
        static_cast<uint8_t>((gen_head + 1u) & 0xFu);
    expect("entry-0-only change keeps count three",
           dut->pub_path_count_o, 3);
    expect("entry-0-only change publishes the new head",
           dut->pub_path_head_o, PATH_HOP2);
    expect("entry-0-only change keeps tail 1", dut->pub_path_tail0_o,
           GMID_EMPTY);
    expect("entry-0-only change keeps tail 2", dut->pub_path_tail1_o,
           OUR_CID);
    expect("entry-0-only change spends one path generation",
           dut->pub_path_gen_o, gen_entry0);
    return gen_entry0;
  }

  // ---- 4: adopt; offsets in range; the counter locks ---------------------
  void check_announce_adoption_and_path_trace() {
    announce(10, 100, GMID);
    expect("adopted", dut->pub_flags_o & 3, FL_PRESENT);
    expect("pub gm id", dut->pub_gm_id_o, GMID);
    expect("pub parent id", dut->pub_parent_id_o, PEER_CID);
    expect("published full path count", dut->pub_path_count_o, 4);
    expect("published path head is the received head", dut->pub_path_head_o,
           GMID);
    expect("published path middle hop", dut->pub_path_tail0_o, PATH_HOP);
    expect("published path source tail", dut->pub_path_tail1_o, PEER_CID);
    {
      //! Mutation bars for the parent contract. A GM term in the
      //! path-generation comparator, or a TLV-less Announce served as empty,
      //! fails this arm. Scalar GM selection remains independent of the served
      //! path, and without a TLV that path is the previous one (FPGA-gPTP #87).
      const uint8_t gen_present = dut->pub_path_gen_o;
      announce_without_path(11, 100, GMID);
      expect("TLV-less selected GM remains published", dut->pub_gm_id_o, GMID);
      expect("TLV-less selected parent remains published",
             dut->pub_parent_id_o, PEER_CID);
      expect("TLV-less selected PathTrace keeps its count",
             dut->pub_path_count_o, 4);
      expect("TLV-less selected path keeps its head", dut->pub_path_head_o,
             GMID);
      expect("TLV-less selected path keeps tail 1", dut->pub_path_tail0_o,
             PATH_HOP);
      expect("TLV-less selected path keeps tail 2", dut->pub_path_tail1_o,
             PEER_CID);
      expect("TLV-less selected path spends no path generation",
             dut->pub_path_gen_o, gen_present);

      announce_without_path(13, 90, GMID_EMPTY, GMID_EMPTY);
      expect("better TLV-less Announce changes scalar GM",
             dut->pub_gm_id_o, GMID_EMPTY);
      expect("better TLV-less Announce keeps the previous count",
             dut->pub_path_count_o, 4);
      expect("better TLV-less Announce keeps the previous head",
             dut->pub_path_head_o, GMID);
      expect("TLV-less GM A-to-B is path-generation silent",
             dut->pub_path_gen_o, gen_present);

      announce_one_path(14, 90, GMID_EMPTY);
      const uint8_t gen_one = static_cast<uint8_t>((gen_present + 1u) & 0xFu);
      expect("explicit one-entry PathTrace publishes count two",
             dut->pub_path_count_o, 2);
      expect("explicit one-entry PathTrace head is the GM",
             dut->pub_path_head_o, GMID_EMPTY);
      expect("explicit one-entry PathTrace ends with thisClock",
             dut->pub_path_tail0_o, OUR_CID);
      expect("kept to explicit GM spends one path generation",
             dut->pub_path_gen_o, gen_one);

      announce_without_path(15, 90, GMID_EMPTY, GMID_EMPTY);
      expect("TLV-less refresh keeps the explicit path",
             dut->pub_path_count_o, 2);
      expect("TLV-less refresh spends no path generation",
             dut->pub_path_gen_o, gen_one);

      const uint8_t gen_entry0 = check_the_path_is_served_from_its_head(
          gen_one);

      announce(19, 80, GMID);
      expect("present path restored for servo controls",
             dut->pub_path_count_o, 4);
      expect("restored path returns original scalar GM", dut->pub_gm_id_o, GMID);
      expect("restored path spends one generation",
             dut->pub_path_gen_o, (gen_entry0 + 1u) & 0xFu);

      const uint8_t gen_restored = dut->pub_path_gen_o;
      announce_eight_path(20, 75, GMID);
      expect("maximum bounded PathTrace publishes count eight",
             dut->pub_path_count_o, 8);
      expect("maximum bounded PathTrace reaches final tail slot",
             dut->pub_path_tail6_o, PEER_CID);
      expect("three to eight entries spends one generation",
             dut->pub_path_gen_o, (gen_restored + 1u) & 0xFu);
    }
  }

  //! The sync half of phase 4: one pair puts the offset in range, then a
  //! short closed loop against a +100 ppm master locks the REAL counter.
  void check_sync_offset_and_closed_loop_lock() {
    {
      // offset = tap_stamp - (origin + pd): origin is written so the true
      // offset is ~+1000 ns; the tap stamps within a couple of beats
      sync_pair(0x100, 1000 + static_cast<uint64_t>(D_NOM), nullptr);
      expect("offset near +1000",
             near(static_cast<int32_t>(dut->pub_offset_o), 1000, 200), 1);
      expect("sync-ok rose", dut->pub_flags_o & FL_SYNCOK, FL_SYNCOK);
    }
    {
      // short closed loop: a master 1 ms ahead at +100 ppm in counter
      // time; one re-base then the addend carries the rate
      uint64_t mst_base = phc() + 1000000ull - cyc * 8ull - cyc / 1250ull;
      uint16_t sq = 0x200;
      for (int k = 0; k < 12; k++) {
        if ((k % 6) == 0) announce(static_cast<uint16_t>(20 + k), 100, GMID);
        run_svc(250000);
        uint64_t origin = mst_base + cyc * 8ull + cyc / 1250ull;
        Frame f = ptp(0x0, sq, 0, 0x0208, 10);
        f.ts(0);
        send_wide(f.b);
        run(30);
        // cancel pd so offset -> 0
        Frame g = follow_up(sq, origin + static_cast<uint64_t>(D_NOM));
        send_wide(g.b);
        run(4000);
        sq++;
      }
      expect("closed loop locked",
             near(static_cast<int32_t>(dut->pub_offset_o), 0, 300), 1);
    }
  }

  //! #1007: the offset's time is the PHC at the commit of its own pair. A
  //! commit without a used pair, and a pair that is not used, leave it.
  void check_the_offset_time_names_its_pair() {
    unsigned commits = pub_commits;
    const uint64_t before = phc();
    sync_pair(0x2A0, 400 + static_cast<uint64_t>(D_NOM), nullptr);
    expect("#1007 a used pair makes one commit", pub_commits - commits, 1);
    expect("#1007 the offset's time is the PHC at that commit", dut->pub_offset_time_o, commit_phc);
    expect("#1007 the time lies after the pair was sent", dut->pub_offset_time_o > before, 1);
    const uint64_t time = dut->pub_offset_time_o;
    const uint32_t offset = dut->pub_offset_o;

    commits = pub_commits;
    announce(0x2A1, 100, GMID);
    run_svc(2 * kSyncTicks);
    expect("#1007 the Announce and the delay exchange made commits", pub_commits > commits, 1);
    expect("#1007 commits without a pair leave the offset's time", dut->pub_offset_time_o, time);
    expect("#1007 commits without a pair leave the offset", dut->pub_offset_o, offset);

    Frame other = follow_up(0x2A2, phc());
    send_wide(other.b);
    run(4000);
    expect("#1007 a Follow_Up without its Sync leaves the time", dut->pub_offset_time_o, time);
  }

  //! One root reset, on a quiet production lane, with a new epoch after it.
  void warm_reset() {
    close_epoch();
    dut->rst_n = 0;
    for (int i = 0; i < kResetTicks; i++) tick();
    dut->rst_n = 1;
    epoch_txf_base = txf.size();
  }

  //! #1007: after a reset the offset and its time are 0, and only the first
  //! used pair ends that. The PHC is loaded beyond 2^32 ns, so that the upper
  //! half of the time has something to show.
  void check_the_offset_time_from_reset_to_reset() {
    warm_reset();
    dut->phc_tod_wr_i = kPhcBeyond32Bits;
    dut->phc_load_i = 1;
    tick();
    dut->phc_load_i = 0;
    pd_on = true;
    pd_seen = txf.size();
    expect("#1007 from a reset: asCapable is earned", wait_flags(FL_ASCAP, FL_ASCAP, 8000000ull), 1);
    const unsigned commits = pub_commits;
    announce(0x3B0, 100, GMID);
    run_svc(2 * kSyncTicks);
    expect("#1007 from a reset: commits came before the first pair", pub_commits > commits, 1);
    expect("#1007 from a reset: the offset is 0 before the first pair", dut->pub_offset_o, 0);
    expect("#1007 from a reset: its time is 0 before the first pair", dut->pub_offset_time_o, 0);

    sync_pair(0x3B1, 700 + static_cast<uint64_t>(D_NOM), nullptr);
    expect("#1007 beyond 2^32 ns: the time is the PHC at the commit", dut->pub_offset_time_o, commit_phc);
    expect("#1007 beyond 2^32 ns: the PHC was there", commit_phc > kPhcBeyond32Bits, 1);
    expect("#1007 beyond 2^32 ns: the pair gave an offset", dut->pub_offset_o != 0, 1);

    warm_reset();
    expect("#1007 a reset clears the offset", dut->pub_offset_o, 0);
    expect("#1007 a reset clears the offset's time", dut->pub_offset_time_o, 0);
  }

  static constexpr int64_t kPhcTickNs = 8;
  static constexpr int64_t kStampSlack = 2 * kPhcTickNs;

  //! One answer of ours to a peer's Pdelay_Req, as the wire and the bench's own clocks show it.
  struct OwnAnswer {
    uint64_t arrived_cyc = 0;   //!< the clock of the request's first beat
    uint64_t launched_cyc = 0;  //!< the clock the Pdelay_Resp launched at
    bool answered = false;
    bool followed = false;
    bool t2_right = false;      //!< the PHC at the request's first beat
    bool t3_right = false;      //!< the PHC at the response's launch
    bool whole() const { return answered && followed && t2_right && t3_right; }
  };

  //! Send one peer request and collect its answer.
  OwnAnswer ask(uint16_t seq) {
    constexpr uint64_t kAnswerClocks = 8000;
    const size_t mark = txf.size();
    Frame rq = ptp(0x2, seq, 0, 0x0000, 20, PEER_CID);
    rq.u64(0); rq.u64(0); rq.u32(0);
    OwnAnswer a;
    a.arrived_cyc = cyc;
    const uint64_t t2 = phc();
    send_wide(rq.b);
    run(kAnswerClocks);
    const int resp = find_frame(mark, 0x3, seq);
    const int follow = find_frame(mark, 0xA, seq);
    a.followed = follow >= 0;
    if (resp < 0) return a;
    a.answered = true;
    const size_t k = static_cast<size_t>(resp) - epoch_txf_base;
    if (k >= launch_ns.size()) return a;
    a.launched_cyc = launch_cyc[k];
    const std::vector<uint8_t> &r = txf[static_cast<size_t>(resp)];
    a.t2_right = r.size() >= 58 && near(static_cast<int64_t>(timestamp_field_ns(r, 48) - t2), 0, kStampSlack);
    if (!a.followed) return a;
    const std::vector<uint8_t> &f = txf[static_cast<size_t>(follow)];
    a.t3_right = f.size() >= 58 &&
                 near(static_cast<int64_t>(timestamp_field_ns(f, 48) - launch_ns[k]), 0, kStampSlack);
    return a;
  }

  //! What the rounds of one direction gave.
  struct StepRounds {
    int rounds = 0;
    int one_step = 0;     //!< the pair made one step, and the PHC jumped
    int received = 0;     //!< a response left, with the PHC at the request's first beat
    int across = 0;       //!< the PHC jumped between t2 and t3
    int with_arrival = 0; //!< ... at the edge that took the request's first beat
    int across_followed = 0;
    int before = 0;       //!< the PHC jumped before the request came
    int before_whole = 0;
    int next_whole = 0;
  };

  //! A Sync and a Follow_Up that make the servo step by `step_ns`, and a peer's request `gap` clocks behind them.
  //! Returns the clocks from the Follow_Up's end to the step; a step that did not come wraps to a huge count.
  uint64_t ask_behind_a_servo_step(uint16_t seq, int64_t step_ns, uint64_t gap, StepRounds &sum) {
    const uint64_t steps = phc_steps;
    Frame sync = ptp(0x0, seq, 0, 0x0208, 10);
    sync.ts(0);
    const uint64_t at = phc();
    send_wide(sync.b);
    run(30);
    send_wide(follow_up(seq, at + static_cast<uint64_t>(step_ns)).b);
    const uint64_t told = cyc;
    run(gap);
    const OwnAnswer a = ask(seq);
    sum.rounds++;
    sum.one_step += phc_steps - steps == 1 && phc_jump_cyc >= told;
    sum.received += a.answered && a.t2_right;
    if (phc_jump_cyc < a.arrived_cyc) {
      sum.before++;
      sum.before_whole += a.whole();
    } else if (phc_jump_cyc <= a.launched_cyc) {
      sum.across++;
      sum.with_arrival += phc_jump_cyc == a.arrived_cyc;
      sum.across_followed += a.followed;
    }
    const uint64_t delay = phc_jump_cyc - told;
    sum.next_whole += ask(static_cast<uint16_t>(seq + 0x100)).whole();
    run_svc(4000);
    return delay;
  }

  //! #1337: the engine's own servo steps the PHC while a peer's request waits for its answer. The Follow_Up that
  //! causes the step enters first and the request behind it, so the step falls before the request, or between its t2
  //! and its t3. The PHC itself and the bench's launch reference say which. Between them t2 and t3 are of two time
  //! scales: the response leaves and no Pdelay_Resp_Follow_Up may. The next request has a whole answer.
  void check_own_answer_across_the_servos_step() {
    constexpr int64_t kStepNs = 1000000;     // beyond both of the servo's thresholds
    constexpr uint64_t kLongAfter = 2000;    // the step is done by then
    constexpr uint64_t kEdge = 4;            // clock by clock on both sides of the arrival
    pd_on = true;
    pd_seen = txf.size();
    expect("#1337 servo step: asCapable is earned", wait_flags(FL_ASCAP, FL_ASCAP, 8000000ull), 1);
    announce(0x3C0, 100, GMID);
    uint16_t seq = 0x3D00;
    for (const bool forward : {true, false}) {
      const int64_t step_ns = forward ? kStepNs : -kStepNs;
      StepRounds r;
      const uint64_t delay = ask_behind_a_servo_step(seq++, step_ns, kLongAfter, r);
      const std::string way = forward ? "#1337 servo step forward: " : "#1337 servo step back: ";
      const auto say = [&way](const char *what) { return way + what; };
      //! the rounds below wait by this delay: without a step there is none, and the clocks' difference is no wait
      const bool stepped = delay <= kLongAfter;
      expect(say("the first pair steps the PHC in time").c_str(), stepped, 1);
      if (!stepped) continue;
      for (uint64_t part = 0; part < 4; part++)
        ask_behind_a_servo_step(seq++, step_ns, delay * part / 4, r);
      for (uint64_t gap = delay - std::min(delay, kEdge); gap <= delay + kEdge; gap++)
        ask_behind_a_servo_step(seq++, step_ns, gap, r);
      expect(say("each pair makes one step").c_str(), r.one_step, r.rounds);
      expect(say("each request is answered with its own arrival time").c_str(), r.received, r.rounds);
      expect(say("it fell between t2 and t3, and before t2").c_str(), r.across >= 4 && r.before >= 2, 1);
      expect(say("once at the edge that takes the request").c_str(), r.with_arrival, 1);
      expect(say("every round is one of the two").c_str(), r.across + r.before, r.rounds);
      expect(say("no Follow_Up when it fell between t2 and t3").c_str(), r.across_followed, 0);
      expect(say("a whole answer when it fell before t2").c_str(), r.before_whole, r.before);
      expect(say("the next answer is whole").c_str(), r.next_whole, r.rounds);
      printf("     %s%d rounds, %d between t2 and t3, %d before t2\n", way.c_str(), r.rounds, r.across, r.before);
    }
  }

  // A better Announce moves the registered bank on the same edge on which
  // talkers may launch. The pre-commit discontinuity must make tu visible
  // to both consumer-equivalent launch registers on that edge.
  void check_gm_switch_marks_time_uncertain() {
    run_svc(512);
    expect("healthy bank clears tu before GM switch", dut->ts_uncertain_o, 0);
    const uint16_t disc_before = dut->disc_launch_count_o;
    announce(0x2F0, 70, GMID2, PEER2_CID);
    expect("better Announce selects the new GM", dut->pub_gm_id_o, GMID2);
    expect("better Announce preserves full path count", dut->pub_path_count_o, 4);
    expect("better Announce preserves middle hop", dut->pub_path_tail0_o,
           PATH_HOP);
    expect("better Announce publishes new source tail", dut->pub_path_tail1_o,
           PEER2_CID);
    expect("registered bank emitted a pre-commit discontinuity",
           dut->disc_launch_count_o > disc_before, 1);
    expect("AAF same-edge launch samples tu=1", dut->aaf_launch_tu_o, 1);
    expect("CRF same-edge launch samples tu=1", dut->crf_launch_tu_o, 1);
  }

  // ---- 5: classify negatives ---------------------------------------------
  void check_foreign_ethertype_and_runt_are_invisible() {
    uint32_t pd_before = dut->pub_pdelay_ns_o;
    uint16_t drop_before = dut->dbg_tap_drop_o;
    Frame avtp = ptp(0x3, 0x7000, 0, 0x0200, 20, PEER_CID, 0x22F0);
    avtp.ts(123456); avtp.u64(OUR_CID); avtp.u16(1);
    send_wide(avtp.b);                 // AVTP ethertype: invisible
    run(2000);
    std::vector<uint8_t> runt = {1, 2, 3, 4, 5, 6};
    send_wide(runt);                   // runt: dropped atomically
    run(2000);
    expect("foreign ethertype invisible", dut->pub_pdelay_ns_o, pd_before);
    expect("negatives cost no drops", dut->dbg_tap_drop_o, drop_before);
  }

  // ---- 6: an oversize frame cannot skew the next sync's stamp -----------
  // the 3 KB gPTP frame overflows the 2 KB tap FIFO and is dropped
  // INSIDE it; with the commit-pulse ts transport the following sync
  // still pairs with its OWN arrival stamp (an accept-time push would
  // hand it the storm frame's)
  void check_oversize_frame_cannot_skew_the_next_stamp() {
    Frame storm = ptp(0x0, 0x7100, 0, 0x0208, 10);
    storm.ts(0);
    while (storm.b.size() < 3000) storm.u8(0xAA);
    send_wide(storm.b);
    run(2000);
    sync_pair(0x300, 2000 + static_cast<uint64_t>(D_NOM), nullptr);
    expect("oversize cannot skew the stamp",
           near(static_cast<int32_t>(dut->pub_offset_o), 2000, 200), 1);
  }

  // ---- 6b: issue #1035 -- a frame with a wrong FCS is dropped whole ------
  // Two such Announces name a better grandmaster, then a Sync and its
  // Follow_Up carry another offset: none may be used, none leaves an arrival
  // stamp, and the next good Sync pairs with its own
  void check_wrong_fcs_frames_are_dropped() {
    constexpr uint64_t kOtherGm = GMID + 1;
    const uint64_t gm_before = dut->pub_gm_id_o;
    const uint32_t offset_before = dut->pub_offset_o;
    const uint16_t drop_before = dut->dbg_tap_drop_o;
    g_pushed.clear();
    g_ts_capture = true;
    wrong_fcs = true;
    announce(0x310, 1, kOtherGm);
    announce(0x311, 1, kOtherGm);
    sync_pair(0x320, 9000 + static_cast<uint64_t>(D_NOM), nullptr);
    wrong_fcs = false;
    expect("wrong FCS: no arrival stamp is kept", g_pushed.size(), 0);
    expect("wrong FCS: the Announce names no grandmaster", dut->pub_gm_id_o, gm_before);
    expect("wrong FCS: the Sync moves no offset", dut->pub_offset_o, offset_before);
    expect("wrong FCS: not counted as lost for want of room", dut->dbg_tap_drop_o, drop_before);
    sync_pair(0x330, 2500 + static_cast<uint64_t>(D_NOM), nullptr);
    g_ts_capture = false;
    expect("wrong FCS: the next good pair is taken", g_pushed.size(), 2);
    expect("wrong FCS: ...with its own arrival stamp",
           near(static_cast<int32_t>(dut->pub_offset_o), 2500, 200), 1);
  }

  // ---- 7: overflow drops are counted; the plane survives ----------------
  void check_overflow_drops_are_counted() {
    uint16_t drop_before = dut->dbg_tap_drop_o;
    for (int k = 0; k < 12; k++) {
      Frame f = ptp(0xC, static_cast<uint16_t>(0x7200 + k), 0, 0, 20);
      while (f.b.size() < 512) f.u8(0x55);
      send_wide(f.b);                  // back-to-back, no gap
    }
    run(20000);
    expect("overflow drops counted",
           dut->dbg_tap_drop_o > drop_before, 1);
    sync_pair(0x400, 3000 + static_cast<uint64_t>(D_NOM), nullptr);
    expect("the plane survives the burst",
           near(static_cast<int32_t>(dut->pub_offset_o), 3000, 200), 1);
  }

  // ---- 8: issue #122 -- a back-to-back 0x88F7 burst must NOT lap the ring.
  // [R0]'s repro: 40 two-beat 0x88F7 frames arrive far faster (2 beats each)
  // than the 1 B/clk serializer drains (16 clk each), so committed-but-
  // unserialized frames exceed the 32-entry ts ring. The shed guard drops
  // whole frames at sof when the ring is full, so no live stamp is ever
  // lapped: the popped stamps are exactly the pushed stamps in FIFO order,
  // and pops + gPTP sheds account for all 40. On the unguarded RTL the ring
  // laps and the popped stamps diverge from the pushed ones (the mutation).
  void check_burst_never_laps_the_stamp_ring() {
    g_pushed.clear(); g_popped.clear();
    uint16_t drop0 = dut->dbg_tap_drop_o;
    g_ts_capture = true;
    for (int k = 0; k < 40; k++) {
      std::vector<uint8_t> f(16, 0);
      // DA 01:80:C2:00:00:0E, SA 00:80:E1:11:22:33
      const std::array<uint8_t, 6> da = {0x01,0x80,0xC2,0x00,0x00,0x0E};
      const std::array<uint8_t, 6> sa = {0x00,0x80,0xE1,0x11,0x22,0x33};
      for (int i = 0; i < 6; i++) { f[i] = da[i]; f[6 + i] = sa[i]; }
      f[12] = 0x88; f[13] = 0xF7;             // EtherType (accepted by the tap)
      f[14] = 0x10; f[15] = 0x02;             // sv/version/message_type, ptp ver
      send_wide(f);                            // 2 wide beats, back-to-back
    }
    run(40000);                                // drain the whole burst
    g_ts_capture = false;
    uint16_t sheds = static_cast<uint16_t>(dut->dbg_tap_drop_o - drop0);

    // the FIFO/subsequence law: every popped stamp is the pushed stamp at the
    // same position -- no entry was lapped over a still-live one.
    bool law = (g_popped.size() == g_pushed.size()) && !g_popped.empty();
    for (size_t i = 0; law && i < g_popped.size(); i++)
      if (g_popped[i] != g_pushed[i]) law = false;
    expect("ts-ring burst: popped stamps are the pushed stamps, in order", law, 1);
    // the pushed stamps must be strictly increasing (each frame's own arrival
    // phc): proves they are real per-frame stamps, not a stuck value.
    bool mono = g_pushed.size() > 1;
    for (size_t i = 1; mono && i < g_pushed.size(); i++)
      if (g_pushed[i] <= g_pushed[i - 1]) mono = false;
    expect("ts-ring burst: pushed stamps strictly increasing (real arrivals)",
           mono, 1);
    // accounting: every one of the 40 frames either serialized (a pop) or was
    // shed at the tap; the ring never silently swallowed one.
    expect("ts-ring burst: pops + gPTP sheds == 40",
           static_cast<int>(g_popped.size()) + static_cast<int>(sheds), 40);
    // the guard must actually engage on this burst (else the law is vacuous).
    expect("ts-ring burst: the guard shed at least one frame", sheds > 0, 1);
  }

  // ---- 8b: issue #1035 -- a frame with a wrong FCS that finds the FIFO or
  // the stamp ring full is no loss: the same good burst with such frames
  // behind it counts the same drops. Every second one ends on the EtherType's
  // beat; the others are as long as the good ones, so they overflow the FIFO.
  uint16_t drops_of_burst(int good, size_t good_octets, int bad) {
    const uint16_t before = dut->dbg_tap_drop_o;
    for (int k = 0; k < good + bad; k++) {
      Frame f = ptp(0xC, static_cast<uint16_t>(0x7400 + k), 0, 0, 0);
      f.b.resize(k < good ? good_octets : k % 2 ? 16 : std::max<size_t>(good_octets, 64));
      wrong_fcs = k >= good;
      send_wide(f.b);
    }
    wrong_fcs = false;
    run(40000);
    return static_cast<uint16_t>(dut->dbg_tap_drop_o - before);
  }
  void check_wrong_fcs_frames_are_no_loss_when_full() {
    const uint16_t ring = drops_of_burst(40, 16, 0);
    expect("wrong FCS, full stamp ring: the burst alone loses frames", ring > 0, 1);
    expect("wrong FCS, full stamp ring: the bad ones are no loss", drops_of_burst(40, 16, 6), ring);
    const uint16_t fifo = drops_of_burst(12, 512, 0);
    expect("wrong FCS, full FIFO: the burst alone loses frames", fifo > 0, 1);
    expect("wrong FCS, full FIFO: the bad ones are no loss", drops_of_burst(12, 512, 6), fifo);
  }

  // ---- 8c: issue #1035 -- a frame with a wrong FCS takes no place from the
  // good one right behind it. 35 Syncs of 64 octets without a gap leave the ring
  // one place short of full; then 8 beats of either silence or a Sync with a
  // wrong FCS, and at once a last good Sync. All 36 good ones keep their stamp.
  void check_wrong_fcs_frame_takes_no_place() {
    for (const bool bad_between : {false, true}) {
      const uint16_t drops = dut->dbg_tap_drop_o;
      g_pushed.clear();
      g_ts_capture = true;
      for (int k = 0; k < 37; k++) {
        Frame f = ptp(0x0, static_cast<uint16_t>(0x7500 + k), 0, 0x0208, 0);
        f.b.resize(64);
        if (k == 35 && !bad_between) {
          run(8);
          continue;
        }
        wrong_fcs = k == 35;
        send_wide(f.b);
      }
      wrong_fcs = false;
      run(40000);
      g_ts_capture = false;
      const std::string what = bad_between ? "wrong FCS before the last of 36: "
                                           : "a gap before the last of 36: ";
      expect((what + "good ones with a stamp").c_str(), g_pushed.size(), 36);
      expect((what + "none is lost").c_str(), static_cast<uint16_t>(dut->dbg_tap_drop_o - drops), 0);
    }
  }

  // ---- 9: issue #122 -- the guard must not LEAK. A gPTP frame accepted at
  // the tap but then dropped INSIDE the frame FIFO (oversize, or FIFO-full)
  // never commits, so it never pushes and never pops. An occupancy counted at
  // the tap and released only on pop leaks one slot per such frame and, after
  // 32, wedges the guard into shedding EVERYTHING -- a permanently deaf
  // plane, which is worse than the lap this ticket fixes. Drive 40 oversize
  // gPTP frames (> the 2 KB frame FIFO, so the FIFO drops each one) and then
  // require a normal frame to still reach the engine.
  void check_fifo_drops_do_not_leak_ring_slots() {
    for (int k = 0; k < 40; k++) {
      Frame f = ptp(0x0, static_cast<uint16_t>(0x7300 + k), 0, 0x0208, 10);
      f.ts(0);
      while (f.b.size() < 3000) f.u8(0xAA);   // oversize: dropped in the FIFO
      send_wide(f.b);
      run(400);
    }
    run(20000);
    g_pushed.clear();
    g_ts_capture = true;
    Frame g = ptp(0x2, 0x7400, 0, 0, 20);     // a normal, well-spaced frame
    send_wide(g.b);
    run(4000);
    g_ts_capture = false;
    expect("no leak: the plane still accepts after 40 FIFO-dropped frames",
           g_pushed.size() >= 1, 1);
  }

  // ---- 10: issue #122 -- the SHED path must not leak either, and the guard
  // must not drift burst over burst. A shed frame never enters the frame
  // FIFO, so counting it as an entry would leak one slot per shed and wedge
  // the guard shut after 32 -- the same permanent deafness as phase 9, by a
  // different route, and phase 8 alone cannot see it because a single burst
  // sheds only a handful. Repeat the burst and require the per-burst shed
  // count NOT to grow: a leak makes every repetition shed strictly more,
  // ending in all-shed.
  void check_shed_path_does_not_leak_across_bursts() {
    long sheds[4];
    for (int rep = 0; rep < 4; rep++) {
      uint16_t d0 = dut->dbg_tap_drop_o;
      g_pushed.clear(); g_popped.clear();
      g_ts_capture = true;
      for (int k = 0; k < 40; k++) {
        std::vector<uint8_t> f(16, 0);
        const std::array<uint8_t, 6> da = {0x01,0x80,0xC2,0x00,0x00,0x0E};
        const std::array<uint8_t, 6> sa = {0x00,0x80,0xE1,0x11,0x22,0x33};
        for (int i = 0; i < 6; i++) { f[i] = da[i]; f[6 + i] = sa[i]; }
        f[12] = 0x88; f[13] = 0xF7;
        f[14] = 0x10; f[15] = 0x02;
        send_wide(f);
      }
      run(40000);
      g_ts_capture = false;
      sheds[rep] =
          static_cast<long>(static_cast<uint16_t>(dut->dbg_tap_drop_o - d0));
      // the per-burst law still holds on every repetition. !empty() is NOT
      // decoration: without it a plane that sheds EVERYTHING satisfies every
      // check in this phase vacuously (0 == 0 pops, 0 + 40 == 40, and a flat
      // shed count) -- the phase added to catch a wedge would be blind to the
      // wedge. Phase 8 carries the same guard for the same reason.
      bool law = (g_popped.size() == g_pushed.size()) && !g_popped.empty();
      for (size_t i = 0; law && i < g_popped.size(); i++)
        if (g_popped[i] != g_pushed[i]) law = false;
      expect("repeat burst: no lap on this repetition", law, 1);
      expect("repeat burst: pops + sheds == 40",
             static_cast<int>(g_popped.size()) + static_cast<int>(sheds[rep]),
             40);
    }
    // EQUALITY, not <=: on correct RTL every repetition sheds exactly the
    // same count, so an exact compare is deterministic. A <= endpoint compare
    // passes or fails on pointer PHASE for the occupancy bugs this is meant to
    // lock out -- one measured pattern was [19,3,13,3], where 3 <= 19 sails
    // through the very regression it exists to catch.
    for (int rep = 1; rep < 4; rep++)
      expect("repeat burst: shed count identical across repetitions",
             sheds[rep] == sheds[0], 1);
  }

  // ---- 11: issue #122 -- the shed must stay ATOMIC for frames LONGER than
  // two beats. A shed frame is held out of the FIFO by routing FW_HEAD1 to
  // FW_SKIP; lose that route and beats 2..N of a shed frame enter as a
  // HEADLESS partial frame, commit as good, and push a ghost stamp with no
  // matching entry count -- the sum under-counts and the ring laps again,
  // which is precisely the defect this ticket fixes. Phases 8 and 10 cannot
  // see it: their frames are two beats, so a shed frame never leaves
  // FW_HEAD1. The size must also stay small enough that the 2 KB frame FIFO
  // does NOT saturate, or its own overflow drop masks the ghost push. 24 and
  // 56 bytes sit in that window (a real Pdelay_Req is 68).
  void check_long_frame_shed_stays_atomic() {
    for (int fb = 0; fb < 2; fb++) {
      const size_t flen = (fb == 0) ? 24 : 56;
      const int    nfr  = 60;
      uint16_t d0 = dut->dbg_tap_drop_o;
      g_pushed.clear(); g_popped.clear();
      g_ts_capture = true;
      for (int k = 0; k < nfr; k++) send_wide(tapframe(flen, true));
      run(120000);
      g_ts_capture = false;
      long sheds =
          static_cast<long>(static_cast<uint16_t>(dut->dbg_tap_drop_o - d0));
      bool law = (g_popped.size() == g_pushed.size()) && !g_popped.empty();
      for (size_t i = 0; law && i < g_popped.size(); i++)
        if (g_popped[i] != g_pushed[i]) law = false;
      expect("long-frame shed stays atomic: popped == pushed, in order", law, 1);
      expect("long-frame shed stays atomic: pops + sheds == 60",
             static_cast<int>(g_popped.size()) + static_cast<int>(sheds), nfr);
    }

  }

  // ---- 12: the shed diagnostic counts gPTP sheds ONLY. The guard sheds at
  // beat 0, BEFORE the EtherType verdict lands at beat 1, so on a busy link
  // most shed frames are not gPTP at all -- counting those would poison
  // dbg_tap_drop_o, which is what a silicon reader uses to size the loss.
  // Saturate the ring with short gPTP frames while interleaving AVTP ones:
  // the accounting law below holds only if the count is EtherType-gated.
  void check_shed_count_is_ethertype_gated() {
    const int npair = 60;
    uint16_t d0 = dut->dbg_tap_drop_o;
    g_pushed.clear(); g_popped.clear();
    g_ts_capture = true;
    for (int k = 0; k < npair; k++) {
      send_wide(tapframe(24, true));
      send_wide(tapframe(24, false));       // foreign ethertype, also shed-able
    }
    run(120000);
    g_ts_capture = false;
    long sheds =
        static_cast<long>(static_cast<uint16_t>(dut->dbg_tap_drop_o - d0));
    expect("mixed traffic: pops + gPTP sheds == the 60 gPTP frames sent",
           static_cast<int>(g_popped.size()) + static_cast<int>(sheds), npair);
  }

  // ---- 13: #214 -- the master role puts the other three types on the
  // lane. Until here the run emits Pdelay_Req, Pdelay_Resp and its
  // Follow_Up only, so the tag would be proved for three of the
  // six types the plane transmits and a mutation correct for everything
  // but Announce would pass. With no announce refreshed the receipt timeout
  // expires, the plane becomes grandmaster, and Announce, Sync and
  // Follow_Up join the lane. Last, because a plane that is its own
  // grandmaster no longer consumes the peer syncs the earlier phases use.
  //! Returns the frame index the master-role checks below start from.
  size_t ride_quietly_to_grandmaster() {
    size_t before = txf.size();        // the first Announce rides the
    uint64_t spent = 0;                // transition itself, so mark first
    size_t ann_stamp_mark = stamps.size();
    while (!(dut->pub_flags_o & FL_AMGM) && spent < 18000000ull) {
      run_svc(1000);
      spent += 1000;
    }
    expect("quiet ride to grandmaster",
           (dut->pub_flags_o & FL_AMGM) ? 1 : 0, 1);

    // Let the transition's Announce return and dispatch before arming the
    // selective Sync hold. Otherwise an Announce emitted immediately after
    // the first Sync can legitimately sit between the response-first pair
    // and the replay, obscuring the exact 3,A,0 delivery proof.
    bool ann_stamp_seen = false;
    for (uint64_t n = 0; n < 2000000ull && !ann_stamp_seen; n += 1000) {
      for (size_t k = ann_stamp_mark; k < stamps.size(); k++)
        if (stamps[k].type == 0xB) ann_stamp_seen = true;
      if (!ann_stamp_seen) run_svc(1000);
    }
    expect("master Announce stamp precedes the Sync collision",
           ann_stamp_seen ? 1 : 0, 1);
    run_svc(2000);                     // finish its timestamp handler
    return before;
  }

  //! Phase 13's collision arm: hold the next master Sync's launch record,
  //! then prove a same-sequence peer response cannot take its place.
  void check_master_sync_collision(size_t before) {
    dut->rechold_type_i = 0x0;         // hold the next Sync's record
    dut->rechold_en_i = 1;
    expect("the selected master Sync record is held",
           wait_rec_held(2000000) ? 1 : 0, 1);
    expect("held Sync record keeps messageType", dut->dbg_rec_held_type_o, 0x0);
    dut->rechold_en_i = 0;

    uint16_t clash = dut->dbg_rec_held_seq_o;
    uint16_t sync_ev_drop = dut->dbg_ev_drop_o;

    // Locate the Sync frame the observer recorded. The full-run
    // one-result-per-frame law below independently proves this positional map.
    size_t sync_idx = 0;
    bool held_sync_seen = false;
    for (size_t k = before; k < txf.size() && k < records.size(); k++) {
      if (txf[k].size() > 45 && (txf[k][14] & 0xF) == 0x0 &&
          static_cast<uint16_t>((txf[k][44] << 8) | txf[k][45]) == clash &&
          records[k].type == 0x0 && records[k].seq == clash) {
        sync_idx = k;
        held_sync_seen = true;
        break;
      }
    }
    expect("held Sync has a real launch record", held_sync_seen ? 1 : 0, 1);
    if (held_sync_seen)
      expect("the held Sync record is not an abort", records[sync_idx].abort, 0);

    if (held_sync_seen)
      check_sync_collision_delivers_in_frame_order(clash, sync_ev_drop);
  }

  //! The deliveries the held Sync collision must produce, in FRAME order:
  //! the Sync itself first, because it left first, then the response that
  //! was admitted behind it. Nothing at all while the Sync's record is held.
  void check_sync_collision_delivers_in_frame_order(uint16_t clash,
                                                    uint16_t sync_ev_drop) {
    size_t collision_mark = txf.size();
    size_t sync_eng_mark = stamps.size();
    tx_seen = collision_mark;

    // A peer request using the Sync sequence creates a type-3 claim with the
    // same 16-bit sequence. Only the frames' POSITIONS separate them now.
    Frame same = ptp(0x2, clash, 0, 0x0000, 20, PEER_CID);
    same.u64(0); same.u64(0); same.u32(0);
    send_wide(same.b);
    std::vector<uint8_t> rsp = wait_tx(0x3, 200000);
    expect("equal Sync/Resp sequences: the peer request is answered",
           rsp.empty() ? 0 : 1, 1);
    run(4000);
    int premature_sync_fu = 0;
    int premature_resp_fu = 0;
    for (size_t k = collision_mark; k < txf.size(); k++) {
      if (txf[k].size() <= 14) continue;
      if ((txf[k][14] & 0xF) == 0x8) premature_sync_fu++;
      if ((txf[k][14] & 0xF) == 0xA) premature_resp_fu++;
    }
    expect("no Sync Follow_Up while the Sync's own record is held",
           premature_sync_fu, 0);
    expect("no Resp_Follow_Up while an older record is held",
           premature_resp_fu, 0);
    expect("no result reaches the engine while the record is held",
           stamps.size(), sync_eng_mark);
    expect("the Sync record is still held", dut->dbg_rec_held_o, 1);

    release_rec();
    run(4000);
    expect("the collision delivers the Sync and then the response",
           stamps.size() >= sync_eng_mark + 2 ? 1 : 0, 1);
    if (stamps.size() >= sync_eng_mark + 2) {
      expect("Sync collision delivery 1 is the Sync that left first",
             stamps[sync_eng_mark].type, 0x0);
      expect("Sync collision delivery 2 is the Pdelay_Resp behind it",
             stamps[sync_eng_mark + 1].type, 0x3);
      for (size_t k = sync_eng_mark; k < sync_eng_mark + 2; k++)
        expect("both Sync-collision deliveries share the sequenceId",
               stamps[k].seq, clash);
      expect("the two Sync-collision deliveries carry DIFFERENT times",
             stamps[sync_eng_mark].ns != stamps[sync_eng_mark + 1].ns ? 1 : 0,
             1);
    }
    std::vector<uint8_t> fu = wait_tx(0x8, 400000);
    expect("the released Sync result builds its own Follow_Up",
           fu.empty() ? 0 : 1, 1);
    if (!fu.empty() && stamps.size() >= sync_eng_mark + 1) {
      expect("released Sync Follow_Up keeps the common sequence",
             static_cast<uint16_t>((fu[44] << 8) | fu[45]), clash);
      expect("released Sync Follow_Up carries the SYNC's own time",
             timestamp_field_ns(fu, 48), stamps[sync_eng_mark].ns);
    }
    expect("the held Sync record is consumed exactly once",
           dut->dbg_rec_held_o, 0);
    expect("Sync collision changed no engine-event drop count",
           dut->dbg_ev_drop_o, sync_ev_drop);
  }

  //! With the plane its own grandmaster, Announce, Sync and Follow_Up all
  //! reach the lane, so the stamp tag is proved for every type it emits.
  //! ACCEPTANCE B5: every message type this device originates gets exactly
  //! one result.
  void check_master_emits_all_three_types(size_t before) {
    run_svc(1400000);                  // an announce interval and then some
    int saw_ann = 0;
    int saw_sync = 0;
    int saw_fu = 0;
    int cq_wrong = 0;
    for (size_t k = before; k < txf.size(); k++) {
      if (txf[k].size() <= 14) continue;
      int t = txf[k][14] & 0xF;
      if (t == 0xB) {
        saw_ann = 1;
        //! #843: grandmasterClockQuality, message offset 48 (IEEE
        //! 802.1AS-2011 10.5.3.2.3, Table 10-7), is this plane's own.
        if (txf[k].size() < 66 || ((static_cast<uint32_t>(txf[k][62]) << 24)
                                   | (static_cast<uint32_t>(txf[k][63]) << 16)
                                   | (static_cast<uint32_t>(txf[k][64]) << 8)
                                   | txf[k][65]) != OUR_CQ)
          cq_wrong++;
      }
      if (t == 0x0) saw_sync = 1;
      if (t == 0x8) saw_fu = 1;
    }
    expect("as master: an Announce reached the lane", saw_ann, 1);
    expect("as master: every Announce carries this image's clockQuality",
           cq_wrong, 0);
    expect("as master: a Sync reached the lane", saw_sync, 1);
    expect("as master: its Follow_Up reached the lane", saw_fu, 1);
  }

  // ---- 14: #40 -- same-type response ownership under real backpressure --
  // Stop the production wide TX lane before two complete peer requests enter
  // through the real tap/FIFO/parser path. Request 2 can therefore reach the
  // donor while response 1 still has no boundary timestamp. Two valid
  // Signaling chasers then reuse both ping-pong message banks. The one-slot
  // test gate holds response 1's REAL stamper tuple: request 2 must stay
  // behind the open response owner, retain its event snapshot through that
  // bank churn, and keep its own requester identity and boundary time.
  //! ACCEPTANCE B5 and B6: a claimed type clears exactly its own claim, and a held
  //! result is still its own transaction's after the banks have churned.
  void check_same_type_response_ownership() {
    pd_on = false;
    service_pdelay();
    for (int k = 0; k < 2000 && (dut->tx_tvalid_o || in_tx); k++) tick();
    //! Begin from a quiet, reset production lane so the first stalled frame
    //! can only be response 1; post-reset periodic traffic is still more than
    //! two million clocks away.
    close_epoch();
    dut->rst_n = 0;
    for (int i = 0; i < kResetTicks; i++) tick();
    dut->rst_n = 1;
    dut->tx_tready_i = 1;
    pd_seen = txf.size();
    tx_seen = txf.size();
    epoch_txf_base = txf.size();
    run(512);

    Frame q1 = ptp(0x2, Q1, 0, 0x0000, 20, C1);
    q1.u64(0); q1.u64(0); q1.u32(0);
    Frame q2 = ptp(0x2, Q2, 0, 0x0000, 20, C2);
    q2.b[42] = static_cast<uint8_t>(P2 >> 8);
    q2.b[43] = static_cast<uint8_t>(P2);
    q2.u64(0); q2.u64(0); q2.u32(0);

    const size_t mark = txf.size();
    const uint16_t evdrop0 = dut->dbg_ev_drop_o;
    const uint16_t disc0 = dut->dbg_txts_disc_o;

    dut->rechold_type_i = 0x3;
    dut->rechold_en_i = 1;
    dut->tx_tready_i = 0;
    const uint64_t q1_rx = phc();
    send_wide(q1.b);
    const uint64_t q2_rx = phc();
    send_wide(q2.b);
    Frame chase1 = ptp(0xC, 0xD00D, 0, 0x0000, 0);
    Frame chase2 = ptp(0xC, 0xBEEF, 0, 0x0000, 0);
    send_wide(chase1.b);
    send_wide(chase2.b);
    check_backpressure_holds_the_lane();
    const int resp1 = check_response_one_owns_its_stamp(mark, q1_rx);
    check_second_response_waits_for_the_owner(mark, resp1, q2_rx, evdrop0,
                                              disc0);
  }

  //! Phase 14's lane half: a stalled production frame must hold its start
  //! beat and its mid-frame beat without losing or inventing a byte.
  //! ACCEPTANCE B8: with the lane back-pressured, no mandatory frame is lost or invented.
  void check_backpressure_holds_the_lane() {
    for (int k = 0; k < 200000 && !dut->tx_tvalid_o; k++) tick();
    expect("backpressure: a production frame is presented",
           dut->tx_tvalid_o, 1);
    uint64_t start_data = dut->tx_tdata_o;
    uint8_t start_keep = dut->tx_tkeep_o;
    uint8_t start_last = dut->tx_tlast_o;
    size_t start_frames = txf.size();
    run(32);
    expect("backpressure: start valid holds", dut->tx_tvalid_o, 1);
    expect("backpressure: start data holds", dut->tx_tdata_o, start_data);
    expect("backpressure: start keep holds", dut->tx_tkeep_o, start_keep);
    expect("backpressure: start last holds", dut->tx_tlast_o, start_last);
    expect("backpressure: start accepts no frame", txf.size(), start_frames);

    dut->tx_tready_i = 1;
    for (int k = 0; k < 200000 && !(in_tx && cur.size() >= 16); k++) tick();
    expect("backpressure: a production body advances",
           (in_tx && cur.size() >= 16) ? 1 : 0, 1);
    dut->tx_tready_i = 0;
    uint64_t mid_data = dut->tx_tdata_o;
    uint8_t mid_keep = dut->tx_tkeep_o;
    uint8_t mid_last = dut->tx_tlast_o;
    size_t mid_size = cur.size();
    run(32);
    expect("backpressure: mid valid holds", dut->tx_tvalid_o, 1);
    expect("backpressure: mid data holds", dut->tx_tdata_o, mid_data);
    expect("backpressure: mid keep holds", dut->tx_tkeep_o, mid_keep);
    expect("backpressure: mid last holds", dut->tx_tlast_o, mid_last);
    expect("backpressure: mid accepts no byte", cur.size(), mid_size);
    dut->tx_tready_i = 1;
  }

  //! Response 1 owns its ledger entry: it carries its own requester and its
  //! own launch record, and response 2 must wait behind it because the
  //! ledger is ordered and response 1's result is still owed.
  //! Returns response 1's frame index, or -1 when it never appeared.
  int check_response_one_owns_its_stamp(size_t mark, uint64_t q1_rx) {
    int resp1 = -1;
    for (int k = 0; k < 400000 &&
                         (resp1 < 0 || !dut->dbg_rec_held_o); k++) {
      tick();
      resp1 = find_frame(mark, 0x3, Q1);
    }
    expect("same-type owner: response 1 sent", resp1 >= 0 ? 1 : 0, 1);
    expect("same-type owner: response 1 record is held",
           dut->dbg_rec_held_o, 1);
    if (resp1 >= 0)
      expect("backpressure: the stalled frame is response 1",
             static_cast<size_t>(resp1), mark);
    dut->rechold_en_i = 0;
    if (resp1 >= 0) {
      expect("same-type owner: response 1 requestReceiptTimestamp",
             timestamp_field_ns(txf[resp1], 48), q1_rx);
      expect("same-type owner: response 1 requester",
             fld64(txf[resp1], 58), C1);
      expect("same-type owner: response 1 port", fld16(txf[resp1], 66), P1);
      expect("same-type owner: held sequence",
             dut->dbg_rec_held_seq_o, Q1);
      expect("same-type owner: held type",
             dut->dbg_rec_held_type_o, 0x3);
    }
    run(2000);
    expect("same-type owner: response 2 waits for response 1's result",
           find_frame(mark, 0x3, Q2) < 0 ? 1 : 0, 1);
    return resp1;
  }

  //! Releasing response 1's record must produce its result, then Follow_Up
  //! 1, then response 2 and its Follow_Up, each with its own requester, port
  //! and time.
  void check_second_response_waits_for_the_owner(size_t mark, int resp1,
                                                 uint64_t q2_rx,
                                                 uint16_t evdrop0,
                                                 uint16_t disc0) {
    size_t eng_mark = stamps.size();
    release_rec();
    run(2000);
    expect("same-type owner: response 1's record releases once",
           dut->dbg_rec_held_o, 0);
    expect("same-type owner: response 1's result is delivered first",
           stamps.size() > eng_mark ? 1 : 0, 1);
    if (stamps.size() > eng_mark) {
      expect("same-type owner: the first delivery is response 1",
             stamps[eng_mark].type, 0x3);
      expect("same-type owner: the first delivery keeps Q1",
             stamps[eng_mark].seq, Q1);
    }

    int fu1 = -1;
    int resp2 = -1;
    int fu2 = -1;
    for (int k = 0; k < 600000 && (fu1 < 0 || resp2 < 0 || fu2 < 0); k++) {
      tick();
      fu1 = find_frame(mark, 0xA, Q1);
      resp2 = find_frame(mark, 0x3, Q2);
      fu2 = find_frame(mark, 0xA, Q2);
    }
    expect("same-type owner: Follow_Up 1 sent", fu1 >= 0 ? 1 : 0, 1);
    expect("same-type owner: response 2 sent", resp2 >= 0 ? 1 : 0, 1);
    expect("same-type owner: Follow_Up 2 sent", fu2 >= 0 ? 1 : 0, 1);
    if (fu1 >= 0 && resp2 >= 0)
      expect("same-type owner: Follow_Up 1 precedes response 2",
             fu1 < resp2 ? 1 : 0, 1);
    if (fu1 >= 0 && resp1 >= 0) {
      expect("same-type owner: Follow_Up 1 requester",
             fld64(txf[fu1], 58), C1);
      expect("same-type owner: Follow_Up 1 port", fld16(txf[fu1], 66), P1);
      if (wait_result(static_cast<size_t>(resp1)))
        expect("same-type owner: Follow_Up 1 carries response 1's time",
               timestamp_field_ns(txf[fu1], 48), stamps[resp1].ns);
    }
    if (resp2 >= 0) {
      expect("same-type owner: response 2 requestReceiptTimestamp",
             timestamp_field_ns(txf[resp2], 48), q2_rx);
      expect("same-type owner: response 2 requester",
             fld64(txf[resp2], 58), C2);
      expect("same-type owner: response 2 port", fld16(txf[resp2], 66), P2);
    }
    if (fu2 >= 0 && resp2 >= 0) {
      expect("same-type owner: Follow_Up 2 requester",
             fld64(txf[fu2], 58), C2);
      expect("same-type owner: Follow_Up 2 port", fld16(txf[fu2], 66), P2);
      if (wait_result(static_cast<size_t>(resp2)))
        expect("same-type owner: Follow_Up 2 carries response 2's time",
               timestamp_field_ns(txf[fu2], 48), stamps[resp2].ns);
    }
    expect("same-type owner: no record was discarded",
           dut->dbg_txts_disc_o, disc0);
    expect("same-type owner: event queue loses no request",
           dut->dbg_ev_drop_o, evdrop0);
    dut->tx_tready_i = 1;
  }

  // ---- 15: #41 -- warm reset cannot preserve a stale timer owner --------
  // Hold a real Pdelay_Req stamp across reset. Scratch state intentionally
  // survives warm reset for Milan cease history, but a pre-reset egress owner
  // must be hidden until a fresh transmitter writes one; otherwise every
  // later timer request remains suppressed forever.
  //! ACCEPTANCE B7: a warm reset retires the outstanding work exactly once.
  void check_warm_reset_clears_the_request_owner() {
    pd_on = false;
    pd_seen = txf.size();
    dut->rechold_type_i = 0x2;
    dut->rechold_en_i = 1;
    tx_seen = txf.size();
    size_t lost_req_idx = 0;
    std::vector<uint8_t> lost_req = wait_tx(0x2, 4000000, &lost_req_idx);
    expect("warm reset request: request sent", lost_req.empty() ? 0 : 1, 1);
    expect("warm reset request: its record is held",
           wait_rec_held(200000) ? 1 : 0, 1);
    if (!lost_req.empty()) {
      expect("warm reset request: held type", dut->dbg_rec_held_type_o, 0x2);
      expect("warm reset request: held sequence",
             dut->dbg_rec_held_seq_o, fld16(lost_req, 44));
    }
    dut->rechold_en_i = 0;
    close_epoch();
    dut->rst_n = 0;
    for (int i = 0; i < kResetTicks; i++) tick();
    dut->rst_n = 1;
    dut->tx_tready_i = 1;
    dut->rechold_release_i = 0;
    // The root reset erases the ledger epoch and the queued record with it:
    // nothing is owed for a frame whose owner no longer exists, and the
    // plane says so rather than returning a result for an erased entry.
    expect("warm reset request: the volatile record queue clears",
           dut->dbg_rec_held_o, 0);
    epoch_txf_base = txf.size();

    pd_seen = txf.size();
    tx_seen = txf.size();
    size_t fresh_req_idx = 0;
    std::vector<uint8_t> fresh_req =
        wait_tx(0x2, 4000000, &fresh_req_idx);
    expect("warm reset request: cadence restarts",
           fresh_req.empty() ? 0 : 1, 1);

    // Re-answer that fresh request, then let the reset-armed receipt timer
    // take the plane back through asCapable and autonomous mastership.
    pd_seen = fresh_req.empty() ? txf.size() : fresh_req_idx;
    pd_on = true;
    service_pdelay();
    expect("warm reset request: asCapable re-earned",
           wait_flags(FL_ASCAP, FL_ASCAP, 8000000ull), 1);
    expect("warm reset request: mastership recovers",
           wait_flags(FL_AMGM, FL_AMGM, 12000000ull), 1);
  }

  // ---- 16: #41 -- warm reset cannot preserve a stale Sync owner ---------
  // Lose a real master Sync return across reset independently of the request
  // case. Boot must re-arm both cadence and announce-receipt timers: the
  // plane re-earns capability, becomes master again, and emits a fresh Sync
  // plus Follow_Up without any harness-supplied timestamp.
  //! ACCEPTANCE B7: for every originating type, not just the one.
  void check_warm_reset_clears_the_sync_owner() {
    dut->rechold_type_i = 0x0;
    dut->rechold_en_i = 1;
    tx_seen = txf.size();
    size_t lost_sync_idx = 0;
    std::vector<uint8_t> lost_sync = wait_tx(0x0, 1000000, &lost_sync_idx);
    expect("warm reset Sync: Sync sent", lost_sync.empty() ? 0 : 1, 1);
    expect("warm reset Sync: its record is held",
           wait_rec_held(200000) ? 1 : 0, 1);
    if (!lost_sync.empty()) {
      expect("warm reset Sync: held type", dut->dbg_rec_held_type_o, 0x0);
      expect("warm reset Sync: held sequence",
             dut->dbg_rec_held_seq_o, fld16(lost_sync, 44));
    }
    dut->rechold_en_i = 0;
    close_epoch();
    dut->rst_n = 0;
    for (int i = 0; i < kResetTicks; i++) tick();
    dut->rst_n = 1;
    dut->tx_tready_i = 1;
    dut->rechold_release_i = 0;
    expect("warm reset Sync: the volatile record queue clears",
           dut->dbg_rec_held_o, 0);
    epoch_txf_base = txf.size();

    pd_on = true;
    pd_seen = txf.size();
    expect("warm reset Sync: asCapable re-earned",
           wait_flags(FL_ASCAP, FL_ASCAP, 8000000ull), 1);
    expect("warm reset Sync: mastership recovers",
           wait_flags(FL_AMGM, FL_AMGM, 12000000ull), 1);
    tx_seen = txf.size();
    size_t fresh_sync_idx = 0;
    std::vector<uint8_t> fresh_sync =
        wait_tx(0x0, 1000000, &fresh_sync_idx);
    std::vector<uint8_t> fresh_fu = wait_tx(0x8, 200000);
    expect("warm reset Sync: cadence restarts",
           fresh_sync.empty() ? 0 : 1, 1);
    expect("warm reset Sync: Follow_Up restarts",
           fresh_fu.empty() ? 0 : 1, 1);
    if (!fresh_sync.empty() && !fresh_fu.empty()) {
      expect("warm reset Sync: Follow_Up sequence matches",
             fld16(fresh_fu, 44), fld16(fresh_sync, 44));
      // the fresh Sync is the (fresh_sync_idx - post_reset_base)-th frame of
      // the new epoch; the Follow_Up carries that frame's own reconstructed
      // launch, which the plane produced with no harness timestamp anywhere
      expect("warm reset Sync: Follow_Up carries a fresh reconstruction",
             timestamp_field_ns(fresh_fu, 48) != 0 ? 1 : 0, 1);
    }
  }

  //! Drop the harness's per-epoch views without folding them into the
  //! whole-run laws. The recovery phases deliberately TEAR a frame at the
  //! fence: that frame never reaches the wire, so it has a result and no
  //! record, and the positional views stop lining up by design. Their own
  //! assertions are the point, and the laws say plainly which frames they
  //! covered.
  void drop_epoch() {
    epoch_txf_base = txf.size();
    stamps.clear();
    records.clear();
    launch_ns.clear();
    launch_cyc.clear();
    rec_delayed.clear();
    cur.clear();
    in_tx = false;
    tx_first = true;
  }

  //! Bit layout of `dbg_txts_state_o`, as KL_gptp_txret publishes it.
  bool sealed() const { return (dut->dbg_txts_state_o >> 15) & 1; }
  bool demand() const { return (dut->dbg_txts_state_o >> 13) & 1; }

  //! Run until `n` cycles have passed, answering the peer as usual.
  void idle(uint64_t n) { run_svc(n); }

  //! Wait for a barrier count to move past `before`, or give up.
  bool wait_barrier(uint16_t before, uint64_t max_cycles) {
    for (uint64_t k = 0; k < max_cycles; k++) {
      if (dut->dbg_txts_barr_o != before) return true;
      tick();
      if ((k & 255) == 0) service_pdelay();
    }
    return false;
  }

  bool wait_unsealed(uint64_t max_cycles) {
    for (uint64_t k = 0; k < max_cycles; k++) {
      if (!sealed()) return true;
      tick();
      if ((k & 255) == 0) service_pdelay();
    }
    return false;
  }

  // ---- 17: the recovery demand (issue #360) ------------------------------
  // A fence is owed a recovery episode that REALLY destroys the frames it
  // fenced off. The two reset levels cannot say whether one happened:
  // `reinit` also carries the firmware's own hand, and disabling the guard
  // drops both outputs at once without the sequence ever completing. These
  // arms drive the REAL guard FSM inside the wrapper and require that the
  // demand survives everything short of an accepted, completed episode.
  //! ONE BAD FIELD, AT THE RECORD INTERFACE.
  //!
  //! The ledger's identity is POSITION, and the generation and the frame's
  //! own tag are the two independent cross-checks on it. The observer reset
  //! the recovery phases use moves BOTH the position and the generation at
  //! once, so it cannot tell a plane that checks the generation from one
  //! that does not - and a bench that cannot tell them apart is not
  //! evidence about either. These phases corrupt exactly ONE field of one
  //! record on its way to the ledger, leave the position correct, and
  //! require the refusal each time: a barrier, a seal, and a recovery that
  //! ends in an unsealed plane.
  void check_one_corrupt_field_is_refused(unsigned mode, const char *what) {
    char label[96];
    const auto say = [&](const char *tail) {
      std::snprintf(label, sizeof label, "%s: %s", what, tail);
      return label;
    };
    drop_epoch();
    expect(say("the plane starts this phase unsealed"),
           wait_unsealed(4000000) ? 1 : 0, 1);
    const uint16_t barr0 = dut->dbg_txts_barr_o;
    const uint16_t done0 = dut->dbg_epi_done_cnt_o;
    dut->recfault_mode_i = static_cast<uint8_t>(mode);
    dut->recfault_en_i = 1;
    //! polled FINELY: the refusal, the seal and the recovery that follows
    //! it all complete within a few thousand cycles, so a coarse poll would
    //! read the plane after it had already recovered and call the seal
    //! absent
    bool fired = false;
    for (int k = 0; k < 2000000 && !fired; k++) {
      idle(4);
      fired = dut->dbg_recfault_fired_o != 0;
    }
    expect(say("the corrupted record reached the ledger"), fired ? 1 : 0, 1);
    expect(say("the ledger refused it and raised a barrier"),
           wait_barrier(barr0, 4000000) ? 1 : 0, 1);
    expect(say("the barrier sealed the plane"), sealed() ? 1 : 0, 1);
    //! WHAT THE BARRIER OWES. The entries it cancels are marked, never
    //! removed: each one still closes, in order, as a counted loss. A
    //! barrier that simply forgot them would leave this counter still and
    //! the occupancy at zero, which is why both are graded.
    const unsigned owed = dut->dbg_txts_state_o & 0xF;
    const uint16_t lost0 = dut->dbg_txts_lost_o;
    dut->recfault_en_i = 0;
    dut->recfault_mode_i = 0;
    expect(say("a completed episode follows"),
           wait_epi_done(done0, 8000000) ? 1 : 0, 1);
    expect(say("and the plane unseals again"),
           wait_unsealed(8000000) ? 1 : 0, 1);
    expect(say("every cancelled entry closed as a counted loss"),
           static_cast<unsigned>(uint16_t(dut->dbg_txts_lost_o - lost0)) >= owed
               ? 1 : 0, 1);
    expect(say("and none is left owed"), dut->dbg_txts_state_o & 0xF, 0);
    drop_epoch();
  }

  //! ACCEPTANCE B6: a record that contradicts an established position is refused.
  void check_a_record_that_is_not_this_frames_is_refused() {
    check_one_corrupt_field_is_refused(1, "generation zero");
    check_one_corrupt_field_is_refused(2, "foreign tag");
    check_one_corrupt_field_is_refused(3, "lost record");
    check_the_seal_waits_for_the_echo();
  }

  //! AN EXPIRED HEAD IS A DIAGNOSTIC, NOT A RETIREMENT.
  //!
  //! The ledger's head can wait a long time - a record crosses a clock
  //! domain behind a frame that is still on the wire - and the age counter
  //! exists to SAY when that wait became implausible, not to end it.
  //! Retiring the head on age would hand the next record to the wrong
  //! entry, which is the one failure the whole positional scheme exists to
  //! prevent. So here one record is held past the age limit and then
  //! released, and the frame it belongs to still gets its own time.
  //! ACCEPTANCE B6 and B9: an implausible wait is a counted diagnostic, never a
  //! retirement - the honest-stall law, with the claim left live.
  void check_an_aged_head_is_not_retired() {
    drop_epoch();
    expect("aged head: the plane starts this phase unsealed",
           wait_unsealed(4000000) ? 1 : 0, 1);
    const uint16_t stall0 = dut->dbg_txts_stall_o;
    const uint16_t barr0 = dut->dbg_txts_barr_o;
    dut->rechold_type_i = 0x2;      //! the plane's own Pdelay_Req cadence
    dut->rechold_en_i = 1;
    bool held = false;
    for (int k = 0; k < 400000 && !held; k++) {
      idle(16);
      held = dut->dbg_rec_held_o != 0;
    }
    expect("aged head: a record is held back", held ? 1 : 0, 1);
    const uint16_t held_seq = dut->dbg_rec_held_seq_o;
    const uint8_t held_type = dut->dbg_rec_held_type_o;
    //! past the million-cycle age limit, with room to spare
    idle(1200000);
    expect("aged head: the age expired and was counted",
           dut->dbg_txts_stall_o != stall0 ? 1 : 0, 1);
    expect("aged head: the entry is still owed",
           (dut->dbg_txts_state_o & 0xF) != 0 ? 1 : 0, 1);
    expect("aged head: an expiry is not a barrier",
           dut->dbg_txts_barr_o, barr0);
    const size_t res0 = stamps.size();
    //! disarm before the release, as every other hold does: a release with
    //! the enable still high re-arms the gate, which would then hold the
    //! next Pdelay_Req record for good and starve the phases after this one
    dut->rechold_en_i = 0;
    dut->rechold_release_i = 1;
    idle(64);
    dut->rechold_release_i = 0;
    idle(200000);
    //! a MEASUREMENT, not a loss: a plane that retired the head on age
    //! would close this very entry with an explicit loss carrying the same
    //! identity, and that is the answer this phase exists to refuse
    bool delivered = false;
    for (size_t i = res0; i < stamps.size(); i++)
      if (stamps[i].seq == held_seq && stamps[i].type == held_type
          && stamps[i].ok)
        delivered = true;
    expect("aged head: the late record still delivers its own frame",
           delivered ? 1 : 0, 1);
    drop_epoch();
  }

  //! THE ECHO IS THE ACKNOWLEDGEMENT, and nothing else is.
  //!
  //! A completed recovery episode discharges the DEMAND - it proves the
  //! frames this plane handed over were destroyed. It says nothing about
  //! where the observer now is, and the plane cannot credit a position it
  //! has not re-established. So the seal has to outlast an episode that
  //! completed while the observer was still in reset, and lift only when
  //! the observer answers for the generation it was sealed with.
  //! ACCEPTANCE B12: positions are re-established before any retained frame resolves.
  void check_the_seal_waits_for_the_echo() {
    drop_epoch();
    expect("echo: the plane starts this phase unsealed",
           wait_unsealed(4000000) ? 1 : 0, 1);
    const uint16_t done0 = dut->dbg_epi_done_cnt_o;
    //! raise the barrier at the RECORD interface, so the observer itself is
    //! untouched until this phase chooses to hold it
    dut->recfault_mode_i = 1;
    dut->recfault_en_i = 1;
    bool fired = false;
    for (int k = 0; k < 2000000 && !fired; k++) {
      idle(4);
      fired = dut->dbg_recfault_fired_o != 0;
    }
    expect("echo: a barrier was raised", fired ? 1 : 0, 1);
    //! ...and from here the observer cannot answer at all
    dut->obs_rst_i = 1;
    dut->recfault_en_i = 0;
    dut->recfault_mode_i = 0;
    expect("echo: the plane is sealed", sealed() ? 1 : 0, 1);
    expect("echo: an episode completes while the observer is held",
           wait_epi_done(done0, 8000000) ? 1 : 0, 1);
    const size_t res0 = stamps.size();
    idle(200000);
    expect("echo: the seal outlasts it", sealed() ? 1 : 0, 1);
    expect("echo: and nothing is resolved without a position",
           stamps.size(), res0);
    dut->obs_rst_i = 0;
    expect("echo: releasing the observer unseals the plane",
           wait_unsealed(8000000) ? 1 : 0, 1);
    drop_epoch();
  }

  //! ACCEPTANCE B9 and B13: the demand outlives a pulse the guard never accepted, so the
  //! plane makes progress instead of waiting on an episode that never ran.
  void check_recovery_demand_survives_an_unaccepted_request() {
    drop_epoch();
    expect("recovery: the plane starts this phase unsealed and stamping",
           wait_unsealed(2000000) ? 1 : 0, 1);

    check_disabled_guard_holds_the_seal();
    check_masked_request_keeps_its_demand();
    check_aborted_episode_is_not_a_completion();
    check_held_firmware_reinit_holds_the_seal();
    check_stopped_eth_clock_holds_the_seal();
    check_torn_frame_is_discarded_and_counted();
  }

  //! A DISABLED GUARD refuses every trigger, so the demand cannot be met
  //! and nothing may be resolved or unsealed. The plane must also stop
  //! asking: each request rides the shared manual net, and a request the
  //! guard will certainly refuse would only disturb the MAC system side.
  //! ACCEPTANCE B13: a disabled guard cannot complete an episode, so the seal holds.
  void check_disabled_guard_holds_the_seal() {
    dut->linkg_dis_i = 1;
    idle(2000);
    const uint16_t barr0 = dut->dbg_txts_barr_o;
    // Reset the observer alone: its records then carry generation 0 and a
    // position the plane never expected, which is an internal invariant
    // violation and raises a barrier with no reset level involved.
    dut->obs_rst_i = 1;
    idle(200);
    dut->obs_rst_i = 0;
    expect("recovery: an observer reset raises a barrier",
           wait_barrier(barr0, 4000000) ? 1 : 0, 1);
    expect("recovery: the barrier seals the plane", sealed() ? 1 : 0, 1);
    expect("recovery: the barrier leaves a demand standing", demand() ? 1 : 0, 1);

    const uint16_t req0 = dut->dbg_recov_req_cnt_o;
    const uint16_t done0 = dut->dbg_epi_done_cnt_o;
    const size_t res0 = stamps.size();
    idle(400000);
    expect("recovery: a disabled guard is not asked",
           dut->dbg_recov_req_cnt_o, req0);
    expect("recovery: a disabled guard completes no episode",
           dut->dbg_epi_done_cnt_o, done0);
    expect("recovery: nothing is resolved while the demand is unmet",
           stamps.size(), res0);
    expect("recovery: the seal is still closed", sealed() ? 1 : 0, 1);

    dut->linkg_dis_i = 0;
    expect("recovery: re-enabling the guard obtains an accepted episode",
           wait_epi_done(done0, 4000000) ? 1 : 0, 1);
    expect("recovery: the plane asked for exactly that episode",
           dut->dbg_recov_req_cnt_o > req0 ? 1 : 0, 1);
    expect("recovery: the completed episode unseals the plane",
           wait_unsealed(4000000) ? 1 : 0, 1);
    expect("recovery: stamping resumes", wait_result_growth(stamps.size(),
                                                            8000000) ? 1 : 0, 1);
  }

  //! A REQUEST THE GUARD CANNOT SEE discharges nothing. With the firmware's
  //! own LINK_CTRL[1] held high the shared manual net is already high, so
  //! the plane's one-cycle request creates no edge at all. The demand has
  //! to survive that, the request has to be retried - which means the line
  //! has to go low again - and releasing the firmware level has to let the
  //! very next attempt through.
  //! ACCEPTANCE B13: a masked request keeps its demand.
  void check_masked_request_keeps_its_demand() {
    drop_epoch();
    dut->linkg_dis_i = 1;
    idle(2000);
    const uint16_t barr0 = dut->dbg_txts_barr_o;
    dut->obs_rst_i = 1;
    idle(200);
    dut->obs_rst_i = 0;
    expect("masked request: a barrier is raised",
           wait_barrier(barr0, 4000000) ? 1 : 0, 1);
    // Mask the trigger BEFORE the guard is re-enabled, so the level is
    // already high when the plane starts asking and no edge can form.
    dut->cfg_mac_reinit_i = 1;
    idle(64);
    dut->linkg_dis_i = 0;
    const uint16_t req0 = dut->dbg_recov_req_cnt_o;
    const uint16_t done0 = dut->dbg_epi_done_cnt_o;
    idle(400000);
    expect("masked request: the plane keeps asking",
           dut->dbg_recov_req_cnt_o > req0 ? 1 : 0, 1);
    expect("masked request: no episode was accepted",
           dut->dbg_epi_done_cnt_o, done0);
    expect("masked request: the demand still stands", demand() ? 1 : 0, 1);
    expect("masked request: the seal still holds", sealed() ? 1 : 0, 1);

    dut->cfg_mac_reinit_i = 0;
    expect("masked request: releasing the mask lets a request through",
           wait_epi_done(done0, 4000000) ? 1 : 0, 1);
    expect("masked request: the plane unseals after that episode",
           wait_unsealed(4000000) ? 1 : 0, 1);
  }

  //! DISABLING THE GUARD MID-EPISODE drops both reset outputs at once,
  //! which is indistinguishable from a completed episode to anything
  //! watching the levels. It is not a completion, and it must not unseal.
  //! ACCEPTANCE B13: an aborted episode cannot unseal the plane.
  void check_aborted_episode_is_not_a_completion() {
    drop_epoch();
    const uint16_t done0 = dut->dbg_epi_done_cnt_o;
    const uint16_t barr0 = dut->dbg_txts_barr_o;
    // one firmware edge starts a real episode, and its reset levels raise
    // the plane's barrier at the same instant
    dut->cfg_mac_reinit_i = 1;
    tick();
    dut->cfg_mac_reinit_i = 0;
    expect("aborted episode: the barrier is raised",
           wait_barrier(barr0, 100000) ? 1 : 0, 1);
    // let the episode reach the half of SETTLE where the eth reset has
    // already been released and only the system side is still held
    for (int k = 0; k < 200000 &&
                    !(dut->dbg_linkg_epi_busy_o && !dut->dbg_linkg_eth_rst_o &&
                      dut->dbg_linkg_reinit_o); k++)
      tick();
    expect("aborted episode: the guard released eth first",
           (dut->dbg_linkg_epi_busy_o && !dut->dbg_linkg_eth_rst_o &&
            dut->dbg_linkg_reinit_o) ? 1 : 0, 1);
    // abort it there: both outputs go low together, with no completion
    dut->linkg_dis_i = 1;
    idle(200);
    expect("aborted episode: both reset levels are low",
           (dut->dbg_linkg_reinit_o || dut->dbg_linkg_eth_rst_o) ? 1 : 0, 0);
    expect("aborted episode: the guard published no completion",
           dut->dbg_epi_done_cnt_o, done0);
    const size_t res0 = stamps.size();
    idle(200000);
    expect("aborted episode: low reset levels do NOT unseal the plane",
           sealed() ? 1 : 0, 1);
    expect("aborted episode: nothing is resolved by an abort",
           stamps.size(), res0);
    expect("aborted episode: the demand survives it", demand() ? 1 : 0, 1);

    dut->linkg_dis_i = 0;
    expect("aborted episode: a later episode completes",
           wait_epi_done(done0, 8000000) ? 1 : 0, 1);
    expect("aborted episode: only then does the plane unseal",
           wait_unsealed(4000000) ? 1 : 0, 1);
  }

  //! A HELD FIRMWARE LINK_CTRL[1] keeps the MAC system side in reset after
  //! the episode has completed. The plane must not resolve anything while
  //! that level stands, and must resolve as soon as it is released.
  //! ACCEPTANCE B13: a held firmware hand keeps the seal closed.
  void check_held_firmware_reinit_holds_the_seal() {
    drop_epoch();
    const uint16_t done0 = dut->dbg_epi_done_cnt_o;
    dut->cfg_mac_reinit_i = 1;          // held, not pulsed
    expect("held reinit: the episode it triggered completes",
           wait_epi_done(done0, 4000000) ? 1 : 0, 1);
    const size_t res0 = stamps.size();
    idle(200000);
    expect("held reinit: the plane stays sealed while the level stands",
           sealed() ? 1 : 0, 1);
    expect("held reinit: nothing is resolved while the level stands",
           stamps.size(), res0);
    dut->cfg_mac_reinit_i = 0;
    expect("held reinit: releasing it unseals the plane",
           wait_unsealed(4000000) ? 1 : 0, 1);
  }

  //! A STOPPED ETH CLOCK is what the guard exists for. The episode it
  //! starts cannot finish while the clock is dead, so the seal legitimately
  //! holds; the plane claims nothing and recovers when the clock returns.
  //! ACCEPTANCE B13: and so does a stopped transmit clock.
  void check_stopped_eth_clock_holds_the_seal() {
    drop_epoch();
    const uint16_t done0 = dut->dbg_epi_done_cnt_o;
    dut->eth_alive_i = 0;
    for (int k = 0; k < 20000 && !dut->dbg_linkg_epi_busy_o; k++) tick();
    expect("stopped clock: the guard declares the clock dead",
           dut->dbg_linkg_epi_busy_o, 1);
    const size_t res0 = stamps.size();
    idle(200000);
    expect("stopped clock: no episode completes while it is dead",
           dut->dbg_epi_done_cnt_o, done0);
    expect("stopped clock: the plane stays sealed", sealed() ? 1 : 0, 1);
    expect("stopped clock: nothing is resolved", stamps.size(), res0);
    dut->eth_alive_i = 1;
    expect("stopped clock: the episode completes when it returns",
           wait_epi_done(done0, 4000000) ? 1 : 0, 1);
    expect("stopped clock: the plane unseals",
           wait_unsealed(4000000) ? 1 : 0, 1);
  }

  //! A FRAME MID-EGRESS AT THE FENCE is completed by local discard,
  //! independent of downstream ready, and counted as departed: its leading
  //! beats are already past this plane and the episode destroys them with
  //! everything else the MAC path held.
  //! ACCEPTANCE B12: a frame torn at the fence has a terminal outcome of its own.
  void check_torn_frame_is_discarded_and_counted() {
    drop_epoch();
    const uint16_t torn0 = dut->dbg_txts_torn_o;
    const uint16_t done0 = dut->dbg_epi_done_cnt_o;
    bool armed = false;
    for (int k = 0; k < 8000000 && !armed; k++) {
      tick();
      if ((k & 255) == 0) service_pdelay();
      if (in_tx && cur.size() >= 8) {
        // a frame is part way out of this plane: fence it here
        dut->cfg_mac_reinit_i = 1;
        tick();
        dut->cfg_mac_reinit_i = 0;
        armed = true;
      }
    }
    expect("torn frame: a frame was mid-egress when the fence closed",
           armed ? 1 : 0, 1);
    idle(4000);
    expect("torn frame: the plane discarded it locally and counted it",
           dut->dbg_txts_torn_o > torn0 ? 1 : 0, 1);
    expect("torn frame: the episode that destroys it completes",
           wait_epi_done(done0, 8000000) ? 1 : 0, 1);
    expect("torn frame: the plane unseals afterwards",
           wait_unsealed(8000000) ? 1 : 0, 1);
    expect("torn frame: every entry was resolved, none left owed",
           (dut->dbg_txts_state_o & 0xF), 0);
    drop_epoch();
  }

  //! the beat the lane is parked on as the fence's hold rises, and whether
  //! that clock takes it
  enum class FenceArm { kFirstTaken, kLastTaken, kWaiting };

  //! THE FENCE ON A BEAT TAKEN WITH THE HOLD (#1137, #714). The lane is
  //! parked on a frame's first beat or its last. In the taken arms it is
  //! ready on exactly the clock the fence's hold rises, then on every clock,
  //! as a merge locked to the plane is. The fence decides on the boundary
  //! after that clock's transfer: the first beat tears its frame, whose rest
  //! is discarded here and counted, none of it leaving after the episode;
  //! the last beat completes its frame and nothing is torn. In the waiting
  //! arm nothing is taken on that clock, so the whole frame is held, and the
  //! lane is ready on every clock from the one after the fence decides: the
  //! held fence must pop none of it. Each way the episode resolves every
  //! entry, and the first frame after it leaves from its header and its
  //! egress result is its own.
  void check_fence_on_a_beat_taken_with_the_hold(FenceArm mode) {
    const bool last = mode == FenceArm::kLastTaken;
    const bool waiting = mode == FenceArm::kWaiting;
    const std::string arm = last ? "fence on a last beat: "
                          : waiting ? "fence on a waiting frame: " : "fence on a first beat: ";
    auto named = [&](const char *what) { return arm + what; };
    drop_epoch();
    const uint16_t torn0 = dut->dbg_txts_torn_o;
    const uint16_t done0 = dut->dbg_epi_done_cnt_o;
    bool parked = false;
    for (int k = 0; k < 8000000 && !parked; k++) {
      const bool on_last = in_tx && dut->tx_tvalid_o && dut->tx_tlast_o;
      const bool on_first = !in_tx && dut->tx_tvalid_o;
      parked = last ? on_last : on_first;
      dut->tx_tready_i = parked ? 0 : (last ? 1 : (in_tx ? 1 : 0));
      if (!parked) {
        tick();
        if ((k & 255) == 0) service_pdelay();
      }
    }
    expect(named("the lane parked on the beat").c_str(), parked ? 1 : 0, 1);
    dut->cfg_mac_reinit_i = 1;
    tick();
    dut->cfg_mac_reinit_i = 0;
    bool taken = false;
    bool held = false;
    for (int k = 0; k < 100000 && !taken && !held; k++) {
      taken = !waiting && dut->dbg_fence_hold_o && dut->dbg_fence_open_o;
      held = waiting && dut->dbg_fence_hold_o && !dut->dbg_fence_open_o;
      dut->tx_tready_i = taken ? 1 : 0;
      if (!held) tick();
    }
    if (waiting)
      expect(named("the fence holds it before any beat is taken").c_str(), held && !in_tx ? 1 : 0, 1);
    else
      expect(named("the beat is taken on the clock the hold rises").c_str(), taken ? 1 : 0, 1);
    expect(named("the fence has decided").c_str(), dut->dbg_fence_open_o, 0);
    //! from here the lane's next beat starts the harness's next frame
    dut->tx_tready_i = 1;
    drop_epoch();
    const size_t base = txf.size();
    expect(named("the episode completes").c_str(), wait_epi_done(done0, 8000000) ? 1 : 0, 1);
    expect(named("the plane unseals afterwards").c_str(), wait_unsealed(8000000) ? 1 : 0, 1);
    for (int k = 0; k < 8000000 && txf.size() == base; k++) {
      tick();
      if ((k & 255) == 0) service_pdelay();
    }
    const bool sent = txf.size() > base;
    expect(named(mode == FenceArm::kFirstTaken ? "the frame is torn and counted" : "nothing is torn").c_str(),
           dut->dbg_txts_torn_o - torn0, mode == FenceArm::kFirstTaken ? 1 : 0);
    expect(named("a frame leaves after the episode").c_str(), sent ? 1 : 0, 1);
    const std::vector<uint8_t> f = sent ? txf[base] : std::vector<uint8_t>{};
    const bool header = f.size() > 45 && f[12] == 0x88 && f[13] == 0xF7;
    expect(named("it leaves from its header").c_str(), header ? 1 : 0, 1);
    //! the first result with a time after the episode, and its frame's tags
    auto first_ok = [&]() -> const Stamp * {
      for (const Stamp &st : stamps) if (st.ok) return &st;
      return nullptr;
    };
    for (int k = 0; k < 8000000 && !first_ok(); k++) {
      tick();
      if ((k & 255) == 0) service_pdelay();
    }
    const Stamp *st = first_ok();
    std::printf("  %sfirst frame after the episode seq %u type %u; results:", arm.c_str(),
                header ? unsigned((f[44] << 8) | f[45]) : 0u, header ? unsigned(f[14] & 0xF) : 0u);
    for (size_t k = 0; k < stamps.size() && k < 4; k++)
      std::printf(" (seq %u type %u %s)", unsigned(stamps[k].seq), unsigned(stamps[k].type),
                  stamps[k].ok ? "ok" : "refused");
    std::printf("\n");
    auto tags_of = [](const Stamp *r, const std::vector<uint8_t> &g) {
      return r && g.size() > 45 && r->seq == ((g[44] << 8) | g[45]) && r->type == (g[14] & 0xF);
    };
    if (waiting) {
      //! the held frame's entry was resolved by the episode, so its launch
      //! is refused, never timed; the next frame's result is timed
      const std::vector<uint8_t> g = txf.size() > base + 1 ? txf[base + 1] : std::vector<uint8_t>{};
      expect(named("the held frame's result is its own, refused across the episode").c_str(),
             !stamps.empty() && tags_of(&stamps[0], f) && !stamps[0].ok ? 1 : 0, 1);
      expect(named("the next frame's egress result is timed and its own").c_str(), tags_of(st, g) ? 1 : 0, 1);
    } else {
      expect(named("its egress result is its own").c_str(), header && tags_of(st, f) ? 1 : 0, 1);
    }
    expect(named("every entry was resolved, none left owed").c_str(), (dut->dbg_txts_state_o & 0xF), 0);
    drop_epoch();
  }

  bool wait_epi_done(uint16_t before, uint64_t max_cycles) {
    for (uint64_t k = 0; k < max_cycles; k++) {
      if (dut->dbg_epi_done_cnt_o != before) return true;
      tick();
      if ((k & 255) == 0) service_pdelay();
    }
    return false;
  }

  bool wait_result_growth(size_t before, uint64_t max_cycles) {
    for (uint64_t k = 0; k < max_cycles; k++) {
      if (stamps.size() > before) return true;
      tick();
      if ((k & 255) == 0) service_pdelay();
    }
    return false;
  }

  // ---- 18: the PHC trajectory the reconstruction is valid across -------
  // The egress timestamp is a captured PHC value minus a fixed number of
  // clock periods. That arithmetic is only true if the counter was
  // running, at its nominal step, with a bounded addend, for the WHOLE
  // interval it reaches back across - so the qualification is over a
  // window of history and its guard is observable here, not inferred from
  // the refusals it causes.
  //! ACCEPTANCE B10: the reconstruction is qualified against the PHC's own history.
  void check_phc_trajectory_qualification() {
    drop_epoch();
    idle(4000);
    expect("phc: the guard is clear on a nominal trajectory",
           dut->dbg_phc_dirtcyc_o, 0);

    check_held_disable_refuses_every_capture();
    check_non_nominal_increment_refuses_every_capture();
    check_restored_excursion_still_refuses();
    check_settime_reloads_the_guard();
    drop_epoch();
  }

  //! A DISABLE HELD BEYOND THE WINDOW. The counter stops, so no interval
  //! that overlaps the hold can be reconstructed; the guard stays loaded
  //! for the whole hold and for a full window after it.
  //! ACCEPTANCE B10: a held disable yields explicit loss, never a plausible wrong time.
  void check_held_disable_refuses_every_capture() {
    const uint16_t pl0 = dut->dbg_txts_phcl_o;
    dut->phc_en_i = 0;
    idle(400000);
    expect("phc: a held disable keeps the guard loaded",
           dut->dbg_phc_dirtcyc_o, kReconGuardCyc);
    expect("phc: every capture inside the hold is an explicit loss",
           dut->dbg_txts_phcl_o > pl0 ? 1 : 0, 1);
    expect("phc: not one of them was published as a measurement",
           measurements_since(pl0), 0);
    dut->phc_en_i = 1;
    tick();                              // the edge that reloads the guard
    expect("phc: returning to nominal reloads the guard once more",
           dut->dbg_phc_dirtcyc_o, kReconGuardCyc);
    for (int k = 0; k < kReconGuardCyc - 1; k++) tick();
    expect("phc: the guard is still loaded one cycle short of the window",
           dut->dbg_phc_dirtcyc_o != 0 ? 1 : 0, 1);
    tick();
    expect("phc: the guard clears after exactly the full window",
           dut->dbg_phc_dirtcyc_o, 0);
  }

  //! A NON-NOMINAL INCREMENT is a different clock, not a slow one: the
  //! correction is a count of nominal periods and it does not describe
  //! this trajectory at all.
  //! ACCEPTANCE B10: so does a non-nominal increment.
  void check_non_nominal_increment_refuses_every_capture() {
    const uint16_t pl0 = dut->dbg_txts_phcl_o;
    dut->phc_incr_i = 0x08000001u;      // one Q8.24 unit off nominal
    idle(400000);
    expect("phc: one unit off nominal keeps the guard loaded",
           dut->dbg_phc_dirtcyc_o, kReconGuardCyc);
    expect("phc: every capture at a non-nominal step is an explicit loss",
           dut->dbg_txts_phcl_o > pl0 ? 1 : 0, 1);
    expect("phc: not one of them was published as a measurement",
           measurements_since(pl0), 0);
    dut->phc_incr_i = 0x08000000u;
    idle(4000);
    expect("phc: the guard clears when the nominal step returns",
           dut->dbg_phc_dirtcyc_o, 0);
  }

  //! AN EXCURSION RESTORED JUST BEFORE A CAPTURE still fails. This is the
  //! arm a guard that only looked at the capture instant would pass: the
  //! addend is back inside the envelope by then, and the interval behind
  //! it is not.
  //! ACCEPTANCE B10: and so does a rate excursion that has since been restored.
  void check_restored_excursion_still_refuses() {
    dut->phc_adj_ovr_en_i = 1;
    dut->phc_adj_ovr_i = kAdjExcursion;
    idle(4000);
    expect("phc: an excessive addend keeps the guard loaded",
           dut->dbg_phc_dirtcyc_o, kReconGuardCyc);
    dut->phc_adj_ovr_i = 0;             // restored, inside the envelope
    tick();                              // the edge that reloads the guard
    expect("phc: restoring the addend reloads the guard once more",
           dut->dbg_phc_dirtcyc_o, kReconGuardCyc);
    for (int k = 0; k < kReconGuardCyc - 1; k++) tick();
    expect("phc: still loaded one cycle short of a full eligible window",
           dut->dbg_phc_dirtcyc_o != 0 ? 1 : 0, 1);
    tick();
    expect("phc: and clear only after the full window",
           dut->dbg_phc_dirtcyc_o, 0);
    dut->phc_adj_ovr_en_i = 0;
    idle(4000);
  }

  //! A SETTIME inside the window re-bases the counter, so nothing before
  //! it can be reconstructed from anything after it.
  //! ACCEPTANCE B10: an absolute load reloads the history guard.
  void check_settime_reloads_the_guard() {
    expect("phc: the guard is clear before the settime",
           dut->dbg_phc_dirtcyc_o, 0);
    // load the counter with the value it already holds: the smallest
    // disturbance that is still a real settime
    dut->phc_tod_wr_i = dut->phc_ns_o;
    dut->phc_load_i = 1;
    tick();
    dut->phc_load_i = 0;
    expect("phc: a settime reloads the guard",
           dut->dbg_phc_dirtcyc_o, kReconGuardCyc);
    idle(4000);
    expect("phc: and it clears again afterwards", dut->dbg_phc_dirtcyc_o, 0);
  }

  // ---- 19-21: FPGA-gPTP #107 and #106 through this slice and the real PHC
  // The adopted engine changes two platform behaviours. Each mastership runs
  // on this oscillator (#107): BECOME writes rate 0 and the engine always
  // applies it. And the first master Announce leaves at once (#106), before
  // an Announce queued at the receipt timeout instant can re-elect. The
  // donor grades both against its counter model. These phases grade them
  // where the product sees them: the addend this slice latches into the
  // real counter, the counter's own advance, the Follow_Up information TLV
  // and the frames on the wide lane. Each arm starts and ends in mastership.

  //! The bench's timescale: a 2 MHz clock (the Makefile's -GCLK_HZ_P), so a
  //! millisecond of the plane's timer is 2,000 clocks, a sync interval
  //! (125 ms) 250,000 and an announceInterval (1 s) 2,000,000.
  static constexpr uint64_t kBenchClkHz = 2000000;
  static constexpr uint64_t kMsTicks = kBenchClkHz / 1000;
  static constexpr uint64_t kSyncTicks = 125 * kMsTicks;
  static constexpr uint64_t kAnnTicks = 1000 * kMsTicks;
  //! A grandmaster 100 ppm from this oscillator: 13,421 Q8.24 units of the
  //! 8 ns tick, accepted within 15 % as phase 4 does.
  static constexpr int32_t kTrimMinQ824 = 11408;
  static constexpr int32_t kTrimMaxQ824 = 15434;
  //! The Follow_Up TLV counts frequency in 2^-41 (11.4.4.3.9), and one trim
  //! unit is CLK_HZ * 2^17 / 1e9 of it: the engine's TLV_K_C over 2^16.
  static constexpr int64_t kTlvK = ((kBenchClkHz << 33) + 500000000) / 1000000000;
  //! A slave offset a slew must correct: outside the 100 ns settled band.
  static constexpr int64_t kSlewNs = 1500;
  //! take_mastership's tolerance for a TLV graded only as present
  static constexpr int kTlvNonzero = -1;
  uint16_t tk_seq = 0x5000;

  //! A grandmaster's clock as the bench models it, from the bench clock:
  //! `sign` +1 runs 100 ppm fast against this oscillator, -1 100 ppm slow
  //! and 0 at its rate (100 ppm of 8 ns is 1 ns in 1,250 clocks).
  struct ModelGm { uint64_t base; int sign; };
  uint64_t gm_time(const ModelGm &m) const {
    const uint64_t drift = cyc / 1250ull;
    return m.base + cyc * 8ull + (m.sign > 0 ? drift : 0) -
           (m.sign < 0 ? drift : 0);
  }
  //! That grandmaster, `ahead_ns` ahead of the real counter now.
  ModelGm model_gm(int sign, uint64_t ahead_ns) {
    const ModelGm origin{0, sign};
    return ModelGm{phc() + ahead_ns - gm_time(origin), sign};
  }

  //! One Sync/Follow_Up pair from `m`. `extra_ns` moves this pair's origin
  //! alone, which is a slave offset of that size; D_NOM cancels the delay.
  //! Both messages carry `log_interval` as logMessageInterval.
  void gm_pair(const ModelGm &m, int64_t extra_ns = 0, uint8_t log_interval = 0x7F) {
    const uint64_t origin = gm_time(m);
    const uint16_t seq = tk_seq++;
    Frame f = ptp(0x0, seq, 0, 0x0208, 10);
    f.ts(0);
    f.b[kLogIntervalOctet] = log_interval;
    send_wide(f.b);
    run(30);
    Frame g = follow_up(seq, origin + static_cast<uint64_t>(D_NOM + extra_ns));
    g.b[kLogIntervalOctet] = log_interval;
    send_wide(g.b);
    run(4000);
  }

  //! Run to bench clock `at`, answering the peer except in the last 10,000
  //! clocks, so the receive path is idle when a timed frame is sent there.
  void run_to(uint64_t at) {
    while (cyc + 10000 < at) {
      tick();
      if ((cyc & 255) == 0) service_pdelay();
    }
    while (cyc < at) tick();
  }

  //! From mastership: a usable pair clears the port's sync receipt mark
  //! (#89; a master trims nothing from it), then GMID's better Announce
  //! elects it. The Announce is sent at the returned clock.
  uint64_t elect_gm(const ModelGm &m, uint8_t log_interval = 0x7F) {
    gm_pair(m);
    const uint64_t sent = cyc;
    announce(tk_seq++, 100, GMID, PEER_CID, log_interval);
    return sent;
  }

  //! Follow `m` for `pairs` sync intervals, refreshing GMID every sixth.
  void follow_gm(const ModelGm &m, int pairs) {
    for (int k = 0; k < pairs; k++) {
      if (k % 6 == 5) announce(tk_seq++, 100, GMID);
      run_svc(kSyncTicks);
      gm_pair(m);
    }
  }

  //! The information TLV of a master Follow_Up (802.1AS-2011 11.4.4.3):
  //! frame octets 58 on, after the 10-octet preciseOriginTimestamp.
  struct MasterTlv {
    bool whole;
    uint16_t tbi;
    int64_t phase_ns;   // lastGmPhaseChange's nanoseconds
    int32_t freq;
  };
  static MasterTlv master_tlv(const std::vector<uint8_t> &fu) {
    MasterTlv t{false, 0, 0, 0};
    if (fu.size() < 90 || fld16(fu, 58) != 0x0003 || fld16(fu, 60) != 28)
      return t;
    t.whole = true;
    t.tbi = fld16(fu, 72);
    //! lastGmPhaseChange is ScaledNs, 2^-16 ns in 96 bits: octets 76..83
    //! carry the nanoseconds and 84..85 the fraction, here always zero
    t.phase_ns = static_cast<int64_t>(fld64(fu, 76));
    t.freq = static_cast<int32_t>(fld32(fu, 86));
    return t;
  }
  //! The TLV of the last master Follow_Up the lane carried before `mark`.
  bool last_master_tlv(size_t mark, MasterTlv *out) const {
    for (size_t i = mark; i-- > 0;)
      if (txf[i].size() > 14 && (txf[i][14] & 0xF) == 0x8) {
        *out = master_tlv(txf[i]);
        return out->whole;
      }
    return false;
  }

  //! Master Announces naming this clock grandmaster whose last beat left
  //! the lane at or after clock `from`: grandmasterIdentity is message
  //! offset 53 (Table 10-7), frame octet 67.
  std::vector<size_t> master_announces(uint64_t from) const {
    std::vector<size_t> found;
    for (size_t i = 0; i < txf.size(); i++)
      if (txf_cyc[i] >= from && txf[i].size() >= 75 &&
          (txf[i][14] & 0xF) == 0xB && fld64(txf[i], 67) == OUR_CID)
        found.push_back(i);
    return found;
  }
  //! The first clock at or after `from` the published master bit rose or
  //! fell at, or 0 for none.
  static uint64_t first_at_or_after(const std::vector<uint64_t> &v,
                                    uint64_t from) {
    for (uint64_t c : v) if (c >= from) return c;
    return 0;
  }

  //! Let GMID fall silent, so the sync receipt timeout (375 ms, #89) makes
  //! the plane master, and grade that mastership where the product sees it
  //! (FPGA-gPTP #107; 802.1AS-2020 10.1.2.1, 10.2.4.14). `trim` is the
  //! settled rate the slave held, in trim units. The TLV's frequency change
  //! is rate 0 less it (11.4.4.3.9), within `tol_pct`, and `phase_ns` is
  //! the last slave offset, which the TLV carries as lastGmPhaseChange.
  void take_mastership_on_this_oscillator(const char *tag, int64_t trim,
                                          int tol_pct, int64_t phase_ns) {
    char n[160];
    const auto say = [&](const char *tail) {
      std::snprintf(n, sizeof n, "#107 %s: %s", tag, tail);
      return n;
    };
    MasterTlv before{};
    const bool had = last_master_tlv(txf.size(), &before);
    const uint64_t steps0 = phc_steps;
    const uint64_t offset_time = dut->pub_offset_time_o;
    const size_t mark = txf.size();
    expect(say("the sync receipt timeout makes the plane master"),
           wait_flags(FL_AMGM, FL_AMGM, 4 * kSyncTicks), 1);
    run(64);
    expect(say("the mastership's PHC rate is this oscillator's, 0"),
           dut->dbg_phc_adj_o, 0);
    expect(say("the mastership retires the slew"), dut->dbg_phc_slew_o, 0);
    expect(say("the mastership leaves the last offset's time (#1007)"),
           dut->pub_offset_time_o, offset_time);
    //! with a zero addend the Q8.24 accumulator adds exactly 8 ns a clock,
    //! so the real counter's advance is exact, and any trim left shows
    const uint64_t p0 = phc();
    const uint64_t c0 = cyc;
    run_svc(4 * kSyncTicks);
    expect(say("the real counter advances 8 ns a clock, this oscillator"),
           phc() - p0, (cyc - c0) * 8ull);
    expect(say("the takeover steps no phase"), phc_steps - steps0, 0);
    tx_seen = mark;
    const MasterTlv t = master_tlv(wait_tx(0x8, 2 * kSyncTicks));
    expect(say("its Follow_Up carries the information TLV"), t.whole, 1);
    expect(say("gmTimeBaseIndicator counts this mastership"),
           had && t.tbi == static_cast<uint16_t>(before.tbi + 1u), 1);
    expect(say("lastGmPhaseChange is the last slave offset"),
           static_cast<uint64_t>(t.phase_ns), static_cast<uint64_t>(phase_ns));
    const int64_t want = -trim * kTlvK / 65536;
    const int64_t slack = (want < 0 ? -want : want) * tol_pct / 100 + 1;
    std::printf("INFO #107 %s: trim %lld units, TLV frequency change %d",
                tag, static_cast<long long>(trim), t.freq);
    if (tol_pct != kTlvNonzero)
      std::printf(", expected %lld +- %lld", static_cast<long long>(want),
                  static_cast<long long>(slack));
    std::printf("\n");
    if (trim == 0)
      expect(say("scaledLastGmFreqChange is 0: the time base never moved"),
             static_cast<uint32_t>(t.freq), 0);
    else if (tol_pct == kTlvNonzero)
      expect(say("scaledLastGmFreqChange is present: a slave rate was written"),
             t.freq != 0, 1);
    else
      expect(say("scaledLastGmFreqChange is rate 0 less the settled trim"),
             t.freq >= want - slack && t.freq <= want + slack, 1);
  }

  //! Each of these phases starts from a quiet master: unsealed, capable,
  //! master, and with no egress result owed. A plane that is not is
  //! already broken by something earlier, so this records why, and the
  //! phase grades nothing further rather than drive that plane until one
  //! of its own simulation assertions stops the run before its tally.
  bool start_from_a_quiet_master(const char *tag) {
    char n[160];
    const auto say = [&](const char *tail) {
      std::snprintf(n, sizeof n, "%s: %s", tag, tail);
      return n;
    };
    const bool unsealed = wait_unsealed(4000000);
    expect(say("the plane starts unsealed"), unsealed ? 1 : 0, 1);
    const bool master =
        wait_flags(FL_AMGM | FL_ASCAP, FL_AMGM | FL_ASCAP, 12000000ull);
    expect(say("the plane starts master"), master ? 1 : 0, 1);
    bool quiet = false;
    for (uint64_t k = 0; k < 2 * kSyncTicks && !quiet; k += 16) {
      run_svc(16);
      quiet = (dut->dbg_txts_state_o & 0xF) == 0;
    }
    expect(say("the plane starts with no egress result owed"), quiet ? 1 : 0, 1);
    return unsealed && master && quiet;
  }

  //! #107 (phase 19): four masterships, each from a different slave. A
  //! grandmaster 100 ppm fast, then one 100 ppm slow, each followed until
  //! settled; the slow one again, left while a slew corrects a 1,500 ns
  //! offset; and one elected and lost before any pair, so no slave rate is
  //! written between two masterships. Each must run on this oscillator,
  //! with no phase step, and its Follow_Up TLV must say what changed.
  void check_each_mastership_runs_on_this_oscillator() {
    drop_epoch();
    pd_on = true;
    pd_seen = txf.size();
    if (!start_from_a_quiet_master("#107")) return;
    follow_until_settled("settled +100 ppm", +1, 20);
    follow_until_settled("settled -100 ppm", -1, 20);
    {
      //! the integrator kept the -100 ppm estimate through the mastership,
      //! so a few pairs settle again before the slewing one
      const char *tag = "slewing -100 ppm";
      const ModelGm m = model_gm(-1, 0);
      elect_gm(m);
      expect("#107 slewing -100 ppm: GMID is elected", dut->pub_gm_id_o, GMID);
      follow_gm(m, 8);
      run_svc(kSyncTicks);
      gm_pair(m, kSlewNs);
      const int32_t off = static_cast<int32_t>(dut->pub_offset_o);
      const int32_t trim = static_cast<int32_t>(dut->dbg_phc_adj_o);
      std::printf("INFO #107 %s: offset %d, trim %d, slew %d\n", tag, off,
                  trim, dut->dbg_phc_slew_o);
      expect("#107 slewing -100 ppm: the last pair is 1,500 ns off",
             near(off, -kSlewNs, 200), 1);
      expect("#107 slewing -100 ppm: a slew is running", dut->dbg_phc_slew_o, 1);
      expect("#107 slewing -100 ppm: the slewing trim is not 0", trim != 0, 1);
      //! the slewing pair moves the integrator itself, so the TLV's change
      //! is graded as present here and against the trim in the settled arms
      take_mastership_on_this_oscillator(tag, trim, kTlvNonzero, off);
    }
    {
      const char *tag = "repeated, no slave rate";
      const ModelGm m = model_gm(+1, 0);
      const int32_t off = static_cast<int32_t>(dut->pub_offset_o);
      elect_gm(m);
      expect("#107 repeated, no slave rate: GMID is elected",
             dut->pub_gm_id_o, GMID);
      expect("#107 repeated, no slave rate: the slave writes no rate",
             dut->dbg_phc_adj_o, 0);
      take_mastership_on_this_oscillator(tag, 0, 0, off);
    }
  }

  //! One settled arm: elect a grandmaster 100 ppm from this oscillator,
  //! 1 ms ahead, follow it for `pairs` sync intervals, and take mastership.
  void follow_until_settled(const char *tag, int sign, int pairs) {
    char n[160];
    const auto say = [&](const char *tail) {
      std::snprintf(n, sizeof n, "#107 %s: %s", tag, tail);
      return n;
    };
    const ModelGm m = model_gm(sign, 1000000);
    elect_gm(m);
    expect(say("GMID is elected"), dut->pub_gm_id_o, GMID);
    const uint64_t steps0 = phc_steps;
    follow_gm(m, pairs);
    expect(say("one step, at the first pair"), phc_steps - steps0, 1);
    const int32_t trim = static_cast<int32_t>(dut->dbg_phc_adj_o);
    const int32_t off = static_cast<int32_t>(dut->pub_offset_o);
    std::printf("INFO #107 %s: trim %d, offset %d, slew %d\n", tag, trim, off,
                dut->dbg_phc_slew_o);
    const int32_t lo = sign > 0 ? kTrimMinQ824 : -kTrimMaxQ824;
    const int32_t hi = sign > 0 ? kTrimMaxQ824 : -kTrimMinQ824;
    expect(say("the slave trims the grandmaster's 100 ppm"),
           trim >= lo && trim <= hi, 1);
    expect(say("no slew is running"), dut->dbg_phc_slew_o, 0);
    take_mastership_on_this_oscillator(tag, trim, 5, off);
  }

  //! #106 (phase 20) scaffold, from mastership: GMID's Announce at a
  //! one-second interval elects it, its pairs keep coming each sync
  //! interval and its Announces stop, so the announce receipt timeout (3 s,
  //! 10.3.9.1) ages the port. `a1_after`, when nonzero, sends GMID's next
  //! Announce that many clocks after the elect. The pairs stop
  //! `quiet_after` clocks after it, so the sync receipt timeout returns the
  //! plane to mastership. A nonzero `align` sends the elect at that clock's
  //! phase of the plane's millisecond, so an instant measured once applies.
  //! Returns the elect's send clock.
  uint64_t silence_gm_announces(uint64_t align, uint64_t a1_after,
                                uint64_t quiet_after) {
    const ModelGm m = model_gm(0, 0);
    gm_pair(m);
    if (align) {
      const uint64_t phase = (cyc + kMsTicks - align % kMsTicks) % kMsTicks;
      run_to(cyc + 2 * kMsTicks - phase);
    }
    const uint64_t t0 = cyc;
    announce(tk_seq++, 100, GMID, PEER_CID, 0x00);
    uint64_t next_pair = t0 + kSyncTicks / 2;
    bool a1_due = a1_after != 0;
    for (;;) {
      const bool pairs_on = next_pair < t0 + quiet_after;
      if (a1_due && (!pairs_on || t0 + a1_after <= next_pair)) {
        run_to(t0 + a1_after);
        announce(tk_seq++, 100, GMID, PEER_CID, 0x00);
        a1_due = false;
      } else if (pairs_on) {
        run_to(next_pair);
        gm_pair(m);
        next_pair += kSyncTicks;
      } else {
        break;
      }
    }
    return t0;
  }

  void check_the_first_master_announce_leaves_at_once() {
    //! the instant with no Announce behind it: the first master Announce
    //! leaves at once, and the 1 s cadence counts from it (802.1AS-2011
    //! Figure 10-15). The pairs stop a sync interval before the instant,
    //! so only the announce receipt timeout can age the port by then.
    if (!start_from_a_quiet_master("#106")) return;
    const uint64_t t0 = silence_gm_announces(0, 0, 3 * kAnnTicks - kSyncTicks);
    expect("#106: the one-second Announce elects GMID", dut->pub_gm_id_o, GMID);
    expect("#106: the announce receipt timeout makes the plane master",
           wait_flags(FL_AMGM, FL_AMGM, kAnnTicks), 1);
    const uint64_t inst = first_at_or_after(gm_rise_cyc, t0);
    const uint64_t lat = inst ? inst - t0 : 0;
    std::printf("INFO #106: the instant is %llu clocks after the Announce\n",
                static_cast<unsigned long long>(lat));
    //! Milan v1.3 Table 4.2 gives the timeout a maximum and no minimum (#1086)
    expect("#106: the port ages within three announceIntervals of its Announce",
           inst != 0 && lat <= 3 * kAnnTicks + 2 * kMsTicks, 1);
    run_svc(2 * kAnnTicks + 2 * kMsTicks);
    const std::vector<size_t> ann = master_announces(inst);
    expect("#106: three master Announces follow the instant", ann.size(), 3);
    if (!ann.empty()) {
      const uint64_t first = txf_cyc[ann[0]] - inst;
      std::printf("INFO #106: the first master Announce ends %llu clocks after "
                  "the instant\n", static_cast<unsigned long long>(first));
      expect("#106: the first master Announce leaves at once",
             first < kMsTicks, 1);
    }
    bool cadence = ann.size() == 3;
    for (size_t k = 1; k < ann.size(); k++)
      cadence &= near(static_cast<int64_t>(txf_cyc[ann[k]] - txf_cyc[ann[k - 1]]),
                      static_cast<int64_t>(kAnnTicks), kMsTicks);
    expect("#106: two more master Announces, each 1 s after the one before",
           cadence, 1);

    //! An Announce queued at the instant: GMID's next, exactly three
    //! intervals after the elect, so it arrives in the deadline's own
    //! millisecond and cannot refresh the watch (#100), whichever order the
    //! queue takes it and the expiry in. The master Announce must reach the
    //! lane first, and the queued Announce then re-elects GMID.
    if (!start_from_a_quiet_master("#106 race")) return;
    const uint64_t r0 = silence_gm_announces(t0, 3 * kAnnTicks,
                                             3 * kAnnTicks + kSyncTicks);
    const uint64_t rise = first_at_or_after(gm_rise_cyc, r0 + kAnnTicks);
    const uint64_t fall = rise ? first_at_or_after(gm_fall_cyc, rise) : 0;
    std::printf("INFO #106 race: master at +%llu, re-elected at +%llu\n",
                static_cast<unsigned long long>(rise ? rise - r0 : 0),
                static_cast<unsigned long long>(fall ? fall - r0 : 0));
    expect("#106 race: the receipt timeout makes the plane master at the instant",
           rise != 0 && near(static_cast<int64_t>(rise - r0),
                             static_cast<int64_t>(lat), kMsTicks), 1);
    expect("#106 race: the Announce queued at 3.000 s then re-elects GMID",
           fall != 0 && fall - rise <= 2 * kMsTicks, 1);
    //! The boundary is the lane's handshake: a frame reaches the lane on
    //! the clock its last beat is accepted (tx_tvalid_o && tx_tready_i),
    //! which `txf_cyc` records. The re-election is the clock the published
    //! master bit fell, `fall`. Both count the same bench clock, so an
    //! Announce queued past the re-election, by the engine or by a stalled
    //! lane, counts nothing here; and with no recorded fall nothing counts.
    size_t before_fall = 0;
    uint64_t last_beat = 0;
    for (size_t i : master_announces(rise ? rise : cyc)) {
      if (!last_beat) last_beat = txf_cyc[i];
      if (fall != 0 && txf_cyc[i] < fall) before_fall++;
    }
    std::printf("INFO #106 race: the first master Announce's last beat at "
                "+%llu, the re-election at +%llu, after the takeover\n",
                static_cast<unsigned long long>(last_beat ? last_beat - rise : 0),
                static_cast<unsigned long long>(fall ? fall - rise : 0));
    expect("#106 race: one master Announce reaches the lane before the "
           "re-election", before_fall, 1);
    expect("#106 race: the sync receipt timeout restores mastership",
           wait_flags(FL_AMGM, FL_AMGM, 6 * kSyncTicks), 1);
  }

  //! #1086 (phase 24): a bridged end station may send its Sync at down to
  //! half the nominal 125 ms, and 10 % under that with its tolerance, 56.25 ms
  //! (Milan v1.3 4.2.6.2.2). A grandmaster 100 ppm fast does so in two
  //! streams: one that changes its spacing while it runs, and one that is
  //! fast from its first pair. The plane must use every pair of them and
  //! follow as at 125 ms. Silence then returns the plane to mastership.
  struct Stretch {
    const char *tag;
    uint64_t shortest;     // clocks from one pair to the next
    uint64_t longest;      // more than `shortest`: each spacing is random between the two
    uint8_t log_interval;  // logMessageInterval of Sync and Follow_Up: -3 is 125 ms, -4 is 62.5 ms
    int pairs;
    bool settled = true;   // false: a stream's start, whose pair 0 has stepped the counter already
  };
  static constexpr uint64_t kSync56 = kMsTicks * 225 / 4;
  static constexpr uint64_t kSync62 = kMsTicks * 125 / 2;
  static constexpr uint64_t kSync187 = kMsTicks * 375 / 2;
  static constexpr uint8_t kLog125 = 0xFD;
  static constexpr uint8_t kLog62 = 0xFC;
  uint32_t spacing_rng = 0x1086u;

  uint64_t next_spacing(const Stretch &s) {
    spacing_rng = spacing_rng * 1664525u + 1013904223u;
    return s.shortest + (spacing_rng >> 8) % (s.longest - s.shortest + 1);
  }

  void check_sync_down_to_half_the_interval() {
    if (!start_from_a_quiet_master("#1086")) return;
    follow_a_fast_sync("running stream", kSyncTicks, kLog125,
                       {{"125 ms", kSyncTicks, kSyncTicks, kLog125, 24},
                        {"56.25 ms", kSync56, kSync56, kLog62, 60},
                        {"187.5 ms", kSync187, kSync187, kLog125, 24},
                        {"62.5 ms", kSync62, kSync62, kLog62, 60},
                        {"56.25 to 187.5 ms", kSync56, kSync187, kLog125, 60}});
    follow_a_fast_sync("fast from the start", kSync56, kLog125,
                       {{"56.25 ms", kSync56, kSync56, kLog125, 40}});
  }

  //! One stream without a pause: the pair that steps the counter, 39 pairs to settle on, then the stretches.
  void follow_a_fast_sync(const char *stream, uint64_t settle_spacing,
                          uint8_t settle_log, const std::vector<Stretch> &stretches) {
    const Stretch settling = {"pairs 2 to 40", settle_spacing, settle_spacing, settle_log, 40, false};
    char n[160];
    const auto say = [&](const char *tail) {
      std::snprintf(n, sizeof n, "#1086 %s: %s", stream, tail);
      return n;
    };
    const ModelGm m = model_gm(+1, 1000000);
    elect_gm(m);
    const uint64_t steps0 = phc_steps;
    const size_t rises0 = gm_rise_cyc.size();
    run_to(cyc + settle_spacing);
    uint64_t next = cyc;
    const unsigned commits0 = pub_commits;
    slave_watch.arm();
    gm_pair(m, 0, settle_log);
    expect(say("the first pair is published once and steps the counter once"),
           slave_watch.on && pub_commits - commits0 == 1 && phc_steps - steps0 == 1, 1);
    const uint64_t first = cyc;
    follow_a_stretch(stream, m, settling, next);
    for (const Stretch &s : stretches) follow_a_stretch(stream, m, s, next);
    const SlaveWatch seen = slave_watch;
    slave_watch.stop();
    std::printf("INFO #1086 %s: watched %llu clocks, trim %d\n", stream,
                static_cast<unsigned long long>(cyc - seen.first_cyc),
                static_cast<int32_t>(dut->dbg_phc_adj_o));
    expect(say("the watch runs from the first pair on"),
           seen.on && seen.first_cyc < first, 1);
    expect(say("the grandmaster's whole identity stays at every clock"),
           seen.gm_wrong, 0);
    expect(say("asCapable stays at every clock"), seen.not_capable, 0);
    expect(say("sync-ok stays at every clock"), seen.no_sync, 0);
    expect(say("the plane never takes mastership"),
           gm_rise_cyc.size() - rises0, 0);
    expect(say("no pair after the first steps the counter"),
           phc_steps - steps0, 1);
    expect(say("silence makes the plane master within 500 ms"),
           wait_flags(FL_AMGM, FL_AMGM, 4 * kSyncTicks), 1);
  }

  //! `next` is the clock of the pair before, and then of the stretch's last.
  //! Each pair is one publication, no more and no less, and its offset is the
  //! real counter less the pair's origin and the link delay. The origin of every
  //! second pair is moved by 40 ns, so the offset of the pair before would not
  //! pass for it: a pair the plane drops, or an old offset, fails. While the
  //! stream settles, the offset may be large and may move by 40 ns by itself,
  //! so the last two checks wait until then.
  void follow_a_stretch(const char *stream, const ModelGm &m, const Stretch &s,
                        uint64_t &next) {
    constexpr int64_t kMovedNs = 40;
    constexpr int64_t kOwnTolNs = 15;
    constexpr int32_t kOffsetNs = 300;
    int not_once = 0;
    int not_own = 0;
    int not_told = 0;
    int32_t worst = 0;
    const int first = s.settled ? 0 : 1;
    for (int k = first; k < s.pairs; k++) {
      next += next_spacing(s);
      if (k % 6 == 5) announce(tk_seq++, 100, GMID);
      run_to(next);
      const int64_t moved = (k & 1) ? kMovedNs : 0;
      const int64_t own = static_cast<int64_t>(phc() - gm_time(m)) - moved - D_NOM - dut->pub_pdelay_ns_o;
      const int32_t before = static_cast<int32_t>(dut->pub_offset_o);
      const unsigned commits0 = pub_commits;
      gm_pair(m, moved, s.log_interval);
      const int32_t off = static_cast<int32_t>(dut->pub_offset_o);
      not_once += pub_commits - commits0 != 1;
      not_own += !near(off, own, kOwnTolNs);
      not_told += moved != 0 && near(before, own, kOwnTolNs);
      worst = std::max(worst, std::abs(off));
    }
    std::printf("INFO #1086 %s, %s: of %d pairs %d not published once, %d with "
                "another offset, %d not told from the pair before; worst offset "
                "%d ns\n", stream, s.tag, s.pairs - first, not_once, not_own, not_told, worst);
    char n[160];
    const auto say = [&](const char *tail) {
      std::snprintf(n, sizeof n, "#1086 %s, %s: %s", stream, s.tag, tail);
      return n;
    };
    expect(say("each pair is published once"), not_once, 0);
    expect(say("each pair's offset is its own"), not_own, 0);
    if (!s.settled) return;
    expect(say("each moved pair is told from the one before"), not_told, 0);
    expect(say("the offset stays within 300 ns"), worst <= kOffsetNs, 1);
  }

  //! #106 (phase 21): a takeover without transmit credit sends no master
  //! Announce, and ANNTX retries the withheld one a whole announceInterval
  //! later, because it re-arms its cadence ahead of its gates. The plane
  //! withholds credit for two reasons (KL_gptp_txticket: `tx_credit_o`),
  //! and each arm takes one. The ticket reserve is the first, with no
  //! fence behind it: there an Announce sent without credit would reach
  //! the lane, so the reserve arm grades the gate itself. The seal is the
  //! second, but its fence also holds the lane, so that arm grades the
  //! retry and not the gate. Both arms check the retry, 1 s after the
  //! instant, and the cadence after it. The reserve arm runs first: a leg
  //! that ignores the credit leaves the sealed arm a result owed, and the
  //! reserve arm's quiet start would then stop it before its own check.
  void check_withheld_credit_postpones_the_first_announce() {
    check_the_reserve_withholds_the_first_announce();
    check_a_sealed_takeover_postpones_the_first_announce();
  }

  //! The seal arm. The ledger's seal withholds the credit the way the
  //! product does: a refused record raises a barrier, and the observer is
  //! held in reset so the seal outlasts the recovery episode until released.
  void check_a_sealed_takeover_postpones_the_first_announce() {
    if (!start_from_a_quiet_master("#106 seal")) return;
    drop_epoch();
    const ModelGm m = model_gm(0, 0);
    elect_gm(m);
    expect("#106 seal: GMID is elected", dut->pub_gm_id_o, GMID);
    const uint16_t barr0 = dut->dbg_txts_barr_o;
    dut->recfault_mode_i = 1;
    dut->recfault_en_i = 1;
    bool fired = false;
    for (int k = 0; k < 16 && !fired; k++) {
      for (uint64_t t = 0; t < kSyncTicks && !fired; t += 4) {
        idle(4);
        fired = dut->dbg_recfault_fired_o != 0;
      }
      if (!fired) gm_pair(m);
    }
    dut->obs_rst_i = 1;
    dut->recfault_en_i = 0;
    dut->recfault_mode_i = 0;
    expect("#106 seal: a refused record raises a barrier",
           fired && wait_barrier(barr0, 400000) ? 1 : 0, 1);
    expect("#106 seal: the barrier seals the plane", sealed() ? 1 : 0, 1);
    const uint64_t c0 = cyc;
    expect("#106 seal: the sync receipt timeout makes it master, sealed",
           wait_flags(FL_AMGM, FL_AMGM, 4 * kSyncTicks), 1);
    const uint64_t inst = first_at_or_after(gm_rise_cyc, c0);
    expect("#106 seal: the plane is sealed at the instant", sealed() ? 1 : 0, 1);
    idle(2 * kSyncTicks);
    expect("#106 seal: no master Announce reaches the lane while sealed",
           master_announces(inst).size(), 0);
    dut->obs_rst_i = 0;
    expect("#106 seal: releasing the observer unseals the plane",
           wait_unsealed(kAnnTicks / 2) ? 1 : 0, 1);
    std::printf("INFO #106 seal: unsealed %llu clocks after the instant\n",
                static_cast<unsigned long long>(cyc - inst));
    grade_the_retried_announce("#106 seal", inst);
    drop_epoch();
  }

  //! The ticket's outstanding count: ledger entries plus queued results,
  //! KL_gptp_txret's conservation equation, from `dbg_txts_state_o`.
  unsigned outstanding() const {
    return (dut->dbg_txts_state_o & 0xF) + ((dut->dbg_txts_state_o >> 4) & 0xF);
  }
  //! The most outstanding frames an initiating leg may commit at: the
  //! ticket's TXTS_CAP_N_P (8) less MAND_RSV_C (4), the wrapper's defaults.
  static constexpr unsigned kCreditMaxOutstanding = 8 - 4;

  //! The reserve arm. One Sync's launch record is held at the head of the
  //! ordered record queue, so no result returns and every frame committed
  //! after it stays outstanding. Sync and Pdelay_Req then wait on their
  //! owed result (their claim, S_TXQ_TMR), so the master's own Announces
  //! fill the ticket: each commits while the credit lasts, one a second.
  //! Past the reserve the credit falls, with the plane unsealed and its
  //! lane open; GMID is elected only then, and its silence makes the
  //! takeover. An aged head is a diagnostic, not a barrier ("aged head:
  //! an expiry is not a barrier"), so the plane stays unsealed.
  void check_the_reserve_withholds_the_first_announce() {
    if (!start_from_a_quiet_master("#106 reserve")) return;
    drop_epoch();
    const uint16_t barr0 = dut->dbg_txts_barr_o;
    dut->rechold_type_i = 0x0;
    dut->rechold_en_i = 1;
    bool held = false;
    for (uint64_t k = 0; k < 2 * kSyncTicks && !held; k += 16) {
      idle(16);
      held = dut->dbg_rec_held_o != 0;
    }
    expect("#106 reserve: a Sync's launch record is held back", held ? 1 : 0, 1);
    //! the reserve is four frames past the held one, so four Announces
    bool past = false;
    for (uint64_t k = 0; k < 5 * kAnnTicks && !past; k += 16) {
      idle(16);
      past = outstanding() > kCreditMaxOutstanding;
    }
    std::printf("INFO #106 reserve: %u frames outstanding\n", outstanding());
    expect("#106 reserve: the outstanding frames pass the reserve",
           past ? 1 : 0, 1);
    const ModelGm m = model_gm(0, 0);
    elect_gm(m);
    expect("#106 reserve: GMID is elected", dut->pub_gm_id_o, GMID);
    const uint64_t c0 = cyc;
    expect("#106 reserve: the sync receipt timeout makes it master",
           wait_flags(FL_AMGM, FL_AMGM, 4 * kSyncTicks), 1);
    const uint64_t inst = first_at_or_after(gm_rise_cyc, c0);
    expect("#106 reserve: the plane is unsealed at the instant",
           sealed() ? 0 : 1, 1);
    expect("#106 reserve: the reserve still withholds the credit at the instant",
           outstanding() > kCreditMaxOutstanding ? 1 : 0, 1);
    //! the leg's other gates stay open, so only the credit can refuse it
    expect("#106 reserve: the port is asCapable at the instant",
           (dut->pub_flags_o & FL_ASCAP) ? 1 : 0, 1);
    idle(2 * kSyncTicks);
    expect("#106 reserve: no master Announce reaches the lane without credit",
           master_announces(inst).size(), 0);
    expect("#106 reserve: the lane stayed open, unsealed and with no barrier",
           !sealed() && dut->dbg_txts_barr_o == barr0 ? 1 : 0, 1);
    //! disarm before the release, as every other hold does
    dut->rechold_en_i = 0;
    dut->rechold_release_i = 1;
    idle(64);
    dut->rechold_release_i = 0;
    bool drained = false;
    for (uint64_t k = 0; k < kSyncTicks && !drained; k += 16) {
      idle(16);
      drained = outstanding() <= kCreditMaxOutstanding;
    }
    expect("#106 reserve: released, the results drain below the reserve",
           drained ? 1 : 0, 1);
    std::printf("INFO #106 reserve: released %llu clocks after the instant\n",
                static_cast<unsigned long long>(cyc - inst));
    grade_the_retried_announce("#106 reserve", inst);
    drop_epoch();
  }

  //! The withheld Announce is retried 1 s after the instant, the cadence
  //! ANNTX armed before its gates, and the next follows 1 s after it.
  void grade_the_retried_announce(const char *tag, uint64_t inst) {
    char n[160];
    const auto say = [&](const char *tail) {
      std::snprintf(n, sizeof n, "%s: %s", tag, tail);
      return n;
    };
    if (cyc < inst + 2 * kAnnTicks + kMsTicks)
      run_svc(inst + 2 * kAnnTicks + kMsTicks - cyc);
    const std::vector<size_t> ann = master_announces(inst);
    expect(say("two master Announces once the credit returns"), ann.size(), 2);
    if (!ann.empty()) {
      const uint64_t first = txf_cyc[ann[0]] - inst;
      std::printf("INFO %s: the first master Announce ends %llu clocks after "
                  "the instant\n", tag, static_cast<unsigned long long>(first));
      expect(say("the withheld Announce leaves 1 s after the instant"),
             first >= kAnnTicks && first < kAnnTicks + kMsTicks, 1);
    }
    if (ann.size() >= 2)
      expect(say("and the cadence runs 1 s on from it"),
             near(static_cast<int64_t>(txf_cyc[ann[1]] - txf_cyc[ann[0]]),
                  static_cast<int64_t>(kAnnTicks), kMsTicks), 1);
  }

  // ---- 22: FPGA-gPTP #120 through this slice and the real PHC -----------
  // A computed link delay from -150 ns to the 800 ns threshold is a good
  // exchange (802.1AS-2011 11.2.2 b), Figure 11-8; Milan v1.2 4.2.6.1.1).
  // Milan v1.2 4.2.6.2.7 requires -80 to 0 ns to keep asCapable, and the lower
  // bound leaves 70 ns of margin. A good delay enters the Sync path signed
  // (802.1AS-2011 11.2.13.2.1 f)). Below -150 ns asCapable clears and two
  // ordinary exchanges requalify the port. This slice's public bank is the
  // only clamp to 0: the unsigned word the CSR and GET_AVB_INFO serve, so
  // every negative delay reads 0, kept or not.
  // gptp_plane grades the engine's signed word to the nanosecond; here the
  // transport, the tap's stamps and the real counter make the delay, and
  // the public bank is what is read.

  static constexpr int64_t kDelayThreshNs = 800;
  //! the -150 ns lower bound (FPGA-gPTP #120, NPD_LO_C), the project's own
  static constexpr int64_t kDelayLowerNs = 150;
  static constexpr int64_t kFarNegativeNs = -5000000;
  //! How near the offset after a graded pair must be to its expected value,
  //! the offset before it less kGradedOffsetNs: the stamps quantise to the
  //! 8 ns tick. Used delays less than this far apart are not told apart here;
  //! gptp_plane's phase 6 grades the used delay to the nanosecond.
  static constexpr int64_t kOffsetNearNs = 64;
  //! The offset each graded pair is built for, against the background pairs'
  //! 0: far outside kOffsetNearNs, and inside the servo's slew band.
  static constexpr int64_t kGradedOffsetNs = 400;

  //! The delay the Sync path uses for a computed delay `d`.
  static int64_t used_delay(int64_t d) {
    return d < -kDelayThreshNs ? -kDelayThreshNs : d;
  }

  //! A Sync/Follow_Up pair from `m` as the plane would see it on a link of
  //! `link` ns. `gm_pair` presents `D_NOM`; the difference is the origin's.
  void gm_pair_on_link(const ModelGm &m, int64_t link) {
    gm_pair(m, D_NOM - link);
  }

  bool slave_of_gmid() {
    const uint32_t mask = FL_ASCAP | FL_AMGM | FL_PRESENT;
    return (dut->pub_flags_o & mask) == (FL_ASCAP | FL_PRESENT) &&
           dut->pub_gm_id_o == GMID;
  }

  //! Keep GMID's Announce and Sync flowing until the peer has answered
  //! `answers` requests and the plane has read the last of them, the pairs
  //! on a link of `link` ns.
  bool ride_to_answer(const ModelGm &m, int answers, int64_t link) {
    for (int k = 0; k < 24 && pd_answers < answers; k++) {
      if (k % 6 == 0) announce(tk_seq++, 100, GMID);
      run_svc(kSyncTicks);
      if (pd_answers < answers) gm_pair_on_link(m, used_delay(link));
    }
    run(6000);
    return pd_answers >= answers;
  }

  //! One exchange the plane computes as exactly `d`, and the pair after it.
  //! `link` is the delay the exchange before it left the Sync path using.
  void delay_trial(const ModelGm &m, int64_t link, int64_t d, bool kept) {
    const std::string tag = (d < -kDelayLowerNs ? "#120 " : "#109 ") +
                            std::to_string(d) + " ns: ";
    const auto check = [&](const char *what, uint64_t got, uint64_t exp) {
      expect((tag + what).c_str(), got, exp);
    };
    check("runs from a capable slave", slave_of_gmid() ? 1 : 0, 1);
    pd_target = d;
    check("the exchange is answered",
          ride_to_answer(m, pd_answers + 1, link) ? 1 : 0, 1);
    check(kept ? "asCapable kept" : "asCapable clears",
          dut->pub_flags_o & FL_ASCAP, kept ? FL_ASCAP : 0);
    if (d >= 0)
      check("the public bank reads the delay", dut->pub_pdelay_ns_o,
            static_cast<uint32_t>(d));
    else
      check("the public bank reads 0", dut->pub_pdelay_ns_o, 0);
    if (!kept) return;
    //! the graded pair carries its own offset, so the value it leaves in the
    //! public bank is attributable to it: a pair the plane does not use, or a
    //! bank that keeps a stale offset, reads the previous pair's instead
    const uint64_t steps0 = phc_steps;
    const int32_t before = static_cast<int32_t>(dut->pub_offset_o);
    gm_pair(m, D_NOM - used_delay(d) + kGradedOffsetNs);
    const int32_t after = static_cast<int32_t>(dut->pub_offset_o);
    check("the graded Follow_Up is used: its offset is fresh",
          near(after, before, kGradedOffsetNs / 2) ? 0 : 1, 1);
    check("its offset uses the graded delay",
          near(after, before - kGradedOffsetNs, kOffsetNearNs), 1);
    check("no PHC step", phc_steps - steps0, 0);
    check("the grandmaster stays elected", slave_of_gmid() ? 1 : 0, 1);
  }

  //! Two ordinary exchanges, then GMID's Announce until the port is a
  //! capable slave of it again
  bool requalify(const ModelGm &m) {
    pd_target = D_NOM;
    const bool answered = ride_to_answer(m, pd_answers + 2, D_NOM);
    for (int k = 0; k < 24 && !slave_of_gmid(); k++) {
      if (k % 6 == 0) announce(tk_seq++, 100, GMID);
      run_svc(kSyncTicks);
      gm_pair_on_link(m, D_NOM);
    }
    return answered && slave_of_gmid();
  }

  void check_the_link_delay_verdict() {
    drop_epoch();
    pd_on = true;
    pd_seen = txf.size();
    if (!start_from_a_quiet_master("#109")) return;
    pd_exact = true;
    pd_target = D_NOM;
    const ModelGm m = model_gm(0, 0);
    elect_gm(m);
    expect("#109: GMID is elected", dut->pub_gm_id_o, GMID);
    expect("#109: ordinary exchanges leave a capable slave",
           ride_to_answer(m, pd_answers + 2, D_NOM) && slave_of_gmid() ? 1 : 0,
           1);
    expect("#109: an ordinary exchange publishes exactly its delay",
           dut->pub_pdelay_ns_o, D_NOM);
    int64_t link = D_NOM;
    for (const int64_t d : {int64_t{-3}, int64_t{-80}, int64_t{-81},
                            -kDelayLowerNs}) {
      delay_trial(m, link, d, true);
      link = d;
    }
    for (const int64_t d : {-kDelayLowerNs - 1, int64_t{-263},
                            -kDelayThreshNs - 1, kFarNegativeNs}) {
      delay_trial(m, link, d, false);
      expect(("#120 " + std::to_string(d) +
              " ns: ordinary exchanges requalify the port").c_str(),
             requalify(m) ? 1 : 0, 1);
      link = D_NOM;
    }
    delay_trial(m, link, kDelayThreshNs, true);
    delay_trial(m, kDelayThreshNs, kDelayThreshNs + 1, false);
    pd_exact = false;
  }

  //! Measurements delivered since the PHC-loss count was `pl0`. Every
  //! result the window produced must be a loss, so this has to be zero.
  int measurements_since(uint16_t pl0) {
    (void)pl0;
    int n = 0;
    for (const Stamp &s : stamps) if (s.ok) n++;
    return n;
  }

  //! The full-run laws: one result per transmitted frame within each
  //! transaction epoch, every result naming its own frame, every
  //! reconstruction inside its bound against an independent reference, and
  //! a publication bank that moved only on its commit pulse.
  //! ACCEPTANCE B6 and B12: every frame's terminal outcome, one result per frame per
  //! epoch, each naming its own frame.
  void check_every_stamp_names_its_own_frame() {
    close_epoch();
    expect("the run transmitted frames", law_frames > 0, 1);
    expect("the run delivered results", law_results > 0, 1);
    // One result per admitted frame, except the entries a ROOT RESET erased:
    // those are the documented epoch discard and are counted rather than
    // claimed as delivered.
    expect("one result per transmitted frame, less the erased epochs",
           law_results + law_erased, law_frames);
    expect("the erased entries are only the reset epochs' own",
           law_erased <= 16 ? 1 : 0, 1);
    // ...and every result must name ITS OWN frame. The pairing is
    // positional, and the tags are checked against the frame's own header
    // bytes for EVERY type the run emits rather than a hard-coded few. Six
    // is what this plane transmits: Sync 0x0, Pdelay_Req 0x2, Pdelay_Resp
    // 0x3, Follow_Up 0x8, Pdelay_Resp_Follow_Up 0xA and Announce 0xB
    // (802.1AS-2011 Table 11-3 and Table 10-5).
    expect("every result carries its own frame's messageType",
           law_tag_wrong, 0);
    expect("every result carries its own frame's sequenceId",
           law_seq_wrong, 0);
    int types_seen = 0;
    for (int b = 0; b < 16; b++) if (law_type_mask & (1 << b)) types_seen++;
    expect("the tag is proved for all six transmitted types", types_seen, 6);
    // THE RECONSTRUCTION LAW: graded against the framer's own launch PHC,
    // which the design never reads, and graded EXACTLY. This bench is
    // single-clock, so every term of the correction is deterministic and a
    // dropped stage moves the answer by a whole tick.
    expect("every measured result reconstructs its own launch",
           law_recon_wrong, 0);
    expect("the reconstruction law covered the run",
           law_results - law_recon_exempt > 0, 1);
    // exactly the frames whose record this fixture delayed, and no more
    expect("only the deliberately delayed records are exempt",
           law_recon_exempt <= 16 ? 1 : 0, 1);

    expect("publication bank changed under stimulus", pub_changes > 0, 1);
    expect("publication commit pulse observed", pub_commits > 0, 1);
    expect("every publication change was commit-qualified",
           pub_unguarded_changes, 0);
  }
};

}  // namespace

int main(int argc, char **argv) {
  Verilated::commandArgs(argc, argv);
  GptpShadowHarness harness;
  return harness.run();
}
