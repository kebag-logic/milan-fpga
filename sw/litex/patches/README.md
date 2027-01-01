# LiteX ecosystem patches

`apply.sh` applies the small product-required deltas to the active LiteX
environment. It discovers each source tree through the selected Python
interpreter and is safe to run again after dependency updates.

The series contains:

- `0002-liteeth-gmii-tx-clk-invert.patch`: expose the AX7101 GMII transmit
  clock phase control used by `milan_soc.py --gtx-tx-invert`.
- `0007-liteeth-gmii-rx-capture.patch`: capture RX pads without reset.
  Sample reset alongside data and valid, then mask their outputs.
  This preserves synchronous reset behavior and the existing latency.
  Reset logic cannot precede the input flops through control-set remapping.
  RX-error remains unused; MII has no required RX IOB capture.
- `0008-liteeth-crc-checker-one-word-frame.patch`: end a received frame that is
  only one word long. The CRC checker did not see its end, so that word stayed
  in front of the next frame. A good frame behind a fragment of one octet was
  damaged (#1297). The fragment itself now counts as one CRC error.
- `0004-vexiiriscv-baremetal-variant.patch`: add the cacheless, machine-mode
  RV32I Vexii variant and publish an MMU constant only when one exists.
- `0005-vexiiriscv-cacheless-litex.patch`: connect the cacheless instruction and
  data buses plus the dedicated protocol-memory port to the LiteX bus fabric.
- `0009-vexiiriscv-fetch-rom-port.patch`: give the instruction cache its own
  read port on a memory (#1409), with the generator option
  `--fetch-rom-port=<origin>,<size>`. Lines inside that range are read through
  the port, one word per cycle; all other lines stay on the bus. The memory
  cannot wait, so the generator refuses a cache with back-pressure, with more
  than one refill at a time, or with another line or word size. It also refuses
  a CPU with a clock of its own, and more than one CPU. Without the option the
  netlist does not change. `milan_soc.connect_fetch_rom_port` passes the option
  for the split CPU, and the
  [fetch port simulation](../../../tb/verilator/ctrl_fetch_port/README.md)
  tests it. It applies after `0005`, which changes the same `Soc.scala`.
- `0006-bios-dispatch-hook.patch`: call a weak product hook after every
  console line, before parsing built-in, unknown or empty input.
  Bare-metal firmware overrides it for heartbeat and PHY service.
  Its required link marker rejects firmware builds missing this patch.
  Long built-in bodies still need their own internal service opportunities.

Usage:

```sh
./apply.sh
./apply.sh --reverse
PYTHON=/path/to/venv/bin/python3 ./apply.sh
```

If an upstream revision changes a patched hunk, `apply.sh` stops at that patch.
Refresh the diff against the newly pinned source tree, then rerun the builder's
toolchain-patch gate before committing it.

At any re-pin of LiteX or of the VexiiRiscv generator, also run the split
CPU's region-decode checks (#791), from the repository root, with the
prerequisites in the [region-decode simulation](../../../tb/verilator/ctrl_region_decode/README.md#run).
The split SoC's exact fetch and load decode depends on LiteX's VexiiRiscv
naming its netlist through its own naming step and generating it from the
region list that step leaves, which
[`test_ctrl_memory.py`](../test_ctrl_memory.py) grades on a stand-in CPU and
on the split export. The region-decode simulation
(`tb/verilator/ctrl_region_decode`) runs the generated CPU at each region's
edges and reads its decode at every address. The `elaborate` workflow runs it
through `test_ctrl_region_decode.py`, without its planted decodes, which
`--self-test` adds:

```sh
python3 sw/litex/test_ctrl_memory.py
python3 -B tb/verilator/ctrl_region_decode/run.py --build-dir /tmp/region-decode-self --self-test
```

If the series text changes without an upstream change - `0005` had a
comment-only rewrite on 2026-08-30 - a tree patched with the previous text can
neither reverse the new patch nor take it again, and gate 23h reports that tree
as not upstream plus this series. Migrate such a tree by reversing the previous
text first, then applying the current series (run from this directory):

```sh
old=$(git log -1 --format=%H --diff-filter=M -- 0005-vexiiriscv-cacheless-litex.patch)~1
tree=$(python3 -c 'import pythondata_cpu_vexiiriscv as m, os; print(os.path.dirname(os.path.dirname(m.__file__)))')
git show "$old:sw/litex/patches/0005-vexiiriscv-cacheless-litex.patch" | git -C "$tree" apply --reverse
./apply.sh
```

A fresh environment (`scripts/ci_litex_env.py`, the one CI builds) needs no
migration.
