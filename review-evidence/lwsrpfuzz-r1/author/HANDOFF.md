# A879 handoff: receive-path fuzzing of the donor stacks

## Status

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

REVIEW READY tsn-c-stack fc3569ab6808eadccf6102c60a1a3699f6021463 lwSRP ccec251c4c2b3d73e478b78a63fc9704409a276c
