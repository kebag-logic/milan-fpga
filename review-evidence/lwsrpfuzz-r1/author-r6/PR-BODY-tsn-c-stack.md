Adds libFuzzer harnesses, under AddressSanitizer and UndefinedBehaviorSanitizer, for every network receive path of the library:

- `adp_rx` (IEEE 1722.1-2021 clause 6, Milan v1.2 Table 5.50 timers);
- `acmp_rx` and `acmp_adp_rx` (clause 8, Milan v1.2 5.6.4 and Table 5.28);
- `maap_rx` (IEEE 1722-2016 Annex B).

Fake ports check every port call's interface and each sent frame's length, source and destination addresses; the ADP and MAAP fakes also check each timer's window. So a wrong frame is a finding as well as a memory error. The library has no AECP or PTP parser, so neither has a harness.

The harnesses are a separate CMake project in `fuzz/`; the library build and its gates are unchanged. No file under `src/` or `include/` changes.

How to build, seed, run and reproduce: `docs/FUZZING.md`. `fuzz/run_job.sh` runs one restartable, time-bounded job, and `fuzz/fuzz-jobs.txt` lists one 20-minute job per harness for a queue of idle cores.

Campaigns: at 98042bf, 30 minutes per harness with five workers each, 267 million executions; at 98e0e61, 10 minutes per harness with three workers each, 178 million executions; at a1c4441, 10 minutes per harness with three workers each, 119 million executions; at fabf364, 10 minutes per harness with three workers each, 182 million executions; at 7d6b53c, 10 minutes per harness with three workers each, 269 million executions. Every job exited 0: no crash, leak, sanitizer report, out-of-memory, timeout or broken invariant.

Closes #46.
