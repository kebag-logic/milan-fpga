# README-parameters: `KL_ctr_change_arb`, `KL_counter_query`, `KL_stream_query`, `KL_map_query`, `KL_query_pkg`

Filled from the [parameters template](../../../docs/templates/README-parameters.template.md).

Module(s): `hdl/milan/query/KL_ctr_change_arb.sv`, `hdl/milan/query/KL_counter_query.sv`,
`hdl/milan/query/KL_stream_query.sv`, `hdl/milan/query/KL_map_query.sv`, and the package
`hdl/milan/query/KL_query_pkg.sv`
Instantiated by: `hdl/milan/milan_datapath.sv` (`u_ctr_arb`, `u_ctr_query`, `u_stream_query`) and
`hdl/milan/map/KL_chan_maps.sv` (`u_map_query`), in both control placements.

The modules' pages are [doc/KL_ctr_change_arb.md](doc/KL_ctr_change_arb.md),
[doc/KL_counter_query.md](doc/KL_counter_query.md), [doc/KL_stream_query.md](doc/KL_stream_query.md) and
[doc/KL_map_query.md](doc/KL_map_query.md).

## Contents

- **[Parameters](#parameters)** -- The 37 parameters of the four modules, none with a default.
- **[Derived localparams that matter](#derived-localparams-that-matter)** -- The arbiter's sources and pointer, the faces' masks, columns and index widths, and the package's descriptor types.
- **[Cross-parameter / cross-module pairings (STRICT)](#cross-parameter--cross-module-pairings-strict)** -- The rows the processor keeps, the read ports the faces drive, the formats and maps the stream and map faces read, and the descriptor types.
- **[Validation](#validation)** -- Where each value is checked, and which ones are not.

## Parameters

| Parameter | Type / valid range | Default | Set by (instantiation site) | Config-schema origin | Notes |
|-----------|--------------------|---------|-----------------------------|----------------------|-------|
| `PP_CTR_SIN_N_C` | `int unsigned`, at least 1 | none | `milan_datapath:u_ctr_arb`, its `PP_CTR_SIN_N_C`: `N_STREAMS`, plus 1 when `ACMP_SINKS_C > N_STREAMS` | (builder policy): `N_STREAMS` from the stream count, the CRF input from the generated shape header | the served STREAM_INPUT rows; one pending bit each |
| `ACMP_SRC_C` | `int`, at least 1 | none | `milan_datapath:u_ctr_arb`, its `ACMP_SRC_C` (`ADP_TALKER_SRC_C`) | (builder policy): the generated shape header | the STREAM_OUTPUT rows; one pending bit each |
| `DESC_STREAM_INPUT_C` | `logic [15:0]`, `16'h0005` | none | `milan_datapath:u_ctr_arb`, `KL_query_pkg`'s `DESC_STREAM_INPUT_C` | (builder policy): IEEE 1722.1-2021 Table 7-4 | the type an input's offer carries |
| `DESC_STREAM_OUTPUT_C` | `logic [15:0]`, `16'h0006` | none | `milan_datapath:u_ctr_arb`, `KL_query_pkg`'s `DESC_STREAM_OUTPUT_C` | (builder policy): Table 7-4 | the type an output's offer carries |
| `DESC_AVB_INTERFACE_C` | `logic [15:0]`, `16'h0009` | none | `milan_datapath:u_ctr_arb`, `KL_query_pkg`'s `DESC_AVB_INTERFACE_C` | (builder policy): Table 7-4 | the type of AVB_INTERFACE 0's offer |
| `DESC_CLOCK_DOMAIN_C` | `logic [15:0]`, `16'h0024` | none | `milan_datapath:u_ctr_arb`, `KL_query_pkg`'s `DESC_CLOCK_DOMAIN_C` | (builder policy): Table 7-4 | the type of CLOCK_DOMAIN 0's offer |
| `N_STREAMS` | `int`, 1 to 16 | none | `milan_datapath:u_ctr_query`, its parameter `N_STREAMS` | (builder policy): the larger of the listener and talker counts | the AAF inputs: the face answers STREAM_INPUT indices below it from the monitor |
| `ACMP_SINKS_C` | `int`, `N_STREAMS` or `N_STREAMS + 1` | none | `milan_datapath:u_ctr_query`, its `ACMP_SINKS_C` (`ADP_LISTENER_SINK_C`) | (builder policy): the generated shape header | above `N_STREAMS`, the shape has a CRF input and the face answers its row |
| `CRF_SNK_IDX_C` | `int`, `N_STREAMS` or 0 | none | `milan_datapath:u_ctr_query`, its `CRF_SNK_IDX_C`: `N_STREAMS` when `ACMP_SINKS_C > N_STREAMS`, else 0 | (builder policy): derived in `milan_datapath` | the CRF input's STREAM_INPUT index |
| `ACMP_SRC_C` (face) | `int`, 1 to 16 | none | `milan_datapath:u_ctr_query`, its `ACMP_SRC_C` | (builder policy): the generated shape header | the STREAM_OUTPUT rows the face answers |
| `N_STREAMS`, `ACMP_SINKS_C`, `CRF_SNK_IDX_C`, `ACMP_SRC_C` (stream face) | as for the counter face | none | `milan_datapath:u_stream_query`, the same four values | as for the counter face | the AAF inputs, the STREAM_INPUT rows, the CRF input's index and the STREAM_OUTPUT rows the stream face answers |
| `CRF_TUID_C` | `int`, `N_STREAMS` | none | `milan_datapath:u_stream_query`, its `CRF_TUID_C` | (builder policy): derived in `milan_datapath` | the CRF output's STREAM_OUTPUT index; a row only when `ACMP_SRC_C > N_STREAMS` |
| `ASP_SLOTS_C` | `int unsigned`, 7 | none | `milan_datapath:u_stream_query`, its `ASP_SLOTS_C`: `$bits(asp_path_w) / 64` | (builder policy): the CSR's path port | the path entries after the head that a GET_AS_PATH gathers |
| `ADP_DMAP_IN_KEYS_C` | `int`, at least 1 | none | `milan_datapath:u_stream_query`, the shape header's | (builder policy): the generated shape header | the render map's keys; the verdict's scan takes one per clock |
| `ADP_STRIN_NFMT_C`, `ADP_STROUT_NFMT_C` | `int`, at least 1 | none | `milan_datapath:u_stream_query`, the shape header's | (builder policy): the generated shape header | the sizes of the two format arrays |
| `ADP_STRIN_FMT_C`, `ADP_STROUT_FMT_C` | `logic [63:0]` arrays, `[0:NFMT-1]` | none | `milan_datapath:u_stream_query`, the shape header's | (builder policy): the generated shape header, one declared format per row | the current format a row answers at reset, and its verdict's base |
| `ADP_CRF_FMT_C`, `ADP_CRF_OUT_FMT_C` | `logic [63:0]` | none | `milan_datapath:u_stream_query`, the shape header's | (builder policy): the generated shape header | the only format each CRF row accepts |
| `AMAP_IN_PORTS_C`, `AMAP_OUT_PORTS_C` | `int`, 1 to 64 | none | `KL_chan_maps:u_map_query`, its own: `ADP_DMAP_IN_NPORTS_C` and `ADP_DMAP_OUT_NPORTS_C` | (builder policy): the generated shape header | the stream ports of each direction the map face answers for |
| `AMAP_IN_KEYS_C`, `AMAP_OUT_KEYS_C` | `int`, at least 1 | none | `KL_chan_maps:u_map_query`, its own: `ADP_DMAP_IN_KEYS_C`, and `N_STREAMS * 8` | (builder policy): the generated shape header, and the stream count | the keys of the input map and of the capture map; an output port's beat walks all of the latter |
| `AMAP_OUT_KEY_W_C` | `int`, `$clog2(AMAP_OUT_KEYS_C)` | none | `KL_chan_maps:u_map_query`, its own | (builder policy): derived in `KL_chan_maps` | the width of a capture key |
| `DESC_STREAM_PORT_IN_C`, `DESC_STREAM_PORT_OUT_C` | `logic [15:0]`, `16'h000E` and `16'h000F` | none | `KL_chan_maps:u_map_query`, its own | (builder policy): IEEE 1722.1-2021 Table 7-1 | the two types the map face answers; the map edits compare the same two |
| `ADP_DMAP_IN_PAGE_C` | `int`, 1 to 11, and at most `AMAP_OUT_KEYS_C` | none | `KL_chan_maps:u_map_query`, its parameter of the same name | (builder policy): the generated shape header | an input page's length in clusters, and the walk of every request but an output port's |
| `ADP_DMAP_IN_MASK_C`, `ADP_DMAP_OUT_MASK_C` | `logic [63:0]` | none | `KL_chan_maps:u_map_query`, its parameter of the same name | (builder policy): the generated shape header | bit n set: port n has a dynamic map; a port whose bit is 0 answers zero |
| `ADP_DMAP_IN_PBASE_C`, `ADP_DMAP_IN_PCLS_C`, `ADP_DMAP_IN_PNMAPS_C` | `logic [6:0]` arrays, `[0:AMAP_IN_PORTS_C-1]` | none | `KL_chan_maps:u_map_query`, its parameter of the same name | (builder policy): the generated shape header, one entry per input port | the port's first key of the input map, its clusters and its pages |
| `ADP_DMAP_OUT_PCLS_C` | `logic [6:0]` array, `[0:AMAP_OUT_PORTS_C-1]` | none | `KL_chan_maps:u_map_query`, its parameter of the same name | (builder policy): the generated shape header, one entry per output port | the port's clusters |

The names are those of `milan_datapath` and `KL_chan_maps`. None has a default, so an instance that leaves one out does not elaborate. The counter and stream faces' descriptor types are not parameters: both
import them from `KL_query_pkg`, and `milan_datapath` passes the same constants to the arbiter.

## Derived localparams that matter

| Localparam | Derivation | Why it matters |
|------------|------------|----------------|
| `PP_CTR_EVT_N_C` | `PP_CTR_SIN_N_C + ACMP_SRC_C + 2` | the number of sources, N: every pulse is offered within N clocks |
| `PP_CTR_RR_W_C` | `$clog2(PP_CTR_EVT_N_C)`, at least 1 | the width of the round-robin pointer |
| `CTR_VALID_SIN_C`, `CTR_VALID_CRF_C`, `CTR_VALID_SOUT_C`, `CTR_VALID_AVB_C`, `CTR_VALID_CKD_C` (face) | fixed: `0xFFF`, `0xF3F`, `0x1F`, `0x23`, `0x3` | the counters_valid mask of each family; bit n claims quadlet n |
| `MON_*_C` (face) | fixed: the monitor's column numbers, 0 to 11 | the order `KL_avtp_rx_monitor_ctx` keeps its twelve tallies in, which is not the standard's |
| `DESC_*` (`KL_query_pkg`) | fixed: IEEE 1722.1-2021 Table 7-4 | the four descriptor types the face answers for and the arbiter offers |
| `GSI_SNK_W_C`, `GSI_SRC_W_C` (stream face) | `$clog2` of `ACMP_SINKS_C` and `ACMP_SRC_C`, at least 1 | the index widths the stream face reads its per-row vectors with; a one-row shape's vectors are never part-selected with a wider index |
| `SFMT_VAR_MASK_C` (stream face) | fixed: the channels field, bits 31:22, and the ut bit, bit 52 | the bits a proposal may differ from its row's base in |
| `SFV_KEYS_C`, `SFV_KW_C` (stream face) | `ADP_DMAP_IN_KEYS_C`, and its `$clog2`, at least 1 | the length and the cursor width of the verdict's rolling scan of the render map |
| `AMAP_PAGE_C` (map face) | `ADP_DMAP_IN_PAGE_C` | the slots of an input page's walk |
| `AMAP_WALK_W_C` (map face) | `$clog2(AMAP_OUT_KEYS_C + 1)`, at least 1 | the width of the walk's cursors, which must also count an input page |
| `AMAP_OUT_NMAPS_C` (map face) | fixed: 1 | an output port's number_of_maps: a Stream Output has at most eight audio channels |

## Cross-parameter / cross-module pairings (STRICT)

| This parameter | Must pair with | Failure mode when violated |
|----------------|----------------|----------------------------|
| `PP_CTR_SIN_N_C` | the processor's dirty bits per STREAM_INPUT (`KL_pp_shadow`'s `N_STREAM_IN_P = ACMP_SINKS_C`), row for row. A shape that elaborates keeps the same rows in both (Validation) | without the guards, an input the processor has no bit for is notified for nothing, or one it has is never notified; with 2 listeners and 4 talkers and a CRF input, the CRF input's pulse is dropped |
| `ACMP_SRC_C` | the talker diagnostics' pulses, `tkd_dirty_p_w`, one per STREAM_OUTPUT | a mismatched width still elaborates, padded or cut, with a Verilator width warning at the instance |
| `DESC_*` | the types the GET_COUNTERS face answers for; both now read `KL_query_pkg` | an offer names a descriptor the face does not answer, and the processor reports the wrong descriptor |
| `N_STREAMS` (face) | the stream monitor's contexts, `KL_avtp_rx_monitor_ctx`'s `N_LISTENERS_P` | the monitor clamps an index it has no context for to sink 0, so an input past its contexts answers sink 0's counters |
| `ACMP_SINKS_C`, `CRF_SNK_IDX_C` (face) | the processor's STREAM_INPUT rows and the builder's CRF index, as for the arbiter (Validation) | without the guards, with 2 listeners, 4 talkers and a CRF input, `ACMP_SINKS_C` is not above `N_STREAMS`, so the CRF input's row answers nothing |
| `ACMP_SRC_C` (face) | the talker diagnostics' contexts, `KL_talker_diag_ctx`'s `N_CTX_P`, which `milan_datapath` sets from the same `ACMP_SRC_C`; they read at the low four bits of `ctrq_index_o` | the diagnostics clamp an index past their contexts to 0, so an output the face answers but they lack reports output 0's counters |
| `ADP_STRIN_FMT_C`, `ADP_STROUT_FMT_C`, `ADP_CRF_FMT_C`, `ADP_CRF_OUT_FMT_C` (stream face) | the formats the descriptors advertise, from the same generated header | the verdict accepts a format a controller was never offered, or refuses the one it was |
| `ADP_DMAP_IN_KEYS_C` (stream face) | the width of the render map store it scans, `amap_in_store_r`, which `KL_chan_maps` sizes from the same constant | the scan reads past the store, or never reaches its last keys |
| `ASP_SLOTS_C` | the path port, `asp_live_path_w`, which is 7 entries wide, and the CSR's path width it is derived from | a gather past the port's entries reads zero, or an entry the port carries is never served |
| `AMAP_IN_KEYS_C` (map face) | the width of the input map store, `amap_in_store_r`, which the map edits write by the same key | a key past the store reads no mapping, or another key's |
| `AMAP_OUT_KEYS_C`, `AMAP_OUT_KEY_W_C` (map face) | the owner stores (`amap_out_owner_v_r`, `amap_out_owner_r`, `amap_out_cluster_r`), one entry per capture key, and eight channels per stream | the walk stops before the last streams, or an entry names another stream |
| `ADP_DMAP_IN_PBASE_C`, `ADP_DMAP_IN_PCLS_C`, `ADP_DMAP_IN_PNMAPS_C`, `ADP_DMAP_OUT_PCLS_C` (map face) | the stream port descriptors, from the same generated header, and the map edits' range check | a controller reads a cluster the port does not have, or cannot remove a mapping it reads |
| `ADP_DMAP_IN_PAGE_C`, `AMAP_OUT_KEYS_C` (map face) | `AMAP_WALK_W_C`, sized from the capture keys alone: a page may not be longer than them, and a longer one does not elaborate. Eight keys per stream hold every page up to 8, which is also the limit of the builder's default. A config's own `map_page` may be 9 to 11, and then needs two streams | without the guard, a longer page's cursor wraps, and the walk of an input port never ends |

## Validation

- **Elaboration.** A missing parameter does not elaborate: none has a default. Six relations have a guard, a named
  `gen_guard_*` block whose `$error` stops Verilator, Yosys and Vivado:
  - `gen_guard_sink_rows` (counter and stream faces): `ACMP_SINKS_C` is `N_STREAMS` or `N_STREAMS + 1`.
  - `gen_guard_crf_index` (counter and stream faces): `CRF_SNK_IDX_C` is `N_STREAMS` with a CRF input, else 0.
  - `gen_guard_aaf_sink_rows` (`milan_datapath`): the shape header declares `N_STREAMS` AAF listeners
    (`ADP_STRIN_NFMT_C`).
  - `gen_guard_aaf_source_rows` (`milan_datapath`): it declares `N_STREAMS` AAF talkers (`ADP_STROUT_NFMT_C`).
  - `gen_guard_page_walk` (map face): `ADP_DMAP_IN_PAGE_C` is not above `AMAP_OUT_KEYS_C`.
  - `gen_guard_key_width` (map face): `AMAP_OUT_KEY_W_C` bits count every one of the `AMAP_OUT_KEYS_C` keys.

  The two `milan_datapath` guards refuse an entity whose listener and talker counts differ. The builder sets
  `N_STREAMS` to the larger count (`sw/builder/endstation_builder.py`, `datapath_params`), and the datapath takes
  every row below it for an audio stream. The builder puts a CRF row right after its own direction's audio rows, so on
  the shorter side the two disagree about which row is which. Equal row counts do not prove equal rows: with one
  stream fewer and a CRF row, the count is `N_STREAMS`, as without either. Only the count of AAF rows tells the two
  apart. On four streams, without the guards:

  | Entity | What it would answer wrongly |
  |---|---|
  | 3 listeners, 4 talkers, a CRF input | input 3 is the CRF input, and is served as a fourth audio input: its format reads 0, and SET_STREAM_FORMAT refuses its own CRF format |
  | 4 listeners, 3 talkers, a CRF output | output 3 is the CRF output, and is served as a fourth audio talker: the same two answers, and the CRF stream gets no reservation |

  Without a CRF row on the shorter side, the missing rows are streams no descriptor names. `make refusals` in each
  face's bench, and `make run-refusals` in `milan_dp`, build a shape each guard must refuse.
- **Lint.** A pulse vector of another width elaborates, with a `WIDTHEXPAND` or `WIDTHTRUNC` warning at the
  instance. `scripts/lint_rtl.py --check` counts it against `hdl/milan`'s ratchet and fails, and every bench built
  without `-Wno-fatal` stops on it.
- **Simulation.** `tb/verilator/ctr_change_arb` runs five shapes against a reference model, with 17 planted
  defects; `tb/verilator/counter_query` runs five shapes of the face against its own, with 20;
  `tb/verilator/stream_query` runs five shapes of the stream face against its own, with 29;
  `tb/verilator/map_query` runs four shapes of the map face against its own, with 29; `milan_dp` reads the offer
  and the answers at the datapath's level.
- **UNCHECKED.** The other pairings above, those with a store, a header table or another module's contexts, have no
  guard. The datapath benches check them, at the shipped shapes only.
