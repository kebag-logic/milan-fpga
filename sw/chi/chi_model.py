# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The control host interface contract, read from chi.yaml and validated.

One reading for every output. ``load()`` turns the YAML into a ``Contract``
and refuses one that could not be built, naming what is wrong. The reader is
strict, because a lenient one lets the contract say less than its author
wrote: a YAML syntax error and a key given twice in one mapping are refused;
every entry kind has a closed set of keys (an unknown key, such as the tail of
a text cut at an unquoted comma inside a ``{...}`` entry, is refused); names
and parameter sources are identifiers; numbers are integers and never
booleans; texts are non-blank strings; ``reserved`` is a YAML boolean.

The rules on top of the reading: blocks are aligned powers of two inside the
window, apart, with distinct idents; the CSR block sits at the window's origin
and the mailbox block takes its size from the mailbox contract and nowhere
else; the CSR identity and the CSR interrupt line are milan_csr.sv's
(csr_rtl.py reads them); CHI_ID sits at offset 0 of the CHI block with the
mailbox ID's field layout; the directory's BLOCK word carries IDENT, FEATURE
and PRESENT, FEATURE's unconditional value is no feature bit, and DIR_COUNT
can count every entry; every bus rule the page must state is present with the
words a host acts on; the PHY pin slots cover every interface SHAPE can
report; every flattened constant name is distinct.

``constants()`` flattens the contract into the one named list every emitter
writes (``CHI_<name>`` in C and on the page, ``CHI_<name>_C`` in
SystemVerilog). ``directory_words()`` is the reference model of the directory
a fabric must expose, which the self-test walks as a host would, and
``window_target()`` says which block, if any, answers a window offset.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "mailbox"))

import csr_rtl  # noqa: E402
import mailbox_model  # noqa: E402

#: The contract this module reads unless told otherwise.
CONTRACT = HERE / "chi.yaml"

#: The generated outputs, by repository path. A block may name one as its reference before it is written.
SV_PACKAGE = "hdl/milan/chi/KL_chi_pkg.sv"
C_HEADER = "sw/firmware/ctrl/chi/chi_contract.h"
PAGE = "docs/reference/CHI_CONTRACT.md"
WRAPPER = "hdl/milan/chi/KL_chi_top.sv"
OUTPUT_PATHS = (SV_PACKAGE, C_HEADER, PAGE, WRAPPER)

#: The hand-written half of the wrapper, whose port list the generated half (WRAPPER) is derived from.
CORE = "hdl/milan/chi/KL_chi_core.sv"

#: The block at the window's origin, whose ID a host reads first.
ORIGIN_BLOCK = "CSR"
#: The block whose size is the mailbox contract's window.
MAILBOX_BLOCK = "MBX"
#: The block that holds the identity, the features and the directory.
DISCOVERY_BLOCK = "CHI"

#: The CHI register that holds the number of directory entries in use.
COUNT_REGISTER = "DIR_COUNT"

#: The mailbox's error cause a refused mailbox write sets, and the access that clears it.
MAILBOX_ERR = ("IRQ_STATUS", "ERR", "rw1c")

#: A block's `present` value for a block every image carries.
ALWAYS = "always"
#: The MBX block's `bytes` value: the mailbox contract's `window_bytes`.
MAILBOX_BYTES = "mailbox"

#: The bus rules the page must state, by id (CHI-C06).
BUS_RULE_IDS = ("WIDTH", "PARTIAL_WRITE", "RESPONSE", "HOLES", "WRITE_ONLY", "BYTE_ORDER", "CLOCK", "INTERRUPT",
                "ADAPTER")

#: Words each of those rules must contain, because a host or a shell acts on them: the bus's answer, the
#: interrupt's sense and the byte order.
BUS_RULE_TERMS = {
    "PARTIAL_WRITE": ("IRQ_STATUS.ERR", "write-one-to-clear"),
    "RESPONSE": ("OKAY", "ACK", "never with an error response", "its own effects"),
    "HOLES": ("memory range", "block's own contract"),
    "BYTE_ORDER": ("little-endian", "[8n+7:8n]"),
    "INTERRUPT": ("level-sensitive", "active high"),
    "ADAPTER": ("whole window",),
}

#: The directory entry's words and the BLOCK word's fields a host decodes.
DIRECTORY_WORDS = ("BLOCK", "OFFSET", "BYTES")
DIRECTORY_BLOCK_FIELDS = ("IDENT", "FEATURE", "PRESENT")

ACCESS_KINDS = ("ro", "rw", "wo")
IDENTIFIER = re.compile(r"[A-Z][A-Z0-9_]*")

#: The keys each entry kind may carry, and which of them it must.
KEYS = {
    "contract": ({"name", "version", "magic", "window_bytes", "csr_identity", "blocks", "features", "feature_always",
                  "enums", "interrupts", "reload_key", "bus_rules", "register_space_bytes", "registers", "phy_pins",
                  "directory"}, set()),
    "version": ({"major", "minor"}, set()),
    "csr_identity": ({"id_offset", "id_value", "version_offset", "major_lsb", "major_width"}, set()),
    "block": ({"name", "ident", "offset", "bytes", "present", "reference", "doc"}, set()),
    "feature": ({"name", "bit", "source", "reserved", "doc"}, {"source", "reserved"}),
    "enum value": ({"name", "value", "doc"}, set()),
    "interrupt": ({"name", "bit", "from", "doc"}, set()),
    "bus rule": ({"id", "text"}, set()),
    "register": ({"name", "offset", "access", "doc", "fields"}, {"access"}),
    "field": ({"name", "lsb", "width", "doc", "enum"}, {"enum"}),
    "phy_pins": ({"base", "stride", "slots", "access", "doc", "fields"}, set()),
    "directory": ({"base", "stride", "entries", "registers"}, set()),
}


class ContractError(ValueError):
    """The contract cannot be built; the message names what is wrong."""


@dataclass(frozen=True)
class Field:
    """Bits [lsb + width - 1 : lsb] of a 32-bit word."""

    name: str
    lsb: int
    width: int
    doc: str
    enum: str = ""


@dataclass(frozen=True)
class Register:
    """One 32-bit register at a byte offset inside its region."""

    name: str
    offset: int
    access: str
    doc: str
    fields: tuple[Field, ...]


@dataclass(frozen=True)
class Block:
    """One block of the window."""

    name: str
    ident: int
    offset: int
    size: int
    from_mailbox: bool
    present: str
    reference: str
    doc: str


@dataclass(frozen=True)
class Feature:
    """One bit of CHI_FEATURES and the wrapper parameter that drives it."""

    name: str
    bit: int
    source: str
    reserved: bool
    doc: str


@dataclass(frozen=True)
class EnumValue:
    """One named value of an enumerated field."""

    name: str
    value: int
    doc: str


@dataclass(frozen=True)
class Interrupt:
    """One source of the interrupt summary and the block or feature it comes from."""

    name: str
    bit: int
    origin: str
    doc: str


@dataclass(frozen=True)
class Region:
    """A run of equal register slots: the PHY pins or the directory."""

    base: int
    stride: int
    count: int
    doc: str
    registers: tuple[Register, ...]


@dataclass(frozen=True)
class CsrIdentity:
    """Where the CSR block's identity and version major sit, which a host checks first."""

    id_offset: int
    id_value: int
    version_offset: int
    major_lsb: int
    major_width: int


@dataclass(frozen=True)
class MemoryRange:
    """A range of a block that its own contract maps to memory, not registers: a mailbox ring."""

    name: str
    offset: int               # from the block's base
    size: int


@dataclass(frozen=True)
class Contract:
    """Everything chi.yaml says, validated, and the facts of the mailbox contract and the CSR RTL it relies on."""

    major: int
    minor: int
    magic: int
    window_bytes: int
    reload_key: int
    feature_always: int
    csr_identity: CsrIdentity
    blocks: tuple[Block, ...]
    features: tuple[Feature, ...]
    enums: dict[str, tuple[EnumValue, ...]]
    interrupts: tuple[Interrupt, ...]
    bus_rules: tuple[tuple[str, str], ...]
    register_space_bytes: int
    registers: tuple[Register, ...]
    phy: Region
    directory: Region
    mailbox_id: mailbox_model.Register
    mailbox: mailbox_model.Contract
    mailbox_memory: tuple[MemoryRange, ...]
    csr: csr_rtl.CsrFacts


@dataclass(frozen=True)
class Constant:
    """One named value every output carries: C ``CHI_<name>``, SV ``CHI_<name>_C``."""

    name: str
    value: int
    doc: str
    hexa: bool


# ---- strict reading ----------------------------------------------------------------------------------------------

class _StrictLoader(yaml.SafeLoader):
    """yaml.SafeLoader that refuses a key given twice in one mapping, where plain YAML keeps the last silently."""


def _unique_mapping(loader: _StrictLoader, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
    """A mapping whose keys are each given once."""
    seen: set[Any] = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in seen:
            raise ContractError(f"line {key_node.start_mark.line + 1}: key {key!r} is given twice in one mapping")
        seen.add(key)
    return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)


_StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _unique_mapping)


def parse_yaml(text: str, name: str) -> Any:
    """The YAML tree of `text`; a syntax error or a repeated key is a ContractError naming `name`."""
    try:
        return yaml.load(text, Loader=_StrictLoader)  # a SafeLoader subclass: no arbitrary objects
    except yaml.YAMLError as exc:
        raise ContractError(f"{name}: not valid YAML: {' '.join(str(exc).split())}") from exc


def _keys(node: Any, kind: str, where: str) -> dict[str, Any]:
    """`node` as a mapping of `kind`, refused when a key is unknown or a required one is missing."""
    if not isinstance(node, dict):
        raise ContractError(f"{where}: a {kind} is a mapping, not {type(node).__name__}")
    allowed, optional = KEYS[kind]
    unknown = sorted(str(k) for k in node if k not in allowed)
    if unknown:
        cut_text = any(node[k] is None for k in node if k not in allowed)
        hint = " (an unquoted comma in a doc does this)" if cut_text else ""
        raise ContractError(f"{where}: unknown key(s) {unknown} in a {kind}{hint}")
    missing = sorted(allowed - optional - set(node))
    if missing:
        raise ContractError(f"{where}: missing key(s) {missing} of a {kind}")
    return node


def _int(node: dict[str, Any], key: str, where: str) -> int:
    """An integer value; a boolean or a string is refused."""
    value = node[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ContractError(f"{where}.{key}: {value!r} is not an integer")
    return value


def _text(node: dict[str, Any], key: str, where: str) -> str:
    """A non-blank string value."""
    value = node[key]
    if not isinstance(value, str) or not value.strip():
        raise ContractError(f"{where}.{key}: {value!r} is not a non-blank text")
    return value


def _ident(node: dict[str, Any], key: str, where: str) -> str:
    """An upper-case identifier: a name, a parameter or an enum."""
    value = node[key]
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ContractError(f"{where}.{key}: {value!r} is not an identifier ({IDENTIFIER.pattern})")
    return value


def _list(node: Any, where: str) -> list[Any]:
    """A YAML sequence."""
    if not isinstance(node, list):
        raise ContractError(f"{where}: must be a list, not {type(node).__name__}")
    return node


def _power_of_two(value: int) -> bool:
    """True for 1, 2, 4, ..."""
    return value > 0 and value & (value - 1) == 0


def _field(raw: Any, where: str) -> Field:
    """One field of a register."""
    item = _keys(raw, "field", where)
    name = _ident(item, "name", where)
    here = f"{where}.{name}"
    enum = _ident(item, "enum", here) if "enum" in item else ""
    return Field(name, _int(item, "lsb", here), _int(item, "width", here), _text(item, "doc", here), enum)


def _fields(raw: Any, where: str) -> tuple[Field, ...]:
    """Fields of one 32-bit word, refused when they overlap or leave it, or share a name."""
    out = tuple(_field(item, where) for item in _list(raw, where))
    used = 0
    for f in out:
        if f.width < 1 or f.lsb < 0 or f.lsb + f.width > 32:
            raise ContractError(f"{where}.{f.name}: bits [{f.lsb + f.width - 1}:{f.lsb}] leave the 32-bit word")
        mask = ((1 << f.width) - 1) << f.lsb
        if used & mask:
            raise ContractError(f"{where}.{f.name}: overlaps another field")
        used |= mask
    if len({f.name for f in out}) != len(out):
        raise ContractError(f"{where}: two fields share a name")
    return out


def _bit_fields(items: tuple[Feature, ...] | tuple[Interrupt, ...]) -> list[dict[str, Any]]:
    """The one-bit fields a feature or interrupt list stands for."""
    return [{"name": i.name, "lsb": i.bit, "width": 1, "doc": i.doc} for i in items]


def _register(raw: Any, where: str, named: dict[str, list[dict[str, Any]]]) -> Register:
    """One register; `fields` may name a list (`features`, `interrupts`) instead of giving one."""
    item = _keys(raw, "register", where)
    name = _ident(item, "name", where)
    here = f"{where}.{name}"
    access = item.get("access", "ro")
    if access not in ACCESS_KINDS:
        raise ContractError(f"{here}: access {access!r} is not one of {ACCESS_KINDS}")
    fields = item["fields"]
    if isinstance(fields, str):
        if fields not in named:
            raise ContractError(f"{here}: fields {fields!r} names no list")
        fields = named[fields]
    return Register(name, _int(item, "offset", here), access, _text(item, "doc", here), _fields(fields, here))


def _registers(raw: Any, where: str, limit: int, named: dict[str, list[dict[str, Any]]]) -> tuple[Register, ...]:
    """A register run, refused on a duplicate name or offset, or an unaligned or out-of-space offset."""
    out = tuple(_register(item, where, named) for item in _list(raw, where))
    seen: dict[int, str] = {}
    for reg in out:
        if reg.offset % 4 or not 0 <= reg.offset < limit:
            raise ContractError(f"{where}.{reg.name}: offset 0x{reg.offset:X} is not a word below 0x{limit:X}")
        if reg.offset in seen:
            raise ContractError(f"{where}.{reg.name}: offset 0x{reg.offset:X} is also {seen[reg.offset]}")
        seen[reg.offset] = reg.name
    if len({r.name for r in out}) != len(out):
        raise ContractError(f"{where}: two registers share a name")
    return out


def _block(raw: Any, mailbox_bytes: int) -> Block:
    """One block of the window; `bytes: mailbox` takes the mailbox contract's window."""
    item = _keys(raw, "block", "blocks")
    name = _ident(item, "name", "blocks")
    where = f"blocks.{name}"
    from_mailbox = item["bytes"] == MAILBOX_BYTES
    size = mailbox_bytes if from_mailbox else _int(item, "bytes", where)
    present = item["present"] if item["present"] == ALWAYS else _ident(item, "present", where)
    return Block(name, _int(item, "ident", where), _int(item, "offset", where), size, from_mailbox, present,
                 _text(item, "reference", where), _text(item, "doc", where))


def _feature(raw: Any) -> Feature:
    """One feature bit: a parameter source, or reserved, never both or neither."""
    item = _keys(raw, "feature", "features")
    name = _ident(item, "name", "features")
    where = f"features.{name}"
    if ("source" in item) == ("reserved" in item):
        raise ContractError(f"{where}: a feature bit names a `source` or is `reserved`, not "
                            f"{'both' if 'source' in item else 'neither'}")
    if "reserved" in item and item["reserved"] is not True:
        raise ContractError(f"{where}.reserved: {item['reserved']!r} is not the YAML boolean true")
    source = _ident(item, "source", where) if "source" in item else ""
    return Feature(name, _int(item, "bit", where), source, not source, _text(item, "doc", where))


def _interrupt(raw: Any) -> Interrupt:
    """One source of the interrupt summary."""
    item = _keys(raw, "interrupt", "interrupts")
    name = _ident(item, "name", "interrupts")
    where = f"interrupts.{name}"
    return Interrupt(name, _int(item, "bit", where), _ident(item, "from", where), _text(item, "doc", where))


def _region(raw: Any, kind: str, named: dict[str, list[dict[str, Any]]]) -> Region:
    """The PHY pins (one register per slot, its fields given) or the directory (registers given)."""
    item = _keys(raw, kind, kind)
    stride = _int(item, "stride", kind)
    if not _power_of_two(stride) or stride < 4:
        raise ContractError(f"{kind}: stride 0x{stride:X} is not a power of two of at least one word")
    if kind == "directory":
        return Region(_int(item, "base", kind), stride, _int(item, "entries", kind), "",
                      _registers(item["registers"], kind, stride, named))
    access = item["access"]
    if access not in ACCESS_KINDS:
        raise ContractError(f"{kind}: access {access!r} is not one of {ACCESS_KINDS}")
    slot = Register("SLOT", 0, access, _text(item, "doc", kind), _fields(item["fields"], kind))
    return Region(_int(item, "base", kind), stride, _int(item, "slots", kind), slot.doc, (slot,))


def _enums(raw: Any) -> dict[str, tuple[EnumValue, ...]]:
    """The enumerated values, refused on a duplicate name or value."""
    if not isinstance(raw, dict):
        raise ContractError("enums: must be a mapping of enum name to values")
    out: dict[str, tuple[EnumValue, ...]] = {}
    for enum, values in raw.items():
        where = f"enums.{enum}"
        if not isinstance(enum, str) or not IDENTIFIER.fullmatch(enum):
            raise ContractError(f"{where}: the enum name is not an identifier")
        items = tuple(EnumValue(_ident(v, "name", where), _int(v, "value", where), _text(v, "doc", where))
                      for v in (_keys(v, "enum value", where) for v in _list(values, where)))
        if len({v.name for v in items}) != len(items) or len({v.value for v in items}) != len(items):
            raise ContractError(f"{where}: two values share a name or a value")
        out[enum] = items
    return out


def _bus_rules(raw: Any) -> tuple[tuple[str, str], ...]:
    """The bus rules, every required id present once and no other, each with the words it must state."""
    rules = tuple((_ident(r, "id", "bus_rules"), _text(r, "text", "bus_rules"))
                  for r in (_keys(r, "bus rule", "bus_rules") for r in _list(raw, "bus_rules")))
    ids = [rule_id for rule_id, _ in rules]
    if sorted(ids) != sorted(BUS_RULE_IDS):
        raise ContractError(f"bus_rules: ids {ids} are not each of {list(BUS_RULE_IDS)} once")
    for rule_id, text in rules:
        missing = [term for term in BUS_RULE_TERMS.get(rule_id, ()) if term not in text]
        if missing:
            raise ContractError(f"bus_rules.{rule_id}: does not state {missing}")
    return rules


def _csr_identity(raw: Any) -> CsrIdentity:
    """Where the CSR block's identity sits."""
    item = _keys(raw, "csr_identity", "csr_identity")
    return CsrIdentity(*(_int(item, k, "csr_identity") for k in ("id_offset", "id_value", "version_offset",
                                                                 "major_lsb", "major_width")))


def _mailbox_memory(mailbox: mailbox_model.Contract) -> tuple[MemoryRange, ...]:
    """The rings of the mailbox contract: memory inside the MBX block, not registers."""
    rings = [MemoryRange("EVT", mailbox.evt_base, mailbox.evt_words * 4)]
    for ch in mailbox.channels:
        rings += [MemoryRange(f"{ch.name.upper()}_RX", ch.rx_base, ch.rx_words * 4),
                  MemoryRange(f"{ch.name.upper()}_TX", ch.tx_base, ch.tx_words * 4)]
    return tuple(sorted(rings, key=lambda r: r.offset))


def load(path: Path = CONTRACT, mailbox: mailbox_model.Contract | None = None, csr: csr_rtl.CsrFacts | None = None,
         root: Path = REPO) -> Contract:
    """Read and validate the contract against the mailbox contract and the CSR RTL (the tracked ones by default).
    Block references are looked up under `root`; one naming a generated output need not exist yet."""
    raw = _keys(parse_yaml(path.read_text(encoding="utf-8"), path.name), "contract", path.name)
    if mailbox is None:
        mailbox = mailbox_model.load()
    if csr is None:
        try:
            csr = csr_rtl.read()
        except csr_rtl.RtlError as exc:
            raise ContractError(str(exc)) from exc
    features = tuple(_feature(item) for item in _list(raw["features"], "features"))
    interrupts = tuple(_interrupt(item) for item in _list(raw["interrupts"], "interrupts"))
    named = {"features": _bit_fields(features), "interrupts": _bit_fields(interrupts)}
    version = _keys(raw["version"], "version", "version")
    space = _int(raw, "register_space_bytes", "contract")
    contract = Contract(
        major=_int(version, "major", "version"), minor=_int(version, "minor", "version"),
        magic=_int(raw, "magic", "contract"), window_bytes=_int(raw, "window_bytes", "contract"),
        reload_key=_int(raw, "reload_key", "contract"), feature_always=_int(raw, "feature_always", "contract"),
        csr_identity=_csr_identity(raw["csr_identity"]),
        blocks=tuple(_block(item, mailbox.window_bytes) for item in _list(raw["blocks"], "blocks")),
        features=features, enums=_enums(raw["enums"]), interrupts=interrupts, bus_rules=_bus_rules(raw["bus_rules"]),
        register_space_bytes=space, registers=_registers(raw["registers"], "registers", space, named),
        phy=_region(raw["phy_pins"], "phy_pins", named), directory=_region(raw["directory"], "directory", named),
        mailbox_id=next(r for r in mailbox.registers if r.name == "ID"), mailbox=mailbox,
        mailbox_memory=_mailbox_memory(mailbox), csr=csr)
    check(contract)
    _check_references(contract, root)
    constants(contract)
    return contract


def _check_references(contract: Contract, root: Path) -> None:
    """Every block reference is a file of the tree, or one of the outputs the generator writes."""
    for b in contract.blocks:
        if b.reference not in OUTPUT_PATHS and not (root / b.reference).is_file():
            raise ContractError(f"blocks.{b.name}: reference {b.reference} is not a file of the repository")


# ---- rules -------------------------------------------------------------------------------------------------------

def _check_identity(contract: Contract) -> None:
    """CHI_ID sits at offset 0 with the mailbox ID's layout and holds the magic and versions; the window,
    the reload key and the CSR identity are sane."""
    ids = [r for r in contract.registers if r.name == "ID"]
    if not ids or ids[0].offset != 0:
        raise ContractError("registers.ID: CHI_ID must sit at offset 0x000 of the CHI block, where a host looks")
    want = {(f.name, f.lsb, f.width) for f in contract.mailbox_id.fields}
    got = {(f.name, f.lsb, f.width) for f in ids[0].fields}
    if got != want:
        raise ContractError(f"registers.ID: fields {sorted(got)} differ from the mailbox ID's {sorted(want)}")
    widths = {f.name: f.width for f in ids[0].fields}
    for name, value in (("MAGIC", contract.magic), ("MAJOR", contract.major), ("MINOR", contract.minor)):
        if not 0 <= value < 1 << widths[name] or (name == "MAGIC" and not value):
            raise ContractError(f"{name.lower()} {value:#x} does not fit ID.{name}'s {widths[name]} bits")
    if not _power_of_two(contract.window_bytes):
        raise ContractError(f"window_bytes 0x{contract.window_bytes:X} is not a power of two")
    if not 0 < contract.reload_key <= 0xFFFF_FFFF:
        raise ContractError(f"reload_key 0x{contract.reload_key:X} is not a nonzero 32-bit value")


def _check_csr(contract: Contract) -> None:
    """The CSR identity is milan_csr.sv's: ID and VERSION are distinct words inside the CSR block, the ID value
    reads as four ASCII letters, and the CSR interrupt source states the RTL's interrupt expression."""
    csr, rtl = contract.csr_identity, contract.csr
    origin = next(b for b in contract.blocks if b.name == ORIGIN_BLOCK)
    for name, offset in (("id_offset", csr.id_offset), ("version_offset", csr.version_offset)):
        if offset % 4 or not 0 <= offset < origin.size:
            raise ContractError(f"csr_identity.{name}: 0x{offset:X} is not a word inside the "
                                f"0x{origin.size:X}-byte {ORIGIN_BLOCK} block")
    if csr.id_offset == csr.version_offset:
        raise ContractError("csr_identity: ID and VERSION are the same word")
    if csr.major_width < 1 or csr.major_lsb + csr.major_width > 32:
        raise ContractError("csr_identity: the VERSION major is not a field of a 32-bit word")
    if not id_label(csr.id_value).isalpha():
        raise ContractError(f"csr_identity.id_value: 0x{csr.id_value:08X} is not four ASCII letters")
    want = {"id_offset": rtl.id_offset, "id_value": rtl.id_value, "version_offset": rtl.version_offset,
            "major_lsb": rtl.major_lsb, "major_width": rtl.major_width}
    for name, value in want.items():
        if getattr(csr, name) != value:
            raise ContractError(f"csr_identity.{name}: 0x{getattr(csr, name):X}, but {csr_rtl.register_rtl.RTL} "
                                f"has 0x{value:X}")
    irq = [i for i in contract.interrupts if i.origin == ORIGIN_BLOCK]
    expression = rtl.irq.upper()
    if not irq or expression not in irq[0].doc:
        raise ContractError(f"interrupts.{ORIGIN_BLOCK}: must state the line as {expression}, the RTL's o_irq")


def _check_mailbox(contract: Contract) -> None:
    """The mailbox error cause a refused write sets exists and clears by writing 1; every ring lies inside the
    MBX block."""
    register, field, access = MAILBOX_ERR
    regs = {r.name: r for r in contract.mailbox.registers}
    if register not in regs or regs[register].access != access or field not in {f.name for f in regs[register].fields}:
        raise ContractError(f"the mailbox contract has no {access} {register}.{field}, which the bus rules name")
    mbx = next(b for b in contract.blocks if b.name == MAILBOX_BLOCK)
    for ring in contract.mailbox_memory:
        if ring.offset < 0 or ring.offset + ring.size > mbx.size:
            raise ContractError(f"mailbox ring {ring.name} [0x{ring.offset:X}, 0x{ring.offset + ring.size:X}) "
                                f"leaves the 0x{mbx.size:X}-byte {MAILBOX_BLOCK} block")


def _check_blocks(contract: Contract) -> None:
    """Blocks are aligned powers of two inside the window, apart, with distinct names and idents; the CSR block
    sits at the origin and only the mailbox block, which must, takes its size from the mailbox contract."""
    features = {f.name: f for f in contract.features}
    for b in contract.blocks:
        where = f"blocks.{b.name}"
        if not _power_of_two(b.size) or b.offset % b.size:
            raise ContractError(f"{where}: 0x{b.size:X} bytes at 0x{b.offset:X} is not a power of two "
                                f"aligned to its size")
        if b.offset < 0 or b.offset + b.size > contract.window_bytes:
            raise ContractError(f"{where}: [0x{b.offset:X}, 0x{b.offset + b.size:X}) leaves the "
                                f"0x{contract.window_bytes:X}-byte window")
        if b.present != ALWAYS and (b.present not in features or features[b.present].reserved):
            raise ContractError(f"{where}: present `{b.present}` is neither `{ALWAYS}` nor a sourced feature")
        if b.from_mailbox != (b.name == MAILBOX_BLOCK):
            raise ContractError(f"{where}: bytes: `{MAILBOX_BYTES}` is the {MAILBOX_BLOCK} block's size and only its; "
                                f"a literal there goes stale when the mailbox window changes")
    names = [b.name for b in contract.blocks]
    for i, a in enumerate(contract.blocks):
        for b in contract.blocks[i + 1:]:
            if a.offset < b.offset + b.size and b.offset < a.offset + a.size:
                raise ContractError(f"blocks.{b.name}: overlaps blocks.{a.name}")
            if a.ident == b.ident:
                raise ContractError(f"blocks.{b.name}: ident {b.ident} is also blocks.{a.name}'s")
    if len(set(names)) != len(names):
        raise ContractError("blocks: two blocks share a name")
    for need in (ORIGIN_BLOCK, MAILBOX_BLOCK, DISCOVERY_BLOCK):
        if need not in names:
            raise ContractError(f"blocks: no `{need}` block")
    origin = next(b for b in contract.blocks if b.name == ORIGIN_BLOCK)
    if origin.offset != 0:
        raise ContractError(f"blocks.{ORIGIN_BLOCK}: must sit at the window's origin, where a host reads its ID; "
                            f"it is at 0x{origin.offset:X}")


def _check_bits(contract: Contract) -> None:
    """Feature and interrupt bits are distinct; an interrupt comes from a block or a sourced feature."""
    for label, items in (("features", contract.features), ("interrupts", contract.interrupts)):
        names = [i.name for i in items]
        bits = [i.bit for i in items]
        if len(set(names)) != len(names) or len(set(bits)) != len(bits):
            raise ContractError(f"{label}: two entries share a name or a bit")
    origins = {b.name for b in contract.blocks} | {f.name for f in contract.features if not f.reserved}
    for irq in contract.interrupts:
        if irq.origin not in origins:
            raise ContractError(f"interrupts.{irq.name}: from `{irq.origin}` names no block and no sourced feature")


def _check_enums(contract: Contract) -> None:
    """A field naming an enum names a known one whose every value fits the field."""
    for reg in contract.registers:
        for f in reg.fields:
            if not f.enum:
                continue
            if f.enum not in contract.enums:
                raise ContractError(f"registers.{reg.name}.{f.name}: enum `{f.enum}` is not defined")
            wide = [v.name for v in contract.enums[f.enum] if not 0 <= v.value < 1 << f.width]
            if wide:
                raise ContractError(f"registers.{reg.name}.{f.name}: {wide} do not fit {f.width} bits")


def _check_directory(contract: Contract) -> None:
    """The entry carries BLOCK{IDENT, FEATURE, PRESENT}, OFFSET and BYTES; every ident and every FEATURE value
    fits; the unconditional FEATURE value is no bit of the 32-bit CHI_FEATURES word."""
    words = {r.name: r for r in contract.directory.registers}
    if sorted(words) != sorted(DIRECTORY_WORDS):
        raise ContractError(f"directory: words {sorted(words)} are not {list(DIRECTORY_WORDS)}")
    fields = {f.name: f for f in words["BLOCK"].fields}
    if sorted(fields) != sorted(DIRECTORY_BLOCK_FIELDS):
        raise ContractError(f"directory.BLOCK: fields {sorted(fields)} are not {list(DIRECTORY_BLOCK_FIELDS)}")
    if fields["PRESENT"].width != 1:
        raise ContractError("directory.BLOCK.PRESENT: is one bit")
    feature_width = fields["FEATURE"].width
    if not 32 <= contract.feature_always < 1 << feature_width:
        raise ContractError(f"feature_always {contract.feature_always:#x} is a feature bit (below 32) or does not "
                            f"fit BLOCK.FEATURE's {feature_width} bits")
    for b in contract.blocks:
        if not 0 < b.ident < 1 << fields["IDENT"].width:
            raise ContractError(f"blocks.{b.name}: ident {b.ident} does not fit BLOCK.IDENT's "
                                f"{fields['IDENT'].width} bits")
    for word in ("OFFSET", "BYTES"):
        if [(f.lsb, f.width) for f in words[word].fields] != [(0, 32)]:
            raise ContractError(f"directory.{word}: is one 32-bit field")
    count = [r for r in contract.registers if r.name == COUNT_REGISTER]
    if not count or [f.name for f in count[0].fields] != ["COUNT"]:
        raise ContractError(f"registers.{COUNT_REGISTER}: must exist with the one field COUNT, which a host reads "
                            f"to walk the directory")
    if (1 << count[0].fields[0].width) - 1 < contract.directory.count:
        raise ContractError(f"registers.{COUNT_REGISTER}.COUNT: {count[0].fields[0].width} bits cannot count the "
                            f"directory's {contract.directory.count} entries")


def _check_regions(contract: Contract) -> None:
    """Registers, then the PHY pin slots, then the directory, in order and inside the discovery block;
    SHAPE.INTERFACES can count every interface the PHY slots serve. (The RTL refuses more interfaces than
    slots, so a wider field never reports a count without its slots.)"""
    chi = next(b for b in contract.blocks if b.name == DISCOVERY_BLOCK)
    phy, directory = contract.phy, contract.directory
    phy_end = phy.base + phy.count * phy.stride
    dir_end = directory.base + directory.count * directory.stride
    if phy.base < contract.register_space_bytes or phy.base % 4:
        raise ContractError(f"phy_pins: base 0x{phy.base:X} is not a word at or above the register space")
    if phy_end > directory.base:
        raise ContractError(f"phy_pins: {phy.count} slots of 0x{phy.stride:X} end at 0x{phy_end:X}, "
                            f"past the directory at 0x{directory.base:X}")
    if directory.base % directory.stride:
        raise ContractError(f"directory: base 0x{directory.base:X} is not aligned to its stride")
    if dir_end > chi.size:
        raise ContractError(f"directory: {directory.count} entries end at 0x{dir_end:X}, past the "
                            f"0x{chi.size:X}-byte {DISCOVERY_BLOCK} block")
    if len(contract.blocks) > directory.count:
        raise ContractError(f"directory: {len(contract.blocks)} blocks need more than its {directory.count} entries")
    shape = [f for r in contract.registers if r.name == "SHAPE" for f in r.fields if f.name == "INTERFACES"]
    if shape and phy.count > (1 << shape[0].width) - 1:
        raise ContractError(f"registers.SHAPE.INTERFACES: {shape[0].width} bits cannot count the {phy.count} "
                            f"interfaces of the PHY pin slots")


def check(contract: Contract) -> None:
    """Every rule load() enforces on the contract itself, on a contract built any way."""
    _check_identity(contract)
    _check_blocks(contract)
    _check_csr(contract)
    _check_mailbox(contract)
    _check_bits(contract)
    _check_enums(contract)
    _check_directory(contract)
    _check_regions(contract)


# ---- the flat constant list and the directory model --------------------------------------------------------------

def _field_constants(prefix: str, fields: tuple[Field, ...], doc: str) -> list[Constant]:
    """`<prefix>_<field>_LSB` and `_WIDTH` for every field of one word."""
    out: list[Constant] = []
    for f in fields:
        out.append(Constant(f"{prefix}_{f.name}_LSB", f.lsb, f"{doc}.{f.name}: {f.doc} (lsb)", False))
        out.append(Constant(f"{prefix}_{f.name}_WIDTH", f.width, f"{doc}.{f.name} width", False))
    return out


def block_feature(contract: Contract, block: Block) -> int:
    """The directory FEATURE value of a block: its gating feature bit, or feature_always."""
    bits = {f.name: f.bit for f in contract.features}
    return bits.get(block.present, contract.feature_always)


def _block_constants(contract: Contract) -> list[Constant]:
    """The window and its blocks, by name."""
    out = [Constant("WINDOW_BYTES", contract.window_bytes, "the window one host maps", True),
           Constant("ADDR_W", (contract.window_bytes - 1).bit_length(), "window byte address bits", False),
           Constant("N_BLOCKS", len(contract.blocks), "blocks in the window, = DIR_COUNT", False),
           Constant("FEATURE_ALWAYS", contract.feature_always,
                    "directory FEATURE of a block every image carries (no feature bit)", True)]
    for b in contract.blocks:
        out += [Constant(f"BLK_{b.name}_IDENT", b.ident, f"{b.name}: its ident in the directory", False),
                Constant(f"BLK_{b.name}_OFFSET", b.offset, f"{b.name}: byte offset from the window base", True),
                Constant(f"BLK_{b.name}_BYTES", b.size, f"{b.name}: size in bytes", True),
                Constant(f"BLK_{b.name}_FEATURE", block_feature(contract, b),
                         f"{b.name}: the feature bit that says it is present, or FEATURE_ALWAYS", True)]
    return out


def _csr_constants(contract: Contract) -> list[Constant]:
    """Where the CSR block's identity sits."""
    csr = contract.csr_identity
    return [Constant("CSR_ID_OFFSET", csr.id_offset, "CSR block: ID register offset", True),
            Constant("CSR_ID_VALUE", csr.id_value, f"CSR block: ID value (\"{id_label(csr.id_value)}\")", True),
            Constant("CSR_VERSION_OFFSET", csr.version_offset, "CSR block: VERSION register offset", True),
            Constant("CSR_VERSION_MAJOR_LSB", csr.major_lsb, "CSR block: VERSION major (lsb)", False),
            Constant("CSR_VERSION_MAJOR_WIDTH", csr.major_width, "CSR block: VERSION major width", False)]


def _register_constants(contract: Contract) -> list[Constant]:
    """The discovery block's registers, the PHY pin slots and the directory entries."""
    out = [Constant("REGISTER_SPACE_BYTES", contract.register_space_bytes, "the registers live below this", True)]
    for reg in contract.registers:
        out.append(Constant(f"REG_{reg.name}", reg.offset, f"{reg.name} ({reg.access}): {reg.doc}", True))
        out += _field_constants(reg.name, reg.fields, reg.name)
    phy, directory = contract.phy, contract.directory
    out += [Constant("PHY_BASE", phy.base, "PHY pin slot 0", True),
            Constant("PHY_STRIDE", phy.stride, "bytes per PHY pin slot", True),
            Constant("PHY_SLOTS", phy.count, "PHY pin slots, one per possible interface", False)]
    out += _field_constants("PHY", phy.registers[0].fields, "PHY")
    out += [Constant("DIR_BASE", directory.base, "directory entry 0", True),
            Constant("DIR_STRIDE", directory.stride, "bytes per directory entry", True),
            Constant("DIR_ENTRIES", directory.count, "directory entries the block has room for", False)]
    for reg in directory.registers:
        out.append(Constant(f"DIR_REG_{reg.name}", reg.offset, f"entry word {reg.name}: {reg.doc}", True))
        out += _field_constants(f"DIR_{reg.name}", reg.fields, f"DIR {reg.name}")
    return out


def constants(contract: Contract) -> list[Constant]:
    """Every named value of the contract, in output order."""
    out = [Constant("MAGIC", contract.magic, "ID.MAGIC", True),
           Constant("MAJOR", contract.major, "ID.MAJOR", False),
           Constant("MINOR", contract.minor, "ID.MINOR", False),
           Constant("RELOAD_KEY", contract.reload_key, "the value a write to RELOAD must carry", True)]
    out += _block_constants(contract) + _csr_constants(contract)
    for enum, values in contract.enums.items():
        out += [Constant(f"{enum}_{v.name}", v.value, f"{enum}: {v.doc}", False) for v in values]
    out += _register_constants(contract)
    names = [c.name for c in out]
    twice = sorted({n for n in names if names.count(n) > 1})
    if twice:
        raise ContractError(f"constants: {twice} are each named twice; rename a register, field or block")
    return out


#: Per-block tables, indexed by directory entry: (table name, per-block constant suffix).
BLOCK_TABLES = (("BLK_IDENT_TBL", "IDENT"), ("BLK_OFFSET_TBL", "OFFSET"), ("BLK_BYTES_TBL", "BYTES"),
                ("BLK_FEATURE_TBL", "FEATURE"))


def tables(contract: Contract) -> list[tuple[str, list[str]]]:
    """(table name, member constant names) for every per-block table, in directory order."""
    return [(table, [f"BLK_{b.name}_{suffix}" for b in contract.blocks]) for table, suffix in BLOCK_TABLES]


def directory_words(contract: Contract, features_word: int) -> dict[int, int]:
    """The directory a fabric exposes for an image whose CHI_FEATURES reads `features_word`: byte offset in the
    CHI block -> 32-bit word, DIR_COUNT's word included. The reference model of the directory, independent of
    any emitted table."""
    directory = contract.directory
    words = {r.name: r for r in directory.registers}
    fields = {f.name: f for f in words["BLOCK"].fields}
    count = next(r for r in contract.registers if r.name == COUNT_REGISTER)
    out = {count.offset: len(contract.blocks) << count.fields[0].lsb}
    for n, b in enumerate(contract.blocks):
        feature = block_feature(contract, b)
        present = feature == contract.feature_always or bool(features_word >> feature & 1)
        entry = directory.base + n * directory.stride
        out[entry + words["BLOCK"].offset] = (b.ident << fields["IDENT"].lsb | feature << fields["FEATURE"].lsb
                                              | int(present) << fields["PRESENT"].lsb)
        out[entry + words["OFFSET"].offset] = b.offset
        out[entry + words["BYTES"].offset] = b.size
    return out


def id_label(value: int) -> str:
    """An identity word as the four characters it spells, most significant byte first ("MILN")."""
    return value.to_bytes(4, "big").decode("latin-1")


def window_target(contract: Contract, offset: int) -> Block | None:
    """The block whose slave answers a window offset, or None for an address no block covers (the window's
    decode answers it: reads 0, writes ignored). Inside a block, the block's own contract maps it."""
    return next((b for b in contract.blocks if b.offset <= offset < b.offset + b.size), None)
