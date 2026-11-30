Adds libFuzzer harnesses, under AddressSanitizer and UndefinedBehaviorSanitizer, for the MRP receive paths (IEEE 802.1Q-2018 clauses 10.8, 11.2 and 35.2):

- the MRPDU parser `mrpdu_parse`: VectorHeaders, FirstValues, packed events and LeaveAll, with MSRP, MVRP or MMRP decoding;
- `mrp_rx` through a stateful driver for MSRP (Talker, Listener and Domain on three ports, or one in the end-station option set), MVRP and MMRP, with timers, transmits, declarations, withdrawals, port-role changes and allocation failures between frames.

Each received PDU is copied into a buffer of exactly its length. The harnesses build in three option sets (default, end-station and milan-scale), and use a separate build definition in `fuzz/`; the library build and its unit target are unchanged. No file under `src/` or `tests/` changes.

How to build, seed, run and reproduce: `doc/fuzzing.md`. `fuzz/run_job.sh` runs one restartable, time-bounded job, and `fuzz/fuzz-jobs.txt` lists one 20-minute job per harness and option set.

Campaign at 1071df8: 10 minutes for each of the twelve configurations (four harnesses in three option sets: default, end-station and milan-scale; see `doc/fuzzing.md`), three workers each, 812.6 million executions. Every job exited 0 with no artifact: no crash, leak, sanitizer report, out-of-memory, timeout or broken invariant.

Closes #24.
