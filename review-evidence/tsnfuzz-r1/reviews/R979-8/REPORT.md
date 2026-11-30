[R979] NEGATIVE - exact head e9900c6627ff99066c243fbc3fd6c3d9b976f1e9

# Independent review R979-8: tsn-c-stack PR #45 / issue #46

- **Head:** `e9900c6627ff99066c243fbc3fd6c3d9b976f1e9`, tree `a9358b667f96c3b38d9d55e6f469ca7acb404e53`, in a detached clone. The clone was verified after all probes (`receipts/clone-integrity.txt`).
- **Source base:** `bf02d81721f3e497fd8583f142d071e0b301a8cf`.
- **Reviewer:** an external independent reviewer in a cleared context. No source edit, commit, push or GitHub write was made.
- **Extent of this round:** no earlier R979 round published a verdict on this PR, so I had no lens verdict of my own to carry. I read the whole diff `bf02d81..e9900c6` (21 files, +2430 -1) and judged every lens on it. The delta since the last publicly reviewed head, `1cb1ca4..e9900c6`, is 2 commits on 3 files; it is judged separately below.

## Verdict

**NEGATIVE.** Two MINOR findings are open.

- **F1:** the ADP and ACMP sent-frame checks compare the subtype and the control_data_length with the core's own constants, and all three harnesses do so for the frame length. Four planted wrong core constants pass their 60 s runs. This is the cause of the earlier finding R973-2 N5, which was closed only for the EtherType.
- **F2:** `play_sink_event` in `fuzz/acmp_fake.c` also plays the two source events.

Everything else I tested holds. The delta's exit-status guard works and closes R973-7 F1. My two job-script probes passed 40 of 40 checks, 22 of them on stops and restarts. Ten planted core defects were caught by the documented checks. Three RESIDUE items and twelve suggestions are listed, so the author can take everything in one pass.

## Scope, from the issue's frozen acceptance

Issue #46 has a body and no comments. The body is the acceptance:

> Fuzz every network receive path (ADP, ACMP, MAAP) under AddressSanitizer and UndefinedBehaviorSanitizer, with fake ports that check each sent frame and port call. Keep the harnesses out of the library build, document how to build, run and reproduce, and give one restartable, time-bounded job per harness so idle cores can run them.

I split it into six clauses and checked each at this head.

| Clause | State | Evidence |
|---|---|---|
| Every network receive path | Met | The public headers declare four receive entry points: `adp_rx`, `acmp_rx`, `acmp_adp_rx`, `maap_rx`. Each has a harness. |
| Under both sanitizers | Met | `fuzz/CMakeLists.txt:21-23`. Plants K04 and K07 give AddressSanitizer heap-buffer-overflow reports. |
| Fake ports check each sent frame and port call | Met, with F1 | Plants K01 to K03, K05, K06, K08, K09 and K12 are caught by the named checks. F1 covers the fields that are checked against the core's own constants. |
| Harnesses out of the library build | Met | No file outside `fuzz/`, `docs/`, `README.md` and `CHANGELOG.md` changes. The root `CMakeLists.txt` and the workflow do not name `fuzz/`. |
| Document build, run, reproduce | Met | I ran the Build commands, the Run command and both Reproduce commands as written (`receipts/build-documented.log`, `receipts/reproduce-doc-commands.txt`). |
| One restartable, time-bounded job per harness | Met | `fuzz/fuzz-jobs.txt` has four lines. Restart, time bound and stops are in `receipts/runjob-probe-1.txt` and `receipts/runjob-probe-2-setup-stops.txt`. |

The repository has no `AGENTS.md` and no `docs/README`. The authorities used are `CONTRIBUTING.md`, `docs/CODING_STANDARD.md`, `docs/VERIFICATION.md`, `docs/PORTING.md` (frames and buffers, ACMP owed bound), `docs/FUZZING.md`, the PR body, the owner's pristine rule of 2026-11-29 and the owner's comment rule.

## The delta since the last reviewed head (`1cb1ca4..e9900c6`)

The delta adds an EXIT trap at `fuzz/run_job.sh:33-36`, lifts it for the one finding exit at `:162-163`, and changes three sentences of prose.

- **The guard is correct.** A failure under `set -e` with status 1 now exits 3. My probe with a file where the log directory belongs gives 3 (`receipts/runjob-probe-1.txt`, last case). The author's cases E1 to E7 give 3, and the stand-in finding cases still give 1 (`author-r8/receipts/evidence-tsn.txt`, hash-verified).
- **A finding still exits 1.** Plant J1 gives status 1 with a run-named `crash-` input. A planted leak gives status 1 with a `leak-` input.
- **Signals are not disturbed.** An untrapped SIGTERM, SIGINT or SIGHUP still ends bash by that signal, even when the trap saw status 1 and ran its `exit 3`. I tested this on a stand-in with the same trap line (`receipts/exit-trap-and-repeat-stop-probe.txt`, part A).
- **The guard has a why-comment** and no dead code. It prints nothing, so it cannot fail into 1 itself.
- **The three prose changes** are the exact fixes of R973-7 RS1 and RS2, plus the C6 sentence on an unwritable standard error. My usage probe with standard error closed gives 3, as C6 now says.

## Prior public findings, resolved or retained at this head

I read these only after my own pass over the diff and after my probes had run.

| Prior finding | State at e9900c6 | Evidence |
|---|---|---|
| R973-7 F1: failures outside libFuzzer exit 1 | **Resolved at its cause** | The EXIT trap. My failure probe gives 3. The author's E1 to E7 give 3. |
| R973-7 RS1: "no input" in C3 and row 5 | **Resolved** | `docs/FUZZING.md:83` and `:95` hold the exact fix. |
| R973-7 RS2: docstring read as if every frame is cut | **Resolved** | `fuzz/import_pcap.py:13-14` holds the exact fix. RS3 below notes the wrap. |
| R973-6 F1, F2, RS1 to RS4 | **Resolved** | R973-7's table, and my reading of `docs/FUZZING.md:85-110`. My `timeout` probe gives 124, with the stop on standard error. |
| R973-5 F1 to F4, RS1, RS2 | **Resolved** | Stops as in the Robustness row below. `frame` has one meaning in `import_captures`. The PR body lists every campaign. |
| R973-4 N1, N2, RS1, RS2 | **Resolved** | Three SIGTERMs back to back give 5 with no process left. A stop during setup gives 5 with no process left. |
| R973-3 F1 to F4, RS1, RS2 | **Resolved** | Stops as above. Importer mutants I09, I17 and I18 are killed, so reports and exit status are checked. `seed_path` refuses a long path (`fuzz/make_seeds.c:51-60`, read; verified by R973-5). |
| R973-2 N1 to N4, N6, N7 | **Resolved** | `receipts/seed-refresh-probe.txt`; a stop beside another job's `crash-` input gives 5; the three in-checkout and symlink cases give 2; `MAAP_VERSION_LENGTH` is used at `fuzz/fuzz_maap.c:128`. |
| R973-2 N5: the ACMP EtherType is checked against the core's constant | **Named instance resolved; the cause is retained as F1** | Plant K09 is caught. Plants K10, K11, K13 and K14 show the same cause on other fields. |
| R973-1 F1 to F7 | **Resolved** | Plants K01 to K03, K05 and K08; `docs/FUZZING.md:14`; `CHANGELOG.md:5`. F2 below is a new instance under the readability rule of R973-1 F6. |
| S1: hosted smoke job for `fuzz/` | **Retained as a suggestion** (recorded earlier as an owner decision) | Four hosted check runs at this head, none touching `fuzz/` (`receipts/hosted-check-runs.txt`). |
| S3: stray expiries | **Retained as a suggestion** | Unchanged. |
| S14: a commit subject cites a 25-word limit | **Retained as a suggestion** | Subject of `1cb1ca4`. The repository defines no such limit. |
| S15: the evidence script is not self-contained | **Retained as a suggestion** | `author-r8/receipts/evidence.sh` calls helpers behind two variables that the packet does not publish. |

## Findings

### F1 - MINOR - Conformance, Tests, RTL (implementation and readability; there is no HDL) - sent-frame checks compare with the core's own constants

- **Where:**
  - `fuzz/fuzz_adp.c:69`: `pdu[PDU_SUBTYPE] == ADP_SUBTYPE`.
  - `fuzz/fuzz_adp.c:72-73`: `== ADP_CONTROL_DATA_LENGTH`, with the message "sent ADPDU has length 56".
  - `fuzz/fuzz_adp.c:81`: `len == ADP_FRAME_BYTES`, with the message "ADP sends 82-octet frames".
  - `fuzz/acmp_fake.c:68`: `pdu[PDU_SUBTYPE] == ACMP_SUBTYPE`.
  - `fuzz/acmp_fake.c:69-70`: `== ACMP_CONTROL_DATA_LENGTH`, with the message "sent ACMPDU has length 44".
  - `fuzz/acmp_fake.c:81`: `len == ACMP_FRAME_BYTES`, with the message "ACMP sends 70-octet frames".
  - `fuzz/fuzz_maap.c:141`: `len == MAAP_FRAME_BYTES`, with the message "MAAP sends 60-octet frames".
  - `fuzz/acmp_frame.c:17-24`: the encoder that its header calls "spec-layout" takes the multicast address, EtherType, subtype and length from `acmp.h`.
- **Authority:**
  - `docs/CODING_STANDARD.md:60`: "Spell protocol oracle values independently when checking constants."
  - The delta's own rule at `fuzz/fuzz_adp.c:31-32`, `fuzz/acmp_fake.c:20-21` and `fuzz/fuzz_maap.c:34-35`: values are spelled in the harness "so that a wrong constant in the core cannot also pass its own check".
  - R973-2 N5 (MINOR) applied that rule to the ACMP EtherType. Its stated impact was that "the three harnesses check the same field in two different ways". That is still true here: the MAAP subtype and length are harness values (`fuzz/pdu_layout.h:27`, `:64`), and the ADP and ACMP ones are the core's.
  - The issue's acceptance: fake ports "check each sent frame".
- **Evidence** (`receipts/plant-probe.txt`, `scripts/plant_probe.py`; each plant changes one core constant, then libFuzzer runs 60 s on the generated seeds):

  | Plant | Core change | Result |
  |---|---|---|
  | K10 | `ADP_CONTROL_DATA_LENGTH` 56 to 57 | **SURVIVED**; the check named "sent ADPDU has length 56" passes |
  | K14 | `ADP_SUBTYPE` 0xFA to 0xFB | **SURVIVED** |
  | K11 | `ACMP_SUBTYPE` 0xFC to 0xFD | **SURVIVED** |
  | K13 | `ACMP_CONTROL_DATA_LENGTH` 44 to 45 | **SURVIVED**; the check named "sent ACMPDU has length 44" passes |
  | K12 (control) | MAAP subtype octet 0xFE to 0xFD | CAUGHT: "sent MAAPDU has the MAAP subtype" |
  | K09 (control) | `ACMP_ETHERTYPE` 0x22F0 to 0x22F1 | CAUGHT: "sent ACMPDU has the AVTP EtherType" |

  The survivors survive by construction, not for want of time: the check and the sent frame read the same macro. The frame-length checks follow the same pattern. I did not plant them, because that constant also sizes the core's buffers.
- **Impact:**
  - A wrong subtype or length constant in the ADP or ACMP core passes the fuzz check that names that value.
  - Four failure messages spell a number that the code does not compare, so a reader trusts a check that is not made.
  - `docs/FUZZING.md:18` is accurate, because it limits its claim to the address and timer-window checks. The limit itself is the defect: the same PDU field is an independent oracle in one harness and a self-check in the other two.
  - The host tests check these constants separately, so the product risk is low. The finding is about the harness oracle that this PR adds.
- **Required outcome:**
  - Spell the ADP and ACMP subtypes (IEEE 1722-2016 Table 6), the two control_data_length values (IEEE 1722.1-2021 Figures 6-1 and 8-1) and the three frame lengths in `fuzz/pdu_layout.h`, as `MAAP_SUBTYPE` and `MAAP_VERSION_LENGTH` already are. Compare with those at the seven check lines above.
  - Then widen `docs/FUZZING.md:18` to name these checks.
  - `fuzz/acmp_frame.c` may keep the core's constants, so that seeds stay accepted by a planted core. If it does, its header must say so instead of "spec-layout".
  - If the author keeps any of the seven as a deliberate self-check, its message must not spell a literal, and `docs/FUZZING.md:18` must name it as a consistency check.
- **Verification:**
  - `scripts/plant_probe.py CHECKOUT SCRATCH 60 K10 K11 K13 K14` must report CAUGHT four times, each with its named message.
  - The same script with no selection must keep K01 to K09 and K12 CAUGHT.
  - On the unplanted tree, one short job per harness must exit 0.

### F2 - MINOR - RTL (implementation and readability) - `play_sink_event` also plays the source events

- **Where:** `fuzz/acmp_fake.c:222-239`, called at `:260`.
- **Evidence:**
  - Its last two branches call `acmp_listener_registered` and `acmp_declaring`. Both take a source index (`include/acmp.h:487-488`).
  - The constant it draws its index from says so itself: "Sink and source events draw their index from 0 to 7" (`fuzz/acmp_fake.c:16-18`).
  - The local is named `index`, which is right; only the function name is wrong.
- **Authority:** the owner's pristine rule of 2026-11-29 asks for clear names and no cognitive load, and has reviewers grade naming as a real finding. R973-1 F6, R973-3 F4 and R973-5 F4 applied it to names in this PR as MINOR.
- **Impact:** a reader of `acmp_fake_play` sees `else { play_sink_event(...) }` and concludes that the six remaining operations are sink events. Two of them drive the talker side, on a different index space.
- **Required outcome:** rename it, for example `play_indexed_event`, at both lines. No behaviour changes.
- **Verification:** `grep -n play_sink_event fuzz/` finds nothing; the build is warning-free; one short `acmp` job and one short `acmp_adp` job exit 0.

### RS1 - RESIDUE - Docs - the two lists of exit-3 causes lag the delta's guard

- **Where:** `docs/FUZZING.md:81` and `fuzz/run_job.sh:27`.
- **Problem:** since `11cd2d9`, status 3 also covers a work directory or a job log that cannot be written. C2 says "3 for anything else", so the rule is stated; only these two lists are short.
- **Exact fix:**
  - `docs/FUZZING.md:81`: "A setup failure: the work directory or the job log cannot be written, the build or seeding failed, or libFuzzer stopped without writing an input."
  - `fuzz/run_job.sh:27`: `#   3  setup failure (work directory, log, build, seeds, or libFuzzer stopped with no artifact)`.

### RS2 - RESIDUE - Docs - `ASAN_OPTIONS` is an input that neither the header nor the guide names

- **Where:** `fuzz/run_job.sh:150-152`; the header at `:6-21`; `docs/FUZZING.md`, Run.
- **Evidence** (`receipts/env-and-signal-probe.txt`, part A, a planted leak):
  - With no `ASAN_OPTIONS`, the job exits 1 with a `leak-` input.
  - With the caller's `ASAN_OPTIONS=detect_leaks=0`, it exits 0 with none.
  - With the caller's `abort_on_error=1`, it still exits 1, but the quarantine cap of `:150` is gone.
- **Problem:** a caller's value replaces the script's defaults whole. The pristine rule asks a script header to state its inputs. The code is as intended, so this is prose only.
- **Exact fix:**
  - After `fuzz/run_job.sh:9`, two comment lines: `# ASAN_OPTIONS, when the caller sets it, replaces this script's defaults` and `# (quarantine_size_mb=64:detect_leaks=1) whole.`
  - In `docs/FUZZING.md`, after line 67: "The job sets `ASAN_OPTIONS=quarantine_size_mb=64:detect_leaks=1` unless the caller has set `ASAN_OPTIONS`; a caller's value replaces both."

### RS3 - RESIDUE - Docs - one ragged line in the importer's docstring

- **Where:** `fuzz/import_pcap.py:20`: "repeats are found after the cut. The PDU bodies keep" ends at 51 columns inside a paragraph wrapped at 78.
- **Exact fix:** re-wrap lines 17 to 23 at the docstring's width. No word changes.

### Suggestions (do not affect the verdict)

- **S1 (retained):** add a hosted smoke job that configures and builds `fuzz/`, runs `make_seeds` and replays the seeds with `-runs=0`. The harnesses read core internals, so a core change can break them unnoticed.
- **S3 (retained):** add an operation that delivers an expiry with no timer armed.
- **S14 (retained):** if the PR is squash-merged, the merge subject can omit the 25-word limit that `1cb1ca4` cites.
- **S15 (retained):** publish or inline the helpers that `author-r8/receipts/evidence.sh` calls, so its receipt can be rerun from the packet.
- **S16:** `FUZZ_PEER_MAC` (`fuzz/fuzz_ops.h:23`) equals `FUZZ_ACMP_MAC(1)` (`:46`), the entity's own MAC on interface 1.
  - On that interface, the check "sent ACMPDU comes from its interface's MAC" cannot tell the entity's address from an echoed peer address.
  - Interface 0 still can, and the fuzzer mutates source addresses, so I found no missed defect.
  - A peer address outside the entity's range removes the overlap. `fuzz/import_pcap.py:50`, `:142` and `fuzz/avtp_control.dict:34` would follow it.
- **S17:** the importer's self-test kills 18 of my 22 applied mutants (`receipts/importer-mutants.txt`).
  - Three survivors are outside what `docs/FUZZING.md:50-51` claims: a runt frame accepted (I16), and the command's success message and success status (I21, I22).
  - The fourth, I23, is an equivalent mutant.
  - One runt case and one `main` success case would close the three.
- **S18:** C6 could name the other signals. A SIGHUP to the script ends it with 129, and libFuzzer runs on to its time limit (`receipts/env-and-signal-probe.txt`, part B). Suggested sentence: "Any other signal that ends the script, such as SIGHUP, acts as SIGKILL does."
- **S19:** C2 says "3 for anything else". A `set -e` failure whose status is not 1 keeps its status: with `date` missing from `PATH`, the job exits 127 (part C of the same receipt). The prerequisites list coreutils, so this is a host fault, and 127 collides with no documented status.
- **S20:** two small hardenings of the stop path.
  - `stopped_exit` could also append its message to the job log once the log exists. C7's "the job log records a stop" then no longer rests on libFuzzer's own line.
  - `target` could be cleared after the setup step has been waited for, so that a stop between the two steps signals nothing.
- **S21:** the ADP harness does not check its own setup, as `fuzz/fuzz_acmp_adp.c:32-40` does. One `FUZZ_REQUIRE` that the first ENTITY_AVAILABLE left the entity in the state its header names would do it.
- **S22:** `seed_send` (`fuzz/make_seeds.c:359-366`) returns false with no comment. One line saying that a refused send keeps the PROBE in `queue[0]` for `build_own_probe` would give the why.
- **S23:** the importer prints "1 distinct control records written" for one record (`fuzz/import_pcap.py:294`).

## Lens ledger (reviewer-owned)

| Lens | State | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | UNCLEAN (F1) | <ul><li>All four harnesses, both fakes, `fuzz/pdu_layout.h`, `fuzz/acmp_frame.c`, the dictionary and the seed generator, read in full.</li><li>Oracle values checked against `include/*.h` and the repository's own clause citations: the two multicast addresses, the MAAP pool and windows, the ADP timers, and the ACMP timers in the seed comments.</li><li>The 26 clause, table and figure numbers I listed from `fuzz/` and `docs/FUZZING.md` also occur in the cores or their documents, except IEEE 1722-2016 Figure B.1.</li><li>The owed-bound checks against `docs/PORTING.md:74-100`.</li><li>14 core plants: 10 caught by the documented check, 4 survive (F1).</li></ul> | R979-8 | e9900c6 |
| RTL (implementation and readability; no HDL: 0 `.v`, `.sv` or `.vhd` files tracked) | UNCLEAN (F1, F2) | <ul><li>`fuzz/run_job.sh`, `fuzz/import_pcap.py`, `fuzz/make_seeds.c`, `fuzz/CMakeLists.txt` and every C file, read in full.</li><li>The documented build is warning-free under `-Wall -Wextra -Werror` (`receipts/build-documented.log`).</li><li>Every `fuzz/` file has an SPDX line and a prose header. Both scripts check their arguments, and the shell script uses `set -euo pipefail`.</li><li>No lane, round, reviewer or comment-ID label, no private path, no marker comment and no non-ASCII octet in the diff.</li><li>File modes: the two scripts are 100755, the rest 100644.</li><li>31 one-line commit subjects with no body.</li></ul> | R979-8 | e9900c6 |
| Robustness | CLEAN | <ul><li>Exit statuses 0 to 5 and 124, each observed: clean runs (0), plant J1 (1), 10 usage cases (2), plant J3 and a failing `mkdir` (3), plant J4, a real 25 s hang (4), stops (5), `timeout` (124).</li><li>Stops while libFuzzer runs: SIGTERM and SIGINT, each to the script and to its group, and three SIGTERMs back to back.</li><li>Stops during setup: SIGTERM to the script and SIGINT to the group while it waits for the lock; SIGTERM at 0.3, 1.0, 2.0 and 3.5 s into a fresh build.</li><li>Each stop gives 5 with no process left at exit, and each restart gives 0.</li><li>SIGINT ignored at start behaves as C5 says.</li><li>A stop beside another job's `crash-` input gives 5.</li><li>Seeds: import after a job, a changed corpus copy, a newer `make_seeds`.</li><li>Exact-length frame copies report over-reads in `acmp_rx` and `acmp_adp_rx` (K04, K07).</li><li>The harness C code was read for its own bounds: every sent-frame check follows its length check, and every index is checked before use.</li></ul> | R979-8 | e9900c6 |
| Tests | UNCLEAN (F1) | <ul><li>The importer's self-test passes and kills 18 of 22 applied mutants.</li><li>The author's round-8 receipts (hash-verified) agree with my probes on every shared case.</li><li>The last campaign's totals at `7d6b53c` (269,341,693 executions, 12 jobs, all 0) match the PR body. `7d6b53c..e9900c6` changes no harness, fake, seed or CMake file.</li><li>Hosted `quality` and `bare-metal` ran and succeeded at the exact head, on both events.</li><li>F1 is a test-oracle defect.</li></ul> | R979-8 | e9900c6 |
| Docs | CLEAN (RS1 to RS3 are residue) | <ul><li>`docs/FUZZING.md` read in full, each table cell against the code.</li><li>The Build, Run and Reproduce commands executed as written, the Reproduce ones on a planted crash.</li><li>All local links and both anchors resolve.</li><li>`README.md:55`, `docs/VERIFICATION.md:113-116`, `CHANGELOG.md:5`, the PR body, the `run_job.sh` header, the importer docstring and `fuzz/fuzz-jobs.txt`.</li><li>Every committed script is documented in `docs/FUZZING.md`.</li></ul> | R979-8 | e9900c6 |

## Executed evidence (this round)

Every receipt and script below is listed in `MANIFEST.sha256`. Paths are redacted to `CHECKOUT`, `SCRATCH` and `PACKET`. Each script takes its paths as arguments. All builds and probe trees were under the packet's scratch directory, and plants were made only in exported copies of the head.

- `receipts/toolchain.txt`: clang 23.1.5, CMake 4.5.1, Bash 5.3.20, Python 3.14.10, flock 2.42.4, timeout 9.12.
- `receipts/build-documented.log`: the three Build commands of `docs/FUZZING.md`, rc 0, 0 warnings. They wrote 34 seeds in four directories.
- `receipts/runjob-probe-1.txt` (`scripts/runjob_probe.py`): 26 of 26. Usage, four concurrent jobs, a restart that appends, six stop cases, `timeout`, and a failure outside the classification.
- `receipts/runjob-probe-2-setup-stops.txt`: 14 of 14. Stops during the lock wait and during four fresh builds, each build stop followed by a restart.
- `receipts/plant-probe.txt`, `receipts/plant-probe-corrected-K03-K04-K06-K07.txt` and `receipts/plant-probe-corrected-K07.txt` (`scripts/plant_probe.py`): 14 core plants and 3 job-status plants. Four of my first plant definitions were malformed. The first receipt says which, and the corrected runs replace those lines.
- `receipts/importer-mutants.txt` (`scripts/importer_mutants.py`): 23 mutants, 22 applied, 18 killed, 1 equivalent.
- `receipts/seed-refresh-probe.txt`: the three seed paths of `fuzz/run_job.sh:70-93`.
- `receipts/env-and-signal-probe.txt` (`scripts/env_and_signal_probe.sh`): RS2, S18 and S19.
- `receipts/exit-trap-and-repeat-stop-probe.txt` (`scripts/exit_trap_and_repeat_stop_probe.sh`): the EXIT trap under three untrapped signals, and three SIGTERMs back to back.
- `receipts/reproduce-doc-commands.txt`: replay, minimise, replay of the minimised input, and the replay time line.
- `receipts/repo-gates-spot.txt`: privacy (99 commits, 118 files), its self-test, licence and port contracts, all rc 0.
- `receipts/diff-hygiene.txt`: no marker comment, non-ASCII octet, lane or reviewer label, or private path in the added lines; 23 local links, none broken.
- `receipts/hosted-check-runs.txt`: four check runs at the exact head, all executed, all success. None builds or runs `fuzz/`.
- `receipts/evidence-manifest-check.txt`: the four `author-r8/` files match their published SHA-256 in `review-evidence/tsnfuzz-r1/MANIFEST.json` at milan-fpga `2ddab21c`. The manifest lists all 425 files of the tree.
- `receipts/clone-integrity.txt`: the clone at the head after all probes.
  - The index tree equals the head tree.
  - The status is empty, ignored files included.
  - All 118 tracked blobs match their index entries and modes.
  - The base and the head have no gitlink and no `.gitmodules`, so no submodule gitlink is required.

## Real limits

- **Evidence signing:** the evidence packet is content-hashed. The hosting service reports its commit as unsigned, so only the hashes were verified.
- **Evidence reproducibility:** `author-r8/receipts/evidence.sh` cannot be rerun from the packet (S15). My probes cover the same behaviour on their own terms.
- **Campaign:** I ran no campaign. My runs are 10 s smoke jobs and 60 s plant runs. The campaigns are the author's receipts, the last at `7d6b53c`.
- **Plants:** each plant ran once, with seed 1, for 60 s. A CAUGHT result is conclusive. The four survivors of F1 are also argued from the code.
- **Standards text:** I checked clause numbers against the repository's own citations, not against the standards. IEEE 1722-2016 Figure B.1 is cited only by the new files.
- **Library gates:** I ran only the privacy, licence and port-contract gates. No commit of this PR touches `src/`, `include/`, `tests/`, `examples/` or `scripts/`. This host has no `clang-18`, which seven library gates need. The hosted `quality` job ran at the exact head and succeeded.
- **C6:** its SIGKILL and host-failure sentences were read against the code, not probed.
- **Simulator:** the scoped Verilator was not used, because the repository has no HDL.
- **Manager source bank:** none ran at this exact head, and none is claimed or inferred.
- **Hardware:** physical calibration was NOT RUN, and field skips are not hardware proof.

## Pending manager duties

- Build and validate the current-dev merge candidate at the merge turn (builder and native banks; source base `bf02d81`, live dev `c4c59cfd`), and link its receipts on the PR.
- Own hosted and act acceptance.
- Carry RS1, RS2 and RS3 to the residue checklist.
- Decide the retained suggestions S1 and S15.
- Merging still needs two independent positive reviews.

R979-8 FINISHED
