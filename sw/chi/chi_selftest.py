# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""chi_selftest.py - proves that every check of gen_chi.py can fail (``gen_chi.py --selftest``).

Each arm plants one defect and requires the check that owns it to name it.
A defect the checks accept is a failed arm, and the run exits 1.

  positive control  The generated outputs cross-check clean and the window
                    keeps the SoC's map.
  output arms       One substitution in a copy of the generated outputs; the
                    cross-check must report the name given.
  contract arms     Substitutions in a copy of chi.yaml; load() must refuse
                    it, and its message must name the rule that refused it,
                    so an arm cannot pass on another rule by accident.
  drift arms        A scratch tree written by --write must gate clean. Then
                    each output gets a trailing byte, then a carriage return
                    before its first line feed, then goes missing; the gate
                    must exit 1 and name the output's path each time.
  layout arms       The window or the SoC moved off today's map; the layout
                    comparison must name the block.
  directory walk    A host walks the directory model using only the field
                    constants of the generated C header. It finds the mover
                    gated by its feature bit, absent and then present, and
                    the CHI block unconditional. The same walk on a header
                    whose BLOCK word has no FEATURE field must fail.
"""

from __future__ import annotations

import contextlib
import dataclasses
import io
import re
import tempfile
from pathlib import Path

from chi_check import SOC, check_drift, crosscheck, gate, generate, layout_findings, parse_c, write_all
from chi_emit import C_HEADER, PAGE, SV_PACKAGE
from chi_model import CONTRACT, DISCOVERY_BLOCK, REPO, Contract, ContractError, directory_words, load

#: A YAML substitution: (text that occurs exactly once, its replacement).
Edit = tuple[str, str]


def _plant(texts: dict[str, str], path: str, old: str, new: str) -> dict[str, str]:
    """A copy of the outputs with one substitution, refused if it does not occur exactly once."""
    if texts[path].count(old) != 1:
        raise AssertionError(f"self-test fixture {old!r} does not occur exactly once in {path}")
    planted = dict(texts)
    planted[path] = texts[path].replace(old, new)
    return planted


def _output_arms(contract: Contract) -> list[tuple[str, dict[str, str], str]]:
    """(arm, planted outputs, the text the cross-check must report)."""
    base = generate(contract)
    response = next(text for rule_id, text in contract.bus_rules if rule_id == "RESPONSE")
    arms = [
        ("C header field moved", C_HEADER, "#define CHI_HOST_CPU_LSB 4u", "#define CHI_HOST_CPU_LSB 5u",
         "CHI_HOST_CPU_LSB"),
        ("C header constant dropped", C_HEADER, "#define CHI_RELOAD_KEY 0x524C4F44u\n", "", "CHI_RELOAD_KEY"),
        ("C header table order", C_HEADER, "{ CHI_BLK_CSR_OFFSET, CHI_BLK_MBX_OFFSET,",
         "{ CHI_BLK_MBX_OFFSET, CHI_BLK_CSR_OFFSET,", "BLK_OFFSET_TBL"),
        ("SV package block offset", SV_PACKAGE, "CHI_BLK_CHI_OFFSET_C = 32'h00120000",
         "CHI_BLK_CHI_OFFSET_C = 32'h00121000", "CHI_BLK_CHI_OFFSET"),
        ("SV package feature bit", SV_PACKAGE, "CHI_FEATURES_RELOAD_LSB_C = 32'd5",
         "CHI_FEATURES_RELOAD_LSB_C = 32'd6", "CHI_FEATURES_RELOAD_LSB"),
        ("SV package table member", SV_PACKAGE, "CHI_BLK_MOVER_IDENT_C, CHI_BLK_CHI_IDENT_C",
         "CHI_BLK_CHI_IDENT_C, CHI_BLK_CHI_IDENT_C", "BLK_IDENT_TBL"),
        ("SV package table range reversed", SV_PACKAGE, "CHI_BLK_OFFSET_TBL_C [CHI_N_BLOCKS_C]",
         "CHI_BLK_OFFSET_TBL_C [CHI_N_BLOCKS_C-1:0]", "CHI_BLK_OFFSET_TBL_C is declared [CHI_N_BLOCKS_C-1:0]"),
        ("SV package directory FEATURE field moved", SV_PACKAGE, "CHI_DIR_BLOCK_FEATURE_LSB_C = 32'd16",
         "CHI_DIR_BLOCK_FEATURE_LSB_C = 32'd17", "CHI_DIR_BLOCK_FEATURE_LSB"),
        ("reference page register offset", PAGE, "| `CHI_REG_IRQ_ENABLE` | `0x24` |",
         "| `CHI_REG_IRQ_ENABLE` | `0x20` |", "CHI_REG_IRQ_ENABLE"),
        ("reference page directory stride", PAGE, "| `CHI_DIR_STRIDE` | `0x10` |", "| `CHI_DIR_STRIDE` | `0x8` |",
         "CHI_DIR_STRIDE"),
        ("reference page extra constant", PAGE, "| `CHI_MAGIC` | `0x4348` |",
         "| `CHI_MAGIC` | `0x4348` |\n| `CHI_MAGIC2` | `0x1` |", "CHI_MAGIC2 is not in the contract"),
        ("reference page attaches at another CHI_ID", PAGE, "Read `CHI_ID` at `0x120000`",
         "Read `CHI_ID` at `0x12001C`", "attach step 2: CHI_ID"),
        ("reference page attach skips the CSR major", PAGE, " Read `VERSION` at `0x000004` and refuse a major "
         "(`VERSION[31:16]`) the host was not built against.", "", "attach step 1: the CSR VERSION major"),
        ("reference page versions table moves CHI_ID", PAGE, "| `CHI_ID` | CHI block, offset `0x000` |",
         "| `CHI_ID` | CHI block, offset `0x01C` |", "versions: CHI_ID"),
        ("reference page drops the response rule", PAGE, f"- {response}\n", "", "bus rule RESPONSE"),
    ]
    return [(arm, _plant(base, path, old, new), needle) for arm, path, old, new, needle in arms]


def _contract_arms() -> list[tuple[str, tuple[Edit, ...], str]]:
    """(arm, YAML substitutions, a text of the refusal): each must make load() refuse with that text."""
    phy_int = ('{name: PHY_INT, lsb: 5, width: 1, doc: "1 while the PHY asserts its interrupt (read only); the shell '
               'inverts an active-low pin"}')
    phy_int_5dda03e9 = "{name: PHY_INT, lsb: 5, width: 1, doc: the PHY's interrupt output, active (read only)}"
    feature = ('        - {name: FEATURE, lsb: 16, width: 8, doc: "the CHI_FEATURES bit that gates the block, or '
               'feature_always"}\n')
    return [
        ("overlapping blocks", (("    offset: 0x110000\n", "    offset: 0x100000\n"),), "overlaps blocks.MBX"),
        ("block not aligned to its size", (("    offset: 0x120000\n", "    offset: 0x120800\n"),), "at 0x120800"),
        ("directory entry outside the window", (("    offset: 0x120000\n", "    offset: 0x200000\n"),),
         "leaves the 0x200000-byte window"),
        ("block size not a power of two", (("    bytes: 0x10000\n", "    bytes: 0x18000\n"),), "0x18000 bytes"),
        ("duplicate block identifier", (("    ident: 3\n", "    ident: 2\n"),), "ident 2 is also"),
        ("CSR and MBX relocated together", (("    offset: 0x000000\n", "    offset: 0x030000\n"),
                                            ("    offset: 0x100000\n", "    offset: 0x130000\n")),
         "must sit at the window's origin"),
        ("MBX size given as a smaller literal", (("    bytes: mailbox\n", "    bytes: 0x4000\n"),), "only its"),
        ("MBX size given as an equal literal", (("    bytes: mailbox\n", "    bytes: 0x8000\n"),), "only its"),
        ("block reference that is no file", (("plat/mbx_dma.h\n", "plat/mbx_dma.hh\n"),), "is not a file"),
        ("CHI_ID moved to a free offset", (("  - name: ID\n    offset: 0x000\n", "  - name: ID\n    offset: 0x01C\n"),),
         "CHI_ID must sit at offset 0x000"),
        ("CHI_ID MAJOR and MINOR swapped", (("{name: MINOR, lsb: 0,", "{name: MINOR, lsb: 8,"),
                                           ("{name: MAJOR, lsb: 8,", "{name: MAJOR, lsb: 0,")),
         "differ from the mailbox ID's"),
        ("feature bit without a source", (("{name: RELOAD, bit: 5, source: RELOAD_P,", "{name: RELOAD, bit: 5,"),),
         "not neither"),
        ("feature bit with a source and reserved", (("{name: HOST_NET, bit: 7, reserved: true,",
                                                     "{name: HOST_NET, bit: 7, reserved: true, source: HOST_NET_P,"),),
         "not both"),
        ("feature source null", (("source: MOVER_P,", "source: null,"),), "None is not an identifier"),
        ("feature source blank", (("source: MOVER_P,", 'source: "  ",'),), "'  ' is not an identifier"),
        ("feature reserved given as a quoted false", (("{name: HOST_NET, bit: 7, reserved: true,",
                                                       '{name: HOST_NET, bit: 7, reserved: "false",'),),
         "is not the YAML boolean true"),
        ("two features on one bit", (("{name: RELOAD, bit: 5,", "{name: RELOAD, bit: 4,"),),
         "registers.FEATURES.RELOAD: overlaps another field"),
        ("block present on a reserved feature", (("    present: MOVER\n", "    present: PCM_CHANNEL\n"),),
         "nor a sourced feature"),
        ("interrupt from nothing", (("{name: PHY, bit: 2, from: PHY_PINS,", "{name: PHY, bit: 2, from: PHY,"),),
         "names no block"),
        ("unknown key in a field", (('{name: MS, lsb: 0, width: 16, doc: "age in ms, saturating at 0xFFFF"}',
                                     '{name: MS, lsb: 0, width: 16, doc: "x", widht: 3}'),), "['widht']"),
        ("unquoted comma in a doc", (('doc: "refusals, saturating at 0xFFFF"}',
                                      'doc: refusals, saturating at 0xFFFF}'),), "['saturating at 0xFFFF']"),
        ("unquoted comma in the PHY interrupt doc", ((phy_int, phy_int_5dda03e9),), "['active (read only)']"),
        ("blank doc", (('doc: "the host\'s pass counter"', 'doc: "  "'),), "is not a non-blank text"),
        ("number given as a boolean", (("    ident: 3\n", "    ident: true\n"),), "True is not an integer"),
        ("overlapping field", (("- {name: CPU, lsb: 4, width: 4,", "- {name: CPU, lsb: 2, width: 4,"),),
         "overlaps another field"),
        ("field leaves its word", (("- {name: MAGIC, lsb: 16, width: 16,", "- {name: MAGIC, lsb: 17, width: 16,"),),
         "leave the 32-bit word"),
        ("register outside its space", (("  - name: BUS_ERR\n    offset: 0x034",
                                         "  - name: BUS_ERR\n    offset: 0x040"),), "is not a word below 0x40"),
        ("two registers on one offset", (("  - name: BUS_ERR\n    offset: 0x034",
                                          "  - name: BUS_ERR\n    offset: 0x030"),), "is also HOST_AGE"),
        ("enum value wider than its field", (("- {name: ZYNQ_PS, value: 1,", "- {name: ZYNQ_PS, value: 16,"),),
         "do not fit 4 bits"),
        ("PHY pin slots run into the directory", (("  slots: 8\n", "  slots: 65\n"),), "past the directory"),
        ("PHY pin slots fewer than SHAPE.INTERFACES reports", (("  slots: 8\n", "  slots: 6\n"),),
         "SHAPE.INTERFACES can report 7"),
        ("PHY pin stride below one word", (("  stride: 0x04\n  slots: 8", "  stride: 0x02\n  slots: 8"),),
         "at least one word"),
        ("directory word past its stride", (("    - name: BYTES\n      offset: 0x8\n",
                                             "    - name: BYTES\n      offset: 0x10\n"),), "not a word below 0x10"),
        ("directory BLOCK word without FEATURE", ((feature, ""),), "fields ['IDENT', 'PRESENT']"),
        ("unconditional FEATURE value on a feature bit", (("feature_always: 0xFF\n", "feature_always: 0x1F\n"),),
         "is a feature bit"),
        ("directory past the block", (("  entries: 16 ", "  entries: 256 "),), "past the 0x1000-byte CHI block"),
        ("magic wider than its field", (("magic: 0x4348 ", "magic: 0x14348 "),), "does not fit ID.MAGIC"),
        ("bus rule missing", (("  - id: RESPONSE\n", "  - id: RESPONSES\n"),), "bus_rules: ids"),
        ("response rule without its response code", (("completes with OKAY on AXI4-Lite and with ACK on Wishbone, ",
                                                       "completes "),), "bus_rules.RESPONSE"),
        ("interrupt rule with another sense", (("level-sensitive and active high", "level-sensitive and active low"),),
         "['active high']"),
        ("byte-order rule without the order", (("The window is little-endian on every host.", ""),),
         "['little-endian']"),
    ]


def _report(ok: bool, label: str, detail: str) -> int:
    """Print one arm's result; 1 when it failed."""
    print(f"[{'ok' if ok else 'FAIL'}] {label}: {detail}")
    return int(not ok)


def _run_output_arms(contract: Contract) -> int:
    """Each planted output must be named by the cross-check; return how many were not."""
    failures = 0
    for arm, planted, needle in _output_arms(contract):
        found = [f for f in crosscheck(contract, planted) if needle in f]
        failures += _report(bool(found), f"output arm {arm}", found[0] if found else "NOT NAMED")
    return failures


def _run_contract_arms() -> int:
    """Each planted contract must be refused by the rule its arm names; return how many were not."""
    text = CONTRACT.read_text(encoding="utf-8")
    failures = 0
    with tempfile.TemporaryDirectory(prefix="chi-selftest-") as tmp:
        planted_path = Path(tmp) / CONTRACT.name
        for arm, edits, needle in _contract_arms():
            planted = text
            for old, new in edits:
                if planted.count(old) != 1:
                    raise AssertionError(f"contract arm {arm}: fixture {old!r} does not occur exactly once")
                planted = planted.replace(old, new)
            planted_path.write_text(planted, encoding="utf-8")
            try:
                load(planted_path)
                failures += _report(False, f"contract arm {arm}", "ACCEPTED")
            except ContractError as exc:
                failures += _report(needle in str(exc), f"contract arm {arm}", f"refused ({exc})")
    return failures


def _gate_quietly(contract: Contract, root: Path) -> tuple[int, str]:
    """The CI gate (--check --crosscheck) on a scratch tree: its exit code and what it printed."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = gate(contract, root)
    return code, out.getvalue()


def _run_drift_arms(contract: Contract, soc_text: str) -> int:
    """Every edit of a freshly written scratch tree must make the gate exit 1 and name the output."""
    failures = 0
    with tempfile.TemporaryDirectory(prefix="chi-drift-") as tmp:
        root = Path(tmp)
        (root / SOC).parent.mkdir(parents=True)
        (root / SOC).write_text(soc_text, encoding="utf-8")
        write_all(contract, root, report=False)
        code, printed = _gate_quietly(contract, root)
        failures += _report(code == 0, "drift control", f"a freshly written tree gates with exit {code}")
        for path, text in generate(contract).items():
            exact = text.encode("utf-8")
            for edit, data in (("one byte appended", exact + b" "), ("CR before the first LF", exact.replace(
                    b"\n", b"\r\n", 1)), ("missing", None)):
                target = root / path
                if data is None:
                    target.unlink()
                else:
                    target.write_bytes(data)
                code, printed = _gate_quietly(contract, root)
                bit = code == 1 and f"[FAIL] {path}: " in printed
                failures += _report(bit, f"drift arm {path} {edit}", f"gate exit {code}")
                target.write_bytes(exact)
        found = check_drift(contract, root)
        failures += _report(not found, "drift control after the arms", "the restored tree checks clean")
    return failures


def _moved(contract: Contract, offsets: dict[str, int]) -> Contract:
    """The contract with some blocks at other offsets, built without load()'s rules (layout arms only)."""
    return dataclasses.replace(contract, blocks=tuple(dataclasses.replace(b, offset=offsets.get(b.name, b.offset))
                                                      for b in contract.blocks))


def _run_layout_arms(contract: Contract, soc_text: str) -> int:
    """The window and the SoC each moved off today's map: each must be named; return how many were not."""
    soc_moved = re.sub(r"^CTRL_MBX_BASE = 0x9010_0000", "CTRL_MBX_BASE = 0x9020_0000", soc_text, flags=re.M)
    soc_wider = re.sub(r"^MILAN_CSR_SIZE = 0x0001_0000", "MILAN_CSR_SIZE = 0x0002_0000", soc_text, flags=re.M)
    arms = (("mailbox block moved in the contract", _moved(contract, {"MBX": 0x108000}), soc_text, "blocks.MBX"),
            ("CSR and MBX relocated together", _moved(contract, {"CSR": 0x030000, "MBX": 0x130000}), soc_text,
             "blocks.CSR: at 0x30000"),
            ("mailbox base moved in the SoC", contract, soc_moved, "blocks.MBX"),
            ("CSR window widened in the SoC", contract, soc_wider, "blocks.CSR: 0x10000 bytes"),
            ("SoC constants absent", contract, "X = 1\n", "cannot be compared"))
    failures = 0
    for arm, variant, soc, needle in arms:
        found = [f for f in layout_findings(variant, soc) if needle in f]
        failures += _report(bool(found), f"layout arm {arm}", found[0] if found else "NOT NAMED")
    return failures


def walk_directory(header: str, words: dict[int, int]) -> list[dict[str, int]]:
    """Decode a directory as a host does, from `words` (offset in the CHI block -> word) and only the C header's
    constants: per entry IDENT, FEATURE, PRESENT, OFFSET and BYTES. KeyError when the header lacks a constant."""
    c, _ = parse_c(header)
    entries = []
    for n in range(c["N_BLOCKS"]):
        entry = c["DIR_BASE"] + n * c["DIR_STRIDE"]
        block = words[entry + c["DIR_REG_BLOCK"]]
        decoded = {name: block >> c[f"DIR_BLOCK_{name}_LSB"] & ((1 << c[f"DIR_BLOCK_{name}_WIDTH"]) - 1)
                   for name in ("IDENT", "FEATURE", "PRESENT")}
        entries.append(decoded | {"OFFSET": words[entry + c["DIR_REG_OFFSET"]],
                                  "BYTES": words[entry + c["DIR_REG_BYTES"]]})
    return entries


def _walk_findings(header: str, contract: Contract) -> list[str]:
    """What a host walking the directory with only the header's constants gets wrong, MOVER clear then set."""
    c, _ = parse_c(header)
    findings = []
    for mover in (0, 1):
        features = mover << c["FEATURES_MOVER_LSB"]
        try:
            entries = {e["IDENT"]: e for e in walk_directory(header, directory_words(contract, features))}
        except KeyError as exc:
            return [f"the header has no {exc}; a host cannot decode the directory"]
        want = {c["BLK_MOVER_IDENT"]: (c["FEATURES_MOVER_LSB"], mover, c["BLK_MOVER_OFFSET"]),
                c[f"BLK_{DISCOVERY_BLOCK}_IDENT"]: (c["FEATURE_ALWAYS"], 1, c[f"BLK_{DISCOVERY_BLOCK}_OFFSET"])}
        for ident, (feature, present, offset) in want.items():
            got = entries.get(ident, {})
            if (got.get("FEATURE"), got.get("PRESENT"), got.get("OFFSET")) != (feature, present, offset):
                findings.append(f"MOVER={mover}: entry ident {ident} decodes {got}, want FEATURE {feature}, "
                                f"PRESENT {present}, OFFSET {offset:#x}")
        for e in entries.values():
            if e["FEATURE"] != c["FEATURE_ALWAYS"] and e["PRESENT"] != features >> e["FEATURE"] & 1:
                findings.append(f"MOVER={mover}: ident {e['IDENT']} PRESENT disagrees with its feature bit")
    return findings


def _run_walk(contract: Contract) -> int:
    """The directory walk on the generated header must be clean, and on a header without FEATURE must fail."""
    header = generate(contract)[C_HEADER]
    clean = _walk_findings(header, contract)
    failures = _report(not clean, "directory walk", clean[0] if clean else
                       "the mover decodes gated by its feature bit, absent then present; the CHI block unconditional")
    stripped = re.sub(r"^#define CHI_DIR_BLOCK_FEATURE_\w+ .*\n", "", header, flags=re.M)
    found = _walk_findings(stripped, contract)
    return failures + _report(bool(found), "directory walk arm BLOCK word without FEATURE",
                              found[0] if found else "NOT NAMED")


def selftest(contract: Contract) -> int:
    """Every arm must bite, and the generated outputs and today's layout must pass; 1 when an arm failed."""
    soc_text = (REPO / SOC).read_text(encoding="utf-8")
    clean = crosscheck(contract, generate(contract)) + layout_findings(contract, soc_text)
    failures = _report(not clean, "positive control", clean[0] if clean else
                       f"generated outputs cross-check clean and the window keeps {SOC}'s map")
    failures += _run_output_arms(contract) + _run_contract_arms()
    failures += _run_drift_arms(contract, soc_text) + _run_layout_arms(contract, soc_text) + _run_walk(contract)
    print(f"selftest: {failures} arm(s) failed")
    return 1 if failures else 0
