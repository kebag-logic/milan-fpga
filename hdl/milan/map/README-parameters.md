# README-parameters: `KL_map_records`

Filled from the [parameters template](../../../docs/templates/README-parameters.template.md).

Module(s): `hdl/milan/map/KL_map_records.sv`
Instantiated by: `hdl/milan/milan_datapath.sv` (`g_af_amr.u_map_records`), in the all-fabric placement only.

The module's page is [doc/KL_map_records.md](doc/KL_map_records.md).

## Contents

- **[Parameters](#parameters)** -- The seventeen parameters, all set by `milan_datapath`, none with a default.
- **[Derived localparams that matter](#derived-localparams-that-matter)** -- The widths of the record cursor and of the latch.
- **[Cross-parameter / cross-module pairings (STRICT)](#cross-parameter--cross-module-pairings-strict)** -- The record space, the map stores and the tick.
- **[Validation](#validation)** -- Where each value is checked, and which ones are not.

## Parameters

| Parameter | Type / valid range | Default | Set by (instantiation site) | Config-schema origin | Notes |
|-----------|--------------------|---------|-----------------------------|----------------------|-------|
| `AMR_NI_C`, `AMR_NO_C` | `int`, 1 to 16 | none | `milan_datapath:u_map_records`, its `AMAP_IN_PORTS_C` and `AMAP_OUT_PORTS_C` | (builder policy): the generated shape header | the Stream Ports of each direction. Sixteen record ids are kept for each |
| `AMR_NR_C` | `int`, `AMR_NI_C + AMR_NO_C` | none | `milan_datapath:u_map_records`, its own | (builder policy): derived in `milan_datapath` | the records, inputs first; the width of the dirty bits |
| `AMAP_IN_KEYS_C`, `AMAP_OUT_KEYS_C` | `int`, at least 1; the second at most 127 | none | `milan_datapath:u_map_records`, its own: `ADP_DMAP_IN_KEYS_C`, and `N_STREAMS * 8` | (builder policy): the generated shape header, and the stream count | the clusters of the input map, and the stream channels of the output map |
| `N_STREAMS` | `int`, 1 to 15 | none | `milan_datapath:u_map_records`, its parameter `N_STREAMS` | (builder policy): the larger of the listener and talker counts | the stream indices a saved output mapping may name |
| `ADP_TALKER_SRC_C` | `int`, at least `N_STREAMS` | none | `milan_datapath:u_map_records`, the shape header's | (builder policy): the generated shape header | an output record has room for eight mappings for each talker source |
| `DESC_STREAM_PORT_IN_C`, `DESC_STREAM_PORT_OUT_C` | `logic [15:0]`, `16'h000E` and `16'h000F` | none | `milan_datapath:u_map_records`, its own | (builder policy): IEEE 1722.1-2021 Table 7-1 | the types the walk's edits name, and a change's port is compared with |
| `ADP_DMAP_IN_MASK_C`, `ADP_DMAP_OUT_MASK_C` | `logic [63:0]` | none | `milan_datapath:u_map_records`, the shape header's | (builder policy): the generated shape header | bit n set: port n has a dynamic map, and a record |
| `ADP_DMAP_IN_PBASE_C`, `ADP_DMAP_IN_PCLS_C` | `logic [6:0]` arrays, `[0:AMR_NI_C-1]` | none | `milan_datapath:u_map_records`, the shape header's | (builder policy): the generated shape header, one entry per input port | the port's first cluster in the input map, and its clusters |
| `ADP_DMAP_OUT_PCLS_C` | `logic [6:0]` array, `[0:AMR_NO_C-1]` | none | `milan_datapath:u_map_records`, the shape header's | (builder policy): the generated shape header, one entry per output port | the port's clusters |
| `AMR_RS_TMO_MS_P` | `int`, 1 to 2000 | none | `milan_datapath:u_map_records`, its parameter: 20 | (not yet driven): a top-level parameter of the datapath | the milliseconds a restore waits for the memory's next move |
| `AMR_RS_AGG_MS_P` | `int`, 1 to 2000 | none | `milan_datapath:u_map_records`, its parameter: 1000 | (not yet driven): a top-level parameter of the datapath | the milliseconds the whole restore may take, counted from the start of the processor's own |
| `AMR_MEM_TMO_MS_P` | `int`, 1 to 2000 | none | `milan_datapath:u_map_records`, its parameter: 1000 | (not yet driven): a top-level parameter of the datapath | the milliseconds a write waits for the memory's next move |

The names are `milan_datapath`'s own; none has a default, so an instance that
leaves one out does not elaborate.

## Derived localparams that matter

| Localparam | Derivation | Why it matters |
|------------|------------|----------------|
| `AMR_LAYOUT_C` | fixed: 2 | the layout number of a record, the processor's `LAYOUT_VER_P` |
| `AMR_RW_C` | `$clog2(AMR_NR_C + 1)` | the width of the record cursor, which must hold `AMR_NR_C` itself, the end of a walk |
| `AMR_ICL_C` | the largest entry of `ADP_DMAP_IN_PCLS_C` | the input half of the latch: seven bits per cluster of the largest port |
| `AMR_OCW_C` | `$clog2` of the largest entry of `ADP_DMAP_OUT_PCLS_C`, or of 2 | the output half of the latch: this many bits, and a valid bit, per stream channel |
| `AMR_PW_C` | `$clog2` of the larger of `N_STREAMS` and `AMR_NO_C` | the owner bits compared with a port; 0 on a shape of one port and one stream, where every owned channel is the port's |

## Cross-parameter / cross-module pairings (STRICT)

| This parameter | Must pair with | Failure mode when violated |
|----------------|----------------|----------------------------|
| `AMR_NI_C`, `AMR_NO_C` | the record space, `0x60` to `0x6F` for inputs and `0x70` to `0x7F` for outputs, which `KL_pp_shadow` shares with the processor's records | port 16 of a direction would write the first record of another kind |
| `AMAP_IN_KEYS_C`, `AMAP_OUT_KEYS_C` | the map stores and their reset images in `milan_datapath`, one entry per key | a record saves another port's clusters, or stops before the last ones |
| `ADP_TALKER_SRC_C`, `ADP_DMAP_OUT_PCLS_C` | the record lengths in the generated tables of [SAVED_STATE_FORMAT_32X32.md](../../../docs/design/SAVED_STATE_FORMAT_32X32.md) | a record written by one build is refused by the next one, and the port starts from its reset set |
| `ADP_DMAP_IN_MASK_C`, `ADP_DMAP_OUT_MASK_C` | the edit server's masks, from the same shape header | the walk edits a port the server refuses, and every map rolls back |
| `AMR_RS_TMO_MS_P`, `AMR_RS_AGG_MS_P`, `AMR_MEM_TMO_MS_P` | `amr_tick_r`, one pulse per millisecond from the datapath | a deadline is wrong by the tick's own error |

## Validation

- **Elaboration.** A missing parameter does not elaborate. `g_amr_shape_check` stops the build when the output map has
  more than 127 stream channels (`AMAP_OUT_KEYS_C`), when there are more than 127 output ports (`AMR_NO_C`), when an
  output record would be shorter than the output map (`ADP_TALKER_SRC_C` below `N_STREAMS`), or when a deadline is
  above 2000 ms. `milan_datapath` has the same guard outside the placement choice, so the split placement refuses the
  same numbers, though it builds no instance.
- **Records.** `scripts/check_nvm_record_space.py` compares `AMR_LAYOUT_C` with the processor's number. It checks the
  ids and the lengths of each config's records in a model of its own, not in this module.
- **Simulation.** `tb/verilator/map_records` runs four shapes, holds each record's id, length and bytes, and builds five
  shapes that the guard must refuse. `milan_dp` runs the shipped shapes from the controller to the memory window, and
  its `run-refusals` holds the datapath's guard in both placements.
- **UNCHECKED.** The ranges the guard does not test come from the shape header alone:
  - `AMR_NI_C` has no guard, and `AMR_NO_C` none between 17 and 127. Port 16 of a direction would write another record.
  - A cluster count and a first cluster are seven-bit entries: 128 reads as 0, so the guard's test of the largest input
    port can never fail.
  - `AMR_NR_C` and `AMAP_IN_KEYS_C` are not compared with the ports they are the sums of.
