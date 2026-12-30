#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The window simulation (#1097): the split CPU reads and writes the control host interface window through the
product's glue.

Builds, all outside the checkout under --build-dir:
  1. the probe image: probe.S and the probe table run.py writes (probe_data.S), linked by the script run.py
     writes (probe.ld), with the RV32 compiler (sw/firmware/gtest/fw_rv32.py);
  2. the test SoC (chi_soc.py), with the product's glue or a planted defect of it (--mutant), and its native
     model (sim_main.cpp).
Then it runs the model, saves its exit status beside its log (sim.status), and grades the log by name. Every
probe is one load or store by the CPU, through its own decode and the SoC's interconnect; a window probe must
reach the window once, be answered with ack and never err, and take no trap. The checks (CHECKS):

  - ID, HOST, FEATURES, SHAPE: the CHI block's identity registers read the contract's ID and the soft core's
    form (milan_soc.ctrl_chi_form): Wishbone, VexiiRiscv, the bus clock, no MOVER block, no PHY pins, no
    reload, the mailbox's interfaces, no streams;
  - DIRECTORY: DIR_COUNT and every directory entry are the contract's, the MOVER block's not present;
  - ABSENT and HOLES: the absent MOVER block, and an address past each block and the window's last word,
    read 0, and a write to each is ignored (docs/reference/CHI_CONTRACT.md: an address no block covers);
  - CSR: a read of the CSR block reaches the datapath's CSR bus at its offset and returns its answer, and a
    write reaches it at its offset with its data;
  - MBX: the MBX block answers with the mailbox's ID and its CAPS.N_IF;
  - IRQ: CHI_IRQ_STATUS.CSR follows the CSR block's interrupt, enabled or not; the window's interrupt, the
    ctrl_mbx event, rises only once CHI_IRQ_ENABLE.CSR is set, and falls when the source does; the CPU reads
    the event's status in the ctrl_mbx bank;
  - BUS_ERR: a byte write to the CHI block is refused and counted;
  - MOVER: the record mover, its operands in CtrlMailboxDma's bank, moves a record from memory to the ADP
    transmit ring, which the mailbox's host port must see written word by word, and the ADP receive ring's
    first words to a buffer the CPU filled first, which must then read what the host port returned (the
    host side cannot read a transmit ring or write a receive ring, so neither move can be read back
    through the window);
  - the probe ran every probe and stored its end word.

--mutant builds a planted defect of the glue (chi_soc.MUTANTS). --self-test builds the product's glue and
every mutant, each in its own directory under --build-dir, and requires the glue to pass and each mutant to
fail exactly the checks KILLS names for it, in a run that reached its end word. --regrade grades the log and
status a run left in --build-dir.

Exit 0 = pass, 1 = a finding, 2 = refused.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BUDGET = ROOT / 'tb/verilator/ctrl_service_budget'
sys.path.insert(0, str(ROOT / 'sw/litex'))
sys.path.insert(0, str(ROOT / 'sw/firmware/gtest'))
import ctrl_memory  # noqa: E402

#: make's parallelism for the native model: the CPUs this process may use, at most 16.
JOBS = min(16, len(os.sched_getaffinity(0)))
#: The simulated time the probe may take, in ms; it ends in well under one.
SIM_LIMIT_MS = 5
#: The report slave (chi_soc.REPORT_BASE) and the words the probe stores to its first word at its end.
REPORT, REPORT_BYTES = 0xA0000000, 0x1000
DONE_WORD, HALT_WORD = 0x444F4E45, 0x48414C54
#: The CSR block's far side as the testbench answers it: offset 0 reads CSR_ID (the CSR block's ID register,
#: the contract's CHI_CSR_ID_VALUE), any other offset CSR_PATTERN | offset, and a write to CSR_RAISE drives
#: the block's interrupt with bit 0.
CSR_PATTERN, CSR_RAISE = 0xC5000000, 0xFFF0
#: The CSR registers the probe addresses outside the window, where add_ctrl_mailbox pins their banks in the
#: 64 KiB CSR window at 0xF0000000: the record mover's at n_locs - 3 (ctrl_build.SPLIT_MBX_DMA_BASE) and the
#: ctrl_mbx event's at n_locs - 2. The export's csr.csv must agree (csr_rows).
DMA = {'cfg': 0xF000E800, 'mem': 0xF000E804, 'cmd': 0xF000E808, 'status': 0xF000E80C}
EVENT_STATUS = 0xF000F000
CSR_ROWS = {**{f'ctrl_mbx_dma_{name}': address for name, address in DMA.items()},
            'ctrl_mbx_ev_status': EVENT_STATUS}
#: The probe's buffers in sram (probe_data.S's .bss), each four words: the record the mover moves to the
#: transmit ring, and the buffer it moves the receive ring's words to.
BUFFER_OUT, BUFFER_IN = ctrl_memory.RAM.origin, ctrl_memory.RAM.origin + 0x20
RECORD = (0x11223344, 0x55667788, 0x99AABBCC, 0xDDEEFF00)
#: The most loads a poll makes before it gives up; a move of one record takes well under a hundred cycles.
POLL_LIMIT = 1000
#: The file a run saves the native model's exit status in, beside its log.
STATUS = 'sim.status'
K_END, K_LOAD, K_STORE, K_STORE_BYTE, K_POLL = 0, 1, 2, 3, 4
#: A value the probe writes where a write must change nothing.
IGNORED = 0x5A5A5A5A


def defines(path: Path) -> dict[str, int]:
    """A generated contract header's numeric macros."""
    return {m.group(1): int(m.group(2), 0)
            for m in re.finditer(r'^#define (\w+) (0x[0-9A-Fa-f]+|\d+)u?$', path.read_text(), re.M)}


CHI = defines(ROOT / 'sw/firmware/ctrl/chi/chi_contract.h')
MBX = defines(ROOT / 'sw/firmware/ctrl/mbx/mbx_contract.h')


def field(prefix: str, name: str, value: int) -> int:
    """`value` placed in the contract's field <prefix>_<name>."""
    return (value & ((1 << CHI[f'{prefix}_{name}_WIDTH']) - 1)) << CHI[f'{prefix}_{name}_LSB']


def mask(prefix: str, *names: str) -> int:
    """The contract's fields <prefix>_<name>, all ones."""
    return sum(field(prefix, name, -1) for name in names)


class Probe(NamedTuple):
    """One access of the probe and what it must observe.

    `want` is (mask, value) for a load's word; `csr` the far side's access it must cause, (R or W, offset,
    data); `line` the ctrl_mbx event's level once the probe has run (None: either). `port` is, on the poll
    that waits for a move, the mailbox host-port accesses that move makes, from the probe before it (the
    CMD store that starts it) to the poll's end: (R or W, byte offset in the MBX block, a write's data or
    None). `moved` is, on a load of the buffer the last move to memory filled, the index of the word of
    that move's reads it must return."""

    kind: int
    address: int
    value: int
    check: str
    want: tuple[int, int] | None = None
    csr: tuple[str, int, int] | None = None
    line: int | None = None
    port: tuple[tuple[str, int, int | None], ...] | None = None
    moved: int | None = None


ID = "ID: CHI_ID reads the contract's magic, major and minor"
HOST = 'HOST: CHI_HOST reads the soft core: Wishbone, VexiiRiscv and the bus clock in MHz'
FEATURES = 'FEATURES: no MOVER block, no PHY pins and no reload (#1103, #1104)'
SHAPE = "SHAPE: the mailbox's interfaces, and no streams without a datapath"
DIRECTORY = "DIRECTORY: DIR_COUNT and each block's entry are the contract's, the MOVER block's not present"
ABSENT = 'ABSENT: the absent MOVER block reads 0 and ignores a write'
HOLES = 'HOLES: each address no block covers reads 0 and ignores a write'
CSR = "CSR: the CSR block's reads and writes reach the datapath's CSR bus at their offsets"
MBX_ = "MBX: the MBX block answers with the mailbox's ID and CAPS.N_IF"
IRQ = ("IRQ: CHI_IRQ_STATUS.CSR follows the CSR source, CHI_IRQ_ENABLE.CSR gates the window's interrupt, "
       'and the ctrl_mbx event follows it')
BUS_ERR = 'BUS_ERR: a byte write to the CHI block is refused and counted in CHI_BUS_ERR'
MOVER = ("MOVER: the record mover, its operands in CtrlMailboxDma's bank, writes a record from memory to the "
         "ADP transmit ring and the ADP receive ring's words to memory")
END = 'the probe ran every probe and stored its end word'
CHECKS = [ID, HOST, FEATURES, SHAPE, DIRECTORY, ABSENT, HOLES, CSR, MBX_, IRQ, BUS_ERR, MOVER, END]


def window_base() -> int:
    """The window's base, where the contract's CSR block lands at milan_soc.MILAN_CSR_BASE."""
    import milan_soc
    return milan_soc.MILAN_CSR_BASE - CHI['CHI_BLK_CSR_OFFSET']


def block(name: str) -> int:
    """A block's bus address."""
    return window_base() + CHI[f'CHI_BLK_{name}_OFFSET']


def chi(register: str) -> int:
    """A CHI block register's bus address."""
    return block('CHI') + CHI[f'CHI_REG_{register}']


def load(address: int, check: str, want: tuple[int, int] | None, **kw: object) -> Probe:
    """A load and the word it must read."""
    return Probe(K_LOAD, address, 0, check, want, **kw)


def store(address: int, value: int, check: str, **kw: object) -> Probe:
    """A word store."""
    return Probe(K_STORE, address, value, check, **kw)


def identity(n_if: int, mhz: int) -> list[Probe]:
    """The CHI block's identity registers and its directory."""
    blocks = ('CSR', 'MBX', 'MOVER', 'CHI')
    out = [load(chi('ID'), ID, (mask('CHI_ID', 'MAGIC', 'MAJOR', 'MINOR'),
                                field('CHI_ID', 'MAGIC', CHI['CHI_MAGIC']) | field('CHI_ID', 'MAJOR', CHI['CHI_MAJOR'])
                                | field('CHI_ID', 'MINOR', CHI['CHI_MINOR']))),
           load(chi('HOST'), HOST, (mask('CHI_HOST', 'BUS', 'CPU', 'CTRL_MHZ'),
                                    field('CHI_HOST', 'BUS', CHI['CHI_BUS_WISHBONE'])
                                    | field('CHI_HOST', 'CPU', CHI['CHI_CPU_VEXIIRISCV'])
                                    | field('CHI_HOST', 'CTRL_MHZ', mhz))),
           load(chi('FEATURES'), FEATURES, (mask('CHI_FEATURES', 'MOVER', 'PHY_PINS', 'RELOAD'), 0)),
           load(chi('SHAPE'), SHAPE, (mask('CHI_SHAPE', 'STREAM_IN', 'STREAM_OUT', 'INTERFACES'),
                                      field('CHI_SHAPE', 'INTERFACES', n_if))),
           load(chi('DIR_COUNT'), DIRECTORY, (mask('CHI_DIR_COUNT', 'COUNT'), len(blocks)))]
    for index, name in enumerate(blocks):
        entry = block('CHI') + CHI['CHI_DIR_BASE'] + index * CHI['CHI_DIR_STRIDE']
        word = (field('CHI_DIR_BLOCK', 'IDENT', CHI[f'CHI_BLK_{name}_IDENT'])
                | field('CHI_DIR_BLOCK', 'FEATURE', CHI[f'CHI_BLK_{name}_FEATURE'])
                | field('CHI_DIR_BLOCK', 'PRESENT', 0 if name == 'MOVER' else 1))
        out += [load(entry + CHI['CHI_DIR_REG_BLOCK'], DIRECTORY, (0xFFFFFFFF, word)),
                load(entry + CHI['CHI_DIR_REG_OFFSET'], DIRECTORY, (0xFFFFFFFF, CHI[f'CHI_BLK_{name}_OFFSET'])),
                load(entry + CHI['CHI_DIR_REG_BYTES'], DIRECTORY, (0xFFFFFFFF, CHI[f'CHI_BLK_{name}_BYTES']))]
    return out


def uncovered() -> list[Probe]:
    """The absent MOVER block and the holes: each read, written and read again."""
    holes = [block(name) + CHI[f'CHI_BLK_{name}_BYTES'] for name in ('CSR', 'MBX', 'MOVER', 'CHI')]
    holes.append(window_base() + CHI['CHI_WINDOW_BYTES'] - 4)
    out = []
    for address, check in ((block('MOVER'), ABSENT), *((h, HOLES) for h in holes)):
        out += [load(address, check, (0xFFFFFFFF, 0)), store(address, IGNORED, check),
                load(address, check, (0xFFFFFFFF, 0))]
    return out


def far_side(n_if: int) -> list[Probe]:
    """The CSR block through the datapath's CSR bus, and the MBX block."""
    csr, mbx = block('CSR'), block('MBX')
    high, low = CHI['CHI_BLK_CSR_BYTES'] - 4, 0x1234
    caps = ((1 << MBX['MBX_CAPS_N_IF_WIDTH']) - 1) << MBX['MBX_CAPS_N_IF_LSB']
    return [load(csr + CHI['CHI_CSR_ID_OFFSET'], CSR, (0xFFFFFFFF, CHI['CHI_CSR_ID_VALUE']),
                 csr=('R', CHI['CHI_CSR_ID_OFFSET'], CHI['CHI_CSR_ID_VALUE'])),
            load(csr + low, CSR, (0xFFFFFFFF, CSR_PATTERN | low), csr=('R', low, CSR_PATTERN | low)),
            store(csr + high, 0x13579BDF, CSR, csr=('W', high, 0x13579BDF)),
            store(csr + low, 0x2468ACE0, CSR, csr=('W', low, 0x2468ACE0)),
            load(mbx + MBX['MBX_REG_ID'], MBX_, (((1 << MBX['MBX_ID_MAGIC_WIDTH']) - 1) << MBX['MBX_ID_MAGIC_LSB'],
                                                 MBX['MBX_MAGIC'] << MBX['MBX_ID_MAGIC_LSB'])),
            load(mbx + MBX['MBX_REG_CAPS'], MBX_, (caps, n_if << MBX['MBX_CAPS_N_IF_LSB']))]


def interrupt() -> list[Probe]:
    """The CSR source raised and lowered, with the window's interrupt disabled, then enabled. A level's
    effect is read by the probe after the one that changed it, past the crossing's registers."""
    csr_bit = field('CHI_IRQ_STATUS', 'CSR', 1)
    enable_bit = field('CHI_IRQ_ENABLE', 'CSR', 1)
    raise_at, line = block('CSR') + CSR_RAISE, (0xFFFFFFFF, 1)
    return [load(chi('IRQ_STATUS'), IRQ, (csr_bit, 0), line=0),
            store(raise_at, 1, IRQ, csr=('W', CSR_RAISE, 1)),
            load(chi('IRQ_STATUS'), IRQ, (csr_bit, csr_bit), line=0),
            load(EVENT_STATUS, IRQ, (1, 0), line=0),
            store(chi('IRQ_ENABLE'), enable_bit, IRQ),
            load(chi('IRQ_ENABLE'), IRQ, (mask('CHI_IRQ_ENABLE', 'MBX', 'CSR', 'PHY'), enable_bit), line=1),
            load(EVENT_STATUS, IRQ, line, line=1),
            store(raise_at, 0, IRQ, csr=('W', CSR_RAISE, 0)),
            load(chi('IRQ_STATUS'), IRQ, (csr_bit, 0), line=0),
            load(EVENT_STATUS, IRQ, (1, 0), line=0),
            store(chi('IRQ_ENABLE'), 0, IRQ, line=0)]


def refusal() -> list[Probe]:
    """A byte write to the CHI block, then its count."""
    count = mask('CHI_BUS_ERR', 'COUNT')
    return [load(chi('BUS_ERR'), BUS_ERR, (count, 0)),
            Probe(K_STORE_BYTE, chi('HOST_ALIVE'), 0xA5, BUS_ERR),
            load(chi('BUS_ERR'), BUS_ERR, (count, 1))]


def mover() -> list[Probe]:
    """A record moved from memory to the ADP transmit ring, then the ADP receive ring's first words to a
    buffer filled with IGNORED. A poll waits for each move to end (BUSY clear), and must find ERR clear too."""
    words = len(RECORD)
    length = 4 * words << 16

    def ring(name: str) -> tuple[int, int]:
        """A ring's byte offset in the MBX block, and its CFG word."""
        base = MBX[f'MBX_CH_{name}_BASE']
        return base, base // 4 | (MBX[f'MBX_CH_{name}_WORDS'] - 1) << 16

    def done(port: tuple[tuple[str, int, int | None], ...]) -> Probe:
        """The poll that waits for a move, and the host-port accesses the move makes."""
        return Probe(K_POLL, DMA['status'], 1, MOVER, (0x3, 0), port=port)

    tx, tx_cfg = ring('ADP_TX')
    rx, rx_cfg = ring('ADP_RX')
    out = [store(BUFFER_OUT + 4 * i, word, MOVER) for i, word in enumerate(RECORD)]
    out += [store(DMA['cfg'], tx_cfg, MOVER), store(DMA['mem'], BUFFER_OUT, MOVER),
            store(DMA['cmd'], 1 << 31 | length, MOVER),
            done(tuple(('W', tx + 4 * i, word) for i, word in enumerate(RECORD)))]
    out += [store(BUFFER_IN + 4 * i, IGNORED, MOVER) for i in range(words)]
    out += [store(DMA['cfg'], rx_cfg, MOVER), store(DMA['mem'], BUFFER_IN, MOVER), store(DMA['cmd'], length, MOVER),
            done(tuple(('R', rx + 4 * i, None) for i in range(words)))]
    out += [load(BUFFER_IN + 4 * i, MOVER, None, moved=i) for i in range(words)]
    return out


def probes(n_if: int = 1, mhz: int = 100) -> list[Probe]:
    """Every probe, in order: the mover's last, so a defect of the mover reaches no other check."""
    return [*identity(n_if, mhz), *uncovered(), *far_side(n_if), *interrupt(), *refusal(), *mover()]


def in_window(address: int) -> bool:
    """Whether a bus address is inside the window."""
    return window_base() <= address < window_base() + CHI['CHI_WINDOW_BYTES']


def run(argv: list[str], log: Path, cwd: Path | None = None) -> None:
    """One build step in the foreground, its whole output in its log."""
    print('COMMAND', ' '.join(argv), flush=True)
    with log.open('w') as sink:
        result = subprocess.run(argv, cwd=cwd, stdout=sink, stderr=subprocess.STDOUT, check=False)
    if result.returncode:
        raise RuntimeError(f'{Path(argv[0]).name} exited {result.returncode}; see {log}')


def sources(out: Path) -> None:
    """The probe table (probe_data.S) and the link script (probe.ld): both in rom."""
    table = [f'\t.word {p.kind}, 0x{p.address:08x}, 0x{p.value:08x}\t/* {p.check.split(":")[0]} */'
             for p in probes()]
    data = ['/* GENERATED by tb/verilator/ctrl_chi_window/run.py; DO NOT EDIT. */',
            '\t.section .rodata.probes, "a"', '\t.balign 4', '\t.globl probes', 'probes:', *table,
            f'\t.word {K_END}, 0, 0',
            '\t.section .bss.buffers, "aw", @nobits', '\t.balign 4', '\t.globl buffers', 'buffers:',
            f'\t.space 0x{BUFFER_IN + 0x20 - BUFFER_OUT:x}']
    (out / 'probe_data.S').write_text('\n'.join(data) + '\n')
    link = ['/* GENERATED by tb/verilator/ctrl_chi_window/run.py; DO NOT EDIT. */', 'ENTRY(_start)',
            'SECTIONS', '{', f'\t.text 0x{ctrl_memory.ROM.origin:08x} : {{ KEEP(*(.text.start)) *(.text .text.*) '
            '*(.rodata .rodata.*) }', f'\t.bss 0x{BUFFER_OUT:08x} (NOLOAD) : {{ *(.bss .bss.*) }}',
            '\t/DISCARD/ : { *(.comment) *(.note .note.*) }', '}']
    (out / 'probe.ld').write_text('\n'.join(link) + '\n')


def image(out: Path) -> Path:
    """The probe image, linked against the table and script sources() writes."""
    import fw_rv32
    cc = fw_rv32.compiler()
    if cc is None:
        raise RuntimeError('no RV32 compiler (sw/firmware/gtest/fw_rv32.py)')
    sources(out)
    elf = out / 'probe.elf'
    run([cc, '-march=rv32i_zicsr', '-mabi=ilp32', '-nostdlib', '-nostartfiles', '-ffreestanding', '-static',
         f'-DREPORT_ADDRESS=0x{REPORT:08x}', f'-DDONE_WORD=0x{DONE_WORD:08x}', f'-DHALT_WORD=0x{HALT_WORD:08x}',
         f'-DPOLL_LIMIT={POLL_LIMIT}',
         '-T', str(out / 'probe.ld'), '-Wl,--no-relax', '-o', str(elf), str(HERE / 'probe.S'),
         str(out / 'probe_data.S')], out / 'probe.log')
    return elf


def csr_rows(csr_csv: Path) -> None:
    """Refuse an export that places a CSR register the probe addresses (CSR_ROWS) elsewhere."""
    rows = {r[1]: int(r[2], 16) for r in (ln.split(',') for ln in csr_csv.read_text().splitlines())
            if r[0] == 'csr_register'}
    moved = {name: rows.get(name) for name, address in CSR_ROWS.items() if rows.get(name) != address}
    if moved:
        raise RuntimeError(f'the export places registers the probe addresses elsewhere: {moved}')


def export(out: Path, shape: str, elf: Path, mutant: str) -> dict:
    """The test SoC's export, in a child process (the CPU generator patches its class, a mutant milan_soc)."""
    soc = out / 'soc'
    soc.mkdir(parents=True, exist_ok=True)
    run([sys.executable, '-B', str(HERE / 'chi_soc.py'), str(soc), shape, str(elf), mutant], out / 'soc.log',
        cwd=ROOT)
    csr_rows(soc / 'csr.csv')
    return json.loads((soc / 'soc.json').read_text())


#: The testbench's observers (observe.vlt): accessor, C++ type, the module and the variable it reads there.
ACCESSORS = (
    ('commit_valid', 'bool', 'VexiiRiscv', 'WhiteboxerPlugin_logic_commits_ports_0_valid'),
    ('commit_pc', 'std::uint32_t', 'VexiiRiscv', 'WhiteboxerPlugin_logic_commits_ports_0_pc'),
    ('trap_valid', 'bool', 'VexiiRiscv', 'WhiteboxerPlugin_logic_trap_ports_0_valid'),
    ('trap_interrupt', 'bool', 'VexiiRiscv', 'WhiteboxerPlugin_logic_trap_ports_0_interrupt'),
    ('trap_cause', 'unsigned', 'VexiiRiscv', 'WhiteboxerPlugin_logic_trap_ports_0_cause'),
    ('host_req', 'bool', 'KL_mbx', 'host_req_i'),
    ('host_we', 'bool', 'KL_mbx', 'host_we_i'),
    ('host_addr', 'unsigned', 'KL_mbx', 'host_addr_i'),
    ('host_wdata', 'std::uint32_t', 'KL_mbx', 'host_wdata_i'),
    ('host_ack', 'bool', 'KL_mbx', 'host_ack_o'),
    ('host_rdata', 'std::uint32_t', 'KL_mbx', 'host_rdata_o'),
)


def verilate(out: Path, spec: dict) -> Path:
    """The native model of the exported top and this testbench, its observers bound by the generated header."""
    sys.path.insert(0, str(BUDGET))
    import observers
    native = out / 'native'
    flags = f'-O3 -std=c++17 -Wall -Wextra -I{ROOT}/tb/common -I{out}'
    run(['verilator', '--cc', '--exe', '-Wno-fatal', '-Werror-USERERROR', '-Wno-BLKANDNBLK', '-Wno-WIDTH',
         '-Wno-COMBDLY', '-Wno-CASEINCOMPLETE', '--top-module', 'sim', '--Mdir', str(native), '-O3',
         '--output-split', '5000', '--output-split-cfuncs', '500', '-CFLAGS', flags,
         *['-I' + str(i) for i in spec['includes']], str(HERE / 'observe.vlt'), *spec['sources'],
         str(HERE / 'sim_main.cpp')], out / 'verilate.log', cwd=out / 'soc/gateware')
    paths = observers.member_paths(native, {'VexiiRiscv': observers.OBSERVED['VexiiRiscv'],
                                            **observers.PRODUCT_OBSERVED})
    lines = ['// GENERATED by tb/verilator/ctrl_chi_window/run.py; DO NOT EDIT.', '#pragma once',
             '#include <cstdint>', '#include "Vsim.h"', '#include "Vsim___024root.h"',
             *[f'#include "{h.name}"' for h in sorted(native.glob('Vsim_*.h'))
               if not h.name.startswith('Vsim__')],
             f'constexpr std::uint64_t sys_hz = {spec["sys_hz"]}ULL;',
             f'constexpr std::uint64_t milan_hz = {spec["milan_hz"]}ULL;',
             f'constexpr std::uint64_t sim_limit_ps = {SIM_LIMIT_MS}ULL * 1000000000ULL;',
             f'constexpr std::uint32_t report_bytes = 0x{REPORT_BYTES:x}u;',
             f'constexpr std::uint32_t done_word = 0x{DONE_WORD:08x}u;',
             f'constexpr std::uint32_t halt_word = 0x{HALT_WORD:08x}u;',
             f'constexpr std::uint32_t csr_bytes = 0x{CHI["CHI_BLK_CSR_BYTES"]:x}u;',
             f'constexpr std::uint32_t csr_id = 0x{CHI["CHI_CSR_ID_VALUE"]:08x}u;',
             f'constexpr std::uint32_t csr_pattern = 0x{CSR_PATTERN:08x}u;',
             f'constexpr std::uint32_t csr_raise = 0x{CSR_RAISE:x}u;']
    lines += [f'inline {ctype} {name}(const Vsim& dut) {{ return {paths[module][0]}->{paths[module][1]}{var}; }}'
              for name, ctype, module, var in ACCESSORS]
    (out / 'chi_config.hpp').write_text('\n'.join(lines) + '\n')
    run(['make', f'-j{JOBS}', '-C', str(native), '-f', 'Vsim.mk', 'Vsim'], out / 'make.log')
    return native / 'Vsim'


def simulate(out: Path, model: Path) -> None:
    """Run the model where its memories' init files are; keep its log and its exit status."""
    with (out / 'sim.log').open('w') as sink:
        status = subprocess.run([str(model)], cwd=out / 'soc/gateware', stdout=sink, stderr=subprocess.STDOUT,
                                check=False).returncode
    (out / STATUS).write_text(f'{status}\n')


class Segment(NamedTuple):
    """One probe's observations: from its mark to the next."""

    lines: list[list[str]]

    def tagged(self, tag: str) -> list[list[str]]:
        """The segment's lines of one tag, without the tag."""
        return [ln[1:] for ln in self.lines if ln[0] == tag]

    def reports(self, offset: int) -> list[int]:
        """The words the probe stored to the report word + offset."""
        return [int(d, 16) for _, o, d in self.tagged('REPORT') if int(o, 16) == offset]


def segments(log: str, count: int) -> tuple[list[Segment | None], str | None, list[tuple[int, int]]]:
    """Each probe's segment, by the mark (its index) stored before it; the run's end word; and the ctrl_mbx
    event's changes (cycle, level), which a segment's line level is read from."""
    found: list[Segment | None] = [None] * count
    current, end, irq = None, None, []
    for raw in log.splitlines():
        line = raw.split()
        if not line or line[0] not in ('COMMIT', 'TRAP', 'REPORT', 'WIN', 'CSR', 'MBX', 'IRQ', 'END'):
            continue
        if line[0] == 'IRQ':
            irq.append((int(line[1]), int(line[2])))
        if line[0] == 'END':
            end, current = line[2], None
            continue
        if line[0] == 'REPORT' and int(line[2], 16) == 0:
            mark, current = int(line[3], 16), None
            if mark < count and found[mark] is None:
                current = found[mark] = Segment([line])
            continue
        if current is not None:
            current.lines.append(line)
    return found, end, irq


def level_at(irq: list[tuple[int, int]], cycle: int) -> int:
    """The ctrl_mbx event's level at `cycle`."""
    return next((lvl for at, lvl in reversed(irq) if at <= cycle), 0)


def judge(probe: Probe, seg: Segment | None, irq: list[tuple[int, int]], next_mark: int | None) -> str | None:
    """Why one probe's segment fails its check, or None when it passes."""
    at = f'0x{probe.address:08x}'
    if seg is None:
        return f'{at}: the probe never reached it'
    wrong = []
    traps = seg.tagged('TRAP')
    if traps:
        wrong.append(f'trap cause {traps[0][2]} (mtval {[hex(v) for v in seg.reports(12)]})')
    wins = seg.tagged('WIN')
    if in_window(probe.address):
        rw = 'R' if probe.kind == K_LOAD else 'W'
        mine = [w for w in wins if int(w[2], 16) == probe.address & ~3 and w[1] == rw]
        if len(wins) != 1 or len(mine) != 1:
            wrong.append(f'{len(wins)} window access(es), {len(mine)} the probe\'s {rw}')
        elif mine[0][5] != '0':
            wrong.append('answered with err')
        elif probe.kind == K_STORE and int(mine[0][3], 16) != probe.value:
            wrong.append(f'wrote {mine[0][3]}, not {probe.value:08x}')
        elif probe.kind == K_STORE_BYTE and int(mine[0][4], 16) != 1 << (probe.address & 3):
            wrong.append(f'byte lanes {mine[0][4]}')
    elif wins:
        wrong.append(f'{len(wins)} window access(es) outside the window')
    if probe.want is not None:
        word_mask, value = probe.want
        got = seg.reports(4)
        if len(got) != 1 or got[0] & word_mask != value:
            wrong.append(f'read {[f"{g:08x}" for g in got]} under mask {word_mask:08x}, want {value:08x}')
    if probe.csr is not None:
        rw, offset, data = probe.csr
        seen = [(c[1], int(c[2], 16), int(c[3], 16)) for c in seg.tagged('CSR')]
        if seen != [(rw, offset, data)]:
            wrong.append(f'CSR bus saw {[(r, hex(o), hex(d)) for r, o, d in seen]}, want {rw} {offset:#x} {data:#x}')
    elif seg.tagged('CSR'):
        wrong.append(f'{len(seg.tagged("CSR"))} access(es) on the CSR bus')
    if probe.line is not None:
        cycle = next_mark if next_mark is not None else max(int(ln[1]) for ln in seg.lines)
        if level_at(irq, cycle) != probe.line:
            wrong.append(f'the ctrl_mbx event is {level_at(irq, cycle)}, want {probe.line}')
    return f'{at}: ' + '; '.join(wrong) if wrong else None


def judge_moves(plan: list[Probe], found: list[Segment | None]) -> dict[int, str]:
    """Why each move's poll (Probe.port) or a load of the buffer it filled (Probe.moved) fails, by index."""
    wrong: dict[int, str] = {}
    read: list[int] = []
    for index, probe in enumerate(plan):
        at = f'0x{probe.address:08x}'
        if probe.port is not None:
            started = [s for s in found[index - 1:index + 1] if s is not None]
            seen = [(m[1], int(m[2], 16), int(m[3], 16)) for s in started for m in s.tagged('MBX')]
            got = [(rw, offset, data if want is not None else None)
                   for (rw, offset, data), (_, _, want) in zip(seen, probe.port)]
            if len(seen) != len(probe.port) or got != list(probe.port):
                wrong[index] = (f'{at}: the move made host-port accesses {[(r, hex(o), hex(d)) for r, o, d in seen]}, '
                                f'want {[(r, hex(o), d if d is None else hex(d)) for r, o, d in probe.port]}')
            read = [data for rw, _, data in seen if rw == 'R']
        if probe.moved is not None and found[index] is not None:
            got_word = found[index].reports(4)
            if probe.moved >= len(read) or read[probe.moved] == IGNORED:
                wrong[index] = f'{at}: the move read no word {probe.moved}, or one the buffer held already'
            elif got_word != [read[probe.moved]]:
                wrong[index] = (f'{at}: read {[f"{g:08x}" for g in got_word]}, want {read[probe.moved]:08x}, '
                                'the word the move read')
    return wrong


def grade(out: Path) -> tuple[dict[str, str | None], list[str]]:
    """Each check's failure (None for a pass), and the report lines."""
    spec = json.loads((out / 'soc/soc.json').read_text())
    status_path = out / STATUS
    status = int(status_path.read_text()) if status_path.exists() else None
    log = (out / 'sim.log').read_text()
    plan = probes(spec['interfaces'], spec['sys_hz'] // 1_000_000)
    found, end, irq = segments(log, len(plan))
    failures: dict[str, list[str]] = {c: [] for c in CHECKS}
    moves = judge_moves(plan, found)
    for index, (probe, seg) in enumerate(zip(plan, found)):
        following = next((s for s in found[index + 1:] if s is not None), None)
        reasons = [judge(probe, seg, irq, int(following.lines[0][1]) if following else None), moves.get(index)]
        failures[probe.check] += [r for r in reasons if r]
    if end != 'DONE' or status != 0 or any(s is None for s in found):
        failures[END].append(f'end {end}, model exit status {status}, '
                             f'{sum(s is None for s in found)} probe(s) never reached')
    waits = sorted({int(w[6]) for s in found if s is not None for w in s.tagged('WIN')})
    report = [f'WINDOW 0x{spec["window_base"]:08X} +0x{spec["window_bytes"]:X} ({spec["mutant"]}), form '
              + ', '.join(f'{k}={v}' for k, v in spec['form'].items()),
              f'NETLIST {spec["netlist"]}; the generator was handed '
              + ', '.join(f'[0x{o:08x}, +0x{s:x}) {m}' for o, s, m, _ in spec['cpu_memory_regions']),
              f'WAITS the window answered after {waits} cycle(s)']
    verdict = {c: ('; '.join(r) if r else None) for c, r in failures.items()}
    report += [f'{"FAIL" if v else "PASS"} {c}{": " + v if v else ""}' for c, v in verdict.items()]
    return verdict, report


#: The checks each planted defect (chi_soc.MUTANTS) must fail, and no other.
#: window-half: the CPU's decode ends the window at its first MiB, so every probe past it traps.
#: csr-awaddr-words: only the CSR block's writes land elsewhere, the interrupt's raise among them.
#: csr-irq-unwired, event-unwired: the interrupt's source, or its event, never moves.
#: mover-ports-swapped: the mover takes the ring's operand as its memory address, and the reverse.
KILLS = {
    'window-half': {ID, HOST, FEATURES, SHAPE, DIRECTORY, ABSENT, HOLES, MBX_, IRQ, BUS_ERR},
    'csr-awaddr-words': {CSR, IRQ},
    'csr-irq-unwired': {IRQ},
    'event-unwired': {IRQ},
    'mover-ports-swapped': {MOVER},
}


def build_and_run(out: Path, shape: str, mutant: str) -> None:
    """Every step of one run."""
    out.mkdir(parents=True, exist_ok=True)
    elf = image(out)
    spec = export(out, shape, elf, mutant)
    simulate(out, verilate(out, spec))


def one(out: Path, shape: str, mutant: str, regrade: bool) -> int:
    """One run, graded: 0 when every check passes."""
    if not regrade:
        build_and_run(out, shape, mutant)
    verdict, report = grade(out)
    print('\n'.join(report))
    failed = [c for c, v in verdict.items() if v]
    print(f'ctrl_chi_window: {"PASS" if not failed else "FAIL"} ({len(failed)} finding(s))')
    return 1 if failed else 0


def self_test(out: Path, shape: str) -> int:
    """The product's glue must pass; each planted defect must fail exactly its KILLS, in a run that ended."""
    results = []
    for mutant in ('none', *KILLS):
        build_and_run(out / mutant, shape, mutant)
        verdict, report = grade(out / mutant)
        print(f'== {mutant}', *report, sep='\n')
        failed = {c for c, v in verdict.items() if v}
        want = KILLS.get(mutant, set())
        ok = failed == want and END not in failed
        results.append(ok)
        print(f'SELF-TEST {"PASS" if ok else "FAIL"} {mutant}: fails {len(failed)} check(s), '
              f'wants {len(want)}' + ('' if ok else f'; unexpected {sorted(failed - want)}, '
                                                    f'escaped {sorted(want - failed)}'))
    print(f'ctrl_chi_window self-test: {"PASS" if all(results) else "FAIL"}')
    return 0 if all(results) else 1


def main() -> int:
    """Parse the options and run."""
    sys.path.insert(0, str(HERE))
    import chi_soc
    if set(KILLS) != set(chi_soc.MUTANTS):
        print('ctrl_chi_window: REFUSED: KILLS does not name every planted defect of chi_soc.MUTANTS')
        return 2
    parser = argparse.ArgumentParser(description=__doc__.split('\n', 1)[0])
    parser.add_argument('--build-dir', type=Path, required=True)
    parser.add_argument('--shape', default='endstation_ax7101_1x1_tdm8')
    parser.add_argument('--mutant', choices=('none', *KILLS), default='none')
    parser.add_argument('--regrade', action='store_true')
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()
    out = args.build_dir.resolve()
    if out.is_relative_to(ROOT):
        parser.error('keep the build directory outside the checkout')
    try:
        if args.self_test:
            return self_test(out, args.shape)
        return one(out, args.shape, args.mutant, args.regrade)
    except (RuntimeError, ctrl_memory.Refusal) as error:
        print(f'ctrl_chi_window: REFUSED: {error}')
        return 2


if __name__ == '__main__':
    with contextlib.suppress(BrokenPipeError):
        sys.exit(main())
