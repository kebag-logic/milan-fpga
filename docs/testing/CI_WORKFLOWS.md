# CI workflow policy

The repository separates rapid pull-request feedback from exhaustive RTL
validation. This changes when hosted runners execute the long gates; it does not
reduce the local verification bar in [CONTRIBUTING.md](../../CONTRIBUTING.md).

Every job of the four workflows runs on the pinned hosted image
`ubuntu-24.04`, never on the floating `ubuntu-latest` (#784). The workflow
generators write that label, and the
[local act runner](#act-first-local-replication) replays no other. Hosted
`ubuntu-latest` moved to the `ubuntu-26.04` image, where the pinned CPython
3.12 wheels in `ci/constraints-ci.txt` do not install, so every pinned pip
install there fails at resolution.

## Contents

- **[Fast feedback](#fast-feedback)** -- What runs on every pull-request update and why docs-only changes avoid RTL tool setup.
- **[Exhaustive validation](#exhaustive-validation)** -- When the full Verilator and Yosys inventories run and how exact-head evidence is preserved.
- **[Nightly and manual dispatch](#nightly-and-manual-dispatch)** -- The cron on the tip of `dev`, how to start a run by hand, and the two situations in which an agent should.
- **[One authoritative SHA](#one-authoritative-sha)** -- How every job of a run is pinned to one tree, what the workers record, what the aggregates refuse, and the gate that holds the files to this page.
- **[Elaboration](#elaboration)** -- The two gate workers that install LiteX, check elaboration and run its simulations, and what makes the aggregate red.
- **[Pull-request state](#pull-request-state)** -- How draft and ready states control hosted long jobs without changing local responsibilities.
- **[Act-first local replication](#act-first-local-replication)** -- The mandatory signed local run at every ready PR head, the run record it signs, and what reviewers check.
- **[Protected merge bar](#protected-merge-bar)** -- The active ruleset on `dev` and `dev-soft-core`, its seven exact required contexts, and why its update policy is loose.
- **[Issue closing on merge](#issue-closing-on-merge)** -- What `Closes #N` does now that `dev` is the default branch, and what still waits for containment.
- **[Local commands](#local-commands)** -- The serial commands that remain the authoritative developer-side gates.
- **[Failure and cancellation semantics](#failure-and-cancellation-semantics)** -- How missing artifacts, superseded commits, and resumed work are handled.
- **[Source-tool cache provenance](#source-tool-cache-provenance)** -- Bind installations to release, source, and recipe digests.

## Fast feedback

[The fast RTL workflow](../../.github/workflows/rtl-fast.yml) runs on every
pull-request update and on every push to `dev`. It produces one stable
`rtl-fast` verdict from:

- conservative change classification;
- the fast pre-gate, `scripts/ci_pregate.py`, in the same job right after the
  classification, for RTL/tooling-relevant changes (below);
- ratcheted whole-tree Verilator lint for RTL/tooling-relevant changes;
- BDD conformance;
- a Yosys/sv2v elaboration smoke for `milan_datapath`, `KL_pp_shadow`, and
  `KL_gptp_shadow` when RTL or its tooling changes;
- the source-list checkers' own self-tests, and the two out-of-context read
  sets expanded for real, so a source `syn/yosys/run.sh` names and the tree no
  longer carries fails here rather than inside Vivado. Those read sets are
  printed by `run.sh --emit` rather than read out of it, and nothing in the
  record is filtered: a token that is not a `.sv`/`.v` source is refused, not
  dropped. The declaration of the top is resolved through `sv2v --top`, which
  this job installs, and through nothing else -- three models of the directive
  layer were each accepted and then broken by a construct they did not model
  ([R0] on PR #240, rounds one to three), so a missing front end is a refusal
  with no flag to soften it;
- the mailbox publication census, `publication-census` (#665), when RTL or
  its tooling changes (below);
- the split placement's crossing structure, `split-cdc` (#665), when RTL or
  its tooling changes (below);
- the split placement's wire timing in simulation, `wire-timing` (#665 S8,
  #868), when RTL or its tooling changes (below);
- the bare-metal control-plane firmware's host unit tests, `firmware-unit`
  and three mutation jobs (#665, #716), for relevant changes.
  They run the GoogleTest suites of
  `sw/firmware/ctrl` and `sw/firmware/ctrl_nvm` at every shipped shape, the
  two freestanding RV32 object builds, the tally listener's planted failure and
  crash, and the line and branch coverage ratchet with its planted cases
  ([the harness page](../../sw/firmware/gtest/README.md)). GoogleTest and
  GoogleMock are the runner distribution's `libgtest-dev` and
  `libgmock-dev`; the job prints the versions it installed and the gcc and
  gcov the ratchet is measured with. The RV32 SDK is the docs job's pinned
  cache and install. It precedes both required RV32 arms.
  Their freestanding headers exclude the SDK's hosted C library.
  The RV32 self-test plants header, ABI, and runtime-dependency defects.
  These builds report objects and frames, not linked-image bounds.
  F4 initializes the public lwSRP submodule at its exact pin.
  Each of the four jobs also initializes `third_party/tsn-c-stack`, the cores' submodule (#697).
  None runs a capture: the TSN stack boundary is `firmware-boundary`'s.
  The control gate includes lwSRP, SRP and its mutation campaign.
  The saved-state mutation campaign remains local (see [Local commands](#local-commands)).
  The tally listener's mutations (`tally_selftest.py --mutants`) also remain local.
  The job runs the tally listener's planted cases.
  The four jobs' budgets are in the table below (#716).
- the TSN stack boundary over the compiles of every builder it judges but
  those that need Verilator, `firmware-boundary` (#697), when RTL or its
  tooling changes. The step is
  `ctrl_boundary.py --require-rv32 --selftest --without verilator`, given no
  capture: the gate runs each builder of its own known set
  (`ctrl_configs.BUILDERS`) under one capture of its own, by its builds and
  not its suites, and judges that capture.
  The suite builders run by their `--build-only`: the control gate builds and links every arm's binaries and its RV32 build, the store's gate every shape's binaries and its RV32 build, and the coverage gate both gates' coverage builds.
  None runs a binary, plants a defect or measures anything; each ends `BUILT`.
  The RV32 self-test runs as it is: it compiles its planted cases and runs no binary.
  The fifth builder is `sw/litex/test_ctrl_memory.py --build-only`.
  It compiles the reset entry and links its probe.
  The job installs `sw/litex/litex_pins.txt` for its imports.
  This mode needs no CPU generation or SoC simulations.
  The sixth builder runs `stream_counter_f5.py --build-only` at both shapes.
  It compiles and links the firmware mailbox fixture without execution.
  Its own capture remains mandatory beside the other five.
  A builder dropped from the known set is still found by text, and refuses the gate by name: a program that names the firmware's tree must be a known builder or listed with why it need not be, even where another builder still runs it.
  So does a known builder the capture holds nothing of from a run of its own, though another builder's run compiles it, as the coverage gate's runs the control and store gates; two standing controls plant each.
  The builders found by text that compile only in a suite, the planted-defect campaigns and the coverage reader's planted cases, are listed with what they compile there (`ctrl_configs.SUITES`).
  The capture (`ctrl_capture.py`): a recording wrapper on `PATH` for every compiler has the real compiler expand each invocation and list what each source's compile reads, runs the real compiler unchanged and records both with its exit status.
  The gate judges exactly the sources the capture recorded as compiled, each by the compiler's own dependency output for that invocation: `-M` with the invocation's own arguments, directory and environment, and `-H`'s tree of what the source's own `#include` lines read.
  It builds no include path and lists no source: it classifies each file a compile read by where it lives.
  A compile of a firmware source reads no stack file outside `include/`, and no firmware file includes one in any compile; the firmware's sources include the saved-state store's and both images' own.
  A compile of a stack source reads, through its own `#include` lines, only the stack's files and the C implementation's headers, and no stack file includes anything else.
  The stack's tests reach nothing of this repository outside the submodule.
  It refuses a missing or empty capture, a known builder the capture holds nothing of, an invocation the compiler could not expand, and a source a passing compile compiled whose dependency output failed or is incomplete, by name.
  It runs the stack's own gate and the image builders under the capture itself.
  The builders that need Verilator, which this job has none of, are named and left out (`--without verilator`); `firmware-verilator` judges them.
  The stack's own boundary gate runs with gcc and clang.
  Every Makefile target that builds against the stack has the pin check as a prerequisite.
  Its pin controls refuse a stack off its gitlink or differing from it, in the MAAP differential and the AECP tools too.
  Every mailbox bench target that reaches the stack refuses a poisoned one on the pin check.
  Its controls compile planted copies through captures of their own, four at once, the hosted runner's CPU count, and the stack's own self-test runs beside them.
  The capture's recorder is compiled C; to each compile it adds a dependency pass, a preprocessing of that compile's source.
  The compiler's own expansion runs once for each distinct argument vector and is reused for the rest.
  Its budget is the job's own 30 minutes.
  On the runner's Ubuntu 24.04 with four CPUs, a replica of the step at `0a9c5fa8` took 682 s, 38% of 1800 s.
  Of that the builds took 614 s: the control gate's 299 s, the coverage gate's 226 s, the store's 80 s and the RV32 self-test's 9 s.
  The step later outgrew #998's budget (below): over fourteen hosted runs, 45147231523 to 45481508222, the job took 1302-1667 s and its builds 1033-1366 s, and run 45514146566's was cut at its 30-minute limit.
  So #1003 runs the builders in `firmware-boundary-capture`, two matrix legs, each on a runner of its own under a capture of its own (`--leg K/2 --capture-out <capture>`, `ctrl_runs.LEGS`).
  Leg 0 runs the control gate's build, leg 1 every other builder; each uploads its capture as this head's artifact.
  `firmware-boundary` needs both legs and runs none of their builders itself.
  It restores each capture at the path its leg made it at and judges both together (`--capture`, once per leg), with the image builders, the stack's own gate, the controls, the pin controls and the figures.
  The judgement is the whole run's: a local replica of the three jobs at one checkout path printed the same lines as the whole step, but for the eight builder lines the legs print, down to the same counts and verdict.
  Given one leg's capture alone, the gate refuses, naming each builder the other leg holds.
  The aggregate requires `firmware-boundary-capture` too: a failed leg skips the judge, and the capture's own result names the failure.
  The matrix keeps GitHub's own `fail-fast: true`, as every hosted matrix does (below): a failed leg cancels the other on every event, a fork's included, with no token, and its result still fails the aggregate.
  `ci_events.py` pins the matrix to one leg per entry of `ctrl_runs.LEGS` under `fail-fast: true`, the judge's need of the legs, and each job's 30 minutes.
- the same TSN stack boundary over the compiles only the builders that need
  Verilator make, `firmware-verilator` (#697), when RTL or its tooling
  changes: the mailbox bench at its `firmware-build` target, the MAAP differential
  with its self-test, and the AECP wire comparison at each processor
  reference it pins (`--every`: one interface at the processor's gitlink,
  two at the merged #69 revision, each tree taken from the processor
  submodule's own objects).
  The mailbox target compiles without executing its checks; the RTL worker owns
  the whole bench under the [mailbox ownership checks](MAILBOX_CI.md).
  Each runs by its own commands (`ctrl_configs.BUILDERS`) under the gate's own capture, with the pinned Verilator from the cache `verilator-lint` shares.
  The step is `ctrl_boundary.py --require-rv32 --selftest --only verilator`: the same judgement over that capture, with the controls that need it and the pin controls.
  Those controls replay the wire comparison's and the differential's own recorded compiles on a planted copy, and drop the wire comparison's compiles from the capture.
  It names the firmware builders and their controls as `firmware-boundary`'s.
  Each recorded compile is judged whole, in the job that ran it; `firmware-boundary` judges its legs' compiles from their captures.
  Its budget is the job's own 50 minutes.
  On a hosted runner at `5b4f6fbe`, before the dependency pass, the step took 438 s (job 114344992708) and the job 473 s, a fifth of the 40 minutes it had then.
  A replica of the step took 486 s on four CPUs of a shared host, where `5b4f6fbe`'s took 452 s, on the runner's Ubuntu 24.04 with its GCC 13.3, CPython 3.12.3, static GoogleTest 1.14.0 and clang 18.
  Of that, the bench took 58 s, the differential 143 s and the wire comparison at both references 215 s; the judgement and its controls took the rest.

Firmware work uses four independent jobs, each requiring `changes`.
The `rtl-fast` aggregate requires every job's result.
Failures and cancellations remain failures.
Each job retains the same relevance condition.

`firmware-unit` runs normal suites, saved-state tests, and RV32 controls.
It also runs the tally checks and complete coverage ratchet.
`firmware-control-mutants` runs the complete control mutation table.
`firmware-aecp-mutants` runs the complete AECP mutation table.
`firmware-srp-mutants` runs both SRP campaigns and pin controls.
The normal shard includes the SRP wire comparator self-test.
Both SRP interface campaigns retain F-INT's publication mutants.
The aggregate also requires the separate `publication-census-legs`, `publication-census`, `split-cdc` and `wire-timing` jobs.
It also requires the two TSN stack boundary jobs above (#697) and `firmware-boundary-capture` (#1003), which run none of the four phases.
All jobs verify the same pinned SDK.
Only that authenticated SDK is cached; builds remain fresh.

The fast pre-gate follows the scope step in `changes`, on RTL/tooling-relevant changes.
Every gate job of the workflow but `bdd-conformance` needs `changes`, so the pre-gate's refusal fails the run before any of them starts.
It reads the checkout and the changed-file list alone, and takes a few seconds.
It refuses a program that names the firmware's tree and that none of the boundary gate's lists names.
It uses `firmware-boundary`'s scope (`--without verilator`) and the code `ctrl_configs.held` runs on the capture (`ctrl_configs.unlisted_programs`).
It also runs the runtime builder, `ctrl_image_runtime.py`, with a compiler that only records its arguments, and refuses a compile that does not end with `ctrl_build.RV32_CODE_FLAGS` (#723).
`held` judges the RV32 compiles of the checkout's C sources in the capture the same way (`ctrl_configs.rv32_compile_reasons`).
It runs `scripts/check_tied_inputs.sh` and `syn/yosys/check_tap_purity.sh` whole and refuses any status but 0, because they read text and the Yosys sweep reaches them only after its last top.
The sweep fails on the first and only reports the second, so for tap purity the pre-gate is the stricter of the two.
When `changes` succeeds, `firmware-boundary` still runs after both capture legs and judges the same lists.
It warns about a Python module with no `__main__` block that names the firmware's tree and that no list names (`ctrl_configs.unlisted_modules`).
`firmware-boundary` refuses such a module unless it compiles in the capture, which its text cannot say.
A module that does compile there belongs in `ctrl_configs.MODULES`, so that it gives no warning.
It warns about a changed firmware C source, or header that defines a function, that `sw/firmware/gtest/coverage.ratchet` does not record.
It also warns about a recorded one the change deleted (`fw_coverage.unrecorded`).
These are warnings because only gcov establishes what the host suites measure.
No change, ratchet or changed-file list makes this half fail the step: one it cannot read is a warning too.
`firmware-unit`'s `fw_coverage.py --check` stays the verdict, and nothing writes the ratchet.
The step first proves its arms on planted files and texts (`--selftest`), and `scripts/ci_events.py --check` pins its condition and script.

| Job | Timeout | Hosted acceptance ceiling | Prediction ceiling |
|---|---|---|---|
| `firmware-unit` | 45 min | 1890 s | 1620 s |
| `firmware-control-mutants` | 45 min | 1890 s | 1620 s |
| `firmware-aecp-mutants` | 45 min | 1890 s | 1620 s |
| `firmware-srp-mutants` | 45 min | 1890 s | 1620 s |

Acceptance requires ten consecutive hosted runs within each 70% ceiling.
Before review, four-CPU measurements must predict each job below 60%.
Scale them using the original job's hosted-to-local ratio.
Include checkout, installation, cache, and completion overhead.
Issue #716 records measurements and the hosted acceptance table.

#1008 holds each firmware job and the census to #998's first budget, 1276 seconds, 30 minutes on a runner 1.41
times as slow (their figures are still largest windows, so #1301's 1125 seconds is the Verilator workers' alone), by running them as matrix legs (`scripts/ci_fast_legs.py`, applied by the generator; the templates
keep each complete command). Over the 20 successful hosted runs measured, the control campaign step took up to
2402 s, the AECP campaign 1554 s, the SRP campaigns 1789 s, firmware-unit 1880 s and the census 2657 s.
- `firmware-control-mutants` runs four legs, `firmware-aecp-mutants` and `firmware-srp-mutants` two each:
  `--campaign-shard INDEX COUNT` deals each live table in order, every defect to exactly one leg, and every leg
  runs its phase's controls (the SRP pin controls included). Each leg proves, through the real driver, that the
  legs together plant each defect of the phase once and that a dropped or a duplicated leg is refused.
- `firmware-unit` runs three legs, each step whole and unchanged on one leg: the tally proof and the
  control-plane suites, the saved-state suites, and the coverage ratchet.
- `publication-census-legs` runs nine legs: leg 0 checks every shape (`publication_census.py --check`), legs 1-8
  the self-test's arms, dealt by cost, each netlist rider beside its host (`sw/mailbox/census_legs.py`).
  Each leg uploads a receipt of its source, inventory, selection and verdicts. `publication-census` then judges
  the union: every arm exactly once and passing, the same source and inventory, and each rule's removal by the
  unchanged judge. A planted failed, missing or duplicated leg, a changed head, tree, inventory or selection,
  and a rule removal that escapes, are each refused. The legs and `split-cdc` restore the tree
  `yosys-tool` built (`fail-on-cache-miss`), so a cache miss builds Yosys once, not in each job; in 6 of the 20
  runs that build took 732-838 s of the census job's window.
Every matrix keeps GitHub's own `fail-fast: true`, so a failed leg cancels its siblings on every event, a
fork's included, with no token, and the matrix result fails the aggregate. The aggregate also requires
`publication-census-legs`, since a failed leg skips the judge. `ci_events.py` holds each matrix exactly,
the judge's need of its legs, the legs' 30 minutes and the aggregate's reading of each, in the generated file.
It also holds each campaign job to one `--campaign-shard "${{ matrix.leg }}" COUNT` whose COUNT is its own
matrix's leg count, and every other job to none: a COUNT above the matrix's would leave a share of the phase
in no leg while every leg passed.
No job's limit changed. The docs gates run on five workers: the firmware controls and both contract gates on
`docs-gates-3`, the saved-state writer on `docs-gates-4`, each step whole with its receipt (below).

`Datapath leg runner tests` (#720) runs both tests of `tb/verilator/milan_dp/sim_pool.py` on `docs-gates-0`.
They hold the runner on real processes and the `run` recipe's leg inventory, and build no model.
The step ends a run after 900 s, and the arm or control without a verdict then fails by name.
A runner that ends before a leg starts fails it at once.
Both took 93 s together on a loaded workstation (66 s and 27 s); the table below counts 120 s until a hosted run is read.

`Control timing hooks harness self-test` (#1257) runs on `docs-gates-0` too.
It takes about 57 s on two cores of a workstation, 81 s at the hosted factor of 1.41; the table counts 85 s until a hosted run is read.
The step does not trust the exit alone: it empties the evidence file and then asks for its last line, which the self-test writes only when both of its suites judged exactly the names in their lists.

`Starts of the long simulations and self-tests` (#1230) runs on `docs-gates-0` too: the check that [something starts each](TESTING.md#12-long-simulations-and-self-tests-and-what-starts-each), and the self-test of the night's runner on small stand-ins.
It takes 35 s on two cores of a workstation, 50 s at the hosted factor of 1.41, and most of it is waiting; the table counts 50 s until a hosted run is read.

`CPU load and row gate` (#1350) runs on `docs-gates-0` too.
It holds the control CPU's worst-case load to 0.80 at the three shipped shapes.
At 1x1 it holds the rows and the largest base of the polls as well.
At 8x8 10 of the 11 rows by every source are over their bounds at today's costs, at one interface and at two (#872), so they are not held.
At 8x8 with one interface it still holds the stated MRPDU time to its row, and the largest base of the polls.
Apart from that no bound stops a row at 8x8 from getting worse, as long as the load is within 0.80.
Six of these rows are also in the table of [FPGA_DESIGN.md](../fpga/FPGA_DESIGN.md): R4, first, R4L, ACMP, tx and txL.
When one of them moves, the step is red until `wire_rows.py --write` has written that table again.
The other five move with no trace but the log.
The step prints each of these rows with its value and its bound, so two logs show what moved.
When every row of a point is within its bound and none is held, the step is red (#1376).
At two interfaces it then changes from `--load-only` to `--check`; at one interface the point leaves `flip_grade.REPORTED`.
It reads the stated costs and builds nothing.
It takes 19 to 25 s of one core, at most 35 s at the hosted factor of 1.41 (#1376's controls made it 13 % longer); the table counts 35 s until a hosted run is read.

The control driver's `--shard INDEX/4` selects complete phases.
Its default invocation remains complete and ordered.
Every sharded run checks the live default invocation inventory.
Omitted or duplicated invocations fail, including newly discovered suites.
The self-test plants both defects and a future suite.
Coverage remains one unsplit measurement, with unchanged suites and thresholds.
No coverage artifacts cross job boundaries.
The generated command census retains each command's conditions.
`ci_events.py` rejects differences after removing only shard arguments.
It also pins every worker and its 45-minute timeout.

A change containing only documentation skips the Verilator and Yosys setup
jobs (`yosys-tool` included), `publication-census-legs`, `publication-census`, `split-cdc`, `wire-timing`, all four firmware jobs, `firmware-boundary` and `firmware-verilator`.
Documentation is a top-level `*.md`, anything under `LICENSES/`, or a
`*.md`, `*.drawio`, `*.svg` or `*.png` under `docs/`, less the pages a gated
module reads (#444). A gated module is code under the six roots named below,
other than the builder bank that `docs-check` runs whole. A page a gated module
reads stays relevant even where `docs-check` runs the same check, as the tap
page below does. Everything else is RTL relevant whatever its
suffix: every file under
`tb/`, `hdl/`, `sw/`, `syn/`, `scripts/`, `tests/` and `configs/`, the diagram
assets outside `docs/`, every generator, manifest and budget under `docs/`, an
Issue template and the root `LICENSE`. The `tsn_fuzz` suite compares
[the AVTP record](../../hdl/ieee1722/avtp/doc/TEST_RESULTS.md) and
[the gPTP record](../../hdl/ieee8021as/gptp_plane/doc/TEST_RESULTS.md) with
the campaign it runs, so those two records are relevant by directory.

These pages under `docs/` are relevant because Python in a classifier-gated
job names them. The behave suite of `bdd-conformance`, which no docs job runs,
asserts on [REGISTER_MAP.md](../reference/REGISTER_MAP.md) and
[MILAN_V12_AUDIT_2026-08-16.md](MILAN_V12_AUDIT_2026-08-16.md). The trace
catalogue generator's `--check` compares
[TRACE_EVENTS.md](../reference/TRACE_EVENTS.md).
`sw/builder/test_clock_contract.py` checks [AAF_LATENCY_TAPS.md](../AAF_LATENCY_TAPS.md).
Its tap table follows the configured clocks and features.
The tap page remains relevant under the #582 decision.
Its reader is absent from `DOCS_JOB_PY`.
`docs-check` also runs it through the builder bank.
`yosys-elaboration` runs the resource gate's `check-baseline`, which holds
`syn/ooc/pp_resource_baseline.json` to the policy table in
[AREA_BUDGET.md](../design/AREA_BUDGET.md#the-resource-gate) (#234).
`sw/mailbox/gen_mailbox.py --check --crosscheck` compares
[MAILBOX_CONTRACT.md](../reference/MAILBOX_CONTRACT.md) with the page it
generates from `sw/mailbox/mailbox.yaml` and reads its constant table back
(#665).
It also compares the response-margin table of
[FR_NFR.md 3.4.1](../reference/FR_NFR.md#341-control-service-budget-and-normative-timing)
with the ingress allowances and margins the contract gives (#917).
The docs job's mailbox contract gate runs it and its `--selftest` (#922).
`tb/verilator/ctrl_service_budget/egress_bound.py --selftest` holds the
`T_egress` figures `ctrl_loop.h` states to the bound it derives from the
hardware's constants, and `aecp.h`'s wait between two counters notices to the
bound of a notice's wait behind the mailbox (#1252). The docs job's transmit
bound gate runs it (#1121).
`tb/verilator/ctrl_service_hooks/run.py --self-test` holds the rules, the
build steps and the shared run of the control timing hooks harness without a
build of the firmware or of the model. The docs job runs it (#1257).
The CPU budget harness's own self-test, `tb/verilator/ctrl_service_budget/run.py
--self-test`, is in no workflow. It runs 1,177 checks and then 418 planted
defects, each against the group of checks its own check is in. That takes about
10 minutes of one core of a workstation, 15 on a busy one. Authors and reviewers
of that harness run it by hand.
`sw/chi/gen_chi.py --check --crosscheck` compares
[CHI_CONTRACT.md](../reference/CHI_CONTRACT.md) with the page it generates
from `sw/chi/chi.yaml` and reads its constant table back (#1095).
The docs job's control host interface contract gate runs it and its
`--selftest`.
`sw/litex/test_ctrl_memory.py`, in the LiteX aggregate of `elaborate`,
requires the rule table in section 3 of
[SPLIT_CONTROL_MEMORY.md](../design/SPLIT_CONTROL_MEMORY.md) to equal
`ctrl_memory.RULES` (#640). No `docs-check` step runs it.
`sw/firmware/ctrl/test/ctrl_service_bounds.py` runs in `firmware-unit`.
It checks [MAILBOX_SPLIT.md](../design/MAILBOX_SPLIT.md) against compiled service bounds.
Its controls reject stale figures and conclusions (#665 F3b).
No `docs-check` step runs this check.
Builder gate 40, `sw/builder/model_id_ledger.py` (#981), holds the identity
table in [PP_DESCRIPTOR_OWNERSHIP.md](../reference/PP_DESCRIPTOR_OWNERSHIP.md#identity-reconciliation)
to the descriptor structures it derives.
It runs in the builder bank (`test_builder.py`), which `docs-check` runs too.
The classifier's
self-test, `scripts/ci_scope.py --selftest`, derives that list from the
Python, the Makefiles and the shell under `tests/`, `tb/`, `syn/`, `sw/`,
`hdl/` and `avdecc/` and refuses a table that differs from it.
The following pages stay documentation only.
Their readers run identical checks in always-run `docs-check`:

| Reader | Skipped job that runs it | `docs-check` runs it too |
|---|---|---|
| `sw/builder/test_builder.py`: six pages under `docs/` | `elaborate` (`--require-elaboration` grades only the LiteX arms) | yes, every arm that reads a page |
| `docs/traceability/gen_module_matrix.py --check`: the matrix artifacts | the `tsn_fuzz` suite | yes, the same command |
| `scripts/ci_events.py --check`: this page | none, it runs in `full-ci-gate` before the decision | yes, the same command |

The derivation is a net, not a proof, and the table above stays the author's
to keep true (#444, [R197] F5, [R198] N3). It resolves a page named by its
whole path, by a path a literal ends in (a relative literal, or an f-string
whose head is a variable), and by a bare file name, which is what an
`os.path.join` piece, a pathlib join or a `$(DOCS)/NAME.md` recipe leaves
behind; `scripts/ci_scope.py --selftest` plants a new reader in each of those
spellings and requires the scan to name it. It cannot see a name computed at
run time (`DOCS / f"{name}.md"`), a glob over a `docs/` directory, a page
named only inside a message, a reader outside those six roots (a script under
`scripts/` that a suite calls, a C++ bench, a workflow step), or a file kind
it does not read. A reader written that way must be added to `GATE_READ_DOCS`
by hand.

All three scope steps classify against the live base the job builds on.
Hosted PR jobs check out a synthetic merge at `GITHUB_SHA`.
They use `git diff --no-renames --name-only <merge>^1 <merge>`.
The first parent is the live base tip used for that merge.
This lists exactly what landing the PR would change in that base.
GitHub's recorded `pull_request.base.sha` is frozen when the PR opens.
After a lane merges newer dev, that recorded base can hide restored RTL.
A frozen-base diff can therefore incorrectly skip the RTL gates.

The replay checks out the PR head, identified by `PR_HEAD_SHA`.
With `ACT=true`, scope reads `refs/remotes/origin/<base-ref>`.
`PR_BASE_REF` binds to `github.event.pull_request.base.ref`.
The runner already fetched that ref and verified its live tip.
Scope first requires a unique merge base.
It composes live and head using `git merge-tree --write-tree`.
It compares the live base with that composed tree.
The resulting paths match hosted merge scope.
Base-side renames follow Git's merge result into their destination.
Identical RTL edits already on dev add no changed path.
A head-only merge-base diff can miss renamed gate inputs.
It therefore cannot substitute for the composed diff.
The frozen base SHA remains event metadata and is never a scope input.
This also works with the existing trusted runner's event payload.
Each scope checkout explicitly sets `fetch-depth: 0`.
Missing revisions or missing merge ancestry fail the scope step.
Ambiguous ancestry and merge conflicts also fail the step.
Replay requires Git supporting `merge-tree --write-tree` (2.38 or newer).
Older documentation branches remain documentation-only.
RTL changes and submodule pointers remain relevant.
Empty deltas retain the conservative relevant verdict.
Fast push events retain their before-to-after tree comparison.
An unknown push base retains the full tracked-file fallback.

The merge train validates composition before every merge.
Its current-dev candidate runs builder and full native banks.
Those banks catch interactions with intervening base changes.
Scope selection therefore need not charge those changes to PRs.
Signed local CI, the hosted required contexts and merge validation stay mandatory.

The scope self-test executes each workflow's actual shell body.
It compares hosted merge checkouts with replay head checkouts.
Its histories cover documentation, RTL, gitlinks, and empty deltas.
REV merges newer dev, restores an RTL file, then edits documentation.
REV+E adds a later unrelated dev RTL commit.
Both must stay relevant; a two-documentation-path B16 shape stays docs-only.
Base-side rename and identical-edit controls require hosted/replay equality.
They reject replacing composition with a head-only merge-base diff.
Each control rejects its corresponding removed rule.
Mutations reject frozen-base scope and replay endpoint comparisons.
The CI-events gate pins these scripts and their event bindings.
The runner contract separately pins the classifier's history call.
Removed, discarded and zeroed history results fail its controls.

All three classifier-gated workflows build the changed-path list with
`git diff --no-renames --name-only`, so a rename reaches the classifier as
both of its sides ([R198] N2). With git's default rename detection the list
holds the destination alone, and renaming a gate-read page or an RTL source
to a documentation path classified the pull request as docs-only while the
gate that reads it skipped. `scripts/ci_events.py` pins the flag in each of
the three scripts.

The aggregate still completes,
so a docs-only PR does not leave a required verdict pending. Mixed changes are
treated as RTL relevant. An empty diff is RTL relevant.
On PRs, unresolvable revisions or merge ancestry fail scope.
On pushes, an unresolvable before-SHA selects every tracked file.
A submodule pointer (`protocol-processor`, `gptp-processor`,
`external`, `third_party/...`, read from `.gitmodules`) or `.gitmodules` itself
is never docs-only: it moves the RTL the sweep elaborates without touching a
file under `hdl/`, and `scripts/ci_scope.py --selftest` proves a classifier
that files any one of them, or widens the documentation classes, is
rejected.

The elaboration smoke proves that the integration-heavy source lists lower and
resolve. It does not replace generic synthesis and must not be reported as a
portability pass.

The smoke's Yosys is built by `yosys-tool` ("Prepare pinned Yosys", #789), a
job of its own. `scripts/ci_gate_workflows.py` derives it from
`yosys-elaboration`'s template cache and build steps, the way `rtl-full`
derives its own tool job, [under the same key](#one-pinned-yosys). `yosys-elaboration` needs it and restores the built
tree with `fail-on-cache-miss` and no fallback key; it never builds Yosys.
The tool's cache key binds the pinned version and source commit, then
`recipe-` and the SHA-256 of the build's inputs, then the runner image label
and `runner.os`. The generator takes that digest over the tool job as
generated, after every transform, not over the template, so it also covers
what the later transforms add to the build. The inputs, serialised as sorted
compact JSON with every key, are:

- the workflow's `env` and `defaults`, whole. Make reads every environment
  variable as a variable of the same name, so no entry can be shown to be
  unrelated to the build, and a `VERILATOR_VERSION` bump rebuilds Yosys once;
- the tool job's keys other than `name`, `needs`, `if` and `timeout-minutes`.
  They include the `env` and `defaults` it carries from `yosys-elaboration`,
  under which the moved build ran. The generator refuses any other job key
  there rather than drop it from the build;
- every step up to and including the build, as it runs: the checkout, the job
  budget step and its exports, the package-index steps and the rewritten
  install line, the build itself, with the moved cache step's own key left
  out.

A repository file those steps name by its relative path is bound by its
content through `hashFiles`, which follows the digest: today that is
`scripts/ci_install_cache.py`, which prepares the package index the build
installs from. After the build the job runs only the tree check, which reads
the tree, and the runtime evidence pair, which writes under `$RUNNER_TEMP`, and the generator refuses any other step
there, since it would run before the cache save and outside the key. The
generator recognises the pair by its two ids, `ci_record` and `ci_upload`, not
by its content; `fast_tool_emission` (below) holds the content to the runtime
transform's own output. The key
names no workflow file, so a workflow edit that changes none of these inputs
restores the same tree, and an edit of any of them rebuilds it inside the tool
job's own 30-minute limit. The distribution's package versions, the compiler's
among them, are not in the key: they follow the runner image, which the key
names by its label only. No timeout was raised for this.

#### One pinned Yosys

`rtl-full` and `rtl-fast` build the same Yosys, each in its own `yosys-tool`, under one cache key. The generator
takes both keys from the build inputs above and refuses to write any workflow while they differ. In any other job or
step it also refuses three known things: a command that names the upstream repository or its source directory, as the
build does; a cache whose `path` holds the literal `/opt/yosys`; and another `YOSYS_VERSION`. It does not read a
checkout's `repository` or resolve a path given another way. The event contract refuses those, and every other step
added to a job of `rtl.yml`'s or `rtl-fast.yml`'s template, because it records each job's whole step list
(`ci_events.py`, `RTL_SEQUENCE_PINS`). Both checks run in the same gates.
So the tool job that starts after the other one has saved its tree restores it.
Two workflows cannot `needs` each other: when both tool jobs start before either has saved, each builds once.
On GitHub, two builds that end together can also turn `rtl-fast` red. While `rtl-full`'s job uploads its tree under
the key, `rtl-fast`'s job cannot save, and its consumers then miss. Re-run all of the workflow's jobs.

- `TSN_GEN_REV` was the one difference between the two build environments. Only the Verilator workers read it, so
  the generator moves it from the workflow's `env` to that job. No variable is left out of the key.
- `scripts/ci_yosys_tree.py` checks the tree after each build, restore and unpack, before any other step. It calls
  `yosys` and `yosys-abc` by their path under `/opt/yosys`, never through `PATH`. It requires the pinned version and
  commit from that binary, a recorded ABC commit, and share data that Yosys can read. Anything else is red, with no
  fallback. On GitHub a tree that fails stays under its key until that cache entry is deleted.
- In `rtl-full`, `yosys-tool` also packs the tree as the run's artifact after that check. The generator holds the
  check and the two archive steps whole, since they run before the cache save.
- The compiler and image revisions are still not in the key, only the image label (above). On GitHub an image update
  can therefore reuse a tree from an older compiler, now in both workflows. A signed local run cannot: it starts with
  an empty cache.
- The netlist-level Verilator worker, `Verilator shard 3/31`, is a job of its own, `verilator-netlist-shard`. It
  needs `yosys-tool` and unpacks that artifact, as the synthesis workers do. Inside the matrix it could not wait
  alone, because a job's `needs` holds every leg. It then built its own Yosys, for 9 min 40 s in one local run,
  whenever it started before the tool job had finished. Its index, name, suites and `suite-logs-3` artifact are
  unchanged; its execution receipt now carries the new job's name. `suite_shards.py` holds it to its own timeout and
  requires the matrix and this job together to own each index once. Every
  case union and `verilator-suites` need it, and are red unless it succeeded.
- The other 29 workers do not wait and no longer carry a Yosys step.
- `split-cdc` restores `yosys-tool`'s tree like the census legs. Before, it built its own on a miss.

`scripts/ci_one_tool_selftest.py` evaluates the key as a runner does, against a stand-in cache. The tree that either
workflow saves is a hit in the other. A change of the version, the source commit, a build option, a build
dependency or `scripts/ci_install_cache.py` misses in both; an edit outside the recipe still hits. It also changes
one workflow alone, plants each of the steps above, and requires each refusal. It runs the tree check on a stand-in
tree with one part missing, empty or foreign at a time, while another Yosys of the pinned version leads `PATH`.

Before #789 the key hashed
`.github/workflows/*.yml`, so every workflow edit rebuilt Yosys cold inside
`yosys-elaboration`. That build took 16 min 33 s of the job's 30 at
`847eb4dd` (job 121450772865), and the job's own steps then ran past the limit.
The identical cold build took 13 min 26 s in `rtl-full`'s tool job at the same
head (job 121450783569). The `rtl-fast` aggregate needs `yosys-tool` and reads
its result, because a failed build skips `yosys-elaboration` and only the tool
job's own result names the failure. `scripts/ci_fast_tool_selftest.py`, which
`scripts/ci_gate_workflows_selftest.py` runs, plants one defect per property
and requires each refusal by name. The defects are: a
key bound to the workflow files or missing an input or its script binding, a
tool job under another environment, a fallback, a raised timeout, a consumer
that builds or accepts a miss, and a verdict that no longer reads the tool
job. It requires the key to change on an edit of each build input: the
template build step, the workflow `env` and `defaults`, `yosys-elaboration`'s
job `env`, a
generator-side rewrite of the build, an export added to the job budget step,
a script the build runs, and the image. It requires the key to stay the same
on an edit outside the build and on an edit of the tool job's `if`.

Two more judges in the same self-test hold the two jobs whole, each at one
stage of `generate()`.

- `fast_tool_retention` holds the derived lists, the derivation's own output
  before any later stage, against the template. `yosys-elaboration` must run
  every template step but the moved pair, in order and unchanged, with the one
  exact restore and its tree check in the pair's place and its other job keys unchanged.
  `yosys-tool` must run exactly the checkout, the two moved steps and the tree check. Each
  deviation is refused by name: each retained step dropped in turn, a
  rewritten body, an added, swapped or repeated step, a misplaced restore, and
  an extra or rewritten tool step, plus a derivation that drops a self-test.
- `fast_tool_emission` holds the emitted lists, the generated `rtl-fast.yml`
  after every stage, the key binding included. It replays the shared install
  and runtime transforms on the derivation and requires the emitted workflow
  to equal that replay: every job, step, job key and workflow key. The one
  difference allowed is the two tool key strings, each the replay's string
  with its recipe stand-in replaced by the same bound recipe. So no `rtl-fast`
  stage after the derivation can drop, add, reorder or rewrite a step or a key
  of any job. Each deviation is refused by name: each step of both emitted
  jobs dropped in turn, a rewritten self-test, build or evidence step, an added
  or swapped step, a job key, a job or a workflow `env` added, another job's
  step dropped, and a key left unbound or bound to another recipe in the
  restore, plus a key binding that drops a self-test.

Neither judges the shared install and runtime transforms themselves, which
run on every job of the four files: `fast_tool_emission` replays them rather
than holding them. For what they emit, the generated-graph comparison is the
only whole-list hold, as item 4 of the sequence pin states.
`scripts/ci_install_cache_selftest.py` also requires the install transform to
keep every derived step, unchanged unless it is an `Install ` or `Build `
step.

The mailbox publication census runs in jobs of its own, `publication-census-legs` and its judge
`publication-census` (the template's `sw/mailbox/publication_census.py --check --selftest --jobs
"$CI_CENSUS_JOBS"`, #665, comment 6100024293, run as #1008's legs, above). The template carries the
pinned Yosys's cache and build steps, byte for byte `yosys-elaboration`'s; the generator replaces them in the
legs with `yosys-tool`'s exact restore, as in `yosys-elaboration`, and refuses a census recipe that differs.
It installs the same pinned sv2v release. It
elaborates `milan_datapath` with the recipe `syn/yosys/run.sh --emit
milan_datapath` prints, in every shape the builder builds (the recipe's, and
each `configs/*.yaml` with its generated header and the parameters
`endstation_builder.datapath_params()` states), refuses an sv2v or a Yosys
other than the versions `rtl-fast.yml` pins, and follows every class-D value
the datapath reads through each netlist. It elaborates each shape again with
`CTRL_SPLIT_P = 1` and requires the split datapath's control face consumed
(`sw/mailbox/census_split.py`). Its self-test elaborates one planted
copy per defect, then removes each of the census's rules in turn, with
`CI_CENSUS_JOBS` workers: as many as the job's memory holds, never more than
its CPUs (see the resource bounds under
[Parallel replay slots](#parallel-replay-slots)). The aggregate `rtl-fast` requires the job. The mailbox suite's
`make census` runs it locally; the suite's default `make` does not, because
the Verilator worker that owns that suite has no Yosys.

The split placement's crossing structure runs in a job of its own,
`split-cdc` (`make -C tb/verilator/milan_dp split-cdc`, #665). It runs
`split_cdc_check.py --selftest`.

- It reads `KL_mbx_cdc`'s netlist, as the pinned sv2v and Yosys make it.
- It refuses any reading across `sys` and `milan_cd` that skips
  `cdc_handshake` or `cdc_pulse`.
- Outside these two primitives it refuses every signal that may change
  between two rising edges, and every cell it cannot judge. The inside of the
  primitives is not read.
- Every plant must be refused by its own words. Four are raw
  crossings: a publication, the LINK level, the settings read and a window
  answer. Five take the held bus wrongly: on every cycle, on the commit
  level, on the request pulse, while the pulse is low, and by another flop.
  Two are resets from the other domain, one on each side. One is a primitive
  clocked by a level. The others let the settings request change between
  two rising edges, put a memory beside it, or define a primitive again.

It installs Yosys and sv2v as `publication-census` does, under the same cache
key. It is a separate job so that no existing job grows near its timeout. It
fetches the RTL submodules because the suite's Makefile derives the
processor's source list when it is read. The aggregate `rtl-fast` requires
it.

The split placement's wire timing runs in a job of its own, `wire-timing`
(#665 S8, #868 item 5). Its one gate step is
`python3 tb/verilator/ctrl_wire_timing/run.py --ci`, documented in the
[harness's page](../../tb/verilator/ctrl_wire_timing/README.md):

- the grader's self-test, its controls on synthetic logs and on a stand-in
  run's record;
- the build at the shipping 1x1 shape: the CPU half (the shipping VexiiRiscv
  running the platform image) and the split top;
- two runs at once, each to the first MAAP ANNOUNCE and past it: sixteen ACMP
  and AECP draws without load, and eight with the composed load, which start
  once the entity's audio stream is on the wire;
- each run graded, then graded again with its two plants: an egress delay
  past the 11 ms reserve, and a grader with a shifted clock.

The CPU half needs LiteX, its VexiiRiscv Scala generation and the RV32 SDK.
The job sets them up by the elaboration job's own steps, under the same cache
keys, without that job's scope guard: the `changes` gate decides here. It
takes Verilator and the SDK by `firmware-verilator`'s steps. It also installs
three packages at the revisions the bench venv carries: the platform image's
runtime sources, picolibc and compiler-rt, and the tapcfg data LiteX's
simulation export reads. No elaboration needs them, so
`sw/litex/litex_pins.txt` leaves them out; without the first two the first
hosted run stopped at the build, `No module named
'pythondata_software_picolibc'`, and a fresh local runner then stopped at the
export without the third. It is a separate job, so no existing job grows near
its timeout. Its limit is 40 minutes, not #789's 30 (#1268): both runs wait for
the entity's first ENTITY_AVAILABLE, due up to 4 s after the link is up (Milan
v1.2 5.6.3.5.3), so the step's time follows the image's draw. The limit is the
machine's time and bounds nothing of the product. The step took 966 s
on four hardware threads of a busy shared host, 66 s of them to the finished
build, with an early draw; the latest would make it about 1,400 s. Before it
polled the PHY it took 1,885 s, over the limit of then, 30 minutes, when other
simulations shared its two cores; the harness's page names the machine and its
load. A GitHub runner's
time is not derived from this: it adds the job's setup and, on a cold Scala
cache, the CPU generation. The aggregate `rtl-fast` requires it. The longer intervals, the
IEEE 1722-2016 B.3.4.1 announce interval and the Milan v1.2 Table 5.50
advertise period, run in the harness's local campaign, not here: one announce
interval needs about 34 s of simulated time.

## Exhaustive validation

[The exhaustive RTL workflow](../../.github/workflows/rtl.yml) runs when:

- a non-draft PR is opened or updated;
- a draft PR is marked ready for review;
- `dev` receives a push;
- the nightly schedule fires, at 01:17 UTC (`17 1 * * *`), on the tip of `dev`;
- someone dispatches it by hand, on any branch.

`dev` has been the repository default branch since 2026-08-22 (#174, decision
3; `main` is the release branch, fast-forwarded deliberately). GitHub runs
scheduled workflows from the default branch only, so the cron validates the
tip of `dev` as it stands at 01:17 UTC, and `workflow_dispatch` is launchable
for any branch. Both paths are in
[Nightly and manual dispatch](#nightly-and-manual-dispatch). Until 2026-08-22
the default was `main`, which carried neither trigger, and no scheduled or
dispatched run had ever occurred; the first scheduled run is recorded on #174.

The workflow keeps the public aggregate names `verilator-suites` and
`yosys-portability`. Both are required contexts on `dev`: an RTL/tooling-
relevant PR must run them successfully, while a docs-only PR emits them as
explicit successful skipped results.

Verilator schedules 111 units on thirty-one workers: thirty matrix legs and `verilator-netlist-shard`. The ordinary
serial command still runs the original 77 suites. CI expands eleven long suites
into driver-derived case partitions: `milan_dp` (eight legs), `milan_dp_mclk`
(four), `capture_coherence` (eight), `maap` (four), `milan_dp_render` (four),
`pp_shadow` (four), `follow_ring` (two), `media_phase` (three), `gptp_shadow`
(three), `clock_hold` (two) and `mbx` (three). At this head the source drivers
enumerate 31, 41, 43, 67, 4, 4, 3, 18, 37, 2 and 9 units, respectively.
A unit can carry several original checks; it is never split by
resetting a carried history. No test predicate or per-suite timeout changes.

`gptp_shadow` became the ninth with #1086's receipt-timeout phase and its six
planted defects: in one piece it overran its 1800-second limit in the local full
run, where it had taken 1109 seconds before. With #1035's four planted defects
the legs took 776, 768 and 763 seconds in the signed local run of 2026-12-29,
and those are their figures. The first hosted windows replace them.

`mbx` became the eleventh with #1431. In one piece it took 1498 of its 1800
seconds in hosted run 53259172274, and #1431 adds about 251. Its three legs took
530, 412 and 464 seconds on four local cores each, which are 737, 573 and 645 at
the factor 1.39 between that hosted run and the same bench here. Those are their
figures until hosted runs measure them. With the last checks of #1431 they took
522, 362 and 416 seconds on the same cores, so the figures stand
([the legs](MAILBOX_CI.md#how-it-works)).

The sweep's eight preflight self-tests run once per head, in the
`verilator-preflight` job ("Verilator preflight"), and not on every worker.
They took 76 to 97 seconds of each of the nineteen workers in run 45326076983
and were the same eight commands on the same tree each time. The job keeps the
workers' checkout and SHA record and runs `scripts/run_all_suites.sh
--preflight-only`; its self-tests read no submodule and need none of the
workers' tools. It needs `full-ci-gate` only and runs beside the workers, so
its own setup is not on their critical path. The workers run `--ci-pieces
--no-preflight`. `verilator-suites` needs the job, downloads its
`suite-preflight` artifact and runs `ci_events.py --require-target-sha
--expect 1` over it, then is red unless the job's result is `success`. A
failed, cancelled or skipped preflight, a record for another SHA and a missing
record each fail it, as `scripts/ci_suite_pieces_selftest.py` shows by running
the generated step. The workers run to completion beside a failing preflight
and `verilator-suites` is red; on a push or a same-repository pull request the
cancellation job then stops the head's other workflows. The 122-second setup
allowance below still includes the preflight: it is re-measured from a hosted
run before it is lowered.

`scripts/suite_shards.py` assigns the longest measured pieces first. It pins
`tsn_fuzz` to worker 1 and `chmap_capture` to worker 3 for their specialized
installs. Worker 30 owns only media-clock leg A, whose continuous history is
indivisible under #737's ruling. The other 30 workers project at most 1,108 seconds
including a conservative 122-second setup allowance. Leg A projects to 897
seconds before setup and 1,019 seconds with it, from its median hosted window;
#998's figure, its largest window, was 1408 and 1530 seconds, and #737's
round-one projection 1910 and 2032 seconds. Its
dedicated worker is the explicit round-one exception, the one worker that
#998's budget below does not hold; the coordinating role
measures the actual hosted head before the owner decides any remaining
acceleration. Regular workers have 45-minute
limits; leg A retains a 60-minute allowance within its former 120-minute job
limit. The separate nightly physical-rate job keeps its existing deadline.

**The #998 budget.** The owner's bound is every hosted job within 30 minutes,
with no runner-speed qualifier. A regular worker's figure is the sum of its
suites' medians and the 122-second allowance, and it must project at most
1800 / 1.6 seconds, 1125 seconds (`CI_BUDGET_SECONDS`). The 1.6 is a chosen
planning factor for a slow runner, not the slowest one seen (below).

Until #1301 the factor was 1.41 and the budget 1276 seconds: run
45481508309's slowest worker had built the same models 1.41 times as slowly as
the base run. The figures were the largest windows seen, so a slow runner
counted twice, and unevenly. Eleven green pull-request runs of 2026-12-28,
321 worker logs, showed both errors:

- `gptp_plane` had 784 seconds in the table and took 969 in the median and
  1365 at most; `adp_tx` had 1105 and took 668 in the median.
- A worker with at least 500 seconds of medians took up to 1.6 times them, not
  1.41. One leg alone, `capture_coherence__0`, took 2.0 times its median of 466
  seconds twice (934 and 933). These ratios are of suite time, without the
  allowance or the job's overhead.

The figures are therefore medians of 9 to 11 windows, each with its number of
runs and their dates in `scripts/suite_durations.py`; four figures come from a
local CI run instead, and the serial ones, which no worker uses, say so. The
slow runner is in the factor alone. The factor does not cover every slowness:
with every suite at its own largest window at once, the longest regular worker
takes 1644 seconds, inside the 30 minutes.
The longest worker each layout would have had on those runs, on the runners as
they were dealt then:

| Layout | projected | on the 5 older runs | on the 6 newer runs |
|---|---:|---:|---:|
| the largest windows, until #1301 | 1275 s | 1829 s | 1724 s |
| medians of the 5 older runs alone | 1142 s | 1526 s | 1606 s |
| the table as it is | 1091 s | 1495 s | 1516 s |

The second row's last figure is the honest one, since that layout never saw
those runs: inside the 1800 seconds, and 118 better than the old layout. The
third row is judged on its own runs. In 46 of the 1,155 places a run has no
window for a suite, 33 of them the three `gptp_shadow` legs, whose bench changed
since; there each layout is charged the suite's median, or its local figure
where no run has one. The replay counts the allowance, not each
job's real overhead: 21 seconds in the median, over 122 in 5 of the 321 jobs,
498 in the worst, which waited for a package mirror.

At 1276 seconds #998 divided the suites as follows. Six pieces exceeded it alone:
`follow_ring`, `media_phase`, `capture_coherence` leg 0, `milan_dp` legs 0 and
1, and leg A. `capture_coherence` leg 1 exceeded it with the allowance. #998
divides all but leg A further with the existing mechanisms:

- `milan_dp` deals its cases into eight legs instead of four. Each new leg
  holds half of one old leg's cases, so the `aclk` case shares its leg with two
  cases and `render-mutants` with three, where each shared one with six.
- `capture_coherence` deals its units into eight legs instead of four.
- `follow_ring` becomes a parent: `tb/verilator/follow_ring/Makefile` names its
  five default legs as three cases (`b8`; `pullin` with `small-pullin`; `bind`
  with `settle-control`), since `small-pullin` and `settle-control` print no
  counted tally of their own. Two legs deal them.
- `media_phase` becomes a parent: its Makefile names the five harness targets
  and each of the thirteen `cases` as a case. Three legs deal them.

The serial default of every suite is unchanged. A new leg's figure is its old
leg's hosted figure times the ratio of the two legs' local walls, measured
concurrently on equal four-CPU bookings with hosted budgets and no compiler
cache; since each new leg is a subset of one old leg, an unmeasured one keeps
the old leg's figure. A newly divided suite's pieces scale its figure by each
piece's local wall over the whole suite's. `milan_dp_mclk` keeps four legs:
eight would cut leg A's piece by 7 % (669 against 720 seconds locally), still
over the budget, at the cost of four more pieces that each build both models.
Leg A's own history is the floor. Splitting it is ruled out (#737). Its
projection is therefore stated, not hidden: 1,019 seconds at its median. Its
largest window in #998's runs, 1408 seconds, made it 1530.

rtl-fast's `firmware-boundary` is a hosted job too, under the same budget
(#1003). Whole, it projected 1765 seconds by the same method: its slowest
step, 1613 seconds, plus its slowest setup, 152 seconds, over the fourteen
hosted runs 45147231523 to 45481508222. Its builders now run in two capture
legs, and the judgement in the job itself (the job list above). Each job's
figure is the slowest window of its part of the step in those runs; its
projection adds that slowest setup:

| Job | Figure | Projection |
|---|---|---|
| `firmware-boundary-capture` leg 0, the control gate's build | 769 s | 921 s |
| `firmware-boundary-capture` leg 1, the other five builders | 597 s | 749 s |
| `firmware-boundary`, the step less its builds | 247 s | 399 s |

The seventeenth worker is #781's: `media_phase` timed out at 900 seconds on
hosted, and its 1400-second budget plus the 122-second allowance fits no
16-worker balance under the 1620-second bound. The added worker keeps the
45-minute limit, the 122-second allowance and the 1620-second rule, and the
selector then placed `media_phase` on worker 4, projected at 1539 seconds.

The eighteenth and nineteenth workers are #799's. Its protocol-processor
f65c8ff7 adoption adds two `milan_dp` cases, which re-deals that suite's
round-robin legs. The adoption also changes the windows of the suites its
sources reach, and hosted run 40740015218 cancelled worker 6/17 at its
45-minute limit. The suites of the ruled #799 replay carry their largest
window in the pull-request runs 40724689169 and 40740015218: those whose
Makefile compiles a source this PR changes, plus `maap`, `csr`, `nvm_backend`
and `nvm_cosim`, re-measured in the same runs. `media_phase` keeps 1400
seconds, `milan_dp_gm_steps` keeps its higher 926 seconds, and `follow_ring`,
cut off on both runs, is at 1493 seconds, its largest complete hosted window.
That work exceeds what sixteen regular workers hold under the 1620-second
bound: 24693 seconds against 16 x 1498. Eighteen regular workers project at
most 1615 seconds. Both added workers keep the 45-minute limit, the 122-second
allowance and the 1620-second rule. The selector places `media_phase` on
worker 5 at 1522 seconds, `follow_ring` alone on worker 0 at 1615 seconds, and
`gptp_tables` on worker 3 at 1448 seconds. `mmcm_servo` keeps its 1145-second
figure, which is older than this adoption and below its recent hosted windows;
#799 names that as an open risk. The figures are keyed by leg index, so an
inventory change re-targets them (#804).

`gptp_tables` (#713) joins the balanced inventory whole, as every unsplit
suite does. Dev registered it at the provisional 1800-second `suite_timeout`
figure (#640) and gave its added sixth worker the prior maximum overhead, 115
seconds; dev replaces both after the change's successful hosted run. Here
its figure was a hosted window, 568 seconds on worker 0/6 of dev run
38601263345 at `f6260253`, where that worker passed all eight of its suites,
until run 52045858738 raised it to 617;
the pull-request run 38538854504 measured 474 seconds. At the provisional
figure its worker would project 1922 seconds, over the 1620-second bound. The
selector then placed it on worker 3, projected at 1538 seconds. The template keeps
dev's six-worker matrix, its shard 5/6 `milan_dp` ownership arm and its
`--expect 6`; the generator replaces the matrix and `--expect` with the
thirty-one workers and removes the arm; the selector's self-test proves that the
last worker runs `milan_dp_mclk__0` alone.

The selector refuses a missing or extra duration, duplicate ownership, a
changed specialized owner, a figure that names no runs and dates or other
source, or a regular worker projected above the 1125 seconds.
Its existing 60%-of-deadline control applies separately to each
worker's own timeout: 1620 seconds for regular workers, 2160 seconds for leg A.
Controls plant a shorter regular timeout, leg A one second over a 35-minute
job's 1260-second bound, and a 1126-second ordinary worker under a deliberately
wide timeout; each must fail its respective bound. A further control computes
the budget from 1800 seconds and 1.6 without the constant.

The next paragraphs are the figures' history up to #1301. #799's split suites had
hosted leg windows from #799's pull-request runs, measured with
`scripts/suite_shards.py --measure`. They replaced the earlier apportionment of
baseline `7032bca5` windows by local leg durations. Refresh them from the next
complete hosted run. The ordinary unsharded scheduling mode remains available.

#998 refreshed them from two complete pull-request runs, 45383854694 at
`fcbc31f3` and 45457006166 at `13e6d869`, measuring all 38 worker logs with
`--measure`. An inventory change had re-targeted `milan_dp`'s legs (#804): leg 1
ran 995 seconds against its 508-second figure and leg 3 ran 396 against 1307.
So worker 1/19 took that leg beside eight other suites. It ran 27.3 minutes, and
38.6 minutes on a runner whose identical model builds took 1.39 times as long.
All four `milan_dp` legs now carry the larger window of the two runs. Every
other figure that a window in them exceeded carries that window, nine suites
and four legs. No other figure is lowered. Every figure is then at or above
every window the two runs measured, and on those windows the slowest regular
worker takes 1549 seconds with its 122-second allowance.

The third complete run, 45481508309 at `45d5c35a`, exceeded thirteen figures.
Those not re-dealt now carry its window: `aaf_audio_loop` 22, `clkvalid` 18,
`gptp_txts` 107, `i2spb` 15, `mbx` 299, `render_queue` 126, `shaper_core` 7,
`tcam` 29, `milan_dp_mclk` leg 2 1051, and `milan_dp_render` legs 0 and 1 620
and 90. `capture_coherence` legs 0 and 1 (1618 and 1204) enter its new legs'
figures as their old legs'. Each new piece's figure, with the two local walls
it scales by, is in PR #1003's description (its derivation table); its first hosted windows replace it.

Hosted
[run 52045858738](https://github.com/kebag-logic/milan-fpga/actions/runs/52045858738)
at `764e560c` passed on all twenty-nine workers of its layout and exceeded
fifteen figures. Those now carry its window: `aaf_latency_tap_bank` 20 (was
16), `avtp_rxmon` 623 (was 455), `capture_coherence` leg 6 353 (was 344),
`gptp_shadow` 1101 (was 679), `gptp_tables` 617 (was 568), `gptp_txts` 214 (was
107), `maap` leg 0 378 (was 377), `milan_dp` leg 3 228 (was 220), `milan_dp`
leg 6 740 (was 150), `milan_dp` leg 7 341 (was 243), `nvm_backend` 60 (was 38),
`pp_shadow` leg 0 399 (was 268), `ptp_ts` 141 (was 127), `render_queue` 128
(was 126) and `tdm_render` 28 (was 21). The same run gives the last eight
provisional suites their hosted windows (the budget table below). No other
figure is lowered.

Every selected leg writes source-bound case receipts. Each of eleven union jobs
waits for the native worker matrix, independently enumerates its suite's
current driver inventory, and requires every case exactly once. Dropping a
case from every leg and every claimed inventory still fails against that fresh
inventory. When a leg has passed and its log is closed, the sweep writes the
log's SHA-256 and length into the leg's receipt (#1322). The union takes
exactly one receipt for each scheduled leg. It checks
verdicts, checked-output digests and each leg's log against its receipt, so a
cut, repeated or exchanged log is refused even when it still has a tally. It
reads each log once, for the comparison, the tally and the joined log. Then it
assembles the original physical suite log. The final `verilator-suites` aggregate requires
all thirty-one workers and all eleven unions. It rechecks raw case evidence against
the union artifact, proves every original log's ownership and exact head, then
runs the unchanged tally. Missing, duplicated, extra, failed, cancelled or
skipped workers cannot release the protected context.

Round-two comparisons on #737 use public PR head
`cf9c936697a06e44c41681bcc12dc612a3242eb2`: six unsharded references and
23 shard legs cover all 154 driver-enumerated units. The production receipt
reader accepts equal outcomes, return codes and checked-output digests for
every suite. Dropping a case from every claim is refused; changing an
observation differs from its reference. These native runs establish case
equivalence at that public head, not hosted timing or unchanged product inputs
after the required dev merge. The merged candidate still needs its full replay.

Every Verilator worker also initializes `third_party/tsn-c-stack`: the `mbx`
suite's co-simulation links the firmware's ADP, ACMP and MAAP cores, which
come from that submodule (#697), whichever shard owns the suite. Every bench
target that compiles against the stack has the shared pin check as a
prerequisite, so a checkout off the gitlink or differing from it is refused,
never built, whichever target runs.

Each suite runs under a per-suite wall clock from the table in
`scripts/run_all_suites.sh`. The measured hosted worst case plus a stated
margin sets each named entry:

| Suite | Budget | Basis |
|---|---|---|
| every other default suite | 1800 s | retained; #673's near-limit survey appears below |
| `input_loopback`, `input_loopback_dp` | 300 s each | hosted windows 11.0 s and 39.3 s ([run 52045858738](https://github.com/kebag-logic/milan-fpga/actions/runs/52045858738)); 289.0 s and 260.7 s remain (96.3% and 86.9% of budget) |
| `reboot_ctrl` | 300 s | hosted window 173.7 s ([run 52045858738](https://github.com/kebag-logic/milan-fpga/actions/runs/52045858738)); 126.3 s remains (42.1% of budget) |
| `chi` | 240 s | hosted window 136.9 s ([run 52045858738](https://github.com/kebag-logic/milan-fpga/actions/runs/52045858738)); 103.1 s remains (43.0% of budget) |
| `gptp_tsu` | 240 s | hosted run 52848150301 measured 93 s (39% of budget); duration table uses that measurement |
| `ctr_change_arb` | 240 s | hosted window 93.5 s ([run 52045858738](https://github.com/kebag-logic/milan-fpga/actions/runs/52045858738)); 146.5 s remains (61.0% of budget) |
| `counter_query` | 240 s | hosted window 116.4 s ([run 52045858738](https://github.com/kebag-logic/milan-fpga/actions/runs/52045858738)); 123.6 s remains (51.5% of budget) |
| `stream_query` | 720 s | hosted window 122.4 s ([run 52045858738](https://github.com/kebag-logic/milan-fpga/actions/runs/52045858738)); 597.6 s remains (83.0% of budget) |
| `map_query` | 360 s | hosted window 142.3 s ([run 52045858738](https://github.com/kebag-logic/milan-fpga/actions/runs/52045858738)); 217.7 s remains (60.5% of budget) |
| `map_records` | 360 s | hosted window 144.8 s ([run 52045858738](https://github.com/kebag-logic/milan-fpga/actions/runs/52045858738)); 215.2 s remains (59.8% of budget) |
| `csr_page` | 720 s | hosted window 124.3 s ([run 52045858738](https://github.com/kebag-logic/milan-fpga/actions/runs/52045858738)); 595.7 s remains (82.7% of budget) |
| `gptp_ab` | 600 s | provisional (#884): 103 s local, cold, on four CPUs of its own; 145 s at the hosted factor of 1.41 (24% of budget), and 290 s if a worker is also 2.0 times as slow as its median, the most seen above; an overloaded workstation once took 350 s for a run that took 71 s then, so about 508 s now; no hosted run yet |
| `clock_hold` | 900 s per source | CI divides all rows into AAF and CRF pieces; their sealed receipts must form the complete 1392-check union. The former undivided run timed out at 900 s in hosted run 52921590148. |
| `mmcm_servo` | 1800 s | hosted window 1159.1 s; 640.9 s remains (35.6% of budget) |
| `capture_coherence` | 2400 s | hosted PASS 1642.280 s; 757.720 s remains (31.6%) |
| `milan_dp_mclk` | 3600 s | hosted TIMEOUT 1800.008 s; completion maximum remains unknown |
| `milan_dp` | 4800 s | hosted PASS 3509.562 s; 1290.438 s remains (26.9%) |
| `milan_dp_gptp` (scheduled) | 10800 s | the physical-rate decision below; hosted 5597 s on 2026-12-30, 52%; the slower machine of 2026-12-29 would take about 8900 s, 82% ([#1385](https://github.com/kebag-logic/milan-fpga/issues/1385)) |
| `media_phase` | 1400 s | #781: hosted TIMEOUT 900.0 s on three shard 10/16 jobs (run 40098975073 attempts 1 and 2, run 40103838859), its thirteen loop cases still running; locally, serial on four CPUs at the hosted three case jobs, its whole default target (the pins, the blend, the offsets, eleven detector cases and thirteen loop cases, its five builds included) ran in 787.5 s and 769.3 s; the other suites' hosted-to-local ratios in the same jobs, at most 1.575, project the hosted window to at most about 1240 s, and 1400 s leaves more than #673's 10% over that; this change's own hosted run then measured it: job 120983200812, worker 4/17 of pull-request run 40131149135 at `8a4fa2f9`, ran its suite step from 20:50:36Z to 21:01:31Z, 655 s for all four of its suites, and `media_phase` passed in 582 s of that (`scripts/suite_shards.py --measure` on the job log); 818 s remains (58.4%); the budget stays 1400 s, not provisional, since the three earlier windows above ran past 900 s; the planted-defect campaign is the explicit `mutants` target |

[The #673 ruling](https://github.com/kebag-logic/milan-fpga/issues/673#issuecomment-6015726285)
authorizes those three increases within existing shard envelopes.
The survey covers ten hosted runs on 2026-10-06.
Its endpoints are `37420502040` and `37457223191`.
Available logs provide 425 completed suite windows.
Seven active jobs withheld logs; one run skipped suites.
These windows include tally overhead between adjacent verdicts.
Timeout windows establish cutoffs, never successful completion bounds.

| Suite above 60% | Largest window | Previous limit | Usage | Run / job |
|---|---|---|---|---|
| `capture_coherence` | 1642.280 s PASS | 1800 s | 91.24% | [37429204551 / 112155955445](https://github.com/kebag-logic/milan-fpga/actions/runs/37429204551/job/112155955445) |
| `milan_dp` | 3509.562 s PASS | 3600 s | 97.49% | [37424768281 / 112142195163](https://github.com/kebag-logic/milan-fpga/actions/runs/37424768281/job/112142195163) |
| `milan_dp_mclk` | 1800.008 s TIMEOUT | 1800 s | 100.00% | [37430728685 / 112160880744](https://github.com/kebag-logic/milan-fpga/actions/runs/37430728685/job/112160880744) |
| `milan_dp_render` | 1285.710 s PASS | 1800 s | 71.43% | [37429204551 / 112155955318](https://github.com/kebag-logic/milan-fpga/actions/runs/37429204551/job/112155955318) |
| `mmcm_servo` | 1147.315 s PASS | 1800 s | 63.74% | [37430728685 / 112160880744](https://github.com/kebag-logic/milan-fpga/actions/runs/37430728685/job/112160880744) |
| `pp_shadow` | 1201.263 s PASS | 1800 s | 66.74% | [37424768281 / 112142195196](https://github.com/kebag-logic/milan-fpga/actions/runs/37424768281/job/112142195196) |
| `milan_dp_gptp` | 5400.003 s TIMEOUT | 5400 s | 100.00% | [37430728685 / 112160880673](https://github.com/kebag-logic/milan-fpga/actions/runs/37430728685/job/112160880673) |

The largest completed `milan_dp_mclk` window was 1084.530 seconds.
It came from run `37424768281`, job `112142195210`.
The three default suites exceeding 80% receive increases.
The remaining default suites retain their limits.
The ruling assigns `milan_dp_gptp` scheduling to a follow-up.

Each envelope substitutes new limits for changed suites.
It adds each sibling's largest observed window independently.
Job overhead equals total job time minus suite windows.
The largest observed overhead is added for each shard.
This includes setup, preflights, tally, upload, and cleanup.
Every affected shard remains below 6480 seconds: 90% utilization.

| Shard | New limit | Sibling maxima sum | Maximum overhead | Envelope | Remaining / 7200 s |
|---|---|---|---|---|---|
| 1/5 | 2400 s | 3381.779 s | 117.580 s | 5899.359 s | 1300.641 s / 18.06% |
| 2/5 | 3600 s | 2517.453 s | 86.448 s | 6203.901 s | 996.099 s / 13.83% |
| 4/5 | 4800 s | 0 s | 89.438 s | 4889.438 s | 2310.562 s / 32.09% |

Overhead maxima come from jobs `112142195196`, `112155955407`, and `112142195163`.
No requested limit needs trimming under this measured envelope.
These samples cannot bound future runner or cache-miss delays.
Checks, campaigns, shard assignments, and job timeouts remain unchanged.
An explicit `SUITE_TIMEOUT` still overrides every selected suite's limit.

PR #563's first head timed out during servo mutations.

The #545 decision keeps all clean checks under 1800 seconds.

Its mutation campaign now runs explicitly under #367's rule.

The servo Makefile records the revised two-CPU local measurement.

The hosted sample covers head `b94f53cc` in merge `4bb4317`.

[Run 36113401588](https://github.com/kebag-logic/milan-fpga/actions/runs/36113401588),
[job 108001867446](https://github.com/kebag-logic/milan-fpga/actions/runs/36113401588/job/108001867446), passed.

The window ran from 08:33:57.4 to 08:53:16.4 UTC.

The previous `milan_dp` budget used 37 hosted runs.
Those ran between 2026-09-15 and 2026-09-19, after #447's split.
Passing runs took 1055-1773 s.
The slowest runner class took 1726-1773 s across 19 runs.
Two runs timed out 1 s and 13 s early.
That 1800 s deadline became 2700 s under #444.
A timeout still fails the worker with exit 92.
`scripts/measure_test_evidence.py` pins the budgets.

The 2026-09-24 samples prompted [decision 5820240308](https://github.com/kebag-logic/milan-fpga/issues/387#issuecomment-5820240308).
It raises `milan_dp` to 3600 s and retains its controls.
Windows run from `shard: 4/5` through `PASS milan_dp`.
Each row represents one hosted sample.

| Revision | Window | Checks | Hosted job |
|---|---|---|---|
| dev `9d3288107e` | 1296.1 s | 9635 | [107573353073](https://github.com/kebag-logic/milan-fpga/actions/runs/35981190398/job/107573353073) |
| dev `57456af9` | 2133.3 s | 9720 | [107688389193](https://github.com/kebag-logic/milan-fpga/actions/runs/36015896775/job/107688389193) |
| PR #555 head `a9636e0f` | 2264.9 s | 9775 | [107720800104](https://github.com/kebag-logic/milan-fpga/actions/runs/36025349467/job/107720800104) |
| PR #555 head `a21cd358` | 2459.9 s | 9781 | [107763352706](https://github.com/kebag-logic/milan-fpga/actions/runs/36038109516/job/107763352706) |

The PR samples build candidate merges onto dev `57456af9`.
The day's observed spread was 1296-2460 s.
The `a21cd358` sample left 240.1 s of 2700 s: 8.9%.
That crossed [decision 5819379503](https://github.com/kebag-logic/milan-fpga/issues/387#issuecomment-5819379503)'s 10% trigger.
That historical budget left 1140.1 s: 31.7%, approximately 32%.
These historical samples do not measure the corrected candidate.
The five default gmstep controls stayed in `run` (#602) until #621.
The additional controls stay in the explicit `gmstep-mutants` campaign.
Those historical hosted shards allowed 120 minutes; #737's current limits appear above.
If later exact-head margin falls below 10%, split further.

#621 split further. Its small-step phase took the gmstep leg from 48 s to
253 s of CPU, and `milan_dp` ran that leg seven times: the clean leg, the
driver's positive control and five controls. Hosted run 38048622822 then
timed out at 4800 s. Dev's own windows before it were already above 60% of
that budget: 2972.7 to 3519.6 s on the six dev pushes from runs 37968528697
to 38067159953. The leg and its five default controls therefore moved to the
`milan_dp_gm_steps` suite, which the stable hash then gave worker 3/5, the
default worker with the most headroom: its jobs took 459 to 680 s in those six runs.
#727 replaced the hash with the measured-time split, which places the suite
by its own recorded duration.
The new suite keeps the 1800 s default budget. The clean leg runs every
phase once; the controls run without the #621 phase, which holds none of
their named checks. Its README records the native per-leg times at base,
at the #621 head and at the split head. Natively the leg and its controls
were 21.9% of `milan_dp` at base. Removed from the six dev windows above,
that projects `milan_dp` to 2323 to 2750 s, at most 57.3% of 4800 s. The
new suite projects to about 909 s, 50.5% of 1800 s. Hosted runs at the
pushed head confirm or replace both projections.

The `physical-gptp` job owns the physical-rate `milan_dp_gptp` suite.
It runs nightly at 01:17 UTC and on manual dispatch.
PR and push events exclude this job from execution.
Physical regressions therefore report nightly, outside the required PR aggregate.
The thirty-one default workers retain every other suite.

The physical suite has a 10800-second build-and-run deadline.
Its separate four-core `ubuntu-24.04` job permits 210 minutes total.
The remaining 30 minutes allow toolchain installation and evidence upload.
[#1385](https://github.com/kebag-logic/milan-fpga/issues/1385) raised them from 6900 seconds and 145 minutes.
At `9f6eea14` the hosted suite passed in 5597 seconds.
The night before, on a slower machine, the same commit was cut at 6900 seconds.
There the whole suite would have taken about 8900 seconds.
The earlier 2400-second hosted timeout established no upper slowdown bound.
Reference-platform timings and the decision appear in the [suite README](../../tb/verilator/milan_dp/README.md#ax7101-1x1-eight-channel-gptp-physical-rate-run).

The physical job records and verifies the event's exact SHA.
It uploads `physical-gptp-logs`, separately from `suite-logs-*` artifacts.
Failing DUT control transcripts reside below its `controls/` subdirectory.
The passing tally reads only top-level suite logs.
The standard driver retains its preflights, lock, timeout, verdict, and tally:

```sh
VERILATOR_JOBS=4 scripts/run_all_suites.sh /tmp/physical-logs --physical-gptp
python3 scripts/suite_tally.py /tmp/physical-logs --quiet \
  --expect-suite-root tb/verilator --physical-gptp
```

`ci_events.py` pins the physical job's full step sequence.
It pins event conditions, cancellation, deadlines, checkout, tooling, and evidence bindings.
Mutation tests reject disabled steps, altered budgets, and unbound evidence.
The default shard command is pinned separately.
The selector and tally share the default/physical inventory partition.

Yosys runs the complete top inventory on four weighted workers, under the
pinned toolchain the workflow declares: `YOSYS_VERSION` names the one Yosys
the gate's verdict is taken with, built from the upstream tag with its bundled ABC
submodule on a cache miss and proved by a version step that fails on any
other binary, and the sv2v release install is verified against the SHA-256
recorded in the workflow text (#287). The measured
heavy tops are isolated, while smaller tops are assigned with deterministic
longest-processing-time scheduling. Each worker uploads one result record per
top. The `yosys-portability` aggregate rejects:

- missing, duplicate, or unexpected top evidence;
- malformed or unreadable evidence, including a PASS top record without a
  numeric `cells` count (`cells=?` was every CI record's value for as long
  as the column existed, and nothing refused it — #287);
- any failed or timed-out worker;
- a missing or failed blocking tied-input gate;
- structural-gate ownership that appears more than once.

The tap-purity report remains informational in the combined Yosys script, which
preserves the existing local policy. Its result is still recorded exactly once.

**The result cache (#350).** Each Yosys worker runs `run.sh` with `--cache`
pointing at `${{ runner.temp }}/yosys-result-cache`, restored and saved by
`actions/cache@v4`. A top is skipped only when a stored PASS entry matches the
digest of its staged sv2v output, the exact Yosys program, the Yosys version
string and the Yosys binary's digest, the sv2v version, and the
generated ROM bundle digest (#520); and even then the
count it publishes is re-derived from the entry's stored `stat -json` by
`syn/yosys/result_cache.py`, which refuses an entry whose stored JSON disagrees
with its own `cells=` line, whose status is not PASS, or whose record is
malformed, so the top runs live instead. A miss runs exactly as it always has,
and a hit publishes the same result record a live run publishes; the shipping
`run.sh --list` inventory, the program and the recorded `cells=` values are
untouched. The trust boundary is GitHub's cache scoping, stated and pinned
rather than assumed: the save key ends in the run's own `github.sha`, so a
pull request's writes land in per-head state that only its branch can read;
the `restore-keys` prefix `yosys-results-<YOSYS_VERSION>-shard<N>-` lets a run
read the newest lineage of the same worker from its own branch or from `dev`,
and the entries `dev` published (its pushes and the nightly) are the read-only
seed. No candidate can write a cache another branch reads, `run.sh` never
rewrites an existing entry, and the workflow passes no `--cache-seed`: the
restored directory is the seed. `syn/yosys/cache_selftest.py`, run by the fast
workflow's Yosys job, drives a cold run, a warm hit, a forged entry that must
be refused and a read-only seed against the real script.

The ROM bundle binds exact filenames and generated bytes.
PP images are `ltn_rom.hex` and `ucode.hex`.
The gPTP image is `gptp_ucode.hex`.
Generation and existing nonempty checks precede digesting and lookup.
Names use fixed lexical order, independent of directory enumeration.
Each NUL-terminated name precedes an eight-byte big-endian content length.
The image bytes follow; SHA256 covers the complete concatenation.
Every selected top uses this conservative three-image bundle.
Lookup and store share its identity in both modes.
Schema 2 entries require that identity in both cache tiers.
Old-schema evidence runs live; no old PASS is upgraded.
Real-gate controls vary each image while retaining other key inputs.
Failed generators and empty/missing images retain their existing refusals.

### The proof kit's self-tests

The [refactoring proofs](REFACTOR_PROOFS.md) themselves run by hand, for the pull request that needs them. What CI
proves is that their checkers still refuse a planted defect with the pinned tools (#1384):

```sh
python3 scripts/proof_selftest.py --require-tools
```

- **Where:** one step of `verilator-netlist-shard`, before its suites. That job has the pinned Verilator and Yosys on
  its `PATH`. It runs with the full CI, not with the fast one, so a fault shows at the next full run.
- **PyYAML:** the step installs it, because the self-test of `compare_cells.py` reads the census script, which needs it.
- **A missing tool is a failure.** Without `--require-tools` an arm whose tool is absent prints `SKIP`, and the
  command still passes.
- **The last line counts too.** The step fails unless the log ends with `proof kit self-tests: PASS`. A self-test that
  loses the output of the process would otherwise hide its own lines (#1248). The command itself refuses such a
  self-test by name.
- **Its time** is 90 of the seconds that `suite_shards.py` counts for worker 3 before its suites.
- **To change it,** edit the step in `.github/ci-templates/rtl.yml`, then run `scripts/ci_gate_workflows.py` and
  `scripts/generate_ci_evidence_pins.py`.

## Nightly and manual dispatch

**The nightly** validates whatever `dev` points at when the cron fires. Its
value is environment drift: the Verilator and Yosys build caches (both tools
are pinned and version-verified, so the drift a nightly can find is the
cache or its build inputs, not the version), the Yosys result cache seed it
republishes for `dev` (a nightly hit rate below the tree's change rate is a
cache-scoping finding), the jemalloc preload (a speed
choice `syn/yosys/run.sh` makes only when the
library is installed, never a pass criterion), the hash-locked HDL reference
parser install,
the pinned `tsn-gen` revision and the LiteX pins all move under a tree that
did not, and
without the nightly the next pull request is the first thing to find out. A
red nightly on a tree whose last push was green is therefore a toolchain or
dependency finding, not a regression of the tree; file it as an Issue against
the pin or cache it names. `gh run list --workflow rtl.yml --event schedule`
lists the scheduled runs.

**Manual dispatch** starts the exhaustive workflow on the tip of a branch:

```sh
gh workflow run rtl.yml --ref <branch>
gh run list --workflow rtl.yml --event workflow_dispatch --limit 3
```

The run uses the `rtl.yml` of that branch and validates that branch's tip,
pinned as `GITHUB_SHA` like every other event; there are no inputs. Its
concurrency group includes the branch ref and the physical-run category.
Push and pull-request runs cannot cancel scheduled or dispatched physical evidence.

An agent uses dispatch in two situations:

1. **A draft head that needs exhaustive evidence without flipping ready.** The
   draft state is the cost lever: hosted workers stay idle while a PR is
   changing. When a draft needs the full inventory once, for example to
   measure a sweep before asking for review, dispatch on the branch instead of
   marking the PR ready and back.
2. **Recovery after a cancelled or expired run.** A ready PR whose last full
   run was cancelled by a later push that never completed, or whose artifacts
   have passed their 3-day retention, is re-validated on its exact head
   without an empty commit.

The merge bar reads exact-head evidence. A dispatched run names the SHA it
validated in its gate output and in both aggregate verdicts, so a reviewer
compares that line with the PR head before counting it.

**The default-branch assertion.** The cron was inert for three weeks because
the default branch was `main`, and no gate that reads files can see that
repository setting. So `full-ci-gate` reads it live on every run, with
`gh api repos/<owner>/<repo> --jq .default_branch` handed to
`scripts/ci_events.py --require-default-branch`, and prints
`default_branch=<observed> expected=dev event=<event>`. A scheduled or
dispatched run refuses to continue unless the observed value is `dev`, naming
the branch it saw; a value it could not read refuses too, since an unknown is
not agreement. A pull-request or push run prints the value and carries on:
those runs are about the tree, not the setting, and a contributor's PR must
not go red for a repository setting it cannot change. A drift is therefore
visible on every run and fatal on the first run it would misdirect, instead
of surfacing as a nightly that silently stopped. `ci_events.py --check` holds
the assertion in its fail-closed shape. That shape is not only what the step
says: a check that reads a step's contents and nothing about the conditions
under which it runs holds the wrong perimeter, which is what #209 found. So it
is exactly these twelve things in the source workflow contract under
`.github/ci-templates/`. The generated workflows retain that contract and
add the exact installation-cache, execution-evidence and failure-cancellation
steps defined by the generators. `ci_events.py` checks both levels: all
original negative controls still run against the source contract, and every
generated job, step, condition, environment and permission must equal the
generator's output. Thus an extra generated step is accepted only when the
generator defines it; the numbered source-step counts below are not counts of
the instrumented job:

1. **The script text.** The step's `run:` is pinned verbatim (whitespace
   aside) to three lines: `set -euo pipefail`, one unconditional
   `observed="$(gh api ...)"` read, one verifier call after it. A substring
   recognizer was fooled by a decoy, a literal `observed=dev` beside a
   `gh api` inside `if false`; the pin refuses it, and the structural reasons
   name what a deviation did: a second assignment, a value not sourced from
   the live call, control flow around the read, a comment line, the call
   before the read.
2. **The step keys.** The step carries exactly `name`, `env` and `run`, and
   its `env` exactly `GH_TOKEN`. A key beside a canonical script decides
   whether, on which events, or by which interpreter it runs: `if: false`,
   an `if:` naming only the events the assertion does not govern,
   `shell: bash -n {0}` (parsed, never executed), `continue-on-error`, a
   `working-directory`, or a `GH_HOST` / `GH_CONFIG_DIR` that points `gh`
   away from this repository. Each refusal names the key.
3. **The job's run conditions.** `full-ci-gate` carries no `needs`, no `if`,
   no `continue-on-error` and no `defaults`, and the workflow carries no
   top-level `defaults` (a `defaults.run.shell: bash -n {0}` parses every
   script and executes none). `needs` is one of them because a job that needs
   another job is a dependent, and a dependent of a skipped job is skipped,
   taking every assertion inside it: a `noop` job carrying
   `if: ${{ github.event_name != 'schedule' }}` plus a `needs: [noop]` on the
   gate leaves every pinned character in place and stops the assertion running
   on the one event it exists for.
4. **The step sequence.** The gate job carries exactly five steps, in this
   order: the checkout with `fetch-depth: 0`, the pin step (`id: target`), the
   default-branch step, the contract step, and the decision step
   (`id: gate`). The order is part
   of the contract, because the assertion runs the `ci_events.py` the checkout
   brought and the decision diffs the tree that checkout produced; the count is
   part of it too, because a step inserted anywhere runs before everything
   after it and can change what those steps read, and an entry appended to
   `GITHUB_PATH` puts another `gh` ahead of the runner's. A refusal names the
   position, what belongs there, and what it found. The same pin reaches
   every job in the four files: the four non-RTL carriers through item 11
   (#295), the seven RTL jobs -- the two shard workers, the two exhaustive
   aggregates, `verilator-lint`, `bdd-conformance` and `yosys-elaboration`
   -- through item 12 (#406), and this job, the physical leg, the fast
   selector and the fast verdict through the same comparison, over the
   lists `RTL_SIBLING_STEP_LISTS` records beside their own rules. For the
   two RTL files that is a standing invariant and not an enumeration of
   today's jobs: the checker reads both files' source contracts (the
   templates, which it checks in place of the generated files) for their
   job lists and
   refuses, by name, any job of either whose whole step list nothing
   records, and any job a recorded list names that its file no longer
   declares. Whether a job is pinned is a COMPARISON, never a claim and
   never an inference from what some rule refuses: the recorded list is
   held against the live job by count, order, identity, key set, env
   bindings, recorded `if`, recorded `with` and the recorded `id`,
   `continue-on-error` and `working-directory`, and nothing short of that
   counts as coverage. A rule that refuses something about a job -- a step
   count, a `run` body, a script -- leaves which steps the job runs
   unheld, so it is not a pin. A job appended to `rtl.yml` or to
   `rtl-fast.yml` is therefore
   red until its own step list is recorded in `RTL_SEQUENCE_PINS`; in
   `rtl-fast.yml` it is red twice over, because the verdict must `needs`
   every other job in the file and the verdict's new result binding needs
   an entry in `INHERITED_STEP_ENV`. A job or step list that only the
   generator produces is outside these recorded lists. `ci_events.py`
   holds it by requiring the generated file to equal the generator's output
   (`check_generated_workflow`). In `rtl-fast.yml` those are `yosys-tool`
   and the rewritten `yosys-elaboration` (#789). Two judges in
   `scripts/ci_fast_tool_selftest.py` also hold both of their step lists
   whole (see [Fast feedback](#fast-feedback)). `fast_tool_retention` holds
   the derived lists against the template. `fast_tool_emission` holds the
   emitted lists, after every stage, against the shared install and runtime
   transforms' output on the derivation, with only the two tool key strings
   different. For what those shared transforms emit in any job of the four
   files, the comparison is the only whole-list hold.
   In `rtl.yml` they are `yosys-tool`, `verilator-netlist-shard`
   ([One pinned Yosys](#one-pinned-yosys)), the case-union jobs, and the shard
   workers and `verilator-suites` aggregate whose steps the generator
   rewrites. There the comparison is the only whole-list hold, and a change
   to the generator regenerates past it. In `docs.yml` and `elaborate.yml` the
   pin covers the jobs those two files carry today: neither is read for its
   job list, so a job appended to either is not refused by this rule. The
   contract step is
   this gate's SECOND hosted runner (#261, maintainer review on PR #293):
   its script is exactly `python3 -m pip install --quiet pyyaml` followed by
   `python3 scripts/ci_events.py --check`, its keys exactly `name` and `run`,
   and it is refused when removed, given an `if`, a `continue-on-error`, a
   `|| true`, or moved behind the decision. It exists because `docs-check`
   cannot police itself: every job-level lever that neuters that job
   (`if: false`, a `needs` on a skipped job, `continue-on-error`,
   `defaults.run.shell: bash -n`) also prevents or neuters the one step in
   docs.yml that would have refused it, and a skipped or falsely green
   required context satisfies the ruleset. This job cannot be neutered the
   same way: a gate that is skipped or fails makes both required aggregates
   fail closed (item 8), so the finding reaches the merge bar from a job
   docs.yml does not gate. Measured under act: `if: false` on `docs-check`
   fails the contract step, `full-ci-gate` fails, and both aggregates fail on
   the absent gate.
5. **The sibling steps' keys.** The pin step, the contract step, the
   decision step and the
   checkout are pinned to their own key sets exactly as the default-branch
   step is, so `if: false`, an `if:` naming only some events, a `shell:`, a
   `continue-on-error` or a `working-directory` on any of them is refused by
   name; the decision step's `env` is exactly `EVENT_NAME`, `PR_DRAFT`,
   `PR_BASE_REF` and `PR_HEAD_SHA`.
   Each uses the source expression item 6 requires, and the checkout keeps `fetch-depth: 0` (the decision step
   needs the merge's first parent or the replay's live-base ancestry,
   which a shallow clone need not carry).
   `if: false` on the pin step or on the decision step leaves the assert step's script canonical and publishes no `run_full` at all.
   Additionally, neither the workflow's top-level `env` nor `full-ci-gate`'s
   own names any `GH_*` variable: the step's `env` is pinned to exactly
   `GH_TOKEN`, but a `GH_HOST` or `GH_CONFIG_DIR` set at either level above it
   reaches the same `gh` without appearing anywhere in the step. Item 12 widens that from `GH_*` to every name at every level.
6. **The env bindings.** A pinned step's `env` is held as a name *and* the
   source expression that name is bound to, because the name is not the
   contract. The decision step carries
   `EVENT_NAME: ${{ github.event_name }}`,
   `PR_DRAFT: ${{ github.event.pull_request.draft }}`,
   `PR_BASE_REF: ${{ github.event.pull_request.base.ref }}` and
   `PR_HEAD_SHA: ${{ github.event.pull_request.head.sha }}`; the
   default-branch step carries `GH_TOKEN: ${{ github.token }}`; each verifier
   step binds `GATE_SHA` to `full-ci-gate`'s `target_sha` output, derived from
   that job and output rather than restated. Names alone held nothing where it
   mattered: `PR_DRAFT: "true"` is valid workflow YAML that keeps all four
   names and all four keys and makes a ready RTL pull request publish
   `run_full=false`, on which both worker matrices skip, both aggregates skip
   under the no-op exception in item 8, and the skipped required contexts
   satisfy the ruleset -- a false green, not a refusal.
   Rebinding `PR_BASE_REF` changes the replay's live-base lookup.
   Rebinding `PR_HEAD_SHA` changes its scope endpoint.
   The `ACT` marker selects the source-head replay path; hosted uses the merge.
   `EVENT_NAME: pull_request` makes a non-PR run take that PR path. A refusal
   names the step, the variable, the expression required and the one found.
7. **The decision step's script.** Pinned verbatim after whitespace
   normalization, the way the default-branch step's is, and refused by naming
   the first line that differs rather than dumping the script. The
   normalization every pin shares is the shell's, not Python's (#444,
   [R197] F4, [R198] N1): a backslash-newline joins with nothing, words
   separate on space and tab, lines break on LF, and any other space,
   separator, control or unprintable character is refused by name instead of
   normalized away, because bash reads those as part of a word. Under the
   older rule a continuation inside a comparison (`!=\` then `success`), a
   no-break space or a U+2028 normalized to the canonical text while bash
   read a different script: both exhaustive aggregates' worker-result steps
   then exited 0 on a failed, cancelled or timed-out worker, and this step
   published `run_full=false` for a ready RTL pull request. The bindings in
   item 6 hold what the step reads; this holds what it does with what it read,
   because `run_full=true` rewritten to `run_full=false` changes no pinned
   name and no pinned key and publishes the explicit no-op on every ready RTL
   pull request. The structural reason is checked first: the selector's
   `--selftest` runs exactly once and before the script reads the selector's
   answer, so a selector is never trusted to decide a run without its own
   proof. Re-indenting the script or wrapping a continuation differently is
   the same script and still passes.
8. **The verifier steps.** Each aggregate's `--require-target-sha` step
   carries exactly `name`, `if`, `env` and `run`; its `if` is exactly
   `${{ always() }}` (any other condition can skip the verification, and a
   skipped step passes the job); its `env` exactly `GATE_SHA`; and its
   script equals a canonical form derived from the job's own download step
   and the worker matrix, so `--expect` is the shard count and no line can
   reassign a source before the call. The aggregate jobs keep their
   documented fail-closed `if` verbatim and carry no `continue-on-error` or
   `defaults`: they skip only when `full-ci-gate` succeeded and explicitly
   published `run_full=false`; any other selector result runs the aggregate
   into the SHA/shard refusal path.
9. **The published outputs.** `full-ci-gate`'s `outputs` map is a
   NAME to EXPRESSION mapping exactly as a step's `env` is, and it is held by
   the same comparison: exactly `run_full`, `rtl` and `target_sha`, bound to
   `${{ steps.gate.outputs.run_full }}`, `${{ steps.gate.outputs.rtl }}` and
   `${{ steps.target.outputs.target_sha }}`, each derived from the step that
   computes it rather than restated. This is the publication path, and it is
   not the same object as item 7: no downstream job reads the decision step's
   output, they read `needs.full-ci-gate.outputs.run_full`, which is this
   map. Checking only that `target_sha` existed therefore held nothing where
   it mattered, because `run_full: ${{ 'false' }}` is valid job-output YAML
   that leaves every pinned step key, every env binding and every character
   of the decision script in place while the job exports the literal `false`:
   both worker matrices skip, both aggregates skip under the item 8 no-op
   exception, and the skipped required contexts satisfy the ruleset. A
   refusal names the job, the output, the expression required and the one
   found.
10. **The consumers of that decision.** Every job that needs `full-ci-gate`
    carries a pinned `if`, with no residue. The workflow's aggregate is the
    job whose display name is the public required check the merge bar reads,
    and it carries the fail-closed `if` of item 8; every other job that needs
    the gate is a consumer, and carries exactly
    `${{ needs.full-ci-gate.outputs.run_full == 'true' }}` and no
    `continue-on-error` or `defaults`. A job added later that depends on the
    gate lands in the consumer class and is refused until it carries that
    `if`, so this perimeter is closed under addition rather than being a
    list of the escapes earlier rounds happened to find. The closure runs in
    both directions ([R2] on PR #239): every job an aggregate lists in its
    own `needs` is classified too, as the selector, as a consumer, or as a
    held contributor that carries no `needs`, `if`, `continue-on-error` or
    `defaults` of its own. A job wired straight into an aggregate without
    needing the selector, as `bdd-conformance` is, previously landed in no
    class, so an `if: false` on it retired the specification suite with
    every hosted context green and the aggregate accepting the skip.
    Separately, no expression anywhere in either RTL workflow may read an
    output a job does not publish, and no static `needs` chain of any kind,
    `.result` as well as `.outputs.<name>`, may name a job the reader does
    not list in `needs`: each mistake evaluates to the empty string, so
    every comparison against it is false and every step or job gated on it
    skips. The audit resolves GitHub's dotted, bracket and mixed static
    spellings --
    `needs.<job>.outputs.<name>`, `needs['job'].outputs.name` and
    `needs['job']['outputs']['name']` -- as the same reference. A dynamic
    `needs[...]` access is refused because the producer and output cannot be
    proved statically.

    `rtl-fast.yml` publishes the same shape, from its `changes` job to
    `verilator-lint` and `yosys-elaboration`, and is held by the same check.
    Its aggregate accepts a skipped consumer only when `changes` succeeded
    and published `rtl` as `false`, since a docs-only change legitimately
    runs no RTL lint. Therefore the producer is held too: `changes` carries
    no `needs`, `if`, `continue-on-error`, `defaults` or job-level `env`; the workflow carries no top-level
    `defaults`; and its exact
    three-step sequence is `actions/checkout@v4` with full history, the
    `scope` step, then the fast pre-gate, whose keys, `if` and normalized
    script are pinned whole. The scope step's keys and four env bindings are pinned, and
    its normalized canonical script must self-test `ci_scope.py`, derive the
    conservative changed-file set, read the selector answer and publish that
    answer. An empty or forced-false publication can no longer skip both RTL
    consumers into the accepted docs-only path.

    The verdict half of the fast lane is held the same way ([R2] on PR
    #239). Because the aggregate runs under `always() && !cancelled()`, its
    one verdict step is the entire conversion of four job results into the
    required `rtl-fast` context, and an `if` on that step, a result binding
    rebound to the literal `success`, or a `case` widened to
    `success|skipped|failure` each turned a FAILED fast job into a green
    required context while every job key stayed canonical. So the aggregate
    must list every other job of the workflow in its `needs`, which also
    refuses an entry quietly dropped from the verdict; its single step
    carries exactly `name`, `env` and `run`; its env is derived from that
    `needs` list, one `<JOB>_RESULT` name per needed job bound to
    `${{ needs.<job>.result }}`, and `CHANGES_RTL` bound to the selector's
    own `rtl` output; and its normalized script equals the canonical form
    derived from the same list. That form accepts `success` from any job. It
    accepts `skipped` only from a job that needs `changes`, and only when
    `rtl` is `false`. `changes` and `bdd-conformance`, which always run, must
    succeed, and an `rtl` answer other than `true` or `false` is refused. A
    draft runs every fast gate, so it excuses no skip here; the draft
    exception belongs to the full workflow's aggregates (item 8).
    `scripts/ci_fail_fast_selftest.py` runs the generated verdict with each
    single unexpected skip, each invalid scope, a docs-only run, a draft run
    and a failed pre-gate with every consumer skipped. Each public check name (`verilator-suites`,
    `yosys-portability`, `rtl-fast`, `elaborate`, `docs-check`,
    `wire-accountability`, `docs-check-no-git`) must be carried by exactly
    one job, so a second job renamed to a required name cannot make the
    ruleset's binding ambiguous. The rule reads a job's `name` as a literal,
    and GitHub evaluates it as an expression, so a `name` containing `${{`
    is held too ([R4] on PR #293): it may reference nothing but
    `${{ matrix.<key> }}` lists of the job's own literal `strategy.matrix`
    -- the sharded workers' `Verilator shard ${{ matrix.shard }}/${{
    matrix.total }}` is the shape this tree carries -- every rendering is
    enumerated and refused if it equals a required name in any file, and
    any other expression (`${{ 'docs-check' }}`, a `github`, `vars` or
    `needs` context, a matrix carrying `include`/`exclude` or built by
    `fromJSON`, a referenced key that is not a non-empty list of literal
    scalars, a `${{` the expression scan does not match) is refused
    outright because it cannot be enumerated here. The lists must be
    literal to the last character: the runner evaluates `strategy` before
    the matrix expands, so `n: ["${{ 'docs-check' }}"]` under
    `name: ${{ matrix.n }}` publishes the required name while an
    enumeration would see the text ([R3] round 4 on PR #293).
    `name: ${{ 'docs-check' }}` on a `run: true` job published a second
    check run under a required name that no literal comparison saw, in all
    four workflow files. And the count is per name, not per file: a job in
    any of the four files whose display name is a required name another
    workflow owns is refused, because the merge bar binds the name and a
    docs.yml job literally named `elaborate` is a second `elaborate` on
    every pull request the two workflows share ([R4] round 2 on PR #293).
    Nor is it per inventory (maintainer review on PR #293): the reader
    lists every `.yml`/`.yaml` under `.github/workflows/`, inventoried or
    not, parses each, and builds one map from required name to
    `(file, job id)` over all of them; each of the seven names must map to
    exactly one entry, in its owning file, under its own id, and a job in
    an un-inventoried file may carry no expression `name` at all, because
    nothing outside the inventory is legitimately named by one. A fifth
    file carrying `docs-check` -- which GitHub runs and binds all the same
    -- was invisible to the four-file inventory and is refused naming the
    file and the job.
11. **The non-RTL required contexts.** `docs-check`, `wire-accountability`,
    `docs-check-no-git` and `elaborate` are four of the seven names the merge
    bar reads, and their workflows have no aggregate: the carrier job IS the
    required context, and a skipped required context satisfies the ruleset.
    Both workflows sat outside items 1--10 (#261, found by the round-6 review
    of PR #239): `if: false` on `docs-check` retired this gate itself, since
    docs.yml was then the only workflow that ran `--check` (the gate job of
    rtl.yml is the second runner since PR #293, item 4), and
    `continue-on-error` on `elaborate` retired the elaboration gate, each
    with `checked=171 findings=0`. So the job carrying each of those names is
    held at the job level exactly as an RTL contributor is: no `needs`, no
    `if`, no `continue-on-error`, no `defaults`, and no top-level `defaults`
    on the workflow, each refusal naming the job and the key. The builder
    contract already held `docs-check` and `elaborate` for its own reason;
    the rule now reaches `wire-accountability` and `docs-check-no-git`,
    which no builder step touches, and the three documentation names join
    the one-carrier rule of item 10. The name and the content are held on
    ONE job ([R3] on PR #293): the merge bar binds a display name, the
    content checks read `docs-check` and `elaborate` by job id, and held
    apart the real job renamed to `docs-check-real` beside a `run: true`
    job named `docs-check` passed with no finding -- the unique carrier had
    no neuter key, the id-named job kept its pinned steps, and the required
    context ran nothing. So the job whose id is the public name must carry
    it. The seven gate steps inside the four jobs are pinned too (#295, #303,
    #378 and #1166): `docs-check`'s ci_events, imported-gPTP, em-dash and
    HDL size steps,
    `wire-accountability`'s gate step, `docs-check-no-git`'s single step,
    and `elaborate`'s scope step. The four documentation
    steps each carry exactly `name` and `run`, the em-dash and the HDL size
    step `name`, `env` and `run`. Their scripts equal the recorded
    canonical forms after whitespace normalization, so a
    step-level `if`,
    `shell`, `continue-on-error` or `working-directory`, and a `|| true`
    or any other rewrite beside the call, is refused naming the step;
    the imported-gPTP body is bound to the exact step name, so leaving the
    canonical calls under another recorded name while that named gate becomes
    `run: true` is also refused. Its two commands are indivisible evidence:
    the parent checker validates current links and integration facts, and the
    donor build validates the documentation at the exact linked commit;
    the em-dash body is bound the same way ([R0] on PR #384), because its
    event selection, its null and empty base refusals, the fetch of a base
    the shallow checkout lacks and the gate call are one script -- `--base
    HEAD` judges no line and a `|| true` reports none, and each left every
    recorded key, name and binding in place; the HDL size body derives its
    base in the same words, because without it a number raised with no
    reason passes;
    `elaborate`'s scope step is held as the decide step is (item 7, the
    #209 precedent) -- keys exactly `name`, `id`, `env` and `run`, its three
    env bindings (`EVENT_NAME`, `PR_BASE_REF`, `PR_HEAD_SHA`) pinned to
    the source expressions in item 6, `ci_scope.py
    --selftest` exactly once and before the script reads the selector's
    answer, and the whole script canonical -- so `if: false` on the step
    that publishes the output every elaboration gate's guard reads, a
    script rewritten to publish a literal `rtl`, and a dropped self-test
    are each refused. Each gate step must also be PRESENT exactly once in
    the job of the required id: a job body replaced wholesale by
    `run: true` with the real body's id renamed away, a removed gate
    step, or an appended duplicate `X:` mapping -- which PyYAML parses
    last-wins, so the id-named job IS the stub -- is refused naming the
    job, and the self-test proves the last-wins parse on a real appended
    duplicate on disk. And each carrier's whole step list is pinned the
    way item 4 pins the gate job's: count, order, each step's identity
    (its literal `name`, or its `uses`), each step's exact key set and
    env bindings, each recorded `if` verbatim (the scope guard on
    `elaborate`'s gated steps, `always()` plus the guard on its cache
    write-back) and each recorded `with` mapping exactly -- `docs-check`'s
    em-dash gate (#378) and HDL size ratchet (#1166) are the two
    documentation steps recorded with an `env`, their `EVENT_NAME`,
    `PR_BASE_REF` and `PUSH_BEFORE_SHA` bound to their source expressions,
    and `docs-check`'s checkout carries `fetch-depth: 0` because these two
    steps derive their base by merge-base
    against the base BRANCH: GitHub freezes `pull_request.base.sha` when the
    request opens while the job checks out the merge into the current base
    tip, so the recorded oid attributed other pull requests' lines to the
    branch under test (the maintainer's finding on PR #384, the same lesson
    as #292) -- so a `run:` or
    `uses:` step inserted anywhere in the four jobs -- a `BASH_ENV`
    written to `$GITHUB_ENV`, a `$GITHUB_PATH` prepend, a third-party
    action, or any content at all -- is refused naming the job and the
    position, as are a removed, reordered or renamed step, a loosened
    step `if`, and a rewritten cache or upload `with`.

    Every recognized carrier `run` body is also pinned (#407).
    `CARRIER_STEP_LISTS` records each canonical script beside its step identity.
    Existing canonical gate scripts are reused; specialized checks still apply.
    Comparison uses item 7's whitespace normalization.
    Refusals name the job, step, and first differing line.
    Missing script records fail closed, even with unchanged workflows.
    `uses` steps retain their recorded `with` mappings.

    Mutation arms derive from live carrier steps, independently of records.
    Each body faces replacement, appended-command, and `continue-on-error` controls.
    Every normalized line gets a trailing `|| true` control.
    These include bounded `--check` calls and the AC5 idiom call.
    Multi-command bodies additionally lose a command and reorder distinct lines.
    Bodies carrying proof/check flags additionally lose a flag.
    Python gates, bounded ratchets, builder gates, and reference builds participate.
    A checker returning no findings fails every mutation arm.
    Whitespace reformatting and matching record updates remain accepted.

    Every legitimate script edit explicitly updates its canonical entry.
    Both edits belong in the same commit.
    Mutation arms derive automatically from the live body, independently.
    Never regenerate expected scripts during checking from candidate workflows.
12. **The inherited execution environment.** None of the keys above is
    `env`, and a name set at the workflow or job level reaches every step's
    shell before any pinned script runs: `BASH_ENV` names a file bash
    sources at the start of every non-interactive shell -- which a `run:`
    step is -- so `env: BASH_ENV: scripts/ci-bypass.sh` with a checked-in
    file holding `python3() { return 0; }` turned every python gate of every
    protected job, the gate's contract step included, into a no-op with
    every pinned key and script character in place and the required context
    green (maintainer [R0] on PR #293). A blacklist of known names is the
    wrong shape, because the runner's shell honours more than this page can
    enumerate, so the environment is held by exact allowlist at all three
    levels, in every one of the four files: the workflow-level `env` names
    exactly what the tree carries today (`VERILATOR_VERSION` and
    `TSN_GEN_REV` in the exhaustive workflow, `VERILATOR_VERSION` in the fast
    one, nothing in the other two); no job carries a job-level `env`; and
    the names a job's steps bind stay inside that job's recorded set (the
    gate's five, the workers' shard and target names, the aggregates'
    `GATE_SHA` and `SHARD_RESULT`, the selectors' event names, the verdict
    step's result bindings, `elaborate`'s scope triple, `docs-check`'s
    em-dash and size-ratchet triple (`EVENT_NAME`, `PR_BASE_REF`,
    `PUSH_BEFORE_SHA`),
    and nothing else in the documentation jobs). Each
    refusal names the scope, the job or step, and
    the surplus names. Measured under act: a job-level `BASH_ENV` on
    `docs-check` makes that job's own gates green and `full-ci-gate`'s
    contract step refuse it, so both required aggregates fail. Declared
    `env` is not the only key that reaches those shells ([R4] round 6 on
    PR #293): `jobs.<id>.container` carries its own `env` map and chooses
    the image every step's `python3` comes from, `services` starts more of
    them, a step's `shell` picks the interpreter, and GitHub can add a key
    tomorrow. So the KEY SETS are held the same way: a workflow may carry
    only `name`, `on`, `concurrency`, `env` and `jobs`; a job only `name`,
    `runs-on`, `timeout-minutes`, `steps`, `needs`, `if`, `outputs` and
    `strategy` -- and that rule reaches EVERY job, an added standalone one
    included: `defaults` and `continue-on-error` are refused here as well
    as by the per-class rules, because those classify only the jobs they
    know, and a new job carried either with no finding (maintainer [R0]
    round 4 on PR #293); a step only `name`, `run`, `uses`, `with`, `id`, `env`,
    `if`, `continue-on-error` and `working-directory` -- what the tree
    carries today -- and a surplus key is refused by name whatever it does.
    The runner sets the same inherited environment from INSIDE a job too
    ([R3] round 8 on PR #293): any `run:` step may write `$GITHUB_ENV` or
    prepend `$GITHUB_PATH` for every later step, and a local `./` or
    third-party `uses:` runs code this page never reads; one added line in
    any job without a pinned sequence set `BASH_ENV` at run time with every
    declared level clean. So those are held by allowlist as well: exactly
    four recorded steps may mention either file (the two Verilator PATH
    steps, the tsn-gen `TSN_GEN_ROOT` export, the sbt PATH step), each
    bound by its normalised SCRIPT and appearing exactly once in its job --
    a name alone let the writer's own script gain a hostile line, and an
    added step under a recorded name write anything ([R3] round 9 on PR
    #293) -- every other mention is refused naming the step, a `uses:`
    outside the five recorded `actions/*` versions is refused, every
    checkout's `with` may carry nothing but `fetch-depth: 0`, a job may
    carry `outputs` or `strategy` only where the tree records it, a step may
    carry `working-directory` only on the one step that records it and
    only with its recorded value -- the behave step, `tests`; anywhere else
    the key, and on that step any other value, redirects a gate to a
    checked-in decoy tree ([R4] round 7, [R3] round 10 on PR #293) -- and a
    non-mapping `env` is refused at every level. #295 closed the step-list
    class for the four non-RTL carriers (item 11) and #406 closed it for
    the seven RTL jobs -- the two shard workers, the two exhaustive
    aggregates, `verilator-lint`, `yosys-elaboration` and
    `bdd-conformance` -- so every job in the four files' source contracts
    now carries the sequence pin of item 4 (a job or step list only the
    generator produces is held as item 4 states): its step list is pinned by count, order,
    identity, key set, env bindings, recorded `if` verbatim and recorded
    `with` exactly, plus the `id`, `continue-on-error` and
    `working-directory` a step records (the workers' `strategy.matrix`
    stays with the shard-denominator rule, the result cache's `with` with
    #350's). An inserted step of ANY content -- one reaching
    the runner's environment file without spelling its name included (the
    `_runner_file_commands` glob, an indirect expansion, a checked-in
    script) -- is refused naming the job and the position, and so are a
    removed, reordered or renamed step, an `if: false` on an ungated
    step, a dropped or loosened guard on a gated one, and a rewritten
    cache, upload or download `with`. The cost is deliberate: a legitimate
    step change in an RTL job -- a bumped cache key, a new toolchain step,
    a renamed step -- is refused until the job's entry in `RTL_STEP_LISTS`
    (`scripts/ci_events.py`; the four carriers' entries are
    `CARRIER_STEP_LISTS`, and the gate job, the physical leg, the fast
    selector and the fast verdict are `RTL_SIBLING_STEP_LISTS`) changes
    with it in the same commit, and the refusal names the job, the
    position, what belongs there and what it found. WHICH jobs a step list
    must be recorded for is not decided in the checker at all, and neither
    is which of them count as held. The two RTL files are read for their
    job lists, every job either declares is held against its recorded list
    by that same comparison, and a job no list records is refused by name
    (item 4). So one edit dropping a job's entry leaves that job in its
    workflow held by nothing, and the tree red; and so does any line
    claiming that some other rule covers it, because coverage IS the
    comparison and there is no holder to claim. A rule that refuses a step
    count, a `run` body or a script is not a whole-list pin, and a rule
    that already refuses the live tree reports that refusal in the same
    verdict rather than anywhere the coverage decision could discard it.
    The self-test plants the edits rather than describing them: a dropped
    entry, an entry truncated to two steps, an entry with one recorded key
    removed, a list recorded for a job the file does not declare, and a
    job appended WITH its list recorded, which is accepted because
    recording what a job runs is the remedy rather than an exemption. The
    arms that hold each job are derived from the live job, not from a
    table of rows, so dropping a job's entry does not retire its arms
    either: they go on demanding the position and identity refusals the
    recorded list made, which the coverage refusal is not one of, so
    `--selftest` goes red beside `--check`. The trust boundary is the
    checker's source. Recording a step list for a job pins it to exactly
    the steps recorded, which is what review reads, and there is no way to
    mark a job pinned without writing down what it runs; an arbitrary
    rewrite of the checker is outside that boundary, and what stands
    against it is the gate's own proof -- the coverage rule uncalled, its
    recorded-list item, its must-exist item or its comparison removed each
    fail named `--selftest` arms with `--check` still green.

    Every recognized run script in those seven jobs is pinned (#439).
    `RTL_STEP_LISTS` records canonical normalized scripts beside their step identities.
    The sibling `full-ci-gate` SHA-pin script is also pinned:
    "Print the event and pin the one SHA this run validates".
    Its canonical record belongs to `RTL_SIBLING_STEP_LISTS`.
    Both use item 11's comparison and item 7's unchanged normalization.
    Refusals name the job, step, and first differing normalized line.
    Missing, empty, malformed, and stale records fail closed.
    Existing specialized checks and step-list membership authority remain independent.
    Action steps retain their recorded keys and `with` bindings.

    Maintain each canonical entry alongside its matching workflow script.
    Both edits belong in the same commit, as for carriers.
    Shared canonical constants avoid duplicating identical scripts.
    Separately specialized pins must still agree with any maintained body.
    Never derive expected scripts from candidate workflows during checking.

    The new controls derive their population from live RTL steps.
    Every normalized line faces swallowing, deletion, and replacement controls.
    Syntax and comment lines additionally participate in the textual comparison.
    The SHA controls delete its mismatch block and neutralize `exit 1`.
    Each requires the content comparison's own named first-line diagnostic.
    An earlier specialized refusal cannot satisfy that expectation.
    Record controls exercise the actual sequence-to-content comparison wiring independently.
    Removing the content comparison or either RTL condition fails controls.
    Matching script/record maintenance and existing whitespace reformatting remain accepted.

    The four non-RTL carriers now pin every recognized script (#407).
    Their maintenance remedy is recorded in item 11.
    The second runner checks these pins independently through `ci_events --check`.
    A swallowed Python idiom call therefore leaves that step green,
    but both jobs' contract steps refuse it by name.
    `docs-check` fails; the exhaustive aggregates also fail closed.

`--selftest` covers, one at a time: the step removed, the token missing, the
live read replaced by an echo, the event not passed, `|| true`, the decoy
itself, a literal after the real read and after the call, `gh api` in a
comment only, `observed` from another command, two assignments, the call
before the read, an extra line, a missing `set` line; each key escape above
on the step, on the job, on the workflow and on the verifier steps; the gate
given a `needs` on a job that skips on `schedule`; `if: false`, an event-only
`if`, a `shell:`, a `continue-on-error`, a `working-directory` and a dropped
env key on the pin and decision steps; `PR_DRAFT` forced to `true`,
`PR_BASE_REF` rebound to `${{ github.sha }}`, `EVENT_NAME` hard-coded to
`pull_request`, `GH_TOKEN` rebound to another token and a verifier's
`GATE_SHA` rebound to its own run; the decision script rewritten to publish
`run_full=false` always and stripped of the selector's self-test; the assert
step moved before the
checkout; a `GITHUB_PATH` step inserted before it; the pin step removed; the
pin and assert steps swapped; a checkout without `fetch-depth: 0`; a `GH_HOST`
on the job and on the workflow; a shard denominator missing or stale in its
matrix carrier, restated while the shard list grows, and stale in a worker's
display name; a
verifier that reassigns `GATE_SHA`, passes the wrong `--expect`, passes none,
or keeps `--expect` while the matrix grows; an aggregate `if` loosened or
dropped; the gate's `run_full` and `rtl` outputs each rebound to a literal
`false`, `run_full` rebound to the scope answer, `target_sha` rebound to the
run's own SHA, each of the three dropped, the whole map dropped and a surplus
output added; a worker gated on an output nobody publishes, on `if: false`, on
a value the decision never takes, made `continue-on-error`, given a
`defaults.run.shell`, or reading the gate's output without needing the gate; a
new job that depends on the gate and gates on nothing; in `rtl-fast.yml`, the
`changes` selector's `rtl` output rebound to a literal and dropped, and its two
consumers gated on a misspelt output and on `if: false`; the `changes` job and
scope step each given `if: false`, the job made `continue-on-error`, the scope
env rebound, the scope script made to export `rtl=false` and stripped of its
self-test, checkout/scope swapped, checkout made shallow, and a workflow
`defaults.run.shell` inserted; dotted/bracket, all-bracket and mixed
`needs...outputs` references to missing dependencies or outputs, plus a
dynamic bracket reference; the fast verdict step given `if: false`, a
`shell` and a `continue-on-error`, its lint result binding rebound to the
literal `success`, and its `case` widened to accept `failure`;
`bdd-conformance` dropped from the aggregate's `needs` and a new fast job
left outside them; `bdd-conformance` itself given `if: false`, a
`continue-on-error` and a `defaults.run.shell`; a `.result` read from a job
outside `needs`, in the dotted and in the bracket spelling; `verilator-lint`
renamed to the public name `rtl-fast`; a job-level `env` on the fast
selector; each of `docs-check`, `wire-accountability`, `docs-check-no-git`
and `elaborate` given a job-level `if: false`, a `continue-on-error` and a
`needs`, the two the builder contract never touches given a
`defaults.run.shell` too, a second job carrying each of the four names,
each documentation carrier renamed, each of the four carriers renamed
away while a `run: true` job takes its name, a fifth workflow file carrying
`docs-check` by name and `elaborate` by job id and naming a job by an
expression -- in the parsed world and, for the directory scan itself, as a
real file beside copies of the five, with an unparseable one refused as
cannot-run -- the gate's contract step removed, given `if: false`, given a
`continue-on-error`, made to swallow its exit status and moved behind the
decision, a job-level `BASH_ENV` on `docs-check`, `wire-accountability`,
`elaborate` and `full-ci-gate`, a benign job-level name, a workflow-level
`BASH_ENV` on docs.yml and rtl.yml, a benign workflow-level name on
rtl-fast.yml, a step-level `BASH_ENV` on the docs ci_events step, the
elaborate builder call and the wire-accountability gate step, a `container`
with its own `BASH_ENV` on `docs-check`, `full-ci-gate` and `elaborate`,
`services`, an `Env:` spelling, a benign job key, a workflow-level
`defaults`, a step `shell` and a benign step key, an inserted step writing
`$GITHUB_ENV` or `$GITHUB_PATH` in a documentation job and in an RTL
worker, a write added to an existing step, a recorded writer renamed, a
local and a third-party `uses:`, a recorded writer's script given a hostile
line and the tsn-gen export rewritten, an added step under a recorded name,
a recorded writer duplicated, a checkout given `ref` and `repository`, a
`strategy` and an `outputs` on a documentation job, a `working-directory`
on the docs ci_events step and on the other behave-job step, the behave
step pointed at a decoy tree, a non-mapping `env` at
the workflow and step level, a fifth workflow file on disk under both
suffixes as a literal pair, a decoy whose `name` is an
expression evaluating to a required name in each of the four files, a
matrix job whose `name` renders one (its own file's and another file's), and
the enumeration's edges - a matrix value that is itself an expression, an
unmatched `${{`, `include`, a `fromJSON` matrix, a missing key, an empty
list - and a literal decoy carrying a required name another file owns, in
each of the four files; each of the five non-RTL gate steps (`docs-check`'s
ci_events and imported-gPTP steps, `wire-accountability`'s gate step,
`docs-check-no-git`'s single step, `elaborate`'s scope step)
given an `if: false`, a
`continue-on-error`, a `shell`, a `working-directory` and a `|| true`, and
each removed; the elaborate scope script made to publish a literal
`rtl=false`, stripped of its `ci_scope.py --selftest`, running the
self-test after the answer is read, and its three env bindings rebound; each
of the four carriers' bodies replaced by a `run: true` stub behind a
renamed-away id and by a duplicate mapping's last-wins parse, plus an
appended duplicate `wire-accountability:` and `elaborate:` mapping as a
real file on disk; a `BASH_ENV`-writing, a `$GITHUB_PATH`-prepending, a
third-party-`uses:` and a benign step inserted into the four carriers, a
recognised step removed, swapped and renamed, a non-gate carrier step
given `if: false`, a gated `elaborate` step's `if` loosened, and a cache
and an upload `with` rewritten; the same nine levers on EVERY job the two
RTL files declare (#406), derived from that job's own steps -- a
`BASH_ENV`-writing, a `$GITHUB_PATH`-prepending, a third-party-`uses:` and
a benign step inserted, a recorded step removed, swapped and renamed, a
gated step's `if` dropped (a job recording no gated step given `if: false`
on its first step instead), and a recorded `with` rewritten (a job
recording none given one) -- plus a step appended after the recorded last
step, a step given a `shell`, a recorded env binding rebound (a job binding
none given one), a recorded action swapped to a third-party action under
its recorded name, and each recorded `id`, `continue-on-error` and
`working-directory` changed, every one refused naming the job and the
position; the coverage rule's own arms, a benign job appended to `rtl.yml`
and to `rtl-fast.yml`, a step-pinned job respelt in its file and a
step-pinned job made to render the verdict's required name, refused as
recorded by no step list, as recorded but absent, and as a second carrier
of a required name; and, planted as a stage rather than as edits to the
tree, a recorded list dropped, truncated, narrowed by one recorded key, a
list recorded for a job no file declares and a job appended with its list
recorded, the first four refused by name and the last accepted; the em-dash
gate step's `EVENT_NAME`
hard-coded, its `PR_BASE_REF` rebound to the frozen `base.sha`, its
`PUSH_BEFORE_SHA` dropped, its env given a `BASH_ENV`, the step given
`if: false` and removed, its body replaced by `true`, judging from HEAD,
judging from the frozen recorded base, swallowing its exit status, its push
base rewritten, its base-branch fetch, its null-base refusal and its
by-SHA fetch removed, and its body moved under another recorded
name; the same body edits on the HDL size ratchet, which is also refused
when it runs without a base, when its self-test may skip an arm, with
`PR_BASE_REF` rebound and with `if: false`; every recognized non-RTL carrier body (#407) replaced by `true`,
given an appended command, and made `continue-on-error`;
every normalized line separately given `|| true`, including non-last calls;
multi-command bodies stripped of their last command and distinct lines swapped;
an existing proof/check flag removed wherever present;
each missing canonical script record refused by name;
a script and its canonical record updated together, accepted;
every recognized seven-job RTL body and the sibling SHA-pin body (#439)
given the same per-line swallowing controls, then each line deleted and replaced;
the SHA-pin mismatch assertion removed and its `exit 1` replaced by `true`;
each new content record missing, empty, blank, malformed, or stale;
each matching script/record maintenance edit accepted by the sequence comparison;
the imported gPTP gate removed, replaced by
`true`, stripped of either command, given `|| true` on either command, and
moved under another recorded step name; a whitespace-only
reformatting of every carrier body and the specialized canonical scripts
that must still pass; and the
decision itself for every event class.

## One authoritative SHA

GitHub pins `GITHUB_SHA` once per run, for every event: the pushed commit, the
merge commit of a pull request, the tip of `dev` for a schedule, the tip of
the chosen ref for a dispatch. Every `actions/checkout` step that does not
override `ref` checks out that commit, so every job of an exhaustive run
validates one tree. The workflow makes that explicit and machine-checked
(#174, decision 2):

- the `full-ci-gate` job prints `event=... ref=... sha=...`, refuses a
  checkout whose `HEAD` is not `GITHUB_SHA`, and exports the SHA as its
  `target_sha` output;
- every Verilator and Yosys worker refuses to start unless its checkout, its
  `GITHUB_SHA` and the gate's `target_sha` are one value, then writes that
  value into a `TARGET_SHA` file beside its evidence, inside the artifact it
  uploads. The file is neither a `*.log` nor a `*.result`, so neither tally
  reads it;
- both aggregates run `scripts/ci_events.py --require-target-sha` over the
  downloaded shards before they tally anything, passing `--expect` the
  worker count (`--expect 31` for Verilator, `--expect 4` for Yosys)
  and exactly three sources, `--sha gate="$GATE_SHA"`
  (the gate's `target_sha` through the step env), `--sha run="$GITHUB_SHA"`
  and `--sha checkout="$(git rev-parse HEAD)"`, and print the SHA in their
  verdict. The verifier refuses any other source set, a dropped source or an
  unknown label included, and any shard-directory count but `--expect`, so
  an aggregate cannot quietly stop proving that the gate, the run and its
  checkout agree, or tally three shards as four.

The shard count is defined by each worker's `strategy.matrix.shard` list and
carried into the jobs by the singleton `matrix.total` dimension. The worker
passes `--shard ${{ matrix.shard }}/${{ matrix.total }}` and names itself the
same way. `--check` requires that singleton to equal the shard-list length and
derives the aggregate's `--expect` from the list. It refuses a missing or stale
total and any literal or `strategy.job-total` denominator in a script or job
name. These rules hold the template. In the generated `rtl.yml` the Verilator list has thirty entries under a
total of thirty-one, because worker 3 is `verilator-netlist-shard`. With a matrix of seven and a stale total of six, the check fails before
shard 6/7's suites or tops can be omitted while the artifact counts agree.

The aggregates refuse, and the check fails rather than skips:

- `full-ci-gate` fails, is cancelled, or does not publish an explicit
  `run_full` result (only a successful `run_full=false` decision may skip an
  aggregate);
- a shard directory without a `TARGET_SHA` record, including the empty
  placeholder the aggregate creates when the download produced nothing;
- a record that is not a 40-digit hexadecimal commit id;
- a record naming any tree but this run's;
- a gate `target_sha`, aggregate `GITHUB_SHA` and aggregate checkout that are
  not one value, or a source set that is not exactly those three;
- fewer or more shard directories than the worker matrix produces.

`scripts/ci_events.py --check` holds the workflow files to this contract and
to the trigger contract above: no `actions/checkout` step in `rtl.yml`
overrides `ref`, every job that uploads an artifact records the SHA first,
every job that downloads artifacts verifies it, the gate carries the
default-branch assertion in its fail-closed shape, the trigger lists, the
`cancel-in-progress` rule and the public aggregate names `rtl-fast`,
`verilator-suites`, `yosys-portability`, and `elaborate` are what this page
says, and the cron time string on this page matches the YAML. Its
`--selftest` removes or alters each item on in-memory copies and requires
the check to catch every one, and fails if the checker is stubbed to find
nothing. `--check` runs in the hosted docs job and, since PR #293, in the
gate job of the exhaustive workflow (item 4 below); `--selftest` runs in the
docs job only, so the vacuity control has one hosted runner.

## Elaboration

[The elaboration workflow](../../.github/workflows/elaborate.yml) runs on every
pull-request update, on every push to `dev` and `main`, and on manual dispatch.
Its two gate workers install the pinned LiteX stack. The builder gate
observes what elaboration hands `Instance("milan_datapath")` (#154): every
argv-to-parameter chain used to be proven by source-text greps against
`sw/litex/milan_soc.py`, and a flag severed on its way to the parameter it
names read green at two independent hops.

It uses the same change classification as the fast workflow. A docs-only
change skips the gate workers' product checks and the protected `elaborate`
aggregate still completes. A relevant change installs the pinned LiteX of
[`sw/litex/litex_pins.txt`](../../sw/litex/litex_pins.txt), places the
VexiiRiscv source at the revision LiteX itself pins, applies the patch series
in [`sw/litex/patches/`](../../sw/litex/patches) with its `apply.sh`, and runs
`sw/builder/test_builder.py --require-elaboration --require-rv32`: gates 23f,
23g and 23h and their mutation arms. Upstream LiteX elaborates no
configuration in this tree (#185), so the series is a required install step
and gate 23h proves the installed trees are upstream plus exactly that series.

Each gate worker installs, fetches and patches that toolchain in an
interpreter of its own (#748). `actions/setup-python` resolves Python from the
runner's tool cache, and `act` mounts one tool-cache volume into every job
container of a replay, while each job keeps its own `HOME`, `RUNNER_TEMP` and
workspace. So the step after it creates a venv at `$RUNNER_TEMP/litex-venv`
from that interpreter and puts it first on `PATH`. The pip install, the
VexiiRiscv checkout, the cached CPU metadata, the patch series and the Scala
generation all write into the site-packages of the interpreter `python3`
names, so they now write only into the job's venv, and the tool cache is only
read. On the shared site-packages, two legs started together contend for one
VexiiRiscv clone and its git lock, and one leg reverses the patches the other
has just applied. `scripts/ci_events.py` pins the step, its script and its
place before the install, and its mutation arms remove it, move it after the
install and drop its `PATH` entry.

[`scripts/ci_toolcache_isolation.py`](../../scripts/ci_toolcache_isolation.py)
is the control, run natively with no container. It copies a CPython
installation into a planted tool cache and runs every elaboration leg's setup
steps, read from the workflow at a revision, side by side: its
`elaborate-gates-N` jobs, five since the LiteX simulations run in legs of their
own (#737). Each leg has its own home, temporary directory, workspace and
environment files, and every step of all legs starts together. It passes only
when every step of every leg passes, each
leg's LiteX interpreter and VexiiRiscv checkout are under that leg's
`RUNNER_TEMP`, gate 23h and its negative control each ran and passed in each
leg, and every path of the tool cache is byte for byte what was planted. The
patch checks are read from the driver's `--receipt`, not its exit code: the
driver records a check that finds no interpreter importing `migen`, `litex`
and `litex_boards` as NOT RUN and still exits 0, and the control refuses that
by the check's name. `--shared` drops the job-private step from every leg, as
a revision before it does; that run must fail. `--gate-legs` then runs each
leg's elaboration gate step, all started together, before the final
comparison, so the Scala generation is inside it too; it needs the five
source dependencies of the legs' fetch step initialised in the checkout
(`third_party/verilog-axis`, `protocol-processor`, `gptp-processor`,
`third_party/lwSRP` and `third_party/tsn-c-stack`), an installed RV32 SDK
(`--rv32-sdk`) and `sv2v` and `sbt` on `--tool-dir` or the system `PATH`. The
report records a hash of the planted and of the final tool-cache manifest.
`--work` may be relative or absolute; every path argument is made absolute
before anything is derived from it. The control needs network access for the
pins and the VexiiRiscv clone, and PyYAML in the interpreter that runs it:

```sh
python3 scripts/ci_toolcache_isolation.py --python <CPython prefix> --work <empty directory>
python3 scripts/ci_toolcache_isolation.py --python <CPython prefix> --work <empty directory> --shared
python3 scripts/ci_toolcache_isolation.py --python <CPython prefix> --work <empty directory> --gate-legs --rv32-sdk <SDK directory> --tool-dir <sv2v directory>
```

That command runs in two measured legs (#737). Worker 0 runs leg 0,
`test_baremetal_profile_contract` alone. Worker 1 runs leg 1, all other
gates in inventory order.
[`scripts/ci_builder_legs.py`](../../scripts/ci_builder_legs.py) reads the
inventory from the driver's `--list`, passes each leg's names to `--gates`
and binds the driver's `--receipt` to the head and tree. With no `--gates`,
the driver still runs every gate in one process.
The documentation workflow divides its builder command,
`python3 sw/builder/test_builder.py --require-rv32`, into the same two legs:
`docs-gates-1` runs leg 0 and `docs-gates-2` runs leg 1 beside the contract
self-tests. The step's `pip install` line stays ahead of the leg runner.

A leg holding no elaboration gate would pass `--require-elaboration`
vacuously, so the requirements a divided command carries are judged on the
union, never per leg. The template command, not any receipt, names them:
`elaborate` carries both and `docs` carries `--require-rv32` alone. Each
aggregate refuses unless every gate ran exactly once, in its measured leg,
and passed, and every leg carried exactly its command's requirements. Under
`--require-elaboration`, each gate that consults the LiteX interpreter must
have run in a leg carrying it. The bare-metal profile gate and the host
profile gate (`test_host_profile_feeds_the_generators`, #983) must each have
run in a leg carrying `--require-rv32`. Only under `--require-elaboration` is the
driver's own elaboration verdict then applied to the union NOT RUN ledger, so
a docs run without LiteX keeps its recorded skips, as its unsharded run does.
The leg runner names those gates itself, rather than reading them from the
inventory. A gate deleted from the inventory, lost with its leg, or run
without its flag is therefore refused by name.
`ci_gate_workflows_selftest.py` plants each of those losses for both
commands. It also checks the named gates against the driver source. It
requires that exactly the workers running a builder leg upload
`builder-leg-*.json`. For both templates it plants a divided step that runs
the driver in a preparation line, and one whose last line is not the driver;
the generator must refuse each.

Independently, workers 2, 3 and 4 each install Verilator and run one measured
leg of `scripts/run_litex_sims.sh`, the one aggregate that owns the standalone
LiteX simulations in `sw/litex/` (#297): its inventory is pinned in the runner
and reconciled against the directory in both directions in every leg, so a
deleted test cannot vanish silently and an unlisted new one is a red run, and
its `--selftest` executes first in each leg - it plants a failing simulation, a
masked verdict, a missing member, an unlisted extra, a member-declared skip and
a narrowed selection in a sandbox and requires the verdict each time.

Run whole after builder leg 1 on worker 1, the eight simulations took 18 to 25
minutes hosted and held that job within a minute of its 45-minute limit
(#737), so the generator refuses a LiteX leg on a builder worker.
[`scripts/ci_litex_legs.py`](../../scripts/ci_litex_legs.py) reads
the inventory from the runner's `--list` and assigns each member, the longest
first, to the least-loaded of those of the three legs that it may join
(`GENERATORS`, below, keeps two members out of some). It passes each
leg's names to the runner's `--only`, which runs exactly those and still
reconciles the whole inventory. A member's measured time is its own verdict
row in a LiteX leg on a worker of its own; until it has one, a local estimate,
named beside its figure, stands in. The legs are derived from
`SECONDS`, each member's largest time over runs 41583428850, 41678609075
(attempts 1 and 3) and 41705989293 (attempts 1 and 2) where they hold it, and each must fit at
`LARGEST`, which a later, larger hosted time raises. Until the control CPU
simulations joined (#1230), `SECONDS` held run 41583428850's own times; cut by
those, one leg would hold 909 seconds at `LARGEST`, 17 under its budget. Inside the old aggregate, after a builder leg in the same job, members
cost otherwise (`test_ctrl_memory` 113 seconds there, 280 alone). A member
with no time, a time for a member the inventory lost, a time that is not
whole, below zero or above its `LARGEST`, and a
leg above `LEG_BUDGET`, 926 seconds, at `LARGEST` are refused, so a new
simulation cannot join a leg without a figure. `LEG_BUDGET`
keeps a cold LiteX worker, by the projection in
[Protected merge bar](#protected-merge-bar), 600 seconds inside its own
45-minute limit, runner queueing excluded. The leg receipt
binds the runner's per-member verdict rows (`verdicts.tsv`) and its exit to
the head and tree. The `elaborate` aggregate refuses unless every simulation
ran exactly once, in its measured leg, and passed: a simulation dropped from
its leg, run in a second leg, failed, skipped or timed out, a lost leg and a
red runner exit are each refused, naming the simulation or the leg, and
`ci_gate_workflows_selftest.py` plants each of them. The legs hold 895
seconds (`test_soc_timing_cuts`, `test_ctrl_arm_window`, `test_ctrl_crossing`,
`test_cpu_memory_port_cdc`, `test_nvm_split_target` and four short ones), 894
(`test_gptp_tx_timestamp`, `test_ctrl_ledger`, `test_zynq_image_rx`,
`test_ctrl_fetch_port` and two short ones) and 897 (`test_retained_cdc_storage`,
`test_ctrl_memory`, `test_ctrl_chi_window`, `test_ctrl_region_decode` and four
short ones).
`test_ctrl_ledger` (#1171) holds 278 seconds, its largest verdict row over the
eight hosted runs of 29 December 2026 from 52512094384 to 52568493977.

`test_ctrl_chi_window`, `test_ctrl_region_decode` and `test_nvm_split_target`
(#1230) run three simulations of the split CPU that no job started before, the
last of them its self-test only. Each is a few lines over
[`ctrl_sim_member.py`](../../sw/litex/ctrl_sim_member.py), which runs the
simulation's own `run.py` and requires its verdict line beside its exit status.
They enter at 106, 103 and 32 seconds until their first hosted verdict
rows: their local times, 75, 73 and 22 seconds on two CPUs in a Python
environment made as the worker makes it, times #998's 1.41.

`test_ctrl_arm_window` runs a fourth simulation the same way: the control host
interface window on an ARM's bus. It generates no CPU and builds no firmware.
It enters at 121 seconds: its local time, 86 seconds on two CPUs without a
compiler cache, times the same factor.

`test_zynq_image_rx` (#1421) runs the datapath of the Zynq-7020 image with and
without the receive filter. It, `test_milan_arm_image`
and `test_milan_jtag_image` enter at 65, 14 and 9 seconds: their local times,
46, 10 and 5.9 seconds on two CPUs, times the same factor.

`test_ctrl_fetch_port` (#1409) runs a fifth one: the instruction cache's own
read port on the program memory. It enters at 60 seconds: its local time, 42
seconds on two CPUs, times the same factor.

Five members generate a CPU, and no setup step compiles the generator
([`ci_scala_deps.py`](../../scripts/ci_scala_deps.py)). The first of them in a
leg compiles it for the others there: locally `test_ctrl_region_decode` took
363 seconds to its netlist when it compiled, and 73 in all after another
member had. The figures of `test_ctrl_ledger` and `test_ctrl_memory` hold the
compile. Those of `test_ctrl_chi_window`, `test_ctrl_region_decode` and
`test_ctrl_fetch_port` leave it out, so the cut puts each of these three only into a leg that holds one of the
others (`GENERATORS`), and refuses when none does. The inventory lists the
other first, so the compile falls into the verdict row whose figure holds it.

The LiteX workers carry none of the three caches the builder workers share: the
sv2v archive, the pinned pip downloads and the generated CPU metadata. They
neither restore nor save them (#737). Every worker, LiteX and builder alike,
carries the sbt archive cache described under
[Scala dependencies](#scala-dependencies) (#1055). `actions/cache@v4`
saves on every miss, so a job that never generates the CPU metadata saves an
empty entry under its key. In run 41583428850, worker 2 saved the metadata key
first as an empty 202-byte entry and worker 3 restored it. Builder worker 0
did the same: its leg elaborates nothing, and it saved the key empty (200 or
201 bytes) in runs 41470524727, 41476923392 and 41678609075 and restored an
empty entry in the others, so the cache never held metadata. One job now
carries the metadata cache and the step that fills its directory: the builder
worker whose leg holds the gates that elaborate the SoC through the
interpreter, which `scripts/ci_builder_legs.py` names for
`--require-elaboration`. Those gates generate the metadata, and a local cold
run of `test_every_recipe_elaborates` alone writes it. The only other jobs that
generate it are the LiteX workers, for `test_ctrl_memory`, `test_ctrl_ledger`,
`test_ctrl_chi_window`, `test_ctrl_region_decode` and `test_ctrl_fetch_port`, which keep their own cold
so that one job alone saves the key.
[`scripts/ci_gate_workflows.py`](../../scripts/ci_gate_workflows.py) removes
the four steps from workers 2 to 4, and the metadata cache and its fill step
from builder worker 0, after the install caches are added. Each builder and
each LiteX worker must first carry each of them exactly once, so a renamed or
a lost step is refused. `ci_gate_workflows_selftest.py` plants a builder
without its metadata cache, a LiteX worker repeating it, the generating
builder without its fill step, a LiteX worker repeating that step, and
elaboration gates split across builder legs. The LiteX workers keep the
Verilator cache, which only they populate, and the local act runner's trusted
action set is unchanged. Every LiteX run pays the cost: it downloads those
inputs, and `test_ctrl_memory` generates its CPU metadata cold, in 280, 224,
284, 240 and 277 seconds in the runs with the legs apart. Its 100 to 113 seconds inside the
old aggregate were not a cache restore: the key held nothing in any cited run,
and builder leg 1 had generated the metadata earlier in the same job. The
projections in [Protected merge bar](#protected-merge-bar) already carry the
cold figure.

Each leg reuses the interpreter its worker just installed and patched; locally the same command runs against any
interpreter that imports `migen` + `litex` and otherwise declares its skips
(exit 90), see [TESTING.md section 2](TESTING.md#2-litex-integration-checks---swlitextest_py).

Five members need the Verilator. `test_gptp_tx_timestamp` (#360) drives
one stimulus through the CONVERTED MAC transmit chain and through the migen
objects it was converted from, and requires the two pad traces to agree; the
converted half is a Verilator build and the source half needs the pinned
LiteX stack, so the comparison needs both tools in one job and this is the
workflow that provisions the complete stack for these gates. Its cache key, build recipe and
version proof are the ones `rtl.yml` uses, so the two workflows restore one
artifact and `scripts/ci_events.py --check` refuses a `VERILATOR_VERSION`
that has drifted in any of the three files that name it. On a host without
Verilator the member declares a skip (`RESULT: SKIP`, counted skipped, never
failed) and the aggregate reports INCOMPLETE rather than a green that would
claim a comparison nobody ran.
`test_ctrl_chi_window` and `test_ctrl_region_decode` (#1230),
`test_ctrl_fetch_port`, `test_ctrl_arm_window` and `test_zynq_image_rx` build their models with it, and fail without it.

The RV32 SDK this job installs serves five members. `test_ctrl_chi_window`,
`test_ctrl_region_decode` and `test_ctrl_fetch_port` build their probes with it, and fail without it.
`test_ctrl_memory` (#640 M8a) links a probe through the split placement's
link script with it, found by `sw/firmware/gtest/fw_rv32.py` at the path the
SDK step installs; without a compiler that member declares a skip too.
Its SoC arm runs the end-station builder, so it needs the PyYAML this job
installs, and exports the split 1x1 SoC through the LiteX the pins install and
the patch series patches. It needs no firmware data package: as
`sw/builder/test_shipping_clock_constraints.py` does, its child refuses every
`pythondata_software_*` import and writes LiteX's headers without the firmware
make inputs, which name picolibc and compiler-rt. So the arm grades the same in
this job and on a host that has those packages. The split CPU is its own
VexiiRiscv argument set, so a cold metadata cache pays one more Scala run for it.

`test_ctrl_ledger` (#1171) links every image the memory ledger names with that
SDK and plans each against its entry; without a compiler or the LiteX stack it
fails. It does need the firmware data packages: it builds the C library and the
compiler helpers of its links from them. So each LiteX worker, and no builder
worker, installs
[`sw/litex/platform_image_pins.txt`](../../sw/litex/platform_image_pins.txt)
in a step of its own, and the job's submodule step also initializes
`third_party/lwSRP` and `third_party/tsn-c-stack`, whose sources it links.
The same file pins the tapcfg data, whose directory LiteX's simulation export
reads for `test_ctrl_chi_window`, `test_ctrl_region_decode` (#1230) and `test_ctrl_fetch_port`; without
it that export stops.

`actions/checkout` does not populate submodules. Both this job and the hosted
`docs-check` job run the full builder, whose source gates consume
`protocol-processor`, `gptp-processor`, and the five shipping primitives under
`third_party/verilog-axis`. Each job therefore initializes exactly those three
trees, and this job the two above, in one step before its builder call; the elaboration setup step carries
the same live RTL-scope `if` as the call. `scripts/ci_events.py --check` pins
checkout-before-setup-before-call order, the event-pinned checkout shape and
action version, the exact setup and builder commands, their execution controls,
and the complete dependency set. Its mutation suite independently removes every
tree, redirects or disables checkout, moves setup on either side of that order,
and disables or replaces the setup and builder calls. A local run with an
already initialized worktree is not evidence that a fresh hosted checkout has
the sources. The same contract pins one exact sv2v v0.0.12 install per
builder job — release artefact checksum included: the script verifies the
zip against the SHA-256 recorded in the workflow text before installing
(#287) — before the call and under the elaboration job's live RTL-scope
`if`: `dp_srcs.py` refuses to resolve a top without a front end, so a runner
without sv2v turns the builder gate red rather than green, and the mutation
suite drops the install, drifts its version, moves it after the call, and
disables its condition.

Both builder jobs provision the selected RV32 SDK (#504).
The selection is Bootlin `riscv32-ilp32d--glibc--stable-2025.08-1`, GCC 14.3.0.
The [installer](../../scripts/ci_rv32_sdk.py) pins its official URL and SHA256:
`d42680e926542595c4c87629d33f5f90aac1e9a964c8955089e0514caa01b78f`.
Verification precedes extraction and execution of `relocate-sdk.sh`.
The destination is `$HOME/br-milan-rv32/host`, the existing selector location.
Prepending `PATH` alone cannot override that absolute selector.
This SDK supplies verification tools, not product build settings.
Its default ISA, `rv32imafd` with ILP32D, is the census ISA.
The shipping hart is RV32I, so the census sees stores the product lacks.
FP stores and RV32A AMO and SC instructions are ordinary census output here.
The resolver classifies every store instruction in the census assembly.
It fails closed on unknown classes; a called function's stores are outside it.
See [the store classes](../integration/BAREMETAL_FIRMWARE.md#editing-contract-for-this-firmware).
The bare-metal scope gate masks exact SDK identity literals.
Masks apply only within the installer and its fixture.
Wrong-file, appended-term, and product-document controls remain refusals.

Both caches bind the complete digest, runner OS, and architecture.
They also bind installer revision `1` and installer source bytes.
Neither cache accepts prefix fallbacks.
Every hit verifies provenance and files before running cached tools.
The receipt binds provenance, destination, files, modes, and symlinks.
Missing, malformed, stale, and corrupt receipts fail closed.
Existing directories without receipts are refused, never overwritten.
Logs identify the compiler realpath, version, target, and relocated sysroot.
GitHub cache scoping supplies trust; receipts detect cache drift.
Receipts are not independent signatures over hostile cache contents.

The installer self-test drives the hosted path, which passes no `--archive`.
It serves unpinned, truncated, empty and near-pin archives as the download.
Each is refused before tar reads it or any script runs.
The self-test pins the provenance field set and installer digest itself.
It also retargets an installed symlink and plants an escaping compiler.
Each of those refusals fails if its guard is removed.

Both builder calls pass `--require-rv32`.
A missing compiler therefore fails, rather than weakening hosted coverage.
An alternate compiler cannot satisfy the required selector adoption.
Elaboration provisioning retains its existing RTL scope guard.
`docs-check` additionally runs the explicitly weaker compiler-absent control.
It executes gate 1b with every cross candidate hidden.
Host compilers answer version and target probes only.
Firmware compilation through a host compiler is refused.
The text refusals #408 and #409 retired are absent there, as on every machine.
Their replacing instruments decline, and their mutations report `NOT RUN`.
The existing AEM generator self-test remains scheduled unchanged.
`ci_events.py` pins new steps, cache inputs, order, and guards.
Its mutation controls remove adoption and provenance requirements independently.

Reproduce focused controls without changing the workstation compiler:

```sh
python3 scripts/ci_rv32_sdk_selftest.py
python3 sw/builder/test_firmware_compiler.py --selftest
sdk_trial=$(mktemp -d)
python3 scripts/ci_rv32_sdk.py --destination "$sdk_trial/host"
python3 scripts/ci_rv32_sdk.py --destination "$sdk_trial/host"
python3 sw/builder/test_firmware_compiler.py \
  --sdk-destination "$sdk_trial/host" --audit "$sdk_trial/compiler.jsonl"
python3 sw/builder/test_firmware_compiler.py \
  --absent --audit "$sdk_trial/absent.jsonl"
```

The local SDK run logs its exact `argv[0]` substitution.
It preserves every remaining compiler argument and subprocess option.
That measurement proves local compatibility, not hosted selector adoption.
The hosted builder uses its ordinary selector without substitution.
The full builder, native banks, and trusted act remain required.
Exact-head hosted acceptance remains separate from local installer evidence.
For offline reproduction, add `--archive <verified-download.tar.xz>` when installing.
The installer still checks the pinned digest.
An absent run with `--require-rv32` must fail explicitly.

`Capture measurement census and clock gate` runs in `docs-check` (#559).
It follows `NVM record-space gate`, before `Saved-state writer gate`.
Its command is `python3 scripts/check_nvm_capture.py`.
It regenerates each measured shape's closed-record census.
It checks receipt clocks, source hashes, rows, and maxima.
Embedded controls reject input drift and omitted OFF timing.
No target compiler, simulator, or LiteX installation is required.
`CARRIER_STEP_LISTS` pins its name, position, keys, and canonical script.
The job's recorded step count includes this gate.
Removal, reordering, renaming, and conditional execution are refused.
Script replacement, appended commands, and swallowed failures are refused.
`continue-on-error` and missing script records are refused too.

The `docs-check` job ends with three shape gates, in this order:
`Sweep/build shape gate` (`scripts/check_sweep_shape.py --self-test`),
`Deploy shape gate` (`scripts/check_deploy_shape.py --self-test`, wired by
#466) and `Entity shape gate` (`scripts/check_entity_shape.py --self-test`).
The deploy shape gate holds `sw/litex/deploy.sh` to the shape `sweep.sh`
builds (#453): the launch line `deploy.sh build --dry-run` prints must be the
`OPTS` of `configs/generated/sweep_opts_ax7101.sh` token for token and the
emission of `configs/endstation_ax7101_1x1_tdm8.yaml` flag for flag. The dry
run only prints, so the gate needs no LiteX, but loading the config reads the
gPTP engine generator, so it needs the `gptp-processor` checkout above and
fails, never passes, without it. `--self-test` grades the tracked `deploy.sh`
first and then proves its planted drifts are rejected. `CARRIER_STEP_LISTS`
records all three steps by name, position, and canonical script.
Removing, reordering, or rewriting one is refused by name (#407).
Script refusals also identify the first differing line.
Legitimate command edits require matching record updates, as item 11 describes.

The self-test of the entity shape gate writes its planted defects into a copy of
the tracked files, never into the checkout, where a gate beside it would read
them (#1282).

`AEM store generator self-test` runs just before those three gates.
It calls `python3 avdecc/gen_aem_store.py --self-test` (#464).
The AUDIO_MAP bounds, directory and Base-format checks must each refuse.
Each AUDIO_MAP vector must be refused by its own bound.
The vectors mutate the self-test's own two-map fixture.
The deployed model stays the positive control.
No step ran this self-test before, so it rotted unseen.
It reads first-party files only and needs no submodule.
`CARRIER_STEP_LISTS` pins this step the same way (#407).

Three caches have separate keys and no prefix restore fallback. The sbt key
binds the sbt version and archive and the download recipe. The pip download
cache binds its pin file and installation recipe and runs only under the RTL
scope. Its pins are full-SHA git revisions. The generated CPU metadata key hashes
the configs, `milan_soc.py`, `build.sh`, `sweep.sh`, the pins and the patch
series, because LiteX names those files from the CPU arguments alone and
skips the generator whenever the file exists, so a stale entry would
elaborate metadata built by the previous toolchain while reporting green.

The `elaborate` check fails when no interpreter can import LiteX, when the
interpreter's VexiiRiscv rejects the `--l2-*` arguments the series adds, and
when any gate fails. A recipe recorded as unrunnable (#184's Arty leg) skips
only when it fails with exactly the recorded diagnostic, and the verdict names
every arm that did not run rather than claiming every arm ran.

## Pull-request state

Open implementation PRs as drafts while work is changing. The fast workflow
runs on each commit, while the hosted exhaustive jobs remain skipped.

Before marking a PR ready:

1. run the applicable focused tests;
2. run the complete local gates required by
   [CONTRIBUTING.md](../../CONTRIBUTING.md);
3. post exact commands and results on the PR;
4. ensure the current commit is the one intended for review.

Marking the PR ready starts the hosted exhaustive jobs on that exact head.
Right after marking it ready, and before review starts, take the signed local
CI run at that ready head, then post its head, run-record SHA-256, result,
skipped jobs and event on the PR (see
[Act-first local replication](#act-first-local-replication)). A run taken while
the PR was a draft is feedback only and never counts. A
later commit to a ready PR cancels obsolete work and starts a new full run.
Convert the PR back to draft before resuming exploratory implementation. Do not
claim hosted long-gate success for a commit other than the current PR head. A
draft that needs the exhaustive gates once is dispatched by hand (see
[Nightly and manual dispatch](#nightly-and-manual-dispatch)) rather than
flipped ready and back.

A docs-only ready PR remains cheap: the long workflow starts, classifies the
diff, and skips its RTL workers with explicit skipped results. The two stable
aggregate contexts are still emitted, so the ruleset never waits for a check
name that the pull request cannot produce. A skipped job leaves no log, so
the gate's decision step prints the reason in its own, in the words of the
rule the classifier applied: `docs-only: every changed path is a top-level
*.md, under LICENSES/, or a *.md, *.drawio, *.svg or *.png under docs/ that
no skipped gate reads unless docs-check reads it too`.

## Act-first local replication

Local CI is mandatory. No PR is reviewed or merged without a successful signed
local CI run at its current head:

- The run is the default below, taken right after the PR is marked ready and
  before review starts. It replays all four workflows and every job and matrix
  leg that the PR's event selects. The runner reads the live draft state. A
  draft replays `synchronize` with `draft=true`, so the RTL exhaustive selector
  chooses no workers, and a draft run is feedback only. A run taken before the
  PR was marked ready never counts, even when nothing was pushed since.
- The runner writes `ci-manifest.json` and its execution trace
  `act-execution.jsonl` into the evidence directory it prints. The maintainers'
  wrapper captures the runner's console output as the run's log, `act.log`. A
  contributor who runs the command alone has that output on the console only.
  The maintainers' signing tool then writes a run record, `manifest.json`. The
  record names the repository, the PR number, the full head and its tree, and
  the base branch and tip that the run validated. It holds the runner's exit
  code, every job's result, any refusal, and the SHA-256 of `act.log`, of
  `ci-manifest.json` and of `act-execution.jsonl`. Its `result` is `success`
  only when the runner exited 0 without a refusal, outside a dry run, wrote
  `ci-manifest.json`, reported at least one job with every job `success` or
  `skipped`, and left no blocking problem in its receipts; otherwise it is
  `failure`. The tool signs the record with `ssh-keygen -Y sign` in the
  namespace `milan-local-ci`, into `manifest.json.sig`. The signature covers
  `manifest.json`, not `ci-manifest.json`. That file is bound by its digest in
  the record, and its own `complete` field can read `false` on a green run.
- The PR records the head, the SHA-256 of `manifest.json`, the record's
  `result`, every job the record lists as `skipped`, and the event the run's
  log shows.
- A new push needs a new signed run.
- Until the public key and a verifier are committed (see
  [CI execution signatures](CI_SIGNATURE.md)), the maintainers verify the
  signature and give a reviewer the record and its signature on request.
  Verifying the signature and the evidence digests does not check the head or
  the verdict, so the reviewer also checks the following:
  - the SHA-256 of the record equals the one on the PR;
  - its repository, PR number and head equal this PR and its live full head;
  - its `result` is `success`;
  - every skipped job is one the PR's event does not select. There are two
    kinds. One is `Physical gPTP (nightly and manual)`, which only a schedule
    or a manual dispatch runs. The other applies to a documentation-only
    change, which `scripts/ci_scope.py` reports as `rtl=false`: the `rtl-fast`
    and `rtl-full` jobs conditional on it, both required aggregates included.
    Any other skipped job leaves the bar unmet. On an RTL change, skipped
    `rtl-full` workers mean the run was taken at a draft.
- Neither the record nor its signature shows whether the run replayed a draft
  or the ready PR: the record holds no draft flag and no event action. On a
  documentation-only head, a draft run and a ready run select the same jobs
  and leave the same record, so these checks cannot tell them apart. Nor can
  the PR's current state, because a PR can be marked ready after a draft run
  without a new push. Only the run's log shows it. For a ready run the runner
  prints `act-ci: PR #<number> ready_for_review exact head <sha>` and a line
  ending in `draft=false`; for a draft it prints `synchronize` and
  `draft=true`. The record binds that log by its SHA-256, so the maintainers,
  who hold the log, check its digest against the record and those two lines,
  and the PR states the event they show. A reviewer who has only the record
  and its signature cannot make this check.
- A failed or incomplete run may be reported on the PR, but it does not clear
  the bar. A rerun replays the same head against the base tip live at that
  moment, because the runner refuses any other base.
- Review never waits for hosted GitHub Actions runs. The signed local run is
  the evidence review uses, and a hosted run never replaces it. The
  [protected merge bar](#protected-merge-bar) still requires its hosted
  contexts to pass.

After a PR head is pushed, start the repository-owned runner immediately. The
runner accepts only pull requests whose base is `dev` or `dev-soft-core`; a PR
on any other base is refused. The runner's validation base is the live remote
tip of the PR's own base, resolved once at invocation: that is the commit the
trusted worktree must be at, and the commit the fetch must return. Only that base ref
(`refs/heads/<base>`) is fetched; a trusted worktree at any other commit,
including the tip of the other allowed base, is refused.
GitHub's recorded PR base oid (`baseRefOid`) is frozen when the PR is opened
and does not track the branch, so the runner prints both SHAs and the recorded
one never refuses a run; re-targeting a PR's base to refresh it (the old
`gh pr edit --base` flip) is no longer needed.
The generated event retains the recorded oid as metadata, plus the base ref and the PR's own head.
Hosted scope compares the synthetic merge against its live-base first parent.
Replay scope uses the fetched, verified `refs/remotes/origin/<base-ref>`.
It requires a unique merge base with the PR head.
It composes both tips and compares live against that tree.
This matches hosted scope through base-side renames and identical edits.
Merge conflicts fail scope before any documentation-only output.

The recorded oid never participates in either scope calculation.
The replay self-test checks the production payload through all three selectors.
It covers stale-base documentation, RTL, pointers, empty deltas, REV and REV+E.
It also checks base-side renames and identical edits on dev.
Fixture Git uses isolated configuration, identity, dates and home directories.
Controls reject inherited signing settings and writes through `GIT_DIR`.
The validation base still anchors every trust and fetch check.
Because the trusted worktree must sit at a moving branch
tip, fast-forward it before invoking; a push to that base between the resolve
and the fetch refuses the run, and the fix is to fast-forward and re-run. The
runner is host-side
security code: from the candidate worktree, execute only the copy in a
separate, clean worktree at the validation base:

```sh
python3 -I /absolute/path/to/trusted-base/scripts/act_ci.py --pr <number> --cpu-ranges "$BOOKED_CPU_RANGES"
```

Never invoke `scripts/act_ci.py` from the candidate worktree as the host-side
orchestrator. The candidate copy does run its offline `--selftest` inside the
disposable `docs` CI job; that contained check grants it no host or Docker
authority and is not the trusted invocation described here. Python isolated
mode prevents the candidate directory and ambient `PYTHONPATH` from supplying
imports to the host-side runner. The runner verifies that its own worktree and
bytes are clean at the validation base before it reads candidate content. A PR
that introduces the runner cannot bootstrap trust in its own code: an independent
reviewer must first audit the exact file, install that file outside the
candidate worktree with no writable mode bits, record its SHA-256, then use
`--trusted-install-sha256` together with explicit `--repo` and `--worktree`
arguments. That bootstrap is an independently granted trust decision, not an
executor shortcut. Later PRs, including changes to this runner, are validated
by the already-trusted base copy.

The independent bootstrap records both the source commit and file digest, then
uses a non-writable copy; `<candidate>` and `<audited-install>` are absolute
paths chosen by that reviewer:

```sh
install -m 0555 <candidate>/scripts/act_ci.py <audited-install>/act_ci.py
sha256sum <audited-install>/act_ci.py
python3 -I <audited-install>/act_ci.py --selftest \
  --worktree <candidate>
python3 -I <audited-install>/act_ci.py --pr <number> --cpu-ranges "$BOOKED_CPU_RANGES" \
  --repo kebag-logic/milan-fpga --worktree <candidate> \
  --trusted-install-sha256 <recorded-64-hex-digest>
```

The audited install may be flat as shown. The offline self-test binds its byte
check to that installed file. It requires no copied repository directory
shape. Scope fixtures are inline; no sibling import is required.
The ordinary self-test runs the complete isolated single-file self-test.
The isolated child skips only that launcher, preventing recursion.
A sibling import planted outside the scope-event graph must fail.
The docs workflow also runs the documented flat installation directly.
Its contract pins the empty temporary directory, mode and invocation.

The self-test books the synthetic CPU ranges `0-15` to `48-63`, and the range
parser refuses a range that ends at or past `os.cpu_count()`. So every arm
that reaches the parser patches the count it needs; an arm that did not
passed on a large workstation and failed on the four-CPU hosted runner. A
committed control removes that dependence on the host:

```sh
python3 -I scripts/act_ci_small_host_selftest.py
```

It installs the runner read-only and runs its self-test in an isolated child
whose `os.cpu_count()` reports 4 (`--cpus` chooses 1 to 63), then runs the
same self-test on a copy whose `main` no longer contains its PR run in the
cleanup-signal handlers. The first must pass. The second must fail its
main-entry probe after reaching the repository lookup, not by refusing its CPU
booking. The isolated child skips only the flat-install launcher, whose fresh
interpreter the forced count cannot reach. Every other arm runs under it. The
control needs the gate's own prerequisites, including PyYAML and an installed
`sudo`, as on the hosted runner. The hosted gate itself runs on four CPUs, so this control is a local
command and is not a separate CI step.

The reviewer's audit of those exact installed bytes is the trust anchor. The
runner's check of `--trusted-install-sha256` is self-attestation and detects
drift after that audit; it cannot establish that substituted runner code is
trustworthy by itself.

The `--selftest --worktree <candidate>` command above is the offline construction
and negative-control gate; the explicit worktree tells an installed runner
which shipping workflows to audit. That worktree remains untrusted: the reader
opens every path component without following symlinks, opens the final entry
nonblocking, requires a regular file and checks its size before a bounded read.
The negative controls cover symlinks, FIFOs, devices, and oversized files, so
the host-side bootstrap cannot be redirected into an unbounded candidate read.
The default PR run executes `docs`,
`elaborate`, `rtl-fast`, and `rtl-full` in that order.
Use repeatable `--workflow <name>` options for a focused reproduction, and use
`--dry-run` to perform the trust, fetch, metadata, and byte checks, print the
planned action clones without performing them, and print the generated command
before consuming containers. The runner requires `gh`, Git,
PyYAML, Docker, and exactly `act` 0.2.89. A newer act is refused until its Docker
mount and cache behavior is audited and the repository pin is deliberately
updated. On a host where the current user cannot open the Docker socket, add
`--sudo`; this is non-interactive. Both the host-side Docker CLI and `act` pass
through the same explicit `env -i` assignments and private empty `HOME`, keeping
them on the same daemon (the default local one unless `--slot` selects another)
without inheriting root's Docker
`currentContext`, `DOCKER_CONFIG`, `DOCKER_CONTEXT`, `DOCKER_HOST`, credential
helpers, or other ambient environment. The offline self-test plants a fake
ambient current context and proves the two sudo prefixes remain identical apart
from their executable. An invoking environment that sets `DOCKER_HOST`,
`DOCKER_CONTEXT` or `DOCKER_CONFIG` is refused rather than silently dropped,
because only `--slot` selects a daemon (see
[Parallel replay slots](#parallel-replay-slots)).

An audited change to the runner's cache, interruption, or Docker cleanup
boundary must also run the live fault-injection gate. It first writes a marker
through the effective runner tool cache and proves a second fresh run cannot see
it. It then plants two act-shaped volumes the runner did not create, one
outside the sleeping job's workflow lease and one inside it, requires the
inside one to refuse acquisition while both survive, and removes the inside
one itself before it can start the sleeping job. It then starts a
harmless sleeping job, inspects the real cache mount and the two job volumes `act`
created for it, waits for the owned container, freezes the `act` process
group, delivers `SIGINT` to the runner, and requires the container, network,
tool-cache volume, both job volumes, and run directory to be absent afterward
while the planted outside volume survives. The gate then reconciles both
planted volumes on every exit, checks the outside one's survival before that
reconciliation on the success path, and reports a planted volume it cannot
remove on stderr and fails. With `--sudo`, the probe also requires a root
`act` child distinct from the sudo leader, sends `SIGSTOP` through privileged
`kill`, proves every process-group member is stopped, and proves the complete
group is absent before Docker teardown. Cancellation is serialized with that
STOP transition, and the monitor must signal completion and be joined before
Docker teardown can begin. The interrupted job also runs under the CPU-range
monitor described below. That monitor must have moved the job's container to a
range of its own, as `docker container inspect` shows it, and it is contained
and joined before Docker teardown as well. A separate delayed-mutation probe
times out a CLI
whose privileged child would create a labelled volume two seconds later, then
proves the whole CLI group is absent and the mutation never occurs:

```sh
python3 -I <audited-install>/act_ci.py --interrupt-selftest --cpu-ranges "$BOOKED_CPU_RANGES" \
  --act-bin <absolute-act-0.2.89> [--sudo]
```

The credential boundary has its own live negative control, the boundary
self-test. It plants, in the invoking process's environment and a throwaway
operator home, every secret the boundary must withhold: a GitHub token, a
credential helper and an SSH command that only record being invoked, a
credential store, a netrc line, `gh` and Docker auth files, an SSH agent
socket, and an authenticated proxy on the loopback interface that records who
presents credentials to it, beside a host loopback service. It then runs one
probe job through the real boundary and the runner's own git at a credential
challenge on GitHub (a repository that does not exist, so the server asks for
credentials) and at an SSH URL, and requires the job to report the token, the Docker
socket, the host loopback, an agent socket, proxy variables and credential
files all absent (the job reports names and states, never values), the two
clones to fail for the boundary's own reasons, and every recorder to stay
silent. The same probe job then runs with the boundary removed (the operator
environment passed through, the token sourced from it, act's default socket
mount and host network) and plain git runs under the planted environment; now
the job must report the token, the socket and the loopback visible, the proxy
must have recorded an authenticated `CONNECT`, the credential helper must have
been consulted and the SSH command must have run with the agent socket. A
probe that cannot see a removed boundary proves nothing about the real one, so
the second half is required for a pass. Host caches are covered by the
interruption probe's cross-run marker and by the per-run action and cache
directories above. The offline self-test pins the plants, the probe workflow's
admissibility under the trusted sandbox, the transcript grading and both
command shapes.

```sh
python3 -I <audited-install>/act_ci.py --boundary-selftest --cpu-ranges "$BOOKED_CPU_RANGES" \
  --act-bin <absolute-act-0.2.89> [--sudo]
```

The command reads the open PR from GitHub and refuses before validation when
the base is neither `dev` nor `dev-soft-core`, the head is cross-repository,
the candidate worktree is
dirty or at a different SHA, or selected workflow bytes disagree with the
remote commit even when index flags hide the edit. Replacement refs are
refused. The selected-file byte verifier uses the same no-follow, nonblocking,
regular-file-only bounded reader as the workflow sandbox. A credential-free
HTTPS fetch into a new temporary Git repository
materializes the exact same-repository PR head and the validation base (only
the PR's own base branch) without
using the candidate's object database, index, configuration, hooks, filters,
or worktree; a base tip that moves between the invocation-time resolve and
that fetch refuses the run, naming both base SHAs. The PR number, state, draft
bit, base ref, head ref/SHA, repository, cross-repository bit, and URL are
queried again immediately before and after every workflow; any change
invalidates the whole run. A recorded base oid that moves is reported and does
not refuse: the runner prints the old and new values and retains the result,
because the validation base was resolved at invocation, those unrelated bytes
were not executed, and the exact PR head did not change.

This local replica validates the exact head tree, not GitHub's synthetic merge
commit. Hosted `pull_request` contexts validate `refs/pull/<number>/merge`, so
they remain the authority for current merge compatibility while the local run
provides earlier evidence about the candidate's own bytes. A later move of the
PR's base can therefore require new hosted merge-context checks without
discarding an otherwise complete local head-tree run.

Before any candidate-directed network operation, the runner parses the exact
committed `.gitmodules` blob and requires the trusted name/path/URL pairs with
no duplicate or extra configuration. It also requires the matching six
gitlink paths. Git disables every transport by default and enables only HTTPS;
the inactive SSH-only `external` entry must match the trusted manifest but is
never fetched. Only then, and only after selected workflows pass their static
sandbox scan, does the temporary checkout initialize the five allowlisted
public pinned dependencies (`third_party/verilog-axis`, `protocol-processor`,
`gptp-processor`, `third_party/lwSRP`, and `third_party/tsn-c-stack`). This
gives act's checkout copier the submodule-path parity that a hosted checkout exposes; each workflow's own submodule update
remains the authoritative, idempotent check of those pins.

The runner then populates the per-run action cache itself, serially, before
`act` may launch any job (#337). It reads every step-level `uses:` of the
selected workflows through the same bounded reader, re-checks each against the
audited action set (this is the step that puts candidate-named repositories on
the network, so the check is not inherited from the sandbox scan), and performs
each distinct clone `act` would otherwise perform lazily: a credential-free
HTTPS clone of `https://github.com/<owner>/<repo>` under the candidate fetch's
no-prompt, no-helper, HTTPS-only Git environment, then a detached checkout of
the ref (tag, origin branch, or SHA, in that order) in the directory `act`
derives from the `uses:` string (`actions-cache@v4` for `actions/cache@v4`).
Each action is reported with its resolved SHA; a failure refuses the run before
a container exists; `--dry-run` prints the plan and clones nothing. Every `act`
invocation then carries `--action-offline-mode`, so sibling jobs read the
populated directory and never fetch. Each job still checks out the pinned ref
in place, a forced checkout and hard reset of the populated clone, which leaves
the action's files as they are. Without this, `act` clones and checks out an
action from whichever sibling job reaches it first while the others copy the
same directory into their containers; a copy taken mid-checkout sees the
default branch's file set or a torn bundle, which is how `rtl-fast` lost
`yosys-elaboration` to an `lstat` of `jest.config.ts` under `actions-cache@v4`
and to an `__dirname` error from a truncated `dist/restore/index.js`. The
offline self-test pins the collector, the directory naming, the clone
environment, the resolve order, the refusal on a failed clone, the offline
flag, and that the population precedes the Docker boundary and the first `act`
launch; the all-workflow ready run is the live negative control, reproducing
either symptom without the population and the flag and neither with them.

Every host-side command routed through the runner's capture boundary, including
Git metadata, fetch, checkout, and submodule commands, runs in a distinct
tracked process group with a 30-minute upper bound. An interrupt or timeout
cannot release the caller until that complete group is terminated, reaped, and
proved absent. Offline controls deliver process-directed `SIGTERM` and `SIGHUP`
to a captured child tree, and both signals to a production-shaped Git fetch with
a remote-helper grandchild. Each requires the conventional interrupted status
and proves the helper group absent within a bounded post-exit window. The
helpers do not clean up their own children, so a cleanup implementation that
only signals the group leader cannot satisfy the controls. When the
host exposes the facility, the test harness temporarily becomes a child
subreaper. It, rather than act's bare PID 1, reaps already-exited probe
descendants; the runner must still terminate the executable group, and the
probe allows its complete 25-second escalation. A separate
production-entry control invokes the normal PR command path, interrupts its early
repository lookup, and therefore fails if signal containment is narrowed to
workflow execution again.

Probe clones give descendants a grace period to drain after their leader
exits. Only live process-group members count as survivors: a member whose
`/proc/<pid>/stat` state is `Z` has already exited and cannot continue the
probe. The act job container's PID 1 is act's own `tail` process, which reaps
no orphans, while the hosted VM's PID 1 reaps them. An unreaped zombie must
therefore not prevent draining in the local replica. The runner checks host
group membership before reading state, skipping foreign processes even when
their state is inaccessible. An unreadable member refuses the probe. Before
accepting a drained group, it sends `SIGSTOP` and requires two matching
inventories of confirmed group members and their states, repeating the stop
before the second scan. Confirmed members remain inventoried if their state
read races their disappearance; the second scan catches newly forked members.
Confirmed foreign PIDs never affect the comparison, even when they appear or
vanish between scans. Unanswerable membership queries refuse inspection;
already-vanished PIDs are skipped. A changing member inventory uses another
grace tick. Live members resume with `SIGCONT` after
inspection, including on an inspection failure. Any live member that outlives
the unchanged grace still causes refusal and `SIGKILL` of the group.

The synthetic pull-request event names the exact base and head. A draft uses
`synchronize`, retaining `draft=true`; a ready PR uses `ready_for_review`, so
the real exhaustive selector launches all workers. `act` copies the immutable
temporary checkout rather than fetching through `actions/checkout`. It starts
from an empty invocation directory with private `HOME`/XDG roots, a minimal
allowlisted environment, and explicit empty env, secret, variable, and input
files. `GITHUB_TOKEN` is explicitly empty, so neither the active `gh` credential
nor an SSH agent, proxy credential, runtime token, or other host secret reaches
candidate code.

Candidate jobs must name the literal runner label `ubuntu-24.04`, the image
every workflow pins. The act command maps it to the runner image with one
`--platform` entry, and every other label, such as `ubuntu-latest`,
`ubuntu-22.04` or `ubuntu-26.04`, is refused by name before `act` starts.
`ubuntu-latest` is refused because hosted `ubuntu-latest` moved to the
`ubuntu-26.04` image, where the pinned CPython 3.12 wheels do not install
(#784): a job on it would run hosted on an image the replay does not model.
A label that has neither a `--platform` entry nor an entry in
act's built-in table, such as `ubuntu-24.04`, is no error to `act`: it skips
that job as an unsupported platform and can still exit 0, and a built-in label
such as `ubuntu-latest` would run on act's default `node:16` image instead, so
the self-test requires an entry for every accepted label. Reusable workflows and
job/service containers are refused because they can carry container options or
host-volume requests that the trusted scanner cannot safely delegate. Steps may
use only the repository's exact audited non-Docker action set
(`actions/checkout@v4`, `actions/cache@v4`, `actions/setup-python@v5`,
`actions/upload-artifact@v4`, and `actions/download-artifact@v4`). Direct
`docker://` actions, local actions (including `runs.using: docker`), and any
unaudited remote action are refused before `act` starts; otherwise act can build
or reuse a daemon-global action image outside the labelled run boundary. Offline
negative controls cover all three forms, neutral names, and an unapproved
version inside the otherwise trusted `actions/*` namespace. The act command
also disables the container Docker socket, uses an unpredictable
runner-created bridge network instead of the host network, applies the same
unpredictable ownership token as a container label, never bind-mounts the
operator's worktree, and supplies no privileged flag. Candidate workflow code
consequently runs only in the disposable job boundary.

Every local job gets an exclusively booked CPU range.
The manager supplies these through `--cpu-ranges`.
For example, `0-15,16-31,32-47,48-63` books four ranges.
This example is not a host allocation table.
The manager prevents overlap with other host work.
A range's width is the job geometry's per-job CPU width, `--job-cpus` (#873).
At the default width, sixteen, a range holds sixteen CPUs aligned to sixteen,
or the twelve-CPU fallback aligned to twelve.
At `--job-cpus 8` or `--job-cpus 6` every range holds exactly that many CPUs,
aligned to that width, with no fallback.
`JOB_CPU_WIDTHS` in `scripts/act_ci.py` is the one named setting for both.
Missing, overlapping, unaligned and unavailable ranges are refused at every width.
So is a range of a width the chosen geometry does not name.
Without `--job-cpus`, six- and eight-CPU ranges stay refused, as the owner's
16-CPU rule with its twelve-CPU fallback set them on #737.
#873 adds them as an explicit operator choice, not as the default.
Daemon slot numbers never determine CPU numbers.

The dispatcher reserves a free range before executing a job.
Docker creates that job container directly on its reserved range.
No staging range or later CPU update exists.
A job waits until an admission token becomes available.
Its range stays reserved until the job's cleanup finishes.
Failed cleanup cancels admission before any range can be reused.
The run records each job's range in its scheduler events.
A read-only daemon monitor independently checks container placement.
Sharing, unbooked placement and later movement fail the replay.
Monitor failure also prevents a successful replay verdict.
`cpu-placements.json` retains reservations, inspection problems and peak concurrency.
`slot-memory.json` retains an isolated slot's memory accounting and whether
an OOM invalidated it.
CPU observations remain outside the canonical manifest comparison.

Every generated job reads its own CPU count with `nproc`.
Tool builds use that count for `make -j`; Verilator uses `VERILATOR_JOBS`.
Existing `-j 0` recipes use Verilator 5.050's process-affinity default.
They therefore see the container's booked CPU count.
Campaign pools use the smaller of that count and four.
CPU allocation alone therefore cannot expand those pools beyond four.
The publication census is bounded by memory instead (#744). The generator
gives each job whose steps name `CI_CENSUS_JOBS`, today only
`publication-census`, a `Set memory-derived census workers` step after the
CPU budget step. It takes the job's memory M as the smaller of `MemTotal`
and every numeric `memory.max` from the job's own cgroup up to the root
the job can see, so an act job container reads its own limit and a
hosted runner without a cgroup limit reads its RAM. It then sets
`CI_CENSUS_JOBS` to `min(nproc, floor(2 * M / (3 * 2027560960)))`, and to
one when that is zero. The constant is `CENSUS_WORKER_BYTES` in
`scripts/ci_runtime_workflows.py`, the measured sv2v peak given below; the
other third of M is headroom for the driver, the Yosys that follows each
sv2v, and the page cache. Only an absent `memory.max` means that cgroup
sets no limit. One that is present but cannot be read, at the job's cgroup
or at any ancestor, fails the step before `CI_CENSUS_JOBS` is written, and
so does a cgroup directory on the walk that cannot be searched. A
non-numeric limit, a missing `MemTotal` or zero CPUs also fail the step.
`scripts/ci_gate_workflows_selftest.py` executes the emitted shell over
planted meminfo and cgroup files: two workers in an eight-GiB container, one
in a four-GiB one, four on a four-CPU hosted runner, two under a lower ancestor
limit, two at two CPUs, one below one worker's memory, and sixteen with no
memory controller. It refuses a mode-000 limit at the leaf and at an
ancestor, a mode-000 ancestor cgroup, a limit that is a directory, and each
non-numeric or missing input, and each refusal must print its own reason as
the step's last error line. Root reads through mode 000, so as root the
three mode-000 cases print a loud skip; the directory cases still run.
Simulation pools use the same bound; case drivers retain their two-run cap.
Outer suite make invocations remain serial to preserve shared build ownership.
The compiler inside the selected build receives the CPU budget.
The capture campaign divides that budget among its active build workers.
Controls execute the generated shell at one, four, twelve and sixteen CPUs.
They refuse zero CPUs and prove nested build budgets do not exceed the range.

One scheduler serves every selected, byte-identical workflow file.
The job geometry's job count, `--jobs`, bounds admissions across workflows and
nested matrices: four by default, at most `MAX_CONCURRENT_JOBS=8`.
The pinned dispatcher is `0.2.89+milan-ci12`.
Vanilla dispatchers lack this combined admission and placement contract.
Each job waits only for its declared dependencies and a free range.
An unrelated job in an earlier plan stage cannot hold it back.
The dependency control keeps an independent job running until a ready
dependent job starts, so a stage barrier fails the control.
The build recipe verifies upstream source and compiler digests.
It runs original upstream controls and repeated race-enabled controls.
Controls prove nonoverlap, stable placement and failed-cleanup refusal.
Missing, insufficient and too-small ranges are independently refused.
The first failed job stops further admissions and cancels siblings.
Successful controls require every scheduled job to complete.
Hosted matrices retain `fail-fast: true`, including fork PRs.

Parallel jobs that use one remote action share its directory.
Before each step, a job checks the action out there, even in offline mode, and then copies the directory into its container.
Upstream removes the action's `.gitignore` before the copy, and the next checkout writes it back: it removes the file, then creates it.
A job failed when another one removed the file between those two steps, or during its copy.
Each checkout also writes `.git/index` again, so a copy that read the index meanwhile failed with a tar error.
`ci/act/gitignore-race.patch` ends both.
The copy leaves out the ignore rules instead of removing the file, so nothing changes the action's files.
Copies share act's checkout lock as readers: several run at once, and none runs during a checkout.
In the control, eight jobs check out and copy one action at once, 25 times over, through act's own checkout, directory walk and tar writer.
A second control requires that a step leaves the action's files untouched.

No CI job builds act or runs these controls.
So a change under `ci/act/` needs a new build by hand, the new pin, and the recipe's receipt in its pull request.

The recipe builds act with `CGO_ENABLED=0`, so the static executable does not depend on the host's C toolchain.
Its receipt records the Go toolchain version, and two clean builds are byte-identical.
`REQUIRED_ACT_SHA256` in `scripts/act_ci.py` pins that executable's SHA-256, and is the only place the digest is written.
The runner reads the act executable once, before it first invokes it, and refuses bytes with any other digest.
The version text alone proves nothing, because any build can print it.
The runner prints the build's name and that digest, so the run's log says which act it ran.
The runner writes the verified bytes to `act-bin/act` in the run directory: a fresh 0700 directory it owns, and a 0500 file.
The version probe and every act invocation of the run start only that copy, by absolute path.
So replacing the operator's executable during a run cannot change which bytes run.
The copy is removed with the run directory when the run ends.
The trusted base's copy of the constant is the anchor, as for the rest of the runner.

A matrix leg is admitted like any other job, but act runs at most `max-parallel` legs of one matrix at once.
A job that names none runs four (`ACT_DEFAULT_MAX_PARALLEL`).
`verilator-shards` names six, so its thirty legs can fill every range of a six-job geometry.
The thirty-first worker, `verilator-netlist-shard`, is a job of its own and outside that cap.
At act's default of four, a full replay at six jobs of eight CPUs can leave two ranges idle while legs wait.
The cap is six rather than the leg count because a leg waiting for a range is admitted before the jobs that become ready after it.
Thirty waiting legs would hold `rtl-fast`'s jobs back until most legs had started.
Each leg keeps its range and the geometry's memory cap.
In a measured full replay at five GiB per job, the largest leg's anonymous memory was 3,395 MiB, and the six largest together 17.2 GiB.
On GitHub the same literal limits the matrix to six hosted runners at once, beside the netlist worker's one, so a hosted full run is slower.
Uncapped, GitHub runs 15 to 19 legs at once and the matrix takes 29 to 54 minutes; the same legs six at a time, in matrix order, take 70 to 85.
The cap spends that hosted time to shorten the local replay.

The job count, the per-job CPU width and the per-job memory cap form one
job geometry (`JobGeometry`, #873), chosen with `--jobs`, `--job-cpus` and
`--job-memory` (in GiB).
Each container's memory cap is also its swap cap, so it has no additional swap.
A geometry exists only when it fits by construction.
Any other is refused before any collaborator runs, never shrunk into a smaller replay:

- jobs times the memory cap, plus `SLOT_SERVICE_MEMORY_GIB=4` for the slot's
  daemon and services, must fit the slot's `SLOT_MEMORY_MAX=36G`;
- jobs times the CPU width must fit `REPLAY_CPU_LIMIT=64`, the CPUs one replay
  booked before #873 (four jobs of sixteen);
- the job count is 1 to 8, the width 16, 8 or 6, and the memory cap 1 to 8 GiB.

| Geometry | Memory: jobs x cap + 4 (of 36 GiB) | CPUs (of 64) | Result |
|---|---:|---:|---|
| 4 x 16 CPUs at 8 GiB, the default | 36 | 64 | accepted |
| 8 x 6 CPUs at 4 GiB | 36 | 48 | accepted |
| 8 x 8 CPUs at 4 GiB | 36 | 64 | accepted |
| 8 x 6 CPUs at 8 GiB | 68 | 48 | refused: memory |
| 8 x 16 CPUs at 4 GiB | 36 | 128 | refused: CPU |

So eight jobs hold at most four GiB each.
For example, `--jobs 8 --job-cpus 6 --job-memory 4` with
`--cpu-ranges 0-5,6-11,12-17,18-23,24-29,30-35,36-41,42-47` books eight
six-CPU ranges.
A six-CPU range aligned to six can straddle a sixteen-CPU boundary, as
`12-17` does; an eight-CPU range aligned to eight never does.
The host now has 61 GB, shared with other work.
This policy leaves headroom without reserving all remaining host memory.
Measured peaks and their limits appear under resource bounds below.

The measured basis for #873 is PR #835's full replay at the default geometry.
It took 149 minutes for 71 jobs and 574 job-minutes.
The slot kept 7.7 CPUs busy on average, of the 64 it booked.
A container used 2.0 busy CPUs on average, 7.3 at most.
A container's memory peaked at 3.4 GiB median, 7.8 GiB at most, under the eight-GiB cap.
The last 11 full replays took 137 to 150 minutes.
Simulations are single-threaded, so the four-job queue limits the run, not CPU.

The chosen default stays the geometry before #873: four jobs of sixteen CPUs
at eight GiB.
An unchanged command line therefore runs, and is refused, exactly as before.
Eight jobs fit only at four GiB, below the capture campaign's measured
5.632 GiB peak and #835's 7.8 GiB maximum.
A peak counts reclaimable page cache, so a job above four GiB is not
necessarily killed at four GiB.
But an OOM anywhere in the slot refuses the replay (below).
A calibration replay decides whether the default changes (#873 item 4).
It runs one full replay at eight jobs of six CPUs on a head that also has a
four-by-sixteen receipt.
It compares per-job durations and suite timeouts, and reports wall time and peak memory.
Until that replay is recorded here, the default does not change.

The placement monitor retains the audited signal-safe cleanup boundary.
Cleanup signals remain blocked while its reader is being joined.
The execution boundary opens its signal window during execution.
Every exit contains the event process and closes its pipe.
The reader must end before Docker boundary teardown starts.
A delayed inspection exercises that ordering in the offline controls.
Signals retain conventional status and cannot replace an earlier failure.
The existing containment, failed-reap and interrupted-join controls remain required.
Dry runs print manager-booked ranges for every daemon slot.

Every run and SHA gets fresh action/workspace, Actions-cache, artifact, event,
configuration, and input directories. `act` 0.2.89 also hard-codes the global
Docker volume name `act-toolcache`; the runner turns that otherwise persistent
slot into an exclusive ephemeral boundary. It refuses if that volume already
exists, creates it empty with the run's unpredictable ownership label, verifies
the label before every workflow, and removes it with an absence check after the
last owned container. The refusal names the
`org.kebag-logic.milan-act-ci.owner` label. Before removing an unlabelled legacy
cache, the operator must serialize every act runner and prove no container uses
it; absence of a label does not prove inactivity. A labelled cache must not be
removed until no runner, container, or network with its owner token remains.
The runner never deletes a
volume it does not own, by label or by the job-volume lease described below.
Concurrent runner invocations on one daemon fail closed because only one can
own the upstream global name; invocations in different replay slots each own
the name on their own daemon. If a Docker create call times out or is
interrupted after the daemon accepted it, the runner inspects the exact global
volume name and unpredictable network name, removes only resources carrying its
token, and verifies their absence before propagating the setup failure. The
offline self-test injects post-accept failures, ownership races, surviving
resources, rollback failures, and a daemon mutation that appears only after an
initial absence check. Each Docker CLI runs in a tracked process group; timeout
or interruption terminates and reaps that complete group (privileged from the
first signal under `--sudo`) before reconciliation begins. Rollback then
requires a continuous half-second absence window, removing a late owned
volume/network if the daemon completes an already-submitted request. The live
interruption self-test writes a
marker through
`RUNNER_TOOL_CACHE` in one run, creates a fresh second boundary, proves the
marker is absent there, inspects the effective container mount, and finally
proves interrupt cleanup removes the volume too.

`act` 0.2.89 also names each job's workspace and environment volumes
`act-<workflow>-<job>-<sha256>` and `...-env` from the workflow and job names,
never from a run token, and removes them only inside its own graceful teardown.
Forced process-group containment bypasses that path, and container removal
with `--volumes` drops only anonymous volumes, so an interrupted job used to
leave both named volumes behind. The runner therefore leases those names by
workflow: every selected workflow must declare a `name:` that sanitizes to a
prefix act keeps intact (at most 63 characters of letters, digits, and single
hyphens; act trims the part before the hash to 63 characters), no selected
name may be a hyphen-prefix of another, the boundary records the act prefix
derived from each name, every act command requires that lease, and the runner
refuses before any Docker mutation and again immediately before each act
spawn, in the PR run and in the live gate's three spawns, when any volume
inside the scope already exists or the volume inventory itself fails, naming
the volume and never removing it, because act would otherwise reuse it as the
candidate's workspace or environment. After the process group is proven absent
and owned-container removal has run, cleanup removes each volume inside the
scope without force, requires a stable absence window, and reports any
survivor, any volume another container still holds, and any failed inventory;
after each workflow the runner reconciles before it refuses, so drift observed
on a leftover container is named. A volume outside the scope is never touched:
an act-shaped volume from another workflow survives unless that workflow's
name hyphen-extends a selected name, an anonymous volume leaves with its
container, and a volume an owned container mounted outside the scope is
preserved and reported as lease drift, because only the lease proves this run
created a name: a rival can create a name between a gate's inventory and act's
own create, and act adopts it. The serialization the tool-cache name already
demands of one daemon also covers a rival running the same workflow name
concurrently on that daemon. The offline self-test pins the name derivation to a volume name
a live `act` 0.2.89 produced and pins that no shipping workflow name is a
hyphen-prefix of another.

A freshly created empty tool-cache volume also exposes a Docker daemon race
(#315). Sibling jobs in one workflow start their containers concurrently, and
every container create against an empty volume triggers the daemon's image
copy-up: an emptiness check followed by an unsynchronized directory copy of
the runner image's multi-gigabyte `/opt/hostedtoolcache`. Two creates that
pass the emptiness check together collide inside that copy, and the losing
sibling job dies during container setup with `failed to mkdir
.../act-toolcache/_data/Python: file exists`; a create arriving a moment
later instead sees the winner's first copied entries, skips its own copy, and
runs that job against a partially populated cache. The runner therefore seeds
the cache deterministically: after creating the labelled empty volume and
before `act` may launch any job, one owned seed container with no network
performs the only empty-volume mount, proves through its exit status that the
cache is populated, and is removed with the same owned-only, stable-absence
verification as every other runner resource. Every sibling job container then
mounts a complete non-empty cache and the daemon copy-up can never run
concurrently. Seeding adds that one copy-up (tens of seconds on a warm host)
to boundary creation, including under `--dry-run`, and the seed's own
thirty-minute pull-and-copy budget is bounded separately from ordinary Docker
CLI timeouts. The
offline self-test pins this mechanism as the regression control for the race:
building an act command from an unseeded boundary is refused, the seed must
run exactly once between volume and network creation carrying the ownership
label, the runner image, the exact cache mount, and no network, and a seed
that cannot prove a populated cache refuses the whole boundary and reconciles
both the seed container and the volume. Neutering the seeding call fails
those controls, so the race cannot silently return.

The artifact and cache servers bind only to the gateway address of the
runner-created bridge, so they are reachable by that run's job containers but
not advertised on the host's routable interface. Each workflow also receives a
freshly allocated nonzero artifact-listener port; act treats zero as random only
for its cache server. The offline self-test checks both bind arguments; actual
artifact transport is covered by the mandatory ready-state full run, whose
evidence must show both four-artifact aggregates downloading through that bridge
gateway. The interruption probe tests cleanup and tool-cache separation, not
artifact transfer. `rtl.yml` deliberately orders those aggregates:
`yosys-portability` directly needs `verilator-suites`. This leaves their
verdicts independent because the later job uses `always()` and still checks its
own workers, while serializing their first use of `actions/download-artifact`
under act v0.2.89. Without that edge, act can race initialization through its
shared action cache and one aggregate can observe no artifacts even after all
workers uploaded them. `scripts/ci_events.py --check` pins the edge and its
self-test removes it as a negative control.

Cleanup is restricted to the exact generated directory, the
labeled tool-cache volume, the act job volumes inside the leased workflow
scope, and the network whose ID, name, gateway, and
ownership label the runner recorded at creation. Mutable leases are registered before the
run directory, cache volume, or network can be accepted; post-create inspection
failures and the function-return handoff therefore still reconcile the exact
resource before propagating failure. Act process creation likewise blocks the
parent handler from unwinding until the returned process handle is stored, so
an interrupt cannot strand a process group between spawn and assignment. It
does not block the signal mask: caught parent dispositions reset on `exec`, and
a real-child negative control proves act inherits all three signals unblocked
and terminates on `SIGTERM`.
After every workflow and on every exceptional exit, the runner inventories
Docker, selects only containers carrying that token, attached to that network,
or sharing an owned container's network namespace, then stops and forcibly
removes them. It verifies that no owned container remains, then independently
attempts and verifies removal of the network, the tool-cache volume, and the
leased job volumes so a failure inspecting one cannot suppress teardown of the
others. After a workflow exits, a leftover owned container or job volume is
removed and refuses the run. Only then does
sudo ownership recovery and recursive run-directory removal begin. Any
unverifiable absence changes an otherwise green run to exit 2. `SIGINT`,
`SIGTERM`, and `SIGHUP` all unwind through this cleanup and retain their
conventional `128 + signal` exit status after cleanup (`130` for `SIGINT`). The
top-level Python handler only records the first signal and raises the cleanup
request; it does not change a signal mask or disposition during delivery, so a
deferred-signal race cannot escape the handler. Repeats of all three become
harmless until every nested cleanup and absence check completes; a first signal
that arrives after cleanup has already begun is blocked and delivered only after
that cleanup scope exits. The offline self-test injects failures into the mask
and disposition APIs while delivering a real `SIGINT`, and requires the handler
to avoid both APIs, return 130, and print its attributable post-cleanup
diagnostic. A synchronized process-directed `SIGINT` separately targets a
runner blocked on a non-cooperative child tree and requires the entire recorded
process group to be absent before the runner returns.
Every runner-created worker inherits those signals blocked, preventing the
Python handler from being dispatched through a monitor thread while main is in
a protected cleanup tail; the offline gate sends a process-directed signal with
a live worker and proves cleanup finishes before the conventional exit status.
The monitor's cancel, join, completion event, and dead-thread proof form another
protected cleanup tail, including when the first signal arrives during a join.
An operator interrupt first terminates and reaps the whole `act` process group.
Sudo launches use
privileged group signaling from the first signal rather than relying on a
partial unprivileged `killpg`, and privileged `kill -0` must prove no root group
member survived before Docker teardown begins. If kill or `kill -0` temporarily
fails, the runner enters a containment hold: bounded commands keep retrying and
Docker teardown remains paused until absence is actually established, with the
PGID and operator recovery action printed. Docker-daemon-owned containers are
independently contained by the same verified cleanup.

The sharded exhaustive workers (thirty-one Verilator, four Yosys) carry their
checked denominator through the singleton `matrix.total` dimension.
`scripts/ci_events.py` proves that value
equals the template's `matrix.shard` list length and that every job name and shard command
uses it. The generator then moves Verilator worker 3 to a job of its own, with its index and the total written out. Sharded matrices may not use `include` or `exclude`, because either can
change the produced job set independently of that list and carrier. This retains
GitHub's worker counts and avoids the negative `strategy.job-total`
values produced by `act` 0.2.89 without a local workflow edit.

Local success is the exact-head evidence review and merge accept, not a locally
manufactured GitHub status. The runner does not publish commit statuses. The
[protected merge bar](#protected-merge-bar) still requires its seven hosted
contexts to pass before GitHub enables merging, whatever the local run says,
and a hosted-only failure is investigated, never ignored. Nobody waits for
them during review, and nobody polls an unfinished hosted run.

### Branch tip runs

A PR run tests a proposal. A branch run tests what is already on an
integration branch, so a batch of merges can take one exhaustive run on the
merged result:

```sh
python3 -I /absolute/path/to/trusted-base/scripts/act_ci.py --branch dev-soft-core \
  --sha <full-sha> --cpu-ranges "$BOOKED_CPU_RANGES"
```

The runner checks the shape of every argument, then reads the branch's live
tip with the same exact-ref lookup a PR run uses for its base. That tip is the
validation base, so the trusted runner must be the copy at that tip. Only the
branch ref is fetched. `--sha` must be the tip itself or a commit on its
first-parent history. Pushes to the integration branches cannot be forced, so
no other commit was ever the tip. An unmerged PR head is refused, and so is a
commit that a merge brought in through its second parent. Not every
first-parent commit was itself a tip, because a fast-forward or a rebase merge
lands several commits at once, so the run proves that the commit is on the
branch's first-parent line. The tip-itself case is a batch. An older
first-parent commit is a re-run of the same SHA after more merges, or a bisect
step.

The replay is the `push` event that made the commit a tip, with `created`,
`deleted` and `forced` false as on a real push. `before` is the commit's first
parent, or `--before` when that names an earlier tip on the commit's own
first-parent history, such as the previous batch. A side-branch ancestor, a
later commit, the commit itself, or a commit with no parent is refused before
any job runs. Every workflow judges the whole tree, never the push range:
`rtl.yml` and `elaborate.yml` treat a non-PR event as exhaustive, and
`rtl-fast.yml` lists every tracked file as changed for a push under act. A
docs-only last merge therefore still runs every RTL gate. Only the em-dash
gate and the HDL size ratchet in `docs.yml` read `before`. A branch run always replays all four
workflows; `--workflow` applies to PR runs only. The physical gPTP job is the
one job that skips, because it runs only on schedule or manual dispatch. The
self-test runs each scope step on a docs-only push and judges every job
condition of the four workflows.

`act` replays the commit's own workflows, not the runner's. So before any
receipt, the runner refuses a commit unless every file under
`.github/workflows/` is byte-identical to the reviewed set, and no other file
is there. The reviewed set is `BRANCH_WORKFLOWS` in `scripts/act_ci.py`, part
of the runner's own pinned bytes, and the self-test proves that it runs every
job in a branch replay. `scripts/generate_ci_evidence_pins.py` writes the set
from the tree. Its `--check` gate fails a change that edits a workflow without
regenerating it. A commit with other workflow bytes is out of scope for a
branch run. That includes a commit from before the whole-tree push scope, and
a retry or bisect step across any later workflow change. `act` 0.2.89 selects workflows by event name
and does not apply `branches` filters. Moves of the tip while the run is in
progress are normal during a batch, and they change nothing the run tested.

Once every pre-job check has passed, the runner prints one receipt:
`act-ci: branch receipt <ref> head <sha> tree <tree> before <sha> live tip
<tip> record sha256 <digest>`. The evidence directory then holds
`branch-push.json` beside `ci-manifest.json`. It records the schema
`milan-act-ci/branch-push-1`, the repository, the full ref, head, tree,
`before`, the live tip read at invocation (`tip_at_invocation`), `drill`, and
the workflows replayed, as sorted-key JSON on one line. The evidence subject
has only the four keys of a hosted push manifest (repository, head, tree,
`event: push`), because the evidence schema refuses extra keys, so the ref
lives in the record.

No signature covers `branch-push.json` itself. The signed log carries the
receipt, and the receipt carries the SHA-256 of the record's exact bytes. A
consumer must require both of the following:

- The log has exactly one receipt, and that receipt names the record's
  SHA-256 (`branch_record_bound` in `scripts/act_ci.py`).
- The record's head and tree equal the subject's.

A record whose ref or drill flag was edited after the run fails the first
check.

`--drill` admits one dated `ci-drill/<YYYY-MM-DD>` branch in place of an
integration branch, for a CI drill. A drill ref without `--drill`, or an
integration branch with it, is refused. A drill's record has `drill: true`
and its receipt ends in `(drill)`, so drill evidence never stands for an
integration branch.

PR runs are unchanged: their event, act command and subject are
byte-identical, and they write no branch record. The self-test drives a
branch run through `main` against a local stand-in remote, pins the PR dry
run's act argv word for word, and checks both subjects against the schema.

### Parallel replay slots

On one Docker daemon, replays are serial. `act` 0.2.89's global names (the
`act-toolcache` volume, and the job volumes and job containers named from
workflow and job names) make a second concurrent replay on that daemon refuse,
as described above. `--slot N` runs a replay against a daemon of its own
instead (#532):

```sh
python3 -I /absolute/path/to/trusted-base/scripts/act_ci.py --pr <number> --cpu-ranges "$BOOKED_CPU_RANGES" --sudo --slot 1
```

Slot 0 is the default and means the default local daemon, so a command without
`--slot` is exactly the replay described above. Slots 1 to 63 each start a
Docker daemon that the runner owns for one invocation, which requires `--sudo`.
The environment never selects a daemon. In every Docker-using mode, the runner
refuses an invoking environment that sets `DOCKER_HOST`, `DOCKER_CONTEXT` or
`DOCKER_CONFIG`. That includes slot 0, where those variables used to be
silently dropped. The Docker CLI and `act` receive a slot's socket only as an
assignment the runner makes from the slot number.

An isolated slot N consists of the following, in the order the runner creates
them:

- An exclusive host-wide lock, `/run/lock/milan-act-slot-N.lock`. A PR run
  takes it once the PR head is fetched and materialized, just before the
  slot's resources are created, and holds it until the slot's teardown ends.
  The file is created once through sudo and never replaced. A slot that
  another invocation holds refuses at that point, after the fetch rather than
  at startup, and nothing of the slot is touched.
- The network namespace `milan-act-slot-N`.
- The top-level slice `milan_act_slot_N.slice`, capped as a runtime property
  at `MemoryMax=36G` with no swap (`SLOT_MEMORY_MAX`).
- The uplink unit `milan-act-slot-N-net.service`. `pasta` configures the
  namespace from the host's addresses and gives it outbound connectivity
  through socket-level NAT. It forwards no port in either direction and does
  not map the gateway to the host's loopback, so connectivity needs no host
  firewall change.
- The runner's own nft table `inet milan_act_slot_N`, created whole or not at
  all. The uplink is the slot's only socket owner on the host, so every
  connection a slot job makes is one the host originates, on the host's
  output path. Two output rules match traffic from the slot's cgroup:
  - the first rejects every host-local address: the host loopback, the
    default daemon's bridge gateways, and any other replay's artifact and
    cache servers;
  - the second rejects whatever the host would send out of any interface but
    its uplinks, the interfaces carrying its unicast default routes, which
    the runner reads (`ip -json -4|-6 route show default`) before it creates
    anything. That covers a container behind any Docker bridge, a port Docker
    publishes on a host address (Docker rewrites the destination before this
    filter runs), and any other local bridge, tunnel or VM network.

  Docker isolates its bridge networks from each other only on the forward
  path, which host-originated traffic never takes. Without the second rule a
  slot reached the default daemon's containers, including a concurrent slot-0
  replay's job containers, which slot 0's own jobs cannot reach.
  DNS and the internet stay reachable through the uplinks. The slot resolves
  names through the host's configured nameservers, so those must be reached
  through an uplink and must not be addresses of the host itself. A host
  with no usable default route refuses the slot before anything is created.
  For the same reason, an operator's egress policy in Docker's `DOCKER-USER`
  chain, which sees only forwarded traffic, applies to slot 0's jobs but not
  to a slot's. A host that restricts job egress there must also restrict the
  host output of the slot slices, or its slots are less restricted than
  slot 0.
- The daemon unit `milan-act-slot-N-dockerd.service`, inside that namespace
  and slice. It has:
  - its own data-root `<slot-root>/slot-N`, exec-root, pidfile and socket
    `/run/milan-act-slot-N/docker.sock`;
  - its own containerd: the unit masks `/run/containerd`, so dockerd starts
    its own instead of attaching to the system containerd that the default
    daemon uses;
  - its own containerd namespaces and the address pool `10.231.N.0/24`, with
    no default bridge;
  - `/dev/null` as its configuration, so no host `daemon.json` applies;
  - the host service manager as its cgroup driver, with the slot slice as
    every container's parent;
  - labels carrying the slot number and the invocation's unpredictable token.

  Its own iptables management stays enabled and exists only in the slot
  namespace.

The units, the slice and the cgroup driver belong to the build host's service
manager, not to the product (#259's host-tooling non-goal, recorded for the
runner in #376). The bare-metal scope gate, `scripts/check_baremetal_only.py`,
therefore masks the runner's unit executable, its dockerd cgroup-driver value
and its cgroup-mount root only in their exact code contexts in
`scripts/act_ci.py`. The same literals in any other context or file, or in a
product document, are still refused, and the gate's self-test proves each of
those refusals.

The slot's OOM accounting and the census worker bound read the build host's
memory files, not the product's (#744): the runner's mount table, and the
census budget step's `MemTotal`, its own cgroup and each `memory.max` above
it. The gate's `HOST_MEMORY_READS` table declares each such line whole, in its
one file: `scripts/act_ci.py` (the read and its fixtures),
`scripts/ci_runtime_workflows.py`, the generated
`.github/workflows/rtl-fast.yml` and `scripts/ci_gate_workflows_selftest.py`.
A path is masked only inside its exact declared line. Another path or runtime
word in the same file, a declared line with text before or after it, a
different path in the same line, and the same line in another file, including
another declared one, or in a product document are still refused, and the
self-test proves each refusal.

The uplink uses the absolute `pasta` path from `SAFE_PATH`.
Its final symlink stays unresolved, preserving the multi-call mode.
Other host tools keep their resolved paths.

Before anything else touches the daemon, `docker info` through the slot socket
must report the slot label, the invocation token and the slot data-root. The
Docker CLI and `act` then both run under
`nsenter --net=/run/netns/milan-act-slot-N`, and the two sudo prefixes stay
identical apart from the executable. So `act` binds its artifact and cache
servers to the slot network's gateway inside the slot namespace, where neither
the host nor another slot can reach them. Because every global act name now
lives in the slot's own daemon, all of the following apply per slot unchanged:
the tool-cache refusal and seeding, the job-volume lease, the owned-container
cleanup, the absence windows and the interruption reconciliation above. A
replay in one slot cannot collide with a replay in another.

Resource bounds:

- CPU ranges are explicitly booked through `--cpu-ranges`.
  Slots isolate daemon resources, not host CPU allocations.
  Every concurrent replay must receive disjoint booked ranges.
- Four containers at eight GiB plus four GiB for daemon and service overhead
  fit the isolated slot's 36 GiB cap. This leaves room on the 61 GB shared
  host, but is not a reservation of all remaining host memory. Slot 0 has
  per-container limits; only isolated slots enforce the aggregate slice cap.
- Four concurrent real Yosys shards at sixteen CPUs each passed with cgroup
  peaks of 2635010048, 1635954688, 889298944 and 646090752 bytes. The sum of
  peaks, 5806354432 bytes, bounds that sample at 5.41 GiB. No memory-limit or
  OOM event occurred. An earlier two-GiB trial killed the largest shard, so
  that cap was rejected. This sample validates the proposed workload budget;
  it does not prove an upper bound for every future compiler or campaign.
- The publication census at four driver workers passed in 558.192 seconds
  with a cgroup peak of 5738594304 bytes (5.34 GiB) and no memory-limit or
  OOM event. Its earlier four-GiB trial killed an elaborator; the eight-GiB
  job cap accommodates this larger measured peak.
- Round-two census measurements at `fec1f17cc` used the emitted CPU budget
  step and eight-GiB containers. At sixteen CPUs the peak was 5860151296
  bytes (5.46 GiB); at twelve it was 5201534976 bytes (4.84 GiB). Both passed
  234 normal checks, all 120 planted arms and all 31 rule-removal controls,
  with every memory-event counter zero. Both retained four campaign workers.
  This validates that command at those widths, not the whole replay.
  Scoped compiler and capture measurements are recorded below.
  Complete concurrent replay remains a separate coordinating check. The runner does
  not rewrite an older candidate's command that explicitly requests sixteen
  census workers; that older command exhausted the eight-GiB cap in the
  coordinating replay reported on #737. Such a replay is now refused by its
  OOM count (below).
- The census memory bound was measured at the `84f9e300` datapath (#744),
  natively on the shared host with CPython 3.12.3, sv2v v0.0.12 and Yosys 0.66.
  `/usr/bin/time -v` wrapped each tool of one `--check --jobs 1` run over the
  six shapes. sv2v peaked at 1167000 to 1205884 KiB per shape. Yosys peaked
  at 386824 KiB.
- The self-test's arms run sv2v on the same datapath, and some peak higher.
  The emitted budget step and census command ran in a transient cgroup scope
  at `MemoryMax=8G` and `MemorySwapMax=0`, the job container's bound. The
  step chose four workers of sixteen CPUs. The census passed 234 checks, 0 of
  120 arms failed and all 31 rules were proved, in 591 seconds. The scope's
  peak was 5806784512 bytes (67.6% of the cap), with every memory-event
  counter zero, and its largest process peaked at 1213100 KiB.
- A second such run, with `/usr/bin/time` around each of its 133 sv2v and
  141 Yosys runs, passed the same way. Of those sv2v runs, 10 exited nonzero,
  120 peaked at 1168056 to 1212036 KiB, and 20 were above 1205884 KiB.
  The largest of them, 1212036 KiB, was that run's largest process.
  `CENSUS_WORKER_BYTES` was then the larger of the two runs' largest processes,
  1213100 KiB or 1242214400 bytes. Yosys peaked at 380492 KiB, and the scope
  at 5569384448 bytes.
- By `342d3359` the datapath's text had outgrown that figure. `/usr/bin/time`
  around sv2v, over the six shapes in both placements, gives peaks of 1741976
  to 1980040 KiB, and `CENSUS_WORKER_BYTES` is the largest, 2027560960 bytes.
  With the old figure a four-GiB job container ran two workers, and leg 2 was
  killed there. Without that limit, `census_legs.py run --leg 2 --jobs 2` peaked
  at 8.5 GB: the self-test's arms that run the full census kept every shape's
  netlist, up to 4.9 GB in one worker. Those arms now keep
  their surveys, not their netlists, and a worker holds one netlist at a time.
- Take the figure again when the datapath grows: it is the peak of one sv2v,
  and an old figure shows first as a killed census leg, not as a slow one.
- The same command at `--jobs 16` under the same cap reproduces #742: 113 of
  120 arms failed with sv2v `exit -9`, and the scope recorded 209 OOM kills,
  2298 OOM events and a peak at the cap. These are native measurements, not a
  replay. The four-job act replay at the lane's head is the coordinating
  receipt.
- The largest synthesis shard (0/4, `milan_datapath`) also passes with empty
  result caches at both widths: 3745005568-byte peak at sixteen CPUs and
  3391201280 bytes at twelve. Tied-input and tap-purity checks pass, and
  every memory-event counter is zero. These measurements cover synthesis;
  they do not substitute for measurements of other job classes.
- The firmware control normal phase (`--shard 0/4`), including required RV32
  linked-image checks, passes with four campaign workers at both widths.
  At `dafa43202` its peaks were 1365569536 bytes at sixteen CPUs and
  1372815360 bytes at twelve, with every memory-event counter zero.
  Generated configuration output used a disposable writable overlay; the
  candidate source remained read-only. This covers that phase, not the other
  firmware mutation phases or a full workflow replay.
- Scoped datapath measurements at `21bd10cec` build the eight-stream shape.
  Both widths compile from empty object directories, then run unchanged assertions.
  Sixteen compiler workers peak at 3349397504 bytes (3.12 GiB).
  Twelve workers peak at 2697302016 bytes (2.51 GiB).
  Both pass 3,751 checks with zero memory-event counters.
  Each container retains the eight-GiB memory and swap ceiling.
  These sequential measurements cover that model, not concurrent replay admission.
- The full capture campaign also passes at both shipped widths.
  Four builds share sixteen compiler processes, or twelve at fallback width.
  Sampling observes all four builds and both complete compiler budgets.
  Peaks are 6047100928 bytes and 5042556928 bytes, respectively.
  Both runs pass all 32 checks with zero memory-event counters.
  Their elapsed workload times are 480.432 and 484.113 seconds.
  One eight-GiB container runs at a time, including all mutants.
- The builder runs with required RV32 and elaboration instruments at both widths.
  Sixteen CPUs peak at 3523665920 bytes; twelve peak at 3172597760 bytes.
  Both return zero, with every memory-event counter zero and actual JVM execution.
  Workload times are 1385.762 and 1366.174 seconds, respectively.
  Two existing arms remain NOT RUN: an inert Make environment mutation
  and the absent physical calibration report. Neither result covers those arms.
  Each fresh container starts with empty CPU metadata and cached dependencies.
- The standalone LiteX aggregate passes all seven simulations at both widths.
  Its ten runner controls pass, with no skipped or timed-out simulations.
  Sixteen CPUs peak at 3745722368 bytes; twelve peak at 3303358464 bytes.
  Workload times are 467.715 and 453.392 seconds, respectively.
  Both execute the JVM with empty CPU metadata and cached dependencies.
  Every memory-event counter is zero. These are sequential container measurements.
- The Yosys and Verilator source builds use `CI_TOOL_BUILD_JOBS=min(available CPUs, 8)`
  independently of simulation and campaign budgets. The pinned field-oracle
  build passes the same count to `cmake --build --parallel`; it is bounded but
  not separately measured. Sequential shipping-image measurements
  run one eight-GiB container at a time with CPython 3.12.3 and GCC 13.3.0.
  Each bounded build returns zero with every memory-event counter zero.

  | Source tool | CPUs | Compiler processes | Peak bytes | Reserve below cap | Seconds |
  |---|---:|---:|---:|---:|---:|
  | verilator | 16 | 8 | 4811259904 | 43.99% | 182.656 |
  | verilator | 12 | 8 | 4793225216 | 44.2% | 197.457 |
  | yosys | 16 | 8 | 5264482304 | 38.713% | 360.05 |
  | yosys | 12 | 8 | 5117616128 | 40.423% | 398.142 |

  Every accepted source-build peak stays below six GiB, retaining at least
  25% of the eight-GiB cap. Unrestricted builds are sizing counterexamples:
  Yosys at sixteen compilers reached 8589934592 bytes with 174 max events;
  twelve compilers reached 6816423936 bytes (20.65% reserve).
  Verilator at sixteen compilers reached 6951862272 bytes (19.07% reserve).
  Those runs do not justify the shipping resource bound.
- The largest accepted measured class remains capture at 6047100928 bytes (5.632 GiB).
  The eight-GiB job cap leaves 2542833664 bytes (2.368 GiB),
  29.60% of the cap and a margin of 42.05% over that measured peak.
  Four eight-GiB caps plus four GiB overhead equal the 36-GiB slot cap.
  Admission remains `floor((36 - 4) / 8) = 4` jobs at the default eight-GiB cap.
  The job geometry generalises it to at most `floor((36 - 4) / cap)` jobs, and never
  more than eight; eight fit at four GiB (#873).
  Four measured maxima plus overhead total 28483371008 bytes (26.527 GiB).
  That is a sum of separate peaks, not an observed concurrent slot peak.
  The source-build compiler bound changes; container and slot caps do not.
- A run with any OOM inside its slot is refused, never reported as a verdict
  (#744). After the job containers are removed, while the slice still exists
  and before the manifest is written, the runner reads the slice's
  hierarchical `memory.events` and its `memory.peak`. There `oom` and
  `oom_kill` count every cgroup below the slice. So a kill at one job
  container's eight-GiB limit counts as well as one at the slot's own cap,
  whichever job it hit.
- Before #744 the runner read the slice's `memory.events.local`, which counts
  only the slice's own limit. In #742's replay it stayed at zero through 210
  OOM kills of sv2v at container limits, and the runner printed
  `the cap was hit 0 time(s), with no OOM at it`.
- A nonzero `oom` or `oom_kill` writes `slot-memory.json` with
  `"oom_free": false` beside the manifest in the evidence directory. The
  field says only whether the slot was free of OOMs; it does not make the
  manifest complete. The runner prints the slot's accounting ending
  `valid build: False` and exits 2 naming both counts, even when every job
  passed. The manifest's completeness does not read the slot's memory events,
  so `slot-memory.json` and the exit status 2 carry an OOM's invalidity.
- Unreadable or incomplete events refuse, since no count is then provable.
  So does a cgroup2 mount carrying `memory_localevents`, which would make
  `memory.events` local. An unreadable peak is printed as unrecorded.
- Every slot run prints `memory peak <P> GiB of its 36G cap; a memory limit
  in the slot was hit <N> time(s); <K> OOM kill(s) and <E> OOM event(s) in
  the slot` before teardown. A body that raises keeps its own exception, and
  the line is printed beside it.
- The runner self-test plants #742's shape: hierarchical kills beside clean
  local events. It also plants a real host cgroup's events after one kill,
  an OOM without a kill, a kill without an OOM event, each malformed input
  and the local-events mount. One planted kill is driven through the whole
  validation path to the refusal and the recorded `slot-memory.json`.
- A native control OOM-killed a 400 MiB allocation in a 200 MiB scope below
  a 36G slice. The slice's `memory.events` read `oom 1 oom_kill 1`, and its
  `memory.events.local` read zero. `dev`'s reader printed `the cap was hit 0
  time(s), with no OOM at it`; this reader refused with both counts.
- An OOM is all the runner detects. Before one, the host reclaims memory
  at a limit, which can slow a job until its workflow times out. No `oom` is
  raised either for an allocation that fails without trying the OOM killer,
  such as a large contiguous one or one whose caller asked not to retry. A
  run hurt either way keeps its verdict, so a slot's `FAILED` can still be
  memory's. The `max` count is how often usage reached any limit in the
  slot. Usage includes cached file data, which the host reclaims at a limit
  as a matter of course, so a long run can show a nonzero count with no harm
  done. Replay a slot `FAILED` with a nonzero count in slot 0 before
  attributing it to the candidate.
- Slot 0 keeps only its per-container bounds and has no slice to read, so an
  OOM there is not counted. Whoever allocates slots keeps the concurrent caps,
  plus what slot 0 uses, within host RAM.

`--slot-root` (default `/var/lib/milan-act-ci`) holds every isolated slot's
persistent data-root. It and every directory above it, from `/` down, must be
a root-owned real directory (not a symlink) that is not writable by group or
other. Otherwise whoever controls an ancestor could redirect the root daemon's
data-root between the check and the daemon's start. The runner never creates
it; create it once with `sudo install -d -m 0755 -o root -g root <slot-root>`.
A filesystem mounted on a directory owned by a user can still hold a slot
root through a root-owned bind mount.

The data-root is the slot's image cache and the only slot resource kept between
invocations. It is not shared with the default daemon, because a shared
containerd would put every slot in that daemon's failure domain and on its
filesystem. The first use of a slot pulls the runner image; a `--dry-run`
primes it, because a dry run seeds the tool cache. Measured for
`catthehacker/ubuntu:full-latest`, that is about 19 GB of downloaded content
and about 56 GB unpacked: roughly 75 GB of disk per slot, pulled again
whenever the image changes.

Teardown runs on every exit, including a handled signal and a failed setup. It
runs after the Docker boundary's own teardown and before the run directory is
removed, and each step runs independently:

1. Stop the daemon unit, which takes its containerd and containers with it.
2. Stop the uplink.
3. Stop the slice, which ends anything still in it, and revert its cap.
4. Delete the table.
5. Delete the namespace.
6. Release the lock.

The runner then proves each resource absent:

- both units are unloaded;
- the runtime directory and the uplink's PID file are gone;
- the slice is inactive, with no cgroup and no runtime cap;
- the table and the namespace are gone.

An absence it cannot prove turns the run into exit 2, naming the slot and the
recovery commands. Each resource is recorded as attempted before the command
that creates it, so a create that is interrupted or fails midway is still torn
down. Holding the lock is what makes a resource under the slot's names this
invocation's own.

A dead invocation (`SIGKILL` or a host crash) can leave resources under its
slot's names. The next invocation of that slot finds them after taking the
lock, refuses before any mutation, adopts and removes nothing, and prints the
recovery commands:

```sh
sudo systemctl stop milan-act-slot-N-dockerd.service milan-act-slot-N-net.service milan_act_slot_N.slice
sudo systemctl revert milan_act_slot_N.slice
sudo nft delete table inet milan_act_slot_N
sudo ip netns delete milan-act-slot-N
```

Volumes and containers that such a run left inside the slot's data-root are
refused on the next run by the ordinary tool-cache and lease checks. To reset
a slot, delete its data-root (`sudo rm -rf <slot-root>/slot-N`); that costs
one fresh image pull. No slot resource is shared with another slot or with
the default daemon, and the firewall above keeps a slot's traffic off both.

The runner-change bootstrap rule applies to slots as to everything else. A PR
that changes the slot code is validated by the trusted base copy. The new
code's live behaviour is proved with an independently audited install:

- `--interrupt-selftest --sudo --slot N` runs the live interruption gate
  inside slot N, then proves the slot's own teardown.
- `--boundary-selftest` runs on slot 0 only. Its unboundaried arm must see
  the host loopback, and a slot namespace removes that by design.
- [`scripts/act_slot_proof.sh`](../../scripts/act_slot_proof.sh) is the live
  proof of parallel slots, run with the audited install. It records ten
  checks, in order:
  1. the interruption gate in slot A, which must pass and print the runner's
     own line that slot A was then torn down and proved absent;
  2. serial references for two PRs, each of which must complete;
  3. both PRs started together in slots A and B. Both must be seen holding
     their slots at one instant, before either has printed a verdict, and each
     must complete with its serial reference's verdict;
  4. while both hold their slots, the isolation control in each slot. The
     proof starts a listener container on a new bridge network of the default
     daemon, publishing a port on that network's gateway only. From inside the
     slot's namespace, the container's address and the published port must
     both be refused while `--probe-name` (default `github.com`) resolves and
     answers on 443. The same probe from the host's namespace must reach both,
     which shows the targets were live. The container and network are then
     removed and proved absent;
  5. the collision control with isolation: PR B starts in slot A while PR A
     holds it, and must be refused on the slot lock before PR A has printed a
     verdict. PR A must then complete with its serial verdict;
  6. the collision control without isolation: the same on slot 0, the one
     shared default daemon, where PR B must be refused on act's tool-cache or
     job-volume names. That is the collision slots exist to remove, so it is
     always part of the proof.

  A run completes only with exit 0 and a `PASS` line for every selected
  workflow, in order, or with exit 1, `PASS` lines up to the first workflow
  that failed and its `FAILED` line (the runner stops there). A refusal or a
  signal never completes, so runs that executed no workflow cannot prove
  anything. The proof prints `PROVED` and exits 0 only when all ten checks
  recorded `PASS`. It calls `sudo -n` itself for the default daemon's Docker
  CLI and for the probes, which run as root with a fixed PATH, in the slot's
  namespace or the host's. The probe's name lookup uses the host's resolver
  configuration; the replays themselves, whose image pulls and fetches run in
  the slot, are the end-to-end DNS evidence. The listener image
  (`--probe-image`, default the runner image) must already be on the default
  daemon, which the slot-0 serial references ensure; it is never pulled.

  `scripts/act_slot_proof.sh --selftest` grades those checks offline against
  a stand-in runner and a stand-in `sudo` in a scratch directory, with no
  Docker, privilege or network. It passes only when the honest case (in which
  one PR fails a workflow) proves, when every bad start is refused with exit 2
  before any check records anything, and when every broken case fails on the
  check meant to catch it. The bad starts are a slot that is not a number,
  slots A and B equal or either of them slot 0, a runner that is not the
  recorded digest or is group-writable, and a log directory that is not
  empty. The broken cases take away, one at a time, what the checks require:
  - a completed run: runs that refuse after taking their slots, a run that
    stops early, and runs refused after passing or after failing their
    workflows, graded at the serial reference, the parallel comparison and
    the collision holder;
  - the interruption gate: no teardown line for its slot, no `PASS` line, or
    a refusal after both;
  - the parallel runs: a verdict slot A or slot B changed, runs that never
    overlap, runs that never report their own slot daemons, and, for each
    run in turn, one that dies before taking its slot while the other holds
    its own, and one refused after taking its slot before the other takes
    its own. Each of those last four leaves exactly one of the overlap
    check's four conditions to catch it;
  - the isolation control: a target that cannot be started, a slot that
    reaches the container or the published port, slot B alone reaching the
    container, a slot that cannot reach `--probe-name`, a dead target, a host
    that cannot reach the container or only the published port, and a
    container or network that survives its removal or cannot be queried
    after it;
  - the collisions: a missing slot lock, a rival refused late, for another
    reason, or for the lock but with exit 1, a holder that changes its
    verdict, a shared daemon that does not collide, and a slot-0 rival
    refused for neither the tool cache nor a job volume.

  Where the proof judges runs while they hold their slots, the stand-in runs
  wait for that judgment rather than a timer. A parallel run holds its slot
  until the proof has failed the overlap check or recorded both isolation
  controls. A collision's holder holds its slot until the rival's run has
  returned, then for a fixed time that covers only the proof's next check,
  and a rival meant to be refused late waits for the holder to exit. So no
  case's grading depends on how fast a run starts. The case whose runs
  never overlap is the exception: its runs hold for a fixed time, in
  whichever order they start. The proof fails it in either order, but which
  overlap condition fails depends on the order, so each condition also has
  a case of its own.

  Two guards have no case. The ten-`PASS` count behind `PROVED` is a backstop
  that no case reaches, because a check is skipped only after another has
  recorded a `FAIL` (the isolation control after a failed overlap). The
  install check's refusal of a runner the non-root invoker can write although
  no write bit is set is not staged. A non-root user can write such a file
  only with a capability that overrides file modes, such as one kept inside
  a user namespace, or on a file system that does not enforce the mode, and
  the self-test depends on neither. Run the self-test before the live proof:

```sh
scripts/act_slot_proof.sh --selftest
scripts/act_slot_proof.sh --runner <audited-install>/act_ci.py \
  --sha256 <recorded-64-hex-digest> --act-bin <absolute-act-0.2.89> \
  --logs <new-log-directory> \
  --pr-a <number> --worktree-a <clean-checkout-at-its-head> \
  --pr-b <number> --worktree-b <clean-checkout-at-its-head> \
  --slot-a 1 --slot-root-a <slot-root> --slot-b 2 --slot-root-b <slot-root> \
  --cpu-ranges-a "$BOOKED_CPU_RANGES_A" --cpu-ranges-b "$BOOKED_CPU_RANGES_B" \
  [--workflow <name>]... [--probe-image <local-image-with-python3>]
```

The offline self-test of the runner pins:

- externally booked aligned CPU ranges and the host CPU boundary;
- the inherited-endpoint refusal, for each variable, in the PR run, the dry run
  and both live self-tests, before any collaborator runs;
- slot 0's environment, prefixes and act command, unchanged;
- slot N's derived names, which are disjoint across slots and identical for
  one slot, together with its endpoint parser and namespace prefix;
- disjoint per-job CPU bookings, retained from creation through cleanup;
- the uplink, daemon, firewall and every other host command and query, word
  for word, and the uplink discovery: which default routes count, and its
  refusals of no route, loopback, an unquotable name, malformed output and a
  failed query;
- acquisition order, and rollback of exactly the attempted resources at every
  step;
- the identity refusals, a busy lock, and each kind of residue, including a
  unit left in a failed, masked or transitional state;
- each kind of survivor the teardown proves absent: the daemon and uplink
  units, the runtime directory, the uplink's PID file, an active slice, its
  cgroup, its runtime cap, the table and the namespace;
- each proof whose query cannot answer, at residue time and at teardown,
  refusing rather than reading as absent;
- teardown running with every cleanup signal blocked, and an interrupted
  start;
- the memory cap: one OOM at the cap with no kill in the slice's own events,
  two OOMs, and unreadable or malformed events or either count missing, each
  refused after the whole slot is torn down; the peak
  and the number of cap hits printed; a `FAILED` run whose slice sat at the
  cap without an OOM keeping its `FAILED`; and a body that raises keeping its
  own error;
- the slot root and every directory above it, as checked on acquisition;
- the real lock's exclusivity, root-owner check (including its production
  default) and symlink refusal, the dangling-symlink probe, and the host
  command wrapper's `sudo -n`;
- the live interruption gate running in the slot the command line names,
  entered before act is resolved.

## Protected merge bar

The active repository ruleset named `dev merge bar` applies to
`refs/heads/dev` and `refs/heads/dev-soft-core`. It has no bypass actor and
enforces four rules:

- changes arrive through pull requests;
- branch deletion is forbidden;
- non-fast-forward updates are forbidden;
- these seven exact status-check contexts are required: `rtl-fast`,
  `docs-check`, `wire-accountability`, `docs-check-no-git`, `elaborate`,
  `verilator-suites`, and `yosys-portability`.

Required checks use the loose policy: an intervening merge to `dev` does not
force the PR to rerun the 23--26 minute `milan_datapath` Yosys job merely to
become current with the base. Reviewers still own exact-head and candidate-
merge validation under [CONTRIBUTING.md](../../CONTRIBUTING.md).

Conditional job skipping is part of the contract. A documentation-only PR
(the documentation classes in [Fast feedback](#fast-feedback)) must emit the two
exhaustive aggregate checks as skipped and must complete the
fast aggregate and `elaborate` check after their expensive steps skip. That is
permitted only when `full-ci-gate` itself succeeds and explicitly publishes
`run_full=false`; a gate failure, cancellation, or missing output makes both
aggregates run and fail on absent evidence, because a skipped required job
would otherwise satisfy the ruleset. Do not add workflow-level `paths`,
`paths-ignore`, or branch filtering to any required context: a workflow that
never starts leaves its required name pending. The three documentation jobs
are independent required siblings, so a failure in `wire-accountability` or
`docs-check-no-git` blocks the PR even when `docs-check` itself succeeds.
`scripts/ci_events.py --check` pins the complete generated job graphs and
the original ordered gate commands. Exactly one job carries each required name.
The independent `wire-accountability` and `docs-check-no-git` jobs retain their
unconditional execution. `docs-check` and `elaborate` are fail-closed aggregates
over three docs workers and five elaboration workers. Their `always()` condition
also runs the verifier after
a dependency fails or is cancelled. Missing, failed, cancelled and skipped
worker jobs all fail the aggregate.

The source inventories are `.github/ci-templates/docs.yml` and
`.github/ci-templates/elaborate.yml`. Edit those templates and run
`python3 scripts/ci_gate_workflows.py`; the workflow files are generated.
The generator preserves every original command, condition and environment.
Round-three scheduling isolates the two contract self-tests in `docs-gates-2`.
Round six divides the docs builder gate into the elaboration legs:
`docs-gates-1` runs leg 0 and `docs-gates-2` runs leg 1 beside the contract
self-tests, as described in [Elaboration](#elaboration).
The gate inventory still defines membership and exactly-once union coverage.
Every original control remains; generated mutations regenerate only their
changed workflow. The full CI-event self-test took 316.686 seconds for 5,206
arms on CPython 3.12.3. It passed 5,212 arms at the merge head `e3d25d96`.
Leg 1's step on `docs-gates-2` adds three generated-graph arms, so it
passed 5,215 at `84f9e300`. The census budget step on `publication-census`
adds three more, 5,218 (#744); projections keep the slower 316.686-second
figure.
The complete two-invocation runner contract gate takes 113.654 seconds.
The scheduling/evidence controls, with the generated Verilator graph check,
take 28.331 seconds.
These local times include competition from other measurements on the same CPUs.

The projections use merged-head inputs: the hosted `f6260253` docs run
38601263556 and elaboration run 38601263659, and local measurements at the
merged head. Where a hosted and a local figure differ, the larger is used,
and each projection is rounded up to a whole second.
The `f6260253` docs job took 2682 seconds. Its builder took 1400 and its
contract and runner steps 37 and 102; setup, post steps and gaps took 59.
Locally, the compiler-absent firmware controls took 558.6 seconds against
407 hosted, and the saved-state writer 174.2 against 410 hosted.
Taking each of worker zero's steps at its larger figure gives 1246.806
seconds, so docs worker zero projects at `59 + 1246.806 + 28.331 + 60`.
The last term allows recording/upload overhead. The hosted job alone, by
`2682 - 1400 - 37 - 102 + 28.331 + 60`, would give 1232.
The docs builder command ran unsharded in the shipping image at sixteen CPUs
in 1443.720 seconds alone: `test_baremetal_profile_contract` took 1006.130
seconds and the other 102 gates 435.320. Its legs, measured beside each other
on the same CPUs, took 1098.130 and 506.263 seconds. The docs bank had
measured the unsharded builder at 1482.211 seconds, above both that run and
the hosted 1400, so the legs are scaled by `1482.211 / 1443.720`.
Worker one projects at `120 + 1098.130 x 1.02666`. Worker two projects at
`120 + 316.686 + 113.654 + 2 + 506.263 x 1.02666`: both measured self-tests,
two seconds for checking and its builder leg. The 120-second setup/evidence
allowance covers the 59 seconds of hosted setup and the recording/upload.
The `f6260253` elaboration job took 2447 seconds. Its gate windows took 1763
and 597 seconds, and the Verilator setup that only worker one keeps took 2.
In the shipping image at the merged head, the unsharded command took 1433.969
seconds alone, so hosted time is scaled by `1763 / 1433.969`. Leg 0 took
1081.009 seconds and leg 1 495.144, measured beside each other; the lone
run's per-gate split gives 972.509 and 460.324, so the projection keeps the
measured legs. By the docs worker zero method, elaboration worker zero
projects at `2447 - 597 - 2 - 1763 + 1081.009 x 1763 / 1433.969 + 60` and
worker one at `2447 - 1763 + 495.144 x 1763 / 1433.969 + 60`.

That worker one projection carried the LiteX aggregate's 597-second window of
`f6260253`. By 2026-11-03 the aggregate step took 1087, 1161 and 1485 seconds
hosted, and worker one 2079, 2233 and 2672, in runs 41470524727, 41526004847
and 41554508699 (#737). Run 41476923392 was cancelled at the 45-minute limit
inside it in attempts 1 to 3, after 1495, 1511 and 1506 seconds of the step and
2735, 2734 and 2740 of the job. The aggregate now runs in three LiteX legs on
workers 2 to 4.

Every elaboration figure below is a sum of components, and each component is
the largest value it took over the cited hosted runs: 41470524727,
41476923392 (attempts 1 to 3), 41526004847, 41554508699, 41583428850,
41678609075 (attempts 1 to 3) and 41705989293 (attempts 1 and 2). A
worker's setup is its job span less its gate steps and its Verilator source
build, so it holds checkout, installs, cache
transfers, recording and upload. Its largest is 739 seconds (worker 1, run
41705989293 attempt 2), and that one figure is the setup of every projection.
Builder leg 0 took at most 1130 seconds (run 41583428850) and builder leg 1 at
most 1119 (run 41476923392 attempt 3), so worker zero projects at 1869 seconds
and worker one at 1858. Their largest measured job times with the LiteX legs
apart are 1535 (worker zero, run 41705989293 attempt 1) and 1449 (worker one,
run 41705989293 attempt 2). The
cold Verilator source build took at most 431 seconds (worker 3, run
41678609075 attempt 1) and the runner self-test, its leg step less its
verdict rows, at most 4 (worker 2, run 41705989293 attempt 2).
`LARGEST` in `scripts/ci_litex_legs.py` holds each member's largest verdict
row over the runs with the legs apart, 41583428850, 41678609075 attempts 1
and 3 and 41705989293 attempts 1 and 2, where `test_soc_timing_cuts` took 240,
369, 510, 409 and 472 seconds, `test_gptp_tx_timestamp` 461, 246, 462, 459 and
477, and `test_ctrl_memory` 280, 224, 284, 240 and 277. At `LARGEST` the legs
hold 851, 849 and 848 seconds, so the LiteX workers project cold at 2025, 2023
and 2022 seconds, and at 1594, 1592 and 1591 with Verilator restored. Before
`test_ctrl_ledger` joined them (#1171) their measured spans were 585, 616 and 1226 seconds in run 41583428850, 706, 1021
and 1178 in run 41678609075 attempt 1, 906, 930 and 1194 in its attempt 3,
1414, 1148 and 1233 in run 41705989293 attempt 1, and 907, 909 and 948 in its
attempt 2, each below its projection of then.

Each elaborate worker is compared with its own 45-minute limit, 2700 seconds,
not with the workflow's 30 minutes, which #737 acceptance 1 keeps open. The
table below states each margin. `LEG_BUDGET` is 2700 less 600 seconds of
stated headroom for hosted variance, the setup, the cold Verilator build and
the self-test: 926 seconds, against the 851 the fullest leg holds at
`LARGEST`. `scripts/ci_litex_legs.py` derives it from those named constants,
and `ci_gate_workflows_selftest.py`, through the LiteX leg controls, requires
each LiteX worker's generated limit to equal the 2700 seconds it starts from.

The allowance after the slowest worker is built the same way, and enters only
the workflow figure below. The `elaborate`
aggregate fetches only the head, so it projects at the largest depth-one
checkout of the cited runs, 26 seconds (`Cancel late CI failures`, run
41705989293 attempt 1), plus its largest span less its checkout, 85 (run
41678609075 attempt 3): 111 seconds. That attempt's limit
cancelled the aggregate inside its old full-history checkout, but 82 of those
85 seconds passed before its first step started, which a head-only checkout
does not remove, so the figure is kept.
`Collect CI manifest` took at most 183 seconds and `Cancel late CI failures`
at most 29 (both run 41705989293 attempt 1). The allowance is 323 seconds.

The cited runs are frozen at the list above (#737). Hosted runs at later
heads, including those of the change that set these figures, do not reopen
them; they feed the next re-measurement under #737 acceptance 1, which follows
this rule: a component a later hosted measurement puts above its figure here
replaces that figure, and a smaller value replaces nothing.
The components are the setup, each builder leg, the cold Verilator build, the
runner self-test, the aggregate's checkout and the rest of its span, the
collector, the tail, and each member's verdict row in `LARGEST`. The job limit
and the 600-second headroom are not measurements and do not change by it.
`LEG_BUDGET`, every projection in this section and the table below are then
recomputed from the figures. The LiteX legs are re-derived only when one no
longer fits `LEG_BUDGET` at `LARGEST`, which `scripts/ci_litex_legs.py`
refuses; they are then derived from `LARGEST`, which becomes `SECONDS`.

Until that re-measurement, a later hosted run is judged by the job limit, not
by these figures. It is a finding only if a job reaches its timeout, an
elaborate worker's measured span is above 2100 seconds (its 2700-second limit
less the 600-second headroom), a LiteX simulation is unrun, run twice or
unreported, or the union verifier refuses. A component above its figure here,
inside those limits, is an observation for #737 acceptance 1.

Those projections hold with the LiteX workers carrying none of the builders'
shared caches, so that every LiteX run installs them and generates its CPU
metadata cold. No LiteX leg of any run with the legs apart had CPU metadata:
in run 41583428850 workers 2 and 4 missed the key and worker 3 restored worker
2's empty entry, and in run 41678609075 attempts 1 and 3 no LiteX worker
carried the cache, nor in run 41705989293 attempts 1 and 2.
`test_ctrl_memory`'s 280, 224, 284, 240 and 277 seconds are
therefore cold figures. Inside the
old aggregate it took 100 to 113 seconds on metadata that builder leg 1 had
generated earlier in the same job. Verilator is now the only cache a LiteX
worker restores.

Yosys compilation now runs once in prerequisite `yosys-tool`.
Its pinned source is preserved; its cache key is `rtl-fast`'s ([One pinned Yosys](#one-pinned-yosys)). Source compilation
uses the measured compiler bound described above.
The four synthesis workers and `verilator-netlist-shard` download the head-bound archive and prove versions.
A cache miss therefore adds no source build inside a timed worker.
The cold tool projection uses the review's conservative 600-second build estimate
plus 120 seconds; the bounded sixteen-CPU local build measured 360.05 seconds.
This is a projection for standard hosted runners, not a hosted cold-build result.
Synthesis workers retain their measured 494/25/32/31-second baseline windows,
plus 60 seconds for download, extraction and execution evidence.
Each row's own bound is 60% of its job's limit, except the elaborate workers',
which is their 45-minute limit itself (#737), and the regular Verilator
workers', which is #998's budget (below). The Verilator rows are the projection at 111 units; a later suite moves
them, and `scripts/suite_shards.py --selftest` judges the present one.

| Worker | Projected seconds | Own bound | Margin, seconds |
|---|---:|---:|---:|
| `docs-gates-0` | 1028 | 1620 | 592 |
| `docs-gates-1` | 1302 | 1620 | 318 |
| `docs-gates-2` | 981 | 1620 | 639 |
| `docs-gates-3` | 1237 | 1620 | 383 |
| `docs-gates-4` | 879 | 1620 | 741 |
| `elaborate-gates-0` | 1869 | 2700 | 831 |
| `elaborate-gates-1` | 1858 | 2700 | 842 |
| `elaborate-gates-2 (cold)` | 2025 | 2700 | 675 |
| `elaborate-gates-3 (cold)` | 2023 | 2700 | 677 |
| `elaborate-gates-4 (cold)` | 2022 | 2700 | 678 |
| `yosys-tool (cold)` | 720 | 1044 | 324 |
| `yosys-shards 0/4` | 554 | 1044 | 490 |
| `yosys-shards 1/4` | 85 | 1044 | 959 |
| `yosys-shards 2/4` | 92 | 1044 | 952 |
| `yosys-shards 3/4` | 91 | 1044 | 953 |
| `verilator-shards 0/31` | 1091 | 1125 | 34 |
| `verilator-shards 1/31` | 1085 | 1125 | 40 |
| `verilator-shards 2/31` | 1100 | 1125 | 25 |
| `verilator-netlist-shard` (3/31) | 1099 | 1125 | 26 |
| `verilator-shards 4/31` | 1087 | 1125 | 38 |
| `verilator-shards 5/31` | 1085 | 1125 | 40 |
| `verilator-shards 6/31` | 1087 | 1125 | 38 |
| `verilator-shards 7/31` | 1087 | 1125 | 38 |
| `verilator-shards 8/31` | 1085 | 1125 | 40 |
| `verilator-shards 9/31` | 1088 | 1125 | 37 |
| `verilator-shards 10/31` | 1092 | 1125 | 33 |
| `verilator-shards 11/31` | 1088 | 1125 | 37 |
| `verilator-shards 12/31` | 1088 | 1125 | 37 |
| `verilator-shards 13/31` | 1086 | 1125 | 39 |
| `verilator-shards 14/31` | 1085 | 1125 | 40 |
| `verilator-shards 15/31` | 1088 | 1125 | 37 |
| `verilator-shards 16/31` | 1087 | 1125 | 38 |
| `verilator-shards 17/31` | 1086 | 1125 | 39 |
| `verilator-shards 18/31` | 1086 | 1125 | 39 |
| `verilator-shards 19/31` | 1089 | 1125 | 36 |
| `verilator-shards 20/31` | 1108 | 1125 | 17 |
| `verilator-shards 21/31` | 1108 | 1125 | 17 |
| `verilator-shards 22/31` | 1097 | 1125 | 28 |
| `verilator-shards 23/31` | 1086 | 1125 | 39 |
| `verilator-shards 24/31` | 1088 | 1125 | 37 |
| `verilator-shards 25/31` | 1087 | 1125 | 38 |
| `verilator-shards 26/31` | 1087 | 1125 | 38 |
| `verilator-shards 27/31` | 1085 | 1125 | 40 |
| `verilator-shards 28/31` | 1084 | 1125 | 41 |
| `verilator-shards 29/31` | 1087 | 1125 | 38 |
| `verilator-shards 30/31` | 1019 | 2160 | 1141 |

Verilator figures already include their 122-second overhead allowance. Worker 3 has 90 seconds more, for the
[proof kit's self-tests](#the-proof-kits-self-tests).
A regular worker's bound is #998's 1125-second budget, below 60% of its
45-minute limit; leg A's row is its own 60% bound.
The heaviest regular workers, 20 and 21, each run three pieces at 1,108 seconds:
17 inside the budget, before downstream collection. The next is at 1,100 seconds
and the lightest at 1,084, so the regular workers together have 1,064
seconds to spare.
The continuous media-clock exception remains explicit at 1,019 seconds (#998).
The twenty-seventh worker came for #979's two suites, the twenty-eighth for the
`stream_query` bench, the twenty-ninth for the `map_records` bench and the
thirtieth for the `mmcm_servo_autorepair` bench, each at the figure its suite
entered with. With run 52045858738's windows twenty-nine workers would fit too,
but 9 of their regular workers would keep less than 20 seconds of the budget;
at thirty only 2 do ([provenance](TESTING.md)).
The thirty-first worker came for the three legs of `mbx` (#1431). On thirty workers
six regular ones would be over the budget, at up to 1,162 seconds.
With #1008's five docs workers, docs projects at 1302 seconds for its slowest worker, `docs-gates-1`, the
builder's leg 0, which #1008 does not move. That is 26 seconds over the 1276-second per-job budget these jobs keep, and it
stays open on #1008; the figures below do not meet it. Allowing 60 seconds each for aggregate and collector
and 30 seconds for the tail gives 1452 seconds for the workflow, about 24.2
minutes: 348 seconds inside thirty minutes. (Before #1008, `docs-gates-0` at 1395 seconds gave 1545 seconds,
about 25.8 minutes.) With its builder
undivided, the merged workload put the builder worker at 1602 seconds and
the workflow at 1752, about 29.2 minutes. Those two older workflow figures are
restated: each included a 120-second polling interval at the time, as 1665 and
1872 seconds, and no job polls any longer.
Elaboration's workflow figure is a measurement against #737 acceptance 1, not a
bound: no gate refuses it, and acceptance 1 stays open on #737. Its workers are
bound by their own 45-minute limit, as the table above states. By the
component-maxima rule its slowest worker is builder worker zero at 1869 seconds
with Verilator restored, and LiteX worker 2 at 2025 at a cold Verilator key;
their largest measured job times were 1535 and, with worker 2's members of then,
1414 seconds. With the 323-second allowance the workflow projects at 2192 seconds, about 36.5 minutes,
and at 2348, about 39.1 minutes, cold: 392 and 548 seconds above thirty
minutes. (Before #1171, LiteX worker 4 at 1968 gave 2291 cold; before #1230,
worker 3 at 2035 gave 2358; before the ARM's window joined, worker 4 at 2003
gave 2326.) Before run 41705989293 raised the setup and the allowance, the
allowance was 278 seconds and the figures 1893 and 1991; before attempt 3 of
run 41678609075 raised the aggregate's figure, they were 218 and 1833. These and
attempt 1's 1603 seconds are restated without the same 120-second interval: they
were recorded as 398, 2013 and 2111, as 338 and 1953, and as 1723. Over
attempt 1's maxima most of the rise is setup, 739
seconds in run 41705989293 against 255: the full-history worker checkout took
up to 274 seconds, the LiteX workers' uncached `Install LiteX at the pinned
revisions` up to 277 and the VexiiRiscv placement up to 108. Two candidates for acceptance 1 are not taken here. A
shallower worker checkout would widen the checkout contract in
`scripts/ci_events.py` that the local act runner trusts, and a pip cache on the
LiteX workers would reverse their carrying none of the builders' caches. The
builder legs stay two and the LiteX legs three. That projection, like every one
here, excludes runner queueing. Run 41583428850, the first hosted run with the
LiteX legs apart, did not meet #737 acceptance 1, the workflow inside 30
minutes from its first job start to its last job end: measured from the first
job start in the jobs API's whole seconds, `elaborate-gates-3` ended at 1883
seconds, the `elaborate` aggregate at 2307 and `Collect CI manifest` at 2825.
The cause was runner queueing. `elaborate-gates-3` waited 1268 seconds for a
runner and the aggregate 388, while the docs, fast and full RTL workflows of
that head ran beside it, the full one with 19 shards. Three LiteX legs put one
more concurrent runner per head in that queue than two would. But queueing is
an account-level limit that every workflow at a head shares, and one runner
fewer would not have brought that run inside 30 minutes, so the three legs are
kept. Run 41678609075 did not meet acceptance 1 either: attempt 1 ended 1767
seconds after its first job start, but the aggregate's limit cancelled it
before the union proof, and attempt 3 ended at 2646 seconds, after workers
waited up to 1043 seconds for a runner. Acceptance 1 under concurrency stays
open on #737. With the LiteX simulations on worker one, its measured 2672
seconds put the workflow at 2942, about 49 minutes (#737). Undivided at
`7032bca5`, worker zero projected at 1608 seconds and the workflow at 1878,
about 31.3 minutes.
The collector outage budget is not normal-run duration evidence.
Hosted job spans and runner-capacity contention still require coordinating readback.

Each worker records the source gate IDs and the actual step outcomes reported
by the workflow runtime. Each worker includes its run attempt in the artifact
name and publishes that attempt as a job output. On a partial rerun the aggregate
downloads each dependency's own receipt, including those from workers that
succeeded in an earlier attempt. The aggregate recomputes the inventory from the same
template and requires its exact union, with each gate executed once. Receipts
bind the full head, tree and template digest. The existing documentation-only
elaboration skip remains valid only with a recorded false scope and matching
skipped outcomes on every worker. It does not excuse a skipped worker job.
Each worker that runs a builder leg, `elaborate-gates-0`, `elaborate-gates-1`,
`docs-gates-1` and `docs-gates-2`, also uploads its builder leg receipt, and
each of `elaborate-gates-2` to `elaborate-gates-4` uploads its LiteX leg
receipt. When the builder or LiteX legs ran, the same aggregate step requires
their union as described in [Elaboration](#elaboration); when elaboration's
were skipped, any builder or LiteX receipt is refused. The docs builder has no
skip condition. The union digests of `docs-check` and `elaborate` cover the
step outcomes and the per-gate builder verdicts, and for `elaborate` the
per-simulation LiteX verdicts.
`ci_gate_workflows_selftest.py` drops one gate from every claim, corrupts source
identities and plants each unsuccessful job outcome; all must be refused.
The CI contract applies its original negative controls to the template steps
and separately mutates every generated worker and aggregate step.

The `elaborate` aggregate reads the head's tree and nothing else, so it
checks out the head alone, at `actions/checkout`'s default depth. Its
full-history fetch took 260 seconds in run 41678609075 attempt 1 against its
3-minute limit, which cancelled the run before the union proof and did so
again in attempt 3, and that fetch grows with the repository's branch count
(#737). Its limit stays 3 minutes, set
from its 111-second projection above with 69 seconds of margin. The other
elaborate jobs with a full-history fetch keep it. `Collect CI manifest` reads
the merge base of a pull request's base and head, and took at most 183
seconds against its 15 minutes. Each worker's scope step diffs the head
against its parent under its 45 minutes.

No job holds a runner to wait for another. A job that waits does so through its
`needs`, which GitHub evaluates without a runner. Each workflow ends with one
cancellation job, `Cancel late CI failures`. It needs every other job of the
workflow, the manifest collector included, and reads their results from that
need. When one failed or was cancelled, it cancels the active runs of the other
three workflows that the same kind of event started at the same head, unless
they started after its own run. Its own run has nothing left to stop and keeps
its real conclusion. It needs the jobs themselves because the collector records
a failed job and succeeds. Only this job requests `actions: write`, on a push or
a PR whose head belongs to this repository, and no required check needs it.

The cancellation job never stops a run that answers a newer request. It dates
each run by `run_started_at`, the start of its current attempt, because a re-run
keeps its ID and its creation time. A manually dispatched run and a scheduled
physical run are other kinds of event, so it leaves both alone. When a newer run
of its own workflow has replaced it at the same head, it stops nothing:
`ready_for_review` restarts only the two RTL workflows, so nothing would restart
the docs and elaboration runs it stopped. The four runs of one event start within
a second of each other, so a sibling that started one second after the failed run
is left to finish, which costs time and no verdict. If its own run is not listed
exactly once, the job fails and stops nothing.

A late failure therefore does not stop the jobs beside it: they run to their
own results. Native matrix `fail-fast` still stops a failed leg's siblings at
once, and the fast pre-gate stops `rtl-fast` at its first job. A failure reaches
the other three workflows when its own workflow has ended.

The collector reports a read outage as an explicit `observer_only_error` output
and ends successfully; that outage never authorizes cancellation. A genuine
collection, recording or upload failure does.
The collector retains unknown results and an explicit observer-error receipt.
That manifest remains incomplete and cannot pass build or equality acceptance.
The collector has a fifteen-minute job limit. Its API reads share one
600-second budget across all pages and run IDs, leaving five minutes for
preparation, collection and upload. Individual requests consume that same budget.
A wait beyond the former three-minute allowance is covered by controls.
Another control lets one read recover after 480 seconds while the next never
recovers; collection stops within the shared budget, where separate
per-request budgets would wait 960 seconds.
Fork PRs keep
native matrix cancellation and fail-closed aggregates; they never enter the
write-token job and do not cancel sibling workflows. There is no privileged
`workflow_run` controller. A cancellation may interrupt artifact upload; missing
evidence stays incomplete and can never compare as a valid build.

The collector accepts a skipped matrix's raw expression name only when the API
reports that job completed and skipped. Its expansion comes from the generated
matrix; expanded and unexpanded results cannot both cover the same leg.
The collector records each covered leg as skipped, never successful.
Controls retain the raw matrix names observed in run `38273578232`.
`scripts/ci_fail_fast_selftest.py` plants a failed and a cancelled result of
every job each cancellation job needs. It also runs each required check's own
generated verdict step with every needed job it reads failed, then cancelled;
each must be red.

The collector and the cancellation job each read the API once and never poll.
Read errors use at most four attempts and a 600-second retry budget, with
exponential backoff; the cancellation job's 3-minute limit bounds its own.
Pagination adds requests and is never truncated.
Both Retry-After and X-RateLimit-Reset are honored; the collector reports a
reset beyond the budget as an outage. HTTP 403, 429, 5xx and timeouts never
become failed-job conclusions. Other transport errors that outlast the retries
count as exhaustion. Any other HTTP status, such as 400, 401 or 404, is not
retried. It fails the collector, and that failure still cancels.
A successful response with no remaining quota
also delays the next read until reset.

Local replay uses one scheduler and stops its execution group at the first
failed job before cleaning owned containers and volumes. A queued job cannot
enter after failure. Repeated nested-matrix controls prove the global limit,
no later admission and joined cleanup; the no-failure control runs every leg.
Transport controls prove same-head sibling selection, fork zero-write behavior,
actual step/job mapping, cancellation and refusal of identical incomplete
manifests. See [CI execution signatures](CI_SIGNATURE.md) for the collector
schema, trusted helper pins and the remaining round-two authentication work.

The install caches have no broad fallback. Markdown downloads bind the renderer
versions, the hash-pinned requirements and the workflow recipe digest. LiteX
downloads bind the exact Git revisions in `litex_pins.txt` and the recipe digest.
The sbt cache binds sbt 1.10.7, the release archive SHA-256 and the digest of
`scripts/ci_scala_deps.py`, its download recipe; see
[Scala dependencies](#scala-dependencies). The sbt archive is verified before
extraction, including after a cache hit. Generated CPU
metadata also binds the workflow recipe, in addition to the existing
configuration, source, pin and patch inputs.
The workflow-file hash is conservative: an unrelated workflow edit may miss
the cache, but a changed installation command cannot reuse its predecessor.

The install-cache generator also covers every ordinary Python download,
verified sv2v archive and pinned field-oracle build. `ci/constraints-ci.txt`
fixes CPython 3.12 x86_64 hosted-runner package URLs with exact versions and SHA-256;
`PIP_CONSTRAINT` applies them without changing any gate command. The download
cache key binds that complete source list, the existing requirements and LiteX
pins, and the generator/workflow recipe. sv2v's archive is verified on every
use, including cache hits. Its key binds v0.0.12 and the archive SHA-256. The
field-oracle cache binds its exact Git revision and the installation recipe;
the original checkout, submodule initialization and build still execute.

Distribution installs retain their existing package selection. Before each
ordinary install, `ci_install_cache.py` refreshes the package index and asks
APT for its exact download plan. The key contains separate digests of the
resolved versions, every archive URL/size/SHA-256, and the original install
recipe, plus the generator/workflow digest. Installation uses that prepared
index and a private archive directory; APT still verifies every archive.
The earlier index-update command is replaced only because preparation already
ran it. A conditional package fallback embedded inside a test remains intact.
Package metadata and resolver failures refuse setup. The install-cache controls
change each identity component and reject missing source hashes, duplicates,
broad fallback keys and changed cache paths. Test command bodies and their
conditions remain byte-identical under this transformation.

The cache controls remove each version, source and recipe component and add a
broad fallback; every altered key must be refused.

### Scala dependencies

The sbt launcher, the sbt release the CPU project names, and the project's
libraries, Scala compiler and compiler-bridge sources come from public Maven
repositories. Until #1055 the first elaboration downloaded them inside a gate.
When the repository answered HTTP 429, CPU generation failed and the LiteX
aggregate reported `test_ctrl_memory` as a FAIL.

Every elaborate worker now downloads them in three steps before its first gate:

1. `Cache the sbt archive` restores `~/.cache/milan-sbt` under the sbt release
   and the digest of `scripts/ci_scala_deps.py`, with no fallback key. It
   caches nothing that a digest pinned in this repository does not cover. That
   leaves out sbt's global settings, plugins and compiled bridges
   (`~/.sbt/1.0`), locally published artifacts (`~/.ivy2`) and the CPU
   project's libraries (`~/.cache/coursier`).
2. `Install sbt` runs `scripts/ci_scala_deps.py archive`, which starts the
   deadline below. It keeps a restored archive only when its SHA-256 is the
   pinned one and downloads the archive otherwise. The step then checks that
   SHA-256 again and unpacks the archive.
3. `Fetch the Scala build dependencies` runs sbt's `update` and `compilers`
   tasks in the patched CPU tree. Loading the project compiles its build
   definition, so a patched `build.sbt` or `project/` source that does not
   compile fails here. The CPU itself is compiled in the gates, so a CPU source
   that does not compile is still their FAIL. The CPU project's libraries are
   downloaded on every run, and a gate that needs an artifact this step did not
   resolve still downloads it itself.

Both download steps share one deadline of 810 seconds. `Install sbt` starts it
and writes it under the job's temporary directory, and the fetch reads it. Each
step makes at most three attempts, 30 and then 60 seconds apart. An attempt is
killed at 240 seconds or at the deadline, whichever comes first, so a transfer
that stalls cannot hold the worker until its job timeout. The generator refuses
a worker whose two download steps are missing, out of order or not under that
shared deadline. It also refuses a worker whose timeout cannot hold the
deadline plus 600 seconds for the setup before it and the reporting after it.

Every failed attempt is retried alike: the steps never read the output to
decide what kind of failure it was. When the last attempt fails, the step
fails, and the worker and the aggregate report an ordinary failure. A download
failure is not reported as an infrastructure error with no verdict: deciding
that from sbt's log text proved unreliable, and #1072 tracks doing it from a
signal build output cannot imitate. A red `elaborate` lets
`Cancel late CI failures` stop the head's other workflows, so a re-run includes
any run that job stopped. Each worker uploads
`gate-logs-elaborate-<worker>-<sha>-attempt-<n>`, holding every download attempt's log and,
on a LiteX worker, every simulation's own log and `verdicts.tsv`. Each simulation log is
written through `sw/litex/litex_log.py`, so it carries no runner path.

## Issue closing on merge

Since `dev` became the default branch on 2026-08-22, a PR body carrying the
GitHub keyword form `Closes #N` closes Issue N when the PR merges into `dev`.
The PR template therefore carries separate `Closes #` and `Relates to #`
lines; its former `Closes/relates to: #` line was not a form GitHub reads, and
a body written that way leaves the Issue open.

A closed Issue is not a finished one. The project board's Done transition
still waits for the post-merge containment check that
[CONTRIBUTING.md](../../CONTRIBUTING.md) requires, run when the branch has
stopped moving; an Issue the merge closed whose card is not Done is in that
window. `scripts/check_merge_review_integrity.py` keeps reporting a merged PR
whose linked Issue is open, for bodies in a form GitHub does not read and for
the history before 2026-08-22, when every PR merged into a non-default branch
and the keyword never fired.

Containment reports the proof named beside each verdict.
Ancestry and linear replay prove historical inclusion.
Later reversions leave those historical verdicts unchanged.
The optional `--current-retention` arm separately assesses linear replay retention.
Its unsupported histories and unproved paths remain `UNKNOWN`.
The [containment contract](../../CONTRIBUTING.md#21-the-issue-to-merge-lane)
defines the bounded proofs and their exit codes.

## Local commands

Sharding is a hosted-runner scheduling detail. The no-option commands remain
complete serial local gates:

```sh
suite_logs=$(mktemp -d)
scripts/run_all_suites.sh "$suite_logs"
syn/yosys/run.sh
```

Useful read-only inspection commands are:

```sh
scripts/run_all_suites.sh --ci-pieces --shard 0/19 --list
scripts/run_all_suites.sh --ci-pieces --shard 18/19 --list   # continuous media-clock history
syn/yosys/run.sh --list
syn/yosys/run.sh --shard 0/4 --list
```

The tsn-gen field campaigns in `tb/verilator/tsn_fuzz/` read
`TSN_GEN_ROOT` (default `~/tsn-gen`). Check that tree out at the revision
the exhaustive workflow pins as `TSN_GEN_REV` before recording local
campaign evidence: the freshness gate compares each committed
`TEST_RESULTS.md` with a run at that revision, so a report regenerated
at another one is not the report the hosted gate judges.

The elaboration gates run locally against any interpreter that imports
LiteX; without one they skip and the verdict says so:

```sh
MILAN_LITEX_PYTHON=$HOME/litex-milan/venv/bin/python3 \
  python3 sw/builder/test_builder.py --require-elaboration
```

To compare the hosted legs with one unsharded run at a clean committed head,
record the reference and both legs outside the tree, then judge their union
against it:

```sh
out="$(mktemp -d)"
python3 scripts/ci_builder_legs.py run all --receipt "$out/ref.json" -- \
  python3 sw/builder/test_builder.py --require-elaboration --require-rv32
python3 scripts/ci_builder_legs.py run 0 --receipt "$out/leg-0.json" -- \
  python3 sw/builder/test_builder.py --require-elaboration --require-rv32
python3 scripts/ci_builder_legs.py run 1 --receipt "$out/leg-1.json" -- \
  python3 sw/builder/test_builder.py --require-elaboration --require-rv32
python3 scripts/ci_builder_legs.py union --workflow elaborate \
  --head "$(git rev-parse HEAD)" --tree "$(git rev-parse 'HEAD^{tree}')" \
  --reference "$out/ref.json" "$out/leg-0.json" "$out/leg-1.json"
```

For the documentation workflow's legs, run the same commands with
`--require-rv32` alone and judge them with `--workflow docs`.

The fast Yosys mode is diagnostic only:

```sh
syn/yosys/run.sh --mode elaborate --no-structural \
  --top milan_datapath --top KL_pp_shadow --top KL_gptp_shadow
```

The bare-metal firmware's host suites run locally as `firmware-unit` runs
them, and the TSN stack boundary as `firmware-boundary` and `firmware-verilator`
run it together. F4 fetches the pinned lwSRP and tsn-c-stack submodules and installs the pinned SDK before
the required RV32 control build and its `--self-test` mutation campaign.
The saved-state campaign remains a local `--self-test` addition, and the
tally listener's campaign uses `--mutants`
([the harness page](../../sw/firmware/gtest/README.md#run)):

```sh
python3 sw/firmware/gtest/tally_selftest.py --mutants
python3 sw/firmware/ctrl/test/test_ctrl_firmware.py --require-rv32 --self-test --lwsrp <lwSRP checkout>
python3 sw/firmware/ctrl/test/ctrl_boundary.py --require-rv32 --selftest
python3 sw/firmware/ctrl_nvm/test/test_ctrl_nvm.py --require-rv32 --self-test --jobs 16
python3 sw/firmware/gtest/fw_coverage.py --selftest
python3 sw/firmware/gtest/fw_coverage.py --check --lwsrp <lwSRP checkout> --jobs 16
```

The hosted control phases can also run separately:

```sh
python3 sw/firmware/ctrl/test/test_ctrl_firmware.py --require-rv32 --self-test --jobs 4 --shard 0/4
python3 sw/firmware/ctrl/test/test_ctrl_firmware.py --require-rv32 --self-test --jobs 4 --shard 1/4
python3 sw/firmware/ctrl/test/test_ctrl_firmware.py --require-rv32 --self-test --jobs 4 --shard 2/4
python3 sw/firmware/ctrl/test/test_ctrl_firmware.py --require-rv32 --self-test --jobs 4 --shard 3/4
python3 sw/firmware/ctrl/test/test_ctrl_firmware_shards.py
python3 scripts/ci_events.py --firmware-census
```

Run all four phases to reproduce the complete control gate.
Shard arguments cannot combine with coverage or mutation slicing.

The fast workflow derives `--jobs` from its visible CPU count, capped at four,
for lint, publication census, saved state and coverage. Python 3.12 reports the
host CPU count even inside a container with a smaller affinity set. Using
`nproc` and an explicit pool width preserves every check while bounding memory.

## Failure and cancellation semantics

A worker is not trusted merely because an aggregate job was able to download
something. Both aggregate jobs refuse evidence recorded for any tree but the
run's own (see [One authoritative SHA](#one-authoritative-sha)), compare
artifacts with the live repository inventory, and separately require every
worker result to be `success`. `verilator-suites` requires the
`verilator-preflight` result and its SHA record the same way, because the
workers no longer run the preflight self-tests themselves.

Workflow concurrency retains the PR number or branch ref.
Push/PR runs share the default category; newer updates replace older runs.
A force-push to a PR branch is the same `synchronize` event under the same PR
number, so it cancels the superseded run like any other push.
Schedule/dispatch runs share a separate physical category for each ref.
A newer physical run replaces an older physical run.
Pushes cannot cancel physical evidence without starting a replacement.
`ci_events.py` pins this separation and tests its removal.


Push validation on `dev` checks the actual merge result. It complements, but
does not replace, the explicit post-merge containment check required by
[CONTRIBUTING.md](../../CONTRIBUTING.md).

## Source-tool cache provenance

Verilator and Yosys cache keys include three provenance inputs.
The release version remains explicit in workflow environment variables.
An immutable source commit follows that version in each key.
The build verifies that commit before configuration or compilation.
The recipe digest covers every committed workflow definition.
Operating-system identity also separates these cached installations.
No fallback restores another version, source, or recipe.
The CI contract pins these complete cache keys.
Its controls remove each provenance input and require refusal.

Verilator v5.050 uses source commit `848d926ebd4addacacd294dc84e35d9d4ae8078c`.
Yosys v0.66 uses source commit `86f2ddebce7e98ce7cacc27e8a5c14cb53b51b51`.
These are Git object digests, verified after the release checkout.
A changed workflow invalidates the recipe digest automatically.
Cache hits still require the existing installed-version checks.

One key differs: the one of both `yosys-tool` jobs (#789, see
[One pinned Yosys](#one-pinned-yosys)). Its recipe digest is not of the workflow
files. It is the SHA-256 of the build's inputs in the generated tool job: the
workflow's `env` and `defaults`, the tool job's keys but those that only
schedule it, and every step up to and including the build as it runs, the
cache step's own key aside. `hashFiles` of the repository scripts those steps
run follows it, and the runner image label beside `runner.os` ends it. A
workflow edit that changes none of these leaves the key unchanged; an edit of
any of them changes it. The generated-graph comparison in `ci_events.py`
holds that key to the generator's output, and `ci_fast_tool_selftest.py` (run
by `ci_gate_workflows_selftest.py`) removes each input from it and requires a
refusal, and edits each input and requires a new key. In `rtl-fast`, `yosys-elaboration`, the census legs and
`split-cdc` restore the same key and refuse a miss. If the
tool job's cache save did not complete, re-run all of the workflow's jobs, not
only the failed ones: re-running the consumer alone cannot rebuild the tree.
