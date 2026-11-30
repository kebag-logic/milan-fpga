# REPORT — #962 round 2 (A874): design (a) built for the two-interface shapes

Status: **STOP**. A STOP condition fired: the closed loop's accuracy is worse than round 1's table in the master role.
Branch `962-second-mac`, head `798214e3d44f55a4af8e1518f6ee22418b2e3e40`; the tree is clean. Nothing pushed, nothing posted.

## The STOP

The two-interface closed loop on the product datapath (`make dp`: the real `milan_datapath` at `N_IF_P = 2`, split,
firmware gPTP, both interfaces) against round 1's table:

| Run | Round 1 (unit bench) | Unit bench rebuilt at this head | Product datapath, this head |
|---|---|---|---|
| slave if0 | 2.7 s / 93.0 / 20.1 | — | 2.7 s / 93.0 / 20.1 (identical) |
| slave if1 | 2.5 s / 82.0 / 16.4 | — | 2.5 s / 82.0 / 16.4 (identical) |
| master if0 | 3.4 s / 74.8 / 16.0 | 3.4 s / 74.8 / 16.0 | 3.4 s / **76.8 / 17.5** |
| master if1 | 3.1 s / 96.9 / 17.9 | 3.1 s / 96.9 / 17.9 | 3.1 s / 94.9 / **18.5** |
| flood if0 | 2.9 s / 95.0 / 24.9 | — | 2.9 s / 95.0 / 24.9 (identical) |
| peer's link delay (master) | 289 ns | 289 ns | 287 ns |
| device's own pdelay (master) | 292 / 293 ns | 292 / 293 ns | 292 / 293 ns |

(lock / worst |offset| after lock, ns / rms, ns.) Lock times are unchanged everywhere. As master, the
worst offset on if0 is 2.0 ns worse and its rms is 1.5 ns worse. If1's rms is 0.6 ns worse, and its worst is
2.0 ns better.

Diagnosis, from the logs:
- It is a constant shift, not noise: the steady offset is 11.0 ns where round 1 settles at 9.0 ns, on both
  interfaces. It accounts entirely for the peer measuring 2 ns less link delay (287 against 289 ns).
- The peer's link delay subtracts the device's turnaround (t3 − t2) of the peer's Pdelay_Req. So the product
  datapath reports that turnaround 4 ns longer than the unit bench does. The device's own pdelay (292/293)
  and its Sync stamps are unchanged.
- The cause is the product datapath's own path, not interface 1. **Interface 0 shows the same 2 ns.** Its path is
  the shipped one-interface path, byte-identical to 511018f5's at one interface (identity below).
- The unit bench rebuilt at this head reproduces round 1 to the digit. The firmware's gPTP code and the timestamp
  RTL are unchanged since round 1. `sim_main.cpp` only gained the `GPTP_SW_DP` arms.
- Most likely: stamp quantization phase. Through the product path, the Pdelay_Resp launches at a different
  phase of the 8 ns Ethernet tick than in the unit bench. Not proven. Localizing it is the next step (below).

The rule says "closed-loop lock or accuracy worse than round 1's table". The numbers are worse, so I stopped. It is
the manager's call whether round 1's unit-bench table is the right reference for a product-datapath run. Options:
1. Accept the product-datapath numbers as round 2's reference. The 1if path shows the same shift, so this is the
   product's existing behaviour, not a round-2 regression.
2. Open an Issue to localize the 4 ns turnaround on the product path (ingress tap against egress observer phase).
   Hold this lane until that Issue lands.

## What was built (all committed)

| Commit | What |
|---|---|
| `45375543` | Merge of 511018f5 (gptp-sw-int's integration), submodules at its pins |
| `7df8a890` | `milan_csr` second PTP block at 0x560..0x594 behind `PTP1_P`; register map regenerated |
| `803d77d4` | `KL_ctrl_if.sv`; `milan_datapath` `N_IF_P = 2` (interface 1's PHC, crossing, TSU, control tap) |
| `483fc247` | `ctrl_plat.c`/`ctrl_plat_csr.h`: port i steers PTP block i (stride 0x60), line-neutral at 1if |
| `92e13e3c` | Ledger point `platform-8x8-two-interfaces-gptp`, 69.0 RAMB36 (#884 ruling item 4) |
| `d26c1a95` | `milan_soc.py --ctrl-interfaces 2`: second MilanMAC (renamed domains, no ICAPE2), mailbox variant written into the build, `CtrlFrameMux`, second `KL_mbx_cdc` |
| `380d5ac2` | `tb/verilator/gptp_sw`: `make dp`, `make dp-run`, `dp_mutants.py` |
| `798214e3` | SECOND_MAC.md: the round-2 evidence |
| `ce1a8903` | `test_ctrl_frame_mux.py` plants its defects through subclasses (the Python idiom gate refuses `exec`); `os.path` dropped |

`mailbox.yaml` is unchanged; no mailbox contract change.

## Evidence

- **One-interface identity against 511018f5** (round 1's method, `ident_cmp.py`; run at `380d5ac2`). Base 1,921
  files, head 2,271: 350 belong to the new point. L0 1,325, L1 509, L2 83. **0 one-interface outputs differ.**
  - 4 two-interface source copies differ by design: the ctrl_plat.c and ctrl_plat_csr.h variants for 1x1-if2 and 8x8-if2.
  - The 1if ELFs are L0: 1x1-if1 `a5ae0d32…`, 8x8-if1 `c4433d8a…`, 8x8-if1-gptp `1b55dc43…`.
  - Negative control: 4 plants (ELF byte, Verilog statement, header tree block, clock-group name). All 4 are flagged, and the comparison exits 1.
  - `ce1a8903` changes only code a one-interface build never runs: `CtrlFrameMux` is built only at two interfaces,
    and the variant path is evaluated only when `--ctrl-interfaces 2`.
- **1if growth (Yosys OOC `milan_datapath`, ooc.sh)**: base 96,269 LUT / 42,205 FF, head 95,876 LUT / 42,205 FF.
  LUTRAM, RAMB, DSP and CARRY4 are equal. That is 393 LUT fewer and no growth.
- **CSR equivalence at 1if (Yosys equiv, base against head `milan_csr`, PTP1 ports deleted)**: **proven**: Yosys 0.66 `equiv_make` / `equiv_simple -seq 3` / `equiv_induct -seq 3` / `equiv_status -assert`, memories mapped, 23,476 `$equiv` cells proven, 0 unproven (receipts/r2/equiv).
- **`CtrlFrameMux`**: PASS on 3 seeds × receive/transmit; 3/3 planted defects caught.
- **Planted defects on the product closed loop (`dp_mutants.py`)**: **PASS** (receipts/r2/mutants). The baseline passes `slave`, and each defect fails it with its named check:
  - `if1-phc-on-if0-csr` (interface 1's PHC on block 0's adjust): if1's PHC is not within 100 ns by 8 s;
  - `ptp1-adj-write-lost` (block 1's ADJ write lands on TWLO): the same check;
  - `hal-stride-wrong` (the HAL's stride 0x40): the same check;
  - `if1-ingress-unstamped` (interface 1's RX events unstamped): 104 event messages unstamped.
  The last kill prints under the "if0" label first. The cause is that `gptp_mbx`'s `rx_unstamped` is one count
  across both ports, and #884's bench (`sim_main.cpp:986`) prints it under each port. If1's own line fails as well,
  and so does every if1 sync check, while if0's sync checks pass. This is pre-existing and MINOR. Proposed as a new
  Issue: a per-port count, or a needle that names if1.
- **8x8/2if SoC export**: done (two passes; image planned 69.0 RAMB36, ledgered). The netlist carries N_IF_P 2,
  two KL_mbx_cdc, one ICAPE2, two launch observers, the eth1/mac1 domains, and the variant mailbox sources.
- **Gates passed**:
  - check_rtl_source_lists (115 files), check_soc_sources, lint_rtl (89 ≤ 89), check_gptp_docs;
  - the SV, C++ and shell idioms; hygiene; check_doc_style;
  - gen_register_reference write/check; test_ctrl_memory; datapath Verilator lint at 1if and 2if.
- **Python idiom gate**: one failure left, `long module 17 > ratchet 10`. It fails the same way at 511018f5 (pre-existing).

## Not done (because of the STOP)

- **Vivado 8x8/2if fit and #818's floor: owed, not started.** The drive is prepared: `$VALIDATION_STORAGE/mac2/scripts/
  vdrive2if.sh` runs three directives serially, behind gptpsw's routes, at MemAvailable ≥ 35 GB, through
  vivado-slot.sh. Its argv is in `viv/argv.txt` (`--eth-port e2`), and checkpoints are trimmed after each route
  with a log entry.
- PR body (`PR-962-r2-body.md`) is prepared, not opened; it stacks on #966.

## Report items

- `scripts/regen.sh` does not exist in the tree. The register map was regenerated with
  `scripts/gen_register_reference.py --write` (under a venv with wavedrom). `--check` then passes, and a base
  control reported fresh.
- New ledger debt entry `platform-8x8-two-interfaces-gptp` (69.0 RAMB36, over the 56 budget, ledgered per #884 item 4).
- Interface 1's gaps:
  - no firmware PHY poll of e2, so its link status resets up;
  - no face windows, publication or events, so firmware requests for them time out as the contract defines;
  - no media streams.
- The bench bias that the first round-2 runs carried has been fixed in `sim_main.cpp`: the launch now happens after the
  next_eth update. The pre-fix runs showed pdelay 283. The corrected runs show 293, as round 1 did.
- Disk-cleanup log: every rm in this round was logged before it ran. The superseded `dp`/`dpm` scratch dirs were
  logged, then removed. The campaign's internal rmtree is covered by its generic entry.
- Scratch: about 1.4 GB of 4 GB. /data had 21 GB free (STOP at 15).
