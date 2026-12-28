// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// sim_aclk - the media-grid ALIGNMENT proof, at the TRUE clock ratio.
//
// WHY THIS IS ITS OWN BINARY. Every other milan_dp leg toggles clk_audio_i
// (and, since 2026-08-10, clk_tdm_i) 1:1 with axis_clk. That is fine for the
// 380-odd functional checks those legs run - none of them care about the audio
// clock's RATE - but it means the one property the media clock actually has to
// hold cannot be observed anywhere else in the tree:
//
//     the TDM word clock and the AAF packet grid must stay ALIGNED
//
// On the shipping board's divider plan the two grids differ by a compile-time
// constant, not a tolerance:
//
//   clk_audio = 100 MHz * 23/2 /37 * 34/43 = 100e6 * 391/1591
//             = 24,575,738.5292 Hz            (PLAN A, milan_soc.py:363)
//   clk_tdm   = clk_audio                     (milan_soc.py nulls audio_tdm_hz
//                                              at 24.576 MHz and binds
//                                              ClockSignal("audio"))
//   fsync     = clk_tdm / (2*8*32) = /512     = 47,999.4893 Hz
//   media_tick_p                              = 48,000.0000 Hz exactly
//                                              (KL_media_nco off axis_clk)
//   => -10.6393 ppm, one whole sample of slip every 1.9582 s
//
// 391/1591 is exact and reduced (23*34 / (2*37*43)), and BOTH clocks come off
// the same 100 MHz oscillator, so this is a pure divider-plan constant with no
// oscillator noise in it. That is exactly why an integer-ratio model is
// faithful rather than an approximation - there is nothing stochastic to miss.
//
// TWO PHASES since #74, one instrument:
//
//   [INTERNAL] since #629's D4 = A2-a (owner decision, 2026-10-01) the align
//   loop is engaged at INTERNAL too, whenever the TDM feed is live, so the
//   packet grid is held on the physical one in EVERY mode: the same period
//   instrument proves the grids ALIGNED at INTERNAL, with zero junction
//   slips. Until then INTERNAL free-ran by USER rule ("internal media clock
//   = free-run, slips accepted") and this phase measured the -10.64 ppm
//   drift; the owner's decision reverses that rule. The aligner left
//   disengaged at INTERNAL is the named mutant of tb/verilator/milan_dp_mclk,
//   the #629 root suite, whose INTERNAL phase it must fail.
//
//   [CRF] the STORED clock-source selection is poked to this shape's CRF
//   index (a documented public_flat_rw tap on the processor's dyn-state row;
//   the AECP command path INTO that row - SET_CLOCK_SOURCE -> store ->
//   clk_src_index_o -> the root resolve - is pinned end-to-end by sim_nxn's
//   AECP-FACE arms, so the poke sits one hop upstream of a proven chain), a
//   CRF stream locks the sink, and the SAME period instrument that proved
//   the drift now proves the grids ALIGNED: KL_media_grid_align holds the
//   packet grid on the physical one. The MMCM servo's status slice goes
//   non-zero under the CRF stimulus (the exact live slice, A_MCSRV_STAT
//   [31:16]), and the 1722-2016 4.4.4.3 mr machinery becomes reachable: a
//   received mr toggle on the followed stream flips OUR outgoing mr, and
//   stops doing so the moment the selection returns to INTERNAL (10.4.3's
//   own scoping).
//
// WHAT IT DOES NOT DO. It does not wait for a whole sample of slip
// (195,815,385 axis cycles); it measures RATES, which needs ~1e7 cycles for
// 0.1 ppm resolution. The silicon counterpart is AX7101 J11.8 (tdm_fsync_o)
// against J11.9 (media_lrclk_o) on a two-channel probe.
//
// THE PRESENTATION LAW (#632; it replaced #386's render setpoint), at the
// render presentation stage's output, on the same instrumented clock:
//
//   [RENDER-INT] listener 0 is bound over ACMP (the sim_main ladder: BIND_RX,
//   the harvested PROBE_TX, a played CONNECT_TX_RESPONSE) and fed 8-channel
//   class-A AAF PDUs at the physical grid's cadence (12500 + 52/391 axis
//   cycles at 100 MHz) with every sample naming its {pdu, event, channel}.
//   Every PDU carries its avtp_timestamp from a talker on the domain's
//   clock: the feed's first event is stamped 92 frames past the domain's
//   latest media event, every later one a period per event after it (IEEE
//   1722-2016 7.5), so the stamps sit on the domain's frame grid.
//   KL_render_queue reads frame n + 2 at domain event n (this shape's
//   out-lead), so the event it hands the render crossbar there is presented
//   at E_n + 2 Ps, E_n the domain's public instant tap. The law is asserted
//   PER EVENT: every event of every PDU handed over once, in order, at its
//   presentation time inside IEEE 1722-2016 10.8's +/-5 % of Ps; nothing
//   refused, no slip, the stream converged, and RENDER_STAT (0x8DC)
//   mirroring the stage's taps from reset through the queued lead to
//   convergence.
//
//   [RENDER-ARRIVE] at INTERNAL and again under CRF: the feed's cadence is
//   shifted three media ticks later, then three earlier. The #386 law's
//   fill moved with the arrival; the timestamps do not move, so neither does
//   any presentation.
//
//   [RENDER-STEP] at INTERNAL and again under CRF: a PHC adjtime of 65,536
//   ns through CLKV software (the plane is off in this leg, so PTP_CMD[1] IS
//   the step), the AAF talker's time moved with it (a gPTP step moves the
//   domain's instants and the talkers' timestamps together). The frame count
//   does not step and nothing re-centres: every event, queued before the step
//   or stamped after it, presented at its time, no slip, nothing refused.
//   [RENDER-SETTIME] the same for an absolute settime (the PHC to zero).
//
//   [RENDER-REFUSE] a PDU stamped ten frames in the past (late), one 200
//   frames ahead (beyond the 128-row queue) and one without tv over a stamp
//   the stream's frames hold (untimed), each between two of the running
//   stream's: each counted once in its counter, the late and the too-early
//   one in RENDER_STAT's refused field, none presented, the stream
//   undisturbed.
//
//   [RENDER-LIVE] the clock source is changed UNDER THE RUNNING STREAM, the
//   case a restarted feed never sees: the CRF selection, and the deselect
//   back to INTERNAL inside the mr phase. The domain's media events follow
//   the frame marker under both, so no presentation moves: no slip across
//   either change and every event at its time.
//
//   render_mutants.py rebuilds this leg against mutated copies of the stage
//   (each PDU placed by its arrival rather than its timestamp; the PDU
//   without tv placed by its stale stamp) and of the datapath (the out-lead
//   one frame long; a PHC step that flushes the stage; a source change that
//   does) and requires the named checks to FAIL by their own verdict.
//   --render-only and --live-only are the short legs it runs.

#include "../../common/verilator_harness.hpp"
#include "Vmilan_datapath.h"
#include "Vmilan_datapath___024root.h"
#include "verilated.h"

#include <algorithm>
#include <array>
#include <cstdio>
#include <cstdint>
#include <cmath>
#include <cstring>
#include <string>
#include <vector>

//! AXI4-Lite handshake guard: cycles a single beat may wait before the BFM
//! gives up rather than hanging the leg.
constexpr int kAxiGuardCycles = 2048;
//! The CRF cadence this leg feeds: 96 samples per PDU at 48 kHz is 2 ms, and
//! 2 ms of the 100 MHz axis clock is 200 000 cycles.
constexpr long kCrfPduPeriodCycles = 200000;
//! The AAF cadence: six events per class-A PDU at 48 kHz on the 100 MHz axis
//! clock is 12 500 cycles on the packet grid; on the physical grid the fsync
//! period is 512 x 1591/391 cycles, so six of them are 12 500 + 52/391.
constexpr long kAafPduPeriodCycles = 12500;
constexpr long kAafPhysFracNum = 52;
constexpr long kAafPhysFracDen = 391;
//! one media tick on the packet grid, in axis cycles (100 MHz / 48 kHz)
constexpr double kTickCycles = 100e6 / 48000.0;
//! the shipping listener stream: 8 wire channels, 6 events per PDU
#ifdef IN0_FMT_TB
constexpr int kAafChans = static_cast<int>((IN0_FMT_TB >> 22) & 0x3FF);   //! the shape's own input format (AAF: bits 31:22)
#else
constexpr int kAafChans = 8;
#endif
constexpr int kAafEvents = 6;
constexpr size_t kAafPayloadBytes = static_cast<size_t>(kAafChans) * kAafEvents * 4;
constexpr size_t kAafFrameBytes = 14 + 24 + kAafPayloadBytes;
//! THE PRESENTATION LAW's constants (#632), stated here as the law under
//! test, not read back from the DUT. The out-lead of this shape's one
//! interface, the 1x1 TDM8 lane, as milan_datapath derives it
//! (RENDER_LEAD_C, out_lead_frames): the read at domain event n is frame
//! n + 2.
constexpr int kRenderLeadFrames = 2;
//! a feed's first event is stamped this many frames past the domain's latest
//! media event: 1.917 ms, under Milan v1.2 4.4.2.1's 2.126 ms
constexpr long kPresLeadFrames = 92;
//! the stamps sit on the domain's own frame grid, so the band is IEEE
//! 1722-2016 10.8's +/-5 % of Ps
constexpr double kPresBandFrac = 0.05;
//! PDUs a window leaves ungraded at its end, not yet presented: the lead's
//! PDUs and two more
constexpr int kLawSkipTail = static_cast<int>(kPresLeadFrames / kAafEvents) + 2;
//! the PHC's reset increment at the 100 MHz model axis clock, ns per cycle
constexpr double kPhcNsPerAxis = 10.0;
//! a PHC adjtime of 65 536 ns
constexpr uint32_t kPhcStepNs = 0x00010000;
//! the refused PDUs' stamps: ten frames in the past at arrival, and 200
//! frames ahead, past the queue's 128 rows
constexpr double kLateFrames = 10.0;
constexpr double kEarlyFrames = 200.0;
//! The loopback-ring aim (#390, the banner inside the class): land the restart
//! burst this far after a media tick, and accept it inside the band.
constexpr double kRingAimPhase = 0.93;
constexpr long kRingAimCycles = static_cast<long>(kRingAimPhase * kTickCycles + 0.5);
constexpr long kRingAimBandLo = static_cast<long>(0.90 * kTickCycles);
constexpr long kRingAimBandHi = static_cast<long>(0.96 * kTickCycles);
//! one physical frame of the audio clock in half() calls: 512 audio cycles x
//! 2 edges x 1591/391 = 4166.7 half-steps
constexpr long kFrameHalfSteps = 4167;

// ---------------------------------------------------------------------- //
//  The fractional-N audio clock (exact 391/1591 - see the banner).        //
// ---------------------------------------------------------------------- //
constexpr long AUD_NUM = 391;
constexpr long AUD_DEN = 1591;

namespace {

//! The whole media-grid alignment leg: the model, the fractional-N audio
//! clock, the one period instrument, the CRF feeder and the counted verdicts
//! in one scope rather than at file scope (I.2).
class MediaGridAlignmentHarness {
 public:
    int run();
    bool render_csr_only = false;
    bool render_csr_absent = false;
    bool render_only = false;   //! --render-only: the mutation arm's short leg (the stage)
    bool live_only = false;     //! --live-only: the mutation arm's short leg (the datapath trigger)
    bool dac_only = false;      //! --dac-only: the DAC's delay (#1245), in a build that has the DAC

 private:
    Vmilan_datapath* dut = nullptr;
    long checks = 0;
    long fails = 0;

    void ck(const char* what, unsigned long got, unsigned long exp) {
        checks++;
        if (got != exp) { fails++; printf("  [FAIL] %-58s got=%lu exp=%lu\n", what, got, exp); }
        else            { printf("  [ok]   %-58s = %lu\n", what, got); }
    }

    // the fractional-N accumulator state for the audio clock above
    long acc = 0;
    int  aud = 0;
    long axis_cycle = 0;

    //! the TDM-junction slip inducers (#390): hold_steps freezes the audio
    //! clock for that many half-steps (one frame = one missing marker = one
    //! dup), boost_steps doubles its rate (two frames per tick = skips)
    long aud_hold_steps = 0;
    long aud_boost_steps = 0;
    void half() {
        if (aud_hold_steps > 0) {
            aud_hold_steps--;
        } else {
            acc += (aud_boost_steps > 0) ? 2 * AUD_NUM : AUD_NUM;
            if (aud_boost_steps > 0) aud_boost_steps--;
            if (acc >= AUD_DEN) { acc -= AUD_DEN; aud ^= 1; }
        }
        dut->clk_audio_i = aud;
        dut->clk_tdm_i   = aud;
    }

    // ---- the ONE period instrument, observing inside step() so that CSR    //
    //      traffic and frame injection (which step the clock themselves)     //
    //      can never lose an edge of either grid                             //
    long m_first = 0;
    long m_last = 0;
    long m_n = 0;
    long f_first = 0;
    long f_last = 0;
    long f_n = 0;
    int  f_prev = 0;

    void obs_reset() {
        m_first = m_last = f_first = f_last = -1; m_n = f_n = 0;
        f_prev = dut->tdm_fsync_o;
    }

    // ---- THE PRESENTATION INSTRUMENT (#632) ---------------------------- //
    //! The domain's media events are read off the datapath's public instant
    //! tap (dom_ns_w, a timestamp source, never an expected value): a change
    //! is an event. A PHC step the harness commands shows as one event spaced
    //! a period plus the step; the steps are summed, so FREE time (an instant
    //! less every step before it) runs unbroken across them. The talker's
    //! timeline is kept in free time and every PDU is stamped with its first
    //! event's free time plus the steps so far: a talker whose clock the
    //! network's step moved too.
    //!
    //! The frame period in PHC ns is the leg's own clock plan: 512 serial
    //! cycles of the audio clock, 1591/391 axis cycles each, at the PHC's
    //! reset increment. The domain events' spacing, measured live, is
    //! reported beside it.
    const double ps_phc = 512.0 * static_cast<double>(AUD_DEN) / static_cast<double>(AUD_NUM)
                        * kPhcNsPerAxis;
    uint64_t dom_ns_last = 0;              //! the latest event's instant
    long     dom_count = 0;                //! events seen
    long     dom_c0 = -1;                  //! the measured spacing's baseline
    uint64_t dom_ns0 = 0;
    double   ps_meas = 0.0;
    double   dom_steps_ns = 0.0;           //! the steps the instants took
    bool     step_pending = false;         //! a commanded step not yet seen

    //! the latest event's instant in free time. Signed: an instant taken a
    //! marker latency before a settime to zero reads below zero
    double e_free() const {
        return static_cast<double>(static_cast<int64_t>(dom_ns_last)) - dom_steps_ns;
    }

    void observe_domain() {
        const uint64_t dn = dut->rootp->milan_datapath__DOT__dom_ns_w;
        if (dn == dom_ns_last) return;
        const double gap = static_cast<double>(static_cast<int64_t>(dn - dom_ns_last));
        if (step_pending && dom_count > 0 && std::fabs(gap - ps_phc) > ps_phc / 4) {
            dom_steps_ns += gap - ps_phc;
            step_pending = false;
            dom_c0 = -1;
        }
        dom_ns_last = dn;
        ++dom_count;
        //! the measured spacing, over live (marker) events only
        if (!dut->rootp->milan_datapath__DOT__dom_live_w) { dom_c0 = -1; return; }
        if (dom_c0 < 0) { dom_c0 = dom_count; dom_ns0 = dn; return; }
        const long n = dom_count - dom_c0;
        if (n >= 64) ps_meas = static_cast<double>(dn - dom_ns0) / static_cast<double>(n);
    }

    //! THE TALKER: one timeline of events, never reset. A PDU is stamped with
    //! the timeline's next event, or a new timeline starts kPresLeadFrames
    //! past the domain's latest event when there is none, or when the next
    //! stamp has fallen under half that lead (a feed that stopped).
    bool   tk_anchored = false;
    long   tk_ev = 0;                      //! events stamped so far
    long   tk_anchor_ev = 0;
    double tk_anchor_free = 0.0;
    std::vector<double> ev_pt;             //! per event: its presentation time, free
    std::vector<int>    ev_shown;          //! ...times interface 0 was handed it
    std::vector<double> ev_err;            //! ...presented less presentation time, ns
    std::vector<long>   ev_at;             //! ...the order it was handed in
    std::vector<long>   ev_cycle;          //! ...the cycle it was handed over
    //! per PDU sequence: its first event, or -1 for a refused PDU
    std::vector<long>   seq_ev;
    std::array<long, 4096> id_seq{};       //! wire id -> the latest sequence carrying it

    double stamp_next_pdu() {
        const double floor_ns = e_free() + 0.5 * static_cast<double>(kPresLeadFrames) * ps_phc;
        double pt = tk_anchor_free + static_cast<double>(tk_ev - tk_anchor_ev) * ps_phc;
        if (!tk_anchored || pt < floor_ns) {
            tk_anchored = true;
            tk_anchor_ev = tk_ev;
            tk_anchor_free = e_free() + static_cast<double>(kPresLeadFrames) * ps_phc;
            pt = tk_anchor_free;
        }
        return pt;
    }

    //! a free time on the wire: the steps so far added, the low 32 bits
    uint32_t wire_ts(double free_ns) const {
        return static_cast<uint32_t>(static_cast<int64_t>(std::llround(free_ns + dom_steps_ns)));
    }

    //! what interface 0 was handed: every event of a read with a sample
    long     injected = 0;                 //! PDUs injected, stream and refused
    long     accepts = 0;                  //! the monitor's accept pulses
    long     pres_n = 0;                   //! events interface 0 was handed
    long     pres_unknown = 0;             //! ...naming no PDU this leg sent
    long     pres_refused = 0;             //! ...of a refused PDU
    uint32_t rq_first = 0;                 //! lane 0 of the read's first beat
    bool     rq_valid_q = false;

    void observe_render() {
        observe_domain();
        if (dut->rootp->milan_datapath__DOT__avtprx_accept_p) ++accepts;
        //! a read is its pairs' beats back to back; the first carries lane 0
        const bool v = (dut->rootp->milan_datapath__DOT__rq_tvalid_w & 1) != 0;
        if (v && !rq_valid_q) {
            const uint64_t d = dut->rootp->milan_datapath__DOT__rq_tdata_w;
            rq_first = (static_cast<uint32_t>(d & 0xFF) << 16) |
                       (static_cast<uint32_t>((d >> 8) & 0xFF) << 8) |
                       static_cast<uint32_t>((d >> 16) & 0xFF);
        }
        rq_valid_q = v;
        //! the stage's pulse: interface 0's read of stream 0 had a sample
        if (dut->rootp->milan_datapath__DOT__rq_pop_p_w & 1) present(rq_first);
    }

    //! the read at domain event n is frame n + K, presented at E_n + K Ps
    void present(uint32_t s0) {
        ++pres_n;
        const long seq = id_seq[static_cast<size_t>((s0 >> 12) & 0xFFF)];
        const long k = static_cast<long>((s0 >> 8) & 0xF);
        if (seq < 0 || seq >= static_cast<long>(seq_ev.size()) || k >= kAafEvents) {
            ++pres_unknown;
            return;
        }
        if (seq_ev[static_cast<size_t>(seq)] < 0) { ++pres_refused; return; }
        const size_t ev = static_cast<size_t>(seq_ev[static_cast<size_t>(seq)] + k);
        ++ev_shown[ev];
        ev_at[ev] = pres_n;
        ev_cycle[ev] = axis_cycle;
        ev_err[ev] = ev_pt[ev] - (e_free() + kRenderLeadFrames * ps_phc);
    }

    //! the stage's counters at one instant
    struct RqCounts {
        uint32_t late = 0;
        uint32_t early = 0;
        uint32_t untimed = 0;
        uint32_t slips = 0;
    };
    RqCounts rq_counts() const {
        const auto* root = dut->rootp;
        RqCounts c;
        c.late = root->milan_datapath__DOT__rq_late_w;
        c.early = root->milan_datapath__DOT__rq_early_w;
        c.untimed = root->milan_datapath__DOT__rq_untimed_w;
        c.slips = root->milan_datapath__DOT__rq_slips_w;
        return c;
    }

    //! THE PROBE SNIFFER (the sim_main ladder): the processor's listener
    //! launches a CONNECT_TX_COMMAND at the named talker and takes the
    //! stream_id from the ANSWER, so the probe's sequence_id is harvested
    //! off the egress and echoed back by the played talker.
    std::vector<uint8_t> sniff_fr;
    uint16_t probe_seq = 0;
    bool     probe_seen = false;

    void sniff_probe() {
        if (!(dut->m_axis_mac_tx_tvalid && dut->m_axis_mac_tx_tready)) return;
        for (int l = 0; l < 8; l++)
            if ((dut->m_axis_mac_tx_tkeep >> l) & 1)
                sniff_fr.push_back(static_cast<uint8_t>((dut->m_axis_mac_tx_tdata >> (8*l)) & 0xFF));
        if (!dut->m_axis_mac_tx_tlast) return;
        if (sniff_fr.size() >= 64 && sniff_fr[12] == 0x22 && sniff_fr[13] == 0xF0 &&
            sniff_fr[14] == 0xFC && (sniff_fr[15] & 0xF) == 0x0) {
            probe_seq  = static_cast<uint16_t>((sniff_fr[62] << 8) | sniff_fr[63]);
            probe_seen = true;
        }
        sniff_fr.clear();
    }

    void lo() { dut->axis_clk = 0; dut->gtx_clk = 0; half(); dut->eval(); }
    int drp_lat = 0;
    void hi() {
        dut->axis_clk = 1; dut->gtx_clk = 1; half(); dut->eval();
        axis_cycle++;
        observe_render();
        if (dac_only) observe_the_dac();
        sniff_probe();
        // minimal DRP responder: DRDY a few cycles after DEN, data 0. With
        // auto_repair off a VERIFY mismatch is informative-only and the servo
        // proceeds to ACQUIRE - the state this leg grades. The true ClkReg
        // contents live in tb/verilator/mmcm_servo's full MMCM model.
        dut->i_mmcm_drp_rdy = 0;
        if (drp_lat > 0 && --drp_lat == 0) dut->i_mmcm_drp_rdy = 1;
        if (dut->o_mmcm_drp_en) drp_lat = 3;
        dut->i_mmcm_drp_do = 0;
        if (dut->rootp->milan_datapath__DOT__media_tick_p) {
            if (m_first < 0) m_first = axis_cycle;
            m_last = axis_cycle; m_n++;
        }
        const int f = dut->tdm_fsync_o;
        if (f && !f_prev) {
            if (f_first < 0) f_first = axis_cycle;
            f_last = axis_cycle; f_n++;
        }
        f_prev = f;
        observe_the_loop_ring();
    }
    void step() { lo(); hi(); }

    // measured fsync-vs-media rate difference in ppm over the current window.
    // NEGATIVE = fsync slower. NAN-free by construction: callers gate on counts.
    double window_ppm() {
        const double t_media = double(m_last - m_first) / double(m_n - 1);
        const double t_fsync = double(f_last - f_first) / double(f_n - 1);
        return (t_media / t_fsync - 1.0) * 1e6;
    }

    // ---- AXI4-Lite BFM (the sim_main helper, on this leg's instrumented    //
    //      clock) ----
    void axi_write(uint16_t a, uint32_t d) {
        dut->s_axi_awaddr = a; dut->s_axi_awvalid = 1;
        dut->s_axi_wdata = d;  dut->s_axi_wstrb = 0xF; dut->s_axi_wvalid = 1;
        dut->s_axi_bready = 1;
        for (int g = 0; g < kAxiGuardCycles; g++) {
            lo(); bool acc_w = dut->s_axi_awready && dut->s_axi_wready; hi();
            if (acc_w) break;
        }
        dut->s_axi_awvalid = 0; dut->s_axi_wvalid = 0;
        for (int g = 0; g < kAxiGuardCycles; g++) { lo(); bool bv = dut->s_axi_bvalid; hi(); if (bv) break; }
        dut->s_axi_bready = 0;
    }
    uint32_t axi_read(uint16_t a) {
        dut->s_axi_araddr = a; dut->s_axi_arvalid = 1; dut->s_axi_rready = 1;
        for (int g = 0; g < kAxiGuardCycles; g++) { lo(); bool ar = dut->s_axi_arready; hi(); if (ar) break; }
        dut->s_axi_arvalid = 0;
        uint32_t d = 0;
        for (int g = 0; g < kAxiGuardCycles; g++) {
            lo(); bool rv = dut->s_axi_rvalid; if (rv) d = dut->s_axi_rdata; hi();
            if (rv) break;
        }
        dut->s_axi_rready = 0;
        return d;
    }

    //! #443: sample the independent taps on the CSR live-mux capture edge,
    //! one cycle after AR acceptance. The lead may change while R is stalled.
    //! RENDER_STAT (0x8DC): {refused [31:16], converged [9], idle [8],
    //! lead [7:0]}, refused the late and too-early PDUs, saturating.
    uint32_t render_tap_word() const {
        const auto* root = dut->rootp;
        const uint32_t refused = std::min<uint32_t>(
            0xFFFFu, static_cast<uint32_t>(root->milan_datapath__DOT__rq_late_w) +
                     static_cast<uint32_t>(root->milan_datapath__DOT__rq_early_w));
        return (refused << 16) |
               (uint32_t(root->milan_datapath__DOT__rq_converged_w & 1) << 9) |
               (uint32_t(root->milan_datapath__DOT__rq_idle_w & 1) << 8) |
               (root->milan_datapath__DOT__rq_lead_w & 0xFF);
    }

    uint32_t check_render_csr(const char* phase) {
        dut->s_axi_araddr = 0x8DC;
        dut->s_axi_arvalid = 1;
        dut->s_axi_rready = 0;
        bool accepted = false;
        for (int g = 0; g < kAxiGuardCycles && !accepted; ++g) {
            lo(); accepted = dut->s_axi_arready; hi();
        }
        dut->s_axi_arvalid = 0;
        ck("RENDER-CSR: AR handshake", accepted, true);
        lo();
        const uint32_t expected = render_tap_word();
        hi();
        bool responded = false;
        uint32_t word = 0;
        for (int g = 0; g < kAxiGuardCycles && !responded; ++g) {
            lo(); responded = dut->s_axi_rvalid;
            if (responded) word = dut->s_axi_rdata;
            hi();
        }
        ck("RENDER-CSR: R response", responded, true);
        ck("RENDER-CSR: OKAY response", dut->s_axi_rresp, 0);
        char label[128];
        snprintf(label, sizeof label, "RENDER-CSR: %s mirrors taps", phase);
        ck(label, word, expected);
        for (int g = 0; g < 32; ++g) step();
        ck("RENDER-CSR: RVALID held under backpressure", dut->s_axi_rvalid, 1);
        ck("RENDER-CSR: sampled word held under backpressure", dut->s_axi_rdata, word);
        dut->s_axi_rready = 1;
        step();
        dut->s_axi_rready = 0;
        return word;
    }

    void check_render_csr_selection() {
        axi_write(0x800, 0x100);
        ck("RENDER-CSR: talker selection reads zero", axi_read(0x8DC), 0);
        axi_write(0x800, 0x300);
        ck("RENDER-CSR: bit 9 preserves talker rejection", axi_read(0x8DC), 0);
        axi_write(0x800, 1);
        ck("RENDER-CSR: out-of-range listener reads zero", axi_read(0x8DC), 0);
        axi_write(0x800, 0x200);
        check_render_csr("bit 9 with listener 0");
        axi_write(0x800, 0);
        axi_write(0x8DC, 0xFFFFFFFF);
        check_render_csr("write ignored");
    }

    int prove_render_csr_absent() {
        ck("RENDER-CSR-ABSENT: reset structural zero", check_render_csr("absent reset"), 0);
        bind_listener_zero_over_acmp();
        start_aaf_feed(0);
        run_fed(100000);
        ck("RENDER-CSR-ABSENT: ingress accepted media", accepts > 3, true);
        ck("RENDER-CSR-ABSENT: active ingress structural zero", check_render_csr("absent active"), 0);
        check_render_csr_selection();
        aaf_on = false;
        return report();
    }

    // ---- one frame into the MAC ingress (little byte lane, as everywhere) --
    void inject(const uint8_t* f, size_t len) {
        std::vector<uint64_t> beats;
        for (size_t bt = 0; bt < (len + 7) / 8; bt++) {
            uint64_t v = 0;
            for (int j = 0; j < 8; j++)
                if (bt*8 + j < len) v |= static_cast<uint64_t>(f[bt*8+j]) << (8*j);
            beats.push_back(v);
        }
        size_t idx = 0;
        for (int c = 0; c < 1500 && idx < beats.size() + 8; c++) {
            if (idx < beats.size()) {
                dut->s_axis_mac_rx_tdata  = beats[idx];
                dut->s_axis_mac_rx_tkeep  = 0xFF;
                dut->s_axis_mac_rx_tvalid = 1;
                dut->s_axis_mac_rx_tlast  = (idx == beats.size()-1);
            } else {
                dut->s_axis_mac_rx_tvalid = 0; dut->s_axis_mac_rx_tlast = 0;
            }
            lo();
            bool in_acc = dut->s_axis_mac_rx_tvalid && dut->s_axis_mac_rx_tready;
            hi();
            if (in_acc || idx >= beats.size()) idx++;
        }
        dut->s_axis_mac_rx_tvalid = 0; dut->s_axis_mac_rx_tlast = 0;
    }

    // ---- the CRF stream into the provisioned sink (sim_main's [CRF] frame,  //
    //      500 PDU/s: 96 samples = 2 ms per PDU, timestamps at the NOMINAL    //
    //      rate so the servo reads clk_audio's honest deviation) ----
    uint64_t crf_ts  = 1000000000ULL;
    uint8_t  crf_seq = 0;
    long     next_pdu_at = 0;
    int      crf_mr = 0;

    void send_crf() {
        uint8_t f[64]; memset(f, 0, sizeof f);
        const uint8_t dmac[6] = {
            0x91,0xE0,0xF0,0x00,0x2A,0x03};
        memcpy(f, dmac, 6);
        const uint8_t src[6] = {
            0x02,0x00,0x00,0x00,0x00,0x02};
        memcpy(f+6, src, 6);
        f[12]=0x22; f[13]=0xF0;
        f[14]=0x04;                               // CRF subtype
        f[15]=static_cast<uint8_t>(0x80 | (crf_mr ? 0x08 : 0x00));
        f[16]=crf_seq++;
        f[17]=0x01;                               // CRF_AUDIO_SAMPLE
        const uint8_t sid[8] = {
            0x02,0x00,0x00,0x00,0x00,0x02,0x00,0x01};
        memcpy(f+18, sid, 8);
        f[26]=0x00; f[27]=0x00; f[28]=0xBB; f[29]=0x80;   // pull0|48000
        f[30]=0x00; f[31]=0x08;                   // crf_data_length 8
        f[32]=0x00; f[33]=96;                     // timestamp_interval
        for (int i = 0; i < 8; i++) f[34+i] = static_cast<uint8_t>(crf_ts >> (8*(7-i)));
        crf_ts += 2000000ULL;
        inject(f, 64);
    }

    // ---- the AAF stream into the bound listener: 8 channels x 6 events, --
    //      every sample = {pdu[11:0], event[3:0], channel[7:0]} in S32BE,  --
    //      every PDU stamped by the talker above                           --
    bool    aaf_on = false;
    long    aaf_next_at = 0;
    long    aaf_frac_acc = 0;
    long    aaf_frac_num = 0;           //! 0 on the packet grid, 52 on the physical one
    uint8_t aaf_wire_seq = 0;           //! the AVTP sequence_num byte
    long    aaf_seq = 0;                //! the next injection sequence (its wire id is the low 12 bits)

    void inject_aaf(uint32_t ts, bool tv) {
        const int aaf_pdu = static_cast<int>(aaf_seq & 0xFFF);
        uint8_t f[kAafFrameBytes]; memset(f, 0, sizeof f);
        const uint8_t dmac[6] = {
            0x91,0xE0,0xF0,0x00,0x2A,0x02};
        memcpy(f, dmac, 6);
        const uint8_t src[6] = {
            0x02,0x00,0x00,0x00,0x00,0x02};
        memcpy(f+6, src, 6);
        f[12]=0x22; f[13]=0xF0;
        f[14]=0x02;                               // AAF
        f[15]=static_cast<uint8_t>(tv ? 0x81 : 0x80);   // sv, tv
        f[16]=aaf_wire_seq++;
        const uint8_t sid[8] = {
            0x02,0x00,0x00,0x00,0x00,0x02,0x00,0x00};
        memcpy(f+18, sid, 8);
        for (int i = 0; i < 4; i++) f[26+i] = static_cast<uint8_t>(ts >> (8*(3-i)));   // avtp_timestamp
        f[30]=0x02;                               // format INT32
        f[31]=static_cast<uint8_t>(0x05 << 4);    // nsr = 48 kHz
        f[32]=static_cast<uint8_t>(kAafChans);
        f[33]=32;                                 // bit depth
        f[34]=static_cast<uint8_t>(kAafPayloadBytes >> 8);
        f[35]=static_cast<uint8_t>(kAafPayloadBytes & 0xFF);
        for (int k = 0; k < kAafEvents; k++)
            for (int c = 0; c < kAafChans; c++) {
                const uint32_t v = (static_cast<uint32_t>(aaf_pdu & 0xFFF) << 12) |
                                   (static_cast<uint32_t>(k & 0xF) << 8) |
                                   static_cast<uint32_t>(c & 0xFF);
                const size_t o = 38 + 4 * (static_cast<size_t>(k) * kAafChans + c);
                f[o]   = static_cast<uint8_t>(v >> 16);
                f[o+1] = static_cast<uint8_t>(v >> 8);
                f[o+2] = static_cast<uint8_t>(v);
                f[o+3] = 0;
            }
        id_seq[static_cast<size_t>(aaf_pdu)] = aaf_seq;
        aaf_seq++;
        injected++;
        inject(f, kAafFrameBytes);
    }

    //! the stream's next PDU, stamped by the talker, its events recorded
    void send_aaf() {
        const double pt = stamp_next_pdu();
        seq_ev.push_back(tk_ev);
        for (int k = 0; k < kAafEvents; k++) {
            ev_pt.push_back(pt + k * ps_phc);
            ev_shown.push_back(0);
            ev_err.push_back(0.0);
            ev_at.push_back(-1);
            ev_cycle.push_back(-1);
        }
        tk_ev += kAafEvents;
        inject_aaf(wire_ts(pt), true);
    }

    //! a PDU off the timeline, stamped at `free_ns`: one the stage refuses
    void send_refused_aaf(double free_ns, bool tv) {
        seq_ev.push_back(-1);
        inject_aaf(wire_ts(free_ns), tv);
    }

    //! the next AAF slot: an integer period plus a fraction on the physical grid
    void advance_aaf_slot() {
        aaf_next_at += kAafPduPeriodCycles;
        aaf_frac_acc += aaf_frac_num;
        if (aaf_frac_acc >= kAafPhysFracDen) { aaf_frac_acc -= kAafPhysFracDen; aaf_next_at += 1; }
    }

    //! start the feed, or set a running one's cadence: the stream, its
    //! timeline and its records run on
    void start_aaf_feed(long frac_num) {
        aaf_frac_num = frac_num; aaf_frac_acc = 0;
        if (!aaf_on) aaf_next_at = axis_cycle + 64;
        aaf_on = true;
    }

    //! step until a PDU has just gone out, so a cadence shift applied next
    //! lands on a slot a whole period away (never on one already due)
    void run_to_a_fresh_slot() {
        while (aaf_next_at - axis_cycle < kAafPduPeriodCycles - 64) run_fed(1);
    }

    //! move the running feed's cadence by `ticks` media ticks (negative =
    //! earlier); the stream never stops, so the stage sees exactly the
    //! sub-tick phase step a moved grid would show it
    void shift_the_running_feed(double ticks) {
        run_to_a_fresh_slot();
        aaf_next_at += static_cast<long>(ticks * kTickCycles);
    }


    // step n cycles with the CRF stream kept alive at its 2 ms cadence (once
    // the sink is provisioned) and the AAF stream at its own (once bound)
    bool crf_on = false;
    //! the live selection's records (set by the CRF phase, judged after it):
    //! the stage's counters and the next PDU at the selection, and the next
    //! PDU at the aligned window's end
    RqCounts live_c0{};
    long     live_sel_seq = 0;
    long     live_last_seq = 0;
    void run_fed(long n) {
        const long stop = axis_cycle + n;
        while (axis_cycle < stop) {
            if (crf_on && axis_cycle >= next_pdu_at) { send_crf(); next_pdu_at += kCrfPduPeriodCycles; }
            else if (aaf_on && axis_cycle >= aaf_next_at) { send_aaf(); advance_aaf_slot(); }
            else step();
        }
    }

    // capture n outgoing CRF PDUs (subtype 0x04) off the MAC egress
    long cap_crf(int n, std::vector<std::array<uint8_t,64>>& out, long budget) {
        out.clear();
        std::vector<uint8_t> c2;
        const long stop = axis_cycle + budget;
        while (axis_cycle < stop && static_cast<int>(out.size()) < n) {
            if (axis_cycle >= next_pdu_at) { send_crf(); next_pdu_at += kCrfPduPeriodCycles; continue; }
            if (aaf_on && axis_cycle >= aaf_next_at) { send_aaf(); advance_aaf_slot(); continue; }
            step();
            if (!dut->m_axis_mac_tx_tvalid) continue;
            uint64_t d = dut->m_axis_mac_tx_tdata;
            for (int j = 0; j < 8; j++) c2.push_back(static_cast<uint8_t>(d >> (8*j)));
            if (dut->m_axis_mac_tx_tlast) {
                if (c2.size() >= 42 && c2[12]==0x22 && c2[13]==0xF0 && c2[14]==0x04) {
                    std::array<uint8_t,64> f{};
                    for (size_t k = 0; k < c2.size() && k < 64; k++) f[k] = c2[k];
                    out.push_back(f);
                }
                c2.clear();
            }
        }
        return static_cast<long>(out.size());
    }

    //! the documented tap (see the pp-side banner on clksrc_r): the STORE is
    //! poked, one hop upstream of the command chain sim_nxn's AECP-FACE arms
    //! prove end-to-end. AX 1x1 shape since #629's class order: internal 0,
    //! CRF 1, the AAF listener's Stream Clock 2 (sim_nxn's [AECP-MODEL] set
    //! walk reads these indexes out of the generated descriptors).
    static constexpr uint16_t kCrfClksrcIx = 1;
    void poke_clksrc(uint16_t v) {
        dut->rootp
            ->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__u_pp__DOT__u_aecp__DOT__u_dyn__DOT__clksrc_r[0]
            = v;
        for (int i = 0; i < 8; i++) step();
    }

    void bring_out_of_reset() {
        dut->axis_resetn = 0; dut->gtx_resetn = 0;
        dut->m_axis_mac_tx_tready = 1;
        obs_reset();
        for (int i = 0; i < 64; i++) step();
        dut->axis_resetn = 1; dut->gtx_resetn = 1;
        for (int i = 0; i < 512; i++) step();
    }

    // =================================================================== //
    //  PHASE 1 - INTERNAL (#629 D4 = A2-a): the align loop engaged at     //
    //  INTERNAL too, the grids ALIGNED and no junction slip.              //
    // =================================================================== //
    //! Returns false when neither grid ticked: the leg has already printed
    //! its own tally and the caller must exit 1 without measuring. Run after
    //! the ring phase, by when the loop engaged at boot has walked its
    //! integral in (the unit suite measures ~0.35 s to settle).
    bool measure_the_internal_alignment(double& ppm_int) {
        printf("\n[INTERNAL] clock_source INTERNAL (A2-a): the packet grid held on the physical one\n");
        const long RUN = 10000000;          // ~0.1 s of board time, ~4800 ticks
        const long dup0  = dut->rootp->milan_datapath__DOT__tdm_dup_cnt_w;
        const long skip0 = dut->rootp->milan_datapath__DOT__tdm_skip_cnt_w;
        obs_reset();
        run_fed(RUN);                       //! the AAF feed, when live, keeps running

        printf("  media_tick_p : %ld ticks, first %ld last %ld\n", m_n, m_first, m_last);
        printf("  tdm_fsync_o  : %ld frames, first %ld last %ld\n", f_n, f_first, f_last);
        ck("media grid ticked", m_n > 2, 1);
        ck("TDM master framed", f_n > 2, 1);
        if (m_n <= 2 || f_n <= 2) {
            printf("\n  [FAIL] nothing to measure - the ratio test needs both grids live\n");
            printf("media_aclk: %ld checks, %ld failures\n", checks, fails + 1);
            return false;
        }

        ppm_int = window_ppm();
        const double t_media_exp = 100e6 / 48000.0;
        const double t_fsync_exp = 512.0 * double(AUD_DEN) / double(AUD_NUM);
        const double ppm_exp = (t_media_exp / t_fsync_exp - 1.0) * 1e6;  // -10.6393

        printf("  MEASURED     : %+9.4f ppm   (closed form %+9.4f ppm)\n",
               ppm_int, ppm_exp);
        printf("  one sample of slip every %.4f s\n",
               1.0 / (48000.0 * std::fabs(ppm_int) * 1e-6));

        // The closed form is what the grids drift apart by without A2-a. With
        // it the packet grid is held on the physical one: the plan's drift is
        // gone and the phase error stays bounded inside a sample. The rate
        // instrument is NOT graded against 0.5 ppm here as it is under CRF:
        // the loop engaged at boot can still be walking its integral in
        // (a pull to the 256-cycle keep-off settles over about a second, a
        // phase walk of under 1 ppm), which is alignment, not drift. What
        // A2-a owes at INTERNAL is the design's row: the loop engaged and
        // SLIP_TDM static. The rate is graded two-sided, near zero, with that
        // pull-in's room: inside 5 ppm of the frame's rate, which is also more
        // than 5 ppm from the plan's drift (#629 R433-1 S2).
        ck("INTERNAL: the grids hold one rate within 5 ppm (the plan's -10.64 ppm drift gone)",
           std::fabs(ppm_int) < 5.0 && std::fabs(ppm_int - ppm_exp) > 5.0, 1);
        {
            long e = static_cast<int16_t>(dut->rootp->milan_datapath__DOT__mga_err_w);
            if (e < 0) e = -e;
            ck("INTERNAL: phase error bounded well inside a sample (<300 cycles)", e < 300, 1);
        }
        ck("INTERNAL: zero junction dups over the window",
           static_cast<long>(dut->rootp->milan_datapath__DOT__tdm_dup_cnt_w) - dup0, 0);
        ck("INTERNAL: zero junction skips over the window",
           static_cast<long>(dut->rootp->milan_datapath__DOT__tdm_skip_cnt_w) - skip0, 0);
        ck("INTERNAL: align loop engaged (A2-a)",
           dut->rootp->milan_datapath__DOT__mga_engaged_w, 1);
        ck("INTERNAL: NCO servo gate live (A2-a)",
           dut->rootp->milan_datapath__DOT__mnco_servo_en_w, 1);
        return true;
    }

    // =================================================================== //
    //  PHASE 2 - CRF selected: the SAME instrument proves alignment.      //
    // =================================================================== //
    void select_crf_and_prove_the_grids_align(double ppm_int) {
        printf("\n[CRF] the stored selection goes to this shape's CRF index (%u)\n",
               static_cast<unsigned>(kCrfClksrcIx));
        //! CSR byte offsets, plain integers by intent: each is handed straight to
        //! the AXI BFM as an address, so `constexpr` keeps the call sites
        //! cast-free (Enum.5).
        constexpr uint16_t A_MAC_ALO = 0x108;
        constexpr uint16_t A_MAC_AHI = 0x10C;
        constexpr uint16_t A_CRF_CTRL = 0x738;
        constexpr uint16_t A_CRF_SIDLO = 0x73C;
        constexpr uint16_t A_CRF_SIDHI = 0x740;
        constexpr uint16_t A_CRFT_CTRL = 0x750;
        constexpr uint16_t A_MCSRV_STAT = 0x8F8;
        dut->i_mmcm_locked = 1;
        axi_write(A_MAC_ALO, 0x00000002);
        axi_write(A_MAC_AHI, 0x00000100);
        // provision the CRF sink exactly as [CRF] in sim_main does
        axi_write(A_CRF_SIDLO, 0x00020001);
        axi_write(A_CRF_SIDHI, 0x02000000);
        axi_write(A_CRF_CTRL,  0x1);
        // the CRF Media Clock Output, for the mr half below
        axi_write(A_CRFT_CTRL, 0x1);

        //! the live stream's records around the selection: every PDU from
        //! it to the aligned window's end is the law's witness
        //! ([RENDER-LIVE-CRF])
        live_c0      = rq_counts();
        live_sel_seq = aaf_seq;
        poke_clksrc(kCrfClksrcIx);
        //! a talker on the CRF grid: from here the feed's cadence is the
        //! physical grid's, the one the packet grid is about to follow
        if (aaf_on) aaf_frac_num = kAafPhysFracNum;
        ck("CRF: the root resolve sees the selection",
           dut->rootp->milan_datapath__DOT__crf_clk_selected_r, 1);
        ck("CRF: the NCO servo gate is live",
           dut->rootp->milan_datapath__DOT__mnco_servo_en_w, 1);

        // lock the sink: 8 clean PDUs at the 2 ms cadence
        next_pdu_at = axis_cycle;
        crf_on = true;
        run_fed(2000000);
        ck("CRF: sink locked (8 clean PDUs)", axi_read(A_CRF_CTRL) >> 31, 1);

        // let the align loop engage and walk its integral in (the unit suite
        // measures ~0.35 s to settle; the proportional bound holds phase from
        // the first frames, so nothing slips while we wait)
        run_fed(45000000);
        ck("CRF: align loop engaged on the physical frame marker",
           dut->rootp->milan_datapath__DOT__mga_engaged_w, 1);

        long dup0  = dut->rootp->milan_datapath__DOT__tdm_dup_cnt_w;
        long skip0 = dut->rootp->milan_datapath__DOT__tdm_skip_cnt_w;
        obs_reset();
        run_fed(15000000);                  // ~0.15 s aligned window
        live_last_seq = aaf_seq;
        const double ppm_crf = window_ppm();
        printf("  MEASURED     : %+9.4f ppm with CRF selected (was %+9.4f)\n",
               ppm_crf, ppm_int);
        ck("CRF: the grids are ALIGNED (|ppm| < 0.5 - the #74 close)",
           std::fabs(ppm_crf) < 0.5, 1);
        ck("CRF: zero junction dups over the aligned window",
           static_cast<long>(dut->rootp->milan_datapath__DOT__tdm_dup_cnt_w) - dup0, 0);
        ck("CRF: zero junction skips over the aligned window",
           static_cast<long>(dut->rootp->milan_datapath__DOT__tdm_skip_cnt_w) - skip0, 0);
        {
            long e = static_cast<int16_t>(dut->rootp->milan_datapath__DOT__mga_err_w);
            if (e < 0) e = -e;
            ck("CRF: phase error bounded well inside a sample (<300 cycles)",
               e < 300, 1);
        }
        {
            const uint32_t sv = axi_read(A_MCSRV_STAT);
            printf("  A_MCSRV_STAT : 0x%08X\n", sv);
            //! ACQUIRE(3): the live selection carried the servo out of IDLE,
            //! through VERIFY (the harness DRP responder answers with data 0;
            //! a mismatch is informative-only with auto_repair off) and into
            //! the tracking state. The non-zero COMMAND on this slice needs the
            //! 256-PDU / 512 ms crf_rate ring plus a full servo window - tens
            //! of seconds of board time, sweep-hostile here - and is proven
            //! where the window physics is affordable: tb/verilator/mmcm_servo
            //! [U2] converges the same slice against the same -10.64 ppm plan
            //! under the same clk_src selection, and the CSR mapping of
            //! status_o to 0x8F8 is pinned by the csr suite. What the root owns
            //! is that the SELECTION reaches this servo - and it now does.
            ck("CRF: the MMCM servo tracks through the live select (ACQUIRE)",
               sv & 0x7, 3);
        }
    }

    // =================================================================== //
    //  THE LOOPBACK RING ON THE ONE GRID (#390).                            //
    //                                                                      //
    //  The LOOP bucket of KL_chan_map_capture is the last elastic queue at  //
    //  the media boundary: PUSHED by the depacketizer clone at the UPSTREAM //
    //  talker's rate, POPPED once per media tick. Nothing in this leg fed   //
    //  it before, so its dup/skip evidence read zero for want of a feed,    //
    //  not for want of a slip. The upstream talker is modelled here on the  //
    //  PHYSICAL grid - the AAF feed at 12500 + 52/391 cycles per PDU, the   //
    //  cadence a peer disciplined to the same CRF produces - so at INTERNAL //
    //  the ring sees the -10.64 ppm plan (pop faster than push: one dup per //
    //  beat period, 1.958 s), and under CRF, the packet grid held on fsync  //
    //  by KL_media_grid_align, it sees ONE grid.                             //
    //                                                                      //
    //  MAKING THE BEAT DETERMINISTIC. The dup fires when a six-event burst  //
    //  lands AFTER the tick that would have popped its first event. Bursts  //
    //  repeat every six ticks + 52/391 cycles, so the burst-vs-tick phase   //
    //  walks 0.133 cycle per PDU and the first dup comes after              //
    //  (P - phi) / 0.133 PDUs, phi = the offset of the burst's FIRST beat   //
    //  after the preceding tick (P = 2083.33). The dup is decided when that //
    //  first event commits, 23 beats before the tlast the aim lands, so the //
    //  closed form is referenced to the first beat. The harness AIMS the    //
    //  tlast: it empties the queue, waits for a tick and lands the restart  //
    //  PDU's tlast 0.93 P after one (the landing latency is measured on the //
    //  priming PDU), which puts the first dup ~1270 PDUs = 15.9 M cycles    //
    //  out; the graded window is 1.5x that. The same aim and window under   //
    //  CRF must show ZERO: a pop grid drifting by the INTERNAL plan would   //
    //  dup inside it. That sensitivity is ONE-SIDED: the window exposes a   //
    //  pop grid FASTER than the push by more than (P - phi) / window = 7    //
    //  ppm (a dup); a pop grid SLOWER than the push shows as a skip only    //
    //  once the burst leads the pop by three events, about 300 ppm over     //
    //  this window, which the ring phases do not grade (the grids' own      //
    //  two-sided check is [CRF] |ppm| < 0.5).                               //
    //                                                                      //
    //  The evidence is read TWICE: the tap, and the SLIP_LB / SLIP_TDM CSR  //
    //  words (0x8D4 / 0x8D8) that make it visible on silicon.               //
    // =================================================================== //
    long tick_cycle_last = -1;    //! the last media tick (never reset)
    long lb_land_cycle   = -1;    //! last accepted tlast at the loop tap
    long lb_land_tick    = -1;    //! the tick that preceded that landing
    long lb_first_cycle  = -1;    //! that PDU's first beat at the loop tap
    bool lb_in_pdu       = false;

    void observe_the_loop_ring() {
        if (dut->rootp->milan_datapath__DOT__media_tick_p) tick_cycle_last = axis_cycle;
        if (dut->rootp->milan_datapath__DOT__lb_tap_tvalid_w) {
            if (!lb_in_pdu) { lb_first_cycle = axis_cycle; lb_in_pdu = true; }
            if (dut->rootp->milan_datapath__DOT__lb_tap_tlast_w) {
                lb_land_cycle = axis_cycle;
                lb_land_tick  = tick_cycle_last;
                lb_in_pdu     = false;
            }
        }
    }

    uint32_t slip_lb_tap() const {
        return (static_cast<uint32_t>(dut->rootp->milan_datapath__DOT__lb_skip_cnt_w) << 16) |
               static_cast<uint32_t>(dut->rootp->milan_datapath__DOT__lb_dup_cnt_w);
    }
    uint32_t slip_tdm_tap() const {
        return (static_cast<uint32_t>(dut->rootp->milan_datapath__DOT__tdm_skip_cnt_w) << 16) |
               static_cast<uint32_t>(dut->rootp->milan_datapath__DOT__tdm_dup_cnt_w);
    }

    //! listener 0 through the 0x800 window (the sim_ax1x1gptp provisioning):
    //! the sid the AAF feed carries and the eight-channel INT32 format
    void bind_listener_zero_through_the_window() {
        constexpr uint16_t A_MAC_ALO = 0x108;
        constexpr uint16_t A_MAC_AHI = 0x10C;
        constexpr uint16_t A_STRM_SEL = 0x800;
        constexpr uint16_t A_STRMW_CTRL = 0x810;
        constexpr uint16_t A_STRMW_SID_LO = 0x814;
        constexpr uint16_t A_STRMW_SID_HI = 0x818;
        constexpr uint16_t A_STRMW_FMT_LO = 0x824;
        constexpr uint16_t A_STRMW_FMT_HI = 0x828;
        axi_write(A_MAC_ALO, 0x00000002);
        axi_write(A_MAC_AHI, 0x00000100);
        axi_write(A_STRM_SEL, 0);
        axi_write(A_STRMW_SID_LO, 0x00020000);      // sid 02:00:00:00:00:02:00:00
        axi_write(A_STRMW_SID_HI, 0x02000000);
        axi_write(A_STRMW_FMT_LO, 0x02006000);
        axi_write(A_STRMW_FMT_HI, 0x02050220);
        axi_write(A_STRMW_CTRL, 1);
    }

    //! talker 0's eight channels onto the LOOP bucket of stream 0, pair ch/2
    //! half ch&1 - the shipping AX7101 loopback lane, programmed through the
    //! 0x900 window exactly as sim_ax1x1gptp does
    void map_talker_zero_onto_the_loop_lane() {
        constexpr uint16_t A_CHMAP_CTRL = 0x900;
        constexpr uint16_t A_CHMAP_SEL = 0x904;
        constexpr uint16_t A_CHMAP_WORD = 0x908;
        axi_write(A_CHMAP_CTRL, 1);
        for (unsigned ch = 0; ch < static_cast<unsigned>(kAafChans); ch++) {
            axi_write(A_CHMAP_SEL, 0x100u | ch);
            axi_write(A_CHMAP_WORD, 0xD000u | ((ch & 1u) << 8) | (ch / 2));
        }
    }

    //! docs/reference/REGISTER_MAP.md's structural-zero paragraph tells a
    //! reader to ESTABLISH THE LANE before believing a `SLIP_LB` zero, and
    //! offers `CHMAP_LOOP[17]` fed at 0x914 as the pointer. This executes
    //! it: arm a CAPTURE-side map readback and return
    //! {mask_valid, valid, loop_fed}. [27] mask_valid is what makes [17] a
    //! measurement rather than a structural zero, so all three ride in ONE
    //! graded word, and the two ring legs are the discriminator - 7 on
    //! obj_aclk (lane built and fed), 6 on obj_prune (LOOPBACK_P = 0).
    //!
    //! THE PROJECTION CANNOT ESTABLISH ITSELF. `CHMAP_LOOP` reads
    //! CHMAP_LOOP_POISON_C = 0xDEADDEAD whenever no snapshot completed
    //! behind it - un-armed, timed out or refused (milan_csr.sv, the
    //! chmap_loop_rd_w mux) - and that poison projects to 1, 1, 0 = 6, byte
    //! for byte what obj_prune expects: bits 27 and 26 of 0xDEADDEAD are
    //! both set and bit 17 is clear. The bits that DO separate it are
    //! [31:28], zero on every valid word, and they are the bits the
    //! projection drops. So the WHOLE word is graded against the poison,
    //! and the snapshot's own valid bit with it, BEFORE anything is
    //! projected: the house idiom of tb/verilator/csr/sim_main.cpp, which
    //! compares the same whole word against POISON and grades CHMAP_SNAP[1]
    //! in the direction where poison is the right answer. A poisoned read
    //! is refused HERE as not-a-measurement; a lane that is genuinely
    //! absent is the 6 the caller grades next.
    unsigned chmap_loop_lane_flags(unsigned key) {
        constexpr uint16_t A_CHMAP_SEL = 0x904;
        constexpr uint16_t A_CHMAP_SNAP = 0x910;
        constexpr uint16_t A_CHMAP_LOOP = 0x914;
        constexpr uint32_t kChmapLoopPoison = 0xDEADDEADu;
        constexpr int kSnapPolls = 64;
        axi_write(A_CHMAP_SEL, 0x100u | key);        // 0x100 = capture side
        axi_write(A_CHMAP_SNAP, 1);                  // W1S arm
        uint32_t snap = 0;
        for (int g = 0; g < kSnapPolls; g++) {
            snap = axi_read(A_CHMAP_SNAP);
            if ((snap & 1u) == 0) break;
        }
        const uint32_t v = axi_read(A_CHMAP_LOOP);
        //! graded as the word itself, so a failure prints what it read
        ck("CHMAP_LOOP is a measurement, not the 0xDEADDEAD poison",
           (v == kChmapLoopPoison) ? v : 0u, 0u);
        ck("CHMAP_SNAP valid: a snapshot completed behind that word",
           (snap >> 1) & 1u, 1u);
        return (((v >> 27) & 1u) << 2) | (((v >> 26) & 1u) << 1) |
               ((v >> 17) & 1u);
    }

    //! feed until the next AAF PDU lands at the loop tap; false = the budget
    //! ran out first
    bool run_fed_until_a_pdu_lands(long budget) {
        const long seen = lb_land_cycle;
        const long stop = axis_cycle + budget;
        while (axis_cycle < stop && lb_land_cycle == seen) {
            if (crf_on && axis_cycle >= next_pdu_at) { send_crf(); next_pdu_at += kCrfPduPeriodCycles; }
            else if (aaf_on && axis_cycle >= aaf_next_at) { send_aaf(); advance_aaf_slot(); }
            else step();
        }
        return lb_land_cycle != seen;
    }

    //! feed for `cycles`; returns the cycle at which the ring's dup count
    //! first left `dup0`, or -1
    long run_fed_watching_the_ring(long cycles, uint16_t dup0) {
        long first = -1;
        const long stop = axis_cycle + cycles;
        while (axis_cycle < stop) {
            if (crf_on && axis_cycle >= next_pdu_at) { send_crf(); next_pdu_at += kCrfPduPeriodCycles; }
            else if (aaf_on && axis_cycle >= aaf_next_at) { send_aaf(); advance_aaf_slot(); }
            else step();
            if (first < 0 && dut->rootp->milan_datapath__DOT__lb_dup_cnt_w != dup0) first = axis_cycle;
        }
        return first;
    }

    //! With the feed off and the queue empty: wait for a media tick, then land
    //! the restart PDU kRingAimCycles after a tick two ticks on (the latency
    //! fits inside), and keep the physical cadence from there. Every burst
    //! then leaves six events in the queue and the aimed phase alone decides
    //! when a slow drift produces the first dup. Returns the landing offset
    //! after the tick that preceded it, in cycles.
    long restart_the_feed_at_the_aimed_phase(long landing_latency) {
        const long seen = tick_cycle_last;
        while (tick_cycle_last == seen) {
            if (crf_on && axis_cycle >= next_pdu_at) { send_crf(); next_pdu_at += kCrfPduPeriodCycles; }
            else step();
        }
        aaf_next_at = tick_cycle_last + static_cast<long>(2 * kTickCycles)
                    + kRingAimCycles - landing_latency;
        aaf_on = true;
        if (!run_fed_until_a_pdu_lands(4 * kAafPduPeriodCycles)) return -1;
        return lb_land_cycle - lb_land_tick;
    }

    long ring_landing_latency = 0;      //! inject slot -> loop-tap tlast
    long ring_window_cycles = 0;        //! the window BOTH ring phases grade

    // =================================================================== //
    //  [RING-INT] the ring at INTERNAL: under #629's A2-a the pop grid is  //
    //  held on the push grid there too, so the window that would expose   //
    //  the -10.64 ppm plan (its first dup predicted below) shows none     //
    // =================================================================== //
    void prove_the_loop_ring_rides_one_grid_at_internal() {
        printf("\n[RING-INT] the loopback ring at INTERNAL (A2-a): pushed on the physical grid, popped on the packet grid held on it\n");
        bind_listener_zero_through_the_window();
        map_talker_zero_onto_the_loop_lane();
        //! the render-law phases leave a LIVE feed running into here, and
        //! start_aaf_feed() keeps a running feed's cadence: the first
        //! landing seen would then be a PDU already in flight and the
        //! latency would be a whole period out. Drain first, so the feed
        //! restarts from this phase's own slot.
        if (aaf_on) { aaf_on = false; run_fed(2 * kAafPduPeriodCycles); }
        // prime the ring with one PDU at whatever phase; its landing is the
        // latency the aim below needs
        start_aaf_feed(kAafPhysFracNum);
        const long sent_at = aaf_next_at;
        ck("RING-INT: the priming PDU reached the loop tap",
           run_fed_until_a_pdu_lands(kAafPduPeriodCycles) ? 1 : 0, 1);
        ring_landing_latency = lb_land_cycle - sent_at;
        printf("  loop-tap landing latency: %ld cycles after the inject slot\n",
               ring_landing_latency);
        //! ...and this is what grades the drain above. Without it the feed
        //! the render-law phases left running is still going, the first
        //! landing seen belongs to a PDU already in flight, and the latency
        //! reads one whole AAF period low (negative). Nothing else can catch
        //! that: a class-A PDU is exactly six media ticks, so a whole-period
        //! error moves the aimed restart by six whole ticks and the aim is
        //! taken modulo a tick. A real transit is one pass through the
        //! depacketizer and the loop bucket, far inside one period.
        ck("RING-INT: the priming PDU's loop-tap latency is inside one AAF period",
           (ring_landing_latency > 0 && ring_landing_latency < kAafPduPeriodCycles) ? 1 : 0, 1);
        // feed off: the queue drains in six ticks and the primed pair then
        // counts every empty tick, honestly - that starved run is not graded
        aaf_on = false;
        run_fed(2 * kAafPduPeriodCycles);
        const long phase = restart_the_feed_at_the_aimed_phase(ring_landing_latency);
        printf("  restart PDU landed %ld cycles after a tick (aim %ld, band %ld..%ld)\n",
               phase, kRingAimCycles, kRingAimBandLo, kRingAimBandHi);
        ck("RING-INT: the restart PDU landed inside the aimed band",
           (phase >= kRingAimBandLo && phase <= kRingAimBandHi) ? 1 : 0, 1);
        // the prediction: the physical cadence walks each burst 52/391 cycle
        // later against the packet grid; the first dup is the burst's FIRST
        // event crossing the next tick, so the closed form is referenced to
        // the first beat at the tap, the PDU's span before the aimed tlast
        const long span = lb_land_cycle - lb_first_cycle;
        printf("  the PDU spans %ld cycles at the loop tap: its first beat landed %ld cycles after the tick\n",
               span, phase - span);
        const double walk_per_pdu = static_cast<double>(kAafPhysFracNum)
                                  / static_cast<double>(kAafPhysFracDen);
        const double pdus_to_dup = (kTickCycles - static_cast<double>(phase - span)) / walk_per_pdu;
        const long predicted = static_cast<long>(pdus_to_dup * kAafPduPeriodCycles);
        ring_window_cycles = predicted + predicted / 2;
        printf("  the -10.64 ppm plan would dup first after %.0f PDUs = %ld cycles (%.3f s); window %ld cycles\n",
               pdus_to_dup, predicted, static_cast<double>(predicted) / 100e6, ring_window_cycles);
        run_fed(64);                          // the burst is queued
        const uint16_t dup0   = dut->rootp->milan_datapath__DOT__lb_dup_cnt_w;
        const uint16_t skip0  = dut->rootp->milan_datapath__DOT__lb_skip_cnt_w;
        const uint16_t tdup0  = dut->rootp->milan_datapath__DOT__tdm_dup_cnt_w;
        const uint16_t tskip0 = dut->rootp->milan_datapath__DOT__tdm_skip_cnt_w;
        const long t0 = axis_cycle;
        const long first = run_fed_watching_the_ring(ring_window_cycles, dup0);
        const long dups   = static_cast<long>(dut->rootp->milan_datapath__DOT__lb_dup_cnt_w) - dup0;
        const long skips  = static_cast<long>(dut->rootp->milan_datapath__DOT__lb_skip_cnt_w) - skip0;
        const long tdups  = static_cast<long>(dut->rootp->milan_datapath__DOT__tdm_dup_cnt_w) - tdup0;
        const long tskips = static_cast<long>(dut->rootp->milan_datapath__DOT__tdm_skip_cnt_w) - tskip0;
        printf("  ring over the window: %ld dup, %ld skip (first dup at %ld); TDM junction %ld dup, %ld skip\n",
               dups, skips, first < 0 ? -1L : first - t0, tdups, tskips);
        ck("RING-INT: zero ring dups over the window that would expose -10.64 ppm (A2-a)", dups, 0);
        ck("RING-INT: zero ring skips", skips, 0);
        ck("RING-INT: zero TDM junction slips over the same window", tdups + tskips, 0);
        ck("RING-INT: the align loop is engaged at INTERNAL (A2-a)",
           dut->rootp->milan_datapath__DOT__mga_engaged_w, 1);
        ck("RING-INT: SLIP_LB 0x8D4 carries the ring's {skip, dup}",
           axi_read(0x8D4), slip_lb_tap());
    }

    // =================================================================== //
    //  [SLIP-CSR] the two words read their taps, after induced slips       //
    // =================================================================== //
    void prove_the_slip_words_follow_their_taps() {
        printf("\n[SLIP-CSR] SLIP_LB 0x8D4 / SLIP_TDM 0x8D8 carry the junction counters\n");
        constexpr uint16_t A_SLIP_LB = 0x8D4;
        constexpr uint16_t A_SLIP_TDM = 0x8D8;
        // the TDM junction: hold the audio clock for one frame (one marker
        // missing at one tick = one dup), then double it for two frames
        // (markers over unread markers = skips). Harness clock stimuli. The
        // align loop is engaged at INTERNAL too since #629's A2-a, and these
        // stimuli move the frame marker under it, so this phase runs LAST:
        // the loop's re-acquisition after them disturbs no graded window.
        const uint16_t tdup0  = dut->rootp->milan_datapath__DOT__tdm_dup_cnt_w;
        const uint16_t tskip0 = dut->rootp->milan_datapath__DOT__tdm_skip_cnt_w;
        aud_hold_steps = kFrameHalfSteps;
        run_fed(4 * static_cast<long>(kTickCycles));
        const long tdups = static_cast<long>(dut->rootp->milan_datapath__DOT__tdm_dup_cnt_w) - tdup0;
        ck("SLIP-CSR: one held frame = one TDM junction dup", tdups, 1);
        aud_boost_steps = 2 * kFrameHalfSteps;
        run_fed(4 * static_cast<long>(kTickCycles));
        const long tskips = static_cast<long>(dut->rootp->milan_datapath__DOT__tdm_skip_cnt_w) - tskip0;
        printf("  TDM junction: +%ld dup after the held frame, +%ld skip after the doubled frames\n",
               tdups, tskips);
        ck("SLIP-CSR: doubled frames = TDM junction skips", tskips >= 1 ? 1 : 0, 1);
        uint32_t tap  = slip_tdm_tap();
        uint32_t word = axi_read(A_SLIP_TDM);
        printf("  SLIP_TDM 0x%08X (tap 0x%08X)\n", word, tap);
        ck("SLIP-CSR: SLIP_TDM carries the junction's {skip, dup}", word, tap);
        tap  = slip_lb_tap();
        word = axi_read(A_SLIP_LB);
        printf("  SLIP_LB  0x%08X (tap 0x%08X)\n", word, tap);
        ck("SLIP-CSR: SLIP_LB carries the ring's {skip, dup}", word, tap);
        ck("SLIP-CSR: both words are non-zero after the induced slips",
           ((word & 0xFFFF) != 0 && (slip_tdm_tap() & 0xFFFF) != 0) ? 1 : 0, 1);
        // read-only: a write lands nowhere
        axi_write(A_SLIP_LB, 0xFFFFFFFFu);
        axi_write(A_SLIP_TDM, 0xFFFFFFFFu);
        ck("SLIP-CSR: SLIP_LB ignores writes",  axi_read(A_SLIP_LB),  slip_lb_tap());
        ck("SLIP-CSR: SLIP_TDM ignores writes", axi_read(A_SLIP_TDM), slip_tdm_tap());
    }

    // =================================================================== //
    //  [RING-CRF] the same instrument with the grids aligned: ONE grid     //
    // =================================================================== //
    void prove_the_loop_ring_rides_one_grid_under_crf() {
        printf("\n[RING-CRF] under CRF the ring's push (the physical grid) and pop (the aligned packet grid) are one grid\n");
        constexpr uint16_t A_SLIP_LB = 0x8D4;
        constexpr uint16_t A_SLIP_TDM = 0x8D8;
        ck("RING-CRF: the align loop is engaged",
           dut->rootp->milan_datapath__DOT__mga_engaged_w, 1);
        // the same aim and the same window as [RING-INT]: a pop grid that
        // drifted by the INTERNAL plan would dup inside it
        aaf_on = false;
        run_fed(2 * kAafPduPeriodCycles);
        const long phase = restart_the_feed_at_the_aimed_phase(ring_landing_latency);
        printf("  restart PDU landed %ld cycles after a tick (aim %ld, band %ld..%ld)\n",
               phase, kRingAimCycles, kRingAimBandLo, kRingAimBandHi);
        ck("RING-CRF: the restart PDU landed inside the aimed band",
           (phase >= kRingAimBandLo && phase <= kRingAimBandHi) ? 1 : 0, 1);
        run_fed(64);
        const uint16_t dup0   = dut->rootp->milan_datapath__DOT__lb_dup_cnt_w;
        const uint16_t skip0  = dut->rootp->milan_datapath__DOT__lb_skip_cnt_w;
        const uint16_t tdup0  = dut->rootp->milan_datapath__DOT__tdm_dup_cnt_w;
        const uint16_t tskip0 = dut->rootp->milan_datapath__DOT__tdm_skip_cnt_w;
        const long t0 = axis_cycle;
        const long first = run_fed_watching_the_ring(ring_window_cycles, dup0);
        const long dups   = static_cast<long>(dut->rootp->milan_datapath__DOT__lb_dup_cnt_w) - dup0;
        const long skips  = static_cast<long>(dut->rootp->milan_datapath__DOT__lb_skip_cnt_w) - skip0;
        const long tdups  = static_cast<long>(dut->rootp->milan_datapath__DOT__tdm_dup_cnt_w) - tdup0;
        const long tskips = static_cast<long>(dut->rootp->milan_datapath__DOT__tdm_skip_cnt_w) - tskip0;
        printf("  ring over the same %ld-cycle window: %ld dup, %ld skip (first dup at %ld); TDM junction %ld dup, %ld skip\n",
               ring_window_cycles, dups, skips, first < 0 ? -1L : first - t0, tdups, tskips);
        {
            long e = static_cast<int16_t>(dut->rootp->milan_datapath__DOT__mga_err_w);
            if (e < 0) e = -e;
            printf("  align-loop phase error at the window's end: %ld cycles\n", e);
        }
        ck("RING-CRF: zero ring dups over the window that exposed -10.64 ppm at INTERNAL", dups, 0);
        ck("RING-CRF: zero ring skips", skips, 0);
        ck("RING-CRF: zero TDM junction slips over the same window", tdups + tskips, 0);
        ck("RING-CRF: the align loop stayed engaged",
           dut->rootp->milan_datapath__DOT__mga_engaged_w, 1);
        ck("RING-CRF: SLIP_LB still reads its tap under lock",  axi_read(A_SLIP_LB),  slip_lb_tap());
        ck("RING-CRF: SLIP_TDM still reads its tap under lock", axi_read(A_SLIP_TDM), slip_tdm_tap());
        //! the lane ESTABLISHED, which is what REGISTER_MAP.md asks a reader
        //! to do before reading the word: fed = 1 here and 0 on obj_prune,
        //! both beside mask_valid = 1 and both behind the helper's whole-word
        //! poison and CHMAP_SNAP[1] grades, so neither answer is an unarmed
        //! word rather than a measurement
        ck("RING-CRF: CHMAP_LOOP {mask_valid, valid, fed}",
           chmap_loop_lane_flags(0), 7);
    }

    // ---- 4.4.4.3 mr reachability: the received toggle echoes while CRF  //
    //      is the followed source, and stops when it is not (10.4.3) ----
    void prove_the_mr_toggle_echoes_only_under_crf() {
        printf("\n[MR] the received mr toggle reaches our streams - only under CRF\n");
        std::vector<std::array<uint8_t,64>> cap;
        auto lvl_of = [&](const std::array<uint8_t,64>& f) {
            return static_cast<long>((f[15] >> 3) & 1);
        };
        ck("MR baseline: our CRF output is emitting", cap_crf(2, cap, 3000000), 2);
        const long lvl0 = cap.empty() ? -1 : lvl_of(cap.back());
        crf_mr = 1;                          // toggle the RECEIVED level
        run_fed(1200000);                    // a few PDUs at the new level
        ck("MR: our outgoing mr FLIPPED on the received toggle (CRF selected)",
           cap_crf(2, cap, 3000000) == 2 ? lvl_of(cap.back()) : -1, lvl0 ^ 1);

        const long lvl1 = cap.empty() ? -1 : lvl_of(cap.back());
        //! the live stream's records around the deselect ([RENDER-LIVE-INT])
        const RqCounts c0 = rq_counts();
        const long sel_seq = aaf_seq;
        poke_clksrc(0);                      // back to INTERNAL
        ck("MR: deselect resolves back",
           dut->rootp->milan_datapath__DOT__crf_clk_selected_r, 0);
        //! the deselect IS a media-clock SOURCE CHANGE - 4.4.4.3's other
        //! mandatory trigger, detected inside KL_media_clock_restart from the
        //! live clk_src_i this round wired. It must toggle mr once more.
        run_fed(1200000);
        ck("MR: the source change itself toggles mr (4.4.4.3)",
           cap_crf(2, cap, 3000000) == 2 ? lvl_of(cap.back()) : -1, lvl1 ^ 1);
        const long lvl2 = cap.empty() ? -1 : lvl_of(cap.back());
        crf_mr = 0;                          // received toggle - must NOT echo now
        run_fed(1200000);
        ck("MR: the received toggle does NOT echo at INTERNAL (10.4.3)",
           cap_crf(2, cap, 3000000) == 2 ? lvl_of(cap.back()) : -1, lvl2);
        ck("MR: align loop stays engaged back at INTERNAL (A2-a)",
           dut->rootp->milan_datapath__DOT__mga_engaged_w, 1);
        if (!aaf_on) return;
        //! [RENDER-LIVE-INT] the deselect under the running stream: the
        //! domain's events follow the frame marker at INTERNAL as under CRF,
        //! so no presentation moves across it
        printf("\n[RENDER-LIVE-INT] the deselect under the running stream: no presentation moved\n");
        run_fed(6000000);
        report_quiet("RENDER-LIVE-INT", "across the deselect", c0);
        report_law("RENDER-LIVE-INT", "",
                   law_over(sel_seq - kLawSkipTail, aaf_seq - kLawSkipTail), 600);
        ck("RENDER-LIVE-INT: converged", dut->rootp->milan_datapath__DOT__rq_converged_w & 1, 1);
    }

    //! The boot restore walk, as the firmware's nvm_boot() starts it. Since
    //! processor pin a8f8ce81 (its issue 92) the ACMP listener serves
    //! nothing from reset until the binding walk ends, and PP_CTRL[1] is what
    //! starts that walk. The firmware sets it on every boot before it enables
    //! the entity; a harness that binds a sink over ACMP owes the same step.
    //! No NVM image is configured, so the backend answers blank media. Since
    //! processor pin d352bbaa the D3 walk follows the binding walk and must
    //! prove the AEM image first; this bench serves none, so it ends CLOSED
    //! (PP_STAT[16]; busy 0, done 0, fail 1, D3 cause 7 at [20:18]), which
    //! releases the listener and holds AECP. The wait ends on either terminal
    //! and the checks name the one this bench reaches.
    void start_the_boot_restore_walk() {
        constexpr uint16_t A_PP_CTRL = 0x920;
        constexpr uint16_t A_PP_STAT = 0x924;
        constexpr uint32_t kBusy = 1u << 1;
        constexpr uint32_t kDone = 1u << 2;
        constexpr uint32_t kFail = 1u << 3;
        constexpr uint32_t kClosed = 1u << 16;
        axi_write(A_PP_CTRL, axi_read(A_PP_CTRL) | 0x2u);
        uint32_t st = 0;
        for (int r = 0; r < 400 && !(st & (kDone | kClosed)); r++) {
            for (int c = 0; c < 64; c++) step();
            st = axi_read(A_PP_STAT);
        }
        ck("[RENDER-BIND] PP_STAT the restore walk ended CLOSED (no AEM image: busy 0, "
           "done 0, fail 1)",
           static_cast<unsigned long>((st & (kBusy | kDone | kFail | kClosed)) == (kFail | kClosed)), 1);
        ck("[RENDER-BIND] PP_STAT[20:18] ...on the D3 cause of an unproven image (7)",
           (st >> 18) & 7u, 7);
    }

    // =================================================================== //
    //  [RENDER-BIND] listener 0 over ACMP, the sim_main ladder             //
    // =================================================================== //
    void bind_listener_zero_over_acmp() {
        printf("\n[RENDER-BIND] listener 0 bound over ACMP for the render-law phases\n");
        constexpr uint16_t A_ADP_CTRL = 0x600;
        constexpr uint16_t A_ADP_EIDLO = 0x604;
        constexpr uint16_t A_ADP_EIDHI = 0x608;
        constexpr uint16_t A_MAC_ALO = 0x108;
        constexpr uint16_t A_MAC_AHI = 0x10C;
        constexpr uint16_t A_ACMPL_STATE = 0x6A4;
        // the identity group, exactly as sim_main provisions it
        axi_write(A_MAC_ALO, 0x00000002);
        axi_write(A_MAC_AHI, 0x00000100);
        axi_write(A_ADP_EIDHI, 0x020000FF);
        axi_write(A_ADP_EIDLO, 0xFE000001);
        start_the_boot_restore_walk();
        axi_write(A_ADP_CTRL, 0x00001F01);
        for (int c = 0; c < 2000; c++) step();
        {   // BIND_RX (CONNECT_RX_COMMAND, msg 6): listener = us, talker = :02
            uint8_t f[72]; memset(f, 0, sizeof f);
            const uint8_t mc[6] = {
                0x91,0xE0,0xF0,0x01,0x00,0x00};
            memcpy(f, mc, 6);
            const uint8_t csrc[6] = {
                0x68,0x05,0xCA,0x95,0xB2,0xD1};
            memcpy(f+6, csrc, 6);
            f[12]=0x22; f[13]=0xF0; f[14]=0xFC; f[15]=0x06;
            f[16]=0x00; f[17]=44;
            for (int i = 26; i < 34; i++) f[i] = static_cast<uint8_t>(i);
            const uint8_t tk[8] = {
                0x02,0x00,0x00,0xFF,0xFE,0x00,0x00,0x02};
            memcpy(f+34, tk, 8);
            const uint8_t ls[8] = {
                0x02,0x00,0x00,0xFF,0xFE,0x00,0x00,0x01};
            memcpy(f+42, ls, 8);
            f[62]=0x11; f[63]=0x22;
            inject(f, 70);
        }
        for (int c = 0; c < 3000 && !probe_seen; c++) step();
        ck("RENDER-BIND: the listener launched a PROBE_TX at the named talker",
           probe_seen ? 1 : 0, 1);
        {   // play the talker: CONNECT_TX_RESPONSE naming the sid and dest MAC
            uint8_t f[72]; memset(f, 0, sizeof f);
            const uint8_t mc[6] = {
                0x91,0xE0,0xF0,0x01,0x00,0x00};
            memcpy(f, mc, 6);
            const uint8_t tsrc[6] = {
                0x02,0x00,0x00,0x00,0x00,0x02};
            memcpy(f+6, tsrc, 6);
            f[12]=0x22; f[13]=0xF0; f[14]=0xFC; f[15]=0x01;
            f[16]=0x00; f[17]=44;
            const uint8_t sid[8] = {
                0x02,0x00,0x00,0x00,0x00,0x02,0x00,0x00};
            memcpy(f+18, sid, 8);
            for (int i = 26; i < 34; i++) f[i] = static_cast<uint8_t>(i);
            const uint8_t tk[8] = {
                0x02,0x00,0x00,0xFF,0xFE,0x00,0x00,0x02};
            memcpy(f+34, tk, 8);
            const uint8_t ls[8] = {
                0x02,0x00,0x00,0xFF,0xFE,0x00,0x00,0x01};
            memcpy(f+42, ls, 8);
            f[50]=0x00; f[51]=0x00;
            f[52]=0x00; f[53]=0x00;
            const uint8_t dm[6] = {
                0x91,0xE0,0xF0,0x00,0x2A,0x02};
            memcpy(f+54, dm, 6);
            f[62]=static_cast<uint8_t>(probe_seq >> 8);
            f[63]=static_cast<uint8_t>(probe_seq & 0xFF);
            inject(f, 70);
        }
        for (int c = 0; c < 2000; c++) step();
        ck("RENDER-BIND: listener bound (0x6A4[3], the class-D record)",
           (axi_read(A_ACMPL_STATE) >> 3) & 1, 1);
    }

    // =================================================================== //
    //  The presentation law over one window of PDUs                         //
    // =================================================================== //
    struct LawStats {
        long pdus = 0;
        long events = 0;
        long missing = 0;      //! never handed to interface 0
        long repeated = 0;     //! handed more than once
        long disorder = 0;     //! handed before an earlier event
        double max_err = 0.0;  //! the largest |presented - presentation time|, ns
    };

    //! the law over the stream PDUs of sequences [first, last)
    LawStats law_over(long first, long last) const {
        LawStats st;
        long prev_at = -1;
        const long end = std::min(last, static_cast<long>(seq_ev.size()));
        for (long seq = std::max(first, 0L); seq < end; seq++) {
            const long e0 = seq_ev[static_cast<size_t>(seq)];
            if (e0 < 0) continue;
            st.pdus++;
            for (long k = 0; k < kAafEvents; k++) {
                const size_t ev = static_cast<size_t>(e0 + k);
                st.events++;
                if (ev_shown[ev] == 0) { st.missing++; continue; }
                if (ev_shown[ev] > 1) st.repeated++;
                if (ev_at[ev] <= prev_at) st.disorder++;
                prev_at = ev_at[ev];
                st.max_err = std::max(st.max_err, std::fabs(ev_err[ev]));
            }
        }
        return st;
    }

    double band() const { return kPresBandFrac * ps_phc; }

    void report_law(const char* tag, const char* side, const LawStats& st, long expect_pdus) {
        printf("  %s%s: %ld PDUs, %ld events: %ld never presented, %ld repeated, %ld out of order;"
               " the largest |presented - presentation time| %.1f ns (+/-5 %% of Ps is %.1f ns)\n",
               tag, side, st.pdus, st.events, st.missing, st.repeated, st.disorder,
               st.max_err, band());
        char w[160];
        snprintf(w, sizeof w, "%s: PDUs graded%s", tag, side);
        ck(w, st.pdus >= expect_pdus, 1);
        snprintf(w, sizeof w, "%s: every event presented once, in order%s", tag, side);
        ck(w, static_cast<unsigned long>(st.missing + st.repeated + st.disorder), 0);
        snprintf(w, sizeof w, "%s: every event presented at its presentation time%s", tag, side);
        ck(w, st.max_err < band(), 1);
    }

    //! the stage's slip and refusal counters did not move since `c0`
    void report_quiet(const char* tag, const char* across, const RqCounts& c0) {
        const RqCounts c = rq_counts();
        char w[160];
        snprintf(w, sizeof w, "%s: no slip %s", tag, across);
        ck(w, c.slips - c0.slips, 0);
        snprintf(w, sizeof w, "%s: nothing refused %s", tag, across);
        ck(w, (c.late - c0.late) + (c.early - c0.early) + (c.untimed - c0.untimed), 0);
    }

    // =================================================================== //
    //  [RENDER-INT] the law at INTERNAL, from the stream's first event     //
    // =================================================================== //
    void measure_the_render_law_at_internal() {
        printf("\n[RENDER-INT] the presentation law at INTERNAL (A2-a: cadence = the physical grid the packet grid is held on)\n");
        ck("RENDER-CSR: idle at reset, nothing queued", check_render_csr("reset"), 0x100);
        const RqCounts c0 = rq_counts();
        const long inj0 = injected;
        const long acc0 = accepts;
        const long first = aaf_seq;
        //! #629 A2-a: at INTERNAL too the packet grid is held on the physical
        //! grid, so a talker on this device's media clock runs at the
        //! physical cadence, as it does under CRF
        start_aaf_feed(kAafPhysFracNum);
        //! ~0.12 s: 960 PDUs, past the observer's 100 ms dwell once the first
        //! event is presented (92 frames, 1.9 ms, after the first PDU)
        const long RUN = 12000000;
        run_fed(10000);
        const uint32_t queued = check_render_csr("queued");
        ck("RENDER-CSR: frames queued ahead of the first presentation", (queued & 0xFF) > 0, true);
        ck("RENDER-CSR: idle until the stream's first presentation time", (queued >> 8) & 1, 1);
        run_fed(RUN - 10000);
        const uint32_t converged = check_render_csr("converged");
        ck("RENDER-CSR: converged bit reached the word", (converged >> 9) & 1, 1);
        ck("RENDER-CSR: presenting (idle clear)", (converged >> 8) & 1, 0);
        ck("RENDER-INT: every injected PDU was accepted",
           static_cast<unsigned long>(accepts - acc0), static_cast<unsigned long>(injected - inj0));
        printf("  RENDER-INT: the frame period %.3f ns (the clock plan); the domain's events measured %.3f ns apart\n",
               ps_phc, ps_meas);
        report_law("RENDER-INT", "", law_over(first, aaf_seq - kLawSkipTail), 900);
        report_quiet("RENDER-INT", "inside the window", c0);
        ck("RENDER-INT: nothing handed over that no PDU of this leg carried", pres_unknown, 0);
        ck("RENDER-INT: converged", dut->rootp->milan_datapath__DOT__rq_converged_w & 1, 1);
    }

    // =================================================================== //
    //  [RENDER-CRF] the law under CRF: cadence = the PHYSICAL grid         //
    // =================================================================== //
    void measure_the_render_law_under_crf() {
        printf("\n[RENDER-CRF] the presentation law under CRF (cadence = the physical grid, 12500 + 52/391)\n");
        //! the same stream, running since the bind
        const RqCounts c0 = rq_counts();
        const long inj0 = injected;
        const long acc0 = accepts;
        const long first = aaf_seq;
        run_fed(15000000);                  // ~0.15 s: 1200 PDUs
        ck("RENDER-CRF: every injected PDU was accepted",
           static_cast<unsigned long>(accepts - acc0), static_cast<unsigned long>(injected - inj0));
        report_law("RENDER-CRF", "", law_over(first - kLawSkipTail, aaf_seq - kLawSkipTail), 1150);
        report_quiet("RENDER-CRF", "inside the window", c0);
        ck("RENDER-CRF: the aligner stayed engaged",
           dut->rootp->milan_datapath__DOT__mga_engaged_w, 1);
        ck("RENDER-CRF: converged", dut->rootp->milan_datapath__DOT__rq_converged_w & 1, 1);
    }

    // =================================================================== //
    //  [RENDER-ARRIVE] the running feed arrives three ticks later, then    //
    //  three earlier: the #386 law's fill moved with the arrival; the      //
    //  timestamps, and so every presentation, do not                       //
    // =================================================================== //
    void prove_arrival_moves_nothing(const char* tag) {
        printf("\n[%s] the running feed arrives three ticks later, then three earlier: no presentation moves\n", tag);
        for (const int ticks : {+3, -3}) {
            const char* side = ticks > 0 ? " (late)" : " (early)";
            const RqCounts c0 = rq_counts();
            shift_the_running_feed(static_cast<double>(ticks));
            const long first = aaf_seq;
            run_fed((25 + kLawSkipTail) * kAafPduPeriodCycles);
            report_law(tag, side, law_over(first - kLawSkipTail, aaf_seq - kLawSkipTail), 40);
            char across[48];
            snprintf(across, sizeof across, "across the shift%s", side);
            report_quiet(tag, across, c0);
        }
    }

    // =================================================================== //
    //  [RENDER-STEP] / [RENDER-SETTIME] a PHC step under the running       //
    //  stream, the talker's time moved with it                             //
    // =================================================================== //
    //! one PHC adjtime through CLKV software (the plane-off step)
    void step_the_phc() {
        constexpr uint16_t A_PTP_OFLO = 0x518;
        constexpr uint16_t A_PTP_OFHI = 0x51C;
        constexpr uint16_t A_PTP_CMD = 0x520;
        axi_write(A_PTP_OFLO, kPhcStepNs);
        axi_write(A_PTP_OFHI, 0);
        axi_write(A_PTP_CMD, 0x2);
    }

    //! A PDU has just gone out and its header is through when the step is
    //! commanded, and the next domain event shows the step before the next
    //! PDU is stamped: none is stamped in one time base and placed in the
    //! other. PDUs queued before the step and stamped after it are graded
    //! together; the frame count does not step and nothing re-centres.
    void prove_the_step_moves_nothing(const char* tag, bool settime) {
        constexpr uint16_t A_PTP_CMD = 0x520;
        if (settime)
            printf("\n[%s] a PHC settime (the reset load value, zero) under the running stream, the talker's time moved with it: no presentation moves\n", tag);
        else
            printf("\n[%s] a PHC adjtime of %u ns under the running stream, the talker's time moved with it: no presentation moves\n",
                   tag, kPhcStepNs);
        const RqCounts c0 = rq_counts();
        const double steps0 = dom_steps_ns;
        run_to_a_fresh_slot();
        run_fed(256);
        const double phc0 = static_cast<double>(dut->rootp->milan_datapath__DOT__ptp_now_w);
        const long first = aaf_seq;
        step_pending = true;
        if (settime) axi_write(A_PTP_CMD, 0x1);
        else         step_the_phc();
        run_fed((25 + kLawSkipTail) * kAafPduPeriodCycles);
        const double moved = dom_steps_ns - steps0;
        //! the settime takes the PHC from its reading to zero
        const double want = settime ? -phc0 : static_cast<double>(kPhcStepNs);
        printf("  %s: the domain's instants moved %.0f ns (the command: %.0f ns)\n", tag, moved, want);
        char w[160];
        snprintf(w, sizeof w, "%s: the step reached the domain's instants", tag);
        ck(w, !step_pending && std::fabs(moved - want) < 1000.0, 1);
        report_law(tag, "", law_over(first - kLawSkipTail, aaf_seq - kLawSkipTail), 40);
        report_quiet(tag, "across the step", c0);
        snprintf(w, sizeof w, "%s: presenting throughout (converged)", tag);
        ck(w, dut->rootp->milan_datapath__DOT__rq_converged_w & 1, 1);
    }

    // =================================================================== //
    //  [RENDER-REFUSE] a PDU for each rule, between two of the running     //
    //  stream's: counted once each, never presented                        //
    // =================================================================== //
    void prove_refused_pdus() {
        printf("\n[RENDER-REFUSE] a late PDU, a too-early one and one without tv, each between two of the running stream's: each counted once, none presented\n");
        const RqCounts c0 = rq_counts();
        const uint32_t word0 = check_render_csr("before the refused PDUs");
        const long shown0 = pres_refused;
        const long first = aaf_seq;
        //! each a third of a period after one of the stream's PDUs.
        //! IEEE 1722-2016 4.4.4.9: ten frames in the past at its arrival
        run_to_a_fresh_slot();
        run_fed(kAafPduPeriodCycles / 3);
        send_refused_aaf(e_free() - kLateFrames * ps_phc, true);
        //! 200 frames ahead: past the queue's rows
        run_to_a_fresh_slot();
        run_fed(kAafPduPeriodCycles / 3);
        send_refused_aaf(e_free() + kEarlyFrames * ps_phc, true);
        //! tv = 0 (4.4.4.7: the timestamp is not valid) over a stamp on
        //! frames the stream holds: placed by it, it would overwrite them
        run_to_a_fresh_slot();
        run_fed(kAafPduPeriodCycles / 3);
        send_refused_aaf(e_free() + 0.5 * static_cast<double>(kPresLeadFrames) * ps_phc, false);
        run_fed((25 + kLawSkipTail) * kAafPduPeriodCycles);
        const RqCounts c = rq_counts();
        ck("RENDER-REFUSE: the late PDU counted once in late_o", c.late - c0.late, 1);
        ck("RENDER-REFUSE: the too-early PDU counted once in early_o", c.early - c0.early, 1);
        ck("RENDER-REFUSE: the PDU without tv counted once in untimed_o", c.untimed - c0.untimed, 1);
        ck("RENDER-REFUSE: no refused PDU presented", static_cast<unsigned long>(pres_refused - shown0), 0);
        ck("RENDER-REFUSE: no slip", c.slips - c0.slips, 0);
        const uint32_t word = check_render_csr("refused");
        ck("RENDER-REFUSE: RENDER_STAT's refused field counts the late and the too-early PDU",
           (word >> 16) - (word0 >> 16), 2);
        ck("RENDER-REFUSE: a refused PDU leaves the stream converged", (word >> 9) & 1, 1);
        report_law("RENDER-REFUSE", "", law_over(first - kLawSkipTail, aaf_seq - kLawSkipTail), 40);
    }

    // =================================================================== //
    //  [RENDER-LIVE-CRF] judged after the CRF phase: the selection under    //
    //  the running stream moved no presentation                             //
    // =================================================================== //
    void prove_the_live_selection_moved_nothing(long expect_n) {
        printf("\n[RENDER-LIVE-CRF] the CRF selection under the running stream: no presentation moved\n");
        report_quiet("RENDER-LIVE-CRF", "across the selection", live_c0);
        report_law("RENDER-LIVE-CRF", "",
                   law_over(live_sel_seq - kLawSkipTail, live_last_seq - kLawSkipTail), expect_n);
        ck("RENDER-LIVE-CRF: converged", dut->rootp->milan_datapath__DOT__rq_converged_w & 1, 1);
    }

    // =================================================================== //
    //  --live-only: the mutation arm's short leg for the datapath's source  //
    //  change. Bind, present, select CRF under the stream, wait out the     //
    //  pull-in, judge every PDU since the selection.                        //
    // =================================================================== //
    int run_live_only() {
        bring_out_of_reset();
        bind_listener_zero_over_acmp();
        printf("\n[RENDER-INT] the stream presenting (the --live-only leg)\n");
        start_aaf_feed(kAafPhysFracNum);
        run_fed(3000000);
        printf("\n[CRF] the stored selection goes to this shape's CRF index (%u),"
               " the feed running\n", static_cast<unsigned>(kCrfClksrcIx));
        constexpr uint16_t A_MAC_ALO = 0x108;
        constexpr uint16_t A_MAC_AHI = 0x10C;
        constexpr uint16_t A_CRF_CTRL = 0x738;
        constexpr uint16_t A_CRF_SIDLO = 0x73C;
        constexpr uint16_t A_CRF_SIDHI = 0x740;
        dut->i_mmcm_locked = 1;
        axi_write(A_MAC_ALO, 0x00000002);
        axi_write(A_MAC_AHI, 0x00000100);
        axi_write(A_CRF_SIDLO, 0x00020001);
        axi_write(A_CRF_SIDHI, 0x02000000);
        axi_write(A_CRF_CTRL,  0x1);
        live_c0      = rq_counts();
        live_sel_seq = aaf_seq;
        poke_clksrc(kCrfClksrcIx);
        aaf_frac_num = kAafPhysFracNum;
        next_pdu_at = axis_cycle;
        crf_on = true;
        run_fed(2000000);
        ck("CRF: sink locked (8 clean PDUs)", axi_read(A_CRF_CTRL) >> 31, 1);
        //! the aligner engages within a frame; 12 M cycles cover its pull-in
        run_fed(12000000);
        ck("CRF: align loop engaged on the physical frame marker",
           dut->rootp->milan_datapath__DOT__mga_engaged_w, 1);
        run_fed(3000000);
        live_last_seq = aaf_seq;
        prove_the_live_selection_moved_nothing(1300);
        aaf_on = false;
        return report();
    }

    // =================================================================== //
    //  [DAC] the I2S output (#1245), at the pins: which event each left     //
    //  sample is, and how long after the render stage handed it over       //
    // =================================================================== //
    struct DacWindow {
        double low_us = 1e9;
        double high_us = 0.0;
        long samples = 0;
        long held = 0;         //! frames that repeat the last pair, as the serializer does while nothing waits
        long back = 0;         //! an event at the pins that is earlier than the one before it
        long skipped = 0;      //! events that never reached the pins
    };
    DacWindow dac{};
    long     dac_last_ev = -1;
    int      dac_sclk = 0;
    int      dac_lrck = 1;
    int      dac_bit = -1;
    uint32_t dac_word = 0;
    int      gm_pulse = 0;
    long     gm_pulses = 0;   //! new grandmasters that the datapath's detector told the playback

    //! Philips I2S: the left half begins with LRCK low, its first bit one SCLK later
    void observe_the_dac() {
        const int pulse = dut->rootp->milan_datapath__DOT__gm_recentre_p_r;
        gm_pulses += pulse && !gm_pulse;
        gm_pulse = pulse;
        if (dut->i2s_dac_sclk_o && !dac_sclk) {
            if (dac_lrck && !dut->i2s_dac_lrck_o) {
                dac_bit = 0;
                dac_word = 0;
            } else if (dac_bit >= 0) {
                dac_word = (dac_word << 1) | (dut->i2s_dac_sdin_o & 1u);
                if (++dac_bit == 24) {
                    dac_bit = -1;
                    take_the_dac_sample(dac_word);
                }
            }
            dac_lrck = dut->i2s_dac_lrck_o;
        }
        dac_sclk = dut->i2s_dac_sclk_o;
    }

    void take_the_dac_sample(uint32_t word) {
        const long seq = id_seq[static_cast<size_t>((word >> 12) & 0xFFF)];
        const long k = static_cast<long>((word >> 8) & 0xF);
        //! 0 is the silence of a prefill, and also the stream's very first sample
        if (word == 0 || seq < 0 || k >= kAafEvents) return;
        const long ev = seq_ev[static_cast<size_t>(seq)] + k;
        if (dac_last_ev >= 0) {
            if (ev == dac_last_ev) {
                dac.held++;
                return;
            }
            if (ev < dac_last_ev) dac.back++;
            else dac.skipped += ev - dac_last_ev - 1;
        }
        dac_last_ev = ev;
        const double us = static_cast<double>(axis_cycle - ev_cycle[static_cast<size_t>(ev)]) * kPhcNsPerAxis / 1000.0;
        dac.low_us = std::min(dac.low_us, us);
        dac.high_us = std::max(dac.high_us, us);
        dac.samples++;
    }

    //! 15 ms at the pins
    DacWindow watch_the_dac(const char* when) {
        dac = DacWindow{};
        run_fed(1500000);
        printf("  %s: %.1f to %.1f us from the render stage to the pins, %ld samples, %ld frames held, %ld gone back, %ld skipped;"
               " I2SPB_STAT 0x%08x, fill %u pairs\n", when, dac.low_us, dac.high_us, dac.samples, dac.held, dac.back, dac.skipped,
               axi_read(kI2spbStat), axi_read(kI2spbTrim) & 0xFFFF);
        return dac;
    }

    //! a new grandmaster, as the datapath's detector sees it: the one last seen differs from the present one
    void announce_a_new_grandmaster() {
        dut->rootp->milan_datapath__DOT__gm_recentre_q_r = kOldGrandmaster;
        step();
    }

    //! ... `later` cycles after the playback's fill next falls: pairs then stand on both sides of its clock crossing.
    //! False when the fill never fell
    bool announce_it_when_pairs_move(int later) {
        unsigned fill = dut->rootp->milan_datapath__DOT__i2spb_fill;
        for (int c = 0; c < 40000; c++) {
            run_fed(1);
            const unsigned now = dut->rootp->milan_datapath__DOT__i2spb_fill;
            if (now < fill) {
                run_fed(later);
                announce_a_new_grandmaster();
                return true;
            }
            fill = now;
        }
        return false;
    }

    static constexpr uint16_t kI2spbStat = 0x6D8;
    static constexpr uint16_t kI2spbTrim = 0x6E0;
    static constexpr uint64_t kOldGrandmaster = 0x0080E1FFFE112233ULL;
    static constexpr double kFrameUs = 1000.0 / 48.0;
    static constexpr double kDacTargetUs = 16 * kFrameUs;   //! SETPOINT_P of the datapath's KL_i2s_playback

    //! the target, plus the serializer's own frame and one frame of phase (docs/design/TIME_SYNC.md)
    void grade_the_dac_delay(const char* what, const DacWindow& w) {
        ck(what, w.samples > 700 && w.low_us >= kDacTargetUs - kFrameUs && w.high_us <= kDacTargetUs + 3 * kFrameUs, 1);
    }

    //! The audio clock stands for 20 frames, while the render stage goes on by itself after the fourth. The pairs that
    //! wait too many stay until the next new grandmaster (#1278), which must restart the playback.
    void grade_the_dac_after_a_clock_stop() {
        aud_hold_steps = 20 * kFrameHalfSteps;
        run_fed(600000);
        const DacWindow late = watch_the_dac("after a stop of the audio clock");
        ck("DAC: a stop of the audio clock leaves pairs waiting", late.low_us > kDacTargetUs + 3 * kFrameUs, 1);
        dac = DacWindow{};
        gm_pulses = 0;
        announce_a_new_grandmaster();
        run_fed(600000);
        const DacWindow restart = dac;
        const DacWindow after = watch_the_dac("after a new grandmaster");
        ck("DAC: one pulse, and off the target the playback restarts",
           gm_pulses == 1 && restart.held > 0 && restart.skipped > 0, 1);
        grade_the_dac_delay("DAC: the delay is the target's 16 frames again", after);
        ck("DAC: no sample held, gone back or skipped after the restart",
           static_cast<unsigned long>(after.held + after.back + after.skipped), 0);
    }

    int run_dac_only() {
        bring_out_of_reset();
        bind_listener_zero_over_acmp();
        printf("\n[DAC] the delay to the I2S pins (#1245)\n");
        axi_write(0x900, 0x1);                                   // CHMAP_CTRL: the DAC's two channels ...
        axi_write(0x904, 0x0); axi_write(0x908, 0x8000);         // ... left from channel 0 of the stream
        axi_write(0x904, 0x1); axi_write(0x908, 0x8001);         // ... right from channel 1
        start_aaf_feed(kAafPhysFracNum);
        run_fed(3000000);
        const uint32_t stat = axi_read(kI2spbStat);
        const DacWindow before = watch_the_dac("a running stream");
        grade_the_dac_delay("DAC: the delay of a running stream is the target's 16 frames", before);
        ck("DAC: no sample of it held, gone back or skipped",
           static_cast<unsigned long>(before.held + before.back + before.skipped), 0);
        ck("DAC: no underrun and no overrun in it", axi_read(kI2spbStat) - stat, 0);
        //! one each 1.5 ms: at eight phases of the frame, then at eight cycles while pairs move
        dac = DacWindow{};
        gm_pulses = 0;
        int moving = 0;
        for (int i = 0; i < 8; i++) {
            announce_a_new_grandmaster();
            run_fed(150000 + i * 260);
        }
        for (int i = 0; i < 8; i++) {
            moving += announce_it_when_pairs_move(4 * i);
            run_fed(150000);
        }
        const DacWindow across = dac;
        printf("  across sixteen new grandmasters: %ld frames held, %ld gone back, %ld skipped; %ld pulses\n",
               across.held, across.back, across.skipped, gm_pulses);
        ck("DAC: the detector gave sixteen pulses, eight of them while pairs moved", gm_pulses == 16 && moving == 8, 1);
        const DacWindow after = watch_the_dac("after sixteen new grandmasters");
        grade_the_dac_delay("DAC: the delay after a new grandmaster is the target's 16 frames", after);
        ck("DAC: no sample held, gone back or skipped at any of them",
           static_cast<unsigned long>(across.held + across.back + across.skipped), 0);
        ck("DAC: no sample held, gone back or skipped afterwards",
           static_cast<unsigned long>(after.held + after.back + after.skipped), 0);
        grade_the_dac_after_a_clock_stop();
        aaf_on = false;
        return report();
    }

    int report() const {
        printf("\n----------------------------------------------------------------------\n");
        printf("media_aclk: %ld checks, %ld failures\n", checks, fails);
        printf("RESULT: %s\n", fails ? "FAIL" : "PASS");
        return fails ? 1 : 0;
    }
};

int MediaGridAlignmentHarness::run() {
    const milan::tb::Model<Vmilan_datapath> model;
    dut = model.get();
    id_seq.fill(-1);

    printf("======================================================================\n");
    printf("media-grid alignment at the TRUE ratio: clk_audio = axis * %ld/%ld\n",
           AUD_NUM, AUD_DEN);
    printf("======================================================================\n");

    if (live_only) return run_live_only();
    if (dac_only) return run_dac_only();

    bring_out_of_reset();
    if (render_csr_absent) return prove_render_csr_absent();
    bind_listener_zero_over_acmp();
    measure_the_render_law_at_internal();
    if (render_csr_only) {
        prove_refused_pdus();
        check_render_csr_selection();
        aaf_on = false;
        bring_out_of_reset();
        ck("RENDER-CSR: reset clears the word to idle", check_render_csr("reset again"), 0x100);
        return report();
    }
    prove_arrival_moves_nothing("RENDER-ARRIVE-INT");
    prove_the_step_moves_nothing("RENDER-STEP-INT", false);
    prove_the_step_moves_nothing("RENDER-SETTIME", true);
    prove_refused_pdus();
    //! --render-only: the mutation arm's leg - the law, the arrival, the
    //! steps and the refusals at INTERNAL are what the stage's mutants must
    //! break, and the grid phases below are the expensive half of this
    //! binary
    if (render_only) { aaf_on = false; return report(); }

    //! the stream now stays LIVE through the grid phases: #390's ring phases
    //! pause and re-aim it (its timeline runs on, a shorter lead after each
    //! pause), and the CRF selection and the deselect inside the mr phase
    //! are made under it, each judged across the change
    prove_the_loop_ring_rides_one_grid_at_internal();
    double ppm_int = 0.0;
    if (!measure_the_internal_alignment(ppm_int)) return 1;
    select_crf_and_prove_the_grids_align(ppm_int);
    prove_the_live_selection_moved_nothing(4800);
    measure_the_render_law_under_crf();
    prove_arrival_moves_nothing("RENDER-ARRIVE-CRF");
    prove_the_step_moves_nothing("RENDER-STEP-CRF", false);
    //! #390's CRF ring window: the grids are aligned and the presentation
    //! law has just been measured on them
    prove_the_loop_ring_rides_one_grid_under_crf();
    //! ...and the deselect inside the mr phase
    prove_the_mr_toggle_echoes_only_under_crf();
    //! #629 A2-a: the induced junction slips move the frame marker under an
    //! engaged loop, so they come last
    prove_the_slip_words_follow_their_taps();
    check_render_csr_selection();
    aaf_on = false;

    return report();
}

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    MediaGridAlignmentHarness harness;
    for (int i = 1; i < argc; i++) {
        if (std::string(argv[i]) == "--render-csr-only") harness.render_csr_only = true;
        if (std::string(argv[i]) == "--render-csr-absent") harness.render_csr_absent = true;
        if (std::string(argv[i]) == "--render-only") harness.render_only = true;
        if (std::string(argv[i]) == "--live-only") harness.live_only = true;
        if (std::string(argv[i]) == "--dac-only") harness.dac_only = true;
    }
    return harness.run();
}
