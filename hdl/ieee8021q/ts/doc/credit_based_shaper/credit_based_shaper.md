# Entity: credit_based_shaper

- **File:** `hdl/ieee8021q/ts/credit_based_shaper.sv`
- **Spec:** IEEE 802.1Q-2018 8.6.8.2 (credit-based shaper algorithm)

**Level:** HDL developer. You should know what a traffic class, idleSlope and sendSlope are.

The shaper decides when one queue may start a frame, so that the queue gets its share of the link and no more.
The product does not build it today. It is kept, with its benches, for a later shaping of the class A streams.

The ports and parameters have their texts in the module. This page does not repeat them.

## Contents

- **[How it works](#how-it-works)** -- What the credit does in each state of the queue, and where the two slopes come from.
- **[How to modify](#how-to-modify)** -- What the model of the bench ties down, and what a new link rate needs.
- **[Impact and check](#impact-and-check)** -- Who would use the module, and the benches to run.

## How it works

The queue has a credit in bytes. It may start a frame while the credit is 0 or more.

| The queue | The credit |
|---|---|
| passes a beat on | falls with sendSlope, counted by the byte, not below loCredit |
| waits while its last frame is still on the wire | stays |
| has a frame and waits | grows with idleSlope, not above hiCredit |
| is empty | goes to 0: at once from above, with idleSlope from below |
| is not shaped (`shaped_i = 0`) | is 0, and the queue may always start |

**The wire is slower than the queue.** A beat of eight octets leaves the queue in one clock, but the wire needs longer. `wire_debt_r` counts the octets that are still to go out, with preamble, FCS, gap and padding.

**The slopes** come from one serial divider. A pass takes 100 clocks and puts both results into use on the same clock. A new idleSlope or link rate counts after 200 clocks at most.

**The delay.** A beat reaches the credit two clocks after it passed. Each beat is counted once, so nothing adds up.

## How to modify

- **The timing of the divider or of the registers** is also in the model of the bench, `tb/verilator/cbs/cbs_ref_model.h`. The bench compares them on every clock. Change both together.
- **A new link rate** needs its divisor in `slope_engine`, its rate in `eng_link` and its octets a clock beside `WIRE_DRAIN_1G_Q16_C`.
- **A clock above 268 MHz** does not fit `SLOPE_DEN1`.

## Impact and check

`traffic_shaping_core` builds one shaper for each queue in `CBS_QUEUES_MASK_P`.

```sh
make -C tb/verilator/cbs             # the shaper against its model
make -C tb/verilator/shaper_core     # with the arbiter of the queues
```
