[R974] NEGATIVE - exact head 1086c696f9e23eb42a2db3b46da738a0d4ee1123

# R974-4 independent review: kebag-logic/lwSRP#24 / PR #23

- Exact head: `1086c696f9e23eb42a2db3b46da738a0d4ee1123`, tree `a8cf2e85a88ab9bcc97492e2b5d7a1371cf791d8`.
- Source base: `e27b34c9231abaa862bdb73f807238b330aa4c51`. Previously reviewed head (R974-3): `6dc02c225d0b21f5dd195a03ce5c1757d4f3df20`.
- Delta judged: `6dc02c2..1086c69`, four commits. They touch `fuzz/run_job.sh`, `fuzz/make_seeds.c`, `fuzz/import_pcap.py`, `fuzz/mrp_driver.h` and `doc/fuzzing.md`. No file under `src/` or `tests/` changes.
- Evidence: `milan-fpga@a4bcbf42`, `review-evidence/lwsrpfuzz-r1/author-r4`. My own receipts are under `receipts/`, and my scripts are under `scripts/`.

## Verdict

NEGATIVE. The delta resolves all four R974-3 findings at their stated cases, and all three residue items. Four new MINOR findings remain:

- **F1.** The new exit status 5 is promised for any SIGTERM or SIGINT to the script. A stop during the build or seeding step still ends the job with 143 or 130.
- **F2.** The trap's why-comment says libFuzzer, as a background job, ignores SIGINT. libFuzzer catches SIGINT.
- **F3.** `fuzz/run_job.sh:139` sets `stopping=false` before anything can read it.
- **F4.** For a directory, the new refused-path message names a path with a trailing slash. That is not the path that was refused.

## Scope reconstructed from the issue

The body of issue #24 is the only scope statement. The issue has no comments.

- Fuzz the MRPDU parser and the MSRP, MVRP and MMRP receive paths (IEEE 802.1Q-2018 clauses 10.8, 11.2 and 35.2).
- Run them under AddressSanitizer and UndefinedBehaviorSanitizer, in both option sets.
- Keep the harnesses out of the library build.
- Document how to build, run and reproduce.
- Give one restartable, time-bounded job per harness, so that idle cores can run them.

R974-1 F2 settled "both option sets" as default and milan-scale, with end-station added. The delta changes no scope item. It changes the job script's stop handling, the seed path limit, the importer's reports and self-test, one header comment and the guide.

## Findings

### F1 MINOR: exit status 5 does not hold for a stop during the job's setup step

- **Lenses:** Robustness, RTL (implementation lens), Tests, Docs.
- **Location:**
  - The claims: `fuzz/run_job.sh:35-36` ("5 a SIGTERM or SIGINT stopped the job, with no artifact: sent to this script, its process group or libFuzzer") and `doc/fuzzing.md:119`. Also `doc/fuzzing.md:121` ("The script forwards a stop it receives to libFuzzer, so no libFuzzer outlives the job").
  - The cause: `fuzz/run_job.sh:104-108` runs the build and seeding step with no trap. The trap is installed only at `:140`, after libFuzzer has been started at `:136-138`.
- **Authority/evidence:** `scripts/probe_signals.sh` gave `receipts/probe-signals.txt`. Each job ran in its own session with default signal dispositions.
  - While libFuzzer runs, all six ways of stopping give rc=5, with the documented message, and no libFuzzer survives. The six are SIGTERM and SIGINT, each to the script, to its process group and to libFuzzer. That part of the delta is verified.
  - **term-setup:** SIGTERM to the script while it waits for the build lock gives **rc=143**, with nothing on standard error. The `flock` and the `prepare` subshell are left behind ("flock waiters left behind: 1"). They take the lock later and run the build and seeding step after the job has ended.
  - **int-group-setup:** SIGINT to the process group in the same window gives **rc=130**, with nothing on standard error.
  - The window is real. Each job waits on the shared lock while other jobs build, and a cold build of an option set runs inside it. A queue stopping many jobs at once hits it.
  - The author's signal receipt (`author-r4/receipts/lwSRP/probe-run-job.txt`) signals only while libFuzzer runs.
  - A smaller window of the same kind: a signal between the start of libFuzzer at `:136` and the trap at `:140` ends the script with the default action, and libFuzzer keeps running. This contradicts `doc/fuzzing.md:121`.
- **Impact:** the header and the exit table promise 5 for "a SIGTERM or SIGINT to the script". A queue that stops a job during setup sees 143 or 130 instead. Neither is in the table, and standard error explains nothing. For a stop sent to the script alone, an orphaned build keeps running under the lock. This is the R974-3 N1 contract, now broadened by the delta to cover a window it does not handle.
- **Required outcome:** do one of these.
  - (a) Handle the stop for the whole job. Install the INT and TERM trap before the setup step, and before starting libFuzzer. While setup runs, the trap should end the `prepare` subshell (for example, run it in the background, then wait in the same loop) and exit 5. Afterwards, it forwards to libFuzzer as now.
  - (b) Or narrow `run_job.sh:35-36` and `doc/fuzzing.md:119,121` to "while libFuzzer runs". State that a stop during the build or seeding step ends the script with 128 plus the signal number. Also state that a stop sent to the script alone lets that step finish under the lock.
- **Verification:** rerun `scripts/probe_signals.sh CHECKOUT FUZZ_WORK` against a warmed FUZZ_WORK. With (a), term-setup and int-group-setup give rc=5 and leave 0 flock waiters. With (b), they match the narrowed text. In both cases the six libFuzzer-phase cases stay rc=5, with no libFuzzer left alive. `scripts/probe_planted_crash.sh` must still give 1 for the planted crash, then 0 for the clean run.

### F2 MINOR: the trap's why-comment gives a reason that does not hold for libFuzzer

- **Lenses:** Docs, Robustness.
- **Location:** `fuzz/run_job.sh:133-135`: "The trap forwards SIGTERM, since a background job of a non-interactive shell ignores SIGINT."
- **Authority/evidence:** owner rule 2026-11-29 (a why-comment must be accurate and carry no cognitive load). See also the comment rule: source comments state behaviour and its reason. `scripts/probe_fuzzer_sigint.sh` gave `receipts/probe-fuzzer-sigint.txt`. A libFuzzer that `run_job.sh` started in the background reads `SigIgn: SIGINT 0`, `SigCgt: SIGINT 1 SIGTERM 1`. SIGINT sent to it alone ends the job with rc=5 (also `probe-signals.txt`, int-fuzzer). libFuzzer installs its own SIGINT handler over the inherited ignore (`-handle_int`). So forwarding SIGINT would work as well, and the stated reason is false for this child.
- **Impact:** a maintainer who trusts the comment believes SIGINT cannot reach libFuzzer. They may then misread the int-group behaviour (libFuzzer gets the terminal's SIGINT directly), or "fix" a non-problem. This is a factual claim about the script's behaviour, not wording only.
- **Required outcome:** state the true reason, or none. For example: "The trap sends SIGTERM for either signal; libFuzzer stops the same way on both (-handle_term, -handle_int)."
- **Verification:** read the comment against `receipts/probe-fuzzer-sigint.txt`. `scripts/probe_signals.sh` gives the same six rc=5 cases.

### F3 MINOR: a dead assignment in the new stop handling

- **Lenses:** RTL (implementation lens).
- **Location:** `fuzz/run_job.sh:139` (`stopping=false`) against `fuzz/run_job.sh:112-119`.
- **Authority/evidence:** owner rule 2026-11-29 (dead code is a real finding). `wait_for_fuzzer` sets `stopping=false` at the top of every loop pass (`:114`), before its only read (`:117`). Nothing reads `stopping` between `:139` and the call at `:141`. The trap at `:140` only writes it.
- **Impact:** a reader looks for a reason for the second initialisation, and there is none. This is extra effort in the delta's most delicate code.
- **Required outcome:** remove `:139`. Or, if F1 (a) moves the trap earlier, initialise `stopping` once, where the trap is installed, and say why there.
- **Verification:** read the diff. `scripts/probe_signals.sh` gives the same results.

### F4 MINOR: the new refused-path message names a different path for a directory

- **Lenses:** Robustness, RTL (implementation lens).
- **Location:** `fuzz/make_seeds.c:58`. For `make_dir` (`name == NULL`) it prints `%s/%s/%s` with an empty last field.
- **Authority/evidence:** `scripts/probe_seed_path.py` gave `receipts/probe-seed-path.txt`. If the output directory is 4091 characters long, the message reads "make_seeds: path too long: <OUTPUT_DIR>/mrpdu/". The refused path is `<OUTPUT_DIR>/mrpdu`, with no slash. The file case is correct ("…/mrpdu/msrp-00"). Both refusals exit 1, and the 4095-character directory path is accepted, as intended.
- **Impact:** this diagnostic was added by the delta to name what was refused. For a directory it names a path that differs from the refused one. This is small, but it is code output that a human reads, under the pristine rule.
- **Required outcome:** print the same form as the `snprintf` that failed. For example, branch on `name` as the `snprintf` does, or print `dir` and then `"/" name` only when `name` is not NULL.
- **Verification:** `python3 -I scripts/probe_seed_path.py FUZZ_WORK/build-default/make_seeds SCRATCH` shows "…/mrpdu" with no trailing slash, and both rc=1.

### RESIDUE (wording only; does not affect the verdict)

- **RS1** `doc/fuzzing.md:122`: "the command's own status is that tool's 124" reads awkwardly. Exact fix: "Under [timeout](…), the command exits with timeout's own status 124, and the job log still records the interruption."

### Suggestions (do not affect the verdict)

- **S1 (new)** `fuzz/import_pcap.py:109`: the self-test does not pin the cut boundary. A mutant that reports a 65535-octet MRPDU as cut (`>=` for `>`) survives (`receipts/probe-importer-mutants.txt`). The other six of my plants are KILLED: cut length, empty MRPDU kept, refusal exit 2, unnamed refusal, header offset and clean-case noise. Consider adding a 65535-octet case that must give no report.
- **S2 (new)** `fuzz/import_pcap.py:105-116`: repeats are found on the uncut MRPDU. Two over-long MRPDUs that share their first 65535 octets count as 2, but they write one seed name twice. Consider finding repeats after the cut, so that the count stays "distinct MRPDUs written".
- **S3 (new, pre-delta code)** `fuzz/run_job.sh:93-96`: configuration runs only when no `CMakeCache.txt` exists. So one FUZZ_WORK first used by checkout A keeps building A's source when checkout B's script uses it. `receipts/probe-planted-crash.txt`: the head's script with the plant copy's FUZZ_WORK fuzzed the planted code (CMake source `SCRATCH/plant/fuzz`) and exited 1. Consider refusing a cache whose `CMAKE_HOME_DIRECTORY` is not `source_dir`. Or state "one FUZZ_WORK per checkout" at `doc/fuzzing.md:62`.
- **S4 (carried, R974-3 S2)** `doc/fuzzing.md:143`: there is still no record decoder for "Decode the records".
- **S5 (carried, R974-3 S3)** `fuzz/run_job.sh:89-90`: the comment now says every build writes the same seeds, but not why the seed PDUs do not depend on the options. Nothing keeps that true.
- **S6 (carried, R974-3 S5, evidence only)** `author-r4/REVIEW-READY.md` still points at `receipts/round4/gates-*`, `receipts/round2/…` and `receipts/round3/…`. Those paths are not in the published tree; the round-4 gates are published as `author-r4/receipts/gates-*`. The "runs 4" column is now explained, so that part is resolved.
- **S7 (carried, R974-3 S6)** `fuzz/run_job.sh:136,150`: the 72 test still relies on libFuzzer's default `-interrupt_exitcode`. Consider passing `-interrupt_exitcode=72`.

## Prior public findings, resolved or retained at this head

I read these only after my own pass over the delta and my own probes.

| ID | Status at 1086c69 | Evidence at cause |
| --- | --- | --- |
| R974-3 N1, exit 5 does not hold for a SIGTERM to the job | RESOLVED for its stated cases; the broadened claim is F1 | `run_job.sh:110-142` runs libFuzzer in the background, traps INT and TERM, forwards SIGTERM and waits again for libFuzzer's own status. `receipts/probe-signals.txt`: SIGTERM and SIGINT to the script, the group or libFuzzer all give rc=5, with no libFuzzer left. This includes the case R974-3 did not run (SIGTERM to the script alone). `author-r4/receipts/lwSRP/lw-timeout-term.txt`: under timeout, rc=124 and the log records the interruption. A finding still gives 1, and a clean run beside another run's crash input still gives 0 (`receipts/probe-planted-crash.txt`). |
| R974-3 N2, findutils listed, diffutils missing | RESOLVED | `doc/fuzzing.md:59` names GNU coreutils and GNU diffutils, with links. `run_job.sh` calls no `find`; it calls `cmp` (`:85`). |
| R974-3 N3, PR campaign figures from the previous head | RESOLVED | The PR body says "Campaign at 1086c69: 10 minutes … three workers each, 451.5 million executions". `author-r4/receipts/campaign-totals.txt` names head `1086c696…`. Its twelve lwSRP rows sum to 451,529,213, and all 36 lwSRP job statuses are rc=0 (`receipts/evidence-verification.txt`). The executions include each configuration's 1-second prebuild run, as the receipt header states. |
| R974-3 N4, importer self-test readability | RESOLVED | `check_formats` uses `case_frames` (`import_pcap.py:189`). `synthetic_capture` has a docstring naming `order`, `magic`, `linktype` and `tail` (`:143-147`). Failure messages print `le` or `be` (`:194-197`). |
| R974-3 RS1, RS2, RS3 | RESOLVED | `doc/fuzzing.md:96-97` uses the exact fix. `doc/fuzzing.md:100-101` and `run_job.sh:25-27` define START and PID. `mrp_driver.h:5-12` is rewrapped as one paragraph. |
| R974-3 S1, two unstated importer rules | ADOPTED | Docstring `import_pcap.py:12,15-16`. Self-test cases: an empty MRPDU (`:191`) and a 71680-octet MRPDU (`:200-205`). My empty-MRPDU mutant is KILLED. The boundary gap is S1 above. |
| R974-3 S4, driver header omits refused declarations | ADOPTED | `mrp_driver.h:16-17` matches the check at `mrp_driver.c:106-107`. |
| R974-3 S2, S3, S5, S6 | Not adopted or partly adopted; carried as S4 to S7 | See Suggestions. |
| R974-2 and R974-1 findings | RESOLVED at earlier rounds, unchanged | The delta touches the cause of R974-2 F2 (run-scoped classification), through the new background wait. `receipts/probe-planted-crash.txt`: a planted crash gives rc=1, with a run-named `crash-` input, and a clean run beside it gives rc=0. The other causes are untouched. |

## Lens results (delta-focused, with artifact-specific evidence)

- **Conformance:** CLEAN.
  - The delta changes no protocol-facing check. The importer's Table 10-2 EtherTypes, tag stripping and application octets are unchanged and still checked by the self-test (rc=0).
  - The issue acceptance still holds:
    - ASan and UBSan stay in the fuzz build (`fuzz/CMakeLists.txt:40`, `-Werror`).
    - All three option sets build at this head with 0 warnings (`receipts/build-three-option-sets.txt`, Clang 23.1.5).
    - The library build is untouched: no `src/` or `tests/` file changes.
    - One time-bounded job per harness and option set is still listed.
- **RTL (implementation):** UNCLEAN (F1, F3, F4).
  - Otherwise sound. The wait-again loop returns libFuzzer's own status. Bash 5.3 keeps a reaped child's status, so a late signal cannot turn the status into 127; I checked this separately.
  - `seed_path` refuses rather than cuts, and `SEED_PATH_MAX` 4096 matches Linux's limit with its terminator.
  - `main(argv)` makes the refusal exit testable.
- **Robustness:** UNCLEAN (F1, F2, F4). Every stop while libFuzzer runs is classified 5 and leaves no libFuzzer behind.
- **Tests:** UNCLEAN (F1: the setup-window stop that the new claim covers is untested, and it fails).
  - Positive evidence:
    - The importer self-test passes, and 6 of my 7 plants are KILLED. The survivor is S1, at an unstated boundary.
    - The author's report and exit mutants are KILLED (`author-r4/receipts/lwSRP/importer-report-mutants.txt`).
    - A planted crash gives 1, and a foreign crash is ignored.
    - The author's campaign at this head has 36 of 36 lwSRP jobs at rc=0.
    - The author's 19 lwSRP gates pass at this head (`author-r4/receipts/gates-lwsrp/gates.txt`).
- **Docs:** UNCLEAN (F1, F2).
  - The local doc checks pass at this head: sentences rc=0 with 0 over the limit, references rc=0 with 0 unlinked, 79 of 79 reference self-test cases, and 476 local links with 0 failures (`receipts/doc-*.log`).
  - No comment added in the delta names a bench lane, lane, review round, reviewer ID or issue-comment ID.
  - The four commit subjects are one line each, with no body.

## Reviewer-owned ledger

| Lens | CLEAN/UNCLEAN | Examined artifacts | Covering round | Exact head |
| --- | --- | --- | --- | --- |
| Conformance | CLEAN | issue #24 acceptance; `fuzz/import_pcap.py` (Table 10-2, tags); `fuzz/CMakeLists.txt:40`; `fuzz/mrp_driver.h` vs `fuzz/mrp_driver.c:72,106`; diff stat (no `src/`, `tests/`); `receipts/build-three-option-sets.txt` | R974-4 | 1086c696f9e23eb42a2db3b46da738a0d4ee1123 |
| RTL (implementation) | UNCLEAN (F1, F3, F4) | `fuzz/run_job.sh:104-154`, `fuzz/make_seeds.c:28-80,140-146`, `fuzz/import_pcap.py:95-117,165-266`; `receipts/probe-signals.txt`, `receipts/probe-seed-path.txt`, `receipts/probe-planted-crash.txt` | R974-4 | 1086c696f9e23eb42a2db3b46da738a0d4ee1123 |
| Robustness | UNCLEAN (F1, F2, F4) | `fuzz/run_job.sh` stop handling and setup; `fuzz/make_seeds.c` path refusal; `receipts/probe-signals.txt`, `receipts/probe-fuzzer-sigint.txt`, `receipts/probe-seed-path.txt` | R974-4 | 1086c696f9e23eb42a2db3b46da738a0d4ee1123 |
| Tests | UNCLEAN (F1) | importer self-test and `receipts/probe-importer-mutants.txt`; planted crash; the author's round-4 campaign, gate and probe receipts (manifest-verified, `receipts/evidence-verification.txt`) | R974-4 | 1086c696f9e23eb42a2db3b46da738a0d4ee1123 |
| Docs | UNCLEAN (F1, F2) | `doc/fuzzing.md:56-125`, the `fuzz/run_job.sh` header and comments, the `fuzz/import_pcap.py` docstring, `fuzz/mrp_driver.h` header, the `fuzz/make_seeds.c` comments, PR #23 body, commit subjects; `receipts/doc-*.log` | R974-4 | 1086c696f9e23eb42a2db3b46da738a0d4ee1123 |

## Evidence I executed

Absolute paths in receipts are replaced with `CHECKOUT`, `FUZZ_WORK` and `SCRATCH`.

- A warm build through the committed `fuzz/run_job.sh`. Then 3-second runs for the end-station and milan-scale sets, and a clean rebuild of each set with a warning count (`receipts/build-three-option-sets.txt`).
- `scripts/probe_signals.sh` gave `receipts/probe-signals.txt`: six stops while libFuzzer runs, and two during setup.
- `scripts/probe_fuzzer_sigint.sh` gave `receipts/probe-fuzzer-sigint.txt`.
- `scripts/probe_seed_path.py` gave `receipts/probe-seed-path.txt`.
- `scripts/probe_importer_mutants.py` gave `receipts/probe-importer-mutants.txt`.
- `scripts/probe_planted_crash.sh` gave `receipts/probe-planted-crash.txt`. The plant was made in an exported copy under the unpublished scratch.
- `receipts/doc-sentences.log`, `doc-references.log`, `doc-references-selftest.log` and `doc-links-local.log` come from the repository's `doc/tools` checks.
- `receipts/evidence-verification.txt`:
  - The 53 author-r4 files match MANIFEST.json's `published_sha256`, and each blob matches its tree SHA-1.
  - The evidence commit is unsigned.
  - There are 0 hosted check-runs at the exact head, and the combined status is pending with 0 contexts.
- `receipts/restore-verify.txt`: HEAD, tree and index tree equal the exact head. Status is clean, including ignored files. There are 0 gitlinks, and the repository has no submodules. No probe wrote into the checkout; every FUZZ_WORK and plant copy lay under the unpublished scratch.

## Real limits

- No manager source bank ran at this head, and I claim none. Source-head execution evidence is the author's published round-4 receipts, plus my own focused probes and builds. I did not build the final current-dev candidate (base `e27b34c9`, live dev `c4c59cfd`).
- The evidence packet has no cryptographic signature, and its commit is unsigned. I verified content against the manifest hashes only.
- There is no exact-head hosted evidence. Hosted and act acceptance belong to the manager.
- I ran no campaign of my own. The author's 10-minute campaign is the run-time evidence. My fuzz runs were seconds long and were made to exercise the job script, not to search for defects.
- The signal probes use one host's Bash 5.3 and util-linux `flock`. Older Bash versions were not tried.
- I did not run the full parent, PP, gPTP, Yosys or builder banks, Docker/act or hardware. Physical calibration was NOT RUN. The scoped Verilator was not needed, because the repository has no HDL.

## Pending manager duties

- Carry RS1 to the residue checklist.
- After the author's fix round, have the next round rerun `scripts/probe_signals.sh` and `scripts/probe_seed_path.py`.
- Build and validate the current-dev merge candidate (builder and native banks), and link its receipts.
- Secure the second independent review and the rest of the full completion bar before merge.

R974-4 FINISHED
