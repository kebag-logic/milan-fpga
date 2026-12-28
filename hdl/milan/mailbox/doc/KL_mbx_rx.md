<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# `KL_mbx_rx`: the receive side of the mailbox

**Level:** HDL or firmware developer. You should know what a channel and a ring are ([the mailbox](../../../../docs/design/MAILBOX_SPLIT.md), "Rings, records and events").

[`KL_mbx_rx`](../KL_mbx_rx.sv) takes frames from the MAC side, one byte a cycle, and writes those that are for this device into receive rings.
[`KL_mbx`](../KL_mbx.sv) instantiates it. The control firmware reads the rings.

Which frame passes, and what is counted, is in the design page: [the ingress filter](../../../../docs/design/MAILBOX_SPLIT.md#the-ingress-filter) and [the held frame](../../../../docs/design/MAILBOX_SPLIT.md#the-held-frame).
This page shows how the module does it.

## Contents

- **[How it works](#how-it-works)** -- One frame, from its first byte to the ring.
- **[The bound-talker tables](#the-bound-talker-tables)** -- Why an identity is stored twice.
- **[How to modify](#how-to-modify)** -- A channel, a rule, a new kind of test.
- **[Impact and check](#impact-and-check)** -- Who depends on the module, and the commands to run.

## How it works

| Step | State | What happens |
|---|---|---|
| 1 | `RECV_S` | Bytes become words, and the words go into a queue of four. Each term compares its field as the bytes pass. |
| 2 | `RECV_S` | Byte 15 decides the channel, or the last byte if the frame ends earlier. From then on the queue empties into the ring, behind the write head. |
| 3 | `FIN_S` | The last byte is in. The module takes no more bytes until the queue is empty, and then takes the verdict. |
| 4 | `VRD_S` | The verdict acts. The frame is dropped, with a count or without, or it goes on to its header. |
| 5 | `HDR0_S`, `HDR1_S` | The two header words are written. The record is committed, or held until its channel has a token. |

**Words are written before the verdict.** The module has no buffer for a whole frame, so the words go into the ring as they come.
It writes only into space that the core has released. A frame that is dropped later leaves words in the ring, but the head does not move, so nobody reads them.
If one word finds no space, the whole frame is dropped (`RX_DROP`), also when the core frees space before the last byte.

**Two heads.** The core sees `rx_head_words_o`. The module writes from `write_head_r`, which is ahead of it by the held record, if there is one.
So the next frame lands behind the held one.

**The core never reads a part of a record.** The write port has a register, so the last header word is in the ring two cycles after `HDR1_S`. The head that the core sees goes through two registers as well.

## The bound-talker tables

The firmware writes the identity of a talker as two words. The frame brings it as eight bytes, one a cycle. To compare each byte with all entries at once, each entry needs its bytes in that order.

So an identity is stored twice: in a memory, as the host wrote it and reads it back, and in one shift register for each entry.
A copier moves it from the memory to the shift register, one byte a cycle. The memory has one read port, and the host goes first.

An entry takes part in the compare only if it is enabled and its copy is complete, in every cycle from the first identity byte to the verdict.
So a frame never matches an identity that is only half written.

## How to modify

The limits, addresses and rules of the channels are not in this file. They come from the contract, [`sw/mailbox/mailbox.yaml`](../../../../sw/mailbox/mailbox.yaml), through `KL_mbx_pkg.sv`.

- **A channel, a tuple, a term, a rate:** change the contract and run `python3 sw/mailbox/gen_mailbox.py`. This file stays as it is.
- **A new kind of test:** add it to the contract, then an arm in the block `verdict`. The same rule is in the host model, `sw/firmware/ctrl/host/mbx_model.c`; the bench runs its common checks on both.
- **A second field for `eq_bound`:** not possible without a second compare. The generator and the module both refuse it.

## Impact and check

The firmware depends on the counters, on the record and on the order of the records. The budget bench reads four inner signals by name (`tb/verilator/ctrl_service_budget/observe.vlt`).

```
make -C tb/verilator/mbx                 # both bus adapters, the firmware, two interfaces, a planted defect for each block
make -C tb/verilator/mbx mutants         # all planted defects
python3 -B tb/verilator/ctrl_service_budget/run.py --point 1x1   # from a frame to its answer; options: the README there
```
