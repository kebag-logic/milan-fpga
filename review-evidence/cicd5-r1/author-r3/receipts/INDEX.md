# Receipts: CICD round 5 (lane cicd5, branch cicd5-1129, base dev-soft-core 287bf06f)

Local runs were units at CPUWeight 20 on a host loaded past its 96 CPUs (load 115 to 180).

## gates/ - every touched gate in a clean clone of the head (`summary`, one log each)

At the final head `916f68b0`: 35 of 35 rc 0, including the gated `ci_tool_inventory.py --check` in a clone at another
path. `gates-8f66f777-summary` is the first session's head (the walker check still refused there);
`gates-af26b002-summary` is the head the clean-clone sweep caught with host paths in four patterns, fixed before
the final replay.

`gates-b7294a98/`: an earlier head's sweep. Its two failures are fixed at the head:
- `ci_gate_workflows_selftest` held worker 4 to the saved-state writer alone;
- `docs_inventory` wanted `DOCUMENTATION_AUDIT.md` regenerated.

`per-commit.txt`: `ci_gate_workflows.py --check`, `ci_events.py --check` and `docs_inventory.py --check` at each of
the fourteen commits, each rc 0.

## 922/

- `workflow-reference.txt`: no workflow named `gen_mailbox.py` at the base; the step at the head.
- `planted-hand-edit.txt`: a hand edit of MAILBOX_CONTRACT.md fails `--check` by name.
- `planted-step-removed.txt`: the step removed fails both contract checks.
- `clean-head.txt`: the clean tree passes.

## 720/

- `base-test_sim_pool.log`: 16 of 17 at the base; the inventory arm lacks three legs.
- `base-backpressure-hang.log`: the recipe controls hang (outer `timeout 300`, rc 124).
- `step1-named-failures.log` ... `step5-gate-driver-pass.log`: each commit's evidence, in order.
- `plant-inventory-break*.log`: `split` removed from `ORDINARY_CASES` fails three named runs. This was run with the
  first driver and again with the final one.
- `plant-bound-no-verdict.log`: bounds of 1 s produce `NO VERDICT` lines by name.
- `control-times.txt`: each run's seconds (`test_sim_pool.py` 53 s, the slowest control 3.4 s, at load 130).

## 723/

- `gate-at-base-builder.txt`: the flag gate fails on the base builder at `ctrl_image_runtime.py:36`.
- `gate-at-fix.txt`: it passes with the fix.
- `probe.c`, `probe-base.link.log`, `probe-head.link.log`: a 64-bit-modulo image fails to link on
  `__stack_chk_guard` with the base runtime and links with the fixed one.
- `runtime-objects.txt`: the stack-protector references in the base archives. Base against fix, only
  `umoddi3.o` and `moddi3.o` differ. Against `runtime_ssp.py`'s archives, every object and archive member is
  byte-identical.

## 838/

- `check-at-base.txt`: base refusal (`changed declared script 'sw/builder/endstation_builder.py'`), no workflow.
- `base-list.txt`: the tool's list, 74 stale and 1 missing.
- `stale-screen.txt`, `pin-origins.txt`: each pinned version found in history, and the lines added since.
- `before-repin-list.txt`, `repin.txt`: the re-pin and drop, through the tool.
- `check-after-refresh.txt`: the walker's first refusal is now the shell form (blocker 1). The walk took
  0:50 wall and 46 s CPU.
- `plant-stale-digest.txt`, `plant-missing-file.txt`: each fails `--list` by name.
- `discovery.log`, `discovery-decisions.jsonl`: the refusal-by-refusal walk in a scratch worktree, with every
  provisional decision. Steps after "SCRATCH" ran on a walker patched to continue (diagnosis only).

## 838-walker/ - the walker extended and measured in the CI image (#838, resumed round)

- `baseline.json`, `baseline.log`: `ci_differential.py --run` in image `sha256:68331c79…` at the old walker, which
  reproduces the committed receipt's verdicts.
- `receipt-final.json`, `final*.json/log`: the runs after the change (236 of 236).
- `identity-baseline-vs-final.txt`, `identity-committed-vs-final.txt`: fixture by fixture, every earlier outcome kept
  (`tools/compare_receipts.py`).
- `check-at-final.txt`: the gated `ci_tool_inventory.py --check`, rc 0, 135 s CPU.
- `enumerate.uniq`, `forms.jsonl`: every refusal the scratch-patched walker recorded in one pass; `decisions.jsonl`: each
  provisional and reviewed decision; `finalize.log`: the repin, census, image run and inventory sequence.

## 1008/ and hosted/

- `litex-member-seconds.txt`, `litex-artifacts/`: each LiteX member's verdict-row seconds in the leg receipts of the
  three elaborate runs since #1019 (downloaded artifacts, read as JSON only).
- `litex-redeal-projection.txt`: each LiteX worker projected after the re-deal (`tools/project_litex.py`).

- `hosted/`: every run since #1019's merge whose head contains it (`tools/measure_hosted.py`, read-only).
  `durations.tsv` holds the per-job windows and `minutes.tsv` the runner-minutes.
- `steps-over-budget.txt`: per-step windows of the over-budget jobs.
- `hosted-success-only/`: the first cut, successful runs only, not filtered by ancestry; not used for figures.
- `1008/over-budget.txt`, `1008/rtl-full-shard-steps.txt`, `1008/ANALYSIS.md`: the measurement and the plan.

## tools/

- `measure_hosted.py`, `steps.py`: the hosted measurement.
- `gates.sh`: the sweep.
- `time_controls.sh`: the per-control timing.
- `pin_origins.py`: finds each pinned version in history.
- `plant_838.sh`: the #838 plants.
- `discover_refusals.py`: the scratch discovery loop. It is not committed, and its decisions were reviewed before
  any entered the table.
- `apply_enumeration.py`: the reviewed decisions from the enumeration, applied to the table and census.
- `finalize_838.sh`: repin, census, image run, receipt and inventory, in order.
- `compare_receipts.py`, `project_litex.py`: the identity comparison and the LiteX projection.

## disk-cleanup.log

Every `rm` and `mv` of the first session, logged before it ran; four are marked LATE. Since the resume, removals
and moves go through `logged-rm.sh` and `logged-mv.sh` into the shared log
(`2026-09-23/disk-cleanup.log`, entries tagged `[A880]`); three more are marked LATE there.

## round2/ (answers to the reviews of `916f68b0`; `../REVIEW-READY.md` cites each)

- `f1-*`: the `Entity shape gate` at `916f68b0` (rc 1), after the classification (239 of 239), and a planted
  unclassified form (still refused).
- `f2-*`: the generator refusing the old step order once `ci_tool_inventory.py` is a reader; the gated walk with
  `docs-gates-0`'s exact submodule state.
- `f7-*`, `f7r975-*`, `f7r976-*`: the bound's leftovers (the reviewer's 1 s probe, and the hung-leg plant before,
  after and at the head); the driver's argument refusal; the driver passing whole after the fix.
- `723/`: the reviewer's `probe_723.sh` before the fix, its retargeted copy after (`probe_723-retarget.diff`), and
  `plant_723.sh`'s six further plants before and after.
- `walker/`: the reviewer's `probe_walker.py` before and after the walker fix.
- `838-reasons/`: the three executing-builtin rows' reasons before and after.
- `reviewer-probes/`: R976-1's probes re-run at `8bad2b6b` (720, 838, 922, walker as published; 723 and the
  self-test mutations retargeted).
- `sweep-head/`, `sweep-base/`: every `run` step of the docs workflow's jobs at `8bad2b6b` and at `287bf06f`
  (`tools/docs_steps.py`).
- `per-commit/`: each round-2 commit's contract, inventory, digest, flag and doc-style checks.

Round-2 tools in `tools/`: `plant_723.sh`, `probe_723-retargeted.sh`, `probe_selftests-retargeted.sh`,
`reviewer_probes_r2.sh`, `docs_steps.py`, `sweep_r2.sh`, `per_commit_r2.sh`, `per_commit_inventory.sh`.
- `selftests/`: the CI self-tests no docs step runs, at `8bad2b6b` (`tools/selftests_r2.sh`).
- `sweep-head-afea/`: the docs steps `afea16b0` could affect, re-run at it.
- `at-afea16b0/`: the #723 probes, plants and self-test mutations re-run after the flag gate's rewrap.
- `per-commit/py-idiom.txt`: the Python idiom gate at each round-2 commit; `per-commit/finalize-afea16b0.log`:
  the image run and gated walk for the last commit.
- The 05:44 host reboot cut the sweeps after step 24 and the per-commit walk after two commits; each `NOTE` says
  which part is from the resumed run. `tools/docs_steps.py` gained `DOCS_STEPS_ONLY` for that resume.

## round3/ (answers to the reviews of `afea16b0`; `../REVIEW-READY.md`, round 3 first, cites each)

- `f1-*`: the runner tests under `SIM_JOBS=4` at `afea16b0` (15 of 29 FAILED) and after (PASS); R975-2's
  `repro_sim_jobs.sh` before and after; the new arm failing by name once `SIM_JOBS` leaves `INHERITED`.
- `f2-*`: both reviews' flag-gate probes before and after (retargeted, `probe_*-retarget.diff`); the idiom gate's
  refusal of the shell-string plant.
- `f3-*`: R975-2's walker probe before and after.
- `finalize-838.log`, `build.log`: the image run (244 of 244) and the scripted build of the four commits
  (`tools/build_r3.sh`), each commit's tables brought to its own tree.
- `jobs/`: the generated docs workflow's seven gate jobs replayed at `663a73cb` (`tools/docs_jobs.py`): 75 of 75
  steps rc 0. `jobs-c93508fd/`: the first replay, at an earlier build, which found the bare-metal mask gap.
- `checks/`: each round-3 commit's checks (`per-commit.txt`) and the reviewers' probes at the head
  (`tools/round3_checks.sh`); `probe_720-retargeted*`: R976-1's old-wait plant retargeted to the moved harness.
- `selftests/`: the CI self-tests no docs step runs, at `663a73cb`.

Round-3 tools in `tools/`: `docs_jobs.py`, `build_r3.sh`, `round3_checks.sh`, `probe_flag_gate_mutants.sh`,
`probe_723_flag_gate-retargeted.py`, `probe_rv32_flags-retargeted.py`, `probe_720-retargeted.sh`. The mutant probe
and `plant_723.sh` refuse a checkout with uncommitted changes, since each restores by `git checkout -- .`.
