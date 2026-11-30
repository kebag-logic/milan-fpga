#!/usr/bin/env python3
"""Show that a plain (no gPTP) build sees the same C text in two revisions of the firmware tree (R884-7 probe).

What it does: for each revision it exports sw/firmware/ctrl with `git archive`, then preprocesses every C source the
range changed (`gcc -E -P`, comments and line markers dropped, the checkout's own include path, no CTRL_IMAGE_GPTP,
CTRL_PLAT_GPTP or CTRL_LOOP_ADMISSION defined) and compares the two outputs as C token sequences, so a line break
inside an expression is not a difference; a header the range changed is covered through a one-line source that
includes it. The image builders compile with no debug information (ctrl_build.RV32_FLAGS) and the sources name no
__LINE__, so equal tokens compile to equal objects. Preprocessing with the macro given must differ, as a control.
Inputs: --repo, the checkout (submodules populated); --old and --new, two commits; --work, an empty scratch directory.
Output: one line per source and macro set, IDENTICAL or DIFFERENT; exit 0 when every plain line is IDENTICAL and
every control line DIFFERENT, else 1.
Run: python3 plain_preprocess_identity.py --repo . --old d2df1a3f --new HEAD --work /scratch/dir
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tarfile
import io
import re
from pathlib import Path

SOURCES = ("loop/ctrl_loop.c",)
HEADERS = ("loop/ctrl_loop.h",)
CONTROL = ("-DCTRL_LOOP_ADMISSION",)
#: A C token: an identifier, a number, a string or character literal, or one punctuation character.
TOKEN = re.compile(r"""[A-Za-z_]\w*|\d[\w.]*|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\S""")


def export(repo: Path, commit: str, into: Path) -> Path:
    """sw/firmware/ctrl of one commit, written under `into`."""
    data = subprocess.run(["git", "-C", str(repo), "archive", commit, "sw/firmware/ctrl"], check=True,
                          capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        tar.extractall(into, filter="data")
    return into / "sw/firmware/ctrl"


def preprocess(repo: Path, ctrl: Path, source: Path, defines: tuple[str, ...]) -> str:
    """The preprocessed text of one source of an exported tree, on the checkout's include path."""
    sys.path[:0] = [str(repo / "sw/firmware/ctrl/test"), str(repo / "sw/firmware/gtest")]
    import ctrl_build
    tree = ctrl_build.Tree(ctrl, ctrl / "unused", ctrl / "unused")
    done = subprocess.run(["gcc", "-std=c11", "-E", "-P", *ctrl_build.includes(tree), *defines, str(source)],
                          capture_output=True, text=True)
    if done.returncode != 0:
        raise SystemExit(f"preprocessing {source} failed:\n{done.stderr[-2000:]}")
    return done.stdout


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("--repo", "--work"):
        parser.add_argument(name, type=Path, required=True)
    for name in ("--old", "--new"):
        parser.add_argument(name, required=True)
    args = parser.parse_args()
    repo = args.repo.resolve()
    trees = {rev: export(repo, rev, args.work / rev.replace("/", "_")) for rev in (args.old, args.new)}
    bad = 0
    for name in (*SOURCES, *HEADERS):
        texts = {}
        for defines in ((), CONTROL):
            for rev, ctrl in trees.items():
                source = ctrl / name
                if name in HEADERS:
                    source = ctrl / (name.replace("/", "_") + ".probe.c")
                    source.write_text(f'#include "{ctrl / name}"\n')
                texts[rev] = preprocess(repo, ctrl, source, defines)
            same = TOKEN.findall(texts[args.old]) == TOKEN.findall(texts[args.new])
            expected = not defines
            print(f"{name} {' '.join(defines) or '(plain)'}: {'IDENTICAL' if same else 'DIFFERENT'}"
                  f"{'' if same == expected else '  <-- UNEXPECTED'}")
            bad += same != expected
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
