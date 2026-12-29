# Entity: KL_gptp_tsu

- **File:** `hdl/ieee8021as/gptp_tsu/KL_gptp_tsu.sv`, with the record's type in `KL_gptp_tsu_pkg.sv`
- **Spec:** IEEE 802.1AS-2020 8.4.3 (timestamps), 11.3.9 (the point in the frame), 11.4.2 (message types)

**Level:** HDL developer. You should know what a gPTP event message is and how the [gPTP plane](../../../../docs/design/GPTP_PLANE.md) takes its times.

The unit gives the times of the gPTP event messages that one port receives or sends. It is for a gPTP that runs in firmware (#884).
**No product builds it today.** The fabric plane owns gPTP, and the mailbox has no channel for these times yet.

The ports, the parameters and the behaviour at a reset have their texts in the module. This page does not repeat them.

## Contents

- **[How it works](#how-it-works)** -- The time of a received frame, and the record of a sent one.
- **[When no record comes](#when-no-record-comes)** -- The launches that the firmware never hears of.
- **[What the firmware must do](#what-the-firmware-must-do)** -- Five rules that keep a time with its own frame.
- **[How good the times are](#how-good-the-times-are)** -- Compared with the plane's module, and with the true time.
- **[Size](#size)** -- LUT, FF and block RAM of the unit.
- **[What a Pdelay responder in fabric would cost](#what-a-pdelay-responder-in-fabric-would-cost)** -- The size of a draft, what it does, and what its neighbour sees.
- **[How to modify](#how-to-modify)** -- What must hold for the seal, the speed and the queue.
- **[Impact and check](#impact-and-check)** -- Who uses the unit, and the bench to run.

## How it works

1. **Receive.** On the first beat the unit keeps the PHC's time, less the board's receive latency. In the clock that takes the last beat, `rx_event_o` says that the frame has the header of an event message. The reader takes the time together with that beat, and checks the frame's length itself.
2. **Transmit.** `KL_gptp_gmii_launch` reports each gPTP frame whose sequenceId it saw leave the MAC. The unit goes back from the arrival of the report to the moment the frame left, and adds the board's latency to the wire.
3. **Record.** Each reported launch of an event message puts one record into a queue. It has the messageType, the sequenceId and the time.
4. **No time.** A time that is not certain is not given: `rx_ok_o` is 0, or the record has `ok` at 0.
   - The PHC was stepped in the interval that the time goes back.
   - The frame was cut before its sequenceId.
   - The observer has not yet shown its generation after a reset.
   - The report came within 16 clocks of 20 ns after the echo of that generation. It can have waited behind the echo, and then its time would be up to 0.26 µs late.

A time belongs to the scale that the PHC had when it was taken. A step after that does not change it.

## When no record comes

A record is the observation of a launch. If it has a time, the first 46 octets of the frame left, and not certainly the whole frame. Without a time even those 46 are not certain.
These launches give no record:

- One whose report comes in the first 257 clocks after the unit's reset (5.1 µs). Nothing counts it. The report comes when the sequenceId leaves, so a frame that began in this time can still give a record.
- One that finds the queue full. `dbg_drop_o` counts it, and the next record has `missed` at 1.
- One that a reset of the MAC's transmit side cuts before its sequenceId, or whose report is crossing at that moment. The link guard and a change of speed make such a reset.
- One that the observer does not take for gPTP.

A frame that is cut can also leave a record without a time whose messageType or sequenceId was only partly read.
Two frames can have the same messageType and sequenceId, for example two Pdelay_Resp to different neighbours. Their records come in the order in which the frames left.

## What the firmware must do

The unit cannot tell the firmware that a record will never come, or for which of two equal frames one is. Five rules keep a time with its own frame:

1. Have one event message outstanding for each port, and send the next one only when this one is closed.
2. Close it with the record that has its messageType and sequenceId, or after 10 ms without one. A record with `ok` at 0 closes it too, without a time. Drop a record with another messageType or sequenceId, and let the 10 ms run on.
3. After those 10 ms, after a record with `missed`, after a change of the link or its speed, after a reset of the unit, and when the firmware itself starts: send no event message for 10 ms, then empty the queue. After that no late record can come.
4. Send no Follow_Up and no Pdelay_Resp_Follow_Up for a message that was closed without a time.
5. Do the same if the PHC was stepped between the two times of one exchange, for example between t2 and t3 of an answer. Each of the two times is good, but their difference is not.

**Why 10 ms.** A frame can wait behind the 15 that the firmware's transmit ring holds. At 100 Mbit/s with a quarter of the line left for them, that is 7.4 ms. A later answer to a neighbour would be of little use anyway.
The way from the ring to the MAC is not built yet, so this number must be checked with it.

## How good the times are

The bench gives the same 6,000 reports to the unit and to the plane's `KL_gptp_txret`. Every answer is equal, to the nanosecond, at GMII and at MII, and so is every refusal.
With the real observer on a clock of its own, the times stay inside the limits that the plane's page gives:

| Speed | Error against the true time | Limit |
|---|---|---|
| GMII, 1 Gbit/s | -5.3 to +9.7 ns | ±11.2 ns |
| MII, 100 Mbit/s | -10.0 to +9.8 ns | ±12.6 ns |

These are 450 frames in simulation, each sent alone after the reset was over. Another 1,280 frames leave near an echo: none gets a wrong time, and those whose report waited get none.
What the pads and the PHY add is not in these numbers. At 10 Mbit/s every time would be wrong by 33 µs, so the unit is for GMII and for MII at 100 Mbit/s only.

## Size

Yosys, out of context, mapped to the 7 series. These are not Vivado figures, and none is calculated from them.

| Shape | LUT | of them as RAM | FF | Block RAM |
|---|---:|---:|---:|---:|
| GMII only (default) | 266 | 60 | 307 | 0 |
| Switches between GMII and MII | 269 | 60 | 308 | 0 |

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
| Responder and unit, GMII only | 739 | 104 | 512 | 0 |
| Responder and unit, both speeds | 757 | 104 | 513 | 0 |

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

**A step of the PHC between t2 and t3.** Then the answer must not be completed: no Pdelay_Resp_Follow_Up goes out. The fabric plane does not do that yet (#1337). The same rule holds for a gPTP in firmware and for this responder, and the next step of #884 checks it in both. The draft does not have it.

**Not in the price.** The place in the transmit arbiter, and the rule that stops the firmware from answering too. The way to the MAC must store a whole frame, as `KL_ctl_tx_fifo` does.

## How to modify

- **The corrections and the test of the PHC** are the plane's. Change them in `KL_gptp_txret` and here together: the bench compares the two on every report.
- **The resets.** Two rules. The unit stops a simulation that breaks one; nothing in the hardware checks them:
  - `rst_n` must be the signal that is `dp_rst_n` of the observer.
  - Each reset by it must reset the observer's MAC side (`eth_rst_n`) too. That reset must begin before `rst_n` ends, and last for 8 clocks or more from when both are on. Otherwise the observer's crossing can stand still, and no report comes until the MAC side is reset.
  - The MAC side alone may be reset at any time.
- **Which boards keep the second rule.** With GMII and MII, LiteEth holds the MAC side in reset after each reset of the system clock. The RGMII PHY of the Zynq board does not: a loss of the PLL's lock alone resets the bus side only. The plane is safe, because `KL_gptp_txret` asks the link guard for a recovery after each of its resets. Without the plane, the next step of #884 must ask for it.
- **The seal.** The generation is always 1. That is safe only because the unit makes no record before its first request, and asks again after a report of zeros. The module's text says why.
- **The time after an echo** is the longest way of a report that waited: 6 clocks of the MAC at MII and 4 of the unit. The unit computes it from its own clock: 16 clocks of 20 ns, or 28 of 10 ns. A change in the observer's crossing changes it.
- **The received stream** must be the MAC's own and never be stopped at a frame's first beat. Behind a FIFO the times would be late without a sign.
- **The speed.** `mii_i` must be in this clock's domain. A frame that is on the wire while the speed changes gets no time or a time of its own speed.
- **The queue** must hold more than the firmware can send at once.

## Impact and check

Only its bench and one out-of-context Yosys top build the unit, so no image changes with it.

```sh
make -C tb/verilator/gptp_tsu
```

The [bench's page](../../../../tb/verilator/gptp_tsu/README.md) lists what it checks and plants.
