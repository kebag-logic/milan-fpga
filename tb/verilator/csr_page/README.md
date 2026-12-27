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
| `make reset` | Resets the block, reads all 1024 words and compares the reset values, in both control placements |
| `make tables` | Brings the block into the states that the page's read tables name, and compares each read |
| `make plants` | Runs both sweeps on copies with a planted defect, and judges the page by clean copies |

The reset sweep judges each digit of a heading and each bit of a field table:

- **A fixed value** must be what the block returns, with two different sets of random start values in its flops.
  No input may set it while the read is served.
- **A value printed X** must change, with an input or with more resets. An X that nothing changes is an error, so
  an X cannot hide a value.
- **An address without a register** must read 0.

Every input is driven for one clock edge, at each of the first five edges of a read. Ten words hold a flop that an
input loads at the first edge, before the read samples it. `LOADED_AT_ONCE` names them with that input, and this one
edge is not judged for them.

The table sweep drives words in which no digit repeats. So two parts of a word that change places show.

## What it does not prove

No sweep checks a write, its side effects, a name or an access type. They rest on `scripts/register_rtl.py`, which
reads the RTL's text, and on its own controls. The descriptions are written by hand.

## The planted defects

`plants.py --list` names them. Most are legal SystemVerilog that a reader of the text gets wrong: a second
assignment in one block, a variable with a register's name, a reset loop in two parts.

For those the page is rendered again from the defective copy. The page then repeats the reader's mistake, and the
sweep must contradict it on the named register. A copy that the reader refuses is a failure, unless the control
expects it. The clean copies are judged by the committed page.

Other controls change a value of the page and leave the RTL alone. One turns a fixed digit into an X.

## How to modify

- **A new register** needs nothing here. If an input loads a flop of it at the first edge of a read, the sweep
  reports a fixed value that an input sets. Add its name and that input to `LOADED_AT_ONCE` in `reset_sweep.py`.
- **A new defect** is a function in `plants.py` and one line in `RTL_CONTROLS`, with the register that the sweep
  must name.
- **A new read table** may need a new reading of its words, in `CLAUSE` of `scripts/register_read_sweep.py`.

## What a change affects

A change of the CSR block, of one of its child modules or of the page runs this bench. A port of a child module
with another width than its net does not build.
