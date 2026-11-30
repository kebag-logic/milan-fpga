[R974] NEGATIVE - exact head a44942ab0da24fd4e6ee978c36ce6c920c07f2a0

# R974-8 independent review: kebag-logic/lwSRP#24 / PR #23

Head `a44942ab0da24fd4e6ee978c36ce6c920c07f2a0`, tree `f01df17a4256f296f72c6b82c47f29bc650b1e25`. Source base `e27b34c9231abaa862bdb73f807238b330aa4c51`. The previously reviewed head is `337a9ee` (R974-7, POSITIVE).

## Verdict

NEGATIVE. One MINOR finding is open: F1.

- All three R974-7 RESIDUE items are resolved with the exact fixes given.
- The new EXIT-trap guard does what it says on every path I probed, except one.
  - A failure or stop now exits 3, not 1.
  - A finding still exits 1.
- The exception is F1. The delta adds a stop-contract sentence that says a usage error or a stop "exits 3" without a writable standard error.
  - That is false when standard error is a pipe with no reader. The script then dies by SIGPIPE.
- One RESIDUE item and some suggestions follow. They do not affect the verdict.

## Scope reconstructed from the issue

The issue body (#24) is the frozen acceptance. There are no comments on the issue.

1. Fuzz the MRPDU parser and the MSRP, MVRP and MMRP receive paths (IEEE 802.1Q-2018 clauses 10.8, 11.2, 35.2).
2. Use AddressSanitizer and UndefinedBehaviorSanitizer, in both option sets.
3. Keep the harnesses out of the library build.
4. Document how to build, run and reproduce.
5. Give one restartable, time-bounded job per harness.

The delta since `337a9ee` covers items 4 and 5 only: `fuzz/run_job.sh` (+11/-4) and `doc/fuzzing.md` (+4/-3).

- `git diff 1071df8..HEAD --stat` shows that no harness source has changed since the campaign head `1071df8`. Only `doc/fuzzing.md` and `fuzz/run_job.sh` differ.
- Nothing under `src/` or `tests/` and no library `CMakeLists.txt` changes relative to the base.
- So items 1 to 3 keep R974-7's verdict. Their dependencies are unchanged.

## Findings

### F1 (MINOR): with no reader on standard error, the new exit-3 claim is false

- **Lenses:** Docs, Robustness.
- **Location:**
  - `doc/fuzzing.md:144` (new in the delta): "Without a writable standard error, a usage error or a stop exits 3."
  - The same reach is implied by C2 at `doc/fuzzing.md:131` ("3 for anything else"). It is also implied by the guard comment at `fuzz/run_job.sh:40-43`.
- **Evidence:** `receipts/probe_exit_guard.txt` (script `probe_exit_guard.py`). The probe runs on an exported copy of the head tree.

  | Case | Closed | /dev/full | No reader, SIGPIPE ignored | No reader, SIGPIPE default |
  | --- | --- | --- | --- | --- |
  | Usage error | 3 | 3 | 3 | killed by SIGPIPE (shell sees 141) |
  | Setup failure (FUZZ_WORK is a regular file) | 3 | n/a | 3 | 141 |
  | SIGTERM while libFuzzer runs | 3 | n/a | 3 | killed by SIGPIPE (shell sees 141) |

- **Cause:**
  - A pipe with no reader does not make `echo` fail with status 1. It raises SIGPIPE, and SIGPIPE at its default action ends bash, or `mkdir` in the E1 case, before the EXIT guard can map the status.
  - A default SIGPIPE is the normal case in a shell pipeline.
- **Realistic trigger:** a job run as `run_job.sh ... 2>&1 | tee job.out`, then stopped with Ctrl-C.
  - SIGINT also ends `tee`.
  - The script's stop message then hits the dead pipe.
  - The job ends with 141, not the documented 5 or 3.
- **Impact:**
  - The stop contract is presented as "the whole contract for stopping a job".
  - For a common invocation, it promises a status that the script does not return.
  - A scheduler that keys on 3 or 5 sees 141, which matches no documented status. C6 only names 128 plus the signal for SIGKILL and for stops before the handler.
- **Required outcome:** choose one option.
  - (a) Behaviour: make SIGPIPE a write failure, for example `trap '' PIPE` beside the guard. Then the guard maps it to 3.
    - Children inherit the ignored SIGPIPE, so state why this is safe. libFuzzer writes to the log file. `mkdir` and `cmake` then fail with EPIPE and status 1, which `prepare` already maps to 3.
  - (b) Docs: qualify the sentence. Suggested text: "Without a writable standard error, a usage error, a setup failure or a stop exits 3. When that write raises SIGPIPE, the script ends with 128 plus its number, 141."
    - Also make the guard comment at `fuzz/run_job.sh:40-42` and the exit-3 line of the header (`:34`) agree.
- **Verification:** re-run `probe_exit_guard.py`.
  - Under (a), U-epipe-dfl, E1-epipe and K5-epipe-dfl report 3.
  - Under (b), the text matches the receipt's 141 and SIGPIPE rows.

### RESIDUE (wording only; does not affect the verdict)

**RS1. A ragged rewrap is left in the script header.**
- **Lenses:** Docs.
- **Location:** `fuzz/run_job.sh:24`. "# Each run appends to" stands alone on its line, then the sentence continues on `:25`. The RS2 rewrap left it.
- **Exact fix:** replace `:23-28` with:

  ~~~
  # whose content make_seeds changed replaces the corpus copy of the same name.
  # Each run appends to FUZZ_WORK/logs/BUILD-HARNESS-SEED.log and writes its
  # findings to FUZZ_WORK/artifacts/BUILD-HARNESS/ as SEED-START-PID-KIND-HASH
  # (START in Unix seconds, PID this script's), its own run name first, so that
  # each run counts only its own findings.
  ~~~

- **Verification:** no comment line in the header block is shorter than its paragraph needs.

### Suggestions (do not affect the verdict)

- **S1 (new): a command that is not found still escapes the guard.**
  - `receipts/probe_trap_semantics.txt` T6: a missing command exits 127 through the guard, not 3.
  - The guard comment says "1 for most commands", which is accurate. The only commands outside the setup subshell are coreutils, so this is theoretical.
  - Consider `set -E` with `trap 'exit 3' ERR` in place of the status remap. It maps every set -e failure to 3, whatever its status, and needs no lift before `exit 1`.
- **S2 (evidence): the round-8 evidence script cannot be run from published files.**
  - `author-r8/receipts/evidence.sh` needs `$MGMT` and `$R3`.
  - It calls `probe_status.sh`, which is not published.
  - This packet's `probe_exit_guard.py` and `probe_standin_finding.sh` are portable replacements for its usage, setup, stop and finding cases.
- **S3 (carried, not adopted):** R974-7 S1, the `.configured` comment (`run_job.sh:94`).
- **S4 (carried, not adopted):** R974-7 S2, deleting `build-BUILD` while a job of that set is in setup.
- **S5 (carried, not adopted):** R974-6 S1 to S6, carried by R974-7 as its S4. All still apply at this head:
  - `import_pcap.py:273` prints "distinct MRPDUs written".
  - `target=` is not cleared after each wait.
  - The `set -e;` at `:151` has no effect.
  - "Decode the records" at `doc/fuzzing.md:167` has no recipe.
  - The seed/option-set independence has no reason given.
  - `-interrupt_exitcode=72` is implicit.

## Prior public findings, resolved or retained at this head

I read the R974-7 report only after my own pass over the delta and after the probes behind F1. No other reviewer's report on this PR is published.

| ID | Status at a44942a | Evidence at cause |
| --- | --- | --- |
| R974-7 RS1, build-SET vs build-BUILD | RESOLVED | `doc/fuzzing.md:143` uses the exact fix. `grep build-SET` prints nothing. |
| R974-7 RS2, header restart claim | RESOLVED | `run_job.sh:21-23` reads "a job stopped as doc/fuzzing.md (Stops) describes loses only its own time". The rewrap leaves RS1 above. |
| R974-7 RS3, slow-unit sentence inside Stops | RESOLVED | It is now at `doc/fuzzing.md:121`, before `### Stops` at `:123`. Stops holds only C1 to C8. |
| R974-7 S1 to S4 | Not adopted | Carried as S3 to S5. S3 (evidence reproducibility) recurs as S2. |
| Status 1 with no input (sibling finding cited by the author, "the same paths in lwSRP") | RESOLVED here | E1 = 3 and F2 (libFuzzer 1, no input) = 3. The finding still gives 1 (F1 of `probe_standin_finding.txt`, with standard error closed), and a timeout input gives 4. |
| R974-6 F1, F2 and every earlier finding | Remain RESOLVED | See below. |

The delta's only non-comment lines are:

- the EXIT trap at `run_job.sh:43`;
- `trap - EXIT` before `exit 1` at `:179`.

`probe_trap_semantics.txt` T1 to T4 and the stand-in cases establish two facts:

- A non-1 status, including 0, 2, 4 and 5, passes through the guard unchanged.
- The `( )` setup subshell does not run the guard. So the setup-stop and configure-stamp fixes (R974-6 F1) behave as before.
  - K5 (stop while libFuzzer runs) still gives 5.
  - The author's K5s receipt (cold-setup stop) gives 5.

## Lens results (delta-focused, with artifact-specific evidence)

- **Conformance: CLEAN.**
  - The delta touches no receive path, harness or clause claim (IEEE 802.1Q-2018 10.8, 11.2, 35.2).
  - The campaign claim in the PR text (at `1071df8`) still covers the harness code. `git diff 1071df8..HEAD` touches only `doc/fuzzing.md` and `fuzz/run_job.sh`.
- **RTL (implementation): CLEAN.**
  - There is no HDL in this repository.
  - The implementation delta is `run_job.sh:40-43,179`. The guard is correct, small and commented with its reason (probes T1 to T4, F1 to F3).
  - F1 is a contract claim in the docs and is attributed to Docs and Robustness.
- **Robustness: UNCLEAN (F1).**
  - Probes cover a closed, full and readerless standard error for usage, setup and stop cases.
  - A setup failure and a stop now exit 3 in every case except a pipe with no reader and SIGPIPE at its default.
- **Tests: CLEAN.**
  - There is no new test obligation: the issue asks for harnesses and jobs, not a script test suite.
  - I verified the author's round-8 receipts against `MANIFEST.json`.
  - My probes reproduce E1, the usage error, the stop, S6/S7 and the no-input-1 rows.
  - The probe receipts are stated with their limits (S2).
- **Docs: UNCLEAN (F1; RS1 open as RESIDUE).**
  - The doc tools pass on the head tree (`receipts/doc-tools.txt`): sentences 1447 with 0 over the limit, references 0 unlinked, self-test 79/0, links 477 local and 38 external with 0 failures.
  - The delta comments carry no lane, round or reviewer labels.
  - Commit subjects are one line with no body or trailer, as `CONTRIBUTING.md` requires.

## Reviewer-owned ledger

| Lens | Status | Examined artifacts | Covering round | Exact head |
| --- | --- | --- | --- | --- |
| Conformance | CLEAN | issue #24 body; `git diff e27b34c..a44942a --stat`; `git diff 1071df8..HEAD --stat`; PR body | R974-8 (delta), R974-7 and earlier (harnesses) | a44942ab0da24fd4e6ee978c36ce6c920c07f2a0 |
| RTL | CLEAN | `fuzz/run_job.sh:37-48,170-186`; `receipts/probe_trap_semantics.txt`; `receipts/probe_standin_finding.txt` | R974-8 (delta), R974-7 (rest) | a44942ab0da24fd4e6ee978c36ce6c920c07f2a0 |
| Robustness | UNCLEAN (F1) | `receipts/probe_exit_guard.txt`; author `author-r8/receipts/evidence-lw.txt` | R974-8 | a44942ab0da24fd4e6ee978c36ce6c920c07f2a0 |
| Tests | CLEAN | author round-8 receipts (hashes in `receipts/integrity.txt`); my probe receipts | R974-8 | a44942ab0da24fd4e6ee978c36ce6c920c07f2a0 |
| Docs | UNCLEAN (F1; RS1 RESIDUE) | `doc/fuzzing.md:112-147`; `fuzz/run_job.sh:1-48`; `receipts/doc-tools.txt` | R974-8 | a44942ab0da24fd4e6ee978c36ce6c920c07f2a0 |

## Evidence I executed

All probes ran on a `git archive` export of the head under the packet's scratch directory, never in the review clone. The shell was bash 5.3.20 and the compiler clang 23.1.5.

- `probe_exit_guard.py`: a warm-up job, then usage, setup and stop cases with each standard-error kind.
  - It also runs a real libFuzzer stop with SIGTERM after INITED.
  - Receipt: `receipts/probe_exit_guard.txt`.
- `probe_trap_semantics.sh`: the bash semantics the guard relies on. Receipt: `receipts/probe_trap_semantics.txt`.
- `probe_standin_finding.sh`: a stand-in harness that writes a crash, timeout or no input, in a copy of the warm FUZZ_WORK.
  - Receipt: `receipts/probe_standin_finding.txt`.
- The doc tools from `doc/tools/`. Receipt: `receipts/doc-tools.txt`.
- Integrity (`receipts/integrity.txt`):
  - The review clone is at the head with 0 porcelain entries.
  - The index and the HEAD tree have equal (mode, blob, path) digests.
  - There are no gitlinks, and no submodule is required.
  - The author round-8 receipts match their `MANIFEST.json` `published_sha256`.

## Real limits

- The evidence commit `06bb6d2` in milan-fpga is unsigned. I checked only the manifest hashes, not a signature.
- There are no hosted check runs at this head: 0 check runs, and a combined status of pending with 0 contexts.
- No manager source bank runs at this head. Source-head execution evidence is the author's published receipts plus my probes.
- No new fuzz campaign ran at this head or for this review. The campaign evidence is from `1071df8`. The harnesses are unchanged since then.
- The author's `probe_status.sh` is not published, so I could not re-run it (S2).
- Physical calibration was NOT RUN. Field skips are not hardware proof.

## Pending manager duties

- Validate the current-dev merge candidate (base `e27b34c`, live dev `c4c59cf`) with the builder and native banks at the merge turn. Link those receipts on the PR.
- Own hosted and act acceptance.
- Carry RS1 to the residue checklist.
- Obtain a second independent positive review after F1 is addressed.

R974-8 FINISHED
