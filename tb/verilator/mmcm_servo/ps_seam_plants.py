#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Planted defects for the phase runner's seam bench (sim_ps_seam.cpp).

Each plant changes a copy of KL_mmcm_drp_servo.sv in one or a few places:
the phase runner itself, its reset synchroniser and busy crossing, or the
servo arms the runner meets (the repair's quiesce, its MMCM reset, its
relock wait and the status word). The bench is rebuilt against the copy,
and the plant is caught only when the bench fails EXACTLY the checks its
row lists, each once, every other clean check reports a pass once, and the
tally counts the clean run's checks and the row's failures. An extra failure,
a missing one, a missing result or a wrong tally refuses the plant, so a
plant cannot pass on collateral damage. The clean build must pass first.

Before any plant, the runner checks that rule on made-up logs, and that
every check the clean bench runs is listed by some plant, but for the
premises, which only say a stimulus landed where it was aimed. A plant that
does not compile, or one of whose anchors is not in the source exactly once,
is not caught. When a plant's failures change, the refusal prints the
missing and the extra checks, which are the edit its row needs.

Run with `make ps-seam-plants`, or `python3 ps_seam_plants.py --jobs N`.
"""

import argparse
import collections
import concurrent.futures
import os
import re
import signal
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
import mutant_stage  # noqa: E402

RTL = HERE / "../../../hdl/ieee1722/crf/KL_mmcm_drp_servo.sv"
BINARY = "Vps_seam"
PS1_RECORD = HERE / "ps_seam_ps1.txt"
TALLY = re.compile(r"phase runner seam: (\d+) checks, (\d+) failures")

#: the two checks every plant fails, for the edges it moves: PS1's record at
#: a PSCLK, and the digest of the whole run
DIGEST = "[PSSEAM] the digest over every edge is the one recorded before the move"


def ps1(mhz: int) -> str:
    """PS1's check of the recorded edges at one PSCLK."""
    return (f"[PS1] {mhz} MHz: every phase's sends, acknowledges, PSEN, PSDONE and busy edges "
            "are the recorded ones")


#: (name, [(anchor, replacement)], every check it must fail)
PLANTS = (
    ("a batch sent while the runner is busy is dropped",
     [("      if (ps_req_w) begin",
       "      if (ps_req_w && pstate_r == P_IDLE_S) begin")],
     (ps1(83),
      "[PS1] every phase: five PSEN, each one PSCLK wide, in the batches' directions",
      DIGEST)),
    ("busy falls with the batch's last PSEN",
     [("          ps_busy_ps_r <= 1'b1;",
       "          ps_busy_ps_r <= (ps_cnt_r > 14'd1);")],
     (ps1(83),
      ps1(197),
      ps1(200),
      "[PS1] at some phases the second batch is sent while the runner is busy, at others not (premise)",
      "[PS1] every phase: MCSRV_STAT busy covers each batch to its last PSDONE",
      "[PS2] a batch in the pending slot: both batches sent and acknowledged, the first unfinished, when "
      "the reset came (premise)",
      "[PS4] no clk_i edge holds the MMCM in reset with steps owed",
      "[PS4] the MMCM reset rose once, after the batch's last PSDONE",
      DIGEST)),
    ("one PSEN fewer per batch",
     [("            if (ps_cnt_r <= 14'd1) pstate_r <= P_IDLE_S;",
       "            if (ps_cnt_r <= 14'd2) pstate_r <= P_IDLE_S;")],
     (ps1(83),
      ps1(197),
      ps1(200),
      "[PS1] at some phases the second batch is sent while the runner is busy, at others not (premise)",
      "[PS1] every phase: MCSRV_STAT busy covers each batch to its last PSDONE",
      "[PS1] every phase: five PSEN, each one PSCLK wide, in the batches' directions",
      "[PS2] a batch in the handshake: a fresh batch after the reset runs whole",
      "[PS2] a batch in the pending slot: a fresh batch after the reset runs whole",
      "[PS2] mid-batch, rst_n three PSCLK edges before a PSEN: a fresh batch after the reset runs whole",
      "[PS2] mid-batch, rst_n two PSCLK edges before a PSEN: a fresh batch after the reset runs whole",
      "[PS3] PSDONE on the watchdog's last PSCLK: the batch finishes, all three steps",
      "[PS3] PSDONE on the watchdog's last PSCLK: tout + 1 PSCLKs after each PSEN (premise)",
      "[PS3] after the fault the runner still runs a batch whole",
      "[PS4] no clk_i edge holds the MMCM in reset with steps owed",
      "[PS4] the batch ran whole: 300 PSEN, each answered",
      DIGEST)),
    ("PSEN held a second PSCLK",
     [("      ps_en_o <= 1'b0;\n"
       "      if (ps_req_w) begin",
       "      ps_en_o <= ps_en_o && (pstate_r == P_WAIT_S)\n"
       "                 && (ps_wd_r == ($bits(ps_wd_r))'(PS_TOUT_CYC_P));\n"
       "      if (ps_req_w) begin")],
     (ps1(83),
      ps1(197),
      ps1(200),
      "[PS1] every phase: MCSRV_STAT busy covers each batch to its last PSDONE",
      "[PS1] every phase: five PSEN, each one PSCLK wide, in the batches' directions",
      "[PS1] every phase: no PSEN while a shift is in flight",
      "[PS2] a batch in the handshake: a fresh batch after the reset runs whole",
      "[PS2] a batch in the pending slot: a fresh batch after the reset runs whole",
      "[PS2] mid-batch, rst_n three PSCLK edges before a PSEN: a fresh batch after the reset runs whole",
      "[PS2] mid-batch, rst_n three PSCLK edges before a PSEN: an eight-step batch had run two steps (premise)",
      "[PS2] mid-batch, rst_n two PSCLK edges before a PSEN: a fresh batch after the reset runs whole",
      "[PS2] mid-batch, rst_n two PSCLK edges before a PSEN: an eight-step batch had run two steps (premise)",
      "[PS2] mid-batch, rst_n two PSCLK edges before a PSEN: that PSEN still comes, and no later one",
      "[PS3] PSDONE on the watchdog's last PSCLK: the batch finishes, all three steps",
      "[PS3] PSDONE on the watchdog's last PSCLK: tout + 1 PSCLKs after each PSEN (premise)",
      "[PS3] PSDONE one PSCLK later: the batch ends at its first step",
      "[PS3] after the fault the runner still runs a batch whole",
      "[PS4] the batch ran whole: 300 PSEN, each answered",
      DIGEST)),
    ("the step direction inverted",
     [("          ps_incdec_o <= ps_dir_r;",
       "          ps_incdec_o <= ~ps_dir_r;")],
     ("[PS1] every phase: five PSEN, each one PSCLK wide, in the batches' directions",
      DIGEST)),
    ("a step passes through IDLE before the next PSEN",
     [("              ps_cnt_r <= ps_cnt_r - 14'd1;\n"
       "              pstate_r <= P_EN_S;",
       "              pend_v_r <= 1'b1;\n"
       "              pend_r   <= {ps_dir_r, ps_cnt_r - 14'd1};\n"
       "              pstate_r <= P_IDLE_S;")],
     (ps1(83),
      ps1(197),
      ps1(200),
      "[PS1] every phase: each next PSEN of a batch comes on the PSCLK after its PSDONE",
      "[PS1] every phase: five PSEN, each one PSCLK wide, in the batches' directions",
      DIGEST)),
    ("the watchdog fires a PSCLK early",
     [("          end else if (ps_wd_r == '0) begin",
       "          end else if (ps_wd_r == ($bits(ps_wd_r))'(1)) begin")],
     ("[PS3] PSDONE on the watchdog's last PSCLK: no fault on any clk_i edge",
      "[PS3] PSDONE on the watchdog's last PSCLK: the batch finishes, all three steps",
      "[PS3] PSDONE on the watchdog's last PSCLK: tout + 1 PSCLKs after each PSEN (premise)",
      "[PS3] PSDONE one PSCLK later: MCSRV_STAT[7] rises on the second clk_i edge after the watchdog's PSCLK edge",
      "[PS3] PSDONE one PSCLK later: busy falls on the second clk_i edge after the runner idles",
      DIGEST)),
    ("the watchdog fires a PSCLK late",
     [("            ps_wd_r <= ps_wd_r - 1'b1;",
       "            ps_wd_r <= ps_wd_r - (ps_en_o ? 1'b0 : 1'b1);")],
     ("[PS3] MCSRV_STAT[7] reads the fault on every clk_i edge from its rise to the reset",
      "[PS3] PSDONE one PSCLK later: MCSRV_STAT[7] rises on the second clk_i edge after the watchdog's PSCLK edge",
      "[PS3] PSDONE one PSCLK later: busy falls on the second clk_i edge after the runner idles",
      "[PS3] PSDONE one PSCLK later: the batch ends at its first step",
      "[PS3] after the fault the runner still runs a batch whole",
      DIGEST)),
    ("the next batch clears the fault",
     [("          ps_busy_ps_r <= 1'b1;",
       "          ps_busy_ps_r <= 1'b1;\n"
       "          ps_fault_ps_r <= 1'b0;")],
     ("[PS3] MCSRV_STAT[7] reads the fault on every clk_i edge from its rise to the reset",
      DIGEST)),
    ("the batch goes on after a fault",
     [("            ps_fault_ps_r <= 1'b1;       //! sticky: PSDONE never came\n"
       "            pstate_r      <= P_IDLE_S;",
       "            ps_fault_ps_r <= 1'b1;       //! sticky: PSDONE never came\n"
       "            pstate_r      <= P_EN_S;")],
     ("[PS3] PSDONE one PSCLK later: busy falls on the second clk_i edge after the runner idles",
      "[PS3] PSDONE one PSCLK later: the batch ends at its first step",
      "[PS3] after the fault the runner still runs a batch whole",
      DIGEST)),
    ("the runner ignores its reset",
     [("    if (!psrst_n_w) begin\n"
       "      pstate_r <= P_IDLE_S;",
       "    if (1'b0) begin\n"
       "      pstate_r <= P_IDLE_S;")],
     ("[PS2] a batch in the handshake: no PSEN once the reset reached the runner",
      "[PS2] a batch in the pending slot: a fresh batch after the reset runs whole",
      "[PS2] a batch in the pending slot: busy and fault read 0 after the reset",
      "[PS2] a batch in the pending slot: no PSEN once the reset reached the runner",
      "[PS2] mid-batch, rst_n three PSCLK edges before a PSEN: a fresh batch after the reset runs whole",
      "[PS2] mid-batch, rst_n three PSCLK edges before a PSEN: busy and fault read 0 after the reset",
      "[PS2] mid-batch, rst_n three PSCLK edges before a PSEN: that PSEN and every later one never come",
      "[PS2] mid-batch, rst_n two PSCLK edges before a PSEN: a fresh batch after the reset runs whole",
      "[PS2] mid-batch, rst_n two PSCLK edges before a PSEN: busy and fault read 0 after the reset",
      "[PS2] mid-batch, rst_n two PSCLK edges before a PSEN: that PSEN still comes, and no later one",
      "[PS3] a reset clears the fault",
      DIGEST)),
    ("the pending slot survives a reset",
     [("      pend_v_r <= 1'b0; pend_r <= '0;",
       "      pend_r <= '0;")],
     ("[PS2] a batch in the pending slot: busy and fault read 0 after the reset",
      "[PS2] a batch in the pending slot: no PSEN once the reset reached the runner",
      DIGEST)),
    ("the PSCLK side never sees the reset",
     [("  wire        psrst_n_w = psrst_sync_r[1];",
       "  wire        psrst_n_w = 1'b1;")],
     ("[PS2] a batch in the handshake: busy and fault read 0 after the reset",
      "[PS2] a batch in the handshake: no PSEN once the reset reached the runner",
      "[PS2] a batch in the pending slot: a fresh batch after the reset runs whole",
      "[PS2] a batch in the pending slot: busy and fault read 0 after the reset",
      "[PS2] a batch in the pending slot: no PSEN once the reset reached the runner",
      "[PS2] mid-batch, rst_n three PSCLK edges before a PSEN: a fresh batch after the reset runs whole",
      "[PS2] mid-batch, rst_n three PSCLK edges before a PSEN: busy and fault read 0 after the reset",
      "[PS2] mid-batch, rst_n three PSCLK edges before a PSEN: that PSEN and every later one never come",
      "[PS2] mid-batch, rst_n two PSCLK edges before a PSEN: a fresh batch after the reset runs whole",
      "[PS2] mid-batch, rst_n two PSCLK edges before a PSEN: busy and fault read 0 after the reset",
      "[PS2] mid-batch, rst_n two PSCLK edges before a PSEN: that PSEN still comes, and no later one",
      "[PS3] a reset clears the fault",
      DIGEST)),
    ("the PSCLK side's reset synchroniser a stage shorter",
     [("  wire        psrst_n_w = psrst_sync_r[1];",
       "  wire        psrst_n_w = psrst_sync_r[0];")],
     ("[PS2] mid-batch, rst_n two PSCLK edges before a PSEN: that PSEN still comes, and no later one",
      DIGEST)),
    ("the PSCLK side's reset synchroniser a stage longer",
     [("  (* ASYNC_REG = \"TRUE\" *) logic [1:0] psrst_sync_r;\n"
       "  wire        psrst_n_w = psrst_sync_r[1];\n",
       "  (* ASYNC_REG = \"TRUE\" *) logic [2:0] psrst_sync_r;\n"
       "  wire        psrst_n_w = psrst_sync_r[2];\n"),
      ("    psrst_sync_r <= {psrst_sync_r[0], rst_n};",
       "    psrst_sync_r <= {psrst_sync_r[1:0], rst_n};")],
     ("[PS2] mid-batch, rst_n three PSCLK edges before a PSEN: that PSEN and every later one never come",
      DIGEST)),
    ("the request reaches the pending slot a PSCLK later",
     [("  always_ff @(posedge ps_clk_i) begin : ps_runner\n",
       "  logic        req_d_r;\n"
       "  logic [14:0] cmd_d_r;\n"
       "  always_ff @(posedge ps_clk_i) begin\n"
       "    req_d_r <= ps_req_w && psrst_n_w;\n"
       "    cmd_d_r <= ps_cmd_w;\n"
       "  end\n"
       "  always_ff @(posedge ps_clk_i) begin : ps_runner\n"),
      ("      if (ps_req_w) begin\n"
       "        pend_v_r <= 1'b1;\n"
       "        pend_r   <= ps_cmd_w;",
       "      if (req_d_r) begin\n"
       "        pend_v_r <= 1'b1;\n"
       "        pend_r   <= cmd_d_r;"),
      ("            pend_v_r <= ps_req_w;        //! consumed",
       "            pend_v_r <= req_d_r;        //! consumed")],
     (ps1(83),
      ps1(197),
      ps1(200),
      DIGEST)),
    ("busy rises only from the pending slot",
     [("          ps_busy_ps_r <= pend_v_r || ps_req_w;",
       "          ps_busy_ps_r <= pend_v_r;")],
     (ps1(83),
      DIGEST)),
    ("busy crosses into clk_i through one more flop",
     [("  wire ps_busy_s_w     = psbusy_sync_r[1];",
       "  logic psbusy_late_r;\n"
       "  always_ff @(posedge clk_i) psbusy_late_r <= psbusy_sync_r[1];\n"
       "  wire ps_busy_s_w     = psbusy_late_r;")],
     (ps1(83),
      ps1(197),
      ps1(200),
      "[PS3] PSDONE one PSCLK later: busy falls on the second clk_i edge after the runner idles",
      DIGEST)),
    ("a batch whose low count bits are zero is dropped",
     [("      if (ps_req_w) begin",
       "      if (ps_req_w && |ps_cmd_w[2:0]) begin")],
     ("[PS2] mid-batch, rst_n three PSCLK edges before a PSEN: an eight-step batch had run two steps (premise)",
      "[PS2] mid-batch, rst_n two PSCLK edges before a PSEN: an eight-step batch had run two steps (premise)",
      "[PS2] mid-batch, rst_n two PSCLK edges before a PSEN: that PSEN still comes, and no later one",
      DIGEST)),
    ("MCSRV_STAT[7] hides the fault while the runner is busy",
     [("                     ps_fault_s_w,                 //! [7]",
       "                     (ps_fault_s_w && !ps_busy_s_w), //! [7]")],
     ("[PS3] MCSRV_STAT[7] reads the fault on every clk_i edge from its rise to the reset",
      "[PS3] PSDONE one PSCLK later: MCSRV_STAT[7] rises on the second clk_i edge after the watchdog's PSCLK edge",
      DIGEST)),
    ("the repair's quiesce does not wait for the runner",
     [("        D_QUIESCE_S: if (!ps_busy_s_w && !hs_send_r) begin",
       "        D_QUIESCE_S: if (!hs_send_r) begin")],
     ("[PS4] no PSEN while the MMCM is held in reset",
      "[PS4] no clk_i edge holds the MMCM in reset with steps owed",
      "[PS4] the MMCM reset rose once, after the batch's last PSDONE",
      "[PS4] the batch ran whole: 300 PSEN, each answered",
      DIGEST)),
    ("the repair pulses the MMCM reset on its first quiesce clock",
     [("      if (state_r == REPAIR_S && dstate_r == D_QUIESCE_S)\n"
       "        repairing_r <= 1'b1;\n",
       "      if (state_r == REPAIR_S && dstate_r == D_QUIESCE_S)\n"
       "        repairing_r <= 1'b1;\n"
       "      if (dstate_r == D_QUIESCE_S && ps_busy_s_w) mmcm_rst_o <= !repairing_r;\n")],
     ("[PS4] no clk_i edge holds the MMCM in reset with steps owed",
      "[PS4] the MMCM reset rose once, after the batch's last PSDONE",
      DIGEST)),
    ("the relock wait loads one clock short",
     [("relock_r   <= ($bits(relock_r))'(RELOCK_TOUT_P);",
       "relock_r   <= ($bits(relock_r))'(RELOCK_TOUT_P - 1);")],
     ("[PS4] lock on the deadline's clock: ACQUIRE on edges D and D + 1, verified, no DRP fault",
      "[PS4] lock one clock late: FAULT on edges D and D + 1, with the DRP fault",
      DIGEST)),
    ("the relock deadline a clock early",
     [("          end else if (relock_r == '0) begin",
       "          end else if (relock_r == ($bits(relock_r))'(1)) begin")],
     ("[PS4] lock on the deadline's clock: ACQUIRE on edges D and D + 1, verified, no DRP fault",
      "[PS4] lock one clock late: FAULT on edges D and D + 1, with the DRP fault",
      DIGEST)),
    ("the relock wait takes the lock a flop early",
     [("          if (mmcm_locked_s_w) begin\n"
       "            verified_r  <= 1'b1;\n"
       "            ps_hold_r   <= 1'b0;",
       "          if (mmcm_locked_s_w || locked_sync_r[0]) begin\n"
       "            verified_r  <= 1'b1;\n"
       "            ps_hold_r   <= 1'b0;")],
     ("[PS4] lock on the deadline's clock: ACQUIRE on edges D and D + 1, verified, no DRP fault",
      "[PS4] lock one clock late: FAULT on edges D and D + 1, with the DRP fault",
      DIGEST)),
    ("a relock in time enters HOLDOVER for a clock before ACQUIRE",
     [("            dstate_r    <= D_IDLE_S;\n"
       "            state_r     <= ACQUIRE_S;",
       "            dstate_r    <= D_IDLE_S;\n"
       "            state_r     <= HOLDOVER_S;")],
     ("[PS4] lock on the deadline's clock: ACQUIRE on edges D and D + 1, verified, no DRP fault",
      DIGEST)),
    ("the relock wait's DRP fault set a clock after FAULT",
     [("            drp_fault_r <= 1'b1;\n"
       "            ps_hold_r   <= 1'b0;\n"
       "            dstate_r    <= D_IDLE_S;\n"
       "            state_r     <= FAULT_S;",
       "            ps_hold_r   <= 1'b0;\n"
       "            dstate_r    <= D_IDLE_S;\n"
       "            state_r     <= FAULT_S;"),
      ("      if (state_r == REPAIR_S && dstate_r == D_QUIESCE_S)\n"
       "        repairing_r <= 1'b1;\n",
       "      if (state_r == REPAIR_S && dstate_r == D_QUIESCE_S)\n"
       "        repairing_r <= 1'b1;\n"
       "      if (state_r == FAULT_S && dstate_r == D_IDLE_S && relock_r == '0 && !drp_fault_r)\n"
       "        drp_fault_r <= 1'b1;\n")],
     ("[PS4] lock one clock late: FAULT on edges D and D + 1, with the DRP fault",
      DIGEST)),
    ("the relock wait never takes the lock",
     [("          if (mmcm_locked_s_w) begin\n"
       "            verified_r  <= 1'b1;\n"
       "            ps_hold_r   <= 1'b0;",
       "          if (1'b0) begin\n"
       "            verified_r  <= 1'b1;\n"
       "            ps_hold_r   <= 1'b0;")],
     ("[PS4] lock on the deadline's clock: ACQUIRE on edges D and D + 1, verified, no DRP fault",
      "[PS4] the repair then completes: verified, ACQUIRE",
      DIGEST)),
)


def build_and_run(work: Path, tag: str, source: str) -> tuple[int, str] | None:
    """Build the bench against `source` and run it on PS1's record: its exit
    status and output, or None (the build's tail printed) when it did not
    compile."""
    rtl = work / f"{tag}.sv"
    rtl.write_text(source)
    mdir = work / f"obj_{tag}"
    build = ["make", "--no-print-directory", "-s", "-C", str(HERE), "ps-seam-build",
             f"SERVO_RTL={rtl}", f"PS_SEAM_MDIR={mdir}",
             f"VERILATOR={os.environ.get('VERILATOR', 'verilator')}"]
    made = subprocess.run(build, capture_output=True, text=True, check=False)
    if made.returncode or not (mdir / BINARY).is_file():
        print((made.stdout + made.stderr)[-1500:])
        return None
    ran = subprocess.run([str(mdir / BINARY), f"+ps1_expect={PS1_RECORD}"],
                         capture_output=True, text=True, check=False)
    return ran.returncode, ran.stdout + ran.stderr


def failed_checks(output: str) -> collections.Counter:
    """Each [FAIL] line's check, the text before its got/exp values, with
    how many times it failed."""
    return collections.Counter(line.split("[FAIL] ", 1)[1].rsplit(" got=", 1)[0]
                               for line in output.splitlines() if "[FAIL] " in line)


def ran_checks(output: str) -> list[str]:
    """The checks a run passed, by name."""
    return [line.split("[ ok ] ", 1)[1].rsplit(" = ", 1)[0] for line in output.splitlines()
            if "[ ok ] " in line]


def _missing_extra(want: collections.Counter, got: collections.Counter) -> str:
    """What `got` lacks of `want`, and what it has beyond it."""
    return f"missing {sorted((want - got).elements())}; extra {sorted((got - want).elements())}"


def refusal(rc: int, output: str, listed: tuple[str, ...], clean: tuple[str, ...]) -> str | None:
    """Why a planted run is not a catch of exactly `listed`, or None when it
    is: the run must report each of the clean run's checks `clean` once,
    passed or failed, fail exactly `listed`, and tally both counts."""
    tally = TALLY.search(output)
    if rc != 1 or tally is None:
        return f"exit {rc}, {'a' if tally else 'no'} tally: not a completed failing run"
    failed = failed_checks(output)
    reported = failed + collections.Counter(ran_checks(output))
    problems = []
    if reported != collections.Counter(clean):
        problems.append(f"not one result per clean check ({_missing_extra(collections.Counter(clean), reported)})")
    if (int(tally.group(1)), int(tally.group(2))) != (len(clean), len(listed)):
        problems.append(f"the tally reads {tally.group(1)} checks, {tally.group(2)} failures, "
                        f"not {len(clean)} and {len(listed)}")
    if failed != collections.Counter(listed):
        problems.append(f"the failures are not the listed ones ({_missing_extra(collections.Counter(listed), failed)})")
    return "; ".join(problems) or None


def _fake_run(passed: tuple[str, ...], failed: tuple[str, ...], tally: tuple[int, int]) -> str:
    """A bench output that passes `passed`, fails `failed`, and tallies
    `tally` as (checks, failures)."""
    lines = [f"  [ ok ] {name} = 1" for name in passed] + [f"  [FAIL] {name} got=1 exp=0" for name in failed]
    return "\n".join(lines + [f"KL_mmcm_drp_servo phase runner seam: {tally[0]} checks, {tally[1]} failures"])


def _rule_cases() -> tuple[tuple[str, int, str, bool], ...]:
    """Made-up runs of a three-check bench whose plant lists a and b: what
    each is, its exit status, its output, and whether it is a catch."""
    a, b, c = "[PS9] a", "[PS9] b", "[PS9] c"
    return (("the listed failures", 1, _fake_run((c,), (a, b), (3, 2)), True),
            ("an unrelated failure added", 1, _fake_run((), (a, b, c), (3, 3)), False),
            ("a listed failure missing", 1, _fake_run((b, c), (a,), (3, 1)), False),
            ("a failure twice", 1, _fake_run((c,), (a, b, a), (4, 3)), False),
            ("a tally whose failures disagree", 1, _fake_run((c,), (a, b), (3, 3)), False),
            ("a tally whose checks disagree", 1, _fake_run((c,), (a, b), (1, 2)), False),
            ("a passing result missing", 1, _fake_run((), (a, b), (3, 2)), False),
            ("a run that exits 0", 0, _fake_run((c,), (a, b), (3, 2)), False))


def rule_problems(clean: tuple[str, ...]) -> list[str]:
    """What the exact rule fails to refuse on made-up runs, the clean checks
    `clean` that no plant lists (premises aside), and the listed checks the
    clean bench does not run; empty when the plants and their rule are sound."""
    fake_clean = ("[PS9] a", "[PS9] b", "[PS9] c")
    problems = [f"the rule takes {what} wrongly" for what, rc, output, catch in _rule_cases()
                if (refusal(rc, output, ("[PS9] a", "[PS9] b"), fake_clean) is None) != catch]
    named = {check for plant in PLANTS for check in plant[2]}
    problems += [f"no plant lists the check {c!r}" for c in clean
                 if "(premise)" not in c and c not in named]
    problems += [f"a plant lists {c!r}, which the bench does not run" for c in sorted(named)
                 if c not in clean]
    return problems


def try_plant(work: Path, index: int, plant: tuple, source: str,
              clean: tuple[str, ...]) -> tuple[bool, str]:
    """Plant one defect and grade the bench against the clean run's checks
    `clean`: whether it was caught, and the line that says so."""
    name, edits, listed = plant
    for anchor, replacement in edits:
        if source.count(anchor) != 1:
            return False, f"[FAIL] {name}: an anchor is in the source {source.count(anchor)} times"
        source = source.replace(anchor, replacement)
    result = build_and_run(work, f"p{index}", source)
    if result is None:
        return False, f"[FAIL] {name}: did not compile, which proves nothing"
    why = refusal(*result, listed, clean)
    if why is not None:
        return False, f"[FAIL] {name}: not caught exactly ({why})"
    return True, f"[PASS] {name}: caught, exactly its {len(listed)} failure(s)"


def clean_checks(clean: tuple[int, str] | None) -> tuple[str, ...] | None:
    """The checks of a clean run that passed every one, each once, under a
    tally that counts them all; None when it did not."""
    if clean is None or clean[0] != 0:
        return None
    tally = TALLY.search(clean[1])
    ran = tuple(ran_checks(clean[1]))
    if tally is None or failed_checks(clean[1]) or len(set(ran)) != len(ran) \
            or (int(tally.group(1)), int(tally.group(2))) != (len(ran), 0):
        return None
    return ran


def main() -> int:
    """The rule and the clean bench must hold; then every plant must fail
    exactly its listed checks."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--jobs", type=int, default=4, help="plants built and run at once")
    jobs = max(1, parser.parse_args().jobs)

    def interrupted(_signum: int, _frame: object) -> None:
        """Unwind the temporary directory when the campaign is killed."""
        raise SystemExit(143)

    signal.signal(signal.SIGTERM, interrupted)
    source = RTL.read_text()
    with mutant_stage.directory("ps-seam-plants-") as directory:
        work = Path(directory)
        clean = clean_checks(build_and_run(work, "clean", source))
        if clean is None:
            print("[FAIL] the unchanged servo does not pass the bench: the plants prove nothing")
            return 1
        print("[PASS] the unchanged servo passes the bench", flush=True)
        problems = rule_problems(clean)
        for problem in problems:
            print(f"[FAIL] {problem}")
        if problems:
            return 1
        print("[PASS] the exact rule refuses an extra, a missing or a doubled failure, a missing "
              "result and a wrong tally, and every check is listed", flush=True)
        with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
            results = list(pool.map(lambda item: try_plant(work, item[0], item[1], source, clean),
                                    enumerate(PLANTS)))
    for _caught, line in results:
        print(line)
    caught = sum(ok for ok, _line in results)
    print(f"== ps_seam plants: {caught} of {len(PLANTS)} caught ==")
    return 0 if caught == len(PLANTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
