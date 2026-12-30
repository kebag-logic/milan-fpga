# KL_ctr_change_arb

**Level: Developer · Counter-change arbiter · tells the processor which descriptor's GET_COUNTERS answer changed**

[`KL_ctr_change_arb`](../KL_ctr_change_arb.sv) hands the protocol processor every descriptor whose counters changed,
one per clock, so the processor can send its unsolicited GET_COUNTERS response (Milan v1.2 Table 5.22).
It is instantiated in `milan_datapath` as `u_ctr_arb`, in both control placements.
Its harness is [`tb/verilator/ctr_change_arb`](../../../../tb/verilator/ctr_change_arb/README.md).

## Contents

- **[How it works](#how-it-works)** -- One change traced from its pulse to the processor, with the clock, reset and latency.
- **[How to modify](#how-to-modify)** -- The parameters, where each comes from, and when a change takes effect.
- **[Impact and check](#impact-and-check)** -- What can break, the suites that would see it, and how to undo the move.

## How it works

The sources are one pulse per served STREAM_INPUT, one per STREAM_OUTPUT, one for AVB_INTERFACE 0 and one for
CLOCK_DOMAIN 0. `milan_datapath` takes them from the blocks whose counters its GET_COUNTERS face serves: the receive
monitors and `KL_crf_rx`, the talker diagnostics, and the link and lock edges beside those counters.

Trace one change:

1. On clock n a counter of STREAM_OUTPUT 2 changes, and its talker pulses bit 2 of `tkd_dirty_p_w`.
2. On edge n+1 that source's pending bit is set. A second pulse while the bit is set adds nothing.
3. From edge n+1 the pick, which is combinational, looks at the pending bits from the round-robin pointer upward,
   wrapping. The first one it finds is offered on `pp_ctr_evt_valid_w`, with its descriptor type and index.
4. The processor takes the offer on that clock, with no handshake. On the same edge the source's bit clears and the
   pointer moves to the source after it.

So every source is offered within N clocks of its pulse, where N is the number of sources, and a source that changes
on every clock cannot starve another. The processor reads the counters when it answers, so an absorbed pulse loses
nothing it would report.

The clock is `axis_clk`. `axis_resetn` is asynchronous and active low, and clears every pending bit and the pointer.
The pending bits and the pointer are this module's only state.

## How to modify

The module takes six parameters and gives none a default, so `milan_datapath` names every one:

| Parameter | Meaning | Comes from |
|---|---|---|
| `PP_CTR_SIN_N_C` | the served STREAM_INPUT rows: the AAF inputs, then the CRF input when the shape declares it | `milan_datapath`, from `N_STREAMS` and the generated shape header |
| `ACMP_SRC_C` | the STREAM_OUTPUT rows | the generated shape header |
| `DESC_STREAM_INPUT_C`, `DESC_STREAM_OUTPUT_C`, `DESC_AVB_INTERFACE_C`, `DESC_CLOCK_DOMAIN_C` | the descriptor types | IEEE 1722.1-2021 Table 7-4, as [`KL_query_pkg`](../KL_query_pkg.sv) declares them for the GET_COUNTERS face; `milan_datapath` passes them on |

A new kind of source needs a pending bit, a branch in `pp_ctr_event_pick`, a clear in `pp_ctr_event_next` and a
pointer rule in `pp_ctr_event_queue`, a port, and the matching row in the processor. A shape change takes effect at the
next elaboration. Nothing here is configured at run time.

## Impact and check

The module decides when the processor sends an unsolicited GET_COUNTERS response.
- A lost pulse leaves a controller with stale counters until something else changes them.
- A spurious offer costs one response.
- A wrong type or index notifies the wrong descriptor.

These suites would see it:
- the module harness, `tb/verilator/ctr_change_arb`: five shapes, among them the Arty shape whose two counts differ, a reference model on every clock, and 17 planted defects;
- `milan_dp`, whose benches read the offer at `milan_datapath`'s level (`pp_ctr_evt_*`, `public_flat_rd`). Its `nxn` and `nxn8` legs check that real STREAM_INPUT, CRF input and STREAM_OUTPUT counter changes reach the arbiter, and that two kinds of write do not. Its `qseam` legs fold the offer into their digest on every clock;
- the split placement's face census, `sw/mailbox/census_split.py`, which maps the `ctr_chg_*` fields of `o_ctl_evt` that carry the offer to the controller.

The module's lines were moved out of `milan_datapath` verbatim: each removed line is in this file unchanged and in
order. The `milan_dp` legs pass before and after the move, and the `qseam` digests did not move.
Reverting the pull request that made the module puts the lines back in `milan_datapath` unchanged.
