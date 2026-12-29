<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# The listener's stream path: verdict, counters and payload

**Level:** HDL developer. You should know what an AVTPDU, a Stream Input and an AXI stream are.

Two modules turn received AAF frames into samples:

- [`KL_avtp_rx_monitor_ctx`](../../hdl/ieee1722/avtp/KL_avtp_rx_monitor_ctx.sv), here "the monitor", judges each PDU for each Stream Input and keeps the inputs' counters.
- [`KL_aaf_rx_depacketizer`](../../hdl/ieee1722/aaf/KL_aaf_rx_depacketizer.sv), here "the depacketizer", stores each frame and gives out the payload to the inputs that accepted it and are not stopped.

This page holds the reasons behind both. What each port and register does stands in the modules.

## Contents

- **[How it works](#how-it-works)** -- One frame from the wire to the render path, with the pulses between the two modules.
- **[The verdict](#the-verdict)** -- What "the current format" includes, and what a refused PDU still changes.
- **[The counters](#the-counters)** -- Which ones count events, which count intervals, and what locks, unlocks and interrupts a stream.
- **[Why the verdict comes before all other work](#why-the-verdict-comes-before-all-other-work)** -- The one deadline of the monitor and what gives way to it.
- **[The table behind GET_COUNTERS](#the-table-behind-get_counters)** -- Why it is one memory with one read.
- **[The two monitors](#the-two-monitors)** -- Where the flat module for one stream differs on purpose.
- **[How to modify](#how-to-modify)** -- The three changes that come up most.
- **[Impact and check](#impact-and-check)** -- Who depends on these modules, and the commands to run.

## How it works

1. The parser matches the frame's `stream_id` on its last beat and names every input bound to it. A bad frame (wrong FCS or too short) matches nothing. One stream may be bound to several inputs (IEEE 1722.1-2021 8.2).
2. The monitor queues the PDU and pulses `pdu_enq_p_o`. At most two PDUs wait while a third is judged. A PDU that finds two waiting is not queued, so its frame is dropped.
3. The monitor reads the input's record, judges the PDU and does the same for the next input. After the last one it pulses `pdu_done_p_o` with the inputs that accepted the PDU.
4. The depacketizer has stored the frame meanwhile. It reads the frame out once for each of those inputs that is not stopped, from the one stored copy. A stopped input counts the PDU but gets no samples.

The MAC knows only at a frame's last beat whether its FCS is right. It marks that beat with `tuser` when the FCS is wrong or the frame is too short (#1035).
Such a frame is dropped whole: no sample, no lock and no count of an input may come from it, and no drop counter takes it for a loss. `STAT_RX_FIFO_BAD_FRAME` counts it.

The enqueue pulse comes three cycles after the last beat: the parser's input register, its registered match and the monitor's own register take one each.
So the depacketizer takes the stream three cycles late. Then the pulse stands beside the frame's last beat, and a frame without it is dropped.

The receive stream never waits for either module.
When the consumer of the payload is slow, the store fills up and whole frames are lost and counted, never a part of one.

## The verdict

A PDU must have the input's current format. Milan v1.2 4.4.2.2 discards any other, and Table 5.6 counts it in UNSUPPORTED_FORMAT.
The comparison covers more than the coding of a sample:

- **The number of channels** is part of the format (Milan v1.2 Table 6.2, #765). A listener that supports several numbers is switched between them with SET_STREAM_FORMAT, which changes the current format.
- **The frame size** is part of it too (#948). All PDUs of a stream have the same number of samples (IEEE 1722-2016 7.3.5), so `stream_data_length` is fixed: channels, times samples, times the octets of a sample.
- **A format without channels or samples** describes no audio. It accepts nothing, not even its equal.

A refused PDU was still received. Its sequence number is kept, so the next PDU in order shows no gap (#775). Nothing else in the record changes.

## The counters

Milan v1.2 5.3.8.10, Table 5.6 has two kinds of counter. Three count events:

| Counter | The event |
|---|---|
| MEDIA_LOCKED | the first accepted PDU after a bind or an unlock |
| MEDIA_UNLOCKED | 100 ms without an accepted PDU, or an unbind of a locked input |
| STREAM_INTERRUPTED | two or more PDUs lost in a row, but not in the first eight PDUs after the lock; or the 100 ms of silence |

- **The lock does not look at the clock.** It says that PDUs of the right format arrive, for every clock source alike. A media clock that has not converged, or a step of the gPTP time, unlocks no stream: Milan v1.2 4.4.2.3 lets the clock run free. The state of the clock is the clock domain's own LOCKED.
- **Only an input that plays can be interrupted** (#762). A stopped input has no playback (5.3.8.7), so its gaps and its silence do not count. The state at the moment of the event decides: a stop or an unbind afterwards does not undo it.
- **An unlock that is still waiting is dropped at the next bind.** The bind clears both lock counters. Counted afterwards, the old unlock would leave MEDIA_UNLOCKED above MEDIA_LOCKED, and Table 5.6 allows only equal numbers or one more lock.

Six counters count the observation intervals in which something was seen: SEQ_NUM_MISMATCH, MEDIA_RESET, TIMESTAMP_UNCERTAIN, UNSUPPORTED_FORMAT, LATE_TIMESTAMP and EARLY_TIMESTAMP.
A verdict only sets a mark. At the end of the interval, at most one second, each mark adds one. A mark that comes before this is written can still join the interval that ended, so two events may count once.

- **MEDIA_RESET counts a toggle of the `mr` bit.** The bit is a level that a talker holds for at least eight PDUs (IEEE 1722-2016 4.4.4.3). The first accepted PDU after a bind only gives the level to compare with: the level before it was another talker's.
- **An overrun of the playback buffer is no MEDIA_RESET.** It is a local matter and has its own counts in the CSR block.

FRAMES_RX counts every accepted PDU, but reaches the record only at the end of an interval (#726).
TIMESTAMP_VALID and TIMESTAMP_NOT_VALID count at the verdict, so their sum can be ahead of it for a moment.

## Why the verdict comes before all other work

The records of all inputs share one block RAM with one read port, so the monitor does one thing at a time.
Its deadline is the frame: while verdicts wait, frames pile up in the monitor's queue, and a third one that waits is lost.
Two rules follow:

- **A PDU interrupts a walk over the counters.** The counter being written is finished and the rest of the list waits in one register. It goes on after the PDU, so every mark still counts once.
- **The two `tv` counts are flip-flops.** They change with every PDU. As a further step of the walk they would delay each verdict.

One thing goes even before a PDU: a count of delivered or lost payloads that is half full. It is emptied in a few cycles and gains at most one per frame, so it can never overflow, however dense the traffic (#948).

## The table behind GET_COUNTERS

`GET_COUNTERS` can ask for any counter of any input (Milan v1.2 5.4.2.25), and the RAM's read port is busy with the PDUs.
So the monitor copies every counter it writes into a second table.

- **One read names the input and the counter.** A distributed RAM has one read port here. A table that gave out all counters of an input at once would need ten.
- **It has no reset.** A reset would turn it into flip-flops: 2,560 of them at eight inputs. The block RAM has no reset either. Both start at zero, and every later word comes by a write to both.

## The two monitors

[`KL_avtp_rx_monitor`](../../hdl/ieee1722/avtp/KL_avtp_rx_monitor.sv) is the older module for one stream. The benches still use it to look at every frame. It differs on purpose:

| | One stream | N inputs |
|---|---|---|
| the interval counters | count frames | count intervals |
| 100 ms of silence | no STREAM_INTERRUPTED | counts it (#762) |
| number of channels, frame size | not compared | compared (#765, #948) |
| sequence number of a refused PDU | not kept | kept (#775) |
| end of the silence | in the exact cycle | asked for at a tick of 1 ms, after 99 to 100 ms; the lock falls a little later, when the monitor serves the request |

## How to modify

- **A new counter** needs a number after 11, so the lists of 12 bits grow (`inc_list_r`, `iv_seen_r`, `iv_res_list_r`). Its word is 16 plus the number. A bind clears the numbers 0 to 9 and the second table copies the same ten: look at every use of `4'd9` and `5'd10`.
- **A new rule for the verdict** goes into `fmt_ok_w`. Give it a planted defect in `tb/verilator/avtp_rxmon/format_mutants.py`.
- **Another register between the parser and the monitor** moves the enqueue pulse. `ENQ_LAT_C` in the depacketizer must follow it.

## Impact and check

`milan_datapath` builds both modules and gives the depacketizer the monitor's pulses.
`KL_counter_query` reads the counters, the CSR group at `0x6B8` shows input 0, and `KL_render_queue` uses the presentation time.

```sh
make -C tb/verilator/avtp_rxmon        # both modules, each with its planted defects
make -C tb/verilator/aaf_audio_loop    # the depacketizer behind the flat monitor
make -C tb/verilator/milan_dp          # both in the datapath
```
