// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// ctrl_loop.h - the bare-metal event loop of the control-plane firmware
// (#665 lane F0; the owner directive of 2026-10-05: no OS, no heap, static
// pools, one event loop).
//
// One loop, one thread, no OS service. Everything a module needs is bound
// before ctrl_loop_open: an RX handler per channel, any number of event
// sinks, the centisecond consumers and the polls, each in a fixed table sized
// below.
//
// THE PASS, in this order (the events-first ruling on PR #668):
//   1. events: at most CTRL_LOOP_EVENTS_PER_PASS records, in ring order, each
//      to every sink; a TICK record's centiseconds go to the centisecond
//      consumers, at most CTRL_LOOP_TICKS_PER_PASS per pass, the rest carried
//      to the next pass;
//   2. tier 1's receive rings (THE TIERS): its first channel, then each other
//      bound channel, each pass starting one channel on, at most
//      CTRL_LOOP_RX_PER_PASS records, each to its handler, then what the pass
//      has left to the records still waiting, one a channel in turn;
//   3. tier 2: THE DRAIN's channel, in one slice, once tier 1 holds no record
//      it would take;
//   4. polls: every module once; a poll returns true while its module still
//      owes output (a frame its transmit ring had no room for).
// A pass that handled anything, or after which output or centiseconds are
// still owed, is followed by the next pass at once. Only a pass that handled
// nothing and owes nothing sleeps in mbx_hal_wait(), and everything it then
// waits for raises the mailbox interrupt (an RX level, the event level), so
// no owed frame waits on a wake that never comes.
//
// THE BOUND. An event is taken by pass CTRL_LOOP_EVT_PASSES, and a record of a
// tier-1 channel by pass CTRL_LOOP_RX_PASSES(rx_words) of the passes that serve
// its tier (THE TIERS), and one pass later for each pass among them that
// dispatches a centisecond, which takes CTRL_LOOP_RX_PER_TICK_PASS records of
// a channel (THE TICK), counted from the first pass that starts after the
// fabric posted it, and the module's response is committed in the pass that
// takes it (A3 says when it is not). A pass given whole (THE STEP, THE RETRY,
// THE TRANSMIT) takes no input and is not counted: it costs the input the
// step's, the round's or the build's time, and it holds no more than THE
// SHARE, a round or a build no more than a slice. At most CTRL_LOOP_WHOLE_RUN
// stand in a row, and one between two ordinary passes while an event or a
// record of THE DRAIN's channel waits, while a tier-1 record is held, or while
// records wait and the client yields. A record of THE DRAIN's channel is
// tier 2's: the rows by every source bound it (THE TIERS). A pass costs at
// most the budgets below times the modules' stated costs. That holds under
// four assumptions:
//   A1 backlog: at most a full event ring (CTRL_LOOP_EVT_BACKLOG records,
//      the ring holds no more) and at most a full receive ring per channel
//      (CTRL_LOOP_RX_BACKLOG records: the smallest record the filter passes
//      is two header words and a frame that reaches the subtype byte, 15
//      bytes in 4 words);
//   A2 callbacks: a sink, a handler, a centisecond consumer and a poll each
//      cost at most the accesses its module states (adp_mbx.h for ADP) and
//      none waits on the fabric;
//   A3 transmit room: a response finds room in its transmit ring, and its
//      module owes no frame ahead of it. When it does not, its module owes
//      it and the loop keeps passing; a poll sends one owed frame per pass
//      and interface, oldest first. A response with k frames owed ahead of
//      it is committed in pass k + 1 counted from the first pass that starts
//      after the merge frees the room, and not before the pass that takes
//      its input. A module bounds k and states the figure (adp_mbx.h, owed
//      frames: k <= 2 for ADP);
//   A4 bus: the bound counts mailbox accesses. Time is that count times the
//      platform's cost per access, which this lane has not measured.
// A protocol composes its own figures from these (ADP_MBX_PASS_MAX).
//
// THE SHARE (#665, #397's one-hart rule). A pass is the only opportunity to
// take an input, and the smallest bound every input shares is T_svc, 20 ms
// (FR_NFR.md 3.4.1; SRP's own since the owner's ruling of 2026-11-06). An input
// waits for the pass running when it arrives, then is taken N passes later and
// answered in that pass, so (N + 1) passes must fit that bound. The deepest
// admitted wait is nine passes: THE TRANSMIT's at two interfaces, and the A3 row
// of seven owed frames, answered in pass 8 after the room returns. So no pass
// may exceed 20 ms / 10 = 2.0 ms of CPU time: 200,000 cycles of the split CPU's
// own clock, the 100 MHz bus clock
// it runs on (#665, owner decision 2026-10-30). Every slice serves that share,
// and each module's work in one pass is bounded, the rest resumed on the next
// pass:
//   * the loop: the events, records and centiseconds per pass above, and one
//     clock read a pass when a clock is bound (THE STEP);
//   * ADP and ACMP: the records the loop hands them, and one owed frame per
//     interface (adp_mbx.h, acmp_mbx.h);
//   * MAAP: its records, and at most two queued frames per interface
//     (tsn-c-stack maap.c, pump);
//   * AECP: the records the loop hands it, each answered in its pass and taken
//     only while no response is owed, no notice waits in its response buffer
//     and its owed-notice queue has a slot; one owed notice a poll; its change
//     notices only in THE RETRY's round, as many as the slice has room for;
//   * SRP: its records (THE DRAIN), and an interface's two MRPDUs in a pass
//     given whole (THE TRANSMIT); a link change withdraws in the pass that
//     takes it and builds in the next, and a pass builds one interface at most
//     (srp_bounds.h);
//   * the saved-state store: one service step, taken only in a pass that
//     took no input and has room for it, or as the whole of a pass once it
//     has waited past its age limit (THE STEP, nvm_store.h).
// So each kind of pass has a worst case, the heaviest of each the CPU budget
// harness measures at this image across every group it stages, both arms,
// with and without the drafts (docs/design/SPLIT_CONTROL_MEMORY.md section
// 13), and each sits at least 6,490 CPU cycles, the swing the data layout
// alone made on the same records, under THE SHARE, at this image's layout
// and in the groups measured with THE RETRY's and THE TRANSMIT's fields at
// their structs' ends:
//   * a pass that takes a record (its events, its records, the polls):
//     190,420 cycles at 8x8/2if, 116,176 at 1x1/1if;
//   * one that takes events and no record (the polls, at most one event
//     beside THE TRANSMIT's build): 140,363 and 52,247;
//   * one that takes nothing and writes to the mailbox (the polls' owed
//     output, THE TRANSMIT's build, THE RETRY's round, THE STEP before its
//     deadline): 171,351 and 128,083;
//   * one given whole to an aged step (the step and one round): 97,806 and
//     97,378;
//   * one given whole to an aged retry (one round): 12,571 and 9,610;
//   * one given whole to an aged build (one build and one round, no poll):
//     no group stages one; it holds at most the heaviest pass that carries
//     a build and the heaviest round, 171,351 + 12,571 = 183,922 and
//     128,083 + 9,610 = 137,693;
//   * one that writes nothing (the polls with nothing owed, or THE STEP
//     before its deadline): 118,647 and 106,887.
//
// THE STEP (#665). One client takes a deferrable step at the end of a pass
// that took no input, no event and no record, after the polls: the
// saved-state store's write path, and on the split platform also its PHY
// poll's Clause-22 frames, never in a call whose store takes a step of a save
// (plat/ctrl_plat_phy.h, #919). Its flash steps (a page program's issue up
// to 0.97 ms, a 128-byte read-back 0.77 ms) do not fit beside the heaviest
// pass the other slices make (1.90 ms at 8x8/2if), and in a pass that takes
// records they lengthen every record still waiting, so its centisecond
// consumer only owes a step, and the loop calls the step only once a pass takes nothing. It hands
// the step the clock's value at which the pass has spent
// CTRL_LOOP_SHARE_US, read once as the pass starts; the client takes its
// step only when its stated cost still fits before that deadline. Otherwise
// the step stays owed, the loop passes again at once, and the first pass
// that takes nothing and has room takes it. An input that arrives during
// such a pass waits for it, as for any pass running when it arrives. The
// client may take a step in every pass the loop calls it in, not only the one
// a centisecond owes, one a pass: the store does while a save is in flight
// (nvm_store.h, #920), except on the split platform in a pass whose call owes
// no centisecond's step and the PHY owes a frame, which takes the frame. The
// centisecond's step keeps its first place, so no pass the step enters is
// heavier than one that carries a save's step.
// Input that never leaves a pass empty would hold the step off for good, so
// it has an age limit: once more than CTRL_LOOP_STEP_AGE centiseconds have
// been dispatched since the step last ran or owed nothing, the next pass is
// the step's alone. It calls the step before it takes any input, with the
// deadline read as it starts, then THE RETRY's client, and returns one, so
// the input it held off is taken by the next pass: an input waits one step
// and one retry round at most. Under such input the client steps once every
// CTRL_LOOP_STEP_AGE + 1 centiseconds, and nvm_store.h states the worst case
// that makes of a save.
//
// THE RETRY (#665). One client's deferrable round: AECP's change notices and
// their retries (aecp.h), which answer no input. Its module's poll and sinks
// build no notice, arm no timer for a due retry and report it owed, and only
// the loop calls the client, in three kinds of pass: one that took no input and
// dispatched no centisecond, after its polls and before THE STEP; one given
// whole to an aged step or a build, after it; and one given whole to the round,
// which the client asks for as each pass given whole may start (aecp.c,
// aecp_retry_aged): a notice waits, nothing waits ahead of its round, and the
// pace the last round set has passed. A round is a slice of tier 2 (THE TIERS):
// the loop tells the client what the slice has left under
// CTRL_LOOP_SHARE_MARGIN_US, a slice from the start of a pass given whole, from
// the round's own start in the others, never past THE SHARE, and the client
// spends it at the stated cost of each notice and each refused attempt, one
// attempt a port and none with less than a notice's time left (aecp.c, scan),
// so a round takes no slice over its length and no pass over THE SHARE by
// construction; a round that runs out resumes in the next slice at the next
// notice. Beside a held tier-1 record or THE DRAIN's work, a round is a
// queue's first notice alone (round_one, retry_first), tier 1's.
// While records wait a round yields, one notice at a slower pace, so the CPU
// they wait for is not spent on notices; a queue's first AECP_ROUND_YIELDS
// rounds beside records do, and then the client stands firm (retry_firm), at
// most AECP_ROUND_FIRM_NOTICES a round beside records, so input that never lets
// up holds no notice past its bound. aecp.h states that bound and derives it.
//
// THE TRANSMIT (#665). One client's build: SRP's MRPDUs (srp_mbx.c, transmit).
// Built in a pass that takes records, it lengthened every record still waiting,
// and it is the one thing the join, periodic and LeaveAll timers wait for, so
// a build has a pass given whole of its own, a slice of tier 2, the first the
// loop can give once the client reports one owed (THE TIERS). That pass makes
// every interface's declarations and sends both MRPDUs of the first interface
// that owes one, CTRL_LOOP_BUILD_MOST where the slice holds fewer, the next
// slice resuming at the next participant with the same frames, then THE
// RETRY's client fills what is left of the slice. Its module's poll builds
// nothing; it sends only a frame already owed (A3), and no build is owed ahead
// of that frame. The client owes a pass for a join timer's end, a LeaveAll
// timer's where no join timer holds it, or an Applicant that moves with its
// join timer idle, and for a declaration, which while notices are queued waits
// for the join timer, so each comes at most once a JoinTime a participant.
//
// THE TIERS (#894; #665, the decision of 2026-11-09, option B). Tier 1, the response channels
// (AECP, ACMP, ADP and MAAP) and a queue's first notice, is served before any
// tier-2 work; tier 2, SRP's records (THE DRAIN), THE TRANSMIT's builds and
// THE RETRY's rounds, runs only in slices of at most CTRL_LOOP_SLICE_US, with
// tier 1 served between two slices, so a tier-1 record waits for one slice at
// most. A channel holds a record when one waits and its module is ready for
// it (holds). Tier 1's first channel (first_ch, AECP's) goes first, past
// CTRL_LOOP_RX_PER_PASS to CTRL_LOOP_DRAIN_RECORDS while the pass has spent at
// most CTRL_LOOP_DRAIN_US; every other tier-1 channel's records only once it
// holds none, each its due, then what the pass has left, one a channel in turn,
// under the same limit. THE DRAIN's channel (drain_ch, SRP's) is tier 2: once
// tier 1 holds no record, a slice ending CTRL_LOOP_SLICE_US after the pass
// started takes its records, each started only while the slice holds its charge,
// its stated cost, CTRL_LOOP_SRP_UNIT_US, and for a record that can register
// Talkers their stated cost (drain_charge; THE SHAPES), in ring order, so a record
// that waits for room holds the records behind it and none is dropped; a record
// alone in its slice, the first of a pass whose THE SETTLE did nothing and that took
// no tier-1 record and dispatched no centisecond, starts whatever its charge while
// the slice holds the unit (#977, its ruling of 2026-11-23, item 4); and a record follows only the events posted
// before it (rx_order, read before the pass's events): an event posted during
// every pass holds it back no longer. A pass given whole to a build or a round
// is the next slice: it follows an ordinary pass that left tier 1 holding no
// record (tier1_done), or a pass given whole while tier 1 holds none, and the
// round only once THE DRAIN's channel is served too (drained, SRP first). THE
// STEP's aged pass stands as built. A module whose poll owes a heavy step holds
// the records to their cap (rx_held): the limit counts only records, and SRP's
// rebuild of an interface after a link change is 850 us of polls. The rows by
// every source bound each tier at the slice (tb/verilator/ctrl_service_budget/
// rows_tiers.py, the built design): R4 and the first queued notice at tier 1's
// 20 ms, SRP's R5 and R6 at 90 ms, and the last queued notice at decision D's
// 125 ms (#665), at 1x1/1if AECP_QUEUED_MS's 135 ms (aecp_mbx.h; the queued
// rule's figure for its row at the slice rule's 950 us, its AECP notice item
// at 165 us by #977's ruling of 2026-11-26, item 1, under the owner's 140 ms).
//
// THE SETTLE (#977, its ruling of 2026-11-23, item 3). One client's deferred work
// of a record THE DRAIN took: ACMP's completion of the sinks a record's Talker
// indications changed (ctrl_app_srp.c), which a record's polls owe it where
// CTRL_LOOP_SETTLE_ALONE is set, so the record's pass carries the record alone. The
// loop calls the client as the next ordinary pass starts, before its events, so it
// runs after everything the record's pass took and before anything the next takes,
// as the polls did; it reports whether it did work, and a pass whose THE SETTLE did
// work starts no record alone (THE TIERS).
//
// THE TICK. A TICK event carries the centiseconds the fabric counted since
// the previous one; the loop calls every registered centisecond consumer
// that many times, in registration order, at most CTRL_LOOP_TICKS_PER_PASS
// per pass, and a pass that dispatches one takes at most
// CTRL_LOOP_RX_PER_TICK_PASS records of a channel, the rest waiting for the
// next pass. lwSRP's shlan_timer_tick() is such a consumer (shlan_port.h), so
// its leave, LeaveAll and periodic timers run on the fabric's time and lose
// no tick when the core is late; a long stall is caught up a bounded slice at
// a time.

#ifndef CTRL_LOOP_H
#define CTRL_LOOP_H

#include <stdbool.h>
#include <stdint.h>

#include "mbx.h"

#ifdef __cplusplus
extern "C" {
#endif

#define CTRL_LOOP_MAX_SINKS 8u          // event sinks
#define CTRL_LOOP_MAX_TICKS 4u          // centisecond consumers
#define CTRL_LOOP_MAX_POLLS 8u          // polled modules
// The records one pass takes, kept under the owner's D4(b) decision of
// 2026-10-27 (#665: the admitted backlog first). RX: two of a channel, the
// most maximum-length records SRP's ring holds (srp_bounds.h). Every module's
// pass bound charges a record at its channel's maximum length, so a larger
// count is charged for records no ring can hold until those bounds are
// restated in ring words. Events: eight, half the ring. The whole ring would
// take an event behind a full ring by the first pass, but every pass's bound
// would carry sixteen events: CTRL_APP_PASS_MAX 3,988 accesses instead of
// 3,116 at one interface, and ACMP's owed-frame bound 12,222 instead of 9,270,
// over the 10 ms T_svc first proposed at 1 us an access (docs/design/MAILBOX_SPLIT.md).
#define CTRL_LOOP_EVENTS_PER_PASS 8u    // event records one pass takes at most
#define CTRL_LOOP_RX_PER_PASS 2u        // RX records one pass takes per channel at most
#define CTRL_LOOP_TICKS_PER_PASS 16u    // centiseconds one pass dispatches at most
// THE TICK's cap (#665): RX records of a channel a pass that dispatches a
// centisecond takes at most. The centisecond's consumers cost about 43,000
// CPU cycles at 8x8/2if (lwSRP's timers and the walks after them), and beside
// the composed burst's records, two a channel, that pass was the heaviest the
// burst made before this cap, 195,756 cycles, 4,244 under THE SHARE. With one
// record a channel it holds a channel's record fewer than any other pass of
// the burst.
#define CTRL_LOOP_RX_PER_TICK_PASS 1u
// THE TIERS: the records of tier 1's first channel, and of THE DRAIN's, a pass
// takes at most, and what the pass may have spent, in microseconds, for tier 1
// to take another past CTRL_LOOP_RX_PER_PASS.
#define CTRL_LOOP_DRAIN_RECORDS 12u
#define CTRL_LOOP_DRAIN_US 1300u
// THE TIERS: tier 2's slice, CTRL_LOOP_SLICE_US, in microseconds (#894; #665, the
// decision of 2026-11-09), stated for each shape below (THE SHAPES). At 1x1/1if,
// #894's slice ruling of 2026-11-13: 800 us, or the slice rule's choice within 650
// to 1,100 us once every row by every source holds there (rows_tiers.py, ruled),
// as it does with the join timer at CTRL_LOOP_JOIN_CS and the pace at
// AECP_PACE_MS (#894's contingent ruling of 2026-11-13, item 3). The built slice
// is the rule's choice, which the model's self-test holds (#894's ruling of
// 2026-11-15): 950 us at the costs restated under the SET_CONFIGURATION cut,
// and 900 us at SRP's Talker declarations' composition with it once the last
// queued notice's bound follows its row to 140 ms (#895's ruling of 2026-11-15
// on that composition, items 1 and 4), and 950 us again on the SRP cut's head
// once its notice-path statements were restated from their measurement there,
// as the owner decided on 2026-11-20 (#665, ruling
// item 4), the last queued notice's bound following its row to 130 ms.
// The rule takes, of the slices from one SRP record's to CTRL_LOOP_DRAIN_US on a
// 50 us grid, the one whose decision D rows and THE TRANSMIT's MRPDU with every
// AECP notice the largest legal one have the largest least margin relative to
// their bounds (slice_choice). A 950 us slice holds one MRPDU's build, not both,
// CTRL_LOOP_BUILD_PASS_US being longer (CTRL_LOOP_BUILD_MOST). The rulings choose no slice at 8x8/2if, whose rows miss
// at every slice: 1,300 us there, which also holds one MRPDU's build,
// CTRL_LOOP_BUILD_ONE_PASS_US. At 8x8/1if the slice is one MRPDU's build measured
// there plus 5 %, at most 1,600 us (#894's shape ruling, item (b): a design
// parameter, the rows and the load the owner's gate): 1,475 us,
// CTRL_LOOP_BUILD_ONE_PASS_US there, which the build measures again at that slice.
//
// THE SHAPES (#894's shape ruling, item (b)). The slice and
// THE TRANSMIT's builds' stated costs depend on the static shape an image is
// built at, which its builder states: the interfaces, MBX_N_IF (the mailbox
// contract it compiles against), and the talker sources and listener sinks ADP
// advertises, CTRL_SRP_SOURCES and CTRL_SRP_SINKS, which srp_entity.py writes
// from the configuration into the shape header srp_arms.prepared force-includes
// into every unit an image compiles. A compile given no shape header composes
// no SRP and builds no image (the host arms): it is at the shipping shape's
// streams (srp_arms.DEFAULT_ENTITY), as the tracked contract is at one
// interface. Each shape listed states, in microseconds, its slice, its build of
// both of an interface's MRPDUs and its build of one (CTRL_LOOP_BUILD_PASS_US,
// CTRL_LOOP_BUILD_ONE_PASS_US, their measurement below), and an SRP record's
// stated cost, CTRL_LOOP_SRP_UNIT_US: the slice starts a record only while it
// has this left, so a unit under the record's measurement lets the slice run
// past its length (#894's held-egress ruling, item (b)(ii)); it is the load
// gate's record.srp at each point, the dearer of its two columns'
// (load_grade.py, which refuses any other figure), so a record that starts
// fits (#894). And
// THE RETRY's round costs, which AECP's adapter admits a round at and its core
// charges a refused attempt at: a round's cold start, CTRL_LOOP_RETRY_COLD_US
// (aecp_mbx.h, AECP_ROUND_COLD_US), and a refused attempt's,
// CTRL_LOOP_RETRY_ATTEMPT_US (aecp.h, AECP_ATTEMPT_US), each keyed on the shape
// and never on the interface count (#894's retry-cost ruling,
// item 1). A shape not listed fails the build. Both two-interface shapes keep
// the costs measured at 8x8/2if, and 1x1/1if its own. At 8x8/1if the unit is
// the load gate's record.srp there, 375 us, its heaviest record, a Listener
// Ready that licenses a declared Talker, 35,547 CPU cycles on #665's final
// head with its cuts, plus 5 % (#665's ruling of 2026-11-18, item 2b: the unit
// follows its record, measured on the image that carries it; 8x8/2if's 365 us,
// whose records that point otherwise takes, NEAREST, held 32,936 cycles once a
// Listener's change walked no registrar, #930); and at 1x1/1if 285 us, the load
// gate's record.srp there since AECP's REBOOT merged on the tiers (#871), over
// that group's 23,503 cycles (#930; 27,170 before).
// THE DRAIN's charge of a record (#977, its ruling of 2026-11-23, item 4): the unit, plus
// CTRL_LOOP_SRP_REG_US, a Talker registration's stated cost, for each Talker value the record can
// register, a bound read from the record in the ring before lwSRP parses it and never under that
// count (srp_mbx.c, rx_charge): an MSRP record's Talker Messages' vectors, each at most V values
// (srp_mbx.h SRP_RECORD_VALUES, 4 at 1x1/1if and 9 at 8x8/1if; #977, its ruling of 2026-11-27 on
// the population bound, item 2), as lwSRP's receive filter takes a Talker value only for a bound
// sink's StreamID or a kept one, at most V of them, and a vector's values are distinct StreamIDs
// (IEEE 802.1Q-2018 35.2.2.8.4;
// lwSRP refuses an increment that overflows); a vector of no values, a LeaveAll's, skipped by its
// FirstValue and only a VectorHeader of 0 ending the Message's vectors (10.8.1.2, 10.8.2.8); every
// other Message skipped by its length, and past eight Messages the rest at V a 28 octets, the least
// a Talker vector takes. At 1x1/1if and 8x8/1if
// the registration cost is a Talker value's share of its record's apply past the unit, the dearest
// over the CPU budget harness's registering groups (srp-register, srp-register-burst), plus 5 %,
// rounded up to 5 us; at the two-interface shapes, whose registering records #977 does not
// measure, it is 0 and the drain charges the unit, as before. And the registration's two
// follow-ups each in a slice of its own where the record's slice cannot hold them
// (CTRL_LOOP_SETTLE_ALONE, CTRL_LOOP_DECLARE_ALONE; ruling item 3): at both one-interface shapes,
// ACMP's completion of the sinks a record's indications changed runs in THE SETTLE, the next
// ordinary pass's first work, not in the record's polls (ctrl_app_srp.c); at 8x8/1if a build
// whose declarations re-declared a Listener or joined a VLAN also sends its MRPDU in the next pass
// given whole, SRP's records waiting for it (srp_mbx.c, transmit). At 1x1/1if the declarations
// stay in the build's slice, which holds them with the build (the srp-register-burst group).
// THE RETRY's costs there are the line over its rounds measured on that tree,
// the dearest at each count of refused attempts with notices charged at
// AECP_NOTICE_US, that holds a round of every port refused (AECP_ROUND_PORTS)
// at its cost with the least cold start (#665's definition of the attempt: what
// such a round costs past its cold start, a refusal): 15,309 CPU cycles once
// and 2,009 a refused attempt, through the dearest rounds of two and of four
// refused attempts, 19,326 and 23,343 cycles; plus 5 %, rounded up to 5 us,
// 165 and 25 us.
// And one pass that carries a record THE DRAIN takes alone, CTRL_LOOP_ALONE_US, from the
// pass's start to the record's end, which the slice does not hold (#977, its ruling of
// 2026-11-27 on the alone records, item 1; the slice stays as stated): the longest pass of one
// SRP record over every group of every arm of the CPU budget harness, plus 5 %, rounded up to
// 5 us, at most 1,935 us: 925 us at 1x1/1if (87,826 cycles, backlog-adp's aged window, with
// the record's pass making no binding change) and 1,840 us at 8x8/1if (174,819 cycles,
// srp-register-both; 171,622 since); at the two-interface shapes, whose registering records
// #977 does not measure, the slice. The rows' opening tier-2 term is the larger of the two
// (rows_tiers.py), and the slice grader holds such a pass to it (slice_grade.py).
// And two bounds in milliseconds that differ by shape, so that one shape's figure
// is never another's: the last queued notice's, CTRL_LOOP_QUEUED_MS (aecp_mbx.h,
// AECP_QUEUED_MS, its comment says how each is set), and THE TRANSMIT's MRPDU by
// every source at the built design, CTRL_LOOP_TX_MS (below, at the transmit's
// bound): 1x1/1if's, 130 and 35 ms, are the queued rule's figure for its row
// of 127.31 ms at the slice rule's 950 us on the SRP cut's head, its
// notice-path statements restated as the owner decided on 2026-11-20 (#665,
// ruling item 4; the owner's bound stays 140 ms), 135 ms since its AECP notice
// item is 165 us (#977's ruling of 2026-11-26, item 1: its row 132.95 ms), and
// #897's (its tx row's 34.20 with GET_AS_PATH's read composed on them; 33.44
// at that head, the figure not lowered),
// 8x8/1if's its own, 130 ms, as #894 states it there, and its tx row rounded
// up, at the cap: 80 ms for the 79.49 ms of its row opened on a record's pass
// alone with its SETTLE and its polls' base and walk restated (79.48 at the
// ruling's 415 us SETTLE; #977's ruling of 2026-11-27 on the alone records,
// item 5, approved by the owner's decision of 2026-11-27; the hold-off
// stays 8 cs), 77 ms for the 76.86 ms with #977's walk at its 120 us again (78 for the
// 77.37 ms of its 190 us walk, 77 for the 76.81 ms of #665's final head,
// #665's ruling of 2026-11-18, item 2a; 75 for #894's 74.26), at most 80 so the
// transmit term a withdrawn Talker's hold-off counts stays 8 cs (srp_mbx.c), which
// also holds AECP's pace at 9 ms (aecp_mbx.h, AECP_PACE_MS; #1121), and
// both two-interface shapes 8x8/2if's, 62 and 105 ms.
#ifdef CTRL_SRP_SOURCES
#define CTRL_LOOP_SOURCES CTRL_SRP_SOURCES
#define CTRL_LOOP_SINKS CTRL_SRP_SINKS
#else
#define CTRL_LOOP_SOURCES 2u
#define CTRL_LOOP_SINKS 2u
#endif
#define CTRL_LOOP_SHAPE(n_if, sources, sinks) \
	(MBX_N_IF == (n_if) && CTRL_LOOP_SOURCES == (sources) && CTRL_LOOP_SINKS == (sinks))
// THE HOST PLATFORM's shape (#983) is selected here, before THE SHAPES, and
// stated apart from them (host/ctrl_loop_host.h, which says what it claims):
// the table below and THE DRAIN's registration figures after it are the FPGA
// images' alone, as their readers take them (shape_costs.py). Only a build
// that defines CTRL_HOST_PLATFORM, which no image of this repository does,
// takes it, and only at the host profile's (1, 1, 2).
#if defined(CTRL_HOST_PLATFORM) && CTRL_LOOP_SHAPE(1u, 1u, 2u)
#include "../host/ctrl_loop_host.h"
#else
#if CTRL_LOOP_SHAPE(1u, 2u, 2u)        // one interface, the 1x1's streams
#define CTRL_LOOP_SLICE_US 950u
#define CTRL_LOOP_BUILD_PASS_US 1010u
#define CTRL_LOOP_BUILD_ONE_PASS_US 735u
#define CTRL_LOOP_SRP_UNIT_US 285u
#define CTRL_LOOP_RETRY_COLD_US 85u
#define CTRL_LOOP_RETRY_ATTEMPT_US 34u
#define CTRL_LOOP_ALONE_US 925u
#define CTRL_LOOP_QUEUED_MS 135u
#define CTRL_LOOP_TX_MS 35u
#elif CTRL_LOOP_SHAPE(1u, 9u, 9u)      // one interface, the 8x8's streams
#define CTRL_LOOP_SLICE_US 1475u
#define CTRL_LOOP_BUILD_PASS_US 1795u
#define CTRL_LOOP_BUILD_ONE_PASS_US 1475u
#define CTRL_LOOP_SRP_UNIT_US 375u
#define CTRL_LOOP_RETRY_COLD_US 165u
#define CTRL_LOOP_RETRY_ATTEMPT_US 25u
#define CTRL_LOOP_ALONE_US 1840u
#define CTRL_LOOP_QUEUED_MS 130u
#define CTRL_LOOP_TX_MS 80u
#elif CTRL_LOOP_SHAPE(2u, 2u, 2u)      // two interfaces, the 1x1's streams
#define CTRL_LOOP_SLICE_US 1300u
#define CTRL_LOOP_BUILD_PASS_US 1995u
#define CTRL_LOOP_BUILD_ONE_PASS_US 1215u
#define CTRL_LOOP_SRP_UNIT_US 365u
#define CTRL_LOOP_RETRY_COLD_US 185u
#define CTRL_LOOP_RETRY_ATTEMPT_US 34u
#define CTRL_LOOP_ALONE_US 1300u
#define CTRL_LOOP_QUEUED_MS 62u
#define CTRL_LOOP_TX_MS 105u
#elif CTRL_LOOP_SHAPE(2u, 9u, 9u)      // two interfaces, the 8x8's streams
#define CTRL_LOOP_SLICE_US 1300u
#define CTRL_LOOP_BUILD_PASS_US 1995u
#define CTRL_LOOP_BUILD_ONE_PASS_US 1215u
#define CTRL_LOOP_SRP_UNIT_US 365u
#define CTRL_LOOP_RETRY_COLD_US 185u
#define CTRL_LOOP_RETRY_ATTEMPT_US 34u
#define CTRL_LOOP_ALONE_US 1300u
#define CTRL_LOOP_QUEUED_MS 62u
#define CTRL_LOOP_TX_MS 105u
#else
#error "THE SHAPES: the shape (MBX_N_IF, CTRL_SRP_SOURCES, CTRL_SRP_SINKS) is not one ctrl_loop.h lists"
#endif
// THE DRAIN's registration cost, in microseconds, and the registration's follow-ups each in a slice of its own, by
// shape (THE SHAPES, the drain's charge): the two one-interface shapes', and at every other shape none.
#if CTRL_LOOP_SHAPE(1u, 2u, 2u)
#define CTRL_LOOP_SRP_REG_US 110u
#define CTRL_LOOP_SETTLE_ALONE 1u
#define CTRL_LOOP_DECLARE_ALONE 0u
#elif CTRL_LOOP_SHAPE(1u, 9u, 9u)
#define CTRL_LOOP_SRP_REG_US 125u
#define CTRL_LOOP_SETTLE_ALONE 1u
#define CTRL_LOOP_DECLARE_ALONE 1u
#else
#define CTRL_LOOP_SRP_REG_US 0u
#define CTRL_LOOP_SETTLE_ALONE 0u
#define CTRL_LOOP_DECLARE_ALONE 0u
#endif
#endif // the host platform's shape, or THE SHAPES
// The passes given whole that may stand in a row: what a queue of notices needs
// at its point's recipients, at no record's cost, since none stands in a row
// beside a record of THE DRAIN's channel or a full pass's events.
#define CTRL_LOOP_WHOLE_RUN (MBX_N_IF == 1u ? 3u : 4u)
// THE SHARE in microseconds: T_svc's 20 ms over ten passes, one more than the
// deepest wait the loop admits.
#define CTRL_LOOP_T_SVC_MS 20u
#define CTRL_LOOP_SHARE_PASSES 10u
#define CTRL_LOOP_SHARE_US (1000u * CTRL_LOOP_T_SVC_MS / CTRL_LOOP_SHARE_PASSES)
// What a round leaves of THE SHARE in microseconds: the 6,490 cycles the data
// layout alone moved a pass by, which every pass class keeps.
#define CTRL_LOOP_SHARE_MARGIN_US 65u
// THE STEP's age limit in centiseconds. Two. A window that opens with the
// age at the limit, after input that left no pass empty, takes an aged step
// among its records at its next centisecond, at any limit; none drains in two
// ticks, so it takes one at most, and one opened at age zero, after a pass
// that took nothing, takes none at two, where at one it would. Every row the
// budget stages fits with that step at each placement measured, the least
// margin 0.235 ms (8x8/2if, the last SRP record of a save's verify window
// opened one short of the limit) against a step of up to 0.97 ms; at three a
// save would take a step every four ticks under such input (nvm_store.h)
// (#665).
#define CTRL_LOOP_STEP_AGE 2u
// The measured costs the bounds below rest on, in microseconds (CPU budget
// harness; 100 cycles a microsecond). A pass given whole to an aged step, to a
// build of both of an interface's MRPDUs, and to a build of one: each the
// heaviest measured at its point over every group plus 5 %, rounded up to 5 us,
// an aged step never below its earlier figure, the harness failing a pass over
// its figure (whole_grade.py; #665, a stated cost is an upper bound). The build
// of both is SRP's declarations of every stream after a link comes up (the
// srp group): at 8x8/2if it leaves THE RETRY's round no room for a notice. And
// a centisecond's consumers at 8x8/2if, the heavier point, which the rows by
// every source charge each centisecond at least (rows_grade.py). At 1x1/1if the
// build of both is 90,543 cycles under THE TIERS, whose check of tier 1 before
// a pass given whole it carries (#894). A slice that holds one MRPDU's build
// makes the declarations in the first: the srp group's after its Listener
// Ready is 68,951 cycles at 1x1/1if, and 69,635 under #894's SET_CONFIGURATION
// cut, measured at fe0cef5b, the same build moved by the cut's code, so a build
// of one is 735 us there (#894, #908). At 8x8/2if it measured 147,613, 1,550 us by the rule and over the
// 1,300 us slice it must fit (ctrl_loop.c), so 8x8/2if's 1,215 us stands,
// refuted, with its rows (#894, owed to #872, #910). The builds are stated for
// each shape (THE SHAPES, above). At 8x8/1if, one interface's 8x8 streams, the
// srp group's build after its Listener Ready is 140,273 cycles at both the 900
// and the 1,475 us slice, so a build of one is 1,475 us. No pass makes both
// MRPDUs there, since its slice holds one build, so a build of both is made in
// two slices: it is stated at the heaviest sum of one build's two passes, 140,273
// and 30,613 cycles, plus 5 %, 1,795 us, which is over the slice
// (CTRL_LOOP_BUILD_MOST 1) and under two builds of one (#894).
#define CTRL_LOOP_STEP_PASS_US (MBX_N_IF == 1u ? 975u : 1030u)
// The MRPDUs THE TRANSMIT's build makes in one slice (THE TIERS): both of an
// interface's where the slice holds that build, else one, and the next slice
// makes the other.
#define CTRL_LOOP_BUILD_MOST (CTRL_LOOP_SLICE_US >= CTRL_LOOP_BUILD_PASS_US ? 2u : 1u)
// The JoinTime every SRP participant is armed with, in centiseconds (srp_mbx.c,
// create_participants; lwSRP arms it as an MRPDU is committed, mrp_mad.c): 18,
// the least of Milan v1.2 Table 4.3's 180 to 240 ms, at the 1 cs timer
// resolution IEEE 802.1Q-2018 10.7.11 allows (#1121's ruling of 2026-12-24).
// Both texts bound the timer's value at the participant, not MRPDUs on the
// wire: the join timer "controls the interval between transmit opportunities"
// (10.7.4.1), and a requested opportunity "shall occur within the value
// specified for JoinTime", with "not more than three such transmission
// opportunities" in any 1.5 x JoinTime (10.7.11). So one interval between a
// participant's MRPDUs on the wire may be under 180 ms; three in 270 ms may
// not. At 19 cs (#894's contingent ruling of 2026-11-13, item 3) THE
// TRANSMIT's bound left T_egress 1 ms, which holds at neither rate (#1121). #908
// stays open until 20 cs holds again.
#define CTRL_LOOP_JOIN_CS 18u
// The fabric's allowances in ms (FR_NFR.md 3.4.1, the numeric response
// deadlines' table): T_ingress, from a frame's last byte to its record's commit
// (KL_mbx_rx), a bound the design gives, and T_egress, from a record's commit
// to its frame's last octet on the line, a bound at each port rate (#1121);
// neither is a measurement. T_egress is egress_bound.py's bound
// (tb/verilator/ctrl_service_budget, which states its terms and refuses a tree
// that states another figure), rounded up to the us and to the ms. It has two
// figures, because KL_mbx_tx sends the SRP ring first and the other channels in
// commit order (#1109):
// - an SRP record's, T_EGRESS: behind the frames past the rings, the record
//   being read and the rest of the SRP ring;
// - any other channel's, T_EGRESS_OTHER: behind those too, the SRP records
//   committed while it waits (three a participant, 802.1Q-2018 10.7.11, which
//   join_grade.py holds) and every other channel's ring, its own included.
// No record is under MBX_TX_LEAST_BYTES. The trunk's bench measures the SRP
// record's longest wait against its us (tb/verilator/adp_tx, run M).
// The rates (docs/limitations/LINK_RATE_FLOOR.md): a shipping AX7101 image's
// MAC runs 1000 Mb/s alone and an MII image's PHY links at 100 alone; only the
// deferred live switch (#1058) runs both, and 10 Mb/s is published as link
// down. An image does not state its rate here, so every image takes the slowest
// rate's figure, which holds at the faster one (#1121's ruling of 2026-12-24).
// The bounds hold while class A is within 75 % of the rate the link runs. The
// builder admits it against the board's rate, so they do not hold for a live
// switch image admitted for 1000 Mb/s on a 100 Mb/s link.
// A bound held at the commit that serves a deadline on the wire leaves them
// room (#894's egress ruling of 2026-11-13, item 1): THE TRANSMIT's below, less
// T_EGRESS, and R4L's by every source, IEEE 1722.1-2021 9.3.2.6's 240 ms less
// T_INGRESS and T_EGRESS_OTHER (paced_rows.py).
#define CTRL_LOOP_T_INGRESS_MS 1u
#define CTRL_LOOP_T_EGRESS_1000_US 5222u
#define CTRL_LOOP_T_EGRESS_100_US 7749u
#define CTRL_LOOP_T_EGRESS_1000_MS 6u
#define CTRL_LOOP_T_EGRESS_100_MS 8u
#define CTRL_LOOP_T_EGRESS_MS CTRL_LOOP_T_EGRESS_100_MS
#define CTRL_LOOP_T_EGRESS_OTHER_1000_US 9738u
#define CTRL_LOOP_T_EGRESS_OTHER_100_US 16720u
#define CTRL_LOOP_T_EGRESS_OTHER_1000_MS 10u
#define CTRL_LOOP_T_EGRESS_OTHER_100_MS 17u
#define CTRL_LOOP_T_EGRESS_OTHER_MS CTRL_LOOP_T_EGRESS_OTHER_100_MS
// THE TRANSMIT's bound under THE TIERS, in ms from the centisecond that owes an
// MRPDU to its commit: the most lateness the MRP timers keep their budget at
// (#894's ruling of 2026-11-13, item 1: tier 2's 90 ms, or the tightest value
// that budget holds at). The join timer runs CTRL_LOOP_JOIN_CS from a commit,
// so the next transmit opportunity comes 170 to 180 ms after it and its MRPDU
// this much later, then T_egress more to the wire: a requested opportunity is
// on the wire within Table 4.3's 240 ms JoinTime maximum (802.1Q-2018 10.7.11;
// on the wire, as #894's egress ruling, item 1, holds it) only up to 240 ms
// less the armed value and T_egress: 52 ms at the image's T_egress, the
// 100 Mb/s one (54 ms would hold at 1 Gb/s alone), derived and never typed
// (#1121's ruling), so 180 + 52 + 8 is 240 ms with no margin. The periodic
// and LeaveAll timers restart at their expiry (802.1Q-2018 Tables 10-6 and
// 10-5), so each of their MRPDUs is late on the wire by at most this and
// T_egress against a fixed schedule, 60 ms: 1,000 ms +/- 60 within 900 to
// 1,500, and 10.01 to 14.99 s +/- 0.06 within 9.5 to 15.5 s; and 802.1Q-2018
// 10.7.11 a) holds, 2 x 240 + 6 x 10 = 540 ms under LeaveTime's least, 4,500 ms
// (Milan) and 600 ms (802.1Q Table 10-7). At 90 ms JoinTime would reach 279 ms.
#define CTRL_LOOP_TX_BOUND_MS (240u - 10u * CTRL_LOOP_JOIN_CS - CTRL_LOOP_T_EGRESS_MS)
// THE TRANSMIT's MRPDU by every source at the built design, in ms rounded up
// (tb/verilator/ctrl_service_budget/rows_tiers.py, tx_statements, the tx row,
// which refuses a tree whose row passes this; flip_grade.py --check runs it at
// 1x1/1if and 8x8/2if with their rows and at 8x8/1if apart from its reported
// rows, tx_held), CTRL_LOOP_TX_MS, stated for each shape in THE SHAPES above:
// 35 ms at 1x1/1if for its 34.20 with GET_AS_PATH's read composed on SRP's
// Talker declarations (#897; 34 before, its 34.00), 80 ms at 8x8/1if for its
// 79.49, and 105 ms at 8x8/2if for its 104.69 there (#895's ruling of
// 2026-11-15 on that figure, item 1). A withdrawn Talker's hold-off counts it
// (srp_mbx.c, SRP_REDECLARE_CS), so the hold-off follows the row. At
// 8x8/2if and at 8x8/1if, whose rows by every source are reported and not held
// (#894, the owner's decision of 2026-11-12, owed to #872), it is over the bound,
// and ctrl_loop.c holds 1x1/1if alone to it.
#define CTRL_LOOP_TICK_US 430u
// A1: the backlogs the bound assumes, in records.
#define CTRL_LOOP_EVT_BACKLOG (MBX_EVT_WORDS / MBX_EV_WORDS)
#define CTRL_LOOP_RX_MIN_RECORD_WORDS (MBX_RX_HDR_WORDS + 4u)
#define CTRL_LOOP_RX_BACKLOG(rx_words) ((rx_words) / CTRL_LOOP_RX_MIN_RECORD_WORDS)

// The pass that takes an input at the latest, counted from the first pass
// that starts after it was posted.
#define CTRL_LOOP_EVT_PASSES \
	((CTRL_LOOP_EVT_BACKLOG + CTRL_LOOP_EVENTS_PER_PASS - 1u) / CTRL_LOOP_EVENTS_PER_PASS)
#define CTRL_LOOP_RX_PASSES(rx_words) \
	((CTRL_LOOP_RX_BACKLOG(rx_words) + CTRL_LOOP_RX_PER_PASS - 1u) / CTRL_LOOP_RX_PER_PASS)

typedef void (*ctrl_rx_fn)(void *ctx, const struct mbx_frame *f);
typedef void (*ctrl_event_fn)(void *ctx, const struct mbx_event *ev);
typedef void (*ctrl_tick_fn)(void);
typedef bool (*ctrl_poll_fn)(void *ctx);   // true while the module still owes output
// THE STEP: deadline is the clock's value at which the pass has spent its
// share; true while the client still owes a step it had no room for.
typedef bool (*ctrl_step_fn)(void *ctx, uint32_t deadline);
typedef uint32_t (*ctrl_clock_fn)(void *ctx);   // microseconds, counting up; differences wrap
// THE RETRY: what the pass has left of THE SHARE under its margin, which the
// round fills; true while the client still owes, a retry still due or what it
// built not yet sent.
typedef bool (*ctrl_retry_fn)(void *ctx, unsigned left_us);
// THE RETRY's pace: true when a notice waits, nothing waits ahead of its round
// and the pace the last round set has passed.
typedef bool (*ctrl_retry_aged_fn)(void *ctx);
// THE TRANSMIT: the build of a pass given whole, at most `most` MRPDUs, what its
// slice holds (CTRL_LOOP_BUILD_MOST); the next call resumes at the next.
typedef void (*ctrl_transmit_fn)(void *ctx, unsigned most);
// THE TRANSMIT's due: true when the client owes a build and no frame ahead of it.
typedef bool (*ctrl_transmit_aged_fn)(void *ctx);
// THE DRAIN's charge of the record at the head of its channel, in microseconds (THE TIERS), called only while one
// waits and its module is ready for it.
typedef unsigned (*ctrl_charge_fn)(void *ctx);
// THE SETTLE: true when it did work.
typedef bool (*ctrl_settle_fn)(void *ctx);

struct ctrl_loop_rx {
	bool (*ready)(void *ctx);
	ctrl_rx_fn fn;
	void *ctx;
};

struct ctrl_loop_sink {
	ctrl_event_fn fn;
	void *ctx;
};

struct ctrl_loop_poll {
	ctrl_poll_fn fn;
	void *ctx;
};

struct ctrl_loop_stats {
	uint32_t passes;        // service passes run
	uint32_t events;        // event records taken
	uint32_t rx_records;    // RX records handed to a module
	uint32_t rx_bad;        // RX records the driver refused (ring resynchronised)
	uint32_t ticks;         // centiseconds dispatched
	uint32_t owed_passes;   // passes after which output or centiseconds were still owed
	uint32_t aged_passes;   // passes given whole to an aged step (THE STEP)
	uint32_t retry_passes;  // passes that called THE RETRY's client
	uint32_t transmit_passes;    // passes given whole to THE TRANSMIT's client
};

struct ctrl_loop {
	struct ctrl_loop_rx rx[MBX_N_CH];
	struct ctrl_loop_sink sinks[CTRL_LOOP_MAX_SINKS];
	unsigned n_sinks;
	ctrl_tick_fn ticks[CTRL_LOOP_MAX_TICKS];
	unsigned n_ticks;
	struct ctrl_loop_poll polls[CTRL_LOOP_MAX_POLLS];
	unsigned n_polls;
	ctrl_step_fn step;              // THE STEP's client, or NULL
	void *step_ctx;
	ctrl_clock_fn clock;
	void *clock_ctx;
	ctrl_retry_fn retry;            // THE RETRY's client, or NULL
	ctrl_retry_aged_fn retry_aged;  // its age
	void *retry_ctx;
	struct mbx_frame frame;         // the one RX buffer every handler borrows
	uint32_t ticks_owed;            // centiseconds taken from TICK records, not yet dispatched
	uint32_t step_age;              // centiseconds dispatched since the step last ran or owed nothing
	struct ctrl_loop_stats stats;
	ctrl_transmit_fn transmit;      // THE TRANSMIT's client, or NULL
	ctrl_transmit_aged_fn transmit_aged;  // its age
	void *transmit_ctx;
	uint32_t rx_cap;                // the records of a channel this pass takes at most (THE TICK)
	uint32_t run;                   // ordinary passes since the last pass given whole
	uint32_t whole;                 // passes given whole since the last ordinary one
	bool backlog;                   // the last ordinary pass left a record it could have taken
	bool retry_firm;                // THE RETRY's client takes its rounds whatever waits
	bool retry_queued;              // THE RETRY's client has notices queued
	unsigned drain_ch;              // THE DRAIN's channel + 1, 0 when none
	bool events_left;               // the last pass that took events took all it may
	uint16_t rx_order;              // the records before this follow only events already taken
	unsigned rx_from;               // the channel this pass's records start at, one on each pass
	bool rx_held;                   // a poll owes a heavy step: a pass takes no record past its cap
	unsigned first_ch;              // tier 1's first channel + 1 (THE TIERS), 0 when none
	bool retry_first;               // THE RETRY's client: its next notice is a queue's first, tier 1's
	bool round_one;                 // this round stands beside held tier-1 or THE DRAIN's work: a queue's first notice alone
	bool tier1_done;                // the last ordinary pass left tier 1 holding no record it would take (THE TIERS)
	bool drained;                   // and THE DRAIN's channel holding none after its slice
	uint32_t rx_left;               // the channels whose take this pass ended on a limit, records left (bit ch)
	ctrl_charge_fn drain_charge;    // THE DRAIN's charge of its next record, NULL to charge the unit (THE TIERS)
	ctrl_settle_fn settle;          // THE SETTLE's client, or NULL
	void *settle_ctx;
	unsigned drain_taken;           // the records THE DRAIN's channel took this pass (THE SETTLE)
};

void ctrl_loop_init(struct ctrl_loop *l);

// Bind a module. False when the table is full or the channel is unknown.
bool ctrl_loop_bind_rx(struct ctrl_loop *l, unsigned ch, ctrl_rx_fn fn, void *ctx);
void ctrl_loop_set_rx_ready(struct ctrl_loop *l, unsigned ch, bool (*ready)(void *ctx));
bool ctrl_loop_add_sink(struct ctrl_loop *l, ctrl_event_fn fn, void *ctx);
bool ctrl_loop_add_tick(struct ctrl_loop *l, ctrl_tick_fn fn);
bool ctrl_loop_add_poll(struct ctrl_loop *l, ctrl_poll_fn fn, void *ctx);
// Bind THE STEP's client and the clock its deadline is read from. False when
// either function is missing or a step is already bound.
bool ctrl_loop_set_step(struct ctrl_loop *l, ctrl_step_fn fn, void *ctx, ctrl_clock_fn clock, void *clock_ctx);
// Bind THE RETRY's client and its age. False when either function is missing
// or a client is already bound.
bool ctrl_loop_set_retry(struct ctrl_loop *l, ctrl_retry_fn fn, ctrl_retry_aged_fn aged, void *ctx);
// Bind THE TRANSMIT's client and its age. False when either function is
// missing or a client is already bound.
bool ctrl_loop_set_transmit(struct ctrl_loop *l, ctrl_transmit_fn fn, ctrl_transmit_aged_fn aged, void *ctx);
// Bind THE SETTLE's client. False when it is missing or a client is already bound.
bool ctrl_loop_set_settle(struct ctrl_loop *l, ctrl_settle_fn fn, void *ctx);

// Bring the mailbox up in the contract's order: check the contract, write the
// filter's entity_id and each interface's own unicast MAC (own_mac[i], 48
// bits, for interface i), enable the interrupt causes, start the tick when a
// centisecond consumer is bound, and only then open the bound channels.
// False when the bitstream carries another contract (nothing is opened).
bool ctrl_loop_open(struct ctrl_loop *l, uint64_t entity_id, const uint64_t own_mac[MBX_N_IF]);

// One service pass; returns the events and records it handled, plus one when
// output, centiseconds, a retry or a build are still owed, or one when it was
// an aged step's alone (THE STEP), an aged retry's (THE RETRY) or an aged
// transmit's (THE TRANSMIT). 0 means the loop may sleep.
unsigned ctrl_loop_service(struct ctrl_loop *l);

// One turn of ctrl_loop_run: a pass, then mbx_hal_wait() if it returned 0.
void ctrl_loop_step(struct ctrl_loop *l);

// Turn forever.
void ctrl_loop_run(struct ctrl_loop *l);

#ifdef __cplusplus
}
#endif

#endif // CTRL_LOOP_H
