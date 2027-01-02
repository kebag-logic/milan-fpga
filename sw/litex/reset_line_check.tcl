# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# FAIL THE BUILD WHEN THE SYSTEM RESET IS NOT ON A GLOBAL LINE (#1435).
#
# The system reset reaches every register of the system clock. Over ordinary wiring that one net was the slowest path
# of every image, so the clock generator (_CRG in milan_soc.py) puts a global buffer behind the reset's last
# flip-flop. These checks hold that through the build. reset_line.py has the flow call them:
#
#   kl_global_lines_left          before placement: the chip has a global line for each global buffer of the design;
#   kl_reset_on_global_line NET   after placement, before routing: NET has one driver, this is a global buffer that
#                                 sits on a global line, and the timing analysis still sees a path through NET.
#
# A check that does not hold is a Tcl error, which ends the batch run: no routing and no bitstream. An empty answer
# never passes. reset_line_selftest.py runs this file in tclsh, with the tool's queries replaced.

# The sites are counted by name: a site that holds a buffer no longer has the type of a free one.
proc kl_global_lines_left {} {
    set lines [llength [get_sites BUFGCTRL_*]]
    set buffers [llength [get_cells -hierarchical -filter {REF_NAME =~ BUFG*}]]
    if {$lines == 0 || $buffers == 0} {
        error "RESET-LINE ERROR: found $lines global lines and $buffers global buffers, so nothing was checked"
    }
    if {$buffers > $lines} {
        error "RESET-LINE FAIL: the design has $buffers global buffers and the chip $lines global lines"
    }
    puts "RESET-LINE OK: $buffers of $lines global lines in use"
}

proc kl_reset_on_global_line {name} {
    set net [get_nets $name]
    if {[llength $net] != 1} {
        error "RESET-LINE FAIL: [llength $net] nets are named $name, not one"
    }
    set driver [get_pins -leaf -of_objects $net -filter {DIRECTION == OUT}]
    if {[llength $driver] != 1} {
        error "RESET-LINE FAIL: $name has [llength $driver] drivers, not one"
    }
    set cell [get_cells -of_objects $driver]
    set kind [get_property REF_NAME $cell]
    set place [get_property LOC $cell]
    if {![string match BUFG* $kind]} {
        error "RESET-LINE FAIL: $name is driven by $cell ($kind), not by a global buffer"
    }
    if {![string match BUFGCTRL_* $place]} {
        error "RESET-LINE FAIL: the buffer of $name, $cell, is not on a global line but at '$place'"
    }
    set path [get_timing_paths -through $net -max_paths 1]
    if {[llength $path] == 0 || ![string is double -strict [get_property SLACK $path]]} {
        error "RESET-LINE FAIL: the timing analysis sees no path through $name"
    }
    puts "RESET-LINE OK: $name on $place from $cell, setup slack [get_property SLACK $path] ns before routing"
}
