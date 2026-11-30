[R974] POSITIVE - exact head 337a9ee4a7c9ae64086b2b9fa5d6d540e86b3774

# R974-7 independent review: kebag-logic/lwSRP#24 / PR #23

- Exact head `337a9ee4a7c9ae64086b2b9fa5d6d540e86b3774`, tree `b7ecd7ea21bef1e967377d351c6ca2162d644455`.
- Base `e27b34c9231abaa862bdb73f807238b330aa4c51`. This review covers the delta since the previously reviewed head, `1071df8f9b846e6dd30b068e5f3e3fc390a45177` (R974-6). That delta is `8765d7a`, `ba1df5b` and `337a9ee`.
- Public review start: https://github.com/kebag-logic/lwSRP/pull/23#issuecomment-7272511850.

## Verdict

POSITIVE. No BLOCKER, MAJOR or MINOR finding is open at this head.

- Both R974-6 MINOR findings are resolved at their cause.
- R974-6 F1, the stop during the first configure, is fixed in code. I checked the fix with a discriminating probe against the previous head.
- R974-6 F2, the C7 log claim, is fixed by narrowing the contract text. My probe matches the new text.
- All three R974-6 RESIDUE items use the exact fix that was given.
- Three new RESIDUE items and five suggestions follow. None affects the verdict.

## Scope reconstructed from the issue

Issue #24 has no comments, so its body is the frozen acceptance. It asks for five things:

1. Fuzz the MRPDU parser and the MSRP, MVRP and MMRP receive paths, for IEEE 802.1Q-2018 clauses 10.8, 11.2 and 35.2.
2. Run them under AddressSanitizer and UndefinedBehaviorSanitizer, in both option sets.
3. Keep the harnesses out of the library build.
4. Document how to build, run and reproduce.
5. Give one restartable, time-bounded job per harness, so that idle cores can run them.

The PR adds three things on top of that:

- an end-station option set, which follows from the receive-path switches of PR #22;
- a capture importer;
- a stop contract (`doc/fuzzing.md`, Stops).

The delta at this head changes only `fuzz/run_job.sh` and `doc/fuzzing.md`. It touches item 5 (restartable), the stop contract and the documentation.

- `git diff 1071df8..337a9ee` covers 2 files, +26/-16.
- In `fuzz/run_job.sh`, only three non-comment lines change, all in `prepare()`: `:93` and `:95`. See `receipts/run_job-delta.diff`.
- The harness sources, the build definition, the job list, the importer and the seed generator are byte-identical to the reviewed head. Nothing under `src/` or `tests/` changes, and nor does the root build.

## Findings

No BLOCKER, MAJOR or MINOR finding.

### RESIDUE (wording only; does not affect the verdict)

**RS1. Two placeholder names for one option set.**
- Lenses: Docs.
- Location: `doc/fuzzing.md:141` (new in the delta) says "Delete the job's FUZZ_WORK/build-SET (SET is its option set)".
- Authority: the script header calls the same placeholder BUILD, at `fuzz/run_job.sh:7`, `:11`, `:17` and `:24-25` ("FUZZ_WORK/build-BUILD").
- Impact: the reader has to map SET to BUILD. Nothing else changes.
- Exact fix: "Delete the job's FUZZ_WORK/build-BUILD (BUILD is its option set), and the next job rebuilds it."
- Verification: `grep -n 'build-SET' doc/fuzzing.md` prints nothing.

**RS2. The script header's restart claim is broader than the narrowed C1.**
- Lenses: Docs.
- Location: `fuzz/run_job.sh:21-22` says "a job that stops early loses only its own time". This line predates the delta, but the delta narrowed what it depends on.
- Authority:
  - The delta narrows C1 (`doc/fuzzing.md:125`) to a job "stopped as C4 and C5 describe".
  - It adds C6 (`:138-141`): a SIGKILL that reaches the build can leave later jobs exiting 3.
  - `receipts/kill-during-link-head.txt` confirms that C6 case.
- Why this is RESIDUE: "stop" is the term that C3 defines, so the header is true for stops. Only its scope reference is missing.
- Exact fix: "... any number of jobs may run at once, and a job stopped as doc/fuzzing.md (Stops) describes loses only its own time."
- Verification: the header names Stops where it makes this claim.

**RS3. The new heading takes in an unrelated sentence.**
- Lenses: Docs.
- Location: `doc/fuzzing.md:147`, "A slow-unit input is information, not a finding, and does not change the exit status."
- Cause: the delta's `### Stops` heading (`:121`) now puts this exit-status sentence in the Stops section.
- Exact fix: move `:147` to just after the exit table, before `### Stops` at `:121`.
- Verification: the Stops section holds only C1 to C8.

### Suggestions (do not affect the verdict)

- **S1 (new).** `fuzz/run_job.sh:88` says "CMake writes its cache first: only .configured marks a finished configure."
  - The comment is accurate. My A probes saw the cache with no `Makefile` 8 times out of 8.
  - But "first" leaves the reader to supply "before the build files".
  - Consider: "CMake writes CMakeCache.txt before the build files, so only .configured, touched after cmake succeeds, marks a finished configure."
- **S2 (new).** `doc/fuzzing.md:141`: deleting `FUZZ_WORK/build-BUILD` while another job of that option set is in setup makes that job fail. Consider adding "with no job of that option set running".
- **S3 (evidence).** `author-r7/receipts/evidence.sh` is not reproducible from public artifacts.
  - It reads `$MANAGEMENT` and `$REVIEWS` paths.
  - Its case A calls `term_gen.sh`, which is not published.
  - My `probes/stop_probes.sh` is a portable replacement for cases A, C and K.
- **S4 (carried, not adopted).** These earlier suggestions are still open at this head:
  - R974-6 S1: `fuzz/import_pcap.py:273` still prints "distinct MRPDUs written".
  - R974-6 S2: `target=` is not cleared after each wait.
  - R974-6 S3: the `set -e;` in `(set -e; prepare)` at `run_job.sh:145` has no effect.
  - R974-6 S4: "Decode the records" has no recipe.
  - R974-6 S5: no reason is given why the seeds do not depend on the option set.
  - R974-6 S6: `-interrupt_exitcode=72` is implicit.
- **S5 (adopted).** R974-6 S7, record heads in the gate receipts, is adopted for this round. `evidence-lw.txt` names `ba1df5b` and `337a9ee`.

## Prior public findings, resolved or retained at this head

I read these only after my own pass over the diff and after my probes.

| ID | Status at 337a9ee | Evidence at cause |
| --- | --- | --- |
| R974-6 F1, a stop during the first configure leaves FUZZ_WORK unusable | RESOLVED (option a) | `run_job.sh:93-95` configures until `.configured` exists, and touches it only after `cmake` succeeds. See (1) below. |
| R974-6 F2, C7 claims a log record for a setup stop | RESOLVED (option b) | C7 (`doc/fuzzing.md:142-143`) now says a setup stop is "reported on standard error only". See (2) below. |
| R974-6 RS1, "and 3." | RESOLVED | `:129` reads "and 3 for anything else". |
| R974-6 RS2, header line and Stops comment | RESOLVED | `run_job.sh:35` and `:105-112` use the exact text and wrap that RS2 gave. |
| R974-6 RS3, repeated set -m comment | RESOLVED | The line is deleted, and `:144` is now bare `set -m`. |
| R974-6 S1 to S6 | Not adopted | Carried as S4. |
| R974-6 S7 | ADOPTED | Round-7 receipts name their heads. |
| R974-5 F1 to F4, R974-1 to R974-4 findings | Remain RESOLVED | See (3) below. |

1. **F1 evidence.**
   - In `receipts/stop-probes-head.txt` A1 to A4, a SIGTERM the moment the cache appears gives exit 5, with no `Makefile` and no stamp. The restart then exits 0.
   - The same probe at `1071df8` (`receipts/stop-probes-prev.txt`) restarts with exit 3 every time. So the probe discriminates.
   - Case M: a build directory configured by hand, with no stamp, still gives 0 and gains the stamp.
   - The author's receipt shows 8 of 8 tries giving 5 and then 0, plus a SIGKILL case B with restart 0.
2. **F2 evidence.** In `receipts/stop-probes-head.txt`:
   - T1: exit 124, the setup message on standard error, 0 log files.
   - T2: exit 124, and the log has one "run interrupted" line.
3. **Earlier findings.** The delta does not touch the trap, `wait_for_child`, `track_step`, `stopped_exit`, the classification or the libFuzzer command. Its only non-comment lines are the three in `prepare()` (`receipts/run_job-delta.diff`).

## Lens results (delta-focused, with artifact-specific evidence)

### Conformance: CLEAN

- The issue's five acceptance items stay met. The delta strengthens item 5: a job stopped during its first configure no longer leaves its option set unusable.
- Restartable: `receipts/stop-probes-head.txt` A1 to A4 restart with exit 0, where the previous head gave 3.
- Time-bounded: `fuzz-jobs.txt` is unchanged.
- No other acceptance item depends on the changed lines.
- The PR body's campaign claim matches the published `author-r6/receipts/campaign/totals.txt`.
  - The claim: 1071df8, 812.6 million executions, every job 0.
  - The receipt: the 12 lwSRP rows sum to 812,581,228, every row is `{'rc=0': 3}`, and `heads.txt` names 1071df8.
  - Its "no new campaign" statement is justified at this head, because no harness, library or build input changed.

### RTL (implementation): CLEAN

- `prepare()` at `run_job.sh:91-103` is correct under the lock:
  - The stamp is written only after a successful configure.
  - A failed or interrupted configure (SIGTERM to the group, or a failed generate) leaves no stamp, so the next job reconfigures.
  - Concurrent jobs of one option set are serialised by `flock 9`.
- Migration is safe. A FUZZ_WORK built by an earlier version, or by the Build and seed commands, has no stamp. It is reconfigured with the same explicit options (case M).
- The comment at `:88` states the reason. See S1 for clearer wording.

### Robustness: CLEAN

I probed the new C6 limit as a falsification attempt.

- `receipts/kill-during-link-head.txt`, 4 of 4 tries:
  - SIGKILL to the job's whole session (script, make and the linker) during the link of `fuzz_mrpdu` leaves a 0-octet, non-executable `fuzz_mrpdu`.
  - The restart exits 3, with no libFuzzer status line in its log.
  - After deleting `build-default`, the next job exits 0. This is what C6 says.
- K in `receipts/stop-probes-head.txt`: `make_seeds` cut to 4096 octets gives 3. Deleting the build directory gives 0.
- C1 holds for every stop that C4 and C5 describe (A, T1 and T2). The remaining exception is SIGKILL or host failure, which C6 names.

### Tests: CLEAN

The delta has no in-tree test change, and none is expected: the job script has no in-tree test harness, as before. Its behaviour is shown by executed probes:

- the author's round-7 receipts (`evidence-lw.txt` at `ba1df5b`; `ba1df5b..337a9ee` changes `doc/fuzzing.md` only);
- my own discriminating probe, which gives 0 at this head and 3 at the previous head, 4 of 4 tries each;
- a link-kill probe of the new C6 text.

The author's 12-job smoke at `ba1df5b` gives all 0.

### Docs: CLEAN

- At this head, `check_sentences.py`, `check_references.py` (and `--self-test`) and `check_links.py` all give rc 0 (`receipts/doc-tools-head.txt`). That covers the new `#stops` anchor and the 25-word limit.
- The new C1, C3, C6 and C7 text matches the probed behaviour.
- Three wording residues remain: RS1 to RS3.
- No new source comment in the delta carries a lane label, round, reviewer ID or comment ID. A `grep` for these over `fuzz/` and `doc/fuzzing.md` finds none.
- Script headers are present and the delta's comments state reasons.

## Reviewer-owned ledger

| lens | CLEAN/UNCLEAN | examined artifacts | covering round | exact head |
| --- | --- | --- | --- | --- |
| Conformance | CLEAN | issue #24 body, PR body, `fuzz/run_job.sh`, `fuzz/fuzz-jobs.txt`, `fuzz/CMakeLists.txt`, campaign totals, status and heads receipts | R974-7 (delta), R974-1 to R974-6 (unchanged code) | 337a9ee4a7c9ae64086b2b9fa5d6d540e86b3774 |
| RTL | CLEAN | `fuzz/run_job.sh:88-103`, `receipts/run_job-delta.diff`; harness C sources unchanged since R974-6 | R974-7 (delta), R974-6 (rest) | 337a9ee4a7c9ae64086b2b9fa5d6d540e86b3774 |
| Robustness | CLEAN | `receipts/stop-probes-head.txt`, `stop-probes-prev.txt`, `kill-during-link-head.txt`, author `evidence-lw.txt` | R974-7 | 337a9ee4a7c9ae64086b2b9fa5d6d540e86b3774 |
| Tests | CLEAN | author round-7 receipts, own probes A, M, K, T1, T2 and L, discriminating against 1071df8 | R974-7 | 337a9ee4a7c9ae64086b2b9fa5d6d540e86b3774 |
| Docs | CLEAN (RS1 to RS3 open as RESIDUE) | `doc/fuzzing.md:112-147`, `fuzz/run_job.sh:1-35,88-112`, `receipts/doc-tools-head.txt` | R974-7 | 337a9ee4a7c9ae64086b2b9fa5d6d540e86b3774 |

## Evidence I executed

All probes ran on disposable clones outside the review clone, with at most 14 concurrent jobs. The scripts are in `probes/` and the raw output is in `receipts/`.

- `probes/stop_probes.sh CHECKOUT WORK LABEL`, at this head and at `1071df8`:
  - A1 to A4: a SIGTERM at the first configure's cache, then a restart.
  - M: a build directory configured by hand.
  - K: an unfinished `make_seeds`, then the build directory deleted.
  - T1 and T2: `timeout` during setup and while libFuzzer runs.
- `probes/kill_during_link.sh CHECKOUT WORK 4`: SIGKILL to the job's session during the link, a restart, then the C6 recovery.
- The documentation tools at this head (`receipts/doc-tools-head.txt`).
- Published evidence:
  - The eight downloaded files match `MANIFEST.json`'s published SHA-256 (`receipts/evidence-verification.txt`).
  - The campaign rows sum to 812,581,228.
- The review clone is at the exact head with tree `b7ecd7ea`. The index matches HEAD, the worktree matches the index, 0 blobs differ on rehash, and there are no gitlinks (`receipts/clone-integrity.txt`). I made no probe edit in it.

## Real limits

- The evidence commit `0956c86` is unsigned. Its integrity rests on `MANIFEST.json` hashes, published in the same commit.
- I ran no new fuzz campaign. The campaign is at `1071df8`, and nothing it depends on changed.
- No hosted check run or status context exists at `337a9ee`: the combined status is pending with zero contexts. So no hosted job was executed or skipped at this head.
- The author's case A probe script is not published (S3). My A probe covers the same claim.
- There is no manager source bank at this head, and I claim none. Physical calibration was NOT RUN. No hardware is involved.

## Pending manager duties

- Validate the current-dev merge candidate at the merge turn with the builder and native banks, and link the receipts. The source base is `e27b34c9`; live dev is `c4c59cfd`.
- Hosted and act acceptance at the candidate.
- Carry RS1 to RS3 to the residue checklist.
- Merge still requires the second independent positive review and the full completion bar.

R974-7 FINISHED
