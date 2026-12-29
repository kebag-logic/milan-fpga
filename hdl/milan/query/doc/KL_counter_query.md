# KL_counter_query

**Level: Developer · Counter query · answers GET_COUNTERS words**

[`KL_counter_query`](../KL_counter_query.sv) answers the protocol processor's GET_COUNTERS reads (IEEE 1722.1-2021
7.4.42, Milan v1.2 5.4.2.25), one quadlet per beat, from the counters `milan_datapath` keeps.
It is instantiated in `milan_datapath` as `u_ctr_query`, in both control placements.
The descriptor types it answers for are in [`KL_query_pkg`](../KL_query_pkg.sv), which the change arbiter's
instance in the datapath also reads.
Its harness is [`tb/verilator/counter_query`](../../../../tb/verilator/counter_query/README.md).

## Contents

- **[How it works](#how-it-works)** -- One read traced from the selector to the answer, with the clock, reset and latency.
- **[How to modify](#how-to-modify)** -- The parameters, the package, and what a new counter needs.
- **[Impact and check](#impact-and-check)** -- What can break, the suites that would see it, and how to undo the move.

## How it works

The processor presents a selector: a descriptor type and index, and a word. Words 0 to 31 are the quadlets of the
counters_block, at block byte 4 times the word, and word 32 is the counters_valid mask. Bit n of the mask claims
quadlet n.

Trace one read, with the request held and the selector new:

1. Clock 1. The selector is on `pp_ctr_desc_type_w`, `pp_ctr_desc_index_w` and `pp_ctr_word_w`, and `pp_ctr_req_w`
   is high. Wait is high: the registered copy holds the old selector. The copy takes the new one at the edge.
2. Clock 2. The copy drives the read ports. The stream monitor gets its sink on `aecp_diag_idx_w` and its column on
   `mon_diag_col_o`, and the talker diagnostics get the index on `ctrq_index_o`. Both answer in the same clock. The
   answer muxes pick the quadlet, and at the edge it registers, with the first serve flag.
3. Clock 3. Wait is still high. The second serve flag registers at the edge.
4. Clock 4. Wait is low, and `pp_ctr_data_w` carries the answer, from the counters of clock 3. The processor takes
   the beat.

If the processor changes the selector, wait rises on the clock the change appears, because the live selector no
longer equals the copy, and the new beat again takes four clocks. The processor may change it on the edge that takes
a beat. A request dropped for one clock and raised at the same selector is taken on its third clock. The two
registered stages are a timing cut: the answer muxes are deep, and the processor's gather register is on the other
side of them.

The answer comes from these tables:

| Descriptor | Rows | Quadlets | Mask |
|---|---|---|---|
| STREAM_INPUT, an AAF input | indices below `N_STREAMS` | the monitor's twelve counters, in IEEE Table 7-157's order | `0xFFF` |
| STREAM_INPUT, the CRF input | index `CRF_SNK_IDX_C`, when `ACMP_SINKS_C` is above `N_STREAMS` | `KL_crf_rx`'s ten tallies; quadlets 6 and 7 unclaimed | `0xF3F` |
| STREAM_OUTPUT | indices below `ACMP_SRC_C` | the talker diagnostics' five counters, in Milan Table 5.17's order | `0x1F` |
| AVB_INTERFACE | index 0 | LINK_UP, LINK_DOWN, GPTP_GM_CHANGED (Table 7-158) | `0x23` |
| CLOCK_DOMAIN | index 0 | LOCKED, UNLOCKED (Table 7-160) | `0x3` |

Any other descriptor or index answers zero data under an empty mask, so a controller never gets one object's counters
for another. The monitor's sink index is held at 0 except for a real STREAM_INPUT row, because the monitor clamps an
index it has no context for to sink 0.

The clock is `axis_clk`. `axis_resetn` is asynchronous and active low, and clears the copy, the two serve flags and
the answer. Those are this module's only state: the counters stay in the datapath.

## How to modify

The module takes four parameters and gives none a default, so `milan_datapath` names every one:

| Parameter | Meaning | Comes from |
|---|---|---|
| `N_STREAMS` | the AAF inputs, the monitor's sinks | the datapath's parameter, from the builder |
| `ACMP_SINKS_C` | the STREAM_INPUT rows, the CRF input included | the generated shape header |
| `CRF_SNK_IDX_C` | the CRF input's index: `N_STREAMS` when the shape has one, otherwise 0 | `milan_datapath`, from the two above |
| `ACMP_SRC_C` | the STREAM_OUTPUT rows | the generated shape header |

Their pairings with other modules are in [README-parameters.md](../README-parameters.md).

A new counter needs its store in the datapath, a port here, an arm in its family's `case` and its bit in that
family's mask, and the matching row in the processor. A new descriptor family needs a selector term, a block, an arm in
`ctr_ans_raw_w`, and its type in `KL_query_pkg`. A shape change takes effect at the next elaboration. Nothing here is
configured at run time.

## Impact and check

This module is what a controller reads with GET_COUNTERS.
- A wrong quadlet or mask reports the wrong counter, or claims one that is not kept.
- A wrong guard answers for an object that does not exist.
- A beat taken early carries the previous word's answer.

These suites would see it:
- the module harness, `tb/verilator/counter_query`: five shapes, among them the Arty shape with more inputs than
  outputs, every word of every row and of the indices with no row, the beat's timing, a reference model on every
  clock, and 20 planted defects;
- `milan_dp`. Its `nxn` and `nxn8` legs read real counters through the processor's GET_COUNTERS face (`[CTRS]`,
  `[CTRS-CRF]`, `[CTRS-OUT]`, `[CTRS2]`). Its `qseam` legs hold a request while the selector changes on the accepting
  edge and fold every beat into their digest, and four of `query_seam_plants.py`'s arms plant their defect in this
  file;
- the split placement's face census, `sw/mailbox/census_split.py`, which maps the fields of `o_ctl_ctr_ans` that carry this
  face to the controller.

The module's lines were moved out of `milan_datapath` verbatim: each removed line is in this file or in
`KL_query_pkg` unchanged and in order. The `milan_dp` legs pass before and after the move, and the `qseam` digests did
not move. Reverting the pull request that made the module puts the lines back in `milan_datapath` unchanged.
