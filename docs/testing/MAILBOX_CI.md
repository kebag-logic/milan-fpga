# Mailbox CI ownership

**Level -- Developer · Mailbox verification · CI ownership**

## Contents

- **[How it works](#how-it-works)** -- which job runs the bench, which one only compiles, and when each starts
- **[How to modify](#how-to-modify)** -- where a new compile, target, case or planted defect is registered
- **[Impact and check](#impact-and-check)** -- what the self-tests plant, and what a revert brings back

## How it works

The default Make target runs the whole mailbox bench once, through `ci_run.py`.
The RTL workers run the same bench once between them, in three legs, since in
one piece it came near its time limit (#1431). The `CASES` table of
`ci_run.py` divides the bench's targets into nine cases, and leg N of three
takes every third case from the Nth on:

| Leg | Its part of `run-decode` | Its other cases |
|---|---|---|
| `mbx__0` | `decode-0` | `buses` (`run-wb`, `run-axil` and the quick planted defects), `cosim` |
| `mbx__1` | `decode-1` | `entries`, `wrapper` |
| `mbx__2` | `decode-2` | `if2`, `mover` |

`run-decode` is the longest target, so each leg has one third of its builds
(`DECODE_PART=INDEX/3`). Each leg writes a receipt, and the job `union-mbx`
requires all nine cases exactly once ([CI policy](CI_WORKFLOWS.md)).

`ci_cases.json` names, for each case, the checks and planted defects whose
execution records the case must show. A missing or repeated record fails the
case, and so does a record of another case. The serial run requires the
records of all nine together. Case records are emitted after the case adds
checks; simulation exit status still decides whether those checks passed.

The firmware boundary job uses `firmware-build`. It compiles the co-simulation
and two-interface firmware-model binaries without executing them.
`ci_ownership.py` compares the full and build-only firmware compiler commands,
including flags and defines. An omitted firmware compile or a simulation command in the
build-only plan fails. This job consumes compiler records, not bench results.

Both jobs start for a change of firmware, of the stack or of RTL. A draft pull
request starts the boundary job only: its mailbox checks run when it is marked
ready.

Decode builds share only the simulator runtime objects made by the first
build of that invocation. Each model and bench is compiled separately.

## How to modify

Change the recipes in `tb/verilator/mbx/Makefile`. Include every new firmware
compile in `firmware-build`, and register new default targets in
`ci_ownership.py` with their fixture sources and to one case of `CASES` in
`ci_run.py`. Add a new check or plant to its case in `ci_cases.json` after
checking its execution record. Do not remove an entry to hide missing coverage.
When the cases change, measure the legs and put the times into
`scripts/suite_durations.py`.
Run `ci_run.py --selftest` and the complete default Make target.

## Impact and check

The ownership self-test plants missing targets, missing compiles, changed
defines, an incorrect default goal and execution in the build-only target.
The record self-test removes and repeats each required name. The case self-test
removes and repeats each case and shows each one a record of another case.
No RTL, firmware source or job limit changes. Reverting restores the duplicate
bench execution. The [CI policy](CI_WORKFLOWS.md) lists the job owners.
