#!/usr/bin/env python3
"""probe_aecp_header.py - run only #891's two planted defects of the AECP campaign, from a disposable copy.

What it does: imports the copy's aecp_mutants.py, keeps the two rows of aecp_header_mutants.py (the 14-bit
command_type decode at the dispatch and at a probe's reply) and runs the campaign's own loop on them. The
campaign's table-drift control is skipped on purpose: it requires the whole table, and this probe asks only
whether these two rows are caught by their named checks.

Inputs:  --repo a disposable copy of the reviewed tree; --work an empty scratch directory.
Outputs: the campaign's own lines; exit 0 when both rows are caught, 1 when one escaped.

Run:     python3 probe_aecp_header.py --repo <copy> --work <dir>
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main() -> int:
    """Run the two header rows through the copy's campaign."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    tests = args.repo.resolve() / "sw/firmware/ctrl/test"
    if not (tests / "aecp_header_mutants.py").is_file():
        parser.error(f"{args.repo} is not a copy of the tree")
    sys.path.insert(0, str(tests))
    import aecp_header_mutants  # noqa: E402
    import aecp_mutants  # noqa: E402

    names = {row[0] for row in aecp_header_mutants.ROWS}
    aecp_mutants.DEFECTS = tuple(d for d in aecp_mutants.DEFECTS if d.name in names)
    if len(aecp_mutants.DEFECTS) != len(names):
        print(f"REFUSED: found {len(aecp_mutants.DEFECTS)} of {len(names)} header rows in the table")
        return 2
    aecp_mutants.controls = lambda: None
    return 1 if aecp_mutants.campaign(args.work.resolve(), jobs=8) else 0


if __name__ == "__main__":
    sys.exit(main())
