# A879 handoff: receive-path fuzzing of the donor stacks

## Status (round 6)

**Done. RULING-0755.md's "Must change in round 6" list is done in both repos, and its "Evidence the author owes" is in REVIEW-READY.md. Nothing pushed or posted.**
- **Stop contract:** stated once, as C1 to C8 under each exit table. The row for exit 5 is one sentence, and `run_job.sh` has one header line per status. Its "Stops" comment is mechanism only.
- **The promises the ruling removed are gone from every text:** "at any point", "the step running now", the late-stop rule, the group-SIGINT promise and the exit-3 guard clause.
- **Checkout guard:** deleted in both scripts. C8 says one FUZZ_WORK per checkout, and why.
- **Stop message after setup:** "stopped by a signal, with no artifact; see LOG".
- **tsn-c-stack importer:** the cut value is `record`.
- **Residues:** R973-5 RS2 line 10, and R974-5 RS1 and RS2 with the reviewer's text.
- **Code:** nothing else in `run_job.sh` changed. Statuses 0 to 5, the header line and the `SEED-START-PID-` prefix are as before.
- **Evidence:**
  - Both reviewers' stop matrices were re-run, case by case. Every case covered by C1 to C8 gives the contract's status, and the C6 cases read "not specified".
  - The classification probes still give 1 and 4.
  - All importer plants are caught.
- **Campaign:** 10 minutes, 16 configurations, about 1,082 M executions, 48 of 48 jobs exit 0 with no artifact. Still no real defect.
- **Gates:** lwSRP 19 of 19. tsn-c-stack has every runnable gate green; the 7 `clang-18` gates fail as at base.
- **PR bodies:** `PR-BODY-tsn-c-stack.md` and `PR-BODY-lwSRP.md` carry the round-6 campaign line, naming the head. Posting them is the manager's.
- **Filler interface:** unchanged, exit codes 0 to 5. Exit 3 no longer covers a FUZZ_WORK from another checkout. The prep tags need rebuilding at the new heads.

## Status (round 5, superseded)

**Done. Every finding of R973-4 (tsn-c-stack N1, N2, RS1, RS2) and R974-4 (lwSRP F1 to F4, RS1) is closed at its cause, and seven suggestions are taken. Nothing pushed or posted.**
- **Job scripts, both repos:** a stop at any point (setup or fuzzing, to the script, its group or the step) gives exit 5. No build, flock or libFuzzer outlives the job, and a repeated or late stop cannot turn into a false finding (20 of 20 trials give 5).
- **A regression of my own, found and fixed this round:** libFuzzer in its own process group missed a group SIGINT. It now stays in the script's group, and every signal probe was re-run. Details are in REVIEW-READY.md.
- **Smaller fixes:**
  - A FUZZ_WORK built from another checkout is refused (exit 3).
  - The refused seed path is printed exactly.
  - The importers find repeats after the cut and report a cut once, naming the capture.
- **Probes and plants:** every reviewer probe and plant from all five rounds is caught or as documented. V4, the documented ACMP timer gap, is the only survivor.
- **Campaign:** 10 minutes, 16 configurations, about 819 M executions, 48 of 48 jobs exit 0. Still no real defect.
- **Gates:** lwSRP 19 of 19. tsn-c-stack has every runnable gate green; the 7 `clang-18` gates fail as at base.
- **Filler interface:** unchanged, exit codes 0 to 5. The prep tags need rebuilding at the new heads.

## Status (round 4, superseded)

**Done. Every finding of R973-3 (tsn-c-stack, F1 to F4, RS1, RS2) and R974-3 (lwSRP, N1, N2, N4, RS1 to RS3) is closed at its cause. lwSRP N3, the PR body's campaign figures, is left to the manager, with suggested text in REVIEW-READY.md. Nothing pushed or posted.**
- **Job scripts, both repos:** a SIGTERM or SIGINT to the job, its group or libFuzzer now gives exit 5, and no libFuzzer outlives the job.
- **Seed generators:** they refuse a path that does not fit, with exit 1, instead of cutting it and merging seeds. They accept paths up to 4096 octets.
- **Importer self-tests:** they now also check every report and the refusal exit status, with no noise. lwSRP states and tests its empty-MRPDU and 65535-octet rules.
- **Reviewer plants and probes:** every one of this round's and every earlier round's is caught or as documented. The only survivor is V4, the documented ACMP timer gap.
- **Campaign:** 10 minutes, all 16 configurations, about 570 M executions, 48 of 48 jobs exit 0, no artifact. Still no real defect.
- **Gates:** lwSRP 19 of 19. tsn-c-stack has every runnable gate green; the 7 `clang-18` gates fail as at base.
- **Filler interface:** unchanged. Stopped jobs now exit 5 instead of 143. The prep tags need rebuilding at the new heads.

## Status (round 3, superseded)

**Done. Every finding of R973-2 (tsn-c-stack, N1 to N7, R1, R2) and R974-2 (lwSRP, F1 to F3, RS1, RS2) is closed at its cause. RS3, the PR #23 body, is left to the manager. Nothing pushed or posted.**
- **Finding by finding:** REVIEW-READY.md, with receipts in receipts/round3/.
- **Job scripts, both repos:**
  - Each run classifies its exit by its own run-named artifacts (`SEED-START-PID-KIND-HASH`), so concurrent jobs cannot change it.
  - Regenerated seeds replace stale corpus copies.
  - The checkout guard compares physical paths, which closes the symlink bypass.
  - New exit 5: interrupted by a signal, with no input.
- **Importers:** the self-tests compare every seed's name and content across every documented rule. All 14 of the reviewers' importer plants are caught, plus 17 of mine.
- **tsn-c-stack fakes:**
  - The ACMP EtherType is checked against the spec-spelled 0x22F0.
  - The whole MAAP version/length word is checked (maap_version 1).
  - The CHANGELOG claims timer windows for ADP and MAAP only.
- **lwSRP:** the port counts are stated per option set.
- **Reviewer probes:** every one passes at these heads. The only plant that survives is V4 (an ACMP timer), as the narrowed claim says it would. All of M01 to M16 are detected.
- **Campaign:** 10 minutes, all 16 configurations, about 864 M executions, 48 of 48 jobs exit 0, no artifact. Still no real defect.
- **Gates:** lwSRP 19 of 19. tsn-c-stack has every runnable gate green; the 7 `clang-18` gates fail as at base.
- **Filler queue:** same interface. The artifact names now carry the run prefix, there is a new exit 5, and the prep tags need rebuilding (REVIEW-READY.md, "Filler queue").

## Status (round 2, superseded)

**Done. Every finding of R973-1 (tsn-c-stack PR #45) and R974-1 (lwSRP PR #23) is closed at its cause, or handed to the manager where only a PR edit would close it. Nothing pushed or posted.**
- **Finding by finding:** REVIEW-READY.md, with receipts in receipts/round2/.
- **tsn-c-stack, 5 new commits, fc3569a..4090be7:**
  - The fakes check every port call's interface, every sent frame's destination and source MAC, and each timer kind's window.
  - Shared offsets and layout live in fuzz/pdu_layout.h and fuzz_ops.h.
  - The job script seeds correctly whatever the order of steps. It has distinct exit statuses (0, 1 finding, 2 usage, 3 setup, 4 timeout only) and appends its logs.
  - The importer has a self-test.
  - The docs and CHANGELOG are updated.
  - All 16 of the reviewer's plants are detected, plus my 2.
- **lwSRP, 6 new commits, ccec251..2b6672b:**
  - A third option set, end-station, with one-port participants.
  - The scale definitions are read from the root build.
  - The same job-script fixes.
  - The dictionary fix (`\x64`).
  - Importer fixes and a self-test.
  - Driver comments and the issue ID in every file.
  - doc/fuzzing.md defines the option sets.
  - All 5 of the reviewer's plants are detected, plus my 1.
- **Campaign:** 30 minutes, all 16 configurations, about 2.11 billion executions, all 80 jobs exit 0, no artifact. Still no real defect.
- **Gates:** lwSRP all green. tsn-c-stack has every runnable gate green; the 7 `clang-18` gates fail as at base, unchanged since round 1.
- **Filler queue:** same interface. What changed is listed in REVIEW-READY.md, "Filler queue": the exit statuses, the appended log, the new end-station lines, and that the prep must be rebuilt at the new heads.
- **Manager actions:**
  - tsn-c-stack R1, `Closes #46.` in the PR body.
  - lwSRP F1, replace the PR's campaign text.
  - The fuzz smoke-job decision (tsn S1).
  - Second reviews.

## Status (round 1, superseded)

**Done. Ready for review. Nothing pushed or posted.**
- Sanitizer libFuzzer harnesses for every network receive path the two repos have. 4 in tsn-c-stack, 4 in lwSRP (lwSRP built in 2 option sets).
  Each has seeds, a dictionary, a docs page, a restartable job script and a job list.
- First campaign: 30 min, all configurations concurrently, about 277 M executions.
  **0 real defects**: no crash, leak, UB report, OOM or broken invariant. With no defect,
  there are no regression tests or fixes, and no source, include or test change in either repo.
- 3 harness false positives, found in smoke runs, were fixed before commit. 51 campaign
  timeouts were triaged as host contention, not hangs. Details are in FINDINGS.md.
- AECP and gPTP are **not fuzzed, because neither repo parses them** (tsn-c-stack has ADP, ACMP and MAAP only).
  This was asked for but is not possible in these repos. See FINDINGS.md "Scope gaps".
- Repo gates: lwSRP all green. tsn-c-stack: 20 of 27 gates green. The other 7 require
  the pinned `clang-18`, which this host lacks. Their scripts refuse any other Clang, and they fail
  identically on base `bf02d81`. They read only src/, include/, tests/ and examples/, which this branch does not touch.
  The 518-plant mutation campaign was not run, for the same reason (src/ and tests/ unchanged).

## Branches (local only, `fuzz-receive-paths`, 3 one-line commits each, repo identity)

| Repo | Base | Head | Commits |
|---|---|---|---|
| tsn-c-stack | bf02d81 | fc3569ab6808eadccf6102c60a1a3699f6021463 | 80c4aa3 harnesses, seeds, dictionary; 17d426e run_job.sh, fuzz-jobs.txt, import_pcap.py; fc3569a docs/FUZZING.md + links in VERIFICATION.md and README.md |
| lwSRP | e27b34c | ccec251c4c2b3d73e478b78a63fc9704409a276c | 89a359a harnesses, allocation port, driver, seeds, dictionary; 3b9d189 run_job.sh, fuzz-jobs.txt, import_pcap.py; ccec251 doc/fuzzing.md + link in doc/tester.md |

All new code is under `fuzz/`, a separate CMake project. Neither library build changes.

## Harnesses

| Repo | Harness | Entry point | Oracles beyond ASan/UBSan/LSan |
|---|---|---|---|
| tsn-c-stack | fuzz_adp | adp_rx | sent frames are 82-octet ADPDUs from this entity; delays within Milan Table 5.50; owed departures bounded; no re-entry |
| tsn-c-stack | fuzz_acmp | acmp_rx | sent ACMPDUs well formed and naming this entity; port calls name configured sinks/interfaces; ready ⇒ accepted; declined ⇒ no port call (owed-bound contract); UNBOUND ⇔ unbound (Table 5.28) |
| tsn-c-stack | fuzz_acmp_adp | acmp_adp_rx (all sinks bound first) | as fuzz_acmp |
| tsn-c-stack | fuzz_maap | maap_rx | 60-octet MAAPDUs; PROBE/ANNOUNCE in pool; DEFEND conflicts only within the held range; timer windows; published ranges in pool |
| lwSRP | fuzz_mrpdu | mrpdu_parse with MSRP/MVRP/MMRP ops | rejected PDU delivers nothing (whole-PDU validation, 10.8.3); events are AttributeEvents; documented results |
| lwSRP | fuzz_msrp / fuzz_mvrp / fuzz_mmrp | mrp_rx, stateful, 3 ports | every sent PDU fits and re-parses; a port holding a refused PDU refuses receive; documented results; indications carry decodable values (Listener ≠ Ignore, VID 1–4094); destroy frees every allocation; allocation-failure injection |

Records interleave received frames with timers, polls, port changes, refused sends,
declarations, role changes and allocation failures, so the parsers see every protocol state.
Union line coverage of the final corpora: acmp.c 91 %, adp.c 88 %, maap.c 91 %; mrp_mad.c 86 %,
msrp.c 85 %. `parse_pass` has no unexecuted line (receipts/coverage/).

## For the manager's filler queue

- Job lists: `tsn-c-stack/fuzz/fuzz-jobs.txt` (4 lines) and `lwSRP/fuzz/fuzz-jobs.txt` (8 lines:
  4 harnesses × {default, milan-scale}). The requested `tools/fuzz-jobs.txt` path does not exist in
  either repo, so the job list sits beside its script in `fuzz/`.
- Each line runs from the repo root with `FUZZ_WORK` set; replace `{seed}` with a unique positive integer.
  A job is one core for 20 minutes, restartable, and exits non-zero only on a finding. Verified:
  all 12 lines exit 0 from an empty FUZZ_WORK and on restart (receipts/jobs-file-check.txt).
- Warm start: `FUZZ_WORK=$VALIDATION_STORAGE/tsnfuzz/tsn` (tsn-c-stack) and
  `FUZZ_WORK=$VALIDATION_STORAGE/tsnfuzz/lwsrp` (lwSRP) hold the built harnesses, the seeds
  (with the imported capture frames) and the merge-minimised campaign corpora.
  This scratch is 532 MB of the 8 GB cap.
- A finding is an `artifacts/<harness>/crash-*` or `leak-*` under FUZZ_WORK. Reproduce it per
  docs/FUZZING.md or doc/fuzzing.md. `timeout-*` and `slow-unit-*` under load are expected noise (FINDINGS N4).

## Things the reviewer should know

- libFuzzer's `-fork` mode crashes in this clang 23.1.5 runtime (FINDINGS N5), so campaigns use
  independent run_job.sh processes.
- The milan-scale lwSRP configurations ran 16 workers each, not 8. I rebuilt a renamed CMake tree while
  its original workers were still alive, and they recovered, so those workers were doubled. Coverage is unaffected.
- The receive-path seeds imported from $VALIDATION_STORAGE/pb* captures contain bench entity
  and stream IDs. They live only in scratch, and nothing derived from them is committed.
- Rule slips, each recorded in disk-cleanup.log and marked "logged late": one rm (two
  toolchain-probe files in my scratch), one mv and one failed mv attempt (both in my own
  receipts) were logged just after they ran, not before.
- Observations O1 (MMRP SVC vector increment) and O2 (MSRP AttributeListLength clamp) need the
  standard text to judge. They are recorded in FINDINGS.md and not changed.

## Receipts (receipts/)

baseline-*.log (both repos' suites at base) · gates-tsn-c-stack/ (gate table, key logs, clang-18 refusal on base and branch,
runner scripts) · gates-lwsrp/ (gate table and logs, including equivalence: 0 different PDUs) ·
campaign-totals.txt · coverage/ · timeout-replays.txt · jobs-file-check.txt ·
harness-false-positives/ and maap-harness-false-positive.bin · campaign/ (artifacts and all job
logs, worker and coverage scripts).


Round 1 heads were tsn-c-stack fc3569ab6808eadccf6102c60a1a3699f6021463 and lwSRP ccec251c4c2b3d73e478b78a63fc9704409a276c; both reviews were NEGATIVE.

Round 2 heads were tsn-c-stack 4090be743af886e0436da1b6c5b35ece80bdc9dc and lwSRP 2b6672b0093bc0df00a1985467e9ccb067e59141; both reviews were NEGATIVE.

Round 3 heads were tsn-c-stack 98e0e6100077a55030e0416785581f06cea1bd56 and lwSRP 6dc02c225d0b21f5dd195a03ce5c1757d4f3df20; both reviews were NEGATIVE on minors.

Round 4 heads were tsn-c-stack a1c444117e65cff87e92cc2e558389f20a504698 and lwSRP 1086c696f9e23eb42a2db3b46da738a0d4ee1123; both reviews were NEGATIVE on minors.

Round 5 heads were tsn-c-stack fabf364d9c40d2cc6de1bd5ea1f1b1c76416e730 and lwSRP 9f5412933d315c8a287ab0c88acf50c81052c85d; both reviews were NEGATIVE on minors, ruled in RULING-0755.md.

REVIEW READY tsn-c-stack 7d6b53cde3da34068f2b07d41e8af816db4a5eaa lwSRP 1071df8f9b846e6dd30b068e5f3e3fc390a45177
