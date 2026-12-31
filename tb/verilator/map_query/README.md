<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# map_query -- the GET_AUDIO_MAP answer face

**Level: Developer · Module harness · KL_map_query at its own ports against a reference model**

`make` - exit 0 = PASS. It builds and runs the harness on four legs, **25 checks on each, zero failures**, then
`mutants.py`'s golden run and **29 planted mutants, each caught by its named check**. The legs carry no `-Wno-*`;
warnings are fatal apart from the two waivers in `lint_waivers.vlt`, for signals the moved text left unread.

**What this suite owns.** [`KL_map_query`](../../../hdl/milan/query/KL_map_query.sv) as a module: the answers to
GET_AUDIO_MAP (IEEE 1722.1-2021 7.4.44, Milan v1.2 5.4.2.26), the page walk that makes them, and the wait that holds
them. The map edits (ADD and REMOVE_AUDIO_MAPPINGS), the boot writer and the map restore are in `KL_chan_maps`, and
their benches are `milan_dp`'s. The path through the processor to the wire is `milan_dp`'s as well.

## Contents

- **[What it drives](#what-it-drives)** -- The module alone, at four shapes, with a reference model on every clock
- **[What it grades](#what-it-grades)** -- The 12 cases and the exact checks that hold them
- **[The planted mutants](#the-planted-mutants)** -- 29 defects, each with the check it must break
- **[How to modify](#how-to-modify)** -- Adding a case, a shape or a mutant
- **[The name map](#the-name-map)** -- The moved names' new paths, for the probe-path check

## What it drives

The harness is the datapath around the module. It plays the processor, holding a request `{type, index, page,
selector, record}` and `req`. It also holds the stores the face reads: the input map, the owner
port and cluster of each capture key, and the map restore's hold. The module's parameters have no defaults,
so the wrapper names every one. The descriptor types and the record's layout are written in `sim_main.cpp` as
independent literals.

| Leg | Input ports | Clusters per input port | Page | Output ports | Capture keys | Why this shape |
|---|---|---|---|---|---|---|
| default (`make run`) | 8 | 1 | 1 | 8 | 64 | the AX7101 8x8 shape |
| `make run-arty4x4` | 4 | 4 | 4 | 4, all static | 32 | the Arty 4x4 shape: no output port answers |
| `make run-ax1x1` | 1 | 8 | 8 | 1 | 8 | the AX7101 1x1 TDM8 shape: an input and an output walk of one length |
| `make run-pages` | 3, the middle one static | 11, 8 and 5 | 4 | 3, the middle one static | 16 | no shipped shape has it: ports of several pages and of unequal size, where a page, a port's own geometry and a static port each show |
| `make refusals` | 8 | 1 | 9, then 1 | 8 | 8, then 64 | two shapes the elaboration guards must refuse: a page longer than the capture keys that size the walk's cursors, and a key width one bit short |

The reference model in `sim_main.cpp` is written from the face's contract, not from its RTL:

- selector 0 answers the port's number_of_maps, selector 1 number_of_maps with the page's number_of_mappings, selector
  2 the record of the ordinal asked for, selector 3 zero;
- an input port's page P covers its clusters `P * page` up to the next page or the port's last cluster; a byte of the
  input map is a mapping only when it is enabled and its source is 0;
- an output port has one page. A capture key is its mapping when the key is owned by that port at a cluster the port
  has. The key is the stream index times eight, plus the channel;
- a slot is read on its own clock of the walk, once, so a store that changes afterwards does not change the answer;
- wait is low on a clock exactly when the request is high on it, has not changed since its walk was served, and the
  restore does not hold the maps. A reset clears the answer and the walk.

On every clock of every case the harness compares both outputs with the model's.

## What it grades

| Case | Graded |
|---|---|
| A0 | after a reset with no request, wait is low and the answer is zero |
| A1 | selector 0 answers each dynamic port's number_of_maps |
| A2 | selector 1 answers number_of_maps and each page's number_of_mappings; selector 2 answers each mapping of each input page, in cluster order, and each mapping an output port owns, in stream channel order; a record past the page's last mapping answers zero |
| A3 | an input entry is a mapping only when enabled and of source 0; a capture entry is a port's mapping only when owned by it at a cluster it has |
| A4 | a port past the shape, a static port and another type answer zero; a page past number_of_maps answers number_of_maps and no mapping; selector 3, which nothing lists, answers zero |
| A5 | a new request of an input port is taken four clocks after its page's length, and one of an output port four clocks after the capture keys; after a gap in req alone, the same request is taken at once |
| A6 | a request change on the accepting edge raises wait on the clock it appears, and its beat is taken on its own clock with the new request's answer |
| A7 | the walk reads each slot once, on that slot's own clock |
| A8 | no beat is taken while the map restore holds the maps; a beat walked under the hold is taken on the first clock after it |
| A9 | a reset during a beat clears the answer, and the next beat is walked from its first slot |
| R1 | random: every beat taken carries the map as its walk read it; no beat is taken before its walk is served, or under the hold; no beat is held once it is |
| R0 | on every clock of every case, every output equals the reference's |

## The planted mutants

`mutants.py` plants each defect in a private copy of the module and builds the default leg against it, or the pages
leg where the table says so. A mutant is killed only when the run fails on the check named for it; a copy that does
not build fails the driver. A mutant's build keeps going on a lint warning (`LINT_FLAGS=-Wno-fatal`), because a
planted defect often leaves a signal unread. `make mutants` builds and runs `MUTANT_JOBS` of them at once (4 by
default, `mutants.py --jobs`), each in its own directory, and prints their lines in the table's order.

| Mutant | Defect | Named check |
|---|---|---|
| `takes-a-beat-without-the-live-match` | wait ignores the live request match | A6 |
| `serves-on-the-walks-last-clock` | wait falls when the walk is done, before the answer registers | A5 |
| `every-answer-reads-zero` | the answer port is tied to zero | A1 |
| `output-walk-ends-after-one-input-page` | the output walk stops after an input page's length | A5 |
| `input-walk-ends-one-slot-early` | the input walk skips its last slot (pages leg) | A5 |
| `answer-not-held-by-the-restore` | the restore's hold no longer raises wait | A8 |
| `live-match-ignores-the-type` | live match omits the descriptor type | A6 |
| `live-match-ignores-the-page` | live match omits the page | A6 |
| `live-match-ignores-the-record` | live match omits the record's ordinal | A6 |
| `reset-leaves-an-answer` | reset sets the answer to all ones | A9 |
| `restart-keeps-the-count` | a new walk adds to the last one's count | A2 |
| `restart-keeps-the-ordinal` | a new walk numbers its records after the last one's | A2 |
| `restart-keeps-the-record` | a record past the last mapping answers the last walk's | A2 |
| `reserved-source-read-as-a-mapping` | an input entry's source bit is ignored | A3 |
| `disabled-entry-read-as-a-mapping` | an input entry's enable bit is ignored | A3 |
| `cluster-offset-from-the-reading-cursor` | an input record names the next slot's cluster (pages leg) | A2 |
| `every-page-reads-the-first` | the page number does not move the read (pages leg) | A2 |
| `every-port-reads-from-key-0` | an input port's first key is ignored | A2 |
| `page-runs-into-the-next-port` | an input page is not cut at the port's last cluster (pages leg) | A2 |
| `every-port-counts-port-0s-maps` | number_of_maps is port 0's (pages leg) | A1 |
| `static-input-port-answers` | the input ports' mask is ignored (pages leg) | A4 |
| `static-output-port-answers` | the output ports' mask is ignored (pages leg) | A4 |
| `output-answers-every-page` | an output port answers its mappings on any page | A4 |
| `another-ports-entry-read-as-its-own` | the owner port is not compared | A3 |
| `unowned-entry-read-as-a-mapping` | the owner's valid bit is ignored | A3 |
| `every-output-port-has-port-0s-clusters` | an output port's cluster count is port 0's (pages leg) | A3 |
| `stream-and-channel-exchanged` | an output record exchanges its stream and channel | A2 |
| `cluster-read-without-its-stage` | an output record takes its cluster one slot late | A2 |
| `ownership-read-without-its-stage` | an output hit takes its valid bit one slot late | A7 |

The first four plant the same defects as the `[AMAP]` arms of the seam bench
(`tb/verilator/milan_dp/query_seam_plants.py`), here at the module's ports.

## How to modify

- **A case:** a member function of the bench class in `sim_main.cpp`, called from `execute()`, with its own check
  labels. The reference comparison covers it with no extra code.
- **A shape:** a `run-<name>` target in the `Makefile` with its ports, clusters, masks, page and keys, added to `all`
  and to `clean`. `KEYS_N` is the input ports' clusters together, and a step makes each port that many clusters
  smaller (`IN_STEP_N`) or larger (`OUT_STEP_N`) than the one before. The harness refuses a sum that does not match at compile time.
- **A mutant:** a row of `MUTATIONS` in `mutants.py`: its name, the module text to replace, which must occur exactly
  once, the replacement, the check label it must break, and the leg's variables (`{}` for the default).

Each change takes effect at the next `make`.

## The name map

[`move_proof/p4.map`](move_proof/p4.map) names each variable and net of the moved lines that the module still has, then its path
in the datapath, under `u_chan_maps.u_map_query`. `scripts/probe_paths.py --map` reads it, so a bench or a waiver that still
names an old path is reported against its new one. This suite does not read it.
