# Entity: KL_i2s_playback

- **File:** `hdl/ieee1722/aaf/KL_i2s_playback.sv`
- **Spec:** Philips I2S, 64 bits a frame, highest bit first, one bit after LRCK; Pmod I2S2 with a CS4344 DAC

**Level:** HDL developer. You should know what an audio frame and a FIFO between two clocks are.

The module plays two channels of the received audio on an I2S DAC, without the CPU. It watches the stream and never holds it up.

The ports and the parameters have their texts in the module. This page does not repeat them.

<!-- milan-feature-status:start -->
| Feature ID | Status | Canonical value |
|---|---|---|
| `crf.media-clock-consumption` | `implemented` | - |
<!-- milan-feature-status:end -->

## Contents

- **[How it works](#how-it-works)** -- One sample from the stream to the DAC, and what the fill of the FIFO does.
- **[How to modify](#how-to-modify)** -- What must hold for the delay, the clocks and the serial line.
- **[Impact and check](#impact-and-check)** -- Who builds the module, and the bench to run.

## How it works

1. **Pairs.** The module takes channel 0 and channel 1 of each frame, 24 bits each. It skips the other channels. The low-pass filter can give the pairs instead.
2. **Main FIFO.** The pairs wait here. The FIFO gives nothing until it holds its target, `SETPOINT_P` pairs. With 0 the target is half of the FIFO.
3. **Crossing.** `cdc_pair_fifo` brings the pairs into `clk_audio_i`. It holds four pairs, and it stays full while the module plays.
4. **Serial line.** Plain dividers make MCLK, SCLK and LRCK. One pair goes out in each frame.

**The delay** is the fill of both FIFOs together. The target and `fill_o` count both. With a target of 16, four pairs wait in `cdc_pair_fifo` and twelve in the main FIFO. During a prefill `fill_o` leaves out the pairs that `cdc_pair_fifo` still holds from before, at most four.

**The fill moves** when the stream and the DAC have different clocks.

- Too slow a stream: the FIFO runs empty. The DAC gets the last pair again, and `underruns_o` counts the frames, also those before the first pair. The FIFO then fills up to the target before it goes on.
- Too fast a stream: the FIFO is full, then the queue of four pairs in front of it. After that new pairs are lost, and `overruns_o` counts the clocks in which that happens.
- `recenter_p_i` comes from `milan_datapath` after a change of the grandmaster. When the fill is within one pair of the target, nothing happens. Otherwise the main FIFO is emptied and fills up to the target again. That is one gap, and the delay is then the same as after the start. While the FIFOs still fill, the request waits, because the fill does not tell the delay yet. The limit of one pair fits a feed of one pair per audio frame, as `milan_datapath` gives it. With several pairs at once the fill moves more, and a recentre may give a gap that was not needed.
- `clk_audio_i` stops: the pairs pile up, and they stay when the clock is back. The delay is then longer until the next recentre (#1278).

## How to modify

- **The delay** follows `SETPOINT_P`, in pairs. `milan_datapath` sets 16. That gives about 333 us at 48 kHz, after the start and after a recentre. [TIME_SYNC.md](../../../../../docs/design/TIME_SYNC.md) counts it.
- **The limits of `converged_o`** are in pairs too. It becomes 1 with less than 12 pairs off the target, and 0 with more than 24. When `SETPOINT_P` is 0, the limits are 64 and 128. With a target of 24 or less, no low fill makes it 0, also not an empty FIFO.
- **The dividers** must stay plain. A divider with a fraction gives a clock that shakes, and the DAC distorts.
- **The serial line.** The first bit goes out at the first fall of SCLK after LRCK has changed. That is the delay of one bit that I2S wants. Do not add another.

## Impact and check

In the product, `milan_datapath` builds the module when `I2SPB_P` is 1. The registers are `I2SPB_STAT`, `I2SPB_TRIM` and `I2SPB_DBG`.

```sh
make -C tb/verilator/i2spb         # the serial line against the samples fed, and the delay
make -C tb/verilator/milan_dp dac  # the delay to the pins in the whole datapath
make -C tb/verilator/mmcm_servo    # underruns and overruns with the clock servo
```
