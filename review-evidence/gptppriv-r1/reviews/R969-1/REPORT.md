[R969] NEGATIVE - exact head e3fde4489655b1f7771cdfdf114485d237a86b75

# R969-1 independent review: Mister-M-alt/FPGA-gPTP PR #115 for kebag-logic/milan-fpga#1028

- Exact head: `e3fde4489655b1f7771cdfdf114485d237a86b75`, tree `afb96c9d00d01dd98109b6e11321e2440dc48ff8` (verified in the isolated clone).
- Source base: `5ab111e376d53a7a96d7bed117ba327da93c41b6`. The delta is one commit and one line in one file: `docs/history/v1/BENCH_FIRSTLIGHT.md:21`, blob `da46382` -> `9058ade`, mode 100644 kept.
- Review start: PR #115 issue comment 7247353027.
- Role: internal independent reviewer with cleared context. No source edit, commit, push or GitHub write was made.

## Scope reconstructed from the issue

Issue #1028 task: replace the names of specific bench hardware and hosts (the capture tap's product, bench host names, the AVB switch, private addresses, a debug-probe serial) with neutral wording, "on `dev-soft-core`, on `dev` and in FPGA-gPTP". Frozen acceptance:

1. No bench-specific name in the touched files' current content.
2. No behaviour change: shipping ELFs and generated outputs are byte-identical, and every touched tool's self-test passes.
3. Docs checks pass (paragraph style, ASCII dash).
4. A follow-up pins `gptp-processor` to the FPGA-gPTP commit that carries the same change.

Public scope statements on the issue: `dev-soft-core` was merged as #1029 and `dev` as #1030. PR #115 is called "the last part", and the issue "closes once it merges". So this PR is the whole FPGA-gPTP part of the task. The sibling parent change #1030 treats the AVB switch's model designation as a bench-specific name and replaces it with "the AVB switch". It also replaces private IPv4 addresses with documentation addresses.

The repository has no AGENTS.md or CONTRIBUTING.md. I used `README.md` and `docs/README.md` (truth order, document status, `make docs` as the docs gate). Historical pages "never define current behavior" but are tracked current content.

## Independent pass over the delta

- The changed line replaces the board's USB-JTAG bridge serial with `<serial>` in the `openFPGALoader --ftdi-serial` example. The line is pure ASCII (0 non-ASCII bytes, `receipts/ascii-check.txt`). The meaning is kept, and the placeholder matches the shape of `bench/arty/build.sh:34` (`<ARTY_SERIAL>`).
- The removed serial occurs nowhere in the current tree (`receipts/scan-head.txt`, section "previous probe serial"). It is still reachable in public git history; acceptance 1 only covers current content. The value is redacted from every receipt here.
- `hdl`, `tb`, `bench`, `syn`, `scripts`, `Makefile`, `README.md` and `docs/diagrams` have identical tree/blob ids at base and head, and the head has no gitlinks (`receipts/subtree-identity.txt`).
- The commit message ("Remove bench-specific names from documentation", empty body) and the delta carry no lane label, review round, reviewer ID or issue-comment ID. No source comment is touched.
- A tree-wide scan at base and head (`scripts/scan_bench_names.sh`, `receipts/scan-{base,head}.txt`) and a manual read of every bench history page (`BENCH_FIRSTLIGHT`, `BENCH_GRANDMASTER`, `prototype/BENCH_ASCAPABLE`, `prototype/BENCH_OPERATIONS`, `prototype/BENCH_TAP_WIRETRUTH`) found the following:
  - No capture-tap product name, bench host name, RFC 1918, link-local or ULA address, or probe/switch model name. Host and interface are already placeholders (`<capture-host>`, `<tap-iface>`). Every 10.x.y.z token is an 802.1AS clause number.
  - Unique per-device identities of two lab devices are still present (F1, F2 below). `02A1B2C3D4E5` / `02A1B2FFFEC3D4E5` is the bench's own synthetic locally-administered address and is not a finding.

## Findings

### F1 - MINOR - Conformance, Docs - the AVB switch is still identified by vendor OUI and unit identity

- Artifacts:
  - `docs/history/v1/prototype/BENCH_TAP_WIRETRUTH.md:180`: "The AVB switch (<bench-unit-id>, p1=246) took the domain".
  - `docs/history/v1/prototype/BENCH_OPERATIONS.md:52`: example line `G=<bench-unit-id> P=<bench-unit-id>`, the unit's own clockIdentity.
- Authority and evidence:
  - The issue task lists "the AVB switch" among the bench-specific names to neutralize "in FPGA-gPTP". Parent #1030 removed the switch's model designation for the same reason.
  - In the public IEEE OUI registry, OUI `<bench-unit-id>` resolves to a named equipment vendor. The 64-bit identity is unique to the lab's switch, the same class of per-unit identifier as the probe serial this PR removes.
  - Scan sections "colon/dash MAC addresses and OUIs" and "EUI-64 clock identities" in `receipts/scan-head.txt`.
- Impact: PR #115 is the stated last part of #1028, and the issue closes on its merge. The FPGA-gPTP tree would still tie the public text to one lab's switch, by maker and by unit.
- Required outcome: one of the following.
  - Neutralize both sites, for example "The AVB switch (p1=246)" and a clearly marked placeholder or documentation identity in the `BENCH_OPERATIONS` example line, with a short note that the identity was redacted.
  - Or record a manager/owner scope decision on #1028 that OUIs and clock identities kept as verbatim bench evidence are outside "bench-specific names".
- Verification: `OLD_SERIAL=... scripts/scan_bench_names.sh <repo> <head>` shows no lab-device OUI or identity in those sections (or the decision is linked), and `make docs` passes.

### F2 - MINOR - Conformance, Docs - the touched file still carries the STM32 peer board's own identity

- Artifacts:
  - `docs/history/v1/BENCH_FIRSTLIGHT.md:30,32,37`: `G=/P=0280E1FFFExxxxxx`, described at line 37 as "the STM32's real Announce (its MAC as EUI-64)".
  - The same identity appears at `docs/history/v1/BENCH_GRANDMASTER.md:24` and `docs/history/v1/prototype/BENCH_ASCAPABLE.md:26`.
- Authority and evidence:
  - Acceptance 1 requires no bench-specific name "in the touched files' current content", and this file is the touched file.
  - The PR's own rationale is that the page "named the programming cable of the lab board by its own identifier". The low 24 bits `xxxxxx` are equally one lab board's own identifier: the vendor part is already stated generically at line 16, but these bits identify the unit.
- Impact: Acceptance 1 is not met by the PR's own standard. Because the text is a verbatim UART record, any change has to be a marked redaction, so this is more than wording.
- Required outcome: one of the following.
  - Replace the unit-specific bits with a marked placeholder that keeps the narrative's ordering. `BENCH_GRANDMASTER.md` relies on "its 0280E1… beat our 02A1B2…", so the vendor prefix and the comparison must survive.
  - Or record the same scope decision as in F1, explicitly covering peer clock identities in the touched file.
- Verification: the scan's EUI-64 section shows no lab-unit identity in the touched file (or the decision is linked), and `make docs` passes.

### R1 - RESIDUE - PR body wording

- Artifact: PR #115 body, Summary, first line: "Remove bench-specific names from documentation and tools."
- Problem: the PR touches no tool, and the next paragraph says so ("no HDL, microcode, testbench, script or diagram is touched"). "Programming cable" also misdescribes the board's on-board USB-JTAG bridge, which the issue calls a debug-probe serial.
- Exact fix: replace the line with "Remove a debug-probe serial from the first-light notes; no tool is touched." and replace "the programming cable of the lab board" with "the lab board's debug probe".
- This is PR prose only. It changes no measurement, test or artifact.

### S1 - SUGGESTION - Tests, Robustness - nothing stops the serial or a non-ASCII dash from returning

- Probes on disposable copies of the head (`receipts/probe-p1.*`, `receipts/probe-p2.*`):
  - p1 restores the removed serial on line 21: `check_docs.py` still exits 0.
  - p2 appends an em dash to line 21: still exits 0, because historical pages are outside the dash rule by design.
- Acceptance 3 is met (the checks pass). A small denylist or pattern check for serial-, address- and identity-shaped tokens in `scripts/check_docs.py` would keep the result from regressing. This is not required by #1028.

### S2 - SUGGESTION - Docs - placeholder spelling

- `docs/history/v1/BENCH_FIRSTLIGHT.md:21` uses `<serial>`, while `bench/arty/build.sh:34` prints `<ARTY_SERIAL>` for the same argument. One spelling would read more consistently. This is optional.

No prior public review finding exists on PR #115: the only comments are the review-start comment, with no reviews and no inline comments (`receipts/pr-115-snapshot.json`). Nothing needed to be resolved or kept.

## Executable evidence

| Check | Result | Receipt |
|---|---|---|
| `make docs` at base (git-archive tree) | rc 0. Diagram check PASS (9 assets, 3 PNGs), self-test PASS (10 arms). Docs check PASS (14 current, 18 historical), self-test PASS (127 arms). Source evidence 20 exact, 0 findings; self-test PASS (7 arms) | `receipts/make-docs-base.{log,rc}` |
| `make docs` at head | rc 0, log byte-identical to the base log | `receipts/make-docs-head.{log,rc}` |
| Author receipts | Downloaded hashes match `MANIFEST.json`. My base and head logs are byte-identical to the author's (`8d7b1e1e…`). The published patch is serial-redacted (`path_redacted=true`) | `receipts/author-evidence-check.txt` |
| No behaviour change (acceptance 2) | Only one Markdown blob changed. No non-doc subtree id changed. This repository has no ELF. Generated assets and the tracked microcode image are unchanged | `receipts/subtree-identity.txt` |
| Probe p1 (serial reintroduced) | `check_docs.py` rc 0 (not caught) | `receipts/probe-p1.{diff,rc}`, `receipts/probe-p1-check_docs.log` |
| Probe p2 (em dash on touched line) | `check_docs.py` rc 0 (historical pages are exempt) | `receipts/probe-p2.{diff,rc}`, `receipts/probe-p2-check_docs.log` |
| Bench-name scan, base and head | The only difference is the removed serial. F1/F2 identities remain | `receipts/scan-{base,head}.txt` |
| Portable rerun | `scripts/run_docs_and_probes.sh` reproduced every log, rc and diff above byte for byte | `scripts/run_docs_and_probes.sh` |
| Hosted evidence at exact head | 0 check runs and 0 status contexts, so no hosted job executed or skipped | `receipts/hosted-checks.txt` |
| Clone restored | HEAD/tree exact. Worktree and index clean (0 porcelain lines, ignored files included). Index modes and blobs equal HEAD for 123 files, 0 blob mismatches, 0 gitlinks (none required) | `receipts/restore-verify.txt` |

## Lens application

- **Conformance:** The scope comes from the #1028 acceptance and the public scope comments. Acceptance 2 and 3 are met. Acceptance 1 is not met in the touched file (F2), and the issue's FPGA-gPTP part still leaves the AVB switch identifiable (F1). Acceptance 4 is a parent follow-up outside this PR.
- **RTL:** No RTL, microcode, generator or bench-RTL byte changed: the `hdl`, `bench` and `syn` subtree ids are identical. There is nothing to synthesize or simulate, and no RTL defect.
- **Robustness:** The change cannot affect run-time or build behaviour, because only a historical Markdown page changed. The placeholder keeps the command's shape. The regression exposure is recorded as S1 and is not a defect of the delta.
- **Tests:** The author's gate receipts were reproduced byte-identically at base and head. Every docs and diagram self-test passes. No tool is touched, so the "touched tool's self-test" clause is vacuous. The two probes characterize what the gate does and does not guard.
- **Docs:** The changed line is accurate, ASCII and in paragraph style, and the archive banner is intact. Device-unique identities remain in current content (F1, F2). The PR body wording is R1.

## Reviewer-owned ledger

| lens | CLEAN/UNCLEAN | examined artifacts | covering round | exact head |
|---|---|---|---|---|
| Conformance | UNCLEAN (F1, F2) | #1028 body and comments; PR #115 body; parent #1030 patch (scope precedent); full diff; bench history pages; scan receipts | R969-1 | e3fde4489655b1f7771cdfdf114485d237a86b75 |
| RTL | CLEAN | `hdl/`, `bench/`, `syn/` subtree ids at base and head; `git diff --raw` | R969-1 | e3fde4489655b1f7771cdfdf114485d237a86b75 |
| Robustness | CLEAN | touched line; probes p1/p2; `bench/arty/build.sh:34` placeholder | R969-1 | e3fde4489655b1f7771cdfdf114485d237a86b75 |
| Tests | CLEAN | `make docs` at base and head; author receipts and manifest hashes; portable rerun; hosted-check query | R969-1 | e3fde4489655b1f7771cdfdf114485d237a86b75 |
| Docs | UNCLEAN (F1, F2) | `BENCH_FIRSTLIGHT.md` in full; `BENCH_GRANDMASTER.md`, `prototype/BENCH_ASCAPABLE.md`, `prototype/BENCH_OPERATIONS.md`, `prototype/BENCH_TAP_WIRETRUTH.md`; `README.md`; `docs/README.md`; PR body (R1) | R969-1 | e3fde4489655b1f7771cdfdf114485d237a86b75 |

Verdict: NEGATIVE, because two MINOR findings are open (F1, F2). R1 is residue, and S1 and S2 are suggestions; none of the three affects the verdict. Either a redaction at a new head or a recorded manager/owner scope decision on #1028 that covers clock identities and OUIs would close F1 and F2.

## Real limits

- No suite, lint, contract or synthesis run was made. These are the excluded banks, and no non-documentation byte changed. Physical calibration was NOT RUN, and nothing here is hardware proof.
- The scan uses pattern lists plus a manual read of the bench pages. A bench name in a shape outside those patterns could be missed outside the pages read in full.
- The removed serial stays in public git history. Acceptance 1 is limited to current content, so history rewriting is out of scope.
- No manager source bank exists at this head, and none is claimed. Source-head execution evidence is the author's receipts, which I reproduced.

## Pending manager duties

- Hosted and act acceptance. No hosted job ran at this head.
- The current-dev merge candidate's builder and native banks at the merge turn (source base `5ab111e3`, live dev `c4c59cfd`), with receipts linked on the PR.
- Disposition of F1 and F2: redaction at a new head, or a recorded scope decision on #1028.
- Carrying R1 to the residue checklist.
- Acceptance 4: the parent follow-up that pins `gptp-processor` to the FPGA-gPTP commit carrying this change, before #1028 closes.

R969-1 FINISHED
