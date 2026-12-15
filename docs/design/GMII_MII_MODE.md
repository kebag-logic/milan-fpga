<!-- SPDX-FileCopyrightText: 2026 Kebag Logic -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->

# The AX7101's GMII/MII mode switch

The RTL8211E shares eight data pins between GMII and MII. The applied speed selects the transmit clock, pad width and gPTP timestamp correction.

## Contents

- **[Status: deferred](#status-deferred)** -- Off by default, built only on an explicit flag.
- **[Link and recovery](#link-and-recovery)** -- What each published word and switch phase does.
- **[Pad timing](#pad-timing)** -- The MII transmit window and its allocation.

## Status: deferred

This mode is deferred to [#1058](https://github.com/kebag-logic/milan-fpga/issues/1058). Shipping and lab AX7101 images build the `gmii` PHY model at 1000 Mb/s, as before #1032. The mode is built only with `--experimental-mii-live-switch`, given to `milan_soc.py` or to `endstation_builder.py`. The builder refuses that flag with `--write-rtl`, with `--write-fragment`, and on a board without this mode.

The MAC boots in GMII, so reaching MII at link-up is the same granted clock switch as a live change. 100 Mb/s operation is therefore deferred with the live switch. #1058 lists what must be shown before the default changes.

## Link and recovery

| Input or phase | MAC and datapath behavior |
|---|---|
| Up, full duplex, speed 2 | GMII at 1000 Mb/s. TXD[7:0] carries one octet per 125 MHz clock. GTX_CLK forwards RX_CLK. |
| Up, full duplex, speed 1 | MII at 100 Mb/s. TXD[3:0] carries the low nibble first on the PHY's 25 MHz TX_CLK. Twelve idle octets occupy 24 clocks. |
| Down, half duplex or another speed | `MilanMACMode` keeps the clock selection and reports link down. The normal firmware down word is zero. |
| Inconsistent MDIO reads | On this board `take()` requires BMSR extended status and gigabit full-duplex capability. It resolves a changed rate twice before `publish()`. Confirmation of the published rate keeps the link up. Other disagreements report link down. |
| Requested rate differs | The link guard asserts both resets and grants the change. The gPTP plane fences outstanding tickets. The reboot controller clears its count of queued frames. |
| Inside the granted hold | The MAC waits one 4096-cycle system-clock phase, switches the BUFGCTRL, then holds both Ethernet domains in reset for another phase. RX_CLK remains the receive clock. |
| Release | The guard releases Ethernet first and the FIFO system side after settling. An interrupted producer is drained through its last beat. The next complete frame starts on an empty crossing. The plane resumes stamping after its observer acknowledges the new generation. |

The full-duplex advertisement and fault counters are defined in the [PHY poll](../../sw/firmware/ctrl/plat/ctrl_plat_phy.h). Board confirmation of the published rate and bandwidth is tracked in [#1054](https://github.com/kebag-logic/milan-fpga/issues/1054). The digital and physical timestamp corrections are described in [the gPTP plane](GPTP_PLANE.md#one-bus-at-both-speeds).

| Platform regression | Coverage |
|---|---|
| [PHY poll](../../sw/firmware/ctrl/test/test_plat_phy.cpp), including capability faults | Link publication, advertisement, confirmed rates, PHY diagnostics and polling during a save |
| [Boot and console](../../sw/firmware/ctrl/test/test_plat_boot.cpp) | Reboot ring ordering, durable state, port enable, rate admission and diagnostic replies |

## Pad timing

RX_CLK is constrained at 8 ns for the faster GMII rate. TX_CLK has a 40 ns period and reaches the clock mux from the opposite half of the device. Both clocks run in MII and are grouped as asynchronous. The routed design emits CDC reports in both directions.

At 100 Mb/s, the rising TX_CLK edge at the PHY and the returning TXD[3:0] or TX_EN transition at the same PHY define the external interval. IEEE 802.3 Section 22.3.1 specifies 0 to 25 ns. The constraint clock is at the FPGA input pin, after the outbound clock flight. Data flight from the FPGA output pin to the PHY adds a second delay. [MII transmit timing, Figure 22–16](https://www.linecall.de/wp-content/uploads/2016/11/802.3-2015_SECTION2.pdf#page=76)

| AX7101 interface | PHY clock pin to FPGA clock pin | FPGA data/enable pin to PHY pin |
|---|---|---|
| Ethernet 0 | 0–1 ns | 0–1 ns per output |
| Ethernet 1 | 0–1 ns | 0–1 ns per output |

These are engineering allocations for qualification. The board layout or pin measurements must bound each leg across operating conditions on each port used. The lower limit credits zero external flight. Keeping 1 ns inside each edge of the external window leaves 1 to 22 ns between FPGA pins. At a 40 ns period, the XDC maximum is 40 − 25 + 1 + 1 + 1 = 18 ns and the minimum is −1 ns. The routed hook requires nonnegative setup and hold slack for every output.
