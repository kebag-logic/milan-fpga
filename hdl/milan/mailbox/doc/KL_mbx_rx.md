<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# `KL_mbx_rx`: the receive side of the mailbox

**Level:** HDL or firmware developer. You should know what a channel and a ring are ([the mailbox](../../../../docs/design/MAILBOX_SPLIT.md), "Rings, records and events").

[`KL_mbx_rx`](../KL_mbx_rx.sv) takes frames from the MAC side, at most one byte a cycle, and writes those that are for this device into receive rings.
[`KL_mbx`](../KL_mbx.sv) instantiates it. The control firmware reads the rings.

Which frame passes, and what is counted, is in the design page: [the ingress filter](../../../../docs/design/MAILBOX_SPLIT.md#the-ingress-filter) and [the held frame](../../../../docs/design/MAILBOX_SPLIT.md#the-held-frame).
This page shows how the module does it.

## Contents

- **[How it works](#how-it-works)** -- One frame, from its first byte to the ring.
- **[The room in the ring](#the-room-in-the-ring)** -- What may change it while a frame comes in.
- **[The bound-talker tables](#the-bound-talker-tables)** -- Why an identity is stored twice.
- **[How to modify](#how-to-modify)** -- A channel, a rule, a new kind of test.
- **[Impact and check](#impact-and-check)** -- Who depends on the module, and the commands to run.

## How it works

| Step | State | What happens |
|---|---|---|
| 1 | `RECV_S` | Bytes become words, and the words go into a queue of four. Each term that tests a field collects it as the bytes pass. |
| 2 | `RECV_S` | Byte 15 decides the channel. It also fills the queue, so the next byte waits two cycles: one until the room in the channel's ring is known, and one until a word has left the queue. A frame that ends with byte 14 is judged with message type 0; a shorter one has no channel and moves no counter. After the decision the queue empties: into the channel's ring, behind the write head, or to nowhere if there is no channel. |
| 3 | `FIN_S` | The last byte is in. The module takes the verdict when the queue is empty. It takes no byte of the next frame before this one is done. |
| 4 | `VRD_S` | The verdict acts. The frame is dropped, with a count or without, or it goes on to its header. |
| 5 | `HDR0_S`, `HDR1_S` | The two header words are written. The record is committed, or held until its channel has a token. |

**Words are written before the verdict.** The module has no buffer for a whole frame, so the words go into the ring as they come.
It writes only into space that the core has released ([the room in the ring](#the-room-in-the-ring)). A frame that is dropped later leaves words in the ring, but the head does not move, so nobody reads them.
If one word finds no space, the whole frame is dropped, also when the core frees space before the last byte. `RX_DROP` counts it only if the channel's rules accept it. A frame that they refuse moves no counter, also when it found no space.

**Two heads.** The core sees `rx_head_words_o`. The module writes from `write_head_r`, which is ahead of it by the held record, if there is one.
So the next frame lands behind the held one:

```
RX_TAIL            rx_head_words_o    write_head_r       write_head_r + 2           RX_TAIL + ring size
|                  |                  |                  |                          |
| records the core | the held record, | two words, free  | the words of this frame, |
| may read         | if there is one  | until the header | then free space          |
```

The addresses grow to the right and wrap at the end of the ring.

**The core never reads a part of a record.** The write port has a register, so the last header word is in the ring two cycles after `HDR1_S`. The head that the core sees goes through two registers as well.

## The room in the ring

A word is written if its number in the frame is below `frame_room_r`. That is the number of free words behind the write head, less the two of the header.
The register is one cycle behind the heads and the tail, so that the subtraction and the decision for a word are not in one cycle. `room_known_r` holds the words back until the register has the room of the frame's own channel.

| What changes | When | What the frame sees | Check |
|---|---|---|---|
| The channel, from one frame to the next | The byte that decides it | The first word waits for the room of the new channel, also when that byte is the last of the frame. | I2, I5 |
| The write head, by the record before | The second header word, at least 15 bytes before the next decision | The room behind that record. | I2, B7 |
| `RX_TAIL`, by the core | In any cycle | A word is judged by the last write asked for up to the later of two limits: two cycles before its own last byte, and one cycle before the byte that decides the channel, plus one cycle for each word in front of it. | I3, for the last word of a frame |
| `RX_TAIL`, after a word found no room | Before the last byte | The frame stays dropped. | I1 |
| `RX_TAIL` past the head: an error of the core | In any cycle | No room, from the same cycle on as any other tail. | H0, B4 |
| `RX_HEAD`, by the commit of the held record | A refill, in any cycle | The same room: the write head was past that record already. Only an `RX_TAIL` inside the held record, an error of the core, leaves no room before the commit and room after it. | B4, B7, with the tail not past the head |
| Another channel's tail or heads | In any cycle | Nothing. | I2 |
| The reset | In any cycle | No frame, and every ring is empty. | I1, B3 |

A later tail is never a danger. The core only releases words, so the room that the module sees is the true one or a smaller one.

## The bound-talker tables

The firmware writes the identity of a talker as two words. The frame brings it as eight bytes, one a cycle. To compare each byte with all entries at once, each entry needs its bytes in that order.

So an identity is stored twice: in a memory, as the host wrote it and reads it back, and in one shift register for each entry.
A copier moves it from the memory to the shift register, one byte a cycle. The memory has one read port, and the host goes first.

`KL_mbx` gives the number of entries for each interface in `BOUND_PER_IF_P`, one for each stream sink of the image. An entry that is not built matches no frame.

An entry takes part in the compare only if it is enabled and its copy is complete, in every cycle from the first identity byte to the verdict.
So a frame never matches an entry that changes while the frame is compared.

**Disable an entry before you change it.** Each write to an enabled entry is copied by itself. Between the two words, the entry holds a mix of the old and the new identity, and a frame can match it.
The driver clears `BOUND_EN`, writes both words and sets it again (`mbx_filter_set_bound_talker` in `sw/firmware/ctrl/mbx/mbx.c`).

## How to modify

The limits, addresses and rules of the channels are not in this file. They come from the contract, [`sw/mailbox/mailbox.yaml`](../../../../sw/mailbox/mailbox.yaml), through `KL_mbx_pkg.sv`.

- **A channel, a tuple, a term, a rate:** change the contract and run `python3 sw/mailbox/gen_mailbox.py --write`, then `python3 sw/mailbox/gen_mailbox.py --check --crosscheck`. This file stays as it is.
- **A new kind of test:** add it to the contract, then an arm in the block `verdict`. A test with a sum, such as the MAAP range test, computes its result one clock ahead in `range_tests`. The same rule is in the host model, `sw/firmware/ctrl/host/mbx_model.c`; the bench runs its common checks on both.
- **A second field for `eq_bound`:** not possible without a second compare. The generator and the module both refuse it.

- **The byte of the message type:** it must stay in the first four words of the frame. The queue is full after byte 15, and it empties only when the channel is known. With a later byte the module would wait for ever, and no check refuses that.

## Impact and check

The firmware depends on the counters, on the record and on the order of the records.

Some tests read this file or its inner signals. Change them with it:

- The budget bench reads four signals by name (`tb/verilator/ctrl_service_budget/observe.vlt`).
- The mailbox bench reads four others by name (`tb/verilator/mbx/tb_mbx_top.sv`).
- `tb/verilator/mbx/mutants.py` quotes code lines of this file to plant its defects. It stops when a quoted line is gone.

```
make -C tb/verilator/mbx                 # both bus adapters, the firmware, two interfaces, a planted defect for each block
make -C tb/verilator/mbx mutants         # all planted defects
python3 -B tb/verilator/ctrl_service_budget/run.py --point 1x1 --build-dir /tmp/budget-1x1   # from a frame to its answer; see the README there
```
