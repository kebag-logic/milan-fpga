[R973] NEGATIVE - exact head 4090be743af886e0436da1b6c5b35ece80bdc9dc

# Independent review R973-2: tsn-c-stack PR #45 / issue #46

- **Head:** `4090be743af886e0436da1b6c5b35ece80bdc9dc`, tree `23743e185f7dc7e7c9ecc529a00392b506956ba1`. Source base `bf02d81721f3e497fd8583f142d071e0b301a8cf`.
- **Delta judged:** the previous review (R973-1) covered head `fc3569a`. This round judges `fc3569a..4090be7`: five commits touching `fuzz/`, `docs/FUZZING.md` and `CHANGELOG.md`. I read the whole PR diff `bf02d81..4090be7` independently.
- **Files the delta does not touch:** `fuzz/CMakeLists.txt`, `fuzz/acmp_frame.h`, `fuzz/avtp_control.dict`, `fuzz/fuzz-jobs.txt`, `fuzz/fuzz_acmp.c`, `fuzz/fuzz_record.h`, `README.md` and `docs/VERIFICATION.md`. They keep their R973-1 lens verdicts, except where a finding below depends on them.
- **Independence:** I recorded my findings in `receipts/00-independent-pass.txt` (timestamped) before reading any earlier review finding.

## Verdict

**NEGATIVE.** The round-1 findings are all resolved at this head. I re-verified each one at its cause (table below):
- The prior reviewer's 16 planted defects are all DETECTED at `4090be7`, 15 of them on corpus replay alone.
- Either seeding order works.
- The exit statuses are distinct: a forced setup failure gives exit 3 and a real 25 s hang gives exit 4.
- A same-seed restart keeps the earlier log.

Seven new MINOR findings in the delta keep the verdict negative:
- **Job script (three):**
  - Regenerated seeds never reach an existing corpus.
  - A concurrent job's artifact changes another job's exit status.
  - The guard against a work directory inside the checkout can be bypassed through a symlinked checkout path.
- **Self-referential or dead checks (two):** the ACMP EtherType check compares against the core's own constant, and `MAAP_VERSION_LENGTH` is defined but never used.
- **Overstated test claims (two):** the importer's self-test leaves five of six documented rules unchecked, and the CHANGELOG and PR body claim a timer-window check that the ACMP fake does not make.

Every finding is cheap to fix. None needs a library change. There are also two wording RESIDUE items and four suggestions.

## Scope (from the issue's frozen acceptance)

Issue #46 has only its body, with no maintainer or manager comments. Its acceptance:
1. Fuzz every network receive path (ADP, ACMP, MAAP) under ASan and UBSan.
2. Fake ports that check each sent frame and port call.
3. Harnesses kept out of the library build.
4. Documentation for building, running and reproducing.
5. One restartable, time-bounded job per harness.

| Item | At this head | Evidence |
|---|---|---|
| 1 | Met. Four harnesses (`adp_rx`, `acmp_rx`, `acmp_adp_rx`, `maap_rx`) build with `-fsanitize=address,undefined -fno-sanitize-recover=all`. M07 (read past a short frame) is caught by ASan. | receipts 01, 08 |
| 2 | Met for the interface and address checks: M01-M13 are DETECTED. N5 and N6 leave two frame fields with self-referential or no checks. | receipts 03, 08 |
| 3 | Met. `fuzz/` is a separate CMake project, and the hosted quality and bare-metal jobs pass at this head. | receipt 07 |
| 4 | Met in substance (`docs/FUZZING.md`). The importer's self-test claim (N4) and the CHANGELOG/PR timer claim (N7) overstate. | receipts 04, 03 |
| 5 | Met in form: `fuzz/fuzz-jobs.txt` and `fuzz/run_job.sh`. Robustness defects N1, N2 and N3 affect the documented concurrent and restart use. | receipts 01, 02, 09 |

## Prior findings (R973-1 at fc3569a), resolved or retained at this head

| ID | State | Cause-level check at 4090be7 |
|---|---|---|
| F1 MAJOR, port calls and Ethernet addresses | **Resolved** | Every ADP and MAAP port checks its interface (`fuzz/fuzz_adp.c:49-129`, `fuzz/fuzz_maap.c:63-177`). ACMP send, timer and gptp check `< n_interfaces`, and admit and publish check the sink's interface (`fuzz/acmp_fake.c:36-128`). Destination and source checks use harness-spelled multicast values. The prior reviewer's `mutation_probe.sh` and `mutations.tsv` were re-run here on this round's corpus: M01-M13 all DETECTED, including the controls M06, M07 and M12 (receipt 08). |
| F2 MINOR, timer windows | **Resolved** for ADP and MAAP | Each ADP timer is checked against the window for its kind (`fuzz/fuzz_adp.c:89-99`), and MAAP keys its window on `probe_count` (`fuzz/fuzz_maap.c:146-162`). M14, M15 and M16 are DETECTED (receipt 08). ACMP has no window check: see N7. |
| F3 MINOR, fuzz_acmp_adp row | **Resolved** | `docs/FUZZING.md:14` now says the owed-bound check applies to `acmp_rx` only, which matches `fuzz/fuzz_acmp_adp.c:57-63`. |
| F4 MINOR, seeding order | **Resolved** | Captures imported before any job: the adp and acmp jobs exit 0 with both generated and captured seeds. A capture imported after a job reaches the next job's corpus (receipt 09, O1 and O2). The cold 8-job concurrent start exits 0 (receipt 01). A short file is refused by name (self-test). Regenerated content is a new defect: see N1. |
| F5 MINOR, exit statuses, log, prerequisites | **Resolved** | A broken build gives exit 3 and a real 25 s hang gives exit 4 with a `timeout-` artifact (receipt 09, S1 and S2). A same-seed restart keeps both run headers (receipt 09, L). Prerequisites are listed at `docs/FUZZING.md:30-31`, and timeout triage at `:94-96`. Cross-job attribution is a new defect: see N2. |
| F6 MINOR, readability | **Resolved** | `count_port_call` names its side effect (`fuzz/acmp_fake.c:27-34`). Offsets live in one table, `fuzz/pdu_layout.h`, and no bare wire offset remains in `fuzz/*.c`. The sink layout is in one place, `FUZZ_SINK_INTERFACE` (`fuzz/fuzz_ops.h:44`). Scenario counts are explained, and the owed-bound count was verified: exactly the two binds after `ACMP_OWED_MAX/2` are declined (receipt 05). One new dead constant: see N6. |
| F7 MINOR, CHANGELOG | **Resolved** | `CHANGELOG.md:5`. Its wording is in N7. |
| R1 RESIDUE, Closes #46 | **Resolved** | The PR body has `Closes #46.`, and `closingIssuesReferences` is `[46]`. |
| S1 suggestion, hosted fuzz smoke job | **Retained** as suggestion S1 | No workflow builds `fuzz/` (receipt 07 shows only the quality and bare-metal jobs). |
| S2 suggestion, assert the acmp_adp setup | **Adopted** | `check_bound`, `fuzz/fuzz_acmp_adp.c:31-39`. |
| S3 suggestion, stray expiries | **Retained** as suggestion S3 | |
| S4 suggestion, comment-contract scope | **Adopted** | `docs/FUZZING.md:25-26`. |

## Findings

### N1 - MINOR - Robustness, Tests, Docs - regenerated seeds never reach an existing corpus

- **Where:**
  - `fuzz/run_job.sh:58-64`: `add_seeds` copies a seed only if no file of that name exists in the corpus.
  - `fuzz/run_job.sh:66-76`: the seeds are regenerated after each rebuild of `make_seeds`.
  - `fuzz/make_seeds.c`: the seeds have fixed names (`lifecycle`, `short`, `owed-bound`, `message-NN`, ...).
  - `docs/FUZZING.md:59-61`.
- **Authority:** `docs/FUZZING.md:59` says each job "writes the generated seeds once for each build of `make_seeds`". `:61` says "generated and imported seeds reach the corpus in either order".
- **Evidence (receipt 02, case A):** I changed the `short` seed in a copy of the checkout (81 to 80 payload octets) and ran a second job on the same `FUZZ_WORK`. `seeds/adp/short` was regenerated at 82 octets, but `corpus/adp/short` keeps the old 83 octets.
- **Impact:** once a seed's content changes, for example after a change to the operation codes, a record layout or a scenario, every existing `FUZZ_WORK` keeps fuzzing the stale seed. The regeneration that the script and docs promise has no effect on the corpus, and nothing reports it.
- **Required outcome:** a regenerated seed reaches the corpus. Two ways to do it:
  - Name generated seeds by a content hash, as `import_pcap.py:96` already does.
  - Or copy when the corpus copy differs (`cmp -s`), not only when it is absent.
- **Verification:** rerun `scripts/probe_runjob.sh`. Case A must report that the corpus took the regenerated seed.

### N2 - MINOR - Robustness, Docs - a concurrent job's artifact changes another job's exit status

- **Where:**
  - `fuzz/run_job.sh:54`: one artifact directory per harness, shared by all its jobs.
  - `fuzz/run_job.sh:86-107`: the run is classified by any file in that directory newer than this job's marker.
- **Authority:**
  - `fuzz/run_job.sh:86-87`: "Classify the run by the artifacts it wrote".
  - `docs/FUZZING.md:61`: "concurrent jobs are safe".
  - `docs/FUZZING.md:69`: different seeds for concurrent jobs.
  - The exit table, `docs/FUZZING.md:71-77`.
- **Evidence (receipt 02, case B):** I interrupted an adp job whose run wrote no artifact:
  - Alone, it exits 3.
  - When a `crash-` file appeared in `artifacts/adp/` during its run (a stand-in for a concurrent job's finding), the same interruption exits 1.
  - The same cross-attribution turns a job's own timeout (4) into 1 whenever a sibling job writes a crash.
- **Impact:** with the documented setup of several jobs per harness, a queue counts one finding twice or reports the wrong status for a job. Triage then starts from a log that holds no finding.
- **Required outcome:** each job classifies only its own artifacts. Options:
  - A per-job `-artifact_prefix` such as `artifacts/HARNESS/SEED-`, with the docs updated.
  - Or parsing this run's own "Test unit written to" lines from its log segment.
- **Verification:** case B must give the same exit status with and without another job's file.

### N3 - MINOR - Robustness, Docs - the checkout guard is bypassed through a symlinked checkout path

- **Where:** `fuzz/run_job.sh:46-49`. `checkout` comes from `cd ... && pwd`, a logical path that keeps symlinks, while `work` comes from `realpath -m`, a physical path. The prefix test compares the two.
- **Authority:**
  - `docs/FUZZING.md:75`: exit 2 for "a `FUZZ_WORK` inside the checkout".
  - `docs/FUZZING.md:48`: imported seeds "keep the entity and stream identifiers of the captured devices. Keep them out of the repository."
- **Evidence (receipt 02, case C):** in a checkout copy, with `FUZZ_WORK` inside it:
  - Through the direct path the script exits 2.
  - Through a symlink to the same checkout it exits 0 and writes 265 files inside the checkout.
- **Impact:** the guard fails on hosts where the checkout is reached through a symlinked directory. Builds, corpora and capture-derived seeds then land in the working tree. Only `.gitignore` stands between them and a commit.
- **Required outcome:** resolve both paths the same way. For example, `pwd -P` or `realpath` for `source_dir` and `checkout`.
- **Verification:** case C must report exit 2 for both paths, with no files written.

### N4 - MINOR - Tests, Docs - the importer's self-test does not check the rules it claims to check

- **Where:**
  - `fuzz/import_pcap.py:20`: "`--self-test` imports synthetic captures and checks every rule above".
  - The self-test cases at `fuzz/import_pcap.py:151-166`.
  - `docs/FUZZING.md:49`.
- **Evidence (receipt 04):** I broke one documented rule per copy. The self-test still passes for five of six:
  - I1: an individual destination is not replaced by the entity MAC.
  - I2: duplicate frames are not de-duplicated.
  - I3: the nanosecond magics are dropped.
  - I4: the Ethernet link type is not checked.
  - I6: a truncated record header raises instead of being reported and skipped.

  Only I5 (ACMP sent to the wrong harness) is caught, and only indirectly, by the truncated-frame case.
- **Impact:** the self-test passes while the address neutralisation, the de-duplication, the nanosecond formats and the link-type refusal are broken. The address neutralisation matters most, because it keeps real device MACs out of seeds. The claim invites reviewers to rely on a check that does not exist.
- **Required outcome:**
  - Add a case for each rule: an individual destination, a duplicate frame, a nanosecond-magic file in each byte order, a non-Ethernet link type, and a truncated record header.
  - Or narrow the docstring and `docs/FUZZING.md:49` to the cases tested.
- **Verification:** rerun `scripts/probe_import.sh`. Every plant must be CAUGHT, or the claim must list only the caught ones.

### N5 - MINOR - Conformance, Tests - the ACMP EtherType check compares against the core's own constant

- **Where:**
  - `fuzz/acmp_fake.c:55` checks `wire_be16(frame + ETH_ETHERTYPE) == ACMP_ETHERTYPE`, from `include/acmp.h:170`.
  - The ADP check (`fuzz/fuzz_adp.c:61`) and the MAAP check (`fuzz/fuzz_maap.c:124`) use the harness value `AVTP_ETHERTYPE` (`fuzz/pdu_layout.h:26`, IEEE 1722-2016 Table 5).
- **Authority:**
  - The delta's own oracle rule (`fuzz/acmp_fake.c:19-20`, `fuzz/fuzz_adp.c:31-32`, `docs/FUZZING.md:18`): values are "spelled here rather than taken from" the core, "so a wrong core constant fails its check".
  - 4090be7 applied that rule to the destination MAC in the same function, but not to the EtherType on the next line.
- **Evidence (receipt 03):**
  - V1: `ACMP_ETHERTYPE` planted as `0x22F1`. The core then sends every ACMPDU with the wrong EtherType, and the `fuzz_acmp` seed replay exits 0 (MISSED).
  - V2: the same plant on `ADP_ETHERTYPE` is DETECTED by `fuzz_adp`.
- **Impact:** a wrong ACMP EtherType constant would pass the harness, and the three harnesses check the same field in two different ways.
- **Required outcome:** `fuzz/acmp_fake.c:55` uses `AVTP_ETHERTYPE`.
- **Verification:** V1 must be DETECTED, and the seeds must still replay with exit 0.

### N6 - MINOR - RTL (implementation and readability lens; there is no HDL in this delta), Tests - `MAAP_VERSION_LENGTH` is dead and `maap_version` is unchecked

- **Where:**
  - `fuzz/pdu_layout.h:53-62` defines `MAAP_VERSION_LENGTH 0x0810u` and documents "version 1 and control_data_length 16 (B.2.3, B.2.1)". No file uses it (`grep -rw MAAP_VERSION_LENGTH fuzz/` finds only the definition).
  - `fuzz/fuzz_maap.c:128-129` masks off `maap_version` and checks only the length.
- **Authority:**
  - The owner's pristine rule (2026-11-29): dead code is a finding.
  - IEEE 1722-2016 B.2.3 (maap_version), cited by the header itself.
- **Evidence (receipt 03, V3):** a core planted to send `maap_version` 0 (`src/maap.c:92`, `f[16] = 0x00u`) passes the `fuzz_maap` seed replay (MISSED).
- **Impact:**
  - A reader looks for a check that does not exist.
  - A wrong MAAP version field goes undetected, although the header spells the expected value.
- **Required outcome:**
  - Check the whole 16-bit word against `MAAP_VERSION_LENGTH` in `check_sent_maapdu`, with the message "sent MAAPDU has maap_version 1 and control_data_length 16".
  - Or delete the constant and its comment.
- **Verification:** V3 must be DETECTED, or `grep` must find no unused macro. The seeds must still replay with exit 0.

### N7 - MINOR - Docs, Tests - the CHANGELOG and PR body claim a timer-window check that the ACMP fake does not make

- **Where:**
  - `CHANGELOG.md:5`: "Their fake ports check every port call's interface, and every sent frame's layout, destination and source addresses, and timer window."
  - The PR body: "Fake ports check every port call's interface, ... and each timer's window".
  - The ACMP `fake_timer` (`fuzz/acmp_fake.c:91-97`) only records the deadline.
- **Authority:** `docs/FUZZING.md:13` correctly claims no ACMP timer check. The CHANGELOG and the PR body contradict it.
- **Evidence (receipt 03, V4):** `ACMP_TMR_NO_RESP_MS` planted at 20000 ms (Milan v1.2 Table 5.26 gives 200 ms) passes both the `fuzz_acmp` seed replay and this round's 1743-input acmp campaign corpus (MISSED).
- **Impact:** the change log, which the manager reads, claims test coverage that ACMP lacks.
- **Required outcome:**
  - Narrow `CHANGELOG.md:5` and the PR body, for example: "..., and the ADP and MAAP timer windows".
  - Or add an ACMP deadline-window check (`deadline - now_ms` against the Table 5.26 timers and the discovery valid time).
- **Verification:** the CHANGELOG text matches `docs/FUZZING.md:13`, or V4 is DETECTED.

### R1 - RESIDUE - `fuzz/fuzz_acmp_adp.c:11-14` lists only some of the other records

- **Problem:** the header says the other records "expire timers, poll, and deliver SRP events". The shared player (`fuzz/acmp_fake.c:240-260`) also plays send refusals, the entity lock, source validity and stream-start events.
- **Exact fix:** replace "and the other records expire timers, poll, and deliver SRP events" with "and the other records play the shared player's other inputs (acmp_fake.h): timer expiries, polls, send refusals, locks, source validity, SRP and stream-start events".

### R2 - RESIDUE - `fuzz/acmp_fake.c:16` misdescribes `FUZZ_ACMP_INDEX_SPAN`

- **Problem:** the comment reads "A sink or source index past the configured ones, for the refusal paths", but the span covers the configured indices too.
- **Exact fix:** "Sink and source events draw their index from 0 to 7: 0 to 3 are configured, and 4 to 7 reach the refusal paths."

### Suggestions (do not affect the verdict)

- **S1 (retained):** add a hosted smoke job that configures and builds `fuzz/`, runs `make_seeds` and replays the seeds with `-runs=0`. The harnesses read core internals (`a->sinks`, `a->timer`, `a->last_draw`, `m->probe_count`, `m->queue`), so a refactor of a core can break them unnoticed.
- **S3 (retained):** an operation that delivers an expiry with no timer armed would reach the cores' stray-expiry counters (`docs/PORTING.md`), which the perfect fakes never reach.
- **S5:** `import_pcap.py:95` silently truncates a frame longer than 255 octets to one record. Report it, as the importer already does for truncated records.
- **S6:** an interrupted job (SIGINT or SIGTERM to libFuzzer) exits 3, "setup failure" (receipt 02, B). A distinct status, or a log line naming the interruption, would spare a queue a misleading triage.

## Lens ledger (reviewer-owned)

| Lens | State | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | UNCLEAN (N5) | Oracle values and citations in `fuzz/fuzz_adp.c`, `fuzz/fuzz_maap.c`, `fuzz/acmp_fake.c` and `fuzz/pdu_layout.h`, checked against `include/adp.h`, `include/acmp.h` and `include/maap.h` and the cited clauses. M04, M05, M10, M11, M13 and M14-M16 detected; V1 and V2 (receipts 03, 08). | R973-2 | 4090be7 |
| RTL (implementation and readability; no HDL in the delta) | UNCLEAN (N6) | Every file in `fuzz/`, read in full. Unused-macro scan; bare-offset scan (none left); headers and why-comments of each source and script; the comment rule (no lane, round or reviewer labels in the delta). | R973-2 | 4090be7 |
| Robustness | UNCLEAN (N1, N2, N3) | `fuzz/run_job.sh` and `fuzz/import_pcap.py`. A cold 8-job concurrent campaign, 240 s per job, about 6.2 M executions, all exit 0 (receipt 01). Order, restart, setup-failure and timeout probes (receipt 09). Seed, attribution and guard probes (receipt 02). | R973-2 | 4090be7 |
| Tests | UNCLEAN (N4, N5, N6, N7) | The prior M01-M16 probe re-run at this head (receipt 08); plants V1-V4 (receipt 03); importer plants I1-I6 (receipt 04); the owed-bound seed count (receipt 05); seed replay of all four harnesses (receipt 01). | R973-2 | 4090be7 |
| Docs | UNCLEAN (N1, N2, N3, N4, N7) | `docs/FUZZING.md`, the `docs/VERIFICATION.md` section, the `README.md` row, `CHANGELOG.md:5`, the PR body, and the script and module headers. | R973-2 | 4090be7 |

## Executed evidence (this round)

All receipts are under `receipts/` and the scripts under `scripts/`, listed in `MANIFEST.sha256`.

- **00:** independent-pass findings, written before reading R973-1.
- **01:** `scripts/run_campaign.sh`. Eight jobs through the shipped `fuzz/run_job.sh`, two per harness, from a cold `FUZZ_WORK`, 240 s each. All exit 0, no artifacts. Seed replay exits 0 for all four harnesses (6, 17, 5 and 6 seeds).
- **02:** `scripts/probe_runjob.sh`, cases A, B and C (N1, N2, N3).
- **03:** `scripts/probe_oracles.sh`, plants V1-V4 (N5, N6, N7), plus the V4 replay of the campaign corpus.
- **04:** `scripts/probe_import.sh`, plants I1-I6 (N4).
- **05:** `scripts/probe_owed.c`. The owed-bound seed declines frames 5 and 6 only, and its owed count drains to 0.
- **06:** light gates. Privacy (76 commits) and its self-test, licence and port contracts pass. The comment gate could not run: it needs `clang-18`, which this host lacks.
- **07:** hosted check runs at the exact head. Two quality and two bare-metal runs completed with success; these are executed runs, not skipped contexts.
- **08:** the prior reviewer's `mutation_probe.sh` and `mutations.tsv`, sha256-verified against the published evidence manifest, run at 4090be7 on this round's corpus: M01-M16 all DETECTED.
- **09:** `scripts/probe_order_status.sh`, O1, O2, L, S1 and S2.
- **10:** clone integrity after the probes.
  - The index matches HEAD by mode, blob and path, and all 118 tracked files re-hash to their blobs.
  - The tree has no gitlinks and no `.gitmodules`.
  - The worktree matches HEAD. One ignored `scripts/__pycache__/` left by this round's gate run was removed.

**Published author evidence:** `review-evidence/tsnfuzz-r1` at milan-fpga `8219d63`.
- All 127 manifest entries verify by git blob hash and by published sha256: 105 author and 22 R973-1 entries.
- The PR's campaign figure checks out: the four tsn rows of `author-r2/receipts/campaign-totals.txt` sum to 266,772,228 executions, about 267 M, over 20 jobs, all `rc=0`, at 98042bf.
- That campaign ran at 98042bf, not this head. 4090be7 changes only `fuzz/acmp_fake.c:19-21,51-52` and one doc sentence, and receipt 08 re-runs every plant at 4090be7.

## Real limits

- **No manager source bank at this head.** Source-head execution evidence is the author's published gate receipts plus this round's focused probes. I do not claim or infer a manager bank.
- **Full gates not run:** I did not run the full `validate.py`, the 518-plant mutation campaign, or the gates that need the pinned `clang-18` (needles, assertion templates, dependencies, comments, conditionals, acmp-cache, test inventory). They read only `src/`, `include/`, `tests/` and `examples/`, which the PR does not touch. The author's receipts record the same refusal at the base.
- **Compiler:** harness builds used the host's Clang 23.1.5. No hosted job builds `fuzz/`.
- **Campaign:** a 240 s spot-check. It shows the jobs run cleanly concurrently, not that the cores are free of defects.
- **Standards:** standard texts were not consulted directly. Oracle values were checked against the core headers' clause citations and the clause numbers in the harnesses.
- **Hardware:** physical calibration NOT RUN. No hardware was used, and no field skip is hardware proof.

## Pending manager duties

- Build and validate the current-dev merge candidate (source base `bf02d81`, live dev `c4c59cf`) with the builder and native banks at the merge turn, and link the receipts on the PR.
- Own hosted and act acceptance.
- Carry R1 and R2 to the residue checklist.
- Obtain the second independent positive review required by CONTRIBUTING.md once N1-N7 are closed.

R973-2 FINISHED
