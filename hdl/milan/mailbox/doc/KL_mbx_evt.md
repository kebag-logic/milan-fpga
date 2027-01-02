<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# `KL_mbx_evt`: the mailbox's timers and events

**Level:** HDL or firmware developer. You should know what a ring and a doorbell are ([the mailbox](../../../../docs/design/MAILBOX_SPLIT.md), "Rings, records and events").

[`KL_mbx_evt`](../KL_mbx_evt.sv) tells the firmware what happened, by writing records of four words into the event ring. It also has the timers that the firmware arms.
[`KL_mbx`](../KL_mbx.sv) instantiates it.

## Contents

- **[The sources](#the-sources)** -- What posts a record, in which order, and what the record says.
- **[How it works](#how-it-works)** -- Why the ring cannot overflow.
- **[A timer](#a-timer)** -- Arm, expire, post, and what the tag is for.
- **[Counter changes](#counter-changes)** -- At most one record of a descriptor in each epoch of one second.
- **[How to modify](#how-to-modify)** -- A source, a timer, a descriptor.
- **[Impact and check](#impact-and-check)** -- Who depends on the module, and the commands to run.

## The sources

When several sources have something to post, the first in this table goes first. Inside a row, the lowest interface or slot goes first; of one interface's descriptors, the one whose pending bit is the lowest.

| Source | Posted when | The record says |
|---|---|---|
| link | the level differs from the last one posted | the level now |
| grandmaster | the gPTP plane reported a change | the identity and the domain now |
| timer | its deadline passed | the tag, the slot, the deadline |
| tick | `TICK_CTL.EN` is set and `TICK_MS` milliseconds passed | how many ticks since the last record |
| audio map | an edit changed the live map | how many changes since the last record |
| `AVB_INFO` | a served word changed | how many changes since the last record |
| `AS_PATH` | the served path changed | how many changes since the last record |
| counters | the counters of a descriptor moved | which descriptor |

## How it works

**A source has at most one record that waits.** The module keeps a flag or a count for each source, not a list. When its turn comes, the record is made from what is true at that moment. So nothing is lost by waiting, only put together:

- The link goes down and up again before its record is chosen: no record, because the level is again the one that the firmware knows.
- Five ticks pass while the ring is full: one record with the count 5. A count stops at 65,535.

**A record is posted only into four free words.** So the ring cannot overflow. An `EVT_TAIL` out of range leaves no free word: nothing is posted until the firmware corrects it.

A record takes six cycles: one to choose the source and measure the room, one to make the record, four to write it. `EVT_HEAD` moves after the last word.

**Things can change between the choice and the record.** The module then does this:

| What happens | In the choice cycle | In the next cycle, where the record is made |
|---|---|---|
| the link goes back to its old level | nothing was chosen, so no record | the record has the level that was chosen; the way back is the next record |
| another grandmaster change | in this record, which has the newest identity | a record of its own follows |
| another change of a counted source | counted in this record | counted in the next one |
| a counter change of the same descriptor | in this record | waits for the next epoch |
| a command for the timer that was chosen | no record of the old arm | the record arrives, with the old tag |
| `TICK_CTL.EN` is cleared | no record | the record arrives |
| the epoch ends | the record belongs to the new epoch | the same |
| the firmware writes `EVT_TAIL` | the room is measured with the value before the write, so the record is not made; the module chooses again with the new one | the record arrives |
| a reset | no record | no record |

## A timer

Arm writes the deadline (`TMR_DEADLINE`, in `NOW_MS`), then the command (`TMR_CMD`: slot, tag, operation). Cancel writes only the command.

The module looks at one slot in each cycle. An armed slot whose deadline passed is marked, and posted when its turn comes.
Either command clears the mark, so an expiry whose record is not yet made disappears. A record made on or before that clock edge still arrives, with its old tag.

**The tag is for that record.** The module cannot take it back. The firmware compares the record's tag with that of its last arm and discards an old one.

## Counter changes

Counters of a stream can move with every frame. A record for each move would fill the ring, so the module holds them off, as Milan v1.2 Table 5.22 asks for one second.

Time is cut into epochs of `CTRCHG_HOLDOFF_MS` milliseconds, the same for all descriptors. A descriptor's record is posted at most once in an epoch. A later change in the same epoch waits for the next one.
Two records of one descriptor can therefore be close together, one at the end of an epoch and one at the start of the next.

A descriptor without a bit of its own sets the bit `ALL`: the firmware then has to look at all of them.

## How to modify

- **More timers, another tick, another holdoff:** change [`sw/mailbox/mailbox.yaml`](../../../../sw/mailbox/mailbox.yaml) and run `python3 sw/mailbox/gen_mailbox.py --write`, then `python3 sw/mailbox/gen_mailbox.py --check --crosscheck`.
- **A new source:** add its record to the contract, then a state in `src_t`, its place in the block `choose` (and in `gone_w`, if it can lose what it has without a post), its words in the block `record`, and a flag or a count in the block `poster`. Keep the rule of one waiting record.

## Impact and check

The firmware depends on the records and on their order. The tests plant defects by quoting code lines of this file; they stop when a quoted line is gone.

```
make -C tb/verilator/mbx                 # both bus adapters, the firmware, two interfaces, a planted defect for each block
make -C tb/verilator/mbx mutants         # all planted defects
```
