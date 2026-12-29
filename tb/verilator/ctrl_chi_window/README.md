<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# Window simulation (#1097)

This simulation runs the split CPU against the control host interface window, built by the product's own glue, and probes every part of the window from the CPU.
It is the soft-core SoC's test of [#1097](https://github.com/kebag-logic/milan-fpga/issues/1097)'s attach.
Each probe is one load or store by the CPU, through its own region decode and the SoC's interconnect, into the window's one slave.
The window is specified by the [control host interface contract](../../../docs/reference/CHI_CONTRACT.md).

## Contents

- **[Run](#run)** -- The prerequisites, the command, the regrade and the self-test.
- **[The SoC and the probe](#the-soc-and-the-probe)** -- What is the product's, what is the testbench's, and what the probe does.
- **[What is graded](#what-is-graded)** -- Each named check, and the planted defects with the checks each must fail.
- **[Limits](#limits)** -- What this simulation does not show.

## Run

Use the [CPU budget harness's prerequisites](../ctrl_service_budget/README.md#run-and-reproduce): the product LiteX tree, the pinned RV32 SDK, Verilator, and the offline CPU generator (`COURSIER_MODE=offline`, `SBT_OPTS=-Dsbt.offline=true`).
LiteX's simulation export also needs the tapcfg data, which [`platform_image_pins.txt`](../../../sw/litex/platform_image_pins.txt) pins.
Keep the build directory outside the checkout:

```sh
python3 -B tb/verilator/ctrl_chi_window/run.py --build-dir /tmp/chi-window
python3 -B tb/verilator/ctrl_chi_window/run.py --build-dir /tmp/chi-window --regrade
python3 -B tb/verilator/ctrl_chi_window/run.py --build-dir /tmp/chi-window-half --mutant window-half
python3 -B tb/verilator/ctrl_chi_window/run.py --build-dir /tmp/chi-window-self --self-test
```

The run links the probe image, exports the test SoC, builds its native model, runs it, and saves its exit status beside its log (`sim.status`).
`--regrade` grades the log and the status a run left in the build directory.
`--mutant` builds one planted defect of the glue instead of the product's.
`--self-test` builds the product's glue and every planted defect, each in its own directory under `--build-dir`.
The product's glue must pass every check, and each planted defect must fail exactly the checks named for it, in a run that reached its end word.
Exit 0 is a pass, 1 a finding and 2 a refusal.
The directory has no Makefile, for the CPU budget harness's reason: the serial sweep discovers every Makefile, and registering a suite is a CI change.
The `elaborate` workflow runs it without `--self-test`, as [`test_ctrl_chi_window.py`](../../../sw/litex/test_ctrl_chi_window.py) in the LiteX aggregate (#1230).

## The SoC and the probe

[`chi_soc.py`](chi_soc.py) builds its SoC from the [CPU budget harness's](../ctrl_service_budget/split_soc.py) parts, imported read only.
The CPU is MilanSoC's own VexiiRiscv path, with the split placement's caches, on the bus clock, and the shipping region decode.
Its firmware memory is `milan_soc.add_ctrl_memory`, built from the probe image.

The window is the product's glue, built by [`chi_glue.add_mailbox`](../ctrl_service_budget/chi_glue.py) as `milan_soc.add_ctrl_mailbox` builds it:

- `KL_chi_top` behind `milan_soc.CtrlMailbox`, in the soft core's form (`ctrl_chi_form`);
- the CSR block's master on `milan_soc.CtrlChiCsr`;
- the record mover's operands in `CtrlMailboxDma`'s bank;
- `milan_soc.map_ctrl_chi`'s one slave over the whole window, with `milan_csr` and `ctrl_mbx` as names only.

The CPU is handed that slave's region, so the window decodes every address inside it.

The rest is the testbench's, on pads:

- the window's slave bus, observed as the interconnect drives it and `KL_chi_top` answers it;
- the CSR block's far side: `CtrlChiCsr`'s AXI4-Lite bus through LiteX's `AXILite2Wishbone`.
  The testbench answers it: offset 0 reads the CSR block's ID, any other offset a pattern of the offset, and a write to offset `0xFFF0` drives the CSR block's interrupt with its bit 0;
- the CSR block's interrupt, and the window's interrupt as the `ctrl_mbx` event source takes it;
- a write-only report slave outside the window;
- the mailbox's datapath side, held idle;
- `KL_mbx`'s host port inside `KL_chi_top`, observed only ([`observe.vlt`](observe.vlt)), so the record mover's accesses to the rings are seen.

[`probe.S`](probe.S) runs the table `run.py` writes (`probe_data.S`), one probe at a time, in machine mode.
Before each probe it stores the probe's index to the report slave, which divides the log into one segment per probe.
A load stores the word it read there too.
A trap of any cause stores `mcause` and `mtval`, then resumes past the trapping instruction, so every probe runs.
The table's end stores the end word.

## What is graded

`run.py` grades the log by name.
A probe inside the window must reach the window exactly once, be answered with `ack` and never `err`, and take no trap.
A probe outside the window must not reach it.
The checks are:

- **ID, HOST, FEATURES, SHAPE**: the CHI block's identity registers read the contract's ID and the soft core's form.
  The form is Wishbone, VexiiRiscv, the bus clock in MHz, no MOVER block, no PHY pins, no reload ([#1103](https://github.com/kebag-logic/milan-fpga/issues/1103), [#1104](https://github.com/kebag-logic/milan-fpga/issues/1104)), the mailbox's interfaces, and no streams without a datapath;
- **DIRECTORY**: `DIR_COUNT` and every directory entry are the contract's, with the MOVER block's not present;
- **ABSENT** and **HOLES**: the absent MOVER block, the first address past each block, and the window's last word each read 0, and a write to each changes nothing;
- **CSR**: a read of the CSR block reaches the CSR bus at its offset and returns that bus's answer, and a write reaches it at its offset with its data;
- **MBX**: the MBX block answers with the mailbox's ID and `CAPS.N_IF`;
- **IRQ**: `CHI_IRQ_STATUS.CSR` follows the CSR block's interrupt, enabled or not.
  The window's interrupt, the `ctrl_mbx` event, rises only once `CHI_IRQ_ENABLE.CSR` is set and falls when the source does.
  The CPU reads the event's status in the `ctrl_mbx` bank;
- **BUS_ERR**: a byte write to the CHI block is refused and counted in `CHI_BUS_ERR`;
- **MOVER**: the record mover, its operands in `CtrlMailboxDma`'s bank, moves a record from memory to the ADP transmit ring, and `KL_mbx`'s host port must see the record's words written there in order.
  It then moves the ADP receive ring's first words to a buffer the CPU filled first, and the CPU must read back exactly the words the host port returned.
  Each move ends with `STATUS.BUSY` and `STATUS.ERR` clear.
  Neither move can be read back through the window, because the host side cannot read a transmit ring or write a receive ring;
- the probe ran every probe and stored its end word.

The planted defects (`chi_soc.MUTANTS`) are each the shipped code of one `milan_soc.py` name with one edit, patched in for the export's process only.
Each must fail exactly these checks (`run.py`'s `KILLS`):

| Defect | The edit | The checks it fails |
| --- | --- | --- |
| `window-half` | `ctrl_chi_window` maps half the window | every check past the window's first MiB: ID, HOST, FEATURES, SHAPE, DIRECTORY, ABSENT, HOLES, MBX, IRQ, BUS_ERR |
| `csr-awaddr-words` | `CtrlChiCsr` drives the CSR bus's write address in words | CSR, and IRQ, whose source is raised by a CSR write |
| `csr-irq-unwired` | `KL_chi_top`'s CSR interrupt input tied to 0 | IRQ |
| `event-unwired` | `KL_chi_top`'s interrupt output left unread, so the `ctrl_mbx` event stays 0 | IRQ |
| `mover-ports-swapped` | `KL_chi_top`'s mover CFG and MEM operands swapped | MOVER |

The MOVER probes run last, so a defect of the mover reaches no other check.

## Limits

- The datapath is not built: the CSR block's far side is the testbench, so the crossing into the datapath's clock (`_cross_csr_bus`) and `milan_csr` itself are not exercised.
  The [split boot simulation](../ctrl_split_boot/README.md) runs the platform image's CSR traffic through the same glue (`--glue product`).
- The record mover makes one move each way, of one record, with nothing else on the window.
  The [CPU budget harness](../ctrl_service_budget/README.md) runs the image's moves, beside its other window traffic, through the same glue (`--glue product`).
- The MBX block's interrupt source and the PHY source are not raised: the mailbox's interrupt is the mailbox's own test's, and the soft core's window has no PHY pins.
