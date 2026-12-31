# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""layer_plants.py - the hardware abstraction layer's planted controls (#1098), in the boundary gate's list.

Each writes one defect into a copy of the firmware, compiles the file it is in with the warnings the images are built
with, and must be refused by the words it names (ctrl_plants.py says how a control runs). One group for each thing
ctrl_layer.py holds:

  RULES     a row for each kind of file each place may not read, and for each of the other five rules;
  FORMS     the spellings of an include a reader of lines misses and the compiler does not, one row each;
  BACK_ENDS a second back end's directory: a wrong one refused, a right one passing.
"""
from __future__ import annotations

from ctrl_plants import PY, Plant

#: The headers a build has beside the firmware: the SoC's, the bus map, a shape's, and one that is nobody's.
BESIDE = (("generated/soc.h", "#define CONFIG_CLOCK_FREQUENCY 100000000\n"),
          ("generated/csr.h", "#define CSR_UART_BASE 0xf0000000\n"),
          ("ctrl_plat_map_gen.h", "#define CTRL_PLAT_UART_RXTX 0xf0001000u\n"),
          ("adp_entity_gen.h", "#define ADP_SHAPE 1\n"),
          ("nobody.h", "#define NOBODY 1\n"))
#: The files the defects are written into, and the line each follows: above the layer, in it, and in the back end.
ABOVE, ABOVE_LINE = "plat/ctrl_plat_csr.c", '#include "ctrl_plat_io.h"\n'
HAL, HAL_LINE = "hal/ctrl_plat_io.h", "#include <stdint.h>\n"
PORT, PORT_LINE = "plat/litex_vexii/ctrl_plat_mmio.c", '#include "../../hal/ctrl_plat_io.h"\n'
#: The SoC header, as each form of an include names it, and what a reader of it is refused in.
SOC = "<generated/soc.h>"
SOC_READ = f"layer: ctrl/{ABOVE} reads generated/soc.h: an SoC header"


def compiled(*sources: str, extra: str = "", before: str = "") -> str:
    """A planted builder: each source of the copy's ctrl tree compiled as an image's is, on the host's compiler, with
    `extra` arguments (Python expressions, each with its comma) and the Python lines `before` it."""
    return PY + before + "".join(
        'cc("gcc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic", "-I" + NVM, *INC, '
        '*("-I" + CTRL + d for d in ("/plat", "/hal", "/plat/litex_vexii")), "-I" + WORK, '
        f'"-DCTRL_MBX_BASE=0u", {extra}"-c", {source}, "-o", "planted{at}.o")\n'
        for at, source in enumerate(f'CTRL + "/{name}"' if not name.startswith("WORK") else name for name in sources))


def reads(name: str, file: str, line: str, needle: str, extra: str = "", before: str = "") -> Plant:
    """A control: `line` written after the anchor of one of the three files, which is then compiled (the layer's
    header through the file above it)."""
    anchor = {ABOVE: ABOVE_LINE, HAL: HAL_LINE, PORT: PORT_LINE}[file]
    return Plant(f"layer: {name}", "ctrl", file, anchor, f"{anchor}{line}\n", needle,
                 run=compiled(ABOVE if file == HAL else file, extra=extra, before=before), beside=BESIDE)


def form(name: str, line: str, extra: str = "", before: str = "") -> Plant:
    """A control: the SoC header read above the layer, in one spelling."""
    return reads(f"an include {name}", ABOVE, line, SOC_READ, extra, before)


#: One row for each kind of file a place may not read, then one for each other rule.
RULES = (
    reads("above, an SoC header", ABOVE, '#include "generated/soc.h"', SOC_READ),
    reads("above, the bus map", ABOVE, '#include "ctrl_plat_map_gen.h"',
          f"ctrl/{ABOVE} reads ctrl_plat_map_gen.h: the SoC's bus map"),
    reads("above, a port header", ABOVE, '#include "litex_vexii/ctrl_plat_cpu_port.h"',
          f"ctrl/{ABOVE} reads ctrl/plat/litex_vexii/ctrl_plat_cpu_port.h: a port header"),
    reads("above, the store's back end", ABOVE, '#include "plat/nvm_flash_litespi.h"',
          f"ctrl/{ABOVE} reads ctrl_nvm/plat/nvm_flash_litespi.h: a back end's header"),
    reads("above, the host's model", ABOVE, '#include "mbx_model.h"',
          f"ctrl/{ABOVE} reads ctrl/host/mbx_model.h: the tests' equipment"),
    reads("above, a test's header by a path", ABOVE, '#include "../test/mmio_window.h"',
          f"ctrl/{ABOVE} reads ctrl/test/mmio_window.h: the tests' equipment"),
    reads("above, a header of nobody's", ABOVE, '#include "nobody.h"', f"ctrl/{ABOVE} reads nobody.h: no header of"),
    reads("above, a header of the host's outside the C standard's list", ABOVE, "#include <unistd.h>",
          f"ctrl/{ABOVE} reads unistd.h: no header of"),
    reads("in the layer, an SoC header", HAL, f"#include {SOC}", f"ctrl/{HAL} reads generated/soc.h: an SoC header"),
    reads("in the layer, the driver above it", HAL, '#include "../mbx/mbx.h"',
          f"ctrl/{HAL} reads ctrl/mbx/mbx.h: a header above the layer"),
    reads("in the layer, a protocol core", HAL, '#include "acmp.h"',
          f"ctrl/{HAL} reads acmp.h: a header of a protocol"),
    reads("in the layer, a shape", HAL, '#include "adp_entity_gen.h"', f"ctrl/{HAL} reads adp_entity_gen.h: a shape"),
    reads("in a port, a protocol core", PORT, '#include "acmp.h"', f"ctrl/{PORT} reads acmp.h: a header of a protocol"),
    reads("in a port, the loop", PORT, '#include "ctrl_loop.h"',
          f"ctrl/{PORT} reads ctrl/loop/ctrl_loop.h: a header above the layer"),
    reads("in a port, a shape", PORT, '#include "adp_entity_gen.h"', f"ctrl/{PORT} reads adp_entity_gen.h: a shape"),
    reads("in a port, the bus map", PORT, '#include "ctrl_plat_map_gen.h"',
          f"ctrl/{PORT} reads ctrl_plat_map_gen.h: the SoC's bus map"),
    reads("in a port, the store's back end", PORT, '#include "plat/nvm_flash_litespi.h"',
          f"ctrl/{PORT} reads ctrl_nvm/plat/nvm_flash_litespi.h: a back end's header"),
    reads("in a port, the tests' equipment", PORT, '#include "mbx_model.h"',
          f"ctrl/{PORT} reads ctrl/host/mbx_model.h: the tests' equipment"),
    reads("in a port, a header of nobody's", PORT, '#include "nobody.h"', f"ctrl/{PORT} reads nobody.h: no header of"),
    Plant("layer: in the store's port, the store", "nvm", "plat/nvm_flash_litespi.h", '#include "../nvm_flash.h"\n',
          '#include "../nvm_flash.h"\n#include "../nvm_state.h"\n',
          "ctrl_nvm/plat/nvm_flash_litespi.h reads ctrl_nvm/nvm_state.h: a header above the layer",
          run=compiled('WORK + "/port.c"'), beside=(*BESIDE, ("port.c", '#include "plat/nvm_flash_litespi.h"\n'))),
    # a header the compile has met before, through a door: its guard keeps the second include out of the record
    Plant("layer: above, an SoC header the clock's port header has read before", "ctrl", ABOVE, ABOVE_LINE,
          f'{ABOVE_LINE}#include "ctrl_plat_cpu.h"\n#include {SOC}\n',
          f"ctrl/{ABOVE} asks for generated/soc.h: an SoC header", run=compiled(ABOVE),
          beside=(("generated/soc.h", "#ifndef SOC_H\n#define SOC_H\n#define CONFIG_CLOCK_FREQUENCY 100000000\n"
                                      "#endif\n"), *BESIDE[1:])),
    reads("the build forces the bus map into a file above", ABOVE, "",
          f"ctrl/{ABOVE} is made to read ctrl_plat_map_gen.h first", '"-include", "ctrl_plat_map_gen.h", '),
    reads("the build forces the bus map into a port", PORT, "",
          f"ctrl/{PORT} is made to read ctrl_plat_map_gen.h first", '"-include", "ctrl_plat_map_gen.h", '),
    Plant("layer: the clock's port header brings a second SoC header", "ctrl",
          "plat/litex_vexii/ctrl_plat_cpu_port.h", f"#include {SOC}\n", f"#include {SOC}\n#include <generated/csr.h>\n",
          "ctrl/hal/ctrl_plat_cpu.h reads generated/csr.h through ctrl_plat_cpu_port.h, which is no door",
          run=compiled('WORK + "/clock.c"'),
          beside=(*BESIDE, ("clock.c", '#include "ctrl_plat_cpu.h"\nint clock_probe;\n'))),
    Plant("layer: a file no build compiles", "ctrl", "+plat/orphan.h", "", "#define ORPHAN 1\n",
          "ctrl/plat/orphan.h is read by no recorded compile"),
    Plant("layer: a header on the unread list asks for an SoC header", "ctrl", "chi/chi_contract.h",
          "#define CHI_CONTRACT_H\n", f"#define CHI_CONTRACT_H\n#include {SOC}\n",
          "ctrl/chi/chi_contract.h is read by no recorded compile"),
    Plant("layer: the assembler reads a file", "ctrl", "+plat/extra.S", "", '.include "nobody.inc"\n',
          "ctrl/plat/extra.S has the assembler read a file", run=compiled("plat/extra.S"),
          beside=(*BESIDE, ("nobody.inc", ""))),
)

#: The spellings of an include, each reading the SoC header above the layer; then a port's, in angle brackets.
FORMS = (
    form("by a digraph", f"%:include {SOC}"),
    form("by a trigraph", f"??=include {SOC}", '"-Wno-trigraphs", '),
    form("by a macro", f"#define SOC_HEADER {SOC}\n#include SOC_HEADER"),
    form("split inside its word", f"#inc\\\nlude {SOC}"),
    form("split after its number sign", f"#\\\ninclude {SOC}"),
    form("with a comment after its number sign", f"#/* */include {SOC}"),
    form("by an absolute path", '#include "@WORK@/generated/soc.h"', before=(
        f'from pathlib import Path\nat = Path(CTRL, "{ABOVE}")\n'
        'at.write_text(at.read_text(encoding="utf-8").replace("@WORK@", WORK), encoding="utf-8")\n')),
    reads("a port reads a protocol core in angle brackets", PORT, "#include <acmp.h>",
          f"ctrl/{PORT} reads acmp.h: a header of a protocol"),
    reads("a port reads the loop in angle brackets", PORT, "#include <ctrl_loop.h>",
          f"ctrl/{PORT} reads ctrl/loop/ctrl_loop.h: a header above the layer"),
)

#: A second back end's directory, and its own port header, which its files may read.
OTHER = "plat/other_arm"
OWN_HEADER = (f"+{OTHER}/ctrl_plat_uart_port.h", "", "#define OTHER_UART 1\n")
BACK_ENDS = (
    Plant("layer: a second back end's port reads a protocol core", "ctrl", f"+{OTHER}/port.c", "",
          '#include "acmp.h"\nint other_port;\n', f"ctrl/{OTHER}/port.c reads acmp.h: a header of a protocol",
          run=compiled(f"{OTHER}/port.c"), beside=BESIDE),
    Plant("layer: a second back end reads the first one's port header", "ctrl", f"+{OTHER}/port.c", "",
          '#include "../litex_vexii/ctrl_plat_cpu_port.h"\nint other_port;\n',
          f"ctrl/{OTHER}/port.c reads ctrl/plat/litex_vexii/ctrl_plat_cpu_port.h: a port header",
          run=compiled(f"{OTHER}/port.c"), beside=BESIDE),
    Plant("layer: pass: a second back end reads the layer and its own headers, and its entry the bus map", "ctrl",
          f"+{OTHER}/port.c", "",
          '#include "../../hal/ctrl_plat_io.h"\n#include "ctrl_plat_uart_port.h"\nint other_port = OTHER_UART;\n', "",
          run=compiled(f"{OTHER}/port.c", f"{OTHER}/ctrl_plat_main.c"), beside=BESIDE,
          extra=(OWN_HEADER, (f"+{OTHER}/ctrl_plat_main.c", "",
                              '#include "ctrl_plat_map_gen.h"\nint other_entry;\n'))),
)

#: Review cases: real compile conditions, assembler preprocessing and exact directory registrations.
REVIEW = (
    Plant("layer: pass: a third back end reads distinct guarded configs through the layer", "ctrl",
          "+plat/third/io.c", "",
          '#include "config.h"\n#include "../../hal/driver.h"\nint third_io = THIRD_UART + HAL_UART;\n', "",
          run=compiled("plat/third/io.c", extra='"-DHAL_CONFIG=1", '), beside=BESIDE,
          extra=(("+plat/third/config.h", "",
                  "#ifndef THIRD_CONFIG_H\n#define THIRD_CONFIG_H\n#define THIRD_UART 1\n#endif\n"),
                 ("+hal/driver.h", "",
                  "#ifndef HAL_DRIVER_H\n#define HAL_DRIVER_H\n"
                  "#ifdef HAL_CONFIG\n#include \"config.h\"\n#endif\n#endif\n"),
                 ("+hal/config.h", "",
                  "#ifndef HAL_CONFIG_H\n#define HAL_CONFIG_H\n#define HAL_UART 2\n#endif\n"))),
    Plant("layer: in the layer, a vendor port header is not a door", "ctrl", HAL, HAL_LINE,
          f'{HAL_LINE}#include "third_party/xilinx_bsp/uart_port.h"\nenum {{ CTRL_UART_BASE = UART_BASE }};\n',
          f"ctrl/{HAL} reads uart_port.h: no header of", run=compiled(ABOVE),
          beside=(*BESIDE, ("third_party/xilinx_bsp/uart_port.h", "enum { UART_BASE = 1 };\n"))),
    *(Plant(f"layer: guarded direct include under {macro}", "ctrl", ABOVE, ABOVE_LINE,
            f'{ABOVE_LINE}#include "ctrl_plat_cpu.h"\n#ifdef {macro}\n#include {SOC}\n#endif\n',
            f"ctrl/{ABOVE} asks for generated/soc.h: an SoC header",
            run=compiled(ABOVE, extra=f'"-D{macro}=1", '),
            beside=(("generated/soc.h", "#ifndef SOC_H\n#define SOC_H\n"
                     "#define CONFIG_CLOCK_FREQUENCY 100000000\n#endif\n"), *BESIDE[1:]))
      for macro in ("REAL_PORT", "__riscv")),
    *(Plant(f"layer: assembler {name}", "ctrl", "+plat/extra.S", "", source,
            "ctrl/plat/extra.S has the assembler read a file", run=compiled("plat/extra.S"),
            beside=(*BESIDE, ("nobody.inc", "")))
      for name, source in (("uppercase include", '.INCLUDE "nobody.inc"\n'),
                           ("macro include", '#define LOAD .include\nLOAD "nobody.inc"\n'),
                           ("uppercase incbin", '.INCBIN "nobody.inc"\n'))),
    Plant("layer: an unrelated vendor below third_party", "ctrl", ABOVE, ABOVE_LINE,
          ABOVE_LINE + '#include "third_party/xilinx_bsp/xparameters.h"\n',
          f"ctrl/{ABOVE} reads xparameters.h: no header of", run=compiled(ABOVE),
          beside=(*BESIDE, ("third_party/xilinx_bsp/xparameters.h", "#define XPAR_CPU_HZ 1\n"))),
    *(Plant(f"layer: no equipment exemption at {path}", "ctrl", "+" + path, "", source,
            f"ctrl/{path} reads {header}: {reason}", run=compiled(path), beside=BESIDE)
      for path, source, header, reason in (
          ("plat/host/port.c", '#include "acmp.h"\n#include "ctrl_loop.h"\n',
           "acmp.h", "a header of a protocol"),
          ("app/host/x.c", '#include "generated/csr.h"\nint x = CSR_UART_BASE;\n',
           "generated/csr.h", "an SoC header"),
          ("plat/litex_vexii/test/port.c", '#include "acmp.h"\n', "acmp.h", "a header of a protocol"))),
)

#: Every control of the layer.
PLANTS = (*RULES, *FORMS, *BACK_ENDS, *REVIEW)
