<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# AECP firmware owner

Lane F5 of [#665](https://github.com/kebag-logic/milan-fpga/issues/665) adds
the AECP owner beside ADP, ACMP, MAAP and SRP. The split build, the shipping
default, uses it; the all-fabric build uses the protocol processor. The normative
references are IEEE 1722.1-2021 7.4, 7.5 and 9.3, Milan v1.2 5.4, and
[NFR-SCOUT-02/03/08](../../../../docs/reference/FR_NFR.md).

## Contents

- **[Contract and integration](#contract-and-integration)** -- Portable ownership, observations, callback boundaries and application boot order.
- **[Non-AEM message contract](#non-aem-message-contract)** -- Clause-based handling of address access, AV/C, vendor, HDCP and reserved types.
- **[Verification and limits](#verification-and-limits)** -- Reproducible wire comparisons, timing evidence and linked-image limits.

## Contract and integration

[`aecp.h`](aecp.h) is a portable C11 API over caller-owned storage and typed
environment ports. The core has no register, mailbox, image-file, heap, thread
or operating-system dependency at run time. At compile time it reads one header
outside its own:
[`ctrl_loop.h`](../loop/ctrl_loop.h)'s table of shapes, for what a refused
attempt costs THE RETRY's round at the image's shape (`AECP_ATTEMPT_US`;
[#894's round 3 ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6878014227), item 1), and calls nothing that it or the
mailbox header it includes declares. [`aecp.c`](aecp.c), the one unit that charges
that cost, includes the table before `aecp.h` and says it charges one
(`AECP_CHARGES_ATTEMPTS`); `aecp.h` refuses a unit that says so without the table
in force, in its `#error`'s THE SHAPES words, and the AECP campaign plants both
(`attempt-charged-without-the-shapes`, `attempt-charged-before-the-shapes`). The
host suite compiles the core at its arm's interfaces' own contract, and
`test_aecp.cpp` asserts it (`MBX_N_IF == AECP_TEST_INTERFACES`), so the shape whose
costs it charges is the one its arm configures. [`aecp_image.c`](aecp_image.c) validates the
generated AEM image and exposes descriptor spans; [`aecp_entity.py`](aecp_entity.py)
uses the existing builder generators and derives capacities from their output.
Every advertised descriptor is served by READ_DESCRIPTOR. Names and scalar
changes are reflected in subsequent descriptor reads. ENTITY available_index is
observed from the current ADP owner on the ingress interface (IEEE 7.2.1 and
6.2.2.15). The application and mailbox adapters pass this observation without
copying it into the image. The fabric reference serves the image constant; the
wire fixture has no advertisements and uses zero on both sides. The composed
application test emits N advertisements and requires a subsequent read to see N.

The command owner implements entity availability, acquisition refusal and locks;
configuration, names, stream formats and information; rates and clock sources;
IDENTIFY control; START/STOP; registration; AVB information, AS path, counters,
audio mappings and dynamic information. MVU implements Milan information and
system unique ID. Other AEM commands return NOT_IMPLEMENTED, except the required
BAD_ARGUMENTS response to a solicited IDENTIFY_NOTIFICATION. The command model
consolidation remains owed while
[processor #73](https://github.com/kebag-logic/protocol-processor/issues/73)
is open.

The AEM command_type is the 15 bits after the u bit (IEEE 1722.1-2021
9.2.1.2, the AEM AECPDU format reference used by the local wire decoder).
Under #891, a command with bit 14 set is none this entity implements: it
is NOT_IMPLEMENTED with its own command_type echoed, and never taken as the
command its low 14 bits name (`Core.ACommandTypeWithBit14SetIsAnsweredAsItself`).
Only a response with u clear and command_type 3 answers an availability probe
(`Core.AProbeReplyIsCommandType3InFifteenBits`);
[`aecp_header_mutants.py`](../test/aecp_header_mutants.py) plants the 14-bit
decode at each. The all-fabric processor's
receive validator keeps 14 bits
(`protocol-processor/hdl/packet_engine/KL_pp_rx_validator.sv:452`, its bit 14
kept as a `cr` flag that nothing reads), so it dispatches such a command by its
low 14 bits; its fix is
[protocol-processor-control-plane-avb-milan#222](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/222)
(#891's decision).

Each AVB interface has its own registration table, controller liveness timers,
source MAC and transmit destination. Locks, entity configuration, descriptor
values and system ID belong to the entity. Physical observations use the
stream descriptor's AVB interface. The API accepts one or two interfaces, with
16 controller registrations per interface. This preserves the ingress contract
of [processor #69](https://github.com/kebag-logic/protocol-processor/issues/69).

Ports must return without calling a core entry point synchronously, including
on another instance. Read ports answer a snapshot or explicitly report its
absence. The start port queues work; `aecp_start_done()` is delivered from a
later loop pass. Reentry is asserted in diagnostic builds and counted/refused
otherwise.

The `applied` port says whether every change handed to `changed` has been
applied (#665). Acknowledged state is the only state a controller sees:

- **While it is false**, the lock check refuses every change before it
  changes anything. The command answers ENTITY_MISBEHAVING, carrying what its
  lock refusal reports, or ENTITY_LOCKED under another controller's lock in
  force. The MVU SET_SYSTEM_UNIQUE_ID answers ENTITY_MISBEHAVING too, with the
  `system_unique_id` in force, and NOT_IMPLEMENTED under another controller's
  lock. Reads and registrations are answered as usual.
- **False after a change of face state** (`AECP_WAITS`: LOCK_ENTITY,
  SET_CONFIGURATION, SET_STREAM_FORMAT, SET_STREAM_INFO, SET_CLOCK_SOURCE and
  SET_CONTROL), the command waits. The core undoes the change from the values
  it recorded as the command overwrote them (`aecp_keep`), keeps the SUCCESS
  response, and answers IN_PROGRESS with the values in force. If the port is
  true within `AECP_WAIT_MS` (100 ms), the command makes again the checks a
  waiting command repeats (`aecp_again`): a SET_STREAM_FORMAT's running
  check, since its STREAM_INPUT may have been bound or its STREAM_OUTPUT
  started meanwhile (#950; IEEE 1722.1-2021 7.4.9, 8.2). Passed, the change
  is done again, answered and notified. Refused, or not applied in time, it
  stays undone, and the command answers the check's status
  (STREAM_IS_RUNNING, or ENTITY_MISBEHAVING when the stream cannot be
  observed), or ENTITY_MISBEHAVING, and notifies no one. Either way the change
  is handed to `changed` again. The other commands of `AECP_WAITS` are done
  again as they were taken. The core's own notifications, probes and lock
  expiry follow the wait.
- **After a lock expires**, its release is handed to `changed`, and the lock
  holds, by its owner, for every response and read until the port is true:
  ENTITY_AVAILABLE, LOCK_ENTITY's `locked_id`, `aecp_locked` and every
  refusal report it. Its notification is sent then, and no change is taken
  before it leaves.

The final response follows the IN_PROGRESS within the 120 ms cadence, and
the command within the 240 ms deadline, of the
[service requirements](../../../../docs/reference/FR_NFR.md), the service
bound included, on the interface the command came in on. No getter answers
IN_PROGRESS.

One response remains owed through backpressure. Notifications follow
that response, exclude its requester, and advance each recipient's own sequence.
Counter notifications are limited per descriptor from the latest recipient's
completed transmission. Under the [2026-10-12 #726 ruling](https://github.com/kebag-logic/milan-fpga/issues/726#issuecomment-6125741685),
FRAMES_TX/RX snapshots carry per-AVTPDU 32-bit totals.
TX resets at talker start; RX resets on not-bound to bound and retains unbind totals.
The observation port supplies those values; the protocol core does not recount packets.
Every counter update, including healthy traffic, must call `aecp_changed()` with the COUNTERS event (bit 3, value 8).
The [gap check](../../../../tb/verilator/milan_dp/stream_counter_f5.py)
uses this unchanged core and mailbox adapter, two registered recipients,
and a two-millisecond transmit stall at both descriptor shapes.
See the [counter evidence](../../../../docs/testing/726_STREAM_COUNTERS.md) for measurements.
Milan 5.4.5.2 Table 5.22 remains the notification rate limit.
A STREAM_OUTPUT's GET_STREAM_INFO event (STREAM_INFO, bit 0) comes from SRP on the split (#936).
SRP records each change of a source's Talker declaration: a declaration, a withdrawal,
a type swapped in place, or another VID. The application bridge (`ctrl_app_aecp.c`) raises it.
Its planted defects are [`aecp_notice_mutants.py`](../test/aecp_notice_mutants.py)'s.
The [SRP README](../srp/README.md) states the rule, as Table 5.22 and IEEE 7.5.2 require it.
The bridge also answers what the split datapath's face cannot of a STREAM_OUTPUT it reports declaring (#943;
Milan v1.2 5.4.2.10.2, Tables 5.8, 5.11 and 5.12), in every response and notice.
Its `stream_dest_mac` is the Talker's MAAP address, the ACMP source port's that PROBE_TX_RESPONSE carries.
REGISTERING (`flags_ex`) is set while SRP registers a matching Listener on the output's interface, of any declaration.
REGISTERING_FAILED (`0x00000040`) is set while that Listener is Asking Failed. Undeclared, all three read 0, as the fabric answers.
A brief observation, a running check's, stays the face's, and an output map edit's check of its stream is one (`aecp_maps.c`, `idle`).
Each change of that Listener's registration, a Listener Ready, Ready Failed or Asking Failed appearing, replacing another or going, is the output's GET_STREAM_INFO notice to every registered controller (#957; Milan v1.2 5.4.5.2, Table 5.22), raised from SRP's record as a Talker declaration's is ([SRP](../srp/README.md)).
`AppOutputs` tests every output of the 1x1 and 8x8 shapes; [`aecp_output_mutants.py`](../test/aecp_output_mutants.py) and [`aecp_registration_mutants.py`](../test/aecp_registration_mutants.py) plant their defects.
Controller probes use a 30-60 s monitor interval,
250 ms retry and eventual targeted deregistration. Locks expire after 60 s.

The guard covers every public protocol and saved-state input.
It is shared across AECP instances on the event loop.
Queries refuse without writing output parameters.
Initialization checks before touching potentially uninitialized destination storage.
Its refusal increments the active caller's counter; others increment the destination's.
The diagnostic build defines `CTRL_REENTRY_ASSERT`.

Unavailable notification snapshots retain their event and retry after 1, 2, 4, then every 8 ms (`AECP_RETRY_MAX_MS`, #665).
The first failure of a round schedules the next round; a delivered notice resets the wait.
Solicited responses never wait on a retry, so their 240 ms bound (IEEE 1722.1-2021 9.3.2.6) is untouched.
Other eligible snapshots continue during that wait.
The retry timer permits the event loop to sleep.
A notice is deferrable work (THE RETRY in [`ctrl_loop.h`](../loop/ctrl_loop.h), #665): with `aecp.retry_hold` set, as the adapter sets it, `aecp_poll` and the timer's sink build no notice, hold a due retry, arm no timer for it and report it owed, and only `aecp_retry` builds or tries one, never beside a backlog's records or a centisecond.
The event loop calls it in a pass that took no input and dispatched no centisecond, or once `aecp_retry_aged` reports a notice waiting and the pace the round before it set has passed in a tier-2 slice of a pass given whole, after an aged step or a build, only once tier 1's and SRP's records are served (THE TIERS in [`ctrl_loop.h`](../loop/ctrl_loop.h), #894); beside held work a round is a queue's first notice alone, tier 1's (`retry_first`, set again only once that round's notice is sent).
A round spends what its pass has left of THE SHARE at `AECP_ROUND_COLD_US` once, `AECP_NOTICE_US` a notice and `AECP_ATTEMPT_US` a refused attempt, and starts no attempt with less than a notice's time left (`aecp.c`, `scan`), so it puts no pass over the share.
The first two are the line over every round the CPU budget harness measured, plus 5 %, and the harness fails any round dearer than its notices and refused attempts at those costs ([`round_grade.py`](../../../../tb/verilator/ctrl_service_budget/round_grade.py)).
A round's cold start and a refused attempt are stated for each shape (THE SHAPES in [`ctrl_loop.h`](../loop/ctrl_loop.h)), never by the interface count: 85 and 34 us at 1x1/1if, 185 and 34 us at both two-interface shapes, and at 8x8/1if 165 and 25 us, the line over its rounds measured plus 5 % ([#894's round 3 ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6878014227), item 1).
A round tries each port once, `AECP_ROUND_PORTS` at most: a port is a window read, which answers for all it serves or for none, so what a refusal skipped stays due and the next round tries the next of them.
While records wait a round takes `AECP_ROUND_YIELD_NOTICES`, its first `AECP_ROUND_YIELDS` rounds beside records.
So once the port answers, its notice is built at its next retry, within `AECP_RETRY_MAX_MS`, under any input.
A datapath reset can leave `AECP_NOTICES_MOST` notices pending at once, each kept in its descriptor's event, so none is dropped. At one interface it is the image's own descriptors' count, which the shape header states (`srp_entity.py`: 12 at 1x1/1if, 40 at 8x8/1if; [#894's round 2 ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6871343905), item (b)(iv)), and at two 40, the 8x8's; a build whose descriptors hold more fails (`aecp_mbx.c`). The first is committed within `AECP_QUEUED_FIRST_MS` of its port's answer, 20 ms at 1x1/1if and 22 ms at 8x8/2if, and every notice queued behind it within `AECP_QUEUED_MS`, 140 ms at 1x1/1if (`queued_bound.py`'s rule, the built design's row rounded up to the next 5 ms and never over 140, for the row's 136.65 ms by every source at the slice rule's 900 us, [#895's ruling of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6892130675), item 1; 135 ms on AECP's REBOOT's merge on #894's head, its row 134.74 ms by every source, #871; 130 ms on #894's head, decision D's 125 ms rounded up from its row after #908's cuts by [#894's amendment of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6862465874) to its contingent ruling, item 2), 130 ms at 8x8/1if, and 62 ms at 8x8/2if, stated for each shape (THE SHAPES, `ctrl_loop.h`, `CTRL_LOOP_QUEUED_MS`), never by the interface count, so 1x1/1if's figure is never 8x8/1if's ([FR_NFR.md 3.4.1](../../../../docs/reference/FR_NFR.md#341-control-service-budget-and-normative-timing)). Under THE TIERS these are rows by every source ([`rows_tiers.py`](../../../../tb/verilator/ctrl_service_budget/rows_tiers.py)), held at 1x1/1if by the flip check ([`flip_grade.py`](../../../../tb/verilator/ctrl_service_budget/flip_grade.py)); at 8x8/2if the stated figures stand, and its rows by every source are reported, not held, by the [owner's decision of 2026-11-12](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6814835849), owed to #872.
`aecp_retry` waits, and `aecp_retry_aged` reports nothing, while a response or notice is owed, the owed-notice queue holds one, a command waits on its apply, or a START/STOP is pending, as `aecp_poll` sends or answers those first.

**The owed-notice queue** (#894; IEEE 1722.1-2021 7.5.2 and 9.3.5.4, Milan v1.2 5.4.5.1 and 5.4.5.2).
With `cfg.owed` and `cfg.owed_slots` set, a command whose notice fits a slot (`AECP_OWED_BYTES`) commits its response in the record's turn and queues the notice with its requester (`owe`), so `aecp_ready` takes the next record while the notice is owed; it is false while every slot holds one.
`aecp_poll` sends the queue's oldest notice, one a poll and after any response, before the response buffer's own; a notice longer than a slot stays in the response buffer behind the queue, as every notice stood before the queue.
A slot holds the largest legal AECPDU, 550 octets (a control_data_length of 524, IEEE 1722.1-2021 9.2.2.6), rounded up to 552, so every legal command's notice is queued (#894, the [owner's decision of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6843318273), option A); `Queued.ABurstOfTheLargestLegalNoticesIsQueued` takes the AECP burst of 16 such commands with no poll between them.
A longer notice is a command past that length that the core still answers (up to `AECP_MAP_PAGE` mappings).
So the notices go out in the order their commands were taken, each recipient's sequence_id one on per notice, and each after the response of the command that caused it (Milan v1.2 5.4.5.2). The queue changes only when the next record is taken: what each notice holds and whom it goes to are as before, and a command that waits on its apply (`AECP_WAITS`) or a START/STOP keeps its notice in the response buffer.
`AECP_MBX_OWED_SLOTS` is the AECP burst at 1x1/1if; 8x8/2if's sram has no room for the slots, so AECP holds its next record behind an owed notice there, as before.
An integrator gives the queue its operations (`cfg.queue`, `aecp_owed_queue`) with its slots, and `aecp_init` refuses slots without them; where `AECP_MBX_OWED_SLOTS` is 0 it names neither, so the image links none of the queue's code (`--gc-sections`).
`Queued.*` in [`test_aecp.cpp`](../test/test_aecp.cpp) and [`aecp_owed_notices.feature`](../../../../tests/features/aecp_owed_notices.feature) cover two controllers' back-to-back state-changing commands; [`aecp_owed_mutants.py`](../test/aecp_owed_mutants.py) plants a defect against each condition.
A notice goes to every recipient through the fan port, whose record mover is still reading one frame as the next recipient's is written, and one completion stands for the whole fan-out.
The notice is built once; each recipient's frame is only addressed, its destination MAC, its interface's source MAC, its controller_entity_id and its own sequence_id written in place, and the walk steps through each interface's used registrations by their mask (`aecp.c`, `fan_out` and `address`; #665, IEEE 1722.1-2021 7.5.2, Milan v1.2 5.4.5.1).
Backpressure retains the completed snapshot and its remaining recipients.
A frame the fan port reports lost, its record mover's move having failed (`AECP_FAN_LOST`, from the fan after it or from `fan_end` for the last; `mbx.h`), is owed the same way: the notice resumes at that frame's recipient, at the sequence_id it did not have, and no completion is kept for a lost last frame (#665).
A refusal is not a loss: `AECP_FAN_REFUSED` means the frame before it was delivered, so a ring with no room for a frame resumes the notice at that frame's recipient, not the one before, and a queue with no room for the completion leaves the notice owed past its last recipient, with no frame sent again.
`fan_end` keeps the completion only for a walk that reached its last recipient (its `whole`): a walk left owed at a recipient, lost or refused there, keeps none, and the resumed walk's end keeps the notice's one completion, so a counter notice's holdoff starts when its last frame leaves (#665; Milan v1.2 5.4.5.2).
The event scans walk only the events holding a notice or a retry, linked in descriptor order through their rows (`aecp.live`), and the registry scans visit only the used registrations (`aecp.used`), so a record's pass no longer walks every descriptor (#665).
`aecp_open` relinks every row, so what was set before the open is seen.
`aecp_find` answers from an index of the model's keys that `aecp_init` builds (`aecp.runs`, `aecp_index`): a configuration's descriptors of one type, held as one run from index 0, are found at their position, and a key outside the indexed configurations and types of IEEE 1722.1-2021 Table 7-1, or placed otherwise, is scanned for as before (#665). The firmware never changes a key after `aecp_init`; the self-test's cases that do rebuild the index with the change, and its fixture fails any case that leaves `aecp_find` answering differently from a scan.

[`aecp_mbx.c`](aecp_mbx.c) attaches the AECP channel, one timer slot and THE RETRY's client with its pace, and is refused when the loop already has one. Accepted
TX_HEAD publication and completed TX_TAIL retirement are separate events. The
adapter retains completion cookies until the final frame words retire and reads
the clock then. A stale clock observation cannot move the completion time back.

[`ctrl_app_aecp.h`](../app/ctrl_app_aecp.h) composes the owner with the existing
application without changing its default entry point. The platform supplies the
physical observation/apply ports and static descriptor, map and event storage.
Boot in this order: generate/load the model, compose AECP, initialize its NVM
adapter, boot/service the saved-state store, settle restored values and maps,
then open AECP and attach SRP. The bridge restores the combined channel filter
and interrupts after SRP attaches. Its poll service forwards ACMP bindings,
START/STOP, persistence and deferred notifications. An UNBIND_RX response must
be accepted before the corresponding MEDIA_UNLOCKED notification is eligible
([#653](https://github.com/kebag-logic/milan-fpga/issues/653)). START/STOP
applies through `acmp_set_started`, which writes the sink's started level to
the mailbox's [publication block](../../../../docs/design/MAILBOX_SPLIT.md#the-publication-block)
before it returns; the response leaves on a later pass (#665).

[`aecp_face.c`](aecp_face.c) answers the physical observation and apply ports
on contract 2.3's [face block](../../../../docs/design/MAILBOX_SPLIT.md#the-processors-other-faces)
(#665). `changed` writes each setting the core changed into the block of every
interface it concerns, a stream's on the interface its descriptor names. It
then commits the block and waits at most `MBX_FACE_ACK_CYCLES` for the
datapath's acknowledgement before the port returns. `applied` is false while
any interface holds a commit not yet acknowledged or owes a publication, so
the response that promises a setting leaves only after its acknowledgement. A
lock's expiry is published the same way, through `AECP_CHANGE_LOCK`, before
its notification. `counters`, `stream`, `avb` and `format` read through the
windows, each read bounded; one with no answer fails its port. `random` and
`path` stay the platform's.

`edit` is the datapath's map store
([#923](https://github.com/kebag-logic/milan-fpga/issues/923)). An ADD or
REMOVE_AUDIO_MAPPINGS the core accepts reaches it before the core's map
moves: one transaction of the mappings that change the map, each once, in
command order. The face runs the release processor's walk on interface 0's
`EDIT` window, the one store the render reads: begin, validate each record,
begin the commit, commit each record, finish. A refused begin answers
NOT_SUPPORTED, a refused record or commit-begin BAD_ARGUMENTS, and a beat with
no answer before the commit is reserved ENTITY_MISBEHAVING; each aborts, and
the core then changes nothing and answers that status (Milan v1.2 5.4.2.27,
5.4.2.28). An accepted commit-begin reserves the commit, so the beats after it
never refuse: the release's engine has each record's commit and the finish
complete without back-pressure (`KL_aecp_engine.sv`, the transaction face). A
commit or finish with no answer within the window's bound has therefore been
taken and only its reply is lost: the face counts it (`unanswered`), goes on
with the next record, and the edit stands in the store as in the core's map.
Delivery loss after the commit-begin is outside that contract and has no
recovery here. `EDIT_REQ` is written once a transaction and each beat writes
only what moves (`mbx_win_ask`). The store's edit face waits from reset until
the restore's terminal and its boot sweep, so a begin with no answer is asked
once more. So GET_AUDIO_MAP, the format verdict's survival check and the
render all read the same mappings after every command. The port is optional:
an integrator with no store of its own names none, and the core's map is then
the only one.

`ctrl_app_open_aecp()` commits the restored maps the same way, after the
acknowledged publication that carries the restore's terminal and the restored
formats and before AECP opens (`aecp_restore_commit`). The store then holds
each dynamic port's reset set as the restored formats clip it, so each port of
the configuration in force whose map differs has that set removed, and, every
removal done, its own set added: a stream channel one output port gave up and
another took is free when the taker's set is added (Milan v1.2 5.3.10.1). A
port the store refuses keeps what the store holds: its reset set where the
removal is refused, else its reset set added back, or none where that is
refused too. SET_CONFIGURATION moves no map: maps are a configuration's, and
every shipped model has one.

`ctrl_app_aecp_attach_face()` hands the face the saved-state store's status
before AECP opens and on every change, and turns the face block's events into
the core's notifications. `ctrl_app_open_aecp()` publishes every setting with
`F_CTRL.READY` and opens AECP only once every interface has acknowledged that
publication; otherwise it opens nothing and returns false. A commit the
datapath has not acknowledged leaves its interface owed and the loop awake
until a poll publishes it whole; until then every state-changing command is
refused.

REBOOT (IEEE 1722.1-2021 7.4.43; [#871](https://github.com/kebag-logic/milan-fpga/issues/871))
is answered only where `aecp_config.reboot` says the platform resets the
entity; elsewhere it is NOT_IMPLEMENTED. The routes are the processor's, in
its order. A command shorter than Figure 7-68's four bytes is BAD_ARGUMENTS,
another type NOT_SUPPORTED (no MEMORY_OBJECT firmware image exists) and
another ENTITY index NO_SUCH_DESCRIPTOR. Another controller's lock is
ENTITY_LOCKED (7.4.43.2), and a change the platform has not applied
ENTITY_MISBEHAVING. A SUCCESS is notified to every other registered
controller (7.5.2; Milan v1.2 5.4.5.2). From it no command is taken and no
probe or notification is started, by the poll or by THE RETRY's round, and
`aecp_reboot_accepted` is true: the platform then takes no received frame of
any channel, as the processor's top discards every frame from its SUCCESS
(REQ-FWX-001). `aecp_reboot_due` turns true once the owed-notice queue is
empty and every frame owed has completed, the REBOOT's last; the platform
then sends ENTITY_DEPARTING and nothing else, and resets
([plat](../plat/README.md#the-ports)).

[`aecp_state.c`](aecp_state.c), [`aecp_maps.c`](aecp_maps.c) and
[`aecp_nvm.c`](aecp_nvm.c) implement
[#637](https://github.com/kebag-logic/milan-fpga/issues/637). Saved scalars use
the live validators. A saved map is accepted atomically or refused as a whole.
Absent maps start from generated identity defaults, clipped to a restored input
format. A refused saved map retains the default map and rolls its input format
back when required to preserve that map. An emptied map is saved as a framed
record whose entries are all UNUSED, never as an erased record, so an empty list
and a non-default one each come back across the store's power cycle
([#763](https://github.com/kebag-logic/milan-fpga/issues/763); Milan v1.2
5.3.9.1, 5.3.10.1). Live format changes cannot orphan
existing mappings. Map partitioning follows advertised geometry and output
stream/channel ownership is global across output ports. An ADD or
REMOVE_AUDIO_MAPPINGS decodes each mapping once and holds it in a table by its
key, a slot a key, so its mappings, its port's map and every other output
port's map are each one pass of lookups
([#904](https://github.com/kebag-logic/milan-fpga/issues/904)). Its work is
linear in its mappings and the rows it reads, refused or not ([#894's egress
ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6867990126),
item 3): a mapping its port's geometry refuses ends the table, as an ADD's
earlier conflict does, since its own turn refuses the edit; a REMOVE's other
values of a key are linked from the key's first, so no lookup walks a run of
one key's values; and a key's slot is its position in the port's key domain
([#894's ruling of 2026-11-14](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6870437042),
item 1): its stream or cluster times the most channels a key's stream or
cluster has, plus its channel, so no two keys share one at any geometry the
builder accepts. The domain is the build's shape, which
[`aecp_shape.py`](aecp_shape.py) reads from the image's descriptors
(`key_domain`, `AECP_ENTITY_KEY_*` in `aecp_entity_gen.h`): at an output port
every STREAM_OUTPUT and the channels of each format it advertises, at an input
port each of its clusters and its channels. A static assertion holds the
table's declared slots to every position the index forms, the most streams or
clusters times the most channels, so a table that would overflow is refused at
compile time (the AECP campaign's `map-table-each-direction-alone` plants one).
Apart from that bound, the table keeps at least the 256 slots it held before, a
layout choice ([#909](https://github.com/kebag-logic/milan-fpga/issues/909)):
the edit's stack frame stays where every measured cost was taken (the domain's
64 slots at 1x1/1if move it 192 B and the largest legal command's record from
91,625 CPU cycles to 98,720, by the data cache). A mapping its port's geometry refuses is refused at its
turn as before, and so is one whose key lies outside the domain, which no
format or cluster of the build lets a legal mapping do, so no such key forms
an index; a map row outside it holds no mapping's key. Each mapping's checks
still run in its turn, an output mapping's port read first, so an edit
answers, changes its map and reads the port as its pairwise definition does:
`Core.MapEditsAreTheirDefinitionRowForRow` holds it to that definition over
seeded edits; `Core.EveryAcceptedMapKeyIsItsOwn` adds and removes every key a
port accepts, in commands of 63 mappings, and `Core.EveryKeyOfTheDomainIsItsOwn`
every position of the domain, each key held as its own;
`Core.MapKeysOutsideTheDomainAreRefusedAtTheirTurn` holds the domain's edge;
and `Core.MapEditWorkIsLinearInItsMappings`, in a work arm that counts each
slot and held mapping a lookup visits (`AECP_MAP_WORK`), holds the collision
and conflict cases of 8, 16, 32 and 63 mappings to twice their mappings and
rows, under n(n+1)/2. The work arm also runs `Core.EveryAcceptedMapKeyIsItsOwn`
at every checked-in configuration and at two wider geometries the builder
accepts, 16 talkers of 4 channels and 16 of up to 32
([`aecp_arms.py`](../test/aecp_arms.py), `KEY_GEOMETRIES`), each edit within
twice its mappings and rows. [`aecp_map_mutants.py`](../test/aecp_map_mutants.py)
plants a defect in each pass, indices that collide, a domain one channel
wide and a table smaller than the domain, which the build refuses, and a walk
of a key's values and a scan of the table, which change no
outcome and only the count refuses. A one-row edit's record is cut to what its
mappings read ([#894's round 11](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6878230332)):
the edit clears only the domain's slots, and each mapping's link, marks and
occurrences at its turn in the table; a REMOVE looks up only the rows of its
port's map from the first equal to a held mapping to one past the last, which
its FOUND pass holds, keeping the rows before in place and moving those after
down; and a mapping is copied a coordinate at a time, never by a call of
`memcpy`. `Core.MapEditWorkReadsOnlyWhatItCleared` starts each of the work
arm's edits from the table an earlier one left (`stale`, in that arm alone),
`Core.MapCommandsEchoTheirDescriptorAndPage` holds the commands' echo of their
descriptor and page, and the plant table plants each. An edit that is checked paces AECP's next record
(THE PACE, `aecp_mbx.h`): the core stamps the edit's time, and the adapter's
rx-ready gate holds the channel's next record in its ring, never dropped,
until `AECP_PACE_MS` after it, by the core's clock, which each pass's poll
moves on. `Mailbox.AnEditHoldsTheNextRecordForThePaceAndDropsNone` holds the
pace, and the same plant table plants a defect in it. SET_CONFIGURATION's
record is cut to what it uses ([#894's ruling of 2026-11-14](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6883864236)):
its running check still observes every stream of the configuration in force,
first, but briefly (`aecp_stream_info.brief`): bound and running are all it
uses, so the face reads one GSI word a stream, selector 0, the proof that its
window answers, where it read six. An input bound or an output streaming still
answers STREAM_IS_RUNNING, a SET naming the index in force included, and an
observation the window does not answer still ENTITY_MISBEHAVING (Milan v1.2
5.4.2.5; IEEE 1722.1-2021 7.4.7). Its change names whether the index moved
(`changed`'s index, 1 or 0), and the face writes the configuration's stream
entries only then: a SET naming the index in force, the first of which sets
its override, commits the settings alone. Statuses, their order and the notify
rule are unchanged. An accepted SET_CONFIGURATION costs a paced record's, so
it is paced as a checked edit is: the core stamps its time.
`Core.TheRunningCheckObservesEveryStreamBriefly`,
`Core.AConfigurationChangeNamesWhetherItsIndexMoved`,
`Face.TheRunningCheckReadsOneWindowWordAStream`,
`Face.OnlyAMovedConfigurationIndexWritesTheStreamEntries` and
`Mailbox.AnAcceptedConfigurationHoldsTheNextRecordForThePace` hold each, and
[`aecp_configuration_mutants.py`](../test/aecp_configuration_mutants.py)
plants a defect in each. An accepted default-valued
SET still establishes a persistent override. Store dirty marks are queued for
later polling. The reserved system-ID/media-clock-reference saved spans remain
erased; system unique ID is volatile until a record-format decision is made.

## Non-AEM message contract

| Message type | Decision and clause | Reference wire difference |
|---|---|---|
| AA_COMMAND (2) | AA_RESPONSE / NOT_IMPLEMENTED; IEEE 9.4.4/9.4.5. Type-specific body is retained. | None. |
| AVC_COMMAND (4) | AVC_RESPONSE / NOT_IMPLEMENTED; IEEE 9.5.4/9.5.5. Type-specific body is retained. | None. |
| VENDOR_UNIQUE_COMMAND (6) | Milan MVU commands as above; other protocols/commands return NOT_IMPLEMENTED under IEEE 9.6.4. | System-ID difference recorded below. |
| HDCP_APM_COMMAND (8) | HDCP_APM_RESPONSE / NOT_IMPLEMENTED with zero data length, preserved sequence, flags and fragment offset; IEEE 9.7.4. | The reference echoes the HDCP data and length; the core sends no HDCP data. |
| Reserved (10, 12), EXTENDED_COMMAND (14) | Ignore: IEEE Table 9-1 and 9.2.2.4 assign no defined protocol handling to these values. | The reference returns an odd message type with status 1; the core emits nothing. |
| Response types | Ignore unsolicited responses, except matching AEM availability responses (IEEE 9.3.2.5). | No additional response generated. |

`Core.NonAemMessageTypesFollowTheirOwnContracts` checks these decisions,
including the complete HDCP fixed header, transmit stalls and both interfaces.
No reserved message type is interpreted as an AEM command.

## Verification and limits

The [firmware bank](../test/test_ctrl_firmware.py) includes the composed AECP
tests at one and two interfaces, all five generated shapes and the reentry
guard. `Inputs.*` runs at every tracked configuration (#584; Milan v1.2
5.3.3.8): each STREAM_PORT_INPUT its AUDIO_UNITs list owns a mono AUDIO_CLUSTER
and no AUDIO_MAP as READ_DESCRIPTOR serves it, and takes a REMOVE_AUDIO_MAPPINGS
of a non-empty list; [`aecp_input_mutants.py`](../test/aecp_input_mutants.py)
plants a headless input port on the wire and a REMOVE that keeps its rows. [`aecp_mutants.py`](../test/aecp_mutants.py) names every test and requires
each source defect to fail its named assertion in a completed run; it appends the
descriptor index's and the event and registration lists' defects from
[`aecp_index_mutants.py`](../test/aecp_index_mutants.py), THE RETRY's from
[`aecp_retry_mutants.py`](../test/aecp_retry_mutants.py) (#665), and GET_AS_PATH's
read through the face from [`aecp_face_mutants.py`](../test/aecp_face_mutants.py)
(#897). It plants into
a copy of this tree and of the saved-state store beside it, so a store defect that
reads an all-UNUSED map payload as erased is graded against the AECP owner's
power-cycle test, which no store suite catches (#763). The full
[coverage gate](../../gtest/README.md) measures the eight new production files,
and since contract 2.3 `aecp_face.c`, at 100% lines and branches without a new
exclusion. The face's 59 defects each fail a named `Core`, `Face`,
`FaceLatency`, `AppFace` or `AppFaceUnacknowledged` assertion:

- a setting written after its response or in the wrong field;
- a sink's format skipped;
- a commit not waited for;
- a lock change or expiry unpublished;
- an output that never streams;
- `READY` never published or published before open;
- a stream setting on every interface;
- a short descriptor trusted;
- a window read past or slower than its bound;
- the store's status after open, or `CLOSED` not a failure;
- a full sink table ignored;
- an owed commit that lets the loop sleep;
- a counter-change event missed;
- the saved state's format restore reading the verdict's survival bit
  against the map store's reset set before the open, or not reading it once
  open ([REQUIREMENTS.md](../../../../REQUIREMENTS.md), the persisted inventory).

The rest cover the acknowledgement:

- a change taken while one is not applied, or before an expiry is notified;
  its refusal reporting the request, or reported as a lock;
- a change of face state that does not wait (LOCK_ENTITY, SET_STREAM_INFO),
  is not undone, or whose IN_PROGRESS reports the request;
- its record missing a value, an override or a byte, or too short for
  LOCK_ENTITY;
- a wait that never ends, or ends early;
- a change not done again once applied; a success not notified; a failure
  notified, reporting the request, or not given to the face; a final response
  that forgets its requester;
- a waiting SET_STREAM_FORMAT done again without its running check, with
  another command's check instead, an input judged by its streaming, or a
  stream it cannot observe taken; its refusal done again, notified, or
  answered ENTITY_MISBEHAVING (#950);
- a lock expiry inside a wait, notified unapplied, or never notified once late;
- an expired lock read as released, or its owner dropped, before its release
  is applied, by ENTITY_AVAILABLE, `aecp_locked` or a refusal to another
  controller, or its owner kept once it is notified;
- SET_SYSTEM_UNIQUE_ID refused NOT_IMPLEMENTED while a change waits;
- a final response sent on the last interface a command came in on, not its
  own, or later than 120 ms after its IN_PROGRESS with the service bound
  (`AECP_WAIT_MS` at 115 or 130 ms);
- a face that never reports a change unapplied, counts an owed or a held
  interface as applied, counts owed while a change waits, publishes while a
  change waits, or writes into a held block;
- AECP opened, or the face's open reported acknowledged, before the initial
  publication is acknowledged.

[`aecp_wire.py`](../test/aecp_wire.py) builds unchanged processor RTL in scratch,
feeds the same commands to that model and the portable core, and independently
grades the resulting bytes. The single-interface reference is
`2ad2f845dd583f8310075fa2380cb60a04fd091a`, the processor pin when F5 was
measured; #708 later moved the pin, so its command takes a checkout of that
revision. The two-interface reference is the merged #69 revision
`c9f74b6866a63dd3c0e4534724bfc07a86ad142b`.
Both source inventories are content-pinned. The core is built with the
[TSN stack](../README.md#the-tsn-stack-submodule)'s wire layer, whose pin check
runs first (`--stack`, the submodule by default). The wrapper's name capacity follows
the generated shape. Only the bench's external observation/format/map providers
are adapted to that shape. A generated verification-only second sampling rate
exercises a real rate change. No product configuration or RTL is edited.

```sh
python3 -B sw/firmware/ctrl/test/aecp_wire.py --reference "$PROCESSOR_F5_REFERENCE" \
  --interfaces 1 --output "$F5_SCRATCH/wire-one" --verilator "$PINNED_VERILATOR"
python3 -B sw/firmware/ctrl/test/aecp_wire.py --reference "$PROCESSOR_69_REFERENCE" \
  --interfaces 2 --output "$F5_SCRATCH/wire-two" --verilator "$PINNED_VERILATOR"
```

`--every` runs both, each against its pinned revision, whose tree it takes
from the `protocol-processor` submodule's own objects without changing the
submodule; a revision the submodule does not hold is refused by name. The
[TSN stack boundary](../README.md#the-tsn-stack-submodule) runs it this way,
so it judges what both configurations compile:

```sh
python3 -B sw/firmware/ctrl/test/aecp_wire.py --every --output "$F5_SCRATCH/wire" \
  --verilator "$PINNED_VERILATOR"
```

Each ingress grades every generated descriptor, the implemented command set and
every mandatory notification type, including lock expiry, controller departure
and START/STOP. The two-interface case also registers the same controller on both
interfaces, removes one registration, and checks the remaining notification and
firmware egress index. The processor wrapper exposes ingress but no egress index;
its wire count proves registration isolation, not a physical dual-port output.
Sequences are checked independently before comparing payloads. Eleven planted
observation defects prove the oracle rejects missing records, altered payloads,
lengths, status, sequences, extra frames and requested-latency echo without a
latency sub-command. That request uses a different value from the stored latency.
No-subcommand refusals cover flags 0, 4, 8 and 12.
Stream Inputs return NOT_SUPPORTED (Milan 5.4.2.9).
Streaming outputs return STREAM_IS_RUNNING (Milan 5.4.2.9; IEEE 7.4.15.2).
The wire fixture establishes streaming through PROBE_TX and Listener Ready.
It observes streaming before sending the refused commands.
Controls replace each refusal with success and remove each case.
Each control must produce its named refusal or census diagnostic.

| Observed difference | Clause and disposition |
|---|---|
| Root descriptor reads ignore the received configuration index; the reference refuses nonzero indices. | IEEE 7.4.5.1/2 requires ignoring it and responding with zero. |
| SET_STREAM_INFO returns current fields; the reference echoes the command. The core also accepts no sub-command and ignores SAVED_STATE/STREAMING_WAIT. | IEEE 7.4.15.1 defines current fields and ignored flags. Milan 5.4.2.9 echoes requested latency on success only when MSRP_ACC_LAT_VALID is set. Without it, the response reports current latency; stored latency, saved override and change notifications remain unchanged. Unsupported sub-commands still fail atomically. |
| The reference refuses SET/GET_SYSTEM_UNIQUE_ID; the core implements both. | Milan 5.4.4.2/3 require these commands. |
| The first default-valued format/rate SET creates a saved override and notifies in the core; the reference emits no notification. | Milan 5.4.5.2 associates notification with a state change. Persistent override intent is state; repeat identical SETs do not notify again. |
| Both emit START/STOP responses and their command notifications, but only the core emits the additional GET_STREAM_INFO notice for changed started state. | Milan 5.4.5.2 Table 5.22 requires this notice; IEEE 7.5.2 covers the command notification. |
| An unlock notification uses flag 1 in the core and flag 0 in the reference. | IEEE 7.4.2.1 permits these flag alternatives; the owner is zero in both. |

The service tests count mailbox accesses from one original arrival/due time,
including fanout, stalls and deferred failure, then add fixed CPU/observation
allowances. The measured endpoint is response acceptance by the transmit ring.
They compare against IEEE 9.3.2.6 and Milan 5.4.3.4's 240 ms response timeout
and the 20 ms local service bound. The HDCP refusal path also checks the
15 ms response deadline from IEEE 9.7.2.7. START/STOP failure is due at 8 ms to leave
service and clock-quantization allowance. These are desk bounds using explicit
100 ns access/observation and 1 ms CPU allowances. Target calibration, complete
call-chain stack bounds and physical timing remain integration obligations.

[`ctrl_srp_image.py --with-aecp`](../test/ctrl_srp_image.py) links the complete
F0-F5/F1 composition at shipping/largest shapes and one/two interfaces. The
fixture retains saved-state restore and application service, and since
contract 2.3 answers the physical observation and apply ports through the
face (`aecp_face.c`), GET_AS_PATH's through the GSI window too (#897).
It is a size/ABI fixture, not a board image. The revised F5 budget is 224 KB
([ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6081705916)).
The later default flip still requires routed memory fit and the owner's reserve.
