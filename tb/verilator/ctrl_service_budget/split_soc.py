# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The test-only split SoC: the shipping CPU, the image's block RAM and a driven mailbox.

The CPU is built by MilanSoC's own VexiiRiscv path: RV32IM, one hart, in
the split placement's clock domain (milan_soc.CTRL_CPU_CD, #665): the bus
clock, sys, 100 MHz, with no CPU clock of its own and no crossing. It has the
DMA port the shipping image has, and the split placement's instruction and
data caches (milan_soc.ctrl_cpu_args) unless a build selects a sweep point or
none. Its
firmware memory is milan_soc.add_ctrl_memory, the split placement's, built
from the linked image. The capture harness's product simulation
(tb/verilator/nvm_capture_cpu/soc.py) is imported read only, for its
simulated clocks and its path to the product sources.

The image ctrl_srp_image.py links is a size fixture whose mailbox address is
a placeholder (#665), ctrl_build.py's CTRL_MBX_BASE. Its saved-state flash
port is compiled against the split SoC's own map: the LiteSPI command master,
timer0 and the flash window where milan_soc.py's split export puts them,
generated from that export's csr.csv (build.flash_map, gen_flash_port.py).
This SoC puts each device where the image addresses it, reading the mailbox's
address from the fixture's sources and the others from the generated map,
never restating them; a SoC that runs the platform image instead, which
reaches the mailbox through its SoC's own map, puts it where the product SoC
does (platform_addresses). Its LiteSPI bank is the split SoC's layout, and the
build refuses a csr.csv of its own that places any register the port uses, or
the flash window, elsewhere than the split SoC's (map_deviations). The
mailbox is this harness's own instance of KL_mbx behind KL_mbx_wb, the
CtrlMailbox hookup with the receive and transmit streams, the link levels
and the grandmaster on pads the testbench drives. Every other KL_mbx port is
connected as CtrlMailbox connects it: the publication and the face block
(contract 2.2 to 2.4), one struct an interface on each port, by
milan_soc.ctrl_mailbox_face_ports, at the build's interface count, the outputs
connected and unread and the inputs held idle by name, with one difference: the
commit acknowledgement (fw_ack_p_i) pulses at the contract's bound,
FACE_ACK_CYCLES bus cycles after fw_send_o rises, the slowest datapath the
contract allows, so the measured CPU budget includes the longest commit wait.
The EDIT window is answered at its bound, every beat accepted (StimulusMailbox.slowest_edit), since
ADD and REMOVE_AUDIO_MAPPINGS commit each edit through it (#923); the other window answers and the face
events stay idle, so their requests time out as the fabric-less split SoC sees them. KL_mbx_wb
reaches KL_mbx through the split placement's record mover, milan_soc's own CtrlMailboxDma on the CPU's
DMA bus with KL_mbx_dma added on its own (add_mover; the product's sits in KL_chi_top, #1097, on the same
request path: run.py --glue product builds that one, chi_glue, and the README compares the two), its CSR
bank where the image addresses it
(ctrl_build.SPLIT_MBX_DMA_BASE); the host-port pads are KL_mbx's side, so
the testbench sees the mover's ring accesses and the CPU's alike. The flash keeps
LiteSPI's crossbar, memory-mapped reader and command master, in one CSR bank
as add_spi_flash builds it, and the serial device is the sibling
service-budget harness's native model (fw_service_budget/flash.hpp). Its PHY
boundary is staged as MilanSoC.add_spi_flash stages every SoC built from it
(milan_soc.stage_spi_phy, #814), so a flash-window read and a command-master
transfer pay the product's registered stage.
"""
from __future__ import annotations

import contextlib
import json
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CAPTURE = ROOT / 'tb/verilator/nvm_capture_cpu'
CSR_BANK_BYTES = 0x800
#: Where build.flash_map writes the flash port's map, under the build directory.
FLASH_MAP = Path('split-soc/flash-map')
sys.path.insert(0, str(CAPTURE))
import soc as capture_soc  # noqa: E402  the capture harness's simulation, read only
from migen import Cat, ClockSignal, Constant, If, Instance, ResetSignal, Signal  # noqa: E402
from litex.soc.interconnect.csr import CSRStorage  # noqa: E402
from litex.build.generic_platform import Pins, Subsignal  # noqa: E402
from litex.build.sim.config import SimConfig  # noqa: E402
from litex.gen import LiteXModule  # noqa: E402
from litex.soc.cores.cpu.vexiiriscv import VexiiRiscv  # noqa: E402
from litex.soc.integration.builder import Builder  # noqa: E402
from litex.soc.integration.soc import SoCRegion  # noqa: E402
from litex.soc.interconnect import stream, wishbone  # noqa: E402
from litex.tools.litex_sim import Platform  # noqa: E402
from litespi import LiteSPI  # noqa: E402
from litespi.common import spi_core2phy_layout, spi_phy2core_layout  # noqa: E402
from litespi.modules import N25Q128A13  # noqa: E402
from litespi.opcodes import SpiNorFlashOpCodes as SpiCodes  # noqa: E402

milan_soc = capture_soc.milan_soc


def fixture_addresses(flash_map: Path) -> dict[str, int]:
    """Where the image addresses each device: the mailbox at the fixture's placeholder, and the
    flash port's devices (the spiflash and timer0 CSR banks, the flash window) where the split
    SoC puts them, as gen_flash_port.py wrote them into flash_map."""
    sys.path.insert(0, str(ROOT / 'sw/firmware/ctrl/test'))
    sys.path.insert(0, str(ROOT / 'sw/firmware/gtest'))
    import ctrl_build
    found = {}
    for flag in ctrl_build.RV32_FLAGS:
        match = re.fullmatch(r'-DCTRL_MBX_BASE=(0x[0-9a-fA-F]+)u?', flag)
        if match:
            found['mailbox'] = int(match.group(1), 16)
    for flag in ctrl_build.SPLIT_RV32_FLAGS:
        match = re.fullmatch(r'-DCTRL_MBX_DMA_BASE=(0x[0-9a-fA-F]+)u?', flag)
        if match:
            found['mbx_dma'] = int(match.group(1), 16)
    port = json.loads((flash_map / 'flash_port.json').read_text())
    found.update(spiflash=port['banks']['spiflash'], timer0=port['banks']['timer0'],
                 flash=port['flash']['base'], flash_size=port['flash']['size'])
    if set(found) != {'mailbox', 'mbx_dma', 'spiflash', 'timer0', 'flash', 'flash_size'}:
        raise RuntimeError(f'device addresses incomplete: {sorted(found)}')
    return found


def platform_addresses(flash_map: Path) -> dict[str, int]:
    """fixture_addresses for a SoC that runs the platform image, which addresses every device through that SoC's
    own map (ctrl_plat_gen.py map): the mailbox where the product SoC and the control host interface contract put
    it, milan_soc.CTRL_MBX_BASE, since the map refuses a mailbox elsewhere (#1097, CHI-S03)."""
    return {**fixture_addresses(flash_map), 'mailbox': milan_soc.CTRL_MBX_BASE}


def map_deviations(csr_csv: str, flash_map: Path) -> list[str]:
    """Each register the flash port uses, and the flash window, that this SoC's csr.csv places
    elsewhere than the split SoC's map; empty when every one is where the image addresses it."""
    port = json.loads((flash_map / 'flash_port.json').read_text())
    rows = [line.split(',') for line in csr_csv.splitlines() if not line.startswith('#')]
    registers = {r[1]: int(r[2], 16) for r in rows if r[0] == 'csr_register'}
    windows = [(int(r[2], 16), int(r[3])) for r in rows if r[0] == 'memory_region' and r[1] == 'spiflash']
    out = [f'{name} is at {hex(registers[name]) if name in registers else "no address"}, the split SoC at {want:#x}'
           for name, want in port['registers'].items() if registers.get(name) != want]
    if windows != [(port['flash']['base'], port['flash']['size'])]:
        out.append(f"the flash window is {windows}, the split SoC's {port['flash']}")
    return out


def mailbox_sources(n_if: int, gen_dir: Path) -> list[Path]:
    """The shipping mailbox RTL; at two interfaces, its generator's variant package and top."""
    sources = [ROOT / name for name in milan_soc._CTRL_MAILBOX_SOURCES]
    if n_if == 1:
        return sources
    sys.path.insert(0, str(ROOT / 'sw/mailbox'))
    import gen_mailbox
    findings = gen_mailbox.write_variant(gen_mailbox.load(), n_if, gen_dir)
    if findings:
        raise RuntimeError(f'mailbox variant findings: {findings}')
    variant = {'KL_mbx_pkg.sv': gen_dir / 'KL_mbx_pkg.sv', 'KL_mbx.sv': gen_dir / 'KL_mbx.sv'}
    return [variant.get(path.name, path) for path in sources]


def power_of_two_cover(regions: list[tuple]) -> list[tuple]:
    """Each region at its power-of-two size, refused where a cover would reach another region.

    The CPU generator decodes a region whose size is not a power of two
    wrongly: for rom, 224 KiB at 0, it emits (address & 0xfffc8000) == 0,
    which leaves out every address with bit 15 set, so the first fetch at
    0x8000 or above takes an instruction access fault (cause 1). The split
    SoC now hands it each region as aligned power-of-two pieces
    (ctrl_memory.cpu_regions, #791), each its own cover, so CpuPatches
    'cover' holds the shipping list to this and refuses a list it would
    change instead of widening it.
    """
    covered = []
    for origin, size, mode, bus in regions:
        cover = 1 << (size - 1).bit_length()
        if origin % cover:
            raise RuntimeError(f'region at 0x{origin:08x} is not aligned to its cover')
        for other in regions:
            if other[0] != origin and origin <= other[0] < origin + cover:
                raise RuntimeError(f'the cover of 0x{origin:08x} reaches 0x{other[0]:08x}')
        covered.append((origin, cover, mode, bus))
    return covered


def widths(contract: object, n_if: int) -> dict[str, int]:
    """The host address, interface and channel widths KL_mbx_pkg derives."""
    return dict(addr=(contract.window_bytes // 4 - 1).bit_length(), interface=max(1, (n_if - 1).bit_length()),
                channel=max(1, (len(contract.channels) - 1).bit_length()))


def platform_for(contract: object, n_if: int) -> object:
    """The simulation platform: the clocks, the mailbox's datapath pads and the flash device's."""
    w = widths(contract, n_if)
    platform = Platform()
    platform.add_extension([('milan_clk', 0, Pins(1)), ('audio_clk', 0, Pins(1)),
                            ('audio_tdm_clk', 0, Pins(1)), ('sys_reset', 0, Pins(1))])
    mbx_fields = [('link_up', n_if), ('gm_change', n_if), ('gm_id', 64 * n_if), ('domain', 8 * n_if),
                  ('rx_valid', 1), ('rx_ready', 1), ('rx_data', 8), ('rx_last', 1), ('rx_if', w['interface']),
                  ('tx_valid', 1), ('tx_ready', 1), ('tx_data', 8), ('tx_last', 1), ('tx_if', w['interface']),
                  ('tx_ch', w['channel']), ('host_req', 1), ('host_we', 1), ('host_addr', w['addr']),
                  ('host_wdata', 32), ('host_ack', 1), ('host_rdata', 32), ('ms_tick', 1),
                  ('avb_chg', n_if), ('asp_chg', n_if), ('amap_wr', n_if)]
    flash_fields = [('cs', 1), ('tx_valid', 1), ('tx_ready', 1), ('tx_data', 32), ('tx_len', 6),
                    ('tx_width', 4), ('rx_valid', 1), ('rx_ready', 1), ('rx_data', 32)]
    platform.add_extension([('mbx', 0, *[Subsignal(n, Pins(width)) for n, width in mbx_fields]),
                            ('flash', 0, *[Subsignal(n, Pins(width)) for n, width in flash_fields])])
    return platform


class StimulusMailbox(LiteXModule):
    """CtrlMailbox's hookup of KL_mbx_wb, the record mover and KL_mbx, its datapath on the testbench's pads."""

    def __init__(self, pads: object, sys_clk_freq: int, contract: object, n_if: int, dma: object) -> None:
        self.bus = wishbone.Interface(data_width=32, adr_width=30)
        # NOW_MS's one-cycle pulse per millisecond of the bus clock, as CtrlMailbox.
        ms_div = int(sys_clk_freq) // 1000
        ms_cnt = Signal(max=ms_div)
        ms_tick = Signal()
        self.sync += If(ms_cnt == ms_div - 1, ms_cnt.eq(0), ms_tick.eq(1)).Else(
            ms_cnt.eq(ms_cnt + 1), ms_tick.eq(0))
        c, h = dma.cpu, dma.host
        self.comb += [pads.host_req.eq(h['req']), pads.host_we.eq(h['we']), pads.host_addr.eq(h['addr']),
                      pads.host_wdata.eq(h['wdata']), pads.host_ack.eq(h['ack']), pads.host_rdata.eq(h['rdata']),
                      pads.ms_tick.eq(ms_tick)]
        self.specials += Instance('KL_mbx_wb',
            i_clk_i=ClockSignal('sys'), i_rst_n=~ResetSignal('sys'),
            i_wb_cyc_i=self.bus.cyc, i_wb_stb_i=self.bus.stb, i_wb_we_i=self.bus.we,
            i_wb_adr_i=self.bus.adr, i_wb_dat_i=self.bus.dat_w, i_wb_sel_i=self.bus.sel,
            o_wb_ack_o=self.bus.ack, o_wb_dat_o=self.bus.dat_r, o_wb_err_o=self.bus.err,
            o_host_req_o=c['req'], o_host_we_o=c['we'], o_host_addr_o=c['addr'], o_host_wdata_o=c['wdata'],
            o_host_be_o=c['be'], i_host_ack_i=c['ack'], i_host_rdata_i=c['rdata'])
        face = face_ports(contract, n_if)
        face['i_fw_ack_p_i'] = self.slowest_ack(face['o_fw_send_o'], n_if, contract)
        face.update(self.slowest_edit(face, n_if, contract))
        face['i_evt_i'] = struct_in(contract, 'mbx_evt_sys_t', pad_events(pads, n_if), n_if)
        self.specials += Instance('KL_mbx',
            i_clk_i=ClockSignal('sys'), i_rst_n=~ResetSignal('sys'),
            i_host_req_i=h['req'], i_host_we_i=h['we'], i_host_addr_i=h['addr'], i_host_wdata_i=h['wdata'],
            i_host_be_i=h['be'], o_host_ack_o=h['ack'], o_host_rdata_o=h['rdata'], o_irq_o=Signal(),
            i_ms_tick_p_i=ms_tick,
            i_rx_valid_i=pads.rx_valid, o_rx_ready_o=pads.rx_ready, i_rx_data_i=pads.rx_data,
            i_rx_last_i=pads.rx_last, i_rx_if_i=pads.rx_if,
            o_tx_valid_o=pads.tx_valid, i_tx_ready_i=pads.tx_ready, o_tx_data_o=pads.tx_data,
            o_tx_last_o=pads.tx_last, o_tx_if_o=pads.tx_if, o_tx_ch_o=pads.tx_ch,
            **face)

    def slowest_ack(self, send: Signal, n_if: int, contract: object) -> Signal:
        """The slowest datapath contract 2.3 allows: each interface's commit acknowledged by a
        one-cycle fw_ack_p_i pulse face_ack_cycles(contract) bus cycles after its fw_send_o
        rises (#665). The harness measures a CPU budget, so each commit waits as long as the
        contract lets it. This, the EDIT window's answers (slowest_edit) and the events on the pads (EVENT_PADS) are the
        face inputs not held idle as CtrlMailbox holds them."""
        bound = face_ack_cycles(contract)
        ack = Signal(n_if)
        for i in range(n_if):
            waited = Signal(max=bound + 1)
            self.sync += If(~send[i], waited.eq(0)).Elif(waited != bound, waited.eq(waited + 1))
            self.comb += ack[i].eq(send[i] & (waited == bound))
        return ack

    def slowest_edit(self, face: dict, n_if: int, contract: object) -> dict[str, object]:
        """The EDIT window at the slowest datapath contract 2.3 allows, every beat accepted (#923): each interface's
        open request answered by a one-cycle pulse with its tag and the verdict 1, wait_cycles - 1 bus cycles after it
        opened, the last cycle KL_mbx's window takes an answer. ADD and REMOVE_AUDIO_MAPPINGS commit each accepted
        edit to the datapath's map store through it (aecp_face.c), so each edit's record is measured with the longest
        wait the contract allows for each of its beats. CTR, AMAP and GSI stay idle."""
        window = next(w for w in contract.face_windows if w.name == 'EDIT')
        request = struct_out(contract, 'mbx_edit_sys_req_t', face['o_edit_req_o'], n_if)
        req = request['req']
        pulse = Signal(n_if)
        last = window.wait_cycles - 1
        for i in range(n_if):
            waited = Signal(max=window.wait_cycles)
            self.sync += If(~req[i], waited.eq(0)).Elif(waited != last, waited.eq(waited + 1))
            self.comb += pulse[i].eq(req[i] & (waited == last))
        answer = {'ans_p': per_interface(pulse, n_if), 'tag': request['tag'], 'data': [Constant(1, 64)] * n_if}
        return {'i_edit_ans_i': struct_in(contract, 'mbx_edit_sys_ans_t', answer, n_if)}


def struct_out(contract: object, kind: str, port: Signal, n_if: int) -> dict[str, list]:
    """A KL_mbx output of struct type `kind`, cut by the generator's own layout: each field's bits, one entry an
    interface (interface 0 in the port's low bits, a struct's first field in its high ones)."""
    import mailbox_types
    fields = mailbox_types.widths(contract)[kind]
    size = sum(bits for _, bits in fields)
    if len(port) != n_if * size:
        raise RuntimeError(f'{kind}: a port of {len(port)} bits for {n_if} interface(s) of {size}')
    cut, top = {}, size
    for name, bits in fields:
        top -= bits
        cut[name] = [port[i * size + top:i * size + top + bits] for i in range(n_if)]
    return cut


def per_interface(vector: Signal, n_if: int) -> list:
    """`vector` cut into one value an interface, interface 0 in its low bits."""
    bits = len(vector) // n_if
    return [vector[i * bits:(i + 1) * bits] for i in range(n_if)]


def struct_in(contract: object, kind: str, values: dict[str, list], n_if: int) -> Cat:
    """The value of a KL_mbx input of struct type `kind`: `values` gives a field one value an interface, and a field
    it does not name is held 0. It is one expression on the port, so a constant field is no block of its own: a block
    of constants alone runs on no event in the simulation (#923)."""
    import mailbox_types
    fields = mailbox_types.widths(contract)[kind]
    if unknown := set(values) - {name for name, _ in fields}:
        raise RuntimeError(f'{kind} has no field {sorted(unknown)}')
    for name, bits in fields:
        if name in values and [len(value) for value in values[name]] != [bits] * n_if:
            raise RuntimeError(f'{kind}.{name}: {[len(value) for value in values[name]]} bits for {n_if} '
                               f'interface(s) of {bits}')
    return Cat(*(values[name][i] if name in values else Constant(0, bits)
                 for i in range(n_if) for name, bits in reversed(fields)))


#: The events the testbench drives, each field of mbx_evt_sys_t from a pad of the mbx resource: the link level and the
#: grandmaster, and the datapath's three coalesced changes (sim_main.cpp, `datapath`; mailbox.yaml event types 6 to 8:
#: GET_AVB_INFO's and AS_PATH's change an interface, and the live map's write). CtrlMailbox without a datapath holds
#: them idle; the harness pulses a change only where a group asks (#894: their sinks' cost).
EVENT_PADS = {'link_up': 'link_up', 'gm_change_p': 'gm_change', 'gm_id': 'gm_id', 'gptp_domain': 'domain',
              'avb_chg_p': 'avb_chg', 'asp_chg_p': 'asp_chg', 'amap_wr_p': 'amap_wr'}

#: KL_mbx's inputs from the datapath (contract 2.3), each held idle by name as CtrlMailbox holds it: the commit
#: acknowledgement, the four windows' answers and the events. The StimulusMailbox then drives the acknowledgement,
#: the EDIT window's answers and the events of EVENT_PADS (StimulusMailbox.slowest_ack, slowest_edit).
FACE_IDLE_INPUTS = dict(i_fw_ack_p_i=0, i_ctr_ans_i=0, i_amap_ans_i=0, i_edit_ans_i=0, i_gsi_ans_i=0, i_evt_i=0)


def pad_events(pads: object, n_if: int) -> dict[str, list]:
    """The fields of the event port the testbench's pads drive (EVENT_PADS)."""
    return {field: per_interface(getattr(pads, pad), n_if) for field, pad in EVENT_PADS.items()}


def face_ports(contract: object, n_if: int) -> dict[str, object]:
    """KL_mbx's ports toward the datapath (contract 2.2 to 2.4) as CtrlMailbox connects them, at n_if interfaces:
    every output a named Signal of its generated width, left unread (ctrl_mailbox_face_ports),
    and every input held idle by name, refused unless exactly the inputs CtrlMailbox holds idle."""
    from mailbox_model import with_interfaces
    ports = milan_soc.ctrl_mailbox_face_ports(with_interfaces(contract, n_if))
    held = {name: value for name, value in ports.items() if name.startswith('i_')}
    if held != FACE_IDLE_INPUTS:
        raise RuntimeError('the face inputs differ from those CtrlMailbox holds idle: '
                           f'{sorted(set(held.items()) ^ set(FACE_IDLE_INPUTS.items()))}')
    return {**ports, **FACE_IDLE_INPUTS}


def face_ack_cycles(contract: object) -> int:
    """The contract's bound on a commit's acknowledgement, in clk_i cycles: the generated
    constant FACE_ACK_CYCLES (MBX_FACE_ACK_CYCLES in mbx_contract.h and KL_mbx_pkg.sv)."""
    from mailbox_model import constants
    return {c.name: c.value for c in constants(contract)}['FACE_ACK_CYCLES']


class _CommitBench(LiteXModule):
    """KL_mbx's commit rule (fw_busy_r, KL_mbx.sv face_commit) around slowest_ack: a commit
    raises fw_send_o and its acknowledgement drops it. A commit while it is raised is refused
    (KL_mbx's face_refused_w), and the stimulus never makes one."""

    def __init__(self, n_if: int, contract: object) -> None:
        self.go = Signal(n_if)
        self.send = Signal(n_if)
        self.ack = StimulusMailbox.slowest_ack(self, self.send, n_if, contract)
        for i in range(n_if):
            self.sync += If(self.ack[i], self.send[i].eq(0)).Elif(self.go[i], self.send[i].eq(1))


def ack_deviations(contract: object, n_if: int = 2) -> list[str]:
    """How the SoC's commit acknowledgement departs from the contract's bound: its bound is
    not the firmware's MBX_FACE_ACK_CYCLES, or, simulated against KL_mbx's commit rule with
    back-to-back commits on interface 0 and an overlapping one on interface 1, a commit is
    not acknowledged by exactly one pulse bound cycles after fw_send_o rises, or fw_send_o
    does not fall the cycle after it. Empty when it holds."""
    from migen.sim import run_simulation
    bound = face_ack_cycles(contract)
    header = (ROOT / 'sw/firmware/ctrl/mbx/mbx_contract.h').read_text()
    firmware = int(re.search(r'^#define MBX_FACE_ACK_CYCLES (\d+)u$', header, re.M).group(1))
    out = [] if bound == firmware else [f'the bound is {bound}, the firmware waits {firmware}']
    bench = _CommitBench(n_if, contract)
    trace = []
    # Interface 0 commits at cycle 1, then twice more, each as soon as the previous one is
    # acknowledged and fw_send_o has fallen; interface 1 commits once, during interface 0's wait.
    plans = {0: [1, 'next', 'next'], 1: [bound // 2]}
    acked = dict.fromkeys(plans, False)

    def stimulus() -> Iterator:
        """Each cycle: record fw_send_o and fw_ack_p_i, then make the commits the plans call for."""
        for cycle in range(4 * bound + 16):
            send, ack = (yield bench.send), (yield bench.ack)
            trace.append((send, ack))
            go = 0
            for i, plan in plans.items():
                acked[i] |= bool(ack >> i & 1)
                if plan and (plan[0] == cycle or (plan[0] == 'next' and acked[i] and not send >> i & 1)):
                    go |= 1 << i
                    acked[i] = False
                    plan.pop(0)
            yield bench.go.eq(go)
            yield
    run_simulation(bench, stimulus())
    for i, plan in plans.items():
        if plan:
            out.append(f'interface {i}: {len(plan)} commits never made (no acknowledgement)')
        bits = [(s >> i & 1, a >> i & 1) for s, a in trace]
        rises = [c for c in range(1, len(bits)) if bits[c][0] and not bits[c - 1][0]]
        acks = [c for c, (_, a) in enumerate(bits) if a]
        falls = [c for c in range(1, len(bits)) if bits[c - 1][0] and not bits[c][0]]
        if acks != [r + bound for r in rises] or falls != [a + 1 for a in acks] or not rises:
            out.append(f'interface {i}: fw_send_o rises at {rises}, fw_ack_p_i at {acks}, '
                       f'falls at {falls}, bound {bound}')
    return out


class FlashBoundary(LiteXModule):
    """The LiteSPI PHY's endpoint on pads; the native model is the serial device.

    It holds the generic PHY's two CSRs, its clock divisor and SPI mode, so the
    spiflash bank is laid out as the split SoC's; the native model's byte timing
    reads neither."""

    def __init__(self, pads: object, module: object, divisor: int) -> None:
        self.flash = module
        self.sink = stream.Endpoint(spi_core2phy_layout)
        self.source = stream.Endpoint(spi_phy2core_layout)
        self.clk_divisor = CSRStorage(len(self.sink.clk_div), reset=divisor)
        self.mode = CSRStorage(2, reset=0)
        self.cs = Signal()
        self.dummy_bits = Signal(8)
        self.comb += [pads.cs.eq(self.cs), pads.tx_valid.eq(self.sink.valid),
                      self.sink.ready.eq(pads.tx_ready), pads.tx_data.eq(self.sink.data),
                      pads.tx_len.eq(self.sink.len), pads.tx_width.eq(self.sink.width),
                      self.source.valid.eq(pads.rx_valid), pads.rx_ready.eq(self.source.ready),
                      self.source.data.eq(pads.rx_data)]


#: The mailbox hookups add_devices builds: the harness's own (StimulusMailbox) and the product's (chi_glue).
GLUES = ('discrete', 'product')


def add_devices(soc: object, platform: object, addresses: dict[str, int], contract: object, n_if: int,
                glue: str = 'discrete') -> None:
    """The mailbox and its record mover where the fixture addresses them; the flash and timer0 in the
    split SoC's banks and window. The flash is add_spi_flash's (milan_soc.py: mode 1x, 12.5 MHz, with its
    command master) with the native model as its PHY. The AECP REBOOT's reset port is the split SoC's own
    (milan_soc.add_ctrl_reboot, #871), its level left to the testbench's SoC to observe.

    `glue` 'discrete' is StimulusMailbox, the harness's hookup; 'product' is the soft-core SoC's own
    control host interface window (chi_glue.add_mailbox), its CSR block's interrupt held 0."""
    if glue not in GLUES:
        raise RuntimeError(f'unknown mailbox glue {glue!r}; the glues are {GLUES}')
    csr_base = soc.mem_map['csr']
    loc, rest = divmod(addresses['mbx_dma'] - csr_base, CSR_BANK_BYTES)
    if rest or loc != soc.csr.n_locs - 3:
        raise RuntimeError('fixture record mover is not the CSR bank milan_soc.add_ctrl_mailbox pins (n_locs - 3)')
    if glue == 'product':
        import chi_glue
        chi_glue.add_mailbox(soc, platform, addresses, contract, n_if, Constant(0, 1))
    else:
        dma = milan_soc.add_ctrl_mailbox_dma(soc, widths(contract, n_if)['addr'], loc)
        dma.add_mover()
        soc.ctrl_mbx = StimulusMailbox(platform.request('mbx'), soc.sys_clk_freq, contract, n_if, dma)
        soc.bus.add_slave('ctrl_mbx', soc.ctrl_mbx.bus, region=SoCRegion(
            origin=addresses['mailbox'], size=contract.window_bytes, cached=False))
    module = N25Q128A13(SpiCodes.READ_1_1_1_FAST)
    if module.total_size != addresses['flash_size']:
        raise RuntimeError("the split SoC's flash window size differs from the shipping part")
    for name in ('spiflash', 'timer0'):
        if (addresses[name] - csr_base) % CSR_BANK_BYTES:
            raise RuntimeError(f"the split SoC's {name} bank is not at a CSR bank boundary")
    divisor = -(-int(soc.sys_clk_freq) // int(12.5e6))
    phy = milan_soc.stage_spi_phy(FlashBoundary(platform.request('flash'), module, divisor + divisor % 2))
    spiflash = LiteSPI(phy, mmap_endianness=soc.cpu.endianness, with_master=True)
    spiflash.add_module(name='phy', module=phy)
    soc.csr.add('spiflash', n=(addresses['spiflash'] - csr_base) // CSR_BANK_BYTES)
    soc.add_module(name='spiflash', module=spiflash)
    soc.bus.add_slave(name='spiflash', slave=spiflash.bus, strip_origin=True, region=SoCRegion(
        origin=addresses['flash'], size=module.total_size, mode=spiflash.bus.mode + 'x'))
    soc.csr.add('timer0', n=(addresses['timer0'] - csr_base) // CSR_BANK_BYTES)
    soc.add_timer('timer0')
    milan_soc.add_ctrl_reboot(soc)


def fetch_l1_geometry(fetch_l1: str) -> tuple[int, int] | None:
    """The instruction cache a build's CPU has, as milan_soc.ctrl_cpu_args takes it.

    'split' is the split placement's own (milan_soc.CTRL_FETCH_L1); 'none' is
    the cacheless CPU the all-fabric placement keeps; SETSxWAYS is a test-only
    sweep point of the same generator option.
    """
    if fetch_l1 == 'split':
        return milan_soc.CTRL_FETCH_L1
    if fetch_l1 == 'none':
        return None
    match = re.fullmatch(r'([1-9]\d*)x([1-9]\d*)', fetch_l1)
    if not match or int(match.group(1)) & (int(match.group(1)) - 1):
        raise RuntimeError(f'fetch L1 {fetch_l1!r} is not split, none or SETSxWAYS with power-of-two sets')
    return int(match.group(1)), int(match.group(2))


class CpuPatches:
    """MilanSoC's VexiiRiscv path as shipped, with the DMA port and the selected region set.

    'cover' hands the generator the shipping split's region list
    (milan_soc.exact_cpu_decode: each region as ctrl_memory.cpu_regions
    splits it, #791) and refuses one that is not its own power-of-two cover.
    'as-built' builds the SoC as it was before that hookup
    (milan_soc.exact_cpu_decode left out, whose refusals would stop it), so
    the generator is handed the SoC's whole regions, the single-mask decode
    of #791, as a control. Either records the SoC's own whole regions, before
    any split.
    """

    def __init__(self, cpu_regions: str) -> None:
        if cpu_regions not in ('cover', 'as-built'):
            raise RuntimeError(f'unknown cpu_regions {cpu_regions}')
        self.cpu_regions = cpu_regions
        self.soc_regions: list[list] = []
        self.args_read = VexiiRiscv.args_read
        self.netlist_name = VexiiRiscv.generate_netlist_name
        self.split = milan_soc.ctrl_memory.cpu_regions

    def shipping_args_read(self, args: object) -> None:
        """The shipping image's CPU has the DMA port (with_dma = with_milan); keep it, idle."""
        args.with_dma = True
        self.args_read(args)

    def split_regions(self, regions: list[tuple]) -> list[tuple]:
        """Record the SoC's own regions and split them as the shipping SoC does ('as-built' has no hookup)."""
        self.soc_regions[:] = [list(r) for r in regions]
        return self.split(regions)

    def generate_netlist_name(self) -> None:
        """Name the netlist from the regions split_regions gave; under 'cover' each is its own cover. Under
        'as-built' they are the SoC's own, recorded here."""
        if self.cpu_regions == 'as-built':
            self.soc_regions[:] = [list(r) for r in VexiiRiscv.memory_regions]
        elif power_of_two_cover(VexiiRiscv.memory_regions) != VexiiRiscv.memory_regions:
            raise RuntimeError(f'the split SoC hands the CPU generator a region it decodes inexactly (#791): '
                               f'{VexiiRiscv.memory_regions}')
        self.netlist_name()

    def applied(self) -> contextlib.ExitStack:
        """The patches, as one context."""
        stack = contextlib.ExitStack()
        stack.enter_context(patch.object(milan_soc, '_CRG', capture_soc.SimClocks))
        stack.enter_context(patch.object(VexiiRiscv, 'args_read', staticmethod(self.shipping_args_read)))
        stack.enter_context(patch.object(VexiiRiscv, 'generate_netlist_name',
                                         staticmethod(self.generate_netlist_name)))
        stack.enter_context(patch.object(milan_soc.ctrl_memory, 'cpu_regions', self.split_regions))
        if self.cpu_regions == 'as-built':
            stack.enter_context(patch.object(milan_soc, 'exact_cpu_decode', lambda cpu: None))
        return stack


def ledgered_plan(name: str | None) -> contextlib.AbstractContextManager:
    """add_ctrl_memory's plan held to the named ledgered point's tiles (ctrl_memory.LEDGERED), which
    refuses any image that is not that point, in place of the entry the SoC build names by the image's
    symbols (ctrl_memory.own_point, #923); None keeps the SoC build's plan. build.build holds build()
    under it, named by build.ledgered_point."""
    if name is None:
        return contextlib.nullcontext()
    plan = milan_soc.ctrl_memory.plan
    return patch.object(milan_soc.ctrl_memory, 'plan',
                        lambda image, ledgered=None, **kw: plan(image, ledgered=name, **kw))


def build(build_dir: Path, shape: str, elf: Path, n_if: int, core: object) -> dict:
    """Export the test SoC's Verilog and return the native build's inputs.

    core is the selection (build.Core). Its cpu_regions 'cover' gives the CPU
    generator the shipping split's regions, each its own power-of-two cover
    (#791); 'as-built' gives it the SoC's regions without that split, which
    reproduces the generator's single-mask rom decode (a control). Its
    fetch_l1 selects the CPU's instruction cache (fetch_l1_geometry). Its
    cpu_cd is the split CPU's clock domain, MilanSoC's ctrl_cpu_cd, None for
    the split placement's own (milan_soc.CTRL_CPU_CD, sys): MilanSoC refuses
    any other, the Milan clock among them (#665, owner decision 2026-10-30).
    The CPU's clock, cpu_hz, is the one MilanSoC derives from that domain
    (cpu_clk_freq), never the point's milan_clk_hz, which is the datapath's
    and is recorded only as milan_hz.
    """
    addresses = (platform_addresses if core.glue == 'product' else fixture_addresses)(build_dir / FLASH_MAP)
    cfg = capture_soc.eb.load_config(str(ROOT / 'configs' / (shape + '.yaml')))
    clocks, params = cfg['constraints'], cfg['soc']
    contract = milan_soc.ctrl_mailbox_contract()
    deviations = ack_deviations(contract)
    if deviations:
        raise RuntimeError(f'the commit acknowledgement is not at the contract bound: {deviations}')
    platform = platform_for(contract, n_if)
    cpu_regions, fetch_l1 = core.cpu_regions, core.fetch_l1
    cpu = CpuPatches(cpu_regions)
    geometry = fetch_l1_geometry(fetch_l1)
    scala_args = [*params['scala_args'], *filter(None, [milan_soc.ctrl_cpu_args(geometry)])]
    sys_hz, milan_hz = clocks['sys_clk_hz'], clocks['milan_clk_hz']
    cpu_cd = milan_soc.CTRL_CPU_CD if core.cpu_cd is None else core.cpu_cd
    with cpu.applied():
        soc = milan_soc.MilanSoC(
            platform, sys_hz, xlen=params['xlen'], cpu_count=params['cpu_count'], cpu=params['cpu'],
            board='ax7101', with_milan=False, with_mac=False, with_dram=False, with_spiflash=False,
            flashboot=clocks['flashboot'], milan_clk_freq=milan_hz, ctrl_cpu_cd=cpu_cd,
            l2_bytes=clocks['l2_bytes'], extra_scala_args=scala_args, uart_name='sim',
            uart_baudrate=clocks['uart_baudrate'],
            integrated_rom_size=0, integrated_sram_size=0, integrated_main_ram_size=0, with_timer=False)
        if hasattr(soc.cpu, 'cpu_clk'):
            raise RuntimeError(f'the split CPU has a clock of its own beside {soc.cpu_cd}: it runs on the bus clock')
        milan_soc.add_ctrl_memory(soc, elf)
        for path in mailbox_sources(n_if, build_dir / 'mbx-variant'):
            platform.add_source(str(path))
        add_devices(soc, platform, addresses, contract, n_if, glue=core.glue)
        if not core.xip:
            milan_soc.ctrl_uncached_flash(soc)
        builder = Builder(soc, output_dir=str(build_dir), compile_software=False, compile_gateware=False,
                          csr_csv=str(build_dir / 'csr.csv'))
        sim_config = SimConfig()
        sim_config.add_clocker('sys_clk', freq_hz=sys_hz)
        sim_config.add_clocker('milan_clk', freq_hz=milan_hz)
        builder.build(run=False, sim_config=sim_config)
    deviations = map_deviations((build_dir / 'csr.csv').read_text(), build_dir / FLASH_MAP)
    if deviations:
        raise RuntimeError(f"the test SoC does not place the flash port's devices as the split SoC does: {deviations}")
    spec = {
        'sources': [str(Path(s[0]).resolve()) for s in soc.platform.sources],
        'includes': soc.platform.verilog_include_paths,
        'sys_hz': sys_hz, 'cpu_cd': soc.cpu_cd, 'cpu_hz': soc.cpu_clk_freq, 'milan_hz': milan_hz,
        'shape': shape, 'interfaces': n_if, 'glue': core.glue,
        'addresses': addresses, 'window_bytes': contract.window_bytes,
        'netlist': VexiiRiscv.netlist_name,
        'vexii_soc_args': {k: str(v) for k, v in sorted(vars(VexiiRiscv.soc_args).items())},
        'vexii_args': VexiiRiscv.vexii_args,
        'memory_regions': cpu.soc_regions,
        'cpu_regions': cpu_regions,
        'cpu_memory_regions': [list(r) for r in VexiiRiscv.memory_regions],
        'fetch_l1': fetch_l1, 'fetch_l1_geometry': list(geometry) if geometry else None,
        'ctrl_plan': soc.ctrl_plan.summary(),
    }
    (build_dir / 'soc.json').write_text(json.dumps(spec, indent=2) + '\n')
    return spec
