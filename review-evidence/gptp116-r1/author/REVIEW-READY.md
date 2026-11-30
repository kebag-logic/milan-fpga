# FPGA-gPTP #116: review packet

**Branch:** `116-announce-ctx-release` in `$VALIDATION_STORAGE/gptp116-a881`, three commits on main `a96d11e`. Not pushed; nothing posted.

| Commit | Subject | Files |
|---|---|---|
| `f368ca7` | Adopt a better master after its Announce is cut to 67 or 68 octets, in engine phase 8q (#116) | `tb/verilator/engine/sim_main.cpp` |
| `ec22901` | Release the Announce context at every captured end of frame, so a 67- or 68-octet Announce cannot hold it (#116) | `hdl/top/KL_gptp_engine.sv`, `docs/SOURCE_EVIDENCE.md`, `docs/HDL_DEVELOPER.md`, `docs/TEST_DEVELOPER.md` |
| `e568493` | Plant the #116 release defect and each of its halves in the engine mutation arm | `tb/verilator/engine/p116_mutants.py` (new), `tb/verilator/engine/mutants.py`, `docs/TEST_DEVELOPER.md` |

Diff against main: 7 files, +148 −13. The RTL change is one deleted term plus comments.

## 1. The fix, and why this direction

`KL_gptp_engine.sv:341-344`: `if (ann_ctx_busy_r && ann_frame_capture_r)` becomes `if (ann_frame_capture_r)`. Every captured frame now arms the three-clock release countdown at its EOF, whether or not its word-8 reservation has landed yet. The comment at `:331-340` gives the reasoning and cites 802.1AS-2011 10.3.10.2.1 and 10.3.11. The reservation comment at `:365-370` now states its bound.

Case by case, why this is safe:

- **busy=1 at EOF.** Behaviour is identical. This covers every frame long enough to be accepted (78 octets or more), every frame poisoned after word 8, and the zero-gap inheritance case.
- **busy=0 at EOF, captured.** This is the only behaviour change. Such frames are:
  - non-Announces;
  - Announces cut at 66 octets or fewer, which reserve nothing: the release at EOF+3 is a no-op, because the next frame's word-8 write lands no sooner than SOF+67;
  - Announces cut at 67 or 68 octets, which reserve at EOF+1 or EOF+0 and are now released at EOF+3.
- **No accepted Announce ever reaches EOF with busy=0,** so the event path (`:373-382`) is unchanged.

Rejected directions:

- **Reserve only on the accepted EOF qualification.** The qualification appears at EOF+2 (the event), but a zero-gap successor's SOF capture is decided at EOF+1. Refusing that successor needs a second "pending" flag, and that flag would itself need releasing on every refusal: the same hazard moved. It would also drop the documented early reservation (the source and path staging guard).
- **The triage's literal option A** (arm on the word-8 write when no frame is in progress, or when EOF lands in the same clock). It adds a frame-open register and a three-term enable to fix the same two lengths. The chosen form removes logic instead.

## 2. Timing: no added logic

**Added logic: none.** One AND input is removed from the `ann_fin_wait_r` load condition, and `ann_ctx_busy_r` loses that fanout.

Evidence: sv2v + yosys on main's RTL and on the fix (receipts `timing/`):

| Register | Generic gates (no ABC) | LUT-mapped (`synth_xilinx`) |
|---|---|---|
| `ann_fin_wait_r[0..2]` | 16/17/20 cells → 15/16/19 (exactly one `$_AND_` fewer); one leaf fewer; depth 6/6/8 → 6/6/8 | 11/12/12 cells → 11/11/11; 15 leaves → 14; depth 4 → 4 |
| `ann_ctx_busy_r` | 51 cells, depth 15 → identical | 16 cells, depth 5 → identical |

Whole-design yosys totals moved by hundreds of LUTs in both directions per type (`timing/stat-*.txt`). That is ABC's global remapping reacting to a one-literal change, not this change, so I do not claim them. The out-of-context Vivado run (`make ooc`) was not done: Vivado is not allowed on this lane.

## 3. Failing first, then green

- **`f368ca7`** (the test on main's RTL), `make -C tb/verilator/engine run`: pass 0 fails, 2264 checks / 329 FAIL (`receipts/01-test-at-main-rtl-f368ca7.log`). The first failures are the new phase's: "#116 67 octets: adopted got 02a1b2fffec3d4e5 exp 00f9f9fffe000001" and "the engine drops no Announce got 2 exp 0". The 68 and the 67+68 cases fail the same way (+2 drops each). The cut copies' own checks (one parser drop, no vector) pass. The remaining failures are later phases, because the context stays held until reset. The same run at the pre-reword hash `57d9780` (same tree) gave identical FAIL lines.
- **Each length alone at main.** In one run a held context never clears, so the committed phase shows the 67 case first. Each length is proven separately in two ways:
  - The mutation controls: "misses a reservation after its EOF" leaves only 67 held, and "misses a reservation on its EOF clock" leaves only 68 held. Each fails its own case's named checks (§4).
  - The scratch sweep (`receipts/sweep/`): every cut length 1..89, ascending and descending, at main. Ascending, the first length held is 67 (1..66 release). Descending, the first held is 68 (89..69 release). At the fix, all 89 are adopted in both orders with 0 drops.
- **Fix commit `7202672`** (same `hdl/` and `tb/` trees as `ec22901`/`e568493`), `make -j4 run`: 2361/2361, 2361/2361, 2361/2361 and 61/61 (`receipts/02-engine-suite-at-7202672.log`). Phase 8q adds 59 checks.
- **Zero gap** (scratch, `receipts/sweep/zerogap-*.log`). A whole Announce sent on the clock after a 66- or 67-octet cut is adopted, at main and at the fix. After a 68- or 69-octet cut it is refused, as the existing rule refuses the zero-gap successor of any frame that reserved before its EOF (`KL_gptp_engine.sv:347-351`). The next Announce is then adopted at the fix, while at main 68 holds the context forever.

## 4. Mutation controls (`p116_mutants.py`)

| Control | Leaves held | Named checks it must fail |
|---|---|---|
| the release countdown waits for a reserved context (the defect) | 67 and 68 | #116 67 octets: adopted, the engine drops no Announce |
| ... misses a reservation after its EOF | 67 | the same |
| ... misses a reservation on its EOF clock | 68 | #116 68 octets: adopted, the engine drops no Announce |

`mutants.py` changes: the import, the list entry, and `"#116 "` added to the named-check prefixes.

Result: all three are caught, each failing exactly its named checks. Under the 68-only control the 67 case passes with zero drops, so the 68-alone case is load-bearing on its own (`receipts/03-p116-mutants-tb-c59ade65.log`). The whole arm at the head is 180/180: the control and all 179 mutants, the 176 existing ones still caught (`receipts/04-make-all-e568493.log:828-836` for #116).

## 5. Consumer proof

Setup:

- A `--shared` clone of `$LANES/lab-compose-1129` at its HEAD `2427d7d717`. The lab checkout was never written; `git status` is clean before and after.
- In that clone only: the gptp-processor gitlink moved to `e568493` (one local commit, never pushed). Submodules were cloned from local paths.
- `tb/verilator/tsn_fuzz` was rebuilt clean: its products were removed with `logged-rm.sh` first.
- `gptp_ucode.hex` is byte-identical to the prep tree's and the pin's (sha256 `d89ed02e…`).
- Each seed ran through the triage replica (`receipts/tools/run1.sh`, which differs from `$VALIDATION_STORAGE/ptptriage2/run1.sh` only in its scratch root). Its own `cmp` of the copied hex passed, and was rechecked.

Results:

| Seeds | Storm cut | Pin `3ce71b768a` | Branch `e568493` |
|---|---|---|---|
| 2026120643, 649, 680 | 67 only | 643: FAIL (674/1, "still adopts the master after the storms": got our clock, exp the master) | 675 pass, 0 fail |
| 2026120644, 658, 664 | 68 only | 644: FAIL (the same) | 675 pass, 0 fail |
| 2026120670, 718 | 67 and 68 | (FAILED in filler-queue.log) | 675 pass, 0 fail |
| 2026120640, 641, 642, 645, 646, 647 | neither | (DONE rc=0 in filler-queue.log) | 675 pass, 0 fail |

All 8 failing seeds are batch-2 FAILED entries in `filler-queue.log`, and `predict.txt` classifies each one. The same 14 seeds also passed at the fix commit `7202672` (`receipts/consumer-7202672/`), which has the same `hdl/` tree (`da81a903`).

With the pin moved, the parent repository's code-quality gates also pass, as they do at the pin (`receipts/parent-gates/`): `check_hygiene.py --check` and the Python, C++ and SystemVerilog idiom ratchets.

## 6. Repository checks

`make` at the head `e568493` (the repository's own command; `TSAGEN_DIR` pointed at the prep tree's tsn-gen so tsngen runs instead of skipping): **exit 0**, 07:33 to 09:22 (`receipts/04-make-all-e568493.log`).

| Target | Result |
|---|---|
| contract | PASS |
| microCPU | 768/768 |
| parser | 482/482; mutation arm 35/35 |
| engine | 2361/2361 ×3, 61/61; engine passes test PASS; mutation order test 10/10; mutation arm 180/180 |
| gaskets | 81/81; arm 5/5 |
| tsngen | 290/290 against packet_gen; arm 4/4 |
| bench | tag test PASS |
| lint | clean |
| docs | diagrams check and selftest; docs check (14 current, 18 historical pages) and selftest (127 arms); source evidence 20 exact, 0 findings, and selftest |

`make ooc` (Vivado) was not run, by the lane's rules.

## 7. Optional item: `ev_drop_r` in the cosim STATE dump

**Not done, deliberately.** The STATE tuple lives in the consumer (`tb/verilator/tsn_fuzz/cosim_ptp.cpp:263-274`, append only), not in FPGA-gPTP. Step 3 requires that nothing but the gitlink changes there.

The engine already exports the counter as `dbg_ev_drop_o` (`KL_gptp_engine.sv:669`), and the consumer's wrapper already exposes it (`gptp_shadow_wrap.sv:145`). The follow-up is a one-line append of `dut->dbg_ev_drop_o` after `dbg_rx_drop_o` in that tuple, plus its reader in `fuzz_ptp.py`, in a consumer lane.

## 8. For the reviewer

- History was rewritten once before any push, to add "(#116)" to two subjects and say "owner" in the HDL guide line. The `hdl/` and `tb/` trees did not change. Receipts at `7202672`/`57d9780` are tied to the final commits by tree hash.
- PR-BODY.md uses public standards and the public issue only.
- No bench and no Vivado were used.
