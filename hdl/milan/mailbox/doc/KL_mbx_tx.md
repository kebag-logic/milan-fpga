<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# `KL_mbx_tx`: the transmit side of the mailbox

**Level:** HDL or firmware developer. You should know what a channel and a ring are ([the mailbox](../../../../docs/design/MAILBOX_SPLIT.md), "Rings, records and events").

[`KL_mbx_tx`](../KL_mbx_tx.sv) takes the frames that the firmware wrote into the transmit rings and sends them to the MAC side, one after the other.
[`KL_mbx`](../KL_mbx.sv) instantiates it.

## Contents

- **[How it works](#how-it-works)** -- One record, from its commit to the end of its frame.
- **[Which record goes next](#which-record-goes-next)** -- SRP first, then the order of the commits.
- **[A refused record](#a-refused-record)** -- What the module checks, and what a refusal costs.
- **[How to modify](#how-to-modify)** -- A channel, a check, the order.
- **[Impact and check](#impact-and-check)** -- Who depends on the module, and the commands to run.

## How it works

| Step | State | What happens |
|---|---|---|
| 1 | `IDLE_S` | The module waits until a channel is pending: its `TX_HEAD` is not equal to its `TX_TAIL`. |
| 2 | `SCAN_S` | It reads header word 1 of the oldest record of each pending channel, one channel a cycle, and keeps the best one. |
| 3 | `PICK_S`, `W0_S`, `W1_S` | It reads the two header words of the record it chose, and checks them. The words committed are counted when the first one arrives. |
| 4 | `LOAD_S`, `OUT_S` | It reads a word of the frame and offers up to four bytes of it, the low byte first. It stops at `LEN`. |
| 5 | `DONE_S` | After the last byte is taken, `TX_TAIL` moves past the record, and the firmware may use the space again. |

**One frame at a time.** The module has one read port and one record in work. A frame is never mixed with another one, and never cut short for a more urgent one.

## Which record goes next

SRP wins if it is pending when its channel is scanned. Among the others, the earlier commit wins, and the lower channel breaks a tie.
The firmware writes `SEQ`: it counts the records that it commits, on all channels together. `SEQ` has 16 bits and wraps, so "earlier" is decided by the sign of the difference.

**A commit during a scan does not break the order of the other channels.** A scan starts only when a record waits, and that record was committed earlier, so it goes before the new one. An SRP record that is committed after the scan read its channel waits for the next scan.

The other channels pay for SRP's place: they wait for each SRP record that is committed while they wait. [The design page](../../../../docs/design/MAILBOX_SPLIT.md#rings-records-and-events) says what bounds that.

## A refused record

The module sends a record only if all of these hold:

- it is a transmit record, for an interface that exists;
- its length is at least 14 bytes and at most the channel's largest frame;
- the reserved bits of header word 1 are 0;
- the whole record is committed, and `TX_HEAD` is at most one ring ahead of `TX_TAIL`.

Otherwise no byte leaves. `TX_ERR` increments unless saturated, and `TX_TAIL` jumps to `TX_HEAD`: **every record that waits in this ring is lost, not only the bad one**. The module finds a record by the length of the one before it, and that length cannot be trusted.

## How to modify

- **A channel, a ring's size, a largest frame:** change [`sw/mailbox/mailbox.yaml`](../../../../sw/mailbox/mailbox.yaml) and run `python3 sw/mailbox/gen_mailbox.py --write`, then `python3 sw/mailbox/gen_mailbox.py --check --crosscheck`. This file stays as it is.
- **A new check:** add it to `w0_ok_w` in the block `record_check`. The host model has the same check (`sw/firmware/ctrl/host/mbx_model.c`).
- **Another order:** change `before_w` in the block `arbiter`. The latency bound of the control frames depends on the order ([`egress_bound.py`](../../../../tb/verilator/ctrl_service_budget/egress_bound.py)).

## Impact and check

The firmware depends on `TX_TAIL` and `TX_ERR`. The tests plant defects by quoting code lines of this file; they stop when a quoted line is gone.

```
make -C tb/verilator/mbx                 # both bus adapters, the firmware, two interfaces, a planted defect for each block
make -C tb/verilator/mbx mutants         # all planted defects
```
