<!-- SPDX-FileCopyrightText: 2026 Kebag Logic -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# gptp_tsu -- the timestamp unit for a gPTP in firmware

This bench checks [`KL_gptp_tsu`](../../../hdl/ieee8021as/gptp_tsu/doc/KL_gptp_tsu.md) (#884) beside the plane's own `KL_gptp_txret`.
Both read the same reports and the same PHC, so the unit's times are the times that the fabric plane would use.

Two shapes run side by side: one that switches between GMII and MII, with a latency of its own for each direction and speed, and one with fixed MII timing and a transmit latency longer than its correction.

| Group | What is checked |
|---|---|
| R | Which received frames get a time, and which time: every messageType, other destinations and EtherTypes, short and damaged frames, stalls, frames without a gap, a step of the PHC at every clock of the receive latency |
| T | The time from a report, the ways to lose it, the queue of 32 and its mark for lost records, the counters, the seal, a report at every clock after an echo |
| C | 6,000 reports to the unit and to `KL_gptp_txret`: every time and every refusal equal, in both shapes |
| O | The real observer on a clock of its own: the error against the true time, both speeds; the resets; 1,280 frames that leave near an echo |

`make run` also shows what the unit refuses: a reset of the observer's bus side that is not its own, and parameters of 0 or of a wrong shape.

`mutants.py` plants 57 defects in copies of the module. Each must build, run to its final tally and fail its named checks.

Not checked here:

- The way of a received frame's time to the firmware. #966 sent it behind the frame, in `KL_ctrl_split`. That changes the mailbox contract, so its checks and plants come with that step.
- What a synchroniser does at an unlucky edge. The 16 clocks after an echo allow one clock more for each.
- The pads. The true time is that of the first symbol at the observer's own clock edge, as in [`gptp_txts`](../gptp_txts).

```sh
make            # the run, then every planted defect
make run        # the run alone
make mutants    # the planted defects alone, MUTANT_JOBS at once
```

Exit 0 = PASS; the tally line is the record.
