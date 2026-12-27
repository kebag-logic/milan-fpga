<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# The talker's stream path: channel map, sample banks and frames

**Level:** HDL developer. You should know what an AVTPDU, a Stream Output and a media clock are.

Two modules turn samples into AAF frames:

- [`KL_chan_map_capture`](../../hdl/ieee1722/aaf/KL_chan_map_capture.sv), here "the map", chooses for every channel of every talker which sound it sends.
- [`KL_aaf_packetizer`](../../hdl/ieee1722/aaf/KL_aaf_packetizer.sv), here "the packetizer", gathers six samples of each channel and sends the frame.

This page holds the reasons behind both. What each port and register does stands in the modules.

## Contents

- **[How it works](#how-it-works)** -- One media tick from the sound sources to the wire.
- **[The map](#the-map)** -- Why a silent channel is still sent, why a TDM frame moves as a whole, and why the walk has a time limit.
- **[A received stream sent again](#a-received-stream-sent-again)** -- The queues between a listener and a talker of the same device.
- **[The packetizer](#the-packetizer)** -- Why channels cannot change places, whose address a frame has, and what its timestamp says.
- **[How to modify](#how-to-modify)** -- The changes that come up most.
- **[Impact and check](#impact-and-check)** -- Who depends on these modules, and the commands to run.

## How it works

1. A media tick comes once per sample. The map takes one sample from every source and goes through its pair slots, four for each stream.
2. For each slot it looks up the left and the right channel and gives out one pair with the slot's number.
3. The packetizer knows from the number which talker and which channels the pair belongs to, and stores it.
4. After six ticks a talker's bank is full. The packetizer changes to the other bank and sends the full one.

## The map

**A silent channel is sent.** Milan v1.2 5.3.9.1 allows a channel without a source, but 5.3.7.3 still wants the stream.
A talker's first pair starts its stream. From then on each last pair completes a sample, also when a pair before it is missing: the frame then goes out with old samples in its place. So every slot gives out a pair, with zeros where nothing is mapped.

**A TDM frame moves as a whole (#617).** The pairs of a frame arrive one after the other, while the map reads them slot by slot.
Read directly, one sample would mix two frames, and IEEE 1722-2016 7.3.5 wants all channels of a sample from one instant.
Three copies prevent it: one gathers the frame, one holds the newest complete frame, one belongs to the walk.
The third is needed because the next TDM frame begins to arrive while the walk still runs. At 50 MHz its first pair comes 260 cycles after the last one with TDM8, and about 65 with TDM32. With 32 slots and eight looped streams of eight channels the walk takes 866 cycles.
[Talker capture handoff](TIME_SYNC.md#talker-capture-handoff) has the numbers, and how the media clock keeps clear of the moment when the two meet.

**The walk has a time limit.** It must end before the next tick, 1041 cycles later at 50 MHz. The module's banner has the formula. `tb/verilator/chmap_capture` measures the walk against the limit.

**Mapped but not fed.** A received stream that never arrives sounds like a quiet one. Reading the map therefore also gives two bits: whether any channel uses a received stream, and whether a payload has ever come.

## A received stream sent again

A received frame brings six samples of each channel at once. A talker needs one at each tick.
Holding only the newest sample would send it several times and lose the others, so each pair of channels has a queue of 16 samples: one frame's six, and ten against frames that come early or late.

- **A queue starts after the first whole frame.** Taken earlier, the samples would run out while the frame still arrives.
- **An empty queue repeats a sample, a full one loses its oldest.** Both are counted. Clocks that differ cause it, and so does a lost frame.
- **Every queue is emptied at the same pace, mapped or not.** So a channel that is mapped later does not begin with old samples.
- **An unbind empties the queues** of that stream, so nothing old is sent afterwards.
- **A change of the clock can leave a queue nearly empty or nearly full.** The [settle recentre](MEDIA_CLOCK_FOLLOWING.md#settle-recentre) brings it back to the middle (#645). All pairs of a stream act together, so no sample mixes two moments. It is announced and not counted.

## The packetizer

**Channels cannot change places.** A pair's place in the frame follows from its slot. When both banks are full, only the pair that would complete the second one is refused. The bank stays open and the next sample writes over the same places.

**The address of a talker.** Three parts of the device name a stream: the reservation, the answer to ACMP and the frame itself. They must agree, or a listener reserves a stream that nobody sends.
So the frame of talker t follows the same rule as the other two:

| Field | Talker 0 | Talker t |
|---|---|---|
| destination | `dest_mac_i` | `dest_mac_i` + t |
| VLAN | `vlan_vid_i` | `vlan_vid_i` |
| `unique_id` | 0 | t |

Software may write other values into the record of a talker above 0; zero there means "not written". Two things go before the record:

- **The adopted Domain** (Milan v1.2 4.2.7.2.1). All reservations are then made for its VLAN, and a frame on another one would have none.
- **The processor's `stream_id`** (`SID_PP_P`). The processor declares it and changes it after a MAAP conflict.

**The timestamp** is taken at the first pair of a bank, because IEEE 1722-2016 7.5 wants the presentation time of the first sample.
With `LEAD_P` the time base is the moment at which the walk's audio frame passed the media interface. While the capture grid is not live (`live_o` of `KL_media_domain_event`) it is the present gPTP time. The frame can leave only later, so the timestamp adds two terms of Milan v1.2 5.3.7.6 (#773):

- the time that the six samples take, and
- a fixed delay: the fewest whole samples that cover the longest way to the last beat, for a MAC that is ready at every beat. More than 125 us is refused when the design is built.

The talker's max transit time comes on top (5.4.2.9).

**`tu` and `mr`** are taken when the frame starts and stay the same to its end. `tu` is not taken with the first sample: a step of the gPTP time in between has already spoiled the timestamp.

**The number of channels is a parameter, and a wrong one is refused.** The entity advertises a format, and the build compares the two. A rounded number would send another format than the one advertised.

## How to modify

- **A new sound source** takes a free `src` number in the map and rows in `source_table`; `source_row` turns an entry into a row.
- **More channels per stream** need a longer frame and more places for pairs: `MAX_CHANS_C`, and `chn_clamp` for what software writes.
- **Another stage between a full bank and the MAC** changes `PIPE_CYC_C`, and so perhaps the fixed delay. `tb/verilator/capture_coherence` measures it.

## Impact and check

`milan_datapath` connects the sources, the map and the packetizer. `KL_talker_diag_ctx` counts the frames, and `GET_AUDIO_MAP` reads the map.

```sh
make -C tb/verilator/chmap_capture       # the map, alone and with the packetizer
make -C tb/verilator/aaf                 # the packetizer, with its planted defects
make -C tb/verilator/capture_coherence   # the TDM frame and the timestamp
make -C tb/verilator/input_loopback      # the input buffer
```
