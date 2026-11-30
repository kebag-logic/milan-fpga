#!/usr/bin/env python3
"""Reviewer check: every local Markdown link of the documents the PR touches resolves.

Usage: doc_links.py CHECKOUT
Reads docs/FUZZING.md, README.md, docs/VERIFICATION.md and CHANGELOG.md under
CHECKOUT. A link resolves when its file exists and, for an anchor into a
Markdown file, a heading slug or an explicit id="..." matches. Prints each
broken link and a count; exits 1 if any link is broken.
"""
import pathlib
import re
import sys

root = pathlib.Path(sys.argv[1])
broken = checked = 0
for doc in ("docs/FUZZING.md", "README.md", "docs/VERIFICATION.md", "CHANGELOG.md"):
    source = root / doc
    for target in re.findall(r"\]\(([^)]+)\)", source.read_text()):
        if target.startswith("http"):
            continue
        checked += 1
        path, _, anchor = target.partition("#")
        linked = (source.parent / path) if path else source
        ok = linked.exists()
        if ok and anchor and linked.suffix == ".md":
            text = linked.read_text()
            slugs = {re.sub(r"[^a-z0-9 -]", "", h.lower()).strip().replace(" ", "-")
                     for h in re.findall(r"^#+\s+(.*)$", text, re.M)}
            ok = anchor in slugs or f'id="{anchor}"' in text
        if not ok:
            broken += 1
            print("BROKEN", doc, target)
print(f"local links checked: {checked}, broken: {broken}")
sys.exit(1 if broken else 0)
