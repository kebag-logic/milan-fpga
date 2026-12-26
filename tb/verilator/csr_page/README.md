<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# csr_page -- the register page against the compiled CSR block

**Level: Developer.** This bench proves the values on the [register page](../../../docs/reference/REGISTER_MAP.md).

`make` runs it all. Exit 0 means that the page is right and that every planted defect was caught.

## Contents

- **[How it works](#how-it-works)** -- Two sweeps read the block and compare the page.
- **[What it does not prove](#what-it-does-not-prove)** -- What still rests on the reader of the RTL.
- **[The planted defects](#the-planted-defects)** -- What must turn the bench red.
- **[How to modify](#how-to-modify)** -- A new register, a new defect.
- **[What a change affects](#what-a-change-affects)** -- When this bench goes red.

## How it works

A script writes the register page from the text of the RTL. A text can be misread, so this bench compiles the
block and reads it as software does, over AXI.

| Command | What it does |
|---|---|
| `make reset` | Resets the block, reads all 1024 words and compares the reset digits, in both control placements |
| `make tables` | Brings the block into the states that the page's read tables name, and compares each read |
| `make plants` | Runs the reset sweep on clean copies and on copies with a planted defect |

The reset sweep judges each digit of the page:

- **A fixed digit** must be what the block returns, with two different sets of random start values in its flops.
  No input may set it at the moment of the read.
- **A digit printed X** must change, with an input or with more resets. An X that nothing changes is an error, so
  an X cannot hide a value.
- **An address without a register** must read 0.

An input is driven for one clock edge only, the one at which the read samples it. So a register that an event
sets on that edge does not show yet, and only a bit that an input feeds directly does.

## What it does not prove

Names, access types, side effects of a write and the descriptions are not read by any sweep. They rest on
`scripts/register_rtl.py`, which reads the RTL's text, and on its own controls.

## The planted defects

`plants.py --list` names them. Most are legal SystemVerilog that a reader of the text gets wrong: a second
assignment in one block, a variable with a register's name, a reset loop in two parts.

For those the page is written again from the defective copy. The page then repeats the reader's mistake, and the
sweep must contradict it on the named register.

Other controls change a digit of the page and leave the RTL alone. One turns a fixed digit into an X.

## How to modify

- **A new register** needs nothing here. If its read samples an input later than the others do, the sweep reports
  that its X never changes. Add its name and clock edge to `SAMPLED_AT` in `reset_sweep.py`.
- **A new defect** is a function in `plants.py` and one line in `RTL_CONTROLS`, with the register that the sweep
  must name.
- **A new read table** may need a new reading of its words, in `CLAUSE` of `scripts/register_read_sweep.py`.

## What a change affects

A change of the CSR block, of one of its child modules or of the page runs this bench. A port of a child module
with another width than its net does not build.
