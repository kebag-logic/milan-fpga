# README-parameters: `KL_chan_maps`, `KL_map_records`, `KL_map_pkg`

Filled from the [parameters template](../../../docs/templates/README-parameters.template.md).

Module(s): `hdl/milan/map/KL_chan_maps.sv`, `hdl/milan/map/KL_map_records.sv`, and the package
`hdl/milan/map/KL_map_pkg.sv`
Instantiated by: `hdl/milan/milan_datapath.sv` (`u_chan_maps`), in both control placements. `KL_chan_maps` instantiates
the other module (`g_af_amr.u_map_records`), in the all-fabric placement only.

The modules' pages are [doc/KL_chan_maps.md](doc/KL_chan_maps.md) and
[doc/KL_map_records.md](doc/KL_map_records.md). The package has types alone, no parameter and no constant.

## Contents

- **[Parameters](#parameters)** -- The 32 parameters of `KL_chan_maps` and the seventeen of `KL_map_records`, none with a default.
- **[Derived localparams that matter](#derived-localparams-that-matter)** -- The widths of what an output map stores, of the record cursor and of the latch.
- **[Cross-parameter / cross-module pairings (STRICT)](#cross-parameter--cross-module-pairings-strict)** -- The crossbars, the record space, the map stores and the tick.
- **[Validation](#validation)** -- Where each value is checked, and which ones are not.

## Parameters

### `KL_chan_maps`

Each has the name of the constant or parameter of `milan_datapath` that sets it. The constants from
`ADP_TALKER_SRC_C` to the end of the table, without the three deadlines, are the generated shape header's.

| Parameter | Type / valid range | Default | Set by (instantiation site) | Config-schema origin | Notes |
|-----------|--------------------|---------|-----------------------------|----------------------|-------|
| `N_STREAMS` | `int`, 1 to 8 | none | `milan_datapath:u_chan_maps`, its parameter | (builder policy): the larger of the listener and talker counts | eight stream channels of the output maps for each |
| `CTRL_SPLIT_P` | `int`, 0 or 1 | none | `milan_datapath:u_chan_maps`, its parameter | the control placement | 1: the firmware saves the maps, `KL_map_records` is not built, and an output mapping's capture word is a register |
| `INPUT_LOOPBACK_P` | `int`, 0 or 1 | none | `milan_datapath:u_chan_maps`, its parameter | `audio_interface.cluster_mapping.fabric.input_loopback_lane` | 1: the power-on maps also fill the loopback clusters, and `input_loop_invalidate_w` is live |
| `INPUT_LOOP_FIRST_C` | `int`, 8 with one stream, else 1 | none | `milan_datapath:u_chan_maps`, its own | (builder policy): derived in `milan_datapath` | the first loopback cluster |
| `ACMP_SINKS_C`, `ACMP_SRC_C` | `int`, at least 1 | none | `milan_datapath:u_chan_maps`, its own | (builder policy): the generated shape header | the rows of the current formats, and of the talkers that send |
| `ADP_TALKER_SRC_C` | `int`, at least `N_STREAMS` | none | `milan_datapath:u_chan_maps` | (builder policy) | handed to `KL_map_records`, and checked in both placements |
| `AMR_RS_TMO_MS_P`, `AMR_RS_AGG_MS_P`, `AMR_MEM_TMO_MS_P` | `int`, 1 to 2000 | none | `milan_datapath:u_chan_maps`, its parameters: 20, 1000, 1000 | (not yet driven): top-level parameters of the datapath | the deadlines, handed to `KL_map_records` |
| `ADP_DMAP_IN_KEYS_C`, `ADP_DMAP_IN_PAGE_C` | `int`, at least 1; the second at most 11 and at most eight times `N_STREAMS` | none | `milan_datapath:u_chan_maps` | (builder policy) | the clusters of all input ports, and the clusters in one page of a map: a config's `map_page`, else the widest port's clusters, 8 at most |
| `ADP_DMAP_IN_NPORTS_C`, `ADP_DMAP_OUT_NPORTS_C` | `int`, 1 to 16 | none | `milan_datapath:u_chan_maps` | (builder policy) | the Stream Ports of each direction |
| `ADP_DMAP_IN_NSTRIN_C`, `ADP_DMAP_OUT_NSRC_C` | `int`, at least 1 | none | `milan_datapath:u_chan_maps` | (builder policy) | the entries of the input streams' arrays, and of the capture words |
| `ADP_STRIN_NFMT_C`, `ADP_STROUT_NFMT_C` | `int`, at least 1 | none | `milan_datapath:u_chan_maps` | (builder policy) | the entries of the two arrays of default formats |
| `ADP_DMAP_IN_MASK_C`, `ADP_DMAP_OUT_MASK_C` | `logic [63:0]` | none | `milan_datapath:u_chan_maps` | (builder policy) | bit n set: port n has a dynamic map |
| `ADP_DMAP_IN_PBASE_C`, `ADP_DMAP_IN_PCLS_C`, `ADP_DMAP_IN_PNMAPS_C` | `logic [6:0]` arrays, one entry for each input port | none | `milan_datapath:u_chan_maps` | (builder policy) | the port's first cluster in the store, its clusters and its pages |
| `ADP_DMAP_IN_RPHYS_C` | `logic [6:0]` array, one entry for each input cluster | none | `milan_datapath:u_chan_maps` | (builder policy) | bit 6: the render crossbar plays the cluster; bits 5 to 0: its place there |
| `ADP_DMAP_IN_SAAF_C`, `ADP_DMAP_IN_SCH_C` | `logic` and `logic [9:0]` arrays, one entry for each input stream | none | `milan_datapath:u_chan_maps` | (builder policy) | whether the stream carries audio, and its channels at most |
| `ADP_DMAP_OUT_PCLS_C`, `ADP_DMAP_OUT_PCBASE_C`, `ADP_DMAP_OUT_SCH_C` | `logic [6:0]`, `[7:0]` and `[9:0]` arrays, one entry for each output port | none | `milan_datapath:u_chan_maps` | (builder policy) | the port's clusters, its first entry in the capture words, and its stream's channels at most |
| `ADP_DMAP_OUT_CSRC_C` | `logic [12:0]` array, one entry for each output cluster | none | `milan_datapath:u_chan_maps` | (builder policy) | the word with which the capture crossbar takes that cluster; bit 12 clear: this build cannot |
| `ADP_STRIN_FMT_C`, `ADP_STROUT_FMT_C` | `logic [63:0]` arrays | none | `milan_datapath:u_chan_maps` | (builder policy) | the default formats: their channels field bounds the power-on maps |

### `KL_map_records`

| Parameter | Type / valid range | Default | Set by (instantiation site) | Config-schema origin | Notes |
|-----------|--------------------|---------|-----------------------------|----------------------|-------|
| `AMR_NI_C`, `AMR_NO_C` | `int`, 1 to 16 | none | `KL_chan_maps:u_map_records`, its `AMAP_IN_PORTS_C` and `AMAP_OUT_PORTS_C` | (builder policy): the generated shape header | the Stream Ports of each direction. Sixteen record ids are kept for each |
| `AMR_NR_C` | `int`, `AMR_NI_C + AMR_NO_C` | none | `KL_chan_maps:u_map_records`, its own | (builder policy): derived in `KL_chan_maps` | the records, inputs first; the width of the dirty bits |
| `AMAP_IN_KEYS_C`, `AMAP_OUT_KEYS_C` | `int`, at least 1; the second at most 127 | none | `KL_chan_maps:u_map_records`, its own: `ADP_DMAP_IN_KEYS_C`, and `N_STREAMS * 8` | (builder policy): the generated shape header, and the stream count | the clusters of the input map, and the stream channels of the output map |
| `N_STREAMS` | `int`, 1 to 15 | none | `KL_chan_maps:u_map_records`, its parameter `N_STREAMS` | (builder policy): the larger of the listener and talker counts | the stream indices a saved output mapping may name |
| `ADP_TALKER_SRC_C` | `int`, at least `N_STREAMS` | none | `KL_chan_maps:u_map_records`, the parameter of the same name | (builder policy): the generated shape header | an output record has room for eight mappings for each talker source |
| `DESC_STREAM_PORT_IN_C`, `DESC_STREAM_PORT_OUT_C` | `logic [15:0]`, `16'h000E` and `16'h000F` | none | `KL_chan_maps:u_map_records`, its own | (builder policy): IEEE 1722.1-2021 Table 7-1 | the types the walk's edits name, and a change's port is compared with |
| `ADP_DMAP_IN_MASK_C`, `ADP_DMAP_OUT_MASK_C` | `logic [63:0]` | none | `KL_chan_maps:u_map_records`, the parameter of the same name | (builder policy): the generated shape header | bit n set: port n has a dynamic map, and a record |
| `ADP_DMAP_IN_PBASE_C`, `ADP_DMAP_IN_PCLS_C` | `logic [6:0]` arrays, `[0:AMR_NI_C-1]` | none | `KL_chan_maps:u_map_records`, the parameter of the same name | (builder policy): the generated shape header, one entry per input port | the port's first cluster in the input map, and its clusters |
| `ADP_DMAP_OUT_PCLS_C` | `logic [6:0]` array, `[0:AMR_NO_C-1]` | none | `KL_chan_maps:u_map_records`, the parameter of the same name | (builder policy): the generated shape header, one entry per output port | the port's clusters |
| `AMR_RS_TMO_MS_P` | `int`, 1 to 2000 | none | `KL_chan_maps:u_map_records`, its parameter: 20 | (not yet driven): a top-level parameter of the datapath | the milliseconds a restore waits for the memory's next move |
| `AMR_RS_AGG_MS_P` | `int`, 1 to 2000 | none | `KL_chan_maps:u_map_records`, its parameter: 1000 | (not yet driven): a top-level parameter of the datapath | the milliseconds the whole restore may take, counted from the start of the processor's own |
| `AMR_MEM_TMO_MS_P` | `int`, 1 to 2000 | none | `KL_chan_maps:u_map_records`, its parameter: 1000 | (not yet driven): a top-level parameter of the datapath | the milliseconds a write waits for the memory's next move |

No parameter of the two modules has a default, so an instance that leaves one out does not elaborate.

## Derived localparams that matter

| Localparam | Derivation | Why it matters |
|------------|------------|----------------|
| `AMAP_IN_PORTS_C`, `AMAP_IN_KEYS_C`, `AMAP_OUT_PORTS_C` (`KL_chan_maps`) | the shape header's `ADP_DMAP_IN_NPORTS_C`, `ADP_DMAP_IN_KEYS_C` and `ADP_DMAP_OUT_NPORTS_C` | the shorter names that the stores and both inner modules use |
| `AMAP_OUT_KEYS_C` (`KL_chan_maps`) | `N_STREAMS * 8` | the places of the output maps, one for each stream channel |
| `AMAP_OUT_OWNER_W_C`, `AMAP_OUT_CLUSTER_W_C` (`KL_chan_maps`) | the `$clog2` of the larger of `N_STREAMS` and `AMAP_OUT_PORTS_C`, and of the largest entry of `ADP_DMAP_OUT_PCLS_C`; at least 1 | the bits in which a place of an output map keeps its owner and its cluster |
| `AMR_LAYOUT_C` | fixed: 2 | the layout number of a record, the processor's `LAYOUT_VER_P` |
| `AMR_RW_C` | `$clog2(AMR_NR_C + 1)` | the width of the record cursor, which must hold `AMR_NR_C` itself, the end of a walk |
| `AMR_ICL_C` | the largest entry of `ADP_DMAP_IN_PCLS_C` | the input half of the latch: seven bits per cluster of the largest port |
| `AMR_OCW_C` | `$clog2` of the largest entry of `ADP_DMAP_OUT_PCLS_C`, or of 2 | the output half of the latch: this many bits, and a valid bit, per stream channel |
| `AMR_PW_C` | `$clog2` of the larger of `N_STREAMS` and `AMR_NO_C` | the owner bits compared with a port; 0 on a shape of one port and one stream, where every owned channel is the port's |

## Cross-parameter / cross-module pairings (STRICT)

| This parameter | Must pair with | Failure mode when violated |
|----------------|----------------|----------------------------|
| `N_STREAMS`, `ADP_DMAP_IN_KEYS_C` (`KL_chan_maps`) | the two crossbars, `chan_map_capture` and `chan_map_render`, whose RAMs take the same places at six address bits | a write past the RAM's last place is lost or lands on another one |
| `ADP_DMAP_IN_RPHYS_C`, `ADP_DMAP_OUT_CSRC_C` (`KL_chan_maps`) | the lanes of the board's audio interface, from the same generated header | a mapping that a controller reads plays on, or takes, another cluster |
| `AMR_NI_C`, `AMR_NO_C` | the record space, `0x60` to `0x6F` for inputs and `0x70` to `0x7F` for outputs, which `KL_pp_shadow` shares with the processor's records | port 16 of a direction would write the first record of another kind |
| `AMAP_IN_KEYS_C`, `AMAP_OUT_KEYS_C` | the map stores and their reset images in `KL_chan_maps`, one entry per key | a record saves another port's clusters, or stops before the last ones |
| `ADP_TALKER_SRC_C`, `ADP_DMAP_OUT_PCLS_C` | the record lengths in the generated tables of [SAVED_STATE_FORMAT_32X32.md](../../../docs/design/SAVED_STATE_FORMAT_32X32.md) | a record written by one build is refused by the next one, and the port starts from its reset set |
| `ADP_DMAP_IN_MASK_C`, `ADP_DMAP_OUT_MASK_C` | the edit server's masks, from the same shape header | the walk edits a port the server refuses, and every map rolls back |
| `AMR_RS_TMO_MS_P`, `AMR_RS_AGG_MS_P`, `AMR_MEM_TMO_MS_P` | `amr_tick_r`, one pulse per millisecond from the datapath | a deadline is wrong by the tick's own error |

## Validation

- **Elaboration.** A missing parameter does not elaborate. In `KL_chan_maps`, `g_amap_owner_check` and
  `g_amap_cluster_check` stop the build when an owner or a cluster needs more bits than a place of an output map keeps for it. In
  `KL_map_records`, `g_amr_shape_check` stops the build when the output map has
  more than 127 stream channels (`AMAP_OUT_KEYS_C`), when there are more than 127 output ports (`AMR_NO_C`), when an
  output record would be shorter than the output map (`ADP_TALKER_SRC_C` below `N_STREAMS`), or when a deadline is
  above 2000 ms. `KL_chan_maps` has the same guard outside the placement choice, so the split placement refuses the
  same numbers, though it builds no instance.
- **Records.** `scripts/check_nvm_record_space.py` compares `AMR_LAYOUT_C` with the processor's number. It checks the
  ids and the lengths of each config's records in a model of its own, not in this module.
- **Simulation.** `tb/verilator/map_records` runs four shapes, holds each record's id, length and bytes, and builds five
  shapes that the guard must refuse. `milan_dp` runs the shipped shapes from the controller to the memory window, and
  its `run-refusals` holds the guards of `KL_chan_maps`, that of the record numbers in both placements.
- **UNCHECKED.** The ranges the guard does not test come from the shape header alone:
  - `AMR_NI_C` has no guard, and `AMR_NO_C` none between 17 and 127. Port 16 of a direction would write another record.
  - A cluster count and a first cluster are seven-bit entries: 128 reads as 0, so the guard's test of the largest input
    port can never fail.
  - `AMR_NR_C` and `AMAP_IN_KEYS_C` are not compared with the ports they are the sums of.
