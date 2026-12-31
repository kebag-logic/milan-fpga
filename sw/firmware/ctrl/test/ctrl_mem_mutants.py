# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""ctrl_mem_mutants.py - the soft-core back end's memory primitives' planted defects (#665), in the
control campaign's table.

ctrl_mutants.py plants each into a copy of sw/firmware/ctrl and requires the named check of the `unit` arm to fail on
its own words (ctrl_mutants.campaign): the word-wide memcpy, memmove, memset and memcmp of plat/litex_vexii/ctrl_mem.c,
which the arm's CtrlMem suite holds. The include rules of the hardware abstraction layer have their own planted defects
in layer_plants.py, which the boundary gate compiles.
"""
from __future__ import annotations

#: The soft-core back end's memory primitives.
MEM = "plat/litex_vexii/ctrl_mem.c"


def mutants(mutant: type) -> tuple:
    """The table, built with the campaign's Mutant (ctrl_mutants.py)."""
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
