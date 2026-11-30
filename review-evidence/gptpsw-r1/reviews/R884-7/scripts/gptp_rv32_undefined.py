#!/usr/bin/env python3
"""List the runtime helpers the gPTP port's object calls when built for the split hart (R884-7 reviewer probe).

What it does: compiles gptp/gptp.c of one or more commits freestanding for RV32 with the checkout's own image flags
(ctrl_build.SPLIT_RV32_FLAGS, the pinned SDK compiler fw_rv32 finds), and prints each object's undefined symbols and,
for every 64-bit shift helper among them, the functions whose code calls it (from the relocations).
Inputs: --repo, the checkout; --work, a scratch directory; COMMIT ..., the revisions to compare.
Output: per commit, `undefined: ...` and one `calls <helper>: <functions>` line per shift helper; exit 0.
Run: python3 gptp_rv32_undefined.py --repo . --work /scratch/dir d2df1a3f HEAD
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

SHIFT_HELPERS = ("__lshrdi3", "__ashldi3", "__ashrdi3")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("commits", nargs="+")
    args = parser.parse_args()
    repo = args.repo.resolve()
    sys.path[:0] = [str(repo / "sw/firmware/ctrl/test"), str(repo / "sw/firmware/gtest")]
    import ctrl_build
    import fw_rv32
    cc = fw_rv32.compiler()
    if cc is None:
        parser.error("no RV32 compiler found (fw_rv32.compiler)")
    tools = cc.removesuffix("gcc")
    for commit in args.commits:
        out = args.work / commit[:10]
        out.mkdir(parents=True, exist_ok=True)
        for name in ("gptp.c", "gptp.h"):
            text = subprocess.run(["git", "-C", str(repo), "show", f"{commit}:sw/firmware/ctrl/gptp/{name}"],
                                  check=True, capture_output=True).stdout
            (out / name).write_bytes(text)
        obj = out / "gptp.o"
        subprocess.run([cc, *ctrl_build.SPLIT_RV32_FLAGS, *fw_rv32.includes(cc), "-ffunction-sections", f"-I{out}",
                        "-c", str(out / "gptp.c"), "-o", str(obj)], check=True)
        undefined = subprocess.run([tools + "nm", "-u", str(obj)], check=True, capture_output=True, text=True).stdout
        names = sorted(line.split()[-1] for line in undefined.splitlines() if line.strip())
        print(f"{commit[:10]} undefined: {' '.join(names)}")
        relocs = subprocess.run([tools + "objdump", "-r", str(obj)], check=True, capture_output=True, text=True).stdout
        section, callers = "", {helper: set() for helper in SHIFT_HELPERS}
        for line in relocs.splitlines():
            head = re.match(r"RELOCATION RECORDS FOR \[\.text\.(\S+)\]", line)
            if head:
                section = head.group(1)
            for helper in SHIFT_HELPERS:
                if re.search(rf"\b{helper}\b", line):
                    callers[helper].add(section)
        for helper in SHIFT_HELPERS:
            if callers[helper]:
                print(f"{commit[:10]} calls {helper}: {' '.join(sorted(callers[helper]))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
