<!-- SPDX-FileCopyrightText: 2026 Kebag Logic -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->

# The Zynq-7020's ARM as control host

This page fixes how the ARM of the [Zynq-7020 test board](../integration/BOARD_ZYNQ7020.md) reaches the [control host interface](../reference/CHI_CONTRACT.md).
Nothing of it is built yet.
Each point has one value and its source, or the test that settles it.
UG585 is the Zynq-7000 Technical Reference Manual, v1.11.

## The fixed points

| Point | Value | Source |
|---|---|---|
| Bus and address | The ARM's general purpose port 1 and an AXI3 to AXI4-Lite converter. The window is the only slave, at `0x9000_0000`: the builder's base on every board, so one address map. No decoder: the window reads 21 address bits and repeats through the port's range. | UG585 4.1: port 1 covers `8000_0000` to `BFFF_FFFF`. `MILAN_CSR_BASE` in [`milan_soc.py`](../../sw/litex/milan_soc.py), [bus rules](../reference/CHI_CONTRACT.md#bus-rules) |
| Window parameters | `BUS_P` AXI4-Lite, `CPU_P` `ZYNQ_PS`, `CTRL_MHZ_P` 100. Every option is 0, `DMA_P` too. | [`KL_chi_top.sv`](../../hdl/milan/chi/KL_chi_top.sv). `ctrl_chi_form` has the soft core's form only |
| Clocks | One source: FCLK0 at 100 MHz (`fclk`). One PLL makes `sys` 100 MHz for the window, `milan` 50 MHz and the transmit clocks. Only the receive clock is the PHY's. One `PS7` instance gives clock, bus port and interrupt. | [`milan_zynq_clock.py`](../../sw/litex/milan_zynq_clock.py), `_CRG` in `milan_soc.py` |
| Reset | The end of the load, then the PLL's lock, for window and datapath together. The ARM's fabric reset, FCLKRESETN0, is not used. | `milan_zynq_clock.py`, UG585 26.4.1 |
| Interrupt | The window's line on IRQF2P[0]: interrupt 61, level, active high. 62 stays free for a second block. | UG585 Table 7-4 |
| Linux node | `compatible = "kebag-logic,milan-chi"`. Three `reg` ranges, never the whole window: CSR at `0x90000000`, MBX at `0x90100000`, CHI at `0x90120000`. `interrupts = <0 29 4>`. | [The window](../reference/CHI_CONTRACT.md#the-window), Linux `drivers/uio/uio_pdrv_genirq.c` |
| PHY reset pin | MIO7, active low, shared with the USB PHY. The ARM's set-up pulses it once, then a GPIO hog holds it high. | [`zynq7020_test_board.py`](../../sw/litex/platforms/zynq7020_test_board.py), the board package's device tree |
| Start order | The first loader sets the ARM up. U-Boot loads the fabric last. Linux never loads it. After the load, FCLK0 neither stops nor changes rate. | UG585 26.2: a system reset clears the fabric |
| Cable state | The PHY starter reads link, speed and duplex. It drives the datapath's link input, the link word and the mailbox's link level. | Nothing publishes the link today: [`mac_link_status.py`](../../sw/litex/mac_link_status.py). The first board test settles it |

## Four answers from the sources

**Does the window answer while the PHY's clock stands?**
The rule: every access is answered after a bounded wait, whatever the PHY does.
Neither the ARM's bus nor the crossing from `sys` to `milan` (`_cross_csr_bus`) has a time-out: a waiting access stops Linux and the debugger.
So both clocks come from FCLK0, and an access reads the register's true value.
With `phy`, every clock stops with the PHY's, so an image for the ARM uses `fclk` only.
When the PHY's clock stops, the starter holds the port alone and writes the PHY's settings again; the host sees the link go down.
`RST_EPOCH` at `0x720` counts real resets of the datapath: when it changes, the host attaches and writes its settings again.
Linux stops an unclaimed FCLK0 unless `fclk-enable` has bit 0 (`drivers/clk/zynq/clkc.c`); the board package's device tree sets it.
The simulation holds the rule: receive clock stopped, every block read and written, the longest access bounded.
The first board test shows a 1000 Mb/s link: no board has run `fclk`.

**Who releases the fabric reset?**
Nobody has to: the fabric does not take it.
A reset during an access would leave the ARM's bus waiting (UG585 26.4.1).
U-Boot's loader switches the level shifters on and releases FCLKRESETN[3:0] after each load (`zynq_slcr_devcfg_enable`).
Linux asserts them only when its own loader writes the fabric (`drivers/fpga/zynq-fpga.c`), which the start order rules out.

**What must the first loader and U-Boot do for the bus port and the interrupt?**
The board package's description of the ARM has both switched off.
That shapes the vendor's wrapper only: the builder instantiates the `PS7` primitive itself.
The port needs FCLK0, the level shifters and the released resets; UG585 2.4, 5.5.2 and 5.6.2 name nothing more.
The interrupt needs only the node's `interrupts` line.
The first board test reads `ID` through the port after U-Boot's load, then counts one interrupt in Linux.

**Which frequency, and does the millisecond counter follow it?**
The builder derives the mailbox's millisecond pulse and `CTRL_MHZ_P` from `sys_clk_freq` (`CtrlMailbox`, `ctrl_chi_form`).
So `sys` can be lowered at the PLL, and FCLK0 stays.
The simulation checks `NOW_MS` and `CHI_HOST_AGE` at 100 MHz and at one lower frequency.
The first board build's timing report decides whether 100 MHz stays.
