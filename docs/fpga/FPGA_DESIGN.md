# FPGA design reference - every module in `hdl/`, and how they compose

This page describes the all-fabric placement, built and gated behind its switch.
The split placement ships since the flip (#665 S13).

The processor leaves only after the full qualification (NFR-SCOUT-02).
The [split contract](../ARCHITECTURE_HW_SW_SPLIT.md#1-ownership-rule) defines the transition and end state.


The complete map of the gateware: what each RTL module does, its interfaces
and clock domain, which harness verifies it, and where its detailed doc
lives. Companion pages: [../integration/INTEGRATION_GUIDE.md](../integration/INTEGRATION_GUIDE.md)
(the outside of the boundary), [../reference/REGISTER_MAP.md](../reference/REGISTER_MAP.md)
(the CSR ABI), [DATAPLANE_WALKTHROUGH.md](DATAPLANE_WALKTHROUGH.md)
(stage-by-stage datapath prose), and
[../design/TRACE_LOGGING.md](../design/TRACE_LOGGING.md) (the in-fabric
observability surface).

**Where the control plane went (2026-08-13).** The IEEE 1722.1 / SRP control
plane of this device is [`hdl/milan/KL_pp_shadow.sv`](../../hdl/milan/KL_pp_shadow.sv),
which wraps the pinned `protocol-processor` submodule and is instantiated
**unconditionally** by [`hdl/milan/milan_datapath.sv`](../../hdl/milan/milan_datapath.sv) —
no parameter, no fallback, no shadow arm. It owns ADP, ACMP (talker and
listener) and SRP, and publishes a class-D wire face the fabric consumes every
clock (bind record, talker declaration, SRP reservation/slope/domain). MAAP
stays in `hdl/` (`KL_maap` + [`hdl/milan/KL_pp_maap_shim.sv`](../../hdl/milan/KL_pp_maap_shim.sv))
because the shipping integration disables the processor's internal `KL_pp_maap`
engine with `cfg_maap_internal_i = 0` and selects the fabric allocator. This repository's own ADP
advertiser and parser, the whole AECP/AEM engine, both ACMP engines and the
lwSRP applicant are **deleted** — the *ieee17221/aecp*, *ieee17221/acmp* and
*ieee8021q/srp* directories no longer exist. `adp_tx_arbiter.sv` survives: it is a
generic 2-in/1-out AXIS packet merge the data lane uses too.

**The AECP surface that comes with it serves the processor's declared command
inventory, including READ_DESCRIPTOR and GET_COUNTERS.** The
responder is the processor's AECP uCPU, inside the submodule and reached through
the same wrapper. `READ_DESCRIPTOR` (0x0004) returns `SUCCESS` with
`configuration_index`, the reserved field and the descriptor, `NO_SUCH_DESCRIPTOR`
on a locate miss and `BAD_ARGUMENTS` on a bad configuration index — both error
paths carrying the IEEE 1722.1 Section 7.4.5 4-byte `{descriptor_type,
descriptor_index}` stub. Implemented operations use their command-specific
behavior; unsupported opcodes and message types get the conformant fallback.
`IDENTIFY_NOTIFICATION` as a *command* is
`BAD_ARGUMENTS`; a command for another `target_entity_id`, and any AECP response
arriving as input, are freed, counted and left unanswered. The exact implemented
inventory and remaining mandatory gaps are recorded in the current Milan v1.2
audit.

**An echo is not an implementation**, and this tree carries the consequences in
RTL. Commands outside the processor's implemented inventory still use the
fallback. Name access and the mandatory stream-format and stream-info setters
are served, as are command-driven and root-observed Table 5.22 notifications
and the departing-controller monitor. Saved-state persistence is partial
(bindings, the scalar settings since processor pin `d352bbaa` and the
channel maps since #637; the parent has not adopted the names' writer), and
commands outside the declared
inventory remain absent. Live audio-map mutation is implemented. A
stated capability boundary from an informed decision, not a regression and not a
temporary blip. Section 1.2 names what it costs module by module.

These repeated claims are checked against the
[Milan feature status ledger](../reference/MILAN_FEATURE_STATUS.md):

<!-- milan-feature-status:start -->
| Feature ID | Status | Canonical value |
|---|---|---|
| `aem.served-command-set` | `implemented` | - |
| `aem.mandatory-missing-set` | `implemented` | - |
| `crf.media-clock-consumption` | `implemented` | - |
| `state.nonvolatile-persistence` | `partial` | - |
| `notifications.change-events` | `implemented` | - |
<!-- milan-feature-status:end -->

**Where the descriptors come from.** `milan_datapath` exposes a read-only
descriptor-memory master (`o_desc_mem_*` / `i_desc_mem_*`) that the SoC bridges
to DRAM at the compile-time `PP_DESC_BASE_P` — no base register, no runtime
relocation. The end-station builder generates `aem_desc.bin`, `aem_desc.json`,
and `aem_desc.map` from the selected configuration. Bare-metal firmware verifies
the generated image identity and copies it from QSPI before entity enable. A missing or
invalid image still answers `BAD_ARGUMENTS`; `NO_SUCH_DESCRIPTOR` means a valid
image lacks the requested descriptor. The store never hangs on a failed read: a
4096-cycle watchdog abandons a stalled burst and covers the request handshake.

## Contents

- **[0. Global conventions](#0-global-conventions)** -- The four rules every module obeys: 64-bit big-endian AXIS (wire order *is* memory order, so the CPU never byte-swaps), AXI4-Lite CSR decoded in 0x100 groups, house style, no vendor primitives. Also flags one relic -- the `AXIS_TDEST_WIDTH 2` define is dead outside the legacy xsim TBs.
- **[1. Top level - one datapath boundary](#1-top-level---one-datapath-boundary)** -- The MAC-less fabric boundary and its TX/RX pipeline. Product traffic comes from fabric media and protocol engines; the retained classifier/queue chain has an inactive input.
- **[2. Module inventory (from the RTL banners; refreshed 2026-08-13)](#2-module-inventory-from-the-rtl-banners-refreshed-2026-08-13)** -- Every module in `hdl/`, one row each, grouped by directory, with descriptions lifted from the RTL banners. It states no total on purpose: the live count belongs to the generated matrix, and `ls hdl/` is the authority.
- **[3. Clock domains & CDC](#3-clock-domains--cdc)** -- Locate the reference clock map and distinguish the PHC alias from the physical Ethernet clock.
- **[4. What is \*not\* in hdl/ (and where it lives instead)](#4-what-is-not-in-hdl-and-where-it-lives-instead)** -- The external MAC, descriptor image, trace tooling, and CPU/SoC integration.
- **[5. Per-module doc regeneration](#5-per-module-doc-regeneration)** -- How the `hdl/**/doc/*.md` pages are produced, which three are hand-written exceptions, and the current list of modules with no page at all. Tie-break rule if a page lags: the RTL wins.

## 0. Global conventions

* **AXIS:** 64-bit `tdata`, 8-bit `tkeep`, `tlast`, and `$clog2(NUMBER_OF_QUEUES)`
  = **3**-bit `tdest` where routed (`traffic_controller_802_1q`, since the queue
  count went to 6); big-endian byte order (wire order == memory order, so the CPU
  never swaps). The `` `AXIS_TDEST_WIDTH 2 `` define in
  [`hdl/common/parameters.svh`](../../hdl/common/parameters.svh) is a relic referenced only by the legacy xsim TBs
  — the live path derives the width from the queue count.
* **CSR:** AXI4-Lite, 16-bit offset (64 KB window), 32-bit data, decoded in
  `milan_csr` in 0x100 groups.
* **Style:** SystemVerilog, `` `default_nettype none ``, `//!` documentation
  comments on every generic/port/signal, named `always_*` processes.
* **No vendor primitives** - see
  [Section 2 of ../integration/PORTING_GUIDE.md](../integration/PORTING_GUIDE.md#2-what-is-and-is-not-xilinx-specific-in-the-rtl---the-full-inventory) for
  the audited inventory of the few vendor-*attributes* that remain.

## 1. Top level - one datapath boundary

| Wrapper | File | Host | Contains |
|---|---|---|---|
| `milan_datapath` | [`hdl/milan/milan_datapath.sv`](../../hdl/milan/milan_datapath.sv) | LiteX RISC-V SoC (and the Verilator/Yosys flows) | everything below, MAC-less and PS-less - **the integration boundary** |

Pipeline (identical in both wrappers):

```
TX: fabric sources (AAF talkers ► crf_dp_mux ◄ CRF talker; KL_pp_shadow + KL_maap
    ► ctl_tx_mux ► ctl_ifg ► gptp_ctl_mux ◄ gPTP plane) ──► adp_tx_mux ──► MAC
    (no classifier/queue/shaper chain and no ptp_ts_top TX stamper since
    0x0002_0056: their only source was the transmit path that #259 removed;
    KL_gptp_gmii_launch observes the MAC's own transmit stream and reports
    every launched gPTP frame back to the plane's ledger)
RX: MAC ──► rx_axis_from_mac ─┬─► rx_mac_filter(TCAM) ───► KL_pp_shadow (a pure
                              │      monitor of the post-filter stream: classify
                              │      first, control frames only, then 1 B/clk into
                              │      the protocol processor) and KL_gptp_shadow
                              └─► avtp_stream_parser ► stream table ► RX monitor
                                  ► depacketizer ► PCM route ► render map / DAC / TDM
PHC: ptp_csr_sync ◄─► timestamp_counter ──► ptp_now to every talker, tap and the plane
```

**No product packet source traverses the classifier, queues, or CBS.**
The fabric engines merge in *after* that inactive chain, and the RX media path taps
*before* the dest-MAC filter. Hop-by-hop, with the CSR to read at each stage:
[DATAPLANE_WALKTHROUGH.md](DATAPLANE_WALKTHROUGH.md).


### 1.1 TX audio chain as composed on main (2026-07-25 merge round)

```mermaid
flowchart LR
    ADC[I2S / TDM capture front-end] --> CM{{chmap capture mux\nCHMAP_CTRL 0x900}}
    TONE[tone / accepted-RX loopback] --> CM
    CM --> PKT[KL_aaf_packetizer] --> MERGE[fabric traffic merge] --> MAC[MilanMAC + PTP stamp] --> WIRE((wire))
    WIRE --> RX[classifier + depacketizer] --> ROUTE[KL_pcm_route\nRENDER / reserved]
    ROUTE --> LPF[KL_pcm_lpf] --> I2S[KL_i2s_playback]
    RX -. accepted-beat clone .-> XBAR[chmap render xbar] --> TDM[KL_tdm_render_master / KL_tdm_render / mapped I2S out]
```

With `chmap_enable=0`, the physical capture pair drives the packetizer
bit-identically. Listener routing remains entirely in fabric; the route word's
low bit is reserved and only RENDER selects an output.

### 1.2 The TX arbiter cascade, and what the AECP boundary costs

The trunk used to be **eight** `adp_tx_arbiter` muxes, because five independent
control sources (AECP responses, ACMP talker answers, ADP advertisements, lwSRP
MRPDUs, ACMP listener probes) each needed a merge step. The protocol processor
emits ONE byte stream for every protocol it owns and arbitrates internally, so
four of those merges lost their second source and went with the planes that fed
them, and the shaped CPU lane that `aaf_final` merged is gone too.
`A_TXARB_DIAG` (`0x784`) supervises the remaining muxes, LSB first:

| lane | mux | merges | watchdog |
|---|---|---|---|
| 0 | `ctl_tx` | `KL_pp_shadow`'s packed TX + `KL_maap` → the control lane | 2^18 |
| 1 | (none) | tied off: `aaf_final` is gone, and the AAF talkers head the data lane | - |
| 2 | `crf_dp` | the AAF talkers + `KL_crf_tx` (data lane, gasket-free, where a class-A stream belongs) | 2^16 |
| 3 | `adp_tx` | the MAC boundary: the class A data lane + the gPTP and control lane | 2^19 |
| 4 | `gptp_ctl` | the gasketed control lane + the gPTP plane; built with the plane only | 2^18 |

Lane 1, lane 7, the locked and stall bits of lane 5, lane 6's stall bit and,
without the gPTP plane, lane 4 read a **structural zero**: there is no arbiter there, as
opposed to one that happens never to have locked. Lane 5's abort bit (bit 13)
is the control lane's frame FIFO: it sets when the FIFO drops a frame longer
than its 256 beats (#1115), which its elaboration check makes unreachable.
Lane 6 is the MAC's lower-frame gate (#1118). Its abort bit (bit 14) sets
once when a lower frame has held the gate for its timeout without its end, a
frame the MAC lost, and when a reset of the MAC's system side alone ends (the
quarantine below); its locked bit (bit 6) reads 1 while the gate stays closed
after either. The timer never opens the gate, and class A is never gated: only
gPTP and control wait. A frame is lost without a reset when the MAC's loopback
(`milan_mac_loopback`) diverts it. The gate cannot tell whose end it sees.
After a lower frame is lost, the next frame end, of any class, that finds
zero counted ahead opens it, and each lost frame leaves the count one high:
every later lower frame holds the gate that many ends beyond its own, until a
guard-on reset (LINK_CTRL[1] with LINK_CTRL[2] = 0). On the
Arty's MII MAC the timeout, 10.94 ms, is past the 2^18 windows of `gptp_ctl`
and `ctl_tx` (5.24 ms): when a lower frame waits refused at one of those merges
for a whole window, its stall bit sets before lane 6's abort and together they
report one lost frame; with both merges idle only lane 6 reports it. The
old numbering was 0 `aecp_acmp`, 1 `ctl_tx`, 2 `srp_ctl`, 3 `lstn_ctl`, 4
`maap_ctl`, 5 `aaf_final`, 6 `crf_dp`, 7 `adp_tx`; **anything decoding `0x784` by those
numbers reads the wrong mux.** The stagger is deliberate where two merges share
an open frame (`crf_dp` and `gptp_ctl` below `adp_tx`): an abandoned source
starves every downstream mux on the same cycle, so equal windows would each
inject their own close beat and put a runt on the wire per level. `ctl_tx`
shares no open frame with `gptp_ctl`: the frame FIFO between them passes a
frame only once its last beat is in, so their windows may be equal.
A window does not limit how long a frame may wait. Its counter starts again at
every beat that the mux hands on, so it sees only a stretch without one. Each
window is over the longest such stretch that legal traffic makes, with the MAC
holding its whole buffer E when the stretch starts (93 us at 1 Gb/s, 932 us at
100 Mb/s), so legal traffic sets no stall or abort bit. `tb/verilator/adp_tx/sim_trunk.cpp`
grades this from the built windows for `adp_tx`, `gptp_ctl` and `ctl_tx`, but
not for `crf_dp`:

| mux | window | stretch at 1 Gb/s | at 100 Mb/s | margin, 1 Gb/s / 100 Mb/s | what makes the stretch |
|---|---:|---:|---:|---:|---|
| `adp_tx` | 10,486 us | 93 us | 932 us | 10,392 / 9,553 us | the MAC refuses only while it is full; nothing enters, and E drains |
| `crf_dp` | 1,311 us | 114 us | 1,071 us | 1,196 / 239 us | E, the line time of a maximum frame, one CRF frame, and their hand-over |
| `gptp_ctl` | 5,243 us | 111 us | 2,097 us | 5,132 / 3,146 us | a refused first beat waits at most the gPTP bound, since every frame that it lets past is a beat handed on |
| `ctl_tx` | 5,243 us | 132 us | 2,355 us | 5,110 / 2,888 us | the frame FIFO is full: the control bound of the frame at its head, and the gasket's 512 cycles |

The last two count the class A work that is pending when the stretch starts. A
frame that is already open waits less: behind the FIFO every source sends one
beat a cycle, so only the MAC refuses, for at most E. A refused beat keeps
`tvalid` high, so a window closes a frame only for a source that goes silent in
the middle of it. The lower-frame gate (#1118)
shortens the stretches and changes no window. The longer windows change only
when a stall is reported and when an abandoned frame is closed: 5.2 ms after
its last beat at `gptp_ctl` and `ctl_tx`, 10.5 ms at `adp_tx`.

Every mux is **strict priority at frame boundaries** (#1106, IEEE 802.1Q-2022
8.6.8.1): when both inputs present a first beat, the instance's `HI_SRC_P`
input is granted, and a frame in flight is always finished first. The order is
class A (AAF, CRF), then gPTP, then MRP, then ATDECC and MAAP. `adp_tx` puts the
class A lane first, `gptp_ctl` puts gPTP before the control lane, and `ctl_tx`
puts the processor's stream (MRP and ATDECC) before MAAP. AAF and CRF are both
class A; `crf_dp` puts CRF first, which costs an AAF PDU at most one 60-octet
CRF frame (CRF sends one per 2 ms). The bound the lower lanes keep under the
maximum admitted class A load (75% of the port) is derived below, in "How long
a gPTP or control frame waits". A gPTP frame is eligible once its
first beat is valid at `gptp_ctl`, a control frame once it is through the
control lane's frame FIFO and the IFG gasket, and either is served when the MAC
takes that beat. The frame FIFO (#1115, 256 beats, one RAMB36) stores each
control frame whole after `ctl_tx`, so a control frame holds the trunk for its
beats, one a cycle, and not for its packer's fill of one octet a cycle.
The MAC's lower-frame gate (#1118, `KL_mac_tx_gate.sv`) lets a gPTP or
control frame start at `adp_tx` only once the lower frame before it has left
the MAC, counted from the MAC's frame-end toggle. Its contract: at most one
lower-class frame is inside the MAC at any time, so class A waits behind at
most one lower frame, the non-preemptive one-frame interference of strict
priority (IEEE 802.1Q-2022 8.6.8). A lower frame that starts behind class A
does not delay that class A, so it is allowed; class A frames in the MAC
never close the gate. Its count resynchronises only on a MAC proven empty:
while the link guard holds both of the MAC's sides in reset, which every
episode with the guard on does. It is closed through the guard's reset and,
on the GMII/MII switch build, a flushed frame's discard; it counts nothing
the crossing into the MAC takes in that crossing's own reset, which releases
two clocks after the guard's, and opens on the clock after it. A reset of
the system side alone (LINK_CTRL[1] with the guard disabled) proves nothing
empty: the counted frames it destroyed never end, and the Ethernet side may
send old frames again. So the gate goes into quarantine: from that reset's end
it is closed for the lower classes, with bits 6 and 14 of lane 6 set, whatever
ends the MAC reports, until a reset with the guard on (LINK_CTRL[2] = 0, then
LINK_CTRL[1]). Its timer never opens it (lane 6 above). The bound counts that
one lower frame, the gate's opening after it, and the class A still queued from earlier intervals,
which is none at 1 Gb/s. A gPTP frame starts within 111 us at 1 Gb/s and
2,097 us at 100 Mb/s, a control frame within 122 us and 2,345 us, while the
peer sends at most one Pdelay_Req in 125 ms. Counting the MAC's whole buffer
as backlog, as #1112 did, gave 489 / 494 us and 4,345 / 4,494 us
(`tb/verilator/adp_tx/sim_trunk.cpp` grades both behind the frame FIFO, the
gasket and the gate, under full load, with control filling the MAC first and
with class A released as the gate opens, and class A's wait behind maximum
control frames). The control figure covers the processor and MAAP
together. Inside it MAAP waits for one
back-to-back processor run, which a continuous processor stream can stretch
(#1116). The bound holds at the port rate the shape is built for: no shaper
enforces the admission, so class A past a slower link's rate starves both. MRP
ranks above ATDECC only between these merges; inside the processor and the
split mailbox their own order applies (#1109, #1111).

#### How long a gPTP or control frame waits

A frame waits at most W, the smallest solution of

    gPTP     W = S + D + (floor(W / T) + 1) x 0.75 T
    control  W = S + D + G + (floor(W / T) + 1) x 0.75 T

| Term | What it is | Its size |
|---|---|---|
| T | the class A interval | 125 us |
| 0.75 T | the class A line time that the builder admits in any span of T (IEEE 802.1Q-2022 34.3.1, `bandwidth_limit_pct`); the floor term counts the spans that a wait meets | 93.75 us |
| D | the one lower frame that the gate lets ahead | the line time of a maximum frame (1,542 octets with preamble and gap), its fill of 190 cycles, and the gate's opening after its last octet: 4 cycles to see the frame end, 30 to fill the largest class A frame into an empty MAC, and the grant |
| G | the gPTP frames that a control frame lets past | six frames of at most 90 octets, each with its line time, fill and opening |
| S | the class A still queued from earlier intervals when the wait starts | C - 0.75 T, where C is the smallest solution of C = (floor((C + D) / T) + 1) x 0.75 T |

The sizes of D and G are constants of `tb/verilator/adp_tx/sim_trunk.cpp`. It
makes its bounds from them and measures the waits on the RTL against those, with
a model of the class A traffic. `tb/verilator/ctrl_service_budget/egress_bound.py` reads them there.
Change this table with them.

The six frames of G are what the plane sends in a span shorter than the 125 ms
Sync interval: one Sync, one Follow_Up, one Announce, one Pdelay_Req, and the
Pdelay_Resp with its Follow_Up for the one Pdelay_Req of the peer. Each further
Pdelay_Req of the peer in that span adds two frames.

S is 0 at 1 Gb/s. At 100 Mb/s a maximum frame takes longer than the quarter of
T that class A leaves free, and S is the admission of four intervals. Rounded
up, the bounds are:

| Frame | 1 Gb/s | 100 Mb/s |
|---|---|---|
| gPTP | 111 us | 2,097 us |
| control | 122 us | 2,345 us |

#### After a reset, and against the requirements

The bound after a reset depends on its length. After a recovery whose
crossing reset is still asserted 2^18 clocks after the tear, which every
completed guard episode is, class A and control are prompt and gPTP follows
its unseal. If the reset ends sooner (a manual reset with the guard off, or
an episode cut by LINK_CTRL[2]) and a gPTP frame was in flight at its start,
`adp_tx_mux` stays locked: all transmit, class A included, waits for the
watchdog, 2^18 clocks (5.2 ms) without an accepted beat, and then until the MAC
takes its closing beat. On the fixed-rate images one all-zero 60-octet frame
leaves then, and the gate counts it. On gmii_mii the boundary discards that
frame, and the gate does not count it. gPTP stays held by the plane until the guard is on again, and after a
manual reset with the guard off control waits too, behind the gate's
quarantine, until a reset with the guard on. This is the
one case in which a reset sends a zero frame into a live MAC; the fence
leaves both grants to a watchdog (#1152). Also outside the gate's contract,
and on the fixed-rate images only: a class A frame in flight across the
release leaves as a headless suffix with a good FCS, since talkers are not
held, and the gate counts it correctly. A control packer that resumes after
5.2 ms of silence at `ctl_tx_mux` likewise has its suffix stored and sent
whole as a headless frame with a good FCS (#1153). So does, on the fixed-rate
images, a control frame in flight across a whole guard-off or cut reset that
is shorter than the frame (at most 190 beats); a completed episode cannot do
that (#1153).

The bounds against the requirements they serve. A gPTP frame queued behind the
plane's other frames waits within the control figure, since G already counts
them. The figures end where the MAC takes the frame's first beat; the frame is
launched after what the MAC already holds, class A only, at most its whole
buffer E (93 us at 1 Gb/s, 932 us at 100 Mb/s), so the gPTP rows count
0.22 ms and 3.28 ms to launch. Egress timestamps do not move with the wait: t1 and t3 are
the frame's launch as `KL_gptp_gmii_launch` observes it at the MAC's transmit
interface, after every queue (`KL_gptp_txret`, IEEE 802.1AS-2011 8.4.3).

| Requirement | Limit | 1 Gb/s | 100 Mb/s |
|---|---|---|---|
| Pdelay_Resp turnaround, t3 - t2 | the comparison ruled for this project: the larger of 15 ms (Milan v1.2 4.2.6.2.6) and half the request interval | 0.22 ms and the plane's response time (11.0 to 13.4 us, the observed maxima of #117): pass | 3.28 ms and the same: pass |
| Pdelay_Resp_Follow_Up after the request | before the next request (IEEE 802.1AS-2011 11.2.15.1.4, Figure 11-8); the interval is 1 s nominal, 900 ms at least (Milan v1.2 Table 4.1) | two waits, within 0.5 ms: pass | within 6.6 ms: pass |
| Sync spacing | 112.5 to 187.5 ms (Milan v1.2 Table 4.1), a receipt timeout of three Sync intervals, 375 ms (IEEE 802.1AS-2011 10.6.3.1) | released every 125 ms, each at most 0.22 ms late: 124.78 to 125.22 ms, pass | at most 3.28 ms late: 121.72 to 128.28 ms, pass |
| Follow_Up after its Sync | before the next Sync, 112.5 ms at least (Milan v1.2 Table 4.1); Milan v1.3 Table 4.2 gives the receiver's Follow_Up timeout no minimum (#1086) | within 0.5 ms: pass | within 6.6 ms: pass |

A control record's deadline follows from the bound its commit is held to.
[`wire_rows.py`](../../tb/verilator/ctrl_service_budget/wire_rows.py) writes
this table from the tree's own figures, and the flip check refuses any other
(#1121):

<!-- wire-rows:start -->
| Requirement | Limit | Bound at the commit | 1 Gb/s | 100 Mb/s | Guaranteed, by every source: 1x1/1if | Reported only | Not proved |
|---|---|---|---|---|---|---|---|
| ACMP command to response | 200 ms (Milan v1.2 5.5.2.3, Table 5.26) | 30 ms | 159 ms left with a token, 154 ms held | 151 ms left with a token, 146 ms held | 29.51 ms: pass | 8x8/1if 56.20 ms; 8x8/2if 72.91 ms | 1x1/2if |
| AECP command to response, ordinary rows | 240 ms; 250 ms at the controller adds 10 ms (IEEE 1722.1-2021 9.3.2.6) | 20 ms | 209 ms left with a token, 204 ms held | 201 ms left with a token, 196 ms held | 13.51 and 14.83 ms: pass | 8x8/1if 22.77 and 20.01 ms; 8x8/2if 45.84 and 21.20 ms | 1x1/2if |
| AECP paced edit to response (R4L) | the same 240 ms | 221 ms | 1 + 221 + 10 = 232 ms | 1 + 221 + 18 = 240 ms | 203.59 ms: pass | 8x8/1if 209.68 ms; 8x8/2if 211.20 ms | 1x1/2if |
| MRPDU of a join timer, split placement | a requested transmit opportunity within JoinTime, at most 240 ms (Milan v1.2 Table 4.3, IEEE 802.1Q-2018 10.7.11); its last octet on the line by then is this project's rule | 52 ms | 180 + 52 + 6 = 238 ms | 180 + 52 + 8 = 240 ms | 33.89 and 48.08 ms: pass | 8x8/1if 79.49 and 194.22 ms; 8x8/2if 108.18 and 509.23 ms | 1x1/2if |
<!-- wire-rows:end -->

The rates' columns add [FR_NFR.md](../reference/FR_NFR.md) 3.4.1's terms: 1 ms
of `T_ingress` with a token, 6 ms held, the bound at the commit and `T_egress`,
from a record's commit in the mailbox to its frame's last octet on the line.
Where a cell gives two rows, AECP's are its ordinary record and a queue's first
notice, and the MRPDU's second counts every AECP notice as the largest legal
one. The sums hold where the commit's bound does:

- **At 1x1/1if** every row is within its bound by every source, which
  `flip_grade.py --check` holds. The paced edit leaves the network nothing at
  its bound and the join timer's MRPDU nothing at 100 Mb/s.
- **At both 8x8 shapes** the rows by every source are reported and not held
  (#872). All but the paced edit's are over their bounds there, so this table
  promises none of them.
- **1x1 with two interfaces** has no row. `ctrl_loop.h` gives it the figures of
  8x8 with two, and nothing proves them for it.

`T_egress` has two figures at each rate, which `egress_bound.py` derives. An
MRPDU's ring is sent first (#1109): 6 ms at 1 Gb/s and 8 ms at 100 Mb/s. Any
other channel's record takes 10 and 18 ms, since it also waits for the records
in every other ring and for the SRP records committed while it waits. Both count
more than the control figure above, which is one frame's wait from the gasket:
they add the frames in the control path's frame FIFO, the one in the packer or
the crossing, the record being read and the SRP ring's own records, each paced
by the gasket and the MAC's gate.

A counters notification that has left the mailbox waits up to 2.9 ms at 1 Gb/s
and 5.1 ms at 100 Mb/s behind the frames in that FIFO. The firmware's 1007 ms
between two of them cover it, so a full second holds on the cable too (#1252).

The figures assume, all of them:

- Class A is within 75 % of the rate the link runs. The builder admits it
  against the board's rate, so a live switch image (#1058) admitted at 1 Gb/s
  and linked down to 100 Mb/s is outside.
- The peer sends at most one Pdelay_Req in 125 ms.
- The mailbox's clock is at least 10/9 of the datapath's (`egress_bound.py`
  checks the configurations).
- No frame is lost, no link guard reset runs and the station MAC address is
  written.
- No MRP participant commits more than three MRPDUs in 270 ms (IEEE 802.1Q-2018
  10.7.11), which `join_grade.py` and `srp_own_leaveall.cpp` test.
- The MAC's own delay from a frame's last beat to its first octet is not in the
  sums and is not measured. A row with no margin leaves nothing for it.

A shipping image built for 1 Gb/s never runs these paths at 100 Mb/s: its MAC
runs at 1000 Mb/s alone, and a 100 Mb/s partner gives link down
([LINK_RATE_FLOOR.md](../limitations/LINK_RATE_FLOOR.md)).

Two losses remain functional; #74 closed CRF media-clock selection.
`media_clk_resolve` decodes `SET_CLOCK_SOURCE` through the shape's clock-source tables.
Since #629 it selects INTERNAL, the CRF input or one AAF input.
Its registered verdicts gate these consumers:

- `KL_mmcm_drp_servo`;
- the `KL_media_grid_align` packet-grid chain;
- the followed source's triggers of IEEE 1722-2016 4.4.4.3 `mr`.

At INTERNAL the servo and the `mr` triggers stay idle.
The grid aligner runs at INTERNAL too since #629 (A2-a).
A PHC-only re-base preserves `mr` ([#602 ruling](https://github.com/kebag-logic/milan-fpga/issues/602#issuecomment-5859297355)).
It adds no MEDIA_RESET under INTERNAL or CRF selection.
Source changes and selected-CRF causes still request restarts.
Each remaining loss has a present but idle module:

1. *(closed by #74 — see above.)*
2. **Presentation-time offset is pinned at the Milan 2 ms DEFAULT** for every
   Stream Output (`SET_MAX_TRANSIT_TIME` is gone). A default, not a zero: 0 ns
   would be a presentation time in the past and every listener would drop every
   frame as late.
3. **Milan Table 5.4 per-STREAM_OUTPUT counters are live.**
   `KL_talker_diag_ctx` is instantiated for every declared AAF output and the
   CRF output. GET_COUNTERS serves the compact five-counter layout, and each
   dirty source reaches the Table 5.22 scheduler through the root's lossless
   descriptor arbiter. The **STREAM_INPUT**
   counters at the `0x6B8` `A_STRMW_CNT` window are unaffected and still live.

One structural note for anyone wiring a board script: the entity enable is now
**either** `PP_CTRL[0]` (`0x920`) **or** the historic `ADP_CTRL.en` (`0x600`
bit 0) — the two are ORed — and `milan_csr`'s `PP_PLANE_P` parameter is gone,
so the `0x920` window is always decoded and `PP_STAT` always carries its `0x5B`
tag. Whichever bit that script uses, the descriptor image belongs in DRAM
*first*: the enable that arrives before the image gives a discoverable,
connectable entity whose every `READ_DESCRIPTOR` misses. The AECP engine's own
counters (commands, responses, drops, locate misses, last status and length,
  image-valid, image-fault) are not in the counter fields at `0x648`, but in the
  processor's side-port snapshot window behind `PP_SPADDR`/`PP_SPDATA`.
  `0x648[16]` is live and reports the processor's entity-lock level;
  `current_config` and the legacy counters remain structural zeros.

## 2. Module inventory (from the RTL banners; refreshed 2026-08-13)

Every `module` in `hdl/`, one row each; descriptions are the modules' own banner
lines. **No count is stated here on purpose** — counts in prose go stale.
[`../traceability/MODULE_MATRIX.md`](../traceability/MODULE_MATRIX.md) is
*generated* from the tree, prints the live total, and is gated for drift by
`gen_module_matrix.py --check`; `ls hdl/` is the ultimate authority. Regenerate
this table whenever `hdl/` changes shape.

### `hdl/common/`

| module | description |
|---|---|
| `KL_link_guard` | resets the Ethernet MAC when a clock of the PHY has stopped, and lets it go when both run again |
| `axis_mux_rr_2in_1out` | round-robin 2-in/1-out AXIS mux |
| `cdc_handshake` | open, FPGA-independent multi-bit value clock-domain crossing |
| `cdc_pair_fifo` | gray-pointer dual-clock FIFO, WIDTH × 2^LOG2D; flags are conservative |
| `cdc_pulse` | open, FPGA-independent single-bit pulse clock-domain crossing |
| `tx_ifg_gasket` | minimum inter-frame-gap enforcer on the MAC-facing TX AXIS (control lane only) |

### `hdl/common/csr/`

| module | description |
|---|---|
| `milan_csr` | the AXI4-Lite CSR block. `PP_PLANE_P` is **gone** — the `0x920` protocol-processor window is unconditional |

### `hdl/common/eth_event_counter/`

| module | description |
|---|---|
| `KL_mac_rmon_events` | Derives the `ethernet_events` pulse vector from a soft MAC's boundary signals (AXIS handshakes, bad-frame flag, FCS/preamble counts) — the block that revived RMON at VERSION `0x0013`. |
| `ethernet_events` | This module instantiates multiple `event_counter` modules, one for each |
| `event_counter` | This module implements a simple synchronous event counter. |

### `hdl/common/eth_event_counter/`

| module | description |
|---|---|
| `KL_mac_rmon_events` | RMON event-pulse synthesiser for the MAC boundary — the block that revived RMON at VERSION `0x0013` |
| `ethernet_events` | top-level event-counter aggregator, one `event_counter` per lane |
| `event_counter` | simple synchronous counter incrementing on an `incr` pulse |

### `hdl/ieee1722/aaf/`

| module | description |
|---|---|
| `KL_aaf_capture_i2s` | physical-interface audio capture front-end (NXN Section 2.1 / P4): the I2S/CDC half |
| `KL_aaf_latency_chain` / `KL_aaf_latency_taps` | per-stage TX/RX latency tap chains (item-11) feeding the `LTAP` CSR group at `0x870` |
| `KL_aaf_packetizer` | shared NxN AAF talker packetizer |
| `KL_aaf_rx_depacketizer` | AAF RX payload extractor for the bound listener sinks: one stored frame, read out once for each input that accepted it, as ceil(`stream_data_length`/8) beats with `tlast` on the last, a non-multiple tail zero-padded; every frame from the Ethernet minimum up, the store taking the tap three cycles late so the monitor's enqueue pulse is in by the frame's end; a frame short of its payload is dropped whole and counted (#948) |
| `KL_aes3_rx` / `KL_aes3_tx` | AES3 / S-PDIF biphase-mark receiver and transmitter (item-4 front-end family) |
| `KL_chan_map_capture` | per-pair-slot TX source multiplexer (NxN capture mux); since #74 its `tdm_dup_cnt_o`/`tdm_skip_cnt_o` junction detector counts the grid slips at the capture holds, and since #617 its TDM bucket hands each walk one whole TDM frame, snapshotted in the media tick's cycle, and the detector counts that walk's own repeated and skipped frames |
| `KL_chan_map_render` | connects any received stream channel to any physical output channel |
| `KL_i2s_feed_mux` | DAC feed selector: the legacy listener render tap, or the render crossbar paced by the 48 kHz media tick |
| `KL_i2s_playback` | plays one received stream on an I2S converter, over a FIFO that takes up the difference of the clocks |
| `KL_lat_history_ring` | per-stage AAF latency HISTORY ring (item-11, DDR3 arm) |
| `KL_media_adv` | fractional-N advance strobe: `adv_o` duty = TICK_HZ / CLK_FREQ_HZ exactly |
| `KL_pair_blend` | two-source capture pair-stream blend (the Arty I2S-beside-TDM shape) |
| `KL_pair_zero_fill` | silence filler for unfed capture pair slots |
| `KL_pcm_lpf` | 2nd-order IIR low-pass (Butterworth fc 20 kHz @ fs 48 kHz) |
| `KL_pcm_route` | NxN fabric-render policy (`{RENDER, reserved}`, lowest-index RENDER wins) |
| `KL_tdm_capture` / `KL_tdm_capture_master` | TDM slave and TDM master audio-capture front-ends (item-4 family) |
| `KL_tdm_render` | TDM slave audio-render front-end (a codec-driven bus) |
| `KL_tdm_render_master` | TDM master audio-render front-end: the sibling that consumes `KL_tdm_capture_master`'s exported bit-clock enables instead of generating a second frame phase, and carries the four-phase render epoch |
| `KL_tone_gen` | 1 kHz / 0 dBFS pilot tone: 48-sample exact-period 24-bit sine table |
| `aaf_talker_i2s` | the original single-stream fabric talker |

### `hdl/ieee1722/avtp/`

| module | description |
|---|---|
| `KL_avtp_common_parser` | AVTP common header extractor (big-endian wire order) |
| `KL_avtp_rx_monitor` | checks and counts the packets of one received stream, frame by frame; for the benches, the product has `KL_avtp_rx_monitor_ctx` |
| `KL_avtp_rx_monitor_ctx` | shared NxN STREAM_INPUT diagnostic-counter engine, **live**, feeding the `0x6B8` `A_STRMW_CNT` window; each input judges a PDU against its own current format, its frame size included (`stream_data_length` = channels x samples_per_frame x sample octets, #948) |
| `KL_media_clock_restart` | the AVTP bit `mr` (media clock restart) for every stream this end station sends |
| `KL_stream_table` | NxN stream-table authority (classification, Section 1.1 of the NxN doc) |
| `KL_talker_diag_ctx` | Milan v1.2 Table 5.4 per-Stream-Output counters, instantiated once per declared AAF output plus CRF when present. Solicited GET_COUNTERS serves its compact five-counter layout; its dirty pulse feeds the root's Table 5.22 descriptor arbiter. Its own suite is `tb/verilator/tkdiag` |
| `avtp_stream_parser` | AVTP stream-id + presentation-time extractor; carries the N-entry match table and reports every matching entry (#948) |

### `hdl/ieee1722/crf/`

| module | description |
|---|---|
| `KL_crf_rx` | Milan CRF Media Clock Input engine (measurement half) -- parses, counts and reports; since #74 its measurements steer the servo chain whenever the CRF source is selected (Section 1.2) |
| `KL_crf_tx` | Milan CRF Media Clock Output engine (talker half), on the data lane |
| `KL_media_clock_hold` | keeps a followed audio clock at its rate and in lock while the time of the talker or of this end station is uncertain. After about 15 s the clock domain loses its lock, but the rate stays until the hold ends (#1335) |
| `KL_media_grid_align` | makes the sample tick of `KL_media_nco` follow the audio interface's frames while a clock source is decoded; `milan_datapath` sets the keep-off to 256 clocks (#617) |
| `KL_media_nco` | the steerable media-clock sample grid -- it follows the physical fsync grid through `KL_media_grid_align` at every source (#74; INTERNAL too since #629, A2-a), and free-runs bit-exact only while the aligner is disengaged |
| `KL_mmcm_drp_servo` | the audio-MMCM recovery ACTUATOR — engaged by the live clock-source resolve since #74; at the INTERNAL power-on state `A_MCSRV_STAT` (`0x8F8`) reads its idle honestly |

### `hdl/ieee1722/maap/`

| module | description |
|---|---|
| `KL_maap` | MAAP (IEEE 1722 Annex B) block claim: probe / defend / announce. This remains the all-fabric allocator while the processor's internal MAAP engine is disabled |

### `hdl/ieee17221/adp/`

| module | description |
|---|---|
| `adp_tx_arbiter` | two-input AXIS **packet** arbiter. The name is historical: it is generic, and the four-mux TX cascade of Section 1.2 is four instances of it |

> The former *ieee17221/aecp*, *ieee17221/acmp* and *ieee8021q/srp* directories
> no longer exist. The AECP/AEM engine, both ACMP engines, the ADP advertiser
> and parser, and the eleven-module lwSRP applicant were deleted on 2026-08-13;
> git history keeps them. ADP, ACMP, SRP **and AECP** are now the protocol
> processor's, reached through
> [`hdl/milan/KL_pp_shadow.sv`](../../hdl/milan/KL_pp_shadow.sv) — the AECP
> responder that answers today is its uCPU, not anything in this tree.

### `hdl/ieee8021as/ptp_timestamp/`

| module | description |
|---|---|
| `KL_ptp_clock_validity` | decides whether the presentation times this end station sends can be trusted, and sets the AVTP bit `tu` |
| `ptp_csr_sync` | CDC between the `milan_csr` register plane and the PHC |
| `ptp_ts_core` | takes the time of each gPTP event frame that passes; the product does not build it today |
| `ptp_ts_top` | the timestamping top level |
| `timestamp_counter` | the PTP hardware clock (PHC): a counter of nanoseconds that can be set, stepped and steered |

### `hdl/ieee8021q/filtering/`

| module | description |
|---|---|
| `rx_mac_filter` | passes or drops each received frame by its destination address |
| `tcam` | small register-based ternary CAM |

### `hdl/ieee8021q/ts/`

| module | description |
|---|---|
| `credit_based_shaper` | IEEE 802.1Q credit-based shaper for one queue; the product does not build it today |
| `traffic_class_map` | chooses the egress queue of a frame by priority, or by the reserved address of a control protocol; the product does not build it today |
| `traffic_classifier` | gives each Ethernet frame the number of its egress queue; not in the product today |
| `traffic_controller_802_1q` | classify → queues → shaper top level |
| `traffic_queues` | per-queue packet buffering + one-hot grant |
| `traffic_shaping_core` | the 802.1Qav shaping core |

### `hdl/milan/`

| module | description |
|---|---|
| `KL_pp_maap_shim` | adapter between this fabric's BLOCK allocator (`KL_maap`) and the processor's per-source ALLOC/RELEASE face — the same block+uid law on both sides |
| `KL_reboot_ctrl` | the end-station reset on the processor's AECP REBOOT request (#787): waits for the saved state to drain and until every frame given to the MAC has reached its PHY (the MAC's `ethtxend_tgl`), holds the PHY in reset and sends the IPROG sequence on the ICAPE2 port the SoC instantiates ([reset design](../design/REBOOT_RESET.md)) |
| `KL_pp_shadow` | **this device's entire IEEE 1722.1 / SRP control plane**: the consumer-side wrapper around the pinned `protocol-processor` submodule (ADP, ACMP talker + listener, SRP, and the live AECP uCPU), its classify-first control-frame tap, its blank-flash NVM responder, the root gather faces used by counters and audio-map reads, and the class-D face republished 1:1. The [current audit](../testing/MILAN_V12_AUDIT_2026-08-16.md) owns the exact served-command inventory |
| `milan_datapath` | the single clean HW/gateware boundary the LiteX SoC ([sw/litex/milan_soc.py](../../sw/litex/milan_soc.py)) instantiates — including the read-only descriptor-memory master (`o_desc_mem_*`) the AECP store fetches the entity model over |

<!-- Count deliberately not stated here: docs/traceability/MODULE_MATRIX.md is
     GENERATED from the tree and prints the live total; `ls hdl/` is authoritative. -->


Each module's authoritative documentation is its own header banner (house
style: `//!` port docs); this table is the index, not the spec.

## 3. Clock domains & CDC

| Domain | Contents |
|---|---|
| `axis_clk` (`cd_milan`: 50 MHz deployed; configurable elsewhere) | Packet processing, CSRs, protocol engines, PHC and gPTP stamps |
| `gtx_clk` (alias of `axis_clk` here) | PHC clock port; not physical GMII GTX |
| `clk_audio_i`, conditional `clk_tdm_i` / external `tdm_bclk_i` | Audio serializers, capture, and media-clock measurement |
| MAC `eth_rx` / `eth_tx` (125 MHz GMII) | LiteEth framing and PHY registers, outside the datapath |
| SoC `sys`, DDR clocks, `idelay` | System interconnect, memory, and clock-control support |

The [clock-domain guide](../litex/CLOCK_DOMAINS.md) owns the detailed map.
It covers resets, aliases, crossings, and actual timestamp boundaries.

`ptp_csr_sync` remains instantiated with identical clock inputs here.
Live PHC consumers rely on that same-clock connection.
Audio paths additionally use pulse, handshake, and asynchronous-FIFO crossings.
The retained `ptp_ts_core` record path is not instantiated.

For portable constraints, read the
[timing contract](../integration/PORTING_GUIDE.md#45-timing-constraints---translate-dont-skip).

## 4. What is *not* in `hdl/` (and where it lives instead)

* **The MAC** - external by design (LiteEth in the LiteX integration).
* **The AECP responder and the entity model it serves.** The uCPU is in the
  pinned `protocol-processor` submodule, behind `KL_pp_shadow`; the descriptors
  are not RTL at all but a flat image in DRAM at `PP_DESC_BASE_P`, fetched over
  `milan_datapath`'s read-only descriptor-memory master. The bare-metal
  firmware copies the generated QSPI image into that window and verifies its
  generated CRC before enabling the entity.
* **Trace capture** is described in
  [TRACE_LOGGING.md](../design/TRACE_LOGGING.md).
* **The CPU/SoC** - [../litex/LITEX_SOC.md](../litex/LITEX_SOC.md).

## 5. Per-module doc regeneration

The `hdl/**/doc/*.md` pages came from the retired legacy documenter and the
in-code `//!` comments (plus a couple of hand-written ones:
[`tcam.md`](../../hdl/ieee8021q/filtering/doc/tcam.md),
[`milan_csr.md`](../../hdl/common/csr/doc/milan_csr.md); the hand-written
`adp_advertiser.md` went with its module). `find hdl -name doc -type d` is the
authority on which directories still carry pages — `hdl/ieee17221/adp/` no
longer does. Current module pages come from the validated HTML reference
([DOC_GENERATION.md](../DOC_GENERATION.md#headless-hdl-reference)) built from
the same `//!` comments; treat the RTL as the source of truth when a legacy
page lags.
`KL_pp_maap_shim` is described in
[MAAP_FABRIC.md](../design/MAAP_FABRIC.md#the-block--per-source-bridge-kl_pp_maap_shim).
Modules with no doc page: `milan_datapath` (its header comments serve instead),
`rx_mac_filter`, `cdc_pulse` / `cdc_handshake`, `ptp_csr_sync`,
`avtp_stream_parser`, `adp_tx_arbiter`, `axis_mux_rr_2in_1out`,
`traffic_class_map`.
