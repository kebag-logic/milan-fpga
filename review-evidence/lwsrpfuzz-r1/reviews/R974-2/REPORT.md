[R974] NEGATIVE - exact head 2b6672b0093bc0df00a1985467e9ccb067e59141

# R974-2 independent review: kebag-logic/lwSRP#24 / PR #23

- Exact head: `2b6672b0093bc0df00a1985467e9ccb067e59141`, tree `50c16ffb77fe14a09af46d8bfe2191502682cc20`. Both are verified in the isolated clone (`receipts/head-integrity.txt`).
- Source base: `e27b34c9231abaa862bdb73f807238b330aa4c51`. Previously reviewed head (R974-1): `ccec251c4c2b3d73e478b78a63fc9704409a276c`.
- Whole PR: 18 files, +1623 lines. Delta since ccec251: 6 commits, 17 files, +325/-81.
- Every change is under `fuzz/`, plus `doc/fuzzing.md`, five lines of `doc/tester.md` and a `CHANGELOG.md` entry. No file under `src/`, `tests/` or the root `CMakeLists.txt` changes. There are no submodules (0 gitlinks).
- All nine commit subjects are one line, with no body or trailer (CONTRIBUTING.md, Pull requests).

## Verdict

NEGATIVE. Three MINOR findings stay open at this head; all three are new in the delta:

- **F1.** The importer self-test claims to check "every rule above", but it misses 6 of 8 planted importer defects.
- **F2.** The job script's new exit classification calls a run a finding if any job writes into the shared artifact directory. A concurrent job's finding therefore turns an interrupted, clean job into exit 1.
- **F3.** The new one-port end-station option set left "three ports" statements in the driver and harness headers, the seed generator and the guide.

All seven R974-1 MINOR findings (F1 to F7) and the residue R1 are resolved at their cause. Conformance is CLEAN. The issue acceptance is met in substance: the harnesses, sanitizers, option sets, separate build, documentation, and one time-bounded restartable job per harness and option set. My own executions found no defect in the library.

## Scope reconstructed from the issue

Issue #24, the body only (the issue has no comments). There are no maintainer or manager scope decisions beyond the body. The acceptance:

1. Fuzz the MRPDU parser and the MSRP, MVRP and MMRP receive paths (IEEE 802.1Q-2018 10.8, 11.2, 35.2).
2. Under AddressSanitizer and UndefinedBehaviorSanitizer.
3. In both option sets.
4. Keep the harnesses out of the library build.
5. Document how to build, run and reproduce.
6. Give one restartable, time-bounded job per harness, so idle cores can run them.

Interface authorities read: `src/include/shish_lan/mrp.h:293-337` (transmit, retention, reclaim contracts), `src/include/shish_lan/mrp_pdu.h:110-136`, `src/core/mrp_mad.c:989-993` (leaveall_draw) and `:1150-1340` (retained-port refusals in join, leave, rx and reclaim), plus `doc/tester.md` "Test both Registrar profiles" and "Test the end-station switches".

## Prior public findings (R974-1 at ccec251), resolved at this head

I read these only after my own pass over the diff.

| ID | Status at 2b6672b | Evidence at cause |
| --- | --- | --- |
| F1 campaign omits configurations | RESOLVED | The PR body now states twelve configurations, 30 min each, five workers, 1.85 billion executions. The published totals have 12 lwSRP rows at 2b6672b, summing to 1,847,695,443 executions with every job rc=0. That is 60 lwSRP jobs plus 20 for the other repository: 80 status lines, 0 non-zero (`receipts/evidence-verification.txt`). |
| F2 option sets undefined, end-station uncovered | RESOLVED | `doc/fuzzing.md:28-40` defines default, milan-scale and end-station, with reasons. `fuzz/run_job.sh:51-56` and `fuzz/fuzz-jobs.txt:14-17` add end-station. `fuzz/CMakeLists.txt:35-37,54-56` passes the five switches. I built all three and ran 30 s smokes of all twelve lines: every one rc=0, 0 artifacts (`receipts/smoke-12-jobs.txt`). |
| F3 seeding by directory existence | RESOLVED | `fuzz/run_job.sh:73-94`: a stamp is written only after make_seeds succeeds, seeds are merged by name on every start, and nullglob tolerates a harness with no seeds. The author's case A/B/C probe is published. The new classification code in the same commit is my F2. |
| F4 importer S-tag, name collision, short file | RESOLVED | `fuzz/import_pcap.py:38,76-77` strips stacked 0x8100/0x88A8. `:101` puts the application in the name. `:52-53` refuses a short file. My mutants `ctag-not-stripped` and `msrp-written-as-mvrp` are killed by the self-test. The self-test's remaining gaps are my F1. |
| F5 doc gaps (minimize, timeouts, deps, 10.12) | RESOLVED | `doc/fuzzing.md:58-61` lists the dependencies. `:19-20` cites 10.12. `:107-115,130-132` covers exit statuses and timeout triage. `:126-127` uses `-exact_artifact_path`. With my planted crash, replay gave rc=77 and minimize rc=0 (397 → 84 octets), and 0 files appeared in the tree (`receipts/plant-retained-join.txt`). |
| F6 dictionary three_in_mt_mt | RESOLVED | `fuzz/mrpdu.dict:17` is `\x64` = (2·6+4)·6+4 = 100. The other ThreePacked tokens recomputed: 0x88, 0xac, 0xd0 are correct. |
| F7 readability (a)-(e) | RESOLVED | (a) `fuzz/mrp_driver.c:20-23` matches `leaveall_draw` (1001-1499 cs). (b) `:137-139` explains the unreachable default. (c) `fuzz/fuzz_record.h:10-12` and `mrp_driver.c:120-121` state the weighting. I checked it: 16 mod 11 gives ops 0-4 two values each, and 16 mod 3 gives port 0 six values. (d) `fuzz/CMakeLists.txt:27-34` reads the root line and refuses anything but exactly one line; the author's refusal probe is published. (e) All 16 new files name kebag-logic/lwSRP#24. |
| R1 unlinked references | RESOLVED | `doc/fuzzing.md:5` and `:78` are linked. The local doc checks pass (`receipts/doc-checks.txt`). |
| S1, S3, S4, S5 | ADOPTED | S1: `mrp_driver.c:106-107`, and my plant shows it fires. S3: `.n_types` element counts. S4: `run_job.sh:63`. S5: importer `:66-68`. |
| S2 record decoder | NOT ADOPTED, still a suggestion | `doc/fuzzing.md:133` still says "Decode the records" with no tool. It is carried as S2 below. |

## Findings

### F1 MINOR: the importer self-test claims to check every rule, but misses six of eight planted defects

- **Lenses:** Tests, Docs.
- **Location:** `fuzz/import_pcap.py:18` ("--self-test imports synthetic captures and checks every rule above"), `fuzz/import_pcap.py:139-155`, `doc/fuzzing.md:83`.
- **Evidence:** `scripts/importer_selftest_mutants.sh` → `receipts/importer-selftest-mutants.txt`. The unmutated self-test passes. These mutants SURVIVE: nanosecond magic dropped, Ethernet link type unchecked, deduplication removed, receive-record operation octet wrong, receive-record length wrong, and mrpdu application octet wrong. Only the two mutants that change a file name are killed. The self-test compares seed file names, never file contents. It uses only the microsecond magic, never a non-Ethernet link type, and never a truncated record header (`:61-63`).
- **Impact:** the committed check would pass an importer that writes every seed with the wrong application octet or a corrupt record header. That is the importer's core output. The docstring and guide promise more than the test checks.
- **Required outcome:** make the self-test assert seed contents: record operation, length and payload, and the mrpdu application octet. Add nanosecond and both byte-order magics, a non-Ethernet link-type refusal, a duplicate PDU and a non-MRP EtherType, and a truncated record header. Alternatively, narrow `:18` and `doc/fuzzing.md:83` to the rules actually checked.
- **Verification:** rerun `scripts/importer_selftest_mutants.sh CHECKOUT WORKDIR`. Every mutant must be KILLED, or the claim must list only the killed rules.

### F2 MINOR: a concurrent job's artifact turns a clean, interrupted job into a "finding"

- **Lenses:** Robustness, Docs, RTL (implementation lens; there is no HDL in this repository).
- **Location:** `fuzz/run_job.sh:102-123`, mainly `:116-118`. Claims at `fuzz/run_job.sh:20-22` ("any number of jobs may run at once"), `doc/fuzzing.md:95` ("concurrent jobs are safe") and `doc/fuzzing.md:119-120` ("The job log names the sanitizer report").
- **Evidence:** the script classifies a non-zero libFuzzer exit by any `crash-|leak-|oom-` file in the shared `FUZZ_WORK/artifacts/BUILD-HARNESS/` that is newer than this run's marker. Jobs of the same option set and harness share that directory, and the author's campaign ran five at once. `scripts/runjob_shared_artifact_probe.sh` → `receipts/runjob-shared-artifact-probe.txt` stops two clean jobs with SIGTERM (libFuzzer exits 72):
  - The control job exits 3, as documented.
  - The second job exits 1, because a crash-named file appeared in its shared directory while it ran. Its log holds 0 sanitizer or invariant reports.
- **Impact:** an operator gets a "finding" status from a job whose own log has no report. A real finding can also be attributed to the wrong seed and log. That breaks the exit-status table (`doc/fuzzing.md:107-113`) exactly in the concurrent use the job list is for.
- **Required outcome:** attribute artifacts to this run only. Either parse this run's own "Test unit written to" lines from its log section, or give each job its own artifact prefix, for example `artifacts/BUILD-HARNESS/SEED-`, and update the reproduce paths in `doc/fuzzing.md:119-127`. Alternatively, document the limitation and drop "concurrent jobs are safe".
- **Verification:** rerun the probe script. Both jobs must exit 3, and a job with a real artifact must still exit 1.

### F3 MINOR: "three ports" statements are stale for the new one-port end-station option set

- **Lenses:** Docs, RTL (implementation lens: source comments under the owner's pristine rule).
- **Location:**
  - `fuzz/mrp_driver.h:5-6` ("creates one application with three configured ports").
  - `fuzz/fuzz_msrp.c:6-7`, `fuzz/fuzz_mvrp.c:6-7` and `fuzz/fuzz_mmrp.c:6-7` ("a three-port ... application").
  - `fuzz/make_seeds.c:124` ("Every kept PDU in order on port 1"). With MRP_FUZZ_PORTS=1, the port nibble 1 is taken modulo 1, so the exchange seed plays on port 0.
  - `doc/fuzzing.md:15` (MSRP "propagation between ports"). That does not run with one port.
- **Authority:** the delta itself: `fuzz/CMakeLists.txt:55` defines `MRP_FUZZ_PORTS=1u` for end-station, and `fuzz/mrp_driver.h:28-33` documents that. The owner pristine rule (2026-11-29) says comments must state behaviour exactly.
- **Impact:** a reader of any harness header, or of the guide's harness table, is told the end-station harnesses exercise three ports and cross-port propagation, which they do not. A reviewer has to re-derive the port count from the build definition.
- **Required outcome:** state the build-dependent count in each place, for example "three ports (one in the end-station option set)". Say the exchange seed plays on port 1, or on port 0 when the build has one port. Qualify the propagation cell in `doc/fuzzing.md:15`.
- **Verification:** read the diff, and run `grep -rn "three" fuzz/*.c fuzz/*.h doc/fuzzing.md`.

### RESIDUE (wording only; does not affect the verdict)

- **RS1** `doc/fuzzing.md:39`: "the switches that the base revision brought to the receive path". "Base revision" is undefined. Exact fix: "the [switches](integrator.md#port-platform-services) that [pull request 22](https://github.com/kebag-logic/lwSRP/pull/22) added to the receive path."
- **RS2** `fuzz/import_pcap.py:10-11`: "The Ethernet addresses and every IEEE 802.1Q C-tag (0x8100) or S-tag (0x88A8), stacked or not, are dropped" has subject-verb disagreement. Exact fix: "The Ethernet addresses are dropped, and so is every IEEE 802.1Q C-tag (0x8100) or S-tag (0x88A8), stacked or not,".
- **RS3** PR #23 body, second bullet: "MSRP (Talker, Listener and Domain on three ports)". Exact fix: "MSRP (Talker, Listener and Domain on three ports, or one in the end-station option set)".

### Suggestions (do not affect the verdict)

- **S1** `fuzz/run_job.sh:81-82` says every build writes the same seeds, so one stamp serves all three. I verified this holds at this head: the three builds' make_seeds outputs are byte-identical, 23 files (`receipts/seed-identity-probe.txt`). Nothing keeps it true if a future option changes the encoder. Consider one stamp per build, or a comment naming why the seed PDUs are option-independent.
- **S2** (carried from R974-1 S2) `doc/fuzzing.md:133`: provide a small record decoder for "Decode the records".
- **S3** (pre-delta code) `fuzz/make_seeds.c:12` promises to name the path on a write failure, but `put_record` (`:119`) prints no path. Pass the path through, or narrow the header.
- **S4** (pre-delta code) `fuzz/fuzz_mrpdu.c:54-59`: `on_leaveall` could check `attr_len(attr_type) != 0`, matching `on_attr` at `:50`.
- **S5** (evidence, not the PR) the author's review-ready page cites `receipts/round2/...` paths and a `campaign-job-logs.tar.zst`. Neither is in the published evidence tree or its MANIFEST.json, where the receipts sit under `author-r2/receipts/`. Correct the pointers or publish the archive.

## Evidence I executed (receipts under `receipts/`, scripts under `scripts/`)

- **Builds:** all three option sets, Clang 23 with libFuzzer, ASan+UBSan, `-Werror`: rc=0.
- **`smoke-12-jobs.txt`:** every `fuzz/fuzz-jobs.txt` line through the committed `fuzz/run_job.sh`, 30 s each, twelve at once. All rc=0, 0 artifacts, 44k to 336k runs per job.
- **`plant-retained-join.txt`:** I removed `mrp_mad_join`'s retained-port refusal in an exported copy. The delta's new driver check aborts (rc=77, "a port holding a refused PDU refuses local declarations"). Replay and minimize then work as documented, with nothing written into the tree.
- **`seed-identity-probe.txt`:** make_seeds output is byte-identical across the three option sets.
- **`importer-selftest-mutants.txt`:** F1.
- **`runjob-shared-artifact-probe.txt`:** F2.
- **`doc-checks.txt`:** sentences (1414, 0 over the limit), references (0 unlinked) and local links (476, 0 failures). External links were not requested.
- **`evidence-verification.txt`:** the 19 downloaded published receipts match their `published_sha256` in the evidence MANIFEST.json. It also records the campaign arithmetic and statuses, the evidence commit's signature state, and the hosted check count.
- **Spot-checked author receipts (published, hash-matched):**
  - `gates-lwsrp/gates.txt`: 19 checks rc=0 at 2b6672b. The unit log ends "27348 passes".
  - `lwSRP/option-sets.txt`, `mutants.txt`, `pcap-probe.txt`, `runjob-probe.txt`, `minimize-check.txt` and `plant-declaration-on-retained-port.txt`.
- **`head-integrity.txt`:** after all probes, the clone is at exact head. 0 tracked changes, 0 untracked or ignored files, index listing equal to the HEAD tree listing (modes and blobs), 0 gitlinks, fsck clean.

## Reviewer-owned ledger

| Lens | Verdict | Examined artifacts | Covering round | Exact head |
| --- | --- | --- | --- | --- |
| Conformance | CLEAN | Issue #24 acceptance items 1-6. Clause citations: 10.8, 10.12, 11.2, 35.2, Table 10-2, Table 10-7. Dictionary values recomputed. Retention contract against `mrp.h:304-306` and `mrp_mad.c` refusals. Option-set definitions against `doc/tester.md`. | R974-2 | 2b6672b0093bc0df00a1985467e9ccb067e59141 |
| RTL (implementation; no HDL in repository) | UNCLEAN (F2, F3) | `fuzz/*.c`, `fuzz/*.h`, `fuzz/CMakeLists.txt`, `fuzz/run_job.sh`, `fuzz/import_pcap.py`: readability, naming, dead code, why-comments and headers | R974-2 | 2b6672b0093bc0df00a1985467e9ccb067e59141 |
| Robustness | UNCLEAN (F2) | `run_job.sh` locking, seeding, stamp and exit classification (probed). Importer error paths. Allocation-failure injection and leak check. Exact-length PDU copies. | R974-2 | 2b6672b0093bc0df00a1985467e9ccb067e59141 |
| Tests | UNCLEAN (F1) | Importer self-test (8 mutants). Driver retained-declaration check (plant). Twelve-configuration smoke. Published campaign totals and statuses. Author mutant and probe receipts. | R974-2 | 2b6672b0093bc0df00a1985467e9ccb067e59141 |
| Docs | UNCLEAN (F1, F2, F3; RS1-RS3 residue) | `doc/fuzzing.md`, `doc/tester.md` section, `CHANGELOG.md`, script and harness headers, PR body, repository doc checks | R974-2 | 2b6672b0093bc0df00a1985467e9ccb067e59141 |

## Real limits

- No manager source bank runs at this head, and I claim or infer none. Source-head execution evidence is the author's published gate receipts plus my own focused probes above.
- No hosted CI exists for this repository at this head: 0 check runs and 0 statuses. There is no hosted evidence to separate executed jobs from skipped ones.
- The published evidence commit (milan-fpga dc377ee) is unsigned. Its integrity rests on MANIFEST.json hashes, which match for every file I downloaded. The manifest itself is not signed.
- The campaign job logs are not published (S5). The campaign claim rests on the totals and the per-job status receipt.
- My fuzzing is 30 s smokes and one plant, not a campaign. External links were not checked. Physical calibration was NOT RUN, and nothing here is hardware evidence.
- The library unit and scenario suites were not rerun by me. The delta changes no library, test or root build file, and the author's gate receipts at this head report them passing.

## Pending manager duties

- Validate the current-dev merge candidate (builder and native banks) at the merge turn and link its receipts. The source base is e27b34c; live dev is c4c59cfd12b757ed673029d3ec71741966092d7e.
- Carry RS1-RS3 to the residue checklist. RS3 is the PR body.
- Obtain the second independent review. Own hosted/act acceptance.
- Correct or complete the evidence pointers in S5.

R974-2 FINISHED
