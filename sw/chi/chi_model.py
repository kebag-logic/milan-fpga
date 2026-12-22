# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The control host interface contract, read from chi.yaml and validated.

One reading for every output. ``load()`` turns the YAML into a ``Contract``
and refuses one that could not be built, naming what is wrong: blocks that
overlap, leave the window, are not a power of two or not aligned to their
size; two blocks with one ident; a feature bit with no source; a field that
overlaps another or leaves its word; a register outside its space; PHY pin
slots or directory entries that spill their region; an interrupt source that
names nothing.

``constants()`` flattens the contract into the one named list every emitter
writes (``CHI_<name>`` in C and on the page, ``CHI_<name>_C`` in
SystemVerilog), so ``gen_chi.py --crosscheck`` can compare the outputs name by
name. The mailbox's size comes from ``sw/mailbox/mailbox.yaml`` and is never
restated here.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "mailbox"))

import mailbox_model  # noqa: E402

#: The contract this module reads unless told otherwise.
CONTRACT = HERE / "chi.yaml"

#: The block that holds the identity, the features and the directory.
DISCOVERY_BLOCK = "CHI"

#: A block's `present` value for a block every image carries.
ALWAYS = "always"

#: The FEATURE value of a block every image carries: no feature bit has it.
ALWAYS_BIT = 32

#: `bytes` value that takes the size from the mailbox contract.
MAILBOX_BYTES = "mailbox"

ACCESS_KINDS = ("ro", "rw", "wo")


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
    present: str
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
class Contract:
    """Everything chi.yaml says, validated."""

    major: int
    minor: int
    magic: int
    window_bytes: int
    reload_key: int
    blocks: tuple[Block, ...]
    features: tuple[Feature, ...]
    enums: dict[str, tuple[EnumValue, ...]]
    interrupts: tuple[Interrupt, ...]
    register_space_bytes: int
    registers: tuple[Register, ...]
    phy: Region
    directory: Region


@dataclass(frozen=True)
class Constant:
    """One named value every output carries: C ``CHI_<name>``, SV ``CHI_<name>_C``."""

    name: str
    value: int
    doc: str
    hexa: bool


def _need(node: dict[str, Any], key: str, where: str) -> Any:
    """A required key, or a named refusal."""
    if key not in node:
        raise ContractError(f"{where}: missing `{key}`")
    return node[key]


def _power_of_two(value: int) -> bool:
    """True for 1, 2, 4, ..."""
    return value > 0 and value & (value - 1) == 0


def _fields(raw: list[dict[str, Any]], where: str) -> tuple[Field, ...]:
    """Fields of one 32-bit word, refused when they overlap or leave it."""
    out: list[Field] = []
    used = 0
    for item in raw:
        name = str(_need(item, "name", where))
        lsb = int(_need(item, "lsb", f"{where}.{name}"))
        width = int(_need(item, "width", f"{where}.{name}"))
        if width < 1 or lsb < 0 or lsb + width > 32:
            raise ContractError(f"{where}.{name}: bits [{lsb + width - 1}:{lsb}] leave the 32-bit word")
        mask = ((1 << width) - 1) << lsb
        if used & mask:
            raise ContractError(f"{where}.{name}: overlaps another field")
        used |= mask
        out.append(Field(name, lsb, width, str(item.get("doc", "")), str(item.get("enum", ""))))
    if len({f.name for f in out}) != len(out):
        raise ContractError(f"{where}: two fields share a name")
    return tuple(out)


def _bit_fields(items: tuple[Feature, ...] | tuple[Interrupt, ...]) -> list[dict[str, Any]]:
    """The one-bit fields a feature or interrupt list stands for."""
    return [{"name": i.name, "lsb": i.bit, "width": 1, "doc": i.doc} for i in items]


def _register(item: dict[str, Any], where: str, named: dict[str, list[dict[str, Any]]]) -> Register:
    """One register; `fields` may name a list (`features`, `interrupts`) instead of giving one."""
    name = str(_need(item, "name", where))
    here = f"{where}.{name}"
    offset = int(_need(item, "offset", here))
    access = str(item.get("access", "ro"))
    if access not in ACCESS_KINDS:
        raise ContractError(f"{here}: access `{access}` is not one of {ACCESS_KINDS}")
    raw = _need(item, "fields", here)
    if isinstance(raw, str):
        if raw not in named:
            raise ContractError(f"{here}: fields `{raw}` names no list")
        raw = named[raw]
    return Register(name, offset, access, str(item.get("doc", "")), _fields(raw, here))


def _registers(raw: list[dict[str, Any]], where: str, limit: int,
               named: dict[str, list[dict[str, Any]]]) -> tuple[Register, ...]:
    """A register run, refused on a duplicate name or offset, or an unaligned or out-of-space offset."""
    out = tuple(_register(item, where, named) for item in raw)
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


def _block(item: dict[str, Any], mailbox_bytes: int) -> Block:
    """One block of the window; `bytes: mailbox` takes the mailbox contract's window."""
    name = str(_need(item, "name", "blocks"))
    where = f"blocks.{name}"
    size = _need(item, "bytes", where)
    size = mailbox_bytes if size == MAILBOX_BYTES else int(size)
    return Block(name, int(_need(item, "ident", where)), int(_need(item, "offset", where)), size,
                 str(_need(item, "present", where)), str(item.get("doc", "")))


def _feature(item: dict[str, Any]) -> Feature:
    """One feature bit: a source, or reserved, never both or neither."""
    name = str(_need(item, "name", "features"))
    source = str(item.get("source", ""))
    reserved = bool(item.get("reserved", False))
    if bool(source) == reserved:
        raise ContractError(f"features.{name}: a feature bit names a `source` or is `reserved`, not "
                            f"{'both' if reserved else 'neither'}")
    return Feature(name, int(_need(item, "bit", f"features.{name}")), source, reserved, str(item.get("doc", "")))


def _region(raw: dict[str, Any], where: str, named: dict[str, list[dict[str, Any]]]) -> Region:
    """The PHY pins (one register per slot, its fields given) or the directory (registers given)."""
    base = int(_need(raw, "base", where))
    stride = int(_need(raw, "stride", where))
    count = int(_need(raw, "slots" if "slots" in raw else "entries", where))
    if "registers" in raw:
        regs = _registers(raw["registers"], where, stride, named)
    else:
        regs = (Register("SLOT", 0, str(raw.get("access", "rw")), str(raw.get("doc", "")),
                         _fields(_need(raw, "fields", where), where)),)
    if not _power_of_two(stride) or stride < 4:
        raise ContractError(f"{where}: stride 0x{stride:X} is not a power of two of at least one word")
    return Region(base, stride, count, str(raw.get("doc", "")), regs)


def _enums(raw: dict[str, list[dict[str, Any]]]) -> dict[str, tuple[EnumValue, ...]]:
    """The enumerated values, refused on a duplicate name or value."""
    out: dict[str, tuple[EnumValue, ...]] = {}
    for enum, values in raw.items():
        items = tuple(EnumValue(str(_need(v, "name", f"enums.{enum}")), int(_need(v, "value", f"enums.{enum}")),
                                str(v.get("doc", ""))) for v in values)
        if len({v.name for v in items}) != len(items) or len({v.value for v in items}) != len(items):
            raise ContractError(f"enums.{enum}: two values share a name or a value")
        out[str(enum)] = items
    return out


def load(path: Path = CONTRACT, mailbox_bytes: int | None = None) -> Contract:
    """Read and validate the contract; the mailbox's size defaults to the mailbox contract's window."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if mailbox_bytes is None:
        mailbox_bytes = mailbox_model.load().window_bytes
    features = tuple(_feature(item) for item in _need(raw, "features", "contract"))
    interrupts = tuple(Interrupt(str(_need(i, "name", "interrupts")), int(_need(i, "bit", "interrupts")),
                                 str(_need(i, "from", "interrupts")), str(i.get("doc", "")))
                       for i in _need(raw, "interrupts", "contract"))
    named = {"features": _bit_fields(features), "interrupts": _bit_fields(interrupts)}
    version = _need(raw, "version", "contract")
    space = int(_need(raw, "register_space_bytes", "contract"))
    contract = Contract(
        major=int(_need(version, "major", "version")), minor=int(_need(version, "minor", "version")),
        magic=int(_need(raw, "magic", "contract")), window_bytes=int(_need(raw, "window_bytes", "contract")),
        reload_key=int(_need(raw, "reload_key", "contract")),
        blocks=tuple(_block(item, mailbox_bytes) for item in _need(raw, "blocks", "contract")),
        features=features, enums=_enums(_need(raw, "enums", "contract")), interrupts=interrupts,
        register_space_bytes=space,
        registers=_registers(_need(raw, "registers", "contract"), "registers", space, named),
        phy=_region(_need(raw, "phy_pins", "contract"), "phy_pins", named),
        directory=_region(_need(raw, "directory", "contract"), "directory", named))
    check(contract)
    return contract


def _check_identity(contract: Contract) -> None:
    """The identity word's fields hold the magic and the versions; the window and the key are sane."""
    if not 0 < contract.magic <= 0xFFFF:
        raise ContractError(f"magic 0x{contract.magic:X} does not fit ID.MAGIC's 16 bits")
    if not (0 <= contract.major <= 0xFF and 0 <= contract.minor <= 0xFF):
        raise ContractError(f"version {contract.major}.{contract.minor} does not fit ID's 8-bit fields")
    if not _power_of_two(contract.window_bytes):
        raise ContractError(f"window_bytes 0x{contract.window_bytes:X} is not a power of two")
    if not 0 < contract.reload_key <= 0xFFFF_FFFF:
        raise ContractError(f"reload_key 0x{contract.reload_key:X} is not a nonzero 32-bit value")


def _check_blocks(contract: Contract) -> None:
    """Blocks are aligned powers of two inside the window, apart, with distinct names and idents."""
    features = {f.name: f for f in contract.features}
    for b in contract.blocks:
        where = f"blocks.{b.name}"
        if not _power_of_two(b.size) or b.offset % b.size:
            raise ContractError(f"{where}: 0x{b.size:X} bytes at 0x{b.offset:X} is not a power of two "
                                f"aligned to its size")
        if b.offset < 0 or b.offset + b.size > contract.window_bytes:
            raise ContractError(f"{where}: [0x{b.offset:X}, 0x{b.offset + b.size:X}) leaves the "
                                f"0x{contract.window_bytes:X}-byte window")
        if not 0 < b.ident <= 0xFFFF:
            raise ContractError(f"{where}: ident {b.ident} does not fit DIR BLOCK.IDENT's 16 bits")
        if b.present != ALWAYS and (b.present not in features or features[b.present].reserved):
            raise ContractError(f"{where}: present `{b.present}` is neither `{ALWAYS}` nor a sourced feature")
    for i, a in enumerate(contract.blocks):
        for b in contract.blocks[i + 1:]:
            if a.offset < b.offset + b.size and b.offset < a.offset + a.size:
                raise ContractError(f"blocks.{b.name}: overlaps blocks.{a.name}")
            if a.ident == b.ident:
                raise ContractError(f"blocks.{b.name}: ident {b.ident} is also blocks.{a.name}'s")
            if a.name == b.name:
                raise ContractError(f"blocks.{b.name}: named twice")
    if DISCOVERY_BLOCK not in {b.name for b in contract.blocks}:
        raise ContractError(f"blocks: no `{DISCOVERY_BLOCK}` block holds the discovery registers")


def _check_bits(contract: Contract) -> None:
    """Feature and interrupt bits are distinct; an interrupt comes from a block or a feature."""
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


def _check_regions(contract: Contract) -> None:
    """Registers, then the PHY pin slots, then the directory, in order and inside the discovery block."""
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


def check(contract: Contract) -> None:
    """Every rule load() enforces, on a contract built any way."""
    _check_identity(contract)
    _check_blocks(contract)
    _check_bits(contract)
    _check_enums(contract)
    _check_regions(contract)


def _field_constants(prefix: str, fields: tuple[Field, ...], doc: str) -> list[Constant]:
    """`<prefix>_<field>_LSB` and `_WIDTH` for every field of one word."""
    out: list[Constant] = []
    for f in fields:
        out.append(Constant(f"{prefix}_{f.name}_LSB", f.lsb, f"{doc}.{f.name}: {f.doc} (lsb)", False))
        out.append(Constant(f"{prefix}_{f.name}_WIDTH", f.width, f"{doc}.{f.name} width", False))
    return out


def _block_constants(contract: Contract) -> list[Constant]:
    """The window and its blocks, by name."""
    bits = {f.name: f.bit for f in contract.features}
    out = [Constant("WINDOW_BYTES", contract.window_bytes, "the window one host maps", True),
           Constant("ADDR_W", (contract.window_bytes - 1).bit_length(), "window byte address bits", False),
           Constant("N_BLOCKS", len(contract.blocks), "blocks in the window, = DIR_COUNT", False),
           Constant("ALWAYS", ALWAYS_BIT, "a block's FEATURE when every image carries it", False)]
    for b in contract.blocks:
        out += [Constant(f"BLK_{b.name}_IDENT", b.ident, f"{b.name}: its ident in the directory", False),
                Constant(f"BLK_{b.name}_OFFSET", b.offset, f"{b.name}: byte offset from the window base", True),
                Constant(f"BLK_{b.name}_BYTES", b.size, f"{b.name}: size in bytes", True),
                Constant(f"BLK_{b.name}_FEATURE", bits.get(b.present, ALWAYS_BIT),
                         f"{b.name}: the feature bit that says it is present, or ALWAYS", False)]
    return out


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
    out += _block_constants(contract)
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
