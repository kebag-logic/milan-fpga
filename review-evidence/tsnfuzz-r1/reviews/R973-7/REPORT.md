[R973] NEGATIVE - exact head 1cb1ca473c91cf56d73d7d411432c2b478c4d7a9

# Independent review R973-7: tsn-c-stack PR #45 / issue #46

- **Head:** `1cb1ca473c91cf56d73d7d411432c2b478c4d7a9`, tree `236b73b8975c62837ca7a532b5181d2c54de4c22`, in a detached clone. The clone was verified at the end (`receipts/clone-integrity.txt`).
- **Source base:** `bf02d81721f3e497fd8583f142d071e0b301a8cf`.
- **Previously reviewed head:** `7d6b53cde3da34068f2b07d41e8af816db4a5eaa` (R973-6).
- **Delta judged:** `7d6b53c..1cb1ca4`. It has 4 commits and touches 3 files:
  - `docs/FUZZING.md` (+14 -6);
  - `fuzz/run_job.sh` (+12 -10);
  - `fuzz/import_pcap.py` (+6 -5).

  No file under `src/`, `include/` or `tests/` changes, and neither do the harnesses, fake ports, seed generator, dictionary or CMake project.

## Verdict

**NEGATIVE.** One MINOR finding is open:

- **F1:** the job script exits **1**, the status that means "a finding", in three cases:
  - it cannot create its `FUZZ_WORK` tree;
  - it cannot write the run's header line to the job log, for example on a full disk;
  - `FUZZ_WORK` names a regular file.

  In none of these cases does any input exist. This delta's C2 now says the status is "3 for anything else". The exit table and the CHANGELOG also tie status 1 to a finding input.

The delta's main change works. A stop during the first configure used to leave every later job failing with 3. It is fixed at its cause by the `.configured` stamp. My probe shows the fix and also discriminates: 8 of 8 restarts exit 0 at the head, and 8 of 8 exit 3 with the pre-delta script. All of R973-6's findings and residues are resolved (table below). Two RESIDUE items and four suggestions remain.

## Scope (from the issue's frozen acceptance)

Issue #46 has no comments. Its body is the acceptance:
> Fuzz every network receive path (ADP, ACMP, MAAP) under AddressSanitizer and UndefinedBehaviorSanitizer, with fake ports that check each sent frame and port call. Keep the harnesses out of the library build, document how to build, run and reproduce, and give one restartable, time-bounded job per harness so idle cores can run them.

This delta covers the last clause ("restartable, time-bounded job") and its documentation:
- the stop contract C1 to C8 under the new `### Stops` heading;
- the configure stamp;
- the importer's "records" wording.

The repository has no `AGENTS.md`. The authorities used are:
- `CONTRIBUTING.md`: one-line subjects, neutral labels, the privacy gate;
- `docs/FUZZING.md`, `docs/VERIFICATION.md` and `CHANGELOG.md`;
- the PR body;
- the owner's readability rule of 2026-11-29;
- the owner's comment rule.

## Prior findings (R973-6 at 7d6b53c), resolved or retained at this head

I read these only after my own pass over the delta and my own probes.

| Prior | State at 1cb1ca4 | Evidence |
|---|---|---|
| F1: C7 claims a log record for a `timeout` stop during setup | **Resolved** (option a) | <ul><li>`docs/FUZZING.md:106-107`: "The job log records a stop while libFuzzer runs; a stop during setup is reported on standard error only."</li><li>My spot-check (`receipts/c7-spot.txt`): setup gives 124, no log file and the stop line on standard error. While libFuzzer runs it gives 124, with 1 "run interrupted" line in the log.</li><li>The author's case C agrees (`author-r7/receipts/evidence-tsn.txt`, hash-verified).</li></ul> |
| F2: the importer's count is called a count of frames | **Resolved** | <ul><li>`fuzz/import_pcap.py:109`: "return the distinct records written".</li><li>`:294`: "distinct control records written".</li><li>`:13-14`: the module docstring says "record". RS2 below refines that wording.</li><li>The self-test passes (`receipts/import-selftest.txt`).</li><li>The author's count probe prints "2 distinct control records written".</li></ul> |
| RS1: "Stops" pseudo-heading | **Resolved** | `### Stops` at `docs/FUZZING.md:85`. The exit table links to it at `:83`. |
| RS2: C2's bare "and 3" | **Resolved** | `:93`: "and 3 for anything else". F1 shows that the code does not yet honour this sentence. |
| RS3: C3's second sentence | **Resolved** | `:95` uses the exact fix. RS1 below refines it for `slow-unit-` inputs. |
| RS4: repeated set -m comment, overlong line | **Resolved** | The `:126` comment is deleted. The Stops block at `fuzz/run_job.sh:90-97` wraps within 78 columns. |
| S1: hosted fuzz smoke job | **Retained as a suggestion** | The hosted runs at this head are `quality` ×2 and `bare-metal` ×2, all success (`receipts/hosted-check-runs.txt`). None of them builds `fuzz/`. |
| S3: stray expiries | **Retained as a suggestion** | Unchanged. |
| S13: state the SIGKILL caveat of C1 | **Adopted** | `docs/FUZZING.md:102`: "After a SIGKILL to the script, its running step may outlive it." C1 (`:89`) is narrowed to jobs that end by themselves or are stopped as C4 and C5 describe. |
| Same-cause defect in tsn-c-stack, named on the sibling PR (a stop during the first configure leaves the build failing with 3) | **Resolved at its cause** | <ul><li>`fuzz/run_job.sh:74-81` configures until `.configured` exists, and writes the stamp only after `cmake` succeeds.</li><li>My probe at the head: 8 of 8 restarts exit 0.</li><li>The same probe on the pre-delta `run_job.sh` from `7d6b53c`: 8 of 8 restarts exit 3 (`receipts/stops-cache-*.txt`).</li></ul> |

## Findings

### F1 - MINOR - Robustness, Docs, Tests, RTL (implementation; there is no HDL) - failures outside libFuzzer exit 1, the "finding" status, with no input

- **Where:**
  - `fuzz/run_job.sh:63`: `mkdir -p "$work/logs" "$seeds" "$corpus" "$artifacts"`. Under `set -e` (`:30`), a failure here ends the script with mkdir's status 1.
  - `fuzz/run_job.sh:142-143`: the run's header `printf ... >>"$log"`. This runs after a successful setup. If the redirection fails, the script ends with 1.
- **Authority:**
  - `docs/FUZZING.md:79`, exit table row 1: "A finding: ... with a `crash-`, `leak-` or `oom-` input. Reproduce it as below."
  - `:81`, row 3: setup failures are 3.
  - `:93`, C2, reworded in this delta: "Otherwise it is 5 for a stop, and 3 for anything else."
  - `CHANGELOG.md:5`: "distinct exit statuses for a finding, a timeout, an interruption and a setup failure".
  - `fuzz/run_job.sh:23-27`, the header's exit list.
- **Evidence:** `scripts/probe_exit_status.sh` (`receipts/exit-status-head.txt`) at the exact head:

  | Case | Status | Input written |
  |---|---|---|
  | E1: `FUZZ_WORK` names a regular file | **1** | none |
  | E2: `FUZZ_WORK` is a directory without write permission | **1** | none |
  | E3: the job log cannot be appended to, after a good setup | **1** | none, 0 artifacts |

  In E3, standard error also shows a CMake cache-directory warning. It comes from the probe copying a built `FUZZ_WORK`, and the setup still succeeded: the script reached line 142.
- **Why this is attributed to this delta:**
  - The lines are older than the delta.
  - The delta's C2 now states that every case other than 0, 1, 4 and 5 is 3, so the exit contract it rewords depends on them.
  - No earlier round named this case.
- **Impact:**
  - On a queue of idle cores, a host problem gives the status of a real finding. Examples are a full disk at the log append, a wrong or read-only `FUZZ_WORK`, and a quota.
  - The operator is told to "Reproduce it as below", and there is no input to reproduce.
  - This breaks the contract the issue's "restartable, time-bounded job" acceptance relies on, which is that the status classifies the run.
- **Required outcome:** every failure after the argument checks that is not a finding, a timeout or a stop exits 3. For example:
  - `mkdir -p ... || setup_failed "cannot create the FUZZ_WORK tree"`;
  - put the header write under `|| setup_failed "cannot write $log"`.

  Any equivalent mapping is acceptable if it has a why-comment. If the author prefers to document 1 for these cases instead, the table, C2, the header and the CHANGELOG must say so. That would weaken the status's meaning, so the code route is preferred.
- **Verification:**
  - Rerun `scripts/probe_exit_status.sh CHECKOUT WARM_FUZZ_WORK ROOT`. E1 to E3 must give 3, S1 must still give 5 and S2 must still give 0.
  - `scripts/probe_setup_stops.sh` must still give restart 0 in every try.

### RS1 - RESIDUE - Docs - C3 and table row 5 say "no input", but a `slow-unit-` input does not stop a 5

- **Where:**
  - `docs/FUZZING.md:95`: "Either is a stop only when this run wrote no input; with an input, C2 gives 1 or 4."
  - `:83`: "with no input from this run".
- **Evidence:** a stand-in libFuzzer writes `RUN-slow-unit-standin` and exits 72, and the job exits 5 (`receipts/exit-status-head.txt`, S1). This matches the code (`fuzz/run_job.sh:155-163`) and `docs/FUZZING.md:111` ("does not change the exit status"). Only the two sentences overstate the rule.
- **Exact fix:**
  - `:95`: "Either is a stop only when this run wrote no `crash-`, `leak-`, `oom-` or `timeout-` input; with one, C2 gives 1 or 4."
  - `:83`: "A stop, as defined under [Stops](#stops), with no `crash-`, `leak-`, `oom-` or `timeout-` input from this run."

### RS2 - RESIDUE - Docs - the importer docstring reads as if every frame is cut

- **Where:** `fuzz/import_pcap.py:13-14`: "Each distinct record, a frame cut to one record's 255 octets, is written as a one-record seed".
- **Problem:** most frames are shorter than 255 octets and are not cut. Line 18 already states the cut rule.
- **Exact fix:** "Each distinct record, the frame cut to one record's 255 octets when it is longer, is written as a one-record seed".

### Suggestions (do not affect the verdict)

- **S1 (retained):** add a hosted smoke job that configures and builds `fuzz/`, runs `make_seeds` and replays the seeds with `-runs=0`.
- **S3 (retained):** add an operation that delivers an expiry with no timer armed.
- **S14:**
  - Commit `1cb1ca4`'s subject cites "the documentation's 25-word limit".
  - tsn-c-stack defines no such limit: no rule in `docs/` or `CONTRIBUTING.md`, and no checker in `scripts/`. The limit is the sibling repository's sentence check.
  - If the PR is squash-merged, the merge subject can omit it.
- **S15:** the manager's evidence script `author-r7/receipts/evidence.sh` calls helpers that are not in the published packet (`term_gen.sh` and the probe directories behind redacted variables). As a result, its case A cannot be rerun from public material. My `scripts/probe_setup_stops.sh` reproduces case A on its own terms. Publishing the helper, or inlining it, would make the receipt self-contained.

## Lens ledger (reviewer-owned)

| Lens | State | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | CLEAN | <ul><li>The delta changes no harness, fake port, oracle, seed generator, dictionary or clause citation (diffstat `7d6b53c..1cb1ca4`).</li><li>The oracles and clause citations reviewed at earlier heads still apply.</li><li>The PR body's clause list matches `docs/FUZZING.md:12-15`.</li><li>The author's smoke run at `471903f`: 12 concurrent 30 s jobs over all four harnesses, all 0. `471903f..1cb1ca4` touches only `docs/FUZZING.md`.</li><li>The PR body correctly says no campaign ran at this head.</li></ul> | R973-3 (oracles), R973-7 (delta) | 1cb1ca4 |
| RTL (implementation and readability; no HDL in the repository: 0 `.v/.sv/.vhd` files tracked) | UNCLEAN (F1) | <ul><li>`fuzz/run_job.sh` read in full.</li><li>The `.configured` stamp is correct, has a why-comment (`:74`) and leaves no dead code.</li><li>The Stops comment block is rewrapped, and its duplicate is removed.</li><li>`fuzz/import_pcap.py`'s changed docstrings and message.</li><li>No lane, round, reviewer or comment-ID label in the base..head diff (grep of `fuzz/` and `docs/FUZZING.md`).</li><li>Every `fuzz/` file has an SPDX header and a prose header.</li><li>4 one-line commit subjects with no body.</li><li>Privacy gate (97 commits) and licence gate pass (`receipts/check-*.txt`).</li><li>F1 is an implementation defect at `:63` and `:142`.</li></ul> | R973-7 | 1cb1ca4 |
| Robustness | UNCLEAN (F1) | <ul><li>My setup-stop probe at the head:<ul><li>8 SIGTERMs at the moment the cache appears;</li><li>16 SIGTERMs at delays from 0.05 s to 20 s, through configure, build, seeding and fuzzing.</li></ul>Each stopped job gives 5, or 0 once its 2 s run had ended, with 0 processes left at exit and 1 s later. Every restart exits 0.</li><li>The mutant on the pre-delta script gives restart 3 in 8 of 8.</li><li>The C7 spot-check gives 124 in both phases.</li><li>The exit-status probe gives E1 to E3 = 1 (F1), S1 = 5 and S2 = 0.</li><li>The author's cases A to E (hash-verified) agree with my results.</li></ul> | R973-7 | 1cb1ca4 |
| Tests | UNCLEAN (F1) | <ul><li>The importer self-test passes.</li><li>The author's cases cover stop classification, configure stops, `timeout` and stand-in crash and timeout classification.</li><li>No published case exercises a failure outside libFuzzer and the build, such as the work tree or the log write. That is why F1 went undetected.</li></ul> | R973-7 | 1cb1ca4 |
| Docs | UNCLEAN (F1) | <ul><li>`docs/FUZZING.md` read in full.</li><li>`run_job.sh` header and comments.</li><li>`import_pcap.py` docstrings.</li><li>The PR body.</li><li>The `CHANGELOG.md:5` exit-status claim, which is falsified by F1.</li><li>`README.md` and `docs/VERIFICATION.md` are not in the delta and keep their prior verdict.</li><li>RS1 and RS2 are wording only.</li></ul> | R973-7 | 1cb1ca4 |

## Executed evidence (this round)

Every receipt and script is listed in `MANIFEST.sha256`. Paths are redacted to `PACKET` and `SCRATCH`, and every script takes its paths as arguments. The probes ran in a disposable clone of the review clone at the exact head; its `fuzz/run_job.sh` is byte-identical to the head's. Each `FUZZ_WORK` was under the packet scratch.

- `receipts/toolchain.txt`: clang 23.1.5, CMake 4.5.1, Bash 5.3.20, Python 3.14.10, flock 2.42.4, timeout 9.12.
- `receipts/stops-cache-head.txt`, `receipts/stops-cache-mutant-7d6b53c.txt` and `receipts/stops-delays-head.txt` (`scripts/probe_setup_stops.sh`): cover the configure fix and C1/C4. The mutant is the head checkout with `fuzz/run_job.sh` taken from `7d6b53c`. The `configured` column is read after the restart.
- `receipts/exit-status-head.txt` (`scripts/probe_exit_status.sh`): F1 (E1 to E3) and RS1 (S1, S2).
- `receipts/c7-spot.txt`: C7 in setup and while libFuzzer runs.
- `receipts/import-selftest.txt`: rc 0.
- `receipts/check-privacy.txt` and `receipts/check-license.txt`: both rc 0, run in the disposable clone.
- `receipts/hosted-check-runs.txt`: 4 check runs at the exact head, all success. No hosted context builds or runs `fuzz/`.
- `receipts/evidence-manifest-check.txt`: the 4 `author-r7/` files match their published SHA-256 in `review-evidence/tsnfuzz-r1/MANIFEST.json` at milan-fpga `566749aa`. The hosting service reports that evidence commit as unsigned.
- `receipts/clone-integrity.txt`: the clone at the head after all probes.
  - The index tree equals the head tree.
  - The status is empty, including ignored files.
  - All 118 tracked blobs hash to their index entries, with their modes.
  - The base and the head have no gitlinks, so no submodule gitlink is required.

## Real limits

- **Evidence signing:** the evidence packet is content-hashed, not signed. Only its hashes were verified.
- **Evidence head:** the author's round-7 receipts ran at `471903f`, not `1cb1ca4`. The one commit between them changes only `docs/FUZZING.md` (+4 -2), so they apply to the head's code.
- **Campaign:** no campaign ran in this review or at this head. The campaigns at earlier heads are the author's receipts.
- **Library gates:** none ran here, because no commit of this PR touches `src/`, `include/`, `tests/` or `examples/`. Only the privacy and licence gates ran.
- **SIGKILL limits:** C6's SIGKILL and host-failure sentences were read against the code, not probed.
- **Manager source bank:** none ran at this exact head, and none is claimed or inferred.
- **Hardware:** physical calibration was NOT RUN, and field skips are not hardware proof.

## Pending manager duties

- Build and validate the current-dev merge candidate at the merge turn (builder and native banks; source base bf02d81, live dev c4c59cfd), and link its receipts on the PR.
- Own hosted and act acceptance.
- Carry RS1 and RS2 to the residue checklist.
- Decide S1 (a hosted fuzz smoke job) and S15 (a self-contained evidence script).
- Merging still needs a second independent positive review.

R973-7 FINISHED
