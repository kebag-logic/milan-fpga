<!-- SPDX-FileCopyrightText: 2026 Kebag Logic -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->

# Grandmaster loss and recovery

One fabric owner handles every product transition.

No parallel state mirror participates.

<!-- milan-feature-status:start -->
| Feature ID | Status | Canonical value |
|---|---|---|
| `crf.media-clock-consumption` | `implemented` | - |
| `gptp.fabric-product-owner` | `implemented` | - |
| `notifications.change-events` | `implemented` | - |
<!-- milan-feature-status:end -->

## Contents

- **[Detection](#detection)** -- Identify each independent health transition.
- **[Ordering](#ordering)** -- Publish state without one-frame health leaks.
- **[Recovery timeline](#recovery-timeline)** -- Follow loss through renewed synchronization.
- **[Recovery bound](#recovery-bound)** -- State the 5 s bound and derive it.
- **[Media behavior](#media-behavior)** -- Continue transport while reporting uncertainty.
- **[Option-off behavior](#option-off-behavior)** -- Preserve honest ownerless failure values.
- **[Verification](#verification)** -- Exercise timeouts, ordering, and recovery.

## Detection

No grandmaster-loss message exists.

Receipt state machines infer each transition.

| Observation | Engine result | Public result |
|---|---|---|
| Announce timeout | Re-run best-master selection | GM and path may change |
| Sync timeout, GM priority1 below 255 | Age the port, re-run best-master selection | GM may become this station; `tu` asserts |
| Sync timeout, GM priority1 255 | Clear synchronized state | `tu` asserts; the GM stays |
| Pdelay failure, fifth lost response | Clear `asCapable` | Capability becomes false |
| Link loss: portEnabled false (IEEE 802.1AS-2011 10.2.4.11) | Clear `asCapable` at once; send nothing | Capability becomes false |
| Better Announce | Select new priority vector | GM and parent change |
| Valid Sync pair | Update servo | Synchronization may recover |

A Sync timeout ages the port only while gmPresent holds.

This station may take the grandmaster role.

Its first Announce then leaves in that handler (FPGA-gPTP #106).

A queued Announce may re-elect a grandmaster at that instant.

With transmit credit, the master Announce leaves first.

Without credit, the next 1 s beat tries again.

The mastership then runs on this oscillator (FPGA-gPTP #107).

It does not keep the departed grandmaster's rate.

The rule is IEEE 802.1AS-2011 Figure 10-13 with Cor1.

FPGA-gPTP #89 adopted it.

Four consecutive lost Pdelay responses keep `asCapable` (Figure 11-8, FPGA-gPTP #90).

A link loss clears `asCapable` at once (FPGA-gPTP #94).

A known GM may remain unsynchronized.

Consumers must examine both identity and health.

## Ordering

Microcode stages every publication field first.

`pub_commit_o` exposes one complete tuple.

The wrapper copies that tuple atomically.

`pub_disc_o` identifies discontinuity before copying.

Clock validity consumes that live pulse.

Therefore `tu` asserts on the commit edge.

No frame sees new identity with old health.

PHC settime and adjtime also trigger holdover.

Holdover lasts 2 to 2.25 seconds.

A followed media clock holds 5 seconds longer.

See [Uncertain time](MEDIA_CLOCK_FOLLOWING.md#uncertain-time).

## Recovery timeline

```mermaid
sequenceDiagram
    participant Peer
    participant Engine
    participant Publication
    participant Talker
    Peer--xEngine: Announce or Sync stops
    Engine->>Engine: Receipt timer expires
    Engine->>Publication: Commit unhealthy state
    Publication->>Talker: Assert tu immediately
    Peer->>Engine: Qualified messages resume
    Engine->>Engine: Requalify path and servo
    Engine->>Publication: Commit synchronized state
    Publication->>Talker: Clear tu after holdover
```

Recovery requires protocol qualification.

Software writes cannot manufacture it.

## Recovery bound

The owner fixed this bound on 2026-09-23.

The decision is on [#117](https://github.com/kebag-logic/milan-fpga/issues/117#issuecomment-5795898094).

| Quantity | Value |
|---|---|
| Starts | The grandmaster's return: its first Announce or Sync on the link |
| Ends | The port reports `asCapable` and synchronized state |
| Bound | 5 s |
| Media | Recovers within one further stream restart |

The derivation sums three terms.

| Term | Value | Derivation |
|---|---|---|
| Announce receipt timeout | 3 s | 3 announce intervals of 1 s |
| Sync receipt timeout | 0.375 s | 3 sync intervals of 125 ms |
| Margin | 1.625 s | the remainder to the stated bound |
| **Total** | **5 s** | 3 + 0.375 + 1.625 |

Both timeouts use the Milan intervals.

The margin is not assigned to one mechanism.

Silicon evidence waits for `tu` to clear as well.

That includes the holdover of 2 to 2.25 s.

The [#117 findings](../findings/117_GPTP_SILICON_EVIDENCE.md#step-3-gm-loss-and-return) record six measured cycles.

## Media behavior

Licensed streams continue during transitions.

Every talker reports uncertainty through `tu`.

INTERNAL keeps the MMCM plan's media clock.

CRF or AAF selection activates the MMCM servo.

Reference unlock moves that servo into HOLDOVER.

The held trim keeps audio samples moving.

Grid alignment continues while TDM markers continue.

Selecting INTERNAL disengages the servo.

Grid alignment stays engaged (#629, A2-a).

Publication changes feed notification scheduling.

Consumers receive one coherent state generation.

### Media re-base on a PHC step

Each step of the [step policy](TIME_SYNC.md#step-policy) is one counted event.

Issue #387 decided its render re-base and continuity behavior.

Since #632 the render stage takes no re-base.

The table below states what meets the decision now.

The [#602 ruling](https://github.com/kebag-logic/milan-fpga/issues/602#issuecomment-5859297355) supersedes its PHC-step restart obligation.

A PHC-only re-base preserves the INTERNAL/CRF media-clock source.

It signals `tu`, without changing `mr` or MEDIA_RESET.

Real source changes and selected-CRF causes still require `mr`.

A simultaneous PHC step neither adds nor suppresses those restarts.

Milan Annex B.1.2 is informative.

It conditionally preserves lock.

Its text does not prohibit `mr`.

The no-GM-only-toggle rule is this project's adopted product rule.

B.1.1 literally specifies 0.25 seconds of `tu`.

The project interprets that duration as a minimum.

The implementation holds `tu` for 2 to 2.25 s.

| Element | Decided reaction to one step | This tree |
|---|---|---|
| `tu` | Rises on the step; clears after 2 to 2.25 s of holdover | Yes: `KL_ptp_clock_validity` takes the plane's step pulse |
| Render stage (#386, then #632) | Re-centres in "one bounded, counted event" (decision part b) | Met without a re-centre since #632: the presentation stage `KL_render_queue` places a PDU by its own timestamp against the domain's media event, which steps with the PHC, and its frame count does not step. Two kinds of PDU go by the count instead (#1335, [Uncertain time](MEDIA_CLOCK_FOLLOWING.md#uncertain-time)): every PDU during a hold, and at any time a PDU that carries `tu` 1. Where the timestamp places, the bounded, counted event is the PDUs stamped in one time base and placed in the other: each is refused and counted (`late_o`, `early_o`), and their frames are one counted slip. Neither a step nor a grandmaster identity change empties or re-centres it; the builder census pins its flush to the bind wipe. Until #632 the #386 setpoint stage re-centred once at the next PDU end, counted in its recentre tally |
| Media grid aligner's phase reference | "the render elastic stage (#386) and the media grid aligner's phase reference re-centre in one bounded, counted event" (decision part b) | No re-centre: `KL_media_grid_align.sv` has no PHC or step input. Under CRF selection a step reaches it only through the CRF-steered grid. The CRF servo discards the window a local PHC step lands in (#539); the receiver excludes talker-step rate samples (#546). The servo now excludes every local slew-overlapped window (#545 closed). By [owner decision on #387](https://github.com/kebag-logic/milan-fpga/issues/387#issuecomment-5810378282) the aligner gets no re-centre of its own: part b is met by keeping the step out of its reference, #539 isolating it at the servo and #545 and #546 closing the remaining paths. Option B, an explicit counted re-lock, is revisited only if #545 or #546 cannot close its path |
| Packet NCO | Not named by the decision | No PHC or step input |
| CRF servo | Keeps its window guard | Yes: `KL_mmcm_drp_servo` discards the window a local PHC step lands in, trim and integrator held, and counts it in `MCSRV_STAT[15:10]` (#539). It still discards a window above 1024 ppm. The receiver invalidates rate history on tu transitions or timestamp jumps (#546). After 256 clean intervals, sampling resumes; lock and integrator hold meanwhile. Local policy-slew overlap also discards and counts each affected window, including its partial tail (#545 closed). Integrator, trim and LOCKED hold; clean windows resume directly |
| Outgoing `mr` (IEEE 1722-2016 4.4.4.3) | Unchanged for a PHC-only step ([#602 ruling](https://github.com/kebag-logic/milan-fpga/issues/602#issuecomment-5859297355)) | `mcr_restart_p_w` takes only selected-CRF lock edges (its disruption and, since #761, its return) or received-`mr` propagation. Source changes remain detected inside `KL_media_clock_restart`. The gmstep leg checks the exclusion and both legitimate causes; option-off legs check INTERNAL adjtime and settime |
| Talker MEDIA_RESET (Milan Table 5.4) | No step-only increment ([#602 ruling](https://github.com/kebag-logic/milan-fpga/issues/602#issuecomment-5859297355)) | `KL_talker_diag_ctx` still counts intervals containing transmitted `mr` toggles. The gmstep leg checks no increment before or after the isolated step. Option-off legs check software settime adds none |
| A step while an `mr` restart is pending | The PHC-only step adds no request ([#602 ruling](https://github.com/kebag-logic/milan-fpga/issues/602#issuecomment-5859297355)); the genuine restart continues | The engine still merges genuine requests until the first reported PDU carrying the adopted level. Its per-stream eight-PDU hold is unchanged. `tkdiag` T17 and T18 grade merging and the pending boundary |
| Licensed streams | Keep streaming (REQ-PTP-08) | Yes: `tu` gates no emission |

The render stage presents each sample on time (#632).

That is ordinary playback, by timestamps.

In a hold, a PDU goes after its predecessor (#1335).

So does a PDU that carries `tu` 1, hold or not.

[Uncertain time](MEDIA_CLOCK_FOLLOWING.md#uncertain-time) has that rule.

A step moves instants and talkers' timestamps together.

So its queued frames keep their places, and nothing re-centres.

Where timestamps place, a grandmaster step refuses only split PDUs.

The identity change alone refuses none.

Whether a restart is pending depends on one stream.

It waits for that stream's hold.

Then it waits for a PDU at the new level.

So the restart target is per stream since #387.

The `milan_dp` gmstep leg drives one 1.5 s grandmaster step.

Its servo never locks, because its MMCM model answers zero.

Its peer sends `tu` 0.

So no hold starts, and timestamps place each PDU.

It grades these rows:

- `tu`: set at the commit, held past the step's holdover.
- Render stage: PDUs stamped across the steps refused, counted.
- Render law: every other PDU presented once, at one offset.
- `mr` and MEDIA_RESET: neither changes across the PHC-only step.
- Source change and selected-CRF `mr`: each propagates one toggle.
- Coincident settime and received CRF toggle: exactly one outgoing toggle.
- Streams: the talker keeps streaming and the listener stays locked.

It does not grade these:

- The grid aligner: the leg holds the TDM clocks.
- The CRF servo loop: its DRP answers zero. `Vphc_step` grades step and slew discard (#539, #545). The gmstep slew phase grades connection and release alignment.
- An lwSRP licence: the escape bit opens the talker.
- Pending genuine restarts: `tkdiag` T17 and T18 grade merging.
- The physical re-base: the #117 bench measures it.

Five negative controls join it in the default sweep:

- the PHC re-base restart term restored;
- the source-change term removed;
- selected-CRF `mr` propagation removed;
- the grandmaster's identity change empties the render queue;
- the step empties the render queue.

Each fails a named check of the leg.

The `milan_dp_gm_steps` suite runs the leg and these controls.
They run the leg without its #621 phase.

The two render controls empty the queue instead.

That is what #387's re-base would do now.

Each loses PDUs the clean leg presents, uncounted.

Each fails `render: every PDU not presented was refused by the stage and counted once`.

No fill exists for a step to drift.

With no hold and `tu` 0, a PDU follows its timestamp.

[#387's correction](https://github.com/kebag-logic/milan-fpga/issues/387#issuecomment-5802264260) covers the retired #386 stage.

`make -C tb/verilator/milan_dp_gm_steps gmstep-mutants` plants all 22 controls.

Each runs on the whole leg.

Three slew-path controls break the policy level.

They tie it low, drop its tail, or delay it.

Two more render-queue controls drop a count.

One leaves refusals uncounted; one leaves a gap uncounted.

Four controls break `tu` or the licence.

`tu` comes four cycles late, or the holdover is not re-armed.

`tu` stops the talker, or the grandmaster change stops it.

That stop waits for the talker's open gate.

So it lands at the change to GM B.

Since FPGA-gPTP #82 the detector also pulses at boot.

The station's own identity then gives way to GM A.

That pulse comes before the talker opens.

Five controls restore PHC-only causes on the INTERNAL option-off leg.

They restore settime, adjtime, or both together.

Two delay the adjtime cause by 16 and 256 cycles.

Another control suppresses a genuine restart during a PHC re-base.

The coincidence phase must reject that suppression at run time.

The last control exempts the boot identity from the detector.

It must fail the baseline's record of that pulse.

IEEE 802.1AS-2011 makes it a grandmaster change.

## Option-off behavior

Option-off hardware exists only for verification.

It has no protocol or PHC owner.

| Output | Defined value |
|---|---|
| GM, parent, path | Zero |
| Peer delay | Zero |
| Synchronization | False |
| `asCapable` | False |
| `tu` | True |

Legacy writes remain acknowledged and ineffective.

## Verification

| Test | Covered transition |
|---|---|
| Donor engine suite | Timeouts, selection, servo recovery |
| `gptp_shadow` | Atomic state and immediate discontinuity |
| `clkvalid` | Holdover, steps, and option-off values |
| `milan_dp` | Public CSR and protocol consumers |
| `milan_dp_gm_steps`, the `milan_dp` gmstep leg | One 1.5 s grandmaster step under CRF selection: `tu`, the render queue (the PDUs stamped across the steps refused and counted, their frames one counted slip, every other PDU at one offset, no flush), stable `mr` and MEDIA_RESET, stream continuity; five negative controls in the sweep; `gmstep-mutants` runs 22 controls plus two clean legs, 24 checks |
| `crf_rx` talker_step | Connected receiver and servo: +/-150 us talker-only steps and steps at both ends. The 600 ms listener lag and talker-only cases require a boundary inside crossing history; the 100 ms lag checks guard interaction. Sampled validity, continuous LOCKED state, held integrator and fresh rate recovery; quiet traffic cannot satisfy withholding |
| `crf_rx` discontinuity | Both tu edges, unmarked steps, refill boundaries and isolated detector mutants |
| `tkdiag` | A restart request on a pending one merges: one toggle, never a cancellation (T17). Pending ends at the first PDU at the adopted level (T18) |
| `media_grid_align` | Alignment, watchdog, and recovery |
| `tsn_fuzz` | Storms, malformed pairs, drought recovery |

Physical acceptance against the reference peer remains issue #117.

Its switch-cycle measurements are in the [findings](../findings/117_GPTP_SILICON_EVIDENCE.md).

Silicon grid comparison remains issue #74.

Historical timelines remain [archived](../history/v1/design/GM_LOSS_RECOVERY.md).
