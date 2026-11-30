# Receipts — #962 round 1 (A874)

Lane head `f5dcc74147` on branch 962-second-mac, base `e05f800a6a`. `f5dcc741` is doc-only over `f70ab5ed`.
Scratch: $VALIDATION_STORAGE/mac2 (unit CPUWeight 20, at most 8 jobs at a time).

## sizing/ — LUT and FF, pinned Yosys flow

| File | What |
|---|---|
| `measure.out` | `syn/ooc/sizing/second_mac/measure.sh` at the clean head `f70ab5ed`: Yosys 0.66 (sha256 `ec566d8f…`), sv2v v0.0.12 (sha256 `b29952bc…`), every top flat and hierarchy-preserving |
| `measure-at-e05f800a-worktree.out` | The same rows measured earlier on the uncommitted worktree. They are identical. |
| `stat-json.tgz` | Each top's `stat -json`, the rows' source (`row.py`) |

## closed-loop/ — the two-peer closed loop (tb/verilator/gptp_sw), pinned Verilator 5.050

| File | Build | What |
|---|---|---|
| `a_slave.log`, `a_master.log`, `a_flood.log` | design (a), `make build` | The shipped fabric, with the RECORD lines added |
| `alat_slave.log` | design (a) | `GPTP_SW_CSR_LAT=200`: every PHC write lands 200 edges late |
| `final-b_*.log` | design (b), `make lclk` | The prototype at the final source: slave, master, flood |
| `final-bpd_*.log` | design (b), `LCLK_PD=1` | Peer delay on the LocalClock |
| `final-blat_slave.log` | design (b) | `GPTP_SW_CSR_LAT=200` |
| `bm1_slave.log` | (b), `LCLK_MUTANT=1` | Newest segment only: survives the loop. The unit bench kills it. |
| `bm2_slave.log` | (b), `LCLK_MUTANT=2` | The anchor's fraction dropped: killed (70 and 54 stamps off by 1 ns) |
| `bm3_slave.log` | (b), `LCLK_MUTANT=3` | The rate term dropped: killed (no lock; stamps up to 19,390 ns off) |

The mutant binaries were built before two source edits: the removal of a dead `anchor_hold` from `sim_main.cpp`, and
the cast-free rewrite of `lclk_conv.c`. Both edits are behaviour-free:
- the conversion's `.text` is byte-identical before and after (see `rv32/text-before-after-cast-cleanup.sha256`);
- design (a)'s binary is byte-identical after the `sim_main.cpp` edits (see `builds/design-a-binary-before-after.sha256`).

## unit-bench/ — `make lclk-unit` (stage_main.cpp), 4,000,000 edges

| File | What |
|---|---|
| `stress-flight4.log` | Up to 4 writes in flight: 463,776 conversions, 314,795 on an older segment, 0 wrong; 260 anchors lost, their gaps refused |
| `rule-flight1.log` | The firmware's rule, one write in flight: 491,034 conversions, 341,181 on an older segment, 0 wrong, 0 lost |
| `planted-1.log`, `planted-2.log`, `planted-3.log` | `LCLK_MUTANT` 1, 2, 3: each FAIL |
| `planted-rtl-anchor-early.log`, `.diff` | The stage's anchor latched on the change edge instead of the next: FAIL, 70,844 wrong |

## rv32/ — the conversion for the split's RV32IM hart

| File | What |
|---|---|
| `size-nm-stack.txt` | The split image's flags (`-march=rv32im -Os …`), CI SDK GCC 14.3.0. 1,284 B text, 64 B frame, no helper. `sizeof(struct lclk_conv)` = 176 B |
| `lclk_conv.dis` | The disassembly the instruction counts were read from |
| `text-before-after-cast-cleanup.sha256` | `.text` of the committed-then-cleaned source, host `-O2` (with mutants) and RV32IM `-Os`: identical |

## identity/ — no growth of the 1x1/1if and 8x8/1if images

| File | What |
|---|---|
| `input-paths.txt` | `git diff e05f800a..HEAD`: no path under an image input root; no gitlink moved |
| `compare.out` | `ident_cmp.py`, base `e05f800a` worktree against the lane: 1,851 files each; L0 1,278, L1 503, L2 70, DIFFERENT 0 |
| `graded-head.sha256` | Every file's head sha256 and the level it matched at |
| `negative-control.out` | Three planted changes in place, then restored: exactly those three DIFFERENT |
| `same-tree-rerun-header-tree.diff` | Two generations of the same base tree order LiteX's header hierarchy tree differently. That is why L2 compares the tree as a multiset. |
| `base-logs/`, `head-logs/` | Each tree's exact SoC argv, its git status after generating (base empty, head only this lane's changes), the ledger's verdicts (identical) |
| `scripts/` | `ident.sh`, `ident_soc.sh`, `ident_cmp.py`, as run |

What was generated, per tree, under the LiteX venv with `PYTHONHASHSEED=0`:
- the builder for both shapes at both placements;
- `plat_ledger.py`: the split exports (stand-in and mapped) of both shapes, and the platform images 1x1-if1, 1x1-if2,
  8x8-if1, 8x8-if1-gptp and 8x8-if2;
- the all-fabric SoC of both shapes;
- the 8x8/1if `--sw-gptp` split SoC on its ledger-linked gPTP image.

The three 1if platform ELFs are L0, byte-identical:
- 1x1-if1 `74b4cbf2…`;
- 8x8-if1 `9c5aacf0…`;
- 8x8-if1-gptp `29da91de…`.

## gates/ — at `f5dcc741`

`docs_check`, `check_doc_style` (+ selftest), `check_doc_paths`, `check_gptp_docs`, `check_rtl_source_lists`,
`check_sv_idiom`, `check_cpp_idiom`, `check_py_idiom`, `check_sh_idiom`, `check_hygiene --check`, and
`check_em_dash --base e05f800a6a` (with the pinned renderer in md-venv): all exit 0.

## mutants/ — the shipped bench's own campaign

`gptp_sw_mutants.py`, with Verilator at `-j 1` an arm (`verilator-j1`, the wrapper used): baseline PASS, and 14 of
14 planted firmware defects killed by their named checks (`mutants.out`).

## builds/

The Verilator build logs of every bench binary. `design-a-binary-before-after.sha256` holds the same sha256 twice,
`18bcb5e6…`.

# Receipts — #962 round 2 (A874), under `r2/`

Review-ready head `b6f330a1` (lane gptpsw's `80893b97` merged into `61a9189c`). Pinned Verilator 5.050, Yosys 0.66.

| Directory | What |
|---|---|
| `r2/drive-61a9189c/` | The full evidence drive at `61a9189c` (`scripts/evidence.sh` phases 1 to 3, 10:34 to 10:57, and `scripts/phase4.sh` 12:05 to 12:49 after the park). `queue.out` holds each step's exit, and all of them are 0. |
| `r2/drive-61a9189c/run_*.log` | Closed loop: `run_unit` (the unit bench); `run_dp1_*` and `run_dp2_*` (`make dp` at one and two interfaces) as slave, master and flood, each with `/usr/bin/time -v` |
| `r2/drive-61a9189c/identity/` | `ident3.sh` against base `83dbf50f`: `final.out` (0 one-interface outputs differ), `control.out` (exit 1, 4 plants flagged), `after-control.out` (exit 0), the SoC exports' rc |
| `r2/drive-61a9189c/gates/` | 14 gates, `summary.txt` all rc 0 |
| `r2/drive-61a9189c/dp_mutants.log`, `gptp_sw_mutants.log`, `mutants/` | The campaigns: 4 of 4 and 15 of 15 killed; each dp arm's `slave.log` |
| `r2/drive-61a9189c/scripts/` | The scratch drivers as run (evidence, phase4, ident3 with its helpers, gates, soc2if, the Vivado chain and build) |
| `r2/merged-b6f330a1/` | At the merge of `80893b97`: the identity proof against base `80893b97` (0 differ; control exit 1; restore exit 0) and the 14 gates (all rc 0) |
| `r2/closedloop-30a7dcec/` | The earlier drive at `30a7dcec`, cut after phase 3 by the 08:2x park; superseded |
| `r2/equiv/`, `r2/sizing/` | `milan_csr` Yosys equivalence at `PTP1_P = 0` (proven), and the OOC `milan_datapath` base and head at one interface. Both still stand: `hdl/` has not moved on either side since. |
| `r2/REPORT-962-r2-STOP-1129.md`, `r2/PR-962-r2-body-STOP-1129.md` | The 11-29 STOP report and PR body, superseded by RULING-1254 |

Vivado 8x8/2if: owed; results will land in `$VALIDATION_STORAGE/mac2/viv/` (`drive.out`, `build_<directive>/`).
