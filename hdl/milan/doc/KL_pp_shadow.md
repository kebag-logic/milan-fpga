<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# `KL_pp_shadow`: the protocol processor in the datapath

**Level:** HDL developer. You should know what ADP, AECP, ACMP and SRP do ([the glossary](../../../docs/GLOSSARY.md)).

[`KL_pp_shadow`](../KL_pp_shadow.sv) connects the protocol processor, a submodule, to [`milan_datapath`](../milan_datapath.sv).
The processor is the control plane of the device.

It exists only with `CTRL_SPLIT_P = 0`. With 1 the firmware is the control plane, and the datapath has [other modules](../../../docs/design/MAILBOX_SPLIT.md) instead.

## Contents

- **[How it works](#how-it-works)** -- What goes straight through, and what the module does itself.
- **[Frames in and out](#frames-in-and-out)** -- From words to bytes and back.
- **[The saved state](#the-saved-state)** -- Two writers and one store.
- **[The restore at boot](#the-restore-at-boot)** -- What the result says.
- **[How to modify](#how-to-modify)** -- A frame type, a port, a producer of saved state.
- **[Impact and check](#impact-and-check)** -- Who depends on the module, and the commands to run.

## How it works

Most of the ports go straight to the processor. When a controller asks for counters, channel maps or stream state, the processor asks `milan_datapath` for one word at a time.
The state of SRP, ACMP and ADP comes back as levels that the datapath reads in every clock.

Three memory ports leave the module: the entity model, the buffer for AECP responses, and the saved records.

The module itself does four things: it moves the frames, it shares the store of the saved state, it judges the restore, and it keeps a register access until the processor has answered.

## Frames in and out

**Receive.** The module only reads the MAC's stream; it cannot stop it. The processor takes one byte in a clock, which is slower than a gigabit link at the shipping clock. So the module picks first and slows down after:

1. The first word of a frame has the destination address, the second one the EtherType. With the second word the decision is made.
2. These frames go into a FIFO: EtherType `0x22F0` with any address, MSRP (`0x22EA`) and MVRP (`0x88F5`) only with their own address. Any other frame is ended after its second word and forgotten.
3. The words leave the FIFO byte by byte, with one clock without a byte between two words.

Audio and clock streams with a VLAN tag do not match: bytes 12 and 13 hold the tag. Streams with `0x22F0` at bytes 12 and 13 use the FIFO and count in `rx_frames_o` when delivered. The processor's validator can discard them on destination or subtype.

An accepted frame that finds the FIFO full, or that is longer than the FIFO, is lost and counted in `rx_drops_o`.

**Send.** The processor sends the frames of all its protocols in one stream of bytes. The module packs them into words for the MAC. While a full word waits, the processor waits.

## The saved state

[`KL_nvm_backend`](KL_nvm_backend.md) stores the records. It serves one command at a time, and two sides use it:

- the processor, for bindings, settings and names;
- the map writer, `KL_map_records` in `KL_chan_maps`, for the channel maps (#637).

A side keeps the store until its command has ended and it asks for nothing more. Then the other side can have it.

**The map writer can give up** a command that was granted. The module then takes what is left of a READ. A WRITE gets no more bytes. Only a wait for another byte times out: an outstanding memory write can block both sides until reset. No other command starts before the store has ended the old one.

**Pending** (`nvm_pend_o`) is 1 while a writer reports a change, and while a record is open in `KL_nvm_backend`. All records are open after a reset, until the image is loaded.
A 0 alone does not say that everything is saved. Check `nvm_backed_o` and `nvm_dirty_o` too, and `nvm_alarm_o`: a writer may clear the record on success or on give-up, and a give-up raises the alarm. A new change on that edge wins.
`nvm_owed_o` is another thing: it passes on that `KL_nvm_backend` has a capture open, and holds back only the reload of a REBOOT.
A changed name keeps pending at 1 until the next reset, because this device does not claim yet that a name survives a power cycle ([section 18.3](../../../docs/design/SAVED_STATE_MATERIALIZATION.md)).

## The restore at boot

The firmware loads the image from flash and starts the restore with `PP_CTRL[1]`. It has to do so after every reset, also with an empty flash: without a restore the processor sends no ADP and answers neither AECP nor an ACMP listener command.

| Output | 1 means |
|---|---|
| `restore_done_o` | the restore ended. It does not say that it was good. After a `restore_closed_o` it stays 0 |
| `restore_fail_o` | there was an error, or the image was not valid all through the restore |
| `restore_blank_o` | it ended without an error in the processor, and no record was valid |
| `restore_rb_o` | the settings went back to their defaults after an error |
| `restore_closed_o` | the settings cannot be used: no ADP and no AECP until the next reset |

**Why the image counts.** Without a valid image the store gives `0xFF`. The processor finds no record and calls that an empty device, and the status would show no error although a saved binding was lost (Milan 5.3.8.2).
So the module remembers whether the image was valid in every clock of the restore. An image that becomes valid later does not repair the result.

Only a clean completion of the settings starts the restore of the channel maps in `KL_map_records`. After a return to defaults the maps keep their reset values. `PP_STAT` shows both results together.

## How to modify

**A new kind of control frame.** Add it to `accept_w`. The processor has the same list in its module `KL_pp_rx_validator`: both need the new kind. A frame that `accept_w` does not know is dropped, and nothing counts it.

**A new port of the processor.** Pass it through with the same name and describe it here only if this device does something special with it. The firmware needs the same values in the other control plane, so run the mailbox check below.

**A new producer of saved state.** Its "not in the image yet" has to be part of `nvm_pend_w`, or the status says "saved" too early. It has to be 1 from the clock of the change itself, before the producer's own register takes over.
A producer that can give up also has to be part of the alarm: `alarm_i` of the backend and `nvm_alarm_o`. If it writes records of its own, it needs a place in the arbiter `dev_face_arb`.

**Restore times.** The processor derives them from `CLK_HZ_P`. Do not set them here.

## Impact and check

Every controller speaks to the device through this module.

```
make -C tb/verilator/pp_shadow
make -C tb/verilator/nvm_cosim
python3 sw/mailbox/publication_census.py --check
```

[The first](../../../tb/verilator/pp_shadow/README.md) runs `milan_datapath` with this module and the real processor. [The second](../../../tb/verilator/nvm_cosim/README.md) has a copy of the restore's verdict, so change both together. The third checks each value that the datapath reads against the contract that says who publishes it. It reads the hardware only: firmware that stops writing a field does not show there.
[README-tests.md](../README-tests.md) lists the larger benches that contain the module.
