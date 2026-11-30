Closes #922, closes #720, closes #723, closes #838. Refs #1008.

This merges into dev-soft-core only after the lab-ready flip.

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

## #723: the runtime links with the pinned SDK

- `ctrl_image_runtime.py` takes `ctrl_build.RV32_FLAGS` less the firmware's own warning, `-std=`, `-D` and
  `-fstack-usage` flags, which third-party picolibc and compiler-rt sources are not written to.
- `sw/firmware/ctrl/test/check_rv32_flags.py` fails any builder there that spells its own RV32 target or
  stack-protector flag. A scope may differ only with a reason in its `REASONS` table, and a stale reason fails too.
- `tb/verilator/ctrl_service_budget/runtime_ssp.py`, the workaround that added the one flag, is retired.
  The CPU budget harness and the split boot simulation call the builder directly.

## #838: the command table is current, and a hosted job runs its checker

**The tool.** `scripts/ci_command_table_pins.py` lists, re-pins and drops digests through the table's own digest
function and serializer. Every pin on this branch was written by it.

**The refresh** (one commit), each entry reviewed:
- 74 stale rows re-pinned (35 when #838 was filed). Each pinned version was found in history by its digest, and no
  line added since adds an installation or network construct.
- The deleted `tb/verilator/render_setpoint/mutants.py` dropped.
- 14 executing scripts declared, with their reasons, and 3 command forms added.
- `exec`, `compile`, `bin` and `slice` censused. A censused builtin admits syntax only: the walker still counts an
  `exec` or `compile` call as runtime execution and requires the script's declaration.

**The walker, extended to what the tree runs (the owner's 22:30 decision).** Each change has its focus fixture:
- GitHub's default step shell, `bash --noprofile --norc -eo pipefail -c`, and `bash -e SCRIPT`.
- `make -n` and `make -np`. Under `-n` a `+` line still runs, and the walker had stripped a recipe line's `+`
  before reading it. It now keeps the prefix until the line runs.
- Makefile `export NAME...`, a blank inside a command-line value, `$(eval)` of a definition holding rules, and a
  definition used as a recipe of several lines.
- `unset 'name[key]'`, and `${!name[@]}`. Any other `${!...}` still refuses; `ci_inventory_nodes_selftest` plants
  `${!name}`.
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
  literal name;
- 5 needs-result environment names, the `${!...}` field, and one test operand.

**Measured in the CI image** (`ci_differential.py --run`, image `sha256:68331c79…`): 236 of 236 fixtures meet their
expectation. Against a baseline run in the same image before the change, every one of the 224 earlier fixtures
keeps its outcome. Each also keeps its exercised shapes, except the three builtin probes (now refused by the
declaration rule). The census holds 196 shapes, 11 more, each with its focus fixture.

**The hosted gate.** The docs workflow's `CI command-table gate` now runs five commands:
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
804 s. The legs are now dealt on each member's largest verdict-row time in the three runs since #1019:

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

| Worker | Hosted slowest since #1019, s | Adds (measured locally, host past its 96 CPUs) | Worst case, s |
|---|---:|---|---:|
| `docs-gates-0` | 653 | the mailbox and flag gates, about 10 s; the command-table gate, 2:34 wall (135 s CPU) | about 820 |
| `docs-gates-4` | 607 | the runner tests: 42 s at load 120, 435 s at load 155 | 1042 |
| `elaborate-gates-2` to `-4` | 1018, 720, 1372 | the LiteX re-deal (above) | 1051, 963, 1090 |

All stay under 1276 s. The hosted figures need a push to measure. No existing step's body changed;
`ci_gate_workflows.py --check` and `ci_events.py --check` hold each step whole.

## Validation

At head `916f68b03d6b61778763fdd88b1faaf11b50f226`, in a clean clone with submodules at another path than the lane, 35 of 35 gates exit 0.
They include:

- `ci_tool_inventory.py --check` (228 s there);
- `ci_differential.py --check` and its self-test;
- `ci_events.py --selftest`: 2441 contract items, 6222 arms;
- `ci_gate_workflows.py --check` and its self-test, which plants each LiteX union defect;
- `ci_events.py --check`, `act_ci.py --selftest` and `ci_scope.py --selftest`;
- the four inventory self-tests;
- every new gate and self-test, including `scripts/run_sim_pool_tests.sh`;
- the Python and shell idiom gates, and the hygiene, test-evidence, fail-fast and naming ratchets;
- `docs_check.py`, `check_doc_paths.py`, `check_doc_style.py` and `docs_inventory.py --check`;
- `gen_toc.py --check` and `check_em_dash.py --base 287bf06f`.

Each of the fourteen commits passes `ci_gate_workflows.py --check`, `ci_events.py --check` and
`docs_inventory.py --check`. The walker commit also passes the gated `ci_tool_inventory.py --check` at its own
tree.

Failing-first, per issue:

| Issue | At the base | At the head |
|---|---|---|
| #922 | no workflow ran the check | a planted hand edit fails the step by name |
| #720 | 16 of 17 arms; the recipe controls hang | 17 of 17 and 28 of 28; a planted inventory break fails three named runs; 1 s bounds fail as `NO VERDICT` |
| #723 | a 64-bit-modulo image fails to link on `__stack_chk_guard`; the flag gate fails on the builder | the image links |
| #838 | `--check` refuses a stale digest; no workflow runs it | `--check` rc 0 in the docs workflow; 236 of 236 fixtures in the image, every earlier verdict kept; a planted stale digest and a planted missing file fail the gate by name |
| #1008 | the LiteX leg with `test_soc_timing_cuts` took 804 s, `elaborate-gates-4` 1372 s | the slowest LiteX leg holds 524 s at its largest; the slowest worker projects at 1090 s |

Not run:

- any hosted job: this round pushes nothing;
- an act replay;
- the TSN stack boundary gate (`ctrl_boundary.py`), whose `OUTSIDE` table changed. A check of its builder rule
  passes; the hosted `firmware-boundary` job builds every firmware leg and judges it.
