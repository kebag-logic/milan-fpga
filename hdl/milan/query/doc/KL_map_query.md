# KL_map_query

**Level: Developer · Audio map query · answers GET_AUDIO_MAP words**

[`KL_map_query`](../KL_map_query.sv) answers the protocol processor's GET_AUDIO_MAP reads (IEEE 1722.1-2021 7.4.44,
Milan v1.2 5.4.2.26), one 64-bit word per beat: which stream channel feeds which cluster of a STREAM_PORT_INPUT, and
which cluster feeds which stream channel of a STREAM_PORT_OUTPUT.
It is instantiated in `milan_datapath` as `u_map_query`, in both control placements.
It only reads the maps. The edits (ADD and REMOVE_AUDIO_MAPPINGS), the boot writer and the map restore write them,
and all three stay in the datapath.
Its harness is [`tb/verilator/map_query`](../../../../tb/verilator/map_query/README.md).

## Contents

- **[How it works](#how-it-works)** -- One read traced from the request to the answer, and what makes an entry a mapping.
- **[How to modify](#how-to-modify)** -- The parameters, and what a new selector or a larger map needs.
- **[Impact and check](#impact-and-check)** -- What can break, the suites that would see it, and how to undo the move.

## How it works

The processor presents a request: a descriptor type and index, a page (the command's map_index), a selector and a
record's ordinal. It asks for selector 0 first, the port's number_of_maps. Selector 1 is the page's geometry,
number_of_maps with number_of_mappings, and selector 2 one mapping record. Selector 3 answers zero.

The maps are too wide to search in one clock, so the module walks them, one slot per clock. Trace one read, with the
request held and new:

1. Clock 1. The request is on the `pp_amap_*` ports and `pp_amap_req_w` is high. Wait is high: the registered copy
   holds the old request. The copy takes the new one at the edge, and the walk restarts from slot 0.
2. The walk. Each clock, one entry registers, and the entry of the clock before is judged. If it is a mapping, the
   count rises, and the record is kept when its ordinal is the one asked for.
3. The walk ends one clock after its last slot, and the answer registers at the next edge with the serve flag.
4. Wait falls, `pp_amap_data_w` carries the answer, and the processor takes the beat.

The beat is taken on clock S + 4, where S is the number of slots: `AMAP_OUT_KEYS_C` for an output port this shape
maps, `AMAP_PAGE_C` for every other request. That is 68 clocks for an output port of the 8x8 shape. A change of the
request on any clock raises wait on the clock it appears, and starts a new walk. A gap in `pp_amap_req_w` alone does
not: the same request is served at once.

What the walk reads as a mapping depends on the direction:

- **An input port.** Page P covers the port's clusters from `P * AMAP_PAGE_C`, up to the page's length or the port's
  last cluster. `ADP_DMAP_IN_PBASE_C` turns that offset into a key of the input map, and each key holds one byte
  `{enable, source, stream, channel}`. An enabled byte of source 0 is a mapping: its stream index and channel, and the
  cluster offset.
- **An output port.** It has one page, because a Stream Output has at most eight audio channels. The walk passes every
  capture key, eight per stream. A key is this port's mapping when it is owned (`amap_out_owner_v_r`), by this port, at
  a cluster the port has.

A port past the shape, a static port (its bit in `ADP_DMAP_IN_MASK_C` or `ADP_DMAP_OUT_MASK_C` is 0) and any other
descriptor type answer zero, never another object's data. A page past number_of_maps has no mappings.

While the map restore holds the maps (`amr_rs_hold_r`), no beat is taken, so a controller never reads a map that is
half written. The walk itself is not repeated when the hold ends. The first request held is selector 0, which reads no
map. The processor asks for the page only after it, so every word that depends on a map is walked after the restore.

`cmap_flat_w`, each capture key's source word, reaches a register of the walk that no answer reads. The move kept it,
because it kept every line; removing it is for a pull request that is not a move.

The clock is `axis_clk`. `axis_resetn` is asynchronous and active low, and clears every register here: the request
copy, the walk, the count, the record, the answer and the serve flag. The maps it reads stay in the datapath.

## How to modify

The module takes fourteen parameters and gives none a default, so `milan_datapath` names every one:

| Parameter | Meaning | Comes from |
|---|---|---|
| `AMAP_IN_PORTS_C`, `AMAP_OUT_PORTS_C` | the stream ports of each direction | `milan_datapath`, from the generated shape header |
| `AMAP_IN_KEYS_C`, `AMAP_OUT_KEYS_C` | the keys of the input map, one per declared cluster, and of the capture map, eight per stream | `milan_datapath`, from the shape header and `N_STREAMS` |
| `AMAP_OUT_KEY_W_C` | the width of a capture key | `milan_datapath` |
| `DESC_STREAM_PORT_IN_C`, `DESC_STREAM_PORT_OUT_C` | the two descriptor types it answers for | `milan_datapath`; the map edits compare the same two |
| `ADP_DMAP_IN_PAGE_C` | an input page's length in clusters, 8 at most | the generated shape header |
| `ADP_DMAP_IN_MASK_C`, `ADP_DMAP_OUT_MASK_C` | one bit per port with a dynamic map | the generated shape header |
| `ADP_DMAP_IN_PBASE_C`, `ADP_DMAP_IN_PCLS_C`, `ADP_DMAP_IN_PNMAPS_C` | each input port's first key, clusters and pages | the generated shape header |
| `ADP_DMAP_OUT_PCLS_C` | each output port's clusters | the generated shape header |

Their pairings with other modules are in
[README-parameters.md](../README-parameters.md#cross-parameter--cross-module-pairings-strict).

A new selector needs an arm in `amap_answer` and the matching layout in the processor. A longer walk costs a clock per
slot on every beat, and the processor's command watchdog bounds the sum. An output port of more than one page needs
`AMAP_OUT_NMAPS_C` and the page check of `amap_opage_ok_w` to change together. A shape change takes effect at the next
elaboration; nothing here is configured at run time.

## Impact and check

This module is what a controller reads about the audio routing, and what it edits from.
- A wrong record or count shows a route the fabric does not have, or hides one it has.
- A beat taken early carries the previous request's answer.
- A walk that ends early loses the last mappings of a page.
- A beat taken during a restore shows a map that is half written.

These suites would see it:
- the module harness, `tb/verilator/map_query`: four shapes, among them one with several pages, unequal ports and a
  static port each way, every page and record, the beat's timing, the restore's hold, a reference model on every clock,
  and 29 planted defects;
- `milan_dp`. Its `nxn`, `nxn8` and `notify` legs read the maps through the processor. The `qseam` legs hold a request
  while it changes on the accepting edge and fold every beat into their digest (`[AMAP]` lines). Six of
  `query_seam_plants.py`'s arms and one of `dynmap_mutants.py`'s plant their defect in this file;
- the publication census, `sw/mailbox/publication_census.py`, which reads this module with the datapath
  (`census_elab.MOVED`). It reads no class-D net, and five planted defects hold that.

The module's lines were moved out of `milan_datapath` verbatim: each removed line is in this file unchanged and in
order. The `milan_dp` legs pass before and after the move, and the `qseam` digests did not move. Reverting the pull
request that made the module puts the lines back in `milan_datapath` unchanged.
