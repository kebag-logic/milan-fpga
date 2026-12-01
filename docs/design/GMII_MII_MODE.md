<!-- SPDX-FileCopyrightText: 2026 Kebag Logic -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->

# The AX7101's GMII/MII mode switch

The AX7101's RTL8211E runs one bus at two speeds (#1032).
At 1000 Mb/s it is GMII; at 100 Mb/s it is MII.
This page states how MilanMAC switches between them.
The gPTP plane's side is in [GPTP_PLANE.md](GPTP_PLANE.md#one-bus-at-both-speeds).

## Contents

- **[The two shapes](#the-two-shapes)** -- What each speed puts on the pads, and which clock launches it.
- **[THE MODE](#the-mode)** -- How the published speed sets the mode, and the three-phase reset window.
- **[The transmit clock select](#the-transmit-clock-select)** -- One BUFGCTRL, and why its glitch reaches nothing.
- **[The plane's shape and the MAC's mode](#the-planes-shape-and-the-macs-mode)** -- Where the two rules differ, the firmware condition under which they agree, and its fault case.
- **[The constraints](#the-constraints)** -- The pad clocks' periods, the exclusive group and the routed select input.
- **[Where it is tested](#where-it-is-tested)** -- The simulations and gates that hold each part.

## The two shapes

| | GMII, 1000 Mb/s | MII, 100 Mb/s |
|---|---|---|
| Data | TXD[7:0], RXD[7:0], one octet a clock | TXD[3:0], RXD[3:0], one nibble a clock, low first |
| Transmit clock | GTX_CLK, 125 MHz, the MAC's (RX_CLK forwarded) | TX_CLK, 25 MHz, the PHY's |
| Receive clock | RX_CLK, 125 MHz | RX_CLK, 25 MHz |
| Clause | IEEE 802.3 35.2.2 | IEEE 802.3 22.2.2, 22.2.3 |

The GMII stages are LiteEth's `LiteEthPHYGMII`, unchanged.
So a 1000 Mb/s link keeps every latency it had.
The MII stages sit beside them (`sw/litex/milan_gmii_mii.py`).
One level, `mii`, selects the stage and the transmit clock.

## THE MODE

`MilanMACMode` (sys domain) holds the mode in force.

- A word published up at 1000 Mb/s wants GMII.
- A word published up at any other speed wants MII.
- A word published down keeps the mode.
- So a down word's speed field, 0, never moves it.

A change runs three phases of `_MAC_MODE_RST_CYC` sys cycles each.
Each phase is 4096 cycles, 41 us at 100 MHz.
A whole change takes 123 us.

1. `mode_rst`: both Ethernet domains held in reset, on the old clock.
2. `mii` takes the new mode inside that reset, switching the transmit clock.
3. The Ethernet side released, the sys side still held (`mode_reinit`).

Then both are released: eth first, then sys, as the link guard releases them.
The mode change's reset reaches the PHY stage (`ext_reset`).
It never reaches the PHY chip's own reset pin.

`link_up_o` is the published link, gated two ways:

- the mode in force must be the published speed's;
- no change may be under way.

So the datapath sees no link, and sends nothing, at the wrong rate.
MilanMAC hands the datapath `link_up_o`, not the published bit.

## The transmit clock select

One BUFGCTRL selects RX_CLK (GMII) or TX_CLK (MII) for the transmit domain.
Its switch waits for neither clock (IGNORE0 and IGNORE1).
A glitch at the switch is possible.
Both Ethernet domains are in reset across it.
So the glitch reaches no state that outlives the reset.

The observer of the launch takes `mii` through a MultiReg into its own domain.

## The plane's shape and the MAC's mode

The gPTP plane takes its shape from the published speed (`gptp_mii_hold`).

- Speed code 1 (100 Mb/s) is MII.
- Speed code 2 (1000 Mb/s) is GMII.
- Any other code keeps the shape, whatever the link bit.

THE MODE's rule is not the same.
It wants MII for a word published up at any code but 2.
It keeps its mode for a word published down.
So the two differ in two cases:

- a word published up at code 0 or 3;
- a word published down whose speed field is 1 or 2.

In the first, the MAC runs MII and the plane keeps its shape and pair.
In the second, the plane takes the field's shape and the MAC keeps its mode.

### The condition under which they agree

The firmware decides whether its advertisement is for the PHY.
It decides on each poll while the advertisement is owed.
[When it is owed](#when-the-advertisement-is-owed) lists every such time.
Two reads decide it, in `ctrl_plat_phy.c`:

- BMSR (register 1) bit 8, the extended status;
- register 15 bit 13, 1000BASE-T full duplex.

While both read the PHY's own value, the AX7101's RTL8211E is such a PHY.
On it, THE FULL DUPLEX RULE publishes up two modes alone:

- 1000BASE-T full duplex, code 2;
- 100BASE-TX full duplex, code 1.

Every word it publishes down is 0.
So the two rules agree on every word the AX7101 publishes then.

The host test P42 holds this, and a planted defect fails it.
It sweeps registers 0, 5, 9 and 10, and dropped writes.
Registers 1 and 15 keep that value on every read there.

### The fault case

This section is read from `sw/firmware/ctrl/plat/ctrl_plat_phy.c`.
A bare `:N` below is a line of that file.
`adv` is THE ADVERTISEMENT's state (`ctrl_plat_phy.h:269-273`).
`ADV_OWED` is its owed bit; `ADV_NONE` is the 10/100 class.

The probes cited below drive this file on the host PHY model.
They are PR #1036's review evidence, not tests in the tree.
Their sources are on the branch `labcompose-review-evidence`.
A path `probe/...` below is under `review-evidence/labcompose-r1/author-r7/`.

#### When the advertisement is owed

Every site that sets, keeps or clears `ADV_OWED`:

| Site | Code | What it does |
|---|---|---|
| `:42`, the arm | `phy->adv = CTRL_PLAT_PHY_ADV_OWED;` | sets it at boot and at a CPU reset (`ctrl_plat.c:466`) |
| `:169-170`, `publish()` | `if ((phy->published & ~word & CTRL_PLAT_PHY_LINK_UP) != 0u) {`, then `phy->adv = CTRL_PLAT_PHY_ADV_OWED;` | sets it on a published loss, in or out of the class; drops a restart the same poll owed ([below](#a-judgement-on-a-published-link)) |
| `:156-158`, `renegotiate()` | `phy->adv = CTRL_PLAT_PHY_ADV_OWED \| CTRL_PLAT_PHY_ADV_RENEGOTIATE;` | sets it with its restart, and counts the judgement (`:159-161`); `:377-378` calls it for the next four rows |
| `:244-249`, THE PREFERENCE | `if (v >= 0 && phy->fault_last) {` | a MASTER-SLAVE fault; the stage runs only outside the class (`:231-232`) |
| `:258-259`, BMCR | `if (v >= 0 && phy->adv != CTRL_PLAT_PHY_ADV_NONE && !negotiating(u)) {` | a forced, isolated or resetting PHY, outside the class |
| `:340-341`, THE OUTCOME | `if (next != CTRL_PLAT_PHY_IDLE && phy->adv == 0u && below(phy) == 0u) {` | no 1000BASE-T mode under a verified advertisement, on a MAC that runs at 1000 Mb/s alone |
| `:352-354`, THE OUTCOME | `if (below(phy) != 0u && phy->adv == 0u && v >= 0 && status != up(CTRL_PLAT_PHY_SPEED_100, 1u)) {` | not 100BASE-TX full duplex under a verified advertisement, where the MAC runs at 100 Mb/s too |
| `:373-375`, THE FULL DUPLEX RULE | `phy->adv = CTRL_PLAT_PHY_ADV_OWED \| CTRL_PLAT_PHY_ADV_RENEGOTIATE;` | sets it with its restart on a link up in a mode not named, outside the class; not counted |
| `:284-285`, register 15 | `if (v < 0 \|\| phy->adv == CTRL_PLAT_PHY_ADV_NONE) {` | keeps it when the read is unacknowledged |
| `:298-299`, the reads before the writes | `if (phy->local < 0 \|\| phy->gig < 0 \|\| v < 0) {` | keeps it when one is unacknowledged |
| `:316`, the restart | `phy->adv &= (uint8_t)~CTRL_PLAT_PHY_ADV_RENEGOTIATE;` | keeps it, clearing the restart's bit alone |
| `:323-324`, the read-back | `if (phy->local >= 0 && v >= 0 && advertised(phy, (uint32_t)phy->local, u)) {`, then `phy->adv = 0u;` | clears it when registers 4 and 9 read back; else keeps it |
| `:281-282`, register 15 | `phy->adv = CTRL_PLAT_PHY_ADV_NONE;` | clears it: the class, decided |
| `:361-362`, BMSR | `phy->adv = CTRL_PLAT_PHY_ADV_NONE;` | clears it: the class, decided |

#### A judgement on a published link

Four checks judge the negotiation in force and owe a restart.
They are THE PREFERENCE, BMCR, THE OUTCOME and THE FULL DUPLEX RULE.
Each owes it before the poll's word is published (`:373-381`).
A judgement on a link published up publishes a loss.
`publish()` then sets `adv` to `ADV_OWED` alone (`:169-170`).
That drops `ADV_RENEGOTIATE`, the restart's bit.
So the loss it publishes replaces its restart.
The next poll owes the advertisement as after any loss.
It restarts only where the PHY does not hold it (`:310-312`).
A PHY truly forced, isolated or resetting is restarted then.

`renegotiations` counts the judgement all the same (`:159-161`).
It counts judgements that owed a restart, not restarts taken.
THE FULL DUPLEX RULE's judgement is not counted (`:375`).

THE PREFERENCE's judgement also flips the port type (`:245`).
Register 9 as read then names the old one (`:143`).
So the PHY does not hold the advertisement, and restarts.

The probes show the replaced restart.
Each case cited misreads one read, on a verified link published up.
In `probe/x53_misread.cpp`, cases C, D, E and K judge by THE OUTCOME.
Each shows `renegotiations` 1 and no restart taken.
`probe/x54_misread.cpp` adds BMCR (case O).
It adds THE FULL DUPLEX RULE too (cases N and N2).
Its case P holds BMCR forced instead.
There the next poll takes the restart.

#### When the class is decided

It is decided only while `ADV_OWED` is set (`:360`).

- The poll's first BMSR read decides first, if acknowledged (`:360-362`).
- A loss that read publishes owes it just before (`:220-221`).
- Without bit 8, the PHY is classed 10/100 there.
- With it, register 15 is read next (`:364-365`).
- Without bit 13, the PHY is classed there (`:281-282`).

So every poll while it is owed decides again.
That is after the arm and after a published loss.
It is after each judgement by a row of the table.
It is each poll after an unacknowledged read or a failed read-back.

#### What register 4 holds at a decision

Register 4 is written at one stage alone, `ADV_SET_LOCAL` (`:186-196`).
Its value is `:191-192`:
`((uint32_t)phy->local & ~(CTRL_PLAT_PHY_ANAR_BELOW_GIGABIT | CTRL_PLAT_PHY_ANAR_RESERVED)) | below(phy)`.

- Below 1000 Mb/s, it names one mode or none (`:117-120`).
- The mode is 100BASE-TX full duplex, where the MAC runs at 100 Mb/s.
- Register 9's write names 1000BASE-T full duplex, never half (`:188-190`).
- The stage follows register 15's read, unclassed (`:284-285`).
- It also needs the three reads before it acknowledged (`:298-299`).

So at a decision, register 4 holds what the PHY last kept:

- its reset value, before a write of it lands;
- the written advertisement, once one lands.

The host model's reset value is 0x01e1, every 10/100 mode.
That is `sw/firmware/ctrl/test/phy_peer.hpp:88`.
A boot after the PHY's own reset decides on its reset value.
After a CPU reset alone, the PHY can still hold the write (`:307-308`).
A decision after a verified write sees the written value.
A PHY that dropped the write keeps its value before it.
A PHY reset since holds its reset value again.

#### The reachable outcomes

Once classed, the poll skips three checks:

- THE FULL DUPLEX RULE, which needs `phy->adv != CTRL_PLAT_PHY_ADV_NONE` (`:373`);
- THE OUTCOME, which needs `phy->adv == 0u` (`:340`, `:352`);
- the forced, isolated or resetting BMCR, which needs the PHY unclassed (`:258`).

So it publishes the PHY's own resolution.
With autonegotiation off, that is BMCR's forced mode (`:260-263`).
Or it is the 1000BASE-T mode (`:330-336`), or the base page's (`:348`).
Half duplex and 10 Mb/s up can be published.
What the PHY can negotiate follows from registers 4 and 9:

| At the decision | What the PHY can negotiate | A partner offering 10BASE-T full duplex alone |
|---|---|---|
| Register 4 at its reset value | every mode its reset values hold | links at 10 Mb/s: word 9, up at code 0 |
| The written advertisement | 1000BASE-T full duplex; 100BASE-TX full duplex where the MAC runs at 100 Mb/s | shares no mode: no link, every word 0 |

Under the written advertisement, both resolutions give codes 2 and 1 alone.
Both are full duplex (`:330-336`, `:348`).

`probe/x50_probe.cpp` shows both rows, on each bus, from either read.
At boot it read register 4 as 0x01e1 and published word 9.
After a loss from a verified link it read 0x0001 or 0x0101.
Every word it published then was 0.

Word 9 is a word the two rules differ on.
The MAC runs MII (`sw/litex/milan_gmii_mii.py:176`).
The plane keeps its last shape and pair.
From reset, that is GMII's (`hdl/milan/milan_datapath.sv:2586`).
That link is outside the documented speeds.

#### How long the class holds

Once classed, only two sites owe the advertisement again.
They are a published loss (`:169-170`) and the next arm (`:42`).
Every other site that sets it needs the PHY unclassed.
A link never published up publishes no loss.
So while the PHY and partner share no mode, it holds.
A later link is published up in the class.
Its loss owes the advertisement again.
`probe/x51_probe.cpp` shows this.
Twenty polls with no link kept the class, on each bus.

#### A misread while the advertisement is verified

With the advertisement verified, no read decides the class (`:360`).
Take a 1000BASE-T full duplex link, published up as word 13.
Each poll then reads five registers, in order: 1, 0, 15, 9, 10.
That is STATUS, CONTROL, EXTENDED, GIG_LOCAL and GIG_PEER.
One acknowledged misread of one of them can change the word.

Four misreads leave the 1000BASE-T resolution for the base page's:

- BMSR without bit 8 (`:265`);
- register 15 without both its 1000BASE-T bits (`:270-271`);
- register 9, GIG_PEER's `local`, sharing no 1000BASE-T mode with 10 (`:330-334`);
- register 10 sharing no 1000BASE-T mode with 9 (`:330-334`).

Their outcomes:

| MAC | Misread | Path | Word | Counted |
|---|---|---|---|---|
| 1000 Mb/s alone | BMSR bit 8, or register 15 | PEER: register 4 names no mode below 1000 Mb/s (`:348`) | 0, a loss | no |
| 1000 Mb/s alone | register 9 or 10 | THE OUTCOME (`:340-341`), then PEER | 0, a loss | yes |
| also 100 Mb/s, partner offering 100BASE-TX full duplex | any of the four | PEER (`:348`) | 11, 100 Mb/s up | no |
| also 100 Mb/s, partner without it | any of the four | THE OUTCOME (`:352-354`) | 0, a loss | yes |

The next poll reads true and publishes 13 again.
A loss here owes the advertisement (`:169-170`).
The PHY holds it, so no restart is taken (`:310-312`).
A counted one is a [judgement on a published link](#a-judgement-on-a-published-link).

Every other misread that changes this path publishes a loss:

| Register | Misread | Path | Counted |
|---|---|---|---|
| 1 | link status (bit 2) clear | the latched loss (`:220-221`); the same poll publishes 13 again | no |
| 1 | autonegotiation complete (bit 5) clear | CONTROL ends the poll down (`:257`, `:264`) | no |
| 1 | all ones | the poll ends down (`:230`) | no |
| 0 | not negotiating | BMCR (`:258-259`) | yes |
| 9 | 1000BASE-T half duplex alone, which the partner offers too | THE FULL DUPLEX RULE (`:373-375`) | no |
| 10 | the MASTER-SLAVE fault (bit 15) set | GIG_PEER ends the poll down (`:332`) | no |
| any of the five | unacknowledged | the poll ends down (`:230`, `:257`, `:270`, `:331-332`) | no |

A read wrong in several bits takes the first path reached.
BMSR without bits 2 and 8 both decides the class (`:220-221`, `:360-362`).
That is [the fault case](#when-the-class-is-decided), from a verified link.

Both rules agree on words 0, 11 and 13.
So the shape matches the mode on every word here.

Word 11 is a speed change with no loss before it.
The PHY still runs 1000BASE-T; the MAC runs MII meanwhile.
SRP's admission follows the published rate (`ctrl_plat.c:571-577`).
While 11 stands, it runs at 100 Mb/s.
An admission pass then judges talkers against 75 Mb/s (`srp_mbx.c:464-465`).
The return to 13 is a second change, with no loss either.

`probe/x52_probe.cpp` first showed BMSR bit 8's words, `0 13` and `11 13`.
`probe/x53_misread.cpp` adds registers 9, 10 and 15.
`probe/x54_misread.cpp` covers every row of both tables.

#### Not in this release

This release fixes neither case in the firmware.
A follow-up issue owns both cases.

A PHY whose registers truly lack those bits is a 10/100 PHY.
No board with this switch carries one.

## The constraints

| Constraint | Why |
|---|---|
| RX_CLK at 125 MHz | the faster of its two rates covers both |
| TX_CLK at 25 MHz | it clocks the transmit domain under MII only |
| RX_CLK and TX_CLK logically exclusive | the select's output is one or the other, never both |
| `CLOCK_DEDICATED_ROUTE FALSE` on the select's TX_CLK input | the two clock pins sit in opposite die halves |

RX_CLK keeps the dedicated route at 125 MHz.
TX_CLK reaches the select through the fabric.
STA times that route like any other of its clock.
The receive domain stays on RX_CLK at both speeds.

Not constrained: MII transmit data against TX_CLK at the pads.
IEEE 802.3 22.3.1 allows 0 to 25 ns after the edge.
The 40 ns period leaves wide margin.
The bench requalification is the check today.

## Where it is tested

| What | Where |
|---|---|
| The stages against LiteEth's, and THE MODE's window and hold | `sw/litex/test_milan_gmii_mii.py` (G1, G2, M1, M2, S1, S2), its eight plants under `--self-test` |
| The transmit chain at both shapes, the observer and the plane | `tb/verilator/gptp_txts` (`make run-switch`), its switch controls |
| The plane's pair and shape per published speed | `tb/verilator/milan_dp` (`make speedswitch`), seven plants |
| MilanMAC's mode wiring and its reset window, by its parsed statements | builder gate 1i, eleven cuts |
| The 100 Mb/s latency pair, config to datapath | builder gate 1h |
| The firmware's word and SRP's rate | `sw/firmware/ctrl/test/test_plat_phy.cpp`, `test_plat_boot.cpp` (L7) |
| Only codes 1 and 2 published up and every word down 0, while registers 1 and 15 return the PHY's own value | `test_plat_phy.cpp` (P42), its plant `plat-phy-10-full-duplex-named` |

No simulation elaborates MilanMAC itself.
Its select is a BUFGCTRL instance, which migen cannot simulate.
Gate 1i holds its ten wiring statements instead.
