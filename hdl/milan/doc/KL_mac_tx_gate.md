# KL_mac_tx_gate

**Level: Developer · MAC transmit path · lets a gPTP or control frame start only when no other one is in the MAC**

[`KL_mac_tx_gate`](../KL_mac_tx_gate.sv) keeps at most one lower-class frame (gPTP or control) inside the MAC at any
time. So a class A PDU waits behind at most one lower frame, the one-frame interference a non-preemptive
strict-priority port has (IEEE 802.1Q-2022 8.6.8.1), and never behind a MAC filled with lower frames (#1115, #1118).
It stands in `milan_datapath`, beside the last arbiter before the MAC port, which reads its `open_o`.
Its place in the transmit path is in [`FPGA_DESIGN.md`](../../../docs/fpga/FPGA_DESIGN.md), section 1.2.

## Contents

- **[How it works](#how-it-works)** -- What is counted, what closes the gate and what opens it, a reset, a lost frame and the timer.
- **[How to modify](#how-to-modify)** -- The two parameters, and what another MAC has to supply.
- **[Impact and check](#impact-and-check)** -- What can break and the benches that would see it.

## How it works

**The position of a frame.** The MAC sends frames in the order it takes them. The gate counts the frames the MAC has
taken and not sent: one up on the last beat of each frame the MAC port admits (`mac_took_i`), one down on each flip of
`mac_txend_tgl_i`, which the MAC makes on the last octet of every frame it hands its PHY. When a lower frame is
admitted (`mac_took_lo_i`), the count is the number of frames ahead of it. Each later end counts that number down, and
the end that finds it at 0 is the lower frame's own: the gate opens. So a lower frame holds the gate until it has left
the MAC, not until it starts on the line. An admission and an end on the same clock leave the count as it was; the end
is the oldest frame's.

**Class A never closes it.** A lower frame that starts behind class A delays no class A frame, so it is allowed. If
class A frames counted, a stream timed to arrive as the gate opens could keep it shut, and a lower frame would have no
bound.

**Only a proven-empty MAC clears the counts.** Three inputs tell the gate about a reset:

| Input | Meaning | Effect |
|---|---|---|
| `recovery_i` | the MAC's transmit side is in reset (the link guard's, automatic or by `LINK_CTRL[1]`), or a flushed frame's suffix is being discarded | closed on these clocks |
| `drop_i` | the MAC port destroys what it takes: `recovery_i` ORed with the reset of the crossing into the MAC, which releases two clocks after the guard's | no admission is counted. The gate stays closed on the clock after it, so the first lower beat comes on the clock after the crossing's release |
| `forget_i` | every frame the MAC held is gone: the guard's reset with its eth-side reset, inside every episode with the guard on | the counts are cleared |

Ends are counted on every clock but those of `forget_i`.

**The quarantine.** A reset (`reinit_i`) that ends with no `forget_i` in it held the sys side alone: `LINK_CTRL[1]`
with the guard off. The counted frames it destroyed never end, and the eth side may send old frames again, so no end
after it is evidence. From its end the gate is closed for the lower classes, with `to_evt_o` raised once and `stuck_o`
high, until the next `forget_i`: any episode with the guard on (`LINK_CTRL[2]` = 0, then `LINK_CTRL[1]`).

**A frame lost without a reset.** The MAC's loopback diverts frames, and the gate cannot tell whose end it sees. A lost
lower frame's gate opens on a later end of any class: the next one if the gate counts nothing ahead of that frame,
otherwise one end later for each frame it counts ahead. Each lost frame leaves the count one high, so every later lower
frame holds the gate that many ends beyond its own, until a guard-on reset.

**The timer never opens the gate.** A lower frame normally leaves in less than `TO_CYC_P` clocks: all the line time the
MAC can owe ahead of it plus its own, at the slowest rate the MAC runs. After `TO_CYC_P` closed clocks without its
end, the gate raises `to_evt_o` once, the datapath's sticky abort bit, and `stuck_o` while it stays closed. It stays
closed for the lower classes alone. Outside the quarantine a late end still opens it, and so does the next `forget_i`.
So the timer reports that gPTP and control have stopped, never stops class A, and never lets a second lower frame into
the MAC.

**The counts saturate.** An end with nothing counted, such as a late one after a forget, never wraps them.
`CNT_MAX_P` is above the frames the MAC can hold, so while no frame is lost the top is never reached. Repeated losses
can bring the count there, even with an empty MAC; it then stays at the top until ends or a guard-on reset lower it.

**It never cuts a frame.** [`adp_tx_arbiter`](../../ieee17221/adp/doc/adp_tx_arbiter.md) applies `open_o` to a first
beat only, in its unlocked grant (`lo_open_i`).

## How to modify

- **The clock, the MAC's depth or its slowest rate.** `milan_datapath` derives `TO_CYC_P` (`MAC_GATE_TO_CYC_C`) and
  `CNT_MAX_P` (`MAC_GATE_CNT_MAX_C`) from them. Change the statement there, not the defaults here.
- **Another MAC.** It has to flip `mac_txend_tgl_i` once per frame, on the last octet it hands its PHY, for frames of
  every class. Frame ends must be far enough apart for the synchroniser: 84 octet times today.
- **Another reset of the MAC.** Decide first whether it empties both sides. Only one that does may drive `forget_i`.

There is no register that switches the gate off: it is autonomous.

## Impact and check

A gate that opens too early lets class A wait behind two lower frames. One that stays closed stops gPTP and control:
`stuck_o` and the abort bit show it ([`BAREMETAL_FIRMWARE.md`](../../../docs/integration/BAREMETAL_FIRMWARE.md)).
The benches are listed in [`README-tests.md`](../README-tests.md):

```sh
make -C tb/verilator/adp_tx      # the gate alone, then behind the arbiter
make -C tb/verilator/milan_dp    # in the datapath
```
