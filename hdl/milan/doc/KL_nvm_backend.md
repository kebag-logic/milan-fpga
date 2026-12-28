<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# `KL_nvm_backend`: the device behind the saved state

**Level:** HDL or firmware developer. You should know what a record of saved state is ([the backing store decision](../../../docs/design/SAVED_STATE_FASTCONNECT.md), section 4).

[`KL_nvm_backend`](../KL_nvm_backend.sv) holds the saved records in main memory and answers the saved-state port of the protocol processor.
[`KL_pp_shadow`](../KL_pp_shadow.sv) instantiates it. The firmware moves the image between main memory and flash; the module never touches flash.

## Contents

- **[How it works](#how-it-works)** -- One operation, and where a record is.
- **[Open records](#open-records)** -- How the module knows that a record may be half written.
- **[A capture](#a-capture)** -- How the firmware gets a copy that did not change under it.
- **[The load at boot](#the-load-at-boot)** -- Which image the module accepts.
- **[What the status says](#what-the-status-says)** -- Backed, dirty, stale and pending.
- **[The contract's words](#the-contracts-words)** -- What the ownership contract calls the same things.
- **[How to modify](#how-to-modify)** -- A record kind, a time bound, a status bit.
- **[Impact and check](#impact-and-check)** -- Who depends on the module, and the commands to run.

## How it works

**The image** is a stretch of main memory with all records, one after the other, without gaps.
The id of a record gives its kind and its number. Most kinds have a fixed size, so their place is known when the hardware is built.
A channel map has its own size at each port. The firmware writes two tables, one for inputs and one for outputs. Each entry holds the size of a map and the sum of the sizes before it.

**One operation** is a READ, a WRITE or an ERASE of one record or a part of it. The initiator holds its request until the grant.
Then the bytes go one by one, and the operation ends with one pulse, `dev_done_o` or `dev_err_o`.

| Image | READ | WRITE | ERASE |
|---|---|---|---|
| no length set | gives `0xFF` | takes the bytes and drops them | ends, changes nothing |
| length set, not valid | gives `0xFF` | writes | writes `0xFF` |
| length set and valid | gives the bytes | writes | writes `0xFF` |

With a length set, an operation fails if its record does not exist or its bytes leave the record or the image.
It also fails when the memory reports an error.

**Memory traffic.** A byte written is one write to the memory. For reads the module keeps the last word of eight bytes and asks again only for another word.
A WRITE, an ERASE or a new image base drops that word. The firmware's own writes to the memory do not, so it sets the image base again before it loads an image.

**A WRITE whose bytes stop.** An initiator can give up in the middle of a record. After `T_WSTARVE_MS_P` without a byte the WRITE ends with an error, so the module is free again (#1154).
The time does not run while the memory has the byte, so a slow memory cannot cause this error. The wait ends at a tick of the millisecond counter, up to 1 ms after the bound.

**The byte pump** is the state machine behind an operation. `pump_first_state` says where a granted operation starts, `pump_next_state` holds every other step.
The registers stand apart: the state and the pulses for grant, done and error (`pump_state`), what is kept from the grant (`pump_operation`), the place of the byte and how many are left (`pump_position`), the byte and the last word read (`pump_data`).
All paths share the signals for the end of one byte, `byte_done_w` and `last_byte_w`.

## Open records

A record is open while its bytes may be half written. One bit for each record says so; the firmware reads the bits as words 8 to 15.

| Event | Open bit |
|---|---|
| reset; a new image base, length or map table | all open |
| grant of a WRITE or an ERASE that will write to the image | opens this record |
| WRITE of the whole record ends with `dev_done_o` | closes this record |
| accepted load | all closed |

An ERASE, a WRITE of a part and a failed operation close nothing. Neither does the end of all traffic.

## A capture

A flash write takes seconds, and records can change meanwhile. So the firmware first takes a copy:

1. **ARM.** The capture gets a number. The module gives no grant to a WRITE or an ERASE from now on; the request waits. A READ goes on.
2. **Copy.** The firmware reads the open bits once, right after the ARM, and copies the closed records. For an open one it keeps the bytes of its last good flash copy.
3. **ATTEST.** It succeeds if no WRITE or ERASE was granted since the ARM. One that was granted before may still be writing; its record is open as long as it writes, so no half-written record is copied. Waiting requests are granted again.
4. **ACK**, after the copy is in flash and read back. It quotes the number of the capture. Only what was complete at the ARM counts as saved.

**The hold is bounded.** After `T_HOLD_MS_P` the waiting requests are granted even without an ATTEST. Once a WRITE or an ERASE that changes the image is granted then, the capture cannot be attested any more and the firmware starts again. If none came, a late ATTEST still succeeds.
A request that waited for one capture does not wait for a second: the next ARM is refused until the request is granted.

**A refused ACK.** With the wrong number it changes nothing but the bit that says so. With the right number, but without an ATTEST that succeeded, it ends the capture and the records stay dirty.

The full state table is in [the ownership contract](../../../docs/design/SAVED_STATE_SNAPSHOT_OWNERSHIP.md), section 5.2.

## The load at boot

The firmware sets base, length and map tables, copies the image from flash into the memory, and strobes RELOAD. That claims: the memory holds exactly what flash holds.
The module accepts the claim only if

- no WRITE or ERASE was under way when the last of the settings was written, and none reached the image since then, and
- no load was accepted since the reset, and the image was not in use before.

The image is in use from the first operation that is granted while no clean load is under way. New changes can be in it then, and a RELOAD would mark them all as saved.

**After an accepted load** the firmware marks the image valid, and reads give its bytes. A new base or length takes the mark away.

**After a refused load** the firmware can set everything again and repeat, as long as the image is not in use. Once the image is in use, no load is accepted until the reset, and without an accepted load every ARM is refused. Changes then stay in memory only, and a power cut loses them. The older copy in flash stays, because the firmware writes only attested captures to it. `PP_NVM_STAT` shows this state in the bits `LOAD_ACCEPTED`, `LOAD_PENDING` and `RELOAD_REFUSED`.

The rules and their reasons are in [the ownership contract](../../../docs/design/SAVED_STATE_SNAPSHOT_OWNERSHIP.md), section 5.3.

## What the status says

| Bit | 1 means |
|---|---|
| backed | a writer is there: its last heartbeat is not older than `T_ALIVE_MS_P`, and no loss came after it |
| dirty | a completed record is not in an acknowledged flash copy yet |
| stale | the writer was lost once, and since then it was never back with nothing dirty |
| pending | a producer still holds a change, or a record is open. A changed name keeps it at 1 until the reset, because no part of the design writes names into records yet |

The state is safe in flash when backed is 1 and the other three are 0. They are bits 6, 8, 9 and 11 of `PP_STAT`.
This holds for the module. In split mode it is not built, and the firmware sets these bits from the state of its own store, as [the contract](../../../docs/design/SAVED_STATE_FASTCONNECT.md) says in section 9.2.

**A loss** clears backed. Four events count as one: no heartbeat for `T_ALIVE_MS_P`; neither an accepted ACK nor a RELEASE within `T_COMMIT_MS_P` after a START; an erase, program or verify error that the firmware reports; `alarm_i`.
`alarm_i` stays 1 until the reset, so backed stays 0 until then.
The module goes on serving after a loss. A completed change makes the image dirty and stays so until a later ACK; a power cut before that loses it.

A commit that took too long does not end its capture: the late ACK still counts for dirty. Only a new heartbeat brings backed back.

**Owed** (`nvm_owed_o`) is 1 while a capture is open, also after a loss. A REBOOT's reload reads the flash, so [`KL_reboot_ctrl`](../KL_reboot_ctrl.sv) waits for it to fall. The firmware must therefore send RELEASE only when the flash is idle.

## The contract's words

| In the ownership contract | On this page | In the code |
|---|---|---|
| mutating request | a WRITE or an ERASE | `op_is_mutation_w` |
| deferred | held back, waits | `mutation_deferred_r` |
| the window goes live | the image is in use from now on | `window_live_w` |
| re-base | a new base, length or map table; "the settings" | `rebase_w` |
| load flag | clean load | `load_clean_r` |
| load pending | a load can still be accepted | `boot_load_open_r` |
| rule 9 | no ARM without an accepted load | `load_accepted_r` |

## How to modify

**A new kind of record.** Add its first id, its size and its place in the image, an arm in the decode, and a line in `alloc_f`. Every kind behind it moves.
The firmware and the tools lay out the same image, so [`check_nvm_record_space.py`](../../../scripts/check_nvm_record_space.py) and section 4.2 of the backing store decision change with it.

**A time bound.** All bounds are in ms of one counter. It divides the clock by `CLK_HZ_P / 1000`, rounded down, so with a clock that is not a whole number of kHz all times come out a little shorter. The counter runs freely, so the bounds of the hold, the heartbeat and the commit can end up to 1 ms early.
`T_WSTARVE_MS_P` has to stay well above the longest pause of a healthy initiator. That was 1 cycle, measured on 2026-12-25 in `milan_dp` (`dynmap`, `maprec8`, `maprec4`) and with the real port in `nvm_cosim`: both initiators have all bytes before they ask. Pauses of 296 cycles in `nvm_cosim` come from its bus model. A new initiator needs its own measurement.
`T_COMMIT_MS_P` depends on the flash device: section 9.4 of the backing store decision derives it.

**A status bit.** The words are read through `PP_NVM_SEL`, `PP_NVM_DATA` and `PP_NVM_STAT`. Describe the bit in `scripts/register_descriptions.json`, and write the [register reference](../../../docs/reference/REGISTER_MAP.md) again.

**A step of the pump.** Add the state to `state_e` and its arm in `pump_next_state`. A state without an arm ends the operation with an error.
Then look at each signal that names states: `byte_done_w` and `image_byte_done_w` if a byte can end there, `mem_wr_end_w` if it waits for a write, `starving_w`, `pump_data`, and the outputs behind the pump.
The planted defects of three benches quote these lines, in `nvm_backend/mutate.py`, `nvm_cosim/mutate.py` and `milan_dp/dynmap_mutants.py`. A row whose text is gone stops its bench.

**The contract.** A rule about open records, captures or the load belongs to the firmware too. Change the ownership page, the firmware and the module together.

## Impact and check

An error here can lose a setting, or restore a half-written one after a power cut. The protocol processor, the writer of the channel maps and the firmware use the module.

```
make -C tb/verilator/nvm_backend
make -C tb/verilator/nvm_cosim
make -C tb/verilator/pp_shadow
python3 scripts/check_nvm_record_space.py
```

[The first](../../../tb/verilator/nvm_backend/README.md) runs the module alone. [The second](../../../tb/verilator/nvm_cosim/README.md) runs it with the real firmware. Both also check that planted defects are found.
[README-tests.md](../README-tests.md) lists the larger benches that contain the module.
