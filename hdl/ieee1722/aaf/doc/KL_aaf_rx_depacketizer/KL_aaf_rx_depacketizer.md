# Entity: KL_aaf_rx_depacketizer

- **File:** `hdl/ieee1722/aaf/KL_aaf_rx_depacketizer.sv`
- **Spec:** IEEE 1722-2016 clause 7 (AAF); Milan v1.2 Table 6.1 and Table 6.2 (base audio formats)

**Level:** HDL developer. You should know what an AVTPDU, a Stream Input and an AXI stream are.

The depacketizer gives out the samples of the AAF PDUs that a Stream Input accepted.
It watches the receive stream and never holds it. It stores each frame whole and reads the payload out once for each Stream Input that accepted the PDU and is not stopped.

The ports and parameters have their texts in the module. This page does not repeat them.

## Contents

- **[How it works](#how-it-works)** -- One frame from the receive stream to the samples of each input, in four steps.
- **[How to modify](#how-to-modify)** -- What must follow when the parser, the frame size or the rule of acceptance changes.
- **[Impact and check](#impact-and-check)** -- Who takes the samples, the timestamp and the counts, and the benches to run.

## How it works

1. **Store.** The frame goes into a store of `FIFO_DEPTH_BYTES`, three cycles behind the stream. At its last beat it is kept only if the monitor has pulsed `pdu_enq_p_i` for it.
2. **Verdict.** `KL_avtp_rx_monitor_ctx` judges the PDU. `pdu_done_p_i` and `pdu_done_mask_i` say which inputs get it: those that accepted it, without the stopped ones. The depacketizer judges nothing itself.
3. **Presentation time.** `hdr_p_o` gives the timestamp at least `PAY_LEAD_CYC_P` cycles before the samples.
4. **Samples.** One AXI-Stream frame for each input, with the input's number in `m_axis_tuser`. The headers are cut off: 38 octets, or 42 behind a VLAN tag.

A frame that finds the store full, or that ends before its payload does, is lost whole. `drops_o` counts it.

The reasons for this order are in [the listener's stream path](../../../../../docs/design/LISTENER_PATH.md).

## How to modify

- **Another register between the parser and the monitor** moves `pdu_enq_p_i`. `ENQ_LAT_C` must follow it.
- **A larger frame** needs a larger store. `milan_datapath` sets it with `DPKT_FIFO_BYTES_C`.
- **A new rule for what is accepted** belongs in the monitor, not here.

## Impact and check

`milan_datapath` builds the module as `aaf_rx_depkt`. The accepted beats go to `KL_pcm_route` and to `KL_render_queue`, which also gets the presentation time and feeds `KL_chan_map_render`; `KL_chan_map_capture` watches the accepted beats for its LOOP source. `pdus_o` and `drops_o` are the two halves of the CSR word `0x6C4`.

```sh
make -C tb/verilator/avtp_rxmon        # behind the monitor, with its planted defects
make -C tb/verilator/aaf_audio_loop    # behind the monitor for one stream
make -C tb/verilator/milan_dp          # in the datapath
```
