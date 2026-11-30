#!/usr/bin/env python3
"""ident_cmp.py - compare the generated outputs of the base and head trees (#962 round 1 byte-identity proof).

    ident_cmp.py OUT_BASE OUT_HEAD ROOT_BASE ROOT_HEAD

Every file under OUT/{builder,ledger,soc} (transcripts, *.log, excluded) is graded at the first level that makes the
two equal, and the level is the claim:

  L0 identical bytes;
  L1 identical once each tree's own checkout root and output directory are placeholders (the run's location);
  L2 identical once, besides, the generation clock is a placeholder: LiteX's `YYYY-MM-DD HH:MM:SS` stamps, the
     member mtimes of an `ar` archive, a sha256 quoting another output proven equal here, and the ORDER of
     LiteX's hierarchy tree in the gateware's header comment, which varies between two runs of one tree, and of a
     run of `set_clock_groups` constraints in an XDC, which LiteX emits from an unordered set; each such run is
     compared as a sorted multiset, so a line added or removed still differs;
  DIFFERENT otherwise.

Exit 0 = the same file set and no DIFFERENT file.
"""
import hashlib
import re
import sys
from pathlib import Path

base_out, head_out, base_root, head_root = (Path(a) for a in sys.argv[1:5])
SUBS = ("builder", "ledger", "soc")
DATE = re.compile(rb"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")
TREE = re.compile(r"^\s*(?://)?\s*[│├└]")
#: a run of clock-group constraints, which LiteX emits from an unordered set: their order means nothing to Vivado
CLOCK_GROUPS = re.compile(r"^set_clock_groups ")


def files(out):
    found = {}
    for sub in SUBS:
        for p in sorted((out / sub).rglob("*")):
            if p.is_file() and p.suffix != ".log" and "__pycache__" not in p.parts:
                found[str(p.relative_to(out))] = p
    return found


def paths(data, root, out):
    return data.replace(str(out).encode(), b"<OUT>").replace(str(root).encode(), b"<ROOT>")


def ar_members(data):
    """An ar archive with every member's mtime zeroed, or None when it is no archive."""
    if not data.startswith(b"!<arch>\n"):
        return None
    out, at = bytearray(data[:8]), 8
    while at + 60 <= len(data):
        hdr = bytearray(data[at:at + 60])
        size = int(hdr[48:58].decode().strip())
        hdr[16:28] = b"0".ljust(12)
        out += hdr + data[at + 60:at + 60 + size + (size & 1)]
        at += 60 + size + (size & 1)
    return bytes(out)


def clock(data, subst):
    for a, b in subst.items():
        data = data.replace(a, b)
    data = DATE.sub(b"<DATE>", data)
    try:
        text = data.decode()
    except UnicodeDecodeError:
        return data
    lines, block, out = text.split("\n"), [], []
    kind = None   # the run being gathered: the tree, or clock groups (their blank separators with them)
    for line in lines + ["\0"]:
        if TREE.match(line):
            if kind not in (None, "tree"):
                out += sorted(block)
                block = []
            kind = "tree"
            block.append(line.replace("\u2514", "\u251c"))   # the last child's glyph moves with the order
            continue
        if CLOCK_GROUPS.match(line) or (kind == "groups" and line == ""):
            if kind not in (None, "groups"):
                out += sorted(block)
                block = []
            kind = "groups"
            if line:
                # a constraint's groups are a set too: each sorted, the rest of the line kept
                groups = sorted(re.findall(r"-group \[get_clocks -of \[get_nets [^\]]*\]\]", line))
                line = " ".join(["set_clock_groups", *groups,
                                 *re.findall(r"-asynchronous|-physically_exclusive|-logically_exclusive", line)])
            block.append(line)
            continue
        if block:
            out += sorted(block)
            block = []
            kind = None
        if line != "\0":
            out.append(line)
    return "\n".join(out).encode()


b, h = files(base_out), files(head_out)
# a point the head adds, no output of a one-interface image (#962: the 8x8 two-interface gPTP image), is listed apart
NEW_AT_HEAD = ("ledger/8x8-if2-gptp/", "ledger/8x8-if2-gptp.")
added = sorted(r for r in set(h) - set(b) if r.startswith(NEW_AT_HEAD))
common = sorted(set(b) & set(h))
only = sorted((set(b) ^ set(h)) - set(added))
# a sha256 one output quotes of another names the same content when that other is equal at L2 itself: archives
# whose members are identical first, then every file proven so, until no new pair is found (provenance.json quotes
# the archives, size.json quotes provenance.json, flash_port.json quotes csr.csv)
subst = {}
while True:
    grew = False
    for rel in common:
        db, dh = b[rel].read_bytes(), h[rel].read_bytes()
        key = hashlib.sha256(db).hexdigest().encode()
        if db == dh or key in subst:
            continue
        pb, ph = paths(db, base_root, base_out), paths(dh, head_root, head_out)
        mb, mh = ar_members(pb), ar_members(ph)
        if (mb is not None and mb == mh) or pb == ph or clock(pb, subst) == clock(ph, subst):
            subst[key] = hashlib.sha256(dh).hexdigest().encode()
            grew = True
    if not grew:
        break
count = {"L0": 0, "L1": 0, "L2": 0, "DIFFERENT": 0}
lines, diff = [], []
#: the two-interface points' outputs (#962 changes their sources by design): compared, listed apart, not the verdict
TWO_IF = ("ledger/1x1-if2/", "ledger/8x8-if2/")
two_if_diff = []
for rel in common:
    db, dh = b[rel].read_bytes(), h[rel].read_bytes()
    pb, ph = paths(db, base_root, base_out), paths(dh, head_root, head_out)
    if db == dh:
        level = "L0"
    elif pb == ph:
        level = "L1"
    elif (ar_members(pb) is not None and ar_members(pb) == ar_members(ph)) or clock(pb, subst) == clock(ph, subst):
        level = "L2"
    else:
        level = "DIFFERENT"
        (two_if_diff if rel.startswith(TWO_IF) else diff).append(rel)
    count[level] += 1
    lines.append(f"{hashlib.sha256(dh).hexdigest()}  {level:<9} {rel}")
(head_out / "ident.sha256").write_text("\n".join(lines) + "\n")
print(f"files: base {len(b)}, head {len(h)}, in one only {len(only)}; added at head by its new point {len(added)}")
print("  ".join(f"{k} {v}" for k, v in count.items()))
for rel in only + diff:
    print(f"  {rel}")
print(f"two-interface points' outputs that differ (not one-interface images): {len(two_if_diff)}")
for rel in two_if_diff:
    print(f"  {rel}")
sys.exit(1 if (diff or only) else 0)
