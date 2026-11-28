[R969] POSITIVE - exact head 9675311ab0a19bd32f1a521faa5b1c81319527a4

# R969-2 independent review: Mister-M-alt/FPGA-gPTP PR #115 for kebag-logic/milan-fpga#1028

- Exact head: `9675311ab0a19bd32f1a521faa5b1c81319527a4`, tree `bfb48fce7a7fb895c40f9f225f49ba228823734d`. Both were checked in the isolated clone (`receipts/restore-verify.txt`).
- Source base: `5ab111e376d53a7a96d7bed117ba327da93c41b6`. The previously reviewed head was `e3fde4489655b1f7771cdfdf114485d237a86b75` (R969-1, NEGATIVE: F1, F2 MINOR; R1 RESIDUE; S1, S2 SUGGESTION).
- Review start: PR #115 issue comment 7247492811.
- Role: internal independent reviewer with cleared context. I made no source edit, commit, push or GitHub write.
- Independence note: the prior public review is in the PR comment thread. I read that thread after I had read the full base..head diff, but before my scan, gate runs and probes. My findings below rest on my own receipts.

## Scope reconstructed from the issue

Issue #1028 asks for the names of specific bench hardware and hosts to be replaced with neutral wording "on `dev-soft-core`, on `dev` and in FPGA-gPTP". The names listed are the capture tap's product, bench host names, the AVB switch, private addresses and a debug-probe serial. The frozen acceptance:

1. No bench-specific name in the touched files' current content.
2. No behaviour change: shipping ELFs and generated outputs are byte-identical, and every touched tool's self-test passes.
3. Docs checks pass (paragraph style, ASCII dash).
4. A follow-up pins `gptp-processor` to the FPGA-gPTP commit that carries the same change.

The public scope comments on the issue record `dev-soft-core` as merged (#1029) and `dev` as merged (#1030). They name PR #115 as the last part, and the issue closes once it merges. This repository has no AGENTS.md or CONTRIBUTING.md, so I used `README.md` and `docs/README.md`. Those pages set the truth order, the document-status table and `make docs` as the docs gate. Historical pages "never define current behavior", but they are tracked current content.

## Delta since the previously reviewed head

`git diff --raw e3fde448..9675311` (`receipts/subtree-identity.txt`) shows five historical Markdown pages. All keep mode 100644:

| Path | Change |
|---|---|
| `docs/history/v1/BENCH_FIRSTLIGHT.md` | Lines 30, 32, 39: the STM32 peer's identity becomes `0280E1FFFExxxxxx`. Line 35 adds a redaction note. Line 21 keeps the `<serial>` placeholder from the prior head. |
| `docs/history/v1/BENCH_GRANDMASTER.md` | Line 24: same redaction. Line 27: note. |
| `docs/history/v1/prototype/BENCH_ASCAPABLE.md` | Line 26: same redaction. Line 30: note. |
| `docs/history/v1/prototype/BENCH_OPERATIONS.md` | Line 52: the AVB switch's identity becomes `xxxxxxFFFExxxxxx`. Line 56: note. |
| `docs/history/v1/prototype/BENCH_TAP_WIRETRUTH.md` | Line 180: "The AVB switch (p1=246)". The vendor OUI is removed. |

What I checked in the delta:

- **No non-doc bytes changed.** The `hdl`, `tb`, `bench`, `syn`, `scripts`, `docs/diagrams`, `Makefile`, `README.md` and `docs/README.md` ids are identical at base and head. The head has no gitlinks.
- **Commit messages are clean.** "Remove bench-specific names from documentation" and "Redact the bench devices' unit identities from the history notes" carry no lane label, review round, reviewer ID or issue-comment ID. No source comment is touched.
- **Every added line is ASCII** (0 non-ASCII added lines, `receipts/ascii-added-lines.txt`).
- **The scan finds no removed identifier.** The scan (`scripts/scan_identities.sh`, `receipts/scan-{5ab111e,e3fde44,9675311}.txt`) works out at run time every hex or colon token that the delta removes and does not re-add, then searches the head tree for it:
  - Each of the 4 removed tokens has 0 hits at head.
  - A further search for the 6-hex-digit unit bits of both device identities and of the serial found 0 hits anywhere in the head tree.
  - The receipts mask every such value.
- **The remaining identity-shaped values are synthetic or public:**
  - `02A1B2...` and `02A1B2FFFEC3D4E5` are the bench's own locally administered address.
  - `0x0080E1FFFE112233` and `0x0080E1112233` in `tb/` are synthetic testbench peers, unchanged by this PR.
  - "ST OUI 00:80:E1" at `BENCH_FIRSTLIGHT.md:16` is the public vendor prefix of a board the page already names. Keeping the vendor prefix is the PR's stated design.
- **No other bench-name shape remains.** The scan finds no private, link-local or ULA address outside 802.1AS clause numbers, no capture-tap, switch or host product name, and no serial-shaped token other than the two placeholders (`bench/arty/build.sh:34`, `BENCH_FIRSTLIGHT.md:21`).
- **The narrative still holds.** The tiebreak at `BENCH_GRANDMASTER.md:32` and `prototype/BENCH_ASCAPABLE.md:38` says "its 0280E1… beat our 02A1B2…", and the vendor prefix that decides it is kept. The switch example line at `prototype/BENCH_OPERATIONS.md:52` keeps `A=0000F6F8...` (p1 = 0xF6 = 246), which matches "p1=246" at `BENCH_TAP_WIRETRUTH.md:180`. Each redacted code block is followed by a note saying it was redacted, so the "verbatim UART" headings are not silently wrong.

## Prior findings at this head

| Prior ID | Prior severity | Status at 9675311 | Evidence |
|---|---|---|---|
| F1 (AVB switch named by vendor OUI and unit identity) | MINOR | **RESOLVED** | `BENCH_TAP_WIRETRUTH.md:180` now reads "The AVB switch (p1=246)". `BENCH_OPERATIONS.md:52` is redacted to `xxxxxxFFFExxxxxx`, with a note at line 56. The scan finds 0 hits for the removed tokens and their vendor or unit bits. `make docs` rc 0. |
| F2 (STM32 peer's unit identity in the touched file) | MINOR | **RESOLVED** | The unit bits are `xxxxxx` at `BENCH_FIRSTLIGHT.md:30,32,39`, `BENCH_GRANDMASTER.md:24` and `prototype/BENCH_ASCAPABLE.md:26`, each with a note. The unit bits have 0 hits tree-wide. The vendor prefix and the tiebreak sentence survive. |
| R1 (PR body said "and tools" and "programming cable") | RESIDUE | **RESOLVED** | The current PR title and body say "No tool is touched" and "the lab board's debug probe by its serial" (`receipts/pr-115-snapshot.json`, PR body as read at review time). |
| S1 (no gate stops an identifier from returning) | SUGGESTION | **RETAINED** as S1 | Probe p3 puts an identity-shaped synthetic value back into the redacted `BENCH_OPERATIONS.md:52`, and `check_docs.py` still passes (`receipts/probe-p3.{diff,rc}`, `receipts/probe-p3-check_docs.log`). |
| S2 (`<serial>` vs `<ARTY_SERIAL>`) | SUGGESTION | **RETAINED** as S2 | `BENCH_FIRSTLIGHT.md:21` vs `bench/arty/build.sh:34`, both unchanged. |

No other public review, inline comment or review object exists on PR #115: 0 reviews and 0 review comments.

## Findings at this head

No BLOCKER, MAJOR or MINOR finding is open.

### RES-1 - RESIDUE - Docs - the redaction note names "the switch" with no antecedent on its page

- Artifact: `docs/history/v1/prototype/BENCH_OPERATIONS.md:56`, "`xxxxxx` marks the switch's vendor and unit bits, redacted."
- Evidence: line 56 is the only place on that page that mentions a switch. The page never says that the example line at 52 came from the AVB switch acting as grandmaster.
- Impact: a reader cannot tell which device was redacted. The change is wording only. It changes no measurement, figure, verdict, test, code, artifact or clause claim.
- Exact fix: "`xxxxxx` marks the AVB switch's vendor and unit bits, redacted; the switch was the grandmaster in this example."
- Verification: `make docs` passes.

### RES-2 - RESIDUE - Docs - the PR body's Testing bullet overstates the result

- Artifact: PR #115 body, Testing, second bullet: "No lab-unit identifier, serial, OUI or clock identity of a bench device remains in the current tree."
- Evidence:
  - The STM32's vendor OUI stays at `BENCH_FIRSTLIGHT.md:16`, and its vendor prefix stays in every redacted identity.
  - The Summary of the same body says "keeps its vendor prefix".
  - So the bullet contradicts the Summary. The tree itself matches the Summary.
- Impact: PR prose only. The tree's state is deliberate and is judged above.
- Exact fix: "No debug-probe serial and no bench device's unit identity remains in the current tree; the STM32's public vendor OUI stays, as described above."

### S1 - SUGGESTION - Tests, Robustness - nothing stops a bench identifier from returning (retained)

- Probe p3 shows that `scripts/check_docs.py` passes when an identity-shaped value is put back into a redacted line.
- An optional pattern check in `check_docs.py` would keep acceptance 1 from regressing. It could cover EUI-64 identities outside an allow-list (`02A1B2`, synthetic `112233`, `xxxxxx`), `--ftdi-serial` arguments other than placeholders, and colon OUIs. Issue #1028 does not require this.

### S2 - SUGGESTION - Docs - placeholder spelling (retained)

- `BENCH_FIRSTLIGHT.md:21` uses `<serial>`, while `bench/arty/build.sh:34` uses `<ARTY_SERIAL>` for the same argument. Using one spelling is optional.

### S3 - SUGGESTION - Tests - the published author evidence covers the prior head only

- Artifact: `kebag-logic/milan-fpga@a73e18f5.../review-evidence/gptppriv-r1`.
  - All five files match `MANIFEST.json` (`receipts/author-evidence-check.txt`).
  - But `author/INDEX.md` describes "the one-line change at e3fde448", and `author/change.patch` holds one file.
  - No author receipt is bound to `9675311`.
- My own `make docs` at `9675311` is rc 0, and its log is byte-identical (`8d7b1e1e…`) to both published author logs and to my base and prior-head logs. The gate claim holds at this head.
- Suggestion: refresh the bundle, or add a short index note binding it to `9675311`, so the source-head receipts name the exact head.

## Executable evidence

| Check | Result | Receipt |
|---|---|---|
| `make docs` at base `5ab111e3` (git-archive tree) | rc 0. Diagram check PASS (9 assets, 3 PNGs). Diagram self-test PASS (10 arms). Docs check PASS (14 current, 18 historical). Docs self-test PASS (127 arms). Source evidence: 20 exact, 0 findings; self-test PASS (7 arms). | `receipts/make-docs-base.{log,rc}` |
| `make docs` at prior head `e3fde448` | rc 0, log byte-identical to base | `receipts/make-docs-prior.{log,rc}` |
| `make docs` at head `9675311` | rc 0, log byte-identical to base and to both author logs (`8d7b1e1e768d…`) | `receipts/make-docs-head.{log,rc}` |
| Author evidence integrity | 5/5 published hashes match `MANIFEST.json`. The patch is redacted (`path_redacted=true`). The bundle is bound to `e3fde448` (S3). | `receipts/author-evidence-check.txt` |
| No behaviour change (acceptance 2) | Only five history Markdown blobs changed. Every non-doc subtree id is identical. This repository has no ELF. Generated diagrams and the tracked microcode are unchanged. No tool is touched, so the "touched tool's self-test" clause is vacuous; all doc-tool self-tests pass anyway. | `receipts/subtree-identity.txt` |
| Identity scan at base, prior head and head | The prior head still carries both device identities. The head carries neither: 0 hits for removed tokens and for their unit bits. Values are masked in the receipts. | `receipts/scan-*.txt`, `scripts/scan_identities.sh` |
| Probe p3 (identity-shaped value put back into a redacted line, disposable copy) | `check_docs.py` rc 0: the gate does not catch it (S1) | `receipts/probe-p3.{diff,rc}`, `receipts/probe-p3-check_docs.log` |
| ASCII of the added lines | 0 non-ASCII lines | `receipts/ascii-added-lines.txt` |
| Portable rerun | `scripts/run_docs_and_probes.sh <repo> <packet>` regenerates the gate logs, the probe and the ASCII check | `scripts/run_docs_and_probes.sh` |
| Hosted evidence at exact head | 0 check runs and 0 status contexts (combined state "pending", no context). No hosted job executed or was skipped. | `receipts/hosted-checks.txt` |
| PR state | Head `9675311`, base `5ab111e3` (`main`), open, mergeable_state clean | `receipts/pr-115-snapshot.json` |
| Clone restored | HEAD and tree exact. The index tree equals the HEAD tree. 0 porcelain lines, ignored files included. 123/123 entries with 0 mode or blob mismatches and 0 worktree hash mismatches. Gitlinks: 0 required, 0 present. | `receipts/restore-verify.txt` |

## Lens application

- **Conformance:**
  - Acceptance 1 is met. The touched files, and the whole tree, carry no probe serial, no switch vendor or unit identity, and no STM32 unit identity. They also carry no tap or host product name and no private address.
  - Acceptance 2 is met: only five history pages changed.
  - Acceptance 3 is met: `make docs` rc 0, and the added lines are ASCII.
  - Acceptance 4 is the parent follow-up, outside this PR.
  - The PR's scope matches the issue's FPGA-gPTP part and the precedent set in the parent (#1030), which neutralized the switch.
- **RTL:** No RTL, microcode, generator or bench-RTL byte changed (subtree ids identical). The prior CLEAN verdict holds, because the delta changes nothing it depends on.
- **Robustness:**
  - The change is documentation only and cannot affect build or run-time behaviour.
  - Every redaction keeps its field width, its vendor prefix (STM32) and its priority vector, so the narrative and the tiebreak arithmetic still read.
  - Each redaction is declared in a note.
  - The risk of an identifier returning is recorded as S1. It is not a defect of the delta.
- **Tests:**
  - The gate was reproduced at base, prior head and head, byte-identical to the author's logs.
  - All docs, diagram and source-evidence self-tests pass.
  - Probe p3 shows what the gate does not guard.
  - The author bundle's binding to the prior head is S3.
- **Docs:**
  - The changed lines are accurate and ASCII, and each archive banner is intact. The history index count is unchanged (18 historical pages).
  - The redaction notes are clear, apart from the antecedent wording (RES-1).
  - The PR body overstates in one bullet (RES-2).

## Reviewer-owned ledger

| lens | CLEAN/UNCLEAN | examined artifacts | covering round | exact head |
|---|---|---|---|---|
| Conformance | CLEAN | #1028 body and comments; PR #115 title and body; full base..head and prior..head diffs; five changed history pages around each change; identity scans at three revisions; prior F1/F2 sites | R969-2 | 9675311ab0a19bd32f1a521faa5b1c81319527a4 |
| RTL | CLEAN | `hdl/`, `bench/`, `syn/`, `tb/` subtree ids at base and head; `git diff --raw` (prior verdict kept, dependency unchanged) | R969-2 | 9675311ab0a19bd32f1a521faa5b1c81319527a4 |
| Robustness | CLEAN | redacted lines and notes; tiebreak sentences `BENCH_GRANDMASTER.md:32`, `prototype/BENCH_ASCAPABLE.md:38`; p1 consistency `BENCH_OPERATIONS.md:52` vs `BENCH_TAP_WIRETRUTH.md:180`; probe p3 | R969-2 | 9675311ab0a19bd32f1a521faa5b1c81319527a4 |
| Tests | CLEAN | `make docs` at base, prior head and head; author bundle hashes against its manifest; probe p3; ASCII check; hosted-check query | R969-2 | 9675311ab0a19bd32f1a521faa5b1c81319527a4 |
| Docs | CLEAN (RES-1, RES-2 carried as residue) | the five changed history pages; `README.md`; `docs/README.md`; history archive banners; PR body | R969-2 | 9675311ab0a19bd32f1a521faa5b1c81319527a4 |

Verdict: POSITIVE. Prior F1, F2 and R1 are resolved at this head. No MINOR, MAJOR or BLOCKER is open. RES-1 and RES-2 are residue for the manager's checklist, and S1, S2 and S3 are optional.

## Real limits

- I ran no suite, lint, contract or synthesis job. Those are the excluded banks, and no non-documentation byte changed. Physical calibration was NOT RUN, and nothing here is hardware proof.
- The scan combines pattern lists with a read of the changed regions of the five history pages. A bench name in a shape outside those patterns could be missed outside the regions read.
- The removed serial and identities can still be reached in public git history (base `5ab111e3` and prior head `e3fde448`). Acceptance 1 is limited to current content, so rewriting history is out of scope.
- No manager source bank exists at this head, and I claim none. The source-head execution evidence is the author's bundle (bound to the prior head, S3) plus my own reproduction at this head.

## Pending manager duties

- Hosted and act acceptance. No hosted job ran at this head.
- The current-dev merge candidate's builder and native banks at the merge turn (source base `5ab111e3`, live dev `c4c59cfd`), with receipts linked on the PR.
- The second independent positive review that the merge bar requires.
- Carrying RES-1 and RES-2 to the residue checklist. The manager's issue comment that calls PR #115 "the same one-line change" no longer matches the five-page delta; that is wording only.
- Acceptance 4: the parent follow-up that pins `gptp-processor` to the FPGA-gPTP commit carrying this change, before #1028 closes.

R969-2 FINISHED
