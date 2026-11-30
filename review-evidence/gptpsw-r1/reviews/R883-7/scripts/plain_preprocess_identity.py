#!/usr/bin/env python3
"""Show that THE ADMISSION leaves the plain loop's preprocessed source unchanged between two commits.

Usage: plain_preprocess_identity.py REPO OLD NEW OUTDIR
Exports sw/ of OLD and NEW with `git archive`, preprocesses sw/firmware/ctrl/loop/ctrl_loop.c with the host compiler
(-E -P, no line markers) once without any gPTP define (as every plain image compiles it) and once with
-DCTRL_LOOP_ADMISSION, and prints the sha256 of each with whitespace removed (a wrapped condition moves no token) and whether the
plain outputs are token-identical. Plain
identity of the preprocessed loop is the cause the PR gives for its 28 plain ELFs being byte-identical.
"""
import hashlib
import subprocess
import sys
from pathlib import Path


def main() -> int:
    repo, old, new, out = Path(sys.argv[1]), sys.argv[2], sys.argv[3], Path(sys.argv[4])
    digests = {}
    for commit in (old, new):
        tree = out / commit
        tree.mkdir(parents=True, exist_ok=True)
        data = subprocess.run(["git", "-C", str(repo), "archive", commit, "sw"], check=True, capture_output=True).stdout
        subprocess.run(["tar", "-x", "-C", str(tree)], input=data, check=True)
        ctrl = tree / "sw/firmware/ctrl"
        gen = sorted({p.parent for p in tree.glob("sw/**/mbx_contract.h")})
        inc = [f"-I{ctrl / d}" for d in ("loop", "mbx", "plat", "")] + [f"-I{g}" for g in gen]
        inc += [f"-I{repo / 'third_party/tsn-c-stack/include'}"]
        for tag, defs in (("plain", []), ("admission", ["-DCTRL_LOOP_ADMISSION"])):
            r = subprocess.run(["gcc", "-std=c11", "-E", "-P", "-DNDEBUG", *defs, *inc, str(ctrl / "loop/ctrl_loop.c")],
                               capture_output=True)
            if r.returncode:
                print(r.stderr.decode()[-1500:])
                return 2
            digests[(commit, tag)] = hashlib.sha256(bytes(b for b in r.stdout if b not in b" \t\n")).hexdigest()
            print(f"{commit} {tag}: sha256 of its tokens (whitespace removed) {digests[(commit, tag)]}"
                  f" ({len(r.stdout)} B with whitespace)")
    same = digests[(old, "plain")] == digests[(new, "plain")]
    print(f"plain ctrl_loop.c preprocessed {old} vs {new}: {'TOKEN-IDENTICAL' if same else 'DIFFERENT'}")
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
