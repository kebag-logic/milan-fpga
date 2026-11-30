#!/usr/bin/env python3
"""Attribute the head's Python idiom gate failure to commits: which files carry each ratcheted finding at each commit.

Usage: python3 -B py_idiom_attribution.py REPO COMMIT...
Imports REPO's scripts/check_py_idiom.py and runs its own `scan` on each tracked *.py blob of each COMMIT (read with
`git show`, so no checkout moves; the two processor submodules' files from the commit COMMIT pins; third_party/ is
not first-party and not scanned), and prints,
per commit, the files with a "long module" or "over-long line" count and the totals against scripts/py_idiom.budget.
"""
import subprocess
import sys
from pathlib import Path

REPO = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(REPO / "scripts"))
import check_py_idiom  # noqa: E402

KEYS = ("long module", "over-long line")
#: The submodules the gate scans as first-party ("across both project processors"); third_party/ is not scanned.
FIRST_PARTY_SUBMODULES = ("gptp-processor", "protocol-processor")


def git(*args: str, cwd: Path = REPO) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout


def blobs(commit: str):
    """(path, text) of every *.py in COMMIT and in the submodules it pins whose commit the local clone holds."""
    for line in git("ls-tree", "-r", commit).splitlines():
        meta, path = line.split("\t", 1)
        mode, kind, sha = meta.split()
        if kind == "blob" and path.endswith(".py"):
            yield path, git("cat-file", "blob", sha)
        elif kind == "commit" and path in FIRST_PARTY_SUBMODULES and (REPO / path / ".git").exists():
            sub = REPO / path
            try:
                listing = git("ls-tree", "-r", sha, cwd=sub)
            except subprocess.CalledProcessError:
                print(f"#   {commit[:8]}: submodule {path} at {sha[:8]} not in the local clone; skipped")
                continue
            for l2 in listing.splitlines():
                m2, p2 = l2.split("\t", 1)
                if m2.split()[1] == "blob" and p2.endswith(".py"):
                    yield f"{path}/{p2}", git("cat-file", "blob", m2.split()[2], cwd=sub)


def main() -> int:
    for commit in sys.argv[2:]:
        totals = dict.fromkeys(KEYS, 0)
        hits = []
        for path, text in blobs(commit):
            counts, _ = check_py_idiom.scan(text, path)
            got = {k: counts.get(k, 0) for k in KEYS if counts.get(k, 0)}
            if got:
                hits.append((path, got))
                for k, v in got.items():
                    totals[k] += v
        budget = check_py_idiom.parse_budget(git("show", f"{commit}:scripts/py_idiom.budget"))
        print(f"## {commit}: " + ", ".join(f"{k} {totals[k]} (ratchet {budget.get(k)})" for k in KEYS))
        for path, got in sorted(hits):
            print(f"   {path} {got}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
