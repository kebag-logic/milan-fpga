[R981] NEGATIVE - exact head e568493501787393f79383f842a6b77d4d81d133

# R981-1 independent review: FPGA-gPTP PR #117 (Closes #116)

- Exact head: `e568493501787393f79383f842a6b77d4d81d133`, tree `293575934a3312defd801644ee5f17ae5a74be3b`.
- Base: `main` at `a96d11eafa6e7279b9c809c89c7832f4211f0df7`. Three commits: `f368ca7` (test), `ec22901` (fix), `e568493` (mutation controls).
- Role: internal reviewer, cleared context. Lenses applied independently: Conformance, RTL, Robustness, Tests, Docs.
- Prior public review findings on this PR: none. At review time the PR had only the two review-start comments, no reviews and no inline comments. There is nothing to resolve or retain.

## Verdict summary

The fix is correct. I reproduced every claim the PR makes about it:

- failing-first;
- the three controls caught;
- the 1..89 sweep;
- no logic added, cone depth unchanged;
- the pin delta is this change only.

One MINOR finding still makes the verdict NEGATIVE. After this change, `ann_frame_capture_r` is the only qualifier left on the release countdown's arm condition. Nothing pins it:

- A mutant that drops it survives all four engine passes and the arm's own grader.
- That mutant observably corrupts the frozen Announce context: a late Announce commits while the owner is still queued.
- The new controls test only the missed-release direction, and the arm comment does not say why an uncaptured frame must not arm a release.

This coverage gap predates the PR (the same mutation on the base condition also survives the base suite). The PR's change, though, is exactly the widening of that condition, so the boundary it now relies on needs a check.

## Findings

### F1 - MINOR - Tests, Robustness, RTL: the over-release side of the widened arm condition is unpinned

- **Where:**
  - `hdl/top/KL_gptp_engine.sv:343`: the arm condition, now `if (ann_frame_capture_r)`.
  - `hdl/top/KL_gptp_engine.sv:331-340`: its comment.
  - `tb/verilator/engine/p116_mutants.py:36-53`: the three controls, all narrowing.
  - `tb/verilator/engine/sim_main.cpp:3392`: the overload phase, whose chasers are zero-gap with nothing after them while the owner waits.
- **Authority:**
  - 802.1AS-2011 10.3.10.2.1 and 10.3.11: an Announce is qualified and then applied from one coherent message. The frozen context exists to prevent a mixed epoch (`KL_gptp_engine.sv:324-326`, `:374-376`).
  - The repository's mutation rule (`tb/verilator/engine/Makefile:102`, "prove the checks above are load-bearing").
  - Owner rule 2026-11-29: a missing why-comment is a real finding.
- **Evidence:**
  - `receipts/probe_M1.diff` changes the arm condition to `if (1'b1)`, so every EOF arms a release, captured or not. The full engine suite stays green (`receipts/probe_M1_suite.log`: 2361/2361 ×3 and 61/61, rc 0).
  - The arm's own driver grades it `[FAIL] mutant SURVIVED` (`receipts/arm_over_release_probe.log`, rc 1).
  - `scripts/chaser_probe.py` stalls dispatch and queues owner A, then a zero-gap chaser B, then Announce D 40 clocks later while A is still queued:
    - head: 1 commit, 2 counted drops (`receipts/chaser_head.txt`, PASS);
    - mutant: **2 commits, 1 drop** (`receipts/chaser_probeM1.txt`, FAIL). D was captured into the context A still owns.
  - The gap predates this PR. On the base tree with its own tests, `if (ann_ctx_busy_r)` (capture term dropped) passes 2302 ×3 and 61/61 (`receipts/probe_M1b_base_tests_suite.log`) and fails the chaser probe (`receipts/chaser_probeM1b.txt`).
  - Control: probe M2 (an accepted owner's event no longer cancels the countdown) is caught (`receipts/probe_M2_suite.log`, 8 FAIL). That release path is guarded.
- **Impact:**
  - The shipped RTL is correct.
  - The new comment says releases by frames that reserved nothing are harmless. That invites dropping the remaining qualifier as redundant, and the suite would let it through.
  - A queued owner's frozen context could then be overwritten by a later Announce: a torn or duplicate BMCA update, the hazard the context exists to prevent.
- **Required outcome:**
  1. An engine-suite check: with an owner queued behind stalled dispatch, a chaser is followed after a gap longer than three clocks by another Announce. That Announce must be a counted drop and must not commit.
  2. A #116 mutation control, "the release countdown arms on every EOF" (capture term dropped), caught by that check.
  3. The arm comment at `:331-340` states why a frame that started while the context was owned must not arm a release: it would free a queued owner's context.
- **Verification:**
  - the new control is graded caught by `mutants.py`;
  - the engine suite passes ×4;
  - the arm reports all entries caught;
  - `scripts/chaser_probe.py` (or the committed equivalent) still passes at the new head.

### R1 - RESIDUE - Docs: the new HDL-guide sentence splits a pair and uses an undefined term

- **Where:** `docs/HDL_DEVELOPER.md:58`, "A refused owner frees the context three clocks after EOF."
- **Problem:**
  - It sits between "Chasing Announces become counted drops." (`:56`) and "Other event types may continue." (`:60`), which describe the same situation, so the last sentence now seems to follow the release.
  - "Refused owner" is not defined anywhere.
- **Classification:** pure prose. It changes no figure, test, code or clause claim.
- **Exact fix:** move the line after `:60` and reword it to: "An Announce the parser refuses after reserving the context, such as one cut to 67 or 68 octets, frees it three clocks after EOF (#116)."

### S1 - SUGGESTION - Consumer receipts: bind every seed's pin-side verdict publicly

- The public packet re-runs only seeds 2026120643 and 2026120644 at the pin (both FAIL, 674/1).
- The other six failing seeds, and the "passed before" status of the six passing seeds, come from a queue log that is not in the packet.
- The seed logs do not print their seed.
- The 14 `TEST_RESULTS.md` copies are byte-identical (sha256 `679649…`), so they are not per-seed evidence.
- The head-side result, 14/14 at 675/0 rc 0, is public and is what matters for the fix, so this does not change the verdict.
- A future packet could carry the pin-side run of every listed seed and print the seed in each log.

## Checks requested by the review scope

1. **Failing first: reproduced.**
   - Base RTL `a96d11ea` with the head's tests: `make run` gives 2264 checks, 329 FAIL, rc 2 (`receipts/base_rtl_head_tests_suite.log`).
   - The first 21 FAILs are phase 8q: "#116 67 octets: adopted got 02a1b2fffec3d4e5 exp 00f9f9fffe000001" and "the engine drops no Announce got 2 exp 0". The 68 and 67+68 cases fail the same way.
   - The cut copies' own checks (one parser drop, no vector published) pass.
   - Later failures follow from the held context.
   - At head: 2361/2361 ×3 and 61/61, rc 0 (`receipts/head_engine_suite.log`). Phase 8q has 59 checks: 19 + 19 + 21, counted from the code, and 2361 − 2302 = 59.
2. **Mutation controls: reproduced.**
   - The three #116 controls are graded through `mutants.py`'s own driver: control PASS, each caught, each failing exactly its named checks (`receipts/arm_p116_controls.log`, rc 0).
   - "Misses a reservation after its EOF" fails only the 67 case's names; "misses a reservation on its EOF clock" fails only the 68 case's.
   - The whole arm at head ran in two drivers of the arm's own code, 16 jobs in total (`receipts/head_mutation_arm_head_driver_stopped.log`, `receipts/head_mutation_arm_tail100.log`; union in `receipts/arm_union.txt`):
     - the head driver graded the control plus entries 0..100, then was stopped by me;
     - the tail driver graded the control plus entries 100..178, rc 0;
     - result: 179 of 179 mutants caught (entry 100 graded twice), control passes, **180/180**, every older mutant still caught.
   - The arm has no control on the over-release side: F1.
3. **Cut-length sweep 1..89: reproduced, with direct register visibility.** `scripts/sweep_probe.py` reads `ann_ctx_busy_r` itself (`receipts/sweep_summary.txt`, `receipts/sweep_*.txt`):
   - Base RTL: exactly 67 and 68 leave the context held and the better master unadopted, both after an idle gap and after a prior adoption.
   - Head: no length 1..89 holds it, in any mode.
   - Zero gap at base: 67 self-heals (the successor's capture is decided on the write clock) and 68 holds forever.
   - Zero gap at head: after 68..89 the zero-gap successor is refused (the existing rule) and the next one is adopted. This matches the PR body.
4. **Consumer proof (published receipts only, not re-run):**
   - Consumer commit `2427d7d7171e…` is public; its `gptp-processor` gitlink is `3ce71b768a`.
   - `setup.txt` records the clone diff as the gitlink only, moved to `e5684935`, and records `gptp_ucode.hex` sha256 `d89ed02e…` as equal at the pin and at the head.
   - At head, all 14 seed logs read 675 pass, 0 fail, rc 0. The same 14 also pass at `7202672`, which has the same `hdl/` tree `da81a903`.
   - At the pin, seeds 643 and 644 fail "still adopts the master after the storms" with our clock instead of the master.
   - Generator unchanged: `hdl/ucode` has no delta from pin to head. Limits on the receipts: S1.
5. **Timing and the other release paths:**
   - The RTL diff removes one AND term.
   - `scripts/cone_check.py` (sv2v + yosys generic gates, no ABC; `receipts/cone_check.txt`):
     - `ann_ctx_busy_r`: identical (51 cells, depth 15);
     - each `ann_fin_wait_r` bit: one `$_AND_` and one leaf fewer, depth 6/6/8 unchanged.
   - This agrees with the author's `timing/` receipts. I did not do LUT mapping, and no vendor synthesis was run.
   - Release paths reviewed by case:
     - Busy at EOF: unchanged.
     - Captured and not yet reserved at EOF: the countdown expires at EOF+3, before any successor's word-8 write at SOF+67 or later. Valid gaps cannot push the write past EOF+1, because it is registered one clock after the octet-66 beat.
     - An accepted event still cancels the countdown (probe M2 caught).
     - A failed push and the handler END still release.
     - Uncaptured chasers do not arm, by the capture term (unpinned: F1).
6. **Pin delta:**
   - `3ce71b768a..e5684935` under `hdl/` is `hdl/top/KL_gptp_engine.sv` only (+16 −4).
   - `hdl` trees: pin = base = `48cb0525`, head = `da81a903` (`receipts/tools_and_pin_delta.txt`).
   - The repository has no submodules (`receipts/clone_verify.txt`: gitlinks none).

## Lens notes

- **Conformance:**
  - The fix restores PortAnnounceReceive/Information behaviour (802.1AS-2011 10.3.10.2.1, 10.3.11): a refused truncated frame no longer blocks qualification of later Announces.
  - The cited clauses and "Table 10-7 (Announce 64)" agree with existing repository usage (`hdl/wire/KL_gptp_rx_parser.sv:275`, `docs/INTEGRATION.md:690`, `:850`).
  - The offset arithmetic checks out: priority2 is frame octet 66 = 14 + 52 (`OFF_AN_P2_C = 66`), and the word-8 write is registered on that beat.
- **RTL:**
  - The one-term removal is correct, and its comment carries the issue and clause IDs.
  - The reservation comment's bound is accurate.
  - Lint is clean with the pinned Verilator (`receipts/head_engine_lint.log`).
  - Missing why-comment for the capture qualifier: F1.
- **Robustness:**
  - The sweep and zero-gap matrix are clean at head.
  - Release paths are as above. M2 is caught; M1 survives: F1.
- **Tests:**
  - Phase 8q is failing-first for the issue's cause, has well-named checks, and each length is load-bearing through its own control.
  - `p116_mutants.py` has a module docstring explaining why it is a separate module, documented constants, and a documented helper.
  - Over-release side unpinned: F1.
- **Docs:**
  - `docs/SOURCE_EVIDENCE.md` anchors moved by 12 lines; `make docs` reports 20 exact, 0 findings, selftests PASS (`receipts/head_make_docs.log`).
  - The test guide lists the phase and its controls.
  - Wording: R1.
  - There is no CHANGELOG in this repository at base or head; behaviour changes are recorded in the guides with issue tags, which this PR follows. The consumer-side CHANGELOG belongs to the pin-move lane.
- **Comment rule and privacy:**
  - No lane labels, round or reviewer IDs, or issue-comment IDs in the added source comments.
  - No private or tool/model names in the delta, the commit messages, the PR body or the public evidence packet. The packet names lanes, which is allowed there.
  - Commits are authored by the project identity.

## Reviewer-owned ledger

| Lens | CLEAN/UNCLEAN | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | CLEAN | `KL_gptp_engine.sv:324-386`, parser `:220-226`, `:595-610`, clause and table citations against repository usage, sweep behaviour | R981-1 | e568493501787393f79383f842a6b77d4d81d133 |
| RTL | UNCLEAN (F1) | engine diff, all `ann_ctx_busy_r`/`ann_fin_wait_r` writers, lint, generic-gate cones at base and head | R981-1 | e568493501787393f79383f842a6b77d4d81d133 |
| Robustness | UNCLEAN (F1) | 1..89 sweep ×3 modes at base and head, zero-gap matrix, probes M1/M2/M1b, chaser probe | R981-1 | e568493501787393f79383f842a6b77d4d81d133 |
| Tests | UNCLEAN (F1) | phase 8q, failing-first run, four passes at head, #116 controls, full arm 180/180 (two drivers), over-release probe | R981-1 | e568493501787393f79383f842a6b77d4d81d133 |
| Docs | CLEAN (R1 residue) | HDL/TEST guides, SOURCE_EVIDENCE anchors and `make docs`, PR body, author packet and receipts | R981-1 | e568493501787393f79383f842a6b77d4d81d133 |

## Real limits

- **Consumer campaign:** not re-run. The consumer evidence is the author's published receipts only (S1).
- **Synthesis:**
  - My cone check is generic-gate only, without LUT mapping.
  - Out-of-context vendor synthesis (`make ooc`) was not run, by me or by the author.
- **Tests not run:** the parser, microCPU, gaskets, tsngen and bench suites, `passes-test`, and the mutation order and jobs tests. The repository's full `make` was not run; the author's receipt `04-make-all-e568493.log` (rc 0) covers them. I ran the engine suite, the engine mutation arm, engine lint and `make docs`.
- **Arm drivers:** the arm ran in two drivers of its own code (described above), not as one `mutants.py` invocation.
- **Hosted CI:** none. The repository has no workflows, and the head has 0 check runs and an empty status.
- **Physical calibration:** NOT RUN. Field skips are not hardware proof.
- **Probe stimulus:** the sweep and chaser probes are reviewer harness patches in disposable copies. They use the harness's own frame builders, so a harness-level error would affect both base and head alike.
- **Redaction:** the pinned toolchain's install path in five build logs was redacted to `<pinned-verilator-root>`. Nothing else was edited.
- **Clone:** after the probes it verified at exact head bytes, modes, index and clean status (`receipts/clone_verify.txt`). I had created `__pycache__` directories in it with one `--help` call; I removed them before any probe ran.

## Pending manager duties

- Current-dev merge candidate (source base `a96d11ea`, live dev `c4c59cfd`): builder and native banks, and linking their receipts. No manager source bank ran at this head, and none is claimed.
- Hosted/act acceptance.
- Carry R1 to the residue checklist.
- Re-review after F1 is addressed.
- Consumer pin move to the merged commit, and its CHANGELOG, in the consumer lane.
- The issue's optional item (`dbg_ev_drop_o` in the consumer co-simulation state dump), deferred to the consumer.

R981-1 FINISHED
