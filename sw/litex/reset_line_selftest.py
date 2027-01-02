#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Run reset_line_check.tcl without the vendor tool (#1435): each fault stops the build, and each rule is needed.

tclsh runs the real file. The tool's queries are replaced by ones that answer from a small design: a net, its drivers
and its buffer, two registers that it resets, their timing paths, and the numbers of buffers and of global lines. Each
fault changes one answer, and must stop the run with its own message. Then each rule is taken out of the file, and the
fault that it is for must no longer be found: so no other rule hides a missing one.

The replaced queries do not look at what they are asked. That the real ones ask for the right pins, sites and paths is
proven only by the runs in the tool.
"""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from reset_line import CHECK_TCL

#: The design as it should be: the answers of the queries.
GOOD = {"nets": "sys_rst", "drivers": "line/O", "kind": "BUFG", "place": "BUFGCTRL_X0Y4",
        "registers": "a/R b/S", "timed_max": "a/R b/S", "timed_min": "a/R b/S", "excepted_max": "", "excepted_min": "",
        "buffers": "11", "lines": "32"}
QUERIES = r"""
proc many {n} { set found {}; for {set i 0} {$i < $n} {incr i} { lappend found c$i }; return $found }
proc get_sites {args} { return [many $::lines] }
proc get_nets {name} { return $::nets }
proc get_pins {args} { if {[string match *DIRECTION* $args]} { return $::drivers }; return $::registers }
proc get_cells {args} { if {"-hierarchical" in $args} { return [many $::buffers] }; return line }
# a path is {max or min, its endpoint}
proc get_timing_paths {args} {
    set delay [lindex $args [expr {[lsearch $args -delay_type] + 1}]]
    set found {}; foreach end [set ::timed_$delay] { lappend found [list $delay $end] }; return $found
}
proc get_property {name object} {
    if {$name eq "ENDPOINT_PIN"} { return [lindex $object 1] }
    if {$name eq "EXCEPTION"} {
        return [expr {[lindex $object 1] in [set ::excepted_[lindex $object 0]] ? "MultiCycle Path" : ""}]
    }
    return [set ::[dict get {REF_NAME kind LOC place} $name]]
}
"""
#: Each fault: the answers that differ, the words that the error must have, and the rule that finds it (its condition).
FAULTS = {
    "more buffers than lines": ({"buffers": "33"}, "33 global buffers and the chip 32", "$buffers > $lines"),
    "no line found": ({"lines": "0"}, "no site named BUFGCTRL", "$lines == 0"),
    "no buffer found": ({"buffers": "0"}, "no global buffer, not even for a clock", "$buffers == 0"),
    "no such net": ({"nets": ""}, "0 nets are named sys_rst", "[llength $net] != 1"),
    "two nets of that name": ({"nets": "sys_rst a/sys_rst"}, "2 nets are named sys_rst", "[llength $net] != 1"),
    "no driver": ({"drivers": ""}, "0 drivers", "[llength $driver] != 1"),
    "two drivers": ({"drivers": "line/O other/Q"}, "2 drivers", "[llength $driver] != 1"),
    "a flip-flop drives it": ({"kind": "FDPE"}, "(FDPE), not by a global buffer", "![string match BUFG* $kind]"),
    "a buffer of another kind drives it": ({"kind": "BUFH"}, "(BUFH), not by a global buffer",
                                           "![string match BUFG* $kind]"),
    "the buffer has no place": ({"place": ""}, "not on a global line", "![string match BUFGCTRL_* $place]"),
    "it resets nothing": ({"registers": ""}, "resets no register", "[llength $registers] == 0"),
    "two cycles for setup": ({"excepted_max": "b/S"}, "exception for setup, MultiCycle Path, at b/S",
                             '$exception ne ""'),
    "two cycles for hold": ({"excepted_min": "b/S"}, "exception for hold, MultiCycle Path, at b/S",
                            '$exception ne ""'),
    "a false path for setup": ({"timed_max": "a/R"}, "1 registers that sys_rst resets have no timed path for setup, "
                               "as b/S", "[llength $untimed] > 0"),
    "no hold path at all": ({"timed_min": ""}, "2 registers that sys_rst resets have no timed path for hold, as a/R",
                            "[llength $untimed] > 0"),
}


def run(tclsh: str, check: str, answers: dict[str, str]) -> tuple[int, str]:
    """Both checks on one design: the exit status and everything printed."""
    with tempfile.TemporaryDirectory() as folder:
        script = Path(folder) / "run.tcl"
        design = "".join(f"set {name} {{{value}}}\n" for name, value in {**GOOD, **answers}.items())
        script.write_text(QUERIES + design + check + "\nkl_global_lines_left\nkl_reset_on_global_line sys_rst\n",
                          encoding="utf-8")
        done = subprocess.run([tclsh, str(script)], capture_output=True, text=True, check=False, timeout=60)
    return done.returncode, done.stdout + done.stderr


def main() -> int:
    """The good design passes, each fault stops, and each fault passes once its rule is gone."""
    tclsh = shutil.which("tclsh")
    if tclsh is None:
        print("reset_line_selftest: tclsh is missing (package tcl)", file=sys.stderr)
        return 2
    check = CHECK_TCL.read_text(encoding="utf-8")
    wrong = []
    status, text = run(tclsh, check, {})
    if status or text.count("RESET-LINE OK") != 2:
        wrong.append(f"the good design did not pass: {text}")
    for fault, (answers, words, rule) in FAULTS.items():
        status, text = run(tclsh, check, answers)
        if not status or words not in text:
            wrong.append(f"{fault}: not stopped with its message: {text}")
        if check.count(f"if {{{rule}}}") != 1:
            wrong.append(f"{fault}: its rule is not in the check once")
        status, text = run(tclsh, check.replace(f"if {{{rule}}}", "if {0}"), answers)
        if status and words in text:
            wrong.append(f"{fault}: found without its rule")
    for line in wrong:
        print("FAIL", line)
    print(f"reset line: the good design passes, {len(FAULTS)} faults stop the build, each by its own rule: "
          f"{'FAIL' if wrong else 'PASS'}")
    return int(bool(wrong))


if __name__ == "__main__":
    sys.exit(main())
