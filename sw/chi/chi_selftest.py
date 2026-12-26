# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""chi_selftest.py - proves that every check of gen_chi.py can fail (``gen_chi.py --selftest``).

Each arm plants one defect and requires the check that owns it to name it.
A defect the checks accept is a failed arm, and so is an arm whose fixture is
no longer there: it is reported by name and the other arms still run. The run
exits 1 when any arm failed.

  controls          The generated outputs cross-check clean and the window
                    keeps the SoC's map; chi.yaml re-serialized from its
                    parsed tree still loads, so node arms change only what
                    they name; the CSR interrupt expression read from the RTL
                    is high only when a status bit is also masked in; the
                    window map sends the mailbox rings to the MBX block and a
                    gap between blocks to no block.
  output arms       One substitution in a copy of the generated outputs; the
                    cross-check must report the text given.
  contract arms     load() must refuse a changed chi.yaml with a message that
                    names the rule that refused it, so an arm cannot pass on
                    another rule by accident. Node arms change a value of the
                    parsed tree, found by key and by entry name, and write it
                    back; text arms change the text itself, for the defects
                    that live in the YAML syntax (an unquoted comma, a key
                    given twice, a syntax error).
  wrapper arms      KL_chi_top is derived from KL_chi_core's port list (and
                    the mailbox's): a core whose host port is missing or
                    differs in width, whose port shares a mailbox port's
                    name, which lacks a port both modules share, or which
                    holds a port or parameter line the reader does not
                    understand must be refused by name (TopError), never
                    emitted from a list read wrongly.
  drift arms        A scratch tree written by --write must gate clean. Then
                    each output gets a trailing byte, a carriage return
                    before its first line feed, a byte that is not UTF-8, and
                    goes missing; the gate must exit 1 and name its path.
  command arms      The gen_chi.py command itself on a scratch tree: with the
                    page absent it exits 1 naming the page, --write brings it
                    back and the gate is then clean; a contract with a YAML
                    syntax error, or one whose constant names collide, exits 2.
  layout arms       The window or the SoC moved off today's map; the layout
                    comparison must name the block.
  VERSION arms      A copy of the CSR block that serves another word than its
                    VERSION, in an all-fabric or only in a split image; the
                    reader of the CSR facts must refuse it.
  directory walk    A host walks the directory model using only the constants
                    of the generated C header, for as many entries as
                    DIR_COUNT reads. It finds the mover gated by its feature
                    bit, absent and then present, and the CHI block
                    unconditional; a later image's extra entry is walked too,
                    and a count past the directory's room is refused. The same
                    walk on a header whose BLOCK word has no FEATURE field
                    must fail.
"""

from __future__ import annotations

import contextlib
import dataclasses
import io
import json
import re
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

import csr_rtl
from chi_check import SOC, check_drift, crosscheck, gate, generate, layout_findings, parse_c, write_all
from chi_model import (C_HEADER, CONTRACT, CORE, DISCOVERY_BLOCK, OUTPUT_PATHS, PAGE, REPO, SV_PACKAGE, WRAPPER,
                       Contract, ContractError, directory_words, load, parse_yaml, window_target)
from chi_top import TopError, emit_sv_wrapper


class Drop:
    """The value of a node arm that removes the node it names."""


#: A node arm's value: a new value, Drop to remove the node, or a function of the old value (see _sub).
Value = Any
#: A node arm: (arm, ((path, value), ...), a text of the refusal). A path is keys and entry names, from the root.
NodeArm = tuple[str, tuple[tuple[tuple[str, ...], Value], ...], str]


def _sub(old: str, new: str) -> Callable[[str], str]:
    """A node value that replaces `old` in the current text, refused when the text no longer holds it."""
    def edit(text: str) -> str:
        """`text` with `old` replaced."""
        if text.count(old) != 1:
            raise LookupError(f"{old!r} does not occur once")
        return text.replace(old, new)
    return edit


def _report(ok: bool, label: str, detail: str) -> int:
    """Print one arm's result; 1 when it failed."""
    print(f"[{'ok' if ok else 'FAIL'}] {label}: {detail}")
    return int(not ok)


# ---- output arms -------------------------------------------------------------------------------------------------

def _plant(texts: dict[str, str], path: str, old: str, new: str) -> dict[str, str] | None:
    """A copy of the outputs with one substitution, or None when `old` does not occur exactly once."""
    if texts[path].count(old) != 1:
        return None
    planted = dict(texts)
    planted[path] = texts[path].replace(old, new)
    return planted


def _output_arms(contract: Contract) -> list[tuple[str, str, str, str, str]]:
    """(arm, output, old, new, the text the cross-check must report)."""
    response = next(text for rule_id, text in contract.bus_rules if rule_id == "RESPONSE")
    return [
        ("C header field moved", C_HEADER, "#define CHI_HOST_CPU_LSB 4u", "#define CHI_HOST_CPU_LSB 5u",
         "CHI_HOST_CPU_LSB"),
        ("C header constant dropped", C_HEADER, "#define CHI_RELOAD_KEY 0x524C4F44u\n", "", "CHI_RELOAD_KEY"),
        ("C header table order", C_HEADER, "{ CHI_BLK_CSR_OFFSET, CHI_BLK_MBX_OFFSET,",
         "{ CHI_BLK_MBX_OFFSET, CHI_BLK_CSR_OFFSET,", "table CHI_BLK_OFFSET_TBL lists"),
        ("C header table member without its prefix", C_HEADER, "{ CHI_BLK_CSR_FEATURE, CHI_BLK_MBX_FEATURE,",
         "{ CHI_BLK_CSR_FEATURE, BLK_MBX_FEATURE,", "table CHI_BLK_FEATURE_TBL lists"),
        ("SV package block offset", SV_PACKAGE, "CHI_BLK_CHI_OFFSET_C = 32'h00120000",
         "CHI_BLK_CHI_OFFSET_C = 32'h00121000", "CHI_BLK_CHI_OFFSET"),
        ("SV package feature bit", SV_PACKAGE, "CHI_FEATURES_RELOAD_LSB_C = 32'd5",
         "CHI_FEATURES_RELOAD_LSB_C = 32'd6", "CHI_FEATURES_RELOAD_LSB"),
        ("SV package table member", SV_PACKAGE, "CHI_BLK_MOVER_IDENT_C, CHI_BLK_CHI_IDENT_C",
         "CHI_BLK_CHI_IDENT_C, CHI_BLK_CHI_IDENT_C", "table CHI_BLK_IDENT_TBL_C lists"),
        ("SV package table member without its suffix", SV_PACKAGE, "'{CHI_BLK_CSR_FEATURE_C, CHI_BLK_MBX_FEATURE_C,",
         "'{CHI_BLK_CSR_FEATURE_C, CHI_BLK_MBX_FEATURE,", "table CHI_BLK_FEATURE_TBL_C lists"),
        ("SV package table member without its prefix", SV_PACKAGE, "'{CHI_BLK_CSR_BYTES_C, CHI_BLK_MBX_BYTES_C,",
         "'{CHI_BLK_CSR_BYTES_C, BLK_MBX_BYTES_C,", "table CHI_BLK_BYTES_TBL_C lists"),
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
        ("reference page window row moves the CSR ID", PAGE, "`ID` (`MILN`) at `0x000`, `VERSION` at `0x004`",
         "`ID` (`MILN`) at `0x008`, `VERSION` at `0x004`", "window row: the CSR identity"),
        ("reference page attaches at another CHI_ID", PAGE, "Read `CHI_ID` at `0x120000`",
         "Read `CHI_ID` at `0x12001C`", "attach step 2: CHI_ID"),
        ("reference page attach skips the CSR major", PAGE, " Read `VERSION` at `0x000004` and refuse a major "
         "(`VERSION[31:16]`) the host was not built against.", "", "attach step 1: the CSR VERSION major"),
        ("reference page versions table moves CHI_ID", PAGE, "| `CHI_ID` | CHI block, offset `0x000` |",
         "| `CHI_ID` | CHI block, offset `0x01C` |", "versions: CHI_ID"),
        ("reference page drops the response rule", PAGE, f"- {response}\n", "", "bus rule RESPONSE"),
        ("reference page table cell with an unescaped pipe", PAGE, "| 1 | `CSR` | `CSR` | milan_csr's interrupt line, "
         "`\\|(", "| 1 | `CSR` | `CSR` | milan_csr's interrupt line, `|(", "table cells, its table has 4"),
        ("wrapper without a feature's source", WRAPPER, "parameter bit RELOAD_P = 1'b0,",
         "parameter bit RELOAD_Q = 1'b0,", "feature RELOAD's source RELOAD_P is not a parameter"),
    ]


def _run_output_arms(contract: Contract) -> int:
    """Each planted output must be named by the cross-check; return how many were not."""
    base = generate(contract)
    failures = 0
    for arm, path, old, new, needle in _output_arms(contract):
        planted = _plant(base, path, old, new)
        if planted is None:
            failures += _report(False, f"output arm {arm}", f"fixture {old!r} does not occur once in {path}")
            continue
        found = [f for f in crosscheck(contract, planted) if needle in f]
        failures += _report(bool(found), f"output arm {arm}", found[0] if found else "NOT NAMED")
    return failures


# ---- wrapper arms ------------------------------------------------------------------------------------------------

def _wrapper_arms() -> list[tuple[str, str, str, str]]:
    """(arm, old, new, the text the refusal must hold): one substitution in KL_chi_core.sv's text."""
    return [
        ("host port width differs", "output logic [MBX_ADDR_W_C-1:0]   mbx_addr_o,",
         "output logic [15:0]   mbx_addr_o,", "mbx_addr_o is [15:0] but host_addr_i is [MBX_ADDR_W_C-1:0]"),
        ("host port missing", "  input  wire                       mbx_irq_i,       //! the mailbox's interrupt line\n",
         "", "mbx_irq_i -> irq_o is missing from KL_chi_core"),
        ("port named like a mailbox port", "csr_irq_i,       //!", "link_up_i,       //!",
         "both modules have the port name(s) ['link_up_i']"),
        ("shared port missing", "ms_tick_p_i,     //! one-cycle", "ms_tock_p_i,     //! one-cycle",
         "ms_tick_p_i is not a port of both modules"),
        ("port line with an unpacked dimension", "csr_irq_i,       //!", "csr_irq_i [2],   //!",
         "a port line this reader does not understand"),
        ("two parameters on one line", "= 100,                  //! CHI_HOST.CTRL_MHZ",
         "= 100, CTRL_KHZ_P = 1,  //! CHI_HOST.CTRL_MHZ", "a parameter line this reader does not understand"),
    ]


def _run_wrapper_arms(contract: Contract) -> int:
    """Each damaged core must be refused with a message holding the arm's text; return how many were not."""
    core = (REPO / CORE).read_text(encoding="utf-8")
    failures = 0
    for arm, old, new, needle in _wrapper_arms():
        if core.count(old) != 1:
            failures += _report(False, f"wrapper arm {arm}", f"fixture {old!r} does not occur once in {CORE}")
            continue
        try:
            emit_sv_wrapper(contract, core.replace(old, new))
            failures += _report(False, f"wrapper arm {arm}", "EMITTED")
        except TopError as exc:
            failures += _report(needle in str(exc), f"wrapper arm {arm}", f"refused ({exc})")
    return failures


# ---- contract arms -----------------------------------------------------------------------------------------------

def _block_arms() -> list[NodeArm]:
    """The window's blocks and their sizes, places and references."""
    return [
        ("overlapping blocks", ((("blocks", "MOVER", "offset"), 0x100000),), "overlaps blocks.MBX"),
        ("block not aligned to its size", ((("blocks", "CHI", "offset"), 0x120800),), "at 0x120800"),
        ("block outside the window", ((("blocks", "CHI", "offset"), 0x200000),), "leaves the 0x200000-byte window"),
        ("block size not a power of two", ((("blocks", "CSR", "bytes"), 0x18000),), "0x18000 bytes"),
        ("duplicate block identifier", ((("blocks", "MOVER", "ident"), 2),), "ident 2 is also"),
        ("CSR and MBX relocated together", ((("blocks", "CSR", "offset"), 0x030000),
                                            (("blocks", "MBX", "offset"), 0x130000)),
         "must sit at the window's origin"),
        ("MBX size given as a smaller literal", ((("blocks", "MBX", "bytes"), 0x4000),), "only its"),
        ("MBX size given as an equal literal", ((("blocks", "MBX", "bytes"), 0x8000),), "only its"),
        ("block reference that is no file", ((("blocks", "MOVER", "reference"), _sub(".h", ".hh")),), "is not a file"),
        ("block present on a reserved feature", ((("blocks", "MOVER", "present"), "PCM_CHANNEL"),),
         "nor a sourced feature"),
        ("number given as a boolean", ((("blocks", "MOVER", "ident"), True),), "True is not an integer"),
    ]


def _identity_arms() -> list[NodeArm]:
    """CHI_ID, the CSR identity milan_csr.sv fixes, and the CSR interrupt line."""
    old_csr_irq = ("milan_csr's interrupt line, the OR of its IRQ_STATUS and IRQ_MASK; IRQ_MASK resets to 0, so a "
                   "host enables the CSR sources it wants there as well as here")
    return [
        ("CHI_ID moved to a free offset", ((("registers", "ID", "offset"), 0x01C),), "CHI_ID must sit at offset 0x000"),
        ("CHI_ID MAJOR and MINOR swapped", ((("registers", "ID", "fields", "MINOR", "lsb"), 8),
                                           (("registers", "ID", "fields", "MAJOR", "lsb"), 0)),
         "differ from the mailbox ID's"),
        ("magic wider than its field", ((("magic",), 0x14348),), "does not fit ID.MAGIC"),
        ("CSR ID on the VERSION word", ((("csr_identity", "id_offset"), 0x004),), "ID and VERSION are the same word"),
        ("CSR ID outside the CSR block", ((("csr_identity", "id_offset"), 0x10000),),
         "is not a word inside the 0x10000-byte CSR block"),
        ("CSR ID value other than the RTL's", ((("csr_identity", "id_value"), 0x4D494C4F),),
         "csr_identity.id_value: 0x4D494C4F, but hdl/common/csr/milan_csr.sv has 0x4D494C4E"),
        ("CSR VERSION offset other than the RTL's", ((("csr_identity", "version_offset"), 0x008),),
         "csr_identity.version_offset: 0x8, but"),
        ("CSR VERSION major placed other than the RTL's", ((("csr_identity", "major_lsb"), 8),),
         "csr_identity.major_lsb: 0x8, but"),
        ("CSR interrupt described as at 97ad5879", ((("interrupts", "CSR", "doc"), old_csr_irq),),
         "must state the line as |(IRQ_STATUS & IRQ_MASK)"),
    ]


def _reading_arms() -> list[NodeArm]:
    """The strict reader: sources, flags, keys, texts and flattened names."""
    return [
        ("feature bit without a source", ((("features", "RELOAD", "source"), Drop),), "not neither"),
        ("feature bit with a source and reserved", ((("features", "HOST_NET", "source"), "HOST_NET_P"),), "not both"),
        ("feature source null", ((("features", "MOVER", "source"), None),), "None is not an identifier"),
        ("feature source blank", ((("features", "MOVER", "source"), "  "),), "'  ' is not an identifier"),
        ("feature reserved given as a quoted false", ((("features", "HOST_NET", "reserved"), "false"),),
         "is not the YAML boolean true"),
        ("two features on one bit", ((("features", "RELOAD", "bit"), 4),),
         "registers.FEATURES.RELOAD: overlaps another field"),
        ("interrupt from nothing", ((("interrupts", "PHY", "from"), "PHY"),), "names no block"),
        ("unknown key in a field", ((("registers", "HOST_AGE", "fields", "MS", "doc"), "x"),
                                    (("registers", "HOST_AGE", "fields", "MS", "widht"), 3)),
         "==registers.HOST_AGE: unknown key(s) ['widht'] in a field"),
        ("unknown top-level key without the comma hint", ((("reload_keys",), 1),),
         "==chi.yaml: unknown key(s) ['reload_keys'] in a contract"),
        ("blank doc", ((("registers", "HOST_ALIVE", "fields", "COUNT", "doc"), "  "),), "is not a non-blank text"),
        ("constant names that collide", ((("enums", "CSR"), [{"name": "ID_VALUE", "value": 0, "doc": "x"}]),),
         "['CSR_ID_VALUE'] are each named twice"),
    ]


def _layout_arms_yaml() -> list[NodeArm]:
    """Registers, fields, the PHY pins and the directory."""
    return [
        ("overlapping field", ((("registers", "HOST", "fields", "CPU", "lsb"), 2),), "overlaps another field"),
        ("field leaves its word", ((("registers", "ID", "fields", "MAGIC", "lsb"), 17),), "leave the 32-bit word"),
        ("register outside its space", ((("registers", "BUS_ERR", "offset"), 0x040),), "is not a word below 0x40"),
        ("two registers on one offset", ((("registers", "BUS_ERR", "offset"), 0x030),), "is also HOST_AGE"),
        ("enum value wider than its field", ((("enums", "CPU", "ZYNQ_PS", "value"), 16),), "do not fit 4 bits"),
        ("PHY pin slots run into the directory", ((("phy_pins", "slots"), 65),), "past the directory"),
        ("SHAPE.INTERFACES too narrow for the PHY pin slots", ((("phy_pins", "slots"), 16),),
         "4 bits cannot count the 16 interfaces of the PHY pin slots"),
        ("PHY pin stride below one word", ((("phy_pins", "stride"), 2),), "at least one word"),
        ("directory word past its stride", ((("directory", "registers", "BYTES", "offset"), 0x10),),
         "not a word below 0x10"),
        ("directory BLOCK word without FEATURE", ((("directory", "registers", "BLOCK", "fields", "FEATURE"), Drop),),
         "fields ['IDENT', 'PRESENT']"),
        ("unconditional FEATURE value on a feature bit", ((("feature_always",), 0x1F),), "is a feature bit"),
        ("directory past the block", ((("directory", "entries"), 241),), "past the 0x1000-byte CHI block"),
        ("DIR_COUNT too narrow for the directory", ((("registers", "DIR_COUNT", "fields", "COUNT", "width"), 2),),
         "2 bits cannot count the directory's 16 entries"),
        ("DIR_COUNT renamed", ((("registers", "DIR_COUNT", "name"), "DIR_USED"),), "registers.DIR_COUNT: must exist"),
    ]


def _rule_arms() -> list[NodeArm]:
    """The bus rules: each must be present and state the words a host or a shell acts on."""
    return [
        ("bus rule missing", ((("bus_rules", "RESPONSE", "id"), "RESPONSES"),), "bus_rules: ids"),
        ("response rule without its response code", ((("bus_rules", "RESPONSE", "text"), _sub(
            "completes with OKAY on AXI4-Lite and with ACK on Wishbone, ", "completes ")),), "['OKAY', 'ACK']"),
        ("response rule as at 97ad5879", ((("bus_rules", "RESPONSE", "text"), _sub(
            "A refusal changes nothing on the bus; it has its own effects inside the block, a counter and, in the "
            "mailbox, `IRQ_STATUS.ERR`.", "A refusal is visible only in its counter.")),), "['its own effects']"),
        ("partial-write rule as at 97ad5879", ((("bus_rules", "PARTIAL_WRITE", "text"), _sub(
            ", counts them in its `BUS_ERR` and sets its sticky `IRQ_STATUS.ERR`, which holds the `MBX` interrupt "
            "source high while `IRQ_ENABLE.ERR` is 1 until the host writes 1 to it (write-one-to-clear).",
            " and counts them in its `BUS_ERR`.")),), "['IRQ_STATUS.ERR', 'write-one-to-clear']"),
        ("hole rule as at 97ad5879", ((("bus_rules", "HOLES", "text"), "An address no block covers, and an offset "
                                       "inside a block that holds no register, reads 0; a write to it is ignored."),),
         "['memory range', \"block's own contract\"]"),
        ("interrupt rule with another sense", ((("bus_rules", "INTERRUPT", "text"), _sub(
            "active high", "active low")),), "['active high']"),
        ("byte-order rule without the order", ((("bus_rules", "BYTE_ORDER", "text"), _sub(
            "The window is little-endian on every host: byte", "Byte")),), "['little-endian']"),
        ("byte-order rule as at 97ad5879", ((("bus_rules", "BYTE_ORDER", "text"), _sub(
            "byte lane n (AXI4-Lite WSTRB[n], Wishbone SEL[n]) carries bits [8n+7:8n] of the word, so a host of either "
            "byte order reads the same value with a 32-bit load.", "so its meaning never depends on the host's byte "
            "order.")),), "['[8n+7:8n]']"),
        ("adapter rule as at 97ad5879", ((("bus_rules", "ADAPTER", "text"), _sub(
            " and keeps the byte strobes. The shell assigns the whole window to the one CHI slave, so no interconnect "
            "decode answers inside it.", ".")),), "['whole window']"),
    ]


def _text_arms() -> list[tuple[str, str, str, str]]:
    """(arm, old text, new text, a text of the refusal): defects of the YAML syntax itself."""
    phy_int = ('{name: PHY_INT, lsb: 5, width: 1, doc: "1 while the PHY asserts its interrupt (read only); the shell '
               'inverts an active-low pin"}')
    return [
        ("unquoted comma in a doc", 'doc: "refusals, saturating at 0xFFFF"}', "doc: refusals, saturating at 0xFFFF}",
         "['saturating at 0xFFFF']"),
        ("unquoted comma in the PHY interrupt doc (5dda03e9 text)", phy_int,
         "{name: PHY_INT, lsb: 5, width: 1, doc: the PHY's interrupt output, active (read only)}",
         "['active (read only)']"),
        ("a key given twice in one mapping", "{name: PHY_PINS, bit: 3, source: PHY_PINS_P,",
         "{name: PHY_PINS, bit: 3, source: PHY_PINS_P, source: RELOAD_P,", "key 'source' is given twice"),
        ("a YAML syntax error", "{name: HOST_NET, bit: 7, reserved: true,", "{name: HOST_NET, bit: 7, reserved: true,,",
         "not valid YAML"),
    ]


def _entry(items: list[Any], step: str) -> int:
    """The index of the list entry whose `name` (or bus rule `id`) is `step`."""
    for n, item in enumerate(items):
        if isinstance(item, dict) and step in (item.get("name"), item.get("id")):
            return n
    raise LookupError(f"no entry named {step!r}")


def _apply(tree: Any, path: tuple[str, ...], value: Value) -> None:
    """Set, drop or rewrite the node `path` names; LookupError when a step of it is not there."""
    node = tree
    for step in path[:-1]:
        node = node[_entry(node, step)] if isinstance(node, list) else node[step]
    key: Any = _entry(node, path[-1]) if isinstance(node, list) else path[-1]
    if value is Drop:
        del node[key]
    elif callable(value):
        node[key] = value(node[key])
    else:
        node[key] = value


def _refused(arm: str, text: str, needle: str, scratch: Path) -> int:
    """Write `text` as a contract and require load() to refuse it with `needle` (exactly, when it starts with ==)."""
    scratch.write_text(text, encoding="utf-8")
    try:
        load(scratch)
    except ContractError as exc:
        message = str(exc)
        ok = message == needle[2:] if needle.startswith("==") else needle in message
        return _report(ok, f"contract arm {arm}", f"refused ({message})")
    return _report(False, f"contract arm {arm}", "ACCEPTED")


def _dump(tree: Any) -> str:
    """A parsed contract written back as YAML."""
    return yaml.safe_dump(tree, sort_keys=False, allow_unicode=True, width=1 << 16)


def _run_contract_arms() -> int:
    """Each changed contract must be refused by the rule its arm names; return how many were not."""
    text = CONTRACT.read_text(encoding="utf-8")
    failures = 0
    with tempfile.TemporaryDirectory(prefix="chi-selftest-") as tmp:
        scratch = Path(tmp) / CONTRACT.name
        scratch.write_text(_dump(parse_yaml(text, CONTRACT.name)), encoding="utf-8")
        try:
            load(scratch)
            failures += _report(True, "re-serialization control", "chi.yaml written back from its tree loads")
        except ContractError as exc:
            failures += _report(False, "re-serialization control", str(exc))
        node_arms = _block_arms() + _identity_arms() + _reading_arms() + _layout_arms_yaml() + _rule_arms()
        for arm, edits, needle in node_arms:
            tree = parse_yaml(text, CONTRACT.name)
            try:
                for path, value in edits:
                    _apply(tree, path, value)
            except (LookupError, TypeError) as exc:
                failures += _report(False, f"contract arm {arm}", f"fixture not found ({exc})")
                continue
            failures += _refused(arm, _dump(tree), needle, scratch)
        for arm, old, new, needle in _text_arms():
            if text.count(old) != 1:
                failures += _report(False, f"contract arm {arm}", f"fixture {old!r} does not occur once")
                continue
            failures += _refused(arm, text.replace(old, new), needle, scratch)
    return failures


# ---- drift and command arms --------------------------------------------------------------------------------------

def _quietly(run: Callable[[], int]) -> tuple[int, str]:
    """Run a gate or the command; its exit code and what it printed."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = run()
    return code, out.getvalue()


def _scratch_tree(contract: Contract, root: Path, soc_text: str) -> None:
    """A tree holding what --root reads: the SoC map, every block reference that is not an output, the outputs."""
    (root / SOC).parent.mkdir(parents=True, exist_ok=True)
    (root / SOC).write_text(soc_text, encoding="utf-8")
    for b in contract.blocks:
        if b.reference not in OUTPUT_PATHS:
            (root / b.reference).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / b.reference, root / b.reference)
    write_all(contract, root, report=False)


def _run_drift_arms(contract: Contract, soc_text: str) -> int:
    """Every edit of a freshly written scratch tree must make the gate exit 1 and name the output."""
    failures = 0
    with tempfile.TemporaryDirectory(prefix="chi-drift-") as tmp:
        root = Path(tmp)
        _scratch_tree(contract, root, soc_text)
        code, _ = _quietly(lambda: gate(contract, root))
        failures += _report(code == 0, "drift control", f"a freshly written tree gates with exit {code}")
        for path, text in generate(contract).items():
            exact = text.encode("utf-8")
            for edit, data in (("one byte appended", exact + b" "), ("CR before the first LF", exact.replace(
                    b"\n", b"\r\n", 1)), ("a byte that is not UTF-8", exact + b"\xff"), ("missing", None)):
                target = root / path
                if data is None:
                    target.unlink()
                else:
                    target.write_bytes(data)
                code, printed = _quietly(lambda: gate(contract, root))
                bit = code == 1 and f"[FAIL] {path}: " in printed
                failures += _report(bit, f"drift arm {path} {edit}", f"gate exit {code}")
                target.write_bytes(exact)
        found = check_drift(contract, root)
        failures += _report(not found, "drift control after the arms", "the restored tree checks clean")
    return failures


def _run_command_arms(contract: Contract, soc_text: str) -> int:
    """The gen_chi.py command on a scratch tree: a missing page is regenerated, a refused contract exits 2."""
    import gen_chi  # the command line this module is called from; imported here, where it is used

    failures = 0
    with tempfile.TemporaryDirectory(prefix="chi-command-") as tmp:
        root = Path(tmp)
        _scratch_tree(contract, root, soc_text)
        (root / PAGE).unlink()
        gate_args = ["--root", str(root), "--check", "--crosscheck"]
        code, printed = _quietly(lambda: gen_chi.main(gate_args))
        failures += _report(code == 1 and f"[FAIL] {PAGE}: missing" in printed,
                            "command arm page absent", f"--check --crosscheck exit {code}, naming the page")
        code, _ = _quietly(lambda: gen_chi.main(["--root", str(root), "--write"]))
        failures += _report(code == 0 and (root / PAGE).is_file(), "command arm page absent",
                            f"--write exit {code} writes it back")
        code, _ = _quietly(lambda: gen_chi.main(gate_args))
        failures += _report(code == 0, "command arm page absent", f"then --check --crosscheck exit {code}")
        text = CONTRACT.read_text(encoding="utf-8")
        for arm, planted in (("YAML syntax error", text.replace("reserved: true,", "reserved: true,,", 1)),
                             ("constant names that collide", text.replace(
                                 "enums:\n", "enums:\n  CSR:\n    - {name: ID_VALUE, value: 0, doc: \"x\"}\n", 1))):
            bad = root / "planted.yaml"
            bad.write_text(planted, encoding="utf-8")
            code, printed = _quietly(lambda: gen_chi.main(["--root", str(root), "--contract", str(bad), "--check"]))
            failures += _report(code == 2 and printed.startswith("REFUSED: "), f"command arm {arm}",
                                f"exit {code}: {printed.strip()[:100]}")
    return failures


# ---- layout arms and controls ------------------------------------------------------------------------------------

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


def _run_controls(contract: Contract) -> int:
    """The CSR interrupt expression and the window map behave as the page says."""
    cases = {(0, 1): 0, (1, 0): 0, (1, 1): 1, (0, 0): 0}
    levels = {case: csr_rtl.irq_level(contract.csr, {"irq_status": case[0], "irq_mask": case[1]}) for case in cases}
    failures = _report(levels == cases, "CSR interrupt control", f"o_irq = {contract.csr.irq} for (status, mask) "
                       f"{levels}: high only when a status bit is also masked in")
    mbx = next(b for b in contract.blocks if b.name == "MBX")
    rings = {mbx.offset + r.offset: r.name for r in contract.mailbox_memory}
    targets = {offset: getattr(window_target(contract, offset), "name", None)
               for offset in (0x000000, 0x101000, 0x101400, 0x108000, 0x10FFFC)}
    ok = (targets == {0x000000: "CSR", 0x101000: "MBX", 0x101400: "MBX", 0x108000: None, 0x10FFFC: None}
          and rings.get(0x101000) == "ADP_RX" and rings.get(0x101400) == "ADP_TX")
    return failures + _report(ok, "window map control", f"{targets}; the ADP rings at 0x101000 and 0x101400 are "
                              f"mailbox memory, the gap after the MBX block is no block's")


def _version_tree(root: Path) -> None:
    """The sources csr_rtl.read() takes its facts from, copied under `root`."""
    rtl = csr_rtl.register_rtl
    shape = json.loads((REPO / csr_rtl.SOC_RECORD).read_text(encoding="utf-8"))["shape"]
    folders = (rtl.CSR_INCLUDE_DIR, rtl.SHAPE_INCLUDE_DIR.format(shape=shape))
    headers = [path.relative_to(REPO).as_posix() for folder in folders
               for path in (REPO / folder / "gen").glob("*.svh")]
    for rel in (*rtl.csr_source(REPO)[1], rtl.DATAPATH, rtl.ETH_PKG, csr_rtl.SOC_RECORD, *headers):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / rel, root / rel)


def _run_version_arms() -> int:
    """A CSR block that serves another word than its VERSION is refused (CHI-F05); return how many were not."""
    arm_text, constant = "A_VERSION[10:0]:    csr_default = VERSION_C;", ": VERSION;"
    arms = (("clean copy", arm_text, arm_text, ""),
            ("VERSION reads 0", arm_text, arm_text.replace("VERSION_C", "32'h0"), "CTRL_SPLIT_P = 0"),
            ("all-fabric image reads another word", constant, ": 32'h0002_0061;", "CTRL_SPLIT_P = 0"),
            ("split image reads the all-fabric major", arm_text, arm_text.replace("VERSION_C", "VERSION"),
             "CTRL_SPLIT_P = 1"),
            ("VERSION reads an unknown value", arm_text, arm_text.replace("VERSION_C", "32'hx"), "an unknown value"),
            ("VERSION reads an unknown name", arm_text, arm_text.replace("VERSION_C", "NOPE_C"), "cannot be read"))
    failures = 0
    for arm, old, new, needle in arms:
        with tempfile.TemporaryDirectory(prefix="chi-version-") as tmp:
            root = Path(tmp)
            _version_tree(root)
            source = root / csr_rtl.register_rtl.RTL
            text = source.read_text(encoding="utf-8")
            source.write_text(text.replace(old, new), encoding="utf-8")
            try:
                csr_rtl.read(root)
                message = ""
            except csr_rtl.RtlError as exc:
                message = str(exc)
        ok = text.count(old) == 1 and (needle in message if needle else not message)
        failures += _report(ok, f"VERSION arm {arm}", message or "read")
    return failures


# ---- the directory walk ------------------------------------------------------------------------------------------

def walk_directory(header: str, words: dict[int, int]) -> list[dict[str, int]]:
    """Decode a directory as a host does, from `words` (offset in the CHI block -> word) and only the C header's
    constants: DIR_COUNT, then per entry IDENT, FEATURE, PRESENT, OFFSET and BYTES. KeyError when the header lacks a
    constant; ValueError when DIR_COUNT reads more entries than the directory has room for."""
    c, _ = parse_c(header)
    count = words[c["REG_DIR_COUNT"]] >> c["DIR_COUNT_COUNT_LSB"] & ((1 << c["DIR_COUNT_COUNT_WIDTH"]) - 1)
    if count > c["DIR_ENTRIES"]:
        raise ValueError(f"DIR_COUNT reads {count}, past the directory's {c['DIR_ENTRIES']} entries")
    entries = []
    for n in range(count):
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
        features = mover << c.get("FEATURES_MOVER_LSB", 0)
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


def _later_image(contract: Contract, header: str, extra: int) -> dict[int, int]:
    """The directory of a later image with `extra` more entries than this contract's blocks, DIR_COUNT included."""
    c, _ = parse_c(header)
    words = directory_words(contract, 0)
    count = len(contract.blocks) + extra
    words[c["REG_DIR_COUNT"]] = count << c["DIR_COUNT_COUNT_LSB"]
    for n in range(len(contract.blocks), count):
        entry = c["DIR_BASE"] + n * c["DIR_STRIDE"]
        words[entry + c["DIR_REG_BLOCK"]] = (n + 1) | c["FEATURE_ALWAYS"] << c["DIR_BLOCK_FEATURE_LSB"] | 1 << 31
        words[entry + c["DIR_REG_OFFSET"]] = 0x130000 + n * 0x1000
        words[entry + c["DIR_REG_BYTES"]] = 0x1000
    return words


def _run_walk(contract: Contract) -> int:
    """The directory walk on the generated header: clean, bounded by DIR_COUNT, and failing without FEATURE."""
    header = generate(contract)[C_HEADER]
    clean = _walk_findings(header, contract)
    failures = _report(not clean, "directory walk", clean[0] if clean else
                       "the mover decodes gated by its feature bit, absent then present; the CHI block unconditional")
    later = walk_directory(header, _later_image(contract, header, 1))
    failures += _report(len(later) == len(contract.blocks) + 1, "directory walk arm DIR_COUNT above the header's "
                        "block count", f"a later image's DIR_COUNT {len(contract.blocks) + 1} walks {len(later)} "
                        f"entries, the header knows {len(contract.blocks)} blocks")
    try:
        walk_directory(header, _later_image(contract, header, 13))
        failures += _report(False, "directory walk arm DIR_COUNT past the room", "WALKED")
    except ValueError as exc:
        failures += _report(True, "directory walk arm DIR_COUNT past the room", f"refused ({exc})")
    stripped = re.sub(r"^#define CHI_DIR_BLOCK_FEATURE_\w+ .*\n", "", header, flags=re.M)
    found = _walk_findings(stripped, contract)
    return failures + _report(bool(found), "directory walk arm BLOCK word without FEATURE",
                              found[0] if found else "NOT NAMED")


def selftest(contract: Contract) -> int:
    """Every arm must bite, and every control must pass; 1 when one did not."""
    soc_text = (REPO / SOC).read_text(encoding="utf-8")
    clean = crosscheck(contract, generate(contract)) + layout_findings(contract, soc_text)
    failures = _report(not clean, "positive control", clean[0] if clean else
                       f"generated outputs cross-check clean and the window keeps {SOC}'s map")
    failures += _run_controls(contract) + _run_output_arms(contract) + _run_wrapper_arms(contract)
    failures += _run_contract_arms()
    failures += _run_drift_arms(contract, soc_text) + _run_command_arms(contract, soc_text)
    failures += _run_layout_arms(contract, soc_text) + _run_version_arms() + _run_walk(contract)
    print(f"selftest: {failures} arm(s) failed")
    return 1 if failures else 0
