# Entity: ptp_ts_core

- **File:** `hdl/ieee8021as/ptp_timestamp/ptp_ts_core.sv`
- **Spec:** IEEE 802.1AS-2020 8.4.3 (timestamps); IEEE 1588-2019 Table 36 (message types)

**Level:** HDL developer. You should know what a gPTP event message and an AXI stream are.

The core takes the time of each gPTP event frame that passes, and sends it out as a record.
One core serves one direction. The product does not build it today: the gPTP plane takes the times of its own frames.

The ports, the parameters and the format of a record have their texts in the module. This page does not repeat them.

## Contents

- **[How it works](#how-it-works)** -- One frame from its first beat to its record, in four steps.
- **[How to modify](#how-to-modify)** -- What must hold for the clock, the width of a beat and a new field.
- **[Impact and check](#impact-and-check)** -- Who uses the core, and the benches to run.

## How it works

1. **Time.** On the first beat of every frame the core keeps the PHC's time, corrected by `lat_corr_i`.
2. **Fields.** It reads the EtherType, the messageType and the sequenceId from the beats that hold them. Behind a C-tag they come four octets later.
3. **Verdict.** On the last beat it knows whether the frame was gPTP and an event message. If so, time, sequenceId and messageType go into a queue of two records.
4. **Record.** Each record leaves in two beats.

The frame itself is never held or changed.

## How to modify

- **The clock.** `ts_in` must belong to `ts_dst_clk`. A PHC in another clock needs a crossing for the whole number, because a time that comes late can go to the next frame.
- **A time taken at the pins** needs a tap at the GMII/PHY boundary. The core sees only the AXI stream, so it can only add or subtract a measured interval.
- **The width.** The offsets fit beats of eight octets only.
- **The queue** must stay registers. As an array it became distributed RAM, with wrong connections.
- **A new field** needs its beat and its octets among the constants, once without a tag and once with one.

## Impact and check

`ptp_ts_top` builds two cores, one for each direction, and puts their records on one stream.

```sh
make -C tb/verilator/ptp_ts
```
