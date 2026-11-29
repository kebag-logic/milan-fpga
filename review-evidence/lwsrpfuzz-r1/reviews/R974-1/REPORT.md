[R974] NEGATIVE - exact head ccec251c4c2b3d73e478b78a63fc9704409a276c

# R974-1 independent review: kebag-logic/lwSRP#24 / PR #23

- Exact head: `ccec251c4c2b3d73e478b78a63fc9704409a276c`, tree `8248be4e0d30481c7ae1f5e2d4fef2429bec296b`. I verified both in the isolated clone.
- Source base: `e27b34c9231abaa862bdb73f807238b330aa4c51`. Delta: 17 files, +1379 lines. Every change is under `fuzz/`, plus `doc/fuzzing.md` and five lines in `doc/tester.md`. No file under `src/`, `tests/` or the root `CMakeLists.txt` changes.
- Review start: https://github.com/kebag-logic/lwSRP/pull/23#issuecomment-7262115078

## Verdict

NEGATIVE. There are seven open MINOR findings and no BLOCKER or MAJOR.

The harnesses themselves are sound:
- They build warning-free in the default, milan-scale and end-station configurations.
- Every one of five planted library defects was caught by its check in under 90 s.
- A 12-process reviewer campaign of 240 s each found nothing.
- The library build is untouched.

The open findings are in the evidence claim, the option-set scope documentation, the job script's seeding, the capture importer, the documentation's run/reproduce steps, one wrong dictionary value, and source readability and traceability under the owner's pristine rule.

## Scope reconstructed from the issue

The issue body is the only acceptance text. The issue has no comments, and the PR has no maintainer scope decision. It requires:

1. Fuzz the MRPDU parser and the MSRP, MVRP and MMRP receive paths (IEEE 802.1Q-2018 10.8, 11.2, 35.2).
2. Use AddressSanitizer and UndefinedBehaviorSanitizer.
3. Run "in both option sets".
4. Keep the harnesses out of the library build.
5. Document how to build, run and reproduce.
6. Provide one restartable, time-bounded job per harness, so idle cores can run them.

The repository has no AGENTS.md. CONTRIBUTING.md supplies the coding, documentation and commit rules I applied. The interface authorities are `src/include/shish_lan/mrp.h`, `mrp_pdu.h`, `msrp.h`, `mvrp.h` and `mmrp.h`. The option authorities are the root `CMakeLists.txt`, `doc/integrator.md` and `doc/tester.md`.

## Prior public findings

PR #23 has no reviews and no inline review comments. Its only comment is the review-start notice. Issue #24 has no comments. There is no prior public finding to resolve or retain.

## Findings

### F1 MINOR: the PR's "30 minutes per configuration" campaign claim omits two of the eight configurations

- **Lenses:** Tests, Docs.
- **Location:** the PR #23 body ("First campaign: 30 minutes per configuration, all concurrently. No crash, …"), and the published evidence `review-evidence/lwsrpfuzz-r1/author/receipts/campaign-totals.txt` (milan-fpga @ babdb161).
- **Evidence:**
  - The totals list six lwSRP rows: default mmrp, mrpdu, msrp and mvrp, plus milan-scale msrp and mvrp. There is no `milan-scale-mrpdu` and no `milan-scale-mmrp`, although `fuzz/fuzz-jobs.txt:9` and `:12` define both.
  - The coverage receipts likewise have no milan-scale mrpdu or mmrp entry.
  - For those two configurations, the only author execution is the 30 s line in `jobs-file-check.txt`.
  - The author's FINDINGS.md row N4 says "run_job.sh now uses `-timeout=25`". So the campaign ran an earlier job script than the one at this head, and the PR does not say so.
  - No campaign job log or artifact list is published; only totals are.
- **Impact:** the PR states a measurement that does not hold for two of the configurations it defines. My own 240 s clean runs of both (receipts below) are reviewer context, not the claimed 30-minute campaign.
- **Required outcome:** either run `milan-scale-mrpdu` and `milan-scale-mmrp` for the stated duration with the head job script and publish their totals, or correct the PR text to list the configurations and the script revision actually run.
- **Verification:** the published totals contain eight lwSRP rows, or the PR text matches the six rows.

### F2 MINOR: "both option sets" is never defined, and the end-station switches that change the receive path are not covered or excluded

- **Lenses:** Conformance (issue scope), Tests, Docs.
- **Location:** `fuzz/run_job.sh:33-37`, `fuzz/fuzz-jobs.txt:5-12`, `doc/fuzzing.md:52-53`, `fuzz/CMakeLists.txt:20-22`.
- **Authority:**
  - The issue requires "in both option sets".
  - The base commit e27b34c adds receive-path build switches. Per `doc/integrator.md:97-101` and `doc/tester.md:229-235`, these are LWSRP_ONE_PORT_MAP, LWSRP_LEAN_VALIDATE, LWSRP_RAPID_REPLACE, LWSRP_LEAN_COPY and LWSRP_LEAN_TX.
  - LWSRP_LEAN_VALIDATE changes `parse_pass` itself (`src/core/mrp_pdu.c:208`).
  - The repository's own term for the two Milan settings is "both profiles" (`doc/tester.md:68`).
- **What the PR does:** it fuzzes "default" (all off) and "milan-scale" (LWSRP_MILAN and LWSRP_SCALE on).
  - `doc/fuzzing.md` never says which two option sets the issue meant, or why these two were chosen.
  - It does not mention the end-station switches at all.
  - No job covers them.
- **Reviewer probe:** the end-station configuration (LWSRP_SCALE plus all five switches, the same flags as `doc/tester.md:234`) builds warning-free. All four harnesses then ran 240 s each with no finding (`receipts/build-endstation-probe.log`, `receipts/campaign.txt`, `receipts/campaign-logs/endstation-*.log`). So the gap is documentation and job coverage, not a defect found in the code.
- **Impact:** a reader cannot tell whether the issue's option-set acceptance is met. The one switch that alters the parser under test is unfuzzed, and nothing says so.
- **Required outcome:** `doc/fuzzing.md` must define the two option sets and the reason for choosing them. Then one of two things:
  - add an end-station build variant to `fuzz/run_job.sh` and `fuzz/fuzz-jobs.txt` (recommended, because LWSRP_LEAN_VALIDATE alters `parse_pass`); or
  - state explicitly that the end-station switches are out of this issue's scope, recorded as a maintainer decision.
- **Verification:** the doc text, plus a job-list line and a clean run for any added variant.

### F3 MINOR: the job script decides "seeded" from a directory's existence and a corpus's emptiness, so imported seeds break or skip seeding

- **Lenses:** Robustness, Docs.
- **Location:** `fuzz/run_job.sh:56-61`, `doc/fuzzing.md:58-63` and `:69`.
- **Evidence (`receipts/runjob-probe.txt`, produced by `probes/runjob_probe.sh`):**
  - **Case A (capture imported before the first job, on a fresh FUZZ_WORK):**
    - `import_pcap.py --out "$FUZZ_WORK/seeds"` creates the seeds directory, so `make_seeds` never runs.
    - `run_job.sh mvrp` exits 0, but its corpus holds no generated seed.
    - `run_job.sh mmrp` exits 1 with `cp: cannot stat '.../seeds/mmrp/*'`. The capture had no MMRP frame.
  - **Case B (one job, then an import, then a second job):** the imported seed never reaches the corpus, because the corpus is copied only when empty (`:59`). Nothing reports this.
- **Doc claim:** "It builds and seeds FUZZ_WORK on first use" (`:69`), with the importer presented as adding seeds (`:58`). The doc never says that an import must follow `make_seeds` and precede the first job of every harness and build.
- **Impact:** an operator following the doc can start jobs that fail outright, or that silently run without the generated or imported seeds.
- **Required outcome:**
  - Mark seeding complete with a stamp written only after `make_seeds` succeeds.
  - Merge new seeds into an existing corpus on each start (for example `cp -n`).
  - Tolerate a harness with no seeds.
  - Document the import order.
- **Verification:** rerun `probes/runjob_probe.sh`. Case A must exit 0 for every harness with generated seeds present. In case B the imported seed must reach the corpus.

### F4 MINOR: the capture importer drops S-tagged frames that its own text says it handles, overwrites colliding parser seeds, and dumps a traceback on short files

- **Lenses:** Robustness, Docs, Tests.
- **Location:** `fuzz/import_pcap.py:9`, `:29`, `:42`, `:54`, `:80-82`; `doc/fuzzing.md:59`.
- **Evidence (`receipts/pcap-probe.txt`, produced by `probes/pcap_probe.py` on synthetic captures built from the generator's own PDUs):**
  - **S-tag:** an MMRP frame behind an 802.1Q S-tag (EtherType 0x88A8) is dropped without a message. The docstring says "any 802.1Q tag … are dropped", and the doc says "VLAN tags"; only 0x8100 is stripped.
  - **Name collision:** one PDU seen under two MRP EtherTypes produces one `mrpdu/capture-<hash>` file, because the second write overwrites the first. Meanwhile the script prints "2 distinct MRPDUs written".
  - **Short file:** a file shorter than a pcap header ends in a raw `struct.error` traceback rather than the clean refusal that pcapng gets.
  - The importer has no test.
- **Impact:** seeds are lost silently, the printed count is wrong, and the stated behaviour does not match the script.
- **Required outcome:**
  - Strip 0x88A8 (and stacked) tags, or narrow the docstring and doc to C-VLAN 0x8100 tags.
  - Include the application in the `mrpdu` seed name.
  - Refuse short or truncated headers with a message.
- **Verification:** rerun `probes/pcap_probe.py`. The S-tag case writes an `mmrp` seed. The two-EtherType case writes two `mrpdu` files. The short-header case exits non-zero with one message line.

### F5 MINOR: `doc/fuzzing.md` gaps in its build, run and reproduce steps

- **Lenses:** Docs, Robustness, Conformance (part d).
- **Location:** `doc/fuzzing.md:42`, `:18`, `:78-89`; `fuzz/run_job.sh:65-67`.
- **(a) Minimize command writes into the checkout.** The minimize command at `:89`, run from the repository root as `:44` instructs, writes `minimized-from-*` files into the checkout. The probe found 17 untracked files in a disposable export (`receipts/minimize-into-checkout.txt`). This contradicts `:43`, "a writable scratch directory outside the checkout".
- **(b) No timeout triage.** Load-induced timeouts end a job non-zero with a `timeout-*` artifact. The author's own campaign had 51 of them, all triaged as host load (FINDINGS N4). Yet the doc says a non-zero exit is a finding (`:78`, `:82`) and gives no triage step for `timeout-`/`oom-` artifacts. The guidance in the handoff that these are expected noise is not in the committed doc.
- **(c) Missing dependencies.** The doc does not list `flock` (util-linux), Bash or Python 3, all of which the job script and importer need.
- **(d) Incomplete clause list.** The clause sentence (`:18`) omits MMRP's attribute encoding clause (802.1Q-2018 10.12, which `fuzz/fuzz_mmrp.c:4` cites), although the table above it includes MMRP.
- **Impact:** following the reproduce steps litters the checkout. Operators of the job list have no rule to tell load timeouts from findings. The clause claim is incomplete.
- **Required outcome:**
  - Direct minimize output under FUZZ_WORK (`-exact_artifact_path` or `-artifact_prefix`).
  - Document how to triage `timeout-`/`oom-`/`slow-unit-` artifacts (replay alone).
  - List the dependencies.
  - Add 10.12 for MMRP.
- **Verification:** rerun the doc command from a clean root and confirm no untracked file appears; read the doc.

### F6 MINOR: dictionary token `three_in_mt_mt` holds the wrong ThreePackedEvents value

- **Lenses:** Tests, Conformance.
- **Location:** `fuzz/mrpdu.dict:16`.
- **Authority:** 802.1Q-2018 10.8.2.10.1, where ThreePackedEvents = e1·36 + e2·6 + e3, with New=0, JoinIn=1, In=2, JoinMt=3, Mt=4, Lv=5. The library's own `mrp_three_unpack` (`src/include/shish_lan/mrp_pdu.h:64-69`) uses the same packing.
- **Evidence (`receipts/dict-check.txt`):** `"\x76"` decodes to JoinMt, JoinIn, Mt. "In, Mt, Mt" is `"\x64"`. The other seven ThreePacked tokens and the FourPacked, header and length tokens decode as their names and comments state.
- **Impact:** the dictionary never offers the In event in the first slot, which its comment at `:13` says it does. This is a wrong test-input value, not just a wording slip.
- **Required outcome:** `three_in_mt_mt="\x64"`.
- **Verification:** decode with the receipt's formula, or with `mrp_three_unpack`.

### F7 MINOR: source readability and traceability (owner pristine and comment rules)

- **Lenses:** RTL (applied as the implementation lens; the delta has no HDL), Docs.
- **(a) Inaccurate LeaveAll comment.** `fuzz/mrp_driver.c:19-21` says one TICK record "can reach the LeaveAll period". One record advances at most 256·4 = 1024 cs. The LeaveAll timer is drawn from 1001 to 1499 cs (`src/core/mrp_mad.c:989-993`), so a single record fires LeaveAll only for draws of 1024 cs or less. The comment overstates what one record does.
- **(b) Unexplained `default:`.** `fuzz/mrp_driver.c:129-130` merges an unreachable `default:` with `MRP_FUZZ_OP_CAPACITY`, with no why-comment. The selector is taken modulo `MRP_FUZZ_OP_COUNT` at `:118`, so `default:` can never run.
- **(c) Undocumented weighting.** `fuzz/mrp_driver.c:115-118`, `fuzz/fuzz_record.h:8-10` and `fuzz/mrp_driver.h:30` describe the selection only as "modulo the count". A nibble modulo 11 gives the operations RX through DECLARE twice the weight of the others, and modulo 3 gives port 0 six of the 16 values. The weighting itself is fine; its absence from the description adds cognitive load for a reader tuning or decoding inputs.
- **(d) Duplicated option set.** `fuzz/CMakeLists.txt:22` copies `LWSRP_SCALE_DEFINITIONS` from the root `CMakeLists.txt:5`. Its comment at `:9-10` says the options are "the same" as the library build's, but nothing keeps the copies in step. They are identical today. A future change to the root set would silently make the fuzz build test a different set.
- **(e) No issue reference.** None of the 16 new files' header comments names the issue that defined their scope (kebag-logic/lwSRP#24). The owner rule says comments state behaviour and reason with issue and requirement IDs. The existing sources follow it (for example `src/core/mrp_mad.c:29`, `:65`). The new headers cite clauses only.
- **Impact:** a human reviewer has to re-derive behaviour that the comments misstate or leave out, and configuration drift goes undetected.
- **Required outcome:**
  - Correct (a).
  - Comment or remove the unreachable label (b).
  - State the weighting (c).
  - Derive the scale definitions from one source, or add a configure-time equality check with a comment naming the root line (d).
  - Add the issue ID to the new file headers (e).
- **Verification:** read the diff; for (d), a configure-time check fails when the two sets differ.

### R1 RESIDUE: unlinked tool and format references in `doc/fuzzing.md`

- **Location:** `doc/fuzzing.md:5` and `:58`.
- **Authority:** CONTRIBUTING.md, "Make every standard, file, function, issue, and tool reference a link." The automated reference checker does not flag these.
- **Exact fix:**
  - Line 5: link "AddressSanitizer" to https://clang.llvm.org/docs/AddressSanitizer.html and "UndefinedBehaviorSanitizer" to https://clang.llvm.org/docs/UndefinedBehaviorSanitizer.html.
  - Line 58: link "classic pcap files" to https://www.tcpdump.org/manpages/pcap-savefile.5.html.

### Suggestions (do not affect the verdict)

- **S1** `fuzz/mrp_driver.c:93-103`: also check the other half of `src/include/shish_lan/mrp.h:305-306`, that local declarations on a retained port are refused.
- **S2** `doc/fuzzing.md:92`: provide a small record decoder ("Decode the records") so a finding can be turned into a unit test without decoding by hand.
- **S3** `fuzz/fuzz_msrp.c:139`, `fuzz_mvrp.c:68`, `fuzz_mmrp.c:65`: write `.n_types` as an element count, not `sizeof types`, which is right only because the elements are `uint8_t`.
- **S4** `fuzz/run_job.sh:39`: refuse a FUZZ_WORK inside the checkout, which the doc forbids.
- **S5** `fuzz/import_pcap.py:45-48`: report a truncated last record instead of writing a short PDU silently.

## Evidence I executed

All runs used the exact head, either in the isolated clone or in `git archive HEAD` exports, with host Clang 23.1.5 and CMake 4.5.0. Scripts are under `probes/` and raw receipts under `receipts/`.

| Run | Result | Receipt |
| --- | --- | --- |
| Fuzz build, default / milan-scale / end-station (SCALE plus five switches) | rc 0 each, 0 warnings under `-Werror` | `receipts/build-*.log`, `.rc` |
| Fuzz configure with GCC | refused, rc 1, message names Clang | `receipts/build-gcc-refusal.log` |
| Five planted library defects (`probes/mutants.sh`, 180 s cap, from the PR's seeds) | 5/5 detected in under 90 s, each by its expected check: ASan heap-buffer-overflow (parser over-read), "a rejected MRPDU delivers nothing", "a port holding a refused PDU refuses receive", "destroy frees every allocation", "sent MRPDU fits its buffer" | `receipts/mutants.txt`, `receipts/mutant-*.log` |
| Doc reproduce steps on two mutant crashes | replay reproduces, minimize shrinks (403→240 and 10→7 octets), the same input passes on the head build | `receipts/reproduce-probe.txt` |
| Reviewer campaign (`probes/campaign.sh`): all eight `fuzz-jobs.txt` lines through the PR's own `run_job.sh`, started at once on an empty FUZZ_WORK, plus four end-station harnesses, 240 s each, 12 concurrent processes | 12/12 rc 0, no artifact, about 10.4 M executions in total; the concurrent first-use build and lock worked | `receipts/campaign.txt`, `receipts/campaign-logs/` |
| Seeds from the default, milan-scale and end-station `make_seeds` | byte-identical (23 files each); they contain LeaveAll and Lv vectors as `make_seeds.c` states | `receipts/seed-compare.txt` |
| Job-script argument checks, import order, SIGTERM restart (`probes/runjob_probe.sh`) | bad arguments give rc 2 with no FUZZ_WORK created; restart keeps the corpus; F3 cases A and B reproduced | `receipts/runjob-probe.txt` |
| Importer probes (`probes/pcap_probe.py`) | little-endian µs, big-endian ns and C-tag handled; pcapng refused; F4 cases reproduced | `receipts/pcap-probe.txt` |
| Dictionary decode | F6 | `receipts/dict-check.txt` |
| Doc checks: sentences, references, reference self-test, local links | rc 0 each; 462 local links, 0 failures | `receipts/doc-checks.log`, `receipts/doc-links-local.log` |
| Library unit suite (default and Milan) | NOT RUN: the cgreen headers and library are not installed on this host (configure rc 1) | `receipts/lib-*-ctest.log` |
| Clone integrity after all probes | HEAD, tree and index match; 90/90 tracked blobs byte-equal with the expected modes; no untracked or ignored files; no gitlinks exist in this repository | `receipts/clone-integrity.txt` |

## Reviewer-owned ledger

| Lens | State | Examined artifacts | Covering round | Exact head |
| --- | --- | --- | --- | --- |
| Conformance | UNCLEAN (F2, F5d, F6) | the issue's acceptance; the clauses cited in every harness header; the parser, MVRP, MSRP and MMRP decoder contracts; the dictionary tokens against 10.8.2.10 packing; the option authorities | R974-1 | ccec251c4c2b3d73e478b78a63fc9704409a276c |
| RTL (implementation: C, CMake, shell, Python) | UNCLEAN (F7) | `fuzz/*.c`, `*.h`, `CMakeLists.txt`, `run_job.sh`, `import_pcap.py`; CONTRIBUTING brace, enum and commit rules (met); delta scan for lane labels, rounds and review IDs (none) | R974-1 | ccec251c4c2b3d73e478b78a63fc9704409a276c |
| Robustness | UNCLEAN (F3, F4, F5a, F5b) | job-script locking, restart, arguments and seeding; importer edge cases; reproduce-step side effects; allocation-failure injection reach | R974-1 | ccec251c4c2b3d73e478b78a63fc9704409a276c |
| Tests | UNCLEAN (F1, F2, F4, F6) | five-mutant detection; 12-process campaign in three configurations; seed content; published author totals, coverage and timeout receipts | R974-1 | ccec251c4c2b3d73e478b78a63fc9704409a276c |
| Docs | UNCLEAN (F1, F2, F3, F4, F5, F7; R1 residue) | `doc/fuzzing.md`, `doc/tester.md` delta, file headers, PR body; doc checkers | R974-1 | ccec251c4c2b3d73e478b78a63fc9704409a276c |

## Real limits

- I did not run the library unit and scenario suites: cgreen is absent on this host. The delta changes no library, test or root build file, and the library build does not include `fuzz/`. The author's published gate receipts (`gates-lwsrp/gates.txt`) report both Milan settings green at this head. That is author evidence, not reviewer execution.
- My campaign was 240 s per configuration on a shared host. It shows the harnesses run and find nothing in that time. It is not a long campaign and not proof of absence.
- The author's campaign logs and artifacts are not published, so I could not check the "no crash" claim beyond the totals file.
- No hosted check runs or statuses exist for this head (0 check runs; combined status "pending" with 0 contexts). No hosted job was executed or skipped for this head.
- I ran no manager source bank, and none exists at this head. I make no hardware or physical-calibration claim: physical calibration was NOT RUN.
- Coverage: I did not measure line coverage. The author's coverage receipts cover six of the eight configurations.

## Pending manager duties

- Build and validate the current-dev merge candidate (source base `e27b34c9231abaa862bdb73f807238b330aa4c51`, live dev `c4c59cfd12b757ed673029d3ec71741966092d7e`) with the builder and native banks at the merge turn, and link those receipts on the PR.
- Own hosted and act acceptance.
- Carry R1 to the residue checklist.
- Decide or record the meaning of "both option sets" (F2).
- Route the author's two untriaged library observations, which are outside this delta: MMRP service-requirement vector increment, and the MSRP AttributeListLength clamp at `src/core/mrp_pdu.c:157`. Track them separately; they are not findings against this PR.

R974-1 FINISHED
