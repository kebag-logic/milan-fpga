#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""gen_mailbox.py - the packet-mailbox contract's generator and its gate.

ONE SOURCE, FIVE OUTPUTS. ``sw/mailbox/mailbox.yaml`` is the contract between
the fabric and the control-plane firmware (#665 lane F0). This script writes:

  hdl/milan/mailbox/KL_mbx_pkg.sv      every constant and run-time table
  hdl/milan/mailbox/KL_mbx.sv          the fabric skeleton
  sw/firmware/ctrl/mbx/mbx_contract.h  the C header
  docs/reference/MAILBOX_CONTRACT.md   the reference page
  tb/common/mbx_dp_fields.hpp          the places of the struct ports' fields, for the C++ benches

and keeps one table of a hand-written page: the written columns of
docs/reference/FR_NFR.md 3.4.1's response margins, from each row's channel's
``refill_ms`` and the firmware's own bounds (mailbox_margins.py, #917, #1121).

TWO CHECKS, BECAUSE THEY CATCH DIFFERENT THINGS.

  --check       Regenerates every output in memory and compares it byte for
                byte with the tracked file, and recomputes the margin table's
                written cells. A hand edit, or a YAML change nobody
                regenerated, fails by name; so does a margin that is not
                positive.
  --crosscheck  Reads the three tracked constant carriers back (the package,
                the header and the page's constant table) the way a reader
                would, by name, and requires every name to carry the
                contract's value in all three, every run-time table to list
                the channels in id order, the skeleton to name every
                register the contract defines, and its register read
                multiplexer to be the AND-OR of the contract's one-hot
                selects (#870), and every struct type of the package to hold
                the contract's fields in their order and width, and the
                benches' header to place every field where the package
                does. This is the check that sees a FIELD MISMATCH
                between outputs, whatever produced it.

``--selftest`` proves both can fail: it leaves each output stale in a copy of
the tree (a hand edit, a missing file, a contract change nobody regenerated)
and requires --check to name the file (#922), it plants a field mismatch into a
copy of each output and requires the cross-check to name the planted constant,
and it plants contract defects into copies of the YAML (an overlapping field, a ring
that is not a power of two, two channels claiming one EtherType, a register
with no fabric source, a match tuple naming a VLAN tag's TPID or no
destination, an own-MAC block that spills or collides, message types named
with no subtype or wider than four bits, a message_type byte not the one after
the subtype, a bound-talker table that spills its interface stride or runs into
the channel registers, a publication block that runs into a ring, spills its
interface stride, puts its source entries over its registers or its sink
entries, or carries a field the skeleton does not wire) and requires each to
be refused. It turns the skeleton's register read multiplexer back into a
priority chain, and drops one of its selects, each of which the cross-check
must name, and lays a window over another past the contract's own block
checks (the face block over the publication block, the bound-talker table over
the channel registers, the channel registers over the global ones), each of
which the generator's proof that the read multiplexer's selects are one-hot
must refuse, naming both registers (#870). It drops a field from the table of
struct types (mailbox_types.py), names one twice, names one the contract does
not have, and adds a flag in a gap of its register, each of which the
generator must refuse. A clean run of the tracked outputs
is the positive control.

``--variant-interfaces N --out DIR`` writes the package, the skeleton and the
header of the same contract elaborated for N AVB interfaces into a build
directory, cross-checked; the mailbox suite builds its per-interface own-MAC
checks on a two-interface variant. It never writes the tree.

Usage:
    python3 sw/mailbox/gen_mailbox.py --write
    python3 sw/mailbox/gen_mailbox.py --check --crosscheck
    python3 sw/mailbox/gen_mailbox.py --selftest
    python3 sw/mailbox/gen_mailbox.py --variant-interfaces 2 --out obj_if2/gen

Exit 0 = clean; 1 = drift, a mismatch, or a self-test arm that did not bite;
2 = the contract itself is refused.
"""

from __future__ import annotations

import argparse
import dataclasses
import re
import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import mailbox_fields  # noqa: E402
import mailbox_margins  # noqa: E402
import mailbox_types  # noqa: E402
from mailbox_emit import all_constants, emit_c_header, emit_doc, emit_sv_package, _tables  # noqa: E402
from mailbox_model import CONTRACT, Contract, ContractError, load, with_interfaces  # noqa: E402
from mailbox_skeleton import emit_sv_top, read_mux_findings  # noqa: E402

REPO = HERE.parent.parent

#: Every output: repository path -> emitter.
OUTPUTS: dict[str, Callable[[Contract], str]] = {
    "hdl/milan/mailbox/KL_mbx_pkg.sv": emit_sv_package,
    "hdl/milan/mailbox/KL_mbx.sv": emit_sv_top,
    "sw/firmware/ctrl/mbx/mbx_contract.h": emit_c_header,
    "docs/reference/MAILBOX_CONTRACT.md": emit_doc,
    mailbox_fields.PATH: mailbox_fields.emit,
}

C_CONST = re.compile(r"^#define MBX_(\w+) (0x[0-9A-F]+|\d+)u$", re.M)
C_TABLE = re.compile(r"^#define MBX_(\w+_TBL) \{ (.*) \}$", re.M)
SV_CONST = re.compile(r"^\s*localparam int unsigned MBX_(\w+)_C = 32'([hd])([0-9A-F_]+);$", re.M)
SV_TABLE = re.compile(r"^\s*localparam int unsigned MBX_(\w+_TBL)_C \[[^\]]+\] = '\{(.*)\};$", re.M)
DOC_CONST = re.compile(r"^\| `MBX_(\w+)` \| `(0x[0-9a-f]+)` \|$", re.M)
SV_REG_REF = re.compile(r"\bMBX_(?:REG|IF_REG|IFF_REG|BND_REG|PUB_REG|PUB_SRC_REG|PUB_SINK_REG|FACE_REG"
                        r"|FACE_SRC_REG|FACE_SNK_REG|CH_REG)_(\w+)_C\b")


def parse_c(text: str) -> tuple[dict[str, int], dict[str, list[str]]]:
    """Constants and tables of the C header, by name."""
    consts = {m[1]: int(m[2], 0) for m in C_CONST.finditer(text)}
    tables = {m[1]: [n.strip().removeprefix("MBX_") for n in m[2].split(",")] for m in C_TABLE.finditer(text)}
    return consts, tables


def parse_sv(text: str) -> tuple[dict[str, int], dict[str, list[str]]]:
    """Constants and tables of the SystemVerilog package, by name."""
    consts = {m[1]: int(m[3].replace("_", ""), 16 if m[2] == "h" else 10) for m in SV_CONST.finditer(text)}
    tables = {m[1]: [n.strip().removeprefix("MBX_").removesuffix("_C") for n in m[2].split(",")]
              for m in SV_TABLE.finditer(text)}
    return consts, tables


def parse_doc(text: str) -> dict[str, int]:
    """The reference page's constant table, by name."""
    return {m[1]: int(m[2], 16) for m in DOC_CONST.finditer(text)}


def crosscheck(contract: Contract, texts: dict[str, str]) -> list[str]:
    """Every name, every value, every table and every register, across the outputs."""
    want = {c.name: c.value for c in all_constants(contract)}
    c_consts, c_tables = parse_c(texts["sw/firmware/ctrl/mbx/mbx_contract.h"])
    sv_consts, sv_tables = parse_sv(texts["hdl/milan/mailbox/KL_mbx_pkg.sv"])
    doc_consts = parse_doc(texts["docs/reference/MAILBOX_CONTRACT.md"])
    findings: list[str] = []
    for label, got in (("C header", c_consts), ("SV package", sv_consts), ("reference page", doc_consts)):
        for name, value in want.items():
            if name not in got:
                findings.append(f"{label}: MBX_{name} is missing")
            elif got[name] != value:
                findings.append(f"{label}: MBX_{name} = {got[name]:#x}, the contract says {value:#x}")
        findings += [f"{label}: MBX_{name} is not in the contract" for name in sorted(set(got) - set(want))]
    for table, members in _tables(contract):
        for label, got_tables in (("C header", c_tables), ("SV package", sv_tables)):
            if got_tables.get(table) != members:
                findings.append(f"{label}: table MBX_{table} lists {got_tables.get(table)}, want {members}")
    top = texts["hdl/milan/mailbox/KL_mbx.sv"]
    named = set(SV_REG_REF.findall(top))
    every = (contract.registers + contract.if_registers + contract.iff_registers + contract.bnd_registers
             + contract.pub_registers + contract.pub_source_registers + contract.pub_sink_registers
             + contract.face_registers + contract.face_source_registers + contract.face_sink_registers
             + contract.ch_registers)
    for reg in every:
        if reg.name not in named:
            findings.append(f"skeleton: register {reg.name} is never decoded")
    findings += [f"skeleton: decodes {n}, which the contract does not define"
                 for n in sorted(named - {r.name for r in every})]
    findings += read_mux_findings(contract, top)
    package = texts["hdl/milan/mailbox/KL_mbx_pkg.sv"]
    # the benches' header is read against the package's types, so these must be right first
    return findings + (mailbox_types.findings(contract, package, sv_consts)
                       or mailbox_fields.findings(texts[mailbox_fields.PATH], package, sv_consts))


def generate(contract: Contract) -> dict[str, str]:
    """Every output's text."""
    return {path: emit(contract) for path, emit in OUTPUTS.items()}


def tracked_texts(root: Path = REPO) -> dict[str, str]:
    """The tracked outputs as they are on disk."""
    return {path: (root / path).read_text(encoding="utf-8") for path in OUTPUTS}


def check_drift(contract: Contract, root: Path = REPO) -> list[str]:
    """Outputs that differ from what the contract generates."""
    findings = []
    for path, text in generate(contract).items():
        target = root / path
        if not target.is_file():
            findings.append(f"{path}: missing; run gen_mailbox.py --write")
        elif target.read_text(encoding="utf-8") != text:
            findings.append(f"{path}: differs from what {CONTRACT.name} generates; run gen_mailbox.py --write")
    return findings + mailbox_margins.findings(contract, (root / mailbox_margins.PAGE).read_text(encoding="utf-8"))


def write_all(contract: Contract, root: Path = REPO) -> list[str]:
    """Write every output and the margin table's written cells; returns why the table could not be written."""
    for path, text in generate(contract).items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        print(f"wrote {path}")
    page = root / mailbox_margins.PAGE
    text = page.read_text(encoding="utf-8")
    try:
        spliced = mailbox_margins.splice(contract, text)
    except mailbox_margins.MarginError as exc:
        return [str(exc)]
    if spliced != text:
        page.write_text(spliced, encoding="utf-8")
        print(f"wrote {mailbox_margins.PAGE} (its response-margin table)")
    return []


#: The outputs a variant build compiles: the package, the skeleton and the header.
VARIANT_OUTPUTS = ("hdl/milan/mailbox/KL_mbx_pkg.sv", "hdl/milan/mailbox/KL_mbx.sv",
                   "sw/firmware/ctrl/mbx/mbx_contract.h")


def write_variant(contract: Contract, interfaces: int, out: Path) -> list[str]:
    """The contract for `interfaces` AVB interfaces, its compiled outputs written
    flat into `out` (a build directory, never the tree); returns the cross-check's
    findings on them, which must be none."""
    variant = with_interfaces(contract, interfaces)
    texts = generate(variant)
    out.mkdir(parents=True, exist_ok=True)
    for path in VARIANT_OUTPUTS:
        (out / Path(path).name).write_text(texts[path], encoding="utf-8")
        print(f"wrote {out / Path(path).name} ({interfaces} interfaces)")
    return crosscheck(variant, texts)


def _plant(texts: dict[str, str], path: str, old: str, new: str) -> dict[str, str]:
    """A copy of the outputs with one substitution, refused if it does not apply."""
    if texts[path].count(old) != 1:
        raise AssertionError(f"self-test fixture {old!r} does not occur exactly once in {path}")
    planted = dict(texts)
    planted[path] = texts[path].replace(old, new)
    return planted


def _plant_all(texts: dict[str, str], path: str, old: str, new: str) -> dict[str, str]:
    """A copy of the outputs with every occurrence substituted, refused if there is none."""
    if old not in texts[path]:
        raise AssertionError(f"self-test fixture {old!r} does not occur in {path}")
    planted = dict(texts)
    planted[path] = texts[path].replace(old, new)
    return planted


def _plant_line(texts: dict[str, str], path: str, words: str) -> dict[str, str]:
    """A copy of the outputs without the one line that holds these words."""
    line = next((ln for ln in texts[path].split("\n") if words in ln), words)
    return _plant(texts, path, line + "\n", "")


def _exchange(texts: dict[str, str], path: str, one: str, other: str) -> dict[str, str]:
    """A copy of the outputs with two words exchanged, each of which must occur once."""
    planted = _plant(_plant(texts, path, one, "@"), path, other, one)
    return _plant(planted, path, "@", other)


#: One term of the skeleton's AND-OR read multiplexer: its select and its word.
READ_OR_TERM = re.compile(r"^    (?:reg_rdata_w = |            \| )\(\{32\{(rd_hit_w\[\d+\])\}\} & (32'\(.*\))\);?$")


def _priority_chain(texts: dict[str, str]) -> dict[str, str]:
    """A copy of the outputs whose register read multiplexer is a priority
    chain over the same selects again, the form #870's AND-OR replaced."""
    path = "hdl/milan/mailbox/KL_mbx.sv"
    head, rest = texts[path].split("  always_comb begin : reg_read\n", 1)
    body, tail = rest.split("\n  end : reg_read\n", 1)
    lines = body.split("\n")
    terms = [m for m in (READ_OR_TERM.match(ln) for ln in lines) if m]
    if not terms:
        raise AssertionError("self-test fixture: the skeleton's read multiplexer has no AND-OR term")
    chain = ([ln for ln in lines if ln.startswith("    rd_hit_w[")] + ["    reg_rdata_w = '0;"]
             + [f"    if ({m[1]}) reg_rdata_w = {m[2]};" for m in terms])
    planted = dict(texts)
    planted[path] = head + "  always_comb begin : reg_read\n" + "\n".join(chain) + "\n  end : reg_read\n" + tail
    return planted


#: Windows laid over one another past load()'s own block checks, each of which
#: the read multiplexer's one-hot proof must refuse (#870): (arm, the contract's
#: field, the field whose value it takes).
OVERLAP_ARMS = (
    ("face block laid over the publication block", "face_base", "pub_base"),
    ("bound-talker table laid over the channel registers", "bnd_base", "ch_base"),
    ("channel registers laid over the global registers", "ch_base", "if_base"),
)


def _type_arms(contract: Contract) -> list[tuple[str, tuple[mailbox_types.StructType, ...], Contract, str]]:
    """(arm, table of types, contract, the words of the refusal the arm must meet)."""
    pub, *rest = mailbox_types.TYPES

    def pub_with(*members: mailbox_types.Member) -> tuple[mailbox_types.StructType, ...]:
        """The table with these members in the publication's type."""
        return (dataclasses.replace(pub, members=members), *rest)

    def table(type_name: str, **changed: tuple[str, ...]) -> tuple[mailbox_types.StructType, ...]:
        """The table with members of one type changed: a member's name = (its new name, its sources), () drops it."""
        def edit(members: tuple[mailbox_types.Member, ...]) -> tuple[mailbox_types.Member, ...]:
            """The members with the changes made."""
            rows = [changed.get(m.name, (m.name, *m.source)) for m in members]
            return tuple(mailbox_types.Member(row[0], tuple(row[1:])) for row in rows if row)
        return tuple(dataclasses.replace(t, members=edit(t.members)) if t.name == type_name else t
                     for t in mailbox_types.TYPES)

    first, *others = pub.members
    unknown = dataclasses.replace(first, source=("DA_GATE.SHUT",))
    again = dataclasses.replace(first, name="again")
    new_flag = tuple(
        dataclasses.replace(reg, fields=(*reg.fields, dataclasses.replace(reg.fields[0], name="LATE", lsb=20)))
        if reg.name == "F_NVM" else reg for reg in contract.face_registers)
    short = dataclasses.replace(contract, face_registers=tuple(
        dataclasses.replace(reg, fields=tuple(dataclasses.replace(f, width=16) for f in reg.fields))
        if reg.name == "EDIT_VALUE_LO" else reg for reg in contract.face_registers))
    return [
        ("a field dropped", pub_with(*others), contract, "DA_GATE.OPEN is in no type"),
        ("a field named twice", pub_with(first, again, *others), contract, "DA_GATE.OPEN is in two places"),
        ("a field the contract does not have", pub_with(unknown, *others), contract,
         "mbx_pub_t.da_gate carries DA_GATE.SHUT"),
        ("a short word joined as a low one", mailbox_types.TYPES, short, "one is not 32 bits wide"),
        ("the low word joined first",
         table("mbx_edit_q_t", value=("value", "EDIT_VALUE_LO.VALUE", "EDIT_VALUE_HI.VALUE")), contract,
         "the high word comes first"),
        ("four words joined in one member",
         table("mbx_edit_q_t", value=(), record=("record", "EDIT_RECORD_HI.RECORD", "EDIT_RECORD_LO.RECORD",
                                                 "EDIT_VALUE_HI.VALUE", "EDIT_VALUE_LO.VALUE")),
         contract, "mbx_edit_q_t.record has 4 sources"),
        ("a group of flags with a second source",
         table("mbx_face_t", nvm_verdict=(), nvm=("nvm", "mbx_nvm_t", "F_NVM.VERDICT")), contract,
         "mbx_face_t.nvm has 2 sources"),
        ("two members of one name", table("mbx_ctr_q_t", desc_index=("desc_type", "CTR_REQ.INDEX")), contract,
         "mbx_ctr_q_t.desc_type is the name of two members"),
        ("a flag past a gap in its register", mailbox_types.TYPES,
         dataclasses.replace(contract, face_registers=new_flag), "F_NVM: its one-bit fields are not its lowest bits"),
    ]


def _question_arms(contract: Contract) -> list[tuple[str, tuple[mailbox_types.StructType, ...], Contract, str]]:
    """A question and its window's request list that disagree, and halves of two pairs in one member, in the form of
    `_type_arms`. Every field is in exactly one type in each of them."""
    def without(register: str) -> Contract:
        """The contract with the register declared, but gone from its window's request list."""
        return dataclasses.replace(contract, face_windows=tuple(
            dataclasses.replace(w, request=tuple(n for n in w.request if n != register))
            for w in contract.face_windows))

    def asking(register: str) -> Contract:
        """The contract with the register also in the GSI window's request list."""
        return dataclasses.replace(contract, face_windows=tuple(
            dataclasses.replace(w, request=(*w.request, register)) if w.name == "GSI" else w
            for w in contract.face_windows))

    def members(type_name: str, which: str, *rows: mailbox_types.Member) -> tuple[mailbox_types.StructType, ...]:
        """The table with one member of a type replaced by these."""
        return tuple(dataclasses.replace(t, members=tuple(
            new for m in t.members for new in (rows if m.name == which else (m,))))
                     if t.name == type_name else t for t in mailbox_types.TYPES)

    def table(**changed: tuple[str, ...]) -> tuple[mailbox_types.StructType, ...]:
        """The table with sources of the edit question or of the settings changed: a member's name = its sources."""
        return tuple(dataclasses.replace(t, members=tuple(
            dataclasses.replace(m, source=changed.get(m.name, m.source)) for m in t.members))
                     if t.name in ("mbx_edit_q_t", "mbx_face_t") else t for t in mailbox_types.TYPES)

    whole = mailbox_types.TYPES
    rec, val = "EDIT_RECORD_{}.RECORD", "EDIT_VALUE_{}.VALUE"
    split = members("mbx_edit_q_t", "record", mailbox_types.Member("record", (rec.format("HI"),)),
                    mailbox_types.Member("desc_record", (rec.format("LO"),)))
    apart = members("mbx_pub_t", "sid", mailbox_types.Member("sid_hi", ("SID_HI.SID",)),
                    mailbox_types.Member("sid_lo", ("SID_LO.SID",)))
    renamed = members("mbx_edit_q_t", "count", mailbox_types.Member("desc_count", ("EDIT_BEAT.COUNT",)))
    return [
        *((f"{name} gone from its window's request list", whole, without(name),
           f"mbx_edit_q_t carries {name}.{name.split('_')[1]}, which is not in the EDIT window's request")
          for name in ("EDIT_RECORD_HI", "EDIT_RECORD_LO", "EDIT_VALUE_HI", "EDIT_VALUE_LO")),
        ("the high words of two pairs exchanged",
         table(record=(val.format("HI"), rec.format("LO")), value=(rec.format("HI"), val.format("LO"))), contract,
         "mbx_edit_q_t.record joins EDIT_VALUE_HI.VALUE and EDIT_RECORD_LO.RECORD"),
        ("the high words of a source's and a sink's pair exchanged", tuple(
            dataclasses.replace(t, members=tuple(dataclasses.replace(m, source={
                "src_sid": ("SID_HI.SID", "SRC_SID_LO.SID"), "sid": ("SRC_SID_HI.SID", "SID_LO.SID")
            }.get(m.name, m.source)) for m in t.members)) if t.name == "mbx_pub_t" else t for t in whole), contract,
         "mbx_pub_t.src_sid joins SID_HI.SID and SRC_SID_LO.SID"),
        ("two whole pairs exchanged",
         table(record=(val.format("HI"), val.format("LO")), value=(rec.format("HI"), rec.format("LO"))), contract,
         "a question's member is named after its field, value"),
        ("the halves of one pair in two members", split, contract,
         "mbx_edit_q_t.record carries EDIT_RECORD_HI.RECORD alone"),
        ("the halves of a published pair in two members", apart, contract,
         "mbx_pub_t.sid_hi carries SID_HI.SID alone"),
        ("a name of a descriptor's field on another field", renamed, contract,
         "mbx_edit_q_t.desc_count carries EDIT_BEAT.COUNT"),
        ("two fields of one width exchanged", table(desc_type=("EDIT_REQ.INDEX",), desc_index=("EDIT_REQ.TYPE",)),
         contract, "a question's member is named after its field, index"),
        ("a question's field exchanged with a setting",
         table(desc_index=("F_ENTITY.CUR_CONFIG",), cur_config=("EDIT_REQ.INDEX",)), contract,
         "mbx_face_t carries EDIT_REQ.INDEX, which is not in the settings of a commit"),
        ("a setting's register in a window's request list", whole, asking("F_CLOCK"),
         "mbx_face_t carries F_CLOCK.SOURCE_INDEX, which is not in the settings of a commit"),
        ("the READY bit's register in a window's request list", whole, asking("F_CTRL"),
         "mbx_gsi_q_t does not carry F_CTRL.READY, which is in the GSI window's request"),
        ("the READY bit in a window's request list and in its question", tuple(
            dataclasses.replace(t, members=(*t.members, mailbox_types.Member("ready", ("F_CTRL.READY",))))
            if t.name == "mbx_gsi_q_t" else t for t in whole), asking("F_CTRL"),
         "mbx_gsi_q_t carries F_CTRL.READY, which no type may carry"),
        ("a window's question gone", tuple(t for t in whole if t.name != "mbx_edit_q_t"),
         dataclasses.replace(contract, face_registers=tuple(
             r for r in contract.face_registers if r.name not in contract.face_windows[2].request)),
         "the contract needs"),
    ]


#: A change of one type's members, for a planted defect.
Edit = Callable[[Sequence[mailbox_types.SideMember]], Sequence[mailbox_types.SideMember]]


def _side_arms(contract: Contract) -> list[tuple[str, list[mailbox_types.SideType], str]]:
    """(arm, the types of the two sides with an error, the words of the refusal)."""
    base = mailbox_types.side_types(contract)

    def types(type_name: str, edit: Edit) -> list[mailbox_types.SideType]:
        """The types with one type's members changed by ``edit``."""
        assert type_name in [name for name, *_ in base], type_name
        return [(name, valid, tuple(edit(members)) if name == type_name else members) for name, valid, members in base]

    def member(which: str, **changed: object) -> Edit:
        """An edit that changes one member."""
        return lambda members: [dataclasses.replace(m, **changed) if m.name == which else m for m in members]

    return [
        ("a request without its tag", types("mbx_ctr_sys_req_t", lambda ms: [m for m in ms if m.name != "tag"]),
         "mbx_ctr_sys_req_t has q of type mbx_ctr_q_t where the protocol has tag of 4 bits"),
        ("an answer without its data", types("mbx_gsi_sys_ans_t", lambda ms: ms[:2]),
         "mbx_gsi_sys_ans_t has nothing where the protocol has data of 64 bits"),
        ("an answer of half its bits", types("mbx_edit_sys_ans_t", member("data", width="[31:0]", bits=32)),
         "mbx_edit_sys_ans_t has data of 32 bits where the protocol has data of 64 bits"),
        ("an answer of one word, half as wide", types("mbx_ctr_sys_ans_t", member("data", width="[15:0]", bits=16)),
         "mbx_ctr_sys_ans_t has data of 16 bits where the protocol has data of 32 bits"),
        ("an answer written one bit short", types("mbx_edit_sys_ans_t", member("data", width="[62:0]")),
         "mbx_edit_sys_ans_t.data is written [62:0] for 64 bits"),
        ("a tag narrower than the status register's", types("mbx_amap_sys_ans_t", member("tag", bits=3)),
         "mbx_amap_sys_ans_t has tag of 3 bits where the protocol has tag of 4 bits"),
        ("another window's question", types("mbx_amap_sys_req_t", member("q", width="mbx_ctr_q_t")),
         "mbx_amap_sys_req_t has q of type mbx_ctr_q_t where the protocol has q of type mbx_amap_q_t"),
        ("the tag before the request", types("mbx_edit_sys_req_t", lambda ms: [ms[1], ms[0], ms[2]]),
         "mbx_edit_sys_req_t has tag of 4 bits where the protocol has req of 1 bits"),
        ("a member the protocol does not have", types("mbx_edit_sys_req_t", lambda ms: [*ms, ms[0]]),
         "mbx_edit_sys_req_t has req of 1 bits where the protocol has nothing"),
        ("an event's field of another width", types("mbx_evt_sys_t", member("gm_id", bits=32)),
         "mbx_evt_sys_t has gm_id of 32 bits where the protocol has gm_id of 64 bits"),
        ("the datapath's answer without its waiting bit", types("mbx_edit_dp_ans_t", lambda ms: ms[1:]),
         "mbx_edit_dp_ans_t has data of 64 bits where the protocol has waiting of 1 bits"),
        ("the datapath's request with another name", types("mbx_ctr_dp_req_t", member("req", name="ans_p")),
         "mbx_ctr_dp_req_t has ans_p of 1 bits where the protocol has req of 1 bits"),
        ("the datapath's event of another width", types("mbx_evt_dp_t", member("gptp_domain", bits=16)),
         "mbx_evt_dp_t has gptp_domain of 16 bits where the protocol has gptp_domain of 8 bits"),
        ("a window without its answer", [row for row in base if row[0] != "mbx_gsi_sys_ans_t"], "the protocol has"),
    ]


def _event_arms(contract: Contract) -> list[tuple[str, tuple[mailbox_types.EventRow, ...], Contract, str]]:
    """(arm, table of events, contract, the words of the refusal the arm must meet)."""
    def table(**changed: tuple[str, ...]) -> tuple[mailbox_types.EventRow, ...]:
        """The table with rows changed: a field's name = (its new name, its sources), () drops it."""
        rows = [(changed.get(name, (name, *sources)), doc) for name, sources, doc in mailbox_types.EVENTS]
        return tuple((row[0], tuple(row[1:]), doc) for row, doc in rows if row)

    link = next(e for e in contract.event_types if e.name == "LINK")
    late = dataclasses.replace(contract, event_types=(*contract.event_types, dataclasses.replace(link, name="LATE")))
    no_tick = dataclasses.replace(contract, event_types=tuple(e for e in contract.event_types if e.name != "TICK"))
    return [
        ("an event dropped", table(link_up=()), contract, "the event source LINK is in no type"),
        ("a field of an event's record dropped", table(gptp_domain=()), contract,
         "the event source GM.W3.DOMAIN is in no type"),
        ("half of a joined field dropped", table(gm_id=("gm_id", "GM.W2.ID_HI")), contract,
         "mbx_evt_sys_t.gm_id carries GM.W2.ID_HI alone"),
        ("the low word of a joined field first", table(gm_id=("gm_id", "GM.W1.ID_LO", "GM.W2.ID_HI")), contract,
         "the high word comes first"),
        ("an event and its joined field in one row",
         table(gm_change_p=(), gm_id=("gm_id", "GM", "GM.W2.ID_HI", "GM.W1.ID_LO")), contract,
         "mbx_evt_sys_t.gm_id has 3 sources"),
        ("an event the contract does not have", table(link_up=("link_up", "LINK_UP")), contract,
         "mbx_evt_sys_t carries LINK_UP"),
        ("an event the mailbox makes itself", table(link_up=("link_up", "TICK")), contract,
         "mbx_evt_sys_t carries TICK"),
        ("two fields of one name", table(gm_change_p=("link_up", "GM")), contract, "has link_up as the name of two"),
        ("two fields of one source", table(gm_change_p=("gm_change_p", "LINK")), contract,
         "has LINK as the source of two"),
        ("a new event in the contract", mailbox_types.EVENTS, late, "the event source LATE is in no type"),
        ("an own event gone from the contract", mailbox_types.EVENTS, no_tick, "the contract has no event TICK"),
    ]


def _type_selftest(contract: Contract) -> int:
    """The tables of types and events refuse each planted defect by its words. Returns the arms that did not bite."""
    failures = 0
    tables, rows = mailbox_types.TYPES, mailbox_types.EVENTS
    arms = ([(arm, (variant, types), words) for arm, types, variant, words
             in _type_arms(contract) + _question_arms(contract)]
            + [(arm, (variant, tables, events), words) for arm, events, variant, words in _event_arms(contract)]
            + [(arm, (contract, tables, rows, sides), words) for arm, sides, words in _side_arms(contract)])
    for arm, case, words in arms:
        try:
            mailbox_types.check(*case)
            said = "accepted"
        except ContractError as exc:
            said = str(exc)
        bit = words in said
        print(f"[{'ok' if bit else 'FAIL'}] type arm {arm}: {said}")
        failures += not bit
    return failures


def _bench_header_arms(base: dict[str, str]) -> list[tuple[str, dict[str, str], str]]:
    """The benches' header with a place, a width, a field or a type wrong.

    The places are read from the header, so a new field that moves them needs no edit here."""
    hdr = mailbox_fields.PATH

    def row(field: str, lsb: int = 0, half: bool = False, times: int = 1) -> dict[str, str]:
        """The outputs with one field's line changed: moved up, its entries half as wide, or written more than once."""
        old = re.search(rf"^    static constexpr (Field<\w+>) {field}\{{(\d+), (\d+), (\d+)\}};\n", base[hdr], re.M)
        kind, first, width, entries = old[1], *map(int, old.groups()[1:])
        new = f"    static constexpr {kind} {field}{{{first + lsb}, {width // (1 + half)}, {entries}}};\n"
        return _plant(base, hdr, old[0], new * times)

    return [
        ("bench header field one bit off", row("q_word", lsb=1),
         "bench header: mbx_ctr_dp_req_t differs from the package in q_word"),
        ("bench header with entries of half the width", row("fmt_in", half=True),
         "bench header: mbx_face_t differs from the package in fmt_in"),
        ("bench header field dropped", _plant_line(base, hdr, " gm_id{"),
         "bench header: mbx_evt_dp_t differs from the package in gm_id"),
        ("bench header field given twice", row("q_word", times=2),
         "bench header: mbx_ctr_dp_req_t differs from the package in a field given twice"),
        ("bench header type missing", _plant(base, hdr, "struct mbx_pub_t {", "struct mbx_pub {"),
         "bench header: the type mbx_pub_t is missing"),
        ("bench header field of another type", _plant(base, hdr, "Field<mbx_evt_dp_t> gm_id{", "Field<mbx_pub_t> gm_id{"),
         "bench header: mbx_evt_dp_t differs from the package in gm_id"),
        ("bench header type at another type's port", _plant(base, hdr, "dut.o_ctl_amap_ans;", "dut.o_ctl_edit_ans;"),
         "bench header: mbx_amap_dp_ans_t is not the 65 bits of o_ctl_amap_ans"),
        ("bench header type a bit short", _plant(base, hdr, "kBits = 111;", "kBits = 110;"),
         "bench header: mbx_gsi_dp_req_t is not the 111 bits of i_ctl_gsi_req"),
    ]


def _header_writer_selftest(contract: Contract) -> int:
    """The check of the benches' header finds an error in the writer's own count. Returns the arms that did not bite.

    The wrong count stays in place while the check runs, so a check that asked the writer would accept it."""
    right = mailbox_fields.places
    mailbox_fields.places = lambda types, name: [(field, lsb + (field == "nvm_dirty"), bits, entries)
                                                 for field, lsb, bits, entries in right(types, name)]
    try:
        said = crosscheck(contract, generate(contract))
    finally:
        mailbox_fields.places = right
    bit = said == ["bench header: mbx_face_t differs from the package in nvm_dirty"]
    print(f"[{'ok' if bit else 'FAIL'}] header writer counts one flag a bit too high: {said or 'accepted'}")
    return int(not bit)


def _port_selftest() -> int:
    """Two datapath ports of one type are refused. Returns the arms that did not bite."""
    twice = "  input  wire mbx_pub_t i_ctl_pub,\n  input  wire mbx_pub_t i_ctl_face,\n"
    try:
        said = f"accepted as {mailbox_fields.struct_ports(twice)}"
    except ContractError as exc:
        said = str(exc)
    bit = said == "i_ctl_pub and i_ctl_face of the datapath are both mbx_pub_t"
    print(f"[{'ok' if bit else 'FAIL'}] two datapath ports of one type: {said}")
    return int(not bit)


def _type_output_arms(contract: Contract) -> list[tuple[str, dict[str, str], str]]:
    """The package's struct types with a type, a field, a width or the order wrong, in the form of `_output_arms`."""
    base = generate(contract)
    pkg = "hdl/milan/mailbox/KL_mbx_pkg.sv"
    one, two = "\n".join(mailbox_types.emit(contract)).split("\n\n")[:2]
    return [
        ("SV package type missing", _plant(base, pkg, "  } mbx_gsi_q_t;", "  } mbx_gsi_t;"),
         "the type mbx_gsi_q_t is missing"),
        ("SV package type without a field", _plant_line(base, pkg, " pt_offset_v;"),
         "mbx_face_t differs from the contract in pt_offset_v"),
        ("SV package type with a field's width changed", _plant(base, pkg, "[MBX_SR_DOMAIN_VID_WIDTH_C-1:0] dom_vid;",
                                                                 "[MBX_SR_DOMAIN_PRIORITY_WIDTH_C-1:0] dom_vid;"),
         "mbx_pub_t differs from the contract in dom_vid"),
        ("SV package type with a range one bit too wide",
         _plant(base, pkg, "[MBX_N_PUB_SINKS_C-1:0] bound;", "[MBX_N_PUB_SINKS_C:0] bound;"),
         "mbx_pub_t differs from the contract in bound"),
        ("SV package type with a range of another form", _plant(base, pkg, "[MBX_N_PUB_SINKS_C-1:0] bound;",
                                                                 "[MBX_N_PUB_SINKS_C-1:0][0:1] bound;"),
         "mbx_pub_t differs from the contract in bound"),
        ("SV package type with the sinks counted inside each stream ID",
         _plant(base, pkg, "[MBX_N_PUB_SINKS_C-1:0][63:0] sid;", "[63:0][MBX_N_PUB_SINKS_C-1:0] sid;"),
         "mbx_pub_t differs from the contract in sid"),
        ("SV package type with a group of flags as plain bits",
         _plant(base, pkg, "    mbx_restore_t restore;", "    logic [5:0] restore;"),
         "mbx_face_t differs from the contract in restore"),
        ("SV package type the contract does not have",
         _plant(base, pkg, "  } mbx_gsi_q_t;", "  } mbx_gsi_q_t;\n\n  typedef struct packed {\n    logic late;\n"
                "  } mbx_late_t;"), "the type mbx_late_t is not in the contract"),
        ("SV package type written twice, the first one wrong",
         _plant(base, pkg, "  //! the one-bit fields of F_NVM,", "  typedef struct packed {\n    logic [1:0] backed;\n"
                "  } mbx_nvm_t;\n\n  //! the one-bit fields of F_NVM,"), "the type mbx_nvm_t is written twice"),
        ("SV package with two types exchanged", _plant(base, pkg, f"{one}\n\n{two}", f"{two}\n\n{one}"),
         "the types stand in another order"),
        ("SV package type with a line of another form", _plant(base, pkg, "  } mbx_pub_t;",
                                                                "    logic late, later;\n  } mbx_pub_t;"),
         "mbx_pub_t differs from the contract in logic late, later;"),
        ("SV package type of another form", _plant(base, pkg, "  } mbx_pub_t;",
                                                    "  } mbx_pub_t;\n\n  typedef mbx_pub_t mbx_pub_copy_t;"),
         "a type of a form the check does not read"),
        ("SV package type with two fields exchanged", _exchange(base, pkg, " bound;", " started;"),
         "mbx_pub_t has its fields in another order"),
        *_bench_header_arms(base),
    ]


def _output_arms(contract: Contract) -> list[tuple[str, dict[str, str], str]]:
    """(arm, planted outputs, the finding the arm must produce)."""
    base = generate(contract)
    pkg = "hdl/milan/mailbox/KL_mbx_pkg.sv"
    hdr = "sw/firmware/ctrl/mbx/mbx_contract.h"
    doc = "docs/reference/MAILBOX_CONTRACT.md"
    top = "hdl/milan/mailbox/KL_mbx.sv"
    return [
        ("C header field width", _plant(base, hdr, "#define MBX_RXREC_W0_LEN_WIDTH 16u",
                                        "#define MBX_RXREC_W0_LEN_WIDTH 15u"), "MBX_RXREC_W0_LEN_WIDTH"),
        ("C header field moved", _plant(base, hdr, "#define MBX_TMR_CMD_TAG_LSB 8u",
                                        "#define MBX_TMR_CMD_TAG_LSB 0u"), "MBX_TMR_CMD_TAG_LSB"),
        ("SV package ring base", _plant(base, pkg, "MBX_CH_ADP_RX_BASE_C = 32'h00001000",
                                        "MBX_CH_ADP_RX_BASE_C = 32'h00001400"), "MBX_CH_ADP_RX_BASE"),
        ("SV package field lsb", _plant(base, pkg, "MBX_EV_TIMER_W1_SLOT_LSB_C = 32'd16",
                                        "MBX_EV_TIMER_W1_SLOT_LSB_C = 32'd24"), "MBX_EV_TIMER_W1_SLOT_LSB"),
        ("reference page value", _plant(base, doc, "| `MBX_REG_TMR_CMD` | `0x3c` |",
                                        "| `MBX_REG_TMR_CMD` | `0x38` |"), "MBX_REG_TMR_CMD"),
        ("C header constant dropped", _plant(base, hdr, "#define MBX_EV_TYPE_GM 3u\n", ""), "MBX_EV_TYPE_GM"),
        ("C header table order", _plant(base, hdr, "{ MBX_CH_ADP_RX_WORDS, MBX_CH_ACMP_RX_WORDS,",
                                        "{ MBX_CH_ACMP_RX_WORDS, MBX_CH_ADP_RX_WORDS,"), "CH_RX_WORDS_TBL"),
        ("skeleton register dropped", _plant_all(base, top, "MBX_REG_OWN_EID_HI_C", "MBX_REG_OWN_EID_LO_C"),
         "OWN_EID_HI"),
        # lane FC: the tuple, the AECP response term, the counter and the own MAC
        ("C header tuple destination", _plant(base, hdr, "#define MBX_CH_AECP_M0_DST 2u",
                                              "#define MBX_CH_AECP_M0_DST 1u"), "MBX_CH_AECP_M0_DST"),
        ("SV package tuple address", _plant(base, pkg, "MBX_CH_SRP_M1_DST_LO_C = 32'hC2000021",
                                            "MBX_CH_SRP_M1_DST_LO_C = 32'hC200000E"), "MBX_CH_SRP_M1_DST_LO"),
        ("C header response term", _plant(base, hdr, "#define MBX_CH_AECP_T1_MSG_MASK 0xAAAAu",
                                          "#define MBX_CH_AECP_T1_MSG_MASK 0x5555u"), "MBX_CH_AECP_T1_MSG_MASK"),
        ("reference page counter", _plant(base, doc, "| `MBX_REG_FILTER_MISMATCH` | `0x74` |",
                                          "| `MBX_REG_FILTER_MISMATCH` | `0x70` |"), "MBX_REG_FILTER_MISMATCH"),
        ("C header tuple table order", _plant(base, hdr, "{ MBX_CH_ADP_M0_ETHERTYPE, MBX_CH_ADP_M1_ETHERTYPE,",
                                              "{ MBX_CH_ADP_M1_ETHERTYPE, MBX_CH_ADP_M0_ETHERTYPE,"),
         "TUPLE_ETHERTYPE_TBL"),
        ("skeleton own MAC dropped", _plant_all(base, top, "MBX_IFF_REG_OWN_MAC_HI_C", "MBX_IFF_REG_OWN_MAC_LO_C"),
         "OWN_MAC_HI"),
        # lane FC round 2: the MAAP DEFEND to own unicast (IEEE 1722-2016 B.2.1)
        ("C header DEFEND tuple's message types", _plant(base, hdr, "#define MBX_CH_MAAP_M1_MSG_MASK 0x4u",
                                                         "#define MBX_CH_MAAP_M1_MSG_MASK 0xFFFFu"),
         "MBX_CH_MAAP_M1_MSG_MASK"),
        ("SV package DEFEND tuple dropped", _plant(base, pkg, "MBX_CH_MAAP_M1_DST_C = 32'd2;",
                                                   "MBX_CH_MAAP_M1_DST_C = 32'd0;"), "MBX_CH_MAAP_M1_DST"),
        # lane F3 round 2: the adp channel's bound-talker term (#665, comment 6029368753)
        ("C header bound term's message types", _plant(base, hdr, "#define MBX_CH_ADP_T2_MSG_MASK 0x3u",
                                                       "#define MBX_CH_ADP_T2_MSG_MASK 0x7u"),
         "MBX_CH_ADP_T2_MSG_MASK"),
        ("SV package bound term's test", _plant(base, pkg, "MBX_CH_ADP_T2_TEST_C = 32'd5;",
                                                "MBX_CH_ADP_T2_TEST_C = 32'd2;"), "MBX_CH_ADP_T2_TEST"),
        ("reference page entry stride", _plant(base, doc, "| `MBX_BND_ENTRY_STRIDE` | `0x10` |",
                                               "| `MBX_BND_ENTRY_STRIDE` | `0x8` |"), "MBX_BND_ENTRY_STRIDE"),
        ("C header table size", _plant(base, hdr, "#define MBX_N_BOUND 16u", "#define MBX_N_BOUND 8u"), "MBX_N_BOUND"),
        ("C header publication field moved", _plant(base, hdr, "#define MBX_SR_DOMAIN_PRIORITY_LSB 16u",
                                                     "#define MBX_SR_DOMAIN_PRIORITY_LSB 17u"),
         "MBX_SR_DOMAIN_PRIORITY_LSB"),
        ("SV package publication base", _plant(base, pkg, "MBX_PUB_BASE_C = 32'h00000800",
                                               "MBX_PUB_BASE_C = 32'h00000400"), "MBX_PUB_BASE"),
        ("reference page sink stride", _plant(base, doc, "| `MBX_PUB_SINK_STRIDE` | `0x10` |",
                                              "| `MBX_PUB_SINK_STRIDE` | `0x8` |"), "MBX_PUB_SINK_STRIDE"),
        ("skeleton publication register dropped", _plant_all(base, top, "MBX_PUB_SINK_REG_SID_HI_C",
                                                             "MBX_PUB_SINK_REG_SID_LO_C"), "SID_HI"),
        # lane F-INT round 3: the started levels and the Talker declarations
        ("C header started bit moved", _plant(base, hdr, "#define MBX_BINDING_STARTED_LSB 2u",
                                              "#define MBX_BINDING_STARTED_LSB 3u"), "MBX_BINDING_STARTED_LSB"),
        ("skeleton declarations register dropped", _plant_all(base, top, "MBX_PUB_REG_TALKER_DECL_C",
                                                              "MBX_PUB_REG_LICENCE_C"), "TALKER_DECL"),
        ("skeleton bound enable dropped", _plant_all(base, top, "MBX_BND_REG_BOUND_EN_C", "MBX_BND_REG_BOUND_EID_LO_C"),
         "BOUND_EN"),
        # contract 2.3 (#665): the face block, its windows and the counter-change families
        ("C header face setting field moved", _plant(base, hdr, "#define MBX_F_ENTITY_IDENTIFY_LSB 16u",
                                                     "#define MBX_F_ENTITY_IDENTIFY_LSB 15u"),
         "MBX_F_ENTITY_IDENTIFY_LSB"),
        ("SV package face stride", _plant(base, pkg, "MBX_FACE_STRIDE_C = 32'h00000400",
                                          "MBX_FACE_STRIDE_C = 32'h00000200"), "MBX_FACE_STRIDE"),
        ("reference page window bound", _plant(base, doc, "| `MBX_WIN_CTR_WAIT_CYCLES` | `0x40` |",
                                               "| `MBX_WIN_CTR_WAIT_CYCLES` | `0x20` |"), "MBX_WIN_CTR_WAIT_CYCLES"),
        ("C header holdoff", _plant(base, hdr, "#define MBX_CTRCHG_HOLDOFF_MS 1000u",
                                    "#define MBX_CTRCHG_HOLDOFF_MS 100u"), "MBX_CTRCHG_HOLDOFF_MS"),
        ("skeleton face request register dropped", _plant_all(base, top, "MBX_FACE_REG_EDIT_VALUE_HI_C",
                                                              "MBX_FACE_REG_EDIT_VALUE_LO_C"), "EDIT_VALUE_HI"),
        # #799: the sources' current stream_id
        ("C header source stride", _plant(base, hdr, "#define MBX_PUB_SRC_STRIDE 0x8u",
                                          "#define MBX_PUB_SRC_STRIDE 0x10u"), "MBX_PUB_SRC_STRIDE"),
        ("SV package source base", _plant(base, pkg, "MBX_PUB_SRC_BASE_C = 32'h00000080",
                                          "MBX_PUB_SRC_BASE_C = 32'h00000040"), "MBX_PUB_SRC_BASE"),
        ("skeleton source register dropped", _plant_all(base, top, "MBX_PUB_SRC_REG_SRC_SID_HI_C",
                                                        "MBX_PUB_SRC_REG_SRC_SID_LO_C"), "SRC_SID_HI"),
        # #870: the register read multiplexer is the AND-OR of its one-hot selects
        ("skeleton read multiplexer a priority chain again", _priority_chain(base),
         "is not the AND-OR of the contract's"),
        ("skeleton read multiplexer missing a select", _plant(base, top,
                                                              "    rd_hit_w[1] = rd_off_w == AW2_C'(MBX_REG_CAPS_C);"
                                                              "   // CAPS\n", ""),
         "is not the AND-OR of the contract's"),
    ]


def _contract_arms() -> list[tuple[str, str, str]]:
    """(arm, YAML substitution old, new): each must make load() or the skeleton refuse."""
    return [
        ("overlapping field", "- {name: MAJOR, lsb: 8, width: 8", "- {name: MAJOR, lsb: 4, width: 8"),
        ("ring not a power of two", "rx: {base: 0x1000, words: 256}", "rx: {base: 0x1000, words: 192}"),
        ("rings overlap", "tx: {base: 0x1400, words: 128}", "tx: {base: 0x1000, words: 128}"),
        ("two channels, one EtherType", "- {dst: 0x91E0F0010000, ethertype: 0x22F0, subtype: 0xFC,",
         "- {dst: 0x91E0F0010000, ethertype: 0x22F0, subtype: 0xFA,"),
        ("register outside its block", "  - name: BUS_ERR\n    offset: 0x070", "  - name: BUS_ERR\n    offset: 0x400"),
        ("register with no fabric source", "  - name: BUS_ERR\n    offset: 0x070",
         "  - name: BUS_ERRX\n    offset: 0x070"),
        ("term past the frame", "{test: eq_own, offset: 34, field: talker_entity_id",
         "{test: eq_own, offset: 124, field: talker_entity_id"),
        # lane FC: a tagged frame reaches no channel, a tuple names its destination, the own-MAC block fits
        ("a tuple names the C-VLAN TPID", "{dst: 0x0180C2000021, ethertype: 0x88F5,",
         "{dst: 0x0180C2000021, ethertype: 0x8100,"),
        ("a tuple names the S-VLAN TPID", "{dst: 0x0180C200000E, ethertype: 0x22EA,",
         "{dst: 0x0180C200000E, ethertype: 0x88A8,"),
        ("a tuple with no destination", "- {dst: own, ethertype: 0x22F0, subtype: 0xFB,",
         "- {ethertype: 0x22F0, subtype: 0xFB,"),
        ("own MAC spills its stride", "  stride: 0x08\n", "  stride: 0x04\n"),
        ("own MAC over the channel registers", "interface_filter_registers:\n  base: 0x080",
         "interface_filter_registers:\n  base: 0x100"),
        # lane FC round 2: a tuple's message types sit in the byte after its subtype
        ("message types with no subtype", "{dst: 0x0180C2000021, ethertype: 0x88F5,",
         "{dst: 0x0180C2000021, ethertype: 0x88F5, msg_types: [2],"),
        ("a message type wider than four bits", "subtype: 0xFE, msg_types: [2],", "subtype: 0xFE, msg_types: [16],"),
        ("message_type not the byte after the subtype", "msg_type_byte: 15", "msg_type_byte: 16"),
        # lane F3 round 2: the bound-talker table fits its block and the register space
        ("bound-talker entries spill their interface stride", "bound_talkers: 16 ", "bound_talkers: 17 "),
        ("bound-talker entry registers spill their entry", "  entry_stride: 0x10 ", "  entry_stride: 0x08 "),
        ("bound-talker table over the channel registers", "interface_bound_registers:\n  base: 0x200",
         "interface_bound_registers:\n  base: 0x100"),
        ("bound-talker table past the register space", "interface_bound_registers:\n  base: 0x200",
         "interface_bound_registers:\n  base: 0x380"),
        ("an unknown filter test", "{test: eq_bound, offset: 18,", "{test: eq_bonded, offset: 18,"),
        # lane F3 round 3: the fabric decodes an entry by bit fields and compares one identity per frame
        ("bound-talker stride not a power of two", "  stride: 0x100          # bytes per interface",
         "  stride: 0x180          # bytes per interface"),
        ("eq_bound terms on two fields", "{test: eq_own, offset: 42, field: listener_entity_id",
         "{test: eq_bound, offset: 42, field: listener_entity_id"),
        # lane F-INT: the publication block
        ("publication block over the event ring", "interface_publication_registers:\n  base: 0x0800",
         "interface_publication_registers:\n  base: 0x0400"),
        ("publication block over the adp receive ring", "interface_publication_registers:\n  base: 0x0800",
         "interface_publication_registers:\n  base: 0x0F00"),
        ("publication block in the register space", "interface_publication_registers:\n  base: 0x0800",
         "interface_publication_registers:\n  base: 0x0300"),
        ("publication sink entries spill their interface stride", "  sinks: 16 ", "  sinks: 17 "),
        ("publication register over the sink entries", "    - name: SR_DOMAIN\n      offset: 0x0C",
         "    - name: SR_DOMAIN\n      offset: 0x100"),
        ("publication stride not a power of two", "  stride: 0x200          # bytes per interface: the",
         "  stride: 0x300          # bytes per interface: the"),
        ("publication field the skeleton does not wire", "{name: ADOPTED, lsb: 24, width: 1,",
         "{name: ADOPT, lsb: 24, width: 1,"),
        ("publication gate narrower than its sources", "{name: OPEN, lsb: 0, width: 16,",
         "{name: OPEN, lsb: 0, width: 8,"),
        # lane F-INT round 3: the started levels and the Talker declarations
        ("publication declarations narrower than their sources", "{name: DECLARED, lsb: 0, width: 16,",
         "{name: DECLARED, lsb: 0, width: 8,"),
        ("publication sink field the skeleton does not wire", "{name: STARTED, lsb: 2, width: 1,",
         "{name: RUNNING, lsb: 2, width: 1,"),
        # contract 2.3 (#665): the face block fits, its windows are whole and its handshakes bounded
        ("face block over the publication block", "interface_face_registers:\n  base: 0x6000",
         "interface_face_registers:\n  base: 0x0800"),
        ("face block past the window", "interface_face_registers:\n  base: 0x6000",
         "interface_face_registers:\n  base: 0x7E00"),
        ("face sink registers spill their entry", "  sink_base: 0x200\n  sink_stride: 0x10\n",
         "  sink_base: 0x200\n  sink_stride: 0x08\n"),
        ("face commit with no acknowledgement bound", "  ack_cycles: 64 ", "  ack_cycles: 0 "),
        ("face window with no wait bound", "{name: CTR, wait_cycles: 64,", "{name: CTR, wait_cycles: 0,"),
        ("face register in two windows", "request: [AMAP_REQ, AMAP_PAGE]}", "request: [AMAP_REQ, CTR_WORD]}"),
        ("face window request a read-only register", "request: [CTR_REQ, CTR_WORD]}",
         "request: [CTR_REQ, CTR_STATUS]}"),
        ("face commit readable", "    - name: F_COMMIT\n      offset: 0x018\n      access: wo",
         "    - name: F_COMMIT\n      offset: 0x018\n      access: rw"),
        ("face ready level of two bits", "{name: READY, lsb: 0, width: 1,", "{name: READY, lsb: 0, width: 2,"),
        ("face source register not a setting", "    - name: F_PT_OFFSET\n      offset: 0x0\n      access: rw",
         "    - name: F_PT_OFFSET\n      offset: 0x0\n      access: ro"),
        ("counter changes with no holdoff", "  holdoff_ms: 1000", "  holdoff_ms: 0"),
        ("counter-change family past its bitmap", "{name: STREAM_INPUT, type: 0x0005, count: 16}",
         "{name: STREAM_INPUT, type: 0x0005, count: 33}"),
        # #799: the source entries sit between the interface registers and the sink entries
        ("publication register over the source entries", "    - name: SR_DOMAIN\n      offset: 0x0C",
         "    - name: SR_DOMAIN\n      offset: 0x80"),
        ("publication source entries run into the sink entries", "  source_stride: 0x08 ", "  source_stride: 0x10 "),
        ("publication source register spills its entry", "    - name: SRC_SID_HI\n      offset: 0x4",
         "    - name: SRC_SID_HI\n      offset: 0x8"),
        ("publication source stride not a power of two",
         "  source_base: 0x080     # the first source entry, inside an interface's block\n  source_stride: 0x08 ",
         "  source_base: 0x040     # the first source entry, inside an interface's block\n  source_stride: 0x0C "),
        ("publication source field the skeleton does not wire", "    - name: SRC_SID_HI\n      offset: 0x4",
         "    - name: SRC_ID_HI\n      offset: 0x4"),
        ("publication source stream_id not a whole word",
         "{name: SID, lsb: 0, width: 32, doc: \"stream_id[63:32]\"}\n  sink",
         "{name: SID, lsb: 0, width: 16, doc: \"stream_id[63:32]\"}\n  sink"),
    ]


def _with_refill(contract: Contract, name: str, refill_ms: int) -> Contract:
    """The contract with one channel's refill period changed."""
    return dataclasses.replace(contract, channels=type(contract.channels)(
        dataclasses.replace(ch, refill_ms=refill_ms) if ch.name == name else ch for ch in contract.channels))


def _margin_rows(page: str, channel: str) -> list[list[str]]:
    """The margin table's rows for one channel, as cells."""
    lines = mailbox_margins.split_page(page)[1][2:]
    return [mailbox_margins.row_cells(ln) for ln in lines if f"| `{channel}` |" in ln]


def _margin_plant(page: str, channel: str, cell: int, new: str) -> str:
    """The page with one cell of the channel's first margin row replaced."""
    row = next(ln for ln in mailbox_margins.split_page(page)[1][2:] if f"| `{channel}` |" in ln)
    cells = mailbox_margins.row_cells(row)
    cells[cell] = new
    return page.replace(row, "| " + " | ".join(cells) + " |", 1)


def _held(cell: str, more: int) -> str:
    """A `token / held` cell of whole milliseconds, its held figure moved by `more`."""
    token, held, unit = cell.replace("/", " ").split()
    return f"{token} / {int(held) + more} {unit}"


def _margin_selftest(contract: Contract) -> int:
    """FR_NFR.md 3.4.1's margin table (#917, #1121): the tracked page is clean; a hand edit of a written cell or of
    the header's T_egress, a rate change or a T_egress nobody regenerated, a margin that is not positive and a row
    naming no channel are each named; and regenerating with aecp's refill_ms 5 ms longer moves aecp's held cells by
    those 5 ms and nothing else."""
    page = (REPO / mailbox_margins.PAGE).read_text(encoding="utf-8")
    failures = 0
    clean = mailbox_margins.findings(contract, page)
    print(f"[{'ok' if not clean else 'FAIL'}] positive control: {mailbox_margins.PAGE}'s margin table is the "
          f"contract's{': ' + clean[0] if clean else ''}")
    failures += bool(clean)
    aecp = _margin_rows(page, "aecp")
    refill = next(ch.refill_ms for ch in contract.channels if ch.name == "aecp")
    slow = _with_refill(contract, "aecp", refill + 5)
    acmp = _margin_rows(page, "acmp")[0]
    egress = mailbox_margins.egress((REPO / mailbox_margins.LOOP).read_text(encoding="utf-8"))["In every image"]
    arms = (("a held allowance edited by hand", contract, _margin_plant(page, "aecp", 5, _held(aecp[0][5], 1)),
             f"'{aecp[0][0]}' reads"),
            ("the 20 ms service target in the tier-1 bound's place", contract, _margin_plant(page, "acmp", 4, acmp[3]),
             f"'{acmp[0]}' reads"),
            ("an SRP record's 8 ms of T_egress in another channel's place", contract,
             page.replace(f"In every image, `T_egress` {egress} ms", "In every image, `T_egress` 8 ms"),
             "the margin table's header is not"),
            ("aecp refill_ms 5 ms longer, not regenerated", slow, page, f"'{aecp[-1][0]}' reads"),
            ("a margin that is not positive", contract, _margin_plant(page, "acmp", 2, "25 ms"), "leaves no margin"),
            ("a row naming no channel", contract, _margin_plant(page, "acmp", 1, "`acmq`"), "names no channel"))
    for arm, variant, planted, needle in arms:
        found = mailbox_margins.findings(variant, planted)
        named = [f for f in found if needle in f]
        print(f"[{'ok' if named else 'FAIL'}] margin arm {arm}: {(named or found or ['NOTHING FOUND'])[0]}")
        bit = bool(named)
        failures += not bit
    moved = mailbox_margins.splice(slow, page)
    want = [r[:5] + [_held(r[5], 5), *(_held(cell, -5) for cell in r[6:])] for r in aecp]
    bit = (_margin_rows(moved, "aecp") == want and _margin_rows(moved, "acmp") == _margin_rows(page, "acmp")
           and not mailbox_margins.findings(slow, moved))
    print(f"[{'ok' if bit else 'FAIL'}] regenerated with aecp's refill_ms {refill + 5}: aecp's held cells "
          f"{[', '.join(r[5:]) for r in _margin_rows(moved, 'aecp')]}, acmp's unchanged, and clean")
    failures += not bit
    return failures + _egress_selftest(contract, page)


def _egress_selftest(contract: Contract, page: str) -> int:
    """The margin table against ctrl_loop.h's T_egress (#1121): each figure it states moved by 1 ms, not regenerated,
    is named by the header and by every row."""
    loop, failures = (REPO / mailbox_margins.LOOP).read_text(encoding="utf-8"), 0
    for name in ("1000", "100"):
        moved = re.sub(rf"^(#define CTRL_LOOP_T_EGRESS_OTHER_{name}_MS )(\d+)u$",
                       lambda m: f"{m[1]}{int(m[2]) + 1}u", loop, flags=re.M)
        found = mailbox_margins.findings(contract, page, moved)
        bit = moved != loop and len(found) == 1 + len(mailbox_margins.split_page(page)[1][2:])
        print(f"[{'ok' if bit else 'FAIL'}] margin arm T_egress at {name} Mb/s 1 ms longer, not regenerated: "
              f"{(found or ['NOTHING FOUND'])[0]}")
        failures += not bit
    return failures


def _drift_selftest(contract: Contract) -> int:
    """--check on a copy of the tree (#922): the regenerated outputs are clean; a line added by hand to any one
    of them, a missing one, and a contract change nobody regenerated are each named by the stale file's path."""
    page = "docs/reference/MAILBOX_CONTRACT.md"
    slow = _with_refill(contract, "aecp", next(ch.refill_ms for ch in contract.channels if ch.name == "aecp") + 5)
    edited = {path: text + "stale\n" for path, text in generate(contract).items()}
    arms: list[tuple[str, Contract, dict[str, str | None], str]] = [
        (f"{path} edited by hand", contract, {path: text}, f"{path}: differs") for path, text in edited.items()]
    arms += [(f"{page} missing", contract, {page: None}, f"{page}: missing"),
             ("aecp refill_ms 5 ms longer, not regenerated", slow, {}, f"{page}: differs")]
    failures = 0
    for arm, variant, planted, needle in [("", contract, {}, ""), *arms]:
        with tempfile.TemporaryDirectory(prefix="mbx-drift-") as tmp:
            margins = (REPO / mailbox_margins.PAGE).read_text(encoding="utf-8")
            tree = {**generate(contract), mailbox_margins.PAGE: margins, **planted}
            for path, text in tree.items():
                target = Path(tmp) / path
                target.parent.mkdir(parents=True, exist_ok=True)
                if text is not None:
                    target.write_text(text, encoding="utf-8")
            found = check_drift(variant, Path(tmp))
        named = [f for f in found if needle in f]
        bit = bool(named) if arm else not found
        label = f"drift arm {arm}" if arm else "positive control: a regenerated tree has no drift"
        print(f"[{'ok' if bit else 'FAIL'}] {label}: {(named or found or ['nothing found'])[0]}")
        failures += not bit
    return failures


def selftest() -> int:
    """Every arm must bite, and the tracked outputs must pass."""
    contract = load()
    failures = 0
    clean = crosscheck(contract, generate(contract))
    print(f"[{'ok' if not clean else 'FAIL'}] positive control: generated outputs cross-check clean")
    failures += bool(clean)
    failures += _drift_selftest(contract)
    failures += _margin_selftest(contract)
    failures += _type_selftest(contract) + _header_writer_selftest(contract) + _port_selftest()
    for arm, planted, needle in _output_arms(contract) + _type_output_arms(contract):
        found = crosscheck(contract, planted)
        bit = any(needle in f for f in found)
        print(f"[{'ok' if bit else 'FAIL'}] planted {arm}: {found[0] if found else 'NOTHING FOUND'}")
        failures += not bit
    text = CONTRACT.read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="mbx-selftest-") as tmp:
        for arm, old, new in _contract_arms():
            if text.count(old) != 1:
                print(f"[FAIL] contract arm {arm}: fixture does not occur exactly once")
                failures += 1
                continue
            planted = Path(tmp) / "mailbox.yaml"
            planted.write_text(text.replace(old, new), encoding="utf-8")
            try:
                variant = load(planted)
                emit_sv_top(variant)   # its own wiring check first: the types' check would refuse some of these too
                generate(variant)
                print(f"[FAIL] contract arm {arm}: accepted")
                failures += 1
            except ContractError as exc:
                print(f"[ok] contract arm {arm}: refused ({exc})")
        # Windows laid over one another past load(): the read multiplexer's
        # one-hot proof refuses each, naming both registers (#870).
        for arm, field, other in OVERLAP_ARMS:
            try:
                generate(dataclasses.replace(contract, **{field: getattr(contract, other)}))
                print(f"[FAIL] overlap arm {arm}: accepted")
                failures += 1
            except ContractError as exc:
                bit = "both select offset" in str(exc)
                print(f"[{'ok' if bit else 'FAIL'}] overlap arm {arm}: refused ({exc})")
                failures += not bit
        # The two-interface variant the suite builds cross-checks clean; one
        # whose interface blocks run into the global registers is refused.
        found = write_variant(contract, 2, Path(tmp) / "if2")
        print(f"[{'ok' if not found else 'FAIL'}] variant of 2 interfaces: "
              f"{found[0] if found else 'generated outputs cross-check clean'}")
        failures += bool(found)
        try:
            with_interfaces(contract, 4)
            print("[FAIL] variant of 4 interfaces: accepted")
            failures += 1
        except ContractError as exc:
            print(f"[ok] variant of 4 interfaces: refused ({exc})")
    print(f"selftest: {failures} arm(s) failed")
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    """Parse the command line and run the selected modes."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--write", action="store_true", help="write every output")
    ap.add_argument("--check", action="store_true", help="fail when a tracked output drifted")
    ap.add_argument("--crosscheck", action="store_true", help="compare the tracked outputs name by name")
    ap.add_argument("--selftest", action="store_true", help="prove both checks can fail")
    ap.add_argument("--variant-interfaces", type=int, metavar="N",
                    help="write the package, skeleton and header for N interfaces into --out")
    ap.add_argument("--out", type=Path, help="the build directory a variant is written into")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    try:
        contract = load()
        if args.variant_interfaces is not None:
            if args.out is None:
                ap.error("--variant-interfaces needs --out")
            found = write_variant(contract, args.variant_interfaces, args.out)
            for f in found:
                print(f"[FAIL] {f}")
            return 1 if found else 0
    except ContractError as exc:
        print(f"REFUSED: {exc}")
        return 2
    findings: list[str] = []
    if args.write:
        findings += write_all(contract)
    if args.check or not (args.write or args.crosscheck):
        findings += check_drift(contract)
    if args.crosscheck:
        findings += crosscheck(contract, tracked_texts())
    for f in findings:
        print(f"[FAIL] {f}")
    print(f"gen_mailbox: {len(findings)} finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
