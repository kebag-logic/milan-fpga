<!-- SPDX-FileCopyrightText: 2026 Kebag Logic -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->

# The gPTP port

gPTP is to move from the fabric's [engine](GPTP_PLANE.md) to software, flexPTP, when that saves fabric and loses no quality ([decision](INTERFACES.md#7-decisions), [#884](https://github.com/kebag-logic/milan-fpga/issues/884)).
The clock and the times of the frames stay in the fabric.
The gPTP port is all that the two sides then say to each other.
This page is its draft: nothing of it is built, and no number here is measured.
The software's host can be the small processor in the fabric or a processor beside it, such as the ARM of a Zynq: the port is the same.

## Contents

- **[What the port is](#what-the-port-is)** -- The picture, and who does what.
- **[The records and the words](#the-records-and-the-words)** -- Every bit that crosses.
- **[Who fills which field](#who-fills-which-field)** -- Each message and its time.
- **[Three rules](#three-rules)** -- What must never happen.
- **[Size](#size)** -- 16 K of the window, and why.
- **[Left out, and open](#left-out-and-open)** -- And what settles the rest.

## What the port is

The port takes the four places that the engine has today: the tap of received frames, the first place in the transmit path, the clock's rate and step, and the state that the rest of the device reads.

```mermaid
flowchart LR
  SW["gPTP software: best master, Announce, Sync, Follow_Up, Pdelay requests, servo"]
  subgraph PORT["gPTP port"]
    direction TB
    IN["in ring: frames with their time, times of sent frames"]
    OUT["out ring: frames to send"]
    CLK["clock words: rate, step, now"]
    ST["state words"]
  end
  subgraph FAB["Fabric"]
    direction TB
    TSU["stamp unit"]
    RESP["Pdelay responder"]
    PHC["clock"]
    USE["readers of the state: ADP, AECP, the tu bit"]
  end
  MAC["MAC"]
  MAC --> TSU --> IN --> SW
  TSU --> RESP --> MAC
  SW --> OUT --> MAC
  SW --> CLK --> PHC --> TSU
  SW --> ST --> USE
```

The [stamp unit](../../hdl/ieee8021as/gptp_tsu/doc/KL_gptp_tsu.md) gives each frame its time, to ±11.2 ns at 1 Gbit/s. The software keeps the [five rules](../../hdl/ieee8021as/gptp_tsu/doc/KL_gptp_tsu.md#what-the-firmware-must-do) of that page as they stand.
The responder answers a neighbour's Pdelay_Req in the fabric, because that answer has a time limit that software under load cannot promise.

## The records and the words

The port is one block of its own in the [host window](../reference/CHI_CONTRACT.md), the same on every host, with rings and byte order as in the [mailbox](../reference/MAILBOX_CONTRACT.md#records). Each network port has one ring in each direction.
#884 first planned channels of the mailbox. A block of its own lets a host give gPTP to a program of its own with its own interrupt line, and the window's `SW_GPTP` bit says that the block is there.
An in record is three header words and then ceil(`LEN`/4) words of payload. An out record has one header word. A frame travels Ethernet header first, without FCS or padding. Bits not named are 0.
Once built, the two tables become a generated contract like the mailbox's.

| Ring | Word | Bits | Field | Meaning |
|---|---|---|---|---|
| in | 0 | `[31:28]` | `KIND` | 1: a received frame. 2: the time of a sent frame |
| in | 0 | `[27:24]` | `GEN` | the low four bits of `LINK`'s `GEN` at the instant of the time. A time or a frame of an earlier link is thrown away: [#1347](https://github.com/kebag-logic/milan-fpga/issues/1347) shows what happens without it |
| in | 0 | `[23:16]` | `STEP` | `STEPS` of the clock at the instant of the time. Two times with different `STEP` are never subtracted: the stamp unit's fifth rule |
| in | 0 | `[15]` | `OK` | 0: the time is not certain and must not be used |
| in | 0 | `[14]` | `MISSED` | at least one record before this one was lost |
| in | 0 | `[11:0]` | `LEN` | bytes of payload |
| in | 1, 2 | `[31:0]` | `TIME` | the clock when the frame passed the wire, in ns, low word first |
| in | 3 on | | | `KIND` 1: the frame. `KIND` 2: one word, messageType in `[19:16]` and sequenceId in `[15:0]` of the sent frame |
| out | 0 | `[31:28]`, `[11:0]` | `KIND`, `LEN` | `KIND` 3: a frame to send, of `LEN` bytes, in the words that follow |

The in ring gets every gPTP frame (EtherType `0x88F7`) that the MAC accepted, except Pdelay_Req. A sent Sync or Pdelay_Req gets one record of `KIND` 2.
The fabric refuses an out record that is no gPTP frame, is longer than 586 bytes, or is a Pdelay_Resp or Pdelay_Resp_Follow_Up. A full in ring drops the new record. Both are counted.

| Offset | Word | Access | Meaning |
|---|---|---|---|
| `0x000`, `0x004` | `ID`, `SHAPE` | ro | the version, `MAJOR` `[15:8]` and `MINOR` `[7:0]`; `PORTS` `[3:0]` and `RING_LOG2` `[7:4]`, 9 for 512 words |
| `0x008`, `0x00C` | `IRQ_ENABLE`, `IRQ_STATUS` | rw | `IN` `[1:0]`: the in ring of port p is not empty. `LINK` `[9:8]`: `LINK` of port p changed, write 1 to clear |
| `0x010` | `TICK` | ro | what the clock adds in each of its periods, Q8.24 ns: 20 ns at 50 MHz |
| `0x014` | `RATE` | rw | signed Q8.24 ns, added to `TICK`. It holds until it is written again |
| `0x018`, `0x01C` | `STEP_LO`, `STEP_HI` | rw | signed 64-bit ns. The write of the high word adds it to the clock once |
| `0x020` | `STEPS` | ro | count of all sets and steps of the clock, modulo 256, whoever made them |
| `0x024`, `0x028` | `NOW_LO`, `NOW_HI` | ro | a read of the low word takes the time. Good to a few clock periods only |
| `0x040` to `0x094` | state | rw | what the device reads from the engine today, in its widths: grandmaster and parent (64 bits each), flags (a grandmaster is known, we are it, asCapable, synchronised), link delay and offset (32 each), the path (a count and 7 clocks) |
| `0x098` | `COMMIT` | wo | the fabric takes all state words at once. After half a second without a commit the flags read 0 |
| `0x100 + 0x20 p` | `LINK` | ro | `UP` `[0]`; `SPEED` `[1]`, 1 for 100 Mbit/s; `GEN` `[15:8]`, the count of changes |
| `+0x04` to `+0x10` | `IN_HEAD`, `IN_TAIL`, `OUT_HEAD`, `OUT_TAIL` | ro, rw, rw, ro | the ring pointers, in words, as a mailbox channel has them |
| `+0x14` | `DROPS` | ro | `IN` `[15:0]`, `OUT` `[31:16]`: lost in records, refused out records |

`RATE` is the word that the engine writes today: one step is 2^-24 ns in 20 ns, 3 ppb, or 0.4 ns over a Sync interval of 125 ms.

## Who fills which field

| Message | Built by | correctionField | Time field | Rate ratio |
|---|---|---|---|---|
| Sync | software | 0 | originTimestamp 0: the time follows in Follow_Up | none |
| Follow_Up | software | 0 | preciseOriginTimestamp: `TIME` of the record of its Sync | 0, a ratio of 1: we send Sync only as grandmaster |
| Pdelay_Req | software | 0 | 0 | none |
| Pdelay_Resp | responder | 0 | requestReceiptTimestamp: the time of the Pdelay_Req | none |
| Pdelay_Resp_Follow_Up | responder | 0 | responseOriginTimestamp: the time of its Pdelay_Resp | none |
| Announce, Signaling | software | 0 | none | none |

The table holds for one network port. There every correctionField is 0: a time has no fraction of a nanosecond.
With two network ports in one gPTP domain it changes for Follow_Up: the master port passes the grandmaster's time on (IEEE 802.1AS-2011 10.2.11, 11.2.14.2.3), so the software copies preciseOriginTimestamp and fills correctionField and the rate ratio from the received Follow_Up, the link delay and the `TIME` of the two Syncs. The port does not change.
The fabric reads no field of a received frame. The frame passes whole, so the software reads the correctionField and the rate ratio that a bridge wrote.

Six times decide the quality. A bench reads each from outside and compares it with the clock at the instant that it names:
Sync in and Pdelay_Resp in from their records of `KIND` 1, Sync out and Pdelay_Req out from their records of `KIND` 2, Pdelay_Req in and Pdelay_Resp out from the responder's two frames on the wire.
In the engine, Sync in, Pdelay_Resp in and our own Pdelay_Req out stay inside.

## Three rules

1. **One sender.** An image has the port or the engine, never both: with the port, `GPTP_PLANE_EN_P` is 0, and `RATE` and `STEP` take the engine's place at the clock.
2. **One clock, one writer.** Two network ports still have one clock. One best master choice covers both, and only the servo of the slave port writes `RATE` and `STEP`. The port does not check this.
3. **The responder apart.** A neighbour's Pdelay_Req never reaches the software. The responder's two frames go to the MAC before the out ring's, and the time of its Pdelay_Resp makes no record. If `STEPS` changed between its two times, it sends no Pdelay_Resp_Follow_Up ([#1337](https://github.com/kebag-logic/milan-fpga/issues/1337)).

## Size

The block is **16 K bytes** of the window, at `0x124000`: 4 K of words, 4 K of rings for each of two network ports, and 4 K free, because a block of the window is a power of two.
The rings of one port are 512 words in and 512 words out, together one block RAM of 36 kbit.

The in ring holds what arrives in half a second. A program that sleeps longer has broken gPTP anyway: its neighbours give a grandmaster up after three Sync intervals, 375 ms.
In half a second come 4 Sync (58 bytes, 18 words each), 4 Follow_Up (90 bytes, 26 words), one Announce with the longest path that flexPTP keeps, 63 clocks (14 + 64 + 4 + 8 × 63 = 586 bytes, 150 words), a Pdelay_Resp and its Follow_Up (68 bytes, 20 words each) and one record of `KIND` 2 (4 words): 72 + 104 + 150 + 40 + 4 = 370 words. The next power of two is 512.

## Left out, and open

Left out, because the port works without them:

- **A set to an absolute time.** A step by the difference to `NOW` does it.
- **A ring for the times of sent frames, and a link record.** The times travel in the in ring, and `GEN` in each record tells a change of the link. The stamp unit's third rule stays, but it no longer hangs on 10 ms alone.
- **A copy of the responder's exchanges.** Its times are on the wire.
- **A rate limit, a tick, the station's address.** A full ring drops and counts. The software has time base and address from its host.

| Open | What settles it |
|---|---|
| Does software reach the engine's figures? | the comparison of #884 against a modelled peer, with a correctionField and a rate ratio that are not 0 and all six times compared |
| The 10 ms after which the software closes a sent frame | the stamp unit's page: checked with the way from the ring to the MAC |
| Half a second is a draft until a host is measured | a long run on each host under full load with `DROPS` at 0 |
| Two ports: flexPTP runs one port today | a design before the first image with two ports |
| The responder is a draft outside the tree, without the step rule. The stamp unit is in no product, and its bench has gaps ([#1342](https://github.com/kebag-logic/milan-fpga/issues/1342)) | their own pull requests, before the port is built |
| Does the software keep its rate when the grandmaster is lost? The port holds `RATE` | a run of the comparison ([#1352](https://github.com/kebag-logic/milan-fpga/issues/1352)) |
