# Contributing — house rules that keep this repo shippable

Short version: SystemVerilog only, banner-documented, one-line commits,
lane-per-worktree, every change grows the test suite, and nothing merges on
"looks right" — TB numbers or silicon numbers.

## Contents

- **[1. HDL house style (Cemal Dogan / Oguz Kahraman school)](#1-hdl-house-style-cemal-dogan--oguz-kahraman-school)** -- The naming, reset and banner conventions a new `.sv` file must follow, ending in the CDC rule that cost us the 07-24 link-guard deadlock: clock-liveness observers must be `reset_less`.
- **[2. Workflow](#2-workflow)** -- The issue-to-merge lane: an issue moves to *In progress*, a branch is cut **from the issue**, the work lands on it, a PR opens, review runs as **multiple agents with cleared context**, and only then does it merge back to `dev`. Plus one lane = one worktree, one-line commits, and two traps with history: never symlink or copy a submodule into a worktree (initialise it at its pin), and rebuild `LAYOUTS` merges semantically rather than by marker-union.
- **[3. Verification bar](#3-verification-bar)** -- What a change owes before it merges: a self-checking Verilator harness under `tb/verilator/<name>/`, a ratcheted `scripts/lint_rtl.py --check` that fails on any new lint violation, a justification for every `lint_off`, a matrix row that only turns ✅ with a runnable test, and timing claims quoted with the full cell recipe rather than a bare WNS.
- **[4. Bench discipline (the expensive lessons)](#4-bench-discipline-the-expensive-lessons)** -- Three rules paid for on hardware: ≥ 8 min AX boot probes, dump a QSPI slot before overwriting it, and regenerate every window map from `csr.csv` on any gateware block-set change.
- **[5. Code quality](#5-code-quality)** -- The numbered cross-language maintainability contract: the Boy Scout rule that keeps cleanup out of functional changes, and the rules that give each cleanup wording, examples, exceptions and a measurement instead of a taste argument.
- **[6. Documentation wording and privacy](#6-documentation-wording-and-privacy)** -- The deny-listed public-hygiene rules `scripts/docs_check.py` enforces: bench equipment is named by role (the DUT, the reference peer, the bench AVB switch), compliance references cite the Milan/IEEE clause rather than any external test-plan document, internal bench rows are written `item N.M`, no bench-identifying host/path/serial ever lands in committed text, and the em-dash rule for the lines a change adds.

## 1. HDL house style (Cemal Dogan / Oguz Kahraman school)

- **SystemVerilog only** for new HDL. Python (migen/LiteX) is SoC *glue*,
  never new datapath logic.
- File head: SPDX line + banner comment stating what the module is and the
  one design decision that matters. `` `default_nettype none `` at the top,
  `` `default_nettype wire `` at the bottom.
- Ports documented **inline with `//!`** — the port list IS the spec.
- Naming: `_r` registered, `_w` wire/comb, `_p` one-cycle pulse, `_S` FSM
  states, `_C`/`_P` params. Named `always_ff`/`always_comb` blocks
  (`begin : name … end : name`). A boundary whose value has a unit carries it
  in the name beside these suffixes (`ring_len_bytes_i`, `timeout_cyc_c`);
  the qualifier table is Rule 4 of the
  [code quality guide](docs/development/CODE_QUALITY.md#rule-4-use-intention-revealing-names-and-explicit-units).
- Reset: synchronous, active-low `rst_n`, every register reset. 2-space
  indent.
- CDC: only via the blessed primitives (`cdc_pulse`, `cdc_handshake`,
  toggle+sync); **clock-liveness observers must be `reset_less`** — never
  place an observer inside a reset cone its consumer drives (the 07-24
  link-guard deadlock).

## 2. Workflow

### 2.1 The issue-to-merge lane

Every change of substance runs this lane, in this order. The point of writing
it down is that the two steps people skip — cutting the branch **from the
issue**, and reviewing with **cleared context** — are the two that keep the
board honest and stop a reviewer from rubber-stamping their own reasoning.

The long-gate policy is machine-checked against the
[Milan feature status ledger](docs/reference/MILAN_FEATURE_STATUS.md):

<!-- milan-feature-status:start -->
| Feature ID | Status | Canonical value |
|---|---|---|
| `verification.long-gate-policy` | `implemented` | `local-required, remote-required` |
<!-- milan-feature-status:end -->

The active `dev merge bar` repository ruleset requires a pull request and these
seven exact status-check contexts: `rtl-fast`, `docs-check`,
`wire-accountability`, `docs-check-no-git`, `elaborate`, `verilator-suites`, and
`yosys-portability`. The required-check policy is loose, so an intervening
merge does not invalidate exact-head evidence by demanding another long Yosys
run. It has no bypass actor; deletion and non-fast-forward updates of `dev` are
also forbidden. A skipped conditional job satisfies its named context, but no
required workflow may use path- or branch-level skipping that prevents the
context from being emitted. The exhaustive aggregates may skip only after
`full-ci-gate` succeeds and explicitly selects the no-op path; a failed,
cancelled, or output-less selector makes both aggregates run and fail closed.

```mermaid
flowchart LR
    B[Backlog] -->|scope settled,<br/>no open decision| R[Ready]
    R -->|take it| P[In progress]
    P --> BR[branch cut FROM the issue<br/>gh issue develop N]
    BR --> W[work + gates green]
    W --> PR[open the PR]
    PR --> RV[In review<br/>multiple agents, CLEARED context]
    RV -->|findings| W
    W -->|fixed| RV
    RV -->|2 positive:<br/>1 own + 1 EXTERNAL| G[validate candidate merge result<br/>with the FULL local bar]
    RV -->|2 positive,<br/>batched| BT[frozen, then composed once<br/>section 2.3]
    BT -->|batch candidate clean| M
    G -->|regression| W
    G -->|clean| M[merge to dev]
    M --> C[branch stops moving<br/>run containment]
    C -->|finding| F[follow-up issue + PR]
    C -->|clean| D[card to Done<br/>issue closed by the merge]
```

1. **Move the issue to *In progress*** on the project board before the first
   edit, not after. An issue in *Ready* that somebody is already working is
   how two lanes collide — which has happened: the dynamic-state store was
   built twice on 2026-08-16 because the issue was filed after the work
   started.
2. **Cut the branch from the issue**: `gh issue develop <N> --base dev`.
   This links the branch and issue on GitHub. Since 2026-08-22 `dev` is the
   repository's default branch, so a PR body carrying `Closes #N` closes the
   issue when the PR merges; the board's *Done* still waits for the post-merge
   containment check. Before that date `main` was the default and the keyword
   never fired, which is why older issues were closed by hand.
3. **Do the work on that branch**, with the Section 3 verification bar met *on the
   branch* — a PR is not the place to discover the sweep is red.
4. **Open the PR** against `dev` (or `dev-soft-core` for soft-core work), with
   the template below and the self-test results as a **comment** (a comment is
   evidence, not approval).
   After every pushed PR head, start the supported local workflow replica:

   ```bash
   python3 -I /absolute/path/to/trusted-base/scripts/act_ci.py --pr <number> --cpu-ranges "$BOOKED_CPU_RANGES"
   ```

   Run that command from the candidate worktree, but load the script only from
   a separate clean worktree at the live remote tip of the PR's own base (the
   validation base; GitHub's recorded PR base oid is frozen at open and is not
   it, so fast-forward that worktree before invoking); candidate
   host-side orchestration Python must never execute on the host. The candidate
   runner's offline self-test may execute only inside its disposable CI job.
   `act` must be used instead of waiting for GitHub Actions to finish. For a
   changing draft, select only applicable
   workflows with repeated `--workflow` options; for a ready head, the default
   runs all four. Hosted required contexts continue in parallel and remain part
   of the merge bar; the local runner forwards no credential and publishes no
   status. See
   [Act-first local replication](docs/testing/CI_WORKFLOWS.md#act-first-local-replication).
5. **Review with multiple agents, each with CLEARED context.** Not forks of
   the author's session: agents that have never seen the reasoning that
   produced the diff. An agent that helped write a change will re-derive the
   same blind spot when asked to check it. Give each one a different lens and
   let them read the diff cold. **The lens list is
   [`AGENTS.md` reviewer procedure](AGENTS.md#6-reviewer-procedure)** —
   `Conformance`, `RTL`, `Robustness`,
   `Tests`, `Docs` — and those five names are the ones a completion ledger
   counts, so report coverage in them. The angles this file used to list here
   (clause conformance, wire format and response sizing, test adequacy, whether
   the tests can actually fail) are examples of what to look at within them,
   not a second list to report against.

   **Two positive reviews are the merge bar, and one of them must be
   EXTERNAL.** One from this lane's own review agents, at least one from an
   agent outside it. A lane reviewing only itself converges on its own
   assumptions no matter how many agents it spawns — the cleared context stops
   an agent inheriting the *reasoning*, not the lane inheriting its own
   *premises*. Findings are not a review verdict: a round that returns
   blockers is answered and then **re-reviewed**, and it is the re-review that
   can be positive. Do not count the round that found the bugs as the sign-off
   for the fixes.

   **Keep the PR comment short.** State what the PR does and that it is
   validated, with the gate results. The findings, the mutation tables and the
   clause arguments belong in the review itself and in the commit messages —
   a PR thread that reprints them is a PR thread nobody reads to the end.

   **Prefix every PR message with the role.** Session 0 starts every PR body
   and comment with `[A0]` when authoring, or `[R0]` when reviewing. Every other
   session replaces `0` with its assigned session number and keeps that number
   when its role changes. A review session running separate lenses in parallel
   letters them `[R0-a]`, `[R0-b]` — the suffixed form is supported dialect
   (the #316 decision, read by `check_merge_review_integrity.py`), and each
   suffixed identity publishes its own verdict — the canonical `POSITIVE`/
   `NEGATIVE` token on the `[R<n>]`-led line itself (the #311 decision,
   [AGENTS.md](AGENTS.md) section 6). The prefix states which responsibility and session
   the message represents.
6. **Merge back into `dev`** only once the findings are answered, and
   **not while a review round is in flight.** A round that has not reported is
   a round outstanding; merging past it is merging unreviewed code with a
   review thread attached.

   Twice this went wrong, and the two cases are not the same shape - which is
   the point. One merged with a round genuinely mid-flight; the other merged
   having met the bar, while review that was still happening went on to find
   three more blockers. The rule that covers both is that the merge waits for
   review to be **finished**, not for a quota of positives to be reached:

   | PR | merged | state at that moment | cost |
   |---|---|---|---|
   | #77 | 2026-08-16 18:10 | round 3 answered, a positive validation posted 32 min earlier - the stated bar was **met** | review did not stop there, and rounds 4 and 5 returned NEGATIVE afterwards (6 was positive): an ungraded refusal arm where mutating the code was silent, and a test that could not fail. Re-landed as #85 |
   | #86 | 2026-08-17 07:54 | a round running, which then found a hole in its own fix | three commits stranded on the branch; re-landed as #89, tracked by #87 |

   Both were recoverable and neither was noticed by anything except a reviewer
   checking by hand. The failure is silent by construction: `gh pr view` says
   `MERGED`, CI is green, and the branch still has commits ahead of the merge.
   Nothing in the lane compares those two facts unless step 7 does.

7. **Validate the candidate merge result, then prove containment.** A merge is
   a change nobody wrote and nobody reviewed, and *"Merge made by the 'ort'
   strategy"* is not evidence of anything. Before pressing merge, construct a
   candidate from the latest `origin/dev` and the reviewed PR head, then
   gate that tree exactly as Section 3 gates a hand-written one: full Verilator sweep,
   both repos' suites, behave, the lint ratchet, and Yosys. If the reviewed head
   directly descends from the unchanged base, its tree is the candidate merge
   tree; record both object IDs with the local gate results.

   A PR merged through a [batch](#23-batched-merges) uses the batch's candidate.
   That candidate gates the composed tree, not each member's own merge result.

   This is not defensive box-ticking. On 2026-08-16 two lanes independently
   added the *same* six AECP settings-face pins to `KL_pp_shadow.sv` — one
   tied off, one connected. Git reported **no conflict** and kept **both**,
   producing duplicate pin connections that would not elaborate. Nothing but
   running the tools on the merged tree could have found it. The same merge
   also silently re-armed a VERSION story describing commands that had been
   split out, and restored an inventory row for an opcode the engine no longer
   decodes.

   **After merge, check that it actually took the branch:**

   ```bash
   python3 scripts/check_merge_containment.py origin/<branch>
   python3 scripts/check_merge_containment.py --merged-prs   # the last 20 PRs
   python3 scripts/check_merge_review_integrity.py           # NEGATIVE merges / open Issues
   ```

   The two `check_merge_containment.py` commands need Git 2.39.0 or newer,
   the release that added `git patch-id --verbatim`; an older Git is refused
   by name before any verdict, and so is the script's self-test.

   Ancestry and linear replay prove historical landing.
   Later reversions do not revoke those existing proofs.
   Their `contained` diagnostics explicitly identify that historical claim.
   Exact path equality instead proves the current net-changed entries.
   A net-zero verdict proves only an empty source delta.

   [Issue #514's decision](https://github.com/kebag-logic/milan-fpga/issues/514#issuecomment-5789750055)
   adds an optional, separate linear retention check:

   ```bash
   python3 scripts/check_merge_containment.py --current-retention origin/<branch>
   python3 scripts/check_merge_containment.py --current-retention --merged-prs
   ```

   Each successful landing verdict keeps its own `contained` line.
   The option adds `retained` or `UNKNOWN` for current retention.
   It requires a nonempty, source-only linear range with exact replays.
   H and T below supply the replay and retention criteria.
   This optional arm excludes ancestry-only, squash-only and merge-shaped proofs.
   Empty net deltas also remain unmeasurable by this arm.
   These exclusions never revoke the separate default landing verdict.
   Unsupported or unmeasurable retention reports `UNKNOWN`, exit 1.
   Any unresolved target makes the optional command exit 1.
   Without the option, existing verdicts and exits remain unchanged.

   | Later change after exact linear replay | Historical inclusion | Optional current retention |
   |---|---|---|
   | Exact or partial reversion | Still proved | `UNKNOWN` for lost source changes |
   | Non-overlapping extension | Still proved | `retained` when T succeeds |
   | Intentional supersession or overlapping extension | Still proved | `UNKNOWN` when T fails |
   | Mode change | Still proved | Apply T's mode rule |
   | File-kind change | Still proved | Require exact entry identity |
   | Binary change or failed object measurement | Still proved | `UNKNOWN` when T is unmeasurable |

   Intentional supersession needs a separate public disposition.
   Commit messages and declared intent never prove retained bytes.
   A retention refusal does not itself establish an accidental regression.
   The default self-test exercises these examples and killing mutations.

   [Issue #423's decision](https://github.com/kebag-logic/milan-fpga/issues/423#issuecomment-5777210218)
   adds one final fallback after every existing arm declines:

   - **G1, exact shape:** exactly one source-only merge, two ordered parents.
     The second parent's sole parent must be the first.
     The merge tree must equal the second parent's tree.
     Additional merges, distant parents, octopus and resolution work remain excluded.
   - **H, historical replay:** every non-merge source commit needs a distinct replay.
     Existing whitespace-exact patch identities and touched-path postimages must match.
   - **T, current retention:** require exactly one merge base.
     Examine raw entries on the source's net-changed paths, unfolding renames.
     Identity requires matching mode, kind and object ID, including absence.
     Otherwise, tip and source must both be regular blobs.
     The ancestor must be absent or a regular blob.
     Regular modes are `100644` and `100755`.
     Tip mode must equal source mode.
     Alternatively, source mode must equal ancestor mode.
     Raw three-way merge must finish without conflicts.
     Its output must equal tip bytes exactly.
     Attributes, drivers, textconv and normalization provide no proof.
     Symlinks, gitlinks and other types require exact tip/source identity.

   G1/H rejection preserves the existing verdict.
   In that fallback, historical replay without T reports `UNKNOWN`.
   It names unproved current paths.
   Measurement failures also remain `UNKNOWN`; neither result clears containment.
   Exit codes remain 0/1/2, plus self-test cleanup status 3.
   Actual gPTP processor PR62 and published adjacent extension remain unresolved.
   This arm cannot prove arbitrary later semantic rewrites preserve work.
   Repeated-block controls provide bounded evidence, without a general alignment proof.
   The default self-test owns these controls and guard mutations.
   Git filenames and patches reach Git again as their original bytes.
   Other Git output that does not re-encode exactly counts as a failed command.
   Diagnostics quote filenames as ASCII byte literals in every locale.
   An in-process Big5 codec exercises this transport on every host.
   Big5 is not injective: it re-encodes `a1 fe` as `a2 41`.
   Fresh processes repeat it under UTF-8 mode, ASCII, Latin-1 and Big5.
   A fifth uses a strict UTF-8 locale; each prints a report through a real stdout.
   Latin-1, Big5 and strict UTF-8 use installed data or a disposable `localedef` output.
   Missing locale support is reported as `NOT RUN`.
   That notice supplies no validation evidence for that encoding.

   Reproduce the decision's patch hashes from exact raw diffs:

   ```bash
   git diff --no-ext-diff --no-textconv --no-renames <parent> <commit>
   ```

   Hash those output bytes with SHA-256.
   The decision records both original/replay pairs and their hashes.

   It exits non-zero and names the count when commits are left behind. Replayed
   against the two merge points in step 6 it reports **3** stranded commits for
   #77 and **4** for #86 - the latter is 3 as of that merge plus the one pushed
   during the #89 re-land. Nobody was told either number at the time.

   **Run it when the branch stops moving, not at the merge button.** Both
   incidents were *contained* at the instant they merged; the commits that
   ended up stranded were pushed afterwards as review activity continued. For
   #86 a round was in flight. For #77 the stated bar had been met, but review
   did not stop. A check run at merge time cannot see later pushes. The moment
   that catches them is the one where the card moves to *Done*. Once
   containment is clean, move the project item to *Done*; the merge closed the
   issue itself when the PR body carried `Closes #N`, so close it by hand only
   when it did not.

   `--no-fetch` disables Git ref refresh only. A `--merged-prs` sweep still
   queries GitHub for the merged PR list and branch timeline evidence.

   Its `--selftest` runs inside `scripts/run_all_suites.sh` next to
   `suite_tally.py`'s, so the tool cannot rot into a green that means nothing
   between merges. The check *itself* is still a thing a person runs: nothing
   here schedules a post-merge action. Every push to `dev` runs the hosted
   gates on the merge result (`rtl-fast.yml`, `rtl.yml`, `docs.yml` and
   `elaborate.yml` all subscribe `push: dev`; the event contract is in
   [docs/testing/CI_WORKFLOWS.md](docs/testing/CI_WORKFLOWS.md)), and the
   Verilator sweep carries this self-test with it, but no workflow runs
   `check_merge_containment.py --merged-prs`, so a live containment verdict is
   still rendered by hand.

   **Do not hand-roll it by reading `git log` output.** The script uses
   `git rev-list --count` and `git merge-base --is-ancestor` because one prints
   a single integer and the other answers only through its exit status: neither
   needs its prose parsed, so neither can be half-read or mis-scraped. #89's
   description claimed a fast-forward that was not one, off a `git log A..B`
   that came back empty in the author's terminal. A cause was proposed at the
   time and a later attempt could not reproduce it in twelve variations, so it
   stands unexplained - which is itself the argument. A check whose failure
   mode nobody can characterise is not one to build on, whatever the cause
   turns out to be.

   Three merge-specific traps worth naming, all paid for:

   - **Push the submodule before the superproject.** A superproject pin to a
     processor commit that only exists on a feature branch dangles the moment
     that branch is deleted, and `git submodule update` on a fresh clone fails
     with no useful message.
   - **A conflict in the µcode or the engine means re-running
     `protocol-processor/scripts/check_upc_map.py`.** A merge that lands the engine's dispatch
     constant from one side and the microprogram's entry point from the other
     does not fail to elaborate — the µCPU executes ROM fill and answers a
     well-formed response carrying garbage.
   - **The two long GitHub aggregates and their local gates are independently
     required.** `verilator-suites` and `yosys-portability` must both be emitted
     on the PR head and must conclude successfully for RTL/tooling-relevant
     work. A docs-only PR emits them as successful skipped contexts. Before the
     PR is marked validated, run both equivalent gates locally and record their
     results on the PR:

     ```bash
     suite_logs=$(mktemp -d)
     scripts/run_all_suites.sh "$suite_logs"
     syn/yosys/run.sh
     ```

     A hosted pass does not replace the local evidence, and a local pass does
     not waive the ruleset's hosted contexts.

Two board rules that go with it:

- **Backlog vs Ready is about decisions, not size.** A large task with settled
  scope is *Ready*. A small task with an open trade-off is *Backlog* until
  somebody makes the call — file the options and the recommendation in the
  issue rather than picking silently.
- **A superseded issue is moved to *In review*, never quietly closed**, with a
  comment saying what landed, where, and which acceptance criteria were **not**
  met. Closing it hides the divergence.

### 2.2 Lanes and traps

- **One lane = one worktree = one branch = one PR** (`~/milan-avb-multiwork`
  pattern). Never symlink `third_party/` or a processor into a worktree: a
  symlink escapes to the main repo and builds silently stale RTL. Never copy
  one in either: a copied tree without its submodule `.git` has no pin anyone
  can verify, and the gates that prove pins refuse it. Initialise the pinned
  submodules instead, as the next rule says.
- **A fresh worktree inherits no submodules, and the honest local bar needs
  four of them.** `git worktree add` does not initialise submodules, so before
  any local gate run, in one command:
  `git submodule update --init third_party/verilog-axis protocol-processor gptp-processor third_party/tsn-c-stack`.
  The first three are what the Verilator suites, the Yosys gate and
  [`scripts/lint_rtl.py`](scripts/lint_rtl.py) read, and are exactly what CI
  initialises for them. The fourth holds the firmware's ADP, ACMP and MAAP
  cores, which the `mbx` suite's co-simulation links (#697); CI's Verilator
  shards initialise it too. Two of them, the processor pair, are also what
  [`scripts/xvlog_gate.py`](scripts/xvlog_gate.py) analyses, and it refuses the
  same way -- but against the **gitlink** and then against the pinned **bytes**,
  so a standalone clone dropped at the path, a checkout moved off the pin, and a
  local edit the index has been told to keep quiet about are all refused, not
  counted. The gPTP shadow mutation campaign proves its gPTP processor and
  axis inputs against their gitlinks and pinned blobs too, and refuses a copied
  or off-pin tree. Lint now REFUSES (exit 2, not the
  ratchet-tighten exit 1) rather
  than under-count when one is absent (#186): a count over an incomplete
  resolution set drops findings and would invite a tighten to a number the real
  tree cannot meet. The `external` submodule is SSH-only and no sim, lint or
  synthesis gate reads it, so it is deliberately NOT in that command.
- **Commits: one line, no trailers.** The private bench suite is referenced
  only as *the bench suite* (evidence token `BENCH`) in committed text —
  never by any external name.
- PRs use the template: Status / Description / how-to-reproduce / how-to-
  validate / DoD. **Self-test results go in a PR comment** — a comment is
  evidence, not approval. Maintainer merges by default.
- **`LAYOUTS`-style merges in [`tests/steps/`](tests/steps) are semantic, never
  marker-union**: rebuild each command's block from its owning commit
  verbatim (naive unions broke main twice; a third time gets you named in
  this file). The rule was written for the PDU-generator step file that carried
  the 1722.1 command layouts; that file went with the AECP/ACMP/ADP step suites
  on 2026-08-13, and the rule stands for whatever table-shaped step module
  replaces it.

### 2.3 Batched merges

[Issue #665's decision](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6939574513)
replaces repeated sync rounds with one composition.
It builds on the [one-candidate decision](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6939460730).
[Issue #940's maintainer decision](https://github.com/kebag-logic/milan-fpga/issues/940#issuecomment-6941861692) gives the reason for each detail.

Section 2.1 still governs every PR up to its two positive reviews.
This section governs how reviewed PRs reach the base branch together.

```mermaid
flowchart LR
    RV[2 positive<br/>at the PR head] --> FZ[frozen]
    FZ --> CO[compose once<br/>in order]
    CO --> CR[one composition review]
    CR --> CA[one full candidate<br/>bench gate on the same images]
    CR -->|finding| CO
    CA -->|finding| CO
    CA -->|clean| M[one merge]
    M --> C[containment<br/>for every member]
```

**Freeze.**

- Freezing applies only to a PR a maintainer has named in a batch.
- Such a PR with both positive reviews at its own head is frozen.
- An earlier positive counts when the other reviewer covers the later delta.
- A frozen PR takes no merge of the moving base.
- Nobody re-reviews it because the base moved.
- It changes only for a defect in its own change.
- That fix is re-reviewed under section 2.1, and the PR freezes again.
- An unbatched PR follows section 2.1 as before, and may merge the moving base.
- That base merge is reviewed under section 2.1 as new change.

**Batch.**

- A maintainer names the members and their order on a public Issue.
- A batch normally holds four to eight frozen PRs from one area.
- Order follows dependencies first, then the time each PR froze.

**Compose once.**

- One composition lane owns one branch, cut from the live base tip.
- It merges each member head in order, one `--no-ff` merge each.
- It resolves every conflict there, once.
- It never pushes to a member's branch.
- It repeats every measurement a member reported, on the composed images.
- It fixes only what composition breaks.
- It opens one PR and lists the conflicted paths of each merge.

**Check once.**

- The internal and the external reviewer each publish one composition verdict.
- Their review covers the conflict resolutions, the composition fixes and the composed measurements.
- `git show --remerge-diff <merge>` shows one merge's resolution exactly.
- The review does not reopen a member's own change.
- One full candidate runs on the final composed tree.
- It runs the builder bank and the full native bank.
- Any bench gate runs on the images that candidate built.
- The intermediate merges get no full candidate of their own.

**Merge once.**

- No review round may be in flight on a member or on the composition.
- The composition PR meets the protected merge bar like any PR.
- The composed tree must descend from the base tip at merge time.
- If the base moved, merge it in and run the candidate again.
- A maintainer authorizes the one merge.
- It is a merge commit, never a squash or a rebase.
- Each member head is then an ancestor of the base.
- GitHub therefore marks each member PR merged.
- Run step 7's containment and review-integrity checks for every member.

**Findings after composition.**

- Fix the finding on the composition branch, not on the member's branch.
- The composition review covers that fix.
- Allow one fix round per finding.
- If it fails, drop the PR that carries the finding.
- To find that PR, rerun only the failing units along the ordered merges.
- Rebuild the composition without it, then rerun the full candidate.
- Resolutions changed by the rebuild are reviewed again.
- A dropped PR returns to section 2.1, then joins a later batch.

**Not batched.**

- An urgent single fix follows section 2.1 alone.
- So does a change to shared infrastructure.
- That means gate tooling, harness grading and the mailbox contract.
- Such a change merges and settles before a batch is composed.
- Settled means clean containment and green hosted gates on the base.
- While a batch candidate runs, only an urgent fix may move the base.

## 3. Verification bar

- **Release campaigns:** [REQ-VER-06](REQUIREMENTS.md#8-verification-and-release-acceptance)
  requires a 24-hour soak and 200 unattended power cycles.
  An audio-integrity run with zero DUT-attributed glitches rides inside the soak.
  Both directions and CRF participate with the reference peer.
  The cycle mix is 100 idle and 50 journal-commit cold cuts, and 50 soft resets.
  A soft reset never stands in for a cold cut.
  Every cycle restores the eight Milan items and the binding.
  [TESTING.md 6d](docs/testing/TESTING.md#6d-unattended-campaign-vehicle)
  defines the plan, the per-cycle assertions and the negative controls.
  Retain image hashes, verdicts, UART transcripts, and wire and audio captures.
  Keep timestamped state snapshots and the temperature log too.
  Link dated findings and evidence from `docs/findings/`.
  Desk gates never discharge these physical release obligations.
- **The release gate for release PRs:** a release PR promotes a shipping
  candidate, the image that `main` is about to carry.
  Its body names the exact image hashes.
  It links that image's soak, audio and power verdict logs from `docs/findings/`.
  It links the negative-control runs as well.
  It does not merge while any REQ-VER-06 assertion lacks a measured `PASS`.
  `SKIP`, `NOT RUN`, a void audio run or a desk-only result is not a pass.
- Every functional RTL change ships with a self-checking Verilator harness
  under `tb/verilator/<name>/` (`make` = build+run, exit code is the gate).
  See [`docs/testing/TESTING.md`](docs/testing/TESTING.md) for the suite index and tiers.
- **Lint before you push**: `python3 scripts/lint_rtl.py --check` (~10 s,
  needs only the Verilator you already have). It sweeps every module in
  `hdl/` and fails on a **new** violation — today's 150 are grandfathered by
  a per-directory ratchet in [`scripts/lint.budget`](scripts/lint.budget) and
  printed in full, so the backlog is never hidden. Lowering an entry is a
  normal commit: `python3 scripts/lint_rtl.py && git add scripts/lint.budget`.
  Raising one is not an option — fix the finding, or add a `RULE_WAIVERS`
  entry naming the reason **and where the reason is recorded**.
  `--pragmas` alone is instantaneous and is the useful pre-commit hook:
  `echo 'python3 scripts/lint_rtl.py --pragmas' >> .git/hooks/pre-commit`.
- **Parse with Vivado's front-end before you push, on a bench box**:
  `python3 scripts/xvlog_gate.py --check`. The lint ratchet, the Verilator
  sweep and the Yosys gate all lower SystemVerilog through Verilator/sv2v, so a
  construct Vivado is stricter about (use-before-declaration is the first one
  found) is invisible to the whole bar (#132). The gate runs `xvlog -sv` over
  every tracked `.sv` **and** `.v` under `hdl/` and over the pinned control
  plane (`protocol-processor/hdl`, `gptp-processor/hdl`), ratchets today's
  findings in [`scripts/xvlog.budget`](scripts/xvlog.budget) keyed on identity
  so a compensating swap cannot hide, and SKIPS cleanly with a visible marker
  when no Vivado is present, so it is inert in CI and never a false green. Its
  `--selftest` runs in [`scripts/run_all_suites.sh`](scripts/run_all_suites.sh)
  next to the others. Two things to know before you run it (#224, #236):
  - **The processor population is the superproject's gitlink, proved byte by
    byte, or the gate REFUSES** (exit 2, before it enumerates anything, before
    the census and before the budget is read or written, naming the state, the
    expected and actual revisions and the remediation). The pin it accepts is
    exactly one index record at the path, mode `160000`, stage `0`. An
    unmerged gitlink is not one, whatever single SHA survives: any record at
    stage 1, 2 or 3, a `160000` stage beside a file or symlink stage, or a
    one-sided stage with nothing to merge it against. Nor is a path tracked as
    an ordinary file or symlink, nor contents committed as ordinary files
    under it. Nor, on the checkout side, is absent, empty, a file or a symlink
    where the checkout must be, uninitialised, a standalone clone sitting at
    the path, or a registered submodule at another revision.
    Same shape and same #186 reason as the lint refusal above. Check with
    `git submodule status` -- a `-`, `+` or `U` prefix is a refusal. The
    budget carries the two populations in **separate sections**, so donor debt
    is never traded against `hdl/` debt; a processor key is spelled
    `<submodule>:<path>` so this generated file is not read as a hand-written
    copy of the submodule source list.
  - **Once the revision matches, the SOURCES themselves are proved, not asked
    about.** The population is read from the pinned commit's own tree
    (`git ls-tree -r <pin>`), and every file in it must hash to the blob id the
    pin records, over the exact bytes `xvlog` opens. Every Git call contributing
    to that decision explicitly sets `GIT_NO_REPLACE_OBJECTS=1`: a mutable
    `refs/replace/<pin>` must not make `git ls-tree <pin>` read a different
    commit while `HEAD` still prints the pinned id. The real-Git self-test
    installs that substitution with its altered bytes on disk and requires a
    `modified` setup refusal in both modes, before census or budget write.
    `git status`,
    `git diff` and `git ls-files` are not consulted at all, because those
    answers are computed through the index and the index can be told to stay
    quiet: `git update-index --assume-unchanged` and `--skip-worktree` both
    hide a changed or deleted file from every one of them (`git -C <sub>
    ls-files -v` prints `h` and `S` for the two). So a hidden edit, a sparse or
    skip-worktree checkout, a dropped index record, and a symlink standing in
    for a pinned file are all refused -- not because each is enumerated, but
    because acceptance is a per-file hash equality none of them can produce.
    A checkout that is not the pinned bytes is a population the pin does not
    stand behind, and a default run would rewrite the ratchet from it (#236).
    The repository's own `hdl/` is deliberately NOT proved this way: it is the
    tree you are gating, so its bytes on disk are the population by
    definition.
  - It **analyses; it does not elaborate**, and one real class lives only in
    elaboration. Splitting a declaration-with-initialiser (`reg [7:0] r =
    8'd0;`) into a bare declaration plus a continuous `assign` is not
    equivalent, and `xvlog`, Verilator 5.050 under `-Wall`, `sv2v` and Yosys
    all accept the broken form silently. Only `xelab` rejects it
    (`VRFC 10-9171`), and no gate in this repository runs `xelab`. If your
    change moves declarations around, that construct has **no gate** -- check
    it by hand and say so in the PR.
- **A build input never lists the protocol-processor sources, it derives
  them**: [`scripts/pp_srcs.py`](scripts/pp_srcs.py) reads the submodule tree
  and emits the list, packages first (detected by reading each file for a
  `package` declaration, not by its name). Every consumer calls it --
  [`syn/yosys/run.sh`](syn/yosys/run.sh),
  [`syn/yosys/ooc.sh`](syn/yosys/ooc.sh),
  [`tb/verilator/milan_dp/Makefile`](tb/verilator/milan_dp/Makefile),
  [`sw/litex/milan_soc.py`](sw/litex/milan_soc.py),
  [`syn/ooc/pp_shadow_ooc.tcl`](syn/ooc/pp_shadow_ooc.tcl) and
  [`syn/ooc/dp_srcs.py`](syn/ooc/dp_srcs.py) -- and each takes the exit status
  rather than discarding it, because the script refuses to emit an empty list
  and an empty list builds cleanly while proving nothing. `--check` fails if
  any tracked file outside the script's `PROSE_OK` table names a submodule
  source literally, so a new build input is caught the first time it names one
  and no consumer list has to be maintained. Prose that legitimately cites a
  source path adds the **exact literal** to `PROSE_OK` with its reason; a
  whole-file exemption is not available, because that is how a cited path
  becomes a hand-written list again. `--selftest` drives the check over
  synthetic trees and runs in the same CI step, so the gate cannot rot into a
  green that means nothing.
- **A `// verilator lint_off X` needs a justification**, exactly like a
  tied-off input does — an unexplained suppression is the same defect class
  as an unexplained tie. Put the reason next to the code AND a
  `PRAGMA_WAIVERS` entry in [`scripts/lint_rtl.py`](scripts/lint_rtl.py); the gate fails without
  one. The waiver code must be the **last token on the line**: a trailing
  `// prose` comment builds under Verilator 5.050 and does not build under
  5.020, which is how four suites became unbuildable once.
- Coverage-matrix rows ([`docs/testing/`](docs/testing)) only move ✅ with a runnable test.
  Prefer real-wiring-path tests over unit mocks.
- **Measure, don't assume**: no number from a comment or model drives a
  decision. HW counter first; measure before AND after; a TB-green
  integration change still owes a datapath-regression run
  ([`tb/verilator/milan_dp`](tb/verilator/milan_dp)).
- Timing claims need the full cell recipe (config + directive + seed); a
  bare WNS number is not reproducible. 3×32-thread Vivado discipline:
  single configs become 3-directive sweeps, keep best WNS.

## 4. Bench discipline (the expensive lessons)

- AX boot probes need **≥ 8 min** windows (power→network ≈ 7 min); a probe
  timeout is not a dead board.
- QSPI: never overwrite a slot without the current content dumped to disk
  first; regenerate every consumer's window map from the build's `csr.csv` on
  ANY gateware block-set change (CSR-rot rule,
  [`docs/integration/QSPI_FLASHBOOT.md`](docs/integration/QSPI_FLASHBOOT.md)).

## 5. Code quality


The rules above are the HDL house style, the lane and the verification bar.
The cross-language maintainability contract - one primary responsibility per
unit, explicit control flow, one source of truth, and the rest - lives in the
[code quality guide](docs/development/CODE_QUALITY.md), which also carries the
governing rule for cleanup:

> Leave touched first-party code at least as clear, small, and well-tested as
> it was, but do not broaden a functional change into an unrelated rewrite.

Cleanup that preserves behavior is a change of its own, reviewable on its own.
A functional change carries no repository-wide formatting, mass rename or
opportunistic refactor outside its stated scope.

Four of its rules are the per-language idiom contracts, and new code in each
language follows its own immediately:
[SystemVerilog](docs/development/CODE_QUALITY.md#rule-10-prefer-idiomatic-systemverilog),
[C++ and C](docs/development/CODE_QUALITY.md#rule-11-prefer-idiomatic-c-and-c)
(the isocpp C++ Core Guidelines; a Verilated model is owned by
`milan::tb::Model<T>` from `tb/common/verilator_harness.hpp`, never by a naked
`new`), [Python](docs/development/CODE_QUALITY.md#rule-12-prefer-idiomatic-python)
and [shell](docs/development/CODE_QUALITY.md#rule-13-prefer-idiomatic-shell).
Each is gated in the documentation workflow, and each carries a ratchet file
beside its gate that only moves downward.
## 6. Documentation wording and privacy

`scripts/docs_check.py` enforces a wording deny-list over every committed
markdown file (fences and history pages included) and an identity/privacy
scrub over every tracked text file — code comments, scripts and configs
included. The rules behind them, so a finding is fixable without
reverse-engineering the regex:

- **Bench equipment is named by role, never by vendor or product**: write
  **the DUT**, **the reference peer**, **the bench AVB switch**. This applies
  to code comments and scripts as well as prose.
- **Compliance references cite the specification clause** — `(Milan Section 5.4.2.11)`,
  `(IEEE 1722.1 Section 7.4.42)` — never an external test-plan document or its item
  numbering. The internal bench suite is referenced only as *the bench suite*
  (evidence token `BENCH`), and its per-item rows are written `item N.M`;
  the `es-N.M` spelling stays inside the private registry, out of
  committed docs (its in-tree machinery left with the retired campaign
  runner).
- **No bench-identifying information**: hostnames, home paths, bench subnets,
  USB serials, interface names. Use placeholders (`<peer-host>`,
  `$STANDARDS_DIR`, `$HOME`-relative forms); the same gate's local-info sweep
  catches the known shapes.
- Extending the list is a normal commit: add an identity-token rule in
  [`scripts/docs_check.py`](scripts/docs_check.py) — the token **assembled
  from code points like the existing ones, never spelled out** (the gate scans
  itself), the rule in `IDENTITY_RULES` so it sweeps every tracked text file,
  and a planted fixture in `scrub_selftest` so the arm count proves it fires —
  then scrub the tree in the same commit, so the gate never lands red.

### 6.1 The em-dash rule

No U+2014 (the em dash) in any text a branch writes: prose, headings, table
cells, fenced text and the separator of a Contents entry. Write `--`, ` - `,
a colon or a plain sentence instead. One exemption: a Contents label that
`scripts/gen_toc.py` copies verbatim from a heading the page already had at
the branch's base, because rewording such a heading moves its anchor and
breaks every link into it. The exemption is decided by PROVENANCE: a line
qualifies only when it is byte-identical, at its own position, to the line
`gen_toc.py` renders for that page, and even then only its label span is
exempt, so the entry's link target, separator and description are judged.
Anything a person wrote by hand is judged wherever it sits, which is why a
copy of a Contents block written inside a fence, an indented code block, an
HTML comment or a raw HTML block is judged whole: nothing renders it as
navigation, and the generator did not write it. Existing pages are not
rewritten for this rule.

Which headings a page has, and which lines are navigation, is the answer of
the renderer GitHub uses, not of a reader this repository keeps. `gen_toc.py`
parses the page with cmark-gfm through the `cmarkgfm` binding and parses the
HTML it emits with html5lib, both pinned with hashes in
[`tools/markdown/requirements.txt`](tools/markdown/requirements.txt) (#437,
#516). A heading is listed only when it survives both stages. So a heading
inside a fence, a raw HTML block or a comment authorises no label, and neither
does one that a raw `<!--`, an open attribute value or a `<select>` hides. A
setext heading and a heading inside a list item, a block quote or a referenced
footnote are listed, and their anchors follow the same rule as every other
heading's. An ATX heading's label is still read off its own line, so every
existing label is unchanged. A setext heading's label is its rendered text.
Install the lock before running the gate or the generator
(`python3 -m pip install --require-hashes -r tools/markdown/requirements.txt`).
Both refuse to answer without it, and both refuse any other release.
[`scripts/gen_toc_shapes.json`](scripts/gen_toc_shapes.json) records GitHub's
rendering of every page #437 and #516 were judged on, and the self-test
compares the renderer with each one. Its file-view pages also carry GitHub's
anchors, and on each the self-test requires every heading listed, label and
anchor, to be one GitHub shows.

Four limits remain, and each one withholds a heading; none can grant an
exemption:

- A heading written as raw HTML (`<h2>`) is not listed, although GitHub
  renders it.
- The renderer marks its own elements with a position attribute, and a page
  could make the HTML parse read that attribute on an element of its own.
  Raw HTML can spell it in any letter case, and text can spell it through a
  character reference or a backslash escape. So a page is read as rendering
  nothing when its HTML, rendered without positions as GitHub renders it,
  spells the attribute in any letter case. A page whose own text spells it,
  in any letter case, is also refused by name, as a page carrying a refused
  character is: the generator leaves it alone and the gate exempts nothing
  on it.
- A page whose HTML nests an element more than 200 deep is read as rendering
  nothing. Where GitHub nests an element 256 deep, that element's content and
  everything after it are lost, and the pinned renderer loses nothing. No
  tracked page nests an element deeper than 8.
- GitHub opens a referenced footnote's section with a visually hidden
  `Footnotes` heading that the pinned cmark-gfm does not emit, so no such
  heading is listed. Of the recorded `gfm` renderings, this is the one the
  renderer does not reproduce.

The recorded renderings are the Markdown API's `gfm` mode, which #437 names.
GitHub renders a repository file through the API's `markdown` mode, and that
mode reads some raw HTML differently. Measured on 2026-09-23 over the 352
pages then recorded and 700 generated ones, it differed from the renderer on 8,
each involving a processing instruction (`<?`), a `<select>` or an `<xmp>`.
On 2 the renderer lists headings after a processing instruction that carries
a `<!--`, which a file view hides: an escape. On 4 it hides headings after a
`<select>`, an `<xmp>` or an unclosed processing instruction that a file view
shows: withholding. On 2 a heading carrying a processing instruction reads
differently. No tracked page carries any of the three as raw HTML.
The gate judges the lines a change ADDS, never the tree, so a page that
carries the character keeps it until a change touches those lines.

`scripts/check_em_dash.py --base <rev>` is the gate. It diffs `<rev>` against
`HEAD` over every tracked `*.md` (renames followed, every page compared as
text whatever a `.gitattributes` entry says, a page git will only report as
binary refused rather than counted clean) and refuses each added
line carrying the character outside the exemption, which it decides from the
headings of the BASE version of the same page, never from the label text
alone: a label mirroring a heading the same change introduces is refused
with its heading. Its planted controls run before every verdict. Locally,
pass the merge base:

```sh
python3 scripts/check_em_dash.py --base "$(git merge-base origin/dev HEAD)"
python3 scripts/check_em_dash.py --selftest
```

A generator that writes committed Markdown owes the rule too, because its
regeneration is mandatory and the lines it adds are judged like any others:
[`docs/traceability/gen_module_matrix.py`](docs/traceability/gen_module_matrix.py)
renders an empty test or clause cell as `--`, and its own controls fail if a
row it emits spells the character.

The docs workflow DERIVES the base: for a pull request it fetches the base
branch and takes the merge base against the checked-out tree, because GitHub
freezes `pull_request.base.sha` when the request opens while the job builds
the merge into the current base tip, so the recorded oid attributes to the
branch every line merged into the base since. A push judges from its own
`before` SHA, and an event carrying neither is refused rather than guessed
at.

The first fast-forward of `main` after the gate landed judges every commit
since the previous one, so that one push is red on this step.

Regenerating the Contents block of a page whose separator is still the
em dash adds entries the gate refuses: switch that page's separator to `--`
(every entry line becomes an added line, and each is judged), then rerun
`gen_toc.py --write`. Rewrite the entry DESCRIPTIONS in the same pass where
they carry the character: 102 entries on 45 pages do, and the description is
judged like any other added text. A block written for the first time uses
`--`. Provenance follows the generator's own page population: the two
documentation indexes it skips, the historical tree and any page another
generator owns carry no generated navigation, so nothing on them is ever
exempt.

Status claims in prose are separately machine-judged against the
[Milan feature status ledger](docs/reference/MILAN_FEATURE_STATUS.md); the
per-clause compliance position lives in the
[compliance matrix](docs/reference/MILAN_COMPLIANCE_MATRIX.md) and moves only
with a named, runnable gate or a dated measurement.
