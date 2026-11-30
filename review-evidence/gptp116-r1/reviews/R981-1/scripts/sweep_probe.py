#!/usr/bin/env python3
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Reviewer probe for FPGA-gPTP #116: the Announce cut-length sweep.

What it does
    Copies an FPGA-gPTP source tree, patches the COPY's engine harness
    (tb/verilator/engine/sim_main.cpp) with one probe entry point, builds it
    with signal visibility so the probe can read the engine's
    `ann_ctx_busy_r` directly, and runs one simulation per cut length and
    mode. The source tree itself is never written.

Why
    The issue's claim is that on the base RTL exactly the 67- and 68-octet
    cuts of an Announce leave the Announce context reserved, and that with
    the fix no cut length does. The committed phase 8q covers 67 and 68 only;
    this sweep covers every cut length 1..89 of the 90-octet Announce the
    harness builds, in three orders:
      gap    cut copy, idle gap, then the better master's whole Announce
      zg     cut copy, then the whole Announce with zero gap, then (if the
             zero-gap one was refused) a second whole Announce after a gap
      after  a whole Announce adopted and degraded first, then the cut copy,
             then the whole Announce again

Each run prints one line:
    SWEEP <mode> <len> busy_after=<0|1> peak=<0|1> adopt1=<0|1> adopt2=<0|1>
          evdrop=<delta> rxdrop=<delta>
busy_after is ann_ctx_busy_r after the cut copy and 6000 service cycles.

Usage
    sweep_probe.py --src TREE --work DIR --out FILE [--jobs N] [--lens 1-89]
"""
import argparse
import concurrent.futures as cf
import os
import shutil
import subprocess
import sys
from pathlib import Path

#: the probe method, inserted before phase 8q in the copy's harness
PROBE = r'''
  // ---- reviewer probe (#116 sweep); never part of a shipping pass -------
  bool busy() { return dut->rootp->KL_gptp_engine__DOT__ann_ctx_busy_r; }
  bool probe_cut() {
    const char *lp = Verilated::commandArgsPlusMatch("cut=");
    if (!lp || !lp[0]) return false;
    const size_t len = static_cast<size_t>(atoi(lp + 5));
    const char *mp = Verilated::commandArgsPlusMatch("mode=");
    const char *mode = (mp && mp[0]) ? mp + 6 : "gap";
    const uint64_t GM = 0x00F9F9FFFE000001ull;
    const uint64_t rx = 9100000;
    const uint16_t e0 = dut->dbg_ev_drop_o, d0 = dut->dbg_rx_drop_o;
    int adopt1 = -1, adopt2 = -1, peak = 0, after = 0;
    if (mode[0] == 'a') {             // "after": a whole one first
      adopt_control("probe pre", 70, GM, 0, GM, {GM}, rx);
    }
    Frame cut = announce_frame(60, 1, GM, 0, GM, {GM});
    cut.b.resize(len);
    if (mode[0] == 'z') {             // zero gap: whole right behind the cut
      Frame whole = announce_frame(61, 1, GM, 0, GM, {GM});
      send_frame(cut.b, rx);
      send_frame(whole.b, rx + 50000);
      run_svc(6000);
      adopt1 = dut->pub_gm_id_o == GM;
      if (!adopt1) {
        send_announce(62, 1, GM, 0, GM, {GM}, rx + 100000);
        adopt2 = dut->pub_gm_id_o == GM;
      }
      after = busy();
    } else {
      send_frame(cut.b, rx);
      for (int k = 0; k < 8; k++) { tick(); peak |= busy(); }
      run_svc(6000);
      after = busy();
      send_announce(61, 1, GM, 0, GM, {GM}, rx + 100000);
      adopt1 = dut->pub_gm_id_o == GM;
    }
    printf("SWEEP %s %zu busy_after=%d peak=%d adopt1=%d adopt2=%d "
           "evdrop=%d rxdrop=%d\n", mode, len, after, peak, adopt1, adopt2,
           static_cast<int>(static_cast<uint16_t>(dut->dbg_ev_drop_o - e0)),
           static_cast<int>(static_cast<uint16_t>(dut->dbg_rx_drop_o - d0)));
    return true;
  }
'''

CALL = "    adopt_after_an_announce_cut_at_its_priority_word();\n"
MARK = "  // ---- 8q: #116"
INC = '#include "VKL_gptp_engine.h"\n'


def patch(harness: Path) -> None:
    """Insert the probe, its root header and its early exit."""
    text = harness.read_text()
    for needle in (CALL, MARK, INC):
        if text.count(needle) != 1:
            sys.exit(f"probe anchor not unique in {harness}: {needle!r}")
    text = text.replace(INC, INC + '#include "VKL_gptp_engine___024root.h"\n')
    text = text.replace(CALL, "    if (probe_cut()) { return; }\n" + CALL)
    text = text.replace(MARK, PROBE + MARK)
    harness.write_text(text)


def build(src: Path, work: Path, verilator: str) -> Path:
    """Copy `src`, patch the copy and build the probe model in it."""
    if work.exists():
        shutil.rmtree(work)
    shutil.copytree(src, work, ignore=shutil.ignore_patterns(".git",
                                                             "obj_dir"))
    eng = work / "tb/verilator/engine"
    patch(eng / "sim_main.cpp")
    rtl = "../../../hdl"
    srcs = [f"{rtl}/ucpu/gptp_ucpu_pkg.sv", f"{rtl}/ucpu/KL_gptp_ucpu.sv",
            f"{rtl}/wire/KL_gptp_rx_parser.sv", f"{rtl}/wire/KL_gptp_tx_slot.sv",
            f"{rtl}/common/KL_gptp_timer.sv", f"{rtl}/top/KL_gptp_engine.sv"]
    cmd = [verilator, "--cc", "--exe", "--build", "-j", "8",
           "--top-module", "KL_gptp_engine", "--public-flat-rw",
           "-Wno-fatal", "-Wno-lint", "-Wno-style",
           '-GUCODE_HEX_P="gptp_ucode.hex"', "-GCLK_HZ_P=2000000",
           "-CFLAGS", f"-std=c++17 -O2 -I{eng}", *srcs, "sim_main.cpp",
           "-o", "Vprobe"]
    subprocess.run(cmd, cwd=eng, check=True, stdout=subprocess.DEVNULL)
    return eng


def one(eng: Path, mode: str, n: int) -> str:
    """Run one cut length in one mode; return its SWEEP line or an error."""
    r = subprocess.run(["./obj_dir/Vprobe", f"+cut={n}", f"+mode={mode}"],
                       cwd=eng, capture_output=True, text=True, timeout=900)
    lines = [ln for ln in r.stdout.splitlines() if ln.startswith("SWEEP ")]
    return lines[0] if lines else f"SWEEP {mode} {n} ERROR rc={r.returncode}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--src", type=Path, required=True)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--lens", default="1-89")
    ap.add_argument("--modes", default="gap,zg,after")
    ap.add_argument("--verilator", default="verilator")
    a = ap.parse_args()
    lo, hi = (int(x) for x in a.lens.split("-"))
    eng = build(a.src.resolve(), a.work.resolve(), a.verilator)
    jobs = [(m, n) for m in a.modes.split(",") for n in range(lo, hi + 1)]
    with cf.ThreadPoolExecutor(max_workers=a.jobs) as ex:
        out = list(ex.map(lambda j: one(eng, *j), jobs))
    a.out.write_text("\n".join(out) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
