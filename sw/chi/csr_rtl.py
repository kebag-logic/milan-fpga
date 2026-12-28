# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""What the CHI contract takes from the CSR block's RTL, hdl/common/csr/milan_csr.sv.

A host attaches by reading the CSR block's ID and VERSION, so the contract
states where they sit, the ID value and where VERSION's major lies, and it
describes the CSR block's interrupt line. Those are facts of milan_csr.sv,
and chi_model.load() refuses a contract that disagrees with them, as it
refuses an MBX size other than the mailbox contract's.

The RTL is read with the register reference's own reader
(scripts/register_rtl.py over scripts/register_sv.py), never by guessing:

  ID and VERSION offsets  the `A_ID` and `A_VERSION` address labels
  ID value                the word `csr_default` returns at `A_ID`
  VERSION major           `VERSION_C`, which a split image builds as
                          {VERSION_SPLIT_MAJOR, VERSION[n:0]}: the major sits
                          above bit n and is VERSION_SPLIT_MAJOR's width
  VERSION as read         what a read at `A_VERSION` returns after reset, in
                          both placements; it must be that word
  interrupt line          the expression `o_irq` is assigned
"""

from __future__ import annotations

import functools
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import register_decode  # noqa: E402
import register_rtl  # noqa: E402
import register_sv  # noqa: E402

#: The SoC record that names the shape and the parameters the register reference elaborates milan_csr with.
SOC_RECORD = "scripts/register_map_soc.json"

MAJOR_SLICE = re.compile(r"\bVERSION_C\s*=\s*\(CTRL_SPLIT_P\s*!=\s*0\)\s*\?\s*\{\s*VERSION_SPLIT_MAJOR\s*,"
                         r"\s*VERSION\s*\[\s*(\d+)\s*:\s*0\s*\]\s*\}")
MAJOR_DECL = re.compile(r"\bparameter\s+logic\s*\[\s*(\d+)\s*:\s*0\s*\]\s*VERSION_SPLIT_MAJOR\b")


class RtlError(ValueError):
    """milan_csr.sv does not show a fact the contract needs; the message names it."""


@dataclass(frozen=True)
class CsrFacts:
    """The CSR block's identity words and interrupt line, as milan_csr.sv has them."""

    id_offset: int
    id_value: int
    version_offset: int
    major_lsb: int
    major_width: int
    irq: str                  # o_irq's expression, as register_sv writes it
    irq_node: register_sv.Node


class _Signals(register_sv.Scope):
    """A scope of named 32-bit values, for evaluating the interrupt expression."""

    def __init__(self, values: dict[str, int]) -> None:
        self.values = values

    def lookup(self, name: str) -> register_sv.Vec:
        """The value of a signal the caller fixed; any other name is refused."""
        if name not in self.values:
            raise register_sv.Refusal(f"unknown name {name}")
        return register_sv.const_vec(self.values[name])


def _require_version_served(root: Path, shape: str, overrides: dict[str, int], major_lsb: int) -> None:
    """Refuse a CSR block that does not serve its VERSION at A_VERSION, all-fabric or split."""
    for split in (0, 1):
        facts = register_rtl.load_rtl(root, shape, {**overrides, "CTRL_SPLIT_P": split})
        want = facts.sym.value("VERSION")
        if split:
            want = (facts.sym.value("VERSION_SPLIT_MAJOR") << major_lsb) | (want & ((1 << major_lsb) - 1))
        got = register_decode.ReadModel(facts).reset(facts.addresses["A_VERSION"])
        if not got.known or got.value != want:
            read_word = f"0x{got.value:08X}" if got.known else "an unknown value"
            raise RtlError(f"{register_rtl.RTL}: a read at A_VERSION returns {read_word} with CTRL_SPLIT_P = "
                           f"{split}, and the VERSION is 0x{want:08X}")


@functools.lru_cache(maxsize=None)
def read(root: Path = REPO) -> CsrFacts:
    """The facts, read once per tree; RtlError when one cannot be read."""
    try:
        soc = json.loads((root / SOC_RECORD).read_text(encoding="utf-8"))
        overrides, _ = register_rtl.csr_parameters(root, soc)
        facts = register_rtl.load_rtl(root, soc["shape"], overrides)
        rom = register_decode.ReadModel(facts)
    except (OSError, KeyError, register_sv.Refusal) as exc:
        raise RtlError(f"{register_rtl.RTL}: cannot be read ({exc})") from exc
    labels = [name for name in ("A_ID", "A_VERSION") if name not in facts.addresses]
    slice_match, decl_match = MAJOR_SLICE.search(facts.text), MAJOR_DECL.search(facts.text)
    if labels or not slice_match or not decl_match or "o_irq" not in facts.assigns:
        raise RtlError(f"{register_rtl.RTL}: no {labels or ''} A_ID/A_VERSION label, VERSION_C major slice or "
                       f"o_irq assignment where the CHI contract reads them")
    id_word = rom.rom_value(facts.addresses["A_ID"])
    if not id_word.known:
        raise RtlError(f"{register_rtl.RTL}: csr_default's word at A_ID is not a constant")
    try:
        _require_version_served(root, soc["shape"], overrides, int(slice_match[1]) + 1)
    except register_sv.Refusal as exc:
        raise RtlError(f"{register_rtl.RTL}: the word at A_VERSION cannot be read ({exc})") from exc
    return CsrFacts(id_offset=facts.addresses["A_ID"], id_value=id_word.value,
                    version_offset=facts.addresses["A_VERSION"], major_lsb=int(slice_match[1]) + 1,
                    major_width=int(decl_match[1]) + 1, irq=register_sv.unparse(facts.assigns["o_irq"]),
                    irq_node=facts.assigns["o_irq"])


def irq_level(facts: CsrFacts, values: dict[str, int]) -> int:
    """The CSR interrupt line for the given register values (e.g. irq_status, irq_mask): 0 or 1."""
    level = register_sv.evaluate(facts.irq_node, _Signals(values))
    if not level.known:
        raise RtlError(f"o_irq = {facts.irq} is not known for {values}")
    return level.value & 1
