# adp_tx_arbiter

**Level: Developer · MAC transmit path · merges two frame streams into one, by strict priority, and never holds a dead source**

[`adp_tx_arbiter`](../adp_tx_arbiter.sv) merges two AXI4-Stream frame streams, `s_data` and `s_adp`, into one.
`milan_datapath` uses it for every merge of the MAC transmit trunk; each instance states which class each input
carries. The name is from its first use: nothing in it is specific to ADP.
The trunk is drawn in [`FPGA_DESIGN.md`](../../../../docs/fpga/FPGA_DESIGN.md), section 1.2.

## Contents

- **[How it works](#how-it-works)** -- The grant, the lock, the watchdog's two verdicts and a reset of the MAC.
- **[How to modify](#how-to-modify)** -- The parameters, and what an instance has to state.
- **[Impact and check](#impact-and-check)** -- What can break and the benches that would see it.

## How it works

**The grant.** The arbiter decides at a frame boundary and locks the granted source until its `tlast`, so a frame is
never interrupted. Arbitration is strict priority (IEEE 802.1Q-2022 8.6.8.1): when both sources present a first beat,
the one `HI_SRC_P` names is granted, every time. The other is granted only at a boundary where the higher one presents
nothing, so it waits for the frame in flight plus whatever the higher source sends back to back. The higher source's
own bound is the frame in flight: no frame is cut for it.

The grant is combinational, with no bubble at the start of a frame. In normal forwarding `m_tready` reaches the granted
source only, and the other sees `tready` = 0. The one exception is a source that is being drained after an abort
(`DRAIN_ABORT_P`): it sees `tready` = 1 on its own, whoever is granted. A closed `lo_open_i` hides the lower source's
first beat, and a frame in flight never reads it ([`KL_mac_tx_gate`](../../../milan/doc/KL_mac_tx_gate.md)).

**The lock is supervised.** A granted source that goes silent in the middle of a frame would hold the grant for ever,
and every source behind this mux would be dead with it. Up to three of these stand between a control frame and the one
MAC port (`ctl_tx_mux`, `gptp_ctl_mux` where the gPTP plane is built, `adp_tx_mux`), and two between a CRF or audio
frame and it (`crf_dp_mux`, `adp_tx_mux`). This has happened on hardware: all transmit stopped, receive was perfect,
and no reset reached the lock. A counter runs while the arbiter makes no progress. The clock after it reaches
2^`TO_LOG2_P` gives one of two verdicts:

| When the time has run out | Verdict | What the arbiter does |
|---|---|---|
| the granted source is silent (`tvalid` low) | the source abandoned its frame | pulses `abort_evt_o` and starts one injected zero-data `tlast` beat, which closes the frame; the lock is released when that beat is accepted, not before |
| a beat is presented and refused | the stall is below this mux | pulses `stall_evt_o` alone: a release would not help |

An injected beat that is itself refused for another whole period also pulses `stall_evt_o`. The abort alone would put
the fault in the wrong place.

**What an abort costs.** In normal transmit the MAC computes a valid CRC over the shortened frame. So the closed frame
leaves as a well-formed short frame with a zeroed tail: one malformed frame for each abort, which an AVTP listener sees
as a step in the sequence number. That is the price of a port that does not stay dead.

**A reset of the MAC.** Under `recovery_i` the datapath holds the MAC in reset and refuses beats on purpose. Only the
abort is timed then. The stall timer restarts, that of an injected beat too, so a refusal is timed afresh after the
reset. An abandoned frame is still closed
inside the reset. Its closing beat can be discarded there with the rest, and then no frame leaves for that abort.

## How to modify

- **`TO_LOG2_P`.** A refused first beat may legally wait for the higher classes' bound. Each instance has to keep the
  watchdog above that bound, and states its margin where it is built.
- **`HI_SRC_P`.** Swaps the ranks. The bound of the lower source is then the other class's.
- **`DRAIN_ABORT_P`.** Set it where the source can resume a frame that was closed here: the rest is then swallowed up
  to its `tlast`, and the other input stays usable.
- **The moment of the lock.** The lock follows the first accepted beat, not the first presented one. The comment at
  the lock says why the other choice was withdrawn, and which small deviation from the stream protocol remains.

## Impact and check

Every frame the end station sends passes one or more of these. A wrong grant shows as a class that waits too long, a
wrong lock as an interleaved or a cut frame. `A_TXARB_DIAG` (0x784) holds the lock and both verdicts
([`CSR_REGISTER_NOTES.md`](../../../../docs/design/CSR_REGISTER_NOTES.md)).
The benches are listed in [`README-tests.md`](../README-tests.md):

```sh
make -C tb/verilator/adp_tx
make -C tb/verilator/gptp_txts
```
