# Mailbox CI ownership

**Level -- Developer · Mailbox verification · CI ownership**

## Contents

- **[How it works](#how-it-works)** -- which job runs the bench, which one only compiles, and when each starts
- **[How to modify](#how-to-modify)** -- where a new compile, target, case or planted defect is registered
- **[Impact and check](#impact-and-check)** -- what the self-tests plant, and what a revert brings back

## How it works

The RTL worker runs the whole mailbox bench once. Its default Make target
uses `ci_run.py` to require the named cases and planted defects in
`ci_cases.json`. A missing or repeated execution record fails the run.
Case records are emitted after the case adds checks; simulation exit status
still decides whether those checks passed.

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
`ci_ownership.py` with their fixture sources. Add a new case or plant to
`ci_cases.json` after checking its execution record. Do not remove an entry to
hide missing coverage.
Run `ci_run.py --selftest` and the complete default Make target.

## Impact and check

The ownership self-test plants missing targets, missing compiles, changed
defines, an incorrect default goal and execution in the build-only target.
The record self-test removes and repeats each required name.
No RTL, firmware source or job limit changes. Reverting restores the duplicate
bench execution. The [CI policy](CI_WORKFLOWS.md) lists the job owners.
