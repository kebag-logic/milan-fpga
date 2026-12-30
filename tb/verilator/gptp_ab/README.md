<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# gptp_ab -- how well the fabric gPTP plane keeps time

**Level: Developer.** This bench measures the fabric gPTP plane against a modelled peer: its offset, its lock time, its
answers, and what it does when the grandmaster or the link goes (#884).

`make` builds it and holds one short run to its limits. Exit 0 means that they held.

## Contents

- **[How it works](#how-it-works)** -- The plane, the peer and the wire between them.
- **[The runs and the figures](#the-runs-and-the-figures)** -- What each run shows, and the names of its figures.
- **[The table](#the-table)** -- Every case with several stamp phases, why one run is not enough, and what a record is.
- **[The limits and the planted defects](#the-limits-and-the-planted-defects)** -- What must turn the bench red.
- **[What it does not show](#what-it-does-not-show)** -- What needs a board, and the smallest error that is seen.
- **[How to modify](#how-to-modify)** -- A new figure, a new case, another plane.
- **[What a change affects](#what-a-change-affects)** -- When to run the table again.

## How it works

`tb_gptp_ab.sv` holds the plane as the product wires it, at 50 MHz: `KL_gptp_shadow` with its engine and microcode, the
PHC `timestamp_counter` behind its crossing, the link guard with the product's times, the launch observer, and the
judge of the AVTP `tu` bit.

The peer is C++ and shares no code with the plane. `peer.h` has its clocks, its frames and its servo, `station.h` its
messages and the record of what the plane did, `bench.h` the clocks of the simulation and the wire.

Every offset is read from outside: the PHC against the peer's clock, at one instant, each millisecond. The PHC is read in
whole nanoseconds, so an offset is read up to 1 ns low. The plane's own opinion of its offset is not used.

The stamps of the plane are compared with the PHC at the instant that they name:

- **Arrivals:** every frame of the peer, at the plane's stamp port.
- **Departures that it tells:** its Pdelay_Resp and its Sync, from their Follow_Up.
- **Its own Pdelay_Req:** worked out from the delay that it publishes, by equation (11-5) of IEEE 802.1AS-2011.

The peer reads the plane's messages as IEEE 802.1AS-2011 writes them. A time is the timestamp and the `correctionField`,
signed, in 2^-16 ns (11.4.2.4). The delay is equation (11-5) with the measured rate ratio. One table holds each message
by port identity and sequence number (11.4.2.6). An answer counts only with a Follow_Up of its own, and each counts once.

## The runs and the figures

`make list` prints every run of the table. `obj_dir/Vtb_gptp_ab_sim RUN [name=value ...]` makes one; the options are
`ppm`, `seed`, `delay_ns`, `seconds`, `flood`, `residence_ns`, `eth_phase_ps` and `launch_shift`.

| Run | What happens | Figures of its own |
|---|---|---|
| `slave` | The peer is the grandmaster | `lock`, `offset`, `pdelay.error`, `rate`, `clock.steps`, `stamp`, `messages` |
| `master` | The plane is the grandmaster, the peer's servo follows it | the same, but `rate` is `none`; `sync` |
| `better` | A better grandmaster appears behind a bridge, with another time and rate | `new.identity`, `tu.on`, `tu.length`, `new.lock` |
| `silent` | The grandmaster falls silent for 6 s | `tu.on`, `grandmaster`, `holdover`, `again` |
| `nosync` | Only its Sync stops, for 6 s | the same |
| `linkdown` | The link is down for 1 s | `capable`, `tu.on`, `again.lock` |

- **`lock`** is the time from the link's start until the offset stays within 100 ns, for the last second of the run at
  least. Without that it is `none`.
- **`offset`** is taken from 2 s after the lock to the end of the run, with the flood from the flood's start at the
  earliest. `clock.steps` counts from the lock.
- **`pdelay.error`** is the published link delay less the true one. The published word is 0 for a negative delay, so
  for those the offset is the evidence.
- **`rate`** is the correction that drives the PHC, at each change.
- **`turnaround`** goes from a request's arrival at the plane to the departure of its answer, on the wire.
- **`messages`** counts messages of the plane that are `missing`, `double` or `foreign`: ones that nothing asked for. A
  `FAULT` line names each.
- **`frames.dropped_others`** counts drops that did not hit a request. Each drop is matched to its frame by the order in
  which the plane reads them. A request that is neither answered nor dropped is a missing message.
- **`sync.rate_error`** is the rate in the plane's Follow_Up less the rate that its stamps show.
- **`tu.length`** goes from the change of the identity to the end of the one interval of `tu` that covers it.
- **`capable.off`** is the last instant without a link at which `asCapable` was 1.
- **`holdover.peak`** is the largest distance to the lost grandmaster's clock up to that time after the event.

With `flood=1` the peer also sends 32 Pdelay_Req back to back, once in every 200 ms, at a random time of them. No
802.1AS port does so: it is a load.

In `better` 2.5 ms of the new grandmaster's time travel in the `correctionField`. `residence_ns` puts any amount there in
the run `slave`, also a negative one; the figures must stay the same.

## The table

```
make figures JOBS=2
```

One run says little. The phase of the transmit clock against the datapath's moves every stamp by up to a clock (#1039),
and the peer sends Announce and Pdelay_Req once a second, at a time of its own. So each case runs with eight phases, the
link delays with four, and each phase has its own launch time and seed. The table gives the median, the least and the
most.

It takes hours of CPU time. A stopped table goes on where it was.

Each run leaves a record. Its first line has the hashes of the program and of the microcode, and the run's arguments. Its
last line has the run's end, the number of samples and the number of figures. No table is written with a record that is
not complete, or that is of another program, microcode or run.

## The limits and the planted defects

`figures.py` holds the limits. Each says where it is from: a clause, a calculation, or "ours" where no text sets a number.
`make` judges the `slave` run, `make check` one short run of each kind and one with the flood.

`make mutants` plants the defects of `mutants.py`, each in a copy of the sources, and each must break the one limit it
names. They are in the plane's stamps and servo, its messages and what it publishes. The last one is in the peer: a Sync
with a wrong rate must miss the lock, so the peer is no friend of the plane. Then it forges records of a run, and the
table must refuse each.

## What it does not show

- A small error of a departure stamp. A right one is up to 12.6 ns off, by the phase. So one run surely sees an error above
  26 ns of an answer or a Sync, and above 30 ns of the plane's own Pdelay_Req. The medians of the table show less.
- The delay of a PHY and its asymmetry, the drift of an oscillator, a bridge or grandmaster of another maker.
- The MAC's own latency. The wire here starts behind the MAC; `gptp_txts` has the stamps over the real one.
- 100 Mb/s. Both clocks and the observer run as at 1 Gb/s.

## How to modify

- **A new figure** is a `figure(...)` line in `sim_main.cpp`. The table takes it from there; a limit on it is a line in
  `LIMITS`.
- **A new case** is a line in `CASES`; a new run is a function in `sim_main.cpp`.
- **A new defect** is an entry in `PLANTS`, with the run and the figure whose limit it breaks.
- **Another implementation of gPTP** can take the plane's place in `tb_gptp_ab.sv`. The peer, the wire and the figures
  see only its ports. Its port identity is `kPlane` in `station.h`.

## What a change affects

A change of the servo, the microcode, the stamps or the PHC moves these figures. `make check` shows a gross change; run
the table before and after to see a small one.
