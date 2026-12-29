<!--
SPDX-FileCopyrightText: 2026 Kebag Logic
SPDX-License-Identifier: CERN-OHL-W-2.0
-->
# AAF end-to-end latency — where every tap sits (roadmap item-11)

This is deliverable #2 of the AAF-latency-breakdown directive: a picture of
**where in the TX and RX pipeline each latency point is measured**, mapped to
the exact RTL trigger and the CSR that reports it. The measurement engine is
[`hdl/ieee1722/aaf/KL_aaf_latency_taps.sv`](../hdl/ieee1722/aaf/KL_aaf_latency_taps.sv); the register block is
[Section 0x870 of `REGISTER_MAP.md`](reference/REGISTER_MAP.md#0x870-----aaf-per-stage-latency-taps--roadmap-item-11-kl_aaf_latency_taps); the per-sample DDR3 history is
[`LATENCY_HISTORY_RING.md`](LATENCY_HISTORY_RING.md).

All deltas are in **`axis_clk` cycles**.
Seconds equal cycles divided by the configuration's `milan_clk_hz`.
Cycle time is `1e9 / milan_clk_hz` nanoseconds.

<!-- configured-tap-clocks:start -->
| Configuration | Milan clock (Hz) | ns/cycle | Latency taps |
|---|---:|---:|---|
| `endstation_arty_4x4` | 50000000 | 20 | present |
| `endstation_arty_8ch` | 50000000 | 20 | present |
| `endstation_arty_current` | 50000000 | 20 | present |
| `endstation_ax7101_1x1_tdm8` | 50000000 | 20 | present |
| `endstation_ax7101_8x8` | 50000000 | 20 | pruned |
<!-- configured-tap-clocks:end -->

The table follows [`configs/`](../configs/) and is checked by
[`test_clock_contract.py`](../sw/builder/test_clock_contract.py).
Pruned taps report structural zeros, never measured latency.

Each chain follows **one
in-flight frame at a time**: it arms on a stage-0 edge (latching the gPTP
epoch) and takes the next edge at each later stage, so min/last/max
characterise the latency *envelope*, not one threaded frame id.

## Contents

- **[TX pipeline (talker: capture → wire)](#tx-pipeline-talker-capture--wire)** — Flowchart of the three talker hops with their CSR pairs, and the attribution note that matters: `PKT_EOF→MAC_TX` is the arbiter merge chain, **not** a CBS queue — the fabric talker injects after the shaper and never waits for credit.
- **[RX pipeline (listener: wire → fabric render)](#rx-pipeline-listener-wire--fabric-render)** — Same picture for the listener through the selected fabric-render boundary. The final I2S playout stage remains FIFO-fill dominated, so `I2SPB_STAT` characterises it separately.
- **[Tap → trigger → CSR (the authoritative map)](#tap--trigger--csr-the-authoritative-map)** — The lookup table — eight stage edges, each with its literal `milan_datapath.sv` trigger expression and its last/max·min register pair. Also where the 0.5 ms per-stage timeout is defined, which is what stops a dropped frame wedging a chain.
- **[Measured on silicon — TX chain (2026-07-26)](#measured-on-silicon--tx-chain-2026-07-26)** — Real AX7101 numbers: D0 max 125.04 µs is the 6-sample accumulation window, D1 is a constant 110 ns across 65 k+ frames, D2 max 125.29 µs is one class-A interval; 0 timeouts. Worst-case fabric TX ≈ 250 µs against a 500 µs presentation offset, and both halves are protocol-structural — a faster clock does not shrink them. The RX subsection follows here with its own numbers and a saturation caveat.
- **[Reading it live](#reading-it-live)** — The register sequence for a whole-pipeline snapshot and `LTAP_CTRL[0]` clear-and-re-measure. Quote cycle deltas, never rates: `samples`/`timeouts` saturate at `0xFFFF` within seconds on a busy talker.

## TX pipeline (talker: capture → wire)

```mermaid
flowchart LR
    CAP["CAP<br/>pair captured<br/><small>aafcap_pv_w</small>"]
      -->|"D0 · CAP→SOF<br/>0x87C / 0x880"| SOF["PKT_SOF<br/>packetizer first beat<br/><small>aaf_tx_acc &amp; ~inframe</small>"]
    SOF -->|"D1 · SOF→EOF<br/>0x884 / 0x888"| EOF["PKT_EOF<br/>packetizer last beat<br/><small>aaf_tx_acc &amp; tlast</small>"]
    EOF -->|"D2 · EOF→MAC_TX<br/>0x88C / 0x890"| MAC["MAC_TX<br/>frame egress<br/><small>mac_tx_acc &amp; tlast</small>"]
    MAC -.->|"gPTP ns @ CAP"| EP["TX_EPOCH 0x874<br/>TX_INFO 0x878<br/><small>samples · timeouts</small>"]
```

* **CAP → PKT_SOF** (`D0`) spans up to one 6-sample AAF accumulation window —
  the packetizer only starts a frame once it has a full PDU's worth of pairs.
* **PKT_SOF → PKT_EOF** (`D1`) is the packetizer's own serialization time.
* **PKT_EOF → MAC_TX** (`D2`) is the **`adp_tx_arbiter` merge chain + the MAC
  boundary** — *not* a CBS queue. There is no shaper in the shipped trunk at
  all since `0x0002_0056` (the AAF talker heads the data lane at `crf_dp_mux`
  in `milan_datapath.sv`), so its frames never enter a
  queue and never wait for credit; pacing comes from the SRP admission gate
  instead — published by the protocol processor's class-D face since the lwSRP
  engine was deleted (2026-08-13). See
  [`reference/EGRESS_QUEUE_MAP.md`](reference/EGRESS_QUEUE_MAP.md#where-the-fabric-bypasses-all-of-this)
  and [Section 0 of `fpga/DATAPLANE_WALKTHROUGH.md`](fpga/DATAPLANE_WALKTHROUGH.md#0-the-one-thing-to-know-first). Under
  mixed traffic this shared boundary may catch a nearer non-AAF edge, which is
  why the envelope (min/max) matters more than a single sample here.
* The gPTP plane times its own frames independently of this boundary: since
  #360 it takes their LAUNCH from `KL_gptp_gmii_launch` at the MAC's own
  transmit stream (the `ptp_ts_top` TX record stamper is no longer
  instantiated);
  `TX_EPOCH` records the gPTP ns at the CAP edge so the fabric delta and an
  on-wire capture can be reconciled.

## RX pipeline (listener: wire → fabric render)

```mermaid
flowchart LR
    MRX["MAC_RX<br/>frame ingress<br/><small>mac_rx_acc &amp; ~inframe</small>"]
      -->|"D0 · MAC_RX→ACCEPT<br/>0x89C / 0x8A0"| ACC["ACCEPT<br/>AVTP monitor parse+accept<br/><small>avtprx_accept_p</small>"]
    ACC -->|"D1 · ACCEPT→DEPKT<br/>0x8A4 / 0x8A8"| DPK["DEPKT<br/>payload last beat<br/><small>dpkt_acc &amp; tlast</small>"]
    DPK -->|"D2 · DEPKT→FABRIC_RENDER<br/>0x8AC / 0x8B0"| RND["FABRIC_RENDER<br/>selected payload accepted<br/><small>render_acc &amp; tlast</small>"]
    RND -.->|"gPTP ns @ MAC_RX"| EP["RX_EPOCH 0x894<br/>RX_INFO 0x898<br/><small>samples · timeouts</small>"]
    RND -.->|"playout"| I2S["I2S DAC fetch<br/><small>FIFO-fill dominated —<br/>see I2SPB_STAT</small>"]
```

* **MAC_RX → ACCEPT** (`D0`) is classify + stream-table match + the AVTP
  monitor's parse-to-accept verdict.
* **ACCEPT → DEPKT** (`D1`) is the depacketizer draining the accepted PDU.
* **DEPKT → FABRIC_RENDER** (`D2`) is acceptance at the route-selected
  physical-render boundary.
* The final **I2S DAC playout** stage is FIFO-fill dominated (the CDC pair
  FIFO decouples PDUs from DAC frames), so it is characterised by the
  `I2SPB_STAT` fill/converged rails rather than a delta here.
* **Since #632 the render crossbar is fed through `KL_render_queue`**, and
  the chain above stops at that stage's input. From `FABRIC_RENDER` onward the
  delay is not a measured envelope but a LAW: every sample reaches the TDM
  frame pin at its presentation time, the PDU's `avtp_timestamp` plus one
  period per event (IEEE 1722-2016 4.4.4.9, 7.5), inside +/-5 % of Ps when the
  timestamps sit on the domain's frame grid and at the nearest frame
  otherwise. The stage places each event in the row of the frame its
  timestamp names and each interface reads the frame its derived out-lead
  puts at its pins on time. Each event is judged on its own frame: a late or
  too-early event is refused and the PDU's other eligible events are
  presented, and a PDU with such an event is counted once. An untimed PDU is
  not presented and is counted once. The law, its supported range and rules
  are stated in
  [Listener render latency](design/TIME_SYNC.md#listener-render-latency).
  Until #632, `KL_render_setpoint` (#386) held a constant 8 media ticks
  after `ACCEPT` instead. The Arty shapes' I2S DAC keeps its own fill law
  behind the crossbar, out of #632's scope.
  `RENDER_STAT` (`0x8DC`, #443) carries the selected listener's queued lead, idle and convergence.
  Its upper half carries the global saturating count of refused PDUs.
  The [register map](reference/REGISTER_MAP.md#0x8dc-----render-presentation-state) defines selection and field widths.
  An absent stage reads **STRUCTURAL ZERO**, never measured health.
  Refused PDUs and slips do not raise `STREAM_INTERRUPTED`. The silicon figure at the TDM frame pin (the inline tap's
  capture record on the capture server, compared against these fabric taps)
  rides #117.

## Tap → trigger → CSR (the authoritative map)

| # | stage edge | RTL trigger (`milan_datapath.sv`) | delta CSR (last/max · min) |
|---|---|---|---|
| TX0 | CAP (pair captured) | `aafcap_pv_w` | `0x87C` · `0x880` |
| TX1 | PKT_SOF (first beat) | `aaf_tx_acc_w & ~aaf_tx_inframe_r` | `0x884` · `0x888` |
| TX2 | PKT_EOF (last beat) | `aaf_tx_acc_w & aaf_tx_tlast` | `0x88C` · `0x890` |
| TX3 | MAC_TX (egress) | `mac_tx_acc_w & m_axis_mac_tx_tlast` | — (chain end) |
| RX0 | MAC_RX (ingress) | `mac_rx_acc_w & ~mac_rx_inframe_r` | `0x89C` · `0x8A0` |
| RX1 | ACCEPT (monitor) | `avtprx_accept_p` | `0x8A4` · `0x8A8` |
| RX2 | DEPKT (payload last) | `dpkt_acc_w & dpkt_pcm_tlast_w` | `0x8AC` · `0x8B0` |
| RX3 | FABRIC_RENDER (selected payload accepted) | `render_acc_w & render_tlast_i` | — (chain end) |

`TX_EPOCH`/`RX_EPOCH` (`0x874`/`0x894`) carry the gPTP ns latched at the
stage-0 edge; `TX_INFO`/`RX_INFO` (`0x878`/`0x898`) carry `{timeouts, samples}`.
A per-stage timeout (`MILAN_CLK_FREQ_HZ/2000` ≈ 0.5 ms) aborts and re-arms a
stuck token so a dropped frame can never wedge a chain (counted in `timeouts`).

The accept comes after the frame's last beat, because only that beat says
whether the FCS is right (#1035). RX D0 therefore grows with the frame's
length. Before #1035 it ended at the eighth beat, so older readings are shorter.
RX D1 starts there and is shorter now. In simulation, a frame of 29 beats moved
D0 from 12 to 33 clocks and D1 from 64 to 44.

A bad frame (wrong FCS or too short) is dropped. It gives no sample and no delta.
If its end comes before the guard expires, it gives no timeout either. A frame
that is still open then counts as a timeout, even if it is marked bad later.
At 100 Mb/s and above, only a cut frame or one longer than Ethernet allows stays
open for 0.5 ms.

Until a received frame has ended well, no later RX stage counts as its progress.
Such a pulse follows an earlier frame, for example at another input of the same
stream. After its end the chain follows the order of the pulses alone. The
accept of an earlier frame can then still be taken for its own.

## Measured on silicon — TX chain (2026-07-26)

These are historical measurements at the then-configured datapath clock.
Their conversions retain that clock, independent of today's configurations.

Board **AX7101**, flashed gateware `VERSION = 0x0001_000B`, datapath domain
**100 MHz** (10 ns/cycle), talker stream 0 live and paced to the second board,
pilot tone armed. Read straight out of the CSRs above; three independent
windows (since boot, and two `LTAP_CTRL[0]` cleared re-measures) agree.

| stage | min | max | reading |
|---|---|---|---|
| **D0** CAP→PKT_SOF | 1 cycle (10 ns) | **12 504 cycles (125.04 µs)** | the 6-sample AAF accumulation window: 6/48 kHz = 125.0 µs. The max is the *structure* of the packetizer, not a stall; the min is a CAP edge landing on a frame boundary |
| **D1** PKT_SOF→PKT_EOF | 11 cycles (110 ns) | 11 cycles (110 ns) | **constant** — pure serialization of one AAF PDU on the 64-bit datapath; no queueing, no variance across 65 k+ frames |
| **D2** PKT_EOF→MAC_TX | 8 cycles (80 ns) | **12 529 cycles (125.29 µs)** | one class-A observation interval (125 µs). The measurement is solid; the *attribution* is not a CBS slot — this lane bypasses the shaper (see the note above), so the interval comes from the talker's own emission pacing and from the shared MAC-boundary tap catching a nearer edge. Min = a frame handed straight through the merge chain |

`TX_INFO` reported **0 timeouts** in every window (samples saturate at
`0xFFFF`; the 5 s cleared window closed at 31 303 completed TX chains). So
every measured token walked CAP→SOF→EOF→MAC_TX to completion.

**Worst-case fabric TX ≈ 25 044 cycles ≈ 250 µs** (ΣMAX). Read it as an
envelope bound, not one frame's flight time — each chain follows one in-flight
frame at a time, so the three maxima need not belong to the same frame. Against
the **presentation-time offset of 500 µs** this run was measured at, the fabric
talker path accounts for at most half the budget, and both halves of it
(accumulation
window, pacing interval) are protocol-structural: they do not shrink with a
faster clock, only with a smaller `samples_per_frame` or a shorter class
interval.

The current command boundary is checked against the
[Milan feature status ledger](reference/MILAN_FEATURE_STATUS.md):

<!-- milan-feature-status:start -->
| Feature ID | Status | Canonical value |
|---|---|---|
| `aem.served-command-set` | `implemented` | - |
| `aem.mandatory-missing-set` | `implemented` | - |
<!-- milan-feature-status:end -->

**That 500 µs is no longer settable (2026-08-13).** `SET_MAX_TRANSIT_TIME` and
`SET_STREAM_INFO`'s `MSRP_ACC_LAT` sub-command were its only writers, and
neither is implemented. The repository-local AECP engine is deleted, while the
protocol processor's AECP uCPU serves its current command inventory and returns
a conformant `NOT_IMPLEMENTED` echo to these two commands. Every Stream
Output therefore holds the **Milan 2 ms default**, a default and not a zero.
Nothing measured above moves: the taps report fabric transit, not policy. What
changes is the comparison — the same ≈ 250 µs envelope now sits inside a 2 ms
budget instead of a 500 µs one, so the fabric path is a smaller fraction of it
and cannot be tuned back down from a controller.

### RX chain — acceptance status

The RX endpoint now measures through the retained fabric-render acceptance
boundary. Measurements taken from images that ended the chain at an obsolete
packet-copy endpoint do not validate this topology and are intentionally not
carried forward as current results. The digital harness proves the stage walk,
same-cycle cascade handling, clear/re-enable behaviour, and stream-data purity;
the timing capture against the Milan-validated reference peer remains part of
#117.

The companion instrument for diagnosing a non-accepting listener is the `0x8B4`
parser-probe group (the pre-match view — see
[Section 0x8B4 of `REGISTER_MAP.md`](reference/REGISTER_MAP.md#0x8b4-----rx-stream-parser-probe--aprb-avtp_stream_parser--milan_datapath)); the ordered walk is in
[Section 3 of `fpga/DATAPLANE_WALKTHROUGH.md`](fpga/DATAPLANE_WALKTHROUGH.md#3-ingress-a-frame-off-the-wire-reaches-fabric-render).

The chain consumes **same-cycle** stage pulses as 0-cycle hops, so **RX D2
(DEPKT→FABRIC_RENDER) can legitimately read `min = 0`** — the `KL_pcm_route`
pass-through is combinational. A 0 there is a correct measurement, not a
missing sample.

## Reading it live

Use the bare-metal diagnostic transport (or a JTAG AXI master during bring-up)
to snapshot offsets `0x874`, `0x878`, `0x87C`, `0x884`, `0x88C`, `0x894`,
`0x898`, `0x89C`, `0x8A4`, and `0x8AC`. Write `0x3` to `LTAP_CTRL` at `0x870`
to clear and re-enable the measurement before the next capture. Record every
value and the exact image identity in the #64/#117 evidence artifact.

**Quote cycles, not rates.** The delta words are exact cycle counts and are
the honest unit here. A rate derived from an externally timed sequence is not:
transport and command latency make the wall-clock window longer than the
requested interval.
The `samples`/`timeouts` fields also **saturate at `0xFFFF`**, which a busy
talker reaches in seconds. Use them as "did tokens complete / did they abort",
and take timing from the cycle deltas.

The full per-sample time series (not just min/last/max) is streamed to a
DDR3-backed ring and read back through its own CSR window — see
[`LATENCY_HISTORY_RING.md`](LATENCY_HISTORY_RING.md).
