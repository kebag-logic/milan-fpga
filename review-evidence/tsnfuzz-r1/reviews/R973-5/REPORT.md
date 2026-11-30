[R973] NEGATIVE - exact head fabf364d9c40d2cc6de1bd5ea1f1b1c76416e730

# Independent review R973-5: tsn-c-stack PR #45 / issue #46

- **Head:** `fabf364d9c40d2cc6de1bd5ea1f1b1c76416e730`, tree `e8fa8364fe31724a87d1ef6d54b4e5363357370d`, in a detached clone. The clone was verified at the end (`receipts/clone-integrity.txt`).
- **Source base:** `bf02d81721f3e497fd8583f142d071e0b301a8cf`.
- **Previously reviewed head:** `a1c444117e65cff87e92cc2e558389f20a504698` (R973-4).
- **Delta judged:** `a1c4441..fabf364`, 5 commits, 4 files: `fuzz/run_job.sh` (+60 -26), `fuzz/import_pcap.py` (+21 -11), `fuzz/make_seeds.c` (+2 -1) and `docs/FUZZING.md` (+5 -5). No file under `src/`, `include/` or `tests/` changes, and no harness or fake-port source changes.

## Verdict

**NEGATIVE.** Four MINOR findings are open (F1 to F4).

The delta fixes what R973-4 asked for:
- A repeated stop no longer exits 1.
- A stop sent to the script or its process group during setup exits 5, and no setup process is left behind.
- The importer finds repeats after the cut and reports each cut once, naming the file.
- `make_seeds` names the exact path it refused.

The new stop handling and the new checkout guard, however, claim more than they do:
- **F1:** a stop sent to the setup step itself exits 3, not 5. A stop in the job's first few milliseconds exits 143. With SIGINT ignored, a group SIGINT during setup is lost, and the job then fuzzes for its full time.
- **F2:** a stop that arrives just after libFuzzer has exited turns a documented exit 3 into 5. This happened in 10 of 10 trials, with a message saying the stop came "while libFuzzer ran".
- **F3:** a checkout reached through a symlink is refused as "another checkout" after the documented manual build.
- **F4:** in the importer's loop, `frame` changes meaning partway through (the owner's 2026-11-29 readability rule).

There are also two RESIDUE items and four suggestions.

## Scope (from the issue's frozen acceptance)

Issue #46, from its body (the issue has no comments):
> Fuzz every network receive path (ADP, ACMP, MAAP) under AddressSanitizer and UndefinedBehaviorSanitizer, with fake ports that check each sent frame and port call. Keep the harnesses out of the library build, document how to build, run and reproduce, and give one restartable, time-bounded job per harness so idle cores can run them.

This delta is about the last two clauses: the restartable, time-bounded job and its documentation, plus the seed tools. The job's exit-status contract (`docs/FUZZING.md` Run table) is what lets a queue of idle cores run, stop and restart jobs. So that contract is the acceptance surface this round judges.

Authorities used:
- `CONTRIBUTING.md`.
- `docs/FUZZING.md` and `docs/VERIFICATION.md`.
- The PR body.
- The owner's readability rule of 2026-11-29: code and scripts must be readable by a human reviewer without extra effort and fully documented.
- The owner's comment rule.

The repository has no `AGENTS.md`.

## Prior findings (R973-4 at a1c4441), resolved or retained at this head

These findings were read only after my own pass over the delta and my probes.

| Prior | State at fabf364 | Evidence |
|---|---|---|
| N1 a repeated stop exits 1 | **Resolved for exit 1. The late-stop clause is retained, narrowed, as F2.** | The trap's `kill` ends with `\|\| :` (`fuzz/run_job.sh:108`), and the trap is no longer reset. `scripts/probe_repeat_stop.sh` sends SIGTERM every 2 ms: exit 5 in 20 of 20 trials, with 0 artifacts (`receipts/probe-repeat-stop.txt`). N1 also required "keep a stop that arrives after libFuzzer has exited from changing the classification". That still fails for a no-artifact exit: see F2. |
| N2 a stop during setup exits 143 and leaves setup running | **Resolved for the cases it named.** F1 covers the cases the new wording adds. | SIGTERM or SIGINT to the script or its group during the lock wait gives 5, with 0 processes left (`receipts/probe-stops.txt` A1 to A4). Under `timeout 3`, the lock wait and the fuzzing phase both give 124, with 0 left (`receipts/probe-misc.txt`). `track_step` closes the launch window (`:123-129`). |
| RS1 FUZZING.md self-test line | **Resolved** | `docs/FUZZING.md:50` is the exact suggested text. |
| RS2 run_job.sh comma splice | **Resolved** | `fuzz/run_job.sh:29-31` is now two sentences. |
| S1 hosted fuzz smoke job | **Retained as a suggestion** (owner decision) | The hosted runs at this head are `quality` × 2 and `bare-metal` × 2 only (`receipts/hosted-check-runs.txt`). |
| S3 stray expiries | **Retained as a suggestion** | Unchanged. |
| S7 dedupe after the cut | **Adopted** | `fuzz/import_pcap.py:120-124`. Plant M2 (dedupe on the whole frame) is caught (`receipts/probe-importer.txt`). F4 covers the naming. |
| S9 refused-path message | **Adopted, verified** | `fuzz/make_seeds.c:56-57`. A 4093-octet output directory gives `path too long: OUTPUT_DIR/adp`, and a 4080-octet one gives `OUTPUT_DIR/adp/discover-all`. Both exit 1 (`receipts/probe-importer.txt`). |
| S10 cut report: no file, twice per ADP frame | **Adopted, verified** | `fuzz/import_pcap.py:125-127`. Two different 315-octet frames that share their first 255 octets, plus a repeat, give 1 seed and 1 report naming the file. Plants M1 (report before the repeat check), M3 (no report), M4 (no file name) and M5 (`>=`) are all caught. |

## Findings

### F1 - MINOR - Robustness, Docs, Tests, RTL (implementation and readability; there is no HDL) - the exit-5 contract covers stops the script does not handle

- **Where:**
  - `docs/FUZZING.md:83`: "A SIGTERM or SIGINT stopped the job without an input, at any point: during setup (the lock wait, the build, the seeding) or while libFuzzer ran. It may be sent to the job script, its process group or the step running … a SIGINT to the process group still stops libFuzzer."
  - `fuzz/run_job.sh:29-31`: "It may be sent to this script, its process group or the step running now, during setup or while libFuzzer runs."
  - `fuzz/run_job.sh:97-98`: "sent to this script, its process group or the step running now, ends the job with exit 5 at any point."
  - Code: the trap at `:108`, the setup step at `:138-146`.
- **Evidence:**
  - `scripts/probe_stops.sh` runs 19 cases (`receipts/probe-stops.txt`). Each job runs in its own session. In "default" jobs SIGINT has its default action, and in "ignore" jobs SIGINT is ignored.
  - `scripts/probe_misc.sh`, early section (`receipts/probe-early.txt`).

  | Case | Documented | Seen |
  |---|---|---|
  | A5: SIGTERM to the setup step (its subshell) in the lock wait | 5 | **3**, "setup failed: build or seeding of adp, status 143" |
  | A6: SIGTERM to the setup step's process group | 5 | **3**, same message |
  | A7: SIGINT to the setup step alone | 5 | ignored until the lock is free; then the job goes on to fuzz |
  | A9: job started with SIGINT ignored, SIGINT to its process group during setup | the row says a group SIGINT "still stops libFuzzer"; the setup phase is not covered | **lost**: the setup step is in its own group and the script ignores SIGINT, so the job goes on to fuzz for its full time |
  | SIGTERM 0 to 5 ms after start, before the trap at `:108` (argument checks, `realpath`, `mkdir`) | 5 "at any point" | **143**, in 20 of 20 trials; from 10 ms on, 5 |
  | A1 to A4, A8, A10, B1 to B9 (script, group and libFuzzer targets; the documented SIGINT-ignored cases) | as documented | as documented, with 0 processes left |

- **Cause:**
  - The setup step's own death by signal (rc 143 or 130) is classified by `:146` as a setup failure. Only the script's trap sets `stopped`.
  - The setup step runs in its own process group (`set -m`, `:138`). A group SIGINT that the script ignores therefore never reaches the step.
  - The trap is installed after the argument checks and `mkdir` at `:45-65`.
- **Impact:**
  - A queue that stops a job by signalling the step it sees running is told 3, "Read the job's standard error and log", instead of 5, "Restart the job". One example is `pkill cmake` or `pkill flock` during a long build.
  - On a queue started from a non-interactive shell, Ctrl-C to the foreground group during a job's setup is silently lost. That job then runs its full 20 minutes.
  - The 143 window is a few milliseconds, but the docs and comments say "at any point".
- **Required outcome:** make the code and the three texts agree. Either:
  - (a) Treat a setup step that died of SIGTERM or SIGINT as a stop (exit 5). Install the trap directly after `set -euo pipefail`. State that a job started with SIGINT ignored also ignores a group SIGINT during setup.
  - or (b) Narrow `docs/FUZZING.md:83`, `fuzz/run_job.sh:29-31` and `:97-98` to what the code does: a signal to the setup step alone fails setup with 3, a group SIGINT to a SIGINT-ignored job is lost during setup, and a stop before the trap exits 128 plus the signal.

  Either way, move the row's mechanism detail out of the table cell into a short paragraph below the table. The cell now holds six sentences.
- **Verification:**
  - `scripts/probe_stops.sh CHECKOUT FUZZ_WORK A5 A6 A7 A9`: each case gives the documented status.
  - The early section of `scripts/probe_misc.sh`: either 5 throughout, or the docs name 143.

### F2 - MINOR - Robustness, Docs, Tests, RTL - a stop after libFuzzer has ended changes exit 3 to 5

- **Where:**
  - `docs/FUZZING.md:83`: "a stop after libFuzzer has ended does not change the status".
  - `fuzz/run_job.sh:104-105`: "`|| :` keeps it from failing under set -e when the step has already exited, so a late stop cannot change the classification".
  - Code: `fuzz/run_job.sh:170`, `if ((rc == 72)) || $stopped; then stopped_exit "while libFuzzer ran; …"`.
- **Evidence:** `scripts/probe_late_stop.sh` (`receipts/probe-late-stop.txt`).
  - A stand-in libFuzzer exits 1 with no artifact, which is documented as exit 3.
  - The stand-in leaves a watcher that sends SIGTERM to the job script only after the stand-in has been reaped (`kill -0` fails only after the reap).
  - Result: exit **5 in 10 of 10 trials**. Each printed "stopped by a signal while libFuzzer ran", although libFuzzer had already ended.
- **Cause:** the trap sets `stopped=true` whenever the stop arrives. `:170` reads `stopped` after the wait, so a stop between the reap and `:170` reclassifies a no-artifact failure. Statuses 0, 1 and 4 are decided before `:170`, so they are unaffected.
- **Impact:**
  - A libFuzzer that failed without an input, which the docs file under 3 ("Read the job's standard error and log"), is reported as a stop ("Restart the job"), and the message misstates when the stop came.
  - The window is milliseconds, but it is exactly the case the docs and the comment rule out.
  - This is the clause of R973-4 N1 that is still open.
- **Required outcome:**
  - Snapshot the stop state when the libFuzzer wait ends, for example `stopped_running=$stopped` straight after `:161`, and test that snapshot at `:170`.
  - Or reword `docs/FUZZING.md:83` and `fuzz/run_job.sh:104-105` to say that a stop arriving before the job exits turns a no-artifact failure into 5.
- **Verification:** `scripts/probe_late_stop.sh CHECKOUT WORK` gives 3 in every trial, or the texts name 5.

### F3 - MINOR - Robustness, Docs, Tests, RTL - the new checkout guard refuses the same checkout when it is reached through a symlink

- **Where:**
  - `fuzz/run_job.sh:55`: `source_dir` is physical, from `pwd -P`.
  - `fuzz/run_job.sh:81-85`: it is compared verbatim with the cache's `CMAKE_HOME_DIRECTORY`.
  - `docs/FUZZING.md:32-37`: the documented manual build, `cmake -S fuzz -B "$FUZZ_WORK/build"` run from the repository root.
  - `docs/FUZZING.md:81`: the new exit-3 reason.
- **Evidence:** `scripts/probe_misc.sh`, symlink section (`receipts/probe-misc.txt`).
  - The documented manual commands were run from the checkout reached through a symlink. CMake 4.5.1 recorded the logical path: `CMAKE_HOME_DIRECTORY:INTERNAL=$PACKET/scratch/misc/checkout-link/fuzz`.
  - `fuzz/run_job.sh adp 24 2` then printed "… was configured from another checkout; use one FUZZ_WORK per checkout" and exited **3**.
  - The genuine other-checkout case is correctly refused with 3, and a build configured by `run_job.sh` itself passes.
- **Impact:**
  - The documented sequence (Build, then Run) fails for any checkout whose path contains a symlink, with a message that blames a checkout that does not exist.
  - A `FUZZ_WORK` built this way before this delta is now refused.
  - The script already promises symlink handling for its other path check (`:53-54`).
- **Required outcome:**
  - Resolve the cached path before comparing, for example `cached=$(sed -n 's/^CMAKE_HOME_DIRECTORY:INTERNAL=//p' …)` followed by `[[ $(cd "$cached" 2>/dev/null && pwd -P) == "$source_dir" ]]`.
  - Or document that the manual build must be run from the physical path.
  - Add a symlinked-checkout case to the guard's published check.
- **Verification:**
  - The symlink section of `scripts/probe_misc.sh` gives status 0.
  - The `other` section still gives 3.

### F4 - MINOR - Docs (readability), RTL - in `import_captures`, `frame` means two different things in five lines

- **Where:** `fuzz/import_pcap.py:117-129`.
  - `frame = untagged(raw)` is the untagged frame.
  - `whole = neutral_addresses(frame)` is the address-rewritten frame.
  - `frame = whole[:RECORD_MAX]` rebinds `frame` to the cut record, which is then used for routing, deduplication and `write_seed(…, payload)`.
- **Authority:** the owner's readability rule of 2026-11-29: naming that adds load for the reader is a real finding.
- **Impact:** a reader has to track which `frame` is meant: the untagged frame or the record that is deduplicated and written. The helper calls the same value `payload`, and the self-test calls it `record` (`:174`).
- **Required outcome:** name the cut value `record` (for example `record = neutral_addresses(frame)[:RECORD_MAX]`), and keep `frame` for the untagged frame.
- **Verification:**
  - Reading the code.
  - The self-test passes.
  - `scripts/probe_importer.sh` M1 to M6 are still caught once their source strings are updated to the new names.

### RS1 - RESIDUE - the PR body omits this head's campaign

The PR body lists campaigns at 98042bf, 98e0e61 and a1c4441 only. The author's receipt for this head (`author-r5/receipts/campaign-totals.txt`) shows 10 minutes per harness with three workers each. The tsn-c-stack executions total 182,338,201 (26,841,534 + 18,307,448 + 74,133,762 + 63,055,457), and all 12 jobs exited 0.

Exact fix: append "; at fabf364, 10 minutes per harness with three workers each, 182 million executions" before "Every job exited 0".

### RS2 - RESIDUE - the `fuzz/run_job.sh` header lags the docs on one FUZZ_WORK per checkout

`docs/FUZZING.md:32` and `:81` were updated, but the script header was not.

Exact fix:
- `fuzz/run_job.sh:10`: "FUZZ_WORK is a scratch directory outside the checkout, one per checkout."
- `fuzz/run_job.sh:27`: "3  setup failure (build, seeds, a FUZZ_WORK built from another checkout, or libFuzzer stopped with no artifact)".

### Suggestions (do not affect the verdict)

- **S1 (retained):** add a hosted smoke job that configures and builds `fuzz/`, runs `make_seeds` and replays the seeds with `-runs=0`.
- **S3 (retained):** add an operation that delivers an expiry with no timer armed.
- **S11:** reorder the stop message at `fuzz/run_job.sh:171` so that it reads "stopped by a signal while libFuzzer ran, with no artifact; see LOG". Today ", with no artifact" follows the log path.
- **S12:** once F2 is fixed, run the published signal check with a stand-in libFuzzer, as `scripts/probe_late_stop.sh` does. The no-artifact and late-stop paths can then be checked without timing luck.

## Lens ledger (reviewer-owned)

| Lens | State | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | CLEAN | <ul><li>The delta changes no harness, fake port or oracle source. `fuzz/make_seeds.c` changes only an error message.</li><li>The oracle values and clause citations reviewed at earlier heads therefore still apply.</li><li>The PR body's clause list matches `docs/FUZZING.md:12-15`.</li><li>Four concurrent cold-start 60 s jobs, one per harness, exit 0 with 0 artifacts, after 1.1 M to 1.8 M runs each (`receipts/smoke-concurrent.txt`).</li></ul> | R973-3 (oracles), R973-5 (delta) | fabf364 |
| RTL (implementation and readability; no HDL in this delta) | UNCLEAN (F1, F2, F3, F4) | <ul><li>`fuzz/run_job.sh` and `fuzz/import_pcap.py` read in full at the head; `fuzz/make_seeds.c:1-75`.</li><li>Headers and why-comments are present.</li><li>No lane, round, reviewer or comment-ID label in the delta (grep of the added lines).</li><li>Fresh build with `-Wall -Wextra -Werror`: rc=0, 0 warnings (`receipts/build.log`).</li><li>Licence and privacy gates pass, privacy over 90 commits (`receipts/light-gates.txt`).</li><li>The 5 commits have one-line subjects and no body.</li></ul> | R973-5 | fabf364 |
| Robustness | UNCLEAN (F1, F2, F3) | <ul><li>19-case stop matrix (`receipts/probe-stops.txt`).</li><li>Early-stop window (`receipts/probe-early.txt`).</li><li>`timeout` in the lock wait and in the fuzzing phase, other-checkout and symlinked-checkout guard cases, and classification with a stand-in libFuzzer: crash 1, timeout 4, no artifact 3, clean 0 (`receipts/probe-misc.txt`).</li><li>Late stop (`receipts/probe-late-stop.txt`) and 20 repeated-stop trials (`receipts/probe-repeat-stop.txt`).</li><li>`make_seeds` refusals at both path kinds.</li></ul> | R973-5 | fabf364 |
| Tests | UNCLEAN (F1, F2, F3) | <ul><li>The importer self-test passes (`receipts/import_selftest.log`), and six plants on the moved lines are all caught (`receipts/probe-importer.txt`).</li><li>The author's stop receipts (`author-r5/receipts/tsn-c-stack/tsn-stop.txt`, `tsn-repeat.txt`, `tsn-guard.txt`) were read against the new claims. They cover script, group and libFuzzer targets and setup stops to the script and group. They cover no signal to the setup step, no late stop after the reap, no SIGINT-ignored setup stop and no symlinked guard case, so F1 to F3 went undetected.</li></ul> | R973-5 | fabf364 |
| Docs | UNCLEAN (F1, F2, F3, F4) | <ul><li>`docs/FUZZING.md` read in full.</li><li>The `fuzz/run_job.sh`, `fuzz/import_pcap.py` and `fuzz/make_seeds.c` headers.</li><li>`CHANGELOG.md:5`.</li><li>The PR body (RS1).</li><li>R973-4's RS1 and RS2 are resolved; RS1 and RS2 above are new residue.</li></ul> | R973-5 | fabf364 |

## Executed evidence (this round)

Every file is listed in `MANIFEST.sha256`. Paths are redacted to `$CHECKOUT` (the reviewed clone) and `$PACKET` (this packet). Every script takes its paths as arguments.

- `receipts/toolchain.txt`: clang 23.1.5, CMake 4.5.1, Bash 5.3.20, Python 3.14.10, util-linux flock 2.42.4, coreutils timeout 9.12.
- `receipts/build.log`: configure and build of `fuzz/` (rc=0, 0 warnings).
- `receipts/import_selftest.log`: `python3 -I fuzz/import_pcap.py --self-test` (rc=0).
- `receipts/smoke.txt`: one 3 s job (rc=0).
- `receipts/probe-stops.txt` (`scripts/probe_stops.sh`): F1 and N2.
- `receipts/probe-early.txt` (the early section of `scripts/probe_misc.sh`): F1.
- `receipts/probe-misc.txt` (`scripts/probe_misc.sh ... skip-early`): `timeout`, the other-checkout and symlink guard cases (F3), and the stand-in classification.
- `receipts/probe-late-stop.txt` (`scripts/probe_late_stop.sh`): F2.
- `receipts/probe-repeat-stop.txt` (`scripts/probe_repeat_stop.sh`): N1.
- `receipts/probe-importer.txt` (`scripts/probe_importer.sh`): importer plants M1 to M6, the two-long-frames import, and the `make_seeds` refusals.
- `receipts/smoke-concurrent.txt` (`scripts/smoke_concurrent.sh`): four cold concurrent 60 s jobs.
- `receipts/light-gates.txt`: `scripts/check_license.py` and `scripts/check_privacy.py`, both passing.
- `receipts/hosted-check-runs.txt`: the check runs at the exact head.
- `receipts/evidence-check.txt`: the author's evidence packet check.
- `receipts/clone-integrity.txt`: the clone at the head after all probes. The index tree equals the head tree, the status is empty including ignored files, all 118 tracked blobs hash to their index entries, and the modes are unchanged. The base and the head have no gitlinks, so no submodule gitlink is required.

A first run of the early-stop probe also ran its later sections. Those later sections were invalidated by a defect in my own probe: the lock holder's child kept the lock. I discarded them and re-ran them as `receipts/probe-misc.txt`. Only the early section of that first run is kept, as `receipts/probe-early.txt`.

## Real limits

- The evidence commit `e4aa8395` in milan-fpga is reported as **unsigned** by the hosting service. I verified content hashes only: all 55 `author-r5/` files match their published SHA-256 values in `review-evidence/tsnfuzz-r1/MANIFEST.json`.
- No campaign longer than 60 s per harness ran in this round. The 10-minute campaign at this head (182 M tsn-c-stack executions, 12 jobs at rc=0) is the author's receipt.
- F2's window is milliseconds in real use. The probe makes it deterministic with a watcher, so the finding rests on the mechanism, not on a measured rate. The 143 window in F1 depends on host speed: up to 5 ms here, on a host also running other fuzz jobs.
- No library gates ran here, because the delta touches no library file. Hosted `quality` and `bare-metal` succeeded at the head, and no hosted context runs `fuzz/`. No manager source bank ran at this head, and none is claimed.
- Physical calibration was NOT RUN, and field skips are not hardware proof.

## Pending manager duties

- Build and validate the current-dev merge candidate at the merge turn (builder and native banks; base bf02d81, live dev c4c59cfd), and link its receipts on the PR.
- Own hosted and act acceptance.
- Carry RS1 and RS2 to the residue checklist.
- Decide S1 (a hosted fuzz smoke job).
- Merging still needs a second independent positive review.

R973-5 FINISHED
