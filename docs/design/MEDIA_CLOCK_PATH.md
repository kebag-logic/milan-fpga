<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# The media clock's path: receiver, servo, sample grid, talker

**Level:** HDL developer. You should know what gPTP time, a media clock and a CRF stream are.

A CRF stream carries nothing but time: one timestamp for every 96 samples of a talker's media clock. Four modules turn it into our clock, and our clock into a stream:

- [`KL_crf_rx`](../../hdl/ieee1722/crf/KL_crf_rx.sv), "the receiver", measures the talker's media clock and keeps the counters of this Stream Input.
- [`KL_mmcm_drp_servo`](../../hdl/ieee1722/crf/KL_mmcm_drp_servo.sv), "the servo", steers the audio clock until it runs like the talker's.
- [`KL_media_nco`](../../hdl/ieee1722/crf/KL_media_nco.sv), "the sample grid", divides the datapath's clock down to 48 kHz.
- [`KL_crf_tx`](../../hdl/ieee1722/crf/KL_crf_tx.sv), "the CRF talker", sends our media clock as a CRF stream.

This page holds the reasons behind them. What each port and register does stands in the modules.

## Contents

- **[How it works](#how-it-works)** -- One timestamp from the wire to the audio clock and out again.
- **[The CRF receiver](#the-crf-receiver)** -- How the rate is measured, what breaks it, and what each counter means for CRF.
- **[The servo](#the-servo)** -- Units, limits, discarded windows, and why it moves the clock by phase steps.
- **[The sample grid](#the-sample-grid)** -- How one divider takes a trim without losing a sample.
- **[The CRF talker](#the-crf-talker)** -- What the timestamp contains, and why the tag follows the reservation.
- **[How to modify](#how-to-modify)** -- The changes that come up most.
- **[Impact and check](#impact-and-check)** -- Who depends on these modules, and the commands to run.

## How it works

1. A PDU of the followed stream arrives every 2 ms. The receiver compares its timestamp with the one of 256 PDUs before.
2. The difference to the nominal 512 ms is the talker's rate error in gPTP time. The servo measures the same error of our own audio clock.
3. The servo makes a trim from the difference of the two and moves the audio clock by small phase steps of the MMCM.
4. The audio interface runs on that clock. `KL_media_domain_event` marks each of its frames with the gPTP time at which the frame starts at the pins.
5. `KL_media_grid_align` follows the same frames and trims the sample grid, so that packets and pins keep one pace.
6. The CRF talker takes every 96th of the marked frames as a timing point and sends its time.

There is one master at each step: the talker, the audio clock, the frame at the pins, the sample grid. An AAF stream can be the source as well; `KL_aaf_clock_meter` then takes the receiver's place.

## The CRF receiver

### The rate

A single interval of 2 ms says little, because each timestamp is a few hundred ns coarse. Over 256 intervals the same error is spread over 512 ms.

- **The unit.** `rate_o` is in ns per 512 ms, so 512 is 1 ppm. `KL_aaf_clock_meter` gives the same unit, and the servo does not see which of the two it follows.
- **The ring.** The last 256 timestamps stand in one block RAM. It reads the oldest entry and writes the new one at the same address in one cycle. The rate follows one cycle later.
- **32 bits are enough** in the ring, because the rate is a difference modulo 2^32. The check for a step compares all 64 bits.

A break makes the measurement worthless, because the ring would hold times of two kinds. Three things in a PDU break it:

- **A step** between two timestamps. The limit is 2,048 ns; [TIME_SYNC.md](TIME_SYNC.md#media-boundary) has the calculation.
- **A gap** in `sequence_num`.
- **Either edge of `tu`.** The talker's time may move when it becomes uncertain and again when it recovers. A `tu` that stays set is no break, so the clock can still be followed.

After a break the ring starts with the new PDU. `rate_o` keeps its last value and `rate_valid_o` is low until 256 new intervals are in. The lock is not touched: PDUs still arrive.

### The counters

The ten counters follow the same rules as those of an AAF input: [the listener's counters](LISTENER_PATH.md#the-counters). For CRF these points are different or special:

- **The lock needs eight accepted PDUs in sequence.** An AAF input locks at the first one.
- **SEQ_NUM_MISMATCH and STREAM_INTERRUPTED see a gap before the lock too.** Here the first accepted PDU already gives the number to compare with. An AAF input counts gaps only while it is locked, and not in the first eight PDUs after the lock.
- **A stopped input loses its lock** after 100 ms, and MEDIA_UNLOCKED counts it. A stopped AAF input stays locked while PDUs arrive.
- **FRAMES_RX counts at once.** It adds one in the cycle of each accepted PDU (#726).
- **`tu` stands in another place.** The CRF header has it where the common header has `tv` (IEEE 1722-2016 10.4.5). In the place of the common `tu`, a CRF PDU has the lowest bit of its type, which is always 1 here.
- **LATE_TIMESTAMP** counts a timestamp that is already past. A talker adds the transit time (10.7), and only a stream without a reservation may arrive late (10.6). Milan v1.2 7.3.3 asks for a reservation.
- **EARLY_TIMESTAMP** counts one more than 12 ms ahead: 2 ms of transit time for Class A, and a margin of 10 ms.
- **MEDIA_RESET** counts a toggle of `mr`. The same toggle leaves as `mr_toggle_p_o`, because every stream that takes its time from this clock must toggle its own `mr` (10.4.3). A counter could not carry that: it adds at most one per interval.

### Bind, silence, stop

- **A bind** clears the ten counters and the lock, and forgets the old sequence number and the old `mr` level. The lock falls without a count: with both lock counters at 0, a counted unlock would leave MEDIA_UNLOCKED ahead, which Table 5.6 does not allow.
- **An unbind** while locked counts one unlock at once (#653). It clears no counter (Milan v1.2 5.3.8.10).
- **100 ms of silence** unlocks. The next PDU may come from another talker, so its sequence number and its `mr` level are only stored, not compared.
- **A stopped input** has no playback (5.3.8.7), so it does not count STREAM_INTERRUPTED (#762). Its PDUs do not reach the media clock either, so for the lock they are silence. Its other counters go on.

## The servo

### What it measures

The audio clock gives a tick every 24,576 cycles, 1 ms at its nominal rate. The servo takes the gPTP time of 512 ticks and subtracts the nominal 512 ms. The error is this minus the receiver's rate: positive when our clock is slow.

`CRF_DELTA` (`0x744`), a timestamp minus our time, is not used here. It contains the transit time and the phase of the talker, and neither says how fast a clock runs.

| Quantity | Value | In ppm |
|---|---|---|
| unit of the error and of the trim | 1 | 1/512 |
| `U_MAX_P`, the largest trim | 102,400 | 200 |
| `SLEW_MAX_P`, its largest change per window | 51,200 | 100 |
| `LOCK_THR_P`, the largest error that counts for the lock | 1,024 | 2 |
| `GUARD_THR_C`, the error that discards a window | 2^19 | 1,024 |

The controller adds half the error to its integrator in each window, and a quarter of the error on top. The integrator keeps 8 bits below 1. Without them, each odd error lost half a unit, and the phase drifted by up to 1.95 ns per second (#764).

The controller works in seven steps, one per cycle. In one cycle the path from the gPTP time to the trim took about 22 ns. A window is 512 ms long, so seven cycles do not matter.

The phase term under a CRF source is a part of the same integrator: [Phase alignment](MEDIA_CLOCK_FOLLOWING.md#phase-alignment).

### Windows that do not count

A window is thrown away when its length says nothing about our clock:

- **A step of the gPTP time** (#539). A normal cycle moves the time by less than 384 ns, and the smallest step of the gPTP plane is 20 us. More than 4,096 ns in one cycle is therefore a step. The next tick starts a new window.
- **A slew** (#545). The gPTP time runs at a changed rate for a while. Each window that overlaps it is discarded, also when only one sample does.
- **An error above 1,024 ppm.** The trim is limited to 200 ppm, so a larger error is no clock. After four in a row the window starts anew, and a lasting disturbance cannot block the servo. A good window, a step or a slew starts this count again.

A threshold alone could not find the steps: 100 us in one window looks like 195 ppm, which a real pull-in also reaches.

When the receiver's lock falls, the servo goes to HOLDOVER and keeps the trim. When it returns, two windows are left out, so the first one that counts has only new intervals.

### Why phase steps

The MMCM can shift its output while it runs, one step at a time. A step is 1/56 of a VCO period. A constant row of steps is a constant change of frequency, without a glitch and without a limit to the sum (UG472). A step takes 14 cycles of `ps_clk_i`: 12 in the MMCM and two in the servo.

| | Default clock plan | Plan of a build whose TDM clock is not 24.576 MHz |
|---|---|---|
| VCO | 1,056.76 MHz | 1,081.34 MHz |
| CLKOUT0 divider | 43 | 44 |
| audio clock without trim | -10.64 ppm | -0.66 ppm |
| one step | 16.9 ps | 16.5 ps |
| most ppm at 200 MHz and 14 cycles per step | 241 | 236 |

The divider port (DRP) cannot do this work. Its finest step is 1/8 of a divider: 2,907 ppm at a division by 43. Each write also needs a reset of the MMCM, and the audio clock stops until it locks again.

### The divider check

On each start the servo reads both registers of CLKOUT0 and compares the divider's fields with the values for a division by `CLKOUT0_DIV_P`: HIGH and LOW in the first register, EDGE and NO_COUNT in the second. The result is only reported, in `MCSRV_STAT`, unless `MCSRV_CTRL` allows a repair. That bit is 0 after reset.

A repair keeps the order of XAPP888: let the phase steps under way end, hold the reset, open PowerReg, read and write each register, release the reset, wait for the lock. From the reset to the lock the audio clock is off.

- **Only the divider's fields change** (#1192). The other bits go back as they were read. One of them is MX, at 01 for the fine phase shift. With 00 the registers verify, but the audio clock no longer follows the phase steps. XAPP888 v1.8 asks for 00 during a reconfiguration. Keeping 01 is an exception, tested on a Zynq-7020.
- **A repair that has begun is finished**, also when the source is deselected (#1198). A deselection during a check or a repair waits for its end, then the state goes to IDLE. No repair begins after it. A reset of the datapath still cuts a repair.
- **The lock after a repair has a limit** of 2^17 cycles of `clk_i`, then the state is FAULT. After a deselection it goes on to IDLE, so read bit 5 of `MCSRV_STAT`, locked, as well.
- **Each register access has a limit** of 1,024 cycles of `clk_i` (#1227), then the state is FAULT as well. FAULT releases the MMCM's reset, so the audio clock runs again. This FAULT stays until a reset of the datapath, also without a source: the access is still open in the MMCM, and its late answer would pass for the answer of the next one. A write that was given up may still take effect later, outside the MMCM's reset.

**The builder passes the division.** The parameter goes from the builder through `AUDIO_MMCM_DIV_P` of `milan_datapath` to the servo: 43 by default, 44 for the other plan. The servo derives both register values and its gain from it (#1192).

**Leave the repair bit at 0 until three checks have passed.** The build has the masks of #1192; a board with it reads bit 3 of `MCSRV_STAT`, verified, set and bit 4, mismatch, clear; and on that board the audio clock follows the phase steps. The [register notes](CSR_REGISTER_NOTES.md#mcsrv_ctrl-offset-0x8fc) say how to check each.

## The sample grid

The datapath's clock is no multiple of 48 kHz. At 100 MHz a period is 2,083 cycles and a rest of 16,000/48,000. The grid adds the rest up and makes a period one cycle longer when the sum passes 1.

The trim changes the rest, in steps of one clock hertz: `rate change = -trim / CLK_FREQ_HZ_P`. At 100 MHz one step is 0.01 ppm. A positive trim makes the grid slower. The servo's sign is the opposite, so the module turns it round.

- **The largest trim is 320 ppm** at 50 and 100 MHz: 16,000 and 32,000 steps. Beyond it one correction per period would not be enough, and a sample would be lost. The module refuses such a parameter when it is built, and limits both inputs.
- **The count is compared with "at or past the end"** (#617). A new trim can move the end below the count. With "equal" the counter ran on until it wrapped, and samples were lost. Now such a period ends at once, one or two cycles late, and no sample is lost. The grid is shifted by these cycles once; its rate does not change.
- **No DSP block.** The factor is a constant, so a few adders are faster: a DSP takes about 5 ns of the 10 ns at 100 MHz.
- **A register behind the trim.** Without it the path from the command to the counter took 12.3 ns.

Without a clock source the trim is 0, and the grid is the plain divider. INTERNAL is a source as well: there the grid follows the frames of our own audio clock (#629).

## The CRF talker

### The timestamp

A timing point is every 96th frame at the audio pins. AAF talkers stamp the same frames, so all streams of this device lie on one grid (IEEE 1722-2016 4.3.5). A timestamp is the sum of three numbers (10.7, Equation 14):

1. **The time of the frame**, as `KL_media_domain_event` measured it. A listener thus measures our real audio clock.
2. **The transit time**, rounded up to whole periods, so that it is never cut short. It is the presentation time offset of this output, 2 ms by default, which is exactly 96 periods. A period is 62,500/3 ns, so the result in ns is rounded up once more and is less than 1 ns above the whole periods.
3. **T_C**, the time from the frame to the last beat of the PDU, again in whole periods (#773). It is 41,667 ns on the 1x1 build with TDM8.

`milan_datapath` rounds the transit time in `KL_mtt_round`, because GET_STREAM_INFO must show the same value. The talker's own divider is then not built. T_C is not in the value that a controller reads.

When the previous PDU still waits for the MAC, the timing point is left out. The next PDU has its own true time and the next sequence number. A receiver sees an interval of 4 ms, which is a step for ours: it starts its ring again.

### `mr` and the tag

- **`mr` is only passed on.** `KL_media_clock_restart` decides when it toggles and keeps it for 8 PDUs (10.4.3). It counts them with `mr_last_o`, the level of the last PDU that was sent.
- **The tag follows the reservation.** A bridge floods a tagged stream that nobody has declared, and it then disturbs the reserved traffic of others. The datapath therefore sets `vlan_en_i` from the Talker Advertise state of this stream, and no register can set it alone.
- **Tagged and untagged frames are both 60 octets.** The tag takes its four octets from the padding.

## How to modify

- **Another cause for a break** goes into `rate_break_w` of the receiver. Give it a planted defect in `tb/verilator/crf_rx/mutants.py`.
- **Another clock plan** changes `CLKOUT0_DIV_P` of the servo, through the builder. The gain follows: 56 steps per VCO period, times the VCO periods in a tick, divided by a million and rounded. This is 59 for a division by 43 and 61 for 44.
- **Another sample rate** touches all four: the profile in the receiver and the talker, `FS_HZ_P` in the servo and the grid, and the reduction factor 16,000, which must divide the rate.
- **Another clock for the datapath** changes the largest trim of the grid. The module derives it.

## Impact and check

`milan_datapath` builds all four; `MCSERVO_P = 0` leaves the servo out. The CSR groups at `0x740` and `0x750` show the receiver and the talker, and `0x8F8` and `0x8FC` the servo.

```sh
make -C tb/verilator/crf_rx         # the receiver, also behind our own talker, with planted defects
make -C tb/verilator/crf_tx         # the talker
make -C tb/verilator/mmcm_servo     # the servo against a model of the MMCM
make -C tb/verilator/mmcm_servo_autorepair  # the divider check and the repair, for both divisions, with planted defects
make -C tb/verilator/media_nco      # the grid against the plain divider, and at every change of the trim
make -C tb/verilator/media_phase    # the loop from the CRF stream to the pins
```
