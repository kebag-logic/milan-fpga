# Round 7: the maintainer's setup and text delta (tsn-c-stack #45, lwSRP #23)

Heads: tsn-c-stack `1cb1ca4` (from `7d6b53c`), lwSRP `337a9ee` (from `1071df8`). No new campaign. Nothing under `src/`, `include/` or `tests/` changes.

## What changed, finding by finding

| Finding | Change |
|---|---|
| R974-6 F1 (C1: a stop during the first configure left the build failing with exit 3); the same defect in tsn-c-stack | `prepare` configures until a `.configured` stamp exists, written after `cmake` succeeds. CMake writes its cache before the build system, so the cache never showed a finished configure. |
| R973-6 F1, R974-6 F2 (C7: no log line for a setup stop) | C7 narrowed: the job log records a stop while libFuzzer runs; a stop during setup is reported on standard error only. No code. |
| C1 wording | C1 now covers a job that ends by itself or is stopped as C4 and C5 describe. C6 states the hard-kill limit: a SIGKILL reaching the build's processes, or a host failure, can leave an unfinished program; delete the build directory and the next job rebuilds it. |
| R973-6 F2 (tsn-c-stack importer says frames) | "records" in the module docstring, the `import_captures` docstring and the printed summary. |
| R973-6 RS1 (Stops pseudo-heading) | `### Stops` heading; the exit table links it. Applied to both repositories. |
| R973-6 RS2, R974-6 RS1 (C2's bare "and 3") | "and 3 for anything else". Both. |
| R973-6 RS3 (C3's second sentence) | "Either is a stop only when this run wrote no input; with an input, C2 gives 1 or 4." Both. |
| R973-6 RS4, R974-6 RS2/RS3 (comment widths, repeated set -m line) | Status-5 header line in R974-6 RS2's form; the Stops comment rewrapped as R974-6 RS2 gives it; the repeated set -m comment deleted. Both. |
| Documentation sentence limit | Two new contract sentences split to stay within 25 words (lwSRP's sentence check). Both. |

## Evidence (receipts/evidence-tsn.txt, receipts/evidence-lw.txt; the script is receipts/evidence.sh)

On fresh clones at the delta heads, never in the author trees. Per repository:

- SIGTERM the moment the first configure saved `CMakeCache.txt`, 8 tries: each stopped job exits 5, and each restart exits 0.
- SIGKILL of that configure right after its cache: the restart exits 0. Case R (a `Makefile` removed by hand) exits 3: not a job end, and not a finding.
- `timeout 3` during a fresh build (T1) and during the lock wait: 124, with "stopped by a signal during setup" on standard error; no log record, as C7 now says. Under `timeout` while libFuzzer runs: 124, and the log records the interruption.
- Classification with a stand-in libFuzzer: a crash input gives 1, a timeout input gives 4.
- Smoke: 12 concurrent 30 s jobs on one `FUZZ_WORK`, every harness: all exit 0.
- tsn-c-stack: `import_pcap.py --self-test` exits 0; the count probe prints "2 distinct control records written".
- lwSRP: `check_sentences.py`, `check_references.py` (and `--self-test`) and `check_links.py` give rc 0 at the final head.
