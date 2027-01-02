# Testing & verification - the complete map

Every layer of verification in this repo, what it proves, and the exact
command to run it. This page is the map; the per-layer detail stays next to
the tests ([`tb/verilator/README.md`](../../tb/verilator/README.md),
[SIMULATION.md](SIMULATION.md), [RUNNING_TESTS.md](RUNNING_TESTS.md)) and the
current protocol-level verdict is the
[Milan v1.2 audit](MILAN_V12_AUDIT_2026-08-16.md).

> **Suite counts in prose go stale.** Never trust a number in a doc: the
> authoritative harness count is the directory listing (`ls tb/verilator/`,
> one dir per suite) and the authoritative synthesis-top count is the `tops`
> array in [`syn/yosys/run.sh`](../../syn/yosys/run.sh). If a doc and the tree disagree, the tree wins.

> ### The capability boundary this page is now written against (2026-08-16)
>
> This repository's own IEEE 1722.1 / SRP control plane — the AECP/AEM engine,
> the ACMP talker and listener, the ADP advertiser and parser, the lwSRP
> applicant — was **deleted**. The control plane is the `protocol-processor`
> submodule, wrapped by [`hdl/milan/KL_pp_shadow.sv`](../../hdl/milan/KL_pp_shadow.sv)
> and instantiated **unconditionally** by
> [`hdl/milan/milan_datapath.sv`](../../hdl/milan/milan_datapath.sv). No
> parameter, no fallback, no shadow arm.
>
> **ADP, ACMP, SRP and AECP are testable against the processor.** The AECP uCPU
> serves the command inventory in
> [`tests/steps/aecp_engine_steps.py`](../../tests/steps/aecp_engine_steps.py),
> including `READ_DESCRIPTOR` and `GET_COUNTERS`. Unsupported commands receive
> a conformant `NOT_IMPLEMENTED` response. `IDENTIFY_NOTIFICATION` (0x0026)
> arriving as a command receives `BAD_ARGUMENTS` per IEEE 1722.1 Section 7.4.39.2. A
> command for another entity and an AECP response arriving as input are silently
> refused, freed and counted.
>
> `GET_COUNTERS` serves every declared Stream Output with the Milan Table 5.17
> mask and compact five-counter layout. The block and integration suites grade
> STREAM_START, STREAM_STOP, MEDIA_RESET, TIMESTAMP_UNCERTAIN and FRAMES_TX,
> including wrap, reset-on-start, per-index isolation and missing-index refusal.
> Counter dirty pulses feed the root's lossless descriptor arbiter and the
> processor limits unsolicited `GET_COUNTERS` to at most one push per
> descriptor per second. The same integration suite grades the remaining
> Table 5.22 triggers and the departing-controller monitor. Root IDENTIFY and
> saved-state persistence of the names and channel maps remain open.
>
> Verification is split deliberately. The processor's `pp_top` suite grades
> the AECP response path, the root `milan_dp` suite grades the counter sources
> through the wire response for all supported shapes, `tkdiag` grades the
> counter arithmetic, and the BDD suite grades the standards-facing contract.
> The full Verilator sweep and BDD suite run in CI.
>
> **Descriptor enumeration is reachable once the descriptor image is in DRAM.**
> The end-station builder emits `aem_desc.bin`, `aem_desc.json`, and
> `aem_desc.map`; the tracked board flow packages the paired artifacts and runs
> the bare-metal firmware verifies and copies before enabling the entity. If a
> custom integration skips that
> step, every `READ_DESCRIPTOR` answers `BAD_ARGUMENTS` because the configuration
> range check runs before the locate and an invalid image reports
> `configurations_count` = 0.
> Use the two error statuses as a discriminator: `BAD_ARGUMENTS` to every read
> means no image (or a corrupt one), `NO_SUCH_DESCRIPTOR` means the image is
> loaded and that descriptor is genuinely absent. Milan Delta 7
> `ACQUIRE_ENTITY` is graded for `NOT_SUPPORTED`, a zero `owner_id`, and the
> command-specific response length.

Machine-checked status rows are defined by the
[Milan feature status ledger](../reference/MILAN_FEATURE_STATUS.md):

<!-- milan-feature-status:start -->
| Feature ID | Status | Canonical value |
|---|---|---|
| `aem.served-command-set` | `implemented` | - |
| `aem.acquire-entity-refusal` | `not-supported` | - |
| `aem.mandatory-missing-set` | `implemented` | - |
| `stream-input.start-stop` | `implemented` | - |
| `stream-input.stopped-crf-observation` | `implemented` | - |
| `stream-format.set` | `implemented` | - |
| `stream-info.set-acc-lat` | `implemented` | - |
| `crf.media-clock-consumption` | `implemented` | - |
| `state.nonvolatile-persistence` | `partial` | - |
| `notifications.change-events` | `implemented` | - |
| `verification.long-gate-policy` | `implemented` | `local-required, remote-required` |
<!-- milan-feature-status:end -->

The local full Verilator and Yosys portability sweeps are mandatory validation
evidence. The `dev merge bar` ruleset also requires their stable GitHub
aggregate contexts; neither copy substitutes for the other. Issue #97 owns the
response-boundary and stopped CRF observation gaps that keep START/STOP partial.

## Contents

- **[Which layer do I run?](#which-layer-do-i-run)** -- Start here: a flowchart keyed on *what you changed*, answering "what is the cheapest thing that would catch me being wrong". The point it makes is the one-way door at the bottom: timing, PHY and switch interop cannot be simulated here, so exhaust the free layers first.
- **[0. Prerequisites](#0-prerequisites)** -- What each layer needs before it will run, including the two that bite: the Verilator floor of 5.050 (see Section 7 for why) and the three submodules the harnesses read, initialised by one command (`third_party/verilog-axis`, `protocol-processor`, `gptp-processor`).
- **[1. Verilator RTL harnesses - tb/verilator/ (the live regression)](#1-verilator-rtl-harnesses---tbverilator-the-live-regression)** -- The main regression layer: the one-line sweep, the generated module↔spec↔test coverage map with its ⚪ untested list, the tsn_fuzz field-validation campaign (AAF only since 2026-08-13), and the per-suite table -- reconciled against the tree on 2026-08-13, when it **shrank** by the thirteen suites deleted with the control-plane RTL, with the standing reminder that `ls tb/verilator/` is the authority, not the table.
- **[2. LiteX integration checks - sw/litex/test_\*.py](#2-litex-integration-checks---swlitextest_py)** -- Focused checks for the protocol-processor memory bridges and boot/freeze behavior retained by the bare-metal SoC.
- **[3. SoC-level simulation - sw/litex/milan_sim.py](#3-soc-level-simulation---swlitexmilan_simpy)** -- Booting the real BIOS on the softcore over Verilator to prove the CPU⇄CSR path end to end -- the M-A2 `"MILN"` read, in simulation, before any board exists.
- **[4. Device-portability check - syn/yosys/](#4-device-portability-check---synyosys)** -- sv2v + Yosys over every top, proving synthesizability off-Xilinx (not behaviour, not timing). Also the two structural reports `run.sh` prints: the tied-off-input inventory and the observer-purity check that taps must never drive the streams they observe.
- **[4b. RTL lint - scripts/lint_rtl.py (the ratcheted gate)](#4b-rtl-lint---scriptslint_rtlpy-the-ratcheted-gate)** -- Verilator `--lint-only` over all 82 modules in `hdl/` for the price of a cache restore, why Verible was not worth a second toolchain (155 of the opening 188 findings were width warnings it cannot compute), and the split that keeps it honest: a per-directory ratchet grandfathers today's backlog and prints it in full, while a malformed `lint_off` or a module that will not elaborate fails outright.
- **[5. Legacy / auxiliary testbenches](#5-legacy--auxiliary-testbenches)** -- What still lives under [`tb/utests`](../../tb/utests), [`tb/itests`](../../tb/itests) and the Questa packet-generator library, why none of it gates anything, and the rule when they disagree with a Verilator suite: trust the Verilator suite.
- **[6. On-silicon validation](#6-on-silicon-validation)** -- The mandatory post-flash step: simulation cannot prove board clocking, PHY pins, external-wire behavior, or the physical audio path. Then the bring-up order and where silicon measurements get logged.
- **[6c. Controller-side validation -- la_avdecc and Hive](#6c-controller-side-validation----la_avdecc-and-hive)** -- The standing rule that every round validates with BOTH la_avdecc and Hive, and why our own tools cannot substitute: how to run the counters probe and read its CLEAN/DIRTY verdict, where the example controllers live, the feature-define ABI trap that SIGSEGVs at run time, and the Hive compile option that makes malformed responses look like a pass.
- **[6b. Bench evidence retention](#6b-bench-evidence-retention)** -- The current rule for retaining UART, external-wire and JTAG/CSR evidence across the bench hosts (build box, Ubuntu server, controller bench host) without depending on removed target-side campaign machinery.
- **[6d. Unattended campaign vehicle](#6d-unattended-campaign-vehicle)** -- What stands in place of the removed campaign runner: the UART grader per flash, the desk half of the torture campaign, and the two issues that own the bench and power-cut lanes.
- **[7. Known gaps (kept honest)](#7-known-gaps-kept-honest)** -- The current CI boundary, including public IDENTIFY, persistence, commands outside the served inventory and the supported Verilator version.
- **[Policy](#policy)** -- The two standing rules in three sentences: a DUT change ships with its harness update in the same commit, and a module is not done until it appears in layer 1 (and layer 4 unless vendor-gated).

## Which layer do I run?

*I changed X — what is the cheapest thing that would catch me being wrong?*
Every layer below proves something the layer above it cannot. Deliberately no
counts here (see the warning above); the tree is authoritative for those.

```mermaid
flowchart TB
    Q{"What did I change?"}
    Q -->|"RTL inside one module"| V["Section 1 Verilator harness for that suite<br/>cd tb/verilator/&lt;suite&gt; && make"]
    Q -->|"RTL crossing the LiteX boundary"| DP["Section 1 milan_dp<br/>drives the whole milan_datapath wrapper"]
    Q -->|"a wire format or a PDU field"| FZ["Section 1.0 tsn_fuzz<br/>spec-modelled frames against the real RTL"]
    Q -->|"a CSR address or bit"| CSRT["Section 1 csr suite + the register map"]
    Q -->|"protocol-memory or boot/freeze integration"| MG["Section 2 LiteX integration checks<br/>sw/litex/test_*.py"]
    Q -->|"SoC wiring / a new peripheral"| SOC["Section 3 SoC-level sim<br/>sw/litex/milan_sim.py"]
    Q -->|"anything vendor-primitive-shaped"| YS["Section 4 yosys portability check<br/>syn/yosys/run.sh"]
    Q -->|"a protocol state machine"| BDD["BDD conformance suite<br/>cd tests && behave -f plain"]
    Q -->|"a build parameter or a config"| BLD["builder gates<br/>sw/builder/test_builder.py"]
    Q -->|"timing, the PHY, or the switch"| SIL["Section 6 on-silicon validation<br/>the only layer that can prove it"]

    V --> MTX["coverage: docs/traceability<br/>module ↔ spec ↔ test matrix"]
    DP --> MTX
    FZ --> MTX

    classDef sim fill:#E8F5E9,stroke:#2E7D32
    classDef tools fill:#E3F2FD,stroke:#1565C0
    classDef silc fill:#FFF3E0,stroke:#EF6C00
    classDef meta fill:#F3E5F5,stroke:#6A1B9A
    class V,DP,FZ,CSRT sim
    class MG,SOC,YS,BDD,BLD tools
    class SIL silc
    class MTX meta
```

**The one-way door is the bottom branch.** Timing closure, PHY behaviour and
switch interop cannot be simulated here — everything above is free and fast,
and silicon time is neither, so exhaust the cheap layers first. The coverage
map that says whether a module has any of these at all is
[`docs/traceability/MODULE_MATRIX.md`](../traceability/MODULE_MATRIX.md), and it
is generated (Section 0.1).

## 0. Prerequisites

| Layer | Needs |
|---|---|
| Verilator harnesses | `verilator >= 5.050`, a C++17 compiler, and `git submodule update --init third_party/verilog-axis protocol-processor gptp-processor`. Suites that elaborate Forencich cores read `third_party/verilog-axis`; `pp_shadow` and `milan_dp` elaborate the processor through `milan_datapath`; `gptp_ab`, `gptp_plane`, `gptp_shadow`, `gptp_tables` and `tsn_fuzz` elaborate the gPTP processor, and both `milan_datapath` suites parse its sources even with the fabric gPTP plane off. No vendor tools are required |
| Yosys portability | `yosys` + [`sv2v`](https://github.com/zachjs/sv2v) on `PATH` + the same three submodules |
| LiteX / SoC elaboration | a LiteX Python environment ([Section 7 of ../litex/LITEX_SOC.md](../litex/LITEX_SOC.md#7-reproducibility---versions)) |
| Legacy utests/itests | Vivado (xsim); [`tb/avtp_packet_gen_sv`](../../tb/avtp_packet_gen_sv) needs Modelsim/Questa |

## 1. Verilator RTL harnesses - `tb/verilator/` (the live regression)

Self-checking, exit `0` = PASS:

```sh
VERILATOR_JOBS=4 scripts/run_all_suites.sh /tmp/suite-logs
```

Per-suite DUT/what-it-proves table: [`tb/verilator/README.md`](../../tb/verilator/README.md).
The directory inventory includes one environment-dependent measurement exception.
[`nvm_capture_cpu`](../../tb/verilator/nvm_capture_cpu/README.md) runs outside local and hosted sweeps.
It requires the product LiteX tree, CPU netlist and pinned RV32 SDK.
Its README provides measurement commands and the complete receipt.

Where `ccache` is installed, the sweep sets `OBJCACHE=ccache` unless the caller set `OBJCACHE`.
Mutant rebuilds then reuse the Verilator runtime and testbench objects.
Verilator writes each source's path into the model's C++, so a mutant staged at a random path misses in every run.
Every mutation driver therefore stages through [`scripts/mutant_stage.py`](../../scripts/mutant_stage.py).
Its directory is `$TMPDIR/milan-mutant-stage-<uid>/<prefix><slot>`, with `$TMPDIR` resolved, the same from any checkout and in every run.
The three in-tree `milan_dp` drivers, `split_mutants.py`, `srptx_mutants.py` and `query_seam_plants.py`, use `tb/verilator/milan_dp/<prefix><slot>` instead, stable within one checkout.
The stage root is used only when it is a real directory owned by the user, not a link, and writable by nobody else.
Its parent must be the user's or root's, and sticky if others may write it; otherwise the driver names the reason and stages at a random private path.
A slot's lock is the slot directory itself, so every caller naming one directory, by any path or as any user, meets the same lock.
A held slot is never emptied or reused, another user's slot is never touched, and a slot is emptied when taken.
With every slot held a driver stages at a random path.
A later run's mutant models are then answered by the warm cache; the mutants and their verdicts are unchanged.
Run `python3 scripts/mutant_stage.py --selftest` to see the slot, lock-domain, root-proof, cleanup and fallback controls.
A harness that touches internal signals lists exactly those in its suite's `probes.vlt`.
`--public-flat-rw` makes every signal public, which disables most of Verilator's optimisation.
A signal missing from `probes.vlt` still compiles, so list every `rootp->` name the harness uses.
Use `probes.vlt` only where no simulated module has an input port with a default value.
Once such a port is optimised, Verilator 5.050 initialises the connected net to the default.
That overwrites a top-level input the harness set before its first `eval()`.
`--public-flat-rw` prevents it, so `follow_ring` and `media_phase` keep that flag.

Per-suite deadlines follow the [workflow policy table](CI_WORKFLOWS.md#exhaustive-validation).
[The #673 ruling](https://github.com/kebag-logic/milan-fpga/issues/673#issuecomment-6015726285) records the current increases.
The default sweep excludes `milan_dp_gptp` and `nvm_capture_cpu`.
The separate physical job permits 10800 seconds, including compilation.
Its workflow job permits 210 minutes, including toolchain setup.
Both target a four-core `ubuntu-24.04` hosted worker.
These are operational deadlines, pending completed hosted physical evidence.

The earlier hosted run expired at 2400 seconds.
The reference machine needed approximately 2080 simulation seconds.
That machine has an AMD EPYC 9554P, with 128 logical CPUs.
Hosted slowdown therefore exceeded approximately 1.15; that run bounded it from below only.
Completed hosted nightly runs of that scenario later measured a slowdown of up to 1.58.
Four-core affinity and background load underpin the new local measurements.
See the suite's [measurement and phase rationale](../../tb/verilator/milan_dp/README.md#ax7101-1x1-eight-channel-gptp-physical-rate-run).

Every physical transition and original timer remains exercised.
Five missed Pdelay intervals, recovery, and reset require physical seconds.
The scenario spans 17.693807440 simulated seconds over 884690372 cycles.
The [workflow policy](CI_WORKFLOWS.md) records nightly and manual execution.
Physical regressions are caught nightly, outside the PR aggregate.
Run the identical suite on demand:

```sh
VERILATOR_JOBS=4 scripts/run_all_suites.sh /tmp/physical-logs --physical-gptp
make -C tb/verilator/milan_dp_gptp VERILATOR_JOBS=4
make -C tb/verilator/milan_dp ax1x1gptp-extended VERILATOR_JOBS=4
```

The first command includes preflight, timeout, verdict, and tally handling.
Both normal commands include setup, no-TX and missing-response accounting regressions.
The missing-response control reaches acquisition timeout and checks the later publication.
They also require the wire checker to reject an unannounced audio repeat
outside a recentre PDU and a recentre step larger than its declaration.
The extended command retains the original fixed windows explicitly.
It runs the physical harness without those separate accounting regressions.

`suite_shards.py` owns the default/physical partition.
`suite_tally.py` shares that inventory and rejects misplaced logs.
`measure_test_evidence.py` pins all three deadlines and explicit physical selection.
Its self-test rejects widened budgets and implicit physical selection.
An explicit `SUITE_TIMEOUT` still overrides selected suite deadlines locally.
CI unsets that override for the physical job.
Expired runs remain TIMEOUT/UNKNOWN and return exit 92.

INT/TERM cancellation instead returns 130/143 without a completed summary.
The first signal stops later suite launches permanently.
Selection, lock waits, preflight and suite transitions are covered.
The driver then stops and reaps its owned command subtree, as the cleanup table below states.
Workstation process ownership requires pidfds and child adoption.
Unsupported process facilities are refused before commands start.
That refusal prints `REFUSED:` and exits 2, never a traceback.
Cleanup's intervals do not change suite deadlines.
Ordinary red suites still continue through the selected population.
Masked verdicts still fail; deadline results remain unknown.

A hard stop is not a cancellation.
The launched process owns the sweep shell.
That shell runs in its own session.
A parent-death signal kills it when its owner dies.
KILL or HUP to the owner or its group are controlled cases.
The caller then sees that signal as the exit status.
No later suite starts and no summary is printed.
No cleanup runs, so the lock record may remain.
A suite already running may finish, holding the lock until then.

Partial suite logs remain under the requested output directory.
Prerequisite logs remain within its `preflight/` directory.
Old logs are cleared after locking, before preflight starts.
`--preflight-only` runs those self-tests and no suite, under the same lock, log clearing and traps.
It exits 0 when every self-test holds and 2 when one fails.
`--no-preflight` skips them and is refused without `--ci-pieces`.
Only the hosted workers use it; their run's preflight job runs the self-tests once for the head.
The serial sweep, `--physical-gptp` and every local run keep the preflight.
Both modes, their refusals and their INT/TERM boundaries are among the controls below.
Relative output paths retain their caller's location.
Cancellation before log preparation reports that boundary explicitly.
The sweep's normal preflight owns these deterministic cancellation controls:

```sh
python3 scripts/test_suite_cancellation.py
```

Fixtures retain the production sweep, selector and tally.
Command handshakes establish signal boundaries without timing guesses.
Assertions distinguish reaped identities from surviving zombies.
A foreign sibling must remain untouched throughout cancellation.
Restoring the original continuation behavior must execute the forbidden sentinel.
Hard KILL and HUP stops must leave no output after the caller sees them.
Letting owned commands outlive their owner must run the forbidden sentinel.
Removed process facilities must produce the refusal, not a traceback.

This page states the owner's cleanup as exactly the behaviours in this table, each with the owner control that pins it.
Its mutants, in `MUTANTS` in `scripts/process_test_support.py`, prove it: each fails that control, with words of that failure.
Beside each control is the domain it covers: which signals, which passes and which times.
Together they cover all that the row states.
Times are cleanup's, on the owner's clock, and each deadline fails the run in the first census pass at or past it.
`owner_stated_seconds` checks its rows on a starved owner, whose clock lands a tick, about a microsecond, short of each stated time and then on it.
A listing can also state a census, which places a pass at its time.
Between stated times the starved owner's passes are half a second apart; a listing's domain is its listed passes.
Its resume-timing matrix resumes a cancelled shell in each class of census pass, at the earliest and the latest pass of the class.
A cell's domain is its listed resume, not the whole of its class.
The first pass of cleanup is always inside grace, since its clock is its own length, at most half a second, so the first pass past grace is the first at or past 2 s.
In each cell the shell is alone after the resume, or its trap starts a command, listed from the pass after the resume, live or not.
A live descendant new since the first census is a real process, which the product sees as live; any other is a number no process has, which, like a zombie, it sees as not live.
Each cell's listing has the words below, which its failure prints.

| Resumed in | At | Alone after the resume | With a command its trap starts | With a live command its trap starts |
|---|---|---|---|---|
| The first pass, inside grace | 0 s | a lone first-pass resume | a first-pass resume | a first-pass resume and its live trap command |
| A later pass inside grace, its earliest | pass 2, a tick in | a lone second-pass resume | a second-pass resume and its trap command | a second-pass resume and its live trap command |
| A later pass inside grace, its latest | the last pass before 2 s, a tick before | a lone last in-grace resume | a last in-grace resume and its trap command | a last in-grace resume and its live trap command |
| The first pass past grace | 2 s | a lone first past-grace resume | a first past-grace resume and its trap command | a first past-grace resume and its live trap command |
| A later pass past grace, its earliest | the next pass, a tick after 2 s | a lone second past-grace resume | a second past-grace resume and its trap command | a second past-grace resume and its live trap command |
| A later pass past grace, its latest | the last pass before 14 s, a tick before | a lone last-pass resume | a last-pass resume and its trap command | a last-pass resume and its live trap command |

In the matrix, a trap's command after a resume in the first pass or pass 2 is listed inside grace, where `SIGTERM` is sent; after any later one, past grace.
Beside the matrix, its other listings resume the shell at 1 s, 3 s, 5.5 s and a tick before 14 s, with its trap's command listed from the resume pass, and never, while its child outlives 14 s.
One more lists a command its child's trap starts, from the second pass, while the cancelled shell is stopped and never resumed.
Two more resume a lone shell inside a class of pass, not at either end: at 1 s, inside grace, and at 10 s, past it.
Two more list a parent from the first census whose live child from the first census outlives its own `SIGKILL`, beside a cancelled shell never resumed and under it: a stubborn parent beside a stopped shell, and a stubborn parent under a stopped shell.

Beside the matrix, its liveness cells list a live descendant new since the first census:

| Live new descendant | Its listing's words |
|---|---|
| With no cancelled shell: a survivor's trap starts it, from the second pass, and the survivor is spared while it lives, to 4 s | a live new descendant |
| Beside a stopped shell, before any resume: the child's trap starts it, from the second pass, as the child exits, and the shell is resumed only once it is gone, at 3 s | a live new descendant beside a stopped shell |
| The trap's command, first listed inside grace in the last pass before 2 s, after a resume in the pass before; a zombie the stopped shell has not collected, sent `SIGKILL` at 2 s, puts that pass there | a next-to-last in-grace resume and its live trap command |
| Beside a shell never resumed: the child's trap starts it, from the second pass, and the child, which outlives its own `SIGKILL`, is spared while it lives, to 4 s; both outlive 14 s | a live new descendant beside a shell never resumed |
| The same, with the child a parent beside the shell rather than under it, from the first census | a parent beside a stopped shell and its live new descendant |
| The trap's command after a resume at 1 s, first listed from the pass after it, at 1.5 s, inside grace | a one-second resume and its live trap command |

The next-to-last in-grace cell is listed with a command that is not live as well: a next-to-last in-grace resume and its trap command.

Each listing whose census has grown by the second pass is kept again, early: with a census stated a tick after the first pass, the first to list what is new since it.
Its words are the listing's, made early:

| Early listing | What is new since the first pass, first listed a tick in |
|---|---|
| an early first-pass resume | The trap's command after a resume in the first pass, not live |
| an early first-pass resume and its live trap command | The same command, live |
| an early new descendant | With no cancelled shell, a command a survivor's trap starts, not live |
| an early live new descendant | The same, live, so the survivor is spared to 4 s |
| an early new descendant beside a stopped shell | A command the child's trap starts while the cancelled shell is stopped and never resumed, not live |
| an early live new descendant beside a stopped shell | A live one the child's trap starts as the child exits, which keeps the shell stopped until 3 s |
| an early live new descendant beside a shell never resumed | A live one the child's trap starts while the shell is stopped and never resumed, so the child is spared to 4 s |
| an early parent beside a stopped shell and its live new descendant | The same, with the child beside the shell rather than under it |

| Stated cleanup behaviour | Pinned by, over the domain its controls cover | Mutants that prove it |
|---|---|---|
| Every signal to a census entry goes through a handle opened on that entry before its start time is rechecked, and is sent only if the recheck holds. So a census entry whose number now names another process is never signalled, even when the number changes hands right after that recheck. | `owner_reused_identity`, over `SIGTERM` and `SIGKILL`, each with the `SIGCONT` after it: an entry whose number names another process from before its handle is opened, and one whose number changes hands right after the recheck | `no-start-recheck`, `signal-by-number`, `check-before-open`, `sigkill-by-number`, `sigcont-by-number`, `sigcont-by-number-after-kill`, `recheck-spares-sigkill`, `check-before-open-for-sigkill` |
| In its first pass cleanup sends `SIGTERM` to every descendant its census lists, except a cancelled shell, which its cancellation signalled. A descendant new since that census gets none, so a terminal trap's cleanup command can run. Two seconds of `SIGTERM` come before the first `SIGKILL`, to a stubborn leaf. | `owner_stated_seconds`, over first censuses of a leaf, of a parent and its leaf, and of a cancelled shell, alone or with its child, resumed in that pass or later, in every matrix cell; over descendants new since then and listed inside grace, live or not: before any resume, with no shell and beside a stopped one, and after a resume in the matrix's first-pass and pass-2 cells, in the next-to-last pass inside grace and at 1 s; first listed a tick after the first pass, live or not, in the early listings: with no shell, beside a stopped one, and after a first-pass resume; and over the first `SIGKILL`, at 2 s and not a tick before | `grace-1s`, `no-sigterm`, `sigterm-to-new-before-resume`, `grace-a-tick-short`, `sigterm-to-new-while-shell-stopped`, `sigterm-to-new-after-1s`, `grace-strictly-past`, `sigterm-new-beside-stopped-shell-late`, `sigterm-to-live-new`, `live-new-sigtermed-with-no-shell`, `early-new-sigtermed-0.25`, `early-new-sigtermed-0.5`, `early-trap-command-sigtermed`, `early-live-new-sigtermed` |
| Two seconds later `SIGKILL` has reached every other descendant, a parent whose child outlives its own `SIGKILL` included, except a cancelled shell and any command its trap started, which keep the shell's own window. Until then a parent is spared while its child lives, so its stubborn leaves are killed first. | `owner_stated_seconds`, over a parent whose live child, from the first census or new since it, outlives its own `SIGKILL`, with no cancelled shell, and under or beside one never resumed, killed at 4 s and not a tick before, a shell spared past 4 s, never resumed or resumed in every matrix cell, in the next-to-last pass inside grace and at 1 s, 3 s and 5.5 s, and alone at 1 s and 10 s, and its trap's command, live or not, spared past 4 s wherever it has one; `owner_shell_window`, over a real shell and its trap's command, resumed past the time that kills the rest | `parent-spared-past-kill-all`, `parents-killed-at-grace`, `root-killed-unresumed`, `kill-all-a-pass-late`, `kill-all-a-tick-early`, `parent-of-live-new-unspared-beside-shell`, `parent-under-unresumed-shell-unspared`, `first-census-parent-unspared-beside-shell` |
| A descendant still listed ten seconds after that, one that outlives `SIGKILL` included, fails the run 14 s into cleanup, in the first census pass at or past that deadline. So it does while a cancelled shell still waits, stopped, for its resume. | `owner_stated_seconds`, over a survivor alone, under a parent, beside a new descendant, live or not, and beside a shell never resumed, with or without a new descendant, live or not: its verdict at 14 s and not a tick before; `owner_survivor`, over a real stopped shell and survivor, with shortened stages | `reap-window-2s`, `windows-2s`, `killed-counts-as-gone`, `survivor-never-fails`, `survivor-never-fails-guarded`, `trust-sigkill`, `verdict-past-deadline`, `verdict-a-tick-early`, `verdict-waits-for-resume`, `verdict-early-live-new-beside-stopped-shell` |
| A cancelled shell stays stopped while any other descendant lives, and is resumed in the first pass in which none does. | `owner_stated_seconds`, over a shell stopped while its child lives and resumed in the first pass without it: in every matrix cell, from the first pass, with nothing else ever live, to the last before 14 s, and at 1 s, 3 s and 5.5 s, and alone at 1 s and 10 s; and never, while its child outlives 14 s; and over a shell stopped while a live descendant new since the first census lives, resumed in the first pass without it, at 3 s | `resume-with-one-live`, `resume-only-when-alone`, `resume-not-before-grace`, `resume-not-first-pass`, `no-resume-before-verdict`, `no-resume-later-in-grace`, `resume-beside-new-live`, `resume-held-at-grace-edge`, `resume-beside-live-new-past-grace` |
| From the resume the shell has ten seconds of its own to finish its terminal trap, and so does any command that trap starts, which gets no `SIGTERM` either, even when the resume comes inside grace. Every remaining descendant's deadline is then 20 s after the resume, which comes before 14 s: under 34 s. | `owner_stated_seconds`, over the resumes in every matrix cell, in the next-to-last pass inside grace and at 1 s, 3 s and 5.5 s, and alone at 1 s and 10 s: `SIGKILL` 10 s after each and the verdict 20 s after, neither a tick before; and over the trap's command, which gets no `SIGTERM`, listed inside grace, live or not, after a resume in the matrix's first-pass and pass-2 cells, in the next-to-last pass inside grace and at 1 s, and a tick after a first-pass resume, in its early listings | `windows-2s`, `trap-window-from-grace`, `sigterm-to-new`, `sigterm-trap-commands`, `trap-window-a-tick-short`, `sigterm-trap-command-unless-first-pass-resume`, `sigterm-trap-command-after-later-grace-resume`, `first-pass-trap-command-sigtermed`, `second-pass-trap-command-sigtermed`, `sigterm-trap-command-after-resume-from-1.5s`, `verdict-from-grace-after-in-grace-resume`, `first-pass-live-trap-command-sigtermed`, `second-pass-live-trap-command-sigtermed`, `next-to-last-in-grace-live-trap-command-sigtermed`, `next-to-last-in-grace-trap-command-sigtermed`, `early-new-sigtermed-0.25`, `early-new-sigtermed-0.5`, `early-trap-command-sigtermed`, `early-live-new-sigtermed` |
| The resumed shell gets no `SIGKILL` inside that window: not in the pass that resumes it, whatever the time then, and not through builtins after its last command, with no child left to spare it. | `owner_shell_window`, over a real shell resumed past the time that kills the rest, which runs a command and then 0.3 s of builtins with no child; `owner_stated_seconds`, over the resumes in every matrix cell, in the next-to-last pass inside grace and at 1 s, 3 s and 5.5 s, and alone at 1 s and 10 s, the shell killed 10 s after each and not a tick before, with no child at all after the resume in the matrix's lone cells and the lone resumes at 1 s and 10 s | `no-shell-window`, `no-shell-window-kept`, `no-shell-window-pass`, `no-trap-window`, `shell-killed-when-resumed`, `shell-window-one-pass`, `shell-window-1s`, `shell-spared-only-while-stopped`, `no-window-inside-grace`, `no-window-later-in-grace`, `lone-first-pass-shell-needs-a-child`, `lone-second-pass-shell-needs-a-child`, `lone-last-in-grace-shell-needs-a-child`, `lone-first-past-grace-shell-needs-a-child`, `lone-second-past-grace-shell-needs-a-child`, `lone-last-pass-shell-needs-a-child`, `interior-past-grace-no-window`, `interior-in-grace-lone-shell-killed`, `no-window-at-grace-edge` |
| Nor does a command its trap starts. | `owner_shell_window`, over a real trap's 1.5 s command after a resume past the time that kills the rest; `owner_stated_seconds`, over the trap's command, live or not, in every matrix cell with one and after a resume in the next-to-last pass inside grace and at 1 s, and, not live, after resumes at 3 s, 5.5 s and a tick before 14 s, killed 10 s after each and not a tick before | `trap-commands-no-window`, `trap-commands-never-spared`, `trap-commands-1s`, `trap-commands-until-grace`, `trap-commands-spared-only-past-grace`, `trap-window-not-later-in-grace`, `last-in-grace-trap-command-unspared`, `first-past-grace-trap-command-unspared`, `second-past-grace-trap-command-unspared`, `last-pass-trap-command-spared-only-if-listed-at-resume`, `live-trap-command-unspared-after-in-grace-resume`, `live-trap-command-unspared`, `trap-command-spared-only-in-resume-pass-past-grace`, `last-in-grace-live-trap-command-unspared`, `first-past-grace-live-trap-command-unspared`, `second-past-grace-live-trap-command-unspared`, `last-pass-live-trap-command-unspared` |
| One census pass advances the owner's clock by at most half a second. So a stalled or starved owner neither sends a `SIGKILL` nor fails the run before its windows have elapsed on its own clock. | `owner_stall`, over a real 2 s stall between `SIGTERM` and `SIGKILL`; `owner_stated_seconds`, over passes a tick longer than the cap and an hour long | `deadline-wall-clock`, `pass-cap-1.5s`, `pass-cap-5s`, `pass-cap-1s`, `cap-on-total`, `cap-lifted-past-a-minute` |
| A pass shorter than that advances the clock by its own length: wall time runs ahead of the owner's clock only while a pass takes longer. | `owner_stated_seconds`, over the first pass and passes of a tick and of half a second less a tick, among starved ones | `clock-always-cap`, `first-pass-full-cap`, `tick-passes-count-nothing` |
| A listing that dies inside every census still fails the run, 10 s after that deadline and no later: 24 s into cleanup, under 44 s after a resume. | `owner_vanishing`, over a listing that dies inside every census, with shortened stages; `owner_late_exit`, over a real child that dies inside the census at its deadline; `owner_stated_seconds`, over a verdict at 24 s with no resume and a tick before 44 s after a resume a tick before 14 s, neither a tick early | `endless-unbounded`, `vanishing-waits-no-more`, `vanishing-waits-30s-more`, `vanishing-waits-from-grace`, `vanishing-verdict-ignores-resume` |
| Cleanup collects every exited child, one that exits during a census included, and never reports a collected one as remaining. It returns only once a census taken after a collection lists nothing, so it leaves no owned child unreaped. A listing that dies inside every census is the one exception: its failure names each entry as exited. | `owner_late_exit`, over a real child that exits inside the census of the pass at its deadline; `owner_vanishing`, over a listing collected in every pass and listed again in the next census, so cleanup never returns and its failure names the entry as exited | `no-reap-after-census`, `owned-is-census`, `return-with-zombies`, `verdict-counts-census`, `no-reap-after-first-census`, `return-before-confirm` |
| A descendant re-parented during cleanup keeps its identity and still receives its `SIGTERM` in that pass. | `owner_reparented`, over a real child re-parented to the owner between the first census and that pass's signals, which gets its `SIGTERM` in that pass and not a later one | `cleanup-does-nothing`, `identity-start-holds-parent`, `identity-keys-hold-parent`, `identity-first-census-holds-parent`, `identity-includes-parent`, `identity-checks-parent-before-send`, `send-checks-parent`, `sigterm-needs-live-parent`, `sigterm-rechecks-parent` |
| A cancellation that arrives after the shell was collected opens no window, even in that pass. | `owner_late_cancel`, over a cancel in the census of the pass that collects the shell, after which no census lists it | `resume-collected-shell`, `window-without-resume`, `rearm-without-sigcont`, `resume-while-listed`, `resume-unless-reaped-now`, `resume-collected-shell-past-grace` |
| A run that fails first sends `SIGKILL` to every descendant it reports that it has not collected, so it takes the stopped shell with it. | `owner_survivor`, over a real stopped shell and a survivor of `SIGKILL`, with shortened stages; `owner_stated_seconds`, over every verdict: each listed descendant not collected gets `SIGKILL`, a shell never resumed included | `no-kill-before-raise`, `no-kill-before-raise-empty`, `kill-before-fail-spares-shell`, `verdict-kills-only-the-killed`, `verdict-sends-sigterm` |
| The failure message prints each remaining process's scheduler state, wait channel, current parent apart from its first one, age, and how long ago it was sent `SIGKILL`. | `owner_report`, over a real sleeping child under its own and under another first parent, new since the first census, then a zombie, then collected; `owner_survivor`, over a survivor's report after its `SIGKILL`; `owner_stated_seconds`, over a real process reported by a starved cleanup's verdict, with the wall time since its first `SIGKILL` | `report-without-state`, `report-without-wchan`, `report-without-state-or-wchan`, `report-without-current-parent`, `report-age-in-ticks`, `killed-not-recorded`, `report-parent-is-first-parent`, `killed-ago-from-start` |

Not pinned by a control, and so not stated above:

- `SIGCONT` after each signal, so a stopped descendant acts on its `SIGTERM` during grace: `SIGKILL` ends it by 4 s without one.
- A first-census parent's extra second after grace, to reap a leaf killed then: the row above still bounds its `SIGKILL` by 4 s.

A stated cleanup behaviour is a row of this table; one that no control pins is on the list above, with the reason.
Every published mutant of `scripts/owned_process.py` is in `MUTANTS`, and the next reviewer's mutant joins it.
It names the control it must fail, with words of that failure, and the table names it in the row it breaks.
A mutant that breaks no row names no control, and says why.
Beside the preflight, its explicit campaign below runs each against its control, and `--matrix` against all.
The [shadow lifecycle controls](../../tb/verilator/gptp_shadow/README.md#mutation-isolation-and-cancellation)
also exercise cancellation with both production drivers nested.

A long mutation campaign is an explicit target, never a raised deadline.
#367 settled that rule and this page keeps the list of such targets.
The `milan_dp` budget is no exception to it: it covers the unchanged suite on the slower hosted runner.
Some rebuild the elaborated leg once per mutant; others repeat long phases.
Neither the campaign nor any suite check is trimmed to fit a shard.

Nobody runs these on every change, so a plant can lose its text unseen when a source moves (#1202).
[`scripts/check_plant_placement.py`](../../scripts/check_plant_placement.py) looks for that on every change, in the `docs-check` job.
It places every plant of the campaigns it can read, builds nothing, and takes a few seconds.
It also refuses a campaign that has no row below. `--list` shows what it placed and what it cannot read.
A placed plant can still escape its check: only a run of the campaign shows that.
A text that is left only in a comment counts as placed too.

The gate finds a planting script by its words, and refuses one that its three tables do not name.
It looks at each Python file under `tb/verilator`, and matches any of these:

- `mutant` or `plant` in the file's name;
- a module-level name with `PLANT` or `MUTA` in it;
- `.replace(` in a file that speaks of a plant or a mutant.

It does not find a script that plants without these words, by `re.sub` or by slices for example.
Nor does it find `sed` in a Makefile or a shell script, or a second table in a script it already reads.
To add a campaign, give it a row in `CAMPAIGNS` there and a row here.

| Explicit campaign | Command | Who runs it |
|---|---|---|
| #502 live-write pending, late-mark control | `make -C tb/verilator/pp_shadow pending-mutant` | Authors and reviewers changing `KL_pp_shadow.sv`, the map-edit owner in `KL_chan_maps.sv` or its wiring in `milan_datapath.sv`, the processor name-write export, or `tb/verilator/pp_shadow/{sim_main.cpp,pending_probes.vlt,pending_mutant.py,Makefile}` |
| #979 mapped input loopback | `make -C tb/verilator/input_loopback`; `python3 tb/verilator/input_loopback/mutants.py --output <scratch-directory>` | Authors and reviewers changing the optional mapped copy, synchronous bucket 6, or invalidation; [coverage](../../tb/verilator/input_loopback/README.md) |
| #979 enabled parent loopback, its connection, retention and missing-output plants | `make -C tb/verilator/input_loopback_dp`; `python3 tb/verilator/input_loopback_dp/mutants.py --output <scratch-directory>` | Authors and reviewers changing the map writers or `g_input_invalidation` in `KL_chan_maps.sv`, the talker enable, the queue or capture packed loopback fields, `tb/verilator/input_loopback_dp` or this campaign; [coverage](../../tb/verilator/input_loopback_dp/README.md) |
| #884 the fabric gPTP plane against a modelled peer: 80 defects, two of them in the peer, two in the judge and three in the runs, 13 changes that the protocol allows, and 43 forged records and folders | `make -C tb/verilator/gptp_ab mutants` | Authors and reviewers changing the plane, its microcode, `timestamp_counter.sv`, the launch observer or this bench |
| #443 render CSR controls (`render_csr_controls.py`) | `make -C tb/verilator/milan_dp render-csr-controls` | Authors and reviewers changing `render_status_w`, its connections in `milan_datapath.sv`, the `RENDER_STAT` decode or selection in `milan_csr.sv`, the taps in `KL_render_queue.sv`, `sim_aclk.cpp` or this campaign |
| #1245 the delay to the I2S pins in the datapath | `make -C tb/verilator/milan_dp dac` | Authors and reviewers changing `KL_i2s_playback.sv`, its instance or its feed in `milan_datapath.sv`, or these benches |
| #1335 uncertain PTP time: thirty-four planted defects, each on one row | `make -C tb/verilator/clock_hold mutants` | Authors and reviewers changing `KL_media_clock_hold.sv`, the count in `KL_render_queue.sv`, the header fields of `KL_aaf_rx_depacketizer.sv`, their binding in `milan_datapath.sv` or this bench |
| #645/#647 settle recentre, sixteen rebuilt controls | `make -C tb/verilator/follow_ring mutants SWEEP_JOBS=4` | Manager merge bank; authors and reviewers changing the media-clock plane, capture ring or this harness |
| #647 render pull-in, eighteen boot phases and the standing phase after serial/CRF/LAW | `cd tb/verilator/milan_dp_render && make tdm8render-pullin PULLIN_JOBS=6` | Manager merge bank; authors and reviewers changing the settle recentre, render path or this harness |
| #447/#657 TDM8 render lane, the full mutant/control inventory | `make -C tb/verilator/milan_dp_render tdm8render-mutants` | Manager merge bank; authors and reviewers changing `KL_tdm_render_master.sv`, the render half of `milan_datapath.sv`, the generated TDM8 shape header, `sim_tdm8_render.cpp` or this campaign |
| #584 8x8/1if render lane, its planted projection, adapter and bus-binding faults | `make -C tb/verilator/milan_dp_render ship8-mutants` | Manager merge bank; authors and reviewers changing the 8x8 config's render or cluster declarations, `KL_tdm_render_master.sv`, the render half of `milan_datapath.sv`, `sim_ship8_render.cpp` or this campaign |
| #530 streaming licence, the six gate mutants, the #774 per-source TSpec control on the 1x1 and 8x8 shapes, the #851 encoder control for processor #214's one value per MRPDU (since #883 it removes both layers, the intake taking every push twice as well), and #883's five processor controls for processor #216 (the Domain and a VID's first join sending one New, every VID Join encoded JoinIn, an MVRP drain that needs a pending VID, an MSRP leavealltimer whose expiry is lost), caught by `[MRPAPP]` and `[MVRPLA]` | `make -C tb/verilator/milan_dp crflic-mutants` | the change's own validation, and every reviewer of a change that touches a talker gate in `milan_datapath.sv` (`lwsrp_stream_gate`, `aaf_gate`, `aaf_stream_en_raw_w`, `crft_emit_en_w`), the per-source TSpec (`pp_src_maxf_w`, `tctx_maxf_w`, `KL_crf_tx`'s `tspec_max_frame_o`, `KL_pp_shadow`'s `cfg_tspec_max_frame_i`), `sim_crf_licence.cpp`, or a processor pin that changes `KL_srp_encoder.sv`, `KL_srp_domain.sv` or `KL_srp_vlan.sv` |
| #508 GET_STREAM_INFO seam, the eight field and notification mutants, the #632 SET_STREAM_INFO push gate compared with the readback (caught on the CRF output, whose readback is applied in whole periods), and GET_STREAM_INFO's offset word reading the CRF output's row as set or every output's row rounded (#632), planted in a copy of the processor's microcode and run on the clean build with its own ROM; and #790's three arms in the processor copy, which pass an unsettled input's stream_id, destination MAC and their Table 5.9 flags through, whole or per selector, caught by `[GSI]` G11's PROBING_PASSIVE case with the stale ID; and #883's four arms for processor #217's ENTITY available_index (the microcode copying the image's descriptor whole, the AECP gather answering 0, ADP serving the next index, ADP keeping the index across ENTITY_DEPARTING), caught by `[AIDX]` | `make -C tb/verilator/milan_dp gsi-mutants` | the change's own validation, and every reviewer of a change that touches the processor's STREAM_INPUT gather or SET_STREAM_INFO program, the GET_STREAM_INFO answer block of `milan_datapath.sv`, the `[GSI]` section, `[NOTIFY]` SET_STREAM_INFO case or `[AIDX]` section of `sim_nxn.cpp`, or a processor pin that changes `KL_adp_engine.sv`, the ENTITY program of `gen_ucode.py` or the AECP engine's index gather |
| The answer windows at their seam, ninety-two planted controls, sixty-four on the `qseam` leg, one on `qseam8` and twenty-seven on the plane-on `qseamgm`: each registered window's live match removed, a serve stage skipped and every answer zeroed; the word left out of the counters match; the format judge made to wait out its proposal; the AVB_INTERFACE pending bit and event type; LINK_UP and LINK_DOWN counting two or the wrong edge; the GET_AVB_INFO capture taken on the wrong clock, read live or never; and the edit window's wait, its phase 0 to 3 verdicts, its claim, free-side, live-mapping and duplicate-REMOVE rules, its live-write pulse, its beat detection and its stored map, on each port kind; software's write to a map, taken during an edit or on the clock that commits an ADD, refused a clock too late, reaching the crossbar or the store alone, or with another channel, half or cluster than it names; and across a grandmaster change, the GET_AVB_INFO and GET_AS_PATH snapshots, the path's tail, the entry pick and each capture term, the boot acquisition, the served grandmaster, both change pulses and their clock, the AVB_INTERFACE event's grandmaster term, clock and index, and GPTP_GM_CHANGED. The driver first refuses made-up runs and listings, then requires each clean leg to pass and list every check it tallies, every check to be named by an arm, and each arm to fail exactly the checks it names and move the window digest | `make -C tb/verilator/milan_dp qseam-plants` | the change's own validation, and every reviewer of a change that touches the GET_COUNTERS, GET_AUDIO_MAP or GET_STREAM_INFO answer servers, the GET_AVB_INFO and GET_AS_PATH snapshots and the entry pick, the GSI change detectors and their outputs, the grandmaster-change edge and GPTP_GM_CHANGED, the counter-change event queue and its grandmaster term, or the ADD/REMOVE_AUDIO_MAPPINGS validation and commit in `KL_chan_maps.sv` or their wiring in `milan_datapath.sv`, or moves one of them into a module of its own |
| #653 unbind order and Table 5.6 pair, the five unbind mutants | `make -C tb/verilator/milan_dp unb-mutants` | the change's own validation, and every reviewer of a change that touches the unbind arm of `KL_crf_rx.sv`, the bind-fall unlock of `KL_avtp_rx_monitor_ctx.sv`, the processor's ACMP TX lane or bound-view debounce, or the `[UNB]` section of `sim_nxn.cpp` |
| #839 station MAC from reset, twelve controls on the `bootsa` leg: the defect as shipped (no hold, no stamp), the hold alone, the stamp alone, `MAC_ADDR_LO` or `MAC_ADDR_HI` alone completing the pair, the stamp on the destination octets, the stamp's beat position kept across a frame's end or wrapping past the source address (caught by the leg's comparison of every control-lane octet outside 6 to 11 with the same octet entering the stamp), and the hold taken from MAAP, the AAF talkers and the CRF talker together or from each alone (caught by the leg's early-enable boots, which enable those three at reset release, before the station MAC is written) | `make -C tb/verilator/milan_dp bootsa-mutants` | the change's own validation, and every reviewer of a change that touches the pair's sequencing (`mac_addr_seq`), the transmit gate (`tx_sa_ok_w`) or the control-lane stamp (`ctl_sa_position`, `ctl_sa_stamp`) in `milan_datapath.sv`, the CSR write handshake in `milan_csr.sv`, `configure_fabric()`, `entity_advertise()` or `milan_init()`'s order in the firmware, `gen_boot_fw.py` or `sim_boot_sa.cpp` |
| #658 power-on audio maps and #637 map records, the 125 planted controls (on the `dynmap` leg: an empty reset, no clip after the restore, no output clip, no crossbar writer, and the boot window's guard arms: the CSR writer's hold, then one store alone past it, the CLOSED terminal, the sweep after the terminal, its drain clock and the edit face's wait; the 85 `[MAPREC]` arms of the map record writer, its restore, PP_STAT's composition, each term of its validated-record test, the device-face arbiter and the record engine's seam, each seam arm caught by exactly its listed failures; on the `maprec8` and `maprec4` legs, the seven arms that need several ports, the round-1 restore order among them; the empty reset again under the listener and talker end-to-end legs; and the #70 volatile set's three arms on the `dynmap` leg, each keeping the lock, the registry or IDENTIFY across the `[VOLATILE]` power cycle in a copy of the processor; and on the `drain` leg, seventeen arms: the starved-write bound's three, the open bit's two, the captured half of the dirty output, the capture's attestation and the alarm's revocation of `nvm_backed`, left out and tied to a heartbeat, in a copy of `KL_nvm_backend.sv`, the processor's answers per grant and its request withdrawn in the drain in a copy of `KL_pp_shadow.sv`, the never-released write's alarm, grant wait and back-off and the map writer's request withdrawn in its wait in a copy of `KL_map_records.sv`, and the reboot controller's pending input in the datapath) | `make -C tb/verilator/milan_dp dynmap-mutants DYNMAP_MUTANT_JOBS=4` | the change's own validation, and every reviewer of a change that touches the map stores, their reset or the boot window in `KL_chan_maps.sv`, the map records in `KL_map_records.sv`, the device-face arbiter in `KL_pp_shadow.sv`, the write states of `KL_nvm_backend.sv`, `gen_nvm_window.py` or the `[DYNMAP]`, `[MAPREC]`, `[VOLATILE]` and `[DRAIN]` sections of `sim_nxn.cpp` |
| #387/#602 GM step re-base and #545 slew coverage: seventeen gmstep controls and five option-off controls, each gmstep control on the whole leg, the #621 phase included | `make -C tb/verilator/milan_dp_gm_steps gmstep-mutants` | the change's own validation, and every reviewer of a change that touches the media re-base in `milan_datapath.sv` (`mcr_restart_p_w`, the presentation stage's flush, the talker gate), its slew wiring (`.phc_slew_active_i`, `slew_rate_alignment`), its PHC addend path (`phc_adj_ts_w`, `ts_counter`), `ptp_csr_sync.sv`, `timestamp_counter.sv`, `KL_gptp_shadow.sv` (`phc_adj_o` and the slew pass-through), the `gptp-processor` pin, `KL_ptp_clock_validity.sv`, `KL_render_queue.sv`, `hdl/ieee1722/avtp/KL_media_clock_restart.sv`, `sim_gmstep.cpp` or the option-off leg's event-relative PHC-only restart exclusions in `sim_main.cpp`. The default sweep runs five controls: restored PHC cause, missing source change, missing CRF propagation, and the render stage emptied on the grandmaster's identity or on the step, each losing PDUs uncounted (#632 retired the counted re-base those two once planted) |
| #632/#764 media phase: one planted defect per loop term, per hold condition, per detector behaviour, per interface constant, for the window cap, the CRF offset's rounding, its carry past 32 bits and its wiring, the AAF offsets stamped and read back rounded instead of as set, the blend's frame assembly, and the listener's presentation (an interface's out-lead dropped, the queue read untimed, a frame off, the late and the early rule removed), forty, each required to fail its named check, after the clean cases pass | `make -C tb/verilator/media_phase mutants MUTANT_JOBS=4` | the change's own validation, and every reviewer of a change that touches the phase path of `KL_mmcm_drp_servo.sv`, `KL_media_domain_event.sv`, `KL_media_if_latency_pkg.sv`, `KL_crf_tx.sv`'s event grid, `KL_mtt_round.sv`, `KL_aaf_capture_i2s.sv`'s pair output, `KL_render_queue.sv`, or this harness |
| #545 servo slew: eight defects and two positive controls | `make -C tb/verilator/mmcm_servo slew-mutants` | the change's validation and reviewers whenever `KL_mmcm_drp_servo.sv`, `sim_main.cpp`, `sim_phc_step.cpp`, `slew_mutants.py` or the suite Makefile changes |
| #833 owned-process cleanup: every published mutant of `scripts/owned_process.py`, each against the control it must fail | `python3 scripts/test_suite_cancellation.py --mutants` | the change's own validation, and every reviewer of a change that touches `scripts/owned_process.py`, its owner controls in `scripts/test_suite_cancellation.py` or `MUTANTS` in `scripts/process_test_support.py` |
| #665 packet mailbox, the full set of 320 defects; the default suite plants 18 of them (`--quick`) | `make -C tb/verilator/mbx mutants` | Authors and reviewers changing `hdl/milan/mailbox`, the mailbox contract or this bench |
| #665 split placement's control path, planted defects | `make -C tb/verilator/milan_dp split-mutants` | Authors and reviewers changing the split branch of `milan_datapath.sv`, `KL_mbx_cdc.sv`, its window, `KL_ctrl_split.sv`, the control lane's frame FIFO or the split leg |
| #867 SRP transmit path of the split build, thirty defects in the code | `make -C tb/verilator/milan_dp srptx-mutants` | Authors and reviewers changing `srp_mbx.c`, the MAAP adapter, the licence in `milan_datapath.sv`, the scenarios, `srptx_capture.py`, `srptx_evidence.py` or `srptx_grade.py`, and an lwSRP pin |
| #867 the grader of that path, seventy-four changed recordings, with six controls inside their bounds and two off-grid ones | `make -C tb/verilator/milan_dp srptx-plants` | Authors and reviewers changing `srptx_capture.py`, `srptx_evidence.py`, `srptx_grade.py`, `srptx_plants.py` or the scenarios |
| #665 the two placements compared, twenty-one changed captures; #948 one stream to several inputs; #923 the split image's audio maps | `make -C tb/verilator/milan_dp twin-plants`; `make -C tb/verilator/milan_dp twin-fanout-plants`; `make -C tb/verilator/milan_dp twin-maps-plants` | Authors and reviewers changing `twin_compare.py`, `twin_mrp.py`, `twin_split.cpp`, `avtp_stream_parser.sv`'s match or the split image's map path |
| #948 the stop gate of each stream input, two defects | `make -C tb/verilator/milan_dp fan-stop-plants` | Authors and reviewers changing the stop gate in `milan_datapath.sv` or the `[FAN]` legs of `sim_nxn.cpp` |
| #726 stream counters, eleven defects at 1x1, one of them at 8x8 too, and three in the firmware's mailbox path | `make -C tb/verilator/milan_dp counters-mutants` | Authors and reviewers changing the counters of `KL_talker_diag_ctx.sv`, `KL_crf_rx.sv` or `KL_avtp_rx_monitor_ctx.sv`, their notices, or `stream_counters.hpp` |
| #972 the link before the firmware publishes it, one defect at two shapes | `make -C tb/verilator/milan_dp linkreset-plants` | Authors and reviewers changing `mac_link_status.py` or `sim_link_reset.cpp` |
| #1032 the speed switch, seven defects, planted in the checkout itself | `make -C tb/verilator/milan_dp speedswitch-plants` | Authors and reviewers changing `GPTP_LAT`, the applied speed in `milan_datapath.sv`, `KL_gptp_shadow.sv`'s ingress correction or `sim_link_reset.cpp` |
| #1137 the frame gate through a reset, nine defects, planted in the checkout itself | `make -C tb/verilator/milan_dp gatereinit-plants` | Authors and reviewers changing the gate's wiring in `milan_datapath.sv`, the link guard or `sim_link_reset.cpp` |
| #1106 rank and connections of the four transmit merges, eight defects | `python3 tb/verilator/milan_dp/trunk_rank_mutants.py` | Authors and reviewers changing a transmit merge in `milan_datapath.sv` or its checks in the `gptp` leg |
| The servo's phase runner at its seam, twenty-eight defects | `make -C tb/verilator/mmcm_servo ps-seam-plants` | Authors and reviewers changing `KL_mmcm_drp_servo.sv` or `sim_ps_seam.cpp` |
| #854 the tap's drop count and #1035's wrong FCS, ten defects; #787 the REBOOT's reset, eight defects | `make -C tb/verilator/pp_shadow drops-mutant`; `make -C tb/verilator/pp_shadow reboot-mutant` | Authors and reviewers changing the tap or its count in `KL_pp_shadow.sv`, `KL_reboot_ctrl.sv`, their wiring in `milan_datapath.sv`, or sections `[DR]` and `[RB]` |
| #584 lane width of the TDM render master, five defects | `make -C tb/verilator/tdm_render master-mutants` | Authors and reviewers changing `KL_tdm_render_master.sv` or this bench |
| The split CPU's harnesses, forty-seven defects planted in the control firmware | `tb/verilator/ctrl_split_boot/run.py --self-test`; `tb/verilator/ctrl_reboot/run.py --self-test`; `tb/verilator/ctrl_service_budget/run.py --mutation`; `tb/verilator/ctrl_service_hooks/run.py --plant` | Authors and reviewers changing the control firmware these harnesses time or boot. They need the RV32 compiler and LiteX; each harness's README has the full command |
| #899 the one simulation behind the split hooks harness's groups, seven defects in `shared_steps.hpp` | `tb/verilator/ctrl_service_budget/shared_steps_test.py`; `tb/verilator/ctrl_service_hooks/run.py --self-test` runs it too | Authors and reviewers changing `shared_steps.hpp` or `run_script` in `ctrl_service_budget/sim_main.cpp`. It needs a C++ compiler only and takes under a minute. The docs job runs it with the hooks harness's self-test (#1257) |
| #1315 a change's cost in the polls' base over eight link layouts, two planted changes | `tb/verilator/ctrl_service_budget/link_layouts.py --plant` | Authors and reviewers of a change that alters the split image's bytes. It needs the RV32 compiler and LiteX, and builds and runs eight images; the harness's README has the full command |
| #665 the saved-state store's cases on the split CPU, four defects planted in the store and its flash port | `tb/verilator/nvm_split_target/run.py --point 1x1 --build-dir <scratch-directory>`, and `--point 8x8` | Authors and reviewers changing `nvm_store.c`, `nvm_flash_litespi.c` or this bench. It needs the RV32 compiler and LiteX; [cases](../../tb/verilator/nvm_split_target/README.md#controls-and-self-test) |

The default sweep still runs both render legs and the leg-side defect arms,
which need no elaboration.
The long `[PULLIN]` history runs through its explicit campaign above.
The gateware and shape mutants also run in full through their explicit target.

`tb/verilator/milan_dp_render` is that suite, split out of `milan_dp` for #447.
The reason is wall clock and the numbers are in its Makefile header.
`milan_dp` measured 1037.7 s and the two render legs added about 109 s.
That took its 1800 s headroom to 1.57x, under the 1.58x hosted slowdown above.
Both default suites keep the 1800 s budget.
The previous exact-head hosted windows at `1e79ebdc` came from
[run 37882435947, job 113665137864](https://github.com/kebag-logic/milan-fpga/actions/runs/37882435947/job/113665137864)
on a dev-class runner.
The [review receipts](https://github.com/kebag-logic/milan-fpga/pull/672#issuecomment-6075042057)
also give cold four-CPU replicas of that head: 800.2 s and 826.7 s.
These supply the historical ratios used by the projections below.

| Previous hosted suite | Seconds | Margin to 1440 s | Margin to 1800 s |
|---|---:|---:|---:|
| `follow_ring` | 1422.5 | 17.5 s | 377.5 s |
| `milan_dp_render` | 1093.9 | 346.1 s | 706.1 s |

The [round 2h ruling](https://github.com/kebag-logic/milan-fpga/issues/645#issuecomment-6075072415)
requires all `follow_ring` legs to overlap within the default target, four then and five since #645's bind round.
A four-job sub-make bounds the leg pool under serial and parallel outer make.
The `b8`, `pullin` and `bind` legs share one build; fine pulls retain their own clock.
No leg or check leaves the default.

Cold replicas on 2026-10-09 used the sweep's serial outer invocation,
with `MAKEFLAGS` unset and disjoint four-CPU sets:

```sh
env -u MAKEFLAGS taskset -c 32-35 make -C tb/verilator/follow_ring
env -u MAKEFLAGS taskset -c 36-39 make -C tb/verilator/milan_dp_render
```

| Round 2h replica suite | Measured seconds | Hosted/replica ratio | Projection | Margin to 1440 s | Margin to 1800 s |
|---|---:|---:|---:|---:|---:|
| `follow_ring`: four standing legs | 437.204 | 1.78 | 778.2 s | 661.8 s | 1021.8 s |
| `milan_dp_render`: both legs and five leg-side controls | 793.308 | 1.324 | 1050.3 s | 389.7 s | 749.7 s |

The ratios round upward from 1422.5 / 800.2 and 1093.9 / 826.7.
The prior 1.58x survey factor under-projects `follow_ring`.
Its replica is below the 708 s bar; its projection leaves 481.8 s to 1260 s.

Measured hosted windows at `8e4b1e53` now supersede those projections.
[Run 37892515345, shard 0/5 job 113696564335](https://github.com/kebag-logic/milan-fpga/actions/runs/37892515345/job/113696564335)
used a hosted `ubuntu-latest` runner, which resolved to the `ubuntu-24.04` image, and sequential `make -C` invocations.
The windows use successive suite-verdict timestamps, including build time.
Both suites passed:

| Measured hosted suite | Seconds | Margin to 1440 s | Margin to 1800 s |
|---|---:|---:|---:|
| `follow_ring` | 1114.2 | 325.8 s | 685.8 s |
| `milan_dp_render` | 1218.7 | 221.3 s | 581.3 s |

Both measurements are below 1260 s and 1440 s.
Render's 1050.3 s ratio projection underestimated its 1218.7 s hosted window.
Unchanged render code took 1093.9 s at `1e79ebdc`.
The later window is about 11% longer.
These measurements cover `8e4b1e53`; later heads still require hosted acceptance.
That requires `follow_ring` within 1260 s and successful `verilator-suites`.

#584 adds a fourth `milan_dp_render` case, `ship8`, appended after the three so their CI legs keep their indices.
Its leg figure in `scripts/suite_shards.py`, 240 s, is not a hosted window.
It is the case's cold run through `ci_make_cases.py` on four CPUs, 147.9 s, scaled by 1.58 and rounded up.
That run built the case and ran it, with ci-prepare's three entity images.
Its hosted window is owed by the first hosted run of a head that carries it.

#979 adds two default suites, `input_loopback` and `input_loopback_dp`.
Both entered at a provisional 300 s, the `suite_timeout` arm `scripts/run_all_suites.sh` gives each suite.
The `*` arm's 1800 s could not be the figure, because no regular worker holds it within #998's 1276 s budget.
The sweep's own `make -C tb/verilator/<suite>` command, run cold on four pinned CPUs, took at most 34.2 s and 98.0 s.
Those runs were at a host load average near 206, so each arm keeps at least three times its slowest run.
With both 300 s figures, #998's twenty-six workers left four regular workers over the 1276 s budget, up to 1306 s.
So #979 added a twenty-seventh worker, as its N1 decision provides when the self-test requires one.

#1096 adds the default suite `chi`, which entered at a provisional 240 s, its `suite_timeout` arm.
Its `make -C tb/verilator/chi`, run cold on four pinned CPUs without ccache, took 113 s, about 160 s at the hosted factor of 1.41.
The planted copies build unoptimised (the Makefile's `OPT`), since an arm only has to fail; the legs build at `-O2`.

A twenty-eighth worker made room for the `stream_query` bench, whose 29 planted mutants stay in the sweep.
Its suite took 415.6 s cold on four CPUs, about 586 s at the hosted factor of 1.41, so it entered at a provisional 720 s.
At 720 s, twenty-seven workers left seven regular workers over the 1276 s budget, up to 1304 s.

The `map_query` bench entered at a provisional 360 s, its `suite_timeout` arm, and needed no further worker.
Its `make -C tb/verilator/map_query`, run cold on four pinned CPUs of a loaded host without ccache, took 171 s, about 241 s at the hosted factor of 1.41.

A twenty-ninth worker made room for the `map_records` bench, whose 85 planted mutants stay in the sweep, while its figure was a provisional 360 s.
The `csr_page` bench fitted beside it at a provisional 720 s.
Hosted [run 52045858738](https://github.com/kebag-logic/milan-fpga/actions/runs/52045858738) measured both: `csr_page` 125 s on shard 16/29 and `map_records` 145 s on shard 21/29.

The same run measured `adp_tx` at 1105 s on shard 22/29. Its figure was 150 s, from #1106, before the gate's benches (#1118) and run M (#1174).
With these three figures alone, twenty-nine workers left two regular workers over the 1276 s budget, at 1288 s and 1299 s.

The thirtieth worker came for the `mmcm_servo_autorepair` bench at 295 s (#1192): 209 s local, cold on four CPUs, at the hosted factor of 1.41.
The run measured that bench only before #1192's change, so this figure stays.

The same run also measured the last eight provisional suites, and all of them now carry their hosted window:

| Suite | Provisional | Hosted window |
|---|---:|---:|
| `chi` | 240 s | 137 s on shard 1/29 |
| `counter_query` | 240 s | 117 s on shard 24/29 |
| `ctr_change_arb` | 240 s | 94 s on shard 25/29 |
| `input_loopback` | 300 s | 11 s on shard 15/29 |
| `input_loopback_dp` | 300 s | 40 s on shard 14/29 |
| `map_query` | 360 s | 143 s on shard 22/29 |
| `reboot_ctrl` | 300 s | 174 s on shard 13/29 |
| `stream_query` | 720 s | 123 s on shard 17/29 |

Fifteen other figures were below their window in that run and now carry it ([the list](CI_WORKFLOWS.md)).
With all of these figures the thirty workers hold every suite.

The largest regular worker was then 1275 s, 1 s inside the budget of 1276 s: it ran `milan_dp__1` alone, so no further worker lowered it.
The next was 1267 s, 9 s inside, and each of the other 27 regular workers kept at least 49 s.
Twenty-nine workers would have fitted too, but 9 of their regular workers would have kept less than 20 s; at thirty only 2 did.
The budgets, factors and margins up to here are those of their time.

#1301 then replaced the largest windows by medians: a hosted figure in `scripts/suite_durations.py` is the median of 9 to 11 windows and names its runs and their date, and every other figure says what it is.
The budget went from 1276 s (1800 / 1.41) to 1125 s (1800 / 1.6), a chosen planning factor over the medians ([the measurement](CI_WORKFLOWS.md)).
The largest regular worker was then 1091 s, 34 s inside, the next 1033 s, and all 29 together had 3161 s to spare.

#884 adds the default suite `gptp_tsu`, which entered at a provisional 240 s, its `suite_timeout` arm, and needed no further worker.
Its `make -C tb/verilator/gptp_tsu`, run cold on four pinned CPUs without ccache, took 73 s, about 103 s at the hosted factor of 1.41.
With it the largest regular worker stays at 1091 s, the next is 1038 s, and all 29 together have 2921 s to spare.

#1431 divides `mbx` into three legs and adds the thirty-first worker for them.
In one piece it took 1498 s in hosted run 53259172274, of the 1800 s that its `suite_timeout` arm gives.
Now the largest regular worker is 1108 s, and all 30 together have 1064 s to spare.

#645's [bind round](https://github.com/kebag-logic/milan-fpga/issues/645#issuecomment-6187595500)
added a fifth default leg, `bind`, bench lane B17's binds at INTERNAL.
It was measured cold, back to back, on one four-CPU set with independent jobs on the host's other CPUs:

```sh
env -u MAKEFLAGS taskset -c 0-3 make -C tb/verilator/follow_ring
env -u MAKEFLAGS taskset -c 0-3 make -C tb/verilator/follow_ring -j4 b8 pullin small-pullin settle-control
```

| Bind round replica | Seconds |
|---|---:|
| `follow_ring`: the five legs, the default | 857.6 |
| The four earlier legs alone | 800.9 |

The fifth leg costs 7.1 %.
That host is slower than the round 2h replica host and does not reproduce its 437.2 s.
So the projection scales the measured hosted window by the ratio, not by either absolute:
1114.2 s x 1.0709 is 1193.2 s, 66.8 s under 1260 s and 246.8 s under 1440 s.
It is a projection; the new head still requires hosted acceptance.
The guard stays at 1800 s; its 80% line stays at 1440 s.
Independent validation jobs ran alongside these replicas on disjoint CPUs.
The render default retains all eighteen `[LAW]` phases with no behavior change.

The #657 render-harness correction took 809.21 s in a cold local replay.
Both model builds, both clean legs and all five default controls passed.
The shipping leg passed 266 checks; the multi-stream leg passed 71.
The run used release 5.050, four CPUs and `VERILATOR_JOBS=2`.
Its outer make was serial:

```sh
env -u MAKEFLAGS taskset -c "$FOUR_CPUS" make -C tb/verilator/milan_dp_render
```

The local margins are 630.79 s to 1440 s and 990.79 s to 1800 s.
The candidate's hosted timing remains pending publication.
The earlier hosted figures above do not establish its hosted acceptance.

The diagnostic `tb/verilator/follow_ring/trace_table.py` counts duplicate and skip frames
from the harness's counter events, with declared recentres in a separate column.
Run the harness with `--trace` to emit those absolute event records.
The table marks older margin-only logs as lacking event evidence.
A margin rise is not a measured slip.
Run `python3 -B tb/verilator/follow_ring/test_trace_table.py` for the diagnostic
controls: a declared action, genuine duplicate and skip frames, simultaneous
action and slip, half-open time bins, and the older margin-only probe.
Decimal origins, bounds and steps use exact rational arithmetic.
Event and PDU timestamps obey the same inclusive-start, exclusive-end bins.
Regressions distinguish both sides of decimal boundaries without grace intervals.
Servo snapshot comparisons also retain exact timestamps.

Highlights: `milan_dp` drives the **whole `milan_datapath` wrapper** (the
LiteX integration boundary - CSR ID read, scratch-word readback, byte-exact
TX/RX); `pp_shadow` is the suite that **grades** the protocol processor as this
device's control plane, and since 2026-08-13 it is the only control-plane suite
of any kind; `controller_rate` is the gating regression born from the
control-rate boundary; `cbs`/`ptp` check
arithmetic against independent reference models (10⁴-10⁵ checks each).

The `milan_dp` default `run` retains nineteen ordinary commands in this order:
`obj_dir`, `obj_notify`, `obj_crflic`, #774's `obj_tspec8`, processor #202's
`obj_sidmove` and `obj_sidmove8` (#799), `obj_dynmap`,
`obj_nxn`, `obj_nxndv`, `obj_nxn8`, `obj_nxn4c`, `obj_nolpf`, `obj_prune`,
`obj_ax1x1`, `obj_aclk`, #637's `obj_maprec8` and `obj_maprec4`, the
starved-write `obj_drain` (#1154), then #839's `obj_bootsa`.
All run through the two-child pool after their builds.
`SIM_JOBS=1` runs that same inventory sequentially.
The nine `sim_nxn` legs write unique `milan_nxn_*` scratch directories.
`obj_dynmap`, `obj_maprec8`, `obj_maprec4` and `obj_drain` also write a unique `milan_nvm_*` window directory each.
Each contains images, a generator log, and eleven builder files.
The generated shape header stays inside that private directory.
The two `sim_sid_move` legs each write a unique `milan_sidmove_*` scratch directory.
It holds the shape's image and its generator log, and is removed once the image is read.
Timestamp and file-operation audits found no repository writes.
The other eight legs write no data files.
Disjoint private write sets need no exclusive marks.
Presence of `MILAN_COUNTER_FRAME_OUT` still serializes the entire ordinary set.
The #508 GET_STREAM_INFO checks stay in `obj_notify`.
The #653 `[UNB]` unbind checks run there too.
The #443 render CSR checks stay in `obj_aclk`.
Their focused `notify`, `gsi-mutants`, `unb-mutants` and `render-csr-controls` targets remain available.
The #658 `dynmap` leg runs in the pool; its focused `dynmap` and `dynmap-mutants` targets remain available.
So do #637's `maprec8` and `maprec4` legs and the `drain` leg, with focused targets of the same names.
The `gptp` and `gptp-lat` prerequisites run before the ordinary pool.
The render-law mutation controls run after it succeeds.
The `gmstep` leg and its default controls left `run` for wall clock (#621).
They run in the `milan_dp_gm_steps` suite, through this suite's `gmstep` recipe.
Explicit mutation campaigns above retain their separate targets and full inventories.

**The processor submodules serve more suites than name them.**
`milan_datapath` instantiates `KL_pp_shadow` unconditionally, so `pp_shadow`
and `milan_dp` resolve `protocol-processor/hdl`. Both of them also resolve
`gptp-processor/hdl`, as do `gptp_ab`, `gptp_plane`, `gptp_shadow`, `gptp_tables` and
`tsn_fuzz`: `milan_dp` keeps one source list for all of its legs, and `pp_shadow` takes
that same list from `make -C ../milan_dp print-srcs`, so a suite can need a
submodule its own Makefile never names. Grepping the Makefiles is therefore
not the census; the expanded recipe is, so read it with `make -n` in the suite
and the line continuations joined. Both processor remotes use anonymous HTTPS.
Run the Section 0 command,
`git submodule update --init third_party/verilog-axis protocol-processor gptp-processor`,
before building any of them. The CI workflow initializes the same three before
the full sweep.


### 0.1 Coverage map — the module ↔ spec ↔ test matrix

[`docs/traceability/MODULE_MATRIX.md`](../traceability/MODULE_MATRIX.md) maps
**every** `hdl/` module to its spec family, the clause(s) it appears against,
and the testbench(es) that compile it — with a top **⚪ untested** list that
makes coverage gaps visible (roadmap item-3 per-module traceability). It is
**generated** from the RTL tree + the TB Makefiles + the tsn_fuzz campaign, so
it never drifts: `make matrix` regenerates it and `make matrix-check` (run by
`make` in [`tb/verilator/tsn_fuzz/`](../../tb/verilator/tsn_fuzz)) fails if the committed copy is stale. Each
spec-family leaf dir carries the same table as `README-tests.md`.

### 1.0 `tb/verilator/tsn_fuzz/` — the field-validation campaign (AAF only since 2026-08-13)

Co-simulation campaigns that drive the **real RTL** with spec-modelled traffic
and grade every field of every message. tsn-gen supplies the field/constraint
model; the campaign builds real wire frames, reads DUT state in-band, and gates
on state stability.

| campaign | DUT | covers |
|---|---|---|
| `make aaf` | parser→rxmon→depacketizer | the listener **accept verdict** graded on the parser's own pre-match counters, per-field verdicts, wire-truth channels, **lock survival** |

> **The four 1722.1 campaigns are DELETED, and that is a coverage loss.**
> `make aecp`, `make adp`, `make acmp` and the `legacy` smoke driver fuzzed
> `KL_aecp_top`, `adp_advertiser` and `KL_acmp_listener` — RTL that no longer
> exists in this tree. Nothing replaced them: **there is no field-level fuzzing
> of ADP, ACMP or AECP in this repository any more.** ADP and ACMP are the
> protocol processor's and are exercised end-to-end by `pp_shadow`, which is a
> different and much coarser thing than a per-field campaign — do not read
> `pp_shadow` as inheriting their coverage. **AECP is now a real fuzz target
> again, and an unfuzzed one**: the landed uCPU has a response contract (the
> conformant `NOT_IMPLEMENTED` echo), three `READ_DESCRIPTOR` status paths, an
> opcode-specific `BAD_ARGUMENTS` rule and two silent-refusal rules — all of
> which a malformed-frame campaign could grade, and none of which any campaign
> grades today. It is not a *command* fuzz target: there are no getters or
> setters to fuzz values into. The AAF campaign survives untouched because it
> fuzzes `hdl/ieee1722`, which is data plane and was not replaced.

Run `make` in that directory. A focused local run **skips cleanly** when
tsn-gen is absent, so the harness remains buildable without the generator.
The skip is declared, not silent: the suite prints a `SUITE-SKIP:` line that
`scripts/suite_tally.py` lists in its output, so a smaller total says why. The
suite still reports the two traceability contracts it checks on every run, and
those — not the marker — are what keep it out of `NOCOUNT`; a declared skip
never excuses a suite from producing a count. CI builds
the public `tsn-gen` revision pinned by `TSN_GEN_REV` in
`.github/workflows/rtl.yml`, exports `TSN_GEN_ROOT`, and runs the 164-check AAF
campaign.

A missing, truncated or reworded campaign tally is still fatal, but it is worth
saying *why*, because the reason changed. It used to be fatal by accident: the
suite printed no shape the tally knew, fell to `NOCOUNT`, and stopped the sweep.
Giving the suite an unconditional two-check floor removed that backstop — the
floor clears `NOCOUNT` on its own, so a reworded campaign line would have
dropped 164 checks from the headline with everything green. So the suite's
`aaf` target now requires one of exactly two outcomes, a readable tally or a
declared skip, and fails loudly on anything else.

**No check total is quoted here on purpose.** The campaign ends by printing its
own `N pass, M fail, K known gaps` line, and writes that same line into a
`TEST_RESULTS.md` **in the folder of the RTL it validates**
([`hdl/ieee1722/avtp/doc/`](../../hdl/ieee1722/avtp/doc)) — so a block's
verification status is visible from the block itself and there is no
hand-maintained copy to drift. A second copy here rotted once already: this
page carried a total and a per-campaign breakdown that were both a campaign
behind the suite. Current tally, full rationale, the tsn-gen wire-layout caveat
and the tracked gaps: [`tb/verilator/tsn_fuzz/README.md`](../../tb/verilator/tsn_fuzz/README.md).

### 1.1 Suite index — reconciled against the tree 2026-08-13

[`scripts/run_all_suites.sh`](../../scripts/run_all_suites.sh) runs the default inventory under [`tb/verilator/`](../../tb/verilator).
Regression directories require a `Makefile`; `milan_dp_gptp` runs separately.
The manual `nvm_capture_cpu` measurement is the Makefile exception.
Its LiteX tree, CPU netlist and pinned RV32 SDK are prerequisites.
The separate `scripts/check_nvm_capture.py` gate needs neither compiler nor simulation.
It regenerates capture counts and checks clocks against measured inputs.
The [firmware service-budget sibling](../../tb/verilator/fw_service_budget/README.md)
has a default Makefile target for its portable oracle and device controls.
Its full product-CPU measurements are explicit runs with the same prerequisites
as the capture measurement; the default target does not regenerate timings.
**Run the suites for verdicts; this page omits them.** The last
whole-tree sweep recorded here (2026-07-26, Verilator v5.050, 55/55 green)
described a tree that no longer exists — twelve of the suites it graded have
since been deleted — so quoting it would be quoting a measurement of a
different design. Its check total was also an under-count: that total came from
`grep -o 'checks: *[0-9]*'` and suites do not all print that string (the tree
emits five summary shapes, and 29 of 57 suite logs matched none of them and
contributed a silent zero — shown by adding 66 assertions to a suite and
watching the printed total not move). Rerun the sweep for both figures.

With no options the script remains the mandatory serial local sweep. Its
preflight runs `scripts/suite_shards.py --selftest`, and so does every hosted
worker's ownership step before its suites. That self-test refuses to start until the selector's
`SUITE_SECONDS` (in `scripts/suite_durations.py`) names every default suite, so a change that adds a suite first
records a provisional figure for it, by the new-suite steps in the selector's
docstring. GitHub runs thirty-one isolated `--ci-pieces --shard INDEX/31`
workers to reduce wall time. `--ci-pieces` expands eleven long suites into
driver-derived case partitions, so `milan_dp` runs as eight legs on separate
workers, and the last worker runs media-clock leg A, `milan_dp_mclk__0`,
alone. The workflow template's six-worker matrix is generator input only;
`scripts/ci_gate_workflows.py` writes the thirty-one-worker workflow from it
([CI workflow policy](CI_WORKFLOWS.md#exhaustive-validation)). GitHub then
keeps `verilator-suites` as a small aggregate required check. That aggregate
requires every divided suite's case union, compares the uploaded log names with
the live default suite inventory, and fails on a missing, unexpected, or
multiply-owned suite before trusting the combined tally.
`scripts/run_all_suites.sh --ci-pieces --shard 0/31 --list` shows a worker's
deterministic selection without building it; sharding is a scheduling detail,
not permission to validate only one worker's share locally.

**Case start order in a piece.** `scripts/ci_make_cases.py` runs a piece's
cases on two workers. It starts them longest first by its `CASE_SECONDS`
table, and prints and records every result in driver order. So a piece's
transcript and receipt do not depend on the table, and a stale figure can only
slow a piece, never change a verdict. A case missing from the table starts
last, in driver order. The figures are each case's `exec-<case>` alone on one
core of its own, in CPU seconds; only their order is used. Retake them after a
change that moves a case's cost by more than its neighbours': build every case
(`make -C tb/verilator/milan_dp ci-prepare build-<case>...`), then time each
`make -s -C tb/verilator/milan_dp exec-<case>` pinned to one core.
`scripts/ci_make_cases_selftest.py` refuses a table entry that names no live
case. `media_phase`'s figures (#998) are each `cases` case's log span in one
`make -C tb/verilator/media_phase`, three at once on four CPUs: wall seconds of
its one single-threaded simulation, which only order the starts likewise.

> **This table SHRANK on 2026-08-13, and that is the first time it ever has.**
> The standing rule was that every round grows it. Thirteen suites — `aecp`,
> `aempatch`, `acmp`, `acmp_lstn`, `persist`, `adp`, `adp_advertise`,
> `adp_parser`, `lwsrp`, `lwsrp_ctx`, `lwsrp_rx`, `lwsrp_tx`,
> `lwsrp_switchpdu` — were deleted with the RTL they graded, together with the
> `csr` suite's `obj_live` leg and the four 1722.1 `tsn_fuzz` campaigns. **What
> each of them proved is now unproven by anything in this tree.** In
> particular: byte-exact AECP response goldens, the per-index getter/setter
> sweeps, the AEM dynamic-state patch port round trip, the KLJ1 saved-state
> journal decode + replay, the ADP receive `%Error-ENUMVALUE` gate, and the six
> lwSRP applicant/registrar/walker suites. `pp_shadow` does **not** inherit any
> of it — it grades the processor's presence, its RX classify→serializer path,
> its class-D fabric face, the MAAP adapter and the anti-wedge invariant, which
> is a different question from "does this PDU field decode per the clause".

Since 2026-07-28 the tallying lives in
[`scripts/suite_tally.py`](../../scripts/suite_tally.py), which knows every
shape in the tree and — the point — **fails the sweep on a count it cannot
read**. A suite that reports no count, or reports one in a shape nobody taught
the tool, is an *unknown*; the sweep says so and exits non-zero rather than
folding it in as a zero. That is the same rule as *a structural zero is not a
measurement*, applied to the instrument instead of the design. A new suite is
therefore correct by default or loud, never silently uncounted.
Run `python3 scripts/suite_tally.py --selftest` to see both verdicts fire.

A third thing the tool reports but does **not** treat as a verdict: a
`SUITE-SKIP:` line, by which a suite declares that an optional campaign ran
nothing. It is listed so a reader can see why a total is smaller, and that is
all — it adds no checks and does not clear `NOCOUNT`. Letting a marker clear it
would make the verdict a suite's own to declare; measured on a real sweep,
replacing one suite's log with a lone marker hid 72% of the checks behind a
green run. A suite that must skip reports the checks it *did* run instead.

Two more things the sweep now refuses to guess at:

* **Concurrent sweeps.** Every suite builds into a fixed `obj_*` directory
  inside its own `tb/verilator/<suite>/`, so two sweeps in the same tree
  compile into the same objects and contaminate each other's totals. A second
  sweep is now REFUSED (exit 91) instead, naming the holder; `--wait` queues
  behind it. Separate worktrees have separate roots and do not block each
  other — point `SUITE_SWEEP_LOCK` at one shared path to serialise them all.
* **Suites killed by the wall clock.** Each suite runs under `timeout`, and any
  non-zero status used to be recorded as a *failing suite* — so under CPU
  contention from parallel lanes a healthy suite
  was reported as a test failure, costing someone a hunt for a defect that did
  not exist. That case is now its own `TIMEOUT` verdict (exit 92): not a pass,
  not a failure, an unknown. Raise it with `SUITE_TIMEOUT`.

**This table is not the authority — `ls tb/verilator/` is.** It names every
suite the tree carried on 2026-08-13 and what each is for; run the sweep for
verdicts and for check counts.

| suite | what it is for |
|---|---|
| [`tb/verilator/aaf`](../../tb/verilator/aaf) | — |
| [`tb/verilator/aaf_audio_loop`](../../tb/verilator/aaf_audio_loop) | — |
| [`tb/verilator/aaf_clock_meter`](../../tb/verilator/aaf_clock_meter) | `KL_aaf_clock_meter` (#629), the selected AAF input's media clock from its presentation times: every meter row of the [media-clock following design](../design/MEDIA_CLOCK_FOLLOWING.md#simulation)'s test plan against `KL_crf_rx` on the equivalent CRF stimulus, and the servo with the meter in front of it over 180 s (`sim_servo.cpp`). `make` runs both, then `mutants.py`, whose named defects each must fail its row; among them the five meter rules the PR #634 round-1 review showed no check could fail (the deviation verdict deferred to PDU 15, a listener change keeping a held lock, a gap not breaking the settle run, the bind edge clearing a held lock, zero channels accepted), each now graded where it lands, and the round-2 reviews' probes of the largest deviation's level (M1: cleared at every era start and while not following, kept by a data restart, no deviation for the PDU after a gap, saturating at 65,535 ns) |
| [`tb/verilator/aaf_latency_taps`](../../tb/verilator/aaf_latency_taps) | the per-stage TX/RX latency taps |
| [`tb/verilator/adp_tx`](../../tb/verilator/adp_tx) | `adp_tx_arbiter`: the generic 2-in-1-out AXIS arbiter, which SURVIVED the control-plane deletion because the data lane uses it too. Strict priority at both values of `HI_SRC_P` (#1106), the lower classes' bound graded on the two cascaded MAC-side merges at 1 Gb/s and 100 Mb/s against the MAC's ten frame slots and 513-beat payload, on a model built for each shipping image's MAC figures (AX7101 and Arty), under full load, after a control warm-up and with class A released as the gate opens, behind ctl_tx_mux, the control lane's frame FIFO and gasket and the MAC's lower-frame gate (#1118), every frame tracked through data, keep and last to an empty path, every watchdog graded quiet at both rates and its window checked against the product's and its longest stretch, the review's 100 Mb/s trace, and class A's wait behind maximum control frames into a MAC that takes every beat, after a control grant and during the FIFO's backpressure, both shipping shapes' class A bursts behind a maximum lower frame and behind nine whole frames in the MAC, the first refusal coming with ten whole frames held, a recovery that starts with one lower frame inside the MAC and closes the gate on every clock of it, and the gate's timeout and count limit read from `milan_datapath.sv`'s expressions and graded never to fire on the longest stay, and an MRPDU committed behind a full frame FIFO and a full SRP ring, and another channel's record behind every ring, each leave the line within `ctrl_loop.h`'s `T_egress` for it (#1121) (`sim_trunk.cpp`); the frame FIFO alone, `KL_ctl_tx_fifo` (`sim_fifo.cpp`: full on a held last beat, the wrap, a reset, a closing beat, the oversize drop, its output valid on every clock from a frame's first transfer to its last and a refused beat held unchanged until taken, and `fifo-depth`'s refusal of 190 beats); the gate alone: its position count, its bounded counter, a timer that reports a lost frame once and never reopens it, the stuck flag, a full recovery that closes it on its first clock and opens it empty the clock after, the MAC crossing's two-clock release lag, whose destroyed frames it never counts, and a reset of the sys side alone, after which no end opens it until a whole one (`sim_gate.cpp`); the arbiter's watchdog under recovery, which still closes a source silent in its locked frame and reports no stall (`sim_super.cpp`); a gPTP frame torn as the guard's reset starts, on the two MAC-side merges and the gate wired as the datapath wires them, against the fixed-rate crossing and the gmii_mii boundary: closed inside a completed episode with nothing sent, control and class A prompt after the release, gPTP's next frame whole, the close beat on each release edge -1 to +3, the short reset's stated limit, a sys-only reset after which the gate holds the next control frame until a whole one, and `gptp_ctl_mux`'s drain setting read from `milan_datapath.sv` (`sim_torn.cpp`); and a mutation campaign that restores round robin, cuts the control lane through its FIFO, pauses its output a clock on resuming a refused frame or drops valid after a refusal, loses a tail, a final lane or the overflow, builds a window shorter than the product's (#1115), or breaks or drops the gate, miscounts it, lets its timer reopen it, ignores its recovery, or derives its timeout from the wrong rate, clock or frame (#1118), or counts what the crossing destroys, forgets on a sys-only reset, breaks the gate's quarantine after one, pauses the abort under recovery, times the parked close beat, or drains gptp_ctl_mux after its abort, in the bench or in `milan_datapath.sv` (#1137) |
| [`tb/verilator/aes3`](../../tb/verilator/aes3) | the AES3/S-PDIF ser/des family |
| [`tb/verilator/avtp_parser`](../../tb/verilator/avtp_parser) | the listener ACCEPT VERDICT at every shipping shape; carries the entry-0 blocker guard (T6) |
| [`tb/verilator/avtp_rxmon`](../../tb/verilator/avtp_rxmon) | the flat `KL_avtp_rx_monitor` and the N=4 `KL_avtp_rx_monitor_ctx` stack, then the #640 M6 lockstep leg: the context engine beside its pre-change reference (`reference/`, the module of dev `e8454e27` with its name changed and #762's silence interruption and stop rule, and #765's channel-count compare, #775's sequence advance on a discarded PDU and #948's frame-size compare, applied in the engine's own lines) at N=1 and N=8. Every output and one GET_COUNTERS read are compared in every cycle, and four read-modify-write hazards carry their own oracles: same-stream back-to-back updates, an update colliding with a read, wrap, and a reset during an update. Its `[SI]` cases grade #762's STREAM_INTERRUPTED rules by count, never against the reference: a silence that unlocks a bound, started stream counts once, a sequence gap counts once, an unbind counts nothing, a stopped stream's silence counts nothing, STOP with live traffic counts nothing and a silence after START counts again; a stopped stream's sequence gap counts nothing (its SEQ_NUM_MISMATCH still counts), a started stream's gap counts once, after START a gap counts again, and at N=8 another stream's STOP leaves the gap counted. Its boundary sweep lands an unbind, and a STOP, on every cycle from 12 before to 24 after the silence's expiry edge, which the harness derives from its own reset, the 1 ms grid and the observed last accept, on an idle engine and on one held or yielding to PDU traffic: after the expiry the silence counts once, on or before it never. A second sweep lands a STOP, and a START, on every cycle from 4 before to 20 after a gap PDU's pulse, idle and with the walker occupied: the gap counts once exactly when the stream is started on the edge its accept verdict rises. `lockstep_mutants.py` requires a lost increment, a torn read, a wrong stream index, a missed reset, an uncounted silence, an uncounted gap, a counted unbind, an unbind that erases an expired silence, a counted stopped silence, a STOP read at the walk, a counted stopped gap, a STOP that disarms the gap until the next bind and a gap's stopped state read one cycle late each to fail its named check; each #762 defect is planted in the engine and the reference alike. Its `[UF]` cases grade #765's current-format compare: a matching PDU is accepted, while another channel count, or a high channels_per_frame bit, counts UNSUPPORTED_FORMAT and is discarded. The compare follows the format a controller sets, on stream 0 and on an LCTX-configured stream. Its `[SQ]` cases grade #775 with one PDU of another channel count, carrying a toggled mr, tu and a late or early timestamp, which has no accept verdict, emits no payload and counts UNSUPPORTED_FORMAT +1, at five points of a stream. Mid-stream on a locked, settled stream, its sequence_num becomes prev_seq while wire_chans and LAST_TSD keep their values; over the following observation intervals SEQ_NUM_MISMATCH, MEDIA_RESET, TIMESTAMP_UNCERTAIN, LATE_TIMESTAMP, EARLY_TIMESTAMP, STREAM_INTERRUPTED and MEDIA_UNLOCKED hold and FRAMES_RX counts the accepted PDUs only; and a gap of one after it counts SEQ_NUM_MISMATCH and no STREAM_INTERRUPTED, so the gap is measured from the off-format PDU's sequence_num. First in a fresh era, on an unlocked stream, it leaves the stream unlocked and counts no MEDIA_LOCKED, and MEDIA_LOCKED counts once at the first accepted PDU after it. Inside the settle window, with one PDU of it left, a gap at that PDU counts nothing and the next gap counts SEQ_NUM_MISMATCH once, so the reject neither shortens nor restarts the window. On each side of the mr seed: first in a fresh era, it leaves the seed clear and the era's first accepted PDU, carrying mr = 1, counts no MEDIA_RESET; on a seeded stream whose mr reference is 0, it leaves the seed set and the next accepted PDU, carrying mr = 1, counts MEDIA_RESET once. So a reject that sets the mr seed, clears it, or writes its own mr into the reference is graded through MEDIA_RESET. `[SQ]` does not grade the 100 ms silence watchdog across a reject. `format_mutants.py` requires five compare defects and seven #775 defects each to fail its named check: no advance, an accepted PDU's whole MON_STATE, the timestamp-word walk, and four planted as the same defect in the engine and the reference: a reject that sets media_locked, one that steps the settle count, one that sets the mr seed and one that clears it. For each of the four it builds the N=4 stack from the planted engine, which must fail its named `[SQ]` check, and the lockstep leg at N=1 and N=8 from both planted copies, whose result it prints as measured and does not grade: the lockstep compare cannot see a defect in both copies, and passes. Its fan-out leg (`make fanout`, #948) binds one talker stream to two, three and then all eight inputs of the stack at N=8 (IEEE 1722.1-2021 8.2): each input accepts, counts and receives every PDU, byte for byte under its own index; an unbind leaves the others receiving; each input judges the one PDU against its own format and counts a sequence gap on its own; two streams back to back reach their own inputs with nothing dropped; and a frame no input accepts, or one cut off its payload on the beat the parser matches on, reaches no input, also when three such frames wait behind a committed PDU's eight verdicts; the cut frame is a DEPKT drop for each input. A dense burst to eight inputs overflows the frame store, and every PDU an input accepted is then delivered to it, in order, or counted as one of its own DEPKT drops; a longer one with idle cycles inside each frame, which keeps the walker busy while the monitor queues every PDU, does the same with more drops per input than a pending DEPKT tally holds before its drain. A PDU whose stream_data_length is not an input's frame size (channels x samples_per_frame x sample octets) counts UNSUPPORTED_FORMAT at that input, which receives none of it, while the valid PDUs around it arrive whole; two inputs of different frame sizes on one stream each take only their own size. Frame sizes that are not whole beats, every remainder 1 to 7 (81, 66, 99, 60, 93, 70 and 63 octets, untagged and behind a C-VLAN tag), reach each of two inputs as ceil(length/8) zero-padded beats with one tlast, with another stream's PDUs between them, and a frame that ends short of its stream_data_length is counted by each input but delivered to none, one DEPKT drop for each. Frames of eight, nine and ten beats, the Ethernet minimum up to 80 octets, every payload remainder and the 1-channel 48 kHz Base format among them, untagged and tagged, two back to back, reach each of two inputs whole with another stream's PDUs between them: their tlast comes before the monitor's enqueue pulse, three cycles after the tap carries the frame's eighth beat (the parser's input register, its registered match, the monitor's registered pulse), and the depacketizer's store takes the tap that much later. `fanout_mutants.py` plants twenty-three defects across the parser, the engine and the depacketizer, each failing its named check. Its depacketizer leg (`make depkt`, #948) drives `KL_aaf_rx_depacketizer` alone at four inputs, with no payload lead and with the datapath's: every payload length 1 to 72 and 184 to 200, and 1000, 1001 and 1983, untagged and tagged, with and without octets after the payload, to no input, one, two or four, under no stall, random stalls and stalls at each PDU's last two beats, each followed by an ordinary PDU to another input. Each accepting input receives the PDU as one frame of ceil(length/8) beats with tlast on the last alone and its own index throughout, the passes lowest first; a stalled beat holds; and `pdus_o` and `pdu_out_p_o` count each pass. Frames that end short of their payload, by words or by octets of the last beat, are read out to no input and counted in `drops_o` and `drop_p_o`. Frames of eight to ten beats, every payload length that fits, with the enqueue pulse three cycles after the eighth beat (after their tlast) and one cycle after, each reach their inputs whole, an unqueued frame between them reaching none; the 1-channel 48 kHz Base PDU is three beats with one tlast. With bubbles on the tap, tvalid low or tready low holding a beat, and the pulse three cycles after the accepted eighth beat, every length 1 to 72 and 192 still reaches its inputs whole. `depkt_mutants.py` plants eleven defects, each failing its named check, among them the hold-only tail whose last word is popped with the beat before it and the store taking the tap as it comes. The lockstep leg hands the engine each match as a one-bit vector, so with one binding per stream the engine stays cycle-equal to its reference. |
| [`tb/verilator/avtp_stream`](../../tb/verilator/avtp_stream) | — |
| [`tb/verilator/capture_coherence`](../../tb/verilator/capture_coherence) | **#617, every Talker AAF column carries one TDM frame.** The junction leg binds the real TDM8 master, media NCO, grid aligner, `KL_chan_map_capture` and packetizer at the shipping 1x1 TDM8 shape and a 50 MHz axis clock, shifts the #451 pattern into the TDM data pin off the master's own bclk and fsync, and decodes every AAF column: one whole beat of the true 391/1591 plan and several of +/-1000 ppm plans at INTERNAL, then CRF: locks at sixteen phases on the true plan and at four on +/-50 ppm plans, and the aligner's engagement PLACED against the walk's crossing (calibrated per plan) every cycle across +/-32 of it and every 16 round the frame on the true plan, every 4 across the +/-50 ppm acquisition band, every quarter cycle at 64 sub-step phases across the crossing at -50 ppm (where the aligner's trim updates land on the NCO's terminal count), and the approach to the settled lock at +/-80 and +/-100 ppm (the converged lock is recorded in longer runs). The wrapper binds `milan_datapath`'s own keep-off declaration, copied out of the datapath source at build time, and the build refuses a datapath whose aligner instance binds anything else. It grades the columns, each walk's frame against the frame its tick takes (no added sample of latency), continuity, beat crossings and the CRF law (slips only while an engagement acquires, net zero, none in the lock; the engagement window derived from the relative rate), the junction counters against each walk's own repeat or skip, and prints the #451 torn-state table and each pair's sample age. The `dp` leg runs the same bench through the whole `milan_datapath` on the shipping shape, reading the frames at the MAC, with its own placed band, and since #632 grades every AAF timestamp at the TDM pins (`[PIN]`): each slot's MSB pin instant less its slot offset is the stamp less the presentation offset, inside +/-5 % of Ps and inside the marker latency's derivation, and every domain media event is a frame's sync instant. Since #773 that stamp less the offset carries 8 periods more (the crossing estimate and Milan's fixed delay), and the leg runs the CRF output beside the talker, at 2 ms and at 125 us on both outputs (`DP-CRF125-0..7`, the offsets poked into the processor's stored rows through `ptoff_public.vlt`), grading every PDU's hand-over at the MAC port: `[WIRE]` at or before the timestamp less the offset (the CRF output's as applied) and after it less 125 us (IEEE 1722-2016 4.3.3 Equation (1), 10.7 Equation (14)), `[GRID]` every AAF stamp less its offset and 8 periods and every CRF stamp less its offset and TC a domain media event's instant, and `[HOLD]` no AAF stamp more than 2.126 ms after its hand-over (Milan v1.2 4.4.2.1). `mutants.py` then builds in parallel, one build per CPU, and requires thirty-two defects each to fail a named check: the per-pair hold law of `ce550952`, an unsnapshotted walk, a first-pair close, a late publish, an unwritten stage, a walk ignoring the coincidence law, the round-1 snapshot instant, the round-1 counter law, the round-1 aligner binding (in the wrapper and in `milan_datapath`), the default keep-off, an undelayed aligner tick, `milan_datapath`'s keep-off halved to 128 cycles (the +/-50 ppm bands), a literal keep-off bound to `milan_datapath`'s aligner (refused by the build), the NCO's `==` terminal compare (in `media_nco` check 10 and under the sub-cycle sweep), a one-pair frame length in `milan_datapath`, a close that ignores the frame length (`chmap_capture` [F1]), and a queued tick that snapshots never or at the tick (`chmap_capture` [Q]); and for #632 the live PHC at the walk, the time base latched at the tick (caught at the engagement placed on the walk's crossing), the marker latency's frame and write terms each dropped, and the walk's instant latched at the snapshot instead of loaded with its frame (`chmap_capture` [F]); and for #773 the AAF lead dropped, the fixed delay one period short (7 periods), the AAF stamp 125 us late, the CRF TC dropped and one period short, the CRF stamp 125 us late, and a fixed delay past 125 us (refused by the build). The dp recipe must also build under an inherited `MAKEFLAGS=w`, and a planted syntax error must print its compiler error: a failed build prints the tail of its own make and compiler output |
| [`tb/verilator/cbs`](../../tb/verilator/cbs) | CBS arithmetic vs a fixed-point replica and an ideal 802.1Qav model |
| [`tb/verilator/cdc`](../../tb/verilator/cdc) | — |
| [`tb/verilator/chi`](../../tb/verilator/chi) | the control host interface window (#1096): `KL_chi_regs` on its own at two forms (identity, features and shape, the directory walk, read-only words, a partial strobe and a wrong reload key refused and counted, the interrupt summary per source, `HOST_AGE`, the PHY pin slots), then `KL_chi_top` at four forms, the soft core's and a hard core's included, through a host model on its Wishbone or AXI4-Lite slave with CSR and memory slave models (the directory walk to each block, CSR routing, holes, a partial strobe per block, the interrupt summary, the mailbox's interrupt source right behind its clear, the reload key, the PHY pins, the record mover both ways through its registers or its ports, reset with a transfer half taken and a stray late answer, and on AXI4-Lite no slave output that follows an input in its cycle). `make` then runs 19 planted mutants, each caught by its named check. The mailbox suite also runs through the wrapper (`tb/verilator/mbx`, `run-wrap`) |
| [`tb/verilator/chmap_capture`](../../tb/verilator/chmap_capture) | `KL_chan_map_capture` against the real packetizer (routing, remap, loopback replay, TDM frames, and since #632 each walk's frame instant at every inject through the coincidence law and a queued tick, `[F]` and `[Q]`) and the [NC] netlist decode pin, then the #640 M6 lockstep leg: the crossbar beside its pre-change reference (`reference/`, the module of dev `e8454e27` with only its name changed) at 4 and 32 pair slots, every output compared in every cycle. The source table resolves every entry class by value, and back-to-back loopback beats on mono, three- and eight-channel wires replay every event once, in order. `lockstep_mutants.py` requires a row decode that drops the half bit, a beat bank whose write slot never advances and a swapped commit form each to fail its named check |
| [`tb/verilator/chmap_render`](../../tb/verilator/chmap_render) | — |
| [`tb/verilator/classifier`](../../tb/verilator/classifier) | — |
| [`tb/verilator/clkvalid`](../../tb/verilator/clkvalid) | `KL_ptp_clock_validity` — the AVTP `tu` verdict, two shapes |
| [`tb/verilator/cls`](../../tb/verilator/cls) | classification incl. the reserved-DMAC control table and the tagged-0x22F0 negative |
| [`tb/verilator/controller_rate`](../../tb/verilator/controller_rate) | the gating regression born from the CBS datapath bug |
| [`tb/verilator/counter_query`](../../tb/verilator/counter_query) | `KL_counter_query`, the GET_COUNTERS answer face, at five shapes, one with more inputs than outputs, against a reference model on every clock: every word of every row and of the indices with no row, the read ports' index and column, the beat taken on its fourth clock, a selector change on the accepting edge, the answer from the counters of the clock before, reset; 20 planted mutants, each caught by its own check |
| [`tb/verilator/crf_rx`](../../tb/verilator/crf_rx) | CRF input counters and rate history; talker-only and both-end GM steps, including a 600 ms listener lag. Locked-sink validation errors retain lock but cannot extend the 100 ms timeout. The default gate includes `validation_error_unlocks`, `validation_error_refreshes_timeout`, tu, jump, refill, sample-edge and servo-validity mutants, and #762's STREAM_INTERRUPTED mutants run on the counter harness: an uncounted silence, an uncounted gap, a counted unbind, an unbind on the timeout edge and a counted stopped silence (`[762-ST]`, the stopped-input ruling). `[762-SG]` grades the ruling's extension to sequence gaps by count: a stopped sink's gap counts nothing (one SEQ_NUM_MISMATCH interval still counts), a started sink's gap counts once, after START a gap counts again, and a STOP or START on the gap's own edge decides it while one an edge later does not; its two mutants, a counted stopped gap and a STOP that disarms the gap until the next bind, are planted in the engine and in the harness's replica alike. Its `[FMT]` cases grade #765: an AAF PDU on the input's stream_id counts UNSUPPORTED_FORMAT and is discarded, and a matching CRF PDU is accepted, each with a planted mutant. Its `[SQ]` cases grade #775: an AAF PDU mid-stream, carrying a toggled mr, tu and a late or early reference timestamp, counts UNSUPPORTED_FORMAT +1, presents no timing point and advances the sequence cursor, so over the following observation intervals SEQ_NUM_MISMATCH, MEDIA_RESET, TIMESTAMP_UNCERTAIN, LATE_TIMESTAMP, EARLY_TIMESTAMP and STREAM_INTERRUPTED hold; a gap of one after it counts SEQ_NUM_MISMATCH and no STREAM_INTERRUPTED; and an AAF PDU first in an era seeds nothing. Its two mutants are a reject that does not advance the cursor and one that seeds it |
| [`tb/verilator/crf_tx`](../../tb/verilator/crf_tx) | — |
| [`tb/verilator/csr`](../../tb/verilator/csr) | the executable form of [REGISTER_MAP.md](../reference/REGISTER_MAP.md). Its `obj_live` leg is **deleted** - that leg drove the old control-plane windows live. The `obj_pps` leg re-runs the same harness with `PPS_P=1` (#260): the 0x548 block decodes in every build, but `PTP_PPS_CTRL[0]`, its RO built bit `[16]` and `PTP_PPS_WIDTH` are gated, so the default leg grades the **UNSUPPORTED** arm (a structural zero at `o_pps_enable` whatever software writes) and this one grades the supported arm, from one set of expectations rather than two that drift |
| [`tb/verilator/csr_page`](../../tb/verilator/csr_page) | the values of [REGISTER_MAP.md](../reference/REGISTER_MAP.md) against the compiled `milan_csr`: every reset value, by heading digit and by field bit, in both control placements, that each value printed X does change, and every read table; `plants.py` plants the defects that a reader of the RTL text gets wrong |
| [`tb/verilator/ctr_change_arb`](../../tb/verilator/ctr_change_arb) | `KL_ctr_change_arb`, the GET_COUNTERS change arbiter, at five shapes, one with unequal counts, against a reference model on every clock: each kind of source offered once on the next clock, a burst offered in round-robin order, no starvation, absorbed re-pulses, reset; 17 planted mutants, each caught by its own check |
| [`tb/verilator/datapath`](../../tb/verilator/datapath) | — |
| [`tb/verilator/eth_tx_reset`](../../tb/verilator/eth_tx_reset) | — |
| [`tb/verilator/clock_hold`](../../tb/verilator/clock_hold/README.md) | **#1335, a listener while PTP time is uncertain.** The rule of [Uncertain time](../design/MEDIA_CLOCK_FOLLOWING.md#uncertain-time) on the real depacketizer, meter, CRF receiver, servo, presentation queue and our own verdict, with the reference, the lock, the hold and the ports between depacketizer and queue as `milan_datapath` has them: thirty-four rows for a followed AAF and a followed CRF stream, each with its limits on rate, slips and their moment, silence, the samples heard, their order, the place at the end, unlocks and the hold. Twenty-eight planted defects show that the rows can fail |
| [`tb/verilator/follow_ring`](../../tb/verilator/follow_ring) | **#645 and #647**: the media-clock plane and the two listener rings it paces, the capture crossbar's loopback ring that `SLIP_LB` counts and the presentation stage (#632) on the domain's media event, on the real AAF meter, CRF receiver, servo, NCO and aligner. `milan_datapath`'s own decode, reference-mux, A2-a, settle-arming and settle-recentre glue is copied verbatim by `dp_glue.py`. The axis clock is 6.25 MHz with the aligner's gains scaled to keep its loop in sample units, and nothing is time-compressed. Every leg grades the [settle recentre](../design/MEDIA_CLOCK_FOLLOWING.md#settle-recentre): one per transient, 4.096 s after LOCKED under following; at most the declared transient's slips before it; after it, from the end of the PDU the loopback ring decided on, no loopback slip, the loopback ring centred, and the presentation stage on its law (every event once, in order, at the frame nearest its presentation time, no slip) after it and across it. `make` runs five legs: lane B8's INTERNAL-to-AAF set and its two stream-to-stream switches (each also slips nothing and moves the ring under 0.1 tick before its settle recentre), an INTERNAL serial-clock hold, bench lane B17's binds at INTERNAL (three of its ten cycles as measured, each bind's first PDU arming one settle recentre 2,048 ticks before it fires, no `SLIP_LB` change through B17's late bursts, the ring centred after it, then one bind under CRF following that arms nothing), the fine/paired pulls and the controller at four clock rates, the bind arm included. The explicit `make mutants` runs `mutants.py`: the settle recentre never pulsing, withheld from the loopback ring, firing on the aligner's band instead of 8 LOCKED windows, emptying the presentation stage too, W1 (a switch through servo IDLE), OVERSHOOT (the loopback target one past the depth, planted in a `CMAP_SRC` copy of the capture crossbar), and the bind arm removed, keyed on the bind's rise instead of its first PDU, or ungated under following, each failing a named check; the full list of sixteen, with the check each must fail, is the controls column of the [test plan](../design/MEDIA_CLOCK_FOLLOWING.md#simulation). `make sweep-b8` (16 set phases at no lateness, 0 to 5 us and 0 to 60 us), `sweep.py b8 --jitter-us 2 --tail-us 24 --tail-p 1e-4` (the rare tail) `sweep.py b8 --jitter-us 60` (the ruled 0 to 60 us envelope) and `make sweep-pullin` (16 feed phases at holds of 52 and 56 us) and `make sweep-bind` (all ten B17 cycles at 16 first-PDU phases, without lateness and with 0 to 5 us) are the campaigns: every run graded. Every arrival campaign requires at least one tick on both the empty side (first-event push to pop) and the full side (slot freed to reused), for the ruled 16-entry ring with target 11. |
| [`tb/verilator/gptp_ab`](../../tb/verilator/gptp_ab) | **#884**: how well the fabric gPTP plane keeps time against a modelled peer, as slave and as grandmaster: offset, lock time, turnaround, the stamps' errors, a flood of requests, a change or loss of the grandmaster and a lost link. `make` holds one short run to its limits, `make figures` prints the whole table |
| [`tb/verilator/gptp_plane`](../../tb/verilator/gptp_plane) | the plane's servo closed over the REAL `timestamp_counter`: an engine rate write becomes a counter addend and a phase write becomes a step |
| [`tb/verilator/gptp_shadow`](../../tb/verilator/gptp_shadow) | the plane slice: RX tap, TX lane, pairing, publication, and since #360 the ledger's own laws - a record that is not this frame's, the seal that waits for the observer's echo, an aged head that is not retired, and the recovery demand that only a completed episode discharges, and since #1137 the departure fence on a beat taken on the clock its hold rises and on a frame it holds whole (#714). `make` runs the suite then `mutants.py`, which also RECORDS the defects this slice cannot see and where each is carried instead |
| [`tb/verilator/gptp_tables`](../../tb/verilator/gptp_tables) | **#640 lane M7**: the five plane tables that changed storage form - the two frame FIFOs' lane fields, and the egress ledger, result queue and timer deadlines in distributed RAM - each compared every cycle, inside the real slice, with a reference in its previous form, under a protocol peer and a seeded mix of bursts, stalls, held records and warm resets. A test-only slow-engine phase holds results in their queue, and every transmit lane count 0 to 8 is driven through the plane's decode. A value census prints each column's distinct values; a column with one value must be declared, with its reason, in `one_valued.tsv`, from which `scripts/gen_one_valued_table.py` writes the README's limits table. `make` checks that table, runs the suite, then `mutants.py`, which plants a wrong depth, a wrong read latency and an index alias in each table, plus a result written at the queue's head, odd lane counts decoded short, one undeclared column of each table stuck at one value and four wrong declaration lists, and requires each control's own named check to fail |
| [`tb/verilator/gptp_tsu`](../../tb/verilator/gptp_tsu) | `KL_gptp_tsu`, the timestamp unit for a gPTP in firmware (#884), which no product builds yet: 6,000 launch reports to it and to the plane's `KL_gptp_txret` give the same time to the nanosecond at GMII and MII, the real observer on a clock of its own keeps it inside the plane's error limits, no reset brings out an old time, and a frame whose report waited behind the observer's echo gets none; 57 planted defects |
| [`tb/verilator/gptp_txts`](../../tb/verilator/gptp_txts) | **the gPTP egress timestamp closed loop** (#360): the donor engine, the plane, the ledger, the PHC, the launch observer, the link guard and the SHIPPING MAC TRANSMIT CHAIN, converted from `sw/litex/milan_soc.py` by `sw/litex/gen_mac_tx_model.py`. It grades the time the plane returns against an independent oracle that counts octets at the PADS, at the product's 125:50 clock ratio with a swept phase, and measures the retired capture in the same run. It runs again over the MII stages at 25 MHz (#829), and over the AX7101's switching GMII/MII chain at 1 Gb/s and at 100 Mb/s with the plane and observer armed to switch (`run-switch`, #1032). `make` runs the suite on every shape then `mutants.py`, whose switch controls skip the speed switch in the plane and in the observer; a stale converted chain is a red before anything is compiled |
| [`tb/verilator/i2spb`](../../tb/verilator/i2spb) | `KL_i2s_playback`: channel counts, rails and pins; and since #1245 the delay from the input to the pins at the datapath's target of 16 pairs, after a start, a pause and a new grandmaster, at 0 and +300 ppm; a recentre on the target, off it, and at each clock while the FIFOs fill, with every sample in order; with twelve planted defects |
| [`tb/verilator/ifg`](../../tb/verilator/ifg) | `tx_ifg_gasket`: two frames fed back to back emerge byte-exact with exactly `GAP_CYCLES` idle cycles between them, built at 0 (no hold), 1 and the shipping 512 (#1115). |
| [`tb/verilator/lat_history_ring`](../../tb/verilator/lat_history_ring) | — |
| [`tb/verilator/link_guard`](../../tb/verilator/link_guard) | — |
| [`tb/verilator/maap`](../../tb/verilator/maap) | `KL_maap`, which remains the all-fabric allocator while the processor's internal MAAP engine is disabled. Since #686 every check grades an IEEE 1722-2016 Annex B clause, and `mutants.py` plants at least one defect per #686 item that the named check must catch |
| [`tb/verilator/mac_rmon`](../../tb/verilator/mac_rmon) | the revived RMON event derivation + STATS_CAP |
| [`tb/verilator/map_query`](../../tb/verilator/map_query) | `KL_map_query`, the GET_AUDIO_MAP answer face, at four shapes, one with several pages, unequal ports and a static port each way, against a reference model on every clock: every port's number_of_maps, every page's count and records, what makes an entry a mapping, an object with no map, the beat taken four clocks after its walk's length, a request change on the accepting edge, each slot read on its own clock, the map restore's hold, reset; 29 planted mutants, each caught by its own check |
| [`tb/verilator/map_records`](../../tb/verilator/map_records) | `KL_map_records`, the writer and the restore of the saved channel maps, at four shapes, one with unequal ports and a static port each way, against a reference model: random saved sets and the steps that restore them, nine defects of a record's header and eleven of its entries, a memory that errs, stops or is too slow, a refused edit, the 500 ms window and the burst after it, a change on every clock around the latch, the retries and the alarm, thirty power cycles and a record torn by one; 85 planted mutants, each caught by its own check |
| [`tb/verilator/media_grid_align`](../../tb/verilator/media_grid_align) | `KL_media_grid_align`, the #74 packet-grid alignment loop, closed-loop over the real `KL_media_nco` at the true 391/1591 divider ratio: both rate directions, zero junction slips, the watchdog disengage, and the beyond-authority clamp and recovery. Since #74 item 2 the real `KL_chan_map_capture` counters grade a lock raced onto the tick from either side, a held and a surplus frame there, and one free-running passage each way, with two mutants that must fail |
| [`tb/verilator/media_nco`](../../tb/verilator/media_nco) | `KL_media_nco`, the steerable media sample grid. Since #74 `KL_media_grid_align` steers it under a followed source, and since #629 (A2-a) at INTERNAL too; it free-runs only while the aligner is disengaged. Check 10 (#617) moves the trim on every cycle around the terminal count, every end move on both shapes: one tick per period, no counter wrap |
| [`tb/verilator/media_phase`](../../tb/verilator/media_phase) | **#632/#764, the media clock phased to a followed CRF stream.** The real `KL_crf_rx`, `KL_mmcm_drp_servo`, `KL_media_domain_event` and phased `KL_crf_tx` at the silicon 512 ms window, against the `mmcm_servo` behavioural MMCM, a free-running local oscillator and a CRF talker on an exact 2 ms grid. Thirteen cases, one process each (`CASE_JOBS` at once): an arbitrary engagement phase from +0.47 and -0.33 Ps, the phase put at +Ps/2 and -Ps/2 under 8 ns timestamp truncation and +/-48 ns jitter, a reference phase step, a 4 ppm oscillator ramp, a 15 s holdover, 15 s at INTERNAL, an `mr` toggle, a 27 us policy slew of the local PHC (#545), a +7 us local PHC step (#539), a talker sending 4 % faster than its declared interval for one window (the window keeps its 264-sample cap), and the integrator's exact carry. Each grades the true phase, frame instant against CRF timing point, inside IEEE 1722-2016 10.8's +/-5 % of Ps within a bound and held, every DUT CRF timestamp on its own frame grid, the settled flag never reading 1 outside the band and `MCSRV_STAT[9]` mirroring it; each event case also requires the phase term to let go and settled to fall at its event. `make pins` grades a synthetic three-interface domain (TDM8 owner, TDM4, the 8x8's TDM32 closing on an inner pair) at every slot's MSB pin; `make blend` the in-tree I2S + TDM8 blend at both interfaces' pins through the capture crossbar's frame bank; `make ofs` four AAF outputs and the CRF output of one domain, each its own offset (0, 1, 20,833, 20,834, 62,500, 2,000,000, 2,010,000 and 0xFFFFFFFF ns on both), every AAF timestamp a frame instant plus its offset as set to the ns, GET_STREAM_INFO's word for every row (an AAF row as set, the CRF row as applied), the CRF row on all 33 bits and every CRF timestamp on all 64 against Equation (14) and the frame grid, at the 2^32 boundary from the factory row in reset, from rows set at reset and at run time; `make det` the phase detector alone, eleven cases placing the fold boundary, a hold onto it, the settled flag, the fold range and each hold on a window's closing edge exactly. `make render` grades the listener's presentation (#632): one `KL_render_queue` reads two render interfaces of one domain, a TDM8 and a TDM4 a frame-long output hold behind it, each at its own derived out-lead, and the slot-MSB decoder reads every slot of both interfaces' pins against its sample's presentation time, inside +/-5 % of Ps on the grid and at the nearest frame across +/-0.45 Ps, with holds from 0.1 to 2.6 ms and the late, too-early and untimed PDUs each counted once and presented nowhere; its planted controls (B's constant dropped, the queue read untimed, a frame off, the late and the early rule removed) are in the campaign. The planted-defect campaign is its own target, `make mutants` (the campaign table) |
| [`tb/verilator/milan_dp`](../../tb/verilator/milan_dp) | the whole `milan_datapath` wrapper at legacy, N=4 and N=8; carries the entry-0 blocker guard (TRAP-1). Elaborates the processor with the wrapper, so it needs the `protocol-processor` submodule, and every leg parses the `gptp-processor` sources. Its `[NOTIFY]` SET_STREAM_INFO case (#632, the timed leg) passes at the adopted processor pin, whose push gate compares the commanded offset with the one stored; a gate that compares with GET_STREAM_INFO's word fails the case's CRF steps 3 and 4, and `make gsi-mutants` plants that gate. The gptp leg holds each of the four TX-trunk merges' inputs to its producer every cycle (#1106); `trunk_rank_mutants.py`, opt-in and run in the CI image, plants the four rank flips and four input-bundle swaps and needs each refused by name (`python3 tb/verilator/milan_dp/trunk_rank_mutants.py`). The split leg's `[CLA]` row runs the shipping AX7101 shape's AAF talker at 1 Gb/s and 100 Mb/s against two maximum control frames: a class A frame arriving while one holds the MAC boundary and the control lane's frame FIFO refuses its input takes the next boundary within its hand-over and one maximum frame's line time, and a contested boundary; `split_mutants.py` plants the FIFO's pause on resuming a refused frame and the boundary's inverted rank (#1115) |
| [`tb/verilator/milan_dp_gm_steps`](../../tb/verilator/milan_dp_gm_steps) | **#387, #602 and #621, the GM step leg and its five acceptance controls**, split out of `milan_dp` for wall clock: `make -C tb/verilator/milan_dp_gm_steps`. `milan_dp`'s `gmstep` recipe runs the clean leg with every phase once. `gmstep_mutants.py --no-small-steps` then plants the five controls, each on the leg without its #621 phase, which holds none of their named checks. Its README tabulates the native per-leg times that moved it |
| [`tb/verilator/milan_dp_mclk`](../../tb/verilator/milan_dp_mclk) | **#629 at the root**: the `milan_datapath` rows of the [media-clock following design](../design/MEDIA_CLOCK_FOLLOWING.md#simulation)'s test plan on a two-stream TDM8 elaboration at the true audio clock ratio, the servo closed through a modelled MMCM fine phase shift. Leg A follows AAF input 0 within 0.5 ppm, with the CSR words, the echo, a loss leg, a lock loss and the followed talker's `tu` edges; leg C takes W2 onto the CRF input and follows it; leg B the CRF lock loss, the switch rows (one onto a talker silent past the meter's timeout) and INTERNAL with the aligner engaged (A2-a). `mclk_mutants.py` runs the three legs (A, B, C) beside twenty-three named mutants planted once as mutant schemata, each on its short leg. The short leg `--hold` checks each net of the datapath that `KL_media_clock_hold` gates while PTP time is uncertain (#1335). Among the mutants are the meter's `tu` taken from the `tv` net and either edge of the selected CRF's lock dropped from the restart request (#761) |
| [`tb/verilator/milan_dp_render` `tdm8render`](../../tb/verilator/milan_dp_render) | **#447, the shipping TDM8 render lane end to end**: `make -C tb/verilator/milan_dp_render tdm8render`. Binds listener 0 over ACMP, programs a no-fixed-point permutation through the real dynamic `ADD_AUDIO_MAPPINGS` path, grades `GET_AUDIO_MAP` and the render RAM readback against its OWN issued route record, feeds channel-distinct AAF, every PDU stamped on the domain's frame grid, through the real acceptance/depacketizer/presentation-stage/crossbar chain, and decodes `tdm_bclk_o`/`tdm_fsync_o`/`tdm_dout_o` with a pin-only receiver that reads no DUT internal. It grades every 24-bit word and every 8-bit pad against an IMMUTABLE injection record, measures the commit-to-pin terms from registered events, and exercises the render epoch over a reset with the serial clock stopped, a reset inside the frame, a reset ON the frame wrap, a reset while a round trip is outstanding, a bind loss, a map write inside the closed epoch and a rebind. It grades the GRACEFUL FLUSH BOUNDARY from the pins as its own property: the last frame before digital silence must be a complete frame carrying one media event's identity in every routed slot, which is the whole-frame half of the flush contract that the silence checks cannot see. Every one of those states an EXACT epoch count - one counted reopening per event, two for two bind falls inside one round trip - counts the adapter's commits between a reset release and the reopening with the feed still running, and requires a fresh feed's first presented event to be its first (`T6 FIRST EVENT`), every slot at its presentation time. Its `[CRF]` phase then selects this shape's CRF `CLOCK_SOURCE` through a real `SET_CLOCK_SOURCE` on the same AECP face, UNDER the running stream, feeds a real CRF stream into the provisioned sink and decodes the same pins again: every slot stays at its presentation time and the stage slips nothing across the selection, and the commit-to-pin walk is stopped under CRF. Since #629's A2-a INTERNAL is aligned too: its window may not walk at the divider plan's `+10.64` ppm, and back at INTERNAL after the deselect the walk stays stopped. That window opens while the aligner is still pulling the grid in after T14's serial-clock hold, so the presentation law at INTERNAL is also the `[LAW]` phase's: it waits for the aligner's settled report (engaged, error inside 1/64 sample for 2048 ticks, within the 32768-tick ceiling counted from the start of that wait), then starts a fresh stream at each of eighteen feed phases against an observed media tick, sixteen over one tick plus +927 and +1156. Each phase must hold the settled report throughout, render the fresh stream's first event first, every event once, in order, every slot at its presentation time inside +/-5 % of Ps, and count one slip, the stream's end (until #632, #386's fill law with #643's ambiguity window). Its `[PULLIN]` phase (#647) runs a fresh stream at a `[LAW]` feed phase through T14's serial-clock hold and grades it again after the [settle recentre](../design/MEDIA_CLOCK_FOLLOWING.md#settle-recentre): one settle recentre (the LOOP queue's), `SLIP_LB` static from it on, the stage's slips during the transient and none after it, and every event after the window at the frame nearest its presentation time. The default leg omits this long phase. The explicit `tdm8render-pullin` target preserves its standing phase after the full serial/CRF/LAW history (`--with-pullin`) and runs all eighteen boot phases, `PULLIN_JOBS` legs at a time, from inside the suite directory |
| [`tb/verilator/milan_dp_render` `tdm8render-multi`](../../tb/verilator/milan_dp_render) | **#447 on a TWO-STREAM shape**: `make -C tb/verilator/milan_dp_render tdm8render-multi`. `gen_tdm8r_multi_shape.py` writes a second end-station config and the real builder derives its shape header and entity image, because two properties are unobservable on the one-stream shipping image. It binds both listeners and grades the STREAM-QUALIFIED epoch mask in both directions - a bind fall on a stream the lane does not render leaves the commit gate open for every cycle of the window, and the same fall on a stream the lane DOES render closes it, flushes to digital silence and reopens on a fresh post-flush event - and grades the three cluster-key classes (projected, in-range NONPHYSICAL, out of range) on BOTH the render RAM and the AECP protocol store |
| [`tb/verilator/milan_dp_render` `ship8`](../../tb/verilator/milan_dp_render) | **#584, the 8x8/1if render lane as it ships**: `make -C tb/verilator/milan_dp_render ship8`, the suite's fourth case. `ship8_params.py` derives the elaboration's render-path parameters from the `soc_params.json` the real builder emits for `configs/endstation_ax7101_8x8.yaml` (eight listeners, a TDM32 bus master, one render slot, the loopback lane, the DAC lane and the render filter off) and the listener format from its entity overlay; the shape header is the tracked one, refused when the builder's differs. It binds the eight listeners over ACMP, feeds eight streams whose every sample names its stream, channel and media event, and decodes `tdm_bclk_o`/`tdm_fsync_o`/`tdm_dout_o` over the 1024-bclk frame with a pin-only receiver. Against its own issued route record it grades GET_AUDIO_MAP on all eight STREAM_PORT_INPUTs, the render RAM's ten physical keys and, at the pins, slot 0 carrying port 0's selected source in every frame at its presentation time (+/-5 % of Ps), slots 1-31 zero, D7's power-on map, remaps within and across streams, ports 1-7 mapped with their streams live and nothing of theirs on any slot, REMOVE to digital silence, and a bind fall on an unrendered stream opening no epoch. A bind fall on the rendered stream and a reset during activity are each graded as ONE continuous record of every decoded frame, from the fall (or the reset's release) through the rebind, the stream's lead and a window: pre-loss audio only until the epoch closes, within one PDU of the fall; all 32 slots silent until the rebind; leading silence after it, then only the routed source at events past those sent before the loss or the reset, in order and without a gap; a later steady window follows each. After the reset every port reads its power-on map again. On this shape the render stage's flush already presents a fallen stream as silence until a post-rebind event, so the datapath's own post-bind freshness gate (`tdmr_fresh_w`) is defence in depth this scenario does not observe separately: planting it open, or never clearing it on a fall, leaves every check passing. It drives the all-fabric AECP face; the split placement's control CPU enters the same edit transaction server at `ppo_amap_edit_*`. `ship8_mutants.py`, the explicit `ship8-mutants` target, plants the projection (input key 0 onto render key 3; port 1's unrouted cluster onto render key 2), the adapter (its first write from the key after the lane base) and the bus binding (the serializer framed as eight slots in the 32-slot frame), the zero tail (slots past the lane copying slot 0), the epoch mask (a bind fall on any stream closing the epoch) and the edit direction (every REMOVE taken as an ADD), and requires each to fail by name, and requires the elaboration to refuse `BUS_SLOTS_P` bound to the render width. Its two leg-side arms run the clean binary with `--defect-stale-rebind` or `--defect-stale-reset`: stream 0's last two PDUs from before the fall or the reset are sent again with fresh timestamps just after the rebind, so they render inside the record and before its steady window, and each must fail its record's FRESHNESS check by name |
| `tdm8_render_mutants.py` | the mutation arm of both legs above, run through the EXPLICIT `tdm8render-mutants` target, `make -C tb/verilator/milan_dp_render tdm8render-mutants`: a per-mutant rebuild costs tens of minutes, so section 0's explicit-campaign rule applies and nothing in the inventory is trimmed for it. The suite's own default target runs the same runner with `--leg-defects`, which is the part of this inventory that needs no elaboration (the three leg-side defect arms and the two clean modes they are the negative of), so the sweep still holds an executable negative arm for these assertions. Its inventory is its own `MUTATIONS`, `CLEAN_CONTROLS` and `LEG_DEFECTS` tables, and every run prints the totals it actually ran: at this head twenty gateware or generated-shape mutants, three leg-side defect arms, three clean controls and one positive control per elaboration and mode, 31 checks in all. #632 retired the five that planted the #386 setpoint stage's laws (the frozen underrun counter, the moved prefill target, the setpoint one event low and one event high, and the clock-source recentre trigger) and the `--law-boundary` round, and added three: the render out-lead one frame long, on the serial leg (`T6 FIRST EVENT` and `T6 PRESENTATION` fail) and at every `[LAW]` phase, and the domain event's instant not back-dated by its marker latency (`T6 PRESENTATION` fails). The clean `--epoch-only` leg and its arrival-skew controls take the declared boot pull-in dwell before T30. `T6 FASTER CLOCK` runs the physical audio/serial clock at double rate for two PDU periods and requires every pin frame it decodes to keep its sample identity. Among the rest: an explicitly modelled bit-arrival skew that discriminates the gray counter crossing from a raw binary one; one cycle of modelled ARRIVAL SKEW on each of the render epoch's two crossed levels, which the shipping handshake must survive and a producer that rebuilds its reset condition from two reconverged levels must not; a request raised onto a still-visible acknowledgement; an epoch gate that reaches the frame CDC but not the adapter; a graceful flush that tears the frame in flight instead of zeroing the active frame at frame starts only; the unqualified bind-fall mask; a lane stream set that ignores the mapping's stream field; a protocol-store mirror gated on the physical projection; #643's planted defect, #629's A2-a removed, which runs the `--law-only` leg and must fail the `[LAW]` phase's settled check at every one of its eighteen feed phases; and #647's settle recentre that never pulses, which runs the `--pullin` leg and must fail its one settle recentre for the LOOP queues. Both targets support outer `make -C`; nested builds explicitly suppress directory banners so source and flag queries contain only their intended data |
| [`tb/verilator/mmcm_servo`](../../tb/verilator/mmcm_servo) | `KL_mmcm_drp_servo` as a block, enabled through live clock-source resolution since #74. Default: unit, rails, silicon-scale PHC step and policy-slew suites. Steps range from 21 us to 1 s; `make trace STEP_NS=<n>` prints the integrator per window (#539). Slew cases cover +/-100 us at 200 ppm, short pulses, shared boundaries, prolonged levels, reset, saturation, boundary-coincident step deduplication and restarting the guard streak. All checks remain in the default; the eight-defect mutation campaign runs through the explicit `slew-mutants` target above |
| [`tb/verilator/mmcm_servo_autorepair`](../../tb/verilator/mmcm_servo_autorepair) | — |
| [`tb/verilator/nvm_backend`](../../tb/verilator/nvm_backend) | the saved-state backing store on BYTES: region decode against an independently built image, the memory face, the bounds refusals, the section 9 status machine, and the parts of the [snapshot-ownership contract](../design/SAVED_STATE_SNAPSHOT_OWNERSHIP.md) that are module properties (the reset row, the contract tag, the open vector, the checked window load, the accepted-load term, the capture identity, the pending bit), and the starved-write bound that ends a WRITE its initiator stopped feeding, at its edge and while discarding. Ten negative controls must each go RED, and the bound's elaboration guard must refuse 0, and it carries no `-Wno-*` at all |
| [`tb/verilator/nvm_cosim`](../../tb/verilator/nvm_cosim) | the same contract's ORDERINGS, with the FIRMWARE in the loop: the shipping `KL_nvm_backend` and the shipping writer compiled for the host, against the real donor producer path at the pinned revision. Every mutant the contract page names must be killed by the ONE check the page names for it; a 2-bit capture identity must alias where 16 bits must not; a capture whose identity wraps to 0 must be acknowledged like any other, graded at 2 identity bits, the minimum the backend's elaboration contract admits (`make wrap`); and with `LEGACY_DIR` a pre-contract backend and writer must reproduce the three historical defects |
| [`tb/verilator/pair_fill`](../../tb/verilator/pair_fill) | `KL_pair_blend` + `KL_pair_zero_fill` |
| [`tb/verilator/pcmlpf`](../../tb/verilator/pcmlpf) | — |
| [`tb/verilator/pp_shadow`](../../tb/verilator/pp_shadow) | **the control plane.** `milan_datapath` with the protocol processor elaborated in: presence + the `PP_STAT` `0x5B` tag, RX classify → FIFO → serializer → validator on a real ADP `ENTITY_DISCOVER`, the classifier rejecting non-control traffic, the side port answering with the processor's own `KLPP` magic, the class-D fabric face moving (`adp_next_avail_index_o` advances), the MAAP adapter refusing safely and granting, a global `accepted == answered` anti-wedge invariant, and section `[RB]`: an AECP REBOOT on the wire, its SUCCESS response, notification and ENTITY_DEPARTING graded whole and in order at a MAC model's wire-side output before the PHY hold, then the hold and the IPROG words at the datapath ports, with and without advertising and with a dead transmit clock (#787; `make reboot-mutant` plants six arms, among them an early request, the PHY hold on the request alone, an egress wait that ignores the MAC FIFO and one with no bound, and requires `[RB]` to fail on each). Section `[DR]` offers bursts past the tap's 4,096-byte FIFO and requires the control frames lost, counted by the harness at the serializer's output, to equal `PP_DIAG[15:8]`, refused frames and runts at a full FIFO not counted, a frame one byte longer than the FIFO lost and counted, and the count saturating at 255 (#854; `make drops-mutant` runs `[DR]` in the base leg and in the base leg built with `rx_mac_filter` pruned, `RXFILT=0`, where runts reach the tap, plants eight arms, among them the count removed, the count read from the FIFO's `tready`, a runt counted and a frame longer than the FIFO not counted, and requires `[DR]` to fail on each). It carries **no** `-Wno-*` at all, so every warning is fatal. Needs the public HTTPS `protocol-processor` and `gptp-processor` submodules, the second one through `milan_dp`'s source list |
| [`tb/verilator/ptp`](../../tb/verilator/ptp) | PHC arithmetic vs an independent reference model, in **two elaborations**. The default `PPS_P=0` shape adds the option-off proof that `pps_o` is a structural zero while the PPS inputs are driven. The `PPS_P=1` shape (`pps_main.cpp`) grades the #260 output: twelve pulses on an ABSOLUTE `base + k*1e9` grid rather than pulse-to-pulse spacing, each within one counter increment of its boundary, the stretcher exactly `PPS_WIDTH_CYC_P` wide, and three negative controls  -  a fine fractional addend must move the edge in ticks and not in ns, the runtime enable alone must gate the pin, and enable arriving before the arm (the CDC order the one-word `PTP_PPS_CTRL` write produces) must emit no pulse and leave the target unadvanced |
| [`tb/verilator/ptp_sync`](../../tb/verilator/ptp_sync) | the CSR↔PHC crossing, in **two elaborations**. Both grade the settime/adjtime payload alignment and the snapshot return; the `PPS_P=1` `obj_pps` leg adds the #260 alarm crossing: the enable reaches `ts_clk`, the arm lands as exactly one pulse with its 64-bit target already captured, and the live target publishes back to `aclk` on the free-running beat. A target that does not land with its arm pulse arms the comparator at a **stale boundary**, which is a pulse at the wrong time rather than a dead pin, so the default leg proves the parked arm holds a structural zero under the same stimulus |
| [`tb/verilator/ptp_ts`](../../tb/verilator/ptp_ts) | `ptp_ts_top`'s record pipeline (its interference harness, unchanged), then **#372's representative bound-assertion target**: `axis_mux_rr_2in_1out` alone at TDATA_WIDTH 8 and 64, with the checker in `tb/common/sva/` bound by module name. An independent scoreboard grades every beat and round-robin order, 21 non-vacuous witness pairs are graded against the harness's port counts (15 equality checks, 2 floors, 4 presence checks), and `sva_campaign.py` makes every property fail on a defect written against it, with assertions-disabled, mistyped-bind, swapped-port and unused-path controls that the harness must refuse and the detection check must fail ([assertion guide](ASSERTIONS.md)) |
| [`tb/verilator/queues`](../../tb/verilator/queues) | — |
| [`tb/verilator/reboot_ctrl`](../../tb/verilator/reboot_ctrl) | `KL_reboot_ctrl`, the end-station reset on an AECP REBOOT (#787): every drain exit; the egress account that keeps the PHY hold off until every frame given to the MAC has reached its PHY; the drain, egress and PHY-hold bounds against the documented 10,000 ms, the derived egress bound and 3,500 ms at three tick phases and two MAC statements, with the stated bound to the IPROG word; the eight IPROG words bit-reversed per byte on the ICAPE2 port, the retry, a one-clock request and resets during the hold and the words; `make` then runs 30 planted mutants, the request ignored first, each caught by its named check. The datapath-level path from the wire is `pp_shadow` section `[RB]` |
| [`tb/verilator/render_queue`](../../tb/verilator/render_queue) | `KL_render_queue`, the #632 listener presentation stage, byte-exact against a reference model of the law: each event in the frame its timestamp names (rounded to the nearest), each interface reading the frame its out-lead names, the late (judged per event, a PDU stamped behind the latest event included: `[behind]`, to the late reach and one frame past it), too-early and untimed rules with their counters (and `refused_o`, the PDUs with a late or too-early event `RENDER_STAT` reads, once each), a frame read once a lap, a flush, the slips, the 32-bit timestamp wrap, PDUs of 40, 300 and 504 events and the observability taps, for channel counts of 8, 6, 3, 2, 1 and 12, run on a two-stream, two-interface 8-lane shape and on the shipping one-stream, one-interface shape at 7 lanes (an odd count: the pad lane is a virtual channel), and the count while PTP time is uncertain (#1335): lost, repeated, reordered and far-off PDUs, a talker that starts again, and the way back to the timestamps -- and a forty-one-mutant arm that proves every one of those checks can fail. The datapath-level law rides `milan_dp_render`'s pins and `milan_dp`'s true-ratio leg, each with its own mutant arm |
| [`tb/verilator/rx_filter`](../../tb/verilator/rx_filter) | — |
| [`tb/verilator/shaper_core`](../../tb/verilator/shaper_core) | FQTSS/arbitration, incl. the gPTP-not-starved measurement |
| [`tb/verilator/stream_query`](../../tb/verilator/stream_query) | `KL_stream_query`, the GET_STREAM_INFO, GET_AVB_INFO and GET_AS_PATH answer face, at five shapes, one with more inputs than outputs and one with no CRF row, against a reference model on every clock: every row's flags and fields, an object with no row, the AVB and path snapshots, the SET_STREAM_FORMAT verdict and its wait for the map restore, the beat taken on its fourth clock, a request change on the accepting edge, reset; the two directions of one index declaring different formats; 29 planted mutants, each caught by its own check |
| [`tb/verilator/tcam`](../../tb/verilator/tcam) | the ternary CAM behind the receive shield: exact and ternary match, priority, the multi-hit vector, add/remove/update, a clean miss — **and its mutation arm**: `make` runs `run` then `mutants` (~25 s, four extra Verilator builds), three injected RTL defects must each make the same harness fail by its own verdict, the clean build must pass, and a DUT abort or a hang is not a catch |
| [`tb/verilator/tcam_csr`](../../tb/verilator/tcam_csr) | — |
| [`tb/verilator/tdm`](../../tb/verilator/tdm) | — |
| [`tb/verilator/tdm_render`](../../tb/verilator/tdm_render) | — |
| [`tb/verilator/tkdiag`](../../tb/verilator/tkdiag) | `KL_talker_diag_ctx` grades the Milan Table 5.4 per-STREAM_OUTPUT counter arithmetic, including the nonvacuous MEDIA_RESET reset-on-start path. `KL_media_clock_restart` feeds it the `mr` bit: its per-stream hold and, since #387, a request that lands on a pending restart merging with it (T17) until a PDU at the new level has gone out (T18), whose four failing engines `mcr_mutants.py` plants in the default target. `milan_datapath` instantiates one context for every AAF output and the CRF output; `milan_dp` grades that integration and its AECP response path |
| [`tb/verilator/tsn_fuzz`](../../tb/verilator/tsn_fuzz) | the field-validation campaign -- **AAF only** since 2026-08-13 (Section 1.0); standalone `make` skips without tsn-gen, CI installs the pinned generator, and the full sweep rejects an uncounted skip |

The standing rule is that every round grows this table. 2026-08-13 is the one
round that shrank it, by deliberate deletion of the RTL underneath — recorded
above rather than smoothed over.

### 1.2 Long simulations and self-tests, and what starts each

Some simulations run the CPU that executes the control firmware, not one RTL module. Each has a `run.py` and no `Makefile`, so [`scripts/run_all_suites.sh`](../../scripts/run_all_suites.sh) does not start it. Some of our tools have a self-test in a file of its own, and that needs a start too. Some take minutes, some hours. This table says what starts them:

| Script | Started by | How often |
|---|---|---|
| `scripts/act_ci_small_host_selftest.py` | the night list, `act_ci_small_host`, about 3 minutes | every night |
| `scripts/ci_differential_selftest.py` | nothing | [by hand](CI_IMAGE.md): it needs the pinned shell parser of the CI image |
| `scripts/ci_inventory_exact_selftest.py` | nothing | [by hand](CI_IMAGE.md): it needs the pinned shell parser of the CI image |
| `scripts/ci_inventory_nodes_selftest.py` | nothing | [by hand](CI_IMAGE.md): it needs the pinned shell parser of the CI image |
| `scripts/ci_inventory_patterns_selftest.py` | nothing | [by hand](CI_IMAGE.md): it needs the pinned shell parser of the CI image |
| `scripts/ci_tool_inventory_selftest.py` | nothing | [by hand](CI_IMAGE.md): it needs the pinned shell parser of the CI image |
| `scripts/move_proof_selftest.sh` | the night list, `move_proof_selftest`, about 28 minutes | every night |
| `tb/verilator/ctrl_arm_window/run.py` | the LiteX legs of `elaborate.yml`, `test_ctrl_arm_window` | each full run |
| `tb/verilator/ctrl_chi_window/run.py` | the LiteX legs of `elaborate.yml`, `test_ctrl_chi_window` | each full run |
| `tb/verilator/ctrl_chi_window/run.py`, its self-test | the night list, `chi_window_selftest`, about 11 minutes | every night |
| `tb/verilator/ctrl_fetch_port/run.py` | the LiteX legs of `elaborate.yml`, `test_ctrl_fetch_port` | each full run |
| `tb/verilator/ctrl_fetch_port/run.py`, its self-test | the night list, `fetch_port_selftest`, about 2 minutes | every night |
| `tb/verilator/ctrl_reboot/run.py` | the night list, `reboot_selftest`, about 52 minutes | every night |
| `tb/verilator/ctrl_region_decode/run.py` | the LiteX legs of `elaborate.yml`, `test_ctrl_region_decode` | each full run |
| `tb/verilator/ctrl_region_decode/run.py`, its self-test | the night list, `region_decode_selftest`, about 6 minutes | every night |
| `tb/verilator/ctrl_service_budget/run.py` | nothing | by hand: its time at 1x1 is not measured (#1230) |
| `tb/verilator/ctrl_service_hooks/run.py` | the night list, `hooks_1x1_answering`, about 540 minutes | every 4 days |
| `tb/verilator/ctrl_service_hooks/run.py` | the night list, `hooks_1x1`, about 540 minutes | every 4 days |
| `tb/verilator/ctrl_service_hooks/run.py` | the night list, `hooks_8x8_answering`, about 540 minutes | every 4 days |
| `tb/verilator/ctrl_service_hooks/run.py` | the night list, `hooks_8x8`, about 540 minutes | every 4 days |
| `tb/verilator/ctrl_service_hooks/run.py`, its self-test | `docs.yml` | each run of that workflow that selects it |
| `tb/verilator/ctrl_split_boot/run.py` | the night list, `split_boot_1x1`, about 23 minutes | every night |
| `tb/verilator/ctrl_split_boot/run.py`, its self-test | the night list, `split_boot_selftest`, about 96 minutes | every 7 days |
| `tb/verilator/ctrl_wire_timing/run.py` | `rtl-fast.yml` | each run of that workflow that selects it |
| `tb/verilator/nvm_capture_cpu/run.py` | the night list, `nvm_capture_1x1`, about 55 minutes | every night |
| `tb/verilator/nvm_split_target/run.py` | the night list, `nvm_target_1x1`, about 103 minutes | every night |
| `tb/verilator/nvm_split_target/run.py`, its self-test | the LiteX legs of `elaborate.yml`, `test_nvm_split_target` | each full run |
| `tb/verilator/zynq_image_rx/run.py` | the LiteX legs of `elaborate.yml`, `test_zynq_image_rx` | each full run |
| `tb/verilator/zynq_image_rx/run.py`, its self-test | the night list, `zynq_image_rx_selftest`, about 2 minutes | every night |

`python3 scripts/night_list.py check` keeps the table true, and the docs job runs it. In a workflow it recognises starts in the command forms described here; it does not prove execution for every shell expression or workflow condition. It must be first in its line, or stand after a semicolon or a `cd`. Its step may have no branch, loop, function or early exit. The condition of its step and job, if there is one, must name a context such as `github.` or `needs.`, or be `success()` or `always()`. It refuses a simulation or a self-test that nothing starts and that the table does not name as such, and a command that names one in any other way. For a simulation, a self-test alone does not count: it can pass while the simulation does not build. The self-test of `ctrl_reboot` counts, because it runs the simulation too. A self-test in a file of its own also counts as started when another script imports it. The table leaves those out, and those a workflow starts.

**The night list.** [`scripts/night_sims.py`](../../scripts/night_sims.py) holds what is too long for a pull request, and short ones that no workflow has. [`scripts/night_list.py`](../../scripts/night_list.py) runs it. No workflow starts it: a machine of our own does, by hand or by its own timer. GitHub starts a schedule only from the default branch, so a nightly workflow would never test `dev-soft-core`.

```sh
python3 scripts/night_list.py selftest --service
python3 scripts/night_list.py run /tmp/nights --cpus 8-15 --memory-gb 48 --until 06:00 --env VERILATOR SV_ELAB_PLUGIN
```

The night is one service of the user's service manager, `night-list`, and the simulations are its children. So it needs a manager that answers `systemctl --user` and has the memory controller. `selftest` runs the CI cases without a service manager and lists every excluded service case by name and reason; `selftest --service` runs those cases, including stop, killed-runner and memory controls. Before starting any simulation, each night runs the service cases from its resolved commit and refuses to start, with a log line, if any fails or the manager is unavailable. The service holds the CPUs, the lowest priority and the memory for all of them together. The memory cap is shared. A killed simulation can leave a red row; a killed shell or runner can leave a cut row.

The commit, `HEAD` or that of `--commit`, and the end of the night are settled once, when `run` is called. Before the service starts, the runner, list and expected names are copied together from that commit. The working checkout supplies only the worker clones. Each simulation gets a fresh copy of that commit with its submodules, so neither an edit in the checkout nor another simulation reaches it. It gets `PATH`, `HOME` and the variables that `--env` names. It needs what its script needs: the LiteX tree, the RV32 SDK, Verilator, Yosys, the CPU generator with its files already fetched, and the plugin of the [move proof](MOVE_PROOF.md).

Two run at one time, but never two of five hours or more. The date of the last result orders the runs, then the longest first within that date. A half-day allowance lets a daily run start a little earlier the next night. One starts only when it fits before the end of the night by its time in the list, and when the machine has the memory and the disk for it. Nothing starts after the end of the night. When the runner observes the end, what still runs is asked to stop and killed after ten seconds; a slow copy can delay that observation. It stays due for the next night.

**To stop a night,** for a measurement for example, stop its service, and go on when the second command prints `inactive`:

```sh
systemctl --user stop night-list
systemctl --user is-active night-list
```

Everything of the night has then ended, the runner too. The night does not look for a measurement by itself. What it cut off stays due.

**To read a night,** start with `nights.txt` in the output directory. Each run adds one line: date, time, commit, name, result, seconds and folder, and the reason if it is not green. A first line names what is due, a last one sums up the night by name. A run that never starts may have no folder. The named folder holds `run.log`, and `end` with the exit status and the time if the simulation ended by itself. If the runner died, there is no last line, and the next night writes `cut off` for each run that was left without one. If the night did not start at all, a line gives the reason. The exit status is 0 only when all are green.

| Result | Meaning |
|---|---|
| `green` | It ended by itself in time and exited 0. Its log ends with its own verdict, and has each name that a whole run reports, once. |
| `red` | It ended by itself in time, in any other way. Its log, its build and its copy stay. |
| `cut off` | Nothing says that it ended by itself in time: the night was over, or somebody stopped it. |
| `not started` | It was due, but no longer fitted before the end of the night, or memory, disk or a submodule was missing. |

The names stand in [`scripts/night_names.json`](../../scripts/night_names.json): the groups of the control timing hooks, the planted defects of a self-test, the cases of a saved-state run. Every result line must have its expected name and verdict exactly once, and totals must agree with those names. The four boot graders that fail by design or for lack of evidence have their exact FAIL verdict and reason beside their names; each must occur once, unchanged. A PASS in its place, a missing result or any other FAIL makes the run red. A run of a part of them is therefore not green. Who adds a group or a plant adds its name there, or the next night is red and says which name differs.

If another process of the night’s service, including its subgroups, still holds a run’s log open after its command ends, the row says `cut off: still writing after its end` and stays due. An unreadable descriptor directory also prevents green; a process that vanished is harmless. A child that moves itself into another unit is not seen.

**To add one,** give it a start: a workflow step, an entry of `SIMS` in `scripts/night_sims.py` or, for a simulation, a member of the LiteX legs ([section 2](#2-litex-integration-checks---swlitextest_py)). Then replace the table with what `python3 scripts/night_list.py table` prints.

## 2. LiteX integration checks - `sw/litex/test_*.py`

Self-checking behavioral checks cover the protocol processor's two main-memory
bridges, the boot/freeze path, and the MAC transmit chain the gPTP egress
closed loop is built on. One aggregate owns all of them (#297):

```sh
scripts/run_litex_sims.sh <logdir>     # every standalone LiteX simulation
scripts/run_litex_sims.sh <logdir> --only <name>[,<name>...]   # one leg's members
scripts/run_litex_sims.sh --list       # the pinned inventory, read-only
scripts/run_litex_sims.sh --selftest   # the runner's own negative controls
```

The inventory is **pinned inside the runner**, then reconciled against
`sw/litex/` in both directions on every run: a pinned name whose file is gone
is a failure (`MISSING`), and a `test_*.py` present but unlisted is a failure
(`UNLISTED`) - so a deleted test cannot vanish from the evidence silently, and
a new test must join the inventory to land. Each script's output goes to its
own `<logdir>/<script>.log` and a failure names the exact script. Exit 0 is a
complete pass; 1-89 counts the findings; 90 means nothing failed but a member
was skipped for a declared reason - either no interpreter importing `migen` +
`litex` (point `MILAN_LITEX_PYTHON` at one), or a member that DECLARED its own
skip because this host lacks a tool it needs, printing `RESULT: SKIP <reason>`
and exiting 0: `test_gptp_tx_timestamp` without Verilator does exactly that,
since its converted half cannot be built at all, and it is counted skipped,
never failed; 91 REFUSES a set `MILAN_LITEX_PYTHON`
that cannot import them (an explicit pin is never silently substituted);
92 means a wall-clock kill left a result UNKNOWN. The hosted owner is the `elaborate` workflow
([CI_WORKFLOWS.md](CI_WORKFLOWS.md#elaboration)), which runs the aggregate in
three measured legs on workers of their own (#737), each running the selftest
and then its members on the interpreter it just installed and patched, with the
pinned Verilator on PATH so that comparison runs there rather than skipping.
`--only` runs exactly the named members and still reconciles the whole
inventory; each run writes `<logdir>/verdicts.tsv`, one
`name<TAB>verdict<TAB>seconds` row per member it ran, which
`python3 scripts/ci_litex_legs.py run <leg> --receipt <file> -- scripts/run_litex_sims.sh <logdir>`
binds into its leg receipt. `python3 scripts/ci_litex_legs.py legs` prints the
measured partition.

The population was twelve scripts when #297 was filed; ten tested the
bare-metal ring/DMA product that #259 retired, and PR #294 deleted them with
the RTL they proved. The two survivors are the checks below, joined by
`test_cpu_memory_port_cdc.py` (#359): it installs the shipping
`cross_cpu_memory_ports` hook on a stand-in CPU and proves the port LiteDRAM
gets is in the `sys` domain behind an AXI clock-domain crossing that carries
every channel exactly between a 50 MHz-shaped source and a 100 MHz-shaped
sink, while the pre-#359 direct connection across the same clocks loses or
duplicates beats.

`test_ctrl_ledger.py` (#1171) links the images the split placement's memory
ledger names, the target platform's four and the size fixture's two at 8x8, and
plans each against its entry (`tb/verilator/ctrl_split_boot/plat_ledger.py`). It
prints the bytes each image can still grow before a region takes another
granule, and the tiles left of its entry. Beside the LiteX stack and the RV32
SDK it needs the packages of `sw/litex/platform_image_pins.txt` and the lwSRP
and tsn-c-stack checkouts.

Four members run simulations of the split CPU that live under
`tb/verilator/` (#1230, #1409). `test_ctrl_region_decode.py` runs
[`ctrl_region_decode`](../../tb/verilator/ctrl_region_decode/README.md), the
CPU's fetch and load decode at the edges of its memory regions.
`test_ctrl_chi_window.py` runs
[`ctrl_chi_window`](../../tb/verilator/ctrl_chi_window/README.md), every part
of the control host interface window. `test_nvm_split_target.py` runs the
self-test of [`nvm_split_target`](../../tb/verilator/nvm_split_target/README.md),
its graders and planted defects without the simulation, which takes hours.
`test_ctrl_fetch_port.py` runs
[`ctrl_fetch_port`](../../tb/verilator/ctrl_fetch_port/README.md), the
instruction cache's own read port on the program memory. A
member passes only when its simulation exits 0 and prints its verdict
([`ctrl_sim_member.py`](../../sw/litex/ctrl_sim_member.py)). `test_ctrl_arm_window.py` runs
[`ctrl_arm_window`](../../tb/verilator/ctrl_arm_window/README.md) in the same
way: the same window on an ARM's bus, alone and in the whole image for the
Zynq-7020 test board. It needs neither the RV32 SDK nor the CPU generator.
`test_zynq_image_rx.py` runs
[`zynq_image_rx`](../../tb/verilator/zynq_image_rx/README.md), the datapath of
that image with and without the receive filter. The first two and
`test_ctrl_fetch_port.py` need
the packages of `sw/litex/platform_image_pins.txt`. To add one, write
the same few lines, list it in `scripts/run_litex_sims.sh` and give its seconds
in `scripts/ci_litex_legs.py`.

`test_soc_timing_cuts.py` (#814) grades the three register boundaries on the
SoC's `sys` paths that set the route WNS. It builds each path on the real
LiteX, LiteSPI and LiteDRAM code with the shipping call: `MilanSoC.add_spi_flash`
behind an AXI-Lite master on the Wishbone bus, and `cross_cpu_memory_ports`
and `add_staged_sdram` under LiteX's `add_sdram`. Its structural arms walk the
elaborated migen netlist from each endpoint back to the flip-flops that feed it
through logic alone. No AXI-Lite bridge or LiteSPI core flip-flop may reach a
PHY flip-flop through the stage between them, and no PHY flip-flop a core
flip-flop. No LiteDRAM converter or core flip-flop may reach an address
crossing FIFO's LUTRAM read address. No LiteDRAM refresher flip-flop may
reach a bank-machine or multiplexer flip-flop through the refresh request.
The same builds with each stage replaced by wires, or by LiteDRAM's own
refresher, must fail those arms. The failures must name the bridge state into
the PHY counter, the burst-to-beat counter into the FIFO address and a
refresh timer into a bank machine's FIFO level. Its behaviour arms read the
flash image through the stage at exactly two more bus cycles a word in a
burst and eight on a new burst, every command inside its chip select. They
require LiteDRAM's native port to see the same handshakes, cycle for cycle,
with the DRAM stage and without it, and LiteDRAM's own precharge-all and
refresh commands each exactly one cycle later at the same spacing. With the
ZQCS period cut to 6 cycles, which keeps the shipping period's gcd of 2 with
tREFI, the precharge-all, refresh and ZQCS commands must each be LiteDRAM's
own one cycle later. The run holds two ZQCS, the second after the ZQCS timer
has re-phased at the first one's end. The stage with its ZQCS timer starting
at reset, which issues no ZQCS there, must fail that arm. Then each stage's output is stalled
at random: LiteDRAM's `aw` and `ar` READY, under back-to-back writes and then
reads beside writes; the flash PHY's command READY, behind LiteSPI's own
chip-select delay; and the core's flash data READY. The transfers must be the
issued ones, in order, with VALID and payload held until taken, and each
registered READY must hold beats. A planted lossy registered READY on each of
those streams must fail. The DRAM arms grade the native port's transfers and
one response a request, not read data: on the test's model PHY setup the DFI
write burst goes out masked, so every read returns zero with or without the
stage.

`test_retained_cdc_storage.py` (#640 lane M2) covers the seven retained SoC
crossing arrays: both MAC crossings and the five CSR channel FIFOs, built by
`milan_soc` with their RAM-friendly storage. The MAC crossings come from a
`MilanMAC` itself. Each runs beside a stock LiteX crossing of the documented
depth, on the same stimulus, at two clock ratios, in the read form the SoC's
Verilog gives it. Every handshake and valid beat must match on every edge.
The checks also grade order, capacity, a reset with beats in flight, and the
storage split. With every framing flag read, the Verilog that migen's and
LiteX's emitters write must read each block-RAM array through a register of
its own, the condition for Vivado to keep it in block RAM.
Seven controls each plant one defect into a scratch copy of `milan_soc.py`:
a half-depth array, an 8-beat crossing, a one-sided MAC reset, a CSR crossing
in the MAC reinit domain, a read port one entry ahead, `MilanMAC` without its
storage call, and arrays that register their read address. Each must fail its
named check.

`test_milan_gmii_mii.py` (#1032) checks the AX7101's GMII/MII stages and
THE MODE in migen's simulator
([GMII_MII_MODE.md](../design/GMII_MII_MODE.md)). The GMII stages must equal
LiteEth's on the same pads (G1, G2). MII sends and takes each octet as two
nibbles, low first (M1, M2, IEEE 802.3 22.2.3). THE MODE runs its three-phase
reset window and holds the mode across a published link-down (S1, S2).
`--self-test` plants the defects its `PLANTS` table lists in a copy of
`milan_gmii_mii.py`, each caught by its named check. `run_litex_sims.sh` runs
it. The mode itself is deferred (#1058): no shipping or lab image builds it.

Three benches cover the parts of a Zynq-7020 board with KSZ9031 PHYs, in
Verilator, each with a `--self-test` that plants a defect for every check:

- `test_milan_ksz9031_starter.py`: the PHY's 125 MHz is switched on over the
  management bus. The design waits until that clock runs. A PHY that kept its
  settings gets no write and keeps its link (#1328). A PHY with other pad
  skews than the pin constraints count on is refused. Wrong answers, and a
  reset at every step of the set-up, never end in a wrong setting. The link's
  loss is reported in the time that the board's page gives (#1379).
- `test_milan_rgmii_ksz9031.py`: the RGMII port at its pins, both directions.
- `test_milan_jtag_bridge.py`: register reads and writes over JTAG, for an
  image without a processor. A reset between two scans writes nothing. An old
  answer never comes under a new index.

[`test_milan_phy_port.py`](../../sw/litex/test_milan_phy_port.py) (#1292)
sends frames into the receive pins of the product's `MilanMAC`, once for each
receiver: GMII, MII, the switched GMII/MII in both modes, and RGMII. It sends
good frames, frames with one wrong bit, short frames and fragments of 0 to 4
octets, with the shortest gap. It checks the error mark, the final FCS count,
the statistics pulses with the time of each one for a wrong FCS, and the good
neighbours. It wants a fixed number of frames of each kind, and of each length
under 64 octets.

[`test_milan_jtag_image.py`](../../sw/litex/test_milan_jtag_image.py) exports
[the board's image](../integration/BOARD_ZYNQ7020.md) without Vivado. It
checks the port's reset, the constraint calls and the pin delays.
[`test_milan_arm_image.py`](../../sw/litex/test_milan_arm_image.py) does the
same for the image whose host is the ARM. It also wants one processing system
with the clock, the window and the interrupt on it, and no processor in the
fabric. It compares the datapath's parameters with the configuration, for the
standard image and for the test image, and the talker's channels with the
entity's stream format. A switch that the image cannot honour must stop the
build by its name: it tries every switch of `milan_soc.py`. Each configuration
in `configs/` must build or be refused as the test says.

[`bench_verdicts.py`](../../sw/litex/bench_verdicts.py) runs these six and
judges their planted defects. The harness must print one verdict for each
check. The defect must fail exactly the checks named with it. A harness that
crashes is an error, not a caught defect.

[`test_ctrl_crossing.py`](../../sw/litex/test_ctrl_crossing.py) (#1308)
elaborates the builder's mailbox with a stand-in for the split datapath. It
reads the nets from the Verilog that LiteX writes. Each port of `KL_mbx_cdc`
must share one net with the partner that the test's own list names, and with
no other port. The headers may hold no other port of a mailbox type, whatever
its name. Each run also plants its defects: a port that is gone, a type twice,
a port that nothing joins, an array in the place of one value, and a frame port
of a wrong width. A sweep then declares each port of the join wrongly, one at a
time: gone, turned round, of every other type, and of other sizes. The builder
must refuse them all. It must also refuse a mailbox whose numbers of
source and sink entries are not those of the image's entity (#1431).

`test_ctrl_memory.py` (#640 M8a) grades the split placement's firmware
memory: [`ctrl_memory.py`](../../sw/litex/ctrl_memory.py)'s bank plan, a
planted defect for every rule in `ctrl_memory.RULES` refused by that rule
(the 56.0 RAMB36 budget accepted and 56.5 refused), the real
`milan_soc.CtrlMemory` in simulation at the largest image's banks across the
whole decoded window, and a probe linked by
[`ctrl_split.ld`](../../sw/firmware/ctrl/plat/litex_vexii/ctrl_split.ld), whose rom words
must equal its `objcopy -O binary` image and whose load segments, emptied or cut
short, are refused by rule. Its SoC arm runs
`milan_soc.py`'s own `main()` on the shipping 1x1 config's argv without
Vivado: the three planted controls (an allocation over budget, a memory-map
overlap, a staging buffer of another shape), an emptied reset segment and the
two lone flags are refused, and the split export holds the image's banks and no
BIOS memory.
That arm refuses LiteX's firmware data packages, which the `elaborate` job does
not install, so it grades the same in any interpreter.
It requires the
[split control memory](../design/SPLIT_CONTROL_MEMORY.md#3-named-refusals)
rule table to equal `ctrl_memory.RULES`. Its fifty-nine mutants each rebuild one
function or class with a rule or property removed or weakened, and each must
turn its arm red by name; an arm that fails unmutated grades no mutant.
Twelve of them are its CPU decode arm's (#791,
[`ctrl_memory_decode.py`](../../sw/litex/ctrl_memory_decode.py)), which grades the
aligned power-of-two pieces the split CPU's generator is handed and the refusals
of a CPU whose generator may read any other region list.
Its mapper arm runs [`ctrl_memory_ooc.py`](../../syn/ooc/ctrl_memory_ooc.py)'s
`main()`: the target platform's ledgered point is refused without
`--ledgered`, and mapped at 59.0 RAMB36 with it. The override is refused on
another image and on a tag that names none. Three more mutants rebuild that
`main()` with the override ignored, applied to every image, or accepted for a
tag that names no image, and each must turn a mapper check red (#665 S9). The
link arm needs an RV32 compiler (`sw/firmware/gtest/fw_rv32.py` finds the
pinned SDK); without one the member declares a skip.

An access that is never acknowledged must not wedge either bridge or the shared
bus.

## 3. SoC-level simulation - `sw/litex/milan_sim.py`

Boots the real LiteX BIOS on the softcore with the real `milan_datapath`
mapped at `0x9000_0000`, over Verilator - proves the CPU⇄CSR path end to end
(milestone M-A2: BIOS reads ID `"MILN"`).

```sh
cd sw/litex && ./milan_sim.py --non-interactive
```

Detail (incl. what each of the three sim layers can and cannot catch):
[SIMULATION.md](SIMULATION.md).

## 4. Device-portability check - `syn/yosys/`

sv2v + Yosys `synth` + `hierarchy -check` over every top in the
[`syn/yosys/run.sh`](../../syn/yosys/run.sh) `tops` array (the authoritative list; fails on any
leftover vendor primitive), plus a concrete non-Xilinx mapping:

```sh
cd syn/yosys
make          # generic, device-independent
make ecp5     # Lattice ECP5 mapping
```

Proves synthesizability off-Xilinx, not behaviour (layer 1 does that) and
not timing. See [Section 5 of ../integration/PORTING_GUIDE.md](../integration/PORTING_GUIDE.md#5-proving-it---the-open-toolchain-portability-check).
`run.sh` ends with two structural checks. The tied-input gate
([`scripts/check_tied_inputs.sh`](../../scripts/check_tied_inputs.sh), the RMON class) looks for datapath
inputs that no build drives. A struct input carries many values, so the gate also guards each field.
[`check_struct_inputs.py`](../../scripts/check_struct_inputs.py) refuses every line of `milan_soc.py`
that wires a struct input apart from the whole face.
[`check_struct_fields.py`](../../syn/yosys/check_struct_fields.py) looks for constant fields in the
netlists of the modules that make the values. The second check is the
observer-purity check ([`syn/yosys/check_tap_purity.sh`](../../syn/yosys/check_tap_purity.sh) — taps/telemetry must
never drive the observed streams' nets; standalone it is exit-coded and
self-tests against a deliberately-broken fixture).

## 4b. RTL lint - `scripts/lint_rtl.py` (the ratcheted gate)

Verilator `--lint-only` over **every module in `hdl/`**, each as its own top,
~10 s on a 4-core runner, wired into the `rtl` workflow as a step *before* the
suite sweep so a lint break is a one-minute verdict rather than an hour's wait.

A module whose header gives a parameter no default, such as a block moved out of
`milan_datapath`, cannot elaborate on its own. It is linted inside the modules
that instantiate it, at their values. `--check` fails unless Verilator's own
elaborated tree of a swept top holds it, so an instance under a generate branch
that is off at the parent's defaults does not count.

A module is linted at its default parameters. A branch that is off there needs
a row in [`lint_placements.py`](../../scripts/lint_placements.py), which lints
the module once more with the branch on. `milan_datapath` has one, for the
control protocols in firmware (`CTRL_SPLIT_P=1`), as the AX7101 ships them.

```sh
python3 scripts/lint_rtl.py            # sweep + census; lowers the ratchet
python3 scripts/lint_rtl.py --check    # the CI gate; writes nothing
python3 scripts/lint_rtl.py --pragmas  # just the `lint_off` gate (instant)
python3 scripts/lint_rtl.py --self-test  # prove the pragma gate still bites
```

**Why Verilator and not Verible** — both were run over the same 89 files
(2026-07-27), so this is measured, not assumed:

| | findings | width findings | cost in CI |
|---|---|---|---|
| Verilator `--lint-only` 5.050 | 188 | **155** (`WIDTHTRUNC` 74 + `WIDTHEXPAND` 81) | zero — the suites already cache this exact binary |

(the 188 is the opening measurement both tools were compared on; the ratchet
has since been paid down to 150 — see below.)
| Verible v0.0-4084, default rules | 1004 | **0** — it has no elaborator | 16.4 MB download + a second cache entry + a second version pin |

916 of Verible's 1004 are pure style, the biggest single rule being 356
`parameter-name-style` — whose default pattern rejects essentially every
parameter in the tree, because [Section 1 of `../../CONTRIBUTING.md`](../../CONTRIBUTING.md#1-hdl-house-style-cemal-dogan--oguz-kahraman-school)
mandates the `_C`/`_P` suffix convention Verible does not expect. Disable
every rule that fights the house style and **three** rules survive, worth
**15** findings (`undersized-binary-literal` 9, `posix-eof` 4,
`case-missing-default` 2 — Verilator already reports 1 of those 2). Fifteen
findings do not buy a second toolchain. Revisit if the tree ever adopts
Verible's naming conventions, or if a *formatter* is wanted — a different job
from this gate.

**Three verdicts, only one of them ratcheted:**

| Verdict | Ratcheted? | Why |
|---|---|---|
| Malformed / unbalanced / unjustified `lint_off` | **no — hard fail** | `lint_off CODE // prose` builds under 5.050 and *does not* build under 5.020; no violation count can express "this file stops building elsewhere". An unexplained `lint_off` is the same defect class as an unexplained tied-off input |
| A module that will not elaborate (`MODMISSING`) | **no — hard fail** | that is a broken build or a broken sweep, not a finding |
| Everything else Verilator codes | **yes** | [`../../scripts/lint.budget`](../../scripts/lint.budget), per directory |

The ratchet is the [`gen_module_matrix.py --check`](../traceability/gen_module_matrix.py)
pattern: a normal run only ever **lowers** an entry, `--check` fails when a
directory exceeds it, and nothing can raise one. It opened at **188** on
2026-07-27 and stands at **150** across 12 directories — `WIDTHEXPAND` 73,
`WIDTHTRUNC` 64, `SYNCASYNCNET` 5, `MULTIDRIVEN` 4, `CASEINCOMPLETE` 2, then
one each of `DECLFILENAME` and `ALWCOMBORDER`. The 38 that went were **one
root cause**: `axi_stream_if` defaulted `TDATA_WIDTH_P` to 32 in a tree where
all 53 instantiations pass 64 explicitly, so any module whose only stream port
is the interface was linted at a width nothing builds it at. Defaulting it to
64 took `SELRANGE` 20 → 0 plus 18 width findings, closed the `ENUMVALUE`
(`KL_adp_parser` gained the explicit cast **and** the tree's first Verilator
suite for it), and retired two `lint_off SELRANGE` pragmas whose recorded
justification had been false since those modules moved to flat 64-bit ports.
The remaining `SYNCASYNCNET` 5 were investigated and deliberately **not**
fixed — see the note in [`../../scripts/lint_rtl.py`](../../scripts/lint_rtl.py);
they are one house-rule deviation (`posedge clk_i or negedge rst_n`, which is
correct for a LiteX `AsyncResetSynchronizer`-driven reset) selected by a
second, correct thing (a 2-FF reset bridge into the audio domain), and
`milan_datapath`'s is inherited from its children rather than its own. Every
one of
them is **printed in full on every gated run**: a ratchet that hides what it
grandfathers is a silent cap, and this project already paid for that once
(`check_tied_inputs.sh`, Section 4).

Waivers are tables in the script, each naming the reason *and where the reason
is recorded* — `TIMESCALEMOD` (a lint-only artifact: two of 95 files carry a
`` `timescale ``, so Verilator flags the other 93) and `PINMISSING` on
`axi_stream_if`'s provably-dead `clk`/`rst_n` ports. [`third_party/verilog-axis`](../../third_party/verilog-axis)
is on the resolution path and is **never linted** — it is upstream code.

## 5. Legacy / auxiliary testbenches

| Where | What | Status |
|---|---|---|
| [`tb/utests/`](../../tb/utests) | Hand-written SystemVerilog TBs run under Vivado **xsim** (`vivado -mode tcl -source <tb>.tcl` where a `.tcl` exists) | **Superseded** for regression by the Verilator suites ([`tb/utests/802_1q_traffic_shaper/README.md`](../../tb/utests/802_1q_traffic_shaper/README.md) maps old→new); waveform-inspection style, not exit-code gating |
| [`tb/itests/`](../../tb/itests) | xsim integration TBs: `ptp_timestamp/` (has `.tcl`, Vivado 2023.1) and `802_1q_traffic_shaper/` (**`.sv` only - no `.tcl` runner**) | Legacy; the Verilator `milan_dp`/`datapath` suites cover the integration seams without vendor tools |
| [`tb/avtp_packet_gen_sv/`](../../tb/avtp_packet_gen_sv) | Randomized AVTP packet-generator class library for the xsim TBs (Modelsim/Questa: `cd tb/avtp_packet_gen_sv/examples && do run.do`) | Development aid, in-progress |
| [`tb/common/`](../../tb/common) | `axi_stream_driver.svh` - shared AXIS BFM class for the xsim TBs (the Verilator suites have their own C++ BFMs) | - |

## 6. On-silicon validation

**Mandatory first step after every flash:** run the UART grader on the build
box, which carries the board's console:

```sh
python3 scripts/baremetal_uart_smoke.py --port /dev/serial/by-id/<adapter>
```

The grader exercises direct bare-metal UART commands. It requires
`ID=MILN`, the current publication ABI, `AEM=loaded`, enabled
PTP/ADP/PP, nonzero GM and parent identities, a bounded path and pdelay,
consistent `CLKV_STAT`, `sync=1`, `asCapable=1`, `time_uncertain=0`, and an
advancing PHC. For `VERSION=0x0002_0060`, fabric is the sole product gPTP
owner. A direct verification-only option-OFF build instead must expose zero
GM/parent/path/pdelay, `sync=0`, `asCapable=0`, `time_uncertain=1`, and inert
legacy writes. Use a validated external JTAG/CSR transport for evidence not
exposed by the UART commands.

Bring-up order and board procedures:
[../integration/BOARD_PORTING_AX7101.md](../integration/BOARD_PORTING_AX7101.md)
(CSR ID read → MAC/PHY link → external-wire capture), [../integration/QSPI_FLASHBOOT.md](../integration/QSPI_FLASHBOOT.md)
(boot), [RUNNING_TESTS.md](RUNNING_TESTS.md) (all-layers walkthrough including
the board), and [../reference/REGISTER_MAP.md](../reference/REGISTER_MAP.md)
(CSR meanings). Current protocol validation status:
[Milan v1.2 audit](MILAN_V12_AUDIT_2026-08-16.md).

## 6c. Controller-side validation -- la_avdecc and Hive

**STANDING RULE: every round validates with BOTH la_avdecc and Hive.** They are
not interchangeable with the repo's own tools. `avdecc/milan_controller.py` and
the behave models are OUR implementation of the standard; la_avdecc is a
third-party one, and Hive is a GUI over that same library. A defect that both
our tools and our models share is invisible until a foreign implementation
parses the wire.

Everything below runs on an external peer/controller host whose AVB NIC sees
the DUT. Interface names and physical paths are site-local bench configuration,
not repository constants.

### The counters probe (scriptable, has a verdict)

```sh
ssh <peer-host>
cd ~/la_avdecc-probe/bin && sudo -n ./counters-probe <avb-iface>
```

**GRADE IT BY PARITY, NOT BY ITS EXIT CODE (measured 2026-08-15).** Run the
same probe against the Milan-validated reference peer on the same wire and
compare the two transcripts. On the 0x004A build ours and the peer's are
identical line for line: `GET_COUNTERS ENTITY` refused `NOT_SUPPORTED` by
both, `STREAM_INPUT 0` Success with `counters_valid 0x00000FFF` on both,
`STREAM_INPUT 999` `NO_SUCH_DESCRIPTOR` on both, `AVB_INTERFACE 0` Success
`0x00000023`, `CLOCK_DOMAIN 0` Success `0x00000003`, and **zero la_avdecc
complaints** on both. The peer nevertheless reports `DIRTY rc=5`, so that code
is unreachable: the compiled binary still expects `GET_COUNTERS ENTITY` to
succeed, which contradicts its own source (`expectSuccess = false`) and
contradicts a real Milan device, since an entity that keeps no ENTITY counters
must refuse. **The bar is: byte-identical behaviour to the reference peer and
`complaints = 0`.** If a true `rc = 0` is ever wanted, rebuild the probe from
its source first, minding the feature-define ABI trap below.

It links real la_avdecc 4.3.1-beta1, so it enforces what Hive enforces, and it
ends in a machine-readable line:

```
PROBE: verdict CLEAN|DIRTY (rc=<n>, complaints=<n>)
```

`rc` counts failed `GET_COUNTERS` calls; `complaints` counts la_avdecc's own
model-validation objections. **`CLEAN` is the pass criterion**, and the two
numbers fail for different reasons: a non-zero `complaints` means the library
rejected something about our descriptors, which is a worse finding than a
missing command.

What it exercises: `GET_COUNTERS` on ENTITY, STREAM_INPUT 0, **STREAM_INPUT
999**, AVB_INTERFACE 0 and CLOCK_DOMAIN 0. Index 999 is deliberate — a bad
index must be answered correctly, not crashed and not answered SUCCESS.

Historical gateware baseline measured 2026-08-14: **`DIRTY (rc=5,
complaints=0)`** because that build returned `NOT_IMPLEMENTED` for the five
requests. The current source serves the supported counter targets. Run
`scripts/verify_la_avdecc_counters.sh` to decode the fixed Stream Output
response fixture with the pinned reference library.

### The example controllers (full model, and connections)

`~/la_avdecc-src/examples/src` carries `entityDumper.cpp` (walks and prints the
whole entity model) and `simpleController.cpp`, alongside `discovery.cpp` and
`streamFormatInfo.cpp`. `~/la_avdecc-probe` is an install tree (`include/`,
`lib/`, `cmake/`) and is the **proven-good recipe**: `counters-probe` was built
against it and runs.

**TRAP, and it has bitten this project: the la_avdecc ABI is sensitive to
feature defines.** A program built with different defines than the library
links cleanly and then SIGSEGVs at run time. On a segfault, suspect the defines
before suspecting the device, and take them from the installed cmake config
rather than guessing.

### Hive

Hive is the GUI. Save its log and read it: it reports `Success` per descriptor,
names each `NOT_IMPLEMENTED` opcode, and emits deserialize warnings that no
other tool shows. Note that Hive is compiled with
`IGNORE_INVALID_NON_SUCCESS_AEM_RESPONSES`, so it **processes malformed
non-success responses anyway** — a size violation shows up as an `Info` line,
not a failure, and a stricter controller would reject it. Do not read a Hive
pass as proof a response is well formed.

## 6b. Bench evidence retention

The removed campaign runner is not a current product or repository
interface. Keep each bench run self-contained across the hosts that own it:
the build box (UART, JTAG and the external CSR transport), the Ubuntu server
(the two inline capture taps) and the controller bench host (the controller and audio endpoint):

- save the exact bitstream/AEM manifest and `csr.csv` used by the board;
- save the full `baremetal_uart_smoke.py` transcript and exit status;
- save external wire captures and controller transcripts with timestamps; and
- save any non-UART CSR observations together with the transport and address
  map used to obtain them.

Board-side evidence consists only of direct bare-metal firmware UART output.
Any unattended orchestration runs in site-local workstation tooling; its
behavior and notification policy are not specified by this repository.

## 6d. Unattended campaign vehicle

The unattended campaign runner left the tree with #259: its transport was the
retired target's remote shell, memory-poke and flash-log access, it had no
bare-metal consumer, and it was in no workflow or sweep. Its sixteen
target-agnostic files went with it rather than being re-targeted, because the
bare-metal board exposes only the UART. What stands in its place:

- the UART grader in Section 6 (`scripts/baremetal_uart_smoke.py`) is the
  per-flash acceptance step, and Section 6b says what to keep from each run;
- the desk half of the torture/compliance campaign is
  `tb/tools/torture_campaign.py` (`--self-test`, and `--checklist` for the
  bench steps a person performs) with the `@torture` behave tier described in
  [`tests/README.md`](../../tests/README.md);
- sync, GM loss and return, and wire-capture acceptance of the one AX7101 DUT
  against the Milan-validated reference peer are #117's lane, and the
  power-cut soak is #70's.

**Standing release campaigns (#396, REQ-VER-06).**
The [owner decisions of 2026-10-26](https://github.com/kebag-logic/milan-fpga/issues/396#issuecomment-6408072465) set these values.
Use one DUT and the reference peer.
The soak lasts 24 continuous hours with bidirectional streams bound.
The audio-integrity run rides inside that same window.
Include AAF and CRF; observe every declared stream index.
Complete 200 unattended cycles.
100 are idle cold cuts and 50 are cold cuts inside a journal commit.
The other 50 are soft resets with power held on.
Each soft reset is the controller's AECP REBOOT of ENTITY 0 (IEEE 1722.1-2021 7.4.43, #787).
A soft reset never stands in for a cold cut.
These numbers are project release policy, not Milan-prescribed durations.

Generate the plan without accessing hardware:

```sh
python3 -B tb/tools/torture_campaign.py --plan --areas soak,audio,power --json \
  --dut "$DUT_SPEC" --peer "$PEER_SPEC" \
  --soak-duration-s 86400 --soak-interval-s 60 \
  --audio-duration-s 86400 --audio-context-s 5 \
  --power-cycles 200 --idle-cycles 100 --commit-cycles 50 --reset-cycles 50 \
  --persisted-items configuration,sampling_rate,stream_format,presentation_time_offset,channel_mappings,clock_source,entity_names,object_names,stream_binding \
  --restore-bound-s 30 --boot-margin-s 5 --power-off-hold-s 8
python3 -B tb/tools/torture_campaign.py --coverage-by-area --areas soak,audio,power \
  --dut "$DUT_SPEC" --peer "$PEER_SPEC"
python3 -B tb/tools/torture_campaign.py --self-test
python3 -B tb/tools/torture_release_mutants.py
python3 -B -m behave tests/features/torture_campaign_plan.feature -f plain
```

Set both topology specifications from the candidate's served descriptors.
The built-in topologies are desk fixtures, not discovered hardware.
Use the existing `--dut` and `--peer` key/value format.
Include actual identities, AAF indices, and separate CRF indices.
AAF index sets or ranges overlapping CRF are refused.
`--persisted-items` defaults to the eight Milan items of #70 and the binding.
They are `configuration`, `sampling_rate`, `stream_format`, `presentation_time_offset`,
`channel_mappings`, `clock_source`, `entity_names`, `object_names` and `stream_binding`.
`RELEASE_PERSISTED_ITEMS` holds the clause behind each one.
Additional project items may be appended to the list.

`release_eligible` judges configured prerequisites for each area only.
Every release repeat requires that complete inventory and explicit topology.
Each also requires `soak_interval_s <= 60`, the sampling ceiling.
This ceiling retains the existing minute counter-walk cadence.
It is project policy, separate from device counter-update intervals.
Each requires `restore_bound_s <= RELEASE_RESTORE_BOUND_S`, provisionally 30 seconds.
Tighter restoration bounds remain eligible when other prerequisites hold.
These shared prerequisites describe the paired release profile.
Selecting only one area retains those shared profile checks.
The soak additionally requires at least 86400 continuous seconds.
The audio run additionally requires at least 86400 seconds inside the soak.
Power additionally requires 200 cycles: at least 100 idle, 50 commit and 50 reset.
Larger profiles must still meet all three phase minimums.
Failure of any prerequisite emits `release_eligible: false`.
It cannot qualify a release.

Each CLI topology must explicitly provide `entity`, `mac`, and CRF indices.
The general parser's `entity_id` alias does not attest explicit provenance.
Use `entity` for release eligibility.
It also provides both AAF counts or both index sets.
Mixing a count and an index set is supported.
Partial overrides remain diagnostic because they inherit fixture data.
API callers supply both devices and attest `topology_explicit=True`.
The flag cannot verify descriptor provenance or physical capabilities.
It proves neither actual coverage nor completed campaign evidence.
The bench must validate these independently on the exact image.

Each emitted operation is a repeat contract for workstation tooling.
`release_soak` binds compatible pairs before starting its observation window.
Every listener has one source; multicast handles unequal stream counts.
Unbound outputs are observed but need not transmit.
Counter targets enumerate all indices independently of those bindings.
Sample at baseline, each interval, and the exact endpoint.
Include the final partial interval when duration is indivisible.
Never accumulate separate runs into the 24 continuous hours.
Teardown follows the final snapshot.

| Soak evidence | Required result |
|---|---|
| Milan 5.3.7.7/5.3.8.10, Tables 5.4/5.6 counters | Every index; valid masks/invariants; no unexplained resets |
| `SEQ_NUM_MISMATCH`, `STREAM_INTERRUPTED`, `LATE_TIMESTAMP`, `EARLY_TIMESTAMP`; Milan Table 5.6; IEEE 1722-2016 4.4.4.6 | Zero growth on every Stream Input, CRF included, throughout the soak |
| `MEDIA_UNLOCKED` | Zero growth outside a recorded planted event, explained or not; an increment is excused only between two reads inside its input's planted window, one per event |
| Wire `mr`, media-clock events, MEDIA_RESET; IEEE 1722-2016 4.4.4.3, Milan Tables 5.4/5.6, Annex B.1.2 | Each toggle and increment has a recorded source change, CRF disruption, or received CRF `mr` toggle; eight-PDU hold per stream; GM change alone fails |
| Coherent fabric gPTP publication and transition history | No `asCapable` loss; Milan 4.2.6.2.4 |
| Timestamped discontinuities and wire `tu` intervals | Contain at least one recorded discontinuity in `[observed_start - observation_resolution_s, clear)`: GM identity change, GM time-source change, or other detected gPTP discontinuity; measure from the last recorded discontinuity before `tu` clears; clear within 2.25 seconds plus stated observation resolution; after a GM change, hold at least 0.25 seconds, allowing that resolution; uncorrelated `tu` fails |
| `AVTPRX_TSD`, signed nanoseconds | Fresh margin observations for `STREAM_INPUT[0]` only |
| DUT uptime | Monotonic advance, with no reboot |

Use `check_release_soak_counters` for the counter rows above.
Supply every Stream Input's reads, each with `target`, `timestamp_s` and `values`.
Read the five counters at baseline, at every interval and at the endpoint.
Name every input, CRF included, in `targets`; a missing series is NOT RUN.
Supply the runner's planted-event log: `target`, `kind` and `window_s`.
An explicit empty list records that nothing was planted; `None` is NOT RUN.
Read the target's counters at the start and at the end of each planted window.
An unlock is excused only when both reads around it lie inside that window.
That confines the exception to the planted event's own samples.
An unlock in a periodic interval that merely meets a window stays unexcused.
Each planted event excuses at most one increment per input.
A decrease of any counter is a reset and fails the soak.

The [corrected decision](https://github.com/kebag-logic/milan-fpga/issues/396#issuecomment-5857765949) governs the `mr`/`tu` release checks.
Use `check_release_mr` separately for each stream and counter endpoint.
Include both directions, AAF, and CRF.
Provide the stream ID and these timestamped records:

| Record list | Required fields | Source |
|---|---|---|
| `pdus` | `stream_id`, `timestamp_s`, `pdu_index`, `mr` | AVTP capture; indices are unwrapped and consecutive within each stream |
| `causes` | `stream_id`, `timestamp_s`, `kind` | Controller readbacks and received CRF captures, mapped to affected talker streams |
| `media_reset_reads` | `stream_id`, `timestamp_s`, `value` | One descriptor's GET_COUNTERS MEDIA_RESET readings, with baseline and endpoint |

Cause kinds are `media-clock-source change`, `CRF disruption`, `CRF mr toggle`.
Controller evidence must establish the affected stream's clock-source lineage.
CRF causes require recorded derivation from that received CRF stream.
A GM edge or PHC step alone is no cause.
The [#602 ruling](https://github.com/kebag-logic/milan-fpga/issues/602#issuecomment-5859297355) excludes PHC-only re-bases as `mr` causes.
A PHC-only re-base leaves `mr` unchanged.
The existing `tu` path signals that gPTP discontinuity.
It adds no step-only MEDIA_RESET increment.
Each cause excuses at most one toggle per stream.
Causes are consumed chronologically, preserving later matches.
The check filters by stream before counting its PDUs.
The first captured PDU establishes the prior `mr` level.
Capture starts before the observation window and includes every PDU.
Continue until the final toggle has held eight PDUs.
An earlier retoggle fails; an unfinished tail is NOT RUN.
Packet gaps, malformed records, or missing resolution are NOT RUN.
Explicit empty lists with complete capture represent observed silence.
They differ from missing records, represented by `None`.

Let R be the recorded relative event/capture timestamp resolution.
Include frame-launch latency and correlation error when deriving R.
The cause window is `[toggle - R, toggle + R]`.
No fixed coincidence window replaces that measured bound.
Every verdict includes R, even when evidence is missing.
Require `2 * R < 1 s`, the counter-update ceiling.
The coincidence window must be narrower than that observation interval.
Thus the deciding resolution limit is `1 s / 2`.
Resolution at or above that limit yields NOT RUN.
The verdict records this limit as `resolution_limit_s`.
Counter intervals may finish after their causing wire toggle.
Milan Tables 5.4/5.6 bound that delay by one second.
For adjacent reads, match caused toggles in `[before - 1 - R, after + R]`.
The one-second term is the device update ceiling, not sampling cadence.
Each increment consumes a distinct matching toggle within that window.
The same toggle cannot explain two increments of one counter.
Several toggles may contribute to a single device observation interval.
Therefore, increment and toggle counts need not be equal.
A MEDIA_RESET decrease is reported as a counter reset.
Table 5.4 resets the counter when the talker starts.
It is never decoded as billions of new increments.
This fails the soak and requires counter-walk investigation.
Even an explained talker restart interrupts the continuous soak.
Retain the start evidence when interpreting the reset.
Input and output counters are graded separately against their captures.
Supply `capture_complete=ReleaseCapture((start, end), complete=True)` from capture metadata.
The object records the window and completeness together.
With boolean `True`, the first and last PDUs bound coverage.
Silent captures require explicit endpoints; empty PDUs cannot prove duration.
The span must cover `[first read - 1 - R, last read]`.
It must also contain every supplied stream PDU.
An insufficient span yields NOT RUN for the `mr` checks.
Complete evidence must cover counter windows, including delayed updates.
Missing records produce NOT RUN, which cannot qualify a release.

Periodic healthy reads cannot prove that intermediate transitions never happened.
Retain continuous transition, streaming, and uncertainty evidence too.
Unavailable event evidence leaves the release gate unsatisfied.
The single-index timestamp register cannot prove other streams' margins.
Record wire-capture and correlated event-timestamp resolution in seconds.
It includes launch-to-capture latency and event-to-capture correlation error.
Periodic counter-read cadence cannot supply that resolution.
The bound is 2.25 seconds plus that recorded resolution.
Missing resolution or discontinuity evidence cannot pass.
Each `tu` interval contains at least one recorded discontinuity.
Containment uses `[observed_start - observation_resolution_s, clear)`.
The observed start is the first captured `tu=1` packet.
The clear is the first subsequent captured `tu=0` packet.
AAF and CRF latch `tu` at frame launch.
Their first observed packet can lag the causing discontinuity.
Allow the stated resolution before the observed start, inclusive.
An event exactly at clear remains excluded.
The [round-5 decision](https://github.com/kebag-logic/milan-fpga/issues/396#issuecomment-5856062292) defines this start-edge allowance.
Accepted kinds include GM identity and GM time-source changes.
Other detected gPTP discontinuities include PHC settime/adjtime and fabric discontinuities.
Measure from the last recorded discontinuity before `tu` clears.
The [round-4 decision](https://github.com/kebag-logic/milan-fpga/issues/396#issuecomment-5855792297) defines this anchor.
Every discontinuity reloads the implemented holdover.
Sync requalification must finish within the same clearing deadline.
Use `check_release_tu_history` with complete interval and discontinuity evidence.
Supply every `tu` interval and every recorded GM change.
Grade each stream over the complete observation window.
Capture boundary tails until all GM minimums can be judged.
An explicit empty interval list records continuously clear `tu`.
A missing list is NOT RUN; uncovered GM changes fail.
Ordered intervals must be separate and have positive duration.
`check_release_tu` remains the single-interval diagnostic entry.
It grades every GM change supplied to that entry.
Supply the measured observation resolution.
The history check uses the fixed 2.25-second release bound.
Supply `gm_changes_s` separately, including an explicit empty history.
GM identity changes also count as discontinuities automatically.
Missing GM history produces NOT RUN.
Let R be the recorded relative event/capture error bound.
True hold d is observed as h within `d +/- R`.
The minimum accepts `h + R >= 2 s`.
Consequently, a PASS guarantees only `d >= 2 s - 2R`.
Require `2R < 0.25 s`, the distance of the two bounds.
Thus `resolution_limit_s` is 0.125 seconds, with equality refused.
The upper check requires `h + R <= 2.25 s + R`.
Equivalently, require `h <= 2.25 s`, guaranteeing `d <= 2.25 s + R`.
No additional resolution ceiling applies.
Coarser resolution yields NOT RUN, even with no intervals.
Each verdict records the measured resolution and applicable limits.
Single-interval verdicts also record their deadlines and latest possible clears.
`latest_clear_s` is the observed clear plus R.
`deadline_s` is the last discontinuity plus `2.25 s + R`.
Its timestamps share the capture's correlated host clock.
Include only recorded discontinuities of the accepted kinds.
For example, a GM edge occurs at zero seconds.
A PHC step follows at 0.2 seconds.
Clearing at 2.37 seconds passes with 0.001-second resolution.
Clearing at 2.55 seconds fails under that same resolution.
An interval without a recorded discontinuity fails.
With 0.001-second resolution, consider one event before observed start.
An event 0.0005 seconds before start counts as contained.
An event 0.002 seconds before start does not count.
An event exactly at start counts, including with zero resolution.
The clearing deadline still uses the recorded event timestamp.

The first contained event must also satisfy `event <= observed_start + R`.
Thus the rise itself must coincide with a recorded discontinuity.
An interval spanning zero through 10.4 seconds fails this check.
Its lone discontinuity at 10 seconds cannot justify its rise.
Authority: IEEE 1722-2016 4.4.4.7; Milan Annex B.1.1.
B.1.1 states 0.25 seconds; the project reads this as a minimum.
This design waits longer, 2 seconds (#1335), and the soak checks that.
Require `clear + observation_resolution_s >= last_GM_change + 2`.
Every recorded GM change must have a covering interval.
A change at clear belongs to no preceding interval.
A change with `tu` never set also fails.
Use the latest covered GM change for each interval's minimum.
A subsequent PHC step reloads only the upper-bound anchor.
At 0.001-second resolution, clearing 0.3 seconds after GM fails.
Clearing at 1.999 seconds meets the minimum with that resolution.
Non-GM discontinuities remain valid causes without the GM minimum.
[`KL_ptp_clock_validity.sv`](../../hdl/ieee8021as/ptp_timestamp/KL_ptp_clock_validity.sv) implements 2-2.25 seconds.
B.1's recommended five-second media-clock holdover never bounds `tu`.

**The audio-integrity run (`audio.integrity`).**
Its [signal design](https://github.com/kebag-logic/milan-fpga/issues/396#issuecomment-5978644444) is a bit-exact counter on every digital path.
`release_audio_integrity` runs concurrently with `soak.continuous`, inside its window.
It starts after the soak binds every pair and starts timing.
It ends at or before the soak endpoint and lasts at least 86400 seconds.
Those seconds are qualified, observed capture, defined below.
So each capture runs past them at both ends by its guard samples and by any logged loss.
The soak window outlasts 24 hours by as much.
Every channel of every bound AAF stream carries the counter, in both directions.
The DUT talker reaches an external digital capture through the reference peer.
The reference peer feeds the DUT listener, its TDM output and the direct TDM capture (#451).
The DUT's TDM loop is graded as well.
CRF streams carry no audio samples, so no counter rides on them.

Each word is S32, with the 24-bit sample in bits 31:8 and bits 7:0 zero.
The #451 and #629 captures use the same layout.

| Sample bits | Content |
|---|---|
| 15:12 | The channel number, the channel index plus one |
| 11:1 | The sample's absolute position `n`, modulo 2048 |
| 0 | Bit `n mod 32` of block `n div 2048`'s code: the block number times `0x9E3779B1`, modulo 2^32 |

No valid word is zero, so silence stays distinct from data.
A corruption can still make a word zero, and that word reads as silence.
Thirty-two consecutive samples of one block give the block number.
So the counter repeats only after 2^43 samples.
That is about 530 days at 192 kHz, the highest rate in Milan v1.2 6.2 (Table 6.1).
A 24-hour run is 1.66e10 samples at that rate, and 4.15e9 at 48 kHz.
Any 64 clean samples fix a channel's absolute position.
Eight channels peak near -47 dBFS.
The 2048-sample wrap is a 23.4 Hz sawtooth at 48 kHz, so keep it off loudspeakers.

`grade_audio_counter_capture` grades one headerless interleaved S32 capture.
State its channel count, byte order and rate, as `tb/tools/thdn.py` callers do.
`tb/tools/thdn.py` documents the external capture as big-endian.
The #451 direct TDM capture recorded little-endian words.
Supply the capture as bytes or as an iterable of chunks, so a 24-hour file streams.
`tags` names each channel's number; `None` marks a channel without the counter.
Each channel is graded on its own.
A slip on one channel, or a channel without the counter, leaves the rest on the fast path.
Each channel's number and position are acquired from its first 64 clean samples.
A mismatch opens a window that closes at the next 64 clean samples.
Their decoded position sizes every slip inside the window exactly.
Each event is classified at its capture index:

| Class | Signature |
|---|---|
| `dropped`, `n` | The position resumes `n` samples ahead |
| `repeated`, `n` | The position resumes `n` samples behind |
| `silence`, `n` | `n` zero words; `inserted` when the content resumes where it stopped |
| `bit-flip`, `n`, `mask` | `n` corrupted words, with the OR of their XOR masks against the expected words |
| `swap`, `n`, `partner` | `n` words exchanged both ways with the partner channel |
| `unresolved`, `n`, `mask` | At either end of a capture, `n` words that differ from the track only in the code bit |

An `unresolved` event is a slip of whole blocks or a code-bit corruption; the capture cannot tell which.
Its `located_within` bounds the sample the slip would be at.
It is a DUT event, so it fails the run, but it never claims an exact class.

These rules decide, in order, between patterns that look alike:

1. The channel number decides first.
   Only a reciprocal exchange is a `swap`.
   A flipped channel number, or another channel's word copied in, is a `bit-flip`.
   Its `matches_channel` names the channel whose word it equals.
2. A channel swapped from the first frame is a `swap` over the whole run.
   Its counter is still tracked, so its planted arms are still found.
3. One word that leaves the track and returns at once is a `bit-flip`.
   The exception is a word equal to a neighbouring received word, which is a repeat.
   A one-sample hold reads as 1 repeated and then 1 dropped.
   A skip followed by a hold reads as 1 dropped and then 1 repeated.
4. Two or more words that leave the track and return, with one XOR mask against it, are one `bit-flip`, at any length.
   The exception is a mask that clears the channel number, which is outside the exactness scope below.
   Each word it makes zero reads as `silence` and splits the excursion.
   A word at either end under another mask is its own one-word `bit-flip` when no single offset explains the excursion.
   So is each word of a two-word excursion under two masks that no single offset explains.
   Otherwise each change of position is its own slip.

Rules 3 and 4 judge each departure against the offset in force when it leaves.
They judge again after every slip, so a slip and a corruption in one window are both graded, in either order.
That holds inside the exactness scope below, except for the planted-arm voids it states.
A word that no offset explains is cut out of its run of positions.
The offset in force before a change stays a candidate after it.
So a corrupted word that happens to fit the next track never strands the words after it.
Each slip takes the smallest size the positions allow.
A slip of whole blocks is placed at the first word that shows it.
A departure ends at the first word from which every word up to its return fits the offset in force.
It also ends at the first word that fits the offset in force after a leading stretch under one mask.
That holds when no single offset of whole blocks explains the stretch; the coincident words after it are its return.
An excursion under one mask that ends in a slip is one `bit-flip` and that slip.
That holds when no single offset explains its words and none is on the slip's track.
As slips it would be three events or more.
A slip of whole blocks has a `located_within` that runs back over the words that fit both tracks.
It runs on to the first word that shows the slip.
A corrupted word bounds it only where the two tracks differ; elsewhere its mask is the same on either side.

**Every reading balances.**
On every channel, the slips a reading reports sum to the shift its closing 64 samples decode.
Inserted silence counts as a slip back.
A reading that does not balance is never taken while one that does exists.
A held excursion's slips count until it returns, when its `bit-flip` replaces them.
The grader keeps that ledger per channel and checks it at every window after acquisition.
A window no reading balances is one `unresolved` event at its first sample.
Its reason reads "an unclassified corruption: no reading's slips sum to the shift the bytes decode".
So no unbalanced slip is ever reported.
Every reading balances by construction, so this is the guard behind it.

Where the bytes allow two readings, the planted-arm log decides at a logged arm.
Of the readings it tries, the grader takes another only when it has fewer DUT events, or as many and more arms found.
So the log never adds a DUT event, and an arm the capture does not show is still missed.
It does not try every reading the bytes allow.
So outside the exactness scope, a DUT event over a planted arm can void the run although a reading of the bytes finds the arm.
Inside the scope, the voids below are the only shapes that miss an arm, and a void blocks the release.
A DUT slip that undoes a planted slip arm at the next sample leaves one displaced word.
The log reads that word as the arm and the DUT slip, not as a corruption.
Arms may be planted closer than 64 samples.
A DUT slip beside an arm, at another sample, fails the run with every arm found.

Sixty-four corrupted words under one mask can decode as another track.
That track is the old one corrupted, so the grader holds it instead of adopting it.
Only the window's trailing words under that mask start the hold, so an event before them is graded on its own.
The old one is the track at the offset in force where those words begin.
That is the window's opening offset or one the reading reaches, whichever leaves the longest masked run.
So a slip before the excursion sizes the hold.
What is recorded before the hold must end on that offset, as the bytes do.
A reading that does not end there is read again with the masked words restored.
The held slips are then the ones the masked words read as from that offset.
A hold is made only where a slip of the reading may lie in the masked words.
A word that is the old track's own is the return, never a release.
If the words return to the old track, the whole excursion is one `bit-flip`.
It ends where the old track's words began, and the rest of the window is graded against the old track.
So a one-word event beside the excursion, at either end, is graded on its own.
Content that resumes nearer the old track than the held one has returned; a slip after the return is its own event.
If a word leaves the mask first, or a masked word follows the old track's own, the held events are released as the slips they are.

**The qualified interval.**
A slip of whole blocks changes only the code bit, so it shows only within 63 samples.
Any 63 consecutive samples hold one aligned 32-sample code group, so it always shows within them.
So a verdict proves a sample clean only when the 63 samples before it lie on the acquired track and the 63 after it were captured.
Every verdict states that interval in `qualified`.
It runs from 63 samples after the last counter channel's acquisition to 63 samples before the capture's end.
Nothing outside it is proved clean, so a slip there may pass unseen.
The interval decides what is proved clean, not which class a slip near its end receives.
A slip of whole blocks with fewer than 64 captured samples after its first differing word reads as `unresolved`.
That holds inside the interval too.
Two captures can be byte-identical while one hides such a slip in its last samples.
`qualified` also states the interval's frames, seconds and acquisition indices, and the logged losses inside it.
A logged loss is time that ran, but nothing in it was observed, so it does not count.
`grade_audio_counter_capture` takes `required_s`, 86400 seconds by default.
`PASS` needs zero DUT events and at least `required_s` observed seconds in the interval.
A shorter interval is `NOT RUN`, so a run without its guards cannot qualify; an observed event still fails.

Some patterns are bit-identical, so the signal cannot tell them apart.
These limits are stated, and a self-test arm pins each one:

- A flip of position bit 0 can make a word equal to its neighbour; it then reads as the slip pair it duplicates.
- A slip pair whose displaced words share one XOR mask with the track reads as a `bit-flip`, at any length.
  A repeat and a later drop of half a block, inside one region of that block, is one example.
  Where the pair's total is whole blocks, it reads as that `bit-flip` and a slip of whole blocks beside it.
  The corruption is judged against whichever track gives its mask fewer bits set, the slip first when that is the new track.
- A slip of whole 2048-sample blocks leaves bits 11:1 unchanged.
  It is found within 63 samples and sized exactly.
  `located_within` gives the samples it may have happened at.
- A slip whose track equals the old one under one mask is held until the masks part.
  Half a block inside a region of a block, and the blocks that invert the code, are such slips.
  The masks part at most one block later, and the slip is then sized exactly.
- Between events less than 64 samples apart, each slip takes the smallest size the positions allow.
  A code bit those sizes leave unexplained then reads as a code-bit `bit-flip`.
  The cluster's total is exact.
- A code-bit corruption less than 64 samples before a slip of whole blocks may make its word the new track's.
  When every word between them fits both tracks, the bytes are that slip alone at the corrupted word, and read so.
- A slip of whole blocks and a code-bit corruption less than 64 samples apart can give the same bytes in either order.
  That happens when the corrupted word is the other track's and only one word between them differs.
  The corruption then reads first, and the slip is located after it.
- A slip followed, within the words that fit both tracks, by a slip of whole blocks gives the bytes of one slip of their sum.
  It reads as that one slip.
- At a logged arm, the planted-arm log decides between such readings, as above.
  A DUT slip at a planted slip arm's own sample is one slip of their sum.
  Unless the DUT slip is whole blocks, the arm is then missed and the run is void.
- A one-word corruption on a planted slip arm's own sample, or the next one, may read first.
  It is then judged against the offset before the slip, and the slip is placed after it, within the arm tolerance.
  The bytes are the same either way.
- Beside a planted flip arm, on its channel, under a slip of whole blocks, the arm's word is the other track's where the two differ.
  So the bytes may be that slip on the other side of the arm, with the arm's code bit one sample over.
  Within the tolerance the arm is found, and `located_within` bounds the slip of that reading.
- A constant-mask corruption that a slip interrupts reads as the slips its words show.
  So does one whose words a single offset explains up to a slip at its return.
  Where an interrupted one's words before the slip are held as one mask, they read as one `bit-flip` up to the slip.
- At either end of a capture, fewer than 64 clean samples lie beyond a word whose code bit differs.
  So a slip of whole blocks and a code-bit corruption read the same there, and the stretch is one `unresolved` event.
  At the capture's end it runs from the first such word to the end.
  Before a channel's acquisition it runs to the last such word.
- Any other slip that 64 clean samples cannot confirm carries `unresolved`, with the smallest size its positions allow.
  That holds in a capture's last samples, and for a held excursion that the capture ends inside.
- A stretch longer than 65536 words without 64 clean samples is graded in pieces.
  A corruption with one mask stays a `bit-flip` with that mask in each piece; a slip in a piece carries `unresolved`.

Inside the exactness scope, two shapes beside a planted arm void the run, so the release cannot qualify.
Each event is still listed:

- A corrupted word on a planted slip arm's own sample, or on the one before it, that is another position's word.
  That is its channel's word at a position at most half a block (1024 samples) from the old or the new track's.
  It reads as a slip to that position and on to the arm's track, so the arm is missed.
  A mask that moves sample bits 11:1, with or without the code bit, can do this.
  For one corrupted word, the code bit alone, a channel-number bit or a pad bit cannot.
- A corruption of a planted flip arm's own word, on its channel, combines with the arm's mask.
  One beside it under the arm's own mask makes a two-word excursion of that mask.
  Either way the arm is missed.

`test_audio_composition_sweep` grades every placement of these one-word shapes.
It covers a one-word corruption 0 to 4 samples before or after each planted arm, on every channel.
It uses eight mask classes, two capture lengths and the release tolerance of 2.
Each case is checked against the class its bytes put it in: exact, a stated limit, or one of the voids.
`test_audio_slip_before_a_constant_mask` grades a short slip 1 to 64 samples before a constant-mask excursion.
Its excursions run 64 to 2049 words at three block positions, under five masks.

**The property and its exactness scope.**
Every capture meets one property, whatever its events.
A capture with a DUT event the bytes show never grades `PASS`.
Each such event is covered, on each channel it changes, by at least one listing.
A listing covers an event when its samples overlap the event's first word minus 63 to its last word plus 63.
A listing's samples are its words, and for a slip the samples `located_within` names as well.
The 63 is the furthest a slip of whole blocks can lie before the first word that shows it.
A DUT event inside a constant-mask excursion on the same channel may be covered by that excursion's listing alone.
The one exception is a DUT event that masks a planted arm at its sample.
The run is then void, and its reason says the source may not have planted the arm, or a DUT event may have masked it.
Events that cancel one another, or only move an arm within its tolerance, leave a clean run's bytes.
The capture does not show them.

Inside the exactness scope below, each listing begins within 63 samples of the event's first word.
A listing begins at the sample it names, its `capture_index`; a slip's `located_within` can start before it.
Outside the scope, the property promises coverage, not position.

`test_audio_compositions_never_pass_and_list_every_event` is the gate for the property.
It grades 288 seeded compositions of one to four DUT events over and beside each of the six planted arms.
The events are slips of 1 to 4096 samples, silences, swaps, copies, one-word corruptions and constant-mask excursions.
The excursions run up to 2100 words.
Their masks are the sweep's eight classes, the mask that clears the channel's number, and any other word.
It grades 48 more on each of the two capture lengths, with DUT events inside an excursion.
Each is a constant-mask excursion of 64 to 2100 words anywhere, under one of the sweep's mask classes.
One or two DUT events lie inside it, slips in three draws of seven, and half of them less than 64 samples before its return.
It checks the property, not a class: each event of each composition is covered on each channel it changes.
Where a run fails without voiding, it also checks that each DUT listing covers an event that changes its channel.
In a void run, a missed arm's own records are DUT listings, so that check does not apply there.
Each allowance it makes is pinned once: an arm moved within its tolerance, events that cancel, and an arm masked at its sample.

Exact classification, as the rules and limits above state, is claimed only for these shapes:

- One DUT event with at least 64 clean samples between it and every other event and planted arm.
  An excursion whose mask clears its channel number is the exception.
- A one-word corruption 0 to 4 samples from a planted arm, as `test_audio_composition_sweep` grades it.
- A short slip 1 to 64 samples before a constant-mask excursion, as `test_audio_slip_before_a_constant_mask` grades it.
  The excursion's mask makes no channel number zero or another channel's.

Any other composition grades `FAIL` or void, and may read in other classes.
Three such shapes are pinned, so a change to their reading is seen:

- A constant-mask excursion over a planted slip arm's sample may void the run, although a reading of the bytes finds the arm.
  `test_audio_excursion_over_a_slip_arm_may_void` pins one: `0x100` over five words from the repeat arm's sample.
- An excursion whose mask clears its channel number splits at each word it makes zero.
  That word is a block start whose code bit is 0, and it reads as one sample of `silence` between two `bit-flip` events.
  `test_audio_excursion_clearing_its_channel_number_is_split` pins one: 65 words under `0x100000` on channel 0.
- A constant-mask excursion that a DUT slip interrupts, away from the arms, fails, each event covered.
  `test_audio_excursion_a_slip_interrupts_keeps_its_bit_flip` pins one.
  It is `0x80100` over channel 0's words 4424 to 6149, with a DUT repeat of 3 at 6097 on every channel.
  Its words before the slip read as one `bit-flip` up to it.

The planted flip arm's mask `0x00000100` flips the code bit alone.
The word keeps its position bits, so it never equals a neighbour.

Start each capture once the counter flows on every channel.
Words before a channel's acquisition are graded against the track it acquires, so leading silence fails.
A channel that has not acquired the counter within its first 65536 frames voids the run at once.
That is usually a wrong layout or byte order, so the grader stops instead of reading the rest.
It may also be a channel the DUT never drives with the counter; the reason names both.
A channel that never acquires the counter, so has no qualified interval, is void for the same reasons.

Each event records its class, capture and acquisition indices, expected and received words, and times.
The capture tool records anchors: a capture index with its wall and gPTP times.
Record one at least every `audio_context_s` and one at the capture's end.
Supply them as `anchors`, beside the start times.
Supply the soak's recorded gPTP discontinuities as `gptp_steps_wall_s`.
An event's times are interpolated between the anchors around it.
They are never extrapolated past the last anchor.
gPTP time is never interpolated across a recorded discontinuity.
An unsupported time is `None`, and the event's `timing` says why.
The verdict lists `anchor_gaps`: each stretch between anchors more than `audio_context_s` apart.
It also lists the stretch after the last anchor when the capture's end has none.
Gaps never change the verdict; they show where an event's context is missing.
`context_wall_s` brackets each event by `audio_context_s`, five seconds by default.
Walk every stream's counters and the CRF sink's at least that often.
Walk the DUT's `SLIP_LB` and `SLIP_TDM` words and the gPTP state at the same cadence.

The source plants a drop, a repeat and a bit flip at both ends of the run.
Both ends means the first tenth of the capture and its last tenth.
Every arm lies inside the qualified interval; an arm outside it voids the run as `NOT RUN` by that name.
Their defaults are a 3-sample drop, a 2-sample repeat and mask `0x00000100`.
Log each arm with its class, capture index, size or mask, and channel.
An arm with no channel applies to every counter channel.
An arm's channel names the counter it was planted on, wherever that counter is carried.
`arm_tolerance_frames` is the log's recorded index error.
Each arm must be found with its class and its exact size or mask.
A missed arm voids the run as NOT RUN.
So does a set of arms missing from the first or the last tenth.

The capture tool logs its own losses as a capture index and a frame count.
A logged loss is a slip of exactly that size at that index on every counter channel.
Such slips are attributed to the capture and reported apart.
A logged loss that some counter channel does not show is NOT RUN.
So is a logged loss outside the qualified interval, where the capture cannot confirm it.
A loss stores no frames, but time runs through it.
The acquisition index adds every loss logged at or before an event, and its times follow.
A loss logged at an event's own index counts.
Every remaining event is DUT-attributed, and any one of them fails the run.

The sine pair, 997 Hz and 9,973 Hz, runs on another channel pair.
It crosses the analog path, converters included.
THD+N per block and the sample-exact predictor residual grade it.
No limit is decided for either, so `audio.analog-sine-pair` is NOT RUN.
It stays NOT RUN until a recorded decision sets the limits.

`release_power_cycles` emits idle, journal-commit and soft-reset repeat groups.
Each cycle establishes bindings and snapshots committed state first.
Record phase evidence before removing DUT power.
Confirm discharge; a reset command cannot satisfy a cold cut.
Record `power_off_hold_s` and the actual power-OFF/ON timestamps.
Its eight-second default follows `phys.dut-cycle.power-cycle`.
Hold power off for at least that configured duration.
Discharge must still be verified before applying power.
The effective minimum is the longer of hold and discharge.
Elapsed hold alone never proves a cold cut.
The [round-3 decision](https://github.com/kebag-logic/milan-fpga/issues/396#issuecomment-5855515133) defines post-cut timing.
T0 is the power-strip ON command's host monotonic timestamp.
Correlate capture timestamps with that same clock.
No network-readiness event starts or restarts a deadline.
Verify automatic restoration before any controller-assisted reconnect test.
Compare every configured persisted item before and after each cycle.
Set every item away from its image default before the cycle.
Otherwise a build that restores nothing would read back as restored.
Idle cuts and soft resets require the exact pre-cycle committed snapshot.
Commit cuts permit complete old or new committed snapshots.
Mixed or unreadable state cannot pass.
`check_release_state_restored` takes the pre-cycle, readback and default snapshots.
A commit cut also supplies a `ReleaseCommitCut`.
It holds the pending snapshot, the commit window `[start, end)` and the cut instant.
Both times come from the host monotonic clock of the cycle's T0.
Set every pending item away from its default as well.
Otherwise a build that falls back to its defaults would read back as the new snapshot.
A pre-cycle or pending value equal to its default, or a missing readback, is NOT RUN.
A cut instant outside the commit window hit no journal commit, and is NOT RUN by that name.
A bare pending snapshot without that evidence can still fail, but never pass.
A snapshot passed with an idle cut or a soft reset is ignored.

A soft reset keeps the DUT outlet ON before and after the reset.
The controller sends REBOOT of ENTITY 0; the DUT answers SUCCESS and reloads its configuration from flash.
The [reset design](../design/REBOOT_RESET.md) states what that reload resets and its bound.
Record the command's timestamp, the outlet state and the wire capture of the exchange.
Its T0 is that command's host monotonic timestamp.
Every post-cycle bound in the table below runs from that T0, as for a cut.
No power-off hold applies to a reset.
Two checks are the soft reset's alone.
`check_release_reboot` grades `power.reboot-reset`.
It needs the SUCCESS response, then ENTITY_DEPARTING, then the DUT's link down within 11 s of T0.
`check_release_gptp_relock` grades `power.gptp-relock`.
It needs asCapable again within the boot observation window.
Both measured link delays must also stay within 40 ns of their pre-reset readings.
The peer computes its delay from the DUT's Pdelay_Resp transmit timestamp.
The DUT computes its own from its Pdelay_Req transmit timestamp.
That is how a wrong TX timestamp after the reset shows (IEEE 802.1AS-2011 11.2.15).
The 40 ns tolerance is provisional until the bench's pre-reset spread ratifies it.
Milan v1.2 5.5.1.4 expects automatic recovery from "a power cycle or a simple reset".

| Measurement | Origin and required bound |
|---|---|
| First post-cut DUT `ENTITY_AVAILABLE` | Before T0 plus decoded advertised `valid_time`; Milan requires twenty seconds |
| Each persisted binding's first valid AVTP, both directions/CRF | T0 through `restore_bound_s`, inclusive; provisional default 30 seconds |
| Additional controller reconnect, after every automatic restoration passes | Successful `CONNECT_RX` through first valid AVTP; strictly below one second (#75) |
| Complete UART/reset observation | T0 until the next cycle or campaign end, at least `restore_bound_s + boot_margin_s`; margin defaults to five seconds |

Retain the last pre-cut advertisement's raw PDU and host timestamp.
Decode its own `valid_time` in two-second units.
Never substitute a configured literal or a later advertisement.
Require the captured field to equal 10 per Milan 5.6.2.
The plan starts the complete twenty-second window at T0:

```text
adp_deadline = 2 * pre_cut_valid_time
adp_elapsed = first_post_cut_available_host_s - t0_host_s
pass requires 0 <= adp_elapsed < adp_deadline
```

Boot must therefore beat the ADP valid time.
Power-off hold and pre-cut advertisement age are recorded provenance.
Neither is charged against the T0-based window.
Missing capture, invalid `valid_time`, or deadline expiry fails.
Authority: IEEE 1722.1-2021 6.2.2.5 and 6.2.4/6.2.5; Milan 5.6.2/5.6.3.
Automatic restoration follows Milan 5.5.1.4/5.5.2.6.
Controller reconnect follows Milan 5.5.2.4 and #75's project bound.
The manager ratifies `restore_bound_s` from #397/#75 measurements.
Those measure boot-to-entity-enabled and restart latency, respectively.
A restore-bound overrun fails, even during the observation margin.
The margin never extends the ADP or reconnect deadline either.
Bounds above the release ceiling permit diagnostic measurement only.
They emit `release_eligible: false`; tighter bounds can remain eligible.

`power.single-boot` requires exactly one BIOS pass without additional restart.
Use `check_release_boot` with complete UART/reset observations per cycle.
A repeated BIOS pass fails even if streaming subsequently recovers.
Continue uninterrupted UART/reset capture through the post-cycle counter walk.
Keep it until the next cycle or final campaign completion.
A restart after the minimum observation window still fails.
This deliberately rejects #366's documented first-boot behavior for release.
The per-flash UART smoke check only grades the resulting console.
Its narrower acceptance cannot satisfy this release assertion.
Walk every input/output counter, including CRF, after each cycle.
Finish verification before beginning the next cycle.

The bench executor supplies power-strip, reset and commit-window instrumentation.
Missing instrumentation leaves an explicit unmet obligation.
Unsupported repeat operations must be refused, never silently skipped.
The generic campaign exit status alone cannot qualify a release.
Every required release assertion needs measured `PASS` evidence.
`SKIP`, `INFO`, `KNOWN-PENDING`, and `INSTRUMENT-SUSPECT` do not qualify.
Neither do `NEEDS-HUMAN` entries or missing records.

**Negative controls (acceptance 4).** Each is a plan entry with its failing assertion:

| Entry | Known defect | Must fail |
|---|---|---|
| `power.control.first-boot-restart` | The first cold boot after a flash-pair (#366) | `power.single-boot` |
| `power.control.persistence-disabled` | A build with persistence disabled | `power.state-restored` |
| `audio.control.planted-drop` | An unplanted 5-sample drop on a synthetic capture | `audio.zero-dut-glitches` |

Each entry carries its oracle and a desk fixture with the defect's signature.
`run_release_control` runs that fixture through the oracle.
The self-test and the plan feature require a `FAIL` from each.
They also require a `PASS` once the defect is removed.
The audio control is graded offline and needs no bench.
Its drop must be classified exactly: class, size, sample and every channel.
The two power controls still need a bench run on the known-defect image.
A control passes only when its assertion fails on that image.
`PASS`, `SKIP` or `NOT RUN` there means the gate cannot see the defect.
Retain the #366 control's flash-to-first-cold-boot provenance and UART capture.

Retain [Section 6b](#6b-bench-evidence-retention) artifacts plus these campaign-specific records:

- exact bitstream, firmware, and AEM hashes;
- serialized plan, topology, persistence inventory, and verdict JSONL;
- timestamped snapshots, controller exchanges, and power-cut phase evidence;
- the reset command log, with the outlet state, for every soft reset;
- every soft reset's REBOOT exchange and link drop in the wire capture, and its gPTP readings before and after;
- the soak's counter reads, with the reads at each planted window's edges, and its planted-event log;
- each commit cut's pending snapshot, commit window and cut instant;
- complete UART transcripts, wire captures, and the temperature log;
- every audio capture, with its byte order, start times and the capture tool's anchors;
- the planted-arm log, the capture-loss log and the audio event records.

A 24-hour audio capture is large.
Keep it with the run on the host that recorded it.
Link its SHA-256 and size from the findings page instead of copying it.

Link dated evidence from `docs/findings/` on the exact candidate.
File a finding for every failed assertion.
Acceptance items 3 and 4 remain later bench work, #396 part B.
Desk mutation controls prove plan coverage, not physical failure detection.
Neither this plan nor its self-test closes #70 or #117.

## 7. Known gaps (kept honest)

* **AECP is partially implemented and graded.** The processor's AECP uCPU
  serves the command inventory in `tests/steps/aecp_engine_steps.py`, including
  `READ_DESCRIPTOR` and `GET_COUNTERS`. Unsupported commands receive the
  conformant fallback response. The processor `pp_top` suite, the root
  `milan_dp` integration suite and the BDD conformance suite grade the served
  paths and the response contract.
  Descriptor enumeration is reachable once the builder-generated image is
  loaded into DRAM. The tracked board flow packages the paired artifacts and
  the bare-metal firmware verifies and copies the image before enabling the
  entity. A custom integration that omits
  that step gets `BAD_ARGUMENTS`: the microprogram checks
  `configuration_index` against `configurations_count` before it locates, and an
  invalid image reports a count of zero, so no index passes and the locate is
  never reached. `NO_SUCH_DESCRIPTOR` — the locate-miss status — is therefore
  only reachable against a loaded image, which makes the pair a useful
  discriminator when a controller probe comes back empty. The root now feeds
  the rate-limited Milan Table 5.22 counter-change producer and the other
  observable triggers; remaining gaps include the public IDENTIFY indication,
  saved-state persistence of the names and channel maps and commands outside
  the served inventory.
  Milan Delta 7 `ACQUIRE_ENTITY` is graded for `NOT_SUPPORTED`, a zero owner,
  correct addressing, and the command-specific length. Three consequences
  remain easy to mistake for test failures:
  * **The CRF media clock engages only when a controller SELECTS it.**
    `SET_CLOCK_SOURCE` is accepted, stored, and — since #74 — consumed:
    `milan_datapath`'s `media_clk_resolve` block compares the stored index
    against the shape's generated `AEM_CRF_CLKSRC_C` and gates
    `KL_mmcm_drp_servo` and the grid-alignment loop on the verdict. At the
    power-on INTERNAL selection they are honestly idle, so `A_MCSRV_STAT`
    (`0x8F8`) reading IDLE with trim 0 on a fresh build is correct behaviour,
    not a fault; it moves once the CRF source is selected.
  * **Presentation-time offset is pinned at the Milan 2 ms DEFAULT** for every
    Stream Output (`SET_MAX_TRANSIT_TIME` is gone). That is a default, not a
    zero — 0 ns would be a presentation time in the past and every listener
    would drop every frame as late.
  * **Milan Table 5.4 per-STREAM_OUTPUT counters are implemented for solicited
    reads.** `KL_talker_diag_ctx` is instantiated for every declared AAF output
    and the CRF output, and `GET_COUNTERS` returns the compact Milan five-counter
    layout. Each dirty source feeds the root's descriptor arbiter, and the
    integrated `[NOTIFY]` tests grade its rate-limited Table 5.22 push.
* **The datapath-level suites run in CI.** `pp_shadow` and `milan_dp`
  elaborate `milan_datapath` with the protocol processor.
  [`.github/workflows/rtl.yml`](../../.github/workflows/rtl.yml) initializes the
  public HTTPS `third_party/verilog-axis`, `protocol-processor` and
  `gptp-processor` submodules before the full Verilator sweep.
* **The BDD conformance suite runs on every verification round** (USER standing
  order, 2026-07-26). `cd tests && behave -f plain` — the run's own tally is
  authoritative, so read it there rather than here; on 2026-08-13 it stood at 12
  features. It is offline by default (the Python models in [`tests/steps`](../../tests/steps) mirror the
  RTL, so it needs no DUT binary and no simulator, and finishes in ~1 s). It is
  the spec-facing counterpart to the Verilator suites: those prove the RTL does
  what it does, this proves it does what the standard says. Wired in as the
  `bdd-conformance` job so it is a gate, not something to remember.
  The suite shrank on 2026-08-13 with the deleted control plane, then grew back
  around the processor command inventory. `aecp_read_descriptor.feature`,
  `aecp_response_contract.feature` and `counters_contract_milan.feature` cover
  the current standards-facing contract. `ls tests/features/` before citing a
  feature file because older filenames remain only in historical records.
* **CI now runs the RTL gates too** (2026-07-26).
  [`.github/workflows/docs.yml`](../../.github/workflows/docs.yml) runs the docs
  gate (twice — the second time with `.git` deleted, so the tarball/zip path
  stays honest), the traceability no-drift gate, the end-station builder
  gates and the CI event and SHA contract gate
  ([`scripts/ci_events.py`](../../scripts/ci_events.py) `--check` and
  `--selftest`, which hold the four workflow files to the trigger, cron,
  public-name and one-SHA contract that
  [`CI_WORKFLOWS.md`](CI_WORKFLOWS.md) states); [`.github/workflows/rtl.yml`](../../.github/workflows/rtl.yml) runs the
  whole Verilator sweep via [`scripts/run_all_suites.sh`](../../scripts/run_all_suites.sh), the ratcheted RTL lint
  (Section 4b) and the Yosys portability sweep. The RTL jobs initialize both
  `verilog-axis` and `protocol-processor`. The docs workflow also initializes
  `protocol-processor` before running the builder gate. Local commands:
  [Section 2 of `../../QUICKSTART.md`](../../QUICKSTART.md#2-track-1--simulate-no-fpga-no-vendor-tools).
* **The SoC is elaborated, and by whom is the open question** (2026-08-21,
  issues #154, #156 and #185). Every argv-to-RTL-parameter chain in this
  repository used to be proven by source-text greps against
  `sw/litex/milan_soc.py`, and three separate blockers in three lanes on one
  day were that one gap: a flag parsed, threaded part of the way, and never
  reaching the parameter it names. In one of them a reviewer severed the
  chain at two independent hops and got `ALL GATES PASS` both times.

  Two gates in [`sw/builder/test_builder.py`](../../sw/builder/test_builder.py)
  close that class. Gate 23f patches `Instance` in the executed module's
  namespace and reads the live `p_*` keyword arguments, so what is graded is
  what elaboration would hand Vivado; eleven negative controls sever the
  chain hop by hop and require it to go red. Gate 23g asserts every
  `build.sh` recipe and every `sweep.sh` leg reaches that same `Instance`
  with the flow tail its own launcher appends, `--build` included, which is
  the flag every shape gate in the tree excludes.

  Both need a LiteX interpreter, and **CI now installs one**.
  [`.github/workflows/elaborate.yml`](../../.github/workflows/elaborate.yml)
  runs on pushes to `dev`/`main`, on pull requests, and on manual dispatch.
  It installs the revisions pinned in
  [`sw/litex/litex_pins.txt`](../../sw/litex/litex_pins.txt), places the
  VexiiRiscv checkout at the revision LiteX itself names, runs
  [`sw/litex/patches/apply.sh`](../../sw/litex/patches/apply.sh), and then
  runs `sw/builder/test_builder.py --require-elaboration`.

  The patch series is the reason that install is three steps and not one.
  Upstream LiteX has no `baremetal` VexiiRiscv variant, which is the shipping
  AX profile, and the revision it pins rejects the `--scala-args` four of the
  five configs pass. [`sw/litex/patches`](../../sw/litex/patches) has always
  carried the series that closes both, but until 2026-08-21 nothing in CI ran
  `apply.sh` and no gate compared its result, so it had silently stopped
  applying. Gate 23h now reconstructs it. #185 carries that measurement.

  A documentation-only pull request pays for none of it: every heavy step is
  gated on `scripts/ci_scope.py`, the classifier PR #176 added, and that
  classifier fails safe - an empty diff comes back RTL-relevant, and on a
  pull request an unresolvable revision or merge base fails the scope step.
  Were the script ever absent the workflow would say so in
  its log and elaborate unconditionally rather than guess. The workflow's
  scheduling policy, what makes its check red and what only skips, is the
  `Elaboration` section of [`CI_WORKFLOWS.md`](CI_WORKFLOWS.md).

  What the workflow does **not** prove is stated in its own output:

  | property | why |
  |---|---|
  | the verdict **names every arm that did not run** | `ALL GATES PASS EXCEPT n NOT RUN`, with the reason, is the honest line when a gate declines. A gate that prints its own SKIP and lets the verdict print a green is how the absence of a proof comes to read as the presence of one |
  | `--require-elaboration` **fails** rather than skips | so a broken install cannot quietly return the job to the state it was written to end. Two things fail it: no interpreter, and an interpreter whose VexiiRiscv rejects the `--l2-*` arguments the series adds. A recipe may be recorded as unrunnable only for one exact diagnostic; any other failure is red, and a recorded row becomes red as stale when the recipe starts working. The classifier self-test preserves both teeth after #184 removed the last live row |
  | LiteX is **pinned** in [`sw/litex/litex_pins.txt`](../../sw/litex/litex_pins.txt) | an install from master turns an upstream commit into a red on a pull request that changed nothing, and `migen` on PyPI is stale code sharing a version number with the git tree, which fails at `csr.py:64` on any interpreter newer than 3.10 |
* **The Verilator version matters, and distro packages are not enough.**
  Measured 2026-07-26 by running the suites under each version in a container:

  | Verilator | ships with | result |
  |---|---|---|
  | 5.020 | Ubuntu 24.04 | **cannot build** `milan_dp`/`tsn_fuzz` and the (since-deleted) `aecp` — `BLKLOOPINIT: Delayed assignment to array inside for loops`, on legal SystemVerilog that Yosys synthesises fine |
  | 5.032 | Debian trixie, Ubuntu 25.04 | builds, but **6 of 490 `aecp` checks** read back `0` (AS_PATH / AVB_INFO CDL, `UNSUPPORTED_FORMAT`, `FRAMES_RX`) — a testbench/C++ ABI sensitivity, not a known RTL fault. **Moot since 2026-08-13**: the suite it was measured on is deleted, so this row can no longer be reproduced. Kept because the sensitivity is a property of the tool, and the next suite it bites will look exactly like this |
  | 5.050 | Arch, and the CI pin | the reference. The 55/55-green figure this row used to quote was the 2026-07-26 sweep of a tree that no longer exists (Section 1.1) -- rerun the sweep |

  CI therefore **builds Verilator from source at a pinned tag** (`VERILATOR_VERSION`
  in the workflow) and caches it, rather than trusting `apt`. The RTL was
  deliberately NOT contorted to satisfy 5.020: the construct it rejects is legal
  and synthesises, so the cost belongs on the toolchain pin, not the design.
  If you are on a distro Verilator and a datapath harness will not build, this
  is why.
* The legacy xsim TBs test pre-rework interfaces in places; trust the
  Verilator suites where they disagree.
* Check-counts quoted in READMEs are informational; the harnesses print
  their own counts at run time.

## Policy

Every DUT change ships with its harness update **in the same commit** - the
CSR harness is the executable form of
[../reference/REGISTER_MAP.md](../reference/REGISTER_MAP.md), and a new RTL
module is not "done" until it appears in layer 1 (and layer 4 unless it is
vendor-gated).
