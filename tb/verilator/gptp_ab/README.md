<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# gptp_ab -- how well the fabric gPTP plane keeps time

**Level: Developer.** This bench measures the fabric gPTP plane against a modelled peer: its offset, its lock time, its
answers, and what it does when the grandmaster or the link goes (#884).

`make` builds it and holds one short run to its limits. Exit 0 means that they held.

## Contents

- **[How it works](#how-it-works)** -- The plane, the peer and the wire between them.
- **[The runs and the figures](#the-runs-and-the-figures)** -- What each run shows, and the names of its figures.
- **[The table](#the-table)** -- Every case with several stamp phases, and why one run is not enough.
- **[The limits and the planted defects](#the-limits-and-the-planted-defects)** -- What must turn the bench red.
- **[What it does not show](#what-it-does-not-show)** -- What needs a board.
- **[How to modify](#how-to-modify)** -- A new figure, a new case, another plane.
- **[What a change affects](#what-a-change-affects)** -- When to run the table again.

## How it works

`tb_gptp_ab.sv` holds the plane as the product wires it, at 50 MHz: `KL_gptp_shadow` with its engine and microcode, the
PHC `timestamp_counter` behind its crossing, the link guard with the product's times, the launch observer, and the
judge of the AVTP `tu` bit.

The peer is C++ and shares no code with the plane. `peer.h` has its clocks, its frames and its servo, `station.h` its
messages and the record of what the plane did, `bench.h` the clocks of the simulation and the wire.

Every offset is read from outside: the PHC against the peer's clock, at one instant, each millisecond. Every stamp of
the plane is compared with the PHC at the instant that the stamp names. The plane's own opinion of its offset is not
used.

## The runs and the figures

`make list` prints every run of the table. `obj_dir/Vtb_gptp_ab_sim RUN [name=value ...]` makes one; the options are
`ppm`, `seed`, `delay_ns`, `seconds`, `flood`, `eth_phase_ps` and `launch_shift`.

| Run | What happens | Figures of its own |
|---|---|---|
| `slave` | The peer is the grandmaster | `lock`, `offset`, `pdelay.error`, `rate`, `clock.steps` |
| `master` | The plane is the grandmaster, the peer's servo follows it | the same, and `sync.interval`, `sync.to_follow_up` |
| `better` | A better grandmaster appears, with another time and rate | `new.identity`, `tu.on`, `tu.off`, `new.lock` |
| `silent` | The grandmaster falls silent for 6 s | `tu.on`, `grandmaster`, `holdover`, `again` |
| `nosync` | Only its Sync stops, for 6 s | the same |
| `linkdown` | The link is down for 1 s | `capable`, `tu.on`, `again.lock` |

- **`lock`** is the time from the link's start until the offset stays within 100 ns.
- **`offset`** is taken from 2 s after the lock to the end of the run.
- **`pdelay.error`** is the published link delay less the true one. The published word is 0 for a negative delay, so
  for those the offset is the evidence.
- **`rate`** is the correction that drives the PHC, at each change.
- **`turnaround`** goes from a request's arrival at the plane to the departure of its answer, on the wire.
- **`holdover`** is the distance to the lost grandmaster's clock, so long after the event.
- **`frames.dropped_others`** is what the plane counted as dropped, less the requests without an answer. Below 0, a
  request was lost without a count.

With `flood=1` the peer also sends 32 Pdelay_Req back to back, once in every 200 ms, at a random time of them.

## The table

```
make figures JOBS=2
```

One run says little. The phase of the transmit clock against the datapath's moves every stamp by up to a clock (#1039),
and the peer sends Announce and Pdelay_Req once a second, at a time of its own. So each case runs with eight phases, the
link delays with four, and each phase has its own launch time and seed. The table gives the median, the least and the
most.

It takes hours of CPU time. A stopped table goes on where it was, and a folder of another binary is refused.

## The limits and the planted defects

`figures.py` holds the limits, each with its reason. `make` judges the `slave` run, `make check` all five.

`make mutants` plants the defects of `mutants.py`, each in a copy of the sources, and each must break the one limit it
names. Seven are in the plane. One is in the top's wiring of the link, one delays an answer on the wire. The tenth is in
the peer: a Sync with a wrong rate must miss the lock, so the peer is no friend of the plane.

## What it does not show

- The delay of a PHY and its asymmetry, the drift of an oscillator, a bridge or grandmaster of another maker.
- The MAC's own latency. The wire here starts behind the MAC; `gptp_txts` has the stamps over the real one.
- 100 Mb/s. Both clocks and the observer run as at 1 Gb/s.

## How to modify

- **A new figure** is a `figure(...)` line in `sim_main.cpp`. The table takes it from there; a limit on it is a line in
  `LIMITS`.
- **A new case** is a line in `CASES`; a new run is a function in `sim_main.cpp`.
- **A new defect** is a line in `PLANTS`, with the run and the figure whose limit it breaks.
- **Another implementation of gPTP** can take the plane's place in `tb_gptp_ab.sv`. The peer, the wire and the figures
  see only its ports.

## What a change affects

A change of the servo, the microcode, the stamps or the PHC moves these figures. `make check` shows a gross change; run
the table before and after to see a small one.
