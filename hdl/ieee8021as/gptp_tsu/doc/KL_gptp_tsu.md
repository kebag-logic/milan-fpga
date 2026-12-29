# Entity: KL_gptp_tsu

- **File:** `hdl/ieee8021as/gptp_tsu/KL_gptp_tsu.sv`, with the record's type in `KL_gptp_tsu_pkg.sv`
- **Spec:** IEEE 802.1AS-2011 8.4.3 (timestamps), 11.4.2 (message types)

**Level:** HDL developer. You should know what a gPTP event message is and how the [gPTP plane](../../../../docs/design/GPTP_PLANE.md) takes its times.

The unit gives the time of every gPTP event message that one port receives or sends. It is for a gPTP that runs in firmware (#884).
**No product builds it today.** The fabric plane owns gPTP, and the mailbox has no channel for these times yet.

The ports, the parameters and the behaviour at a reset have their texts in the module. This page does not repeat them.

## Contents

- **[How it works](#how-it-works)** -- The time of a received frame, and the record of a sent one.
- **[How good the times are](#how-good-the-times-are)** -- Compared with the plane's module, and with the true time.
- **[Size](#size)** -- LUT, FF and block RAM of the unit.
- **[What a Pdelay responder in fabric would cost](#what-a-pdelay-responder-in-fabric-would-cost)** -- The size of a draft, what it does, and what its neighbour sees.
- **[How to modify](#how-to-modify)** -- What must hold for the seal, the speed and the queue.
- **[Impact and check](#impact-and-check)** -- Who uses the unit, and the bench to run.

## How it works

1. **Receive.** On the first beat the unit keeps the PHC's time, less the board's receive latency. On the last beat `rx_event_o` says that the frame was a whole event message. The reader takes the time together with that beat.
2. **Transmit.** `KL_gptp_gmii_launch` reports each frame that left the MAC. The unit goes back from the arrival of the report to the moment the frame left, and adds the board's latency to the wire.
3. **Record.** One record for each sent event message goes into a queue. The reader finds its frame by messageType and sequenceId.
4. **No time.** A frame whose time is not certain still gets a record, with `ok` at 0. That happens after a step of the PHC, for a frame cut short, and until the observer has shown its generation after a reset.

## How good the times are

The bench gives the same 6,000 reports to the unit and to the plane's `KL_gptp_txret`. Every answer is equal, to the nanosecond, at GMII and at MII, and so is every refusal.
With the real observer on a clock of its own, the times stay inside the limits that the plane's page gives:

| Speed | Error against the true time | Limit |
|---|---|---|
| GMII, 1 Gbit/s | -4.9 to +9.3 ns | ±11.2 ns |
| MII, 100 Mbit/s | -9.9 to +9.8 ns | ±12.6 ns |

## Size

Yosys, out of context, mapped to the 7 series. These are not Vivado figures, and none is calculated from them.

| Shape | LUT | of them as RAM | FF | Block RAM |
|---|---:|---:|---:|---:|
| GMII only (default) | 258 | 60 | 300 | 0 |
| Switches between GMII and MII | 262 | 60 | 301 | 0 |

```sh
syn/yosys/ooc.sh KL_gptp_tsu
OOC_CHPARAM=MII_SWITCH_P=1 syn/yosys/ooc.sh KL_gptp_tsu
```

## What a Pdelay responder in fabric would cost

If gPTP moves into firmware, the answer to a neighbour's Pdelay_Req has a time limit, and the firmware must keep it under full load.
A small responder beside this unit would take that away from the CPU. A draft was written to get its price. It is not in this repository's tree.

| For one port, the same Yosys command | LUT | of them as RAM | FF | Block RAM |
|---|---:|---:|---:|---:|
| Responder alone | 483 | 44 | 206 | 0 |
| Responder and unit, GMII only | 735 | 104 | 506 | 0 |
| Responder and unit, both speeds | 742 | 104 | 507 | 0 |

**What the draft does.** It takes a Pdelay_Req with its time t2 and sends Pdelay_Resp. It waits for the record with t3 and sends Pdelay_Resp_Follow_Up.
Each of the two frames is complete 76 clocks after its time is known, 1.5 µs at 50 MHz.
A short bench checks both frames octet by octet. It also asks during an answer, inside a flood, and while the link falls. Twenty planted defects each fail it.

**What the neighbour sees.** One request is held while another is answered. A newer one replaces it, and the older one gets no answer.

- A neighbour sends one request every 900 to 1,500 ms (Milan v1.2 Table 4.1). It never replaces its own request, so alone it loses nothing.
- A loss takes a second sender, whose request ends while one is held. A single loss changes nothing: 802.1AS allows three lost responses in a row (`allowedLostResponses`).
- On a line full of requests at 100 Mbit/s, a sender with one request in 41 lost 5 of 98, never two in a row.
- On a full line at 1 Gbit/s it lost 80 of 98, up to 10 in a row. It would then clear `asCapable`.
- If t3 is lost, no Follow_Up goes out. That is a lost response too.
- If the link falls, a frame that has begun is finished. No other begins, and a held request is dropped.

**Not in the price.** The place in the transmit arbiter, and the rule that stops the firmware from answering too. The way to the MAC must store a whole frame, as `KL_ctl_tx_fifo` does.

## How to modify

- **The corrections and the test of the PHC** are the plane's. Change them in `KL_gptp_txret` and here together: the bench compares the two on every report.
- **The seal.** The generation is always 1. That is safe only because the unit makes no record before its first request, and asks again after a report of zeros. The module's text says why.
- **The speed.** `mii_i` must be in this clock's domain. A frame that is on the wire while the speed changes gets no time or a time of its own speed.
- **The queue.** A record that finds no place is lost and counted in `dbg_drop_o`. Its frame then never gets a time, so the queue must hold more than the firmware can send at once.

## Impact and check

Only its bench and one out-of-context Yosys top build the unit, so no image changes with it.

```sh
make -C tb/verilator/gptp_tsu
```

The [bench's page](../../../../tb/verilator/gptp_tsu/README.md) lists what it checks and plants.
