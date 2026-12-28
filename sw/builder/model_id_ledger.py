#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""model_id_ledger.py - gate 40 (#981): a changed AEM never keeps its entity_model_id.

IEEE 1722.1-2021 6.2.2.8: an entity whose model structure changes "shall use a new unique entity_model_id", and the
structure is changed when any descriptor field differs but the fields the clause lists. A hash-derived id is taken
over the config SHAPE (endstation_builder.model_shape), never over the emitted bytes, so a generator change moves the
model and not its id. This gate reads the bytes instead: each tracked config's packed AEM image, every descriptor
with the clause's excluded fields masked, is hashed to a structure digest, and the ledger (model_ids.json) records the
digest beside the id each config resolves to. The gate refuses

  * a config whose structure digest differs from its ledger row while its id does not;
  * an id the ledger has retired, or one it reserves for another product;
  * two configs that share an id with different structures;
  * a descriptor type no mask rule below names, so a new descriptor's excluded fields are decided, never defaulted;
  * a ledger, or docs/reference/PP_DESCRIPTOR_OWNERSHIP.md's identity table, that does not restate the build.

--write records the build in the ledger and the table, moving each replaced id to the retired list; it refuses to
record a structure change under an unchanged id, so the ledger cannot be rewritten past the first refusal.

    python3 sw/builder/model_id_ledger.py            # the gate
    python3 sw/builder/model_id_ledger.py --selftest # the gate and its planted defects
    python3 sw/builder/model_id_ledger.py --write    # after rotating an id
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import struct
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import endstation_builder as eb  # noqa: E402

LEDGER = HERE / "model_ids.json"
DOC = ROOT / "docs/reference/PP_DESCRIPTOR_OWNERSHIP.md"
TABLE_HEAD = "| Configuration | ENTITY entity_model_id | Source | Structure SHA-256 (first 16) |"
REFUSED = "descriptor bytes changed under entity_model_id"

#: The bytes each descriptor type keeps out of the structure digest: (offset, length) in the descriptor. They are the
#: fields IEEE 1722.1-2021 6.2.2.8 excludes from the model structure as docs/ENDSTATION_BUILDER.md (D4, clause
#: basis) records them, each at its offset in avdecc/aem_descriptors.py's emitter, and the identities this builder
#: derives from the board's MAC address (entity_id, AVB_INTERFACE clock_identity beside the mac_address the clause
#: lists): those name the device, not its model. Every other byte is structure, AVB_INTERFACE's gPTP fields among
#: them (#981 records that reading). A type with no row is refused.
OBJECT_NAME = (4, 64)
MASKS: dict[int, tuple[tuple[int, int], ...]] = {
    0x0000: ((4, 8), (12, 8), (36, 4), (40, 8), (48, 64), (116, 64), (180, 64), (244, 64), (310, 2)),  # ENTITY
    0x0001: (OBJECT_NAME,),                                       # CONFIGURATION
    0x0002: (OBJECT_NAME, (136, 4)),                              # AUDIO_UNIT current_sampling_rate
    0x0005: (OBJECT_NAME, (74, 8)),                               # STREAM_INPUT current_format
    0x0006: (OBJECT_NAME, (74, 8)),                               # STREAM_OUTPUT current_format
    0x0009: (OBJECT_NAME, (70, 6), (78, 8)),                      # AVB_INTERFACE mac_address, clock_identity
    0x000A: (OBJECT_NAME, (70, 2), (74, 8)),                      # CLOCK_SOURCE flags, identifier
    0x000C: (),                                                   # LOCALE
    0x000D: (),                                                   # STRINGS
    0x000E: (),                                                   # STREAM_PORT_INPUT
    0x000F: (),                                                   # STREAM_PORT_OUTPUT
    0x0014: (OBJECT_NAME,),                                       # AUDIO_CLUSTER
    0x0017: (),                                                   # AUDIO_MAP
    0x001A: (OBJECT_NAME,),                                       # CONTROL; its current values below
    0x0024: (OBJECT_NAME, (70, 2)),                               # CLOCK_DOMAIN clock_source_index
}
CONTROL = 0x001A
#: A CONTROL's current value, by control_value_type (1722.1-2021 7.3.5): CONTROL_LINEAR_UINT8's value details are
#: minimum, maximum, step, default and current, one octet each. Another value type is refused until its row is here.
CONTROL_CURRENT = {0x0001: (4, 1)}


class Refusal(Exception):
    """A finding: the gate's verdict, by its words."""


def places(blob: bytes) -> dict[tuple[int, int], tuple[int, int]]:
    """Each descriptor's offset and length in a packed AEM image (gen_desc_image's directory), by type and index."""
    out = {}
    first: Counter[int] = Counter()
    count, directory = struct.unpack_from(">H", blob, 8)[0], struct.unpack_from(">I", blob, 12)[0]
    for row in range(count):
        kind, number, length, offset = struct.unpack_from(">HHHI", blob, directory + 16 * row + 2)
        stride = struct.unpack_from(">H", blob, directory + 16 * row + 14)[0]
        for n in range(number):
            out[kind, first[kind] + n] = (offset + stride * n, length)
        first[kind] += number
    return out


def descriptors(blob: bytes) -> dict[tuple[int, int], bytes]:
    """Every descriptor of a packed AEM image, by type and index, its descriptor_index the one it is read by."""
    rows = {}
    for (kind, index), (offset, length) in places(blob).items():
        value = bytearray(blob[offset:offset + length])
        value[2:4] = index.to_bytes(2, "big")
        rows[kind, index] = bytes(value)
    return rows


def masked(kind: int, value: bytes) -> bytes:
    """The descriptor's structure: its excluded fields zeroed."""
    if kind not in MASKS:
        raise Refusal(f"descriptor type 0x{kind:04X} has no 6.2.2.8 mask rule in model_id_ledger.MASKS")
    out = bytearray(value)
    spans = list(MASKS[kind])
    if kind == CONTROL:
        value_type, values_at = struct.unpack_from(">H", value, 80)[0], struct.unpack_from(">H", value, 94)[0]
        if value_type not in CONTROL_CURRENT:
            raise Refusal(f"CONTROL value type 0x{value_type:04X} has no current-value rule in CONTROL_CURRENT")
        at, size = CONTROL_CURRENT[value_type]
        spans.append((values_at + at, size))
    for at, size in spans:
        out[at:at + size] = bytes(size)
    return bytes(out)


def structure(blob: bytes) -> str:
    """The SHA-256 of every descriptor's structure, in type and index order."""
    digest = hashlib.sha256()
    for (kind, index), value in sorted(descriptors(blob).items()):
        digest.update(struct.pack(">HHH", kind, index, len(value)) + masked(kind, value))
    return digest.hexdigest()


def measure(config: Path, image: Callable[[dict, dict], bytes] | None = None) -> dict[str, str]:
    """One config's ledger row as the builder resolves and packs it; `image` replaces the packer (the plants)."""
    cfg = eb.load_config(str(config))
    overlay = eb.emit_aem_overlay(cfg)
    blob = (image or (lambda c, o: eb._entity_model_image(c, o)["aem_desc.bin"]))(cfg, overlay)
    served = descriptors(blob)[0, 0][12:20].hex().upper()
    if f"0x{served}" != cfg["model_id"]["value"]:
        raise Refusal(f"{config.stem}: the image's ENTITY carries 0x{served}, the builder resolved "
                      f"{cfg['model_id']['value']}")
    return {"entity_model_id": cfg["model_id"]["value"], "source": cfg["model_id"]["source"],
            "structure_sha256": structure(blob)}


def configs() -> list[Path]:
    """The tracked configs: every one the builder ships."""
    return sorted((ROOT / "configs").glob("*.yaml"))


def build(image: Callable[[dict, dict], bytes] | None = None) -> dict[str, dict[str, str]]:
    """Every tracked config's row."""
    return {path.stem: measure(path, image) for path in configs()}


def refusals(ledger: dict, rows: dict[str, dict[str, str]]) -> list[str]:
    """The findings no --write may record past: 6.2.2.8's, by config."""
    found = []
    historical: dict[str, set[str]] = {}
    for previous in ledger["configs"].values():
        historical.setdefault(previous["entity_model_id"], set()).add(previous["structure_sha256"])
    retired = {entry["entity_model_id"] for entry in ledger["retired"]}
    reserved = {entry["entity_model_id"] for entry in ledger["reserved"]}
    for name, row in sorted(rows.items()):
        previous = historical.get(row["entity_model_id"])
        if previous is not None and previous != {row["structure_sha256"]}:
            found.append(f"{name}: {REFUSED} {row['entity_model_id']} (IEEE 1722.1-2021 6.2.2.8: a changed model "
                         "shall use a new unique entity_model_id); rotate it, AEM_LAYOUT_REV for a hash-derived "
                         "id, then run --write")
        if row["entity_model_id"] in retired | reserved:
            found.append(f"{name}: entity_model_id {row['entity_model_id']} is "
                         f"{'retired' if row['entity_model_id'] in retired else 'reserved'} in the ledger, "
                         "so it is not new (IEEE 1722.1-2021 6.2.2.8)")
    by_id: dict[str, set[str]] = {}
    for row in rows.values():
        by_id.setdefault(row["entity_model_id"], set()).add(row["structure_sha256"])
    found += [f"entity_model_id {mid} names {len(s)} different structures" for mid, s in sorted(by_id.items())
              if len(s) > 1]
    return found


def table(rows: dict[str, dict[str, str]]) -> list[str]:
    """The ownership page's identity table, restated from the ledger."""
    lines = [TABLE_HEAD, "|---|---|---|---|"]
    lines += [f"| {name.removeprefix('endstation_')} | `{row['entity_model_id']}` | {row['source']} | "
              f"`{row['structure_sha256'][:16]}` |" for name, row in sorted(rows.items())]
    return lines


def doc_table(text: str) -> tuple[int, int]:
    """The line span of the identity table on the ownership page."""
    lines = text.splitlines()
    if lines.count(TABLE_HEAD) != 1:
        raise Refusal(f"{DOC.relative_to(ROOT)}: expected one identity table headed {TABLE_HEAD!r}")
    start = lines.index(TABLE_HEAD)
    end = start
    while end < len(lines) and lines[end].startswith("|"):
        end += 1
    return start, end


def stale(ledger: dict, rows: dict[str, dict[str, str]], text: str) -> list[str]:
    """The findings --write repairs: a ledger or table that does not restate the build."""
    found = [f"{name}: the ledger records {ledger['configs'].get(name)}, the build is {row}; run --write"
             for name, row in sorted(rows.items()) if ledger["configs"].get(name) != row]
    found += [f"{name}: in the ledger, not a tracked config" for name in sorted(set(ledger["configs"]) - set(rows))]
    start, end = doc_table(text)
    if text.splitlines()[start:end] != table(ledger["configs"]):
        found.append(f"{DOC.relative_to(ROOT)}: the identity table does not restate {LEDGER.name}; run --write")
    return found


def check(ledger: dict, rows: dict[str, dict[str, str]], text: str) -> list[str]:
    """Every finding, refusals first."""
    return refusals(ledger, rows) + stale(ledger, rows, text)


def write(ledger: dict, rows: dict[str, dict[str, str]], text: str) -> tuple[dict, str]:
    """The ledger and page that record `rows`; refused past any 6.2.2.8 finding."""
    found = refusals(ledger, rows)
    if found:
        raise Refusal("\n".join(found))
    new = copy.deepcopy(ledger)
    retained = {row["entity_model_id"] for row in rows.values()}
    retired = set()
    for name, old in sorted(ledger["configs"].items()):
        mid = old["entity_model_id"]
        if mid not in retained and mid not in retired:
            new["retired"].append({"entity_model_id": mid, "config": name,
                                   "recorded": "last active configuration removed"})
            retired.add(mid)  # Multiple former owners share one retirement record.
    new["configs"] = dict(sorted(rows.items()))
    lines = text.splitlines()
    start, end = doc_table(text)
    lines[start:end] = table(new["configs"])
    return new, "\n".join(lines) + "\n"


def load() -> tuple[dict, str]:
    """The committed ledger and ownership page."""
    return json.loads(LEDGER.read_text(encoding="utf-8")), DOC.read_text(encoding="utf-8")


def planted(name: str, edit: Callable[[bytearray, dict[tuple[int, int], tuple[int, int]]], None]) -> Callable[
        [dict, dict], bytes]:
    """A packer whose image of config `name` `edit` changes in place, given each descriptor's offset and length."""
    def image(cfg: dict, overlay: dict) -> bytes:
        """The packed descriptors of `cfg`, edited where `cfg` is config `name`."""
        blob = bytearray(eb._entity_model_image(cfg, overlay)["aem_desc.bin"])
        if Path(str(cfg.get("source", ""))).stem == name:
            edit(blob, places(bytes(blob)))
        return bytes(blob)
    return image


def flip(kind: int, at: int) -> Callable[[bytearray, dict], None]:
    """An edit that inverts one octet of the first descriptor of `kind`."""
    def edit(blob: bytearray, where: dict) -> None:
        """Invert octet `at` of `kind`'s first descriptor in `blob`, located by `where`."""
        offset, _ = where[kind, 0]
        blob[offset + at] ^= 0xFF
    return edit


def plant_target() -> str:
    """Find a packed Identify control with a linear uint8 current value at byte 108."""
    for path in configs():
        cfg = eb.load_config(str(path))
        image = eb._entity_model_image(cfg, eb.emit_aem_overlay(cfg))["aem_desc.bin"]
        rows = descriptors(image)
        ctrl = rows.get((CONTROL, 0), b"")
        if (len(ctrl) > 108 and int.from_bytes(ctrl[80:82], "big") == 1 and int.from_bytes(ctrl[94:96], "big") == 104
                and len(rows.get((0x0009, 0), b"")) > 96):
            return path.stem
    raise Refusal("self-test needs an AVB_INTERFACE and a linear uint8 CONTROL at offset 104")

#: The planted defects: (name, the packer's edit at the selected config, the words the gate must say, or None where it
#: must find nothing). The first is #981's own: a descriptor field changed with the id unchanged. The second and third
#: hold the masks to the clause both ways: an excluded field moves no digest, and an included one beside it does.
PLANTS = (
    ("reset-time-under-the-same-id", flip(CONTROL, 90), REFUSED),
    ("entity-name-moves-nothing", flip(0x0000, 48), None),
    ("port-number-under-the-same-id", flip(0x0009, 96), REFUSED),
    ("current-identify-value-moves-nothing", flip(CONTROL, 108), None),
)


def selftest(ledger: dict, text: str) -> list[str]:
    """Each plant's verdict as the gate reads it: the lines that failed."""
    failed = []
    target = plant_target()
    for name, edit, words in PLANTS:
        found = check(ledger, build(planted(target, edit)), text)
        if words is None and found:
            failed.append(f"[plant] {name}: found {found}")
        elif words is not None and not any(words in f and f.startswith(target) for f in found):
            failed.append(f"[plant] {name}: not refused by {words!r}: {found}")
        else:
            print(f"  [gate 40] plant {name}: {'refused' if words else 'accepted'} as required")
    for name, change in (("retired-id-reused", lambda led, mid: led["retired"].append({"entity_model_id": mid})),
                         ("reserved-id-reused", lambda led, mid: led["reserved"].append({"entity_model_id": mid}))):
        bad = copy.deepcopy(ledger)
        change(bad, ledger["configs"][target]["entity_model_id"])
        found = check(bad, build(), text)
        if not any("so it is not new" in f for f in found):
            failed.append(f"[plant] {name}: not refused: {found}")
        else:
            print(f"  [gate 40] plant {name}: refused as required")
    try:
        write(ledger, build(planted(target, flip(CONTROL, 90))), text)
        failed.append("[plant] write-past-a-refusal: --write recorded a structure change under the same id")
    except Refusal:
        print("  [gate 40] plant write-past-a-refusal: refused as required")
    # Configuration names can change independently of the identity on the wire.
    row = ledger["configs"][target]
    renamed = dict(ledger["configs"])
    alias = max(renamed, key=len) + "_alias"
    renamed[alias] = renamed.pop(target)
    changed = {**renamed, alias: {**row, "structure_sha256": "0" * 64}}
    try:
        write(ledger, changed, text)
        failed.append("rename accepted a changed structure under its previous ID")
    except Refusal:
        pass
    shared, page = write(ledger, {**renamed, target: row}, text)
    replacement = {**row, "entity_model_id": "0x0000000000000001"}
    rotated, _ = write(shared, {**renamed, target: replacement}, page)
    if rotated["retired"] != shared["retired"]:
        failed.append("rotating one shared owner retired its sibling's ID")
    surviving, page = write(shared, renamed, page)
    if surviving["retired"] != ledger["retired"]:
        failed.append("removing one of two owners retired a live ID")
    remaining = {k: v for k, v in renamed.items() if v["entity_model_id"] != row["entity_model_id"]}
    removed, page = write(surviving, remaining, page)
    if not refusals(removed, renamed):
        failed.append("removing the last owner allowed its ID to be reused")
    return failed


def test_model_id_follows_descriptor_bytes() -> None:
    """Gate 40 (#981): every tracked config's id and structure restate the ledger, and each plant is refused."""
    ledger, text = load()
    rows = build()
    found = check(ledger, rows, text)
    assert not found, "gate 40:\n" + "\n".join(found)
    failed = selftest(ledger, text)
    assert not failed, "gate 40:\n" + "\n".join(failed)
    paths = configs()
    with TemporaryDirectory() as directory:
        renamed = []
        for path in paths:
            alias = Path(directory) / f"renamed_{path.name}"
            alias.write_bytes(path.read_bytes())
            renamed.append(alias)
        with patch.object(sys.modules[__name__], "configs", return_value=renamed):
            measured = build()
            recorded, page = write(ledger, measured, text)
            assert not check(recorded, measured, page)
            assert not selftest(recorded, page)
    print(f"  [gate 40] {len(rows)} configs: each entity_model_id names one structure, none retired or reserved, "
          f"and {LEDGER.name} and the ownership table restate them; {len(PLANTS) + 3} plants turned it as required")


def main() -> int:
    """The gate, its plants, or the ledger's rewrite."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--write", action="store_true", help="record the build in the ledger and the table")
    parser.add_argument("--selftest", action="store_true", help="also run the planted defects")
    args = parser.parse_args()
    ledger, text = load()
    rows = build()
    if args.write:
        try:
            new, page = write(ledger, rows, text)
        except Refusal as exc:
            print(f"REFUSED:\n{exc}")
            return 1
        LEDGER.write_text(json.dumps(new, indent=1) + "\n", encoding="utf-8")
        DOC.write_text(page, encoding="utf-8")
        print(f"wrote {LEDGER.relative_to(ROOT)} and {DOC.relative_to(ROOT)}")
        return 0
    found = check(ledger, rows, text) + (selftest(ledger, text) if args.selftest else [])
    for line in found:
        print(f"FAIL: {line}")
    print(f"model_id_ledger: {len(found)} finding(s) across {len(rows)} config(s)")
    return int(bool(found))


if __name__ == "__main__":
    raise SystemExit(main())
