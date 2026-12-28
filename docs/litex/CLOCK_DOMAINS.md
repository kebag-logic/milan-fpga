# Clocks: which part runs on which clock

**Level: Entry** for the two figures, **Medium** for the crossings, **Developer** from [Resets](#resets) on. Unknown words are in the [glossary](../GLOSSARY.md).

The board has two clock sources: its own oscillator, and the clock that arrives with the Ethernet signal. Every other clock is made from one of them.

## Contents

- **[How it works](#how-it-works)** -- The clocks of the shipping image, and the main places where data changes clock.
- **[Resets](#resets)** -- What resets each part, and when it starts again.
- **[Audio variants](#audio-variants)** -- The exact audio rates of I2S, TDM8, TDM16 and TDM32.
- **[Names that are not clocks of their own](#names-that-are-not-clocks-of-their-own)** -- Port and domain names that mean one of the clocks above.
- **[How to modify](#how-to-modify)** -- Which file to change, and what to run afterwards.
- **[What a change affects](#what-a-change-affects)** -- What else moves when a rate or a crossing changes.
- **[Read next](#read-next)** -- Four pages that go on from here.

## How it works

### The image that ships

```mermaid
flowchart LR
    OSC([Board oscillator<br/>200 MHz]) --> PLL[Main PLL]
    PLL --> SYS["<b>sys</b> 100 MHz<br/>CPU, its memory, mailbox,<br/>bus, Ethernet MAC"]
    PLL --> MILAN["<b>milan</b> 50 MHz<br/>audio streams,<br/>network time, registers"]
    PLL --> IDELAY["<b>idelay</b> 200 MHz<br/>adjusts the audio clock"]
    SYS --> APLL[Audio PLLs]
    APLL --> AUDIO["<b>audio</b><br/>24.576 MHz<br/>audio pins"]
    RXC([Ethernet PHY<br/>125 MHz]) ---> ETH["<b>eth_rx, eth_tx</b> 125 MHz<br/>Ethernet pins"]
```

*Figure 1. An arrow means "makes this clock". It does not show data.*

**PLL**: makes one clock from another. **PHY**: the chip between the network cable and the FPGA. **MAC**: the logic that sends and receives Ethernet frames.

- The **CPU** runs on `sys`, the same clock as its memory and its bus. It has no clock of its own.
- **Audio streams and network time** run on `milan`. At 50 MHz, 64 bits a cycle carry three times what the Ethernet port can deliver.
- The **audio clock** is the only one that is adjusted while the board runs. It can follow the media clock of the network.
- Without a cable the Ethernet clocks may stop. All other clocks keep running.

The rates are those of the [AX7101 1x1 TDM8 configuration](../../configs/endstation_ax7101_1x1_tdm8.yaml).

### What the all-fabric build adds

```mermaid
flowchart LR
    PLL[Main PLL] --> S4["<b>sys4x</b> 400 MHz<br/>DDR3 data"]
    PLL --> DQS["<b>sys4x_dqs</b> 400 MHz<br/>DDR3 strobes,<br/>a quarter cycle later"]
    PLL --> M["<b>milan</b> 50 MHz<br/>also the CPU"]
```

*Figure 2. The older build has DDR3 memory, and its CPU runs on `milan`.*

The shipping image has no DDR3, so these two 400 MHz clocks do not exist there. `placement:` in the configuration selects the build.

### Where data changes clock

A signal that goes from one clock to another needs a crossing. Without one, a value can be read while it changes. [REQ-CSR-03](../../REQUIREMENTS.md#3-csr-plane) requires one.

The table shows the main crossings. The [CDC census](../diagrams/cdc_census.svg) shows more:

- every use of the four shared crossing modules in `hdl`;
- every call of a LiteX or Migen crossing part in the product files of `sw/litex`. The `test_*` and `gen_*` files are left out.

A tool draws the census from the code. The docs gate refuses it when a crossing has changed.

The tool stops, with file and line, at:

- a crossing part under another name, or looked up by a text;
- a call with an unpacked argument, or one that it cannot read;
- a stream call without the domain `milan_cd`, or without a plain `True` or `False` for its direction;
- a clock port that is not written as `.port(net)`.

A tool that reads sources cannot prove that no crossing is missing. The domain in the drawing is the name in the source, before a LiteX wrapper renames it.

| What crosses | From, to | Crossing | Source |
|---|---|---|---|
| **Between CPU and audio logic** | | | |
| register reads and writes | `sys` ↔ `milan` | one FIFO for each bus channel, `milan_axil_cdc` | [`milan_soc.py`](../../sw/litex/milan_soc.py) |
| control frames | `sys` ↔ `milan` | two FIFOs, `ctl_rx_cdc` and `ctl_tx_cdc` | `milan_soc.py` |
| stream permissions, settings, events | `sys` ↔ `milan` | handshakes; the sender holds the value until it is taken | [`KL_mbx_cdc.sv`](../../hdl/milan/mailbox/KL_mbx_cdc.sv) |
| single levels: link state, interrupt, reboot request, PHY reset | `sys` ↔ `milan` | two flip-flops in a row | `milan_soc.py`; the link speed in [`milan_datapath.sv`](../../hdl/milan/milan_datapath.sv) |
| **Ethernet** | | | |
| frames, MAC to audio logic | `sys` ↔ `milan` | two FIFOs, `mac_rx_cdc` and `mac_tx_cdc` | `milan_soc.py` |
| frames, pins to MAC | `eth_rx` → `sys`, `sys` → `eth_tx` | FIFOs inside LiteEth | LiteEth |
| frame and error counts | `sys` → `milan` | one pulse for each event | [`KL_mac_rmon_events.sv`](../../hdl/common/eth_event_counter/KL_mac_rmon_events.sv) |
| which frame has left, and how many cycles ago | `eth_tx` → `milan` | handshake; `KL_gptp_txret` makes the time from it | [`KL_gptp_gmii_launch.sv`](../../hdl/ieee8021as/gptp_plane/KL_gptp_gmii_launch.sv) |
| "this clock is alive", "a frame has left" | `eth_rx`, `eth_tx` → `milan` | a bit that flips each time | [`KL_link_guard.sv`](../../hdl/common/KL_link_guard.sv), [`KL_reboot_ctrl.sv`](../../hdl/milan/KL_reboot_ctrl.sv) |
| **Audio** | | | |
| captured samples | `audio` → `milan` | FIFO, `cdc_pair_fifo` | [`KL_tdm_capture_master.sv`](../../hdl/ieee1722/aaf/KL_tdm_capture_master.sv) |
| played samples | `milan` → `audio` | FIFO, `cdc_pair_fifo` | [`KL_tdm_render_master.sv`](../../hdl/ieee1722/aaf/KL_tdm_render_master.sv) |
| audio clock ticks | `audio` → `milan` | pulse, `cdc_pulse` | [`KL_mmcm_drp_servo.sv`](../../hdl/ieee1722/crf/KL_mmcm_drp_servo.sv) |
| steps that adjust the audio clock | `milan` → `idelay` | handshake | `KL_mmcm_drp_servo.sv` |

Some signals go the other way: a restart mark for frame times, the state of the audio clock adjustment, and the flush and counters of TDM playback.

The all-fabric build has no mailbox, so the control frames, permissions and interrupt do not cross there.

It adds the CPU's bus, its DDR3 port and the protocol processor's three memory ports, all through FIFOs.

## Resets

**Level: Developer** from here on.

A part leaves reset on its own clock. Two parts with the same clock can still have different resets.

| Reset of | Starts when | Ends when |
|---|---|---|
| all PLL clocks | the board's reset button, or the PLL is not locked | the PLL is locked |
| `audio` | the audio PLL is not locked | it is locked |
| Ethernet side of the MAC | the PHY is reset, an Ethernet clock stops, software writes `LINK_CTRL[1]`, or network time asks for a recovery | no cause is left, and both clocks have run for 21 ms |
| `sys` and `milan` side of the MAC | the same, without the reset of the PHY | no cause is left, and both clocks have run for 42 ms |

The last two belong to the [link guard](../../hdl/common/KL_link_guard.sv). It counts on `milan`: 4,096 cycles without an edge mean "stopped", and 2,097,152 cycles are the 42 ms.

A clock that has never run since the reset does not count as stopped.

Two rules keep the MAC's FIFOs correct:

- Both sides of a FIFO are held in reset together, for much longer than a crossing takes.
- The bits that show a clock is alive have no reset. If the guard could reset them, it would wait for itself forever.

The reset of `audio` does not reach the TDM capture and playback logic. That logic uses the reset of `milan`, so it is not reset when the audio PLL loses its lock.

## Audio variants

24.576 MHz cannot be made exactly from 100 MHz. The remaining error is small. It disappears when the board follows a media clock.

| Audio bus | `audio` | Error | Extra clock `audio_tdm` | Bit clock on the pins |
|---|---:|---:|---:|---:|
| I2S | 24,575,739 Hz | -10.6 ppm | none | 3.072 MHz |
| TDM8 | 24,575,739 Hz | -10.6 ppm | none | 12.288 MHz |
| TDM16 | 24,575,984 Hz | -0.7 ppm | 49.152 MHz | 24.576 MHz |
| TDM32 | 24,575,984 Hz | -0.7 ppm | 98.304 MHz | 49.152 MHz |

A TDM slot has 32 bits and a frame has no idle bits, so the bit clock is slots x 32 x 48 kHz. The last two columns are nominal.

The audio logic can also take its bit clock from outside, at `tdm_bclk_i`. No board uses this: `milan_soc.py` ties the input to zero.

## Names that are not clocks of their own

| Name | Is | Why it exists |
|---|---|---|
| `axis_clk`, `gtx_clk` | `milan` | port names of the audio logic; `gtx_clk` is **not** the Ethernet clock |
| `macsys`, `macdp` | `sys`, `milan` | the same clock with the reset of the link guard |
| `maceth_rx`, `maceth_tx` | `eth_rx`, `eth_tx` | the same |
| `clk_audio_i`, `clk_tdm_i` | `audio` in TDM8 | port names |

## How to modify

| You want to change | Change this | Then run |
|---|---|---|
| the rate of `sys` | `sys_clk_hz` in the [configuration](../../configs), and the audio PLL factors in `_CRG` of `milan_soc.py` | a build; it stops if the main PLL cannot reach the rate exactly, or if the audio rate is wrong |
| the rate of `milan` | not possible today: `milan_soc.py` refuses every rate but 50 MHz | |
| a crossing in `milan_soc.py` | `_axis_dp_cdc` for a stream, `MultiReg` for one level | `test_retained_cdc_storage.py`, which covers only the two MAC FIFOs and the register crossing; the others have no test of their own |
| a crossing in the logic | use [`cdc_pulse`](../../hdl/common/cdc_pulse.sv), [`cdc_handshake`](../../hdl/common/cdc_handshake.sv) or [`cdc_pair_fifo`](../../hdl/common/cdc_pair_fifo.sv) | `tb/verilator/cdc` and the bench of the module |
| the mailbox crossing | `KL_mbx_cdc.sv` | `make split` and `make split-cdc` in `tb/verilator/milan_dp` |
| the times of the link guard | parameters of `KL_link_guard.sv` | `tb/verilator/link_guard` |

Then run `python3 docs/diagrams/cdc_census.gen.py` and read the [CDC census](../diagrams/cdc_census.svg) again. It cannot find a crossing that is missing.

## What a change affects

| Change | Also affects |
|---|---|
| rate of `milan` | every time that is counted in cycles: network time, stream pacing, the link guard |
| rate of `sys` | the firmware's timing, the flash read clock, and the audio rate: the audio PLL factors fit 100 MHz only |
| `gtx_clk` on another clock than `axis_clk` | network time: the gPTP logic reads the time directly, without a crossing |
| a new crossing between `sys` and `milan` | nothing warns you: the timing tool ignores all paths between the two |

A build that meets its timing does not prove that a crossing is right. Read two reports:

- `report_clock_interaction`: every build writes it.
- `report_cdc`: run `sw/litex/report_timing_grade.py` on the routed design, as [Building](../integration/BUILDING.md#5-gates-before-a-build-is-good) shows.

Data paths between Ethernet and `sys` or `milan` are limited to 8 ns, in both directions, in [`clock_constraints.tcl`](../../sw/litex/clock_constraints.tcl). Do not replace this limit by a general exception.

Paths between Ethernet and any other clock have no limit, and no hold time is checked on any of these paths.

No build reads the files in `constraints/`.

## Read next

| Page | Level | Read it to |
|---|---|---|
| [Architecture](../overview/ARCHITECTURE.md) | Entry | see the parts that these clocks drive |
| [Dataplane walkthrough](../fpga/DATAPLANE_WALKTHROUGH.md) | Medium | follow a frame through the crossings |
| [gPTP plane](../design/GPTP_PLANE.md) | Developer | see how the time of a frame is taken and corrected |
| [Building](../integration/BUILDING.md) | Medium | run the checks a build must pass |
