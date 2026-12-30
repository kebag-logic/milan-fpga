<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# gptp_shadow -- the fabric slice, wide faces, loop closed in fabric

The whole slice the #114 splice instantiates: `KL_gptp_shadow` (the
0x88F7 tap, frame FIFO, byte serializer, the gptp-processor engine, the
adjfine latch, the TX gearbox and lane, the ticket and the ledger) beside
the real `timestamp_counter`, `KL_ptp_clock_validity`, the real
`KL_link_guard`, and `KL_gptp_gmii_launch` observing the wrapper's framed
octet stream as the stand-in MAC. The egress observation moved there with
[#360](https://github.com/kebag-logic/milan-fpga/issues/360): the stamper
that used to sit on the TX lane took its time at the datapath's MAC
boundary, which is upstream of everything the MAC queues, so the egress
time is now RECONSTRUCTED from an observed launch rather than captured
where the datapath passes the frame to the MAC. Unlike `tb/verilator/gptp_plane` (byte faces,
exact-integer model), this bench drives the WIDE faces and NO timestamp
ever enters from the harness: ingress stamps ride the tap's
commit-pulse side FIFO, egress results come from the launch observer
through the ledger, and delay/offset checks are range assertions around
harness-recorded fabric time. The three collision phases may DELAY one complete real
boundary tuple and replay that exact tuple after later raw returns; the
harness still supplies no timestamp or tag. The one-slot test gate lets
later returns pass and releases only on an idle raw cycle, so it does not
exercise the separate one-open-return limitation of donor #31.

| phase | claim |
|---|---|
| 1 | boot Pdelay_Req byte-exact through the gearbox; the boundary stamper supplies t1 by itself, and its extracted tags, sequenceId AND messageType, are that frame's (#214) |
| 1c | #214: hold the boot Pdelay_Req's real boundary tuple, inject a peer request with that same sequenceId, and let the response and its unclaimed Follow_Up stamps arrive first. The response stamp builds the response's own Follow_Up, the type-A stamp consumes no claim, and releasing the original type-2 tuple preserves the measured peer delay. Sequence-only credit goes red. |
| 2, 3 | a fabric-timed exchange lands on the harness-records expectation; asCapable at the second exchange, not the first |
| 4 | adopt; offset in range; a short closed loop locks the REAL counter against a +100 ppm master |
| 13 | #214: after the receipt timeout makes the plane grandmaster, let its Announce stamp dispatch, then hold the next real Sync tuple and inject a peer request with the same sequenceId. The response stamp must build Resp_FU, its type-A stamp must leave Sync pending, and only the released type-0 tuple may build Sync Follow_Up with that exact boundary time. Engine-face order is exactly `3,A,0`, with zero gate conflicts/event drops; Announce, Sync and Follow_Up also complete the positional all-six-type tag proof. |
| 14 | FPGA-gPTP #40: stop the real wide TX lane at a frame start and again in its body while two complete peer Pdelay_Req frames enter through the production tap/FIFO/parser path. Hold response 1's real boundary tuple, then send two valid Signaling chasers that reuse both donor message banks. Response 2 waits, survives that bank churn through its event snapshot, both responses retain their exact ingress `requestReceiptTimestamp`, and both Follow_Ups retain their own sequence, requestingPortIdentity and real egress boundary time with zero gate conflicts or event drops. |
| 15 | FPGA-gPTP #41: warm-reset with a real Pdelay_Req boundary tuple outstanding. The volatile gate and timer owner clear, request cadence restarts, and fabric-timed peer responses re-earn asCapable and autonomous mastership. |
| 16 | FPGA-gPTP #41: independently warm-reset with a real master Sync boundary tuple outstanding. The reset-armed cadence and announce-receipt timers recover asCapable/mastership and produce a fresh Sync/Follow_Up pair carrying the fresh boundary time. |
| 19 | FPGA-gPTP #107: four masterships through the slice and the real counter. Slaves of grandmasters 100 ppm fast and 100 ppm slow, each settled; the slow one again, left while a slew corrects a 1,500 ns offset; and one elected and lost before any pair. Each takeover latches rate 0, retires the slew and steps no phase, and the real counter then advances exactly 8 ns a clock. The Follow_Up TLV counts the mastership, carries the last slave offset, and its scaledLastGmFreqChange is rate 0 less the settled trim (both signs), present after a slewing slave, and 0 when no slave rate was written since the last mastership. After the slewing slave it has the settled arm's opposite sign (observed -3,235,644 against +3,517,186 at -100 ppm), because the slewing pair itself moves the servo integrator; it is graded as present only |
| 20 | FPGA-gPTP #106: a grandmaster announcing at a 1 s interval stops announcing while its pairs continue, so the announce receipt timeout ages the port three intervals after its Announce. The first master Announce reaches the lane at once and the 1 s cadence counts from it. Then its next Announce is sent exactly 3.000 s after the elect, in the deadline's own millisecond: exactly one master Announce reaches the lane before that Announce re-elects the grandmaster. A frame reaches the lane on the clock its last beat is accepted (`tx_tvalid_o && tx_tready_i`), and the re-election is the clock the published master bit falls; the check compares those two clocks |
| 21 | FPGA-gPTP #106: a takeover without transmit credit. The reserve arm holds one Sync's launch record, so no result returns, and the master's own Announces fill the ticket past its reserve (more than 8 - 4 frames outstanding). The plane stays unsealed with its lane open and asCapable, so the credit gate alone refuses the first master Announce: none reaches the lane. The seal arm withholds the credit by the ledger's seal, a refused record's barrier with the observer held in reset; its fence also holds the lane, so that arm grades the retry and not the gate. In both, released, the withheld Announce leaves one announce interval after the instant, and the cadence runs on from it |
| 22 | FPGA-gPTP #120: the link delay verdict through the tap's stamps, the real counter and the public bank. The peer answers so that the plane's own four stamps give exactly the delay under test. -3, -80, -81 and -150 ns each keep asCapable and read 0 in the public bank. Each is then followed by a graded Sync/Follow_Up pair built 400 ns off, where the background pairs are built at 0. Its offset must move by those 400 ns, within 64 ns, as it does when the plane subtracts the delay: a pair the plane does not use, or a bank that keeps a stale offset, fails. The PHC takes no step. -151, -263, -801 and -5,000,000 ns each clear asCapable and read 0 in the public bank; two ordinary exchanges then requalify the port. 800 ns keeps asCapable and reads 800; 801 ns clears it. `gptp_plane` grades the engine's signed word and the used delay to the nanosecond |
| 23 | #1137, #714: the departure fence as its hold rises. The lane is parked on a frame's first beat, then on its last, and is ready from the clock the hold rises, as a merge locked to the plane is. The fence decides on the boundary after that clock's transfer: the first beat tears its frame, which is counted once and of which nothing leaves after the episode; the last beat completes its frame and nothing is torn. In a third arm the lane is parked on a waiting frame's first beat and is ready only from the clock after the fence holds it: the fence pops none of it, the frame leaves whole after the episode, and its result is its own and refused, since the episode resolved its entry; the next frame's result is timed and its own. In every arm the episode resolves every entry, and the first frame after it leaves from its header. Before #1137 the fence read the boundary before the transfer and the FIFO popped on the raw ready: the first arm tore nothing and left an entry owed, and the other two failed behind it (19 of 521 checks). Popping on the raw ready alone loses the held frame and leaves three entries owed |
| 24 | #1086: Sync at down to half the nominal interval, 62.5 ms, and 10 % under that, 56.25 ms (Milan v1.3 4.2.6.2.2). A grandmaster 100 ppm fast sends two streams, each without a pause. The first settles at 125 ms and then changes its spacing while it runs: 125, 56.25, 187.5 and 62.5 ms, then 60 pairs at random between 56.25 and 187.5 ms. The second is at 56.25 ms from its first pair. Sync and Follow_Up carry logMessageInterval -3 or -4. Each pair must be published exactly once. From the second pair on its offset must be the real counter less that pair's origin and the link delay, within 15 ns. Every second pair is moved by 40 ns. After 40 pairs to settle on, the offset of the pair before must not pass for a moved pair's, and the offset stays within 300 ns. At every clock from the first pair's publication to the last pair the plane names the whole grandmaster identity, asCapable and sync-ok. The first pair steps the counter once and no later one does. Silence makes the plane master within 500 ms; the exact instant is not graded |
| 25 | #1337: the engine's own servo steps the counter by 1 ms, forward and back, while a peer's Pdelay_Req waits. The Follow_Up that causes the step enters first, the request behind it: at four distances with the step between t2 and t3, clock by clock around the edge that takes the request's first beat, and long after the step. The counter itself and the framer's launch say where it fell. Between t2 and t3 the response leaves with its own arrival time and no Pdelay_Resp_Follow_Up; before t2 the answer is whole; and the next one is whole in every round |
| 5 | an AVTP-ethertype frame between gPTP ones is invisible; a runt drops harmlessly and costs no drop count |
| 6 | an OVERSIZE frame dropped inside the tap FIFO cannot skew the next sync's ingress stamp (falsifies an accept-time ts push -- the commit-pulse transport pairs stamps with DELIVERED frames only) |
| 6b | #1035: frames the MAC marked for a wrong FCS are dropped whole. Two such Announces name no grandmaster, a Sync and its Follow_Up move no offset, none leaves an arrival stamp or counts as lost, and the next good pair is used with its own stamp. Bad frames that find the FIFO or the stamp ring full count as no loss (8b), and a bad one takes no place from the good one right behind it (8c) |
| 7 | a back-to-back burst overflows the tap FIFO: drops are COUNTED via the FIFO's overflow strobe (DROP_WHEN_FULL keeps s_ready high, so a ready-based counter is blind), and the plane keeps working afterwards |

This bench found the engine's ingress-stamp race (a chaser's sof
overwrote the previous frame's stamp before its event dispatched --
every pdelay skewed +half the inter-frame gap), fixed in the donor as
the per-bank eof-committed stamp; phase 2 is red under any engine
without it. Five planted mutations (a deaf classifier lane, an
accept-time ts push, shifted stamper sequence lanes, an eof-timed arm,
the single-register engine revert) turn the run red, and five more on
the #214 type tag: dropped, read from the transportSpecific nibble
beside it, frozen at a constant, and never latched at all each turn six
checks red, while one that is correct for every type EXCEPT Announce
turns exactly one, the whole-run pairing check, which is the reason
that check and phase 13 exist. A sixth, re-registering the slice's
type port instead of passing it through, turns the sample-cycle skew
check red: the engine samples the txts face combinationally on the
valid pulse, so a register there would hand it the previous stamp's
type. At this pin, tying the engine's newly consumed `txts_type_i` to
zero turns the run red with 20 failures (50 PASS of 70 checks reached),
starting at the response-first collision and cascading through the
deliberately uncompleted pdelay ladder. Swapping type 2 and type 3 only
at the engine face turns 22 of 70 reached checks red while the raw
boundary extraction stays unchanged. Masking messageType out of both
event and claim comparisons (the donor's sequence-only mutation) turns
13 of 91 reached checks red, while bypassing the test-only return-order
gate turns 4 of 85 reached checks red. The restored integration is
158/158. The production-path additions also reject five donor regressions.
The first four recorded totals predate the two permanent response-timestamp
assertions: removing the same-type response-owner gate reaches 150 PASS of 152
checks with response 2 escaping before stamp 1; bypassing the whole queued
request snapshot after both message banks churn reaches 148/150 with response
2 and its Follow_Up absent; exposing the stale timer scratch claim after reset
reaches 142/155; and omitting the warm-boot announce-receipt timer reaches
145/154. On the current workload, bypassing only the queued request's saved
ingress timestamp reaches 157/158 and names response 2's corrupted
`requestReceiptTimestamp`. Sampling TX after, rather than
before, the active valid/ready edge loses the response under backpressure
and reaches 144/147, which locks the harness observation itself to AXI
Stream handshake semantics.

```sh
git submodule update --init third_party/verilog-axis gptp-processor   # once
make        # regenerates gptp_ucode.hex from the submodule, builds, runs
```

Exit 0 = PASS; the tally line is the record.

## Mutation isolation and cancellation

The default `make` also owns `test_mutant_lifecycle.py` and `mutants.py`.
The original nine mutations and six unobservable reasons remain.
Two more restore the donor defects #106 and #107 repaired.
They plant them in the pinned engine and its generator.
The first master Announce waits 2 ms, so phase 20's race fails.
The ROM lacks room for the beat's two words.
So that image also drops the -150 ns lower test.
Phase 22 then fails too, on its own.
So this control passes only if phase 20's race check fails.
Word 3 applies only during a slew, so phase 19's settled rate fails.
A third drops the Announce leg's transmit-credit gate.
Phase 21's reserve arm then sees a master Announce.
A fourth stalls this harness's own lane across the race.
The master Announce then ends after the re-election.
Phase 20's race check names that order and fails.
Three more grade phase 22.
One drops the public bank's clamp of a negative delay.
The -263 ns trial then reads about 4.29 s.
One makes the public bank keep a stale offset.
One stops the harness sending the graded Follow_Up.
Both then fail the graded pair's freshness check.
One more tells the engine of a settime only.
Phase 25 then sees a Follow_Up across the servo's step.
Named checks and completed failure tallies establish detection.
Compilation failure alone never establishes detection.

Every campaign gets fresh private source and build files.
The population is exactly what the build reads.
`make print-inputs` reports those files; local C++ includes join them.
Mutation targets and anchor files must be among them.
Required gPTP and axis dependency files are copied too.
Copies contain no hardlinks or links into caller inputs.
Git checks are read-only; caller sources are never restored.
Committed bytes, executable modes, index records and pins must agree.
Dirty, untracked, linked and index-hidden inputs are refused.
Files the build never reads are neither checked nor copied.
A regenerated `TEST_RESULTS.md` or unrelated work cannot refuse it.
Generated objects and images are rebuilt inside that population.

Required dependencies must be initialised submodules at their pins.
A copied dependency tree without its submodule `.git` is refused.

Git variables that redirect the checkout are refused by name.
They are `GIT_DIR`, `GIT_WORK_TREE`, `GIT_COMMON_DIR` and `GIT_INDEX_FILE`.
So are `GIT_OBJECT_DIRECTORY` and `GIT_ALTERNATE_OBJECT_DIRECTORIES`.
So are `GIT_REPLACE_REF_BASE` and configuration injection.
Injection means `GIT_CONFIG_PARAMETERS`, `GIT_CONFIG_COUNT`, `GIT_CONFIG_GLOBAL` or `GIT_CONFIG_SYSTEM`.
Every other Git variable is accepted, such as an editor or pager.
Identity commands run without any Git variable at all.
Only Git's standard output is parsed; warnings never become records.
An unreadable identity record is a refusal, exit 2.

Normal completion and handled INT/TERM reap owned descendants.
Private work is removed before a completed verdict is printed.
Stubborn descendants receive bounded escalation through stable process handles.
Cleanup failures produce diagnostics and refuse a successful result.
KILL may leave scratch and children; caller sources remain unchanged.
Its direct `make` child dies with it; deeper build steps may finish.
An interrupted campaign has no completed mutation verdict.
A missing process facility prints `REFUSED:` and exits 2.

```sh
python3 tb/verilator/gptp_shadow/test_mutant_lifecycle.py
make -C tb/verilator/gptp_shadow VERILATOR_JOBS=4
```

Lifecycle fixtures execute the production drivers using command handshakes.
They exercise source isolation and process cleanup, including nested sweeps.
Unsafe controls restore caller mutation and must violate isolation.
Synthetic commands establish orchestration behavior, not RTL correctness.
The complete real `make` still owns every detection.

CI runs the same target in three legs, each with a third of its cases:
the lifecycle test, the unchanged suite, each planted defect and the check of
the recorded reasons. `mutants.py --whole-suite --list` names them, the legs'
receipts prove that each ran once, and the lifecycle test shows both that and
that a surviving defect turns its leg red. For one leg of a clean checkout:

```sh
python3 tb/verilator/gptp_shadow/mutants.py --whole-suite --shard 0/3 --receipt /tmp/leg0.json
```
