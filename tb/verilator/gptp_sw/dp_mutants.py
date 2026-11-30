#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""dp_mutants.py - planted defects of the second interface that the two-interface closed loop on the product
datapath (make dp) must see (#962 round 2; docs/design/SECOND_MAC.md, design (a)).

Each defect replaces one exact text, in a scratch copy of an RTL file (swapped into the closure by the Makefile's
DP_EXCLUDE/DP_EXTRA) or of the firmware tree (the Makefile's FW), builds the bench on it and runs `slave`; the run
must print a [FAIL] line carrying the named words. A text not found once, a run that passes, or a failure only
elsewhere fails the campaign; the unplanted build must pass `slave` first.

    python3 -B dp_mutants.py [--build-dir DIR] [--jobs N]

Exit 0 = every defect caught by its named check; 1 = one or more not; 2 = the unplanted build failed `slave`.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FW = ROOT / "sw/firmware/ctrl"
REL = "../../.."   # the Makefile's $(ROOT), as its closure entries are spelled

#: (name, the file (repository-relative; under sw/firmware/ctrl a firmware defect), old text, new text, the words
#: its failing check must carry)
MUTANTS = (
    ("if1-phc-on-if0-csr", "hdl/milan/milan_datapath.sv", ".ptp_adj_i (ptp1_adj_w),", ".ptp_adj_i (eff_ptp_adj_w),",
     "SLAVE if1 the PHC is within 100 ns of its grandmaster"),
    ("ptp1-adj-write-lost", "hdl/common/csr/milan_csr.sv", "A_PTP1_ADJ:  if (PTP1_P) ptp1_adj  <= s_axi_wdata;",
     "A_PTP1_ADJ:  if (PTP1_P) ptp1_twlo <= s_axi_wdata;", "SLAVE if1 the PHC is within 100 ns of its grandmaster"),
    ("hal-stride-wrong", "sw/firmware/ctrl/plat/ctrl_plat_csr.h", "#define CTRL_PLAT_CSR_PTP_STRIDE  0x60u",
     "#define CTRL_PLAT_CSR_PTP_STRIDE  0x40u", "SLAVE if1 the PHC is within 100 ns of its grandmaster"),
    ("if1-ingress-unstamped", "hdl/milan/KL_ctrl_if.sv", ".rx_stamp_i (rx_stamp_w), .rx_event_i (rx_event_w),",
     ".rx_stamp_i (rx_stamp_w), .rx_event_i (1'b0),", "every event message reached its port with its stamp"),
)
BASELINE = ("baseline", None, "", "", "")


def run(argv: list[str], cwd: Path) -> subprocess.CompletedProcess:
    """One build or run step, its whole output kept."""
    return subprocess.run(argv, cwd=cwd, capture_output=True, text=True, check=False)


def one(work: Path, mutant: tuple) -> tuple[str, bool, str]:
    """One arm under work/<name>: the unplanted build must pass `slave`; a planted one must fail it with its
    needle's words. Returns the name, whether it did, and the line that says so."""
    name, path, old, new, needle = mutant
    d = work / name
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    make = ["make", "-s", f"VERILATOR={os.environ.get('VERILATOR', 'verilator')}", f"MDIR={d / 'fw_obj'}",
            f"DPMDIR={d / 'obj'}"]
    if path is not None:
        if path.startswith("sw/firmware/ctrl/"):
            fw = d / "ctrl"
            shutil.copytree(FW, fw, ignore=shutil.ignore_patterns("test", "*.o"))
            src = fw / path.removeprefix("sw/firmware/ctrl/")
            make.append(f"FW={fw}")
        else:
            src = d / Path(path).name
            shutil.copyfile(ROOT / path, src)
            make += [f"DP_EXCLUDE={REL}/{path}", f"DP_EXTRA={src}"]
        text = src.read_text()
        if text.count(old) != 1:
            return name, False, f"REFUSED: its text is in {path} {text.count(old)} times, not once"
        src.write_text(text.replace(old, new))
    r = run(make + ["dp"], HERE)
    if r.returncode != 0:
        return name, False, "BUILD FAILED:\n" + (r.stdout + r.stderr)[-1200:]
    r = run([str(d / "obj" / "Vtb_gptp_sw"), "slave"], HERE)
    log = r.stdout + r.stderr
    (d / "slave.log").write_text(log)
    if path is None:
        return name, r.returncode == 0 and "RESULT: PASS" in log, log
    if r.returncode == 0:
        return name, False, "SURVIVED: the run passed"
    fails = [ln for ln in log.splitlines() if "[FAIL]" in ln]
    hit = [ln for ln in fails if needle in ln]
    if not hit:
        return name, False, "MISSED: failed, not with its words:\n" + "\n".join(fails[:5])
    return name, True, "KILLED: " + hit[0].strip()


def main() -> int:
    """The baseline and every planted defect in parallel; a failed baseline, a survivor, a miss or a refusal fails
    the campaign."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--build-dir", type=Path)
    ap.add_argument("--jobs", type=int, default=4)
    args = ap.parse_args()
    work = args.build_dir or Path(tempfile.mkdtemp(prefix="gptp-sw-dp-mutants-"))
    # the baseline runs beside the planted arms (each run is long); no arm counts unless it passes
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        res = list(pool.map(lambda m: one(work, m), (BASELINE, *MUTANTS)))
    name, ok, log = res.pop(0)
    print(f"baseline: {'PASS' if ok else 'FAIL'}", flush=True)
    if not ok:
        print(log[-2000:])
        return 2
    failed = 0
    for name, ok, log in res:
        print(f"  {'ok  ' if ok else 'FAIL'} {name}: {log.splitlines()[0] if log else ''}")
        if not ok:
            failed += 1
            print("\n".join("      " + ln for ln in log.splitlines()[1:8]))
    print(f"== the second interface on the product datapath, planted defects: checks: {len(MUTANTS)}   "
          f"failures: {failed} ==")
    print(f"RESULT: {'FAIL' if failed else 'PASS'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
