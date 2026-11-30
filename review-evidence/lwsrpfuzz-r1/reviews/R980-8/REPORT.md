[R980] NEGATIVE - exact head a44942ab0da24fd4e6ee978c36ce6c920c07f2a0

# R980-8 independent review: kebag-logic/lwSRP#24 / PR #23

- Exact head `a44942ab0da24fd4e6ee978c36ce6c920c07f2a0`, tree `f01df17a4256f296f72c6b82c47f29bc650b1e25`.
- Base `e27b34c9231abaa862bdb73f807238b330aa4c51`. Previously reviewed head: `337a9ee4a7c9ae64086b2b9fa5d6d540e86b3774`. The delta is `e2ffdca` and `a44942a`: `fuzz/run_job.sh` and `doc/fuzzing.md`, +15/-7 (`receipts/delta-337a9ee-a44942a.diff`).
- Public review start: https://github.com/kebag-logic/lwSRP/pull/23#issuecomment-7273302861.
- No earlier R980 report is published on this PR. So I read the whole diff once (18 files, 1,841 lines) and probed the delta.

## Verdict

NEGATIVE, on one MINOR finding in the delta.

- F1: the new contract sentence "Without a writable standard error, a usage error or a stop exits 3" does not hold when standard error is a pipe whose reader has gone. The job then exits 141.
- The finding status itself is safe. The new guard does what its comment says: every setup failure I tried exits 3, and five planted library faults all exit 1.
- All three RESIDUE items of the previous round are fixed with the exact text given.
- Three new RESIDUE items and eight suggestions follow. None affects the verdict.

The fix for F1 is one line of script or two sentences of text.

## Scope reconstructed from the issue

Issue #24 has no comments, so its body is the frozen acceptance:

1. Fuzz the MRPDU parser and the MSRP, MVRP and MMRP receive paths (IEEE 802.1Q-2018 clauses 10.8, 11.2 and 35.2).
2. Under AddressSanitizer and UndefinedBehaviorSanitizer, in both option sets.
3. Keep the harnesses out of the library build.
4. Document how to build, run and reproduce.
5. Give one restartable, time-bounded job per harness, so idle cores can run them.

The PR adds an end-station option set, a capture importer and a stop contract (`doc/fuzzing.md`, Stops). The diff touches only `fuzz/`, `doc/fuzzing.md`, `doc/tester.md` and `CHANGELOG.md`. Nothing under `src/` or `tests/` changes, and nor does the root build.

The delta touches item 5 (the job's exit status), the stop contract and the guide.

## Findings

### F1 MINOR: with standard error a broken pipe, a usage error, a setup failure or a stop exits 141, not the documented 3

- **Lenses:** Robustness, Docs.
- **Location:**
  - `doc/fuzzing.md:144`, new in the delta: "Without a writable standard error, a usage error or a stop exits 3."
  - `doc/fuzzing.md:131` (C2): "Otherwise it is 5 for a stop, and 3 for anything else."
  - `fuzz/run_job.sh:40-43`, the new guard, and the writes to standard error at `:46`, `:51`, `:68`, `:75` and `:146`.
- **Evidence:** `receipts/probe-guard.txt`, from `scripts/probe_guard.sh`.
  - G5, standard error closed, usage error: exit 3. G6, standard error on a full device: exit 3. G10, a stop with standard error closed: exit 3. These match the sentence.
  - G7a, standard error a pipe whose reader has exited, SIGPIPE at its default, usage error: **exit 141**.
  - G11, the same standard error, SIGTERM while libFuzzer runs: **exit 141**. No process survives.
  - G7b, the same pipe with SIGPIPE ignored by the caller: exit 3.
  - The setup-failure message at `:51` takes the same write, so by inspection it ends the same way. I did not run that case.
- **Cause:** the guard turns only status 1 into 3. A write to a pipe with no reader raises SIGPIPE, which ends the script with 128 + 13 before any command has failed with 1. When SIGPIPE is ignored, the write fails with status 1 and the guard applies.
- **Impact:**
  - A pipe whose reader has gone is an ordinary way for standard error to be unwritable: a driver that stops reading, or a pipeline whose reader exits first.
  - The job then ends with a status that the exit table does not list and that C6 ("not covered") does not name. The guide calls Stops "the whole contract".
  - The effect is small. Statuses 1 and 4 are not affected, because those exits write nothing (`run_job.sh:179-180`). No process outlives the job.
  - It is not wording residue: the sentence states an exit status that the script does not give.
- **Required outcome:** one of these.
  - (a) Make the sentence hold. For example, ignore SIGPIPE in the script beside the guard, with the reason in its comment, so the failed write takes the guarded path. G7b shows that this path gives 3. Child processes inherit an ignored SIGPIPE; libFuzzer writes to the job log, so check only the build step.
  - (b) Or narrow the text. At `:144`: "A standard error that is closed or full makes a usage error or a stop exit 3." Add to C6: "A standard error pipe whose reader has gone ends the script with 141, unless SIGPIPE is ignored." Both sentences are within the 25-word limit.
- **Verification:** `scripts/probe_guard.sh CHECKOUT WARM_WORK ROOT`. G7a and G11 give the status the guide states. G1 to G3, G5, G6 and G10 stay 3, G9 and G12 stay 5, and `scripts/probe_mutants.sh` stays at exit 1 for M1 to M5.

### RESIDUE (wording only; does not affect the verdict)

**RS1. The header rewrap left a ragged line.**
- Lenses: Docs.
- Location: `fuzz/run_job.sh:22-28`, in the delta. Line 24 is the fragment "# Each run appends to".
- Exact fix, replacing `:22-28`:
  ```
  # stopped as doc/fuzzing.md (Stops) describes loses only its own time. A seed
  # whose content make_seeds changed replaces the corpus copy of the same name.
  # Each run appends to FUZZ_WORK/logs/BUILD-HARNESS-SEED.log and writes its
  # findings to FUZZ_WORK/artifacts/BUILD-HARNESS/ as SEED-START-PID-KIND-HASH
  # (START in Unix seconds, PID this script's), its own run name first, so that
  # each run counts only its own findings.
  ```
- Verification: only a paragraph's last line in the header is short.

**RS2. "No input" reads as if a slow-unit input counted.**
- Lenses: Docs.
- Location: `doc/fuzzing.md:117`, `:119` and `:133`; `fuzz/run_job.sh:36`.
- Authority: `doc/fuzzing.md:121` already states the rule: a slow-unit input does not change the exit status. The published receipt shows it: a slow-unit input with libFuzzer status 72 gives 5 (`author-r8/receipts/evidence-lw.txt`, S10). So "with an input, C2 gives 1 or 4" at `:133` is loose. The sibling repository received this fix in its last round.
- Exact fix:
  - `:117`: "A setup failure, or libFuzzer stopped without writing a finding or timeout input."
  - `:119`: "A stop, as defined under [Stops](#stops), with no finding or timeout input from this run."
  - `:133`: "Either is a stop only when this run wrote no finding or timeout input; with one, C2 gives 1 or 4."
  - `run_job.sh:36`: "#   5  a stop (doc/fuzzing.md, Stops), with no finding or timeout input"
- Verification: the documentation checks pass; no status or behaviour changes.

**RS3. A seed constant has no reason.**
- Lenses: Docs.
- Location: `fuzz/make_seeds.c:150`, `const uint8_t ticks = 63u;`. Not in the delta.
- Exact fix, as a comment above it:
  ```
  /* 63 makes one TICK record advance (63 + 1) * 4 = 256 cs in the driver
   * (mrp_driver.c, FUZZ_TICKS_PER_STEP), past LeaveTime's 60 cs. */
  ```
- Verification: the comment is present; the seeds are byte-identical (`receipts/seeds-identical.txt` gives their digest).

### Suggestions (do not affect the verdict)

- **S1, naming.** `fuzz/run_job.sh:59,77` call the option set `variant` and the build directory `build`, while the header calls the option set BUILD. Consider `option_set` and `build_dir`.
- **S2, one definition.** The parser harness's application octets are an enum in `fuzz/fuzz_mrpdu.c:32-37`, literals `0u`, `1u`, `2u` in `fuzz/make_seeds.c:192,211,228` and a table in `fuzz/import_pcap.py:47`. The timer values are named in `fuzz/mrp_driver.c:17-19` and literal in `fuzz/make_seeds.c:163`. Consider moving the enum and the timer names to `fuzz_record.h` for the two C users.
- **S3, dictionary header.** `fuzz/mrpdu.dict:4` lists clauses 10.8, 11.2 and 35.2; the file also holds the 10.12.1 values it cites at `:38`. Consider adding 10.12.
- **S4, receive filter.** No record sets `mrp_set_rx_filter`, so the early return at `src/core/mrp_mad.c:1204` is not reached. It is one branch, and the integrator guide recommends the filter for end stations. Consider a FILTER record, at least in the end-station set.
- **S5, hang-up.** `receipts/probe-sighup.txt`: a SIGHUP to the job script gives exit 129 and libFuzzer runs on to its time limit. SIGHUP is not a stop under C3, so no claim is broken. Consider adding HUP to the trap at `fuzz/run_job.sh:121`, or naming it in C6.
- **S6, evidence.** `author-r8/receipts/evidence.sh` calls a status probe script that is not in the published packet, so its case A cannot be rerun from public files. `scripts/probe_guard.sh` here is a portable replacement, and it adds the broken-pipe cases.
- **S7, small.** `fuzz/fuzz_mrpdu.c:63-65` makes the three contexts static without a reason; automatic storage would do, since the application is destroyed before return.
- **S8, carried.** The previous round's suggestions S1 to S4 are not adopted at this head. I agree they are suggestions and do not raise them.

## Prior public findings, resolved or retained at this head

I read these only after my own pass over the diff and after my probes.

| ID | Status at a44942a | Evidence at cause |
| --- | --- | --- |
| R974-7 RS1, two placeholder names | RESOLVED | `doc/fuzzing.md:143` reads "FUZZ_WORK/build-BUILD (BUILD is its option set)". |
| R974-7 RS2, header restart claim | RESOLVED | `fuzz/run_job.sh:21-22` uses the exact text. Its rewrap is RS1 above. |
| R974-7 RS3, slow-unit sentence inside Stops | RESOLVED | The sentence is at `doc/fuzzing.md:121`, before "### Stops" at `:123`. Stops holds C1 to C8 only. |
| R974-7 S1 to S4 | Not adopted | Suggestions; carried as S8. |
| Status 1 with no input from a failed setup (raised on the sibling repository, same paths here) | RESOLVED | `run_job.sh:40-43,179`. G1 to G3 exit 3. M1 to M5 exit 1 through real libFuzzer runs. |
| R974-6 F1, stop during the first configure | Remains RESOLVED | `run_job.sh:99-102` is untouched. G12 gives 5 for a stop in a cold setup and G13 restarts with 0. |
| R974-6 F2, C7 log claim | Remains RESOLVED | `doc/fuzzing.md:145-146`. G14 gives 124; G9's log holds one interruption line. |
| R974-5 F1 to F4 | Remain RESOLVED | C5, C6 and C8 at `doc/fuzzing.md:136-148`. G4c and G4d refuse a FUZZ_WORK inside the checkout, also through a symlink. The PR body names the 1071df8 campaign, and its total matches (`receipts/evidence-verification.txt`). |
| R974-4 F1 to F4 | Remain RESOLVED | G12 gives 5. The stop comment at `run_job.sh:111-118` gives mechanism only. I found no dead assignment. `make_seeds.c:57-60` names the refused path. |
| R974-3 N1 to N3 | Remain RESOLVED | G9 gives 5 for a SIGTERM to the script. `doc/fuzzing.md:59` names diffutils. The PR body's campaign is the one that ran this harness code. |
| R974-2 F1 to F3 | Remain RESOLVED | The importer self-test exits 0 (`receipts/importer-self-test.txt`). Each mutant's input carries its run's name. The port-count text matches `fuzz/CMakeLists.txt:55`. |
| R974-1 F1 to F7, R1 | Remain RESOLVED | Three option sets are defined at `doc/fuzzing.md:28-40`. The dictionary's ThreePackedEvents and FourPackedEvents values recompute correctly. `run_job.sh:88-92` seeds by name and content. |

## Lens results

### Conformance: CLEAN

- Items 1 and 2: four harnesses in three option sets, built with `-fsanitize=address,undefined -fno-sanitize-recover=all` (`fuzz/CMakeLists.txt:39`). I built all twelve binaries from this head with the documented prerequisites.
- Item 3: `fuzz/CMakeLists.txt` is a separate project. The root build file is unchanged.
- Item 4: `doc/fuzzing.md` gives build, seed, run and reproduce steps, and every committed script and data file under `fuzz/` is described there.
- Item 5: `fuzz/fuzz-jobs.txt` has one 20-minute line per harness and option set. G12 and G13 show a stopped job restarts in the same FUZZ_WORK.
- The PR body's campaign claim matches the published receipt: the twelve lwSRP rows sum to 812,581,228 executions, 36 jobs all `rc=0`, at `1071df8`. `1071df8..a44942a` changes only `doc/fuzzing.md` and `fuzz/run_job.sh`, so "no new campaign" is justified.
- The dictionary values agree with 10.8.2.8, 10.8.2.10, 35.2.2 and 10.12.1 as `src/include/shish_lan/mrp_pdu.h` encodes them.

### RTL (implementation): CLEAN

- The guard at `fuzz/run_job.sh:43` is correct for what its comment states. It prints nothing, so it cannot itself fail. The classification lifts it before the one `exit 1` (`:179`).
- The setup subshell and the command substitutions do not inherit the EXIT trap, so a failed build still reaches `setup_failed` with its own status.
- Statuses 0, 2, 4 and 5 pass through the guard unchanged (G4, G8, G9, G12; status 4 by inspection of `:180`).
- The harness sources match the contracts they cite in `src/include/shish_lan/mrp.h` and `mrp_pdu.h`. I read each check against the library code it names.
- The comment at `fuzz/run_job.sh:96` says every build writes the same seeds. `receipts/seeds-identical.txt` confirms it: one digest for all three builds.

### Robustness: UNCLEAN (F1)

- F1: 141 where the contract gives 3.
- Otherwise the delta holds under my probes: a FUZZ_WORK that is a regular file, one that cannot be created, and a job log that cannot be opened all exit 3 (G1 to G3).
- A stop before the handler is set gives 143, as C6 says (G15). The guard does not change it.
- No process outlives a stopped job in G9 to G12 and G14.

### Tests: CLEAN

- The job script has no in-tree test, as before; its behaviour is shown by executed probes.
- `scripts/probe_mutants.sh` plants five single-edit library faults. Each is found within its 120 s and exits 1 with one input named after its run (`receipts/probe-mutants.txt`):
  - M1, a one-octet parser over-read: AddressSanitizer heap-buffer-overflow.
  - M2, no validation pass: "a rejected MRPDU delivers nothing".
  - M3, a retained port accepts receive: "a port holding a refused PDU refuses receive".
  - M4, destroy keeps the propagation queue: "destroy frees every allocation".
  - M5, the MVRP decoder accepts VID 4095, in the end-station set: "an indicated VID is 1 through 4094".
- So the sanitizers and each class of harness check are live, in two option sets, through the guarded exit path.
- The importer self-test exits 0 at this head.
- The published author receipts for this head match their manifest hashes (34 files checked).

### Docs: UNCLEAN (F1; RS1 to RS3 open as RESIDUE)

- `check_sentences.py`, `check_references.py` (and `--self-test`) and `check_links.py --local-only` give rc 0 at this head (`receipts/doc-checks.txt`).
- Every file under `fuzz/` starts with a header that states its purpose and, where it runs, its inputs, outputs and usage. The delta's comments give reasons.
- No added line carries a lane label, round, reviewer ID, comment ID or private path. `git diff --check` is clean.
- The 32 commits have one-line subjects without bodies or trailers.
- The moved slow-unit sentence, the BUILD placeholder and the header's Stops reference match the script.
- F1 is the one sentence that the script does not honour.

## Reviewer-owned ledger

| lens | CLEAN/UNCLEAN | examined artifacts | covering round | exact head |
| --- | --- | --- | --- | --- |
| Conformance | CLEAN | issue #24 body, PR body, full diff `e27b34c..a44942a`, `fuzz/CMakeLists.txt`, `fuzz/fuzz-jobs.txt`, `fuzz/mrpdu.dict`, campaign totals, status and heads receipts | R980-8 | a44942ab0da24fd4e6ee978c36ce6c920c07f2a0 |
| RTL | CLEAN | `fuzz/run_job.sh` (all, delta at `:18-28,40-43,178-179`), the four harnesses, `mrp_driver.c/.h`, `fuzz_record.h`, `fuzz_alloc.c/.h`, `make_seeds.c`, `import_pcap.py`, against `mrp.h`, `mrp_pdu.h`, `mrp_pdu.c`, `mrp_mad.c`; `receipts/seeds-identical.txt` | R980-8 | a44942ab0da24fd4e6ee978c36ce6c920c07f2a0 |
| Robustness | UNCLEAN (F1) | `receipts/probe-guard.txt` G1 to G15, `receipts/probe-sighup.txt`, author `evidence-lw.txt` | R980-8 | a44942ab0da24fd4e6ee978c36ce6c920c07f2a0 |
| Tests | CLEAN | `receipts/probe-mutants.txt` M1 to M5, `receipts/importer-self-test.txt`, `receipts/warm-jobs.txt`, author round-6 campaign and gates, round-8 receipts | R980-8 | a44942ab0da24fd4e6ee978c36ce6c920c07f2a0 |
| Docs | UNCLEAN (F1; RS1 to RS3 as RESIDUE) | `doc/fuzzing.md` (all), `doc/tester.md:392-395`, `CHANGELOG.md:6-13`, every header under `fuzz/`, `receipts/doc-checks.txt` | R980-8 | a44942ab0da24fd4e6ee978c36ce6c920c07f2a0 |

## Evidence I executed

All probes ran in a scratch directory outside the review clone, with at most five concurrent jobs. Mutants were applied to disposable exports of the head, never to the clone.

- `scripts/probe_guard.sh CHECKOUT WARM_WORK ROOT`: setup failures, usage errors, three kinds of unwritable standard error, a clean run, stops while libFuzzer runs and during a cold setup, a restart, `timeout`, and a stop before the handler. Output: `receipts/probe-guard.txt`.
- `scripts/probe_mutants.sh CHECKOUT ROOT 120`: five planted faults. Output: `receipts/probe-mutants.txt`.
- `scripts/probe_sighup.sh CHECKOUT WARM_WORK`: for S5 only. Output: `receipts/probe-sighup.txt`.
- Three concurrent 5 s jobs, one per option set, built everything from this head with exit 0 (`receipts/warm-jobs.txt`).
- `make_seeds` from each of the three builds, compared (`receipts/seeds-identical.txt`).
- The importer self-test and the documentation checks (`receipts/importer-self-test.txt`, `receipts/doc-checks.txt`).
- Published evidence: 34 downloaded files of author rounds 6 to 8 match the manifest's published SHA-256, and the campaign rows are re-added (`receipts/evidence-verification.txt`).
- The review clone is at the exact head and tree. The index and worktree match HEAD, 90 blobs rehash with no content or mode difference, and the repository has no gitlinks (`receipts/clone-integrity.txt`).

## Real limits

- I ran no new fuzz campaign. The campaign is at `1071df8`; no harness, library or build input has changed since.
- The evidence commit `06bb6d2` is unsigned. Its integrity rests on manifest hashes published in the same commit.
- The author's status probe script is not published (S6). My probe covers the same claims with different stand-ins: real libFuzzer crashes from mutants, not stand-in inputs. I did not rerun the stand-in timeout, OOM or slow-unit cases; I read `run_job.sh:176-186` for them.
- My stop probes signal once at a fixed delay. They do not sweep the signal across every instant of setup; the previous round's discriminating probe did that for the configure step, which the delta does not touch.
- G12's stop landed during the compile, not the configure, as its standard error shows.
- The toolchain here is Clang 23.1.5, CMake 4.5.1 and Bash 5.3. I did not try other versions.
- `check_links.py` ran with `--local-only`: 477 local links pass, 38 external URLs were not requested.
- No hosted check run or status context exists at this head: the combined status is pending with zero contexts. So no hosted job was executed or skipped (`receipts/hosted-status.txt`).
- There is no manager source bank at this head, and I claim none. Physical calibration was NOT RUN. No hardware is involved, and field skips are not hardware proof.

## Pending manager duties

- Return F1 to the author; either option closes it.
- Carry RS1 to RS3 to the residue checklist.
- Validate the current-dev merge candidate at the merge turn with the builder and native banks, and link the receipts. The source base is `e27b34c9`; live dev is `c4c59cfd`.
- Hosted and act acceptance at the candidate.
- Merge still requires two independent positive reviews and the full completion bar.

R980-8 FINISHED
