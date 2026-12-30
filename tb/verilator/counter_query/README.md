<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# counter_query -- the GET_COUNTERS answer face

**Level: Developer · Module harness · KL_counter_query at its own ports against a reference model**

`make` - exit 0 = PASS. It builds and runs the harness on five shapes, **24 checks on each, zero failures**, then
`mutants.py`'s golden run and **20 planted mutants, each caught by its own named check**. The legs carry no
`-Wno-*`, so any Verilator warning stops their build.

**What this suite owns.** [`KL_counter_query`](../../../hdl/milan/query/KL_counter_query.sv) as a module: the
registered selector, the answer muxes and the registered answer that serve the processor's GET_COUNTERS reads. The
counters themselves, and the path through `milan_datapath` to the processor's face and to the split placement's
`o_ctl_ctr_ans` port, are the datapath benches' (`milan_dp`) and the split census's (`sw/mailbox/census_split.py`).

## Contents

- **[What it drives](#what-it-drives)** -- The module alone, at five shapes, with a reference model on every clock
- **[What it grades](#what-it-grades)** -- The nine cases and what each is held to
- **[The planted mutants](#the-planted-mutants)** -- 20 defects, each with the check it must break
- **[How to modify](#how-to-modify)** -- Adding a case, a shape or a mutant
- **[The name map](#the-name-map)** -- The moved names' new paths, for the probe-path check

## What it drives

The harness is the datapath around the module. It plays the processor, holding a selector and a request, and it holds
every counter the face reads. It also plays the two read ports the face drives: the stream monitor, which returns one
counter for the sink and column the face names, and the talker diagnostics, which return five counters for the index.
Both answer in the same clock, as the real ones do. The module has no parameter defaults, so the Makefile names all
four on every build. The descriptor types and the masks are written in `sim_main.cpp` as independent literals.

| Leg | AAF inputs | CRF input | Outputs | Why this shape |
|---|---|---|---|---|
| default (`make run`) | 8 | index 8 | 9 | the AX7101 8x8 shape |
| `make run-arty4x4` | 4 | index 4 | 5 | the Arty 4x4 shape |
| `make run-arty` | 1 | index 1 | 1 | the Arty shape: more inputs than outputs, so a mix-up of the two counts shows |
| `make run-ax1x1` | 1 | index 1 | 2 | the AX7101 1x1 shape |
| `make run-no-crf` | 2 | none | 2 | the CRF row absent; no shipped shape has it |
| `make refusals` | 4 | index 0 | 5 | two shapes the elaboration guards must refuse: 3 input rows for 4 streams, and a CRF index that is not the row after the AAF inputs |

The reference model in `sim_main.cpp` is written from the face's contract, not from its RTL:

- the answer is the quadlet the standard's tables name for the selector;
- wait is low on a clock exactly when the request is high on it and the two clocks before, and the selector is the
  same on it and the three clocks before;
- the data is the answer of the selector of two clocks before, from the counters of the clock before.

On every clock of every case the harness compares every output with the model's.

## What it grades

| Case | Graded |
|---|---|
| A0 | after a reset with no request, wait is low and the answer is zero |
| A1 | every row the shape has answers all 64 words as its table says: the monitor's twelve counters in Table 7-157's order under `0xFFF`, the CRF input's ten under `0xF3F`, the five Table 5.17 counters under `0x1F`, AVB_INTERFACE 0 under `0x23`, CLOCK_DOMAIN 0 under `0x3` |
| A2 | every index past a family's rows, up to 16 and `0xFFFF`, AVB_INTERFACE and CLOCK_DOMAIN above 0, and six other descriptor types answer zero data under an empty mask on every word |
| A3 | on every beat of A1 and A2: the monitor's sink is the STREAM_INPUT index and 0 for any other row, its column follows the quadlet order, and the talker diagnostics read the selector's index |
| A4 | a new selector held with the request is taken on the fourth clock; after a one-clock gap in the request, the same selector on the third |
| A5 | the selector changes on the edge that takes a beat, in its word, its index or its type: wait rises on the clock it appears, and the new beat is taken on the fourth clock with the new answer |
| A6 | a counter that moves on the clock it is read is answered with its value of the clock before, and with the new value on the next beat |
| A7 | a reset on the third clock of a beat clears the answer, and the beat is then taken on the fourth clock after it |
| R1 | 60,000 clocks of random selectors over the rows and the holes, a request dropped one clock in eight, counters that move on one clock in three, and a reset every 6,007 clocks: every beat taken carries its answer from the counters one clock earlier, none is taken before three clocks of request and four of one selector, and none is held once it has had them. These three are graded without the model |
| R0 | every output equals the model's on every clock of every case |

## The planted mutants

`mutants.py` plants each defect in a private copy of the module and builds the default leg against it, or the Arty
leg where the table says so. A mutant is killed only when the run fails on the check named for it; a copy that does
not build fails the driver. A mutant's build keeps going on a lint warning (`LINT_FLAGS=-Wno-fatal`), because a
planted defect often leaves a signal unread.

| Mutant | Defect | Named check |
|---|---|---|
| `serves-one-stage-early` | the second serve flag skips the first | A4 fourth clock |
| `takes-a-beat-without-the-live-match` | wait ignores a selector change | A5 wait rises |
| `live-match-ignores-the-word` | a change in the word alone is not seen | A5 wait rises |
| `answer-not-registered` | the data is the unregistered answer | A6 |
| `reset-leaves-an-answer` | the reset sets the answer to all ones | A7 the answer clears |
| `input-bound-takes-the-crf-row` | the AAF bound includes the CRF input's index | A1 CRF input |
| `timestamp-valid-read-as-unsupported-format` | quadlet 6 reads the wrong monitor column | A1 STREAM_INPUT |
| `input-mask-claims-the-milan-ten` | an AAF input's mask leaves out the two timestamp counters | A1 STREAM_INPUT |
| `crf-late-and-early-swapped` | the CRF input's LATE_TIMESTAMP reads its EARLY tally | A1 CRF input |
| `crf-mask-claims-the-timestamps` | the CRF input's mask claims quadlets 6 and 7 | A1 CRF input |
| `crf-row-at-the-next-index` | the CRF input answers one index too high | A1 CRF input |
| `output-bound-from-the-input-count` | the output bound is `N_STREAMS` | A1 STREAM_OUTPUT |
| `frames-tx-read-as-uncertain` | FRAMES_TX reads TIMESTAMP_UNCERTAIN | A1 STREAM_OUTPUT |
| `avb-answers-every-index` | AVB_INTERFACE answers at any index | A2 above index 0 |
| `avb-mask-drops-the-gm-change` | AVB_INTERFACE's mask leaves out GPTP_GM_CHANGED | A1 AVB_INTERFACE |
| `locked-read-as-unlocked` | CLOCK_DOMAIN's LOCKED reads UNLOCKED | A1 CLOCK_DOMAIN |
| `monitor-index-unguarded` | the monitor's sink follows any index | A3 monitor's sink |
| `talker-index-from-the-live-selector` | the talker diagnostics read the live index | R0 |
| `crf-row-from-the-output-count` | the CRF row exists when the outputs outnumber the AAF inputs (Arty leg) | A1 CRF input |
| `output-bound-from-the-input-rows` | the output bound is `ACMP_SINKS_C` (Arty leg) | A2 STREAM_OUTPUT |

The first three are the counter arms of the seam bench's plants (`tb/verilator/milan_dp/query_seam_plants.py`). The
last two pass at the three other shipped shapes; only the Arty leg catches them. `talker-index-from-the-live-selector`
changes nothing on a beat that is taken, because the live and registered selectors agree then: the reference model is
what catches it.

## How to modify

- **A case:** a member function of `QueryBench` in `sim_main.cpp`, called from `execute()`, with its own check
  labels. The reference comparison covers it with no extra code.
- **A shape:** a `run-<name>` target in the `Makefile` with its `STREAMS_N`, `SINKS_N`, `CRF_N` and `SRC_N`, added to
  `all` and to `clean`. `CRF_N` must be the builder's: `STREAMS_N` when `SINKS_N` is larger, otherwise 0. The harness
  refuses any other value at compile time.
- **A mutant:** a row of `MUTATIONS` in `mutants.py`: its name, the module text to replace, which must occur exactly
  once, the replacement, the check label it must break, and the leg's variables (`{}` for the default).

Each change takes effect at the next `make`.

## The name map

[`move_proof/p2.map`](move_proof/p2.map) names each variable and net the moved lines declare, then its new path under
`u_ctr_query`. `scripts/probe_paths.py --map` reads it, so a bench or a waiver that still names an old path is
reported against its new one. This suite does not read it.
