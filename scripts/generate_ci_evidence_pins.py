#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Bind the isolated runtime reader, its helpers and the reviewed workflows to the audited runner bytes."""

import argparse
import hashlib
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
FILES = ("ci_local_manifest.py", "ci_manifest.py", "ci_workflow_plan.py")
#: Every file under this directory is pinned: a branch run replays only these bytes.
WORKFLOW_DIRECTORY = ROOT.parent / ".github" / "workflows"


def helper_block() -> str:
    """The evidence helper pin block: each helper's SHA-256."""
    block = "# BEGIN EVIDENCE HELPER PINS\nEVIDENCE_HELPERS = {\n"
    for name in FILES:
        digest = hashlib.sha256(ROOT.joinpath(name).read_bytes()).hexdigest()
        block += f'    "{name}": "{digest}",\n'
    return block + "}\n# END EVIDENCE HELPER PINS"


def workflow_block() -> str:
    """The branch workflow pin block: the SHA-256 of every file under .github/workflows/, by path."""
    block = "# BEGIN BRANCH WORKFLOW PINS\nBRANCH_WORKFLOWS = {\n"
    for path in sorted(WORKFLOW_DIRECTORY.rglob("*")):
        if path.is_file():
            relative = path.relative_to(ROOT.parent).as_posix()
            block += f'    "{relative}": "{hashlib.sha256(path.read_bytes()).hexdigest()}",\n'
    return block + "}\n# END BRANCH WORKFLOW PINS"


def main() -> int:
    """Regenerate only the designated digest blocks, or refuse any stale pin."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    path = ROOT / "act_ci.py"
    original = path.read_text()
    changed = original
    for marker, block in (("EVIDENCE HELPER PINS", helper_block()), ("BRANCH WORKFLOW PINS", workflow_block())):
        changed, count = re.subn(f"# BEGIN {marker}.*?# END {marker}", lambda _match: block, changed,
                                 flags=re.DOTALL)
        if count != 1:
            raise ValueError(f"runner must contain exactly one {marker.lower()} block")
    if args.check:
        if original != changed:
            print("runtime evidence helper or branch workflow pins are stale")
            return 1
    else:
        path.write_text(changed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
