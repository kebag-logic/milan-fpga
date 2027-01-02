<!-- SPDX-FileCopyrightText: 2026 Kebag Logic -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->

# The Zynq-7020's ARM as control host

This page fixes how the ARM of the [Zynq-7020 test board](../integration/BOARD_ZYNQ7020.md) reaches the [control host interface](../reference/CHI_CONTRACT.md).
It holds what the hardware promises. How the host's software is set up for it is written with the board package.
The image is built and simulated. It has not run on a board yet.
Each point has one value and its source, or the test that settles it.
UG585 is the Zynq-7000 Technical Reference Manual, v1.11.

## Contents

- **[The fixed points](#the-fixed-points)** -- Each decided point with its value and its source.
- **[What the image carries](#what-the-image-carries)** -- The standard image, the test image, and why they differ.
- **[The rule and its tests](#the-rule-and-its-tests)** -- The bounded wait, and the simulation that checks it.

## The fixed points

| Point | Value | Source |
|---|---|---|
| Bus and address | The ARM's general purpose port 1 and an AXI3 to AXI4-Lite converter that returns each ID. The window is the only slave, at `0x9000_0000`, the builder's base on every board. No decoder: the window reads 21 address bits and repeats through the port's range. `sys` clocks the port and the converter; the port's reset comes from the ARM. | UG585 4.1: port 1 covers `8000_0000` to `BFFF_FFFF`. `MILAN_CSR_BASE` in [`milan_soc.py`](../../sw/litex/milan_soc.py), [bus rules](../reference/CHI_CONTRACT.md#bus-rules) |
| Window parameters | `BUS_P` AXI4-Lite, `CPU_P` `ZYNQ_PS`, `CTRL_MHZ_P` 100. Every option is 0, `DMA_P` too. | [`KL_chi_top.sv`](../../hdl/milan/chi/KL_chi_top.sv). `ctrl_chi_form` has the soft core's form only |
| Clocks | One source: FCLK0 at 100 MHz (`fclk`). One PLL makes `sys` 100 MHz for the window, `milan` 50 MHz and the transmit clocks. One `PS7` instance gives clock, bus port and interrupt. `sys` stays at 100 MHz: the audio PLLs hang on it, and their factors fit no other rate. | [`milan_zynq_clock.py`](../../sw/litex/milan_zynq_clock.py), `_CRG` in `milan_soc.py` |
| The PHY's two clocks | The receive clock serves the receive side only. The separate 125 MHz output clocks nothing, but the PHY starter, which runs on the configuration oscillator, watches it. If it stops, the starter holds the port, and only the port, and looks at the PHY's settings. It sets the PHY up again only if one is lost, and it reports the link. It does not see the receive clock stop. Keep both. | [`milan_ksz9031_starter.py`](../../sw/litex/milan_ksz9031_starter.py) |
| Reset | The end of the load, then the PLL's lock, for window and datapath together. The ARM's fabric reset, FCLKRESETN0, is not used. | `milan_zynq_clock.py`, UG585 26.4.1 |
| Interrupt | The window's line on IRQF2P[0]: interrupt 61, level, active high. 62 stays free for a second block. Every mask resets to 0: the host enables a source in MBX or CSR and its bit in `CHI_IRQ_ENABLE`. The line stays high until every enabled source is served: the host serves the level first and arms its own interrupt again afterwards. | UG585 Table 7-4, [`chi.yaml`](../../sw/chi/chi.yaml) |
| Ranges | The host's software maps three ranges, never the whole window: CSR at `0x90000000`, MBX at `0x90100000`, CHI at `0x90120000`. In a start without fabric it touches none of them. | [The window](../reference/CHI_CONTRACT.md#the-window) |
| PHY reset pin | MIO7, active low, shared with the USB PHY. The ARM's set-up pulses it once. From then on the host's software holds it high. | [`zynq7020_test_board.py`](../../sw/litex/platforms/zynq7020_test_board.py) |
| Start order | The ARM is set up first. Then the whole fabric is loaded, before the host's software starts: a partial load does not switch the level shifters. FCLK0 runs at 100 MHz when the load ends and from then on. The host's software keeps it running. Nobody changes its parent, dividers or throttle. | UG585 26.2: a system reset clears the fabric |
| Access and load | Load first, then read: before a whole load has ended, with the level shifters on in both directions, the PLL locked and the port's reset released, one read hangs the ARM's bus and the debugger. No new load while the system runs. Before one, every program leaves the window, open accesses end and the interrupt is masked. After it the host attaches afresh. | UG585 2.4, 26.4.1 |
| Datapath reset | `RST_EPOCH` at `0x720` counts the datapath's reset releases, modulo 256, within one image. A reset of the port leaves it alone. The host attaches again when it changes and after every load, even if the value repeats. | [`milan_csr.sv`](../../hdl/common/csr/milan_csr.sv) |
| Cable state | The PHY starter polls link, speed and duplex and publishes them; no software does. Speed and duplex cross into the datapath's clock as one word. That status feeds `MAC_STATUS` and the datapath's link input. The mailbox's link level follows the link that the datapath uses. | [`milan_ksz9031_starter.py`](../../sw/litex/milan_ksz9031_starter.py), [`held_word_crossing.py`](../../sw/litex/held_word_crossing.py); when the link falls: [the board's page](../integration/BOARD_ZYNQ7020.md) |

## What the image carries

The datapath has the streams, the audio channels and the blocks of the end-station configuration.
The image itself decides three things:

| Part | Standard image | Test image (`--test-image`) | Why |
|---|---|---|---|
| Latency taps, datapath probes, loopback lane | no | yes | They only measure. No function of a release reads them. |
| Receive filter by address | no | no | Its boot value passes every frame and nobody writes an entry. [`zynq_image_rx`](../../tb/verilator/zynq_image_rx/README.md) shows that the same frames arrive without it. |
| gPTP latency corrections | none | none | The configuration's values are measured on another board's PHY. This board is not calibrated. |

[The board's page](../integration/BOARD_ZYNQ7020.md#7-standard-image-and-test-image) has the whole list and tells how to see which image runs.

## The rule and its tests

**Every access is answered after a bounded wait, whatever the PHY does.**
Neither the ARM's bus nor the crossing from `sys` to `milan` (`_cross_csr_bus`) has a time-out: a waiting access stops the host's software and the debugger.
So an image for the ARM uses `fclk` only: with `phy`, every clock stops with the PHY's.

The simulation settles:

- With the receive clock stopped, also during traffic: every block read and written, the first access during the 514 clocks of the registers' start, waiting reads and writes of the stream memories, and a bound for the longest access.
- The receive clock and the 125 MHz output stopped separately.
- The converter returns 12-bit IDs with eight accesses open.
- `NOW_MS` and `CHI_HOST_AGE` at 100 MHz and, for the window alone, at a second rate of whole MHz, after a write of `HOST_ALIVE`. This proves the counters, not that such an image builds.

The first board test settles:

- A link at 1000 Mb/s: no board has run `fclk`.
- `ID` read through the port after the fabric's load and again after the host's software has started, with FCLK0's rate checked.
- Two interrupts at the host: the second shows that the line was armed again.
- The cable taken out and put back.

The first build's timing report decides whether 100 MHz holds. If not, the audio PLLs first get a 100 MHz reference of their own or new, checked factors.
