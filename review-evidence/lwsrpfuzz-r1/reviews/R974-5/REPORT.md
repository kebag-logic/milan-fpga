[R974] NEGATIVE - exact head 9f5412933d315c8a287ab0c88acf50c81052c85d

# R974-5 independent review: kebag-logic/lwSRP#24 / PR #23

- Exact head `9f5412933d315c8a287ab0c88acf50c81052c85d`, tree `4d8fed8258e3e4c1413e5b4568c3d15206868d97`, source base `e27b34c9231abaa862bdb73f807238b330aa4c51`.
- Previously reviewed head: `1086c696f9e23eb42a2db3b46da738a0d4ee1123` (R974-4).
- Delta: 5 commits, 4 files: `fuzz/run_job.sh`, `fuzz/import_pcap.py`, `fuzz/make_seeds.c` and `doc/fuzzing.md`.

## Verdict

NEGATIVE: four MINOR findings are open.

- **F1.** A stop sent to the running setup step ends the job with 3, not the promised 5.
- **F2.** A job that started with SIGINT ignored loses a SIGINT sent to its group during setup, and then fuzzes for its whole time.
- **F3.** The new checkout guard wrongly refuses the same checkout when its build was configured through a symlinked path, which the doc's own commands can produce. It also covers less than "a FUZZ_WORK built from another checkout".
- **F4.** The PR body still gives the campaign from the previous head (a regression of R974-3 N3).

All four R974-4 findings (F1 to F4) and RS1 are resolved at this head. Two residue items and some suggestions are listed below.

## Scope reconstructed from the issue

The issue body is the frozen acceptance. There are no issue comments, and the PR comments are review-start notices and reviews.

1. Fuzz the MRPDU parser and the MSRP, MVRP and MMRP receive paths (IEEE 802.1Q-2018 clauses 10.8, 11.2 and 35.2).
2. Use AddressSanitizer and UndefinedBehaviorSanitizer, in both option sets.
3. Keep the harnesses out of the library build.
4. Document how to build, run and reproduce.
5. Give one restartable, time-bounded job per harness, so that idle cores can run them.

`CONTRIBUTING.md` adds these rules:

- commit subjects are one line, with no body;
- each sentence has 25 words or fewer, and references are links;
- exit codes and failures are recorded in the pull request.

There is no `AGENTS.md`. The repository has no HDL, so the RTL lens is applied as the implementation lens. The scoped Verilator was not needed.

## Findings

### F1 MINOR: a stop sent to the running setup step exits 3, not 5

- **Lenses:** Robustness, RTL (implementation), Tests, Docs.
- **Location:**
  - `fuzz/run_job.sh:35-37` (exit 5 "may be sent to this script, its process group or the step running now, during setup or while libFuzzer runs; the trap below ends that step either way");
  - `fuzz/run_job.sh:112-113` (the same claim);
  - `fuzz/run_job.sh:157-161` (only `$stopped` is tested, and any other non-zero status goes to `setup_failed`);
  - `doc/fuzzing.md:120` (exit 5 row: "the script, its group or the running step ... during setup or fuzzing").
- **Authority/evidence:** `scripts/stop_probes.sh` gave `receipts/stop-probes.txt`. A SIGTERM sent to the setup step's process group gives `exit 3; ... setup failed: build or seeding of default-mrpdu, status 143` (case 8). A SIGINT sent there gives status 130 and exit 3 (case 8b). The trap never runs, because the script itself was not signalled. The same stop sent to libFuzzer alone gives 5 (case 5), because libFuzzer exits 72.
- **Impact:** the delta's new contract names "the step running now ... during setup". A process manager, an operator or a tool that ends the build sees 3. The table says 3 means "a setup failure", so a deliberate stop is triaged as a broken build. The setup-window cases that the author's `lw-signals.txt` runs (TERM to the script, INT to the group) do not cover this case.
- **Required outcome:** do one of these.
  - (a) Classify a setup step that ended with 128+SIGINT or 128+SIGTERM as a stop: exit 5, with "stopped by a signal during setup".
  - (b) Narrow `run_job.sh:35-37`, `:112-113` and `doc/fuzzing.md:120` so that, during setup, only a stop to the script or its group gives 5. Name libFuzzer as the only step that may be signalled directly.
- **Verification:** run `scripts/stop_probes.sh CHECKOUT FUZZ_WORK`. With (a), cases 8 and 8b give exit 5. With (b), they match the narrowed text. Every other case keeps its current result.

### F2 MINOR: a group SIGINT during setup is lost when the job started with SIGINT ignored

- **Lenses:** Robustness, RTL (implementation), Tests, Docs.
- **Location:**
  - `fuzz/run_job.sh:112-113` ("A SIGTERM or SIGINT, sent to this script, its process group or the step running now, ends the job with exit 5 at any point");
  - `fuzz/run_job.sh:35-37`;
  - `doc/fuzzing.md:123-124`. These lines state the script-alone case and the libFuzzer case, but not the setup case.
- **Authority/evidence:**
  - Bash cannot trap a signal that was ignored on entry. Setup runs in a process group of its own (`:152-155`), so a SIGINT to the script's group never reaches it, and libFuzzer has not started yet.
  - `receipts/stop-probes.txt` case 9: the job was started with `env --ignore-signal=INT`, and a SIGINT was sent to its group while setup waited for the lock. libFuzzer then started once the lock was released, and a SIGTERM was needed to end the job.
  - `receipts/stop-probes-run1-launcher-ignored-SIGINT.txt`: there, the probe started each job as a non-interactive shell's background job, the launch mode that `doc/fuzzing.md:123` names. "setup, INT to group" gave `exit 0`, after the job's full 60 s.
  - Commit `9f54129` targets exactly this inherited-ignore case, but only for the libFuzzer phase.
- **Impact:** an idle-core queue is typically a non-interactive shell that starts jobs in the background. If it stops a job with a group SIGINT during the build, the stop is dropped silently. The job then holds a core for up to 20 minutes and reports 0. The header's "at any point" claim is false for this mode.
- **Required outcome:** do one of these.
  - (a) Stop depending on the inherited disposition. For example, re-exec once through `env --default-signal=INT` (GNU coreutils, already a listed prerequisite), guarded by an environment variable, so that the trap can catch SIGINT.
  - (b) State in the `run_job.sh` header and at `doc/fuzzing.md:123-124` that such a job ignores a SIGINT sent to its group until libFuzzer starts, and that SIGTERM must be used to stop it during setup.
- **Verification:** `scripts/stop_probes.sh` case 9. With (a), it gives exit 5 and no libFuzzer starts. With (b), the text matches the observed behaviour. Cases 1 to 7 are unchanged.

### F3 MINOR: the checkout guard refuses the same checkout reached through a symlink, and is scoped per build, not per FUZZ_WORK

- **Lenses:** Robustness, RTL (implementation), Tests, Docs.
- **Location:**
  - `fuzz/run_job.sh:94-100`: a string match of `CMAKE_HOME_DIRECTORY:INTERNAL=$source_dir`, where `source_dir` is physical (`:68`);
  - `doc/fuzzing.md:62-69` (the manual build commands, into the same `$FUZZ_WORK/build-default`);
  - `doc/fuzzing.md:118` (exit 3 row: "a FUZZ_WORK built from another checkout").
- **Authority/evidence:** `scripts/checkout_guard_probe.sh` gave `receipts/checkout-guard-probes.txt`.
  - CMake stores the path as given. A relative `-S fuzz`, run from the repository root entered through a symlink, stores the symlinked path (case 4). So does an absolute symlinked `-S` (case 3).
  - In both cases the same checkout's `run_job.sh` then refuses the build: "configured from another checkout", exit 3.
  - The script already says that symlinked checkout paths happen (`:66-67`).
  - A second checkout running an option set that FUZZ_WORK has not built yet is accepted (case 2, exit 0). It shares `seeds/` and `corpus/` with the first checkout. Case 1 shows that the guard does refuse a real other checkout.
- **Impact:** a user who follows the doc from a symlinked path gets a false refusal and must delete the build. The doc row and the instruction "one per checkout" promise more than the guard checks, so a shared FUZZ_WORK can still mix two checkouts' seeds without a word.
- **Required outcome:**
  - Compare physical paths. For example, resolve the cached value with `realpath -m` or `cd ... && pwd -P` before comparing.
  - Then either record the checkout once per FUZZ_WORK and check that, or word `doc/fuzzing.md:118` and the comment at `run_job.sh:94-95` as per option-set build.
- **Verification:** rerun `scripts/checkout_guard_probe.sh CHECKOUT SCRATCH`. Cases 3 and 4 give exit 0, and case 1 still gives 3. Case 2 gives 3, or matches the reworded text.

### F4 MINOR: the PR body gives the previous head's campaign

- **Lenses:** Tests, Docs.
- **Location:** the PR #23 body: "Campaign at 1086c69: 10 minutes for each of the twelve configurations ... 451.5 million executions".
- **Authority/evidence:**
  - `CONTRIBUTING.md` (record exit codes and failures in the pull request). This is the cause of R974-3 N3, which was RESOLVED at R974-4 and has now reappeared.
  - The published round-5 campaign at this head is `author-r5/receipts/campaign-totals.txt`, heads line `... 9f5412933d...`. It has 12 lwSRP rows that sum to 636,359,645 executions, and 36 of 36 lwSRP jobs are rc=0 (`receipts/evidence-verification.txt`).
- **Impact:** the PR's own run-time evidence is for a head without this round's stop handling and guard, which are the delta's riskiest code.
- **Required outcome:** after the fix round, give the campaign at the final head in the PR body, with its exit statuses.
- **Verification:** the PR body names the final head, and its figures match that head's published campaign receipt.

### RESIDUE (wording only; does not affect the verdict)

- **RS1** `fuzz/import_pcap.py:15-21`: the docstring is wrapped raggedly, with a short line "are found after the cut. A record that". Exact fix: rewrap the paragraph to the file's width: "...An MRPDU longer than a record's / 65535 octets is cut, and the cut is reported once, with its length; repeats / are found after the cut. A record that runs past the end of its file is / reported, naming the file and the octet offset, and skipped. The PDUs keep / ...".
- **RS2** `fuzz/import_pcap.py:99-100`: "the count is that of distinct seeds" is wrong by a factor of two, because each counted record is written as two seeds. Exact fix: "An MRPDU is cut to one record before repeats are found, so a repeated record is skipped and the count is that of distinct records, each written as two seeds."

### Suggestions (do not affect the verdict)

- **S1 (new)** `fuzz/import_pcap.py:273`: the message "N distinct MRPDUs written" counts distinct cut records. Two MRPDUs that share their first 65535 octets count once. Consider "distinct MRPDU records written".
- **S2 (new, tests)** Add the F1 and F2 cases to the author's signal probe: a signal sent to the setup step itself, and a SIGINT-ignored job stopped by a group SIGINT during setup. Then the setup contract is covered as stated.
- **S3 (carried, R974-4 S4)** `doc/fuzzing.md:147`: there is still no record decoder for "Decode the records".
- **S4 (carried, R974-4 S5)** `fuzz/run_job.sh:90-91`: the comment says every build writes the same seeds, but not why the seed PDUs do not depend on the options.
- **S5 (carried, R974-4 S6, evidence only)** `author-r5/REVIEW-READY.md:8,55` points at `receipts/round5/...`. The published tree holds `author-r5/receipts/...`.
- **S6 (carried, R974-4 S7)** `fuzz/run_job.sh:173,185`: the test for 72 still relies on libFuzzer's default `-interrupt_exitcode`. Consider passing `-interrupt_exitcode=72`.

## Prior public findings, resolved or retained at this head

I read these only after my own pass over the delta and after my probes.

| ID | Status at 9f54129 | Evidence at cause |
| --- | --- | --- |
| R974-4 F1, exit 5 does not hold for a stop during setup | RESOLVED for its stated cases; the broadened claim is new F1 and F2 | The trap is installed before setup (`run_job.sh:121-123`), and setup runs in its own process group (`:152-156`). `receipts/stop-probes.txt`: TERM to the script during setup gives 5 (case 6), INT to the group gives 5 (case 7), and nothing is left alive. The author's `lw-signals.txt` term-setup and int-group-setup cases also give rc=5. |
| R974-4 F2, false SIGINT reason in the trap comment | RESOLVED | `run_job.sh:112-120` no longer claims that libFuzzer ignores SIGINT. Case 4 (a SIGINT-ignored job, INT to its group) gives 5, so libFuzzer catches SIGINT over the inherited ignore. |
| R974-4 F3, dead `stopping=false` | RESOLVED | `stopped` is initialised once, where the trap is installed (`:122`). `interrupted` is reset in each wait pass and read there (`:129-132`). I found no dead assignment in the delta. |
| R974-4 F4, trailing slash in the refused-path message | RESOLVED | `make_seeds.c:58-59`. `receipts/make-seeds-path.txt`: for a 4091-character output directory, the message ends `.../mrpdu`, with no slash, and rc=1. |
| R974-4 RS1, timeout sentence | RESOLVED | `doc/fuzzing.md:126` uses the exact fix. |
| R974-4 S1, importer cut boundary | ADOPTED | `import_pcap.py:212-213`. My `>=` mutant is killed (`receipts/importer-mutants.txt`). |
| R974-4 S2, repeats found before the cut | ADOPTED | `import_pcap.py:106-110`. My old-order mutant is killed, and so are the report-once, length and cut-size mutants (6 of 6 killed). |
| R974-4 S3, a FUZZ_WORK used by two checkouts | ADOPTED, with a defect | The guard is at `run_job.sh:94-100`. Its precision is new F3. |
| R974-4 S4 to S7 | S4, S5 and S7 not adopted; S6 recurs at this round | Carried as S3 to S6. |
| R974-3 N3, PR campaign from the previous head | REGRESSED | New F4. |
| R974-1 to R974-3, all other findings | RESOLVED at earlier rounds | The delta reworked the path from libFuzzer's status to the exit status. `receipts/planted-crash.txt`: a planted crash still gives 1, with run-named `crash-` inputs, and a clean run beside those inputs gives 0. The other causes are untouched. |

## Lens results (delta-focused, with artifact-specific evidence)

- **Conformance: CLEAN.**
  - The issue acceptance still holds at this head.
  - ASan and UBSan with `-fno-sanitize-recover=all` are set at `fuzz/CMakeLists.txt:39-41`.
  - All three option sets build and run through the head's `run_job.sh` (`receipts/prebuild.txt`, `receipts/smoke-12-configs.txt`: 12 of 12 exit 0, with 0 artifacts).
  - No file outside `fuzz/`, `doc/` and `CHANGELOG.md` changed (`receipts/delta-scans.txt`).
  - `fuzz/fuzz-jobs.txt` still lists one 20-minute job per harness and option set.
  - The importer's Table 10-2 EtherTypes are unchanged, and the self-test passes.
- **RTL (implementation): UNCLEAN (F1, F2, F3).**
  - Otherwise sound. `set -m` does not move the script out of its caller's process group, and it does not stop the script in a terminal's background (`receipts/pgid-probe.txt`). libFuzzer stays in the script's group, and setup runs in its own group.
  - `track_step` signals a step that starts after a stop.
  - The make_seeds message branches as its `snprintf` does.
- **Robustness: UNCLEAN (F1, F2, F3).**
  - Every stop while libFuzzer runs gives 5 and leaves nothing alive: TERM or INT to the script, INT to the group, the SIGINT-ignored group case, and TERM to libFuzzer (`receipts/stop-probes.txt`, cases 1 to 5).
  - A stop to the script or its group during setup gives 5 (cases 6 and 7).
- **Tests: UNCLEAN (F1, F2, F3, F4).**
  - The new setup-window and guard claims have untested cases, and those cases fail. The PR's campaign is from the previous head.
  - Positive evidence:
    - the importer self-test gives rc=0, and 6 of 6 of my mutants are killed;
    - the planted-crash probe behaves correctly;
    - my 45-second smoke of all 12 configurations exits 0;
    - the author's round-5 campaign at this head has 36 of 36 lwSRP jobs at rc=0;
    - the author's 19 lwSRP gates are rc=0 (`author-r5/receipts/gates-lwsrp/gates.txt`).
- **Docs: UNCLEAN (F1, F2, F3, F4).**
  - Local doc checks at this head (`receipts/doc-checks.txt`): sentences rc=0 (1429, 0 over the limit); references rc=0 (0 unlinked); reference self-test 79 of 79; local links rc=0 (476 links, 0 failures).
  - No added line names a bench lane, a lane, a review round, a reviewer ID or an issue-comment ID. The scan's two hits are the word "background" (`receipts/delta-scans.txt`).
  - All 24 commit messages are one line each.
  - RS1 and RS2 are residue only.

## Reviewer-owned ledger

| Lens | CLEAN/UNCLEAN | Examined artifacts | Covering round | Exact head |
| --- | --- | --- | --- | --- |
| Conformance | CLEAN | issue #24 body; `CONTRIBUTING.md`; `fuzz/CMakeLists.txt`; `fuzz/fuzz-jobs.txt`; `fuzz/import_pcap.py` tables; diff file list; prebuild and 12-configuration smoke receipts | R974-5 | 9f5412933d315c8a287ab0c88acf50c81052c85d |
| RTL (implementation) | UNCLEAN (F1, F2, F3) | `fuzz/run_job.sh` (whole file, delta in full); `fuzz/import_pcap.py` (whole file); `fuzz/make_seeds.c:1-80`; driver and record headers skimmed; stop, process-group, guard, path and planted-crash probes | R974-5 | 9f5412933d315c8a287ab0c88acf50c81052c85d |
| Robustness | UNCLEAN (F1, F2, F3) | `receipts/stop-probes*.txt`, `checkout-guard-probes.txt`, `pgid-probe.txt`, `make-seeds-path.txt`, `planted-crash.txt` | R974-5 | 9f5412933d315c8a287ab0c88acf50c81052c85d |
| Tests | UNCLEAN (F1, F2, F3, F4) | importer self-test and `importer-mutants.txt`; `smoke-12-configs.txt`; author-r5 campaign, gate and signal receipts, checked against the manifest | R974-5 | 9f5412933d315c8a287ab0c88acf50c81052c85d |
| Docs | UNCLEAN (F1, F2, F3, F4) | `doc/fuzzing.md` (whole); script and module headers in the delta; PR body; `doc-checks.txt`; `delta-scans.txt` | R974-5 | 9f5412933d315c8a287ab0c88acf50c81052c85d |

## Evidence I executed

All receipts are under `receipts/`, and the scripts that produced them are under `scripts/`. All are listed in `MANIFEST.sha256`.

- `stop_probes.sh`: 12 stop cases against the head's `run_job.sh`. `stop-probes.txt` is the run with SIGINT set explicitly. `stop-probes-run1-launcher-ignored-SIGINT.txt` is the first run, in which every job inherited SIGINT ignored; it is annotated.
- `pgid_probe.sh`: how `set -m` acts in a non-interactive script, with and without a terminal.
- `checkout_guard_probe.sh`: the four guard cases.
- `importer_mutants.sh`: the unmodified self-test plus 6 mutants of the delta's cut and report rules, run on copies.
- `planted_crash_probe.sh`: exit 1 for a planted finding, and 0 for a clean run beside it, on a scratch clone.
- The 12-configuration 45-second smoke, the make_seeds long-path probe, the local doc checks, the delta scans, the hosted-check read and the evidence verification were inline commands. Each receipt states what it ran.
- Evidence verification (`evidence-verification.txt`):
  - all 55 `author-r5/` files of milan-fpga `a672cf95` match `MANIFEST.json` `published_sha256`, with 0 missing and 0 unlisted;
  - the evidence commit is unsigned;
  - the campaign heads line names this head.
- Clone state after the probes (`clone-state.txt`): HEAD and the index tree equal the exact head and tree. `git status --ignored` is empty. File modes are 87 × 100644 and 3 × 100755. There are no submodule gitlinks and no `.gitmodules`.

## Real limits

- No manager source bank ran at this head, and I claim none. Source-head execution evidence is the author's published round-5 receipts, plus my own focused probes. I did not build the final current-dev candidate (base `e27b34c9`, live dev `c4c59cfd`).
- There is no exact-head hosted evidence: 0 check runs, and the combined status is pending with 0 contexts (`hosted-checks.txt`). Hosted and act acceptance belong to the manager.
- The evidence packet and its commit are unsigned. I verified the content against the manifest hashes only.
- My fuzz runs were 45 seconds per configuration, as a spot check. The author's 10-minute campaign, with three workers per configuration, is the run-time evidence.
- The signal and process-group probes used one host: Bash 5.3.20, util-linux `flock`, CMake 4.5.1 and Clang 23.1.5. Other Bash or CMake versions were not tried. Unrelated fuzz jobs were running on the host at the same time.
- I did not run the full parent, PP, gPTP, Yosys or builder banks, Docker/act or hardware. Physical calibration was NOT RUN. Field skips are not hardware proof.

## Pending manager duties

- Carry RS1 and RS2 to the residue checklist.
- After the author's fix round, have the next round rerun `scripts/stop_probes.sh` (cases 8, 8b and 9) and `scripts/checkout_guard_probe.sh`, and check that the PR body gives the final head's campaign.
- Build and validate the current-dev merge candidate (builder and native banks), and link its receipts on the PR.
- Secure the second independent review and the rest of the full completion bar before merge.

R974-5 FINISHED
