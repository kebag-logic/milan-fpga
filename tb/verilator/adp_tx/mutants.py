#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Plant strict-priority defects in copies of adp_tx_arbiter.sv; require named failures (#1106).

sim_main.cpp is built with the higher source s_data, sim_super.cpp with
s_adp, sim_trunk.cpp on the trunk trunk_wrap.sv ranks as milan_datapath does,
and sim_fifo.cpp on the control lane's frame FIFO alone. The clean control
must pass all four first; each mutant then runs the harnesses its row names,
and each of them must fail the check its row names for it. A compile error or
a crash never counts as a kill. No checkout file is edited. The FIFO rows
plant their defect in a copy of KL_ctl_tx_fifo.sv (#1115), and the wrapper
rows in a copy of trunk_wrap.sv: a watchdog window shorter than the product's.
"""

import os
import signal
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
import mutant_stage  # noqa: E402
RTL = HERE / "../../../hdl/ieee17221/adp/adp_tx_arbiter.sv"
WRAP = HERE / "trunk_wrap.sv"
FIFO = HERE / "../../../hdl/milan/KL_ctl_tx_fifo.sv"
P1_HI = "P1 every contested boundary granted to the higher source"
T_CLASS_A = "T 1 Gb/s class A takes every contested boundary at adp_tx_mux"
T_GPTP = "T 1 Gb/s gPTP takes every contested boundary at gptp_ctl_mux"
R_HOLD = "R 1 Gb/s class A waits at most one lower frame's beats, one a cycle"
T_WHOLE = "T 1 Gb/s every frame whole: data, keep and last as offered"
F_WHOLE = "F1 every beat as offered: data, keep and last"
F_OPEN = "F1 inside a frame the output is valid on every clock, its first transfer to its last"
F_HELD = "F1 a refused beat is held: valid, data, keep and last unchanged until it is taken"
#: the FIFO's output, the anchors a pause is planted at: the output lane's
#: declaration and the FIFO's output ports
M_TOP = "  wire [LANE_W_C-1:0] m_top_w;\n"
M_PORTS = "    .m_axis_tvalid      (m_tvalid),\n    .m_axis_tready      (m_tready),"
M_PAUSED = "    .m_axis_tvalid      (fifo_valid_w),\n    .m_axis_tready      (m_tready & ~pause_q),"
#: a pause of one clock on the output and the RAM's side of it, set by `pause`
PAUSE_LOGIC = """  wire  fifo_valid_w;
  logic refused_q, pause_q;
  always_ff @(posedge clk_i) begin
    if (!rst_n) begin
      refused_q <= 1'b0;
      pause_q   <= 1'b0;
    end else begin
      refused_q <= m_tvalid && !m_tready;
      pause_q   <= {pause};
    end
  end
  assign m_tvalid = fifo_valid_w & ~pause_q;
"""
#: each row: name, anchor, replacement, and the check each named harness must fail
MUTANTS = (
    # Alternate the grant on a contested boundary instead of using priority.
    ("round_robin_restored",
     "      if (data_valid && adp_valid) gsel = HI_SRC_P;  // both -> the higher",
     "      if (data_valid && adp_valid) gsel = ~sel_r;   // both -> alternate",
     {"main": P1_HI, "super": P1_HI, "trunk": T_CLASS_A}),
    # Invert which source wins a contested boundary.
    ("priority_inverted", "gsel = HI_SRC_P;", "gsel = !HI_SRC_P;",
     {"main": P1_HI, "super": P1_HI, "trunk": T_CLASS_A}),
    # Force the contested grant to the datapath, ignoring HI_SRC_P.
    ("parameter_ignored", "gsel = HI_SRC_P;", "gsel = 1'b0;",
     {"super": P1_HI, "trunk": T_GPTP}),
    # Re-arbitrate whenever both sources are valid, even while locked.
    ("frame_cut_for_higher",
     "    if (!locked_r) begin\n      active = data_valid | adp_valid;",
     "    if (!locked_r || (data_valid && adp_valid)) begin\n      active = data_valid | adp_valid;",
     {"main": "P2 frame in flight never cut", "super": "P2 frame in flight never cut",
      "trunk": T_WHOLE}),
    # Gate fresh grants to the higher source only. Not graded by sim_super: its
    # supervision cases wait on s_data, which this defect never serves.
    ("lower_never_granted", "      active = data_valid | adp_valid;",
     "      active = HI_SRC_P ? adp_valid : data_valid;",
     {"main": "P4 lower source progress under full admitted load",
      "trunk": "T 1 Gb/s gPTP frames all delivered"}),
)


#: the frame FIFO's rows: name, anchor, replacement, and the checks each harness must fail
FIFO_MUTANTS = (
    # Cut the control lane through the FIFO: a frame then holds the trunk for
    # its packer's whole fill.
    ("control_fifo_cut_through",
     "    .FRAME_FIFO          (1),\n    .DROP_OVERSIZE_FRAME (1),",
     "    .FRAME_FIFO          (0),\n    .DROP_OVERSIZE_FRAME (0),",
     {"fifo": "F1 no frame's first beat leaves before its last is in", "trunk": R_HOLD}),
    # Accept a frame's partial last beat without storing it: the tail is lost
    # and the frame runs into the next one.
    ("control_fifo_lost_tail",
     "    .s_axis_tvalid      (s_tvalid),",
     "    .s_axis_tvalid      (s_tvalid & ~(s_tlast & (s_top_w != LANE_W_C'(LANES_C - 1)))),",
     {"fifo": F_WHOLE, "trunk": T_WHOLE}),
    # Store every last beat as full: the final keep loses the frame's length.
    ("control_fifo_wrong_final_lane",
     "    .s_axis_tuser       (s_top_w),",
     "    .s_axis_tuser       (s_tlast ? LANE_W_C'(LANES_C - 1) : s_top_w),",
     {"fifo": F_WHOLE, "trunk": T_WHOLE}),
    # Leave the oversize drop unreported (lane 5's abort at A_TXARB_DIAG).
    ("control_fifo_overflow_disconnected",
     "    .status_overflow    (overflow_o),",
     "    .status_overflow    (),",
     {"fifo": "F6 one overflow pulse, for the 257-beat frame"}),
    # Pause one clock after a refused beat is taken, inside a frame: every
    # octet is kept and the refused beat held, but the frame no longer moves
    # one beat a clock, which #1121's T_egress counts on (the second review).
    ("control_fifo_pause_on_resume",
     (M_TOP, M_PORTS),
     (M_TOP + PAUSE_LOGIC.format(pause="refused_q && m_tvalid && m_tready && !m_tlast"), M_PAUSED),
     {"fifo": F_OPEN, "trunk": R_HOLD}),
    # Drop valid for the clock after a refused one: the refused beat is not
    # held, against AXI4-Stream's rule (the first review).
    ("control_fifo_valid_dropped_after_refusal",
     (M_TOP, M_PORTS),
     (M_TOP + PAUSE_LOGIC.format(pause="m_tvalid && !m_tready"), M_PAUSED),
     {"fifo": F_HELD}),
)

#: the wrapper's rows: name, anchor, replacement, and the trunk check it must fail
WRAP_MUTANTS = (
    # The control merge's window before #1135: the frame FIFO holds its beat
    # past it on the review's trace at 100 Mb/s.
    ("ctl_tx_window_2_15", "parameter int CT_TO_P    = 18,", "parameter int CT_TO_P    = 15,",
     "B 100 Mb/s ctl_tx_mux's watchdog reports no stall"),
    # The gPTP merge's window before #1135, and 2^17: under the control bound
    # at 100 Mb/s, the longest stretch a refused control frame can wait there,
    # so no legal load is proved quiet (no run here reaches it).
    ("gptp_ctl_window_2_16", "parameter int GC_TO_P    = 18,", "parameter int GC_TO_P    = 16,",
     "S 100 Mb/s gptp_ctl_mux's window is over its longest stretch"),
    ("gptp_ctl_window_2_17", "parameter int GC_TO_P    = 18,", "parameter int GC_TO_P    = 17,",
     "S 100 Mb/s gptp_ctl_mux's window is over its longest stretch"),
    # ctl_tx_mux at 2^17: under the control bound and the gap at 100 Mb/s.
    ("ctl_tx_window_2_17", "parameter int CT_TO_P    = 18,", "parameter int CT_TO_P    = 17,",
     "S 100 Mb/s ctl_tx_mux's window is over its longest stretch"),
    # The MAC boundary's window equal to the gPTP merge's: both would close an
    # abandoned frame on the same cycle.
    ("adp_tx_window_unstaggered", "parameter int M_TO_P     = 19,", "parameter int M_TO_P     = 18,",
     "S adp_tx_mux's window is over gptp_ctl_mux's (the stagger)"),
)


def edited(text: str, anchor: str | tuple[str, ...], replacement: str | tuple[str, ...]) -> str | None:
    """text with each anchor replaced by its replacement, or None where an anchor is not there exactly once."""
    pairs = zip(anchor, replacement) if isinstance(anchor, tuple) else ((anchor, replacement),)
    for a, r in pairs:
        if text.count(a) != 1:
            return None
        text = text.replace(a, r)
    return text


def run_case(work: Path, name: str, source: str, checks: dict[str, str | None],
             wrap: str | None = None, fifo: str | None = None) -> bool:
    """Build the named harnesses and check the required clean or failing outcomes."""
    rtl = work / f"{name}.sv"
    rtl.write_text(source)
    wrap_args = []
    if wrap is not None:
        wrap_copy = work / f"{name}_trunk_wrap.sv"
        wrap_copy.write_text(wrap)
        wrap_args.append(f"TRUNK_WRAP={wrap_copy}")
    if fifo is not None:
        fifo_copy = work / f"{name}_KL_ctl_tx_fifo.sv"
        fifo_copy.write_text(fifo)
        wrap_args.append(f"FIFO_RTL={fifo_copy}")
    builds = (
        ("main", "main-build", work / ("obj_main_" + name), "MAIN_MDIR",
         "Vadp_tx_sim"),
        ("super", "super-build", work / ("obj_super_" + name), "SUPER_MDIR",
         "Vadp_tx_super"),
        ("trunk", "trunk-build", work / ("obj_trunk_" + name), "TRUNK_MDIR",
         "Vadp_tx_trunk"),
        ("fifo", "fifo-build", work / ("obj_fifo_" + name), "FIFO_MDIR",
         "Vadp_tx_fifo"),
    )
    executables = {}
    for binary, target, mdir, option, executable in builds:
        if binary not in checks:
            continue
        build = ["make", "-s", "-C", str(HERE), target, f"ARB_RTL={rtl}",
                 f"{option}={mdir}", *wrap_args,
                 f"VERILATOR={os.environ.get('VERILATOR', 'verilator')}"]
        result = subprocess.run(build, capture_output=True, text=True, check=False)
        if result.returncode:
            print((result.stdout + result.stderr)[-2000:])
            print(f"FAIL {name}: compilation failed")
            return False
        executables[binary] = mdir / executable
    outcomes = {}
    for binary in checks:
        result = subprocess.run([str(executables[binary])], capture_output=True,
                                text=True, check=False, cwd=HERE)
        outcomes[binary] = (result.returncode, result.stdout + result.stderr)
    passed = all(
        (rc == 0 and "RESULT: PASS" in output) if checks[binary] is None
        else (rc == 1 and f"[FAIL] {checks[binary]}" in output)
        for binary, (rc, output) in outcomes.items())
    print(f"[{'PASS' if passed else 'FAIL'}] {name}")
    if passed:
        for binary, check in checks.items():
            if check is not None:
                print(f"  named rejection ({binary}): {check}")
    elif not passed:
        for _, output in outcomes.values():
            print(output)
    return passed


def main() -> int:
    """Run the clean control first, then require every named defect to fail."""
    def interrupted(_signum: int, _frame: object) -> None:
        """Unwind temporary storage when the caller stops the campaign."""
        raise SystemExit(143)

    signal.signal(signal.SIGTERM, interrupted)
    source = RTL.read_text()
    killed = 0
    with mutant_stage.directory("adp-tx-mutants-") as directory:
        work = Path(directory)
        if not run_case(work, "clean", source, {"main": None, "super": None, "trunk": None, "fifo": None}):
            return 1
        for name, anchor, replacement, checks in MUTANTS:
            if source.count(anchor) != 1:
                print(f"FAIL {name}: expected exactly one mutation anchor")
                continue
            if run_case(work, name, source.replace(anchor, replacement), checks):
                killed += 1
        fifo = FIFO.read_text()
        for name, anchor, replacement, checks in FIFO_MUTANTS:
            planted = edited(fifo, anchor, replacement)
            if planted is None:
                print(f"FAIL {name}: expected exactly one of each mutation anchor")
                continue
            if run_case(work, name, source, checks, fifo=planted):
                killed += 1
        wrap = WRAP.read_text()
        for name, anchor, replacement, check in WRAP_MUTANTS:
            if wrap.count(anchor) != 1:
                print(f"FAIL {name}: expected exactly one mutation anchor")
                continue
            if run_case(work, name, source, {"trunk": check}, wrap.replace(anchor, replacement)):
                killed += 1
    total = len(MUTANTS) + len(FIFO_MUTANTS) + len(WRAP_MUTANTS)
    print(f"adp_tx mutants: {killed}/{total} killed")
    return 0 if killed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
