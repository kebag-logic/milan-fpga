// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// ctrl_plat_phy.c - the split placement's PHY poll (see ctrl_plat_phy.h).

#include "ctrl_plat_phy.h"

#include <stddef.h>
#include <string.h>

#include <generated/soc.h>

#include "ctrl_cc.h"
#include "ctrl_plat_io.h"
#include "nvm_store.h"

// THE BIT: a half period's turns at one cycle a turn of the clock the CPU runs on, the SoC's (CONFIG_CLOCK_FREQUENCY:
// the split CPU runs on the bus clock, milan_soc.CTRL_CPU_CD), and the run, in microseconds, past which a turn alone
// holds 200 ns: ceil(turns us / 200 ns)
#define CYCLES_HALF ((CONFIG_CLOCK_FREQUENCY + CTRL_PLAT_PHY_HALF_HZ - 1u) / CTRL_PLAT_PHY_HALF_HZ)
#define TIMED_ONE ((CTRL_PLAT_PHY_CALIBRATION_TURNS * 1000000u + CTRL_PLAT_PHY_HALF_HZ - 1u) / CTRL_PLAT_PHY_HALF_HZ)

static void spin(uint32_t turns)
{
	for (volatile uint32_t n = turns; n != 0u; n = n - 1u) {
	}
}

void ctrl_plat_phy_arm(struct ctrl_plat_phy *phy, const struct ctrl_plat_phy_bus *bus, uint64_t (*clock)(void *ctx),
		       void *ctx)
{
	memset(phy, 0, sizeof *phy);
	if (bus->mdio_w == 0u) {
		return;
	}
	phy->bus = *bus;
	phy->clock = clock;
	phy->ctx = ctx;
	// THE LINK BEFORE THE FIRST POLL (#972): link down until a poll publishes the PHY's verified link. The word resets
	// to it; a CPU reset alone keeps the word, so the arm writes it again. The advertisement is owed, its restart only
	// where the PHY does not hold it
	ctrl_plat_io_write32(bus->link_status, 0u);
	phy->adv = CTRL_PLAT_PHY_ADV_OWED;
	phy->multiport = CTRL_PLAT_PHY_PORT_UNREAD;
	// THE BIT: CYCLES_HALF turns, or one where a timed run of more than TIMED_ONE us (at least TIMED_ONE, less the
	// clock's resolution) shows a turn alone holds 200 ns
	phy->spin = CYCLES_HALF;
	const uint32_t before = (uint32_t)clock(ctx);
	spin(CTRL_PLAT_PHY_CALIBRATION_TURNS);
	if ((uint32_t)clock(ctx) - before > TIMED_ONE) {
		phy->spin = 1u;
	}
}

// One bit period (THE BIT): the pins with MDC low (the bit before's falling edge), a half period, the sample, MDC
// high, a half period; the next bit's first write, or the frame's release, lowers MDC.
static uint32_t bit(const struct ctrl_plat_phy *phy, bool drive, uint32_t out)
{
	const uint32_t pins = (drive ? CTRL_PLAT_PHY_OE : 0u) | (out != 0u ? CTRL_PLAT_PHY_OUT : 0u);
	ctrl_plat_io_write32(phy->bus.mdio_w, pins);
	spin(phy->spin);
	const uint32_t in = ctrl_plat_io_read32(phy->bus.mdio_r) & 1u;
	ctrl_plat_io_write32(phy->bus.mdio_w, pins | CTRL_PLAT_PHY_MDC);
	spin(phy->spin);
	return in;
}

// One Clause-22 frame at the poll's address, its 64 bit periods in one pass: the preamble's ones, then `lo`, its
// first `driven` bits driven, the pins released after. A read drives ST OP PHYAD REGAD and releases the turnaround
// and the 16 data bits; its last 32 samples stay in `value`: the turnaround's second bit at bit 16, D15 to D0 below
// it. A PHY that does not pull that turnaround bit low did not answer: -1, never a value (the release's
// acknowledgement rule). A write drives every bit (22.2.4.5) and has no reply.
static int32_t frame(const struct ctrl_plat_phy *phy, uint32_t lo, uint32_t driven)
{
	// the 64 bits as a shift register of two words: the preamble's 32 ones, then `lo`
	uint32_t hi = ~0u;
	uint32_t value = 0;
	for (uint32_t k = 0; k < CTRL_PLAT_PHY_FRAME_BITS; ++k) {
		value = value << 1 | bit(phy, k < driven, hi >> 31);
		hi = hi << 1 | lo >> 31;
		lo <<= 1;
	}
	ctrl_plat_io_write32(phy->bus.mdio_w, 0u);
	return (value & 1u << CTRL_PLAT_PHY_DATA_BITS) != 0u ? -1 : (int32_t)(value & 0xffffu);
}

static uint32_t up(uint32_t speed, uint32_t full)
{
	return CTRL_PLAT_PHY_LINK_UP | speed << CTRL_PLAT_PHY_SPEED_LSB | (full != 0u ? CTRL_PLAT_PHY_FULL_DUPLEX : 0u);
}

// The highest mode the advertisement and the link partner's ability share (22.2.4.3, Annex 28B.3's priority), or
// link down.
static uint32_t common_mode(uint32_t common)
{
	if ((common & CTRL_PLAT_PHY_AN_100_FULL) != 0u) {
		return up(CTRL_PLAT_PHY_SPEED_100, 1u);
	}
	if ((common & CTRL_PLAT_PHY_AN_100_HALF) != 0u) {
		return up(CTRL_PLAT_PHY_SPEED_100, 0u);
	}
	if ((common & CTRL_PLAT_PHY_AN_10_FULL) != 0u) {
		return up(CTRL_PLAT_PHY_SPEED_10, 1u);
	}
	return (common & CTRL_PLAT_PHY_AN_10_HALF) != 0u ? up(CTRL_PLAT_PHY_SPEED_10, 0u) : 0u;
}

// The register each stage's frame reads or writes, in enum ctrl_plat_phy_stage's order.
static const uint8_t regs[] = {0u, CTRL_PLAT_PHY_PHYID1, CTRL_PLAT_PHY_BMSR, CTRL_PLAT_PHY_BMSR, CTRL_PLAT_PHY_BMCR,
			       CTRL_PLAT_PHY_ESTAT, CTRL_PLAT_PHY_GCTRL, CTRL_PLAT_PHY_GSTAT, CTRL_PLAT_PHY_ANAR,
			       CTRL_PLAT_PHY_ANLPAR, CTRL_PLAT_PHY_ESTAT, CTRL_PLAT_PHY_ANAR, CTRL_PLAT_PHY_GCTRL,
			       CTRL_PLAT_PHY_BMCR, CTRL_PLAT_PHY_GCTRL, CTRL_PLAT_PHY_ANAR, CTRL_PLAT_PHY_BMCR,
			       CTRL_PLAT_PHY_ANAR, CTRL_PLAT_PHY_GCTRL, CTRL_PLAT_PHY_GSTAT};
_Static_assert(sizeof regs == CTRL_PLAT_PHY_FAULT + 1u, "a register for every stage");

// Register 4's modes below 1000 Mb/s THE ADVERTISEMENT holds: 100BASE-TX full duplex where the MAC runs at 100 Mb/s
// (THE SPEEDS) or the PHY is a 10/100 PHY (THE RATE FLOOR), else none. Inlined, so advertised() calls nothing and
// saves no registers (#1135: the 8x8 image's ROM within its ledgered tiles).
static CTRL_CC_INLINE uint32_t below(const struct ctrl_plat_phy *phy)
{
	return phy->bus.mac_100 != 0u || !phy->gigabit ? CTRL_PLAT_PHY_ANAR_100_FULL : 0u;
}

// THE FULL DUPLEX RULE: the modes THE ADVERTISEMENT names, the only ones the MAC runs at: 1000BASE-T full duplex,
// and 100BASE-TX full duplex where the MAC runs at 100 Mb/s too (THE SPEEDS) or the PHY is a 10/100 PHY (THE RATE
// FLOOR). No 10 Mb/s mode is one.
static bool named(const struct ctrl_plat_phy *phy, uint32_t status)
{
	return status == up(CTRL_PLAT_PHY_SPEED_1000, 1u) ||
	       (below(phy) != 0u && status == up(CTRL_PLAT_PHY_SPEED_100, 1u));
}

// Register 9.10 THE PREFERENCE writes: the port type it holds, the PHY's own until 9 is first read.
static uint32_t port_type(const struct ctrl_plat_phy *phy, uint32_t gctrl)
{
	return phy->multiport == CTRL_PLAT_PHY_PORT_UNREAD ? gctrl & CTRL_PLAT_PHY_GCTRL_PORT_TYPE :
	       phy->multiport != 0u ? CTRL_PLAT_PHY_GCTRL_PORT_TYPE : 0u;
}

// THE ADVERTISEMENT held by registers 4 and 9 as read: register 4's modes below 1000 Mb/s those below() names, and on
// a gigabit PHY 1000BASE-T full duplex and not half and THE PREFERENCE's port type; a 10/100 PHY's is register 4 alone.
static bool advertised(const struct ctrl_plat_phy *phy, uint32_t anar, uint32_t gctrl)
{
	return (anar & CTRL_PLAT_PHY_ANAR_BELOW_GIGABIT) == below(phy) &&
	       (!phy->gigabit ||
		((gctrl & (CTRL_PLAT_PHY_GCTRL_1000_FULL | CTRL_PLAT_PHY_GCTRL_1000_HALF)) == CTRL_PLAT_PHY_GCTRL_1000_FULL &&
		 (gctrl & CTRL_PLAT_PHY_GCTRL_PORT_TYPE) == port_type(phy, gctrl)));
}

// BMCR (22.2.4.1) as THE ADVERTISEMENT's restart leaves it: autonegotiation enabled (0.12), not in reset (0.15), not
// isolated (0.10). Else the PHY is forced to a mode (22.2.4.1.4), cut off the MII (22.2.4.1.6) or resetting, and no
// advertisement is in force (#840).
static bool negotiating(uint32_t bmcr)
{
	return (bmcr & (CTRL_PLAT_PHY_BMCR_AN_ENABLE | CTRL_PLAT_PHY_BMCR_RESET | CTRL_PLAT_PHY_BMCR_ISOLATE)) ==
	       CTRL_PLAT_PHY_BMCR_AN_ENABLE;
}

// The negotiation in force is not THE ADVERTISEMENT's: counted (saturating), and owed with its restart (publish).
static void renegotiate(struct ctrl_plat_phy *phy)
{
	phy->adv = CTRL_PLAT_PHY_ADV_OWED | CTRL_PLAT_PHY_ADV_RENEGOTIATE;
	if (phy->renegotiations != 0xffffu) {
		++phy->renegotiations;
	}
}

// A word published to the link status, kept as the word the next poll's latched loss is judged against. A link
// published up and not now is a loss: THE ADVERTISEMENT is owed again (#840, #919), a restart owed dropped.
static void publish(struct ctrl_plat_phy *phy, uint32_t word)
{
	ctrl_plat_io_write32(phy->bus.link_status, word);
	if ((phy->published & ~word & CTRL_PLAT_PHY_LINK_UP) != 0u) {
		phy->adv = CTRL_PLAT_PHY_ADV_OWED;
	}
	phy->published = word;
}

// The frame `stage` names, and what it decides: the next stage, by default the one after it, or the poll's end,
// its word published (link down unless resolved). A probe that missed ends so, with link down. THE ADVERTISEMENT's
// three writes carry the registers as read, changed as the release's init changes them.
static void take(struct ctrl_plat_phy *phy)
{
	const uint32_t stage = phy->stage;
	const uint32_t reg = regs[stage];
	// PHYAD and REGAD where the frame's command puts them (22.2.4.5), shared by a read and a write
	const uint32_t at = ((uint32_t)phy->address << 5 | reg) << (32u - CTRL_PLAT_PHY_COMMAND_BITS);
	uint32_t lo = CTRL_PLAT_PHY_READ_OP << 28 | at;
	uint32_t driven = CTRL_PLAT_PHY_PREAMBLE_BITS + CTRL_PLAT_PHY_COMMAND_BITS;
	if (stage - CTRL_PLAT_PHY_ADV_SET_GIG <= CTRL_PLAT_PHY_ADV_RESTART - CTRL_PLAT_PHY_ADV_SET_GIG) {
		const uint32_t data =
			stage == CTRL_PLAT_PHY_ADV_SET_GIG ?
				((uint32_t)phy->gig & CTRL_PLAT_PHY_GCTRL_MANUAL) | port_type(phy, (uint32_t)phy->gig) |
					CTRL_PLAT_PHY_GCTRL_1000_FULL :
			stage == CTRL_PLAT_PHY_ADV_SET_LOCAL ?
				((uint32_t)phy->local & ~(CTRL_PLAT_PHY_ANAR_BELOW_GIGABIT | CTRL_PLAT_PHY_ANAR_RESERVED)) | below(phy) :
				((uint32_t)phy->control | CTRL_PLAT_PHY_BMCR_AN_ENABLE | CTRL_PLAT_PHY_BMCR_AN_RESTART) &
					~(CTRL_PLAT_PHY_BMCR_RESET | CTRL_PLAT_PHY_BMCR_ISOLATE);
		lo = CTRL_PLAT_PHY_WRITE_OP << 28 | at | CTRL_PLAT_PHY_WRITE_TA << 16 | data;
		driven = CTRL_PLAT_PHY_FRAME_BITS;
	}
	const int32_t v = frame(phy, lo, driven);
	const uint32_t u = (uint32_t)v;
	// On the switchable board these capabilities are part of the wiring contract.
	// Retry the complete poll after a contradictory read, including at cold start.
	if (phy->bus.mac_100 != 0u &&
	    (((stage == CTRL_PLAT_PHY_STATUS || stage == CTRL_PLAT_PHY_CURRENT) &&
	      (u & CTRL_PLAT_PHY_BMSR_EXTENDED) == 0u) ||
	     ((stage == CTRL_PLAT_PHY_ADV_ABILITY || stage == CTRL_PLAT_PHY_EXTENDED) &&
	      (u & CTRL_PLAT_PHY_ESTAT_1000T_FULL) == 0u))) {
		phy->adv = CTRL_PLAT_PHY_ADV_OWED;
		phy->candidate = 0u;
		publish(phy, 0u);
		phy->stage = CTRL_PLAT_PHY_IDLE;
		return;
	}
	uint32_t next = stage + 1u;
	uint32_t status = 0u;
	bool owed = false;   // the negotiation in force is not THE ADVERTISEMENT's (renegotiate)
	switch (stage) {
	case CTRL_PLAT_PHY_PROBE:
		if ((uint32_t)v - 1u < 0xfffeu) {   // 1 to 0xfffe: not 0, all ones, or unacknowledged (-1)
			phy->found = true;
			break;
		}
		// no PHY here: the next address, at once, and link down meanwhile (nothing is published up before a PHY is
		// found, so the word kept stays the release's, 0)
		phy->address = (uint8_t)((phy->address + 1u) % CTRL_PLAT_PHY_ADDRESSES);
		phy->polled = false;
		next = CTRL_PLAT_PHY_IDLE;
		break;
	case CTRL_PLAT_PHY_STATUS:
	case CTRL_PLAT_PHY_CURRENT:
		// a loss latched while the link was published up is published first; a second read then gives the
		// current state, unless the link stood up through the latch or the read failed
		if (stage == CTRL_PLAT_PHY_STATUS && v >= 0) {
			if ((u & CTRL_PLAT_PHY_BMSR_LINK) == 0u && (phy->published & CTRL_PLAT_PHY_LINK_UP) != 0u) {
				publish(phy, 0u);
			}
			if ((phy->published & CTRL_PLAT_PHY_LINK_UP) == 0u) {
				break;
			}
		}
		phy->bmsr = v;
		// link down, all ones or unacknowledged (u at least 0xffff) is the poll's end, link down; a link down on a
		// gigabit PHY reads the 1000BASE-T status first (THE PREFERENCE)
		next = (u & CTRL_PLAT_PHY_BMSR_LINK) == 0u || u >= 0xffffu ? CTRL_PLAT_PHY_IDLE : CTRL_PLAT_PHY_CONTROL;
		if (next == CTRL_PLAT_PHY_IDLE && u < 0xffffu && phy->gigabit) {
			next = CTRL_PLAT_PHY_FAULT;
		}
		break;
	case CTRL_PLAT_PHY_FAULT:
		// THE PREFERENCE: a MASTER-SLAVE configuration fault (10.15, 40.5.1.2), read here or taken by a dump's read
		// since the last one, flips the port type and owes the advertisement with its restart, counted, once
		next = CTRL_PLAT_PHY_IDLE;
		if (v >= 0) {
			phy->fault_last = ((u & CTRL_PLAT_PHY_GSTAT_FAULT) != 0u || phy->fault_taken) &&
					  phy->multiport != CTRL_PLAT_PHY_PORT_UNREAD;
			phy->fault_taken = false;
		}
		if (v >= 0 && phy->fault_last) {
			phy->multiport ^= 1u;
			if (phy->ms_faults != 0xffu) {
				++phy->ms_faults;
			}
			owed = true;
		}
		break;
	case CTRL_PLAT_PHY_CONTROL: {
		// BMCR (22.2.4.1): a forced mode, an isolated or a resetting PHY is link down and renegotiated, never
		// published up (#840), a 10/100 PHY's as well (THE RATE FLOOR); else the extended status once it is complete
		const uint32_t bmsr = (uint32_t)phy->bmsr;
		next = CTRL_PLAT_PHY_IDLE;
		if (v >= 0 && !negotiating(u)) {
			owed = true;
		} else if (v >= 0 && (bmsr & CTRL_PLAT_PHY_BMSR_AN_DONE) != 0u) {
			next = (bmsr & CTRL_PLAT_PHY_BMSR_EXTENDED) != 0u ? CTRL_PLAT_PHY_EXTENDED : CTRL_PLAT_PHY_LOCAL;
		}
		break;
	}
	case CTRL_PLAT_PHY_EXTENDED:
		next = v < 0 ? CTRL_PLAT_PHY_IDLE :
		       (u & CTRL_PLAT_PHY_ESTAT_1000T) != 0u ? CTRL_PLAT_PHY_GIG_LOCAL : CTRL_PLAT_PHY_LOCAL;
		break;
	case CTRL_PLAT_PHY_GIG_LOCAL:
	case CTRL_PLAT_PHY_LOCAL:
	case CTRL_PLAT_PHY_ADV_LOCAL:
	case CTRL_PLAT_PHY_ADV_CHECK_LOCAL:
		phy->local = v;
		// a 10/100 PHY's advertisement is register 4 alone (THE RATE FLOOR): register 0 after it, and verified, or
		// owed again, by its read-back
		if (!phy->gigabit && stage == CTRL_PLAT_PHY_ADV_LOCAL) {
			next = CTRL_PLAT_PHY_ADV_CONTROL;
		} else if (!phy->gigabit && stage == CTRL_PLAT_PHY_ADV_CHECK_LOCAL) {
			if (v >= 0 && advertised(phy, u, 0u)) {
				phy->adv = 0u;
			}
			next = phy->resume;
		}
		break;
	case CTRL_PLAT_PHY_ADV_ABILITY:
		// no 1000BASE-T full duplex ability: a 10/100 PHY, register 4 alone (THE RATE FLOOR); unacknowledged: the
		// next poll retries
		if (v < 0) {
			next = phy->resume;
		} else {
			phy->gigabit = (u & CTRL_PLAT_PHY_ESTAT_1000T_FULL) != 0u;
		}
		break;
	case CTRL_PLAT_PHY_ADV_GIG:
		phy->gig = v;
		// THE PREFERENCE starts at the PHY's own port type
		if (v >= 0 && phy->multiport == CTRL_PLAT_PHY_PORT_UNREAD) {
			phy->multiport = (u & CTRL_PLAT_PHY_GCTRL_PORT_TYPE) != 0u ? 1u : 0u;
		}
		break;
	case CTRL_PLAT_PHY_ADV_CONTROL:
		// a register unacknowledged writes nothing: the next poll retries; a 10/100 PHY writes register 4 alone
		phy->control = v;
		if (phy->local < 0 || (phy->gigabit && phy->gig < 0) || v < 0) {
			next = phy->resume;
		} else if (!phy->gigabit) {
			next = CTRL_PLAT_PHY_ADV_SET_LOCAL;
		}
		break;
	case CTRL_PLAT_PHY_ADV_SET_GIG:
		break;
	case CTRL_PLAT_PHY_ADV_SET_LOCAL:
		// negotiation restarts after every write that repaired the advertisement, so the abilities in force are the
		// ones written (28.2.4.1.3), and whatever the PHY held where a check owed the restart and no published loss
		// dropped it (publish); a PHY that still held it, BMCR negotiating and 4 and 9 the advertisement, at boot
		// as after a loss, is written and not restarted, so the boot forms the link once (#972) and a restart's own
		// latched loss never restarts again; a forced, isolated or resetting PHY is restarted (#840)
		if ((phy->adv & CTRL_PLAT_PHY_ADV_RENEGOTIATE) == 0u && negotiating((uint32_t)phy->control) &&
		    advertised(phy, (uint32_t)phy->local, (uint32_t)phy->gig)) {
			next = CTRL_PLAT_PHY_ADV_CHECK_LOCAL;
		}
		break;
	case CTRL_PLAT_PHY_ADV_RESTART:
		phy->adv &= (uint8_t)~CTRL_PLAT_PHY_ADV_RENEGOTIATE;
		// the poll resolves from a BMSR read after the restart, which drops the link it renegotiates, never from the
		// one before it (THE OUTCOME judges what the restart negotiated)
		phy->resume = CTRL_PLAT_PHY_CURRENT;
		break;
	case CTRL_PLAT_PHY_ADV_CHECK_GIG:
		// verified: the read-back holds the advertisement; else it stays owed
		if (phy->local >= 0 && v >= 0 && advertised(phy, (uint32_t)phy->local, u)) {
			phy->adv = 0u;
		}
		next = phy->resume;
		break;
	case CTRL_PLAT_PHY_GIG_PEER: {
		// 1000BASE-T (40.5.1.1): GCTRL's advertisement two bits below GSTAT's partner ability; a fault is no link
		const uint32_t common = (uint32_t)phy->local << 2 & u;
		next = CTRL_PLAT_PHY_IDLE;
		if (phy->local >= 0 && v >= 0 && (u & CTRL_PLAT_PHY_GSTAT_FAULT) == 0u) {
			next = (common & (CTRL_PLAT_PHY_G_1000_FULL | CTRL_PLAT_PHY_G_1000_HALF)) != 0u ? CTRL_PLAT_PHY_IDLE :
			       CTRL_PLAT_PHY_LOCAL;
			status = next != CTRL_PLAT_PHY_IDLE ? 0u :
				 up(CTRL_PLAT_PHY_SPEED_1000, common & CTRL_PLAT_PHY_G_1000_FULL);
			// THE OUTCOME: no 1000BASE-T mode negotiated, the advertisement verified and none below 1000 Mb/s in
			// it, is the negotiation before a restart the PHY dropped: owed again with its restart, counted
			// (renegotiate, publish); with 100BASE-TX full duplex in it, the partner's base page decides (PEER)
			if (next != CTRL_PLAT_PHY_IDLE && phy->adv == 0u && below(phy) == 0u) {
				owed = true;
			}
		}
		break;
	}
	default:   // CTRL_PLAT_PHY_PEER
		next = CTRL_PLAT_PHY_IDLE;
		status = phy->local < 0 || v < 0 ? 0u : common_mode((uint32_t)phy->local & u);
		// THE OUTCOME where the advertisement holds a mode below 1000 Mb/s: a link that is not the one mode it names,
		// 100BASE-TX full duplex, the advertisement verified, is a negotiation before it: published down, owed
		// again with its restart, counted (renegotiate, publish)
		if (below(phy) != 0u && phy->adv == 0u && v >= 0 && status != up(CTRL_PLAT_PHY_SPEED_100, 1u)) {
			status = 0u;
			owed = true;
		}
		break;
	}
	// THE ADVERTISEMENT where it is owed, after the poll's first BMSR read, then the stage that read chose; a PHY
	// without BMSR's extended capability is a 10/100 PHY, register 4 alone (THE RATE FLOOR)
	if (stage == CTRL_PLAT_PHY_STATUS && v >= 0 && (phy->adv & CTRL_PLAT_PHY_ADV_OWED) != 0u) {
		phy->gigabit = (u & CTRL_PLAT_PHY_BMSR_EXTENDED) != 0u;
		phy->resume = (uint8_t)next;
		next = phy->gigabit ? CTRL_PLAT_PHY_ADV_ABILITY : CTRL_PLAT_PHY_ADV_LOCAL;
	}
	// THE FULL DUPLEX RULE (#1032): AVB runs on full duplex alone (IEEE 802.1BA; IEEE 802.1AS-2020 clause 11's
	// full-duplex point-to-point link), and at 100 Mb/s or more (THE RATE FLOOR, #1135), so the advertisement names no
	// other mode. A link up in a mode it does not name, half duplex or 10 Mb/s, follows a write the PHY dropped or a
	// misread: published down, the advertisement owed again with its restart (publish). Not counted:
	// `renegotiations` counts THE OUTCOME's and THE PREFERENCE's judgements, and THE REASON names this one
	// (HALFDUPLEX; NOCOMMON for 10 Mb/s)
	if ((status & CTRL_PLAT_PHY_LINK_UP) != 0u && !named(phy, status)) {
		status = 0u;
		phy->adv = CTRL_PLAT_PHY_ADV_OWED | CTRL_PLAT_PHY_ADV_RENEGOTIATE;
	}
	if (owed) {
		renegotiate(phy);
	}
	if (next == CTRL_PLAT_PHY_IDLE) {
		// Re-read the negotiated pages before changing the MAC clock. Each
		// step still issues one MDIO transaction; confirmation of the current rate preserves the link.
		if (phy->candidate != 0u) {
			if (status != phy->candidate && status != phy->published) {
				status = 0u;
			}
			phy->candidate = 0u;
		} else if (phy->bus.mac_100 != 0u && status != 0u && status != phy->published) {
			phy->candidate = status;
			phy->stage = CTRL_PLAT_PHY_CURRENT;
			return;
		}
		publish(phy, status);
	}
	phy->stage = (uint8_t)next;
}

// A poll is due once the last one started CTRL_PLAT_PHY_POLL_US ago (wrap-safe: a clock that went back is a
// long time ago), at once before the first and after a probe that missed
static bool due(const struct ctrl_plat_phy *phy, uint32_t now)
{
	return !phy->polled || now - phy->started >= CTRL_PLAT_PHY_POLL_US;
}

// A frame is owed: a poll in progress, a poll due, a probe that missed, or a dump (an unarmed poll owes none)
static bool owes(const struct ctrl_plat_phy *phy)
{
	return phy->clock != NULL && (phy->stage != CTRL_PLAT_PHY_IDLE || phy->dump != 0u ||
				      due(phy, (uint32_t)phy->clock(phy->ctx)));
}

const uint8_t ctrl_plat_phy_dump_regs[CTRL_PLAT_PHY_DUMP_REGS] = {
	CTRL_PLAT_PHY_BMCR,     CTRL_PLAT_PHY_PHYID1,    CTRL_PLAT_PHY_PHYID2,    CTRL_PLAT_PHY_ANAR,
	CTRL_PLAT_PHY_ANLPAR,   CTRL_PLAT_PHY_ANER,      CTRL_PLAT_PHY_GCTRL,     CTRL_PLAT_PHY_GSTAT,
	CTRL_PLAT_PHY_ESTAT,    CTRL_PLAT_PHY_RTL_PHYCR, CTRL_PLAT_PHY_RTL_PHYSR, CTRL_PLAT_PHY_RTL_INSR,
	CTRL_PLAT_PHY_RTL_RXERC, CTRL_PLAT_PHY_RTL_LDPSR, CTRL_PLAT_PHY_RTL_PAGSEL};

void ctrl_plat_phy_dump(struct ctrl_plat_phy *phy)
{
	if (phy->clock != NULL && phy->dump == 0u) {
		phy->dump = 1u;
	}
}

// THE READOUT's next frame, a read at the poll's address; the last one completes the dump
static void dump_frame(struct ctrl_plat_phy *phy, uint32_t now)
{
	const uint32_t k = phy->dump - 1u;
	const uint32_t at = ((uint32_t)phy->address << 5 | ctrl_plat_phy_dump_regs[k]) << (32u - CTRL_PLAT_PHY_COMMAND_BITS);
	phy->dumped[k] = frame(phy, CTRL_PLAT_PHY_READ_OP << 28 | at,
			       CTRL_PLAT_PHY_PREAMBLE_BITS + CTRL_PLAT_PHY_COMMAND_BITS);
	// the read cleared a latched fault in the PHY: it is the poll's to act on (THE READOUT)
	if (k == CTRL_PLAT_PHY_DUMP_GSTAT && phy->dumped[k] >= 0 &&
	    ((uint32_t)phy->dumped[k] & CTRL_PLAT_PHY_GSTAT_FAULT) != 0u) {
		phy->fault_taken = true;
	}
	phy->dump = k + 1u < CTRL_PLAT_PHY_DUMP_REGS ? (uint8_t)(k + 2u) : 0u;
	if (phy->dump == 0u) {
		phy->dumped_at = now;
		++phy->dumps;
	}
}

// THE REASON's registers, by their index in the dump
enum {
	DUMP_BMCR = 0, DUMP_ANAR = 3, DUMP_ANLPAR = 4, DUMP_ANER = 5, DUMP_GCTRL = 6, DUMP_GSTAT = CTRL_PLAT_PHY_DUMP_GSTAT
};
_Static_assert(DUMP_GSTAT < CTRL_PLAT_PHY_DUMP_REGS, "THE REASON reads the dump's first eight registers");

const char *ctrl_plat_phy_reason(const struct ctrl_plat_phy *phy)
{
	const int32_t *d = phy->dumped;
	const uint32_t bmsr = (uint32_t)phy->bmsr;
	if ((phy->published & CTRL_PLAT_PHY_LINK_UP) != 0u) {
		return "UP";
	}
	if (!phy->found) {
		return "NOPHY";
	}
	for (unsigned k = 0; k <= DUMP_GSTAT; ++k) {
		if (d[k] < 0) {
			return "DOWN";
		}
	}
	if (phy->bmsr < 0) {
		return "DOWN";
	}
	if (!negotiating((uint32_t)d[DUMP_BMCR])) {
		return "FORCED";
	}
	if ((bmsr & CTRL_PLAT_PHY_BMSR_AN_DONE) == 0u) {
		return ((uint32_t)d[DUMP_ANER] & CTRL_PLAT_PHY_ANER_PARTNER_ABLE) == 0u ? "SILENT" : "PAGES";
	}
	if (((uint32_t)d[DUMP_GSTAT] & CTRL_PLAT_PHY_GSTAT_FAULT) != 0u || phy->fault_last) {
		return "MSFAULT";
	}
	const bool gig = ((uint32_t)d[DUMP_GCTRL] << 2 & (uint32_t)d[DUMP_GSTAT] & CTRL_PLAT_PHY_G_1000_FULL) != 0u;
	const uint32_t pages = (uint32_t)d[DUMP_ANAR] & (uint32_t)d[DUMP_ANLPAR];
	if (!gig && (pages & below(phy)) == 0u) {
		// no mode the advertisement names in common; a half-duplex one there is THE FULL DUPLEX RULE's fault
		const bool half = (pages & (CTRL_PLAT_PHY_AN_100_HALF | CTRL_PLAT_PHY_AN_10_HALF)) != 0u ||
				  ((uint32_t)d[DUMP_GCTRL] << 2 & (uint32_t)d[DUMP_GSTAT] & CTRL_PLAT_PHY_G_1000_HALF) != 0u;
		return half ? "HALFDUPLEX" : "NOCOMMON";
	}
	return gig && ((uint32_t)d[DUMP_GSTAT] & CTRL_PLAT_PHY_GSTAT_RECEIVERS_OK) != CTRL_PLAT_PHY_GSTAT_RECEIVERS_OK ?
		       "TRAINING" :
		       "DOWN";
}

bool ctrl_plat_phy_step(struct ctrl_plat_phy *phy, int32_t room)
{
	if (phy->clock == NULL) {
		return false;
	}
	const uint32_t now = (uint32_t)phy->clock(phy->ctx);
	if (phy->stage == CTRL_PLAT_PHY_IDLE && !due(phy, now) && phy->dump == 0u) {
		return false;
	}
	// a frame only with its stated cost left (THE STEP); else it stays owed. A dump's frames are taken between
	// polls, a poll due first
	if (room >= (int32_t)CTRL_PLAT_PHY_STEP_US) {
		if (phy->stage == CTRL_PLAT_PHY_IDLE && !due(phy, now)) {
			dump_frame(phy, now);
		} else {
			if (phy->stage == CTRL_PLAT_PHY_IDLE) {
				phy->polled = true;
				phy->started = now;
				phy->stage = phy->found ? CTRL_PLAT_PHY_STATUS : CTRL_PLAT_PHY_PROBE;
			}
			take(phy);
		}
	}
	return phy->stage != CTRL_PLAT_PHY_IDLE || phy->dump != 0u || due(phy, now);
}

// A store step from a save's phases, CAPTURE to VERIFY, touches the flash or a record; one from OFF, IDLE or HELD
// only judges whether a save is due (nvm_store.c, nvm_step)
_Static_assert(NVM_P_OFF < NVM_P_CAPTURE && NVM_P_IDLE < NVM_P_CAPTURE && NVM_P_HELD > NVM_P_VERIFY &&
	       NVM_P_VERIFY - NVM_P_CAPTURE == 7, "a save's phases are CAPTURE to VERIFY, and only they");

bool ctrl_plat_phy_store_step(void *ctx, uint32_t deadline)
{
	// a call that owes no centisecond's step and a frame owed: the frame, and the store's extra step (#920) waits
	// for a call that owes none, so the 125 ms poll keeps its period through a save (#919)
	if (!nvm_store_owed() && owes(ctx)) {
		return ctrl_plat_phy_step(ctx, (int32_t)(deadline - nvm_store_clock(NULL)));
	}
	const struct nvm_status *s = nvm_store_status();
	const uint32_t steps = s->steps;
	const bool saving = (uint32_t)s->phase - NVM_P_CAPTURE <= (uint32_t)(NVM_P_VERIFY - NVM_P_CAPTURE);
	const bool store = nvm_store_step(NULL, deadline);
	// a call whose store took a step of its save leaves the PHY no room: its frame waits for the next call
	return ctrl_plat_phy_step(ctx, saving && s->steps != steps ? 0 : (int32_t)(deadline - nvm_store_clock(NULL))) ||
	       store;
}
