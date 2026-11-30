[R973] NEGATIVE - exact head 7d6b53cde3da34068f2b07d41e8af816db4a5eaa

# Independent review R973-6: tsn-c-stack PR #45 / issue #46

- **Head:** `7d6b53cde3da34068f2b07d41e8af816db4a5eaa`, tree `2f746af2948b0f5f889186983524bcab5a1eb9d8`, in a detached clone. The clone was verified at the end (`receipts/clone-integrity-r6.txt`).
- **Source base:** `bf02d81721f3e497fd8583f142d071e0b301a8cf`.
- **Previously reviewed head:** `fabf364d9c40d2cc6de1bd5ea1f1b1c76416e730` (R973-5).
- **Delta judged:** `fabf364..7d6b53c`, 3 commits, 3 files: `fuzz/run_job.sh` (+19 -30), `fuzz/import_pcap.py` (+10 -9) and `docs/FUZZING.md` (+21 -3). No file under `src/`, `include/` or `tests/` changes. No harness, fake-port, seed-generator or CMake source changes.

## Verdict

**NEGATIVE.** Two MINOR findings are open:
- **F1:** stop clause C7 says that under `timeout` "the job log still records the interruption". When `timeout` fires during setup, the job writes no log line. On a fresh `FUZZ_WORK` it writes no log file at all.
- **F2:** the commit meant to "state what its count counts" leaves two texts saying the importer counts frames:
  - the first line of the `import_captures` docstring;
  - the summary line that the command prints.

  The count is of distinct records. Two different long frames that share their first 255 octets print as "2 distinct control frames" for 3 distinct frames.

The delta closes all four R973-5 findings and both residues (table below). The narrowed stop contract (C1 to C8) agrees with the code in every case I probed and every case in the author's matrix, except C7's log clause. There are also four RESIDUE items and three suggestions.

## Scope (from the issue's frozen acceptance)

Issue #46 has no comments. Its body is the acceptance:
> Fuzz every network receive path (ADP, ACMP, MAAP) under AddressSanitizer and UndefinedBehaviorSanitizer, with fake ports that check each sent frame and port call. Keep the harnesses out of the library build, document how to build, run and reproduce, and give one restartable, time-bounded job per harness so idle cores can run them.

This delta covers the last clause and its documentation:
- the restartable, time-bounded job's stop contract;
- the removal of the checkout guard;
- the importer's naming and count text.

The repository has no `AGENTS.md`. Authorities used:
- `CONTRIBUTING.md` (one-line subjects, neutral labels, privacy gate);
- `docs/FUZZING.md` and `docs/VERIFICATION.md`;
- the PR body;
- the owner's readability rule of 2026-11-29: code and scripts must be pristine and fully documented, and readability and naming defects are real findings;
- the owner's comment rule.

The author's page cites a manager ruling (option b: narrow the stop contract, with no new stop-handling code). That ruling was not available to this review. I judged the narrowed texts against the code on their own terms.

## Prior findings (R973-5 at fabf364), resolved or retained at this head

I read these only after my own pass over the delta and my own probes.

| Prior | State at 7d6b53c | Evidence |
|---|---|---|
| F1: the exit-5 contract covers stops the script does not handle | **Resolved** by narrowing, option (b) | <ul><li>`docs/FUZZING.md:85-101` now states one contract.</li><li>C4: stop by SIGTERM to the script or its group.</li><li>C5: a SIGINT-ignored job may not see a SIGINT.</li><li>C6: a signal to a child is not specified, and a stop before the handler is set gives 128 plus the signal.</li><li>The mechanism detail is out of the table cell (`:83`), and the header line is one line (`fuzz/run_job.sh:29`).</li><li>The author's matrix at this head gives A5 and A6 3, A7 5, and 143 in the first 5 ms, all filed under C6 (`author-r6/receipts/tsn-c-stack/tsn-probe-stops.txt`, hash-verified).</li><li>My S1 and S2 cases give 5 with nothing left behind.</li></ul> |
| F2: a late stop turns 3 into 5 | **Resolved** by narrowing | <ul><li>C3: "the script received SIGTERM or SIGINT before it exited".</li><li>C2 puts 5 before 3, so a late stop giving 5 is the documented status.</li><li>The message no longer says "while libFuzzer ran" (`fuzz/run_job.sh:160`).</li><li>The author's late-stop rerun gives 5 in 10 of 10.</li></ul> |
| F3: the checkout guard refuses a symlinked checkout | **Resolved** by removal | <ul><li>The guard is gone from `prepare` (`fuzz/run_job.sh:75-86`).</li><li>C8 (`docs/FUZZING.md:100-101`) states that the script does not check for one `FUZZ_WORK` per checkout, and why it matters.</li><li>The exit-3 row and the header line no longer mention the guard.</li></ul> |
| F4: `frame` rebound in `import_captures` | **Resolved** | <ul><li>`record = whole[:RECORD_MAX]` (`fuzz/import_pcap.py:122`), and `write_seed` takes `record` (`:99`).</li><li>`frame` now means only the untagged frame.</li><li>The self-test passes (`receipts/probe-importer-count-r6.txt`).</li><li>F2 below covers the count text that this commit also touched.</li></ul> |
| RS1: the PR body omits the head's campaign | **Resolved** | <ul><li>The PR body now lists "at fabf364 … 182 million" and "at 7d6b53c … 269 million".</li><li>`author-r6/receipts/campaign/totals.txt` gives 269,341,693 tsn-c-stack executions at head 7d6b53c, with all 12 tsn-c-stack jobs at rc=0 (48 of 48 overall).</li></ul> |
| RS2: the header lags on one FUZZ_WORK per checkout | **Resolved** | <ul><li>`fuzz/run_job.sh:10` reads "outside the checkout, one per checkout".</li><li>The line-27 text is moot, since the guard is gone.</li></ul> |
| S1: hosted fuzz smoke job | **Retained as a suggestion** | Hosted runs at this head are `quality` × 2 and `bare-metal` × 2 only (`receipts/hosted-check-runs-r6.txt`). |
| S3: stray expiries | **Retained as a suggestion** | Unchanged. |
| S11: stop message order | **Adopted** | `fuzz/run_job.sh:160`: "stopped by a signal, with no artifact; see LOG". |
| S12: stand-in check after F2 | **Moot** | F2 was closed by narrowing, not by a snapshot. |

## Findings

### F1 - MINOR - Docs, Robustness, Tests - C7 says the job log records a `timeout` stop, which is false when it fires during setup

- **Where:** `docs/FUZZING.md:99`, C7: "under timeout, the command exits with timeout's own status 124, and the job log still records the interruption."
- **Code:**
  - The log's first line for a run is written only after setup (`fuzz/run_job.sh:140-141`).
  - A stop during setup reports only to standard error (`:132-133`).
- **Evidence:** `scripts/probe_stops_r6.sh` (`receipts/probe-stops-r6.txt`).

  | Case | Status | Job log | Standard error |
  |---|---|---|---|
  | T1: `timeout 3 run_job.sh adp 2 60` on a fresh `FUZZ_WORK`, during the build | 124 | **no log file at all** | "stopped by a signal during setup, with no artifact" |
  | T2: `timeout 8` while libFuzzer runs | 124 | 1 interruption line | |

  The author's matrix runs `timeout` in the lock wait and the fuzzing phase. It checks the status and leftovers only, not the log clause.
- **Impact:**
  - Under `timeout`, the 124 hides the job's own 5. C7 tells the queue operator that the log tells them what happened.
  - For a job stopped during setup, which on a cold or rebuilt `FUZZ_WORK` can be minutes, there is nothing in the log. An earlier run's log can even be mistaken for this run's.
- **Required outcome:** do either of these:
  - (a) Narrow C7: "… exits with timeout's own status 124. A stop while libFuzzer runs is recorded in the job log, and a stop during setup only on the job's standard error."
  - (b) Have the script append a line to the log for a setup stop. Today the log path is known before setup (`:62`).
- **Verification:**
  - Rerun `scripts/probe_stops_r6.sh SRC WORKROOT`.
  - T1 matches the reworded C7, or, with (b), T1's log holds the setup-stop line.

### F2 - MINOR - Docs, RTL (implementation and readability; there is no HDL) - the importer's count is still called a count of frames in two places

- **Where:**
  - `fuzz/import_pcap.py:108`: "return how many frames were written."
  - `fuzz/import_pcap.py:293`: `print(f"import_pcap: {count} distinct control frames written")`.
  - Related, not in this delta: the module docstring at `:13-14`, "Each distinct frame is written as a one-record seed".
- **Authority:**
  - Commit 195bef2's subject: "state what its count counts".
  - Its own docstring body (`:110-112`): "the count is that of distinct records".
  - The owner's readability rule.
- **Evidence:** `scripts/probe_importer_count_r6.py` (`receipts/probe-importer-count-r6.txt`).
  - The input is one ADP frame and two 300-octet MAAP frames that differ only in their last octet.
  - The command printed "import_pcap: 2 distinct control frames written".
  - The capture held 3 distinct control frames, which gave 2 distinct records and 3 seed files.
- **Impact:**
  - The docstring contradicts itself in three lines.
  - The command's one-line summary misstates what it wrote whenever a long frame is cut. That is the case the cut report exists for.
- **Required outcome:** say "records" in all three places. For example:
  - `:108`: "return how many distinct records were written";
  - `:293`: "import_pcap: {count} distinct control records written";
  - `:13-14`: "Each distinct record, a frame cut to one record's 255 octets, is written as a one-record seed".
- **Verification:**
  - Reading the code.
  - The self-test passes.
  - `scripts/probe_importer_count_r6.py` prints "records".

### RS1 - RESIDUE - Docs - "Stops" is a pseudo-heading that is referenced as a section

`docs/FUZZING.md:85` is a paragraph starting "Stops.". `:83` and `fuzz/run_job.sh:29` and `:88` refer to it as "Stops", but a link cannot reach it.

Exact fix:
- Replace `:85` with the heading `### Stops` followed by "This is the whole contract for stopping a job:".
- Make `:83` read "A stop, as defined under [Stops](#stops), with no input from this run."

### RS2 - RESIDUE - Docs - C2 ends on a bare "and 3"

`docs/FUZZING.md:90`: "Otherwise it is 5 for a stop, and 3."

Exact fix: "Otherwise it is 5 for a stop, and 3 for anything else."

### RS3 - RESIDUE - Docs - C3's second sentence reads as a promise

`docs/FUZZING.md:92`: "In either case, this run wrote no input." This reads as if a stop guarantees that no input was written. In fact C2 gives 1 or 4 when one was.

Exact fix: "Either is a stop only when this run wrote no input; with an input, C2 gives 1 or 4."

### RS4 - RESIDUE - RTL (readability) - the set -m sentence is stated twice, and one comment line overruns its block

- `fuzz/run_job.sh:126`, "Job control (set -m) starts the setup step in a process group of its own.", repeats `:89-91`.
- `:88` is 83 columns wide, while the rest of the block wraps at 78.

Exact fix:
- Delete the comment at `:126`.
- Rewrap `:88-94` to the block's width.

### Suggestions (do not affect the verdict)

- **S1 (retained):** add a hosted smoke job that configures and builds `fuzz/`, runs `make_seeds` and replays the seeds with `-runs=0`.
- **S3 (retained):** add an operation that delivers an expiry with no timer armed.
- **S13:** C6 could add that a SIGKILL to the script leaves the step that is running to finish on its own. That is a build holding the lock, or libFuzzer running until its time ends. Then C1's "loses only its own time" has its one caveat stated.

## Lens ledger (reviewer-owned)

| Lens | State | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | CLEAN | <ul><li>The delta changes no harness, fake port, oracle, seed generator or dictionary.</li><li>The oracle values and clause citations reviewed at earlier heads still apply.</li><li>The PR body's clause list matches `docs/FUZZING.md:12-15`.</li><li>The author's 10-minute campaign at this head: 12 tsn-c-stack jobs at rc=0, 0 artifacts, 269,341,693 executions (hash-verified receipts).</li></ul> | R973-3 (oracles), R973-6 (delta) | 7d6b53c |
| RTL (implementation and readability; no HDL) | UNCLEAN (F2) | <ul><li>`fuzz/run_job.sh` and `fuzz/import_pcap.py` read in full at the head.</li><li>Guard removal and the `stopped_exit` refactor: correct, no dead code left.</li><li>Headers and why-comments present.</li><li>No lane, round, reviewer or comment-ID label in the added lines (grep of the base..head diff).</li><li>3 one-line commit subjects, no body.</li><li>Licence and privacy gates pass, privacy over 93 commits (`receipts/gates-privacy-license-r6.txt`).</li><li>RS4 is wording only.</li></ul> | R973-6 | 7d6b53c |
| Robustness | UNCLEAN (F1) | <ul><li>My probes: T1, T2, S1 (SIGTERM to the script during a cold build: 5, 0 processes at exit and 1 s later) and S2 (SIGTERM to the group while fuzzing: 5, 0 left, interruption logged).</li><li>The author's 27-row matrix at this head, read clause by clause against C1 to C8: every row agrees.</li><li>The author's classification rerun: crash 1, timeout 4, none 3, ok 0.</li></ul> | R973-6 | 7d6b53c |
| Tests | UNCLEAN (F1) | <ul><li>Importer self-test passes.</li><li>The author's six importer plants are caught after the rename (`author-r6/receipts/tsn-c-stack/tsn-probe-importer.txt`, `scripts/probe_importer_record.diff`).</li><li>The published `timeout` cases do not check C7's log clause, so F1 went undetected.</li></ul> | R973-6 | 7d6b53c |
| Docs | UNCLEAN (F1, F2) | <ul><li>`docs/FUZZING.md` read in full.</li><li>`fuzz/run_job.sh` and `fuzz/import_pcap.py` headers and docstrings.</li><li>PR body.</li><li>`README.md`, `CHANGELOG.md` and `docs/VERIFICATION.md` are not in the delta and keep their prior verdict.</li><li>RS1 to RS3 are wording only.</li></ul> | R973-6 | 7d6b53c |

## Executed evidence (this round)

Every file is listed in `MANIFEST.sha256`. Paths are redacted to `PACKET` and `SCRATCH`, and every script takes its paths as arguments. The probes ran on an exact-head extraction, byte-identical to the clone (`diff -r`), with each `FUZZ_WORK` under the packet scratch.

- `receipts/toolchain-r6.txt`: the tool versions.
  - clang 23.1.5 and CMake 4.5.1;
  - Bash 5.3.20 and Python 3.14.10;
  - flock 2.42.4 and timeout 9.12.
- `receipts/probe-stops-r6.txt` (`scripts/probe_stops_r6.sh`):
  - a warm build exits 0;
  - T1 and T2 cover F1;
  - S1 and S2 check C4.
- `receipts/probe-importer-count-r6.txt` (`scripts/probe_importer_count_r6.py`): covers F2, and the self-test passes (rc=0).
- `receipts/gates-privacy-license-r6.txt`: privacy (93 commits), privacy self-test and licence, all rc=0, run in a disposable clone.
- `receipts/hosted-check-runs-r6.txt`: 4 check runs at the exact head, all success. No hosted context builds or runs `fuzz/`.
- `receipts/evidence-manifest-check-r6.txt`: all 26 `author-r6/` files match their published SHA-256 values in `review-evidence/tsnfuzz-r1/MANIFEST.json` at milan-fpga `9c08e07b`. The hosting service reports that evidence commit as unsigned.
- `receipts/clone-integrity-r6.txt`: the clone at the head after all probes.
  - The index tree equals the head tree.
  - The status is empty, including ignored files.
  - All 118 tracked blobs hash to their index entries, with their modes.
  - The base and the head have no gitlinks, so no submodule gitlink is required.

## Real limits

- **Evidence signing:** the evidence packet is content-hashed, not signed. Only its hashes were verified.
- **Campaign:** no campaign ran in this review. The 10-minute campaign at this head is the author's receipt.
- **Library gates:** none ran here, because the delta touches no library file.
  - The author's gate receipt shows the 7 gates that need the pinned `clang-18` failing, as at base, on a host without it.
  - Those 7 gates read only `src/`, `include/`, `tests/` and `examples/`, which no commit of this PR touches (diffstat base..head).
- **Manager ruling:** the ruling the author cites was not available to this review.
- **Manager source bank:** none ran at this head, and none is claimed.
- **Hardware:** physical calibration was NOT RUN, and field skips are not hardware proof.

## Pending manager duties

- Build and validate the current-dev merge candidate at the merge turn (builder and native banks; base bf02d81, live dev c4c59cfd), and link its receipts on the PR.
- Own hosted and act acceptance.
- Carry RS1 to RS4 to the residue checklist.
- Decide S1 (a hosted fuzz smoke job).
- Merging still needs a second independent positive review.

R973-6 FINISHED
