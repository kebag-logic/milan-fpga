# Split CPU service budget

This harness measures the Mark II split firmware's service paths on the split placement's core.
That is the shipping VexiiRiscv with the split CPU's instruction cache ([#665 S2c](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6421463860)), or without it (`--fetch-l1 none`), the cacheless core S2 measured.
Its contract is the [S2 assignment](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6409745905) on #665, which re-opens [#397](https://github.com/kebag-logic/milan-fpga/issues/397).
The image is `ctrl_srp_image.py --with-aecp --layout split`, linked unmodified.
Every figure is a measured clock count, never an estimate, at the CPU clock its table names.
That is the product's split CPU clock: the CPU runs on the bus clock, `sys`, 100 MHz, since the owner's decision of 2026-10-30 ([decision](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6514866239)), and a CPU anywhere else, the Milan clock among them, is refused ([Run and reproduce](#run-and-reproduce)).
The figures in [Results](#results) and [The instruction cache](#the-instruction-cache) were measured before it, with the CPU on the Milan clock at 50 MHz and the bus at 100 MHz; they are history.
Each is graded against its budget and its ceiling in [FR_NFR.md 3.4.1](../../../docs/reference/FR_NFR.md#341-control-service-budget-and-normative-timing).
A path's budget is min(T_svc, its family's ceiling), with T_svc = 20 ms, which the owner approved on 2026-10-29 ([decision](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6495692075)).
[Results](#results) and [The instruction cache](#the-instruction-cache) record S2's and S2c's runs, which were graded against the 10 ms then proposed.
[Split placement control memory, section 13](../../../docs/design/SPLIT_CONTROL_MEMORY.md#the-split-cpu-on-sys-at-100-mhz) has the composed rows and the passes at the approved budget with the CPU on `sys` at 100 MHz, and before them at the earlier clocks.

## Contents

- **[Run and reproduce](#run-and-reproduce)** -- Prerequisites, the two points, the CPU clock and its refusal of any other, the per-pass share, the labelled arms, the controls, reuse and the regrade.
- **[The test SoC](#the-test-soc)** -- What is the shipping CPU and memory, what is test-only, and where each device sits.
- **[Markers and grading](#markers-and-grading)** -- The start and end of each path, the clock conversion, the pass bound, the defined load, its service and the verdicts.
- **[Results](#results)** -- Per access, per pass, every response path, the fan-outs, the backlog rows and the load's service.
- **[Findings](#findings)** -- The decision input for D4, D5 and D3, and the defects the measurement exposed.
- **[The instruction cache](#the-instruction-cache)** -- The split CPU's fetch L1: the size sweep at both points, the hybrid-XIP arm, its block RAM and logic, and the T_svc gap it leaves.
- **[Controls and self-test](#controls-and-self-test)** -- The planted over-budget paths, the region-decode control and the grader mutants.
- **[Limits](#limits)** -- What is not measured, and why.

## Run and reproduce

Use the [capture prerequisites](../nvm_capture_cpu/README.md#run): the product LiteX tree, the pinned RV32 SDK and Verilator.
The CPU netlist is generated offline from the pinned generator; set `COURSIER_MODE=offline` and `SBT_OPTS=-Dsbt.offline=true`.
The build needs four submodules, and stops when one is missing: `git submodule update --init protocol-processor gptp-processor third_party/lwSRP third_party/tsn-c-stack`.
Keep build directories outside the checkout.
The portable self-test needs Python and PyYAML only:

```sh
python3 -B tb/verilator/ctrl_service_budget/run.py --self-test
```

Each point builds the runtime, the image, the SoC and the native model, then runs every group:

```sh
python3 -B tb/verilator/ctrl_service_budget/run.py --point 1x1 \
  --build-dir /tmp/budget-1x1 --record-budget-findings --record-share-findings
python3 -B tb/verilator/ctrl_service_budget/run.py --point 8x8 \
  --build-dir /tmp/budget-8x8 --record-budget-findings --record-share-findings
```

`1x1` is `endstation_ax7101_1x1_tdm8` with one AVB interface.
`8x8` is `endstation_ax7101_8x8` with two.
`8x8-1if` is the 8x8 shape at one interface (#894), the image the 8x8 owner's decision gates; it states one interface's costs, 1x1/1if's, so a run there reports each cost the shape takes past them. `8x8` is the size fixture's ledgered point in the planner, `8x8-two-interfaces`, which may plan 60.5 RAMB36 (`ctrl_memory.LEDGERED`, its measured tiles since the map edits' commit, by [#923's ruling of 2026-11-16](https://github.com/kebag-logic/milan-fpga/issues/923#issuecomment-6906679024): 60.0 on the composed flip train, 60.5 with the largest legal record's cut; 59.0, its cap, since the tiers' composed image by the fallback of #894's [ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6844175391), item 2) against the 56-RAMB36 budget ([split control memory](../../../docs/design/SPLIT_CONTROL_MEMORY.md#5-fit), section 5).
So at `8x8`, and only there, `build.py` names that point for the image (`ctrl_srp_image.py --ledgered-point`) and for the SoC's firmware memory plan (`LEDGERED_POINTS`, `split_soc.ledgered_plan`), in place of the entry the product build names by the image's symbols (`ctrl_memory.own_point`, #923).
The planner refuses the override on any other image, and the product SoC build names none.

**The commit acknowledgement is at the contract's bound.**
The image's AECP owner publishes its settings through contract 2.3's face block, and commits each interface's block before AECP opens (`aecp_face_open`, called by `ctrl_app_open_aecp`).
`milan_soc.CtrlMailbox` holds every input from the datapath idle, the commit acknowledgement among them.
With the acknowledgement held idle here, the first commit is never acknowledged and AECP never opens: the fixture's `main` returns 6 about 125 ms into the boot, the hart parks (`ctrl_split_start.S`), and no group reaches a measurement.
So this SoC differs from `CtrlMailbox` in that input, which it acknowledges at the slowest the contract allows, and in the datapath's change events, idle unless a group pulses one ([The test SoC](#the-test-soc)).
The harness measures a CPU budget, so each commit is measured with the longest wait the contract allows.
The figures in [Results](#results) and [The instruction cache](#the-instruction-cache) were measured before contract 2.3.

**The EDIT window is answered at the contract's bound** ([#923](https://github.com/kebag-logic/milan-fpga/issues/923)).
An ADD or REMOVE_AUDIO_MAPPINGS the image's AECP owner accepts runs its transaction on the face block's `EDIT` window before its map moves (`aecp_face.c`, `edit`), and the restored maps reach it the same way when AECP opens.
This SoC answers every `EDIT` request with the verdict 1 and its tag, `wait_cycles` - 1 bus cycles after it opened, the last cycle `KL_mbx`'s window takes an answer (`split_soc.StimulusMailbox.slowest_edit`), so each edit's record is measured with the longest wait the contract allows for each of its beats.
The other windows stay idle.

Without `--record-budget-findings` a path over its budget fails the run.
With it, the misses are recorded and the run still fails on any probe that was not measured.

**The CPU clock.**
The CPU runs in the split placement's clock domain, `sys`, the bus clock: the point's `sys_clk_hz`, 100 MHz (`milan_soc.CTRL_CPU_CD`; #665, owner decision 2026-10-30).
`split_soc.build` names that domain to `MilanSoC` as `ctrl_cpu_cd`, so the CPU is built with no clock of its own and no crossing, and its clock is `MilanSoC.cpu_clk_freq`, never the point's `milan_clk_hz`.
That is the Milan datapath clock, which stays the bare-metal build contract's 50 MHz and clocks nothing in the test SoC.
`build.json` records `cpu_cd`, `cpu_hz` and `sys_hz`, and `milan_hz` beside them.
A build or a reused build whose CPU runs in another domain, the Milan clock among them, or off the bus clock, or which records no domain (a build made before the CPU moved), is refused: `REFUSED the split CPU is not on the bus clock: ...`.
Each `table.md` opens with the clock, `results.json` carries it, and the run prints it first and last: `CLOCK CPU 100 MHz on sys, the product's split CPU clock, bus 100 MHz`.
Every millisecond is CPU time at that clock.
The earlier `--cpu-hz` option, which ran the CPU on its own clock at a labelled frequency, is retired: on the bus clock, another CPU clock would move the bus with it.

**The per-pass share.**
Apart from the rows, every work pass of every group is held to the per-pass share ([`share.py`](share.py), `grade.pass_share`).
An input waits for the pass running when it arrives and is answered in a later pass.
The deepest wait the loop admits is nine passes, THE DRAIN's and THE TRANSMIT's at two interfaces and seven owed frames answered in pass 8 after the room returns, and the share is the smallest bound every input shares over ten, a pass to spare (`ctrl_loop.h`, THE SHARE).
That bound is T_svc, SRP's own since the owner's ruling of 2026-11-06, so the share is 20 / 10 = 2.0 ms: 200,000 CPU cycles at the product's 100 MHz.
A pass that writes nothing to the mailbox is not printed, only the longest of each run of them (`sim_main.cpp`'s `IDLE` line), and the saved-state store's step can be all such a pass does (`ctrl_loop.h`, THE STEP): a run whose longest is over the share is one pass over it, and the `SHARE` line names it.
Without `--record-share-findings` a pass over the share fails the run even when every row fits; `--record-budget-findings` records the rows only.
The table's per-pass share section gives each group's work passes, those over the share and the longest, and the run prints a `SHARE` line for each group with a pass over it.

**A save in a composed window.**
[`save_window.py`](save_window.py)'s groups, named `backlog-adp@<phase>-<k>`, open `backlog-adp`'s window, the heaviest the harness stages, while a save of the saved-state store is in each of its flash phases (#665).
A SET_NAME 1.5 s into the window's 2 s wait for MAAP starts the save, and the bind the window needs after that wait is persisted and joins it: its binding record's 100 ms window (#1009) ends the save's first-dirty window 100 ms after the bind, and the capture, seal and erase, a step a pass (#920), follow the window's set-up.
Each phase starts at a flash event of that save, which the stimulus waits for (`wait flash`): the erase for the blank check, the first page program for the program phase, and the container's last page program, 2 ms after it, for the verify.
The last page is counted from the container's length: at two interfaces the pages once came 2.9 ms apart, so a pause does not show the end of the program phase.
`grade.save_phase` refuses a window that did not open inside its phase of the first save, read off the save's page programs in the log's `FLASHOP` lines alone, since its read-backs run in passes the log gives only as their run's longest: after the erase and before the first page, within 2 ms of a page or before a later one (an aged window's flood paces a page every other aged step, 60 ms apart), or 2 ms or more after the last one.
A save in flight takes a step in every pass that took no input and has room (#920; `nvm_store.c`, `nvm_store_step`), so the blank check and the verify read back 128 bytes in every such pass, about 1 ms each, and their windows open 2 ms into the phase at eight phases 0.125 ms apart; the program phase issues a page in every other pass, so its windows open at eight phases 0.25 ms apart. A window's records then hold the step off but for its age limit, as before.
Each window must commit `backlog-adp`'s defined load, its probe is an instance of `backlog-adp`'s path and its records of the composed rows', and every pass of the group is held to the share.
The composed maximum stays the four backlog rows' (`grade.BACKLOG_ROWS`).
They are among every group a point runs, 24 at each point.

**An aged window.**
A window can open with THE STEP's age above zero: input that leaves no pass empty before it, such as a grandmaster change as every pass starts, holds the step off and its age grows, and a pass that takes nothing is what ends it (`ctrl_loop.h`).
`save_window.aged_window`'s groups, named `backlog-adp@<phase>-aged<age>-<n>`, open the same window in each flash phase with the age at its limit, `CTRL_LOOP_STEP_AGE`, so the next centisecond makes the next pass an aged step's, and one short of it.
After the phase's flash event the stimulus starts the grandmaster flood, waits for two of the store's steps (`wait steps`), which leaves the phase's heavy step next (a blank-check read-back, a page's issue, a verify read-back), then for the age's centiseconds in TICK records (`wait ticks`), then one of eight delays spread evenly across the whole tick, 0.625 to 9.375 ms, and stops the flood as the window opens.
The aged step then lands anywhere in the window's first tick at the limit, or its second one short of it.
[`save_grade.aged_window`](save_grade.py) proves the age off the log: the centiseconds the TICK records posted since the last pass that carried a step, every pass between that one and the window a work pass; a group whose log shows another age is refused, and so is one at the limit with no aged step taking its phase's heavy step in it. A window that drains before its next centisecond, as some do at 1x1, takes that step just after its last record; the grade reports the aged steps among its records and after them apart.
`sim_main.cpp` marks an aged step's pass `aged=1` on its `STEPPASS` line, or beside `step=1` on its `PASS` line where the pass writes to the mailbox, as THE RETRY's round after the step does when it re-arms AECP's timer (`ctrl_loop.h`): its step came before the pass addressed the mailbox.
The table gives each aged window's age, the aged steps among its records (start after the window opened, CPU time, step) and its tightest row with its margin, and the run prints an `AGED` line with the least margin.
They are among every group a point runs, 48 at each point.

**A save under load, and its stated worst case.**
`save-held` and `save-starved` time one save from its change, a SET_NAME of the entity, which marks both its names, to durable.
Through that save's stated worst case and 500 ms more, every receive channel is held at its contract refill rate with its bursts: the composed load's records, admission's records at once, again every as many refill periods, each channel's bursts 0.2 ms after the one before it, so none queues behind another's at the ingress (`save_window.arrivals`).
AECP's first burst comes one refill period after the change, since the SET_NAME takes one of its tokens; the other channels burst at the change, so the SET_NAME's marks fall among their first bursts' records (`save_window.held_arrivals`).
`save-starved` adds a grandmaster change as every pass starts (`sim_main.cpp`'s `flood gm`), an event source the contract coalesces but does not rate, so no pass takes nothing and the store steps only through THE STEP's age limit (`ctrl_loop.h`).
The worst case, `save_window.bound_ms`, is the 1,000 ms first-dirty window, then each of the save's steps at most `CTRL_LOOP_STEP_AGE` + 1 ticks after the one before, and 10 ms: 12,470 ms at 8x8 (382 steps of KLJ3's 13,584-byte container) and 4,070 ms at 1x1 (102 of 3,444).
The container is the stage, `nvm_stage`, less the record header the store's format names, which `save_window.rec_hdr` reads from `ctrl_nvm` (KLJ3's 10 bytes, #823); a save that programs any other count is refused.
`save-second` times a change marked while a save is in flight: under the same flood, with no held channels, a SET_NAME just after a step, then 1,035 ms later and one step on, once the save's capture has started and taken the entity's first name, a SET_NAME of the entity to another value (`save_window.second`).
The capture in flight takes the second name, and the first, a record the capture has taken, waits for the next save, which starts at the first idle step after the save in flight with no window (#920), so the second change is timed from its mark to durable in the save after the first.
Its worst case is the rest of the save in flight, all its steps but the two that started its capture and took that name, then its own save's steps, at the same pace, and 10 ms: 22,870 ms at 8x8 (380 and 382 steps) and 6,070 ms at 1x1 (100 and 102).
`save_grade.save_time` refuses it unless that change came after the first's first-dirty window and before the first save's erase.
[`save_grade.py`](save_grade.py) reads a save's flash steps off the log, `FLASHOP` with its address and bytes, `FLASHPOLL` and a `FLASHRD` line for each run of journal reads, and times it to the read-back that completes its verify.
The journal is the flash map's, `flash_port.json`'s `journal` as `build.py` writes it into `budget_config.hpp`: the split placement's KLJ3 journal, 640 KiB at `0xe40000` (#823). The flash device refuses any write outside it (`flash.hpp`'s `journal()`, "flash write escaped the journal"), and a `FLASHRD` run is a run of reads inside it.
A save not durable within its worst case fails the run, whatever the options record, and the run prints a `SAVE` line for each save it timed.
A held group whose receive channels did not commit every record its load offered is refused, and each channel's longest record is its row, from its receive commit to the end of the pass that released it.
A save's window is refused too if it opens after its read-backs have read back every programmed byte.
Every pass that carries the store's step is printed, a `STEPPASS` line or `step=1` on a work pass, and the table gives each group's longest and its longest step's own CPU time, the store's and its flash port's; the run prints a `STEPS` line.
**A burst of names, and a change in flight, under the held load (#920).**
[`save_burst.py`](save_burst.py)'s groups run at the one-interface points, 1x1/1if and 8x8/1if, the shapes #665's ruling of [issuecomment-6899740728](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6899740728), item 1, gates: every acknowledged change durable within 5 s of its response, under the contract's held load.
`save-burst` sets every name the image's table holds (`AECP_ENTITY_NAMES_INIT`), each followed by a GET_NAME of it, the entity's two names first and then every other one from the last ordinal down, so a capture that starts during the burst has passed each later one.
The frames go out 1.3 ms apart, the controller's pace in the rehearsal's capture, while the AECP channel's bucket holds a token, and 250 ms later, the controller's command timeout, where it would not (`save_burst.schedule`); every other channel is held at its refill rate with its bursts (`save_window.arrivals`) to the cut, 10 s after the last frame, when the script ends and the testbench writes the journal (`BUDGET_JOURNAL_OUT`, `run.journal_of`).
`save-flight` sets the entity's name under the same load, AECP's held bursts one record short so the two SET_NAMEs keep inside its bucket, and at the first save's erase sets it again: its records are in flight, so they are the next save's.
The testbench prints the bytes each page program left (`FLASHDATA`), so [`save_burst.grade`](save_burst.py) reads each save's container off the log: accepted when its magic, length and CRC-32 close, a name in it when its layout 3 frame carries the value with a closing crc16.
Each name is timed from its SET_NAME's response, which must be SUCCESS, to the verify of the first save that holds it, against 5,000 ms; `save-burst`'s journal at the cut must hold every name in its authoritative slot, and `save-flight`'s next save must take no step between the first save's verify and its own erase but its capture and seal.
Each miss is named by its group and fails the run whatever the options record (`run.burst_misses`); the run prints a `BURST` line for each group and the table a section.
Three planted defects (`save_window.PLANTS`) are save controls (`build.SAVE_CONTROLS`), each caught by its group's miss: `store-names-past-256-lost` (a record past the first 256 ids never reaches the store, as before #920), `store-step-only-owed` (the store steps only when a centisecond owes it, caught at 8x8/1if, where the burst is not durable within 5 s at that pace) and `store-next-save-waits` (the change in flight's next save waits for its window).
The capture's join has no control here: with it left out, a change behind the cursor is the next save's, which starts at the first idle step, and the burst is still durable within 5 s at both points (7 saves where the join makes 6 at 8x8/1if, the latest name 1,366.7 ms after its response), so no group's target sees it; the store's units hold it (`test_nvm_write.cpp`, `capture_joins`).

**A binding change from its response to durable, with the part's busy times (#1009).**
[`bind_save.py`](bind_save.py)'s groups run at the one-interface points and time a command from its response (the TX commit with its sequence_id, which must be SUCCESS) to the first durable save whose container holds the sink's binding record as the command left it.
Milan v1.2 5.5.3.5.3 saves the binding parameters before the BIND_RX_RESPONSE and 5.3.8.3 counts the started and stopped state with them; the store captures a binding record 100 ms after its class's first change and every other record 1,000 ms after its first (DR2a), and each save writes the container whole, one erase.
`save-bind` sends BIND_RX, STOP_STREAMING, START_STREAMING and UNBIND_RX to sink 0 of an idle store, each 1.2 s after the one before: each must be durable within 800 ms of its response, by one save of its own begun after its window, with no save in flight at its response.
`save-bind-burst` binds and unbinds every sink in turn, 64 commands 10 ms apart: each sink's last command must be durable within the bound below, and the burst takes at most its cap of saves, one erase each, which the run reports.
`save-bind-in-<arrival>` sends a BIND_RX during a SET_NAME's save, one group an arrival: just after the capture (`capture`, at the seal's first CRC call, `wait call`), in the seal, the erase, the blank check, the program phase and the verify, early and late in each.
Its response must come in its arrival's phase (`bind_save.phase_of`, read off the save's CALL and FLASHOP lines), the save in flight must not hold the bind, the run must be that save and the bind's own, and the bind must be durable within the rest of one save and one save: 950 ms at 8x8/1if and 450 ms at 1x1/1if, #1009's stated bound for a bind that arrives during another save.
A run of a bind group models the part's erase and page-program times (`BUDGET_FLASH_US`, 120 ms and 0.5 ms; `bind_save.environment` sets them for those groups alone and no other group's run has them), the log's `SUMMARY` line records them, and a run under other times is refused.
A save is durable only when its read-backs after its last page cover every programmed byte, each counted once (`save_grade.read_back`); the testbench ends a run of reads at each erase and page program, so no line's reads come from both sides of a write, and a log whose reads span one is refused (`save_grade.in_order`).
Every miss is named by its group and fails the run (`run.burst_misses`); the run prints a `BIND` line for each group and the table a section.
[`selftest_bind.py`](selftest_bind.py) grades synthetic logs of each rule and [`selftest_mutants_bind.py`](selftest_mutants_bind.py) plants a defect in each, the verify's byte coverage among them.
At the head of #1009's step 1, from each command's response to durable:

| Group | 8x8/1if | 1x1/1if | Bound |
|---|---:|---:|---:|
| `save-bind`: BIND_RX, STOP_STREAMING, START_STREAMING, UNBIND_RX, the latest | 550.5 ms | 304.5 ms | 800 ms |
| `save-bind-in-capture`, just after the save in flight's capture | 891.2 ms | 395.0 ms | 950 / 450 ms |
| `save-bind-in-<arrival>`, the other nine | 552.8 to 880.3 ms | 298.5 to 392.9 ms | 950 / 450 ms |
| `save-bind-burst`, each sink's last command, the latest | 646.4 ms | 306.5 ms | 950 / 450 ms |
| `save-bind-burst`, its saves, one erase each | 2 | 4 | at most 3 / 4 |

**A retried notice under sustained input.**
[`notice_window.py`](notice_window.py)'s groups, `notice-retried-<k>`, time a change notice whose observation port does not answer and then answers.
The time runs from the port's answer to the notice's last recipient's commit, against its 20 ms: min(T_svc, the 24 ms notification ceiling), with no extra budget at a retry ([FR_NFR.md 3.4.1](../../../docs/reference/FR_NFR.md#341-control-service-budget-and-normative-timing); THE RETRY in `ctrl_loop.h`, #665).
Groups `notice-every-<k>` and `notice-burst-<k>` run every notice the model holds pending at once, each its own row, in the `answering-every-port` arm: 40 at 8x8/2if and 12 at 1x1/1if, the second with the composed burst 6 ms after the answer.
The first commit is held to `AECP_QUEUED_FIRST_MS` from its port's answer, 20 ms at 1x1/1if and 22 ms at 8x8/2if, and every row to `AECP_QUEUED_MS` (`notice_window.queued_first_ms` and `queued_ms` read them from the headers), and `run.notice_misses` fails the run on either whatever its options record.

**The records that register a peer's Talkers (#977).**
[`register_window.py`](register_window.py)'s two groups bind every STREAM_INPUT to its own stream first (BIND_RX and the talker's PROBE_TX_RESPONSE), so the receive filter keeps that StreamID's Talker declarations.
`srp-register` then sends, on every interface, one MRPDU declaring every input's Talker Advertise, JoinIn (`srp.register_advertise`): each Registrar MT to IN, each attribute created with its indication and its observation.
`srp-register-burst` runs, on interface 0 and on every receive channel's flood at its contract rate (`save_window.arrivals`), the fastest registering burst the MRP state machines allow: a peer's participant transmits at most three MRPDUs in any 1.5 x JoinTime (IEEE 802.1Q-2018 10.7.11), JoinTime at least 180 ms (Milan v1.2 Table 4.3), so three triples, each at least 270 ms after the one before and 1 ms ahead of one of ACMP's flood bursts, the SRP flood burst after it three records fewer.
Each MRPDU declares every input's Talker JoinIn, Advertise and Failed alternating, so each record replaces the other kind (IEEE 802.1Q-2018 35.2.6; lwSRP's `attr_replaces`) and the replaced one leaves at once (Milan v1.2 4.2.7.2.2): every record registers every input anew; the last triple opens with the peer's LeaveAll on the kind registered then and its re-declaration of every input.
Its probes are each triple's three records (`srp.register_burst`, each to its pass's end within T_svc, since the drain charges a registering record its registrations and it may wait for a slice that holds it), our MRPDU after the third (`srp.register_tx`, a JoinTime's wait, from the same commit: a probe's start `rxc:<channel>:<name>` names another probe's frame) and the last record of ACMP's and of AECP's next flood burst (`acmp.register_burst`, `aecp.register_burst`).
Each SRP record's apply is held to its charge (`poll_grade.RECORD`; #977, its ruling of 2026-11-23, item 4): the unit, and for a frame of the group's own `CTRL_LOOP_SRP_REG_US` for each Talker value it can register, counted from its bytes as `srp_mbx.c`'s `rx_charge` counts them (`poll_grade.talker_values`); the k-th `srp_mbx:receive` takes SRP's k-th committed record, whose tag names the frame.
Where a registration's re-declarations stay in THE TRANSMIT's build slice (1x1/1if, where `CTRL_LOOP_DECLARE_ALONE` is 0 and the registration cost is set), each build pass of either group that commits a Listener Message is held to its stated cost by name, a `re-declaring build` pass over it a STATED finding, and a registering group with none is refused, so the hold is never vacuous (`whole_grade.redeclared`; #977, the answer to its round 2's first question).
With the drain's charge, THE SETTLE and, at 8x8/1if, the re-declarations in a slice of their own, no pass of either group is over THE SHARE at either point, every record is within T_svc and within its charge, and every slice is within its stated length: on round 3's image the longest SRP slice is 123,359 CPU cycles and THE TRANSMIT's build 131,717 of 147,500 at 8x8/1if, and 81,096 and 39,035 of 95,000 at 1x1/1if; the walk after a registering record, which the sink index confines to its StreamID's lane, is 681 and 408 cycles at most, within its stated 120 and 35 us ([the ruling](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7091882145), item 5).

**THE SHAPES** ([`shape_costs.py`](shape_costs.py); [#894's ruling on its round 7](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6867393730), item (b)).
`ctrl_loop.h` states tier 2's slice, THE TRANSMIT's builds, an SRP record's cost, THE RETRY's round costs (a round's cold start and a refused attempt's), and two bounds in ms, the last queued notice's (`CTRL_LOOP_QUEUED_MS`, which `AECP_QUEUED_MS` is) and THE TRANSMIT's MRPDU by every source (`CTRL_LOOP_TX_MS`), for each static shape the image builder states; `shape_costs.py` names a point whose round costs fall back to the interface count's ([#894's round 3 ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6878014227), item 1).
A shape is its interfaces, `MBX_N_IF`, and the talker sources and listener sinks that `srp_entity.py` writes from the configuration into the shape header every unit of an image is compiled with (`CTRL_SRP_SOURCES`, `CTRL_SRP_SINKS`).
A shape not listed fails the build, in the words of the table's `#error`.
The harness grades a run at the shape its build was made at (`run.graded`, `shape_costs.of_config`).
The model and the flip check read a point's costs at the shape the builder states for the point's configuration and interfaces (`shape_costs.of_point`), never by the point's name.
`shape_costs.py --check` prints the table and holds its rules: each slice at most 1,600 us and holding a build of one; a build of both under two builds of one where the slice holds one build; every point's shape listed; and the streams a compile with no shape header takes are the shipping configuration's. `--selftest` plants each rule.

[`whole_grade.py`](whole_grade.py) holds a pass given whole to a build or an aged step, whose round found nothing to do, to the cost `ctrl_loop.h` states for it at that point, a build's at the image's shape: the rows by every source charge such a pass at those costs, so a dearer pass would leave its slice less than the rows say with no pass over the share to show it. A pass over its stated cost prints `STATED` and fails the run whatever findings it records.
[`round_grade.py`](round_grade.py) holds every round of THE RETRY, the testbench's `SPAN` line of `ctrl_loop.c`'s `round_of`, to `AECP_ROUND_COLD_US` + n x `AECP_NOTICE_US` + k x `AECP_ATTEMPT_US` at the shape of its build, each as `aecp_mbx.h` and `aecp.h` derive it through THE SHAPES (`shape_costs.py`; the cold start and a refused attempt the shape's own, never the interface count's, by [#894's round 3 ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6878014227), item 1): n the notices it built, the `CALL` lines of `aecp.c`'s `finish` inside it, and k its refused attempts, its `aecp_command` calls less n. Each round costs its pass what it was admitted at, so a dearer round would overspend its pass with no row to show it; a round over its stated cost prints `STATED` and fails the run too.
[`slice_grade.py`](slice_grade.py) holds every tier-2 slice to `CTRL_LOOP_SLICE_US` at the image's shape, the slice rule's choice at 1x1/1if, 950 us on the SRP cut's head once its notice path was restated as the owner decided on 2026-11-20 ([#665](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-7044585511), ruling item 4; 900 us at #895's composition, 950 on #894's head), 1,475 us at 8x8/1if and 1,300 us at two interfaces (THE TIERS, #894, [the slice ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6845846512); #665's round 23 ruling, item 1): SRP's records in an ordinary pass, from the pass's start to the end of its last record's handler (`srp_mbx.c`'s `receive`, a `SPAN` line); a pass given whole to THE TRANSMIT's build, the whole pass, THE RETRY's round after the build in it; and every other round, its own `SPAN` line. Each is measured from the testbench's pass boundary or the span's entry, before the loop reads its clock, so no slice measures shorter than the loop's own. A slice over the length prints `STATED` and fails the run too, and the run prints each kind's longest on a `SLICES` line.
[`poll_grade.py`](poll_grade.py) holds the polls by source (#665, the round 22 ruling, item 1): a pass's polls, from its first firmware poll's entry (ADP's) to its last one's return (SRP's delivery), less the heavy items inside them, are its base, which every ordinary pass is charged, and each heavy item is its own function, which does its work only once its source has posted it: SRP's withdrawal and rebuild of an interface after a link change, its walk of a stale registrar, lwSRP's reclaim, a retained record's retry and an owed MRPDU, ACMP's owed frame and AECP's send (an ACMP or AECP call that committed no frame is the base's, but for a timer expiry served in it, below).
Each is held to its stated cost at the shape of the run's build (THE SHAPES), `poll_grade.STATED_US`, the most measured over every group plus 5 % (a retained record's retry and an owed MRPDU, which no group stages, at the cost of the measured work that holds them); 8x8/1if's are its own, from its built image on the tree that merges #902 ([#894's round 2 ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6871343905), item (b)(iii)), and a shape the table states no polls at is refused. A pass's base or an item over its cost prints `STATED` and fails the run whatever findings it records.
The base's figure is a share of the time budget (#1315): the rows by every source charge it to every counted pass.
It holds that no pass of the measured groups has a longer base than the rows assume, and it is no deadline.
One pass that no group has is longer: eight BIND_RX back to back at 8x8/1if hand AECP all eight changes at once, and the polls of that pass take 41,400 cycles, against 35,000 stated (#1345).
The most it may be is the largest base at which every held row still holds.
[`base_bound.py`](base_bound.py) computes that base, and `flip_grade.py --check` prints it with the row that binds and refuses a stated base over it: 230 us at 1x1/1if, where the last queued notice binds, and 365 us at 8x8/1if, where THE TRANSMIT's row does.
At 8x8/2if the rows' own bounds are reported (#872), so none gives a largest base there.
Its figure is the highest of the eight layouts below, 36,181 cycles, plus 5 %: 380 us.
The 345 us before it came from one layout, and three of the eight are over that.
The figure lengthens the tx row there to 108.18 ms, so `CTRL_LOOP_TX_MS` states 109 ms at two interfaces.
That statement follows the base: 400 us still fits it, at 108.96 ms, and 405 us, at 109.15 ms, needs a larger one (`rows_tiers.tx_statements` refuses it).

**What a change costs the polls' base** (#1315).
Where the linker puts the code moves the base: at 8x8/2if the image has 34,170 to 36,181 CPU cycles over eight layouts, and before #1319 it had 34,364 to 37,259.
So one run before a change and one after it do not tell what the change costs.
[`link_layouts.py`](link_layouts.py) builds a point eight times, each with 16 more cache lines of space in the hot code, and runs the same groups on each.
An 8x8 image has no room for that space within its ledgered tiles.
So [`over_ledger.py`](over_ledger.py) raises the limit for these images by the space alone.
It writes the eight bases to `layouts.json`, with whatever its grading refused, and compares them with the record of a tree without the change:

```sh
python3 -B tb/verilator/ctrl_service_budget/link_layouts.py --point 8x8 --groups acmp-cmd \
  --build-dir /tmp/layouts-after --before /tmp/layouts-before/layouts.json
```

The record before the change is read before anything is built. It may not be the file the run writes, nor the record of a refused run or of a planted change.
It prints the mean, lowest and highest difference and that of the image's own layout.
The change is red when the mean is over 1 % of the mean base before it.
It never says that a limit is met: many small changes can each pass, and only the stated base holds their sum.
Run it when a change alters the image's bytes; no CI job does.
`--plant one-line` moves the code by one more cache line in every layout, which must not be red, and `--plant work` adds work to the first poll, which must be.
An AECP item that commits a notice longer than `AECP_FAN_BYTES`, an unsolicited AEM_RESPONSE that `fan_out` sends a recipient at a time, is a kind of its own, `aecp_long`, at its own stated cost (#894).
Group `aecp-largest-notice` ([`long_notice.py`](long_notice.py)) stages it: `AECP_REGISTRATIONS` controllers register on each interface, others on each, and the first one on interface 0 sends REMOVE_AUDIO_MAPPINGS and then ADD_AUDIO_MAPPINGS of 63 mappings, a map's last default row repeated.
That is a control_data_length of 524, the most IEEE 1722.1-2021 9.2.2.6 allows, so the response and each notice are 550 B, and each notice goes to 15 controllers at one interface and 31 at two.
At 8x8, whose input maps have capacity 0, the group edits the output map with the `answering-ports` arm, as the fan-out group does.
A run in which that group measured no `aecp_long` item is refused (`long_notice.missing`), since the cost the tier model charges would then rest on nothing (`rows_tiers.LONG_NOTICE_US` reads it).
ACMP's item is its owed frame's send alone (#908). THE KEPT COMMAND's redelivery runs inside it after a send (`acmp_mbx.c`, `on_poll`): it offers the kept record to `acmp_rx`, then the records behind it through their handler (`on_frame`). Each of those offers is an ACMP record's, so it is taken out of the item and out of the base, and the testbench traces every `acmp_rx` call to see them.
- **A declined offer** is told by the offer after it: a declined record is kept and no later record is taken while it is (`on_rx_ready`, and the redelivery offers the kept record first), so the next offer is its re-offer; an accepted one leaves none kept. A declined offer is held to its own stated cost (`acmp_declined`), wherever it runs.
- **The declines' bound.** Each re-offer follows its own send, and a command is first declined only after the one kept before it was accepted, which takes a send. So the declined offers are at most two a sent owed frame and one, held over each log: more prints `STATED` as `declined ACMP offers, over their bound`. The rows and the load count them so (`rows_grade.acmp_items`, `load_grade.load`, `item.acmp_declined`).
- **An accepted offer** is its command's handling, one a command, which the rows charge at the record's arrival (`rec.acmp`, `others`). The kept record's accepted re-offer, outside a handler, is held to the ACMP record's stated cost (`acmp_kept`).
- **A timer expiry** is an item of its own (`acmp_expiry`, #1230). The event only notes it, and ACMP's poll serves it after the pass's commands (#1045), so the frame it sends leaves from the poll and is no owed frame. An expiry that sends no frame is the same item, not the base's.
  The load and the rows charge an expiry with its event (`event.ACMP`: 185 us at 1x1/1if, 350 at the 8x8 points), so the expiry and the event that noted it are held together to that cost.
  The trace does not say which call of the event handler noted which expiry, so each is charged the dearest call of its pass, a conservative maximum.
  Two interfaces' expiries in one poll are two items.
- **What a log does not prove passes no cost** (`poll_grade.MISSING`, #1230): a run fails, named, on an expiry with no call of the event handler left in its pass to have noted it, on an expiry outside every pass's polls, and on polls that did not return or were not entered.
  The testbench runs the pass in which the script ends to its end, so no log ends inside a pass.
  A group with no pass whose polls returned is refused.
  A call sent a frame only where the transmit ring decodes one, so a head write that sends nothing makes no owed frame and no second frame of a build.
  A record `KL_mbx_tx.sv` does not send, by its length, kind, interface, reserved bits or head, refuses its log ([`log_proof.py`](log_proof.py)).
- **A log holds every line the testbench printed.** `SUMMARY` states their number (`lines=`) and that of the traced calls not seen to return (`spans_lost=`), which have no line. A run refuses a log that holds another number of lines, and one with a lost call. A log without the counts is refused too: `run.py --regrade` still gives its figures, for comparison only.
- Only `backlog-owed` stages owed ACMP frames, and so the redelivery and the declines; the `answering-every-port` arm has no such group. At 32x32/2if the item stays the whole poll, as measured there, with no declined-offer term.
So is each SRP record's own apply, `apply_receive` outside the polls, the work its retained retry repeats, at that retry's stated cost (`poll_grade.RECORD`; #665, the [round 26 ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6779973927), item 3): an SRP record dearer than it prints `STATED` as `an SRP record's apply of`.
The testbench traces a pass's first and last firmware poll and every item ([`poll_items.py`](poll_items.py)); a test fixture's own poll comes after the firmware's and is not the polls'.
[`join_grade.py`](join_grade.py) holds the join intervals ([#894's contingent ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6858269025), item 4). With the join timer armed at `CTRL_LOOP_JOIN_CS` (`ctrl_loop.h`), each participant's MRPDUs must keep Milan v1.2 Table 4.3's JoinTime.
- **A participant** is an interface and an MRP application, told by its MRPDU's EtherType.
- **A join interval** is the time from one of its MRPDUs' commit to the next, where that next is a frame the participant's own join timer's run-out between them released (lwSRP's `on_join_timer`; the frames of the builds after it, `mrpdu_grade.released`, as THE TRANSMIT's row reads them, wherever they come, with no horizon: [#894's egress ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6867990126), item 4) and neither the participant's periodic nor its LeaveAll timer ran out between them. Another participant's timers hide no interval and make none (`join_grade.other_timers`, `join_grade.released`). lwSRP arms the join timer at a commit alone (`mrp_mad.c`), so that is the timer the first commit armed.
- **A run-out with nothing to send** releases nothing, its builds sending no frame, and the MRPDU a later request then sends at once, its join timer idle, ends no interval: the `srp` group's after its Listener Ready, 714.82 ms after the one before at 1x1, is that.
- **Every MRP timer's run-out** is resolved by its builds (`mrpdu_grade.resolve`), judged on its owner alone: the participant the testbench recorded at the expiry (below), with its opportunity derived from the posted TICKs as above ([PR #934's internal review](https://github.com/kebag-logic/milan-fpga/pull/934#issuecomment-6938623769); [its second external review](https://github.com/kebag-logic/milan-fpga/pull/934#issuecomment-6942847358)). A build's frames include what it left owed, which the poll sends before the next build.
  - Only a build that can be the owner's settles the run-out (`mrpdu_grade.settle`, `candidate`; [its third internal review](https://github.com/kebag-logic/milan-fpga/pull/934#issuecomment-6945831260)). The testbench records each build's participant at the build itself (`ENTRY <cycle> build_mrpdu if0 MVRP`): `srp_mbx.c`'s `build_mrpdu` builds exactly one participant's MRPDU, by its slot.
  - The builds after the run-out are taken in turn. A build recorded as another participant's never settles it, and neither does any build before the owner's opportunity.
  - The owner's build settles it on the owner's frames of its builds (`mrpdu_grade.served`): released, or late where the owner's first frame comes past THE TRANSMIT's 52 ms after the owner's opportunity. With none of the owner's frames, it is the owner's own build that sends nothing: empty within 52 ms, late past it (`mrpdu_grade.anchor`).
  - A build with no participant recorded settles the run-out only on the owner's frames; it is never taken for the owner's build that sends nothing.
  - With no settling build within 52 ms of the owner's opportunity, the first build past that bound makes the run-out late. With no build after it at all, it is absent in a log that runs on past the bound (`mrpdu_grade.horizon`), and unresolved where the log ends first.
  - Another participant's callback, running join timer, build or frame never defers a run-out's deadline, settles it or times its row.
  - A run-out whose owner the testbench did not record at the expiry, or recorded unresolved, is `unowned` whatever its builds sent (`mrpdu_grade.resolve`, #665): it prints `STATED`, named "(owner unresolved)", and fails the run, as an unowned LeaveAll does. No other participant's opportunity stands in for its owner's. A log written before the testbench recorded owners therefore fails.
  - A late or absent run-out is named with its owner and the owner's opportunity, and fails the run.
- **A participant's transmit opportunity** after a timer's run-out is where its join timer runs out, if the timer its last commit armed still runs at the run-out: the `CTRL_LOOP_JOIN_CS`-th TICK after that commit's build. Otherwise it is the run-out itself. An MRPDU a timer requests goes out at that opportunity, the join timer's expiry (IEEE 802.1Q-2018 10.7.4.1; [#665's ruling of 2026-11-16](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6930885185), Q1).
- **Every LeaveAll timer's run-out has an owner** recorded at the expiry itself ([PR #934's review](https://github.com/kebag-logic/milan-fpga/pull/934#issuecomment-6932841237)). `sim_main.cpp` reads the CPU's register file at the callback's entry: its argument is its participant's `timer_arg`. That argument was bound to its interface and application when the participant was created, by `observers.py` and `sim_main.cpp`'s `note_owner`:
  - at the `shlan_timer_init` that registered the LeaveAll timer inside `msrp_app_create` or `mvrp_app_create`;
  - then at the interface's `mbx_pub_domain(index, false, ...)`, as `srp_mbx.c`'s `create_participants` makes them.
  - The `ENTRY` line names the owner (`ENTRY <cycle> on_la_timer if0 MSRP`), or prints `unresolved` with the argument. A `PARTICIPANT` line records each binding.
  - Each MRPDU's build names its participant the same way, read off its slot at `build_mrpdu`'s entry (`sim_main.cpp`'s `builder_of`; slot 2n is interface n's MSRP, 2n + 1 its MVRP), or `unresolved` with the slot.
- **The owner's LeaveAll** (`mrpdu_grade.leave_alls`) is the first of the owner's own MRPDUs after the run-out that declares a LeaveAll in a VectorHeader, read as lwSRP's `mrp_pdu.c` reads an MRPDU. Its outcome:
  - `sent` when that MRPDU is the owner's first after the run-out and is committed within 52 ms of the owner's first transmit opportunity;
  - `skipped` when the owner commits an MRPDU without it first;
  - `late` past the 52 ms;
  - `absent` with no MRPDU of the owner's after the run-out in a log that runs on past the bound, `unresolved` where the log ends first;
  - `unowned` where the expiry has no owner recorded, or its owner recorded unresolved. It is never bound to whichever participant's LeaveAll comes first.
  - A skipped, late, absent or unowned LeaveAll prints `STATED`, named, and fails the run. The `JOINS` line counts them, and the LeaveAll's row is timed on the owner's LeaveAll, from the owner's first transmit opportunity.
- **What this proves**, in a log the harness passes:
  - each LeaveAll timer's expiry has an owner the testbench recorded at the expiry;
  - where the log runs on past that owner's first transmit opportunity and the bound, the owner's next committed MRPDU carries the LeaveAll;
  - and it is committed within 52 ms of the owner's first transmit opportunity, as the harness derives it from the owner's commits and the TICKs.
  - An expiry the log ends before is counted `unresolved` and proves nothing. A participant created otherwise than as one MSRP and one MVRP before its interface's Domain is published is left unbound, so its expiries are `unowned`.
  - It holds at commit, not on the wire, which `T_egress` covers.
  - For every MRP timer's run-out, a join, periodic or LeaveAll timer's: the testbench recorded its owner at the expiry; and against the owner's first transmit opportunity, the first build that can be the owner's after it, recorded as the owner's or with no participant recorded, at or after the opportunity, settles it within 52 ms of it: the owner's first frame committed within 52 ms, or the owner's own build that sends nothing run within 52 ms. Where no build can settle it and the log ends within 52 ms of the opportunity, it is unresolved; otherwise the run fails, late or absent.
- **Each group's shortest and longest**, and its run-outs by outcome, print on a `JOINS` line. An interval over Table 4.3's 240.0 ms less `T_egress` at any rate the PHY negotiates, 232.0 ms at 100 Mb/s and 234.0 ms at 1 Gb/s, since the harness sees commits (the egress ruling's item 1), a participant's fourth commit within 270 ms, 1.5 x the least JoinTime, or a late, absent or unowned run-out, prints `STATED` and fails the run whatever findings it records; so does a `CTRL_LOOP_JOIN_CS` under 18 (`join_grade.armed`). No single interval has a floor: both texts bound the timer's value, not MRPDUs on the wire (#1121's rulings of 2026-12-24; [FR_NFR.md 3.4.1](../../../docs/reference/FR_NFR.md#341-control-service-budget-and-normative-timing)).
[`egress_ledger.py`](egress_ledger.py) holds the rows the egress decides to their ledger ([#894's held-egress ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6871343905), item (a)).
`backlog-owed`'s seven rows are set by the scenario's 60 ms egress hold, which no CPU lever moves: they miss their budget at every point, and a run with `--record-budget-findings` records every miss and fails none.
[FR_NFR.md 3.4.1](../../../docs/reference/FR_NFR.md#341-control-service-budget-and-normative-timing) charges TX backpressure to the service budget, so they stay recorded misses, not passes, and a new or larger miss fails the leg.
- **The ledger** (`LEDGER`) is derived at 8x8/1if, the one point that has one, by #894's round-6 ruling: each figure is the scenario's egress hold (`HOLD_MS`, read from `scenario.py`'s `backlog-owed` group) plus the service behind it at its measurement (`MEASURED`, the largest of six images' measurements: the merged image's and the composed image's, `MERGED` and `COMPOSED`, by [#894's ruling of 2026-11-16](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6914952893) on the composition with #901, item 1; the Listener copies' image's, `LISTENED`, by [its ruling of 2026-11-17](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6934688411); the flip train's and the lwSRP pin merge's, `TRAIN` and `PINNED`, by [#992's ruling of 2026-11-24](https://github.com/kebag-logic/milan-fpga/pull/992#issuecomment-7146658362), item 1; and the lab composition's, `LAB`, by the owner-delegated ruling (A) of 2026-11-29 for the lab image) plus 5 %, rounded up to 0.01 ms (`figure`). [Section 13](../../../docs/design/SPLIT_CONTROL_MEMORY.md#the-shapes-and-8x81if)'s table states the six measurements and the figures; the self-test holds the table to the tool, row for row and figure for figure, and the derivation to the rule, computed apart.
- **A larger miss.** A measured instance of a ledger row over its figure fails, by as little as one cycle of the bus, whatever its name; so does one never released or answered, whose time is a lower bound.
- **A new miss.** A budget miss of any other row fails, and so do a ledger row with no measured instance and any instance not measured.
- **Its inputs** are the harness's own: a results directory's group grades, whose figures are exact to 10 ns, beside its run's `results.json`, whose refusals fail (a group the harness refused has no grade of its own), or a run's log, whose `BUDGET` lines name every instance over its budget to 1 us. A row read from a log is held at the most its printed figure can be, so one printed at its ledger figure fails, and a log must end in its run's summary, with no refusal and one `BUDGET` line a budget miss.
- `egress_ledger.py --selftest` runs its controls in its own process and as a process of their own, whose exit status is the verdict. The unchanged ledger passes, and each row one cycle over its figure, and 36.76 ms over, exits 1 naming it. It refuses nineteen mutants, among them one that waives a ledger row by its name whatever its size, one that reads no run's refusals, a figure with no 5 % on its service, the 5 % taken on the hold too, a hold not the scenario's, a figure at the merged image's measurement where the composed one is larger, and a figure at an earlier image's measurement where the train's, the pin merge's or the lab image's is larger.

[`load_grade.py`](load_grade.py) is the long-window load of every source at its stated arrival bound (#665, the round 24 ruling, item 2): each source's rate, a contract rate or a protocol timer, its clause in the module's term list and its value read from the tree, times its stated cost, at 1x1/1if, 8x8/2if and 32x32/2if.
Its stated costs are `poll_grade.STATED_US`'s for the polls and `ctrl_loop.h`'s for THE TRANSMIT's builds and THE STEP at the two harness points, and its own `STATED_US` for the records, the events and a centisecond's consumers there and for every cost at 32x32/2if, measured on the 32x32 simulation shape (#859).
That is the column at this tree's TSN stack pin. A second, `STATED_US_DONOR`, is measured with tsn-c-stack #32 applied at the pin in a scratch build (the ACMP core walking only the sinks an entry changed), each cost stated at every point. The gate holds 1x1/1if in both columns, the pin's being the image that merges and the donor's the load the pin move owes (#665), each named in what it finds (`load_grade.COLUMNS`), and reports both.
A pass's own cost is no source and is reported beside the load, but for the binding changes and loss completions a registering record defers into later passes, the `deliveries` term (`load_grade.py`; its controls in `load_deliveries.py`). The ceiling is 0.80, and a load is rounded to two digits before it is compared, so 0.804 passes and 0.805 does not (#1315). The gate holds it at 1x1/1if, for merge, at the pin and with tsn-c-stack #32. 32x32/2if is reported, not held: the more-compute image, #872 (decision D, #665 issuecomment-6759183115; the round 26 ruling, issuecomment-6779973927, item 6), with the compute its load with tsn-c-stack #32 would need for 0.70. A point over its ceiling fails the gate, and so does a term the load counts with no source in the term list, SRP's retries where the tree states no rule that bounds them (`RETRY_RULE`), or a column whose name is bound to another table than its own (`load_grade.unbound`: the pin's name to `STATED_US`, the donor's to `STATED_US_DONOR`, by identity), which would print each `HELD` line with the other column's load:

```sh
python3 -B tb/verilator/ctrl_service_budget/load_grade.py --check
```

8x8/2if and 8x8/1if are held to the same 0.80 by the flip check, [`flip_grade.py`](flip_grade.py), a check apart from the merge gates (#665, the [round 27 ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6788828284), items 4 and 6).
It reads the load at this tree's TSN stack pin, `load_grade.STATED_US`, not the column graded with tsn-c-stack #32, through `load_grade.load` itself, and fails a load over the ceiling, a missing cost or a term with no source.
The split placement's flip at 8x8/2if must pass it; at this head its load is within the ceiling and its rows by every source are not (#872) ([section 13](../../../docs/design/SPLIT_CONTROL_MEMORY.md#the-split-cpu-on-sys-at-100-mhz)):

```sh
python3 -B tb/verilator/ctrl_service_budget/flip_grade.py --check
```

CI's documentation job runs both checks (#1350): `load_grade.py --check`, its self-test, and `flip_grade.py --check` at 1x1/1if and at 8x8/1if.
At 8x8/2if it runs `flip_grade.py --load-only`, which holds the load there and not the rows, and it runs the flip check's self-test.
At both 8x8 shapes 10 of the 11 rows by every source are over their bounds at today's costs, so none is held to its bound there (#872).
At 8x8/1if `--check` still holds the stated MRPDU time to its row and the polls' base to the largest that time allows.
Apart from that no bound stops a row at 8x8 from getting worse, as long as the load is within 0.80.
Six of these rows, R4, first, R4L, ACMP, tx and txL, are also in the table of [FPGA_DESIGN.md](../../../docs/fpga/FPGA_DESIGN.md), which both `--check` runs hold to the tree: when one of them moves, CI is red until `wire_rows.py --write` has written the table again.
The other five move with no trace but the log.
Both runs print each of those rows with its value and its bound, so two logs show what moved.
When every row of a point is within its bound and none is held, the run says so and fails (`now_hold`, #1376): the step then changes from `--load-only` to `--check` at 8x8/2if, and 8x8/1if leaves `flip_grade.REPORTED`.

The flip check holds each point's flip as well to decision D's tier bounds, which bind the flip and not the merge (#665): the rows by every source at 1x1/1if and at 8x8/2if, since #894 those of the built design, THE TIERS ([`rows_tiers.py`](rows_tiers.py), `rows_tiers.BUILT`, below); `--design as-built` reads [`rows_grade.py`](rows_grade.py)'s rows of the loop before the tiers instead, kept for comparison, which the next paragraphs describe.
Each of R4 (the AECP channel's last record of its burst beside the composed burst, every notice queued), R5 (SRP's last record of its burst, a link change on every interface) and R6 (SRP's last record of the composed burst, every notice queued) is the smallest window W in which the record's own work and every source's arrival bound, each at its stated cost, fit: the records at their contract rates, the TICK's consumers, the timer slots and the grandmaster event at their protocol timers, every ordinary pass's base and the polls' items by their own sources, THE RETRY's rounds, THE TRANSMIT's builds and THE STEP's aged steps.
The costs are the flip's, the load gate's column at this tree's pin with the polls' items and a LINK event's (`rows_grade.ROW_COSTS`); what precedes the row's record is THE DRAIN as `ctrl_loop.h` states it.
In R4 SRP's records are THE DRAIN's first, so every one that arrives before the row's record is taken precedes it: they are counted over W less that record's own work alone (`rows_grade.srp_window`).
A retained SRP record's retry is counted at the retry's own rule, at most one a centisecond (`srp_mbx.c`), so one before the window's first centisecond and one after each, and one a pass (`rows_grade.retained_retries`), in R4 alone: a retained record holds SRP's channel, each up to `SRP_RX_RETRY_MS`, which is SRP's storage rule and not the CPU's service, so SRP's own rows, R5 and R6, are solved with no record of theirs refused for storage and count neither that hold nor the retry (`rows_grade.RETAINED_ROWS`).
The fabric's datapath change records, COUNTERS_CHANGED, AVB_INFO_CHANGED, AS_PATH_CHANGED and AMAP_LIVE_WRITE, are not counted, each named with its reason (`rows_grade.EXCLUDED`): no group stages them, so no cost of theirs is stated, and the notices they mark are counted.
`rows_grade.rule_findings` holds these rules against the tree at every point: the retry's rule as `srp_mbx.c` states it (`load_grade.RETRY_RULE`), R4's retries and SRP records against the rules' own counts at several windows (`rows_grade.rule_windows`: under, at and over each row's bound on SRP's 2 ms refill grid; each solved row's W at the point, off it; and a microsecond either side of R4's 20 ms bound plus R4's own record, the window at which the refill at that bound is the first R4's record no longer precedes, so a window off by a record or more counts an SRP record fewer or more there), no retry in an SRP row, and every event type of the contract counted or excluded; `flip_grade.py --check` prints what it finds.
R4 is held to tier 1's 20 ms, R5 and R6 to SRP's 90 ms, the first queued notice to 20 ms and the last to 125 ms, these two at `aecp_mbx.h`'s `AECP_QUEUED_FIRST_MS` and `AECP_QUEUED_MS`. At 1x1/1if the last is held to 135 ms, `AECP_QUEUED_MS` there, for the built design's row, 132.95 ms by every source at the slice rule's 950 us with its AECP notice item at 165 us ([#977's ruling of 2026-11-26](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7180135694), item 1; 130 ms for 127.31 ms once its notice path was restated as the owner decided on 2026-11-20, [#665](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-7044585511), ruling item 4; the owner's bound stays 140 ms; 140 ms for 136.65 ms by [#895's ruling of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6892130675), item 1, before it; 135 ms on AECP's REBOOT's merge on #894's head, #871, and 130 ms on #894's head by [#894's amendment](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6862465874) to its contingent ruling's item 2): [`queued_bound.py`](queued_bound.py) derives it, the built design's row rounded up to the next 5 ms and never over 140 ms, and the flip check refuses any other statement (`queued_bound.controls`).
The flip at 1x1/1if must pass the check at that point; with the built design it passes there, every row within its bound ([section 13](../../../docs/design/SPLIT_CONTROL_MEMORY.md#the-tiers)), and fails at 8x8/2if, whose rows by every source are reported, not held, by the [owner's decision of 2026-11-12](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6814835849), owed to #872; with `--design as-built` it fails at 1x1/1if at R4:

```sh
python3 -B tb/verilator/ctrl_service_budget/flip_grade.py --check --point 1x1/1if
```

[`rows_tiers.py`](rows_tiers.py) is #894's model, beside `rows_grade.py`, and the flip check's rows: `rows_tiers.BUILT` is the design built in `ctrl_loop.c`, its slice, orders and owed-notice depth read from the tree (`built_constants`), and each datapath event's sink at its measured cost (`DATAPATH_US`, the `datapath-events` group).
It solves the same rows by two other models. The corrected model is THE DRAIN as built with each count at its source's own rule: the retained retry at most once a centisecond, SRP's window less only the row's own record, and the three coalesced datapath events (AVB_INFO_CHANGED, AS_PATH_CHANGED and AMAP_LIVE_WRITE) at one record a source an ordinary pass.
The tier model is the round 23 ruling's two tiers (#665), at a stated slice length and orders (`rows_tiers.TIERS`), with the queued notices solved as well; the built design is the tier model at the slice the ruling's rule selects, the largest least relative margin over the five rows at 1x1/1if on a 50 us grid (`slice_choice`), with AECP first in tier 1, SRP first in tier 2 and AECP's owed-notice queue (`--model built`, the default). Since [#894's ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6840564634) its rows also hold:

- each tier-1 channel's last record of its burst beside the composed burst (`CHANNEL_ROWS`; the tier-1 side is [`tier1_rows.py`](tier1_rows.py)): AECP's with every command answered by the largest legal notice (R4L, 550 B by IEEE 1722.1-2021 9.2.2.6, its cost a stated input, `LONG_NOTICE_US`), ACMP's, ADP's and MAAP's at 30 ms by the [ruling of 2026-11-13 on the owner's questions](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6844175391) ([confirmed by the owner](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6844947317)), option A (FR_NFR 3.4.1; R4L, the one row that counts the largest legal notice, kept tier 1's 20 ms until THE PACE, under which its commands are paced edits and its bound 221 ms at the commit (238 before #1121), IEEE 1722.1-2021 9.3.2.6's 240 ms response time at the wire less `T_ingress` and `T_egress`, `paced_rows.PACED_BOUNDS`, [the egress ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6867990126), item 1);
- the MRPDU a timer owes (`tx`) at the MRP timer budget, 240 ms less the armed join time and `T_egress`: 52 ms at 18 cs and the image's 8 ms, with no margin (`CTRL_LOOP_TX_BOUND_MS`, `CTRL_LOOP_JOIN_CS`, `CTRL_LOOP_T_EGRESS_MS`, item 1; the contingent ruling's item 3; #1121's rulings of 2026-12-24; [the egress ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6867990126), item 1).
- THE PACE ([`paced_rows.py`](paced_rows.py); #904): every ADD or REMOVE_AUDIO_MAPPINGS is paced (`AECP_PACE_MS`, `aecp_mbx.h`, which `built_constants` reads), so txL takes at most `ceil((W + 1) / P)` of AECP's arrivals, as the whole-millisecond gate allows (`paced_rows.edits`, held to a simulation of it), at the largest legal command's record (`LONG_RECORD_US`) and the rest at an ordinary record's, and R4L is its burst's fifteen paces, each take at most two passes of THE SHARE late, then its last command's row by every source (the term `pace`). The tree's pace must be the model's, the smallest whole ms at most 13 that holds txL within its 52 ms bound and R4L within 221 ms at 1x1/1if, and THE TRANSMIT's row within the figure stated for it at 8x8/1if, 80 ms (`paced_rows.choice`; the egress ruling, item 2; #1121), which the self-test's control holds. Where none does, `paced_rows.statements` names that (`no pace up to 13 ms holds txL within its bound, R4L within 221 ms and 8x8/1if's tx within its stated figure`), the control requires the name, and the flip check refuses the tree on txL's row; and the self-test plants a pace the tree states other than it, the pace 1x1/1if's rows alone would take (8 ms), txL's records unpaced and R4L without its paces.
- THE PACE's records among AECP's ordinary records ([`edit_rows.py`](edit_rows.py); [#894's class-split amendment](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6878532871) and [its ruling of 2026-11-14](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6883864236), item 3): every other row charges each AECP record it counts at an ordinary record's cost, `record.aecp`, and the paced records among them, each checked ADD or REMOVE_AUDIO_MAPPINGS and each accepted SET_CONFIGURATION, at the paced class's record, `edit_rows.EDIT_RECORD_US`, the term `edits`: of the k records a row counts in a window of W ms, `min(k, ceil((W + 1) / P))` are paced, and unpaced every one is. `EDIT_RECORD_US` is the dearest of its members' (`edit_rows.PACED`), each the most it measures, plus 5 %, rounded up to 5 us: a one-row ADD or REMOVE_AUDIO_MAPPINGS over `aecp-fanout` in arm A, which edits the input map, and in the answering-ports arm, whose stream observation answers, so it edits the output map too (only the output map at 8x8/2if, whose input maps have capacity 0); and an accepted SET_CONFIGURATION, which only the answering-ports arm reaches: 305 us at 1x1/1if (300 before that arm's `path` port read the window, [`arm_path.py`](arm_path.py), #897), 595 at 8x8/2if.

The check fails when a channel the loop serves has no row (`unrowed`: the channels are read from the firmware's `ctrl_loop_bind_rx` calls, THE DRAIN's from `drain_ch`), or when `ctrl_loop.h` states the MRPDU's figure, `CTRL_LOOP_TX_MS`, under its row at either point (`tx_statements`; 35 ms at 1x1/1if, 34 before GET_AS_PATH's composition (#897), and 105 at 8x8/2if, whose rows are reported, for its tx row's 104.25; 99 before SRP's Talker declarations' costs were restated there, #895). The self-tests plant each interface count's figure under its row and require the refusal at its own point, since 8x8/2if's flip check exits 1 by design. `flip_grade.py --check` holds 8x8/1if's figure the same way apart from that point's rows, which are reported (`flip_grade.tx_held`; 75 ms for its tx row's 74.26 at its own polls, notices and builds, #894), and its self-test plants that figure at 60, 69 and 74 ms and requires each refusal by name (`TX_HELD_CONTROLS`). It also runs `--check --point 8x8/1if` itself with the figure planted at 70 ms in the text `tx_held` reads, and requires the CLI's refusal by name (`CHECK_HELD_CONTROL`), so the refusal is `--check`'s own; the harness mutant that leaves `tx_held` out of `--check` makes that control escape.

[`wire_rows.py`](wire_rows.py) writes [FPGA_DESIGN.md's table](../../../docs/fpga/FPGA_DESIGN.md) of the deadlines on the wire from the model's rows and `ctrl_loop.h`'s `T_ingress` and `T_egress`, with a shape's row under Guaranteed, Reported only or Not proved. `flip_grade.py --check` fails when the page's table is not the tree's, or when a deadline's terms on the wire add up to more than its limit at either rate, which a table written again cannot hide. `wire_rows.py --write` writes it.

[`tier_grid.py`](tier_grid.py) solves the ruling's declared grid of tier designs at a point (tier-1 order, caps or quotas, slice, the rule for a notice longer than a slot). It publishes every candidate's rows, its load and R4L's break-even notice cost, and names a design that holds every row and the load, or none.
`rows_tiers.py`'s self-test plants a defect in each path, including its as-built derivation held equal to `rows_grade.demand`:

```sh
python3 -B tb/verilator/ctrl_service_budget/rows_tiers.py --terms
python3 -B tb/verilator/ctrl_service_budget/rows_tiers.py --slice 600 --tier1 aecp-first --aecp cap --terms
python3 -B tb/verilator/ctrl_service_budget/rows_tiers.py --selftest
python3 -B tb/verilator/ctrl_service_budget/tier_grid.py --point 1x1/1if
```

A final pass holds its AECP records by class, and itself to every group they depend on ([`record_classes.py`](record_classes.py); #894: the one-row map edit's record grew past `record.aecp` unseen in `aecp-fanout`, the one group that measures it, which the gate passes after that growth did not run). Each record of the AECP handler (`aecp_mbx.c`, `frame`) is named by the first solicited response committed at or after its start and before the next record's, else it is unanswered, and held by the rule to its class at the leg's point: `aecp-largest-notice`'s to `LONG_RECORD_US`; an ADD or REMOVE_AUDIO_MAPPINGS, or a SET_CONFIGURATION answered SUCCESS or IN_PROGRESS, elsewhere to `EDIT_RECORD_US` where it is paced, the next AECP record more than `AECP_PACE_MS` less 1 ms after it; every other record, and one of those that is not paced, to `record.aecp`. The legs held are the formal measurement's: arm A, the answering-every-port arm, and the answering-ports arm's `aecp` and `aecp-largest-notice`, and in its `aecp-fanout` the paced records, over which `EDIT_RECORD_US` is measured, and SET_CONFIGURATION's and SET_STREAM_INFO's, whose accepted paths no other arm reaches, and in its `aecp-reboot` every REBOOT, accepted and refused, an ordinary record (#871): that arm alone gives the fixture a reset port, so only there is a REBOOT accepted; every other record is reported by class. The `declaring-outputs` arm's records (#943, below) each count the completions they ran, the testbench's entries of `declaring_outputs.ENTRY` inside the record's span; each that ran one is held at its class's statement, the rest reported, and at each point held complete the pass is refused unless a `declaring-outputs` leg there ran, each with its completion, an answered GET_STREAM_INFO, an accepted SET_STREAM_INFO and a refused one, whose completed paths no other arm reaches. Each leg is held at its own point's statements, 8x8/1if's at 8x8/1if's (THE SHAPES): its long record (`LONG_RECORD_US`) and its paced class (`edit_rows.PACED`, whose point is read by the shape, not by the interface count), and its ordinary record its NEAREST point's `record.aecp`. At each point it is held at (1x1/1if and 8x8/1if) where it runs any leg, the pass is refused unless it runs arm A there, its arm A legs there together ran every group of the arm (`run.all_groups`), and its answering-ports leg there ran `aecp-fanout`'s accepted SET_CONFIGURATION and its SET_STREAM_INFO, as #902 held 1x1/1if; a pass that runs no leg at either is refused. So a pass of 8x8/1if's legs alone is held complete at 8x8/1if, and one that also carries a 1x1/1if leg is held complete there too. At 1x1/1if the answering-ports leg must also have run `aecp-reboot`'s accepted REBOOT and a refused one, and in its `aecp` group a GET_AS_PATH answered SUCCESS with the entries the arm's `path` port answers (#897), an ordinary record held to `record.aecp`: that port reads the window as the product's does and answers `arm_path.ENTRIES` ([`arm_path.py`](arm_path.py)), so the response's control_data_length is `ANSWERED_LENGTH`, 80 (16 and 8 an entry, IEEE 1722.1-2021 7.4.41.2), and that record is the answered GET_AS_PATH's, which no other arm reaches. Any GET_AS_PATH the answering-ports arm answers SUCCESS at another length is refused, and the self-test refuses a build whose answering-ports arm does not put `arm_path.py`'s port in the face's `path` port (`port_findings`). Its planted controls (a group missing, an unpaced edit, an edit, an ordinary and a long record over their records, a labelled arm's record held, arm B's SET_CONFIGURATION or SET_STREAM_INFO missing, an unpaced SET_CONFIGURATION charged as ordinary, a SET_CONFIGURATION over the paced record, a record named by a later record's response, arm B's accepted or refused REBOOT missing, a REBOOT over `record.aecp`, arm B's GET_AS_PATH missing, a GET_AS_PATH over `record.aecp`, a GET_AS_PATH answered SUCCESS with no entries, an 8x8/1if record over its class's record reported rather than held, an 8x8/1if pass missing arm B's SET_CONFIGURATION, a mixed-point pass missing 1x1/1if's arm A and its arm B's SET_CONFIGURATION, the declaring arm's answered GET_STREAM_INFO, accepted SET_STREAM_INFO or refused SET_STREAM_INFO missing, a declaring record that ran no completion counted as the completed path or held, a completed record over `record.aecp`) run in the harness self-test (`load_grade.ceiling_checks`):

```sh
python3 -I tb/verilator/ctrl_service_budget/record_classes.py BUILD/results ...
python3 -I tb/verilator/ctrl_service_budget/record_classes.py --selftest
```


[`mrpdu_grade.py`](mrpdu_grade.py) adds a row to every group that holds its load: each MRPDU a join, periodic or LeaveAll timer owes, against THE TRANSMIT's bound, `CTRL_LOOP_TX_BOUND_MS` as `ctrl_loop.h` derives it (`mrpdu_grade.BUDGET_MS`, never typed; [#894's round 2 ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6871343905), item (b)(i)), where it held it to T_svc before. The row runs from its owner's transmit opportunity to the commit of the owner's frames of the builds after the run-out; another participant's frame in the same builds, or in the same commit, neither times nor ends it. The opportunity is the TICK that ran the timer out, or, where the owner's join timer still runs then, the TICK that runs that out ([#665's ruling of 2026-11-16](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6930885185), Q1: a protocol-mandated wait is not CPU service time; the bound is unchanged). A timer that ends with nothing to send has a build that sends no frame, and no row. The self-test holds a row at the bound within it and one 1 ms over it a miss.
A `notice-retried-<k>` group with no such row fails the run, since its load starts before both points' periodic timers end.
They run in the labelled `answering-later` arm, at each point:

```sh
python3 -B tb/verilator/ctrl_service_budget/run.py --point 1x1 \
  --build-dir /tmp/budget-1x1-notice --variant answering-later --record-budget-findings --record-share-findings
python3 -B tb/verilator/ctrl_service_budget/run.py --point 8x8 \
  --build-dir /tmp/budget-8x8-notice --variant answering-later --record-budget-findings --record-share-findings
```

The arm keeps the face block's stream observation unanswered, as the unmodified fixture has it, until an attempt at or after NOW_MS 3,150 fails.
That attempt calls `retry_port_answers`, whose entry the testbench reports (`ENTRY`), and every later attempt answers zeroed values.
So the port answers just after a retry failed, and the notice's next retry is the backoff's whole 8 ms away (`AECP_RETRY_MAX_MS`), the worst phase the spacing allows; the row starts at that entry.
Each group registers 16 controllers on every interface, the firmware's capacity, so the notice fans out to every registration.
A SET_NAME starts a save, so the store's steps are in flight.
A BIND_RX of STREAM_INPUT 0 leaves its GET_STREAM_INFO notice to the unanswered port, which retries it.
From NOW_MS 3,050 to 60 ms past the answer the group holds `save-starved`'s input: every receive channel at its contract refill rate with its bursts, and a grandmaster change as every pass starts.
So no pass takes nothing, and the retry is taken only in an aged step's pass or in a pass of its own once it is `CTRL_LOOP_RETRY_AGE_MS` past its time.
Group `notice-retried-<k>` binds `k` ms after group 0, eight of them across the retry's spacing, so the answer meets the load's bursts at a different phase in each.
Each channel's longest record under that load is a row too, as in `save-held`, from the mark `notice.load`.
A retried notice later than its bound fails the run whatever the options record (`run.notice_misses`), and the run prints a `NOTICE` line for each, with its time, its recipients and its verdict; the table gives each group's.

`--groups` selects groups and `--jobs` sets how many run at once.
`--fetch-l1` selects the CPU's instruction cache: `split`, the split placement's own (the default); `none`, the cacheless core; or `SETSxWAYS`, a test-only sweep point of 64-byte lines.
So the two commands above give the split cache's arms in [The instruction cache](#the-instruction-cache).
S2's figures in [Results](#results) are the cacheless core's, and their commands add `--fetch-l1 none`.
`--glue` selects the mailbox's hookup: `discrete`, this harness's own (the default, and every figure on this page), or `product`, the soft-core SoC's control host interface window (#1097, [The test SoC](#the-test-soc)).

`--reuse-build` reuses a build only if every input recorded in its `build.json` still has its digest.
The inputs are the checkout's testbench and mailbox sources, every file of the firmware source trees the image is compiled from, the image, its runtime archives, the ROM `.init` files the model reads when it runs, the exported SoC Verilog, the generated two-interface mailbox and the CPU netlist and RAM models.
A changed or missing input, a ROM file that was never recorded, or a recorded key that does not resolve is refused, and the run exits 1.
`--regrade --out DIR` grades the logs already in `DIR`, on a reused build.
Every selected group must have its script and its log there, and its script must be the one the scenario now generates.
Otherwise that group is refused by name and the run exits 1; a partial regrade selects its groups with `--groups`.
So a group whose script is unchanged, on a build that still attests, is regraded from its log rather than run again.

Two labelled arms change test code only, each in a scratch copy of the fixture, and are never the formal measurement:

```sh
python3 -B tb/verilator/ctrl_service_budget/run.py --point 1x1 \
  --build-dir /tmp/budget-1x1-ports --variant answering-ports \
  --groups acmp-cmd,acmp-noresp,acmp-notk,acmp-disc,backlog,backlog-adp,backlog-owed,aecp-fanout \
  --record-budget-findings
python3 -B tb/verilator/ctrl_service_budget/run.py --point 1x1 \
  --build-dir /tmp/budget-1x1-shutdown --variant shutdown-entry --record-budget-findings
```

- `answering-ports` (arm B) makes the four observation ports answer: `stream`, `avb` and `counters` zeroed values, and `path` the shipped datapath's most entries, eight.
  Its `aecp` group, where GET_AVB_INFO, GET_AS_PATH and GET_COUNTERS answer SUCCESS, is one of the load gate's legs at both points (#882).
  All four are contract 2.3's face block, `stream`, `avb`, `path` and `counters` (`aecp_face.c`; `path` since #897): the arm replaces them in the face's ports before the core takes them. `stream`, `avb` and `counters` read no window; `path` ([`arm_path.py`](arm_path.py)) reads what the face's reads, the count and then each entry through the interface's GSI window, each read to the contract's whole bound since this SoC never answers, so the `get_as_path` row times the record of a GET_AS_PATH the product answers.
  Run with `--groups` naming three backlog rows, as S2's runs did, its composed maximum is partial; the 100 MHz runs of section 13 take all four.
- `shutdown-entry` adds the SHUTDOWN path's only input: a poll that calls `adp_mbx_set_enable(false)` once, at NOW_MS 2,500.
  It runs the `adp-shutdown` and `control-shutdown` groups only.
- `answering-later` keeps the face block's stream observation unanswered until an attempt at or after NOW_MS 3,150 fails, then answers (above, "A retried notice under sustained input").
  It runs the `notice-retried-<k>` groups only.
- `answering-every-port` holds every observation port unanswered until the first attempt at or after NOW_MS 3,150 fails, marks every notice the model holds as the first waits, then answers on all of them.
  It runs the `notice-every-<k>` and `notice-burst-<k>` groups only.
- `valid-destinations` (#895) makes the fixture's ACMP source port report each source's destination as the target platform's does: valid once MAAP holds its interface's range, at base + n (Milan v1.2 5.5.4.1).
  Its first group, `srp-talker` ([`talker_window.py`](talker_window.py)), sends a PROBE_TX for every source once MAAP holds the ranges: each is answered SUCCESS, its DA gate opens, and SRP declares its Talker Advertise at once, the row `srp.talker_declare.s<n>` on the source's interface, from the command's commit to SRP's next frame, with a JoinTime's wait (200 ms, IEEE 802.1Q-2018 10.7.4.1), since a declaration leaves at its participant's next transmit opportunity, as the `srp` group's Domain row states. With no Listener the 15 s probe window then closes every gate, and SRP withdraws every Talker.
  Its second group, `srp-talker-loss`, probes every source the same way, then makes each interface lose its range: a peer ANNOUNCEs it from a MAC for which `compare_MAC` is FALSE (IEEE 1722-2016 Table B.7, B.3.6.4), so MAAP restarts on a new range, its DA gate closes, and SRP withdraws that interface's Talkers, the row `srp.talker_loss` from the ANNOUNCE's commit to MAAP's new PROBE and SRP's Leave, with the same wait.
  The new range is declared two nominal longest LeaveAll periods less a JoinTime and THE TRANSMIT's term after the Leave's request, about 29.7 s (#951, #956), so no Advertise follows within the group.
  Its third group, `srp-talker-held`, probes every source the same way, then sends a bridge's Listener Ready for each source's stream (the row `srp.listener_ready.s<n>`), so SRP licenses every source and each build carries every Talker declaration beside a registered Listener, the build THE SHAPES state THE TRANSMIT's costs at (#894's ruling of 2026-11-16 on its round-8 stop, item 3). It then holds a save under every receive channel at its refill rate (`save_window.loaded`), long enough that a LeaveAll timer runs out under the load at 8x8/1if (`mrpdu_grade.py`'s `leaveall` row).
  Those declaration and withdrawal passes are given whole to THE TRANSMIT, so `whole_grade.py` holds them to its stated build cost and `share.py` to the share; arm A's fixture reports no destination, so no arm A group declares a Talker.
- `talker-notices` (#936) is `valid-destinations` with the face block's stream observation answering zeroed values at every attempt, as `answering-ports`' does, so a STREAM_OUTPUT's GET_STREAM_INFO notice is built at its first attempt.
  Its groups, `talker-notice-<k>` ([`talker_notice.py`](talker_notice.py)), register 16 controllers on every interface and start a save, as `notice-retried-<k>` does. Then each times two events on source 0's interface against the asynchronous notifications' 20 ms ([FR_NFR.md 3.4.1](../../../docs/reference/FR_NFR.md#341-control-service-budget-and-normative-timing)), from the event's commit to the last registration's notice:
  - the declaration, a PROBE_TX for source 0 once MAAP holds the ranges, to the later of its response and the notice (`notice.declared`): its DA gate opens, SRP declares the Talker and records the source, the SRP delivery takes the record, the AECP bridge raises the notice and THE RETRY sends it;
  - the withdrawal, a peer ANNOUNCE that takes the range, as in `srp-talker-loss`, to the notice (`notice.withdrawn`).
  Each event comes `k` ms into 130 ms of `notice-retried`'s load: every receive channel at its refill rate with its bursts, the event's own channel from one refill period after it, so its bucket admits the burst whole, and a grandmaster change as every pass starts. SRP's channel carries a Listener Ready for another entity's stream: one for source 0's own would open its DA gate by itself.
  A row over its bound, or with no notice, fails the run whatever its options record (`run.notice_misses`, the row's refusal), and the run prints a `NOTICE` line for each with its event's and its last recipient's commit.

```sh
python3 -B tb/verilator/ctrl_service_budget/run.py --point 1x1 \
  --build-dir /tmp/budget-1x1-talker-notices --variant talker-notices --record-budget-findings --record-share-findings
python3 -B tb/verilator/ctrl_service_budget/run.py --point 8x8-1if \
  --build-dir /tmp/budget-8x8-talker-notices --variant talker-notices --record-budget-findings --record-share-findings
```
- `declaring-outputs` (#943, [`declaring_outputs.py`](declaring_outputs.py)) is `answering-ports` with `valid-destinations`' source port and a stream observation that answers as the face block's does for a declaring STREAM_OUTPUT: word 0's flags, STREAM_DEST_MAC_VALID among them, in a brief observation as in a whole one, with the caller's brief kept. So the AECP bridge completes every whole observation of an output (`ctrl_app_aecp.c`, `output`: its Talker's MAAP address and its Listener's registration), and no brief one. The bridge's ACMP owner is the fixture's, its source port entered through `completion_source`, whose entry the testbench reports: one entry is one completion.
  It runs arm B's AECP groups as `answering-ports` builds them (`aecp`, `aecp-fanout`, `aecp-largest-notice`, `aecp-reboot`), and `aecp-outputs`: once MAAP holds the ranges and 16 controllers are registered on every interface, a PROBE_TX for source 0 whose declared Talker's notice, built whole and completed in THE RETRY's round, reaches every registration (`aecp_outputs.declared`, 20 ms); a Listener Ready for output 0's stream on its interface, so REGISTERING follows; GET_STREAM_INFO of every STREAM_OUTPUT (`aecp_outputs.get_stream_info`); SET_STREAM_INFO refused after its whole observation, NOT_SUPPORTED and ENTITY_LOCKED (`aecp_outputs.set_stream_info`); and, with the egress held (`txready 0`), an accepted SET_STREAM_INFO whose response and notices are more than the AECP ring's room, and a GET_STREAM_INFO behind them, the egress released `HOLD_MS` after it (`aecp_outputs.held_set_stream_info`, `aecp_outputs.held_get_stream_info`).
  Every row is held to its budget, every pass to the share and every round to its stated costs, as in every arm. The run then reads its logs and fails on any of `declaring_outputs.findings`, each printed as a `DECLARING` line: a whole observation of a STREAM_OUTPUT whose record ran no completion, or more than one; any other answered record that ran one (a map edit's, the largest legal command's or a running check's observation is brief); no round of THE RETRY that ran one; and any GET_STREAM_INFO of a STREAM_OUTPUT in `aecp-outputs`, response or notice, without STREAM_DEST_MAC_VALID and its MAAP address, base + n, or with REGISTERING other than output 0's once its Listener is registered, or with REGISTERING_FAILED. The self-test refuses a fixture that clears brief (`declaring_outputs.fixture_findings`) and each planted answer and record (`declaring_outputs.checks`).

```sh
python3 -B tb/verilator/ctrl_service_budget/run.py --point 1x1 \
  --build-dir /tmp/budget-1x1-declaring-outputs --variant declaring-outputs
python3 -B tb/verilator/ctrl_service_budget/run.py --point 8x8-1if \
  --build-dir /tmp/budget-8x8-declaring-outputs --variant declaring-outputs
python3 -I tb/verilator/ctrl_service_budget/record_classes.py /tmp/budget-1x1-armA/results \
  /tmp/budget-1x1-answering-ports/results /tmp/budget-1x1-declaring-outputs/results ...
```

  Its three planted defects, each run on `aecp-fanout` and `aecp-outputs`, must each be caught by its finding with no refusal: the completion never run (`completion-unexecuted`: a record of a whole observation ran none), a brief observation completed (`brief-completed`: the map edits' records ran one) and the completion dearer by a loop of `DEARER` iterations (`completion-dearer`: a held record over `record.aecp`, by `record_classes.py`). Each prints `CONTROL <name> caught`:

```sh
python3 -B tb/verilator/ctrl_service_budget/run.py --point 1x1 \
  --build-dir /tmp/budget-completion-unexecuted --variant declaring-outputs --mutation completion-unexecuted
```

As written, both arms build the split's cache, the arms B and S of [The instruction cache](#the-instruction-cache).
With `--fetch-l1 none` they are S2's arms in [Results](#results).

`--xip` is the labelled hybrid-XIP arm (D3, lane S14): the image's own objects, relinked so that every function past the reset entry executes from the flash window behind the instruction cache.
`rom` keeps the reset entry, F1's flash driver (`nvm_flash_litespi.c`), `.rodata` and the initial values of `.data`.
The driver stays in block RAM, as D3 requires: a CPU fetching from the flash cannot also hold the flash's command master.
The code sits at the first erase block past the product's AEM slot, and the flash device's image is preloaded with it:

```sh
python3 -B tb/verilator/ctrl_service_budget/run.py --point 1x1 \
  --build-dir /tmp/budget-1x1-xip --xip --record-budget-findings
```

The directory has no Makefile on purpose.
The serial sweep discovers every Makefile, and the suite must then be registered in `scripts/suite_durations.py`.
That is a CI change, outside this lane.

## The test SoC

[`split_soc.py`](split_soc.py) builds it; [`build.py`](build.py) links the image and compiles the model.

- **The CPU** is MilanSoC's own VexiiRiscv path: RV32IM, one hart, on the bus clock, `sys`, 100 MHz, the split placement's clock domain (`ctrl_cpu_cd`), with no clock of its own and no crossing ("The CPU clock", above).
  It has the split placement's caches (`milan_soc.ctrl_cpu_args`: the 16 KiB two-way fetch L1 and the coherent 8 KiB data cache), or the `--fetch-l1` selection, where `none` is the CPU cacheless on both sides.
  The DMA port the shipping image has is kept; the split placement's record mover is its only master.
- **The firmware memory** is `milan_soc.add_ctrl_memory`, the split placement's, built from the linked image.
  At `8x8` its plan is held to the ledgered point's tiles, `ctrl_memory.LEDGERED`'s 62.5 RAMB36 (`split_soc.ledgered_plan`; 59.0 until the arms on the size fixture, with GET_AS_PATH's read composed on SRP's Talker declarations, needed 59.5, #897, then each arm's measured tiles: 60.0 with the map edits' commit, #923, 60.5 with the largest legal record's cut on the composed train, its `answering-ports` arm 131,128 B of `rom`, 61.0 with the SRP drain's charge, #977, its `declaring-outputs` arm 133,688 B, then 62.0 and 62.5 with #977's later images, ROM debt owed to the hybrid XIP lane's issue).
  At `8x8-1if` it is held to the one-interface entry's 58.5 (#977: 56.5 for the fixture's own image, 132,816 B of `rom`, and 57.0 for its arms, `declaring-outputs` 133,600 B, then 58.0 and 58.5 with #977's later images, ROM debt owed to the hybrid XIP lane's issue).
- **The mailbox** is this harness's own instance of `KL_mbx` behind `KL_mbx_wb`, with CtrlMailbox's hookup.
  `KL_mbx_wb` reaches it through the split placement's record mover (`milan_soc.CtrlMailboxDma`, #665), whose CSR bank sits where the image addresses it (`ctrl_build.SPLIT_MBX_DMA_BASE`).
  The host-port pads are `KL_mbx`'s side, so the mover's ring accesses are observed with the CPU's; the mover holds each request's fields through its answer, as `KL_mbx_wb` does.
  Its receive and transmit streams, link levels and grandmaster are on pads that [`sim_main.cpp`](sim_main.cpp) drives.
  Every other port is connected as `milan_soc.CtrlMailbox` connects it.
  The publication block's output, `pub_o` (contract 2.2, and from 2.4 with each source's stream_id, `src_sid`), is connected and unread.
  The face block's ports (contract 2.3) come from `milan_soc.ctrl_mailbox_face_ports`, at the build's interface count: its outputs are connected and unread, and its inputs are held idle by name (`split_soc.FACE_IDLE_INPUTS`, refused unless they are exactly the inputs CtrlMailbox holds idle).
  So no window request is answered and each times out, as the split SoC with no datapath fabric sees it.
  The one exception is the commit acknowledgement, `fw_ack_p_i`, which models the slowest datapath the contract allows (`StimulusMailbox.slowest_ack`).
  Each interface's acknowledgement is a one-cycle pulse `FACE_ACK_CYCLES` bus cycles after that interface's `fw_send_o` rises, 64 in contract 2.3 (`ack_cycles`, `sw/mailbox/mailbox.yaml`).
  The datapath's three coalesced change events (`mailbox.yaml` event types 6 to 8: AVB_INFO_CHANGED and AS_PATH_CHANGED an interface each, AMAP_LIVE_WRITE the live map) are on pads too (`split_soc.EVENT_PADS`, #894), idle unless a script pulses one (`datapath <avb|asp|amap> <if>`, `sim_main.cpp`); only the `datapath-events` group does, each kind on every interface eight times, 2 ms apart, so each is its pass's one event and its sink's cost is measured, the cost the rows by every source charge it (`rows_tiers.DATAPATH_US`).
  The firmware waits that bound for it (`mbx_face_commit`, `MBX_FACE_ACK_CYCLES`).
  The bound is read from the generated constant, never restated.
  Before it builds the SoC, the build simulates this acknowledgement against `KL_mbx`'s commit rule, with back-to-back commits on one interface and an overlapping one on the other.
  It refuses the build if the bound is not the firmware's `MBX_FACE_ACK_CYCLES`, or if any commit is not acknowledged by exactly one pulse at the bound (`split_soc.ack_deviations`).
  The build refuses a mailbox instance that leaves a port unconnected: Verilator reports it as PINMISSING, which `-Wno-fatal` would let pass.
  At two interfaces the RTL is `gen_mailbox.py`'s variant, written into the build directory.
- **With `--glue product`** the mailbox is the soft-core SoC's instead, built by [`chi_glue.py`](chi_glue.py) as `milan_soc.add_ctrl_mailbox` builds it (#1097).
  `KL_chi_top` sits behind `milan_soc.CtrlMailbox`, the record mover's operands are in `CtrlMailboxDma`'s bank, and `milan_soc.map_ctrl_chi` maps one slave over the whole 2 MiB window.
  The datapath's side of the mailbox is on the same pads, bound by the same face and acknowledgement, so the scripts and the grading are unchanged.
  The host port is then `KL_mbx`'s own, inside `KL_chi_top`, which the testbench reads through [`observe_product.vlt`](observe_product.vlt) (`observers.host_lines`).
  The image is linked with the mailbox at the window's `milan_soc.CTRL_MBX_BASE` ([`mailbox_at.py`](mailbox_at.py)), and the CSR block's interrupt input is held at 0.
  At 1x1 with `--groups datapath-events`, the product's hookup grades as the default's does: no budget miss, 0 of 117 passes over the per-pass share, the longest of the 69 step passes 18,406 CPU cycles against 18,465, and the three join intervals 188.897 to 190.017 ms against 188.893 to 190.012 ms.
- **The flash** keeps LiteSPI's crossbar, memory-mapped reader and command master, in one CSR bank as `add_spi_flash` builds it.
  Its PHY boundary is staged with `milan_soc.stage_spi_phy`, as `MilanSoC.add_spi_flash` stages every SoC built from it (#814): `SPIPHYStage` costs one more bus cycle each way, two a word in a burst, eight a new burst.
  The serial device is [`fw_service_budget/flash.hpp`](../fw_service_budget/flash.hpp) with that harness's byte timing.
- **timer0** is LiteX's timer.

The linked image is a size fixture.
Its saved-state flash port is compiled against the split SoC's own map ([#665](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6493622258)): `build.flash_map` exports `milan_soc.py --ctrl-mailbox --ctrl-firmware` for the point's config, naming the point's image in place of the one a split config's argv names (`build.split_argv`), and [`gen_flash_port.py`](../../../sw/firmware/ctrl_nvm/plat/gen_flash_port.py) writes the command master's, `timer0`'s and the flash window's addresses from that export's `csr.csv` (`ctrl_srp_image.py --flash-map`).
The SoC places those devices from the same map, its `spiflash` bank laid out as the split SoC's, and refuses a build whose own `csr.csv` places a register the port uses, or the flash window, elsewhere (`split_soc.map_deviations`).
The mailbox's address is still a placeholder, read from the fixture's own sources:

| Device | The image addresses it at | The product SoC maps it at |
|---|---|---|
| Mailbox window | `0x8000_0000` (`ctrl_build.py`, `CTRL_MBX_BASE`) | `0x9010_0000` (`CTRL_MBX_BASE`, `milan_soc.py`) |
| LiteSPI command master | `0xf000_2810` (the generated map) | `0xf000_2810` |
| timer0 | `0xf000_3000` (the generated map) | `0xf000_3000` |
| Flash window | `0x0100_0000` (the generated map) | `0x0100_0000` |

The figures in [Results](#results) and [The instruction cache](#the-instruction-cache) were measured with the flash port on the RV32 stand-ins' placeholders (`ctrl_nvm/test/rv32/generated`: the master at `0xf000_3000`, `timer0` at `0xf000_3800`, the window at `0x2000_0000`).
Each reaches the same kind of device over the same peripheral bus in both maps, and the flash through the product's PHY stage, so the address does not change an access's cost.
`--ctrl-mailbox` leaves the CSR map unchanged ([split control memory](../../../docs/design/SPLIT_CONTROL_MEMORY.md#4-boot-console-and-diagnostics)).

Generated from the 224 KiB regions, the CPU's region check excluded every `rom` address with bit 15 set, and the image faulted ([#791](https://github.com/kebag-logic/milan-fpga/issues/791)).
The split SoC now hands the generator each region as its aligned power-of-two pieces, which decode exactly ([split control memory](../../../docs/design/SPLIT_CONTROL_MEMORY.md#the-cpus-region-decode)).
The default `--cpu-regions cover` builds that shipping list and refuses one that is not its own power-of-two cover, instead of widening it.
Until the fix, the harness handed the generator each region at its power-of-two cover (256 KiB for `rom` and `sram`), and the figures below were measured on that CPU.
The cover and the pieces differ only in address-decode lines, so neither changes timing.
`--cpu-regions as-built` builds the SoC without the region-decode hookup, whose refusals would stop it, so the generator is handed the whole regions: the single-mask decode, which reproduces the fault.

The TSN stack boundary gate finds files of this harness by text, because they name the firmware's tree.
Each is listed in [`ctrl_configs.py`](../../../sw/firmware/ctrl/test/ctrl_configs.py) with its reason.
None is one of the gate's known builders.
No hosted job runs the harness's build, which needs picolibc's and compiler-rt's packages, the patched LiteX tree and Verilator together.

- `build.py`, `scenario.py`, `selftest.py` and `split_soc.py` are in `OUTSIDE`.
  `build.py` hands its image to `ctrl_srp_image.py`, run unchanged at the shapes, interface counts and AECP composition the gate runs it at.
  The `--xip` arm relinks the image's objects through `ctrl_srp_image.link`, with the reset entry copied unchanged and only the linker script edited.
  Its own compiles build the Verilator model.
- `fixture_variant.py` is in `SUITES`: it compiles only in the labelled variant arms, from an edited copy of the size fixture.

A new file here that names the firmware's tree must be listed there too, or the gate refuses it by name.

## Markers and grading

[`scenario.py`](scenario.py) writes each group's script.
Every probe is a `mark`, its stimulus and a bounded wait.
[`grade.py`](grade.py) reads its start and end off the log, as [FR_NFR.md 3.4.1](../../../docs/reference/FR_NFR.md#341-control-service-budget-and-normative-timing) defines them:

- A received frame starts at its receive commit, `KL_mbx_rx`'s header write (RX_HEAD).
  The probe's frame carries a tag, so other frames on the ring are not mistaken for it.
- A commit belongs to the frame whose last byte it follows.
  `KL_mbx_rx` takes no byte of a frame until the previous frame's verdict (`rx_ready_o` only in `RECV_S`), and every commit measured follows its frame's last byte by 4 bus cycles.
  An older frame left without a commit was refused by the filter.
  A held record's commit is the exception: it belongs to the frame its channel holds ([A held record](#a-held-record)).
- A link or grandmaster event starts when its level changes at the mailbox input.
- A timer path starts at its armed deadline: the tick on which NOW_MS reaches it, not the record's posting.
- The test-only SHUTDOWN input starts at the commit of `adp_mbx_set_enable`'s entry.
- A path ends when its last required output is committed: an accepted TX_HEAD write, a TMR_CMD arm or cancel, a publication write or the record's RX_TAIL release.
- A response is matched by its sequence_id and its interface.
- A row that ends at a response states the response it measures ([`answers.py`](answers.py), #882): an AEM, MVU or ACMP response of its command or message type, with its status (IEEE 1722.1-2021 Table 7-141 for AEM and MVU, Table 8-3 for ACMP).
  Its own response, the one answering its sequence_id, must have that type and that status, or the row is an unexpected response and the run fails.
  A row that states a status other than SUCCESS measures a refusal and is named as one, `<row>, refused <status>`, so a refusal is never reported as the path it refuses.
  The run refuses a group with a row that ends at a response and states no type and status, or states a refusal its row does not name.
  Until #882 the `aecp` group's `get_avb_info` row sent GET_AS_PATH (`0x0028`) with descriptor_index 9, which no image has, and timed its NO_SUCH_DESCRIPTOR as GET_AVB_INFO.
  It now sends GET_AVB_INFO (`0x0027`) on AVB_INTERFACE 0 with its four-byte command (IEEE 1722.1-2021 7.4.40.1).
- The rows that measure a refusal: the `aecp` group's unknown command, a reserved command_type under `0x4000` (NOT_IMPLEMENTED; `aecp.c` keeps the field's low 14 bits, so a command at or above `0x4000` is answered under another command_type), `acmp-cmd`'s PROBE_TX (TALKER_DEST_MAC_FAIL: the source has no stream destination in that group, Milan v1.2 Tables 5.42 and 5.43) and GET_TX_CONNECTION (NOT_SUPPORTED, Milan v1.2 5.5.4.4), and in arm A GET_AVB_INFO and GET_COUNTERS.
  Their values come through a window of the face block (`aecp_face.c`), which the test SoC's idle datapath never answers, so arm A refuses each ENTITY_MISBEHAVING once the window read's bound has passed.
  In arm B, whose observation ports answer, both answer SUCCESS.
- A notification fan-out ends at the last required recipient's commit.
  Each recipient is a controller registered for unsolicited notifications on an interface (IEEE 1722.1-2021 7.5.2).
  Each must receive the unsolicited response of the probe's command type and descriptor.
  A missing recipient is refused, and so is the change notified to a controller outside the set; other unsolicited responses do not count.
  Every fan-out is measured with the firmware's registration capacity on every interface (`AECP_REGISTRATIONS`, 16, in `aecp.h`), from a requester outside them, so every registration is a recipient.
  The per-recipient cost is the last recipient's commit less the first's, over the gaps between them.
- A response with frames owed ahead of it requires exactly those responses, by sequence_id and in order, between its input and its own.
- A command the core may take and drop under the load (one behind the owed input) is a path too: a response that never comes is reported as **never answered**, a measured finding with no bound, not a refusal.

Every conversion is one `Grader` method: CPU cycles from bus cycles (times the CPU clock over the bus clock, 50/100 at the product's clocks, rounded up), bus cycles from CPU cycles, and milliseconds from either.
A pass runs from one committed entry of `ctrl_loop_service` to the next.
The testbench runs the pass in which the script ends to its end, so the last run of idle passes holds whole passes only.
A mailbox access is timed at the CPU's load/store bus, from command to response.
Instruction fetches are counted at the CPU's fetch bus, by region.
The testbench also prints, passively, a SPAN line for every call of the saved-state store's boot and service step (entry to the commit of its return address) and a CALL line for every entry of the state port's owners and of the flash port's calls (`build.SPAN_SYMBOLS`, `build.CALL_SYMBOLS`).
This grader reads none of them; [`nvm_split_target`](../nvm_split_target/README.md) grades them.
It prints a SPAN line too for each channel's record and event handler, each module's poll and the centisecond's dispatch, and a CALL line for each event taken and record dispatched: they cut a pass into its parts, so the gate's own legs measure the load gate's stated costs (#665, the [round 26 ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6779973927), items 2 and 3). The graders of the polls, the slices and the rounds read the ones they name.
A SPAN runs from the commit of its function's entry to the first commit of its return address, which is `ra` at the entry ([`spans.hpp`](spans.hpp)).
A function that another one's last jump enters has that one's return address: ACMP's handler of an ADP frame hands the frame to ADP's this way.
So both spans end together, the outer one holds the inner one, and their cycles are not added.
Without the cache a fetch is one word; with it, one 64-byte line refill, whose wait runs to its last beat.
With the split CPU's data cache, loads and stores are counted at its IO bus, which carries every uncached access and so every mailbox access; cached accesses and refills never reach it and are not counted.
The flash window is uncached and not executable, as the product's split CPU has it (`milan_soc.ctrl_uncached_flash`, #665), but in the labelled hybrid-XIP arm, which runs from it.
Before that the window was cacheable in every arm, so on the data-cached CPU the saved-state store read the flash through the cache, which the product never does: its 256-byte read and its buffer met at one cache index, and the line went back and forth for each byte, so one pass in each save took 11.8 ms at 8x8 and 3.8 ms at 1x1.

One phase is one sample.
So each probe also reports a measured bound.
It runs from the start of the pass that was running when the input arrived, or the longest idle pass before it, to the end of the pass that committed the output.
Whatever the input's phase, it is taken by the next pass at the latest, so with the same passes the interval cannot exceed the bound.
Each probe also reports the records ahead of its input: those on its ring (or in the event ring) committed before it and not yet released.

A backlog group's composed window, between its `composed` and `composed_end` marks, carries its row's defined load.
`grade.defined_load` derives that load from the mailbox contract alone, never from the stimulus: each channel's records one instant admits, at the size of the load's frame.
The grader counts the records each receive channel committed in the window, and the GM and LINK events posted.
It refuses the group unless that population is exactly the defined load, so a record the filter refused, a channel left out or one record too many fails the run, and the refusal names the event records held when the window opened.
A backlog window opens only on a drained event ring (`scenario.OPEN_WINDOW`, the native model's `wait events`), and its table gives the records held at its opening.
Its fifteen grandmaster changes arrive 8 bus cycles apart and the source coalesces while its record waits (`mailbox.yaml`, `KL_mbx_evt.sv`), so with k records held only 16 - k + 1 of them commit: the defined load needs a ring the core has drained, which no fixed wait gives a CPU whose pass is longer than that wait.
The self-test counts every window's stimulus against the same loads, restated, so a scenario that drops a channel from its stimulus and from its own declaration together still fails.

The window must also service its load.
For each loaded channel, the window's first and last record are graded from their receive commit to the end of the pass that released them, as the SRP rows end: the handler runs after the release, inside that pass (`ctrl_loop.c`, `service_rx`).
A record no release reached is **never released**: its row carries the time it had waited by the run's end, a lower bound, and fits neither its budget nor its ceiling.
A served record's records ahead are its channel's earlier records not yet released at its commit.
A window that left records unreleased names them, and its passes ran without that work, so its longest pass is a lower bound of a load the firmware did not finish.
The composed maximum is the longest pass over every backlog row's window, each of which committed its defined load (`run.composed_maximum`).
While any of those windows left its load unreleased, the composed maximum is a lower bound.
A run that did not include every backlog row names the rows not run, and its figure is labelled partial: the longest pass of the windows it ran, not the composed maximum.
The longest pass of the windows that released their whole load is reported beside it, labelled as such: it leaves out the windows the firmware never finished, so it is not the composed maximum.

The ceilings are 3.4.1's: ADP 200 ms, a discovery input's ACMP action and ACMP 20 ms, AECP 24 ms, a notification 24 ms, MAAP 50 ms, MRP 20 ms.
Each path's budget is min(T_svc, its ceiling) (`grade.budget_ms`): 20 ms for every family.
A path with a normative wait W, such as SRP's JoinTime, is bounded by W plus its budget, and its ceiling by W plus the ceiling.
A table's verdict is **fits** within the budget, **MISS T_svc** over T_svc but within a looser ceiling (AECP, a notification, MAAP, ADP), and **MISS ceiling** over the ceiling, which is the budget where it is the tighter (SRP, ACMP, a discovery input's ACMP action).

### A held record

A frame its channel's bucket had no token for is held (#917; [MAILBOX_SPLIT.md, The held frame](../../../docs/design/MAILBOX_SPLIT.md#the-held-frame)): `KL_mbx_rx` writes its record past RX_HEAD at its verdict and commits it at the channel's next refill.
The testbench prints the hold as `RXH <cycle> <channel>`, in its commit's place, and the commit as `RXR <cycle> <channel>`, reading `hold_w` and `commit_held_w[c]` passively ([`observe.vlt`](observe.vlt)).
[`held.py`](held.py) credits the commit to the frame that channel holds: never to a frame ended since, which the filter or the bucket refused, nor to another channel's.
A channel holding a record commits it first, after its hold: `KL_mbx_rx` refuses every passing frame of the channel at its verdict while one is held, and a refill commits only a record held in an earlier clock.
So a held-record commit on a channel holding none, a second hold on a channel holding one, a commit later than the held allowance after the frame's last byte, a commit stamped at or before its hold, and any other commit (`RXC`) on the channel while it holds one, a later frame overtaking it, are refused; a held record never committed by the run's end is refused as not served.
Another channel's commit, between the hold and its commit or in the commit's own clock, is that frame's as it would be with nothing held.
The allowance is one refill period of the channel (`mailbox.yaml`) and `T_ingress`, 1 ms ([FR_NFR.md 3.4.1](../../../docs/reference/FR_NFR.md#341-control-service-budget-and-normative-timing)).

Group `aecp-held` measures it at every point.
Just after a refill (NOW_MS 1000, `held.AT_MS`, a refill tick of AECP's bucket), sixteen AECP frames the core takes and drops at once empty the bucket: a message type with no command contract, to this entity as a controller (`aecp.c` ignores it).
Then a READ_DESCRIPTOR finds no token and is held, and two frames follow it, one for another target, which the filter refuses, and one the bucket refuses.
Its path, `aecp.held.read_descriptor`, starts at its frame's last byte (`rxh:<channel>`), so its ingress delay counts against the AECP row's bound, and its row reports that delay and the allowance it was held to.
Its row's figure already contains that delay; [FR_NFR.md 3.4.1](../../../docs/reference/FR_NFR.md#341-control-service-budget-and-normative-timing)'s held margins subtract the held `T_ingress` again on top of the bound, which is conservative.
The self-test plants the attribution before #917, a commit given to the frame whose last byte passed last, and its check "a held record's commit belongs to its own held frame" fails on a frame refused 11 cycles before that commit ([`selftest_held.py`](selftest_held.py)).
It also removes each ordering guard (`held.overtaken`, `held.follows_hold`), and its checks "a commit on the channel holding a record is refused" and "a held record's commit stamped before its hold is refused" fail; two more checks keep another channel's commit, between the hold and its commit and in the commit's clock, credited to its own frame.
Point `8x8-1if` is one interface of the 8x8 shape, the flip's 8x8 measurement point (#665 ruling item 1); `run.py --point 8x8-1if --groups aecp-held` runs the group there.

### What makes a run fail

Beside a path, a pass, a poll or an item over its cost, a run fails on a log that does not prove its figures.

| Missing or odd in a group's log | The run |
|---|---|
| Any line before `SUMMARY`, or one line too many | refuses the log: `SUMMARY`'s `lines=` counts every line the testbench printed |
| A traced call not seen to return, which has no line | refuses the log: `SUMMARY`'s `spans_lost=` counts it |
| `SUMMARY`, or its two counts | refuses the log; `run.py --regrade` prints its figures, for comparison only |
| `RESULT`, or one that is not a completed run | refuses the log |
| An unknown kind of line, or a `SPAN` or `CALL` line without all its fields | refuses the log |
| A committed TX record `KL_mbx_tx.sv` does not send: its length, kind, interface, reserved bits or head | refuses the log |
| A pass's polls that did not return, or that were not entered; no whole polls in the group | fails, named; refuses the log |
| An ACMP timer expiry outside every pass's polls, or with no call of the event handler left to have noted it | fails, named |
| A participant's build or timer whose owner the testbench could not resolve | fails, named |

Three things do not fail a run by themselves:

- A head write that moves nowhere sends no frame, so its time stays in the base.
- The table lists timed-out waits. Each probe is graded separately from its recorded start and end.
- `MODULES`, `CODE` and `FLASH` come after `SUMMARY` and are not counted. No verdict reads them, only the tables.

A line whose digits were changed by hand is not seen: the log has no checksum.
The build requires a distinct entry for each traced function. The trace sees calls that reach that entry. It cannot see inline copies.

## Results

Every figure in this section and in [The instruction cache](#the-instruction-cache) was measured on the firmware of `dev-soft-core` `e76a755a`, before contract 2.3's face block (#665).
PR #792, which brought this harness, and PR #796, which brought the cache, change no firmware source.
In that firmware the size fixture's own observation callbacks (`a_stream`, `a_avb`, `a_counters` and `a_format` in `ctrl_aecp_image.c`) reported unavailable, and AECP opened with no acknowledgement.
At this head the image boots, and the groups run with each face commit acknowledged at the contract's bound ([Run and reproduce](#run-and-reproduce)).
The figures here have not been measured again at this head, apart from the flash's ([Per access and per instruction](#per-access-and-per-instruction) and [The hybrid-XIP arm](#the-hybrid-xip-arm)), and they have no SPI PHY stage (#814).

These are S2's results, on the cacheless core, graded against the T_svc = 10 ms then proposed:

```sh
python3 -B tb/verilator/ctrl_service_budget/run.py --point 1x1 \
  --build-dir /tmp/budget-1x1-none --fetch-l1 none --record-budget-findings
python3 -B tb/verilator/ctrl_service_budget/run.py --point 8x8 \
  --build-dir /tmp/budget-8x8-none --fetch-l1 none --record-budget-findings
```

Arms B and S add `--fetch-l1 none` to their commands in [Run and reproduce](#run-and-reproduce) in the same way.
[The instruction cache](#the-instruction-cache) gives the same groups on the split CPU's cache.
Arm A is the image as linked, the formal measurement.
Arm B is the labelled second arm, whose observation ports answer.
The SHUTDOWN row comes from the labelled `shutdown-entry` arm.
In the path tables a cell is a path's worst measured instance across the groups that measure it, "ms (the pass bound)"; **miss** is over T_svc, **over ceiling** over the 3.4.1 ceiling as well.
A record never released or a command never answered is worse than any time measured, and its cell gives the time it had waited, at least.
Each run writes every path's worst instance, every probe, every composed window, the composed maximum (labelled partial where the run left out a backlog row) and every timed-out wait to its `table.md`, and all of it to `results.json`.

Arm labels: A is arm A, B is arm B, S is the `shutdown-entry` arm; 1 is 1x1 and 8 is 8x8.
T_svc misses, counted per path and per probe instance (a path several groups measure is one path, at its worst; at 8x8 each interface's instance is its own path):

| Arm | Groups | Paths missing T_svc | Probe instances missing T_svc |
|---|---:|---:|---:|
| A1 | 18 | 22 of 81 | 58 of 141 |
| A8 | 17 | 60 of 129 | 102 of 182 |
| B1 | 8 | 18 of 44 | 41 of 68 |
| B8 | 8 | 36 of 68 | 60 of 92 |
| S1 | 2 | 0 of 1 | 0 of 2 |
| S8 | 2 | 0 of 2 | 0 of 3 |

### Per access and per instruction

| Point | CPU cycles per instruction | Fetches per instruction | Mailbox read / write, CPU cycles | BRAM fetch, CPU cycles (max) | sram load/store | CSR | Flash window load | Code fetched, boot / service (largest run) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1x1 | 9.52 | 1.69 | 9 / 9 | 9.09 (303) | 9-10 / 9-10 | 9-10 / 9 | 262.9 mean (138-303) | 11,160 / 42,080 B |
| 8x8 | 9.49 | 1.68 | 9 / 9 | 9.13 (303) | 9-10 / 9-10 | 9-10 / 9 | 262.5 mean (138-303) | 11,396 / 43,060 B |

Every access is timed at the CPU, command to response, in CPU cycles at 50 MHz.
A mailbox access is 9 cycles, 0.18 us; `KL_mbx` itself answered in one bus cycle at that head, and the rest is the clock crossing and the bus.
Since #870 a register read waits one more mailbox clock (a write and a ring read do not), so this harness's `host_cycles` reads 1 to 2 where the fixture's reads 1.
A fetch waits behind a slow flash read, hence the 303-cycle maximum.
Instruction fetches are 85 to 89 % of the CPU's bus transactions in every taking pass.
Their waits sum to 1.59 to 1.64 times each pass's cycles, so more than one fetch is outstanding on average: the cacheless core is fetch-bound.

**With #814's SPI PHY stage.** The table above has no stage between LiteSPI's core and its PHY.
This SoC now stages it as the product does, so these are the cacheless arms again at this head, with the stage and, as a control, without it:

| Point, stage | CPU cycles per instruction | BRAM fetch, CPU cycles (max) | Flash window load | Paths (instances) missing T_svc | Probes refused |
|---|---:|---:|---:|---:|---:|
| 1x1, staged | 9.42 | 9.09 (307) | 266.1 mean (139-307) | 20 of 81 (55 of 141) | 0 |
| 1x1, no stage | 9.42 | 9.09 (303) | 262.9 mean (138-303) | 20 of 81 (55 of 141) | 0 |
| 8x8, staged | 9.39 | 9.13 (307) | 265.8 mean (139-307) | 58 of 127 (100 of 180) | 2 |
| 8x8, no stage | 9.39 | 9.13 (303) | 262.5 mean (138-303) | 58 of 127 (100 of 180) | 2 |

A flash window load costs 3.3 cycles more on average.
A burst continuation, the low end, costs 1 more, and a new burst, the high end, 4 more: the stage's two and eight bus cycles at the 2:1 clock ratio.
A fetch behind a flash read waits as much longer, and no path's verdict moves at either point.
The two probes refused at 8x8 are `srp.domain.if1` (no frame on its channel before its wait ended) and `acmp.tmr_no_adp.if0` (no timer deadline after its mark).
They are refused with and without the stage, and at `dev-soft-core` `5b5f4336` before dev's #814 was merged, where the 8x8 table is byte-identical to the no-stage arm's apart from paths. So they are this line's firmware, not the stage's.

### Passes

| Point, arm | Idle pass, CPU cycles (ms) | Worst pass, CPU cycles (ms), group | Composed maximum, every backlog window, CPU cycles (ms), group | Over the windows that released their whole load only |
|---|---:|---:|---:|---:|
| 1x1, A | 65,703 to 72,632 (1.31 to 1.45) | 1,565,803 (31.32), backlog-adp | at least 1,565,803 (31.32), backlog-adp, a lower bound | 740,260 (14.81), backlog |
| 1x1, B | 65,703 to 232,901 (1.31 to 4.66) | 740,260 (14.81), backlog | partial, 3 of 4 windows (`backlog-adp-refill` not run): 740,260 (14.81), backlog | 740,260 (14.81), backlog |
| 8x8, A | 157,133 to 185,315 (3.14 to 3.71) | 2,989,496 (59.79), acmp-notk | at least 2,209,308 (44.19), backlog-adp-refill, a lower bound | 1,392,016 (27.84), backlog |
| 8x8, B | 157,133 to 293,468 (3.14 to 5.87) | 2,004,666 (40.09), acmp-notk | partial, 3 of 4 windows (`backlog-adp-refill` not run): 1,392,016 (27.84), backlog | 1,392,016 (27.84), backlog |

The composed maximum is the longest pass over every backlog window, each of which committed its row's defined load.
In arm A, the formal measurement, the two bound-talker windows never release SRP's 32 records (see [the load's service](#the-loads-service)), so their passes ran without SRP's work and the composed maximum is a lower bound: at least 31.32 ms at 1x1 and at least 44.19 ms at 8x8.
The last column leaves those windows out; it is labelled, and it is not the composed maximum.
Arm B runs three of the four backlog rows, `backlog`, `backlog-adp` and `backlog-owed`, without `backlog-adp-refill`.
So its figure is partial, over 3 of 4 backlog windows, and is not the composed maximum; each of those three windows released its load, so its two figures are the same.
An idle pass's largest consumers are AECP's two modules, `aecp` 26,497 and `aecp_nvm` 20,254 cycles at 1x1, 73,883 and 20,254 at 8x8, mostly their polls.
The idle range, measured before the testbench ran its last pass to the end, excludes the pass the script's end cut short; at 8x8 it is 3.14 to 3.71 ms (157,133 to 185,315 cycles) in arm A.
The 8x8 link-up pass, 2,004,666 cycles, is lwSRP's `mrp_mad` 473,950, `memset` 361,053, `memcpy` 244,102, the mailbox driver 119,790 and software multiply and divide (`__mulsi3` 111,201, `__udivsi3` 89,954).
In arm B's three backlog windows, and over arm A's windows that released their load, the longest pass at both points is the `backlog` group's: at 1x1, 740,260 cycles of `memset` 278,637, the mailbox driver 141,995, `memcpy` 66,719, AECP 41,029 and ACMP 36,377; at 8x8, 1,392,016 cycles of `memset` 477,042, the mailbox driver 134,267, `memcpy` 132,197, AECP 111,084, ACMP 89,857 and `__mulsi3` 67,272.
Arm A's 1x1 composed maximum and worst pass, `backlog-adp`'s 1,565,803 cycles, is `memset` 984,728, AECP 173,531, the mailbox driver 127,547, ACMP 49,350 and `memcpy` 46,964: after the bind, AECP's retry (see [Findings](#findings)).
Arm A's 8x8 composed maximum, `backlog-adp-refill`'s 2,209,308 cycles, is `memset` 827,831, lwSRP's `mrp_mad` 429,626, AECP 350,539, the mailbox driver 150,636 and `memcpy` 140,364.

### ADP

| Path ([`MAILBOX_SPLIT.md:516-523`](../../../docs/design/MAILBOX_SPLIT.md#service-latency)) | 1x1 ms (bound) | 8x8 if0 / if1 ms (bound) | Accesses in the taking pass, 1x1 / 8x8 (model) |
|---|---:|---:|---:|
| RCV_ADP_DISCOVER -> TMR_DELAY armed | 0.29 (1.63) | 2.57 (9.27) / 2.86 (9.27) | 38 / 73 (31) |
| TMR_DELAY expiry -> ENTITY_AVAILABLE, TMR_ADVERTISE armed | 0.87 (3.57) | 2.64 (9.09) / 3.70 (10.87) | 46 / 47 (39) |
| TMR_ADVERTISE expiry -> TMR_DELAY armed | 0.13 (1.99) | 1.06 (8.28) / 1.37 (4.60) | 9 / 25 (11) |
| GM_CHANGE -> TMR_DELAY armed | 0.10 (1.46) | 2.38 (8.95) / 2.50 (8.95) | 18 / 34 (11) |
| LINK_UP -> TMR_DELAY armed | 0.11 (4.97) | 32.51 (73.31) **miss** / 41.69 (73.31) **miss** | 88 / 345 (11) |
| LINK_DOWN -> timer stopped | 0.08 (5.48) | 18.35 (42.60) **miss** / 26.84 (42.60) **miss** | 33 / 70 (9) |
| SHUTDOWN -> ENTITY_DEPARTING (test-only entry, `shutdown-entry` arm) | 0.58 (1.94) | 0.58 (5.14) / 1.17 (5.14) | 39 / 75 (29) |

### ACMP

| Path ([`MAILBOX_SPLIT.md:666-678`](../../../docs/design/MAILBOX_SPLIT.md#acmp-service-latency)) | A: 1x1 ms (bound) | A: 8x8 if0 / if1 | B: 1x1 | B: 8x8 if0 / if1 | Accesses, A 1x1 / 8x8 (model) |
|---|---:|---:|---:|---:|---:|
| BIND_RX | 1.62 (3.96) | 4.51 (13.22) / 11.36 (31.60) **miss** | 1.62 (3.96) | 4.51 (13.22) / 4.22 (12.59) | 82 / 90 (77) |
| UNBIND_RX | 6.56 (26.86) | 6.75 (27.03) / 19.80 (40.08) **miss** | 1.07 (3.22) | 3.99 (10.46) / 3.95 (12.55) | 119 / 176 (50) |
| GET_RX_STATE | 3.34 (23.10) | 10.96 (30.77) **miss** / 19.79 (39.60) **miss** | 0.96 (2.79) | 4.15 (12.47) / 3.46 (10.05) | 113 / 114 (47) |
| PROBE_TX_RESPONSE | 12.02 (29.87) **miss** | 19.40 (35.12) **miss** / 15.99 (39.22) **miss** | 0.37 (2.46) | 2.95 (11.41) / 3.41 (11.87) | 104 / 102 (32) |
| PROBE_TX | 3.48 (23.02) | 11.17 (30.68) **miss** / 21.02 (54.45) **over ceiling** | 1.51 (3.25) | 1.54 (9.89) / 4.11 (12.26) | 115 / 116 (48) |
| GET_TX_STATE | 6.37 (26.36) | 10.67 (30.66) **miss** / 27.60 (87.09) **over ceiling** | 1.00 (2.72) | 3.52 (11.65) / 3.53 (9.89) | 117 / 115 (48) |
| DISCONNECT_TX | 24.77 (44.77) **over ceiling** | 10.62 (30.62) **miss** / 20.18 (32.59) **over ceiling** | 0.95 (2.67) | 0.96 (6.62) / 4.19 (12.34) | 117 / 115 (48) |
| GET_TX_CONNECTION | 11.08 (26.31) **miss** | 10.63 (30.63) **miss** / 19.70 (39.52) **miss** | 0.95 (2.67) | 3.45 (9.84) / 3.48 (9.85) | 117 / 115 (48) |
| the first TMR_NO_RESP | 5.48 (47.98) | 14.19 (70.11) **miss** / 12.89 (70.11) **miss** | 0.86 (3.03) | 2.53 (13.06) / 1.14 (9.12) | 124 / 113 (35) |
| the second TMR_NO_RESP | 1.64 (21.79) | 4.43 (24.89) / 5.24 (24.89) | 1.19 (3.89) | 1.46 (12.60) / 0.54 (8.12) | 72 / 67 (14) |
| TMR_RETRY | 7.99 (46.72) | 27.14 (76.55) **over ceiling** / 26.21 (76.55) **over ceiling** | 0.19 (3.79) | 3.17 (16.68) / 3.15 (14.68) | 73 / 68 (14) |
| TMR_DELAY | 2.90 (44.04) | 5.69 (38.79) / 8.58 (38.80) | 1.94 (5.06) | 1.70 (9.80) / 1.08 (6.57) | 95 / 93 (35) |
| TMR_NO_TK | 4.57 (22.15) | 15.23 (75.59) **miss** / 5.43 (38.64) | 0.19 (2.31) | 3.63 (9.89) / 3.24 (11.86) | 74 / 93 (14) |
| ENTITY_AVAILABLE from its RX_HEAD (H-DISC) | 10.37 (25.92) **miss** | 27.41 (41.44) **over ceiling** / 29.72 (41.44) **over ceiling** | 0.90 (2.79) | 3.45 (14.07) / 5.76 (14.07) | 104 / 129 (35) |
| ENTITY_DEPARTING from its RX_HEAD (H-DISC) | 25.17 (50.78) **over ceiling** | 45.45 (83.13) **over ceiling** / 47.73 (83.13) **over ceiling** | 0.35 (2.24) | 1.18 (11.76) / 3.46 (11.75) | 98 / 177 (29) |
| TMR_NO_ADP (H-DISC) | 1.91 (22.31) | 8.51 (37.51) / 5.66 (31.48) | 0.99 (3.04) | 4.84 (15.30) / 2.25 (11.98) | 95 / 67 (12) |

The ACMP groups bind a sink, and from then on arm A's AECP retries its change notices every millisecond.
Those groups also run lane F1's first saved-state commit: one erase and 14 page programs (3,336 B) at 1x1, up to 52 (13,256 B) at 8x8, with zero device wait.
The 1x1 first TMR_NO_RESP and ENTITY_DEPARTING cells are the `fixture` group's instances, the worst of their paths.

### AECP

Each row ends at the command's solicited response (H-AECP).
The notification a setter's change causes is the fan-out below.
No row's response status was checked then: three rows measured a refusal, as their labels now say, and at this head every row states its response ([Markers and grading](#markers-and-grading), #882).

| AECP path | 1x1 ms (bound) | 8x8 if0 / if1 ms (bound) | Accesses, 1x1 / 8x8 |
|---|---:|---:|---:|
| READ_DESCRIPTOR type 0, 312 B | 5.14 (6.28) | 6.17 (12.33) / 6.19 (12.34) | 124 / 125 |
| READ_DESCRIPTOR type 1, 106 B | 4.33 (5.47) | 6.09 (11.91) / 6.12 (11.93) | 73 / 80 |
| READ_DESCRIPTOR type 2, 148 B | 4.49 (5.63) | 6.21 (12.03) / 5.54 (11.36) | 83 / 121 |
| READ_DESCRIPTOR type 5, 146 B | 4.49 (5.63) | 6.94 (11.69) / - | 82 / 83 |
| READ_DESCRIPTOR type 6, 146 B | 5.01 (6.15) | 6.28 (12.10) / - | 89 / 90 |
| READ_DESCRIPTOR type 9, 102 B | 4.84 (5.98) | 5.38 (11.20) / - | 78 / 72 |
| READ_DESCRIPTOR type 10, 86 B | 4.79 (5.93) | 6.08 (11.50) / - | 74 / 69 |
| READ_DESCRIPTOR type 12, 72 B | 4.73 (5.87) | 5.30 (11.12) / - | 71 / 65 |
| READ_DESCRIPTOR type 13, 452 B | 6.21 (7.35) | 7.50 (12.92) / - | 166 / 160 |
| READ_DESCRIPTOR type 14, 20 B | 4.03 (5.17) | 5.77 (11.59) / - | 52 / 59 |
| READ_DESCRIPTOR type 15, 20 B | 4.02 (5.16) | 5.09 (10.91) / - | 51 / 52 |
| READ_DESCRIPTOR type 20, 90 B | 4.86 (6.01) | 6.23 (11.69) / - | 75 / 70 |
| READ_DESCRIPTOR type 26, 113 B | 4.95 (6.09) | 5.59 (11.41) / - | 81 / 75 |
| READ_DESCRIPTOR type 36, 82 B | 4.84 (5.98) | 6.26 (11.72) / - | 73 / 71 |
| entity_available | 4.49 (5.63) | 5.00 (11.16) / 5.77 (11.59) | 57 / 51 |
| get_avb_info, as GET_AS_PATH on AVB_INTERFACE 9: refused NO_SUCH_DESCRIPTOR (#882) | 4.51 (5.66) | 5.92 (11.35) / 5.21 (11.03) | 53 / 48 |
| get_configuration | 4.42 (5.56) | 14.82 (27.43) **miss** / 5.69 (11.10) | 53 / 60 |
| get_counters, refused ENTITY_MISBEHAVING (the fixture's counters unavailable) | 4.92 (6.06) | 6.57 (12.39) / 6.21 (12.03) | 86 / 80 |
| get_name | 4.69 (5.83) | 7.05 (12.87) / 5.21 (11.36) | 70 / 99 |
| lock_entity | 3.96 (5.41) | 8.32 (14.50) / 8.19 (14.64) | 66 / 73 |
| MVU GET_MILAN_INFO | 2.50 (3.64) | 3.52 (9.68) / 3.53 (9.35) | 50 / 52 |
| register_unsolicited | 2.48 (3.61) | 5.91 (11.72) / 4.87 (10.68) | 46 / 54 |
| set_name | 4.81 (6.90) | 7.47 (15.08) / 7.52 (15.20) | 106 / 114 |
| unknown_command (`0x7FF0`), refused NOT_IMPLEMENTED | 4.42 (5.56) | 5.65 (11.47) / 5.69 (11.50) | 53 / 54 |
| unlock_entity | 3.95 (5.40) | 5.61 (11.51) / 6.12 (12.56) | 65 / 66 |

### Notification fan-out

The `aecp-fanout` group registers 16 controllers on every interface, the firmware's capacity, and a controller outside them sends each state-changing command the image notifies.
Every fan-out ends at the last of the 16 (1x1) or 32 (8x8) recipients' commits.
Only the first SET of a value notifies, so the sampling rate (the image has one) and the configuration are measured once, on interface 0.

| Fan-out (H-NOTIFY), to the last of every registration | A: 1x1 ms (bound) | A: 8x8 if0 / if1 | B: 1x1 | B: 8x8 if0 / if1 | CPU cycles a recipient, 1x1 / 8x8 if0 |
|---|---:|---:|---:|---:|---:|
| SET_NAME (ENTITY name) | 11.33 (12.98) **miss** | 20.68 (27.82) **miss** / 22.98 (29.45) **miss** | 11.33 (12.98) **miss** | 20.68 (27.82) **miss** / 22.72 (29.51) **miss** | 20,358 / 20,486 |
| SET_CLOCK_SOURCE (CLOCK_DOMAIN 0) | 8.05 (8.92) | 15.09 (19.86) **miss** / 14.79 (19.93) **miss** | 8.05 (8.92) | 15.09 (19.86) **miss** / 14.79 (19.94) **miss** | 12,355 / 12,352 |
| SET_CONTROL (IDENTIFY on, then off) | 7.79 (8.94) | 14.62 (20.46) **miss** / 15.43 (21.29) **miss** | 7.79 (8.94) | 14.62 (20.46) **miss** / 15.64 (19.02) **miss** | 11,859 / 11,870 |
| REMOVE_AUDIO_MAPPINGS (STREAM_PORT_INPUT 0) | 8.58 (9.79) | - / - | 8.58 (9.79) | - / - | 13,396 / - |
| ADD_AUDIO_MAPPINGS (STREAM_PORT_INPUT 0) | 8.57 (9.78) | - / - | 8.57 (9.78) | - / - | 13,274 / - |
| SET_SAMPLING_RATE (AUDIO_UNIT 0) | 7.97 (8.81) | 15.08 (18.86) **miss** / - | 7.94 (8.78) | 12.58 (19.55) **miss** / - | 12,352 / 12,403 |
| LOCK_ENTITY, acquired | 8.20 (9.35) | 16.07 (21.92) **miss** / 16.39 (22.25) **miss** | 8.23 (9.38) | 13.60 (16.54) **miss** / 13.58 (16.52) **miss** | 13,271 / 13,376 |
| LOCK_ENTITY, released | 8.21 (9.36) | 15.64 (21.49) **miss** / 15.74 (21.59) **miss** | 8.20 (9.35) | 15.68 (19.74) **miss** / 15.66 (21.51) **miss** | 13,307 / 13,335 |
| SET_CONFIGURATION | - | - / - | 9.23 (10.02) | 19.79 (27.04) **miss** / - | 11,874 (B) / 11,786 (B) |
| SET_STREAM_INFO (STREAM_OUTPUT 0, its latency) | - | - / - | 11.68 (12.83) **miss** | 22.56 (28.81) **miss** / 32.78 (52.42) **over ceiling** | 21,875 (B) / 22,030 (B) |
| REMOVE_AUDIO_MAPPINGS (STREAM_PORT_OUTPUT 0) | - | - / - | 8.74 (10.00) | 16.80 (21.65) **miss** / 16.73 (23.34) **miss** | 13,364 (B) / 13,415 (B) |
| ADD_AUDIO_MAPPINGS (STREAM_PORT_OUTPUT 0) | - | - / - | 8.75 (10.00) | 15.08 (22.40) **miss** / 15.02 (22.34) **miss** | 13,271 (B) / 13,376 (B) |
| BIND_RX -> its GET_STREAM_INFO notice | - | - / - | 14.80 (15.95) **miss** | 25.79 (29.12) **over ceiling** / 28.92 (34.78) **over ceiling** | 18,358 (B) / 18,359 (B) |

- In arm A as measured (firmware `e76a755a`), the fixture's stream observation reported unavailable, so the image refused SET_CONFIGURATION and SET_STREAM_INFO (ENTITY_MISBEHAVING), and an output map edit, and never sent BIND_RX's GET_STREAM_INFO notice: AECP retried it every millisecond.
  Those paths are arm B's.
- At 8x8 the image's input maps have capacity 0, so only an output map edit can change a map, in arm B.
- Over every fan-out measured, on every interface, a recipient costs 11,786 to 22,030 CPU cycles (11,818 to 20,486 in arm A).
  SET_NAME's notice carries the 64-byte name and costs 20,358 to 20,486; in arm B SET_STREAM_INFO's costs 21,875 to 22,030 and BIND_RX's GET_STREAM_INFO notice 18,358 to 18,475; every other fan-out costs 11,786 to 13,440 (11,818 to 13,440 in arm A).
- The 16 recipients at 1x1 take 7.77 to 14.80 ms (7.77 to 11.33 in arm A), and the 32 at 8x8 take 12.39 to 32.78 ms (12.39 to 22.98 in arm A).
  A SET_CONTROL cell is the worse of its two fan-outs, identify on and identify off; the better ones, 7.77 ms at 1x1 and 12.39 ms on 8x8 interface 0, set the low ends.

### REBOOT

The `aecp-reboot` group ([`reboot_group.py`](reboot_group.py), #871) runs in the answering-ports arm alone, whose image gives AECP a reset port as the platform's does (`build.VARIANTS`); the unmodified fixture has none, so its REBOOT is NOT_IMPLEMENTED.
It registers 16 controllers on every interface, then sends on each interface a REBOOT short of Figure 7-68's four bytes, one of a STREAM_INPUT, one of ENTITY 1, and one of ENTITY 0 under another controller's lock, then on interface 0 the accepted REBOOT, answered and notified to every registration.
That is the group's last command: no command is taken after its SUCCESS.
`record_classes.py` holds every REBOOT record as an ordinary AECP record, `record.aecp`, and refuses a pass whose answering-ports leg at 1x1/1if ran no accepted REBOOT or no refused one.

| REBOOT record, by the rule (CPU cycles) | 1x1/1if, held at 240 us | 8x8/2if, held at 265 us |
|---|---:|---:|
| SUCCESS (accepted, its notice owed) | 125 (11,467) | 95 (8,664) |
| ENTITY_LOCKED | 115 (10,511) | 115 (10,742), 115 (10,658) |
| BAD_ARGUMENTS (short) | 105 (9,870) | 115 (10,727), 110 (10,033) |
| NO_SUCH_DESCRIPTOR (ENTITY 1) | 100 (9,407) | 110 (10,007), 105 (9,724) |
| NOT_SUPPORTED (STREAM_INPUT) | 100 (9,291) | 105 (9,876), 105 (9,973) |

At 8x8/2if the figures are interface 0's, then interface 1's.

### SRP and MAAP

| SRP and MAAP path | 1x1 ms (bound) | 8x8 if0 / if1 ms (bound) | Accesses, 1x1 / 8x8 |
|---|---:|---:|---:|
| SRP startup declarations (LINK_UP) | 4.44 (4.97) | 15.79 (18.01) **miss** / 13.25 (33.17) **miss** | 88 / 124 |
| SRP Listener Ready RX (registrar; the fixture grants no licence) | 2.77 (2.77) | 9.11 (12.34) / 8.33 (9.56) | 29 / 36 |
| SRP malformed MRPDU discard | 2.15 (2.15) | 7.70 (11.04) / 5.69 (9.17) | 35 / 36 |
| SRP Domain RX -> declarations (W = JoinTime 200 ms) | 4.93 (7.07) | 14.28 (20.31) / 8.17 (21.00) | 78 / 142 |
| MAAP first PROBE (LINK_UP) | 0.90 (4.97) | 18.49 (38.98) **miss** / 17.04 (39.82) **miss** | 88 / 178 |
| MAAP PROBE retransmission (the worse of two) | 1.86 (3.92) | 3.78 (10.89) / 2.96 (9.41) | 37 / 44 |
| MAAP last PROBE retransmission | 1.24 (4.23) | 3.92 (8.86) / 2.64 (9.41) | 64 / 65 |
| MAAP ANNOUNCE | 1.50 (4.23) | 4.17 (8.86) / 2.90 (9.41) | 64 / 65 |
| MAAP conflicting PROBE -> DEFEND | 0.71 (2.02) | 1.72 (8.05) / 1.97 (8.23) | 47 / 48 |

The Talkers SRP keeps for StreamIDs no binding holds (#969; `srp_mbx.c` `keep_talker`, `count_kept`) run in a group
of their own, `srp-kept` ([`kept_window.py`](kept_window.py)), in arm A at every point. On every interface it
declares every STREAM_INPUT's Talker Advertise in one MRPDU before any binding (the fixture binds none), so each is
kept; one of them leaves, and past its leave timer a receive of one stream more than the inputs counts the kept
again after the block's return, keeps one in the freed place and refuses the rest past the bound; the LeaveAll
timer then runs out with the kept present: the LeaveAll itself carries none of them (its txLA! takes each, observed
and not declared, to LO with only an optional [s], IEEE 802.1Q-2018 Table 10-3), and the next MRPDU answers it with
In for each from LO (s, 10.7.6.5), the build that encodes the kept values (2 values at 1x1, 9 at 8x8, both
measured); `mrpdu_grade.py`'s LeaveAll row grades the LeaveAll's owner and deadline. After a link down and up, a
reset, every input's Talker Failed in one MRPDU is kept. Beside it on the same image, `srp-bound`
is the bound path the base has: every input bound to its own stream through BIND_RX and the talker's
PROBE_TX_RESPONSE, then the same MRPDU, as a bridge re-declares the bound Talkers after any LeaveAll.

A record that registers more than one or two Talkers is past `CTRL_LOOP_SRP_UNIT_US`, on that bound path as for the
kept ones. That cost was owed to [#977](https://github.com/kebag-logic/milan-fpga/issues/977) (the owner's ruling on
#969, 2026-11-22, [amended 2026-11-23](https://github.com/kebag-logic/milan-fpga/issues/969#issuecomment-7116192252)),
and #977 charges it: the drain charges each record the unit plus `CTRL_LOOP_SRP_REG_US` for each Talker value its
frame carries. [`kept_grade.py`](kept_grade.py) owes nothing and holds both groups to every condition, each breach a
finding by name: both groups' logs are present and finished (no incomplete simulation, trap or bus error); every
probe the point makes is marked, none other, and each has its record, its dearest within its charge
(`poll_grade.record_limits`, from the group's own tagged frames, the record its own handler's span); every kept record
costs no more than the bound record of its own interface on the same image within the measurement rule's 5 %
(`record_classes.rule`; kept <= bound x 1.05), that record present, printed with both figures and the margin; no work
pass of either group is over THE SHARE, nor any idle run's longest pass; every pass of both given whole to THE
TRANSMIT's build, and every build of one MRPDU, is within its stated cost. A tier-2 slice of THE TRANSMIT's build is a
build of one's only where `whole_grade.held` itself classes its pass so, by the pass's start (its round idle, not an
aged step, at most one SRP frame); with nothing owed every slice over the slice stays a failure, a build of one's, one
whose round did work or that is an aged step's, and a pass given whole to the build. THE SHARE is read from the logs
graded, never from a result file beside them, so a stale, empty or absent `<group>.json` neither clears nor hides it.
`run.py` gives its STATED and SHARE lines the same grade (`kept_grade.Disposition`, which owes nothing), and one of
the two groups graded alone is a finding. `--selftest` breaks each condition in synthetic logs at 1x1/1if, through
`held`, `Disposition` and the standalone entry point (33 checks), and each must be the finding it names: a record over
its charge, a record whose tagged frame carries Talker values charged them (held at that charge, one cycle more a
finding), kept 4 % over bound holds and 6 % over breaks, kept exactly bound + 5 % (105,000 against 100,000) holds and
one cycle more breaks, a pass of either group over THE SHARE and a build of one over its stated cost are findings,
nothing owed, and a pass given whole to THE TRANSMIT's build over the slice, a bound build of one over it whose round
did work or that is an aged step's, and a build of one as long as a pass given whole each keep their slice lines
failing (`run.py`'s own STATED lines).

### Backlog rows

Every backlog group's composed window carries every receive channel's admitted burst at once and fifteen grandmaster changes, alternating the interfaces.
The row's own channel carries the row's records: ACMP 12 in `backlog` and `backlog-owed`, ADP 8, or 11 with the refill leg, which fills the ADP ring's room.
Each row's input is the last of its own channel's records but the owed row's, which has the rest of the ACMP ring's admitted burst behind it.

- ADP: ENTITY_DISCOVERs; ACMP: GET_RX_STATEs to sink 0; AECP: READ_DESCRIPTORs; SRP: a bridge's Listener Ready.
- MAAP: a bridge's PROBE of each interface's announced range, so the range filter passes it and the entity DEFENDs it (IEEE 1722-2016 B.3.6.6).
  The groups wait for MAAP's ANNOUNCE first.

What arrives at once is bounded by each channel's token bucket and ring (`KL_mbx_rx.sv`): the bucket starts full, passes its burst back to back and then refills one record per period, and the ring holds a fixed number of records of each size.

| Channel | Burst | Refill | Ring room, records of the load's frame | Offered at once | Bound? |
|---|---:|---:|---:|---:|---|
| adp | 8 | 1 per 10 ms | 11 (23 words each) | 8 | no: observed at the burst |
| aecp | 16 | 1 per 5 ms | 30 (17 words each) | 16 | no: observed at the burst |
| maap | 8 | 1 per 20 ms | 7 (17 words each) | 7 | yes: the ring is full |
| srp | 32 | 1 per 2 ms | 60 (17 words each) | 32 | no: observed at the burst |
| acmp | 16 | 1 per 5 ms | 12 (20 words each) | 12 | yes: the ring is full |

So the event ring, the ACMP ring and the MAAP ring are at their room: a bound.
The ADP, AECP and SRP rings are offered their burst, which is fewer records than they hold.
Under sustained arrivals the bucket keeps admitting one record per period, so those rings can hold more: their rows are observed at the burst, not bounded by it.
`backlog-adp-refill` measures that for the bound-talker row: the burst, then one more ENTITY_DISCOVER per refill period, up to the ring's room, then the input.

| Backlog row ([`MAILBOX_SPLIT.md:773-778`](../../../docs/design/MAILBOX_SPLIT.md#acmp-service-latency)) | Desk bound, accesses IF=1 / IF=2 | A: 1x1 ms (bound) [records ahead] | A: 8x8 | B: 1x1 | B: 8x8 |
|---|---:|---:|---:|---:|---:|
| an event behind 15 others | 10,569 / 13,287 | 15.49 (29.11) **miss** [15 ahead] | 44.65 (73.70) **miss** [16 ahead] | 15.49 (29.11) **miss** [15 ahead] | 44.65 (73.70) **miss** [16 ahead] |
| an ACMP command behind a full acmp ring | 38,753 / 48,719 | 63.30 (70.05) **over ceiling** [11 ahead] | 108.71 (120.30) **over ceiling** [11 ahead] | 63.30 (70.05) **over ceiling** [11 ahead] | 108.71 (120.30) **over ceiling** [11 ahead] |
| an ENTITY_AVAILABLE behind the adp ring at its burst (observed) | 77,506 / 97,438 | 67.93 (81.83) **over ceiling** [7 ahead] | 83.51 (107.83) **over ceiling** [7 ahead] | 36.72 (47.10) **over ceiling** [7 ahead] | 55.79 (76.28) **over ceiling** [7 ahead] |
| the same, its bucket refilling up to the ring's room (observed) | - | 88.33 (107.65) **over ceiling** [4 ahead] | 118.81 (156.29) **over ceiling** [6 ahead] | - | - |
| a response with 7 frames owed ahead of it | 31,707 / 39,861 | 126.29 (130.31) **over ceiling** [7 ahead] | 161.10 (170.62) **over ceiling** [7 ahead] | 126.28 (130.30) **over ceiling** [7 ahead] | 161.10 (170.62) **over ceiling** [7 ahead] |
| an ACMP command behind the owed input, the worst of four | - | at least 363.98, **never answered** [8 ahead] | at least 860.00, **never answered** [9 ahead] | at least 363.98, **never answered** [8 ahead] | at least 860.00, **never answered** [9 ahead] |
| the owed response, from the moment the room returns | - | 66.29 | 101.10 | 66.28 | 101.10 |

The desk bounds charge every pass with every term at once, at a full ring of the smallest records.
"Records ahead" is the backlog in the input's own ring (for the event row, the event ring) when it arrived.
At 8x8 the event ring was full (16 records) when the LINK change occurred, so the event waited for room, which 3.4.1 counts.
The owed-frame row fills the ACMP transmit ring with the egress held, then owes eight more responses while the load arrives: seven commands, the probe and four more behind it.
Its response follows exactly the seven owed responses, 0x7380 to 0x7386 in order, at both points and in both arms.
The four commands behind it are each a path: at 1x1 none is ever answered, in either arm (at least 363.98 ms by the run's end); at 8x8 0x7390 and 0x7392 are answered after 176.52 and 188.27 ms, and 0x7391 and 0x7393 never are (at least 860.00 ms).
On the `backlog` group's interface 0 the event row's LINK_DOWN arrives with the load, so MAAP and SRP on that interface take their records with the link down.

### The load's service

Each loaded channel's first and last record of a composed window, from its commit to the end of the pass that released it, at its worst over the groups [records ahead of it]:

| Record released under the composed load (commit to the end of its releasing pass) | A: 1x1 ms | A: 8x8 if0 / if1 | B: 1x1 | B: 8x8 if0 / if1 |
|---|---:|---:|---:|---:|
| ADP, first record | 18.69 **miss** [0 ahead] | 27.41 **miss** [0 ahead] / - | 14.80 **miss** [0 ahead] | 27.41 **miss** [0 ahead] / - |
| ADP, last record | 101.25 **miss** [4 ahead] | 137.94 **miss** [6 ahead] / 88.96 **miss** [7 ahead] | 51.03 **miss** [7 ahead] | 72.71 **miss** [7 ahead] / 88.96 **miss** [7 ahead] |
| ACMP, first record | 18.70 **miss** [0 ahead] | 27.36 **over ceiling** [0 ahead] / - | 14.76 **miss** [0 ahead] | 27.36 **over ceiling** [0 ahead] / - |
| ACMP, last record | 141.21 **over ceiling** [11 ahead] | 177.90 **over ceiling** [11 ahead] / - | 69.99 **over ceiling** [11 ahead] | 118.96 **over ceiling** [11 ahead] / - |
| AECP, first record | 18.73 **miss** [0 ahead] | 27.40 **over ceiling** [0 ahead] / - | 14.80 **miss** [0 ahead] | 27.40 **over ceiling** [0 ahead] / - |
| AECP, last record | 417.50 **over ceiling** [15 ahead] | - / 510.22 **over ceiling** [15 ahead] | 155.13 **over ceiling** [15 ahead] | - / 224.97 **over ceiling** [15 ahead] |
| MAAP, first record | 18.72 **miss** [0 ahead] | 27.39 **miss** [0 ahead] / - | 14.79 **miss** [0 ahead] | 27.39 **miss** [0 ahead] / - |
| MAAP, last record | 81.55 **over ceiling** [6 ahead] | 103.71 **over ceiling** [6 ahead] / - | 51.01 **over ceiling** [6 ahead] | 88.94 **over ceiling** [6 ahead] / - |
| SRP, first record | at least 628.32, **never released** [0 ahead] | at least 658.79, **never released** [0 ahead] / - | 84.11 **over ceiling** [0 ahead] | 143.91 **over ceiling** [0 ahead] / - |
| SRP, last record | at least 628.30, **never released** [31 ahead] | - / at least 658.77, **never released** [31 ahead] | 186.48 **over ceiling** [31 ahead] | - / 340.85 **over ceiling** [31 ahead] |

SRP's records, per window:

| Arm, group | SRP first record ms | SRP last record ms |
|---|---:|---:|
| A1 backlog | 84.11 | 158.92 |
| A1 backlog-adp | at least 567.97, never released | at least 567.95, never released |
| A1 backlog-adp-refill | at least 628.32, never released | at least 628.30, never released |
| A1 backlog-owed | 65.97 | 182.69 |
| A8 backlog | 131.25 | 278.54 |
| A8 backlog-adp | at least 583.54, never released | at least 583.52, never released |
| A8 backlog-adp-refill | at least 658.79, never released | at least 658.77, never released |
| A8 backlog-owed | 143.91 | 340.85 |
| B1 backlog | 84.11 | 158.91 |
| B1 backlog-adp | 67.68 | 186.48 |
| B1 backlog-owed | 65.96 | 182.68 |
| B8 backlog | 131.25 | 278.54 |
| B8 backlog-adp | 131.11 | 334.69 |
| B8 backlog-owed | 143.91 | 340.85 |

Every window committed exactly its defined load (the run refuses one that did not), and these released it:

| Arm, group | Composed population committed (records; events) | Window, ms | Load released | Longest pass in it, CPU cycles (ms) |
|---|---|---:|---|---:|
| A1 backlog | adp 8, acmp 12, aecp 16, maap 7, srp 32, GM 15, LINK 1 | 162.91 | yes | 740,260 (14.81) |
| A1 backlog-adp | adp 8, acmp 12, aecp 16, maap 7, srp 32, GM 15 | 567.99 | no: srp 32 never | 1,565,803 (31.32), a lower bound |
| A1 backlog-adp-refill | adp 11, acmp 12, aecp 16, maap 7, srp 32, GM 15 | 628.34 | no: srp 32 never | 1,531,355 (30.63), a lower bound |
| A1 backlog-owed | adp 8, acmp 12, aecp 16, maap 7, srp 32, GM 15 | 364.03 | yes | 582,677 (11.65) |
| A8 backlog | adp 8, acmp 12, aecp 16, maap 7, srp 32, GM 15, LINK 1 | 608.76 | yes | 1,392,016 (27.84) |
| A8 backlog-adp | adp 8, acmp 12, aecp 16, maap 7, srp 32, GM 15 | 583.56 | no: srp 32 never | 2,208,710 (44.17), a lower bound |
| A8 backlog-adp-refill | adp 11, acmp 12, aecp 16, maap 7, srp 32, GM 15 | 658.81 | no: srp 32 never | 2,209,308 (44.19), a lower bound |
| A8 backlog-owed | adp 8, acmp 12, aecp 16, maap 7, srp 32, GM 15 | 860.05 | yes | 1,111,766 (22.24) |
| B1 backlog | adp 8, acmp 12, aecp 16, maap 7, srp 32, GM 15, LINK 1 | 162.91 | yes | 740,260 (14.81) |
| B1 backlog-adp | adp 8, acmp 12, aecp 16, maap 7, srp 32, GM 15 | 195.37 | yes | 645,058 (12.90) |
| B1 backlog-owed | adp 8, acmp 12, aecp 16, maap 7, srp 32, GM 15 | 364.03 | yes | 582,392 (11.65) |
| B8 backlog | adp 8, acmp 12, aecp 16, maap 7, srp 32, GM 15, LINK 1 | 608.76 | yes | 1,392,016 (27.84) |
| B8 backlog-adp | adp 8, acmp 12, aecp 16, maap 7, srp 32, GM 15 | 555.84 | yes | 1,111,647 (22.23) |
| B8 backlog-owed | adp 8, acmp 12, aecp 16, maap 7, srp 32, GM 15 | 860.05 | yes | 1,111,766 (22.24) |

## Findings

**The rows miss T_svc, so this lane stops** ([owner decision D4](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6409738976)).

- Per-pass CPU work, not mailbox accesses, sets the time.
  The 1x1 worst pass makes 365 mailbox accesses, about 3,300 of its 1,565,803 cycles.
  [`MAILBOX_SPLIT.md:773-778`](../../../docs/design/MAILBOX_SPLIT.md#acmp-service-latency) allows each row 0.10 to 0.94 us an access to fit T_svc.
  The measured access is 0.18 us, inside every allowance but the full-ADP-ring row's; the passes around the accesses are 1.3 to 60 ms.
- The single passes break the [#397 one-hart rule](https://github.com/kebag-logic/milan-fpga/issues/397#issuecomment-5857491046).
  A pass is the loop's only opportunity to take an input, and the smallest deadline every duty shares is T_svc.
  In arm A, the formal measurement, the composed maximum is at least 31.32 ms at 1x1 and at least 44.19 ms at 8x8: a lower bound, because those passes ran in windows whose SRP load is never released.
  Arm B runs three of the four backlog rows, `backlog`, `backlog-adp` and `backlog-owed`, without `backlog-adp-refill`, and each released its load.
  Over those three windows its longest pass is 14.81 and 27.84 ms, the same as over arm A's released windows only: a partial figure, not the composed maximum.
  Its 8x8 link-up pass is 40.09 ms.
- **The baseline for S2b and S2c** is arm A's composed maximum over every backlog window: at least 1,565,803 cycles (31.32 ms) at 1x1 and at least 2,209,308 (44.19 ms) at 8x8, compared window by window in [the load's service](#the-loads-service).
  The figure over the released windows only is no baseline: a change that lets SRP be served in `backlog-adp` adds that window to it, so its before and after would cover different windows.
  Nor is a partial figure: a re-measure that leaves out a backlog row names it, and its figure covers fewer windows than the baseline.
  The [later owner decision](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6421463860) puts the instruction cache (S2c) before firmware-only tuning (S2b).
- An input waits for the pass that is running and then for the pass that takes it.
  So T_svc needs every pass well under 5 ms.
  At 8x8 the idle pass is already 3.1 to 3.7 ms, and LINK_UP, LINK_DOWN, SRP's startup and MAAP's first PROBE miss outright.
- **SRP is starved while the passes are longer than the TICK.**
  `srp_mbx.c:441-451` (`rx_order_ready`) lets SRP take a record only when no tick is owed and no event is pending.
  The mailbox posts a TICK every 10 ms, so a pass longer than 10 ms always leaves one pending, and SRP takes nothing.
  In arm A's `backlog-adp` and `backlog-adp-refill`, after the bind, every pass is over 10 ms: none of SRP's 32 records is released in windows of 568 to 659 ms, at both points.
  Where SRP is served its first record waits 66 to 144 ms and its 32nd up to 341 ms, against MRP's 18 ms ceiling, in both arms.
- **At tsn-c-stack `70936b77` the ACMP core dropped the commands it could not owe.**
  The ring admits 12 GET_RX_STATEs, but the core holds at most `ACMP_OWED_MAX` = 8 responses (tsn-c-stack `acmp.h`; at `70936b77` `room()` counted a busy drop).
  With the egress held and eight responses owed, the core at that pin took the commands behind and never answered them.
  At 1x1 none of the four commands behind the owed input was ever answered, in either arm; at 8x8 two of the four were, after 176.52 and 188.27 ms, and two were not. Their controller saw no response, and its 200 ms ACMP timeout (Milan v1.2 Table 5.26) expired.
  Since `715589c` the core declines those commands instead (tsn-c-stack#26, ACMP-12), and the ACMP adapter keeps each and offers it again once a frame leaves (`acmp_mbx.h`, THE KEPT COMMAND): PR #892 records every command behind the owed input answered at both points with `715589c`, against none at 1x1 and two of four at 8x8 at `70936b77`.
- **Notification fan-out costs a recipient 11,786 to 22,030 CPU cycles** (11,818 to 20,486 in arm A), so 16 registrations take 7.77 to 14.80 ms at 1x1 (7.77 to 11.33 in arm A) and 32 take 12.39 to 32.78 ms at 8x8 (12.39 to 22.98 in arm A).
  SET_NAME misses T_svc at both points, and at 1x1 so do arm B's SET_STREAM_INFO (11.68 ms) and BIND_RX's GET_STREAM_INFO notice (14.80 ms).
  Every fan-out misses it at 8x8, and there BIND_RX's GET_STREAM_INFO notice (25.79 and 28.92 ms) and SET_STREAM_INFO on interface 1 (32.78 ms) are over the 24 ms ceiling (arm B).
- **For D4 (a), a per-pass cap**, the measured consumers are, in order:
  - `memset` and `memcpy`, byte loops on RV32I: each AECP response zeroes its 1,514-byte frame (`aecp.c:66`) and the 1,476-byte payload in it (`aecp_commands.c:593`), and a 1x1 READ_DESCRIPTOR pass spends 153,929 to 156,240 cycles (3.1 ms) in `memset`;
  - lwSRP's link reset and declarations (`mrp_mad`), 474,000 cycles in the 8x8 link-up pass and 430,000 in the 8x8 composed passes;
  - AECP's two modules (mostly their polls), about 47,000 cycles of every 1x1 pass and 94,000 at 8x8;
  - each fan-out's notices, one a recipient in one pass (`aecp.c`, `transmit`), 11,786 to 22,030 cycles each (11,818 to 20,486 in arm A);
  - software multiply and divide, the RV32I core having no M extension.
  A cap that keeps passes under the TICK also ends SRP's starvation.
- **For D4 (b), the admitted backlog** ([Backlog rows](#backlog-rows)):
  - The event ring (16 records), the ACMP ring (12 GET_RX_STATEs) and the MAAP ring (7 MAAPDUs) take their room at once, so those backlogs are bounds.
  - The ADP, AECP and SRP buckets admit 8, 16 and 32 records at once, of the 11, 30 and 60 their rings hold, and then one more every 10, 5 and 2 ms.
    Their backlog under sustained arrivals is not bounded by the burst; the rows measured at the burst are observations.
  - The loop takes at most two records of a channel a pass (`ctrl_loop.c`, `service_rx`): the composed windows release two ADP, ACMP and MAAP records a pass, one AECP record, and two SRP records only in the passes where SRP is ready for them.
    Each record ahead of an input therefore costs up to a whole pass, and the last record of every loaded channel misses T_svc (the load's service).
  - So a smaller ring or bucket removes whole passes from the ring rows, but no row fits T_svc while one pass can exceed it.
    The refill leg shows the other side: its input arrives behind 4 records instead of 7, but during the longest passes, and takes 88.33 ms against 67.93.
  - The ACMP ring's room (12) exceeds the core's owed responses (8): with the egress held, the difference was dropped at tsn-c-stack `70936b77`; since `715589c` it is declined and kept (THE KEPT COMMAND).
- **The fixture's AECP retried every millisecond.**
  For each pending change notice, `aecp.c:535-569` builds the response and, when the observation port reports unavailable, sets `retry_at = a->now + 1u`.
  The fixture's ports always reported unavailable (firmware `e76a755a`), so after a bind every pass rebuilt the notices: up to 1.57 M cycles, 31 ms, at 1x1.
  Arm B, whose callbacks answered, took the same H-DISC paths in 0.35 to 0.99 ms at 1x1, its bound-talker row in 36.72 ms against arm A's 67.93, and served SRP in every window.
  The retry has no backoff, so a real port that reports unavailable would do the same.
  At this head those ports are the face block's window reads, which this SoC never answers, so they report unavailable too, each after its bounded wait.

**D5, the smaller core** (deferred until after the flip): the shipping core already misses at both points, so a slower core would miss by more until S2b's per-pass cap lands.

**D3, the hybrid XIP split:**

- A fetch from block RAM costs 9.1 CPU cycles.
  A read through the flash window costs 138 to 303, 263 on average: about 15 to 29 times a block RAM fetch, on the 1x SPI the product configures.
  #814's stage makes that 139 to 307, 266 on average ([Per access and per instruction](#per-access-and-per-instruction)).
  The low end is a burst continuation, the nearest to straight-line fetch from flash.
- The core is fetch-bound, so code executing from flash would run roughly that much slower: no path inside T_svc can be fetched from flash.
- The image fetches 11,160 B of code before the mailbox opens (11,396 B at 8x8) and at least 42,080 B after it (43,060 B at 8x8), of 85,912 and 87,596 B of `.text`.
  The service figure is the largest single run, so it is a lower bound for the hot set S14 must keep in block RAM.

**Defects the measurement found**, each for its own issue:

1. **The split image cannot run on the CPU the split SoC builds** ([#791](https://github.com/kebag-logic/milan-fpga/issues/791)).
   The generator decodes a region whose size is not a power of two wrongly.
   For the 224 KiB `rom` at 0 its fetch and load checks are `(address & 0xfffc8000) == 0`, which excludes every address with bit 15 set.
   In the firmware of `e76a755a`, the image's first call above 0x8000 (`jal aecp_image_load`, 0x6880 to 0xb1ec) took an instruction access fault, cause 1, trapped to 0 and restarted, forever.
   At this head the 1x1 image's `.data` load image is at 0x19428, which has bit 15 set, so the start code's first copy load (`lw` at 0x24, `ctrl_split_start.S`) takes a load access fault first, cause 5, and restarts the same way.
2. **The linked image addresses placeholders**, not the split SoC (the address table above).
   At this head only the mailbox's is; the flash port's are generated from the split SoC's `csr.csv`.
   The target platform firmware owns the mailbox's.
3. **The runtime recipe built without `-fno-stack-protector`** ([#723](https://github.com/kebag-logic/milan-fpga/issues/723)), so the image of that head did not link.
   The runtime builder now takes `ctrl_build.RV32_CODE_FLAGS` whole, and the harness runs it directly.

## The instruction cache

The [S2c assignment](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6421463860) gives the split CPU an L1 instruction cache, VexiiRiscv's fetch L1, through the pinned generator's own options (`milan_soc.ctrl_cpu_args`).
The split CPU's cache is 4 KiB, direct-mapped, of 64-byte lines; its data side stays cacheless.
[Split placement control memory](../../../docs/design/SPLIT_CONTROL_MEMORY.md#7-the-cpus-instruction-cache) states the parameters and why, and debits the block RAM.
This section runs the same groups as [Results](#results) on the cached CPU, at the split's size and at the sweep's other sizes, at both points, graded as Results are, against the T_svc = 10 ms then proposed.
Every run's `table.md` lists every path's worst instance and every probe, in CPU cycles and ms.

### The sweep

| Instruction cache | Tiles, out of context (difference) | 1x1: composed maximum, every backlog window, ms | 1x1: over the windows that released their whole load only, ms | 1x1: paths (instances) missing T_svc | 8x8: composed maximum, every backlog window, ms | 8x8: over the windows that released their whole load only, ms | 8x8: paths (instances) missing T_svc |
|---|---:|---:|---:|---:|---:|---:|---:|
| none (S2) | 4.5 (+0) | at least 31.32 | 14.81 | 22 of 81 (58 of 141) | at least 44.19 | 27.84 | 60 of 129 (102 of 182) |
| 2 KiB, 1 way | 5.5 (+1) | at least 18.82 | 8.99 | 16 of 81 (41 of 141) | at least 29.73 | 14.58 | 37 of 129 (65 of 182) |
| 4 KiB, 1 way (split) | 6 (+1.5) | at least 19.32 | 8.60 | 13 of 81 (34 of 141) | at least 29.12 | 14.03 | 34 of 129 (66 of 182) |
| 8 KiB, 1 way | 7 (+2.5) | at least 18.96 | 8.40 | 13 of 81 (34 of 141) | at least 28.79 | 13.76 | 31 of 129 (59 of 182) |
| 8 KiB, 2 ways | 7.5 (+3) | at least 18.01 | 8.19 | 12 of 81 (33 of 141) | at least 28.35 | 13.63 | 29 of 129 (61 of 182) |
| 16 KiB, 1 way | 9 (+4.5) | at least 17.98 | 8.17 | 12 of 81 (33 of 141) | at least 28.17 | 13.53 | 29 of 129 (61 of 182) |

The tiles are Vivado's out-of-context mapping of each netlist the harness ran, the cacheless one included; [block RAM and logic](#block-ram-and-logic) has the full figures.
The composed maximum is taken as [Passes](#passes) takes it, over every backlog window.
At every size, as without the cache, the two bound-talker windows, `backlog-adp` and `backlog-adp-refill`, never release SRP's 32 records, so the composed maximum is a lower bound.
It falls from at least 31.32 to at least 19.32 ms at 1x1, and from at least 44.19 to at least 29.12 ms at 8x8.
Those lower bounds come from loads the firmware never finished, and they do not rank the sizes: at 1x1, 2 KiB's 18.82 ms is below 4 KiB's 19.32.
The windows that released their whole load are the same two at every size and without the cache, `backlog` and `backlog-owed`, so their longest pass compares like with like.
That figure is labelled, and it is not the composed maximum.
On it, the first 4 KiB takes most of the gain: from 14.81 to 8.60 ms at 1x1 (42 %) and from 27.84 to 14.03 ms at 8x8 (50 %).
2 KiB is 4 to 5 % slower than 4 KiB and leaves three more paths missing T_svc at each point, for half a tile less.
8 and 16 KiB, with one way or two, are 2 to 5 % faster than 4 KiB for one to three tiles more.
So the split takes 4 KiB with one way.

[Findings](#findings) compares S2's baseline window by window, so here is arm A's longest pass in each backlog window, in ms:

| Backlog window, arm A | 1x1, none | 1x1, 4 KiB | 8x8, none | 8x8, 4 KiB |
|---|---:|---:|---:|---:|
| `backlog` | 14.81 | 8.60 | 27.84 | 14.03 |
| `backlog-adp` | at least 31.32, SRP unreleased | at least 18.98, SRP unreleased | at least 44.17, SRP unreleased | at least 29.12, SRP unreleased |
| `backlog-adp-refill` | at least 30.63, SRP unreleased | at least 19.32, SRP unreleased | at least 44.19, SRP unreleased | at least 29.12, SRP unreleased |
| `backlog-owed` | 11.65 | 7.48 | 22.24 | 12.46 |

The cache shortens the released windows' longest passes by 36 to 50 %, and the measured passes of the unreleased windows by 34 to 39 %.
It releases no window that the cacheless core left unreleased.

Every arm on the split's cache, against S2's cacheless figures above:

| Arm, with the 4 KiB cache | Groups | Paths missing T_svc | Probe instances missing T_svc | Without the cache (S2), paths / instances |
|---|---:|---:|---:|---:|
| A1 | 18 | 13 of 81 | 34 of 141 | 22 of 81 / 58 of 141 |
| A8 | 17 | 34 of 129 | 66 of 182 | 60 of 129 / 102 of 182 |
| B1 | 8 | 10 of 44 | 25 of 68 | 18 of 44 / 41 of 68 |
| B8 | 8 | 26 of 68 | 44 of 92 | 36 of 68 / 60 of 92 |
| S1 | 2 | 0 of 1 | 0 of 2 | 0 of 1 / 0 of 2 |
| S8 | 2 | 0 of 2 | 0 of 3 | 0 of 2 / 0 of 3 |

Arm B runs three of the four backlog rows, as S2's arm B does, without `backlog-adp-refill`.
So its figure is partial, over 3 of 4 backlog windows, and is not the composed maximum: 8.61 ms at 1x1 and 14.07 ms at 8x8 with the cache, against S2's 14.81 and 27.84 ms.

### What the cache changes

| Point, instruction cache | CPU cycles per instruction | Fetch commands per 1,000 instructions | Mean fetch wait, CPU cycles | Fetch waits / cycles | Data waits / cycles |
|---|---:|---:|---:|---:|---:|
| 1x1, none | 9.52 | 1687.6 | 9.1 | 1.611 | 0.226 |
| 1x1, 4 KiB | 5.83 | 15.5 | 42.3 | 0.112 | 0.390 |
| 1x1, 8 KiB | 5.68 | 10.8 | 42.3 | 0.081 | 0.394 |
| 8x8, none | 9.49 | 1676.7 | 9.1 | 1.614 | 0.233 |
| 8x8, 4 KiB | 5.65 | 10.1 | 42.2 | 0.075 | 0.403 |
| 8x8, 8 KiB | 5.58 | 8.1 | 42.2 | 0.061 | 0.405 |

Without the cache every instruction word is a bus transaction of about 9 CPU cycles, and those waits add up to 1.6 times the run's cycles: more than one fetch is outstanding at a time.
With 4 KiB a fetch command is a 64-byte line refill of 42 cycles, 10 to 16 of them every 1,000 instructions, and refill waits fall to 7 to 11 % of the cycles.
The CPU then waits on its data side: a load or store to `sram`, the mailbox or a CSR stays 9 to 10 cycles, and those waits are 39 to 40 % of the cycles.
The composed maximum is `backlog-adp-refill`'s at both points, after the bind and so under AECP's change-notice retry (see [Findings](#findings)).
At 1x1 it is also the worst pass: at least 966,218 cycles, of `memset` 609,416 (63 %), AECP 141,656 and the mailbox driver 71,268.
At 8x8 it is at least 1,455,957 cycles, of `memset` 541,525 (37 %), AECP 305,284 and lwSRP's `mrp_mad` 254,640.
Over the windows that released their load, the longest pass is `backlog`'s, 429,838 cycles at 1x1 and 701,553 at 8x8.
Its largest consumer is still `memset`, a byte loop on RV32I: 31 % at both points (133,859 and 219,287 cycles).
The mailbox driver takes 21 % and 12 % of it, and `memcpy` 9 % and 11 %.
The 8x8 worst pass, `acmp-cmd`'s 1,894,336 cycles, is 49 % `memset`, again under the retry.

### Backlog rows and notification fan-out

| Backlog row | A 1x1, none | A 1x1, 4 KiB | A 8x8, none | A 8x8, 4 KiB | B 1x1, 4 KiB | B 8x8, 4 KiB |
|---|---:|---:|---:|---:|---:|---:|
| an event behind 15 others | 15.49 (29.11) **miss** | 8.99 (16.94) | 44.65 (73.70) **miss** | 14.45 (28.05) **miss** | 9.02 (16.97) | 14.49 (28.12) **miss** |
| an ACMP command behind a full acmp ring | 63.30 (70.05) **over ceiling** | 36.41 (40.22) **over ceiling** | 108.71 (120.30) **over ceiling** | 57.96 (63.77) **over ceiling** | 36.41 (40.22) **over ceiling** | 58.13 (63.97) **over ceiling** |
| an ENTITY_AVAILABLE behind the adp ring at its burst (observed) | 67.93 (81.83) **over ceiling** | 37.07 (50.09) **over ceiling** | 83.51 (107.83) **over ceiling** | 46.43 (66.02) **over ceiling** | 22.21 (29.60) **over ceiling** | 33.61 (43.29) **over ceiling** |
| the same, its bucket refilling up to the ring's room (observed) | 88.33 (107.65) **over ceiling** | 34.33 (55.30) **over ceiling** | 118.81 (156.29) **over ceiling** | 52.00 (65.59) **over ceiling** | - | - |
| a response with 7 frames owed ahead of it | 126.29 (130.31) **over ceiling** | 93.51 (95.48) **over ceiling** | 161.10 (170.62) **over ceiling** | 122.32 (128.00) **over ceiling** | 94.03 (96.47) **over ceiling** | 118.52 (124.19) **over ceiling** |

The cache shortens every backlog row by a quarter to two thirds, but only the 1x1 event row then fits T_svc.
The ring and owed rows still span several passes of 14 to 21 ms each.
Arm B, without the retry passes, gives the same event, ACMP-ring and owed rows within 3 %, and an ADP-ring row of 22.21 ms at 1x1 and 33.61 ms at 8x8.

| Fan-out at registration capacity, arm A | Interface | 1x1, none | 1x1, 4 KiB | 8x8, none | 8x8, 4 KiB |
|---|---:|---:|---:|---:|---:|
| `add_audio_mappings` | 0 | 8.57 (9.78) | 4.91 (5.71) | - | - |
| `lock_entity` | 0 | 8.20 (9.35) | 4.66 (5.43) | 16.07 (21.92) **miss** | 8.38 (10.02) |
| `lock_entity` | 1 | - | - | 16.39 (22.25) **miss** | 10.01 (13.67) **miss** |
| `remove_audio_mappings` | 0 | 8.58 (9.79) | 4.93 (5.72) | - | - |
| `set_clock_source` | 0 | 8.05 (8.92) | 4.61 (5.22) | 15.09 (19.86) **miss** | 9.07 (12.56) |
| `set_clock_source` | 1 | - | - | 14.79 (19.93) **miss** | 8.25 (9.73) |
| `set_control` | 0 | 7.79 (8.94) | 4.45 (5.22) | 14.62 (20.46) **miss** | 9.64 (13.29) |
| `set_control` | 1 | - | - | 15.43 (21.29) **miss** | 9.64 (13.29) |
| `set_name` | 0 | 11.33 (12.98) **miss** | 6.45 (7.47) | 20.68 (27.82) **miss** | 12.81 (17.15) **miss** |
| `set_name` | 1 | - | - | 22.98 (29.45) **miss** | 13.56 (17.73) **miss** |
| `set_sampling_rate` | 0 | 7.97 (8.81) | 4.57 (5.15) | 15.08 (18.86) **miss** | 8.51 (9.97) |
| `unlock_entity` | 0 | 8.21 (9.36) | 4.67 (5.44) | 15.64 (21.49) **miss** | 10.02 (13.67) **miss** |
| `unlock_entity` | 1 | - | - | 15.74 (21.59) **miss** | 10.03 (13.68) **miss** |

A SET_CONTROL cell is the worse of its two fan-outs, identify on and identify off.
With the 4 KiB cache, over every fan-out measured, on every interface and in both arms:

- A recipient costs 7,054 to 15,334 CPU cycles (7,144 to 13,114 in arm A), against S2's 11,786 to 22,030 (11,818 to 20,486).
  SET_NAME's notice costs 11,796 to 14,488; in arm B SET_STREAM_INFO's costs 12,635 to 15,334 and BIND_RX's GET_STREAM_INFO notice 10,686 to 13,374; every other fan-out costs 7,054 to 10,571.
- The 16 recipients at 1x1 take 4.42 to 8.70 ms (4.43 to 6.45 in arm A), against S2's 7.77 to 14.80 (7.77 to 11.33).
  The 32 at 8x8 take 8.25 to 18.19 ms (8.25 to 13.56 in arm A), against S2's 12.39 to 32.78 (12.39 to 22.98).
- At the firmware's registration capacity, 16 controllers on every interface, every fan-out now fits T_svc at 1x1, in both arms.
  SET_NAME takes 6.45 ms in arm A, from 11.33, and arm B's BIND_RX GET_STREAM_INFO notice 8.70 ms, from 14.80.
- At 8x8, 5 of arm A's 13 fan-outs still miss: SET_NAME, LOCK_ENTITY and UNLOCK_ENTITY, at 10.01 to 13.56 ms.
  So do 10 of arm B's 22, at 10.45 to 18.19 ms: BIND_RX's GET_STREAM_INFO notice (the longest), SET_STREAM_INFO, SET_NAME, SET_CONFIGURATION, an output map removal and one SET_CONTROL.
  None is over the 24 ms ceiling, where S2 had three in arm B.

Each group's graded JSON carries every fan-out it measured, with its recipients and its cost a recipient (`fanout`).

### Paths that still miss T_svc

A cell is a path's worst measured instance, as in [Results](#results).
A command never answered or a record never released is worse than any time measured, and its cells give the time it had waited by the run's end, at least.
Those figures are lower bounds of waits that never ended, with and without the cache, so they do not measure what the cache saves.

| 1x1: path missing T_svc with the 4 KiB cache | Interface | none, ms (bound) | 4 KiB, ms (bound) | 4 KiB, CPU cycles |
|---|---:|---:|---:|---:|
| PROBE_TX_RESPONSE | 0 | 12.02 (29.87) **miss** | 11.35 (30.26) **miss** | 567,383 |
| UNBIND_RX | 0 | 6.56 (26.86) | 10.29 (15.85) **miss** | 514,510 |
| an ACMP command behind a full acmp ring | 0 | 63.30 (70.05) **over ceiling** | 36.41 (40.22) **over ceiling** | 1,820,497 |
| an ENTITY_AVAILABLE behind a full adp ring | 0 | 67.93 (81.83) **over ceiling** | 37.07 (50.09) **over ceiling** | 1,853,704 |
| an ENTITY_AVAILABLE behind the adp ring, its bucket refilling (observed) | 0 | 88.33 (107.65) **over ceiling** | 34.33 (55.30) **over ceiling** | 1,716,699 |
| a response with 7 frames owed ahead of it | 0 | 126.29 (130.31) **over ceiling** | 93.51 (95.48) **over ceiling** | 4,675,270 |
| an ACMP command behind the owed input | 0 | at least 363.98, **never answered** | at least 363.69, **never answered** | at least 18,184,318, **never answered** |
| ACMP record released under the composed load, last | 0 | 141.21 **over ceiling** | 81.43 **over ceiling** | 4,071,644 |
| ADP record released under the composed load, last | 0 | 101.25 **miss** | 44.63 **miss** | 2,231,449 |
| AECP record released under the composed load, last | 0 | 417.50 **over ceiling** | 244.70 **over ceiling** | 12,235,196 |
| MAAP record released under the composed load, last | 0 | 81.55 **over ceiling** | 44.67 **miss** | 2,233,287 |
| SRP record released under the composed load, first | 0 | at least 628.32, **never released** | at least 574.32, **never released** | at least 28,715,962, **never released** |
| SRP record released under the composed load, last | 0 | at least 628.30, **never released** | at least 574.30, **never released** | at least 28,714,955, **never released** |

| 8x8: path missing T_svc with the 4 KiB cache | Interface | none, ms (bound) | 4 KiB, ms (bound) | 4 KiB, CPU cycles |
|---|---:|---:|---:|---:|
| DISCONNECT_TX | 0 | 10.62 (30.62) **miss** | 16.30 (36.30) **miss** | 814,999 |
| ENTITY_AVAILABLE from its RX_HEAD (H-DISC) | 0 | 27.41 (41.44) **over ceiling** | 21.38 (53.20) **over ceiling** | 1,069,241 |
| ENTITY_AVAILABLE from its RX_HEAD (H-DISC) | 1 | 29.72 (41.44) **over ceiling** | 22.66 (53.20) **over ceiling** | 1,133,183 |
| ENTITY_DEPARTING from its RX_HEAD (H-DISC) | 0 | 45.45 (83.13) **over ceiling** | 21.22 (29.72) **over ceiling** | 1,061,066 |
| ENTITY_DEPARTING from its RX_HEAD (H-DISC) | 1 | 47.73 (83.13) **over ceiling** | 22.47 (29.72) **over ceiling** | 1,123,367 |
| GET_RX_STATE | 0 | 10.96 (30.77) **miss** | 18.68 (38.55) **miss** | 933,947 |
| GET_TX_CONNECTION | 0 | 10.63 (30.63) **miss** | 16.29 (36.29) **miss** | 814,715 |
| GET_TX_STATE | 0 | 10.67 (30.66) **miss** | 16.32 (36.31) **miss** | 816,003 |
| PROBE_TX | 0 | 11.17 (30.68) **miss** | 18.80 (38.48) **miss** | 939,974 |
| PROBE_TX | 1 | 21.02 (54.45) **over ceiling** | 13.46 (24.91) **miss** | 672,826 |
| TMR_DELAY, or the first TMR_NO_RESP | 1 | 12.89 (70.11) **miss** | 10.46 (45.03) **miss** | 523,060 |
| UNBIND_RX | 0 | 6.75 (27.03) | 12.11 (32.32) **miss** | 605,716 |
| lock_entity | 1 | 16.39 (22.25) **miss** | 10.01 (13.67) **miss** | 500,717 |
| set_name | 0 | 20.68 (27.82) **miss** | 12.81 (17.15) **miss** | 640,708 |
| set_name | 1 | 22.98 (29.45) **miss** | 13.56 (17.73) **miss** | 678,100 |
| unlock_entity | 0 | 15.64 (21.49) **miss** | 10.02 (13.67) **miss** | 500,843 |
| unlock_entity | 1 | 15.74 (21.59) **miss** | 10.03 (13.68) **miss** | 501,625 |
| an ACMP command behind a full acmp ring | 0 | 108.71 (120.30) **over ceiling** | 57.96 (63.77) **over ceiling** | 2,897,982 |
| an ENTITY_AVAILABLE behind a full adp ring | 0 | 83.51 (107.83) **over ceiling** | 46.43 (66.02) **over ceiling** | 2,321,442 |
| an ENTITY_AVAILABLE behind the adp ring, its bucket refilling (observed) | 0 | 118.81 (156.29) **over ceiling** | 52.00 (65.59) **over ceiling** | 2,600,153 |
| an event behind 15 others | 0 | 44.65 (73.70) **miss** | 14.45 (28.05) **miss** | 722,398 |
| a response with 7 frames owed ahead of it | 0 | 161.10 (170.62) **over ceiling** | 122.32 (128.00) **over ceiling** | 6,115,798 |
| an ACMP command behind the owed input | 0 | at least 860.00, **never answered** | at least 369.84, **never answered** | at least 18,492,065, **never answered** |
| ACMP record released under the composed load, first | 0 | 27.36 **over ceiling** | 13.99 **miss** | 699,320 |
| ACMP record released under the composed load, last | 0 | 177.90 **over ceiling** | 102.46 **over ceiling** | 5,123,204 |
| ADP record released under the composed load, first | 0 | 27.41 **miss** | 14.03 **miss** | 701,449 |
| ADP record released under the composed load, last | 0 | 137.94 **miss** | 62.51 **miss** | 3,125,398 |
| ADP record released under the composed load, last | 1 | 88.96 **miss** | 47.30 **miss** | 2,364,755 |
| AECP record released under the composed load, first | 0 | 27.40 **over ceiling** | 14.02 **miss** | 701,112 |
| AECP record released under the composed load, last | 1 | 510.22 **over ceiling** | 312.35 **over ceiling** | 15,617,522 |
| MAAP record released under the composed load, first | 0 | 27.39 **miss** | 14.01 **miss** | 700,592 |
| MAAP record released under the composed load, last | 0 | 103.71 **over ceiling** | 57.56 **over ceiling** | 2,877,773 |
| SRP record released under the composed load, first | 0 | at least 658.79, **never released** | at least 591.99, **never released** | at least 29,599,416, **never released** |
| SRP record released under the composed load, last | 1 | at least 658.77, **never released** | at least 591.97, **never released** | at least 29,598,409, **never released** |

A probe measures one phase, so a path can measure longer with the cache than without it.
In arm A's ACMP groups the change-notice retry makes every pass 14 to 16 ms at 1x1 and 19 to 21 ms at 8x8 with the cache, against 27 to 31 ms without it.
At 8x8, seven ACMP inputs arrive after their pass took its records, so each waits for the next pass and spans two cached passes where it spanned one cacheless pass; their pass bounds rise by 5 to 20 ms.
At 1x1 a few ADP and ACMP inputs land later in their pass: the ADP paths stay within 1.04 ms, and UNBIND_RX's 10.29 ms has a pass bound of 15.85 ms against 26.86 ms without the cache.
Arm B, whose callbacks answer, has no retry passes.

### The hybrid-XIP arm

| Point, instruction cache, code | Planned block RAM, tiles | CPU cycles per instruction | Mean refill, CPU cycles | Groups graded, probes refused | Paths (instances) missing T_svc | Composed maximum, every backlog window, ms | Over the windows that released their whole load only, ms | Worst pass, ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1x1, 4 KiB, block RAM | 35.5 | 5.83 | 42 | 18, 0 | 13 of 81 (34 of 141) | at least 19.32 | 8.60 | 19.32 |
| 1x1, 4 KiB, flash | 15 | 33.95 | 2,143 | 18, 3 | 71 of 78 (120 of 138) | at least 94.91 | none | 94.91 |
| 1x1, 32 KiB, flash | 15 | 10.19 | 2,145 | 18, 0 | 19 of 81 (62 of 141) | at least 28.08 | 23.42 | 28.08 |
| 8x8, 4 KiB, block RAM | 56 | 5.65 | 42 | 17, 0 | 34 of 129 (66 of 182) | at least 29.12 | 14.03 | 37.89 |
| 8x8, 4 KiB, flash | 35 | 21.75 | 2,161 | 17, 4 | 111 of 125 (151 of 178) | at least 98.76 | none | 112.79 |
| 8x8, 32 KiB, flash | 35 | 8.92 | 2,094 | 17, 0 | 50 of 129 (83 of 182) | at least 41.78 | 30.99 | 50.75 |

With the code in flash, a 64-byte refill takes 2,100 to 2,160 CPU cycles on the product's single-lane read (the model's 12.5 MHz serial clock), against 42 from block RAM; #814's stage adds 16 to 19 (below).
A 4 KiB cache does not hide that: the CPU runs at 34 cycles an instruction at 1x1 and 22 at 8x8, waiting on refills for most of them.
71 of 78 paths miss T_svc at 1x1 and 111 of 125 at 8x8; no composed window releases its load, and three probes' bounded waits (four at 8x8) expire before their outputs.
A 32 KiB cache, on a CPU of 13 tiles out of context, brings the CPU to 10 cycles an instruction at 1x1 and 9 at 8x8, near the cacheless block-RAM core's 9.5.
It still leaves 19 of 81 and 50 of 129 paths missing T_svc.
Its composed maxima, at least 28.08 and 41.78 ms, are lower bounds, as the cacheless core's at least 31.32 and 44.19 ms are.
Over the windows that released their whole load, the same windows in both, it takes 23.42 and 30.99 ms, longer than the cacheless core's 14.81 and 27.84 ms.
Against the split's 4 KiB cache with its code in block RAM, it would save about 14 tiles at either point (a CPU of 13 tiles against 6, and 20.5 or 21 tiles of `rom`), for two to three times the longest pass of the windows that released their load.
So the T_svc service paths stay in block RAM behind the split's cache, or behind one eight times its size, as D3 rules.
Moving the code out of block RAM would free 20.5 tiles at 1x1 with one interface (35.5 to 15.0, planned) and 21 at 8x8 with two (56.0 to 35.0); F1's flash driver, `.rodata` and the initial values of `.data` stay.

A first run also put F1's flash driver in flash.
The CPU then stalled in the driver's `ls_window` while the command master held the flash's chip select, and took an illegal-instruction trap (cause 2) in the three ACMP groups that read saved state.
That is D3's rule that the driver stays in block RAM, and the arm now keeps it there.

**With #814's SPI PHY stage.** The table above has no stage and predates contract 2.3.
The four flash rows again at this head, with the stage and, as a control, without it:

| Point, instruction cache | Stage | CPU cycles per instruction | Refill, CPU cycles: mean (range) | Groups graded, probes refused | Paths (instances) missing T_svc | Composed maximum, every backlog window, ms | Over the windows that released their whole load only, ms | Worst pass, ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 1x1, 4 KiB | staged | 35.53 | 2,218 (2,122-2,292) | 16, 5 | 69 of 76 (104 of 116) | partial, 2 of 4 windows (`backlog-adp`, `backlog-adp-refill` refused): at least 87.17 | none | 87.17 |
| 1x1, 4 KiB | none | 35.24 | 2,201 (2,106-2,273) | 16, 6 | 68 of 75 (106 of 115) | partial, 2 of 4 windows (`backlog-adp`, `backlog-adp-refill` refused): at least 86.54 | none | 86.54 |
| 1x1, 32 KiB | staged | 13.28 | 2,239 (2,122-2,292) | 18, 0 | 23 of 81 (67 of 141) | at least 32.05 | 23.56 | 33.36 |
| 1x1, 32 KiB | none | 13.21 | 2,221 (2,106-2,273) | 18, 0 | 23 of 81 (67 of 141) | at least 31.91 | 20.30 | 32.96 |
| 8x8, 4 KiB | staged | 24.98 | 2,227 (2,122-2,292) | 17, 13 | 104 of 116 (143 of 169) | at least 109.21 | none | 154.40 |
| 8x8, 4 KiB | none | 24.85 | 2,209 (2,106-2,273) | 17, 13 | 106 of 116 (154 of 169) | at least 109.86 | none | 152.07 |
| 8x8, 32 KiB | staged | 12.50 | 2,226 (2,122-2,292) | 17, 1 | 80 of 128 (122 of 181) | at least 47.21 | 40.76 | 54.25 |
| 8x8, 32 KiB | none | 12.44 | 2,208 (2,106-2,273) | 17, 0 | 75 of 129 (117 of 182) | at least 49.94 | 40.55 | 54.05 |

The stage adds 16 to 19 CPU cycles to a 64-byte refill, 18 on average, under 1 %: 1 for each of the line's 16 words and up to 3 for a new burst, as the window load's figures give.
A small delay still moves records between passes, so a row's verdicts move by a few paths, in either direction.
The 1x1, 32 KiB `backlog` window's longest pass moves from 19.23 to 23.56 ms, and at 8x8, 32 KiB, 5 more paths miss with the stage and one probe, `acmp.tmr_no_tk.if1`, is refused.
The rows' other differences from the table above are this line's firmware since `e76a755a`, not the stage's: at `dev-soft-core` `5b5f4336`, before dev's #814 was merged, both 4 KiB arms' tables are byte-identical to the no-stage rows' apart from paths.
None of this changes D3's rule: with the code in flash, paths inside T_svc still miss at both cache sizes.

**The 1x1, 4 KiB rows cover two of the four backlog windows, at the CPU's old 50 MHz.**
Their composed maxima are partial figures, so neither is comparable with the 94.91 ms above, which covers all four ([Findings](#findings)).
Each run's `table.md` reports `backlog-adp` and `backlog-adp-refill` as not run; they ran, and the grader refused them.
With the code in flash behind 4 KiB, the event ring still holds 5 of its 16 records when those two windows open, 4 without the stage.
The window's fifteen grandmaster changes arrive 8 bus cycles apart, so 11 records post at once (12 without the stage), and the coalesced source holds the rest as one more record.
Each window so commits 12 GM events (13 without the stage) against its defined 15, and `grade.check_load` refuses a window whose population is not its row's.
The firmware, not the stage, causes the refusal: at `dev-soft-core` `5b5f4336`, before dev's #814 was merged, the ring holds 4 records when those windows open and the same two are refused at 13 GM events. The stage adds the fifth record.
Those two refusals are in each row's probes refused, with three probes staged (`acmp.get_rx_state.if0`, `acmp.probe_tx.if0`, `fixture.set_name.if0`), and those three and `acmp.get_tx_connection.if0` without the stage.

This table gives every window, read from each run's logs with `grade.py`'s own `population`, `composed_passes` and `unreleased`, without its refusal.
A refused window's passes ran a smaller load than its row defines, so its figures are not its row's, and the graded figures above leave them out:

| Window | Stage | GM events committed, of 15 | Graded | Window, ms | Passes | Longest pass, ms | Records unreleased |
|---|---|---:|---|---:|---:|---:|---|
| `backlog` | staged | 15 | yes | 800.00 | 19 | 87.17 | srp 27 |
| `backlog-owed` | staged | 15 | yes | 860.05 | 18 | 86.89 | srp 29 |
| `backlog-adp` | staged | 12 | refused | 738.99 | 12 | 81.40 | aecp 4, srp 32 |
| `backlog-adp-refill` | staged | 12 | refused | 884.91 | 14 | 88.32 | aecp 1, srp 32 |
| `backlog` | none | 15 | yes | 800.00 | 20 | 86.54 | srp 26 |
| `backlog-owed` | none | 15 | yes | 860.05 | 18 | 86.26 | srp 29 |
| `backlog-adp` | none | 13 | refused | 733.78 | 12 | 78.11 | aecp 4, srp 32 |
| `backlog-adp-refill` | none | 13 | refused | 878.62 | 14 | 84.98 | aecp 1, srp 32 |

So the longest pass in any of the four is at least 88.32 ms with the stage, in a window the grader refuses, and at least 86.54 ms without it.

That was the window's definition, not the firmware's defect: it named a population only a drained ring can take, and waited a fixed time for one.
A backlog window now opens on a drained ring, so the same arm, 1x1, 4 KiB, with the CPU on `sys` at 100 MHz, takes all four:

| Window | Event records held at its opening | GM events committed, of 15 | Window, ms | Passes | Longest pass, ms | Records unreleased |
|---|---:|---:|---:|---:|---:|---|
| `backlog` | 0 | 15 | 644.25 | 56 | 34.81 | none |
| `backlog-adp` | 0 | 15 | 617.53 | 22 | 40.25 | srp 26 |
| `backlog-adp-refill` | 0 | 15 | 685.13 | 25 | 38.55 | srp 23 |
| `backlog-owed` | 0 | 15 | 860.05 | 52 | 31.66 | none |

Its composed maximum covers the four, so it is no longer partial: at least 40.25 ms, a lower bound while the two bound-talker windows close with SRP records unreleased, and 34.81 ms over the windows that released their whole load.
With the code in flash every one of the arm's 16 paths still misses T_svc there, and all its work passes miss the per-pass share, so D3's rule stands.
The other flash rows above stay as measured at 50 MHz.

### Block RAM and logic

| Instruction cache | Vivado LUT / FF | Vivado RAMB36 / RAMB18 (tiles) | Routed WNS / WHS at 20 / 10 ns, ns | Yosys LUT (with LUTRAM) / FF | Yosys RAMB36 / RAMB18 |
|---|---:|---:|---:|---:|---:|
| none (S2) | 2,525 / 3,021 | 2 / 5 (4.5) | +0.980 / +0.089 | 7,198 / 6,552 | 0 / 0 |
| 2 KiB, 1 way | 2,537 / 3,192 | 2 / 7 (5.5) | +0.566 / +0.078 | 7,386 / 6,936 | 0 / 2 |
| 4 KiB, 1 way (split) | 2,534 / 3,194 | 3 / 6 (6) | +0.931 / +0.075 | 7,194 / 6,938 | 2 / 0 |
| 8 KiB, 1 way | 2,548 / 3,196 | 4 / 6 (7) | +0.821 / +0.081 | 7,328 / 6,940 | 4 / 0 |
| 8 KiB, 2 ways | 2,587 / 3,242 | 4 / 7 (7.5) | +0.324 / +0.077 | 7,398 / 7,078 | 4 / 0 |
| 16 KiB, 1 way | 2,549 / 3,198 | 6 / 6 (9) | +0.846 / +0.066 | 7,196 / 6,902 | 8 / 2 |
| 16 KiB, 2 ways | 2,597 / 3,245 | 6 / 7 (9.5) | +0.537 / +0.094 | 7,584 / 7,080 | 8 / 0 |
| 32 KiB, 1 way | 2,551 / 3,200 | 10 / 6 (13) | +0.708 / +0.084 | 7,190 / 6,906 | 16 / 2 |

Each netlist is the harness's CPU, with the power-of-two region cover.
Vivado runs out of context with `AreaOptimized_high` on `xc7a100t-fgg484-2`; the timing column places and routes the same synthesis at the shipping clocks, the CPU at 20 ns and its bus at 10 ns.
Yosys maps with `synth_xilinx -family xc7 -flatten`, as `syn/yosys/ooc.sh` prices a top; it keeps the cacheless core's FIFOs in logic, where Vivado uses 4.5 tiles.
The cache costs about 170 to 220 FF and under 75 LUTs at every size, and, in Vivado, one tile for each 4 KiB of data and half a tile of tags for each way.
The product split CPU's figures are in [split placement control memory](../../../docs/design/SPLIT_CONTROL_MEMORY.md#7-the-cpus-instruction-cache).

### The T_svc gap

The cache alone does not close T_svc at either point.

- **1x1, one interface.** The composed maximum is at least 19.32 ms, a lower bound, and 13 of 81 paths (34 of 141 instances) still miss.
  Over the windows that released their load the longest pass is 8.60 ms, within T_svc; that figure leaves out the two bound-talker windows, which never release SRP's 32 records, after at least 574 ms.
  The ACMP-ring, ADP-ring and owed rows take 34 to 94 ms.
  The worst pass is the composed maximum's, 19.32 ms, so #397's one-hart rule, every pass well under T_svc, still fails.
- **8x8, two interfaces.** The composed maximum is at least 29.12 ms, a lower bound, and 34 of 129 paths (66 of 182 instances) miss.
  Over the windows that released their load the longest pass is 14.03 ms.
  The event row is 14.45 ms, the ring and owed rows 46 to 122 ms, and the fan-outs that miss at registration capacity 10.01 to 13.56 ms in arm A (10.45 to 18.19 ms in arm B); the worst pass is 37.89 ms.

The residual is the data side's, and in order of size:

- `memset` and `memcpy`, byte loops: 65 % of the composed maximum's pass at 1x1 and 43 % at 8x8, and 40 % and 42 % of the longest pass of the windows that released their load. Word-wide copies and zeroing only the bytes a response sends are S2b's first item.
- AECP's change-notice retry every millisecond (`aecp.c`, `retry_at = now + 1`), which sets every worst pass in arm A and the composed maximum at both points. S2b's backoff answers it.
- AECP, ACMP and lwSRP's `mrp_mad`, together 18 % of the composed maximum's pass at 1x1 and 39 % at 8x8 (15 % and 21 % of the released windows' longest), and the mailbox driver, 7 % and 6 % (21 % and 12 %). S2b's per-pass cap bounds them.
- Software multiply, divide and shift, 3 % of the composed maximum's pass at both points (7 % of the released windows' longest). The M extension removes them; that is an owner decision.

With the instruction cache in, the core's own lever left is its data side: loads and stores wait 39 to 40 % of the cycles.
A data cache was the owner's option, with the coherent interconnect it needs; the owner took it on 2026-10-28 (see [split placement control memory](../../../docs/design/SPLIT_CONTROL_MEMORY.md#9-the-cpus-data-cache)), and the clock stays the owner's.
[Its section 10](../../../docs/design/SPLIT_CONTROL_MEMORY.md#10-the-cpu-clock-the-composed-rows-need) measures the CPU clock the backlog rows need, with this harness and three labelled variants of it.
[Its section 11](../../../docs/design/SPLIT_CONTROL_MEMORY.md#11-the-firmwares-work-on-the-record-paths) cuts the firmware's work on the AECP and SRP record paths and measures the rows again, with this harness and a labelled profiling variant of it.
[Its section 12](../../../docs/design/SPLIT_CONTROL_MEMORY.md#12-the-remaining-firmware-levers-at-the-present-clock) takes the firmware levers left at the present clock and models what a larger fetch L1 would save, with the same variant and committed-PC traces of the windows.
[Its section 13](../../../docs/design/SPLIT_CONTROL_MEMORY.md#13-the-larger-fetch-l1-and-the-record-mover) measures the 16 KiB two-way fetch L1, the bulk primitives and the mailbox's record mover with the same variant, and lwSRP's and the TSN stack's drafts staged.

### Controls with the cache

S2c ran the three controls again on its cached CPU, with the planted spin then of 16,000 turns, against the 10 ms T_svc then proposed, and each was caught.
Their commands are those in [Controls and self-test](#controls-and-self-test), with `--fetch-l1 64x1`, S2c's geometry, in place of `--fetch-l1 none`:

- `slow-adp-rx`: the planted RCV_ADP_DISCOVER measures 16.556 ms against 0.513 ms unplanted. The planted loop now runs from the cache, so it is shorter than the cacheless 24.614 ms, and still over T_svc.
- `slow-adp-shutdown`: SHUTDOWN measures 16.328 ms against 0.333 ms unplanted. The `shutdown-entry` arm's SHUTDOWN is 0.33 ms at 1x1 and 0.32 / 0.64 ms at 8x8.
- `as-built`: handed the SoC's regions, the cached CPU takes the same instruction access fault, cause 1, at the same call (`0x6880`). The cache does not change #791's decode.
  At this head the cached CPU is caught as the cacheless one is, with a load access fault, cause 5, at the start code's first `.data` copy load (`TRAP ... 0 5 00000020`).

## Controls and self-test

`run.py --self-test` regrades the committed trace [`fixture.log`](fixture.log), which the `fixture` group recorded at 1x1, against [`oracle.json`](oracle.json).
The fixture has a short composed window: one record on every receive channel and two GM events.
Its checks:

- the fixture's digest, each of its seven rows with its pass bound and the records ahead, each loaded channel's first and last record served in its window, its worst pass and its composed maximum with the window's population and its release;
- a planted over-budget path (the recorded BIND_RX response moved past its 20 ms budget) must miss; the window with its MAAP record's commit deleted, and with that record also left out of its declaration, must be refused by name, and so must the window against a defined load one record smaller; with SRP's release deleted, SRP must be reported never released and the window must report its load unreleased;
- every clock conversion; T_svc, the ceilings and each family's budget, restated in [`selftest.py`](selftest.py) so a changed value or table fails;
- before the fixture, [`model_counts.py`](model_counts.py) holds the published model count (`accesses`, the report's model column) of every ADP probe in the build-free group sets to the adapter's counts in `adp_mbx.h`. That covers all seven ADP paths that publish one: LINK_UP, GM_CHANGE, DISCOVER, TMR_DELAY, TMR_ADVERTISE and SHUTDOWN against their `ADP_MBX_LAT_*`, and LINK_DOWN against the 9 stated in `ADP_MBX_LAT_LINK`'s comment. An ADP count on any other path is a finding. The budget image wires no clock, so LINK_UP's count is the NOW_MS fallback's 12; the wired platform's LINK_UP is 11 and is not this harness's. Each path's count planted one short must be found at every instance;
- an exact-budget path passes and one bus cycle more misses;
- each family against min(T_svc, its ceiling): an SRP instance at its 20 ms bound fits, and one cycle over it and one at 21 ms miss; an AECP instance at 22 ms and a MAAP instance at 30 ms miss T_svc within their ceilings;
- W plus the budget passes, one cycle more misses within W plus the ceiling, and past that it is over the ceiling; for SRP, whose budget is its ceiling, one cycle past W plus 20 ms misses both;
- the probe's own tagged frame starts it; a commit after a refused frame is the next frame's; a commit that follows no frame is refused;
- a response to another sequence_id, or on the other interface, does not end it; the last required output ends it; the expected response is checked;
- a probe's own response, the one answering its sequence_id and not an earlier one, is held to its row's stated type and status: an AEM response with another status or to another command type, an MVU response with another status, an AEM response where an MVU one is stated, and an ACMP response of another message type or status are each refused, and a refusal its row states and names is measured; every row of the real scenario that ends at a response, at one and two interfaces, in arm A and arm B, states its type and status and names each refusal; the `get_avb_info` row sends GET_AVB_INFO on AVB_INTERFACE 0 at its four-byte length, SUCCESS in arm B and named ENTITY_MISBEHAVING in arm A; the talker rows' statuses, restated; a row that states no response, a refusal its row does not name and a status that is no code of its kind are each named, and a run refuses such a group by name: these are [`selftest_answers.py`](selftest_answers.py)'s, which `selftest.py` runs;
- a timer path starts at its armed deadline; a test-only entry at its own function's entry; the pass bound runs from the running pass at the bus ratio;
- a notification over two recipients ends at the last; a late recipient misses; a missing one, a duplicate standing in for another, and a controller outside the set are refused; unrelated unsolicited responses do not end it; over three recipients, the cost a recipient is the first to last commit over the two gaps;
- the composed maximum is a window's longest pass even when that pass is neither its first nor its last, and the worst pass includes the run's last pass; in an older log, whose last pass the script's end cut, that pass is no idle pass;
- the composed maximum is the longest pass of every backlog window, the fixture's excluded, and a lower bound while one left its load unreleased, with the released windows' longest beside it; it is still a lower bound when the longest window released its load and a shorter one did not;
- a run without every backlog row names the rows not run, and its composed maximum is partial: arm B's three rows, and one row alone;
- `results.json`'s composed maximum is the record the table renders, its line checked word for word: a lower bound over every window, a partial figure, and both at once;
- every backlog window, at one and two interfaces, waits for the event ring to drain and then opens; the event records held are those posted before the mark less those released, through the ring index's wrap; a window short of its grandmaster changes is refused, naming the event records held when it opened;
- each frame of an AECP group waits a refill period of its token bucket, and a build's flash window is uncached and not executable, but in the hybrid-XIP arm;
  these five are [`selftest_maximum.py`](selftest_maximum.py)'s, which `selftest.py` runs;
- the responses owed ahead are exactly the owed ones, in order; a command that may be dropped and is never answered is reported, unbounded, and one that may not is refused;
- the defined loads, restated; every composed window of the real scenario, at one and two interfaces, sends and declares exactly its defined load; the owed row has its seven owed and its four behind;
- every probe that starts at its own frame's commit names the interface its frame arrives on, at one and two interfaces, `srp-register-burst`'s rows included;
- the real fan-out group registers the firmware's capacity (read from `aecp.h`) on every interface, every registration is each fan-out's recipient, and no requester is registered;
- a control probe is an instance of its functional path; repeated instances count as one path, at their worst, with every miss;
- the records ahead of an input; a served record's: an earlier record released after its commit is ahead of it, one released before is not; each path's worst instance, a starved one first, and the misses per path and per instance;
- the run's exit status for a miss, a refusal and an empty run; a regrade's refusal of an absent log, an absent script and a stale script; a trap's refusal;
- reuse refuses a changed image, ROM file, SoC Verilog, CPU netlist and firmware source, a deleted or unrecorded ROM file, a changed native model and an unresolved key, and reuses an unchanged build;
- the ledgered point is named at `8x8` with two interfaces only, by a name the planner ledgers, and at no other shape and interface count; every labelled arm and control plant applies to the checkout's sources;
- a retried notice is timed from its port's answer, the entry, to its last recipient's commit; one 22 ms after its answer misses its 20 ms bound within its 24 ms ceiling; a retried notice later than its bound fails the run whatever the options record, and one within it passes; the age-less plant is caught only when every group's notice is late, and runs every group of the `answering-later` arm, which takes them alone; the aged build's plant is caught only when every group's timer-driven MRPDU is over its bound, not by another row, and runs every group of that arm; every group binds before its load, floods and holds every channel across the answer, and grades its held records from the load's mark ([`selftest_notice.py`](selftest_notice.py)).
- the fetch observers follow the CPU's fetch plugin, a refill's 16 beats are read off the netlist's line-aligned refill address, and a cached netlist without that address is refused;
- the load/store observers follow the data cache's IO bus, without ids, an instruction cache without a data cache keeps the cacheless load/store observers, and a cached netlist with neither or both of the two load/store plugins is refused;
- `run.main` builds and records the fetch L1 and the arm it selected, on temporary files with the build's toolchain steps replaced;
- `run.main` refuses a reused build of another fetch L1 or arm, reuses the selected one, and takes a build that records no fetch L1 as the cacheless one;
- the XIP arm's link script keeps the reset entry and the flash driver in `rom` and puts every other function in the flash window;
- the per-pass share is T_svc's 20 ms over ten passes, 2.0 ms, restated; a pass at it fits and one a cycle over it does not; at twice the CPU clock it is twice the cycles; a pass over it fails a run whose rows all fit, unless `--record-share-findings` records it, and `--record-budget-findings` does not; the table names the clock and each group against the share, and `results.json` keeps the passes over it;
- each point's split CPU clock is its bus clock, `sys_clk_hz`, 100 MHz, and its Milan datapath clock stays the bare-metal build contract's 50 MHz; `run.main` builds the CPU on `sys` at the bus clock and records it so, names it on its clock line, refuses a build whose SoC puts the CPU on the Milan clock, and reuses a build on `sys` but refuses one recorded on the Milan clock, off the bus clock or with no CPU domain;
- a save's stated worst case, restated, at both points; a save is timed from its change to the read-back that completes its verify, within it, over it, or never in the run, and one not within it fails the run whatever the options record; the age limit's plant is caught by `save-starved`'s save not durable within it, and escapes with every save within it, only `save-held`'s late, or a refusal; every receive channel of the held groups is at its contract refill rate with its bursts through the worst case, AECP's from one refill period after the change, and `save-starved` alone has the grandmaster flood; a held group that commits fewer records than its load offered is refused; every pass that carries the store's step is counted, idle or work, with the longest and the longest step;
- a save's window is refused outside its flash phase, the verify's ending when its read-backs have read back every programmed byte;
- each flash phase's aged windows open after the save's own flash event, under the grandmaster flood, two steps and the age's centiseconds later, at the age limit and one short of it, at eight delays across the whole tick; an aged window is graded only at the age its name declares, counted in the TICK records' centiseconds since its last step with every pass between them a work pass, and at the limit, once a centisecond came in it, only with a step taking its phase's heavy step in it, aged or run by a pass that took nothing, its pass a work pass or not;
- a change marked while a save is in flight is a SET_NAME of the entity to another value, 1,035 ms and one step after a first, under the flood, and its worst case, restated, at both points, is the rest of the save in flight or its own first-dirty window, then its own save; it is timed to durable in the next save, and refused when marked inside the first change's first-dirty window or after the save in flight erased its slot;
  these six are [`selftest_share.py`](selftest_share.py)'s, which `selftest.py` runs.
- a pass's polls less the heavy items inside them at its base's stated cost fits it and one a cycle over does not, and each item at its own; an ACMP or AECP call that committed no frame is the base's, less the timer expiries served in it; an item after the polls is neither the base's nor a polls item; an item inside another is the outer one's, but for ACMP's offers and timer expiries, which are their own; a pass at one interface is held to that point's costs; a base or an item over its cost is named and fails the run whatever findings it records; the SRP record cut's control is held to this image's unplanted record with a 5 % margin, not to a stated cost, and a reference control is caught by a planted record more than that margin dearer and escapes at the margin, at the same cost, cheaper, with a refusal in either run or without its group in either, its other run being its group alone on this point's unplanted image at its variant and core, in the build directory's `reference`: these are [`selftest_polls.py`](selftest_polls.py)'s, which `selftest.py` runs.

Then [`selftest_mutants.py`](selftest_mutants.py) replaces each rule in turn, and the check named here must fail:

| Mutant | Caught by |
|---|---|
| burst: a container is accepted whatever its CRC | burst: a container whose CRC does not close is not durable |
| burst: the cut is not read | burst: a name the cut's container lacks fails by its name |
| burst: the cut reads slot A whatever the sequences | burst: the cut reads the newer accepted slot, not the older |
| burst: a SET_NAME's status is not read | burst: a SET_NAME refused is refused |
| flight: the next save's steps are not counted | flight: a next save whose capture and seal take every step after the verify passes |
| bind: a command's status is not read | bind: a command answered with an error status is refused |
| bind: an unanswered command is not refused | bind: an unanswered command is refused |
| bind: the target is not held | bind: a command durable past the gate fails by its name |
| bind: a save erased before the response counts | bind: a save erased before the response is not its command's, though it holds the value |
| bind: a save's contents are not read | bind: an idle store's commands, each durable by a whole save of its own within the gate, pass |
| bind: the cut's container is not read | bind: an idle store's commands, each durable by a whole save of its own within the gate, pass |
| bind: the cut reads slot A whatever the sequences | bind: the cut reads the newer accepted slot, slot B here |
| bind: a missing journal passes | bind: a run that left no journal fails |
| bind: the part's times the run modelled are not checked | bind: a run under other flash times than the group's is refused |
| bind: a group's run does not model the part | environment: a group that models the part has its times, and no other group has any |
| bind: a group's run keeps the part's times the harness was started with | environment: a group that models the part has its times, and no other group has any |
| bind: a save that is not a whole container read back passes | verify: a read-back of part of the container is not durable |
| idle: a command with a save in flight is graded as one to an idle store | bind: a command that came with a save in flight is not an idle store's |
| idle: a command that took two saves is graded | bind: a command that took two saves fails |
| idle: a save erased before the command's window is graded as its own | bind: a save that erased its slot before the command's window is another change's |
| flight: a bind the save in flight took in its capture is graded | flight: a save in flight that holds the bind took it in its capture, and fails |
| flight: a bind whose response came outside its arrival's phase is graded | flight: a bind whose response came in another phase than its arrival's fails |
| flight: a run of other saves than the two is graded | flight: a run of three saves is not the one in flight and the bind's own |
| flight: the seal measured from the first CRC call in the log | flight: a bind just after the capture is in the seal's first part |
| burst: more erases than the cap are graded | burst: more erases than the burst may take fail |
| burst: a burst of one save is graded | burst: a burst of one save had no command during another save, and fails |
| arrivals: none just after the capture | arrivals: at least eight, the first just after the capture, every phase of a save |
| verify: a byte read twice counts twice | verify: the same half read back twice is not the whole container |
| verify: a read before the last page was programmed counts | a save is timed from its change to the last read-back that completes its verify |
| verify: a run of reads across a write is graded | verify: a run of reads across a page program is refused, so its bytes never count as read back |
| verify: runs of reads merged across a write | verify: two runs of reads with a write between them are not merged into one read-back |
| marker: the frame tag is ignored | tagged start |
| marker: a timer path starts when its record is posted | fixture row fixture.tmr_no_resp1.if0 |
| marker: a timer path starts one millisecond after its deadline | fixture row fixture.tmr_no_resp1.if0 |
| marker: an entry start takes any function entry | an entry start is its own function's |
| marker: any response on the channel ends the path | sequence and interface |
| marker: the interface is ignored | sequence and interface |
| marker: the first required output ends the path | fixture row fixture.set_name.if0 |
| marker: a receive commit goes to the oldest pending frame (earlier rule) | a receive commit belongs to the frame it follows |
| marker: a held record's commit goes to the last frame ended (earlier rule) | a held record's commit belongs to its own held frame, measured from its last byte |
| marker: a later frame's commit overtakes the record its channel holds (no ordering guard) | a commit on the channel holding a record is refused: a later frame does not overtake it |
| marker: a held record's commit before its hold is taken (no ordering guard) | a held record's commit stamped before its hold is refused |
| marker: the expected-response check is skipped | the expected response is checked |
| answers: a response's status is not checked | the expected response is checked |
| answers: a response's command or message type is not checked | a response to another command type than its row states is refused |
| answers: a probe's response is the first on its channel, whatever its sequence_id | a probe's response is the one answering its sequence_id, not an earlier one on its channel |
| answers: an MVU response read as an AEM response | an MVU response with its stated command type and status is measured |
| answers: a row that ends at a response need not state it (earlier rule) | a probe that ends at a response and states no type and status is named |
| answers: a refusal row need not name its refusal | every row of the scenario that ends at a response states its type and status, each refusal named |
| run: a group whose row states no response is graded as any other | a run refuses a group whose row states no response, by name |
| scenario: get_avb_info sent as GET_AS_PATH on AVB_INTERFACE 9, the refused command (earlier rule) | the get_avb_info row sends GET_AVB_INFO on AVB_INTERFACE 0 at its length, SUCCESS where the ports answer |
| scenario: the face's getters stated SUCCESS on the image as linked | the get_avb_info row sends GET_AVB_INFO on AVB_INTERFACE 0 at its length, SUCCESS where the ports answer |
| scenario: get_as_path sent on AVB_INTERFACE 9, a descriptor no image has | the get_as_path row sends GET_AS_PATH on AVB_INTERFACE 0 at its length, SUCCESS where the ports answer |
| scenario: get_as_path stated SUCCESS on the image as linked | the get_as_path row sends GET_AS_PATH on AVB_INTERFACE 0 at its length, SUCCESS where the ports answer |
| scenario: get_as_path sent as GET_AVB_INFO | the get_as_path row sends GET_AS_PATH on AVB_INTERFACE 0 at its length, SUCCESS where the ports answer |
| scenario: the talker's refusals stated SUCCESS | the talker rows state the statuses Milan gives them, restated |
| flip: an over-ceiling row passes | the load gate refuses a held point not held |
| flip: read on the column graded with tsn-c-stack#32 | the flip check refuses the graded column read, not the pin |
| flip: 8x8/2if held to a looser ceiling | the flip check refuses the flip ceilings not 0.80 at 8x8/2if and 0.80 at 8x8/1if |
| flip: 8x8/1if held to a looser ceiling | the flip check refuses the flip ceilings not 0.80 at 8x8/2if and 0.80 at 8x8/1if |
| flip: rows that hold and are not held pass in silence | the flip check refuses --load-only --point 8x8/2if: silent when every row it does not hold is within its bound |
| flip: rows said to hold with one of them over its bound | the flip check refuses --load-only --point 8x8/2if: refused with one row still over its bound |
| flip: rows said to hold by those in the design page's table alone | the flip check refuses --load-only --point 8x8/2if: refused with a row over its bound that the design page's table does not show |
| flip: a row without a window counted within its bound | the flip check refuses --load-only --point 8x8/2if: refused with a row that has no window under 2,000 ms |
| flip: --check does not call tx_held, so 8x8/1if's THE TRANSMIT figure goes unheld | the flip check refuses --check --point 8x8/1if with 8x8/1if's CTRL_LOOP_TX_MS planted at 70 ms |
| shapes: the slice and builds keyed on the interface count alone (earlier rule) | a slice at 8x8/1if is held to its shape's length |
| shapes: a shape not listed taken at the shipping shape's costs | the table of shapes refuses a shape the table does not list |
| shapes: the slice held at the interface count (earlier rule) | a slice at 8x8/1if is held to its shape's length, which ctrl_loop.h lists for one interface's 8x8 streams apart from 1x1/1if's |
| shapes: a pass given whole held to its builds at the interface count (earlier rule) | THE TRANSMIT's builds at 8x8/1if are its shape's, a pass given whole held to them and an owed MRPDU to its build of one |
| shapes: an owed MRPDU held to the interface count's build of one (earlier rule) | THE TRANSMIT's builds at 8x8/1if are its shape's, a pass given whole held to them and an owed MRPDU to its build of one |
| shapes: the slice cap not held | the table of shapes refuses the slice cap not the ruling's 1,600 us |
| flip: 8x8/2if's ceiling at 0.81 | the load gate refuses a held point not held |
| flip: an escape the flip check does not name | the flip check names every escape it returns |
| shapes: 8x8/1if's polls held at the interface count's (earlier rule) | a pass's polls at 8x8/1if are held to its shape's stated costs |
| load: 8x8/1if's polls at 8x8/2if's, the nearest point's (earlier rule) | 8x8/1if's load takes its polls' base and items at its shape's stated costs in both columns |
| load: 8x8/2if held by the merge gate again (earlier rule) | the load gate refuses a held point not held |
| load: 1x1/1if held with tsn-c-stack#32 alone (earlier rule) | the load gate refuses a rise at the pin alone |
| rows: the rows by every source not held | the flip check refuses 1x1/1if R4 over its bound |
| rows: the built design's rows by every source not held | the flip check refuses built 1x1/1if R4 over its bound |
| rows: SRP's rows held to T_svc's 20 ms | the flip check refuses the tier bounds or the points not decision D's |
| rows: the grandmaster events left out of a row's window | the flip check refuses a source the rows do not count |
| rows: read on the column graded with tsn-c-stack#32 | the flip check refuses the rows read on the column graded with tsn-c-stack#32 |
| rows: a retained record retried once a pass (earlier rule) | the flip check refuses the arrival rules not held at this head |
| rows: SRP's arrivals ahead of R4's record cut by AECP's whole burst (earlier rule) | the flip check refuses the arrival rules not held at this head |
| rows: a retained record's retry counted in SRP's own rows | the flip check refuses the arrival rules not held at this head |
| rows: the arrival rules not held | the flip check refuses the retained retry counted once a pass |
| rows: a datapath event neither counted nor excluded | the flip check refuses the arrival rules not held at this head |
| load: the pin's name bound to the donor's table | the load gate refuses a column's name bound to the other's table |
| notify: the first recipient's commit ends the fan-out | two recipients across interfaces end at the last |
| notify: the first unsolicited response on any interface ends it (earlier rule) | two recipients across interfaces end at the last |
| notify: any unsolicited response counts as the change | unrelated unsolicited responses do not end it |
| notify: a missing recipient is not refused | a missing recipient is refused |
| notify: a recipient outside the set is not refused | a notification to a controller outside the set is refused |
| clock ratio: CPU cycles equal bus cycles | fixture row fixture.link_up.if0 |
| clock ratio: inverted | fixture row fixture.link_up.if0 |
| clock ratio: CPU cycles rounded down | fixture row fixture.malformed.if0 |
| clock ratio: milliseconds from the CPU clock | fixture row fixture.link_up.if0 |
| clock ratio: a pass's milliseconds from the bus clock | fixture passes: worst pass and composed maximum |
| clock ratio: a pass's bus cycles equal its CPU cycles | fixture row fixture.link_up.if0 |
| pass bound: it starts at the input, not at the running pass | fixture row fixture.malformed.if0 |
| composition: the window's population is not checked | a composed load missing one channel is refused |
| pacing: an AECP group's frames meet an empty token bucket | each frame of an AECP group waits a refill period of its token bucket |
| flash: a cached window is taken | a build's flash window is uncached and not executable, but in the hybrid-XIP arm |
| flash: the hybrid-XIP arm is held to the uncached window | a build's flash window is uncached and not executable, but in the hybrid-XIP arm |
| opening: a backlog window opens without waiting for the drained event ring | every backlog window waits for the event ring to drain, then opens |
| opening: the window opens with records held | every backlog window waits for the event ring to drain, then opens |
| opening: the records released are not counted | fixture row fixture.link_up.if0 |
| opening: the refusal does not name the records held | a window short of its grandmaster changes is refused, naming the event records held when it opened |
| composition: the composed maximum is the run's worst pass | fixture passes: worst pass and composed maximum |
| composition: the composed maximum is the window's first pass | fixture passes: worst pass and composed maximum |
| worst pass: the run's last pass is dropped | the worst pass includes the run's last pass |
| passes: the pass the script's end cuts counts as idle (earlier rule) | the pass the script's end cuts is no idle pass |
| composition: a window that committed more than its load is accepted | a composed window that committed more than its load is refused |
| composition: the load is the stimulus's own declaration (earlier rule) | a window short of its defined load is refused although it declares it |
| composition: the backlog stimulus omits SRP | every composed window's stimulus is its defined load |
| composition: the backlog stimulus omits MAAP | every composed window's stimulus is its defined load |
| composition: the owed row omits the ACMP commands behind its input (earlier rule) | every composed window's stimulus is its defined load |
| service: a record never released is omitted | a starved channel is reported by name, and its window reports its load unreleased |
| service: a window that left its load unreleased reports it released (earlier rule) | a starved channel is reported by name, and its window reports its load unreleased |
| composition: the composed maximum is taken over the windows that released their load (earlier rule) | the composed maximum is the longest pass of every backlog window, a lower bound while one left its load unreleased |
| composition: the composed maximum is no lower bound where a window left its load unreleased | the composed maximum is the longest pass of every backlog window, a lower bound while one left its load unreleased |
| composition: the composed maximum includes the fixture's short window | the composed maximum is the longest pass of every backlog window, a lower bound while one left its load unreleased |
| composition: the composed maximum is a lower bound only where its own window left its load unreleased | the composed maximum is a lower bound while a window shorter than the longest left its load unreleased |
| composition: the composed maximum does not name the backlog rows a run did not include | a run without every backlog row names the rows not run, and its composed maximum is partial |
| tables: results.json omits the composed maximum | results.json's composed maximum is the record the table renders, with its lower-bound and partial labels |
| tables: the composed maximum line drops its lower-bound label | results.json's composed maximum is the record the table renders, with its lower-bound and partial labels |
| tables: the composed maximum line drops its partial label | results.json's composed maximum is the record the table renders, with its lower-bound and partial labels |
| service: the records ahead count only those never released | a served record's records ahead are those not yet released at its commit |
| notify: the cost a recipient divides by the recipients, not the gaps | a fan-out's cost a recipient is its first to last commit over the gaps between them |
| service: a record's service ends at its release, not at its pass's end | fixture row fixture.service.adp.first.if0 |
| owed: the responses ahead are not checked | the responses owed ahead are checked: ['31'] |
| owed: a command never answered fits | a command never answered is reported, unbounded, where it may be dropped |
| notify: the fan-out registers one controller an interface (earlier rule) | the fan-out group registers the firmware's capacity, every registration a recipient |
| deadline: T_svc pinned at the 10 ms proposal (earlier rule) | fixture row fixture.service.srp.first.if0 |
| deadline: each family graded against its ceiling alone, not T_svc | an AECP instance at 22 ms misses T_svc, within its ceiling |
| deadline: strictly below the budget | exact budget passes |
| deadline: the normative wait is not added | W + T_svc passes |
| deadline: the ceiling drops the normative wait | W + T_svc passes |
| deadline: the ACMP ceiling is the transaction timeout | T_svc and the ceilings pinned |
| run: a CPU trap is not refused | a CPU trap is refused |
| run: a budget miss never fails the run | a budget miss fails the run unless recorded |
| run: a refusal does not fail the run | a refusal fails the run, recorded or not |
| run: the as-built control is caught by an instruction access fault only (earlier rule) | the as-built control is caught by an instruction access fault (cause 1) and by a load access fault (cause 5) |
| run: the as-built control is caught by any trap | the as-built control escapes on a clean boot and on a trap of any other cause |
| run: the as-built control matches the cause's leading digit | the as-built control escapes on a clean boot and on a trap of any other cause |
| run: the as-built control is caught whatever the boot does | the as-built control escapes on a clean boot and on a trap of any other cause |
| regrade: a selected group without its log is dropped (earlier rule) | a regrade refuses each absent log or script, and a stale script, by name |
| reuse: an input outside the checkout is not rechecked (earlier rule) | reuse refuses the image |
| reuse: the ROM files are not attested | reuse refuses a ROM file |
| tables: a path's first instance is reported, not its worst (earlier rule) | each path reports its worst instance |
| tables: misses are counted per probe instance only (earlier rule) | misses are counted per path and per probe instance |
| tables: a control instance is its own path (earlier rule) | a control instance is its functional path |
| tables: a starved instance is not its path's worst | a starved instance is its path's worst |
| build: the 1x1 point names the ledgered override too | the ledgered points are named at the 8x8 points only (#584: with one interface too), as planned |
| build: arm B anchors the fixture's own observation callbacks (earlier rule) | every labelled arm and control plant applies to the checkout's sources |
| build: arm B's path port answers no entries at once, reading no window (earlier rule) | the answering-ports arm's path port is arm_path.py's, which reads the window |
| fetch bus: the cacheless observers on a cached CPU | the fetch observers follow the CPU's fetch plugin |
| fetch bus: one beat a refill | a refill's beats are read off the netlist |
| lsu bus: the cacheless observers on a data-cached CPU | the load/store observers follow the data cache's IO bus, without ids |
| reuse: the fetch L1 and the arm are not compared | the run refuses a reused build of another fetch L1 or arm and reuses the selected one; a build with no fetch L1 is cacheless |
| reuse: a reused build is not compared with the selection | the run refuses a reused build of another fetch L1 or arm and reuses the selected one; a build with no fetch L1 is cacheless |
| build: an XIP build records the block-RAM arm | the run builds and records the fetch L1 and the arm it selected |
| build: the CPU is built with the split's cache whatever the selection | the run builds and records the fetch L1 and the arm it selected |
| xip: the reset entry moves to flash with the other code | the XIP arm keeps the reset entry and the flash driver in rom and moves the other code to flash |
| xip: the flash driver moves to flash with the other code | the XIP arm keeps the reset entry and the flash driver in rom and moves the other code to flash |
| xip: the hot code and the rest stay in rom | the XIP arm keeps the reset entry and the flash driver in rom and moves the other code to flash |
| share: the bound over eight passes | the per-pass share is T_svc's 20 ms, the tightest family bound, over ten passes: 2.0 ms, 200,000 CPU cycles at the product's 100 MHz |
| share: a pass at the share is over it | the per-pass share is T_svc's 20 ms, the tightest family bound, over ten passes: 2.0 ms, 200,000 CPU cycles at the product's 100 MHz |
| share: in bus cycles, not CPU time | the per-pass share is T_svc's 20 ms, the tightest family bound, over ten passes: 2.0 ms, 200,000 CPU cycles at the product's 100 MHz |
| share: the passes are not held to it | a work pass at the share fits it and one a cycle over it does not |
| share: a pass over it is no finding | a pass over the share fails a run whose rows all fit, unless --record-share-findings records it; --record-budget-findings does not |
| share: the planted store step is judged as a budget control | the planted store step is caught by a group with a pass over the share and every row of its own within its budget |
| share: a pass with no mailbox write is not held to it | a pass that writes nothing to the mailbox is held to the share too: a run of them whose longest is a cycle over it is a pass over it, and named |
| share: the rows option records the passes too | a pass over the share fails a run whose rows all fit, unless --record-share-findings records it; --record-budget-findings does not |
| share: a pass over it fails the run only beside a row miss | a pass over the share fails a run whose rows all fit, unless --record-share-findings records it; --record-budget-findings does not |
| clock: the CPU is built on the Milan clock | the run builds and records the fetch L1 and the arm it selected |
| clock: build.json records the point's Milan clock as the CPU's | the run refuses a reused build of another fetch L1 or arm and reuses the selected one; a build with no fetch L1 is cacheless |
| clock: no CPU clock refusal | a build whose SoC puts the CPU on the Milan clock is refused and records nothing |
| clock: the CPU's domain is not checked | a build whose SoC puts the CPU on the Milan clock is refused and records nothing |
| clock: the CPU's clock is not checked against the bus clock | the run reuses a build on sys and refuses one recorded on the Milan clock, off the bus clock or with no CPU domain |
| clock: a reused build is not checked | the run reuses a build on sys and refuses one recorded on the Milan clock, off the bus clock or with no CPU domain |
| save: the program phase ends at the window's last page, not the save's | a save's window is refused unless it opens inside its flash phase of the first save |
| save: a verify window is graded after its read-backs read back the container | a save's window is refused unless it opens inside its flash phase of the first save |
| save: the bound counts one tick a step, not the age limit's | a save's stated worst case is its 1,000 ms first-dirty window, then each of its steps at most three ticks after the one before |
| save: the bound leaves out the verify's read-backs | a save's stated worst case is its 1,000 ms first-dirty window, then each of its steps at most three ticks after the one before |
| save: durable at the verify's first read-back, not the one that completes it | a save is timed from its change to the last read-back that completes its verify |
| save: a save never durable in the run is within its bound | a save is timed from its change to the last read-back that completes its verify |
| save: a save over its stated worst case is no finding | a save not durable within its stated worst case fails the run, whatever the options record |
| save: the age limit's plant is judged as a budget control | the age limit's plant is caught by save-starved's save not durable within its stated worst case |
| save: a held group that commits fewer records than it offered is graded | a held group is refused unless its receive channels commit every record its load offered from its change |
| save: the verify staged one page before the last | each flash phase of a save is staged at eight phases spread evenly across its heavy step's period, a step a pass, the window opening after the save's own flash event |
| save: a channel left out of the held load | every receive channel is held at its contract refill rate with its bursts through a save's stated worst case |
| save: the held load a burst once, then nothing | every receive channel is held at its contract refill rate with its bursts through a save's stated worst case |
| save: the starved save without its grandmaster flood | save-starved adds a grandmaster change as every pass starts from its change, save-held does not |
| save: four tick phases a flash phase | each flash phase of a save is staged at eight phases spread evenly across its heavy step's period |
| save: the program phase spread across one tick, not its step's two | each flash phase of a save is staged at eight phases spread evenly across its heavy step's period |
| save: the blank check staged after the first page program | each flash phase of a save is staged at eight phases spread evenly across its heavy step's period |
| save: the verify staged while the pages are programmed | each flash phase of a save is staged at eight phases spread evenly across its heavy step's period |
| save: the held AECP channel bursts with its change, the SET_NAME's token not yet back | the held AECP channel's first burst comes one refill period after the change |
| steps: a pass that carries a step and writes nothing to the mailbox is left out | every pass that carries the store's step is counted, a pass that writes nothing to the mailbox and a work pass alike |
| steps: a work pass that carries a step is left out | every pass that carries the store's step is counted, a pass that writes nothing to the mailbox and a work pass alike |
| save: the in-flight change's bound leaves out the save in flight | a change marked while a save is in flight, after its capture took the change's first record, waits for the rest of that save |
| save: the in-flight change waits for every step of the save in flight | a change marked while a save is in flight, after its capture took the change's first record, waits for the rest of that save |
| save: the in-flight change waits for its own first-dirty window where that is longer (earlier rule) | a change marked while a save is in flight, after its capture took the change's first record |
| save: the second change timed to the save in flight | a change marked while a save is in flight is timed from its mark to durable in the next save |
| save: a second change not marked while the save is in flight is graded | a change marked while a save is in flight is timed from its mark to durable in the next save |
| save: the second change the same name as the first | a change while a save is in flight is a SET_NAME of the entity to another value |
| save: the second change marked before the save in flight's capture | a change while a save is in flight is a SET_NAME of the entity to another value |
| aged: the opening age counts TICK records, not their centiseconds | an aged window is graded only at the age its name declares |
| aged: the age counted from the window's lead, not from its last step | an aged window is graded only at the age its name declares |
| aged: a pass that took nothing before the window does not end the age | an aged window is graded only at the age its name declares |
| aged: a window opened at another age than its name declares is graded | an aged window is graded only at the age its name declares |
| aged: an aged step's work pass is read as not aged | an aged window is graded only at the age its name declares |
| aged: a window at the limit that drains before its aged step is refused | an aged window is graded only at the age its name declares |
| aged: a window at the age limit with no aged step in it is graded | an aged window is graded only at the age its name declares |
| aged: a window that closed before its centisecond is refused | an aged window is graded only at the age its name declares |
| aged: a step a pass that took nothing ran is not counted | an aged window is graded only at the age its name declares |
| aged: the program phase's aged step need not be a page's issue | an aged window is graded only at the age its name declares |
| aged: the heavier aged step's plant is judged as a budget control | the heavier aged step's plant is caught by an aged window's row over its budget or its aged step over its stated cost |
| aged: one delay an aged window | each flash phase's aged window opens after the save's own flash event |
| aged: the delays across the tick's first 8.75 ms only | each flash phase's aged window opens after the save's own flash event |
| aged: windows at the age limit only | each flash phase's aged window opens after the save's own flash event |
| aged: the program phase's window one step short of a page's issue | each flash phase's aged window opens after the save's own flash event |
| notice: a retried notice later than its bound is a budget finding only | a retried notice later than its bound fails the run whatever the options record, and one within it passes |
| notice: a retried notice is held to its ceiling, not its bound | a retried notice later than its bound fails the run whatever the options record, and one within it passes |
| notice: the age-less plant is judged as a budget control | the age-less plant is caught only when every group's retried notice is later than its bound |
| notice: the port answers before the load | every retried notice group binds before its load, floods and holds every channel across the port's answer, and grades its held records from the load's mark |
| transmit: the aged build's plant is judged as a budget control | the aged build's plant is caught only when every group's timer-driven MRPDU is over its bound, not by another row |
| transmit: any row over its bound catches the aged build's plant | the aged build's plant is caught only when every group's timer-driven MRPDU is over its bound, not by another row |
| transmit: a timer's row ends at the first build, with no frame | another participant's build or MRPDU answers nothing for a run-out, for either application on either interface: absent where its owner builds nothing, late where a build comes only past the bound; the owner's own build that sends nothing is empty though the other's MRPDU follows in its run, no row; the owner's own MRPDU on time is released and times the owner's row |
| transmit: a timer's row starts at its entry, not at the deadline | a LeaveAll whose owner's join timer still runs is timed from that timer's run-out, its transmit opportunity: 1 ms after the 1,180 ms TICK, though 131 ms after the run-out, and sent there |
| transmit: THE TRANSMIT's row held one over CTRL_LOOP_TX_BOUND_MS | THE TRANSMIT's row is held to CTRL_LOOP_TX_BOUND_MS as ctrl_loop.h derives it, never a typed figure (#894's held-egress ruling, item (b)(i)) |
| transmit: THE TRANSMIT's row held to T_svc's 20 ms (earlier rule) | THE TRANSMIT's row is held to CTRL_LOOP_TX_BOUND_MS as ctrl_loop.h derives it, never a typed figure (#894's held-egress ruling, item (b)(i)) |
| transmit: an MRPDU a timer owes timed from its run-out, not its participant's transmit opportunity (earlier rule) | a LeaveAll whose owner's join timer still runs is timed from that timer's run-out, its transmit opportunity: 1 ms after the 1,180 ms TICK, though 131 ms after the run-out, and sent there |
| transmit: a build that sends nothing late only past the last join callback before it, any participant's (earlier rule) | a build that sends nothing is late past THE TRANSMIT's bound after its timer's owner's first transmit opportunity, from the posted TICKs: not after another participant's join callback (late at 59.979 ms, a callback at 1,330 ms or not) nor its running join timer; the owner's own running one holds it |
| transmit: an expiry with no owner recorded given the participant whose opportunity is latest (the fallback restored) | an MRP timer's run-out with no owner recorded at its expiry, or its owner recorded unresolved, is unowned, named and fails the run whatever its builds sent: no other participant's opportunity stands in, and its frames are still its builds' |
| transmit: an unowned run-out not failing the run | an MRP timer's run-out with no owner recorded at its expiry, or its owner recorded unresolved, is unowned, named and fails the run whatever its builds sent: no other participant's opportunity stands in, and its frames are still its builds' |
| transmit: a run-out with no build after it held to the latest of every participant's opportunity (earlier rule) | a run-out with no build after it is absent past THE TRANSMIT's bound after its owner's first transmit opportunity, though another participant's join timer runs on, for either application on either interface; a log that ends first leaves it unresolved |
| transmit: a build's first frame answering a run-out whichever participant's, timed from that participant's opportunity (earlier rule) | another participant's build or MRPDU answers nothing for a run-out, for either application on either interface: absent where its owner builds nothing, late where a build comes only past the bound; the owner's own build that sends nothing is empty though the other's MRPDU follows in its run, no row; the owner's own MRPDU on time is released and times the owner's row |
| transmit: another participant's MRPDU credited to a run-out, timed from its owner | another participant's build or MRPDU answers nothing for a run-out, for either application on either interface: absent where its owner builds nothing, late where a build comes only past the bound; the owner's own build that sends nothing is empty though the other's MRPDU follows in its run, no row; the owner's own MRPDU on time is released and times the owner's row |
| transmit: a build's recorded participant ignored, every build from the owner's opportunity taken for the owner's | another participant's build or MRPDU answers nothing for a run-out, for either application on either interface: absent where its owner builds nothing, late where a build comes only past the bound; the owner's own build that sends nothing is empty though the other's MRPDU follows in its run, no row; the owner's own MRPDU on time is released and times the owner's row |
| transmit: a run-out settled by the first build after it, whichever participant's (earlier rule) | another participant's build or MRPDU answers nothing for a run-out, for either application on either interface: absent where its owner builds nothing, late where a build comes only past the bound; the owner's own build that sends nothing is empty though the other's MRPDU follows in its run, no row; the owner's own MRPDU on time is released and times the owner's row |
| transmit: a build with no participant recorded that sends nothing taken for the owner's | a build whose participant the testbench did not record, sending nothing, is never taken for the owner's build that sends nothing: the owner's MRPDU 131 ms later is late, for either application on either interface |
| transmit: the owner's own build before its transmit opportunity settling its run-out | the owner's own build before its transmit opportunity settles nothing: its MRPDU at the opportunity is released and times its row, for either application on either interface |
| transmit: a timer's row started at the earliest opportunity of its commit's participants (earlier rule) | a timer's row starts at its owner's first transmit opportunity, for either application on either interface, though its commit carries another participant's MRPDU whose opportunity came earlier |
| transmit: the participant's join timer run out a centisecond early | a LeaveAll whose owner's join timer still runs is timed from that timer's run-out, its transmit opportunity: 1 ms after the 1,180 ms TICK, though 131 ms after the run-out, and sent there |
| leaveall: a LeaveAll past its first transmit opportunity not failing the run | a LeaveAll its owner sends after an MRPDU without it, a transmit opportunity skipped, is named; one past THE TRANSMIT's bound after its first opportunity is named late |
| leaveall: a late LeaveAll not failing the run | a LeaveAll its owner sends after an MRPDU without it, a transmit opportunity skipped, is named; one past THE TRANSMIT's bound after its first opportunity is named late |
| leaveall: any MRPDU taken for the LeaveAll | a LeaveAll its owner sends after an MRPDU without it, a transmit opportunity skipped, is named; one past THE TRANSMIT's bound after its first opportunity is named late |
| leaveall: the participants' applications not told apart | a join interval is two MRPDUs of one participant, the second one a join timer released: 170 ms holds, no single interval has a floor, and 232 ms, Table 4.3's 240 less the 100 Mb/s T_egress, holds |
| leaveall: a Listener vector's FourPackedEvents not skipped | an MRPDU's LeaveAll is read from its VectorHeaders, MSRP's past its AttributeListLength and a Listener vector's FourPackedEvents |
| leaveall: an expiry bound to the participant whose LeaveAll comes first after it, not its recorded owner (earlier rule) | no MRPDU of its owner after a run-out is absent and named where the log runs on past the owner's opportunity and the bound, and unresolved, not named, where it ends first |
| leaveall: an expiry with no owner, or its owner unresolved, taken for interface 0's MSRP | a LeaveAll timer's run-out with its owner recorded unresolved, or with no owner recorded, is unowned and named, never bound to the LeaveAll that comes first |
| leaveall: the participants' interfaces not told apart | a participant's join intervals are its own, and two MRPDUs with a periodic or LeaveAll timer, or no join timer, between them are none |
| leaveall: an unowned LeaveAll not failing the run | a LeaveAll timer's run-out with its owner recorded unresolved, or with no owner recorded, is unowned and named, never bound to the LeaveAll that comes first |
| leaveall: an absent LeaveAll taken for an unresolved one | no MRPDU of its owner after a run-out is absent and named where the log runs on past the owner's opportunity and the bound, and unresolved, not named, where it ends first |
| register: a burst's last record named on interface 0, whatever interface it arrives on | every probe's own frame arrives on the interface its name says |
| expiry: its frame is an owed frame's (earlier rule) | a timer expiry's frame is its own item's, with the event that noted it, and no owed frame's |
| expiry: its frame makes the poll an owed frame's as well | a timer expiry's frame is its own item's, with the event that noted it, and no owed frame's |
| expiry: one that sends no frame is the base's | an expiry that sends no frame is its own item too, not the base's |
| expiry: held without the event that noted it | a timer expiry's frame is its own item's, with the event that noted it, and no owed frame's |
| expiry: charged an earlier pass's event | an expiry is not charged an earlier pass's event |
| expiry: held to 1x1's cost at every shape | an ACMP timer expiry is stated at the cost the load charges its event, at every point |
| expiry: held to no cost | each heavy item at its stated cost fits it and one a cycle over does not |
| expiry: served without an event to have noted it, at no more cost (earlier rule) | a timer expiry with no call of the event handler left in its pass to have noted it is named and fails |
| expiry: two in one pass, each charged the lightest event | two expiries in one poll are two items, each charged the dearest call of the event handler in the pass |
| expiry: only a poll's first is an item | two expiries in one poll are two items, each charged the dearest call of the event handler in the pass |
| expiry: outside every pass's polls, held to nothing (earlier rule) | a timer expiry outside every pass's polls is named and fails |
| polls: that did not return, held to nothing (earlier rule) | polls that did not return, the log's last pass's too, and a last poll without its first are named and fail |
| polls: the log's last pass's, excused where they did not return | polls that did not return, the log's last pass's too, and a last poll without its first are named and fail |
| polls: a last poll without its first, held to nothing | polls that did not return, the log's last pass's too, and a last poll without its first are named and fail |
| polls: a group with no pass whose polls returned is taken (earlier rule) | a group with no pass whose polls returned is refused |
| log: one that lost a line is taken (earlier rule) | a log that lost any one of its lines, or holds one more than the testbench printed, is refused, and a whole one taken |
| log: one whose testbench lost a traced call is taken (earlier rule) | a log whose testbench lost a traced call is refused |
| log: one that states no number of lines gets a verdict (earlier rule) | a log that states no number of lines is refused, for comparison only |
| log: a short span line is passed over (earlier rule) | a span line without its five fields is refused |
| span: ends behind the instruction before its entry (earlier rule) | a handler another one's last jump enters ends at the return address of the call, with that one, and a called one at its own |
| span: one entered again before its return is not lost (earlier rule) | a traced call entered again before its return and one still open are lost |
| span: one still open at the end is not lost | a traced call entered again before its return and one still open are lost |
| log: the last idle passes are cut ones whatever the testbench (earlier rule) | the last idle passes of a log with its number of lines are whole ones |
| record: one shorter than a frame is a send (earlier rule) | a committed TX record the mailbox refuses, an empty one among them, is no send: its log is refused, by its fault |
| record: one of another kind is a send (earlier rule) | a committed TX record the mailbox refuses, an empty one among them, is no send: its log is refused, by its fault |
| record: one with a reserved bit set is a send (earlier rule) | a committed TX record the mailbox refuses, an empty one among them, is no send: its log is refused, by its fault |
| record: one its head cuts is a send (earlier rule) | a committed TX record the mailbox refuses, an empty one among them, is no send: its log is refused, by its fault |
| record: one for an interface the image lacks is a send (earlier rule) | a committed TX record the mailbox refuses, an empty one among them, is no send: its log is refused, by its fault |
| polls: a head write that sends nothing is a send (earlier rule) | a head write that sends no frame makes no owed frame: its poll's time stays the base's |
| stated: a head write that sends nothing is a build's second frame (earlier rule) | a head write that sends nothing makes a build of one no build of two |
| catch: a refusal of a valid record is a row that fails its check (earlier rule) | a mutant whose refusal of a valid held record ends the group is not caught |
| catch: a group's SystemExit ends the self-test (earlier rule) | a group that ends the run by SystemExit is an error, not the self-test's own status |
| catch: an exception is a catch (earlier rule) | a mutant that ends its group in an exception is not caught |
| catch: any failing check is a catch (earlier rule) | a mutant is caught by the check it names alone |
| catch: a mutant's missing row passes | a mutant has one row, a row a mutant and a check that exists |
| catch: the first of several checks whose names begin so is taken | a row may give the beginning of a check's name |
| load: compared before it is rounded | the load gate refuses a load compared at more or fewer than two digits: 0.804 refused, or 0.805 or 0.806 passed |
| load: rounded down | the load gate refuses a load compared at more or fewer than two digits: 0.804 refused, or 0.805 or 0.806 passed |
| base: a statement over the held rows passes | the flip check refuses a base one step over the largest its held rows allow |
| base: a statement at the largest base refused | the flip check refuses a base at the largest its held rows allow |
| base: the row that binds not named | the flip check refuses the row that binds not the last queued notice at 1x1/1if and not THE TRANSMIT's at 8x8/1if |
| base: the largest base a step too high | the flip check refuses a largest base at which a held row fails, or above which every one still holds |
| base: the largest base a step too low | the flip check refuses a largest base at which a held row fails, or above which every one still holds |
| load: the compute of 32x32/2if for 0.80 | the flip check refuses the reported compute of 32x32/2if not for a load of 0.70 |
| layouts: the cheapest group's base | a layout's base is the dearest of its groups', whichever group has it |
| layouts: the first group's base | a layout's base is the dearest of its groups', whichever group has it |
| layouts: judged by the dearest pair | one layout alone does not make a change red |
| layouts: a dearer change passes | a mean difference over 1 % is red, one at it is not |
| layouts: twice the bound | a mean difference over 1 % is red, one at it is not |
| layouts: a run compared with its own record | a record to compare with that is the one the run writes is refused before a build, by any name, and kept |
| layouts: a refused run's record compared | a refused run's record is compared with nothing |
| layouts: before less after | the layouts are compared one by one |
| layouts: records of two arms compared | records of another point, arm or group, without every layout, or of a refused run are refused |
| layouts: the own layout by the record's order | the image's own layout is the one without space, whatever the order of a record's keys |
| layouts: refusals not taken into the record | a refusal at one layout, clean ones after it, ends the run with 1 and its record is none to compare with |
| layouts: each layout's refusals replace the ones before | a refusal at one layout, clean ones after it, ends the run with 1 and its record is none to compare with |
| layouts: the record says no planted change | a planted change's run says so in its record, which is none to compare with |
| layouts: the record says no arm | a run's images and its record are of its arm and its point, and a record of another arm or point is refused |
| layouts: the image built without its arm | a run's images and its record are of its arm and its point, and a record of another arm or point is refused |
| layouts: the record says 8x8/2if at every point | a run's images and its record are of its arm and its point, and a record of another arm or point is refused |
| layouts: a failed simulator's group left out | a build, a simulator or a grading that fails at one layout ends the run with its error and leaves no record |
| layouts: an unknown group beside a good one taken | an unknown group beside a good one ends the run before a group runs and leaves no record |
| layouts: only the first group's results recorded | a run's record holds every layout's dearest group, the second one here, and a clean run may be compared with |
| layouts: every layout's groups run on the first one's image | each layout's groups run on its own image and its own flash image |
| layouts: each layout's groups run on its neighbour's image | each layout's groups run on its own image and its own flash image |
| layouts: every layout given the first one's flash image | each layout's groups run on its own image and its own flash image |
| layouts: a build that fails left out | a build, a simulator or a grading that fails at one layout ends the run with its error and leaves no record |
| layouts: a grading that fails left out | a build, a simulator or a grading that fails at one layout ends the run with its error and leaves no record |
| layouts: a refused run judged by the record before it | a refused run's record is compared with nothing |
| layouts: a refused run compared all the same, and still ended with 1 | a refused run's record is compared with nothing |
| layouts: a record that does not say what was refused taken | a record that does not say what was refused, or what was planted, is none to compare with |
| layouts: a record that does not say what was planted taken | a record that does not say what was refused, or what was planted, is none to compare with |
| layouts: a record whose refusals are null taken | a record that does not say what was refused, or what was planted, is none to compare with |
| layouts: a record whose plant is null taken | a record that does not say what was refused, or what was planted, is none to compare with |
| layouts: every layout the same image | each layout has its own space, the first the image's own |
| layouts: a layout's space held to the product's entry | each layout's image may pass its point's entry by its own space only |
| layouts: the ledger not raised | each layout's image may pass its point's entry by its own space only |
| polls: the declined offers held to three a send | declined ACMP offers over two a sent owed frame and one are refused, named with the sends |
| notice: a queued notice's bound is the first's | a queued notice's bound is the constants' for each shape, the last queued notice's 135 ms at 1x1/1if |
| notice: the first of a queue is held to the queue's bound | a queue's first notice's bound is the constants', T_svc at one interface and 22 ms at two |
| notice: the first of a queue is held to T_svc at both points (earlier rule) | a queue's first notice's bound is the constants', T_svc at one interface and 22 ms at two |
| load: any window may hold the flood's last change | an aged window may hold the flood's last change past its row's, one and no more, and no fewer; a window under no flood holds its row's exactly |
| load: an aged window may hold no more than its row's | an aged window may hold the flood's last change past its row's, one and no more, and no fewer; a window under no flood holds its row's exactly |
| stated: no pass is held to its cost | a build pass at its stated cost fits it and one a cycle over it does not |
| stated: a pass over its cost is no finding | a pass over its stated cost is named, with the cost it passed |
| stated: one point's costs at both | each point has its own stated costs |
| stated: a build of one is held to a build of two's cost | a build of one MRPDU has a cost of its own, under a build of two's |
| stated: a pass whose round did something is held too | a pass whose round did something is not its work alone, and a pass that neither built nor stepped has no stated cost |
| stated: a round that found nothing leaves no work alone | a round that found nothing to do leaves the pass its work alone |
| stated: an aged step's silent pass is not held | an aged step in a pass that wrote nothing to the mailbox is held too |
| stated: an aged step is not held | a step pass at its stated cost fits it and one a cycle over it does not |
| stated: in bus cycles, not CPU time | a build pass at its stated cost fits it and one a cycle over it does not |
| re-declared: no re-declaring build pass is held to its cost | at 1x1/1if a re-declaring build pass at its stated cost fits it and one a cycle over is named |
| re-declared: a frame without a Listener Message re-declares | a registering group with no build pass committing a Listener Message is refused |
| re-declared: held at every shape | at 8x8/1if, whose re-declarations take a slice of their own, and in another group nothing is held |
| re-declared: no group registers | at 1x1/1if a re-declaring build pass at its stated cost fits it and one a cycle over is named |
| save: a save's window carries no defined load | an aged window may hold the flood's last change past its row's, one and no more, and no fewer; a window under no flood holds its row's exactly |
| save: a window outside its flash phase is graded | a save's window is refused unless it opens inside its flash phase of the first save |
| save: the phase read off the last save, not the first | a save's window is refused unless it opens inside its flash phase of the first save |
| round: no round is held to its cost | a round at its stated cost, by notices built and attempts refused, fits it and one a cycle over it does not |
| round: a refused attempt is free | each point's round costs are its headers' own, a notice to 16 recipients cheaper than one to 32 |
| round: one point's costs at both | each point's round costs are its headers' own, a notice to 16 recipients cheaper than one to 32 |
| round: 8x8/1if's round costs at the interface count's (earlier rule) | a round at 8x8/1if is held to its shape's cold start and refused attempt |
| round: a round held at its point's interface count, not the image's shape (earlier rule) | a round at 8x8/1if is held to its shape's cold start and refused attempt |
| round: the notices it built are not counted | a round at its stated cost, by notices built and attempts refused, fits it and one a cycle over it does not |
| round: calls outside it are counted | calls outside a round count none of its notices or attempts |
| round: in bus cycles, not CPU time | a round at its stated cost, by notices built and attempts refused, fits it and one a cycle over it does not |
| slice: no slice is held to its length | a slice of SRP's records at the stated length fits it and one a cycle over does not |
| slice: the stated length doubled | each point's slice is ctrl_loop.h's stated length at it, the slice rule's at 1x1/1if, 1,300 us at 8x8/2if |
| slice: one point's length at both | a slice at one interface is held to that point's length |
| slice: SRP's records are not a slice | a slice of SRP's records at the stated length fits it and one a cycle over does not |
| slice: a pass of one record held to its pass alone doubled | a pass of one SRP record at 8x8/1if is held to the record's pass alone |
| slice: a pass of one record held to the slice | a pass of one SRP record at 8x8/1if is held to the record's pass alone |
| slice: SRP's slice from its first record | a slice of SRP's records at the stated length fits it and one a cycle over does not |
| slice: a build pass is not a slice | a slice of THE TRANSMIT's build at the stated length fits it and one a cycle over does not |
| slice: a build pass's round a slice of its own | a slice of THE TRANSMIT's build at the stated length fits it and one a cycle over does not |
| slice: in bus cycles, not CPU time | a slice of SRP's records at the stated length fits it and one a cycle over does not |
| polls: no base is held to its cost | a pass's base at its stated cost fits it and one a cycle over does not, every item inside it subtracted |
| polls: no item is held to its cost | each heavy item at its stated cost fits it and one a cycle over does not |
| polls: no SRP record's apply is held to its retry's cost | an SRP record's own apply, outside the polls, is held to its retry's stated cost: at it fits, a cycle over does not, and neither is a polls item |
| polls: the items are not taken from the base | a pass's base at its stated cost fits it and one a cycle over does not, every item inside it subtracted |
| polls: an ACMP or AECP call that sent nothing is an item | an ACMP call that committed no ACMP frame is the base's |
| polls: an item after the polls is theirs | a pass's base at its stated cost fits it and one a cycle over does not, every item inside it subtracted |
| polls: an item nested in another is counted twice | an item inside another is counted once, as the outer one |
| polls: an ACMP item carries the redelivery's offers (earlier rule) | an ACMP item is its send: the kept record's re-offer and the records the redelivery hands to their handler are subtracted from it and from the base |
| polls: no offer is the kept record's re-offer, so none is told declined | an offer the kept record's re-offer follows is declined and held to its own cost |
| polls: no declined ACMP offer is held to its cost | a declined ACMP offer over its stated cost, and a kept command's accepted offer over the ACMP record's, are named, with the cost each passed |
| polls: no kept command's accepted offer is held to its cost | a declined ACMP offer over its stated cost, and a kept command's accepted offer over the ACMP record's, are named, with the cost each passed |
| polls: a kept command's accepted offer held to the send's cost, not the record's | an offer the kept record's re-offer follows is declined and held to its own cost |
| polls: the declined offers held to no bound | declined ACMP offers over two a sent owed frame and one are refused, named with the sends |
| joins: no join interval held to its range | a join interval over 240 ms less a rate's T_egress is named with its participant and the rate, each rate graded on the same run |
| joins: a floor of the armed 180 ms on each interval (the old lower edge) | a join interval is two MRPDUs of one participant, the second one a join timer released |
| joins: one rate graded, the fastest | a join interval is two MRPDUs of one participant, the second one a join timer released |
| joins: no count of a participant's commits in 1.5 x JoinTime | four commits of a participant within 270 ms, 1.5 x JoinTime's least, are named; four over 270 ms are not (802.1Q-2018 10.7.11) |
| joins: the count over 1.5 x 190 ms | four commits of a participant within 270 ms, 1.5 x JoinTime's least, are named; four over 270 ms are not (802.1Q-2018 10.7.11) |
| joins: the join timer's arming not checked | the join timer armed under 18 cs is refused, at 18 cs it is not |
| joins: an MRPDU a join timer did not release taken for a join's | a participant's join intervals are its own, and two MRPDUs with a periodic or LeaveAll timer, or no join timer, between them are none |
| joins: a periodic or LeaveAll timer's MRPDU taken for a join's | a participant's join intervals are its own, and two MRPDUs with a periodic or LeaveAll timer, or no join timer, between them are none |
| joins: any participant's periodic or LeaveAll timer ending a participant's interval | another participant's periodic or LeaveAll timer hides no join interval |
| joins: a commit's release taken for every participant's in it | another participant's periodic or LeaveAll timer hides no join interval |
| joins: the participants' applications not told apart | a join interval is two MRPDUs of one participant, the second one a join timer released |
| joins: any two MRPDUs, with no join timer between | a join interval over 240 ms less a rate's T_egress is named with its participant and the rate, each rate graded on the same run |
| joins: a run-out's builds sought within 100 ms of it (earlier rule) | a run-out's build past THE TRANSMIT's bound is late and named |
| joins: the wire's 240 ms held at the commit, T_egress uncounted | a join interval is two MRPDUs of one participant, the second one a join timer released |
| joins: a late build taken for an on-time one | a run-out's build past THE TRANSMIT's bound is late and named |
| joins: a late build's run-out not failing the run | a run-out's build past THE TRANSMIT's bound is late and named |
| joins: an absent build taken for an unresolved one | no build after a run-out is absent and named where the log runs on past THE TRANSMIT's bound |
| joins: an unresolved build taken for one that owes nothing | no build after a run-out is absent and named where the log runs on past THE TRANSMIT's bound |
| joins: a frame its build left owed not the build's | a frame its build left owed, which the poll sends a pass later, is that build's: the run-out released it and ends a join interval |
| polls: one point's costs at both | each point's polls costs are stated, every item's, a long notice's, a declined ACMP offer's and the base's, the 8x8/2if base dearer than the 1x1/1if's |
| polls: in bus cycles, not CPU time | a pass's base at its stated cost fits it and one a cycle over does not, every item inside it subtracted |
| polls: a long notice is the aecp item's | a notice longer than AECP_FAN_BYTES is a long notice's item at its own stated cost: at it fits, a cycle over does not, and neither is the aecp item's |
| polls: a long notice's item is held to no cost | a notice longer than AECP_FAN_BYTES is a long notice's item at its own stated cost: at it fits, a cycle over does not, and neither is the aecp item's |
| polls: a long notice is any AECP frame over the fan port's | a notice of AECP_FAN_BYTES, or a longer solicited response, is the aecp item's |
| long notice: a group that measured none is taken | the largest legal notice's group that measured no long notice is refused, and only that group |
| polls: a reference control held to no margin | the SRP record cut's control is held to this image's unplanted SRP record, not to a stated cost, with a margin of 5 % |
| polls: a reference control read against its own planted run | a reference control is caught by a planted record more than its margin dearer than the unplanted one, and escapes at the margin, at the same cost and cheaper |
| polls: a reference control's refusals ignored | a reference control escapes with a refusal in either run, or without its group in either |
| polls: a reference control's other run without its variant | a reference control's other run is its group alone on this point's unplanted image, at its variant and core, in the build directory's reference |
| polls: a reference control's other run in the planted build's place | a reference control's other run is its group alone on this point's unplanted image, at its variant and core, in the build directory's reference |
| polls: the SRP record cut's control held to its stated cost | the SRP record cut's control is held to this image's unplanted SRP record, not to a stated cost, with a margin of 5 % |

A mutant whose name ends in "(earlier rule)" restores a rule this harness had before these checks, so its check is the test that fails on that rule.
The self-test reads this table and holds each mutant to its row ([`selftest_catches.py`](selftest_catches.py)): it runs the group the named check is in, and the mutant is caught only when that check fails.
An exception is no catch, a `TypeError` of an outdated mutant, a refusal of the grader's and a `SystemExit` alike: the self-test fails and prints it.
It also fails on a mutant without a row, a row without a mutant and a row that names no check; a row may give the beginning of a check's name, if only one check's name begins so.

Regenerate the fixture only through its generator, from a fresh 1x1 run of the `fixture` group.
The committed fixture and its oracle were recorded on the cacheless core, so the run selects it:

```sh
python3 -B tb/verilator/ctrl_service_budget/run.py --point 1x1 \
  --build-dir /tmp/budget-fixture --fetch-l1 none --groups fixture --record-budget-findings
python3 -B tb/verilator/ctrl_service_budget/selftest.py --write-fixture \
  /tmp/budget-fixture/results/fixture.log /tmp/budget-fixture/build.json
```

The planted store step runs a save's windows with the loop taking THE STEP in every pass and handing it a deadline no pass reaches, so the store takes its flash step in whatever pass owes it, as it did before THE STEP:

```sh
python3 -B tb/verilator/ctrl_service_budget/run.py --point 8x8 \
  --build-dir /tmp/budget-store-step --mutation store-step-unbounded
```

It must give, in some window, a pass over the share while every row of that window fits its budget, with no refusal: the share sees what the rows do not. It then prints `CONTROL store-step-unbounded caught`, with how many windows the share alone catches and how many a row catches as well; no such window, or a refusal, is `ESCAPED`.

The planted age limit's removal runs `save-starved` with the step taken only in a pass that took no input, as before THE STEP's age limit:

```sh
python3 -B tb/verilator/ctrl_service_budget/run.py --point 8x8 \
  --build-dir /tmp/budget-store-ageless --mutation store-step-ageless
```

Its save must not be durable within its stated worst case, with no refusal: it prints `CONTROL store-step-ageless caught`; a save within it, or a refusal, is `ESCAPED`.

The planted heavier aged step runs the verify's aged windows at the age limit with the pass given whole to an aged step holding the CPU 0.8 ms longer, by the step's own clock, about one read-back step more:

```sh
python3 -B tb/verilator/ctrl_service_budget/run.py --point 8x8 \
  --build-dir /tmp/budget-aged-heavier --mutation store-step-aged-heavier
```

Some aged window's row must go over its budget, or its aged step over the cost `ctrl_loop.h` states for it (`whole_grade.py`), with no refusal and no pass over the share: it prints `CONTROL store-step-aged-heavier caught`, naming the windows; every row within its budget and every aged step within its cost, a miss outside the aged windows only, a refusal or a pass over the share is `ESCAPED`.

The planted round without a pass given whole runs the retried notice's groups with a change notice taken only in a pass that took no input and dispatched no centisecond, or beside an aged step or a build:

```sh
python3 -B tb/verilator/ctrl_service_budget/run.py --point 8x8 \
  --build-dir /tmp/budget-retry-ageless --variant answering-later --mutation retry-ageless
```

Under the flood every retry then waits for the next aged step's pass, so every group's retried notice must be committed later than its 20 ms, or not within its window at all, with no other refusal: it prints `CONTROL retry-ageless caught`, naming the groups; any group within its bound, or a refusal, is `ESCAPED`.

The planted age on the build runs the same groups with an MRPDU owed held 300 passes before THE TRANSMIT's pass:

```sh
python3 -B tb/verilator/ctrl_service_budget/run.py --point 8x8 \
  --build-dir /tmp/budget-transmit --variant answering-later --mutation transmit-aged
```

Every group's timer-driven MRPDU must then be over its bound, `CTRL_LOOP_TX_BOUND_MS`, with no refusal: it prints `CONTROL transmit-aged caught`, naming the groups; any group within its bound, a miss in another row, or a refusal is `ESCAPED`.

The declared or withdrawn Talker's notice (#936, [`talker_notice.py`](talker_notice.py)) has two planted defects, each run on every `talker-notice-<k>` group of the `talker-notices` arm.
The first drops the notice: the AECP bridge raises no STREAM_OUTPUT GET_STREAM_INFO from SRP's record. The second delays it: the bridge holds the record 25 ms from the pass that first sees it, past the row's 20 ms:

```sh
python3 -B tb/verilator/ctrl_service_budget/run.py --point 1x1 \
  --build-dir /tmp/budget-declared-dropped --variant talker-notices --mutation declared-notice-dropped
python3 -B tb/verilator/ctrl_service_budget/run.py --point 1x1 \
  --build-dir /tmp/budget-declared-delayed --variant talker-notices --mutation declared-notice-delayed
```

Both rows of every group must then fail for the plant's reason, each named by its row, with no other refusal: no notification to any registration for the dropped notice, a notice committed later than its bound after its event's commit for the delayed one. It prints `CONTROL declared-notice-dropped caught` or `CONTROL declared-notice-delayed caught`; a row within its bound, a row failing for the other reason, or another refusal is `ESCAPED`.

The polls by source have two planted defects, each run on the `backlog` group, whose link change makes SRP withdraw and rebuild each interface.
The first rebuilds through the participants' creation itself, not as the rebuild item (`open_interface` stays in the image, never taken, so its code layout and hot list hold), so the pass that rebuilds carries the rebuild in its base; the second creates the participants twice, so the rebuild item is heavier than its stated cost:

```sh
python3 -B tb/verilator/ctrl_service_budget/run.py --point 8x8 \
  --build-dir /tmp/budget-polls-base --mutation polls-rebuild-in-the-base
python3 -B tb/verilator/ctrl_service_budget/run.py --point 8x8 \
  --build-dir /tmp/budget-polls-twice --mutation polls-rebuild-twice
```

Each must print its `STATED` line in `backlog`, a pass's polls base over its stated cost for the first and a rebuild item over its stated cost for the second, with no refusal: `CONTROL polls-rebuild-in-the-base caught` and `CONTROL polls-rebuild-twice caught`; no such line, or a refusal, is `ESCAPED`.

The round 26 ruling's two cuts have a planted defect each that restores the old cost (#665, [issuecomment-6779973927](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6779973927), items 2 and 3): the notice's fan-out as it was, each registration found from the recipient's index and each frame addressed through the put helpers' calls, run on `aecp-fanout`; and SRP's StreamID and MAC comparisons through `memcmp`, run on `notice-every-2` in the `answering-every-port` arm, the group with the heaviest SRP record:

```sh
python3 -B tb/verilator/ctrl_service_budget/run.py --point 8x8 \
  --build-dir /tmp/budget-notice-fan --mutation notice-fan-out-as-it-was
python3 -B tb/verilator/ctrl_service_budget/run.py --point 8x8 --variant answering-every-port \
  --build-dir /tmp/budget-srp-memcmp --mutation srp-compared-by-memcmp
```

The first must print its `STATED` line in its group, an AECP item over its stated cost, with no refusal: `CONTROL notice-fan-out-as-it-was caught`.
The second is held to this image's own unplanted record instead (#665, the [round 29 ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6828629878), item 2), since each stated cost is the larger of a new measurement and the committed table's: an image that makes the SRP record cheaper leaves its stated 365 us above both the cut and its reversal, and a control held to that cost escapes.
So the run measures `notice-every-2` twice, on the planted build and on this tree's unplanted image at the same point, variant and core, built in the build directory's `reference` (`run.reference_run`), and the control is caught where the planted group's heaviest SRP record apply (`poll_grade.RECORD`) is more than 5 % dearer than the unplanted one, the 5 % a stated cost carries over its measurement, with no refusal in either run (`poll_items.REFERENCE_CONTROLS`, `run.reference_verdict`): it prints `CONTROL srp-compared-by-memcmp caught`, with both figures.
A record within that margin, one at the same cost or cheaper, a refusal in either run or either run without its group prints `ESCAPED`. No stated cost is lowered, and the table rule is unchanged.
With `--reuse-build` or `--regrade` the run reuses `reference` as it reuses the planted build, and refuses it unless it is this point's unplanted image.

The load gate has planted defects (`load_grade.CONTROLS`) and one an arrival bound, which the self-test runs (`load_grade.ceiling_checks`) and `load_grade.py --selftest` prints: a cost raised over the ceiling at 8x8/2if, a load at the edge of the rounding (0.804 must pass, 0.805 and 0.806 must not), a cost raised at 1x1/1if that the gate's own ceiling must hold (`load_grade.CEILING`) and at 8x8/2if that the flip check's must (`flip_grade.FLIP`), an ACMP record's cost raised in the pin's column alone until its load at 1x1/1if passes 0.80, which the gate must refuse naming the pin's column and not the donor's, a cost the load needs missing from a point's table, a retained record's retries counted once a record rather than by the retry's own rule, the retry's rule planted in a copy of `srp_mbx.c` as a retry with nothing changed since the refusal and as a retry every pass a change allows (each leaves SRP's term with no source, `load_grade.RETRY_RULE`), AECP's owed frame charged once for every source rather than by what each sends (a dearer probe must raise the term by every registration's retries of it, a dearer notice by the records' share alone), a timer slot counted once a pass rather than at its expiry rate, a term with no source in the term list, a cost the graded column (tsn-c-stack #32's) states below the pin's though #32 does not move it, an SRP record's (`load_grade.WALK` names the costs it moves), and a column's name bound to the other column's table, which `--check` itself refuses (`load_grade.unbound`): the head's own binding must hold, and the tables swapped, the donor's column dropped and an equal copy of the donor's table must each be refused (`load_grade.binding_controls`); and for each period the load reads from the tree (each channel's refill, `tick_ms`, `holdoff_ms`, `SRP_JOIN_CS`, `CTRL_LOOP_STEP_AGE`, `ACMP_TMR_NO_RESP_MS`, `MAAP_PROBE_BASE_MS`, `ADP_ADVERTISE_MS` and a registration's probe retry), the period halved, which must raise the terms it sets (`load_grade.PERIODS`). Each must be refused; one that is not prints `ESCAPED`.
The flip check has its own for the load (`flip_grade.CONTROLS`), and for the rows by every source a control for each row at each point, which the self-test runs (`flip_grade.flip_checks`, through `load_grade.ceiling_checks`) and `flip_grade.py --selftest` prints: the 8x8/2if row at the pin against a ceiling a hundredth under its load, which must be refused, and a hundredth over it, which must pass; a cost raised over the ceiling; a cost the load needs missing; the ceiling other than 0.80 at 8x8/2if or 8x8/1if; `--load-only` with a cost raised over the ceiling, which must be refused, and with a row over its bound, which must pass, at both points; `--check` with the same raised cost, which must be refused naming the load, at both points; each run that holds no row of a point without its line of rows over their bounds or without one row's value; and the column graded with tsn-c-stack #32 read instead of the pin's. Then each row at each point against a bound a hundredth of a millisecond under its W, which must be refused, and over it, which must pass; each source a solved row counts left out, which must shorten its W; an SRP record's cost raised in the pin's column, which must lengthen R5; the rows read on the column graded with tsn-c-stack #32; `AECP_QUEUED_MS` planted in a copy of `aecp_mbx.h` past its 140 ms bound (at 1,250 ms) at 1x1/1if; a source the method's docstring names that a row does not count; and the bounds or the points other than decision D's. Then the arrival rules (`flip_grade.rule_controls`): the head's own rows holding every rule (`rows_grade.rule_findings` empty), a retained record retried once a pass, the earlier rule, which must be refused and lengthen 1x1/1if's R4, SRP's arrivals ahead of R4's record cut by AECP's whole burst, the earlier rule, which must be refused and shorten it, SRP's arrivals counted over the window less two records of AECP, an error of one record that moves no row at this head and that only a window off SRP's refill grid sees, which must be refused, a retained record's retry counted in an SRP row, the retry's rule planted out of a copy of `srp_mbx.c` (a retry every pass a change allows), and a datapath event dropped from the excluded list, each refused by name. For the built design's rows (`flip_grade.built_controls`): each row at each point against a bound a hundredth under its W and over it, each source a solved row counts left out, the built design breaking its own rules (`rows_tiers.broken`), and a default design other than the built one. For the rows #894's ruling of 2026-11-13 adds (`flip_grade.channel_controls`): a channel the loop serves with its rows dropped, which must fail the check; `ctrl_loop.h` stating THE TRANSMIT's figure under its row; and an added row's bound, or THE TRANSMIT's, other than the ruling's.

Three controls run the full harness, here on the cacheless core S2 measured them on:

```sh
python3 -B tb/verilator/ctrl_service_budget/run.py --point 1x1 \
  --build-dir /tmp/budget-slow-adp --fetch-l1 none --mutation slow-adp-rx
python3 -B tb/verilator/ctrl_service_budget/run.py --point 1x1 \
  --build-dir /tmp/budget-slow-shutdown --fetch-l1 none --variant shutdown-entry --mutation slow-adp-shutdown
python3 -B tb/verilator/ctrl_service_budget/run.py --point 1x1 \
  --build-dir /tmp/budget-as-built --fetch-l1 none --cpu-regions as-built
```

`slow-adp-rx` builds a scratch copy of the firmware whose ADP receive handler spins 32,000 turns first.
The `control` group's RCV_ADP_DISCOVER must miss its 20 ms budget: it measures 48.697 ms, and the run prints `CONTROL slow-adp-rx caught`.
The ordinary image measures the same path at 0.056 ms.
`slow-adp-shutdown` makes disabling ADP spin as long before its ENTITY_DEPARTINGs, in the `shutdown-entry` arm.
The `control-shutdown` group's SHUTDOWN, an instance of the same path, must miss its 20 ms budget: it measures 48.933 ms against 0.292 ms unplanted, and the run prints `CONTROL slow-adp-shutdown caught`.
The spin was 16,000 turns while T_svc was the 10 ms proposed, 24.6 ms on this core; at the approved budget that would have left 4.6 ms.
The controls are the cacheless core's.
Behind the split CPU's own caches, the 16 KiB fetch L1 and the data cache, the spin takes 17.3 ms at its 50 MHz (RCV_ADP_DISCOVER 17.322 ms, SHUTDOWN 17.411 ms), which fits the budget.
No spin count serves both cores: the `control-shutdown` group waits to 50 ms past the SHUTDOWN and then at most 20 ms for the loop to settle, and a spin that took 25 ms on the cached CPU would take about 70 ms on the cacheless one.
`as-built` hands the generator the SoC's regions unchanged, without the split SoC's pieces.
The run must refuse the boot with an access fault of cause 1 (a fetch) or cause 5 (a load), and prints `CONTROL as-built caught`.
Either is the decode defect of [#791](https://github.com/kebag-logic/milan-fpga/issues/791); which access meets it first depends on the image's layout (defect 1 in [Findings](#findings)).
The self-test requires both causes to be caught, and a clean boot or a trap of any other cause to escape.

With the CPU on `sys` at 100 MHz, at this head, the two spins measure 24.673 and 24.797 ms on the cacheless core, each over its 20 ms budget, and each control prints its `CONTROL ... caught`.
The figures here are the CPU at 50 MHz, with contract 2.3's face writer merged (#665); each control was run again there, and again with the per-pass share and the clock option, at that 50 MHz, with the same figures.
At that head `as-built` is caught with a load access fault, cause 5, at the start code's first `.data` copy load, the `lw` at 0x24 (`TRAP ... 0 5 00000020`; the trap line's last field is the last committed PC, the `bgeu` before it), on the cacheless core and behind the split's caches alike, and the run prints `CONTROL as-built caught`.
The generator's decode defect is the one `e76a755a` met with cause 1; the access that meets it first changed, because this head's 1x1 image has its `.data` load image above 0x8000 (defect 1 in [Findings](#findings)).
Before the merge, at `01879189` (round 9, whose harness and firmware are `bf1773c0`'s), the two spins measured 48.697 and 48.932 ms and `as-built` met the defect with cause 1.
On S1's branch, before this one merged it (`dev-soft-core` `f4c9ad4f`), the 16,000-turn `slow-adp-rx` measured 24.614 ms, and `as-built` met the defect with cause 5.
There the same run with the generator handed the regions' cover, so that the CPU decodes correctly and the image boots clean, was graded with no trap and printed `CONTROL as-built ESCAPED`.

## Limits

- One phase is measured per probe; the pass bound covers any phase under the same passes, not other loads.
- The ADP, AECP and SRP backlog rows are observed at their bucket's burst; the refill leg is one sample of sustained arrivals, not a bound.
- A composed window closes three quiet passes, or 500 ms, after its row's input is served; a record still unreleased then is reported with the time it had waited by the run's end, a lower bound of a wait the measurement does not see end.
- A record's service ends at the end of the pass that released it; lwSRP may keep a record for replay (`pending_rx`) and finish it in a later pass.
- SHUTDOWN is measured through a test-only entry, because the linked image never disables ADP.
- START_STREAMING calls a port the fixture leaves empty, so it is not run.
- SET_STREAM_FORMAT was refused in both arms, whose format port answered unsupported (`a_format` in the fixture at `e76a755a`), so its fan-out is not run.
  At this head that port is the face block's GSI window (`aecp_face.c`, `format`), which this SoC never answers, and arm B leaves it in place.
- The face block's datapath is held idle, as `milan_soc.CtrlMailbox` holds it, except for the commit acknowledgement: no window request is answered, and each commit is acknowledged at the contract's bound, `FACE_ACK_CYCLES` bus cycles after `fw_send_o` rises.
  A datapath that acknowledges sooner makes no commit wait longer than measured here.
  On the cacheless core it measures the same: the firmware's first F_STATUS read after a commit comes more than 64 bus cycles after it, so a one-cycle acknowledgement and one at the bound give identical figures.
  That comparison has not been run on the split's cache.
  Each window read is measured to its timeout.
- The lock expiry's notice (60 s after a LOCK_ENTITY) and the counter pushes are not run: the first is beyond the simulation's length, and the fixture changes no counter.
- The fixture's sources are never allocated, so a Listener Ready grants no licence; that path ends at the record's release.
- Ends are mailbox commits; wire departure, ingress, egress and the network (H-ACMP's round trip) are not measured.
- The flash's erase and program waits are zero, so F1's commit is measured as CPU work only; the saved-state store's cases on this SoC are [`nvm_split_target`](../nvm_split_target/README.md)'s.
- There is no datapath, no DDR3 and no packet traffic besides the stimulus; the CPU's DMA port carries only the record mover's moves.
- The firmware polls (`CTRL_MBX_WFI` undefined), as the fixture is linked.
- The two-interface fixture gives both interfaces the same MAC, as `ctrl_aecp_image.c` does.
- With the instruction cache, a fetch is observed as a line refill on the cache's bus; hits are on no bus and are not counted.
- The self-test's build check replaces the SoC export, which needs LiteX, with a recorder of the selection it is handed; `split_soc.build`'s own record (`soc.json`) is attested by each run's `build.json`, not by the portable self-test.
- The XIP arm runs every function but the reset entry and F1's flash driver from flash.
  The model's erase and program waits are zero, so it does not see a real part's read stall while it programs.
