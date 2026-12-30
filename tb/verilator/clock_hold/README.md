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
- **[What it checks](#what-it-checks)** -- the nineteen rows, and what must hold in each
- **[How to run it](#how-to-run-it)** -- one place, four places, the planted defects, or one row
- **[How to change it](#how-to-change-it)** -- where a row stands, and what a new point of the rule needs
- **[What it leaves out](#what-it-leaves-out)** -- the parts that other suites grade

## How it works

The bench has three clocks of its own: true time, the talker's PTP time and
ours. The talker's media clock runs in true time, and its PDUs carry the
talker's PTP time. The device under test sees only what a device can see.

The real modules are `KL_aaf_clock_meter`, `KL_crf_rx`, `KL_mmcm_drp_servo`,
`KL_media_domain_event`, `KL_render_queue`, `KL_ptp_clock_validity` and
`KL_media_clock_hold`. The lines that bind them come out of
`milan_datapath.sv` through
[`dp_glue.py`](../follow_ring/dp_glue.py), so the bench runs the datapath's own
text. The MMCM is a model.

Each sample carries its frame number. So the bench sees a slip as a jump of
that number at the output, and a silence as a missing sample.

`clk_i` is 6.25 MHz, an eighth of the shipping clock, and the audio clock is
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
| `repeated`, `swapped` | A PDU comes twice, or after the next one | It is dropped |
| `noisy-syncs` | 3 us of noise on each Sync | Our verdict falls 2 s after the break |
| `changes-for-5s` | Four discontinuities in 5 s | A hold of 12 s without an unlock |
| `tu-for-20s` | The talker sends `tu` for 20 s | One unlock at 15 s, and a new lock |
| `tu-first-our-change`, `tu-first-falls` | `tu` is 1 from the first PDU | It counts only when it falls |
| `tu-first-apart` | The same, and 40 ppm apart for 60 s | The lock ends with the servo's window; sound, with counted slips |
| `alone-talker-tu` | A build without a grandmaster | The talker's `tu` alone holds |
| `bind`, `bind-tu-falls` | The row begins with the bind | No hold before the lock |

In each row up to `tu-for-20s` the audio clock stays within 3 ppm of the
talker's and the sound slips at most once. A row prints one line with its
figures, then its failed checks.

## How to run it

```sh
make            # every row, at one place in the servo's window
make phases     # the same at four places
make mutants    # each planted defect must fail its named row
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

## What it leaves out

The packet grid and the loopback ring are graded by
[`follow_ring`](../follow_ring), the whole datapath by
[`milan_dp_mclk`](../milan_dp_mclk/README.md).
