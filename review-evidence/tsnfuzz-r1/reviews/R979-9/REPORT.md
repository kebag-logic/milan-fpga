[R979] POSITIVE - exact head 9ab6f521212f1418d71011c2a0df8f2c4198ef9f

# Independent review R979-9: tsn-c-stack PR #45 / issue #46

- **Head:** `9ab6f521212f1418d71011c2a0df8f2c4198ef9f`, tree `ccdf8bec90164e8ff60c6d2aa06b046139638fab`, in a detached clone. The clone was verified after all probes (`receipts/clone-integrity.txt`).
- **Source base:** `bf02d81721f3e497fd8583f142d071e0b301a8cf`.
- **Reviewer:** an external independent reviewer in a cleared context. No source edit, commit, push or GitHub write was made.
- **Extent of this round:** I read every file of the diff `bf02d81..9ab6f52` (21 files, +2460 -1) before any prior report. I then judged the delta since the last reviewed head, `e9900c6..9ab6f52` (3 commits, 8 files, +56 -26), and each named prior finding at its cause.

## Verdict

**POSITIVE.** No BLOCKER, MAJOR or MINOR finding is open.

- **R979-8 F1 is resolved at its cause.** No sent-frame or timer-window check reads a protocol value from the core's headers any more. Ten of my mutants each give the core one wrong constant, and each is caught by the check that names the value.
- **R979-8 F2 is resolved.** `play_sink_event` is now `play_indexed_event`.
- **R979-8 RS1 to RS3 are resolved** with the exact texts.
- **The job script's behaviour is unchanged.** Its delta is comment lines only. My contract probe passes 28 of 28 cases.
- **Open items:** four RESIDUE items (wording only, exact fixes given) and the suggestions listed below. None affects the verdict.

RS1 deserves the author's attention first. The delta widened one sentence to cover the message-type checks, and five of my mutant runs show where that sentence says more than those checks do.

## Scope, from the issue's frozen acceptance

Issue #46 has a body and no comments. The body is the acceptance:

> Fuzz every network receive path (ADP, ACMP, MAAP) under AddressSanitizer and UndefinedBehaviorSanitizer, with fake ports that check each sent frame and port call. Keep the harnesses out of the library build, document how to build, run and reproduce, and give one restartable, time-bounded job per harness so idle cores can run them.

| Clause | State at 9ab6f52 | Evidence |
|---|---|---|
| Every network receive path | Met | Four entry points, `adp_rx`, `acmp_rx`, `acmp_adp_rx` and `maap_rx`, each with a harness (`fuzz/CMakeLists.txt:37-40`). |
| Under both sanitizers | Met | `fuzz/CMakeLists.txt:21-23`. The author's plants K04 and K07 give AddressSanitizer reports (`author-r9/receipts/A-plant-probe.txt`, hash-verified). |
| Fake ports check each sent frame and port call | Met | `receipts/p3-summary.txt`: 17 of 22 mutant runs are caught by a named check. The five that escape are the subject of RS1. |
| Harnesses out of the library build | Met | No file under `src/`, `include/`, `tests/`, `examples/`, `scripts/` or `.github/` changes (`receipts/delta-hygiene.txt`). |
| Document build, run, reproduce | Met | I ran the Build commands as written (`receipts/p1-status.txt`). The Run command and the exit table are probed in `receipts/p2-summary.txt`. |
| One restartable, time-bounded job per harness | Met | `fuzz/fuzz-jobs.txt` has four lines. Stops, restart and the time bound are in `receipts/p2-summary.txt`. |

The repository has no `AGENTS.md` and no `docs/README`. The authorities used are `CONTRIBUTING.md`, `docs/CODING_STANDARD.md`, `docs/VERIFICATION.md`, `docs/PORTING.md`, `docs/FUZZING.md`, the PR body, and the owner's pristine and comment rules as the assignment quotes them.

## The delta since the last reviewed head (`e9900c6..9ab6f52`)

**`c86e1ba`, the oracle values.**

- `fuzz/fuzz_adp.c:35-42`, `fuzz/acmp_fake.c:20-31` and `fuzz/fuzz_maap.c:45-51` add harness-spelled values for the subtype, the control_data_length, the frame length and the message types. Each has a clause citation.
- Every new value equals the core's constant on the unplanted tree (`receipts/delta-hygiene.txt`, last section). So the checks behave as before on the shipped core, and the campaign at `7d6b53c` still describes them.
- The only core names left in a `FUZZ_REQUIRE` are bounds and states of the core's own contract: `ADP_DEPARTING_OWED_MAX`, `ACMP_OWED_MAX`, `ACMP_SETTLED_RSV_OK`, `ACMP_UNBOUND`, `MAAP_QUEUE_FRAMES` and `MAAP_INITIAL`.
- `MAAP_SUBTYPE` and `MAAP_VERSION_LENGTH` look like core names, but they are spelled in `fuzz/pdu_layout.h:27,64` (see S25).
- The clause numbers match the cores' own citations where the cores cite them (`include/adp.h:78,83,90`, `include/acmp.h:171,172,186`).
- `fuzz/acmp_frame.h:6-12` now says that the encoder writes the core's values, and why. I checked the reason it gives. With the core's subtype, control_data_length or EtherType wrong, the setup bind of `fuzz_acmp_adp` is still accepted, and the reply fails the fake port's check (`receipts/p3-summary.txt`, the three `acmp_adp` lines).
- `docs/FUZZING.md:18` is widened from "address" to "sent-frame". RS1 is about this sentence.

**`2b2d82b`, the rename.** Two lines of `fuzz/acmp_fake.c`. No behaviour changes.

**`9ab6f52`, the texts.** The `fuzz/run_job.sh` diff has no line that is not a comment. The docstring of `fuzz/import_pcap.py` is rewrapped with no word changed.

The three commits each have a one-line subject and no body. The added lines carry no lane, round, reviewer or comment-ID label, no private path and no non-ASCII octet.

## Prior public findings, resolved or retained at this head

I read these only after my own pass over the diff and after my probes had run.

| Prior finding | State at 9ab6f52 | Evidence |
|---|---|---|
| R979-8 F1 (MINOR): sent-frame checks compare with the core's own constants | **Resolved at its cause** | <ul><li>My mutants `adp-subtype`, `adp-cdl`, `acmp-subtype` and `acmp-cdl` are caught by the named checks (`receipts/p3-summary.txt`).</li><li>The author's receipts agree: K10, K11, K13 and K14 are CAUGHT, K01 to K09 and K12 stay CAUGHT, and the frame-length plants L1 to L3 are CAUGHT (`author-r9/receipts/A-plant-probe.txt`, `B-plant-probe-tree.txt`, hash-verified).</li><li>Unplanted short jobs exit 0: four of mine, and the author's twelve.</li><li>The encoder's header no longer says "spec-layout".</li></ul> |
| R979-8 F2 (MINOR): `play_sink_event` also plays source events | **Resolved** | `grep -rn play_sink_event fuzz/ docs/` finds nothing. The build has no warning. |
| R979-8 RS1: the two lists of exit-3 causes | **Resolved** | `docs/FUZZING.md:82` and `fuzz/run_job.sh:29` hold the exact fix. My probe gives 3 for both new causes. |
| R979-8 RS2: `ASAN_OPTIONS` is an unnamed input | **Resolved** | `fuzz/run_job.sh:10-11` and `docs/FUZZING.md:68` hold the exact fix. |
| R979-8 RS3: one ragged docstring line | **Resolved** | `fuzz/import_pcap.py:17-22`. |
| R973-8 RS1: C6's lead names only child-process signals | **Retained as RS2** | `docs/FUZZING.md:101` is unchanged. |
| R973-8 RS2: exit-3 lists | **Resolved** | The same lines as R979-8 RS1, with equivalent wording. |
| R973-8 RS3: "record" in two senses, and the wrap | **Wrap resolved; the wording is retained as RS3** | `fuzz/import_pcap.py:17`. |
| R973-7 F1 and all findings of R973-1 to R973-6 | **Resolved**, as both round-8 reports record | The delta changes no executable line of `fuzz/run_job.sh`, `fuzz/import_pcap.py` or `fuzz/make_seeds.c`. My contract probe and the importer's self-test still pass. |
| S1: hosted smoke job for `fuzz/` | **Retained as a suggestion** | Four hosted check runs at this head, none building `fuzz/` (`receipts/hosted-check-runs.txt`). |
| S3, S14 | **Retained as suggestions** | Unchanged. |
| S15: the author's evidence script is not self-contained | **Retained as a suggestion** | `author-r9/receipts/evidence.sh` calls `plant_probe_tree.py`, which the published tree does not hold. |
| R979-8 S16 to S23; R973-8 S16 and S17 | **Retained as suggestions** | The lines they name are unchanged. |

## Findings

No BLOCKER, MAJOR or MINOR finding.

### RS1 - RESIDUE - Docs, Tests - one sentence says more than the message-type and window checks do

- **Where:**
  - `docs/FUZZING.md:18`: "... so a wrong core constant cannot pass its own check."
  - The same clause in `fuzz/fuzz_adp.c:31-32`, `fuzz/acmp_fake.c:20-21` and `fuzz/fuzz_maap.c:34-35`.
- **Evidence** (`receipts/p3-summary.txt`, `scripts/p3_oracle_mutations.sh`). Each mutant changes core constants in a copy of the head, replays the seeds, then fuzzes for 45 s.

  | Mutant | Harness | Result |
  |---|---|---|
  | `ADP_MSG_ENTITY_AVAILABLE` and `ADP_MSG_ENTITY_DEPARTING` swapped | adp | **ESCAPED** |
  | `ACMP_MSG_PROBE_TX_COMMAND` 0 to 15 | acmp_adp | **ESCAPED**; the probe passes as "a response" |
  | `ACMP_MSG_PROBE_TX_COMMAND` 0 to 15 | acmp | CAUGHT, by "sent probe names this listener" on a talker reply |
  | `ACMP_MSG_BIND_RX_RESPONSE` 7 to 15 | acmp, acmp_adp | **ESCAPED** twice |
  | `MAAP_MSG_PROBE` and `MAAP_MSG_ANNOUNCE` swapped | maap | **ESCAPED** |
  | Controls: a message type outside the set (ADP 3, ADP 4, ACMP 14), DEFEND and ANNOUNCE swapped, seven single-value constants and one probe-window base | all | CAUGHT, 16 of 16 runs |

- **Cause:** the checks at `fuzz/fuzz_adp.c:78-79`, `fuzz/acmp_fake.c:80` and `fuzz/fuzz_maap.c:133-134` test membership of a set, so a wrong value inside the set passes. The window checks have the same form. The escapes follow from that form, not from the run time.
- **Authority:** the owner's pristine rule asks for full and exact documentation. `docs/CODING_STANDARD.md:60` asks only that oracle values be spelled independently, and they are.
- **Why RESIDUE and not MINOR:**
  - The checks are independent of the core's constants, which is what `docs/CODING_STANDARD.md:60` and R979-8 F1 required. No check, code line, measurement or verdict has to change.
  - Only the stated consequence is too wide. R979-8 read the same sentence as accurate for the window checks, which have the same limit, so this round treats it consistently.
  - The host tests check the message-type constants themselves.
- **Impact:** a reader may take a clean campaign as proof of the message-type constants. It proves only that every sent type is in its set.
- **Required outcome (exact fix):**
  - `docs/FUZZING.md:18`, three sentences in place of one:
    "The sent-frame and timer-window checks spell their protocol values in the harness rather than reading them from the core's headers.
    So a wrong core constant fails every check that compares a field with one value, such as an address, a subtype or a length.
    A message-type or window check refuses only a value outside its set or window."
  - In the three source comments, replace "so that a wrong constant in the core cannot also pass its own check." by "so that no check compares a core constant with itself."
- **Verification:** text only. `scripts/p3_oracle_mutations.sh` must keep its 17 CAUGHT lines.

### RS2 - RESIDUE - Docs - C6's lead names only child-process signals (R973-8 RS1, retained)

- **Where:** `docs/FUZZING.md:101`: "C6, not covered: a signal sent only to a child process of the job is not specified."
- **Evidence and impact:** the lines under it also list SIGKILL, a stop before the handler, a host failure and the exits with no writable standard error. C6 is the list of everything outside C1 to C5, and a reader has to infer that.
- **Required outcome (exact fix):** "C6, outside C1 to C5: a signal sent only to a child process of the job is not specified."
- **Verification:** text only.

### RS3 - RESIDUE - Docs - the importer's docstring uses "record" in two senses (R973-8 RS3, retained in part)

- **Where:** `fuzz/import_pcap.py:17`.
- **Evidence and impact:** lines 13 and 18 use "record" for a harness record of 255 octets. Line 17 means a pcap record. A reader meets both senses within six lines.
- **Required outcome (exact fix):** "A pcap record that runs past the end of its file is reported, naming the file and the octet offset, and skipped." Rewrap lines 17 to 22 at the docstring's width.
- **Verification:** text only. The self-test checks the messages, not the docstring.

### RS4 - RESIDUE - Docs - one clause of the job script's header attaches to the wrong noun

- **Where:** `fuzz/run_job.sh:14-16`: "adds every seed of FUZZ_WORK/seeds/HARNESS, generated or imported, to the shared corpus FUZZ_WORK/corpus/HARNESS that it lacks."
- **Evidence and impact:** "that it lacks" follows the corpus but describes the seeds, so the sentence needs a second reading. The text is older than this delta. `docs/FUZZING.md:62` says the same thing clearly.
- **Required outcome (exact fix):** "adds to the shared corpus FUZZ_WORK/corpus/HARNESS every seed of FUZZ_WORK/seeds/HARNESS, generated or imported, that the corpus lacks."
- **Verification:** text only.

### Suggestions (do not affect the verdict)

New in this round:

- **S24:** if the owner wants the campaign to pin the message types too, three checks could use state that the fakes already read. I did not try them.
  - MAAP: a request sent while `probe_count` is not zero is a PROBE, and an ANNOUNCE otherwise.
  - ACMP: a frame that is not PROBE_TX_COMMAND is one of the seven response types of Table 8-2.
  - ADP: a frame sent while a departure is owed is ENTITY_DEPARTING, and ENTITY_AVAILABLE otherwise (`src/adp.c:167-183`).
  - RS1's text fix is enough without them.
- **S25:** give the harness-spelled values one home and one prefix.
  - `MAAP_SUBTYPE`, `MAAP_VERSION_LENGTH` and `AVTP_ETHERTYPE` live in `fuzz/pdu_layout.h` without the `ORACLE_` prefix. The ADP and ACMP subtypes and lengths live in their harness files with it.
  - In `fuzz/fuzz_maap.c`, `MAAP_SUBTYPE` (`:132`, the harness's) stands beside `MAAP_QUEUE_FRAMES` (`:248`, the core's). I had to open two headers to tell them apart.
  - `restart()` at `fuzz/fuzz_maap.c:215` builds its preference from the core's `MAAP_POOL_BASE`, while `ORACLE_POOL_BASE` is defined at `:37`. It is an input and not a check, so nothing is missed.
- **S26:** `FUZZ_ACMP_OTHER_CONTROLLER` (`fuzz/acmp_fake.c:19`) now stands between two commented blocks with no comment of its own. One line would give the why: the lock belongs to a controller other than the seeds' controller, so a locked entity refuses the seeds' commands.
- **S27:** `docs/FUZZING.md:68` says the defaults apply "unless the caller has set `ASAN_OPTIONS`". The script uses `${ASAN_OPTIONS:-...}` (`fuzz/run_job.sh:154`), so an empty value also gets the defaults. "has set a non-empty `ASAN_OPTIONS`" would be exact.
- **S28:** the PR body's last line could name the round-9 smoke runs, for example "twelve 30 s jobs, all 0", because `c86e1ba` changes harness code.

Retained from earlier rounds, with their texts unchanged:

- **S1:** a hosted smoke job that builds `fuzz/`, runs `make_seeds` and replays the seeds with `-runs=0`.
- **S3:** an operation that delivers an expiry with no timer armed.
- **S14:** drop the "25-word limit" from the `1cb1ca4` subject on a squash merge. The repository defines no such limit.
- **S15:** publish or inline the helpers that the author's evidence script calls. At round 9 the missing one is `plant_probe_tree.py`.
- **R979-8 S16 to S23:** the peer MAC equal to the entity's MAC on interface 1; three importer self-test survivors; C6 and other signals; a `set -e` status other than 1; two hardenings of the stop path; an ADP setup check; the why of `seed_send`; "1 distinct control records".
- **R973-8 S16 and S17:** keep 2 and 5 when the diagnostic cannot be written; the cut report's dependence on frame order.

## Lens ledger (reviewer-owned)

| Lens | State | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | CLEAN | <ul><li>All 25 `ORACLE_` values and the `fuzz/pdu_layout.h` values, each against the core's constant and the core's own clause citation.</li><li>The sent-frame and timer checks of the three fakes, read in full.</li><li>`fuzz/acmp_frame.h:6-12` against `fuzz/acmp_frame.c:17-24`.</li><li>The `docs/FUZZING.md` table rows against the checks.</li><li>16 core mutants. The seven single-value constants and the three out-of-set types are caught by the check that names them.</li></ul> | R979-9 | 9ab6f52 |
| RTL (implementation and readability; no HDL is tracked) | CLEAN | <ul><li>Every file under `fuzz/`, read in full.</li><li>The documented build has 0 warnings under `-Wall -Wextra -Werror` (`receipts/p1-build.log`).</li><li>Every `fuzz/` file has an SPDX line and a prose header. Both scripts state their usage, inputs, outputs and exit statuses.</li><li>No dead code, and no lane, round, reviewer or comment-ID label in the added lines.</li><li>Modes: the two scripts are 100755, the rest 100644.</li><li>34 commits, each with a one-line message.</li></ul> | R979-9 | 9ab6f52 |
| Robustness | CLEAN | <ul><li>The `fuzz/run_job.sh` delta is comments only, so the R979-8 verdict carries.</li><li>Spot-check, 28 of 28: seven usage cases (2); a usage error with no standard error (3); two setup failures (3); four concurrent first jobs (0); SIGTERM while fuzzing and during a fresh build (5, no process left, restart 0); `timeout` (124); a planted finding (1, with a run-named input); a clean run beside another job's finding (0).</li><li>No job wrote into the checkout.</li></ul> | R979-9 (delta and spot-check); R979-8 (full) | 9ab6f52 |
| Tests | CLEAN (RS1 is residue) | <ul><li>Seeds: 34 written, and every one replayed with status 0 by its harness.</li><li>The importer's self-test passes.</li><li>`receipts/p3-summary.txt`: 22 mutant runs, 17 caught, 5 escaped (RS1).</li><li>The author's round-9 receipts, hash-verified: K01 to K14, M1 to M4 and L1 to L3 are caught; U1 to U4 survive; twelve 30 s jobs exit 0.</li><li>Hosted `quality` and `bare-metal` executed and succeeded at the exact head, on the push and the pull-request events.</li><li>The last campaign is at `7d6b53c`, and the PR body says so.</li></ul> | R979-9 | 9ab6f52 |
| Docs | CLEAN (RS1 to RS4 are residue) | <ul><li>`docs/FUZZING.md`, read in full; the delta's three changed lines against the code.</li><li>The Build commands, run as written.</li><li>83 local links in the four touched documents, none broken (`receipts/doc-links.txt`).</li><li>`CHANGELOG.md:5`, `README.md:55`, `docs/VERIFICATION.md:113-116`, the PR body, both script headers and `fuzz/fuzz-jobs.txt`.</li><li>The privacy and licence gates pass (`receipts/gate-status.txt`).</li></ul> | R979-9 | 9ab6f52 |

## Executed evidence (this round)

Every receipt and script below is listed in `MANIFEST.sha256`. Host paths are redacted to `CHECKOUT` and `PACKET`. Each script takes its paths as arguments. All builds and mutant trees were under the packet's scratch directory. Mutants were made only in exported copies of the head.

- `receipts/toolchain.txt`: clang 23.1.5, CMake 4.5.1, Bash 5.3.20, and the Python, flock and timeout versions.
- `receipts/p1-status.txt`, `p1-*.log`, `p1-seed-hashes.txt` (`scripts/p1_build_replay.sh`): configure, build, `make_seeds`, four seed replays and the importer's self-test, all rc 0.
- `receipts/p2-summary.txt`, `p2-*.log` (`scripts/p2_job_contract.sh`): 28 of 28. My first run of this probe had one malformed case: it passed valid arguments where a usage error was meant. I corrected the probe and ran it again in full. The receipts are from the second run.
- `receipts/p3-summary.txt`, `p3-*.log` (`scripts/p3_oracle_mutations.sh`): 16 mutants, 22 runs.
- `receipts/delta-hygiene.txt`: commit shape, the delta's scope, modes, labels, non-ASCII octets, the rename, and the oracle values beside the core's.
- `receipts/doc-links.txt` (`scripts/doc_links.py`).
- `receipts/gate-check_license.log`, `gate-check_privacy.log`, `gate-status.txt`: both rc 0. The privacy gate scanned 102 commits and 118 files.
- `receipts/hosted-check-runs.txt`: four check runs at the exact head, all executed, all success, with the steps of one run.
- `receipts/ev-author-r9-manifest-check.txt`, `ev-commit.txt`: the eight `author-r9/` files match their published SHA-256 in `review-evidence/tsnfuzz-r1/MANIFEST.json` at milan-fpga `21300ab1`. The manifest lists all 476 files of the tree.
- `receipts/clone-integrity.txt`: the clone at the head after all probes.
  - The index tree equals the head tree.
  - The status is empty, ignored files included.
  - All 118 tracked blobs match their index entries and modes.
  - The head has no gitlink and no `.gitmodules`, so no submodule gitlink is required.

## Real limits

- **Owner rule text:** the pristine rule's file lies in a directory this review may not read. I applied the rule as the assignment quotes it.
- **Evidence signing:** the hosting service reports the evidence commit as unsigned. Only content hashes were verified.
- **Manager evidence comments:** the issue has no comment, and the PR's comments are review notices and review reports only. I found no separate manager evidence comment to check.
- **Campaign:** I ran no campaign. My runs are 15 s jobs and 45 s mutant runs. The campaigns are the author's, the last at `7d6b53c`.
- **Mutants:** each ran once, with seed 1. A CAUGHT result is conclusive. The five escapes are also argued from the form of the checks.
- **Earlier rounds:** I read the two round-8 reports in full. For R973-1 to R973-7 I relied on their tables and on the delta leaving the named code unchanged.
- **Standards text:** clause numbers were checked against the repository's own citations, not against the standards. `IEEE 1722-2016 B.2` for the MAAP message types is cited only by the new files.
- **Library gates:** I ran only the licence and privacy gates. No commit of the PR touches the library, its tests or its scripts. The hosted `quality` job ran the full bank at the exact head.
- **Compiler:** my builds used clang 23. No hosted job builds `fuzz/` (S1).
- **C6:** its SIGKILL and host-failure sentences were read, not probed.
- **Simulator:** the scoped simulator was not used and its identity was not checked, because the repository has no HDL.
- **Manager source bank:** none ran at this exact head, and none is claimed or inferred.
- **Hardware:** physical calibration was NOT RUN, and field skips are not hardware proof.

## Pending manager duties

- Build and validate the current-dev merge candidate at the merge turn (builder and native banks; source base `bf02d81`, live dev `c4c59cfd`), and link its receipts on the PR.
- Own hosted and act acceptance.
- Carry RS1 to RS4 to the residue checklist.
- Decide the suggestions, with S1, S15 and S24 first.
- Merging needs two independent positive reviews at this head. The other positive on record is at `e9900c6`.

R979-9 FINISHED
