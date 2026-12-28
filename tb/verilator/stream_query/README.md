<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# stream_query -- the GET_STREAM_INFO, GET_AVB_INFO and GET_AS_PATH answer face

**Level: Developer · Module harness · KL_stream_query at its own ports against a reference model**

`make` - exit 0 = PASS. It builds and runs the harness on five legs, **38 checks on each, zero failures**, then
`mutants.py`'s golden run and **29 planted mutants, each caught by its named check**. The legs carry no `-Wno-*`;
warnings are fatal apart from the single waiver in `lint_waivers.vlt`.

**What this suite owns.** [`KL_stream_query`](../../../hdl/milan/query/KL_stream_query.sv) as a module: the
GET_STREAM_INFO, GET_AVB_INFO and GET_AS_PATH answers, and the SET_STREAM_FORMAT verdict that serve the processor's
reads. Event generation (the Table 5.22 change strobes) and the path through `milan_datapath` to the processor's face
are the datapath benches' (`milan_dp`), the publication census's (`sw/mailbox/publication_census.py`, which reads this
module with the datapath) and the split census's (`sw/mailbox/census_split.py`).

## Contents

- **[What it drives](#what-it-drives)** -- The module alone, at five shapes, with a reference model on every clock
- **[What it grades](#what-it-grades)** -- The 13 cases and the exact checks that hold them
- **[The planted mutants](#the-planted-mutants)** -- 29 defects, each with the check it must break
- **[How to modify](#how-to-modify)** -- Adding a case, a shape or a mutant
- **[The name map](#the-name-map)** -- The moved names' new paths, for the probe-path check

## What it drives

The harness is the datapath around the module. It plays the processor, holding a request `{kind, type, index, selector,
ordinal}`, the proposed format, and `req`. It also holds every net the face reads: the processor's binding and SRP
views, the stored formats, the two audio maps, the map restore's run level, the presentation offsets, the MAAP block,
the gPTP values and the selected owner's path. The module's parameters have no defaults, so the wrapper names every
one. The descriptor types, flag positions and formats are written in `sim_main.cpp` as independent literals. The two
directions of one stream index declare different formats, in base and in channel count, as a shape's listeners and
talkers may.

| Leg | AAF inputs | CRF input index | Outputs | Input map keys | Why this shape |
|---|---|---|---|---|---|
| default (`make run`) | 8 | index 8 | 9 | 8 | the AX7101 8x8 shape |
| `make run-arty4x4` | 4 | index 4 | 5 | 16 | the Arty 4x4 shape |
| `make run-arty` | 1 | index 1 | 1 | 8 | the input rows outnumber the outputs |
| `make run-ax1x1` | 1 | index 1 | 2 | 8 | the AX7101 1x1 shape |
| `make run-no-crf` | 2 | none | 2 | 8 | neither CRF row exists |
| `make refusals` | 4 | index 0 | 5 | 8 | two shapes the elaboration guards must refuse: 3 input rows for 4 streams, and a CRF index that is not the row after the AAF inputs |

The reference model in `sim_main.cpp` is written from the face's contract, not from its RTL:

- kind 0 answers Milan Tables 5.9 and 5.11 flags and each selector's field; selector 15 is the verdict: bit 0 says
  whether the format is one this row can serve, and bit 1 whether every channel its audio maps use survives;
- kind 1 answers from a snapshot taken at a fresh selector-0 request; kind 2 from a snapshot of the path taken at a
  fresh count request;
- wait is low on a clock exactly when the request is high on it and the two clocks before, and the request is the same
  on it and the three clocks before, except that the verdict also waits while the map restore runs;
- the data is the answer of the request of two clocks before, from the nets of the clock before; a reset clears it and
  both snapshots;
- the verdict reads each input stream's need from a rolling scan of the input map, one key a clock, published when the
  scan wraps.

Input-side reads take the live index's low bits, and an output's destination address takes the live index's low nibble.
On a beat that is taken, the live and registered requests are the same. A need read past the input array takes the
index's low bits as Verilator truncates it, and reads zero past the array; the verdict never uses it on a taken beat.

On every clock of every case the harness compares every output with the model's.

## What it grades

| Case | Graded |
|---|---|
| A0 | after a reset with no request, wait is low and the answer is zero |
| A1 | every AAF STREAM_INPUT row answers its flags and each field as stated; every AAF STREAM_OUTPUT row answers its flags and each field as stated; the CRF input, where the shape has one, answers as stated; the CRF output, where the shape has one, answers as stated; after a reset, each AAF row answers its own direction's declared format |
| A2 | an object with no row answers zero on every selector but the verdict; and its verdict supports nothing (survives only, 0b10); every GET_AVB_INFO and GET_AS_PATH selector no table lists answers zero |
| A3 | a fresh selector 0 answers the grandmaster it snapshots; selectors 1 and 8 asked after it serve that snapshot, not the live values; selector 0 reached with the request held captures nothing; the next fresh selector 0 captures the live values |
| A4 | a fresh count request answers the count it snapshots; a gather's entries come from that snapshot, past its count zero, not from a later publish; at a full path, entry 0 is the head and entries 1 to 7 the tail, in order |
| A5 | a new request held with req is taken on the fourth clock; after a one-clock gap in req, the same request is taken on the third clock |
| A6 | a request change on the accepting edge raises wait on the clock it appears; and its beat is taken on the fourth clock with the new request's answer |
| A7 | an input supports its own base at 1, 2, 4, 6 or 8 channels with the ut bit clear, and no other; an output supports exactly its declared format's channel count; a CRF row supports exactly its own CRF format; each row's verdict base is its own declared format, not another row's; each AAF row accepts its own direction's declared format and refuses the other's; an input's proposal survives only with the channels its render map uses; an output's proposal survives only with the channels its capture map uses |
| A8 | a change of the input map's last key reaches the verdict within one scan and two clocks (a key the scan has just passed waits for the next scan to reach it and wrap); a capture map change reaches the verdict on the next clock |
| A9 | the verdict waits for the whole map restore; every other selector, a GET_AVB_INFO selector 15 included, is served on its fourth clock; the held verdict is taken on the first clock the restore is over |
| A10 | a reset during a beat clears the answer; and both snapshots: AVB_INFO's SR class and the path's first entry read zero |
| R1 | random: every beat taken carries its answer, from the nets one clock earlier; random: no beat is taken before three clocks of req and four of one request; random: no beat is held once it has had them, the verdict during a restore apart |
| R0 | on every clock of every case, every output equals the reference's |

## The planted mutants

`mutants.py` plants each defect in a private copy of the module and builds the default leg against it, or the Arty
leg where the table says so. A mutant is killed only when the run fails on the check named for it; a copy that does
not build fails the driver. A mutant's build keeps going on a lint warning (`LINT_FLAGS=-Wno-fatal`), because a
planted defect often leaves a signal unread. `make mutants` builds and runs `MUTANT_JOBS` of them at once (4 by
default, `mutants.py --jobs`), each in its own directory, and prints their lines in the table's order.

| Mutant | Defect | Named check |
|---|---|---|
| `serves-one-stage-early` | second serve flag skips the first | A5 |
| `takes-a-beat-without-the-live-match` | wait ignores the live request match | A6 |
| `live-match-ignores-the-ordinal` | live match omits the ordinal | A6 |
| `live-match-ignores-the-kind` | live match omits the kind | A6 |
| `answer-not-registered` | the data is the unregistered answer | A8 |
| `reset-leaves-an-answer` | reset sets the answer to all ones | A10 |
| `verdict-not-held-by-the-restore` | restore no longer holds the verdict | A9 |
| `restore-holds-every-stream-info-selector` | restore holds every kind-0 selector | A9 |
| `restore-holds-selector-15-of-any-kind` | restore holds selector 15 of any kind | A9 |
| `avb-snapshot-on-every-clock-of-selector-0` | selector 0 captures on every request clock | A3 |
| `avb-snapshot-on-any-selector` | every fresh AVB selector captures | A3 |
| `avb-serves-the-live-link` | selector 1 reads the live link | A3 |
| `path-snapshot-on-any-selector` | every fresh path selector captures | R0 |
| `path-entry-one-slot-late` | gather entry reads the next slot | A4 |
| `stream-id-valid-from-bound` | STREAM_ID_VALID uses bound, not settled | A1 |
| `stopped-read-as-started` | the stopped flag reads the started level, not its inverse | A1 |
| `accumulated-latency-ungated` | latency field ignores its gate | A1 |
| `output-registering-failed-on-a-failure` | registering failed uses state 2 | A1 |
| `output-address-without-its-claim` | destination address ignores MAAP valid | A1 |
| `family-takes-three-for-four` | input family accepts 3 instead of 4 | A7 |
| `output-admits-the-family` | an output accepts every channel count of the input family | A7 |
| `crf-formats-swapped` | CRF input and output formats swap | A7 |
| `every-input-row-judged-by-row-0` | every input verdict uses row 0's base | A7 |
| `format-arrays-swapped` | each direction's declared format comes from the other's array | A7 |
| `output-answers-the-input-declaration` | an output with no stored format answers the input's declaration | A1 |
| `input-scan-never-publishes` | published input needs stay zero | A7 |
| `capture-need-from-the-wrong-bit` | capture enable reads bit 11 | A7 |
| `crf-input-row-from-the-output-count` | CRF input presence uses output count (Arty leg) | A7 |
| `output-bound-from-the-input-rows` | output bound uses input rows (Arty leg) | A2 |

The first two plant the same defects as two `[GSI]` arms of the seam bench
(`tb/verilator/milan_dp/query_seam_plants.py`), here at the module's ports. The last two run at the Arty leg, where
the input rows outnumber the outputs; the other 27 use the default leg.

## How to modify

- **A case:** a member function of `StreamBench` in `sim_main.cpp`, called from `execute()`, with its own check labels.
  The reference comparison covers it with no extra code.
- **A shape:** a `run-<name>` target in the `Makefile` with its `STREAMS_N`, `SINKS_N`, `CRF_N`, `SRC_N` and `KEYS_N`,
  added to `all` and to `clean`. `CRF_N` must be the builder's: `STREAMS_N` when the shape has a CRF input, otherwise
  0. The harness refuses any other value at compile time.
- **A mutant:** a row of `MUTATIONS` in `mutants.py`: its name, the module text to replace, which must occur exactly
  once, the replacement, the check label it must break, and the leg's variables (`{}` for the default).

Each change takes effect at the next `make`.

## The name map

[`move_proof/p3.map`](move_proof/p3.map) names each variable and net the moved lines declare, then its new path under
`u_stream_query`. `scripts/probe_paths.py --map` reads it, so a bench or a waiver that still names an old path is
reported against its new one. This suite does not read it.
