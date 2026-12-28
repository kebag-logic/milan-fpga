<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# reboot_ctrl -- the end-station reset on an AECP REBOOT

`make` - exit 0 = PASS. It builds and runs the harness on three legs, **451 checks on the default leg, 46 on the
1 Gb/s leg and 46 on the path leg, zero failures**, then `mutants.py`'s golden runs and **40 planted mutants, each caught by its own named
check**. The suite carries no `-Wno-*`, so any Verilator warning stops the build.

**What this suite owns.** [`KL_reboot_ctrl`](../../../hdl/milan/KL_reboot_ctrl.sv) as a module (issue #787): the
saved-state drain, the egress wait for every frame given to the MAC, the PHY hold and the IPROG words on the ICAPE2
port, graded against the values [`docs/design/REBOOT_RESET.md`](../../../docs/design/REBOOT_RESET.md) documents. The
path from an AECP REBOOT on the wire, through the processor and `KL_pp_shadow`, to a MAC's wire-side output and the
same outputs at `milan_datapath`'s ports is [`pp_shadow`](../pp_shadow/README.md)'s section `[RB]`.

## Contents

- **[What it drives](#what-it-drives)** -- The module at its shipping waits and three statements, with only the millisecond compressed
- **[What it grades](#what-it-grades)** -- The twenty-four scenarios and the documented values each is held to
- **[The planted mutants](#the-planted-mutants)** -- 38 defects, the request ignored first, each with the check it must break

## What it drives

The module is built at its **shipping** waits, 10,000 ms of drain, 3,500 ms of PHY hold and 12,000 ms of it at most. The harness drives
`ms_tick_i` itself, one pulse every 8 clocks at a phase each scenario chooses, so a millisecond is 8 clocks and the
bounds are counted in ticks. The harness is also the datapath and the MAC around the module: as the datapath it hands
the MAC frames at the MAC port, and as the MAC it flips `mac_txend_tgl_i` when a frame it was given reaches its PHY
and raises `mac_flush_i` for a link-guard episode. As the control frame FIFO ahead of the port (#1115) it raises
`path_busy_i` while it holds a frame.

Each leg is built at one MAC statement, and the Makefile passes the egress bound that statement derives as an
independent literal, `EGRESS_MS`:

| Leg | Statement | Egress bound | Scenarios |
|---|---|---|---|
| default (`make run`) | the module's default, 32,768 octets at 10 Mb/s | 27 ms rounded up, plus the quiet millisecond: 28 ms | all |
| 1 Gb/s (`make run-1g`) | 11,656 octets at 1,000 Mb/s, the AX7101 `MilanMAC`'s statement when the leg was written | 1 ms rounded up, plus the quiet millisecond: 2 ms | U14 and U17 (`--egress-only`) |
| path (`make run-path`) | the default, and 25,344 octets the path ahead of the port can owe: 3,840 octets of bytes and gaps (`PATH_TX_OCTETS_P`) and 256 frames (`PATH_FRAMES_P`) of 84 octets each, the datapath's default | 47 ms rounded up, plus the quiet millisecond: 48 ms | U14 and U17 (`--egress-only`) |

The other expected values are literals in `sim_main.cpp`, never read from the RTL: the waits, the stated bounds and
the eight IPROG configuration words (dummy, sync, NOOP, write WBSTAR, 0, write CMD, IPROG, NOOP), bit-reversed per
byte by the harness's own function before they are compared with the ICAPE2 bus.

## What it grades

| Scenario | Graded |
|---|---|
| U0 | no request: no PHY hold, CSIB high and the dummy word for longer than every wait, while the saved-state status, the toggle and the flush move |
| U1 | no live writer, with dirty and pending work left behind, nothing in the MAC: no hold two clocks after the request, the hold more than one tick and at most two ticks and two clocks after it, then more than 3,500 ms and at most one tick more, exactly eight clocks of CSIB low carrying the words, the hold up throughout and after, and the words again after another hold |
| U2 | a durable state: the same, and the IPROG word inside the stated durable bound |
| U3, U4 | dirty and pending work with a live writer: no hold while it lasts, the hold within two ticks of the clock the work is durable |
| U5 | a writer that never commits: the hold more than 10,000 ms and two ticks after the request, and at most one tick more |
| U6 | the writer lost during the drain: the hold within two ticks of that clock |
| U7 | a one-clock request still resets |
| U8 | status moves after the drain end change nothing |
| U9, U10 | a reset during the hold, and in the middle of the words: back to idle at once, no word afterwards |
| U11 | two other tick phases keep the waits and the durable bound inside theirs |
| U12 | three frames in the MAC at the request: no hold while any is left, then more than one tick and at most two ticks and the crossing after the last one's end; a frame taken on the clock another one's end lands is still counted |
| U13 | a frame half taken when the wait starts, held back in its middle across ticks: no hold while it is taken, the hold after its end |
| U14 | a MAC that never finishes: the hold after more than the derived egress bound and at most one tick more, inside the stated durable bound |
| U15 | a flush in the wait clears what the MAC held: the hold on the quiet tick, not at the bound |
| U16 | two ends with nothing counted do not wrap the count: a frame taken after them is still waited for |
| U17 | a writer that never commits nor ends its use of the flash and a MAC that never finishes, at two tick phases: the IPROG word inside `REBOOT_DRAIN_MS_P` + the egress bound + the hold's 12,000 ms + 3 ms + 8 clocks |
| U18 | a frame that comes and goes between two ticks restarts the quiet millisecond: no hold at the next tick, the hold more than one tick after that frame's end |
| U19 | a frame stored ahead of the port when the wait starts, nothing taken at the port: no hold for 20 ms while it is held, none while it is in the MAC, the hold more than one tick and at most two ticks and the crossing after its end |
| U20 | the writer still needs the flash and is done before 3,500 ms of the hold: the hold is at most one tick longer than that |
| U21 | it is done 7,000 ms into the hold, at each of the eight distances from a tick: no word before that, the words on the next tick |
| U22 | it is never done: the hold more than 12,000 ms and at most one tick more, and the hold after the words the same |
| U23 | it needs the flash in the hold after the words: no word for 5,000 ms, the words on the next tick once it is done |
| U24 | it is done 1,000 ms into the hold and needs the flash again from 2,000 to 6,000 ms: no word before that, the words on the next tick |
| U25 | a live writer whose commit outlasts the drain's deadline: no word for 5,000 ms of the hold, the words on the next tick once it is done |

## The planted mutants

`mutants.py` plants each defect in a private copy of the module, builds the default leg against it through this
directory's `Makefile` (`CTRL_SRC`, `MDIR`, `PATH_MDIR`) and requires the run to fail on the named check. The two
path controls need the path leg's statement and build it instead; the golden runs build both legs. A copy that does not build
is not caught by a check, so it fails the driver. Mutant logs stay in the private directory.

| Mutant | Named check |
|---|---|
| `request-ignored` | U1 no writer, nothing in the MAC: from the request the PHY hold rises more than one tick later |
| `drain-ignores-dirty` | U3 dirty work with a live writer: no PHY hold and no IPROG for 4,000 ms |
| `drain-ignores-pend` | U4 pending work with a live writer: no PHY hold for 1,500 ms |
| `drain-ignores-a-lost-writer` | U6 the writer is lost: from that clock ...and at most two ticks and the crossing later |
| `no-drain-deadline` | U5 ...and at most one tick more |
| `drain-deadline-a-tick-early` | U5 a writer that never commits: the PHY hold more than 10,000 ms and two ticks after the request |
| `hold-skipped`, `hold-a-tick-short` | U1 the hold is longer than 3,500 ms |
| `hold-a-tick-long` | U1 the hold is at most one tick longer than 3,500 ms |
| `hold-ignores-the-writer` | U21 clock 0 the writer needs the flash for 7,000 ms: no IPROG word |
| `hold-asks-the-writer-once` | U21 clock 0 it is done: the words start on the next tick |
| `hold-waits-without-a-limit` | U22 the first hold: CSIB falls for the IPROG words |
| `hold-limit-a-tick-short` | U22 the first hold: longer than 12,000 ms |
| `hold-limit-a-tick-long` | U22 the first hold: ...and at most one tick more |
| `bits-not-reversed`, `wbstar-write-dropped`, `desync-for-iprog` | U1 eight consecutive clocks carry dummy, sync, NOOP, WBSTAR, 0, CMD, IPROG, NOOP, bits reversed per byte |
| `words-repeat-without-a-hold` | U1 CSIB is high again after the eighth word |
| `phy-hold-released-for-iprog` | U1 the PHY hold stays up through the IPROG words |
| `request-not-latched` | U7 a one-clock request: the PHY hold still rises |
| `hold-survives-reset` | U9 a reset during the hold: back to idle, and no IPROG afterwards |
| `hold-on-the-request-alone` (the PHY hold on the request, the shape silicon ran), `egress-ignores-the-mac-fifo`, `frames-taken-not-counted` | U12 frames in the MAC at the request: no PHY hold 20 ms later with three frames still in the MAC |
| `egress-without-a-bound` | U14 a MAC that never finishes: the PHY hold still rises |
| `egress-bound-a-tick-short`, `egress-bound-rounded-down` | U14 ...after more than the derived egress bound |
| `egress-bound-a-tick-long` | U14 ...and at most one tick more |
| `egress-without-the-quiet-tick` | U12 the last frame reaches the PHY: from its end the PHY hold rises more than one tick later |
| `egress-ignores-the-frame-at-the-port` | U13 a frame still being taken 3 ms into the wait: no PHY hold |
| `end-read-as-a-level` | U12 two frames still in the MAC: no PHY hold |
| `end-wins-over-a-take` | U12 coincide: the second frame is still in the MAC: no PHY hold |
| `count-wraps-below-zero` | U16 it reaches the PHY: from its end ...and at most two ticks and the crossing later |
| `flush-ignored` | U15 a flush in the wait: from the flush ...and at most two ticks and the crossing later |
| `egress-quiet-sampled-only-at-ticks` | U18 ...no PHY hold at the next tick |
| `egress-ignores-the-path-ahead-of-the-port` | U19 a frame held ahead of the port, none taken at it: no PHY hold 20 ms later |
| `egress-bound-without-the-path`, `path-frames-without-the-envelope` (path leg) | U14 ...after more than the derived egress bound |

```sh
make -C tb/verilator/reboot_ctrl
python3 tb/verilator/reboot_ctrl/mutants.py --list
```
