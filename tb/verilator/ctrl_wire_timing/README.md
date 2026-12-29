<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# Wire timing in the split simulation (#665 S8)

This harness runs the split placement's platform image on the split CPU, cycle by cycle, with the datapath connected, and grades what leaves and enters the datapath's MAC boundary.
Its contract is [#868](https://github.com/kebag-logic/milan-fpga/issues/868), the plan's section S8 of #665, with the ruling on its points and load ([issuecomment-6755260058](https://github.com/kebag-logic/milan-fpga/issues/868#issuecomment-6755260058)) and the ruling on its reviews ([issuecomment-6788719673](https://github.com/kebag-logic/milan-fpga/issues/868#issuecomment-6788719673)).
The grader works offline, on the log a run leaves.

The harness has long runs at the shipping 1x1 shape and short runs only at 8x8 with two interfaces, each without load and with the composed load.
At 8x8 the short paths are measured in 32 draws; the announce interval and the advertise periods are not.
It grades:

- the ACMP round trips under Milan v1.2 Table 5.26's 200 ms, each bind with the PROBE_TX it causes, and each unbind (#868 item 1);
- every MAAP probe interval strictly inside IEEE 1722-2016 B.3.4.2, and each frame's egress under the 11 ms reserve (item 2);
- the AECP response time under 240 ms, every response with the status its scenario states (item 3);
- at 1x1 alone, every MAAP announce interval strictly inside B.3.4.1 (item 2), and the ADP advertise period inside this project's 4,998 to 9,400 ms, around the 5 to 9 s that Milan v1.2 Table 5.50's two timers sum to (item 3);
- its planted controls: an egress delay past the reserve, and a grader with a shifted clock (item 4);
- the bench itself: the line's rate and gaps, the audio streams the shape sends, and the load the run asked for.

The 1x1 short paths run in CI (item 5); the announce interval and the advertise periods run in a [local campaign](#the-local-campaign).
The CI run guards and the campaign carries the claim: CI makes 16 draws without load and 8 with it, enough to catch a change that breaks a path or the bench, and the figures that support a bound are the campaign's.
The campaign has not been run at 8x8, so no bound rests on a figure of that shape yet.

## Contents

- **[Run](#run)** -- The prerequisites, the build once and its reuse, the CI step, the campaign unit, the regrade and the self-test.
- **[The composition](#the-composition)** -- The CPU half, the split top at each point, and what the testbench models between them.
- **[The stimulus and the load](#the-stimulus-and-the-load)** -- Each draw, the seeds, and the composed load with its four stated differences.
- **[What is graded](#what-is-graded)** -- The clock check, the commits, and each path with its clause and bound.
- **[Results](#results)** -- Every distribution at both points, without and with the load.
- **[The local campaign](#the-local-campaign)** -- Four units to the second ANNOUNCE: the command, the seeds, the wall time and every distribution, with the announce interval and the advertise periods.
- **[Controls and self-test](#controls-and-self-test)** -- The grader's controls and the plants on every real log, each refused or found by its own words.
- **[Limits](#limits)** -- What the simulation leaves out, which limits are ours, and what the points share.

## Run

Use the [CPU budget harness's prerequisites](../ctrl_service_budget/README.md#run-and-reproduce): the product LiteX tree, the pinned RV32 SDK, Verilator and the offline CPU generator (`COURSIER_MODE=offline`, `SBT_OPTS=-Dsbt.offline=true`).
Build with CI's own SDK when a local run is to say something about the CI job: install it with `python3 scripts/ci_rv32_sdk.py --destination <new directory>` and name its `bin/riscv32-linux-gcc` in `MILAN_RV32_CC`.
Another SDK with the same GCC, but other binutils, linked one instruction more into the startup code, so the boot and every timer drawn from its clock were others (#1324); with CI's the image is CI's byte for byte.
The tsn-c-stack and lwSRP submodules must be initialised.
Keep build and output directories outside the checkout.
The grader's self-test builds nothing, but it asks `make` and git for the build's source list, so it needs the same submodules as a build: those the CI job checks out.

```sh
python3 -B tb/verilator/ctrl_wire_timing/run.py --self-test
python3 -B tb/verilator/ctrl_wire_timing/run.py --ci --build-dir /tmp/wire-ci
python3 -B tb/verilator/ctrl_wire_timing/run.py --point 8x8 --build-dir /tmp/wire-8x8 --draws 16 --load composed
python3 -B tb/verilator/ctrl_wire_timing/run.py --build-dir /tmp/wire-8x8 --reuse-build --draws 16 --load none
python3 -B tb/verilator/ctrl_wire_timing/run.py --campaign --build-dir /tmp/wire-ci --seed 1 --load none --out /tmp/camp0
python3 -B tb/verilator/ctrl_wire_timing/run.py --build-dir /tmp/wire-8x8 --regrade --out /tmp/wire-8x8/results/none-s0
```

A first run at a point builds once ([`wire_build.py`](wire_build.py)); `--reuse-build` runs again on that build, and refuses it when any recorded input changed.
The record is every input the model is built from or reads when it runs: the image, the ROM files and the generated headers; this harness's model, export and build; the build's tools elsewhere, milan_dp's split recipe (its `Makefile`) among them; the recipe's own source list (`make print-split-srcs`: the datapath's, `KL_mbx`'s and `tb_split_top`'s) and the datapath parameters it was given; every file a Verilator run or the native compile read, from the dependency lists they leave; the checkout's modules the CPU half's export imported; the shape's config; and the firmware's source trees, the TSN stack's and lwSRP's among them, by one digest.
So a build is reused only at the tree it was built from.
`--ci` is the CI step: the self-test, the 1x1 build, and its two runs at once, without and with the load ([CI](../../../docs/testing/CI_WORKFLOWS.md)).
`--campaign` is one unit of the [local campaign](#the-local-campaign).
A run writes its stimulus (`wire.txt`), the testbench's lines (`wire.log`), `run.json`, `results.json` and `table.md` into its output directory, `results/<load>-s<seed>` under the build directory unless `--out` names one.
`--regrade` grades the log a run left.
A run's directory is one record: `run.json` holds the point, the draws, the seed, the load, the digests of the native model, of the whole build record, of the stimulus and of the log, and the model's exit status.
The build record (`build.json`) names every input with its digest, the ROM files among them: the model reads those when it runs, so its own digest does not tell two firmware images apart.
A new run first removes what an older one left, and a regrade the older results, before anything can be refused, so a refusal leaves no older table.
A grade is refused when the build, its record, the stimulus, the log or the status is not the recorded one, or when the stimulus is not the one that the recorded parameters give.
Every grade is followed by its two plants on the same log ([Controls](#controls-and-self-test)).
Exit 0 is a pass, 1 a finding or an escaped plant, and 2 a refusal.
`WIRE_JOBS` sets the build's parallel jobs (16 by default).

The split top's model is built by milan_dp's own split recipe (`make build-split`), its object directory in the build directory.
That recipe writes the suite's generated ROM and header files into `tb/verilator/milan_dp`, as every milan_dp leg does, and git ignores them.
The directory has no Makefile, for the [CPU budget harness's reason](../ctrl_service_budget/README.md#run-and-reproduce): the serial sweep discovers every Makefile.

## The composition

Two models run in lockstep on one bus clock, and no new simulation top is written:

- **The CPU half** ([`wire_soc.py`](wire_soc.py)) is the [CPU budget harness's](../ctrl_service_budget/README.md#the-test-soc) split SoC, built from its parts read only, with the [split boot simulation's](../ctrl_split_boot/README.md#the-soc-and-the-testbench) CSR window and UART pads.
  The CPU is the shipping VexiiRiscv with the split instruction cache, at the 100 MHz product clock (the owner's decision of 2026-10-30 on #665), on this base's own CPU clock input.
  Its firmware memory holds the platform image, linked unmodified and twice, as the split boot simulation links it.
  The one difference from those SoCs is the mailbox: only `KL_mbx_wb` and the record mover behind it, `KL_mbx_dma`, are built, and the mover's host port is on pads.
  The SoC has the PHY's MDIO pair and the link-status word on pads (`boot_soc.PhyBoundary`), so the image polls its PHY as the product's does ([The PHY poll](#the-phy-poll)).
- **The split top** is milan_dp's [`tb_split_top.sv`](../milan_dp/tb_split_top.sv): `KL_mbx`, `KL_mbx_cdc`, the two byte crossings and `milan_datapath` with `CTRL_SPLIT_P = 1`, built by its own recipe at the point's shape and interfaces ([its page](../milan_dp/README.md#the-split-placements-control-path-obj_split-665)).
  The datapath gets the shape's whole parameter set from the builder itself (`endstation_builder.datapath_params`, what the SoC's export instantiates): the streams, their channels, the clocks' rates and the receive filter among them.
  `wire_build.SUBSTITUTED` names the one parameter this bench replaces, `GPTP_PLANE_EN_P` (see [Limits](#limits)).
  The audio and TDM clocks run at the shape's own rates, toggled on the bus half cycles nearest their edges.

| Point | Shape | Interfaces | Audio streams of the shape | On interface 0's line | Each stream |
|---|---|---:|---:|---:|---|
| `1x1` | `endstation_ax7101_1x1_tdm8` | 1 | 1 | 1 | 8 channels: a frame of 234 octets every 125 us |
| `8x8` | `endstation_ax7101_8x8` | 2 | 8 | 4 | 8 channels: a frame of 234 octets every 125 us |

**Why four of the eight.** With two interfaces the platform gives source n to interface n modulo 2 (`source_interface`, [`ctrl_plat.c`](../../../sw/firmware/ctrl/plat/ctrl_plat.c)).
The firmware so advertises streams 0, 2, 4 and 6 on interface 0 and 1, 3, 5 and 7 on interface 1, and the datapath sends a stream only on the interface that declares it.
Interface 1 has no datapath in this bench, so its four streams are advertised there and not sent, and no figure here holds a line that carries all eight.

At 8x8 both halves build `KL_mbx` and `KL_mbx_wb` from the contract generator's two-interface variant, and the build refuses two variants that differ.
Interface 0 is the datapath's, through `KL_mbx_cdc`.
Interface 1 is not a second datapath: the split top gives it to the bench, which drives it as the CPU budget harness drives `KL_mbx`.
That is its link level and its frames at the mailbox's own byte boundary, between interface 0's frames.
Its commit is acknowledged at the contract's bound, and its windows, grandmaster and face events are idle.
The platform image at 8x8 with two interfaces is the planner's one ledgered point, `platform-8x8-two-interfaces` (59.0 RAMB36, [SPLIT_CONTROL_MEMORY.md section 5](../../../docs/design/SPLIT_CONTROL_MEMORY.md)), so its link and the CPU half's memory plan name that ledger.

The testbench, [`wire_main.cpp`](wire_main.cpp), joins them and models what neither holds:

- the host port: before each bus edge the CPU half's request reaches the split top and its answer comes back, until neither moves, so each model samples the other's settled outputs;
- `KL_mbx`'s millisecond: one pulse every 100,000 bus cycles, as `milan_soc.CtrlMailbox` counts it;
- the CSR window: each of the CPU's Wishbone accesses becomes one AXI4-Lite access on the datapath's port, on the 50 MHz datapath clock;
- the MAC boundary at 1 Gb/s: received beats are offered and sent beats taken at 2.5 bytes a datapath cycle, so one beat of eight every 6.4 bus cycles, 24 bytes apart between frames, a short frame counted as 60; the grader measures both on every frame ([The bench's own checks](#the-benchs-own-checks));
- interface 1 at 8x8: one byte a bus cycle in, every byte KL_mbx sends on it taken at once;
- the flash, the CPU budget harness's device model, blank, which refuses a write outside the flash map's journal; the UART, read only.

Every line it prints is a bus cycle count: `MS` each millisecond, `RXW` and `TXW` each frame's first and last beat at the MAC boundary, `STREAM` an audio stream's first frame and header, `TXS` each of its frames' first and last beat, length and sequence number, `RXB` and `TXB` the same as `RXW` and `TXW` on interface 1, `MTX` each frame's last byte leaving `KL_mbx`, `TXC` each mailbox transmit commit, `TMR` each timer command, `LOAD` each load queued (the cycle it was queued and its frames may go from, the timer slot whose arm queued it or `-` for a script step, its frames and its echoes skipped per interface), `CSRW` and `CSRR` each CSR access.
Each load frame carries the tag `load-<name>-<n>`, its load's n-th offer, so the grader counts the frames of each offer that reached the MAC.
`WIRE_HOST_LOG=<from>:<to>` adds, between those bus cycles, every host access and flash operation, for diagnosis; no grade reads them.

## The stimulus and the load

The stimulus ([`wire_scenario.py`](wire_scenario.py)) uses the CPU budget harness's frames and identities.
Every link is raised before the boot, and interface 0's is up for the firmware once its first poll publishes it, so MAAP acquires on interface 0 (IEEE 1722-2016 B.3) and ADP advertises (Milan v1.2 5.6.3.5) while the draws run.
Each draw takes 100 ms, up to 1 ms more for its phase, and nominally up to 125 ms more for each wait for a PHY poll, in three draws of four ([The PHY poll](#the-phy-poll)):

- a controller's BIND_RX (IEEE 1722.1-2021 CONNECT_RX_COMMAND, Milan v1.2 5.5.2) to STREAM_INPUT 0;
- the PROBE_TX it causes, answered by the talker's PROBE_TX_RESPONSE after a turnaround under 1 ms;
- an UNBIND_RX 60 ms later;
- 20 ms on, one AEM command, in turn READ_DESCRIPTOR (ENTITY), GET_CONFIGURATION, GET_COUNTERS on AVB_INTERFACE 0, GET_AVB_INFO (0x0027) on AVB_INTERFACE 0, GET_NAME and the MVU GET_MILAN_INFO, the CPU budget harness's AECP rows; each final response must carry SUCCESS, the status `AECP_COMMANDS` states for each.
  GET_AVB_INFO's command is IEEE 1722.1-2021 7.4.40.1's: a descriptor_type, AVB_INTERFACE, and a descriptor_index, 0.

For seed 0 the k-th draw waits k x 7,919 bus cycles more before its bind, modulo one millisecond, on top of all the waits before it, and its talker takes k x 6,007 cycles to answer, modulo the same; another seed draws both from its own generator.
A run ends 250 ms after its last draw, its last required ANNOUNCE and its first ENTITY_AVAILABLE: the longest response bound it grades, so every command's answer, or its absence, falls inside the log.
The PHY poll publishes the link up only after ADP has started, so the first ENTITY_AVAILABLE is due up to 4,000 ms after the link is up, a draw whose seed is the clock at that moment (Milan v1.2 5.6.3.5.3), and any change of the image can make it a late one.
A run waits for it until 4,500 ms at most, past its latest moment and its egress bound when the link is up within 100 ms of the start; an entity that does not advertise by then has no sample, which is a finding.

**The load** (the ruling on the points and load, its item 3) is the CPU budget harness's composed load (`scenario.composed_load`): every receive channel's admitted burst at once, but the measured path's own, alternating the interfaces as that harness does.
It is offered right before each bind (ACMP's path) and each AEM command (AECP's); an unbind has no burst of its own.
At two interfaces the command waits until the whole burst is in, about 70 us: the split top serves interface 0's frames first, so interface 1's half of a burst follows them.
It is also offered 200 us before every deadline the firmware arms on interface 0's MAAP and ADP timer slots, so the burst is in the loop when the timer expires.
Its SRP records register a Listener for every stream of the shape, so the datapath sends each stream that interface 0 declares beside the control frames, as a product with every stream bound does.
A stream needs MAAP's address first, so a loaded run's draws start only when every stream is on the wire, about 1.6 s after the boot; its MAAP acquisition runs before them, under its own deadlines' bursts.
A burst carries about 60 records: 8 ADP, 16 AECP, 7 MAAP, 32 SRP and 12 ACMP, less the measured channel's; `KL_mbx_rx`'s token buckets admit what they admit.
Four parts differ from that harness's load, each stated:

- its SRP records carry one Listener Ready attribute for each of the shape's streams, where that harness's carry the first stream's alone;
- its ADP records are ENTITY_DISCOVERs for another entity: a global one restarts this entity's advertise cycle at every burst (Milan v1.2 5.6.3.5.4), so no advertise period would ever complete under load; the frame, its channel and its parse up to the target check are the same;
- its MAAP records echo their interface's last ANNOUNCE as a conflicting PROBE, as that harness's do: a conflicting PROBE received while probing (rProbe in PROBE, IEEE 1722-2016 B.3.2, Table B.7) can restart the acquisition whose intervals are measured, when the entity's address loses the MAC comparison, so before an interface's first ANNOUNCE its echoes are skipped (the `LOAD` line counts them per interface), and MAAP's own part of the load is absent until then.
  `wire_main.cpp` keeps each echo's newest match as each frame is sent, so the ANNOUNCE is found whenever one has been sent, whatever traffic followed it; that harness keeps a history per channel, and here the MAAP channel itself carries the DEFENDs the echoes cause.
  The grader finds an echo skipped after its interface's first ANNOUNCE left;
- a deadline's burst alone leaves out the ACMP and AECP records, the channels whose received records the draws measure; a draw's burst leaves out only its own path's.
  That harness never loads a measured path's own channel, and a deadline's burst can land with a draw's command.
  The first campaign, at `79997664d5`, measured it twice: an ADP deadline's 12 GET_RX_STATEs filled ACMP's ring (room 12) 56 us before a BIND_RX (seed 3) and 0.26 us before a PROBE_TX_RESPONSE (seed 4), and `KL_mbx` dropped each.
  A MAAP deadline's burst is therefore ADP's and SRP's records and an ADP deadline's is MAAP's and SRP's, so no ACMP or AECP record is in the loop at a MAAP or ADP deadline.
  `run.py` refuses a stimulus whose deadline load reaches either channel, and one whose loads do not each hold these records, whole.

The grandmaster changes of that harness's other rows are not part of the composed load; interface 0's would need the gPTP plane this bench builds off.

## What is graded

[`wire_grade.py`](wire_grade.py), which reads the log through [`wire_log.py`](wire_log.py), grades its bursts through [`wire_load.py`](wire_load.py) and its PHY's poll through [`wire_phy.py`](wire_phy.py), converts nothing before it has checked its clock: consecutive `MS` lines must be exactly `sys_hz / 1000` cycles apart.
A grader given another clock, or a log whose milliseconds drifted, is refused.
The n-th transmit commit on a channel is the n-th frame of that channel to leave `KL_mbx` (`MTX`); interface 0's, in order, are that protocol's frames at the MAC.
A count that disagrees, a frame before its commit, or an interface 0 frame that never reaches the MAC is refused.
A log is refused when it is cut: its milliseconds must run from 1 to the `SUMMARY` line's own.
No channel carries the audio streams' frames: a stream is refused unless a Talker Advertise that left before its first frame names its `stream_id`, address and VLAN.
Every figure is interface 0's.

| Path | From | To | Bound |
|---|---|---|---|
| `acmp.bind_rx` | the BIND_RX's first byte in | the BIND_RX_RESPONSE's last byte out | 200 ms (Milan v1.2 5.5.2.3, Table 5.26) |
| `acmp.unbind_rx` | the UNBIND_RX's first byte in | the UNBIND_RX_RESPONSE's last byte out | 200 ms (Table 5.26) |
| `acmp.probe_tx` | the PROBE_TX's transmit commit, where the listener's transaction starts | the handling of the PROBE_TX_RESPONSE | 200 ms (Table 5.26) |
| `aecp.response` | an AEM or MVU command's first byte in | its final response's last byte out | 240 ms (IEEE 1722.1-2021 9.2.1, as #868 names it; the bound is [FR_NFR.md 3.4.1](../../../docs/reference/FR_NFR.md)'s, from 9.3.2.6 and Milan v1.2 5.4.3.4) |
| `maap.egress` | a timer-driven PROBE's or ANNOUNCE's millisecond | its first byte out | 11 ms, our reserve ([the MAAP firmware's page](../../../sw/firmware/ctrl/maap/README.md)) |
| `maap.probe_interval` | a PROBE's first byte out | the next PROBE's | strictly 500 to 600 ms (IEEE 1722-2016 B.3.4.2) |
| `maap.announce_interval` | an ANNOUNCE's first byte out | the next ANNOUNCE's | strictly 30 to 32 s (B.3.4.1) |
| `maap.interval_error` | an interval at the wire | less its drawn value, in magnitude | 11 ms, our reserve |
| `adp.egress` | an ENTITY_AVAILABLE's delay millisecond | its first byte out | 400 ms, 200 ms for the first one when the link was up at ADP's start, our ceilings ([FR_NFR.md 3.4.1](../../../docs/reference/FR_NFR.md)) |
| `adp.advertise_period` | an ENTITY_AVAILABLE's first byte out | the next one's | our 4,998 to 9,400 ms around the 5 to 9 s that Milan v1.2 Table 5.50's timers sum to: 2 ms of phase below, [FR_NFR.md 3.4.1](../../../docs/reference/FR_NFR.md)'s 400 ms ceiling above; the margin to 9,000 ms is published beside it |
| `egress.<protocol>.first`, `.last` | a frame's transmit commit | its first, last byte out | reported |

Reported beside them: the bind to the PROBE_TX it causes, the PROBE_TX's legs (its egress, the talker's turnaround, the response's ingress to its handling), and each AEM command's own row.

**Whose limits.** The standards fix the 200 ms, the 500 to 600 ms and the 30 to 32 s, and the values of ADP's two timers.
The 5 to 9 s is the nominal sum of those two timers; no clause bounds the period at the wire, so its widening is ours.
The 11 ms reserve, the 511 to 589 ms and 30,011 to 31,989 ms draws and the 400 and 200 ms ceilings are this project's own; the 240 ms is [FR_NFR.md](../../../docs/reference/FR_NFR.md)'s reading of the clauses its row names.

**Draws.** The draws' commands, as received, are the stimulus's own, in its order and byte for byte, so a tag cannot name a command that was never sent.
Each AEM or MVU command must also be the next of the six by the grader's own list of their bytes, and each of the six must have its number of samples.

**Load.** What a burst must hold comes from the stimulus, never from the model's own count: each interface's frames in their order, byte for byte, an echo made from that interface's newest ANNOUNCE, and one skipped for each echo of an interface that has sent none.
A burst belongs to its own arm, begins 200 us before that arm's deadline, or at the arm if that is later, and must be complete by the deadline only when the arm came at least 200 us before it; a draw's begins at most 1 ms before its command.
A burst that holds less, other bytes, or comes outside that window is a finding.

**Answers.** A response answers a command only when it repeats what the standard has it repeat, and each command of a draw takes one final answer:

- ACMP: the message_type's pair, the controller, talker and listener with both unique ids, and the sequence_id (IEEE 1722.1-2021 8.2.1); but a successful UNBIND_RX_RESPONSE has zeros for the talker and its unique id (Milan v1.2 Table 5.36), so those are held to zero instead, and a GET_RX_STATE_RESPONSE states the bound talker there (Tables 5.37 to 5.39);
- AECP: the pair, the controller's address, the target and controller entity ids, the sequence_id and the command_type with its unsolicited bit clear; for MVU, the protocol id and command_type (9.2.2 and 9.3.2; Milan v1.2 5.4.3.2).

A response that answers no open command, a second answer, and a draw's command without an answer are findings.
A load's command may go unanswered: `KL_mbx_rx` admits what its token buckets admit, so no answer is asked of it.
Every AVTP control frame sent, on interface 1 too, must be as long as its control_data_length says, or padded to 60 octets, and that length must be the standard's for its type, or no less than the table's least, so a frame below it is a finding, also when it says that it is short:

| Frame sent | Octets, its padding apart | From |
|---|---:|---|
| ACMP, every message_type | 70 | Milan v1.2 5.5.2.2 |
| MAAP, every message_type | 42 | IEEE 1722-2016 B.2.1 |
| ADP, every message_type | 82 | IEEE 1722.1-2021 6.2.2.6 |
| AECP, any | 38 or more | IEEE 1722.1-2021 9.2.2 and 9.3.2, to the end of its command_type |
| AECP, a SUCCESS response to one of the draws' six commands, for a draw or for a load | that response's fixed fields or more, READ_DESCRIPTOR's of the ENTITY 354 | `wire_grade.AECP_ROWS`, each with its clause |
| AECP, a SUCCESS response to GET_AVB_INFO | 58 and 4 for each msrp_mapping it counts | IEEE 1722.1-2021 7.4.40.2 and 7.4.40.2.1 |

The other AECP answers are held to the least length of their type, not to their exact length.

A BIND_RX_RESPONSE or UNBIND_RX_RESPONSE whose status is not SUCCESS (Table 8-3) is a finding, and so is an AEM or MVU final response whose status is not the one `wire_scenario.AECP_COMMANDS` states for its command, SUCCESS for every one (Table 7-170).
A bind's PROBE_TX is the first one out after the bind's own BIND_RX_RESPONSE and before the next draw's bind, and it must name the bind's own parties.
A bind without one is a finding.

The PROBE_TX's handling is the arm of the interface's ACMP timer slot (`ctrl_app.h`) that follows both the response's last byte and the arm the PROBE_TX made for its own timeout, before the next PROBE_TX.
It must be the 10 s arm of TMR_NO_TK, which only a PROBE_TX_RESPONSE of status SUCCESS starts (Milan v1.2 5.5.3.5.18): a refused PROBE_TX, whose retry is armed for 4 s, is a finding and no sample.
A timer-driven frame left on its slot's latest expiry by its commit: an arm expires when no later write of the slot came before its millisecond, or at once when its deadline had already come (a zero ADP delay).
The firmware draws MAAP's intervals inside 511 to 589 ms and 30,011 to 31,989 ms, so four PROBEs must come before the first ANNOUNCE (Table B.8), each drawn value is checked against that range, each interval against its clause, and each frame's egress and each interval's error against the 11 ms reserve.
ADP's advertise timer must be armed for exactly 5,000 ms after each ENTITY_AVAILABLE, and each delay drawn inside 0 to 4,000 ms.
The first delay's rule follows the link at ADP's start, which the grader reads from the log: the word last published by the ready line, just before which the firmware starts ADP.
A link not yet up there, as behind this image's PHY poll, gives LINK_UP's 0 to 4,000 ms and 400 ms ceiling (Milan v1.2 5.6.3.5.3, [FR_NFR.md 3.4.1](../../../docs/reference/FR_NFR.md)'s row for LINK_UP); a link up there gives the startup's 0 to 2,000 ms and 200 ms (5.6.3.5.2).
The ready line's last byte leaves after ADP's start, so a link that rose between the two is graded by the startup's rule, the stricter one.
The output names the rule it applied, `startup` or `LINK_UP`.
A timer armed before the link is up (5.6.3.5.1), and a first ENTITY_AVAILABLE that leaves the range and the ceiling or more after the link's publication, are findings too.
The slot's first arm is the first delay: its own draw is held to the range, and the first ENTITY_AVAILABLE must leave on it.
An ADP timer written again before it expired is a finding, so no second draw can hide an illegal one.
In DELAY a discover and a grandmaster change are ignored, and only the link's fall or a shutdown ends the delay (Table 5.51); in WAITING the first two draw a new delay.
None of the four happens here: the link stays up, which the PHY poll's grade holds, the load's discovers name another entity, no grandmaster change reaches the loop (see [Limits](#limits)), and nothing shuts the entity down.
A run to its second ANNOUNCE must sample an advertise period, and a log that runs on 9,400 ms past its last ENTITY_AVAILABLE has stopped advertising: both are findings.
An AECP IN_PROGRESS answer to a getter is a finding.
Nothing is left out for the log's end: a log that ends inside a graded command's bound is a finding.
Each path must hold its whole number of samples, one a draw, and the acquisition's, the announces' and the first advertisement's own.

### The PHY poll

The image reads the PHY over MDIO nominally every 125 ms, one frame a call of the loop ([the platform's page](../../../sw/firmware/ctrl/plat/README.md), #919), so every figure holds what those frames take from the loop (#1268).
The testbench is the PHY, the split boot simulation's own model ([`split_phy.hpp`](../ctrl_split_boot/split_phy.hpp)): 1000BASE-T full duplex, its link raised by the script.
Interface 0's link and speed at the datapath are the ones the firmware publishes in the link-status word, as in the product.
Interface 1 at 8x8 has no PHY: its link is the script's.

A poll is what lies between two publications of that word: it starts with the first frame after one and ends with the next.
The stimulus counts polls the same way.
A silence is no boundary: behind a burst at 8x8 the frames of one poll can lie more than 50 ms apart.

The grader ([`wire_phy.py`](wire_phy.py)) refuses a log with no MDIO frame or no publication: its image is not the product's.
These are findings, from boot on:

- a frame, from the pins leaving 0 to their return, longer than the 155 us the firmware states (`CTRL_PLAT_PHY_STEP_US`), or one that runs into another or into a publication;
- a start-up other than the firmware's: link down as the poll arms, link down again when address 0 does not answer, then the frames that find the PHY at address 1, set its advertisement and read the link, and link up at 1000 Mb/s full duplex, before the first draw;
- a later poll that does anything but read registers 1, 17, 0 and 15 at address 1 and publish that same link;
- a poll that starts sooner than 125 ms after the one before, less the 1 us of the clock it is paced on, or half a period late or more, so a poll left out is seen, up to the log's end;
- a poll not published within a period of its start;
- a command that waited for a poll and did not arrive at its stated place after a poll's start, within one frame's 155 us.

The log may end inside a poll.
The table's `in a poll` counts, for each graded path that runs from one event to another, the samples in which an MDIO frame ran.
A steady poll is four frames, in about 1.15 ms of each 125 without load at 1x1, so draws spread over the period would seldom meet one.
In each group of four draws, therefore, the bind of the last and the AECP command of the first two wait for a poll's first frame.
Twelve draws so send each of the six commands once behind such a wait.
A bind then waits for its own phase, up to 1 ms.
The k-th draw's command waits k x 7,919 bus cycles more, modulo the 115,000 that the four frames take, from half of them on in a loaded run and from another place for each seed.
So one command meets the poll at a new place each time.

### The load's counts

The run's stimulus is handed to the grader, so what the log shows is compared with what was asked for.
Each load is counted three ways, kept apart in `results.json` and the table:

- **queued**: each `LOAD` line, an offer queued by a script step or by a timer slot's arm (an armed trigger), with its frames and the echoes skipped;
- **delivered**: the offers whose every frame, and the frames, that reached the MAC or the bench's `KL_mbx` boundary inside the run, by their tags;
- **expiries met**: for a load a timer's arm queued, the arms that expired with their whole burst in before the expiry.

These are findings:

- an offer the stimulus does not have, or one of its offers missing: one a draw for each of the two step loads, one an arm for each deadline load;
- a draw's burst that is not whole and in before its command has ended, or that began more than 1 ms before it;
- a deadline's burst that is not whole and in before its expiry, when the timer was armed at least the 200 us lead before it;
- a deadline load that met no expiry, unless every expiry in the log came sooner after its arm than the 200 us lead.

That exception is ADP's first delay drawn as 0 ms (Milan v1.2 5.6.3.5.3), one draw in 4,001: its burst cannot be in before it, the next expiry is the advertise timer's, 5 s later, and the next advertisement 5 to 9 s later, both past the end of a short run.
Such a run shows no ADP frame under load, and its `Load:` line says so: `expiries met 0 (1 armed sooner than the lead`.

A deadline past the run's end is queued and never delivered, and a burst whose arm a later write cancelled is delivered and meets no expiry: both are counted as unfired arms.
Every frame received is a draw's, four a draw, or a delivered load frame, so their sum must be the model's own count, `SUMMARY`'s `rx_frames` and `bench_rx`; another sum is a finding.

### The bench's own checks

A result holds only for the line and the traffic it was measured on, so the grader measures both from the log, and each fault is a finding:

- **the line's rate**: every frame at the MAC boundary, each way, spans its beats at 1 Gb/s, 6.4 bus cycles a beat, within 4 cycles;
- **the gap**: every frame starts no sooner than its predecessor's octets (60 at least) and 24 more have passed, within the same 4 cycles, and a loaded run must hold frames back to back, or the gap was never measured;
- **the streams**: a loaded run carries as many as interface 0 declares, each frame of the shape's length, one every 125 us within 200 ppm on the mean, none missing by sequence_num or by interval, from before the first draw to the log's end; a run without load carries none;
- **refused beats**: received beats the datapath made wait are in no figure, so none is allowed;
- **the frames sent**: the log's count is the model's own.

The first review of this bench (#879) found that its earlier model failed the first and the third: a beat took 10 bus cycles, 640 Mb/s, and a loaded run sent one stream of 90 octets every 250 us, for the last 0.3 s of a 16-draw run.
No figure of that model is on this page.

## Results

At `d2849a433c`, whose image polls its PHY as the product's does: 16 draws a run, seed 0, each run to its first ANNOUNCE or its last draw and 250 ms on, at both points without and with the composed load.
The logs are graded again by this tree's grader, whose first ADP delay follows the link (above): only `adp.egress`'s margin changed.
Their stimulus ends on the first ENTITY_AVAILABLE with no latest moment; each sent it before that end, so the wait to 4,500 ms would give the same log.
The smallest margin of all runs stands beside each graded path.
Each cell is N: min / mean / max, in ms unless marked us; bounds and margins are in ms:

| Path (N: min / mean / max ms) | bound ms | 1x1 none | 1x1 composed | 8x8/2if none | 8x8/2if composed | smallest margin ms | verdict |
|---|---:|---|---|---|---|---:|---|
| `acmp.bind_rx` | 200.0 | 16: 0.124 / 0.277 / 0.823 | 16: 1.866 / 2.018 / 2.240 | 16: 0.157 / 0.560 / 1.092 | 16: 2.307 / 3.173 / 4.080 | 195.92 | PASS |
| `acmp.bind_to_probe_tx` | - | 16: 0.155 / 0.308 / 0.854 | 16: 1.897 / 2.049 / 2.270 | 16: 0.191 / 0.594 / 1.126 | 16: 2.341 / 3.207 / 4.114 | - | - |
| `acmp.probe_tx` | 200.0 | 16: 0.102 / 0.672 / 1.101 | 16: 0.100 / 1.027 / 1.653 | 16: 0.126 / 0.955 / 1.922 | 16: 0.133 / 1.209 / 2.766 | 197.23 | PASS |
| `acmp.probe_tx.entity` | - | 16: 0.067 / 0.221 / 0.505 | 16: 0.100 / 0.577 / 1.141 | 16: 0.066 / 0.504 / 1.246 | 16: 0.133 / 0.758 / 2.074 | - | - |
| `aecp.response` | 240.0 | 16: 0.145 / 0.297 / 0.824 | 16: 0.163 / 0.612 / 1.649 | 16: 0.190 / 0.475 / 1.113 | 16: 0.175 / 0.764 / 2.005 | 238.00 | PASS |
| `aecp.response.get_avb_info` | - | 3: 0.170 / 0.418 / 0.824 | 3: 0.272 / 0.811 / 1.649 | 3: 0.340 / 0.648 / 1.056 | 3: 0.860 / 1.536 / 2.005 | - | - |
| `maap.egress` | 11.0 | 4: 0.133 / 0.310 / 0.779 | 4: 0.753 / 0.836 / 0.938 | 4: 0.267 / 0.663 / 0.947 | 4: 0.167 / 1.415 / 1.923 | 9.08 | PASS |
| `maap.probe_interval` | 600.0 | 3: 523.376 / 535.129 / 554.646 | 3: 523.879 / 535.350 / 554.185 | 3: 511.759 / 537.801 / 575.663 | 3: 511.502 / 538.459 / 576.736 | 11.50 | PASS |
| `maap.interval_error` | 11.0 | 3: 0.624 / 0.635 / 0.646 | 3: 0.015 / 0.107 / 0.185 | 3: 0.019 / 0.308 / 0.663 | 3: 0.498 / 1.124 / 1.736 | 9.26 | PASS |
| `adp.egress` | 400.0 | 1: 0.226 / 0.226 / 0.226 | 1: 0.815 / 0.815 / 0.815 | 1: 0.693 / 0.693 / 0.693 | 1: 0.098 / 0.098 / 0.098 | 399.18 | PASS |
| `egress.acmp.first` | - | 48: 1.82 / 1.82 / 1.83 us | 240: 1.82 / 1.84 / 3.83 us | 48: 1.82 / 1.82 / 1.83 us | 240: 1.82 / 1.89 / 3.73 us | - | - |
| `egress.maap.first` | - | 5: 1.60 / 1.60 / 1.61 us | 113: 1.60 / 1.61 / 1.61 us | 5: 1.60 / 1.61 / 1.61 us | 95: 1.60 / 1.65 / 3.31 us | - | - |

The PHY's side of the same runs ([The PHY poll](#the-phy-poll)), and for each graded path the samples that met a frame of it:

| Run | simulated ms | polls | from start to start, ms | longest frame us | link up at ms | `acmp.bind_rx` in a poll | `acmp.unbind_rx` in a poll | `acmp.probe_tx` in a poll | `aecp.response` in a poll | `maap.egress` in a poll | `adp.egress` in a poll |
|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1x1 none | 2253 | 18 | 125.002 to 125.823 | 147.77 | 31.602 | 3 of 16 | 0 of 16 | 2 of 16 | 8 of 16 | 0 of 4 | 0 of 1 |
| 1x1 composed | 3880 | 31 | 125.001 to 125.381 | 146.82 | 31.602 | 4 of 16 | 0 of 16 | 0 of 16 | 7 of 16 | 0 of 4 | 0 of 1 |
| 8x8/2if none | 2305 | 18 | 125.013 to 126.833 | 145.18 | 79.301 | 4 of 16 | 0 of 16 | 2 of 16 | 6 of 16 | 0 of 4 | 0 of 1 |
| 8x8/2if composed | 4021 | 31 | 125.110 to 145.718 | 145.18 | 79.301 | 3 of 16 | 0 of 16 | 1 of 16 | 5 of 16 | 0 of 4 | 0 of 1 |

The line and the streams, as the grader measured them ([The bench's own checks](#the-benchs-own-checks)); a frame is back to back when it starts at the least gap, 24 octets, behind the one before:

| Run | streams on the line | frames | octets | mean / longest interval us | beat, bus cycles | received (back to back) | sent (back to back) |
|---|---:|---:|---|---|---|---|---|
| 1x1 none | none | - | - | - | 6.4 | 64 (0) | 79 (0) |
| 1x1 composed | 1 | 17924 | 234 | 125.000 / 127.56 | 6.4 | 2208 (2139) | 18564 (17) |
| 8x8/2if none | none | - | - | - | 6.4 | 64 (0) | 79 (0) |
| 8x8/2if composed | 4 | 74332 | 234 | 125.000 / 127.96 | 6.4 | 1248 (1147) | 74826 (51) |

Every frame of every run went at 6.4 bus cycles a beat, 1 Gb/s, none closer than the gap, and no received beat was refused.
At 1x1 the line carries the shape's one stream; at 8x8 it carries interface 0's four of the eight ([The composition](#the-composition)).

Each run's load, in the grader's three counts (see [The load's counts](#the-loads-counts)): queued, as offers (those a timer's arm queued) / frames / echoes skipped; delivered inside the run, as offers whole (in part) / frames; and the expiries met.

| Run | findings | simulated ms | ready ms | queued | delivered | expiries met |
|---|---:|---:|---:|---|---|---|
| 1x1 none | 0 | 2253 | 27.683 | none | none | - |
| 1x1 composed | 0 | 3880 | 27.683 | acmp 16 (0) / 1008 / 0, adp 2 (2) / 71 / 7, aecp 16 (0) / 944 / 0, maap 5 (5) / 200 / 0 | acmp 16 (0) / 1008, adp 1 (0) / 32, aecp 16 (0) / 944, maap 4 (0) / 160 | adp 1, maap 3 |
| 8x8/2if none | 0 | 2305 | 73.062 | none | none | - |
| 8x8/2if composed | 0 | 4021 | 73.062 | acmp 16 (0) / 1008 / 0, adp 2 (2) / 64 / 14, aecp 16 (0) / 944 / 0, maap 5 (5) / 200 / 0 | acmp 16 (0) / 1008, adp 1 (0) / 32, aecp 16 (0) / 944, maap 4 (0) / 160 | adp 1, maap 3 |

A loaded run's draws begin when its streams are on the wire, 1,640 ms after the start at 1x1 and 1,698 ms at 8x8, and end 1,990 and 2,073 ms later, some of it spent waiting for polls.
Its MAAP acquisition comes before them; its first advertisement comes during them at 1x1, at 1,948 ms, and before them at 8x8, at 1,355 ms.
Both are under the bursts at their own deadlines: 3 MAAP and 1 ADP bursts were in the loop at an expiry, of the 5 and 2 that the arms queued.
Of the other three, one MAAP burst was delivered for the probe deadline that the final probe expiry's pass arms and cancels (2,206 ms at 1x1), and two belong to deadlines past the log's end: the announce deadline (32,193 ms) and the advertise timer's (6,947 ms).
In every run the delivered load frames and four a draw are the frames the model received: 2,144 and 64 are 2,208 in each loaded run (at 8x8 1,248 on interface 0 and 960 on interface 1), and 64 in each unloaded one.
Every echo skipped was queued before its interface's first ANNOUNCE left.

Every graded path is inside its bound at both points, without and with the load, with the PHY polled:

- The slowest ACMP transaction is the loaded 8x8 bind at 4.1 ms, 195.9 ms inside Table 5.26's 200 ms; without load the slowest takes 1.9 ms.
- The slowest AEM response takes 2.0 ms, 238.0 ms inside 240 ms; every AEM and MVU response carries SUCCESS.
- MAAP's egress, from each timer's millisecond to the frame's first byte at the MAC, is at most 1.92 ms, and every probe interval is within 1.74 ms of its draw: both inside the 11 ms reserve. No timer-driven MAAP frame of these runs overlapped an MDIO frame; the entity's answers to the load's echoes (DEFEND) are not graded here.
- A control frame's first byte leaves 1.6 us (MAAP) or 1.8 us (ACMP) after its commit on a free line; behind a stream's frame it waits for the line, in these runs 3.83 us at most for both, and 10.31 us at most for an AECP response.
- An MDIO frame holds the pins for 147.8 us at most, inside the 155 us the firmware states.

What the poll costs shows beside the same four runs of the image without it (#879): the smallest margin was 9.13 ms and is 9.08 ms, the slowest bind 4.6 ms and is 4.1 ms, the slowest probe 2.7 ms and is 2.8 ms.
The draws' phases differ between the two sets, so a difference of this size is not the poll's alone.

A loaded loop stretches the poll rather than the reverse, since each frame waits for a pass that has nothing else to do.
Without load a steady poll's four frames take 1.4 ms at 1x1 and 2.0 ms at 8x8 in the median.
Behind a burst of the composed load they take up to 8.0 ms at 1x1 and 56.2 ms at 8x8, and one poll at 8x8 started 20.7 ms late.
The link word was still published at most about 178 ms after the one before, inside the writer's 250 ms heartbeat.

The platform image boots to ready at 27.7 ms at 1x1 and 73.1 ms at 8x8, and publishes the link 3.9 and 6.2 ms later.

At `4d44f56e28`, built with CI's SDK, the CI step took 966 s on our host, 16.1 min: 66 s to the finished build, then both 1x1 runs at once. Before the PHY was polled it took 876 s.
The step had four hardware threads, two cores, of an AMD EPYC 9554P, while other builds and simulations kept the machine at a load average of 48 to 168.
Its time follows the first ENTITY_AVAILABLE, whose draw changes with the image.
That image's left at 507 ms, before the last draw, and the loaded run ended at 2,879 ms.
Another image, of 3,246 ms, ended both runs at 3,496 ms.
At the same speed, 3.2 ms of simulated time a second, a draw of 4,000 ms would make the step take about 1,400 s, 58 % of the job's 40 minutes.
At `26ee40df44`, before the poll, the step took 1,885 s, 31.4 min, with the second hardware thread of both cores given to other simulations: more than the job's limit of then, 30 minutes.
So the 966 s need the two cores for the step alone, as a job of the local CI slot has them; a GitHub runner's time is not derived from this.
The table's image was built with another SDK, and before the MAAP firmware of `70be56ea54`, so its draws are not this run's.
The four runs of the table took 1,027 to 1,819 s each, side by side.

## The local campaign

The campaign grades what one CI-sized run cannot reach: the IEEE 1722-2016 B.3.4.1 announce interval (30 to 32 s), and the advertise periods of Milan v1.2 Table 5.50's timers inside it.
It is four units at the shipping 1x1 shape, and none at 8x8, each its own process on the same build, each with its own draw seed, each to its second ANNOUNCE.
There is no time compression: every unit runs cycle by cycle, for 42.4 to 43.1 s of simulated time.
A unit is 342 draws without load and 324 with it, whose draws begin later, once the stream is on the wire, and three draws in four wait for a PHY poll: enough to keep the stimulus running past the latest second ANNOUNCE the firmware can draw, then the 250 ms tail.

| Unit | Seed | Load |
|---|---:|---|
| 0 | 1 | none |
| 1 | 2 | none |
| 2 | 3 | composed |
| 3 | 4 | composed |

Each unit is one command, here unit 0's, from a checkout with its 1x1 build at `/tmp/wire-ci`:

```sh
python3 -B tb/verilator/ctrl_wire_timing/run.py --campaign --build-dir /tmp/wire-ci --seed 1 --load none --out /tmp/camp0
```

Each unit grades every path above, and adds one announce interval and the advertise periods inside it.
At `d2849a433c` the four units ran side by side on one build, each one single-threaded process on a busy shared host, in 4.7 to 4.8 h each, about 2.5 ms of simulated time a second.
Their logs are graded again by this tree's grader, as those of [Results](#results) are, with the same one change, `adp.egress`'s margin:

| Path (N: min / mean / max ms) | bound ms | unit 0, seed 1, none | unit 1, seed 2, none | unit 2, seed 3, composed | unit 3, seed 4, composed | smallest margin ms | verdict |
|---|---:|---|---|---|---|---:|---|
| `acmp.bind_rx` | 200.0 | 342: 0.118 / 0.224 / 0.763 | 342: 0.115 / 0.233 / 0.668 | 324: 1.810 / 1.973 / 2.786 | 324: 1.816 / 1.979 / 2.788 | 197.21 | PASS |
| `acmp.bind_to_probe_tx` | - | 342: 0.149 / 0.255 / 0.794 | 342: 0.145 / 0.264 / 0.699 | 324: 1.841 / 2.004 / 2.816 | 324: 1.849 / 2.010 / 2.819 | - | - |
| `acmp.probe_tx` | 200.0 | 342: 0.096 / 0.697 / 1.521 | 342: 0.097 / 0.753 / 1.708 | 324: 0.095 / 1.070 / 1.710 | 324: 0.095 / 1.092 / 1.708 | 198.29 | PASS |
| `acmp.probe_tx.entity` | - | 342: 0.046 / 0.222 / 1.187 | 342: 0.057 / 0.230 / 1.051 | 324: 0.046 / 0.579 / 1.210 | 324: 0.047 / 0.605 / 1.225 | - | - |
| `aecp.response` | 240.0 | 342: 0.082 / 0.256 / 0.799 | 342: 0.076 / 0.256 / 0.606 | 324: 0.128 / 0.695 / 1.770 | 324: 0.125 / 0.679 / 1.825 | 238.18 | PASS |
| `aecp.response.get_avb_info` | - | 57: 0.128 / 0.257 / 0.799 | 57: 0.138 / 0.249 / 0.458 | 54: 0.183 / 0.612 / 1.595 | 54: 0.177 / 0.611 / 1.649 | - | - |
| `maap.egress` | 11.0 | 5: 0.137 / 0.456 / 0.701 | 5: 0.103 / 0.245 / 0.360 | 5: 0.663 / 0.801 / 0.938 | 5: 0.753 / 0.863 / 0.972 | 10.03 | PASS |
| `maap.probe_interval` | 600.0 | 3: 524.170 / 535.305 / 554.264 | 3: 524.071 / 535.191 / 554.119 | 3: 523.879 / 535.350 / 554.185 | 3: 523.879 / 535.350 / 554.185 | 23.88 | PASS |
| `maap.interval_error` | 11.0 | 4: 0.170 / 0.379 / 0.564 | 4: 0.071 / 0.266 / 0.617 | 4: 0.015 / 0.123 / 0.185 | 4: 0.015 / 0.114 / 0.185 | 10.38 | PASS |
| `maap.announce_interval` | 32000.0 | 1: 30555.436 / 30555.436 / 30555.436 | 1: 30555.742 / 30555.742 / 30555.742 | 1: 30555.827 / 30555.827 / 30555.827 | 1: 30556.137 / 30556.137 / 30556.137 | 555.44 | PASS |
| `adp.egress` | 400.0 | 6: 0.137 / 0.252 / 0.647 | 6: 0.067 / 0.191 / 0.347 | 6: 0.679 / 0.817 / 0.958 | 6: 0.533 / 0.803 / 0.934 | 399.04 | PASS |
| `adp.advertise_period` | 9400.0 | 5: 5374.993 / 7841.697 / 8941.381 | 5: 5374.947 / 7841.544 / 8940.968 | 5: 5375.107 / 7841.568 / 8940.854 | 5: 5374.961 / 7841.559 / 8940.782 | 376.95 | PASS |
| `egress.acmp.first` | - | 1026: 1.82 / 1.82 / 1.83 us | 1026: 1.82 / 1.82 / 1.83 us | 4860: 1.82 / 1.84 / 3.91 us | 4860: 1.82 / 1.84 / 3.89 us | - | - |
| `egress.maap.first` | - | 6: 1.60 / 1.60 / 1.61 us | 6: 1.60 / 1.60 / 1.60 us | 2040: 1.60 / 1.62 / 3.62 us | 2040: 1.60 / 1.62 / 3.49 us | - | - |

The PHY's side, the line and the load, as in [Results](#results):

| Run | simulated ms | polls | from start to start, ms | longest frame us | link up at ms | `acmp.bind_rx` in a poll | `acmp.unbind_rx` in a poll | `acmp.probe_tx` in a poll | `aecp.response` in a poll | `maap.egress` in a poll | `adp.egress` in a poll |
|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| unit 0, seed 1, none | 43086 | 345 | 125.000 to 125.915 | 147.77 | 31.602 | 67 of 342 | 0 of 342 | 49 of 342 | 155 of 342 | 0 of 5 | 0 of 6 |
| unit 1, seed 2, none | 43084 | 345 | 125.000 to 125.851 | 147.77 | 31.602 | 77 of 342 | 0 of 342 | 41 of 342 | 152 of 342 | 0 of 5 | 0 of 6 |
| unit 2, seed 3, composed | 42415 | 339 | 125.000 to 125.885 | 147.77 | 31.602 | 61 of 324 | 0 of 324 | 0 of 324 | 128 of 324 | 0 of 5 | 0 of 6 |
| unit 3, seed 4, composed | 42416 | 339 | 125.000 to 125.938 | 147.77 | 31.602 | 68 of 324 | 0 of 324 | 0 of 324 | 123 of 324 | 0 of 5 | 0 of 6 |

| Run | streams on the line | frames | octets | mean / longest interval us | beat, bus cycles | received (back to back) | sent (back to back) |
|---|---:|---:|---|---|---|---|---|
| unit 0, seed 1, none | none | - | - | - | 6.4 | 1368 (0) | 1477 (0) |
| unit 1, seed 2, none | none | - | - | - | 6.4 | 1368 (0) | 1477 (0) |
| unit 2, seed 3, composed | 1 | 326205 | 234 | 125.000 / 128.00 | 6.4 | 41446 (40134) | 338719 (387) |
| unit 3, seed 4, composed | 1 | 326210 | 234 | 125.000 / 128.02 | 6.4 | 41446 (40134) | 338724 (388) |

| Run | findings | simulated ms | ready ms | queued | delivered | expiries met |
|---|---:|---:|---:|---|---|---|
| unit 0, seed 1, none | 0 | 43086 | 27.683 | none | none | - |
| unit 1, seed 2, none | 0 | 43084 | 27.683 | none | none | - |
| unit 2, seed 3, composed | 0 | 42415 | 27.683 | acmp 324 (0) / 20412 / 0, adp 12 (12) / 461 / 7, aecp 324 (0) / 19116 / 0, maap 6 (6) / 240 / 0 | acmp 324 (0) / 20412, adp 11 (0) / 422, aecp 324 (0) / 19116, maap 5 (0) / 200 | adp 11, maap 4 |
| unit 3, seed 4, composed | 0 | 42416 | 27.683 | the same as unit 2 | the same as unit 2 | adp 11, maap 4 |

Every unit passes with no finding, and both plants are caught on each log:

- Each announce interval is 30,555.4 to 30,556.1 ms, strictly inside B.3.4.1's 30 to 32 s, 555.4 ms or more above its floor.
- Every probe and announce interval is within 0.62 ms of its draw, and MAAP's egress is at most 0.97 ms on all 20 timer-driven frames: both inside the 11 ms reserve.
- Each advertise period is 5,374.9 to 8,941.4 ms, inside the graded 4,998 to 9,400 ms, the shortest by 376.9 ms and the longest by 458.6 ms; and each ENTITY_AVAILABLE leaves within 0.96 ms of its delay.
- Each first ENTITY_AVAILABLE left 1,947 ms after the start, long before the last draw's end, so the wait to 4,500 ms would not have changed a log.
- Over the 1,332 draws the slowest ACMP transaction is a bind at 2.8 ms, and the slowest AEM response takes 1.8 ms; every bind has its own PROBE_TX, and every ACMP frame the entity sends and every AEM and MVU response carries SUCCESS.
- 273 binds and 558 AEM and MVU commands overlapped an MDIO frame, each of the six commands at least 17 times in every unit. All 90 PROBE_TX overlaps were without load.
- No timer-driven MAAP egress and no ENTITY_AVAILABLE egress overlapped an MDIO frame, so what a poll adds to those is not seen here. By the stated 155 us a frame it is at most 0.62 ms for a steady poll's four.
- No poll started more than 0.94 ms late.
- No echo was skipped after its first ANNOUNCE, which would be a finding: the 7 skipped in each loaded unit were all queued before it. The entity answers MAAP's echoes with DEFENDs on the MAAP channel, 2,034 in each loaded unit, which is why each echo keeps its own match rather than a window of that channel.
- Of a loaded unit's 6 MAAP and 12 ADP deadline bursts, 5 and 11 are delivered and 4 and 11 meet an expiry: the probe deadline the final probe expiry's pass arms and cancels is delivered and meets none, and the next announce deadline and the last advertise timer fall past the log.
- The delivered load frames and four a draw are the frames the model received: 40,150 and 1,296 are 41,446 in each loaded unit, and 1,368 in each unloaded one.

## Controls and self-test

`--self-test` first checks the stimulus: a loaded script's deadline loads reach no draw's channel (`clean-loaded-script`), and one planted with a GET_RX_STATE in ADP's deadline load is refused (`deadline-load-on-a-draw-channel`, words `the deadline load adp reaches the acmp channel`).
A loaded script must also define each load whole: one whose MAAP load is empty (`load-defined-empty`) and one with no load at all (`loaded-script-without-its-loads`) are refused, words `holds the records {}`.
A script whose run can end before the first ENTITY_AVAILABLE is refused too, words `the run can end before its first ENTITY_AVAILABLE is due`: its last lines must be exactly the two waits, the 250 ms and the script's only `end`.
The controls: one without that wait (`run-that-ends-before-the-advertisement`), one that waits 1 ms less than 4,500 (`run-that-gives-the-advertisement-too-little`), one that waits for an ENTITY_DEPARTING (`run-that-waits-for-another-frame`), one with an `end` before the wait (`run-that-ends-before-its-wait`) or among its draws (`run-that-ends-in-its-draws`), and one that states 4,500 as `4_500`, which the model reads as 4 (`wait-that-the-model-reads-as-4-ms`).

More is refused before any log is graded:

| Control | What is refused | Words |
|---|---|---|
| `plan-of-an-empty-load`, `stimulus-of-an-empty-load` | the grader's plan, and `run.py`'s stimulus, of a script that offers an empty load | `whose definition holds no record`; `the stimulus is refused: the load maap holds the records {}` |
| `plan-of-another-echo` | a load that echoes another frame than an ANNOUNCE | `a load echoes the frames` |
| `composed-load-of-an-unknown-step` | a step of the CPU budget harness's load that this bench cannot offer | `a composed load step this harness cannot offer` |
| `no-stated-poll-time` | a firmware header without the PHY step's stated time | `states its poll's period or its frame's time otherwise` |
| `build-of-another-point`, `build-of-no-point` | a reused build of another point; a build asked for without one | `is of point 1x1, not 8x8`; `--point is required to build` |

It then checks the reuse guard on a stand-in build directory, recorded by `wire_build.inputs` itself, with no build: the record as made is accepted (`clean-reuse`), and each of six recorded files, its digest changed as an edit after the build leaves it, is refused by its own name.

| Control | Source edited after the build | Words |
|---|---|---|
| `reuse-after-an-edit-of-tb_split_top.sv` | the split top | `'tb/verilator/milan_dp/tb_split_top.sv'` |
| `reuse-after-an-edit-of-milan_datapath.sv` | the datapath | `'hdl/milan/milan_datapath.sv'` |
| `reuse-after-an-edit-of-KL_mbx.sv` | the split top's `KL_mbx` | `'hdl/milan/mailbox/KL_mbx.sv'` |
| `reuse-after-an-edit-of-Makefile` | milan_dp's split recipe | `'tb/verilator/milan_dp/Makefile'` |
| `reuse-after-an-edit-of-adp_entity_gen.h` | the image's generated entity header, which the stimulus reads | `'build:image/adp_entity_gen.h'` |
| `reuse-after-an-edit-of-tree:firmware` | any file of the firmware's source trees, the TSN stack's among them | `'tree:firmware'` |

It then makes a run on a stand-in build whose model writes one line, over the results of an older run, and changes that run's directory in one place.
The record as made is accepted (`clean-record`), with the older results gone:

| Control | Changed after the run | Words |
|---|---|---|
| `older-results-left` | an older run's results put back, which the control's own check must see | `results.json is there` |
| `log-of-another-run` | the log | `the log is not the one` |
| `build-of-another-day` | the native model's digest | `the build is not the one` |
| `build-of-another-image` | the build record: another ROM file under the same native model | `the build record is not the one` |
| `run-of-another-point` | the point the grade is asked for | `the point is not the one` |
| `stimulus-edited` | the stimulus | `the stimulus is not the one` |
| `record-of-another-load` | the load in the record, from composed to none | `is not the one its record's draws, seed, load and ANNOUNCEs give` |
| `model-that-failed` | the exit status, 134 | `the native model exited 134` |
| `model-that-never-ended` | no exit status | `the native model exited` |

It then runs `run.py` itself on a stand-in build whose model writes the clean log, and `run.py --regrade` on that run.
The regrade must pass (`clean-regrade`); on a build made again on another ROM file, its native model the same file, it is refused (`regrade-on-a-rebuilt-rom`, words `the build record is not the one`), and so it is on that build with its record left (`regrade-on-a-stale-build`, words `the reused build is stale`).
Neither refusal may leave the older table.

It then grades the synthetic logs of [`wire_synth.py`](wire_synth.py): two draws, MAAP's acquisition and ADP's first advertisement, a 37 s log with a second ANNOUNCE and ADP's periodic advertising, and a loaded log with one stream, each at the line's rate.
Each clean log must pass, and each control must be refused or found by its own words.

The clean logs are `clean`, `clean-announce-interval` and `clean-two-interfaces`, with no finding.
The fourth, `zero-adp-delay`, is `clean-announce-interval` with a zero ADP delay, a legal draw that leaves its advertise period 2 ms over the graded lower limit.
In each of them the first unbind, and no other graded sample, must meet a poll.
The fifth, `clean-loaded`, is `clean` under a load as the model logs it: a stream from before the first draw; a burst right before each bind and AEM command; one at each of MAAP's five arms and ADP's two, a lead before its deadline, the last ones' past the log's end, and one the same pass cancels before its deadline, as the firmware's final probe expiry arms a probe deadline and cancels it for the announce; each echo skipped before the ANNOUNCE and found after it; then 70 unrelated frames sent, each right behind a stream's.
It must report its load exactly: of MAAP's 5 offers queued, 4 delivered and 3 expiries met (the cancelled arm's burst is delivered and meets none).
So a grader that counted a cancelled arm's burst as meeting its expiry fails it.
The sixth, `first-delay-of-zero-under-load`, is `clean-loaded` with ADP's first delay drawn as 0 ms: no finding, no expiry met, and one arm sooner than the lead.
The last three hold the first delay's rule to the log: `link-up-delay-at-its-end` draws 4,000 ms after a link that rose after ADP's start, and `startup-delay-at-its-end` 2,000 ms with the ready line after the link.
A grader that applied one rule to both would fail one of them or miss a control below.
Between the two, `link-up-just-after-the-start` draws 4,000 ms with the ready line inside the PHY's start-up, a millisecond before the link is published up: the rule is LINK_UP's, whatever frames the PHY has answered by then.
Each clean log must also name the rule it was graded by.
The synthetic PHY's frames are written out in `wire_synth.py`, not taken from the grader's own list, so a list that loses a frame fails the clean logs.

| Control | What it changes | Words |
|---|---|---|
| `shifted-clock` | the clean log graded at 125 MHz (#868 item 4) | `the clock is shifted` |
| `drifted-milliseconds` | one millisecond one cycle late | `the clock is shifted` |
| `missing-response` | the first BIND_RX_RESPONSE gone | `has no BIND_RX_RESPONSE` |
| `bind-without-its-probe-tx` | the first bind causes no PROBE_TX; the second draw's follows | `the BIND_RX acmp-bind-0 caused no PROBE_TX after its response and before the next bind` |
| `probe-tx-transactions-not-the-draws` | the same log: one PROBE_TX for two binds | `1 PROBE_TX transactions graded (1 sent), the run asked for 2 draws` |
| `bind-refused` | the first BIND_RX_RESPONSE carries status 1, LISTENER_UNKNOWN_ID | `carries status 1, not SUCCESS` |
| `late-response` | each response 200 ms after its command | `acmp.bind_rx: 200.0 ms is not under 200.0 ms` |
| `unhandled-answer` | the handling's arm gone, the PROBE_TX's own arm kept after the answer | `was never handled` |
| `handled-on-another-slot` | the handling armed on another slot | `was never handled` |
| `frame-before-commit` | a commit moved past its frame's first byte | `before its commit` |
| `incomplete-model` | the model's tally gone | `did not complete` |
| `no-mailbox-egress` | every `MTX` line gone | `no KL_mbx egress` |
| `egress-without-commit` | a frame leaving `KL_mbx` with no commit | `frames left KL_mbx after` |
| `bench-frames-counted-as-interface-0` | at two interfaces, interface 1's frames logged as interface 0's | `never reached the MAC` |
| `stream-never-advertised` | the entity's stream at the MAC, with no Talker Advertise before it | `no Talker Advertise sent before it` |
| `stream-to-another-address` | the stream sent to an address its Talker Advertise does not name | `no Talker Advertise sent before it names its stream` |
| `tagged-control-frame` | a tagged ACMP frame | `a frame of protocol 0x8100 left the MAC` |
| `missing-aecp-response` | the first AEM response gone | `has no final response` |
| `late-aecp-response` | each AEM response 240 ms after its command | `aecp.response: 240.0 ms is not under 240.0 ms` |
| `aecp-in-progress` | an IN_PROGRESS answer before each final response | `IN_PROGRESS answers` |
| `aem-refused` | the first AEM response carries status 2, NO_SUCH_DESCRIPTOR | `carries status 2, not the 0 its scenario states` |
| `mvu-refused` | the first draw's MVU GET_MILAN_INFO answered with status 1, NOT_IMPLEMENTED | `carries status 1, not the 0 its scenario states` |
| `unanswered-before-the-end` | a command 300 ms before the log ends, unanswered | `has no final response` |
| `log-ends-inside-a-bound` | the same command 49 ms before the log ends | `LOG: it ends 49.000 ms after aecp-get_configuration-1` |
| `egress-past-reserve` | the third PROBE 11 ms and one cycle late at the MAC (#868 item 4) | `maap.egress: 11.` |
| `image-without-the-phy-poll` | no MDIO frame and no publication, as an image without the poll gives | `the image does not poll its PHY` |
| `poll-that-publishes-nothing` | the frames there, no publication | `and 0 publications of the link` |
| `mdio-frame-over-its-time` | one MDIO frame of 155.01 us | `PHY: an MDIO frame of 155.01 us` |
| `publication-inside-a-frame` | one publication 50 us after its poll's last frame began | `PHY: 1 MDIO frames begin before the frame or the publication before them ends` |
| `poll-left-out` | one poll gone, 250 ms between its neighbours | `polls off their period` |
| `first-steady-poll-too-soon`, `poll-2-us-too-soon` | the first poll after the start-up 60 ms early; a later one 2 us early | `polls off their period, the first 65.000 ms`; `the first 124.998 ms` |
| `start-up-without-its-last-read` | the start-up's last frame gone | `polls hold other frames than the firmware sends` |
| `poll-too-soon` | a whole poll more, 65 ms after another | `polls off their period, the first 65.000 ms` |
| `second-poll-40-ms-later` | the same after 40 ms | `polls off their period, the first 40.000 ms` |
| `polls-that-stop` | no poll in the last 300 ms | `PHY: no poll started in the log's last` |
| `poll-that-never-ends` | the last poll's publication gone, 139 ms before the end | `not published a period after their start` |
| `polls-of-one-frame` | each poll after the start-up cut to its first frame | `polls hold other frames than the firmware sends` |
| `polls-of-another-address` | the same polls at address 2 | `not 1.1 1.17 1.0 1.15` |
| `poll-that-writes` | one poll writes register 15 | `polls hold other frames than the firmware sends` |
| `no-publication-after-the-start-up` | the link published once and never again | `polls hold other frames than the firmware sends` |
| `link-up-at-the-arm` | link up before any MDIO frame | `the word 13, not 0` |
| `link-up-with-no-phy-found` | link up after address 0 did not answer | `the word 13, not 0` |
| `link-down-between-two-polls-up` | one poll publishes link down | `the word 0, not 13` |
| `link-at-100-mbps-between-two-polls` | one poll publishes 100 Mb/s | `the word 11, not 13` |
| `link-that-falls` | link down published 1.7 s in, with no poll | `the word 0, not 13` |
| `link-not-up-before-the-draws` | the start-up gone | `the link was not published up` |
| `stretched-poll` | a valid poll whose later frames come 50 ms late | none: it passes |
| `log-that-ends-inside-a-poll` | the last poll cut after its third frame | none: it passes |
| `command-at-its-place-in-the-poll` | a command that waited, at its place | none: it passes |
| `command-off-its-poll` | the same command 1 ms late | `waited for a poll` |
| `command-before-any-poll` | a command said to have waited, before the first poll | `was received before any poll` |
| `command-inside-a-stretched-poll` | a wait that ended on a poll's second frame, after a silence | `waited for a poll and 0 cycles more` |
| `interval-error-past-reserve` | the next deadline armed 11 ms after its PROBE left | `maap.interval_error: 11.` |
| `probe-draw-outside-reserve` | a probe interval drawn at 590 ms | `outside the reserved 511 to 589 ms` |
| `probe-interval-outside-clause` | the second PROBE 42 ms late, its interval 600.03 ms | `is not strictly inside 500 to 600 ms` |
| `maap-frame-on-no-expiry` | the first probe deadline's arm gone | `left on no expired timer` |
| `maap-expiry-cancelled` | that deadline cancelled before it came | `left on no expired timer` |
| `announce-interval-outside-clause` | the second ANNOUNCE 1,001 ms late | `is not strictly inside 30000 to 32000 ms` |
| `no-announce-interval` | the second ANNOUNCE gone | `ANNOUNCEs left the MAC, the run asked for 2` |
| `advertise-timer-not-5s` | every advertise timer armed for 4,999 ms | `not 5000 ms` |
| `adp-delay-outside-table` | a delay drawn at 4,001 ms | `outside 0 to 4000 ms` |
| `later-delay-armed-over` | an arm of 4,001 ms 1 us before the second advertisement's delay | `was written again` |
| `adp-egress-past-ceiling` | every ENTITY_AVAILABLE 400 ms after its delay | `adp.egress: 400.` |
| `available-sent-twice` | the same expiry's ENTITY_AVAILABLE sent twice, a millisecond apart | `adp.advertise_period: 1.000 ms` |
| `no-advertise-period` | the 37 s log with no advertising after the first ENTITY_AVAILABLE | `adp.advertise_period: no sample in a run to its second ANNOUNCE` |
| `stopped-advertising` | the same log with advertising stopping after its second period | `the entity stopped advertising` |

The false logs of #879's reviews, and their like, on the run without load:

| Control | What it changes | Words |
|---|---|---|
| `aecp-answer-of-another-type`, `aecp-answer-unsolicited`, `aecp-answer-to-another-station` | the first AEM response's command_type, its unsolicited bit, its destination | `answers no open command` |
| `aecp-answer-to-another-controller`, `aecp-answer-of-another-entity` | its controller or target entity id | `has no final response` |
| `aecp-answered-twice`, `bind-answered-twice` | the same answer sent again | `answers no open command` |
| `bind-answer-to-another-controller`, `bind-answer-of-another-listener` | every BIND_RX_RESPONSE's controller or listener | `has no BIND_RX_RESPONSE` |
| `answer-to-no-command` | the first UNBIND_RX gone, its answer kept | `answers no open command` |
| `unbind-that-names-a-talker` | every UNBIND_RX_RESPONSE names a talker | `not zeros (Milan v1.2 Table 5.36)` |
| `no-unbind-answer`, `unbind-refused` | every UNBIND_RX_RESPONSE gone; its status 1 | `has no UNBIND_RX_RESPONSE`; `carries status 1, not SUCCESS` |
| `probe-refused`, `probe-handled-as-a-refusal` | the talker refuses and a 4 s arm follows; the arm alone | `refuses it (status 1)`; `not TMR_NO_TK (10000 ms)` |
| `probe-to-another-talker` | the PROBE_TX's talker | `names other parties` |
| `a-draw-short`, `a-probe-short`, `no-advertise-timer` | an AEM command, MAAP's fourth PROBE, ADP's 5 s arm gone | `the run asked for 2`; `3 PROBEs before the first ANNOUNCE`; `no advertise timer armed` |
| `commit-that-never-left`, `egress-that-never-reached-the-mac` | the last ACMP answer gone from `KL_mbx`'s exit on; from the MAC alone | `never left KL_mbx`; `never reached the MAC` |
| `probe-unanswered`, `probe-answer-to-no-probe` | the talker's answers gone; one with another sequence_id | `has no PROBE_TX_RESPONSE`; `answers no PROBE_TX` |
| `command-under-another-tag`, `command-of-another-draw` | the second draw's command and its answer made the first's, the tag kept | `draw 1 sends aecp-get_configuration-1, a command of type 0 and bytes 0004...`; `frame 5 received of the draws` ... `of other bytes` |
| `tag-of-another-command`, `command-without-a-sample` | the tag alone made another command's | `draw 1 sends aecp-get_avb_info-1`; `aecp.response.get_configuration: no samples` |
| `command-no-scenario-states` | a tag that names no command | `has no status stated` |
| `answer-cut-short`, `answer-that-says-it-is-short`, `answer-that-ends-before-its-command` | the READ_DESCRIPTOR answer ended after 60 of its 354 octets; the same, and after 36, with its control_data_length made to fit | `its control_data_length gives it 354`; `a whole one 354 or more`; `a whole one 38 or more` |
| `avb-info-without-its-mapping` | the GET_AVB_INFO answer ended before the one msrp_mapping it counts, its control_data_length made to fit | `holds 58 octets, its msrp_mappings_count of 1 gives it 62` |
| `answer-of-16-octets` | a READ_DESCRIPTOR answer on interface 1 ended after 16 octets | `is 16 octets long, so it ends before its control_data_length does` |
| `bind-answer-that-says-it-is-short`, `unbind-answer-that-says-it-is-short`, `probe-that-says-it-is-short` | every ACMP frame of the type ended after 66 or 64 of its 70 octets, its control_data_length made to fit | `holds 66 octets, a whole one 70`; `holds 64 octets` |
| `maap-probe-that-says-it-is-short`, `available-that-says-it-is-short` | the same after 38 of MAAP's 42 octets, still padded to 60, and 78 of ADP's 82 | `a whole one 42`; `a whole one 82` |
| `frame-cut-on-interface-1`, `answer-that-says-it-is-short-on-interface-1` | an ENTITY_AVAILABLE ended after 30 octets, and an ACMP answer after 66 with its control_data_length made to fit, both sent on interface 1 | `on interface 1 ... is 30 octets long`; `holds 66 octets, a whole one 70` |
| `no-first-advertisement`, `available-on-no-expiry` | no ENTITY_AVAILABLE; its timer's arm gone | `adp.egress: no samples`; `left on no expired timer` |
| `link-up-delay-outside-its-range`, `link-up-available-past-its-ceiling` | the first delay drawn at 4,001 ms; its ENTITY_AVAILABLE 400 ms late | `outside 0 to 4000 ms (Milan v1.2 5.6.3.5.3)`; `is not under 400.0 ms` |
| `startup-delay-outside-its-range`, `startup-available-past-its-ceiling` | the link up before the ready line, and the first delay drawn at 2,001 ms; its ENTITY_AVAILABLE 200 ms late | `outside 0 to 2000 ms (Milan v1.2 5.6.3.5.2)`; `is not under 200.0 ms` |
| `delay-armed-with-the-link-down`, `delay-armed-just-before-the-link` | the first delay armed 32 ms before the link is published up; one cycle before | `before the link was published up at cycle` |
| `first-delay-long-after-the-link`, `startup-delay-long-after-the-link` | the first delay armed 563 ms after the link and drawn at 3,900 ms; at 1,900 ms with the ready line after the link | `ms after the link was published up, not under 4400 ms`; `not under 2200 ms` |
| `illegal-first-delay-armed-over`, `legal-first-delay-armed-over` | an arm of 4,001 ms, or of 3,000 ms, 10 us before the first delay's own | `outside 0 to 4000 ms (Milan v1.2 5.6.3.5.3)`; `was written again at cycle` |
| `available-on-a-second-delay` | the same with an arm of 1 ms, which expires and sends nothing | `not on the first one` |
| `egress-lost-between-two`, `mac-frame-without-its-exit`, `last-byte-before-its-exit` | frames gone at the MAC with others after them; a frame at the MAC alone; an exit after the frame's last byte | `left KL_mbx on interface 0 at cycle`; `left the MAC after 6 left KL_mbx`; `before it left KL_mbx at` |
| `frame-of-another-length`, `stream-with-no-header`, `no-count-of-refused-beats` | a line whose octets are not its count; a stream's first line gone; a count gone from the `SUMMARY` | `carries 70`; `with no STREAM line before it`; `the SUMMARY line has no rx_stalls` |
| `one-millisecond`, `fractional-millisecond` | one `MS` line; a clock of 100,000,001 Hz | `fewer than two milliseconds`; `no whole number of cycles` |
| `never-ready`, `run-of-no-draw` | the ready line gone; a run asked for no draw | `never reached its ready line`; `a run of 0 draws` |
| `cut-log`, `empty-log`, `frame-missing-from-the-log` | the log's end, all of it, one sent frame gone, the `SUMMARY` left | `it is cut`; `no tally`; `the model counts` |
| `slow-line`, `frame-inside-the-gap`, `refused-beats` | every beat at 10 bus cycles; a frame inside its predecessor's gap; 125,000 received beats refused | `frames off 1 Gb/s`; `frames closer than the gap`; `the datapath refused 125000 received beats` |
| `streams-without-load`, `load-never-asked-for` | a stream, or the loaded log, graded as a run without load | `a run without load carries 1 streams`; `is not in the run's stimulus` |

And on the loaded log, graded against its stimulus:

| Control | What it changes | Words |
|---|---|---|
| `load-asked-for-and-absent` | the log of a run without load | `0 offers of load acmp, its stimulus has 2` |
| `load-of-no-frames`, `load-of-one-interface` | a burst the model offers empty, or without interface 1's part, and counts so | `it queued 0 frames` ... `its stimulus gives 2`; `it queued 2 frames` ... `its stimulus gives 3` |
| `load-of-other-bytes`, `load-line-without-its-skips` | one octet of a load frame; the end of a `LOAD` line | `is not the one its stimulus gives`; `a LOAD line without its queue cycle` |
| `deadline-burst-early`, `burst-before-it-begins`, `step-burst-early` | MAAP's first burst 100 ms early, with its `LOAD` line and without; a draw's burst 2 ms early | `its own arm's deadline puts it at`; `a frame was received before cycle`; `more than 1 ms before its draw's command` |
| `deadline-load-that-met-no-expiry`, `burst-of-another-arm` | ADP's only burst before an expiry late; a burst queued at no arm | `no expiry of timer slot 0 met a burst of load adp`; `not one at each` |
| `load-queued-and-never-received`, `step-burst-in-part` | every load frame gone; one gone | `0 of its 3 frames were received`; `2 of its 3 frames were received` |
| `step-burst-after-its-command`, `deadline-burst-late` | a burst 400 us late | `it was not in before its draw's command ended`; `the burst of load adp for the expiry` |
| `arm-without-its-burst` | one of MAAP's offers gone | `4 offers of load maap for 5 arms` |
| `echo-skipped-after-the-announce` | an echo queued after the ANNOUNCE skipped, as a history the unrelated frames filled leaves it | `echoes of load maap skipped on interface 0 ... after its first ANNOUNCE left` |
| `received-frame-unaccounted` | one load frame received untagged | `22 delivered load frames and 4 a draw (2 draws) are not the 31 frames the model received` |
| `load-offer-over-delivered` | a fourth frame of the first offer, of three, received under its tag | `LOAD: 4 frames of offer 0 of load acmp were received, 3 were queued` |
| `no-stream`, `stream-of-short-frames` | the stream gone; frames of 66 octets | `0 streams on the wire, interface 0 declares 1`; `the shape sends 90` |
| `stream-at-half-its-cadence`, `stream-with-a-frame-missing` | a frame every 250 us; one frame gone | `class A sends one every 125 us`; `frames are missing` |
| `stream-after-the-draws-began`, `stream-that-stops` | its first frame after the first bind; its last 100 ms before the end | `after the first draw began`; `before the log ends` |

After every run's grade, `run.py` grades two plants on that run's own log, and each must be caught:

| Plant | What it changes | Words |
|---|---|---|
| `egress-past-reserve` | the first timer-driven PROBE moved 12 ms later at the MAC, past the 11 ms reserve | `maap.egress: ... is not under 11.0 ms` |
| `shifted-clock` | the log graded at 125 MHz | `the clock is shifted` |

We removed 104 selected checks one at a time.
Each removal made the self-test fail or stop.
Four refusals of `run.py`'s command line are not among them and have no control: no `--build-dir`, a directory inside the checkout, a campaign without `--out`, and nothing to regrade.

## Limits

- At 8x8 only two short runs of 16 draws exist: the campaign has not been run there, so its announce interval, its advertise periods and a campaign's number of draws are not measured at that shape.
- The MAC core's and the PHY's own pipeline delays are outside the simulation; they add a fixed sub-microsecond each way.
- The gPTP plane is off (`GPTP_PLANE_EN_P` 0): its peer and its 125 MHz clock are not modelled, so no gPTP frame shares the line, and no grandmaster change reaches the loop.
- The CSR window's AXI4-Lite access is the testbench's, on the datapath clock; the product's Wishbone bridge and crossing are not modelled.
- `KL_mbx`'s host port is joined straight to the CPU half, where the product has [`KL_chi_top`](../../../hdl/milan/chi/KL_chi_top.sv) between them; the byte crossings' FIFOs are verilog-axis ones, sixteen bytes deep as the LiteX ones of the product.
- A received beat that the datapath refuses waits outside every figure, so a run with one fails.
- The PHY's link never falls in a run, so no figure holds a poll that publishes a loss, up to 18 frames; the [split boot simulation](../ctrl_split_boot/README.md) has those. Interface 1 has no PHY.
- The flash is blank and erases and programs at once, as in the CPU budget harness.
- The firmware polls the mailbox (`CTRL_MBX_WFI` undefined), as the platform is linked.
- MAAP draws its intervals from an xorshift32 seeded with the MAC plus NOW_MS at `maap_begin` (B.3.6.1), which the boot fixes in a cycle-true model. So every run at a point draws the same intervals; the seeds move the stimulus and its load against each expiry, which is what moves the egress.
- Interface 1 at 8x8 has no datapath and sends no stream; its figures are not graded.
