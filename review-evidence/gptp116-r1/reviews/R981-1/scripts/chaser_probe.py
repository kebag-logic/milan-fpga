#!/usr/bin/env python3
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Reviewer probe for FPGA-gPTP #116: may a chaser's EOF release the context?

What it does
    Copies an FPGA-gPTP source tree, patches the COPY's engine harness with
    one probe entry point (+chaser), builds it and runs it once. From
    mastership, with dispatch stalled behind a Pdelay response (as phase
    "hold the frozen Announce context under overload" does), it queues an
    owner Announce A, then a zero-gap chaser B, then, after a gap of
    `+gap=N` clocks (default 40) and while A is still queued, a third
    Announce D with another path. Dispatch is then released. It prints the
    commits, the engine drop count and A's committed path, and the verdict
    line "CHASER <PASS|FAIL> ...".

Why
    Since #116 the release countdown is armed by every captured frame, and
    the only term left in its arm condition is the frame's capture flag.
    A frame that started while the context was owned is not captured, so its
    EOF must not arm a release: if it did, D would be captured while A is
    still queued, overwrite A's frozen context and commit too. The shipping
    suite sends its chasers zero-gap and nothing after them while the owner
    waits, so it does not see such a release. This probe does.

Usage
    chaser_probe.py --src TREE --work DIR [--verilator V] [--gap N]
"""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

PROBE = r'''
  // ---- reviewer probe (#116 chaser release); not a shipping phase -------
  bool probe_chaser() {
    const char *cp = Verilated::commandArgsPlusMatch("chaser");
    if (!cp || !cp[0]) return false;
    const char *gp = Verilated::commandArgsPlusMatch("gap=");
    const int gap = (gp && gp[0]) ? atoi(gp + 5) : 40;
    const uint64_t A1 = 0x00E100FFFE000011ull, A2 = 0x00E100FFFE000022ull;
    const uint64_t D1 = 0x00E400FFFE000044ull;
    const uint16_t evd0 = dut->dbg_ev_drop_o;
    dut->tx_ready_i = 0;
    Frame q = ptp(0x2, 0x6C6C, 0, 0x0000, 20, PEER_CID);
    q.u64(0); q.u16(0); q.ts(0); q.b.resize(68);
    send_frame(q.b, phc() + 100);
    run(2000);   // the response serializer holds dispatch
    enqueue_announce(0x7C7C, 100, GMID, 3, PEER_CID,
                     {GMID, A1, A2, PEER_CID}, phc() + 200);       // owner A
    enqueue_announce(0x7C7C, 200, WORSE_GM, 1, WORSE_SRC,
                     {WORSE_GM, PATH_B1}, phc() + 300);            // chaser B
    run(static_cast<uint64_t>(gap));
    enqueue_announce(0x7C7D, 100, GMID, 2, PEER_CID,
                     {GMID, D1, PEER_CID}, phc() + 400);           // late D
    const size_t c0 = commit_snaps.size();
    dut->tx_ready_i = 1;
    run(30000);
    const size_t commits = commit_snaps.size() - c0;
    const int drops = static_cast<uint16_t>(dut->dbg_ev_drop_o - evd0);
    uint64_t t1 = 0; unsigned cnt = 0;
    if (commits >= 1) { t1 = commit_snaps[c0].tail[0];
                        cnt = commit_snaps[c0].count; }
    //! the verdict: A alone commits and both B and D are counted drops.
    //! A's published path is printed for reference only: from this
    //! starting state it is not the overload phase's, so not judged.
    const bool ok = commits == 1 && drops == 2;
    printf("CHASER %s gap=%d commits=%zu ev_drops=%d A_count=%u "
           "A_tail1=%016llx (want commits=1 ev_drops=2; A1 is "
           "%016llx)\n", ok ? "PASS" : "FAIL", gap, commits, drops,
           cnt, static_cast<unsigned long long>(t1),
           static_cast<unsigned long long>(A1));
    return true;
  }
'''

CALL = "    adopt_after_an_announce_cut_at_its_priority_word();\n"
MARK = "  // ---- 8q: #116"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--src", type=Path, required=True)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--verilator", default="verilator")
    ap.add_argument("--gap", type=int, default=40)
    a = ap.parse_args()
    work = a.work.resolve()
    if work.exists():
        shutil.rmtree(work)
    shutil.copytree(a.src.resolve(), work,
                    ignore=shutil.ignore_patterns(".git", "obj_dir"))
    eng = work / "tb/verilator/engine"
    h = eng / "sim_main.cpp"
    text = h.read_text()
    for needle in (CALL, MARK):
        if text.count(needle) != 1:
            sys.exit(f"probe anchor not unique: {needle!r}")
    text = text.replace(CALL, "    if (probe_chaser()) { return; }\n" + CALL)
    h.write_text(text.replace(MARK, PROBE + MARK))
    rtl = "../../../hdl"
    srcs = [f"{rtl}/{f}" for f in (
        "ucpu/gptp_ucpu_pkg.sv", "ucpu/KL_gptp_ucpu.sv",
        "wire/KL_gptp_rx_parser.sv", "wire/KL_gptp_tx_slot.sv",
        "common/KL_gptp_timer.sv", "top/KL_gptp_engine.sv")]
    subprocess.run([a.verilator, "--cc", "--exe", "--build", "-j", "8",
                    "--top-module", "KL_gptp_engine", "-Wno-fatal",
                    "-Wno-lint", "-Wno-style",
                    '-GUCODE_HEX_P="gptp_ucode.hex"', "-GCLK_HZ_P=2000000",
                    "-CFLAGS", f"-std=c++17 -O2 -I{eng}", *srcs,
                    "sim_main.cpp", "-o", "Vchaser"],
                   cwd=eng, check=True, stdout=subprocess.DEVNULL)
    r = subprocess.run(["./obj_dir/Vchaser", "+chaser", f"+gap={a.gap}"],
                       cwd=eng, capture_output=True, text=True, timeout=900)
    lines = [ln for ln in r.stdout.splitlines() if ln.startswith("CHASER ")]
    print(lines[0] if lines else f"CHASER ERROR rc={r.returncode}")
    return 0 if lines and " PASS " in lines[0] else 1


if __name__ == "__main__":
    sys.exit(main())
