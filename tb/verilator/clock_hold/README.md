<!-- SPDX-FileCopyrightText: 2026 Kebag Logic -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->

# clock_hold -- a listener while PTP time is uncertain

Level: for someone who changes the media clock, the presentation queue or the
rule on uncertain time.

This bench grades the rule of
[Uncertain time](../../../docs/design/MEDIA_CLOCK_FOLLOWING.md#uncertain-time)
(#1335): what the sound does while the talker's PTP time and ours differ.

## Contents

- **[How it works](#how-it-works)** -- the three clocks, the real modules, and how a slip is seen
- **[What it checks](#what-it-checks)** -- the thirty-four rows, and what must hold in each
- **[How to run it](#how-to-run-it)** -- one place, four places, the planted defects, or one row
- **[How to change it](#how-to-change-it)** -- where a row stands, and what a new point of the rule needs
- **[What it leaves out](#what-it-leaves-out)** -- the parts that other suites grade
- **[CI source pieces](#ci-source-pieces)** -- separate AAF and CRF runs and their required complete union

## How it works

The bench has three clocks of its own: true time, the talker's PTP time and
ours. The talker's media clock runs in true time, and its PDUs carry the
talker's PTP time. The device under test sees only what a device can see.

The real modules are `KL_aaf_rx_depacketizer`, `KL_aaf_clock_meter`,
`KL_crf_rx`, `KL_mmcm_drp_servo`, `KL_media_domain_event`, `KL_render_queue`,
`KL_ptp_clock_validity` and `KL_media_clock_hold`. The MMCM is a model.

The AAF stream comes in as Ethernet frames, so `tu`, `sequence_num`, the
timestamp and the samples are read from the octets of a frame. In the runs
that follow AAF the frames have a VLAN tag, and in the runs that follow CRF
they have none.

The wrap has two Stream Inputs, and the stream is bound to the second one. So a
sample that goes to the wrong input is not heard.

These lines of `milan_datapath.sv` come in as its own text, through
[`dp_glue.py`](../follow_ring/dp_glue.py):

- the choice of the reference, the lock of the clock domain, and the hold with
  what it takes from the servo;
- the reference inputs of the servo;
- the outputs of the depacketizer;
- the header inputs and the sample inputs of the presentation queue.

The other ports are written again in `clock_hold_wrap.sv`. A wrong connection
there, in the datapath, stays unseen here. The legs `--hold` and `--tu` of
[`milan_dp_mclk`](../milan_dp_mclk/README.md) check the hold's nets in the
whole datapath.

Each sample carries its frame number. So the bench sees a slip as a jump of
that number at the output, and a silence as a missing sample.

`clk_i` is 3.125 MHz, a sixteenth of the shipping clock, and the audio clock is
slowed with it. The rule's own times, 2 s, 5 s and 15 s, are real.

## What it checks

Each row runs for a followed AAF stream and for a followed CRF stream.

| Row | What happens | What must hold |
|---|---|---|
| `nothing` | The two times agree | No hold |
| `change`, `change-40ms-late`, `change-100ms-late` | 40 ppm apart for 3 s, with our verdict at once or later | One hold, to 5 s after the last uncertain moment |
| `own-verdict` | Only we change our time | The same |
| `better-grandmaster` | Both take a time 1.5 s ahead, we 80 ms later | The same |
| `one-lost`, `one-in-1000-lost` | PDUs are lost while our time is 3 s away | A lost PDU moves nothing |
| `two-lost`, `twenty-lost` | The same, in one piece | 12 and 120 frames silent, no slip |
| `jump-of-10` | `sequence_num` goes 10 further, and no PDU is missing | One PDU is dropped: 6 frames silent |
| `jump-of-10-then-lost` | The same, and four PDUs after the jump one is lost | 12 frames silent, and no old sample plays |
| `jump-of-100` | It goes 100 further | 57 PDUs are dropped: 342 frames silent. Then the stream starts again, 36 frames nearer |
| `jump-of-100-near-by-wrap` | The same, our time 1000 frames further away: by the queue's frame counter, which wraps, the timestamp is near. It is 3.02 s in the past, which 32 bits read as the future | The same |
| `jump-of-100-late-by-wrap` | The same place in that counter, one turn of 65536 frames nearer: the timestamp is 1.66 s in the past | The same |
| `back-by-6` | It goes back by 6 | Six PDUs are dropped |
| `repeated`, `swapped` | A PDU comes twice, or after the next one | It is dropped |
| `noisy-syncs` | 3 us of noise on each Sync | One hold, to 5 s after our verdict falls |
| `changes-for-5s` | Four discontinuities in 5 s | A hold of 12 s without an unlock |
| `ten-frames-ahead` | Our time ends 10 frames ahead of the talker's | One slip of 10 frames, after the hold |
| `two-holds` | `tu` for 3 s, twice, 9 s apart | Two holds of 8 s without an unlock |
| `tu-for-20s` | The talker sends `tu` for 20 s | One unlock at 15 s, and a new lock |
| `tu-to-the-60th` | The hold would end with its 60th quarter second | It ends there, without an unlock |
| `tu-to-the-61st`, `tu-to-the-62nd` | It would end with the 61st, or later | One unlock with the 61st quarter |
| `tu-first-our-change`, `tu-first-falls` | `tu` is 1 from the first PDU | It counts only when it falls |
| `tu-first-returns` | It falls, and comes again for good | It counts then: one unlock after 15 s |
| `tu-first-apart` | `tu` stays 1 from the first PDU to the end, and the times run 40 ppm apart for 60 s | The lock ends with the servo's window; sound, with counted slips |
| `alone-talker-tu` | A build without a grandmaster | The talker's `tu` alone holds |
| `alone-then-grandmaster` | The same build, and a grandmaster comes | The fall of our own verdict holds |
| `bind`, `bind-tu-falls` | The row begins with the bind | No hold before the lock |

In each row up to `tu-for-20s` the audio clock stays within 3 ppm of the
talker's, and the sound slips at most once. Only the rows where `sequence_num`
jumps have two slips: one at the jump, and one at the return to the timestamps.

Every row also counts what is really heard. The sound must run when the row
begins, and the samples and the silence together must fill the row. A row that
begins with the bind has a time by which the first sample must come.

Two checks look at the samples' order and place. No sample may be older than
the one before it. And at the end of the row, and where a further hold begins,
the sound must be at the place that the timestamps name, to about half a frame.
The check at the end is left out where `tu` stays 1 to the end, because those
PDUs are counted. `tu-first-apart` has no such place either: there the two
times never meet again.

A slip has its time too. It may come when the hold ends and the timestamps are
used again, where `sequence_num` jumps, or where a `tu` of 1 ends that was there
from the first PDU. A slip at any other time fails the row, although the number
of slips is right.

Each hold is timed against the quarters that the device counts. It begins with
the first uncertain moment since the hold before it, ends with the 21st quarter
of certain time, and the unlock comes with its 61st quarter. The first hold
that is wrong is kept and printed, so a later right one does not hide it.

Our own verdict is checked at every moment. It is 1 for 2 to 2.25 s after each
break, and while our time is not synchronised, and 0 else.

What a row expects comes from the bench: from its three clocks, and from the
numbers that it put into the frames. Only the quarters are the device's own, and
the same times are checked in seconds too. A row that ends early, stays silent
or has no figures fails.

A row prints one line with its figures, then its failed checks.

## How to run it

```sh
make            # every row, at one place in the servo's window
make phases     # the same at four places
make mutants    # each planted defect must fail its named row
```

`python3 mutants.py --phases 4` runs each planted defect at the four places, and
the named check must fail at each of them.

At the shipping clock of 50 MHz a row takes 16 times as long. So only some rows
run there, by hand:

```sh
make build CLK_HZ=50000000 FRAME_DIV=128 MDIR=obj_dir_50
obj_dir_50/Vclock_hold --row change,own-verdict,better-grandmaster,one-in-1000-lost
```

One row alone: `obj_dir/Vclock_hold --source crf --row change,one-lost`. A name
that no row has is refused.

## How to change it

A row is one entry of `kRows` in `sim_main.cpp`: its start, how long it runs,
what happens, and its limits. The words for what happens are in
`ptp_story.hpp`. The rows of one start share it: the bench runs to the lock
once, and each row goes on from there in a process of its own.

A new point of the rule needs a row, and an entry in `mutants.py` that breaks
the point and names the check that must fail.
Name what the defect always does. A check that fails at only one of the four
places is the wrong name: a small change of the bench can make it pass. So run a
new defect with `--phases 4`.

## What it leaves out

The packet grid and the loopback ring are graded by
[`follow_ring`](../follow_ring), and the connections in the datapath by
[`milan_dp_mclk`](../milan_dp_mclk/README.md).

## CI source pieces

With `--ci-pieces`, the suite runs as two pieces: AAF and CRF. Each invokes the
same executable with `--source`, without selecting rows or changing assertions.
The ordinary `make` still runs both sources. `ci-list` owns the two-source
inventory; the case receipts and union job require both sources exactly once,
with each complete log bound to its receipt. A missing piece makes the union red.
The one-phase union retains all 1392 checks.

Timing on four simulation workers with Verilator 5.050: AAF 147.52 s including
build, CRF 140.56 s with the same build cached (allow another 5.29 s for build).
Hosted run 52848150301 measured the three `gptp_shadow` pieces at 877, 1489,
and 1270 s; their signed local figures in `suite_durations.py` are 776, 768,
and 763 s. The largest hosted/local ratio is 1.94. Rounding that to 2 gives
under 300 s per source, below 540 s (60% of the unchanged 900 s guard).
These are projections; each piece's first hosted measurement supersedes them.
