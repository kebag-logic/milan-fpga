# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The memory test's CPU decode arm (#791): the region pieces the split CPU's generator is handed, and the hookup.

test_ctrl_memory.py runs `arms` and `export_check`, which print and record each graded fact as its own `check`
does, and its mutants include MUTANTS, whose targets are PROPERTIES. The arm grades:

  - ctrl_memory.decode_pieces gives rom and sram as 128, 64 and 32 KiB at their origins. It gives every
    region of up to SWEEP units at every origin below SWEEP as aligned power-of-two pieces that are exactly
    the region, as few as a search over every aligned split finds (`fewest`);
  - cpu_regions hands the split SoC's list over as those pieces, each in its row's mode and on its bus;
  - milan_soc.exact_cpu_decode, on a stand-in VexiiRiscv that finalizes as LiteX's does, hands the CPU's
    naming step the pieces, before the name. It refuses one whose finalize never names its netlist, and
    leaves a CPU that is not a VexiiRiscv as it is;
  - it also refuses each SHAPES finalize a re-pinned LiteX could have that leaves the generator a region list
    other than the pieces the naming step hashed: collected again after naming, kept on the instance (under
    the name the generator reads today or another), or changed in place after naming. Each is refused with
    the refusal that names the cached netlist for removal. And it refuses a naming step whose pieces are not
    aligned powers of two;
  - milan_soc.connect_fetch_rom_port, where has_fetch_rom_port allows it, hands the generator rom's origin and size
    and connects the memory's three signals (#1409). The option changes the name that LiteX gives the netlist, so a
    cached netlist without the port is never taken for one with it. A CPU without an instruction cache or with a
    clock of its own keeps its fetches on the bus, and rom has no second port;
  - with that port every bank of rom has one write that never happens, in the Verilog that the board's toolchain
    reads: without it synthesis builds the bank once for each of its two read ports;
  - with that port `plan` builds and counts rom in whole RAMB36. A ledgered point may plan what the rounding costs
    its image, 0 or 0.5, past its entry, and no other image may. Without the port nothing is rounded;
  - `export_check`: the split export through milan_soc.main() hands the generator rom and sram as their
    pieces, and every row it hands it is an aligned power of two.

Every call looks `ctrl_memory` and `milan_soc` up when it runs, so a mutant rebinding one is graded.
"""

from __future__ import annotations

import re
import types
from typing import Any
from unittest.mock import patch

from migen import ClockDomain

import ctrl_memory
import milan_soc

#: rom and sram as the CPU generator is handed them: 128, 64 and 32 KiB at each origin.
PIECES = {"rom": ((0x0000_0000, 0x2_0000), (0x0002_0000, 0x1_0000), (0x0003_0000, 0x8000)),
          "sram": ((0x1000_0000, 0x2_0000), (0x1002_0000, 0x1_0000), (0x1003_0000, 0x8000))}
#: The split SoC's region list as LiteX collects it (#878's image), and as the generator must be handed it.
SPLIT_ROWS = [(0x0000_0000, 0x3_8000, "rxc", "p"), (0x1000_0000, 0x3_8000, "rwxc", "p"),
              (0x0100_0000, 0x100_0000, "rxc", "p"), (0x9000_0000, 0x1_0000, "rw", "p"),
              (0x9010_0000, 0x8000, "rw", "p"), (0xF000_0000, 0x1_0000, "rw", "p")]
SPLIT_PIECES = [*[(o, s, "rxc", "p") for o, s in PIECES["rom"]], *[(o, s, "rwxc", "p") for o, s in PIECES["sram"]],
                *SPLIT_ROWS[2:]]
#: The units the sweep runs over: every origin below it, every size up to it.
SWEEP = 64
#: What the mutants below target, beside test_ctrl_memory.py's own properties.
PROPERTIES = {
    "decode pieces": "decode_pieces gives a region as aligned power-of-two pieces, exactly the region (#791)",
    "exact decode": "the split CPU's generator is handed each region's pieces before it names its netlist (#791)",
    "decode guard": "a split CPU whose finalize never names its netlist is refused (#791)",
    "region list guard": "a split CPU whose generator may read a region list other than the naming step's "
                         "aligned power-of-two pieces is refused (#791)",
    "fetch port": "the split CPU's instruction cache reads rom through the memory's fetch port, and the netlist's "
                  "name says so (#1409)",
    "one memory": "with the fetch port every rom bank has one write, enabled by a kept register that stays 0",
    "whole RAMB36": "with the fetch port rom is built and counted in whole RAMB36, and only then",
}
#: The split CPU's arguments before the fetch port is added, and the option that must follow them.
CACHED_ARGS, FETCH_OPTION = "--xlen=32 --fetch-l1 --fetch-l1-sets=128", "--fetch-rom-port=0,229376"
_HANDED = ("VexiiRiscv.memory_regions = ctrl_memory.cpu_regions(VexiiRiscv.memory_regions)\n"
           "        named.append(list(VexiiRiscv.memory_regions))\n        VexiiRiscv.generate_netlist_name()")
#: test_ctrl_memory.Mutant rows: name, target, owner, attribute, old, new, arm.
MUTANTS = (
    ("pieces unaligned", "decode pieces", "ctrl_memory", "decode_pieces",
     "piece = min(fits, origin & -origin) if origin else fits", "piece = fits", "decode"),
    ("the last piece dropped", "decode pieces", "ctrl_memory", "decode_pieces", "return tuple(pieces)",
     "return tuple(pieces[:-1])", "decode"),
    ("regions handed whole", "exact decode", "ctrl_memory", "cpu_regions",
     "for start, piece in decode_pieces(origin, size)]", "for start, piece in ((origin, size),)]", "decode"),
    ("pieces handed after the name", "exact decode", "milan_soc", "exact_cpu_decode", _HANDED,
     "VexiiRiscv.generate_netlist_name()\n        VexiiRiscv.memory_regions = "
     "ctrl_memory.cpu_regions(VexiiRiscv.memory_regions)\n        named.append(list(VexiiRiscv.memory_regions))",
     "decode"),
    ("naming guard off", "decode guard", "milan_soc", "exact_cpu_decode", "if not named:", "if False:", "decode"),
    ("decode hookup removed", "exact decode", "milan_soc", "add_ctrl_memory", "exact_cpu_decode(soc.cpu)", "None",
     "soc"),
    ("region list check off", "region list guard", "milan_soc", "exact_cpu_decode", "if stray or not all(",
     "if not all(", "decode"),
    ("unaligned pieces let through", "region list guard", "milan_soc", "exact_cpu_decode",
     "size & (size - 1) == 0 and origin % size == 0", "True", "decode"),
    ("the pieces themselves refused", "region list guard", "milan_soc", "exact_cpu_decode", "if rows != pieces)",
     "if True)", "decode"),
    ("the instance not searched", "region list guard", "milan_soc", "cpu_region_lists",
     ', ("the instance", cpu)]', "]", "decode"),
    ("the classes not searched", "region list guard", "milan_soc", "cpu_region_lists",
     "*((owner.__name__, owner) for owner in type(cpu).__mro__), ", "", "decode"),
    ("the named list not copied", "region list guard", "milan_soc", "exact_cpu_decode",
     "named.append(list(VexiiRiscv.memory_regions))", "named.append(VexiiRiscv.memory_regions)", "decode"),
    ("fetch port not among the arguments", "fetch port", "milan_soc", "connect_fetch_rom_port",
     "VexiiRiscv.vexii_args += f\"", "_ = f\"", "decode"),
    ("fetch port's error left open", "fetch port", "milan_soc", "connect_fetch_rom_port",
     ",\n                          i_fetch_rom_error=rom.fetch_error", "", "decode"),
    ("fetch port on a CPU with its own clock", "fetch port", "milan_soc", "has_fetch_rom_port",
     'not hasattr(cpu, "cpu_clk")', "True", "decode"),
    ("fetch port on a CPU without the cache", "fetch port", "milan_soc", "has_fetch_rom_port",
     '"--fetch-l1" in VexiiRiscv.vexii_args.split()', "True", "decode"),
    ("the fetch port built for every CPU", "fetch port", "milan_soc", "CtrlMemory",
     "if fetch_port:", "if words is not None:", "decode"),
    ("a rom bank whose fetch port has no write", "one memory", "milan_soc", "CtrlMemory",
     "bank_words[n] = self.fetch_data.eq(port.dat_r)",
     "bank_words[n] = self.fetch_data.eq(port.dat_r); port.we = port.we if n else None", "decode"),
    ("the enable of the rom banks' write a constant", "one memory", "milan_soc", "CtrlMemory",
     "port.we.eq(never_written)", "port.we.eq(0)", "decode"),
    ("the enable of the rom banks' write not kept", "one memory", "milan_soc", "CtrlMemory",
     ', attr={"keep"}', "", "decode"),
    ("the count without the fetch port's rounding", "whole RAMB36", "ctrl_memory", "plan",
     "rom_banks = whole", "pass", "decode"),
    ("rom rounded without the fetch port", "whole RAMB36", "ctrl_memory", "plan", "if fetch_port:", "if True:",
     "decode"),
    ("the port's half tile refused at a ledgered entry", "whole RAMB36", "ctrl_memory", "plan",
     "allowed += (sum(whole)", "_ = (sum(whole)", "decode"),
    ("half a tile allowed to a ledgered image that the rounding costs nothing", "whole RAMB36", "ctrl_memory", "plan",
     "allowed += (sum(whole) - sum(rom_banks)) / TILE_BYTES", "allowed += 0.5", "decode"),
    ("the port's half tile allowed past 56", "whole RAMB36", "ctrl_memory", "plan",
     "if ledgered is not None:\n            allowed +=", "if True:\n            allowed +=", "decode"),
    ("the SoC build plans rom without the rounding", "whole RAMB36", "milan_soc", "add_ctrl_memory",
     "fetch_port=fetch_port)", "fetch_port=False)", "soc"),
)
#: The finalize shapes a re-pinned LiteX could have that each leave the generator a list other than the pieces.
SHAPES = ("re-collected after naming", "kept on the instance", "kept on the instance under another name",
          "re-collected in place after naming", "a row appended in place after naming")
#: The aligned row the last SHAPES row appends to the class's list after naming.
APPENDED = (0x2000_0000, 0x1000, "rw", "p")


def check(problems: list[str], ok: bool, what: str) -> None:
    """Record one graded fact, as test_ctrl_memory.check does."""
    print(f"  [{'ok  ' if ok else 'FAIL'}] {what}")
    if not ok:
        problems.append(what)


def fewest(origin: int, size: int) -> int:
    """The fewest aligned power-of-two pieces [origin, origin + size) splits into, by searching every split."""
    best = [0] + [size + 1] * size          # best[n]: the fewest for the first n units
    for at in range(size):
        piece = 1
        while at + piece <= size:
            if (origin + at) % piece == 0:
                best[at + piece] = min(best[at + piece], best[at] + 1)
            piece *= 2
    return best[size]


def exact(origin: int, size: int, pieces: tuple[tuple[int, int], ...]) -> str | None:
    """Why `pieces` is not [origin, origin + size) as aligned power-of-two pieces, in order; None when it is."""
    at = origin
    for start, piece in pieces:
        if start != at or piece <= 0 or piece & (piece - 1) or start % piece:
            return f"(0x{start:x}, 0x{piece:x}) is not an aligned power of two at 0x{at:x}"
        at += piece
    return None if at == origin + size else f"the pieces end at 0x{at:x}, the region at 0x{origin + size:x}"


def standin(shape: str = "pinned") -> Any:
    """A VexiiRiscv that finalizes as LiteX's does at the pin: collect the split SoC's rows, then name the
    netlist from them through its own naming step. Or, for "never names", never name it; for a SHAPES row,
    name it and leave the generator another list: the whole rows collected again after naming, or kept on
    the instance as `memory_regions` (which the instance reads before its class) or as `generator_regions`;
    or, in place in the list the naming step left on the class, the whole rows put back (cleared, then
    extended) or the aligned APPENDED row added."""
    from litex.soc.cores.cpu.vexiiriscv import VexiiRiscv

    class StandIn(VexiiRiscv):
        """No LiteX construction: only the finalize that the decode hookup wraps."""

        def __init__(self) -> None:
            """Skip LiteX's construction: nothing the hookup wraps reads a platform."""

        def do_finalize(self) -> None:
            """LiteX's order: the region list, then the naming step, then the shape's own list if it has one."""
            VexiiRiscv.memory_regions = list(SPLIT_ROWS)
            if shape == "kept on the instance":
                self.memory_regions = list(SPLIT_ROWS)
            if shape == "kept on the instance under another name":
                self.generator_regions = list(SPLIT_ROWS)
            if shape != "never names":
                self.generate_netlist_name()
            if shape == "re-collected after naming":
                VexiiRiscv.memory_regions = list(SPLIT_ROWS)
            if shape == "re-collected in place after naming":
                VexiiRiscv.memory_regions.clear()
                VexiiRiscv.memory_regions.extend(SPLIT_ROWS)
            if shape == "a row appended in place after naming":
                VexiiRiscv.memory_regions.append(APPENDED)
    return StandIn()


def finalized(cpu: Any) -> tuple[list[list[tuple]], str | None]:
    """The lists the class's naming step saw while `cpu` finalized after the hookup, and any refusal."""
    from litex.soc.cores.cpu.vexiiriscv import VexiiRiscv
    seen: list[list[tuple]] = []
    with patch.object(VexiiRiscv, "generate_netlist_name", staticmethod(
            lambda: seen.append(list(VexiiRiscv.memory_regions)))), \
            patch.object(VexiiRiscv, "memory_regions", [], create=True):
        milan_soc.exact_cpu_decode(cpu)
        try:
            cpu.do_finalize()
        except RuntimeError as exc:
            return seen, str(exc)
    return seen, None


def arms(problems: list[str]) -> None:
    """decode_pieces, cpu_regions and the hookup that hands the split CPU's generator the pieces."""
    got = {r.name: ctrl_memory.decode_pieces(r.origin, r.size) for r in (ctrl_memory.ROM, ctrl_memory.RAM)}
    check(problems, got == PIECES, f"decode_pieces gives rom and sram as 128, 64 and 32 KiB at their origins ({got})")
    wrong = []
    for origin in range(SWEEP):
        for size in range(1, SWEEP + 1):
            pieces = ctrl_memory.decode_pieces(origin, size)
            why = exact(origin, size, pieces) or (None if len(pieces) == fewest(origin, size) else
                                                  f"{len(pieces)} pieces, {fewest(origin, size)} suffice")
            if why:
                wrong.append(f"[{origin}, {origin + size}): {why}")
    check(problems, not wrong, f"decode_pieces gives every region of up to {SWEEP} units at every origin below "
                               f"{SWEEP} as aligned power-of-two pieces, exactly the region and as few as any split "
                               f"({len(wrong)} wrong; first: {wrong[:1]})")
    rows = ctrl_memory.cpu_regions(list(SPLIT_ROWS))
    check(problems, rows == SPLIT_PIECES,
          f"cpu_regions hands the split SoC's list over as rom's and sram's pieces, each in its row's mode and on "
          f"its bus, and every aligned power-of-two row as itself ({rows})")
    seen, refusal = finalized(standin())
    check(problems, seen == [SPLIT_PIECES] and refusal is None,
          f"exact_cpu_decode hands the CPU's naming step the pieces, before it names the netlist ({seen}, {refusal})")
    seen, refusal = finalized(standin("never names"))
    check(problems, seen == [] and refusal is not None and "no longer names it through generate_netlist_name" in
          refusal and "#791" in refusal, f"exact_cpu_decode refuses a CPU whose finalize never names its netlist "
                                         f"({refusal})")
    for shape in SHAPES:
        seen, refusal = finalized(standin(shape))
        held = refusal is not None and all(words in refusal for words in (
            "region list other than the pieces", "remove it from the generator's cache", "#791"))
        check(problems, seen == [SPLIT_PIECES] and held,
              f"exact_cpu_decode refuses a CPU whose generator may read the whole rows after naming: {shape} "
              f"({refusal})")
    with patch.object(ctrl_memory, "cpu_regions", list):
        seen, refusal = finalized(standin())
    check(problems, seen == [SPLIT_ROWS] and refusal is not None and "not aligned powers of two" in refusal,
          f"exact_cpu_decode refuses a CPU whose naming step's list is not aligned powers of two ({refusal})")
    other = types.SimpleNamespace()
    milan_soc.exact_cpu_decode(other)
    check(problems, vars(other) == {},
          f"exact_cpu_decode leaves a CPU that is not a VexiiRiscv as it is ({vars(other)})")
    fetch_port_arms(problems)
    one_memory_arms(problems)
    rounding_arms(problems)


def fetch_port(args: str, own_clock: bool = False) -> tuple[str, dict[str, object], bool]:
    """What the hookup adds to a CPU with these arguments: to the arguments, to the instance's ports, and whether LiteX
    then names the netlist otherwise."""
    from litex.soc.cores.cpu.vexiiriscv import VexiiRiscv
    cpu, rom = standin(), types.SimpleNamespace(fetch_address="address", fetch_data="data", fetch_error="error")
    cpu.cpu_params = {}
    if own_clock:
        cpu.cpu_clk = "clock"
    with patch.multiple(VexiiRiscv, vexii_args=args, memory_regions=[], netlist_name=None, create=True,
                        soc_args=types.SimpleNamespace(), reset_address=0):
        VexiiRiscv.generate_netlist_name()
        before = VexiiRiscv.netlist_name
        if milan_soc.has_fetch_rom_port(cpu):
            milan_soc.connect_fetch_rom_port(cpu, rom)
        VexiiRiscv.generate_netlist_name()
        return VexiiRiscv.vexii_args.removeprefix(args).strip(), cpu.cpu_params, VexiiRiscv.netlist_name != before


def fetch_port_arms(problems: list[str]) -> None:
    """The hookup of the instruction cache's read port on rom (#1409)."""
    got = fetch_port(CACHED_ARGS)
    wired = {"o_fetch_rom_address": "address", "i_fetch_rom_data": "data", "i_fetch_rom_error": "error"}
    check(problems, got == (FETCH_OPTION, wired, True),
          f"the split CPU's generator is handed rom's fetch port, the instance its three signals, and the netlist "
          f"another name ({got})")
    for what, left in (("without an instruction cache", fetch_port("--xlen=32")),
                       ("with a clock of its own", fetch_port(CACHED_ARGS, own_clock=True))):
        check(problems, left == ("", {}, False), f"a CPU {what} keeps its fetches on the bus ({left})")
    memories = [milan_soc.CtrlMemory(ctrl_memory.ROM, (4096,), [0], port) for port in (False, True)]
    ports = [(len(memory.bank0.mem.ports), hasattr(memory, "fetch_address")) for memory in memories]
    check(problems, ports == [(1, False), (2, True)],
          f"rom has the port only for a CPU that reads through it ({ports})")


def write_findings(verilog: str, bank_count: int) -> list[str]:
    """What keeps a bank of rom from being one memory with two read ports for synthesis: each must have exactly one
    write, of 0, and its enable must be a register that synthesis keeps and that nothing sets."""
    found = []
    if not re.search(r'\(\* dont_touch = "true" \*\)\s*reg\s+rom_never_written = 1\'d0;', verilog):
        found.append("no kept register")
    values = re.findall(r"\brom_never_written\s*<?=\s*([^;]+);", verilog)
    if values != ["1'd0", "1'd0"]:     # its start value and its next value
        found.append(f"the register's values are {values}")
    banks = re.findall(r"^reg \[31:0\] (rom_bank\d+)\[", verilog, re.M)
    if len(banks) != bank_count:
        found.append(f"{len(banks)} banks, not {bank_count}")
    for bank in banks:
        writes = re.findall(rf"(?:if \((\w+)\)\s*)?\b{bank}\[\w+\]\s*<=\s*(\w+);", verilog)
        sources = [re.findall(rf"^assign {name} = (.+);", verilog, re.M) for write in writes for name in write]
        if sources != [["rom_never_written"], ["1'd0"]]:
            found.append(f"{bank} is written {len(writes)} times, enable and data from {sources}")
    return found


def rom_verilog(banks: tuple[int, ...]) -> str:
    """rom alone with its fetch port, as the board's toolchain is given it."""
    from litex.build.xilinx.vivado import XilinxVivadoToolchain
    from litex.gen.fhdl import verilog
    memory = milan_soc.CtrlMemory(ctrl_memory.ROM, banks, [0] * (sum(banks) // 4), fetch_port=True)
    memory.cd_sys = ClockDomain()
    pins = {memory.cd_sys.clk, memory.cd_sys.rst, memory.fetch_address, memory.fetch_data, memory.fetch_error}
    return verilog.convert(memory, ios=pins, attr_translate=XilinxVivadoToolchain.attr_translate).main_source


def one_memory_arms(problems: list[str]) -> None:
    """Three banks of rom, the last one a single RAMB36."""
    found = write_findings(rom_verilog((16_384, 8_192, 4_096)), 3)
    check(problems, not found, f"each of three rom banks has one write, which a kept register holds off ({found})")


def planned(rom: int, ram: int, point: str | None = None, fetch_port: bool = False) -> tuple[object, ...]:
    """What `plan` gives an image of `rom` and `ram` granules, with the symbols of a ledgered point: rom's banks, the
    tiles and the point's entry, or the rule that refuses it."""
    size, origin = ctrl_memory.GRANULE_BYTES, ctrl_memory.RAM.origin
    sections = (ctrl_memory.Section(".text", 0, 0, rom * size, True, False),
                ctrl_memory.Section(".bss", origin, origin, ram * size, False, True))
    symbols = {} if point is None else {name: (0, held) for name, held in ctrl_memory.LEDGERED[point].symbols}
    image = ctrl_memory.Image(0, sections, symbols, ((0, bytes(rom * size)),))
    try:
        plan = ctrl_memory.plan(image, ledgered=point, fetch_port=fetch_port)
    except ctrl_memory.Refusal as exc:
        return (exc.rule,)
    return plan.rom_banks, plan.tiles, plan.summary().get("ledgered_tiles")


def rounding_arms(problems: list[str]) -> None:
    """rom in whole RAMB36 with the fetch port, the granules of the target platform's image among the cases."""
    product, large = "platform-8x8-one-interface", (131_072, 16_384)
    for what, case, without, with_port in (
            ("rom of 7 granules", (7, 2), ((8192, 4096, 2048), 4.5, None), ((16_384,), 5.0, None)),
            ("rom of 6 granules", (6, 2), ((8192, 4096), 4.0, None), ((8192, 4096), 4.0, None)),
            ("56.0 RAMB36 with a 2 KiB rom bank", (7, 105), ((8192, 4096, 2048), 56.0, None), ("budget",)),
            ("the product image at its entry", (73, 50, product),
             ((*large, 2048), 61.5, 61.5), ((*large, 4096), 62.0, 61.5)),
            ("the product image half a tile past its entry", (73, 51, product), ("budget",), ("budget",)),
            ("that image without a 2 KiB rom bank", (72, 51, product), (large, 61.5, 61.5), (large, 61.5, 61.5)),
            ("that image half a tile past its entry", (72, 52, product), ("budget",), ("budget",))):
        got = planned(*case), planned(*case, fetch_port=True)
        check(problems, got == (without, with_port), f"{what}, planned without and with the fetch port ({got})")


def generator_rows() -> list[list[object]]:
    """The region list the last finalized VexiiRiscv handed its generator, in a milan_soc.main() child."""
    from litex.soc.cores.cpu.vexiiriscv import VexiiRiscv
    return [list(r) for r in getattr(VexiiRiscv, "memory_regions", [])]


def export_check(problems: list[str], result: dict[str, Any], rom_banks: int) -> None:
    """The split export hands the generator rom and sram as their pieces, and only aligned powers of two. Each of its
    rom banks is one memory."""
    found = write_findings(result["verilog"][0].read_text(), rom_banks)
    check(problems, not found, f"each of the split export's {rom_banks} rom banks has one write, which a kept register "
                               f"holds off ({found})")
    rows = [tuple(r) for r in result.get("cpu_regions", [])]
    want = {r.name: [(o, s, mode, "p") for o, s in ctrl_memory.decode_pieces(r.origin, r.size)]
            for r, mode in ((ctrl_memory.ROM, "rxc"), (ctrl_memory.RAM, "rwxc"))}
    got = {r.name: [row for row in rows if r.holds(row[0], row[0] + row[1])]
           for r in (ctrl_memory.ROM, ctrl_memory.RAM)}
    check(problems, got == want and all(s & (s - 1) == 0 and o % s == 0 for o, s, *_ in rows),
          f"the split export hands the CPU generator rom and sram as their decode pieces, and every row it hands "
          f"it is an aligned power of two (#791) ({rows})")
