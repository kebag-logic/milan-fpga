<!-- SPDX-FileCopyrightText: 2026 Kebag Logic -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->

# gPTP in firmware

On the optimisation line, gPTP runs in the split firmware.
The owner decided it on 2026-11-21 ([#872](https://github.com/kebag-logic/milan-fpga/issues/872)).
The fabric gPTP plane is removed there; the hardware timestamps and the PHC stay in fabric.
This page is the design of [#884](https://github.com/kebag-logic/milan-fpga/issues/884) and #665 F6 on that line.
The product line keeps the [fabric plane](GPTP_PLANE.md) until the gPTP qualification passes.
Software gPTP is documented for two harts only: on the split's one hart its points are reported, not held ([Service bounds](#service-bounds)).

## Contents

- **[Ownership](#ownership)** -- What leaves the fabric, what stays, and who owns each piece.
- **[The timestamp unit](#the-timestamp-unit)** -- The two stamp points, the reconstruction and its guards, the record FIFO.
- **[Contract 2.5](#contract-25)** -- The gptp channel and its ingress trailer, the TIMESTAMP event and the narrowed gPTP publication.
- **[The firmware port](#the-firmware-port)** -- One IEEE 802.1AS end station an interface, behind a HAL, and its place in the platform image.
- **[Memory](#memory)** -- What gPTP in firmware costs each image, and the ledger entries that hold it.
- **[Why not flexPTP as it is](#why-not-flexptp-as-it-is)** -- The measured reasons for a fixed-point core.
- **[Service bounds](#service-bounds)** -- What each gPTP path is held to, and what is provisional.
- **[Verification](#verification)** -- The benches, their planted defects and the closed loop.
- **[Open items](#open-items)** -- What is left on this line, and what the owner decides.

## Ownership

| Piece | Owner on this line | Where |
|---|---|---|
| BMCA, Announce, Sync and Follow_Up, Pdelay, asCapable, the servo | Firmware, one port an interface | `sw/firmware/ctrl/gptp/gptp.c` |
| The mailbox adapter: channel, events, ticks, publication | Firmware | `sw/firmware/ctrl/gptp/gptp_mbx.c` |
| Ingress and egress stamps of event messages | Fabric timestamp unit | `hdl/ieee8021as/gptp_tsu/KL_gptp_tsu.sv` |
| The launch observer on the MAC's transmit stream | Fabric, unchanged | `hdl/ieee8021as/gptp_plane/KL_gptp_gmii_launch.sv` |
| The PHC: counter, rate, step, settime | Fabric, the CSR's PTP block (REQ-PTP-01..04) | `timestamp_counter`, `ptp_csr_sync` |
| The consumers: clock validity, GM counters, AVB_INFO, AS_PATH | Fabric, unchanged, fed by the firmware's publication | `milan_datapath.sv`, `g_gptp_sw` |

`milan_datapath` selects the owner at elaboration.
`GPTP_PLANE_EN_P` keeps the fabric plane.
`GPTP_SW_EN_P` builds the timestamp unit in its place, split placement only.
`milan_soc.py --sw-gptp` selects it; the image's gPTP owner is then `software`.

Milan v1.2 8.3.4 runs one gPTP time-aware end station an AVB interface, with no bridge between them.
So each AVB interface has its own PHC and its own timestamp unit, one of each a MAC ([#884's ruling of 2026-11-21](https://github.com/kebag-logic/milan-fpga/issues/884#issuecomment-7067495546), item 5).
The [stream engines](MARK_II_STREAM_ENGINES.md) already plan one PHC a port.
The closed loop builds both, a PHC, a launch observer, a timestamp unit and a control tap an interface, and locks each port to its own grandmaster ([Verification](#verification)).
A one-interface split SoC builds one of each. At the shapes that ship two interfaces, `milan_soc.py --ctrl-interfaces 2` builds a second MAC with its own PHC and timestamp unit ([second MAC](SECOND_MAC.md), design (a), #962).

## The timestamp unit

The unit keeps the plane's stamp points and corrections exactly.
So the plane's published digital bound still holds: ±11.2 ns on GMII, ±12.6 ns on MII.

| Direction | Stamp point | Correction |
|---|---|---|
| Ingress | The PHC on the edge the first tap beat is accepted | Less `INGRESS_LAT_NS_P` |
| Egress | The PHC on the edge a launch record lands | Less the derived 426 ns (GMII) or 3,770 ns (MII), plus `EGRESS_LAT_NS_P` |

An egress record is a measurement only when the frame was whole.
Its cycle distance must be the expected one, with no abort.
The PHC's trajectory must also be inside the model for the whole window.
That guard and the 200 ppm addend envelope are `KL_gptp_txret`'s, carried over.
Every other event-message launch is a record with `OK` clear, counted at `GPTP_DROPE[31:16]`.

What leaves with the plane is the positional ledger.
The firmware pairs each record with its own frame by messageType and sequenceId.
So the unit seals the observer at one generation and re-seals after an observer reset.

The unit's FIFO holds egress records only, 32 a port, more than the 15 frames the gptp channel's transmit ring holds.
A record it cannot hold is counted at `GPTP_DROPW[31:16]`.
A port's event messages run at about twelve a second, so it never fills in service.

An ingress stamp leaves the unit at the frame's last beat, `rx_stamp_o` with `rx_event_o`, and rides with its frame ([the trailer](#contract-25)).

## Contract 2.5

Minor 5 only adds, by the contract's own rule.

| Item | What it carries | Clause |
|---|---|---|
| Channel `gptp`, id 5 | Untagged frames to `01-80-C2-00-00-0E`, EtherType `0x88F7`, both ways; a burst of 7 an interface, one every 10 ms (derived in `mailbox.yaml` from the worst legitimate coincidence of the seven 802.1AS message kinds in one refill window, #884's ruling of 2026-11-22, item 1); each received record ends in an eight-octet trailer | IEEE 802.1AS-2020 11.3.4, 11.3.5 |
| Event `TIMESTAMP`, value 9 | One egress record: sequenceId, messageType, OK, 64-bit ns | IEEE 802.1AS-2020 11.3.9 |
| Publication `GPTP_*`, 3 words an interface | `GPTP_GM_LO`, `GPTP_GM_HI`, `GPTP_STATE` (domain, asCapable, the synchronization verdict, slew, `DISC`, `GEN`) | Milan v1.2 5.4.2.23, Table 5.22 |

**The trailer.** `KL_ctrl_split` (`GPTP_P`) appends the frame's ingress stamp after its last byte, most significant octet first, or all ones when the frame is no event message.
The stamp is taken at the last beat into a stamp FIFO of 64 entries that moves in step with the frame FIFO.
So a frame the mailbox admits carries its own stamp, and a frame it refuses takes its stamp with it: no stamp of a delivered frame is lost however a burst exceeds the channel's admission (ruling item 2).
A gPTP frame that finds the stamp FIFO full is refused at its second beat and counted with the tap's drops.
The adapter reads the trailer, hands an event message's stamp to its port, then the frame without it.

TIMESTAMP is the one event that is not coalesced.
Each record is a measurement, so each is posted once, in the order it was timed.
`KL_mbx_cdc` returns a credit when KL_mbx takes it, so none is overwritten.
The event names no hart: contract 2.6 routes it, with LINK, to gPTP's hart.

**The narrowed publication** (ruling item 7). Under `--sw-gptp` the datapath's consumers read only what fabric logic needs: the grandmaster for the clock validity and the GM counters, asCapable and the verdict for the clock validity, `DISC` for its discontinuity pulse.
The parent, the peer delay and the path trace are no longer published; their CSR reads are zero under `--sw-gptp` ([register map](../reference/REGISTER_MAP.md)).
The firmware writes `GPTP_GM_LO`, `GPTP_GM_HI`, then `GPTP_STATE` with `GEN` moved.
`KL_mbx_cdc` copies the three into its committed bank the cycle after `GEN` moves and crosses that bank, never the live words.
So a word the firmware writes after a commit reaches no delivered snapshot, however long the crossing before it is in flight.
A commit made while one crosses is crossed next; one a later commit overtakes before the crossing is free is not crossed, the later one being whole.
The host model takes its snapshot at the same write (`mbx_model.c`), and `tb/verilator/mbx/tb_cdc_pub.sv` holds the RTL to both.
The words leave KL_mbx on one port, `pub_gptp_o`, and the datapath decodes them onto the plane's own `gptp_pub_*` nets.

GET_AVB_INFO's gPTP fields and GET_AS_PATH are answered by the firmware from the snapshot it published last (`gptp_mbx_snapshot`, `aecp_face_gptp`).
So an answer is the publication the datapath holds, its GEN's state.
The datapath's AVB_INFO and AS_PATH change detectors are off under `--sw-gptp`; the adapter raises both changes to the AECP owner itself (Milan v1.2 Table 5.22).

## The firmware port

`struct gptp_port` holds one port's whole state; nothing is global.
The two ports of a redundant entity are two instances.

It implements the time-aware end station of IEEE 802.1AS-2020 clauses 10 and 11:

- Peer delay as initiator in every state and as responder (11.2.19, 11.2.20).
- neighborRateRatio over four exchanges, a median of three delays.
- Peer delay runs on the LocalClock 802.1AS takes as never stepped (11.2.19.3.3): the PHC less every step the servo has applied to it.
  The port's own t1 and t4, and the t2 and t3 it reports to a peer, are taken on it, so a step of either of two such ports, of any size, moves no rate window and no turnaround, and asCapable holds across it at turnarounds up to 10 ms.
  A step also voids the exchange in flight and completes no response the port owes, whose stamps are the old time.
- For a peer that stamps on a stepped PHC instead: a window whose ratio lies further from 1 than two in-tolerance clocks can (2^-12, 244 ppm; B.1.1) holds the step, so it restarts and the last good ratio stays in use.
  That catches a step larger than about 0.7 ms over a window of three seconds; a smaller one can reach the delay at a long turnaround.
  A turnaround longer than its round trip is no measurement.
- asCapable after two good exchanges with a measured rate (Milan v1.2 4.2.6.2.4).
- The fifth lost response clears it (allowedLostResponses 3); 800 ns is the threshold.
- The Pdelay_Req cease after three successive requests each answered from more than one clock identity, whenever in the request's interval the second answer comes; a link edge or five minutes end it (Milan v1.2 4.2.6.2.5).
  Any second response to a request clears asCapable when it is received (10.2.5.1 c), not when its exchange completes, which a missing Follow_Up or the cease would prevent.
- The BMCA of a one-port end station with path trace (10.3); receipt timeouts (Milan v1.2 Table 4.2).
  The sync receipt timeout restarts only when a Sync and its Follow_Up are consumed as a pair (10.2.8.2.1 c), never on a Sync alone.
- Two-step Sync and Follow_Up as slave and as grandmaster, Announce each second.
  A Follow_Up without its information TLV, or with one cut short or malformed, is refused (11.4.4.1, 11.4.4.3).

Every constant is the fabric engine's protocol table, value for value.

The servo keeps the engine's policy: 20 µs link-up and 100 µs locked step thresholds.
It also keeps the 200 ppm clamp and the slew-active level of gptp-processor #75.
Its PI gains are derived from the PHC's clock and the Sync interval.
Both closed-loop poles sit at 0.6 a pair.
The second pair after a step seeds the integrator with the measured frequency error.

The port uses no floating point and no heap.
It divides 64 bits only on slow paths, by shift and subtract.
The split image refuses libgcc's 64-bit divides on the RV32IM hart.

The HAL is three calls: send a frame, adjust the rate and step the time.
Time enters through `gptp_port_tick`, not the HAL.
On the split, `gptp_mbx.c` sends on the gptp ring and the PHC is the CSR's PTP block.

The adapter binds the gptp channel, an event sink and a centisecond, and no poll.
Each of the three publishes the port it ran, in the pass that ran it, so a pass that runs none of them costs nothing (#884).
The platform's poll table is full besides (eight of eight), so the adapter could take no slot there.

**In the platform image.** `ctrl_plat_image.py --with-gptp` builds `plat/ctrl_plat.c` with `CTRL_PLAT_GPTP`: one port an interface, each the EUI-64 of its interface's MAC (IEEE 802.1AS-2020 8.5.2.2), bound after the saved-state store's centisecond and before the mailbox opens.
Its PHC is the PTP block: the rate is `PTP_ADJ`'s signed addend, a step is `PTP_OFFSET`'s delta at `PTP_CMD`'s adjtime strobe, and the PHC's rate is read from `PTP_INCR`'s reset value, the true clock period, without a divide (`ctrl_plat_csr.c`).
A one-interface datapath has one PTP block, interface 0's. A two-interface one has a block an interface, the second at `0x560` (`PTP1_P`), and port i steers block i, `CTRL_PLAT_CSR_PTP_STRIDE` past the first (#962).
This is the image an SoC built `--sw-gptp` carries. An image without the flag excludes the firmware gPTP owner.
The shared hot-list relearn changes code layout in both image variants.
Measured by `plat_ledger.py` before the relearn at `a6323318` and after it at `631dc544`, the plain 1x1/1if platform image's `rom` grows from 126,632 to 126,640 B and the plain 8x8/2if image's from 140,952 to 140,960 B; their `sram` and RAMB36 allocations are unchanged ([platform memory](SPLIT_CONTROL_MEMORY.md#5-fit)). On `dev-soft-core-optimisation` `287bf06f` merged, the relearn moves them from 132,744 to 132,752 B and from 147,512 to 147,520 B, again with no tile moved.

## Memory

Ruling item 4 accepts the gPTP ports' memory at 8x8 and above as debt with a ledger entry; fit and timing gate it ([split control memory](SPLIT_CONTROL_MEMORY.md#3-named-refusals)).

| Image | Without gPTP, RAMB36 | With gPTP, RAMB36 | Ledger entry |
|---|---:|---:|---|
| The size fixture's 8x8, one interface (the harness's `8x8-1if`) | 59.0 | 62.0 | `8x8-one-interface-gptp` |
| The size fixture's 8x8, two interfaces (the harness's `8x8`) | 62.5 | 66.5 | `8x8-two-interfaces-gptp` |
| The platform's 8x8, one interface (the `--sw-gptp` build's) | 61.0 | 64.5 | `platform-8x8-one-interface-gptp` |

A port adds about 12 KB of `rom` and 1 KB of `sram`. The figures are measured on `dev-soft-core-optimisation` `287bf06f` merged; there the size fixture's two-interface image takes 4.0 tiles with gPTP, half a tile more than the 3.5 measured on the line's earlier base.

Fit and timing at 8x8/1if, routed at `336ed581` (Vivado 2026.1, the train's recipe, the `--sw-gptp` SoC with the platform's gPTP image at 64.5 RAMB36): 39.7k LUT, 48.2k FF, 100.5 of 135 block RAM tiles and 7 DSP.
All three placement directives meet #818's floor at every signoff corner: AltSpreadLogic_high, the best, at WNS +0.192 ns and WHS +0.036 ns; ExtraTimingOpt at +0.186 ns and +0.036 ns; ExtraPostPlacementOpt at +0.073 ns and +0.036 ns.
At 1x1/1if on AltSpreadLogic_high it routes at 27.2k LUT, 37.7k FF, 82 tiles and 7 DSP, at WNS +0.023 ns, under the floor's +0.030 ns; its worst path is a reset fanout into the AAF packetizer, with no gPTP cell on it.
Before the merge, at `a6323318`, the 8x8/1if route was 38.1k LUT, 45.9k FF, 95.5 tiles and 5 DSP.
The plane, routed at `40bd7738` with the same recipe (ExtraPostPlacementOpt, its image without gPTP at 58.5): 43.2k LUT, 51.3k FF, 11 DSP, the same 95.5 tiles, WNS +0.139 ns.
Against that earlier head the firmware's ports saved about 5.1k LUT, 5.4k FF and 6 DSP of fabric for 3.5 tiles of memory; the plane is not routed at `336ed581`, so the saving at this head is not measured.
Contract 2.5 itself costs every image a little: the gptp channel's table entries, the TIMESTAMP event and the face's answer port. On `287bf06f` merged that is 168 to 208 B of `rom` an image and 64 B of `ctrl_plat` at the two-interface points, which re-measures the platform's 8x8 two-interface entry at 65.5 ([platform memory](SPLIT_CONTROL_MEMORY.md#3-named-refusals)).

## Why not flexPTP as it is

The owner chose flexPTP on #640 for this function.
Its `gptp` branch was measured for the split ISA.
That build is RV32IM, `-Os`, OS-less, every port hook stubbed.

| Property | flexPTP `gptp` branch | This port |
|---|---:|---:|
| Text, bytes | 41,848, before soft-float and libm | 11,674 |
| Static state | 9,525 B, one global instance | 0; about 1 KB a port, the caller's |
| Floating point | `double` and `float` in the servo, rate ratio and BMCA; `exp`, `log2`, `llround` | none |
| Ports | one (`gPtpCoreState`) | one instance an interface |

The split hart has no FPU and its image links no libm.
Two ports would need a donor change to flexPTP's global state.
So this line ports a minimal fixed-point core behind the same HAL.
flexPTP's 802.1AS decisions informed it: asCapable rules, the delay median, the rate window.
Adopting flexPTP itself instead is an owner decision.

## Service bounds

NFR-SCOUT-03 requires each gPTP path to state and test its firmware service bound.
The 10 ms bound and THE SHARE of 2.0 ms are kept by [#884's ruling of 2026-11-21](https://github.com/kebag-logic/milan-fpga/issues/884#issuecomment-7067495546), item 1.
The turnaround's 10 ms is IEEE 802.1AS-2020 B.2.3's: a time-aware system's pdelay turnaround time should be less than or equal to 10 ms (B.2.3 of the 2011 edition states it as a shall).

**Software gPTP needs the second hart** ([#884's ruling of 2026-11-29, 17:07](https://github.com/kebag-logic/milan-fpga/issues/884#issuecomment-7270139470), item 5, its option (iii); [#872](https://github.com/kebag-logic/milan-fpga/issues/872)).
On the split's one hart, the image built `--with-gptp` misses THE SHARE at 8x8/1if and, at 8x8/2if, serves its last gptp record past 10 ms, so this line documents gPTP in firmware for two harts only.
Its points are reported below, not held; the plain images, their rows and their ledgers are unchanged.
- **At 8x8/1if** two work passes exceed THE SHARE, 2.111 and 2.062 ms, in `srp-register-both` and `srp-register-both-owed`.
  They are SRP passes: the gPTP adapter runs 75 cycles in each.
  The same passes of the plain image at the same head take 1.921 and 1.845 ms; the gPTP image's layout makes SRP's code (`mrp_mad`, `msrp`, `ctrl_mem`) about 19,000 cycles dearer.
- **At 8x8/2if** the last gptp record released under the composed load is served in 11.581 ms, past 10 ms: the largest over the 86 groups the leg grades. The 24 `backlog-adp@verify` windows it refuses (below) carry no gptp figure, and at 8x8/1if the leg's largest, 9.555 ms, is in that family (`backlog-adp@verify-7`).
  Sixteen passes exceed THE SHARE, up to 4.370 ms, all in the SRP registration groups and `aecp-largest-notice`.
  The plain image at the same head exceeds it in the same sixteen passes, up to 3.671 ms, and so does dev-soft-core-optimisation `287bf06f`, up to 4.025 ms: their number and groups are the base's, and the gPTP image's are up to 0.70 ms longer (4.370 against 3.671 ms).

Measured at `336ed581` on the harness's full legs, every group its default arm makes, 125 at 8x8/1if and 110 at 8x8/2if:

| Path | Bound | Basis | 8x8/2if | 8x8/1if |
|---|---|---|---:|---:|
| Pdelay_Req received to Pdelay_Resp committed | 10 ms | IEEE 802.1AS-2020 B.2.3; Milan v1.2 4.2.6.2.6 tolerates 15 ms | 0.398 ms | 0.244 ms |
| A gptp record under the composed load, last released | 10 ms | the gptp family | **11.581 ms**, over the 86 graded groups | 9.555 ms |
| Sync egress stamp to Follow_Up committed | 125 ms | followUpReceiptTimeout, Milan v1.2 Table 4.2 | one pass | one pass |
| The worst work pass of any group | THE SHARE, 2.0 ms | `share.py` | **4.370 ms** | **2.111 ms** |
| Work passes over THE SHARE | none | `share.py` | **16** of 301,286 | **2** of 391,945 |

The images are built `--with-gptp` and planned at their ledgered points; the CPU is the split's, at 100 MHz.
The `gptp` family stays out of THE SHARE, which remains the approved T_svc over ten passes.

A row's defined load covers the channels its image opened, read from the image's `FILTER_EN` write.
An image without gPTP opens five, so every existing row is unchanged; a gPTP image's windows also carry the gptp channel's admitted burst, seven Pdelay_Req records an interface, its dearest ([the harness](../../tb/verilator/ctrl_service_budget/README.md#markers-and-grading)).

**THE ADMISSION** ([`ctrl_loop.h`](../../sw/firmware/ctrl/loop/ctrl_loop.h)).
On the merge with dev-soft-core-optimisation `287bf06f`, one work pass of `backlog-owed` in the gPTP image at 8x8/1if took 2.067 ms, over THE SHARE.
Its trace shows two gptp records after the AECP drain, about 0.14 ms each.
- The gptp channel states the cost of one record, 400 us ([`gptp_mbx.h`](../../sw/firmware/ctrl/gptp/gptp_mbx.h), `GPTP_MBX_RECORD_US`). It is a measured figure, not a proven bound: the heaviest pass's gPTP work where the port runs alone at its defined load, 39,859 cycles at `d2df1a3f`, rounded up. The divide's later change only made that work cheaper.
- The loop takes any cost as stated and refuses none. A cost of THE SHARE or more would starve its channel, so `gptp_mbx.c` holds its constant under THE SHARE by a static assertion.
- That channel is tier 1's last, out of the rotation. It is served only in a pass whose first channel, AECP's, left no record it would take, whatever the other tier-1 channels left, once their takes are done, its due (THE TICK) and no more.
- Each of its records starts only while the pass's remaining share, THE SHARE's deadline less the clock, holds that cost. Otherwise the record waits, its channel's bit kept, for a later pass.
- A waiting record has no aging bound, by [#884's ruling of 2026-11-29, 17:07](https://github.com/kebag-logic/milan-fpga/issues/884#issuecomment-7270139470), item 3, which also orders the channel served last: it waits while the passes before it are full, and the full legs measure that wait (the record rows above).
- A take of its full due ends with its channel's bit kept, as any take that ends on its limit, even when it emptied the ring. THE DRAIN's channel, SRP's, then waits for the next pass.
  Passes that each take the full due defer it again, so its wait lasts while the gptp channel holds a due a pass, which that channel's rate bucket bounds: a burst of seven records an interface, refilled one every 10 ms (`mailbox.yaml`), taken at a due of two a pass, one in a pass that dispatched a centisecond.
- Served last, the admission reads what the pass has really left. Read in the rotation, before the other channels' unconditional dues, it let a held row stand 0.68 ms above the plain image's.
- A stated channel that is tier 1's first or THE DRAIN's keeps its tier, whose take reads the admission. No shipped image states one; the port arm's L29b holds the rule.
- Only an image built with gPTP compiles it (`CTRL_LOOP_ADMISSION`), so every plain image is byte-identical to the one before it.
- The port's 64-bit divide (`gptp.c`, `udiv64`) shifts by one bit at a time, so it no longer calls the runtime's variable shifts `__lshrdi3` and `__ashldi3`. That saves about 4,700 cycles a divide. One variable shift stays: the servo's interval (`servo_pair`) calls `__ashrdi3` once per Sync and Follow_Up pair.

In each group's worst pass over THE SHARE, at either point, the gPTP adapter runs at most 170 cycles, so no gptp record is in it.
The admission cannot bound those SRP passes, whose growth is the layout's.

**The held rows at 8x8/1if**, reported: a gptp record that waits for a later pass delays what follows it, and so does a take of the gptp channel's full due, which leaves THE DRAIN's channel for the next pass. So the rows the egress decides stand higher with gPTP than without.
The plain image's rows are within its ledger ([`egress_ledger.py`](../../tb/verilator/ctrl_service_budget/egress_ledger.py)); the gPTP image's five owed rows are past it.

| Row the egress decides (8x8/1if) | Plain image, ms | Built `--with-gptp`, ms | Above plain, ms | Plain ledger, ms |
|---|---:|---:|---:|---:|
| `backlog.owed.if0` | 64.07340 | 64.37793 | +0.30453 | 64.31 |
| `backlog.owed_behind0.if0` | 64.29531 | 64.62570 | +0.33039 | 64.51 |
| `backlog.owed_behind1.if0` | 64.55101 | 64.87111 | +0.32010 | 64.71 |
| `backlog.owed_behind2.if0` | 64.78121 | 65.11842 | +0.33721 | 64.91 |
| `backlog.owed_behind3.if0` | 65.00950 | 65.36434 | +0.35484 | 65.11 |
| `backlog-owed.service.acmp.last.if0` | 62.92797 | 63.15150 | +0.22353 | 63.29 |
| `backlog-owed.service.aecp.last.if0` | 62.96283 | 63.19210 | +0.22927 | 63.23 |

**What the harness refuses in the gPTP image**, reported with its points:
- **GET_AS_PATH**, at both points: `answers.aecp_statuses` states it refused ENTITY_MISBEHAVING, the harness's datapath leaving the face's window unanswered. The gPTP image answers it SUCCESS from the adapter's snapshot ([`gptp_mbx.h`](../../sw/firmware/ctrl/gptp/gptp_mbx.h), THE PUBLISHED SNAPSHOT), as designed.
- **The save's verify windows, at 8x8/2if**: the 24 `backlog-adp@verify` groups are refused, each window opened outside its save's verify phase, so none is graded. The plain image grades the three of them run on it (`verify-0`, `verify-aged1-0`, `verify-aged2-0`).
- **`aecp.register_burst` at 8x8/2if**: no start, in both images.

**The layout** (before the merge with `287bf06f`).
Before the relearn, the AECP row was 62.182 ms at `a6323318`, over its figure by 0.022 ms.
The port's code had grown 196 B ahead of `gptp_mbx.c`, and its state by the LocalClock's 8 B.
`gptp_mbx.c` was unchanged and ran in as many passes, yet its cycles over `backlog-owed`'s passes at 8x8/1if rose from 149,287 to 214,320: the cost of where that image placed it against the CPU's caches.
That moved the phase at which the egress hold releases against the passes, and the pass that sends AECP's last record ended 0.100 ms later.
[#884's ruling of 2026-11-22](https://github.com/kebag-logic/milan-fpga/issues/884#issuecomment-7084113326) kept the figure and required the hot list relearned by its recorded procedure with the gPTP ports' and adapter's paths measured into it.
The list was learned so ([`plat/ctrl_split_hot.txt`](../../sw/firmware/ctrl/plat/ctrl_split_hot.txt)), its 15 entries of `gptp.c` and `gptp_mbx.c` then serving the images built with gPTP, which alone compile them; the merge's relearn holds 24.
`gptp_mbx.c`'s cycles over the same passes are now 104,430, and the port's 237,926 (271,145 before).
The relearn reorders the images without gPTP too; at 8x8/1if every held row of theirs is within its figure, the AECP row at 61.840 ms.

## Verification

| Bench | What it proves | Planted defects |
|---|---|---|
| `sw/firmware/ctrl/test/test_gptp.cpp` | The port's clauses on scripted frames; two ports over simulated PHCs, a responder's turnaround up to 10 ms and a step on either side of the link, of any size, inside or across a rate window; the same suite under UndefinedBehaviorSanitizer (the gate's `gptp_ubsan` arm) | 41, `gptp_mutants.py` |
| `tb/verilator/gptp_tsu` | Both stamp points, 426 ns and 3,770 ns, the guard, the seal, the egress FIFO; the trailer read where the mailbox reads it, and an 80-frame flood: 64 kept with their stamps, 16 refused | 24, `tsu_mutants.py` |
| `tb/verilator/milan_dp` (`split-sw`, the suite's last case) | The split datapath built `GPTP_SW_EN_P`: the narrowed words decoded onto the consumers' nets, the detectors off, a commit made while one crosses held whole | the bench's own |
| `tb/verilator/mbx` (`run-cdc-pub`) | `KL_mbx_cdc`'s publication crossing at a datapath clock under and over the mailbox's: every snapshot that lands is one GEN commit's words | 5, `cdc_pub_mutants.py` |
| `sw/firmware/ctrl/test/test_port_loop.cpp` (the `port` arm) | THE ADMISSION, built in as a gPTP image builds the loop: L29, L29b and L29c | 14, `loop_admission_mutants.py`; one, the cap put back, an invariant of the loop's state, not a behaviour |
| `tb/verilator/gptp_sw` | The firmware at two interfaces over the mailbox model and two fabric halves, the loop built as a gPTP image builds it; see below | 15, `gptp_sw_mutants.py` |
| `tb/verilator/gptp_sw` (`make dp`) | The same runs on the product `milan_datapath`, at one interface (`DP_IF=1`) or two; see below | 4, `dp_mutants.py` |
| `tb/verilator/ctrl_service_budget` | The ports' cycles on the split CPU; the turnaround; the share; at 8x8 the composed rows with the gptp burst | the harness's own |
| `tb/verilator/ctrl_split_boot/plat_ledger.py` | The platform image with gPTP linked and planned at its entry | its nine controls |

The closed loop runs the firmware's ports, adapter, loop and driver on the host mailbox model at two interfaces.
Its fabric half, once an interface, is the PHC counter, the launch observer, the timestamp unit and the split's control tap, in Verilator.
Each peer is an independent model with its own clock, a 300 ns link and Milan's intervals.
The loop and the adapter are built as an image with gPTP builds them (`CTRL_IMAGE_GPTP`), so THE ADMISSION is compiled in and the adapter's stated cost is checked. The closed loop binds no clock, so no record waits on the share there; the `port` arm tests that.

- **slave**: each port steps once and locks its own PHC to its own grandmaster within 100 ns by 8 s (about 2.5 s), and the two PHCs stand apart as their grandmasters do.
  Then the published words decode to the snapshot, GET_AVB_INFO and GET_AS_PATH answer the snapshot, and both changes were raised.
  A Pdelay_Req cut short by its last eight octets is refused, not answered; and a grandmaster that falls silent is replaced on its announce receipt timeout, a tick's work, and that change is published.
- **master**: each port is grandmaster and its peer locks to its PHC.
- **flood**: bursts of 32 Pdelay_Req past the channel's admission; the port keeps its lock, the excess is refused or held, and every event message delivered reaches the firmware with its own stamp.
- In every run no pass leaves a port's change unpublished for a later one.

`make dp` runs the same checks on `milan_datapath` itself, built as the split SoC builds it (#962).
Its top is [`tb_gptp_sw_dp.sv`](../../tb/verilator/gptp_sw/tb_gptp_sw_dp.sv).
The PHC writes are the platform HAL's own, as AXI-lite writes into `milan_csr`.
`DP_IF=1` is the one-interface datapath, the reference for interface 0 at two; the two match to the digit.

`STAMPS=1` prints each stamp's error against the PHC at the bench's own instant for its message.
`GPTP_SW_LAUNCH_SHIFT=k` starts each frame of the firmware k eth clocks later on GMII.

The bench's eth and datapath clocks are exact and locked, so the crossing's sampling phase does not average.
That phase is the ±10 ns term of the [plane's digital bound](GPTP_PLANE.md); each launch path fixes it.

| Egress stamp error, ns | Sync | Pdelay_Req, Pdelay_Resp | The peer's link delay, master |
|---|---|---|---|
| `make` (the unit bench) | +22 | +22 | 289 ns |
| `make dp` (the product datapath) | +22 | +26 | 287 ns |
| The unit bench over its five launch phases | 14 to 30, mean 22 | 14 to 30, mean 22 | 285 to 293 ns, mean 289 |

So a lock figure is a reference only on the bench that measured it.
The bench qualification records whether the board's two clocks are locked, and if so this phase on the wire.

## Open items

- The fabric plane stays buildable on this line for the bench's A/B (ruling item 6); its RTL is deleted only after the in-house qualification passes as slave and as grandmaster (ruling item 3). Its suites and `tb/verilator/gptp_txts`, which grades the plane's ledger, move with it.
- Software gPTP in firmware needs the second hart ([#872](https://github.com/kebag-logic/milan-fpga/issues/872)) at every point measured ([Service bounds](#service-bounds)): on one hart the image built `--with-gptp` exceeds THE SHARE at 8x8/1if in two SRP passes, and at 8x8/2if its last gptp record is served in 11.581 ms, past 10 ms, the largest over the 86 groups that leg grades. Until then its points are reported, not held, and no image built `--with-gptp` is a qualified configuration.
- The harness's full legs on an image built `--with-gptp` refuse what it does not yet state for gPTP: GET_AS_PATH answered from the snapshot at both points, and the save's verify windows at 8x8/2if ([Service bounds](#service-bounds)). Both are owed with the two-hart image.
- The split SoC's second MAC, and with it the second PHC and timestamp unit in the product build: #962 (cross-referenced to NFR-SCOUT-05). Round 1 compared a PHC an interface with one LocalClock and a rate stage an interface; design (a) was chosen and round 2 builds it for the two-interface shapes ([second MAC](SECOND_MAC.md)).
- The publication census elaborates the split with the plane; it rules the gPTP ports (`census_split.GPTP_SW_ONLY`). A `GPTP_SW_EN_P` shape is owed before this line merges onward: the census owner rules the rows the sw build ties off, and this line supplies the row list and applies the shape (#884's ruling of 2026-11-22, item 3).
- The rows model counts no gPTP work: `gptp/` links only into a `--with-gptp` image, and no row's image is one.
- The bench qualification of the 802.1AS clauses is owed before this line ships, on a two-hart image.
