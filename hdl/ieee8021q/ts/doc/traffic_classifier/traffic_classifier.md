# Entity: traffic_classifier

- **File:** `hdl/ieee8021q/ts/traffic_classifier.sv`
- **Spec:** IEEE 802.1Q-2018 6.9.1 and 6.9.3 (priority and drop eligible bit of a tag), 6.9.4 (regenerated priority)

**Level:** HDL developer. You should know AXI-Stream and what a VLAN tag is.

The classifier gives each Ethernet frame the number of its egress queue.
The product does not build it today. It is kept, with its benches, for a later shaping of the class A streams.

The ports and parameters have their texts in the module. This page does not repeat them.

## Contents

- **[How it works](#how-it-works)** -- The way of a frame and of its queue number, and why the two always fit together.
- **[How to modify](#how-to-modify)** -- What a new protocol, another bus width and a larger FIFO need.
- **[Impact and check](#impact-and-check)** -- Who uses the module, and the benches to run.

## How it works

A frame comes in on `s_axis` and leaves on `m_axis` without a change.

| Step | What happens |
|---|---|
| the beats come in | they go into a small FIFO, and the first 18 octets also into `eth_header` |
| the header is complete | `traffic_class_map` chooses the queue; the number goes into `tq_mem`, one entry a frame |
| the frame leaves | the first beat waits for the entry, the last beat takes it away |

**The number stays with its frame.** `tdest` is right from the first beat to the last. The first design moved the data by a fixed number of clocks instead. With frames close together, the first beats then had the number of the frame before: see [CBS_DATAPATH_BUG.md](../../../../../docs/findings/CBS_DATAPATH_BUG.md).

**A frame that is too short** ends before its header is complete. It makes an entry too, so that the entries and the frames stay in step. Its queue and its `tuser[0]` mean nothing: the octets of the frame before can stand in the place of the missing ones.

**The drop eligible bit** of the tag leaves on `tuser[0]`. A frame without a tag has 0 there, if its header is complete. `traffic_queues` does not carry the bit on.

## How to modify

- **A new control protocol** is one address more in `traffic_class_map`. Nothing changes here.
- **Another bus width** needs `AXIS_DATA_WIDTH` in `hdl/common/parameters.svh` to change as well. The header buffer has its size from there, and with the parameter alone the fields are read from the wrong place.
- **A larger FIFO** needs a larger `TQ_DEPTH`, and that must be a power of two. A frame can be one beat long, and nothing stops the input when `tq_mem` is full. At 64 bits the FIFO holds 8 beats, and its output registers 2.

## Impact and check

`traffic_controller_802_1q` builds the module, in front of the queues and the shapers.

```sh
make -C tb/verilator/classifier        # frames without a gap, both ways to choose, control frames
make -C tb/verilator/controller_rate   # with queues and shapers
make -C tb/verilator/datapath          # the whole chain
```
