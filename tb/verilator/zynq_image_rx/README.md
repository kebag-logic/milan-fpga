<!-- SPDX-FileCopyrightText: 2026 Kebag Logic -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# What the Zynq-7020 image receives without the receive filter

The images for the [Zynq-7020 test board](../../../docs/integration/BOARD_ZYNQ7020.md) have no receive filter.
The control firmware's boot values let the filter pass every frame, and nobody writes an entry into its table.
This simulation shows that the datapath receives the same frames without it.

It builds the datapath three times, with the parameters that the exported image gives it:

- **standard**: the standard image;
- **filtered**: the standard image with the filter put back;
- **test**: the image with the measuring tools.

Each gets the boot values and the same 24 frames, 12 with a pause between them and 12 without.
They go to the station, to two other stations, to everybody and to six multicast addresses.
Some have the mark of a wrong FCS.
One is a stream's frame, so the datapath probes have something to count.

| Check | What it asks for |
|---|---|
| F1 | With the filter every frame arrives, whole, in order and with its error mark |
| F2 | The standard image receives exactly the same |
| F3 | So does the test image |
| T1 | The registers of the latency taps and the datapath probes read 0 in the standard image |
| T2 | In the test image the taps do not all read 0, and neither do the probes |

## Run

It needs the product's LiteX tree and Verilator.

```sh
python3 -B tb/verilator/zynq_image_rx/run.py --build-dir /tmp/zynq-rx
python3 -B tb/verilator/zynq_image_rx/run.py --build-dir /tmp/zynq-rx --self-test
```

The second command also plants a defect for each check.
Exit 0 is a pass, 1 a finding, and 2 means that nothing was judged.
[`test_zynq_image_rx.py`](../../../sw/litex/test_zynq_image_rx.py) runs the first command in the LiteX aggregate.
The [night list](../../../docs/testing/TESTING.md) runs the second one.

## Limits

A fragment of 8 octets or less is the one thing that the two treat differently.
The filter drops it; without the filter it goes on, as in every build without one.
Both readers of the control traffic drop a frame that ends in its first beat.
They are [`KL_ctrl_split`](../../../hdl/milan/KL_ctrl_split.sv) and
[`KL_gptp_shadow`](../../../hdl/ieee8021as/gptp_plane/KL_gptp_shadow.sv).
This simulation does not send such a frame.

It does not look at the loopback lane, the third measuring tool.
[`test_milan_arm_image.py`](../../../sw/litex/test_milan_arm_image.py) checks that only the test image has it.
