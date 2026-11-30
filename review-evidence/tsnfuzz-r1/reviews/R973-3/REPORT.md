[R973] NEGATIVE - exact head 98e0e6100077a55030e0416785581f06cea1bd56

# Independent review R973-3: tsn-c-stack PR #45 / issue #46

- **Head:** `98e0e6100077a55030e0416785581f06cea1bd56`, tree `4b99895a67da0f69f00fa25d1afadbd619e5f221`.
- **Source base:** `bf02d81721f3e497fd8583f142d071e0b301a8cf`. The live dev tip `c4c59cfd12b757ed673029d3ec71741966092d7e` is the manager's merge-turn candidate. This review does not cover it.
- **Delta since the last reviewed head (R973-2 at `4090be7`):** 5 commits, `cbc0b7c`, `40dd661`, `bbd7c83`, `a886b3c` and `98e0e61`. They touch 8 files under `fuzz/`, `docs/FUZZING.md` and `CHANGELOG.md`. Nothing under `src/`, `include/`, `tests/` or `examples/` changes.
- **Method:** I read the full diff from the base and every `fuzz/` file at the head before reading any prior finding. I then judged the delta and each prior finding at its cause. Probes ran in disposable copies or work directories outside the clone, and the clone was verified byte-exact afterwards (`receipts/clone-state.txt`).

## Verdict

**NEGATIVE.** All seven MINOR findings and both residues from R973-2 are resolved at their cause, and the harness oracles work. Three plants of mine (a wrong MAAP version, a wrong ADP advertise interval and a wrong ACMP EtherType) are each caught by the check that names them. Four new MINOR findings keep the verdict negative:

- **F1:** exit status 5 is not what the docs describe. The documented case, a queue's SIGTERM, makes the job exit 143. A SIGTERM to the job script's PID also leaves libFuzzer running as an orphan.
- **F2:** the importer's docstring still says `--self-test` "checks every rule above". Four planted defects in its stderr reports and its refusal exit status all pass the self-test.
- **F3:** `make_seeds` silently truncates long seed paths. It exits 0 having written 13 of 34 seeds under colliding names. This code is older than the delta.
- **F4:** in the self-test, a local variable `frames` hides the module's `frames()` function.

There are also two RESIDUE wording items and four suggestions. Every finding is cheap to fix, and none needs a library change.

## Scope (from the issue's frozen acceptance)

Issue #46 has a body and no comments. Its acceptance:

1. Fuzz every network receive path (ADP, ACMP, MAAP) under ASan and UBSan.
2. Use fake ports that check each sent frame and port call.
3. Keep the harnesses out of the library build.
4. Document how to build, run and reproduce.
5. Give one restartable, time-bounded job per harness, so that idle cores can run them.

| Item | At this head |
|---|---|
| 1 | `adp_rx`, `acmp_rx`, `acmp_adp_rx` and `maap_rx` have harnesses, with `-fsanitize=address,undefined -fno-sanitize-recover=all` (`fuzz/CMakeLists.txt:21-23`). AECP and PTP have no parser in the library, as `docs/FUZZING.md:17` says. **Met.** |
| 2 | Every port and environment callback checks its interface or index. Every send checks length, addresses, EtherType, subtype, message type and length field. The ADP and MAAP fakes also check timer windows. **Met** (plants O1-O3, and the prior M01-M16). |
| 3 | `fuzz/` is a separate CMake project, and the top-level build does not include it. **Met.** |
| 4 | `docs/FUZZING.md`. **Met, except** the F1 and F2 claims. |
| 5 | `fuzz/run_job.sh` and `fuzz/fuzz-jobs.txt`. **Met, except** that stopping a job (F1) and seeding under a long path (F3) misbehave. |

## Prior findings, resolved or retained at this head

R973-2 (at `4090be7`) listed N1-N7, R1-R2 and suggestions S1, S3, S5 and S6. R973-1's F1-F7 and R1 were already resolved at `4090be7`, and the code they depend on is unchanged or strengthened since.

| ID | State | Check at its cause, at `98e0e61` |
|---|---|---|
| N1 regenerated seeds never reach the corpus | **Resolved** | `fuzz/run_job.sh:67-71` copies when `cmp -s` differs. Probe `probe_reseed.sh`: a changed seed and then the restored seed each reached the corpus copy of the same name (`receipts/reseed.txt`). |
| N2 another job's artifact changes this job's exit | **Resolved** | `-artifact_prefix="$artifacts/$run-"` with `run=SEED-START-PID` (`:95-104`). Classification globs only `$run-KIND-*` (`:107-110`). The trailing `-` keeps `…-123-` from matching `…-1234-`. |
| N3 checkout guard bypassed through a symlink | **Resolved** | `pwd -P` (`:52`) against `realpath -m` (`:54`). Probe `probe_guard.sh` tried five cases (direct, symlinked script, FUZZ_WORK through a symlinked checkout, FUZZ_WORK a symlink into the checkout, FUZZ_WORK equal to the checkout). All exit 2, and nothing was written (`receipts/guard.txt`). |
| N4 the importer self-test misses rules | **Resolved for the five rules named; the claim is retained in a narrower form as F2** | The self-test now compares every seed's name and content, across four magics, tags, routing, repeats, addresses, cut frames, refusals and truncations (`fuzz/import_pcap.py:126-239`). It still checks no stderr report and no exit status, while the docstring claims every rule (F2). |
| N5 the ACMP EtherType is checked against the core's constant | **Resolved** | `fuzz/acmp_fake.c:56` uses `AVTP_ETHERTYPE`, spelled `0x22F0u` at `fuzz/pdu_layout.h:26`. Plant O3 (core `ACMP_ETHERTYPE 0x22F1`) gives "sent ACMPDU has the AVTP EtherType" (`receipts/oracles.txt`). |
| N6 `MAAP_VERSION_LENGTH` dead, version unchecked | **Resolved** | It is composed from `MAAP_VERSION` and `MAAP_CONTROL_DATA_LENGTH` (`fuzz/pdu_layout.h:62-64`), and the whole word is checked (`fuzz/fuzz_maap.c:128-129`). Plant O1 (the core writes maap_version 2) gives "sent MAAPDU has maap_version 1 and control_data_length 16". |
| N7 a timer-window claim for ACMP | **Resolved** | `CHANGELOG.md:5` and the PR body say "the ADP and MAAP fakes", matching `docs/FUZZING.md:12-15`. |
| R1 `fuzz_acmp_adp.c` header | **Resolved** | `fuzz/fuzz_acmp_adp.c:10-15` lists the player's inputs. |
| R2 `FUZZ_ACMP_INDEX_SPAN` comment | **Resolved** | `fuzz/acmp_fake.c:16-17`. |
| S1 hosted fuzz smoke job | **Retained as a suggestion** (owner decision) | The hosted runs at this head are the quality and bare-metal jobs only. |
| S3 stray expiries | **Retained as a suggestion** | The fakes still deliver expiries only for armed timers. |
| S5 report cut frames | **Adopted** | `fuzz/import_pcap.py:97-98`. The report is untested (F2). |
| S6 a distinct status for an interruption | **Adopted, with a defect** | Exit 5 (`fuzz/run_job.sh:111-115`) works only when the signal reaches libFuzzer itself (F1). |

## Findings

### F1 - MINOR - Robustness, Docs, RTL (implementation and readability lens; there is no HDL in this delta) - a queue's SIGTERM gives exit 143, not 5, and can orphan libFuzzer

- **Where:**
  - `fuzz/run_job.sh:102-115`: libFuzzer runs in the foreground, and the script sets no signal trap.
  - `fuzz/run_job.sh:28` and `:111`. Line 111 reads "libFuzzer's -interrupt_exitcode".
  - `docs/FUZZING.md:83`: "5 | libFuzzer was stopped by a signal, such as a queue's SIGTERM".
  - `CHANGELOG.md:5`: "distinct exit statuses for … an interruption".
  - All introduced in `40dd661` and `a886b3c`.
- **Evidence:** probe `scripts/probe_signals.sh` ran `run_job.sh adp` in its own session (`receipts/signals.txt`).

  | How the job was stopped | Job exit | libFuzzer afterwards |
  |---|---|---|
  | SIGTERM to the script's PID | 143 | **still running**, orphaned, until its `-max_total_time` |
  | SIGTERM to the process group | 143 | stopped |
  | SIGINT to the process group (Ctrl-C) | 5 | stopped |
  | SIGTERM to the libFuzzer PID only | 5 | stopped |
  | GNU `timeout 8` | 124 | stopped |

  A non-interactive Bash dies at once on SIGTERM while it waits for a foreground child. Only SIGINT gets Bash's wait-and-see handling, and only libFuzzer's own exit can reach line 112. The author's receipt B ("exit 5") interrupted libFuzzer itself, which is the one path that works.

  Neither `-interrupt_exitcode` nor `-interrupted_exitcode` is a libFuzzer flag. The harness binary warns "unrecognized flag" for both, and `-help=1` lists only `error_exitcode` and `timeout_exitcode`. Status 72 is libFuzzer's fixed interrupt status.
- **Impact:**
  - The status table tells a queue operator that a SIGTERM gives 5 ("restart if wanted"). The queue actually sees 143 or 124, which the table never mentions.
  - A queue that signals only the job PID leaks a full-time libFuzzer process. That process holds a core and up to 2 GB RSS, keeps appending to the shared log, and can write `SEED-START-PID-*` artifacts that no job will ever classify.
  - The comment sends a reader looking for a flag that does not exist.
- **Required outcome:**
  - Make the script forward the stop. For example, start libFuzzer in the background, `trap 'kill -INT "$fuzzer" 2>/dev/null' INT TERM`, and `wait` until it has exited (re-wait after a trapped signal). A SIGTERM to the script or its group then ends libFuzzer and the job exits 5.
  - Alternatively, narrow `docs/FUZZING.md:83`, `fuzz/run_job.sh:28` and the CHANGELOG to the signals that actually give 5. That route must also document 143 and 124 and the orphan, and the orphan is the reason to prefer the fix.
  - Either way, reword `:111` to "# libFuzzer exits 72 when SIGINT or SIGTERM interrupts it."
- **Verification:** rerun `scripts/probe_signals.sh CHECKOUT WORK`. "TERM to script pid" and "TERM to process group" must give rc=5 with no libFuzzer left running. Otherwise the narrowed text must match each row.

### F2 - MINOR - Tests, Docs - the importer self-test is said to check "every rule above", but checks no report and no exit status

- **Where:** `fuzz/import_pcap.py:16-22` (`bbd7c83`). The docstring lists these rules:
  - "A record that runs past the end of its file is reported and skipped".
  - "Exits non-zero, naming the file".
  - "the cut is reported".

  It then says "--self-test … checks every rule above". The self-test calls `import_captures` directly (`:171-180`). It never reads stderr, and it never runs `main()`.
- **Evidence:** probe `scripts/probe_importer.py` plants one defect per copy (`receipts/importer-plants.txt`). All four plants pass the self-test:
  - P1: the cut report is deleted.
  - P2: the truncated-frame report is deleted.
  - P3: the truncated-header report is deleted.
  - P4: a refused file exits 0.

  The self-test also prints the expected warnings unlabelled ("a 265-octet frame is cut…", "…is truncated; skipped", `receipts/smoke.txt`). A human running it sees what look like failures before the pass line.
- **Impact:** the claim invites a reviewer to rely on checks that do not exist. The reports are what tell a user that a capture lost frames. A refusal that exited 0 would let a queue treat an unread capture as imported.
- **Required outcome:** do one of the following.
  - Capture stderr in the cases (for example `contextlib.redirect_stderr`). Assert each report names the file and the offset, or the length for a cut. Add one case that runs `main()` on a refused file and expects exit 1.
  - Or narrow lines 21-22 to "compares the name and content of every seed written; the reports and exit status are not checked".

  Capturing stderr also removes the unlabelled noise.
- **Verification:** `python3 -I scripts/probe_importer.py CHECKOUT WORKDIR` reports CAUGHT for P1-P4, or the narrowed docstring names only what the self-test checks.

### F3 - MINOR - Robustness, RTL (implementation and readability lens) - `make_seeds` silently truncates long seed paths, loses seeds and exits 0

- **Where:** `fuzz/make_seeds.c:32`, `:50` and `:58` (since `80c4aa3`, so older than the delta and not raised by earlier rounds). `snprintf` into `SEED_PATH_MAX` (512) is never checked for truncation.
- **Evidence:** probe `scripts/probe_seed_paths.sh` (`receipts/seed-paths.txt`):

  | Output directory | Exit | Seeds written |
  |---|---|---|
  | short | 0 | 34 |
  | 500 characters | **0** | **13** |

  In the long directory the names are cut to `discov`, `availa`, `lifecy`, `short`, `bind-`, `messa`, `owed-` and `probe`, so later seeds overwrite earlier ones. For example, `discover-all`, `discover-self` and `discover-other` all become `discov`. With an output path of 511 or more characters, `make_dir` would `mkdir` a truncated path outside the intended directory.
- **Impact:** `run_job.sh:80-83` then stamps the seeds as current. Every job under such a `FUZZ_WORK` silently fuzzes from a fraction of the documented seeds, with nothing reported. The likelihood is low, but the failure is silent and the fix is one comparison.
- **Required outcome:** check each `snprintf` return value against the buffer size, and fail with "make_seeds: path too long: …" and exit 1. Alternatively, size the buffer from `PATH_MAX` and still check.
- **Verification:** rerun `scripts/probe_seed_paths.sh BUILD WORK`. The long directory must exit non-zero and name the path, or write all 34 seeds.

### F4 - MINOR - RTL (implementation and readability lens) - a local variable hides the importer's `frames()` function

- **Where:** `fuzz/import_pcap.py:185`, where `check_formats` assigns `frames = […]` (`98e0e61`). This hides the module function `frames()` at `:56`, the reader the whole importer is built on. The same section's `synthetic_capture` names its parameter `frames_in`, which avoids this clash (`:151`).
- **Authority:** owner rule 2026-11-29: code and scripts must be pristine, and naming is a real finding.
- **Impact:** a reader of the self-test meets `frames` meaning a list of synthetic frames, next to code where `frames` is the capture reader. A later edit that calls `frames(...)` inside `check_formats` would fail with a confusing `TypeError`.
- **Required outcome:** rename the local, for example to `synthetic_frames` or `case_frames`.
- **Verification:** `grep -n "^\s*frames\s*=" fuzz/import_pcap.py` finds nothing, and the self-test passes.

### RS1 - RESIDUE - `docs/FUZZING.md:62-64`: two sentences in a row start with "So"

The second "So" no longer follows from the sentence before it. Exact fix: replace lines 63-64 with "So a seed that `make_seeds` regenerated with new content replaces the corpus copy of the same name, and generated and imported seeds reach the corpus in either order. The lock makes concurrent jobs safe."

### RS2 - RESIDUE - comment layout in `fuzz/fuzz_maap.c:15` and `fuzz/import_pcap.py:20`

- `fuzz/fuzz_maap.c:15` (`cbc0b7c`) is 100 characters in a header block wrapped at 78. Exact fix: re-wrap lines 13-20 at 78 columns.
- `fuzz/import_pcap.py:20` (`bbd7c83`) puts "A frame longer than a record's 255 octets is cut, and the cut is reported." after the exit-status sentence, outside the paragraph. Exact fix: move it to follow line 16's "A record that runs past the end of its file is reported and skipped." and re-wrap.

### Suggestions (do not affect the verdict)

- **S1 (retained):** add a hosted smoke job that configures `fuzz/`, builds it, runs `make_seeds` and replays with `-runs=0`. The harnesses read core internals (`a->timer`, `a->last_draw`, `a->sinks`, `m->probe_count`, `m->queue`), so a core refactor can break them unnoticed.
- **S3 (retained):** add an operation that delivers an expiry with no timer armed, to reach the cores' stray-expiry counters.
- **S7:** `import_captures` deduplicates on the whole frame before the 255-octet cut (`fuzz/import_pcap.py:117-122`). Two frames that differ only past octet 255 count as two "distinct control frames written" but produce one seed file. Deduplicate on the cut payload, or count files.
- **S8:** seeds that a later `make_seeds` no longer writes stay in `FUZZ_WORK/seeds` and the corpus forever (`fuzz/run_job.sh:80-84`). A sentence in `docs/FUZZING.md` saying so, or clearing `seeds/HARNESS` of generated names before regenerating, would make a renamed seed's history explicit.

## Lens ledger (reviewer-owned)

| Lens | State | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | CLEAN | <ul><li>Oracle values and clause citations in `fuzz/fuzz_adp.c`, `fuzz/acmp_fake.c`, `fuzz/fuzz_maap.c`, `fuzz/pdu_layout.h` and `fuzz/avtp_control.dict`, checked against `include/adp.h`, `include/acmp.h`, `include/maap.h`, `src/maap.c:88-98` and the cited clauses: ADP/ACMP multicast 91-E0-F0-01-00-00, MAAP multicast 91-E0-F0-00-FF-00, pool size 0xFE00, the probe and announce windows, Milan Table 5.50 timers, the MAAPDU word 0x0810, the ADP length word 0x5038, and ACMP flags.</li><li>Plants O1, O2 and O3 caught (`receipts/oracles.txt`).</li><li>N5 and N6 resolved.</li></ul> | R973-3 | 98e0e61 |
| RTL (implementation and readability; no HDL in this delta) | UNCLEAN (F1 comment, F3, F4) | <ul><li>Every file in `fuzz/`, read in full at the head.</li><li>Delta comments against the comment rule: no lane, round, reviewer or comment-ID labels added.</li><li>Script and module headers present on all 17 files.</li><li>Build with `-Wall -Wextra -Werror`: 0 warnings (`receipts/smoke.txt`).</li></ul> | R973-3 | 98e0e61 |
| Robustness | UNCLEAN (F1, F3) | <ul><li>`fuzz/run_job.sh`: signals, guard, reseed and concurrent four-job run.</li><li>`fuzz/make_seeds.c`: path lengths.</li><li>`fuzz/import_pcap.py`: refusals, truncation and the cut.</li><li>Probes: `receipts/signals.txt`, `guard.txt`, `reseed.txt`, `seed-paths.txt` and `smoke.txt` (4 x 60 s concurrent jobs, about 5.2 M executions, all exit 0, no artifact).</li></ul> | R973-3 | 98e0e61 |
| Tests | UNCLEAN (F2) | <ul><li>The importer self-test and plants P1-P4 (`receipts/importer-plants.txt`).</li><li>Oracle plants O1-O3.</li><li>The author's M01-M16, V1-V4, I1-I6 and importer-extra receipts, read for consistency.</li><li>Seed replay of all four harnesses through the smoke run.</li></ul> | R973-3 | 98e0e61 |
| Docs | UNCLEAN (F1, F2) | <ul><li>`docs/FUZZING.md` in full.</li><li>The `docs/VERIFICATION.md` section, the `README.md` row and `CHANGELOG.md:5`.</li><li>The PR body: its campaign figures match the published totals, 266,772,228 executions at `98042bf` and 178,136,153 at `98e0e61`, every job rc=0.</li><li>The script and module headers.</li></ul> | R973-3 | 98e0e61 |

## Executed evidence (this round)

All of my own receipts are under `receipts/`, and their scripts are under `scripts/`. Host paths are replaced by `CHECKOUT` and `WORK`.

| Receipt | Script | Result |
|---|---|---|
| `smoke.txt` | `probe_smoke.sh` | The fuzz project builds with 0 warnings. The importer self-test passes. Four concurrent 60 s jobs through `fuzz/run_job.sh` all exit 0 with 0 artifacts. |
| `signals.txt` | `probe_signals.sh` | See the F1 table. Neither interrupt flag spelling is recognised. |
| `importer-plants.txt` | `probe_importer.py` | P1-P4 MISSED (F2). |
| `seed-paths.txt` | `probe_seed_paths.sh` | 34 seeds vs 13 seeds with rc 0 (F3). |
| `guard.txt` | `probe_guard.sh` | All five inside-checkout cases exit 2, and nothing is written. |
| `reseed.txt` | `probe_reseed.sh` | Changed and restored seeds both reach the corpus. |
| `oracles.txt` | `probe_oracles.sh` | O1-O3 caught, each by its named invariant (rc 77). |
| `evidence-manifest.txt` | `verify_evidence.py` | The published evidence at milan-fpga `ea94ab5`, `review-evidence/tsnfuzz-r1/MANIFEST.json`: 184 entries, 0 missing, 0 mismatched, 0 unlisted. |
| `clone-state.txt` | (inline) | <ul><li>The head, tree, index modes and blobs, and file bytes equal the exact head, with 0 status entries including ignored files.</li><li>No gitlinks or `.gitmodules`.</li><li>Privacy gate (81 commits) and licence gate pass.</li><li>The hosted quality and bare-metal jobs executed and succeeded (push and pull_request runs).</li></ul> |
| `toolchain.txt` | - | The compiler, CMake and Python versions used. |

Author-published source-head gate receipts (`author-r3/receipts/gates-tsn-c-stack/gates.txt`, at `98e0e61`):

- Passing: the GCC and Clang-sanitizer tests, coverage, static analysis, graphs, bare-metal, licence, privacy and traceability.
- Failing: seven gates that need a specific older compiler version (needles, assertion-templates, dependencies, comments, conditionals, acmp-cache, test-inventory) are rc=1. The author reports the same at the base.

These gates read only `src/`, `include/`, `tests/` and `examples/`, which this PR does not touch (`git diff --stat` from the base). I did not re-run them.

## Real limits

- The published evidence manifest is a hash list with no cryptographic signature. I verified its internal consistency, not its origin beyond the published commit.
- I ran 60-second smoke jobs, not a campaign. The campaign figures are the author's published totals, checked for arithmetic and status only.
- The seven gates that fail on a missing compiler version were not re-run, and no manager source bank exists at this head.
- I did not consult the IEEE and Avnu clause texts. The cited values were checked against the core's own cited constants and the well-known registry values.
- Physical calibration was NOT RUN, and no hardware was used. This review gives no hardware proof.

## Pending manager duties

- Validate the merge candidate on current dev (`c4c59cf`) with the builder and native banks, and link the receipts on the PR.
- Hosted and act acceptance.
- The owner decision on S1, a hosted fuzz smoke job.
- Carry RS1 and RS2 to the residue checklist.
- A second independent positive review, after F1-F4 are resolved.

R973-3 FINISHED
