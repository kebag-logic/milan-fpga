<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# Packet mailbox split: the contract, the HAL and the ADP slice (#665 lane F0)

Status: **F0 implemented behind a default-off build switch.**
The all-fabric build remains available behind its placement switch.

This page designs the fabric's contract with the control-plane firmware.
The split integrates before P3.

Milestone 13 retains the hard-core port.
Lane F3 adds the [ACMP module](#the-acmp-module) to the firmware.

The host tests and the co-simulation build compile it.
No image links that firmware yet.

Lane F-INT adds the [publication block](#the-publication-block), contract 2.2.
There the firmware owner writes the class-D state.

The split placement's datapath reads that state.
Nothing reads it until the placement switch lands.

Lane S1 adds [the processor's other faces](#the-processors-other-faces), contract 2.3.
Every port of the processor wrapper is in one class.

The face block, windows and events carry what the split datapath still reads.
Lane S6 adds [the placement switch](#the-placement-switch).

`CTRL_SPLIT_P` builds the datapath without the processor.
The `--ctrl-mailbox` SoC connects the mailbox to it.

The [placement contract](../ARCHITECTURE_HW_SW_SPLIT.md) defines the transition and end state.
The split placement ships since the flip (#665 S13).

All-fabric stays built and gated until the full qualification (NFR-SCOUT-02).

The owner decisions of 2026-10-05 on [#640](https://github.com/kebag-logic/milan-fpga/issues/640) define the interface.
So does the directive on [#665](https://github.com/kebag-logic/milan-fpga/issues/665).

The numbers live in one place, the generated [reference page](../reference/MAILBOX_CONTRACT.md).
This page explains them.

## Contents

- **[What moves, and what the fabric keeps](#what-moves-and-what-the-fabric-keeps)** -- The protocols the bare-metal core runs, what stays in the fabric, and the picture of rings, events and the one interrupt between them.
- **[One contract, five outputs](#one-contract-five-outputs)** -- The YAML that is the only place a number is written, the five files generated from it, and the drift, cross-output and planted-defect checks; the entries that an image builds.
- **[Byte order](#byte-order)** -- Fixed bit positions for every 32-bit word, little-endian lanes for frame bytes, network order inside a frame.
- **[Rings, records and events](#rings-records-and-events)** -- The record shapes, a head published only after the words it covers, MRP first and then commit order across the other channels, the doorbells and their range rule, the coalescing rule that keeps the event ring from ever dropping the last state of a source, and the interrupt levels.
- **[The ingress filter](#the-ingress-filter)** -- The full tuple per channel and its identity term with their clauses, tagged frames refused by construction, the own MAC per interface, two-sided AECP, FILTER_MISMATCH, the token bucket, the verdict that acts a clock after it is taken, the MRPDU form the SRP channel hands lwSRP, and the frame the bucket holds for its next refill instead of dropping it.
- **[Bus adapters and the hard core](#bus-adapters-and-the-hard-core)** -- A register read answered a cycle after a ring read or a write, through an AND-OR of one-hot selects; Wishbone for the on-chip RISC-V and AXI4-Lite for a hard core with every output registered, neither adding anything to the contract.
- **[The firmware: bare metal first](#the-firmware-bare-metal-first)** -- No OS, no heap: the three-function bus port, lwSRP's port layer on a static pool at a pinned revision, the event loop's per-pass order and when it may sleep, and protocols as ports-and-adapters modules.
- **[The ADP slice](#the-adp-slice)** -- Milan v1.2 5.6.3 over the mailbox, the available_index a DEPARTING carries, owed frames and their order, fields from the entity model, the tag rule for raced expiries, and the service-latency bound with its assumptions.
- **[The ACMP module](#the-acmp-module)** -- Milan v1.2 5.5 and 5.6.4 on the core: the core, its adapter and the ADP channel's tap, the binding owner on the saved-state store, the adp filter's bound-talker term, every path's service cost and the backlog bounds against T_svc, and the four former differences from the processor, each now a check that fails if the old answer returns.
- **[The publication block](#the-publication-block)** -- The class-D state the firmware owner publishes for the split placement's datapath: the layout, the stream_id behind SID_VALID, each writer and the response it precedes, the two semantic choices, and the service cost.
- **[The processor's other faces](#the-processors-other-faces)** -- Contract 2.3: every port of the processor wrapper in one class with the G cones' terminals and the map writer's and REBOOT request's exclusions, the face block's commit handshake, windows and events, and the AECP owner's writer with the choices the placement switch compares.
- **[The placement switch](#the-placement-switch)** -- `CTRL_SPLIT_P` and `control.placement`: the split datapath without the processor, its ctl ports and the census that sees each consumed, the crossing into the mailbox's clock, the proofs that the all-fabric build is unchanged, and the split image's recipe, ident, manifest and identity gate.
- **[Verification](#verification)** -- The suite through both adapters, the same checks on the host model, the co-simulation, the host tests, the reused processor walks, the binding owner on the store and the planted defects.
- **[Default build](#default-build)** -- What the switch adds when on, the CPU netlist it regenerates, and the gateware-export comparison that shows every shipped config unchanged when off.
- **[Measured area](#measured-area)** -- The switch-on skeleton placed and routed out of context, per block, against the #640 estimate, with the levers, what the full-tuple filter, the bound-talker term, the publication block and the face block added, the term in distributed RAM against its target, its measurement at one and two interfaces closed by D7 (a), and the recipe.
- **[Open items](#open-items)** -- The datapath tap, lwSRP's transmit hook, the CPU-cycle measurement with what ACMP's bounds need of it, ACMP's wire round trip and MMRP.

## What moves, and what the fabric keeps

The bare-metal core runs ADP, ACMP, MAAP, SRP and AECP.
SRP runs through lwSRP.

The fabric keeps framing, timestamps and the media path.
It also keeps hard-deadline timers and an ingress filter.

It keeps the gPTP plane today, protocol and servo.
A move to firmware [waits for measurements](https://github.com/kebag-logic/milan-fpga/issues/884#issuecomment-8195246915) (#884).

The two exchange frames through packet mailboxes.
Those are block-RAM rings with a doorbell per ring.

There is one interrupt, 32-bit accesses only and no DMA.

```mermaid
flowchart LR
    MAC[MAC RX] --> F[Ingress filter<br/>classify, accept terms,<br/>token bucket]
    F --> RX[receive ring per channel]
    RX --> CORE[Bare-metal core<br/>event loop]
    CORE --> TX[transmit ring per channel]
    TX --> M[TX merge] --> MACTX[MAC TX]
    T[Fabric timers] --> E[Event ring]
    GM[gPTP plane:<br/>grandmaster change] --> E
    L[Link levels] --> E
    K[Centisecond tick] --> E
    E --> CORE
    RX -. level .-> IRQ((one interrupt))
    E -. level .-> IRQ
    IRQ -.-> CORE
```

F0 builds the contract, its generator, the fabric skeleton, the HAL with
lwSRP's port layer, the host model and harness, and ADP as the first slice
through all of them. The datapath tap that feeds the skeleton comes with the
protocol lanes that need it (F2 to F5).

## One contract, five outputs

[`sw/mailbox/mailbox.yaml`](../../sw/mailbox/mailbox.yaml) is the only place
a register offset, a field position, a ring size or a filter rule is written.
[`sw/mailbox/gen_mailbox.py`](../../sw/mailbox/gen_mailbox.py) emits:

| Output | What it carries |
|---|---|
| [`hdl/milan/mailbox/KL_mbx_pkg.sv`](../../hdl/milan/mailbox/KL_mbx_pkg.sv) | every constant as `MBX_<name>_C`, the per-channel tables the RTL indexes at run time, and the control face's struct types |
| [`hdl/milan/mailbox/KL_mbx.sv`](../../hdl/milan/mailbox/KL_mbx.sv) | the fabric skeleton: ports, register decode, one ring per direction per channel |
| [`sw/firmware/ctrl/mbx/mbx_contract.h`](../../sw/firmware/ctrl/mbx/mbx_contract.h) | the same constants as `MBX_<name>` for C |
| [`docs/reference/MAILBOX_CONTRACT.md`](../reference/MAILBOX_CONTRACT.md) | the reference tables, and a constant table the self-test reads back |
| [`tb/common/mbx_dp_fields.hpp`](../../tb/common/mbx_dp_fields.hpp) | the place of each field in the split datapath's struct ports, for the C++ benches |

The generator refuses a contract that cannot be built: overlapping fields, a
ring that is not a power of two or overlaps another, two channels that claim
one EtherType, a register outside its block, a filter field past the frame,
a read-only field the skeleton has no fabric source for, a match tuple that
names a VLAN tag's TPID or no destination, message types named with no
subtype or wider than four bits, a message_type byte not the one after the
subtype.

`--check` regenerates every output in memory and fails on any byte of drift.
`--crosscheck` reads the three constant carriers back by name and fails on a
field mismatch between them, whatever produced it. It also compares the
benches' field places with the package's types. `--selftest` plants
mismatches into each output and defects into the YAML and the table of struct
types, and requires each to be caught, after a clean positive control. It also builds
the two-interface variant the suite uses, which must cross-check clean, and
requires a four-interface one, whose blocks would overlap the global
registers, to be refused. `--variant-interfaces N --out DIR` writes such a
variant into a build directory, never into the tree. The leaves (`KL_mbx_ring`, `KL_mbx_rx`, `KL_mbx_tx`,
`KL_mbx_evt`) and the two bus adapters are written by hand against the
package, so a contract change reaches them through the constants.

Versioning: a change that moves or resizes anything raises `major`, and so
does one that narrows what the filter passes; one that only adds raises
`minor`. The fabric publishes both in `ID`, and the firmware's `mbx_open()`
refuses a major it was not built against.

### The entries an image has

The contract has sixteen source entries, sixteen sink entries and sixteen
bound-talker entries for each interface. An image builds only those that it has
streams for (#1431). The sixteen stay the limit and fix every address, so the
contract, its numbers and the firmware are the same for every image. The clock
stream counts too: an image of eight streams each way has nine and nine. One
pair of numbers serves every interface of the mailbox.

| What | Where |
|---|---|
| The two numbers of an image | `ADP_TALKER_SRC_C` and `ADP_LISTENER_SINK_C` in the shape header that its config generates; the datapath counts its own streams by them |
| Who reads them for the mailbox | `milan_soc.entity_stream_counts()`, for `MilanNIC` |
| Who refuses others | `milan_soc.refuse_other_entries()`: a mailbox whose numbers are not the entity's stops the build, because a write to an entry that is not there is lost |
| The parameters | `MBX_SOURCES_P` and `MBX_SINKS_P` of `KL_chi_top`, `SOURCES_P` and `SINKS_P` of `KL_mbx`; a bound-talker entry is built for each sink |
| The default | the limit: a user that gives no number has all sixteen |

- **A missing entry** reads 0 and takes no write. The access is answered in the
  same cycle as any other. A write with every strobe to it is not an error and counts nowhere,
  also while a commit waits: the contract treats it as the unused words between two registers.
  A write with a partial strobe is refused and counted, as at any address.
- **The datapath** sees 0 from a missing entry. It reads none of them, because its own
  arrays have the same size. The crossing does not change.
- **The registers with one bit per source** (`DA_GATE`, `LICENCE`,
  `TALKER_DECL`) and the events keep their sixteen bits.
- **The host model** follows the same rule after `mbx_model_set_entries()`.

## Byte order

Every register, record header word and event word is one 32-bit value whose
fields sit at fixed bit positions, so its meaning never depends on the host's
byte order. Frame bytes travel four to a ring word in little-endian lanes:
frame byte k is ring word k/4, bits 8*(k%4)+7 down to 8*(k%4). Wire fields
inside a frame keep network order, and the TSN stack's wire layer
([`wire.h`](https://github.com/kebag-logic/tsn-c-stack/blob/5a07d9b7d87298f04b15aa28f0304ec88b0aef81/include/wire.h)) reads them byte by byte. A
big-endian hard core reads the same values as the RISC-V.

## Rings, records and events

Each ring has one producer and one consumer, a 16-bit head and tail counted
in words, and storage the producer writes only past the consumer's tail.

- **RX record:** two header words (length, interface, kind; arrival time in
  NOW_MS) then the frame, FCS stripped. The fabric writes the payload words,
  then the header, then moves RX_HEAD past the whole record, so the core never
  reads a partial one. The ring write port is registered (#870, a timing
  cut), so each word reaches the ring the cycle after it is decided, and
  RX_HEAD is published a cycle after the commit, when the last header word
  is in the ring. In no cycle does the head cover a word the ring does not
  yet hold; the mailbox suite checks it every clock (its check U0). Only the
  port's enable carries the write decision (the channel, the free space and
  the largest frame); its address and word follow the receive state alone,
  so a drained word the ring does not take still reaches the port, unwritten
  (#870, a timing cut; check W0). The free space is a register, one cycle
  behind the heads and the tail (#1424, a timing cut), so a frame waits one
  cycle more behind the byte that decides its channel
  ([the room in the ring](../../hdl/milan/mailbox/doc/KL_mbx_rx.md#the-room-in-the-ring)).
- **TX record:** the same shape, written by the core, committed by TX_HEAD;
  its second word carries SEQ, the core's count of TX records committed on
  every channel. The TX merge checks a record before a byte leaves and
  flushes a ring to TX_HEAD on a malformed one, because a length that cannot
  be trusted leaves no next record to find. TX_TAIL moves only after the last
  byte has left.
- **Event record:** four words. Its sources are link level changes and grandmaster changes. The gPTP plane publishes the latter today. Its sources also include fabric timer expiries, tagged by arm. The centisecond tick is the fourth source.

Records leave **MRP first, then in commit order across the other channels**
(#1109, under #1106's class order; commit order is the ruling on PR #668,
comment 5994730420). Before each record the merge reads SEQ from the oldest
record of every channel that holds one. It sends the SRP channel's record if
there is one, since MRP ranks above ATDECC and MAAP, and otherwise the one
whose SEQ comes first modulo 2^16, so an ACMP response leaves before the AECP
notification committed after it (#653), however long the sink stalled. A
record in flight is never cut: SRP waits for its last byte. The scan runs
from channel 0, so the channel index, never the channel served last, breaks
an equal SEQ. An ATDECC or MAAP record therefore also waits for the SRP
records committed while it waits. How many is bounded by MRP's timers, which
commit them, not by the SRP ring's depth. `T_egress` counts these records,
the control lane's gasket gap and its wait on the trunk, in one figure for an
SRP record and one for any other channel's (#1121;
[FR_NFR.md 3.4.1](../reference/FR_NFR.md)).
The driver stamps SEQ; the count
belongs to one run of the firmware, since the transmit rings are not
readable and a restart cannot resume it. How the module
sends one record: [`KL_mbx_tx`](../../hdl/milan/mailbox/doc/KL_mbx_tx.md).

Every event source is **coalesced**: a source holds at most one unposted
record and posts its state at posting time, only into four free words. The
ring therefore cannot overflow and drop the last state of anything. A link
that flaps while the ring is full posts its level once, or nothing if it is
back at the level it posted last. Ticks counted while
their record waits are posted as one record with the count. How the module
does it: [`KL_mbx_evt`](../../hdl/milan/mailbox/doc/KL_mbx_evt.md).

The doorbells are the counter writes themselves: RX_TAIL releases RX space,
TX_HEAD commits TX records, EVT_TAIL releases events. A counter the host
writes out of range (a partial reset, a driver fault) never lets the fabric
write over a ring: an RX_TAIL or EVT_TAIL more than the ring behind its head,
or ahead of it, leaves no free word until it is back in range, and a TX_HEAD
more than the ring ahead of TX_TAIL is refused like a malformed record. The
one interrupt is the OR of the enabled levels (a receive ring or the event
ring not empty) and a sticky error, so a service pass that drains the rings
leaves the line low.

## The ingress filter

The filter implements the owner's full-tuple acceptance rules
([#664, comment 6014311316](https://github.com/kebag-logic/milan-fpga/issues/664#issuecomment-6014311316)),
which [product ownership](../../REQUIREMENTS.md#1-product-ownership) and
[NFR-SCOUT-08](../reference/FR_NFR.md#34-fabric-scale-out-and-future-ports)
state (#665 lane FC; F0 classified on EtherType and subtype alone). How the module takes one frame: [`KL_mbx_rx`](../../hdl/milan/mailbox/doc/KL_mbx_rx.md).

A frame is classified when its byte 15 arrives, or at its last byte when it
ends at byte 14, by its full tuple. A channel's match tuple holds when the
destination MAC is the tuple's address, or, for an `own` tuple, the `OWN_MAC`
of the interface the frame arrived on; the EtherType is the tuple's; the AVTP
subtype is the tuple's where it names one; and the message_type (the low
nibble of byte 15) is one of the tuple's where it names some. A frame that
ends at byte 14 has message_type 0, as the accept terms read it. The four-word
queue holds bytes 0 to 15, so the decision at byte 15 never waits for a drain.
The frame is then stored only when its channel is open, one of the
channel's accept terms (its identity term) holds, and it fits the channel's
largest frame and the free ring space. It is committed while the channel's
token bucket holds a token; otherwise it is held and committed at the
channel's next refill ([below](#the-held-frame)).

| Channel | Destination MAC | EtherType | Subtype | Passes | Clause |
|---|---|---|---|---|---|
| `adp` | `91:E0:F0:01:00:00` | `0x22F0` | `0xFA` | ENTITY_DISCOVER for entity_id 0 or this entity; ENTITY_AVAILABLE and ENTITY_DEPARTING of a talker bound on the receiving interface | IEEE 1722.1-2021 6.2, Table B.1; Milan v1.2 5.6.3.1, 5.6.4.1 |
| `acmp` | `91:E0:F0:01:00:00`, or own unicast (the owner's receive tolerance) | `0x22F0` | `0xFC` | a command or response naming this entity as talker or listener | IEEE 1722.1-2021 8.2.1, Table B.1 |
| `aecp` | own unicast | `0x22F0` | `0xFB` | a command for this target, or a response for this controller | IEEE 1722.1-2021 9.2.2.4 (Table 9-1), 9.2.2.7, 9.2.2.8; Milan v1.2 5.4.5.3 |
| `maap` | `91:E0:F0:00:FF:00`; or own unicast for a DEFEND (message_type 2) only | `0x22F0` | `0xFE` | a PROBE, DEFEND or ANNOUNCE overlapping this entity's range | IEEE 1722-2016 B.2.1, Table B.1, Table B.10 |
| `srp` | `01:80:C2:00:00:0E` with `0x22EA` (MSRP); `01:80:C2:00:00:21` with `0x88F5` (MVRP) | as paired | none | every MSRP and MVRP PDU | IEEE 802.1Q-2018 35.2.2, 11.2.3.1.3, Tables 10-1 and 10-2 |

- **Tagged frames reach no mailbox, by construction.** An 802.1Q tag puts
  its TPID where the EtherType is read (wire bytes 12 and 13), and no tuple
  may name a TPID: the generator refuses `0x8100`, `0x88A8` and `0x88E7`
  (IEEE 802.1Q-2018 Table 9-1). A tagged frame therefore matches no tuple
  and is of no control EtherType, so it reaches no channel and no counter.
  AAF and CRF have no channel, so a stray untagged one is refused too.
- **Own unicast is the arrival interface's MAC, never any unicast.** Each
  interface has `OWN_MAC_LO` and `OWN_MAC_HI` in its own filter block
  (`0x080 + 8 * i`). The filter compares a frame's destination with the
  `OWN_MAC` of the interface the RX record will carry. An index with no
  interface behind it has no own MAC. The firmware writes every interface's
  own MAC before it opens a channel (`ctrl_loop_open`). The app gives each
  interface the entity's MAC, which ADP sends on every interface.
- **A MAAP DEFEND arrives unicast.** IEEE 1722-2016 B.2.1 sends PROBE and
  ANNOUNCE to the MAAP multicast address, and a DEFEND to the source MAC of
  the PROBE it answers. So the `maap` channel's second tuple is this
  interface's own MAC with message_type DEFEND only (#665, comment
  6026839422). A PROBE, an ANNOUNCE or a reserved message type sent there
  matches no tuple, so it is counted, as a DEFEND to a foreign unicast is.
  The range term then applies to the DEFEND as to the multicast frames: its
  requested range is the one this entity probed.
- **AECP is two-sided.** A command (an even message_type) passes when
  target_entity_id is this entity. A response (an odd one) passes when
  controller_entity_id is this entity, such as the CONTROLLER_AVAILABLE reply
  of Milan v1.2 5.4.5.3. The reserved values 10 to 13 keep that parity, which
  is how the fabric's AECP engine reads them.
- **Counted drops.** An untagged frame whose EtherType some tuple names
  (`0x22F0`, `0x22EA` or `0x88F5`), and which matches no tuple, counts once
  in `FILTER_MISMATCH` at its end. Like `RX_DROP` and `RATE_DROP`, it sets
  `IRQ_STATUS.ERR`. The counter judges the tuple whatever `FILTER_EN` holds.
  A frame refused by its identity term, or for a closed channel, is not
  addressed to this entity and is dropped uncounted. So is a frame that ends
  before byte 14. A size or space drop counts in `RX_DROP`, and a frame the
  bucket refuses behind a held one in `RATE_DROP`.
- **The adp channel takes its bound talkers' announcements.** Its third
  accept term (`eq_bound`, message types 0 and 1) compares entity_id with the
  enabled entries of the arrival interface's bound-talker table
  (`0x200 + 0x100 * i`, entry e at `0x10 * e`), which the ACMP firmware keeps
  equal to its bindings (lane F3 round 2,
  [below](#discovery-and-the-adp-channels-filter)). This only adds, so the
  contract went to 2.1.
- **The token buckets stay.** Only a committed frame takes a token, so a
  frame the filter refuses spends none. A frame that finds the bucket empty
  is held, not dropped ([below](#the-held-frame)).
- **The verdict acts a clock after it is taken.** It is taken once the last
  byte's word has drained, into four registers (committed, `RX_DROP`,
  `RATE_DROP`, `FILTER_MISMATCH`), and acts in the next mailbox clock on the
  counters, the frame's clean-up and the header writes (#870, a timing cut:
  no path runs from the accept terms or the free space to an action's
  enable). That costs one mailbox clock per received frame, 10 ns at the
  split's 100 MHz, and none per host access. The receiver takes no byte in
  either cycle, so the next frame's first byte waits on `rx_ready` and is
  taken once: 6 clocks after a stored (committed or held) frame's last byte,
  4 after any other's. The mailbox suite queues thirteen frames back to back
  across every verdict and checks each counted once and each committed record
  once, in order (its checks V0 and V1).

This narrows what the filter passes, so the contract went to major 2. A
firmware built against major 1 would not write the own MAC the AECP channel
now matches, and `mbx_open()` refuses the other major.

The SRP record carries the whole frame, so the MRPDU (ProtocolVersion first)
is frame bytes 14 onward: the contiguous buffer lwSRP's `mrp_rx()` and
`mrpdu_parse()` take, with the record's interface as `port_id`.

### The held frame

The ruling on [#665 (6894152131)](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6894152131),
item 2, on [#917](https://github.com/kebag-logic/milan-fpga/issues/917).
#917 measured a controller that keeps one AECP command in flight: at about
1 kHz it lost about one command in 21 once the burst was spent, and each lost
command cost it its transaction timeout and a retry (IEEE 1722.1-2021 9.3.2.6,
9.3.6). One in flight is that workload, not a rule of the protocol: a
controller may pipeline commands (9.2.2). The table's rates stay: a 1 ms
refill would charge the load gate one record a millisecond, taking AECP's
share from 0.047 to 0.235 and the load past 0.70. So a frame that finds no
token is held instead of dropped:

- **Where it waits.** In the ring, past `RX_HEAD`. `KL_mbx_rx` writes its
  words while it arrives and its two header words after the verdict, as for
  a committed frame, but leaves the head where it is. A second, per-channel
  write head runs ahead of the head by the held record; the next frame's
  words and its free space are based on it, so they never touch the held
  record. A tail ahead of `RX_HEAD`, inside the held record too, leaves no
  free word, as the contract says of any tail ahead of `RX_HEAD`.
- **When it is committed.** At the channel's next refill, which its commit
  spends, so it waits at most one refill period. A refill that lands between
  the verdict and the header writes commits the frame at once: a channel
  holds a frame only while its bucket is empty. `ARRIVAL_MS` stays the time
  its last byte arrived. A frame held when its channel is closed is still
  committed: it passed the filter while the channel was open, as a frame
  committed just before the close did. A reset forgets it.
- **Its ingress allowance.** A record that finds a token is published within
  64 clocks of its last byte; a held one waits up to its channel's refill
  period more. [FR_NFR.md 3.4.1](../reference/FR_NFR.md#341-control-service-budget-and-normative-timing)
  states each path's allowance and the response margins it leaves, and the
  [generated channel table](../reference/MAILBOX_CONTRACT.md#channels-and-the-ingress-filter)
  states each channel's held allowance from its `refill_ms`. `gen_mailbox.py`
  writes the margin table's ingress and margin columns from the same
  `refill_ms`, and `--check` fails when they differ from it.
- **What is dropped.** A channel holds one frame. While it holds one its
  bucket is empty, so every later frame of the channel that passes the
  filter and fits finds no token and is refused, in `RATE_DROP` (and
  `IRQ_STATUS.ERR`); one the filter refuses is dropped uncounted and one
  that does not fit counts in `RX_DROP`, as anywhere else. The held frame is
  committed first. Holding a frame counts nothing.
- **Its limit.** Once the burst is spent and a frame is held, any second
  frame of the channel that passes within the refill period is refused and
  counted: on AECP, a second controller's command, a pipelining controller's
  next command, and a response to a command this entity sent as a controller,
  which shares the bucket. The hold serves the one-in-flight workload #917
  measured; it does not admit fifty commands sent with no wait.
- **What is unchanged.** Every commit, held or not, spends one token, so the
  committed rate is the table's (the burst, then one record a refill period)
  and so is the load. The registers, the record layout and the contract
  version are unchanged, so the firmware image is too; printing the drop
  counters waits until after the flip. The mechanism is per channel, so every
  channel of the table holds its frame the same way. A frame that finds a
  token takes the same clocks as before.

The mailbox suite grades it on both adapters and on the host model (group
`HeldNotDropped`, checks B0 to B4 and B7 to B9: fifty AECP commands sent one
in flight at line rate all delivered in order, each by the next refill, the
bench's deadline; a third command behind a held one dropped and counted; a
controller at one command a millisecond losing none of a hundred; a reset
forgetting the held frame; a tail inside it; a ring with room for one record,
which the held one takes, refusing the next in `RX_DROP` with every unread
record intact; filtered and cut frames behind a held one counted nowhere; a
frame held across a close committed), on the RTL at the clock (B5: a refill
landing in each clock around the header writes) and over every clock of every
check (B6: no channel holds a frame while its bucket holds a token). The CPU
budget harness measures a held record from its last byte (group `aecp-held`,
[its README](../../tb/verilator/ctrl_service_budget/README.md#a-held-record)).

## Bus adapters and the hard core

`KL_mbx` answers a write, and a read of a receive ring or the event ring, one
cycle after the request, on a minimal port. A read of any register is
answered two cycles after it (#870, a timing cut): the register read
multiplexer decodes a copy of the read's offset registered at the request,
never the bus, so no path runs from the bus bridge to its output register.
The bound-talker read-back is read the same cycle, from an address
registered at the request. The added cost is one mailbox clock per register
read, 10 ns at the split's 100 MHz, and none per ring read or write. The
multiplexer is the AND-OR of one select per register, each word ANDed with
its own select and the words ORed, with no priority chain (#870, a timing
cut, no added cycle). That is a multiplexer only while at most one select is
set, which the contract's disjoint address map gives: the generator computes
every register's offsets from the contract and refuses a window laid over
another, naming both registers (`check_read_onehot`); its cross-check finds
the AND-OR in the tracked skeleton (`read_mux_findings`); and the mailbox
suite reads every word of the window and counts any read two selects answer
(its check S0).

Two more cuts shorten that path, again with no added cycle (#1321). A read
finds the interface, entry and register of its registered offset in the
offset's own bit fields: no block's base is subtracted, so no carry chain
stands before a select. That holds because every block starts at a multiple
of its stride, and every entry table at a multiple of its size rounded up to
a power of two; the generator refuses a contract that breaks either rule
([`mailbox_bases.py`](../../sw/mailbox/mailbox_bases.py)). And the OR is cut
into four groups, each with an answer register of its own; the answer is the
OR of the four. A group that the offset does not name loads 0, so nothing has
to be cleared. Most of this path's delay is wire, so the groups follow the
places the registers take on the routed chip:

| Group | Registers |
|---|---|
| 0 | the global, interface and channel registers |
| 1 | the bound talkers, and the publication and face registers outside an entry table |
| 2 | the publication block's entry tables |
| 3 | the face block's entry tables |

A register in a wrong group would still read right, because the four are
ORed. So `read_mux_findings` checks the group of every word, too, and the
generator refuses an entry table's register outside its table's group, and any
other register in one. Between groups 0 and 1 it has no rule: a new register
without a group is in group 0. To move a
register to another group, change its term in `read_terms`
([`mailbox_skeleton.py`](../../sw/mailbox/mailbox_skeleton.py)) and generate
the skeleton again.

The routed 8x8 image has 0.030 ns to spare on this path without the two cuts
and 0.799 ns with them, at the recipe's placer directive. Three placements
give at least 0.676 ns. The three registers more are 96 flip-flops, and the
synthesis adds four copies of the registered offset's bits. The image does
not grow in slices.

A write of a register is decoded once, in the cycle of its request, and done
in the next one, the cycle of its answer (#1424, a timing cut). Each register
has one bit of `wr_hit_r` for its enable, so no path runs from the bus to the
thousands of flip-flops that the host writes, which lie all over the chip
([`mailbox_write.py`](../../sw/mailbox/mailbox_write.py)). The bus answers as
before, and a read of the mailbox right behind a write gives the new value. But
the register, and with it a doorbell, a command, a refusal in BUS_ERR and the
fall of the interrupt after its clear, moves one mailbox clock later than
without the cut.
The bound-talker tables and the transmit rings still take a write in the cycle
of its request.

A host can see that later fall in `CHI_IRQ_STATUS.MBX`, which reads the
mailbox's interrupt line itself. On Wishbone a read of it in the bus cycle
right behind the write that clears the cause still gives 1. With one idle clock
between the two, and on AXI4-Lite always, it gives 0
([`tb/verilator/chi`](../../tb/verilator/chi), `check_clear_right_behind`).

The decode of a write still subtracts the block's base and compares. Its offset comes
straight from the bus, late in the cycle, and there the bit fields were
slower: two to three logic levels more, before any placement. So the two
sides have two forms, and one could name another register than the other. The
generator works the blocks' decodes of both sides out at every word of the
window and refuses a difference
([`mailbox_decode.py`](../../sw/mailbox/mailbox_decode.py)). The selects behind
them that name one register for a write, the bits of `wr_hit_w`, are not in that
comparison. The decode bench holds them: it writes every word of the window and
looks at which register moves
([`run-decode`](../../tb/verilator/mbx/README.md#the-decode-on-its-own)).

A bus adapter holds one request until its answer, which Wishbone B4 and
AXI4-Lite allow to come any cycle later, so the adapters are unchanged.
[`KL_mbx_wb`](../../hdl/milan/mailbox/KL_mbx_wb.sv) presents it to the
on-chip RISC-V over Wishbone; [`KL_mbx_axil`](../../hdl/milan/mailbox/KL_mbx_axil.sv)
presents the same window to a hard core over AXI4-Lite. Neither adds to the
contract: 32-bit accesses, the refusal of a partial byte strobe (counted in
BUS_ERR) and every register's meaning are `KL_mbx`'s. The mailbox suite runs
every check through both.

In the split placement [`KL_mbx_dma`](../../hdl/milan/mailbox/KL_mbx_dma.sv),
the record mover, sits on the host port between `KL_mbx_wb` and `KL_mbx`
(#665, owner decision 2026-10-29). It moves a record's payload between a ring
and the CPU's memory through the CPU's coherent DMA port, in the ring words
and order the driver's word loop uses, and adds nothing to the contract
either: its control registers are a CSR bank of their own
(`milan_soc.CTRL_MBX_DMA_REGISTERS`), the header words, counters and
doorbells stay the driver's, and while a move runs an access of the CPU's
waits for it. On the host port it keeps `KL_mbx`'s rule: one request, none
until its answer, which comes one cycle after the request or two for a
register read (#870); the mover holds the port for a CPU request from its
issue to its answer, however long that takes, and routes the answer to the
CPU (`cpu_wait_r`). Its ring address is a register that moves with the ring
index, loaded at a move's start and at each answer, so `KL_mbx`'s write
decode reads no add on the mover's address; it costs no cycle (#927).
[Split control memory, section 13](SPLIT_CONTROL_MEMORY.md#13-the-larger-fetch-l1-and-the-record-mover)
gives its measurement, and
[`KL_mbx_dma`](../../hdl/milan/mailbox/doc/KL_mbx_dma.md) shows a transfer.

Every AXI4-Lite output is a register or a function of registers only: no
path runs from an input to an output (AMBA AXI, IHI0022H, A3.1.1 and
A3.2.1). AW, W and AR are each taken into a one-entry slot by their own
handshake, in either order and in any cycle; READY is the emptiness of the
slot. A write goes to `KL_mbx` once both of its slots are full, a read once
its slot is, one request at a time, and B and R hold, with their payload,
until BREADY or RREADY. A write goes first when both wait; its B slot then
blocks the next write for a cycle, so a waiting read goes next. The AXI4-Lite
build adds its own checks to the suite: AW before W and W before AW, a read
beside a write, B and R held under backpressure, a reset with a transfer half
taken, back-to-back writes to distinct registers read back (each W paired with
its own AW, beside it and running ahead of it), and a probe that, on every
clock of the run, moves each AXI input with the clock held and requires every
AXI output to stay put.

A hard core with a weakly ordered memory model must map the window as device
(strongly ordered) memory, or put a barrier before each doorbell write, so a
record's words reach the window before its counter.

## The firmware: bare metal first

The firmware ([`sw/firmware/ctrl`](../../sw/firmware/ctrl/README.md)) has no
OS, no heap and no threads (the directive of 2026-10-05, #665 comment
5992455815). It is portable C11 in layers, each reaching the next only
through a small interface:

```mermaid
flowchart TB
    APP[ctrl_app: the static composition] --> LOOP
    APP --> ADPM
    LOOP[ctrl_loop: one event loop, bounded passes] --> MBX
    ADPM[adp_mbx: ADP ports on the mailbox] --> ADP[adp: Milan 5.6.3 core, no mailbox]
    ADPM --> MBX[mbx: rings, doorbells, timers, events]
    MBX --> HAL[mbx_hal.h: read32, write32, wait]
    LW[lwSRP, F4] --> PORT[port: shlan_malloc/calloc/free/printf]
    PORT --> POOL[ctrl_pool: static block pool]
    LOOP -. TICK x count .-> LW
    HAL --> MMIO[plat: MMIO window, RISC-V or hard core]
    HAL --> MODEL[host: mailbox model]
```

- **The bus port** is three functions (`mbx_hal.h`): a 32-bit read, a 32-bit
  write, and a wait that may return early. The MMIO implementation takes the
  window base from the platform's generated bus map (`CTRL_MBX_BASE`,
  `ctrl_plat_map_gen.h`): the control host interface window's base plus the
  mailbox block's offset in its contract (`chi_contract.h`, #1097); the host
  implementation drives the mailbox model and counts every access.
- **lwSRP's port layer** is provided here, with lwSRP's own prototypes, as
  of lwSRP `d1bb4f4e5954af6dabe7f210a6bf7adbb76bdd6b`, unchanged at the pin
  `e27b34c9231abaa862bdb73f807238b330aa4c51` (fetched from
  `https://github.com/kebag-logic/lwSRP` and checked out at that revision;
  the host test's lwSRP arm refuses another revision or an edited `src/`):
  `shlan_malloc`, `shlan_calloc` and `shlan_free` on a static block pool, and
  `shlan_printf` on a debug sink with one bounded line buffer. The pool is
  carved at boot from an arena the platform declares statically; an
  allocation takes the smallest class with a free block, a refusal is counted,
  and a double free or a foreign pointer is refused rather than corrupting a
  free list.
- **The event loop** runs passes in a fixed order (the events-first ruling
  on PR #668, comment 5994730420): first at most 8 event records, in ring
  order, each to every sink; then each bound channel's receive ring, at most
  2 records each; then one poll per module; then THE STEP, the saved-state
  store's one deferrable step, taken only in a pass that took no event and
  no record, while 1.0 ms of its 2.0 ms share is left (`ctrl_loop.h`; #665).
  Once more than two centiseconds have been dispatched since the step last
  ran or owed nothing, the next pass is the step's alone, before any input,
  so input that leaves no pass empty holds the store to one step every three
  ticks and itself waits one step at most.
  THE TRANSMIT, SRP's MRPDU build and the declarations it sends, has a pass
  given whole, the first the loop can give once SRP's adapter owes one, before
  an aged step and THE RETRY, AECP's round of change notices, which fills what
  the pass leaves (`ctrl_loop.h`; #665): built beside the composed burst's
  records it put the last SRP record past its bound at 8x8/2if. Up to three
  such passes stand in a row, one while an event or a record of THE DRAIN's
  channel waits. Since #894 the receive rings and that work are in two tiers
  (THE TIERS, `ctrl_loop.h`): tier 1, AECP's records first, past two while
  the pass has spent at most `CTRL_LOOP_DRAIN_US`, then, once AECP's take
  left none it would take, ACMP's, ADP's and MAAP's, each its due, then one a
  channel in turn; tier 2 only once tier 1 left no record to take: SRP's records in a
  slice from the pass's start (`CTRL_LOOP_SLICE_US`, stated for each shape ([THE SHAPES](SPLIT_CONTROL_MEMORY.md#the-shapes-and-8x81if)): the slice rule's choice at 1x1/1if, 0.9 ms since #901's restatement (0.95 ms before it), 1.475 ms at 8x8/1if, and 1.3 ms at two interfaces), and
  THE TRANSMIT's build and THE RETRY's round each a slice of a pass given
  whole, the build resumed in the next slice where one cannot hold it.
  A pass that dispatches a centisecond takes one record of a channel, not
  two (THE TICK's cap): the centisecond's consumers cost about 43,000 CPU
  cycles at 8x8/2if, and beside two records a channel that pass was the
  composed burst's heaviest.
  A TICK record's count is fanned
  out to every registered centisecond consumer, lwSRP's `shlan_timer_tick()`
  among them, at most 16 centiseconds per pass with the rest carried (a
  later record's count adds to what is carried), so lwSRP's leave, LeaveAll
  and periodic timers run on fabric time, lose no tick when the core is
  late, and catch up a bounded slice at a time. The store's consumer only owes
  its step, once however many centiseconds pass before a pass has room for it;
  the step makes no mailbox access.
  The owner's D4(b) decision (#665, 2026-10-27: the admitted backlog first)
  kept these counts; `ctrl_loop.h` states why. Every pass bound below charges
  a record at its channel's maximum length, and SRP's ring holds two of those.
  A full ring of events in every pass would raise each module's bound (ACMP's
  owed-frame bound from 9,270 to 12,222 accesses).
  Register `shlan_timer_tick` once, not lwSRP's `mrp_tick()` per
  application: `mrp_tick()` calls the same global tick, so one registration
  per MRP application would advance every timer that many times per
  centisecond.
- **The loop sleeps only when nothing is owed.** A poll returns whether its
  module still owes output, such as a frame its transmit ring had no room
  for. A pass that handled anything, or after which output or centiseconds
  are still owed, is followed by the next at once; only a pass that handled
  nothing and owes nothing sleeps in `mbx_hal_wait()`. Everything the core
  can then be waiting for raises the interrupt, so a platform that sleeps
  there (`CTRL_MBX_WFI`, which also needs the SoC's `ctrl_mbx` interrupt
  source and the CPU's interrupt mask enabled) never strands an owed frame.
- **A protocol is a ports-and-adapters module**, as lwSRP is. The ADP core
  ([`adp.h`](https://github.com/kebag-logic/tsn-c-stack/blob/5a07d9b7d87298f04b15aa28f0304ec88b0aef81/include/adp.h), the
  [TSN stack's](../../third_party/tsn-c-stack) since #697) knows no mailbox: it calls a
  send port, one timer per interface, the gPTP pair, the link level and a
  seed. The mailbox adapter maps those onto the driver; a test maps them onto
  fakes.

`ctrl_loop_open()` brings the mailbox up in the contract's order: check the
contract, write the filter's entity_id, enable the interrupt causes, start
the tick when a centisecond consumer is bound, and only then open the bound
channels.

## The ADP slice

One instance per AVB interface implements Milan v1.2 5.6.3 over the IEEE
1722.1-2021 6.2 ADPDU:

- ENTITY_AVAILABLE on its schedule: a random TMR_DELAY (0 to 2 s at startup
  with the link up, 5.6.3.5.2; 0 to 4 s otherwise), the frame, then
  TMR_ADVERTISE (5 s, 5.6.3.5.9), with available_index incremented after each
  frame sent (IEEE 1722.1-2021 6.2.2.15; Figure 6-2, WAITING); the first after
  a link-up comes within the entity's declared 6.0 s discovery time, derived
  term by term in [FR_NFR.md](../reference/FR_NFR.md#211-the-declared-discovery-time)
  (#970), the draw its largest term and the boot path none (#972);
- the seed of the draw, taken afresh on each transition out of DOWN and at no
  duplicate or disabled LINK_UP: the sum of
  the MAC address and the platform's microsecond clock, mixed with the entity ID and the interface (`adp_mbx.h`,
  THE DRAW; IEEE 1722.1-2021 6.2.4.2.2), so entities powered up together draw
  apart (Milan v1.2 Table 5.49);
- the ENTITY_DISCOVER answer for entity_id 0 or this entity, in WAITING
  (5.6.3.1, 5.6.3.5.4);
- the re-advertise on a grandmaster change (5.6.3.5.7);
- ENTITY_DEPARTING on SHUTDOWN (5.6.3.5.8, 5.6.3.5.11), never on a link
  change (5.6.3.5.6, 5.6.3.5.10).

ENTITY_DEPARTING carries the **current** available_index (the ruling on PR
#668, comment 5994972330). In the Advertise Interface state machine (IEEE
1722.1-2021 Figure 6-3), `doTerminate` leads to DEPARTING and
`txEntityDeparting()`, which sets every field but the per-interface ones from
the entityInfo variable (6.2.5.2.2); in the Advertise Entity state machine
(Figure 6-2) only INITIALIZE sets `entityInfo.available_index = 0`. The reset
"when transmitting an ENTITY_DEPARTING" of 6.2.2.15 therefore shows on the
next start: its first ENTITY_AVAILABLE carries 0. The processor's
`KL_adp_engine` sends the same values. The host test reads the field off the
wire for SHUTDOWN in WAITING and in DELAY, sent at once and deferred, the
restart, and the 32-bit wrap.

A frame the transmit ring has no room for is owed, and nothing that follows
drops an owed ENTITY_DEPARTING. A SHUTDOWN's DEPARTING keeps the index
current at that SHUTDOWN until the ring takes it, across a restart, a timer
expiry, a link change or another SHUTDOWN, and the oldest leaves first. A
restart's ENTITY_AVAILABLE never passes an owed DEPARTING: if its TMR_DELAY
expires first, the AVAILABLE is owed too, the machine stays in DELAY with no
timer running, and the AVAILABLE leaves, TMR_ADVERTISE is armed and WAITING
entered, only after the last owed DEPARTING. A DEPARTING queued behind another
therefore carries 0, because its run could send no AVAILABLE. An owed AVAILABLE
is dropped only by a link loss or a SHUTDOWN, which end the run it would have
announced; a GM change, an ENTITY_DISCOVER or a stray expiry in DELAY leaves
it owed (Table 5.51 ignores the first two there). A poll sends at most one
frame, so the per-pass bound below is unchanged. The host test runs the case
through the core's ports and through the driver, the model's timer and the
loop: advertise, fill the ring, disable, enable, let the new TMR_DELAY expire,
then drain. The wire carries DEPARTING with index 1, then AVAILABLE with index
0, then the machine is in WAITING with TMR_ADVERTISE armed and owes nothing.
It also checks a link loss and its return during the restart, before and after
the expiry (the DEPARTING stays owed), the three inputs that leave an owed
AVAILABLE owed, and a link loss that drops one with no poll in between.

At most two DEPARTINGs are owed, by construction (the round-4 assignment on
#665, comment 5999248955): the oldest, with its index, and one queued behind
it, which carries 0. A SHUTDOWN that finds both owed adds no third. It is
coalesced into the queued one and counted (`departing_coalesced`): its
DEPARTING would also carry 0, and nothing the interface sends can leave
between the two, so it could only repeat the queued frame back to back. The
wire keeps every distinct frame in order and drops only that repeat, which no
receiver acts on. A Milan listener that took the DEPARTING before it is in
TK_NOT_DISCOVERED, where RCV_ADP_DEPARTING is ignored (Milan v1.2 Table
5.54), and IEEE 1722.1-2021's `removeEntity` (6.2.6.3.5) finds no record left
to remove. The host test fills both places and then shuts down 100,001 more
times. Each of those SHUTDOWNs is counted, and the two owed DEPARTINGs and the
oldest one's index are unchanged. Once room returns, the wire carries
DEPARTING 1, DEPARTING 0, then the restart's AVAILABLE 0.

The ADPDU fields come from the entity model through the same derivations the
fabric's engine is fed from:
[`adp_entity.py`](../../sw/firmware/ctrl/adp/adp_entity.py) reads the
builder's ADP identity and shape and the processor's `ADP_ENTITY_CAPS_C`, and
the host test compares every field, for every shipped config, with what the
fabric is programmed and compiled with.

The fabric timer slot of an interface carries every arm with a fresh tag. An
expiry already in the event ring when the firmware stopped or re-armed the
slot carries the old tag and is discarded by it: the mailbox form of Table
5.51's "x" cells.

The listener's discovery machine (5.6.4) feeds ACMP and belongs to F3
([The ACMP module](#the-acmp-module)). Its ENTITY_AVAILABLE and
ENTITY_DEPARTING from bound talkers reach it through the ADP channel's
bound-talker term ([its filter](#discovery-and-the-adp-channels-filter)).

F3 must also meet the listener-discovery timing requirement.
[H-DISC](../reference/FR_NFR.md#342-control-service-test-hooks) starts at received AVAILABLE/DEPARTING publication or original TMR_NO_ADP expiry.
It ends after discovery and resulting connection-state commitments.
Any resulting TX commit shares that same service allowance.
Normative waits are recorded separately; service remains within its 20 ms bound.
Milan v1.2 5.6.4.1 requires processing every matching bound sink.
Sections 5.6.4.5.1/.2 arm/reset aging from the received `valid_time`.
IEEE 1722.1-2021 6.2.2.5 defines its two-second units.
Table 5.54 and 5.6.4.5.1-.4 supply the transition checks.
They cover available_index restart, interface/GM/domain mismatch, departing and expiry.
Delayed receive handling or aging must fail H-DISC independently.
F0's advertiser checks do not establish this listener timing.

### Service latency

F2 adds an opt-in [bare-metal MAAP owner](../../sw/firmware/ctrl/maap/README.md).
Its H-MAAP tests use the FC channel and the existing AAF/CRF CSR allocation output.
The page records Annex B coverage, per-event work and host timing assumptions.
The all-fabric placement remains available.
F3 composes it with ADP and ACMP in one app
([the composition](../../sw/firmware/ctrl/README.md#the-composition)).

The figures below are F0's conditional mailbox-access evidence.
[NFR-SCOUT-03](../reference/FR_NFR.md#341-control-service-budget-and-normative-timing)
adds the project budget for integrated firmware, `T_svc = 20 ms`, approved on 2026-10-29 ([#665](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6495692075)).
Each path is graded against min(T_svc, its family's ceiling).
Its [hooks](../reference/FR_NFR.md#342-control-service-test-hooks) count backlog and egress separately.
F0 does not prove that target-time budget.

The D3 ruling on #640 asks each lane to state and test a deterministic upper
bound per response path. The bound is stated in mailbox accesses and holds
under four assumptions ([`ctrl_loop.h`](../../sw/firmware/ctrl/loop/ctrl_loop.h)):

- **A1, backlog.** At most a full event ring (16 records; the ring holds no
  more) and at most a full receive ring per channel, counted in the smallest
  record the filter passes (a frame that reaches the subtype byte: 6 words, so
  42 in the ADP ring).
- **A2, callbacks.** A sink, a handler, a centisecond consumer and a poll
  each cost at most the accesses its module states, and none waits on the
  fabric.
- **A3, transmit room.** A response finds room in its transmit ring, and its
  module owes no frame ahead of it. When it does not, its module owes it and
  the loop keeps passing. A poll sends one owed frame per pass and interface,
  oldest first. So a response with k frames owed ahead of it is committed in
  pass k + 1, counted from the first pass that starts after the merge frees
  the room, and not before the pass that takes its input. A module bounds k;
  for ADP, k is at most 2.
- **A4, bus.** The figures count accesses. Time is that count times the
  platform's cost per access, which F0 has not measured.

Every input is handled inside the pass that takes it. An event is taken by
the second pass that starts after the fabric posts it (16 records, 8 per
pass, events first); a record of a channel by pass ceil(backlog / 2), 21 for
ADP. A pass of F0's composition costs at most 407 accesses (8 events at 6 +
31, 2 ADP records at 36 + 4, one poll at 31). With the pass already running
when the input arrived, and under A3, an event's response is committed
within 3 x 407 = 1,221 accesses and an ADP record's within 22 x 407 = 8,954.
At an assumed 1 us per access, which is not a measurement, that is under 9 ms
against Milan's 0 to 4 s TMR_DELAY and 5 s TMR_ADVERTISE (Table 5.50).

An owed response (A3) can leave after the pass that takes its input. An
ENTITY_AVAILABLE behind k owed DEPARTINGs (k at most 2) is committed in pass
k + 1, counted from the first pass that starts after the room returns. If the
pass that takes its TMR_DELAY expiry comes later (by pass 2, as for any
event), it is committed in that pass. Either way it is committed by pass 3,
counted from the first pass that starts after both the room's return and the
expiry. With a pass already running then, that is within 4 x 407 = 1,628
accesses (`ADP_MBX_OWED_PASSES`, `ADP_MBX_OWED_ACCESSES`). The host test
leaves 1, 2 and 64 SHUTDOWNs behind a full ring, takes the expiry before and
after the room returns, and requires the AVAILABLE in pass k + 1 (measured: 63
to 99 accesses, the same for 64 SHUTDOWNs as for 2).

Each response path's own cost, in the pass that takes the input, with
nothing else pending:

| Path | Mailbox accesses in the pass | Response |
|---|---:|---|
| RCV_ADP_DISCOVER | 31 | TMR_DELAY armed |
| TMR_DELAY expiry | 39 | ENTITY_AVAILABLE committed, TMR_ADVERTISE armed |
| TMR_ADVERTISE expiry | 11 | TMR_DELAY armed |
| GM_CHANGE | 11 | TMR_DELAY armed |
| LINK_UP / LINK_DOWN | 12 / 9 | TMR_DELAY armed / timer stopped |
| SHUTDOWN | 29 | ENTITY_DEPARTING committed |

The figures are `ADP_MBX_LAT_*`, `ADP_MBX_PASS_MAX`, `ADP_MBX_EVT_ACCESSES`
and `ADP_MBX_RX_ACCESSES` in [`adp_mbx.h`](../../sw/firmware/ctrl/adp/adp_mbx.h),
with their derivation. The host test counts every access of each path on the
model and fails one that exceeds its bound. It then fills both rings with
legal records (15 timer expiries and ADP's own TMR_DELAY expiry last, 28
minimal ENTITY_DISCOVERs) with 30 centiseconds coalesced behind them, and
requires events first in every pass, the expiry's ENTITY_AVAILABLE in pass 2
(measured: 175 accesses), the receive ring cleared by pass 14 (457
accesses), no pass above 407 (measured: 105), every centisecond delivered at
most 16 per pass, and no sleep before the backlog is gone. A measurement in
CPU cycles on the shipping core needs the switch-on SoC in the CPU
simulation and is left open (see [Open items](#open-items)).

## The ACMP module

Lane F3 runs Milan v1.2 5.5 (connection management) and 5.6.4 (the listener's
discovery machine) on the core, over IEEE 1722.1-2021's ACMPDU (8.2.1) at
Milan's 56 bytes (5.5.2.2). It is three units, each citing its clauses in
its header ([module page](../../sw/firmware/ctrl/README.md#the-acmp-module)):
the core in the [TSN stack](../../third_party/tsn-c-stack) (#697), the
adapter and the binding owner in
[`sw/firmware/ctrl/acmp`](../../sw/firmware/ctrl/acmp).

- **The core** ([`acmp.h`](https://github.com/kebag-logic/tsn-c-stack/blob/5a07d9b7d87298f04b15aa28f0304ec88b0aef81/include/acmp.h)) knows no
  mailbox. It implements every listener transition of Table 5.30 (5.5.3.5.1
  to 5.5.3.5.48) per sink, the talker's answers of 5.5.4, the discovery
  machine of Table 5.54 (5.6.4.5.1 to 5.6.4.5.4), the timers of Tables 5.26
  and 5.29, the lock (5.5.2.4) and the saved binding record. Its transport
  is a port set like ADP's (frames, the clock, one timer per AVB interface,
  the gPTP pair, a seed). The entity's other owners (the lock, the talker's
  sources, the listener's SRP, the saved-state store, the notifier) form an
  env the integrator provides.
- **The adapter** ([`acmp_mbx.h`](../../sw/firmware/ctrl/acmp/acmp_mbx.h))
  binds the acmp channel and one fabric timer slot per AVB interface. The
  slot is armed at the earliest deadline among the interface's sinks, with
  a fresh tag, so a raced expiry is discarded as ADP's is. It reaches F0's
  ADP module through the loop's public binding only: it stands in front of
  the adp channel's handler, hands each ENTITY_AVAILABLE and ENTITY_DEPARTING
  record to discovery, and passes every other record to ADP's handler
  unchanged. It keeps the adp channel's bound-talker table equal to the
  sinks' bindings ([below](#discovery-and-the-adp-channels-filter)).
- **The binding owner** ([`acmp_nvm.h`](../../sw/firmware/ctrl/acmp/acmp_nvm.h))
  serves lane F1's state port for the binding group and forwards every other
  group to the integrator's owners. At boot the store's walk restores each
  saved binding into PRB_W_AVAIL with discovery running (5.5.3.5.2, fast
  connect); a roll-back drops every one. While a slot the store could not
  read holds its writer, nothing is persisted, as F1 rules.

The protocol state is keyed per AVB interface: a sink's probes leave on its
interface, a source answers only probes that arrived on its own, and a sink
takes ADPDUs only from its own interface. Responses key on the consumer's
unique ID: a PROBE_TX_RESPONSE belongs to the sink its listener_unique_id
names, and only when its controller, talker, talker_unique_id and
sequence_id are those of the probe that sink sent (5.5.3.5.18 step 1). Each
new PROBE_TX_COMMAND takes the next sequence_id (IEEE 1722.1-2021 8.2.1.15);
the duplicate sent on the first TMR_NO_RESP repeats it (5.5.3.5.16).
TMR_NO_RESP runs 200 ms from the send the transmit ring accepts, for the
probe and for its duplicate: a probe owed behind other frames holds its
timer until it leaves (5.5.3.5.3 steps 5 to 7, 5.5.3.5.16 steps 1 and 2).
Its deadline is taken from a clock read after that send returns, so neither
the time the send takes nor a clock the entry read before it (a timer
expiry's) shortens the 200 ms.
Only AVTP version 0 is read: an ACMPDU or ADPDU of another version is
discarded before it is decoded (IEEE 1722-2016 4.4.3.4; IEEE 1722.1-2021
8.2.1.3, 6.2.2.3). The fabric's filter does not read the version, so the core
does.

A change of a sink's Table 5.22 items is reported through the env's
`changed` port only after the response of the command that caused it has
been taken by the transmit ring (#653). A response that finds no room is
owed, in order (at most eight frames), and its change waits with it. A
command that arrives with all eight owed, or a BIND_RX that arrives with
fewer than two owed slots free, is declined, not dropped: the adapter keeps
it and takes no later acmp record. After each poll that sends
an owed frame it offers the kept command again, then the records waiting in
the acmp ring, until the core declines one or none is left (tsn-c-stack
ACMP-12, its redelivery rule; the adapter's header states the passes). The
F5 application bridge queues the corresponding AECP notification from that port. Every port call is
bracketed by a flag, and an entry while it is set does nothing but count
(#678); the host tests' build also reports it to the test.

### Discovery and the adp channel's filter

Milan v1.2 5.6.4.1 needs every ENTITY_AVAILABLE and ENTITY_DEPARTING of a
bound talker at the listener. The term is decided on
[#665 (6029368753)](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6029368753):
ENTITY_AVAILABLE and ENTITY_DEPARTING of a talker bound on the receiving
interface; F3 round 2 adds the term. Admitting every AVAILABLE instead would
share the channel's token bucket with every entity on the network, so
foreign announcements could crowd out the bound talker's and cause a false
TMR_NO_ADP (5.6.4). The core still filters exactly.

The term is the adp channel's third accept term in the contract (`eq_bound`,
message types 0 and 1, entity_id at wire byte 18; contract 2.1). It reads a
bound-talker table in the mailbox block: per AVB interface, one entry per
listener stream (16, the firmware's `ACMP_MAX_SINKS` and the saved-state
binding block's), each `BOUND_EID_LO`, `BOUND_EID_HI` and `BOUND_EN`
([reference](../reference/MAILBOX_CONTRACT.md#interface-bound-talker-registers)).
`KL_mbx_rx` compares the entity_id with the table of the interface the frame
arrived on, never another's. The change only adds, so the contract's minor
moves: a firmware built against 2.0 leaves the table empty and sees the 2.0
filter.

The table is held in distributed RAM and compared byte by byte as wire bytes
18 to 25 arrive (lane F3 round 3, the area ruling on
[#665 (6032450078)](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6032450078)).
Each entry's eight identity bytes sit in a shift register of its own, byte b
at tap b, so identity byte b of a frame is compared with byte b of every
entry of its interface at once, and each entry's match flag keeps the AND;
the verdict at the frame's end reads the flags, where it always did. The
host's `BOUND_EID` words live in a read-back memory, two words an entry. A
copier shifts an entry's bytes in from it when `BOUND_EN` is set, or a word is
written while it is set, one byte in each cycle the host leaves that memory.
An entry takes part only while `BOUND_EN` is set and no copy of it is owed,
from the frame's first identity byte to its verdict, so:

- a frame whose identity passes while its entry is cleared and set again, or
  copied again, never matches that entry, even when the rewrite is over by
  the verdict, and a half-written identity never matches;
- an entry takes part once its copy is made: from the RTL, at most 176
  clocks (1.76 us at the 100 MHz system clock) after the last write that owes
  one, for all sixteen entries of one interface owed at once, plus a clock for
  each host write to the tables meanwhile and two for each read (the read
  holds the read-back memory in its request's cycle and the next, #870). That is nothing to discovery,
  whose announcements are seconds apart, and the suite waits for it.

Distributed RAM keeps its contents through a reset, so a word not written
since the reset reads 0 and is copied as 0, by one flag a word, and a reset
still clears the table as the contract says.

The firmware keeps the table. The core's `admit` port is called whenever a
sink is bound, unbound or bound to another talker; the adapter writes sink
k's talker into entry k of its interface's table, clearing `BOUND_EN` before
it writes an identity, so a half-written entry never matches. The bindings
the store restores at boot are written by `acmp_open`, which
`ctrl_app_open` calls after the contract check. The co-simulation shows the
bound talker's ENTITY_AVAILABLE crossing the RTL's filter into discovery, and
another talker's refused by both filters.

### ACMP service latency

Each response path's own cost, in the pass that takes the input, with
nothing else pending, in the composition of ADP and ACMP. The bounds are
`ACMP_MBX_LAT_*` in [`acmp_mbx.h`](../../sw/firmware/ctrl/acmp/acmp_mbx.h),
with their derivation. The host test counts every access of each path on the
model and fails one that exceeds its bound. Each bound also has a planted
defect that adds accesses to its path.

| Path | Bound | Measured | Response |
|---|---:|---:|---|
| BIND_RX | 77 | 77 | binding published, response, PROBE_TX, TMR_NO_RESP armed, the talker admitted |
| UNBIND_RX | 50 | 50 | binding published, response, timer stopped, the talker withdrawn |
| GET_RX_STATE | 47 | 47 | response |
| PROBE_TX_RESPONSE | 32 | 28 to 32 | TMR_NO_TK armed and the stream published, or TMR_RETRY armed |
| PROBE_TX | 48 | 48 | response and accepted-probe freshness timestamp |
| GET_TX_STATE, DISCONNECT_TX, GET_TX_CONNECTION | 48 | 47 | response |
| TMR_DELAY, or the first TMR_NO_RESP | 35 | 35 | PROBE_TX, the clock read after it, TMR_NO_RESP armed |
| the second TMR_NO_RESP, TMR_RETRY, TMR_NO_TK | 14 | 12 to 14 | the next timer armed; a TMR_NO_TK publishes the binding without its stream |
| ENTITY_AVAILABLE from its RX_HEAD (H-DISC) | 35 | 35 | TMR_DELAY armed |
| ENTITY_DEPARTING from its RX_HEAD (H-DISC) | 30 | 29 | timer stopped or re-armed |
| TMR_NO_ADP (H-DISC) | 12 | 12 | TK_NOT_DISCOVERED, timer re-armed |

The H-DISC rows are measured from the record the model's filter commits (its
RX_HEAD), through the bound-talker term, at one interface and, in the
`acmpif2` arm, at each of two.

A pass of the composition costs at most 2,754 accesses (`ACMP_MBX_PASS_MAX`;
1,030 before the kept command's redelivery, 1,012 before the publication
block). That covers 8 events at 6 + 31 + 4, sixteen sinks' due timers at one
probe each, the clock read after it and one `BINDING` write (24), 2 adp
records at 36 + 7, 2 acmp records at 36 + 52 (a BIND's `BINDING` write
included), ADP's poll at 31, one owed ACMP frame at 25 (a probe's: the clock
and its TMR_NO_RESP) and, after it, the redelivery at 1,724: the kept
command's handler (52) and a full ring of 19 records at 36 + 52
(`ACMP_MBX_REDELIVER_MAX`). ADP's records and events are served by the same
passes, so the ADP figures above (407 a pass) hold for ADP alone. With ACMP
composed, ADP's figures take the same pass count at 2,754.

The bound with a backlog counts from a pass already running when the input
arrived, under A1 to A4. T_svc is 20 ms, and so is the ceiling: 10 % of the
200 ms transaction timeout (Table 5.26), which also bounds a discovery
input's resulting ACMP action
([3.4.1](../reference/FR_NFR.md#341-control-service-budget-and-normative-timing)).
So every row's bound is 20 ms. The access times are that bound over the
row's accesses, rounded down.

| Input | Taken by pass | Bound, accesses | Access time for the 20 ms bound | Measured on the model |
|---|---:|---:|---:|---|
| an event behind 15 others | 2 | 8,262 | 2.42 us | every event by pass 2; worst pass 193 accesses |
| an ACMP command behind a full acmp ring (19 records of the smallest frame) | 10 | 30,294 | 0.66 us | 19 smallest records cleared in pass 10; 12 full commands behind 16 events, worst pass 193 |
| an ENTITY_AVAILABLE behind a full adp ring, from its RX_HEAD (H-DISC) | 21 | 60,588 | 0.33 us | 26 records through the filter, the ENTITY_AVAILABLE served in pass 13, 333 accesses |
| a response with 7 frames owed ahead of it | 8, after the room returns | 24,786 | 0.80 us | pass k + 1 for k = 0, 3 and 7: 26, 104 and 208 accesses |

The access time is not measured (A4). At F0's assumed 1 us per access every
path's own figure is under 0.1 ms, and the event's backlog bound (8.26 ms)
fits the 20 ms bound. The bound behind a full acmp ring (30.29 ms), the bound
behind a full adp ring (60.59 ms) and the owed-frame bound do not. The
owed-frame bound, 24,786 accesses (9,270 before the kept command's
redelivery, 8,865 before round 2 added the probe's timer to a poll, 8,964
before round 4 added the clock read after each probe sent at once, and 9,108
before the publication block), is 24.79 ms at that figure, the time waiting
for room excluded. Each poll that sends now also reads the acmp ring's
RX_HEAD once for the redelivery, so the measured owed paths take one access
more a pass. The
bounds charge every pass with every term at its maximum at once (sixteen
sinks each probing, eight events each at ADP's costliest action, a full ring
redelivered after every poll), which the measured backlogs stay far below. Whether these paths meet their bound on the
shipping core is open until the access time is measured (see
[Open items](#open-items)). Meeting it may need a tighter per-pass
composition rather than a faster bus. H-ACMP's wire round trip (under 200 ms
with margin) needs the datapath tap and is not measured here.

With MAAP and F3b freshness publication composed as well, a pass costs at most
3,507 accesses (`CTRL_APP_THREE_PASS_MAX`; 3,603 at two interfaces).
MAAP adds each of eight event callbacks at 65 accesses, two records at
20 + 64, and each interface's poll at 65. These bounds fund up to sixteen
source freshness reads in the dispatch path, outside every MAAP callback.
Each input has the same pass count as above.

| Input | Taken by pass | Bound with MAAP, accesses | Access time for the 20 ms bound |
|---|---:|---:|---:|
| an event behind 15 others | 2 | 10,521 | 1.90 us |
| an ACMP command behind a full acmp ring | 10 | 38,577 | 0.51 us |
| an ENTITY_AVAILABLE behind a full adp ring, from its RX_HEAD (H-DISC) | 21 | 77,154 | 0.25 us |
| a response with 7 frames owed ahead of it | 8, after the room returns | 31,563 | 0.63 us |

On the model, 15 events, 12 acmp records and 7 maap records behind them
take a worst pass of 231 accesses (233 at two interfaces), every record and
event within 10 passes (`test_acmp_mbx.cpp` F6).

At F0's assumed 1 us per access the event bound (10.52 ms) still fits the
20 ms bound; the owed-frame bound (31.56 ms), the bound behind a full acmp
ring (38.58 ms) and the one behind a full adp ring (77.15 ms) exceed it.

With F4's SRP attached before the loop starts, `CTRL_APP_PASS_MAX` is 4,840
accesses at one interface and 4,980 at two, including the F3b freshness queries. `ACMP_MBX_PASS_MAX` already
includes ADP. Add the MAAP and SRP pass bounds and remove two duplicate
sets of event-record reads: the eight shared records are each read once.
Add `CTRL_APP_SRP_FEEDBACK_MAX`: seven accesses per sink, at most 16 sinks.
Registration followed by withdrawal can stop or re-arm two timers.
Withdrawal can also read the clock and initial random seed, and publishes
the sink's binding without its stream.
Kind updates preserve state and require no additional mailbox access.
`srp_bounds.h` derives SRP's 1,269 / 1,313 accesses from the maximum frame,
one transmitted frame a poll (#665), bounded reception, link reconciliation,
retry clocks and the publication term (a reset's five writes, an adoption's
three, two licence changes for each of 16 sources: 40 per interface). lwSRP sends at most one frame per call. Its centisecond callbacks
make no mailbox access. The composition now queues ACMP's binding requests
per sink and delivers them in a fifth poll after SRP service returns.
It preserves the configured interface, retries transient refusals, and supersedes
pending requests on unbind or replacement. Invalid VIDs are parked visibly
until another request, allowing the loop to sleep. The poll also delivers
retained SRP registration, kind changes and withdrawal after SRP returns.
A subsequent registration cannot erase an earlier withdrawal.
Accepted ACMP replacement retires obsolete feedback. Binding delivery
itself makes no mailbox access; the feedback allowance covers ACMP timer work.
CPU work and external port costs require separate measurement.
Filter observation scans sinks once per received AttributeEvent.
Registrar visits occur before/after receive, after ticks and during polling.
Target calibration must include both costs; this table bounds mailbox accesses only.

| Input | Taken by pass | Four-module bound, IF=1 / IF=2 | Access time for the 20 ms bound, IF=1 / IF=2 |
|---|---:|---:|---:|
| an event behind 15 others | 2 | 14,520 / 14,940 | 1.37 / 1.33 us |
| an ACMP command behind a full acmp ring | 10 | 53,240 / 54,780 | 0.37 / 0.36 us |
| an ENTITY_AVAILABLE behind a full adp ring | 21 | 106,480 / 109,560 | 0.18 / 0.18 us |
| a response with 7 frames owed ahead of it | 8, after room returns | 43,560 / 44,820 | 0.45 / 0.44 us |

At 1 us per access, event envelopes are 14.520 / 14.940 ms.
Both fit the 20 ms bound, T_svc and the ACMP ceiling alike; none of the
other rows does.
The firmware gate compiles these header bounds at both interface counts.
It checks each product and conservatively rounded access-time threshold.
Its controls spoil each table cell and the event-time conclusion.
No target timing acceptance is claimed. Backpressure and retained SRP input
consume their original service interval; a retry or a normative wait never
starts a new allowance. SRP can defer its own reception behind events or owed
output, so these inherited ACMP/ADP pass counts are not SRP delivery bounds.
The H-SRP tests separately measure that adapter's conditional service envelope.
The U6/F6 SRP variants in `test_acmp_mbx.cpp` exercise all four modules at one
and two interfaces, with an exact IRQ mask and an SRP-only wake from idle.
SRP takes the shared tick, leaving ADP, ACMP and MAAP's timer slots disjoint.

### Differences from the processor

The `acmpwalk` arm runs the processor's own expectations against the
firmware: its F05.3 model of Table 5.30 in lock step (88 cells), its Table
5.54 transcription (33 cells) and its talker suite's F05.11 constants.

None remains. Up to processor `2ad2f845` the walk asserted four differences,
filed as processor issue
[#168](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/168),
and normalised the first two in the walk and the third's status byte in its
scenario before comparing. Processor `2cbed0a9`, adopted by
[#708](https://github.com/kebag-logic/milan-fpga/issues/708), answers as the
firmware does, so frames and records are compared raw. Each former difference
is now a check that fails if the processor's old answer returns:

- LD1, UNBIND_RX_RESPONSE's talker fields: 0 in both frames (Milan v1.2
  Table 5.36); an echo of the command's fields fails it.
- LD2, the ACMP status after a TMR_RETRY with the talker discovered: both
  keep the status the retry was for, since 5.5.3.5.30 step 2 sets none; a
  zeroed status fails it.
- LD3, the lock's refusal: both send 16, CONTROLLER_NOT_AUTHORIZED in IEEE
  1722.1-2021 Table 8-3, byte for byte; the former 13, TALKER_MISBEHAVING,
  fails it.
- TD1, DISCONNECT_TX for a source that does not exist: the firmware answers
  TALKER_UNKNOWN_ID (5.5.4.2 step 1, Table 5.44), graded on the firmware's
  half because the talker arm reuses constants, not a model. The processor's
  own talker suite now grades its half the same way. Milan v1.2 5.5.2.7
  summarises DISCONNECT_TX as succeeding without changing the talker's
  state. 5.5.4.2 governs: 5.5.2.7 is an overview that defers to 5.5.4 for the
  complete behavior, and 5.5.4.2 is the normative procedure, which validates
  the source first. SUCCESS without a state change applies to a valid source
  (the ruling on #665, comment 6030067436).

## The publication block

In the split placement the fabric datapath can no longer read the protocol
processor's class-D outputs: the firmware owns ADP, ACMP, MAAP and SRP. The
ruling on [#665 (6088423771)](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6088423771),
decision 2 (a), puts every class-D value the datapath reads on the wire in a
block of the mailbox window, contract 2.2
([reference](../reference/MAILBOX_CONTRACT.md#interface-publication-registers)).
Contract 2.4 adds a source entry per talker stream for the stream_id it
declares (#799, the ruling on its STOP, comment 6460917634).
Firmware writes each value before the response that promises it
([placement contract](../ARCHITECTURE_HW_SW_SPLIT.md#1-ownership-rule)). The
datapath of the split placement reads the block from `KL_mbx`'s port
`pub_o`, which `KL_mbx_cdc` carries to its port `i_ctl_pub`. The selection
is static and made at build time by
[the placement switch](#the-placement-switch), `CTRL_SPLIT_P`. The all-fabric
build carries no mailbox, so it is unchanged. The `--ctrl-mailbox` SoC builds
the split datapath and reads every port.

| Value | Register, interface i | Writer | Written before | Processor output it stands for |
|---|---|---|---|---|
| talker DA gate, bit s | `DA_GATE.OPEN` | MAAP adapter, its range port | the allocation is reported, which a PROBE_TX_RESPONSE then promises (Milan v1.2 5.5.4.1) | `acmp_declaring_o`: valid DA and fresh probe or registered Listener |
| listener bound, sink k | `BINDING.BOUND` | ACMP core's publish port, through its adapter | any frame of the entry: the BIND_RX and UNBIND_RX responses | `acmp_bound_o` |
| listener started, sink k | `BINDING.STARTED` | the same | the BIND_RX response that echoes STREAMING_WAIT; a START_STREAMING or STOP_STREAMING is published before the notifier and before `acmp_set_started` returns to F5's bridge (`ctrl_app_aecp.c`), whose response leaves a loop pass later | the wrapper's `aecp_strm_started_o`, which the ACMP binding record owns |
| bound stream_id, sink k | `SID_LO`, `SID_HI`, `BINDING.SID_VALID` | the same | the end of the settling entry, before the notifier; any later GET_RX_STATE response | `acmp_bound_sid_o` |
| SRP stream gate, bit s | `LICENCE.ACTIVE` | SRP adapter | each licence report, revocations by a reset or by destroy included | `srp_active_o` AND `srp_sr_admitted_o` |
| Talker declared, bit s | `TALKER_DECL.DECLARED` | SRP adapter | the declarations it describes, at participant creation and Domain adoption; cleared before a reset or destroy removes them | `srp_tk_decl_state_o` other than NONE |
| idle slope | `IDLE_SLOPE.BPS` | SRP adapter | the declarations it admits, at participant creation and Domain adoption | `srp_sum_slope_bps_o` |
| SR class A Domain | `SR_DOMAIN` VID, PRIORITY, ADOPTED | SRP adapter | the Domain and Talker declarations that carry it | `srp_domain_adopted_o`, `class_a_prio_o`, `class_a_vid_o` |
| talker stream_id, source s | `SRC_SID_LO`, `SRC_SID_HI` | MAAP adapter, `DA_GATE`'s owner: at its start, and again before each reopening, from the declaration owner's source port (#905) | its `DA_GATE` bit opens, and the declaration and the PROBE_TX response that carry the ID (Milan v1.2 5.5.4.1); both words while the gate is closed | `src_stream_id_o` (protocol-processor #202) |

ADP owns no value the split datapath consumes: its `available_index` reaches
only CSR status and the AEM face. F5's AECP owner serves that face: it reads
ENTITY's `available_index` from the ADP owner (`ctrl_app_aecp.c`), as it
answers GET_STREAM_INFO (the ruling). The value is the one the most recently
sent ENTITY_AVAILABLE carried, the ADPDU a controller compares it with (IEEE
1722.1-2021 Table 7-2; #665 issuecomment-6717765106, item 1). ADP's own
variable is one higher by then, as 6.2.2.15 increments it after each send.

The list is not kept by hand. The first version copied one from a review
comment, and it missed the started level and the Talker declarations (the
round-3 ruling on [#665 (6092086337)](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6092086337)).
[`publication_census.py`](../../sw/mailbox/publication_census.py) derives it
from `milan_datapath.sv` as an elaborator builds it, never from its text (the
round-6 assignment on
[#665 (6097292237)](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6097292237)),
in every shape the builder builds (the round-7 assignment on
[#665 (6100024293)](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6100024293)),
and it fails closed (the round-4 assignment on
[#665 (6094461419)](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6094461419)).

[`census_elab.py`](../../sw/mailbox/census_elab.py) elaborates the datapath
with the recipe of CI's Yosys gate, which
`syn/yosys/run.sh --emit milan_datapath` prints: its defines, its include
directories (a shape's header slot among them) and its sources. sv2v lowers
the SystemVerilog and Yosys elaborates the result, both at the versions
`rtl-fast.yml` pins (Yosys `v0.66`, sv2v `v0.0.12`); the census refuses any
other version of either, naming both pins and both versions it found.

It does so once per shape, and the shapes are every one the builder builds:

- the recipe's own: the module's default parameters, the define `SYNTHESIS`
  and the all-fabric header `configs/generated/endstation_arty_current`;
- one per `configs/*.yaml`, in name order: its generated header directory
  `configs/generated/<name>` and that directory's `gen/`, in place of the
  recipe's header slot, as `milan_soc.py --entity-gen-dir` puts both ahead of
  the tracked include directories; the integer parameters
  `endstation_builder.datapath_params()` states for it; and `SYNTHESIS`, the
  one define a build sees (`milan_soc.py` adds none, and Vivado's synthesis
  defines that one).

The parameters come from the builder alone. `test_builder.py` gate 23m runs
`milan_soc.py` on every configuration and requires the integer parameters it
hands `Instance("milan_datapath")` to be exactly what the builder states. The
three it leaves at their defaults are the ROM image paths, which only the
processor and gPTP wrappers read. Arm D of `scripts/check_entity_shape.py`
holds each generated header to what the builder generates. A configuration
added to `configs/` is elaborated with no edit to the census. At this head
the six shapes are these; every configuration also binds its 50 MHz datapath
clock and its processor memory window:

| Shape | Streams | Front end | Other bindings |
|---|---|---|---|
| the recipe's | 1 | I2S | the module's defaults |
| `endstation_arty_current` | 1 | I2S | none |
| `endstation_arty_4x4` | 4 | TDM8 master, I2S pair blended | 4-channel talkers |
| `endstation_arty_8ch` | 4 | TDM8 master, I2S pair blended | 8-channel talkers |
| `endstation_ax7101_1x1_tdm8` | 1 | TDM8 master, 8-slot render | 8-channel talkers, the loopback lane, I2S playback and its filter pruned, the gPTP latencies |
| `endstation_ax7101_8x8` | 8 | TDM32 master | 8-channel talkers, the latency taps, I2S playback, its filter and the datapath probes pruned, the gPTP latencies |

The hierarchy is kept. Every module but the datapath is read as a blackbox, so
the processor wrapper, the CSR block and every other instance stay cells whose
ports have directions. The modules that a verbatim move took out of the
datapath's text are the exception (`census_elab.MOVED`: today
`KL_ctr_change_arb`, `KL_counter_query`, `KL_stream_query`, `KL_map_query`,
`KL_map_records` and `KL_chan_maps`). Each is read with the datapath and
flattened into it after the proc passes, so a cone crosses a moved block as it
crossed the same text before the move. A net inside a moved block is named
`<instance>.<net>`, or `<instance>.<instance>.<net>` in a module that a moved
module holds, and a read that enters the block is keyed by the first instance input it reaches
(`u_<instance>.<port>`, such as
`u_stream_query.pp_cd_srp_tk_decl_state_w`). The census refuses a
listed module that sv2v did not write because nothing instantiates it. Each
elaboration records which listed modules its hierarchy holds before the
flatten; an instance in a generate branch the shape does not build, or inside
a blackbox, holds none. The full census, every shape in both placements as
`--check` runs it, refuses a listed module that none of its elaborations
holds. A module only one shape or one placement builds passes, since that
elaboration holds it, and a run of fewer shapes (a self-test arm builds the
recipe's) concludes nothing. After the flatten only the datapath and the
blackboxes may be left; the census refuses any other module. A move PR adds
its module to the list.
Removing a name, or listing a module that was a blackbox before the moves,
needs an architect's ruling, because either moves where the wire is. The
census describes the all-fabric build, so it reads a name inside that
placement's generate scopes (`g_af_*`) without the scope. The wrapper cell
stays `pp_shadow`, and two names that would meet are refused. The datapath is
read deferred and bound to the shape's parameters by
`hierarchy -check -chparam`, which refuses an unknown module or port. The
passes `proc` runs, in its order, turn every process into cells, with two
changes that keep a read under the name the source gave it:

- `insbuf` turns every connection into a buffer cell before `proc_prune`,
  before `proc_dff` and after the last pass, because those two passes
  otherwise rename a read to its net's driver;
- proc's closing `opt_expr` is not run, because it folds away a read that a
  constant of this shape masks (the CRF talker's C-TAG enable is one), and
  the census keeps every cell the elaborator produced.

Yosys writes the netlist as JSON: every cell with its type, its ports'
directions and the bits each port connects, and every net's name. With no
connection left, each bit has one name, and the census checks that.

The census reads only that netlist, so the way a read is written does not
matter. A procedural block with or without `begin`, an `if`, a `case`, a
compound assignment, an event control, a function or a task, a port
connected by name, by position, by `.name` or by `.*`, a macro from any file,
a struct member and an escaped name all elaborate to the cells they mean.
What the front end or the elaborator refuses, the census refuses:

- an `alias` and an `iff` event qualifier, which sv2v does not parse;
- a hierarchical reference, which the datapath's `default_nettype none`
  makes an undeclared name;
- an undefined module, port or macro, and an include the front end cannot
  find.

One form is refused before elaboration. sv2v reads `//` or `/*` inside an
escaped name as a comment and can drop a read without an error, so no file
the front end can read may hold an escaped name containing either.

The population is the set of nets the processor wrapper cell's class-D
output ports drive. The census lists the class-D outputs of `KL_pp_shadow`
(`hdl/milan/KL_pp_shadow.sv`), and the elaborated wrapper must have each of
them. It reads no comment of the port list. The started
level, `aecp_strm_started_o`, joins them by the round-3 ruling. The datapath
must hold one `KL_pp_shadow` cell, named `pp_shadow`, and each of these
fails:

- a class-D port left unconnected or omitted;
- a class-D port that drives part of a net, or more than one net;
- two class-D ports that drive one net;
- a second driver of a population net: an `assign`, a declaration's
  initialiser or another cell's output;
- a listed output that the wrapper no longer has, and any port of the
  wrapper that no class of `census_ports.py` names.

No bit of the datapath may have two drivers at all.

A read is where a population net's value first lands in a named net. From
the net's bits the census follows every cell they enter (the buffer of an
assignment, an operator, a multiplexer, a flop, a latch) to the bits that
cell drives, until it reaches a net with a name from the source. That net is
the read's consumer. When an instance's input comes first, the consumer is
that `instance.port`.

A read's cone decides its kind. The cone is everything the consumer's bits
reach, through every cell and every named net. A cell leads from each of its
input bits to all of its output bits, so no cell's function is trusted to
drop a dependency, and a memory's write leads to its reads. Only two
terminals end a cone, each named by cell and port, never by a port's name:

- an input of the CSR cell `csr` that the census's `CSR_READBACK` lists,
  read back as status;
- an input of the wrapper cell `pp_shadow` that its `PROCESSOR_FACE` lists,
  the wrapper's GET_STREAM_INFO and GET_AVB_INFO answer face.

Every other input of every cell, those two included, every datapath output,
and a cell with no output (a print or an assertion) are the wire. Each read
must then be one of three kinds:

- read on the wire, and carried by the block field the census names, which
  the contract must define;
- read back as CSR status only: its cone reaches the read-back face and
  nothing else;
- the wrapper's own GET_STREAM_INFO and GET_AVB_INFO answers: its cone
  reaches the answer face and nothing else. These need no publication (the
  ruling, decision 2). F5's AECP owner answers both from firmware state. A
  STREAM_INPUT's bound, stream_id, destination MAC, VLAN, started and
  registration fields come from the ACMP view (`ctrl_app_aecp.c`). The rest
  come through the platform's `stream` and `avb` ports (`aecp.h`): a
  STREAM_OUTPUT's fields, MSRP latency and failure, and the Domain's
  priority and VLAN. None reads the block.

In any shape, a read the census does not map fails, and so does a row no
read matches, a field read whose cone reaches no wire, a status or
answer-face read whose cone reaches the wire, and a status read whose cone
reaches the wrapper. Across the shapes, a population, an unread net, a read
or a read's classes of cone end (the wire, CSR read-back, the answer face)
that is not the same in every shape fails. Which CSR input or which
instance's input a cone ends at is not compared: from four streams up, the
AAF stream gate also reaches the CSR read-back input `i_tlk_lobs_v`, which no
one-stream shape builds. At this head every shape has the same 26 population
nets and the same 40 reads, and four nets are unread. Of the 40 reads, 11 are
on the wire and map to the block, 14 are CSR status, and 15 are the answer
face.

[`census_rules.py`](../../sw/mailbox/census_rules.py) names every rule above,
the shapes', the tools' and the moved modules' included. It adds
those of the port census ([below](#every-port-one-class)) and of the split census
([The split's control face](#the-splits-control-face)). The census
enforces each only where it tests that name.

The census's self-test
([`census_selftest.py`](../../sw/mailbox/census_selftest.py)) elaborates a
planted copy for each of 128 defects, runs two more against tool stand-ins
that print another version, plants two in its table, and requires each
refused by its own words: a cone plant by its read's row and the port it
reaches, a refused form by the tool's words. A plant whose branch
only another shape builds is elaborated in the first shape that binds what it
needs: R583-5's reads under `N_STREAMS > 1`, in a loop with no iteration at
one stream and under `LOOPBACK_P != 0`, R582-5's arm B and its arm E (a
status consumer added to the stream gate of streams 1 and up), a read under
a constant of a multi-stream shape's header, and a field read that reaches
CSR read-back in the multi-stream shapes alone. The plants include every
probe review rounds 2 to 5 found escaping, each beside its plain-assign
control:

- a class-D output wired under another name;
- a case item label, ports by position and by `.name`, a function's return
  and an event control;
- an input port named like an output;
- a procedural block with no outer `begin`, an event control nesting
  parentheses, an `iff` qualifier, a compound assignment and an `alias`;
- a macro defined in an included file, escaped names, and a declaration's
  initialiser as a second driver.

A wildcard `.*` connection, a memory, a print and the CSR or wrapper ports
outside their faces are planted too, and so is one defect for each rule no
probe reached: a status read on a new datapath output, a status read into the
answer face's change strobe, a field read whose wire is cut, a second driver
of a net outside the population, two class-D ports on one net, the wrapper's
or the CSR block's cell renamed, a class-D output named twice in the port
list, the started port renamed, and an sv2v or a Yosys off its pin. Four
plants hold the moved modules to their rule: a status read fed into each of
the two and followed through it to the wrapper, a listed module nothing
instantiates, and one kept out of the flatten. Four more follow class-D bits
through the third, `KL_stream_query`, to the wire: an input bit printed
inside it, input bits into another module's input inside it, and its answer
driven to a datapath output and into another module's input. Five more feed a
status read into the fourth, `KL_map_query`, which reads no class-D net of its
own: followed through it to the wrapper, printed inside it, into another
module's input inside it, and in its answer to a datapath output and into
another module's input. Five of the same kind do so in the fifth,
`KL_map_records`, through its roll-back input, and three in the sixth,
`KL_chan_maps`. Two more, run as the full census, hold the held-module rule: a
listed module whose only instance sits in a generate branch no shape builds,
and one whose only instance sits inside the processor wrapper (a blackbox). Four controls put the
arbiter's only instance under `N_STREAMS > 1` (the multi-stream shapes build
it) or under `CTRL_SPLIT_P != 0` (only the split placement does), each run at
the recipe alone and as the full census; none may give a finding.

Each arm names the rule whose removal must let it through. The self-test then
removes each rule in turn, judges that rule's arms again, and fails unless
every one is accepted, that is, unless the arm's own words are gone. Another
finding may remain: with the moved modules read as blackboxes again, the two
cone plants fed into a moved module still reach the wire, but at that
module's input, not at the wrapper port their lines name. It fails too on a
rule no arm names, and on a name `census_rules.py` and the census's code do
not both hold, so a rule added without a plant fails CI. The census runs in
`rtl-fast`'s own `publication-census` job, with as many workers as the job's
memory holds and never more than its CPUs (#744), with the same Yosys cache
and sv2v release as `yosys-elaboration`, and by `make census` in the mailbox
bench.

The idle slope's one read is status, for LWSRP_SLOPE: no shaper consumes it,
and the block carries it as ruled. This census covers the class-D face and the
started level. The wrapper's other faces the datapath reads (its AECP
settings, its counter, stream-information and audio-map requests, and their
change strobes) are decided port by port in
[The processor's other faces](#the-processors-other-faces): contract 2.3
carries them, and F5's owner reaches them through
[`aecp_face.c`](../../sw/firmware/ctrl/aecp/aecp_face.c).

Interface i's block starts at `0x800 + 0x200 * i`: the five interface
registers, then sink k's entry at `+0x100 + 0x10 * k`. Every register resets
to 0. A hole, the fourth word of an entry and the block of an interface the
build does not have read 0 and take no write; a partial strobe is refused and
counted in `BUS_ERR` like any other. The stream_id is two words, so the
driver (`mbx_pub_sink`) writes `BINDING` with `SID_VALID` clear, then
`SID_LO` and `SID_HI`, then `BINDING` with it set, and the datapath takes
`pub_o`'s `sid` only while its `sid_valid` is set: a half-written stream_id
never reaches it. A move of the bound or started level alone, with the
stream_id unchanged, is one write of `BINDING` that keeps `SID_VALID`
(`mbx_pub_sink_binding`): a START_STREAMING or STOP_STREAMING never takes a
settled stream off the datapath. Gating each bit in the block instead would cost 1,024 AND
gates once a consumer reads the port; the valid bit costs one wire a sink.

Three choices are the firmware's, and the placement switch's comparison sees
them:

- The stream_id is the stream the sink listens to: from the PROBE_TX_RESPONSE
  that settles it until SRP stops (5.5.3.5.18 step 4 to 5.5.3.5.36 step 1,
  and an unbind, a re-bind or a withdrawal), as the core's GET_RX_STATE
  reports it. The processor holds the last settled stream_id until the unbind.
- `LICENCE` is the firmware's licence, which already requires the admission
  ([SRP](../../sw/firmware/ctrl/srp/README.md)); `SR_DOMAIN.ADOPTED` follows
  the processor's F10.2 rule: set by the first received Domain that differs
  from the declared one, cleared by a link restart.
- `TALKER_DECL` is the firmware's declarations. The SRP adapter declares a
  source only while its DA gate is open (#895; Milan v1.2 4.3.3.1, 5.3.7.4:
  `srp_mbx_gate`, fed by the composition from the MAAP adapter's gate), and
  withdraws it, its bit cleared before the Leave is sent, when the gate closes,
  as the processor does (`KL_srp_talker_fsm.sv`, the record capture). A Leave
  lwSRP refuses (its participant holding an MRPDU the ring refused) keeps the
  bit set and the withdrawal owed until lwSRP takes it. A
  changed destination reaches the wire within two nominal longest LeaveAll
  periods, 1.5 LeaveAllTime each, of the Leave's request, its JoinTime, THE
  TRANSMIT's MRPDU and `T_egress` counted inside them (IEEE 802.1Q-2018 35.2.2.8, 10.7.4.3;
  #951, #956); Milan v1.2 Table 4.3's further tolerance, a leavealltimer up to
  15.5 s, is not covered. The CRF talker's C-TAG reads this level. Its
  frames leave under the licence, which needs a declaration in both
  placements; with policing off (the AAF bypass or lwSRP disabled) both
  placements tag them only while the gate is open.

Every publication is counted in its path's bound. ACMP: a BIND_RX or an
UNBIND_RX writes `BINDING` once, its started level included (77 and 50), a
settling PROBE_TX_RESPONSE writes the stream's four words (32), and a
TMR_NO_TK writes `BINDING` once (14 when it also makes the run's first
TMR_DELAY draw); a START_STREAMING or STOP_STREAMING writes `BINDING` once,
in F5's bridge, and the composed path commits its response within F5's 10 ms
service target (at most 50 accesses, 1,005,100 ns with F5's allowance), inside
the approved 20 ms bound.
MAAP: an allocation report writes `DA_GATE` once. Its action costs up to
65 accesses, including the dispatch path's freshness queries. SRP: a reset writes
`LICENCE` and `TALKER_DECL` before
it destroys the participants, then, in the next pass's poll, `SR_DOMAIN`, `IDLE_SLOPE` and
`TALKER_DECL` as it declares again (five; an event is 3), an adoption writes
`SR_DOMAIN`, `IDLE_SLOPE` and `TALKER_DECL`, and each licence change
`LICENCE` (`SRP_MBX_PUB_POLL_MAX`, 40 per interface). THE TRANSMIT's call
writes an interface's `IDLE_SLOPE` and `TALKER_DECL` at most twice (the
interface it builds has its declarations before the build and after it),
`SR_DOMAIN` once for an adoption and `LICENCE` once for each licence a
withdrawal closes: at most 5 + 16, within the same terms (`srp_bounds.h`;
`srp_talker.cpp` counts one call's). Each figure is measured on the host model.

## The processor's other faces

The split placement removes the whole `KL_pp_shadow` (the ruling on
[#665 (6088423771)](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6088423771),
decision 1), so every face the datapath reads goes with it, not only the
class-D outputs the publication block carries. The assignment on
[#665 (6409739310)](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6409739310),
with the ruling
[6410169666](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6410169666),
decides each of them port by port and adds what the mailbox must carry as
contract 2.3, an additive minor: no register, field or ring of 2.2 moves.

### Every port, one class

[`census_ports.py`](../../sw/mailbox/census_ports.py) names each port of the
`pp_shadow` cell, inputs and outputs, under exactly one class, and the
publication census judges the table on the netlist of each of the six
shapes. It refuses a port of the cell that the table does not name:

| Class | What it means | Its carrier, which must exist |
|---|---|---|
| C | class-D, already in contract 2.2's [publication block](#the-publication-block) or 2.4's source entries | exactly the class-D census's population |
| F | a setting or status level the firmware writes | a `REGISTER.FIELD` of the face block |
| R | a request and answer window that keeps the datapath's answer logic unchanged | the window's `REGISTER.FIELD` |
| E | an event record | its event type, or `EVENT.Wn.FIELD` |
| M | a frame or event path the placement switch connects | the `KL_mbx` port it reaches |
| G | gone with the wrapper, tied to its reset value | its ruled reason |

An F, R or E carrier must be as wide as its port, per source or per sink where
the row says so, for no more streams than the contract carries. An M carrier
that is a field of a struct port, such as `evt_i.gm_id`, must be as wide too.
Only the rows of the frame path carry a plain port of `KL_mbx`, one of its
frame ports. The switch changes the width on the way, so only their names are
checked. The census reads `KL_mbx`'s
declarations, not its body: it does not show that `KL_mbx` uses a field it
declares. The mailbox's bench checks that. A G output must reach nothing that
stays. Its cone is followed through every cell and named net, as the class-D
census follows a read, and only three terminals end it, each named by cell and
port:

- the processor-status inputs of the CSR cell `csr` that `G_CSR` lists (the
  host window's and saved-state window's read-back, the frame counters),
  which the split reads back as defined values;
- the twenty memory-master outputs `G_MEMORY` lists one by one, the SoC's
  main-memory bridge;
- an input of `pp_maap_shim`, accepted only while each of that cell's own
  outputs reaches inputs of `pp_shadow` alone.

Every other end is the wire, and a G output that reaches it fails, except at
the two exclusions below. At this head, in every shape, the G cones end at 7
distinct CSR inputs, all 20 memory outputs, 4 shim inputs and the REBOOT
terminal, and never on the wire.

The ruling's item 1 settles the #637 map record face. `mrec_*`,
`amap_unflushed_i` and `amap_alarm_i` are G: in the split the firmware's AECP
owner applies the restore (#637, comment 6009661573), so the map writer and
restore, block `amr_fsm` of `KL_map_records`, goes with the wrapper. A G cone
therefore stops at the 25 `u_chan_maps.u_map_records.amr_*` nets
`REMOVED_WITH_WRAPPER` names and at the locals sv2v makes inside that block.
Each named net must be reached by a G cone of the shape, and each must be a
net of the map writer. The split elaboration needs no such exclusion: its
census ([The split's control face](#the-splits-control-face)) refuses any of
these nets that is not a constant there, and the split builds no
`KL_map_records`.

The ruling
[6554243203](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6554243203)
settles the AECP REBOOT request, `reboot_req_o` (#787). It drives
`KL_reboot_ctrl`, which stays in the datapath and runs the drain, the egress
wait, the PHY hold and the configuration reload. In the split the firmware's
AECP owner takes REBOOT. Its request reaches `KL_reboot_ctrl` from the
platform's reset port, a CSR of the split SoC (#871), not through the
mailbox. So `reboot_req_o` stays G, and its cone in the all-fabric datapath
stops at the one cell input `REBOOT_TERMINAL` names,
`reboot_ctrl.reboot_req_i`, and at no other input of that cell. A second
consumer of the same net is still the wire. In the split census
`pp_reboot_req_w` is driven by the datapath input `i_reboot_req` alone, never
a constant (`G_CARRIED` in
[`census_split.py`](../../sw/mailbox/census_split.py)), so it needs no
exclusion either.

The census's rules for ports (`port-*`, `g-*` in
[`census_rules.py`](../../sw/mailbox/census_rules.py)) each carry plants in
[`census_plants.py`](../../sw/mailbox/census_plants.py). Some
edit the table: a port no class names, a port two classes name, a row for a
port the wrapper lacks, a class-C row the class-D census does not hold, an F
and an M carrier that does not exist, an M carrier that names a struct port
whole or a field it lacks, an F carrier narrower than its port, an M carrier
wider than its port and a per-sink carrier counted once. One more edit writes
the same wrong M carrier into this table and the split's, so that the two agree;
each census must still refuse it. Others edit the map writer's exclusion:
emptied, so the map writer's cones reach the wire, and naming a net no G cone
reaches or a net outside the map writer. The rest edit the elaborated netlist
itself: a G output read by another module's input; the nets of a CSR
terminal, a memory-master terminal, a map-record output and the REBOOT
request each also read past it; a MAAP shim output read past `pp_shadow`; a
G output on a CSR input outside `G_CSR`; and one driven onto a datapath
output outside `G_MEMORY`. The ruling asks for the new arms on existing
netlists: each rides on an arm that already elaborates the tracked sources
at the recipe's shape, so they add no elaboration, and the rule-removal
check judges each of them again with its rule removed.

### The face block

Interface i's face block starts at `0x6000 + 0x400 * i`
([reference](../reference/MAILBOX_CONTRACT.md#interface-face-registers)):
the settings, `F_COMMIT` and `F_STATUS`, then four windows, then source s's
entry at `+0x100 + 0x10 * s` and sink k's at `+0x200 + 0x10 * k`. Every
register resets to 0. A hole, an entry past the build's and an interface the
build lacks read 0 and take no write, and a partial strobe is refused and
counted in `BUS_ERR`, as in the publication block.

Every value enters or leaves `KL_mbx` with its qualifier, so `KL_mbx_cdc` can
carry each across the datapath's clock with the approved handshake
primitives, never a raw multi-bit level. `KL_mbx` drives the settings and the
requests, and receives the answers and the events. `F_CTRL.READY` leaves on a
port of its own, `fw_ctrl_ready_o`: it is no field of `face_o`, and it does not
cross, because the datapath does not read it.

- **F, the settings.** The firmware writes the `F_*` registers, then
  `F_COMMIT.GO`. `fw_send_o` rises and every setting holds in its field of
  `face_o` until the datapath's acknowledgement `fw_ack_p_i`, which the contract
  bounds at 64 cycles. While `F_STATUS.BUSY` is set, a write that would move
  a held setting, and a second commit, is refused and counted in `BUS_ERR`.
  One commit per interface carries every setting of that interface (the
  ruling accepts this interpretation).
- **R, the windows.** `CTR` (GET_COUNTERS), `AMAP` (GET_AUDIO_MAP), `EDIT`
  (ADD_ and REMOVE_AUDIO_MAPPINGS) and `GSI` (GET_STREAM_INFO, GET_AVB_INFO,
  GET_AS_PATH and SET_STREAM_FORMAT's verdict). A window's `CMD.GO` opens
  the request: `req` rises in `<w>_req_o[i]`, with a new 4-bit tag in `tag`
  and the request registers held in `q`. The answer comes in `<w>_ans_i[i]`:
  the pulse `ans_p` with `tag` and `data`. Under the request's tag it closes
  the request as `DONE`; under another tag, or with no request open, it is
  discarded. Unanswered after the window's
  `wait_cycles` (64 each), the request closes as `TIMEOUT`. A request write
  or a second `GO` while it is open is refused and counted.
- **E, the events.** `COUNTERS_CHANGED` (type 5) carries the descriptor
  whose counters moved. Each interface keeps a pending bit per descriptor of
  the four families `counters_changed` names (16 `STREAM_INPUT`, 16
  `STREAM_OUTPUT`, the `AVB_INTERFACE`, the `CLOCK_DOMAIN`) and one `ALL` bit
  for any other. A descriptor posts once per 1,000 ms holdoff epoch: a change
  inside the epoch it already posted in waits for the next, coalesced. This
  is the fabric half of Milan v1.2 Table 5.22's rate limit; the core keeps its
  own. `AVB_INFO_CHANGED` (6), `AS_PATH_CHANGED` (7) and `AMAP_LIVE_WRITE`
  (8) each coalesce into one record with a saturating `COUNT`, as the tick
  does.

The `--ctrl-mailbox` SoC leaves the face ports that `KL_mbx` drives unread, and
holds its inputs, the acknowledgement, the answers and the events, idle
(`ctrl_mailbox_face_ports` in [`milan_soc.py`](../../sw/litex/milan_soc.py)).
The placement switch connects them; the all-fabric build carries no mailbox and
is unchanged.

### The firmware's writer

[`aecp_face.c`](../../sw/firmware/ctrl/aecp/aecp_face.c) is the AECP owner's
platform face on contract 2.3: the `changed`, `applied`, `format`, `counters`,
`stream`, `avb` and `path` ports of `aecp.h`. `random` stays the platform's.

Each value is written and committed inside the port, which awaits the
acknowledgement for at most `MBX_FACE_ACK_CYCLES`. A response or notification
in the last column, which promises the value, leaves only once every
interface has acknowledged its commit
([the split's architecture](../ARCHITECTURE_HW_SW_SPLIT.md), section 1;
IEEE 1722.1-2021 7.5.2; Milan v1.2 5.4.5.2).

| Value | Written | Acknowledged before |
|---|---|---|
| `F_CTRL.READY`, with every setting and every stream entry, on every interface | `aecp_face_open`, once the saved state is applied | AECP opens (Milan v1.2 5.6.1): `ctrl_app_open_aecp` opens nothing until it is |
| `F_ENTITY`, `F_CLOCK`, `F_AECP.LOCK_HELD` | the core's `changed` port | the response that promises it |
| `F_AECP.LOCK_HELD` at a lock's expiry | the core's `AECP_CHANGE_LOCK` | the unsolicited notification of the release |
| a stream's format, and an output's presentation time offset, with their valid bits | its descriptor's `changed`, on the interface its `avb_interface_index` names | the SET_STREAM_FORMAT or SET_STREAM_INFO response |
| every setting and every entry of the new configuration | `changed` of the configuration | the SET_CONFIGURATION response |
| `F_RESTORE`, `F_NVM`, `F_AECP.DYN_DIRTY` | `ctrl_app_aecp.c` from the saved-state store's status | AECP opens, and again on every change (the ruling accepts this interpretation); no response promises them |

**Acknowledged state is the only truth a controller sees.** A commit the
datapath does not acknowledge within its bound is counted late and leaves its
interface owed. The core asks the platform's `applied` port, which is false
while an interface holds a commit or owes a publication:

- **After a change of face state.** LOCK_ENTITY, SET_CONFIGURATION,
  SET_STREAM_FORMAT, SET_STREAM_INFO, SET_CLOCK_SOURCE and SET_CONTROL
  (`AECP_WAITS` in `aecp.h`) carry their change in a commit. When `applied` is
  false after one of them, the command waits. The core undoes the change from
  the values it recorded as the command overwrote them, and keeps the SUCCESS
  response. It answers IN_PROGRESS at once, within the service bound,
  carrying the values in force, as the command's refusals report them. While
  it waits, every getter, READ_DESCRIPTOR and notification reports those
  values, and nothing is written to the face: a publication that falls due is
  owed instead. The core's own work (Table 5.22 notifications, availability
  probes, a lock's expiry) follows the wait.
- **The datapath takes it.** Once every interface acknowledges within
  `AECP_WAIT_MS` (100 ms) of the command, the change is done again. The
  SUCCESS response leaves, then its notification. The change is handed to the
  face and the saved-state store again, and the datapath already holds it.
- **It does not.** At `AECP_WAIT_MS` the change stays undone, the face is
  given the values in force, and the command answers ENTITY_MISBEHAVING with
  those values, notifying no one. This is the status the core already gives a
  datapath that does not answer in its bound: an unanswered observation, or a
  START_STREAMING whose apply did not complete.
- **Every other change, while one waits or while any interface is held or
  owed,** is refused by the lock check before it changes anything. It answers
  ENTITY_MISBEHAVING, carrying what that command's lock refusal reports: its
  current fields, and for LOCK_ENTITY the current `locked_id`. Another
  controller's lock in force still answers ENTITY_LOCKED. The MVU
  SET_SYSTEM_UNIQUE_ID is refused the same way, ENTITY_MISBEHAVING with the
  `system_unique_id` in force (Milan v1.2 5.4.4.2); under another
  controller's lock it keeps NOT_IMPLEMENTED. Reads and registrations are
  answered as before, so service stays bounded.
- **At a lock's expiry.** The lock is still released at 60 s (Milan v1.2
  5.4.2.2), or, if a change is waiting then, when that wait ends, at most
  `AECP_WAIT_MS` later, and LOCK_HELD falls in a commit. Until that commit is
  acknowledged, however late, the lock holds, by its owner, for every
  response and read: ENTITY_AVAILABLE, LOCK_ENTITY's `locked_id`, the lock
  the ACMP owner reads and every refusal report it, so another controller is
  refused ENTITY_LOCKED. Its LOCK_ENTITY notification (Table 5.22) is kept
  until then and is sent then, and from then on the lock is released for
  every reader. No change is taken before it leaves.

The final response follows the IN_PROGRESS within the 120 ms cadence of IEEE
1722.1-2021 9.3.2.6, so no second IN_PROGRESS is owed, and it follows the
command within that clause's 240 ms ([FR_NFR.md](../reference/FR_NFR.md), the
AECP rows). Both bounds hold with the service bound added, and a test
measures them in milliseconds, not from `AECP_WAIT_MS`. The final response
leaves on the interface the command came in on. No getter waits, so
GET_DYNAMIC_INFO, which carries only getters, never answers IN_PROGRESS (IEEE
1722.1-2021 7.4.76).

**The undone value after a failed change** is the one window this model
leaves open. A commit, once written, stays in the block until the datapath
takes it, and `cdc_handshake` holds its value until the acknowledgement.
Firmware cannot withdraw it. After a command that failed, the datapath takes
the undone value with its late acknowledgement. The application's poll then
publishes the block whole again, with the values in force, as soon as `BUSY`
clears. So the datapath ends at the values in force, where the controllers
were told, but holds the undone value from that late acknowledgement until
the republished block is taken. The datapath's end state is the review's
outcome (a), "what the datapath finally takes" (PR #795, 6421229873). The
ruling of 2026-10-26 (#665, 6425357821) accepts this window for the faces'
lane. Closing it needs the datapath side, so it belongs to the placement
switch (#665), which wires that side.

The application's poll publishes each owed interface whole again once `BUSY`
clears, keeping the loop awake meanwhile. From then on `applied` is true and
changes are taken again. A datapath that never acknowledges keeps every change
refused, and keeps AECP closed if it held the initial publication. The core's
reads, registrations and notifications of other state continue.

Every window read is bounded too (`mbx_win_read`): a request that finds no answer within the window's wait
fails its port, and the core answers as for an unavailable observation.
GET_COUNTERS reads 33 quadlets through `CTR`, GET_STREAM_INFO six words and
GET_AVB_INFO three through `GSI`, and SET_STREAM_FORMAT one verdict, whose
low byte must be exactly 3 from the open on, as the processor's argument check
reads it: bit 0 supported, bit 1 every channel the datapath's map store
references still in the format. Before the open, while the saved state is
applied, bit 0 alone decides. The store then still holds its reset set, which
bit 1 reads, and the restored maps are checked against the restored formats
instead (`aecp_restore_settle`). Otherwise an input narrowed under a reset set
that maps its channels would be refused at every boot, and its saved format
lost ([REQUIREMENTS.md](../../REQUIREMENTS.md), the persisted inventory; Milan v1.2 5.3.8.1).
GET_AS_PATH reads kind 2 through `GSI`: the count at selector 0, then each
path_sequence ClockIdentity at selector 8 by its ordinal, the processor's
word table. The datapath answers the entries from the path it held at the
count's read, so a response carries one sequence, and AS_PATH_CHANGED marks
the next. A count past `AECP_PATH_ITEMS` fails the port, as an unanswered
read does: the response could not carry the whole pathSequence (IEEE
1722.1-2021 7.4.41.2; #897).

These choices are the firmware's, and the placement switch's comparison sees
them:

- `F_RESTORE.RS_CAUSE` and `F_RESTORE.CAUSE` are written 0: the store's
  terminal codes are not the processor's cause codes.
- `F_NVM`'s flags keep the meaning
  [SAVED_STATE_FASTCONNECT.md](SAVED_STATE_FASTCONNECT.md#91-the-bits) gives
  them, but for the differences its section 9.2 lists, composed from the store's
  status, and `VERDICT` is the store's last verdict.
- `F_NVM.OWED` (contract 2.5, #1210) is not one of the store's status bits: it
  says that the store has a write or a retry to come, or that the flash is
  busy. `KL_mbx_cdc` carries it to `KL_reboot_ctrl`, whose PHY hold waits for
  it ([REBOOT_RESET.md, section 4](REBOOT_RESET.md#4-a-journal-write-in-progress)).
- A restore that ends CLOSED publishes its status with `READY` 0: `DONE` 0,
  `FAIL` 1 and `CLOSED` 1. AECP stays held until reset.
- A STREAM_OUTPUT streams while the SRP owner holds its licence
  (`LICENCE.ACTIVE`; Milan v1.2 5.3.7.3).
- `AMAP_LIVE_WRITE` is counted, not acted on: the core owns the maps.
- The core holds the audio maps and applies each accepted ADD or
  REMOVE_AUDIO_MAPPINGS to the datapath's store through interface 0's `EDIT`
  window before its own map moves, the release processor's transaction (begin,
  validate each record, begin the commit, commit each, finish, or abort); a
  refusal there is the command's answer and changes nothing (#923). The
  restored maps reach the store the same way when AECP opens, after the
  publication that carries the restore's terminal. A map change also sets
  `DYN_DIRTY`.

## The placement switch

One datapath parameter and one config key select the placement (#665).
Both placements build from one tree, one recipe and one config file.

| Placement | `control.placement` | `CTRL_SPLIT_P` | The SoC |
|---|---|---|---|
| all-fabric | absent or `all-fabric` | 0, not emitted | no mailbox |
| split, the AX7101 configs' since the flip (#665 S13) | `split` | 1 | `--ctrl-mailbox --ctrl-firmware` |

The builder emits the split's flags and states `CTRL_SPLIT_P` in
`datapath_params()`. Builder gate 23m holds the SoC's binding to that
statement; gate 23n holds the two placements to differ in that key alone.

### The split datapath

With `CTRL_SPLIT_P = 1` the datapath builds no `KL_pp_shadow`, no `KL_maap`,
no `KL_pp_maap_shim` and no map writer (#665): the processor's engines are
not placed one at a time, so the split removes the whole wrapper with the
parent MAAP once the firmware owns AECP.
Each face the wrapper served is read from a `ctl` port, by its class in
[Every port, one class](#every-port-one-class):

- **C**: the publication block. A sink's stream_id is taken only while its
  `SID_VALID` is set. The class-D values the block does not carry are status
  or answer-face reads only, so they rest at 0.
- **F**: the settings of the last commit the datapath took.
- **R**: the four windows, each speaking the processor's request protocol
  to the datapath's answer logic, which is unchanged.
- **E**: the counter-change arbiter's descriptor and the three face events.
- **M**: the control frames, the effective link and the GM identity.
- **G**: tied to its reset value. The memory masters idle. The host window
  answers every access at once, refused, so the CSR never stays busy.

`KL_ctrl_split` carries the frames. Its tap keeps the wrapper's 4,096-byte
frame FIFO and its one-byte-a-cycle drain. It passes only the subtypes and
EtherTypes the mailbox has a channel for. It counts each control frame the
full FIFO loses in `PP_DIAG[15:8]`, saturating at 255. The count is read from
the FIFO's own overflow indication, since a FIFO that drops when full never
lowers its ready.

The map writer goes because the firmware's AECP owner holds the maps
(#665) and applies them through the `EDIT` window (#923). Its registers rest
at reset, but the restore's hold, which is 0.

### The split's control face

[`census_split.py`](../../sw/mailbox/census_split.py) is the publication
census's second population (ruling 6715535566 item 2). `--check` elaborates
each of the six shapes again with `CTRL_SPLIT_P = 1`. Its population is every
`i_ctl_*` and `o_ctl_*` port of that datapath, a struct port counted field by
field (`i_ctl_face.identify`), 91 in every shape:

| Class | Ports and fields | Carrier |
|---|---:|---|
| C | 12 | a publication field |
| F | 27 | a face setting or status, each flag of `F_RESTORE` and `F_NVM` alone |
| R | 34 | a window's request or answer |
| E | 6 | a face event |
| M | 12 | a `KL_mbx` port |

Each row names the wrapper ports of [Every port, one class](#every-port-one-class)
it stands for. The same shape's all-fabric netlist is the reference: its
`pp_shadow` cell names the nets each wrapper port drove or read. The split
netlist must reach those nets from the rows that stand for them.

- **The placement.** No `KL_pp_shadow`, `KL_maap` or `KL_pp_maap_shim`, one
  `KL_ctrl_split`, and each of the map writer's excluded nets absent or a
  constant.
- **The table.** Every ctl port in one class, as wide as its carrier. For an
  M row this holds when the carrier is a field of a struct port. Every
  publication field, face field and face event is a row's carrier, or ruled
  in `NOT_PORTS`: `F_CTRL.READY`, the commit handshake, and each window's
  own `BUSY`, `TIMEOUT` and `TAG`.
- **The nets.** A wrapper output's net is driven by exactly the rows
  standing for it, bit for bit where one row alone drives it. A ctl output
  is driven by the net its wrapper input read.
- **The ties.** Each G output's net and each class-D value the block does
  not carry is a constant. The one ruled exception is the host window's
  acknowledgement, which follows its request.
- **The frames.** `KL_ctrl_split` carries the wrapper's frame ports and
  frame counters net for net.
- **The reads.** Each field read of the class-D census holds in the split
  and reaches the wire.
- **Consumed.** Every bit of an input row, for the shape's own sources and
  sinks, reaches a cone end. No bit of a later entry is read.

Four rows are read in neither placement. Their wrapper outputs drive nets no
datapath block reads, and the census proves that in the all-fabric netlist
too (`UNREAD_BOTH`):

- `F_ENTITY.CUR_CONFIG` (`i_ctl_face.cur_config`);
- `F_ENTITY.IDENTIFY` (`i_ctl_face.identify`);
- `F_AECP.DYN_DIRTY` (`i_ctl_face.dyn_dirty`);
- `EDIT_VALUE` (`i_ctl_edit_req.q.value`).

So the split loses no consumer. They stay on the datapath face as
firmware-written state (#665 issuecomment-6716584453, item 2): dropping one is
a contract change, which waits for the flip (S13). The plan's "every contract
2.3 field consumed" therefore reads "consumed, or proven unread in both
placements". The census keeps proving `UNREAD_BOTH` for each, and each has
its ledger row:

| Field | Port | Ledger row: why no datapath block reads it |
|---|---|---|
| `F_ENTITY.CUR_CONFIG` | `i_ctl_face.cur_config` | The entity has one configuration, and no datapath block selects by it; the firmware's AECP owner answers for it. |
| `F_ENTITY.IDENTIFY` | `i_ctl_face.identify` | The IDENTIFY indication drives no datapath logic in either placement; it is graded at the bench (S12). |
| `F_AECP.DYN_DIRTY` | `i_ctl_face.dyn_dirty` | The saved state's dirty mark is the firmware store's; no datapath block reads it in either placement. |
| `EDIT_VALUE` | `i_ctl_edit_req.q.value` | The map editor's answer does not depend on it in either placement. |

Its 14 rules are the `split-*` entries of
[`census_rules.py`](../../sw/mailbox/census_rules.py).
Each has an arm in [`census_plants.py`](../../sw/mailbox/census_plants.py).
The arms below plant a copy of the datapath, elaborated in both placements.

- The processor, the MAAP engine and the map writer left in the split.
- A class-D consumer on a G tie-off, and one that reads the port around its
  net.
- A stream_id without `SID_VALID`, twice: its net, and `SID_VALID` unread.
- Half a field dropped, and a setting from another setting's port.
- Two bits of a packed setting swapped, and an answer from another window.
- A face notification never raised.
- The REBOOT request from another port, and tied off; a value the block does
  not carry driven.
- The frame block on another net, a later entry read, and a port no row
  names.

The others edit the table and ride on a positive control of the tracked
sources in both placements.

### The crossing

`KL_mbx_cdc` crosses everything but the frames between the mailbox's clock
and the datapath's. It uses only `cdc_handshake` and `cdc_pulse`, and the
CDC census draws each instance.

Fields that cross together are one struct type of `KL_mbx_pkg`: `mbx_pub_t`
for the publication block, `mbx_face_t` for the settings, and a question type
for each window. The generator writes the types. A field's width and comment
come from the contract. Its name in the type and its place in the transfer
stand in `TYPES` of [`mailbox_types.py`](../../sw/mailbox/mailbox_types.py).

[Adding a value to the control face](#adding-a-value-to-the-control-face)
names every place a new value touches.

The SoC builder joins the two sides by the types: `ctrl_crossing.py` in
`sw/litex` reads the ports from the modules' headers. Each struct port has
exactly one partner, of the same type and the other direction. A port with
none or two stops the build. A port is found by its type, whatever its name.
An array where one value is wanted stops the build too. The clocks, the
handshake of a commit and the two byte streams are joined by name, so each of
their ports must be plain, of the right direction and width.

The generator refuses a question whose fields are not exactly those of
its window's `request` list in the contract. `KL_mbx` protects an open
question by that list, so a field outside it could change while it is asked.
A register too many in the list is refused as well: its fields would then
not be protected with the settings.
The two halves of a pair must be joined in one member, high word first.
A question's member is named after the field it carries.
Before it writes, the generator compares the request and answer types of both
sides with `WINDOW_PROTOCOL` in the same file: the members, their numbers of
bits, and a range of the form `[N:0]`. `--crosscheck` then reads the written
ranges and refuses any other form.

| What | How it crosses |
|---|---|
| the publication block | a free-running `cdc_handshake`: each transfer is one coherent snapshot |
| the settings | one `cdc_pulse` in, one out; the datapath takes `KL_mbx`'s held bus on the edge that turns the acknowledgement |
| each window | a `cdc_handshake` in with the request and its tag, and one back with the answer under the same tag |
| the events, the GM identity and LINK | a free-running `cdc_handshake` of pending bits in the contract's layout and the levels as they are |
| the frames | two LiteX async FIFOs in the SoC, sixteen bytes deep |

A newer window request wins over one the mailbox already timed out. Its
stale answer carries the older tag, which `KL_mbx` discards.

Both sides must be reset together, as the SoC does ([Reset](#the-soft-core-socs-control-host-interface)).
After a reset of one side alone, a window can stop answering.

Each window's requester (`KL_mbx_cdc_window`) changes its fields only on a
datapath clock edge that leaves req low, and raises req no earlier than the
next edge. So in every cycle req is high, the fields are the previous
clock's. The split datapath relies on this for the `EDIT` window alone
(#927). It registers the record's capture-source word, the port-and-cluster
search of `amap_edit_out_encode`, which is a function of the record's
`cluster_offset` and the descriptor index. That search was most of the 40
logic levels from the window's request register to the claim registers'
clock enable at 8x8. The answer leaves on the cycle it did before, so no
window bound or latency of the contract moves. The all-fabric build keeps
the word combinational, since the processor may raise req in the cycle its
fields change.

### Adding a value to the control face

Start with the contract, [`mailbox.yaml`](../../sw/mailbox/mailbox.yaml): add
the field, the register or the event, and raise `minor`. No check reminds you
of `minor`. Then edit what the table names for your case, and run:

```sh
python3 sw/mailbox/gen_mailbox.py --write
```

It writes the types, `KL_mbx.sv`, the firmware's constants and the field list
of the benches that drive the datapath. The ports and the SoC builder follow
without an edit.

| You add | Edit | If you forget it |
|---|---|---|
| a published value, or a setting | its name and place in `TYPES` of [`mailbox_types.py`](../../sw/mailbox/mailbox_types.py) | the generator: `is in no type` |
| | a row in `SPLIT_PORTS` of [`census_split.py`](../../sw/mailbox/census_split.py), class C for a published value, F for a setting | the publication census: `unmapped split port` |
| | the logic in the split branch of `milan_datapath` that reads it | the census: `reaches no cone end` |
| a one-bit flag of `F_RESTORE` or `F_NVM` | the row and the logic, as for a setting. Nothing in `TYPES`: a flag's place is its register's bit order | the census, as above |
| a field of a question | its name and place in the window's type in `TYPES` | the generator: `is in no type` |
| | for a new register, its name in the window's `request` list of the contract | the generator: `is not in the CTR window's request` |
| | a row of class R, and the answer logic that reads it | the census, as above |
| any field above | the register's fields by hand in the `mbx` suite: `suite.hpp` for a published value, else `frames.hpp`, `bench.hpp` and `tb_mbx_top.sv` | `make run-if2` of the suite: `P1` or `F1` fails |
| | the register's mask in the host model `mbx_model.c` | the same checks, in the run on the host model |
| an answer | the answer logic alone. An answer is one word without fields, so a new one is asked for by a new value of the question's `word`, `sel` or `kind` | no check: test it in the `split` leg |
| an event | its row in `EVENTS` of `mailbox_types.py`; also in `DP_EVENTS`, if its name or its meaning differs on the datapath side | the generator: `is in no type` |
| | its input at `KL_mbx_evt` | the compiler: `Pin not found` |
| | its field in `KL_mbx_cdc`, once on each side | the compiler: `Assignment pattern missed`; `make split-cdc`: `an input that nothing reads` |
| | its line in the split branch of `milan_datapath` | the census: `nothing in the split datapath drives it` |
| | a row of class E | the census: `unmapped split port` |
| | its input in the suite's `tb_mbx_top.sv` | the compiler: `Assignment pattern missed` |
| | the record `KL_mbx_evt` posts, the same in the host model, and the driver `mbx.c` that reads it | no check, until the suite's `F8` raises the event: then the model must post it too |
| | a step in `check_events` of `sim_split.cpp` that raises it in the datapath and lists the records it posts | no check |

A published value, a setting and a question cross as one whole struct. The
crossing needs no edit for a new field in them. Only an event does.

A row of the census has the contract's field as its carrier, and the wrapper
port it stands for. A value the processor never had stands for none. A value
that joins the logic of an existing net stands for that net's wrapper port,
as `sid_valid` does beside `sid`.

No check knows what a value means. Give each new one a check that writes it
and looks at its effect: in the `mbx` suite for the register, and in the
`split` leg for the datapath.

### The proofs

- [`placement_identity.py`](../../sw/mailbox/placement_identity.py)
  elaborates the datapath in every shape the census elaborates. It states
  each shape's all-fabric netlist as one digest that two trees compare.
- [`split_population.py`](../../syn/ooc/split_population.py) holds the
  `full-split` population of `pp_placement.py` on the RTL, in every shape.
- The [`milan_dp`](../../tb/verilator/milan_dp/README.md) split leg runs the
  control path end to end, and `KL_ctrl_split`'s tap alone: every tuple class
  it accepts or refuses, and its drop count, which it also reads on the
  datapath's own tap after a burst at the MAC. `split_mutants.py` plants
  defects, each caught by the check it names; `split_mutants.py --list` names
  them.
- `split_cdc_check.py` (`make split-cdc`) reads `KL_mbx_cdc`'s netlist. Every
  flop, output and primitive input, the primitives' resets among them, must
  read only its own clock's domain, and every clock pin one of the two clocks.
  Outside the primitives nothing may change between two rising edges: a flop
  on the falling edge, a latch, or any other cell the check cannot judge is
  refused. So is a port bit the crossing leaves behind: an input that nothing
  reads, or an output that nothing drives.
  Its one allowance is the settings capture: `fw_r` takes `KL_mbx`'s held
  bus only through the multiplexer `u_fw_req`'s destination pulse selects.
  Every plant is refused by its own words. That `KL_mbx` holds the
  bus until the acknowledgement is its own behaviour, which the split leg's
  `[FACE]` checks hold.
- The publication census's second population,
  [The split's control face](#the-splits-control-face), sees every
  publication and contract 2.3 field consumed in each shape's split
  elaboration, or proven unread in both placements.
- The `milan_dp` two-placement simulation (`make twin`) runs one stimulus on
  the all-fabric datapath and on the split one, with the split image's own
  firmware platform on the RTL mailbox, and compares what each MAC sent,
  protocol by protocol (#665 issuecomment-6716584453, issuecomment-6717765106,
  issuecomment-6722002738, issuecomment-6724570965). Two controllers drive it,
  and it reaches every row of the F5 ledger. MSRP is compared by the
  declarations at each half's LeaveAll boundaries. Each half's MSRP and MVRP
  attributes are graded as Table 10-3 Applicant traces. An owed-difference
  list, apart from the ledger, holds what the SRP adapter round owes and the
  fabric's #857, #858 and #860. Its twenty-one plants (`make twin-plants`) are
  each refused by their words. At this head it finds nothing beyond its ledger
  and owed rows, as the
  [`milan_dp` README](../../tb/verilator/milan_dp/README.md) states.
- The twin's ledger has no rows for the AECP owner's Observed difference
  rows 5 and 6. At the processor pin `a9e84b66`, the fabric sends the
  GET_STREAM_INFO notice for a STREAM_INPUT's changed started state, and
  release notices with the UNLOCK flag, as the split does. The ledger records
  only real differences, so the twin holds both equal (#665
  issuecomment-6722002738, item 1). The AECP owner's page is S11's.

The split leg runs in the suite's default `make`. `make split` runs its binary
only once it has linked, and `split_parallel.py` runs `make -j8 split` from a
clean tree, with the race's old rule planted in its self-test (#665
issuecomment-6724570965, item 3). `rtl-fast`'s `split-cdc` job runs
`make split-cdc` (ruling 6715535566 item 6), and its `publication-census` job
runs the split census. The identity, the population, the split leg's planted
defects, its parallel gate and the two-placement simulation are local.

### The split image's identity

Since the flip (#665) a split image reads VERSION `0x0003_0060` and an all-fabric
one `0x0002_0060`. Before it VERSION was `0x0002_0060` in both, so a split image
is also identified another way (#665, decision D2):

- **The recipe.** `endstation_builder.py <config> --placement split` builds a
  shipped config at the split placement without editing it. Its shape artifacts
  are the all-fabric build's byte for byte but for one field: the ENTITY's
  `firmware_version` (3.96.0 against 2.96.0, from VERSION's major), in the AEM
  overlay (`aem_overlay.json`) and the AEM ROM (`aecp_aem_rom.svh`). It writes
  no tracked file (builder gate 23o, which holds both).
- **The ident.** A split image's SoC ident ends in `split`, for example
  `Milan TSN SoC - VexiiRiscv RV32 1-core baremetal split`. The all-fabric
  ident is unchanged.
- **The mailbox contract.** `KL_mbx`'s `ID` register gives the contract major
  and minor ([reference](../reference/MAILBOX_CONTRACT.md)).
- **The manifest.** A split build writes `image_manifest.json` beside its
  outputs: the placement, the ident, VERSION, the mailbox contract, the
  control firmware ELF's sha256 and, after a Vivado build, the bitstream's
  payload sha256 and part. An all-fabric build writes none, so its outputs are
  unchanged.

[`check_image_identity.py`](../../sw/litex/check_image_identity.py) is the
identity gate. It reads one image's outputs and refuses, by kind, a manifest,
ident, firmware hash, bitstream or placement that disagrees with what the image
holds. It also refuses an all-fabric image that carries any mailbox, and a
split image that carries DDR3, which decision D4 removes from the split
([control memory](SPLIT_CONTROL_MEMORY.md#4-boot-console-and-diagnostics)).
A split build runs it on the image it has just written and fails on any
finding:

```sh
python3 sw/litex/check_image_identity.py "$IMAGE"
```

Builder gate 23p exports the shipping 1x1 config split and all-fabric through
`milan_soc.main()`. Both images pass, and so does a copy of the split image
whose manifest binds the bitstream its gateware holds, as a split `--build`
writes it. `--ctrl-mailbox --with-dram` is refused. Thirteen planted images
each fail by their kind:

- from the SoC: a split ident that names no placement, a manifest that
  records another VERSION or another mailbox minor, a split datapath without
  `CTRL_SPLIT_P`, a split image with DDR3 left in, and an all-fabric image
  with the mailbox;
- from the image's files: the firmware relinked after the build, a manifest
  forged to the relinked firmware, the manifest removed, a bitstream the
  manifest does not bind, another bitstream than the bound one, a renamed
  placement, and a manifest whose ident is not the image's.

## Verification

| Evidence | What it shows |
|---|---|
| the publication census (above), `rtl-fast`'s `publication-census` job and `make census` | from the netlist of each of the six shapes the builder builds, and the same in all: the 40 reads of 22 of the 26 class-D nets (4 are unread), and each port of the wrapper cell in one class, every G output's cone ending only at its terminals and the two exclusions; its self-test's planted defects for the class-D census, the [port census](#every-port-one-class) and the [split census](#the-splits-control-face), each refused by its own words, and its controls with no finding (a positive and a negative control, a positive control in both placements, four held-module controls); each of its rules removed in turn, each letting its arms through. In each shape's split elaboration, each of the 91 rows of the datapath's 19 ctl ports in one class (C 12, F 27, R 34, E 6, M 12), every publication and contract 2.3 field consumed but the four read in neither placement |
| [`tb/verilator/mbx`](../../tb/verilator/mbx/README.md), `make` | the checks common to both adapters, 810 at one interface and 824 at two (`make run-if2`), each run through the Wishbone adapter and again through the AXI4-Lite adapter: register masks, partial-strobe refusal, every filter rule, drops that never touch an unread record, the rate limiter and the frame it holds (#917), the TX merge, MRP first, its commit order and its refusals, out-of-range host counters, the four counters of every channel by value, timers, every event source and its coalescing, the GM snapshot, the interrupt levels, the publication and the face blocks (below). The AXI4-Lite build adds its own 45 handshake checks: 855 at one interface, 869 at two |
| the full-tuple filter, in the same suite | a positive control per table row; the tag, destination, EtherType, subtype and identity changed one at a time per row, with `FILTER_MISMATCH` counting each tuple failure once and nothing else; untagged AAF and CRF never delivered; the CONTROLLER_AVAILABLE response delivered, one for another controller dropped, every message_type both ways; the own MAC per interface index; the bucket apart from the filter; the MAAP DEFEND to the own MAC delivered, a PROBE, an ANNOUNCE or a reserved type there and a DEFEND to a foreign unicast refused and counted, and a DEFEND cut before its message_type |
| `make run-if2` | the same suite on the contract elaborated for two interfaces, written into the build directory by the generator: through both adapters and on the host model, so another interface's own MAC is refused on two real interfaces |
| the adp channel's bound talkers, in the same suite | each table entry's registers at its own address, an enabled entry's talker passing as ENTITY_AVAILABLE and ENTITY_DEPARTING only, every entry, an entry with `BOUND_EN` clear, a rewritten entry, a field cut short, and the arrival interface's table only (two interfaces in `run-if2`); since round 3, each identity byte at its own position, frames in a row whose match never carries into the next, a word rewritten with `BOUND_EN` still set, and a reset that clears the table again |
| the bound-talker table's timing, RTL builds only | a frame stalled inside its identity while `BOUND_EN` is cleared and set again, or set again alone, refused, and the next one passing; the host's reads beside a running copy; a word rewritten at each of 32 clocks after `BOUND_EN` is set again (lane F3 round 3; the model's frames arrive whole); since round 4, the arrival interface's table held to the verdict with the next frame, on another index, right behind it, and the owed copy gating each interface's entries (two interfaces in `run-if2`) |
| the publication block, in the same suite (lane F-INT) | every register 0 after reset and every output with it; each register's fields and only those, at its own interface, source and sink; each field on its own field of `pub_o`, each source's stream_id on `src_sid` (contract 2.4), a source's DA gate, licence and declaration bits and a sink's bound and started bits each moving its own; the stream_id taken only while `SID_VALID` is set, never half written in the firmware's order, and kept through a write that moves `STARTED` alone; a hole, an entry's fourth word and an interface the build lacks reading 0 and taking no write; a partial strobe refused; a reset clearing the block (two interfaces in `run-if2`, and on the model) |
| the face block, in the same suite (contract 2.3) | every register's fields and only those, at its own interface and entry; each field in its own place of its struct port, of its own interface, entry and window; a commit holding every setting until its acknowledgement, a write that would move a held setting and a second commit refused; each window's request held from its `GO` until the answer carrying its tag, or its bound; a hole, an interface the build lacks and a partial strobe; the counted face events, each coalesced into one record; COUNTERS_CHANGED's pending bit per served descriptor, its `ALL` bit and its holdoff; a reset clearing the block. On the RTL alone: the wait bound to the cycle, an answer taken only on its pulse, and a commit held for as long as its acknowledgement takes. Two interfaces in `run-if2`, and on the model |
| the same suite on the host model, in `make run-if2` | the 580 of the RTL's 823 two-interface checks that need no stalled stream, back-to-back frames or counted clocks, run on the model the firmware tests rely on, so the model answers to the RTL's expectations |
| the co-simulation (`make run-cosim`) | the firmware on the RTL through Wishbone and on the model, one scenario: identical frames at identical NOW_MS, ADP's and, since F3, ACMP's (a BIND_RX through its probe, duplicate and retry, the bound talker's ENTITY_AVAILABLE through both filters and the re-probe it allows, the other commands, and the two frames both filters refuse); the binary relinks whenever the firmware changes |
| [`sw/firmware/ctrl/test`](../../sw/firmware/ctrl/README.md) | the port layer, the driver, the loop, the ADP core and adapter, the ACMP core, adapter and binding owner, the latency bounds, the ACMP adapter again on the contract's two-interface variant, the entity fields per shipped config, a freestanding RV32I build with no heap symbol, and (given a checkout) lwSRP's own MRP core on the port layer |
| [`sw/firmware/gtest`](../../sw/firmware/gtest/README.md) | the firmware's host suites on GoogleTest and GoogleMock under a tally listener, and the firmware's line and branch coverage held by a ratchet, run in `rtl-fast`'s `firmware-unit` job |
| the processor's ADP walk, reused | 36 cells of the processor suite's own Table 5.51 transcription and its own frame builder, cut from the pinned submodule at build time, drive the firmware through the model |
| the processor's ACMP expectations, reused | its F05.3 model of Table 5.30 in lock step with the firmware (88 cells), its Table 5.54 transcription (33 cells) and its talker suite's F05.11 constants, cut from the pinned submodule at build time; frames and records compared raw, the four former differences each a check that fails if it returns ([above](#differences-from-the-processor)) |
| the binding owner on lane F1's store | on the host flash model at the shipping 1x1 shape: a bind saved and fast-connected after a power cycle, an unbind saved, an unread slot refusing persistence, a refused record and the roll-back |
| the publication block's writers, in the host tests (lane F-INT) | the driver's encoding of each register (`D14`); ACMP's binding published before the BIND_RX and UNBIND_RX responses and before the notifier, the settled stream, the stream taken off on leaving settlement, restored bindings at open, a call back from the port refused, and the started level before the BIND_RX response that echoes STREAMING_WAIT and before a START_STREAMING or STOP_STREAMING is reported (`A31`), and the adapter's writes ahead of each response's TX_HEAD on the model, a started move as one `BINDING` write that keeps the stream (`B10` to `B12`), a bound or started move with no settled stream written as `BINDING` alone with `SID_VALID` clear, over the stream an unbind left in `SID_LO` and `SID_HI` (`B13`), and, composed with F5's AECP owner, a START_STREAMING and a STOP_STREAMING each moving the started level in one `BINDING` write before its response's TX_HEAD, within F5's service target (`App.StartAndStopPublishTheStartedLevelBeforeTheirResponse`, two plants in [`aecp_mutants.py`](../../sw/firmware/ctrl/test/aecp_mutants.py) that F5's own tests let through); MAAP's DA gate before each allocation report, on the allocating interface alone at two interfaces (`DaGate*`); SRP's licence before each report, its Domain, slope and Talker declarations before every MRPDU that carries them, read at each record's commit, the Talker declarations published again by a Domain adoption and held after it, the declarations withdrawn before a reset or destroy removes them, and none published by a re-creation refused at any one of its allocations, a source's join among them (`Pub*`), and the publication term of SRP's bound measured (`PollPublicationTermIsMeasuredThroughRealCallbacks`) |
| the placement switch's SRP comparator, the firmware gate's `srpcmp` arm | [`srp_wire_compare.py`](../../sw/firmware/ctrl/test/srp_wire_compare.py), an independent IEEE 802.1Q Clause 10.8 decoder and transmit-opportunity comparator, which the placement switch compares the two placements' SRP frames with (the ruling of comment 6088423771 keeps it for that switch). Its self-test runs in every firmware gate run, so it cannot rot first: its five named controls, and its 18 named planted wire and comparison defects each present and caught (a report missing any of them fails the arm), among them a dropped, an extra and a duplicated declaration, a wrong attribute or FourPacked event and every malformed length and EndMark |
| the AECP owner's face, in the host tests (contract 2.3) | on the model, at one and two interfaces: each setting written in its own field, on its own interface, committed and acknowledged before the response that promises it, and a lock's expiry before its notification; the initial publication with `READY` acknowledged before AECP opens, and AECP left closed while it is not (`AppFaceUnacknowledged`); a commit not acknowledged within its bound: IN_PROGRESS with the value in force, the change undone, GET_CONTROL and READ_DESCRIPTOR reporting the value in force, a second change refused and writing nothing, then at `AECP_WAIT_MS` one ENTITY_MISBEHAVING with no notification, the block published again, whole, with the value in force, and the next change acknowledged before its response (`Face.ALateCommitIsOwedAndPublishedAgainWhole`); a commit acknowledged late within the bound: IN_PROGRESS, GET_STREAM_INFO and a notification falling due meanwhile reporting the latency in force, nothing written, then SUCCESS, its notification and the notification that waited (`Face.APendingChangeIsAnsweredOnceTheDatapathTakesIt`); one interface acknowledging and the other not, the one that did given the value in force again at the failure (`Face.APartialAcknowledgementFailsTheChangeUntilEveryInterfaceTakesIt`); a datapath that never acknowledges, the change failing and every later change refused within the service bound, and a lock expiry released at 60 s and notified once LOCK_HELD is taken (`Face.AMissingAcknowledgementFailsTheChangeAndRefusesEveryOther`); a lock expiring while a change waits, notified after it (`Face.ALockThatExpiresWhileAChangeWaitsIsNotifiedOnceTaken`); a change the datapath never takes answered within 120 ms of its IN_PROGRESS and 240 ms of its command, the service bound included, on the model's millisecond clock (`Face.AWaitingChangeIsAnsweredWithinTheInProgressCadence`); the core's side on a mock port: every change refused with what its lock refusal reports and each read answered (`Core.AChangeThePlatformHasNotAppliedPromisesNothing`), each command of `AECP_WAITS` waiting undone and then done or failed (`Core.AChangeThePlatformHasNotAppliedWaitsUndoneAndIsAnsweredOnce`), an expiry notified once applied, through a full ring (`Core.ALockExpiryIsNotifiedOnceThePlatformAppliedTheRelease`), the expired lock read and refused as its owner's until then (`Core.AnExpiredLockHoldsByItsOwnerUntilThePlatformAppliedItsRelease`), SET_SYSTEM_UNIQUE_ID refused as every change is (`Core.ASystemIdChangeWhileOneWaitsIsRefusedAsEveryChangeIs`), and the final response leaving on the interface its command came in on (`Core.AWaitingChangeIsAnsweredOnTheInterfaceItCameIn`); every window read within its bound; GET_AS_PATH's count and each entry through its AVB interface's own window, SUCCESS at 0, 1 and several entries, `AECP_PATH_ITEMS` carried whole and a count past it failing the port at the count (`Face.AsPathIsTheDatapathsSequenceThroughItsOwnWindow`, `Face.AsPathCarriesItsWholeBoundAndFailsACountPastIt`), a word with no answer failing it there (`Face.AnUnansweredAsPathWordFailsItsPortThere`), and AS_PATH_CHANGED's notice carrying the sequence the datapath then serves (`AppFace.AnAsPathChangeNotifiesTheDatapathsSequence`; #897); the store's words; the face events' Table 5.22 notifications |
| planted defects | every arm of [`mutants.py`](../../tb/verilator/mbx/mutants.py) (`make mutants`; eighteen of them in the default `make`, the merge's MRP first among them), of [`ctrl_mutants.py`](../../sw/firmware/ctrl/test/ctrl_mutants.py) with [`acmp_mutants.py`](../../sw/firmware/ctrl/test/acmp_mutants.py) (`--self-test`) and of [`aecp_mutants.py`](../../sw/firmware/ctrl/test/aecp_mutants.py), each caught by the check it names; each campaign prints its own total. Every filter rule has a defect in the RTL and one in the host model, the held frame's (#917) among them |

## Default build

`--ctrl-mailbox` in [`milan_soc.py`](../../sw/litex/milan_soc.py) is off by
default. Off, the SoC has no mailbox: no instance, no bus region, no CSR bank
and no interrupt. Both placements compile `KL_mbx_pkg.sv`, because the
datapath's control ports have its types. On, the SoC adds the other seven
mailbox sources, the crossing's two, `KL_ctrl_split` and the control host
interface's four, and puts the CSR window and the mailbox behind one
[`KL_chi_top`](../../hdl/milan/chi/KL_chi_top.sv) in its Wishbone form
([control host interface](#the-soft-core-socs-control-host-interface)), with the
record mover inside it, one slave over the whole window in the IO region; a CSR bank pinned below the
existing observer's page so no existing bank moves, the mover's bank below
it, the REBOOT reset port's one-bit bank below the mover's (#871), the mover's
master on the CPU's DMA bus, and one interrupt. It also regenerates the
CPU netlist: the VexiiRiscv wrapper hashes the SoC's memory-region list into
the netlist's name and hands each region to the CPU generator
(`--memory-region`), and the uncached `ctrl_chi` region, the whole window,
changes that list, so a switch-on build carries a different `VexiiRiscvLitex_<hash>` from
the shipping one. Since the placement switch, the switch also builds the
datapath with `CTRL_SPLIT_P = 1` and connects it
([The placement switch](#the-placement-switch)).

Since #640 M8a-1 the switch also selects the split placement's firmware
memory: it requires `--ctrl-firmware <elf>`, builds no BIOS ROM or BIOS SRAM,
and builds `rom` and `sram` block RAM from that image, with the firmware
owning the reset entry. See
[Split placement control memory](SPLIT_CONTROL_MEMORY.md). Off, nothing
changes: at that step (October 2026) the default export was digest-identical again.

When the mailbox came in (October 2026) the proof was a gateware export (no
Vivado) of every shipped config, with the base and the head `milan_soc.py`,
compared after removing the run's timestamps, output paths and LiteX's
comment-only hierarchy tree, whose order varies between runs. All 22 generated
files compared equal for both AX7101 configs at their shipping arguments. That
LiteX checkout refused the three Arty configs at their 83.333 MHz system clock,
at the base exactly as at the head, so they were compared at 100 MHz instead,
where all 22 files compared equal too.

That comparison does not hold for the struct ports (#1308): the datapath's port
list changed and one more source is compiled. What stays equal is the logic.
`placement_identity.py --dump` writes each shape's digest of one tree without
the control ports, and `--compare` requires every digest equal. For #1308 all
six were.

### The soft-core SoC's control host interface

Under `--ctrl-mailbox` the SoC's CSR window and mailbox are the CSR and MBX
blocks of one control host interface window
([`chi.yaml`](../../sw/chi/chi.yaml), #1095), answered by `KL_chi_top`'s
Wishbone slave (`milan_soc.CtrlMailbox`, #1097).

- **The decode.** `milan_soc.map_ctrl_chi` maps the whole 2 MiB window, from
  `MILAN_CSR_BASE`, to that one slave, `ctrl_chi`, as the contract requires
  ([`CHI_CONTRACT.md`](../reference/CHI_CONTRACT.md#bus-rules)). So the CHI
  block, the absent MOVER block and every hole between blocks are answered by
  the window, not by the interconnect's timeout. `milan_csr` and `ctrl_mbx`
  stay as names only (LiteX linker regions): the bus decodes neither and the
  CPU is not handed them, but `csr.csv` keeps both rows at their addresses
  and sizes. `csr.csv` gains the `ctrl_chi` row, the CPU netlist is
  generated for the window's one region, and the platform's bus map and
  every RV32 object are unchanged. The map generator derives both bases and
  sizes from the contract's blocks and refuses a `csr.csv` that maps either
  elsewhere or at another size (CHI-S03, `ctrl_plat_gen.py map`).
- **The CSR block** forwards each 32-bit access to the datapath's AXI4-Lite
  register slave (`milan_soc.CtrlChiCsr`); a partial write is refused and
  counted, as the CSR block's contract states.
- **The MBX block** is `KL_mbx` with the record mover in front of it, the
  chain the discrete hookup builds. Its build takes its interface count from
  the window's `SHAPE.INTERFACES`, and an instance whose two differ does not
  elaborate. The mover keeps its own CSR bank (`CTRL_MBX_DMA_REGISTERS`) and
  the window reports the MOVER block absent (`MOVER_P = 0`); moving its
  registers into the window is #1103.
- **The interrupt** the CPU's `ctrl_mbx` event takes is the window's summary
  (`irq_o`), the mailbox's line and the datapath's CSR interrupt among its
  sources; the CSR interrupt is registered in the datapath's clock before it
  crosses. The shipping firmware polls the mailbox and takes no interrupt, so
  its behaviour is unchanged.
- **The PHY pins and the reload request** stay with LiteEth's MDIO and
  `CtrlReboot` (`PHY_PINS_P = RELOAD_P = 0`); their move is #1104.
- **The build identity** (`CHI_BUILD_LO/HI`, `BUILD_P`) reads 0: no builder
  feeds the soft-core SoC's image identity to the window yet, and a host must
  not read 0 as a verified build.
- **Reset.** `KL_chi_top`, the CSR block's crossing and the datapath reset
  with the CPU on the board's reset and the PLL's lock, which reset `sys` and
  the datapath's clock together, and a REBOOT reloads the whole
  configuration. LiteX's controller resets the CPU alone (`cpu_rst`,
  `soc_rst`), so after such a reset the window, the mailbox and a move in
  flight are as the CPU left them, as the PHY's link word is
  (`ctrl_plat_phy.h`). The shipping firmware never requests it.

Three simulations run this glue itself, through the CPU, beside the mailbox
suite's run of every check through `KL_chi_top` (`tb/verilator/mbx`,
`make run-wrap`):

- the [window simulation](../../tb/verilator/ctrl_chi_window/README.md)
  probes every block, the holes, the CSR block's far side, the interrupt,
  the refusal counter and the record mover, with planted defects of the
  glue (half the window mapped, the CSR write address in words, the CSR
  interrupt or the event unwired, the mover's operands swapped), each of
  which fails exactly its named checks;
- the [split boot simulation](../../tb/verilator/ctrl_split_boot/README.md#the-products-glue)
  boots the platform image through it (`--glue product`): ready 112 CPU
  cycles later than through the discrete hookup, at one and two interfaces,
  with the same CSR trace and grader verdicts;
- the [CPU service budget](../../tb/verilator/ctrl_service_budget/README.md#the-test-soc)
  runs its scenarios through it (`--glue product`); at 1x1 its
  `datapath-events` group grades as the discrete hookup's does.

Every other figure of those harnesses, and the hooks harnesses, are the
discrete `KL_mbx_wb`, `KL_mbx_dma` and `KL_mbx` hookup
(`split_soc.add_devices`).

## Measured area

The switch-on skeleton, `KL_mbx` behind `KL_mbx_wb` wired as the SoC wires
them (`tb_mbx_top` with `HOST_P=0`), out of context on `xc7a100tfgg484-2` at
the 100 MHz system clock, Vivado 2026.1 default directives, synthesized,
placed and routed (2026-10-05, the lane's round-2 RTL):

| Block | LUT | FF | RAMB36 | RAMB18 |
|---|---:|---:|---:|---:|
| `KL_mbx_rx` (filter, buckets, RX writer) | 1,003 | 994 | 0 | 0 |
| `KL_mbx_evt` (16 timer slots, poster, tick) | 731 | 978 | 0 | 0 |
| `KL_mbx_tx` (TX merge in commit order, before #1109) | 546 | 280 | 0 | 0 |
| `KL_mbx` registers, decode, read mux | 275 | 484 | 0 | 0 |
| the eleven rings (flattened into `KL_mbx`) | | | 1 | 10 |
| `KL_mbx_wb` | 66 | 1 | 0 | 0 |
| **Total** | **2,641** | **2,737** | **1** | **10** |

All 5,524 routable nets routed, WNS +0.240 ns at 10 ns, no DSP. The
commit-order scan replaced the round-robin arbiter's modulo logic, so the
merge is 132 LUT smaller than the round-1 merge (678), and the whole skeleton
115 smaller (2,756 at the round-1 RTL). The rows sum to 2,621 LUT:
the remainder is logic of the flattened rings and LUTs Vivado combined across
the hierarchy. The eleven rings (ten channel rings and the event ring) are one
block RAM each: the SRP receive ring the RAMB36, every other a RAMB18. There is no
bar yet (#665). It is above the
#640 estimate of 1,500 to 2,000 LUT for the added fabric; the obvious levers
are the timer bank (sixteen 48-bit slots in flip-flops, scanned one per clock,
which fits distributed RAM) and the filter's per-term 64-bit field registers,
which one shared field register per frame would replace.

The full-tuple filter (#665 lane FC) was measured with the same recipe on
2026-10-06, the dev tree it started from beside it:

| Block | LUT before | LUT after | FF before | FF after |
|---|---:|---:|---:|---:|
| `KL_mbx_rx` | 1,003 | 1,136 | 994 | 1,061 |
| `KL_mbx` registers, decode, read mux | 275 | 296 | 484 | 532 |
| `KL_mbx_evt` | 731 | 681 | 978 | 978 |
| `KL_mbx_tx` | 546 | 530 | 280 | 280 |
| `KL_mbx_wb` | 66 | 67 | 1 | 1 |
| **Total** | **2,641** | **2,730** | **2,737** | **2,852** |

The block RAM is unchanged (1 RAMB36, 10 RAMB18), with no DSP. WNS is
+0.240 ns before and +0.271 ns after, at 10 ns, with all 5,524 and 5,600
nets routed. The filter costs 89 LUT and 115 FF. They go to the destination
register and the tuple compares in `KL_mbx_rx`, and to the 48-bit own MAC of
each interface in `KL_mbx`. The "before" column equals the measurement
above. The event and TX blocks' RTL did not change; their figures moved only
with Vivado's optimisation across the hierarchy.

The MAAP DEFEND to own unicast (lane FC, round 2) was measured with the same
recipe on 2026-10-07, beside the round-1 head `021b9c1f`, whose figures
repeated the "after" column above exactly:

| Block | LUT before | LUT after | FF before | FF after |
|---|---:|---:|---:|---:|
| `KL_mbx_rx` | 1,136 | 1,151 | 1,061 | 1,069 |
| `KL_mbx` registers, decode, read mux | 296 | 295 | 532 | 532 |
| `KL_mbx_evt` | 681 | 682 | 978 | 978 |
| `KL_mbx_tx` | 530 | 529 | 280 | 280 |
| `KL_mbx_wb` | 67 | 67 | 1 | 1 |
| **Total** | **2,730** | **2,745** | **2,852** | **2,860** |

It costs 15 LUT and 8 FF: the subtype byte held for the decision at byte 15,
and the second MAAP tuple's compares. The block RAM is unchanged, with no
DSP. WNS is +0.186 ns at 10 ns (+0.271 ns before), with all 5,630 nets
routed.

The adp channel's bound-talker term (lane F3 round 2, contract 2.1) was
measured with the same recipe on 2026-10-07, beside FC round 2's head
`db9aa8c9`, whose figures repeated the "after" column above exactly:

| Block | LUT before | LUT after | FF before | FF after |
|---|---:|---:|---:|---:|
| `KL_mbx_rx` | 1,151 | 1,951 | 1,069 | 1,076 |
| `KL_mbx` registers, decode, read mux | 295 | 752 | 532 | 1,572 |
| `KL_mbx_evt` | 682 | 727 | 978 | 978 |
| `KL_mbx_tx` | 529 | 481 | 280 | 280 |
| `KL_mbx_wb` | 67 | 93 | 1 | 1 |
| **Total** | **2,745** | **4,025** | **2,860** | **3,907** |

It costs 1,280 LUT and 1,047 FF. The table is 1,040 of those FF: sixteen
65-bit entries (`BOUND_EID`, `BOUND_EN`) for the one interface, in `KL_mbx`,
with their write decode and read-back (457 LUT). `KL_mbx_rx` carries the
sixteen 64-bit entity_id comparators of the one `eq_bound` term and the
third term slot every channel's verdict now reads (800 LUT). The block RAM
is unchanged, with no DSP. WNS is +0.283 ns at 10 ns, with all 7,907 nets
routed. A first version compared every term position with the table, since
the verdict reads the term by the frame's channel; it cost 2,142 LUT, and
building the comparators only for the term whose test is `eq_bound` (a
constant of the term) saved 862 of them. The obvious further lever is the
table itself: in distributed RAM, scanned one entry per cycle once the
entity_id has arrived, it would hold most of those flip-flops and comparators.

The table moved to distributed RAM, compared byte by byte as the identity
arrives (lane F3 round 3, the area ruling on
[#665 (6032450078)](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6032450078),
[above](#discovery-and-the-adp-channels-filter)), and was measured with the
same recipe on 2026-10-07, beside the same `db9aa8c9`. The "after" column is
round 2's, then round 3's:

| Block | LUT before | LUT round 2 | LUT round 3 | FF before | FF round 2 | FF round 3 |
|---|---:|---:|---:|---:|---:|---:|
| `KL_mbx_rx` | 1,151 | 1,951 | 1,481 | 1,069 | 1,076 | 1,155 |
| `KL_mbx` registers, decode, read mux | 295 | 752 | 294 | 532 | 1,572 | 532 |
| `KL_mbx_evt` | 682 | 727 | 702 | 978 | 978 | 978 |
| `KL_mbx_tx` | 529 | 481 | 488 | 280 | 280 | 280 |
| `KL_mbx_wb` | 67 | 93 | 122 | 1 | 1 | 1 |
| **Total** | **2,745** | **4,025** | **3,102** | **2,860** | **3,907** | **2,946** |

The term now costs 357 LUT and 86 FF, against the ruling's target of at most
300 LUT and 120 FF: the flip-flops meet it and the LUTs do not, by 57 (the
round's STOP on #665). The block RAM is unchanged, with no DSP. WNS is +0.402
ns at 10 ns, with all 6,041 nets routed. Of the LUTs, 64 hold the sixteen
entries' 128 shift registers (SRL16E, two to a LUT) and 22 the read-back
memory (six RAM32M); the other 271 are logic: per entry the byte compare and
its match flag, `BOUND_EN`, the owed copy and the two written-since-reset
flags with their write decode, then the copier and the read-back's select.
Synthesis alone, with the byte compare tied off in an earlier version of
the same structure, put the compare and its flags at about 108 of them. The
flip-flops are those five per-entry flags (80) and the copier's pointer, step
and busy flag (8), less two Vivado merged. The `KL_mbx_wb` and `KL_mbx_evt`
rows moved though their RTL did not: Vivado combines LUTs across the
hierarchy, and the register read is spread over it. Two variants of the head, measured with the
same recipe and kept out of the tree, show what the remaining LUTs buy:

| Variant | LUT | FF | Contract change |
|---|---:|---:|---|
| the head | +357 | +86 | none |
| `BOUND_EID` not cleared by a reset (no written-since-reset flags) | +337 | +56 | `BOUND_EID` keeps its value through a reset; 0 after configuration only |
| that, and `BOUND_EID` write-only | +300 | +56 | and `BOUND_EID` reads 0 |

The read-back memory stays in either variant, since it is what the copier
copies from. An earlier version copied an entry at every `BOUND_EID` write: a
burst of sixteen rewrites left a frame 40 clocks later behind the copies, so
the copy waits for `BOUND_EN`. In the first version, single-port
distributed RAM mapped one bit to a LUT (RAM16X1S): 160 LUTs for the two
memories, hence the shift registers. Routing the read-back through the
answer multiplexer the rings use, from a register, saved 15 LUTs for 34
flip-flops in an earlier version and was not kept.

The publication block (lane F-INT, contract 2.2,
[above](#the-publication-block)) was measured with the same recipe beside its
base `7c1b52be`, whose figures repeated round 3's column above exactly: first
on 2026-10-09, then again on 2026-10-10 once it carried the started levels
and the Talker declarations:

| Block | LUT before | LUT first | LUT now | FF before | FF first | FF now |
|---|---:|---:|---:|---:|---:|---:|
| `KL_mbx_rx` | 1,481 | 1,520 | 1,516 | 1,155 | 1,155 | 1,155 |
| `KL_mbx` registers, decode, read mux | 294 | 647 | 665 | 532 | 1,668 | 1,700 |
| `KL_mbx_evt` | 702 | 669 | 666 | 978 | 978 | 978 |
| `KL_mbx_tx` | 488 | 493 | 507 | 280 | 280 | 280 |
| `KL_mbx_wb` | 122 | 203 | 211 | 1 | 1 | 1 |
| **Total** | **3,102** | **3,548** | **3,585** | **2,946** | **4,082** | **4,114** |

It now costs 483 LUT and 1,168 FF. The flip-flops are the block's storage at
one interface, exactly: `DA_GATE`, `LICENCE` and `TALKER_DECL` (16 each),
`IDLE_SLOPE` (32), `SR_DOMAIN`'s VID, PRIORITY and ADOPTED (16), and sixteen
sink entries of `SID_LO`, `SID_HI`, `BOUND`, `SID_VALID` and `STARTED` (67
each, 1,072). The LUTs are the decode and the read-back of eight registers
over sixteen entries; Vivado combines them across the hierarchy, so the
`KL_mbx_wb` row grows and the rows of unchanged blocks move. The block RAM is
unchanged, with no DSP. WNS is +0.151 ns at 10 ns (+0.329 ns at the first
measurement, +0.402 ns before), with all 7,568 nets routed. The bench
top exports every published field; the switch-on SoC leaves them unread, but
the registers stay for their read-back. This is the block's own recipe: the
whole-image M0s measurement of #640 needs the split image, which the
placement switch builds.

The face block, windows and events (lane S1, contract 2.3,
[above](#the-processors-other-faces)) were measured with the same recipe on
2026-10-26, beside the base `e76a755a`, whose figures repeated the "now"
column above exactly:

| Block | LUT before | LUT after | FF before | FF after |
|---|---:|---:|---:|---:|
| `KL_mbx_rx` | 1,516 | 1,654 | 1,155 | 1,155 |
| `KL_mbx` registers, decode, read mux | 665 | 2,092 | 1,700 | 5,083 |
| `KL_mbx_evt` | 666 | 1,053 | 978 | 1,113 |
| `KL_mbx_tx` | 507 | 482 | 280 | 280 |
| `KL_mbx_wb` | 211 | 218 | 1 | 1 |
| **Total** | **3,585** | **5,515** | **4,114** | **7,632** |

It costs 1,930 LUT and 3,518 FF. The 3,383 new flip-flops in `KL_mbx` are
the face block's storage at one interface: 1,568 bits in the sixteen source
entries, 1,040 in the sixteen sink entries, 406 in the four windows' request
registers, and 316 in their answers, status and wait counters. The settings
and the commit's `BUSY` add 70. That is 3,400 bits as declared, and Vivado
keeps 3,383 of them. In `KL_mbx_evt`, 134 of the 135 are the face events'
state: the 35-bit pending and seen bitmaps of COUNTERS_CHANGED (70), its
holdoff epoch (16) and the three saturating counts (48). The LUTs are the
decode and read-back of the face registers and the windows' answer capture
(1,427 in `KL_mbx`), and the face events (387 in `KL_mbx_evt`). The
`KL_mbx_rx` and `KL_mbx_tx` RTL did not change; their rows moved only with
Vivado's optimisation across the hierarchy. The block RAM is unchanged, with
no DSP. WNS is +0.123 ns at 10 ns (+0.151 ns before), with all 12,761 nets
routed. The bench top exports every face port. The switch-on SoC leaves them
unread, but the registers stay for their read-back, and the placement switch
connects them. The datapath reads every entry of `face_o`
in parallel, so the entries stay in flip-flops.

Contract 2.4's sixteen source entries (#799) add 1,024 bits of storage at
one interface, `SRC_SID_LO` and `SRC_SID_HI` of each source, and their
read-back. They were not measured with this recipe. The mailbox is only in
the `--ctrl-mailbox` SoC, the split placement the AX7101 builds ship since #665.

The bound-talker term was measured again with this recipe on 2026-11-10 (#665
S9), at one and at two interfaces, on the mailbox RTL of `1d6bf555`, which
S9's first round did not change. The two-interface contract is `gen_mailbox.py
--variant-interfaces 2`. Each measurement is the head against a copy of the
same head with the term tied off, kept out of the tree: `KL_mbx_rx`'s
`bound_hit_w` is tied to 0, and so are `KL_mbx`'s two bound-talker strobes
into it. Synthesis then removes the tables, the compares, the copier and
the read-back:

| Interfaces | The mailbox, LUT / FF | Term tied off, LUT / FF | The term, LUT / FF | WNS at 10 ns, head / tied off |
|---|---:|---:|---:|---:|
| 1 | 5,720 / 8,656 | 5,435 / 8,569 | 285 / 87 | +0.151 / +0.231 ns |
| 2 | 8,719 / 14,509 | 8,037 / 14,350 | 682 / 159 | -4.715 / -2.667 ns |

At one interface the term's storage is the 64 shift-register LUTs and the 22
LUTs of read-back memory of round 3, and its flip-flops are round 3's 86 and
one more. Its 285 LUT and 87 FF are within the ruling's target of at most 300
LUT and 120 FF. That is 72 LUT fewer than round 3's 357, which compared
two heads from before the publication and face blocks; both columns here
carry them, so the two figures come from different mailboxes.

At two interfaces the term costs 682 LUT and 159 FF, about 341 LUT and 80 FF
per interface. The storage doubles to 171 shift-register LUTs and 44 LUTs of
read-back memory. The selection of the arrival interface's table adds the
rest. The two-interface mailbox misses 10 ns with and without the term, so
it does not close at that clock. No image builds it: the split SoC connects
one interface (`milan_soc.py` refuses another).

S9's second round (#870) changes the mailbox RTL for timing only: the
register read and the receive ring write cuts
([Bus adapters and the hard core](#bus-adapters-and-the-hard-core)). The
term was measured a third time on 2026-11-11, on that RTL, with the same
recipe and tie-off:

| Interfaces | The mailbox, LUT / FF | Term tied off, LUT / FF | The term, LUT / FF | WNS at 10 ns, head / tied off |
|---|---:|---:|---:|---:|
| 1 | 5,862 / 8,830 | 5,388 / 8,741 | 474 / 89 | +0.231 / +0.203 ns |
| 2 | 9,010 / 14,714 | 8,303 / 14,560 | 707 / 154 | -4.548 / -4.074 ns |

The storage maps as at `1d6bf555` at one interface, 64 shift-register LUTs
and 22 LUTs of read-back memory; at two it is 166 and 44 (171 and 44 there). The logic the cuts add to the
term is the read side's bound-talker decode in `KL_mbx` and, in `KL_mbx_rx`,
the read address registered at the request, six flip-flops at one interface.
The rest of the change in the difference is the recipe's spread between two
builds. At one interface `KL_mbx_rx`'s share of the difference fell from 502
to 308 LUT while `KL_mbx`'s own rose from -116 to +233. `KL_mbx_wb`, which
neither build changes, differs by 49 LUT between them. At two interfaces the
term moved by 25 LUT. Against the target the term is 174 LUT over at one
interface, where round 3 measured 57.

S9's third round (#870) cuts three more mailbox paths for timing only: the
receive ring port, the receive verdict and the register read multiplexer
([Rings](#rings-records-and-events), [The ingress
filter](#the-ingress-filter), [Bus adapters and the
hard core](#bus-adapters-and-the-hard-core)). The term was measured a fourth
time on 2026-11-11, on that RTL, with the same recipe and tie-off:

| Interfaces | The mailbox, LUT / FF | Term tied off, LUT / FF | The term, LUT / FF | WNS at 10 ns, head / tied off |
|---|---:|---:|---:|---:|
| 1 | 5,913 / 8,827 | 5,564 / 8,734 | 349 / 93 | +0.413 / +0.644 ns |
| 2 | 8,969 / 14,709 | 8,215 / 14,558 | 754 / 151 | -1.560 / -1.748 ns |

The storage maps as before at one interface, 64 shift-register LUTs and 22
LUTs of read-back memory; at two it is 155 and 44. At one interface
`KL_mbx_rx`'s share of the difference is 351 LUT and `KL_mbx`'s own -51,
where the second round measured 308 and +233: the AND-OR multiplexer reads
the bound-talker words through two of its selects. `KL_mbx_wb` differs by 59
LUT between the builds. Against the target the term is 49 LUT over at one
interface.

The term is closed by decision D7 (a) on #665: the overshoot is accepted as
measured, and no recovery is attempted. The two contract changes measured in
round 3 are not taken. The close-out row, with the term in the integrated
route, is in the
[area plan's ledger](MARK_II_AREA_PLAN.md#m8a-2-the-integrated-split-route).

In the integrated split route the term's storage maps as it does here. In
the first route its read-back was on the critical path: the host's register
read ran from LiteX's AXI-Lite-to-Wishbone bridge, through the read-back of
the arrival interface's table, to `KL_mbx`'s answer register, at the 100 MHz
bus clock. The second round's cuts take the bus and the read-back off that
path: the read multiplexer decodes the registered offset, and the read-back
is read at the registered address. What remained under the floor was inside
`KL_mbx` still, in the receive block's verdict and the read multiplexer's
depth. The third round's cuts take those off: the ring write port's address
and word no longer carry the write decision, the verdict acts from
registers, and the read multiplexer is an AND-OR of one-hot selects. Its
route meets the floor, +0.274 ns at the recipe's directive. The ledger gives
each placement directive's slack and paths.

```tcl
read_verilog -sv [list hdl/milan/mailbox/KL_mbx_pkg.sv hdl/milan/mailbox/KL_mbx_ring.sv \
  hdl/milan/mailbox/KL_mbx_rx.sv hdl/milan/mailbox/KL_mbx_tx.sv hdl/milan/mailbox/KL_mbx_evt.sv \
  hdl/milan/mailbox/KL_mbx.sv hdl/milan/mailbox/KL_mbx_wb.sv hdl/milan/mailbox/KL_mbx_axil.sv \
  tb/verilator/mbx/tb_mbx_top.sv]
synth_design -mode out_of_context -top tb_mbx_top -part xc7a100tfgg484-2 -generic HOST_P=0
create_clock -period 10.000 -name clk [get_ports clk_i]
opt_design
place_design
route_design
report_utilization -hierarchical
report_timing_summary -delay_type max
```

The entries of an image (#1431) were measured on 2027-01-02: `KL_mbx` alone,
without an adapter, out of context on the same part at 10 ns, synthesized and
placed, not routed. So these figures compare with each other, not with the tables above:

| Sources / sinks | LUT | FF | Slices | LUTs as memory |
|---|---:|---:|---:|---:|
| 16 / 16, before the change | 5,764 | 9,016 | 4,230 | 86 |
| 9 / 9, the 8x8 image | 5,077 | 6,882 | 3,148 | 58 |
| 2 / 2, the 1x1 TDM8 image | 4,158 | 4,766 | 2,198 | 30 |
| 1 / 2, the small 1x1 image | 4,087 | 4,607 | 2,033 | 30 |

The block RAM does not change. The 8x8 image saves 687 LUT and 2,134 FF, and the 1x1 TDM8
image 1,606 LUT and 4,250 FF.

## Open items

- **The two-placement comparison.** `make twin` runs the split firmware on
  the switched datapath beside the all-fabric processor and compares their
  frames ([The placement switch](#the-placement-switch)). What its owed rows
  wait on is in the
  [`milan_dp` README](../../tb/verilator/milan_dp/README.md).
- **lwSRP's transmit path.** lwSRP schedules a transmission per attribute but
  has a PDU transmit hook in the public pin used by F4; its frames enter
  the SRP channel's transmit ring as header plus MRPDU. `make srptx` holds
  them from that ring to the MAC in the split build (#867,
  [the `milan_dp` README](../../tb/verilator/milan_dp/README.md#the-split-builds-srp-transmit-path-obj_srptx-867)).
  The #608 stop and the licence at the policer hold there only under a
  fixture that allocates source 0, until the SRP adapter re-declares a
  source MAAP has allocated. Target integration of the stream owners remains
  separate from the host composition.
- **CPU cycles.** The latency bounds are counted in mailbox accesses; the
  cycle figure on the shipping core waits for the switch-on SoC in the CPU
  simulation. ACMP's backlog bounds fit the 20 ms bound only at 1.76 us per
  access or less, and H-DISC's behind a full adp ring at 0.88 us: the table's
  access times ([ACMP service latency](#acmp-service-latency)). With MAAP
  composed as well they are 1.01 us and 0.50 us. With SRP they are 0.57 us
  and 0.28 us at one interface, or 0.55 us and 0.27 us at two interfaces.
- **ACMP's wire round trip** (H-ACMP, under 200 ms with margin) waits for the
  datapath tap.
- **MMRP** is not carried: Milan end stations need MSRP and MVRP only.
- **Four face fields no datapath block reads.** `F_ENTITY.CUR_CONFIG`,
  `F_ENTITY.IDENTIFY`, `F_AECP.DYN_DIRTY` and `EDIT_VALUE` cross into the
  split datapath, which reads none of them; the all-fabric datapath reads
  their wrapper nets nowhere either
  ([The split's control face](#the-splits-control-face)). They stay on the
  face as firmware-written state until the flip (issuecomment-6716584453,
  item 2), each with its ledger row.
- **The AECP REBOOT request** (#787) is carried by the platform's reset
  port, not by the face block (S11, #871). A face-block level would add a
  field to `mailbox.yaml`, a contract change, and the port needs none: one
  CSR bit of the split SoC (`milan_soc.CtrlReboot`), crossed into the
  datapath's clock by a `MultiReg` onto `i_reboot_req` and so onto
  `reboot_ctrl.reboot_req_i`. `reboot_req_o` therefore stays G with its
  all-fabric exclusion ([Every port, one class](#every-port-one-class)), and
  the split census holds the net to that one port. The firmware's sequence
  is in [REBOOT_RESET.md](REBOOT_RESET.md#8-the-split-placement).
- **The live map writes on the datapath.** The AECP owner applies every map
  change to the datapath's store through the `EDIT` window (#923); the live
  map writes `AMAP_LIVE_WRITE` counts are still counted only.
