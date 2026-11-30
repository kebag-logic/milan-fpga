# SPDX-License-Identifier: Apache-2.0
"""Reviewer probe: how make_seeds refuses a seed path longer than its
SEED_PATH_MAX (4096, so at most 4095 characters), and what path it names.

Usage: python3 -I probe_seed_path.py MAKE_SEEDS SCRATCH
MAKE_SEEDS is a built FUZZ_WORK/build-*/make_seeds. Real nested directories
are created under SCRATCH/longpath, so that make_seeds can create its output
directory, then removed.
"""
import os
import shutil
import subprocess
import sys


def nested(base, total):
    """A real directory whose absolute path has exactly `total` characters."""
    path = base
    while len(path) < total:
        step = min(200, total - len(path) - 1)
        if step < 1:
            break
        path = path + "/" + "d" * step
    os.makedirs(path, exist_ok=True)
    return path


def main():
    tool, scratch = sys.argv[1], sys.argv[2]
    base = os.path.join(scratch, "longpath")
    shutil.rmtree(base, ignore_errors=True)
    os.makedirs(base)
    try:
        for total, what in ((4089, "OUTPUT_DIR/mrpdu is 4095 characters and fits; the first seed file, OUTPUT_DIR/mrpdu/msrp-00, does not"),
                            (4091, "OUTPUT_DIR/mrpdu (4097 characters) does not fit")):
            out = nested(base, total)
            assert len(out) == total, len(out)
            result = subprocess.run([tool, out], capture_output=True, text=True)
            message = result.stderr.strip().replace(out, f"<OUTPUT_DIR of {total} characters>")
            print(f"# {what}\nrc={result.returncode} stderr: {message}")
    finally:
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    main()
