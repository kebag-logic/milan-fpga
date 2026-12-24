# The link-rate floor: no AVB below 100 Mb/s

This end station runs AVB only on links of 100 Mb/s or more ([#1135](https://github.com/kebag-logic/milan-fpga/issues/1135)).
A 10 Mb/s link is published as link down, so it carries no AVB traffic.

## Contents

- **[The decision](#the-decision)** -- What the product does on each PHY.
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

A PHY can still form a 10 Mb/s link: a forced mode, a write the PHY dropped, or a partner seen by parallel detection.
That link is never published up, so the datapath's effective link (`milan_datapath.sv`'s `eff_link_w`) stays down.
The gPTP plane's port, ADP and the all-fabric MAAP engine follow that link.
On the split placement the mailbox's LINK level follows it too, so SRP declares nothing and sets no licence: no reservation is made and no class A frame passes the policer.
The split placement's poll also owes the advertisement again and restarts negotiation, and the console's `milan_phy` names the reason NOCOMMON.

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

- `sw/firmware/ctrl/test/test_plat_phy.cpp`: P12 (a 10/100 PHY's advertisement, written, restarted and read back, registers 9 and 10 untouched), P23 (its forced modes published down), and P43 (a sweep of 10/100 PHYs over registers 0 and 5 and dropped writes: every published word is link down or 100BASE-TX full duplex).
- `sw/firmware/ctrl/test/test_plat_boot.cpp` L10: the composed platform on a PHY held at 10 Mb/s never publishes the link, never raises the effective link, sends no MRPDU and sets no licence for a partner's Listener Ready; the same PHY at 100BASE-TX full duplex declares and sets the licence.
- `sw/firmware/nvm_hosttest/phy_host.c`: the release poll's 10/100 advertisement and its forced and negotiated 10 Mb/s links.
- `sw/firmware/ctrl/test/plat_mutants.py` and `sw/firmware/nvm_hosttest/test_phy_firmware.py` plant each rule's defect and require its named check to fail.

## Not covered

- The all-fabric placement's release poll still publishes a 100 Mb/s half-duplex link that a 10/100 PHY forms by parallel detection. THE FULL DUPLEX RULE (#1032) is the split placement's alone.
- The hardware does not read the negotiated rate. The floor is the firmware's publication, so a fabric with no firmware owner of the PHY keeps its word's reset value.
