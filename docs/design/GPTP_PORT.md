<!-- SPDX-FileCopyrightText: 2026 Kebag Logic -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->

# The gPTP port

gPTP is to move from the fabric's [engine](GPTP_PLANE.md) to software, flexPTP, when that saves fabric and loses no quality ([decision](INTERFACES.md#7-decisions), [#884](https://github.com/kebag-logic/milan-fpga/issues/884)).
The clock and the times of the frames stay in the fabric.
The gPTP port is all that the two sides then say to each other, the same for the small processor in the fabric and for a processor beside it.
This page holds its rules. It is a draft: nothing of it is built, and no number here is measured.

## Contents

- **[Who owns what](#who-owns-what)** -- The two sides.
- **[The records](#the-records)** -- What crosses in the rings.
- **[The rules](#the-rules)** -- Ten of them.
- **[Open](#open)** -- And what settles each point.

## Who owns what

| The fabric owns | Software owns |
|---|---|
| the clock: software commands it, nobody else writes it | every gPTP frame and its fields, the answers to Pdelay_Req too |
| wire times for event frames in both directions, from the [stamp unit](../../hdl/ieee8021as/gptp_tsu/doc/KL_gptp_tsu.md), and arrival ticks for received frames | the station's identity, the sequence numbers, every exchange |
| the link's state, and whether a network port is open | the choice of the best master, and the servo |
| what the device shows of gPTP (to ADP, to AECP, in the tu bit), and when it is taken back | the content of the state words |

The fabric knows nothing of gPTP beyond the stamp unit. It has no identity and holds no exchange.

## The records

The port is one block of its own in the [host window](../reference/CHI_CONTRACT.md), the same on every host. Rings and byte order are the [mailbox's](../reference/MAILBOX_CONTRACT.md#records). Each network port has one ring in each direction.
An in record has four header words. An out record has word 0 only, with `KIND` 3 and `LEN`. A frame follows Ethernet header first and without FCS, in ceil(`LEN`/4) words. Bits not named are 0.

| Word | Bits | Field | Meaning |
|---|---|---|---|
| 0 | `[31:28]` | `KIND` | 1: a received frame. 2: the time of a sent event frame |
| 0 | `[27:24]` | `GEN` | the low four bits of the link's `GEN`. A time or a frame of an earlier link is thrown away: [#1347](https://github.com/kebag-logic/milan-fpga/issues/1347) shows what happens without it |
| 0 | `[23:16]` | `STEP` | the clock's `STEPS` |
| 0 | `[15]` | `OK` | `TIME` is certain |
| 0 | `[14]` | `MISSED` | a record before this one was lost |
| 0 | `[11:0]` | `LEN` | bytes that follow; 4 for `KIND` 2 |
| 1 | `[31:0]` | `ARRIVAL` | the port's `MS`, a count of milliseconds that nothing sets |
| 2, 3 | `[31:0]` | `TIME` | the clock when an event frame passed the wire, in ns, low word first. The board's delays are in it: software adds none |
| 4 on | | | `KIND` 1: the frame. `KIND` 2: messageType in `[19:16]`, sequenceId in `[15:0]` |

The rules name the port's other words. Offsets and widths come with the generated contract, as for the mailbox. With rings of 512 words the block takes 16 K bytes of the window, at `0x124000`, and the rings of one network port fill one block RAM of 36 kbit.

## The rules

1. **One sender, one writer.** An image has the port or the engine, never both. Software sends every gPTP frame, the fabric none. Only the port writes the clock: the register block's clock words do nothing, and the window's `PHC_HOST_ADJUST` is 0.
2. **Every frame comes up whole.** Each accepted frame with EtherType `0x88F7`, event or general, makes one record. Every record has `ARRIVAL`. An event frame has its wire time too, when `OK` is 1; a general frame has `OK` at 0. One over 586 bytes, or one that finds the ring full, is dropped whole and counted in `DROPS`, and the next record has `MISSED`. Each side writes before it moves its head, and reads before it moves its tail.
3. **A time counts only with `OK`, and on the clock's present scale.** `OK` says that `TIME` is certain, nothing else: without it the frame still counts, but its time steers no clock and goes into no frame. `TIME`, `STEP`, `GEN` and `ARRIVAL` belong to the moment the frame passed. Nothing from before a set or a step is used after it, read or unread: a time counts only while its `STEP` is the clock's `STEPS` ([#1337](https://github.com/kebag-logic/milan-fpga/issues/1337)), and software steps again only when it has read the in ring past the last step. A frame's age is `MS` less `ARRIVAL`.
4. **A sent event frame ends in one of three ways.** A record of `KIND` 2 with its messageType, its sequenceId and `OK`: it was launched at `TIME`. The same without `OK`: its time is lost. Neither within 10 ms: nothing is known, and software closes the network port and opens it again. Without a time no Follow_Up of either kind follows. One event frame is outstanding for each network port, and its place stays taken until one of the three, also when its exchange is given up. A general frame is done when `OUT_TAIL` has passed it. At an out record that is no gPTP frame, or is over 586 bytes, the fabric stops: `OUT_TAIL` stays on it and `REFUSED` shows in the word `LINK` until software writes a 1 to it. Then that record is passed over.
5. **Every break closes, and only software opens.** A network port closes at each change of its link or speed, when the stamp unit has lost a record, when software writes `CLOSE`, and when the port detaches (rule 6). The link is the datapath's, with the administrative enable and the link guard. Closed, the fabric writes no record and takes no frame: out records that wait are dropped, and a frame on its way to the MAC ends or is cut. When that way is empty the fabric waits the stamp unit's 10 ms, empties the unit's queue and shows `READY`. Each break counts `GEN` and begins this anew, in a closed port too. Software gives up every open exchange of that network port, then writes `OPEN` with the `GEN` that it read. Nothing happens if `GEN` has moved or `READY` is 0; otherwise both rings start empty. So nothing local crosses a break: `GEN` in a record is a check, not the fence. A neighbour's answer to a request from before the break can still come, so software sends its first Pdelay_Req 20 ms after `OPEN` or later: Milan allows that answer 15 ms. A reply received before its request left cannot count for that request, even if software reads it later.
6. **Software attaches.** Software that starts writes `ATTACH`: every network port closes and the state is taken back, whatever was there. A reset of the fabric and a stop of software detach the port. Detached, it takes no write but `ATTACH`. Software reads `ATTACHED` with each `COMMIT`. A restart of software begins anew: it switches time synchronisation off and on at each network port, so pttPortEnabled toggles (IEEE 802.1AS-2011 10.2.4.12), and that ends a Pdelay_Req cease after multiple responses (Milan v1.2 4.2.6.2.5). A close without a restart or a change of the link keeps the cease.
7. **Set, step and rate are acknowledged.** `STEP` adds a signed 64-bit ns once, `SET` loads one, and `RATE` changes what the clock adds in each period, 3 ppb a step at 50 MHz. The write of the last word is the command. The clock takes it in one period, and counts `STEPS` there for a set or a step. `BUSY` is 1 until then; a command written meanwhile is not done and sets `LOST`. A correction from two times is a `STEP`, never a `SET`. `NOW` is for a look: a read of its low word takes both.
8. **The state is published whole, for the link and the scale it was made for.** The state words are what the device reads from the engine today, with link delay and asCapable for each network port. Software writes them, then `COMMIT` with the `STEPS` and each network port's `GEN` that it read first. If one of them has moved the fabric drops that `COMMIT`: an old one restores nothing. Otherwise it shows the words all in one clock period. `COMMIT` also says if the offset is a new measurement, with the `ARRIVAL` of its Sync, and if the grandmaster or its path changed; the fabric dates the first and counts the second, as the engine does. `PUB` counts every change that a reader can see, a taking back and an `ATTACH` too. A reader of several words reads `PUB` before and after, and starts again if it moved.
9. **The fabric takes back what software no longer stands for.** After half a second without a `COMMIT` that it took, the port detaches: the readers see what an image without gPTP shows, no grandmaster and an uncertain time. A network port's asCapable goes when its link falls. "Synchronised" goes at a set or a step, and for a slave when `MS` is `SYNC_LIMIT` past the `ARRIVAL` of the last new measurement, whatever is committed meanwhile. For a slave only a `COMMIT` with a new measurement brings it back; for a grandmaster, which measures nothing, any `COMMIT` that the fabric takes and that says so.
10. **No work is missed.** The port is one more source of the window's interrupt line. For each network port, `IN` is a level: the in ring is not empty. `LINK` is sticky, set by every change of the word `LINK`: software clears it with a 1, and a new change wins over the clear. Before it sleeps, software clears, then reads `LINK` and the heads again. A new feature bit and a new directory line announce the block; `SW_GPTP` keeps its meaning and stays 0.

The stamp unit's [five rules](../../hdl/ieee8021as/gptp_tsu/doc/KL_gptp_tsu.md#what-the-firmware-must-do) stand: rules 4 to 6 keep its first four, rules 3 and 7 its fifth.

## Open

| Open | What settles it |
|---|---|
| Software answers Pdelay_Req. Milan allows 15 ms (v1.2 4.2.6.2.6); the engine's two observed maxima were [11.009 and 13.432 µs](../findings/117_GPTP_SILICON_EVIDENCE.md#step-2-ascapable-cadence-and-turnaround) | each host at the wire under its worst load, with the script that graded the engine. A host that fails gets a [responder](../../hdl/ieee8021as/gptp_tsu/doc/KL_gptp_tsu.md#what-a-pdelay-responder-in-fabric-would-cost) in the fabric as a block of its own; the records stay |
| Does software reach the engine's figures, and hold its rate without a grandmaster ([#1352](https://github.com/kebag-logic/milan-fpga/issues/1352))? | the comparison of #884, proposed: a modelled peer whose correctionField and rate ratio are not 0, and every time checked against the clock at its instant |
| Drafts: 512 words a ring, the half second of rule 9, the 10 ms of rules 4 and 5. A slave with one neighbour gets 454 words in its worst half second of nominal traffic | a long run on each host under full load with `DROPS` at 0; for the 10 ms the stamp unit's own pull requests ([#1342](https://github.com/kebag-logic/milan-fpga/issues/1342)) |
| `RATE` carries the servo's phase corrections. The media clock follows the engine's slews today | a run with the media clock locked, before the engine leaves an image |
| Two network ports: flexPTP runs one today. One clock, one choice of the best master and one servo remain, and the frame format can stay. Software then fills the correctionField and the rate ratio of the Follow_Up that it passes on (IEEE 802.1AS-2011 10.2.11, 11.2.14.2.3) | a design before the first image with two ports |
