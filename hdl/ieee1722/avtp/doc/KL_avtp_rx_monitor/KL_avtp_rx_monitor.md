# Entity: KL_avtp_rx_monitor

- **File:** `hdl/ieee1722/avtp/KL_avtp_rx_monitor.sv`
- **Spec:** Milan v1.2 5.3.8.10 (counters of a Stream Input), Table 5.6; IEEE 1722-2016 4.4.4 (AVTP header)

**Level:** HDL developer. You should know what an AVTP packet and a Stream Input are.

The module checks each packet of one received audio stream, and counts what it finds. It is for the benches.
The product builds `KL_avtp_rx_monitor_ctx`, which serves all streams. [LISTENER_PATH.md](../../../../../docs/design/LISTENER_PATH.md) describes that one.

The ports have their texts in the module. This page does not repeat them.

The product's report of changed counters is in the [Milan feature status ledger](../../../../../docs/reference/MILAN_FEATURE_STATUS.md):

<!-- milan-feature-status:start -->
| Feature ID | Status | Canonical value |
|---|---|---|
| `notifications.change-events` | `implemented` | - |
<!-- milan-feature-status:end -->

## Contents

- **[How it works](#how-it-works)** -- One packet from the parser to the counters, in four steps.
- **[How to modify](#how-to-modify)** -- What must stay equal to the product's module, and what may differ.
- **[Impact and check](#impact-and-check)** -- The benches that build it.

## How it works

1. **Find.** `avtp_stream_parser` finds the packets of the stream and gives their fields.
2. **Format.** A packet with another format counts in UNSUPPORTED_FORMAT and nowhere else.
3. **Accept.** Any other packet counts in FRAMES_RX. `pdu_accept_p_o` tells `KL_aaf_rx_depacketizer` to take the audio.
4. **Lock and sequence.** The first accepted packet locks. The next eight are not checked for gaps. After them, each gap counts.

The lock ends 100 ms after the last accepted packet, also after an unbind. A new bind sets all counters to 0, an unbind sets none.

**The difference to the product.** This module counts every packet with a fault, so a bench can see a single frame here. The product differs in some counters:

| Counter | In the product |
|---|---|
| SEQ_NUM_MISMATCH, MEDIA_RESET, TIMESTAMP_UNCERTAIN, UNSUPPORTED_FORMAT, LATE_TIMESTAMP, EARLY_TIMESTAMP | the observation intervals in which one came, as Milan asks |
| STREAM_INTERRUPTED | each single one, also two in an interval. 100 ms of silence is one too. Both only while the input is started |
| FRAMES_RX | each accepted packet, as here, but the value changes at the end of an interval |
| MEDIA_UNLOCKED | each single one. An unbind unlocks at once |

## How to modify

- **A rule for accepting a packet** belongs in `KL_avtp_rx_monitor_ctx` first. Then change it here, or say in `fmt_ok` why it differs.
- **The number of channels** differs on purpose. The benches send other numbers than the format has.
- **The clock frequency** gives the 100 ms. A bench can set a small one to save time.

## Impact and check

```sh
make -C tb/verilator/avtp_rxmon        # each counter
make -C tb/verilator/aaf_audio_loop    # talker, parser, this module and the depacketizer
make -C tb/verilator/input_loopback
```

`tsn_fuzz` and `milan_dp` build it too.
