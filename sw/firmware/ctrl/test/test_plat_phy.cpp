// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// test_plat_phy.cpp - the split platform's PHY poll (#919; plat/ctrl_plat_phy.c)
// on a pin-level Clause-22 peer behind the host bus (phy_peer.hpp), the
// release's phy_link_tick cases (sw/firmware/nvm_hosttest/phy_host.c) and the
// split's own: one frame a call, THE STEP's admission, the owed report.
//
//   P1  no PHY found: one address probed a call, each miss publishing link
//       down, at once again, until PHYID1 answers; never a scan in one call
//   P2  THE PACE: a poll starts CTRL_PLAT_PHY_POLL_US after the last one
//       started, the release's PHY_POLL_NS, and none before
//   P3  a loss latched while the link was published up is published first,
//       link down, and the second BMSR read publishes the current state in
//       the same poll; a sustained loss publishes link down until it ends
//   P4  the resolved mode: 1000BASE-T full, 100BASE-TX full on a 10/100 PHY,
//       incomplete negotiation and a master-slave fault, each the release's
//       word (the forced modes are P23's); 1000BASE-T half duplex is link
//       down (THE FULL DUPLEX RULE, P35), and so are 100BASE-TX half duplex and
//       10 Mb/s on a 10/100 PHY (THE RATE FLOOR, P43)
//   P5  an unacknowledged read, a NAKed register and an all-ones BMSR are
//       link down, never a mode
//   P6  every frame a Clause-22 read of the release's registers in its order,
//       its preamble and command driven and its turnaround and data released
//   P7  one frame a call, and only with CTRL_PLAT_PHY_STEP_US left before the
//       deadline; a call without that room takes none and owes it
//   P8  the owed report: true while a poll owes a frame, false once it has
//       published and none is due
//   P9  a bus with no MDIO pair arms nothing and touches nothing; the half
//       period's spin is ceil(cpu_hz / CTRL_PLAT_PHY_HALF_HZ) turns
//   P10 the clock wraps: a poll is due by the wrapped difference, and at once
//       when the clock went back
//   P11 THE ADVERTISEMENT at boot (#840), as the release's PHY init: register
//       9, then 4, then 0, each property by its own name from start values
//       in opposite states, autonegotiation restarted once after both, read
//       back, and never again while the link stands
//   P12 THE RATE FLOOR (#1135): a 10/100 PHY, without BMSR's extended
//       capability or without 1000BASE-T full duplex ability, as the Arty's,
//       advertises 100BASE-TX full duplex alone: register 4 written without
//       10BASE-T and 100BASE-TX half duplex, negotiation restarted, register 4
//       read back, at boot and after a loss; registers 9 and 10 are never
//       read or written
//   P13 after every link loss the advertisement is written and read back
//       again, with no restart where the PHY still held it, so a restart's
//       own latched loss restarts nothing
//   P14 a PHY that lost the advertisement behind a loss, both registers
//       reset to their defaults, register 4 alone or register 9 alone, is
//       written and restarted once
//   P15 an advertisement that does not read back stays owed, written again
//       and negotiation restarted each poll, until it reads back
//   P16 a read the advertisement needs unacknowledged writes nothing, and a
//       read-back unacknowledged verifies nothing, a 10/100 PHY's as well; the
//       next poll retries
//   P17 the abilities in force are the verified advertisement: with
//       register 4's writes dropped through a try, at boot and after a loss,
//       the repair restarts negotiation, so a 100BASE-TX-only partner has no
//       link once it reads back, and no restart follows
//   P18 THE OUTCOME: a restart write the PHY lost leaves the earlier
//       negotiation in force while 4 and 9 read back; a completed negotiation
//       sharing no 1000BASE-T mode is published down and restarted by the next
//       poll, counted (saturating), one restart a poll until one takes, so a
//       100BASE-TX-only partner has no link at 100 Mb/s; none while the
//       negotiation is incomplete, none at 1000BASE-T, none on a 10/100 PHY's
//       100BASE-TX full duplex link
//   P19 the boot forms the link once (#972): a PHY that already holds the
//       advertisement, its link up at 1000BASE-T before the boot, is written
//       and read back and never restarted, its link published up by the first
//       poll and never down after it; a PHY at its defaults is still written
//       and restarted once (P11)
//   P20 arming publishes link down before any frame (#972): the split's word
//       resets to link down (sw/litex/mac_link_status.py), and a CPU reset
//       alone keeps it, so the arm writes it again; the datapath sees no link
//       until a poll publishes the PHY's verified one; a bus with no MDIO pair
//       publishes nothing
//   P21 THE OUTCOME stands behind the boot that restarts nothing: a PHY that
//       holds the advertisement with a 100 Mb/s negotiation of its defaults
//       still in force is published down and restarted by the next poll, so a
//       100BASE-TX-only partner has no link (#840)
//   P22 the boot restarts a PHY whose BMCR does not negotiate, though 4 and 9
//       hold the advertisement (#840; IEEE 802.3 22.2.4.1): forced to 100, 10
//       or 1000 Mb/s with autonegotiation off, isolated or resetting, each is
//       restarted once with autonegotiation enabled and isolate and reset
//       clear, and no link below 1000BASE-T is ever published; a forced
//       100 Mb/s PHY whose negotiation never completes is never published up
//   P23 a forced mode is never published up (#840): on a PHY the
//       advertisement is for, a forced mode or isolate with no loss is
//       published down by the poll that reads it and renegotiated by the next,
//       counted; a boot restart the forced PHY lost leaves it published down
//       until the next poll's restart takes; a 10/100 PHY's forced modes, 10
//       and 100 Mb/s, are published down as well (THE RATE FLOOR)
//   P24 THE SPEEDS (#1032): where the MAC runs at 100 Mb/s too, THE
//       ADVERTISEMENT writes register 4 with 100BASE-TX full duplex alone
//       below 1000 Mb/s (Table 28B-1) and register 9 with 1000BASE-T full
//       duplex alone, restarts once, and verifies both; without it, no mode
//       below 1000 Mb/s (P11)
//   P25 THE SPEEDS resolve the highest common mode (Annex 28B.3): 1000BASE-T
//       full duplex where the partner offers it, else 100BASE-TX full duplex,
//       else no link: half duplex and 10 Mb/s never link
//   P26 THE OUTCOME with 100BASE-TX full duplex advertised: a link up in a
//       mode the advertisement does not name, the advertisement verified, is
//       a negotiation before it, published down and restarted by the next
//       poll, counted; a 100BASE-TX full duplex or 1000BASE-T link owes none
//   P27 THE REASON names why the link is what it is, from a dump: UP, NOPHY,
//       FORCED, SILENT, PAGES, MSFAULT, NOCOMMON and TRAINING
//   P28 THE READOUT: a dump reads its fifteen registers in order, Clause-22
//       reads only and never BMSR, one frame a call, between polls, a poll
//       due first; it completes once, counted, with each value read, and an
//       unarmed poll owes none
//   P29 THE PREFERENCE (#1032; IEEE 802.3 40.5.1.2): register 9.10 starts as
//       the PHY's own port type; a MASTER-SLAVE configuration fault (10.15)
//       read on a link down, after the current BMSR, flips it, writes it and
//       restarts negotiation, counted; a second fault flips it back; a link
//       down without a fault writes nothing; manual configuration is kept;
//       a 10/100 PHY is never read for it
//   P30 THE PREFERENCE needs what it reads (IEEE 802.3 40.5.1.2): a fault
//       whose 1000BASE-T status read is not acknowledged is neither counted
//       nor flipped; a fault before register 9 was first read flips nothing,
//       the PHY's own port type unknown; the fault count saturates at 255,
//       and a fault there still flips the port type
//   P31 THE REASON is DOWN, naming no cause, when the dump could not read one
//       of its registers or the poll could not read BMSR (22.2.4.2)
//   P32 THE READOUT asked again while a dump runs goes on where it was: one
//       dump, each register read once
//   P33 THE OUTCOME at 100 Mb/s judges only what it read: on an
//       advertisement the PHY did not take, no mode in common is no restart;
//       a partner page (register 5) not acknowledged resolves no link and
//       owes no restart
//   P34 THE REASON is DOWN where negotiation agreed and the link is not up
//       yet: 100BASE-TX full duplex in both pages (Annex 28B.3), or
//       1000BASE-T with both receivers OK (40.5.1.1, register 10 bits 13
//       and 12); TRAINING only while a receiver is not OK; on a 10/100 PHY,
//       100BASE-TX full duplex in both pages at any MAC speed (THE RATE FLOOR)
//   P35 THE FULL DUPLEX RULE (#1032; IEEE 802.1BA, IEEE 802.1AS-2020 clause
//       11's full-duplex point-to-point link): the advertisement names full
//       duplex alone, so a half-duplex link can only follow a write the PHY
//       dropped. It is published down, THE REASON names HALFDUPLEX, and the
//       next poll writes register 4 again and restarts negotiation; once the
//       PHY holds the advertisement the full-duplex link is published. A
//       100BASE-TX link on a MAC that runs at 1000 Mb/s alone is no mode the
//       advertisement names either
//   P36 THE ADVERTISEMENT written again over a published link (28.2.4.1.3):
//       the restart drops the link it renegotiates, and the poll resolves
//       from the BMSR read after it, so that loss is published, never the
//       link the BMSR before the restart read
//   P37 a MASTER-SLAVE fault a dump's read takes (10.15 latches high and
//       clears on a read, Table 40-3) is the poll's: its next FAULT read
//       counts it and flips the port type, once
//   P38 a fault the poll read first: THE REASON names it MSFAULT though the
//       dump's own read of register 10 finds it cleared, and no longer once
//       a later FAULT read finds none
//   P39 a fault the dump's own read of register 10 finds: THE REASON names
//       it MSFAULT before any poll counts it
//   P40 a dump whose register 10 read is not acknowledged (22.2.4.5) hands
//       the poll no fault: none is counted and the port type stays
//   P41 a fault the dump hands the poll outlives a FAULT read that is not
//       acknowledged: the next acknowledged FAULT read counts it and flips
//       the port type, once
//   P42 only the modes the advertisement names are published up (#1032): on
//       a PHY the advertisement is for (registers 1 and 15 read with its
//       extended status and 1000BASE-T full duplex, as the AX7101's
//       RTL8211E's do), over the sweep's values of registers 0, 5, 9 and 10
//       and whichever writes the PHY drops, every word published is 0 (link
//       down), 1000BASE-T full duplex or, where the MAC runs at 100 Mb/s too,
//       100BASE-TX full duplex. So a word published up carries speed code 2
//       or 1, never 0 or 3, and a word published down carries none: the
//       condition on which the gPTP plane's shape and the MAC's mode agree
//       (docs/design/GMII_MII_MODE.md). Every read of registers 1 and 15
//       returns that value here; one that does not is P43's
//   P43 THE RATE FLOOR (#1135; docs/limitations/LINK_RATE_FLOOR.md): on a
//       10/100 PHY, without BMSR's extended capability or with an extended
//       status without 1000BASE-T full duplex, over the sweep's values of
//       registers 0 and 5 and whichever writes the PHY drops, every word
//       published is 0 (link down) or 100BASE-TX full duplex, never a 10 Mb/s
//       or half-duplex link, negotiated or forced, and 100BASE-TX full duplex
//       only on a negotiation at that mode, from the PHY's reset page or an
//       earlier image's 10 Mb/s page, its first restart lost or not (THE
//       RESOLUTION); every write to register 4
//       advertises 100BASE-TX full duplex alone below 1000 Mb/s; register 9 is
//       never written and, without the extended capability, neither 9, 10 nor
//       15 is read

#ifndef PLAT_TEST_LINK_RESET
#error "PLAT_TEST_LINK_RESET: milan_mac_link_status's reset, from sw/litex/mac_link_status.py (plat_arms.py)"
#endif
#include <gtest/gtest.h>

#include <cstdint>
#include <cstdio>
#include <string>
#include <vector>

#include "fw_gtest.hpp"
#include "plat_bus.hpp"

#include "ctrl_plat_phy.h"
#include <generated/soc.h>

namespace {

using plat_bus::bus;

constexpr ctrl_plat_phy_bus kBus = {0xf0002004u, 0xf0002008u, 0xf000201cu, 0u};
// THE SPEEDS (#1032): the same bus on a MAC that runs at 100 Mb/s too
constexpr ctrl_plat_phy_bus kBus100 = {0xf0002004u, 0xf0002008u, 0xf000201cu, 1u};
constexpr std::int32_t kRoom = 2000;   // a call's room: THE SHARE's 2.0 ms
constexpr std::uint32_t kGigFull = 13u, kFull100 = 11u, kHalf100 = 3u, kFull10 = 9u, kHalf10 = 1u;

// A value in hex, as the tests' register tables and IEEE 802.3 22.2.4 spell it: `digits` wide, at least one
std::string hex(std::uint32_t v, int digits = 4) {
    char text[16];
    std::snprintf(text, sizeof text, "0x%0*x", digits, static_cast<unsigned>(v));
    return text;
}

// The arming clock, the poll's pace: each read `step` microseconds after the last (0: a clock that stands, as F1's
// model's does between its advances).
std::uint64_t clock_us = 0, clock_step = 0;
std::uint64_t clock_read(void*) { return clock_us += clock_step; }

struct PlatPhy : ::testing::Test {
    phy_peer::Peer peer;
    ctrl_plat_phy phy{};
    std::uint32_t now = 1000u;
    void arm(const ctrl_plat_phy_bus& b, std::uint64_t step = 0) {
        clock_step = step;
        ctrl_plat_phy_arm(&phy, &b, clock_read, nullptr);
        clock_step = 0;
    }
    // One call at `at` with `room` microseconds of the pass's share left.
    bool step(std::uint32_t at, std::int32_t room) {
        clock_us = at;
        return ctrl_plat_phy_step(&phy, room);
    }
    void SetUp() override {
        bus().reset();
        peer.w = kBus.mdio_w;
        peer.r = kBus.mdio_r;
        peer.status = kBus.link_status;
        peer.word = PLAT_TEST_LINK_RESET;
        peer.gigabit(7u);
        bus().phy = &peer;
        arm(kBus);
    }
    bool call(std::uint32_t at) { return step(at, kRoom); }
    // The poll armed afresh, as a boot arms it, on the peer as the test set it.
    void arm_again() { arm(kBus); }
    // Calls at `at` until nothing is owed, at most `most`; the calls taken.
    unsigned poll(std::uint32_t at, unsigned most = 64) {
        unsigned n = 0;
        while (n < most && call(at)) ++n;
        return n + 1u;
    }
    // A poll one period on.
    void next() {
        now += CTRL_PLAT_PHY_POLL_US;
        (void)poll(now);
    }
    std::vector<std::uint32_t> words_since(std::size_t k) const {
        std::vector<std::uint32_t> out;
        for (; k < peer.published.size(); ++k) out.push_back(peer.published[k].word);
        return out;
    }
    std::vector<unsigned> regs_since(std::size_t k) const {
        std::vector<unsigned> out;
        for (; k < peer.frames.size(); ++k) out.push_back(peer.frames[k].reg);
        return out;
    }
    // The writes from frame `k` on.
    std::vector<phy_peer::Frame> writes_since(std::size_t k) const {
        std::vector<phy_peer::Frame> out;
        for (; k < peer.frames.size(); ++k) {
            if (peer.frames[k].write) out.push_back(peer.frames[k]);
        }
        return out;
    }
    // The address's PHY found and the peer's link published (the first poll).
    void found() {
        (void)poll(now);
        ASSERT_EQ(peer.word, kGigFull) << "the first poll publishes the peer's link";
    }
};

TEST_F(PlatPhy, P1OneAddressIsProbedACall) {
    std::vector<unsigned> probed;
    std::vector<std::uint32_t> words;
    for (unsigned k = 0; k < 8u; ++k) {
        const std::size_t frames = peer.frames.size(), pubs = peer.published.size();
        EXPECT_TRUE(call(now)) << "P1 a miss owes the next address at once";
        ASSERT_EQ(peer.frames.size(), frames + 1u) << "P1 one address an opportunity, no scan in one call";
        probed.push_back(peer.frames.back().address);
        EXPECT_EQ(peer.frames.back().reg, CTRL_PLAT_PHY_PHYID1) << "P1 each probe reads PHYID1";
        for (std::size_t p = pubs; p < peer.published.size(); ++p) words.push_back(peer.published[p].word);
    }
    EXPECT_EQ(probed, (std::vector<unsigned>{0, 1, 2, 3, 4, 5, 6, 7})) << "P1 the addresses in order, one a call";
    EXPECT_EQ(words, std::vector<std::uint32_t>(7u, 0u)) << "P1 each miss publishes link down";
    (void)poll(now);
    EXPECT_EQ(peer.word, kGigFull) << "P1 the PHY found at its address publishes its link";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P2PollsArePaced) {
    found();
    const std::size_t frames = peer.frames.size();
    EXPECT_FALSE(call(now + CTRL_PLAT_PHY_POLL_US - 1u)) << "P2 no poll before CTRL_PLAT_PHY_POLL_US";
    EXPECT_EQ(peer.frames.size(), frames) << "P2 no poll before CTRL_PLAT_PHY_POLL_US";
    EXPECT_TRUE(call(now + CTRL_PLAT_PHY_POLL_US)) << "P2 a poll starts CTRL_PLAT_PHY_POLL_US after the last";
    EXPECT_EQ(peer.frames.size(), frames + 1u) << "P2 a poll starts CTRL_PLAT_PHY_POLL_US after the last";
    EXPECT_EQ(CTRL_PLAT_PHY_POLL_US, 125000u) << "P2 the release's PHY_POLL_NS, NVM_HEARTBEAT_NS / 2";
}

TEST_F(PlatPhy, P3LatchedLossPublishesBothEdges) {
    found();
    // a loss that ended before this poll: BMSR reads link down once
    peer.latched_down = true;
    std::size_t pubs = peer.published.size(), frames = peer.frames.size();
    now += CTRL_PLAT_PHY_POLL_US;
    (void)poll(now);
    EXPECT_EQ(words_since(pubs), (std::vector<std::uint32_t>{0u, kGigFull}))
        << "P3 a loss that recovered between two polls publishes link down, then link up";
    const auto regs = regs_since(frames);
    ASSERT_GE(regs.size(), 2u);
    // the loss owes THE ADVERTISEMENT (P13), whose eight frames come between the two BMSR reads
    ASSERT_GE(regs.size(), 10u);
    EXPECT_EQ(regs[0], CTRL_PLAT_PHY_BMSR) << "P3 the latched BMSR, then the current one";
    EXPECT_EQ(regs[9], CTRL_PLAT_PHY_BMSR) << "P3 the latched BMSR, then the current one";
    EXPECT_LT(peer.published[pubs].at, peer.frames[frames + 1u].at)
        << "P3 the loss is published before the current state is read: a frame between the two words";
    // a sustained loss, then its end
    peer.link(false);
    pubs = peer.published.size();
    next();
    EXPECT_EQ(words_since(pubs), (std::vector<std::uint32_t>{0u, 0u})) << "P3 a sustained loss publishes link down";
    pubs = peer.published.size();
    next();
    EXPECT_EQ(words_since(pubs), (std::vector<std::uint32_t>{0u})) << "P3 a sustained loss publishes link down";
    peer.link(true);
    peer.latched_down = true;
    pubs = peer.published.size();
    next();
    EXPECT_EQ(words_since(pubs), (std::vector<std::uint32_t>{kGigFull}))
        << "P3 the first poll after the loss ends publishes the link up";
    pubs = peer.published.size();
    next();
    EXPECT_EQ(words_since(pubs), (std::vector<std::uint32_t>{kGigFull})) << "P3 a steady link publishes no edge";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P4ResolvedModesAreTheReleases) {
    found();
    peer.regs[9] = 0x0100u;   // 1000BASE-T half duplex advertised, and the partner's alone
    peer.regs[10] = 0x0400u;
    next();
    EXPECT_EQ(peer.word, 0u) << "P4 1000BASE-T half duplex on a PHY the advertisement is for is link down (P35)";
    // MII: no extended status register, the PHY's own advertisement, which the poll writes to 100BASE-TX full duplex
    // alone (THE RATE FLOOR, P12): only that mode links
    peer.regs[1] = 0x0024u;
    peer.regs[4] = 0x01e1u;
    const std::uint16_t partner[4] = {0x0101u, 0x0081u, 0x0041u, 0x0021u};
    const std::uint32_t want[4] = {kFull100, 0u, 0u, 0u};
    for (unsigned k = 0; k < 4u; ++k) {
        peer.regs[5] = partner[k];
        next();
        EXPECT_EQ(peer.word, want[k]) << "P4 the highest common mode of 4 and 5, case " << k;
    }
    peer.regs[5] = 0x0001u;
    next();
    EXPECT_EQ(peer.word, 0u) << "P4 no common mode is link down";
    // the extended status without 1000BASE-T: the PHY resolves 100BASE-TX full duplex from 4 and 5
    peer.regs[1] = 0x0124u;
    peer.regs[15] = 0x0000u;
    peer.regs[5] = 0x0101u;
    std::size_t frames = peer.frames.size();
    next();
    EXPECT_EQ(peer.word, kFull100) << "P4 an extended status without 1000BASE-T resolves 100BASE-TX full duplex";
    // THE OUTCOME before it owes the advertisement with its restart (no 100BASE-TX full duplex link): its ability read
    // finds no 1000BASE-T full duplex, so register 4 alone, written, restarted and read back
    EXPECT_EQ(regs_since(frames), (std::vector<unsigned>{1, 15, 4, 0, 4, 0, 4, 1, 17, 0, 15}))
        << "P4 the release's registers in order, PHYSR after BMSR and no page read (THE RESOLUTION)";
    // 1000BASE-T offered but not common: the PHY resolves 100BASE-TX full duplex from 4 and 5
    peer.regs[15] = 0x3000u;
    peer.regs[10] = 0x0000u;
    frames = peer.frames.size();
    next();
    EXPECT_EQ(peer.word, kFull100) << "P4 1000BASE-T not common resolves 100BASE-TX full duplex";
    EXPECT_EQ(regs_since(frames), (std::vector<unsigned>{1, 17, 0, 15}))
        << "P4 the release's registers in order, PHYSR after BMSR and no page read (THE RESOLUTION)";
    // a loss owes the advertisement, whose ability read makes it a gigabit PHY once more, so the fault below is judged
    // on a PHY that advertises 1000BASE-T and not masked by THE RATE FLOOR; the write restarts negotiation once
    peer.link(false);
    next();
    peer.link(true);
    peer.regs[10] = 0x0c00u;
    next();
    next();
    EXPECT_EQ(peer.word, kGigFull) << "P4 a PHY with 1000BASE-T again resolves 1000BASE-T full duplex";
    peer.regs[10] = 0x8c00u;
    next();
    EXPECT_EQ(peer.word, 0u) << "P4 a master-slave configuration fault is link down";
    peer.regs[10] = 0x0c00u;
    peer.regs[9] = 0x0300u;
    // the fault's loss owes the advertisement, which restarts negotiation on a PHY that no longer holds it (P14):
    // the link resolved again
    next();
    EXPECT_EQ(peer.word, kGigFull) << "P4 the fault's end resolves 1000BASE-T full duplex";
    peer.regs[1] = 0x0104u;   // link, negotiation incomplete
    next();
    EXPECT_EQ(peer.word, 0u) << "P4 incomplete negotiation stays link down";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P5ErrorsAreLinkDown) {
    // on a MAC that runs at 100 Mb/s too, where 100BASE-TX full duplex is a mode the advertisement names: on one at
    // 1000 Mb/s alone THE FULL DUPLEX RULE would publish that link down whatever the poll resolved
    arm(kBus100);
    found();
    peer.regs[10] = 0u;   // gigabit-capable PHY, partner offers only a base page
    peer.regs[4] = 0x01e1u;   // an MII PHY's own advertisement
    peer.regs[5] = 0x0101u;
    peer.nak = 17u;
    next();
    EXPECT_EQ(peer.word, 0u) << "P5 a NAKed PHYSR is link down: 0xffff would resolve a speed code of 3";
    peer.nak = 32u;
    next();
    EXPECT_EQ(peer.word, kFull100) << "P5 the register answering again resolves";
    peer.acknowledge = false;
    next();
    EXPECT_EQ(peer.word, 0u) << "P5 an unacknowledged BMSR is link down";
    peer.acknowledge = true;
    peer.regs[1] = 0xffffu;
    next();
    EXPECT_EQ(peer.word, 0u) << "P5 an all-ones BMSR is link down";
    // each later register unacknowledged: BMCR and the extended status on a gigabit PHY (no page is read: THE
    // RESOLUTION)
    peer.gigabit(7u);
    for (const unsigned reg : {0u, 15u}) {
        peer.nak = reg;
        next();
        EXPECT_EQ(peer.word, 0u) << "P5 an unacknowledged register " << reg << " is link down";
        peer.nak = 32u;
        next();
        EXPECT_EQ(peer.word, kGigFull) << "P5 the register answering again resolves";
    }
    // a PHY that never answers is probed forever, one address a call, link down meanwhile
    arm(kBus);
    peer.acknowledge = false;
    for (unsigned k = 0; k < 40u; ++k) EXPECT_TRUE(call(now)) << "P5 an absent PHY is probed again at once";
    EXPECT_EQ(peer.word, 0u) << "P5 an absent PHY is link down";
    EXPECT_EQ(peer.frames.back().address, 39u % CTRL_PLAT_PHY_ADDRESSES) << "P5 the probe wraps at 32 addresses";
}

TEST_F(PlatPhy, P6FramesAreClause22Reads) {
    found();
    const std::size_t from = peer.frames.size();
    peer.latched_down = true;
    next();
    EXPECT_TRUE(peer.fault.empty()) << "P6 every frame a Clause-22 read or write, driven as 22.2.4.5 drives it: "
                                    << peer.fault;
    for (std::size_t k = from; k < peer.frames.size(); ++k) {
        EXPECT_EQ(peer.frames[k].address, 7u) << "P6 every frame at the PHY's address once found";
    }
    std::uint32_t last = ~0u;
    for (const auto& a : bus().log) {
        if (a.write && a.address == kBus.mdio_w) last = a.value;
    }
    EXPECT_EQ(last, 0u) << "P6 the pins are released after a frame";
}

TEST_F(PlatPhy, P7OneFrameACallWithItsRoom) {
    unsigned calls = 0;
    while (calls < 64u) {
        const std::size_t frames = peer.frames.size();
        const bool owed = call(now);
        EXPECT_EQ(peer.frames.size(), frames + 1u) << "P7 one frame a call";
        ++calls;
        if (!owed) break;
    }
    EXPECT_EQ(calls, 7u + 1u + 5u + 9u)
        << "P7 seven misses, the probe, then the first poll's five frames (BMSR twice: nothing published up yet; then "
           "PHYSR, THE RESOLUTION, BMCR and the extended status) and the boot's advertisement's nine";
    now += CTRL_PLAT_PHY_POLL_US;
    std::size_t frames = peer.frames.size();
    EXPECT_TRUE(step(now, CTRL_PLAT_PHY_STEP_US - 1)) << "P7 a frame without its room is owed";
    EXPECT_EQ(peer.frames.size(), frames) << "P7 a frame is taken only with CTRL_PLAT_PHY_STEP_US left";
    EXPECT_TRUE(step(now, CTRL_PLAT_PHY_STEP_US)) << "P7 a frame with exactly its room is taken";
    EXPECT_EQ(peer.frames.size(), frames + 1u) << "P7 a frame with exactly its room is taken";
    frames = peer.frames.size();
    EXPECT_TRUE(step(now, -1)) << "P7 a deadline already past takes no frame";
    EXPECT_EQ(peer.frames.size(), frames) << "P7 a deadline already past takes no frame";
}

TEST_F(PlatPhy, P8OwedWhileAFrameIsDue) {
    EXPECT_TRUE(call(now)) << "P8 a probe that missed owes the next";
    found();
    EXPECT_FALSE(call(now)) << "P8 a published poll owes nothing until the next is due";
    EXPECT_FALSE(call(now + CTRL_PLAT_PHY_POLL_US - 1u)) << "P8 a published poll owes nothing until the next is due";
    EXPECT_TRUE(step(now + CTRL_PLAT_PHY_POLL_US, 0)) << "P8 a due poll is owed though it has no room";
    EXPECT_TRUE(call(now + CTRL_PLAT_PHY_POLL_US)) << "P8 a poll in progress owes its next frame";
}

TEST_F(PlatPhy, P9NoMdioArmsNothing) {
    ctrl_plat_phy_bus none = kBus;
    none.mdio_w = 0u;
    const std::size_t before = bus().log.size(), pubs = peer.published.size();
    arm(none);
    EXPECT_EQ(peer.published.size(), pubs) << "P9 a bus with no MDIO pair publishes nothing as it arms";
    EXPECT_EQ(bus().log.size(), before) << "P9 a bus with no MDIO pair arms nothing";
    const std::size_t accesses = bus().log.size();
    EXPECT_FALSE(call(now)) << "P9 a bus with no MDIO pair owes nothing";
    EXPECT_EQ(bus().log.size(), accesses) << "P9 and touches nothing";
    arm(kBus);
    EXPECT_EQ(phy.spin, (CONFIG_CLOCK_FREQUENCY + 4999999u) / 5000000u)
        << "P9 the half period at the SoC's clock: 200 ns, a turn a cycle";
    EXPECT_EQ(phy.spin, 20u) << "P9 the half period at 100 MHz: 200 ns, 20 turns";
    // a timed run: e us for CTRL_PLAT_PHY_CALIBRATION_TURNS turns, so a turn takes at least (e - 1) us / 1024
    arm(kBus, 277u);
    EXPECT_EQ(phy.spin, 1u) << "P9 a run of 277 us: one turn holds 200 ns";
    arm(kBus, 206u);
    EXPECT_EQ(phy.spin, 1u) << "P9 a run of 206 us: one turn holds 200 ns, 205 / 1024 us";
    arm(kBus, 205u);
    EXPECT_EQ(phy.spin, 20u) << "P9 a run of 205 us bounds a turn under 200 ns: the cycle bound's 20";
    arm(kBus, 1u);
    EXPECT_EQ(phy.spin, 20u) << "P9 a run of 205 us bounds a turn under 200 ns: the cycle bound's 20";
}

TEST_F(PlatPhy, P10TheClockWraps) {
    now = 0xfffff000u;
    found();
    EXPECT_FALSE(call(now + 10u)) << "P10 a poll is not due again before the clock wraps";
    EXPECT_FALSE(call(now + CTRL_PLAT_PHY_POLL_US - 1u)) << "P10 the wrapped difference paces the poll";
    EXPECT_TRUE(call(now + CTRL_PLAT_PHY_POLL_US)) << "P10 the wrapped difference paces the poll";
    (void)poll(now + CTRL_PLAT_PHY_POLL_US);
    const std::size_t frames = peer.frames.size();
    EXPECT_TRUE(call(5u)) << "P10 a clock that went back makes a poll due at once";
    EXPECT_EQ(peer.frames.size(), frames + 1u) << "P10 a clock that went back makes a poll due at once";
}

// THE ADVERTISEMENT's three writes from frame `from` on, each property graded by its own name against the registers
// the PHY held before them (`start`, registers 0, 4 and 9), as the release's host test grades its PHY init (#840)
void expect_gigabit_only(const std::vector<phy_peer::Frame>& frames, std::size_t from, const std::uint16_t start[3],
                         const char* arm) {
    int at0 = -1;
    int at4 = -1;
    int at9 = -1;
    std::uint16_t ctl = 0;
    std::uint16_t adv = 0x03e0u;
    std::uint16_t gig = 0;
    unsigned writes = 0;
    for (std::size_t k = from; k < frames.size(); ++k) {
        if (!frames[k].write) continue;
        ++writes;
        const int at = static_cast<int>(k);
        if (frames[k].reg == 0u) at0 = at, ctl = frames[k].value;
        if (frames[k].reg == 4u) at4 = at, adv = frames[k].value;
        if (frames[k].reg == 9u) at9 = at, gig = frames[k].value;
    }
    EXPECT_EQ(writes, 3u) << "P11 three writes, " << arm;
    EXPECT_TRUE(at4 >= 0 && (adv & 0x0060u) == 0u) << "P11 no 10BASE-T advertised, " << arm;
    EXPECT_TRUE(at4 >= 0 && (adv & 0x0180u) == 0u) << "P11 no 100BASE-TX advertised, " << arm;
    EXPECT_TRUE(at4 >= 0 && (adv & 0x0200u) == 0u) << "P11 no 100BASE-T4 advertised, " << arm;
    EXPECT_TRUE(at4 >= 0 && (adv & 0x4000u) == 0u) << "P11 reserved bit 14 cleared, " << arm;
    EXPECT_EQ(adv & 0x0c00u, start[1] & 0x0c00u) << "P11 the pause bits kept, " << arm;
    EXPECT_EQ(adv & 0x001fu, start[1] & 0x001fu) << "P11 the selector kept, " << arm;
    EXPECT_TRUE(at9 >= 0 && (gig & 0x0200u) != 0u) << "P11 1000BASE-T full duplex advertised, " << arm;
    EXPECT_TRUE(at9 >= 0 && (gig & 0x01ffu) == 0u) << "P11 no 1000BASE-T half duplex advertised, " << arm;
    EXPECT_EQ(gig & 0x1c00u, start[2] & 0x1c00u) << "P11 MASTER-SLAVE kept, " << arm;
    EXPECT_TRUE(at9 >= 0 && (gig & 0xe000u) == 0u) << "P11 the test mode cleared, " << arm;
    EXPECT_TRUE(at0 >= 0 && (ctl & 0x0200u) != 0u) << "P11 autonegotiation restarted, " << arm;
    EXPECT_TRUE(at0 >= 0 && (ctl & 0x1000u) != 0u) << "P11 autonegotiation enabled, " << arm;
    EXPECT_TRUE(at0 >= 0 && (ctl & 0x8000u) == 0u) << "P11 reset cleared, " << arm;
    EXPECT_TRUE(at0 >= 0 && (ctl & 0x0400u) == 0u) << "P11 isolate cleared, " << arm;
    EXPECT_EQ(ctl & 0x0800u, start[0] & 0x0800u) << "P11 power-down kept, " << arm;
    EXPECT_EQ(ctl & 0x4000u, start[0] & 0x4000u) << "P11 loopback kept, " << arm;
    EXPECT_TRUE(at0 > at4 && at0 > at9) << "P11 the restart after both, " << arm;
    EXPECT_TRUE(at9 >= 0 && at9 < at4) << "P11 register 9, then 4, as the release's init writes them, " << arm;
}

TEST_F(PlatPhy, P11TheBootAdvertisesGigabitOnly) {
    // two arms whose kept bits start in opposite states (the release's host test's): the selector 00001 then
    // 11110, pause 10 then 01, MASTER-SLAVE 101 then 010, power-down 1 then 0, loopback 0 then 1; every bit the
    // init clears set
    const std::uint16_t arms[2][3] = {{0x9c00u, 0x4be1u, 0xf5ffu}, {0xc400u, 0x47feu, 0xebffu}};
    for (unsigned a = 0; a < 2u; ++a) {
        const char* arm = a == 0u ? "first arm" : "second arm";
        peer.gigabit(7u);
        peer.regs[0] = arms[a][0];
        peer.regs[4] = arms[a][1];
        peer.regs[9] = arms[a][2];
        arm_again();
        const std::size_t from = peer.frames.size(), pubs = peer.published.size();
        const unsigned restarts = peer.restarts;
        (void)poll(now);
        expect_gigabit_only(peer.frames, from, arms[a], arm);
        EXPECT_EQ(peer.restarts, restarts + 1u) << "P11 autonegotiation restarted once, " << arm;
        // read back after the restart, then the link resolved and published
        const auto w = writes_since(from);
        ASSERT_EQ(w.size(), 3u);
        std::size_t k = from;
        while (k < peer.frames.size() && peer.frames[k].at != w[2].at) ++k;
        ASSERT_LT(k + 2u, peer.frames.size());
        EXPECT_EQ(peer.frames[k + 1u].reg, 4u) << "P11 register 4 read back after the writes, " << arm;
        EXPECT_FALSE(peer.frames[k + 1u].write) << "P11 register 4 read back after the writes, " << arm;
        EXPECT_EQ(peer.frames[k + 2u].reg, 9u) << "P11 register 9 read back after the writes, " << arm;
        ASSERT_GT(peer.published.size(), pubs);
        EXPECT_GT(peer.published.back().at, w[2].at) << "P11 the link is resolved after the advertisement, " << arm;
        EXPECT_EQ(peer.word, kGigFull) << "P11 the link negotiated on the advertisement, " << arm;
        // verified: the next polls write nothing while the link stands
        const std::size_t later = peer.frames.size();
        next();
        next();
        EXPECT_TRUE(writes_since(later).empty()) << "P11 the advertisement is written once while the link stands, "
                                                 << arm;
        EXPECT_TRUE(peer.fault.empty()) << peer.fault;
    }
    // a PHY that already holds the advertisement is written and read back at boot, and not restarted: the boot
    // forms the link once (#972; P19)
    peer.gigabit(7u);
    peer.regs[4] = 0x0001u;
    peer.regs[9] = 0x0200u;
    arm_again();
    const unsigned restarts = peer.restarts;
    const std::size_t from = peer.frames.size();
    (void)poll(now);
    EXPECT_EQ(peer.restarts, restarts) << "P11 a PHY that holds the advertisement at boot is not restarted";
    const auto w = writes_since(from);
    EXPECT_TRUE(w.size() == 2u && w[0].reg == 9u && w[1].reg == 4u)
        << "P11 a PHY that holds the advertisement at boot is written, registers 9 and 4, and nothing else";
}

// The writes to register 0 from frame `k` on.
unsigned restart_writes(const PlatPhy& f, std::size_t k) {
    unsigned n = 0;
    for (const auto& w : f.writes_since(k)) n += w.reg == 0u ? 1u : 0u;
    return n;
}

// Register `reg`'s writes from frame `k` on, their values.
std::vector<std::uint16_t> written(const PlatPhy& f, unsigned reg, std::size_t k) {
    std::vector<std::uint16_t> out;
    for (const auto& w : f.writes_since(k)) {
        if (w.reg == reg) out.push_back(w.value);
    }
    return out;
}

TEST_F(PlatPhy, P12A10100PhyAdvertises100FullAlone) {
    // MII: BMSR without the extended capability, register 15 as a gigabit PHY's would read
    peer.gigabit(7u);
    peer.regs[1] = 0x002cu;
    peer.regs[5] = 0x01e1u;
    arm_again();
    std::size_t from = peer.frames.size();
    (void)poll(now);
    EXPECT_EQ(peer.word, kFull100) << "P12 an MII PHY resolves 100BASE-TX full duplex";
    EXPECT_EQ(written(*this, 4u, from), (std::vector<std::uint16_t>{0x0101u}))
        << "P12 a PHY without BMSR's extended capability writes register 4 with 100BASE-TX full duplex alone";
    EXPECT_EQ(restart_writes(*this, from), 1u) << "P12 and restarts negotiation once";
    auto read = regs_since(from);
    read.erase(read.begin(), read.begin() + 8);   // the probe's PHYID1 reads, addresses 0 to 7
    EXPECT_EQ(read, (std::vector<unsigned>{1, 4, 0, 4, 0, 4, 1, 17, 0}))
        << "P12 register 4 read, written and read back, register 0 restarted, PHYSR, and no ability read";
    EXPECT_EQ(phy.adv, 0u) << "P12 the advertisement verified";
    peer.link(false);
    next();
    peer.link(true);
    peer.latched_down = true;
    next();
    EXPECT_EQ(written(*this, 4u, from).size(), 2u) << "P12 a loss writes register 4 again";
    EXPECT_EQ(restart_writes(*this, from), 1u) << "P12 and restarts nothing, the PHY holding it (P13)";
    EXPECT_EQ(peer.word, kFull100) << "P12 the link back is published";
    for (const unsigned r : regs_since(from)) {
        EXPECT_TRUE(r != 9u && r != 10u && r != 15u) << "P12 a PHY without BMSR's extended capability: register " << r;
    }
    // extended, without 1000BASE-T full duplex ability: half duplex alone
    peer.gigabit(7u);
    peer.regs[15] = 0x1000u;
    peer.regs[10] = 0x0000u;
    arm_again();
    from = peer.frames.size();
    (void)poll(now);
    EXPECT_EQ(written(*this, 4u, from), (std::vector<std::uint16_t>{0x0101u}))
        << "P12 a PHY without 1000BASE-T full duplex ability writes register 4 with 100BASE-TX full duplex alone";
    peer.link(false);
    next();
    peer.link(true);
    next();
    EXPECT_TRUE(written(*this, 9u, from).empty()) << "P12 a PHY without 1000BASE-T full duplex ability: no 9 written";
    EXPECT_EQ(peer.regs[4], 0x0101u) << "P12 its advertisement is 100BASE-TX full duplex alone";
    EXPECT_EQ(peer.regs[9], 0x0300u) << "P12 its register 9 is its own";
    EXPECT_EQ(peer.word, kFull100) << "P12 and its link 100BASE-TX full duplex";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P13ALossWritesAndVerifiesItAgain) {
    // a PHY whose restart latches a loss of its own, as a real PHY's renegotiation does
    peer.restart_drops = true;
    arm_again();
    (void)poll(now);
    next();
    ASSERT_EQ(peer.word, kGigFull);
    EXPECT_EQ(peer.restarts, 1u) << "P13 the boot's restart is the only one: its own latched loss restarts nothing";
    for (unsigned loss = 0; loss < 3u; ++loss) {
        const std::size_t from = peer.frames.size();
        if (loss == 1u) {
            peer.link(false);   // a sustained loss, then its end
            next();
            peer.link(true);
        }
        peer.latched_down = true;
        next();
        EXPECT_EQ(peer.restarts, 1u) << "P13 a loss with the advertisement held restarts nothing, loss " << loss;
        const auto w = writes_since(from);
        ASSERT_EQ(w.size(), 2u) << "P13 after a link loss the advertisement is written again, loss " << loss;
        EXPECT_EQ(w[0].reg, 9u) << "P13 after a link loss the advertisement is written again, loss " << loss;
        EXPECT_EQ(w[0].value, 0x0200u) << "P13 after a link loss the advertisement is written again, loss " << loss;
        EXPECT_EQ(w[1].reg, 4u) << "P13 after a link loss the advertisement is written again, loss " << loss;
        EXPECT_EQ(w[1].value, 0x0001u) << "P13 after a link loss the advertisement is written again, loss " << loss;
        std::size_t k = from;
        while (k < peer.frames.size() && peer.frames[k].at != w[1].at) ++k;
        ASSERT_LT(k + 2u, peer.frames.size());
        EXPECT_TRUE(peer.frames[k + 1u].reg == 4u && peer.frames[k + 2u].reg == 9u && !peer.frames[k + 2u].write)
            << "P13 and read back, loss " << loss;
        EXPECT_EQ(peer.word, kGigFull) << "P13 the link's return is published in the same poll, loss " << loss;
        const std::size_t later = peer.frames.size();
        next();
        EXPECT_TRUE(writes_since(later).empty()) << "P13 verified, the next poll writes nothing, loss " << loss;
    }
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P14AResetPhyIsAdvertisedAgain) {
    found();
    EXPECT_EQ(peer.restarts, 1u) << "P14 the boot restarts negotiation once";
    // behind a loss, the PHY reset to its defaults (10/100 and 1000BASE-T half duplex advertised again), then one
    // that lost register 4 alone, then one that lost register 9 alone: each is written and restarted once
    struct Lost {
        const char* what;
        bool local;
        bool gig;
    };
    for (const Lost lost : {Lost{"both registers", true, true}, Lost{"register 4 alone", true, false},
                            Lost{"register 9 alone", false, true}}) {
        if (lost.local) peer.regs[4] = 0x01e1u;
        if (lost.gig) peer.regs[9] = 0x0300u;
        peer.latched_down = true;
        const std::size_t from = peer.frames.size();
        const unsigned restarts = peer.restarts;
        next();
        const auto w = writes_since(from);
        ASSERT_EQ(w.size(), 3u) << "P14 a PHY that lost the advertisement is written and restarted once, "
                                << lost.what;
        EXPECT_EQ(w[2].reg, 0u) << "P14 a PHY that lost the advertisement is written and restarted once, "
                                << lost.what;
        EXPECT_EQ(peer.restarts, restarts + 1u)
            << "P14 a PHY that lost the advertisement is written and restarted once, " << lost.what;
        EXPECT_EQ(peer.regs[4], 0x0001u) << "P14 the advertisement written again, " << lost.what;
        EXPECT_EQ(peer.regs[9], 0x0200u) << "P14 the advertisement written again, " << lost.what;
        EXPECT_EQ(peer.word, kGigFull) << "P14 the link's return is published in the same poll, " << lost.what;
        const std::size_t later = peer.frames.size();
        next();
        EXPECT_TRUE(writes_since(later).empty()) << "P14 verified, the next poll writes nothing, " << lost.what;
        EXPECT_EQ(peer.restarts, restarts + 1u) << "P14 verified, the next poll restarts nothing, " << lost.what;
    }
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P15AnUnverifiedAdvertisementStaysOwed) {
    // a PHY that drops its writes to register 4, then one that drops them to register 9: each try writes and
    // restarts again, the registers as read not holding the advertisement, until it reads back
    for (const unsigned reg : {4u, 9u}) {
        peer.gigabit(7u);
        peer.ignored = reg;
        arm_again();
        (void)poll(now);
        EXPECT_GE(peer.restarts, 1u) << "P15 the boot restarts negotiation, register " << reg;
        for (unsigned k = 0; k < 3u; ++k) {
            const std::size_t from = peer.frames.size();
            const unsigned restarts = peer.restarts;
            next();
            EXPECT_EQ(writes_since(from).size(), 3u)
                << "P15 an advertisement that does not read back is written again each poll, register " << reg
                << ", poll " << k;
            EXPECT_EQ(peer.restarts, restarts + 1u)
                << "P15 and negotiation restarts after every repaired write, register " << reg << ", poll " << k;
        }
        peer.ignored = 32u;
        std::size_t from = peer.frames.size();
        unsigned restarts = peer.restarts;
        next();
        EXPECT_EQ(writes_since(from).size(), 3u) << "P15 once the PHY takes it, it reads back, register " << reg;
        EXPECT_TRUE(peer.regs[4] == 0x0001u && peer.regs[9] == 0x0200u)
            << "P15 once the PHY takes it, it reads back, register " << reg;
        EXPECT_EQ(peer.restarts, restarts + 1u) << "P15 the repaired advertisement is negotiated, register " << reg;
        from = peer.frames.size();
        restarts = peer.restarts;
        next();
        EXPECT_TRUE(writes_since(from).empty()) << "P15 verified, the next poll writes nothing, register " << reg;
        EXPECT_EQ(peer.restarts, restarts) << "P15 verified, the next poll restarts nothing, register " << reg;
    }
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P16AnUnacknowledgedReadWritesNothing) {
    for (const unsigned reg : {15u, 4u, 9u, 0u}) {
        peer.nak = reg;
        const std::size_t from = peer.frames.size();
        now += CTRL_PLAT_PHY_POLL_US;
        (void)poll(now);
        EXPECT_TRUE(writes_since(from).empty()) << "P16 no write before its read: register " << reg << " unacknowledged";
    }
    peer.nak = 32u;
    const std::size_t from = peer.frames.size();
    next();
    EXPECT_EQ(writes_since(from).size(), 3u) << "P16 the next poll with every read answered writes it";
    EXPECT_EQ(peer.restarts, 1u) << "P16 the next poll with every read answered writes it";
    // a read-back unacknowledged, register 4's or 9's after the writes: the advertisement stays owed
    for (const unsigned reg : {4u, 9u}) {
        peer.gigabit(7u);
        arm_again();
        for (unsigned k = 0; k < 64u && !(!peer.frames.empty() && peer.frames.back().write &&
                                          peer.frames.back().reg == 0u); ++k) {
            (void)call(now);
        }
        if (reg == 9u) (void)call(now);   // register 4 read back, acknowledged
        peer.nak = reg;
        (void)call(now);
        peer.nak = 32u;
        (void)poll(now);
        const std::size_t again = peer.frames.size();
        next();
        EXPECT_EQ(writes_since(again).size(), 2u)
            << "P16 a read-back unacknowledged leaves the advertisement owed: register " << reg;
    }
    // a 10/100 PHY's one read-back, register 4's (THE RATE FLOOR), unacknowledged
    peer.gigabit(7u);
    peer.regs[1] = 0x002cu;
    arm_again();
    for (unsigned k = 0; k < 64u && !(!peer.frames.empty() && peer.frames.back().write &&
                                      peer.frames.back().reg == 0u); ++k) {
        (void)call(now);
    }
    ASSERT_EQ(phy.stage, CTRL_PLAT_PHY_ADV_CHECK_LOCAL) << "the next frame reads register 4 back";
    peer.nak = 4u;
    (void)call(now);
    peer.nak = 32u;
    (void)poll(now);
    EXPECT_NE(phy.adv & CTRL_PLAT_PHY_ADV_OWED, 0u) << "P16 a 10/100 PHY's read-back unacknowledged verifies nothing";
    const std::size_t again = peer.frames.size();
    next();
    const std::vector<phy_peer::Frame> writes = writes_since(again);
    ASSERT_EQ(writes.size(), 1u) << "P16 the next poll writes a 10/100 PHY's register 4 again, and restarts nothing";
    EXPECT_EQ(writes[0].reg, 4u) << "P16 the next poll writes a 10/100 PHY's register 4 again";
    EXPECT_EQ(writes[0].value, 0x0101u) << "P16 with 100BASE-TX full duplex alone";
    EXPECT_EQ(phy.adv, 0u) << "P16 and its read-back, acknowledged, verifies it";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

// P17's oracle: after a repair, the registers, the verification and the abilities in force (phy_peer.hpp
// `negotiates`) are the gigabit-only advertisement, a partner of 100BASE-TX full duplex alone has no link, the
// repair's own restart did it (THE OUTCOME, P18, never had to), and no restart follows.
void expect_in_force(PlatPhy& f, const char* arm) {
    EXPECT_EQ(f.peer.regs[4], 0x0001u) << "P17 the repaired advertisement reads back, " << arm;
    EXPECT_EQ(f.phy.adv, 0u) << "P17 the repaired advertisement is verified, " << arm;
    EXPECT_EQ(f.peer.active_anar & 0x03e0u, 0u) << "P17 the active advertisement is 1000BASE-T only, " << arm;
    EXPECT_EQ(f.peer.active_gctrl & 0x0300u, 0x0200u) << "P17 the active advertisement is 1000BASE-T only, " << arm;
    EXPECT_EQ(f.peer.active_speed, 0u) << "P17 a 100BASE-TX-only partner has no link, " << arm;
    EXPECT_EQ(f.peer.word, 0u) << "P17 a 100BASE-TX-only partner has no link, " << arm;
    EXPECT_EQ(f.phy.renegotiations, 0u)
        << "P17 the repair restarts negotiation itself, THE OUTCOME owing none, " << arm;
    const unsigned restarts = f.peer.restarts;
    f.next();
    f.next();
    EXPECT_EQ(f.peer.restarts, restarts) << "P17 no restart once the advertisement in force is the verified one, "
                                         << arm;
}

TEST_F(PlatPhy, P17TheRepairedAdvertisementIsTheOneInForce) {
    // at boot: register 4's writes dropped through the first poll, a partner of 100BASE-TX full duplex alone
    peer.gigabit(7u);
    peer.negotiates = true;
    peer.regs[5] = 0x0101u;
    peer.regs[10] = 0x0000u;
    peer.link(false);
    peer.ignored = 4u;
    arm_again();
    (void)poll(now);
    EXPECT_EQ(peer.active_speed, 100u) << "P17 the first restart negotiated the dropped write's 10/100 advertisement";
    peer.ignored = 32u;
    for (unsigned k = 0; k < 10u; ++k) next();
    expect_in_force(*this, "at boot");
    // after a loss: a 1000BASE-T link, then the PHY reset to its defaults behind a partner of 100BASE-TX full
    // duplex alone, renegotiating on them, the repair's first register-4 write dropped
    peer.regs[5] = 0x01e1u;
    peer.regs[10] = 0x0c00u;
    peer.negotiate();
    next();
    next();
    EXPECT_EQ(peer.word, kGigFull) << "P17 a 1000BASE-T partner links at 1000 Mb/s";
    peer.regs[4] = 0x01e1u;
    peer.regs[9] = 0x0300u;
    peer.regs[5] = 0x0101u;
    peer.regs[10] = 0x0000u;
    peer.negotiate();
    peer.latched_down = true;
    peer.ignored = 4u;
    next();
    EXPECT_EQ(peer.active_speed, 100u) << "P17 the loss's first restart negotiated 10/100 again";
    peer.ignored = 32u;
    for (unsigned k = 0; k < 10u; ++k) next();
    expect_in_force(*this, "after a loss");
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

// P18's PHY, a fresh one: negotiated on its defaults (10/100 and 1000BASE-T advertised) with a partner of 100BASE-TX
// full duplex alone, so a 100 Mb/s link is in force before the boot's advertisement.
void hundred_in_force(PlatPhy& f) {
    f.peer = phy_peer::Peer{};
    f.peer.w = kBus.mdio_w;
    f.peer.r = kBus.mdio_r;
    f.peer.status = kBus.link_status;
    f.peer.word = PLAT_TEST_LINK_RESET;
    f.peer.gigabit(7u);
    f.peer.negotiates = true;
    f.peer.regs[5] = 0x0101u;
    f.peer.regs[10] = 0x0000u;
    f.peer.negotiate();
}

// The words published from publication `k` on that are a link up below 1000 Mb/s.
std::vector<std::uint32_t> below_gigabit(const PlatPhy& f, std::size_t k) {
    std::vector<std::uint32_t> out;
    for (const std::uint32_t w : f.words_since(k)) {
        if ((w & CTRL_PLAT_PHY_LINK_UP) != 0u && (w >> CTRL_PLAT_PHY_SPEED_LSB & 3u) != CTRL_PLAT_PHY_SPEED_1000) {
            out.push_back(w);
        }
    }
    return out;
}

TEST_F(PlatPhy, P18TheRestartIsVerifiedByItsOutcome) {
    // the boot's restart write lost once: 4 and 9 read back, and the 100 Mb/s negotiation stays in force
    hundred_in_force(*this);
    peer.drop_restarts = 1u;
    arm_again();
    (void)poll(now);
    ASSERT_EQ(peer.restarts, 0u) << "P18 the boot's restart write was lost";
    ASSERT_TRUE(peer.regs[4] == 0x0001u && peer.regs[9] == 0x0200u) << "P18 4 and 9 read back";
    ASSERT_EQ(peer.active_speed, 100u) << "P18 the earlier negotiation stays in force";
    EXPECT_EQ(phy.renegotiations, 1u) << "P18 the outcome's restart is counted";
    EXPECT_EQ(peer.word, 0u) << "P18 a link below 1000BASE-T is published down";
    next();
    EXPECT_EQ(peer.restarts, 1u) << "P18 one extra restart";
    EXPECT_EQ(peer.active_speed, 0u) << "P18 no link at 100 after recovery";
    EXPECT_EQ(peer.active_anar & 0x03e0u, 0u) << "P18 no link at 100 after recovery";
    EXPECT_EQ(phy.adv, 0u) << "P18 the advertisement verified again";
    for (unsigned k = 0; k < 10u; ++k) next();
    EXPECT_EQ(peer.restarts, 1u) << "P18 one extra restart";
    EXPECT_EQ(phy.renegotiations, 1u) << "P18 the outcome's restart is counted";
    EXPECT_TRUE(below_gigabit(*this, 0).empty()) << "P18 no link below 1000BASE-T is ever published";
    // a link that comes up below 1000BASE-T: nothing owed while its negotiation is incomplete (BMSR bit 5), a
    // restart once it completes
    peer.link(true);
    peer.regs[1] &= static_cast<std::uint16_t>(~0x0020u);
    next();
    EXPECT_EQ(phy.renegotiations, 1u) << "P18 an incomplete negotiation owes no restart";
    peer.regs[1] |= 0x0020u;
    next();
    EXPECT_EQ(phy.renegotiations, 2u) << "P18 a negotiation completed below 1000BASE-T owes a restart";
    next();
    EXPECT_EQ(peer.restarts, 2u) << "P18 a negotiation completed below 1000BASE-T owes a restart";
    EXPECT_EQ(peer.active_speed, 0u) << "P18 no link at 100 after recovery";
    EXPECT_TRUE(below_gigabit(*this, 0).empty()) << "P18 no link below 1000BASE-T is ever published";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P18OneRestartAPollUntilOneTakes) {
    // the restart write lost three times: the outcome restarts once a poll, each counted, until one takes
    hundred_in_force(*this);
    peer.drop_restarts = 3u;
    arm_again();
    (void)poll(now);
    EXPECT_EQ(phy.renegotiations, 1u) << "P18 the outcome's restart is counted";
    for (unsigned k = 2; k <= 4u; ++k) {
        const std::size_t from = peer.frames.size();
        next();
        EXPECT_EQ(restart_writes(*this, from), 1u) << "P18 one restart a poll, paced like the poll, poll " << k;
        EXPECT_EQ(phy.renegotiations, k < 4u ? k : 3u) << "P18 the outcome's restart is counted, poll " << k;
    }
    EXPECT_EQ(peer.restarts, 1u) << "P18 the fourth restart write takes";
    EXPECT_EQ(peer.active_speed, 0u) << "P18 no link at 100 after recovery";
    const std::size_t from = peer.frames.size();
    for (unsigned k = 0; k < 4u; ++k) next();
    EXPECT_EQ(restart_writes(*this, from), 0u) << "P18 no restart once the negotiation in force is the verified one";
    EXPECT_TRUE(below_gigabit(*this, 0).empty()) << "P18 no link below 1000BASE-T is ever published";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
    // the count saturates: a PHY that loses every restart write is counted to 0xffff and no further
    hundred_in_force(*this);
    peer.drop_restarts = 2u;
    arm_again();
    phy.renegotiations = 0xfffeu;
    (void)poll(now);
    EXPECT_EQ(phy.renegotiations, 0xffffu) << "P18 the count saturates at 0xffff";
    next();
    EXPECT_EQ(phy.renegotiations, 0xffffu) << "P18 the count saturates at 0xffff";
}

TEST_F(PlatPhy, P18OnlyAMissingGigabitLinkOwesARestart) {
    // a lost restart write whose earlier negotiation is 1000BASE-T: the link is the advertisement's, nothing owed
    hundred_in_force(*this);
    peer.regs[5] = 0x01e1u;
    peer.regs[10] = 0x0c00u;
    peer.negotiate();
    peer.drop_restarts = 1u;
    arm_again();
    (void)poll(now);
    next();
    EXPECT_EQ(peer.word, kGigFull) << "P18 a negotiation at 1000BASE-T is published";
    EXPECT_EQ(phy.renegotiations, 0u) << "P18 a negotiation at 1000BASE-T owes no restart";
    // a 10/100 PHY (1000BASE-T half duplex alone): register 4 alone, and its 100BASE-TX full duplex link is the
    // advertisement's, so the outcome owes nothing (THE RATE FLOOR)
    hundred_in_force(*this);
    peer.regs[15] = 0x1000u;
    peer.regs[9] = 0x0100u;
    arm_again();
    (void)poll(now);
    next();
    next();
    EXPECT_TRUE(written(*this, 9u, 0).empty()) << "P18 a 10/100 PHY's register 9 is never written";
    EXPECT_EQ(peer.word, kFull100) << "P18 a 10/100 PHY's 100BASE-TX full duplex link is published";
    EXPECT_EQ(phy.renegotiations, 0u) << "P18 a 10/100 PHY's 100BASE-TX full duplex link owes no restart";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P19TheBootFormsTheLinkOnce) {
    // a PHY that holds the advertisement, its link up at 1000BASE-T full duplex before the boot, a restart latching a
    // loss of its own as a real PHY's renegotiation does
    peer.gigabit(7u);
    peer.regs[4] = 0x0001u;
    peer.regs[9] = 0x0200u;
    peer.restart_drops = true;
    const std::size_t pubs = peer.published.size(), from = peer.frames.size();
    arm_again();
    (void)poll(now);
    next();
    next();
    next();
    EXPECT_EQ(peer.restarts, 0u) << "P19 the boot restarts no negotiation the PHY already holds";
    const auto w = writes_since(from);
    EXPECT_TRUE(w.size() == 2u && w[0].reg == 9u && w[0].value == 0x0200u && w[1].reg == 4u && w[1].value == 0x0001u)
        << "P19 the boot writes the advertisement all the same, 9 then 4, and no restart";
    EXPECT_EQ(phy.adv, 0u) << "P19 and verifies it";
    // the arm's link down and the probe's misses below the PHY's address, then the PHY's link, and never down again
    const auto words = words_since(pubs);
    std::size_t first_up = 0;
    while (first_up < words.size() && words[first_up] != kGigFull) ++first_up;
    bool held = !words.empty() && first_up < words.size();
    for (std::size_t k = 0; k < words.size(); ++k) held = held && words[k] == (k < first_up ? 0u : kGigFull);
    EXPECT_TRUE(held)
        << "P19 the link is formed once: down as the poll arms, then the PHY's link, published up and never down";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P20TheArmPublishesLinkDownFirst) {
    EXPECT_EQ(PLAT_TEST_LINK_RESET & CTRL_PLAT_PHY_LINK_UP, 0u) << "P20 the split's word resets to link down";
    // the word as a CPU reset alone leaves it (LiteX's cpu_rst keeps the CSRs): link up at 1000 Mb/s full duplex, as
    // the last boot's poll published it
    peer.word = kGigFull;
    const std::size_t pubs = peer.published.size(), frames = peer.frames.size();
    arm_again();
    ASSERT_EQ(peer.published.size(), pubs + 1u) << "P20 arming publishes link down";
    EXPECT_EQ(peer.published.back().word, 0u) << "P20 arming publishes link down";
    EXPECT_EQ(peer.word, 0u) << "P20 so the datapath sees no link until a poll publishes the PHY's";
    EXPECT_EQ(peer.frames.size(), frames) << "P20 before any MDIO frame";
    const std::size_t at = peer.published.back().at;
    (void)poll(now);
    ASSERT_GT(peer.frames.size(), frames);
    EXPECT_GT(peer.frames[frames].at, at) << "P20 before any MDIO frame";
    EXPECT_EQ(peer.word, kGigFull) << "P20 and the first poll publishes the PHY's verified link";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P21TheOutcomeStandsBehindTheBoot) {
    // the registers hold the advertisement while the 100 Mb/s negotiation of the defaults is still in force
    hundred_in_force(*this);
    peer.regs[4] = 0x0001u;
    peer.regs[9] = 0x0200u;
    arm_again();
    (void)poll(now);
    EXPECT_EQ(peer.restarts, 0u) << "P21 the boot restarts nothing: the PHY holds the advertisement";
    EXPECT_EQ(peer.word, 0u) << "P21 but the 100 Mb/s negotiation in force is published down";
    EXPECT_EQ(phy.renegotiations, 1u) << "P21 THE OUTCOME owes the restart the boot did not take";
    next();
    EXPECT_EQ(peer.restarts, 1u) << "P21 and the next poll takes it";
    EXPECT_EQ(peer.active_speed, 0u) << "P21 so a 100BASE-TX-only partner has no link";
    EXPECT_TRUE(below_gigabit(*this, 0).empty()) << "P21 no link below 1000BASE-T is ever published";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

// A PHY at address 7 holding the advertisement in registers 4 and 9, BMCR `bmcr`, its link up.
void held_advertisement(PlatPhy& f, std::uint16_t bmcr) {
    f.peer = phy_peer::Peer{};
    f.peer.w = kBus.mdio_w;
    f.peer.r = kBus.mdio_r;
    f.peer.status = kBus.link_status;
    f.peer.word = PLAT_TEST_LINK_RESET;
    f.peer.gigabit(7u);
    f.peer.regs[4] = 0x0001u;
    f.peer.regs[9] = 0x0200u;
    f.peer.regs[0] = bmcr;
}

TEST_F(PlatPhy, P22TheBootRestartsAPhyNotNegotiating) {
    // forced 100 Mb/s full duplex with autonegotiation off (22.2.4.1.4), no negotiation completed
    held_advertisement(*this, 0x2100u);
    peer.regs[1] &= ~0x0020u;
    arm_again();
    (void)poll(now);
    EXPECT_EQ(peer.restarts, 1u) << "P22 the boot's first poll restarts a forced PHY";
    EXPECT_NE(peer.regs[0] & 0x1000u, 0u) << "P22 the boot enables autonegotiation on a forced PHY";
    next();
    EXPECT_EQ(peer.restarts, 1u) << "P22 the boot restarts a forced PHY once";
    EXPECT_NE(peer.word, kFull100) << "P22 the forced 100 Mb/s link is never published";
    EXPECT_TRUE(below_gigabit(*this, 0).empty()) << "P22 no link below 1000BASE-T is ever published";
    // forced 100, 10 and 1000 Mb/s, isolated (22.2.4.1.6) and resetting, each restart negotiating as a PHY's does
    const std::uint16_t bmcr[5] = {0x2100u, 0x0000u, 0x0140u, 0x1400u, 0x9000u};
    for (unsigned k = 0; k < 5u; ++k) {
        held_advertisement(*this, bmcr[k]);
        peer.negotiates = true;
        arm_again();
        (void)poll(now);
        EXPECT_EQ(peer.restarts, 1u) << "P22 the boot's first poll restarts a PHY not negotiating, case " << k;
        next();
        next();
        EXPECT_EQ(peer.restarts, 1u) << "P22 the boot restarts a PHY not negotiating once, case " << k;
        EXPECT_EQ(peer.regs[0] & 0x9400u, 0x1000u) << "P22 autonegotiation on, isolate and reset clear, case " << k;
        EXPECT_EQ(peer.word, kGigFull) << "P22 the link is the advertisement's, case " << k;
        EXPECT_TRUE(below_gigabit(*this, 0).empty()) << "P22 no link below 1000BASE-T is ever published, case " << k;
    }
    // the loss path: a loss with BMCR forced restarts as the boot does
    held_advertisement(*this, 0x1000u);
    peer.negotiates = true;
    arm_again();
    (void)poll(now);
    ASSERT_EQ(peer.restarts, 0u) << "a PHY that holds the advertisement is not restarted (P19)";
    peer.regs[0] = 0x2100u;
    peer.latched_down = true;
    next();
    next();
    EXPECT_EQ(peer.restarts, 1u) << "P22 a loss with BMCR forced restarts it once";
    EXPECT_EQ(peer.word, kGigFull) << "P22 the link is the advertisement's after the loss";
    EXPECT_TRUE(below_gigabit(*this, 0).empty()) << "P22 no link below 1000BASE-T is ever published";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P23AForcedModeIsNeverPublishedUp) {
    // the link up at 1000BASE-T, then BMCR forced to 100 Mb/s full duplex with no loss
    peer.negotiates = true;
    found();
    const std::size_t pubs = peer.published.size();
    const unsigned counted = phy.renegotiations;
    peer.regs[0] = 0x2100u;
    next();
    EXPECT_EQ(peer.word, 0u) << "P23 a forced mode on a PHY the advertisement is for is published down";
    EXPECT_EQ(phy.renegotiations, counted + 1u) << "P23 its renegotiation is counted";
    unsigned restarts = peer.restarts;
    next();
    EXPECT_EQ(peer.restarts, restarts + 1u) << "P23 the next poll restarts it";
    EXPECT_NE(peer.regs[0] & 0x1000u, 0u) << "P23 with autonegotiation enabled";
    EXPECT_EQ(peer.word, kGigFull) << "P23 and the link is the advertisement's again";
    // isolated with no loss
    peer.regs[0] = 0x1400u;
    next();
    EXPECT_EQ(peer.word, 0u) << "P23 an isolated PHY is published down";
    restarts = peer.restarts;
    next();
    EXPECT_EQ(peer.restarts, restarts + 1u) << "P23 the next poll restarts it";
    EXPECT_EQ(peer.regs[0] & 0x0400u, 0u) << "P23 and the restart clears isolate";
    EXPECT_EQ(peer.word, kGigFull) << "P23 and the link is the advertisement's again";
    EXPECT_TRUE(below_gigabit(*this, pubs).empty()) << "P23 no link below 1000BASE-T is ever published";
    // the boot's restart lost on a forced PHY: BMCR stays forced and 4 and 9 read back
    held_advertisement(*this, 0x2100u);
    peer.negotiates = true;
    peer.drop_restarts = 1u;
    arm_again();
    (void)poll(now);
    ASSERT_EQ(peer.restarts, 0u) << "the boot's restart write was lost";
    ASSERT_EQ(peer.regs[0], 0x2100u) << "BMCR stays forced";
    EXPECT_EQ(peer.word, 0u) << "P23 the forced link a lost restart left is published down";
    next();
    EXPECT_EQ(peer.restarts, 1u) << "P23 the next poll restarts it";
    EXPECT_EQ(peer.word, kGigFull) << "P23 and the link is the advertisement's";
    EXPECT_TRUE(below_gigabit(*this, 0).empty()) << "P23 no link below 1000BASE-T is ever published";
    // a 10/100 PHY (1000BASE-T half duplex alone) forced to 100 Mb/s full duplex, 10 Mb/s full and half duplex: each
    // published down and renegotiated (THE RATE FLOOR)
    held_advertisement(*this, 0x1000u);
    peer.regs[15] = 0x1000u;
    peer.regs[9] = 0x0100u;
    peer.regs[10] = 0x0000u;   // no 1000BASE-T partner: a forced PHY resolves from registers 4 and 5
    arm_again();
    (void)poll(now);
    const std::size_t at = peer.published.size();
    const std::uint16_t forced[3] = {0x2100u, 0x0100u, 0x0000u};
    for (unsigned k = 0; k < 3u; ++k) {
        peer.regs[0] = forced[k];
        next();
        EXPECT_EQ(peer.word, 0u) << "P23 a 10/100 PHY's forced mode is published down, case " << k;
        restarts = peer.restarts;
        next();
        EXPECT_EQ(peer.restarts, restarts + 1u) << "P23 and the next poll restarts it, case " << k;
    }
    for (const std::uint32_t w : words_since(at)) {
        EXPECT_TRUE(w == 0u || w == kFull100) << "P23 a 10/100 PHY publishes no forced mode: " << hex(w, 1);
    }
    EXPECT_TRUE(written(*this, 9u, 0).empty()) << "P23 a 10/100 PHY's register 9 is never written";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

// The writes of one poll on a fresh arm of `bus`, the peer at the release's gigabit register file.
std::vector<phy_peer::Frame> boot_writes(PlatPhy& t, const ctrl_plat_phy_bus& b)
{
    t.arm(b);
    const std::size_t frames = t.peer.frames.size();
    (void)t.poll(t.now);
    return t.writes_since(frames);
}

TEST_F(PlatPhy, P24TheSpeedsAdvertise100BaseTxBesideGigabit) {
    const auto w = boot_writes(*this, kBus100);
    ASSERT_EQ(w.size(), 3u) << "P24 registers 9, 4 and 0 written once each";
    EXPECT_EQ(w[0].reg, 9u);
    EXPECT_EQ(w[0].value & 0x0300u, 0x0200u) << "P24 1000BASE-T full duplex and not half";
    EXPECT_EQ(w[1].reg, 4u);
    EXPECT_EQ(w[1].value & 0x03e0u, 0x0100u) << "P24 100BASE-TX full duplex alone below 1000 Mb/s";
    EXPECT_EQ(w[1].value & 0x4000u, 0u) << "P24 the reserved bit 14 cleared";
    EXPECT_EQ(w[1].value & 0x001fu, 0x0001u) << "P24 the selector field kept";
    EXPECT_EQ(w[2].reg, 0u);
    EXPECT_NE(w[2].value & 0x0200u, 0u) << "P24 negotiation restarted after the change (28.2.4.1.3)";
    EXPECT_EQ(peer.regs[4] & 0x03e0u, 0x0100u) << "P24 the advertisement read back";
    EXPECT_EQ(phy.adv, 0u) << "P24 the advertisement verified";
    EXPECT_EQ(peer.word, kGigFull) << "P24 a 1000BASE-T partner links at 1000 Mb/s";
    const std::size_t frames = peer.frames.size();
    next();
    EXPECT_TRUE(writes_since(frames).empty()) << "P24 nothing written while the link stands";
    // without THE SPEEDS, #840's advertisement: no mode below 1000 Mb/s
    peer.gigabit(7u);
    const auto g = boot_writes(*this, kBus);
    ASSERT_EQ(g.size(), 3u);
    EXPECT_EQ(g[1].value & 0x03e0u, 0u) << "P24 a 1000 Mb/s MAC advertises no 100BASE-TX";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P25TheSpeedsResolveTheHighestCommonMode) {
    peer.negotiates = true;
    peer.restart_drops = true;
    peer.regs[5] = 0x0101u;   // the partner: 100BASE-TX full duplex and 1000BASE-T full duplex
    peer.regs[10] = 0x0800u;
    arm(kBus100);
    (void)poll(now);
    next();
    EXPECT_EQ(peer.word, kGigFull) << "P25 1000BASE-T full duplex where both offer it";
    // the partner drops 1000BASE-T and negotiates again
    peer.regs[10] = 0x0000u;
    peer.negotiate();
    peer.latched_down = true;
    next();
    next();
    EXPECT_EQ(peer.word, kFull100) << "P25 100BASE-TX full duplex where the partner has no 1000BASE-T";
    // a partner with half duplex and 10 Mb/s alone
    peer.regs[5] = 0x00a1u;
    peer.negotiate();
    peer.latched_down = true;
    next();
    next();
    EXPECT_EQ(peer.word, 0u) << "P25 no full-duplex mode in common is no link";
    peer.regs[5] = 0x0061u;
    peer.negotiate();
    next();
    EXPECT_EQ(peer.word, 0u) << "P25 10BASE-T never links";
    // back to 1000BASE-T
    peer.regs[5] = 0x0101u;
    peer.regs[10] = 0x0800u;
    peer.negotiate();
    next();
    next();
    EXPECT_EQ(peer.word, kGigFull) << "P25 the return to 1000BASE-T";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P26TheOutcomeWith100BaseTxAdvertised) {
    // the boot's restart lost: the PHY's own earlier negotiation, 100BASE-TX half duplex, stays in force
    peer.regs[5] = 0x0081u;
    peer.regs[10] = 0x0000u;
    peer.drop_restarts = 1u;
    arm(kBus100);
    (void)poll(now);
    ASSERT_EQ(peer.restarts, 0u) << "the boot's restart write was lost";
    EXPECT_EQ(peer.word, 0u) << "P26 a link in a mode the advertisement does not name is published down";
    EXPECT_EQ(phy.renegotiations, 1u) << "P26 and its restart is owed, counted";
    next();
    EXPECT_EQ(peer.restarts, 1u) << "P26 the next poll restarts negotiation";
    // a 100BASE-TX full duplex link owes no restart
    peer.regs[5] = 0x0101u;
    next();
    next();
    EXPECT_EQ(peer.word, kFull100) << "P26 100BASE-TX full duplex is the advertisement's";
    const unsigned restarts = peer.restarts;
    next();
    next();
    EXPECT_EQ(peer.restarts, restarts) << "P26 a 100BASE-TX full duplex link owes no restart";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

// A dump taken between polls, to its end.
void dump(PlatPhy& t)
{
    const std::uint32_t before = t.phy.dumps;
    ctrl_plat_phy_dump(&t.phy);
    for (unsigned n = 0; n < 64u && t.phy.dumps == before; ++n) (void)t.call(t.now);
}

TEST_F(PlatPhy, P27TheReasonNamesTheLink) {
    EXPECT_STREQ(ctrl_plat_phy_reason(&phy), "NOPHY") << "P27 no PHY found yet";
    found();
    dump(*this);
    EXPECT_STREQ(ctrl_plat_phy_reason(&phy), "UP") << "P27 the published link";
    struct Case {
        std::uint16_t bmcr, bmsr, aner, gctrl, gstat, anlpar;
        const char* why;
    };
    const Case cases[] = {
        {0x1000u, 0x0109u, 0x0000u, 0x0200u, 0x0000u, 0x0000u, "SILENT"},
        {0x1000u, 0x0109u, 0x0001u, 0x0200u, 0x0000u, 0x01e1u, "PAGES"},
        {0x1000u, 0x0129u, 0x0001u, 0x0200u, 0x8000u, 0x01e1u, "MSFAULT"},
        {0x1000u, 0x0129u, 0x0001u, 0x0200u, 0x0000u, 0x0021u, "NOCOMMON"},
        {0x1000u, 0x0129u, 0x0001u, 0x0200u, 0x0800u, 0x0001u, "TRAINING"},
        {0x0140u, 0x0109u, 0x0000u, 0x0200u, 0x0000u, 0x0000u, "FORCED"},
    };
    peer.fault_latches = true;   // 10.15 latches high and clears on a read (Table 40-3), as a PHY's does
    for (const Case& c : cases) {
        // the poll reads the case's BMSR and, on a link down, its register 10 (THE PREFERENCE, P38), which it never
        // writes; the registers it may write are set again after it, so the dump reads the case
        peer.regs[1] = c.bmsr;
        peer.regs[10] = c.gstat;
        next();
        peer.regs[0] = c.bmcr;
        peer.regs[6] = c.aner;
        peer.regs[9] = c.gctrl;
        peer.regs[5] = c.anlpar;
        dump(*this);
        EXPECT_STREQ(ctrl_plat_phy_reason(&phy), c.why) << "P27 " << c.why;
    }
}

TEST_F(PlatPhy, P28TheReadoutReadsItsRegistersBetweenPolls) {
    ctrl_plat_phy unarmed{};
    ctrl_plat_phy_dump(&unarmed);
    EXPECT_EQ(unarmed.dump, 0u) << "P28 an unarmed poll owes no dump";
    found();
    for (unsigned r = 0; r < 32u; ++r) peer.regs[r] = static_cast<std::uint16_t>(0x1100u + r);
    peer.regs[1] = 0x796du;
    peer.regs[2] = 0x001cu;
    const std::size_t frames = peer.frames.size();
    ctrl_plat_phy_dump(&phy);
    std::vector<unsigned> per_call;
    for (unsigned n = 0; n < 64u && phy.dump != 0u; ++n) {
        const std::size_t before = peer.frames.size();
        (void)call(now);
        per_call.push_back(static_cast<unsigned>(peer.frames.size() - before));
    }
    EXPECT_EQ(per_call, std::vector<unsigned>(CTRL_PLAT_PHY_DUMP_REGS, 1u)) << "P28 one frame a call";
    EXPECT_EQ(regs_since(frames),
              (std::vector<unsigned>{0, 2, 3, 4, 5, 6, 9, 10, 15, 16, 17, 19, 24, 27, 31}))
        << "P28 the fifteen registers in order, never BMSR";
    EXPECT_TRUE(writes_since(frames).empty()) << "P28 reads only";
    EXPECT_EQ(phy.dumps, 1u) << "P28 completed once, counted";
    for (unsigned k = 0; k < CTRL_PLAT_PHY_DUMP_REGS; ++k) {
        EXPECT_EQ(phy.dumped[k], peer.read_register(ctrl_plat_phy_dump_regs[k])) << "P28 each value read, index " << k;
    }
    // a poll due goes first
    now += CTRL_PLAT_PHY_POLL_US;
    ctrl_plat_phy_dump(&phy);
    const std::size_t at = peer.frames.size();
    (void)call(now);
    EXPECT_EQ(peer.frames[at].reg, CTRL_PLAT_PHY_BMSR) << "P28 a poll due takes its frame before a dump's";
    (void)poll(now);
    EXPECT_EQ(phy.dumps, 2u) << "P28 the dump completes after the poll";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P29AMasterSlaveFaultFlipsThePortType) {
    peer.fault_latches = true;
    peer.regs[9] = 0x1200u;   // manual configuration, SLAVE, the PHY's single-port type
    found();
    EXPECT_EQ(peer.regs[9] & 0x1c00u, 0x1000u) << "P29 the PHY's own port type and its manual configuration kept";
    peer.regs[9] = 0x0200u;
    peer.link(false);
    peer.latched_down = true;
    next();
    next();
    const std::size_t frames = peer.frames.size();
    next();
    auto regs = regs_since(frames);
    EXPECT_EQ(regs, (std::vector<unsigned>{1, 1, 10})) << "P29 a link down reads 10 after the current BMSR";
    EXPECT_TRUE(writes_since(frames).empty()) << "P29 a link down without a fault writes nothing";
    // a configuration fault
    const unsigned restarts = peer.restarts;
    const std::uint16_t renegotiations = phy.renegotiations;
    peer.regs[10] = 0x8000u;
    next();
    EXPECT_EQ(phy.ms_faults, 1u) << "P29 the fault counted";
    next();
    EXPECT_EQ(peer.regs[9] & 0x0400u, 0x0400u) << "P29 a configuration fault on a link down flips the port type to multiport";
    EXPECT_EQ(peer.regs[9] & 0x0300u, 0x0200u) << "P29 1000BASE-T full duplex still advertised";
    EXPECT_EQ(peer.restarts, restarts + 1u) << "P29 and negotiation restarts with it";
    EXPECT_EQ(phy.renegotiations, renegotiations + 1u) << "P29 the restart counted";
    const unsigned held = peer.restarts;
    next();
    next();
    EXPECT_EQ(peer.restarts, held) << "P29 the flipped port type is verified and held";
    EXPECT_EQ(peer.regs[9] & 0x0400u, 0x0400u) << "P29 the flipped port type is verified and held";
    // a second fault flips it back
    peer.regs[10] = 0x8000u;
    next();
    next();
    EXPECT_EQ(peer.regs[9] & 0x0400u, 0u) << "P29 a second fault flips it back to single-port";
    EXPECT_EQ(phy.ms_faults, 2u) << "P29 the second fault counted";
    // a lost advertisement after a flip is written with the preference, not the PHY's reset value
    peer.regs[10] = 0x8000u;
    next();
    next();
    ASSERT_EQ(peer.regs[9] & 0x0400u, 0x0400u) << "the third fault flipped it to multiport again";
    peer.regs[10] = 0x0c00u;   // the partner's 1000BASE-T ability, as found() left it
    peer.link(true);
    next();
    ASSERT_EQ(peer.word, kGigFull) << "the link up at 1000BASE-T, nothing owed";
    peer.regs[9] = 0x0200u;   // the PHY loses the port type alone, behind a loss
    peer.link(false);
    peer.latched_down = true;
    const unsigned before = peer.restarts;
    next();
    EXPECT_EQ(peer.regs[9] & 0x0700u, 0x0600u) << "P29 the flipped port type is verified and held";
    EXPECT_EQ(peer.restarts, before + 1u)
        << "P29 the flipped port type is verified and held: a PHY that lost it is restarted, so it is in force";
    // a 10/100 PHY is never read for it
    peer.gigabit(7u);
    peer.regs[1] = 0x0024u;
    peer.regs[15] = 0u;
    arm_again();
    (void)poll(now);
    peer.link(false);
    peer.latched_down = true;
    const std::size_t at = peer.frames.size();
    next();
    next();
    for (const unsigned r : regs_since(at)) EXPECT_NE(r, 10u) << "P29 a 10/100 PHY is never read for the fault";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}


TEST_F(PlatPhy, P30ThePreferenceNeedsWhatItReads) {
    peer.fault_latches = true;
    found();
    const std::uint16_t port = peer.regs[9] & 0x0400u;
    peer.link(false);
    peer.latched_down = true;
    next();
    next();
    // a configuration fault (10.15) whose read the PHY does not acknowledge
    const unsigned restarts = peer.restarts;
    peer.regs[10] = 0x8000u;
    peer.nak = 10u;
    next();
    next();
    EXPECT_EQ(phy.ms_faults, 0u) << "P30 a fault whose status read is not acknowledged is not counted";
    EXPECT_EQ(peer.regs[9] & 0x0400u, port) << "P30 nor flips the port type";
    EXPECT_EQ(peer.restarts, restarts) << "P30 nor restarts negotiation";
    // the count at its top stays there, and the fault still flips the port type
    peer.nak = 32u;
    peer.regs[10] = 0x8000u;
    phy.ms_faults = 0xffu;
    next();
    next();
    EXPECT_EQ(phy.ms_faults, 0xffu) << "P30 the fault count saturates at 255";
    EXPECT_NE(peer.regs[9] & 0x0400u, port) << "P30 a fault at the count's top still flips the port type";
    // before register 9 is first read: the extended status (15) unacknowledged, so the advertisement, and its read
    // of 9, wait; the link down reads 10, which holds a fault
    peer.gigabit(7u);
    peer.link(false);
    peer.regs[10] = 0x8000u;
    peer.nak = 15u;
    arm_again();
    const std::size_t frames = peer.frames.size();
    (void)poll(now);
    EXPECT_EQ(regs_since(frames).back(), 10u) << "P30 the link down read register 10";
    EXPECT_EQ(phy.multiport, CTRL_PLAT_PHY_PORT_UNREAD) << "P30 register 9 not yet read";
    EXPECT_EQ(phy.ms_faults, 0u) << "P30 a fault before register 9 is read flips nothing";
    EXPECT_TRUE(writes_since(frames).empty()) << "P30 and writes nothing";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P31TheReasonIsDownWhenARegisterIsUnreadable) {
    found();
    peer.link(false);
    peer.latched_down = true;
    next();
    ASSERT_EQ(peer.word, 0u) << "the loss published";
    peer.nak = 5u;   // the partner's base page
    dump(*this);
    EXPECT_EQ(phy.dumped[4], -1) << "P31 the dump keeps the register it could not read as unacknowledged";
    EXPECT_STREQ(ctrl_plat_phy_reason(&phy), "DOWN") << "P31 a register the dump could not read names no cause";
    peer.nak = 1u;   // BMSR: the poll resolves nothing
    next();
    ASSERT_LT(phy.bmsr, 0) << "the poll's BMSR read was not acknowledged";
    peer.nak = 32u;
    dump(*this);
    EXPECT_STREQ(ctrl_plat_phy_reason(&phy), "DOWN") << "P31 an unread BMSR names no cause";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P32AReadoutAskedAgainMidDumpCompletesOnce) {
    found();
    const std::size_t frames = peer.frames.size();
    ctrl_plat_phy_dump(&phy);
    (void)call(now);
    (void)call(now);
    ctrl_plat_phy_dump(&phy);   // asked again, two registers in
    EXPECT_EQ(phy.dump, 3u) << "P32 a dump asked for again goes on where it was";
    for (unsigned n = 0; n < 64u && phy.dump != 0u; ++n) (void)call(now);
    EXPECT_EQ(phy.dumps, 1u) << "P32 it completes once";
    EXPECT_EQ(regs_since(frames), (std::vector<unsigned>{0, 2, 3, 4, 5, 6, 9, 10, 15, 16, 17, 19, 24, 27, 31}))
        << "P32 each register read once, in order";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P33TheOutcomeJudgesOnlyWhatItRead) {
    // the PHY drops writes to register 4, so it keeps its own advertisement, every mode, and the boot's check
    // fails; the partner's base page offers no mode at all, and no 1000BASE-T
    peer.ignored = 4u;
    peer.regs[5] = 0x0001u;
    peer.regs[10] = 0x0000u;
    arm(kBus100);
    (void)poll(now);
    EXPECT_NE(phy.adv, 0u) << "P33 the advertisement the PHY did not take stays unverified";
    EXPECT_EQ(peer.word, 0u) << "P33 no mode in common is no link";
    EXPECT_EQ(phy.renegotiations, 0u) << "P33 THE OUTCOME counts no restart on an unverified advertisement";
    // the PHY takes it again; then a poll whose read of PHYSR is not acknowledged (THE RESOLUTION)
    peer.ignored = 32u;
    peer.regs[5] = 0x0101u;   // the partner: 100BASE-TX full duplex
    next();
    next();
    ASSERT_EQ(phy.adv, 0u) << "the advertisement verified";
    ASSERT_EQ(peer.word, kFull100) << "the link at 100BASE-TX full duplex";
    const std::uint16_t renegotiations = phy.renegotiations;
    peer.nak = 17u;
    next();
    EXPECT_EQ(peer.word, 0u) << "P33 a PHYSR the PHY does not acknowledge resolves no link";
    EXPECT_EQ(phy.renegotiations, renegotiations) << "P33 and owes no restart";
    peer.nak = 32u;
    next();
    next();
    EXPECT_EQ(peer.word, kFull100) << "P33 the poll that reads it again publishes the link";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}


TEST_F(PlatPhy, P34TheReasonIsDownWhereNegotiationAgreed) {
    arm(kBus100);
    found();
    struct Case {
        std::uint16_t gstat, anlpar;
        const char* why;
        const char* what;
    };
    const Case cases[] = {
        {0x0000u, 0x0101u, "DOWN", "P34 100BASE-TX full duplex in both pages, the link not up"},
        {0x3800u, 0x0001u, "DOWN", "P34 1000BASE-T with both receivers OK, the link not up"},
        {0x2800u, 0x0001u, "TRAINING", "P34 1000BASE-T with the remote receiver not OK"},
    };
    for (const Case& c : cases) {
        // negotiation complete, the link down (22.2.4.2.13, 22.2.4.2.10); the poll may write 4 and 9, so the dump's
        // registers are set again after it, as P27's are
        peer.regs[1] = 0x0129u;
        next();
        peer.regs[0] = 0x1000u;
        peer.regs[6] = 0x0001u;
        peer.regs[9] = 0x0200u;
        peer.regs[10] = c.gstat;
        peer.regs[5] = c.anlpar;
        dump(*this);
        EXPECT_STREQ(ctrl_plat_phy_reason(&phy), c.why) << c.what;
    }
    // a 10/100 PHY on a MAC that runs at 1000 Mb/s alone: 100BASE-TX full duplex is its advertisement's mode too
    // (THE RATE FLOOR), so the partner's page decides between agreed and no mode in common
    peer.gigabit(7u);
    peer.regs[1] = 0x002cu;
    peer.regs[9] = 0x0000u;
    peer.regs[10] = 0x0000u;
    arm(kBus);
    (void)poll(now);
    ASSERT_EQ(peer.word, kFull100) << "the 10/100 PHY's link";
    ASSERT_EQ(peer.regs[4], 0x0101u) << "the 10/100 PHY's advertisement";
    peer.link(false);
    peer.latched_down = true;
    next();
    ASSERT_EQ(peer.word, 0u) << "the loss published";
    dump(*this);
    EXPECT_STREQ(ctrl_plat_phy_reason(&phy), "DOWN") << "P34 a 10/100 PHY, 100BASE-TX full duplex in both pages";
    peer.regs[5] = 0x0041u;
    dump(*this);
    EXPECT_STREQ(ctrl_plat_phy_reason(&phy), "NOCOMMON") << "P34 a 10/100 PHY, the partner at 10 Mb/s alone";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P35AHalfDuplexLinkIsAFault) {
    // P33's PHY: it drops writes to register 4 and keeps its own advertisement, every mode; the partner offers
    // 100BASE-TX half duplex alone (Table 28B-1 bit 7) and no 1000BASE-T
    peer.ignored = 4u;
    peer.regs[5] = 0x0081u;
    peer.regs[10] = 0x0000u;
    arm(kBus100);
    (void)poll(now);
    EXPECT_EQ(peer.word, 0u) << "P35 a half-duplex link is published down, never up";
    EXPECT_EQ(phy.adv, CTRL_PLAT_PHY_ADV_OWED | CTRL_PLAT_PHY_ADV_RENEGOTIATE)
        << "P35 and the advertisement is owed again with its restart";
    EXPECT_EQ(phy.renegotiations, 0u) << "P35 which THE OUTCOME's count does not take";
    dump(*this);
    EXPECT_STREQ(ctrl_plat_phy_reason(&phy), "HALFDUPLEX") << "P35 THE REASON names it HALFDUPLEX";
    const std::size_t frames = peer.frames.size();
    const unsigned restarts = peer.restarts;
    next();
    bool rewrote = false;
    for (const phy_peer::Frame& f : writes_since(frames)) rewrote = rewrote || f.reg == 4u;
    EXPECT_TRUE(rewrote) << "P35 the next poll writes register 4 again";
    EXPECT_EQ(peer.restarts, restarts + 1u) << "P35 and restarts negotiation";
    EXPECT_EQ(peer.word, 0u) << "P35 a link that stays half duplex stays down";
    // the PHY takes the write again, and the partner offers 100BASE-TX full duplex
    peer.ignored = 32u;
    peer.regs[5] = 0x0101u;
    next();
    next();
    EXPECT_EQ(peer.word, kFull100) << "P35 the full-duplex link is published once the PHY holds the advertisement";
    // a MAC that runs at 1000 Mb/s alone, on a PHY that keeps its own register 4: 100BASE-TX is no mode it names
    peer.gigabit(7u);
    peer.ignored = 4u;
    peer.regs[5] = 0x0101u;
    peer.regs[10] = 0x0000u;
    arm(kBus);
    (void)poll(now);
    EXPECT_EQ(peer.word, 0u) << "P35 a 100BASE-TX link on a 1000 Mb/s MAC is published down";
    // a 1000BASE-T half-duplex negotiation, as a dropped write of register 9 leaves it, is HALFDUPLEX too: the poll
    // may write 4 and 9, so the dump's registers are set again after it, as P27's are
    peer.regs[1] = 0x0129u;    // negotiation complete, the link down
    next();
    peer.regs[0] = 0x1000u;
    peer.regs[9] = 0x0100u;    // 1000BASE-T half duplex alone
    peer.regs[10] = 0x0400u;   // and the partner's
    peer.regs[5] = 0x0001u;
    dump(*this);
    EXPECT_STREQ(ctrl_plat_phy_reason(&phy), "HALFDUPLEX") << "P35 a 1000BASE-T half-duplex negotiation is HALFDUPLEX";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P36TheLinkAfterARestartIsReadAfterIt) {
    // a PHY that drops its writes to register 9 keeps the advertisement owed while its 1000BASE-T link stands
    peer.ignored = 9u;
    arm_again();
    (void)poll(now);
    ASSERT_EQ(peer.word, kGigFull) << "P36 a link the boot's restart kept is published";
    ASSERT_NE(phy.adv & CTRL_PLAT_PHY_ADV_OWED, 0u) << "P36 register 9 does not read back: the advertisement is owed";
    // the next poll writes it again over that published link, and this restart drops the link it renegotiates
    peer.restart_drops = true;
    const unsigned restarts = peer.restarts;
    next();
    EXPECT_EQ(peer.restarts, restarts + 1u) << "P36 the owed advertisement is written again and restarted";
    EXPECT_EQ(peer.word, 0u)
        << "P36 the poll resolves from the BMSR after the restart: its latched loss is link down, never the link the "
           "BMSR before it read";
    // once the PHY takes register 9, the restart's loss is read and the next poll publishes the link
    peer.ignored = 32u;
    next();
    next();
    EXPECT_EQ(phy.adv, 0u) << "P36 the advertisement is verified";
    EXPECT_EQ(peer.word, kGigFull) << "P36 the link after the last restart is published";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P37AFaultADumpTakesIsThePolls) {
    // a link down whose FAULT read finds no fault, then a fault latched between two polls
    peer.fault_latches = true;
    found();
    peer.link(false);
    peer.latched_down = true;
    next();
    next();
    ASSERT_EQ(phy.ms_faults, 0u) << "P37 no fault yet";
    const std::uint16_t port = peer.regs[9] & 0x0400u;
    peer.regs[10] = 0x8000u;
    dump(*this);
    EXPECT_EQ(peer.regs[10] & 0x8000u, 0u) << "P37 the dump's read cleared the latched fault in the PHY";
    EXPECT_EQ(phy.ms_faults, 0u) << "P37 the dump counts nothing itself";
    next();
    EXPECT_EQ(phy.ms_faults, 1u) << "P37 the next poll counts the fault the dump took";
    next();
    EXPECT_NE(peer.regs[9] & 0x0400u, port) << "P37 and flips the port type, which the poll after writes";
    next();
    next();
    EXPECT_EQ(phy.ms_faults, 1u) << "P37 once: a later FAULT read finds none";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P38TheReasonNamesTheFaultThePollRead) {
    peer.fault_latches = true;
    found();
    peer.link(false);
    peer.latched_down = true;
    next();
    next();
    peer.regs[1] = 0x0129u;   // negotiation complete, the link down (P27's MSFAULT case)
    peer.regs[10] = 0x8000u;
    next();
    ASSERT_EQ(phy.ms_faults, 1u) << "P38 the poll read and counted the fault";
    ASSERT_EQ(peer.regs[10] & 0x8000u, 0u) << "P38 and its read cleared it in the PHY";
    dump(*this);
    EXPECT_STREQ(ctrl_plat_phy_reason(&phy), "MSFAULT") << "P38 THE REASON names the fault the poll counted";
    next();
    dump(*this);
    EXPECT_STRNE(ctrl_plat_phy_reason(&phy), "MSFAULT") << "P38 and no longer once a later FAULT read finds none";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P39TheReasonNamesTheFaultTheDumpRead) {
    peer.fault_latches = true;
    found();
    peer.link(false);
    peer.latched_down = true;
    next();
    next();
    peer.regs[1] = 0x0129u;   // negotiation complete, the link down (P27's MSFAULT case)
    next();
    ASSERT_EQ(phy.ms_faults, 0u) << "the poll's FAULT read found no fault";
    peer.regs[10] = 0x8000u;  // latched between two polls
    dump(*this);
    ASSERT_EQ(peer.regs[10] & 0x8000u, 0u) << "the dump's read cleared it in the PHY";
    EXPECT_STREQ(ctrl_plat_phy_reason(&phy), "MSFAULT") << "P39 THE REASON names the fault the dump's own read found";
    EXPECT_EQ(phy.ms_faults, 0u) << "P39 before any poll counts it";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P40ADumpThatCannotReadRegister10HandsNoFault) {
    peer.fault_latches = true;
    found();
    peer.link(false);
    peer.latched_down = true;
    next();
    next();
    const std::uint16_t port = peer.regs[9] & 0x0400u;
    peer.nak = 10u;   // the 1000BASE-T status
    dump(*this);
    ASSERT_EQ(phy.dumped[CTRL_PLAT_PHY_DUMP_GSTAT], -1) << "the dump's register 10 read was not acknowledged";
    peer.nak = 32u;
    next();
    next();
    next();
    EXPECT_EQ(phy.ms_faults, 0u) << "P40 a register 10 the dump could not read hands the poll no fault";
    EXPECT_EQ(peer.regs[9] & 0x0400u, port) << "P40 and the port type is not flipped";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P41AHandedFaultOutlivesAnUnreadFaultRead) {
    peer.fault_latches = true;
    found();
    peer.link(false);
    peer.latched_down = true;
    next();
    next();
    ASSERT_EQ(phy.ms_faults, 0u) << "no fault yet";
    const std::uint16_t port = peer.regs[9] & 0x0400u;
    peer.regs[10] = 0x8000u;   // latched between two polls
    dump(*this);
    ASSERT_EQ(peer.regs[10] & 0x8000u, 0u) << "the dump's read took the fault";
    peer.nak = 10u;            // the poll's FAULT read is not acknowledged
    next();
    EXPECT_EQ(phy.ms_faults, 0u) << "P41 an unacknowledged FAULT read counts nothing";
    peer.nak = 32u;
    next();
    EXPECT_EQ(phy.ms_faults, 1u) << "P41 the next acknowledged FAULT read counts the fault the dump handed";
    next();
    EXPECT_NE(peer.regs[9] & 0x0400u, port) << "P41 and flips the port type";
    next();
    next();
    EXPECT_EQ(phy.ms_faults, 1u) << "P41 once";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P42OnlyTheNamedModesArePublishedUp) {
    // Each bus, the 1000 Mb/s MAC's and THE SPEEDS', on a PHY THE ADVERTISEMENT is for: its BMSR (1) has the
    // extended status, which (15) offers 1000BASE-T full duplex, on every read, as the AX7101's RTL8211E's do (a
    // PHY whose register 15 does not is a 10/100 PHY, never written, its own resolution published: P4). Its own
    // register 4 every 10/100 mode, its reset value; register 0 negotiating, or forced at each speed and duplex and
    // at the reserved speed; the partner's base page (5) with no offer, each 10/100 offer and all four; its
    // 1000BASE-T status (10) with neither offer, each, both, and both with the MASTER-SLAVE fault; register 9 each
    // 1000BASE-T ability and both; register 15 with and without 1000BASE-T half duplex; the PHY dropping the writes
    // to 0, 4 or 9 or none; negotiating on a restart or not. Three polls each, every word published judged
    const std::uint16_t bmcr[] = {0x1000u, 0x0000u, 0x0100u, 0x2000u, 0x2100u, 0x0040u, 0x0140u, 0x2040u, 0x2140u};
    const std::uint16_t partner[] = {0x0001u, 0x0021u, 0x0041u, 0x0081u, 0x0101u, 0x01e1u};
    const std::uint16_t gstat[] = {0x0000u, 0x0400u, 0x0800u, 0x0c00u, 0x8c00u};
    const std::uint16_t gctrl[] = {0x0100u, 0x0200u, 0x0300u};
    const std::uint16_t estat[] = {0x3000u, 0x2000u};
    const unsigned drops[] = {0u, 4u, 9u, 32u};
    for (const ctrl_plat_phy_bus* b : {&kBus, &kBus100}) {
        unsigned cases = 0, other = 0, up_gig = 0, up_100 = 0;
        std::uint32_t first = 0;
        std::string where;
        for (const std::uint16_t r0 : bmcr) for (const std::uint16_t r5 : partner) for (const std::uint16_t r10 : gstat)
        for (const std::uint16_t r9 : gctrl) for (const std::uint16_t r15 : estat) for (const unsigned d : drops)
        for (const bool negotiates : {false, true}) {
            bus().reset();
            peer = phy_peer::Peer{};
            peer.w = b->mdio_w;
            peer.r = b->mdio_r;
            peer.status = b->link_status;
            peer.word = PLAT_TEST_LINK_RESET;
            peer.gigabit(7u);
            peer.regs[0] = r0;
            peer.regs[5] = r5;
            peer.regs[9] = r9;
            peer.regs[10] = r10;
            peer.regs[15] = r15;
            peer.ignored = d;
            peer.negotiates = negotiates;
            bus().phy = &peer;
            phy = ctrl_plat_phy{};
            now = 1000u;
            arm(*b);
            (void)poll(now);
            next();
            next();
            ++cases;
            for (const phy_peer::Publication& p : peer.published) {
                up_gig += p.word == kGigFull;
                up_100 += p.word == kFull100;
                if (p.word != 0u && p.word != kGigFull && (b->mac_100 == 0u || p.word != kFull100) && other++ == 0u) {
                    first = p.word;
                    where = "registers 0, 5, 9, 10, 15: " + hex(r0) + ", " + hex(r5) + ", " + hex(r9) + ", " +
                            hex(r10) + ", " + hex(r15) + "; " +
                            (d == 32u ? std::string("no write") : "the writes to register " + std::to_string(d)) +
                            " dropped; " + (negotiates ? "negotiating on a restart" : "not negotiating");
                }
            }
            ASSERT_TRUE(peer.fault.empty()) << peer.fault;
        }
        EXPECT_EQ(cases, 9u * 6u * 5u * 3u * 2u * 4u * 2u) << "P42 the sweep ran every case";
        EXPECT_EQ(other, 0u) << "P42 every word published is link down (0), 1000BASE-T or 100BASE-TX full duplex: "
                             << other << " others on the bus with mac_100 " << b->mac_100 << ", the first "
                             << hex(first, 1) << " at " << where;
        EXPECT_NE(up_gig, 0u) << "P42 the sweep publishes 1000BASE-T full duplex up";
        if (b->mac_100 != 0u) {
            EXPECT_NE(up_100, 0u) << "P42 and 100BASE-TX full duplex where the MAC runs at 100 Mb/s";
        } else {
            EXPECT_EQ(up_100, 0u) << "P42 and never 100BASE-TX where the MAC runs at 1000 Mb/s alone";
        }
    }
}

TEST_F(PlatPhy, P43NoLinkBelow100MbsIsPublished) {
    // A 10/100 PHY on the bus of a MAC without THE SPEEDS' constant, the Arty's: BMSR (1) without the extended
    // capability, or with it and an extended status (15) without 1000BASE-T full duplex, its 1000BASE-T control and
    // status (9, 10) half duplex alone where 15 offers that, else none (P18, P23). Its own register 4 every
    // 10/100 mode, its reset value; register 0 negotiating, or forced at 10 and 100 Mb/s, each duplex; the partner's
    // base page (5) with no offer, each 10/100 offer and all four; the PHY dropping the writes to 0 or 4 or none;
    // negotiating on a restart or not, from a negotiation of its own register 4 (its reset value, or an earlier
    // image's 10BASE-T full duplex alone), its first restart lost or not. Three polls each, every word published and
    // every frame judged
    const std::uint16_t bmcr[] = {0x1000u, 0x0000u, 0x0100u, 0x2000u, 0x2100u};
    const std::uint16_t partner[] = {0x0001u, 0x0021u, 0x0041u, 0x0061u, 0x0081u, 0x0101u, 0x01e1u};
    // registers 1, 15, 9 and 10
    const std::uint16_t shape[][4] = {{0x002cu, 0x0000u, 0x0000u, 0x0000u}, {0x012cu, 0x1000u, 0x0100u, 0x0400u},
                                      {0x012cu, 0x0000u, 0x0000u, 0x0000u}};
    const unsigned drops[] = {0u, 4u, 32u};
    unsigned cases = 0, other = 0, up_100 = 0, slow_offers = 0, reads = 0, wrong_rate = 0;
    std::uint32_t first = 0;
    std::string where;
    for (const auto& sh : shape) for (const std::uint16_t r0 : bmcr) for (const std::uint16_t r5 : partner)
    for (const unsigned d : drops) for (const bool negotiates : {false, true})
    for (const std::uint16_t r4 : {std::uint16_t{0x01e1u}, std::uint16_t{0x0041u}}) for (const unsigned lost : {0u, 1u}) {
        bus().reset();
        peer = phy_peer::Peer{};
        peer.w = kBus.mdio_w;
        peer.r = kBus.mdio_r;
        peer.status = kBus.link_status;
        peer.word = PLAT_TEST_LINK_RESET;
        peer.gigabit(7u);
        peer.regs[1] = sh[0];
        peer.regs[15] = sh[1];
        peer.regs[9] = sh[2];
        peer.regs[10] = sh[3];
        peer.regs[0] = r0;
        peer.regs[4] = r4;
        peer.regs[5] = r5;
        peer.ignored = d;
        peer.negotiates = negotiates;
        if (negotiates) peer.negotiate();
        peer.drop_restarts = lost;
        bus().phy = &peer;
        phy = ctrl_plat_phy{};
        now = 1000u;
        arm(kBus);
        (void)poll(now);
        next();
        next();
        ++cases;
        for (const phy_peer::Publication& p : peer.published) {
            up_100 += p.word == kFull100;
            wrong_rate += negotiates && p.word == kFull100 && p.active != 100u;
            if (p.word != 0u && p.word != kFull100 && other++ == 0u) {
                first = p.word;
                where = "registers 1, 15, 0, 5: " + hex(sh[0]) + ", " + hex(sh[1]) + ", " + hex(r0) + ", " + hex(r5) +
                        "; " + (d == 32u ? std::string("no write") : "the writes to register " + std::to_string(d)) +
                        " dropped; " + (negotiates ? "negotiating on a restart" : "not negotiating");
            }
        }
        for (const phy_peer::Frame& f : peer.frames) {
            if (f.address != 7u) continue;
            if (f.write && f.reg == 4u) slow_offers += (f.value & 0x03e0u) != 0x0100u;
            if (f.write && f.reg == 9u) ++reads;
            if (!f.write && (sh[0] & 0x0100u) == 0u && (f.reg == 9u || f.reg == 10u || f.reg == 15u)) ++reads;
        }
        ASSERT_TRUE(peer.fault.empty()) << peer.fault;
    }
    EXPECT_EQ(cases, 3u * 5u * 7u * 3u * 2u * 2u * 2u) << "P43 the sweep ran every case";
    EXPECT_EQ(other, 0u) << "P43 every word published is link down (0) or 100BASE-TX full duplex, never "
                         << hex(kFull10, 1) << ", " << hex(kHalf10, 1) << " or " << hex(kHalf100, 1) << ": " << other
                         << " others, the first " << hex(first, 1) << " at " << where;
    EXPECT_NE(up_100, 0u) << "P43 the sweep publishes 100BASE-TX full duplex up";
    EXPECT_EQ(wrong_rate, 0u) << "P43 100BASE-TX full duplex is published only on a link negotiated at it";
    EXPECT_EQ(slow_offers, 0u) << "P43 every write to register 4 advertises 100BASE-TX full duplex alone below 1000 Mb/s";
    EXPECT_EQ(reads, 0u) << "P43 register 9 is never written, and without the extended capability neither 9, 10 nor "
                            "15 is read";
}

TEST_F(PlatPhy, P44AnUnresolvedPhysrIsLinkDown) {
    // THE RESOLUTION (#1135): the pages resolve 1000BASE-T full duplex throughout, and PHYSR (17), as the test sets
    // it, reads that speed and full duplex with the resolved bit (11) or the link (10) clear, or as all ones (no
    // register there), or resolves another mode, 1000BASE-T half or 100BASE-TX full duplex: each publishes the link
    // down and owes the advertisement with its restart; PHYSR resolving 1000BASE-T full duplex again publishes it up
    found();
    peer.vendor_raw = true;
    struct Read {
        std::uint16_t physr;
        const char* what;
    };
    const Read reads[] = {{0xa000u, "a PHYSR that has not resolved the link"},
                          {0xa400u, "a PHYSR that has not resolved the link"},
                          {0xa800u, "a PHYSR that has not resolved the link"},
                          {0xffffu, "a PHYSR of all ones"},
                          {0x8c00u, "a PHYSR resolving 1000BASE-T half duplex"},
                          {0x6c00u, "a PHYSR resolving 100BASE-TX full duplex"}};
    for (const Read& r : reads) {
        peer.regs[17] = r.physr;
        next();
        EXPECT_EQ(peer.word, 0u) << "P44 " << r.what << " publishes it down (" << hex(r.physr) << ")";
        EXPECT_NE(phy.adv & CTRL_PLAT_PHY_ADV_OWED, 0u) << "P44 " << r.what << " owes the advertisement";
        peer.regs[17] = 0xac00u;
        for (unsigned k = 0; k < 4u && peer.word != kGigFull; ++k) next();
        EXPECT_EQ(peer.word, kGigFull) << "P44 after " << r.what << ", PHYSR resolving it publishes it up again";
    }
    ASSERT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(PlatPhy, P45TheCapabilityReadNowBoundsTheResolvedSpeed) {
    // THE CAPABILITY (#1135): P43's 10/100 PHY on the bus of a MAC that runs at 1000 Mb/s alone, negotiating 10BASE-T
    // full duplex from both base pages (registers 4 and 5 0x0041) and dropping the writes to register 4, its restart
    // taken: BMSR (1) without the extended capability, or with it and an extended status (15) offering no 1000BASE-T
    // or 1000BASE-T half duplex alone, registers 9 and 10 zero. For one poll PHYSR (17) reads 1000BASE-T full duplex
    // resolved, as the test sets it, then the peer's own resolution again: no poll publishes 1000BASE-T full duplex,
    // the capability as read rules it out. The control: the extended status offering 1000BASE-T full duplex
    // publishes it on that poll
    struct Shape {
        std::uint16_t bmsr, estat;
        const char* what;
    };
    const Shape shapes[] = {{0x002cu, 0x0000u, "without the extended capability"},
                            {0x012cu, 0x0000u, "with an extended status offering no 1000BASE-T"},
                            {0x012cu, 0x1000u, "with an extended status offering 1000BASE-T half duplex alone"},
                            {0x012cu, 0x2000u, "with an extended status offering 1000BASE-T full duplex (the control)"}};
    for (const Shape& sh : shapes) {
        const bool able = (sh.estat & 0x2000u) != 0u;
        bus().reset();
        peer = phy_peer::Peer{};
        peer.w = kBus.mdio_w;
        peer.r = kBus.mdio_r;
        peer.status = kBus.link_status;
        peer.word = PLAT_TEST_LINK_RESET;
        peer.gigabit(7u);
        peer.regs[0] = 0x1000u;
        peer.regs[1] = sh.bmsr;
        peer.regs[15] = sh.estat;
        peer.regs[9] = 0x0000u;
        peer.regs[10] = 0x0000u;
        peer.regs[4] = 0x0041u;
        peer.regs[5] = 0x0041u;
        peer.ignored = 4u;
        peer.negotiates = true;
        peer.negotiate();
        bus().phy = &peer;
        phy = ctrl_plat_phy{};
        now = 1000u;
        arm(kBus);
        (void)poll(now);
        next();
        const std::size_t before = peer.published.size();
        peer.vendor_raw = true;
        peer.regs[17] = 0xac00u;
        next();
        const std::vector<std::uint32_t> injected = words_since(before);
        peer.vendor_raw = false;
        next();
        next();
        unsigned gig = 0;
        for (const phy_peer::Publication& p : peer.published) gig += p.word == kGigFull;
        if (able) {
            EXPECT_EQ(injected, std::vector<std::uint32_t>{kGigFull})
                << "P45 a PHYSR resolving 1000BASE-T full duplex is published " << sh.what;
        } else {
            EXPECT_EQ(gig, 0u) << "P45 1000BASE-T full duplex is never published on a PHY " << sh.what;
            EXPECT_EQ(peer.word, 0u) << "P45 and the 10 Mb/s link stays down " << sh.what;
        }
        ASSERT_TRUE(peer.fault.empty()) << peer.fault;
    }
}

TEST_F(PlatPhy, MissingBoardCapabilityKeepsLinkDown) {
    for (unsigned reg : {1u, 15u}) {
        peer.gigabit(7u);
        peer.regs[reg] &= ~(reg == 1 ? 0x0100u : 0x2000u);
        peer.regs[5] = 0x0041u;  // 10BASE-T full duplex
        arm(kBus100);
        (void)poll(now);
        EXPECT_EQ(peer.word, 0u) << "cold start with missing capability in register " << reg;
        peer.gigabit(7u);
        next();
        ASSERT_EQ(peer.word, kGigFull);
        peer.regs[reg] &= ~(reg == 1 ? 0x0100u : 0x2000u);
        peer.regs[5] = 0x0101u;
        next();
        EXPECT_EQ(peer.word, 0u) << "inconsistent capability on established gigabit link";
    }
}

TEST_F(PlatPhy, ChangedPagesRequireASecondResolution) {
    arm(kBus100);
    found();
    peer.regs[5] = 0x0101u;
    now += CTRL_PLAT_PHY_POLL_US;
    for (unsigned i = 0; i < 32 && phy.stage != CTRL_PLAT_PHY_RESOLVED; ++i) call(now);
    ASSERT_EQ(phy.stage, CTRL_PLAT_PHY_RESOLVED);
    peer.vendor_raw = true;   // only this read of PHYSR resolves 100BASE-TX full duplex (THE RESOLUTION)
    peer.regs[17] = 0x6c00u;
    call(now);
    peer.vendor_raw = false;
    (void)poll(now);
    EXPECT_EQ(peer.word, kGigFull) << "one changed resolution cannot select the MAC speed";
    next();
    EXPECT_EQ(peer.word, kGigFull);

    // From link down, two different up words cannot establish either rate.
    arm(kBus100);
    for (unsigned i = 0; i < 64 && phy.candidate == 0u; ++i) call(now);
    ASSERT_EQ(phy.candidate, kGigFull);
    ASSERT_EQ(peer.word, 0u);
    peer.regs[10] = 0;
    (void)poll(now);
    EXPECT_EQ(peer.word, 0u) << "disagreeing resolutions cannot bring a down link up";
    next();
    EXPECT_EQ(peer.word, kFull100) << "two agreeing reads establish the new rate";
}

}  // namespace
