# Fabric and bare-metal firmware ownership

Mark II moves ADP, ACMP, AECP, MAAP and SRP to bare-metal firmware.
No fabric option for these five stays in the end state.
The fabric gPTP plane owns gPTP today.
A move to the control CPU [waits for measurements](https://github.com/kebag-logic/milan-fpga/issues/884#issuecomment-8195246915) (#884).

The split build is the shipping default since the flip (#665 S13), at VERSION `0x0003_0060`.
The all-fabric build stays built and gated at its major `0x0002` until the full qualification.

Qualification covers the suites, all streams, counters and audio soak.
Requirement approval precedes the switch-over; the processor is then deleted.

The [#664 ownership decision](https://github.com/kebag-logic/milan-fpga/issues/664#issuecomment-6009576644)
and [service-budget ruling](https://github.com/kebag-logic/milan-fpga/issues/664#issuecomment-6009675758) govern this contract.
The [2026-10-31 decisions](#mark-ii-end-state) remove its permanent all-fabric option.

The split image builds on F0, the packet mailbox, and F1, the saved-state store.

<!-- milan-feature-status:start -->
| Feature ID | Status | Canonical value |
|---|---|---|
| `gptp.fabric-product-owner` | `implemented` | - |
<!-- milan-feature-status:end -->

## Contents

- **[1. Ownership rule](#1-ownership-rule)** -- Owners per function, the end state and deletions.
- **[2. Boot sequence](#2-boot-sequence)** -- Orders image validation, saved-state apply and entity enable.
- **[3. Fabric publication boundary](#3-fabric-publication-boundary)** -- Keeps gPTP and media observations coherent for either control owner.
- **[4. Verification-only option OFF](#4-verification-only-option-off)** -- Separates ownerless gPTP test hardware from supported control placements.
- **[5. Known incomplete boundaries](#5-known-incomplete-boundaries)** -- Distinguishes merged foundations from integration and physical proof.
- **[6. Verification boundary](#6-verification-boundary)** -- Defines unit tests, service hooks and the acceptance sequence.
- **[7. Version and default flip](#7-version-and-default-flip)** -- Reserves major 3 for split images and pins the landing checks.

## 1. Ownership rule

Each function has exactly one authoritative state owner.
Ownership is fixed at build time, never concurrent.

In the transition, both placements keep wire semantics and timing.
Mixed placements keep cross-function response, state and notification ordering.

The shipping split image already runs ADP, ACMP, AECP with MVU, MAAP and SRP in firmware.
The second column is the all-fabric build, which stays until the switch-over.

| Function | All-fabric build | Mark II end state | Shared contract |
|---|---|---|---|
| ADP | protocol processor | bare-metal core | Advertise/discover/depart; no independent advertiser conceals a stopped core |
| ACMP | protocol processor | bare-metal core | Binding and probing state; commit applied state before successful responses |
| AECP/AEM and MVU | protocol processor | bare-metal core | Descriptor serving, commands, locks, unsolicited notifications and counter serving |
| MAAP | selected fabric allocator | bare-metal core | Allocate, defend, announce and withdraw addresses, per AVB interface (Milan v1.2 8.3.3.1) |
| SRP (MRP, MSRP, MVRP) | protocol processor | bare-metal core using lwSRP | Registration and admission decisions; coherent licence updates, per AVB interface (Milan v1.2 8.3.5) |
| Boot, identity, diagnostics and saved-state orchestration | bare-metal core | bare-metal core | Generated image identity and transactional persistence; a save is durable within 0.5 s (NFR-REL-03) |
| Framing, timestamps and ingress filtering | fabric | fabric, on both ports | Only relevant control input reaches the core; rate limits bound load |
| gPTP protocol, servo, BMCA and peer delay | fabric gPTP plane | fabric gPTP plane today. gPTP moves to flexPTP on the control CPU when measurements show fewer FPGA resources and no loss of quality against the fabric plane; hardware timestamps and the PTP clock stay in the fabric ([#884](https://github.com/kebag-logic/milan-fpga/issues/884#issuecomment-8195246915)). The surveyed fork serves one port per image, so one instance per AVB interface is an open owner question (#884) | One time owner per AVB interface (Milan v1.2 8.3.4), atomic public state |
| PHC and event-message timestamps | fabric | fabric, one timestamp unit per port | Timestamps at the measurement plane, corrected for its latency (IEEE 802.1AS-2020 8.4.3) |
| AVTP/AAF/CRF, physical audio and media clocks | fabric | fabric: the [shared stream engines](design/MARK_II_STREAM_ENGINES.md) beside the media clock | Audio deadlines have no firmware service dependency |
| Media counters and admission enforcement | fabric | fabric | Coherent observations and applied licences; firmware serves protocol views |
| Control timer deadlines and elapsed-time source | fabric | fabric, posting events to the core | Firmware handles events within the control-service bound |
| `milan_csr` | configuration, information and diagnostics | information and diagnostics only | Diagnostics stay in fabric and are read through it (D2); firmware-owned settings reach the fabric through the publication block |

The protocol owner holds state, rather than a second writable replica.
Fabric observations remain authoritative even when AECP serves their counters.
State-apply acknowledgements must precede responses promising that state.
Acknowledged state is the only state a controller sees, in responses, reads and notifications.
A change not yet acknowledged waits undone behind IN_PROGRESS, then is answered once, done or failed.
A lock that expires holds, by its owner, until the datapath acknowledges its release.
Response transmission must precede the unsolicited notification it causes.
This includes ACMP responses followed by AECP notifications (#653).
Milan v1.2 5.4.5.2 and IEEE 1722.1-2021 7.5.2 remain normative.

[NFR-SCOUT-01..03](reference/FR_NFR.md#34-fabric-scale-out-and-future-ports)
constrain capacity, placement and service timing.
The release architecture uses one control hart: in the split placement it is RV32IM, with a 16 KiB two-way set-associative instruction cache (64-byte lines, LRU replacement, one refill at a time) and the coherent 8 KiB direct-mapped data cache (64-byte lines), coherent with the DMA port, with the mailbox, CSR and flash windows uncached; in the all-fabric placement it is RV32I and stays cacheless.
In the split placement the hart runs on `sys`, the 100 MHz bus clock the mailbox and its record mover run on, with no CPU clock of its own and no crossing, and a split CPU in any other domain is refused ([owner decision of 2026-10-30](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6514866239), `milan_soc.CTRL_CPU_CD`).
The all-fabric hart keeps the bare-metal build contract's clock, the Milan clock; the Milan datapath clock does not change.
Media capacity grows through fabric contexts, channels and sample rates.
Protocol state grows through static pools sized from the entity model.
Every supported shape must meet the same service bound.

### Mark II end state

The owner fixed the end state on 2026-10-31.
This page restates its decisions.
One has a condition since: the move of gPTP (#884).

- [The protocol processor is removed](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6545457321).
  ADP, ACMP, MAAP, SRP, AECP and saved state become firmware.
- The fabric gPTP plane owns gPTP today, in `KL_gptp_shadow`.
  gPTP [moves to flexPTP](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545820658) on the control CPU under [two conditions](https://github.com/kebag-logic/milan-fpga/issues/884#issuecomment-8195246915).
  Measurements show fewer FPGA resources, the CPU's block RAM counted.
  They show no loss of quality against the fabric plane.
  Quality means accuracy, lock time, grandmaster change and Pdelay turnaround.
  All of it holds at the worst CPU load.
- Hardware timestamping stays in fabric, on both ports.
- `milan_csr` stays, for information and diagnostics only.
- `milan_dp` keeps only the crossbar and the stream endpoints.
  The media clock, MAC and time plane sit beside it.
- Frame filtering stays: the TCAM and the mailbox ingress filter.
- [The shape is 32x32](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545621753) on one TDM8 bus.
  Each 16x16 logical stream is redundant on both networks.
- [LiteX is removed in three stages](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545999204).
  The [area plan](design/MARK_II_AREA_PLAN.md#litex-removal-stages) lists them.
- Below 20,000 LUTs is a ceiling, not a goal.
  [NFR-RES-01](reference/FR_NFR.md#35-resource-reliability-and-the-rest) records it; the image goes as low as possible.

The [core survey of 2026-11-01](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6551164172) proposes a `flexptpd` source.
That proposal is not an owner decision.

- The source is the public [`kebag-logic/flexPTP`](https://github.com/kebag-logic/flexPTP) repository.
- That repository is MIT-licensed, a fork of `epagris/flexPTP`.
- The surveyed revision is branch `gptp` at `d116d3d`.
- The owner confirms that source and licence before adoption.
- Its one global core state allows one port per image.
- Two-port use is an open owner question (#884).

The [stream-engine design](design/MARK_II_STREAM_ENGINES.md) covers the 32x32 datapath.
It also derives the talker latency and save bounds.

### Transition and deletion

The all-fabric build stays as the second build until qualification.
Qualification means the firmware passes its suites and the bench.

The switch-over deletes the processor and its build switch.
No all-fabric build remains, so nothing is maintained twice.

The fabric gPTP plane is no part of that switch-over.
It stays until the firmware meets both conditions (#884).
The firmware must also pass the gPTP bench qualification.

Then `KL_gptp_shadow` is deleted and the timestamp units remain.
No function keeps a fabric fallback after its own switch-over.

### Packet mailbox interface

[F0's design](design/MAILBOX_SPLIT.md) defines several packet mailboxes.
Its [generated contract](reference/MAILBOX_CONTRACT.md) defines the byte-exact interface.
The single source is [the mailbox YAML](../sw/mailbox/mailbox.yaml).
It generates the fabric skeleton/package, C header and reference documentation.
Those outputs must remain mutually consistent.

Each protocol channel has receive and transmit block RAM rings.
Counter writes act as doorbells; one interrupt combines enabled causes.
The host uses 32-bit accesses only, with no DMA.
Records publish atomically after their payload words are complete.
TX records leave MRP first, then in commit order across the other channels, using `SEQ` (#1109).
This preserves response-before-notification order despite egress stalls.

An ingress filter applies protocol-specific acceptance and rate limits.
It delivers only frames relevant to the selected control function.
The fabric also posts timer, GM-change, link and tick events.
Coalesced events retain their defined state and elapsed tick count.
The [F0 contract](design/MAILBOX_SPLIT.md#rings-records-and-events) defines those details.

A publication block carries firmware-owned class-D state to the fabric.
It holds the talker DA gate, each sink's bound and started states and stream_id, and the SRP licence, Talker declarations, idle slope and Domain.
It carries every class-D value the datapath reads on the wire.
A census elaborates the datapath with CI's pinned sv2v and Yosys and follows each net the processor wrapper cell's class-D ports drive through the netlist.
It does so in every shape the builder builds: run.sh's recipe at the module's defaults, and each `configs/*.yaml` (five at this head, from one to eight streams) with its generated header, the parameters the builder states for it and the define `SYNTHESIS`.
It fails `rtl-fast` on a read the block does not carry and no ruling excludes, and on a status or answer-face read that reaches the wire, in any shape.
It also fails when the shapes differ in their reads.
Each owner writes a value before the response that promises it.
The split placement's datapath reads the block through a build-time selection, never a runtime multiplexer.
The [publication contract](design/MAILBOX_SPLIT.md#the-publication-block) defines its layout and writers.

`milan_datapath` takes the control face as eleven struct ports, beside two octet streams for the control frames.
The mailbox contract generates the struct types, so a new field needs no new port.
[Interfaces](design/INTERFACES.md#3-the-hdl-side) explains them.

The split also removes the processor wrapper's other faces.
A port census names each port of the wrapper cell under one class, in every shape.
The classes are class-D, firmware setting, request window, event, mailbox path and gone.
A gone output must reach only its ruled terminals, never the wire.
Contract 2.3 adds a face block per interface for the settings, windows and events.
Each setting holds until the datapath acknowledges its commit, within a bound.
Each window request holds until the answer carrying its tag, or a bounded timeout.
A response promises an AECP setting only once the datapath acknowledged its commit.
Until then the command answers IN_PROGRESS and its change waits undone, so reads report the acknowledged values.
Acknowledged within 100 ms, the change is done and answered SUCCESS; otherwise the command fails and the core keeps the values in force.
The datapath ends at them too, holding the undone value until it takes the republished block (see [the undone value after a failed change](design/MAILBOX_SPLIT.md#the-firmwares-writer)).
Other changes are refused meanwhile, and until every interface holds the values in force again.
The [face contract](design/MAILBOX_SPLIT.md#the-processors-other-faces) defines its classes, layout and writer.

Each host supplies a bus adapter to the same window.
F0 implements Wishbone and AXI4-Lite adapters.
A hard-core AXI4 host requires its own conforming adapter.
Portable C11 protocol modules use a small HAL.
Target MMIO and host mailbox models implement the same seam.
Doorbell ordering requires device memory or the platform's explicit barrier.
No compiler intrinsics belong in protocol code.

### Bare-metal-first firmware

The [bare-metal directive](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-5992455815)
requires one event loop, no OS, heap or dynamic threads.
Mailbox interrupts, doorbells and fabric timer events drive bounded passes.
All state and allocations come from model-sized static pools.
SRP integrates lwSRP through its ports, rather than a private rewrite.
Integration fixes belong upstream; the project tests its adapter.
The fabric centisecond event drives the timer port without lost ticks.

The [control firmware](../sw/firmware/ctrl/README.md) supplies F0's HAL and ADP slice.
The [saved-state store](../sw/firmware/ctrl_nvm/README.md) supplies F1's separate flash port.
They share a monotonic elapsed-time requirement, independent of PHC steps.
NVM work must fit the event loop's total service bound.

## 2. Boot sequence

1. Configure the FPGA from the paired bitstream.
2. Keep ADP advertising and AECP service disabled during validation.
3. Program generated identity and static product policy.
4. Verify the paired generated AEM image and its CRC.
5. Install it for the selected AECP owner's descriptor access.
6. Read and validate saved state before releasing AECP.
7. Apply accepted bindings, then the model-validated D3 state transaction.
8. Release AECP only at an accepted boot terminal.
9. Start ADP only when AECP and ACMP can accept requests.

Milan v1.2 5.6.1 requires that final readiness ordering.
The current all-fabric image provisions the processor descriptor window.
It restores through the processor and the shipping NVM backend.
For the split, F1's [boot contract](../sw/firmware/ctrl_nvm/README.md#boot)
validates KLJ2 slots and applies state through the state port.
Bindings precede formats, maps, their settle step and names.
A failed D3 apply rolls back that transaction to defaults.
An unproven model or failed rollback remains CLOSED.
COMPLETE, DEFAULTS and BLANK permit AECP release as specified there.
An UNREAD slot holds write-back; it supplies no trusted generation.

Changed persisted state is latched from its authoritative owner.
F1 writes the inactive slot and verifies the committed container.
Its [write-back contract](../sw/firmware/ctrl_nvm/README.md#write-back)
preserves complete-old-or-new recovery across power loss.
F1's capture timing is the [owner's decision of 2026-10-29](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6504551000), option (c).
F1 is not held to D5's 24.5 ms capture bound.
F1 holds no owner while it captures.
A change behind its cursor joins the capture or is the next save's (DR2a, #920).
So the hold that bound protects does not exist in the split.
Each F1 step stays bounded by T_svc, under [FR_NFR 3.4.1](reference/FR_NFR.md#341-control-service-budget-and-normative-timing) as amended (20 ms, graded per family).
The total capture time has no bound of its own; it is measured and recorded.
A power loss inside it loses at most the unsaved change, because the previous slot stays valid.
The 24.5 ms bound covers the current flash writer's capture, which `scripts/check_nvm_capture.py` holds.
The boot deadlines remain integration obligations.
The split image links F1.

The gPTP engine and PHC run independently of descriptor enumeration.
A missing AEM image does not create another time owner.

## 3. Fabric publication boundary

The fabric commits its selected gPTP state atomically.
GM, parent, PathTrace, delay, sync and asCapable share that transaction.
CSR and either protocol placement consume the same authoritative snapshot.
ADP and AECP answers cannot mix generations of that snapshot.
The selected AECP owner generates corresponding Table 5.22 notifications.

The publication feeds:

- CSR `0x624/0x628`, `0x6E4`, `0x730/0x734`, `0x77C`, and `0x7E4`;
- ADP and AECP `GET_AVB_INFO` / `GET_AS_PATH` answers;
- observed-change notification signatures; and
- the fabric AVTP `tu` decision used by every talker.

Paired CSR reads retain the documented snapshot semantics.
Path count and tail remain one generation during protocol serving.

Only the gPTP plane writes it today.
The mailbox's publication block has no gPTP field, so firmware cannot fake gPTP health there.

After a move, firmware gPTP writes this publication, per AVB interface.
The same atomic transaction rule then binds that owner.
The fabric's AVTP `tu` decision still reads that publication.

## 4. Verification-only option OFF

`GPTP_PLANE_EN_P=0` remains verification-only, with no product image.
This is independent of control-protocol placement.

Both placements have the fabric gPTP owner today.
The option leaves with that plane, if gPTP moves.

In the ownerless test form:

- GM, parent, PathTrace and peer delay read zero;
- sync and asCapable are zero;
- AVTP `tu` is one;
- retired publication writes remain inert; and
- writes cannot create notifications, counters or ownership changes.

## 5. Known incomplete boundaries

F0's `--ctrl-mailbox` switch is default-off.
A config selects it with `control.placement: split`, as both AX7101 configs do.
It also selects M8a-1's [firmware block RAM](design/SPLIT_CONTROL_MEMORY.md), with no BIOS.
The [target platform](../sw/firmware/ctrl/plat/README.md) runs the boot sequence above on the split CPU, and a [simulation](../tb/verilator/ctrl_split_boot/README.md) boots it to ready.
The [placement switch](design/MAILBOX_SPLIT.md#the-placement-switch) builds that SoC's datapath without the processor.
It connects the publication block and the face block to the datapath.
The [two-placement simulation](../tb/verilator/milan_dp/README.md#the-two-placement-simulation-obj_twin_-665) runs the split firmware on that datapath beside the all-fabric one.
It compares what each MAC sent, with the gPTP plane off.
F1's flash port runs on the split SoC's generated map, and its state port on the image's owners.
Their [target cases](../tb/verilator/nvm_split_target/README.md) run on the split CPU's test SoC.
There every step is within T_svc at both points; the capture is recorded, not bounded.
At 8x8, with the CPU at 50 MHz and the bus at 100 MHz, it takes 103.4 ms of CPU time over 1.64 s elapsed.
Access counts and model time do not prove target service latency.
F2 to F5 must close the [timing hooks](reference/FR_NFR.md#342-control-service-test-hooks).

The all-fabric backend remains partially implemented under #70.
Physical gPTP acceptance remains #117.
Media-clock bench acceptance remains with #74 and #629.
Timestamp-latency measurements remain #64 and #213.
The [feature ledger](reference/MILAN_FEATURE_STATUS.md) records current implementation status.
The Mark II requirements do not upgrade those verdicts.

The 2026-10-31 end state adds design obligations, none implemented here:

- The gPTP move waits for its measurements (#884).
- The stream engines and second port are design only.
- The 32x32 saved-state format belongs to #823.
- The three LiteX stages each need a routed measurement.
- The 32x32 Block RAM estimate does not fit yet.

## 6. Verification boundary

The [unit-test directive](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6008744385)
applies to all Mark II software.
Protocol code remains C11; tests use GoogleTest and GoogleMock.
C++ tests include C interfaces through `extern "C"`.
Mocks cover the mailbox HAL, flash port and lwSRP adapter.
Every public function, state transition and error return requires coverage.
CI records gcov line and branch coverage for each change.
The protocol and saved-state target is 100% branch coverage.
Each exclusion needs a reason in the relevant test README.
A ratchet refuses coverage reductions.
The test listener prints `checks: N   failures: M`.
Existing mutation arms remain graded.
lwSRP's upstream suites run unchanged at the pinned revision.
Coverage fixes for that upstream code go upstream.

F0 and F1 merged with their existing tests and mutations.
FT adds the framework, tally listener, coverage gate and CI wiring.
FT also ports F0/F1 tests before F2 to F5 begin.
This document does not claim that FT has landed.

Each moved path must pass its named NFR-SCOUT-03 hook.
Host-model checks must include planted late-service and ordering defects.
Target measurements must cover the full composition at each supported shape.
Bench acceptance must exercise all streams, counters and the audio soak.
All-fabric and mixed placements retain equivalent PDU and state-transaction behavior.
The [#640 latency ruling](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-5990755268)
also preserves restart, fast-connect and saved-state capture bounds.
The saved-state capture bound is D5's 24.5 ms on the current flash writer.
F1 is held to T_svc per step instead ([section 2](#2-boot-sequence)).

Documentation gates establish document consistency, not those runtime claims.
The [verification contract](../CONTRIBUTING.md#3-verification-bar) remains applicable to implementation.
Physical acceptance needs exact image hashes and measured wire evidence.

## 7. Version and default flip

Major `0x0003` identifies only images that run the split.
Merely building the idle F0 skeleton cannot claim major 3.
An all-fabric image retains its architecture identity.
MINOR remains a flat ordinal, continuous across majors.
The split firmware string is `3.<minor>.<patch>`, derived from CSR identity.
The [VERSION policy](reference/REGISTER_MAP.md#version-is-also-what-every-atdecc-controller-is-told-2026-07-28)
remains the single source for that derivation.

The flip (#665 S13) landed the chain below.
`milan_csr.sv` states `VERSION_SPLIT_MAJOR` beside `VERSION`.
The datapath's `CTRL_SPLIT_P` selects it, so a split image reads VERSION `0x0003_0060`.
An all-fabric image keeps `0x0002_0060`.
Only the defaults ROM's word for `0x004` differs between the placements.
The builder derives the firmware string at the config's placement: 3.96.0 or 2.96.0.

The default-flip PR must land the version chain together:

1. Record approved requirements and F1 to F5 bench evidence.
2. Select the split default and bind identity to actual placement.
3. Update the CSR version and regenerated ENTITY firmware string.
4. Pin and run all five current VERSION simulation assertions below.
5. Preserve a `VERSION >> 16` major-only assertion for every placement still built.
6. Update the CSR documentation, feature ledger and changelog together.
7. Run the full local and hosted implementation gates on that head.

Under the 2026-10-31 decisions the switch-over deletes the processor.
Its build switch and major-2 assertion leg go too.
The flip itself keeps both, so it reverts in one commit (#665 S13, NFR-SCOUT-02).

The firmware's differential suites keep the reused processor stimuli.
A gPTP move repeats this sequence for the fabric gPTP plane.

| Current VERSION simulation | Required landing assertion |
|---|---|
| `tb/verilator/csr/sim_main.cpp` | Complete CSR version for the selected architecture |
| `tb/verilator/milan_dp/sim_main.cpp` | Integrated datapath version |
| `tb/verilator/milan_dp/sim_nxn.cpp` | Every supported stream shape's version |
| `tb/verilator/milan_dp/sim_gptp.cpp` | Product gPTP option and version |
| `tb/verilator/milan_dp/sim_prune.cpp` | Pruning cannot misidentify the selected architecture |
| `tb/verilator/milan_dp/sim_split.cpp` | The split datapath's version and its major 3 (added at the flip) |

The five all-fabric simulations pin `0x0002_0060`; each elaborates `CTRL_SPLIT_P = 0`.

The assignment also names a retired major-only simulation.
That suite is absent from this base under #259's retirement.

The flip carries its `>> 16` assertion into two live suites.
`sim_split.cpp` tests major 3, and `milan_dp/sim_main.cpp` tests major 2.

`split_mutants.py` plants a split datapath whose CSR keeps major 2.
The major-3 check refuses it.

Do not restore a retired runtime merely to restore that assertion.
