<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# `milan_csr`: the registers

**Level:** HDL or firmware developer. You should know what a register is and how an AXI4-Lite read works.

[`milan_csr`](../milan_csr.sv) is the one block through which software reaches the hardware.
The [register reference](../../../../docs/reference/REGISTER_MAP.md) says what each register does. This page says how the block works inside, and how to change it.

The current version is checked against the [feature status ledger](../../../../docs/reference/MILAN_FEATURE_STATUS.md):

<!-- milan-feature-status:start -->
| Feature ID | Status | Canonical value |
|---|---|---|
| `gateware.current-version` | `implemented` | `0x0003_0060` |
<!-- milan-feature-status:end -->

## Contents

- **[How it works](#how-it-works)** -- One read, one write, and what a reset does.
- **[The window for one stream](#the-window-for-one-stream)** -- Why some of its words need several cycles.
- **[Words without hardware](#words-without-hardware)** -- What stayed when a block went, and why.
- **[A value that is not a measurement](#a-value-that-is-not-a-measurement)** -- Capability bits, tags and the poison word.
- **[The Ethernet guard](#the-ethernet-guard)** -- What it refuses, and what it does not.
- **[Generated files that it includes](#generated-files-that-it-includes)** -- Two files that come from the configuration.
- **[How to modify](#how-to-modify)** -- Adding a register, step by step.
- **[Impact and check](#impact-and-check)** -- Who depends on the block, and the commands to run.

## How it works

**A write** is taken in the cycle in which address and data are valid and both ready signals are 1. The master holds address, data and both valid signals until then.
Every write is a whole word of 32 bits, and every access answers OKAY.

**A read** takes one of three ways. The address decides.

| Kind of word | Answered by | Cycles from the request to the data |
|---|---|---|
| stored setting | a copy in block RAM | 3 |
| live word | the registers and inputs themselves | 3 |
| stream context, some words of the `0x800` window | the RAM of a stream engine | 5 or more |

The copy in block RAM saves area: without it every setting would need its place in one very wide selection.
What is left of that selection ends in a register of its own, `live_mux_q`. The block RAM ends in another, `shadow_qq`.
At most one of the two is not 0, so the last step only has to OR them.

**After a reset** the settings are at their reset values at once, but a block RAM cannot be reset.
`shadow_sweep` therefore copies all reset values into it, and no access is taken for 514 cycles.

**Two events in one cycle.** The order inside `register_write` settles it:

- An interrupt event wins over the write that clears it, so no event is lost.
- The end of a MAC reset wins over a statistics snapshot, so no count from before the reset survives.

**Settings that may arrive late.** A register marked `quasi_static` gets four clocks to reach its readers.
That makes routing easier, and it means that its bits can arrive in different cycles.
Only a value that software writes before the block it sets is started may carry the mark.

## The window for one stream

`STRM_SEL` names a stream, and the words from `0x810` on show it.
Some words of stream 0 are the flat registers of older firmware under a second address, such as talker 0's enable bit and address.

Other words live in the RAM of the stream's engine: `KL_avtp_rx_monitor_ctx` for listeners, `KL_aaf_packetizer` for talkers.
That RAM has one read port, which the engine gives away only when it does not read itself. So the window waits for it.
It also ignores an answer in the first 3 cycles, because that can still belong to the address before.

A listener's binding and the SRP words of the streams above 0 have no source today and read 0.

`STRM_SNAP` collects a stream's state and its counters. Of stream 0 they are all from one cycle.
Of any other listener stream they are read from the RAM one after the other. Of any other talker the RAM gives only the number of frames.

`stream_id` and address are staged: a `STRMW_CTRL` write uses them only if they were staged for the selected stream.
Without that rule a stream could start with the `stream_id` of another one.

## Words without hardware

Registers are never moved or removed, because firmware and test tools use their addresses.
When a block goes, a write to its words reaches nothing. Most of its settings still read back; the others and the status words read 0.
There is one exception: after a commit, `0x7B4` stays busy until the next reset, because nothing answers it.

| Words | What was behind them |
|---|---|
| `0x300`, `0x400` | the 802.1Q queues and the credit-based shaper |
| `0x540`, `0x544` | the correction of timestamps; the gPTP engine has its own, which `0x7F0` shows |
| `0x778`, `0x7DC`, `0x7E0` | software's part in clock validity and path trace |
| `0x7A0` to `0x7D4` | the restore of bindings and settings by software |
| `0x650`, `0x668`, `0x674`, `0x69C`, `0x6A8` to `0x6B0`, `0x6E8`, `0x6F4`, `0x768` to `0x770`, and some bits of `0x694`, `0x6A4` and `0x6B4` | counters and states of the control protocols |

The protocol processor does the work of the last two rows now. Its words start at `0x920`.
In an image with `CTRL_SPLIT_P = 1` the firmware does it: there every access through `PP_SPADDR` and `PP_SPDATA` ends with an error.

In the module, the text of a port says "no reader" or "no source". `milan_datapath` connects the ports.

## A value that is not a measurement

A 0 can mean "nothing happened" or "nobody counted". Software must be able to tell the two apart:

- `STATS_CAP` says which statistics counters have a source. `CHMAP_SNAP[9:8]` and `PTP_PPS_CTRL[16]` say the same for their blocks.
- `CHMAP_SNAP` and `PP_STAT` carry a constant in their top byte. A 0 there means that the register does not exist.
- `0xDEADDEAD` stands where no value can be given and 0 would look like one: the result of a channel-map read that did not happen, and the words that a talker does not have in the window.
- `RST_EPOCH` counts resets. After a reset nobody noticed, the settings read their reset values, and only this count shows why.

## The Ethernet guard

While `ETH_GUARD` is closed, which it is after a reset, a write to `PHY_RESET` does nothing, and a write to `LINK_CTRL` clears bit 1, the manual request for a MAC reset.
The hardware's own link guard is not affected.

It does not protect against everything:

- After the request is cleared, the link guard can keep the reset asserted while the clocks settle.
- `LINK_CTRL[3]`, a test bit, can trigger a reset by simulating the loss of a clock.
- A talker still stops when `AAF_CTRL[0]` is written to 0.

The state also leaves on `o_eth_guard`, for the SoC's own reset of the PHY. The SoC does not use it yet (#797).

## Generated files that it includes

`sw/builder/endstation_builder.py` writes both from the end station's configuration.

| File | Has | Used for |
|---|---|---|
| `gen/lwsrp_csr_defaults.svh` | the reset values of the SRP words, and the priority and rank | `register_write`, `csr_default` |
| `gen/adp_shape_defaults.svh` | the numbers of streams and the capabilities of talker and listener | `ADP_TALK` and `ADP_LIST`. `milan_datapath` includes it too, so the device announces the streams it has |

## How to modify

**A new setting that reads back as written, below `0x800`:**

1. Give it an address (`A_...`) and a register.
2. Add it to `register_write`: the reset value and the write.
3. Add the same reset value to `csr_default`, unless it is 0. The generator refuses a difference.
4. Add it to `is_plain_rw`, so that the block RAM keeps the copy.
5. Give it an `o_...` port with its text, and connect the port in `milan_datapath`. Without that the setting reaches nothing.

**A new status word:** give it an `i_...` port, an address and an arm in `read_mux`. From `0x870` on, behind the stream window, it also needs a term in `rd_in_window`. Without the term it reads 0.

**A setting that can be refused, or that has live bits,** is a status word for the read: do not put it into `is_plain_rw`.

**Then, in each case:**

1. Describe it in `scripts/register_descriptions.json` and write the reference again: `python3 scripts/gen_register_reference.py --write`.
2. Raise the rows of `milan_csr.sv` and `milan_datapath.sv` in `scripts/hdl_size.budget`, and give the reason there. Both files and `register_write` are at their limits, so one more line is refused without it.
3. Extend [the bench](../../../../tb/verilator/csr/README.md). Its two lockstep legs compare the block with a frozen copy. Add the new address, as a number, and the new port to `tb/verilator/csr/lockstep_differences.txt`, each with its reason. The legs refuse every other difference that they observe.
4. Add a line to [CHANGELOG.md](../../../../CHANGELOG.md). `VERSION` moves with a release, not with the register.

## Impact and check

The firmware, the test tools and the register reference depend on every address and every bit.
The builder's tests also read this file, to compare it with the configuration.

```
make -C tb/verilator/csr
python3 scripts/gen_register_reference.py --check
python3 scripts/check_entity_shape.py
python3 scripts/check_feature_status.py
```

The first runs the block alone, also in step with a frozen copy of an older one, and checks that planted defects are found.
[README-tests.md](../README-tests.md) lists the larger benches that contain the block.

The reasons behind single registers, and their history, are in [CSR_REGISTER_NOTES.md](../../../../docs/design/CSR_REGISTER_NOTES.md).
