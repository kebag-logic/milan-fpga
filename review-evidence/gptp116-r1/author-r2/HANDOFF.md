# gptp116-a881: handoff

**Status: ROUND 2 DONE, review ready at `e03e02e`.** R981-1 F1 is done. R982-1 F1 is under fallback (b) by the owner's decision of 11:25. Everything is green at the head: the full `make` (exit 0, engine arm 181/181), the engine suite, the four #116 controls, 14/14 consumer seeds, R981-1's chaser probe and the parent gates. Not pushed; nothing posted.

ETA: none; nothing is running.

**First action before any push:** open the public issue from `ISSUE-DRAFT.md`. The branch cites it as **#118**, the next free number at 11:30. If it gets another number, change `#118` in `hdl/top/KL_gptp_engine.sv` (one comment line), `docs/HDL_DEVELOPER.md` (one line) and the PR text: comments and docs only.

## Round 2: what was done

Five commits on round 1's head `e568493` (`0386fcf`, `71cb811`, `2e7a14c`, `1336163`, `e03e02e`). Not pushed; nothing posted.

1. **R981-1 F1, the over-release side.**
   - The check: phase 8q's `hold_the_owner_s_context_past_a_chaser()`. An owner is queued behind a stalled dispatch, then a zero-gap chaser, then an Announce after 40 clocks. It must be a counted drop, must never commit, and only the owner may be adopted.
   - The control: "the release countdown arms on every EOF", caught by those three named checks.
   - The comment says why a chaser must not arm.
2. **R982-1 F1, the one-octet frame.**
   - Reproduced first with the reviewer's own tools (pre-existing, as they found).
   - Then, by the owner's decision (RULING-1110 fallback (b)), the arm line stays as at `e568493`. The comment, the HDL guide and the PR text state the exception and cite #118.
   - **RTL logic is unchanged from `e568493`:** comment-stripped preprocessing of every RTL file is identical (receipts/08). So the bench images can carry, subject to the manager's bitstream-payload check.
3. **Residue.**
   - R981-1 R1;
   - R982-1 R1, R2 ("frame index 66") and R3 (the comment moved above the arm);
   - R982-1 S4 (`enqueue_announce` uses `announce_frame`);
   - R981-1 S1 / R982-1 S3: pin-side runs of all 14 seeds, each with a `.meta` identity file.
4. **Evidence:**
   - engine suite at the head 2365/2365 ×3 and 61/61;
   - the four #116 controls caught;
   - R981-1's chaser probe passes;
   - consumer at the head: 14/14 at 675/0;
   - at the pin: 8 FAIL on the issue's check, 6 pass.

Details: `REVIEW-READY.md` (round 2 at the top). PR text: `PR-BODY.md`. Issue text: `ISSUE-DRAFT.md`. Evidence: `receipts/INDEX.md`.

## Open items

- Open #118 (above), then push round 2 and queue both re-reviews.
- R982-1 S1 (commit the zero-gap case) and S2 (failed-push release unguarded): not in this round. S2 is a follow-up issue after the flip, per RULING-1110.
- The issue's optional item (`dbg_ev_drop_o` in the consumer's STATE dump) is consumer-side, as in round 1.

## Scratch and units

- **Scratch:** `$VALIDATION_STORAGE/gptp116-a881-scratch` (242 MB, under the 8 GB cap). It holds:
  - the consumer clones: `consumer/` (gitlink at `e03e02e`, local commit `851ae1c6`, never pushed) and `consumer-pin/` (unchanged, plus `protocol-processor` initialised for the parent gates);
  - `seeds/` (each run with its `.meta`), `logs/` and `tools/`.

  The worktrees, probe copies and temporary directories are removed, each logged in `disk-cleanup.log`. One slip: an empty `tmp/` went by a plain `rmdir`; I recreated it and removed it again through `logged-rm.sh`, so the log has it.
- **Units:**
  - All run at CPUWeight 1000 (the manager raised it at 07:15).
  - `r2-make`, the full make at `2e7a14c`, was stopped by unit name once round 2 moved to fallback (b) and the head changed. Nothing was killed by pattern.
  - Nothing is left running: `r3-make` ended at 13:58 with exit 0.
- **Review clone:** `$VALIDATION_STORAGE/gptp116-a881` on `116-announce-ctx-release`, clean.

REVIEW READY e03e02e
