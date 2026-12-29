#!/usr/bin/env python3
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Planted defects of the playback's delay (#1245).

Each must fail its named check of the setpoint leg, and the clean copy none."""
import argparse
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLAYBACK = HERE.parents[2] / "hdl/ieee1722/aaf/KL_i2s_playback.sv"
VERDICT = "i2spb-setpoint:"

# name, the text of the module, the planted text, the check that must fail
RECENTRE = "if (recenter_w && settled_w && !on_target_w) begin"
WINDOW = ("wire on_target_w = (held_w + (FIFO_LOG2+1)'(1) >= SETPOINT_C) && "
          "(held_w <= SETPOINT_C + (FIFO_LOG2+1)'(1));")
FILL = "wire  [FIFO_LOG2:0]  held_w = fill_w + (FIFO_LOG2+1)'(crossed_r);"
PLANTS = (
    ("crossing_takes_the_target", "localparam int CDC_LOG2_C = 2;", "localparam int CDC_LOG2_C = 4;",
     "a healthy stream gives no media reset"),
    ("recentre_forgets_the_crossing",
     "        rptr_r          <= wptr_r;\n        prefill_r       <= 1'b1;\n        was_filled_r    <= 1'b0;\n",
     "        rptr_r          <= wptr_r - SETPOINT_C;\n", "no sample is played again"),
    ("recentre_ignored", RECENTRE, "if (1'b0) begin", "two pairs off, a recentre restarts the playback once"),
    ("recentre_on_the_target_too", RECENTRE, RECENTRE.replace(" && !on_target_w", ""),
     "a recentre on the target gives no media reset"),
    ("window_of_four_pairs", WINDOW, WINDOW.replace("'(1)", "'(4)"),
     "two pairs off, a recentre restarts the playback once"),
    ("request_not_kept", "recenter_wait_r <= recenter_w && !settled_w;", "recenter_wait_r <= 1'b0;",
     "a request at a prefill's end is kept until the fill tells the delay"),
    ("judged_while_the_crossing_fills", "!prefill_r && crossed_r[CDC_LOG2_C] && was_filled_r;",
     "!prefill_r && was_filled_r;", "a request at a prefill's end is kept until the fill tells the delay"),
    ("crossing_counted_as_full_at_once", FILL,
     "wire  [FIFO_LOG2:0]  held_w = prefill_r ? fill_w : fill_w + (FIFO_LOG2+1)'(1 << CDC_LOG2_C);",
     "fill_o tells the target at each clock of a prefill's end"),
    ("fill_forgets_the_crossing", FILL, "wire  [FIFO_LOG2:0]  held_w = fill_w;",
     "fill_o tells the target's pairs, one PDU of ripple allowed"),
    ("fill_always_the_target", "assign fill_o = 16'(held_w);", "assign fill_o = 16'(SETPOINT_C);",
     "fill_o reads 0 when everything is played"),
    ("lowest_bit_stuck", "shift_r  <= {rd_pair_w[47:24], 8'h00};", "shift_r  <= {rd_pair_w[47:25], 1'b1, 8'h00};",
     "it plays each sample once and in order"),
    ("underrun_without_prefill", "if (!prefill_r && empty_w && was_filled_r) begin", "if (1'b0) begin",
     "the delay after the pause is the target's 16 pairs"),
)


def run_the_leg(source: Path, output: Path, name: str) -> tuple[int, str]:
    """Build and run the setpoint leg with `source`; its exit code and its text."""
    command = ["make", "-s", "-C", str(HERE), "setpoint", "VERILATOR_JOBS=2",
               f"PB_SRC={source}", f"MDIR={output / name}"]
    result = subprocess.run(command, capture_output=True, text=True)
    (output / f"{name}.log").write_text(result.stdout + result.stderr)
    return result.returncode, result.stdout


def main() -> None:
    """Grade the clean copy, then every planted defect."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="a scratch folder for the copies, builds and logs")
    output = parser.parse_args().output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    text = PLAYBACK.read_text()
    code, said = run_the_leg(PLAYBACK, output, "clean")
    missed = [] if code == 0 and VERDICT in said else ["clean"]
    for name, old, new, check in PLANTS:
        if text.count(old) != 1:
            raise SystemExit(f"{name}: its text stands {text.count(old)} times in {PLAYBACK.name}")
        folder = output / f"{name}-src"
        folder.mkdir(exist_ok=True)
        source = folder / PLAYBACK.name
        source.write_text(text.replace(old, new))
        code, said = run_the_leg(source, output, name)
        caught = code != 0 and VERDICT in said and f"[FAIL] {check}" in said
        verdict = ("ok", "caught by") if caught else ("FAIL", "NOT caught by")
        print(f"[{verdict[0]}] {name}: {verdict[1]} \"{check}\"", flush=True)
        if not caught:
            missed.append(name)
    print(f"i2spb mutants: {len(PLANTS)} planted, missed: {', '.join(missed) or 'none'}")
    raise SystemExit(bool(missed))


if __name__ == "__main__":
    main()
