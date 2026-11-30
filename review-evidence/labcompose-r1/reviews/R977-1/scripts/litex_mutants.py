#!/usr/bin/env python3
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Reviewer mutation probes on the AX7101 GMII/MII stage and its mode change (sw/litex/milan_gmii_mii.py, #1032).

Each probe plants one defect into a copy of milan_gmii_mii.py placed beside an unchanged copy of
test_milan_gmii_mii.py in WORK/<probe>/, and runs that test under the LiteX path (litex_python.sh). A probe the
test leaves at RESULT: PASS SURVIVED. The checkout itself is never written.

Usage: litex_mutants.py CHECKOUT WORK
Prints one line per probe: CAUGHT (and the failing checks), SURVIVED, or REFUSED (anchor not found exactly once).
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

#: (name, text as the head holds it, planted text, what the defect breaks)
PROBES = (
    ("link-gated-on-count-only",
     "self.link_up_o.eq(link_up & (count == 0) & (want == self.mii)),",
     "self.link_up_o.eq(link_up & (count == 0)),",
     "the datapath sees a link at the new speed for the cycle before the change starts"),
    ("mii-nibble-phase-free-running",
     "If(mii & sink.valid, high.eq(~high)).Else(high.eq(0)),",
     "If(mii, high.eq(~high)),",
     "the first octet of a frame can start on its high nibble"),
)


def main() -> int:
    """Run every probe."""
    checkout, work = (Path(a).resolve() for a in sys.argv[1:3])
    litex = checkout / "sw/litex"
    for name, old, new, _why in PROBES:
        root = work / name
        shutil.rmtree(root, ignore_errors=True)
        root.mkdir(parents=True)
        source = (litex / "milan_gmii_mii.py").read_text(encoding="utf-8")
        if source.count(old) != 1:
            print(f"REFUSED {name}: anchor occurs {source.count(old)} times")
            continue
        (root / "milan_gmii_mii.py").write_text(source.replace(old, new), encoding="utf-8")
        shutil.copy(litex / "test_milan_gmii_mii.py", root / "test_milan_gmii_mii.py")
        run = subprocess.run([str(HERE / "litex_python.sh"), str(root / "test_milan_gmii_mii.py")],
                             capture_output=True, text=True, check=False, cwd=root)
        (root / "run.log").write_text(run.stdout + run.stderr, encoding="utf-8")
        fails = [ln for ln in run.stdout.splitlines() if ln.startswith("[FAIL]")]
        verdict = "SURVIVED" if "RESULT: PASS" in run.stdout and run.returncode == 0 else "CAUGHT"
        print(f"{verdict} {name}: rc={run.returncode} {'; '.join(fails)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
