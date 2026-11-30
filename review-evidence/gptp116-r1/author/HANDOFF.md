# gptp116-a881: handoff

**Status: DONE, review ready at `e568493`.** Fix, test, mutation controls, consumer proof and the repository's full `make` are all green. Not pushed; nothing posted.

ETA: none; nothing is running. The next step is the owner's: push, open the PR with PR-BODY.md, then move the consumer's pin.

## What was done

FPGA-gPTP issue #116: an Announce cut to 67 or 68 octets left the Announce context reserved, and BMCA stopped adopting until reset. The fix is on `116-announce-ctx-release` in `$VALIDATION_STORAGE/gptp116-a881`, head `e568493`, three commits on main `a96d11e`. Not pushed; nothing posted.

1. **Failing first.** New engine phase 8q (`f368ca7`) cuts a better master's Announce to 67 octets, then separately to 68, then to both, and then expects the whole Announce to be adopted. On main's RTL the phase fails for the issue's cause: not adopted, and the engine drops the Announces.
2. **Fix.** `ec22901` makes every captured frame arm the release countdown at its EOF; it removes the `ann_ctx_busy_r &&` term. No logic is added; cone depth is unchanged (yosys, both mappings).
3. **Mutation controls.** `e568493` adds `p116_mutants.py`: the defect, and each of its two halves.
4. **Consumer proof.** A `--shared` clone of `lab-compose-1129` at `2427d7d717`, with only the gitlink moved to `e568493`. 8 failing seeds and 6 passing seeds now all pass, using the triage's replica command with a cmp-equal `gptp_ucode.hex`. At the pin, the controls 643 and 644 fail as triaged.
5. **Repository checks.** `make` at the head: exit 0, every target green, the engine mutation arm 180/180 (receipts/04). The parent's hygiene and idiom gates also pass with the pin moved.

Details: `REVIEW-READY.md`. PR text: `PR-BODY.md`. Evidence: `receipts/INDEX.md`.

## Open items

- **Optional item:** `ev_drop_r` in the consumer's cosim STATE dump is not done. It is a consumer-side change (`cosim_ptp.cpp` STATE tuple, append `dbg_ev_drop_o`), outside this lane's repository and outside the "nothing else changed" proof. See REVIEW-READY §7.
- **Pushing and the PR** are the owner's call. Then the consumer's pin moves in a consumer lane.

## Scratch and units

- Scratch: `$VALIDATION_STORAGE/gptp116-a881-scratch` (226 MB, under the 8 GB cap). It holds:
  - the consumer clones `consumer/` (gitlink at `e568493`, local commit `75628c8705`) and `consumer-pin/` (unchanged), kept so a reviewer can rerun a seed with `receipts/tools/run1.sh`;
  - `seeds/`, `logs/` and `tools/`.

  The worktrees, the yosys netlists and the temporary directories are already removed, each logged in `disk-cleanup.log`, and the clone's worktree list is pruned. The receipts hold copies of everything, so the rest can go too, with `logged-rm.sh`.
- Units: every `milan-gptp116-a881-*` unit ran at CPUWeight 200 and has ended; none is left. One was stopped by name, the first full `make` (`make-all-head`), so it could be restarted at the final head; it was never killed by pattern.
- Review clone: `$VALIDATION_STORAGE/gptp116-a881`, on branch `116-announce-ctx-release`, clean (`git status --ignored` is empty).

REVIEW READY e568493
