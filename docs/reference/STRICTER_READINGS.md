# Stricter and narrower readings

This page registers each deliberate narrower reading of a clause.

Each row gives the clause, its allowance and the choice.

The maintainer decided these readings on 2026-11-05.

## Contents

- **[How to read the rows](#how-to-read-the-rows)** -- What each column states.
- **[Station identity](#station-identity)** -- Locally administered prototype addresses and the builder warning.
- **[Link speed](#link-speed)** -- 1000BASE-T full duplex; 100BASE-TX deferred.
- **[The certification_version field](#the-certification_version-field)** -- `0.0.0.0` for a device that passed none.
- **[gPTP readings](#gptp-readings)** -- Announce aging, late Pdelay responses and clockAccuracy.

## How to read the rows

- **Clause** cites the governing text by number.
- **The clause allows** states what it permits or requires.
- **The board does** states this end station's behaviour.
- **Why** gives the reason for the choice.
- **Where**, a bullet under each table, names code and tests.
- **Reading** names each gPTP row's behaviour.
- **At the pinned processor** states the current gitlink's behaviour.

A reading found later is added here, with its clause.

## Station identity

[#840](https://github.com/kebag-logic/milan-fpga/issues/840) item 1 gives each prototype a locally administered address.

| Clause | The clause allows | The board does | Why |
|---|---|---|---|
| IEEE 802-2014 8.2 and 8.4 | A universally administered address (U/L bit 0) or a locally administered one (U/L bit 1) | AX7101 `02:4B:4C:4B:4C:01`, Arty `02:4B:4C:4B:4C:02`, both with the U/L bit set | No owned MA-L, MA-M or MA-S block exists yet |
| IEEE 802.1AS-2011 8.5.2.2.1 | A clockIdentity mapped from an EUI-48 the organization owns | clockIdentity `024B4CFFFE4B4C01` and `024B4CFFFE4B4C02`, still mapped from the MAC | One identity source per board |
| IEEE 1588-2008 7.5.2.2.2 | An OUI whose two least significant first-octet bits are both 0 | The U/L bit is 1 | The same prototype limitation |
| IEEE 1722.1-2021 6.2.2.7 | An entity_id the vendor assigns, which can be computed from the MAC | entity_id `024B4CFFFE4B4C01` and `024B4CFFFE4B4C02`, computed from the MAC | Unique on the bench; the boards differ in the last octet |

This is a prototype limitation, not a stricter reading.

- These addresses are not IEEE-assigned EUI-48 values.
- A production build needs an owned MA-L, MA-M or MA-S.
- No octet of either EUI-64 identity is `00`.
- The builder gate refuses any zero identity octet.
- The builder warns when the U/L bit is set.
- The warning goes to stderr; the build still completes.
- Where: `configs/endstation_*.yaml` and `identity_warnings()` in `sw/builder/endstation_builder.py`.
- Tested by gate `test_station_mac_ul_bit_warns` in `sw/builder/test_builder.py`.

## Link speed

[#1032](https://github.com/kebag-logic/milan-fpga/issues/1032) adds a 100 Mb/s AX7101 mode.

That mode is deferred to [#1058](https://github.com/kebag-logic/milan-fpga/issues/1058).
Shipping images advertise 1000BASE-T alone.

That mode advertises both, full duplex only.

Its gPTP plane applies a latency pair at each speed.

The 100 Mb/s pair's instrument zero is derived.
It is the tap's stated delay plus a cable term.

[#1037](https://github.com/kebag-logic/milan-fpga/issues/1037) measures it through a direct cable.

The [gPTP plane](../design/GPTP_PLANE.md#one-bus-at-both-speeds) derives the 100 Mb/s pair.

| Clause | The clause allows | The board does | Why |
|---|---|---|---|
| IEEE 802.1BA-2011 6.5 d) | Any medium of 100 Mb/s or more in an AVB domain | 1000BASE-T full duplex; also 100BASE-TX in the deferred mode (#1058) and on the retired Arty's 10/100 PHY; never 10 Mb/s (#1135, [the link-rate floor](../limitations/LINK_RATE_FLOOR.md)) | Shipping images run the MAC at 1000 Mb/s alone |
| IEEE 802.3-2022 28.2.4.1.3, Table 28B-1 | Any supported ability in register 4 | Register 4 carries 100BASE-TX full duplex alone in the deferred mode and on a 10/100 PHY, and no 100 Mb/s ability otherwise | No half duplex and no 10 Mb/s |
| IEEE 802.3-2022 Table 40-3 | 1000BASE-T full duplex, half duplex, or both, in register 9 | Full duplex only | The MAC is full duplex only |
| IEEE 802.3-2022 40.5.1.2 | A manual or automatic MASTER-SLAVE configuration | Automatic; the port type flips after a configuration fault | Two single-port PHYs faulted on the bench |
| IEEE 802.3-2022 22.2.4.1.7 | A restart of auto-negotiation through bit 0.9 | A restart after each repaired write | 28.2.4.1.3 asks for a renegotiation after a change |

A partner with neither full-duplex mode gets no link.

A half-duplex result is a fault: the poll negotiates again.

`MAC_STATUS` then reports the link down, so the fault is visible.

The console's `milan_phy` names the reason.

The AX7101 verifies changed rates. Inconsistent reads [hold the link down](../design/GMII_MII_MODE.md#link-and-recovery).

The all-fabric placement's release firmware is narrower still.

It advertises 1000BASE-T full duplex alone, as #840 set.

Neither placement publishes a link below 100 Mb/s (#1135).

A 10/100 PHY advertises 100BASE-TX full duplex alone.

A 10 Mb/s link is published as down.

- Where: `sw/firmware/ctrl/plat/ctrl_plat_phy.c`, and `phy_advertise_gigabit_only()` and `phy_advertise_100_full_only()` in `milan_baremetal.c`.
- The [split platform's README](../../sw/firmware/ctrl/plat/README.md#the-phy) describes the poll.

## The certification_version field

[#840](https://github.com/kebag-logic/milan-fpga/issues/840) item 3 keeps `certification_version` at `0.0.0.0`.

| Clause | The clause allows | The board does | Why |
|---|---|---|---|
| Milan v1.2 5.4.4.1, Figure 5.4 | The version the PAAD-AE passed, as four 8-bit numbers, or 0 when it passed none | `0.0.0.0` in every GET_MILAN_INFO response | By decision, the device has passed none |

The clause itself sets zero for such a device.

It is recorded here as a deliberate choice.

The field belongs to the GET_MILAN_INFO response, not a descriptor.

- Where: `MILAN_CERT_VERSION` in the protocol processor's AECP microprogram generator.
- Tested by check M2 of the protocol processor's pp_top harness.
- Also by `tests/features/aecp_response_contract.feature`, against the model.

## gPTP readings

[FPGA-gPTP #100](https://github.com/Mister-M-alt/FPGA-gPTP/issues/100) items 3 to 5 are deliberate stricter readings.

Its items 1 and 2 are defects, tracked there.

They merged in FPGA-gPTP main `1616fc8f`, PR #101, which [#843](https://github.com/kebag-logic/milan-fpga/issues/843) pinned.

[FPGA-gPTP #106](https://github.com/Mister-M-alt/FPGA-gPTP/issues/106) sends the aged port's mastership at that instant.

It merged in FPGA-gPTP main `1213ac5b`, PR #108, which [#994](https://github.com/kebag-logic/milan-fpga/issues/994) pins.

| Reading | Clause | The clause allows | The board does | Why | At the pinned processor |
|---|---|---|---|---|---|
| Announce aging at the instant | Milan v1.3 4.2.6.2.3, Table 4.2; IEEE 802.1AS-2011 Figure 10-13, as Cor1 changes it | announceReceiptTimeout of at most 4.5 s, with no minimum (#1086). Figure 10-13 guards CURRENT to AGED with `!rcvdMsg`, but does not order PortAnnounceReceive setting `rcvdMsg` against the expiry instant | An Announce arriving exactly at the expiry does not refresh the port; the timeout fires first. With a 1 s interval, Announces 3.0 s apart age the port | 3.0 s lies inside Table 4.2. Such a gap is outside Table 4.1's 1500 ms Announce maximum | Graded: an Announce in the deadline's millisecond ages the port first, and the port re-elects right after it. Since `1213ac5b` the handler that takes the grandmaster role sends its first Announce, so with transmit credit a master Announce leaves before that re-election (#106) |
| Late Pdelay responses | Milan v1.2 4.2.6.2.6; IEEE 802.1AS-2011 B.2.3, 11.2.15.1.10, Figure 11-8, 11.5.3 | A turnaround of at most 10 ms (B.2.3), relaxed by 50% to 15 ms. Later responses may or may not be processed, and "should not" clear asCapable | A Pdelay_Resp and Pdelay_Resp_Follow_Up pair later than 15 ms counts as a lost response. Above allowedLostResponses, which is 3, asCapable becomes FALSE | "Should not" is a recommendation, and the board takes the stricter path | A response whose t4 - t1 exceeds 15.006181 ms counts as lost (`PD_LATE_NS_C`); one at the bound is kept |
| clockAccuracy | IEEE 802.1AS-2011 8.6.2.3; IEEE 1588-2008 7.6.2.5, Table 6 | The value reflecting the LocalClock and ClockSource, or 0xFE when that is unknown | A build parameter, set per board. The AX7101 announces 0x22, accurate to within 250 ns. The Arty's oscillator is not characterised, so it announces 0xFE | The decision. 7.6.2.5 asks for an estimate behind any claimed value | The builder passes each config's `gptp.clock_accuracy` to `--clock-accuracy`. AX7101 0x22, Arty 0xFE |

- The 15 ms bound is 10 ms relaxed by 50%.
- A build claiming 0x22 owes that oscillator characterisation.
- The processor issue's harness rows are the executable evidence.
- The `milan_dp` legs grade 0x22 and 0xFE on the wire.
- Builder gate 26c grades each config's image.
