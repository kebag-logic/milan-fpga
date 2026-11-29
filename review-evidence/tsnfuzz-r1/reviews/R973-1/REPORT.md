[R973] NEGATIVE - exact head fc3569ab6808eadccf6102c60a1a3699f6021463

# Independent review R973-1: tsn-c-stack PR #45 / issue #46

- Repository: kebag-logic/tsn-c-stack, PR #45 (`fuzz-receive-paths` into `main`)
- Exact head `fc3569ab6808eadccf6102c60a1a3699f6021463`, tree `157ed1bef039ea3c9aa8dd6ca48847debdc569e3`
- Source base `bf02d81721f3e497fd8583f142d071e0b301a8cf`. Delta: 3 one-line commits, 19 files, +1780/-1. All of it is under `fuzz/`, apart from `docs/FUZZING.md`, `docs/VERIFICATION.md` and `README.md`. Nothing under `src/`, `include/`, `tests/` or `examples/` changes.
- Reviewer: an internal independent reviewer working in a cleared context with its own detached clone. No source edits, commits, pushes or GitHub writes were made.

## Verdict

**NEGATIVE.** The harnesses build, every generated seed replays cleanly, and 12 concurrent jobs ran for 300 s each (about 8.1 M executions) at this head with no finding. The sanitizer checks catch a planted out-of-bounds read, and the existing interface checks catch planted wrong-interface sends and publications.

However, the issue's frozen acceptance asks for "fake ports that check each sent frame and port call". That is not met:
- 10 planted core defects in the interface argument of port calls or in the Ethernet addresses of sent frames escape all four harnesses (F1, MAJOR).
- 3 planted timer-window defects escape the delay checks, which are weaker than the clauses the documents cite (F2).
- The seeding workflow of the restartable job loses or blocks seeds depending on the order of steps (F4).
- The job's exit status does not tell findings apart from setup failures or host-load timeouts (F5).
- The new code has readability defects under the owner's pristine rule (F6).
- `docs/FUZZING.md` claims a check that one harness does not make (F3), and `CHANGELOG.md` has no entry for the change (F7).

## Scope (from the issue's frozen acceptance)

Issue #46 body (no comments; no maintainer or manager scope comment exists on the issue). The acceptance items:
1. Fuzz every network receive path (ADP, ACMP, MAAP) under AddressSanitizer and UndefinedBehaviorSanitizer.
2. Use fake ports that check each sent frame and port call.
3. Keep the harnesses out of the library build.
4. Document how to build, run and reproduce.
5. Give one restartable, time-bounded job per harness so idle cores can run them.

| Item | Result at this head | Evidence |
|---|---|---|
| 1 | Met: `adp_rx`, `acmp_rx`, `acmp_adp_rx` and `maap_rx` each have a harness, built with `-fsanitize=address,undefined -fno-sanitize-recover=all` (`fuzz/CMakeLists.txt:21-23`). The library has no AECP or PTP parser, so there is nothing else to fuzz. | receipts 01, 02, 03, 09; M07 detected (receipt 04) |
| 2 | **Not met**: see F1 (and F2 for the timer checks). | receipts 04, 04b, 04c |
| 3 | Met: a separate CMake project; the root `CMakeLists.txt` is unchanged; hosted quality and bare-metal jobs pass at this head. | `git diff --stat`; receipt 13 |
| 4 | Partly met: see F3, F4 and F5. | `docs/FUZZING.md` |
| 5 | Met in form: `fuzz/fuzz-jobs.txt` has one line per harness and `fuzz/run_job.sh` is bounded by `-max_total_time`. The restart and seeding defects are in F4 and F5. | receipts 03, 07, 09, 10 |

## Findings

### F1 - MAJOR - Conformance, Tests, Robustness, Docs - the fake ports do not check every port call or the Ethernet addresses of sent frames

- **Where:**
  - `fuzz/fuzz_adp.c:58-87`: `fake_timer_start`, `fake_timer_stop`, `fake_gptp` and `fake_link_up` discard `interface`.
  - `fuzz/fuzz_adp.c:37-47`: no destination or source MAC check.
  - `fuzz/fuzz_maap.c:90-114`: `fake_timer_start`, `fake_timer_stop` and `fake_range` discard `interface`.
  - `fuzz/fuzz_maap.c:63-78`: no destination or source MAC check.
  - `fuzz/acmp_fake.c:39-61`: no destination MAC check, and no check that the source MAC is `cfg.mac[interface]`.
- **Authority:**
  - Issue #46 acceptance: "fake ports that check each sent frame and port call".
  - `docs/FUZZING.md:5`: "Fake ports check what the core sends and reports".
  - The PR body: "every port call".
  - `docs/PORTING.md:55`, the frame contract.
  - `docs/PORTING.md:479`: port calls take the actual interface.
- **Evidence:** a reviewer mutation probe (`scripts/mutation_probe.sh`, `scripts/mutations.tsv`, receipts 04 and 04b). Each plant was replayed over a 200-400 input corpus, then fuzzed for 90 s.
  - **Escaped:**
    - M01: ADP timer on another interface.
    - M02: ADP gPTP sample on another interface.
    - M03: ADP link read on another interface.
    - M04: ADP zero destination MAC.
    - M05: ADP zero source MAC.
    - M08: MAAP timer on another interface.
    - M09: MAAP range published on another interface.
    - M10: ACMP zero destination MAC.
    - M11: ACMP interface-1 frames sent with interface 0's source MAC.
    - M13: MAAP PROBE and ANNOUNCE sent to a zero destination MAC.
  - **Detected (controls):**
    - M06: ADP send on another interface.
    - M07: ADP read past a short frame (ASan).
    - M12: ACMP publication on the wrong interface.
- **Impact:** a core defect that misaddresses every frame, or that drives the wrong interface's timer, link or range port, passes the harnesses and the campaign. These are interoperability defects the issue asked the fake ports to catch. The PR text and `docs/FUZZING.md` claim more checking than the harnesses do.
- **Required outcome:**
  - Every fake port that takes an interface requires the configured one: ADP and MAAP interface 0; ACMP `< n_interfaces`, plus the sink's interface where a sink is named.
  - Every sent frame is checked for its destination MAC: the ADP/ACMP multicast (IEEE 1722.1-2021 Table B.1); the MAAP multicast for PROBE and ANNOUNCE (IEEE 1722-2016 B.4, Table B.10); for DEFEND, the address the core is specified to use.
  - Every sent frame is checked for its source MAC: the entity MAC, or `cfg.mac[interface]` for ACMP.
  - Alternatively, an owner scope decision narrows the acceptance. Either way, the docs and PR text must state the checks exactly.
- **Verification:** rerun `scripts/mutation_probe.sh` with `scripts/mutations.tsv`. Every plant M01-M13 must be DETECTED, and the seeds must still replay with exit 0.

### F2 - MINOR - Conformance, Tests, Docs - the timer-delay checks are weaker than the clauses they cite

- **Where:**
  - `fuzz/fuzz_adp.c:62-63` accepts any delay `<= ADP_ADVERTISE_MS` (5000 ms).
  - `fuzz/fuzz_maap.c:89-97` accepts a delay in either the probe window or the announce window, whatever timer is being armed.
- **Authority:**
  - `include/adp.h:86`: `ADP_DELAY_MAX_MS 4000u`, Milan v1.2 Table 5.50.
  - `include/adp.h:87`: `ADP_DELAY_STARTUP_MAX_MS 2000u`, Milan v1.2 5.6.3.5.2.
  - IEEE 1722-2016 B.3.4, cited by the harness.
  - The claims in `docs/FUZZING.md:12`, "timer delays stay within Milan v1.2 Table 5.50", and `docs/FUZZING.md:15`, "timer delays lie in their B.3.4 windows".
- **Evidence (receipt 04c):** three plants escaped.
  - M14: the ADP delay draw goes up to 4.9 s.
  - M15: the startup draw goes up to 4 s.
  - M16: MAAP waits the 30 s announce interval between probes.
- **Impact:** a delay outside its own clause's window is not caught, though the documents say it is.
- **Required outcome:**
  - ADP: check each arm against its kind. The advertise timer is 5000 ms; a delay draw is at most 4000 ms, or 2000 ms for the startup kind. The harness already reads core state and can tell the kind.
  - MAAP: require the probe window while probing and the announce window while defending.
  - Otherwise, reduce the documented claim to the bound actually checked.
- **Verification:** M14-M16 DETECTED, and the seeds replay with exit 0.

### F3 - MINOR - Docs, Tests - `docs/FUZZING.md` gives fuzz_acmp_adp a check it does not make

- **Where:** `docs/FUZZING.md:14` (fuzz_acmp_adp row, "Checks beyond the sanitizers: As fuzz_acmp.") and `fuzz/fuzz_acmp_adp.c:42-48`.
- **Evidence:** fuzz_acmp's owed-bound check, "a ready core accepts every frame and a declined frame calls no port", lives in the receive function of `fuzz/fuzz_acmp.c:27-36`. The fuzz_acmp_adp receive function calls the void `acmp_adp_rx` and checks nothing of the kind. Only the shared fake-port checks and `check_invariants` apply to it.
- **Impact:** a test claim in the documents is wrong.
- **Required outcome:** the row lists the checks fuzz_acmp_adp actually makes. For example: "The fake-port checks and sink invariants of fuzz_acmp; the owed-bound check applies to `acmp_rx` only."
- **Verification:** the documented checks match the code of `fuzz_acmp_adp.c` and `acmp_fake.c`.

### F4 - MINOR - Robustness, Tests, Docs - seeding drops generated or imported seeds depending on the order of steps

- **Where:**
  - `fuzz/run_job.sh:46-51`: `make_seeds` runs only when `$FUZZ_WORK/seeds` is absent, and seeds are copied only into an empty corpus.
  - `docs/FUZZING.md:39-51`.
  - `fuzz/import_pcap.py:47`.
- **Evidence (receipt 07):**
  - **Captures imported into a fresh `FUZZ_WORK` before the first job:**
    - `make_seeds` never runs.
    - The `acmp` job exits 1 on `cp: cannot stat .../seeds/acmp/*`, with no artifact.
    - The `adp` corpus starts from the single captured frame and has none of the generated seeds.
  - **Captures imported after a harness's first job:** they never reach its corpus.
  - **A file shorter than a pcap header (receipt 06):** `import_pcap.py` ends in a raw `struct.error` traceback instead of the named exit its docstring promises. A pcapng file gets a clean message.
- **Impact:**
  - The documented "builds and seeds `FUZZ_WORK` on first use" (`docs/FUZZING.md:50`) together with "Captured frames can be added as seeds" (`:39`) gives an order that silently drops the generated seeds.
  - For a harness without captured frames, that order turns every queued job into a non-zero exit.
  - A later import has no effect at all.
- **Required outcome:**
  - The generated and imported seeds reach the corpus whatever the order. For example: always generate into their own directory; add new seeds to an existing corpus; or pass the seed directory to libFuzzer as an extra corpus.
  - Or the documents state the one supported order.
  - `import_pcap.py` reports a truncated file by name.
- **Verification:** repeat receipt 07 scenarios A and B. Every job must exit 0, and both the generated and the imported seeds must be present in each corpus. The short-file case must exit non-zero with a one-line message.

### F5 - MINOR - Robustness, Docs - a job's exit status does not separate findings from setup failures, host-load timeouts or restarts

- **Where:** `fuzz/run_job.sh:40-58` and `docs/FUZZING.md:25`, `:59` and `:63-64`.
- **Evidence:**
  - **Docs vs public evidence:** the documents say a non-zero exit is a finding. The author's public campaign evidence (`review-evidence/tsnfuzz-r1/author/receipts/timeout-replays.txt`) lists 15 tsn-c-stack `timeout-*` artifacts in one 30-minute campaign: acmp_adp 8, adp 3, maap 4. Each replayed in 0-25 ms, and the author classed them as host load. That rule lives only outside the repository; the repository documents say nothing about `timeout-*` or `slow-unit-*` artifacts.
  - **Setup failures exit non-zero too:** a build or seeding failure also exits non-zero (receipt 07: rc 1, no artifact).
  - **Restart overwrites the log:** restarting a line with the same seed truncates `logs/HARNESS-SEED.log` (`>"$log"`, `run_job.sh:58`). Receipt 10 shows the restarted job's log replacing the first run's log.
  - **Undocumented prerequisites:** the script needs `bash` and `flock`, and the importer needs Python 3. The Build prerequisites (`docs/FUZZING.md:25`) name only Clang and CMake.
- **Impact:** a queue of idle cores cannot tell from the exit status alone whether a job found a defect, failed to start, or was starved by host load, and a restart can lose a finding's log. The restartable-job acceptance asks for this to be clear.
- **Required outcome:**
  - Distinct, documented exit codes or messages for setup failure and for timeout/slow-unit artifacts, or at least a documented triage rule in `docs/FUZZING.md`: replay the input alone, and if it runs in time, it was host load.
  - A log that a restart does not overwrite. For example, append, or name the log per run.
  - The full list of prerequisites.
- **Verification:**
  - A forced setup failure and a forced timeout (for example `-timeout=1` against a sleep plant) give the documented distinct outcomes.
  - A same-seed restart keeps the earlier log.

### F6 - MINOR - RTL (applied as the implementation lens; there is no HDL in this delta), Docs - readability under the owner's pristine rule

- **Hidden side effect in a name:** `fake_of()` (`fuzz/acmp_fake.c:24-29`) increments `port_calls`. Nothing in its name or comment says so, and `fake_seed` calls `(void)fake_of(ctx)` (`:86`) only for that side effect. The "a declined frame calls no port" check in `fuzz/fuzz_acmp.c:31-35` depends on it.
- **Wire offsets duplicated as bare numbers next to named copies:**
  - `fuzz/make_seeds.c:375-384` uses `frame + 6`, `frame[15]`, `frame + 34`, `frame + 26` and `8`, while `fuzz/fuzz_maap.c:32-35` names the same offsets `MAAP_O_*`.
  - `fuzz/acmp_frame.c:24-34` uses bare `pdu + 20`, `pdu + 28` and so on, while `fuzz/acmp_fake.c:20-22` names `ACMPDU_TALKER` and `ACMPDU_LISTENER`.
  - `fuzz/fuzz_maap.c:66-70` uses bare `0x22f0u`, `0xfeu` and `16u`, where the ADP and ACMP harnesses use named constants.
- **Configuration knowledge copied without a shared definition:** the sink-to-interface layout of `fill_config` (`fuzz/acmp_fake.c:149-154`, `k / 2u`, `k % 2u`) is repeated as `sink / 2u` and `sink % 4u / 2u` in `fuzz/make_seeds.c:240`, `:276` and `:289`. Nothing ties them together, so changing one silently mis-targets the seeds.
- **Unexplained scenario constants and a misleading name:**
  - `fuzz/make_seeds.c:236`: six binds, with no reason given against `ACMP_OWED_MAX` (8) and the two-slot BIND_RX rule. Its loop variable is named `sink` but counts commands.
  - `:256`: eight timer steps.
  - `:302`: twelve timer steps.
  - `fuzz/acmp_fake.c:120-121`: stream destination MAC base and VLAN 2.
- **Impact:** a human reviewer has to reconstruct hidden coupling and the meaning of magic numbers. The owner rule of 2026-11-29 makes this a finding, not a nit.
- **Required outcome:**
  - A name or comment that states the counting.
  - Shared, named offsets: one table per PDU used by the harness, the encoder and the seeds.
  - One shared definition of the sink and source interface layout.
  - Why-comments, with clause IDs where they apply, for each scenario count and stream value.
- **Verification:** reading the diff; seeds replay unchanged (receipt 02 counts).

### F7 - MINOR - Docs - `CHANGELOG.md` has no entry for the new fuzzing campaign

- **Where:** `CHANGELOG.md` "Unreleased", unchanged by the delta.
- **Authority:** eight of the last nine merged PRs (#44, #41, #40, #38, #36, #34, #33, #28) each add an "Unreleased" line. `README.md:56` sends the manager to the change log.
- **Impact:** the change log does not record the new harnesses, scripts and campaign procedure.
- **Required outcome:** one "Unreleased" line that names the harnesses, the job script and list, the importer and `docs/FUZZING.md`, and states that no library source changes.
- **Verification:** `git diff bf02d81..HEAD -- CHANGELOG.md` shows the entry.

### R1 - RESIDUE - PR body

The PR #45 body does not name issue #46 (`closingIssuesReferences` is empty).

**Exact fix:** add the line `Closes #46.` to the PR description.

(The PR body's "every port call" claim is not residue. It is part of F1.)

### Suggestions (do not affect the verdict)

- **S1:** no hosted job configures or builds `fuzz/`, or replays its seeds. The harnesses read core internals (`a->sinks`, `owed_count`, `reentries`, `departing_owed`, `m->queue`, `m->queued`), so a core refactor can break the fuzz build unnoticed; it would show up only as failing queue jobs. A smoke job (configure, build, `make_seeds`, `-runs=0` replay) would keep the harnesses current without touching the library build.
- **S2:** the setup of `fuzz/fuzz_acmp_adp.c:27-40` asserts only that each BIND_RX was accepted. The reviewer probe (`scripts/setup_probe.py`, receipt 05) shows that the setup does bind every sink, start discovery and name `FUZZ_TALKER_ID(sink)`. Asserting this in the harness would stop a core change from silently weakening it.
- **S3:** the fakes model a perfect port and never deliver a stray or stale expiry, though the cores count them (`docs/PORTING.md:148`, `:210` and `:450`; the author's coverage notes list these lines as unexecuted). An operation that delivers an expiry with no timer armed would reach them.
- **S4:** `docs/CODING_STANDARD.md` scopes its closed comment contract and gates to `src/`, `include/`, `tests/` and `examples/`, but its first sentence reads as unconditional. A sentence stating which rules apply to `fuzz/` would remove the ambiguity for the prose comments the delta adds.

### Prior public review findings

None exist at this head. PR #45 has no reviews, no inline comments and no review-finding comments; its only comment is the review-start notice. Issue #46 has no comments. There is nothing to resolve or retain.

## Lens ledger (reviewer-owned)

| Lens | State | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | UNCLEAN (F1, F2) | The issue #46 acceptance. Clause citations in all `fuzz/*.c` and `*.h` files, cross-checked against `include/adp.h`, `include/acmp.h`, `include/maap.h` and `docs/PORTING.md`. Dictionary values (`0x5038`, `0x002c`, `0x0810`, flags 0x0002/0x0008/0x0040, multicast MACs). Plants M01-M16. | R973-1 | fc3569ab6808eadccf6102c60a1a3699f6021463 |
| RTL (no HDL in delta; applied as the implementation lens on the C harnesses, build and scripts) | UNCLEAN (F6) | `fuzz/CMakeLists.txt`, every harness, fake, encoder and the seed generator, read in full. Build with `-Werror` under both sanitizers (receipt 01). Setup probe (receipt 05). | R973-1 | fc3569ab6808eadccf6102c60a1a3699f6021463 |
| Robustness | UNCLEAN (F1, F4, F5) | `run_job.sh`: concurrent cold start of 4 jobs (receipt 03), 12 concurrent 300 s jobs (receipt 09), a finding and a restart (receipt 10), seeding order (receipt 07). `import_pcap.py` on little- and big-endian, VLAN-tagged, short and pcapng input (receipt 06). | R973-1 | fc3569ab6808eadccf6102c60a1a3699f6021463 |
| Tests | UNCLEAN (F1, F2, F3, F4) | Oracle strength: 16 plants, 3 controls detected, 13 escaped (receipts 04, 04b, 04c). Seed replay (receipt 02). Campaign at head (receipt 09). Author campaign and coverage receipts, with a manifest hash check (receipt 11). | R973-1 | fc3569ab6808eadccf6102c60a1a3699f6021463 |
| Docs | UNCLEAN (F1-F7; residue R1) | `docs/FUZZING.md`, `docs/VERIFICATION.md` (+5), `README.md` (+1/-1), `CHANGELOG.md`, script and module headers, PR body. Comment rule scan of the delta: no lane labels, review rounds, reviewer IDs or comment IDs; no non-ASCII bytes. | R973-1 | fc3569ab6808eadccf6102c60a1a3699f6021463 |

**Checks with no finding:**
- Commit subjects are one line, with no body or trailer, under the repository identity.
- The privacy gate passes, and so does the licence gate with its self-test (receipt 08).
- The port-contract gate passes.
- SPDX lines are present on every new file.
- Script modes are 100755, data and source files 100644.
- No submodule gitlinks exist in this repository.

## Executed evidence (this round)

All receipts are under `receipts/`. They were run on a host with Clang 23.1.5 and CMake 4.5.0, at most 16 parallel jobs.

| Receipt | What ran | Result |
|---|---|---|
| 01 | Configure and build `fuzz/`, then `make_seeds` | rc 0; 6/17/5/6 seeds |
| 02 | `-runs=0` replay of the seeds, with the dictionary | rc 0 for all 4 harnesses |
| 03 | 4 `run_job.sh` jobs at once from an empty `FUZZ_WORK`, 120 s | all rc 0, no artifacts |
| 04, 04b, 04c | Mutation probe, 16 plants | 3 controls detected, 13 escaped (F1, F2) |
| 05 | Setup probe of fuzz_acmp_adp | the setup claim holds (S2) |
| 06 | `import_pcap.py` probes | correct for both byte orders and VLAN input; short file gives a traceback (F4) |
| 07 | Seeding-order probes | scenario A: job rc 1 and generated seeds skipped; scenario B: import ignored (F4) |
| 08 | Privacy, licence and port-contract gates | pass. The traceability gate needs the full test toolchain, which is absent here; hosted CI ran the gates. |
| 09 | 12 concurrent `run_job.sh` jobs, 300 s each | about 8.1 M executions, all rc 0, no artifacts, no timeouts |
| 10 | `run_job.sh` on plant M07 | rc 1, crash artifact, reproduces; a same-seed restart overwrote the log (F5) |
| 11 | Public evidence manifest | 49/49 hashes match; no unlisted file |
| 12 | Clone integrity after the probes | see below |
| 13 | Hosted checks at the exact head | quality and bare-metal (push and pull_request) pass; no step skipped; none builds `fuzz/` |

**Clone integrity after the probes (receipt 12):**
- Index tree `157ed1bef039ea3c9aa8dd6ca48847debdc569e3` equals the HEAD tree.
- Every tracked blob re-hashes and every mode matches.
- The work tree is clean, with no untracked or ignored entries left. One configure directory created by the traceability gate, and a `__pycache__`, were removed.
- There are no gitlinks.

## Real limits

- The reviewer did not run the full repository gate bank, the 518-plant core mutation campaign or the Clang 18 gates; no pinned Clang 18 is on this host. The delta touches none of the directories those gates read. Hosted CI ran its bank at this head.
- The campaigns here are short: 120 s and 300 s. They are not a proof that the cores are free of defects.
- The author's 30-minute campaign is published only as totals, scripts and replay timings. Its job logs and artifacts are not in the public evidence, so its "no crash, leak or report" result cannot be re-run from public material.
- The author's gate receipts name no head commit.
- Standard texts were not available. Clause citations were checked for consistency with the repository's own cited constants, not against the standards.
- The pinned simulator was not needed or used, as there is no HDL in the delta. Physical calibration was NOT RUN, and this review offers no hardware proof.

## Pending manager duties

- Build the current-dev merge candidate (source base `bf02d81721f3e497fd8583f142d071e0b301a8cf`, live dev `c4c59cfd12b757ed673029d3ec71741966092d7e`) on the builder and native banks at the merge turn, and link the receipts. No manager source bank ran at this exact head, and this review claims none.
- Hosted and act acceptance.
- Carry R1 to the residue checklist.
- Obtain the second independent review; the contribution rules require two positive reviews.
- Decide whether to accept F1 as written or narrow the issue's "each sent frame and port call" acceptance by an owner decision.

R973-1 FINISHED
