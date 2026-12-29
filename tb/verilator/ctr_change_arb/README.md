<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# ctr_change_arb -- the GET_COUNTERS change arbiter

**Level: Developer · Module harness · KL_ctr_change_arb at its own ports against a reference model**

`make` - exit 0 = PASS. It builds and runs the harness on five shapes, **23 checks on each, zero failures**, then
`mutants.py`'s golden run and **17 planted mutants, each caught by its own named check**. The suite carries no
`-Wno-*`, so any Verilator warning stops the build.

**What this suite owns.** [`KL_ctr_change_arb`](../../../hdl/milan/query/KL_ctr_change_arb.sv) as a module: the
pending bit of each source, the round-robin pick and its pointer, which tell the processor which descriptor's counters
changed (Milan v1.2 Table 5.22). The path through `milan_datapath` to the processor's `ctr_change_i` and to the split
placement's `o_ctl_evt.ctr_chg_*` fields is the datapath benches' (`milan_dp`) and the split census's
(`sw/mailbox/census_split.py`).

## Contents

- **[What it drives](#what-it-drives)** -- The module alone, at five shapes, with a reference model on every clock
- **[What it grades](#what-it-grades)** -- The eight cases and what each is held to
- **[The planted mutants](#the-planted-mutants)** -- 17 defects, each with the check it must break
- **[How to modify](#how-to-modify)** -- Adding a case, a shape or a mutant
- **[The name map](#the-name-map)** -- The moved registers' new paths, for the probe-path check

## What it drives

The harness is the datapath around the module: it drives the four pulse inputs one clock at a time and reads the
offer before each rising edge. The module has no parameter defaults, so the Makefile names all six on every build. The
descriptor types are written there and in `sim_main.cpp` as independent literals, IEEE 1722.1-2021 Table 7-4.

| Leg | STREAM_INPUT rows | STREAM_OUTPUT rows | Sources, N | Why this shape |
|---|---|---|---|---|
| default (`make run`) | 9 | 9 | 20 | the AX7101 8x8 shape with its CRF rows |
| `make run-no-crf` | 1 | 1 | 4 | the smallest; no shipped shape has it |
| `make run-crf1x1` | 2 | 2 | 6 | the AX7101 1x1 shape with its CRF rows |
| `make run-arty` | 2 | 1 | 5 | the Arty shape: a CRF input, no CRF output, so the two counts differ and a mix-up of them shows |
| `make run-pow2` | 3 | 3 | 8 | a power of two: the pointer takes every value of its 3 bits |

The reference model in `sim_main.cpp` is written from the module's contract, not from its RTL. It keeps a pending bit
per source, offers the first pending one at or after its pointer, wrapping, clears that bit on the edge and moves the
pointer to the source after it. On every clock of every case the harness compares the module's offer with the model's.

## What it grades

| Case | Graded |
|---|---|
| A0 | after a reset with every source pulsing, nothing is offered for 4N clocks |
| A1 | a lone pulse of each kind is not offered on its own clock, is offered on the next one as its own type and index, and is not offered again |
| A2 | every source pulsed on one clock is offered once in the next N clocks, in round-robin order from the pointer, then nothing; from pointer 0 and from a pointer past the middle |
| A3 | the first two sources pulse on every clock, which takes every clock from a pick that always starts at 0; each other source is still offered within N clocks of its pulse |
| A4 | a pulse while its source is pending, and a pulse on the clock its source is offered, add no second offer |
| A5 | a reset on the clock after every source was pulsed, so every bit is still pending, clears them all |
| A6 | with the pointer past the middle, a lone pulse below it is offered on the next clock |
| R1 | 60,000 clocks of random pulses at three densities, with a reset every 7,919 clocks, then N quiet clocks: every pulse is offered within N clocks, checked on every clock so that a source never offered counts too; no source is offered without a pulse since its last offer, and no offer names an unknown descriptor; nothing is left after the quiet clocks. These three are graded without the model |
| R0 | the offer equals the model's on every clock of every case |

A source pulsed on one clock can wait behind at most N - 1 others, so N clocks is the contract's bound, not a margin.

## The planted mutants

`mutants.py` plants each defect in a private copy of the module and builds the default leg against it, or the Arty
leg where the table says so. A mutant is killed only when the run fails on the check named for it; a copy that does
not build fails the driver.

| Mutant | Defect | Named check |
|---|---|---|
| `no-accumulation` | an input's pending bit holds only this clock's pulse | A2 from pointer 0: every source offered |
| `clear-all-outputs` | an offered output clears every output's bit | A2 from pointer 0: every source offered |
| `fixed-priority-pick` | the pick always starts at source 0 | A3 |
| `pointer-stays` | the pointer stays on the source just offered | R0 |
| `pointer-skips-one` | the pointer moves two sources past it | A2 from pointer 0: round-robin order |
| `pick-does-not-wrap` | the pick never wraps past the last source | A6 |
| `clock-domain-pointer-to-1` | after CLOCK_DOMAIN the pointer goes to 1, not 0 | R0 |
| `reset-sets-inputs-pending` | the reset sets every input's bit | A0 |
| `reset-keeps-outputs-pending` | the reset leaves the outputs' bits | A5 |
| `output-index-not-shifted` | an output is offered with its source number as its index | A1 STREAM_OUTPUT |
| `talker-pulse-ignored` | the outputs' pulses are masked off | A1 STREAM_OUTPUT |
| `avb-offered-as-clock-domain` | AVB_INTERFACE is offered with CLOCK_DOMAIN's type | A1 AVB_INTERFACE |
| `clock-domain-pulse-ignored` | the CLOCK_DOMAIN pulse is masked off | A1 CLOCK_DOMAIN |
| `output-index-from-the-output-count` | an output's index subtracts the output count, not the input count (Arty leg) | A1 STREAM_OUTPUT |
| `output-pointer-from-the-output-count` | after an output, the pointer is placed from the output count (Arty leg) | R0 |
| `reset-keeps-first-input-pending` | the reset keeps the first input's bit | A5 |
| `clock-domain-never-offered` | the pick never takes CLOCK_DOMAIN | R1 every pulse within N clocks |

A mutant that only reorders offers, such as `pointer-stays`, breaks no bound: the reference model is what catches it.

## How to modify

- **A case:** a member function of `ArbBench` in `sim_main.cpp`, called from `execute()`, with its own check labels.
  The reference comparison covers it with no extra code.
- **A shape:** a `run-<name>` target in the `Makefile` with its `SIN_N` and `SRC_N`, added to `all` and to `clean`.
- **A mutant:** a row of `MUTATIONS` in `mutants.py`: its name, the module text to replace, which must occur exactly
  once, the replacement, the check label it must break, and the leg's `SIN_N` and `SRC_N` (`{}` for the default). The replacement must still build with `-Wall`: mask an
  input with a constant rather than drop it, or Verilator refuses the unused input.

Each change takes effect at the next `make`.

## The name map

[`move_proof/p1.map`](move_proof/p1.map) names each register of the lines moved out of `milan_datapath`, and each
variable of their named blocks, then its new path under `u_ctr_arb`. `scripts/probe_paths.py --map` reads it, so a
bench or a waiver that still names an old path is reported against its new one. This suite does not read it.
