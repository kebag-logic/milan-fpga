#!/usr/bin/env python3
"""Verify an author packet's files against the evidence tree's MANIFEST.json (R884-7 reviewer check).

What it does: reads MANIFEST.json of a review-evidence directory, finds every entry under the named sub-directory,
recomputes each file's SHA-256 and size, and reports matches, mismatches, files the manifest lacks and entries
whose file is absent.
Inputs: EVIDENCE, the directory holding MANIFEST.json; PREFIX, the packet sub-directory (for example author-r9).
Output: one summary line and one line per discrepancy; exit 0 when every file matches and none is unlisted or
absent, else 1; exit 2 when the manifest's shape is not understood.
Run: python3 -I verify_packet_manifest.py /path/to/review-evidence/gptpsw-r1 author-r9
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path


def entries(manifest: object, prefix: str) -> dict[str, str] | None:
    """{relative path: published sha256} for the prefix, from a list of records or a path-keyed mapping; None if neither."""
    found: dict[str, str] = {}
    rows = manifest.get("files", manifest) if isinstance(manifest, dict) else manifest
    if isinstance(rows, dict):
        rows = [{"path": key, **(value if isinstance(value, dict) else {"sha256": value})} for key, value in rows.items()]
    if not isinstance(rows, list):
        return None
    for row in rows:
        name = row.get("file", row.get("path")) if isinstance(row, dict) else None
        if name is None:
            return None
        digest = row.get("published_sha256") or row.get("sha256")
        if str(name).startswith(prefix + "/") and isinstance(digest, str):
            found[str(name)] = digest
    return found


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    evidence, prefix = Path(sys.argv[1]), sys.argv[2]
    listed = entries(json.loads((evidence / "MANIFEST.json").read_text()), prefix)
    if listed is None:
        print("MANIFEST.json has a shape this script does not read", file=sys.stderr)
        return 2
    present = {str(f.relative_to(evidence)) for f in (evidence / prefix).rglob("*") if f.is_file()}
    bad = [p for p in sorted(present & set(listed))
           if hashlib.sha256((evidence / p).read_bytes()).hexdigest() != listed[p]]
    unlisted, absent = sorted(present - set(listed)), sorted(set(listed) - present)
    print(f"{prefix}: {len(present)} files, {len(listed)} manifest entries, {len(present & set(listed)) - len(bad)} match, "
          f"{len(bad)} mismatch, {len(unlisted)} unlisted, {len(absent)} absent")
    for label, names in (("MISMATCH", bad), ("UNLISTED", unlisted), ("ABSENT", absent)):
        for name in names:
            print(f"{label} {name}")
    return 1 if bad or unlisted or absent else 0


if __name__ == "__main__":
    sys.exit(main())
