# KL_map_records

**Level: Developer · Saved channel maps · writes each Stream Port's map to its record, and restores it at power-up**

[`KL_map_records`](../KL_map_records.sv) keeps the dynamic audio maps over a power cycle (Milan v1.2 5.3.9.1 and
5.3.10.1). Each Stream Port with a dynamic map has one record in the non-volatile memory: `0x60 + p` for
STREAM_PORT_INPUT p, `0x70 + p` for STREAM_PORT_OUTPUT p.
It is instantiated in `milan_datapath` as `g_af_amr.u_map_records`, in the all-fabric placement only. In the split
placement the firmware owns the saved maps, and the datapath builds no instance.
The maps themselves, their edit server, the boot writer and the millisecond tick stay in the datapath.
Its harness is [`tb/verilator/map_records`](../../../../tb/verilator/map_records/README.md).

## Contents

- **[How it works](#how-it-works)** -- The record, the writer and the restore, each traced from its first event to its end.
- **[How to modify](#how-to-modify)** -- The parameters, and what a longer record, another deadline or another step needs.
- **[Impact and check](#impact-and-check)** -- What can break, the suites that would see it, and how to undo the move.

## How it works

One state machine, `amr_fsm`, runs the restore once and then serves the writer. The two share the latch that holds one
port's mappings, the byte counter and the crc.

**The record.** Eight header bytes, `{magic 0x1722, layout 2, record id, payload length, crc16}`, then the payload,
big-endian. The payload is the port's mappings in GET_AUDIO_MAP order, 8 bytes each, then unused entries of eight
`0xFF` up to the port's capacity. The capacity is the port's clusters for an input. For an output it is eight entries
for each talker source, or the clusters when they are more. The crc covers the header without the crc, and the payload.
An empty map is a record of unused entries, so it is not the same as an erased one.

**The writer.** Trace one change:

1. The edit server accepts a changed mapping and pulses `amap_edit_live_wr_p`. The port's bit of `amr_dirty_r` rises
   on the next clock, and the 500 ms window opens.
2. The window ends. The machine looks for a dirty bit, one record per clock, starting after the last one it wrote.
3. It waits for a clock with no edit open or asked for, and latches the port's live map in that clock. The latched set
   is therefore one that a finished command left.
4. It runs the record once through the crc, then asks for the memory with `amr_req_r`. `amr_rid_w` names the record and
   `amr_plen_w` gives the length of its payload in bytes.
5. `mrec_gnt_w` answers, and the bytes go out, one per clock of `amr_wvalid_w` and `mrec_wready_w`.
6. `mrec_done_w` clears the dirty bit, unless the port changed after the latch. Such a record stays dirty and is
   written again.
7. The search goes on until one full round finds nothing dirty. The next change opens a new window.

An attempt fails when the memory reports an error, or makes no move for `AMR_MEM_TMO_MS_P` milliseconds. It is tried
again after 500 ms with a fresh latch. The third failure gives the record up and raises `amr_alarm_r`, which stays up
until a reset. Later changes are written all the same.

**The restore.** It starts when the processor's own restore has completed (`pp_restore_done_w` with no cause and no
roll-back). After any other end there is nothing to restore, and `amr_rs_hold_r` falls at once. From reset to its end
`amr_rs_hold_r` holds the maps: no controller reads or edits one, and the entity is not advertised.

| Stage | For each dynamic port | Why |
|---|---|---|
| 0 | REMOVE the reset set, the power-on map less what the restored formats do not carry | a saved set must not meet another port's reset set |
| 1 | read the record once; ADD its set when it is well formed | the edit server judges each mapping as it judges a controller's |
| 2 | ADD the reset set back to each port whose record was erased, malformed or refused | such a port must not end empty |

Each edit is one transaction on the map edit face: open, every mapping judged, commit, every mapping written, finish.
The walk drives that face while `amr_own_r` is high.

The walk fails when the memory reports an error, ends a read early, makes no move for `AMR_RS_TMO_MS_P`
milliseconds, or keeps the whole restore longer than `AMR_RS_AGG_MS_P`. It also fails when the server refuses stage 0
or stage 2. Then `amr_rb_r` pulses for one clock, the datapath puts every map back to its reset set, and
`amr_rs_fail_r` stays up. No partly restored map remains.

The clock is `axis_clk`. `axis_resetn` is asynchronous and active low. It clears every register here and sets
`amr_rs_hold_r`.

## How to modify

The module takes seventeen parameters and gives none a default, so `milan_datapath` names every one.
[README-parameters.md](../README-parameters.md) lists them with their ranges and pairings.

- **Another record format.** Change the byte in `amr_frame_byte`, the judgement in `AS_RRD`, and `AMR_LAYOUT_C`
  together. `scripts/check_nvm_record_space.py` compares that number with the processor's own layout, and the page
  [SAVED_STATE_MATERIALIZATION.md](../../../../docs/design/SAVED_STATE_MATERIALIZATION.md) describes the format.
- **A larger shape.** The cursors are eight bits and the byte counter eleven. `g_amr_shape_check` stops the build when
  a map would not fit them or its record.
- **Another deadline.** The three `*_MS_P` parameters, at most 2000 ms. The 500 ms of the window and of the wait
  between attempts are fixed in the machine.
- **Another step of the walk.** Add a state to `amr_st_e`. If it waits for the memory, add it to `amr_waiting_w`: the
  deadlines count in those states alone.

A change takes effect at the next elaboration; nothing here is configured at run time.

## Impact and check

This module decides which audio routes an entity has after a power cycle.
- A wrong restore brings the entity up with routes nobody set.
- A lost dirty bit loses a controller's last change at the next power cycle.
- A hold that never falls keeps the entity silent on the network.

These suites would see it:
- the module harness, `tb/verilator/map_records`: four shapes, every defect a record can have, every way the memory can
  fail, a change on each clock of a write, random power cycles, and 75 planted defects;
- `milan_dp`. Its `dynmap`, `maprec8` and `maprec4` legs run the same paths from the controller's command to the
  memory window and back (`[MAPREC]` lines). `dynmap_mutants.py` plants most of its map record defects in this file;
- `scripts/check_nvm_record_space.py`, which reads the record ids and the layout number from this file;
- the publication census, `sw/mailbox/publication_census.py`, which reads this module with the datapath
  (`census_elab.MOVED`). Five planted defects hold that.

The module's lines were moved out of `milan_datapath` verbatim. Reverting the pull request that made the module puts
them back unchanged.
