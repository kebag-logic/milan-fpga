<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# The F2-F5 timing hooks on the target core (#665 S5)

This harness measures the eight NFR-SCOUT-03 hooks of [FR_NFR.md 3.4.2](../../../docs/reference/FR_NFR.md#342-control-service-test-hooks) on the split placement's core.
The hooks are H-ADP, H-DISC, H-ACMP (its commit part), H-AECP, H-NOTIFY, H-COUNTERS, H-MAAP and H-SRP.
The image is the split platform's ([`ctrl_plat_image.py`](../../../sw/firmware/ctrl/test/ctrl_plat_image.py), lane S3), linked unmodified.
It runs on the [CPU budget harness](../ctrl_service_budget/README.md)'s split SoC (lane S2), with the platform's CSR window added.
Each path is measured in target cycles, from its RX_HEAD commit or triggering event to the end its probe names ([Grading](#grading)).
Each is graded against its hook's bound, at the shipping shape and the largest, alone and under the composed load.
Each hook's ordering obligation is checked on the same logs, apart from the budget.
Each hook has a planted late service and a planted ordering defect, and each must be caught by its own words, a late plant on the path it delays.

Its contract is the [S5 assignment](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6513150371) on #665, which amends the plan's S5:

- **The bound.** T_svc = 20 ms (owner, 2026-10-29). Each path is graded against min(T_svc, its family's ceiling), as [FR_NFR.md 3.4.1](../../../docs/reference/FR_NFR.md#341-control-service-budget-and-normative-timing) has it. That is 20 ms for every hook, SRP's too since the owner's ruling of 2026-11-06. An owed MRPDU and the two JoinTime paths have their wait W on top of that; the held push has not ([The hooks](#the-hooks)).
- **Wider bounds that are not applied here.** The same section gives two kinds of paths more time. Notices queued behind one another have their own bound. Under every channel's burst at once, the last ACMP, ADP or MAAP record of its burst has 30 ms. The CPU budget harness grades by those bounds. This harness holds every path to 20 ms, so a `LATE` finding of such a path can be within its wider bound. None is in the runs of [Results](#results). For the ALL push, a column for information gives the ceiling that the ruling of 2026-11-06 set for a queued notice: 20 ms at 1x1 and 60 ms at 8x8. Later rulings gave these notices more time.
- **The clock.** The split CPU's product clock is 100 MHz, the SoC's `sys` clock, which is also its bus clock ([the owner's decision of 2026-10-30](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6514866239)). That decision supersedes the 50 MHz Milan clock that [the correction](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6508196970) named as the product's. Every hook is graded at 100 MHz. The harness's CPU runs on `sys` itself, as the product's does. The 50 MHz figures are history: the clock stays selectable, labelled so, and is never graded as the product's.
- **The firmware.** The split platform's as it is in this tree, with the firmware cuts of #810 and the control loop's priority tiers (#894).

## Contents

- **[Run and reproduce](#run-and-reproduce)** -- The prerequisites, the points, the clocks, the face arms, the plants and the self-test.
- **[The SoC and the testbench](#the-soc-and-the-testbench)** -- What is the CPU budget harness's, what this harness adds, and the two face arms.
- **[The hooks](#the-hooks)** -- Each hook's paths, bound, reference interval, ordering obligation and plants.
- **[Grading](#grading)** -- The bound, the layout swing, the margin, alone and under load, the ordering checks, a superseded probe, and what a run owes.
- **[Results](#results)** -- Each hook at both points and both arms at the product clock, and the plants.
- **[Findings](#findings)** -- What the measurement shows, by hook.
- **[History](#history)** -- The figures before the firmware cuts, and those at the earlier 50 MHz clock.
- **[Limits](#limits)** -- What is not measured, and why.

## Run and reproduce

Use the [CPU budget harness's prerequisites](../ctrl_service_budget/README.md#run-and-reproduce): the product LiteX tree, the pinned RV32 SDK, Verilator and the offline CPU generator (`COURSIER_MODE=offline`, `SBT_OPTS=-Dsbt.offline=true`).
The build needs four submodules, and stops when one is missing:

```sh
git submodule update --init protocol-processor gptp-processor \
  third_party/lwSRP third_party/tsn-c-stack
```

Keep build directories outside the checkout.
The portable self-test needs Python, PyYAML, a C++ compiler and the `timeout` command. The docs job runs it on every pull request:

```sh
python3 -B tb/verilator/ctrl_service_hooks/run.py --self-test
```

A run builds the runtime, the image, the SoC and the native model, then runs the groups of its face arm.
Try one short group first, to see that the build works:

```sh
python3 -B tb/verilator/ctrl_service_hooks/run.py --point 1x1 \
  --build-dir /tmp/hooks-try --groups hooks-late-disc
```

On a computer that did other work too it took 26 minutes, 3 for the build and 23 for the simulation. It ends with 1 path, 0 refusals and 0 findings, and exits 0.

The four runs of [Results](#results) are these, at the product clock. Each needs a build directory of its own, because a second run in the same one replaces the build and the results of the first:

```sh
python3 -B tb/verilator/ctrl_service_hooks/run.py --point 1x1 --arm idle \
  --build-dir /tmp/hooks-1x1-idle --record-findings
python3 -B tb/verilator/ctrl_service_hooks/run.py --point 1x1 --arm answering \
  --build-dir /tmp/hooks-1x1-answering --record-findings
python3 -B tb/verilator/ctrl_service_hooks/run.py --point 8x8 --arm idle \
  --build-dir /tmp/hooks-8x8-idle --record-findings
python3 -B tb/verilator/ctrl_service_hooks/run.py --point 8x8 --arm answering \
  --build-dir /tmp/hooks-8x8-answering --record-findings
```

Each of the four took 7 to 9 hours with `--jobs 3`, on a computer that did other work too. While the groups are simulated the screen shows nothing new; the logs in the results directory grow. At its end the run prints `GROUP <name>` for each group that has a log; the [night list](../../../docs/testing/TESTING.md#12-long-simulations-and-self-tests-and-what-starts-each) compares these names.
A run writes its tables to `table.md` and every row to `results.json`, in `<build directory>/results` unless `--out` names another directory.
When a build step fails, the screen names the step's log.

`1x1` is `endstation_ax7101_1x1_tdm8` with one interface, the shipping shape.
`8x8` is `endstation_ax7101_8x8` with two, the largest.
At `8x8`, and only there, the image and the SoC's memory plan name the ledgered point `platform-8x8-two-interfaces`, which plans 65.5 RAMB36 for this image, within the 66.0 that [`ctrl_memory.py`](../../../sw/litex/ctrl_memory.py) allows it. It was 59.0 by [the ruling of 2026-10-29](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6505997821) on #665, and 59.5 by that [of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6839847820) on #894.

`--cpu-clock` names the CPU clock: `sys`, the product's 100 MHz, by default, or `milan`, the 50 MHz history clock. The bus stays at 100 MHz.
`--arm answering` runs the labelled answering-face arm ([The SoC and the testbench](#the-soc-and-the-testbench)), the only arm with H-COUNTERS. Without `--arm` the formal arm runs, `idle`.

Without `--record-findings` a path over its bound fails the run.
A path within its bound by less than the layout swing fails it too ([Grading](#grading)).
With it, the late paths of `backlog-owed` are recorded and pass, because that group holds the egress for 60 ms itself ([Findings](#findings)). A late path of any other group still fails the run, as any refusal and any ordering finding does.
A run also fails when it shows too little ([What a run owes](#what-a-run-owes)).
`--groups` selects groups, their names separated by commas, and `--jobs` sets how many simulate at one time (8 by default).
The groups run as one simulation, and the `save-bind` groups of 1x1 as a second. Each forks where its scripts part ([One run for all groups](#one-run-for-all-groups)).
`--reuse-build` reuses a build only if every input recorded in its `build.json` still has its digest: the image, its runtime, the ROM files, the testbench as built, the CPU budget harness's testbench and observers, the SoC Verilog, this harness's SoC and build modules, and the firmware and configuration trees.
`--regrade` grades the logs already in the results directory, on a reused build.
When a run ends it writes a `<group>.run.json` beside each log: the digests of the native model, of the script and of the log itself, and the flash part's times.
`--regrade` refuses a group whose log or record is absent, whose record is not this build's, or whose log is not the one its record was written for.

A plant builds a scratch copy of the firmware's tree with one planted defect, at 1x1 and the product clock (100 MHz), and runs the plant's group:

```sh
python3 -B tb/verilator/ctrl_service_hooks/run.py --plant adp-late --build-dir /tmp/hooks-plant-adp-late
```

The plants are `adp`, `disc`, `acmp`, `aecp`, `notify`, `counters`, `maap` and `srp`, each `-late` and `-order`.
The run prints `PLANT <name> caught: <its finding>` and exits 0 when its hook's finding starts with the plant's words, on the path it delays for a late plant, and `ESCAPED` and 1 otherwise.
So a path the plant's group already missed unplanted could not catch it: were `counters.all` over its bound with no plant at all, that finding would not catch `counters-late`, which must be found on `counters.first`.
A plant's run is judged by that finding alone: its other findings and its refusals are printed and do not change its exit status.

The directory has no Makefile, for the CPU budget harness's reason: the serial sweep discovers every Makefile, and registering a suite is a CI change.
No workflow builds this harness either.
No hosted job has the picolibc and compiler-rt packages, the patched LiteX tree and Verilator together.
So whoever changes the split SoC, its flash map or the CPU budget harness's build runs one plant here.
[`hooks_build.py`](hooks_build.py) takes the firmware tree's path from the [split boot harness](../ctrl_split_boot/run.py) and delegates every firmware compile to `ctrl_plat_image.py`, so the TSN stack boundary gate's search by text does not list it.

## The SoC and the testbench

[`hooks_soc.py`](hooks_soc.py) builds the CPU budget harness's split SoC from its own parts ([`split_soc.py`](../ctrl_service_budget/split_soc.py), imported read only):

- the shipping VexiiRiscv with the split placement's 4 KiB instruction cache, the CPU at 100 MHz (`sys`, the product's) or 50 MHz (`milan`, history), and its bus at 100 MHz. Under `sys` the CPU has no clock of its own and no crossing to the bus, as the product's has none. Under `milan` it keeps both;
- `milan_soc.add_ctrl_memory` built from the linked image;
- `KL_mbx` behind `KL_mbx_wb`, its datapath on the testbench's pads, each face commit acknowledged at the contract's bound;
- LiteSPI and `timer0` where the split SoC puts them, the flash window uncached and not executable, as the product's split CPU has it; the UART.

The addresses come from the split SoC's own map, which `build.flash_map` of the CPU budget harness generates at the start of every build.
Both links of the image and both exports of the SoC take that map, and an export that places a flash device elsewhere is refused.

It adds the Milan CSR window at `milan_soc.MILAN_CSR_BASE`, answered in gateware from a register file.
ID and VERSION are the datapath's reset values; every other word is the [split boot simulation](../ctrl_split_boot/README.md)'s seeded value until written, then the value written.
`TOD_RD_LO/HI` hold the simulated time of the last `PTP_CMD` snapshot.
The split boot simulation answers the same words from its testbench, so the boot, the CSR policy and MAAP's report run as there.

The image is linked twice, as the split boot simulation links it: against the platform's fixture map, then against this SoC's own `csr.csv`, and the two exports' maps must be equal.

The face block (contract 2.3) has two arms:

- **`idle`**, the formal arm: connected exactly as the CPU budget harness connects it, its window answers and events held idle as `milan_soc.CtrlMailbox` holds them, each commit acknowledged at the bound. A window read times out, as on the fabric-less split SoC.
- **`answering`**, a labelled test arm: a datapath that answers the CTR and GSI windows at the slowest the contract allows, `wait_cycles - 1` cycles after the request opens, the last cycle `KL_mbx`'s window accepts. CTR answers word *w* with (changes on that interface << 8) | *w*, and `counters_valid` with every bit; GSI answers 3 to the format verdict and 0 to every other word. The testbench drives the counter-change event. H-COUNTERS runs only here: its push reads the CTR window, so on the idle arm it is never sent. The AMAP and EDIT windows and the AVB_INFO, AS_PATH and live-map events stay idle in both arms. The CPU budget harness's rows are those of its own `answering-ports` arm here, so a GET_COUNTERS, a GET_AVB_INFO and a GET_AS_PATH must succeed, where the idle arm must refuse them.

The testbench is the CPU budget harness's [`sim_main.cpp`](../ctrl_service_budget/sim_main.cpp), copied into the build directory with the additions of [`hooks_build.py`](hooks_build.py) (`TESTBENCH`, `CSR_STORES`):

- the `ctrchg <if> <type> <index>` step, a one-cycle counter-change pulse with its descriptor, logged `CTRCHG <bus cycle> <if> <type> <index>`;
- every CPU store into the Milan CSR window, logged `CSRW <bus cycle> <offset>`, which the H-MAAP check reads.

Each addition's anchor must occur exactly once, or the build is refused by name.
The CPU budget harness's observers, configuration header and grader are used unchanged.
Its parser refuses a line it does not know, so this harness takes its own lines off first and hands each counter change to it as a pad, `pad:CTR:<if>` ([`hooks.py`](hooks.py), `parsed`).

## The hooks

| Hook | Its paths | Bound | Reference interval, for the margin | Ordering obligation, checked apart from the budget |
|---|---|---:|---|---|
| H-ADP | family `adp`: DISCOVER, the timers, GM, link, the event row, ADP records under load | 20 ms | 2 s, the extent of the random window (Milan v1.2 5.6.3.5.2) | An ENTITY_AVAILABLE carries the grandmaster in force when it is built: the first after a grandmaster change carries the new one (Milan v1.2 5.6.3.5.7; IEEE 1722.1-2021 6.2.2.16) |
| H-DISC | family `disc`: ENTITY_AVAILABLE and ENTITY_DEPARTING from RX_HEAD, TMR_NO_ADP, the bound-talker rows | 20 ms | 200 ms, borrowed from the ACMP transaction it can start (Milan v1.2 5.5.2.3, Table 5.26) | Discovery records are applied in arrival order: a bound talker's DEPARTING then AVAILABLE leaves its sink discovered, so its PROBE_TX_COMMAND follows (Milan v1.2 5.6.4.5.1, 5.6.4.5.3, Table 5.54) |
| H-ACMP | family `acmp`: every listener and talker command, the timers, the ring and owed rows | 20 ms | 200 ms, the timeout of a transaction: a deadline (Milan v1.2 5.5.2.3, Table 5.26) | The commands of one controller are answered in arrival order |
| H-AECP | family `aecp`: every solicited response, AECP records under load | 20 ms | 240 ms, the time to respond: a deadline (IEEE 1722.1-2021 9.3.2.6) | Every face value a response promises is committed before the response ([`ARCHITECTURE_HW_SW_SPLIT.md` section 1](../../../docs/ARCHITECTURE_HW_SW_SPLIT.md#1-ownership-rule); Milan v1.2 5.4.5.2; IEEE 1722.1-2021 7.5.2) |
| H-NOTIFY | family `notify`: every fan-out at registration capacity, alone and under load | 20 ms | 240 ms, borrowed from AECP's response | The successful command's response is committed before any of its notifications (Milan v1.2 5.4.5.2; IEEE 1722.1-2021 7.5.2) |
| H-COUNTERS | the counter push (answering arm): a change, every served descriptor (ALL) as one path and per descriptor, the held push, under load | 20 ms | 1 s, borrowed from the update of the counters (Milan v1.2 5.3.7.7, 5.3.8.10) | One descriptor's pushes to one recipient leave the simulated mailbox at least 1 s apart (Milan v1.2 5.4.5.2, Table 5.22) |
| H-MAAP | family `maap`: the PROBEs, ANNOUNCE, DEFEND, MAAP records under load | 20 ms | 500 ms, the lower end of the probe interval (IEEE 1722-2016 B.3.4.2, Table B.8) | The talker DA gate is published before the allocation is reported (Milan v1.2 4.3.3.1; `maap_mbx.c`, `range`) |
| H-SRP | family `srp`: startup, Listener Ready, malformed, Domain, SRP records under load | 20 ms (+ W) | 180 ms, the shortest JoinTime (IEEE 802.1Q-2018 10.7.11; Milan v1.2 Table 4.3) | The adopted Domain is published (SR_DOMAIN) before the MRPDUs that carry it (`srp_mbx.c`, `change_domain`; contract 2.2) |

Two of these intervals are deadlines for a response: ACMP's 200 ms and AECP's 240 ms.
The others are related times from which [FR_NFR.md 3.4.1](../../../docs/reference/FR_NFR.md#341-control-service-budget-and-normative-timing) derives a budget, and no deadline of these paths.
What a path must meet here is its bound, the project's own 20 ms. Three kinds of path have a wait W beside it:

- The held push has 20 ms from its eligibility. Its W is recorded separately and adds nothing.
- An owed MRPDU has 52 ms, which include a 32 ms allowance.
- The two JoinTime paths, `srp.register_tx` and `srp.domain`, have 220 ms, which include a wait of up to 200 ms.

The CPU budget harness's groups carry seven hooks' paths, graded by its own grader, but its fixture and boot-fault groups.
This harness adds, in [`hooks.py`](hooks.py):

- `hooks-counters` and `hooks-load-counters` (answering arm): every registration a recipient; a change of STREAM_INPUT 0's counters, then 100 ms later a change of a descriptor the source keeps no bit for, which posts ALL, reported as one path and per descriptor ([Grading](#grading)); then the held push; and the push under the composed load, sixteenth on the event ring;
- `hooks-load-notify`: a SET_NAME fan-out to every registration, last of the AECP ring's burst, while every other channel carries its admitted burst and fifteen grandmaster changes fill the event ring;
- `hooks-disc-aging`: H-DISC's aging, its window opened after the arm ([Grading](#grading));
- `hooks-order-adp` and `hooks-order-acmp`: the instances H-ADP's and H-ACMP's ordering checks apply to;
- `hooks-late-disc`, `-acmp`, `-aecp`, `-notify`, `-maap` and `-srp`: one path each with a wait long enough to see a late service end, for the late plants. The CPU budget harness's own groups wait only as long as their paths take unplanted. H-ADP's late plant runs in that harness's `control` group.

Each composed row of this harness carries the CPU budget harness's defined load of its rows without a LINK event (`grade.defined_load('backlog-owed')`): every channel's admitted burst and fifteen grandmaster changes.
The window must commit exactly that, as there.
It opens a full refill after the registrations, so every token bucket is full. Its fifteen grandmaster changes come at its first instant, ahead of every channel's burst, as in the CPU budget harness's backlog rows (`scenario.gm_run` before `scenario.composed_load`).
That is the burst [the ruling of 2026-11-04](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6634982529), item 1, puts in the SRP row's scope: a grandmaster change at the load's first instant with every bucket full. So H-SRP's figure under the composed load is that row's.

### The plants

Each plant is a scratch copy of the firmware's tree with its edits, every anchor found exactly once ([`hooks_build.py`](hooks_build.py), `planted`), never an edit of the checkout.
A late plant spins 120,000 turns in the hook's service path, each a load and a store of a counter in sram, past the 20 ms bound at 100 MHz ([Results](#results) gives each plant's figure). An ordering plant reorders the hook's outputs or the state they carry.

| Plant | Its defect | Group | Its words |
|---|---|---|---|
| `adp-late` | `adp_mbx.c`: the receive handler spins before `adp_rx` | `control` | `LATE H-ADP` on `control.discover.if0` |
| `adp-order` | `adp_mbx.c` `port_gptp`: each read returns the grandmaster of the read before | `hooks-order-adp` | `ORDER H-ADP` |
| `disc-late` | `acmp_mbx.c` `on_adp_frame`: spins before `acmp_adp_rx` | `hooks-late-disc` | `LATE H-DISC` on `hooks-late-disc.entity_departing.if0` |
| `disc-order` | `acmp_mbx.c` `on_adp_frame`: an ENTITY_DEPARTING is held and applied after the next AVAILABLE | `acmp-disc` | `ORDER H-DISC` |
| `acmp-late` | `acmp_mbx.c` `on_frame`: spins before `acmp_rx` | `hooks-late-acmp` | `LATE H-ACMP` on `hooks-late-acmp.get_rx_state.if0` |
| `acmp-order` | `acmp_mbx.c` `on_frame`: a command is held and taken after the next | `hooks-order-acmp` | `ORDER H-ACMP` |
| `aecp-late` | `aecp_mbx.c` `frame`: spins before `aecp_rx` | `hooks-late-aecp` | `LATE H-AECP` on `hooks-late-aecp.read_descriptor.if0` |
| `aecp-order` | `aecp_face.c` `changed` defers the publication to the face's poll, and `aecp.c` no longer waits for it | `aecp` | `ORDER H-AECP` |
| `notify-late` | `aecp.c` `fan_out`: spins once before a fan-out's first recipient | `hooks-late-notify` | `LATE H-NOTIFY` on `hooks-late-notify.set_name.if0` |
| `notify-order` | `aecp.c` `transmit`: the notifications are sent before the owed response, whose head is kept, so that it still leaves as the answer | `aecp-fanout` | `ORDER H-NOTIFY` |
| `counters-late` | `ctrl_app_aecp.c` `face_event`: spins on COUNTERS_CHANGED | `hooks-counters` | `LATE H-COUNTERS` on `counters.first.if0` |
| `counters-order` | `aecp.c` `asynchronous`: the 1 s spacing after a counter push's departure is dropped | `hooks-counters` | `ORDER H-COUNTERS` |
| `maap-late` | `maap_mbx.c` `receive`: spins before `maap_rx` | `hooks-late-maap` | `LATE H-MAAP` on `hooks-late-maap.defend.if0` |
| `maap-order` | `maap_mbx.c` `range`: the allocation is reported before the DA gate is published | `maap` | `ORDER H-MAAP` |
| `srp-late` | `srp_mbx.c` `receive`: spins before `apply_receive` | `hooks-late-srp` | `LATE H-SRP` on `hooks-late-srp.listener_ready.if0` |
| `srp-order` | `srp_mbx.c`: the adopted Domain is published after the next MRPDU is sent | `srp` | `ORDER H-SRP` |

## Grading

[`run.py`](run.py) grades each group's log with the CPU budget harness's grader ([`grade.py`](../ctrl_service_budget/grade.py)): the starts and ends, the clock conversion, the pass bound, the composed load and its service, as that harness defines them.

A path ends where its probe says: at a TX commit, at a timer command, at the register write that publishes a state, or at the end of a pass.
For example, ENTITY_DEPARTING ends when the sink's timer is cancelled, and a record under the composed load (`service.`) at the end of the pass that released it.
A `WIRE` line of a log is the last byte of a frame leaving the simulated mailbox. H-COUNTERS' ordering check reads those lines. Nothing here is measured on a cable.

Then, for each measured path:

- its hook is its family's, but a counter push, whose probe names start `counters.`;
- its bound is min(T_svc, its family's ceiling), plus W for an owed MRPDU and the two JoinTime paths, but not for the held push ([The hooks](#the-hooks)); it fits at its bound and not one hundredth of a microsecond past it; a record never released or a command never answered never fits;
- its amended bound is a column for information, and no verdict, finding or count reads it. It differs from the bound only for `counters.all` at 8x8, as one path or per descriptor: 60 ms, the ceiling for a queued notice;
- its slack is its bound in CPU cycles less its own CPU cycles. A path within its bound by fewer CPU cycles than the layout swing, 6,490, is a finding, `NARROW`, as a path over it is `LATE`. That swing is one pass's measured spread from data layout alone, 195,050 to 201,540 cycles on the same records, and a fit by less than it fits by chance ([the ruling of 2026-11-04](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6634982529), item 2). This harness takes that figure as given and does not measure a swing of its own;
- its margin is arithmetic only: its hook's reference interval less W and the path's time. No verdict reads it, and it can be below zero beside a path that fits. At 8x8 on the answering arm `srp.register_tx.t1.if0` takes 125.66 ms, within its 20 ms + 200 ms, and its margin is 180 - 200 - 125.66 = -145.66 ms. For a response with a deadline (H-ACMP, H-AECP) the margin is what is left for ingress, egress and the network, which this harness does not measure;
- it is under the composed load when its group is one of the CPU budget harness's backlog rows, a window of one in a save (`backlog-adp@`), or one of this harness's composed rows.

Each hook's figure is its worst path alone and its worst under the composed load.
The worst path has the longest service: its time, less W where the time contains it.

- The held push's time starts when its wait has ended, and an owed MRPDU's (`*.mrpdu.*`) at its transmit opportunity. Neither contains W, so nothing is taken off.
- For `srp.register_tx` and `srp.domain` W is the longest wait allowed, 200 ms, not the wait that happened. So their service alone is not known, and no figure of H-SRP shows it. They are held to their whole bound, 220 ms.

[`hooks.py`](hooks.py) names every path with a W in one of two lists, `WAIT_IN_TIME` and `WAIT_NOT_IN_TIME`.
A path with a W in neither stops the run: it prints `REFUSED` with the path's name, writes no table and exits 1. The logs stay, so once the path is named, `--regrade` grades them without a new simulation.

H-COUNTERS' held push is graded from its eligibility, as the hook row says ("previous notification wire time supplies eligibility"): from 1 s after the last `WIRE` line of the first push, or from the change if later, to its last recipient's commit.
The time it was held after the change is its W, recorded beside it.

H-COUNTERS' ALL push is reported both ways until the question of one path against one per descriptor is decided ([the assignment](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6677495623)).
`counters.all` is one path, from the change to the last push of every other served descriptor, as the H-COUNTERS row reads.
`counters.all.t<type>.i<index>` is that descriptor's path, from the same change to its own last recipient's commit.
A descriptor's row therefore includes the descriptors pushed ahead of it, and both kinds are graded against the same bound.

Each ordering check reads the order of the hook's outputs and the state they carry, never their latency, and counts the instances it applied to.
A check that applied to nothing is reported as not applied, never as passed.
On the idle arm H-COUNTERS' check has nothing to apply to, by construction.

H-DISC's check can also leave an instance undecided, counted apart from the instances it applied to.
The sink sends its PROBE_TX_COMMAND only after its TMR_DELAY, a draw of 0 to 1000 ms (Milan v1.2 Table 5.29; tsn-c-stack `ACMP_TMR_DELAY_MAX_MS`).
The check's window ends at the interface's next ADP record, which could rediscover the talker.
A PROBE_TX_COMMAND inside the window passes the instance.
A window without one is a finding only when it is longer than 1040 ms: the ENTITY_AVAILABLE's service, the longest delay, then the timer's service, each service at its 20 ms bound.
A shorter window without one is undecided: the draw may simply have run past the next record.
At 8x8 the CPU budget harness's `acmp-disc` gives such a case on both arms. On interface 1 the script's next ADP record comes about 561 ms after the ENTITY_AVAILABLE, and the sink probes only after 615 ms on the answering arm and 883 ms on the idle one.

### What a run owes

A log that shows nothing has no path over its bound and no output out of order, so a run must also show that it looked:

- every selected group has its log, and at least one group is selected;
- a run of every group measures a path of each hook and applies each hook's ordering check at least once. The idle face serves no counters, so H-COUNTERS owes neither there. A run with `--groups` owes neither;
- a group made for one ordering check, `hooks-order-adp` or `hooks-order-acmp`, applies that check at least once, also when it runs alone;
- on each interface `hooks-order-acmp` sends four commands. Each must be answered on its own interface with the type of response its command asks for, and two of them must have waited together, so that an order was compared. The group measures no path, so its grade alone would pass a run that never answered.

What is missing is a refusal, and the run exits 1.
A plant's run owes its log and its finding; a refusal is printed and does not change its exit status.

A script's bounded wait may time out, and the group goes on. That is no refusal: each path is graded on what the log holds. The table lists these waits, so that a reader sees where the CPU was not quiet when the next step came.

**To modify.** A new group made for one ordering check goes into `hooks.ORDER_GROUPS`. If it measures no path, it also needs a rule like `hooks.acmp_unproved`.

### One run for all groups

Most scripts start alike: the boot, the settling, MAAP's wait.
The 72 windows of `backlog-adp@` part only at the flash event that starts their phase, more than 2 s in.
So `run.py` gives the testbench the scripts together (`--shared`), and [`shared_steps.hpp`](../ctrl_service_budget/shared_steps.hpp) simulates the steps the scripts share only once:

- before each step it compares that step in every script the process still stands for;
- where they differ, it forks one process for each other step, and gives it the log so far;
- a process ends when its script does, so each group still has a whole log of its own.

The flash part's erase and program times hold for a whole simulation.
So the groups that ask for times of their own, the CPU budget harness's `save-bind` groups at one interface, are a second simulation, with those times.

This changes no result: the model is deterministic and single-threaded, and a forked process holds the same state as a run of its own.
[`shared_steps_test.py`](../ctrl_service_budget/shared_steps_test.py) holds that on a toy simulation, log by log and byte for byte, with seven planted defects.

**To modify.** A new group needs nothing: it shares what its script has in common with another's.
Put the steps that differ as late as the group allows.
A step may not depend on the group's name or on the rest of the script, and the model must stay single-threaded.
To run one group alone, name it with `--groups`.

The `disc-order` plant's window is 1202 ms at 100 MHz, because without a probe that group's wait for two runs to its full 1.2 s, so the plant is decided.

**A superseded probe.** On the platform image at 8x8 and the 50 MHz history clock, the CPU budget harness's `acmp.tmr_no_adp.if1` (group `acmp-disc`) finds no TMR_NO_ADP expiry after its mark.
Interface 1's sink re-arms its aging timer, from an ENTITY_AVAILABLE with valid_time 1, after that group's mark, so the expiry 2 s later falls past the group's 1.9 s window.
`hooks-disc-aging` measures the same path with its window opened after the arm.
A refusal of the earlier probe is reported as superseded only where `hooks-disc-aging` measured the same path on the same interface (`hooks.SUPERSEDED`); any other unmeasured path is a refusal, and fails any run but a plant's.
At the product clock `acmp-disc` measures that probe itself at both points, so no run of [Results](#results) supersedes anything; the rule stays for a run at the history clock.

`run.py --self-test` runs [`hooks_selftest.py`](hooks_selftest.py) and the shared run's test.
The first pins the bounds, the reference intervals, the layout swing, the clock labels and the product clock as the default.
It runs each ordering check on a clean synthetic log, which it must apply to and pass, and on a defective one, which it must report by its hook's words; H-DISC's also on a log it must leave undecided.
It checks every plant's and testbench addition's anchors against the checkout, the held push's eligibility, the findings by hook, a fit under the layout swing, the superseded rule, the aging window and the composed rows' full buckets.
It runs `run.main` on every plant with no plant applied, its group's other paths over their bounds, and each must print `ESCAPED` and exit 1; with the plant's own finding, each must be caught and exit 0.
It pins every field of the held push's row that a verdict, a count or a table reads, whether the push was sent or not; every rule of each hook's summary, its narrow count at a slack of the layout swing and one cycle below it; the ALL push's rows both ways; and that no path's verdict and no `LATE` finding reads the amended column.
It runs the build's own steps with nothing compiled ([`recorded_build.py`](recorded_build.py)), and holds that both links and both exports take the flash map.
The image's linker must refuse the same command without it.
[`coverage_selftest.py`](coverage_selftest.py) holds what a run owes ([What a run owes](#what-a-run-owes)), which logs `--regrade` takes, which late paths may be recorded, and that a wait that timed out is named.
It runs `run.main` on logs that show nothing, on too few logs and on none, and each must exit 1.
[`groups_selftest.py`](groups_selftest.py) holds that every row of this harness states the response it ends at, that each face arm gets the CPU budget harness's groups made for it, that a group runs with its own flash times, and that a window in a save counts as under the composed load.
[`service_selftest.py`](service_selftest.py) holds that a hook's worst path is the one with the longest service, alone and under load, with W taken off only where the path's time contains it. It also holds that a path with an unnamed W stops the run, and the whole text of a summary cell.
[`selftest_evidence.py`](selftest_evidence.py) holds that the self-test itself was whole.
Each of the two suites has a list of the names it must judge: [`hooks_selftest_names.txt`](hooks_selftest_names.txt) and [`shared_steps_test_names.txt`](../ctrl_service_budget/shared_steps_test_names.txt), one name a line, sorted.
`run.py --self-test` exits 1 and says which name is missing, in no list, judged twice or failed.
With `--evidence FILE` that file says that both suites are complete only when no name is wrong.
The docs job empties the file first and asks for its last line, so a self-test that never started fails too.
A new check, mutant or defect of `shared_steps.hpp` needs its name in the list.
Then it replaces each rule in turn, and a named check must fail:

| Mutant | Caught by |
|---|---|
| bound: a stale T_svc of 10 ms | bounds pinned |
| bound: SRP graded against its earlier 18 ms ceiling | an SRP path is held to T_svc |
| bound: the ceiling alone | bounds pinned |
| bound: the normative wait is not added | the exact bound fits and W adds |
| bound: the margin is taken from a timeout of zero | the exact bound fits and W adds |
| map: the counter push is a notification | the hooks map |
| map: no composed row of this harness is loaded | the hooks map |
| label: the Milan clock labelled the product's (the earlier rule) | the clock labels |
| label: the Milan clock the default (the earlier rule) | the clock labels |
| split: the counter change is no pad | own lines are split off |
| H-ADP: the grandmaster is not checked | H-ADP ordering |
| H-DISC: the sink's PROBE_TX_COMMAND is never recognised | H-DISC ordering |
| H-DISC: the window never ends (the earlier rule ended it at the next tagged record) | H-DISC ordering |
| H-DISC: a window shorter than the sink's TMR_DELAY decides (the earlier rule) | H-DISC ordering |
| H-ACMP: no response is matched to its command | H-ACMP ordering |
| H-AECP: no face commit is recognised | H-AECP ordering |
| H-NOTIFY: the notification is not found | H-NOTIFY ordering |
| H-COUNTERS: spacing of 0.1 s accepted | H-COUNTERS spacing |
| H-COUNTERS: the held push from its change | the held push |
| H-MAAP: no allocation report is recognised | H-MAAP ordering |
| H-MAAP: every AAF_CTRL store is a report (earlier rule) | H-MAAP ordering |
| H-SRP: the ADOPTED bit is never seen set | H-SRP ordering |
| plants: a plant edits nothing | the plants apply |
| supersede: the table names another group | a refusal is superseded only by its own path |
| supersede: the table names a second path | a refusal is superseded only by its own path |
| supersede: a row of another path supersedes a refusal | a refusal is superseded only by its own path |
| supersede: every refusal is superseded | a refusal is superseded only by its own path |
| aging: the window opens before the arm (the earlier rule) | the aging window opens after the arm |
| aging: the sink still waits for its PROBE_TX_RESPONSE (the earlier rule) | the aging window opens after the arm |
| aging: both sinks bound before either is answered (the earlier rule) | the aging window opens after the arm |
| buckets: the window opens right after the registrations (the earlier rule) | a composed row opens on full buckets |
| findings: a path over its bound is not a finding | findings by hook |
| narrow: the layout swing is not applied | a fit under the layout swing is a finding |
| narrow: the slack counted at the 50 MHz CPU (the earlier clock) | a fit under the layout swing is a finding |
| plant: any finding of the hook catches it (the earlier rule) | a plant is caught only by its own finding |
| plant: any finding of its kind catches it | a plant is caught only by its own finding |
| plant: a path that only starts with its own catches it | a plant is caught only by its own finding |
| plant: a late plant names no path | a plant is caught only by its own finding |
| plant: every run is caught | a plant is caught only by its own finding |
| plant: an escape exits 0 | a plant is caught only by its own finding |
| held: W added to its bound | the held push's grade |
| held: the exact bound misses | the held push's grade |
| held: the verdict is relaxed by 1 ms | the held push's grade |
| held: its row reports no time | the held push's grade |
| held: its row reports a millisecond more | the held push's grade |
| held: W is not recorded | the held push's grade |
| held: its cycles round down | the held push's grade |
| held: its cycles are the bus's | the held push's grade |
| held: its margin omits W | the held push's grade |
| held: its margin is rounded to the millisecond | the held push's grade |
| held: its timeout is the notification family's | the held push's grade |
| held: it counts as under the composed load | the held push's grade |
| held: it counts as never served | the held push's grade |
| held: it is H-NOTIFY's | the held push's grade |
| held: it names another probe | the held push's grade |
| held missing: silently accepted | a held push never sent |
| held missing: it fits | a held push never sent |
| held missing: it counts as served | a held push never sent |
| held missing: its finding by name is dropped | a held push never sent |
| held missing: its timeout is the notification family's | a held push never sent |
| held missing: it records CPU cycles | a held push never sent |
| held missing: it records a W | a held push never sent |
| held missing: it records a margin | a held push never sent |
| held missing: it is another group's | a held push never sent |
| held missing: it is another path's | a held push never sent |
| held missing: it is another interface's | a held push never sent |
| held missing: it is another family's | a held push never sent |
| summary: the fastest path is the worst | the worst path and the counts |
| summary: W is left in the service | the worst path and the counts |
| summary: a path never served is not worst first | the worst path and the counts |
| summary: alone and under load are not apart | the worst path and the counts |
| summary: alone and under load are swapped | the worst path and the counts |
| summary: another hook's paths are its own | the worst path and the counts |
| summary: a miss counts as a narrow fit | the worst path and the counts |
| summary: no narrow fit is counted | the worst path and the counts |
| summary: a fit by the swing itself is narrow | the worst path and the counts |
| summary: a fit one cycle under the swing is not narrow | the worst path and the counts |
| summary: no miss is counted | the worst path and the counts |
| summary: the path count is every hook's | the worst path and the counts |
| summary: the applied count is dropped | the worst path and the counts |
| summary: the undecided count is dropped | the worst path and the counts |
| summary: the ordering findings are dropped | the worst path and the counts |
| summary: the obligation is dropped | the worst path and the counts |
| summary: the clauses are dropped | the worst path and the counts |
| ALL: the push ends at its first descriptor | the ALL push both ways |
| ALL: no descriptor has a row | the ALL push both ways |
| ALL: a descriptor's row ends at the whole push | the ALL push both ways |
| ALL: a descriptor's row opens after the change | the ALL push both ways |
| amended: SRP keeps its ceiling | the amended column grades nothing |
| amended: the ceiling at two interfaces is 20 ms | the amended column grades nothing |
| amended: every counter push is queued | the amended column grades nothing |
| amended: W is left off | the amended column grades nothing |
| amended: the column grades a path | the amended column grades nothing |
| amended: a finding reads the column | the amended column grades nothing |
| amended: the table does not say which bounds graded | the amended column grades nothing |
| amended: the column repeats the bound | the amended column grades nothing |
| build: the image linked without the flash map | every link and export takes the flash map |
| build: the SoC exported without the flash map | every link and export takes the flash map |
| groups: a row's response stated in unknown words | every own row states its response |
| groups: the answering arm made for the image as linked | the face arm chooses the budget harness's variant |
| groups: the flash times left out of the run | each group runs with its own flash times |
| groups: a window in a save counts as alone | a window in a save is under the composed load |
| coverage: hooks-order-acmp owes nothing (the earlier rule) | hooks-order-acmp owes every answer and a comparison |
| coverage: a missing ACMP answer is not reported | hooks-order-acmp owes every answer and a comparison |
| coverage: an interface that compared nothing is not reported | hooks-order-acmp owes every answer and a comparison |
| coverage: an answer on another interface counts | hooks-order-acmp owes every answer and a comparison |
| coverage: an answer of another type counts (the earlier rule) | hooks-order-acmp owes every answer and a comparison |
| coverage: an ordering group whose check applied to nothing passes | hooks-order-acmp owes every answer and a comparison |
| coverage: a run of every group owes nothing (the earlier rule) | a run of every group covers every hook |
| coverage: a hook with no path is not reported | a run of every group covers every hook |
| coverage: an ordering check never applied is not reported | a run of every group covers every hook |
| coverage: the answering arm owes no H-COUNTERS either | a run of every group covers every hook |
| coverage: the idle arm owes H-COUNTERS | a run of every group covers every hook |
| logs: a run with none or too few is graded (the earlier rule) | every selected group has a log |
| logs: a run of no group is graded | every selected group has a log |
| logs: a run with too few is graded | every selected group has a log |
| regrade: a log of another model is taken (the earlier rule) | a regrade takes only logs of its build |
| regrade: a log of another script is taken | a regrade takes only logs of its build |
| regrade: a log of other flash times is taken | a regrade takes only logs of its build |
| regrade: a log copied over its own is taken (the earlier rule) | a regrade takes only logs of its build |
| regrade: a record is written before its log | a regrade takes only logs of its build |
| regrade: every log is taken | a regrade takes only logs of its build |
| record: every late path may be recorded (the earlier rule) | only backlog-owed may be recorded late |
| record: a late path of backlog-owed passes unrecorded | only backlog-owed may be recorded late |
| record: a late path of backlog-owed cannot be recorded | only backlog-owed may be recorded late |
| waits: a wait that timed out is dropped (the earlier rule) | a wait that timed out is named |
| evidence: any end of the self-test counts (the earlier rule) | the self-test names all it owes |
| evidence: a lost name passes | the self-test names all it owes |
| evidence: a name in no list passes | the self-test names all it owes |
| evidence: a name judged twice passes | the self-test names all it owes |
| evidence: a failed name passes | the self-test names all it owes |
| evidence: the step asks for the exit alone (the earlier rule) | the docs step takes no self-test that did not complete |
| service: W is taken off a held push too (the earlier rule) | the longest service is the worst path |
| service: W is taken off an owed MRPDU too (the earlier rule) | the longest service is the worst path |
| service: W is left in a path that contains it | the longest service is the worst path |
| service: W is taken off twice | the longest service is the worst path |
| service: under load W is taken off every path (the earlier rule) | the longest service is the worst path |
| service: a JoinTime path is named as one without its W | the longest service is the worst path |
| service: the owed MRPDUs get another name | the longest service is the worst path |
| service: an unnamed W is taken off (the earlier rule) | a path with an unnamed wait stops the run |
| cell: the wait is left out | a summary cell says the time, the wait and the interval |
| cell: the margin and the interval change places | a summary cell says the time, the wait and the interval |

A mutant whose name ends in a bracket saying "earlier" restores a rule, or the clock, this harness had before its check, so that check is the test that fails on it.

## Results

The four runs are at the product clock, the CPU at 100 MHz on `sys` and the bus at 100 MHz, all at `2fc660e5`. Each had its own build. Its groups shared two simulations at 1x1 and one at 8x8 ([One run for all groups](#one-run-for-all-groups)).
A later change of the control firmware needs its own run.
Every verdict here is against the 20 ms bound; an owed MRPDU's is 52 ms and the two JoinTime paths' is 220 ms ([The hooks](#the-hooks)). The two wider bounds of [FR_NFR.md 3.4.1](../../../docs/reference/FR_NFR.md#341-control-service-budget-and-normative-timing) are not applied, and they would change no verdict here: the only services over 20 ms are over 60 ms ([Findings](#findings)).
No run refused a path, so every path of every hook has a figure. All four runs exit 0 with `--record-findings`.
Every path over its bound is a `LATE` finding, listed in the run's `table.md`.

| Point | Arm | Groups | Paths | Refusals | Ordering findings | `NARROW` | `LATE` |
|---|---|---:|---:|---:|---:|---:|---:|
| 1x1 | idle | 132 | 1007 | 0 | 0 | 0 | 7 |
| 1x1 | answering | 135 | 1036 | 0 | 0 | 0 | 7 |
| 8x8 | idle | 118 | 1073 | 0 | 0 | 0 | 7 |
| 8x8 | answering | 121 | 1124 | 0 | 0 | 0 | 7 |

Each hook's longest service, alone and under the composed load, in ms against 20, and bold is over the bound. A normative wait is taken off where the path's time contains it ([Grading](#grading)). `srp.register_tx` and `srp.domain` are not in H-SRP's figures, because their service alone is not known.

1x1:

| Hook | Alone, idle | Alone, answering | Under load, idle | Under load, answering |
|---|---:|---:|---:|---:|
| H-ADP | 1.56 | 1.56 | 4.95 | 4.82 |
| H-DISC | 0.25 | 0.27 | 4.28 | 4.23 |
| H-ACMP | 2.74 | 3.00 | **64.28** | **63.98** |
| H-AECP | 5.28 | 5.28 | **61.82** | **61.89** |
| H-NOTIFY | 3.28 | 3.41 | 4.04 | 4.04 |
| H-COUNTERS | - | 6.98 | - | 5.24 |
| H-MAAP | 2.39 | 2.31 | 4.99 | 4.86 |
| H-SRP | 9.32 | 9.21 | 10.40 | 10.56 |

8x8:

| Hook | Alone, idle | Alone, answering | Under load, idle | Under load, answering |
|---|---:|---:|---:|---:|
| H-ADP | 3.05 | 3.27 | 7.30 | 7.12 |
| H-DISC | 0.45 | 0.42 | 6.10 | 5.93 |
| H-ACMP | 5.70 | 5.05 | **66.37** | **66.05** |
| H-AECP | 5.38 | 5.38 | **62.35** | **62.39** |
| H-NOTIFY | 2.83 | 2.95 | 3.71 | 3.71 |
| H-COUNTERS | - | 12.52 | - | 5.82 |
| H-MAAP | 3.59 | 3.34 | 7.13 | 6.21 |
| H-SRP | 11.70 | 11.70 | 13.51 | 13.11 |

The paths over their bound of each hook's paths, and its ordering check: the instances it applied to, those it left undecided in brackets, and its findings.

| Hook | 1x1 idle | 1x1 answering | 8x8 idle | 8x8 answering | Ordering, 1x1 idle / answering | Ordering, 8x8 idle / answering |
|---|---:|---:|---:|---:|---|---|
| H-ADP | 0 of 176 | 0 of 178 | 0 of 190 | 0 of 192 | 2 (0), 0 / 2 (0), 0 | 4 (0), 0 / 4 (0), 0 |
| H-DISC | 0 of 80 | 0 of 80 | 0 of 85 | 0 of 85 | 1 (0), 0 / 1 (0), 0 | 1 (1), 0 / 1 (1), 0 |
| H-ACMP | 6 of 181 | 6 of 183 | 6 of 192 | 6 of 194 | 6813 (0), 0 / 6824 (0), 0 | 6057 (0), 0 / 6068 (0), 0 |
| H-AECP | 1 of 192 | 1 of 198 | 1 of 205 | 1 of 215 | 7 (0), 0 / 7 (0), 0 | 14 (0), 0 / 14 (0), 0 |
| H-NOTIFY | 0 of 13 | 0 of 19 | 0 of 21 | 0 of 31 | 13 (0), 0 / 19 (0), 0 | 21 (0), 0 / 31 (0), 0 |
| H-COUNTERS | - | 0 of 9 | - | 0 of 23 | not applied / 16 (0), 0 | not applied / 32 (0), 0 |
| H-MAAP | 0 of 165 | 0 of 167 | 0 of 169 | 0 of 171 | 249 (0), 0 / 254 (0), 0 | 230 (0), 0 / 235 (0), 0 |
| H-SRP | 0 of 200 | 0 of 202 | 0 of 211 | 0 of 213 | 1 (0), 0 / 1 (0), 0 | 2 (0), 0 / 2 (0), 0 |

H-COUNTERS' paths on the answering arm, in ms against 20:

| Path | 1x1 | 8x8 |
|---|---:|---:|
| `counters.first`, a change of STREAM_INPUT 0 | 0.69 | 1.15 |
| `counters.all`, ALL, as one path | 2.16 | 12.52 |
| `counters.held`, the held push, from its eligibility | 6.98 | 7.08 |
| `counters.loaded`, under the composed load | 5.24 | 5.82 |

The firmware waits 1007 ms from the first notice's departure, so the held push is committed about 7 ms after its second is up ([`aecp.h`](../../../sw/firmware/ctrl/aecp/aecp.h), `AECP_COUNTERS_WAIT_MS`).
Before that it was held for 899 ms after its change, its W, at both points.

**The plants.** All 16, at 1x1 and the product clock: the two of H-COUNTERS at `2fc660e5`, the others at `a3d24fdf`. Each was a build and a run of its own and was caught by its own words, a late plant on the path it delays, exit 0.

| Plant | Its first finding |
|---|---|
| `adp-late` | `LATE H-ADP: control.discover.if0: 32.454 ms against its bound 20 ms` |
| `adp-order` | `ORDER H-ADP`: an ENTITY_AVAILABLE on interface 0 carries grandmaster `0000000000000000`, not the one in force |
| `disc-late` | `LATE H-DISC: hooks-late-disc.entity_departing.if0: 42.513 ms against its bound 20 ms` |
| `disc-order` | `ORDER H-DISC`: after the ENTITY_DEPARTING and the ENTITY_AVAILABLE on interface 0 the sink never probed its talker. Its run also refuses `acmp.entity_departing.if0` (missing `tmr:1`) |
| `acmp-late` | `LATE H-ACMP: hooks-late-acmp.get_rx_state.if0: 32.519 ms against its bound 20 ms` |
| `acmp-order` | `ORDER H-ACMP`: on interface 0 the command `0x7401`, received after `0x7400`, was answered first |
| `aecp-late` | `LATE H-AECP: hooks-late-aecp.read_descriptor.if0: 32.552 ms against its bound 20 ms` |
| `aecp-order` | `ORDER H-AECP`: `aecp.lock_entity.if0`'s response precedes any face commit since its receive commit |
| `notify-late` | `LATE H-NOTIFY: hooks-late-notify.set_name.if0: 34.041 ms against its bound 20 ms` |
| `notify-order` | `ORDER H-NOTIFY`: `aecp_fanout.set_name.if0`, a notification precedes its response |
| `counters-late` | `LATE H-COUNTERS: counters.first.if0: 32.048 ms against its bound 20 ms` |
| `counters-order` | `ORDER H-COUNTERS`: descriptor `0x0005 0` to one recipient on interface 0, pushes leave the mailbox 101.254 ms apart, under 1000 ms |
| `maap-late` | `LATE H-MAAP: hooks-late-maap.defend.if0: 32.511 ms against its bound 20 ms` |
| `maap-order` | `ORDER H-MAAP`: the allocation report follows no DA_GATE publication |
| `srp-late` | `LATE H-SRP: hooks-late-srp.listener_ready.if0: 32.788 ms against its bound 20 ms` |
| `srp-order` | `ORDER H-SRP`: the MRPDU committed on interface 0 after the Domain record precedes its SR_DOMAIN publication |

## Findings

At the product clock every hook is within its 20 ms bound at both points and on both arms, alone and under the composed load, with one exception that the test itself makes.
Before the firmware cuts most hooks missed under that load ([History](#history)).

- **The one exception, `backlog-owed`.** Seven of its rows are over 20 ms in each run, 62 to 66 ms: six of H-ACMP's and one of H-AECP's. The group fills the ACMP transmit ring and holds the egress for 60 ms while the load arrives, so no row that waits for the egress can be faster. The time behind the hold is 2 to 6 ms. [FR_NFR.md 3.4.1](../../../docs/reference/FR_NFR.md#341-control-service-budget-and-normative-timing) counts the wait for a full ring in the budget, so these rows stay `LATE`; every command is still answered inside its 200 ms (ACMP) and 240 ms (AECP).
- **Waits that timed out.** At 8x8 on the idle arm eleven SRP groups went on after 10 to 14 waits for a quiet CPU had timed out in each: `srp-bound` and the ten `srp-register` groups. On the answering arm none of them did. So their paths met a CPU that was still busy: `srp.register_burst.t2.r0.if0` takes 7.13 ms on the idle arm and 1.91 ms on the answering one. Every path of these groups is within its bound.
  Two more waits time out, both after their group's last path has ended, so no figure depends on them. `hooks-late-disc`, in all four runs, waits 400 ms for the bound sink's timer to be armed; an ENTITY_DEPARTING cancels that timer, and the cancel is the path's end. `aecp-reboot`, which only the answering arm has, ends with a wait for a quiet CPU; the accepted REBOOT before it has stopped the service loop.
- **No refusal, no ordering finding, and no path within its bound by less than the layout swing.** Every ordering check applied on every arm that can apply it. At 8x8 H-DISC's leaves one instance undecided on each arm ([Grading](#grading)).

What each hook's worst path is, without `backlog-owed`. A margin is the hook's reference interval less W and the path, arithmetic and no verdict ([Grading](#grading)):

| Hook | Point | Alone | Margin | Under load | Margin |
|---|---|---|---|---|---|
| H-ADP | 1x1 | 1.56, `save-flight.held.adp.if0` | 1998 of 2000 | 4.95, `backlog-adp@blank-1.service.adp.last.if0` | 1995 of 2000 |
| H-ADP | 8x8 | 3.27, `save-starved.held.adp.if1` | 1997 of 2000 | 7.30, `backlog-adp@blank-aged2-7.service.adp.last.if0` | 1993 of 2000 |
| H-DISC | 1x1 | 0.27, `acmp.tmr_no_adp.if0` | 200 of 200 | 4.28, `backlog-adp@blank-aged2-7.adp_available.if0` | 196 of 200 |
| H-DISC | 8x8 | 0.45, `hooks-disc-aging.tmr_no_adp.if1` | 200 of 200 | 6.10, `backlog-adp@blank-aged2-7.adp_available.if0` | 194 of 200 |
| H-ACMP | 1x1 | 3.00, `save-held.held.acmp.if0` | 197 of 200 | 4.96, `backlog-adp@blank-1.service.acmp.last.if0` | 195 of 200 |
| H-ACMP | 8x8 | 5.70, `acmp.register_burst.t1.if0` | 194 of 200 | 7.43, `backlog-adp@verify-aged2-6.service.acmp.last.if0` | 193 of 200 |
| H-AECP | 1x1 | 5.28, `aecp.held.read_descriptor.if0` | 235 of 240 | 4.22, `hooks-load-notify.service.aecp.last.if0` | 236 of 240 |
| H-AECP | 8x8 | 5.38, `aecp.held.read_descriptor.if0` | 235 of 240 | 4.89, `backlog.service.aecp.last.if1` | 235 of 240 |
| H-NOTIFY | 1x1 | 3.41, `aecp_fanout.remove_audio_mappings_output.if0` | 237 of 240 | 4.04, `hooks-load-notify.set_name.if0` | 236 of 240 |
| H-NOTIFY | 8x8 | 2.95, `aecp_fanout.remove_audio_mappings_output.if1` | 237 of 240 | 3.71, `hooks-load-notify.set_name.if0` | 236 of 240 |
| H-COUNTERS | 1x1 | 6.98 after W 899, `counters.held.if0` | 94 of 1000 | 5.24, `counters.loaded.if0` | 995 of 1000 |
| H-COUNTERS | 8x8 | 12.52, `counters.all.if0` | 987 of 1000 | 5.82, `counters.loaded.if0` | 994 of 1000 |
| H-MAAP | 1x1 | 2.39, `save-flight.held.maap.if0` | 498 of 500 | 4.99, `backlog-adp@blank-1.service.maap.last.if0` | 495 of 500 |
| H-MAAP | 8x8 | 3.59, `save-held.held.maap.if1` | 496 of 500 | 7.13, `backlog-adp@verify-aged2-5.service.maap.last.if0` | 493 of 500 |
| H-SRP | 1x1 | 9.32, `save-starved.held.srp.if0` | 171 of 180 | 10.56, `backlog-adp@program-aged2-4.service.srp.last.if0` | 169 of 180 |
| H-SRP | 8x8 | 11.70, `save-starved.held.srp.if1` | 168 of 180 | 13.51, `backlog-adp@program-aged2-3.service.srp.last.if1` | 166 of 180 |

## History

### Before the firmware cuts, 100 MHz

These are the runs at `d5add6f9`, before the firmware cuts of #810 and the priority tiers of #894. SRP was held to 18 ms then. They are not re-measured.

1x1, CPU 100 MHz on `sys`, ms; bold is over its bound:

| Hook | Bound | Alone, idle | Alone, answering | Under load, idle | Under load, answering |
|---|---:|---:|---:|---:|---:|
| H-ADP | 20 | 0.63 | 0.63 | **29.40** | **21.26** |
| H-DISC | 20 | 8.40 | 0.81 | **24.78** | 14.03 |
| H-ACMP | 20 | 8.16 | 0.87 | **never served** | **never served** |
| H-AECP | 20 | 1.89 | 1.88 | **159.48** | **85.82** |
| H-NOTIFY | 20 | 3.78 | 3.78 | **59.38** | **59.38** |
| H-COUNTERS | 20 | - | **27.58** | - | **20.76** |
| H-MAAP | 20 | 1.01 | 1.01 | **29.43** | **21.25** |
| H-SRP | 18 | 1.81 | 1.81 | **never served** | **68.05** |

8x8, CPU 100 MHz on `sys`, ms; bold is over its bound:

| Hook | Bound | Alone, idle | Alone, answering | Under load, idle | Under load, answering |
|---|---:|---:|---:|---:|---:|
| H-ADP | 20 | 3.37 | 3.37 | **44.15** | **31.50** |
| H-DISC | 20 | 15.93 | 1.34 | **37.32** | **21.79** |
| H-ACMP | 20 | 15.99 | 1.64 | **never served** | **never served** |
| H-AECP | 20 | 2.40 | 2.40 | **205.20** | **102.26** |
| H-NOTIFY | 20 | 6.85 | 6.85 | **84.07** | **84.07** |
| H-COUNTERS | 20 | - | **218.71** | - | **36.62** |
| H-MAAP | 20 | 1.76 | 1.76 | **44.19** | **31.48** |
| H-SRP | 18 | 4.04 | 4.04 | **never served** | **102.31** |

### The 50 MHz clock

Before the owner's decision of 2026-10-30 the product's split CPU clock was the Milan clock, 50 MHz, and this harness graded there. These are its last runs at that clock, at `3c514839`, the four combinations regraded at that head.
They are history, not the product's figures, and are not re-measured: `--cpu-clock milan` gives them again.
That head had neither the layout swing nor H-DISC's undecided rule. None of these runs had an ordering finding or a refusal.

1x1, CPU 50 MHz on the Milan clock, ms; bold is over its bound:

| Hook | Bound | Alone, idle | Alone, answering | Under load, idle | Under load, answering |
|---|---:|---:|---:|---:|---:|
| H-ADP | 20 | 1.11 | 1.11 | **51.38** | **34.33** |
| H-DISC | 20 | 8.83 | 1.14 | **43.82** | **22.60** |
| H-ACMP | 20 | 12.52 | 1.23 | **never served** | **never served** |
| H-AECP | 20 | 3.10 | 3.10 | **255.51** | **106.87** |
| H-NOTIFY | 20 | 6.37 | 6.37 | **94.72** | **94.72** |
| H-COUNTERS | 20 | - | **46.80** | - | **33.52** |
| H-MAAP | 20 | 1.24 | 1.24 | **51.42** | **34.32** |
| H-SRP | 18 | 3.22 | 3.22 | **never served** | **115.55** |

8x8, CPU 50 MHz on the Milan clock, ms; bold is over its bound:

| Hook | Bound | Alone, idle | Alone, answering | Under load, idle | Under load, answering |
|---|---:|---:|---:|---:|---:|
| H-ADP | 20 | 5.21 | 5.21 | **64.47** | **54.31** |
| H-DISC | 20 | **24.15** | 2.01 | **53.85** | **34.21** |
| H-ACMP | 20 | 19.06 | 2.83 | **never served** | **never served** |
| H-AECP | 20 | 4.35 | 4.35 | **315.06** | **151.79** |
| H-NOTIFY | 20 | 11.88 | 11.88 | **138.87** | **138.87** |
| H-COUNTERS | 20 | - | **371.62** | - | **52.49** |
| H-MAAP | 20 | 2.44 | 2.44 | **59.34** | **54.29** |
| H-SRP | 18 | 6.53 | 6.53 | **never served** | **180.70** |

## Limits

- Every start and end is inside the simulation ([Grading](#grading)). Ingress, egress, the cable and the network are not measured, so no figure here proves a time on a cable. ACMP's wire round trip and MAAP's egress are lane S8's.
- The idle arm's face block never answers a window, as on the split SoC without the datapath. So after a bind AECP retries its change notices, first after 1 ms and then at twice the wait each time, up to 8 ms (`AECP_RETRY_MAX_MS`), and the figures after a bind include those retries. On the answering arm the face block answers.
- The answering arm answers CTR and GSI only, with the values above, at the contract's slowest. It is a test arm, not the datapath; the placement switch (S6) connects the real one.
- One phase is measured per probe; the CPU budget harness's pass bound covers any phase under the same passes.
- The filter checks of the hook rows (tagged frames, wrong destinations, wrong subtypes, FILTER_MISMATCH) are lane FC's, in the mailbox suite (`tb/verilator/mbx`), and are not repeated here.
- Not every required check of the hook rows is run: SHUTDOWN (the platform never disables ADP), every Table 5.54 cell, received validities of 10 and 31, reset and timer wrap, CPU stalls, both bus adapters, flash erase and program waits (zero but in the `save-bind` groups, as in the CPU budget harness), lock expiry and the Identify spacing are not.
- The firmware polls (`CTRL_MBX_WFI` undefined), as the platform is linked.
- The ALL push is measured alone, as one path and per descriptor. Under the composed load only the one-descriptor push is measured.
- Every path is held to 20 ms plus its wait. The wider bounds of [FR_NFR.md 3.4.1](../../../docs/reference/FR_NFR.md#341-control-service-budget-and-normative-timing), for queued notices and for the last record of a burst under the composed load, are not applied, so a `LATE` finding alone does not say that the requirement is missed.
- The plants run at 1x1 and the product clock only.
- The groups `save`, `save-second` and the twelve `save-bind` ones have no hook's path. They time how soon a change is stored, which the CPU budget harness grades and this one does not; here a log the grader cannot read is still a refusal, and the ordering checks apply.
- The retried change notice's row, graded from its port's answer against 20 ms ([the ruling of 2026-11-04](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6630265194)), is not measured here, as neither arm switches from unanswered to answering. The CPU budget harness measures it (`notice-retried-<k>`, [its README](../ctrl_service_budget/README.md)).
- The figures in [History](#history) are not re-measured at this head.
