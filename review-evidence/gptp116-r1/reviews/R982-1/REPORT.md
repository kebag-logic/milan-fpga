[R982] NEGATIVE - exact head e568493501787393f79383f842a6b77d4d81d133

# R982-1: independent external review of Mister-M-alt/FPGA-gPTP PR #117 (Closes #116)

- Head `e568493501787393f79383f842a6b77d4d81d133`, tree `293575934a3312defd801644ee5f17ae5a74be3b`, three commits on main `a96d11eafa6e7279b9c809c89c7832f4211f0df7`.
- Review start: https://github.com/Mister-M-alt/FPGA-gPTP/pull/117#issuecomment-7272960357
- Verdict: **NEGATIVE**, on one open MINOR finding (F1). Nothing else blocks.

## Summary

The change does what issue #116 asks. I reproduced the failing-first run, the fix, the three mutation controls, the cut-length sweep, the timing claim and the pin delta independently, and every one of those claims holds.

The one open finding is about the same line the change edits. At this head, a one-octet frame that follows an accepted Announce releases that Announce's context while its handler is still pending. A chasing Announce is then not dropped, and the owner's own update is lost. This behaviour is **not a regression**: main `a96d11e` does exactly the same, and the change does not make it worse. But the comment the change adds at that line, and the PR text, state that such a release always hits "a context that is already free", and the review focus asks whether every other release path is still correct. One is not.

Either closing the hole here (one term on the edited line, shown below to work) or a maintainer decision to track it separately, with the comment corrected, resolves F1.

## What was reconstructed and executed

Order followed: repository README and `docs/README.md` (the repository has no AGENTS.md, CONTRIBUTING.md or CHANGELOG at base or head), issue #116 (body only; it has no comments), the parser and engine RTL as interface authority, the diff `a96d11e..e568493` and its history, then the public packet `review-evidence/gptp116-r1/author` at `kebag-logic/milan-fpga@07e7f50d` and the PR text. The packet's 131 files match the published hashes of its manifest (`receipts/packet-manifest-check.txt`).

Everything below ran in exported copies of the trees, never in the review clone, with Verilator 5.050 (`Verilator 5.050 2026-07-01 rev v5.050`, the pinned build).

| Run | Result | Receipt |
|---|---|---|
| Engine suite at `f368ca7` (the test on main's RTL) | exit 2; 2264 checks, 329 FAIL; the FAIL lines are byte-identical to the author's receipt 01 | `receipts/engine-f368.log` |
| Engine suite at head | 2361/2361 in each shipping pass, 61/61 in the fourth | `receipts/engine-head.log` |
| Engine suite at main `a96d11e` | 2302/2302 ×3, 61/61 (phase 8q adds 59 checks) | `receipts/engine-main.log` |
| The three #116 mutation controls at head | control passes; 3 of 3 caught, each through its named checks | `receipts/mutants-p116-head.log` |
| Engine mutation arm at head, whole (13 at once, 65 min) | exit 0; 180 checks: 180 PASS, 0 FAIL (the control and 179 mutants); all 180 verdict lines also appear in the author's receipt 04 | `receipts/mutation-arm-head.log` |
| Mutation order test at head | 10/10 | `receipts/mutation-order-test-head.log` |
| Static check of the arm at head | 179 mutants, every pattern occurs exactly once, no duplicate name | `receipts/static-mutant-patterns-head.txt` |
| Docs, source evidence, diagrams and contract gates at head | all PASS (source evidence: 20 exact, 0 findings) | `receipts/docs-gates-head.log` |
| Lint of the engine at head (`-Wall`, the Makefile's waivers) | clean, exit 0 | `receipts/lint-head.log` |
| Reviewer probes (below) | see each focus item | `probes/` |

The probes are my own harness patch (`scripts/r982_probe_patch.py`), written independently of the author's scratch tools. They read the engine's reservation register directly, and a monitor checks on every clock that an Announce whose event was pushed keeps the reservation until its handler ends.

## The six focus items

**(1) Failing first.** Confirmed. At `f368ca7` the first failures are phase 8q's, for the issue's cause: `#116 67 octets: adopted` reads our own clock, and `the engine drops no Announce` reads 2 against 0. The later 308 failures follow because the context stays held. At head all four passes are green.

**(2) Mutation controls.** Confirmed for the three new controls: the defect, the 67-octet half and the 68-octet half are each caught through both named checks. Under the 68-only control the 67-octet case passes with no drop, so the 68-octet case is load-bearing on its own. All 179 mutant patterns occur exactly once in the head's sources. I also reran the whole arm at head: exit 0, 180/180, with every older mutant still caught and every verdict line equal to one in the author's receipt 04.

**(3) Cut-length sweep.** Confirmed, and more strictly than the author's run: each length ran from reset in its own process, so no length inherits a held context.

| RTL | Lengths 1..89 that leave the context held | Next whole Announce |
|---|---|---|
| main | exactly 67 and 68 | not adopted after 67 or 68 (2 engine drops); adopted after every other length |
| head | none | adopted after all 89, 0 engine drops |

The reservation trace at head is `0110000…` after a 67-octet cut and `1110000…` after 68 to 89: set by the word-8 write, clear from the fourth clock after EOF (`probes/sweep-*.log`). The same holds with idle clocks inside the frame and with `rx_err_i` on the octets around the priority word (`probes/gap-err-*.log`); on main the same variants hold the context.

**(4) Consumer proof.** Checked from the receipts; I did not rerun the consumer campaign.

- The lab commit `2427d7d7` is public and its gitlink is the pin `3ce71b768a` (`receipts/hosted-and-public-state.txt`). The author's `setup.txt` shows a one-line gitlink diff and a clean status; the commit that moves the gitlink is local to the author and not public.
- The microcode image hash `d89ed02e…` in `setup.txt` equals the hash of this repository's tracked image at head, and the generator and the image have no diff between the pin and the head.
- All 14 seeds end `675 pass, 0 fail` with exit 0 at head. The two pin-side controls (seeds …643 and …644) fail the one check "still adopts the master after the storms".
- Limit: the pin-side failure of the other six failing seeds, and the pin-side pass of the six passing seeds, are cited from logs that are not in the public packet (S3).

**(5) Timing and the other release paths.**

- Timing: confirmed. My own open-synthesis cone tool gives the same figures as the author's: each countdown bit loses one AND (16/17/20 cells to 15/16/19) at unchanged depth 6/6/8, and the reservation register is identical (51 cells, depth 15) (`timing/cone-*.txt`). No vendor timing run exists for this head.
- Handler end (`KL_gptp_engine.sv:382`): unchanged; in 12 stress seeds every pushed Announce ends (`probes/stress-head.log`).
- Failed push (`:379`): correct at head and main. With the event queue full, the Announce is one counted drop and the reservation clears on the event clock; the next Announce commits (`probes/qfull-*.log`).
- Countdown expiry for a frame poisoned after word 8 (`:351`): correct. A zero-gap successor is refused once and the next Announce is adopted (`probes/zgap-head.log`).
- Refusal of a chaser while an owner is pending: correct when no one-octet frame intervenes (`probes/runt-head.log`, lines with `len 0`, `len 2`, `len 3`).
- **One-octet frame after an owner: not correct. This is F1.**

**(6) Pin delta.** Confirmed. `git diff --stat 3ce71b768a..e5684935 -- hdl/` is `hdl/top/KL_gptp_engine.sv`, +16 −4, and nothing else. The `hdl/` tree is `48cb0525` at both the pin and main, and `da81a903` at both `ec22901` and the head (`receipts/pin-delta.txt`).

Docs state the behaviour (HDL guide, test guide, source comments). There is no CHANGELOG in this repository to check. The delta, the commit messages and the PR text contain no private names, no tool or model names, and no lane, round, reviewer or issue-comment labels.

## Findings

### F1 — MINOR — RTL, Robustness, Docs

**A one-octet frame after an accepted Announce releases that Announce's context; the new comment says this cannot happen.**

- **Where:** `hdl/top/KL_gptp_engine.sv:331-344` (the comment and the arm condition the change rewrites), with `:327-328` and `:351`. Also the PR text, "Fix", third bullet.
- **Mechanism:** on a beat that is both SOF and EOF, the arm at `:343` reads `ann_frame_capture_r` before `:328` updates it, so it reads the *previous* frame's qualification. After an accepted Announce that flag is still 1. A one-octet frame that is the next frame after that Announce, three or more clocks after its EOF, therefore re-arms the countdown. The accepted event has already passed, so nothing cancels it, and `:351` clears the reservation three clocks later while the owner's event is queued or its handler is running. The parser accepts one-octet frames on this face by design (`KL_gptp_rx_parser.sv:712-715`, `:728`).
- **Evidence at head** (`probes/runt-head.log`, dispatch stalled, owner A, one-octet frame, chaser B):

  | Case | Reservation after the short frame | Engine drops | Commits | Owner's commit |
  |---|---|---|---|---|
  | design intent | 1 | 1 | 1 | count 5, head = the grandmaster, A's two hops |
  | no short frame, or 2 or 3 octets | 1 | 1 | 1 | as intended |
  | one octet, 0 or 1 idle clocks after EOF | 1 | 1 | 1 | as intended |
  | **one octet, 2 or more idle clocks after EOF** | **0** | **0** | **2** | **count 4, a path that is not A's** |

- **No stall is needed.** With dispatch free, the reservation is held for 514 clocks after an accepted Announce's EOF; a one-octet frame anywhere in that window clears it (`probes/lat-head.log`).
- **Stress** (`probes/stress-head.log`, 12 seeds × 600 frames): every seed breaks the owner invariant. In every seed the first break comes two to four clocks after a one-octet frame, and the last longer frame before it is a whole Announce.
- **Not a regression:** main's RTL gives the same results line for line (`probes/runt-main.log`), and the eight stress seeds that reach an owner on main break first at the same cycle as at head (`probes/stress-main.log`).
- **What the delta states:** the new comment says "Every captured frame arms the release countdown at its EOF" and "A frame that reserved nothing releases a context that is already free". The PR text says the same and adds "No other frame can reserve before it expires". For a one-octet frame both are false at this head: it is judged by its predecessor's flag, and it releases a context that is owned.
- **Impact:** the frozen-context rule the engine documents ("at most one Announce may own it") is broken by one malformed frame. The chasing Announce is processed in the owner's place, the owner's own information is lost, and nothing is counted. The next Announce repairs the state, so the effect is transient; it needs a one-octet frame on the byte face. A campaign that truncates frames at random lengths, as the consumer's does, could produce one; I did not check that campaign's length range.
- **Required outcome, either of:**
  1. Close it in this change: arm the countdown from the frame's own qualification, so that a one-octet frame arms nothing, and add a directed engine check and a mutation control for it. One term is enough: with `ann_frame_capture_r && !rx_sof_i` at `:343` (`probes/candidate-qualification.diff`, a disposable probe, not a proposed patch), the short-frame cases behave as designed, the 12 stress seeds show 0 breaks, the sweep, gap and zero-gap results are byte-identical to the head's, the engine suite stays 2361 + 61 green, and the countdown cone is back to its size on main at unchanged depth (`probes/*-cand.log`, `receipts/extra-mutants-head.log` line X4, `timing/cone-cand.txt`).
  2. Or the maintainer rules it outside #116: a public issue is opened, and the comment at `:331-340` and the PR text state the one-octet exception and cite that issue instead of claiming the release always finds a free context.
- **Verification:** for outcome 1, `scripts/probe_run.sh <probe-copy> probes/modes-runt.txt` must print reservation 1, engine drops 1, commits 1 on every line, and `probes/modes-stress.txt` must print `safety 0 double 0` on every seed. For outcome 2, the linked issue and the corrected text.

### RESIDUE (wording only; exact fixes)

- **R1** `tb/verilator/engine/sim_main.cpp:2952`: the banner says the cut Announce "reserves nothing". With this fix it does reserve and is then released. Fix: `// ---- 8q: #116, an Announce cut at its priority word keeps nothing reserved --`.
- **R2** `hdl/top/KL_gptp_engine.sv:333`, `tb/verilator/engine/p116_mutants.py:6-7`, `tb/verilator/engine/sim_main.cpp:2954`, and the PR text: "frame octet 66" is a zero-based index beside lengths counted from one ("cut to 67 octets"). The tree's term for a zero-based position is "frame index" (`KL_gptp_rx_parser.sv:282`, `path_mutants.py:135`). Fix: "frame index 66" in all four places.
- **R3** `hdl/top/KL_gptp_engine.sv:329-340`: one comment block now explains two statements. Lines 329-330 belong to `ann_event_capture_r` at `:342`; lines 331-340 belong to the arm at `:343`. Fix: move lines 331-340 to directly above `:343`.

### SUGGESTIONS (do not affect the verdict)

- **S1** The zero-gap behaviour the PR text describes (a whole Announce on the clock after a 67-octet cut is adopted; after a 68-octet cut it is one counted drop and the next is adopted) has scratch evidence only. My probes agree (`probes/zgap-head.log`). A committed case would keep it.
- **S2** Pre-existing, outside the delta: no committed check guards the failed-push release at `KL_gptp_engine.sv:379`. Removing that line leaves the suite 2422/2422 green (`receipts/extra-mutants-head.log`, X5), although the behaviour itself is correct (`probes/qfull-head.log`). Without it a queue-full Announce would hold the context forever, the same failure class as #116. Worth a follow-up issue.
- **S3** Publish the pin-side logs, or the queue excerpt, for the six failing seeds and six passing seeds that the packet cites but does not contain; or say in the PR text that two failing seeds were re-run at the pin.
- **S4** `enqueue_announce` (`sim_main.cpp:3365-3385`) still builds the same Announce by hand that the new `announce_frame` now returns. It could call it.

## Lens notes

- **Conformance.** The clause numbers (802.1AS-2011 10.3.10.2.1 qualifyAnnounce, 10.3.11, Table 10-7's 64 octets) agree with the repository's existing citations and with the parser's 78-octet minimum. After any truncated Announce, the next qualified Announce reaches BMCA at head. A valid Announce is refused only when its SOF falls within three clocks of a refused reservation's EOF, which is shorter than any inter-frame spacing on the medium. Clean.
- **RTL.** One AND term removed; no state, reset or port change; lint clean. Unclean only through F1.
- **Robustness.** 90 cut lengths, 29 gap and error variants, 44 zero-gap variants, the queue-full path and 12 stress seeds behave correctly at head, apart from F1.
- **Tests.** Phase 8q meets the issue's regression text and fails first for the right reason. Six planted probes show which checks guard the changed logic: the event's cancel, the countdown length and the capture rule are caught by the overload phase; a countdown that never releases is caught by 8q (`receipts/extra-mutants-head.log`). Before this change no mutant touched the Announce context registers; the three new controls are the first (`receipts/static-mutant-patterns-head.txt`). Clean; S1 and S2 are additions, not defects of the delta.
- **Docs.** The HDL guide line, the two test guide lines and the seven moved source-evidence anchors (+12 lines each) are correct, and the gates pass. `p116_mutants.py` has its header, documented constants and a documented helper. Unclean only through F1; R1 to R3 are residue.

## Reviewer-owned ledger

| Lens | State | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | CLEAN | issue #116 acceptance; clause citations in the delta; sweep, gap and zero-gap probes | R982-1 | e568493501787393f79383f842a6b77d4d81d133 |
| RTL | UNCLEAN (F1) | `KL_gptp_engine.sv:314-386`, `:598-649`, `:735-809`; `KL_gptp_rx_parser.sv:398-728`; lint; cone probe | R982-1 | e568493501787393f79383f842a6b77d4d81d133 |
| Robustness | UNCLEAN (F1) | sweep, gap, `rx_err_i`, zero-gap, short-frame, queue-full, latency and stress probes at main, head and the candidate | R982-1 | e568493501787393f79383f842a6b77d4d81d133 |
| Tests | CLEAN | phase 8q; `p116_mutants.py`; `mutants.py` delta; failing-first rerun; three controls; whole arm; six planted probes | R982-1 | e568493501787393f79383f842a6b77d4d81d133 |
| Docs | UNCLEAN (F1) | source comments in the delta; `HDL_DEVELOPER.md`, `TEST_DEVELOPER.md`, `SOURCE_EVIDENCE.md`; docs gates; PR text; commit messages | R982-1 | e568493501787393f79383f842a6b77d4d81d133 |

## Prior public review findings

Read after the pass above was complete. PR #117 has two review-start notices and nothing else: no review, no review comment, no finding. Issue #116 has no comments. There is nothing to resolve or retain.

## Limits

- No manager source bank exists at this head, and I claim none. Hosted checks: none executed at this head (no check run, no status context; `receipts/hosted-and-public-state.txt`).
- I did not run the repository's full `make`: the microCPU, parser, gasket, tsngen and bench suites and the engine passes test were not rerun. The delta touches none of their files.
- The consumer campaign, vendor synthesis (`make ooc`), hardware and physical calibration were not run. The timing evidence is open synthesis only.
- Clause text was not re-read from the standard; the numbers were cross-checked against the repository's existing citations.
- The probe builds expose internal signals for reading (`--public-flat-rw`); the unpatched suite was run separately without it. The stress is 12 seeds of 600 frames from one harness state.
- The probe patch gained modes during the round (short-frame, latency, queue-full). The sweep, gap and zero-gap modes were rerun with the final binaries and gave byte-identical logs (`probes/rerun-final-binaries-head.log` and `-main.log`, 163 lines each).
- Host paths in the receipts are replaced by `$PACKET`, `$PINNED_VERILATOR`, `$PINNED_VERILATOR_ROOT` and `$HOME`; `scripts/verilator_j.sh` reads the simulator from `$PINNED_VERILATOR` or `$R982_VERILATOR`.

## Pending manager duties

- Disposition of F1: fix here, or a scope ruling with a public issue and the corrected comment and PR text.
- Residue checklist: R1, R2, R3.
- Follow-up issue for S2 if accepted.
- The current-dev merge candidate's builder and native banks, and their receipts on the PR.
- Vendor out-of-context timing for the merged engine.
- The consumer's pin move, its changelog entry, and the optional engine drop counter in its state dump (issue #116's optional item, not in this change).

## Packet layout

- `scripts/`: `engine_run.sh` (suite), `mutation_arm.sh`, `mutants_subset.py`, `extra_mutants.py` (planted probes), `r982_probe_patch.py`, `probe_build.sh`, `probe_run.sh` (harness probes), `cone_probe.sh`, `cone_probe.py` (cones), `verilator_j.sh` (pinned simulator wrapper). Each states its usage in its header.
- `probes/`: the mode lists (`modes-*.txt`) and one log per mode list and RTL (`-main`: main's RTL under the head's harness; `-head`; `-cand`: the head with the candidate term of F1).
- `receipts/`: suite, arm, gate, lint and state receipts. `timing/`: the cone figures.
- To repeat a probe: export a tree with `git archive`, run `probe_build.sh <tree> <copy> <log>`, then `probe_run.sh <copy> probes/modes-<name>.txt <out>`.

## Clone state

The review clone was never built in or edited. A `--help` call of mine left three ignored `__pycache__` directories, which I removed. Final state (`receipts/clone-verify.txt`): HEAD and tree as above; `git status --porcelain --ignored` empty; index equal to HEAD; all 124 tracked files rehashed from the worktree with 0 byte or mode mismatches; the repository has no submodule gitlinks.

R982-1 FINISHED
