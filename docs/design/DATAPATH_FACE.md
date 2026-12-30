<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# The datapath's face: its options and its ports

**Level:** HDL or SoC developer. You should know what an AXI stream, a Stream Input and gPTP are.

[`milan_datapath`](../../hdl/milan/milan_datapath.sv) is the one module that the SoC builds from this repository's hardware.
Its parameters choose what the hardware contains, and its ports connect the MAC, the memory, the audio pins and the CPU.
Each has a short text in the module. This page holds what does not fit there.

## Contents

- **[How it works](#how-it-works)** -- Who sets the options, and where a wrong set is caught.
- **[Blocks that can be left out](#blocks-that-can-be-left-out)** -- What the device does without each one, and what its registers then say.
- **[The audio inputs](#the-audio-inputs)** -- The four shapes, and why some sets of numbers are refused.
- **[The three memory ports](#the-three-memory-ports)** -- Their common contract, and what happens without a memory.
- **[Latency of the board](#latency-of-the-board)** -- Why only the hardware corrects time stamps.
- **[The MAC](#the-mac)** -- The two waits that depend on what the MAC tells.
- **[Hardware or firmware](#hardware-or-firmware)** -- What changes when the firmware runs the control protocols.
- **[How to modify](#how-to-modify)** -- A new option, a new port.
- **[Impact and check](#impact-and-check)** -- Who reads this face, and the commands to run.

## How it works

The builder reads the end station's configuration and works out every parameter. `sw/litex/milan_soc.py` hands them over and connects the ports.
Nobody sets a parameter by hand.

A set can still contradict itself, for example when the entity advertises eight channels and the audio input has two.
The module therefore checks the sets itself and refuses the build.
A wrong number would otherwise show only on the wire: a listener would accept the stream and discard every frame.

## Blocks that can be left out

Each option is 1, the block is there, unless the configuration says otherwise. `PPS_P` is the exception: it is 0.
0 leaves the block out of the hardware. A register that starts or stops the block cannot bring it back.
The builder refuses a configuration that needs a block and leaves it out. [AREA_BUDGET.md](AREA_BUDGET.md) has the area of each.

| Option | Without the block |
|---|---|
| `MCSERVO_P` | The audio clock runs free. Only right when the media clock is internal. `0x8F8` reads 0. |
| `LTAP_P` | `0x874` to `0x8B0` read 0. `0x870` still shows its enable bit, so 2 after a reset. No stream changes. |
| `MAAP_P` | No multicast address is ever claimed, and talkers use the one in `AAF_DMAC`. Setting `MAAP_CTRL.en` would hold every talker back for ever, because it waits for a claim. Every supported configuration has the block. |
| `I2SPB_P` | The four DAC pins stay low, and `0x6D8`, `0x6E0` and `0x6F0` read 0. The listener's lock does not depend on it. |
| `RXFILT_P` | Every received frame passes, as with the filter in promiscuous mode. The `TCAM_*` registers have no effect. |
| `LPF_P` | The DAC gets the samples unfiltered, as with `LPF_CTRL[0]` = 0. |
| `DPROBES_P` | `0x8B4` to `0x8D0` read 0. |
| `PPS_P` | `pps_o` stays low, whatever `PTP_PPS_CTRL` says. |

A 0 in the register of a missing block is not a measurement.

## The audio inputs

| `AUDIO_IF_SLOTS_P` | `AUDIO_IF_MASTER_P` | `AUDIO_IF_I2S_PAIR_P` | Input |
|---|---|---|---|
| 0 | 0 | 0 | one I2S pair, the FPGA drives the clocks |
| 8, 16, 32 | 1 | 0 | a TDM bus, the FPGA drives the clocks from `clk_tdm_i` |
| 8, 16 | 1 | 1 | both: the I2S pair is pair 0, the TDM pairs follow. With 32 slots there is no number left for it |
| 8, 16, 32 | 0 | 0 | a TDM bus, the codec drives the clocks |

- **The FPGA's TDM clock must divide exactly.** The bit clock is slots times bits of a slot times sample rate, and `clk_tdm_i` an even multiple of it. A bus at a nearly right rate would look correct and slip samples.
- **`clk_tdm_i` is a clock of its own.** TDM32 at 48 kHz needs 98.304 MHz. Raising `clk_audio_i` instead would change the DAC, the I2S input and the clock measurement with it.
- **Both sets of TDM clock pins exist in every build**, because a port cannot change its direction. The SoC connects the FPGA's set. It ties the codec's clocks to 0 today, so no sound comes in from a bus that the codec drives.
- **Playing has its own number of slots.** A board may have its connector wired in one direction only. When the codec drives the bus, the serialiser treats the bus frame as its own, so it plays all slots or none.

## The three memory ports

| Port | Used for | Access |
|---|---|---|
| `*_desc_mem_*` | the entity's descriptors | read |
| `*_resp_mem_*` | the AECP response being built | read and write |
| `*_nvm_mem_*` | the records of the saved state | read and write |

They share one contract:

- **Reads.** One burst at a time. The beats come in order, the last one with `rsp_last`. A beat holds eight octets, the lowest address in bits [63:56].
- **A beat waits until it is taken.** Only the descriptor port takes every beat at once.
- **Writes.** One beat at a time, at an address that is a multiple of 8. The strobe chooses the octets, and the others must keep their values.
- **`wr_done`** pulses once when the write is made, after the cycle of `wr_ready`. In that cycle itself the response port does not see it. The next write waits for the pulse, and a later read must see the data.

The ports are separate because each has one transfer under way at most. The SoC's memory system decides between them.

**The response is in the memory to save area.** As flip-flops it did not fit into the smaller FPGA.
**The two base addresses are parameters**, not registers, so software cannot set them wrong. The SoC reserves both regions.
An overlap of the response region would corrupt whatever lies there, without a sign.

With `CTRL_SPLIT_P` = 1 the datapath uses none of the three.

Without a memory, tie the ready inputs to 0. Nothing hangs, but with `CTRL_SPLIT_P` = 0 the entity is of little use:

- no descriptor can be read;
- every AECP response is lost, and the engine answers ENTITY_MISBEHAVING;
- the saved state waits for ever, which only matters when the firmware has set up an image.

A memory that is there but was never filled looks different: READ_DESCRIPTOR answers BAD_ARGUMENTS for everything. That is the sign that software did not load the descriptors.

## Latency of the board

A time stamp is taken inside the FPGA, not at the connector. The difference is a property of the board.
The configuration states it, and only the gPTP plane applies it (#358).
The registers `PTP_INGRESS_LAT` and `PTP_EGRESS_LAT` still exist but do nothing, so no correction is made twice. `0x7F0` shows the values in use.

## The MAC

Two waits rest on what the MAC tells this module:

- **Order of frames.** `MAC_GATE_P` lets a gPTP or control frame start only when the last gPTP or control frame has left the MAC (#1118). Stream frames do not count. It needs `i_ethtxend_tgl`. A MAC without that signal needs `MAC_GATE_P` = 0.
- **Before a restart.** An AECP REBOOT first waits for the saved state and for the last frame, each only for a limited time. Then it holds the PHY in reset. `REBOOT_MAC_TX_OCTETS_P` and `REBOOT_MAC_MIN_MBPS_P` set the limit for the frame. [REBOOT_RESET.md](REBOOT_RESET.md) has the whole order.

## Hardware or firmware

With `CTRL_SPLIT_P` = 0 the protocol processor runs ADP, AECP, ACMP and SRP, and `KL_maap` runs MAAP. There is no older engine to fall back to.
With `CTRL_SPLIT_P` = 1 none of them is built. The firmware runs all five and speaks to the datapath over the `i_ctl_*` and `o_ctl_*` ports: two byte streams for the frames, and eleven structs of [`KL_mbx_pkg`](../../hdl/milan/mailbox/KL_mbx_pkg.sv).
[MAILBOX_SPLIT.md](MAILBOX_SPLIT.md) explains the mailbox between them.

## How to modify

- **A new option** needs a parameter with its text here, a line in the builder's option map, a guard for sets that cannot work, and for a block a row in the table above and in [AREA_BUDGET.md](AREA_BUDGET.md). The default must be the hardware that is built today.
- **A new port** needs a `//!` text, a connection in `sw/litex/milan_soc.py` and in the benches that build this module, and a value for boards that have no use for it.

## Impact and check

The SoC, the builder, the benches under `tb/verilator/milan_dp` and the register generators read this face.

```sh
python3 scripts/lint_rtl.py --check       # the module with its options
python3 scripts/check_port_contracts.py   # a text on every new port
make -C tb/verilator/milan_dp             # the datapath, option by option
```
