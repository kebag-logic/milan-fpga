# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Write the control face's struct types into KL_mbx_pkg.sv, from the contract.

A type groups the fields that cross together: what firmware publishes, the
settings of one commit, and the question of each window. A module then names a
field once, and its width and comment come from ``mailbox.yaml``.

``TYPES`` holds what the contract does not say: a field's name in the type, and
the order of the fields in a transfer, first field in the highest bits.
Everything else is read from the contract. ``check`` refuses a contract field that no type carries, so a field
added to the YAML cannot be forgotten on its way to the datapath.

The one-bit fields of a register in ``FLAGS`` form a type of their own, in the
register's bit order. A flag added to the contract needs no change here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from mailbox_model import Contract, ContractError, Field, Register

#: One-bit fields that travel as a group: type name -> their register.
FLAGS = {"mbx_restore_t": "F_RESTORE", "mbx_nvm_t": "F_NVM"}

#: Contract fields no type carries, and why.
NOT_CARRIED = {"F_CTRL.READY": "it stays in the mailbox: the datapath does not read it"}


@dataclass(frozen=True)
class Member:
    """One field of a type: its name, and what it carries.

    ``source`` is a register's field, ``REGISTER.FIELD``. Two of them, high
    word first, make one 64-bit field. A name of ``FLAGS`` makes the field a
    group of flags.
    """

    name: str
    source: tuple[str, ...]


@dataclass(frozen=True)
class StructType:
    """One type: its name, what its value is and how long it holds, and its fields, highest bits first."""

    name: str
    valid: str
    members: tuple[Member, ...]


def _members(*rows: tuple[str, ...]) -> tuple[Member, ...]:
    """Members from rows of (name, source, ...)."""
    return tuple(Member(name, tuple(source)) for name, *source in rows)


TYPES = (
    StructType("mbx_pub_t", "a level: the last values firmware published", _members(
        ("da_gate", "DA_GATE.OPEN"), ("licence", "LICENCE.ACTIVE"), ("talker_decl", "TALKER_DECL.DECLARED"),
        ("src_sid", "SRC_SID_HI.SID", "SRC_SID_LO.SID"), ("idle_slope_bps", "IDLE_SLOPE.BPS"),
        ("dom_vid", "SR_DOMAIN.VID"), ("dom_prio", "SR_DOMAIN.PRIORITY"), ("dom_adopted", "SR_DOMAIN.ADOPTED"),
        ("bound", "BINDING.BOUND"), ("sid_valid", "BINDING.SID_VALID"), ("started", "BINDING.STARTED"),
        ("sid", "SID_HI.SID", "SID_LO.SID"))),
    StructType("mbx_face_t", "the settings of one commit: "
                             "the mailbox holds them until the commit is acknowledged", _members(
        ("cur_config", "F_ENTITY.CUR_CONFIG"), ("identify", "F_ENTITY.IDENTIFY"),
        ("clk_src_index", "F_CLOCK.SOURCE_INDEX"), ("lock_held", "F_AECP.LOCK_HELD"),
        ("dyn_dirty", "F_AECP.DYN_DIRTY"), ("pt_offset_ns", "F_PT_OFFSET.NS"),
        ("pt_offset_v", "F_SRC_VALID.PT_OFFSET"), ("fmt_out", "F_FMT_OUT_HI.FMT", "F_FMT_OUT_LO.FMT"),
        ("fmt_out_v", "F_SRC_VALID.FMT_OUT"), ("fmt_in", "F_FMT_IN_HI.FMT", "F_FMT_IN_LO.FMT"),
        ("fmt_in_v", "F_SNK_VALID.FMT_IN"), ("restore", "mbx_restore_t"), ("rs_cause", "F_RESTORE.RS_CAUSE"),
        ("restore_cause", "F_RESTORE.CAUSE"), ("nvm", "mbx_nvm_t"), ("nvm_verdict", "F_NVM.VERDICT"))),
    StructType("mbx_ctr_q_t", "the question of the CTR window: held while its request is open", _members(
        ("desc_type", "CTR_REQ.TYPE"), ("desc_index", "CTR_REQ.INDEX"), ("word", "CTR_WORD.WORD"))),
    StructType("mbx_amap_q_t", "the question of the AMAP window: held while its request is open", _members(
        ("desc_type", "AMAP_REQ.TYPE"), ("desc_index", "AMAP_REQ.INDEX"), ("map_index", "AMAP_PAGE.MAP_INDEX"),
        ("sel", "AMAP_PAGE.SEL"), ("rec", "AMAP_PAGE.REC"))),
    StructType("mbx_edit_q_t", "the question of the EDIT window: held while its request is open", _members(
        ("phase", "EDIT_BEAT.PHASE"), ("remove", "EDIT_BEAT.REMOVE"), ("desc_type", "EDIT_REQ.TYPE"),
        ("desc_index", "EDIT_REQ.INDEX"), ("count", "EDIT_BEAT.COUNT"), ("rec", "EDIT_BEAT.REC"),
        ("record", "EDIT_RECORD_HI.RECORD", "EDIT_RECORD_LO.RECORD"),
        ("value", "EDIT_VALUE_HI.VALUE", "EDIT_VALUE_LO.VALUE"))),
    StructType("mbx_gsi_q_t", "the question of the GSI window: held while its request is open", _members(
        ("kind", "GSI_SEL.KIND"), ("desc_type", "GSI_REQ.TYPE"), ("desc_index", "GSI_REQ.INDEX"),
        ("sel", "GSI_SEL.SEL"), ("ord", "GSI_SEL.ORD"), ("prop", "GSI_PROP_HI.FMT", "GSI_PROP_LO.FMT"))),
)


def _fields(contract: Contract) -> dict[str, tuple[Register, Field, str]]:
    """Every field the types must carry: its register, itself, and the constant that counts its entries, if any."""
    held = {n for w in contract.face_windows for n in (w.go, w.status, *w.data)}
    single = contract.pub_registers + tuple(r for r in contract.face_registers if r.name not in held
                                            and r.access == "rw")
    groups = ((single, ""), (contract.pub_source_registers + contract.face_source_registers, "MBX_N_PUB_SOURCES_C"),
              (contract.pub_sink_registers + contract.face_sink_registers, "MBX_N_PUB_SINKS_C"))
    return {f"{r.name}.{f.name}": (r, f, entries) for regs, entries in groups for r in regs for f in r.fields}


def _flags(contract: Contract, type_name: str) -> list[Field]:
    """The one-bit fields of a flag type's register, highest bit first."""
    reg = next(r for r in contract.face_registers if r.name == FLAGS[type_name])
    return sorted((f for f in reg.fields if f.width == 1), key=lambda f: -f.lsb)


def _check_table(types: tuple[StructType, ...]) -> None:
    """Each member has a name of its own in its type, and one source, or two if they are register fields."""
    for struct in types:
        names = [member.name for member in struct.members]
        for member in struct.members:
            if names.count(member.name) > 1:
                raise ContractError(f"{struct.name}.{member.name} is the name of two members")
            if len(member.source) != 1 and (len(member.source) != 2 or member.source[0] in FLAGS):
                raise ContractError(f"{struct.name}.{member.name} has {len(member.source)} sources: a group of flags "
                                    "has one, any other member one or two")


def check(contract: Contract, types: tuple[StructType, ...] = TYPES) -> None:
    """Every contract field is in exactly one type, or named in NOT_CARRIED, and each member is one the types can
    hold."""
    _check_table(types)
    fields = _fields(contract)
    carried: list[str] = []
    for struct in types:
        for member in struct.members:
            if member.source[0] in FLAGS:
                reg = FLAGS[member.source[0]]
                flags = _flags(contract, member.source[0])
                if [f.lsb for f in flags] != list(range(len(flags)))[::-1]:
                    raise ContractError(f"{reg}: its one-bit fields are not its lowest bits in a row, so "
                                        f"{member.source[0]} would not read as the register does")
                carried += [f"{reg}.{f.name}" for f in flags]
                continue
            unknown = [s for s in member.source if s not in fields]
            if unknown:
                raise ContractError(f"{struct.name}.{member.name} carries {unknown[0]}, which the face does not have")
            if len(member.source) == 2 and any(fields[s][1].width != 32 for s in member.source):
                raise ContractError(f"{struct.name}.{member.name} joins two words, and one is not 32 bits wide")
            carried += member.source
    twice = sorted({s for s in carried if carried.count(s) > 1})
    lost = sorted(set(fields) - set(carried) - set(NOT_CARRIED))
    if twice or lost:
        raise ContractError("; ".join([f"{s} is in two places of the types" for s in twice]
                                      + [f"{s} is in no type: add it to mailbox_types.TYPES" for s in lost]))


def _member_lines(contract: Contract, member: Member) -> str:
    """One field of a type, as the package writes it."""
    if member.source[0] in FLAGS:
        return f"    {member.source[0]} {member.name};   //! the flags of {FLAGS[member.source[0]]}"
    fields = _fields(contract)
    reg, fld, entries = fields[member.source[0]]
    joined = len(member.source) == 2
    dims = f"[{entries}-1:0]" if entries else ""
    if joined:
        dims += "[63:0]"
    elif fld.width > 1 or not entries:
        dims += f"[MBX_{reg.name}_{fld.name}_WIDTH_C-1:0]"
    # a joined field's text without the bit range that names one of its words
    doc = fld.doc.partition("[")[0] if joined else fld.doc
    each = {"MBX_N_PUB_SOURCES_C": "for each source, ", "MBX_N_PUB_SINKS_C": "for each sink, "}.get(entries, "")
    return f"    logic {dims} {member.name};   //! {', '.join(member.source)}: {each}{doc}"


def emit(contract: Contract) -> list[str]:
    """The package's lines for every type."""
    check(contract)
    out: list[str] = []
    for name, reg in FLAGS.items():
        out += [f"  //! the one-bit fields of {reg}, in the register's bit order", "  typedef struct packed {"]
        out += [f"    logic {f.name.lower()};   //! {f.doc}" for f in _flags(contract, name)]
        out += [f"  }} {name};", ""]
    for struct in TYPES:
        out += [f"  //! {struct.valid}", "  typedef struct packed {"]
        out += [_member_lines(contract, m) for m in struct.members]
        out += [f"  }} {struct.name};", ""]
    return out


#: The form of one field: its kind, ``logic`` or the name of a flag type, and the number of entries of each of
#: its ranges, outer range first. No ranges: one bit, or one group of flags. None: a form this reader does not know.
Shape = tuple[str, tuple[int, ...]] | None

#: What a reader of the package sees: a type's body, one field of it, and one range of a field:
#: from a number, or from one below a constant, down to 0. Any other form is refused, not understood.
STRUCT = re.compile(r"^  typedef struct packed \{\n(.*?)^  \} (\w+);$", re.M | re.S)
FIELD = re.compile(r"    (\w+) ?((?:\[[^\]]+\])*) (\w+);(?:   //! .*)?")
RANGE = re.compile(r"\[(?:(\d+)|MBX_(\w+)_C-1):0\]")


def _wanted(contract: Contract, member: Member) -> Shape:
    """The form of one field, from the contract alone: the entries of its group, then the bits of one entry."""
    if member.source[0] in FLAGS:
        return member.source[0], ()
    count = {"MBX_N_PUB_SOURCES_C": contract.pub_sources, "MBX_N_PUB_SINKS_C": contract.pub_sinks}
    _, fld, entries = _fields(contract)[member.source[0]]
    outer = (count[entries],) if entries else ()
    width = 32 * len(member.source) if len(member.source) == 2 else fld.width
    # one bit for each entry needs no range of its own
    return "logic", outer if outer and width == 1 else (*outer, width)


def layout(contract: Contract) -> dict[str, list[tuple[str, Shape]]]:
    """Every type's fields and their forms, from the contract alone."""
    out = {name: [(f.name.lower(), ("logic", ())) for f in _flags(contract, name)] for name in FLAGS}
    return out | {struct.name: [(m.name, _wanted(contract, m)) for m in struct.members] for struct in TYPES}


def _shape(kind: str, dims: str, constants: dict[str, int]) -> Shape:
    """The form of one field as the package writes it, or None for a range or a constant this reader does not know."""
    entries = []
    for dim in re.findall(r"\[[^\]]*\]", dims):
        found = RANGE.fullmatch(dim)
        if not found or not (found[1] or found[2] in constants):
            return None
        entries.append(int(found[1]) + 1 if found[1] else constants[found[2]])
    return kind, tuple(entries)


def read(text: str, constants: dict[str, int]) -> list[tuple[str, list[tuple[str, Shape]]]]:
    """Every type in the package's order, with its fields and their forms; a line of no known form as a field of no
    form, under its own text."""
    out = []
    for body, name in STRUCT.findall(text):
        members: list[tuple[str, Shape]] = []
        for line in body.splitlines():
            found = FIELD.fullmatch(line)
            members.append((found[3], _shape(found[1], found[2], constants)) if found else (line.strip(), None))
        out.append((name, members))
    return out


def findings(contract: Contract, text: str, constants: dict[str, int]) -> list[str]:
    """Where the package's types differ from the contract: a type is missing or written twice, or a field, its form
    or its place is another."""
    want, written, out = layout(contract), read(text, constants), []
    names, got = [name for name, _ in written], dict(written)
    if len(re.findall(r"\btypedef\b", text)) != len(written):
        out.append("SV package: a type of a form the check does not read")
    out += [f"SV package: the type {name} is written twice" for name in sorted(got) if names.count(name) > 1]
    if sorted(names) == sorted(want) and names != list(want):
        out.append(f"SV package: the types stand in another order: {', '.join(names)}")
    for name, members in want.items():
        if name not in got:
            out.append(f"SV package: the type {name} is missing")
        elif dict(got[name]) != dict(members):
            differ = sorted({field for field, _ in set(got[name]) ^ set(members)})
            out.append(f"SV package: {name} differs from the contract in {', '.join(differ)}")
        elif got[name] != members:
            out.append(f"SV package: {name} has its fields in another order: {', '.join(f for f, _ in got[name])}")
    return out + [f"SV package: the type {name} is not in the contract" for name in sorted(set(got) - set(want))]
