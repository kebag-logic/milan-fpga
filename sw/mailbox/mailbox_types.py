# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Write the control face's struct types into KL_mbx_pkg.sv, from the contract.

A type groups the fields that cross together: what firmware publishes, the
settings of one commit, and the question of each window. A module then names a
field once, and its width and comment come from ``mailbox.yaml``.

``TYPES`` holds what the contract does not say: a field's name in the type, and
the order of the fields in a transfer, first field in the highest bits.
Everything else is read from the contract. ``check`` refuses a contract field that no type carries, so a field
added to the YAML cannot be forgotten on its way to the datapath. It also refuses a question whose fields are not
exactly those its window holds while the request is open.

The one-bit fields of a register in ``FLAGS`` form a type of their own, in the
register's bit order. A flag added to the contract needs no change here.

``side_types`` adds the types that differ between the two sides of the clock
crossing: a request and an answer for each window, and the events. ``_sys_t``
is the mailbox's side, ``_dp_t`` the datapath's. Their fields come from the
contract's windows, from ``EVENTS`` and from ``DP_EVENTS``. ``_side_forms`` says
apart from it what those types must be, and ``check`` compares the two before
anything is written. ``findings`` compares the written text, with the
ranges that a constant names.
"""

from __future__ import annotations

import itertools
import math
import re
from dataclasses import dataclass

from mailbox_model import Contract, ContractError, Field, Register, Window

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


@dataclass(frozen=True)
class SideMember:
    """One field of a type of one side: its name, its width as the package writes it and as a number (a type
    of its own: that type's name and 0), and what it says."""

    name: str
    width: str
    bits: int
    doc: str


#: The form of one field: its kind, ``logic`` or the name of another type, and the number of entries of each of
#: its ranges, outer range first. No ranges: one bit, or one value of that type. None: a form this reader does not know.
Shape = tuple[str, tuple[int, ...]] | None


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

#: The events the datapath reports, highest bits first: a field's name, the fields of the event's record that give its
#: width, high word first, and what it says. An event's name alone makes a field of one bit.
EVENTS = (
    ("ctr_chg_p", ("COUNTERS_CHANGED",), "pulse: a served descriptor's counters moved"),
    ("ctr_chg_type", ("COUNTERS_CHANGED.W1.TYPE",), "its descriptor_type, valid with ctr_chg_p; "
     "a descriptor the mailbox keeps no bit for, as ffff from KL_mbx_cdc, posts ALL"),
    ("ctr_chg_index", ("COUNTERS_CHANGED.W1.INDEX",), "its descriptor_index, valid with ctr_chg_p"),
    ("avb_chg_p", ("AVB_INFO_CHANGED",), "pulse: a served GET_AVB_INFO word changed"),
    ("asp_chg_p", ("AS_PATH_CHANGED",), "pulse: the served AS_PATH sequence changed"),
    ("amap_wr_p", ("AMAP_LIVE_WRITE",), "pulse: an edit's commit beat changed the live map"),
    ("link_up", ("LINK",), "a level: the link is up; 0 after reset until the first transfer"),
    ("gm_change_p", ("GM",), "pulse: a new grandmaster or gPTP domain"),
    ("gm_id", ("GM.W2.ID_HI", "GM.W1.ID_LO"), "gptp_grandmaster_id, held from a cycle before gm_change_p"),
    ("gptp_domain", ("GM.W3.DOMAIN",), "gptp_domain_number, held from a cycle before gm_change_p"),
)
#: Where the datapath's side of the events differs from ``EVENTS``, by the name there: its own name, and what it says.
DP_EVENTS = {
    "ctr_chg_p": ("ctr_chg_valid", "a served descriptor's counters moved: one descriptor a cycle while any waits"),
    "ctr_chg_type": ("ctr_chg_type", "its descriptor_type, valid with ctr_chg_valid"),
    "ctr_chg_index": ("ctr_chg_index", "its descriptor_index, valid with ctr_chg_valid"),
    "link_up": ("link_up", "a level, always valid: the link as the rest of the device sees it"),
    "gm_id": ("gm_id", "a level, always valid: the gptp_grandmaster_id of this moment"),
    "gptp_domain": ("gptp_domain", "a level, always valid: the gptp_domain_number of this moment"),
}
#: Events the mailbox makes itself.
OWN_EVENTS = {"TIMER", "TICK"}
#: Fields of a datapath event's record that the mailbox fills itself, by the field's name.
OWN_EVENT_FIELDS = {"COUNT": "how often the event came since its last record", "NOW_MS": "the mailbox's time",
                    "ALL": "the mailbox keeps no bit for the descriptor", "UP": "link_up itself"}

EventRow = tuple[str, tuple[str, ...], str]
#: A type of one side: its name, what its value is and when it is valid, and its fields.
SideType = tuple[str, str, tuple[SideMember, ...]]

#: The window protocol: the types of each window ``w``, ``mbx_<w>_<key>``, and what each member carries, highest bits
#: first. ``side_types`` does not read this table: it is what the types it makes are compared with.
WINDOW_PROTOCOL = {"sys_req_t": (("req", "bit"), ("tag", "tag"), ("q", "question")),
                   "sys_ans_t": (("ans_p", "bit"), ("tag", "tag"), ("data", "answer")),
                   "dp_req_t": (("req", "bit"), ("q", "question")),
                   "dp_ans_t": (("waiting", "bit"), ("data", "answer"))}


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


def _event_member(contract: Contract, name: str, source: tuple[str, ...], doc: str) -> SideMember:
    """One field of the events' type, its width from the event's record."""
    if "." not in source[0]:
        return SideMember(name, "", 1, doc)
    widths = {f"{e.name}.W{w.index}.{f.name}": f.width for e in contract.event_types for w in e.words for f in w.fields}
    bits = sum(widths[s] for s in source)
    # two words joined have their number of bits, a single field the constant that names it
    text = str(bits - 1) if len(source) == 2 else f"MBX_EV_{source[0].replace('.', '_')}_WIDTH_C-1"
    return SideMember(name, f"[{text}:0]", bits, doc)


def _window_types(contract: Contract, window: Window) -> list[SideType]:
    """A window's request and answer, on the mailbox's side and on the datapath's."""
    regs, low = {r.name: r for r in contract.face_registers}, window.name.lower()
    tag = next(f.width for f in regs[window.status].fields if f.name == "TAG")
    tag_range, bits = f"[MBX_{window.status}_TAG_WIDTH_C-1:0]", 32 * len(window.data)
    question, answer = f"mbx_{low}_q_t", f"[{bits - 1}:0]"
    return [
        (f"mbx_{low}_sys_req_t", f"the {window.name} window's request, in the mailbox's clock and reset: "
         "tag and q are valid and hold while req is high", (
             SideMember("req", "", 1, "a request is open, until its answer or its timeout"),
             SideMember("tag", tag_range, tag, "the request's tag"),
             SideMember("q", question, 0, "the question"))),
        (f"mbx_{low}_sys_ans_t", f"the {window.name} window's answer, in the mailbox's clock and reset: "
         "tag and data are valid with ans_p", (
             SideMember("ans_p", "", 1, "pulse: the answer"),
             SideMember("tag", tag_range, tag, "the tag of the request it answers"),
             SideMember("data", answer, bits, "the answer"))),
        (f"mbx_{low}_dp_req_t", f"the {window.name} window's request, in the datapath's clock and reset: "
         "q is valid from the clock before req rises, and holds while req is high", (
             SideMember("req", "", 1, "a request is open, until its answer or a newer request"),
             SideMember("q", question, 0, "the question"))),
        (f"mbx_{low}_dp_ans_t", f"the {window.name} window's answer, in the datapath's clock and reset: "
         "data is valid while the request is open and waiting is low", (
             SideMember("waiting", "", 1, "the answer is not there yet"),
             SideMember("data", answer, bits, "the answer"))),
    ]


def side_types(contract: Contract, events: tuple[EventRow, ...] = EVENTS) -> list[SideType]:
    """The types that differ between the crossing's two sides: each one's name, when it is valid, and its fields."""
    out = [each for window in contract.face_windows for each in _window_types(contract, window)]
    for side, clock, rows in (("sys", "mailbox", events), ("dp", "datapath", _dp_events(events))):
        valid = f"the datapath's events, in the {clock}'s clock and reset: each field says when it is valid"
        out.append((f"mbx_evt_{side}_t", valid, tuple(_event_member(contract, *row) for row in rows)))
    return out


def _dp_events(events: tuple[EventRow, ...]) -> tuple[EventRow, ...]:
    """The events as the datapath's side names them."""
    unknown = sorted(set(DP_EVENTS) - {name for name, *_ in EVENTS})
    if unknown:
        raise ContractError(f"mailbox_types.DP_EVENTS names {unknown[0]}, which EVENTS does not have")
    renamed = [(DP_EVENTS.get(name, (name, doc)), source) for name, source, doc in events]
    return tuple((name, source, doc) for (name, doc), source in renamed)


def _logic(bits: int) -> Shape:
    """The form of a plain field: one bit has no range."""
    return "logic", (bits,) if bits > 1 else ()


def _side_forms(contract: Contract, events: tuple[EventRow, ...] = EVENTS) -> dict[str, list[tuple[str, Shape]]]:
    """What the types of the two sides must be, by the window protocol and the records of the events. It shares
    no calculation with ``side_types``, so an error there cannot give its own expected answer."""
    tags = {r.name: f.width for r in contract.face_registers for f in r.fields if f.name == "TAG"}
    out: dict[str, list[tuple[str, Shape]]] = {}
    for w in contract.face_windows:
        carried = {"bit": _logic(1), "tag": _logic(tags[w.status]), "question": (f"mbx_{w.name.lower()}_q_t", ()),
                   "answer": _logic(sum(32 for _ in w.data))}
        for key, members in WINDOW_PROTOCOL.items():
            out[f"mbx_{w.name.lower()}_{key}"] = [(name, carried[what]) for name, what in members]
    record = {(e.name, f"W{w.index}", f.name): f.width for e in contract.event_types for w in e.words for f in w.fields}
    forms = [(name, _logic(sum(record[tuple(s.split("."))] for s in row) if "." in row[0] else 1))
             for name, row, _ in events]
    # the datapath's side has the same fields in the same places, some under a name of their own
    own = {name: renamed for name, (renamed, _) in DP_EVENTS.items()}
    return out | {"mbx_evt_sys_t": forms, "mbx_evt_dp_t": [(own.get(name, name), form) for name, form in forms]}


def _spelled(member: tuple[str, Shape] | None) -> str:
    """One member of a type for a message: its name, then its bits or the type it has."""
    if member is None:
        return "nothing"
    name, (kind, ranges) = member
    return f"{name} of {ranges[0] if ranges else 1} bits" if kind == "logic" else f"{name} of type {kind}"


def _check_sides(contract: Contract, events: tuple[EventRow, ...], sides: list[SideType]) -> None:
    """The types of the two sides have the members, the order and the widths of the window protocol, and each
    range written as a number has the member's bits."""
    want, names = _side_forms(contract, events), [name for name, *_ in sides]
    if names != list(want):
        raise ContractError(f"the types of the two sides are {', '.join(names)}: the protocol has "
                            f"{', '.join(want)}")
    for name, _, members in sides:
        got = [(m.name, _logic(m.bits) if m.bits else (m.width, ())) for m in members]
        if got != want[name]:
            have, need = next(pair for pair in itertools.zip_longest(got, want[name]) if pair[0] != pair[1])
            raise ContractError(f"{name} has {_spelled(have)} where the protocol has {_spelled(need)}")
        for m in members:
            written = re.fullmatch(r"(?:\[(\d+):0\])?", m.width)
            if written and int(written[1] or 0) + 1 != m.bits:
                raise ContractError(f"{name}.{m.name} is written {m.width or 'as one bit'} for {m.bits} bits")


def _check_joined(member: str, source: tuple[str, ...]) -> None:
    """The two halves of a pair are joined in one member, the high one first: the contract names them ``..._HI`` and
    ``..._LO``, and the halves of an event's field stand in two words of its record."""
    if len(source) != 2:
        if re.search(r"_(HI|LO)(\.|$)", source[0]):
            raise ContractError(f"{member} carries {source[0]} alone: the two halves of a pair are one member")
        return
    high, low = (re.sub(r"\.W\d+\.", ".", s) for s in source)
    partner, halves = re.subn(r"_HI(?=\.|$)", "_LO", high)
    if halves != 1 or low != partner:
        raise ContractError(f"{member} joins {source[0]} and {source[1]}: the high word comes first, "
                            "then the low word of the same pair")


def _check_events(contract: Contract, events: tuple[EventRow, ...]) -> None:
    """The events' type has each event of the datapath once, and each field of its record that the mailbox does not
    fill itself."""
    for name, row, _ in events:
        if len(row) not in (1, 2):
            raise ContractError(f"mbx_evt_sys_t.{name} has {len(row)} sources: an event's field has one or two")
        _check_joined(f"mbx_evt_sys_t.{name}", row)
    names = [name for name, *_ in events]
    sources = [source for _, row, _ in events for source in row]
    for what, listed in (("the name", names), ("the source", sources)):
        for entry in sorted({e for e in listed if listed.count(e) > 1}):
            raise ContractError(f"mbx_evt_sys_t has {entry} as {what} of two members")
    known = {e.name for e in contract.event_types}
    records = {f"{e.name}.W{w.index}.{f.name}" for e in contract.event_types if e.name not in OWN_EVENTS
               for w in e.words for f in w.fields if f.name not in OWN_EVENT_FIELDS}
    wanted = (known - OWN_EVENTS) | records
    lost, extra = sorted(wanted - set(sources)), sorted(set(sources) - wanted)
    if lost or extra or not OWN_EVENTS <= known:
        raise ContractError("; ".join(
            [f"the event source {s} is in no type: add it to mailbox_types.EVENTS" for s in lost]
            + [f"mbx_evt_sys_t carries {s}, which no event of the datapath has" for s in extra]
            + [f"the contract has no event {s}" for s in sorted(OWN_EVENTS - known)]))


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
            _check_joined(f"{struct.name}.{member.name}", member.source)


def _sources(contract: Contract, member: Member) -> tuple[str, ...]:
    """The contract fields one member carries, a group of flags as its flags."""
    if member.source[0] not in FLAGS:
        return member.source
    return tuple(f"{FLAGS[member.source[0]]}.{f.name}" for f in _flags(contract, member.source[0]))


def _homes(contract: Contract) -> dict[str, tuple[str, set[str]]]:
    """Each type, the block, commit or window its fields belong to, and those fields. A window holds every field of its
    request's registers, one of NOT_CARRIED too, so such a register in a request is refused."""
    windows = {f"mbx_{w.name.lower()}_q_t": w for w in contract.face_windows}
    published = {r.name for r in contract.pub_registers + contract.pub_source_registers + contract.pub_sink_registers}
    asked = {n for w in contract.face_windows for n in w.request}
    fields = [(s, s.partition(".")[0]) for s in _fields(contract) if s not in NOT_CARRIED]
    out = {"mbx_pub_t": ("the publication block", {s for s, reg in fields if reg in published}),
           "mbx_face_t": ("the settings of a commit", {s for s, reg in fields if reg not in published | asked})}
    return out | {name: (f"the {w.name} window's request", {s for s in _fields(contract)
                                                               if s.partition(".")[0] in w.request})
                  for name, w in windows.items()}


def _check_homes(contract: Contract, types: tuple[StructType, ...]) -> None:
    """Each type carries all fields of its own block, commit or window, and no other: KL_mbx refuses a write to the
    registers of the window's request list while a question is open, and to the settings while a commit is."""
    homes = _homes(contract)
    if sorted(t.name for t in types) != sorted(homes):
        raise ContractError(f"the types are {', '.join(t.name for t in types)}: the contract needs {', '.join(homes)}")
    carried = {t.name: {s for m in t.members for s in _sources(contract, m)} for t in types}
    for name, (what, held) in homes.items():
        for source in sorted(carried[name] - (held - set(NOT_CARRIED))):
            raise ContractError(f"{name} carries {source}, which "
                                + ("no type may carry" if source in NOT_CARRIED else f"is not in {what}"))
    for name, (what, held) in homes.items():
        for source in sorted(held - carried[name]):
            raise ContractError(f"{name} does not carry {source}, which is in {what}")


def _check_question_names(contract: Contract, types: tuple[StructType, ...]) -> None:
    """A question's member has the name of the contract field it carries, so two fields of one width cannot change
    places: ``desc_`` may stand before a descriptor's type and index, and two joined words have the name of their
    pair."""
    questions = {f"mbx_{w.name.lower()}_q_t": f"{w.name}_" for w in contract.face_windows}
    for struct in (t for t in types if t.name in questions):
        for member in struct.members:
            reg, _, fld = member.source[0].partition(".")
            named = fld if len(member.source) == 1 else reg.removeprefix(questions[struct.name]).removesuffix("_HI")
            if member.name not in (named.lower(), *([f"desc_{named.lower()}"] if named in ("TYPE", "INDEX") else [])):
                raise ContractError(f"{struct.name}.{member.name} carries {', '.join(member.source)}: a question's "
                                    f"member is named after its field, {named.lower()}")


def check(contract: Contract, types: tuple[StructType, ...] = TYPES, events: tuple[EventRow, ...] = EVENTS,
          sides: list[SideType] | None = None) -> None:
    """Every contract field is in exactly one type, or named in NOT_CARRIED, in the type of the block that holds it;
    each member is one the types can hold; and the types of the two sides are those of the window protocol."""
    _check_table(types)
    _check_events(contract, events)
    _check_sides(contract, events, side_types(contract, events) if sides is None else sides)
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
                carried += _sources(contract, member)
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
    _check_homes(contract, types)
    _check_question_names(contract, types)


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
    for name, valid, members in side_types(contract):
        out += [f"  //! {valid}", "  typedef struct packed {"]
        out += [f"    {f'logic {m.width}'.rstrip() if m.bits else m.width} {m.name};   //! {m.doc}" for m in members]
        out += [f"  }} {name};", ""]
    return out


def _stored(reg: Register, fld: Field, word: str, width: str) -> str:
    """One field out of the register's stored word, at the field's width."""
    return f"{width}'(mbx_field_f(32'({word}), MBX_{reg.name}_{fld.name}_LSB_C, MBX_{reg.name}_{fld.name}_WIDTH_C))"


#: How many entries of a field KL_mbx builds, by the constant that says how many the field has: its parameters.
BUILT = {"MBX_N_PUB_SOURCES_C": "SOURCES_P", "MBX_N_PUB_SINKS_C": "SINKS_P"}


def assignments(contract: Contract, type_name: str, target: str) -> list[str]:
    """KL_mbx's assignments of every field of ``target``, one value of the type, from the registers that store them:
    ``<block>_<register>_r[i]``, and ``[i][e]`` for the entry e of a source or a sink. Only the entries the image
    has are assigned (``BUILT``): the caller sets the others to 0 first."""
    struct = next(t for t in TYPES if t.name == type_name)
    fields, single, each = _fields(contract), [], {"MBX_N_PUB_SOURCES_C": [], "MBX_N_PUB_SINKS_C": []}
    pub = {r.name for r in contract.pub_registers + contract.pub_source_registers + contract.pub_sink_registers}

    def word(reg: Register, entry: str) -> str:
        """The register's stored word."""
        return f"{'pub' if reg.name in pub else 'face'}_{reg.name.lower()}_r[i]{entry}"

    for m in struct.members:
        if m.source[0] in FLAGS:
            reg = next(r for r in contract.face_registers if r.name == FLAGS[m.source[0]])
            single += [f"{target}.{m.name}.{f.name.lower()} = {_stored(reg, f, word(reg, ''), '1')};"
                       for f in _flags(contract, m.source[0])]
            continue
        reg, fld, entries = fields[m.source[0]]
        left, entry = (f"{target}.{m.name}[e]", "[e]") if entries else (f"{target}.{m.name}", "")
        if len(m.source) == 2:
            value = f"{{{', '.join(word(fields[s][0], entry) for s in m.source)}}}"
        else:
            value = _stored(reg, fld, word(reg, entry), f"MBX_{reg.name}_{fld.name}_WIDTH_C")
        (each[entries] if entries else single).append(f"{left} = {value};")
    loops = [[f"for (int e = 0; e < int'({BUILT[count]}); e++) begin", *(f"  {line}" for line in lines), "end"]
             for count, lines in each.items() if lines]
    return single + [line for loop in loops for line in loop]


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
    out |= {struct.name: [(m.name, _wanted(contract, m)) for m in struct.members] for struct in TYPES}
    return out | _side_forms(contract)


def widths(contract: Contract) -> dict[str, list[tuple[str, int]]]:
    """Every type's fields with their numbers of bits, highest bits first: a Verilog parent sees a struct port as one
    vector, and cuts it by this list."""
    out: dict[str, list[tuple[str, int]]] = {}
    for name, members in layout(contract).items():
        # a field of a type of its own has that type's bits: the types it needs stand before it
        out[name] = [(field, math.prod(shape[1]) if shape[0] == "logic" else sum(bits for _, bits in out[shape[0]]))
                     for field, shape in members]
    return out


def single_fields(contract: Contract) -> dict[str, list[tuple[str, int]]]:
    """``widths`` down to the last field: a field that is a type of its own gives its fields, FIELD.FIELD."""
    out: dict[str, list[tuple[str, int]]] = {}
    for name, members in layout(contract).items():
        out[name] = [single for field, (kind, ranges) in members
                     for single in ([(field, math.prod(ranges))] if kind == "logic" else
                                    [(f"{field}.{inner}", bits) for inner, bits in out[kind]])]
    return out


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
