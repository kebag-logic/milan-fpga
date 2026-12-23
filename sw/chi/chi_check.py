# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The checks of the CHI contract's outputs, used by gen_chi.py and proven by chi_selftest.py.

drift       Every output regenerated in memory and compared byte for byte
            (``read_bytes`` against the UTF-8 encoding) with the tracked file,
            so a hand edit, a line-ending change or a YAML change nobody
            regenerated is named by its path.
layout      The window against the soft-core SoC as it is mapped today
            (sw/litex/milan_soc.py, read as text and never imported): the CSR
            block at the window's origin with the SoC's CSR size, and the
            mailbox at the SoC's distance from the CSR block.
crosscheck  The three tracked outputs read back by name: every constant
            carries the contract's value in all three, every table lists the
            blocks in directory order (the SystemVerilog tables indexed from
            entry 0), and the page's prose states the addresses, the version
            words and the bus rules the contract holds.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable
from pathlib import Path

from chi_emit import C_HEADER, PAGE, SV_PACKAGE, emit_c_header, emit_doc, emit_sv_package
from chi_model import CONTRACT, DISCOVERY_BLOCK, MAILBOX_BLOCK, ORIGIN_BLOCK, REPO, Contract, constants, tables

#: Every output: repository path -> emitter.
OUTPUTS: dict[str, Callable[[Contract], str]] = {
    SV_PACKAGE: emit_sv_package,
    C_HEADER: emit_c_header,
    PAGE: emit_doc,
}

#: The soft-core SoC whose present map the window must keep.
SOC = "sw/litex/milan_soc.py"

#: The one dimension a SystemVerilog table may carry: `[N]` is `[0:N-1]`, so entry 0 is the first listed.
SV_TABLE_DIMENSION = "CHI_N_BLOCKS_C"

C_CONST = re.compile(r"^#define CHI_(\w+) (0x[0-9A-F]+|\d+)u$", re.M)
C_TABLE = re.compile(r"^#define CHI_(\w+_TBL) \{ (.*) \}$", re.M)
SV_CONST = re.compile(r"^\s*localparam int unsigned CHI_(\w+)_C = 32'([hd])([0-9A-F_]+);$", re.M)
SV_TABLE = re.compile(r"^\s*localparam int unsigned CHI_(\w+_TBL)_C \[([^\]]+)\] = '\{(.*)\};$", re.M)
DOC_CONST = re.compile(r"^\| `CHI_(\w+)` \| `(0x[0-9a-f]+)` \|$", re.M)


def parse_c(text: str) -> tuple[dict[str, int], dict[str, list[str]]]:
    """Constants and tables of the C header, by name."""
    consts = {m[1]: int(m[2], 0) for m in C_CONST.finditer(text)}
    tbls = {m[1]: [n.strip().removeprefix("CHI_") for n in m[2].split(",")] for m in C_TABLE.finditer(text)}
    return consts, tbls


def parse_sv(text: str) -> tuple[dict[str, int], dict[str, tuple[str, list[str]]]]:
    """Constants of the SystemVerilog package, and its tables as (dimension, members), by name."""
    consts = {m[1]: int(m[3].replace("_", ""), 16 if m[2] == "h" else 10) for m in SV_CONST.finditer(text)}
    tbls = {m[1]: (m[2].replace(" ", ""), [n.strip().removeprefix("CHI_").removesuffix("_C")
                                           for n in m[3].split(",")])
            for m in SV_TABLE.finditer(text)}
    return consts, tbls


def parse_doc(text: str) -> dict[str, int]:
    """The reference page's constant table, by name."""
    return {m[1]: int(m[2], 16) for m in DOC_CONST.finditer(text)}


def _value_findings(want: dict[str, int], label: str, got: dict[str, int]) -> list[str]:
    """Every constant of `want` present in `got` with its value, and nothing else."""
    findings = []
    for name, value in want.items():
        if name not in got:
            findings.append(f"{label}: CHI_{name} is missing")
        elif got[name] != value:
            findings.append(f"{label}: CHI_{name} = {got[name]:#x}, the contract says {value:#x}")
    return findings + [f"{label}: CHI_{name} is not in the contract" for name in sorted(set(got) - set(want))]


def _table_findings(contract: Contract, c_tables: dict[str, list[str]],
                    sv_tables: dict[str, tuple[str, list[str]]]) -> list[str]:
    """Every table lists the blocks in directory order; an SV table is indexed [N], entry 0 first."""
    findings = []
    for table, members in tables(contract):
        if c_tables.get(table) != members:
            findings.append(f"C header: table CHI_{table} lists {c_tables.get(table)}, want {members}")
        dimension, listed = sv_tables.get(table, ("", []))
        if listed != members:
            findings.append(f"SV package: table CHI_{table}_C lists {listed}, want {members}")
        if dimension != SV_TABLE_DIMENSION:
            findings.append(f"SV package: table CHI_{table}_C is declared [{dimension}], want "
                            f"[{SV_TABLE_DIMENSION}] so that entry 0 is the first block listed")
    return findings


def _hex(value: int, digits: int) -> str:
    """A value as the page writes an address: `0x` and upper-case digits."""
    return f"0x{value:0{digits}X}"


def page_statements(contract: Contract) -> list[tuple[str, str]]:
    """(what, the exact text the page must contain): the addresses, identities and rules a host acts on."""
    csr = contract.csr_identity
    chi = next(b for b in contract.blocks if b.name == DISCOVERY_BLOCK)
    chi_id = next(r for r in contract.registers if r.name == "ID")
    major = f"VERSION[{csr.major_lsb + csr.major_width - 1}:{csr.major_lsb}]"
    out = [
        ("attach step 1: the CSR ID", f"Read the CSR block's `ID` at `{_hex(csr.id_offset, 6)}` and refuse anything "
                                      f"but `{_hex(csr.id_value, 8)}`"),
        ("attach step 1: the CSR VERSION major", f"Read `VERSION` at `{_hex(csr.version_offset, 6)}` and refuse a "
                                                 f"major (`{major}`)"),
        ("attach step 2: CHI_ID", f"Read `CHI_ID` at `{_hex(chi.offset + chi_id.offset, 6)}`"),
        ("versions: VERSION", f"| `VERSION` | CSR block, offset `{_hex(csr.version_offset, 3)}` |"),
        ("versions: mailbox ID", f"| `ID` | mailbox, offset `{_hex(contract.mailbox_id.offset, 3)}` |"),
        ("versions: CHI_ID", f"| `CHI_ID` | {DISCOVERY_BLOCK} block, offset `{_hex(chi_id.offset, 3)}` |"),
        ("the CHI block's base", f"Offsets below are from the block's base, `{_hex(chi.offset, 6)}` in the window."),
    ]
    return out + [(f"bus rule {rule_id}", f"- {text}\n") for rule_id, text in contract.bus_rules]


def crosscheck(contract: Contract, texts: dict[str, str]) -> list[str]:
    """Every name, every value and every table across the three outputs, and the page's statements."""
    want = {c.name: c.value for c in constants(contract)}
    c_consts, c_tables = parse_c(texts[C_HEADER])
    sv_consts, sv_tables = parse_sv(texts[SV_PACKAGE])
    findings = (_value_findings(want, "C header", c_consts) + _value_findings(want, "SV package", sv_consts)
                + _value_findings(want, "reference page", parse_doc(texts[PAGE])))
    findings += _table_findings(contract, c_tables, sv_tables)
    findings += [f"reference page: {what} is not stated as `{text.strip()}`"
                 for what, text in page_statements(contract) if texts[PAGE].count(text) != 1]
    return findings


def soc_map(text: str) -> dict[str, int]:
    """The SoC's module-level integer constants (MILAN_CSR_BASE, ...), read from its source."""
    found: dict[str, int] = {}
    for node in ast.parse(text).body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, int):
            found.update({t.id: node.value.value for t in node.targets if isinstance(t, ast.Name)})
    return found


def layout_findings(contract: Contract, soc_text: str) -> list[str]:
    """Where the window would move an address the soft-core SoC maps today: the CSR block must sit at the
    window's origin with the SoC's size, and the mailbox at the SoC's distance from the CSR block."""
    soc = soc_map(soc_text)
    need = ("MILAN_CSR_BASE", "MILAN_CSR_SIZE", "CTRL_MBX_BASE")
    missing = [name for name in need if name not in soc]
    if missing:
        return [f"{SOC}: {missing} not found as module-level integers; the layout cannot be compared"]
    blocks = {b.name: b for b in contract.blocks}
    csr, mbx = blocks[ORIGIN_BLOCK], blocks[MAILBOX_BLOCK]
    findings = []
    if csr.offset != 0:
        findings.append(f"blocks.{ORIGIN_BLOCK}: at 0x{csr.offset:X}; it must sit at the window's origin, where "
                        f"{SOC} maps MILAN_CSR_BASE and a host reads its ID")
    distance = soc["CTRL_MBX_BASE"] - soc["MILAN_CSR_BASE"]
    if mbx.offset != distance:
        findings.append(f"blocks.{MAILBOX_BLOCK}: at 0x{mbx.offset:X}, {SOC} maps the mailbox 0x{distance:X} past "
                        f"the CSR block (CTRL_MBX_BASE - MILAN_CSR_BASE)")
    if csr.size != soc["MILAN_CSR_SIZE"]:
        findings.append(f"blocks.{ORIGIN_BLOCK}: 0x{csr.size:X} bytes, {SOC} maps 0x{soc['MILAN_CSR_SIZE']:X} "
                        f"(MILAN_CSR_SIZE)")
    return findings


def generate(contract: Contract) -> dict[str, str]:
    """Every output's text."""
    return {path: emit(contract) for path, emit in OUTPUTS.items()}


def tracked_texts(root: Path = REPO) -> dict[str, str]:
    """The tracked outputs as they are on disk, decoded without translating line endings."""
    return {path: (root / path).read_bytes().decode("utf-8") for path in OUTPUTS}


def check_drift(contract: Contract, root: Path = REPO) -> list[str]:
    """Outputs whose bytes differ from what the contract generates, and a moved present address."""
    findings = []
    for path, text in generate(contract).items():
        target = root / path
        if not target.is_file():
            findings.append(f"{path}: missing; run gen_chi.py --write")
        elif target.read_bytes() != text.encode("utf-8"):
            findings.append(f"{path}: differs from what {CONTRACT.name} generates; run gen_chi.py --write")
    return findings + layout_findings(contract, (root / SOC).read_text(encoding="utf-8"))


def write_all(contract: Contract, root: Path = REPO, report: bool = True) -> None:
    """Write every output's exact bytes; `report` prints each path written."""
    for path, text in generate(contract).items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))
        if report:
            print(f"wrote {path}")


def gate(contract: Contract, root: Path = REPO, drift: bool = True, cross: bool = True) -> int:
    """The gate a CI step runs: print every finding of the selected checks; 1 when there is one, else 0.
    A missing output is one finding; the cross-check, which needs all three, is then not run."""
    findings = check_drift(contract, root) if drift else []
    absent = [path for path in OUTPUTS if not (root / path).is_file()]
    if cross and absent:
        findings += [f"{path}: missing, so the outputs cannot be cross-checked" for path in absent]
    elif cross:
        findings += crosscheck(contract, tracked_texts(root))
    for f in findings:
        print(f"[FAIL] {f}")
    print(f"gen_chi: {len(findings)} finding(s)")
    return 1 if findings else 0
