[R973] POSITIVE - exact head e9900c6627ff99066c243fbc3fd6c3d9b976f1e9

# Independent review R973-8: tsn-c-stack PR #45 / issue #46

- **Head:** `e9900c6627ff99066c243fbc3fd6c3d9b976f1e9`, tree `a9358b667f96c3b38d9d55e6f469ca7acb404e53`. I verified both in the review clone (`receipts/clone-integrity.txt`).
- **Source base:** `bf02d81721f3e497fd8583f142d071e0b301a8cf`. Live dev `c4c59cfd12b757ed673029d3ec71741966092d7e` is the manager's merge-turn candidate and was not built here.
- **Previously reviewed head:** `1cb1ca473c91cf56d73d7d411432c2b478c4d7a9` (R973-7, NEGATIVE: one MINOR, two RESIDUE).
- **Delta judged:** `1cb1ca4..e9900c6`. It has 2 commits and touches 3 files: `fuzz/run_job.sh` (+7 −1), `docs/FUZZING.md` (+3 −2) and `fuzz/import_pcap.py` (+4 −4, docstring only).
  - No file changes under `src/`, `include/`, `tests/` or `examples/`.
  - No harness, fake, header, CMake file or dictionary has changed since `7d6b53c`, the head of the last campaign (`git diff --stat 7d6b53c..HEAD` over those paths is empty).

## Verdict

**POSITIVE.** No BLOCKER, MAJOR or MINOR finding is open.

- **R973-7 F1 is resolved at its cause.** A new EXIT guard (`fuzz/run_job.sh:33-36`) turns every exit with status 1 into 3. The one exit with 1 is the findings classification, and it removes the guard first (`:162-163`).
- **My probes discriminate.** At this head, "`FUZZ_WORK` names a regular file", "the job log is not writable after setup" and "`mkdir -p` of the work tree fails" each exit **3**. The previous head's `run_job.sh` exits **1** in all three cases (`receipts/p5_prior_f1_cases.txt`, `receipts/p2_run_job_exits.txt`).
- **The other statuses are unchanged.** A planted crash still exits 1, also with standard error closed. A stop exits 5, both while libFuzzer runs and during setup, and leaves no process behind. A usage error exits 2 and a clean run exits 0.
- **The one new documented exception holds.** With no writable standard error, a usage error or a stop exits 3 (`docs/FUZZING.md:106`). My probes reproduce it exactly.
- **R973-7's RS1 and RS2 are resolved** with the exact fixes they asked for.
- **Open items:** three RESIDUE items (wording only) and six suggestions. None of them affects the verdict.

## Scope (from the issue's frozen acceptance)

Issue #46 has a body and no comments, and there are no separate maintainer or manager scope comments on the issue or the PR. Its acceptance asks for:

1. sanitizer (ASan and UBSan) fuzzing of every network receive path (ADP, ACMP, MAAP);
2. fake ports that check each sent frame and port call;
3. harnesses kept out of the library build;
4. documentation of how to build, run and reproduce;
5. one restartable, time-bounded job per harness, so that idle cores can run them.

This delta touches items 4 and 5 only: the job's exit classification and its documentation. Items 1 to 3 keep the verdicts of the earlier rounds (see the ledger).

## Independent pass over the delta (done before reading prior findings)

`fuzz/run_job.sh`:

- **`:33-36`** `trap '(($? != 1)) || exit 3' EXIT`. Its why-comment states the rule and the reason. Under `set -e`, a failing command ends the script with its own status, which is 1 for the commands at the top level of this script.
- **Bash semantics checked** in `receipts/p1_exit_guard_semantics.txt`:
  - Exits 0, 2, 4 and 5 pass through unchanged.
  - A `set -e` failure, an unbound variable and a bare `exit 1` all become 3.
  - `trap - EXIT; exit 1` gives 1.
  - The guard is not inherited by the `(set -e; prepare) &` setup step.
  - A SIGTERM that arrives before the INT/TERM handler still ends the script with 143. This is because the statuses before line 105 are all 0, as C6 states.
  - A command that fails with a status other than 1 is not remapped. The comment's "1 for most commands" says so, and no top-level command of this script fails with any status other than 1.
- **`:162-163`** removes the guard only on the findings branch. That branch is still the only exit with 1.
- No dead code was added. The comments carry no lane, round, reviewer or comment-ID label (grep of the `bf02d81..e9900c6` diff of `fuzz/` and `docs/`).

`docs/FUZZING.md`:

- **`:83` and `:95`** now name the four input kinds that keep a stop from being status 5. This matches `run_job.sh:160-161`.
- **`:106`** adds the exception for an unwritable standard error, and P2 confirms it.

`fuzz/import_pcap.py:13-16`:

- The rewording is accurate: `record = whole[:RECORD_MAX]` (`:123`) cuts only a frame longer than 255 octets.
- The self-test passes (`receipts/importer_selftest.txt`).

Commits `11cd2d9` and `e9900c6` both have a one-line subject, no body and no trailer, as CONTRIBUTING requires.

## Prior findings (R973-7 at 1cb1ca4), resolved or retained at this head

I read these only after my own pass over the delta and my own probes P1 to P4.

| Prior | State at e9900c6 | Evidence |
|---|---|---|
| F1 (MINOR): failures outside libFuzzer exit 1, the "finding" status, with no input | **Resolved** | <ul><li>`fuzz/run_job.sh:33-36` and `:162-163`.</li><li>P5 at the head: E1 (`FUZZ_WORK` is a regular file) gives 3 and E3 (the job log is read-only after setup) gives 3, with 0 inputs.</li><li>The same cases with the `1cb1ca4` script give 1 and 1. The two scripts are blobs `e3fc2ba9` and `61694fff`, checked against `git rev-parse`.</li><li>P2: a failing `mkdir -p` of the work tree gives 3 at the head and 1 at the previous head.</li><li>The finding, stop, usage and clean statuses are unchanged (P2).</li><li>The author's `author-r8/receipts/evidence-tsn.txt` agrees: E1 to E7 give 3, S1 to S7 give 1, S10 gives 5 and K5s gives 5. Its hashes are verified.</li></ul> |
| RS1: C3 and exit row 5 said "no input" | **Resolved** | `docs/FUZZING.md:83` and `:95` carry the exact fix. |
| RS2: the importer docstring read as if every frame is cut | **Resolved** | `fuzz/import_pcap.py:13-14` carries the exact fix. |
| S1: hosted fuzz smoke job | **Retained as a suggestion** | The hosted runs at this head are `quality` ×2 and `bare-metal` ×2, all completed with success (`receipts/hosted-check-runs.txt`). None of them builds `fuzz/`. The combined commit status is `pending`, with no status contexts. |
| S3: an expiry with no timer armed | **Retained as a suggestion** | The harnesses are unchanged. |
| S14: commit subject `1cb1ca4` cites a "25-word limit" that tsn-c-stack does not define | **Retained as a suggestion** | The subject is still in the history. A squash merge can drop it. |
| S15: the evidence script calls helpers that are not published | **Retained as a suggestion** | `author-r8/receipts/evidence.sh:7,15` runs `$MGMT/.../probe_status.sh`. No `probe_status.sh` is in the published evidence tree (`receipts/evidence-verify.txt`), so its section A cannot be rerun from public material. My P2 and P5 cover the same cases from published scripts. |

## Findings

No BLOCKER, MAJOR or MINOR finding.

### RS1 - RESIDUE - Docs - C6's lead names only child-process signals, but its list now also holds the exits with no writable standard error

- **Where:** `docs/FUZZING.md:100`: "C6, not covered: a signal sent only to a child process of the job is not specified."
  - `:101-106` go on to list other cases outside C2's statuses: SIGKILL, a stop before the handler, host failure and, new in this delta, "Without a writable standard error, a usage error or a stop exits 3."
- **Problem:** C2 (`:91-93`) and the exit table (`:80`, `:83`) give 2 for a usage error and 5 for a stop. The new exception is correct and documented, but it sits under a lead sentence about child-process signals. A reader has to infer that C6 is the list of everything outside C2.
- **Exact fix:** `:100`: "C6, outside C1 to C5: a signal sent only to a child process of the job is not specified."
- **Verification:** text only. P2 already confirms the behaviour `:106` states.

### RS2 - RESIDUE - Docs, RTL (readability) - the list of setup failures omits the cases this delta maps to 3

- **Where:**
  - `docs/FUZZING.md:81`, exit row 3: "A setup failure: the build or seeding failed, or libFuzzer stopped without writing an input."
  - `fuzz/run_job.sh:27`: "3  setup failure (build, seeds, or libFuzzer stopped with no artifact)".
- **Problem:** since this delta, a `FUZZ_WORK` tree that cannot be created and a job log that cannot be written also exit 3. C2's "3 for anything else" (`:93`) covers them, but the two enumerations read as complete.
- **Exact fix:**
  - `:81`: "A setup failure: the `FUZZ_WORK` tree or the job log could not be written, the build or seeding failed, or libFuzzer stopped without writing an input."
  - `run_job.sh:27`: "3  setup failure (work tree or log, build, seeds, or libFuzzer stopped with no artifact)".
- **Verification:** text only.

### RS3 - RESIDUE - Docs - the importer docstring uses "record" in two senses, and one line is left unwrapped

- **Where:**
  - `fuzz/import_pcap.py:13` and `:18` use "record" for a harness input record (`fuzz_record.h`, 255 octets).
  - `:17`, "A record that runs past the end of its file", means a pcap record.
  - `:20`, "repeats are found after the cut. The PDU bodies keep", is a short line in mid-paragraph.
- **Exact fix:**
  - `:17`: "A pcap record that runs past the end of its file is reported, naming the file and the octet offset, and skipped."
  - Rewrap `:17-23` to the paragraph's width.
- **Verification:** text only. The self-test checks the messages, not the docstring.

### Suggestions (do not affect the verdict)

- **S1 (retained):** add a hosted smoke job that configures and builds `fuzz/`, runs `make_seeds` and replays the seeds with `-runs=0`.
- **S3 (retained):** add an operation that delivers an expiry with no timer armed.
- **S14 (retained):** when squash-merging, omit "the documentation's 25-word limit" from the `1cb1ca4` subject.
- **S15 (retained):** publish or inline `probe_status.sh`, so that the author's section A can be rerun from public material.
- **S16 (new):** consider keeping 2 and 5 when the diagnostic cannot be written.
  - Today a failed `echo ... >&2` in `usage`, `stopped_exit` or the inline messages at `run_job.sh:54,61` ends the script with 1, which the guard turns into 3. A stop then reads as a setup failure.
  - `echo ... >&2 || :` in those places would keep each status meaningful whatever standard error is, and C6's `:106` sentence could then go.
  - The current behaviour is documented and probed, so this is a design suggestion only.
- **S17 (new):** the importer's cut report depends on frame order.
  - A 255-octet frame followed by a 265-octet frame with the same first 255 octets gives one seed and no cut report. The reverse order gives the same seed and one report (`receipts/p3_importer.txt`).
  - "repeats are found after the cut" (`import_pcap.py:20`, `docs/FUZZING.md:48`) does imply this, because the long frame is skipped as a repeat. The seeds are identical either way.
  - Saying "a long frame whose cut repeats an earlier record is skipped without a report", and adding that order to the self-test, would remove the doubt.

## Lens ledger (reviewer-owned)

| Lens | State | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | CLEAN | <ul><li>The delta changes no harness, fake port, oracle, seed generator, dictionary or clause citation. The diffstat `7d6b53c..e9900c6` over those paths is empty.</li><li>The oracles and IEEE 1722.1-2021, IEEE 1722-2016 and Milan v1.2 citations reviewed at earlier heads still apply.</li><li>The PR body's clause list matches `docs/FUZZING.md:12-15`.</li><li>My concurrent smoke at the head, one 20 s job per harness: all exit 0, with 0.68 to 1.12 million runs each (`receipts/p4_smoke.txt`).</li><li>The PR body correctly says that no campaign ran at this head.</li></ul> | R973-3 (oracles), R973-8 (delta) | e9900c6 |
| RTL (implementation and readability; no HDL: 0 `.v/.sv/.vhd/.vhdl` files tracked) | CLEAN | <ul><li>`fuzz/run_job.sh` read in full.</li><li>The guard is correct (P1, P2, P5) and has a why-comment at `:33-35` and `:162`. It adds no dead code.</li><li>No lane, round, reviewer or comment-ID label in the delta.</li><li>SPDX and prose headers are present.</li><li>Privacy gate (99 commits, 587 historical blobs, 118 files) and licence gate with its self-test pass (`receipts/gates-privacy-license.txt`).</li><li>RS2 is wording only.</li></ul> | R973-8 | e9900c6 |
| Robustness | CLEAN | <ul><li>P2 at the head:<ul><li>a usage error gives 2, or 3 with standard error closed or full;</li><li>`FUZZ_WORK` inside the checkout gives 2, or 3 with standard error closed;</li><li>a work-tree `mkdir` failure gives 3 (1 on the previous head);</li><li>a broken build directory gives 3;</li><li>SIGTERM while libFuzzer runs gives 5, or 3 with standard error full;</li><li>SIGTERM during the lock wait of setup gives 5, or 3 with standard error full;</li><li>a planted crash gives 1, also with standard error closed;</li><li>no libFuzzer or setup process is left after a stop.</li></ul></li><li>P5: the prior F1 cases E1 and E3 give 3 at the head and 1 at the previous head.</li><li>The author's cases A to E (hash-verified) agree.</li></ul> | R973-8 | e9900c6 |
| Tests | CLEAN | <ul><li>The importer self-test passes.</li><li>The failure classes that R973-7 found unexercised (work tree, log write, unwritable standard error) are now covered by the author's published receipts and by my published, path-argument probes P2 and P5. The prior-head control shows the probes discriminate.</li><li>S15 notes that the author's own helper is not published.</li></ul> | R973-8 | e9900c6 |
| Docs | CLEAN | <ul><li>`docs/FUZZING.md` read in full.</li><li>The `run_job.sh` header and comments.</li><li>The changed `import_pcap.py` docstring.</li><li>The PR body.</li><li>The `CHANGELOG.md:5` exit-status claim, which is now true: a finding is the only 1.</li><li>`README.md` and `docs/VERIFICATION.md` are not in the delta and keep their prior verdict.</li><li>RS1 to RS3 are wording only.</li></ul> | R973-8 | e9900c6 |

## Executed evidence (this round)

Every receipt and probe is listed in `MANIFEST.sha256`.

- Paths are redacted to `PACKET`, `CLONE` and `HOME`.
- Every probe script takes its paths as arguments.
- The probes ran on `git archive` extractions of the exact head, a planted-crash copy of it and a copy carrying the previous head's `run_job.sh`. All of these were under the packet scratch, which is not published.
- Each `FUZZ_WORK` was under the packet scratch.

| Probe | Script | Receipt |
|---|---|---|
| P1: guard semantics | `probes/p1_exit_guard_semantics.sh` | `receipts/p1_exit_guard_semantics.txt` |
| P2: end-to-end exit statuses, stops, planted crash, previous-head control | `probes/p2_run_job_exits.sh REPO SCRATCH` | `receipts/p2_run_job_exits.txt` |
| P3: importer cut-report order | `probes/p3_importer.py IMPORT_PCAP_PY WORKDIR` | `receipts/p3_importer.txt` |
| P4: concurrent smoke, one job per harness | `probes/p4_smoke.sh CHECKOUT FUZZ_WORK SECONDS` | `receipts/p4_smoke.txt` |
| P5: the prior F1 cases at the head and at the previous head | `probes/p5_prior_f1_cases.sh HEAD_TREE PREV_TREE WARM SCRATCH` | `receipts/p5_prior_f1_cases.txt` |
| Importer self-test | `python3 fuzz/import_pcap.py --self-test` | `receipts/importer_selftest.txt` |
| Privacy and licence gates | `scripts/check_privacy.py`, `scripts/check_license.py [--selftest]` | `receipts/gates-privacy-license.txt` |
| Hosted runs at the exact head | read-only API query | `receipts/hosted-check-runs.txt` |
| Published author evidence | sha256 check against `MANIFEST.json` at milan-fpga `2ddab21` | `receipts/evidence-verify.txt` |
| Clone integrity after probes | `git status`, `git write-tree`, gitlinks | `receipts/clone-integrity.txt` |

## Real limits

- **No signature was checked.** The published evidence carries a sha256 manifest (`MANIFEST.json`, 425 entries) and no cryptographic signature. I verified the four `author-r8/` files against their `published_sha256` values. "Signed packet" here therefore means hash-verified only.
- **The author's section A helper is not published (S15).** I reproduced its cases with my own scripts instead of rerunning it.
- **No campaign ran at this head**, by me or by the author. Harness confidence rests on the campaigns at `7d6b53c` and earlier, whose C sources are byte-identical to this head's, plus my 4×20 s smoke.
- **The early-signal window was not hit live.** My check that a SIGTERM before the INT/TERM handler still exits 143 uses bash semantics (P1), not a timed hit inside `run_job.sh:36-105`.
- **Other source gates were not rerun.** I ran no manager source bank, builder, parent, Yosys or hardware bank, and no host or self-hosted CI replay. The hosted `quality` and `bare-metal` runs at this head completed with success. Neither builds `fuzz/`.
- **No hardware proof.** Physical calibration was NOT RUN, and field skips are not hardware proof.

## Pending manager duties

- Build and validate the current-dev merge candidate (source base `bf02d81`, live dev `c4c59cf`) with the builder and native banks at the merge turn, and link those receipts on the PR.
- Own hosted and act acceptance at the merge candidate.
- Carry RS1 to RS3 to the residue checklist.
- Obtain the second independent positive review outside the implementation lane, as CONTRIBUTING requires.

R973-8 FINISHED
