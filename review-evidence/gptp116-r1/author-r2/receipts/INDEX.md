# Receipts: FPGA-gPTP #116

## Round 2 (head `e03e02e`)

`hdl/` differs from `e568493` by comments only (08). The engine RTL logic is the same at `2e7a14c` and `e03e02e`.

| File | What it shows |
|---|---|
| `06-engine-suite-2e7a14c.log` | Engine suite with the chaser check: 2365/2365 ×3 and 61/61. |
| `07-r981-chaser-probe-2e7a14c.txt` | R981-1's own `chaser_probe.py`: `CHASER PASS gap=40 commits=1 ev_drops=2`. |
| `08-hdl-comment-only-e568493-e03e02e.txt` | `verilator -E -P` of all six RTL files is identical between `e568493` and `e03e02e`, and `git diff -U0` changes 0 non-comment lines. |
| `09-p116-controls-2e7a14c.log` | The arm's control and its four #116 controls through `mutants.py`'s own functions: control pass, 4 of 4 caught. The over-release control fails "both are counted drops" (1 vs 2), "the owner is adopted" (got D's grandmaster) and "the late one never commits". |
| `10-engine-suite-e03e02e.log` | Engine suite at the head: 2365/2365 ×3 and 61/61. |
| `11-make-all-e03e02e.log` | **The repository's own `make` at the head, exit 0** (11:29 to 13:58; `.rc.txt`). <br>– contract PASS; microCPU 768/768; parser 482/482 and 35/35; <br>– engine 2365/2365 ×3 and 61/61; passes test PASS; order test 10/10; <br>– **engine mutation arm 181/181**: control and 180 mutants, the four #116 controls at lines 830-840; <br>– gaskets 81/81 and 5/5; tsngen 290/290 and 4/4; bench tag test PASS; <br>– lint clean; diagrams, docs and source evidence (20 exact, 0 findings) and their selftests PASS. |
| `12-r981-chaser-probe-e03e02e.txt` | R981-1's `chaser_probe.py` at the head: `CHASER PASS gap=40 commits=1 ev_drops=2`. |
| `r982-repro/runt-head-2e7a14c.log` | R982-1 F1 reproduced with the reviewer's own tools. A one-octet frame two or more clocks after the owner's EOF gives reservation 0, drops 0, commits 2 with the chaser's path. Every other row is as designed. It matches the reviewer's `runt-head.log` but for cycle numbers. |
| `consumer-pin-all/` | **All 14 seeds at the unmoved pin,** each with a `.meta` binding log, seed, commits and DUT sha256: the 8 failing seeds FAIL "still adopts the master after the storms"; the 6 passing seeds pass (675/0). |
| `consumer-2e7a14c/`, `consumer-e03e02e/` | All 14 seeds at round 2's heads, gitlink only, rebuilt clean: each 675/0, rc 0, with `.meta` and `setup.txt`. |
| `parent-gates/e03e02e-*.txt` | The parent's hygiene and Python, C++ and SystemVerilog idiom gates with the pin at `e03e02e`: all rc 0. |
| `timing/sync-watch-margin-e568493.txt` | Phase 9's adoption leaves 59,330 clocks of the 375 ms Sync watch when phase 10 starts. This is why the chaser check sits in phase 8q. |

## Round 1 (head `e568493`)

**Commits:**

- `f368ca7`: the test.
- `ec22901`: the fix.
- `e568493`: the mutation controls (head).

**Tree identities** (the runs below are tied to the final commits through these):

- `hdl/` at `ec22901` = `e568493` = `7202672` (pre-reword fix) = `da81a903`.
- `hdl/` at main `a96d11e` = the consumer pin `3ce71b768a` = `48cb0525`.
- `tb/` at `e568493` = `cdacd5c` (pre-reword head) = `c59ade65`.
- The whole tree at `f368ca7` = `57d9780` (pre-reword test) = `7593ab2a`.

## Engine suite and mutation arm

| File | What it shows |
|---|---|
| `01-test-at-main-rtl-f368ca7.log` | **Failing first.** `make -C tb/verilator/engine run` at the test commit, on main's RTL: 2264 checks, 329 FAIL. The first 21 are phase 8q's (67, 68, 67+68: not adopted; engine drops +2 each). The rest follow because the context stays held. Exit 2. |
| `01b-test-at-main-rtl-57d9780.log` | The same run at the pre-reword hash (same tree): identical FAIL lines. |
| `02-engine-suite-at-7202672.log` | `make -j4 run` at the fix (same `hdl/` and `tb/` as the head): 2361/2361 ×3 and 61/61. |
| `03-p116-mutants-tb-c59ade65.log` | The arm's control and the three #116 controls, through `mutants.py`'s own functions (`tools/p116_only.py`): control pass; all 3 caught, each failing its named checks. |
| `04-make-all-e568493.log` | **The repository's own `make` at the head, exit 0** (07:33 to 09:22; `.rc.txt`). <br>– contract PASS; microCPU 768/768; parser 482/482 and its arm 35/35; <br>– engine 2361/2361 ×3 and 61/61; engine passes test PASS; mutation order test 10/10; <br>– **engine mutation arm 180/180** (control and 179 mutants, the three #116 controls among them, lines 828-836); <br>– gaskets 81/81 and 5/5; tsngen 290/290 against packet_gen (not skipped) and 4/4; bench tag test PASS; <br>– lint clean; diagrams, docs and source evidence (20 exact, 0 findings) and their selftests PASS. |
| `05-rest-e568493.log` | Everything outside the engine arm, run alongside at the same commit for an early verdict (contract, gaskets, tsngen, bench test, lint, docs): exit 0. |

## Consumer (lab-compose-1129 HEAD `2427d7d717`)

| Path | What it shows |
|---|---|
| `consumer-pin/` | **Controls at the unmoved pin `3ce71b768a`:** seeds 2026120643 (67) and 2026120644 (68) FAIL, 674/1, "still adopts the master after the storms": got `0x02A1B2FFFEC3D4E5` (our clock), exp `0x00AACCFFFE010203` (the master). |
| `consumer-head/` | **The gitlink moved to `e568493`,** clean rebuild. 14 seeds, each 675 pass / 0 fail, rc 0: <br>– failing in `filler-queue.log`: 643, 649, 680 (67 only); 644, 658, 664 (68 only); 670, 718 (both); <br>– passing there: 640, 641, 642, 645, 646, 647. <br>`setup.txt` records the clone's only diff (the gitlink), the clean status, the microcode sha256 (equal to the prep tree's and the pin's), the tsn-gen revision and the command. |
| `consumer-7202672/` | The same 14 seeds at the pre-reword fix commit (same `hdl/` tree): all 675/0. |
| `parent-gates/` | The parent's `check_hygiene.py --check` and its Python, C++ and SystemVerilog idiom gates, at the pin and with the pin moved: all rc 0. |

## Scratch experiments (not committed)

| Path | What it shows |
|---|---|
| `sweep/main-asc.log`, `sweep/main-desc.log` | Every cut length 1..89 of the 90-octet Announce at main. Ascending: 1..66 release and 67 is the first held. Descending: 89..69 release and 68 is the first held. So exactly 67 and 68 hold the context. |
| `sweep/fix-asc.log`, `sweep/fix-desc.log` | The same at the fix: all 89 lengths adopted, 0 drops, in both orders. |
| `sweep/zerogap-main.log`, `sweep/zerogap-fix.log` | The whole Announce on the clock after a cut, at lengths 66..69. <br>– 66 and 67: adopted, at main and at the fix. <br>– 68 and 69: that one is refused (the existing zero-gap rule). At the fix the next one is adopted; at main 68 holds the context forever. |
| `timing/cone-main.txt`, `timing/cone-fix.txt` | yosys input cones of the countdown and reservation registers, in generic gates and LUT-mapped. The countdown loses one AND and one input, with the same depth. The reservation register is identical. |
| `timing/stat-main.txt`, `timing/stat-fix.txt` | Whole-design yosys totals. They are not used as evidence: ABC remapping noise (see REVIEW-READY §2). |

## Tools (`tools/`)

| Tool | Purpose |
|---|---|
| `unit.sh` | Runs a command as the user unit `milan-gptp116-a881-<x>` at CPUWeight 200. |
| `run1.sh` | The triage's job replica. Only its scratch root differs from `$VALIDATION_STORAGE/ptptriage2/run1.sh`. |
| `p116_only.py` | Runs the arm's control and its #116 controls. |
| `sweep_patch.py`, `sweep_run.sh`, `zerogap_patch.py`, `zerogap_run.sh` | Scratch harness patches and their runners. |
| `yosys_cone.sh`, `yosys_json.sh`, `cone.py` | The open-synthesis cone comparison. |
