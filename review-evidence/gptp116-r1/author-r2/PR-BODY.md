Closes #116

## Cause

An Announce reserves the engine's one frozen Announce context with its priority word, bank word 8. The parser writes that word one clock after the priority2 octet, frame index 66.

The release countdown was armed at end of frame only if the context was already reserved:

- A frame cut to 67 octets ends one clock before the write.
- A frame cut to 68 octets ends on the same clock, while the reservation still reads clear.

Both are shorter than any Announce (64 octets, 802.1AS-2011 Table 10-7, plus the Ethernet header). So the parser refuses them and raises no event, and nothing released the context. From then on the engine dropped every Announce (counted only in `dbg_ev_drop_o`), and BMCA never adopted a better master until reset (802.1AS-2011 10.3.10.2.1, 10.3.11).

## Fix

`hdl/top/KL_gptp_engine.sv`: every captured frame now arms the release countdown at its end of frame, whether or not it has reserved the context yet. The `ann_ctx_busy_r &&` term is removed from the arm condition. The comment directly above the arm gives the reasoning, and the reservation comment states its bound.

- **Frames that reserve before their end:** unchanged. This is every frame long enough to be accepted, and any frame poisoned after word 8. The accepted event still cancels the countdown; the handler's END or a failed push still releases.
- **67- and 68-octet frames:** the countdown releases the reservation three clocks after end of frame. That is after the word-8 write in both cases.
- **A captured frame that reserves nothing** (not an Announce, or cut before index 66): it found the context free at its start, and its countdown expires before the next frame's word-8 write (no sooner than 67 clocks after that frame's start). So its release finds the context still free.
- **A chaser,** a frame that started while the context was owned, must not arm. Its release would free the context of an owner still queued, and the next Announce would be captured over it. The capture flag left in the arm condition is what prevents this. Since the first review, a check and a mutation control pin it (below).

### Known exception (#118)

Found in review; pre-existing on main, unchanged here. A one-octet frame raises SOF and EOF on one beat, and the arm reads the capture flag before that beat's SOF assignment updates it. So it judges the frame by its predecessor's flag.

Such a frame, arriving after an accepted Announce's event and before that Announce's handler ends, therefore arms a release of the context the Announce still owns. A parent that drops frames shorter than 9 octets ahead of the engine never presents one; the milan-fpga integration does. The comment beside the arm states the exception, and #118 tracks the fix.

### Why not the other direction

The other direction was to reserve only on the accepted end-of-frame qualification. That qualification appears with the event, two clocks after end of frame. But a zero-gap successor's start is qualified one clock after end of frame. Refusing that successor would need a second "pending" flag, and that flag would itself have to be released on every refusal: the same hazard, moved. The early reservation at word 8, which keeps source and path staging intact for the deferred event, stays as it is.

## Timing

No logic is added. The countdown's load condition loses one AND input. The follow-up commits change comments only under `hdl/`: preprocessing every RTL file with comments stripped gives identical text before and after them.

An open synthesis of the engine before and after the fix (sv2v, then yosys, both generic gates without ABC and `synth_xilinx` LUT mapping) gives these input cones:

| Register | Generic gates, before → after | LUT-mapped, before → after |
|---|---|---|
| `ann_fin_wait_r` (each of 3 bits) | one AND and one input fewer; depth 6/6/8 unchanged | one input fewer; depth 4 unchanged |
| `ann_ctx_busy_r` | identical: 51 cells, depth 15 | identical: 16 cells, depth 5 |

The out-of-context vendor synthesis was not rerun.

## Tests

- **Engine phase 8q** (`tb/verilator/engine/sim_main.cpp`).
  - **The cut Announce** (59 checks). From mastership, a better master's Announce is cut to 67 octets; separately, to 68 octets; then to both in turn.
    - Each cut copy must be one parser drop and must publish nothing. The whole Announce must then not be dropped by the engine and must be adopted. Its degrade hands mastership back.
    - At the parent commit, the phase fails at its first case: the better master is not adopted, and the engine drops both of its Announces. The context then stays held for the rest of the run.
  - **A chaser releases nothing** (4 checks). From mastership, with dispatch stalled behind a Pdelay response:
    - owner A is queued;
    - chaser B follows at once;
    - Announce D follows B after 40 clocks, longer than the countdown.

    B and D must both be counted drops, no commit may name D's grandmaster, and A alone must be adopted.
- **Mutation arm** (`tb/verilator/engine/p116_mutants.py`, four controls). Each one fails its named checks:
  - the defect itself;
  - a countdown that misses a reservation made after end of frame, so 67 octets stay held;
  - a countdown that misses a reservation made on the end-of-frame clock, so 68 octets stay held;
  - a countdown armed at every end of frame, captured or not, so the late Announce behind a chaser is captured over the owner and commits.
- **Exploratory sweep** (not committed). Every cut length from 1 to 89 octets of the 90-octet Announce, in both orders. At the parent, exactly 67 and 68 hold the context; on this branch, none does.
  - Sent with zero gap after a 67-octet cut, the next Announce is adopted.
  - After a 68-octet cut, the zero-gap next Announce is refused, as after any Announce poisoned past word 8, and the one after it is adopted.
- **Consumer.** The consumer's pin was moved to this branch alone, and its constrained-random field campaign was rebuilt and rerun with nothing else changed. The microcode image is byte-identical.
  - Eight seeds whose storms cut an Announce to 67 octets, 68, or both: each fails at the old pin, on exactly the issue's check ("still adopts the master after the storms"), and passes on this branch.
  - Six seeds with no such cut pass at both.

## Checks

`make` at the head: exit 0.

| Target | Result |
|---|---|
| contract | PASS |
| microCPU | 768/768 |
| parser | 482/482; mutation arm 35/35 |
| engine | 2365/2365 in each of the three shipping passes; 61/61 in the priority1-255 pass; mutation arm 181/181 (the control and 180 mutants, the four #116 controls among them) |
| gaskets | 81/81 and 5/5 |
| tsngen | 290/290 and 4/4 |
| bench | tag test PASS |
| lint | clean |
| docs, diagrams, source evidence | PASS |

`make ooc` was not run.

## Documentation

- HDL guide: the chasing-Announce sentences stay together. A refused Announce may already hold the context and frees it three clocks after end of frame; a chasing Announce never frees it; a one-octet frame can free it early (#118).
- Test guide: the new phase, the chaser check and the four mutation controls.
- Source evidence: seven engine anchors moved down by the added comment lines.

## Not in this change

- The one-octet exception: tracked in #118.
- The issue's optional item, the engine drop counter in the consumer's co-simulation state dump, belongs to the consumer's harness. The engine already exports the counter as `dbg_ev_drop_o`.
