[R974] NEGATIVE - exact head 1071df8f9b846e6dd30b068e5f3e3fc390a45177

# R974-6 independent review: kebag-logic/lwSRP#24 / PR #23

- Exact head `1071df8f9b846e6dd30b068e5f3e3fc390a45177`, tree `8bdc120142921cb7c5d78550c32606426597a2b2`.
- Source base `e27b34c9231abaa862bdb73f807238b330aa4c51`. The previously reviewed head is `9f5412933d315c8a287ab0c88acf50c81052c85d` (R974-5).
- Delta since R974-5: `c1c4038`, `581ddb9` and `1071df8`. They touch `doc/fuzzing.md`, `fuzz/import_pcap.py` and `fuzz/run_job.sh` (+45/-45).
- No file under `src/` or `tests/` changes in the PR. It has no submodule gitlinks.

## Verdict

NEGATIVE. There are two open MINOR findings, both new at this round.

- The delta restates the stop behaviour as "the whole contract" (`doc/fuzzing.md:121-138`). Two of its absolute clauses are false at this head.
  - **C1**: "a job ended at any moment, by any means ... FUZZ_WORK stays usable". A documented SIGTERM during a job's first configure leaves that option set's build permanently failing with exit 3 (F1).
  - **C7**: "the job log still records the interruption". A stop under `timeout` during setup leaves no log record (F2).
- Every R974-5 finding (F1 to F4, RS1 and RS2) is resolved at this head.
- The harness code, the driver and the importer logic are unchanged by the delta. They keep their R974-5 verdicts, and my smoke run and the author's campaign at this head support those verdicts.

## Scope reconstructed from the issue

The issue body is the frozen acceptance. It has no comments.

- Fuzz the MRPDU parser and the MSRP, MVRP and MMRP receive paths (IEEE 802.1Q-2018 clauses 10.8, 11.2 and 35.2).
- Run them under AddressSanitizer and UndefinedBehaviorSanitizer, in both option sets.
- Keep the harnesses out of the library build.
- Document how to build, run and reproduce.
- Give one restartable, time-bounded job per harness, so idle cores can run them.

The PR covers this:

- 4 harnesses, in 3 option sets (default, milan-scale, and the added end-station set).
- A separate `fuzz/CMakeLists.txt`.
- `doc/fuzzing.md`.
- `fuzz/run_job.sh` and the 12-line `fuzz/fuzz-jobs.txt`.

The word "restartable" in the acceptance is what F1 tests.

## Findings

### F1 MINOR: a stop during a job's first configure leaves FUZZ_WORK unusable for that option set

- **Lenses:** Conformance, RTL (implementation), Robustness, Tests, Docs.
- **Location:**
  - `fuzz/run_job.sh:92-94`: configure runs only when `$build/CMakeCache.txt` is absent. This line predates the delta.
  - `doc/fuzzing.md:123` (C1, added by the delta): "a job ended at any moment, by any means, loses only its own time, and FUZZ_WORK stays usable by later and concurrent jobs".
  - `fuzz/run_job.sh:21-22`: "a job that stops early loses only its own time".
- **Authority/evidence:**
  - Issue acceptance: "one restartable, time-bounded job per harness".
  - CMake saves `CMakeCache.txt` at the end of its configure step, before it writes the build system.
  - `receipts/term_generate.txt` (`probes/term_generate.sh`):
    - A SIGTERM sent to the job script, the documented stop (C4), the moment the first configure saved the cache, gives exit 5 and no `Makefile`.
    - The restart on the same FUZZ_WORK gives `make: *** No rule to make target 'Makefile'. Stop.` and `setup failed ... status 2`, exit 3.
    - This reproduced on the first attempt.
  - `receipts/kill_generate.txt` (`probes/kill_generate.sh`): the same state from a SIGKILL. Removing the `Makefile` from a complete build gives exit 3 on every restart, so the build never recovers by itself.
  - `receipts/generate_window.txt`: the window is about 6 ms of a 259 ms configure on an idle host. It is wider on a loaded host, the setting the issue targets.
- **Impact:**
  - The window is narrow, but the result is permanent. Every later job of that option set, on every harness, exits 3 ("a setup failure").
  - No message tells the operator to delete `FUZZ_WORK/build-SET`.
  - The doc presents C1 as unconditional.
- **Required outcome:** do one of these.
  - (a) Make configure restartable. For example, run the configure command whenever a stamp that the script writes only after configure succeeds is absent. A stamp works with any generator, which a test for `Makefile` would not.
  - (b) Narrow C1 and `run_job.sh:21-22` to exclude a stop during the first configure, and name the recovery: delete that build directory.
- **Verification:**
  - With (a), `probes/term_generate.sh CHECKOUT SCRATCH 8` and `probes/kill_generate.sh CHECKOUT SCRATCH` give restart exit 0.
  - With (b), the text names the exit-3 state and its recovery, and matches those receipts.

### F2 MINOR: under `timeout`, a stop during setup leaves no record in the job log

- **Lenses:** Robustness, Tests, Docs.
- **Location:**
  - `doc/fuzzing.md:135` (C7): "the command exits with timeout's own status 124, and the job log still records the interruption".
  - `fuzz/run_job.sh:147-148,155-156`: the setup-time stop message goes to standard error only. The log header is written after setup.
- **Authority/evidence:**
  - `receipts/timeout_setup.txt` (`probes/timeout_setup.sh`): the build lock is held from outside, so the job is still in setup when `timeout 3` fires. The command exits 124, standard error says "stopped by a signal during setup", and `logs/default-mrpdu-21.log` does not exist.
  - `receipts/timeout_log.txt` case B: a timeout during fuzzing does put libFuzzer's "interrupted" line in the log, as C7 says.
  - The author's `lwsrp-stop-probes.txt` has no timeout case.
- **Impact:**
  - Under `timeout`, the exit status is always 124, so the log is the operator's only record of how the job ended.
  - A job queued behind the build lock, the usual case with many concurrent jobs, leaves nothing to find. C7 says the opposite.
  - This is a wrong behavioural claim, not wording, so it is MINOR.
- **Required outcome:** do one of these.
  - (a) Append a stop line to `FUZZ_WORK/logs/BUILD-HARNESS-SEED.log` for a stop during setup too. The log path is known at `run_job.sh:76`.
  - (b) Narrow C7: the log records the interruption only once libFuzzer has started; a stop during setup is reported on standard error only.
- **Verification:** `probes/timeout_setup.sh CHECKOUT WORK SCRATCH`. With (a), the log exists and records the stop. With (b), the doc matches the receipt.

### RESIDUE (wording only; does not affect the verdict)

- **RS1** `doc/fuzzing.md:126`: "Otherwise it is 5 for a stop, and 3." does not say when 3 applies. Exact fix: "Otherwise it is 5 for a stop, and 3 for anything else."
- **RS2** `fuzz/run_job.sh:35` and `:103`: these two new comment lines run past the 79-column wrap of the comments around them. The `:35` line also leaves out the status-72 case of C3. Exact fix:
  - `:35`: "#   5  a stop (doc/fuzzing.md, Stops), with no input from this run".
  - `:103-109`: rewrap the paragraph as: "# Stops (doc/fuzzing.md, Stops). Each step runs as a background child, so / # that the trap can signal it and the script can wait for its status. The / # setup step (the lock wait, the build, the seeding) starts under job control / # (set -m) in a process group of its own, so one kill ends all of its / # processes. libFuzzer stays in this script's process group, so a signal sent / # to the group reaches it directly. The trap records the stop and sends the / # step SIGTERM; `|| :` keeps the trap from failing under set -e once the step / # has exited."
- **RS3** `fuzz/run_job.sh:141`: "# Job control (set -m) starts the setup step in a process group of its own." repeats `:105-106` six lines below them. Exact fix: delete the `:141` comment line.

### Suggestions (do not affect the verdict)

- **S1 (carried, R974-5 S1)** `fuzz/import_pcap.py:273`: the line "N distinct MRPDUs written" counts distinct cut records, as the delta's new docstring (`:98-100`) now says. Consider "N distinct MRPDU records written".
- **S2 (new)** `fuzz/run_job.sh:112,145-146,164-165`: `target` keeps the previous step's PID or process group after that step has been reaped. A stop that lands between a step's end and the next `track_step` signals a reaped ID. The kernel may reuse that ID, although this is very unlikely. Consider clearing `target=` after each `wait_for_child`.
  - `receipts/rewait.txt` confirms that the loop's second `wait` returns the saved status. So the exit status is not affected (C2 holds).
- **S3 (new, code before the delta)** `fuzz/run_job.sh:143`: the `set -e;` in `(set -e; prepare)` has no effect, because the subshell already inherits errexit from `:36`. Test: `bash -euc '(false; echo survived) & wait $!'` exits 1 without printing. Drop it, or say why it is kept.
- **S4 (carried, R974-5 S3)** `doc/fuzzing.md:158`: "Decode the records" still has no decoder or recipe.
- **S5 (carried, R974-5 S4)** `fuzz/run_job.sh:88-89`: "Every build writes the same seeds" is true at this head. `receipts/seeds-compare.txt` shows that the three option sets' `make_seeds` write 23 identical files. The comment still does not say why the seed PDUs do not depend on the options.
- **S6 (carried, R974-5 S6)** `fuzz/run_job.sh:174`: the test for 72 relies on libFuzzer's default `-interrupt_exitcode`. Consider passing `-interrupt_exitcode=72` at `:162`.
- **S7 (evidence)** `author-r6/receipts/lwSRP/gates.txt` lists `rc=` lines only. It records neither the head nor the commands. The campaign's `heads.txt` names `1071df8`, but the gate file does not. Consider recording the head and command lines.

## Prior public findings, resolved or retained at this head

I read these only after my own pass over the diff and after my probes.

| ID | Status at 1071df8 | Evidence at cause |
| --- | --- | --- |
| R974-5 F1, a stop sent to the setup step exits 3 | RESOLVED (option b) | C6 (`doc/fuzzing.md:133`) now leaves "a signal sent only to a child process of the job" unspecified. The exit-5 row (`:119`) and the header (`run_job.sh:35`) no longer name "the step running now". The author's `lwsrp-stop-probes.txt` case 8 gives exit 3 for TERM and INT to the setup step's group, which matches C6. |
| R974-5 F2, a group SIGINT during setup is lost for a SIGINT-ignored job | RESOLVED (option b) | C5 (`doc/fuzzing.md:131-132`) says such a job "may not see it: use SIGTERM". The author's stop probe records "the stop was lost", then TERM gives 5 with nothing left alive. The header defers to the Stops section. |
| R974-5 F3, the checkout guard refuses symlinked paths | RESOLVED by removal | `c1c4038` removes the guard. C8 (`:136-137`) states the one-FUZZ_WORK-per-checkout rule as an unchecked instruction. The exit-3 row no longer claims the check. `lwsrp-checkout-guard-probe.txt` cases 1 to 4 give exit 0, as C8 says. `grep` finds no remaining mention of the guard. |
| R974-5 F4, the PR body gives the previous head's campaign | RESOLVED | The PR body says "Campaign at 1071df8 ... 812.6 million executions. Every job exited 0". `receipts/evidence-verification.txt`: the 12 lwSRP rows sum to 812,581,228, 36 of 36 lwSRP jobs are rc=0, `heads.txt` names 1071df8, and `artifacts.txt` reports none. The campaign started at 08:07:52+01:00, after the head's commit time of 07:59:17+01:00. |
| R974-5 RS1, ragged importer docstring | RESOLVED | `import_pcap.py:15-20` is rewrapped with the exact text. |
| R974-5 RS2, "distinct seeds" | RESOLVED | `import_pcap.py:98-100` uses the exact fix. |
| R974-5 S1, S3, S4, S6 | Not adopted | Carried as S1, S4, S5 and S6. |
| R974-5 S2, probe the setup-step and SIGINT-ignored setup cases | ADOPTED | Both cases are in `author-r6/receipts/lwSRP/lwsrp-stop-probes.txt`. |
| R974-5 S5, evidence path pointers | Not re-checked | Evidence only. |
| R974-1 to R974-4 findings | Remain RESOLVED | The delta changes the stop logic of `run_job.sh` only in comments and messages. The trap, `wait_for_child`, `track_step` and the classification code are byte-identical apart from the `stopped_exit` text. The author's planted-crash receipt at this head still gives 1, with run-named inputs, and 0 beside them. My `receipts/smoke12.txt` gives 0 for all 12 configurations. |

## Lens results (delta-focused, with artifact-specific evidence)

- **Conformance: UNCLEAN (F1).**
  - The acceptance items are met:
    - the 4 harnesses build and run in the default and milan-scale sets, and in the added end-station set (`receipts/build-*.rc`, `receipts/smoke12.txt`);
    - ASan and UBSan are on, with `-fno-sanitize-recover=all` (`fuzz/CMakeLists.txt:39-41`);
    - the build is separate (`fuzz/CMakeLists.txt:5-6`);
    - the guide is complete;
    - there is one 20-minute line per harness and option set.
  - "Restartable" fails in the F1 window.
- **RTL (implementation): UNCLEAN (F1).**
  - The delta's code changes are correct: the removed guard and the reworded `stopped_exit` calls.
  - The second `wait` after a late trap returns the saved status (`receipts/rewait.txt`), so the C2 order holds.
  - The configure gate at `:92` does not survive an interrupted generate.
- **Robustness: UNCLEAN (F1, F2).**
  - C4 holds: after a SIGTERM during compilation, the setup step's process group has 0 members at the instant the script exits, in 3 of 3 tries (`receipts/outlive.txt`).
  - C1 and C7 are falsified, as above.
- **Tests: UNCLEAN (F1, F2).**
  - The author's stop probes cover C3 to C6, but not a stop during the first configure or a setup-time timeout.
  - The importer self-test passes at this head (`receipts/smoke12.txt`).
  - The importer mutants (6 of 6 killed) and the planted-crash receipt are at this head.
- **Docs: UNCLEAN (F1, F2; RS1 to RS3 are wording only).**
  - The sentence and reference checks, the reference self-test and the local link check all give rc=0 (`receipts/doc-checks.txt`).
  - The source comments in the delta carry no lane labels, round IDs or reviewer IDs.
  - C1 and C7 are false as written.

## Reviewer-owned ledger

| Lens | CLEAN/UNCLEAN | Examined artifacts | Covering round | Exact head |
| --- | --- | --- | --- | --- |
| Conformance | UNCLEAN (F1) | Issue #24 body (no comments); PR body; `fuzz/CMakeLists.txt`; `fuzz/fuzz-jobs.txt`; `doc/fuzzing.md`; `CHANGELOG.md`; `doc/tester.md`; the three builds | R974-6 | 1071df8f9b846e6dd30b068e5f3e3fc390a45177 |
| RTL (implementation) | UNCLEAN (F1) | `fuzz/run_job.sh` (whole), `fuzz/import_pcap.py` (whole), the delta diff; harnesses, driver, record, alloc and seed sources (read, unchanged by the delta) | R974-6 (delta); R974-5 for the unchanged C sources | 1071df8f9b846e6dd30b068e5f3e3fc390a45177 |
| Robustness | UNCLEAN (F1, F2) | `probes/term_generate.sh`, `kill_generate.sh`, `generate_window.sh`, `timeout_setup.sh`, `timeout_log.sh`, `outlive.sh`, `rewait.sh`; author stop probes | R974-6 | 1071df8f9b846e6dd30b068e5f3e3fc390a45177 |
| Tests | UNCLEAN (F1, F2) | `probes/smoke12.sh` (12 jobs of 30 s, plus the importer self-test); `seeds-compare.txt`; author gates, campaign, planted-crash, importer-mutant and stop receipts | R974-6 | 1071df8f9b846e6dd30b068e5f3e3fc390a45177 |
| Docs | UNCLEAN (F1, F2) | `doc/fuzzing.md` (whole); `run_job.sh` and `import_pcap.py` headers and comments; `doc/tools` checks | R974-6 | 1071df8f9b846e6dd30b068e5f3e3fc390a45177 |

## Evidence I executed

These ran on the exact head in this clone, with FUZZ_WORK under the packet's scratch directory. A copy extracted with `git archive` was used for the one probe that touches source mtimes.

- **Toolchain:** host clang 23.1.5 with its libFuzzer runtime, cmake 4.5.1, bash 5.3.20.
  - The pinned Verilator was not needed: this artifact contains no RTL.
- **`probes/build_all.sh`:** all three option sets configure and build, rc=0 (`receipts/build-*.rc`).
- **`receipts/seeds-compare.txt`:** the three sets' `make_seeds` write identical seed trees of 23 files.
- **`probes/smoke12.sh`:**
  - 12 concurrent 30 s jobs through `run_job.sh` on one FUZZ_WORK, all rc=0, with 0.55 to 2.5 million runs each and no artifact.
  - `import_pcap.py --self-test`, rc=0.
- **Stop and timeout probes:** listed under F1, F2 and the Robustness lens.
- **`probes/verify_evidence.py`:** the 12 downloaded `author-r6` receipts match `published_sha256` in the evidence `MANIFEST.json` at `2f89857`.
  - This is a hash-manifest check. I found no cryptographic signature to verify.
- **`receipts/clone-integrity.txt`:** after the probes, HEAD, the index tree and the worktree all equal the exact head. Status is empty, including untracked and ignored files. The 87 files are mode 100644 and 3 are mode 100755. There are no gitlinks.

## Real limits

- This is not a manager source bank, and no manager bank ran at this head.
- The source-head execution evidence is the author's published receipts, plus my focused probes.
- The current-dev merge candidate (base `e27b34c`, live dev `c4c59cf`) is not validated here.
- My fuzz smoke run is 30 s per configuration. It is not a campaign, and the author's campaign is 10 minutes × 3 workers per configuration.
- I did not run the unit and behave gates. I rely on `author-r6/receipts/lwSRP/gates.txt`. That file does not name the head (S7), and no file under `src/` or `tests/` changes.
- No hosted CI or act contexts were inspected for this head.
- Physical calibration NOT RUN. Fuzzing is not hardware proof.

## Pending manager duties

- Build and validate the current-dev merge candidate (builder and native banks), and link its receipts on the PR.
- Own hosted and act acceptance.
- Carry RS1 to RS3 to the residue checklist.
- Merge needs two independent positive reviews. This review is negative because of F1 and F2.

R974-6 FINISHED
