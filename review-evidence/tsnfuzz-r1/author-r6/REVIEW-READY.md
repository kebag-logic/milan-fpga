# A879 round 6: the ruling's changes and the evidence it asks for

This round follows RULING-0755.md (option b): narrow the stop contract, with no new stop-handling code. It answers these reviews:
- R973-5 on tsn-c-stack PR #45, at fabf364: NEGATIVE, F1 to F4 MINOR, residues RS1 and RS2.
- R974-5 on lwSRP PR #23, at 9f54129: NEGATIVE, F1 to F4 MINOR, residues RS1 and RS2.

Both branches are `fuzz-receive-paths`, local only. Nothing is pushed or posted, and no comment was posted in any round. No commit has a trailer or footer.

Evidence paths (R974-5 S5): every path below is relative to this file's directory, `tsnfuzz-a879/`, and the round-6 receipts are under `receipts/round6/`. A published copy that flattens that directory to `author-r6/receipts/` maps `receipts/round6/X` to `author-r6/receipts/X`. The scratch is `$VALIDATION_STORAGE/tsnfuzz/r6/`.

## Commits

tsn-c-stack, fabf364..7d6b53c, 3 commits, under fuzz/ and docs/FUZZING.md:

| Commit | Subject |
|---|---|
| d05d614 | Remove the fuzz job's checkout guard, give each exit status one header line and keep the stop comments to mechanism |
| 195bef2 | Name the importer's cut value record and state what its count counts |
| 7d6b53c | State the fuzz job's stop contract once, under the exit table |

lwSRP, 9f54129..1071df8, 3 commits, under fuzz/ and doc/fuzzing.md:

| Commit | Subject |
|---|---|
| c1c4038 | Remove the fuzz job's checkout guard, give each exit status one header line and keep the stop comments to mechanism |
| 581ddb9 | Rewrap the importer docstring and state what its count counts |
| 1071df8 | State the fuzz job's stop contract once, under the exit table |

## The ruling's "Must change in round 6", item by item

| # | Item | Done |
|---|---|---|
| 1 | Delete the checkout guard from `prepare` | Deleted in both scripts. Exit-3 row and header line no longer mention it. C8 replaces it. |
| 2 | Reword the stop message after setup | Both scripts: "stopped by a signal, with no artifact; see LOG". The setup message is "stopped by a signal during setup, with no artifact". `stopped_exit` now takes the whole message. This also closes R973-5 S11. |
| 3 | The three stop texts, to C1 to C8 | The docs state C1 to C8 once, as a "Stops" list under the exit table. The row for 5 is one sentence: "A stop, as defined under Stops below, with no input from this run." The header line for 5 is one line pointing at that list. The "Stops" comment explains mechanism only: why each step is a background child, why `set -m`, why libFuzzer stays in the group, why `\|\| :`. |
| 4 | tsn-c-stack: `record` in `import_captures` | The cut value is `record`, and so is `write_seed`'s parameter. `frame` now means only the uncut frame the loop reads. |
| 5 | The residue fixes | R973-5 RS2: line 10 now reads "FUZZ_WORK is a scratch directory outside the checkout, one per checkout." The line-27 change is not taken, since the guard is gone. R974-5 RS1 and RS2: the reviewer's exact text. In tsn-c-stack, the same count docstring says what the count counts: "distinct records, each written as one seed for every harness that receives its subtype". |

The removed promises are gone from every text in both repos: "at any point", "the step running now", the late-stop rule, "a SIGINT to the process group still stops libFuzzer" and the exit-3 guard clause. A scan for each phrase, and for "running step", "after libFuzzer has ended" and "another checkout", finds only C4's sentence "no build, seeding or libFuzzer process outlives the job".

**Unchanged in `run_job.sh`:** the trap, `wait_for_child`, `track_step`, the `set -m` setup step, libFuzzer's command line, the classification and the rc-72 comment. Nothing was added: no variable, trap move, re-exec or guard.

**Frozen, and unchanged:**
- statuses 0 to 5, with their meanings;
- the log header line `=== DATE run_job.sh NAME seed S for N s, artifacts RUN-*`;
- the artifact prefix `SEED-START-PID-`.

## Findings: disposition, as ruled

| Finding | Disposition | Where |
|---|---|---|
| R973-5 F1, R974-5 F1: a signal to the setup step gives 3 | Closed by narrowing, C4 and C6. No code change. | Tables below: A5, A6, and lwSRP's two step-group cases. |
| R973-5 F1: 143 in the first milliseconds | Closed by narrowing, C6. The trap stays where it is. | tsn table, "early". |
| R973-5 F1 A7 and A9, R974-5 F2: SIGINT ignored at start | Closed by narrowing, C5. No re-exec. | A8, A9, B7, and lwSRP's lost setup SIGINT. |
| R973-5 F2: a late stop turns 3 into 5 | Closed by narrowing: under C2 and C3, 5 comes before 3. No snapshot variable. | tsn table, "late". |
| R973-5 F3, R974-5 F3: the checkout guard | Fixed by removal in both scripts. C8 replaces it. | tsn "other" and "symlink" give 0, and R974-5's guard probe gives 0 in all four cases. |
| R973-5 F4: `frame` rebound | Fixed: the cut value is `record`. | 195bef2. |
| R973-5 RS1, R974-5 F4: the PR body campaign | Manager duty. Text ready in `PR-BODY-tsn-c-stack.md` and `PR-BODY-lwSRP.md`, below. | |
| R973-5 RS2 | Line 10 taken. Line 27 not taken: the guard is gone. | d05d614. |
| R974-5 RS1, RS2 | The reviewer's exact text. | 581ddb9. |

Suggestions, as ruled:
- R974-5 S6 (`-interrupt_exitcode`): declined, since this libFuzzer has no such flag.
- R974-5 S1: declined.
- R973-5 S12 and R974-5 S2: moot.
- R973-5 S1 and S3, and R974-5 S3 and S4: not in these PRs.
- R973-5 S11: closed by item 2.
- R974-5 S5: this page's path note above.

## Evidence 1: the reviewers' stop matrices, case by case

Each reviewer's own scripts were run unmodified at the round-6 heads, from a scratch working directory, with a FUZZ_WORK already built. "Contract" is the status that clause gives. Cases under C6 read "not specified". "Left" counts the job's processes still alive afterwards.

### tsn-c-stack at 7d6b53c

These come from R973-5's `probe_stops.sh`, `probe_misc.sh`, `probe_late_stop.sh` and `probe_repeat_stop.sh` (`receipts/round6/tsn-c-stack/tsn-probe-stops.txt`, `tsn-probe-misc.txt` and `tsn-probe-late-repeat.txt`). In the "SIGINT at start" column, "ignored" means the job started with SIGINT ignored. For those cases the probe sends SIGTERM to the script 2 s after its signal.

| Case | Signal, target, phase | SIGINT at start | Clause | Contract | Seen |
|---|---|---|---|---|---|
| A1 | TERM, script, setup | default | C4 | 5 | 5, left 0 |
| A2 | INT, script, setup | default | C5 | 5 | 5, left 0 |
| A3 | TERM, group, setup | default | C4 | 5 | 5, left 0 |
| A4 | INT, group, setup | default | C5 | 5 | 5, left 0 |
| A5 | TERM, setup step | default | C6 | not specified | 3, left 0 |
| A6 | TERM, setup step's group | default | C6 | not specified | 3, left 0 |
| A7 | INT, setup step | default | C6 | not specified | 5, left 0 |
| A8 | INT, script, setup | ignored | C5, then C4 | may not see it; then 5 | not seen; 5 after SIGTERM, left 0 |
| A9 | INT, group, setup | ignored | C5, then C4 | may not see it; then 5 | not seen; 5 after SIGTERM, left 0 |
| A10 | TERM, script, setup | ignored | C4 | 5 | 5, left 0 |
| B1 | TERM, script, fuzzing | default | C4 | 5 | 5, left 0 |
| B2 | INT, script, fuzzing | default | C5 | 5 | 5, left 0 |
| B3 | TERM, group, fuzzing | default | C4 | 5 | 5, left 0 |
| B4 | INT, group, fuzzing | default | C5 | 5 | 5, left 0 |
| B5 | TERM, libFuzzer | default | C6 | not specified | 5, left 0 |
| B6 | INT, libFuzzer | default | C6 | not specified | 5, left 0 |
| B7 | INT, script, fuzzing | ignored | C5, then C4 | may not see it; then 5 | not seen; 5 after SIGTERM, left 0 |
| B8 | INT, group, fuzzing | ignored | C5 | may not see it | seen: libFuzzer exits 72, so a stop by C3, giving 5; left 0 |
| B9 | TERM, script, fuzzing | ignored | C4 | 5 | 5, left 0 |
| early | TERM, script, 0 to 5 ms after start | default | C6 | not specified | 143 in 20 of 20 |
| early | TERM, script, 10 to 30 ms after start | default | C4 | 5 | 5 in 15 of 15 |
| late | TERM, script, as a stand-in libFuzzer exits 1 with no artifact | default | C2, C3 | 5 | 5 in 10 of 10 |
| repeat | TERM, script, every 2 ms until it exits | default | C4 | 5 | 5 in 20 of 20, no artifact |
| timeout, lock wait | `timeout 3` | n/a | C7 | 124 | 124, left 0 |
| timeout, fuzzing | `timeout 3` | n/a | C7 | 124 | 124, left 0 |
| other checkout | a second checkout's job on this FUZZ_WORK | n/a | C8 | not checked | 0 |
| symlink | the documented build from a symlinked checkout path | n/a | C8 | not checked | 0 |

### lwSRP at 1071df8

These come from R974-5's `stop_probes.sh` (`receipts/round6/lwSRP/lwsrp-stop-probes.txt`). Every case left no process alive.

| Case | Signal, target, phase | SIGINT at start | Clause | Contract | Seen |
|---|---|---|---|---|---|
| 1 | TERM, script, fuzzing | default | C4 | 5 | 5 |
| 2 | INT, script, fuzzing | default | C5 | 5 | 5 |
| 3 | INT, group, fuzzing | default | C5 | 5 | 5 |
| 4 | INT, group, fuzzing | ignored | C5 | may not see it | seen: libFuzzer exits 72, so a stop by C3, giving 5 |
| 5 | TERM, libFuzzer | default | C6 | not specified | 5 |
| 6 | TERM, script, setup | default | C4 | 5 | 5 |
| 7 | INT, group, setup | default | C5 | 5 | 5 |
| 8 | TERM, setup step's group | default | C6 | not specified | 3 (step status 143) |
| 9 | INT, setup step's group | default | C6 | not specified | 3 (step status 130) |
| 10 | INT, group, setup | ignored | C5, then C4 | may not see it; then 5 | lost, so libFuzzer started; 5 after the probe's SIGTERM to the script |

R974-5's `checkout_guard_probe.sh` (`receipts/round6/lwSRP/lwsrp-checkout-guard-probe.txt`) gives exit 0 in all four of its cases. The guard is gone, and C8 says the script does not check this.

## Evidence 2: classification probes, rerun

| Probe | Result | Receipt |
|---|---|---|
| R973-5 `probe_misc.sh` classify, stand-in libFuzzer | crash 1, timeout 4, none 3, ok 0 | `receipts/round6/tsn-c-stack/tsn-probe-misc.txt` |
| R974-5 `planted_crash_probe.sh` | planted crash 1, then a clean run beside the two crash inputs 0 | `receipts/round6/lwSRP/lwsrp-planted-crash.txt` |

So 1 and 4 are unchanged.

## Importer plants, rerun

- **tsn-c-stack:** R973-5's `probe_importer.sh`, run through a scratch copy, catches all six plants. The copy updates the M1, M2 and M6 plant strings from `frame` to `record`, and the change is `receipts/round6/scripts/probe_importer_record.diff`. The probe's two-long-frames case gives 1 seed and 1 report, naming the capture. The make_seeds refusals give status 1 with the exact paths (`receipts/round6/tsn-c-stack/tsn-probe-importer.txt`).
- **lwSRP:** R974-5's `importer_mutants.sh` gives 0 unmodified and kills 6 of 6 (`receipts/round6/lwSRP/lwsrp-importer-mutants.txt`).
- **Self-tests:** both importers' `--self-test` pass.

## Evidence 3: the 10-minute campaign at the round-6 heads

**Setup:**
- Heads 7d6b53cde3da34068f2b07d41e8af816db4a5eaa and 1071df8f9b846e6dd30b068e5f3e3fc390a45177.
- All 16 configurations, with 3 workers each: 48 jobs, through `fuzz/run_job.sh`. The corpora were continued from round 5.
- Each build was warmed by one 1-second job before the start. Those warm-up logs (seed 1) are left out of the totals.

**Result:**
- Every one of the 48 jobs exited 0 (`receipts/round6/campaign/status.txt`).
- No artifact of any kind was written (`artifacts.txt`).
- About 1,082 M executions: lwSRP 812,581,228 and tsn-c-stack 269,341,693. Per configuration, they are in `receipts/round6/campaign/totals.txt`, with the totals script beside it.
- Still no real defect, and no library source changes.

## PR bodies (manager duty)

`PR-BODY-tsn-c-stack.md` and `PR-BODY-lwSRP.md` are the current bodies of PR #45 and PR #23, read and not edited, with only the campaign line changed:
- **tsn-c-stack:** appends "; at fabf364, 10 minutes per harness with three workers each, 182 million executions; at 7d6b53c, 10 minutes per harness with three workers each, 269 million executions". This also covers R973-5 RS1's fabf364 figure.
- **lwSRP:** the line now reads "Campaign at 1071df8: … three workers each, 812.6 million executions."

Nothing is posted.

## Gates and housekeeping

**Gates:**
- **lwSRP:** 19 of 19 pass (`receipts/round6/lwSRP/gates.txt`).
- **tsn-c-stack:** every runnable gate passes, including privacy (`receipts/round6/tsn-c-stack/gates.txt`).
- **tsn-c-stack, failing as at base:** the 7 gates that need `clang-18`, which this host lacks, fail as at base. These statuses are identical to round 5.

**Housekeeping:**
- The round-6 commits carry no trailer and no private string.
- R973-5's late-stop probe overwrites the built `fuzz_adp` with a stand-in. I removed the stand-in with logged-rm.sh and rebuilt before the repeat-stop probe. A first repeat-stop run against the stand-in was discarded, not counted.
- The gate scripts' ignored `scripts/__pycache__` was removed with logged-rm.sh.
- Both trees are clean, including ignored files. The probes' working directory held no crash file.
- Scratch is 5.7 GB of 8.

## Filler queue (filler-job-donorfuzz.sh)

**Unchanged:** the interface, the log and artifact paths, the header line, the `SEED-START-PID-` prefix, and exit codes 0 to 5.

**The one change:** the checkout guard is gone, so a FUZZ_WORK built from another checkout is no longer refused with 3. filler-prep-donorfuzz.sh already keeps one FUZZ_WORK per tag and source tree, as C8 asks.

**Prep tags:** rebuild them at the new heads, `tsn-c-stack-7d6b53cd` and `lwSRP-1071df8f`.

## Still open for the manager

- Put the PR-BODY text in both PRs at the push, then give RULING-0755.md to R973-6 and R974-6.
- The follow-up tickets the ruling names: R973-5 S1 and S3, and R974-5 S3 and S4.

---

# Round 5 (superseded): review findings closed, finding by finding

Reviews answered:
- R973-4 on tsn-c-stack PR #45, at a1c44411: NEGATIVE, N1 and N2 MINOR, residues RS1 and RS2.
- R974-4 on lwSRP PR #23, at 1086c696: NEGATIVE, F1 to F4 MINOR, residue RS1.

Both branches are `fuzz-receive-paths`, local only. Nothing is pushed or posted, and no comment was posted in any round. No commit has a trailer or footer.
Receipts are in `receipts/round5/`, and the scratch is `$VALIDATION_STORAGE/tsnfuzz/r5/`.
The restart cut the earlier round-5 session before it changed any file, so this round started from the round-4 heads. Both working trees were clean.

## The stop handling, as it now works (both repos' fuzz/run_job.sh)

The trap is installed before setup, so a stop at any point gives exit 5.

| Part | What it does |
|---|---|
| The steps | Each step runs as a background child and is waited for by `wait_for_child`. The setup step (the lock wait, the build, the seeding) comes first, then libFuzzer. |
| The setup step | Starts under `set -m`, in a process group of its own, so the trap's one `kill -TERM -- -PGID` ends all of its processes: the subshell, flock, cmake, the compilers. |
| libFuzzer | Stays in the script's process group, so a signal to the group reaches it directly, even when the job inherited SIGINT ignored (see "Found and fixed during this round" below). |
| `track_step` | Records each step as the trap's target, and signals it at once if a stop came before it could be. |
| The trap | Only records the stop and signals the step. `\|\| :` keeps it from failing under `set -e` after the step has exited, so a late stop cannot change the classification. |
| A recorded stop | With no artifact, it gives 5, whatever status libFuzzer exited with. |

## tsn-c-stack (a1c4441..fabf364, 5 commits, under fuzz/ and docs/FUZZING.md)

| Commit | Subject |
|---|---|
| bbc8e79 | Handle a stop at any point of a fuzz job by ending the running step's process group, and refuse a FUZZ_WORK built from another checkout |
| 484f523 | Name exactly the seed path that was refused, with no empty last component |
| e71b75e | Find capture repeats after the cut to one record, and report a cut once, naming the capture |
| ec737f8 | Document stops during setup, one FUZZ_WORK per checkout and the importer's cut and self-test |
| fabf364 | Keep libFuzzer in the job's process group, so a SIGINT to the group reaches it even when the job inherits SIGINT ignored |

| Finding | Cause | Fix | Verification (receipts/round5/tsn-c-stack/) |
|---|---|---|---|
| N1 a repeated stop exits 1 | The trap's `kill` failed under `set -e` once libFuzzer was reaped, and the trap was reset to the default afterwards | `\|\| :` on the trap's kill. The trap stays in place to the end and only records and signals, so a late stop leaves the classification alone. | `repeat_stop_probe.sh … 20`: exit 5 in 20 of 20 trials, with no exit 1 or 143 (tsn-repeat.txt). |
| N2 a stop during setup exits 143 and leaves setup running | No trap during setup | The trap comes before setup, and the setup step is its own process group (above). | `stop_probe.sh`: setup-term-script and setup-term-group both exit 5 with 0 setup processes left. The six fuzzing-phase stops all exit 5 with 0 libFuzzer left. timeout gives 124 with 0 left, and a normal run gives 0 (tsn-stop.txt). The launch window is closed by `track_step`. |
| RS1 FUZZING.md self-test line | | Now the exact text the reviewer gave. | |
| RS2 run_job.sh comma splice | | The exit-5 header line is rewritten as two sentences. | |
| S7 deduplicate after the cut | | **Taken.** Frames are cut to one record before repeats are found, so the count equals the seeds written. | cut-report-plants.txt: dedupe-before-cut KILLED. |
| S9 refused-path message | | **Taken.** It prints `OUTPUT_DIR/DIR` with no trailing slash when no name is given. | |
| S10 cut report naming no file, twice per ADP frame | | **Taken.** The cut is reported once per seed, with the capture, after deduplication. | The self-test requires one report naming `long.pcap`, and no report for a 255-octet frame. R973-4's two cut plants and three of mine (boundary `>=`, dedupe-before-cut, unnamed report) were re-applied on the moved lines: all KILLED. R973-4's other five importer plants are KILLED as published. |
| S1 hosted smoke job, S3 stray expiries | | Not taken. S1 needs a workflow change, so it is left to an owner decision. | |

## lwSRP (1086c69..9f54129, 5 commits, under fuzz/ and doc/fuzzing.md)

| Commit | Subject |
|---|---|
| 6a9005b | Handle a stop at any point of a fuzz job by ending the running step's process group, and refuse a FUZZ_WORK built from another checkout |
| efe7bcc | Name exactly the seed path that was refused, with no empty last component |
| c863328 | Find capture repeats after the cut to one record, and report a cut once, naming the capture |
| d72e8e5 | Document stops during setup, one FUZZ_WORK per checkout and the importer's cut and self-test |
| 9f54129 | Keep libFuzzer in the job's process group, so a SIGINT to the group reaches it even when the job inherits SIGINT ignored |

| Finding | Fix | Verification (receipts/round5/lwSRP/) |
|---|---|---|
| F1 a stop during setup gives 143 or 130 | As tsn-c-stack N2. | `probe_signals.sh`: term-setup exits 5 with 0 flock waiters left, and int-group-setup exits 5. The six fuzzing-phase cases all exit 5 with no libFuzzer alive (lw-signals.txt). `probe_planted_crash.sh`: a planted crash gives 1 and a clean run gives 0 (lw-planted.txt). |
| F2 a false reason in the trap comment | The comment now says what is true. The trap sends SIGTERM to the step, and libFuzzer stops on SIGTERM as on SIGINT. libFuzzer stays in the script's group so that a group signal also reaches it directly. | `probe_fuzzer_sigint.sh`: SigCgt SIGINT and SIGTERM, and SIGINT to libFuzzer alone gives 5 (lw-fuzzer-sigint.txt). |
| F3 dead `stopping=false` | It is gone. `interrupted` is set only in `wait_for_child` and by the trap, and `stopped` is initialised once, where the trap is installed. | Reading the diff. |
| F4 refused directory path with a trailing slash | `seed_path` prints the same form as the `snprintf` that failed. | `probe_seed_path.py`: "…/mrpdu" for the directory and "…/mrpdu/msrp-00" for the file, both rc=1 (lw-seed-path.txt). |
| RS1 timeout wording | Now the exact text the reviewer gave. | |
| S1 cut boundary unpinned | **Taken.** A 65535-octet MRPDU must give no report. | Boundary `>=` and the cut-length plant re-applied on the moved lines: KILLED (cut-report-plants.txt). R974-4's other five plants: KILLED. |
| S2 repeats on the uncut MRPDU | **Taken.** As tsn-c-stack S7. | dedupe-before-cut KILLED. |
| S3 a FUZZ_WORK used by another checkout | **Taken, in both repos.** Setup refuses a build whose CMake source is another checkout (exit 3), and the docs say one FUZZ_WORK per checkout. | `probe_planted_crash.sh`: the head's script on the plant copy's FUZZ_WORK now exits 3 instead of fuzzing the planted code. |
| S7 `-interrupt_exitcode=72` | Not taken. libFuzzer does not recognise that flag (R973-3), and a recorded stop now gives 5 whatever libFuzzer's status. | |
| S4 record decoder, S5 seed stamp | Not taken. The seed-identity probe still shows identical seeds across builds. | lw-seed-identity.txt |
| S6 evidence pointers | This page cites paths relative to this output directory. | |

## Found and fixed during this round

**The regression:** my first fix (bbc8e79 / 6a9005b) put libFuzzer in its own process group too.
- R973-3's and R974-3's signal probes start the job from a non-interactive shell, so it inherits SIGINT ignored, and Bash cannot trap it.
- A SIGINT to the group then never reached libFuzzer, and the job ran to its time limit with exit 0 (before-follow-up/int-group-regression.txt).
- Round 4 did not have this, because libFuzzer shared the group.

**The fix:** fabf364 / 9f54129 keep libFuzzer in the script's group, and only setup gets a group of its own. All signal probes were then re-run:
- R973-4's `stop_probe` and `repeat_stop_probe`;
- R974-4's `probe_signals`, `probe_fuzzer_sigint`, `probe_seed_path` and `probe_planted_crash`;
- R973-3's `probe_signals`;
- R974-3's `probe_run_job` and `probe_timeout_term`.

Every stop case gives 5, or `timeout`'s 124 under `timeout`.

**What the docs now state:** a job started with SIGINT ignored also ignores a SIGINT sent to the script alone. SIGTERM always stops it, and a SIGINT to the group still stops libFuzzer.

## Earlier rounds' probes, re-run at these heads

**tsn-c-stack:**
- R973-3 `probe_guard` (5 cases, exit 2, nothing written), `probe_reseed`, `probe_oracles` (O1 to O3), `probe_smoke` (0 warnings, 4 jobs exit 0) and `probe_seed_paths` (34 seeds in a 500-character directory).
- R973-2 `probe_order_status` (O1, O2, L, S1 exit 3, S2 exit 4), `probe_oracles` (V1 to V3 DETECTED; V4 MISSED, as documented) and `probe_runjob` A and B (exit 5 both). Case C stops on the probe's own `find`, and `probe_guard` covers it.
- R973-1 M01 to M16: all 16 DETECTED.

**lwSRP:**
- R974-3 `probe_finding` (1, then 0) and `probe_leaveall_check` (rc 77).
- R974-2 shared-artifact (5, 5), `plant_retained_join` (DETECTED, 0 files in the tree) and seed identity.
- R974-1 `mutants.sh`: 5 of 5.
- R974-3 `mutate_importer`: 17 of 17 KILLED.
- R974-2 importer mutants: 8 of 8 KILLED.

## Campaign and gates

**Campaign:**
- 10 minutes for all 16 configurations, with 3 workers each, at heads fabf364 and 9f54129.
- About 819 M executions: 636.4 M lwSRP and 182.3 M tsn-c-stack.
- All 48 jobs exit 0, with no artifact. Still no real defect, and no library source changes.

**Gates:**
- **lwSRP:** all 19 checks pass.
- **tsn-c-stack:** every runnable gate passes, including privacy over 90 commits.
- **tsn-c-stack, failing as at base:** the 7 gates that need `clang-18` fail as at base bf02d81.

**Housekeeping:**
- Two probe crash inputs, written into a scratch working directory, were moved into `receipts/round5/probe-cwd-artifacts/` with logged-mv.sh.
- The gate scripts' ignored `__pycache__` and the disposable plant builds were removed with logged-rm.sh.
- Both trees are clean, including ignored files. Scratch is 4.7 GB of 8.

## Filler queue (filler-job-donorfuzz.sh)

**Unchanged:** the interface, the log and artifact paths, and exit codes 0 to 5.

**Changes:**
1. **Stops during setup:** a stop during setup now gives 5, not 143. No build, flock or libFuzzer outlives a stopped job.
2. **One FUZZ_WORK per checkout:** a FUZZ_WORK whose build was configured from another checkout's source is refused with exit 3. filler-prep-donorfuzz.sh already keeps one FUZZ_WORK per tag and source tree, so it is unaffected.
3. **Prep tags:** they must be rebuilt at the new heads, `tsn-c-stack-fabf364d` and `lwSRP-9f541293`.

## Still open for the manager

- tsn-c-stack S1: an owner decision on a hosted fuzz smoke job.
- Second independent reviews.

---

# Round 4 (superseded): review findings closed, finding by finding

Reviews answered:
- R973-3 on tsn-c-stack PR #45, at 98e0e610: NEGATIVE, F1 to F4 MINOR, residues RS1 and RS2.
- R974-3 on lwSRP PR #23, at 6dc02c22: NEGATIVE, N1 to N4 MINOR, residues RS1 to RS3.

Both branches are `fuzz-receive-paths`, local only. Nothing is pushed or posted, and no comment was posted in any round.
Receipts are in `receipts/round4/`, and the scratch is `$VALIDATION_STORAGE/tsnfuzz/r4/`.
The restart cut the earlier round-4 session before it changed any file, so this round started from the round-3 heads. Both working trees were clean.
No commit has a trailer or footer.

## tsn-c-stack (98e0e61..a1c4441, 4 commits, under fuzz/ and docs/FUZZING.md)

| Commit | Subject |
|---|---|
| 7404c3b | Forward a stop sent to a fuzz job to libFuzzer, so the job exits 5 and leaves no libFuzzer running |
| 16ff036 | Refuse a seed path that does not fit instead of cutting it, and allow paths up to Linux's PATH_MAX |
| 2cb5858 | Check the importer's reports and refusal exit status in its self-test, and stop a local name hiding frames() |
| a1c4441 | Document the stop forwarding, the artifact name fields, stale seeds and the diffutils prerequisite, and rewrap the MAAP header |

| Finding | Cause | Fix | Verification (receipts/round4/tsn-c-stack/) |
|---|---|---|---|
| F1 a queue's SIGTERM gives 143 and can orphan libFuzzer | libFuzzer ran in the foreground, and a non-interactive Bash dies on SIGTERM before classifying | libFuzzer runs in the background. A trap on INT and TERM forwards SIGTERM to it (SIGINT is ignored by a background job of a non-interactive shell), and `wait_for_fuzzer` waits again after a trapped signal until it has libFuzzer's own status. The comment is now "libFuzzer exits 72 when SIGINT or SIGTERM interrupts it". The non-existent flag is no longer named. | `probe_signals.sh`: TERM to the script, TERM to the group, INT to the group and TERM to libFuzzer each give exit 5, with no libFuzzer left running. `timeout 8` gives timeout's own 124, with libFuzzer stopped. The probe's last lines stop on its own unbound `fuzzer_flag` after the cases (probe-signals.txt). |
| F2 self-test claims every rule but checks no report or exit | It never read stderr or ran `main()` | `run_case` captures stderr, so the self-test prints no unlabelled noise, and asserts every report. A truncated frame or header must name the file and the octet; a cut frame must name its length; clean cases must produce no report. `main()` takes argv, and each refusal is run through it, requiring exit 1 and the file name. The docstring states exactly these rules. | `probe_importer.py`: P1 to P4 all CAUGHT. R973-2's I1 to I6 and my 11 extra plants are still all caught. |
| F3 `make_seeds` truncates long paths, exits 0 | Unchecked `snprintf` into 512 octets | `seed_path()` builds every path. It refuses one that does not fit with "make_seeds: path too long: …" and exit 1. The buffer is `SEED_PATH_MAX 4096u` (Linux's PATH_MAX, spelled because ISO C does not declare it). | `probe_seed_paths.sh`: the 500-character directory now writes all 34 seeds, rc 0. A 4085-character directory exits 1 naming the path (../seed-path-refusal.txt). |
| F4 local `frames` hides `frames()` | | Renamed `case_frames`. `synthetic_capture` has a docstring, and failure messages say `le` or `be`. | `grep -n "^\s*frames\s*=" fuzz/import_pcap.py` finds nothing. |
| RS1 two "So" sentences | | Merged as the reviewer gave. One more sentence (S8) says that seeds `make_seeds` no longer writes stay until a new FUZZ_WORK. | |
| RS2 MAAP header width; importer sentence order | | Rewrapped at 78 columns. The cut sentence now follows the truncation sentence. | |
| S7 deduplicate on the cut payload | | Not taken. Counting files would hide the de-duplication that R973-2's I2 plant checks, and the cut is now reported. | |
| S1 hosted smoke job, S3 stray expiries | | Not taken. S1 would change the workflow, so it is left to an owner decision. | |

**Docs:**
- docs/FUZZING.md now names diffutils (for `cmp`) instead of findutils.
- It defines START (Unix seconds) and PID (the script's process ID) in the artifact name.
- Its exit 5 row covers the script, its group and libFuzzer, and says that under `timeout` the command reports 124.

**Also re-verified at this head (all DETECTED, CAUGHT or as documented):**
- R973-3 `probe_guard` (5 cases, exit 2, nothing written), `probe_reseed`, `probe_oracles` (O1 to O3) and `probe_smoke` (4 jobs, exit 0, 0 artifacts, 0 build warnings).
- R973-2 `probe_order_status` (O1, O2, L, S1 exit 3, S2 exit 4) and `probe_oracles` (V1 to V3 DETECTED; V4 MISSED, as documented).
- R973-2 `probe_runjob` A and B (B now exits 5 in both cases). Case C stops on the probe's own `find`, and `probe_guard` covers it.
- R973-1 M01 to M16, all DETECTED, against the round-2 corpora.

## lwSRP (6dc02c2..1086c69, 4 commits, under fuzz/ and doc/fuzzing.md)

| Commit | Subject |
|---|---|
| 8e635ad | Forward a stop sent to a fuzz job to libFuzzer, so the job exits 5 and leaves no libFuzzer running |
| 7e85d75 | Refuse a seed path that does not fit instead of cutting it, and allow paths up to Linux's PATH_MAX |
| 6cfe447 | Check the importer's reports, refusal exit status, empty and long MRPDUs in its self-test, and report a cut MRPDU |
| 1086c69 | Document the stop forwarding, the artifact name fields and the diffutils prerequisite, and rewrap the driver header |

| Finding | Fix | Verification (receipts/round4/lwSRP/) |
|---|---|---|
| N1 a queue's SIGTERM gives 143 | As tsn-c-stack F1. | `probe_run_job.sh`: term-fuzzer, term-group and int-group all exit 5, with no libFuzzer left; foreign-crash exits 5; reseed restored; both symlink guards exit 2 with nothing created. `probe_timeout_term.sh`: 124 from timeout, and the log records "run interrupted". `probe_finding.sh`: a planted crash exits 1, and a clean run beside a foreign crash exits 0. |
| N2 prerequisites name findutils, omit diffutils | doc/fuzzing.md links GNU diffutils instead of findutils. The script uses no findutils tool. | The doc checks pass. |
| N3 PR body campaign figures from the previous head | **Manager-owned, since I may not edit PRs.** This round's campaign ran at the new heads. Suggested PR text: "Campaign at 1086c69: 10 minutes for each of the twelve configurations, three workers each, 451.5 million executions; every job exited 0 with no artifact." | campaign-totals.txt. |
| N4 importer self-test readability | (a) The local is now `case_frames`. (b) `synthetic_capture` has a docstring naming its parameters. (c) Failure messages say `le` or `be`. | `mutate_importer.py`: all 17 KILLED, including the two former survivors (see S1). |
| RS1 "So" order | Swapped, as the reviewer gave. | |
| RS2 START and PID undefined | Defined in the guide and the script header. | |
| RS3 driver header ragged | Rewrapped. It now also says that a retained port refuses receive and local declarations (S4). | |
| S1 two importer rules unstated | **Taken.** The docstring now states that a frame needs an MRPDU octet after its EtherType, and that an MRPDU over 65535 octets is cut and the cut reported (the cut is now reported, as in tsn-c-stack). The self-test adds an empty-MRPDU frame and a 71680-octet MRPDU. | `short pdu kept` and `record cap 16` KILLED. My report and exit plants (cut, frame and header reports deleted; refusal exits 0) are all KILLED (importer-report-mutants.txt). R974-2's 8 mutants are all KILLED. |
| S3 one seed stamp per build | Not taken. `seed_identity_probe.sh` again shows byte-identical seeds across the three builds. | lw-seed-identity.txt |
| S6 pass `-interrupt_exitcode=72` | Not taken. R973-3 showed libFuzzer does not recognise that flag, and 72 is its fixed status. | |
| S2 record decoder | Not taken. | |
| S5 evidence pointers, "runs 4" | The campaign totals header now explains the column: the three jobs plus each configuration's 1-second prebuild run. Pointers in this page are relative to this output directory. | campaign-totals.txt |

**Also re-verified at this head:** R974-2 `runjob_shared_artifact_probe` (exit 5 both), `plant_retained_join` (DETECTED; replay and minimise left 0 files in the tree), R974-3 `probe_leaveall_check` (rc 77) and R974-1 `mutants.sh` (5 of 5 DETECTED).

## Campaign and gates

**Campaign:**
- 10 minutes for all 16 configurations at once, with 3 workers each, through the committed `fuzz/run_job.sh`, at heads a1c4441 and 1086c69.
- About 570 M executions: 451.5 M lwSRP and 118.7 M tsn-c-stack. All 48 jobs exit 0, with no artifact of any kind.
- Still no real defect, and no library source changes.

**Gates** (receipts/round4/gates-*):
- **lwSRP, at 1086c69:** all 19 checks pass.
- **tsn-c-stack, at a1c4441:** every runnable gate passes, including privacy over 85 commits.
- **tsn-c-stack, failing as at base:** the 7 gates that need `clang-18` fail as at base bf02d81 and in every earlier round.

**Housekeeping:**
- Two planted-defect crash inputs that reviewer probes wrote into their working directory went to `receipts/round4/probe-cwd-artifacts/`. I moved them with logged-mv.sh; this round the probes ran from a scratch directory, not a checkout.
- An ignored `scripts/__pycache__/` left by the tsn-c-stack gate scripts was removed with logged-rm.sh.
- Both trees are clean, including ignored files.

## Filler queue (filler-job-donorfuzz.sh)

**The interface is unchanged:**
- The arguments `run_job.sh HARNESS SEED [SECONDS [BUILD]]`, the log path and the artifact directory.
- Exit codes 0 to 5 keep their meanings.

**What changed in behaviour:** a SIGTERM or SIGINT the queue sends to the job (its PID or its process group) now reaches libFuzzer, so the job exits 5 and leaves no orphan. A queue that wraps jobs in `timeout` sees `timeout`'s own 124.

**Prep tags:** they must be rebuilt at the new heads, `tsn-c-stack-a1c44411` and `lwSRP-1086c696`.

## Still open for the manager

- lwSRP N3: the PR #23 campaign paragraph (suggested text above).
- tsn-c-stack S1: an owner decision on a hosted smoke job.
- Second independent reviews.

---

# Round 3 (superseded): review findings closed, finding by finding

Reviews answered:
- R973-2 on tsn-c-stack PR #45, at 4090be7: NEGATIVE, N1 to N7 MINOR, residues R1 and R2.
- R974-2 on lwSRP PR #23, at 2b6672b0: NEGATIVE, F1 to F3 MINOR, residues RS1 to RS3.

Both branches are `fuzz-receive-paths`, local only. Nothing is pushed or posted, and no comment was posted in any round.
Receipts are in `receipts/round3/`, and the scratch is `$VALIDATION_STORAGE/tsnfuzz/r3/`.
The restart cut the earlier round-3 session before it changed any file, so this round started from the round-2 heads. Both working trees were clean.

## tsn-c-stack (4090be7..98e0e61, 5 commits, under fuzz/, docs/FUZZING.md and CHANGELOG.md)

| Commit | Subject |
|---|---|
| cbc0b7c | Check the ACMP EtherType and the MAAP version word against spec-spelled values in the fuzz fakes |
| 40dd661 | Classify each fuzz run by its own artifacts, refresh changed seeds, guard the checkout by physical path and report interruptions |
| bbd7c83 | Make the capture importer's self-test compare every seed's name and content across all its rules, and report cut frames |
| a886b3c | Document run-named artifacts, exit status 5, refreshed seeds and the importer self-test, and narrow the timer claim to ADP and MAAP |
| 98e0e61 | Name the importer self-test's capture builders synthetic_frame and synthetic_capture, as before |

98e0e61 restores the round-2 helper names, which the reviewer's `probe_order_status.sh` imports.

| Finding | Cause | Fix | Verification (receipts/round3/tsn-c-stack/) |
|---|---|---|---|
| N1 regenerated seeds never reach the corpus | `add_seeds` copied only absent names | It copies when the corpus copy is absent or differs (`cmp -s`). | `probe_runjob.sh` A: "corpus took the regenerated seed" (82 octets in both). |
| N2 a concurrent job's artifact changes another job's exit | The run was classified by any file newer than a marker in the shared directory | Each run's `-artifact_prefix` is its own run name, `SEED-START-PID-`, so artifacts are `RUN-KIND-HASH`. The run is classified by those files alone. The log header names the prefix. | `probe_runjob.sh` B: exit 5 alone and exit 5 with another job's `crash-` file. `probe_order_status.sh` S2: a hang gives exit 4, with a run-named `timeout-` input. The M07 plant run through `run_job.sh` gives exit 1, with a run-named `crash-` input (runjob-m07-finding.txt). |
| N3 symlinked checkout bypasses the guard | The logical `pwd` was compared with the physical `realpath` | `source_dir` uses `pwd -P`, so both sides are physical. | Case C, run by hand after the probe stopped on its own `find` of the never-created directory: direct path exit 2, symlinked path exit 2, and FUZZ_WORK given through the symlink exit 2; nothing written (probe-runjob.txt). |
| N4 importer self-test checks few rules | It checked file names, one magic and one byte order | The self-test compares every seed written, name and content, against values spelled in the test. Its cases: all four magics in both byte orders, link-type, short and pcapng refusals, C-tags and stacked S-tags, other EtherTypes and subtypes, repeats (the count is now the number of frames written), address rewriting for an individual and a group destination, a frame longer than 255 octets (now also reported, S5), and truncated frames and record headers (the truncated frame is a real AVTP frame, so writing it would show). | `probe_import.sh`: I1 to I6 all CAUGHT. 11 more plants of mine, all KILLED: S-tag, source kept, group destination replaced, record op, record length, ADP routing, 255-octet cut, other EtherType, big-endian magic, short-file check, truncated frame written (importer-extra-mutants.txt). |
| N5 ACMP EtherType against the core constant | `ACMP_ETHERTYPE` from acmp.h | `AVTP_ETHERTYPE`, 0x22F0 spelled in pdu_layout.h (IEEE 1722-2016 Table 5). | `probe_oracles.sh` V1 DETECTED ("sent ACMPDU has the AVTP EtherType"); V2 still DETECTED. |
| N6 `MAAP_VERSION_LENGTH` dead, maap_version unchecked | The check masked off the version | `MAAP_VERSION 1` and `MAAP_CONTROL_DATA_LENGTH 16` now compose `MAAP_VERSION_LENGTH`, and the whole 16-bit word is checked: "sent MAAPDU has maap_version 1 and control_data_length 16" (IEEE 1722-2016 B.2.3, B.2.1). No unused macro remains in fuzz/. | V3 DETECTED. Unused-macro scan of pdu_layout.h, fuzz_ops.h and every fuzz/*.c: none. |
| N7 timer-window claim for ACMP | The CHANGELOG said "and timer window" for every fake | The CHANGELOG now says "the ADP and MAAP fakes check each timer's window", matching docs/FUZZING.md. The ACMP fake still has no timer check. | V4 MISSED, as the narrowed text now says it would be. |
| R1 fuzz_acmp_adp.c header | | The header is reworded to the exact text the reviewer gave. | |
| R2 `FUZZ_ACMP_INDEX_SPAN` comment | | The comment is reworded to the exact text the reviewer gave. | |
| S5 frames past 255 octets cut silently | | The cut is reported and covered by the self-test. | |
| S6 interruption reported as setup failure | | New exit 5: libFuzzer's interrupt status 72, with no artifact. | B above: exit 5. |

**Also re-verified at this head:**
- R973-1's `mutation_probe.sh` with its `mutations.tsv`: M01 to M16 all DETECTED (mutation-probe-M01-M16.txt).
  - R973-1's reference corpus is no longer in its packet, so the corpus root was my round-2 campaign corpora.
  - A first run made with the missing corpus left M07 undetected in 90 s from an empty corpus; with a corpus, ASan catches it.
- `probe_order_status.sh`: O1, O2, L, S1 (exit 3) and S2 (exit 4) all as documented.

**Suggestions not taken:**
- S1, a hosted fuzz smoke job: it would change `.github/workflows/quality.yml`, so it is left to an owner decision.
- S3, stray expiries: not done.

## lwSRP (2b6672b0..6dc02c2, 6 commits, under fuzz/ and doc/fuzzing.md)

| Commit | Subject |
|---|---|
| 3a08ceb | Classify each fuzz run by its own artifacts, refresh changed seeds, guard the checkout by physical path and report interruptions |
| f2d4811 | Make the capture importer's self-test compare every seed's name and content across all its rules |
| 5751371 | State the fuzz port count per option set, name the path of a failed seed write and check each LeaveAll's type |
| b949b42 | Document run-named artifacts, exit status 5, refreshed seeds, the importer self-test and the one-port end-station set |
| 311921e | Name the importer self-test's capture builders synthetic_frame and synthetic_capture, as in tsn-c-stack |
| 6dc02c2 | Wrap the three stateful harness headers to the file width (comments only) |

| Finding | Cause | Fix | Verification (receipts/round3/lwSRP/) |
|---|---|---|---|
| F1 importer self-test misses 6 of 8 plants | It compared file names only | Same design as tsn-c-stack N4. Every seed's name and content (record op, length and payload; parser seed application octet) is compared with values spelled in the test, across all four magics in both orders, link-type, short and pcapng refusals, tags, other EtherTypes, repeats (the count is now the number of PDUs written) and truncations. | `importer_selftest_mutants.sh`: all 8 KILLED. 6 more plants of mine, all KILLED: S-tag, MMRP application octet, big-endian magic, truncated frame written, header truncation raising, short-file check (importer-extra-mutants.txt). |
| F2 a concurrent job's artifact turns a clean job into a finding | As tsn-c-stack N2 | As tsn-c-stack N2, plus exit 5 for interruption, the N1 seed refresh and the N3 physical-path guard. | `runjob_shared_artifact_probe.sh`: mmrp without a planted file and mvrp with one both exit 5, with 0 reports in either log (lw-shared-artifact.txt). |
| F3 "three ports" stale for end-station | Headers predated `MRP_FUZZ_PORTS=1` | mrp_driver.h, fuzz_msrp.c, fuzz_mvrp.c and fuzz_mmrp.c now say "three ports, or one in the end-station option set". fuzz_record.h notes that one port takes every value. The make_seeds exchange comment says port 1, or port 0 with one port. The doc/fuzzing.md MSRP row now reads "propagation between ports except in the one-port end-station set". | `grep -n three fuzz/*.c fuzz/*.h doc/fuzzing.md` leaves only option-set counts, the three-bit priority and "three ports" qualified. |
| RS1 "base revision" | | Now "pull request 22", linked. | doc checks pass |
| RS2 importer docstring grammar | | Reworded to the exact text the reviewer gave. | |
| S3 make_seeds exchange write error names no path | | `put_record` reports the path through `fail_path`. | |
| S4 `on_leaveall` has no type check | | It now requires a known attribute type. | Seeds replay with exit 0 in all three builds. |

**Also re-verified at this head:**
- R974-1's `mutants.sh`: all 5 DETECTED (lw-mutants.txt).
- R974-2's `plant_retained_join.sh`: DETECTED, and replay and minimise left 0 files in the tree (lw-plant-join.txt).
- `seed_identity_probe.sh`: the three option sets write byte-identical seeds (lw-seed-identity.txt).

**Not done:**
- S1, one seed stamp per build: the identity probe shows the three builds' seeds are identical, so the shared stamp stays.
- S2, a record decoder.
- RS3, the PR body: I may not edit PRs, so it is left to the manager.

## Campaign and gates

**Campaign** (receipts/round3/campaign-*.txt and campaign-job-logs.tar.zst):
- 10 minutes for all 16 configurations at once, with 3 workers each, through the committed `fuzz/run_job.sh`, at heads 98e0e61 and 311921e. 6dc02c2 changes only the three headers' comments, and it rebuilds without a warning.
- About 864 M executions. All 48 jobs exit 0, with no artifact of any kind.
- Still no real defect, and no library source changes.

**Gates** (receipts/round3/gates-*):
- **lwSRP, at 311921e (6dc02c2 is comments only):** all 19 checks pass, including both unit profiles, behave, equivalence (0 different PDUs) and the doc checks.
- **tsn-c-stack, at 98e0e61:** every runnable gate passes, including GCC and Clang-sanitizer tests, the coverage ratchet, static analysis, graphs, the RV32 bare-metal gate, licence and privacy (81 commits).
- **tsn-c-stack, failing as at base:** the 7 gates that need `clang-18` fail as at base bf02d81. They read only src/, include/, tests/ and examples/, which no round touches.
- **Commit metadata:** every commit this round carries the repository identity and a one-line message.

**Housekeeping:** the reviewer's `probe_oracles.sh` replays without an artifact prefix, so it wrote two planted-defect crash inputs into my shell's working directory, the lwSRP checkout. I moved them into `receipts/round3/tsn-c-stack/oracle-probe-artifacts/` with logged-mv.sh. The tree is clean.

**Process slip:** one removal, of copied seed stamps in my scratch campaign directory, ran via `find -delete` rather than logged-rm.sh. It is logged late in disk-cleanup.log.

## Filler queue (filler-job-donorfuzz.sh)

**Kept:**
- The interface `run_job.sh HARNESS SEED [SECONDS [BUILD]]`.
- The log path, now appended, with a header naming the run's artifact prefix.
- The artifact directory.
- Exit codes 0 to 4.

**Changed:**
1. **Artifact names:** they now start with the run name, `SEED-START-PID-`. The filler's `find -newer` copy still collects them, but it also collects a concurrent sibling's. To keep only its own, the filler can match the prefix in the `=== ... artifacts RUN-*` header of the run's log.
2. **New exit 5:** libFuzzer was interrupted by a signal, with no artifact. It is not a finding.
3. **Prep tags:** the prep must be rebuilt at the new heads, `tsn-c-stack-98e0e610` and `lwSRP-6dc02c22`. The four end-station lines from round 2 still apply.

## Still open for the manager

- RS3, PR #23 body: "MSRP (Talker, Listener and Domain on three ports, or one in the end-station option set)".
- tsn-c-stack S1: an owner decision on a hosted smoke job.
- Second independent reviews.

---

# Round 2 (superseded): review findings closed, finding by finding

Reviews answered:
- R973-1 on tsn-c-stack PR #45, at head fc3569a: NEGATIVE, F1 MAJOR, F2 to F7 MINOR, R1 residue.
- R974-1 on lwSRP PR #23, at head ccec251: NEGATIVE, F1 to F7 MINOR, R1 residue.

Both branches are `fuzz-receive-paths`, local only. Nothing is pushed or posted; no comment was posted in round 1 or round 2.
Receipts for this round are in `receipts/round2/`, and the scratch is `$VALIDATION_STORAGE/tsnfuzz/r2/`.
The restart cut the earlier round-2 session before it changed any file, so this round started from the round-1 heads. Both working trees were clean.

## tsn-c-stack (fc3569a..4090be7, 5 commits, all under fuzz/, docs/FUZZING.md and CHANGELOG.md)

| Commit | Subject |
|---|---|
| 78acc8f | Make the fuzz fakes check every port call's interface, each sent frame's addresses and each timer's window |
| a0a6601 | Build the fuzz seeds from shared field offsets, the shared sink layout and explained scenario counts |
| fb04600 | Seed fuzz jobs in either order, keep each run's log and give findings, timeouts and setup failures their own exit status |
| 98042bf | Document each harness's exact checks, the job exit statuses, timeout triage and prerequisites |
| 4090be7 | Spell the ACMP multicast destination in the fuzz fake and narrow the oracle-value claim to the checks that make it |

### F1 MAJOR: fake ports check every port call and the Ethernet addresses of sent frames

**Cause:** in round 1 the fakes discarded the `interface` argument of every port except `send`, and checked no MAC address.

**Fix (78acc8f, 4090be7):**
- **Interfaces:**
  - Every ADP port checks `interface == FUZZ_ADP_INTERFACE`: send, timer_start, timer_stop, gptp and link_up.
  - Every MAAP port checks `interface == FUZZ_MAAP_INTERFACE`: send, timer_start, timer_stop and range.
  - Every ACMP port that takes an interface checks `< n_interfaces`: send, timer and gptp. Admit and publish also check the sink's own interface.
- **Addresses:** every sent frame is checked for destination and source.
  - **ADP:** to 91:e0:f0:01:00:00 (IEEE 1722.1-2021 Table B.1), from the entity MAC.
  - **ACMP:** to the same multicast, from `cfg.mac[interface]` of the sending interface.
  - **MAAP:**
    - PROBE and ANNOUNCE go to 91:e0:f0:00:ff:00 (IEEE 1722-2016 B.4, Table B.10).
    - A DEFEND goes to a prober heard in this input: the fake remembers the source of every received frame, up to 64 distinct sources.
    - Every frame comes from the instance MAC.
- The destination values are spelled in the harness, not read from the core headers (`ORACLE_*`), so a wrong core constant fails its own check.

**Docs:** docs/FUZZING.md and the harness headers now state exactly these checks.

**Verification:** I ran the reviewer's `scripts/mutation_probe.sh` with their `scripts/mutations.tsv` and their reference corpus, 90 s per plant (`receipts/round2/tsn-c-stack/`).
- **Results:** all of M01 to M13 are DETECTED. 15 of the 16 plants fail on corpus replay alone; M07 is caught by ASan within the fuzz run.
- **Final head:** M10 to M12 were rerun at 4090be7, the commit that changed the ACMP destination oracle, and are all DETECTED.
- **Two more plants of my own:**
  - M17: DEFEND sent to the multicast address instead of the prober.
  - M18: a zero MAAP source MAC.
  - Both DETECTED.
- **Controls:** with no plant, the reviewer's reference corpus and the freshly generated seeds replay with exit 0 for all four harnesses.

### F2: timer-delay checks per kind

**Fix (78acc8f):**
- **ADP:** `check_delay` reads the timer the core is arming, `a->timer`, and the draw kind, `a->last_draw`, both set before the port call.
  - The advertise timer must be exactly 5000 ms (Milan v1.2 Table 5.50).
  - A startup delay must be at most 2000 ms (5.6.3.5.2).
  - Any other delay must be at most 4000 ms (Table 5.50).
- **MAAP:** while probes remain (`probe_count != 0`, set before the first probe timer, B.3.6.3), the delay must lie in the probe window, 500 to 600 ms. Once all probes are sent, it must lie in the announce window, 30000 to 32000 ms (B.3.4, Table B.8).
- **Why MAAP keys on probe count:** `m->state` changes only after the port call (see `reserve()` and `expire()` in src/maap.c), so it cannot select the window.

**Verification:** M14, M15 and M16 are DETECTED. The seeds replay with exit 0.

### F3: the fuzz_acmp_adp row claimed the owed-bound check

**Fix (78acc8f, 98042bf):** the docs row and the harness header now say that fuzz_acmp_adp makes the fake-port checks and sink invariants of fuzz_acmp, and that the owed-bound check applies to `acmp_rx` only.

**Also, suggestion S2:** the setup now asserts that each sink is bound, names `FUZZ_TALKER_ID(sink)` and has discovery running (`check_bound`).

### F4: seeding drops seeds depending on the order of steps

**Fix (fb04600):**
- **Stamp:** `run_job.sh` regenerates the seeds whenever `seeds/.generated` is older than the `make_seeds` binary. Whether `seeds/` exists no longer decides it.
- **Every start:** each job copies, by name, every seed of `seeds/HARNESS` that the corpus lacks. So imports before or after any job reach the corpus, and a harness with no captured frame still gets its generated seeds.
- **Importer:** `import_pcap.py` refuses a file shorter than a pcap header, or one that is not classic Ethernet pcap, with one line naming it and exit 1. It reports and skips a truncated record, and strips S-tags (0x88A8) as well as C-tags. `--self-test` covers these cases.

**Verification:** `receipts/round2/tsn-c-stack/runjob-probe.txt`, my port of receipt 07 using the reviewer's `gen_pcap.py` captures.
- **Scenario A** (import first): the adp and acmp jobs exit 0; the generated `discover-all` and `message-06` and the captured frame are all in the corpus.
- **Scenario B** (import after a job): the imported seed reaches the corpus.
- **Short file:** exits 1 with one line.

### F5: exit statuses, restart log, prerequisites

**Fix (fb04600, 98042bf):**
- **Exit statuses:** 0 no finding; 1 finding (crash-, leak- or oom- input written); 2 usage, including a `FUZZ_WORK` inside the checkout; 3 setup failure, or libFuzzer stopped without an input; 4 timeout only.
- **How a run is classified:** by the artifacts written during that run, against a marker file, not by libFuzzer's exit code alone.
- **Log:** each run appends to `logs/HARNESS-SEED.log` under a `=== date harness seed seconds` header.
- **Docs:** docs/FUZZING.md has the exit table, the triage rule (replay alone; if it runs in time it was host load; if it hangs again, it is a finding), the note that slow-unit inputs are not findings, and the full prerequisites (Bash, GNU coreutils and findutils, util-linux flock, Python 3).

**Verification (runjob-probe.txt):**
- D, forced setup failure (the build path is a file): rc 3, one message.
- E, forced timeout (a plant spins on a 77-octet frame): rc 4 with a `timeout-` input.
- F, the reviewer's M07 plant: rc 1 with a `crash-` input.
- C, same-seed restart: the log holds 2 runs.
- G, `FUZZ_WORK` inside the checkout: rc 2, and nothing is created.

### F6: readability

**Fix (78acc8f, a0a6601):**
- **Hidden side effect:** `fake_of()` is now `count_port_call()`, with a comment, and `port_calls` documents its purpose in acmp_fake.h.
- **Offsets:** one table, `fuzz/pdu_layout.h` (Ethernet, ADPDU, ACMPDU and MAAPDU offsets, `layout_mac()`), is used by the fakes, the ACMPDU encoder and the seed generator. No bare wire offset or magic EtherType, subtype or length remains in fuzz/*.c.
- **Configuration:** the sink and source interface layout is defined once, as `FUZZ_SINK_INTERFACE()`, `FUZZ_SOURCE_INTERFACE()` and `FUZZ_ACMP_MAC()` in fuzz_ops.h, and used by both `fill_config` and make_seeds.
- **Scenario constants**, each now with a why-comment:
  - `SEED_OWED_BINDS = ACMP_OWED_MAX/2 + 2`: two owed frames per BIND_RX (5.5.3.5.3), so the last two binds are declined. Its loop variable is renamed `command`.
  - `SEED_RETRY_STEPS`: a retry cycle measured in steps (Table 5.26).
  - `SEED_EXPIRY_STEPS`, derived from `ADP_VALID_TIME × 2 s` (6.2.2.5).
  - The stream MAC base (MAAP pool, B.4) and VLAN 2 (the 802.1Q default SR class VLAN).

**Verification:** the seeds still replay with exit 0, and each intermediate commit builds.

**Also, suggestion S4:** docs/FUZZING.md states that the coding standard's closed comment contract covers src/, include/, tests/ and examples/ only, and that fuzz/ files use prose headers.

### F7: CHANGELOG entry

**Fix (98042bf):** one Unreleased line. It names the four harnesses, the checks, the seed generator, the dictionary, the importer, `run_job.sh` with its exit statuses, `fuzz-jobs.txt` and docs/FUZZING.md. It also states that no library source, header or test changes.

### R1 residue: PR body "Closes #46."

**Not done:** I may not post or edit PRs, so this is left to the manager.

### Suggestions not taken

- **S1:** a hosted smoke job for fuzz/. This changes `.github/workflows/quality.yml`, so it needs an owner decision.
- **S3:** stray-expiry delivery. The harnesses keep modelling a correct port; the lines it would reach stay unexecuted, as in round 1.

## lwSRP (ccec251..2b6672b, 6 commits, all under fuzz/, doc/fuzzing.md and CHANGELOG.md)

| Commit | Subject |
|---|---|
| 9dc4b35 | Build an end-station fuzz option set with one-port participants and take the scale definitions from the library build |
| eee30c4 | Seed fuzz jobs in either order, add the end-station jobs and give findings, timeouts and setup failures their own exit status |
| be84a29 | Correct the In, Mt, Mt ThreePackedEvents value in the MRPDU fuzz dictionary |
| 27dfd39 | Strip S-tags, name each parser seed by its application and refuse short captures in the fuzz capture importer |
| 47ad514 | Check that a retained port refuses declarations and state the fuzz driver's weighting, limits and issue |
| 2b6672b | Document the fuzz option sets, job exit statuses, timeout triage and prerequisites |

### F1: the campaign claim omitted two configurations

**Cause:** round 1 ran six of the eight configurations, with the round-1 job script.

**Fix:** this round's campaign ran all twelve lwSRP configurations (the eight of round 1, plus the four end-station ones) for 30 minutes each, with the head job script. The totals have one row per configuration; see "Round-2 campaign" below and `receipts/round2/campaign-totals.txt`.

**Not done:** the PR #23 body still carries the round-1 claim. I may not edit it, so the manager should replace it with this round's twelve rows.

### F2: "both option sets" undefined; end-station switches not covered

**Fix (9dc4b35, eee30c4, 2b6672b):**
- **Definition:** doc/fuzzing.md now defines the option sets in a table.
  - default: every option off, the IEEE 802.1Q Table 10-4 profile.
  - milan-scale: LWSRP_MILAN and LWSRP_SCALE on.
  - Together these two are the issue's two option sets: both Registrar profiles and both scale settings.
- **New end-station set:** LWSRP_SCALE plus the five switches of doc/tester.md, "Test the end-station switches", exactly as that command passes them.
  - The stateful harnesses run it with one-port participants (`MRP_FUZZ_PORTS=1`), since LWSRP_ONE_PORT_MAP acts only on one-port participants.
  - `run_job.sh` accepts `end-station`, and fuzz-jobs.txt has its four lines.

**Verification:**
- `receipts/round2/lwSRP/option-sets.txt` shows the definitions each build compiles with.
- All three builds compile with no warning under `-Werror`.
- The seeds replay in all twelve configurations.
- The 30-minute campaign ran all twelve.

### F3: seeding by directory existence

**Fix (eee30c4):** the same design as tsn-c-stack F4: a stamp newer than `make_seeds`, a copy by name of every missing seed at each start, and no failure when a harness has no seed directory.

**Verification:** the reviewer's `probes/runjob_probe.sh` (`receipts/round2/lwSRP/runjob-probe.txt`), with a capture of MSRP and MVRP frames only.
- **Argument checks:** all six exit 2, and no FUZZ_WORK is created.
- **Case A:** the mvrp and mmrp jobs both exit 0, and 4 generated seeds are present.
- **Case B:** the imported seed reached the corpus.
- **Case C:** a SIGTERM-stopped job exits 3 (stopped without an input, so not a finding). The restart exits 0 and keeps the 691-file corpus and the log.

### F4: importer

**Fix (27dfd39):**
- Strips every C-tag and S-tag, stacked or not.
- Names the mrpdu seeds `capture-APPLICATION-HASH`.
- Refuses a short or non-classic file with one line and exit 1.
- Reports and skips a truncated record.
- Adds a `--self-test`, which is the importer's test.

**Verification:** the reviewer's `probes/pcap_probe.py` (`receipts/round2/lwSRP/pcap-probe.txt`).
- The S-tag case writes an `mmrp` seed.
- The two-EtherType case writes two mrpdu files.
- The short header exits 1 with one line.
- The truncated last record is reported and skipped.
- pcapng is refused.

### F5: doc/fuzzing.md build, run and reproduce

**Fix (2b6672b):**
- **(a)** The minimise command writes `-exact_artifact_path` under FUZZ_WORK.
- **(b)** The doc has the exit table and the timeout triage rule.
- **(c)** Bash, coreutils, findutils, flock and Python 3 are listed, each linked.
- **(d)** Clause 10.12 is added for MMRP.

**Verification:**
- (a): the doc's minimise command run from the checkout root shrank an input from 10 to 7 octets and left 0 untracked files (`minimize-check.txt`).
- The doc checks pass: sentences, references and their self-test, and local links (gates below).

### F6: dictionary token

**Fix (be84a29):** `three_in_mt_mt="\x64"`. All eight ThreePacked tokens now decode, by e1·36 + e2·6 + e3, to their names.

### F7: readability and traceability

**Fix (47ad514, 9dc4b35):**
- **(a)** The TICK comment now says one record advances up to 1024 cs. The LeaveAll draw is 1001 to 1499 cs (`leaveall_draw`), so one record reaches it only for the shorter draws, and two records always do.
- **(b)** The unreachable `default:` has its own label and a why-comment.
- **(c)** fuzz_record.h and the driver state the weighting: five operations take two nibble values each, and port 0 takes six of the 16.
- **(d)** The fuzz CMakeLists reads the root's `set(LWSRP_SCALE_DEFINITIONS ...)` line and evaluates it, and fails configure unless exactly one such line exists. There is no copy left to drift.
- **(e)** Every new fuzz file names `kebag-logic/lwSRP#24`.

**Verification for (d):** with the root line removed, the fuzz configure exits 1 with the message (`option-sets.txt`).

### R1 residue: unlinked tool and format names

**Fix (2b6672b):** AddressSanitizer, UndefinedBehaviorSanitizer and "classic pcap files" are now linked.

### Suggestions

- **S1 (taken):** the driver checks that a port holding a refused PDU refuses local declarations. A plant that drops the `prepared_pdu` test in `mrp_mad_join` is DETECTED (`plant-declaration-on-retained-port.txt`).
- **S3 (taken):** `n_types` is an element count.
- **S4 (taken):** run_job.sh refuses a FUZZ_WORK inside the checkout.
- **S5 (taken):** the importer reports truncated records.
- **S2 (not taken):** a record decoder.

**Mutant controls:** all five of the reviewer's plants are still DETECTED, each by its expected check (`mutants.txt`).

## Filler queue (filler-job-donorfuzz.sh, filler-prep-donorfuzz.sh)

**Kept:**
- The interface `run_job.sh HARNESS SEED [SECONDS [BUILD]]`.
- The log path `FUZZ_WORK/logs/NAME-SEED.log`.
- The artifact directory `FUZZ_WORK/artifacts/NAME/`.
- The meaning of exit 0.

**Changed:**
1. **Exit statuses:** a non-zero exit is no longer always a finding. 1 is a finding; 3 is a setup failure, or a run stopped without an input; 4 is a timeout only (triage by replay). The filler's own exit 3, "prep tree not ready", means "did not run" like run_job's 3.
2. **Log:** it is appended per seed, so `fuzz.log` holds every run of that seed, each under a `===` header.
3. **New lwSRP option set** `end-station`. filler-prep-donorfuzz.sh's lwSRP list should add the four lines `"mrpdu end-station" "msrp end-station" "mvrp end-station" "mmrp end-station"`. Without them, the first end-station job builds under the lock itself, which works but spends that job's time.
4. **Seeds:** the queue's prep tags must be rebuilt at the new heads (tags `tsn-c-stack-4090be74`, `lwSRP-2b6672b0`).

## Round-2 campaign

**Setup:**
- 16 configurations: tsn-c-stack's 4 harnesses, and lwSRP's 4 harnesses × default, milan-scale and end-station.
- 30 minutes each, all at once, with 5 workers each (80 libFuzzer processes).
- Every job ran through the committed `fuzz/run_job.sh`, at heads 98042bf and 2b6672b0.
- Captures were imported before the first job, which exercises the F4 and F3 fix.
- The round-1 corpora were copied in as warm starts.

**Results:**
- About **2.11 billion executions**. All **80 jobs exit 0**.
- **No artifact of any kind:** no crash, leak, OOM, or even timeout.
- So there is still **no real defect**: no regression test or library fix is due, and no library source changes.
- One row per configuration, including milan-scale mrpdu and mmrp and the four end-station ones (lwSRP F1): `receipts/round2/campaign-totals.txt`.
- Every job's exit status: `campaign-job-statuses.txt`.
- All job logs: `campaign-job-logs.tar.zst`.

**Which code ran:**
- No tsn job restarted, so the tsn campaign ran the 98042bf build throughout. 4090be7 then only changes the ACMP destination oracle from the header constant to the same value spelled in the harness.
- The M01-M16 probe ran at 98042bf. M10-M12, the ACMP plants, were rerun at 4090be7.

## Gates at the new heads

**tsn-c-stack** (`receipts/round2/gates-tsn-c-stack/`):
- **Pass at 98042bf:** entity golden and controls, boundary, port contracts, registration controls, licence, traceability, coverage controls, privacy and its self-test, GCC build and tests, the coverage ratchet, Clang sanitizer build and tests, static analysis, graphs, and the RV32 bare-metal gate.
- **Fail, as at base bf02d81 and in round 1:** needles, assertion templates, dependencies, comments, conditionals, acmp-cache and test-inventory. They need the pinned `clang-18`, which this host lacks, and the scripts refuse any other Clang. They read only src/, include/, tests/ and examples/, which neither round touches.
- **Rerun at the final head 4090be7:** licence, privacy and its self-test, and port contracts all pass. Privacy covered 76 commits, including this round's commit metadata.
- **Not run:** the 518-plant mutation campaign, for the same reason.

**lwSRP** (`receipts/round2/gates-lwsrp/`, at 2b6672b0): all 19 checks pass.
- Unit suites in both profiles: 112 tests each, 27348 and 27336 passes.
- Behave in both profiles, plus the dry run.
- Freestanding and embedded.
- Doc checks: sentences, references, reference self-test, local links and graph rendering.
- The equivalence check: 0 different PDUs.

## Still open for the manager

- tsn-c-stack R1: add `Closes #46.` to the PR #45 body.
- lwSRP F1: replace the PR #23 campaign sentence with this round's twelve lwSRP rows.
- tsn-c-stack S1: a hosted fuzz smoke job needs an owner decision.
- Rebuild the filler prep at the new heads, and add the four lwSRP end-station lines (see "Filler queue").
- Obtain the second independent reviews.

Round 2 heads were tsn-c-stack 4090be743af886e0436da1b6c5b35ece80bdc9dc and lwSRP 2b6672b0093bc0df00a1985467e9ccb067e59141.

Round 3 heads were tsn-c-stack 98e0e6100077a55030e0416785581f06cea1bd56 and lwSRP 6dc02c225d0b21f5dd195a03ce5c1757d4f3df20.

Round 4 heads were tsn-c-stack a1c444117e65cff87e92cc2e558389f20a504698 and lwSRP 1086c696f9e23eb42a2db3b46da738a0d4ee1123.

Round 5 heads were tsn-c-stack fabf364d9c40d2cc6de1bd5ea1f1b1c76416e730 and lwSRP 9f5412933d315c8a287ab0c88acf50c81052c85d.

REVIEW READY tsn-c-stack 7d6b53cde3da34068f2b07d41e8af816db4a5eaa lwSRP 1071df8f9b846e6dd30b068e5f3e3fc390a45177
