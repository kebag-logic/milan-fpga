# SPDX-License-Identifier: CERN-OHL-W-2.0
# Exercise the shipping Tcl with connector port names, without a placed design.
source [file join [file dirname [info script]] clock_constraints.tcl]
set expected {eth0_tx_data[0] eth0_tx_data[1] eth0_tx_data[2] eth0_tx_data[3] eth0_tx_en}
proc get_ports {name} {
    global expected
    if {$name in $expected || $name eq "eth_clocks0_tx"} {return [list $name]}
    return {}
}
proc get_clocks {flag ports} {
    if {$flag ne "-of_objects" || $ports ne "eth_clocks0_tx"} {error "wrong clock $ports"}
    return TX_CLK
}
proc set_output_delay {clock ref side value ports} {
    global expected
    if {$clock ne "-clock" || $ref ne "TX_CLK" || [lsort $ports] ne [lsort $expected]} {error "wrong pins or clock"}
    set ::delay($side) $value
}
kl_mii_output_delays 0
if {$delay(-max) != 16 || $delay(-min) != -1} {error "expected a 1 to 24 ns launch window"}
proc get_timing_paths {quiet from clock to port delay kind} {
    if {$quiet ne "-quiet" || $from ne "-from" || $clock ne "TX_CLK" ||
        $to ne "-to" || $delay ne "-delay_type" || $kind ni {min max}} {error "bad timing query"}
    lappend ::checked [list $port $kind]
    if {[info exists ::untimed] && $port eq "eth0_tx_en" && $kind eq "min"} {return {}}
    return path
}
kl_check_mii_paths 0
if {[llength [lsort -unique $checked]] != 10} {error "missing timing query"}
set untimed 1
if {![catch {kl_check_mii_paths 0} reason] || ![string match "*min*eth0_tx_en" $reason]} {
    error "missing hold path passed"
}
set expected [lrange $expected 0 3]
if {![catch {kl_mii_output_delays 0} reason] || ![string match "*eth0_tx_en*" $reason]} {
    error "missing TX_EN passed the pin check"
}
puts "MII output delays: five pins, both limits, missing-pin refusal"
