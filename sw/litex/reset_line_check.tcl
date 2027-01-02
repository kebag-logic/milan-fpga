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
#                                 sits on a global line, and NET is timed like any other path (below).
#
# One cycle for every register. A timing exception on the reset lets registers leave it in different cycles: one image
# had such an exception, two cycles, for as long as the reset was slow. So no path through NET may have an exception,
# and no register that NET resets may be without a timed path, which is what a false path leaves behind. Both are asked
# for setup and for hold. Not covered is a false path to a load of NET that is not a register's R or S pin: a LUT
# input, or the reset of a block RAM.
#
# For 7-series chips only: BUFGCTRL is the name of their sites for global buffers, and another family has other names.
#
# A check that does not hold is a Tcl error, which ends the batch run: no routing and no bitstream. An empty answer
# never passes. reset_line_selftest.py runs this file in tclsh, with the tool's queries replaced.

# The sites are counted by name: a site that holds a buffer no longer has the type of a free one.
proc kl_global_lines_left {} {
    set lines [llength [get_sites BUFGCTRL_*]]
    set buffers [llength [get_cells -hierarchical -filter {REF_NAME =~ BUFG*}]]
    if {$lines == 0} {
        error "RESET-LINE ERROR: the chip has no site named BUFGCTRL, so its global lines cannot be counted"
    }
    if {$buffers == 0} {
        error "RESET-LINE ERROR: the design has no global buffer, not even for a clock, so it was not read right"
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
    set registers [get_pins -leaf -of_objects $net -filter {REF_PIN_NAME == R || REF_PIN_NAME == S}]
    if {[llength $registers] == 0} {
        error "RESET-LINE FAIL: $name resets no register"
    }
    foreach {kind delay} {setup max hold min} {
        kl_reset_timed_in_one_cycle $name $net $registers $kind $delay
    }
    puts "RESET-LINE OK: $name on $place from $cell, [llength $registers] registers, each timed in one cycle"
}

# No path through the reset has an exception, and none of its registers is without a path. -max_paths only has to be
# larger than the number of endpoints (about 11,000): were it too small, registers would be missing and the check fail.
proc kl_reset_timed_in_one_cycle {name net registers kind delay} {
    set paths [get_timing_paths -through $net -delay_type $delay -max_paths 200000 -nworst 1]
    array set timed {}
    foreach path $paths {
        set exception [get_property EXCEPTION $path]
        set timed([get_property ENDPOINT_PIN $path]) 1
        if {$exception ne ""} {
            error "RESET-LINE FAIL: $name has a timing exception for $kind, $exception, at\
                [get_property ENDPOINT_PIN $path]: its registers could leave the reset in different cycles"
        }
    }
    set untimed {}
    foreach register $registers {
        if {![info exists timed($register)]} {
            lappend untimed $register
        }
    }
    if {[llength $untimed] > 0} {
        error "RESET-LINE FAIL: [llength $untimed] registers that $name resets have no timed path for $kind, as\
            [lindex $untimed 0]"
    }
}
