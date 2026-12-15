<!-- SPDX-FileCopyrightText: 2026 Kebag Logic -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->

# The AX7101's GMII/MII mode switch

The RTL8211E shares eight data pins between GMII and MII. The applied speed selects the transmit clock, pad width and gPTP timestamp correction.

## Contents

- **[Link and recovery](#link-and-recovery)** -- Supported words, clock switching and frame boundaries.
- **[Pad timing](#pad-timing)** -- Clock sources and the external MII launch budget.

## Link and recovery

| Input or phase | MAC and datapath behavior |
|---|---|
| Up, full duplex, speed 2 | GMII at 1000 Mb/s. TXD[7:0] carries one octet per 125 MHz clock. GTX_CLK forwards RX_CLK. |
| Up, full duplex, speed 1 | MII at 100 Mb/s. TXD[3:0] carries the low nibble first on the PHY's 25 MHz TX_CLK. Twelve idle octets occupy 24 clocks. |
| Down, half duplex or another speed | `MilanMACMode` keeps the clock selection and reports link down. The normal firmware down word is zero. |
| Inconsistent MDIO reads | On this board `take()` requires BMSR extended status and gigabit full-duplex capability. It resolves a changed rate twice before `publish()`. A disagreement reports link down. |
| Requested rate differs | The link guard asserts both resets and grants the change. The gPTP plane fences outstanding tickets. The reboot controller clears its count of queued frames. |
| Inside the granted hold | The MAC waits one 4096-cycle system-clock phase, switches the BUFGCTRL, then holds both Ethernet domains in reset for another phase. RX_CLK remains the receive clock. |
| Release | The guard releases Ethernet first and the FIFO system side after settling. An interrupted producer is drained through its last beat. The next complete frame starts on an empty crossing. The plane resumes stamping after its observer acknowledges the new generation. |

The full-duplex advertisement and fault counters are defined in the [PHY poll](../../sw/firmware/ctrl/plat/ctrl_plat_phy.h). Board confirmation of the published rate and bandwidth is tracked in [#1054](https://github.com/kebag-logic/milan-fpga/issues/1054). The digital and physical timestamp corrections are described in [the gPTP plane](GPTP_PLANE.md#one-bus-at-both-speeds).

## Pad timing

RX_CLK is constrained at 8 ns for the faster GMII rate. TX_CLK has a 40 ns period and reaches the clock mux from the opposite half of the device. Both clocks run in MII and are grouped as asynchronous. The routed design emits CDC reports in both directions.

The external MII launch window is 0 to 25 ns after TX_CLK (IEEE 802.3 22.3.1). The design allocates 1 ns of skew at each edge, leaving 1 to 24 ns at TXD[3:0] and TX_EN. With a 40 ns period, the maximum output delay is 16 ns and the minimum is −1 ns. The routed timing hook requires a minimum and a maximum path from TX_CLK to each of the five outputs. The board skew allocation and margins still require routed and connector measurements.
