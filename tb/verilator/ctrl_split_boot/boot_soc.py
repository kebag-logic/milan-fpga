# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The split boot simulation's SoC (#665): the CPU budget harness's test-only split SoC, with the CSR window
and UART on pads.

The CPU, its firmware memory, the mailbox and the flash are the CPU budget
harness's (tb/verilator/ctrl_service_budget/split_soc.py, imported read only):
the shipping VexiiRiscv with the split placement's instruction and data caches
on the bus clock, sys, milan_soc.add_ctrl_memory built from the linked image,
KL_mbx behind KL_mbx_wb, at the product SoC's mailbox address
(split_soc.platform_addresses), with its datapath on the testbench's pads
and the face commit acknowledged at the contract's bound, LiteSPI and timer0 where F1's
port addresses them, and the flash window uncached and not executable, as the
product's split CPU has it (milan_soc.ctrl_uncached_flash; #665): a build
whose window is another is refused. That harness's SoC has neither of the two
devices the platform adds, so this one adds them:

  - the Milan CSR window, a Wishbone slave at milan_soc.MILAN_CSR_BASE named
    milan_csr as the product SoC names it, its bus on pads: the testbench
    answers it from a register file and logs every access with its cycle;
  - the UART, MilanSoC's own `sim` UART, whose stream the testbench reads and
    writes.
  - the PHY's MDIO bit-bang pair and link-status word (#919), named as the
    product's MilanMAC names them (milan_mac_phy_mdio_w and _r, LiteEth's
    LiteEthPHYMDIO, its input through the same two-register synchroniser;
    milan_mac_link_status, at the split's reset value, link down: #972), their pins on pads: the
    testbench is the PHY, and reads each publication.

The datapath is not built: the window answers as the datapath's reset
registers do where the boot reads them (ID, VERSION) and from gate 35's seeded
file elsewhere, so the boot's write trace compares with milan_baremetal.c's on
the same file. The image addresses every device through ctrl_plat_gen.py's
map, from this SoC's own csr.csv.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'tb/verilator/ctrl_service_budget'))
import split_soc  # noqa: E402  the CPU budget harness's SoC, read only
from litex.build.generic_platform import Pins, Subsignal  # noqa: E402
from litex.build.sim.config import SimConfig  # noqa: E402
from litex.gen import LiteXModule  # noqa: E402
from litex.soc.cores.cpu.vexiiriscv import VexiiRiscv  # noqa: E402
from litex.soc.integration.builder import Builder  # noqa: E402
from litex.soc.integration.soc import SoCRegion  # noqa: E402
from litex.soc.interconnect import axi, wishbone  # noqa: E402
from litex.soc.interconnect.csr import CSRStatus, CSRStorage  # noqa: E402
from migen.genlib.cdc import MultiReg  # noqa: E402

milan_soc = split_soc.milan_soc
import mac_link_status  # noqa: E402  beside milan_soc, on its path: the word's reset (#972)
capture_soc = split_soc.capture_soc
#: The window's Wishbone signals on the testbench's pads.
CSR_FIELDS = (('cyc', 1), ('stb', 1), ('we', 1), ('adr', 30), ('dat_w', 32), ('sel', 4), ('dat_r', 32), ('ack', 1))


class CsrWindow(LiteXModule):
    """The Milan CSR window's bus, answered by the testbench."""

    def __init__(self, pads: object) -> None:
        self.bus = wishbone.Interface(data_width=32, adr_width=30)
        self.comb += [pads.cyc.eq(self.bus.cyc), pads.stb.eq(self.bus.stb), pads.we.eq(self.bus.we),
                      pads.adr.eq(self.bus.adr), pads.dat_w.eq(self.bus.dat_w), pads.sel.eq(self.bus.sel),
                      self.bus.dat_r.eq(pads.dat_r), self.bus.ack.eq(pads.ack)]


#: The PHY boundary's signals on the testbench's pads (#919): MDIO's three pins (MDC, the output enable, the driven
#: bit), the PHY's reply, and the link-status word with its write strobe.
PHY_FIELDS = (('pins', 3), ('reply', 1), ('status', 4), ('publish', 1))
#: milan_mac_link_status's reset value, as milan_soc.py's MilanMAC resets its fields on a gmii board whose firmware
#: owns the PHY, the split placement with an MDIO pair (mac_link_status.py, #972): link down (bit 0), 1000 Mb/s
#: (speed 0b10 at bits 2:1) and full duplex (bit 3).
LINK_STATUS_RESET = mac_link_status.word_reset('gmii', fw_link_owner=True)


class PhyBoundary(LiteXModule):
    """The PHY's MDIO pair and the link-status word, the pins on pads (#919)."""

    def __init__(self, pads: object) -> None:
        self.phy_mdio_w = CSRStorage(3, name='phy_mdio_w')
        self.phy_mdio_r = CSRStatus(1, name='phy_mdio_r')
        self.link_status = CSRStorage(4, reset=LINK_STATUS_RESET, name='link_status')
        self.comb += [pads.pins.eq(self.phy_mdio_w.storage), pads.status.eq(self.link_status.storage),
                      pads.publish.eq(self.link_status.re)]
        self.specials += MultiReg(pads.reply, self.phy_mdio_r.status)


def refuse_deviation(csr_csv: Path, flash_map: Path) -> None:
    """Refuse an export that places a device of the flash port elsewhere than the split SoC's map, which is where
    the image addresses it."""
    deviations = split_soc.map_deviations(csr_csv.read_text(), flash_map)
    if deviations:
        raise RuntimeError(f"the boot SoC does not place the flash port's devices as the split SoC does: {deviations}")


#: The platform image's ledgered points (ctrl_memory.LEDGERED), each named only at its own point: the boot SoC plans
#: that point's image to the override's tiles, as the image's own link does (run.image), and every other to 56.
PLATFORM_LEDGERED = {('endstation_ax7101_8x8', 1): 'platform-8x8-one-interface',
                     ('endstation_ax7101_8x8', 2): 'platform-8x8-two-interfaces'}


def build(build_dir: Path, shape: str, elf: Path, n_if: int, flash_map: Path, glue: str = 'discrete') -> dict:
    """Export the boot SoC's Verilog and csr.csv; return the native build's inputs.

    `glue` is the mailbox's hookup (split_soc.add_devices): 'discrete', the harness's own, with the CSR window
    its own slave; or 'product', the soft-core SoC's control host interface window (chi_glue), whose CSR
    block reaches the window's pads through milan_soc.CtrlChiCsr and LiteX's AXILite2Wishbone, as the
    product's reaches the datapath's CSR bus."""
    addresses = split_soc.platform_addresses(flash_map)
    cfg = capture_soc.eb.load_config(str(ROOT / 'configs' / (shape + '.yaml')))
    clocks, params = cfg['constraints'], cfg['soc']
    contract = milan_soc.ctrl_mailbox_contract()
    deviations = split_soc.ack_deviations(contract)
    if deviations:
        raise RuntimeError(f'the commit acknowledgement is not at the contract bound: {deviations}')
    platform = split_soc.platform_for(contract, n_if)
    platform.add_extension([('milan_csr', 0, *[Subsignal(n, Pins(w)) for n, w in CSR_FIELDS])])
    platform.add_extension([('phy', 0, *[Subsignal(n, Pins(w)) for n, w in PHY_FIELDS])])
    cpu = split_soc.CpuPatches('cover')
    geometry = split_soc.fetch_l1_geometry('split')
    scala_args = [*params['scala_args'], *filter(None, [milan_soc.ctrl_cpu_args(geometry)])]
    sys_hz, milan_hz = clocks['sys_clk_hz'], clocks['milan_clk_hz']
    with cpu.applied():
        soc = milan_soc.MilanSoC(
            platform, sys_hz, xlen=params['xlen'], cpu_count=params['cpu_count'], cpu=params['cpu'],
            board='ax7101', with_milan=False, with_mac=False, with_dram=False, with_spiflash=False,
            flashboot=clocks['flashboot'], milan_clk_freq=milan_hz, ctrl_cpu_cd=milan_soc.CTRL_CPU_CD,
            l2_bytes=clocks['l2_bytes'], extra_scala_args=scala_args, uart_name='sim',
            uart_baudrate=clocks['uart_baudrate'],
            integrated_rom_size=0, integrated_sram_size=0, integrated_main_ram_size=0, with_timer=False)
        if hasattr(soc.cpu, 'cpu_clk'):
            raise RuntimeError(f'the split CPU has a clock of its own beside {soc.cpu_cd}: it runs on the bus clock')
        cpu_hz = soc.cpu_clk_freq
        with split_soc.ledgered_plan(PLATFORM_LEDGERED.get((shape, n_if))):
            milan_soc.add_ctrl_memory(soc, elf)
        for path in split_soc.mailbox_sources(n_if, build_dir / 'mbx-variant'):
            platform.add_source(str(path))
        if glue == 'product':
            soc.milan_csr = CsrWindow(platform.request('milan_csr'))
            axil = axi.AXILiteInterface(data_width=32, address_width=32)
            soc.ctrl_chi_csr = milan_soc.CtrlChiCsr(axil)
            soc.chi_csr_bridge = axi.AXILite2Wishbone(axil, soc.milan_csr.bus)
        split_soc.add_devices(soc, platform, addresses, contract, n_if, glue=glue)
        milan_soc.ctrl_uncached_flash(soc)
        if glue == 'discrete':
            soc.milan_csr = CsrWindow(platform.request('milan_csr'))
            soc.bus.add_slave('milan_csr', soc.milan_csr.bus, region=SoCRegion(
                origin=milan_soc.MILAN_CSR_BASE, size=milan_soc.MILAN_CSR_SIZE, cached=False))
        soc.milan_mac = PhyBoundary(platform.request('phy'))
        builder = Builder(soc, output_dir=str(build_dir), compile_software=False, compile_gateware=False,
                          csr_csv=str(build_dir / 'csr.csv'))
        sim_config = SimConfig()
        sim_config.add_clocker('sys_clk', freq_hz=sys_hz)
        sim_config.add_clocker('milan_clk', freq_hz=milan_hz)
        builder.build(run=False, sim_config=sim_config)
    refuse_deviation(build_dir / 'csr.csv', flash_map)
    spec = {
        'sources': [str(Path(s[0]).resolve()) for s in soc.platform.sources],
        'includes': soc.platform.verilog_include_paths,
        'sys_hz': sys_hz, 'cpu_hz': cpu_hz, 'shape': shape, 'interfaces': n_if, 'glue': glue,
        'addresses': addresses, 'csr_base': milan_soc.MILAN_CSR_BASE, 'csr_size': milan_soc.MILAN_CSR_SIZE,
        'netlist': VexiiRiscv.netlist_name, 'memory_regions': cpu.soc_regions,
        'cpu_memory_regions': [list(r) for r in VexiiRiscv.memory_regions],
        'ctrl_plan': soc.ctrl_plan.summary(),
    }
    modes = [r[2] for r in spec['memory_regions'] if r[0] == addresses['flash']]
    if modes != ['r']:
        raise RuntimeError(f"the boot SoC is not the split placement's: its flash window's regions are {modes}, "
                           "not ['r'] (milan_soc.ctrl_uncached_flash)")
    (build_dir / 'soc.json').write_text(json.dumps(spec, indent=2) + '\n')
    return spec
