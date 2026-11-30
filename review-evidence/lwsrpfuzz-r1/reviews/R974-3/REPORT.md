[R974] NEGATIVE - exact head 6dc02c225d0b21f5dd195a03ce5c1757d4f3df20

# R974-3 independent review: kebag-logic/lwSRP#24 / PR #23

- Exact head: `6dc02c225d0b21f5dd195a03ce5c1757d4f3df20`, tree `29ddf8f29b861e98206b61f7d04cd35982aa4427`. PR #23 head matches.
- Source base: `e27b34c9231abaa862bdb73f807238b330aa4c51`. Previously reviewed head (R974-2): `2b6672b0093bc0df00a1985467e9ccb067e59141`.
- Delta judged: `2b6672b0..6dc02c2`, six commits, ten files under `fuzz/` and `doc/fuzzing.md`. Code that the delta does not touch keeps its R974-2 lens verdict, except where the delta changes what it depends on.
- No source under `src/` or `tests/` changes in the whole PR. The repository has no submodules and no HDL. The RTL lens below is the implementation lens: C harnesses, the shell job script and the Python importer.

## Verdict

NEGATIVE. Four MINOR findings are open:

- **N1.** The new exit status 5 does not hold for its own example. A queue's SIGTERM to the job's process group ends the script with 143 and no message.
- **N2.** The guide's prerequisites are stale. The delta dropped `find` and added `cmp`, but the guide still asks for findutils and never names diffutils.
- **N3.** The PR body's "Campaign at this head" figures are from the previous head. They do not match the campaign run for this head.
- **N4.** Readability of the new importer self-test: a local name shadows the module's `frames()`, a builder has no docstring, and a failure message prints a `struct` format character.

All R974-2 findings (F1 to F3, RS1 to RS3) are resolved at their cause. Three new RESIDUE items and six SUGGESTIONS are listed below.

## Scope reconstructed from the issue

Issue #24 body, the only scope statement (it has no comments):

- Fuzz the MRPDU parser and the MSRP, MVRP and MMRP receive paths (IEEE 802.1Q-2018 clauses 10.8, 11.2 and 35.2).
- Run them under AddressSanitizer and UndefinedBehaviorSanitizer, in both option sets.
- Keep the harnesses out of the library build.
- Document how to build, run and reproduce.
- Give one restartable, time-bounded job per harness, so that idle cores can run them.

R974-1 F2 settled "both option sets" as default and milan-scale, with end-station added (`doc/fuzzing.md:28-40`). The delta changes no scope item. It changes job classification, seeding, the importer self-test, one parser-harness check and comments.

## Prior public findings, resolved or retained at this head

I read these only after my own pass over the diff and my own probes.

| ID | Status at 6dc02c2 | Evidence at cause |
| --- | --- | --- |
| R974-2 F1, importer self-test misses six of eight plants | RESOLVED | `fuzz/import_pcap.py:141-199` now compares every seed's name and content against values spelled in the test. It covers four magics in both byte orders, the link-type refusal, repeats and other EtherTypes, and a truncated header. My 17 mutants (`receipts/mutate_importer.log`): all 15 that break a stated rule are KILLED. The two survivors break rules the docstring does not state; see S1. Readability of the new code is N4. |
| R974-2 F2, a concurrent job's artifact turns a clean job into a finding | RESOLVED | `fuzz/run_job.sh:110-125` prefixes this run's artifacts with `SEED-START-PID-` and classifies the exit by that prefix alone. `receipts/probe_run_job.log` foreign-crash: a sibling's `crash-` file present, this run interrupted, rc=5, not 1. `receipts/probe_finding.log`: a planted crash gives rc=1 with a run-named input `41-1795994861-2414419-crash-…`. A clean run beside that foreign input gives rc=0. The new exit status 5 has its own defect, N1. |
| R974-2 F3, "three ports" stale for end-station | RESOLVED | `fuzz/mrp_driver.h:5-6`, `fuzz/fuzz_msrp.c:6-7`, `fuzz/fuzz_mvrp.c:6-7`, `fuzz/fuzz_mmrp.c:6-7`, `fuzz/fuzz_record.h:12-13`, `fuzz/make_seeds.c:123-125` and `doc/fuzzing.md:15` now state the one-port case. `grep -n three` leaves only qualified or unrelated uses. `fuzz/mrp_driver.h:29-31` was already qualified. |
| R974-2 RS1, "base revision" | RESOLVED | `doc/fuzzing.md:39` names and links pull request 22. |
| R974-2 RS2, importer docstring grammar | RESOLVED | `fuzz/import_pcap.py:10-12` uses the exact fix. |
| R974-2 RS3, PR body "on three ports" | RESOLVED | The PR body now reads "on three ports, or one in the end-station option set". |
| R974-2 S1, one seed stamp per build | NOT ADOPTED, still a suggestion (S3 below) | `receipts/make_seeds_across_builds.log`: the three builds' seeds are byte-identical again, 23 files each. |
| R974-2 S2 (from R974-1 S2), record decoder | NOT ADOPTED, still a suggestion (S2 below) | `doc/fuzzing.md:139` still says "Decode the records" and gives no tool. |
| R974-2 S3, `put_record` names no path | ADOPTED | `fuzz/make_seeds.c:115-120` reports through `fail_path("write", path)`. |
| R974-2 S4, `on_leaveall` type check | ADOPTED | `fuzz/fuzz_mrpdu.c:57`. `receipts/probe_leaveall_check.log`: a parser mutant that delivers every LeaveAll with type 0 stops on the generated seeds, rc=77, "a delivered LeaveAll names a known attribute type". The check is sound against `src/core/mrp_pdu.c:159-205`: a LeaveAll is delivered only for a type whose `attr_len` is non-zero. |
| R974-2 S5, evidence pointers | RETAINED as a suggestion (S5 below) | The round-3 page still cites `receipts/round3/…` and `campaign-job-logs.tar.zst`. Neither is in the published tree (`receipts/evidence-verification.txt`). |
| R974-1 F1 to F7, R1, S1 to S5 | RESOLVED at R974-2, unchanged except as noted | The delta touches the causes of F3 (seeding) and F4 (importer). F3: `run_job.sh:81-85` now copies a seed the corpus lacks or holds with other content. `receipts/probe_run_job.log` reseed: a corrupted corpus copy is restored, rc=0. F4: the S-tag, C-tag, application-name and short-file mutants are KILLED. F1's campaign line has gone stale again at this head; that is N3, a new cause. |

## Findings

### N1 MINOR: exit status 5 does not hold for "a queue's SIGTERM" sent to the job

- **Lenses:** Robustness, Tests, Docs, RTL (implementation lens).
- **Location:** `fuzz/run_job.sh:118-130`, the claims at `fuzz/run_job.sh:34` and `doc/fuzzing.md:118` ("A signal, such as a queue's SIGTERM, stopped libFuzzer without an input").
- **Authority/evidence:** `scripts/probe_run_job.sh` produced `receipts/probe_run_job.log`. Each job ran in its own session:
  - SIGTERM to the libFuzzer process alone: rc=5, as documented.
  - SIGINT to the job's process group, as a terminal sends: rc=5.
  - SIGTERM to the job's process group: **rc=143**, with no message on standard error. libFuzzer was also gone. Queues and time limits send this, for example timeout(1), a systemd stop or a batch scheduler.
  - `receipts/probe_timeout_term.log`: under `timeout -s TERM`, the log shows "libFuzzer: run interrupted; exiting". The script never reaches its classification.
  - The cause: the script runs libFuzzer in the foreground and sets no trap. Bash's default SIGTERM action ends the script at once, before line 121. SIGINT works only because bash waits for a child that handles SIGINT.
  - The author's probe (`author-r3/receipts/lwSRP/lw-shared-artifact.txt`) signalled libFuzzer alone, so it could not show this.
  - Not run: SIGTERM to the script alone. By the same default action, the script would end with 143 and leave libFuzzer running without supervision until its time ends.
- **Impact:** the delta adds exit 5 for exactly this case, but a queue that SIGTERMs a job sees 143. 143 is not in the exit table, and stderr carries no explanation. An operator following `doc/fuzzing.md:111-118` cannot tell an interruption from any other kill. The header and the guide promise a status the script does not give.
- **Required outcome:** do one of these.
  - Make the script turn a SIGTERM or SIGINT it receives into exit 5. For example, run libFuzzer in the background, trap TERM and INT to forward the signal, then wait again for libFuzzer's own status and classify as now.
  - Or narrow `run_job.sh:34` and `doc/fuzzing.md:118` to the delivery that gives 5: a SIGTERM or SIGINT that reaches libFuzzer while the script survives. Also state that a signal which ends the script gives 128 plus the signal number.
- **Verification:** rerun `scripts/probe_run_job.sh CHECKOUT SCRATCH`. term-group must give rc=5 or match the narrowed text. term-fuzzer and int-group must stay 5. Rerun `scripts/probe_finding.sh CHECKOUT SCRATCH`: planted-crash must stay 1 and clean-after-foreign-crash must stay 0.

### N2 MINOR: the job script's prerequisites still name findutils and omit diffutils

- **Lenses:** Docs.
- **Location:** `doc/fuzzing.md:59` ("also needs Bash, GNU coreutils and findutils"). Against `fuzz/run_job.sh:83`.
- **Authority/evidence:** the delta removed the script's only `find` call (2b6672b `run_job.sh:116`) and its `mktemp`. It added `cmp` at `run_job.sh:83`. `cmp` is part of GNU diffutils, not coreutils (`cmp --version` reports "GNU diffutils"). At this head the script runs `cmp`, `cp`, `date`, `dirname`, `mkdir`, `realpath`, `touch` and `flock`, and no findutils tool.
- **Impact:** the guide's dependency list is wrong in both directions. A host without diffutils makes `cmp` fail with status 127, so `|| cp` copies every seed on every start. No error is shown; the guide has promised that copy happens only for missing or changed seeds.
- **Required outcome:** replace findutils with [GNU diffutils](https://www.gnu.org/software/diffutils/) at `doc/fuzzing.md:59`. For example: "The job script also needs Bash, GNU coreutils and GNU diffutils." Keep the links.
- **Verification:** `grep -nwo 'find\|cmp\|mktemp' fuzz/run_job.sh` agrees with the prerequisites sentence. The doc checks pass.

### N3 MINOR: the PR body's "Campaign at this head" is the previous head's campaign

- **Lenses:** Docs, Tests.
- **Location:** PR #23 body, paragraph "Campaign at this head: 30 minutes for each of the twelve configurations …, five workers each, 1.85 billion executions."
- **Authority/evidence:** in the published evidence (`receipts/evidence-verification.txt`, manifest hashes match), the 30-minute, five-worker, 1.85-billion campaign ran at `2b6672b0`. The previous round recorded that (`author-r3/REVIEW-READY.md`, "Round-2 campaign"; R974-2 table, R974-1 F1 row). The campaign for this code (`author-r3/receipts/campaign-totals.txt`) ran at `311921e8` for 600 s with three workers per configuration. Its twelve lwSRP rows sum to 685,614,174 executions, every status rc=0. `311921e..6dc02c2` changes comments only; I checked that the diff has no non-comment line. The delta changed run_job.sh classification and the importer, so the earlier campaign did not run this code.
- **Impact:** the PR states a duration, worker count and execution figure for this head that this head did not run. This is a measurement claim, so it is not wording residue. The R974-1 F1 cause (a campaign claim that must match its evidence) recurs.
- **Required outcome:** replace the paragraph with the campaign that ran this code. For example: "Campaign at 311921e (6dc02c2 changes comments only): 10 minutes for each of the twelve configurations, three workers each, 685.6 million executions; every job exited 0 with no artifact." Alternatively, run a campaign at 6dc02c2 and state it. Manager-owned: the author may not edit PRs.
- **Verification:** the PR body's figures equal the rows of the cited campaign-totals receipt and name its head.

### N4 MINOR: readability of the new importer self-test (owner pristine rule)

- **Lenses:** RTL (implementation lens), Tests.
- **Location:** `fuzz/import_pcap.py:169-177`, `:134-138` and `:178`.
- **Authority/evidence:** owner rule 2026-11-29: readability, naming and missing why-comments are real findings.
  - (a) `check_formats` binds a local `frames = [...]` (`:169`). That shadows the module's generator `frames()` (`:51`), which `import_captures` calls. A reader of `:177` meets two meanings of one name in one file. The sibling builder already avoids this with `frames_in` (`:134`).
  - (b) `synthetic_capture` (`:134`) is the only new test builder without a docstring. Its keyword parameters `order`, `magic`, `linktype` and `tail` are the whole interface of the refusal and truncation cases. `tail` (raw octets appended after the last record) needs a reader to trace `check_truncation` to understand it.
  - (c) The failure message at `:178` interpolates the `struct` byte-order character: "the usec < capture gives …". The case name on `:176` already uses `le` or `be`.
- **Impact:** extra effort for a human reviewer in code added by this delta. Behaviour is correct (`receipts/import-selftest.log`, `receipts/mutate_importer.log`).
- **Required outcome:** rename the local, for example `test_frames`. Give `synthetic_capture` a one-line docstring that names its parameters, for example "A classic pcap file of frames_in, in byte order `order`, with magic, link type and raw tail octets." Print `le` or `be` in the failure message.
- **Verification:** read the diff. `python3 fuzz/import_pcap.py --self-test` passes, and `scripts/mutate_importer.py` gives the same KILLED set.

### RESIDUE (wording only; does not affect the verdict)

- **RS1** `doc/fuzzing.md:96-97`: two consecutive sentences start with "So". The second ("So generated and imported seeds reach the corpus in either order…") now follows the regenerated-seed sentence, not the merge sentence it concludes from. Exact fix: swap lines 96 and 97. Change the moved line to "A seed that the generator regenerated with new content also replaces the corpus copy of the same name."
- **RS2** `doc/fuzzing.md:100` and `fuzz/run_job.sh:25`: START and PID in `SEED-START-PID-KIND-HASH` are not defined. Exact fix for the guide: "Each run names its artifacts SEED-START-PID-KIND-HASH: its seed, start time in Unix seconds and script process ID, then libFuzzer's kind and hash." Then: "It classifies its exit by those alone." For the script header: "as SEED-START-PID-KIND-HASH (START in Unix seconds, PID this script's), its own run name first,".
- **RS3** `fuzz/mrp_driver.h:5-7`: the edited header paragraph is left ragged. Line 6 ends after "plays", while 6dc02c2 rewrapped the three harness headers to the file width. Exact fix: rewrap lines 5-12 as one paragraph at the file's width.

### Suggestions (do not affect the verdict)

- **S1** `fuzz/import_pcap.py:80,104`: two mutants survive the self-test (`receipts/mutate_importer.log`). One lowers the minimum frame from EtherType plus one octet to EtherType alone. The other caps the record payload at 16 octets instead of 0xFFFF. Neither rule is stated in the docstring, so "checks every rule above" still holds. Consider stating both rules and adding a frame with a zero-length MRPDU and an over-long one.
- **S2** (carried) `doc/fuzzing.md:139`: provide a small record decoder for "Decode the records".
- **S3** (carried) `fuzz/run_job.sh:87-88`: the shared seed stamp relies on the three builds writing identical seeds. That still holds (`receipts/make_seeds_across_builds.log`), but nothing keeps it true. Consider one stamp per build, or a comment saying why the seed PDUs do not depend on the options.
- **S4** (pre-delta, comment only) `fuzz/mrp_driver.h:14-18`: the header lists "a port holding a refused PDU refuses receive". It omits the local-declaration refusal that `fuzz/mrp_driver.c` checks and `doc/fuzzing.md:49` lists. Consider "refuses receive and local declarations".
- **S5** (evidence, not the PR) the round-3 author page cites `receipts/round3/…` and `campaign-job-logs.tar.zst`, which are absent from the published tree. `author-r3/receipts/campaign-totals.txt` shows "runs 4" beside three rc=0 statuses per configuration and does not say what the fourth run is. Correct the pointers and explain the column.
- **S6** `fuzz/run_job.sh:118,127`: the exit-5 test relies on libFuzzer's default `-interrupt_exitcode` of 72. Consider passing `-interrupt_exitcode=72` explicitly, so the script and the comment at `:126` cannot drift from a changed default.

## Lens results (delta-focused, with artifact-specific evidence)

- **Conformance:** CLEAN.
  - The new LeaveAll check (`fuzz/fuzz_mrpdu.c:57`) matches the parser's contract for 10.8: a LeaveAll is delivered only for a known attribute type (`src/core/mrp_pdu.c:159-205`). Its mutant is killed.
  - The importer's EtherTypes (Table 10-2), the C-tag and S-tag stripping and the application octets are checked against values spelled in the self-test, and the mutants are killed.
  - All issue acceptance items still hold:
    - ASan+UBSan with `-fno-sanitize-recover=all` (`fuzz/CMakeLists.txt:39`).
    - Three option sets build with `-Werror` (`receipts/build-*.log`).
    - The library build is unchanged.
    - Build, run and reproduce are documented.
    - One restartable, time-bounded job per harness and option set (`fuzz/fuzz-jobs.txt`).
- **RTL (implementation):** UNCLEAN.
  - N1 (`run_job.sh` signal handling) and N4 (importer self-test readability).
  - Otherwise sound:
    - The run-scoped artifact prefix works (planted crash rc=1, foreign crash ignored).
    - The `cmp`-based reseed works.
    - The physical-path guard works: rc=2 both through a symlink into the checkout and through a symlinked checkout path, with nothing created.
    - The `put_record` path report and the header comments are correct.
- **Robustness:** UNCLEAN: N1. Concurrent jobs are now classified independently, as shown by the foreign-crash probe.
- **Tests:**
  - UNCLEAN: N1 (the group-signal case is untested and fails), N3 (the campaign claim does not match this code's campaign) and N4.
  - Positive evidence:
    - Importer self-test rc=0, and 15 of 15 rule-breaking mutants killed.
    - LeaveAll check mutant killed.
    - 60 s ASan+UBSan smokes of all twelve harness and option-set pairs at this head: all rc=0, 0 artifacts, 0.32 M to 4.89 M runs each (`receipts/smoke_summary.log`).
    - Generated seeds identical across the three builds.
- **Docs:**
  - UNCLEAN: N1, N2 and N3.
  - The local doc checks pass at this head (`receipts/doc-checks.log`): sentences rc=0, references rc=0 with 0 unlinked, and the reference self-test passes 79 cases. Its SYNTAX lines are informational and also appear at base.
  - No comment in the delta names a bench lane, lane, review round, reviewer ID or issue-comment ID. The new `doc/fuzzing.md:39` link to pull request 22 is in guide prose, which may name it.
  - Commit subjects are one line with no body, per `CONTRIBUTING.md`.

## Reviewer-owned ledger

| Lens | CLEAN/UNCLEAN | Examined artifacts | Covering round | Exact head |
| --- | --- | --- | --- | --- |
| Conformance | CLEAN | `fuzz/fuzz_mrpdu.c`, `src/core/mrp_pdu.c:136-210`, `fuzz/import_pcap.py` (Table 10-2, tags), `fuzz/CMakeLists.txt:39,55`, issue #24 acceptance; `receipts/probe_leaveall_check.log`, `receipts/mutate_importer.log`, `receipts/build-*.log` | R974-3 | 6dc02c225d0b21f5dd195a03ce5c1757d4f3df20 |
| RTL (implementation) | UNCLEAN (N1, N4) | `fuzz/run_job.sh`, `fuzz/import_pcap.py`, `fuzz/make_seeds.c`, `fuzz/mrp_driver.h`, `fuzz/fuzz_record.h`, `fuzz/fuzz_{mrpdu,msrp,mvrp,mmrp}.c` delta; `receipts/probe_run_job.log`, `receipts/probe_finding.log` | R974-3 | 6dc02c225d0b21f5dd195a03ce5c1757d4f3df20 |
| Robustness | UNCLEAN (N1) | `fuzz/run_job.sh:63-131`; `receipts/probe_run_job.log`, `receipts/probe_timeout_term.log`, `receipts/probe_finding.log` | R974-3 | 6dc02c225d0b21f5dd195a03ce5c1757d4f3df20 |
| Tests | UNCLEAN (N1, N3, N4) | importer self-test, parser-harness LeaveAll check, twelve-pair smoke, seed identity, author campaign and gate receipts (manifest-verified); `receipts/smoke_summary.log`, `receipts/mutate_importer.log`, `receipts/make_seeds_across_builds.log`, `receipts/evidence-verification.txt` | R974-3 | 6dc02c225d0b21f5dd195a03ce5c1757d4f3df20 |
| Docs | UNCLEAN (N1, N2, N3) | `doc/fuzzing.md`, `fuzz/run_job.sh` header, `fuzz/import_pcap.py` docstring, harness headers, PR #23 body, commit subjects; `receipts/doc-checks.log` | R974-3 | 6dc02c225d0b21f5dd195a03ce5c1757d4f3df20 |

## Evidence I executed

Scripts are under `scripts/`, receipts under `receipts/`. Absolute paths in receipts are replaced with `$PACKET`, `$CHECKOUT` and `$TMPDIR`.

- `scripts/build_and_smoke.sh` gives `build-*.log`, `import-selftest.log`, `doc-checks.log`, `make_seeds_across_builds.log`, `smoke/*` and `smoke_summary.log`. I ran the same commands inline first; the script records them.
  - Clang 23.1.5 with libFuzzer, ASan and UBSan, and `-Werror`. All three option sets build with 0 warnings.
- `scripts/probe_run_job.sh` gives `probe_run_job.log`: the symlink guards, the three signal cases, the foreign crash and the reseed.
- `scripts/probe_timeout_term.sh` gives `probe_timeout_term.log`.
- `scripts/probe_finding.sh` gives `probe_finding.log`: a planted crash in an exported copy, then a clean run beside a foreign crash input.
- `scripts/mutate_importer.py` gives `mutate_importer.log`.
- `scripts/probe_leaveall_check.sh` gives `probe_leaveall_check.log`.
- `receipts/evidence-verification.txt`:
  - The published author receipts match the evidence MANIFEST.json hashes.
  - The evidence commit is unsigned, and the tree holds no signature file.
  - There are 0 hosted check-runs at the exact head.
- `receipts/restore-verification.txt`:
  - HEAD, tree, index and modes equal the exact head, with 0 gitlinks.
  - One stray 36-octet planted-defect input was found. My own first LeaveAll probe wrote it into the checkout because that probe had no artifact prefix. I moved it to the unpublished scratch, fixed the probe and reran it.
  - The final status is clean, including ignored files.

## Real limits

- No manager source bank ran at this head, and I claim none. Source-head execution evidence is the author's published receipts at `311921e8`, plus my own focused probes and smokes. The final current-dev candidate (base `e27b34c9`, live dev `c4c59cfd`) is not built here.
- The published evidence packet has no cryptographic signature, and its commit is unsigned. I verified content only against MANIFEST.json's `published_sha256`.
- There is no exact-head hosted evidence: 0 check-runs, and the combined status is pending with 0 contexts. Hosted and act acceptance belong to the manager.
- My smokes are 60 s per pair. That is no substitute for a campaign at 6dc02c2; N3 covers the claim.
- I did not run SIGTERM to the script alone (N1 notes the expected outcome). I did not run the full parent, PP, gPTP, Yosys or builder banks, Docker/act or hardware. Physical calibration was NOT RUN. The scoped Verilator was not needed, because the repository has no HDL.

## Pending manager duties

- Correct the PR body's campaign paragraph (N3). The author may not edit PRs.
- Carry RS1 to RS3 to the residue checklist.
- Build and validate the current-dev merge candidate (builder and native banks), and link its receipts.
- Secure the second independent review and the rest of the full completion bar before merge.

R974-3 FINISHED
