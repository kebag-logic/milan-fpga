<!-- SPDX-FileCopyrightText: 2026 Kebag Logic -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->

# Fabric gPTP plane

Fabric gPTP owns product time synchronization today.
The [split contract](../ARCHITECTURE_HW_SW_SPLIT.md) says when that changes.

This page defines parent integration.

<!-- milan-feature-status:start -->
| Feature ID | Status | Canonical value |
|---|---|---|
| `gptp.fabric-product-owner` | `implemented` | - |
<!-- milan-feature-status:end -->

![Fabric gPTP integration](../diagrams/timesync_chain.svg)

## Contents

- **[Choose a reader](#choose-a-reader)** — Follow responsibility-specific guidance.
- **[Ownership](#ownership)** — Identify the only product time owner.
- **[Integration seams](#integration-seams)** — Connect receive, transmit, PHC, and publication.
- **[Timestamp boundaries](#timestamp-boundaries)** — Preserve frame and timestamp pairing.
- **[Configuration](#configuration)** — Generate one matching engine image.
- **[Diagnostics](#diagnostics)** — Distinguish silence from internal refusal.
- **[Verification](#verification)** — Reproduce donor and parent evidence.

## Choose a reader

| Reader | Parent guide | Engine guide |
|---|---|---|
| Project manager | [Manager](../guides/gptp/MANAGER.md) | [`MANAGER.md`](https://github.com/Mister-M-alt/FPGA-gPTP/blob/24e1d38788a2b15ad07277654c1c75dc41233292/docs/MANAGER.md) |
| System integrator | [Integrator](../guides/gptp/SYSTEM_INTEGRATOR.md) | [`INTEGRATION.md`](https://github.com/Mister-M-alt/FPGA-gPTP/blob/24e1d38788a2b15ad07277654c1c75dc41233292/docs/INTEGRATION.md) |
| HDL developer | [HDL developer](../guides/gptp/HDL_DEVELOPER.md) | [`HDL_DEVELOPER.md`](https://github.com/Mister-M-alt/FPGA-gPTP/blob/24e1d38788a2b15ad07277654c1c75dc41233292/docs/HDL_DEVELOPER.md) |
| Test developer | [Test developer](../guides/gptp/TEST_DEVELOPER.md) | [`TEST_DEVELOPER.md`](https://github.com/Mister-M-alt/FPGA-gPTP/blob/24e1d38788a2b15ad07277654c1c75dc41233292/docs/TEST_DEVELOPER.md) |

Parent guides own integration behavior.

Engine guides own imported behavior.

## Ownership

- Product configurations enable `GPTP_PLANE_EN_P`.
- The builder rejects product configurations without it.
- `KL_gptp_shadow` wraps the imported engine.
- The engine owns protocol decisions and servo arithmetic.
- The parent owns transport, PHC, and public consumers.
- One atomic bank supplies every public consumer.
- Option-off elaboration exists only for verification.
- That elaboration publishes safe failure values.

Normative behavior remains in [`REQUIREMENTS.md`](../../REQUIREMENTS.md).

## Integration seams

| Seam | Parent boundary | Contract |
|---|---|---|
| RX | Accepted MAC receive beats | Observe only; classify `0x88F7`; never backpressure |
| TX | Dedicated control-lane input | Hold complete frames through downstream stalls |
| Launch records | The MAC's own transmit stream | One ordered record per launched frame, plus the echo that re-bases the position |
| Recovery | The link guard's episode evidence | Resolve a fenced epoch only after a qualified episode completes |
| Port enable | The effective link, `eff_link` | The engine's portEnabled: disabled, the port sends nothing; each edge ends the Pdelay_Req cease |
| PHC | `timestamp_counter` controls | Apply engine rate and phase changes |
| Publication | CSR and protocol consumers | Sample one committed generation |

Every functional engine block uses `axis_clk`.

Reset is synchronous and active-low.

### Receive

- A beat transfers when valid and ready coincide.
- The tap never changes receive readiness.
- Accepted gPTP frames enter one frame FIFO.
- First-beat PHC timestamps use a side FIFO.
- Frame commits push exactly one timestamp.
- Full timestamp storage sheds complete frames.

### Transmit

- Engine bytes become one wide control stream.
- Downstream readiness controls every accepted beat.
- The accepted end-of-frame beat allocates one ledger entry.
- Nothing is timed there.
- `KL_gptp_gmii_launch` observes the MAC's own transmit stream.
- It reports one record per launched frame, in order.
- Identity is position, not a tag lookup.
- Generation and frame tags cross-check that position.

### A torn frame

- A barrier can come while a frame leaves `KL_gptp_shadow`.
- The fence then discards the rest of that frame.
- `gptp_ctl_mux`, the arbiter behind it, waits for the last beat.
- `adp_tx_mux`, the next arbiter, waits with it. Class A waits too.
- The watchdog of `gptp_ctl_mux` counts cycles without an accepted beat.
- It reaches its limit after 2^18 `axis_clk` cycles.
- That is 5.24 ms at 50 MHz.
- One more silent cycle, and it acts.
- An accepted beat in that cycle starts it again.
- During a MAC reset it counts only for torn frames.
- Then the watchdog sets a sticky bit in `TXARB_DIAG`.
- It is the abort bit of lane 4, no count.
- The watchdog also offers a last beat of its own.
- Both arbiters are free when that beat is taken.
- A MAC that is not ready can delay this further.
- `gptp_ctl_mux` does not drain. The next whole gPTP frame is kept.
- [FPGA design](../fpga/FPGA_DESIGN.md) 1.2 gives the cost of each reset.
- Retiring the torn frame in the plane is #1152.

### PHC and publication

- Engine rate writes become the PHC adjustment level.
- Taking the grandmaster role always writes rate 0 (FPGA-gPTP #107).
- So a mastership runs on this oscillator.
- That is the LocalClock (802.1AS-2020 10.1.2.1).
- The time base keeps its phase.
- Its frequency steps by the departed grandmaster's rate.
- scaledLastGmFreqChange is the negated slave estimate.
- It is 0 without a slave rate since reset.
- It is 0 without one since the last mastership.
- Engine phase writes remain single-cycle pulses.
- `pub_commit_o` exposes one complete state generation.
- `pub_disc_o` exposes pre-commit health discontinuities.
- Consumers never combine different publication generations.

### Port enable

- `KL_gptp_shadow` passes `eff_link` to the engine's `port_enabled_i`.
- It is the PHY link and `LINK_CTRL[0]`.
- The link guard's estimate is the third term.
- A disabled guard drops that term.
- All three are `axis_clk` levels, so no synchroniser sits between them.
- It is portEnabled, IEEE 802.1AS-2011 10.2.4.11.
- While it is low the plane starts no gPTP frame.
- The engine withdraws a frame whose first byte is unaccepted.
- The gearbox and the ticket take accepted bytes only.
- So a withdrawn frame leaves nothing behind.
- A frame already started completes into the frame FIFO.
- A link loss clears asCapable at once.
- It does not wait for the fifth lost response.
- A stalled transmit lane does not delay that clear.
- No Pdelay exchange completes while the port is low.
- The first sample after reset is the reference level.
- Each later edge ends the Pdelay_Req cease.
- Milan 4.2.6.2.5 lists that toggle.
- After a warm reset, a rise ends a retained cease.
- The link's return sends one Pdelay_Req at once.
- asCapable then takes two exchanges, as after any loss.
- The 5-minute countdown remains the cease's other exit.
- `make -C tb/verilator/milan_dp gptp` grades each term and both exits.

### Link delay verdict

Values are the pinned engine's, FPGA-gPTP #109 and #120.

| Computed delay | asCapable | Used in the Sync path | Public word |
|---|---|---|---|
| Above 800 ns | Cleared | The exchange is bad | The measured delay |
| 0 to 800 ns | Kept | The delay | The delay |
| -150 to -1 ns | Kept | The delay, signed | 0 |
| Below -150 ns | Cleared | The exchange is bad | 0 |

802.1AS clears asCapable above the threshold.

See 802.1AS-2011 11.2.2 b) and Figure 11-8.

Milan `4.2.6.2.7` requires -80 to 0 ns to keep it.

Below -150 ns the exchange is bad (FPGA-gPTP #120).

That bound is the project's own; 802.1AS has none.

That leaves 70 ns of margin.

Two good exchanges in a row then requalify the port.

A jump in t3 spoils the next exchange's rate window.

That exchange can then be bad too.

The Sync path uses a good delay signed.

So two over-stated latency constants cancel in the offset.

The engine floors its signed word at -800 ns.

`KL_gptp_shadow` clamps the public word, and nothing else does.

So the published and used delays differ by design.

`gptp_plane`'s phase 6 grades asCapable and the used delay.

It also grades the -800 ns floor.

It reads the engine's signed word, to the nanosecond.

`gptp_shadow` phase 22 and the `milan_dp` legs grade the public word.

### Neighbor clock steps

Two answered exchanges give the neighborRateRatio.

Beyond 488 ppm it counts as a step (FPGA-gPTP #126).

The limit applies to the measured rate.

Two clocks under trim can pass it without a step.

That exchange counts as a lost response.

The last good ratio and delay stay, and asCapable stands.

A lasting wrong ratio clears asCapable at the fifth exchange.

A clock that slews faster than that loses it too.

The [engine guide](https://github.com/Mister-M-alt/FPGA-gPTP/blob/24e1d38788a2b15ad07277654c1c75dc41233292/docs/INTEGRATION.md#neighbor-rate-ratio) lists what passes unseen or untested.

The donor's engine suite grades this.

`milan_dp`'s `gptp` leg steps the peer's clock once.

The public delay and asCapable must stand.

### Peer delay during PHC steps

A servo phase step preserves the last valid link delay.

It invalidates the rate window spanning that step.

The next clean exchange seeds replacement rate history.

An overlapping completed exchange proves liveness without replacing measurements.

Missing responses and multiple responders retain their existing failure paths.

These references are from IEEE 802.1AS-2020.

| Clause | Contract |
|---|---|
| 11.2.2 | Peer-delay conditions determine asCapable |
| 11.2.19.3.3 | Successive timestamps determine neighbour rate ratio |
| 11.2.19.3.4 | Consistent timestamp differences determine link delay |
| 11.2.20 | The responder supplies its own timestamp pair |

Issue #621's regression uses an independent peer LocalClock.

Both signed 10 ms changes enter through Announce and Sync.

The real PHC counter applies the servo's step pulse.

Crossing responses and delayed transmit timestamps remain covered.

Excessive delay and peer silence still clear asCapable.

An answered crossing exchange still resets the lost-response count.

The fifth unanswered request after it clears asCapable.

An unanswered crossing request earns no liveness credit.

The fourth unanswered request after it clears asCapable.

An answer right after a step is a good exchange.

The fifth unanswered request after it clears asCapable.

A rate window kept across the step loses that answer.

```sh
make -C tb/verilator/gptp_plane phc-step
make -C tb/verilator/milan_dp gmstep
```

The first command includes six planted-defect controls.

The two credit-deletion controls plant the same deletion.

Each comes from one review round.

So five distinct defects run.

A positive control removes only the Milan cease rule.

That deletion makes ROM room for the step-credit plant.

The second checks uncertainty, public counters, and media continuity.

Its compressed clock leaves the selected CRF servo unlocked.

While following that unlocked servo, both domain counters remain unchanged.

The INTERNAL arm requires one unlock/lock pair per step.

Each identity change produces one uncertainty episode.

GPTP_GM_CHANGED increments once.

The physical five-step repeat remains issue #621's later acceptance.

### Our answer during PHC steps

Our answer to a Pdelay_Req carries two own times.

`t2` is the arrival of the request.

`t3` is the launch of our Pdelay_Resp.

A PHC step between them falsifies their difference.

The neighbour would then compute a wrong link delay.

So the plane sends no Pdelay_Resp_Follow_Up (#1337).

The neighbour counts one lost response.

It asks again after a second.

In 802.1AS-2011 the fifth in a row clears asCapable.

In 802.1AS-2020 the eleventh does.

So one step alone never clears it.

A step above about 1 ms can cost two.

The servo's steps count, and a settime from software.

A stopped PHC or a new increment is not marked.

The plane marks each waiting arrival time at a step.

The engine gets that mark with the time.

It then watches for steps until our launch is reported.

Our own exchange follows the same rule (#1343).

No step can change our link delay or asCapable.

Three benches grade this rule.

`gptp_plane` grades the engine's half.

`gptp_txts` grades the plane's half, at every clock.

`gptp_shadow` lets the servo itself make the step.

## Timestamp boundaries

| Direction | Reference point | Pairing key | Root evidence |
|---|---|---|---|
| Ingress | First accepted tap beat | Delivered-frame position | `gptp_shadow` suite |
| Egress | The frame's LAUNCH, observed one register stage before the pads | Ledger position, cross-checked by generation and tags | `gptp_txts` closed loop |

The egress time is reconstructed, not captured:

```text
t1 = PHC at the accepted record
     - (TXTS_DELTA_EXP_P + OBS_LAT_E_CYC_P + ETH_CYC_PER_OCTET_P - 1) x ETH_TICK_NS_P
     - CDC_LAT_D_CYC_P x DP_TICK_NS_P
     - DP_TICK_NS_P / 2
```

The shipping shape makes that **426 ns**.

Its terms are 45 transmit cycles and four register stages.

No term is an allowance for queueing.

The queue sits between the ledger entry and the launch.

The reconstructed interval never crosses it.

The published digital bound is +/-11.2 ns.

These are its terms.

| Term | Bound | Basis |
|---|---|---|
| Clock-domain transfer: the crossing's sampling phase, mean corrected | +/-10.00 ns | half of `DP_TICK_NS_P` = 20 ns. The dominant term, and a direct consequence of the adopted 50 MHz PHC. The correction above subtracts the mean of that phase, so what remains is its spread |
| PHC integer truncation | +/-1.00 ns | `timestamp_out` is the integer field of a Q(64).24 accumulator, so with a non-zero adjustment the reported value trails the accumulator by up to one integer nanosecond |
| Transmit clock against PHC, relative frequency over the 426 ns window | +/-0.09 ns | 426 ns x `RECON_REL_PPM_P` = 200 ppm, rounded up |
| Applied PHC rate correction over the same window | +/-0.09 ns | the same product, enforced rather than assumed: a record whose `adj_abs_w` exceeds `PHC_ADJ_MAX_C` is returned as a loss |
| Digital observation point: reference edge and `delta` quantisation | 0.00 ns | `delta` is an exact transmit-clock cycle count, and any value other than `TXTS_DELTA_EXP_P` aborts the record instead of reconstructing from it |
| PHC discontinuity inside the window | not a bound | invalidated and returned as counted loss, never absorbed |
| **Total** | **+/-11.18 ns, published as +/-11.2 ns** | sum of magnitudes, rounded up and never down |

The assumptions are declared, not inherited.

`RECON_REL_PPM_P` is a design constraint the bench sweeps.

It is not a claim about this board's oscillators.

The total is insensitive to it.

At 1000 ppm those two terms reach 0.85 ns.

The total would then be 11.9 ns.

Every term above is digital.

No term is a measured physical latency.

This is a component bound, not the system obligation.

[NFR-TIME-01](../reference/FR_NFR.md) requires 1 us to the grandmaster.

This bound is one contributor to that.

Through `t1` alone it contributes at most +/-5.6 ns.

The physical terms are not in this table.

PHY latency, pad clock-to-out and cable belong elsewhere.

`tb/verilator/gptp_txts` grades every frame against a pad oracle.

Its `kBoundNs` is 11 ns.

That is never looser than the figure published here.

That oracle is independent of the design under test.

A launch that cannot be reconstructed is an explicit loss.

`GPTP_DROPE[31:16]` counts those, and no substitute time is published.

### The 100 Mb/s MII shape

The MII PHY stage sends each octet as two nibbles.

The low nibble goes first.
IEEE 802.3 22.2.3 fixes that order.

So `phy.sink` holds each octet for two 40 ns clocks.
`ready` rises on the second.

The observer counts an octet where `valid` and `ready` coincide (#829).

On GMII `ready` is a flop.
It is 1 from the first clock after reset.

The observer's own reset covers that reset.
So no octet is held on GMII.

The reference plane is a registered launch edge.
That edge launches frame octet 0's low nibble.

The observer counts that octet one clock later.
That edge registers its high nibble.

The correction owes that clock, and only on this shape.

| Term | GMII, 1 Gb/s | MII, 100 Mb/s |
|---|---|---|
| `ETH_TICK_NS_P` | 8 ns | 40 ns |
| `ETH_CYC_PER_OCTET_P` | 1 | 2 |
| `TXTS_DELTA_EXP_P`, 45 octets in clocks | 45 | 90 |
| First symbol to the octet's transfer, `ETH_CYC_PER_OCTET_P - 1` | 0 | 1 |
| `OBS_LAT_E_CYC_P` | 2 | 2 |
| Transmit term | 47 x 8 = 376 ns | 93 x 40 = 3720 ns |
| Fabric term, `2 x 20 + 10` | 50 ns | 50 ns |
| **Digital correction** | **426 ns** | **3770 ns** |

The window is longer, so two budget terms grow.

| Term | Bound on MII | Basis |
|---|---|---|
| Clock-domain transfer | +/-10.00 ns | half of `DP_TICK_NS_P`, as above |
| PHC integer truncation | +/-1.00 ns | as above |
| Transmit clock against PHC | +/-0.76 ns | 3770 ns x 200 ppm, rounded up |
| Applied PHC rate correction | +/-0.76 ns | the same product, enforced |
| **Total** | **+/-12.52 ns, published as +/-12.6 ns** | sum of magnitudes, rounded up |

`tb/verilator/gptp_txts` grades this shape against its pad oracle too.
The grade is inside 11 ns.

Its mean limit adds 0.754 ns.
The declared wire-clock offset leaves that over the window.

The PHC history guard has to cover the window.
So it is 203 fabric cycles here.

The Arty's PHY derives `TX_CLK` from a 25 MHz reference.
This FPGA drives that reference.

On that board the crossing's sampling phase may not sweep.
It may stay fixed for a boot.

The bound still holds.
That fixed part no longer averages out.

The digital bound covers these two shapes only.
100 Mb/s physical calibration stays open under #583.

At 10 Mb/s the same octet takes 800 ns.
This correction is wrong there.

The receive side changes too.
No RTL term carries it.

The tap stamps the first accepted beat.
That beat holds eight octets.

It sits behind the MAC's frame check buffer.

The frame check buffer makes the beat late.
So does the time eight octets take to arrive.

Both scale with the link.

The product's own `LiteEthMACCore` and `mac_rx_cdc` were simulated.
The MAC system clock ran at 80 MHz.

The plane ran at 50 MHz.
The run covered seven clock phases.

Each figure starts at the pads.
The edge there samples frame octet 0's first symbol.

| That octet's beat reaches | MII, 100 Mb/s | GMII, 1 Gb/s |
|---|---|---|
| `core.source` | 1110 ns | 141 ns |
| The edge the plane stamps, after `mac_rx_cdc` | 1174 ns, 1167 to 1183 | 215 ns, 207 to 225 |

No committed test holds those figures.

That distance belongs to `INGRESS_LAT_NS_P`, below.
The Arty still declares zero.

#### One bus at both speeds

One AX7101 bus can carry GMII and MII (#1032).

That mode is deferred to #1058.
Shipping images run GMII at 1 Gb/s.

The applied MAC clock selects the correction.

The ingress tap timestamps frames after the receive crossing.
A refused word preserves the active correction.

The PHY rejects inconsistent readings.
Confirmed changes flush the crossing during [recovery](GMII_MII_MODE.md#link-and-recovery).

`MII_SWITCH_P` arms the switch in the observer and the plane.

The GMII parameters then state the 1 Gb/s shape.

At 100 Mb/s the expected distance doubles.
The digital correction becomes the MII column's.

Its own 100 Mb/s pair applies there.

`GPTP_LAT` publishes the pair in force.

The AX7101's 100 Mb/s sum is measured.
Its 1 Gb/s sum was measured alike.

Only the instrument's zero differs.
At 1 Gb/s a reference peer measured it.

At 100 Mb/s the tap's stated delay sets it.
The cable term below is added to it.

[#1037](https://github.com/kebag-logic/milan-fpga/issues/1037) measures it through a direct cable.

#1037 also owes asCapable at 100 Mb/s untapped.

Each board's configuration states both of its keys.
The builder refuses a switching board that omits one.

| Term | Value | How |
|---|---|---|
| The board's DIFF at 100 Mb/s, the board as responder | 3116 ns (3066..3150, 44 exchanges) | through the inline tap, against the test machine, recorded on #1032 |
| The instrument's zero | 846 ns | the tap's stated 832 ns at 100 Mb/s, plus the 14 ns cable term |
| The board's stamp error | 2270 ns | the DIFF less the zero |
| The split, 3:1 receive:transmit, the floor on receive | ingress 1702 ns, egress 568 ns | the 1 Gb/s rule |
| `GPTP_LAT` at 100 Mb/s | `06a60238` | the pair, published |

The cable term is the same at any speed.
At 1 Gb/s the tap states 376 ns.

The measured 1 Gb/s zero is 390 ns.
The difference, 14 ns, is the cable term.

The split is an assignment, as at 1 Gb/s.
Ingress stays above the 1174 ns MII receive distance.

The tap's stated delay may be off by d.
The board's reading then moves by d/2.

A negative reading clamps to 0 ([FPGA-gPTP #109](https://github.com/Mister-M-alt/FPGA-gPTP/issues/109)).

At 100 Mb/s an inline tap delays 832 ns.
asCapable through it needs a peer that compensates.

### The board's own latency corrections

Two per-board constants correct what the digital terms cannot reach.

`INGRESS_LAT_NS_P` is SUBTRACTED from the arrival stamp at `FW_HEAD0`.

`EGRESS_LAT_NS_P` is ADDED to the reconstructed launch.

The plane is their only consumer.

They are declared per board in the configuration's `gptp:` section.

The builder carries them into elaboration parameters.

`GPTP_LAT` (`0x7F0`) publishes the applied pair, read-only.

So a controller host reads what is applied.

`PTP_INGRESS_LAT` (`0x540`) stays readable, inert scratch.

So does `PTP_EGRESS_LAT` (`0x544`).

Neither has a timestamp consumer.

One owner cannot be two.

A correction two layers each apply is applied twice.

The builder REFUSES a board that omits either key.

A generated default looks exactly like a measured zero.

#### What is measured, and what is assigned

The SUM is measured. The SPLIT is not.

An inline tap on the link measures the sum.

It compares the wire's Pdelay turnaround against the claimed `t3 - t2`.

A Milan-validated reference peer gives the instrument's zero.

On 2026-09-20 this board showed **875 ns** of error.

Its uncertainty is about 25 ns.

The method needs no new instrument.

[BOARD_PORTING_AX7101.md](../integration/BOARD_PORTING_AX7101.md) states it for a new port.

The digital distance INSIDE `milan_datapath` is measured, and it is zero.

`tb/verilator/milan_dp`'s gPTP legs count it both ways.

They print it as cycles and grade it.

Receive is 0 cycles, MAC beat to stamp.

`rx_mac_filter` passes combinationally.

The tap latches on that same edge.

Transmit already lands on the observed launch.

`tb/verilator/gptp_txts` grades that against a pad oracle inside 11 ns.

A pipeline change moving either stamp point fails those checks.

That is what forces these constants to be measured again.

So the whole 875 ns lies OUTSIDE this module.

It is not all analog.

From the GMII pins the receive path crosses LiteEth.

That is framing, width conversion and two clock-domain crossings.

This repository converts that chain for TRANSMIT only.

`sw/litex/gen_mac_tx_model.py` is the converter.

So the receive chain's distance cannot be counted here.

The split is therefore ASSIGNED, not derived.

The board reference's PHY datasheet states no 1000BASE-T latency.

It states only the RGMII clock-skew straps.

This board is strapped GMII and does not use them.

No figure exists elsewhere in this repository.

The default applies: 3:1 receive to transmit.

The 1000BASE-T receive DSP dominates.

That is **656 ns ingress and 219 ns egress**.

They sum to the measured 875 ns.

| Quantity | Value | How it is known |
|---|---|---|
| Total stamp error | 875 ns, +/-25 ns | measured, inline tap, 40 exchanges per direction |
| Digital receive, inside `milan_datapath` | 0 ns | counted and graded in `tb/verilator/milan_dp` |
| Digital transmit, beyond the 426 ns already corrected | 0 ns, bounded +/-11 ns | the `tb/verilator/gptp_txts` pad oracle |
| Remainder: PHY plus the LiteEth receive chain | 875 ns | the measured sum, less a proved zero |
| Assigned ingress | 656 ns | 3:1 default, no datasheet figure |
| Assigned egress | 219 ns | 3:1 default, no datasheet figure |

#### The open bound on the split

Nothing measured here bounds the split error.

A one-way error of `e` leaves the SUM right.

The two constants are then wrong by `+e` and `-e`.

Both published stamps move the SAME way, late by `e`.

An ingress stamp under-corrected by `e` is late by `e`.

An egress stamp over-corrected by `e` is late by `e` as well.

**It does not move the peer delay.**

Mean link delay is `((t4 - t1) - (t3 - t2)) / 2`.

Both corrections enter that with the same sign.

So only their sum appears.

A common shift of both stamps cancels.

The 800 ns bound is met by the sum alone.

That is the measured quantity.

**It moves the synchronized offset by the whole split error.**

A Sync arrives on the ingress path only.

The ingress constant alone corrects it.

Its receive stamp is left late by `e`.

The mean link delay does not move.

So it absorbs none of that.

So the computed offset from the grandmaster carries `e`, not `e/2`.

The LiteEth receive chain is the largest known contributor to `e`.

Counting it as PHY assigns too little ingress.

Closing that needs the second instrument of issue #488.

The physical calibration itself remains issue #64.

Both seams stamp per frame.

The shadow pushes one stamp per committed `0x88F7` frame.

The ledger returns one result per admitted frame.

Each result is a measurement or a counted loss.

No live PHC value enters the engine.

### Propagation asymmetry is not modelled

This record settles the design boundary of issue #511.

The [owner decision](https://github.com/kebag-logic/milan-fpga/issues/511#issuecomment-5789766257) excludes delayAsymmetry for v1.2.

It cites REQ-PTP-06's constants and the single cabled port.

| Question | v1.2 answer | Authority |
|---|---|---|
| Is delayAsymmetry modelled? | No. Its value is zero. | IEEE 802.1AS-2011 8.3 does not require measuring it; 10.2.4.8 makes an unmodelled value zero |
| Where would it enter? | In three terms, listed under [Where the term enters](#where-the-term-enters). At zero all three vanish. It never enters the Pdelay mean. | IEEE 802.1AS-2011 10.2.12 (Figure 10-9, two assignments), 11.2.13.2.1 f) and 11.2.15.2.4 |
| Is it managed? | No. The product claims no 802.1AS management, so no managed object exists. No CSR or configuration key carries the value either. | IEEE 802.1AS-2011 Table 14-6 (14.6.25; Cor1's replacement table keeps the row): read-write, conformance `Tdot3FD`, "Required for time-aware IEEE 802.3 full-duplex port". So such a port must carry it wherever 802.1AS management is implemented. Its "(recommended)" qualifies the `scaledNs` data type, as 14.3.2 states for `offsetFromMaster`. 14.6.9 defines the object without grading it. Management is optional: PICS item `MGT` (A.5) is `O` |
| Can a configuration set it? | No. The builder refuses every `gptp` key it does not know (`_known_gp`). | [`endstation_builder.py`](../../sw/builder/endstation_builder.py) |
| Does the engine take it? | No. The pinned gPTP processor has no asymmetry input. | Outside its historic prototype pages the pinned tree never names it ([donor issue 58](https://github.com/Mister-M-alt/FPGA-gPTP/issues/58)) |
| What corrects timestamps? | The two per-board elaboration constants, applied once in `KL_gptp_shadow`. | REQ-PTP-06; IEEE 802.1AS-2011 8.4.3 `ingressLatency` and `egressLatency` |
| Is the donor's latch compensation adopted? | No. Its ingress/egress latch correction would apply the same pair a second time. | REQ-PTP-06: no correction can be applied twice |
| What fixes a one-way split error? | Re-measured constants (#64, #488). Never a second asymmetry term. | REQ-PTP-06 names one owner |
| Is live tuning allowed? | No. The donor's UART Y/I/E tuner stays donor-bench-only. | REQ-PTP-06 constants; REQ-PTP-09 |
| Does Milan ask for it? | No. Milan v1.2 never mentions asymmetry. | Milan v1.2 Section 4.2.6 defers to 802.1AS |

Two donor citations disagree with the 2011 text.

The clauses above were checked against that text.

| Donor citation | IEEE 802.1AS-2011 text |
|---|---|
| Issue 58: 11.2.15 | The MDPdelayReq machine; `computePropTime()` has no asymmetry term |
| Prototype pages: 10.2.4.5 | That clause is `syncInterval`; delayAsymmetry is 10.2.4.8 |

#### Where the term enters

The 2011 text (Cor1, Cor2 included) applies it only here.
The last row compares the 2020 edition.

| Clause | Arithmetic | Effect |
|---|---|---|
| 11.2.13.2.1 f) `setMDSyncReceive()`; 11.1.3 d) describes it | `upstreamTxTime = <syncEventIngressTimestamp> - neighborPropDelay/neighborRateRatio - delayAsymmetry/rateRatio` | Subtracts the asymmetry, in local time, from the Sync ingress timestamp |
| 10.2.12, Figure 10-9 (ClockSlaveSync) | `syncReceiptTime = preciseOriginTimestamp + followUpCorrectionField + neighborPropDelay*(rateRatio/neighborRateRatio) + delayAsymmetry` | Synchronized time at receipt gains `delayAsymmetry`, in the grandmaster time base |
| 10.2.12, Figure 10-9 (ClockSlaveSync) | `syncReceiptLocalTime = upstreamTxTime + neighborPropDelay/neighborRateRatio + delayAsymmetry/rateRatio` | Adds back what 11.2.13.2.1 f) subtracted, so the local receipt time stays the ingress timestamp. The two `rateRatio` values differ only by the Figure 10-4 `neighborRateRatio` update, which NOTE 2 of 11.2.13.2.1 calls usually negligible |
| 11.2.14.2.3 a) `setFollowUp()`; 11.1.3 e) and Table 11-5 describe it | `rateRatio*(<syncEventEgressTimestamp> - upstreamTxTime)` joins the relayed `correctionField` | Carries the first term downstream. Only a port relaying another port's Sync does this (10.2.11), so a one-port end station never does |
| Annex E.5.2.2 (CSN) | A CSN egress port takes the 10.2.12 inputs, `delayAsymmetry` included, from the CSN TLV | Not applicable: the product has no CSN port (AS-11) |
| 802.1AS-2020, not the edition of record | The same `delayAsymmetry` terms for instance-specific peer delay, at 10.2.13, 11.2.14.2.1 and 11.2.15.2.3 | With CMLDS, 11.2.17.2 a) folds it into the mean link delay instead of `upstreamTxTime` |

Net effect: `syncReceiptTime` gains `delayAsymmetry`; its paired local time does not move.

An adoption omitting the `syncReceiptLocalTime` term roughly doubles the shift.

#### Revisit trigger

Revisit when a profile adds a second cabled port.

Section 8 redundancy under #394 is one such profile.

Revisit also before the product claims 802.1AS management.

Table 14-6 then requires a read-write `delayAsymmetry` object.

Check this before the P4 802.1AS conformance run.

A runtime correction first needs a REQ-PTP-06 amendment.

A write to that managed object is one such correction.

#### What an adoption must define

| Item | Required answer |
|---|---|
| Requirement | A public REQ-PTP amendment naming one owner, before any RTL lane |
| Sign | Positive when responder-to-initiator is longer (8.3) |
| Units | `scaledNs`, Table 14-6's recommended data type, in the grandmaster time base (10.2.4.8, which names no data type) |
| Default and reset | Zero, which is today's behavior |
| Range | Declared in the configuration schema; the builder refuses values outside it |
| Configuration owner | One key per port, carried to one engine input |
| Application point | All three terms under [Where the term enters](#where-the-term-enters): 11.2.13.2.1 f) and both 10.2.12 assignments. A relaying port inherits the first through 11.2.14.2.3. Never `computePropTime()` |
| Update | An elaboration constant, unless REQ-PTP-06 is amended first |
| Double compensation | Never folded into `INGRESS_LAT_NS_P` or `EGRESS_LAT_NS_P` |

#### What an adoption must prove

No result is claimed here: nothing is implemented.

| Arm | Expected evidence |
|---|---|
| Zero | Offset and PHC trajectory identical to today's build |
| Positive and negative | The offset moves by the configured value, in opposite directions |
| Sign | A sign-swapped mutation fails the suite |
| Limits | Out-of-range values are refused by the builder |
| Reset and update | Reset restores zero; no live change without an amendment |
| Peer delay | `neighborPropDelay` is unchanged by every value |
| Double correction | The I/E constants and `GPTP_LAT` are unchanged |
| Configuration to engine | The configured value reaches the engine input exactly |

An adoption is one bounded lane, tracked under issue #110.

It owes a reviewed durable donor pin and regenerated ROM.

It also owes donor `make`, `gptp_shadow` and root integration.

Every CONTRIBUTING gate runs at that candidate.

| Party | Owns |
|---|---|
| Parent | The product contract, REQ-PTP-06 constants, the builder refusal and this record |
| gPTP processor | Any asymmetry input and its arithmetic, under donor issue 58 |
| Donor bench | The UART Y/I/E tuner, never pinned into a product image |
| Issues #64 and #488 | Physical measurement of the split |
| Issue #110 | Integration tracking of any adopted donor pin |

### After a reset

A reset invalidates the association between entries and positions.

The plane fences its own egress and seals the ledger.

It then asks the link guard for a recovery episode.

Only a completed episode discharges that demand.

An aborted, refused or masked episode discharges nothing.

The seal lifts only on the observer's echo.

That echo carries the observer's own position.

`GPTP_DROPE[31:16]` counts what the fenced epoch could not time.

## Configuration

The builder requires one `gptp` configuration section.

It generates one ROM per hardware configuration.

Inputs include these values:

- Station MAC address.
- Announced priority one.
- Actual datapath clock frequency.

`GPTP_UCODE_HEX_P` names the generated ROM.

`CLK_HZ_P` must match `axis_clk`.

`gptp.ingress_latency_ns` and `gptp.egress_latency_ns` are REQUIRED of every
board and reach `INGRESS_LAT_NS_P` / `EGRESS_LAT_NS_P`.

## Diagnostics

| Counter | Owner | Public register |
|---|---|---|
| Tap drops | `KL_gptp_shadow` | `0x7E8[31:16]` |
| Parser drops | `KL_gptp_engine` | `0x7E8[15:0]` |
| Event drops | `KL_gptp_engine` | `0x7EC[15:0]` |
| Lost egress timestamps | `KL_gptp_txret` | `0x7EC[31:16]` |

Counters wrap naturally.

Read deltas between observations.

Option-off elaboration reports zeros.

`GPTP_OFFS` (`0x7F4`) publishes the last offset to the grandmaster.

It is signed, in nanoseconds, before the servo corrects it.

`0x7F8` and `0x7FC` hold the PHC time of its publication.

Read `GPTP_OFFS` first: that read keeps the time.

Only a used Sync and Follow_Up pair moves the time.

## Verification

| Boundary | Command | Main evidence |
|---|---|---|
| Imported engine | `make -C gptp-processor` | Protocol, servo, parser, serialization |
| Parent transport | `make -C tb/verilator/gptp_shadow` | RX, TX, pairing, publication, ledger laws, recovery |
| Egress launch | `make -C tb/verilator/gptp_txts` | The launch reference over the product's own converted MAC |
| Converted MAC | `python3 sw/litex/test_gptp_tx_timestamp.py` | That conversion behaves like the migen source |
| Closed-loop PHC | `make -C tb/verilator/gptp_plane` | Servo controls real counter |
| Quality against a modelled peer | `make -C tb/verilator/gptp_ab check` | Offset, lock, stamps, messages, grandmaster change and loss |
| Product integration | `make -C tb/verilator/milan_dp` | MAC, CSR, protocol consumers |
| Wire models | `make -C tb/verilator/tsn_fuzz ptp` | Message fields and state campaigns |

Read the [traceability table](../traceability/ieee8021as.md).

Historical integration detail remains [archived](../history/v1/design/GPTP_PLANE.md).
