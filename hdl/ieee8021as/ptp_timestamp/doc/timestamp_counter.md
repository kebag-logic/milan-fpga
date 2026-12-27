# Entity: timestamp_counter

- **File:** `hdl/ieee8021as/ptp_timestamp/timestamp_counter.sv`

**Level:** HDL developer. You should know what a PTP hardware clock is.

This counter is the PTP hardware clock (PHC). It holds the time in nanoseconds, and the gPTP servo or software steers it.

The ports and parameters have their texts in the module. This page does not repeat them.

## Contents

- **[How it works](#how-it-works)** -- How the time runs, how it is set or stepped, and how the pulse per second stays exact.
- **[How to modify](#how-to-modify)** -- What follows from another clock frequency or another width.
- **[Impact and check](#impact-and-check)** -- Who reads the time, and the benches to run.

## How it works

**Rate.** Each clock adds `incr_i + adj_i`. Both have a fraction of a nanosecond, so the rate can change in very small steps. The first is the length of a clock, the second the correction.

**Set and step.** `cmd_load_i` sets the time and drops the fraction. `cmd_adjust_i` adds an offset once. In the same clock, the set wins.

**Pulse per second.** With `PPS_P`, `pps_o` rises when the time reaches a target.

- Software writes the first target, a whole second.
- Each edge then moves the target by exactly 1,000,000,000 ns.
- The counter steps over the target, so an edge comes less than one step late, and one clock later at the pin. The error does not grow from edge to edge.

## How to modify

- **Another clock** needs another `incr_i`, and another `PPS_WIDTH_CYC_P` for the same length of the pulse. `milan_datapath` computes the second.
- **Another FRAC_WIDTH** changes the meaning of the registers `PTP_INCR` and `PTP_ADJ`, and of every number the servo writes.
- **A new input** must cross into `clk` in `ptp_csr_sync`.

## Impact and check

`milan_datapath` builds the counter once. The gPTP plane and the media clocks read their time from it.

```sh
make -C tb/verilator/ptp             # rate, set, step and the pulse per second
make -C tb/verilator/ptp_sync        # the crossing in front of it
make -C tb/verilator/gptp_shadow     # under the gPTP engine
```
