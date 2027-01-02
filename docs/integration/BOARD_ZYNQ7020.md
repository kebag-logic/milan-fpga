# Zynq-7020 test board: build, load and judge an image

[`milan_jtag_image.py`](../../sw/litex/milan_jtag_image.py) is a bring-up image without a processor.
It has the Milan datapath and one 1000 Mb/s port.
A host reads and writes its registers over JTAG.
Nothing answers ATDECC in this image.

## Contents

- **[1. Build](#1-build)** -- The two commands, the MAC address, the port and the slack.
- **[2. Clock source](#2-clock-source)** -- The PHY's clock, or the processing system's.
- **[3. Load](#3-load)** -- The OpenOCD commands, and what to do when nothing loads.
- **[4. Read a register](#4-read-a-register)** -- One complete read, with every check.
- **[5. Judge the image](#5-judge-the-image)** -- The identifier and five registers with their good values.
- **[6. The image for the ARM](#6-the-image-for-the-arm)** -- What it is, how to export it, and what is not done yet.
- **[7. Standard image and test image](#7-standard-image-and-test-image)** -- What each one carries, and how to tell them apart.

## 1. Build

You need the LiteX environment, Vivado 2026.1 and OpenOCD.
Vivado needs its Zynq-7000 devices.
[Prerequisites](../../README.md#prerequisites--by-what-you-actually-want-to-do) tells how to install the first two.

Copy [`endstation_ax7101_1x1_tdm8.yaml`](../../configs/endstation_ax7101_1x1_tdm8.yaml).
It has one stream each way, and it is the one configuration in `configs/` that these images take.
[Section 7](#7-standard-image-and-test-image) says why they refuse the others.
Set `platform.mac_address` in the copy.
Each board on one network needs its own address.
The copy keeps its name, here `CONFIG`.
`IMAGE` is an absolute path.

```
python3 sw/builder/endstation_builder.py configs/CONFIG.yaml --placement split
cd sw/litex
python3 milan_jtag_image.py --entity-dir ../builder/out/CONFIG --output-dir IMAGE --port 1 --build
```

`--port 0` is LINK1 and `--port 1` is LINK2.
The bitstream is `IMAGE/gateware/milan_jtag.bit`.

The build fails and leaves no `.bit` file in three cases:

- a path misses its setup or hold time;
- a register is not packed into its pin;
- a path, a register or a pin has no timing.

`IMAGE/gateware/vivado.log` gives the worst setup and hold slack.
Look at the slack at each new route.
Another port or clock source gives another route.
A hold slack of a few picoseconds is normal.
The router stops as soon as hold is met.

## 2. Clock source

| `--clock-source` | Clock | What it needs |
|---|---|---|
| `phy` (default) | The PHY's 125 MHz | Nothing: the image switches it on |
| `fclk` | FCLK0 of the processing system | FCLK0 at 100 MHz, level shifters on |

A boot loader or `ps7_init` sets FCLK0 and the level shifters.
Do that before the load.
Without FCLK0 the registers do not answer.
`fclk` was exported, but never tried on a board.

With both, the image first checks the PHY's pad skews.
Until they are right the port stays in reset.
Then it looks whether the PHY still has every other setting it needs.
If so it writes none, and the PHY keeps its link through a load.
Only a PHY that has lost one is set up again and negotiates its link anew.
This is simulated, not yet measured on a board.
A load does not reset the PHY.
So an earlier image can leave wrong skews behind.
A power cycle puts them right.

## 3. Load

The image goes into the FPGA's RAM.
No flash is written.
A power cycle removes it.
`CABLE` is OpenOCD's file for your JTAG cable.

```
openocd -f CABLE -f target/zynq_7000.cfg -c "adapter speed 500" -c init -c "jtag arp_init" \
  -c "pld load 0 IMAGE/gateware/milan_jtag.bit" -c shutdown
```

The first scan after the cable opens can read all ones.
OpenOCD then stops before it loads anything.
Wait 5 seconds and start it again.

After a failed boot the processing system holds PROG_B low.
The FPGA then takes no image.
This raises PROG_B, bit 30 of the `devcfg` control register:

```
openocd -f CABLE -f target/zynq_7000.cfg -c "adapter speed 500" \
  -c "target create zynq.ahb mem_ap -dap zynq.dap -ap-num 0" -c init -c "jtag arp_init" \
  -c "zynq.ahb mww 0xF8007034 0x757BDF0D" \
  -c 'zynq.ahb mww 0xF8007000 [expr {[zynq.ahb read_memory 0xF8007000 32 1] | 0x40000000}]' -c shutdown
```

## 4. Read a register

[`milan_jtag_bridge.py`](../../sw/litex/milan_jtag_bridge.py) describes the scans.
Each scan has 40 bits, through USER1 (instruction 2).
Its answer comes with the next scan.
The JTAG clock may be 20 MHz at most.

Save this as `read.tcl`:

```tcl
poll off
catch {jtag arp_init}
jtag arp_init

# One scan. It returns the index and the word of the scan before.
proc shift {index {data 0} {write 0}} {
    irscan zynq_pl.bs 2
    lassign [drscan zynq_pl.bs 32 $data 8 [expr {$write << 7 | $index}]] word before
    return [list 0x$before 0x$word]
}

# One register of the bridge. A stopped clock gives an old answer, under its old index.
proc bridge {index} {
    shift $index
    lassign [shift 0] answered word
    if {$answered != $index} {error "the bridge took no scan: is its clock running?"}
    return $word
}

# The access is over: address, status and number of accesses are right.
proc confirm {address accesses} {
    if {[bridge 1] != $address || [bridge 3] != $accesses << 16} {error "$address: the read failed"}
}

# One register of the image: the word counts only when the access is confirmed before it and after it.
proc peek {address} {
    set accesses [expr {(([bridge 3] >> 16) + 1) & 0xffff}]
    shift 1 $address 1
    confirm $address $accesses
    set word [bridge 2]
    confirm $address $accesses
    return $word
}

# The identifier has one character in each word.
proc identifier {} {
    set text ""
    for {set address 0x800} {[set code [peek $address]] != 0} {incr address 4} {append text [format %c $code]}
    return $text
}

echo "bridge [bridge 0]"
echo "identifier [identifier]"
foreach address {0x90000000 0x90000004 0x90000774 0x9000077C 0x0000100C} {echo "$address [peek $address]"}
```

Run it with the image loaded:

```
openocd -f CABLE -f target/zynq_7000.cfg -c "adapter speed 500" -c init -f read.tcl -c shutdown
```

`bridge 0x4d4a5442` shows that the bridge answers.

## 5. Judge the image

The identifier ends with the build's date and time.
Compare it with the image you loaded.
DONE alone is no proof: an older image gives it too.

| Address | Register | Good value |
|---|---|---|
| `0x90000000` | `ID` | `0x4d494c4e` |
| `0x90000004` | `VERSION` | `0x0003` in the upper half |
| `0x90000774` | `LINKG_STAT` | `0x83` in the lowest byte: link and traffic |
| `0x9000077C` | `CLKV_STAT` | `0x00010002`: asCapable and in sync |
| `0x0000100C` | `mac_core_rx_datapath_crc_errors` | 0, also after some minutes |

`crc_errors` counts received frames with a wrong FCS.
Images from before [#1292](https://github.com/kebag-logic/milan-fpga/issues/1292) always show 0 there, on a bad link too.

`CLKV_STAT` needs a gPTP partner that is grandmaster.
The [register map](../reference/REGISTER_MAP.md) explains each field.
Bit 0 of `MAC_STATUS` (`0x90000110`) is the link ([#1379](https://github.com/kebag-logic/milan-fpga/issues/1379)).
Read that bit alone: without a link the speed and the duplex stay as they were last.
So a link reads `0xD`, a cable pulled after it `0xC`, and one pulled after 100 Mb/s `0xA`.
Only 1000 Mb/s full duplex counts as a link: at 100 Mb/s full duplex it is `0xA` as well, link down.
The clock starter reads the PHY for it about every millisecond.

An answer of the PHY counts only if it drove the turnaround bit, the bits that it cannot change are right, and two answers in a row agree.
Register 1, the link, has two exceptions: its first "down" that passes the other two conditions takes the link down at once, and its two "up" answers may differ in their other bits.
An answer that does not count is asked for again after the pause of a poll; the second in a row takes the link down.
A loss that lasts, or a PHY that no longer answers, shows within 2.7 ms while the design's clock runs.
The longest case is a loss right after a poll has read "up", followed by one answer that does not count.
It takes two pauses of 2^15 cycles and five frames of 4098, at 32.5 MHz, the oscillator's slowest: (2 * 32768 + 5 * 4098) / 32.5 MHz = 2.647 ms.
The way into the design's clock adds less than 1 us.

A loss that is over before the next poll shows as well, because the PHY keeps it until register 1 is read.
It stays unreported only if the first answer after it, which clears it in the PHY, does not count.

The management clock to the PHY runs at 1.5234375 MHz at most, the oscillator's 97.5 MHz divided by 64. IEEE 802.3 allows 2.5 MHz.
`IMAGE/csr.csv` has the addresses below `0x90000000`.

**Known fault:** LINK2 can lose its link again in the first seconds after it came up ([#1272](https://github.com/kebag-logic/milan-fpga/issues/1272)).
On a direct cable it did so in 5 of 17 loads, and later in 5 of 10. Through a network tap it was 0 of 9.
The link comes back by itself, and can be lost once more.
Start a measurement only after 60 s of link without a loss.

**Limit:** this image runs on the PHY's clock.
A pause of that clock of 0.25 to 0.75 us or more resets the whole design.
The [ARM's image](../design/ZYNQ_ARM_HOST.md) runs on FCLK0: there such a pause holds the port alone.
The link stays, unless the PHY has lost its settings ([#1328](https://github.com/kebag-logic/milan-fpga/issues/1328)).
`RST_EPOCH` (`0x90000720`) counts these resets.
Read it before and after a measurement: with another count, the measurement is void.

The gPTP latencies of this port are not calibrated.
So its times are off by an unknown constant.
The corrections in the configuration are measured on another board's PHY.
The build leaves them out and says so.

## 6. The image for the ARM

[`milan_arm_image.py`](../../sw/litex/milan_arm_image.py) has the same datapath and port.
Here the chip's ARM reads and writes the registers, not a JTAG host.
It does so through the [control host interface](../reference/CHI_CONTRACT.md), at `0x90000000` on its general purpose port 1.
The interface's interrupt is the ARM's interrupt 61, a level, active high.
There is no processor in the fabric.

**State:** Vivado builds both images of [section 7](#7-standard-image-and-test-image), and they meet their timing.
No board has run them.

It takes the same configuration as the image above.
There is no configuration of this board's own yet.

```
python3 sw/builder/endstation_builder.py configs/CONFIG.yaml --placement split
cd sw/litex
python3 milan_arm_image.py --entity-dir ../builder/out/CONFIG --output-dir IMAGE --port 1
```

This writes the sources and the constraints. `--build` runs Vivado too.
Vivado is asked for a small design: `AreaOptimized_high` for synthesis and `ExploreArea` for optimization.
`--area-flow` for the AX7101 also joins equal drivers.
This image does not, because its 100 MHz part needs the copies.

FCLK0 supplies the clocks of the bus, the datapath and the transmit side, so the image has no `--clock-source`.
The PHY's clock starter runs on the configuration oscillator and watches the PHY's 125 MHz output.
The receive side uses the PHY's receive clock.

The ARM's software must do this first:

1. Set FCLK0 to 100 MHz.
2. Load the whole image.
3. Switch the level shifters on, both ways.
4. Release the reset of general purpose port 1.
5. Wait 1 ms, so that the design's PLL locks.

**Do not read the window before all five are done.**
A read then can stay without an answer, and that stops the ARM's bus and the debugger.

After that every access is answered, also while the PHY's clocks stand still.
The [simulation](../../tb/verilator/ctrl_arm_window/README.md) checks that, with a bound for the longest wait.
It holds only while FCLK0 runs without a pause.

**Do not load a new image while a program uses the window.**
First every program must leave it, open accesses must end and the interrupt must be masked.
After the load the software identifies the window again.
The design page of the ARM host (#1370) has these rules and their sources.

No register of the window loads the image again.
`CHI_FEATURES` reports no `RELOAD`, `CHI_RELOAD` is not connected, and the datapath's own request for it is constant 0.
What its reload command would do on this chip is not known, so do not connect the request before that is measured.

## 7. Standard image and test image

Both image scripts read the configuration from the builder's output, `soc_params.json`.
The number of streams, the audio channels and the optional blocks are the configuration's, as on the AX7101.
`--test-image` adds the measuring tools. It is off by default.

| Part | Standard image | Test image |
|---|---|---|
| Streams, talker and listener channels | the configuration's | the same |
| I2S player, render low-pass | the configuration's | the same |
| Latency taps, `0x90000874` to `0x900008B0` | no, reads 0 | yes |
| Datapath probes, `0x900008B4` to `0x900008C4` | no, reads 0 | yes |
| Loopback lane from listener to talker | no | yes |
| Receive filter by address | no: every frame passes | no |
| gPTP latency corrections | none: not calibrated | none |

The image decides about the measuring tools and the filter, whatever the configuration says about them.
The configuration can describe loopback channels in the entity.
In the standard image they are silent.

The board has no audio pin, so the audio input is silent in both images.

**Which image is it?** The build prints a line that starts with `IMAGE:`, and `vivado.log` has the same line.
On the board write 3 to `0x90000870` while no stream runs, then read `0x90000880`.
The test image answers `0x0000FFFF`, the standard image 0.

**A refused configuration:** the build stops at a switch that these images cannot honour, and names it.
Examples are an all-fabric placement, a datapath clock other than 50 MHz, and a TDM bus that needs a clock of its own.
For a configuration in `configs/` the RTL includes the entity's shape from `hdl/common/gen/adp_shape_defaults.svh`.
The build stops when that shape is another configuration's.

| Configuration in `configs/` | Result |
|---|---|
| `endstation_ax7101_1x1_tdm8` | builds |
| `endstation_ax7101_8x8` | refused: its TDM32 bus needs a clock of 98.304 MHz |
| `endstation_arty_current`, `endstation_arty_4x4`, `endstation_arty_8ch` | refused: the entity has another shape |

A configuration outside `configs/` brings its own shape.
Vivado has built no other shape than that of `endstation_ax7101_1x1_tdm8`.
[`milan_zynq_config.py`](../../sw/litex/milan_zynq_config.py) has the rules.
