// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// ctrl_plat_phy.h - the split placement's PHY poll (#919, part of #665): the
// release's phy_link_tick (sw/firmware/milan_baremetal/milan_baremetal.c) on
// the split's control loop. It reads the PHY's Clause-22 registers through
// the SoC's MDIO bit-bang pair and publishes the resolved link, speed and
// duplex to milan_mac_link_status, the datapath's link input (REQ-MAC-03).
// Without it that word keeps its reset value, link down where the poll owns it
// (#972), and no consumer of the datapath's effective link (the AVB_INTERFACE
// LINK_UP and LINK_DOWN counters and their GET_COUNTERS notification, the gPTP
// plane's port enable, the mailbox's LINK level and event, which the split's
// MAAP, ADP and SRP follow) sees a link.
//
// THE POLL, as the release's: no PHY found, one address probed per
// opportunity (PHYID1, register 2), a miss publishing link down and moving to
// the next address at once, with no blocking scan; found, BMSR (register 1),
// whose link status latches low (IEEE 802.3 22.2.4.2.13): a loss latched while
// the link was published up is published first, link down, and a second BMSR
// read then gives the current state, so a loss that recovered between two
// polls publishes both edges; a link up is the one the PHY resolved (THE
// RESOLUTION): PHYSR (register 17), then BMCR (register 0), whose forced mode,
// isolate or reset is link down, and once negotiation is complete the extended
// status (15) where BMSR offers it; incomplete negotiation, an unacknowledged
// read and a link PHYSR has not resolved stay link down.
//
// THE RESOLUTION (#1135). The word published is the link PHYSR, the RTL8211E's
// PHY-specific status (register 17), resolved as this poll read it, its speed
// (17.15:14) and duplex (17.13) where it resolved both (17.11) on a link up
// (17.10), and THE FULL DUPLEX RULE names it; never a mode the pages share.
// THE CAPABILITY: 1000BASE-T full duplex only where the extended status
// (15.13, behind BMSR's extended capability, 1.8) as this poll read it offers
// it, so a 10/100 PHY never publishes it. The poll reads registers 4 and 9 for
// THE ADVERTISEMENT alone, and the partner's 5 and 10 only in THE READOUT:
// where the PHY lost a restart, the new advertisement and the partner's page
// share a mode while the wire runs the old negotiation's, and a link at 10
// Mb/s read as one at 100. A link PHYSR does not resolve in a mode the
// advertisement names, half duplex, 10 Mb/s or none, is published down and the
// advertisement owed again with its restart; on a MAC that runs at 100 Mb/s
// too a changed resolution is read again before it is published (THE SPEEDS).
//
// THE ADVERTISEMENT (#840, #1032), the release's PHY init: a PHY with
// 1000BASE-T full duplex ability (the extended status, 22.2.4.4.3, behind
// BMSR's extended capability) advertises 1000BASE-T full duplex, and
// 100BASE-TX full duplex beside it where the MAC runs at 100 Mb/s too (THE
// SPEEDS, the bus's mac_100): register 9 keeps its manual MASTER-SLAVE bits,
// writes THE PREFERENCE's port type and advertises full duplex (Table 40-3),
// register 4 drops 10BASE-T, 100BASE-TX half duplex, 100BASE-T4 and the
// reserved bit 14 and keeps 100BASE-TX full duplex only under THE SPEEDS
// (Table 28B-1, Table 28-2), then register 0 enables and restarts
// autonegotiation with reset and isolate clear (22.2.4.1), as 28.2.4.1.3 asks
// after a change. A partner with neither mode then gets no link, published
// down, and a 1000 Mb/s-only MAC is never given a 100 Mb/s link it is silent
// on. The switchable AX7101 requires gigabit ability on every resolution (#1054).
// THE RATE FLOOR (#1135): no AVB below 100 Mb/s
// (docs/limitations/LINK_RATE_FLOOR.md), so a 10/100 PHY (no extended
// capability, or no 1000BASE-T full duplex ability), as the Arty's MII PHY,
// advertises 100BASE-TX full duplex alone: register 4 written as above with
// 100BASE-TX full duplex kept, register 9 never read or written, then
// register 0, and register 4 read back. Its 10 Mb/s and half-duplex links,
// negotiated or forced, are never published up (THE FULL DUPLEX RULE, THE
// OUTCOME, and BMCR's rule below). Setup runs
// in the poll's first frames after its first BMSR read, before the current
// state is resolved, as the release's (so a link the PHY formed before the
// restart is never published), at boot, after every loss of a published link
// (#919) and where a check below owes it: registers 4 and 9 are read, written
// and read back, and the poll owes it again until the read-back holds the
// advertisement (verified). Negotiation restarts after every write that
// repaired the advertisement, the registers as read not holding it (a PHY
// reset to its defaults, a write the PHY dropped), so the abilities in force
// are always the ones written and verified (28.2.4.1.3: a changed
// advertisement is negotiated again). A PHY that still held the advertisement,
// at boot as after a loss, is written and not restarted (#972): the boot forms
// the link once, where the release's init restarts negotiation at every boot
// whatever the PHY held, and a restart, which latches a loss of its own, never
// restarts again. Holding it is BMCR as read negotiating, autonegotiation
// enabled (0.12) with reset (0.15) and isolate (0.10) clear, and registers 4
// and 9 as read the advertisement (#840): a PHY forced to a mode with
// autonegotiation off (22.2.4.1.4), isolated (22.2.4.1.6) or resetting is
// restarted, whatever 4 and 9 hold. A negotiation in force that predates the
// advertisement is THE OUTCOME's, below; a PHY that never takes a write is
// restarted at each try.
//
// THE PREFERENCE (#1032). MASTER-SLAVE resolution (IEEE 802.3 40.5.1.2)
// decides by manual configuration first, then by port type, a multiport
// device (9.10 set) MASTER against a single-port one, and only between two of
// one type by their random seeds; a configuration fault (10.15) restarts the
// negotiation. On the bench the board's RTL8211E, single-port by default,
// faulted against an inline tap's port, then dropped its own 1000BASE-T
// advertisement for seconds at a time, and resolved 1000BASE-T at every try
// once multiport. So the advertisement writes 9.10 as THE PREFERENCE: the
// PHY's own port type, as register 9 first reads, until a poll reads a
// configuration fault on a link down (register 10 after the current BMSR,
// one frame, on a PHY the advertisement is for); each such fault flips it and
// owes the advertisement with its restart, counted (ms_faults, saturating), so
// a partner of either port type resolves within one more negotiation. Manual
// configuration (9.12, 9.11) is kept as read.
//
// THE LINK BEFORE THE FIRST POLL (#972). Where this poll owns the word, the
// split placement with an MDIO pair, milan_mac_link_status resets to link
// down (milan_soc.py's MilanMAC, sw/litex/mac_link_status.py), and arming
// publishes link down again before the poll's first frame, for a CPU reset
// alone (LiteX's cpu_rst), which keeps the word. So the datapath's effective
// link, which the gPTP plane's port and the mailbox's LINK level follow (the
// split builds no fabric MAAP engine), is down from reset until a poll publishes
// the PHY's verified link: nothing is sent on a link the advertisement then
// renegotiates, on a reload that kept the PHY's link, or by a boot refused
// before the arm (the CSR identity check), and ADP starts DOWN and draws its
// LINK_UP delay on the published link (Milan v1.2 5.6.3.5.3). A bus with no
// MDIO pair has no owner here and publishes nothing: its word resets to link
// up, the only link such a board has, as the all-fabric placement's does.
// An unacknowledged read writes nothing; the next poll retries.
//
// THE SPEEDS (#1032). The link PHYSR resolves is the highest mode the pages in
// force share (Annex 28B.3); it is published where it is 1000BASE-T full
// duplex, or 100BASE-TX full duplex under THE SPEEDS or on a 10/100 PHY. THE
// OUTCOME below judges every other: a link up in another mode is an earlier
// negotiation.
//
// THE OUTCOME. The restart's own write is never read back: its bit clears
// itself (22.2.4.1.7), so a restart the PHY dropped leaves the negotiation
// before it in force while 4 and 9 read back. So the restart is verified by
// what it negotiates: a negotiation complete (BMSR's autonegotiation complete)
// on a link up that PHYSR resolves in no mode the advertisement names, or in
// none, while the advertisement is verified, is that earlier negotiation:
// published down, counted (renegotiations), and owed again with its restart
// taken whatever the PHY holds. A 1000BASE-T half-duplex link is THE FULL
// DUPLEX RULE's alone, not counted. On a link published up, the loss it publishes replaces that restart:
// as after any loss, negotiation restarts only where the PHY does not hold the
// advertisement. A restart that took drops the link until the negotiation
// completes, and the check waits for both: a poll that restarted negotiation
// reads BMSR again after the restart and resolves from that, never from the
// read before it. So it restarts at most once a poll and never during a
// negotiation. BMCR not negotiating on a PHY the advertisement is for, a
// forced mode, isolate or a reset, is no negotiation in force either: link
// down, counted and owed as THE OUTCOME's, so a forced mode is never published
// up (#840), a restart the PHY lost included, on a 10/100 PHY as well (THE RATE
// FLOOR).
//
// THE PACE. A poll starts CTRL_PLAT_PHY_POLL_US after the last one started,
// the release's PHY_POLL_NS by its own derivation: half the writer's 250 ms
// heartbeat (MILAN_NVM_HEARTBEAT_MS, scripts/nvm_shape.py), the service
// allowance the release's poll rides on and the period its link publication
// is graded to (docs/findings/397_SERVICE_BUDGET.md, "PHY poll derivation and
// simulation"); the other half is the poll's own transactions. A probe that
// misses is due again at once, as the release's.
//
// THE STEP (ctrl_loop.h). Resolution takes up to five reads (BMSR twice, PHYSR,
// BMCR, the extended status). Confirming a changed AX7101 result adds up to
// four (1, 17, 0, 15). There are nine more
// frames where the advertisement is owed, six reads (15, 4, 9, 0, then 4 and 9
// back) and three writes (9, 4, 0; the restart's write omitted where the PHY
// still held the advertisement), each a whole Clause-22 frame of 64 bit periods
// (CTRL_PLAT_PHY_FRAME_BITS), too long to stand beside the records of
// a pass (it would lengthen every one still waiting, as a flash step would),
// and IEEE 802.3 22.2.2.13 gives MDC no maximum high or low time, so a poll
// may stop between two frames. So a poll is resumable, one frame at a time,
// and each frame is THE STEP's work: the platform binds ctrl_plat_phy_store_step
// as THE STEP's client. A call that owes the store a centisecond's step takes it
// first, as nvm_store_step alone would, and the PHY's next frame only where that
// step was none of a save (none, or one from its OFF, IDLE or HELD phase, which
// touches no flash and no record). A call that owes no centisecond's step takes
// an owed frame, and the store takes none of its steps past the centisecond's
// (#920) in that call; a call that owes neither takes the store's. Each frame
// needs CTRL_PLAT_PHY_STEP_US still left before the pass's deadline. No call
// carries a save's step and a frame, no frame stands beside an input, and the
// centisecond's step keeps its first place, so the store's slowest pace and its
// worst cases in nvm_store.h stand, and the heaviest call is still a save's
// step. The poll keeps its period through a save: its 125 ms publishes the loss
// BMSR latched (IEEE 802.3 22.2.4.2.13) and the link's return that re-enables
// the gPTP port (IEEE 802.1AS-2011 10.2.4.11; Milan v1.2 4.2.6.2.5), which may
// not wait a save's 1 to 22 s (#665's ruling of 2026-11-17). While a poll owes a
// frame the client reports a step owed, so under input that never leaves a pass
// empty its frames ride THE STEP's age limit: one in each pass given whole to an
// aged step whose store step is an idle one, every CTRL_LOOP_STEP_AGE + 1
// centiseconds.
//
// THE BIT, the release's phy_mdio_bit with its last write folded into the
// next bit's first: the pins written with MDC low, which lowers the bit
// before's MDC with this bit's value, a half period, the MDIO pin sampled,
// MDC raised, a half period; the frame's release lowers its last. The PHY
// drives each bit after an MDC rising edge, at most 300 ns later (IEEE 802.3
// 22.3.4), and the sample follows that edge by both halves; the STA's own bit
// changes a half period after the edge it was sampled on and a half period
// before the next, past 22.3.4's 10 ns of hold and setup; MDC is high and low
// at least 160 ns each in a period of at least 400 ns (22.2.2.13). So each
// half spins at least 200 ns, counting the bus accesses as none:
// ceil(CONFIG_CLOCK_FREQUENCY / CTRL_PLAT_PHY_HALF_HZ) turns, a turn taking at
// least one cycle of the clock the CPU runs on; or one turn, where arming
// times a run of CTRL_PLAT_PHY_CALIBRATION_TURNS turns on the arming clock and
// finds a turn alone is that long: the run's time, less the clock's one
// microsecond of resolution, over its turns, at least 200 ns. On the split CPU
// a turn, a load and a store of its counter, takes about 27 cycles, so one
// turn a half.

#ifndef CTRL_PLAT_PHY_H
#define CTRL_PLAT_PHY_H

#include <stdbool.h>
#include <stdint.h>

#include "nvm_shape_gen.h"   // MILAN_NVM_HEARTBEAT_MS, the writer's waits (nvm_shape.h)

#ifdef __cplusplus
extern "C" {
#endif

// The SoC's MDIO bit-bang pair (LiteEth's LiteEthPHYMDIO, milan_mac_phy_mdio_w and _r) and the link-status word
// (milan_soc.py MilanMAC link_status, MAC_STATUS 0x110 in docs/reference/REGISTER_MAP.md). Bus addresses; a bus
// whose mdio_w is 0 has no MDIO, and the poll touches nothing (the release's CSR_MILAN_MAC_PHY_MDIO_W_ADDR guard).
struct ctrl_plat_phy_bus {
	uintptr_t mdio_w;       // [0] MDC, [1] the output enable, [2] the driven MDIO bit
	uintptr_t mdio_r;       // [0] the MDIO pin
	uintptr_t link_status;  // [0] link up, [2:1] speed (0 10, 1 100, 2 1000 Mb/s), [3] full duplex
	// THE SPEEDS (#1032): nonzero where the MAC runs at 100 Mb/s as well as 1000 (csr.csv's milan_mac_100m constant,
	// ctrl_plat_gen.py), so 100BASE-TX full duplex is advertised beside 1000BASE-T full duplex; 0, 1000 Mb/s alone
	uint32_t mac_100;
};

// mdio_w's fields.
#define CTRL_PLAT_PHY_MDC 0x1u
#define CTRL_PLAT_PHY_OE 0x2u
#define CTRL_PLAT_PHY_OUT 0x4u
// link_status's fields.
#define CTRL_PLAT_PHY_LINK_UP 0x1u
#define CTRL_PLAT_PHY_SPEED_LSB 1u
#define CTRL_PLAT_PHY_SPEED_MASK 0x3u   // the speed field's two bits, above CTRL_PLAT_PHY_SPEED_LSB
#define CTRL_PLAT_PHY_FULL_DUPLEX 0x8u
#define CTRL_PLAT_PHY_SPEED_10 0u
#define CTRL_PLAT_PHY_SPEED_100 1u
#define CTRL_PLAT_PHY_SPEED_1000 2u
// The Clause-22 registers the poll reads (IEEE 802.3 22.2.4) and the bits it judges.
#define CTRL_PLAT_PHY_BMCR 0u
#define CTRL_PLAT_PHY_BMSR 1u
#define CTRL_PLAT_PHY_PHYID1 2u
#define CTRL_PLAT_PHY_PHYID2 3u
#define CTRL_PLAT_PHY_ANAR 4u
#define CTRL_PLAT_PHY_ANLPAR 5u
#define CTRL_PLAT_PHY_ANER 6u   // the auto-negotiation expansion register (28.2.4.1.5)
#define CTRL_PLAT_PHY_GCTRL 9u
#define CTRL_PLAT_PHY_GSTAT 10u
#define CTRL_PLAT_PHY_ESTAT 15u
#define CTRL_PLAT_PHY_BMSR_LINK 0x0004u
#define CTRL_PLAT_PHY_BMSR_AN_DONE 0x0020u
#define CTRL_PLAT_PHY_BMSR_EXTENDED 0x0100u
#define CTRL_PLAT_PHY_BMCR_RESET 0x8000u
#define CTRL_PLAT_PHY_BMCR_SPEED_LSB 0x2000u
#define CTRL_PLAT_PHY_BMCR_AN_ENABLE 0x1000u
#define CTRL_PLAT_PHY_BMCR_ISOLATE 0x0400u
#define CTRL_PLAT_PHY_BMCR_AN_RESTART 0x0200u
#define CTRL_PLAT_PHY_BMCR_FULL 0x0100u
#define CTRL_PLAT_PHY_BMCR_SPEED_MSB 0x0040u
// The board PHY's vendor registers THE READOUT reads (the RTL8211E's register map): its specific control and
// status, the interrupt status, the receive error counter, the link-down power saving and the page select.
#define CTRL_PLAT_PHY_RTL_PHYCR 16u
#define CTRL_PLAT_PHY_RTL_PHYSR 17u
#define CTRL_PLAT_PHY_RTL_INSR 19u
#define CTRL_PLAT_PHY_RTL_RXERC 24u
#define CTRL_PLAT_PHY_RTL_LDPSR 27u
#define CTRL_PLAT_PHY_RTL_PAGSEL 31u
// THE RESOLUTION keeps the RTL8211E's PHYSR (17) from bit 10 up: the speed (15:14, the published word's code) at
// 5:4, full duplex (13) at 3, the published word's place for it, speed and duplex resolved (11) and the link (10) at
// 1:0.
#define CTRL_PLAT_PHY_RTL_KEPT_LSB 10u
#define CTRL_PLAT_PHY_RTL_SPEED_SHIFT 3u   // the kept speed (5:4) down to the published word's (2:1)
#define CTRL_PLAT_PHY_RTL_RESOLVED 0x03u   // resolved and the link, as kept
#define CTRL_PLAT_PHY_ANER_PARTNER_ABLE 0x0001u   // 6.0: the link partner is auto-negotiation able
#define CTRL_PLAT_PHY_ESTAT_1000T 0x3000u
#define CTRL_PLAT_PHY_ESTAT_1000T_FULL 0x2000u
// THE ADVERTISEMENT's fields: register 4's 10BASE-T, 100BASE-TX and 100BASE-T4 bits (5 to 9) and its reserved
// bit 14; register 9's MASTER-SLAVE bits (12 to 10) and its 1000BASE-T full and half duplex.
#define CTRL_PLAT_PHY_ANAR_BELOW_GIGABIT 0x03e0u
#define CTRL_PLAT_PHY_ANAR_100_FULL 0x0100u   // Table 28B-1: A3, 100BASE-TX full duplex
#define CTRL_PLAT_PHY_ANAR_RESERVED 0x4000u
#define CTRL_PLAT_PHY_GCTRL_MASTER_SLAVE 0x1c00u
#define CTRL_PLAT_PHY_GCTRL_MANUAL 0x1800u      // 9.12 manual MASTER-SLAVE configuration, 9.11 its value
#define CTRL_PLAT_PHY_GCTRL_PORT_TYPE 0x0400u   // 9.10: multiport (prefers MASTER), else single-port
#define CTRL_PLAT_PHY_GCTRL_1000_FULL 0x0200u
#define CTRL_PLAT_PHY_GCTRL_1000_HALF 0x0100u
#define CTRL_PLAT_PHY_GSTAT_FAULT 0x8000u
#define CTRL_PLAT_PHY_GSTAT_RECEIVERS_OK 0x3000u   // 10.13 local and 10.12 remote receiver status OK (40.4.2.4)
#define CTRL_PLAT_PHY_G_1000_FULL 0x0800u   // GCTRL's advertisement, shifted onto GSTAT's partner bits
#define CTRL_PLAT_PHY_G_1000_HALF 0x0400u
#define CTRL_PLAT_PHY_AN_100_FULL 0x0100u
#define CTRL_PLAT_PHY_AN_100_HALF 0x0080u
#define CTRL_PLAT_PHY_AN_10_FULL 0x0040u
#define CTRL_PLAT_PHY_AN_10_HALF 0x0020u
// A frame's fields (22.2.4.5): ST 01 and OP 10 (read) above the address and the register, 14 bits after the
// 32-bit preamble, then the turnaround's two bits and 16 data bits; a write's ST 01 and OP 01, its turnaround 10
// and its data driven too, the whole frame's 64 bits.
#define CTRL_PLAT_PHY_READ_OP 0x6u
#define CTRL_PLAT_PHY_WRITE_OP 0x5u
#define CTRL_PLAT_PHY_WRITE_TA 0x2u
#define CTRL_PLAT_PHY_PREAMBLE_BITS 32u
#define CTRL_PLAT_PHY_COMMAND_BITS 14u
#define CTRL_PLAT_PHY_DATA_BITS 16u
#define CTRL_PLAT_PHY_FRAME_BITS 64u
// THE ADVERTISEMENT's state (struct ctrl_plat_phy's adv), 0 once verified: owed; owed with its restart taken
// whatever the PHY holds (a check's), unless a published loss drops it.
#define CTRL_PLAT_PHY_ADV_OWED 0x1u
#define CTRL_PLAT_PHY_ADV_RENEGOTIATE 0x2u
#define CTRL_PLAT_PHY_ADDRESSES 32u
// THE PREFERENCE before register 9 was first read: the port type is then the PHY's own.
#define CTRL_PLAT_PHY_PORT_UNREAD 0xffu
// A half period's least length, as the reciprocal of a time: 1 / 200 ns (the file's head, THE BIT).
#define CTRL_PLAT_PHY_HALF_HZ 5000000u
// The turns arming times (THE BIT): long against the clock's microsecond, short beside the boot.
#define CTRL_PLAT_PHY_CALIBRATION_TURNS 1024u

// THE PACE: the release's PHY_POLL_NS, as milan_baremetal.c derives it, in microseconds.
#define CTRL_PLAT_PHY_POLL_US (MILAN_NVM_HEARTBEAT_MS * 1000u / 2u)
// One frame's stated cost in microseconds on the split CPU (THE STEP): the most measured, plus 5 %, rounded up to
// 5 us, the margin holding the call's few instructions around the frame's pins. Measured by the split boot
// simulation on the platform image, from a frame's first pin write to its release (tb/verilator/ctrl_split_boot,
// the PHY grade, which fails a frame over this figure), reads and the advertisement's writes alike: 14,537 CPU
// cycles at 1x1/1if, 145.37 us, and 14,545 at 8x8/1if, 145.45 us (14,537 and 14,512 before the advertisement). A
// frame is taken only while this much of the pass's share is left. It is under a fifth of a store's
// read-back step (0.77 ms, nvm_store.h), so a step call that carries a frame and an idle store step is lighter than
// one that carries a save's flash step, which the CPU budget harness measures in every pass class THE STEP enters.
#define CTRL_PLAT_PHY_STEP_US 155u

// THE READOUT (#1032): the registers a dump reads, in its order (ctrl_plat_phy_dump_regs): the Clause-22 control,
// identifier, advertisement, partner, expansion, 1000BASE-T and extended status registers (0, 2 to 6, 9, 10, 15) and
// the board PHY's vendor registers 16, 17, 19, 24, 27 and 31 (the RTL8211E's PHYCR, PHYSR, INSR, RXERC, LDPSR and
// PAGSEL), raw. BMSR (1) is the poll's own read, never the dump's: its link status latches low (22.2.4.2.13), and a
// read outside the poll would take a loss the poll publishes. Register 10's MASTER-SLAVE configuration fault (10.15)
// latches high and clears on a read (Table 40-3), so whichever reader takes it, the poll acts on it once: a fault the
// dump's read takes is handed to the poll's next FAULT read (fault_taken), and THE REASON names the fault the poll
// last acted on (fault_last) as well as one the dump read itself.
#define CTRL_PLAT_PHY_DUMP_REGS 15u
// The dump's index of GSTAT (10), the last of the eight registers THE REASON reads and where the readout's first
// register line ends.
#define CTRL_PLAT_PHY_DUMP_GSTAT 7u

// Where a poll is: idle, or the frame it takes next.
enum ctrl_plat_phy_stage {
	CTRL_PLAT_PHY_IDLE = 0,
	CTRL_PLAT_PHY_PROBE,       // PHYID1 at the address under test
	CTRL_PLAT_PHY_STATUS,      // BMSR
	CTRL_PLAT_PHY_CURRENT,     // BMSR again: the current state
	CTRL_PLAT_PHY_RESOLVED,    // THE RESOLUTION: the RTL8211E's PHYSR
	CTRL_PLAT_PHY_CONTROL,     // BMCR
	CTRL_PLAT_PHY_EXTENDED,    // the extended status
	// THE ADVERTISEMENT, after STATUS where it is owed, then the stage STATUS chose
	CTRL_PLAT_PHY_ADV_ABILITY,      // the extended status: 1000BASE-T full duplex ability
	CTRL_PLAT_PHY_ADV_LOCAL,        // register 4, as the PHY holds it
	CTRL_PLAT_PHY_ADV_GIG,          // register 9
	CTRL_PLAT_PHY_ADV_CONTROL,      // register 0
	CTRL_PLAT_PHY_ADV_SET_GIG,      // write 9: MASTER-SLAVE kept, 1000BASE-T full duplex
	CTRL_PLAT_PHY_ADV_SET_LOCAL,    // write 4: no 10/100, no reserved bit
	CTRL_PLAT_PHY_ADV_RESTART,      // write 0: autonegotiation enabled and restarted
	CTRL_PLAT_PHY_ADV_CHECK_LOCAL,  // read 4 back
	CTRL_PLAT_PHY_ADV_CHECK_GIG,    // read 9 back: verified, or owed again
	CTRL_PLAT_PHY_FAULT             // THE PREFERENCE: the 1000BASE-T status on a link down
};

struct ctrl_plat_phy {
	struct ctrl_plat_phy_bus bus;
	uint64_t (*clock)(void *ctx);   // the pace's clock, microseconds; NULL while not armed
	void *ctx;
	bool found;             // a PHY answered PHYID1 at `address`
	bool polled;            // a poll has started since the last probe that missed (the release's phy_last_poll)
	uint8_t stage;          // enum ctrl_plat_phy_stage
	uint8_t address;
	uint8_t adv;            // THE ADVERTISEMENT: 0 verified, else CTRL_PLAT_PHY_ADV_* (owed)
	bool gigabit;           // THE ADVERTISEMENT's last ability reads found 1000BASE-T full duplex, else a 10/100 PHY
	uint8_t resume;         // the stage the poll takes after the advertisement
	uint16_t renegotiations;   // judgements that owed a restart (THE OUTCOME's, THE PREFERENCE's), saturating
	uint8_t multiport;      // THE PREFERENCE: register 9.10 written, 0 or CTRL_PLAT_PHY_PORT_UNREAD until 9 is read
	uint8_t ms_faults;      // MASTER-SLAVE configuration faults read on a link down, saturating
	bool fault_taken;       // a fault the dump's read of register 10 took (10.15 clears on a read), owed to the poll
	bool fault_last;        // the last FAULT read acted on a fault: THE REASON names it while the link stays down
	uint8_t resolving;      // THE RESOLUTION: PHYSR's bits from 10 up as this poll read them
	uint32_t spin;          // the turns of a half period
	uint32_t started;       // the clock as the last poll took its first frame, in microseconds
	uint32_t candidate;     // nonzero while confirming a new AX7101 resolution
	uint32_t published;     // the word last published by a poll
	int32_t bmsr;           // the BMSR the poll resolves
	int32_t local;          // the first of a pair, read before the second; register 4 for the advertisement
	int32_t gig;            // register 9 as read for the advertisement
	int32_t control;        // register 0 as read for the advertisement
	uint8_t dump;           // THE READOUT: 0 none owed, else 1 + the index of the register it reads next
	uint32_t dumps;         // dumps completed
	uint32_t dumped_at;     // the clock as the last dump completed, microseconds
	int32_t dumped[CTRL_PLAT_PHY_DUMP_REGS];   // the last dump, ctrl_plat_phy_dump_regs's order; -1 unacknowledged
};

// THE READOUT's registers, CTRL_PLAT_PHY_DUMP_REGS of them.
extern const uint8_t ctrl_plat_phy_dump_regs[CTRL_PLAT_PHY_DUMP_REGS];

// Owe a dump: its frames are THE STEP's, one a call, between polls; `dumps` counts it once complete. An unarmed poll
// owes none.
void ctrl_plat_phy_dump(struct ctrl_plat_phy *phy);

// THE REASON (#1032): why the link is what it is, from the last dump and the poll's own BMSR, one word:
//   UP        the poll published the link up
//   NOPHY     no PHY answered PHYID1 at the address under test
//   FORCED    BMCR does not negotiate: autonegotiation off, isolate or reset (22.2.4.1)
//   SILENT    negotiation incomplete and no link partner seen negotiating (ANER's 6.0 clear, 28.2.4.1.6)
//   PAGES     negotiation incomplete with a partner that negotiates (28.2.3)
//   MSFAULT   a MASTER-SLAVE configuration fault (10.15, 40.5.1.2)
//   HALFDUPLEX negotiation complete on a half-duplex mode alone: a write of the advertisement the PHY dropped
//             (THE FULL DUPLEX RULE)
//   NOCOMMON  negotiation complete, no mode the advertisement names shared with the partner's pages (5, 10;
//             28B.3): a 10 Mb/s one is none (THE RATE FLOOR)
//   TRAINING  negotiation complete on 1000BASE-T and no link: a receiver not OK (10.13, 10.12; 40.4.2.4)
//   DOWN      none of these: the link is coming up, or a register was unacknowledged
const char *ctrl_plat_phy_reason(const struct ctrl_plat_phy *phy);

// Arm the poll on `bus`: called once the CSR window passed its identity check, so nothing touches the MDIO pins
// of a fabric that failed it. It publishes link down first (THE LINK BEFORE THE FIRST POLL). A bus with no MDIO pair
// arms nothing and publishes nothing. `clock` (microseconds, counting up; the flash port's, which THE STEP's deadline
// is read on) paces the poll and times the spin's turns (THE BIT).
void ctrl_plat_phy_arm(struct ctrl_plat_phy *phy, const struct ctrl_plat_phy_bus *bus, uint64_t (*clock)(void *ctx),
		       void *ctx);

// The PHY's share of THE STEP, `room` microseconds left of the pass's share: the poll's next frame when one is owed
// on the arming clock and CTRL_PLAT_PHY_STEP_US are left, at most one a call. True while a frame is owed: a poll in
// progress, a poll due, or a probe that missed. An unarmed poll owes nothing and touches nothing.
bool ctrl_plat_phy_step(struct ctrl_plat_phy *phy, int32_t room);

// THE STEP's client the platform binds (ctrl_loop_set_step, with nvm_store_clock): where a centisecond's step is
// owed (nvm_store_owed), the saved-state store's step, as nvm_store_step, then the PHY's frame only where that step
// was none of a save; where none is owed, the PHY's owed frame, and the store's step only where no frame is owed;
// ctx is the struct ctrl_plat_phy. True while either owes one.
bool ctrl_plat_phy_store_step(void *ctx, uint32_t deadline);

#ifdef __cplusplus
}
#endif

#endif // CTRL_PLAT_PHY_H
