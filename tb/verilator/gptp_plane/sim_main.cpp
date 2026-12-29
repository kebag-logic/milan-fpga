// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// gPTP plane integration: the submodule's KL_gptp_engine steering the
// PARENT's real timestamp_counter -- the pairing the datapath splice
// will instantiate, proven closed-loop before any fabric is committed.
//
// The donor repo's own engine suite (gptp-processor/tb/verilator/engine)
// proves the 802.1AS protocol details against a MODEL of the counter;
// this suite replaces the model with hdl/ieee8021as/ptp_timestamp/
// timestamp_counter.sv itself (Q8.24 accumulator, 8.0 ns increment, the
// 125 MHz shape) and proves:
//
//  1  boot -> Pdelay_Req; one good exchange (D = 600 ns); asCapable
//     still low (Milan 4.2.6.2.4 needs two)
//  2  a live auto-answering peer -> second exchange -> asCapable
//  3  a better announce -> the plane adopts; publish bank carries the
//     GM identity and flags
//  4  closed loop: a +100 ppm master, 1 ms ahead in counter time --
//     ONE adjtime re-base near +1 ms (the master is ahead, the
//     correction is the offset's negation), then the PI addend slews the
//     REAL counter into lock: measured offset under 150 ns, the
//     latched adjfine level at the +100 ppm ideal (13,421 Q8.24 units
//     within 15%), and the counter's advance tracking the master's
//     over the last four intervals within 100 ns
//  5  announce silence -> grandmaster; its Follow_Up rides the counter
//  6  the link delay verdict (FPGA-gPTP #120): -150 ns to +800 ns is a good
//     exchange, the Sync path uses it signed, the counter takes no step;
//     below -150 ns or above +800 ns clears asCapable, the engine still
//     publishes the delay floored at -800 ns, and two ordinary exchanges
//     requalify the port
//
// The harness derives every egress-return sequenceId and messageType from
// the selected transmitted frame. Those checks keep this direct engine
// interface honest, but this bench has no boundary stamper and proves
// neither boundary extraction nor equal-sequence claim routing.
//
// Timescale: the bench clock is 2 MHz while the counter keeps its
// 8.0 ns/tick shape, so "counter time" runs 62.5x slower than the
// bench's timer millisecond. That is deliberate and self-consistent:
// the µcode's servo gain is generated for the bench's
// ticks-per-sync-interval (--clk-hz 2000000, syncs every 250k ticks),
// and every timestamp below is counter-time ns.

#include <cstdint>
#include <cstdio>
#include <string>
#include <vector>
#include <verilated.h>
#include "Vgptp_plane_wrap.h"
#include "../../common/verilator_harness.hpp"
#include "../../common/gptp_tx_flags.hpp"

constexpr uint64_t OUR_CID = 0x02A1B2FFFEC3D4E5ull;
constexpr uint64_t PEER_CID = 0x0080E1FFFE112233ull;
//! This plane's clockQuality, from the build (#843): the Makefile reads the
//! generator's CQ_C, whose clockAccuracy is 0x22 since FPGA-gPTP #100. The
//! peer Announces below carry it too, so they tie the plane on clockQuality
//! and priority1 decides.
#ifndef OUR_CQ_TB
#error "Makefile must pass OUR_CQ_TB, the clockQuality of the image it builds"
#endif
constexpr uint32_t OUR_CQ = OUR_CQ_TB;
constexpr uint64_t GMID = 0x00AACCFFFE010203ull;

constexpr uint32_t FL_PRESENT = 1;
constexpr uint32_t FL_AMGM = 2;
constexpr uint32_t FL_ASCAP = 4;
constexpr uint32_t FL_SYNCOK = 8;

// Loop guards. Every wait below is bounded by a bench-cycle budget that is
// generous by design: it exists so a broken DUT reports instead of hanging.
constexpr uint64_t kBootPdelayReqTicks = 3200000;   // boot -> first Pdelay_Req
constexpr uint64_t kAsCapableTicks = 6000000ull;    // second exchange->capable
constexpr uint64_t kGrandmasterTicks = 10000000ull; // announce timeout ride-out
constexpr uint64_t kTxWaitTicks = 800000;           // a frame reaches the wire
// The engine refuses a result while it still owes one to the micro-code, and
// the dispatch that clears the debt needs an idle serializer. A held tuple is
// therefore normal for a few cycles; never for this many.
constexpr int kTxtsAcceptTicks = 4096;              // result offer -> accepted

// One sync interval at --clk-hz 2000000 (see the timescale note above).
constexpr uint64_t kSyncIntervalTicks = 250000;

// Phase 4's acceptance window, in the terms the file header states it:
// ONE re-base "near +1 ms", then offset under 150 ns, the latched addend at
// the +100 ppm ideal of 13,421 Q8.24 units within 15%, and the counter's
// advance tracking the master's within 100 ns.
constexpr int64_t kRebaseMinNs = 995000;
constexpr int64_t kRebaseMaxNs = 1005000;
constexpr int32_t kOffsetLockNs = 150;
constexpr int32_t kAddendMinQ824 = 11408;
constexpr int32_t kAddendMaxQ824 = 15434;
constexpr int64_t kRateTrackNs = 100;

// Phase 6: neighborPropDelayThresh (Milan v1.2 4.2.6.1.1), which is also the
// magnitude of the floor under the delay the engine publishes (FPGA-gPTP
// #109).
constexpr int64_t kDelayThreshNs = 800;
// The magnitude of the lowest good delay, the -150 ns lower bound (FPGA-gPTP
// #120, the engine's NPD_LO_C): the project's own bound, as 802.1AS has none.
constexpr int64_t kDelayLowerNs = 150;
// The offset every pair but a graded one is built for. A graded pair is built
// for 0, so a pair the plane refused leaves this value published.
constexpr int64_t kBackgroundOffsetNs = 11;
// A pdelay exchange takes one second; the wait for one allows three.
constexpr int kExchangeIntervals = 24;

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
                 uint16_t flags, uint16_t body_len) {
  Frame f;
  f.u48(0x0180C200000Eull);
  f.u48(0x0080E1112233ull);
  f.u16(0x88F7);
  f.u8(0x10 | mtype); f.u8(0x02);
  f.u16(34 + body_len);
  f.u8(0); f.u8(0);
  f.u16(flags);
  f.u64(corr);
  f.u32(0);
  f.u64(PEER_CID); f.u16(1);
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
  // RX tolerance: reserved 0x0008 is ignored (11.4.1). The strict
  // transmitted value is zero under 11.4.2.3/Table 11-4.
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

struct StampReturn {
  size_t frame_idx;
  uint16_t seq;
  uint8_t type;
  bool automatic;
};

//! Fields reported by a boundary stamper come from the transmitted PTP
//! header: messageType is frame byte 14's low nibble and sequenceId is
//! frame bytes 44..45. Bounds return zero so an earlier missing-frame
//! assertion reports cleanly instead of crashing the rest of the run.
static uint16_t seq_of(const std::vector<uint8_t> &f) {
  return f.size() > 45 ? static_cast<uint16_t>((f[44] << 8) | f[45]) : 0;
}
static uint8_t type_of(const std::vector<uint8_t> &f) {
  return f.size() > 14 ? static_cast<uint8_t>(f[14] & 0xF) : 0;
}

static uint64_t fld48(const std::vector<uint8_t> &f, size_t o) {
  uint64_t v = 0;
  for (int i = 0; i < 6; i++) v = (v << 8) | f[o + i];
  return v;
}
static uint32_t fld32(const std::vector<uint8_t> &f, size_t o) {
  return (static_cast<uint32_t>(f[o]) << 24) |
         (static_cast<uint32_t>(f[o + 1]) << 16) |
         (static_cast<uint32_t>(f[o + 2]) << 8) | f[o + 3];
}

namespace {

//! The whole bench: the model, the wire BFM, the auto peer and the five
//! phases, so no reader has to hold thirty file-scope names in their head to
//! follow one of them (Core Guidelines I.2).
class GptpPlaneHarness {
 public:
  //! Every phase, in the order the file header lists them.
  int execute() {
    bring_the_plane_out_of_reset();
    prove_boot_exchange_is_not_yet_capable();
    prove_second_exchange_raises_ascapable();
    prove_better_announce_is_adopted();
    prove_closed_loop_steers_the_real_counter();
    prove_grandmaster_follow_up_rides_the_real_counter();
    prove_the_link_delay_verdict();
    grade_every_stamp_return_tag();

    milan::tb::GptpTxFlags tx_flags;
    for (const auto& frame : txf) tx_flags.observe(frame);
    tx_flags.report([this](const char* name, uint64_t got, uint64_t expected) {
      expect(name, got, expected);
    }, (1u << 0) | (1u << 2) | (1u << 8));
    return tally();
  }

  //! Phase 6 alone, from a freshly capable slave: what one arm of
  //! link_delay.py runs against its own image.
  int execute_link_delay_only() {
    bring_the_plane_out_of_reset();
    prove_boot_exchange_is_not_yet_capable();
    prove_second_exchange_raises_ascapable();
    prove_better_announce_is_adopted();
    prove_the_link_delay_verdict();
    return tally();
  }

 private:
  int tally() const {
    printf("%d checks: %d PASS, %d FAIL\n", checks, checks - fails, fails);
    return fails ? 1 : 0;
  }

  int checks = 0;
  int fails = 0;
  void expect(const char *what, uint64_t got, uint64_t exp) {
    checks++;
    if (got != exp) {
      fails++;
      printf("FAIL %-30s got %016llx exp %016llx\n", what,
             static_cast<unsigned long long>(got),
             static_cast<unsigned long long>(exp));
    }
  }

  const milan::tb::Model<Vgptp_plane_wrap> model;
  Vgptp_plane_wrap *dut = model.get();
  uint64_t cyc = 0;
  std::vector<std::vector<uint8_t>> txf;
  std::vector<uint64_t> txns;
  std::vector<uint8_t> cur;
  bool in_tx = false;
  bool auto_txts = false;
  int auto_pend = -1;
  std::vector<uint64_t> steps_seen;
  std::vector<uint32_t> adj_seen;

  std::vector<StampReturn> stamp_returns;

  uint64_t phc() { return dut->phc_ns_o; }

  void tick() {
    if (auto_pend >= 0 && !dut->txts_valid_i) {
      size_t idx = static_cast<size_t>(auto_pend);
      uint64_t ns = phc() + 200;
      dut->txts_valid_i = 1;
      dut->txts_ns_i = ns;
      dut->txts_seq_i = idx < txf.size() ? seq_of(txf[idx]) : 0;
      dut->txts_type_i = idx < txf.size() ? type_of(txf[idx]) : 0;
      if (idx < txns.size()) txns[idx] = ns;
      stamp_returns.push_back({idx, static_cast<uint16_t>(dut->txts_seq_i),
                               static_cast<uint8_t>(dut->txts_type_i), true});
      auto_pend = -1;
    }
    dut->clk_i = 0; dut->eval();
    //! The transfer is the pair presented immediately before the active edge.
    //! Dropping valid unconditionally after the edge, as this harness did
    //! while the engine had no ready, silently discards a result the engine
    //! refused because it still owed one (FPGA-gPTP #31).
    const bool txts_taken = dut->txts_valid_i && dut->txts_ready_o;
    dut->clk_i = 1; dut->eval();
    if (dut->tap_adj_we_o) adj_seen.push_back(dut->tap_adj_o);
    if (dut->tap_step_we_o) steps_seen.push_back(dut->tap_step_o);
    if (dut->tx_valid_o) {
      if (dut->tx_sof_o) { cur.clear(); in_tx = true; }
      if (in_tx) cur.push_back(dut->tx_data_o);
      if (dut->tx_eof_o && in_tx) {
        txf.push_back(cur);
        txns.push_back(0);
        if (auto_txts) auto_pend = static_cast<int>(txf.size()) - 1;
        in_tx = false;
      }
    }
    if (txts_taken) dut->txts_valid_i = 0;
    cyc++;
  }

  void run(uint64_t n) { while (n--) tick(); }

  void send_frame(const std::vector<uint8_t> &bytes, uint64_t rx_ts) {
    dut->rx_ts_i = rx_ts;
    dut->rx_step_cnt_i = dut->phc_step_cnt_o;
    for (size_t i = 0; i < bytes.size(); i++) {
      dut->rx_valid_i = 1;
      dut->rx_data_i = bytes[i];
      dut->rx_sof_i = (i == 0);
      dut->rx_eof_i = (i + 1 == bytes.size());
      dut->rx_err_i = 0;
      tick();
    }
    dut->rx_valid_i = 0; dut->rx_sof_i = 0; dut->rx_eof_i = 0;
  }

  //! Offer one result and HOLD the whole tuple until the engine takes it.
  //! tick() clears valid on the accepted beat, so the loop ends on the
  //! transfer and never on a cycle count.
  void txts_idx(size_t idx, uint64_t ns) {
    dut->txts_valid_i = 1;
    dut->txts_ns_i = ns;
    dut->txts_seq_i = idx < txf.size() ? seq_of(txf[idx]) : 0;
    dut->txts_type_i = idx < txf.size() ? type_of(txf[idx]) : 0;
    stamp_returns.push_back({idx, static_cast<uint16_t>(dut->txts_seq_i),
                             static_cast<uint8_t>(dut->txts_type_i), false});
    for (int guard = 0; guard < kTxtsAcceptTicks && dut->txts_valid_i; guard++)
      tick();
    if (dut->txts_valid_i) {
      printf("FAIL txts_idx %zu: engine never took the result\n", idx);
      fails++;
      dut->txts_valid_i = 0;
    }
    checks++;
  }

  // ---- auto peer: answers every Pdelay_Req the plane transmits --------------
  size_t pd_seen = 0;
  bool pd_on = false;
  bool pd_exact = false;       // phase 6: answer so that D is pd_target
  int64_t pd_target = 600;
  int pd_answers = 0;

  static uint64_t peer_ns(uint64_t ours) {
    return 5000000ull + ours + (ours >> 13);
  }

  void service_pdelay() {
    while (pd_seen < txf.size()) {
      size_t i = pd_seen;
      if ((txf[i].size() <= 14) || ((txf[i][14] & 0xF) != 0x2)) {
        pd_seen++;
        continue;
      }
      if (txns[i] == 0) return;
      pd_seen++;
      if (!pd_on) continue;
      uint16_t seq = static_cast<uint16_t>((txf[i][44] << 8) | txf[i][45]);
      uint64_t t1 = txns[i];
      uint64_t t2 = peer_ns(t1 + 300);
      uint64_t t3 = t2 + 20000;                    // D = ~600 ns
      uint64_t t4 = t1 + 21200;
      if (pd_exact) {
        // phase 6's peer: its clock is this one plus a constant, so the
        // neighborRateRatio window (t3 and t4) reads exactly 1 and the
        // residence alone sets the delay the plane computes
        t3 = t4 + 5000000ull;
        t2 = t3 - static_cast<uint64_t>(
                      static_cast<int64_t>(t4 - t1) - 2 * pd_target);
      }
      Frame f = ptp(0x3, seq, 0, 0x0200, 20);
      f.ts(t2); f.u64(OUR_CID); f.u16(1);
      send_frame(f.b, t4);
      run(400);
      Frame g = ptp(0xA, seq, 0, 0x0000, 20);
      g.ts(t3); g.u64(OUR_CID); g.u16(1);
      send_frame(g.b, t4 + 1000);
      run(400);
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

  size_t tx_seen = 0;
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

  void bring_the_plane_out_of_reset() {
    dut->rst_n = 0;
    dut->rx_valid_i = 0; dut->rx_sof_i = 0; dut->rx_eof_i = 0;
    dut->rx_err_i = 0; dut->rx_data_i = 0; dut->rx_ts_i = 0;
    dut->rx_step_cnt_i = 0;
    dut->tx_ready_i = 1;
    dut->txts_valid_i = 0; dut->txts_ns_i = 0; dut->txts_seq_i = 0;
    dut->txts_type_i = 0;
    //! every result this harness returns is a measurement, from one
    //! generation, and this bench has no admission mechanism to exercise:
    //! credit stays high so the three gated initiating legs keep their
    //! cadence and the sequences below are the pre-repair ones.
    dut->txts_ok_i = 1; dut->txts_gen_i = 1; dut->tx_credit_i = 1;
    for (int i = 0; i < 8; i++) tick();
    dut->rst_n = 1;
  }

  // ---- 1: boot -> Pdelay_Req; one exchange is not capable ---------------
  void prove_boot_exchange_is_not_yet_capable() {
    size_t req_idx = 0;
    std::vector<uint8_t> req = wait_tx(0x2, kBootPdelayReqTicks, &req_idx);
    expect("counter is ticking", phc() > 0, 1);
    expect("asCapable low at boot", dut->pub_flags_o & FL_ASCAP, 0);
    uint64_t t1 = phc() + 200;
    txts_idx(req_idx, t1);
    run(2000);
    {
      uint16_t req_seq = seq_of(req);
      uint64_t t2 = peer_ns(t1 + 300);
      uint64_t t3 = t2 + 20000;
      uint64_t t4 = t1 + 21200;
      Frame f = ptp(0x3, req_seq, 0, 0x0200, 20);
      f.ts(t2); f.u64(OUR_CID); f.u16(1);
      send_frame(f.b, t4);
      run(4000);
      Frame g = ptp(0xA, req_seq, 0, 0x0000, 20);
      g.ts(t3); g.u64(OUR_CID); g.u16(1);
      send_frame(g.b, t4 + 1000);
      run(6000);
    }
    expect("pdelay measured", dut->pub_pdelay_ns_o, 600);
    expect("one exchange not capable", dut->pub_flags_o & FL_ASCAP, 0);
  }

  // ---- 2: the live peer raises asCapable at the second exchange ---------
  void prove_second_exchange_raises_ascapable() {
    auto_txts = true;
    pd_seen = txf.size();
    pd_on = true;
    expect("second exchange -> capable",
           wait_flags(FL_ASCAP, FL_ASCAP, kAsCapableTicks), 1);
  }

  // ---- 3: better announce -> adopt; the publish bank is the contract ----
  void prove_better_announce_is_adopted() {
    {
      Frame f = ptp(0xB, 10, 0, 0x0008, 30);
      for (int i = 0; i < 10; i++) f.u8(0);
      f.u16(0xFFC4); f.u8(0);
      f.u8(100); f.u32(OUR_CQ); f.u8(248);
      f.u64(GMID);
      f.u16(0); f.u8(0xA0);
      send_frame(f.b, phc() + 150);
      run_svc(6000);
    }
    expect("adopted", dut->pub_flags_o & 3, FL_PRESENT);
    expect("pub gm id", dut->pub_gm_id_o, GMID);
  }

  // ---- 4: closed loop -- the engine steers the REAL counter -------------
  // master: independent of the steered counter, +100 ppm in counter
  // time (8 ns + 8/10000 per bench cycle), starting 1 ms ahead
  void prove_closed_loop_steers_the_real_counter() {
    size_t steps_before = steps_seen.size();
    uint64_t mst_base =
        phc() + 1000000ull - cyc * 8ull - cyc / 1250ull;
    uint16_t sq = 0x0300;
    uint64_t c_lock = 0;                         // window for rate check
    uint64_t m_lock = 0;
    for (int k = 0; k < 24; k++) {
      if ((k % 8) == 0) {                        // keep the GM elected
        Frame a = ptp(0xB, static_cast<uint16_t>(20 + k), 0, 0x0008, 30);
        for (int i = 0; i < 10; i++) a.u8(0);
        a.u16(0xFFC4); a.u8(0);
        a.u8(100); a.u32(OUR_CQ); a.u8(248);
        a.u64(GMID);
        a.u16(0); a.u8(0xA0);
        send_frame(a.b, phc() + 150);
        run(4000);
      }
      run_svc(kSyncIntervalTicks);               // one sync interval
      if (k == 20) {
        c_lock = phc();
        m_lock = mst_base + cyc * 8ull + cyc / 1250ull;
      }
      uint64_t origin = mst_base + cyc * 8ull + cyc / 1250ull;
      uint64_t local_rx = phc() + 150;
      Frame f = ptp(0x0, sq, 0, 0x0208, 10);
      f.ts(0);
      send_frame(f.b, local_rx);
      run(1000);
      Frame g = follow_up(sq, origin);
      send_frame(g.b, local_rx + 500);
      run(4000);
      sq++;
    }
    expect("one adjtime re-base", steps_seen.size(), steps_before + 1);
    // a bench that fails must REPORT, not crash: an empty vector here
    // means the servo never stepped, which is exactly the interesting
    // failure, and .back() on it takes the rest of the run with it
    int64_t step =
        steps_seen.empty() ? 0 : static_cast<int64_t>(steps_seen.back());
    expect("re-base near +1 ms",
           !steps_seen.empty() && step > kRebaseMinNs && step < kRebaseMaxNs,
           1);
    int32_t final_off = static_cast<int32_t>(dut->pub_offset_o);
    expect("measured offset locked",
           final_off > -kOffsetLockNs && final_off < kOffsetLockNs, 1);
    // +100 ppm of 8 ns/tick = 0.0008 ns/tick = 13,421 Q8.24 units
    int32_t final_adj =
        adj_seen.empty() ? 0 : static_cast<int32_t>(adj_seen.back());
    expect("addend at the +100 ppm ideal",
           !adj_seen.empty() && final_adj > kAddendMinQ824 &&
               final_adj < kAddendMaxQ824,
           1);
    // the REAL proof: the counter's advance tracks the master's
    uint64_t c_now = phc();
    uint64_t m_now = mst_base + cyc * 8ull + cyc / 1250ull;
    int64_t rate_err = static_cast<int64_t>(c_now - c_lock) -
                       static_cast<int64_t>(m_now - m_lock);
    expect("counter tracks the master",
           rate_err > -kRateTrackNs && rate_err < kRateTrackNs, 1);
    expect("sync-ok held through lock",
           dut->pub_flags_o & FL_SYNCOK, FL_SYNCOK);
  }

  // ---- 5: as master, the live counter rides the Follow_Up ---------------
  // announce silence rides out the receipt timeout (pdelay keeps
  // asCapable alive) and the plane becomes grandmaster. A two-step Sync's
  // ten octets after the header are RESERVED and transmitted as zero
  // (802.1AS-2011 Table 11-8, since FPGA-gPTP #10); the real time rides
  // the paired Follow_Up's preciseOriginTimestamp (11.4.4.2.1), which is
  // what this phase checks. Donor #47 removed the ENGINE's unread
  // free-running PHC input; the Follow_Up origin comes from the event-specific
  // TX timestamp this bench drives at :119-122. The SLICE's counter wire is a
  // different signal and remains covered by tb/verilator/gptp_shadow through
  // its ingress-capture and boundary-stamper consumers (milan-fpga #211).
  void prove_grandmaster_follow_up_rides_the_real_counter() {
    expect("quiet ride to grandmaster",
           wait_flags(FL_AMGM, FL_AMGM, kGrandmasterTicks), 1);
    const size_t gm_first = txf.size();
    tx_seen = txf.size();
    std::vector<uint8_t> sy = wait_tx(0x0, kTxWaitTicks);
    expect("sync long enough to parse", sy.size() >= 58, 1);
    if (sy.size() >= 58) {
      uint64_t body = fld48(sy, 48) * 1000000000ull + fld32(sy, 54);
      expect("two-step Sync reserved body is zero (Table 11-8)", body, 0ull);
    }
    std::vector<uint8_t> fu = wait_tx(0x8, kTxWaitTicks);
    expect("follow_up long enough to parse", fu.size() >= 90, 1);
    if (fu.size() >= 90) {
      uint64_t origin = fld48(fu, 48) * 1000000000ull + fld32(fu, 54);
      uint64_t now = phc();
      int64_t d = static_cast<int64_t>(now - origin);
      expect("follow_up origin is the real counter",
             d >= 0 && d < 300000, 1);
    }
    prove_the_grandmaster_announces_this_image_clock_quality(gm_first);
  }

  //! #843: as grandmaster the plane's Announce carries its own clockQuality
  //! in grandmasterClockQuality, message offset 48 (IEEE 802.1AS-2011
  //! 10.5.3.2.3, Table 10-7), frame octets 62..65.
  void prove_the_grandmaster_announces_this_image_clock_quality(
      size_t first) {
    const size_t resume = tx_seen;
    tx_seen = first;
    std::vector<uint8_t> an = wait_tx(0xB, kGrandmasterTicks);
    if (tx_seen < resume) tx_seen = resume;
    expect("grandmaster Announce long enough to parse", an.size() >= 66, 1);
    if (an.size() < 66) return;
    const uint32_t cq = (static_cast<uint32_t>(an[62]) << 24)
                      | (static_cast<uint32_t>(an[63]) << 16)
                      | (static_cast<uint32_t>(an[64]) << 8) | an[65];
    expect("grandmaster Announce carries this image's clockQuality", cq,
           OUR_CQ);
  }

  // ---- 6: the link delay verdict (FPGA-gPTP #120) -----------------------
  // A computed delay from -150 ns to +800 ns is a good exchange. Milan v1.2
  // 4.2.6.2.7 requires -80 to 0 ns to keep asCapable, and the lower bound
  // leaves 70 ns of margin; 802.1AS-2011 11.2.2 b) and Figure 11-8 clear
  // asCapable when the delay EXCEEDS neighborPropDelayThresh. A good delay
  // enters the Sync path signed (802.1AS-2011 11.2.13.2.1 f)). A bad exchange
  // clears asCapable at once, its Follow_Up is not used, and two good
  // exchanges requalify the port. Every delay is published floored at -800 ns
  // (FPGA-gPTP #109). This wrapper has no public bank, so the engine's signed
  // word is what is graded here; the parent's clamp to 0 is graded by
  // gptp_shadow and milan_dp.

  //! The delay the Sync path uses for a computed delay `d`.
  static int64_t used_delay(int64_t d) {
    return d < -kDelayThreshNs ? -kDelayThreshNs : d;
  }

  //! One graded Sync/Follow_Up pair from GMID and what it did to the PHC.
  struct PairResult { bool used; bool stepped; int32_t offset; };
  uint16_t ld_seq = 0x0900;

  //! One pair built so that a plane subtracting `link` measures `offset`.
  PairResult delay_pair(int64_t link, int64_t offset) {
    const size_t steps_before = steps_seen.size();
    const size_t addends_before = adj_seen.size();
    const uint64_t local_rx = phc() + 150;
    const uint64_t origin = local_rx - static_cast<uint64_t>(link + offset);
    const uint16_t seq = ld_seq++;
    Frame f = ptp(0x0, seq, 0, 0x0208, 10);
    f.ts(0);
    send_frame(f.b, local_rx);
    run(1000);
    send_frame(follow_up(seq, origin).b, local_rx + 500);
    run(4000);
    return {adj_seen.size() == addends_before + 1,
            steps_seen.size() != steps_before,
            static_cast<int32_t>(dut->pub_offset_o)};
  }

  void announce_gmid() {
    Frame a = ptp(0xB, ld_seq++, 0, 0x0008, 30);
    for (int i = 0; i < 10; i++) a.u8(0);
    a.u16(0xFFC4); a.u8(0);
    a.u8(100); a.u32(OUR_CQ); a.u8(248);
    a.u64(GMID);
    a.u16(0); a.u8(0xA0);
    send_frame(a.b, phc() + 150);
    run(4000);
  }

  bool slave_of_gmid() {
    const uint32_t mask = FL_ASCAP | FL_AMGM | FL_PRESENT;
    return (dut->pub_flags_o & mask) == (FL_ASCAP | FL_PRESENT) &&
           dut->pub_gm_id_o == GMID;
  }

  //! Keep GMID's Announce and Sync flowing until the peer has answered
  //! `answers` requests and the plane has read the last of them. The pairs
  //! follow the delay the plane should be using, which is `link`.
  bool ride_to_answer(int answers, int64_t link) {
    for (int k = 0; k < kExchangeIntervals && pd_answers < answers; k++) {
      if (k % 8 == 0) announce_gmid();
      run_svc(kSyncIntervalTicks);
      if (pd_answers < answers) delay_pair(used_delay(link), kBackgroundOffsetNs);
    }
    run(6000);
    return pd_answers >= answers;
  }

  //! A capable slave whose last two exchanges measured an ordinary 600 ns,
  //! from wherever the previous trial left the port.
  bool ready_for_a_trial() {
    const int64_t link = 600;
    pd_target = link;
    bool answered = ride_to_answer(pd_answers + 2, link);
    for (int k = 0; k < 2 * kExchangeIntervals && !slave_of_gmid(); k++) {
      announce_gmid();
      run_svc(kSyncIntervalTicks);
      delay_pair(link, kBackgroundOffsetNs);
    }
    for (int k = 0; k < 4; k++) {
      run_svc(kSyncIntervalTicks);
      delay_pair(link, kBackgroundOffsetNs);
    }
    return answered && slave_of_gmid();
  }

  //! One exchange that computes exactly `d`, and the pair after it.
  //! `link` is the delay the exchange before it left the Sync path using.
  void trial(const char *name, int64_t link, int64_t d, bool kept) {
    const std::string tag = std::string("link delay ") + name + ": ";
    const auto check = [&](const char *what, uint64_t got, uint64_t exp) {
      expect((tag + what).c_str(), got, exp);
    };
    check("runs from a capable slave", slave_of_gmid() ? 1 : 0, 1);
    pd_target = d;
    check("the exchange is answered",
          ride_to_answer(pd_answers + 1, link) ? 1 : 0, 1);
    check(kept ? "asCapable kept" : "asCapable clears",
          dut->pub_flags_o & FL_ASCAP, kept ? FL_ASCAP : 0);
    check("the engine publishes the used delay", dut->pub_pdelay_ns_o,
          static_cast<uint32_t>(used_delay(d)));
    const PairResult r = delay_pair(used_delay(d), 0);
    check(kept ? "the next Follow_Up is used" : "the next Follow_Up is not used",
          r.used ? 1 : 0, kept ? 1 : 0);
    if (kept) {
      check("its offset uses the delay exactly",
            static_cast<uint32_t>(r.offset), 0);
      check("the grandmaster stays elected", slave_of_gmid() ? 1 : 0, 1);
    }
    check("no PHC step", r.stepped ? 1 : 0, 0);
  }

  void prove_the_link_delay_verdict() {
    pd_exact = true;
    expect("link delay: ordinary exchanges leave a capable slave",
           ready_for_a_trial() ? 1 : 0, 1);
    int64_t link = 600;
    for (const int64_t d : {int64_t{-3}, int64_t{-80}, int64_t{-81},
                            -kDelayLowerNs}) {
      trial(std::to_string(d).c_str(), link, d, true);
      link = d;
    }
    //! each bad exchange is graded from a requalified port
    for (const int64_t d : {-kDelayLowerNs - 1, int64_t{-263},
                            -kDelayThreshNs, -kDelayThreshNs - 1,
                            int64_t{-5000000}}) {
      const std::string name = std::to_string(d);
      trial(name.c_str(), link, d, false);
      expect(("link delay: ordinary exchanges requalify after " + name)
                 .c_str(),
             ready_for_a_trial() ? 1 : 0, 1);
      link = 600;
    }
    trial("800", link, kDelayThreshNs, true);
    trial("801", kDelayThreshNs, kDelayThreshNs + 1, false);
    expect("link delay: ordinary exchanges requalify after 801",
           ready_for_a_trial() ? 1 : 0, 1);
  }

  // The existing behavior checks above make a bad tag operationally red:
  // a wrong Pdelay_Req tag prevents the second exchange, and a wrong Sync
  // tag prevents its Follow_Up. Grade the harness independently too, so a
  // future constant or stale tag is named rather than surfacing only as a
  // downstream timeout.
  void grade_every_stamp_return_tag() {
    int tag_wrong = 0;
    int auto_count = 0;
    bool saw_nonzero_pdreq = false;
    bool saw_sync = false;
    for (const StampReturn &r : stamp_returns) {
      if (r.frame_idx >= txf.size() || txf[r.frame_idx].size() <= 45) {
        tag_wrong++;
        continue;
      }
      const std::vector<uint8_t> &f = txf[r.frame_idx];
      if (r.seq != static_cast<uint16_t>((f[44] << 8) | f[45])) tag_wrong++;
      if (r.type != static_cast<uint8_t>(f[14] & 0xF)) tag_wrong++;
      if (!r.automatic) continue;
      auto_count++;
      if (r.type == 0x2 && r.seq != 0) saw_nonzero_pdreq = true;
      if (r.type == 0x0) saw_sync = true;
    }
    expect("every return carries its selected frame's two tags", tag_wrong, 0);
    expect("automatic timestamp return path exercised", auto_count > 0, 1);
    expect("auto return covers a nonzero Pdelay sequence", saw_nonzero_pdreq, 1);
    expect("auto return covers Sync messageType", saw_sync, 1);
  }
};

}  // namespace

int main(int argc, char **argv) {
  Verilated::commandArgs(argc, argv);
  GptpPlaneHarness harness;
  return Verilated::commandArgsPlusMatch("link-delay-only")[0] != '\0'
             ? harness.execute_link_delay_only()
             : harness.execute();
}
