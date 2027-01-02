<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# mbx: the packet-mailbox fabric skeleton, through both bus adapters

`make` builds and runs nine things, exit 0 = all green:

1. `run-wb`: the checks of [`suite.hpp`](suite.hpp) on `KL_mbx` behind
   `KL_mbx_wb` (Wishbone, the on-chip RISC-V's bus), then the bound-talker
   table's timing checks, which need a stream that can stall, and last the
   receive side's and the register read's (#870), over every clock before.
   Registers are also written and read as close together as the adapter
   allows, and across a reset ([`suite_access.hpp`](suite_access.hpp), #1321).
   From request to request that is two clocks after a write and three after a
   register read on Wishbone, as for every access of the suite. On AXI4-Lite
   it is three for a write behind any access, four for a read behind a write
   and five for a read behind a read; the suite's single accesses there come
   later. Even two clocks can hide a write that lands a little late: only
   `run-decode`, at the mailbox's own port, sees one clock;
2. `run-axil`: the same checks on `KL_mbx` behind `KL_mbx_axil` (AXI4-Lite,
   a hard core's bus), then the adapter's own handshake checks
   ([`axil_checks.hpp`](axil_checks.hpp));
3. `run-wrap`: the same checks with the mailbox inside the control host
   interface wrapper (`KL_chi_top`, #1096), through each adapter;
4. `run-entries`: the same checks inside the wrapper, with the stream entries
   of four images (#1431): nine sources and nine sinks, two and two, one
   source with two sinks, and one and one, the smallest. Each run prints both numbers. The builds above have
   all sixteen of the contract. The bench gets the two numbers from the
   Makefile, and [`test_ctrl_crossing.py`](../../../sw/litex/test_ctrl_crossing.py)
   checks that each image's mailbox gets the numbers of its own config;
5. `run-cosim`: the control-plane firmware (ADP and ACMP) run on the RTL
   and on the host model, one scenario, compared frame by frame; the
   firmware library is rebuilt when any firmware source or header changes,
   and the binary relinked whenever the library is newer, so a firmware-only
   change never runs a stale binary; the shared pin check (`make
   stack-pin`) is a prerequisite of every target that compiles against
   `third_party/tsn-c-stack` (the firmware library, `run-cosim` and
   `run-if2`), so whichever runs alone refuses a checkout off its gitlink or
   differing from it before building it;
6. `run-if2`: the same checks on the contract elaborated for two AVB
   interfaces (`gen_mailbox.py --variant-interfaces 2`, written into
   `obj_if2/gen`, never the tree), through both adapters and on the host
   model ([`model_main.cpp`](model_main.cpp)), so the own-MAC and
   bound-talker checks run on two real interfaces;
7. `mutants-quick`: eighteen planted RTL defects, each caught by the check it
   names ([`mutants.py`](mutants.py), see below);
8. `dma-mutants`: `run-dma`, the split placement's record mover
   ([`KL_mbx_dma`](../../../hdl/milan/mailbox/KL_mbx_dma.sv), #665) on its own
   bench ([`dma_main.cpp`](dma_main.cpp)): its host port answered by a model
   of `KL_mbx`'s as merged (one request, none until its answer; a register
   read answered two cycles after its request, a ring read or any write the
   cycle after, #870), its DMA port by an AXI4 memory with seeded stalls and
   an error range, checks D1 to D11 (a move leaves memory or the ring as the
   driver's word loop would, bursts inside a 64-byte line, the CPU's access
   held through a move with its own strobes, a move started beside a CPU
   access, refusals, error responses that end a move at their burst, reset,
   each request's fields held through its answer, every length the 12-bit
   field takes, 4092 to 4095 included, and a CPU register read answered at
   its two-cycle answer, alone, behind a move and in the cycle a move starts,
   with no request on the port while one awaits its answer); then its 25
   planted defects ([`dma_mutants.py`](dma_mutants.py)), each caught by the
   check it names, `cpu-answer-one-cycle` among them: the one-cycle answer
   routing that `KL_mbx`'s two-cycle register read broke; and
   `ring-address-a-step-behind`, the ring address register a word behind its
   index (#927);
9. `run-decode`: the register decode and access of the emitted `KL_mbx.sv`
   against the contract (#1321, [`decode_check.py`](decode_check.py),
   [`decode_main.cpp`](decode_main.cpp)). It runs on five contracts, because
   a decode can be right for the tree's and wrong for another the generator
   accepts: the tree's, two interfaces, a half-empty bound-talker table, a
   publication block at another base, and tables of five entries with the other
   two blocks at another base. It also runs on five images, each with fewer entries
   than its contract (#1431). [Its checks](#the-decode-on-its-own) and
   their planted defects are below.

`make census` runs [`publication_census.py`](../../../sw/mailbox/publication_census.py)
`--check --selftest` (#665, comments 6092086337, 6094461419, 6097292237 and
6100024293). It elaborates `milan_datapath.sv` with the recipe, the sv2v and
the Yosys of CI's elaboration gate
([`census_elab.py`](../../../sw/mailbox/census_elab.py)), every other module a
blackbox cell but the ones a move took out of the datapath
(`census_elab.MOVED`, flattened in), in every shape the builder builds: run.sh's recipe at the
module's default parameters, and each `configs/*.yaml` (five at this head,
from one to eight streams) with its generated header directory, the
parameters `endstation_builder.datapath_params()` states for it and the
define `SYNTHESIS`. It reads each netlist, never the
text, so the form a read is written in does not matter. Its population is the nets
the processor wrapper cell's class-D ports (checked against the wrapper's own
class-D sections) and its started level drive, each with that port as its only
driver. From each net it follows every cell to the first named net, the
read's consumer, and from there every cell and net onward. Only the CSR cell's
read-back inputs and the wrapper cell's GET_STREAM_INFO face, each named by
cell and port, stop it; every other input, every datapath output and a cell
with no output are the wire. Each read must map to a block field or a ruled
exclusion, and a status or answer-face read must stay off the wire, in every
shape; the shapes must agree on the population, the reads and each read's
classes of cone end. Its self-test elaborates a planted copy for each of 128
defects, among them every escaping probe of the reviews and the reads only a
multi-stream or loopback shape builds, each at a shape that builds it, runs
two against tool stand-ins off their pins, and plants two in its table; each
must be refused by its own words. Its controls must give no finding, among
them a moved module that only another shape or the split placement builds.
It then removes each rule of
[`census_rules.py`](../../../sw/mailbox/census_rules.py) in turn and requires
the arms planted against it to be let through. Since
contract 2.3 it also names every port of the wrapper cell under one class
([`census_ports.py`](../../../sw/mailbox/census_ports.py)) and follows each G
output's cone to its ruled terminals; its plants (`port_arms`) ride on arms
that already elaborate the tracked sources. Its second population
([`census_split.py`](../../../sw/mailbox/census_split.py)) elaborates each shape
again with `CTRL_SPLIT_P = 1` and requires every `i_ctl_*` and `o_ctl_*` port, a struct field by field,
of that datapath in one class, each consumed as the wrapper port it stands for
was, with its own rules (`split-*`) and arms (`SPLIT_PLANTS`, `split_arms`).
`paired_arms` plants one error in both tables. The census needs
sv2v and Yosys on `PATH` (or named by `SV2V=` and `YOSYS=`) at the versions
`rtl-fast.yml` pins, and refuses any other, which is why `make` does not run
it and CI runs it in `rtl-fast`'s `publication-census` job; `CENSUS_JOBS=`
sets how many copies elaborate at once (2).

`make mutants` runs [`mutants.py`](mutants.py), every planted defect in
its table; the default `make` runs eighteen of them (one per leaf, one in
the skeleton, one in the filter's tuple, one in the publication block, one in
the face block, one per timing cut of #870, the held frame's of #917, the
merge's MRP first of #1109, the registered choice and occupancy of #1417, the
registered room of #1424, and a missing entry of #1431, `--quick`; `QUICK` in `mutants.py` lists them).
Both first look for the text of every planted defect, and stop with an error
when one is missing.

The contract is [`sw/mailbox/mailbox.yaml`](../../../sw/mailbox/mailbox.yaml);
the design is [MAILBOX_SPLIT.md](../../../docs/design/MAILBOX_SPLIT.md).

## Contents

- **[The top and the bench](#the-top-and-the-bench)** -- One KL_mbx behind the adapter HOST_P selects, driven a clock at a time through real bus handshakes.
- **[What the checks expect](#what-the-checks-expect)** -- Each check group and the contract sentence it grades; the same checks also grade the host model; the AXI4-Lite build adds the handshake rules.
- **[The co-simulation](#the-co-simulation)** -- The firmware on the RTL and on the model, one scenario, the same frames at the same millisecond.
- **[Planted defects](#planted-defects)** -- Every defect of the table in a scratch copy, each caught by the check it names, after the unmodified builds as positive controls; eighteen run in the default make, without the controls.
- **[The decode on its own](#the-decode-on-its-own)** -- Every word of the window against the contract, and accesses at successive clocks, with no adapter in between.
- **[Run](#run)** -- The make targets.
- **[The legs in CI](#the-legs-in-ci)** -- How three workers run the bench once between them.

## The top and the bench

[`tb_mbx_top.sv`](tb_mbx_top.sv) is wiring: one `KL_mbx` and the one
adapter `HOST_P` selects; the other adapter's outputs are driven to zero, so
a check cannot pass through the wrong one. [`bench.hpp`](bench.hpp) drives it
a clock at a time: every host access is a Wishbone or AXI4-Lite transaction
with the bus's own handshake, the ingress stream offers one byte per cycle at
the RTL's pace, the TX sink takes bytes under a programmable ready pattern,
and a modeled millisecond is one `ms_tick_p_i` pulse and 23 idle clocks.
On the AXI4-Lite build every clock is also a structural probe: before the
edge, each AXI input is moved in turn with the clock held (every VALID and
READY flipped, addresses, data and strobes scrambled) and every AXI output
must stay where it was (AMBA AXI, IHI0022H, A3.1.1 and A3.2.1).

On every build every clock also carries two receive-side checks (#870).
They are wired into `tb_mbx_top` only under `BENCH_P=1`, which the
Makefile's recipe sets; the default, 0, is the SoC's wiring, which the
mailbox's out-of-context area recipe synthesizes
([Measured area](../../../docs/design/MAILBOX_SPLIT.md#measured-area)). A build
without it fails U0, since it then sees no ring word written:

- **The host port outside a request.** Between the adapter and `KL_mbx`,
  the address, direction, data and strobes carry the bench's noise in every
  cycle `host_req_i` is low (a 64-bit LCG, the same run to run). `KL_mbx`
  reads the port with `host_req_i` only. A mailbox that decoded the bus of
  any cycle but its request's would answer from the noise. The adapters hold
  their request, so without the noise that defect would pass.
- **The head before its data.** The top probes the receive ring write port
  that the rings take, and the heads and tails `KL_mbx`'s registers read.
  Before each edge the bench counts a ring word written while the head of
  that cycle already covers it, under `RX_HEAD` and at or past `RX_TAIL`. A
  read in that cycle would take the stale word. That is a head published
  before the data it covers, which no access through the host port can see
  by a cycle.
- **What the cuts leave on the port (#870, the next cut).** The top also
  probes the ring write port's word, the receive verdict's two cycles (taken,
  then acting) and the register read multiplexer's selects in the cycle it is
  sampled. The bench records the port's address and word in each cycle it
  writes nothing (W0), the byte offered in each verdict cycle and every
  frame's gap from its last byte to the next byte taken (V0, V1), and every
  register read two selects answer (S0).

## What the checks expect

The expectations are the contract's sentences, and the frames are written
from the clauses ([`frames.hpp`](frames.hpp)), never from the RTL or the
filter table. Register offsets and field positions are the generated
`mbx_contract.h`.

| Group | What is checked |
|---|---|
| R0, R1 | identity and capabilities, reset values (every bound-talker entry included), each writable register's mask (each entry's `BOUND_EID` every bit, `BOUND_EN` one bit, each at its own address), read-only registers ignore writes |
| R2 | a partial-strobe write is refused, counted in BUS_ERR and raises a sticky ERR; a disabled cause leaves the line low; write-1-to-clear |
| F0 to F2 | a closed channel stores nothing; ENTITY_DISCOVER for entity_id 0 or this entity passes, whole, byte k in word 2 + k/4 at bits 8*(k%4); foreign and truncated ADPDUs, and AVAILABLE or DEPARTING with the bound-talker table empty, do not; the RX level and the interrupt follow RX_TAIL |
| C0 to C4 | ACMP by talker or listener entity_id, AECP by target, MAAP range overlap with message types, MSRP and MVRP whole (the MRPDU at byte 14), tagged, foreign and too-short frames nowhere |
| Q0 | the full tuple (lane FC, [product ownership](../../../REQUIREMENTS.md#1-product-ownership)): one valid frame per table row (ADP, ACMP multicast and own unicast, an AECP command and a response, MAAP multicast and a DEFEND to own unicast, MSRP, MVRP) reaches its channel whole and counts nothing |
| Q1 to Q5 | each row's frame changed one element at a time: tagged (no ring, no count); to another destination, under another control EtherType, with the unassigned AVTP subtype `0xFD`, or for MSRP and MVRP as AVTP (no ring, counted once each in `FILTER_MISMATCH`); a non-control EtherType (no count); the identity term refused, both AECP directions included (no ring, no count) |
| Q6 | untagged AAF and CRF, to a stream address, the ADP address and the own MAC, never delivered and counted once each; tagged AAF and CRF counted nothing |
| Q7 | the CONTROLLER_AVAILABLE response for this controller delivered whole; one for another controller dropped even to this target; every message_type sent both ways: even ones pass on target_entity_id only, odd ones on controller_entity_id only |
| Q8 | the own MAC per interface: on every interface index the stream can name, each interface's own MAC passes AECP, the ACMP tolerance and a MAAP DEFEND only on its own interface, with the record's IF that index, and counts once elsewhere; a MAC differing in its high or low part; a rewritten own MAC |
| Q9 | `FILTER_MISMATCH` judges the tuple whatever `FILTER_EN` holds, counts five failures as five, and sets `IRQ_STATUS.ERR`; valid, tagged, identity-refused and short frames leave it and ERR alone |
| Q10 | tuple and identity refusals take no token: a full burst passes after them, the frame past it is held and only the one behind that counts in RATE_DROP |
| Q12 | the adp channel's bound talkers (lane F3 round 2, #665 comment 6029368753): with the table empty no ENTITY_AVAILABLE passes; an enabled entry's talker passes as ENTITY_AVAILABLE and ENTITY_DEPARTING, whole and uncounted, and under no other message_type, ENTITY_DISCOVER included; another talker, an identity differing in either half, a frame that ends inside entity_id (even when its bytes, right-aligned, are an entry) and an entry with `BOUND_EN` clear are dropped uncounted; the last entry, a rewritten entry and every entry at once; DISCOVER's own terms unchanged |
| Q13 | the table read is the arrival interface's: a talker bound on interface i passes there only, with the record's IF i, and on another interface or an index with no interface reaches no ring and counts nothing |
| Q14 to Q17 | the table compared byte by byte as the identity arrives (lane F3 round 3, #665 comment 6032450078): the bound talker right after another talker's frame passes, and right after that one differing in its first identity byte only does not; an identity differing from the entry in any one of its eight bytes is refused; `BOUND_EID_LO`, then `BOUND_EID_HI`, rewritten with `BOUND_EN` still set takes effect; after a reset every entry reads 0 again, an entry enabled with no identity written holds talker 0, and one with `BOUND_EID_HI` alone written holds that word and 0 |
| Q18 to Q21 | the table's timing, on the RTL only (the model's frames arrive whole): a frame stalled inside its identity passes, but not while its entry's `BOUND_EN` is cleared and set again, or set again alone, even with the copy made by the verdict; another entry's words read back while an entry is copied, and both then pass; `BOUND_EID_LO` rewritten at each of 32 clocks after `BOUND_EN` is set again, the new talker passing and the old never |
| Q24 | on the RTL only (#1431): a talker enabled while its frame waits is compared after one round of the entries that the image has, wherever in the round the copier stands when it is enabled |
| Q22, Q23 | the table's interface, on the RTL only (lane F3 round 4, R530-2-F1): on each interface, a bound talker's ENTITY_AVAILABLE with another talker's frame on another index right behind it, so the next frame is presented at the verdict, passes alone with the record's IF its own; with two interfaces, Q19 again on every interface past the first, the owed copy gating that interface's entry |
| Q11 | the MAAP DEFEND (IEEE 1722-2016 B.2.1): a DEFEND to the own MAC delivered whole and uncounted; a PROBE, an ANNOUNCE and every reserved message_type there, and a DEFEND to a foreign unicast, never delivered and counted once each; a DEFEND to the own MAC for a range beside this entity's dropped uncounted; a multicast DEFEND still delivered; a DEFEND cut at byte 14 (no message_type: counted) and at byte 15 (no range: uncounted), then the next DEFEND delivered |
| D0, D1 | the ring fills to its last whole record; a frame the space cannot hold, or one over the channel's limit, counts in RX_DROP and never touches an unread record |
| N0 | RX_DROP, RATE_DROP, TX_ERR and RX_PASS of every channel by value (#1321), each count of a channel different from its other three |
| N1 to N5 | the entries that the image has not (#1431, [`suite_entries.hpp`](suite_entries.hpp)), with a value of its own in each one it has: every register of every missing source, sink and bound talker is tried, and their number is the one the contract and the two counts give (N1); each reads 0 after a write of ones, right behind a read of ID (N2); none of these writes moves a register, a field of `pub_o` or a field of `face_o` of an entry that the image has (N3); while a commit waits, such a write is not refused and not counted, and one to the last source and the last sink is (N4); a write of a missing register with a partial strobe is refused and counted, as at any address (N5). With all sixteen entries nothing is missing, and N1 expects 0. That the last entry works is in the checks of each block, which go up to it: R1, Q12, P1, P2, F1 |
| T0, T1 | the token bucket and its refusal (#917): a burst of its depth passes, the frame past it is held (RX_HEAD covers the burst only) and committed at the next refill, not before, RX_HEAD then covering it, byte for byte and with the NOW_MS of its arrival, and only the frame behind it counts in RATE_DROP; the held frame spends the refill's token, so the next frame is held in its turn; then one frame per refill period, the next held and the one behind it refused, which never reaches the ring |
| B0 to B4, B7 to B9 | the held frame (#917; #665 ruling item 2), on the AECP channel: fifty READ_DESCRIPTOR commands sent one in flight (#917's workload; a pipelining controller's second command behind a held one is refused), each at line rate as the one before it is delivered, all delivered, in order and byte for byte, none counted anywhere, the burst at once and every later one within one refill period, with no IRQ_STATUS.ERR (B0); three commands back to back on one token: the first delivered at once, the third, behind the held second, dropped and counted in RATE_DROP with ERR, the second delivered at the next refill, the third never (B1); a controller sending a command a millisecond, one in flight, losing none of a hundred (B2, the hardware finding); a reset forgetting the held command, the bucket full again (B3); a tail ahead of RX_HEAD inside the held record leaving no free word, the next frame in RX_DROP, and the held record committed whole once the tail is back in range (B4); the ring filled to room for one more record, which the held one takes: the frame behind it counted in RX_DROP and not RATE_DROP, every unread record and the held one byte for byte (B7); a frame the identity term refuses, one cut inside target_entity_id and one ending before the subtype behind a held one, counted nowhere and setting no ERR, the held record then committed whole (B8); a frame held when FILTER_EN closes its channel committed at the next refill, and nothing more taken or counted (B9) |
| X0, X1 | TX records leave byte for byte under backpressure, in commit order between ATDECC and MAAP channels; a wrong KIND, non-zero reserved bits in word 1, an unknown interface, a short or long LEN, or a payload past TX_HEAD is refused once and flushes the ring |
| X2 | MRP first, then commit order across the other channels (#1109): ACMP, ACMP, then AECP committed behind a stalled ACMP frame leave 1, 1, 2; after an SRP frame, AECP, ACMP, ADP leave as committed; SEQ 0xFFFF before 0x0000; equal SEQs by channel index, not from the channel served last; behind a stalled ACMP frame, two SRP records committed after ACMP, AECP and MAAP records leave next, the rest as committed, every frame whole |
| X3 | RTL only (`run_tx_timing`, the model's frames leave whole): an SRP record committed while an AECP frame is part sent waits for that frame's last byte, then leaves before the ACMP record committed earlier; the AECP frame is whole. A reset while an AECP frame is part sent: nothing leaves after it until a record is committed, no byte of the cut frame leaves again, and an ADP frame part sent then, with ACMP and SRP records committed behind it, leaves as ADP, SRP and ACMP, each whole |
| X4 | on the RTL only (#1417, [`suite_evt.hpp`](suite_evt.hpp)): on every channel a record's first byte comes the clocks after `TX_HEAD` that its reads take; a second record committed on the channel in each clock of the first one's scan, reads and check: both leave whole, `TX_ERR` stays 0 |
| X5 | on the RTL only (#1417), on every channel: a record of one and of two words more than `TX_HEAD` covers is refused, counted once, and no byte leaves; a ring filled to its last word and committed with one write leaves whole and in order |
| J0 to J11 | on the RTL only (#1417, [`suite_evt.hpp`](suite_evt.hpp)): the clock, the four words and the ring index of every event record, and `EVT_HEAD` after its last word (J0); in each clock around the choice and the post: the link changing back (J1), a second pulse of each counted source (J2), another source, slot or interface coming up (J3), a cancel and a second arm of the timer (J4), the tick switched off (J5), the holdoff epoch ending and the same or another descriptor changing (J6), `EVT_TAIL` going out of range, three, four and eight words freed in a full ring, and a tick beside the release (J7), and a reset (J8); which deadlines passed, on both sides of 2^31 ms and of 2^16 ms (J9); the order of all sources that waited for room, of two slots and of two descriptors, and with two interfaces that of a change on both in one clock, for each source (J10); more than 2^16 records over the wraps of SEQ and of `EVT_HEAD`, each into a ring just released, with one change more that waits (J11). J4, J5 and J7 also require that the sweep met every clock from two before the post to two after |
| I0 to I5 | on the RTL only (#1424, [`suite_room.hpp`](suite_room.hpp)): on every channel, a record is stored with exactly its room, one word more or a whole ring, and counts in RX_DROP with one word too few or 0 to 3 words, and no unread word changes (I0); the room ending before each word of a frame, released before that word comes (stored) or right after it (dropped once), and a frame that a reset cuts there (I1); frames back to back for a full channel and an empty one, in both orders, two for one channel with room for one or for both, and frames beside a channel whose `RX_TAIL` is inside its held record (I2); `RX_TAIL` written in each clock around the last byte: two clocks before it counts, later does not (I3); a frame takes a clock for each byte and two more (I4); I2's two cases again with frames of 15 and 16 bytes, which their last byte decides, in every pair of the two lengths, and one behind a frame for a channel whose `RX_TAIL` is out of range (I5) |
| H0 to H2 | a wrong host counter: an RX_TAIL ahead of RX_HEAD stores nothing (RX_DROP), a TX_HEAD a ring ahead of TX_TAIL is refused (TX_ERR), an EVT_TAIL ahead of EVT_HEAD posts nothing; each recovers once back in range |
| E0 to E3 | LINK and GM events with their fields and sequence; a link that flaps while the ring is full posts once, with its level at posting; the register LINK reads each interface's level (E3, #1321) |
| M0 to M2 | a timer expires at its deadline with its arm's tag; a cancel and a replaced arm post nothing; a past deadline expires at once |
| K0 to K2 | no TICK while TICK_CTL.EN is clear; one per period; ticks counted while the ring is full post as one record with the count; clearing EN stops them |
| G0 | GM_HI and DOMAIN read the snapshot GM_LO took |
| G1 | on the RTL only (#870): GM_LO's word and its GM_HI snapshot are one identity whichever cycle the identity changes in, the change landing after edge 0 to 7 of the GM_LO read, which must see both identities over the sweep |
| W0 | on the RTL only (#870): with the adp ring full to its last whole record, a frame the free space cannot hold counts in RX_DROP and each word the ring does not take still reaches the write port at its slot (head + 2 + its index), unwritten: only the port's enable carries the write decision |
| V0, V1 | on the RTL only (#870): thirteen frames queued back to back, every verdict among them (committed, RX_DROP for max_frame_bytes, FILTER_MISMATCH, refused by its identity term, held for the next refill, RATE_DROP behind the held one): a verdict for each, the next frame's first byte offered in both cycles of every verdict before it, each counter moved once and each committed record once, the held one at the refill, byte for byte and in order (V0); the next frame's first byte taken 6 clocks after a stored (committed or held) frame's last byte and 4 after any other's, one more than an unregistered verdict (V1) |
| B5, B6 | on the RTL only (#917): a refill landing in the clock of a stored frame's first header word, of its second, and in the clock after them with the frame held, each committing it then, once, nothing refused (B5); and, over every clock of every check before it, no channel holding a frame while its bucket holds a token, and the checks did hold frames (B6) |
| S0 | on the RTL only (#870): every word of the host window read, none setting two selects of the read multiplexer, its registers one and its holes none; and, last, over every register read of every check, none set two |
| Y0 | on the RTL only (#1321): every access of Y1 to Y3 reached the mailbox as early as the adapter allows, on every interface: the clocks between the requests at the mailbox's port are those of `run-wb` above |
| Y1, Y2, Y3 | on the RTL only (#1321), with the accesses that close: a register read behind its write gives the new value (Y1); of two writes to one register the later stays, and a run of writes lands in every register (Y2); BUSY read behind a commit, a commit behind a commit refused and counted, ERR read behind its clear (Y3) |
| Y4 | on the RTL only (#1321): a write that a reset cuts in any of its clocks leaves nothing behind |
| Y5 | on the RTL only (#1424): ERR cleared in each clock around a frame that no tuple takes: an error set in the clock of the clear, or later, stays, and one set before it is cleared |
| U0 | on the RTL only, last, over every clock of every check before it (#870): no receive ring word is written while the head the core sees that cycle covers it, and the checks did write ring words and move heads |
| P0 to P5 | the publication block (lane F-INT, #665 comments 6088423771 and 6092086337; the source entries, contract 2.4, #799): every register and every field of `pub_o` 0 after reset; each register keeps its fields only, at its own interface, source and sink; each field drives its own output, each source's `SRC_SID_HI:SRC_SID_LO` on `src_sid`, one source's DA gate, licence or declaration bit or one sink's bound or started bit moving only its own; the stream_id taken (`sid` while `sid_valid`) only while `SID_VALID` is set, `BOUND` apart, in the firmware's write order never half written, and kept through a write that moves `STARTED` alone; a hole of every interface block, an entry's fourth word and the blocks of interface indices the build lacks read 0 and move nothing, uncounted; a partial strobe refused and counted; a reset clears the block |
| F0 to F10 | the face block (contract 2.3, #665 comments 6409739310 and 6410169666): every register, port, request and commit 0 after reset; each setting, request and entry register keeps its own fields only, per interface and entry; each field on its own field of `face_o` or of a window's port, for its own interface; `F_COMMIT.GO` raises `fw_send_o` and `F_STATUS.BUSY` on its interface only, every setting write and a second commit refused and counted while `BUSY`, the settings held, and only that interface's acknowledgement taking it; each window's `GO` opening its request with the next tag, a request write and a second `GO` refused while it is open, an answer under another tag, another interface's or with none open discarded, the answer under its tag closing it as `DONE`, the wait bound closing it as `TIMEOUT` and a late answer discarded, no window moving another; a hole and an interface the build lacks reading 0; a partial strobe refused; each face event posting its record with `COUNT` and `NOW_MS`, a full ring coalescing each source, the counter change once per descriptor per holdoff epoch, an unknown descriptor as `ALL`; a reset clearing every face register, port, open request, commit and pending event |
| T0 to T2 | the face block's timing, on the RTL only: each window's unanswered request holds for exactly its `wait_cycles` clocks, then closes as `TIMEOUT`; an answer on the bound's last cycle is taken, one a cycle later discarded; answer data and tag without the pulse close nothing, and the pulse takes the data it carries; a commit holds `fw_send_o` and its settings for as long as the acknowledgement takes, and drops `fw_send_o` on the cycle after it |

The AXI4-Lite build then runs the adapter's handshake rules, which a polite
master (AW and W together, BREADY and RREADY high) never exercises:

| Group | What is checked |
|---|---|
| A1, A2 | AW before W and W before AW: each is taken alone, no B before the other half, a read beside the half write sees the old value, and the late half completes the write with one B at the right address |
| A3 | AW, W and AR in one cycle are all taken; one B, one R with the read's own data; a read is answered within 8 clocks while writes keep coming |
| A4 | BVALID and BRESP hold 10 clocks under BREADY low; a second write is taken meanwhile; each write gets exactly one B |
| A5 | RVALID, RDATA and RRESP hold 10 clocks under RREADY low while a second read waits; each read answered once, in order |
| A6 | a reset forgets an AW taken without its W, and a waiting B and R; the bus works after it |
| A7 | four back-to-back writes to four registers, each channel offering its next beat the cycle after its last was taken, with W beside AW and with W 3 clocks ahead: four B each time, and every register reads back its own write's data |
| A0 | no AXI output followed an AXI input inside a cycle, over every clock of the AXI4-Lite run |

The host test runs the same `suite.hpp` on the firmware's mailbox model
([`sw/firmware/ctrl/test`](../../../sw/firmware/ctrl/README.md), arm
`model`), so the model and the RTL answer to one set of expectations; only
Q18 to Q23, T0 to T2, J0 to J11, X4 and X5 are the RTL's alone.
`run-if2` does the same on two interfaces with the RTL and the model built
against one generated header.

## The co-simulation

[`cosim_main.cpp`](cosim_main.cpp) links the firmware (driver, loop, port
layer, ADP, ACMP, the app), compiled as C11 exactly as the target builds it, and
answers `mbx_hal.h` once with Wishbone transactions on the RTL and once with
the host model. One scenario runs on each: a link rise, two advertising
cycles, an ENTITY_DISCOVER, a grandmaster change and a shutdown, 33 modeled
seconds: the shutdown at 32 s follows the fourth ENTITY_AVAILABLE whatever the
draws (Milan v1.2 Table 5.50). Lane F3 adds ACMP to it: a BIND_RX the talker never answers (its
response and probe in one pass, the duplicate after TMR_NO_RESP, then
TMR_RETRY), the bound talker's ENTITY_AVAILABLE, which both filters pass
through the bound-talker table the firmware wrote, so TMR_RETRY delays and
probes again (5.5.3.5.30 step 2), GET_TX_STATE, PROBE_TX, GET_RX_STATE and
UNBIND_RX, and two frames both filters refuse, a BIND_RX for another
listener and another talker's ENTITY_AVAILABLE. The firmware's random delays
are seeded from NOW_MS (this composition wires no clock; the core mixes it with the MAC address, the entity ID and
the interface), so the two runs must commit the same frames at the
same millisecond; they do, fourteen frames (five ADP, nine ACMP), and the
model run must carry the nine ACMP frames in the scenario's order. When two frames are committed
in one pass, the RTL run waits for the second one too. It starts on the
stream about 13 clocks after the first one's last byte.

## Planted defects

`mutants.py` copies the RTL to a scratch directory, writes one defect into
the copy, builds this suite with the Makefile's own recipe
(`make print-vflags`) through the adapter the arm names, and requires exit 1
with a `[FAIL]` naming the arm's check. An arm can name two interfaces: its copy
then holds the contract's two-interface package, skeleton and header, which the
generator writes over it. The unmodified builds run first as positive controls,
four in the full campaign: both adapters, with one interface and with two. The
eighteen of the default `make` (`--quick`) run without them, right behind the
suite itself. Two arms change a header of the bench, not the RTL.

| Arm | Defect | Caught by |
|---|---|---|
| `rx-msg-type-ignored` | accept terms ignore message_type | F2, AVAILABLE and DEPARTING not passed |
| `rx-eq-own-is-eq-zero` | eq_own compares with zero | F2, DISCOVER for this entity passes |
| `rx-field-length-unchecked` | a term holds on a truncated field | F2, truncated DISCOVER |
| `rx-writes-past-free-space` | speculative writes ignore the free space | D0, every unread record survives |
| `rx-bucket-never-drains` | a commit takes no token | T0, only the frame behind the held one in RATE_DROP |
| `rx-lanes-big-endian` | ring lanes reversed | F1, byte k in word k/4 |
| `rx-subtype-ignored` | classification ignores the tuple's subtype | C0, ACMP by entity_id |
| `tx-reserved-word-unchecked` | a non-zero reserved word is sent | X1, counted once |
| `tx-refusal-no-flush` | a refusal leaves the ring | X1, counted once and flushed |
| `tx-round-robin` | the merge ignores SEQ and SRP: round-robin from the channel served last | X2, 1, 1, 2 |
| `tx-ties-round-robin` | equal SEQs round-robin from the channel served last | X2, equal SEQs by channel index |
| `tx-commit-order-only` | commit order across every channel, MRP behind earlier records (before #1109) | X2, MRP first at a record boundary |
| `tx-index-not-seq` | MRP first, the rest by channel index, SEQ ignored | X2, AECP, ACMP and ADP as committed |
| `tx-reset-keeps-the-state` | the merge's state kept through a reset, so the frame it cut goes on leaving | X3, after a reset mid-frame |
| `tx-seq-wrap-unsigned` | SEQ compared without the modulo | X2, 0xFFFF before 0x0000 |
| `tx-ties-last-index` | equal SEQs to the higher channel index | X2, equal SEQs by channel index |
| `evt-rearm-keeps-tag` | a re-arm keeps the old tag | M1, the second arm's tag |
| `evt-cancel-arms` | a cancel arms | M0, no event by +4 ms |
| `evt-tick-count-lost` | the coalesced count restarts at 1 | K1, every tick |
| `top-tick-always-enabled` | TICK_CTL.EN ignored | K0, no TICK while clear |
| `top-gm-hi-live` | GM_HI read live | G0, the snapshot |
| `top-partial-strobe-accepted` | partial strobes written | R2, the register is left |
| `top-irq-ignores-enable` | IRQ_ENABLE ignored | R2, a disabled cause |
| `rx-maap-empty-count-overlaps` | a requested count of 0 overlaps | C2, MAAP overlap |
| `rx-maap-no-range-overlaps` | a MAAP_COUNT of 0 is a range | C2, no range |
| `rx-range-hit-stays-to-the-verdict` | an overlap of a half received range is kept | C2, a range half received |
| `rx-range-test-one-cycle-late` | the range test's result comes one clock later | C2, a PROBE that ends with its range |
| `rx-drop-uncounted` | RX_DROP never moves | D0, counts in RX_DROP |
| `rx-refill-slow` | a token per two refill periods | T1, one refill period |
| `tx-lanes-reversed` | TX byte lanes reversed | X0, byte for byte |
| `evt-link-never-posts` | the LINK source never posts | E0, a LINK event |
| `evt-gm-domain-dropped` | the GM event loses its domain | E1, GM DOMAIN |
| `evt-expires-late` | an expiry one millisecond late | M0, at its deadline |
| `top-irq-enable-unmasked` | IRQ_ENABLE keeps undefined bits | R1, IRQ_ENABLE mask |
| `rx-closed-channel-stores` | FILTER_EN ignored | F0, a closed channel stores nothing |
| `rx-second-ethertype-ignored` | a channel's second match tuple (MVRP's EtherType and address) never classifies | C3, MSRP and MVRP |
| `evt-only-exact-deadline` | a deadline already past never expires | M2, at once |
| `wb-address-shifted` | the Wishbone adapter shifts the address | R0, CAPS |
| `axil-read-uses-write-address` | the AXI4-Lite adapter reads at AWADDR | R0, CAPS |
| `axil-arready-follows-awvalid` | ARREADY low while AWVALID is high (combinational) | A0, no output followed an input |
| `axil-awready-waits-for-wvalid` | AWREADY only with WVALID (combinational) | A0, no output followed an input |
| `axil-write-without-w` | a write issued on its AW alone | A1, no B before its W |
| `axil-write-ignores-b-slot` | a write issued while its B waits | A4, one B per write |
| `axil-b-dropped-without-bready` | BVALID lasts one clock | A4, BVALID holds |
| `axil-r-dropped-without-rready` | RVALID lasts one clock | A5, RVALID holds |
| `axil-rdata-follows-port` | RDATA is the mailbox's live port | F1, a ring word read stale (the mailbox holds a register read's answer, #870, so A5's held register read no longer shows it) |
| `axil-read-before-write` | a read and a write issued together | A3, the read's own data |
| `axil-reset-keeps-aw` | a reset keeps a half-taken AW | A6, the AW is forgotten |
| `axil-wready-while-issuing` | WREADY also on the cycle the W slot drains, which then drops the beat | A7, each write's data at its own address |
| `axil-awready-while-issuing` | AWREADY also on the cycle the AW slot drains, which then drops the address | A7, each write's data at its own address |
| `rx-tail-unguarded` | no guard on an RX_TAIL out of range | H0, nothing stored |
| `tx-head-unguarded` | no guard on a TX_HEAD a ring ahead | H1, refused |
| `evt-tail-unguarded` | no guard on an EVT_TAIL out of range | H2, nothing posted |
| `evt-record-names-the-interface-of-now` (two interfaces) | the record has the interface that the comparison names in the posting clock, not the registered one | J3, interface 0 goes second |
| `evt-record-names-the-slot-of-now` | the same with the timer's slot | J3, each slot with its own tag |
| `evt-link-level-of-now` | the LINK record has the level of the posting clock | J1, each change with the level it had |
| `evt-count-lost-in-the-choice` | a pulse in the choice clock is not counted | J2, it counts in the record |
| `evt-count-lost-in-the-post` | a pulse in the posting clock is not counted | J2, it counts in the next record |
| `evt-room-of-the-tail-before` | the room is used after `EVT_TAIL` moved | J7, no word is written |
| `evt-room-of-the-head-before` | the room is taken a clock too early, with the head before the last record | J7, four free words give one record |
| `evt-posts-a-choice-twice` | the choice stands after its post | J0, nothing else is written |
| `evt-cancelled-timer-posts` | a cancel in the choice clock is not seen | J4, no record |
| `evt-rearmed-timer-posts-the-new-tag` | a second arm in the choice clock posts at once with its tag | J4, no record before its deadline |
| `evt-deadline-without-its-top-bit` | the deadline comparison leaves out the deadline's bit 31 | J9, 2^31 ms |
| `evt-deadline-halves-apart` | the lower halves decide also if the upper halves differ | J9, a deadline in the next 2^16 ms |
| `evt-deadline-without-its-upper-half` | a deadline in an earlier 2^16 ms passes only by its lower half | J9, 0xFFFF |
| `evt-tick-posts-after-its-end` | the tick switched off in the choice clock still posts, with the count 0 | J5, nothing |
| `evt-counter-change-lost-in-the-post` | the post clears a change of its descriptor in the posting clock | J6, a record in the next epoch |
| `evt-clears-the-descriptor-of-now` | the post clears the descriptor that is next, not its own | J6, one record each |
| `evt-epoch-end-forgets-the-post` | a post in an epoch's last clock counts in neither epoch | J6, one record in each epoch |
| `evt-choice-kept-through-reset` | a reset keeps the choice | J8, the first record of a new ring |
| `evt-highest-interface-first` | of two interfaces the higher one posts first | J10, two interfaces |
| `evt-highest-slot-first` | of two expired slots the higher one posts first | J10, in order |
| `evt-highest-descriptor-first` | of two changed descriptors the higher one posts first | J10, in order |
| `evt-seq-stays-at-its-top` | SEQ does not wrap | J11, after 2^16 records |
| `evt-no-room-after-the-wrap` | the room is not counted modulo 2^16 | J11, `EVT_HEAD` wrapped before `EVT_TAIL` |
| `tx-occupancy-of-another-channel` | the occupancy of the channel scanned last | X4, the first byte on every channel |
| `tx-header-counted-as-frame-words` | the two header words count as words of the frame | X5, one or two words short |
| `tx-full-ring-refused` | the last word of the ring cannot be used | X5, a full ring |
| `rx-tpid-matches-a-tuple` | a C-tag's TPID taken for any tuple's EtherType | Q1, a tagged MSRP frame reaches no ring |
| `rx-dst-ignored` | the destination MAC never compared | Q2, ADP to another address |
| `rx-multicast-dst-ignored` | a fixed destination never compared | Q2, MSRP at MVRP's address |
| `rx-ethertype-ignored` | the tuple's EtherType never compared | Q3, ADP under another control EtherType |
| `rx-own-any-unicast` | any unicast destination taken for own | Q2, AECP to a foreign unicast |
| `rx-own-mac-of-interface-0` | interface 0's own MAC used on every interface | Q8, another interface's MAC |
| `rx-own-mac-low-word-only` | the own MAC compared on MAC[31:0] only | Q8, a MAC differing in MAC[47:32] |
| `top-own-mac-halves-swapped` | the skeleton hands the filter OWN_MAC's halves in the wrong order | Q0, ACMP own unicast |
| `top-own-mac-hi-read-from-lo` | OWN_MAC_HI reads OWN_MAC_LO | R1, OWN_MAC masks |
| `pkg-aecp-command-only` | the AECP response term dropped from the package (F0's command-only rule) | Q7, CONTROLLER_AVAILABLE response |
| `pkg-aecp-target-term-any-type` | the target term takes any message_type | Q5, a response for another controller |
| `pkg-aecp-controller-term-any-type` | the controller term takes any message_type | Q5, a command for another target |
| `rx-mismatch-never-counted` | FILTER_MISMATCH never moves | Q2, counted once |
| `rx-mismatch-counts-valid` | a frame whose tuple matched counts too | Q0, a valid frame never counts |
| `rx-mismatch-counts-any-ethertype` | every frame matching no tuple counts, tagged ones included | Q1, a tagged frame counts nothing |
| `rx-mismatch-counts-identity-refusals` | an identity refusal counts | Q5, a foreign DISCOVER counts nothing |
| `rx-mismatch-counted-twice` | FILTER_MISMATCH moves by two | Q9, five count five |
| `rx-mismatch-needs-an-open-channel` | nothing counts while every channel is closed | Q9, AAF with every channel closed |
| `rx-short-frame-counted` | a frame that ends before byte 14 counts | Q9, the short frame leaves it |
| `rx-mismatch-sets-no-err` | a mismatch does not set IRQ_STATUS.ERR | Q9, ERR set |
| `rx-refusal-takes-a-token` | a frame refused by the identity term spends a token | Q10, a full burst after the refusals |

The MAAP DEFEND to own unicast (lane FC round 2) adds seven defects, each
planted twice, through Wishbone (the name below) and through AXI4-Lite (the
name with `-axil`), and each caught by Q11 on both:

| Arm | Defect | Caught by |
|---|---|---|
| `pkg-maap-defend-tuple-dropped` | the package drops the DEFEND tuple | Q11, a DEFEND to the own MAC delivered |
| `rx-msg-type-off-by-one` | the tuple's message_type read from byte 14 | Q11, a DEFEND to the own MAC delivered |
| `rx-classified-before-msg-type` | the channel decided at byte 14, before the message_type arrives | Q11, a DEFEND to the own MAC delivered |
| `rx-tuple-msg-type-ignored` | the tuple's message types never compared | Q11, a PROBE to the own MAC reaches no ring |
| `rx-own-unicast-never-counted` | a frame to the own MAC never counts | Q11, a PROBE to the own MAC counted once |
| `rx-defend-any-unicast` | the DEFEND tuple takes any unicast destination | Q11, a DEFEND to a foreign unicast reaches no ring |
| `rx-short-frame-never-classified` | a frame that ends at byte 14 is never decided, so the receive path waits | Q11, the DEFEND cut at byte 14 counted once |

The adp channel's bound talkers (lane F3) add thirty defects, each planted
through both adapters as above; the ones marked so build the two-interface
variant, where only another interface shows them. Round 3 put the table in
distributed RAM, compared byte by byte as the identity arrives: the first
fifteen rows are round 2's twelve rules, planted on the lines that now carry
them, with the skeleton's entry decode and the arrival interface's identity
bytes and copies; the rest are round 3's. The twins in the host model are in
`ctrl_mutants.py`'s table (lane F3's `acmp_mutants.py`):

| Arm | Defect | Caught by |
|---|---|---|
| `pkg-adp-bound-term-dropped` | the package drops the eq_bound term | Q12, a bound talker's AVAILABLE delivered |
| `rx-bound-copy-halves-swapped` | the copier takes BOUND_EID's halves in the wrong order | Q12, a bound talker's AVAILABLE delivered |
| `pkg-adp-bound-term-any-type` | the term takes any message_type | Q12, no other message_type passes |
| `rx-bound-low-word-only` | the flag armed at the fifth identity byte: the entry compared on its low word only | Q12, an identity differing in [63:32] |
| `rx-bound-enable-ignored` | BOUND_EN never read | Q12, an entry with BOUND_EN clear (and F2) |
| `rx-bound-field-length-unchecked` | the term holds on a truncated entity_id | Q12, a frame that ends inside entity_id |
| `rx-bound-first-entry-only` | only entry 0's flag read | Q12, the last entry |
| `rx-bound-entry-write-lands-in-entry-0` | every entry's BOUND_EID words land in entry 0's | R1, each entry at its own address |
| `top-bound-entry-decoded-as-0` | the skeleton decodes every entry as entry 0 | R1, each entry at its own address |
| `top-bound-en-read-from-eid` | BOUND_EN reads BOUND_EID_LO | R1, BOUND_EN keeps EN only |
| `rx-bound-table-of-interface-0` | interface 0's table for every interface index | Q13, an index with no interface |
| `rx-bound-enable-of-interface-0` (two interfaces) | interface 0's BOUND_EN read for every interface | Q13, a talker bound on interface 1 |
| `top-bound-write-ignores-interface` (two interfaces) | the skeleton decodes every interface as interface 0 | Q13 and R1 |
| `rx-bound-taps-of-interface-0` (two interfaces) | interface 0's identity bytes compared for every interface | Q13, a talker bound on interface 1 |
| `rx-bound-copy-into-interface-0` (two interfaces) | the copier shifts interface 1's entries into interface 0's | Q13, a talker bound on interface 1 |
| `rx-bound-byte-index-off-by-one` | identity byte b compared with the entry's byte b + 1 | Q12, a bound talker's AVAILABLE delivered |
| `rx-bound-copy-lanes-reversed` | the copier takes a word's bytes in the wrong lanes | Q12, a bound talker's AVAILABLE delivered |
| `rx-bound-last-byte-uncompared` | the eighth identity byte never compared | Q15, one identity byte differing |
| `rx-bound-flag-never-rearmed` | the match flag never armed again: a refused frame's flag carries into every later frame | Q14, the bound talker right after another talker |
| `rx-bound-flag-carried-into-the-next-frame` | a matched frame's flag stands in for the next frame's first identity byte | Q14, one differing in its first identity byte only |
| `rx-bound-liveness-at-the-verdict-only` | BOUND_EN and the owed copy read at the verdict only | Q18, BOUND_EN cleared and set inside the identity |
| `rx-bound-live-while-owed` | an entry takes part while its copy is owed | Q19, BOUND_EN set again inside the identity |
| `rx-bound-verdict-of-the-presented-interface`, and `-if2` (two interfaces) | the verdict reads the table of the interface presented with the next frame | Q22, the bound talker's frame passes alone |
| `rx-bound-live-reads-interface-0-owed` (two interfaces) | every interface's entries gated by interface 0's owed copies | Q23, interface 1's frame stalled while its copy is owed |
| `rx-bound-copy-not-owed-on-enable` | setting BOUND_EN owes no copy | Q12, a bound talker's AVAILABLE delivered |
| `rx-bound-copy-not-owed-on-rewrite` | a BOUND_EID word written while BOUND_EN is set owes no copy | Q16, the new talker passes |
| `rx-bound-copy-ignores-the-host` | the copier steps while the host holds the read-back memory | Q20, the entry copied meanwhile |
| `rx-bound-copy-not-restarted` | a rewrite during a copy does not start it over | Q21, the new talker passes |
| `rx-bound-scan-skips-the-last-entry` | the copier's scan wraps before the last entry | Q12, the last entry |
| `rx-bound-unwritten-word-copied-raw` | a word not written since the reset copied as stored | Q17, an entry enabled with no identity written |
| `top-bound-unwritten-word-read-raw` | a word not written since the reset read as stored | Q17, every entry reads 0 after a reset |
| `rx-bound-valid-kept-through-reset` | BOUND_EID_LO's written flag kept through a reset | Q17, every entry reads 0 after a reset |

The entries of an image (#1431, [`entry_defects.py`](entry_defects.py)) add fourteen.
Each runs on the image that shows it, sources and sinks in the last column. The
twins in the host model are the `model-…` rows of `ctrl_mutants.py` that name N2, N4 or N5:

| Arm | Defect | Caught by | Image |
|---|---|---|---|
| `top-last-sink-is-a-hole` | the last sink that the image has is not decoded | P1, each sink's entry | 9, 9 |
| `top-last-talker-is-a-hole` | the same for the last bound talker | Q12, the last entry passes its talker | 2, 2 |
| `top-sinks-counted-as-sources` | the sinks are counted by the number of sources | P1, each sink's entry | 1, 2 |
| `top-missing-source-reads-another`, `-sink-`, `-talker-` | the read side goes up to the contract's sixteen: a missing entry gives the word of another one | N2, each reads 0 (no other check fails) | 2, 2 |
| `top-missing-source-writes-another`, `-sink-`, `-talker-` | the write side goes up to the contract's sixteen: the write lands in another entry | N3, nothing moved (no other check fails) | 2, 2 |
| `top-missing-sink-refused-in-a-commit` | a write to a missing sink is refused and counted while a commit waits | N4 (no other check fails) | 2, 2 |
| `top-missing-sink-takes-a-partial-strobe` | a write to a missing sink with a partial strobe is neither refused nor counted | N5 (no other check fails) | 2, 2 |
| `top-one-sink-is-not-compared` | with one sink the write side does not compare the entry: a missing one is taken for it | N3, nothing moved (no other check fails) | 1, 1 |
| `rx-copier-walks-past-the-last-entry` | the copier of the bound talkers goes round its whole index, not only the entries that the image has | Q24, one round of the table (no other check fails) | 9, 9 |
| `bench-first-missing-sink-untried` | the bench leaves the first missing sink out | N1, the number of registers tried (no other check fails) | 2, 2 |

The publication block (lane F-INT) adds fourteen defects in the generated
skeleton, each planted through both adapters; the twins in the host model
are in `ctrl_mutants.py`'s table:

| Arm | Defect | Caught by |
|---|---|---|
| `top-pub-sid-valid-held-high` | `pub_o.sid_valid` held high | P3, the stream_id 0 while SID_VALID is clear |
| `top-pub-sid-halves-swapped` | `pub_o.sid` joins SID_LO above SID_HI | P3, SID_HI:SID_LO with SID_VALID set |
| `top-pub-priority-from-vid` | the priority output takes the VID's bits | P2, every field on its own output |
| `top-pub-bound-from-sid-valid` | `pub_o.bound` takes SID_VALID | P3, BOUND alone on its output |
| `top-pub-domain-unmasked` | SR_DOMAIN keeps the bits between its fields | P1, each register's fields only |
| `top-pub-sink-index-dropped` | every sink's BINDING lands in sink 0's | P1, each entry its own |
| `top-pub-hole-aliases-a-register` | an interface block's holes alias its registers, in the write side's decode | P4, nothing moved |
| `top-pub-interface-unchecked` (two interfaces) | an interface index past the build aliases another's block | P4, nothing moved |
| `top-pub-partial-strobe-accepted` | a partial strobe writes the block | P4, the partial strobe refused |
| `top-pub-licence-kept-through-reset` | LICENCE not reset | P5, a reset clears the block |
| `top-pub-started-from-bound` | `pub_o.started` takes BOUND | P2, every field on its own output |
| `top-pub-started-not-stored` | BINDING drops STARTED on a write | P1, each register's fields only |
| `top-pub-declarations-from-licence` | `pub_o.talker_decl` takes LICENCE | P2, every field on its own output |
| `top-pub-declarations-kept-through-reset` | TALKER_DECL not reset | P5, a reset clears the block |

The source entries (contract 2.4, #799) add four more, each through both
adapters. The host model's twins are `model-pub-src-sid-a-hole` and
`model-pub-every-source-reads-entry-0` in `ctrl_mutants.py`:

| Arm | Defect | Caught by |
|---|---|---|
| `top-pub-src-index-dropped` | every source's SRC_SID_LO lands in source 0's | P1, each source's entry its own |
| `top-pub-src-base-ignored` | the interface registers decode as source entries | P1, each register's fields only |
| `top-pub-src-sid-halves-swapped` | `pub_o.src_sid` joins SRC_SID_LO above SRC_SID_HI | P2, each source's stream_id on `pub_o.src_sid` |
| `top-pub-src-sid-kept-through-reset` | SRC_SID_HI not reset | P5, a reset clears the block |

The timing cuts of #870 add eighteen, most through both adapters. The read
multiplexer decodes a registered copy of the read's offset, with its own copy
of the window decodes, and the receive ring write and the published head are
registered. Each cut is undone or misplaced one way, and each read-side
decode carries a twin of a write-side arm:

| Arm | Defect | Caught by |
|---|---|---|
| `top-read-mux-on-the-bus` | the read multiplexer decodes the bus in its answer cycle | R0, through the noise between requests |
| `top-register-read-answered-early` | a register read acknowledged a cycle before its value | R0, ID |
| `top-gm-snapshot-at-the-request` | GM_HI's snapshot taken at the request, a cycle before GM_LO's word | G1, one identity |
| `rx-bound-read-back-at-the-request` | the read-back memory read at the request, a cycle before it is sampled | R1, each entry at its own address |
| `rx-bound-copy-ignores-the-host-read` | the copier steps in the cycle the host's registered read holds the read-back memory | Q20, the entry copied meanwhile |
| `rx-head-published-one-cycle-early` | the head published at the commit, a cycle before its last header word is in the ring | U0, no ring word written under the head |
| `top-bound-read-en-decoded-as-eid` | the read side decodes BOUND_EN as a BOUND_EID word | R1, BOUND_EN keeps EN only |
| `top-pub-read-hole-aliases-a-register` | the read side's decode aliases a hole to its register | P1 and P4, every hole reads 0 |
| `top-pub-read-interface-unchecked` (two interfaces) | the read side's decode aliases an interface index past the build | P4, every word of an absent interface reads 0 |
| `top-face-read-interface-unchecked` (two interfaces) | the same in the face block | F7, every word of an absent interface reads 0 |

The next cut of #870 adds six, each undoing or breaking one cut. Four
existing fixtures follow the regenerated text with their defects unchanged:
`top-own-mac-hi-read-from-lo`, `top-bound-en-read-from-eid` and
`top-bound-unwritten-word-read-raw` plant into the AND-OR's term and select
lines, and `rx-mismatch-counts-identity-refusals` into the registered
verdict. A read multiplexer turned back into a priority chain reads the same
values while the selects are one-hot, so that arm is the generator's
(`gen_mailbox.py --selftest`, "skeleton read multiplexer a priority chain
again"), with the windows it lays over one another:

| Arm | Defect | Caught by |
|---|---|---|
| `rx-ring-port-zeroed-by-the-decision` (+`-axil`) | the port's address and word zeroed by the write decision again | W0, only (no other check fails) |
| `rx-verdict-acts-unregistered` (+`-axil`) | the verdict acting in the cycle it is taken | V0, both verdict cycles offered, and V1, one clock early |
| `top-read-select-overlaps-another` | CAPS's select also set at ID's offset | S0, and R0 (ID reads ID OR CAPS) |
| `top-read-window-overlaps-another` (AXI4-Lite) | DA_GATE's select also set at the face block's first word | S0 |

The held frame (#917; #665 ruling item 2, [`held_defects.py`](held_defects.py)) adds eleven, each
breaking one of its rules; `rx-drop-instead-of-hold` runs in the default
`make`. Four fixtures follow the changed lines with their defects unchanged:
`rx-bucket-never-drains` and `rx-refusal-takes-a-token` on the bucket's
decrement, which a held record's commit now shares, `rx-tail-unguarded` on
the free space, whose guard now covers a tail inside the held record too,
and `rx-verdict-acts-unregistered`, whose unregistered verdict reads the
held flag as the registered one does. The model's twin of the first is
`model-drop-instead-of-hold` in `ctrl_mutants.py`:

| Arm | Defect | Caught by |
|---|---|---|
| `rx-drop-instead-of-hold` | a frame that finds the bucket empty dropped, as before #917 | B0, all fifty delivered (and T0, V0, B1 to B5) |
| `rx-hold-behind-a-held-frame` | the frame behind a held one dropped uncounted | B1, the third counted in RATE_DROP |
| `rx-held-record-never-committed` | the refill leaves RX_HEAD where it was | T0, RX_HEAD then covers the held record |
| `rx-next-frame-over-the-held-record` | the next frame's words based at RX_HEAD, over the held record's | B1, the records byte for byte |
| `rx-tail-inside-the-held-record-frees-space` | the guard on a tail ahead of RX_HEAD dropped: the space read from the write head alone, so a tail inside the held record frees space | B4, no free word, RX_DROP |
| `rx-space-from-the-committed-head` (+`-axil`) | the space read from RX_HEAD alone, not the write head: the frame behind a held one fits where the held record is and writes over the oldest unread record | B7, RX_DROP (and the records byte for byte, U0) |
| `rx-refused-behind-held-counted` | a frame the filter refuses behind a held one counted in RATE_DROP | B8, counted nowhere |
| `rx-release-gated-on-open` | the held record's commit waits for an open channel | B9, committed at the next refill |
| `rx-refill-in-the-header-clock-missed` (+`-axil`) | a refill in the clock of the header writes not seen: the frame held beside the token it brings | B5, committed then (and B6) |

The register access (#1321) adds three on AXI4-Lite and four on Wishbone. The first two act
in the two clocks after an answer, where only a write that stood on the bus
before that answer has its request. The older checks find the first and the
third as well (A7 sends writes as close, for the adapter's handshake); the
second only Y3 finds. Three on Wishbone are in what a read answers, one in an
error beside its clear (#1424).
Two more are in the bench and show that it notices when its accesses are no longer that close:

| Arm | Defect | Caught by |
|---|---|---|
| `axil-write-behind-a-write-lost` | a write right behind another is answered and not done | Y2, the later of two writes stays |
| `axil-commit-behind-a-commit-taken` | a commit right behind a commit is not refused | Y3, BUS_ERR and ERR (no other check fails) |
| `axil-reset-keeps-a-whole-write` | a reset keeps a write whose AW and W are both taken | Y4, the write is gone |
| `top-two-counters-of-a-channel-exchanged` | RATE_DROP and TX_ERR of the last channel each give the other's count, their selects right | N0, both counters by value (no other check fails) |
| `top-link-reads-down` | LINK reads 0 | E3, each interface's level (no other check fails) |
| `top-pub-hole-keeps-the-answer-before` | a hole of the publication block gives the answer of the read before it | P4, the holes read 0 (no other check fails) |
| `top-err-clear-wins-over-an-error` | an error set in the clock of its clear is lost | Y5, ERR stays (no other check fails) |
| `bench-wb-run-pauses` | the bench leaves a clock without a request behind each Wishbone access | Y0, each request's clock (no other check fails) |
| `bench-axil-run-waits` | the bench holds an AXI4-Lite write back until the response before it | Y0, each request's clock (no other check fails) |

On Wishbone Y1 to Y4 have no defect of their own: every access of the suite
already comes in the clock after the last answer, and the adapter holds no
write that a reset could leave behind.

The room in a receive ring is held one cycle ahead, and a register is written one cycle after its request (#1424,
[`room_defects.py`](room_defects.py)). The eighteen below run through Wishbone but for the one of the written word;
`run-decode` has ten more for the registers of the write:

| Arm | Defect | Caught by |
|---|---|---|
| `rx-room-a-word-too-large` | one word more than the room is stored | I0, one word too few is dropped |
| `rx-room-a-word-too-small` | the last word of the room is not used | I0, exactly its room is stored |
| `rx-room-of-one-word-is-a-whole-ring` | the room wraps with no free word | I0, 0 to 3 words |
| `rx-room-of-no-word-is-a-whole-ring` | the room wraps with one free word | I0, 0 to 3 words |
| `rx-room-of-a-whole-ring-is-none` | an empty ring has no room | I0, a whole ring |
| `rx-room-without-the-header` | the two header words are not taken off | I0, one word too few is dropped |
| `rx-room-of-the-first-ring` | every ring has the adp ring's size | I0, on channel 2 |
| `rx-drains-before-the-room-is-known` | the first word is judged by the room of the channel before | I2, a frame behind one for a full channel |
| `rx-room-kept-while-a-frame-comes-in` | the room stands from the decision on | I1, released before the word |
| `rx-tail-range-kept-while-a-frame-comes-in` | the test of the tail is that of the channel before | I2, a frame behind one for a channel with a wrong tail |
| `rx-tail-two-cycles-late` | `RX_TAIL` has one register more | I3, two clocks before the last byte |
| `rx-overflow-forgotten` | a word that fits takes the overflow back | I1, released after the word |
| `rx-room-a-cycle-later-still` | the room waits a cycle more | I4, the clocks of a frame |
| `rx-room-taken-only-while-bytes-come` | the room stands once the frame has ended | I5, a frame behind one for a full channel (only I5 and U0 fail) |
| `rx-last-byte-decides-and-drains-at-once` | the words of a frame that its last byte decides do not wait for the room | I5, a frame behind one for a full channel (only I5 and U0 fail) |
| `rx-tail-range-taken-only-while-bytes-come` | the test of the tail stands once the frame has ended | I5, a frame behind one for a channel with a wrong tail |
| `top-write-takes-the-word-of-now` | FILTER_EN takes the word that is on the bus a clock after the request | R1, FILTER_EN |
| `top-partial-strobe-counted-with-a-refused-commit` | a partial strobe is not counted | R2, BUS_ERR |

The shorter register read (#1321: reads decode by bit fields, and each of four
groups has an answer register) adds two, both through both adapters:

| Arm | Defect | Caught by |
|---|---|---|
| `top-read-group-left-out-of-the-answer` (+`-axil`) | the answer ORs three of the four groups | F1, each face entry reads back what was written |
| `top-read-group-keeps-its-last-word` (+`-axil`) | group 1 keeps its word while a face entry, a word of group 3, is read | F1, each register keeps its own fields only |

A word in a wrong group reads right, because the answer ORs the groups. That
arm is the generator's (`gen_mailbox.py --selftest`, "skeleton read
multiplexer with a word in another group"). Three older arms plant into the
read decode's new lines. In the two that leave an interface unchecked, the first
interface the build does not have answers as interface 0. The suite reads
registers of different groups in only a few orders; `run-decode` reads each
stored register behind each other one (its check P).

## The decode on its own

`run-decode` builds `KL_mbx` alone, with no adapter, and puts every word of the
window on its host port. What each word must do comes from the contract, never
from the generator that wrote the decode. Of the generator it asks only the
number of each named read select.

| Check | What it expects |
|---|---|
| W | with a write on the port: the write decode of the bound-talker, publication and face blocks names the register, interface and entry the contract has there; a word of a transmit ring writes that word of that ring with that data, and every other word none; a read, and a write with any strobe missing, writes no ring |
| R | the same three blocks' read decode, a clock after the request; a word of the event ring or of a receive ring reads that word of that ring, the answer is what stands there, and it is no register read; every other word reads no ring, and no write does, whole or with a strobe missing |
| S | the read select with this register's name is set, and no other; at a word that no host may read, none |
| G | GM_HI and DOMAIN keep the grandmaster that the last read of GM_LO showed: the identity and the domain change before a read and before a write of every word of the window, and only a read of the interface's own GM_LO takes the new ones |
| L1 | a register read one clock after its write gives the new value |
| L2 | writes at every clock each land, in the rising order of the registers and in the falling one, and the later of two to one register stays |
| L3 | BUSY, BUS_ERR, ERR and EVT read one clock after the write that changes them; a refused GO and, a clock later, a write with a strobe missing count twice in BUS_ERR |
| L4 | a write in the last clock before a reset or in any clock of it is gone; one in the clock after it lands |
| L5 | `irq_o` rises three clocks after the write that sets its cause or its enable, and falls three clocks after the one that clears it; the contract gives no number, this is the circuit's own |
| L6 | a write of the MAAP range counts up to the clock before a frame's last byte, tried at thirteen clocks around that byte |
| L7 | a write moves its own register only: every word of the window is written with zeros and with ones, while the stored registers hold zeros and while they hold ones, and no other register may change. The stored registers are written in both orders, the other words once in each of these four rounds; the registers are read after each group of writes, not after each write. A write of a stored register gives no command and clears no status. A write with any of the fifteen incomplete sets of strobes moves no stored register, commits nothing, opens no request and arms no timer. A read of any word moves no register, a status neither, and gives no command. A word without a register answers 0, each time right after a read of ID, which is never 0 |
| P | a stored register read behind a read of any other gives its own word alone: one holds ones and each other every second bit, for every ordered pair. The answer is the OR of four registers, and one that keeps an older word shows in it, also one that keeps it only while a word that is not zero is read |
| Z | a reset of one clock clears the data port, whichever stored register was read last before it, and the port stays 0 until something is asked for again |
| L8 | at every edge of all the others: a write or a ring's read is answered after one clock, a register's read after two, and nothing else is |

What the checks look at, port by port. `run-decode` looks at the decode; what
the mailbox does with a frame, a timer or a request is the suite's part. A dash
says that none of them looks.

| Port of `KL_mbx` | In `run-decode` | In the suite |
|---|---|---|
| `rst_n` | L4, Z | R0, B3, P5, F10, X3, Y4 |
| `host_req_i` | L8: an answer for each request, and none without | every check |
| `host_we_i` | W, R, L7 | every check |
| `host_addr_i`, a write | W for the three blocks and the transmit rings; L7 for every word | R1, P1, F1 |
| `host_addr_i`, a read | R for the three blocks and the rings the host reads; S for each register; G for the snapshot | R0, R1, S0, P4, F7 |
| `host_wdata_i` | L1, L2, L7 for every stored register; W for the transmit rings | R1, P1, F1, X0 |
| `host_be_i` | L7 for every stored register, GO and the timer's command; W for the transmit rings; L3 for BUS_ERR | R2, P4, F7 |
| `host_ack_o` | L8 | every check |
| `host_rdata_o`, a stored register | L1, L2, L7, P, Z | R1, P1, F1 |
| `host_rdata_o`, a ring's word | R | Q0, E0, B0 |
| `host_rdata_o`, a read-only register | BUS_ERR, BUSY, ERR, EVT, GM_LO, GM_HI and DOMAIN in L3, L4, L7 and G; of the others the select only (S) | ID, CAPS and NOW_MS R0; LINK E3; RX_HEAD and TX_TAIL T0, X1; EVT_HEAD H2; FILTER_MISMATCH Q9; the face block's status and answers F3, F4; the four counters of every channel N0 |
| `host_rdata_o`, a word without a register | L7 | P4, F7 |
| `irq_o` | L5, for ERR | R2 for ERR, F1 for a receive ring, E0 for the event ring |
| `ms_tick_p_i` | - | M0, K0, T0 |
| `rx_*` | L6, for the MAAP range | F0 to F2, C0 to C4, Q0 to Q23, V0, V1 |
| `tx_*` | - | X0 to X3 |
| `pub_o` | - | P2, P3, P5 |
| `face_o`, `fw_send_o`, `fw_ack_p_i`, `fw_ctrl_ready_o` | BUSY after a commit in L3 and L4 | F2, F3, T2 |
| the four windows' `*_req_o` and `*_ans_i` | BUSY after a GO in L3 and L4 | F2, F4, T0 to T2 |
| `evt_i` | G, for the grandmaster's identity and domain | E0 to E3, G0, G1, F8, F9 |

An image's missing entries are words without a register, and L7 looks at each.
The suite builds the tree's contract, four images of it and the contract of two interfaces. So with
eight talkers, with the moved base and with five sinks nothing looks at the dashes, and of a
read-only register whose value the third column has, only the select is judged.

A run counts only when each check has reported once and has compared something
in as many different cases as the contract has. L8 has no such number: the bench
counts its clocks apart from L8, and L8 must have compared once at each. Fourteen
short or contradictory records show that nothing less is taken, each for its own
fault.

The planted defects run on one contract each, and each must fail exactly the
checks it names. Two are in the generator's list of read selects, so the
circuit and that list are wrong together: a register left out, and two
counters at each other's address. Two are in the bench, which then leaves out
the last word, or looks at an answer only when one is due: no check fails, and
the record must have exactly the faults that follow. A run without all five
contracts, all five images and all seventy-six defects does not start.

The images are the tree's contract with nine sources and nine sinks, with two and
two, with one and two, and with one and one, and the contract of two interfaces with five and three.
What a missing entry must do comes from the same table as every other hole. Six
defects are planted there: the write side or the read side answers for an entry
that is missing, the last sink is a hole, a single sink's entry is not compared,
and the sources or the bound talkers are counted by the other number.

Six defects stand in the contract of five sinks, because the other four cannot
show them. There each publication and face table has sixteen entries: a span that
is not rounded up to a power of two is the same number, and no entry lies past
the last sink. And there the face block and the talkers' tables start at an even
multiple of their stride, so with two interfaces an interface taken from the
offset's low bit is the right one.

## Run

```sh
make -C tb/verilator/mbx
make -C tb/verilator/mbx run-if2
make -C tb/verilator/mbx run-entries
make -C tb/verilator/mbx mutants
make -C tb/verilator/mbx census
```

The pinned Verilator is the repository's (5.050); `VERILATOR=` selects
another.

## The legs in CI

`make` runs the whole bench. CI runs it in three legs, each on a worker of its
own. [`ci_run.py`](ci_run.py) deals the cases, and the CI page
[Mailbox CI ownership](../../../docs/testing/MAILBOX_CI.md) says which leg has
which. To see the cases, or to run those of one leg:

```sh
python3 -B tb/verilator/mbx/ci_run.py --list
python3 -B tb/verilator/mbx/ci_run.py --shard 1/3
make -C tb/verilator/mbx run-decode DECODE_PART=1/3
```

The last line runs every third build of the decode check, from the second on.
Without `DECODE_PART` the target runs them all.
