<!-- Start the visible PR body with your role/session prefix, for example [A1]. -->
[A<n>]

## Contents

- **[Status](#status)** -- Green/WIP/blocked, test tally, and `branch` -> `dev`.
- **[Linked Issue / roles](#linked-issue--roles)** -- Public task, executor, and independent reviewers.
- **[Description](#description)** -- What changed and why.
- **[Authoritative references](#authoritative-references)** -- Requirements/specification clauses and docs.
- **[How to get into the same state](#how-to-get-into-the-same-state)** -- Copy-pasteable checkout/dependency/environment commands.
- **[How to validate](#how-to-validate)** -- Exact reviewer commands and expected result.
- **[Local CI (mandatory)](#local-ci-mandatory)** -- Head, run-record SHA-256, result, skipped jobs and event of the signed act run.
- **[Known limitations / out of scope](#known-limitations--out-of-scope)** -- What this deliberately does not do, and why.
- **[Definition of Done](#definition-of-done)** -- The merge bar from [CONTRIBUTING.md](../CONTRIBUTING.md).

## Status

<!-- Example: GREEN — 42/42 suites pass — issue-157-foo -> dev -->

## Linked Issue / roles

Closes #
Relates to #
<!-- `Closes #N` is the GitHub keyword form: `dev` is the default branch since 2026-08-22, so the Issue closes when this PR merges; name an Issue this PR must not close under `Relates to`. -->

Executor: `[A<n>]`
Internal cleared-context reviewer: `[R<n>]`
External reviewer: `[R<n>]`

## Description

<!-- What changed and why? Prefer a short table or bullets for touched pieces. -->

## Authoritative references

<!-- Requirements, IEEE/Milan clauses, architecture docs, interface contracts. -->

- 

## How to get into the same state

```sh
# Exact commands to reproduce this branch and environment.
```

## How to validate

```sh
# Exact command(s) a reviewer runs to check it.
```

Expected result / pass criteria:

## Local CI (mandatory)

<!-- No PR is reviewed or merged without a successful signed local CI run, the runner's default, taken at its current head right after the PR is marked ready. A run taken while the PR was a draft never counts. Each push needs a new run; update these lines. Review does not wait for hosted runs, but merging still needs them to pass. -->

- Head: `<full commit>`
- Run record SHA-256: `<sha256 of the signed manifest.json, not of ci-manifest.json>`
- Result: `success` | `failure` (failed: `<job>`, ..., or the refusal or exit reason)
- Skipped jobs: `<job>`, ... | none
- Event in the run's log: `ready_for_review`, `draft=false`

## Known limitations / out of scope

- 

## Definition of Done

- [ ] Linked Issue acceptance criteria are satisfied
- [ ] New or changed behavior has self-checking tests
- [ ] Required local verification bar passes
- [ ] A successful signed local CI run (the default, taken right after marking the PR ready) names the current head, and its run-record SHA-256, result, skipped jobs and event are above
- [ ] Self-test evidence is posted in a PR comment
- [ ] No undocumented requirement or interface change remains
- [ ] Internal cleared-context review is positive
- [ ] External review is positive
- [ ] Blocking and major findings are fixed and re-reviewed
- [ ] No review round remains in flight
- [ ] Candidate merge result is validated per [CONTRIBUTING.md](../CONTRIBUTING.md)
- [ ] Documentation is updated where needed
- [ ] Post-merge containment will be checked before the Issue moves to Done
