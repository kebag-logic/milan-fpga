<!-- SPDX-FileCopyrightText: 2026 Kebag Logic -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->

# The media-clock servo's harnesses, and its phase runner clock by clock

**Level: Developer · Unit benches · the `KL_mmcm_drp_servo` harnesses, and what the servo and the MMCM see of the phase runner before it moves**

This directory holds four harnesses for `KL_mmcm_drp_servo`. This page
lists them, then covers the newest, `sim_ps_seam.cpp`, in full.

## Contents

- **[The harnesses](#the-harnesses)** -- The four benches here and what each one holds.
- **[Why the seam bench exists](#why-the-seam-bench-exists)** -- The phase runner is due to move into its own module; this bench records its seam first.
- **[How it works](#how-it-works)** -- The four cases, the clocks they run on, the record, and the signals the bench may read.
- **[Planted defects](#planted-defects)** -- The twenty-eight defects the bench must refuse, each on its exact list of failures.
- **[Running](#running)** -- The commands and what they cost.
- **[How to modify](#how-to-modify)** -- What to keep when a case changes, and when to record again.
- **[Impact](#impact)** -- What the bench costs and what it does not cover.

## The harnesses

| Harness | Model | What it holds |
|---|---|---|
| `sim_main.cpp` | `VKL_mmcm_drp_servo` | The servo against the MMCME2 model in `mmcm_model.h`: DRP verify and repair, lock within 100 ppm, bounded slew, holdover, gating on no activity |
| `sim_rails.cpp` | `Vrails_wrap` | The servo in the loop with `KL_i2s_playback`: the rails stop drifting once the servo is engaged |
| `sim_phc_step.cpp` | `Vphc_step` | The servo at its silicon defaults against a PHC step |
| `sim_ps_seam.cpp` | `Vps_seam` | The phase runner's seam, clock by clock, below |

`make` runs them all. The Makefile's header names each target and the
mutation campaigns. `slew_mutants.py` plants the slew policy's defects, and
`ps_seam_plants.py` plants the phase runner's.

## Why the seam bench exists

The phase runner turns a batch of phase steps into PSEN pulses, one per
PSDONE. It runs on PSCLK, behind the handshake `u_batch_hs`. Plan item M4
moves it into its own module and leaves its reset synchroniser in the servo.

Before that move, this bench records what the runner does at its seam: each
PSEN, the PSDONE it waits for, and the busy and fault bits the servo reads
back. The change that moves the runner must show the same values on the same
clocks, and the bench now fails it when it does not.

## How it works

The bench drives `KL_mmcm_drp_servo` against the MMCM model in
`mmcm_model.h`. clk_i runs at the product's 100 MHz, and the servo keeps
its silicon parameters. Its 512 ms window keeps the trim still while the
bench works. The bench sends each batch itself, by writing the accumulator
`acc_r`. So each batch has a size and a clock the bench chooses.

It reads only ports and signals that stay in the servo
(`ps_seam_probes.vlt`), never the runner's own registers. So it runs
unchanged after the move.

| Case | Stimulus | What it holds |
|---|---|---|
| PS1 | Two batches at sixteen phases of each of three PSCLKs: the 200 MHz idelay clock, an unrelated 197 MHz clock, and an unrelated 83 MHz clock | Five PSEN, one PSCLK wide, in each batch's direction. Each next PSEN comes on the PSCLK after its PSDONE. Busy covers every batch to its last PSDONE. Every run's edges are the recorded ones. |
| PS2 | A reset with a batch in the handshake, in the runner's pending slot, and mid-batch three and two PSCLK edges before a PSEN | The runner sees the reset on the third PSCLK edge after rst_n falls. No PSEN comes after that edge, and the one before it still does. Busy and fault read 0, and a fresh batch then runs whole. |
| PS3 | PSDONE on the watchdog's last PSCLK, then one PSCLK later | All steps run on the last PSCLK. One PSCLK later the batch ends at its first step. The fault shows on the second clk_i edge after the watchdog's PSCLK edge and holds on every clk_i edge until a reset. |
| PS4 | A batch still running when a repair starts; the lock back on the relock deadline's clock, then one clock later | The MMCM reset rises once, after the batch's last PSDONE, and no clk_i edge holds it with steps owed. The bench counts the relock deadline D itself: lock on D's clock gives ACQUIRE on edge D, one clock later gives FAULT on edge D. Each verdict is read from the status word on edge D itself and again on D + 1. |

Busy rises one PSCLK after the handshake's acknowledge, and both cross into
clk_i. So the servo can see the acknowledge a clock before busy only when
PSCLK is slower than clk_i. Then the second batch is sent while the runner is
busy, and waits in its pending slot. In this run that happens at three phases
of the 83 MHz clock. A premise check fails the bench if no phase, or every
phase, reaches it.

A zero-delay simulation sees only the order of edges. So two phases that fall
between the same two edges behave alike, and PS1 sweeps the clock ratios as
well as the phase.

### The record

`ps_seam_ps1.txt` holds PS1's 48 runs, one line each: the PSCLK, the phase,
and each edge in PSCLK edges from the first send. `s` is a send with its
batch, `a` the handshake's acknowledge, `e` a PSEN, `d` a PSDONE, and `B` and
`b` busy's rise and fall as clk_i reads it. PS1 checks each PSCLK's sixteen
runs against it and prints the first run that differs.

`make ps-seam-record` writes the record from the run, then grades the file it
reads back. So a record that could not be written fails PS1 rather than
passing against the run's own copy.

The last line before the tally is a digest over the whole run. On every
clk_i edge it takes the 32-bit status word, the MMCM reset, the handshake's
send and its 15-bit batch. On every PSCLK edge it takes PSEN, PSINCDEC and
PSDONE. The bench compares it with the digest recorded before the move, as a
check on everything the named checks do not reach.

## Planted defects

`ps_seam_plants.py` plants each defect in a copy of the servo and rebuilds
the bench against it. A plant is caught only when the bench fails exactly the
checks its row lists, each once. Every other check of the clean run must
report a pass, once, and the tally must count the clean run's checks and the
row's failures. An extra failure, a missing one, a missing result, a wrong
tally, or a run with no tally refuses the plant. So no plant passes on
collateral damage. The clean build must pass first.

Before any plant, `ps_seam_plants.py` checks that rule on made-up runs. It
also checks that every check the clean run prints is listed by some plant.
The ten premises are the exception: they only say a stimulus landed where it
was aimed. A listed check that the bench no longer runs is refused too.

Nineteen plants change the runner, its reset synchroniser or its busy
crossing. They:

- drop a batch sent while it is busy, or one whose low count bits are zero;
- drop busy at the last PSEN, or raise it only from the pending slot;
- give one PSEN fewer, or hold PSEN a second PSCLK;
- invert the direction, or pass through IDLE between steps;
- move the watchdog a PSCLK either way;
- clear the fault on the next batch, or go on after a fault;
- ignore the reset, keep the pending slot across it, or wire the PSCLK side
  to no reset;
- make the reset synchroniser a stage shorter or longer;
- bring the request to the pending slot a PSCLK later;
- cross busy into clk_i through one more flop.

Nine plants change the servo arms the runner meets. The status word hides
the fault while busy. The repair's quiesce does not wait for the runner, or
pulses the MMCM reset on its first clock. The relock wait loads one clock
short, its deadline comes a clock early, or it takes the lock one flop early,
or never. A relock in time passes through HOLDOVER for a clock before
ACQUIRE, or a relock given up sets the DRP fault a clock after FAULT.

Two defects are not planted. The first is the handshake's PSCLK side alone
not reset. `rst_n` is synchronous to clk_i and held for several clocks, so
the runner is in reset before that side could see the source's reset. Any
stray request is dropped. A PSCLK side with no reset at all is planted
instead.

The second is the quiesce's `!hs_send_r` term. No stimulus here reaches the
quiesce with a batch still in the handshake. With the term dropped, the digest
is unchanged, so the bench does not hold that term.

## Running

```sh
make ps-seam          # build and run against the record, exit 0 = PASS
make ps-seam-plants   # the planted defects, four at once
python3 ps_seam_plants.py --jobs 9
make ps-seam-record   # write PS1's record anew (before the move only)
```

The bench must be built with the Verilator release that CI builds (5.050),
through `VERILATOR=`. A fresh build takes about seven seconds, and the run
takes about 0.15 s. Each plant costs one build.

## How to modify

Keep each premise check. A stimulus that misses its clock must fail the bench,
not pass on an easier clock. Keep reading only signals that stay in the
servo, so the bench still runs after the move.

When you add a check, list it in a plant's row. Otherwise
`ps_seam_plants.py` refuses the run. When a plant's failures change, its
refusal prints the missing and the extra checks, which are the edit its row
needs. When a case's stimulus moves, run the plants again. A plant that no
longer fails has lost its stimulus.

Record PS1 again (`make ps-seam-record`) and update `kRecordedDigest` only
when the stimulus changes, never in the change that moves the runner. That
change must pass against the record made before it.

## Impact

The bench runs in `make` with the other servo harnesses. It adds about seven
seconds of build and a fraction of a second of run to the suite. It covers
the runner and the servo arms that wait on it. It does not cover the MMCM's
own phase response or timing closure.
