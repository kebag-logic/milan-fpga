// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// sim_link_reset.cpp - #972: from reset, the split datapath transmits nothing
// until the firmware publishes the PHY's verified link, at the shipping shape
// it is elaborated for (1x1/1if or 8x8/1if), with the PHY's link retained.
//
// Boundary: milan_datapath at CTRL_SPLIT_P = 1, the gPTP plane at its product
// default (on), the MAC's transmit stream taken every cycle. Its i_link_up and
// i_full_duplex are the SoC's link-status word, milan_mac_link_status, as
// milan_soc.py's MilanMAC builds it: a sys register at the reset --word-reset
// names (the Makefile reads it from sw/litex/mac_link_status.py, the split's
// with an MDIO pair), its link and duplex bits crossed into the datapath clock
// by two flops each (MultiReg, its flops at 0 from configuration). One clock
// stands in for sys and the datapath's.
//
// The firmware's boot before its PHY poll arms is its own code: ctrl_plat.c's
// identity check and CSR policy (ctrl_plat_csr.c, built for the host with the
// shape's generated policy), each access an AXI4-Lite transaction on the
// datapath's CSR window, at --boot-ms. They program the station address and
// the fabric's media policy, as the firmware does before its PHY poll arms.
// The firmware's publication is a write of the word, link up at 1000 Mb/s full
// duplex as the PHY poll publishes the shipping PHY's, at --publish-ms. The
// word's speed field is the datapath's i_mac_speed, as MilanMAC wires it.
//
// The PHY's link is retained: its receive and transmit clock toggles run from
// the first cycle, as after a reload that kept the link, so the link guard's
// estimate qualifies and LINK_CTRL[0] keeps its reset, 1. Each run is a fresh
// model, a configuration reload:
//   --publish-ms T  the firmware publishes at T: no frame crosses the MAC
//                   boundary before the publication has crossed, and the gPTP
//                   plane's frames follow it within the window, so transmit
//                   admission is observed, not assumed
//   --publish-ms 0  nothing ever publishes and no policy is written, as on a
//                   boot refused at the CSR identity check, before the PHY poll
//                   arms: no frame in the window
//
// --speed-switch 1 runs THE SPEED SWITCH (#1032) instead, on its own build
// (speedswitch in the Makefile): the plane armed for the MII shape
// (GPTP_MII_SWITCH_P, as the AX7101's deferred live-switch export arms it,
// #1058; no shipping image builds it), its two latency pairs
// that export's (linkreset_export.py), distinct in both halves (a
// static_assert refuses a config whose pairs share one), so a pair read from
// the wrong shape fails by name. The firmware publishes 1000 Mb/s up, down,
// 100 Mb/s up, down, then 1000 Mb/s up and down twice, one down with its
// speed field a cycle before its link bit and one a cycle after. After each
// publication GPTP_LAT (0x7F0) reads the pair in force and the shadow's
// ingress correction removes that pair's ingress latency, and a published
// link-down (its speed field 0) keeps the last link's shape.
// Probes, read only (linkreset_probes.vlt): eff_link_w, which the gPTP plane's
// port enable and o_ctl_evt.link_up (the mailbox's LINK level, which the split's
// firmware MAAP, ADP and SRP follow) both are, the split building no KL_maap;
// cfg_sw_link (LINK_CTRL[0]) and linkg_est_w (the guard's estimate); and for
// the speed switch the PHC the plane reads (ptp_now_w) and the shadow's
// corrected arrival stamp (ts_arr_corr_w).
// The MAC behind the boundary is the shared launch observer
// (gptp_launch_observer.hpp), the SoC's KL_gptp_gmii_launch interface, without
// which the plane never unseals. The gPTP plane's timebase is compressed as
// the gptp leg's is (MILAN_CLK_FREQ_HZ in the Makefile, the PHC at 8 ns a
// cycle, written to PTP_INCR at reset in every run).
// Omitted: LiteEth, the PHY, the CPU and the rest of its firmware, the mailbox.

#include "../../common/verilator_harness.hpp"
#include "../../common/gptp_launch_observer.hpp"
#include "../../common/mbx_dp_fields.hpp"
#include "ctrl_plat_csr.h"
#include "ctrl_plat_io.h"
#include "ctrl_plat_policy_gen.h"
#include "Vmilan_datapath.h"
#include "Vmilan_datapath___024root.h"
#include <verilated.h>
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <string>
#include <vector>

#ifndef LINKRESET_POINT
#error "LINKRESET_POINT: the shape this model is elaborated at, 1 (1x1/1if) or 8 (8x8/1if), from the Makefile"
#endif
#define LINKRESET_SHAPE (LINKRESET_POINT == 8 ? "8x8/1if" : "1x1/1if")
#ifndef LINKRESET_CLK_HZ
#error "LINKRESET_CLK_HZ: the model's MILAN_CLK_FREQ_HZ (the Makefile's)"
#endif

//! the firmware frame --gate-reinit sends (defined with the scenario below)
std::vector<std::uint8_t> ctl_frame(std::uint8_t mark);

namespace {

constexpr std::uint32_t kLinkUp = 1u;
constexpr std::uint32_t kFullDuplex = 1u << 3;
constexpr std::uint32_t kPublished = 13u;   // link up, 1000 Mb/s, full duplex: the poll's word for the shipping PHY
constexpr std::uint32_t kPublished100 = 11u;   // link up, 100 Mb/s, full duplex (ctrl_plat_phy.h's word)
constexpr std::uint32_t kPublishedDown = 0u;   // the poll's word for a link down: its speed field reads 0
constexpr std::uint16_t kGptpLat = 0x7F0;      // A_GPTP_LAT: {ingress, egress} ns of the pair in force
constexpr std::uint64_t kCyclesPerMs = LINKRESET_CLK_HZ / 1000u;
constexpr unsigned kPhcTickNs = 8;   // the PHC's advance a cycle, GPTP_PHC_TICK_NS_P in the Makefile
constexpr std::uint16_t kCtlMarkType = 0x88B5;   // the firmware frames --gate-reinit sends, IEEE 802 local experimental
constexpr std::uint16_t kLinkCtrl = 0x71C;       // A_LINK_CTRL: [0] link qualification, [1] manual MAC reinit
constexpr std::uint16_t kEthGuard = 0x7D8;       // A_ETH_GUARD, unguarded by its magic
constexpr std::uint16_t kTxarbDiag = 0x784;      // A_TXARB_DIAG {0xA7, stall8, abort8, locked8}

struct Frame {
    std::uint64_t cycle;
    std::uint16_t ethertype;
    std::size_t bytes;
};

struct Bench {
    milan::tb::Model<Vmilan_datapath> model;
    Vmilan_datapath* dut = model.get();
    std::uint64_t cyc = 0;
    bool phy_clocks = true;
    // the SoC's word in sys, and its two-flop crossings (MultiReg) into the datapath clock
    std::uint32_t word = 0;
    //! the speed field the datapath reads, the word's unless a step skews it against the link bit
    bool speed_split = false;
    unsigned speed_field = 0;
    bool applied_mii = false;  // the MAC's separate physical clock select
    unsigned link_s1 = 0;   // the link bit's two flops
    unsigned link_s2 = 0;
    unsigned fd_s1 = 0;     // the duplex bit's
    unsigned fd_s2 = 0;
    std::vector<Frame> frames;
    std::vector<std::uint8_t> cur;
    milan::tb::GptpLaunchObserver observer{kPhcTickNs};
    //! THE GATE THROUGH A RECOVERY (--gate-reinit): the MAC sends each frame for its line time at 1000 Mb/s and
    //! flips i_ethtxend_tgl on its last octet. A frame it takes inside the link guard's reset (o_mac_reinit) is
    //! lost, and the eth side's reset (o_eth_rst) loses every frame not yet sent: their ends never come. A reset
    //! of the sys side alone keeps the frames already handed to the eth side. The MAC's input crossing
    //! (milan_soc.py, mac_tx_cdc) resets on its own copy of o_mac_reinit, released through two flops on this
    //! clock: it stays in reset for the two edges after o_mac_reinit falls, ready high, and destroys every beat
    //! it takes then. A frame that loses a beat there but keeps its last reaches the line malformed. The end of
    //! the marked firmware frame withhold_mark names is never reported, as a MAC that lost it would do.
    bool gate_mac = false;
    bool xing_q0 = false;                  // the crossing's reset synchroniser, asserted with o_mac_reinit
    bool xing_q1 = false;
    bool cur_lost = false;                 // the frame being taken lost a beat in the crossing's reset
    std::vector<std::uint8_t> cur_all;     // every octet of it, kept or lost
    unsigned malformed = 0;                // lower frames that reached the line with a beat lost
    unsigned torn_a = 0;                   // class A frames that did: the talkers are not held by the reset
    std::deque<std::uint64_t> ends;        // the cycles the frames in the MAC end
    std::deque<int> end_mark;              // and each one's firmware mark, -1 for any other frame
    int withhold_mark = -1;                // the marked frame whose end the MAC never reports
    bool withheld = false;                 // and that end has come and gone unreported
    std::vector<std::uint64_t> a_last;     // the cycle the MAC port took each class A frame's last beat
    std::uint64_t a_waits = 0;             // clocks a class A beat was offered at the MAC's mux and not taken
    std::uint64_t lower_taken = 0;         // lower frames the MAC port took
    std::uint64_t line_free = 0;           // the cycle the line is next free
    bool txend = false;
    bool was_eth = false;
    unsigned lower_in_reinit = 0;          // lower frames the MAC took inside the reset
    unsigned open_in_reinit = 0;           // clocks the gate was open inside it
    //! the firmware's control frames, a byte a clock (i_ctl_tx), and the cycle each marked one was taken
    std::deque<std::vector<std::uint8_t>> ctl_q;
    std::size_t ctl_pos = 0;
    std::uint64_t ctl_taken[256] = {};
    //! a marked firmware frame as it was offered, byte for byte, but for the source address the datapath writes
    static bool intact(const std::vector<std::uint8_t>& f) {
        const std::vector<std::uint8_t> sent = ctl_frame(f[14]);
        return f.size() == sent.size() && std::equal(f.begin(), f.begin() + 6, sent.begin()) &&
               std::equal(f.begin() + 12, f.end(), sent.begin() + 12);
    }
    static bool lower(const std::vector<std::uint8_t>& f) {
        //! class A is AVTP's AAF (0x02) and CRF (0x04), tagged or not; everything else at the boundary is gPTP or
        //! control
        const std::size_t at = f.size() > 16 && f[12] == 0x81 && f[13] == 0x00 ? 16 : 12;
        const bool avtp = f.size() > at + 2 && f[at] == 0x22 && f[at + 1] == 0xF0;
        return !(avtp && ((f[at + 2] & 0x7F) == 0x02 || (f[at + 2] & 0x7F) == 0x04));
    }
    std::uint64_t phc_ns() const {
        const auto& acc = dut->rootp->milan_datapath__DOT__ts_counter__DOT__acc;
        return (static_cast<std::uint64_t>(acc[2]) << 40) | (static_cast<std::uint64_t>(acc[1]) << 8) | (acc[0] >> 24);
    }
    std::uint64_t eff_first_up = 0;    // the effective link's first rise
    std::uint64_t sw_down = 0;         // LINK_CTRL[0] seen at 0
    std::uint64_t est_down = 0;        // the guard's estimate seen at 0
    std::uint64_t ctl_up_before = 0;   // o_ctl_evt.link_up seen up before the publication
    bool eff_seen_up = false;

    void edge() {
        //! the crossing's reset at this edge: o_mac_reinit (asserting it at once) or the synchroniser's output
        const bool xing_rst = gate_mac && (dut->o_mac_reinit || xing_q1);
        dut->i_mac_tx_xing_rst = xing_rst;
        // the PHY's clocks: alive from the first cycle (the link retained)
        dut->i_ethrx_tgl = phy_clocks ? (cyc >> 1) & 1u : 0u;
        dut->i_ethtx_tgl = phy_clocks ? (cyc >> 1) & 1u : 0u;
        dut->i_ethact_tgl = 0;
        dut->i_link_up = link_s2;
        dut->i_full_duplex = fd_s2;
        // the word's speed field, crossed inside the datapath (mac_speed_cdc)
        dut->i_mac_mii = applied_mii;
        dut->i_mac_speed = speed_split ? speed_field : (word >> 1) & 3u;
        dut->m_axis_mac_tx_tready = 1;
        dut->i_ctl_tx_valid = !ctl_q.empty();
        dut->i_ctl_tx_data = ctl_q.empty() ? 0 : ctl_q.front()[ctl_pos];
        dut->i_ctl_tx_last = !ctl_q.empty() && ctl_pos + 1 == ctl_q.front().size();
        dut->axis_clk = 0; dut->gtx_clk = 0; dut->clk_audio_i = 0; dut->clk_tdm_i = 0; dut->i_ps_clk = 0;
        dut->eval();
        const bool ctl_take = dut->i_ctl_tx_valid && dut->o_ctl_tx_ready;
        const bool reinit = dut->o_mac_reinit;
        if (xing_rst) open_in_reinit += dut->rootp->milan_datapath__DOT__mac_gate_open_w;
        a_waits += dut->rootp->milan_datapath__DOT__dpcrf_tvalid && !dut->rootp->milan_datapath__DOT__dpcrf_tready;
        // the transmit beat taken at this rising edge
        const bool take = dut->m_axis_mac_tx_tvalid && dut->m_axis_mac_tx_tready;
        const std::uint64_t data = dut->m_axis_mac_tx_tdata;
        const unsigned keep = dut->m_axis_mac_tx_tkeep;
        const bool last = dut->m_axis_mac_tx_tlast;
        dut->axis_clk = 1; dut->gtx_clk = 1; dut->clk_audio_i = 1; dut->clk_tdm_i = 1; dut->i_ps_clk = 1;
        dut->eval();
        if (gate_mac) {
            xing_q1 = reinit || xing_q0;
            xing_q0 = reinit;
        }
        if (take) {
            for (unsigned k = 0; k < 8; ++k) {
                if (!(keep & (1u << k))) continue;
                cur_all.push_back(static_cast<std::uint8_t>(data >> (8 * k)));
                if (!xing_rst) cur.push_back(static_cast<std::uint8_t>(data >> (8 * k)));
            }
            cur_lost = cur_lost || xing_rst;
            if (last) {
                const std::uint16_t type = cur.size() >= 14 ? static_cast<std::uint16_t>(cur[12] << 8 | cur[13]) : 0;
                if (type == kCtlMarkType && cur.size() > 14 && intact(cur)) ctl_taken[cur[14]] = cyc;
                const bool lo = lower(cur_all);
                if (!lo) a_last.push_back(cyc);
                lower_taken += lo;
                if (gate_mac && xing_rst) {
                    //! its last beat is lost: the frame never reaches the line, and it ends nowhere
                    lower_in_reinit += lo;
                } else if (gate_mac) {
                    (lo ? malformed : torn_a) += cur_lost;
                    // its line time: the frame, its FCS, preamble, start delimiter and gap, at 1000 Mb/s
                    const std::uint64_t octets = std::max<std::size_t>(cur.size(), 60) + 24;
                    const std::uint64_t ns = octets * 8;
                    const std::uint64_t cycles = (ns * LINKRESET_CLK_HZ + 999999999ull) / 1000000000ull;
                    line_free = std::max(line_free, cyc) + cycles;
                    ends.push_back(line_free);
                    end_mark.push_back(type == kCtlMarkType && cur.size() > 14 ? cur[14] : -1);
                }
                frames.push_back({cyc, type, cur.size()});
                observer.offer(cur, cyc);
                cur.clear();
                cur_all.clear();
                cur_lost = false;
            }
        }
        if (ctl_take && ++ctl_pos == ctl_q.front().size()) { ctl_q.pop_front(); ctl_pos = 0; }
        if (gate_mac) {
            //! the eth side's own reset loses every frame the MAC holds; a reset of the sys side alone keeps them
            const bool eth = dut->o_eth_rst;
            if (eth && !was_eth) { ends.clear(); end_mark.clear(); line_free = cyc; }
            was_eth = eth;
            if (!ends.empty() && cyc >= ends.front()) {
                const int mark = end_mark.front();
                ends.pop_front();
                end_mark.pop_front();
                if (mark >= 0 && mark == withhold_mark) { withheld = true; withhold_mark = -1; }
                else txend = !txend;
            }
            dut->i_ethtxend_tgl = txend;
        }
        observer.edge(dut, cyc, phc_ns());
        const bool mii = dut->rootp->milan_datapath__DOT__gptp_mii_w;
        shape_changes += mii != shape_mii;
        shape_mii = mii;
        // the crossings' flops on the same edge (MultiReg's two stages)
        link_s2 = link_s1; link_s1 = word & kLinkUp;
        fd_s2 = fd_s1; fd_s1 = (word & kFullDuplex) != 0u;
        ++cyc;
        observe();
    }

    //! One AXI4-Lite write of the CSR window, address and data offered together, as ctrl_plat_io.h makes it.
    void axi_write(std::uint16_t addr, std::uint32_t value) {
        dut->s_axi_awaddr = addr; dut->s_axi_awvalid = 1;
        dut->s_axi_wdata = value; dut->s_axi_wstrb = 0xF; dut->s_axi_wvalid = 1;
        dut->s_axi_bready = 1;
        bool aw = false;
        bool w = false;
        bool b = false;
        // the bound covers the CSR defaults sweep after reset, during which the window takes no access
        for (int k = 0; k < 4000 && !b; ++k) {
            dut->eval();
            const bool aw_take = dut->s_axi_awvalid && dut->s_axi_awready;
            const bool w_take = dut->s_axi_wvalid && dut->s_axi_wready;
            const bool b_take = dut->s_axi_bvalid && dut->s_axi_bready;
            edge();
            if (aw_take) { aw = true; dut->s_axi_awvalid = 0; }
            if (w_take) { w = true; dut->s_axi_wvalid = 0; }
            b = b_take;
        }
        if (!(aw && w && b)) { std::printf("FAIL CSR write at 0x%x never answered\n", addr); ++faults; }
    }
    //! One AXI4-Lite read of the CSR window.
    std::uint32_t axi_read(std::uint16_t addr) {
        dut->s_axi_araddr = addr; dut->s_axi_arvalid = 1; dut->s_axi_rready = 1;
        for (int k = 0; k < 4000; ++k) {
            dut->eval();
            const bool ar_take = dut->s_axi_arvalid && dut->s_axi_arready;
            const bool r_take = dut->s_axi_rvalid && dut->s_axi_rready;
            const std::uint32_t data = dut->s_axi_rdata;
            edge();
            if (ar_take) dut->s_axi_arvalid = 0;
            if (r_take) return data;
        }
        std::printf("FAIL CSR read at 0x%x never answered\n", addr);
        ++faults;
        return 0;
    }
    unsigned faults = 0;

    std::uint64_t published_at = 0;   // the publication's cycle, 0 for none
    bool shape_mii = false;           // the plane's shape in force at the last edge (gptp_mii_w)
    unsigned shape_changes = 0;       // and how often it changed
    void observe() {
        const auto* r = dut->rootp;
        const bool eff = r->milan_datapath__DOT__eff_link_w;
        if (eff && !eff_seen_up) { eff_seen_up = true; eff_first_up = cyc; }
        if (!r->milan_datapath__DOT__cfg_sw_link && !sw_down) sw_down = cyc ? cyc : 1;
        if (!r->milan_datapath__DOT__linkg_est_w && !est_down && dut->axis_resetn) est_down = cyc;
        const bool ctl_up = milan::tb::get(dut->o_ctl_evt, milan::tb::mbx_evt_dp_t::link_up);
        if (ctl_up && (published_at == 0 || cyc < published_at) && !ctl_up_before) ctl_up_before = cyc;
    }
};

std::uint64_t arg(int argc, char** argv, const char* name, std::uint64_t fallback) {
    for (int k = 1; k + 1 < argc; ++k) {
        if (std::strcmp(argv[k], name) == 0) return std::strtoull(argv[k + 1], nullptr, 0);
    }
    return fallback;
}

Bench* current = nullptr;
//! The CSR window's base in ctrl_plat_io.h's addresses: the window at 0, as the bench passes it.
constexpr std::uintptr_t kCsr = 0;

}  // namespace

// ctrl_plat_io.h: the datapath's CSR window; nothing else is addressed before the PHY poll arms
extern "C" std::uint32_t ctrl_plat_io_read32(std::uintptr_t address) {
    return current->axi_read(static_cast<std::uint16_t>(address - kCsr));
}

extern "C" void ctrl_plat_io_write32(std::uintptr_t address, std::uint32_t value) {
    current->axi_write(static_cast<std::uint16_t>(address - kCsr), value);
}

//! THE SPEED SWITCH (#1032): the ingress latency the shadow removes from the PHC now, from its probes.
std::uint64_t ingress_removed(const Vmilan_datapath* dut) {
    const auto* r = dut->rootp;
    return r->milan_datapath__DOT__ptp_now_w - r->milan_datapath__DOT__g_gptp_plane__DOT__u_gptp_shadow__DOT__ts_arr_corr_w;
}

//! THE SPEED SWITCH's run: each publication, then the pair GPTP_LAT reads and the ingress the shadow removes.
int speed_switch(Bench& b, milan::tb::Checker& check) {
#if defined(SPEEDSWITCH_GMII_INGRESS_NS) && defined(SPEEDSWITCH_MII_INGRESS_NS)
    constexpr std::uint32_t gmii = SPEEDSWITCH_GMII_INGRESS_NS << 16 | SPEEDSWITCH_GMII_EGRESS_NS;
    constexpr std::uint32_t mii = SPEEDSWITCH_MII_INGRESS_NS << 16 | SPEEDSWITCH_MII_EGRESS_NS;
    static_assert(SPEEDSWITCH_GMII_INGRESS_NS != SPEEDSWITCH_MII_INGRESS_NS &&
                      SPEEDSWITCH_GMII_EGRESS_NS != SPEEDSWITCH_MII_EGRESS_NS,
                  "the export's two pairs must differ in both halves, or a pair read from the wrong shape passes");
    //! skew: the cycles the down word's speed field reaches the datapath before (+1) or after (-1) its link bit
    struct Step {
        std::uint32_t word;
        bool mii;
        int skew;
        const char* what;
    };
    const Step steps[] = {
        {b.word, false, 0, "from reset, before any publication: the GMII pair"},
        {kPublished, false, 0, "1000 Mb/s published up: the GMII pair"},
        {kPublishedDown, false, 0, "1000 Mb/s published down: its GMII shape held"},
        {kPublished100, true, 0, "100 Mb/s published up: the MII pair"},
        {kPublishedDown, true, 0, "100 Mb/s published down: its MII shape held"},
        {kPublished, false, 0, "1000 Mb/s published up again: the GMII pair"},
        {3u, false, 0, "refused 100-half word: GMII remains applied"},
        {kPublishedDown, false, 1, "1000 Mb/s down, its speed field a cycle before its link: the GMII shape held"},
        {kPublished, false, 0, "1000 Mb/s published up a third time: the GMII pair"},
        {kPublishedDown, false, -1, "1000 Mb/s down, its speed field a cycle after its link: the GMII shape held"},
    };
    for (const Step& s : steps) {
        if (s.skew != 0) {
            // the word's two fields cross apart: the speed field one cycle early, or the link bit
            b.speed_split = true;
            b.speed_field = s.skew > 0 ? (s.word >> 1) & 3u : (b.word >> 1) & 3u;
            if (s.skew > 0) b.edge(); else { b.word = s.word; b.edge(); }
            b.speed_field = (s.word >> 1) & 3u;
        }
        b.applied_mii = s.mii;
        b.word = s.word;
        for (std::uint64_t k = 0; k < kCyclesPerMs; ++k) b.edge();   // the crossings settle within a millisecond
        b.speed_split = false;
        const std::uint32_t pair = s.mii ? mii : gmii;
        std::printf("SPEED word %u: GPTP_LAT 0x%08x, ingress removed %llu ns\n", s.word, b.axi_read(kGptpLat),
                    static_cast<unsigned long long>(ingress_removed(b.dut)));
        check.hex((std::string("GPTP_LAT, ") + s.what).c_str(), b.axi_read(kGptpLat), pair);
        check.dec((std::string("the shadow removes the ingress latency in force, ") + s.what).c_str(),
                  ingress_removed(b.dut), pair >> 16);
    }
    // GMII to MII at the 100 Mb/s link, back at the next 1000 Mb/s one: no other edge, no transient at a crossing
    check.dec("the plane's shape changes only where the published speed changes", b.shape_changes, 2);
    return check.report();
#else
    (void)b;
    (void)check;
    std::printf("FAIL --speed-switch: this model is not the speedswitch build (no SPEEDSWITCH_* pairs)\n");
    return 2;
#endif
}

//! A firmware frame for --gate-reinit: broadcast, the local experimental ethertype, `mark` its first payload octet.
std::vector<std::uint8_t> ctl_frame(std::uint8_t mark) {
    std::vector<std::uint8_t> f(64, 0);
    for (int k = 0; k < 6; ++k) f[k] = 0xFF;
    f[6] = 0x02;
    f[12] = kCtlMarkType >> 8;
    f[13] = kCtlMarkType & 0xFF;
    f[14] = mark;
    return f;
}

//! THE GATE THROUGH A RECOVERY (#1137): the link guard's reset in both of its phases, eth_rst high (HOLD) and
//! released with the reset still held (SETTLE). A firmware frame is offered as each phase starts, the SETTLE one so
//! that it is whole at the boundary about 600 clocks before the release, and a
//! second one 8 clocks after the release. No lower frame may enter the MAC inside the reset: its gate holds them
//! until the release, so a frame the reset loses can never close the gate on a phantom. Each frame then leaves
//! within its gap after the release, lane 6 of A_TXARB_DIAG reports no lost frame, and no merge behind the gate
//! reports the reset's hold as a stall. Then lane 6 through a lost end, its late end and a recovery; class A
//! ending on each edge -1 to +3 of a release, two lower frames behind it; the datapath's reset clearing lane 6; and
//! the quarantine a reset of the sys side alone leaves, under class A. Each stage is a function below; gate_reinit runs them in that order.

constexpr std::uint64_t kCap = 64000000;   //!< 6.4 s: well past an episode at this clock

//! one manual episode of the guard: the write that starts it to its reset's release
std::uint64_t gate_episode(Bench& b) {
    b.axi_write(kLinkCtrl, 3u);
    b.axi_write(kLinkCtrl, 1u);
    const std::uint64_t start = b.cyc;
    while (b.cyc - start < kCap && !b.dut->o_mac_reinit) b.edge();
    while (b.cyc - start < kCap && b.dut->o_mac_reinit) b.edge();
    return b.cyc;
}

//! HOLD and SETTLE, each with a frame offered in it and one after it, then a full control lane through a reset
void gate_phases(Bench& b, milan::tb::Checker& check) {
    //! the episode's eth_rst release to its reset's release, measured in HOLD's arm for SETTLE's
    std::uint64_t settle_len = 0;
    for (int arm = 0; arm < 2; ++arm) {
        const char* phase = arm == 0 ? "HOLD" : "SETTLE";
        const std::uint8_t first = static_cast<std::uint8_t>(0x10 + arm);
        const std::uint8_t second = static_cast<std::uint8_t>(0x20 + arm);
        const unsigned lower0 = b.lower_in_reinit;
        const unsigned open0 = b.open_in_reinit;
        b.axi_write(kLinkCtrl, 3u);
        b.axi_write(kLinkCtrl, 1u);
        const std::uint64_t start = b.cyc;
        while (b.cyc - start < kCap && !(b.dut->o_mac_reinit && b.dut->o_eth_rst)) b.edge();
        if (arm == 0) b.ctl_q.push_back(ctl_frame(first));
        while (b.cyc - start < kCap && b.dut->o_eth_rst) b.edge();
        const std::uint64_t eth_fall = b.cyc;
        if (arm == 1) {
            while (b.cyc - eth_fall + 700 < settle_len) b.edge();
            b.ctl_q.push_back(ctl_frame(first));
        }
        while (b.cyc - start < kCap && b.dut->o_mac_reinit) b.edge();
        const std::uint64_t fall = b.cyc;
        if (arm == 0) settle_len = fall - eth_fall;
        for (int k = 0; k < 8; ++k) b.edge();
        b.ctl_q.push_back(ctl_frame(second));
        const std::uint64_t offered = b.cyc;
        for (std::uint64_t k = 0; k < kCyclesPerMs; ++k) b.edge();
        const std::uint64_t t1 = b.ctl_taken[first];
        const std::uint64_t t2 = b.ctl_taken[second];
        std::printf("GATE %s: reset %.3f ms, its SETTLE %llu clocks; frame offered in it taken %lld clocks after the "
                    "release, the next %lld clocks after its offer; lower frames inside the reset %u, gate open %u "
                    "clocks\n", phase, static_cast<double>(fall - start) / kCyclesPerMs,
                    static_cast<unsigned long long>(fall - eth_fall), static_cast<long long>(t1) - static_cast<long long>(fall),
                    static_cast<long long>(t2) - static_cast<long long>(offered), b.lower_in_reinit - lower0,
                    b.open_in_reinit - open0);
        const std::string at = std::string(" (") + phase + ")";
        check.that(("the guard's reset ran and fell" + at).c_str(), fall - start < kCap && fall > eth_fall);
        check.dec(("no lower frame enters the MAC inside the reset" + at).c_str(), b.lower_in_reinit - lower0, 0);
        check.dec(("the gate is closed on every clock of the reset and its crossing's" + at).c_str(),
                  b.open_in_reinit - open0, 0);
        //! after the release: the frame the reset held leaves first, then the next after the gasket's gap
        //! (CTL_IFG_GAP_CYCLES_P, 512 clocks), each within its fill
        check.that(("the frame offered inside the reset leaves after its release" + at).c_str(), t1 >= fall);
        check.that(("and within 64 clocks of it" + at).c_str(), t1 >= fall && t1 - fall <= 64);
        check.that(("the next frame leaves within the gap and its fill" + at).c_str(),
                   t2 > offered && t2 - offered <= 512 + 64 + 64);
    }
    //! a full control lane through a reset: more frames than the frame FIFO's 256 beats hold, offered as HOLD
    //! starts, so ctl_tx_mux too is refused through the reset; every one leaves after it
    {
        constexpr unsigned kFrames = 40;   // 320 beats
        b.axi_write(kLinkCtrl, 3u);
        b.axi_write(kLinkCtrl, 1u);
        const std::uint64_t start = b.cyc;
        while (b.cyc - start < kCap && !(b.dut->o_mac_reinit && b.dut->o_eth_rst)) b.edge();
        for (unsigned k = 0; k < kFrames; ++k) b.ctl_q.push_back(ctl_frame(static_cast<std::uint8_t>(0x40 + k)));
        while (b.cyc - start < kCap && b.dut->o_mac_reinit) b.edge();
        const std::uint64_t fall = b.cyc;
        for (std::uint64_t k = 0; k < 5 * kCyclesPerMs; ++k) b.edge();
        unsigned after = 0;
        for (unsigned k = 0; k < kFrames; ++k) after += b.ctl_taken[0x40 + k] >= fall;
        std::printf("GATE FULL: %u of %u frames left after the reset's release\n", after, kFrames);
        check.dec("a full control lane through a reset: every frame leaves after it", after, kFrames);
    }
    const std::uint32_t diag = b.axi_read(kTxarbDiag);
    std::printf("GATE A_TXARB_DIAG 0x%08x\n", diag);
    check.dec("lane 6 reports no lost frame (A_TXARB_DIAG bit 14, the gate's timeout)", (diag >> 14) & 1u, 0);
    check.dec("lane 6 is not stuck (A_TXARB_DIAG bit 6)", (diag >> 6) & 1u, 0);
    //! the merges behind the gate pause their watchdogs through the reset that holds them
    check.hex("no merge reports a stall through the resets (A_TXARB_DIAG [23:16])", (diag >> 16) & 0xFFu, 0);
}

//! a lower frame whose end the MAC never reports: A_TXARB_DIAG as soon as lane 6 reads the gate stuck. It is
//! polled for at a tenth of a millisecond, so the closure stays far inside the merges' watchdog windows.
std::uint32_t gate_lose_end(Bench& b, std::uint8_t mark) {
    b.withhold_mark = mark;
    b.ctl_q.push_back(ctl_frame(mark));
    std::uint32_t d = b.axi_read(kTxarbDiag);
    const std::uint64_t t0 = b.cyc;
    while (b.cyc - t0 < 20 * kCyclesPerMs && !((d >> 6) & 1u)) {
        for (std::uint64_t k = 0; k < kCyclesPerMs / 10; ++k) b.edge();
        d = b.axi_read(kTxarbDiag);
    }
    return d;
}

//! LANE 6: a lower frame whose end the MAC never reports holds the gate past its timeout. Lane 6's lock bit (6)
//! reads 1 while the gate stays closed and its abort bit (14) latches; the late end opens the gate, a reset of the
//! sys side alone does not, and the next recovery does.
void gate_lost_ends(Bench& b, milan::tb::Checker& check) {
    const std::uint32_t held = gate_lose_end(b, 0x81);
    const bool lost = b.withheld;
    b.txend = !b.txend;   // the end comes, late
    b.withheld = false;
    for (std::uint64_t k = 0; k < kCyclesPerMs; ++k) b.edge();
    const std::uint32_t late = b.axi_read(kTxarbDiag);
    const std::uint32_t held2 = gate_lose_end(b, 0x82);
    b.withheld = false;
    //! a reset of the sys side alone: the guard disabled (LINK_CTRL[2]), LINK_CTRL[1] held 200 clocks
    b.axi_write(kLinkCtrl, 5u);
    b.axi_write(kLinkCtrl, 7u);
    for (int k = 0; k < 10; ++k) b.edge();
    const bool sys_only = b.dut->o_mac_reinit && !b.dut->o_eth_rst;
    for (int k = 0; k < 190; ++k) b.edge();
    b.axi_write(kLinkCtrl, 5u);
    for (std::uint64_t k = 0; k < kCyclesPerMs; ++k) b.edge();
    const std::uint32_t after_sys = b.axi_read(kTxarbDiag);
    b.axi_write(kLinkCtrl, 1u);
    gate_episode(b);
    for (std::uint64_t k = 0; k < kCyclesPerMs; ++k) b.edge();
    const std::uint32_t recovered = b.axi_read(kTxarbDiag);
    b.ctl_q.push_back(ctl_frame(0x83));
    const std::uint64_t offered = b.cyc;
    for (std::uint64_t k = 0; k < kCyclesPerMs; ++k) b.edge();
    std::printf("GATE LANE 6: a lost end 0x%08x, its late end 0x%08x, a second lost end 0x%08x, after a sys-only "
                "reset 0x%08x, after a recovery 0x%08x\n", held, late, held2, after_sys, recovered);
    check.that("the MAC model lost the marked frame's end", lost);
    check.dec("a lost end: lane 6 reads the gate stuck (A_TXARB_DIAG bit 6)", (held >> 6) & 1u, 1);
    check.dec("a lost end: lane 6 latches its timeout (A_TXARB_DIAG bit 14)", (held >> 14) & 1u, 1);
    check.dec("the late end opens the gate (bit 6 clears)", (late >> 6) & 1u, 0);
    check.dec("the timeout stays latched after it (bit 14)", (late >> 14) & 1u, 1);
    check.dec("a second lost end: lane 6 reads the gate stuck again (bit 6)", (held2 >> 6) & 1u, 1);
    check.that("LINK_CTRL[1] with the guard disabled resets the sys side alone", sys_only);
    check.dec("a sys-only reset leaves the gate stuck (bit 6)", (after_sys >> 6) & 1u, 1);
    check.dec("the next recovery opens the gate (bit 6 clears)", (recovered >> 6) & 1u, 0);
    check.that("a frame offered after that recovery leaves within the gap and its fill",
               b.ctl_taken[0x83] > offered && b.ctl_taken[0x83] - offered <= 512 + 64 + 64);
}

//! class A on: the AAF talker enabled (AAF_CTRL[0]) and opened by its diagnostic bypass (AAF_CTRL[1]), MAAP off: the
//! split builds no MAAP of its own to claim the address its gate would wait for. Whether it flows, from a0 on.
bool gate_talker_on(Bench& b, std::size_t& a0) {
    b.axi_write(CTRL_PLAT_CSR_MAAP_CTRL, b.axi_read(CTRL_PLAT_CSR_MAAP_CTRL) & ~1u);
    b.axi_write(CTRL_PLAT_CSR_AAF_CTRL, b.axi_read(CTRL_PLAT_CSR_AAF_CTRL) | 3u);
    for (std::uint64_t k = 0; k < 5 * kCyclesPerMs; ++k) b.edge();
    a0 = b.a_last.size();
    for (std::uint64_t k = 0; k < 5 * kCyclesPerMs; ++k) b.edge();
    return b.a_last.size() >= a0 + 2;
}

//! THE QUARANTINE: LINK_CTRL[1] held 200 clocks with the guard disabled, a reset of the sys side alone, and
//! A_TXARB_DIAG as soon as it has ended
std::uint32_t gate_sys_only(Bench& b, bool& sys_only) {
    b.axi_write(kLinkCtrl, 7u);
    for (int k = 0; k < 10; ++k) b.edge();
    sys_only = b.dut->o_mac_reinit && !b.dut->o_eth_rst;
    for (int k = 0; k < 190; ++k) b.edge();
    b.axi_write(kLinkCtrl, 5u);
    return b.axi_read(kTxarbDiag);
}

//! A firmware frame is in the MAC, counted, its end never to come, when such a reset starts, before the gate's
//! timeout and with class A flowing: its frames go on ending and none of their ends is that frame's. From the
//! reset's end lane 6 reads the gate closed (bit 6) and reported (bit 14), no lower frame enters the MAC and class A
//! waits for nothing, through a second such reset too, until an episode with the guard on. Run from the datapath's
//! reset, so bit 14 is this reset's.
void gate_quarantine(Bench& b, milan::tb::Checker& check) {
    std::size_t a0 = 0;
    check.that("quarantine: class A flows", gate_talker_on(b, a0));
    const std::uint32_t before = b.axi_read(kTxarbDiag);
    b.axi_write(kLinkCtrl, 5u);
    //! offered right behind a class A frame, so the reset starts before the next one ends
    const std::size_t seen = b.a_last.size();
    const std::uint64_t t0 = b.cyc;
    while (b.cyc - t0 < kCyclesPerMs && b.a_last.size() == seen) b.edge();
    b.withheld = false;
    b.withhold_mark = 0x91;
    b.ctl_q.push_back(ctl_frame(0x91));
    while (b.cyc - t0 < 2 * kCyclesPerMs && !b.ctl_taken[0x91]) b.edge();
    const std::uint64_t lower0 = b.lower_taken;
    const std::size_t a_at = b.a_last.size();
    bool one = false;
    const std::uint32_t at_once = gate_sys_only(b, one);
    const bool counted = b.ctl_taken[0x91] != 0 && b.withheld && b.a_last.size() <= a_at + 1;
    const std::uint64_t waits0 = b.a_waits;
    const std::size_t a1 = b.a_last.size();
    b.ctl_q.push_back(ctl_frame(0x92));
    b.ctl_q.push_back(ctl_frame(0x93));
    //! a millisecond: nine of this build's gate timeouts
    for (std::uint64_t k = 0; k < kCyclesPerMs; ++k) b.edge();
    const std::uint32_t later = b.axi_read(kTxarbDiag);
    bool two = false;
    gate_sys_only(b, two);
    for (std::uint64_t k = 0; k < kCyclesPerMs; ++k) b.edge();
    const std::uint32_t second = b.axi_read(kTxarbDiag);
    const std::size_t a_frames = b.a_last.size() - a1;
    const std::uint64_t waits = b.a_waits - waits0;
    const std::uint64_t entered = b.lower_taken - lower0;
    b.axi_write(kLinkCtrl, 1u);
    const std::uint64_t fall = gate_episode(b);
    for (std::uint64_t k = 0; k < kCyclesPerMs; ++k) b.edge();
    const std::uint32_t recovered = b.axi_read(kTxarbDiag);
    std::printf("GATE QUARANTINE: before 0x%08x, after a sys-only reset 0x%08x, a millisecond on 0x%08x, after a second "
                "one 0x%08x, after a recovery 0x%08x; meanwhile %zu class A frames, their beats held %llu clocks, "
                "%llu lower frames; the held ones taken %lld and %lld clocks after the recovery\n", before, at_once,
                later, second, recovered, a_frames, static_cast<unsigned long long>(waits),
                static_cast<unsigned long long>(entered),
                static_cast<long long>(b.ctl_taken[0x92]) - static_cast<long long>(fall),
                static_cast<long long>(b.ctl_taken[0x93]) - static_cast<long long>(fall));
    check.hex("quarantine: lane 6 clear before it (A_TXARB_DIAG bits 6 and 14)", before & 0x4040u, 0);
    check.that("quarantine: a lower frame is counted, its end lost, as the reset starts", counted);
    check.that("quarantine: both resets hold the sys side alone", one && two);
    check.hex("quarantine: lane 6 closed and reported at once after a sys-only reset (bits 6 and 14)",
              at_once & 0x4040u, 0x4040u);
    check.hex("quarantine: and still so a millisecond on, class A ending meanwhile", later & 0x4040u, 0x4040u);
    check.hex("quarantine: and after a second sys-only reset", second & 0x4040u, 0x4040u);
    check.dec("quarantine: no lower frame enters the MAC", static_cast<long long>(entered), 0);
    check.that("quarantine: class A flows through it", a_frames >= 8);
    check.dec("quarantine: no class A beat waits", static_cast<long long>(waits), 0);
    check.dec("quarantine: a recovery opens the gate (bit 6 clears)", (recovered >> 6) & 1u, 0);
    check.that("quarantine: the lower frames held through it leave within the gap and their fill of the recovery",
               b.ctl_taken[0x92] >= fall && b.ctl_taken[0x93] > b.ctl_taken[0x92] &&
                   b.ctl_taken[0x93] - fall <= 2 * (512 + 64 + 64));
}

//! CLASS A AT THE CROSSING'S RELEASE: the talkers are not held by the reset, so a class A frame's last beat can
    //! land on any edge around the release. The crossing destroys what it takes on the two edges after
    //! o_mac_reinit falls; the gate must count none of it, or its count stays one too high and the second of two
    //! lower frames behind it never leaves. Each episode below starts so that a class A last beat lands on edge d
    //! of the release, d = -1 to +3: the talker's cadence runs through the reset, so each miss moves the next
    //! episode's start by its error. The release moves in steps of two clocks, so an odd miss instead aims at a
    //! frame one more period on, whose phase against that step is another. Two firmware frames follow it.
void gate_class_a(Bench& b, milan::tb::Checker& check) {
    std::size_t a0 = 0;
    const bool a_flows = gate_talker_on(b, a0);
    check.that("class A flows (the AAF talker, enabled and opened by AAF_CTRL[1:0])", a_flows);
    if (!a_flows) return;
    const long long period = static_cast<long long>(b.a_last.back() - b.a_last[a0]) /
                             static_cast<long long>(b.a_last.size() - 1 - a0);
    //! the class A last beat nearest edge d of a release, as its offset from the release
    auto nearest = [&](std::uint64_t fall, int d) -> long long {
        long long best = 1ll << 40;
        for (const std::uint64_t t : b.a_last) {
            const long long o = static_cast<long long>(t) - static_cast<long long>(fall);
            if (std::llabs(o - d) < std::llabs(best - d)) best = o;
        }
        return best;
    };
    long long shift = 0;
    for (int d = -1; d <= 3; ++d) {
        long long off = 1ll << 40;
        std::uint64_t fall = 0;
        int tries = 0;
        long long ahead = 1;
        for (; tries < 16 && off != d; ++tries) {
            // a start some periods after the last frame, moved by what the episodes before missed by
            const long long base = static_cast<long long>(b.a_last.back()) + ahead * period;
            while (static_cast<long long>(b.cyc) < base + shift - d) b.edge();
            fall = gate_episode(b);
            for (int k = 0; k < 64; ++k) b.edge();
            off = nearest(fall, d);
            if (off != d) {
                std::printf("GATE CLASS A at %+d, episode %d: the nearest class A last beat at %+lld of the "
                            "release\n", d, tries + 1, off);
                if ((off - d) % 2 != 0) ahead = ahead % 7 + 1;
                else if (std::llabs(off - d) < period) shift += off - d;
            }
        }
        const std::uint8_t m1 = static_cast<std::uint8_t>(0xA0 + 2 * (d + 1));
        const std::uint8_t m2 = static_cast<std::uint8_t>(m1 + 1);
        b.ctl_q.push_back(ctl_frame(m1));
        b.ctl_q.push_back(ctl_frame(m2));
        for (std::uint64_t k = 0; k < 2 * kCyclesPerMs; ++k) b.edge();
        const std::uint32_t dg = b.axi_read(kTxarbDiag);
        const long long t1 = static_cast<long long>(b.ctl_taken[m1]) - static_cast<long long>(fall);
        const long long t2 = static_cast<long long>(b.ctl_taken[m2]) - static_cast<long long>(fall);
        std::printf("GATE CLASS A at %+d: its last beat at %+lld of the release after %d episodes; the firmware "
                    "frames behind it taken %+lld and %+lld clocks after the release; lane 6 %u\n", d, off, tries,
                    t1, t2, (dg >> 6) & 1u);
        const std::string at = std::string(" (class A at ") + (d < 0 ? "" : "+") + std::to_string(d) + ")";
        check.that(("a class A last beat lands on that edge of the release" + at).c_str(), off == d);
        check.that(("both firmware frames behind it leave within 2 ms" + at).c_str(),
                   t1 >= 0 && t2 > t1 && t2 < static_cast<long long>(2 * kCyclesPerMs));
        check.dec(("the gate is not left stuck (A_TXARB_DIAG bit 6)" + at).c_str(), (dg >> 6) & 1u, 0);
    }
}

int gate_reinit(Bench& b, milan::tb::Checker& check, std::uint64_t boot_ms, std::uint64_t publish_ms) {
    b.gate_mac = true;
    std::uint32_t version = 0;
    while (b.cyc < boot_ms * kCyclesPerMs) b.edge();
    const bool identity = ctrl_plat_csr_identity(kCsr, &version);
    const struct ctrl_plat_policy policy = CTRL_PLAT_POLICY_INIT;
    if (identity) ctrl_plat_csr_policy(kCsr, &policy);
    while (b.cyc < publish_ms * kCyclesPerMs) b.edge();
    b.word = kPublished;
    for (std::uint64_t k = 0; k < 2 * kCyclesPerMs; ++k) b.edge();
    check.that("the boot's identity check passes", identity);
    check.that("the effective link is up before the recoveries", b.eff_seen_up);
    b.axi_write(kEthGuard, 0x554E4C4Bu);
    gate_phases(b, check);
    gate_lost_ends(b, check);
    gate_class_a(b, check);
    std::printf("GATE class A frames that reached the line with a beat the crossing's reset destroyed: %u (the "
                "talkers are not held by the reset)\n", b.torn_a);
    check.dec("no lower frame reaches the line with a beat the crossing's reset destroyed", b.malformed, 0);
    //! the register is forensics: only the datapath's reset clears lane 6's abort bit
    b.dut->axis_resetn = 0; b.dut->gtx_resetn = 0;
    for (int k = 0; k < 64; ++k) b.edge();
    b.dut->axis_resetn = 1; b.dut->gtx_resetn = 1;
    for (std::uint64_t k = 0; k < 2 * kCyclesPerMs; ++k) b.edge();
    const std::uint32_t cleared = b.axi_read(kTxarbDiag);
    std::printf("GATE A_TXARB_DIAG after the datapath's reset 0x%08x\n", cleared);
    check.dec("the datapath's reset clears lane 6 (A_TXARB_DIAG bits 6 and 14)",
              ((cleared >> 6) & 1u) | ((cleared >> 14) & 1u), 0);
    //! the boot's writes again, and what the reset cut in the harness's sources
    b.cur.clear();
    b.cur_all.clear();
    b.cur_lost = false;
    b.ctl_q.clear();
    b.ctl_pos = 0;
    b.axi_write(0x504, kPhcTickNs << 24);
    ctrl_plat_csr_policy(kCsr, &policy);
    b.axi_write(kEthGuard, 0x554E4C4Bu);
    gate_quarantine(b, check);
    check.dec("every CSR access answered", b.faults, 0);
    return check.report();
}

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    const std::uint32_t reset_word = static_cast<std::uint32_t>(arg(argc, argv, "--word-reset", 0x100));
    const std::uint64_t publish_ms = arg(argc, argv, "--publish-ms", 1500);
    const std::uint64_t boot_ms = arg(argc, argv, "--boot-ms", 3);
    const std::uint64_t window_ms = arg(argc, argv, "--window-ms", 1600);
    const bool switching = arg(argc, argv, "--speed-switch", 0) != 0;
    const bool gating = arg(argc, argv, "--gate-reinit", 0) != 0;
    std::string label = std::string(switching ? "speedswitch " : gating ? "gatereinit " : "linkreset ") +
                        LINKRESET_SHAPE + (switching || gating ? "" : publish_ms ? " published" : " refused");
    milan::tb::Checker check{label.c_str()};
    if (reset_word > 15u) {
        std::printf("FAIL --word-reset: the word's reset (mac_link_status.py) is required\n");
        return 2;
    }
    Bench b;
    current = &b;
    b.phy_clocks = arg(argc, argv, "--phy-clocks", 1) != 0;
    Vmilan_datapath* dut = b.dut;
    // configuration: every register at its initial value, the word at its reset, the crossings' flops at 0
    b.word = reset_word;
    dut->axis_resetn = 0; dut->gtx_resetn = 0;
    dut->i_mmcm_locked = 1;
    dut->s_axi_awvalid = 0; dut->s_axi_wvalid = 0; dut->s_axi_arvalid = 0; dut->s_axi_bready = 1; dut->s_axi_rready = 1;
    dut->s_axis_mac_rx_tvalid = 0;
    milan::tb::GptpLaunchObserver::tie_off(dut);
    const std::uint64_t published_at = publish_ms * kCyclesPerMs;
    b.published_at = published_at;
    for (int k = 0; k < 64; ++k) b.edge();
    dut->axis_resetn = 1; dut->gtx_resetn = 1;
    // the compressed timebase: the PHC at kPhcTickNs a cycle (PTP_INCR, ns in [31:24]), as the gptp leg sets it
    b.axi_write(0x504, kPhcTickNs << 24);
    if (switching) return speed_switch(b, check);
    if (gating) return gate_reinit(b, check, boot_ms, publish_ms);
    const std::uint64_t end = window_ms * kCyclesPerMs;
    const std::uint64_t boot_at = boot_ms * kCyclesPerMs;
    bool booted = false;
    bool identity = false;
    std::uint64_t policy_done = 0;
    while (b.cyc < end) {
        if (publish_ms != 0 && b.cyc >= published_at && b.word != kPublished) b.word = kPublished;
        if (publish_ms != 0 && !booted && b.cyc >= boot_at) {
            // ctrl_plat_boot's steps before the PHY poll arms: the identity check, then the policy
            booted = true;
            std::uint32_t version = 0;
            identity = ctrl_plat_csr_identity(kCsr, &version);
            const struct ctrl_plat_policy policy = CTRL_PLAT_POLICY_INIT;
            if (identity) ctrl_plat_csr_policy(kCsr, &policy);
            policy_done = b.cyc;
            std::printf("BOOT identity %s VERSION 0x%08x, policy written by %.3f ms\n", identity ? "ok" : "refused",
                        version, static_cast<double>(policy_done) / kCyclesPerMs);
            continue;
        }
        b.edge();
    }
    // the publication's crossing: two flops, then the datapath's own registering of its effective link
    const std::uint64_t crossed = published_at + 2u;
    std::size_t before = 0;
    std::size_t after = 0;
    for (const Frame& f : b.frames) (publish_ms == 0 || f.cycle < crossed ? before : after) += 1u;
    std::printf("SHAPE %s word reset %u publish %llu ms window %llu ms (%llu cycles/ms)\n", LINKRESET_SHAPE,
                reset_word, static_cast<unsigned long long>(publish_ms), static_cast<unsigned long long>(window_ms),
                static_cast<unsigned long long>(kCyclesPerMs));
    for (std::size_t k = 0; k < b.frames.size() && k < 6; ++k) {
        std::printf("FRAME %zu at %.3f ms ethertype 0x%04x %zu bytes\n", k,
                    static_cast<double>(b.frames[k].cycle) / kCyclesPerMs, b.frames[k].ethertype, b.frames[k].bytes);
    }
    {
        std::vector<std::pair<std::uint16_t, unsigned>> types;
        for (const Frame& f : b.frames) {
            bool found = false;
            for (auto& t : types) {
                if (t.first == f.ethertype) { ++t.second; found = true; }
            }
            if (!found) types.push_back({f.ethertype, 1u});
        }
        for (const auto& t : types) std::printf("ETHERTYPE 0x%04x %u frames\n", t.first, t.second);
    }
    std::printf("EFF first up at %s ms; LINK_CTRL[0] %s; guard estimate %s\n",
                b.eff_seen_up ? std::to_string(static_cast<double>(b.eff_first_up) / kCyclesPerMs).c_str() : "never",
                b.sw_down ? "fell" : "1 throughout", b.est_down ? "fell" : "1 throughout");
    std::printf("FRAMES before the publication %zu, after %zu\n", before, after);
    check.dec("every CSR access of the boot answered", b.faults, 0);
    if (publish_ms != 0) {
        check.that("the boot's identity check passes on the split datapath", identity);
        check.that("the policy is written before the publication", booted && policy_done < published_at);
    }
    // the other two factors of the effective link qualify throughout: only the word holds it down
    check.that("LINK_CTRL[0] qualifies the link throughout (its reset, 1)", b.sw_down == 0);
    check.that("the link guard's estimate qualifies the link throughout (the PHY's clocks retained)", b.est_down == 0);
    check.dec("no frame crosses the MAC boundary before the firmware's publication", before, 0);
    check.that("the effective link (the gPTP port enable, the mailbox LINK) stays down before the publication",
               publish_ms == 0 ? !b.eff_seen_up : (!b.eff_seen_up || b.eff_first_up >= crossed));
    check.dec("o_ctl_evt.link_up, the mailbox's LINK level, stays down before the publication", b.ctl_up_before, 0);
    if (publish_ms != 0) {
        check.that("the effective link rises with the publication", b.eff_seen_up && b.eff_first_up <= crossed + 4u);
        check.that("frames follow the publication within the window (transmit admitted)", after > 0);
    }
    return check.report();
}
