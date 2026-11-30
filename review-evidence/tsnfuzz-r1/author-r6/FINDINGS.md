# A879 receive-path fuzzing: findings

## Round 6 (2026-11-30, after reviews R973-5 and R974-5 and RULING-0755)

**Real defects in the stacks: still none.**
- **Campaign:** a 10-minute run at the round-6 heads, 7d6b53c and 1071df8, about 1,082 M executions. All 48 jobs exit 0, and none wrote an artifact.
- **Changes this round:** only in the job scripts' texts, the checkout guard (removed) and the importer's naming. No harness oracle changed. The planted-crash and classification probes still give 1 and 4. Details are in REVIEW-READY.md.

## Round 5 (2026-11-30, after reviews R973-4 and R974-4)

**Real defects in the stacks: still none.**
- **Campaign:** a 10-minute run at the round-5 heads, about 819 M executions, all 48 jobs exit 0, wrote no artifact.
- **Harness defects closed this round:** stop handling during setup and on repeated stops, the refused-path message, and the importer's repeat counting and cut report. Details are in REVIEW-READY.md.

## Round 4 (2026-11-30, after reviews R973-3 and R974-3)

**Real defects in the stacks: still none.**
- **Campaign:** a 10-minute run at the round-4 heads, about 570 M executions, all 48 jobs exit 0, wrote no artifact.
- **Harness defects closed this round:** they were in the job scripts (stop handling), the seed generators (path cutting) and the importer self-tests (unchecked reports and exit status). Details are in REVIEW-READY.md.

## Round 3 (2026-11-30, after reviews R973-2 and R974-2)

**Real defects: still none.**
- **Campaign:** a 10-minute run at the round-3 heads, about 864 M executions, all 48 jobs exit 0, wrote no artifact.
- **Stricter oracles:** the fakes now also check the ACMP EtherType against the spec value and the whole MAAP version/length word. Every earlier corpus still replays clean under them.
- **Harness defects closed this round:** they were all in the job scripts and importer self-tests, not in the stacks. Details are in REVIEW-READY.md.

## Round 2 (2026-11-29, after reviews R973-1 and R974-1)

**Real defects: still none.**
- **Stricter checks:** the round-2 harnesses check every port call's interface and every sent frame's addresses, and each timer kind's window.
- **New option set:** lwSRP gained an end-station set.
- **Corpus replay:** every round-1 campaign corpus and every capture-derived seed replays clean under the new checks.
- **Campaign:** a 30-minute run of all 16 configurations, about 2.11 billion executions, wrote no artifact of any kind: no crash, leak, OOM or timeout.

**Oracle strength**, measured with planted core defects (receipts/round2/):
- tsn-c-stack: all 16 of the reviewer's plants are detected, plus my 2. In round 1, 3 of the 16 were.
- lwSRP: all 5 of the reviewer's plants are detected, plus my 1, a declaration accepted on a retained port.

**Round-1 items still stand:** observations O1 and O2, and the AECP and gPTP scope gap.

How each review finding was closed, finding by finding, is in REVIEW-READY.md.

## Round 1

Campaign: 2026-11-29, 30 min wall clock, all ten harness configurations concurrently,
8 libFuzzer workers each (16 for the two lwSRP milan-scale configurations, see HANDOFF),
ASan + UBSan (`-fno-sanitize-recover=all`) + LeakSanitizer + harness invariants.
About 277 million executions in total (`receipts/campaign-totals.txt`).

## Real defects

**None.** Across every harness the campaign gave no crash, leak, UB report, OOM or broken
harness invariant. So there is no regression test, no fix commit and no violated clause to
record. Neither repo has a source, include or test change on this branch.

What this does and does not show:
- Union coverage of the final corpora (`receipts/coverage/`): tsn-c-stack acmp.c 91.3 % lines,
  adp.c 88.0 %, maap.c 90.8 %. lwSRP mrp_mad.c 85.7 %, msrp.c 84.8 %, mvrp.c 73.1 %, mmrp.c 76.0 %.
  `parse_pass()` in mrp_pdu.c has no unexecuted line. The rest of mrp_pdu.c is the transmit-side encoder.
- Lines no harness executed are re-entry guards, init refusals, stray-expiry counters (the
  fake ports fire only armed timers), the non-network ACMP restore/latch/view API, RNG zero
  fix-ups, adp_set_current_configuration. The one ACMP state path missed is
  re-probing after an SRP unregistration of a discovered talker (acmp.c:656-658).
- 30 minutes on an oversubscribed host (load average 160 to 285 on 96 cores) is a first campaign,
  not a proof. The filler-queue jobs (fuzz/fuzz-jobs.txt) continue from the same corpora.

## Triaged non-defects

| # | Harness | Reproducer | Cause | Disposition |
|---|---|---|---|---|
| N1 | tsn fuzz_maap (smoke) | `receipts/maap-harness-false-positive.bin` | Harness check wrong. A DEFEND echoes the peer PROBE's requested range, which may lie outside the pool. Only our PROBE/ANNOUNCE must request in-pool ranges. | Harness fixed before commit: the pool check applies to PROBE/ANNOUNCE; DEFEND's conflict range must lie in the held range. Reproducer passes. |
| N2 | lwSRP fuzz_msrp/mvrp (smoke, both builds) | `receipts/harness-false-positives/lwsrp-*-msrp-*`, `*-mvrp-*` | Harness check wrong. `mrp_transmit()` returns the send port's own nonzero refusal unchanged (src/core/mrp_mad.c:1905-1908), and mrp.h allows any nonzero refusal. | Harness fixed: a refused transmit must return exactly the fake's refusal value; otherwise a documented code. Reproducers pass. |
| N3 | lwSRP fuzz_mmrp (smoke, both builds) | `receipts/harness-false-positives/lwsrp-*-mmrp-*` | Harness bug: `memcpy(value, NULL, 0)` in make_value (UBSan nonnull). | Harness fixed (bounded loop). Reproducers pass. |
| N4 | 51 timeouts: acmp_adp 8, adp 3, maap 4, mmrp 14, mvrp 12+5, msrp 2+3 | campaign artifacts `timeout-*` | Host contention. Each input replayed alone finishes in 1 to 104 ms (`receipts/timeout-replays.txt`); the 10 to 25 s wall times were process start-up at load ~285. | Not a hang. run_job.sh now uses `-timeout=25`. |
| N5 | all (toolchain) | first campaign launch | libFuzzer's own `-fork=N` mode crashes in this clang 23.1.5 runtime (SEGV in `fuzzer::GlobalEnv::secondsSinceProcessStartUp`) before running any input. | Not ours. The campaign used independent run_job.sh workers instead. |

## Observations for the owner (not fuzz findings; not fixed)

I had no copy of the standards to check these against, so I record them without a clause verdict:
- **O1, lwSRP MMRP service-requirement vectors** (src/modules/mmrp.c `mmrp_decode_attr`).
  SVC values are deliberately not incremented across a vector ("service values not
  incremented"), and values other than 0/1 are accepted. 802.1Q's MMRP attribute encoding
  should be checked to see whether a two-value SVC vector means {FirstValue, FirstValue+1}.
  MMRP is outside this lane's listed scope.
- **O2, lwSRP MSRP AttributeListLength past the PDU end** (src/core/mrp_pdu.c, `end = count > len - off ? len : off + count`).
  An AttributeListLength longer than the remaining PDU is clamped, not rejected. The repo's own
  test-side decoder (tests/unit/mrpdu_decoder.c) rejects it. Whether 802.1Q-2022 10.8.3 requires
  a discard should be decided; it is memory-safe as written.

## Scope gaps (asked for, but nothing in these repos to fuzz)

- **AECP / AEM (all Milan v1.2 mandatory commands and responses):** tsn-c-stack has no AECP
  implementation. Its cores are ADP, ACMP and MAAP only, and nothing in src/ or include/
  parses subtype 0xFB. There is no receive path to fuzz. The dictionary includes 0xFB so that a
  future harness can reuse it.
- **gPTP/PTP:** not parsed in tsn-c-stack. ADP and ACMP read the grandmaster through the `gptp` port.
- The captures under $VALIDATION_STORAGE/pb* held ADP (57 distinct), MAAP (3) and MSRP (4) frames.
  They held no ACMP, AECP, MVRP or MMRP frames, so those seeds come from the encoders and
  spec layouts only. Imported seeds stay in scratch, never in the repos, because they carry
  bench entity/stream IDs.
