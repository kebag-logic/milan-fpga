#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Plant defects in the servo's use of the audio clock's division (#1192) and in the end of a repair (#1198, #1227).

The harnesses must name each one.

Every plant is one edit of a copy of KL_mmcm_drp_servo.sv, built with this directory's own recipe for one harness
and one division. A build that fails is no kill: the harness must run and print the named check as failed.
"""
from __future__ import annotations

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
import mutant_stage  # noqa: E402

RTL = HERE / "../../../hdl/ieee1722/crf/KL_mmcm_drp_servo.sv"
#: name, the harness and division that must refuse it, the servo's text, the planted text, the check that must fail
PLANTS = (
    ("words_of_43_on_44", "repair-44", "clkreg1_of(CLKOUT0_DIV_P)", "clkreg1_of(43)", "[AR2] no mismatch"),
    ("edge_always_set", "repair-44", "1'(division % 2)", "1'b1", "[AR2] no mismatch"),
    ("edge_never_set", "repair-43", "1'(division % 2)", "1'b0", "[AR2] no mismatch"),
    ("odd_period_on_the_high_half", "repair-43", "6'(division / 2), 6'(division - division / 2)",
     "6'(division - division / 2), 6'(division / 2)", "[AR1]   HIGH_TIME[11:6]"),
    ("static_phase_overwritten", "repair-43", "CFG_C0R1_MASK_P  = 16'h0FFF", "CFG_C0R1_MASK_P  = 16'hEFFF",
     "[AR1] w1 data = RMW"),
    ("fine_phase_shift_compared", "repair-43", "CFG_C0R2_MASK_P  = 16'h00C0", "CFG_C0R2_MASK_P  = 16'h7FFF",
     "[AR2] no mismatch"),
    ("fine_phase_shift_overwritten", "repair-44", "CFG_C0R2_MASK_P  = 16'h00C0", "CFG_C0R2_MASK_P  = 16'h7FFF",
     "[AR4] no step is lost to a cleared MX"),
    ("low_time_half_compared", "repair-43", "CFG_C0R1_MASK_P  = 16'h0FFF", "CFG_C0R1_MASK_P  = 16'h0FFE",
     "[AR5] bits of 0x08 flagged"),
    ("static_phase_half_overwritten", "repair-44", "CFG_C0R1_MASK_P  = 16'h0FFF", "CFG_C0R1_MASK_P  = 16'hCFFF",
     "[AR1] w1 data = RMW"),
    ("fraction_and_delay_overwritten", "repair-44", "CFG_C0R2_MASK_P  = 16'h00C0", "CFG_C0R2_MASK_P  = 16'h7CFF",
     "[AR1] w2 data = RMW"),
    ("fine_phase_shift_forced_on", "repair-43",
     "? C0R2_C          : C0R1_C;\n  wire [15:0] exp_mask_w = rd_second_r ? CFG_C0R2_MASK_P",
     "? C0R2_C | 16'h0100 : C0R1_C;\n  wire [15:0] exp_mask_w = rd_second_r ? 16'h03C0",
     "[AR5] bits of 0x09 flagged"),
    ("relock_not_awaited", "repair-44", "(dstate_r == D_RELOCK_S) ? mmcm_locked_s_w :",
     "(dstate_r == D_RELOCK_S) ? 1'b1 :",
     "[AR1] never ACQUIRE before the relock"),
    ("repair_stopped_by_a_deselection", "repair-43", "        VERIFY_S, REPAIR_S: ;\n",
     "        VERIFY_S, REPAIR_S: if (!servo_sel_w) begin\n          mmcm_rst_o <= 1'b0;\n"
     "          dstate_r <= D_IDLE_S;\n          state_r <= IDLE_S;\n        end\n",
     "[AR6] words left half repaired"),
    ("repair_begun_after_the_deselection", "repair-44",
     "if (!servo_sel_w) begin        //! no repair", "if (1'b0) begin  //!",
     "[AR6] repairs begun after a deselection"),
    ("wrong_divider_steered_after_one_clock", "repair-43",
     "state_r     <= IDLE_S;\n            end else if (auto_repair_i)",
     "state_r     <= ACQUIRE_S;\n            end else if (auto_repair_i)", "[AR6] selected again"),
    ("fault_kept_without_a_source", "repair-44",
     "          mmcm_rst_o <= 1'b0;\n          if (!servo_sel_w && dstate_r != D_GAVE_UP_S) state_r <= IDLE_S;\n",
     "          mmcm_rst_o <= 1'b0;\n", "[AR7] IDLE at the end"),
    ("alarm_kept_in_idle", "repair-43", "mismatch_r <= 1'b0; drp_fault_r <= 1'b0;\n          mmcm_rst_o",
     "mismatch_r <= 1'b0;\n          mmcm_rst_o", "[AR7] status[8] cleared in IDLE"),
    ("read_waits_for_ever", "repair-43", "inside {D_RD_WAIT_S, D_PWR_WAIT_S,", "inside {D_PWR_WAIT_S,",
     "[AR8] access 1: FAULT within the limit"),
    ("power_write_waits_for_ever", "repair-44", "inside {D_RD_WAIT_S, D_PWR_WAIT_S,", "inside {D_RD_WAIT_S,",
     "[AR8] access 3: FAULT within the limit"),
    ("write_waits_for_ever", "repair-43", "D_WR_WAIT_S, D_RELOCK_S};", "D_RELOCK_S};",
     "[AR8] access 5: FAULT within the limit"),
    ("drp_wait_as_long_as_the_relock", "repair-44", "DRP_TOUT_CYC_P   = 1024", "DRP_TOUT_CYC_P   = 20000",
     "[AR8] access 1: FAULT within the limit"),
    ("limit_without_an_alarm", "repair-43", "          drp_fault_r <= 1'b1;\n", "", "[AR8] access 1: status[8] set"),
    ("reset_kept_in_fault", "repair-44",
     "          mmcm_rst_o <= 1'b0;\n          if (!servo_sel_w && dstate_r", "          if (!servo_sel_w && dstate_r",
     "[AR8] access 3: MMCM out of reset and locked"),
    ("open_access_forgotten_without_a_source", "repair-43", " && dstate_r != D_GAVE_UP_S", "",
     "[AR9] accesses begun in an open one"),
    ("open_access_forgotten_at_the_limit", "repair-44", "(dstate_r == D_RELOCK_S) ? D_IDLE_S : D_GAVE_UP_S;",
     "D_IDLE_S;", "[AR8] access 1: FAULT stays, no source and a new one"),
    ("failed_relock_kept_until_a_reset", "repair-43", "(dstate_r == D_RELOCK_S) ? D_IDLE_S : D_GAVE_UP_S;",
     "D_GAVE_UP_S;", "[AR7] IDLE at the end"),
    ("gain_of_43_on_44", "gain-44", "(56 * TICK_CYC_P * CLKOUT0_DIV_P + 500_000)", "(56 * TICK_CYC_P * 43 + 500_000)",
     "[G1] steps per ns, rounded"),
    ("gain_of_43_at_the_multiplier", "gain-44", "32'(u_cmd_r) * 32'(GAIN_NUM_P)", "32'(u_cmd_r) * 32'(59)",
     "[G2] steps later in a tick"),
    ("gain_rounded_down", "gain-44", "* CLKOUT0_DIV_P + 500_000)", "* CLKOUT0_DIV_P)", "[G1] steps per ns, rounded"),
    ("no_lower_limit", "refusals", "CLKOUT0_DIV_P < 2 || ", "", "[R] division 1:"),
    ("no_upper_limit", "refusals", " || CLKOUT0_DIV_P > 126", "", "[R] division 127:"),
    ("no_gain_check", "refusals", "if (GAIN_NUM_P == 0)", "if (1'b0)", "[R] tick of 202:"),
    ("no_least_drp_wait", "refusals", "if (DRP_TOUT_CYC_P < 16)", "if (1'b0)", "[R] DRP wait of 15:"),
    ("no_tick_limit", "refusals", "+ 64'd500_000 > 64'hFFFF_FFFF)", "+ 64'd500_000 == 64'd0)",
     "[R] tick of 1742885:"),
)


def survives(work: Path, plant: tuple[str, str, str, str, str]) -> str | None:
    """Build and run one plant; the reason when the named check did not fail, None when it did."""
    name, target, text, planted, check = plant
    source = RTL.read_text()
    if source.count(text) != 1:
        return f"{name}: the servo has {source.count(text)} places to plant it, not 1"
    rtl = work / name / "KL_mmcm_drp_servo.sv"
    rtl.parent.mkdir()
    rtl.write_text(source.replace(text, planted))
    run = subprocess.run(
        ["make", "--no-print-directory", target, f"SERVO_RTL={rtl}", f"OBJ={work / name / 'obj'}",
         f"VERILATOR={os.environ.get('VERILATOR', 'verilator')}"],
        cwd=HERE, capture_output=True, text=True, check=False)
    if run.returncode and any("[FAIL]" in line and check in line for line in run.stdout.splitlines()):
        return None
    return f"{name}: no '[FAIL] {check}'\n{run.stdout[-1500:]}{run.stderr[-1500:]}"


def main() -> int:
    """Run every plant, a few at a time."""
    with mutant_stage.directory("servo-division-plants-") as directory, ThreadPoolExecutor(3) as pool:
        verdicts = list(pool.map(lambda plant: survives(Path(directory), plant), PLANTS))
    for plant, reason in zip(PLANTS, verdicts):
        print(f"[FAIL] {reason}" if reason else f"[PASS] {plant[0]}: named by '{plant[4]}'")
    failures = sum(reason is not None for reason in verdicts)
    print(f"== mmcm_servo_autorepair division plants: checks: {len(PLANTS)}   failures: {failures} ==")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
