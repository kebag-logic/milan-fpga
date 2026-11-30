# REPORT — #962 round 2 (A874): design (a) built for the two-interface shapes

Status: **REVIEW READY at `b6f330a19180f281245f578d8ccfcb7314658422`** (2026-11-30 13:00 CET).
- Branch `962-second-mac`; the tree is clean. Nothing pushed, nothing posted.
- The PR stacks on #966 (base `884-gptp-firmware`); its body is in PR-962-r2-body.md.
- Owed:
  - the Vivado 8x8/2if fit and #818's floor. The drive is armed at this exact head behind lane gptpsw's running route, and its result lands in `viv/drive.out`;
  - the two long local gates, before the draft is marked ready.

The 11-29 STOP report is kept as receipts/r2/REPORT-962-r2-STOP-1129.md; RULING-1254 superseded it.

## Under the ruling (RULING-1254)

The reference is the product-datapath closed loop at one interface (`make dp DP_IF=1`), at the lane's head.
Measured at `61a9189c` (receipts/r2/drive-61a9189c). The merge since then is a firmware test and a doc line, which no run reads (below).

| Run | One interface | Two interfaces, if0 | Two interfaces, if1 |
|---|---|---|---|
| slave | 2.7 s / 93.0 / 20.1, steady +11.54 | identical to the digit | 2.5 s / 82.0 / 16.4, steady +10.76 |
| master | 3.4 s / 76.8 / 17.5, steady +11.00 | identical to the digit | 3.1 s / 94.9 / 18.5, steady +11.01 |
| flood | 2.9 s / 95.0 / 24.9 | identical to the digit | not flooded (the bench floods if0) |

(lock / worst |offset| after lock, ns / rms, ns; steady offset, ns.)

- Criterion 1, if0 at 2if matches 1if to the digit: **met** in all three roles.
- Criterion 2, if1 locks within 3.5 s, stays under 100 ns worst, and has a steady offset within 1 ns of if0's: **met**.
  - Lock is 2.5 s and 3.1 s; worst is 82.0 ns and 94.9 ns.
  - The steady offset is 0.78 ns from if0's as slave, and 0.01 ns as master.
- The unit bench (`make`) at the same head reproduces round 1 to the digit: master if0 is 3.4 s / 74.8 / 16.0.
- One flood counter differs between the two product builds, deterministically in both drives:
  - at 1if the channel commits 271 event messages at once and refuses or holds 717;
  - at 2if it commits 462 and holds 526, the unit bench's figures.
  - Every check passes in both builds, and if0's lock and accuracy are identical. This is the admission's
    timing on a different build, not a lock or accuracy change, so it was not taken as a STOP. Stated here for the reviewer.

### Ruling item 1: the 4 ns turnaround, localised

It is a bench launch-phase artefact, not an RTL fault. The work is committed in `0ba6db6c`, `e7dad83d` and `c12a4c24`. The issue is drafted in ISSUE-DRAFT-turnaround.md, for the manager to file.
- The bench's eth (8 ns) and datapath (20 ns) clocks are exact and locked. So the crossing's sampling phase is fixed per
  launch path instead of averaging.
- The census `STAMPS=1` puts the egress error at +22 ns on the unit bench and +26 ns on the product path. That term is
  for the Pdelay frames; Sync's is +22 ns on both.
- The unit bench swept over its five launch phases (`GPTP_SW_LAUNCH_SHIFT=0..4`) gives 14 to 30 ns, mean 22. That is the
  published ±10 ns crossing term about its corrected mean, and the same RTL gives every value. The peer's link delay
  spans 285 to 293 ns over the sweep.
- It is recorded in docs/design/GPTP_SOFTWARE.md's bench description, for #884's bench runbook.

### Ruling item 3: lane gptpsw's head merged

- `83dbf50f` was merged as `61a9189c`; every measurement in this report reran at that head.
- `80893b97` (12:05 today) was merged as `b6f330a1`, cleanly. Its delta is `test_port_loop.cpp`,
  `loop_admission_mutants.py` and one line of GPTP_SOFTWARE.md.
  - None of them is read by the closed-loop bench, the SoC export, the campaigns or any image.
  - The identity proof and all 14 gates were rerun at `b6f330a1` anyway: both pass (receipts/r2/merged-b6f330a1).

## Evidence

**One-interface identity** (round 1's method; base = lane gptpsw's merged head in worktree `base2`; `ident3.sh`):

| Head | Base | Files base / head / new point | L0 / L1 / L2 | One-interface differ | Control | After restore |
|---|---|---|---|---|---|---|
| `61a9189c` | `83dbf50f` | 1,923 / 2,274 / 351 | 1,343 / 510 / 66 | **0** | exit 1, 4 of 4 flagged | exit 0 |
| `b6f330a1` | `80893b97` | 1,923 / 2,274 / 351 | 1,332 / 509 / 78 | **0** | exit 1, 4 of 4 flagged | exit 0 |

- The 4 files that differ are two-interface variant sources by design: `ctrl_plat.c` and `ctrl_plat_csr.h` for 1x1-if2 and 8x8-if2.
- The SoC exports ran for 1x1 and 8x8, config and all-fabric, and 8x8 split `--sw-gptp`: all rc 0.
- The L0 / L1 / L2 split moves between runs (normalisation levels). The count that matters, one-interface outputs that
  differ, is 0 at both heads.

**RTL at one interface.** The base's `hdl/` is unchanged from `511018f5` to `80893b97`, and the lane's `hdl/` delta is
byte-identical to the one measured. So these results stand at this head:
- `milan_csr` Yosys equivalence at `PTP1_P = 0` against the base: proven. That is 23,476 `$equiv` cells, 0 unproven, Yosys 0.66.
- Yosys OOC `milan_datapath` (synth_xilinx -flatten): base 96,269 LUT / 42,205 FF; head 95,876 LUT / 42,205 FF.
  LUTRAM, RAMB, DSP and CARRY4 are equal.
  - At `N_IF_P = 1` the datapath delta is only new ports, constant tie-offs and `PTP1_P = 0`.
  - So the 393 fewer LUT is the mapper's variance on a reordered netlist, not removed logic. No 1if growth.

**Gates** (14, all rc 0, at both heads): `docs_check`, `check_doc_style` (+ selftest), `check_doc_paths`,
`check_gptp_docs`, `check_rtl_source_lists`, the SV / C++ / Python / shell idiom gates, `check_hygiene`,
`check_em_dash --base <gptpsw head>`, `lint_rtl` (89 ≤ 89), `gen_register_reference --check`.
The Python idiom gate now passes; it failed on the 11-29 head.

**Planted defects** (at `61a9189c`):
- `dp_mutants.py` on the product closed loop: the baseline passes `slave`, and **4 of 4** are killed.
  - `if1-phc-on-if0-csr`, `ptp1-adj-write-lost` and `hal-stride-wrong` are killed by "SLAVE if1 the PHC is within 100 ns
    of its grandmaster".
  - `if1-ingress-unstamped` is killed under the shared `rx_unstamped` count. That issue is drafted in
    ISSUE-DRAFT-rx-unstamped.md (MINOR, per the ruling).
- `gptp_sw_mutants.py`, the suite's own campaign: the baseline passes, and **15 of 15** are killed.
- `test_ctrl_frame_mux.py`: 3 of 3 (unchanged since the 11-29 report).

**8x8/2if SoC export** (`soc2if.sh`): rc 0, and the image's 69.0 RAMB36 is ledgered (`platform-8x8-two-interfaces-gptp`).

`mailbox.yaml` is unchanged: there is no mailbox contract change.

## Owed

- **Vivado 8x8/2if fit and #818's floor** (WNS ≥ +0.030 ns, WHS ≥ 0), three directives, serial:
  `ExtraPostPlacementOpt`, `AltSpreadLogic_high`, `ExtraTimingOpt`.
  - The drive (`vchain.sh` → `vdrive2if.sh`) has been armed since 12:49. It waits behind lane gptpsw's running route
    (`rbuild.sh`) and #1032's composed builds, with a 300 s settle.
  - It takes a slot through vivado-slot.sh at MemAvailable ≥ 35 GB, and stops at /data < 15 GB.
  - It builds from worktree `vwt` at **`b6f330a1`**, this exact head, with Vivado 2026.1 and 8 threads.
  - Each route's checkpoints are trimmed through logged-rm.sh.
  - Result: `$VALIDATION_STORAGE/mac2/viv/drive.out`, and `viv/build_<D>/gateware/*timing*.rpt`.
  - Per the brief no slot was free when the desk work ended, so I did not wait. A miss on all three directives is a STOP for the manager.
- **The two long local gates** (CONTRIBUTING 2.1): `scripts/run_all_suites.sh` and `syn/yosys/run.sh` are owed before the
  draft is marked ready.
  - Some suites build at `-j 0`, and the route takes 8 threads, so neither fits beside the route under the lane's
    8-job cap.
  - The hosted `verilator-suites` and `yosys-portability` run on the PR head when it is marked ready.

## Report items

- Ruling item 4 is round 3: e2's firmware PHY poll first, then interface 1's face windows, publication and events. Media
  streams stay with redundancy (#594). The PR body states interface 1's gaps as owed.
- The register map was regenerated with `gen_register_reference.py --write`, and `--check` passes (accepted by the ruling).
- New ledger debt entry `platform-8x8-two-interfaces-gptp`: 69.0 RAMB36, over the 56 budget, ledgered per #884 item 4.
- Two issue drafts are ready for the manager to file: ISSUE-DRAFT-turnaround.md and ISSUE-DRAFT-rx-unstamped.md.
- Disk-cleanup log: every rm this session went through logged-rm.sh, before it ran:
  - the partial campaign dirs cut by the park;
  - the identity proof's control saves;
  - the finished campaign's Verilator objects.
  The campaigns' internal rmtree was pre-logged as one entry before they started.
- Scratch: about 0.5 GB of 4 GB. /data had 27 GB free at 13:00 (STOP at 15).
- The scratch worktrees `base2` (at `80893b97`) and `vwt` (at `b6f330a1`) stay registered until the route is done. Remove
  both with a log entry when the lane closes.

REVIEW READY b6f330a19180f281245f578d8ccfcb7314658422
