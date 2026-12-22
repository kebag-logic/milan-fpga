#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""gen_chi.py - the control host interface contract's generator and its gate.

ONE SOURCE, THREE OUTPUTS. ``sw/chi/chi.yaml`` is the contract of the window a
control CPU maps to reach the fabric (#1095). This script writes:

  hdl/milan/chi/KL_chi_pkg.sv          every constant and per-block table
  sw/firmware/ctrl/chi/chi_contract.h  the C header
  docs/reference/CHI_CONTRACT.md       the reference page

THREE CHECKS, BECAUSE THEY CATCH DIFFERENT THINGS.

  --check       Regenerates every output in memory and compares it byte for
                byte with the tracked file, so a hand edit, or a YAML change
                nobody regenerated, fails by name. It also compares the
                window with the soft-core SoC as it is mapped today
                (sw/litex/milan_soc.py, read as text and never imported): the
                CSR block's size, and the distance from the CSR block to the
                mailbox. A layout that moves a present offset fails.
  --crosscheck  Reads the three tracked outputs back the way a reader would,
                by name, and requires every constant to carry the contract's
                value in all three and every table to list the blocks in
                directory order. This sees a mismatch between outputs, whatever
                produced it.
  --selftest    Proves the checks can fail. It plants a mismatch into a copy
                of each output and requires the cross-check to name it; plants
                contract defects into copies of the YAML and requires load()
                to refuse each; moves the mailbox block and the SoC's mailbox
                base and requires the layout comparison to name each. A clean
                run on the generated outputs is the positive control.

Usage:
    python3 sw/chi/gen_chi.py --write
    python3 sw/chi/gen_chi.py --check --crosscheck
    python3 sw/chi/gen_chi.py --selftest

Exit 0 = clean; 1 = drift, a mismatch, or a self-test arm that did not bite;
2 = the contract itself is refused.
"""

from __future__ import annotations

import argparse
import ast
import dataclasses
import re
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from chi_emit import C_HEADER, PAGE, SV_PACKAGE, emit_c_header, emit_doc, emit_sv_package  # noqa: E402
from chi_model import CONTRACT, Contract, ContractError, constants, load, tables  # noqa: E402

REPO = HERE.parent.parent

#: Every output: repository path -> emitter.
OUTPUTS: dict[str, Callable[[Contract], str]] = {
    SV_PACKAGE: emit_sv_package,
    C_HEADER: emit_c_header,
    PAGE: emit_doc,
}

#: The soft-core SoC whose present map the window must keep.
SOC = "sw/litex/milan_soc.py"

C_CONST = re.compile(r"^#define CHI_(\w+) (0x[0-9A-F]+|\d+)u$", re.M)
C_TABLE = re.compile(r"^#define CHI_(\w+_TBL) \{ (.*) \}$", re.M)
SV_CONST = re.compile(r"^\s*localparam int unsigned CHI_(\w+)_C = 32'([hd])([0-9A-F_]+);$", re.M)
SV_TABLE = re.compile(r"^\s*localparam int unsigned CHI_(\w+_TBL)_C \[[^\]]+\] = '\{(.*)\};$", re.M)
DOC_CONST = re.compile(r"^\| `CHI_(\w+)` \| `(0x[0-9a-f]+)` \|$", re.M)


def parse_c(text: str) -> tuple[dict[str, int], dict[str, list[str]]]:
    """Constants and tables of the C header, by name."""
    consts = {m[1]: int(m[2], 0) for m in C_CONST.finditer(text)}
    tbls = {m[1]: [n.strip().removeprefix("CHI_") for n in m[2].split(",")] for m in C_TABLE.finditer(text)}
    return consts, tbls


def parse_sv(text: str) -> tuple[dict[str, int], dict[str, list[str]]]:
    """Constants and tables of the SystemVerilog package, by name."""
    consts = {m[1]: int(m[3].replace("_", ""), 16 if m[2] == "h" else 10) for m in SV_CONST.finditer(text)}
    tbls = {m[1]: [n.strip().removeprefix("CHI_").removesuffix("_C") for n in m[2].split(",")]
            for m in SV_TABLE.finditer(text)}
    return consts, tbls


def parse_doc(text: str) -> dict[str, int]:
    """The reference page's constant table, by name."""
    return {m[1]: int(m[2], 16) for m in DOC_CONST.finditer(text)}


def crosscheck(contract: Contract, texts: dict[str, str]) -> list[str]:
    """Every name, every value and every table, across the three outputs."""
    want = {c.name: c.value for c in constants(contract)}
    c_consts, c_tables = parse_c(texts[C_HEADER])
    sv_consts, sv_tables = parse_sv(texts[SV_PACKAGE])
    findings: list[str] = []
    for label, got in (("C header", c_consts), ("SV package", sv_consts), ("reference page", parse_doc(texts[PAGE]))):
        for name, value in want.items():
            if name not in got:
                findings.append(f"{label}: CHI_{name} is missing")
            elif got[name] != value:
                findings.append(f"{label}: CHI_{name} = {got[name]:#x}, the contract says {value:#x}")
        findings += [f"{label}: CHI_{name} is not in the contract" for name in sorted(set(got) - set(want))]
    for table, members in tables(contract):
        for label, got_tables in (("C header", c_tables), ("SV package", sv_tables)):
            if got_tables.get(table) != members:
                findings.append(f"{label}: table CHI_{table} lists {got_tables.get(table)}, want {members}")
    return findings


def soc_map(text: str) -> dict[str, int]:
    """The SoC's module-level integer constants (MILAN_CSR_BASE, ...), read from its source."""
    found: dict[str, int] = {}
    for node in ast.parse(text).body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, int):
            found.update({t.id: node.value.value for t in node.targets if isinstance(t, ast.Name)})
    return found


def layout_findings(contract: Contract, soc_text: str) -> list[str]:
    """Where the window would move an offset the soft-core SoC maps today."""
    soc = soc_map(soc_text)
    need = ("MILAN_CSR_BASE", "MILAN_CSR_SIZE", "CTRL_MBX_BASE")
    missing = [name for name in need if name not in soc]
    if missing:
        return [f"{SOC}: {missing} not found as module-level integers; the layout cannot be compared"]
    blocks = {b.name: b for b in contract.blocks}
    findings = []
    distance = soc["CTRL_MBX_BASE"] - soc["MILAN_CSR_BASE"]
    if blocks["MBX"].offset - blocks["CSR"].offset != distance:
        findings.append(f"blocks.MBX: 0x{blocks['MBX'].offset - blocks['CSR'].offset:X} bytes past the CSR block, "
                        f"{SOC} maps the mailbox 0x{distance:X} past it (CTRL_MBX_BASE - MILAN_CSR_BASE)")
    if blocks["CSR"].size != soc["MILAN_CSR_SIZE"]:
        findings.append(f"blocks.CSR: 0x{blocks['CSR'].size:X} bytes, {SOC} maps 0x{soc['MILAN_CSR_SIZE']:X} "
                        f"(MILAN_CSR_SIZE)")
    return findings


def generate(contract: Contract) -> dict[str, str]:
    """Every output's text."""
    return {path: emit(contract) for path, emit in OUTPUTS.items()}


def tracked_texts(root: Path = REPO) -> dict[str, str]:
    """The tracked outputs as they are on disk."""
    return {path: (root / path).read_text(encoding="utf-8") for path in OUTPUTS}


def check_drift(contract: Contract, root: Path = REPO) -> list[str]:
    """Outputs that differ from what the contract generates, and a moved present offset."""
    findings = []
    for path, text in generate(contract).items():
        target = root / path
        if not target.is_file():
            findings.append(f"{path}: missing; run gen_chi.py --write")
        elif target.read_text(encoding="utf-8") != text:
            findings.append(f"{path}: differs from what {CONTRACT.name} generates; run gen_chi.py --write")
    return findings + layout_findings(contract, (root / SOC).read_text(encoding="utf-8"))


def write_all(contract: Contract, root: Path = REPO, report: bool = True) -> None:
    """Write every output; `report` prints each path written."""
    for path, text in generate(contract).items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        if report:
            print(f"wrote {path}")


def _plant(texts: dict[str, str], path: str, old: str, new: str) -> dict[str, str]:
    """A copy of the outputs with one substitution, refused if it does not occur exactly once."""
    if texts[path].count(old) != 1:
        raise AssertionError(f"self-test fixture {old!r} does not occur exactly once in {path}")
    planted = dict(texts)
    planted[path] = texts[path].replace(old, new)
    return planted


def _output_arms(contract: Contract) -> list[tuple[str, dict[str, str], str]]:
    """(arm, planted outputs, the name the cross-check must report)."""
    base = generate(contract)
    return [
        ("C header field moved", _plant(base, C_HEADER, "#define CHI_HOST_CPU_LSB 4u", "#define CHI_HOST_CPU_LSB 5u"),
         "CHI_HOST_CPU_LSB"),
        ("C header constant dropped", _plant(base, C_HEADER, "#define CHI_RELOAD_KEY 0x524C4F44u\n", ""),
         "CHI_RELOAD_KEY"),
        ("C header table order", _plant(base, C_HEADER, "{ CHI_BLK_CSR_OFFSET, CHI_BLK_MBX_OFFSET,",
                                        "{ CHI_BLK_MBX_OFFSET, CHI_BLK_CSR_OFFSET,"), "BLK_OFFSET_TBL"),
        ("SV package block offset", _plant(base, SV_PACKAGE, "CHI_BLK_CHI_OFFSET_C = 32'h00120000",
                                           "CHI_BLK_CHI_OFFSET_C = 32'h00121000"), "CHI_BLK_CHI_OFFSET"),
        ("SV package feature bit", _plant(base, SV_PACKAGE, "CHI_FEATURES_RELOAD_LSB_C = 32'd5",
                                          "CHI_FEATURES_RELOAD_LSB_C = 32'd6"), "CHI_FEATURES_RELOAD_LSB"),
        ("SV package table member", _plant(base, SV_PACKAGE, "CHI_BLK_MOVER_IDENT_C, CHI_BLK_CHI_IDENT_C",
                                           "CHI_BLK_CHI_IDENT_C, CHI_BLK_CHI_IDENT_C"), "BLK_IDENT_TBL"),
        ("reference page register offset", _plant(base, PAGE, "| `CHI_REG_IRQ_ENABLE` | `0x24` |",
                                                  "| `CHI_REG_IRQ_ENABLE` | `0x20` |"), "CHI_REG_IRQ_ENABLE"),
        ("reference page directory stride", _plant(base, PAGE, "| `CHI_DIR_STRIDE` | `0x10` |",
                                                   "| `CHI_DIR_STRIDE` | `0x8` |"), "CHI_DIR_STRIDE"),
        ("reference page extra constant", _plant(base, PAGE, "| `CHI_MAGIC` | `0x4348` |",
                                                 "| `CHI_MAGIC` | `0x4348` |\n| `CHI_MAGIC2` | `0x1` |"),
         "CHI_MAGIC2 is not in the contract"),
    ]


def _contract_arms() -> list[tuple[str, str, str]]:
    """(arm, YAML substitution old, new): each must make load() refuse."""
    return [
        ("overlapping blocks", "    offset: 0x110000\n", "    offset: 0x100000\n"),
        ("block not aligned to its size", "    offset: 0x120000\n", "    offset: 0x120800\n"),
        ("directory entry outside the window", "    offset: 0x120000\n", "    offset: 0x200000\n"),
        ("block size not a power of two", "    bytes: 0x10000\n", "    bytes: 0x18000\n"),
        ("duplicate block identifier", "    ident: 3\n", "    ident: 2\n"),
        ("feature bit without a source", "{name: RELOAD, bit: 5, source: RELOAD_P,", "{name: RELOAD, bit: 5,"),
        ("feature bit with a source and reserved", "{name: HOST_NET, bit: 7, reserved: true,",
         "{name: HOST_NET, bit: 7, reserved: true, source: HOST_NET_P,"),
        ("two features on one bit", "{name: RELOAD, bit: 5,", "{name: RELOAD, bit: 4,"),
        ("block present on a reserved feature", "    present: MOVER\n", "    present: PCM_CHANNEL\n"),
        ("interrupt from nothing", "{name: PHY, bit: 2, from: PHY_PINS,", "{name: PHY, bit: 2, from: PHY,"),
        ("overlapping field", "- {name: CPU, lsb: 4, width: 4,", "- {name: CPU, lsb: 2, width: 4,"),
        ("field leaves its word", "- {name: MAGIC, lsb: 16, width: 16,", "- {name: MAGIC, lsb: 17, width: 16,"),
        ("register outside its space", "  - name: BUS_ERR\n    offset: 0x034", "  - name: BUS_ERR\n    offset: 0x040"),
        ("two registers on one offset", "  - name: BUS_ERR\n    offset: 0x034", "  - name: BUS_ERR\n    offset: 0x030"),
        ("enum value wider than its field", "- {name: ZYNQ_PS, value: 1,", "- {name: ZYNQ_PS, value: 16,"),
        ("PHY pin slots run into the directory", "  slots: 4\n", "  slots: 65\n"),
        ("PHY pin register past its stride", "  stride: 0x04\n  slots: 4", "  stride: 0x02\n  slots: 4"),
        ("directory past the block", "  entries: 16 ", "  entries: 256 "),
        ("magic wider than its field", "magic: 0x4348 ", "magic: 0x14348 "),
    ]


def _run_arms(contract: Contract) -> int:
    """Run the output arms and the contract arms; return how many failed to bite."""
    failures = 0
    for arm, planted, needle in _output_arms(contract):
        found = crosscheck(contract, planted)
        bit = any(needle in f for f in found)
        print(f"[{'ok' if bit else 'FAIL'}] planted {arm}: {found[0] if found else 'NOTHING FOUND'}")
        failures += not bit
    text = CONTRACT.read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="chi-selftest-") as tmp:
        planted_path = Path(tmp) / "chi.yaml"
        for arm, old, new in _contract_arms():
            if text.count(old) != 1:
                print(f"[FAIL] contract arm {arm}: fixture does not occur exactly once")
                failures += 1
                continue
            planted_path.write_text(text.replace(old, new), encoding="utf-8")
            try:
                load(planted_path)
                print(f"[FAIL] contract arm {arm}: accepted")
                failures += 1
            except ContractError as exc:
                print(f"[ok] contract arm {arm}: refused ({exc})")
    return failures


def _drift_arms(contract: Contract, soc_text: str) -> int:
    """--check on a scratch tree: clean as generated, then one byte added to each output, then one output
    missing; each defect must be named by its path. Return how many arms failed."""
    failures = 0
    with tempfile.TemporaryDirectory(prefix="chi-drift-") as tmp:
        root = Path(tmp)
        (root / SOC).parent.mkdir(parents=True)
        (root / SOC).write_text(soc_text, encoding="utf-8")
        write_all(contract, root, report=False)
        clean = check_drift(contract, root)
        print(f"[{'ok' if not clean else 'FAIL'}] drift control: a freshly written tree checks clean")
        failures += bool(clean)
        for path, text in generate(contract).items():
            (root / path).write_text(text + " ", encoding="utf-8")
            found = check_drift(contract, root)
            bit = any(f.startswith(f"{path}: differs") for f in found)
            print(f"[{'ok' if bit else 'FAIL'}] drift arm hand edit of {path}: {found[0] if found else 'NOTHING'}")
            failures += not bit
            (root / path).unlink()
            found = check_drift(contract, root)
            bit = any(f.startswith(f"{path}: missing") for f in found)
            print(f"[{'ok' if bit else 'FAIL'}] drift arm {path} missing: {found[0] if found else 'NOTHING'}")
            failures += not bit
            (root / path).write_text(text, encoding="utf-8")
    return failures


def _layout_arms(contract: Contract, soc_text: str) -> int:
    """The window and the SoC each moved off today's map: both must be named; return how many were not."""
    moved = dataclasses.replace(contract, blocks=tuple(
        dataclasses.replace(b, offset=b.offset + 0x8000) if b.name == "MBX" else b for b in contract.blocks))
    soc_moved = re.sub(r"^CTRL_MBX_BASE = 0x9010_0000", "CTRL_MBX_BASE = 0x9020_0000", soc_text, flags=re.M)
    soc_wider = re.sub(r"^MILAN_CSR_SIZE = 0x0001_0000", "MILAN_CSR_SIZE = 0x0002_0000", soc_text, flags=re.M)
    arms = (("mailbox block moved in the contract", moved, soc_text, "blocks.MBX"),
            ("mailbox base moved in the SoC", contract, soc_moved, "blocks.MBX"),
            ("CSR window widened in the SoC", contract, soc_wider, "blocks.CSR"),
            ("SoC constants absent", contract, "X = 1\n", "cannot be compared"))
    failures = 0
    for arm, variant, soc, needle in arms:
        found = layout_findings(variant, soc)
        bit = any(needle in f for f in found)
        print(f"[{'ok' if bit else 'FAIL'}] layout arm {arm}: {found[0] if found else 'NOTHING FOUND'}")
        failures += not bit
    return failures


def selftest() -> int:
    """Every arm must bite, and the generated outputs and today's layout must pass."""
    contract = load()
    soc_text = (REPO / SOC).read_text(encoding="utf-8")
    clean = crosscheck(contract, generate(contract)) + layout_findings(contract, soc_text)
    print(f"[{'ok' if not clean else 'FAIL'}] positive control: generated outputs cross-check clean and the "
          f"window keeps {SOC}'s map{': ' + clean[0] if clean else ''}")
    failures = int(bool(clean)) + _run_arms(contract)
    failures += _drift_arms(contract, soc_text) + _layout_arms(contract, soc_text)
    print(f"selftest: {failures} arm(s) failed")
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    """Parse the command line and run the selected modes."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--write", action="store_true", help="write every output")
    ap.add_argument("--check", action="store_true", help="fail when a tracked output drifted or an offset moved")
    ap.add_argument("--crosscheck", action="store_true", help="compare the tracked outputs name by name")
    ap.add_argument("--selftest", action="store_true", help="prove the checks can fail")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    try:
        contract = load()
    except ContractError as exc:
        print(f"REFUSED: {exc}")
        return 2
    findings: list[str] = []
    if args.write:
        write_all(contract)
    if args.check or not (args.write or args.crosscheck):
        findings += check_drift(contract)
    if args.crosscheck:
        findings += crosscheck(contract, tracked_texts())
    for f in findings:
        print(f"[FAIL] {f}")
    print(f"gen_chi: {len(findings)} finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
