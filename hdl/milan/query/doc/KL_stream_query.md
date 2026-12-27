# KL_stream_query

**Level: Developer · Stream query · answers GET_STREAM_INFO, GET_AVB_INFO and GET_AS_PATH words**

[`KL_stream_query`](../KL_stream_query.sv) answers the protocol processor's Milan-info reads, one 64-bit word per
beat: GET_STREAM_INFO (IEEE 1722.1-2021 7.4.16, Milan v1.2 5.4.2.10), GET_AVB_INFO (7.4.40, 5.4.2.23) and
GET_AS_PATH (7.4.41, 5.4.2.24). It also judges a proposed format for SET_STREAM_FORMAT (Milan v1.2 5.4.2.7).
It is instantiated in `milan_datapath` as `u_stream_query`, in both control placements.
The change strobes that tell the processor a value moved (Milan v1.2 Table 5.22) stay in the datapath, because they
compare the live values, never this module's registers.
Its harness is [`tb/verilator/stream_query`](../../../../tb/verilator/stream_query/README.md).

## Contents

- **[How it works](#how-it-works)** -- One read traced from the request to the answer, the snapshots and the verdict.
- **[How to modify](#how-to-modify)** -- The parameters, and what a new field or selector needs.
- **[Impact and check](#impact-and-check)** -- What can break, the suites that would see it, and how to undo the move.

## How it works

The processor presents a request: a kind (0 stream info, 1 AVB info, 2 AS path), a descriptor type and index, a
selector and an ordinal. The processor lays out the response; this module owns every value and every validity flag
it is asked for, because they live in the fabric: the processor's binding and SRP views of each stream, the declared
stream identities, the gPTP values and the clock validator's asCapable.

Trace one read, with the request held and new:

1. Clock 1. The request is on the `pp_gsi_*` ports and `pp_gsi_req_w` is high. Wait is high: the registered copy
   holds the old request. The copy takes the new one at the edge.
2. Clock 2. The flags, the fields and the answer word are computed from the copy. The answer and the first serve flag
   register at the edge.
3. Clock 3. Wait is still high. The second serve flag registers at the edge.
4. Clock 4. Wait is low, and `pp_gsi_data_w` carries the answer. The processor takes the beat.

A change of the request on any clock, in its kind, type, index, selector or ordinal, raises wait on the clock it
appears, and the new beat again takes four clocks. The two registered stages are a timing cut between the processor
and the deep answer muxes.

Two answers are snapshots, so that one response is coherent while the values move:

- **GET_AVB_INFO.** The first request of a GET_AVB_INFO (kind 1, selector 0) captures the SR class priority and VLAN,
  the gPTP grandmaster, propagation delay and domain, asCapable and the link. Its later selectors serve that
  capture, not the live values.
- **GET_AS_PATH.** The first count request (kind 2, selector 0) captures the selected owner's complete path: head,
  count and entries. A path published during the gather selects the next response but cannot splice its entries
  into one already in flight. Entries past the captured count read zero.

Kind 0 selector 15 is the SET_STREAM_FORMAT verdict on the format the processor presents on `pp_gsi_prop_fmt_w`. Bit
0 says the build can serve the format for the addressed row; bit 1 says every channel an audio mapping of that
stream references still exists in it. Anything below 3 is refused by the processor.

- An AAF input accepts its row's declared base at 1, 2, 4, 6 or 8 channels, with the ut bit clear.
- An AAF output accepts exactly its own declared format, because the framer sends that wire shape only.
- A CRF row accepts exactly its own CRF format.
- The channels an input needs come from a rolling scan of the render map, one key per clock, published at each
  wrap. The channels an output needs come from the capture map, which is already keyed by stream and channel.

The verdict also waits while the map restore runs (`amr_rs_run_w`), so none is given while the maps are restored.
The release does not wait for a fresh scan. Up to two passes after it, an input's needed channels can still be those
of the map before (#1208). The wait uses run and not the hold of the maps, because the processor's own restore needs
the verdict before run rises.

For a STREAM_INPUT, the word on `pp_gsi_data_w` is not yet the controller's. The processor owns selectors 5 and 7 and
the failure-code byte of selector 4 (`#508`): the module answers neither selector and leaves that byte zero. The
processor also replaces selector 6's VLAN with all 16 received bits, or zero while the stream is unsettled (`#708`).
While unsettled it also zeroes selector 2's stream_id and selector 4's destination address, and clears the
stream_id, destination address and VLAN validity flags in selector 0.

The clock is `axis_clk`. `axis_resetn` is asynchronous and active low, and clears every register here: the request
copy, the two serve flags, the answer, both snapshots and the scan. The maps, formats and processor views it reads
stay in the datapath.

## How to modify

The module takes thirteen parameters and gives none a default, so `milan_datapath` names every one:

| Parameter | Meaning | Comes from |
|---|---|---|
| `N_STREAMS` | the AAF inputs: the larger of the listener and talker counts | the datapath's parameter, from the builder |
| `ACMP_SINKS_C` | the STREAM_INPUT rows, the CRF input included | the generated shape header |
| `CRF_SNK_IDX_C` | the CRF input's index: `N_STREAMS` when `ACMP_SINKS_C > N_STREAMS`, otherwise 0. A shape with fewer listeners than talkers would fail that comparison even with a CRF input, so it does not elaborate | `milan_datapath`, from the two above |
| `ACMP_SRC_C` | the STREAM_OUTPUT rows, the CRF output included | the generated shape header |
| `CRF_TUID_C` | the CRF output's index, `N_STREAMS` | `milan_datapath` |
| `ASP_SLOTS_C` | the path entries after the head | `milan_datapath`, from the CSR's path port width |
| `ADP_DMAP_IN_KEYS_C` | the render map's keys, one scan step each | the generated shape header |
| `ADP_STRIN_NFMT_C`, `ADP_STROUT_NFMT_C` | each direction's declared formats | the generated shape header |
| `ADP_STRIN_FMT_C`, `ADP_STROUT_FMT_C` | each row's declared format, an array | the generated shape header |
| `ADP_CRF_FMT_C`, `ADP_CRF_OUT_FMT_C` | the CRF input's and output's formats | the generated shape header |

Their pairings with other modules, and what fewer listeners than talkers does, are in
[README-parameters.md](../README-parameters.md#cross-parameter--cross-module-pairings-strict).

A new GET_STREAM_INFO field needs its net as a port, an arm in the answer word for its selector, its validity flag
where the tables name one, and the matching layout in the processor. A new kind needs its own arm in `gsi_answer`,
ahead of the `default` arm that serves GET_AS_PATH, and a capture term if it is a snapshot; the serve match already
compares the kind. A shape change takes effect at the next elaboration; nothing here is configured at run time.

## Impact and check

This module is what a controller reads about a stream, the AVB interface and the gPTP path.
- A wrong flag or field reports a stream's binding, registration or identity wrongly.
- A wrong verdict accepts a format the build cannot serve, or refuses one it can.
- A beat taken early carries the previous request's answer.
- A snapshot taken late mixes two states in one response.

These suites would see it:
- the module harness, `tb/verilator/stream_query`: five shapes, among them the Arty shape with more inputs than
  outputs and one with no CRF row, every row's flags and fields, both snapshots, the verdict, the beat's timing, a
  reference model on every clock, and 29 planted defects;
- `milan_dp`. Its `notify` and `qseam` legs read the face through the processor (`[GSI]`, `[AVB]` and `[ASPATH]`
  lines). The `qseam` legs hold a request while it changes on the accepting edge and fold every beat into their
  digest, and `make gsi-mutants` runs `gsi_mutants.py` after the `notify` leg. 23 of `query_seam_plants.py`'s arms
  and 3 of `gsi_mutants.py`'s plant their defect in this file;
- the publication census, `sw/mailbox/publication_census.py`, which reads this module with the datapath
  (`census_elab.MOVED`) and holds its 15 class-D reads to the processor's answer face.

The module's lines were moved out of `milan_datapath` verbatim: each removed line is in this file unchanged and in
order. The `milan_dp` legs pass before and after the move, and the `qseam` digests did not move. Reverting the pull
request that made the module puts the lines back in `milan_datapath` unchanged.
