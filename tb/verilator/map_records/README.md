<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# map_records -- the saved channel maps

**Level: Developer · Module harness · KL_map_records at its own ports against a reference model**

`make` - exit 0 = PASS. It builds and runs the harness on four legs, **68 checks on each, zero failures**, then five
shapes the module's guard must refuse, then `mutants.py`'s golden run and **85 planted mutants, each caught by its
named check**. The legs carry no `-Wno-*`; warnings are fatal apart from the two waivers in `lint_waivers.vlt`, for
bits the module does not read.

**What this suite owns.** [`KL_map_records`](../../../hdl/milan/map/KL_map_records.sv) as a module: the records of the
dynamic audio maps (Milan v1.2 5.3.9.1 and 5.3.10.1), when they are written, and what a power-up makes of them. The
maps, their edit server and the boot writer are in `KL_chan_maps`. The path from a controller's command to the memory
window and back is `milan_dp`'s, in its `dynmap`, `maprec8` and `maprec4` legs.

## Contents

- **[What it drives](#what-it-drives)** -- The module alone, at four shapes, between a record memory and an edit server
- **[What it grades](#what-it-grades)** -- The restore, the bad records, the failing memory, the writer, and the rules of every clock
- **[The planted mutants](#the-planted-mutants)** -- 85 defects, and the group each belongs to
- **[How to modify](#how-to-modify)** -- Adding a case, a defect of a record, a shape or a mutant
- **[The name map](#the-name-map)** -- Each inner name's path in the datapath, for the probe-path check

## What it drives

The harness is the datapath around the module, one file for each part:

| File | Holds |
|---|---|
| `shape.hpp` | the leg's ports, clusters and record lengths, and the live maps |
| `record_codec.hpp` | a record's bytes, and `Restore`: what a restore of a given memory leaves, and in which steps |
| `models.hpp` | the record memory, with its faults, and the map edit server, which judges each beat |
| `world.hpp` | one clock of all of them, the processor's own restore, a controller's changes, and the rules of every clock |
| `sim_main.cpp` | the cases |

The reference is written from the record's description and the walk's, not from the RTL. A millisecond is 16 clocks
here, so that a second of waiting is 16,000 clocks.

| Leg | Input ports | Clusters per input port | Output ports | Clusters per output port | Talker sources | Why this shape |
|---|---|---|---|---|---|---|
| default (`make run`) | 8 | 1 | 8 | 9 | 9 | the AX7101 8x8 shape: sixteen records, and stream channels that move between output ports |
| `make run-arty4x4` | 4 | 4 | 4, all static | 4 | 5 | the Arty 4x4 shape, which saves inputs alone |
| `make run-ax1x1` | 1 | 8 | 1 | 17 | 2 | the AX7101 1x1 TDM8 shape: an output record as long as its clusters, and an owner that needs no bits |
| `make run-uneven` | 3, the middle one static | 11, 8 and 5 | 3, the middle one static | 5, 12 and 19 | 2 | no shipped shape has it: a port's own geometry and a static port each show |
| `make refusals` | 8 | 1 | 8 | 9 | 16, 7, then 9 | 128 stream channels, a record shorter than the map, and each of the three deadlines past 2000 ms |

## What it grades

| Check | Graded |
|---|---|
| A1 | the processor's restore closed, fell back to defaults or rolled back: nothing is read, and the maps are released on the next clock |
| A2, A3, A4 | random saved sets: each port gets its own, the empty one included; the reset sets come down first, then each record is read once; the flags |
| A5 | an erased memory: the reset sets stand, and no record counts as validated |
| A6, A7 | a set the datapath refuses, at a mapping or at the commit; a mapping written twice alike |
| B1 | nine defects of the header or the crc, one at a time: the record is not applied and not validated |
| B2 | eleven defects of the entries under a right crc: the record is validated and not applied |
| B3 | each of the twenty in a full memory: the good records of the other ports are applied |
| C1, C2 | an error or a short read, and a memory that stops answering at three points: every map returns to its reset set |
| C3 | a memory that keeps each wait but not the whole second |
| C4 | a refused take-down and a refused put-back |
| D1, D2 | one change of each port: the record's bytes, one write, and the 500 ms before it |
| D3, D5 | every port in one burst, in order; a port that changes in each of its writes does not hold another one back |
| D4 | no write while an edit is open or asked for |
| D6 | an input cluster fed from another source is not saved |
| E1, E2, E3 | a second change: at four points of a write, on the clock of its done, and on every clock from before the latch to the request |
| F1, F2, F3 | one, two and three failures in a row, for each port; the alarm, and the next change after it |
| F4 | a change on the clock a record is given up |
| F7 | a record given up while another port's change waits in the same burst: that one has its own three attempts and ends in the memory |
| F5, F6 | a write the memory leaves at four points; a slow write that must not be abandoned |
| G1, G2 | thirty power cycles, a third of them at a random moment after a change, over random changes and errors; which of them meet a write is chance |
| G3 | for each port, a power cut between the two bytes in which a new record differs from the old one: the memory keeps the new header and crc with one old byte, and the record is refused |
| R1 to R7 | on every clock of every case: reset levels, who owns the edit face, no edit in a sweep, well-formed transactions, each command's record, length and grant, and what raises and clears a dirty bit |

The two models are as strict as the datapath where a wrong step would do nothing there (R4 and R5). The edit server takes
the six phases and the two descriptor types the datapath knows; a mapping's 64 bits must be the same when it is judged
and when it is written. The memory grants only a request that still stands, with the direction, record and length it was
made with.

## The planted mutants

`mutants.py` plants each defect in a private copy of the module and builds a leg against it: the uneven one, or the
default where the defect needs many ports of one geometry. A mutant is killed when the run fails on the check
named for it, or crashes the harness before its tally; a copy that does not build fails the driver. A mutant's build keeps going on a lint warning
(the Makefile's `run-planted`), because a planted defect often leaves a signal unread. `make mutants` builds and runs
`MUTANT_JOBS` of them at once (4 by default, `mutants.py --jobs`), each in its own directory. `mutants.py --list` names
each with its check.

| Group | Mutants | Checks they break |
|---|---|---|
| the restore's start and its steps | 9 | A1, A3, A5, R3, R5 |
| what a record must be to be applied | 23 | A2, B3, and a B1 or B2 line each; the crc's breaks G3 too |
| sets and steps the datapath refuses | 6 | A5, A6, C4 |
| edits the datapath would not take as they are meant | 3 | R4 |
| a walk that fails | 10 | C1, C2, C3, R2 |
| what is written, and when | 15 | A2, D1, D2, D4, D5, D6, R5, R6 |
| a change that meets a write | 3 | E1, E2, E3 |
| a request withdrawn before its grant | 3 | R5 |
| a write that fails | 10 | F1, F2, F4, F5, F6, F7 |
| the reset | 3 | R1 |

A few terms of the module have no mutant. No input of the datapath can show the loss of some: the latch takes a change
of its own clock into account, but a change comes only inside an open edit, and the latch waits for the edit to end.
The loss of others changes only when a record is written, and loses nothing: the search for a dirty bit that goes on
from its last place instead of the first.

## How to modify

- **A case:** a member function of the bench class in `sim_main.cpp`, called from `execute()`, with its own check
  labels. The rules of every clock cover it with no extra code.
- **A defect of a record:** a row of `kDefects`: its label, whether the record still counts as validated, and the
  function that spoils a good record.
- **A shape:** a `run-<name>` target in the `Makefile` with its ports, clusters, masks and keys, added to `all` and to
  `clean`. `KEYS_N` is the input ports' clusters together; the harness refuses another sum at compile time.
- **A mutant:** a row of `MUTATIONS` in `mutants.py`: its name, the module text to replace, which must occur exactly
  once, the replacement, the check label it must break, and the leg.

Each change takes effect at the next `make`.

## The name map

[`move_proof/p5.map`](move_proof/p5.map) pairs each inner name of the module with its path in the datapath, under
`u_chan_maps.g_af_amr.u_map_records`. `scripts/probe_paths.py --map` reads it, and reports a bench or a waiver that names one
without that path. This suite does not read it.
