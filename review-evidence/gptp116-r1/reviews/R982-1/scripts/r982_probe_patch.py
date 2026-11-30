#!/usr/bin/env python3
"""r982_probe_patch.py <sim_main.cpp>: reviewer-owned scratch patch of the engine harness.

Independent probes for FPGA-gPTP #116 / PR #117 (round R982-1). Never committed; applied to an
exported copy of the tree only. The harness is unchanged unless a `+r982=<mode>` plusarg is given.
The model must be built with --public-flat-rw: the probes read the engine's own reservation
register (`ann_ctx_busy_r`) instead of inferring it from published outputs.

A monitor runs on every clock of a probe. It tracks the one Announce event that owns the frozen
context, from the clock its event is pushed to the clock its handler ends, and counts
  safety  clocks on which an owner exists while the reservation reads clear, and
  double  Announce events pushed while an earlier one still owns the context.

Modes that run in place of phase 8q (the plane is master):
  cut:LEN[:IDLE_AT:IDLE_N[:ERR_AT]]
        the better master's 90-octet Announce cut to LEN octets (LEN 90: whole), optionally with
        IDLE_N idle clocks before octet index IDLE_AT (-1: none) and rx_err on octet index ERR_AT.
        Prints the reservation on each of the 16 clocks after EOF, after 6000 more clocks, and
        whether the next whole Announce is adopted.
  zgap:LEN:KIND
        the cut copy, then with no idle clock: KIND 0 the whole Announce; KIND 1 a one-octet
        frame and then the whole Announce; KIND 2 a two-octet frame and then the whole Announce;
        KIND 3 a whole Pdelay_Req and then the whole Announce. Then a later whole Announce.
  lat   one whole better-master Announce with dispatch free: the number of clocks from its
        EOF until its handler ends and the reservation clears (the owner's exposure window).
        Then the same Announce again followed, IDLE clocks later, by a one-octet frame:
        lat:IDLE prints whether the reservation was still set 8 clocks after that frame.
  stress:SEED:FRAMES
        a seeded random stream of whole, cut and errored Announces, Pdelay_Reqs and one-octet
        frames at random gaps, with random transmit stalls that hold dispatch. Afterwards the
        line is quiet for 60000 clocks: the reservation must be clear, and a whole Announce
        must be adopted.
Mode that runs in place of the overload phase (a parent is adopted, dispatch can be stalled):
  runt:GAP:LEN
        dispatch stalled; an accepted Announce A owns the context; GAP idle clocks; a frame of
        LEN octets (0: none); then a chasing Announce B; then dispatch resumes. The design
        intent is: reservation still set after the short frame, B dropped by the engine, one
        commit carrying A's data. Phase 8q is skipped in this mode, because on main's RTL
        phase 8q itself leaves the context held for the rest of the run.
  qfull dispatch stalled and the four-entry event queue filled with Pdelay_Req events; then an
        Announce, whose event cannot be pushed: it must be one counted engine drop that leaves
        the reservation clear; after dispatch resumes, the next Announce must commit. Phase 8q
        is skipped in this mode as well.
"""
import sys
from pathlib import Path

p = Path(sys.argv[1])
s = p.read_text(encoding="utf-8")


def once(text: str, old: str, new: str) -> str:
    assert text.count(old) == 1, f"anchor appears {text.count(old)} times: {old!r}"
    return text.replace(old, new)


s = once(s, '#include "VKL_gptp_engine.h"\n',
         '#include "VKL_gptp_engine.h"\n#include "VKL_gptp_engine___024root.h"\n'
         '#include <string>\n')

# -- the monitor, on the low phase of every clock ---------------------------------------------
s = once(s, "    dut->clk_i = 0; dut->eval();\n    if (bool(dut->phc_slew_active_o) != slew_previous)",
         "    dut->clk_i = 0; dut->eval();\n    r982_monitor();\n"
         "    if (bool(dut->phc_slew_active_o) != slew_previous)")

# -- the hooks ---------------------------------------------------------------------------------
s = once(s, "    adopt_after_an_announce_cut_at_its_priority_word();\n",
         "    if (!r982_hook(false)) adopt_after_an_announce_cut_at_its_priority_word();\n")
s = once(s, "    hold_the_frozen_announce_context_under_overload();\n",
         "    r982_hook(true);\n    hold_the_frozen_announce_context_under_overload();\n")

PROBES = r'''
  // ======================= R982 review probes (scratch only) =======================
  bool r982_on = false;
  bool r982_owned = false;
  uint64_t r982_safety = 0, r982_first_safety = 0, r982_double = 0;
  uint64_t r982_pushes = 0, r982_dones = 0;

  bool r982_busy() { return dut->rootp->KL_gptp_engine__DOT__ann_ctx_busy_r; }

  //! Values of the current clock, before its rising edge.
  void r982_monitor() {
    if (!r982_on) return;
    auto *r = dut->rootp;
    if (r982_owned && !r->KL_gptp_engine__DOT__ann_ctx_busy_r) {
      if (!r982_safety) r982_first_safety = cyc;
      r982_safety++;
    }
    const bool ann_ev = r->KL_gptp_engine__DOT__pev_valid_w &&
                        r->KL_gptp_engine__DOT__pev_code_w == 3;   // EV_RX_ANNOUNCE_C
    if (r->KL_gptp_engine__DOT__ucpu_done_w &&
        r->KL_gptp_engine__DOT__disp_announce_r) {
      r982_dones++;
      r982_owned = false;
    }
    if (ann_ev && r->KL_gptp_engine__DOT__push_w) {
      r982_pushes++;
      if (r982_owned) r982_double++;
      r982_owned = true;
    }
  }

  void r982_send(const std::vector<uint8_t> &b, uint64_t ts, long idle_at = -1,
                 unsigned idle_n = 0, long err_at = -1) {
    dut->rx_ts_i = ts;
    for (size_t i = 0; i < b.size(); i++) {
      if (static_cast<long>(i) == idle_at) {
        dut->rx_valid_i = 0; dut->rx_sof_i = 0; dut->rx_eof_i = 0; dut->rx_err_i = 0;
        for (unsigned k = 0; k < idle_n; k++) tick();
      }
      dut->rx_valid_i = 1;
      dut->rx_data_i = b[i];
      dut->rx_sof_i = (i == 0);
      dut->rx_eof_i = (i + 1 == b.size());
      dut->rx_err_i = (static_cast<long>(i) == err_at);
      tick();
    }
    dut->rx_valid_i = 0; dut->rx_sof_i = 0; dut->rx_eof_i = 0; dut->rx_err_i = 0;
  }

  static constexpr uint64_t R982_GM = 0x00F9F9FFFE000001ull;

  Frame r982_pdreq(uint16_t seq) {
    Frame q = ptp(0x2, seq, 0, 0x0000, 20, PEER_CID);
    q.u64(0); q.u16(0); q.ts(0); q.b.resize(68);
    return q;
  }

  void r982_cut(size_t len, long idle_at, unsigned idle_n, long err_at) {
    Frame cut = announce_frame(70, 1, R982_GM, 0, R982_GM, {R982_GM});
    const size_t whole = cut.b.size();
    if (len < whole) cut.b.resize(len);
    const uint16_t d0 = dut->dbg_rx_drop_o;
    const uint64_t annq0 = dut->pub_annq_o;
    r982_send(cut.b, 9100000, idle_at, idle_n, err_at);
    char trace[17] = {0};
    for (int k = 0; k < 16; k++) { trace[k] = r982_busy() ? '1' : '0'; tick(); }
    run_svc(6000);
    const bool held = r982_busy();
    const unsigned pdrop = static_cast<uint16_t>(dut->dbg_rx_drop_o - d0);
    const bool nopub = dut->pub_annq_o == annq0;
    const uint16_t e1 = dut->dbg_ev_drop_o;
    send_announce(71, 1, R982_GM, 0, R982_GM, {R982_GM}, 9100000);
    const bool adopted = dut->pub_gm_id_o == R982_GM;
    send_announce(72, 250, R982_GM, 0, R982_GM, {R982_GM}, 9200000);
    const bool back = dut->pub_gm_id_o == OUR_CID;
    printf("R982 cut len %zu of %zu idle_at %ld x%u err_at %ld | busy[EOF+1..16] %s "
           "held_after_6000 %d parser_drops %u no_publish %d | next adopted %d "
           "engine_drops %u master_again %d | safety %llu double %llu\n",
           len, whole, idle_at, idle_n, err_at, trace, held, pdrop, nopub, adopted,
           static_cast<unsigned>(static_cast<uint16_t>(dut->dbg_ev_drop_o - e1)), back,
           static_cast<unsigned long long>(r982_safety),
           static_cast<unsigned long long>(r982_double));
  }

  void r982_zgap(size_t len, int kind) {
    Frame cut = announce_frame(80, 1, R982_GM, 0, R982_GM, {R982_GM});
    cut.b.resize(len);
    const uint16_t e0 = dut->dbg_ev_drop_o;
    send_frame(cut.b, 9100000);
    if (kind == 1) send_frame({0x01}, 9100000);
    if (kind == 2) send_frame({0x01, 0x80}, 9100000);
    if (kind == 3) send_frame(r982_pdreq(0x6C6C).b, 9100000);
    send_announce(81, 1, R982_GM, 0, R982_GM, {R982_GM}, 9100000);
    const bool at_once = dut->pub_gm_id_o == R982_GM;
    const unsigned dropped = static_cast<uint16_t>(dut->dbg_ev_drop_o - e0);
    const bool held = r982_busy();
    if (at_once) send_announce(82, 250, R982_GM, 0, R982_GM, {R982_GM}, 9200000);
    send_announce(83, 1, R982_GM, 0, R982_GM, {R982_GM}, 9300000);
    const bool later = dut->pub_gm_id_o == R982_GM;
    send_announce(84, 250, R982_GM, 0, R982_GM, {R982_GM}, 9400000);
    printf("R982 zgap len %zu kind %d | back-to-back adopted %d engine_drops %u "
           "held_after %d | later adopted %d master_again %d | safety %llu double %llu\n",
           len, kind, at_once, dropped, held, later, dut->pub_gm_id_o == OUR_CID,
           static_cast<unsigned long long>(r982_safety),
           static_cast<unsigned long long>(r982_double));
  }

  void r982_lat(unsigned idle) {
    send_frame(announce_frame(90, 1, R982_GM, 0, R982_GM, {R982_GM}).b, 9100000);
    unsigned held = 0;
    while (r982_busy() && held < 200000) { tick(); held++; }
    run_svc(6000);
    send_frame(announce_frame(91, 250, R982_GM, 0, R982_GM, {R982_GM}).b, 9200000);
    run(idle);
    send_frame({0x01}, 9200000);
    run(8);
    const bool still = r982_busy();
    const bool owned = r982_owned;
    run_svc(6000);
    printf("R982 lat | reservation held %u clocks after the EOF of an accepted Announce "
           "(dispatch free) | one-octet frame %u idle clocks after the next EOF: "
           "reservation %d while its handler is pending %d | safety %llu\n",
           held, idle, still, owned, static_cast<unsigned long long>(r982_safety));
  }

  uint64_t r982_rng = 0;
  uint32_t r982_rand(uint32_t n) {
    r982_rng ^= r982_rng << 13; r982_rng ^= r982_rng >> 7; r982_rng ^= r982_rng << 17;
    return static_cast<uint32_t>((r982_rng >> 11) % n);
  }

  void r982_stress(uint64_t seed, unsigned frames) {
    r982_rng = seed * 0x9E3779B97F4A7C15ull + 0x1234567ull;
    static const unsigned GAPS[] = {0, 0, 0, 1, 1, 2, 2, 3, 4, 5, 6, 8, 20, 200, 2000, 7000};
    struct Rec { int kind; unsigned len; unsigned gap; long err; uint64_t at; };
    std::vector<Rec> hist;
    uint16_t seq = 0x100;
    unsigned stall_left = 0;
    const size_t whole = announce_frame(1, 1, R982_GM, 0, R982_GM, {R982_GM}).b.size();
    uint64_t reported = 0;
    for (unsigned f = 0; f < frames; f++) {
      if (stall_left == 0 && r982_rand(6) == 0) {
        dut->tx_ready_i = 0;
        stall_left = 1 + r982_rand(8);
      } else if (stall_left && --stall_left == 0) {
        dut->tx_ready_i = 1;
      }
      const int kind = static_cast<int>(r982_rand(8));
      Rec rec{kind, 0, 0, -1, cyc};
      std::vector<uint8_t> b;
      if (kind <= 1) {                       // whole Announce, better or degraded
        b = announce_frame(seq++, kind == 0 ? 1 : 250, R982_GM, 0, R982_GM, {R982_GM}).b;
      } else if (kind <= 3) {                // cut Announce
        b = announce_frame(seq++, 1, R982_GM, 0, R982_GM, {R982_GM}).b;
        const unsigned sel = r982_rand(4);
        const size_t len = sel == 0 ? 1 + r982_rand(3)
                         : sel <= 2 ? 60 + r982_rand(13)
                                    : 1 + r982_rand(static_cast<uint32_t>(whole - 1));
        b.resize(len);
      } else if (kind == 4) {                // Pdelay_Req, whole or cut
        b = r982_pdreq(seq++).b;
        if (r982_rand(3) == 0) b.resize(1 + r982_rand(67));
      } else if (kind <= 6) {                // one-octet frame
        b = {0x01};
      } else {                               // whole Announce with rx_err on one octet
        b = announce_frame(seq++, 1, R982_GM, 0, R982_GM, {R982_GM}).b;
        rec.err = static_cast<long>(r982_rand(static_cast<uint32_t>(b.size())));
      }
      rec.len = static_cast<unsigned>(b.size());
      rec.at = cyc;
      r982_send(b, phc() + 100, -1, 0, rec.err);
      rec.gap = GAPS[r982_rand(16)];
      hist.push_back(rec);
      run(rec.gap);
      if (r982_safety && !reported) {
        reported = 1;
        printf("R982 stress seed %llu first safety violation at cycle %llu; last frames:\n",
               static_cast<unsigned long long>(seed),
               static_cast<unsigned long long>(r982_first_safety));
        for (size_t k = hist.size() > 6 ? hist.size() - 6 : 0; k < hist.size(); k++)
          printf("R982   frame kind %d len %u err_at %ld sof_cycle %llu then %u idle clocks\n",
                 hist[k].kind, hist[k].len, hist[k].err,
                 static_cast<unsigned long long>(hist[k].at), hist[k].gap);
      }
    }
    dut->tx_ready_i = 1;
    run(60000);
    const bool held = r982_busy();
    send_announce(seq++, 250, R982_GM, 0, R982_GM, {R982_GM}, phc() + 100);
    const uint16_t e0 = dut->dbg_ev_drop_o;
    send_announce(seq++, 1, R982_GM, 0, R982_GM, {R982_GM}, phc() + 100);
    printf("R982 stress seed %llu frames %u | held_after_quiet %d final adopted %d "
           "final engine_drops %u | announce pushes %llu handler ends %llu | "
           "safety %llu double %llu\n",
           static_cast<unsigned long long>(seed), frames, held,
           dut->pub_gm_id_o == R982_GM,
           static_cast<unsigned>(static_cast<uint16_t>(dut->dbg_ev_drop_o - e0)),
           static_cast<unsigned long long>(r982_pushes),
           static_cast<unsigned long long>(r982_dones),
           static_cast<unsigned long long>(r982_safety),
           static_cast<unsigned long long>(r982_double));
  }

  void r982_runt(unsigned gap, unsigned len) {
    const uint64_t Q_A1 = 0x00E100FFFE000011ull, Q_A2 = 0x00E100FFFE000022ull;
    const std::vector<uint64_t> path_a = {GMID, Q_A1, Q_A2, PEER_CID};
    const uint16_t e0 = dut->dbg_ev_drop_o;
    dut->tx_ready_i = 0;
    send_frame(r982_pdreq(0x6A6A).b, phc() + 100);
    run(2000);                              // the response serializer now holds dispatch
    enqueue_announce(0x7A7A, 100, GMID, 3, PEER_CID, path_a, phc() + 200);   // owner A
    run(gap);
    if (len) send_frame(std::vector<uint8_t>(len, 0x01), phc() + 250);
    run(8);
    const bool busy_after_short = r982_busy();
    enqueue_announce(0x7A7B, 200, WORSE_GM, 1, WORSE_SRC, {WORSE_GM, PATH_B1},
                     phc() + 300);                                           // chaser B
    run(8);
    const unsigned drops_stalled = static_cast<uint16_t>(dut->dbg_ev_drop_o - e0);
    const size_t c0 = commit_snaps.size();
    dut->tx_ready_i = 1;
    run(30000);
    printf("R982 runt gap %u len %u | reservation after the short frame %d | "
           "engine_drops while stalled %u | commits %zu | pushes %llu ends %llu | "
           "safety %llu (first at cycle %llu) double %llu\n",
           gap, len, busy_after_short, drops_stalled, commit_snaps.size() - c0,
           static_cast<unsigned long long>(r982_pushes),
           static_cast<unsigned long long>(r982_dones),
           static_cast<unsigned long long>(r982_safety),
           static_cast<unsigned long long>(r982_first_safety),
           static_cast<unsigned long long>(r982_double));
    for (size_t k = c0; k < commit_snaps.size(); k++) {
      const PubSnap &q = commit_snaps[k];
      printf("R982   commit %zu gm %016llx parent %016llx count %u head %016llx "
             "tail1 %016llx tail2 %016llx\n", k - c0,
             static_cast<unsigned long long>(q.gm),
             static_cast<unsigned long long>(q.parent),
             static_cast<unsigned>(q.count),
             static_cast<unsigned long long>(q.head),
             static_cast<unsigned long long>(q.tail[0]),
             static_cast<unsigned long long>(q.tail[1]));
    }
    printf("R982   expected by design: reservation 1, engine_drops 1, commits 1 with gm "
           "%016llx parent %016llx count 5 head %016llx tail1 %016llx tail2 %016llx\n",
           static_cast<unsigned long long>(GMID),
           static_cast<unsigned long long>(PEER_CID),
           static_cast<unsigned long long>(GMID),
           static_cast<unsigned long long>(Q_A1),
           static_cast<unsigned long long>(Q_A2));
  }

  void r982_qfull() {
    const uint64_t Q_A1 = 0x00E100FFFE000011ull;
    dut->tx_ready_i = 0;
    send_frame(r982_pdreq(0x6A6A).b, phc() + 100);
    run(2000);                              // the response serializer now holds dispatch
    for (uint16_t k = 0; k < 6; k++) { send_frame(r982_pdreq(0x6B00 + k).b, phc() + 100); run(20); }
    const unsigned level = dut->rootp->KL_gptp_engine__DOT__evq_lvl_r;
    const uint16_t e0 = dut->dbg_ev_drop_o, d0 = dut->dbg_rx_drop_o;
    send_frame(announce_frame(0x7C7C, 100, GMID, 2, PEER_CID, {GMID, Q_A1, PEER_CID}).b,
               phc() + 200);
    char trace[13] = {0};
    for (int k = 0; k < 12; k++) { trace[k] = r982_busy() ? '1' : '0'; tick(); }
    const bool held = r982_busy();
    const unsigned edrop = static_cast<uint16_t>(dut->dbg_ev_drop_o - e0);
    const unsigned pdrop = static_cast<uint16_t>(dut->dbg_rx_drop_o - d0);
    dut->tx_ready_i = 1;
    run(60000);
    const size_t c0 = commit_snaps.size();
    const uint16_t e1 = dut->dbg_ev_drop_o;
    send_announce(0x7C7D, 100, GMID, 2, PEER_CID, {GMID, Q_A1, PEER_CID}, phc() + 300);
    printf("R982 qfull | queue level before the Announce %u | busy[EOF+1..12] %s held %d "
           "engine_drops %u parser_drops %u | after resume: next Announce commits %zu "
           "engine_drops %u tail1 ok %d | pushes %llu safety %llu double %llu\n",
           level, trace, held, edrop, pdrop, commit_snaps.size() - c0,
           static_cast<unsigned>(static_cast<uint16_t>(dut->dbg_ev_drop_o - e1)),
           pub_path_tail(0) == Q_A1,
           static_cast<unsigned long long>(r982_pushes),
           static_cast<unsigned long long>(r982_safety),
           static_cast<unsigned long long>(r982_double));
  }

  //! True when phase 8q must be skipped: a runt probe runs later, at the
  //! overload site, and on main's RTL phase 8q itself leaves the context held.
  bool r982_hook(bool overload_site) {
    const std::string arg = Verilated::commandArgsPlusMatch("r982=");
    if (arg.empty()) return false;
    std::vector<std::string> f;
    size_t at = arg.find('=') + 1;
    while (true) {
      const size_t c = arg.find(':', at);
      f.push_back(arg.substr(at, c == std::string::npos ? c : c - at));
      if (c == std::string::npos) break;
      at = c + 1;
    }
    auto num = [&](size_t k, long dflt) {
      return k < f.size() ? std::stol(f[k]) : dflt;
    };
    const bool is_runt = f[0] == "runt" || f[0] == "qfull";
    if (is_runt != overload_site) return is_runt;
    r982_on = true;
    if (f[0] == "cut")
      r982_cut(static_cast<size_t>(num(1, 67)), num(2, -1),
               static_cast<unsigned>(num(3, 0)), num(4, -1));
    else if (f[0] == "zgap")
      r982_zgap(static_cast<size_t>(num(1, 67)), static_cast<int>(num(2, 0)));
    else if (f[0] == "lat")
      r982_lat(static_cast<unsigned>(num(1, 10)));
    else if (f[0] == "stress")
      r982_stress(static_cast<uint64_t>(num(1, 1)), static_cast<unsigned>(num(2, 400)));
    else if (f[0] == "qfull")
      r982_qfull();
    else if (f[0] == "runt")
      r982_runt(static_cast<unsigned>(num(1, 3)), static_cast<unsigned>(num(2, 1)));
    else
      printf("R982 unknown mode %s\n", f[0].c_str());
    printf("R982 done\n");
    fflush(stdout);
    exit(0);
  }

'''
s = once(s, "  // ---- 8q: #116, an Announce cut at its priority word reserves nothing --\n",
         PROBES + "  // ---- 8q: #116, an Announce cut at its priority word reserves nothing --\n")
p.write_text(s, encoding="utf-8")
print("patched", p)
