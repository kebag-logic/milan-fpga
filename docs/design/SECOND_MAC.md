<!-- SPDX-FileCopyrightText: 2026 Kebag Logic -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->

# Second MAC: a PHC an interface, or one LocalClock

This page is [#962](https://github.com/kebag-logic/milan-fpga/issues/962)'s design note.
Round 1 measured two designs; round 2 builds design a.

Each AVB interface needs its own gPTP end station.
[gPTP in firmware](GPTP_SOFTWARE.md) states why, by clause.

## Contents

- **[The two designs](#the-two-designs)** -- What each adds beside the MAC.
- **[Fabric cost](#fabric-cost)** -- LUT and FF from the pinned Yosys flow.
- **[Timestamp error budget](#timestamp-error-budget)** -- Each design's terms, by clause.
- **[Firmware, mailbox and hart load](#firmware-mailbox-and-hart-load)** -- Each design's software changes.
- **[The prototype](#the-prototype)** -- Design b's conversion, measured.
- **[Recommendation](#recommendation)** -- Design a, and why.
- **[What the choice leaves open](#what-the-choice-leaves-open)** -- The work round 1 left.
- **[Round 2: design a, built](#round-2-design-a-built)** -- Interface 1, for two-interface shapes.

## The two designs

Both add the second MAC and its launch observer.
Both keep one timestamp unit an interface.

| | Design (a): a PHC an interface | Design (b): one LocalClock, a stage an interface |
|---|---|---|
| Clock the units stamp on | Each interface's own PHC, which its servo trims and steps | One free-running LocalClock, never trimmed, stepped or set |
| Each interface's time | The PHC itself | The LocalClock plus the stage's offset R |
| What the servo writes | The PHC's addend and step (`PTP_ADJ`, `PTP_OFFSET`) | The stage's addend and step, the same HAL |
| A stamp reaches the port | As taken | Converted by the firmware into the interface's time |
| Per interface | `ptp_csr_sync`, `timestamp_counter`, `KL_gptp_tsu` | Crossing, `KL_ptp_rate_stage`, `KL_gptp_tsu`, anchor return |
| Once a system | Nothing | `timestamp_counter` as the LocalClock, rate and step paths removed |

The stage's R gains the addend each tick.
A step adds its delta once.

So the interface's time ticks as that PHC would.

Its sketch is [`KL_ptp_rate_stage.sv`](../../syn/ooc/sizing/second_mac/KL_ptp_rate_stage.sv).

Each change latches an anchor on the next edge.
The anchor is the LocalClock and R there.

Between two changes, R is linear in the LocalClock.
So the firmware converts later stamps exactly.

An earlier stamp uses the anchor before.

## Fabric cost

[`measure.sh`](../../syn/ooc/sizing/second_mac/measure.sh) runs `ooc.sh`'s own program.
That is sv2v, then a flattened `synth_xilinx -family xc7`.

[`row.py`](../../syn/ooc/sizing/second_mac/row.py) parses each top's statistics.

| Tool | Version | sha256 |
|---|---|---|
| Yosys | 0.66, the [pinned version](../../syn/yosys/README.md#tooling) | `ec566d8fbb0d24e09ce7ab4e86c55c7169f24097d90611ee354b446925f36b5b` |
| sv2v | v0.0.12, the pinned version | `b29952bc8f400ca90207507db0ff6763263e03d3eec711da80338430ed636b9b` |
| Note | Yosys is the host's packaged 0.66, not the CI-built binary; the version matches the pin | The rows were measured at `f70ab5ed` |

Each sketch prices its CSR face alike.
Each is a plain register file.

| Top (flat; hierarchy-preserving in brackets) | LUT | FF | CARRY4 |
|---|---:|---:|---:|
| (a) one interface: face, crossing, PHC, unit (`sz_a_if`) | 686 (770) | 1,149 (1,149) | 92 |
| (b) one interface: face, crossing, stage, anchor return, unit (`sz_b_if`) | 558 (667) | 1,443 (1,774) | 75 |
| (b) the LocalClock, one a system (`sz_b_lc`) | 103 (466) | 486 (688) | 22 |
| Launch observer, either design (`KL_gptp_gmii_launch`) | 242 (240) | 342 (342) | 12 |
| Part: `timestamp_counter` | 391 | 153 | 38 |
| Part: `ptp_csr_sync` | 8 | 405 | 0 |
| Part: `KL_gptp_tsu` on a PHC's live controls | 263 | 299 | 45 |
| Part: `KL_gptp_tsu` on the LocalClock (`sz_tsu_lc`) | 185 | 236 | 35 |
| Part: `KL_ptp_rate_stage` | 296 | 281 | 46 |

LUT counts include the unit's LUTRAM.
Neither design uses DSP or block RAM.

| Two interfaces, beside today's one | (a) | (b) |
|---|---:|---:|
| Yosys LUT, flat (hierarchy-preserving) | +928 (+1,010) | +775 (+1,270) |
| FF | +1,491 | +2,565 |
| Vivado LUT, by the README's yosys-to-Vivado band | +290 to +660 | +240 to +550 |
| The same shape built at one interface, FF against (a) | 0 | about +780 |

The two instruments disagree on LUT.
Flat favours design b; hierarchy-preserving favours design a.

Design b's saving is constant folding across modules.
Its unit's guard and unused crossing paths fold away.

So on LUT the designs tie, within the spread.
On FF, design a is lower.

Design b's extra FF is mostly its anchor.
The anchor's 160 bits are held five times.

| Copy of the anchor | Where |
|---|---|
| 1 | The stage's latch |
| 2 to 4 | The return crossing: its hold, its source register, its destination |
| 5 | The CSR face |

Both designs cross between the CSR and PHC clocks.
The datapath's comment says those clocks are one.

Removing crossings would shrink both designs.
That is a separate CDC decision.

Design b cannot serve the one-interface images.
Built there, it adds FF.

## Timestamp error budget

Both designs keep the fabric plane's stamp points.
The clauses are in the tables.

| Point | Clause |
|---|---|
| The message timestamp point | IEEE 802.1AS-2020 11.3.9 |
| Ingress and egress latency corrections | IEEE 802.1AS-2020 8.4.3 |
| The stamp granule, 20 ns here, at most 40 ns | IEEE 802.1AS-2020 B.1.2 |
| The LocalClock's frequency, within 100 ppm | IEEE 802.1AS-2020 B.1.1 |
| neighborRateRatio from successive stamps | IEEE 802.1AS-2020 11.2.19.3.3 |
| One end station an AVB interface | Milan v1.2 8.3.4 |

This is [the plane's](GPTP_PLANE.md) egress digital bound, per design.

| Term | (a) GMII | (b) GMII | (a) MII | (b) MII | Basis |
|---|---:|---:|---:|---:|---|
| Clock-domain transfer, mean corrected | ±10.00 ns | ±10.00 ns | ±10.00 ns | ±10.00 ns | Half the 20 ns PHC tick, the same unit |
| Integer truncation | ±1.00 ns | ±1.00 ns | ±1.00 ns | ±1.00 ns | (a) the PHC's integer field; (b) the conversion's floor, equal to the stage's |
| Transmit clock against the stamp clock | ±0.09 ns | ±0.09 ns | ±0.76 ns | ±0.76 ns | The 426 ns or 3,770 ns window at 200 ppm |
| Applied rate correction over the window | ±0.09 ns | 0 | ±0.76 ns | 0 | (b) stamps on a clock no servo trims |
| Conversion's tick rounding | none | ±0.002 ns | none | ±0.002 ns | Half a 20 ns tick at 200 ppm, off-tick stamps only |
| A step inside the window | counted loss | none | counted loss | none | (b) converts each side on its own segment |
| **Total, rounded up** | **±11.2 ns** | **±11.1 ns** | **±12.6 ns** | **±11.8 ns** | Sum of magnitudes |

Ingress stamps share one edge in both designs.
On a tick, design b's conversion is exact.

Design b's LocalClock is the oscillator itself.
So the frequency clause applies to it directly.

Peer delay has terms of its own.

| Term | (a) | (b), peer delay on the LocalClock |
|---|---|---|
| Clock peer delay runs on | The PHC less its steps, which the servo trims | The LocalClock, which nothing trims |
| neighborRateRatio measured against | A trimmed clock: 0.000 ppm in the bench | The LocalClock: +40.000 and −25.000 ppm, the peers' true rates |
| A trim change Δ during an exchange | Δ × turnaround / 2: 5 ns a ppm at a 10 ms turnaround | 0 |
| A step of the interface's time | Voids the exchange in flight and an owed response | Moves no peer-delay stamp |
| Egress guard after each rate or step write | 64 cycles on GMII, 203 on MII: a launch inside is lost | None: the unit's clock never moves |

| Design a's guard losses, as a slave | GMII | MII |
|---|---:|---:|
| Servo writes a second | 8 | 8 |
| Launches lost | 1 in 98,000 | 1 in 31,000 |
| At two event-message launches a second | 1 in 14 h | 1 in 4 h |

Each loss costs one exchange.
allowedLostResponses absorbs it.

Both designs meet NFR-TIME-01 with wide margin.
Design b's gains are small.

Milan pins the 2011 edition, which fixes domain 0.
So each interface is one PTP Instance.

The 2020 edition's multiple domains do not apply.
This checkout holds no copy of the standard.

Every clause here is one this tree already cites.
The issue's example clauses were not verified here.

## Firmware, mailbox and hart load

| Piece | (a) | (b) |
|---|---|---|
| Port, `gptp.c` | No change | Peer delay takes LocalClock stamps; `local_off` and a step's void go |
| Adapter, `gptp_mbx.c` | No change | Converts each Sync stamp; passes Pdelay stamps as LocalClock |
| Platform HAL, `ctrl_plat.c` | Port i steers PTP block i; today port 1 steers none | Port i writes stage i, then reads its anchor |
| HAL rules | None new | One write in flight; an anchor at boot and every few hours |
| Contract 2.5 | No change: TIMESTAMP and the trailer are per interface already | The stamps carry LocalClock time: a minor's wording, same layout |
| Register map | A second PTP block | The LocalClock block, and a stage block an interface |
| Image | No measurable change | The conversion: 1,284 B of text, 176 B a port |
| Hart load | None new: two ports already measure 0.27 % at 8x8/2if | About 4,200 instructions and 96 CSR reads a second at two ports |

Design a's HAL change is small.
Two `if (port == 0u)` tests in `ctrl_plat.c` go.

Design b's conversion uses the split image's RV32IM flags.
It calls no helper and divides nothing.

| Design b's conversion, RV32IM | Instructions |
|---|---:|
| One stamp | about 112, 15 of them multiplies |
| One anchor taken | about 150, and six CSR reads |
| Two slave ports, a second | 16 stamps and 16 anchors |
| Share of the 100 MHz hart, at two cycles an instruction | under 0.02 % |

## The prototype

Design a's blocks are already the closed loop's.
[#884](https://github.com/kebag-logic/milan-fpga/issues/884) built them there.

So the new prototype is design b's riskiest block.
That block is the conversion.

Round 1 ran it at `f5dcc741`.
It left the tree once design a was chosen.

Its results stand here.
That commit's `make lclk` and `make lclk-unit` reproduce them.

A wrong conversion steers a time nobody sees.
The [two-peer closed loop](../../tb/verilator/gptp_sw/sim_main.cpp) ran it as `make lclk`.

The firmware is unchanged.
`--wrap` inserts the conversion at the adapter's stamp call.

| Run | (a) lock, worst after, rms | (b) lock, worst after, rms | (b) conversions exact |
|---|---|---|---|
| slave, interface 0 | 2.7 s, 93.0 ns, 20.1 ns | 2.7 s, 93.0 ns, 20.1 ns | 146 of 146 |
| slave, interface 1 | 2.5 s, 82.0 ns, 16.4 ns | 2.5 s, 82.0 ns, 16.4 ns | 104 of 104 |
| master, interface 0 | 3.4 s, 74.8 ns, 16.0 ns | 3.4 s, 74.8 ns, 16.0 ns | 21 of 21 |
| master, interface 1 | 3.1 s, 96.9 ns, 17.9 ns | 3.1 s, 96.9 ns, 17.9 ns | 21 of 21 |
| flood, interface 0 | 2.9 s, 95.0 ns, 24.9 ns | 2.9 s, 95.0 ns, 24.9 ns | 490 of 490 |

Design b reproduces design a to the digit.
Every check passes in both.

Peer delay on the LocalClock changes no lock figure.
neighborRateRatio then reads the peers' true rates.

Neither design lost an egress stamp.
No anchor was skipped; no stamp was refused.

One path is rare in service.
That is a stamp converted across a landed write.

No closed-loop run took that path.
So `make lclk-unit` made it common.

That bench drives the stage with random writes.
Each write lands up to 50 edges late.

It converts random past stamps.
Each must equal the stage's time exactly.

| The unit bench, 4,000,000 edges | Writes in flight at most 4 | At most 1, the firmware's rule |
|---|---:|---:|
| Writes (steps, anchor strobes) | 9,955 (1,516, 1,513) | 9,216 (1,413, 1,395) |
| Conversions | 463,776 | 491,034 |
| On an older segment | 314,795 | 341,181 |
| Wrong | 0 | 0 |
| Anchors lost before they were read | 260 | 0 |
| Stamps refused, all older than every segment held | 107,267 | 80,118 |

The bench's first build found a real defect.
Two landings before one read lost a segment.

Stamps in it converted wrong, silently.
The conversion now refuses stamps across that gap.

So the firmware keeps one write in flight.
A crossing could merge two quick writes otherwise.

| Planted defect | Closed loop, slave | Unit bench |
|---|---|---|
| Every stamp on the newest segment | Survives: no older segment in a run | Fails: 314,795 stamps refused wrongly |
| The anchor's fraction dropped | Fails: 70 and 54 ingress stamps off by 1 ns | Fails: 224,294 wrong |
| The rate term dropped | Fails: no lock by 8 s, stamps up to 19.4 µs off | Fails: 233,387 wrong |
| The anchor latched an edge early (RTL) | Not run | Fails: 70,844 wrong |

## Recommendation

**Design a.**

It replicates the one-interface design.
The shipped images keep it unchanged.

It costs fewer FF; LUT is a tie.
It changes no firmware, contract or hart load.

Its blocks already run two interfaces.

Design b is correct, measured and kept here.
Its gains are small at Milan's operating point.

Choosing it forks the time architecture between shapes.
One contract would carry two stamp meanings.

## What the choice leaves open

- The split SoC connects one datapath interface today.
- A second `MilanMAC`, its observer and its receive tap.
- The datapath's second interface and its consumers.
- Under design a, a second PTP block.
- Under design a, `ctrl_plat.c` binding port 1.
- Fit and timing at #818's floor, in Vivado.
- The two-interface closed loop on the product SoC.

## Round 2: design a, built

Design a was chosen on 2026-11-29.
It is built for the two-interface shapes only.

| Piece | Where | At one interface |
|---|---|---|
| Interface 1's PHC, crossing, timestamp unit and control tap | [`KL_ctrl_if.sv`](../../hdl/milan/KL_ctrl_if.sv), in `milan_datapath` at `N_IF_P` 2 | Not elaborated |
| The second PTP block, `0x560` to `0x594` | `milan_csr.sv`, `PTP1_P`; the [register map](../reference/REGISTER_MAP.md) regenerated | Reads 0, writes inert |
| Port i steers block i | `ctrl_plat.c`, `CTRL_PLAT_CSR_PTP_STRIDE` | The same object code |
| A second MAC, its launch observer and tap | `milan_soc.py --ctrl-interfaces 2` | Not built |
| The two-interface mailbox | The contract's own variant, written into the build | The tracked one |
| The frame mux and interface 1's crossing | `CtrlFrameMux`, a second `KL_mbx_cdc` | Not built |
| Its memory ledger entry | `platform-8x8-two-interfaces-gptp`, 69.0 RAMB36 | Unchanged |

`mailbox.yaml` is unchanged.
Its generator already defines the two-interface variant.

Interface 1 carries gPTP's frames only.

| Interface 1 lacks | Today |
|---|---|
| A firmware writer of its MAC's link status | Its link status resets up; e2's PHY poll is owed |
| The datapath's face windows, publication and events | A firmware request for them times out, as the contract defines |
| Media streams | The stream engines' redundancy is later work |

### Round 2 evidence

`make dp` runs the closed loop on the real `milan_datapath`.
It runs two interfaces, the split, and firmware gPTP.

Its reference is the same bench at one interface (`DP_IF=1`).
That build's outputs match the base's.

| Run | One interface | Two interfaces, if0 | Two interfaces, if1 |
|---|---|---|---|
| slave | 2.7 s, 93.0 ns, rms 20.1 ns, steady +11.54 ns | the same, to the digit | 2.5 s, 82.0 ns, rms 16.4 ns, steady +10.76 ns |
| master | 3.4 s, 76.8 ns, rms 17.5 ns, steady +11.00 ns | the same, to the digit | 3.1 s, 94.9 ns, rms 18.5 ns, steady +11.01 ns |
| flood | 2.9 s, 95.0 ns, rms 24.9 ns | the same, to the digit | not flooded |

Each cell: lock, worst offset after lock, rms, steady offset.

Interface 1 locks within 3.5 s, under 100 ns.
It settles within 1 ns of interface 0.

The unit bench (`make`) reproduces round 1's master figures.
They are 74.8 ns worst, rms 16.0 ns.

The 2 ns between the benches is a launch phase.
[gPTP in firmware](GPTP_SOFTWARE.md) sweeps it over five phases.

The same RTL gives every value of that sweep.
So it is no fault of the one-interface path.

| Check | Result |
|---|---|
| One-interface outputs against `511018f5` | 0 differ; 1,343 L0, 510 L1, 66 L2 |
| Its negative control | 4 plants, 4 flagged |
| Yosys `milan_datapath` at one interface | 393 LUT fewer, every other cell count equal |
| Yosys equivalence of `milan_csr` at one interface | Proven, 0 cells unproven |
| `CtrlFrameMux` | PASS, 3 planted defects caught |
| The memory ledger, its new point included | PASS |
| `make dp-mutants` | PASS: baseline passes, 4 of 4 planted defects killed |
| Vivado 8x8 two-interface fit | Owed |
