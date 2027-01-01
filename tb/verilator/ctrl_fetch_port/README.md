<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# Fetch port simulation (#1409)

The split CPU's instruction cache reads the program memory through a read port of its own.
This simulation shows that every word it gets is the right one, at the right cycle.
The design is in [SPLIT_CONTROL_MEMORY.md](../../../docs/design/SPLIT_CONTROL_MEMORY.md#the-caches-own-read-port-on-rom).

## Contents

- **[Run](#run)** -- The prerequisites and the commands.
- **[The two benches](#the-two-benches)** -- What is simulated, and which parts are the product's own.
- **[What is checked](#what-is-checked)** -- Each check, its expected value and its planted defects.
- **[The self-test's other controls](#the-self-tests-other-controls)** -- Refused settings and refused records.
- **[Limits](#limits)** -- What this simulation does not show.

## Run

You need the patched LiteX stack, Verilator, the pinned RV32 SDK and the CPU generator.
The [CPU budget harness](../ctrl_service_budget/README.md#run-and-reproduce) lists them.
Keep the build directory outside the checkout:

```sh
python3 -B tb/verilator/ctrl_fetch_port/run.py --build-dir /tmp/fetch-port
python3 -B tb/verilator/ctrl_fetch_port/run.py --build-dir /tmp/fetch-port --only memory
python3 -B tb/verilator/ctrl_fetch_port/run.py --build-dir /tmp/fetch-port --self-test
```

The first command simulates the product's own design, and every check must pass.
`--self-test` plants each defect of the table below, and each must fail exactly the checks that it names.
Names after `--self-test` select defects.
Exit 0 is a pass, 1 a finding, and 2 means that nothing was judged.

The directory has no Makefile, because its run needs the CPU generator.
The `elaborate` workflow runs it as [`test_ctrl_fetch_port.py`](../../../sw/litex/test_ctrl_fetch_port.py).
The night list runs the self-test.

## The two benches

[`fetch_soc.py`](fetch_soc.py) writes both designs from the product's own code.

| Design | What it is | Bench |
|---|---|---|
| `memory` | `milan_soc.CtrlMemory` alone, with an image of three banks: 64, 8 and 4 KiB | [`memory_bench.sv`](memory_bench.sv) drives the bus and the fetch port |
| `cpu` | The split CPU with the memory that `milan_soc.add_ctrl_memory` builds, in three banks: 16, 8 and 4 KiB | [`cpu_bench.sv`](cpu_bench.sv) runs the program [`probe.S`](probe.S) and watches the cache's bus |

The words that a check expects never come from the circuit.
The memory bench computes its image from a formula.
The CPU bench reads the program as the toolchain's `objcopy` writes it.

The program first runs straight-line code without any data access, so the bench can reset the CPU at each cycle of a line.
It then walks over the rest of `rom` line by line, and loads words of `rom` from the other end as it goes.
It jumps past the last bank twice, and runs a function from `sram`.
Last it jumps four times from `rom` to `sram` and back, each time while the last words of a line still come.

## What is checked

Cycle 0 is the cycle in which the cache asks for a line.

| Check | Requires | Planted defects that fail it |
|---|---|---|
| M1 | Each address gives its own word two cycles later, without error: every word in order across both bank borders, then 20,000 jumps between banks | `bank-chosen-one-cycle-early`, `fetch-port-at-the-bus-address` |
| M2 | Every address past the last bank gives `error` two cycles later, to the top of the window | `error-tied-to-0` |
| M3 | The bus reads one word while the fetch port reads another, and both are right | `bus-at-the-fetch-port-address` |
| C1 | Each of the 421 lines of the walk arrives once, in order, its first word at cycle 3 and its last at cycle 18 | `bank-chosen-one-cycle-early-at-the-processor` |
| C2 | A jump past the last bank takes an instruction access fault whose `mtval` and `mepc` are that address, at the first word past the bank and at the last word of `rom` | `error-tied-to-0-at-the-processor` |
| C3 | A CPU reset at each of the cycles 1 to 18 of a line that comes through the port: no word comes after it, and the program starts right | `count-not-reset` |
| C4 | A line of `sram` comes over the bus with the words stored there, though `rom` holds another function at the same offset | `address-compare-one-bit-short` |
| C5 | The data cache reads `rom` over the bus during at least half of the walk's lines; every word it gets is right, and so is the sum the program stores | `bus-at-the-fetch-port-address-at-the-processor` |
| C6 | Four lines of `sram`, each asked for 3 cycles after the last word of a line of `rom`, and four of `rom` as soon after a line of `sram`. No two lines of the run come closer. Every word is the one stored at its address, and the lines come in the program's order | `rom-answers-the-sram-line-straight-after-it`, `the-bus-answers-the-rom-line-straight-after-it` |

At the CPU a wrong word is also executed, so some defects fail a second check.
`DEFECTS` in [`run.py`](run.py) gives the exact set for each.

Each bench also counts what it checked, and a count that is short fails the check.
For C3 it notes the cycle in which each reset really came, and all 18 must be there.

## The self-test's other controls

- The CPU generator must refuse the port beside two refills at a time, a 64-bit memory word, or a CPU clock of its own.
  It must say why, and write no netlist.
- `run.py` must refuse a record that is empty, has no end, or has a check missing or twice.

## Limits

- The generator also refuses back-pressure and another line size.
  No option of the generator selects either, so no run here makes those two cases.
- C3 resets the CPU in lines that come through the port only.
  A reset of the CPU alone during a line of `sram`, which comes over the bus, can stop the CPU for good: 32 of the cycles 1 to 160 do, all between 17 and 78.
  This is an old fault ([#1415](https://github.com/kebag-logic/milan-fpga/issues/1415)): without the port the same cycles do it.
  A reset during a line of `rom` did not stop it, over the bus or through the port.
- The CPU's reset generator holds each reset for 64 cycles, longer than a line through the port, but not longer than one over the bus.
  The pulse that the bench gives is one cycle long.
- No firmware of the product runs here.
  The [CPU budget harness](../ctrl_service_budget/README.md) measures it.
- A fetch past the last bank that goes over the bus gets no error and waits for the bus's timeout ([#1336](https://github.com/kebag-logic/milan-fpga/issues/1336)).
  With the port no fetch of `rom` goes there, so no run here makes that case.
- The netlist without the option is not compared here with the one of the generator before the patch.
