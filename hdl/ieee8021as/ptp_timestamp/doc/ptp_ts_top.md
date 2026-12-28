# Entity: ptp_ts_top

- **File:** `hdl/ieee8021as/ptp_timestamp/ptp_ts_top.sv`
- **Spec:** IEEE 802.1AS-2020 8.4.3 (timestamps)

**Level:** HDL developer. You should know what a gPTP event message, an AXI stream and a clock crossing are.

The module is a PTP clock with a timestamp core for each direction. It puts the records of both on one stream.
The product does not build it today: `milan_datapath` has its own counter, and the gPTP plane takes the times of its own frames.

The ports and the parameters have their texts in the module. The format of a record is in `ptp_ts_core`. This page does not repeat them.

## Contents

- **[How it works](#how-it-works)** -- The clock, and the way of a record from a frame to the output.
- **[How to modify](#how-to-modify)** -- What must hold for the two clocks, the width and the FIFOs.
- **[Impact and check](#impact-and-check)** -- Who uses the module, and the bench to run.

## How it works

1. **Control.** `ptp_csr_sync` takes the settings and the commands from `axis_clk` to `gtx_clk`, and brings the time that was read back.
2. **Clock.** `timestamp_counter` counts the time in ns. Both directions use the same number.
3. **Cores.** Each direction has a [`ptp_ts_core`](ptp_ts_core.md). The frames pass through it, and each gPTP event frame gives one record of two beats.
4. **One stream.** Each direction has a FIFO for one record. `axis_mux_rr_2in_1out` takes from them in turn, always a whole record. A third FIFO of the same size stands at the output.

`o_tx_ts_ready` tells that the record of a sent frame is complete. The record can still be in the FIFOs then.

## How to modify

- **The clocks.** The cores read the counter in `axis_clk` without a crossing. So `gtx_clk` and `axis_clk` must be the same clock. Two clocks need a crossing for the whole number first.
- **The width.** The cores build their records with `TDATA_WIDTH`, the rest uses `METADATA_TDATA_WIDTH`. Keep both the same, at 64.
- **The FIFOs.** `DEPTH` of `axis_fifo` counts bytes. 16 bytes are two beats, so one record.
- **The PPS output** (#260) is not here. Its inputs are tied off.

## Impact and check

Only the benches build the module, so a change here reaches no image. The bench to run:

```sh
make -C tb/verilator/ptp_ts
```

The bench sends gPTP frames and other traffic in both directions and compares the records.
