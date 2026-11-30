#!/usr/bin/env python3
"""R976-2: plant one defect in test_sim_pool_backpressure.py for probe_720_bound_cleanup.sh (#720).

Usage: python3 -I probe_720_plant.py PATH PLANT

PATH is the test file to edit in place; the calling probe restores it. PLANT is one of:
  hung-leg            the fixture's third leg becomes `sleep 600`, which no hold of the test releases;
  no-sigterm-cleanup  main() no longer calls end_on_sigterm(), so the bound's SIGTERM kills the test at once.
Each plant refuses unless its target text is present exactly once. Exit 0 when planted.
"""
import sys

PLANTS = {
    "hung-leg": (
        '    (case.dir / "sim_pool.py").write_bytes((HERE / "sim_pool.py").read_bytes())\n',
        '    (case.dir / commands[2]).write_text("#!/bin/sh\\nexec sleep 600\\n")  # PLANT: a hung leg\n'
        '    (case.dir / "sim_pool.py").write_bytes((HERE / "sim_pool.py").read_bytes())\n',
    ),
    "no-sigterm-cleanup": ("    end_on_sigterm()\n", ""),
}


def main() -> int:
    """Apply the named plant to the file, or refuse by name."""
    if len(sys.argv) != 3 or sys.argv[2] not in PLANTS:
        print(__doc__, file=sys.stderr)
        return 2
    path, (old, new) = sys.argv[1], PLANTS[sys.argv[2]]
    with open(path, encoding="utf-8") as source:
        text = source.read()
    if text.count(old) != 1:
        print(f"plant {sys.argv[2]}: target text is not present exactly once", file=sys.stderr)
        return 1
    with open(path, "w", encoding="utf-8") as target:
        target.write(text.replace(old, new))
    return 0


if __name__ == "__main__":
    sys.exit(main())
