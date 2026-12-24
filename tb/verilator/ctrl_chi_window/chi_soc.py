# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The control host interface window's test SoC (#1097): the split CPU, its firmware memory and the product's
window glue, nothing else.

The CPU is the CPU budget harness's (tb/verilator/ctrl_service_budget/split_soc.py, imported read only):
MilanSoC's own VexiiRiscv path with the split placement's caches, on the bus clock, and the shipping region
decode (split_soc.CpuPatches 'cover'). Its firmware memory is milan_soc.add_ctrl_memory, built from the probe
image. The window is the product's own glue, built by chi_glue.add_mailbox as milan_soc.add_ctrl_mailbox
builds it: KL_chi_top behind milan_soc.CtrlMailbox in the soft core's form (ctrl_chi_form), its CSR master on
milan_soc.CtrlChiCsr, its record mover's operands in CtrlMailboxDma's bank, and milan_soc.map_ctrl_chi's one
slave over the whole window, with milan_csr and ctrl_mbx as names only. The rest is the testbench's, on pads:

  - `win`: the window's slave bus as the CPU's interconnect drives it, observed;
  - `csr`: the CSR block's far side, CtrlChiCsr's AXI4-Lite bus through LiteX's AXILite2Wishbone, answered
    by the testbench;
  - `chi_irq`: the CSR block's interrupt (`csr`), which the testbench drives, and the mailbox's event
    (`line`), the window's irq_o as the ctrl_mbx event source takes it;
  - `report`: a write-only slave outside the window, where the probe marks each probe and reports what it
    read and each trap;
  - the mailbox's datapath side, on split_soc's mbx pads, held idle.

MUTANTS are planted defects of the product's glue, each the shipped code of one milan_soc.py name with one
edit, patched in for this process only (planted); run.py's KILLS names the checks each must fail.

    python3 chi_soc.py <build-dir> <shape> <elf> <mutant>
"""
from __future__ import annotations

import contextlib
import json
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'tb/verilator/ctrl_service_budget'))
import chi_glue  # noqa: E402  the product glue in the budget harness's SoC, read only
import split_soc  # noqa: E402  the CPU budget harness's SoC, read only
from litex.build.generic_platform import Pins, Subsignal  # noqa: E402
from litex.build.sim.config import SimConfig  # noqa: E402
from litex.gen import LiteXModule  # noqa: E402
from litex.soc.cores.cpu.vexiiriscv import VexiiRiscv  # noqa: E402
from litex.soc.integration.builder import Builder  # noqa: E402
from litex.soc.integration.soc import SoCRegion  # noqa: E402
from litex.soc.interconnect import axi, wishbone  # noqa: E402
from migen import Signal  # noqa: E402

milan_soc = split_soc.milan_soc
capture_soc = split_soc.capture_soc

#: The report slave, outside the window and every other region: 4 KiB at REPORT_BASE.
REPORT_BASE, REPORT_BYTES = 0xA0000000, 0x1000
#: Each pad resource and its fields (name, width).
WIN_FIELDS = (('cyc', 1), ('stb', 1), ('we', 1), ('adr', 30), ('dat_w', 32), ('sel', 4), ('dat_r', 32),
              ('ack', 1), ('err', 1))
CSR_FIELDS = (('cyc', 1), ('stb', 1), ('we', 1), ('adr', 30), ('dat_w', 32), ('sel', 4), ('dat_r', 32),
              ('ack', 1))
REPORT_FIELDS = (('valid', 1), ('adr', 10), ('dat_w', 32))
IRQ_FIELDS = (('csr', 1), ('line', 1))

SHIPPED_WINDOW = milan_soc.ctrl_chi_window
SHIPPED_CSR_PORTS = milan_soc.CtrlChiCsr.master_ports
SHIPPED_INSTANCE = milan_soc.Instance


def half_window(contract: object) -> tuple[int, int]:
    """window-half: ctrl_chi_window as shipped, the window's size halved."""
    base, size = SHIPPED_WINDOW(contract)
    return base, size // 2


def awaddr_in_words(self: milan_soc.CtrlChiCsr) -> dict:
    """csr-awaddr-words: CtrlChiCsr.master_ports as shipped, the write address it puts on the bus in words."""
    ports = SHIPPED_CSR_PORTS(self)
    byte_address = Signal(len(ports['o_m_csr_awaddr_o']))
    self.comb += ports['o_m_csr_awaddr_o'].eq(byte_address >> 2)
    ports['o_m_csr_awaddr_o'] = byte_address
    return ports


def rewired(edit: Callable[[dict], None]) -> Callable[..., object]:
    """milan_soc's Instance, with `edit` applied to KL_chi_top's connections and every other instance as is."""
    def instance(name: str, *args: object, **ports: object) -> object:
        """One instance, rewired if it is KL_chi_top."""
        if name == 'KL_chi_top':
            edit(ports)
        return SHIPPED_INSTANCE(name, *args, **ports)
    return instance


def swap(ports: dict, one: str, other: str) -> None:
    """Two connections exchanged."""
    ports[one], ports[other] = ports[other], ports[one]


#: The planted defects: name -> (the milan_soc.py name, its stand-in). Each stand-in is the shipped code with one
#: edit, patched in for the export only.
MUTANTS = {
    # the window mapped over half its size: the MBX, MOVER and CHI blocks fall outside the CPU's decode
    'window-half': ('ctrl_chi_window', half_window),
    # the CSR master's write address taken in words: a write lands at a quarter of its offset
    'csr-awaddr-words': ('CtrlChiCsr.master_ports', awaddr_in_words),
    # the CSR block's interrupt never reaches the window
    'csr-irq-unwired': ('Instance', rewired(lambda ports: ports.update(i_csr_irq_i=0))),
    # the window's interrupt never reaches the ctrl_mbx event: KL_chi_top drives a signal nothing reads
    'event-unwired': ('Instance', rewired(lambda ports: ports.update(o_irq_o=Signal()))),
    # the record mover's ring operand and memory operand swapped on KL_chi_top's ports
    'mover-ports-swapped': ('Instance', rewired(lambda ports: swap(ports, 'i_mover_cfg_i', 'i_mover_mem_i'))),
}


@contextlib.contextmanager
def planted(mutant: str) -> Iterator[None]:
    """milan_soc as shipped (`none`), or with one name replaced by the mutant's stand-in."""
    if mutant == 'none':
        yield
        return
    qualname, stand_in = MUTANTS[mutant]
    owner_name, _, name = qualname.rpartition('.')
    owner = getattr(milan_soc, owner_name) if owner_name else milan_soc
    with patch.object(owner, name, stand_in):
        yield


class CsrPads(LiteXModule):
    """The CSR block's far side: `axil` through AXILite2Wishbone, its Wishbone bus on pads."""

    def __init__(self, pads: object, axil: axi.AXILiteInterface) -> None:
        bus = wishbone.Interface(data_width=32, adr_width=30)
        self.bridge = axi.AXILite2Wishbone(axil, bus)
        self.comb += [pads.cyc.eq(bus.cyc), pads.stb.eq(bus.stb), pads.we.eq(bus.we), pads.adr.eq(bus.adr),
                      pads.dat_w.eq(bus.dat_w), pads.sel.eq(bus.sel), bus.dat_r.eq(pads.dat_r),
                      bus.ack.eq(pads.ack)]


class ReportSlave(LiteXModule):
    """A write-only slave that acknowledges each write the cycle after it is presented and shows it on pads."""

    def __init__(self, pads: object) -> None:
        self.bus = wishbone.Interface(data_width=32, adr_width=30)
        self.sync += self.bus.ack.eq(self.bus.cyc & self.bus.stb & ~self.bus.ack)
        self.comb += [pads.valid.eq(self.bus.cyc & self.bus.stb & self.bus.we & self.bus.ack),
                      pads.adr.eq(self.bus.adr), pads.dat_w.eq(self.bus.dat_w)]


def observe_window(soc: object, pads: object) -> None:
    """The window's slave bus on the `win` pads, as the interconnect drives it and KL_chi_top answers."""
    bus = soc.ctrl_mbx.bus
    soc.comb += [getattr(pads, name).eq(getattr(bus, name)) for name, _ in WIN_FIELDS]


def build(build_dir: Path, shape: str, elf: Path, mutant: str) -> dict:
    """Export the test SoC's Verilog and csr.csv; return the native build's inputs."""
    cfg = capture_soc.eb.load_config(str(ROOT / 'configs' / (shape + '.yaml')))
    clocks, params = cfg['constraints'], cfg['soc']
    contract = milan_soc.ctrl_mailbox_contract()
    n_if = contract.interfaces
    platform = split_soc.platform_for(contract, n_if)
    platform.add_extension([(name, 0, *[Subsignal(n, Pins(w)) for n, w in fields]) for name, fields in
                            (('win', WIN_FIELDS), ('csr', CSR_FIELDS), ('report', REPORT_FIELDS),
                             ('chi_irq', IRQ_FIELDS))])
    cpu = split_soc.CpuPatches('cover')
    geometry = split_soc.fetch_l1_geometry('split')
    scala_args = [*params['scala_args'], *filter(None, [milan_soc.ctrl_cpu_args(geometry)])]
    sys_hz, milan_hz = clocks['sys_clk_hz'], clocks['milan_clk_hz']
    with planted(mutant), cpu.applied():
        soc = milan_soc.MilanSoC(
            platform, sys_hz, xlen=params['xlen'], cpu_count=params['cpu_count'], cpu=params['cpu'],
            board='ax7101', with_milan=False, with_mac=False, with_dram=False, with_spiflash=False,
            flashboot=clocks['flashboot'], milan_clk_freq=milan_hz, ctrl_cpu_cd=milan_soc.CTRL_CPU_CD,
            l2_bytes=clocks['l2_bytes'], extra_scala_args=scala_args, uart_name='sim',
            uart_baudrate=clocks['uart_baudrate'],
            integrated_rom_size=0, integrated_sram_size=0, integrated_main_ram_size=0, with_timer=False)
        milan_soc.add_ctrl_memory(soc, elf)
        for path in split_soc.mailbox_sources(n_if, build_dir / 'mbx-variant'):
            platform.add_source(str(path))
        axil = axi.AXILiteInterface(data_width=32, address_width=32)
        soc.ctrl_chi_csr = milan_soc.CtrlChiCsr(axil)
        soc.csr_pads = CsrPads(platform.request('csr'), axil)
        irq = platform.request('chi_irq')
        chi_glue.add_mailbox(soc, platform, {'mailbox': milan_soc.CTRL_MBX_BASE}, contract, n_if, irq.csr)
        observe_window(soc, platform.request('win'))
        soc.comb += irq.line.eq(soc.ctrl_mbx.ev.mbx.trigger)
        soc.report = ReportSlave(platform.request('report'))
        soc.bus.add_slave('report', soc.report.bus,
                          region=SoCRegion(origin=REPORT_BASE, size=REPORT_BYTES, cached=False))
        window_base, window_bytes = milan_soc.ctrl_chi_window(contract)
        chi = milan_soc.ctrl_chi_form(soc, contract)
        builder = Builder(soc, output_dir=str(build_dir), compile_software=False, compile_gateware=False,
                          csr_csv=str(build_dir / 'csr.csv'))
        sim_config = SimConfig()
        sim_config.add_clocker('sys_clk', freq_hz=sys_hz)
        sim_config.add_clocker('milan_clk', freq_hz=milan_hz)
        builder.build(run=False, sim_config=sim_config)
    spec = {
        'sources': [str(Path(s[0]).resolve()) for s in soc.platform.sources],
        'includes': soc.platform.verilog_include_paths,
        'sys_hz': sys_hz, 'milan_hz': milan_hz, 'shape': shape, 'mutant': mutant, 'interfaces': n_if,
        'window_base': window_base, 'window_bytes': window_bytes, 'report_base': REPORT_BASE,
        'form': chi, 'netlist': VexiiRiscv.netlist_name,
        'cpu_memory_regions': [list(r) for r in VexiiRiscv.memory_regions],
    }
    (build_dir / 'soc.json').write_text(json.dumps(spec, indent=2) + '\n')
    return spec


if __name__ == '__main__':
    print(json.dumps(build(Path(sys.argv[1]).resolve(), sys.argv[2], Path(sys.argv[3]).resolve(), sys.argv[4])))
