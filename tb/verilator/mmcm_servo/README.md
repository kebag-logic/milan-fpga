<!-- SPDX-FileCopyrightText: 2026 Kebag Logic -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->

# The media-clock servo's phase runner, clock by clock

**Level: Developer · Unit bench · what the servo and the MMCM see of the phase runner, before it moves**

This page covers `sim_ps_seam.cpp`, one of the four `KL_mmcm_drp_servo`
harnesses here. The Makefile's header names the other three.

## Contents

- **[Why it exists](#why-it-exists)** -- The phase runner is due to move into its own module; this bench records its seam first.
- **[How it works](#how-it-works)** -- The four cases, the clocks they run on, and the signals the bench may read.
- **[Planted defects](#planted-defects)** -- The seventeen defects the bench must refuse, and the rule that every check is named by one.
- **[Running](#running)** -- The commands and what they print.
- **[How to modify](#how-to-modify)** -- What to keep when a case changes.
- **[Impact](#impact)** -- What the bench costs and what it does not cover.

## Why it exists

The phase runner turns a batch of phase steps into PSEN pulses, one per
PSDONE. It runs on PSCLK, behind the handshake `u_batch_hs`. Plan item M4
moves it into its own module and leaves its reset synchroniser in the servo.

Before that move, this bench records what the runner does at its seam: each
PSEN, the PSDONE it waits for, and the busy and fault bits the servo reads
back. The change that moves the runner must show the same values on the same
clocks.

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
| PS1 | Two batches at sixteen phases of each of three PSCLKs: the 200 MHz idelay clock, an unrelated 197 MHz clock, and an unrelated 83 MHz clock | Five PSEN, one PSCLK wide, in each batch's direction. Each next PSEN comes on the PSCLK after its PSDONE. Busy covers every batch to its last PSDONE. |
| PS2 | A reset with a batch in the handshake, in the middle of a batch, and in the runner's pending slot | No PSEN after the reset reaches the runner. Busy and fault read 0, and a fresh batch then runs whole. |
| PS3 | PSDONE on the watchdog's last PSCLK, then one PSCLK later | All steps run on the last PSCLK. One PSCLK later the batch ends at its first step, with the fault set. The fault holds over a later batch until a reset. |
| PS4 | A batch still running when a repair starts; the lock back on the relock deadline's clock, then one clock later | The MMCM reset waits for the batch's last PSDONE. On the deadline's clock the repair completes; one clock later it faults. |

Busy rises one PSCLK after the handshake's acknowledge, and both cross into
clk_i. So the servo can see the acknowledge a clock before busy only when
PSCLK is slower than clk_i. Then the second batch is sent while the runner is
busy, and waits in its pending slot. In this run that happens at three phases
of the 83 MHz clock. A premise check fails the bench if no phase, or every
phase, reaches it.

A zero-delay simulation sees only the order of edges. So two phases that fall
between the same two edges behave alike, and PS1 sweeps the clock ratios as
well as the phase.

The last line before the tally is a digest of every port the runner drives or
reads, and of the status word, on every edge. A moved runner's run can be
compared with this one's.

## Planted defects

`ps_seam_plants.py` plants each defect in a copy of the servo and rebuilds
the bench against it. Each plant must make the bench fail, with every check
it names among the `[FAIL]` lines. The clean build must pass first.

Every check the clean run prints must be named by some plant. The five
premises are the exception: they only say a stimulus landed where it was
aimed. The runner refuses a check that no plant names.

Thirteen plants change the runner. They:

- drop a batch sent while it is busy;
- drop busy at the last PSEN;
- give one PSEN fewer;
- hold PSEN a second PSCLK;
- invert the direction;
- pass through IDLE between steps;
- move the watchdog a PSCLK either way;
- clear the fault on the next batch;
- go on after a fault;
- ignore the reset;
- keep the pending slot across a reset;
- wire the PSCLK side to no reset.

Four plants change the servo arms the runner meets. The repair's quiesce
does not wait for it. The relock deadline comes a clock early. The relock
wait takes the lock one flop early, or never takes it.

One defect is left out on purpose: the handshake's PSCLK side alone not
reset. `rst_n` is synchronous to clk_i and held for several clocks, so the
runner is in reset before that side could see the source's reset. Any stray
request is dropped. A PSCLK side with no reset at all is planted instead.

## Running

```sh
make ps-seam          # build and run, exit 0 = PASS
make ps-seam-plants   # the planted defects, four at once
python3 ps_seam_plants.py --jobs 9
```

The bench must be built with the Verilator release that CI builds (5.050),
through `VERILATOR=`. It runs in a fraction of a second; each plant costs
one build.

## How to modify

Keep each premise check. A stimulus that misses its clock must fail the bench,
not pass on an easier clock. Keep reading only signals that stay in the
servo, so the bench still runs after the move.

When you add a check, add a plant that names it. Otherwise
`ps_seam_plants.py` refuses the run. When a case's stimulus moves, run the
plants again. A plant that no longer fails has lost its stimulus.

## Impact

The bench runs in `make` with the other servo harnesses, and adds under a
second to the suite. It covers the runner and the two servo arms that wait on
it. It does not cover the MMCM's own phase response or timing closure.
