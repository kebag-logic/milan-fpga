# The link-rate floor: no AVB below 100 Mb/s

This end station runs AVB only on links of 100 Mb/s or more ([#1135](https://github.com/kebag-logic/milan-fpga/issues/1135)).
A 10 Mb/s link is published as link down, so it carries no AVB traffic.

## Contents

- **[The decision](#the-decision)** -- What the product does on each PHY.
- **[The resolved link](#the-resolved-link)** -- Why the published link is read from the PHY's own status register.
- **[Why](#why)** -- The bounds that hold at 100 and 1000 Mb/s and not at 10.
- **[The clause](#the-clause)** -- What the specifications were checked for, and what was found.
- **[Tests](#tests)** -- Where each rule is graded.
- **[Not covered](#not-covered)** -- What the floor does not change.

## The decision

Both PHY polls apply the floor: the split placement's (`sw/firmware/ctrl/plat/ctrl_plat_phy.c`, THE RATE FLOOR) and the all-fabric placement's (`milan_baremetal.c`).

| PHY | Advertisement below 1000 Mb/s | A 10 Mb/s link |
|---|---|---|
| Gigabit PHY, MAC at 1000 Mb/s alone (the AX7101's shipping images) | None | Link down |
| Gigabit PHY, MAC at 100 and 1000 Mb/s (the deferred live switch, #1058) | 100BASE-TX full duplex alone | Link down |
| 10/100 PHY (the retired Arty's MII PHY) | 100BASE-TX full duplex alone | Link down |

A 10/100 PHY is one without BMSR's extended capability, or whose extended status lacks 1000BASE-T full duplex (IEEE 802.3-2022 22.2.4.2.16, 22.2.4.4.3).
Its register 4 is written without 10BASE-T, 100BASE-TX half duplex and 100BASE-T4 (Table 28B-1), and auto-negotiation is restarted (28.2.4.1.3).
Register 9 is not its own and is never written.

A PHY can still form a 10 Mb/s link: a forced mode, a write the PHY dropped, a restart the PHY lost, or a partner seen by parallel detection.
That link is never published up, so the datapath's effective link (`milan_datapath.sv`'s `eff_link_w`) stays down.
The gPTP plane's port, ADP and the all-fabric MAAP engine follow that link.
On the split placement the mailbox's LINK level follows it too, so SRP declares nothing and sets no licence: no reservation is made and no class A frame passes the policer.
The split placement's poll also owes the advertisement again and restarts negotiation, and the console's `milan_phy` names the reason NOCOMMON.

## The resolved link

Both polls decide the published link from the PHY's own resolved speed and duplex, read from its status registers on every poll whose capability it read.
They never infer it from what was advertised, or from whether a restart completed.
Only 100BASE-TX full duplex and 1000BASE-T full duplex are published up, and each only on a PHY whose capability, read in the same poll, allows it.
Any other mode, a forced mode, a mode the capability rules out, or a status register that is unreadable or that disagrees is published as link down.

| Placement | PHY | Register read | Fields |
|---|---|---|---|
| Split (`ctrl_plat_phy.c`) | RTL8211E | PHYSR, 17 | speed 15:14, full duplex 13, resolved 11, link 10 |
| All-fabric (`milan_baremetal.c`) | RTL8211E (PHYID1 0x001c) | PHYSR, 17 | the same |
| All-fabric (`milan_baremetal.c`) | DP83848 (PHYID1 0x2000) | PHYSTS, 16 | link 0, 10 Mb/s 1, full duplex 2 |

The capability comes from BMSR's extended capability (register 1 bit 8) and the extended status (register 15 bit 13), both read in the same poll.
1000BASE-T full duplex needs both, so a 10/100 PHY never publishes it.
A capability read the PHY does not acknowledge publishes link down, and that poll then need not read the status register.
The split poll publishes 100BASE-TX full duplex on a 10/100 PHY, or where the MAC runs at 100 Mb/s too.
The all-fabric poll's gigabit build runs its MAC at 1 Gb/s only, so it publishes 100BASE-TX full duplex only on a 10/100 PHY, the MII build's.
It publishes link down for a PHY of another family.
Neither poll reads a page to decide the link.

Reading the status register closes one case.
A restart's own write is never read back, because its bit clears itself (IEEE 802.3-2022 22.2.4.1.7).
Where the PHY loses that write, the old negotiation stays in force on the wire.
The new advertisement and the partner's page can still share 100BASE-TX full duplex while the wire runs at 10 Mb/s.
A poll that judged the pages published that link as 100 Mb/s.

The advertisement is still written, and it is read back.
In the all-fabric poll a read-back that does not hold the advertisement is only logged on the console.
The split poll keeps its advertisement owed until the read-back holds it, and owes it again with its restart when the resolved link is not a mode the advertisement names.

## Why

The TX trunk's watchdog windows (#1115) and the split placement's egress bound (#1121) are sized from the rates the product runs at, 100 and 1000 Mb/s.
At 10 Mb/s a frame takes ten times as long on the wire.
By `tb/verilator/adp_tx/sim_trunk.cpp`'s bound, the control path's longest legal wait there is 2,224,410 cycles.
The control watchdogs' window is 2^18 = 262,144 cycles, so both would fire on legal traffic.
The split placement's egress bound (#1121) would also grow about tenfold.
Widening every window for 10 Mb/s would delay the recovery of an abandoned frame at every rate.
The ruling on #1135's second review chose the floor instead.

## The clause

The repository's [stricter readings page](../reference/STRICTER_READINGS.md#link-speed) records IEEE 802.1BA-2011 6.5 d) as allowing any medium of 100 Mb/s or more in an AVB domain.
Neither the IEEE 802.1BA text nor the Milan v1.2 text is in this repository or on the host this change was made on.
The clause was not checked against its text for this change, and no Milan v1.2 link-speed requirement was found.
So the floor is recorded here as a product decision, not as a requirement read from a clause.

## Tests

- `sw/firmware/ctrl/test/test_plat_phy.cpp`: P12 (a 10/100 PHY's advertisement, written, restarted and read back, registers 9 and 10 untouched), P23 (its forced modes published down), P43 (a sweep of 10/100 PHYs over registers 0, 4 and 5, dropped writes and a lost restart: every published word is link down or 100BASE-TX full duplex, and 100BASE-TX only while the peer runs at 100 Mb/s), P44 (an unresolved, unreadable or disagreeing PHYSR is link down), and P45 (a PHYSR resolving 1000BASE-T full duplex on a PHY without that ability, by register 1 or by register 15, is link down).
- `sw/firmware/ctrl/test/test_plat_boot.cpp` L10: the composed platform on a PHY held at 10 Mb/s never publishes the link, never raises the effective link, sends no MRPDU and sets no licence for a partner's Listener Ready. This includes a PHY that loses every restart of its new advertisement. The same PHY at 100BASE-TX full duplex declares and sets the licence, and so does one that lost only its first restart, once the restart that the mismatch owes brings the link to 100 Mb/s. Each case runs the peer at the rate it names.
- `sw/firmware/nvm_hosttest/phy_host.c`: the release poll's 10/100 advertisement, its forced, half-duplex and 10 Mb/s links, a lost restart and a lost register 4 or 9 write, an unreadable or disagreeing status register, both PHY families, the capability check, and a gigabit PHY whose lost restart gives the same words and one status read per poll whose capability was read, whether its register 4 write was taken or lost, with an unacknowledged capability read published as link down.
- `sw/firmware/ctrl/test/plat_mutants.py` and `sw/firmware/nvm_hosttest/test_phy_firmware.py` plant each rule's defect and require its named check to fail.

## Not covered

- The all-fabric poll does not retry a restart or an advertisement that did not take. It logs a failed read-back and keeps the link down until the PHY resolves a full-duplex mode of 100 Mb/s or more.
- The hardware does not read the negotiated rate. The floor is the firmware's publication, so a fabric with no firmware owner of the PHY keeps its word's reset value.
