# Round 8: the maintainer's exit-status guard and text delta (tsn-c-stack #45, lwSRP #23)

Heads: tsn-c-stack `e9900c6` (from `1cb1ca4`), lwSRP `a44942a` (from `337a9ee`). No new campaign. Nothing under `src/`, `include/` or `tests/` changes.

## What changed, finding by finding

| Finding | Change |
|---|---|
| R973-7 F1 (status 1, "a finding", with no input: `FUZZ_WORK` a regular file or not creatable, the job log not writable); the same paths in lwSRP | An EXIT trap set right after `shopt -s nullglob` turns any exit with 1 into 3, a setup failure. Only the classification at the end exits with 1, and it lifts the trap first. The trap prints nothing, so it cannot fail into 1 itself. Both repositories. |
| The same class with no writable standard error (a usage error or a stop) | Covered by the same trap. C6 gains one sentence: "Without a writable standard error, a usage error or a stop exits 3." Both. |
| R973-7 RS1 (C3 and exit row 5 said "no input") | Both texts name the inputs: no `crash-`, `leak-`, `oom-` or `timeout-` input. tsn-c-stack. |
| R973-7 RS2 (importer docstring read as if every frame is cut) | "the frame cut to one record's 255 octets when it is longer". tsn-c-stack. |
| R974-7 RS1 (two placeholder names for one option set) | `FUZZ_WORK/build-BUILD (BUILD is its option set)`, as the script header names it. lwSRP. |
| R974-7 RS2 (the header's restart claim broader than C1) | "a job stopped as doc/fuzzing.md (Stops) describes loses only its own time". lwSRP. |
| R974-7 RS3 (an exit-status sentence inside Stops) | The slow-unit sentence moved to just after the exit table, so Stops holds only C1 to C8. lwSRP. |

## Evidence (receipts/evidence-tsn.txt, receipts/evidence-lw.txt; the script is receipts/evidence.sh)

On fresh clones at the delta heads, never in the author trees. Per repository:

- The status probe: E1 to E7 (`FUZZ_WORK` a regular file or not creatable, the job log not openable or out of space, and each with no writable standard error) all exit 3. The stand-in crash, leak and OOM inputs exit 1 (also with standard error unwritable, and with libFuzzer status 1); a timeout input 4; no input 3; a slow-unit input with 72 gives 5 and with 0 gives 0; a clean run 0; a usage error 2; a stop while libFuzzer runs and during a cold setup 5.
- tsn-c-stack: R973-7's `probe_exit_status.sh` gives E1 to E3 = 3, S1 = 5, S2 = 0; its `probe_setup_stops.sh cache` gives every restart 0 (8 of 8).
- Smoke: 12 concurrent 30 s jobs on one `FUZZ_WORK`, every harness: all exit 0.
- tsn-c-stack: `import_pcap.py --self-test` exits 0.
- lwSRP: `check_sentences.py`, `check_references.py` (and `--self-test`) and `check_links.py` give rc 0.
