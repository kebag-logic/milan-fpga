[R973] NEGATIVE - exact head a1c444117e65cff87e92cc2e558389f20a504698

# Independent review R973-4: tsn-c-stack PR #45 / issue #46

- **Head:** `a1c444117e65cff87e92cc2e558389f20a504698`, tree `b42f9d2b740171390ed095854b2106a19e8faa05` (`receipts/clone-state.txt`).
- **Source base:** `bf02d81721f3e497fd8583f142d071e0b301a8cf`. The live dev tip `c4c59cfd12b757ed673029d3ec71741966092d7e` is the manager's merge-turn candidate. This review does not cover it, and no manager source bank ran at this head.
- **Delta since the last reviewed head (R973-3 at `98e0e61`):** 4 commits: `7404c3b`, `16ff036`, `2cb5858` and `a1c4441`. They touch `fuzz/run_job.sh`, `fuzz/make_seeds.c`, `fuzz/import_pcap.py`, `fuzz/fuzz_maap.c` (comment only) and `docs/FUZZING.md`. Nothing under `src/`, `include/`, `tests/` or `examples/` changes. Each commit has a one-line subject and no body.
- **Method:** I read CONTRIBUTING.md, `docs/FUZZING.md`, the issue (a body and no comments), the PR body, the full diff from the base, and the delta in full. I judged the delta independently, and only then read R973-3's findings and resolved each one at its cause. Probes ran on a build under the packet's scratch directory, in a scratch `git archive` copy, or on temporary copies of the importer. The clone was never modified and is byte-exact at the head.

## Verdict

**NEGATIVE.** All four MINOR findings and both residues from R973-3 are resolved at their cause. A single SIGTERM or SIGINT, sent to the script, its process group or libFuzzer, now gives exit 5 and leaves no libFuzzer running. The new stop forwarding has two defects, each MINOR:

- **N1:** a repeated stop can make the job exit **1, "a finding"**, with no input written. This happened in 3 of 20 trials. The trap's `kill` fails under `set -e` once libFuzzer has been reaped. A one-token guard removes it.
- **N2:** a stop during setup (the build, the seeding, or the wait for the build lock) exits 143. The docs say 5, with no phase named. A SIGTERM to the script alone also leaves the setup step running.

## Scope (from the issue's frozen acceptance)

Issue #46 has a body and no comments. Its acceptance:

1. Fuzz every network receive path (ADP, ACMP, MAAP) under ASan and UBSan.
2. Use fake ports that check each sent frame and port call.
3. Keep the harnesses out of the library build.
4. Document how to build, run and reproduce.
5. Give one restartable, time-bounded job per harness, so that idle cores can run them.

| Item | At this head |
|---|---|
| 1 | Unchanged since R973-3. `adp_rx`, `acmp_rx`, `acmp_adp_rx` and `maap_rx` are built with `-fsanitize=address,undefined -fno-sanitize-recover=all` (`fuzz/CMakeLists.txt:21-22`). There is no AECP or PTP parser (`docs/FUZZING.md:17`). **Met.** |
| 2 | Unchanged since R973-3. The only `fuzz_maap.c` change is a comment re-wrap, and 0 non-comment lines change. **Met.** |
| 3 | Unchanged. **Met.** |
| 4 | `docs/FUZZING.md`. **Met, except** the stop row of the exit table (N1, N2). |
| 5 | `fuzz/run_job.sh` and `fuzz/fuzz-jobs.txt`. **Met, except** that stops are misclassified in two cases (N1, N2). A 60 s run of all four jobs at once exits 0 with no artifact (`receipts/smoke-60s.txt`). |

## Prior findings, resolved or retained at this head

R973-3 (at `98e0e61`) listed F1-F4, RS1-RS2 and suggestions S1, S3, S7 and S8. Earlier rounds' items were resolved by `98e0e61`. The code they depend on is unchanged: the reseed copy is at `fuzz/run_job.sh:66-73`, the symlink guard at `:52-57`, and the per-run artifact prefix with classification at `:108` and `:130-131`.

| ID | State | Check at its cause, at `a1c4441` |
|---|---|---|
| F1 queue SIGTERM gives 143, orphans libFuzzer | **Resolved for the fuzzing phase.** Its fix introduces N1, and the setup phase is N2. | libFuzzer runs in the background, a trap forwards SIGTERM, and `wait_for_fuzzer` re-waits (`fuzz/run_job.sh:97-104` and `:121-127`). `scripts/stop_probe.sh` sent SIGTERM and SIGINT to the script, the process group and libFuzzer: all six give exit 5, with no libFuzzer left running. `timeout 4` gives 124, with none left. A normal run gives 0 (`receipts/stop-probe.txt`). The comment at `:134` now reads "libFuzzer exits 72 when SIGINT or SIGTERM interrupts it." |
| F2 importer self-test checks no report or exit status | **Resolved** | `run_case` captures stderr, and `check_long_frame`, `check_truncation` and `check_refusals` check the reports, the octet offset and exit 1 (`fuzz/import_pcap.py:180-251`). `scripts/importer_mutations.sh` plants seven defects: no cut report, a wrong cut length, a wrong header offset, a frame report without the file, refusal exit 2, a refusal without the name, and a stray report. The self-test catches all seven, and the unmutated copy passes (`receipts/importer-mutations.txt`, `receipts/importer-selftest.txt`). |
| F3 `make_seeds` silently truncates long paths | **Resolved** | `seed_path` checks the `snprintf` result and exits 1 with "make_seeds: path too long: …". The buffer is 4096 (`fuzz/make_seeds.c:32-59`). In a probe, a 4075-character output directory gives "path too long: …/bind-settle-unbind" and rc=1 (`receipts/make-seeds-long-path.txt`). `run_job.sh` then fails setup before it stamps the seeds. |
| F4 a local `frames` hides `frames()` | **Resolved** | It is renamed `case_frames` (`fuzz/import_pcap.py:201`). `grep -nE '^\s*frames\s*='` finds nothing. |
| RS1 two "So" sentences | **Resolved** | `docs/FUZZING.md:63` holds the exact suggested text. |
| RS2 comment layout | **Resolved** | `fuzz/fuzz_maap.c:12-17` is re-wrapped to 79 columns, the width of the other `fuzz/` headers. The cut sentence in `fuzz/import_pcap.py:16-21` now sits inside its paragraph. |
| S1 hosted fuzz smoke job | **Retained as a suggestion** (owner decision) | The hosted runs at this head are `quality` and `bare-metal` only. |
| S3 stray expiries | **Retained as a suggestion** | Unchanged. |
| S7 dedupe before the cut | **Retained as a suggestion** | `fuzz/import_pcap.py:121` still deduplicates on the whole frame, and `:103-104` names the seed from the cut payload. |
| S8 stale seeds | **Adopted** | `docs/FUZZING.md:64` documents it. |

## Findings

### N1 - MINOR - Robustness, Tests, Docs, RTL (implementation and readability lens; there is no HDL in this delta) - a repeated stop can make the job exit 1, "a finding", with no input

- **Where:** `fuzz/run_job.sh:125` (`7404c3b`) installs `trap 'stopping=true; kill -TERM "$fuzzer" 2>/dev/null' INT TERM` under `set -euo pipefail` (`:31`). The trap stays in place until `trap - INT TERM` at `:127`. The docs promise 5 for a stop and use 1 for a finding: `docs/FUZZING.md:79` and `:83`, `fuzz/run_job.sh:25` and `:29-30`.
- **Cause:** after the final `wait` at `:101` reaps libFuzzer, its PID is gone. A SIGTERM or SIGINT that arrives before `:127` runs the trap. The `kill` fails, and Bash exits from a trap action whose command fails under `errexit`, with that command's status, 1. A two-line check reproduces this: `set -e; trap 'kill -TERM 999999 2>/dev/null' TERM; kill -TERM $$; echo survived` prints nothing and exits 1. A stop after `:127` meets the default action instead and gives 143.
- **Evidence:** `scripts/repeat_stop_probe.sh CHECKOUT WORK 20` starts 20 `adp` jobs and sends SIGTERM to the job script every 2 ms until the script exits. This models repeated stops, such as two Ctrl-Cs or a supervisor that resends its stop. The results (`receipts/repeat-stop-probe.txt`):

  | Exit | Trials |
  |---|---|
  | 5 | 15 |
  | **1** | **3** |
  | 143 | 2 |

  No run wrote an artifact. The probe was rerun on a scratch copy with only `|| :` added after the trap's `kill` (`receipts/repeat-stop-fix.diff`). It gave 18 × 5 and 2 × 143, and no exit 1 (`receipts/repeat-stop-probe-fixed.txt`). The cause is therefore the failing `kill`. The author's published signal receipt (`author-r4/receipts/tsn-c-stack/probe-signals.txt`) sends single stops only, so it cannot see this.
- **Impact:** exit 1 tells a queue "a finding: reproduce it as below" (`docs/FUZZING.md:79`), but there is no `crash-`, `leak-` or `oom-` input to reproduce. A queue that files findings by status records a false finding. One that retries only on 5 drops the job instead of restarting it. The remaining 143 is a further undocumented status for the same stop.
- **Required outcome:**
  - Make the trap action unable to fail, for example `kill -TERM "$fuzzer" 2>/dev/null || :`.
  - Keep a stop that arrives after libFuzzer has exited from changing the classification. For example, keep a trap that only records the stop, instead of restoring the default at `:127`. Alternatively, document that such a late stop exits 143.
  - Add a repeated-stop case to the job script's published signal check.
- **Verification:** `scripts/repeat_stop_probe.sh CHECKOUT WORK 20` gives no exit 1. Every trial gives 5, unless the docs name the status that a late stop gives.

### N2 - MINOR - Robustness, Docs - a stop during setup exits 143, not 5, and a SIGTERM to the script alone leaves the setup running

- **Where:** `fuzz/run_job.sh:89-93` runs the build, seeding and lock wait as `(set -e; prepare) 9>"$work/build.lock"` before any trap exists. The trap is installed only at `:125`. `docs/FUZZING.md:83` ("A SIGTERM or SIGINT stopped the job without an input … The script forwards it to libFuzzer, so no libFuzzer outlives the job") and `fuzz/run_job.sh:29-30` name no phase. `a1c4441` broadened the row to every stop sent "to the job script, its process group or libFuzzer".
- **Evidence:** `scripts/stop_probe.sh` setup cases. Each uses a fresh `FUZZ_WORK`, so the job configures and builds, and sends SIGTERM once `cmake` is running (`receipts/stop-probe.txt`):

  | Stop | Exit | Afterwards |
  |---|---|---|
  | SIGTERM to the script | 143 | 1 setup process still running (the `prepare` subshell, which goes on building and seeding under the lock) |
  | SIGTERM to the process group | 143 | nothing left; the build was cut part-way |

- **Impact:** every job enters setup, and setup includes waiting for the build lock while another job builds. On a busy queue, a stop in that window is common, and the queue then sees 143, which the table does not list. When only the script is signalled, its setup step outlives the job and holds the lock. Separately, by inspection only (not reproduced, because the window is microseconds): a SIGTERM between the `&` at `:122` and the `trap` at `:125` kills the script with the default action and orphans libFuzzer, against the row's "no libFuzzer outlives the job".
- **Required outcome:** do one of the following.
  - Install the trap before setup, so that it also covers the lock wait, the build and the libFuzzer launch, forward the stop to the setup subshell, and exit 5.
  - Or narrow `docs/FUZZING.md:83` and `fuzz/run_job.sh:29-30` to "while libFuzzer runs", and document that a stop during setup exits 128 plus the signal number, and may leave the setup step to finish.
- **Verification:** the two setup cases of `scripts/stop_probe.sh` give 5 with no setup process left, or the table and header list exactly what they give.

### RS1 - RESIDUE - `docs/FUZZING.md:50` describes the importer self-test as it was before `2cb5858`

The line still says the self-test "compares the name and content of every seed written". It now also checks every report on standard error and the exit status of a refusal (`fuzz/import_pcap.py:22-24`). Exact fix: "`--self-test` imports synthetic captures and checks the name and content of every seed written, every report on standard error, and the exit status of a refusal."

### RS2 - RESIDUE - `fuzz/run_job.sh:29-30` comma splice

"…sent to this script, its process group or libFuzzer, libFuzzer stops either way" joins two sentences with a comma. Exact fix (unless N1 or N2 rewrites the line): "5  a SIGTERM or SIGINT stopped the job, with no artifact. It may be sent to this script, its process group or libFuzzer; libFuzzer stops either way."

### Suggestions (do not affect the verdict)

- **S1 (retained):** add a hosted smoke job that configures `fuzz/`, builds it, runs `make_seeds` and replays with `-runs=0`. The harnesses read core internals, so a core refactor can break them unnoticed.
- **S3 (retained):** add an operation that delivers an expiry with no timer armed, to reach the cores' stray-expiry counters.
- **S7 (retained):** deduplicate on the cut payload (`fuzz/import_pcap.py:121`), or count files, so that "distinct control frames written" matches the seed files.
- **S9:** `fuzz/make_seeds.c:56` prints `OUTPUT_DIR/DIR/` with a trailing slash when `name` is NULL. Print the path that `seed_path` was building, with no empty last component.
- **S10:** the cut report (`fuzz/import_pcap.py:102`) names no file, unlike the truncation reports at `:73` and `:78`. It is printed once per harness, so twice for an ADP frame. Name the capture and print it once per frame.

## Lens ledger (reviewer-owned)

| Lens | State | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | CLEAN | <ul><li>The delta changes no oracle value: the `fuzz/fuzz_maap.c` diff has 0 non-comment lines.</li><li>The oracle values, clause citations and plants O1-O3 from R973-3 still apply, because the code they depend on is unchanged.</li><li>The PR body's clause list matches `docs/FUZZING.md:12-15`.</li></ul> | R973-3 (oracles), R973-4 (delta) | a1c4441 |
| RTL (implementation and readability; no HDL in this delta) | UNCLEAN (N1) | <ul><li>`fuzz/run_job.sh` (whole file), `fuzz/make_seeds.c:1-110`, and `fuzz/import_pcap.py` (whole file) at the head.</li><li>Headers are present, and the delta's why-comments are present.</li><li>No lane, round, reviewer or comment-ID label is in the delta.</li><li>The build with `-Wall -Wextra -Werror` gives 0 warnings (`receipts/fuzz-build.txt`).</li><li>The privacy and licence gates pass.</li><li>F4 is resolved.</li></ul> | R973-4 | a1c4441 |
| Robustness | UNCLEAN (N1, N2) | <ul><li>Signal handling: 6 single-stop cases, `timeout`, a normal run, 2 setup cases and 20 repeated-stop trials, before and after a one-token mutation.</li><li>The `make_seeds` path refusal.</li><li>Four concurrent 60 s jobs (`receipts/stop-probe.txt`, `repeat-stop-*.txt`, `make-seeds-long-path.txt`, `smoke-60s.txt`).</li></ul> | R973-4 | a1c4441 |
| Tests | UNCLEAN (N1) | <ul><li>The importer self-test passes, and seven plants are each caught (`receipts/importer-mutations.txt`).</li><li>The author's signal, seed-path and importer receipts in the evidence packet were read against the claims: single stops only.</li><li>The four-harness smoke replays the generated seeds.</li></ul> | R973-4 | a1c4441 |
| Docs | UNCLEAN (N1, N2) | <ul><li>`docs/FUZZING.md` in full.</li><li>The `fuzz/run_job.sh`, `fuzz/import_pcap.py` and `fuzz/make_seeds.c` headers.</li><li>`CHANGELOG.md:5`.</li><li>The PR body: the a1c4441 campaign total of 118,749,311 executions matches "119 million", with all 12 tsn jobs at rc=0 (`author-r4/receipts/campaign-totals.txt`).</li><li>RS1 and RS2 are new residue; R973-3's RS1 and RS2 are resolved.</li></ul> | R973-4 | a1c4441 |

## Executed evidence (this round)

All files are listed in `MANIFEST.sha256`. Paths are redacted to `CHECKOUT`, `PACKET` and `MUTANT_COPY`.

- `receipts/fuzz-build.txt`: configure and build of `fuzz/` with clang. rc=0, 0 warnings.
- `receipts/importer-selftest.txt`: `python3 -I fuzz/import_pcap.py --self-test`. rc=0.
- `receipts/importer-mutations.txt` (`scripts/importer_mutations.sh`): the baseline passes, and all 7 plants are caught.
- `receipts/stop-probe.txt` (`scripts/stop_probe.sh`): the single-stop, `timeout`, normal and setup cases.
- `receipts/repeat-stop-probe.txt` and `receipts/repeat-stop-probe-fixed.txt` (`scripts/repeat_stop_probe.sh`), with `receipts/repeat-stop-fix.diff`.
- `receipts/make-seeds-long-path.txt`: the path refusal near PATH_MAX.
- `receipts/smoke-60s.txt`: four concurrent 60 s jobs, all rc=0, 0 artifacts.
- `receipts/evidence-hash-check.txt`: nine fetched files of `review-evidence/tsnfuzz-r1/author-r4` all match the published SHA-256 values in its `MANIFEST.json`.
- `receipts/hosted-check-runs.txt`: hosted runs at the exact head, `quality` × 2 and `bare-metal` × 2, all completed and successful. No fuzz context exists.
- `receipts/clone-state.txt`: the clone is at the head, the index tree equals the head tree, the status is empty, and the worktree equals HEAD. The repository has no gitlinks, so no submodule gitlink is required.

## Real limits

- The evidence commit `10e62b16` in milan-fpga is reported as **unsigned** by the hosting service. I could verify only the content hashes against its `MANIFEST.json`, not a signature, and only for the nine files I fetched.
- No campaign longer than 60 s per harness ran in this round. The 10-minute campaign at this head is the author's receipt.
- N2's launch-window orphan is argued from the code, not reproduced.
- The repeated-stop rate depends on host timing. The finding rests on the mechanism, which a two-line check reproduces deterministically, and not on the rate.
- No library gates ran here, because the delta touches no library file. Hosted `quality` and `bare-metal` passed at the head. Physical calibration was NOT RUN, and field skips are not hardware proof.

## Pending manager duties

- Build and validate the current-dev merge candidate (builder and native banks) at the merge turn, and link its receipts on the PR.
- Own hosted and act acceptance.
- Carry RS1 and RS2 to the residue checklist.
- Decide S1 (a hosted fuzz smoke job).

R973-4 FINISHED
