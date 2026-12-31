<!-- SPDX-FileCopyrightText: 2026 Kebag Logic -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->

# milan_dp_mclk: media-clock following at the root (#629)

This suite runs the `milan_datapath` rows of the
[media-clock following design](../../../docs/design/MEDIA_CLOCK_FOLLOWING.md#simulation)'s
test plan. The datapath follows INTERNAL, one AAF Stream Input or the CRF
input, through the real decode, reference mux, AAF clock meter, servo,
restart request and CLOCK_DOMAIN counters.

## Contents

- **[The elaboration](#the-elaboration)** -- The two-stream shape, the 4 MHz fabric and true-ratio audio clocks, the modelled MMCM fine phase shift and the `tu` test double.
- **[The legs](#the-legs)** -- The planted talker offsets and which rows legs A, B and C run.
- **[Mutants](#mutants)** -- The twenty-three named defects, planted once as mutant schemata, each with its short leg and the check it must fail.
- **[Running](#running)** -- The default target, the pool width and the single legs.
- **[Limits](#limits)** -- Where this suite departs from the design's test plan, and why.

## The elaboration

The shape is the shipping AX7101 TDM8 config with a second listener and a
second talker (`gen_mclk_shape.py`, through the real builder). Its clock
sources are INTERNAL 0, CRF 1, AAF input 0 at 2 and AAF input 1 at 3; the
script asserts that on the generated header before anything is elaborated.

| Clock | Rate | Why |
|---|---|---|
| fabric, gtx and PSCLK | 4 MHz | the smallest whole-ns PHC tick Q8.24 holds is 255 ns, so gPTP time is the wheel's |
| audio and TDM | 100 MHz x 391/1591 | the shipping plan, so the TDM frame is the physical 48 kHz grid |

The servo's fine phase shift drives `tb/verilator/mmcm_servo/mmcm_model.h`.
Each step moves the modelled audio clock by 1/59 ns, the servo's own
`GAIN_NUM_P`, so the plant gain is the one the servo is designed for. The
model answers PSDONE 2 PSCLK cycles after PSEN instead of 12; the servo waits
for PSDONE and never counts cycles.

`clkv_double.sv` replaces `KL_ptp_clock_validity` in this suite only. The
ownerless elaboration holds `tu` at 1 structurally, so no C1 counter could
move. The double makes `tu` a register the harness writes, and the length of its
quarter second another one.

## The legs

Talkers: AAF input 0 at -6 ppm, AAF input 1 at -8 ppm with the opposite `mr`
level, CRF at -14 ppm. The plan alone is -10.64 ppm.

| Leg | Rows |
|---|---|
| A | AAF input 0 selected from INTERNAL, LOCKED, followed within 0.5 ppm; the CSR words; the echo; one PDU lost in every 0.3 s for 3 s; a 150 ms lock loss and return; the talker's `tu` set, then cleared, each edge one history restart and no request, and the followed clock held (IEEE 1722-2016 4.4.4.7) |
| C | AAF input 0 LOCKED, then W2 onto the locked CRF input, LOCKED and followed within 0.5 ppm |
| B | the CRF input selected and LOCKED; its lock loss and return, each one request and one `mr` toggle per output (#761); the switch sweep at 16 phases of the CRF output, never more than one #645 settle recentre per switch; each switch kind over 0.8 s gaps; a switch onto a silent talker; a switch onto a talker silent for 150 ms, past the meter's timeout, where the lock clears at the switch and the timeout raises no second request; an INTERNAL dwell; INTERNAL with the aligner engaged, the grids at one rate and no junction slip |

Every leg grades the C1 invariant every millisecond: LOCKED equals UNLOCKED
or UNLOCKED + 1. Leg C repeats A's AAF lock so the pool runs the two side by
side.

The short leg `--shared` (#948) binds AAF input 1 to AAF input 0's stream as
well and silences AAF input 1's talker. Each PDU then reaches both inputs
(IEEE 1722.1-2021 8.2), and the meter locks on whichever is followed: input 0,
then input 1. It runs among the controls and mutant 19's leg.

The short leg `--tu` sets and clears the followed talker's `tu`. Then it moves
AAF input 0's timestamps by 3 ms with `tu` at 1, and the sound goes on: the
queue is told of the talker's `tu` too (#1335).

The short leg `--hold` (#1335) follows the CRF input and then sets our own `tu`
([Uncertain time](../../../docs/design/MEDIA_CLOCK_FOLLOWING.md#uncertain-time)).
It checks each net that `KL_media_clock_hold` gates in the datapath:

- AAF input 0's timestamps move by 3 ms, and its sound goes on. The queue
  places by the count.
- The CRF talker moves by 40 ppm for 1.1 s, and the trim stays bit for bit.
- After 61 quarters the servo loses its reference. `UNLOCKED` counts once.
- 21 quarters after `tu` the hold ends, and the servo acquires again.

The quarters of the last two points are 1 ms, through `clkv_double.sv`. Their
number is graded by [`clock_hold`](../clock_hold/README.md).

## Mutants

`mclk_mutants.py` plants the design's named root defects, and two the
round-1 reviews of PR #634 found unplanted, once, as mutant schemata. Each
copy of `milan_datapath.sv`, `KL_aaf_clock_meter.sv` and `milan_csr.sv`
reads `+MCLK_MUT=<id>`; id 0 is the tracked RTL. Each mutant
runs a short leg that must fail its named check. The schemata at id 0 must
pass every short leg.

| Id | Defect | Short leg | Named check |
|---|---|---|---|
| 1 | the decode kept as the CRF-only compare | `--select` | AAF0: the servo leaves IDLE once the meter locks |
| 2 | the reference mux stuck on `KL_crf_rx` | `--refmux` | AAF0: the trim holds until the meter's rate validates |
| 3 | the aligner left disengaged at INTERNAL | `--internal` | INTERNAL: the packet grid holds the physical grid's rate |
| 4 | the one-cycle unlocked presentation removed | `--w2` | W2: the switch onto a locked CRF passes HOLDOVER |
| 5 | no re-seed on a change of the followed listener | `--switch` | switch: no request pulse at any switch |
| 6 | the meter's raw lock-fall edge as the disruption | `--switch` | switch: no request pulse at any switch |
| 7 | the meter's enable tied high | `--dwell` | (iii) INTERNAL dwell: AAF0's mr toggle raises no request |
| 8 | `disrupt_p` not ORed into the request | `--aafloss` | AAF loss: one request at the meter's timeout |
| 9 | the echo ungated: the followed input's bit of the match vector ignored (#948 moved the selection there) | `--echo` | echo: the unfollowed AAF1's toggle raises no request |
| 10 | C0's level | `--select` | C1: UNLOCKED moves at the switch onto AAF0 |
| 11 | C2's level | `--select` | C1: LOCKED holds until the servo reads LOCKED |
| 12 | the meter's held lock cleared on a sequence gap | `--loss` | loss leg: the servo stays LOCKED through single lost PDUs |
| 13 | the read-window terms missing | `--csr` | CSR: AAFM_STAT reads the meter's status word |
| 14 | the decode table one source short | `--switch` | switch: AAF1 decodes as listener 1 and the meter follows it |
| 15 | `tu` taken from the `tv` net (the CRF wiring) | `--tu` | tu: the followed talker's tu edge restarts the meter's history |
| 16 | a change of the followed listener keeping a held lock | `--silent` | switch (iv): the meter's lock clears at the switch |
| 17 | the selected CRF's lock-gain edge dropped (#761) | `--crfloss` | CRF return: one request at the sink's re-lock |
| 18 | the selected CRF's lock-loss edge dropped | `--crfloss` | CRF loss: one request at the sink's timeout |
| 19 | the meter given the parser's one index, the highest match (#948's defect) | `--shared` | SHARED: the meter locked on listener 0 while listener 1 shares its stream |
| 20 | the render queue not told of the hold (#1335) | `--hold` | hold: the queue refuses no PDU for its timestamp |
| 21 | the servo given the rate in the hold | `--hold` | hold: the servo keeps its trim |
| 22 | the servo not told that the reference is lost | `--hold` | lost: the servo holds over |
| 23 | the render queue not told of the talker's `tu` (#1335) | `--tu` | tu alone: the queue refuses no PDU for its timestamp |

## Running

`make` builds the leg and runs `mclk_mutants.py`, which builds the schemata
and runs the three legs, the controls and the mutants `SIM_JOBS` at a time
(default 4). The suite took 438 s under GNU make 4.3, with 31 checks; it has
41 now. Leg A, about 20 simulated seconds, is its critical path. `make mclk`
runs leg A alone; `./obj_mclk/Vmilan_dp_mclk --b` and `--c` run the others.

## Limits

- The selection is poked into the processor's stored row, as `obj_aclk`
  does. The AECP chain into that row is `tb/verilator/milan_dp`'s
  `[CLKSRC-WALK]`.
- The loss leg is 3 s, not the design's 60 s. One leg costs about 20 s of
  wall time per simulated second. A 60 s leg would take the suite past its
  guard, and its defect shows at the first lost PDU.
- The 0.8 s switch row grades the request and the toggles, not a recentre.
  Its one recentre per switch was #386's at-switch recentre, retired with
  the setpoint stage (#632). #645's settle recentre waits 8 LOCKED servo
  windows under following, past those gaps; `tb/verilator/follow_ring`'s
  `[SW]` legs grade it once per switch.
- INTERNAL is graded after a dwell, not from boot. At 4 MHz the aligner's
  keep-off is a quarter sample (20 cycles) rather than 256, and the TDM
  junction counts skips until the boot pull-in walks the lock clear of the
  walk's crossing, about 2.5 s after boot. `--internal` waits 3.5 s.
  `tb/verilator/milan_dp`'s `obj_aclk` grades INTERNAL from boot at 100 MHz,
  where no junction slip is counted.
- Timestamps are ideal. The meter's own suite owns their error shapes.
