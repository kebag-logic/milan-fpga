# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""layer_mutants.py - the hardware abstraction layer's planted defects (#1098), in the control campaign's table.

ctrl_mutants.py plants each into a copy of sw/firmware/ctrl and requires the named check of the named arm to fail
on its own words (ctrl_mutants.campaign). Two groups:

  rules    the layer's include rules (ctrl_layer.py), which the `portable` arm holds: a platform header above the
           layer (an SoC header, the SoC's bus map, a port header the back end supplies) and a port reaching above
           it (a protocol stack's header, the boot's). The PHY's port header in place of the layer's builds, so
           only the rule catches that one. An SoC header named by a macro is refused as a form the rules cannot read.
  memory   the soft-core back end's word-wide memcpy, memmove, memset and memcmp (#665,
           plat/litex_vexii/ctrl_mem.c), which the `unit` arm's CtrlMem suite holds.
"""
from __future__ import annotations

from ctrl_layer import ABOVE_CHECK as ABOVE, PORT_CHECK as PORT

#: The soft-core back end's memory primitives.
MEM = "plat/litex_vexii/ctrl_mem.c"


def mutants(mutant: type) -> tuple:
    """The table, built with the campaign's Mutant (ctrl_mutants.py): the rules' rows, then the memory's."""
    return rules(mutant) + memory(mutant)


def rules(mutant: type) -> tuple:
    """The layer's include rules (ctrl_layer.py)."""
    m = mutant
    return (
        m("layer-soc-header-in-the-boot", "plat/ctrl_plat.c", '#include "ctrl_plat.h"\n',
          '#include "ctrl_plat.h"\n#include <generated/soc.h>\n', "portable", ABOVE,
          "plat/ctrl_plat.c:10 includes generated/soc.h: an SoC header"),
        m("layer-bus-map-in-the-console", "plat/ctrl_plat_console.c", '#include "ctrl_plat_csr.h"\n',
          '#include "ctrl_plat_csr.h"\n#include "ctrl_plat_map_gen.h"\n', "portable", ABOVE,
          "includes ctrl_plat_map_gen.h: the SoC's bus map"),
        m("layer-port-header-in-the-face", "aecp/aecp_face.c", '#include "aecp_face.h"\n',
          '#include "aecp_face.h"\n#include "ctrl_plat_uart_port.h"\n', "portable", ABOVE,
          "aecp/aecp_face.c:4 includes ctrl_plat_uart_port.h: a port header the back end supplies"),
        m("layer-phy-clock-past-the-layer", "plat/ctrl_plat_phy.c", '#include "ctrl_plat_cpu.h"\n',
          '#include "ctrl_plat_cpu_port.h"\n', "portable", ABOVE,
          "includes ctrl_plat_cpu_port.h: a port header the back end supplies"),
        m("layer-include-by-a-macro", "plat/ctrl_plat.c", '#include "ctrl_plat.h"\n',
          '#include "ctrl_plat.h"\n#define SOC_HEADER <generated/soc.h>\n#include SOC_HEADER\n', "portable", ABOVE,
          "plat/ctrl_plat.c:11 includes #include SOC_HEADER: a form of include"),
        m("layer-port-includes-a-core", "plat/litex_vexii/ctrl_plat_mmio.c", '#include "../../hal/ctrl_plat_io.h"\n',
          '#include "../../hal/ctrl_plat_io.h"\n#include "acmp.h"\n', "portable", PORT,
          "includes acmp.h: a header of a protocol stack, above the layer"),
        m("layer-port-includes-the-boot", "plat/litex_vexii/mbx_plat_mmio.c", '#include "mbx_hal.h"\n',
          '#include "mbx_hal.h"\n#include "ctrl_plat.h"\n', "portable", PORT,
          "includes ctrl_plat.h: a header above the layer (plat/ctrl_plat.h)"),
    )


def memory(mutant: type) -> tuple:
    """The soft-core back end's memory primitives (#665)."""
    m = mutant
    return (
        m("mem-merge-lanes-swapped", MEM, "store(d, (prev >> lo) | (w0 << hi));",
          "store(d, (prev << lo) | (w0 >> hi));",
          "unit", "CtrlMem.W1MemcpyEveryAlignmentAndLength", "W1 memcpy byte"),
        m("mem-move-direction-swapped", MEM, "if ((uintptr_t)dst - (uintptr_t)src >= n) {",
          "if ((uintptr_t)src - (uintptr_t)dst >= n) {",
          "unit", "CtrlMem.W2MemmoveEveryOverlap", "W2 memmove byte"),
        m("mem-move-merge-lanes-swapped", MEM, "store(d, (w >> lo) | (prev << hi));",
          "store(d, (w << hi) | (prev >> lo));",
          "unit", "CtrlMem.W2MemmoveEveryOverlap", "W2 memmove byte"),
        m("mem-move-reads-below-source", MEM,
          "static void *backward(void *dst, const void *src, size_t n)\n{\n",
          "static void *backward(void *dst, const void *src, size_t n)\n{\n"
          "\t(void)*((const volatile unsigned char *)src - 1);\n",
          "unit", "CtrlMem.W4NoAccessOutsideEitherRange", "crashed on signal"),
        m("mem-set-half-fill", MEM, "\tfill |= fill << 16;\n", "",
          "unit", "CtrlMem.W3MemsetEveryAlignmentLengthAndValue", "W3 memset byte"),
        m("mem-copy-reads-past-source", MEM,
          "static void *forward(void *dst, const void *src, size_t n)\n{\n",
          "static void *forward(void *dst, const void *src, size_t n)\n{\n"
          "\t(void)*((const volatile unsigned char *)src + n);\n",
          "unit", "CtrlMem.W4NoAccessOutsideEitherRange", "crashed on signal"),
        m("mem-compare-words-unequal", MEM, "misalignment(x) == 0u && load(x) == load(y)) {",
          "misalignment(x) == 0u && load(x) != load(y)) {",
          "unit", "CtrlMem.W6MemcmpEveryAlignmentLengthAndPosition", "W6 memcmp"),
        m("mem-compare-sign-reversed", MEM, "\t\t\treturn *x - *y;\n", "\t\t\treturn *y - *x;\n",
          "unit", "CtrlMem.W6MemcmpEveryAlignmentLengthAndPosition", "W6 memcmp"),
        m("mem-copy-returns-source", MEM, "\treturn forward(dst, src, n);\n}\n\nvoid *memmove",
          "\t(void)forward(dst, src, n);\n\treturn (void *)(uintptr_t)src;\n}\n\nvoid *memmove",
          "unit", "CtrlMem.W1MemcpyEveryAlignmentAndLength", "W5 memcpy returns dst"),
        # the bulk turns and the bit steps after them (#665, 2026-10-29)
        m("mem-copy-bulk-drops-a-word", MEM, "\t\t\tstore(d + 28, w7);\n", "\t\t\tstore(d + 24, w7);\n",
          "unit", "CtrlMem.W1MemcpyEveryAlignmentAndLength", "W1 memcpy byte"),
        m("mem-copy-rest-halfword-dropped", MEM, "store_half(d, load_half(s));",
          "(void)load_half(s);",
          "unit", "CtrlMem.W1MemcpyEveryAlignmentAndLength", "W1 memcpy byte"),
        m("mem-copy-rest-byte-dropped", MEM, "\t\t\t*d = *s;\n", "",
          "unit", "CtrlMem.W1MemcpyEveryAlignmentAndLength", "W1 memcpy byte"),
        m("mem-set-bulk-drops-a-word", MEM, "\t\tstore(d + 28, fill);\n", "",
          "unit", "CtrlMem.W3MemsetEveryAlignmentLengthAndValue", "W3 memset byte"),
        m("mem-set-rest-steps-overlap", MEM, "\t\td += 16;\n\t}\n", "\t}\n",
          "unit", "CtrlMem.W3MemsetEveryAlignmentLengthAndValue", "W3 memset byte"),
        m("mem-set-rest-halfword-dropped", MEM, "\t\tstore_half(d, (uint16_t)fill);\n", "",
          "unit", "CtrlMem.W3MemsetEveryAlignmentLengthAndValue", "W3 memset byte"),
    )
