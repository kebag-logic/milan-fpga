# HANDOFF — #962 round 2 (A874)

Status: **REVIEW READY at `b6f330a19180f281245f578d8ccfcb7314658422`** (2026-11-30 13:00 CET). The desk work is done.
ETA:
- Vivado 8x8/2if fit: owed. The drive is armed and starts when lane gptpsw's running route clears.
  It runs three directives serially, roughly 1 to 2 h each at this host load.
- `run_all_suites.sh` and `syn/yosys/run.sh`: owed before the draft is marked ready. They are not started because of the
  8-job cap beside the route.

Checkout: $LANES/962-mac2, branch 962-second-mac, tree clean. Nothing pushed, nothing posted.
Report: REPORT-962-r2.md. PR body: PR-962-r2-body.md (stacks on #966; no footer). The REVIEW READY comment text is in
COMMENT-962-r2-review-ready.md, for the manager to post. Issue drafts: ISSUE-DRAFT-turnaround.md, ISSUE-DRAFT-rx-unstamped.md.
Earlier handoffs: HANDOFF-r1.md (round 1), HANDOFF-r2.md (the 11-29 STOP).

## This session (12:05 to 13:00)

- Phase 4 reran at `61a9189c` after the 11:1x park: dp_mutants 4 of 4 killed, gptp_sw_mutants 15 of 15; head unchanged, tree clean.
- Ruling criteria met at `61a9189c`:
  - if0 at 2if = 1if to the digit, in all roles;
  - if1 locks in 2.5 / 3.1 s, worst 82.0 / 94.9 ns, steady within 0.78 / 0.01 ns.
- `02f83c9a`: SECOND_MAC.md's round-2 evidence is now judged against the one-interface product run.
- `b6f330a1`: lane gptpsw's `80893b97` merged clean (a firmware test, a mutant list, one doc line).
  - Identity against `80893b97`: 0 differ, control 4 of 4, restore 0. Gates: 14 of 14 rc 0.
- Receipts: receipts/r2/drive-61a9189c and receipts/r2/merged-b6f330a1; INDEX.md has a round-2 section.

## Running (left armed on purpose)

- `vchain.sh` → `vdrive2if.sh` (pid of the drive: `pgrep -f vdrive2if.sh`). It is serial behind
  `gptpsw-int/tools/rbuild.sh` and #1032's `gbuild.sh`, with a 300 s settle. It runs at MemAvailable ≥ 35 GB via
  vivado-slot.sh and stops at /data < 15 GB.
- It builds from worktree `$VALIDATION_STORAGE/mac2/vwt` at `b6f330a1`, the exact review head.
- Results: `$VALIDATION_STORAGE/mac2/viv/drive.out`. Then read `viv/build_<D>/gateware/*timing*.rpt` against #818's floor
  (WNS ≥ +0.030 ns, WHS ≥ 0). If no directive meets it, that is a STOP for the manager.
- To cancel it: `pkill -f vdrive2if.sh` (the chain has nothing else queued).

## If lane gptpsw moves again

Merge its new head. Rerun `IDENT_OUT=<new dir> bash scripts/ident3.sh`, with base2 moved to that head first, then
`scripts/gates.sh <abs dir> <head>`. If the delta reaches a bench or image input, rerun the drive (`scripts/evidence.sh`
with a fresh `ev/`).

## Cleanup when the lane closes

Remove with a log entry first:
- the worktrees `$VALIDATION_STORAGE/mac2/base2` and `$VALIDATION_STORAGE/mac2/vwt`, with `git worktree remove --force`;
- the scratch dirs `ev`, `ev2`, `ident3` and `ident4`.

Scratch is now about 0.5 GB of 4 GB.

REVIEW READY b6f330a19180f281245f578d8ccfcb7314658422
