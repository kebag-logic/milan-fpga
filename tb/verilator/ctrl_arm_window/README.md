<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# The control host interface window on an ARM's bus

This simulation runs the window as an ARM reaches it: through the 32-bit AXI3 port of a Zynq-7000, LiteX's converter to AXI4-Lite, and `KL_chi_top`.
The window is specified by the [control host interface contract](../../../docs/reference/CHI_CONTRACT.md).
The other form of the same window, for the processor in the fabric, has its own [simulation](../ctrl_chi_window/README.md).

## Contents

- **[Run](#run)** -- The commands and what they need.
- **[Two designs](#two-designs)** -- What is the product's and what is a model.
- **[Checks](#checks)** -- What each one asks for.
- **[Bounds](#bounds)** -- How long an access may take, and why.
- **[Planted defects](#planted-defects)** -- Each with the checks that must fail.
- **[Limits](#limits)** -- What this simulation does not show.

## Run

It needs the product's LiteX tree and Verilator. Keep the build directory outside the checkout.
Two things go elsewhere.
The end-station builder's files have a folder of their own in `sw/builder/out`, removed at the end. A run that is killed leaves it.
The SoC builder refreshes two files that every build of the checkout shares, `ltn_rom.hex` and `ucode.hex` in `configs/generated`.

```sh
python3 -B tb/verilator/ctrl_arm_window/run.py --build-dir /tmp/arm-window
python3 -B tb/verilator/ctrl_arm_window/run.py --build-dir /tmp/arm-window --only window
python3 -B tb/verilator/ctrl_arm_window/run.py --build-dir /tmp/arm-window --self-test
python3 -B tb/verilator/ctrl_arm_window/run.py --build-dir /tmp/arm-window --self-test read-id-lost
```

Exit 0 is a pass, 1 a finding, and 2 means that nothing was judged.
Allow about two to three minutes for the run on four CPUs, longer under load, and about twenty-five for the self-test.
[`test_ctrl_arm_window.py`](../../../sw/litex/test_ctrl_arm_window.py) runs the first command in the LiteX aggregate.
The directory has no Makefile, because the serial sweep takes every Makefile it finds as a suite.

## Two designs

[`arm_soc.py`](arm_soc.py) writes both from the product's own builder.

- **window** is `milan_soc.ArmWindow` alone, at 100 MHz and at 75 MHz. The testbench ([`window_bench.sv`](window_bench.sv)) answers for the registers of the datapath, so it sees every beat that leaves the window.
- **image** is `milan_arm_image.MilanARMImage`, everything the image for the Zynq-7020 test board has in its fabric, as it is exported for Vivado ([`image_bench.sv`](image_bench.sv)). It takes the end-station builder's files of `endstation_ax7101_1x1_tdm8`, in the split placement.

The models are small: [`axi3_host.sv`](axi3_host.sv) is the ARM's port as a bus master, [`chip_cells.sv`](chip_cells.sv) has the chip's cells, and [`phy.sv`](phy.sv) is the PHY with its management registers, its two clocks and a frame sender.
The bench can stop each of the PHY's two clocks alone.

Two waits of the image are shortened, because together they last 0.2 s: those of the PHY's clock starter (`SHORT` in `arm_soc.py`) and the settling time of the link guard (`SETTLE` in `run.py`).

## Checks

| Check | Holds when |
|---|---|
| W1 | `CHI_HOST` names AXI4-Lite, the Zynq's ARM and the clock in MHz; every option reads 0; the directory is the contract's, the MOVER block absent |
| W2 | with eight reads and eight writes asked for at once, no 12-bit ID twice, each answer has its own ID and the right data, each access reaches the registers once and in order, and the last is answered in time |
| W3 | a burst of 1 to 16 words, at rising addresses or at one, and a wrapping burst from each of its words, reaches the registers as single 32-bit beats, each at the right address and with the right word; the last beat, and no other, is marked; a write is answered once, after its last beat, with its own ID; a read by bytes or half words, alone or in a burst of each kind and from any byte, gives the bytes of each beat's place |
| W4 | a write of less than a word, by its byte enables or as a store of a byte or a half word, alone or twice in a burst, changes nothing and is counted; the bursts of bytes and of half words are at one address, rising and wrapping; an address that no block covers reads 0 and ignores a write; every answer is OKAY |
| W5 | the interrupt is high when any pending source is enabled: low with one of the two, high with both, low once it is served, high again at a second cause |
| W6 | from one change of `NOW_MS` to the next pass exactly as many bus clocks as a millisecond has, seven times in a row; `CHI_HOST_AGE` falls from its maximum to 0 at the first write of `CHI_HOST_ALIVE`, made right behind the first change, and reads 8 behind the last |
| I1 | the identification reads that a host uses to attach give the right words, from the real registers |
| I2 | the very first access, within four clocks of the reset's end and with the registers still being filled, is answered |
| I3 | with the receive clock stopped, and seen to stand still, every block is read and written, before and after the link guard holds the port; the clock starter leaves the PHY alone |
| I4 | the receive clock stops at many places inside a frame of a bound stream, with accesses to the stream's memory open, eight asked for at once: every one is answered, the reads with the right value; the registers take the four writes whole and in order, and the window refuses none; frames count again afterwards |
| I5 | with the 125 MHz output stopped, and seen to stand still, every block is read and written and the port is held, the link reported down; when the clock is back the port runs again, the PHY was not told to negotiate and the registers were not reset |
| I6 | the PHY's link goes to 100 Mb/s and back to 1000: `MAC_STATUS` follows, with the link down at 100, the mailbox's `LINK` reads the same and has one event for each change; the registers' interrupt for another speed reaches the ARM's first interrupt input and falls once it is served, both times; without a cable the link is down too |
| I7 | bursts pass the pins of the processing system, each with an ID of its own: every word is the right one, the registers take each written one, and the last beat is marked. Reads: 2, 3, 5, 9 and 16 words at rising addresses and at one, 4 and 8 wrapping. Writes: the same five lengths at one address, 2 rising, 2 wrapping. Reads of bytes and of half words pass too, one alone and 16 in a burst; a store of one byte alone, and the bursts of W4, change nothing and are counted |
| I8 | a new value written to the stream's memory around the end of a frame reads back. The bench asks for the write from 10 octets before the end to 60 after it, 8 ns later each time, and the bus rounds each to its clock; at least one of these writes had to wait for the receive monitor, which writes the memory itself then. The monitor's writes are not lost either: each frame is counted, and no counter of the stream's events moves |
| I9 | while the PHY's link goes through six modes, four times, `MAC_STATUS` shows at every clock of the registers the mode before or the one after, changes once, and has the link down then. The upper bit of the speed reaches that clock up to 10 ns after the others |

The image's checks run in the order I2, I1, I7, I3, I4, I8, I6, I5.
In every check each answer is also held against the oldest open access with its ID: an answer to no access, a wrong mark on a last beat and an answer other than OKAY are findings.

## Bounds

They are in clocks of the bus, 100 MHz. The registers run at half of it.
A wait begins when the bench asks for the access, so it includes the time behind others at the port.

- **One access alone: 200.** The registers take an access within about 40 of their clocks even when it waits for the receive monitor's memory, and the way there and back takes about 12. That is about 100 bus clocks, doubled.
- **The first access: 1228.** The registers copy their reset values into a memory for 514 of their clocks and answer nothing before, so 2 x 514 come on top.
- **The last of eight accesses asked for at once: 1600.** The converter takes one address at a time, so the last one waits for the seven before it.

A run prints the longest wait beside its bound. The bounds follow from the design and are not moved to fit a run.

## Planted defects

`DEFECTS` in [`run.py`](run.py) has each defect with the checks that must fail. The self-test requires exactly those.
The last five are defects of the bench itself: a stimulus that is not what its check says it is.

| Defect | Must fail |
|---|---|
| the clock in MHz fixed at 100, at 75 MHz | W1 |
| the code of the processor in the fabric | W1 |
| the millisecond divider fixed for 100 MHz, at 75 MHz | W6 |
| a millisecond that is one percent short | W6 |
| a millisecond that is one clock too long | W6 |
| every read answered with ID 0 | W2, W3 |
| the last beat marked one early | W3 |
| the answer to a write of more than one word with ID 0 | W3, W4 |
| every read at rising addresses | W3 |
| a wrapping burst does not wrap | W3 |
| four bytes for each beat, whatever its size | W3 |
| a wrong word for a read of one byte or half word alone | W3 |
| the first of four words written to one address wrong | W3 |
| the byte enables not passed on | W4, W5 |
| the byte enables not passed on inside a burst | W4, W5 |
| the same for a burst of half words alone | W4, W5 |
| the same for a burst of bytes alone | W4, W5 |
| the same for a burst of bytes or half words at one address alone | W4, W5 |
| the same for a rising one alone | W4, W5 |
| the same for a wrapping one alone | W4, W5 |
| the window's interrupt cut at the window | W5 |
| the window's interrupt cut at the processing system | I6 |
| the registers' interrupt cut before the window | I6 |
| the length of a read not connected to the processing system | I7 |
| the length of a write not connected to the processing system, which blocks the port for good | I7, I3, I4, I8, I6, I9, I5 |
| the kind of a burst not connected to the processing system | I7 |
| one of the two size bits of a read not connected to the processing system | I7 |
| a read at one address taken for a rising one at the processing system | I7 |
| one bit of a read's ID not connected to the processing system | I7 |
| the byte enables not connected to the processing system | I7 |
| the byte enables not passed on inside a burst, in the image | I7 |
| the same for a burst of half words alone, in the image | I7 |
| the same for a burst of bytes alone, in the image | I7 |
| the four writes of the eight accesses refused by the window, and answered | I4 |
| 210 clocks for each of the eight accesses | I4 |
| 300 clocks more when a read and a write wait at the port together | I4 |
| a write to the stream's memory is dropped when it is not taken at once | I8 |
| the receive monitor's own write is dropped when a write of the ARM waits for it | I8 |
| the registers clocked by the receive clock | I3, I4 |
| the port not held without the 125 MHz | I5 |
| every clock made from the PHY's 125 MHz | I5 |
| the PHY set up again after a short stop of its clock | I5 |
| the link always reported up | I5, I6, I9 |
| the link's speed always reported as 1000 Mb/s | I6, I9 |
| speed and duplex taken at every clock, not when all their bits are there | I9 |
| the duplex a clock ahead of the speed | I9 |
| the first access after 1200 clocks | I2 |
| the receive clock goes on when it is told to stop | I3, I4 |
| the receive clock stops between two frames | I4 |
| the writes around the end of a frame all come after it | I8 |
| the 125 MHz goes on when it is told to stop | I5 |

W5 raises the mailbox's own cause by a write of one byte, so it needs the byte enables too.
One of the registers of W4 is the interrupt enable: a partial write that gets through raises the line in W5.

A record of a run counts only when every check has reported once, in its order, and the bench came to its end.
The self-test gives that reader five short records, an empty one among them, and requires that it refuses each.

## Limits

- The models carry function and clock rate, not delay: timing is Vivado's to check.
- The ARM's port follows the bus rules. It is not a model of the ARM, its caches or its interrupt controller.
- The PHY behaves. A PHY that refuses, delays or lies is the subject of [`test_milan_ksz9031_starter.py`](../../../sw/litex/test_milan_ksz9031_starter.py).
- A write that waits is shown for the receive side's memory of the streams. Nothing here touches the talker's.
- The PHY's model changes its link at once. How long the real PHY takes to notice a loss is not in it.
- A second clock rate is shown for the window alone. No image at that rate is built.
