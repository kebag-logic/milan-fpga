<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# gptp_ab -- how well the fabric gPTP plane keeps time

**Level: Developer.** This bench measures the fabric gPTP plane against a modelled peer: its offset, its lock time, its
answers, and what it does when the grandmaster or the link goes (#884).

It compares two implementations of gPTP by the clock that each makes with the same partner. Its limits find a gross
fault. Green limits do not show that an implementation keeps the standard, and no choice between two is made on them
alone: [what it does not show](#what-it-does-not-show) says what else that needs.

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

The peer is C++ and shares no code with the plane:

| File | What it holds |
|---|---|
| `peer.h` | The peer's clocks, its frames and its servo, and the one check that a frame is whole |
| `station.h` | The peer at work: what it sends, and what it takes as a neighbour of the plane |
| `plane.h` | What the judge may see of an implementation, and how the plane shows it |
| `judge.h` | The record of what the implementation did, against the wire and the PHC |
| `bench.h` | The clocks of the simulation and the wire |

Every offset is read from outside: the PHC against the peer's clock, at one instant, each millisecond. The PHC loses less
than 1 ns to rounding down. The plane's own opinion of its offset is not used.

The judge sees an implementation of gPTP only by its frames and by `plane.h`: the stamps that it takes, the frames that
it says it dropped, and what it publishes. Each stamp is compared with the PHC at the instant that it names:

- **Arrivals:** every frame of the peer, where the implementation takes the stamp.
- **Its own Pdelay_Req:** the same, for each one from the first on.
- **Its Pdelay_Resp and its Sync:** the time that their Follow_Up tells.

The peer reads messages as IEEE 802.1AS-2011 writes them. A time is the timestamp and the `correctionField`, signed, in
2^-16 ns (11.4.2.4). The delay is equation (11-5) with the measured rate ratio. A message ends where its `messageLength`
says (11.4.2.2). It goes to the gPTP address, in domain 0, with the `twoStepFlag` where it belongs and less than 10^9
nanoseconds in a timestamp. One that is not whole in this sense reaches no reader and earns nothing. One table holds
each message by port identity and sequence number (11.4.2.6). An answer counts only with a Follow_Up of its own, and
each counts once.

## The runs and the figures

`make list` prints every run of the table. `obj_dir/Vtb_gptp_ab_sim RUN [name=value ...]` makes one; the options are
`ppm`, `seed`, `delay_ns`, `seconds`, `quiet`, `flood`, `answer_us`, `repeats`, `residence_ns`, `eth_phase_ps` and
`launch_shift`.

| Run | What happens | Figures of its own |
|---|---|---|
| each | | `turnaround`, `stamp`, `requests`, `frames`, `messages` |
| `slave` | The peer is the grandmaster | `lock`, `identity`, `role`, `offset`, `pdelay.error`, `rate`, `clock.steps`, `tu`, `request` |
| `master` | The plane is the grandmaster, the peer's servo follows it | the same, and `announce` and `sync` |
| `better` | A better grandmaster appears behind a bridge, with another time and rate | `new.identity`, `new.role`, `tu.on`, `tu.length`, `new.lock` |
| `silent` | The grandmaster falls silent for `quiet` seconds, 6 in the table | `tu`, `grandmaster`, `announce`, `sync`, `holdover`, `again` |
| `nosync` | Only its Sync stops, for as long | the same |
| `linkdown` | The link is down for 1 s | `capable`, `tu.on`, `again` |

- **`lock`** is the time from the link's start until the offset stays within 100 ns, for the last second of the run at
  least. Without that it is `none`. The link comes up 100 ms after the reset, so an implementation that starts more
  slowly has that in its `lock`. It must also answer every request from the link's start on: the first one comes 29 to
  639 ms after it in the table, and one without an answer is `missing`. **`new.lock`** and **`again.lock`** are the same
  from the event on, or from the return. They are `none` too if there was no lock before the event: that is no recovery.
- **`identity`** and **`role`** are the times from which the plane names the right grandmaster and has the right role,
  without a break up to the end of the run. Without that they are `none`. **`new.`** and **`again.`** count from the
  event or from the return, as with the lock. A lock does not show the role: a clock that is left alone stays within
  100 ns for seconds, so a plane that never gives the role back would pass.
- **`offset`** is taken from 2 s after the lock to the end of the run, with the flood from the flood's start at the
  earliest. `clock.steps` counts from the lock.
- **`pdelay.error`** is the published link delay less the true one. The published word is 0 for a negative delay, so
  for those the offset is the evidence.
- **`rate`** is the correction that drives the PHC: the one in force where the steady part begins, and each later one.
- **`tu.first`** is when `tu` falls for the first time after the link's start. **`tu.settled`** is how long it is 1 from
  2.25 s after the lock to the end: so long may the plane keep it after a step of its clock (#1335).
- **`request`**, **`announce`** and **`sync`** are the messages that the plane owes by time. `interval` goes from one
  departure to the next, so the sequence number may wrap. `gap` is the longest time without one. It counts the wait for
  the first one, from the link's start or from the new role, and the time from the last one to the end: a plane that
  stops is seen.
- **`turnaround`** goes from a request's arrival at the plane to the departure of its answer, on the wire.
- **`messages`** counts what is wrong with the plane's messages, in every run. A `FAULT` line names each:
  - `missing`: one that is owed, or a number that Sync, Announce or Pdelay_Req left out.
  - `double`: a second one with the same number.
  - `foreign`: nothing asked for it, or it is a Sync or an Announce while the plane is not the grandmaster. One that
    leaves up to 10 ms after the plane gave up the role may have been on its way. The 10 ms are the project's choice.
  - `malformed`: not whole.
  - `unstamped`: an event message without a valid stamp. That of a Pdelay_Req of the plane must come within 15 ms. For
    a message that arrived only an absent stamp counts, not a late one, and none is asked of the run's last 15 ms.
- **Messages at the end of a run** are not judged while they may still come: a Pdelay_Resp for 15 ms, a Follow_Up of a
  Sync for 187.5 ms, one of a Pdelay_Resp for 1 s. So an answer 5 ms before the end without a Follow_Up counts neither as
  answered nor as missing. The same holds for what is open when the link is lost: it is cancelled. Only a Follow_Up that
  was seen makes an answer count in `requests.answered`.
- **An answer across a step of the PHC** may have no Follow_Up: the turnaround in it would be wrong by the step (#1337).
  The judge excuses it only if the PHC stepped between the two times of that answer, one answer for each step. The step
  is the clock edge at which the PHC changes, one after its command, and both times are read by that same edge. It counts
  as asked and in `requests.excused`, not as answered. A clock that is set to a time counts as one that is stepped. The
  plane also leaves the Follow_Up out for a step in the 0.5 us after the answer left, before it has the stamp. The judge
  calls that `missing`: with one request a second it is one step in two million.
- **`requests.bursts`** counts the bursts of the flood that arrived whole and back to back: without them the run
  would show no flood.
- **`frames.dropped_others`** counts drops that did not hit a request. Each drop is matched to its frame by the order in
  which the plane reads them. A request that is neither answered nor dropped is a missing message.
- **`sync.rate_error`** is the largest difference, without its sign, between the rate in a Follow_Up and the ratio that
  the first and the last stamps show.
- **`quiet.announces`** counts the Announce that arrived while Sync was silent: none in `silent`, one a second in
  `nosync`.
- **`tu.on`** and **`grandmaster`** count from the event; `tu.on` is `none` if `tu` was 1 before it, and `grandmaster` if
  the plane did not take the role before the silence ended. **`tu.timeout`** and **`grandmaster.timeout`** count from
  the last pair of Sync and Follow_Up that the plane had, as the standard's timeout does.
- **`tu.length`** goes from the change of the identity to the end of the one interval of `tu` that covers it.
- **`capable.off`** is the last instant without a link at which `asCapable` was 1.
- **`holdover.peak`** is the largest distance to the lost grandmaster's clock up to that time after the event.

With `flood=1` the peer also sends 32 Pdelay_Req back to back, once in every 200 ms, at a random time of them. No
802.1AS port does so: it is a load.

The peer is an easy partner: it answers after 20 us and never repeats itself. Two options make it less easy:

- **`answer_us=10000`** lets it answer after just over 10 ms, inside the 15 ms of Milan v1.2 4.2.6.2.6. At 100 ppm a plane
  that leaves the rate ratio out of equation (11-5) then has a delay that is 500 ns wrong.
- **`repeats=1`** sends former messages once more, from 6 s on: the whole former answer before every second answer, the
  former Follow_Up within each answer, and the former Follow_Up before that of every second Sync. The whole answer
  does not come before each one: a Pdelay_Resp with another number ends the exchange (Figure 11-8), so a plane that
  keeps the standard would never finish one.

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

Each run leaves a record. Its first line has the hashes of the program, of the microcode and of the output. The output
names the run's arguments first, and its end and its number of samples last. `read` in `figures.py` is the one place that
takes a record, for the limits and for the table. It wants one run, each figure of that run once, in its unit and with a
number. A `none` is taken in two cases only: it is what the run waited for and did not see, such as a lock, or another
figure of the record says why it cannot be there. The offset, the delay and the rate are there exactly when the clock
locked 2 s before the end. A figure is not taken either without the one that it is built on: a timeout without the event
that ends it, the gaps of Sync and Announce without the role, a recovery without a lock before the event. A `none` in the
table is therefore a finding, never a gap. The first line of each case says how many of its runs locked, and each figure
says in how many it is `none`, beside the median of the others.

The table stops at a record that is refused, at a file in its folder that is no record of it, and at a second table on
the same folder. A record gets its name when it is whole on the disk, so a crash costs only the runs that were under way.

## The limits and the planted defects

`figures.py` holds the limits. Each says where it is from: a clause, a calculation, or "project choice" where no text sets
a number. Messages may be as slow as the protocol allows. The time from a Sync to its Follow_Up has no number in it, so it
is only reported. `lock` is stricter than the protocol, which allows five exchanges before `asCapable`.

`make` judges the `slave` run. `make check` judges one short run of each kind, one with the flood and one with each of the
two less easy partners. What an implementation owes on the wire is judged in all nine: its messages, the time of its
answers and its stamps.

A limit that holds in one phase can break in another: `make check PHASES=8` judges all nine runs in each of the table's
phases. Run it when a limit or a run changes.

`make mutants` plants the changes of `mutants.py`, each in a copy of the sources.

- **Defects** in the plane's stamps, servo and messages and in what it publishes: each must break the one limit it names.
- **A wrong role or a wrong grandmaster** beside a clock that is right, in each run: only `identity` and `role` see it.
- **A step of the PHC** less than one clock before a request arrives or after its answer leaves: a Follow_Up that is
  left out is missing. With the step on the other side of the same instant it is excused, and every limit must hold.
- **Two in the peer:** a Sync with a wrong rate must miss the lock, so the peer is no friend of the plane. A peer without
  Sync before the event leaves no lock to come back to, so no recovery counts.
- **Two in the judge:** without its excuse for an answer across a step, today's right plane must fail. One that counts
  an answer as done because the link was lost must be seen.
- **Three in the runs:** a flood that does not come, a silence with Announce and one of Sync only without it must be seen.
- **What the protocol allows:** a sequence number that wraps, of Sync and of Pdelay_Req, a Sync every 180 ms, an answer
  after 12 ms, one without a Follow_Up across a step or before the link is lost, a steady rate, a grandmaster that
  starts late. With these every limit must hold.

Then it forges records and folders, and the table must refuse each. Some have a right seal, all names and no measurement.

## What it does not show

- That an implementation keeps IEEE 802.1AS and Milan. That needs its own conformance tests, on both sides of a
  comparison, before one of the two is chosen. #1386 has the list, with each point below that must be closed first.
- How far the clock is off while `tu` is 0 before the lock. `tu.settled` begins 2.25 s after the lock. #1387 has the figure
  that is missing: today's plane is up to 10 us off then.
- What else the processor has to do. The only load here is the flood of requests. The fabric does not care, but a processor
  that also serves AECP, ACMP and the rest does, so the bench favours software. This must be closed before a choice.
- A small error of a departure stamp. A right one is up to 12.6 ns off, by the phase, so one run surely sees an error
  above 26 ns, of each stamp that it judges. The medians of the table show less.
- The delay of a PHY and its asymmetry, the drift of an oscillator, a bridge or grandmaster of another maker.
- The MAC's own latency. The wire here starts behind the MAC; `gptp_txts` has the stamps over the real one.
- Most of the plane's Announce. It must be whole, come in time and name the plane as the grandmaster. No figure judges its
  other fields.
- Whether 5 s, 6 s, and 9 s with the slow partner are the right limits for `lock`. No text sets them: they are the
  project's own choice, and an implementation that keeps the protocol can be slower.
- A plane that does not check the number of a Pdelay_Resp. The pattern of `repeats` can miss a receiver that checks only
  the number of the Follow_Up.
- An answer across a step that has its Follow_Up all the same, so that the neighbour computes a wrong delay. `gptp_txts`
  judges that for the plane; another implementation needs such a test of its own.
- Lost messages, a second neighbour on the link, and a link delay above the threshold of 800 ns.
- 100 Mb/s. Both clocks and the observer run as at 1 Gb/s.

## How to modify

- **A new figure** is a `figure(...)` line in `sim_main.cpp` and its name and unit in `FIGURES`; a limit on it is a line
  in `LIMITS`.
- **A new case** is a line in `CASES`; a new run is a function in `sim_main.cpp`.
- **A new defect** is an entry in `PLANTS`, with the run and the figure whose limit it breaks. Without a figure it is a
  change that must be accepted.
- **Another implementation of gPTP** takes the plane's place in `tb_gptp_ab.sv` and in the class `Plane` of `plane.h`,
  which says what it owes the judge. Its port identity is `kPlane` in `judge.h`. The peer, the wire, the judge and the
  limits stay as they are. The calculated limits of the stamps are those of a 20 ns clock.

## What a change affects

A change of the servo, the microcode, the stamps or the PHC moves these figures. `make check` shows a gross change; run
the table before and after to see a small one.
