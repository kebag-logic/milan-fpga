[R973] POSITIVE - exact head 9ab6f521212f1418d71011c2a0df8f2c4198ef9f

# Independent review R973-9: tsn-c-stack PR #45 / issue #46

- **Head:** `9ab6f521212f1418d71011c2a0df8f2c4198ef9f`, tree `ccdf8bec90164e8ff60c6d2aa06b046139638fab`, in an isolated detached clone. After all probes the clone was checked: HEAD, tree and `git write-tree` match, the work tree and index are clean, and the two scripts are mode 100755. The repository has no submodule gitlinks (`receipts/clone-integrity.txt`).
- **Source base:** `bf02d81721f3e497fd8583f142d071e0b301a8cf`. **Previously reviewed head:** `e9900c6627ff99066c243fbc3fd6c3d9b976f1e9` (R973-8 POSITIVE; R979-8 NEGATIVE with two MINOR findings).
- **Reviewer:** the internal independent reviewer, in a cleared context. I made no source edit, commit, push or GitHub write. Every probe ran on `git archive` exports under the packet's scratch directory.
- **Extent:** this is a later round. I judged the delta `e9900c6..9ab6f52` (3 commits, 8 files, +56 -26) under all five lenses, together with every named prior finding at its cause. Code that the delta leaves untouched keeps its prior lens verdict, because the delta changes nothing that code depends on.

## Verdict

**POSITIVE.** No BLOCKER, MAJOR or MINOR finding is open.

- R979-8 F1 is resolved at its cause. The ADP, ACMP and MAAP sent-frame checks now compare against values spelled in the harness. My differential mutant probe shows this. At `e9900c6`, 9 of 10 core-constant mutants pass their own checks. At this head, all 10 are killed, each by the check that names the value, and the unmutated controls run clean.
- R979-8 F2 is resolved: `play_sink_event` is now `play_indexed_event`.
- R979-8 RS1 to RS3 hold their exact fixes.
- Six RESIDUE items are open: four new, and two retained from R973-8 that were not taken up. Each comes with its exact fix. Suggestions are listed so the author can take everything in one pass.

## Scope, from the issue's frozen acceptance

Issue #46 has no comments, so its body is the whole frozen acceptance:

1. Fuzz every network receive path (ADP, ACMP, MAAP) under AddressSanitizer and UndefinedBehaviorSanitizer.
2. Use fake ports that check each sent frame and each port call.
3. Keep the harnesses out of the library build.
4. Document how to build, run and reproduce.
5. Give one restartable, time-bounded job per harness, so idle cores can run them.

The PR body adds no scope decision beyond these. Its statement that the library has no AECP or PTP parser (`docs/FUZZING.md:17`) was verified in earlier rounds and is unchanged. This delta bears on acceptance item 2 (the sent-frame oracle) and on item 4 (the run documentation). Nothing under `src/`, `include/`, `tests/` or `.github/` changes in `bf02d81..9ab6f52`.

## Independent pass over the delta (done before reading prior findings)

### `c86e1ba`: sent-frame oracle values spelled in the harnesses

- `fuzz/fuzz_adp.c:31-48` adds `ORACLE_ADP_SUBTYPE` 0xFA, `ORACLE_ADP_CONTROL_DATA_LENGTH` 56, `ORACLE_ADP_FRAME_BYTES` 82 and `ORACLE_ENTITY_AVAILABLE`/`ORACLE_ENTITY_DEPARTING` 0/1.
- `fuzz/acmp_fake.c:20-31` adds the subtype 0xFC, control_data_length 44, frame 70 and `ORACLE_PROBE_TX_COMMAND` 0.
- `fuzz/fuzz_maap.c:45-51` adds message types 1 to 3 and frame 60.
- Each value equals the core's (`include/adp.h:78-92`, `include/acmp.h:170-187`, `include/maap.h:20,30`). Each comment cites the same clause the core cites (6.2.2.1, 6.2.2.6, Table 6-1, Table 8-2, Milan v1.2 5.5.2.2, IEEE 1722-2016 Table 6). The arithmetic in the comments is correct: 14 + 12 + 56 = 82, 14 + 12 + 44 = 70, and 14 + 28 = 42, padded to 60 (`docs/PORTING.md:57`).
- A grep of every check function in `fuzz/` finds no remaining core protocol constant. The remaining core names are fuzz operation codes, the core's own state enums (`ADP_TIMER_ADVERTISE`, `ADP_DRAW_STARTUP`), and input builders. The EtherType, MAAP subtype and MAAP version word come from `fuzz/pdu_layout.h`, which does not read the core.
- The claim at `docs/FUZZING.md:18` now holds as widened: "The sent-frame and timer-window checks spell their protocol values in the harness".
- `fuzz/acmp_frame.h:6-12` now says why the encoder keeps the core's constants. A core with one of them wrong still accepts the harness's frames, and its reply then fails the fake's check. My probe confirms this: the ACMP subtype, length and frame-size mutants are killed in both `acmp` and `acmp_adp`.
- **Differential mutant probe** (`scripts/oracle_mutants.sh`; `receipts/oracle-mutants-e9900c6.tsv`, `receipts/oracle-mutants-9ab6f52.tsv`). Each mutant changes one core constant in an export, builds, generates the seeds and runs each affected harness for up to 45 s:

  | Mutant | At `e9900c6` | At `9ab6f52`: first report |
  |---|---|---|
  | `ADP_SUBTYPE` 0xFA to 0xFB | SURVIVED | KILLED: sent ADPDU has the ADP subtype |
  | `ADP_CONTROL_DATA_LENGTH` 56 to 55 | SURVIVED | KILLED: sent ADPDU has length 56 |
  | `ADP_FRAME_BYTES` 82 to 84 | SURVIVED | KILLED: ADP sends 82-octet frames |
  | `ADP_MSG_ENTITY_DEPARTING` 1 to 2 | SURVIVED | KILLED: sent ADPDU is ENTITY_AVAILABLE or ENTITY_DEPARTING |
  | `ACMP_SUBTYPE` 0xFC to 0xFD (acmp, acmp_adp) | SURVIVED x2 | KILLED x2: sent ACMPDU has the ACMP subtype |
  | `ACMP_CONTROL_DATA_LENGTH` 44 to 45 (x2) | SURVIVED x2 | KILLED x2: sent ACMPDU has length 44 |
  | `ACMP_FRAME_BYTES` 70 to 72 (x2) | SURVIVED x2 | KILLED x2: ACMP sends 70-octet frames |
  | `ACMP_MSG_PROBE_TX_COMMAND` 0 to 14 (x2) | SURVIVED x2 | KILLED x2: sent ACMPDU is PROBE_TX_COMMAND or a response |
  | `MAAP_FRAME_BYTES` 60 to 64 | SURVIVED | KILLED: MAAP sends 60-octet frames |
  | `MAAP_MSG_DEFEND`/`ANNOUNCE` swapped | KILLED (range check) | KILLED: DEFEND goes to a prober that was heard |
  | control, no mutation (4 harnesses) | 4 clean, status 0 | 4 clean, status 0 |

  My first definition of the PROBE_TX_COMMAND mutant used the value 2. That collides with `ACMP_MSG_DISCONNECT_TX_COMMAND` and does not compile. Both result files keep that BUILD_FAILED row, and the row for the value 14 replaces it. The script carries the value 14.
- On the unmutated core the new checks compare the same numbers as before. So the last campaign at `7d6b53c` (269,341,693 executions, all jobs 0) still applies to the oracle as it now stands. The PR body correctly says no new campaign was run.

### `2b2d82b`: `play_sink_event` renamed `play_indexed_event`

- `fuzz/acmp_fake.c:231` and `:269`; `grep -rn play_sink_event fuzz/` finds nothing.
- The function plays four sink events (TK_REGISTERED, TK_UNREGISTERED, TK_KIND, STARTED) and two source events (LISTENER_REGISTERED, DECLARING), all indexed by `arg % FUZZ_ACMP_INDEX_SPAN` (`:17-18`). The new name is accurate.
- The function still has no contract comment, and the meaning of the argument's top bit is stated nowhere (RS4).

### `9ab6f52`: exit-3 lists, `ASAN_OPTIONS` and the importer rewrap

- `docs/FUZZING.md:82` and `fuzz/run_job.sh:29` name the work directory and the job log among the causes of status 3.
- My probe (`scripts/run_job_exits.sh`, `receipts/run-job-exits.txt`) gives 3 for an unwritable `FUZZ_WORK` and 3 for a job log that cannot be opened (a directory in its place). A clean 20 s `adp` job gives 0.
- `fuzz/run_job.sh:10-11` and `docs/FUZZING.md:68` name `ASAN_OPTIONS`. The code is `${ASAN_OPTIONS:-…}` (`:154`), so a caller who sets it to the empty string still gets the defaults. Both texts say a value the caller sets replaces them (RS1).
- `fuzz/import_pcap.py`: the whitespace-normalised docstring is identical to the one at `e9900c6`, so the commit only rewraps it. The self-test exits 0 (`receipts/repo-gates-spot.txt`).

### Hygiene of the delta

- Three one-line commit subjects, with no body or trailer.
- Privacy gate: pass (102 commits, 118 files). Licence gate: pass.
- The added lines carry no lane, round, reviewer or comment-ID label.
- `run_job.sh` passes `bash -n`.
- All builds under `-Wall -Wextra -Werror` succeeded, except the collision mutant above.

## Prior public findings, resolved or retained at this head

| Prior finding | State at `9ab6f52` | Evidence |
|---|---|---|
| R979-8 F1 (MINOR): sent-frame checks compare with the core's own subtype, length, frame size (and, same cause, message types) | **Resolved at its cause** | `ORACLE_` values at the seven named lines and the message-type lines. The 10/10 differential kills above, including the reviewer's K10, K11, K13 and K14 equivalents. The author's `A-plant-probe.txt` (K01-K14 CAUGHT) and `B-plant-probe-tree.txt` (M1-M4, L1-L3 CAUGHT; U1-U4 clean) are hash-verified against the published manifest (`receipts/author-r9-hashcheck.txt`). The encoder's header no longer says "spec-layout" and states whose values it writes. |
| R979-8 F2 (MINOR): `play_sink_event` also plays source events | **Resolved** | Renamed at both lines. The build is warning-free. Controls for `acmp` and `acmp_adp` exit 0. |
| R979-8 RS1: exit-3 lists | **Resolved** | Exact text at `docs/FUZZING.md:82` and `fuzz/run_job.sh:29`. |
| R979-8 RS2: `ASAN_OPTIONS` not named | **Resolved as prescribed**; a refinement is RS1 below | `fuzz/run_job.sh:10-11`, `docs/FUZZING.md:68`. |
| R979-8 RS3: ragged importer line | **Resolved** | Rewrap only; the words are identical. |
| R973-8 RS1: C6's lead sentence names only child-process signals | **Retained as RS5** | `docs/FUZZING.md:101` is unchanged. |
| R973-8 RS2: the list of setup failures | **Resolved** | Superseded by R979-8 RS1's fix, applied. |
| R973-8 RS3: "record" in two senses in the importer docstring | **Rewrap resolved; the word fix is retained as RS6** | `fuzz/import_pcap.py:17` still reads "A record that runs past the end of its file". |
| R979-8 S1, S3, S14, S16-S23; R973-8 S16, S17 | **Retained as suggestions** | The delta touches none of their code or text. |
| R979-8 S15 / R973-8 S15: the evidence script is not self-contained | **Retained as a suggestion** | `author-r9/receipts/evidence.sh` again calls probes under unpublished variables (`$MANAGEMENT`, `$LANES`). |
| All earlier rounds' findings (R973-1 to R973-7) | **Resolved** | As recorded by R973-8 and R979-8. The delta changes no file their resolutions rest on, except the comparison operands proven above. |

## Findings

No BLOCKER, MAJOR or MINOR finding.

### RS1 - RESIDUE - Docs - "when the caller sets it" also covers an empty `ASAN_OPTIONS`, which the script replaces with its defaults

- **Where:** `fuzz/run_job.sh:10-11`, `docs/FUZZING.md:68`; the code is at `fuzz/run_job.sh:154`.
- **Evidence:** `${ASAN_OPTIONS:-defaults}` substitutes the defaults for an empty value. `receipts/run-job-exits.txt`, last line: `ASAN_OPTIONS=` yields `quarantine_size_mb=64:detect_leaks=1`.
- **Impact:** a caller who clears `ASAN_OPTIONS` to switch off the defaults still gets them. The behaviour is reasonable; only the text is imprecise.
- **Exact fix:**
  - `fuzz/run_job.sh:10`: `# ASAN_OPTIONS, when the caller sets it non-empty, replaces this script's defaults`.
  - `docs/FUZZING.md:68`: "The job sets `ASAN_OPTIONS=quarantine_size_mb=64:detect_leaks=1` unless the caller has set `ASAN_OPTIONS` to a non-empty value; a caller's value replaces both."
- **Verification:** text only.

### RS2 - RESIDUE - RTL (readability), Docs - "the core's one command" is terse

- **Where:** `fuzz/acmp_fake.c:30`: `// IEEE 1722.1-2021 Table 8-2; Milan v1.2 5.5.2.2: the core's one command.`
- **Impact:** the reader has to infer that this means the only ACMP command the core sends.
- **Exact fix:** `// IEEE 1722.1-2021 Table 8-2; Milan v1.2 5.5.2.2: the only command the core sends, as a listener.`
- **Verification:** text only.

### RS3 - RESIDUE - RTL (readability), Docs - "responder" is not the ADP role this harness names elsewhere

- **Where:** `fuzz/fuzz_adp.c:40`, new in this delta: "the two message types a responder sends". The pre-existing `:72` reads "a responder only advertises or departs".
- **Authority:** the harness header (`:6`) and IEEE 1722.1 call the role an advertising entity. The owner's pristine rule asks for one name per concept.
- **Exact fix:**
  - `:40`: `// IEEE 1722.1-2021 Table 6-1: the two message types an advertising entity sends.`
  - `:72`: `// IEEE 1722.1-2021 Figure 6-1 and 6.2.2: an advertising entity only advertises or departs.`
- **Verification:** text only.

### RS4 - RESIDUE - RTL (readability), Docs - `play_indexed_event` has no contract comment, and its flag bit is documented nowhere

- **Where:** `fuzz/acmp_fake.c:231-247`.
- **Evidence:** `fuzz_ops.h:62-63` says only that these operations "take their argument octet". `FUZZ_ACMP_INDEX_SPAN` (`acmp_fake.c:17-18`) explains the index. Nothing says that bit 7 is the `failed`, `started` or `registered` argument (`include/acmp.h:470-487`), or that the `else` branch is `ACMP_OP_DECLARING`.
- **Authority:** the owner's pristine rule (missing why-comments are findings). The delta renamed this function to say what it plays.
- **Exact fix:** above `:231`, add `// Play one sink or source event: the argument modulo FUZZ_ACMP_INDEX_SPAN is the sink or source index, and its top bit the event's boolean (failed, started or registered). The last branch is ACMP_OP_DECLARING.` No code change.
- **Verification:** text only.

### RS5 - RESIDUE - Docs - retained R973-8 RS1: C6's lead names only child-process signals

- **Where:** `docs/FUZZING.md:101`.
- **Exact fix (unchanged from R973-8):** "C6, outside C1 to C5: a signal sent only to a child process of the job is not specified."
- **Verification:** text only.

### RS6 - RESIDUE - Docs - retained R973-8 RS3: "record" in two senses in the importer docstring

- **Where:** `fuzz/import_pcap.py:17`, "A record that runs past the end of its file" (a pcap record). Lines 13-14 and 18 use "record" for a harness input record.
- **Exact fix:** `:17`: "A pcap record that runs past the end of its file is reported, naming the file and the octet offset, and skipped." Rewrap to the paragraph's width.
- **Verification:** the self-test checks messages, not the docstring, and must still exit 0.

### Suggestions (do not affect the verdict)

- **SG1 (new):** `fuzz/pdu_layout.h:25-27` and `:62-64` hold oracle values too (`AVTP_ETHERTYPE`, `MAAP_SUBTYPE`, `MAAP_VERSION_LENGTH`), shared with the seed generator. A one-line note there would tell a reader they are spelled independently of the core, as the `ORACLE_` names in the harnesses are.
  - Suggested note: "These are oracle values too: spelled here, never taken from the core's headers."
- **SG2 (new):** the ADP message-type check accepts either 0 or 1 in every state. A core that swapped ENTITY_AVAILABLE and ENTITY_DEPARTING would pass it by construction. A state-aware check (DEPARTING only after a disable or link down) would close that; it is beyond the issue's acceptance.
- **SG3 (new):** `docs/FUZZING.md:18` is a 30-word sentence. If the 25-word limit cited by `1cb1ca4` is kept as a house style, split it: "The sent-frame and timer-window checks spell their protocol values in the harness. They never read them from the core's headers, so a wrong core constant cannot pass its own check."
- **Retained:** R979-8 S1 (a hosted smoke job for `fuzz/`), S3, S14, S15 (above), S16 to S23; R973-8 S16 and S17. Each is unchanged at this head.

## Lens ledger (reviewer-owned)

| Lens | State | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | CLEAN | Every new `ORACLE_` value and its citation checked against `include/adp.h`, `include/acmp.h`, `include/maap.h` and `docs/PORTING.md:57`. The frame-size arithmetic. No core file changed in `bf02d81..9ab6f52`. The differential mutant probe: 10/10 killed here, 9/10 surviving at `e9900c6`. | R973-9 (delta); earlier code per R973-8/R979-8 | 9ab6f52 |
| RTL (implementation and readability; no HDL: 0 `.v`/`.sv`/`.vhd` files tracked, so the pinned HDL simulator was not needed) | CLEAN (RS2-RS4 are residue) | `fuzz/fuzz_adp.c`, `fuzz/acmp_fake.c`, `fuzz/fuzz_maap.c`, `fuzz/acmp_frame.{c,h}`, `fuzz/pdu_layout.h`, `fuzz/fuzz_ops.h`, `fuzz/run_job.sh` read at the changed regions and their callers. 22 builds under `-Werror`. Grep for core constants in check code. Rename completeness. No label residue in the added lines. | R973-9 | 9ab6f52 |
| Robustness | CLEAN | `run_job.sh` delta is comment-only. Probed exit 3 (unwritable work dir, unwritable log), exit 0 (clean job), and empty-`ASAN_OPTIONS` semantics. The stop logic is unchanged since R979-8's 40/40 probes. | R973-9 + R979-8 | 9ab6f52 |
| Tests | CLEAN | The differential mutant probe with controls. The author-r9 receipts A-E, hash-verified against the published manifest at milan-fpga `21300ab`, agree with my results. The 12-job concurrent smoke (D) is all 0. The importer self-test is 0. Hosted `quality` and `bare-metal` completed with success at this head (`receipts/hosted-check-runs.txt`); neither builds `fuzz/`. | R973-9 | 9ab6f52 |
| Docs | CLEAN (RS1, RS5, RS6 are residue) | `docs/FUZZING.md:1-30` and `:55-133` against the code. The `run_job.sh` header. The `acmp_frame.h` header. The importer docstring. The PR body's round statements ("At 9ab6f52: sent-frame oracle values and text delta only, no new campaign"). | R973-9 | 9ab6f52 |

## Executed evidence (this round)

- `scripts/oracle_mutants.sh` produced `receipts/oracle-mutants-e9900c6.tsv` and `receipts/oracle-mutants-9ab6f52.tsv`: 11 mutants and a control per head, run concurrently at 45 s per run, with Clang libFuzzer, ASan and UBSan.
- `scripts/run_job_exits.sh` produced `receipts/run-job-exits.txt`: exits 3, 0 and 3 as documented, and the empty-`ASAN_OPTIONS` line.
- `receipts/repo-gates-spot.txt`: privacy, licence, importer self-test and `bash -n`, all rc 0.
- `receipts/author-r9-hashcheck.txt`: 8 of 8 author-r9 files match `published_sha256` in the evidence `MANIFEST.json`.
- `receipts/hosted-check-runs.txt`: four check runs at the exact head, all completed with success. The combined commit status has no contexts.
- `receipts/clone-integrity.txt` and `receipts/toolchain.txt` (clang 23.1.5, CMake, Bash).

## Real limits

- The clause and table numbers were checked for consistency with the repository's own citations and value tables, not against the standards' text, which I did not have.
- The evidence commit `21300ab` carries no cryptographic signature (GitHub reports it unsigned). I verified the published packet only by its sha256 manifest.
- The author's `evidence.sh` cannot be rerun from public material (S15). I reproduced its claims with my own scripts instead.
- No new fuzz campaign was run by me or by the author at this head. I rely on the argument above: on an unmutated core the comparisons are numerically identical, so the `7d6b53c` campaign still applies. My runs were 45 s control and mutant runs only.
- I ran no full repository gate bank, builder bank or hosted/act job. Physical calibration was NOT RUN. Field skips are not hardware proof.

## Pending manager duties

- Validate the current-dev merge candidate (source base `bf02d81`, live dev `c4c59cf`) with the builder and native banks at the merge turn, and link their receipts on the PR. No manager source bank ran at this head, and none is claimed here.
- Own hosted and act acceptance. The hosted runs at this head do not build `fuzz/` (R979-8 S1).
- Carry RS1 to RS6 to the residue checklist.
- Record this packet's MANIFEST.sha256 when publishing.

R973-9 FINISHED
