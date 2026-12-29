<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# `KL_mbx_dma`: the record mover

**Level:** HDL or firmware developer. You should know what a ring is ([the mailbox](../../../../docs/design/MAILBOX_SPLIT.md), "Rings, records and events") and what an AXI4 burst is.

[`KL_mbx_dma`](../KL_mbx_dma.sv) copies the payload of one record between a mailbox ring and the CPU's memory. Without it, the CPU moves each word itself over a slow bus.
[`KL_chi_core`](../../chi/KL_chi_core.sv) instantiates it in front of [`KL_mbx`](../KL_mbx.sv) when its parameter `DMA_P` is set. What it gains is in [the measurements](../../../../docs/design/SPLIT_CONTROL_MEMORY.md#the-record-mover).

## Contents

- **[How it works](#how-it-works)** -- A transfer in each direction, step by step.
- **[The CPU's own accesses](#the-cpus-own-accesses)** -- What happens to them during a transfer.
- **[Errors](#errors)** -- What sets the error flag, and what is done by then.
- **[How to modify](#how-to-modify)** -- The burst, the length, the ring's address.
- **[Impact and check](#impact-and-check)** -- Who depends on the module, and the commands to run.

## How it works

A transfer is cut into chunks. A chunk is one AXI burst, of 1 to 16 words, and ends at the latest at the next 64-byte line of the memory.

| Direction | For each chunk |
|---|---|
| receive: ring to memory | `FILL_S` reads the chunk's words from the ring into a buffer. `AW_S`, `W_S` and `B_S` write the buffer to memory and wait for the response. |
| transmit: memory to ring | `AR_S` asks for the chunk. `R_S` writes each word to the ring as it arrives, so this direction needs no buffer. |

**Only the payload moves.** On transmit, the driver writes the two header words, starts the transfer, and commits the record with `TX_HEAD` after it. On receive, it reads the two header words, starts the transfer, and releases the record with `RX_TAIL` after it.

**A length that is not a whole number of words** matters for the last word only. In the ring, the bytes past the length are written as 0. In memory they are not touched, because the last beat has no strobe for them.

**A word to or from the ring takes two cycles:** the request, and the answer of `KL_mbx`.

## The CPU's own accesses

The mover sits between the CPU and `KL_mbx`. When no transfer runs, a request of the CPU passes in the same cycle.

During a transfer, the request is kept and made when the transfer ends. The CPU waits that long. One place is enough, because the bus adapter has one request at a time.
A request that is already with `KL_mbx` when a transfer starts gets its answer first.

## Errors

| What | The error flag | The data |
|---|---|---|
| a start with a memory address that is not on a word | set | nothing moves |
| a start while a transfer runs | set | the transfer that runs goes on, to its end |
| an error response in a receive transfer | set | the transfer ends after this chunk |
| an error response in a transmit transfer | set | the ring gets no word from the bad one on; the transfer ends after this chunk |

The flag stays until the next accepted start. A start with length 0 is accepted: it clears the flag and moves nothing.
There is no timeout. The DMA port belongs to the CPU's own interconnect, which answers every request.

## How to modify

- **A longer burst:** `BEATS_C`, the widths of `chunk_r` and `count_r`, and the line in `chunk_of` belong together.
- **The ring's address:** `ring_addr_r` moves with `index_r` and must stay a register. `KL_mbx` decodes it for each of its write enables, and that path is tight (#927).
- **Another operand:** the control registers are in [`KL_chi_core`](../../chi/KL_chi_core.sv) and in the SoC (`CTRL_MBX_DMA_REGISTERS` in `sw/litex/milan_soc.py`). The driver is `sw/firmware/ctrl/plat/mbx_dma.h`.

## Impact and check

The driver depends on the four rows above and on `busy_o`. The budget bench watches the host port, so a request's fields must stay until its answer.

```
make -C tb/verilator/mbx run-dma         # the mover alone, against a word loop, with a memory that stalls and fails
make -C tb/verilator/mbx dma-mutants     # its planted defects
```
