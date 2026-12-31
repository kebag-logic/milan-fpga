#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The arm counter every refactoring-proof self-test shares, and the command that runs them all.

Why this exists. Each tool of the refactoring proof kit
(docs/testing/REFACTOR_PROOFS.md) has a self-test whose arms plant a defect and require the tool to refuse it.
They report the same way, so one reader can tell a pass from a skip at a
glance: one line per arm, then `<tool> self-test: N/M arms passed`, with
`SKIP` arms counted apart. An arm that needs a tool which is not installed is
a SKIP, never a pass, and `--require-tools` turns every SKIP into a failure.

Usage:

    python3 scripts/proof_selftest.py                  # every kit self-test
    python3 scripts/proof_selftest.py --require-tools  # and refuse any SKIP

Exit 0 = every arm of every self-test passed (SKIPs allowed unless
--require-tools); 1 = an arm failed.
"""

from __future__ import annotations

import argparse
import importlib
import shutil
import sys
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

#: The kit's self-tests, each a module with selftest(require_tools) -> exit status.
SELFTESTS = ("probe_paths", "output_digest", "compare_counts", "compare_cells", "region_coverage", "hdl_size_ratchet",
             "comment_change", "signal_rename")


class Arms:
    """Counts the arms of one self-test and prints the shared summary shape."""

    def __init__(self, tool: str, require_tools: bool = False) -> None:
        self.tool = tool
        self.require_tools = require_tools
        self.passed = 0
        self.failed = 0
        self.skipped = 0

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        """Record one arm; print it when it fails, or always with its detail."""
        if ok:
            self.passed += 1
            print(f"  [ ok ] {name}")
        else:
            self.failed += 1
            print(f"  [FAIL] {name}" + (f": {detail}" if detail else ""))
        return ok

    def needs(self, name: str, *tools: str) -> bool:
        """True when every tool is on PATH; otherwise record a SKIP (or a failure
        under --require-tools) for the arm and return False."""
        missing = [tool for tool in tools if shutil.which(tool) is None]
        if not missing:
            return True
        if self.require_tools:
            self.check(name, False, f"{', '.join(missing)} not on PATH")
        else:
            self.skipped += 1
            print(f"  [SKIP] {name}: {', '.join(missing)} not on PATH")
        return False

    def report(self) -> int:
        """Print the summary line; 0 when no arm failed."""
        total = self.passed + self.failed
        skips = f", {self.skipped} skipped" if self.skipped else ""
        print(f"{self.tool} self-test: {self.passed}/{total} arms passed{skips}")
        return 0 if self.failed == 0 else 1


def run_kept(name: str, selftest: Callable[[bool], int], require_tools: bool) -> int:
    """One self-test's exit status, and 1 when it leaves the process's output redirected.

    Every line after such a self-test would be lost, its own failures too, with an exit status that says nothing of
    it (#1248). The output is put back first, so that the log goes on."""
    output = sys.stdout
    status = selftest(require_tools)
    if sys.stdout is output:
        return status
    sys.stdout = output
    print(f"  [FAIL] {name} left the output redirected: lines of this log are missing")
    return max(status, 1)


def main() -> int:
    """Run every kit self-test; the worst exit status."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--require-tools", action="store_true", help="count a skipped arm as a failure")
    args = parser.parse_args()
    worst = 0
    for name in SELFTESTS:
        print(f"== {name}")
        worst = max(worst, run_kept(name, importlib.import_module(name).selftest, args.require_tools))
    print("proof kit self-tests: " + ("PASS" if worst == 0 else "FAIL"))
    return worst


if __name__ == "__main__":
    sys.exit(main())
