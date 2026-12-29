# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The wire-timing harness's CPU half (#665, #868): the CPU budget harness's split SoC, its mailbox host port on pads.

The CPU, its firmware memory and the flash are the CPU budget harness's
(tb/verilator/ctrl_service_budget/split_soc.py, imported read only), and so
are the CSR window's and the UART's pads, which the split boot simulation adds
(tb/verilator/ctrl_split_boot/boot_soc.py, imported read only):

  - the shipping VexiiRiscv with the split placement's instruction and data
    caches, in the split placement's clock domain (milan_soc.CTRL_CPU_CD), the
    shape's 100 MHz bus clock, with no crossing;
  - milan_soc.add_ctrl_memory built from the linked platform image;
  - LiteSPI and timer0 where F1's port addresses them, the flash device the
    testbench's native model, its window uncached and not executable, as the
    product's (milan_soc.ctrl_uncached_flash);
  - the mailbox at the product SoC's address (split_soc.platform_addresses),
    which the platform image requires;
  - the Milan CSR window and the UART, their buses on pads;
  - the PHY's MDIO pair and link-status word (boot_soc.PhyBoundary, #919), so
    ctrl_plat_gen.py binds the image's PHY poll as in the product (#1268).

One part differs: the mailbox. The CPU budget harness builds KL_mbx inside the
SoC, its datapath side on the testbench's pads. Here the SoC holds only
KL_mbx_wb, CtrlMailbox's Wishbone adapter, and the split placement's record
mover behind it (KL_mbx_dma, on the CPU's DMA bus), whose host port is on
pads. The testbench hands every access to the split placement's own top
(tb/verilator/milan_dp/tb_split_top.sv), whose KL_mbx reaches the
CTRL_SPLIT_P = 1 datapath through KL_mbx_cdc. So the mailbox, its crossing
and the datapath are the split top's, built by milan_dp's split recipe, and
the CPU reaches them only through the mover's host port and the CSR window.

The testbench is the PHY on those pins, and gives the datapath's interface 0
the link and speed the firmware publishes in the link-status word, as the
product's MilanMAC does. The poll's time is so in every figure (#1268).

At two interfaces (#868) the mailbox RTL is the contract generator's variant
(split_soc.mailbox_sources), the one milan_dp's split recipe builds the split
top's KL_mbx from, so KL_mbx_wb and KL_mbx agree on the window; wire_build.py
refuses the build when the two variants' files differ.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'tb/verilator/ctrl_service_budget'))
sys.path.insert(0, str(ROOT / 'tb/verilator/ctrl_split_boot'))
import boot_soc  # noqa: E402  the split boot simulation's SoC, read only
import split_soc  # noqa: E402  the CPU budget harness's SoC, read only
from migen import ClockSignal, Instance, ResetSignal, Signal  # noqa: E402
from litex.build.generic_platform import Pins, Subsignal  # noqa: E402
from litex.build.sim.config import SimConfig  # noqa: E402
from litex.gen import LiteXModule  # noqa: E402
from litex.soc.cores.cpu.vexiiriscv import VexiiRiscv  # noqa: E402
from litex.soc.integration.builder import Builder  # noqa: E402
from litex.soc.integration.soc import SoCRegion  # noqa: E402
from litex.soc.interconnect import wishbone  # noqa: E402
from unittest.mock import patch  # noqa: E402

milan_soc = split_soc.milan_soc
capture_soc = split_soc.capture_soc


def host_pads(addr_w: int) -> list:
    """The mover's host port on the testbench's pads: the request, and the answer the split top gives."""
    fields = (('req', 1), ('we', 1), ('addr', addr_w), ('wdata', 32), ('be', 4), ('ack', 1), ('rdata', 32))
    return [('mbx_host', 0, *[Subsignal(n, Pins(w)) for n, w in fields])]


class HostPortMailbox(LiteXModule):
    """CtrlMailbox's KL_mbx_wb and the record mover with no KL_mbx behind them: the mover's host port is on pads,
    answered by the split top.

    Its constructor takes split_soc.StimulusMailbox's arguments, so split_soc.add_devices places it where the
    image addresses the mailbox; the datapath-side pads that harness drives are left unused."""

    pads = None   # the mbx_host resource, set by build() before add_devices runs

    def __init__(self, _unused_pads: object, _sys_clk_freq: int, _contract: object, _n_if: int, dma: object) -> None:
        pads, c, h = HostPortMailbox.pads, dma.cpu, dma.host
        self.comb += [pads.req.eq(h['req']), pads.we.eq(h['we']), pads.addr.eq(h['addr']), pads.be.eq(h['be']),
                      pads.wdata.eq(h['wdata']), h['ack'].eq(pads.ack), h['rdata'].eq(pads.rdata)]
        self.bus = wishbone.Interface(data_width=32, adr_width=30)
        self.specials += Instance('KL_mbx_wb',
            i_clk_i=ClockSignal('sys'), i_rst_n=~ResetSignal('sys'),
            i_wb_cyc_i=self.bus.cyc, i_wb_stb_i=self.bus.stb, i_wb_we_i=self.bus.we,
            i_wb_adr_i=self.bus.adr, i_wb_dat_i=self.bus.dat_w, i_wb_sel_i=self.bus.sel,
            o_wb_ack_o=self.bus.ack, o_wb_dat_o=self.bus.dat_r, o_wb_err_o=self.bus.err,
            o_host_req_o=c['req'], o_host_we_o=c['we'], o_host_addr_o=c['addr'], o_host_wdata_o=c['wdata'],
            o_host_be_o=c['be'], i_host_ack_i=c['ack'], i_host_rdata_i=c['rdata'])


def build(build_dir: Path, shape: str, elf: Path, n_if: int, flash_map: Path, ledger: str | None = None) -> dict:
    """Export the CPU half's Verilog and csr.csv; return the native build's inputs. `ledger` names the point's
    ledgered memory plan (wire_build.LEDGERED), or None."""
    addresses = split_soc.platform_addresses(flash_map)
    cfg = capture_soc.eb.load_config(str(ROOT / 'configs' / (shape + '.yaml')))
    clocks, params = cfg['constraints'], cfg['soc']
    contract = milan_soc.ctrl_mailbox_contract()
    platform = split_soc.platform_for(contract, n_if)
    addr_w = split_soc.widths(contract, n_if)['addr']
    platform.add_extension([('milan_csr', 0, *[Subsignal(n, Pins(w)) for n, w in boot_soc.CSR_FIELDS])])
    platform.add_extension([('phy', 0, *[Subsignal(n, Pins(w)) for n, w in boot_soc.PHY_FIELDS])])
    platform.add_extension(host_pads(addr_w))
    HostPortMailbox.pads = platform.request('mbx_host')
    cpu = split_soc.CpuPatches('cover')
    geometry = split_soc.fetch_l1_geometry('split')
    scala_args = [*params['scala_args'], *filter(None, [milan_soc.ctrl_cpu_args(geometry)])]
    sys_hz, milan_hz = clocks['sys_clk_hz'], clocks['milan_clk_hz']
    with cpu.applied(), patch.object(split_soc, 'StimulusMailbox', HostPortMailbox), split_soc.ledgered_plan(ledger):
        soc = milan_soc.MilanSoC(
            platform, sys_hz, xlen=params['xlen'], cpu_count=params['cpu_count'], cpu=params['cpu'],
            board='ax7101', with_milan=False, with_mac=False, with_dram=False, with_spiflash=False,
            flashboot=clocks['flashboot'], milan_clk_freq=milan_hz, ctrl_cpu_cd=milan_soc.CTRL_CPU_CD,
            l2_bytes=clocks['l2_bytes'], extra_scala_args=scala_args, uart_name='sim',
            uart_baudrate=clocks['uart_baudrate'],
            integrated_rom_size=0, integrated_sram_size=0, integrated_main_ram_size=0, with_timer=False)
        if hasattr(soc.cpu, 'cpu_clk') or soc.cpu_clk_freq != sys_hz:
            raise RuntimeError(f'the split CPU does not run on the bus clock (domain {soc.cpu_cd})')
        milan_soc.add_ctrl_memory(soc, elf)
        mailbox = split_soc.mailbox_sources(n_if, build_dir / 'mbx-variant')
        for path in mailbox:
            platform.add_source(str(path))
        split_soc.add_devices(soc, platform, addresses, contract, n_if)
        milan_soc.ctrl_uncached_flash(soc)
        soc.milan_csr = boot_soc.CsrWindow(platform.request('milan_csr'))
        soc.bus.add_slave('milan_csr', soc.milan_csr.bus, region=SoCRegion(
            origin=milan_soc.MILAN_CSR_BASE, size=milan_soc.MILAN_CSR_SIZE, cached=False))
        soc.milan_mac = boot_soc.PhyBoundary(platform.request('phy'))
        builder = Builder(soc, output_dir=str(build_dir), compile_software=False, compile_gateware=False,
                          csr_csv=str(build_dir / 'csr.csv'))
        sim_config = SimConfig()
        sim_config.add_clocker('sys_clk', freq_hz=sys_hz)
        sim_config.add_clocker('milan_clk', freq_hz=milan_hz)
        builder.build(run=False, sim_config=sim_config)
    boot_soc.refuse_deviation(build_dir / 'csr.csv', flash_map)
    spec = {
        'sources': [str(Path(s[0]).resolve()) for s in soc.platform.sources],
        'includes': soc.platform.verilog_include_paths,
        'sys_hz': sys_hz, 'cpu_hz': soc.cpu_clk_freq, 'shape': shape, 'interfaces': n_if,
        'addresses': addresses, 'csr_base': milan_soc.MILAN_CSR_BASE, 'csr_size': milan_soc.MILAN_CSR_SIZE,
        'host_addr_bits': addr_w, 'window_bytes': contract.window_bytes,
        'netlist': VexiiRiscv.netlist_name, 'memory_regions': cpu.soc_regions,
        'cpu_memory_regions': [list(r) for r in VexiiRiscv.memory_regions],
        'fetch_l1_geometry': list(geometry) if geometry else None,
        'ctrl_plan': soc.ctrl_plan.summary(), 'ledger': ledger,
        'mailbox_sources': [str(path) for path in mailbox],
        # the checkout's modules this export ran on, which wire_build.py records for its reuse guard (#868)
        'generator_modules': sorted({str(Path(m.__file__).resolve()) for m in list(sys.modules.values())
                                     if getattr(m, '__file__', None) and ROOT in Path(m.__file__).resolve().parents}),
    }
    modes = [r[2] for r in spec['memory_regions'] if r[0] == addresses['flash']]
    if modes != ['r']:
        raise RuntimeError(f"the CPU half is not the split placement's: its flash window's regions are {modes}, "
                           "not ['r'] (milan_soc.ctrl_uncached_flash)")
    (build_dir / 'soc.json').write_text(json.dumps(spec, indent=2) + '\n')
    return spec


if __name__ == '__main__':
    print(json.dumps(build(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), int(sys.argv[4]),
                           Path(sys.argv[5]), None if sys.argv[6] == '-' else sys.argv[6])))
