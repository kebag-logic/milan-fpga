Closes #922. Closes #720. Closes #723. Closes #838. Relates to #1008.

The keywords close the issues only when the change reaches the default branch; this pull request targets
`dev-soft-core`.

Four gaps, each closed in its own commit series, and the next #1008 jobs measured. Every new gate runs in the
`docs-check` workflow, on every pull request, documentation-only ones included.

## #922: the mailbox contract is checked in hosted CI

- No workflow ran `sw/mailbox/gen_mailbox.py --check`.
  The new `Mailbox contract freshness gate` step runs `--check --crosscheck` and `--selftest`.
- Planted: a hand edit of `docs/reference/MAILBOX_CONTRACT.md` fails the step by name.
  Removing the step from the generated workflow fails `ci_events.py --check` and `ci_gate_workflows.py --check`.

## #720: the milan_dp runner tests run, and no control hangs

The hang had two causes, found by stopping one recipe control and reading its process tree:

1. **The Makefile.** It read its AX 1x1 clock recipe as `../nvm_capture_cpu/recipe.py`, relative to the
   directory make runs in. The fixture's copy runs elsewhere, so make stopped while parsing. The path is now
   `$(CURDIR)/../nvm_capture_cpu/recipe.py`, as the Makefile's other parse-time paths are.
2. **The test.** `Scenario.next_start()` read the announcement FIFO, which the test holds open itself, so it
   never saw end-of-file. A runner that exited before starting a leg left it waiting forever.
   It now waits on the runner's pidfd too, and fails by name with the runner's status and stderr.
   This needs no clock.

The fixture had also drifted from the recipe since `fccea295da` split `run` into sub-make phases:

- It now runs the recipe with `MAKE=true`. The prefix suites and builds become no-ops; the runner line and
  `render_mutants.py` line run unchanged.
- It reads the prerequisites once, without running a sub-make. The old query, which did, took 41 s per control.
- `LEGACY_LEGS` gains the three legs the recipe added: `sidmove` and `sidmove8` (processor #202), and `split` (#665).

`scripts/run_sim_pool_tests.sh` is the gate, on `docs-gates-4`:

- It runs `test_sim_pool.py` once, then each of the 28 controls in a process of its own.
- Each run has a bound (1800 s and 300 s). One that reaches it fails as `NO VERDICT`, naming the test or control.
- The bound lives in the driver, as `run_all_suites.sh`'s per-suite bound does. A host deadline inside a suite
  file would count against the wall-clock ratchet of `measure_test_evidence.py`.
- The bound's SIGTERM ends a run through the test's own cleanup (`sim_pool_fixture.end_on_sigterm`). The runner,
  and every leg in a session of its own, ends and is reaped before the test exits. Before this, a planted
  hung leg left `make`, `sim_pool.py` and the leg running after the bound; now none survive. A teardown holds
  SIGTERM until it is done, and the driver kills a run still alive 30 s after its bound (`timeout -k 30`).
- **The job's `SIM_JOBS` reaches no runner or make the tests start.** Every docs worker's generated
  `Set CPU-derived job budgets` step exports `SIM_JOBS=min(cpus, 4)` for the job's own pools. The milan_dp recipe
  reads the same name as `sim_pool.py`'s #517 ceiling of two and refuses 4, so at `afea16b0` the step failed 15 of
  29 runs hosted.
  - **Decision:** the recipe is not meant to run under the CI's budget. Hosted CI runs milan_dp's cases through
    `scripts/ci_make_cases.py --jobs min(2, cpus)`, never through `make run`, and #517's refusal stays loud.
  - So the tests control their own environment: `sim_pool_fixture.INHERITED` drops `SIM_JOBS` with make's state.
  - The new arm `arm_an_inherited_sim_jobs_reaches_no_runner` plants `SIM_JOBS=4` and requires the default two
    workers. It also shows that the plant reaches make when nothing drops it.
  - The shared harness moved to `tb/verilator/milan_dp/sim_pool_fixture.py`, so `test_sim_pool.py` is no longer
    at the 1000-line module limit.
- The driver takes no argument: any argument gets a usage line and exit 2, instead of running all 29 runs.

## #723: the runtime links with the pinned SDK

- `ctrl_build.RV32_FLAGS` is now `RV32_CODE_FLAGS` (the target and code generation) followed by the firmware's own
  macros, standard, warnings and stack report. Its value is unchanged, byte for byte.
- `ctrl_image_runtime.py` takes `RV32_CODE_FLAGS` whole; no filter remains. Its compile commands are the same bytes
  as before.
- `sw/firmware/ctrl/test/check_rv32_flags.py` holds every RV32 compile in that directory to `ctrl_build`'s flags.
  It reads the source and runs nothing, `ctrl_build.py` included, and has five rules:
  - **WHERE.** A `-c` or `-S` literal is an element of a command display. Appended to a list, or held in a named
    constant, it fails.
  - **SOURCE.** A command outside a `COMPILES` scope stars `RV32_CODE_FLAGS`, `RV32_FLAGS` or `SPLIT_RV32_FLAGS`
    by bare name, imported from `ctrl_build`. Every other starred part is code the gate reads: a function of the
    directory, `fw_rv32.includes` (whose body it also reads), or a name bound from nothing outside the directory.
  - **REBOUND.** Binding one of those names elsewhere fails: assignment, a second import, `import ... as`, a `def`,
    an attribute store.
  - **FLAGS.** A flag literal needs a `STATED` entry giving the exact flags and the reason; a changed set fails as
    `DIFFERS`. That covers `-m…` and `-f…` of any case, `-O…` (`-Ofast` too), `-U…`, `-specs=` and `--param`, each
    alone or inside a literal of flags split later.
  - **SPLIT.** `RV32_FLAGS` adds no code-generation flag outside `RV32_CODE_FLAGS` but `-fstack-usage`.
- Stale entries fail. The self-test plants 35 defects, every reviewer plant of rounds 1 and 2 among them, and 4
  controls.
- The gate's stated limits:
  - `-D` macros select a source's configuration and are not held;
  - a flag assembled at run time from parts no literal spells;
  - code outside the directory beyond `fw_rv32.includes`;
  - a compile inside a stated scope, which its reviewed reason answers for;
  - a command run through a shell, which `check_py_idiom.py` refuses.

  The `-D` line needs a public decision on #723 to discharge R976-2's reading.
- `tb/verilator/ctrl_service_budget/runtime_ssp.py`, the workaround that added the one flag, is retired.
  The CPU budget harness and the split boot simulation call the builder directly.

## #838: the command table is current, and a hosted job runs its checker

**The tool.** `scripts/ci_command_table_pins.py` lists, re-pins, drops, declares and gives reasons through the
table's own digest
function and serializer. Every pin on this branch was written by it.

**The refresh** (one commit), each entry reviewed:
- 74 stale rows re-pinned (35 when #838 was filed). Each pinned version was found in history by its digest, and no
  line added since adds an installation or network construct.
- The deleted `tb/verilator/render_setpoint/mutants.py` dropped.
- 14 executing scripts declared, with their reasons, and 3 command forms added.
- Those forms cite `../../../configs/generated/<shape>/gen/adp_shape_defaults.svh`, relative to
  `tb/verilator/milan_dp/`. The docs workflow's `Entity shape gate` resolved them from `ci/image/` and failed
  (`docs-check` red at `916f68b0`). `scripts/shape_consumer_inventory.py` now classifies the three by its own
  rule: a recorded command form, whose per-config copy arm D holds. An unclassified planted form still fails.
- `exec`, `compile`, `bin` and `slice` censused. A censused builtin admits syntax only: the walker still counts an
  `exec` or `compile` call as runtime execution and requires the script's declaration.

**The walker, extended to what the tree runs (required by #838 acceptance 1: `--check` could not pass on the tree
without it).** Each change has its focus fixture:
- GitHub's default step shell, `bash --noprofile --norc -eo pipefail -c`, and `bash -e SCRIPT`.
- `make -n` and `make -np`. Under `-n` a `+` line still runs, and the walker had stripped a recipe line's `+`
  before reading it. It now keeps the prefix until the line runs. The decision is made for each expanded line,
  so a definition's own `+` line runs too (`make-dry-run-recipe-lines`).
- Makefile `export NAME...`, a blank inside a command-line value, `$(eval)` of a definition holding rules, and a
  definition used as a recipe of several lines.
- `unset 'name[key]'`, and `${!name[@]}`. Any other `${!...}` still refuses; `ci_inventory_nodes_selftest` plants
  `${!name}`. An element of a sensitive name needs the name's exact use, since element 0 of a scalar is the
  scalar: `unset 'PATH[0]'`, `'IFS[0]'` and `'BASH_ENV[0]'` refuse (three refusing fixtures).
  A subscript that could run a command refuses too. Bash expands an associative key once, so a substitution
  there runs; it evaluates an indexed key arithmetically, so anything but digits may. The tree's own form,
  `unset 'asked[$t]'` on an associative array, stays resolved. That is four fixtures, three of them refusing.
- `normalize` now also rewrites the checkout path in an assigned or quoted value (`-GNAME="<checkout>/f"`). Before
  this, such a form pinned the host's checkout location into the table. A clean-clone sweep caught it before
  commit, and no commit holds such a path.
- The data builtins `read`, `unset` and `shift` moved to `scripts/ci_shell_builtins.py`. This keeps
  `ci_shell_walk.py` under the 1000-line module limit. The new module is in `BOUND` and in the image recipe.

**The rest of the drift since October**, which the walker reached once it could walk the whole tree:
- 26 declared scripts (one, `prepare_parser.py`, an installer with no image tool);
- 28 built test-binary rows and 219 command forms, most of them `verilator` builds;
- 2 inline programs and 3 exact uses;
- `__import__`, beside `eval`, `exec` and `compile`: `test_suite_cancellation.py` imports one module by its
  literal name. Each of the three rows whose script runs one of them now states that execution and why it is
  safe. The rows are `endstation_builder.py`'s `exec`, `test_suite_cancellation.py`'s `__import__` and
  `test_builder.py`'s `eval`, each written with the pins tool's new `--reason PATH TEXT`;
- 5 needs-result environment names, the `${!...}` field, and one test operand.

**Measured in the CI image** (`ci_differential.py --run`, image `sha256:68331c79…`): 244 of 244 fixtures meet their
expectation. Against a baseline run in the same image before the change, every one of the 224 earlier fixtures
keeps its outcome. Each also keeps its exercised shapes, except the three builtin probes (now refused by the
declaration rule). The census holds 196 shapes, 11 more, each with its focus fixture.

**The hosted gate.** The docs workflow's `CI command-table gate` runs after `CI scheduling and evidence
controls`, behind the generator's inventory fetch of `tsn-c-stack`. The walk reads every suite Makefile, and
`tb/verilator/mbx/Makefile` names that submodule's sources. The generator now lists `ci_tool_inventory.py` as an
inventory reader, so it refuses the step before that fetch. The step runs five commands:
- `prepare_parser.py`, which fetches the pinned shfmt;
- `ci_tool_inventory.py --check` (rc 0; 135 s of CPU locally);
- `ci_differential.py --check`, which refuses a walker change no image run measured;
- `ci_command_table_pins.py --list` and its `--selftest`.

A planted stale digest and a planted missing file each fail it by name. `tool-inventory.json` is regenerated, and
it adds and removes no tool request.

## #1008: the LiteX legs re-dealt; the rest measured

At heads containing #1019 (`receipts/1008/`), these jobs exceeded the 1276 s bound: `firmware-verilator` 1452 s,
`elaborate-gates-4` 1372 s, `elaborate-gates-1` 1446 s, and the rtl-full shards 3/27 and 24 to 26/27.

**Done: the elaborate LiteX legs.** `scripts/ci_litex_legs.py` dealt its legs on October figures, when
`test_soc_timing_cuts` took 240 s. It now takes up to 474 s, and the leg holding it with `test_ctrl_memory` took
804 s. The legs are now dealt on `SECONDS`, each member's largest verdict-row time in the three runs since #1019.
`LARGEST`, which bounds the legs and every projection, keeps each member's largest over every cited run, October's
and these. The policy page's rule is that a later figure may raise a member's entry and never lower one, and that
rule is kept. Only `test_ctrl_memory` rises, 284 to 330. The page now states #1008's reason for re-dealing legs that
still fitted, and recomputes its figures: legs of 550, 549 and 666 s at `LARGEST`, against `LEG_BUDGET` 926;
cold projections of 1724, 1723 and 1840 s:

| Leg | Members | Seconds | Worker's slowest projected window |
|---|---|---:|---:|
| 0 | `test_soc_timing_cuts` and the three shortest | 500 | 1051 s |
| 1 | `test_gptp_tx_timestamp`, `test_cpu_memory_port_cdc` | 506 | 963 s |
| 2 | `test_ctrl_memory`, `test_retained_cdc_storage` | 524 | 1090 s (was 1372 s measured) |

Each window is the measured window less the old leg plus the new leg's largest seconds, so it carries the measured
Verilator rebuild (`receipts/1008/litex-redeal-projection.txt`). The members, the runner and the union judge are
unchanged, so each simulation's verdict is the same. The judge refuses unless every simulation ran once, in its
leg, and passed. The generated workflows do not change.

**Not done:**
- **A Verilator tool job, as `yosys-tool`.** It would serve `firmware-verilator`, whose miss rebuild is 360 s, and
  the LiteX workers. It means generalising the generator and its 656-line self-test.
- **A split of builder leg 1 of `elaborate`.** It needs a per-gate local measurement first.
- **The rtl-full shards.**

The Verilator shards' netlist owner could take Yosys from rtl-full's `yosys-tool` artifact. But `needs:` applies to
the whole matrix, so every shard would wait for that build on a miss. That trades the workflow's wall time for job
windows, which is the owner's call.

## Cost

| Worker | Hosted slowest since #1019, s | Adds (largest local figure) | Worst case, s |
|---|---:|---|---:|
| `docs-gates-0` | 653 | the mailbox and flag gates, about 10 s; the command-table walk, 208 s | about 871 |
| `docs-gates-4` | 607 | the runner tests: 36 to 42 s, 435 s on a host loaded to 155 on 96 CPUs | 1042 |
| `elaborate-gates-2` to `-4` | 1018, 720, 1372 | the LiteX re-deal (above) | 1051, 963, 1090 |

Hosted at `afea16b0` (run 46367457288, read by both reviews): `docs-gates-0` took 624 s with its three new steps,
and `elaborate-gates-4` 778 s on the re-dealt legs, against 1372 s before.
All stay under 1276 s. On the policy page's own projection basis, `docs-gates-0` and `docs-gates-4` project at 956
and 1314 s. The page says so, and it names `docs-gates-4` as the docs workflow's slowest worker at that worst
local figure, 38 s over #998's 1276 s, which stays open on #1008. The hosted figures need a push to measure. No existing step's body changed;
`ci_gate_workflows.py --check` and `ci_events.py --check` hold each step whole.

## Validation

At head `663a73cba42771d7718c2cdf9d353bd13e894a99`:

- **The generated docs workflow's seven gate jobs, replayed as the hosted runner runs them.** Each job ran in a
  fresh clone without submodules; its steps fetch what they need. Each step's `GITHUB_ENV` and `GITHUB_PATH` writes
  reach the later steps, so the budget step's `SIM_JOBS=4` is in force.
  - 75 of 75 run steps give rc 0. Among them are `Datapath leg runner tests`, the bare-metal, idiom, entity-shape,
    mailbox, flag and command-table gates, and both end-station builder legs.
  - Skipped: the `uses:` actions, the `if:` evidence recorders, and the sudo and shared-SDK installs, whose
    host-installed pinned tools are used instead.
  - `PIP_CONSTRAINT` is dropped: it pins the runner's CPython 3.12 wheels, and the host's Python is 3.14.
  - The earlier round's sweep read the template and never applied `GITHUB_ENV`, which is how the `SIM_JOBS`
    defect reached the hosted run. This replay caught one more defect before commit: the bare-metal gate's `/proc`
    allowances did not follow the moved harness.
- **Self-tests no docs step runs:** `ci_events.py --selftest` (2441 items, 6222 arms), `ci_differential_selftest.py`,
  `ci_gate_workflows_selftest.py`, `ci_litex_legs_selftest.py`, `ci_scope.py`, `ci_fast_legs_selftest.py`, the four
  inventory self-tests, the flag gate's and `gen_mailbox.py`'s self-tests and the stack pin proof all pass.
- **In the CI image:** 244 of 244 differential fixtures meet their expectation.
- **Each of the four commits since `afea16b0`** passes, at its own tree with every submodule:
  - the workflow and event contracts and the documentation inventory;
  - the digest list and the gated `ci_tool_inventory.py --check`;
  - the flag gate and the documentation-style, Python-idiom and bare-metal gates.
- **The reviews' own probes**, re-run at the head:
  - The `SIM_JOBS=4` reproduction now passes; at `afea16b0` it failed as hosted did.
  - Every flag-gate plant of both reviews is caught but the shell-string compile, which `check_py_idiom.py`
    refuses.
  - Every `unset` subscript-expansion fixture is refused.
  - The bound probe leaves no survivor.
  - Each of the flag gate's 16 rules, disabled in turn, fails its self-test.
  - Round 1's probes give their recorded results.

Failing-first, per issue:

| Issue | At the base | At the head |
|---|---|---|
| #922 | no workflow ran the check | a planted hand edit fails the step by name |
| #720 | 16 of 17 arms; the recipe controls hang; under the job's `SIM_JOBS=4`, 15 of 29 runs fail | 18 of 18 and 28 of 28, with or without `SIM_JOBS=4`; a planted inventory break fails three named runs; 1 s bounds fail as `NO VERDICT` |
| #723 | a 64-bit-modulo image fails to link on `__stack_chk_guard`; derived, filtered, `-fPIC`, `-Ofast`, split-string, re-imported and appended-`-c` builders pass the flag gate | the image links; every reviewer plant but the shell string, which `check_py_idiom.py` refuses, fails the gate by name |
| #838 | `--check` refuses a stale digest; no workflow runs it | `--check` rc 0 in the docs workflow; 244 of 244 fixtures in the image, every earlier verdict kept; a planted stale digest and a planted missing file fail the gate by name |
| #1008 | the LiteX leg with `test_soc_timing_cuts` took 804 s, `elaborate-gates-4` 1372 s | the slowest LiteX leg holds 524 s dealt, 666 s at `LARGEST`; the slowest worker projects at 1090 s |

Not run:

- a hosted run at this head; this lane pushes nothing. At `afea16b0`, docs run 46367457288: `docs-gates-0` passed,
  with the mailbox, flag and command-table steps executed; `docs-gates-4` failed at `Datapath leg runner tests`
  (the `SIM_JOBS` defect above); the other workflows were cancelled by fail-fast;
- a plant on a branch, hosted or replicated. Every plant has failed its step's command by name, locally only, and
  no public decision accepts local plants (#922's test branch, #720 acceptance 3). That needs a push of a test
  branch per plant, or the decision;
- an act replay;
- the TSN stack boundary gate (`ctrl_boundary.py`), whose `OUTSIDE` table changed. A check of its builder rule
  passes; the hosted `firmware-boundary` job builds every firmware leg and judges it.
