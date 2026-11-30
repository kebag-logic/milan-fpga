#!/usr/bin/env python3
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Reviewer mutation probes on the split firmware's #1032 paths (PR #1036), graded by the repository's own tests.

Each probe plants one defect into a fresh copy of sw/firmware/ctrl (the text must occur exactly once), then runs
plat_arms_run.py on that copy: the platform, boot, PHY, bus-map and RV32 arms, unchanged. A probe the arms leave
green SURVIVED: no test names the defect. The checkout itself is never written.

Usage: fw_mutants.py CHECKOUT WORK [--jobs N]
Writes WORK/<probe>/run.log and prints one line per probe: CAUGHT (an arm failed), SURVIVED (all passed) or
REFUSED (the anchor text was not found exactly once, or a build refused). Exit 0 always: the verdicts are data.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent

#: (name, file under sw/firmware/ctrl, text as the head holds it, planted text, what the defect breaks)
PROBES = (
    ("gen-mac100-constant-misnamed", "plat/ctrl_plat_gen.py",
     'MAC_100 = "milan_mac_100m"', 'MAC_100 = "milan_mac_100x"',
     "the split image's CTRL_PLAT_MAC_100 reads 0: 100BASE-TX is never advertised on the AX7101"),
    ("main-mac100-dropped", "plat/ctrl_plat_main.c",
     "CTRL_PLAT_LINK_STATUS, CTRL_PLAT_MAC_100}", "CTRL_PLAT_LINK_STATUS, 0u}",
     "the image's bus never states the 100 Mb/s MAC"),
    ("reason-training-one-receiver", "plat/ctrl_plat_phy.c",
     "(uint32_t)d[DUMP_GSTAT] & 0x3000u) != 0x3000u", "(uint32_t)d[DUMP_GSTAT] & 0x2000u) != 0x2000u",
     "TRAINING ignores the remote receiver status (10.12)"),
    ("dump-aner-misaddressed", "plat/ctrl_plat_phy.c",
     "CTRL_PLAT_PHY_ANLPAR, 6u, CTRL_PLAT_PHY_GCTRL", "CTRL_PLAT_PHY_ANLPAR, 7u, CTRL_PLAT_PHY_GCTRL",
     "the dump reads register 7 where SILENT/PAGES read ANER (6)"),
    ("readout-line-break-moved", "plat/ctrl_plat.c",
     "k == 7u || k + 1u == CTRL_PLAT_PHY_DUMP_REGS", "k == 8u || k + 1u == CTRL_PLAT_PHY_DUMP_REGS",
     "the readout's first register line ends one register late"),
)


def plant(checkout: Path, work: Path, probe: tuple[str, str, str, str, str]) -> str:
    """Plant one probe in a fresh copy and grade it; the verdict line."""
    name, rel, old, new, _why = probe
    root = work / name
    shutil.rmtree(root, ignore_errors=True)
    shutil.copytree(checkout / "sw/firmware/ctrl", root / "ctrl")
    target = root / "ctrl" / rel
    text = target.read_text(encoding="utf-8")
    if text.count(old) != 1:
        return f"REFUSED {name}: anchor occurs {text.count(old)} times in {rel}"
    target.write_text(text.replace(old, new), encoding="utf-8")
    run = subprocess.run([sys.executable, "-B", str(HERE / "plat_arms_run.py"), str(checkout), str(root / "ctrl"),
                          str(root / "out")], capture_output=True, text=True, check=False)
    (root / "run.log").write_text(run.stdout + run.stderr, encoding="utf-8")
    arms = [ln for ln in run.stdout.splitlines() if ln.startswith(("PASS ", "FAIL ", "REFUSED "))]
    if run.returncode == 2:
        return f"REFUSED {name}: {'; '.join(arms)}"
    return f"{'CAUGHT' if run.returncode else 'SURVIVED'} {name}: {'; '.join(arms)}"


def main() -> int:
    """Run every probe, N at a time."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("checkout", type=Path)
    parser.add_argument("work", type=Path)
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    checkout, work = args.checkout.resolve(), args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for line in pool.map(lambda p: plant(checkout, work, p), PROBES):
            print(line, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
