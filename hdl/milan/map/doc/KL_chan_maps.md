# KL_chan_maps

**Level: Developer · Channel maps · keeps the entity's audio maps, checks every edit of them and writes the crossbars**

[`KL_chan_maps`](../KL_chan_maps.sv) says which channel of which stream plays on which cluster of a Stream Port, and
which cluster feeds which channel of a talker (IEEE 1722.1-2021 7.4.44 to 7.4.46).
It is instantiated in `milan_datapath` as `u_chan_maps`, in both control placements. It holds
[`KL_map_query`](../../query/doc/KL_map_query.md), which answers GET_AUDIO_MAP, and in the all-fabric placement
[`KL_map_records`](KL_map_records.md), which saves the maps.
The two crossbars that move the samples stay in the datapath, and so does the millisecond tick.
It has no bench of its own: `tb/verilator/milan_dp` drives it through the datapath.

## Contents

- **[How it works](#how-it-works)** -- The stores, the four writers, one edit traced from its first step to its last, and the power-on maps.
- **[How to modify](#how-to-modify)** -- What a larger shape, another step of an edit or another power-on map needs.
- **[Impact and check](#impact-and-check)** -- What can break, and the suites that would see it.

## How it works

**A map is in two places.** The store here is what a controller reads and what an edit is checked against. The map RAM
of a crossbar is what the sound follows. A writer has to change both.

| Side | The store | The crossbar |
|---|---|---|
| input: a cluster plays a channel | `amap_in_store_r`, one byte for each cluster | `chan_map_render`, only the clusters that it renders (`ADP_DMAP_IN_RPHYS_C`) |
| output: a channel takes a cluster | `amap_out_owner_v_r`, `amap_out_owner_r`, `amap_out_cluster_r`: mapped or not, the port, the cluster | `chan_map_capture`, whose word comes back as `cmap_flat_w` |

**Four writers, one at a time.** One block, `amap_edit_commit`, writes the stores and fills the two write ports of the
crossbars, `o_render_wr` and `o_capture_wr`, for all of them.

| Writer | When |
|---|---|
| the power-on walk, `amap_boot_walk` | from the reset until the processor's restore has ended, and one pass more |
| the restore of the saved maps, all-fabric only | after the walk, while `amr_rs_hold_r` is high, through the edit face |
| a controller's edit, or in the split placement the firmware's replay of its saved maps | when both have ended |
| software, register window `0x900` | when no edit is asked for or open, both have ended, and no controller holds the lock (`cfg_chmap_take_w`) |

**Software's write is taken or refused once,** for the store and the crossbar together. A refused write changes neither
and is not kept for later. The register block passes a write on one clock after it took it. It has counted the write in
`CHMAP_STAT` as a commit then, if the window was enabled and the entity unlocked at that earlier edge. A lock that arrives
one clock later, a busy map or a place outside the map can still stop the write. To know what the crossbar holds, read it
back with `CHMAP_SNAP` and `CHMAP_LOOP`.

**One edit.** A command is a transaction of steps on the edit face. A step begins when the request rises, or when its
phase or the mapping's number changes while the request stands. Bit 0 of the answer is the verdict, in the same clock.
Trace an ADD_AUDIO_MAPPINGS of two mappings:

1. Phase 0, open. The verdict says whether the port has a dynamic map. The type, the index, the count and the direction
   are kept, and every later step has to name the same ones.
2. Phase 4, once for each mapping: check it. The port must have the cluster, the stream must have the channel in the
   format that it has now, and the place must be free or hold this very mapping. For an output, the stream's talker must
   not be sending. A mapping that passes leaves a claim, the value that its place will have. The second mapping is
   checked against that claim, so two that want different values in one place are refused.
3. Phase 1, commit. The verdict is no when a talker of the claimed streams has begun to send since. If it is yes,
   `amap_edit_out_resv_r` keeps those talkers from starting.
4. Phase 5, once for each mapping: write it. A place that changes gets its claim in the store, and the crossbar's write
   follows on the next clock. `amap_edit_live_wr_p` pulses with the step: an edit changed a map. It stays low while
   `KL_map_records` restores the saved maps. The firmware's replay in the split placement is an edit like any other and
   pulses it, so the pulse alone does not say that a controller made the change or that a save is due.
5. Phase 2, finish. The verdict says whether any place changed. The talkers may start again.

After a refusal the asker gives up with phase 3, and nothing was written. A REMOVE takes the same steps. Its mapping
must be there with the same cluster, and naming it twice is allowed.

While the maps are not ready, `o_edit_ans.waiting` is high and the asker must not take the verdict.

**The capture word of an output mapping** comes from a search of the port's clusters, the slowest part of a check. In
the all-fabric placement the fields may change in the clock in which the request rises, so the word is combinational.
In the split placement `KL_mbx_cdc_window` holds them steady one clock before the request, so it is a register
(`g_sp_amap_enc`) and costs no clock.

**The power-on maps.** The reset gives the stores their first value: channel c of a stream on cluster c of its own
port, as far as the stream's default format and the port have both. Until the processor's restore ends, the stores
follow the formats. A restored format with fewer channels takes the mappings of the missing ones away. The walk copies
one place in each clock from the stores to the crossbars, over and over, and once more after that end. A restore that
never ends keeps the maps in this state until the next reset.

**Software's write of an output map** names no cluster, only a capture word. If the word is enabled, the first cluster
of the stream's own port with that word becomes the owner's cluster. When the port has none, or the word is not enabled,
the place reads back as not mapped, and the crossbar takes the word all the same.

**PP_STAT.** In the all-fabric placement the four `pp_stat_*` outputs report both restores as one, the processor's and
the one of the maps. `done` waits for the second. `blank` says that neither found a valid record and neither failed. In
the split placement they repeat what the firmware reported, and it reports before it replays its saved maps.

**The input loopback** (`INPUT_LOOPBACK_P`) adds clusters that carry a listener's channels back to the talkers.
`input_loop_invalidate_w` is high in the clock after a change of an input map, whoever made it, and in the reset.

**Read only so that lint does not report them.** `unused_edit_value_w` reads the edit's value field, which no step
uses. In the split placement `unused_restore_w` and `unused_record_face_w` read the inputs that only `KL_map_records`
needs, and `unused_records_w` in the datapath reads the outputs that only `KL_pp_shadow` needs.

The clock is `axis_clk`. `axis_resetn` is asynchronous and active low.

## How to modify

No parameter has a default, so `milan_datapath` names every one. [README-parameters.md](../README-parameters.md) lists
them.

- **More than eight streams or eight channels.** The stores' sizes follow the shape. The words do not: a stream and a
  channel have three bits each, and a crossbar's address has six (`map_render_wr_t` and `map_capture_wr_t` in
  [`KL_map_pkg`](../KL_map_pkg.sv), and the register window's `map_csr_wr_t`). All of them have to grow together, with
  both crossbars and [CHANNEL_MAP_64.md](../../../../docs/CHANNEL_MAP_64.md).
- **Another check of a mapping.** Add it to `istream_ok_c` or `ostream_ok_c` in `amap_edit_validate`, and nowhere else:
  the restore of the saved maps goes through the same check.
- **Another step of an edit.** Add its verdict to the case in `amap_edit_validate` and its effect to the case in
  `amap_edit_commit`. Two askers have to send it: the processor or the firmware, and the walk in `KL_map_records`.
- **Another power-on map.** Change `amap_in_image`, or `amap_out_image` with `amap_out_words`. Every mapping in it must
  be one that a controller could add, because a restore removes and adds this set through the edit face. In the
  all-fabric placement one refusal rolls every map back. In the split placement the firmware goes port by port, and
  only the refused port falls back.
- **Another writer.** Write the store and the crossbar's port together in `amap_edit_commit`, and make it wait for the
  four others. The ports have no arbiter: two writers in one clock would lose one word.

A change takes effect at the next elaboration; nothing here is configured at run time.

## Impact and check

This module decides what every cluster plays and what every talker sends.
- A store that differs from its crossbar gives a controller one answer and the listener another sound.
- A check that lets a bad mapping pass opens a route to a channel that is not there.
- A hold that never falls keeps every edit waiting until the next reset.

These suites would see it, all through the datapath:
- `milan_dp`, its `qseam` legs: the answers and the changes on the edit face, clock by clock, and software's write on
  every clock around an edit that opens, is refused, gives up or commits;
- `milan_dp`, its `dynmap`, `maprec8` and `maprec4` legs: the power-on maps, the CSR hold and the saved maps, from the
  controller's command to the memory. `dynmap_mutants.py` and `query_seam_plants.py` plant their defects in this file;
- `milan_dp`, its `split` leg, with the edits from the mailbox's side;
- `milan_dp`, its `run-refusals`: a store one bit too narrow, and a deadline that does not fit its counter;
- `tb/verilator/input_loopback_dp`, the only bench that builds the `INPUT_LOOPBACK_P` branch in the datapath, and only in
  the split placement. No row of the [move proof](../../../../docs/testing/MOVE_PROOF.md) builds it;
- `milan_dp_render` and `capture_coherence`: the sound that follows the maps;
- the publication census, `sw/mailbox/publication_census.py`, which reads this module with the datapath
  (`census_elab.MOVED`). Three planted defects hold that.
