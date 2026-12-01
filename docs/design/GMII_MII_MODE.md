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
It decides whenever the advertisement is owed: at boot, after a loss.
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

Suppose one acknowledged read of either register lacks its bit.
The firmware then takes the PHY for a 10/100 PHY.
It never writes the advertisement, so register 4 keeps its reset value.
It publishes the PHY's own resolution, half duplex and 10 Mb/s included.
That holds until the next published link loss.

A partner offering 10BASE-T full duplex alone then links at 10 Mb/s.
Its word is up at code 0, on either MAC's bus.
The MAC runs MII; the plane keeps its last shape and pair.
From reset, that is GMII's.
That link is outside the documented speeds.

No firmware change is in this release.
A follow-up issue owns the fix.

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
| Only codes 1 and 2 published up, while registers 1 and 15 read true | `test_plat_phy.cpp` (P42), its plant `plat-phy-10-full-duplex-named` |

No simulation elaborates MilanMAC itself.
Its select is a BUFGCTRL instance, which migen cannot simulate.
Gate 1i holds its ten wiring statements instead.
