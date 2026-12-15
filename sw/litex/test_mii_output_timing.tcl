# SPDX-License-Identifier: CERN-OHL-W-2.0
# Exercise both selectable ports without a placed design.
source [file join [file dirname [info script]] clock_constraints.tcl]
proc get_ports {name} {
    if {$name in $::expected || $name eq $::clock_pin} {return [list $name]}
    return {}
}
proc get_clocks {flag ports} {
    if {$flag ne "-of_objects" || $ports ne $::clock_pin} {error "wrong clock $ports"}
    return TX_CLK
}
proc set_output_delay {clock ref side value ports} {
    if {$clock ne "-clock" || $ref ne "TX_CLK" || $ports ne $::expected} {error "wrong pins or clock"}
    set ::delay($side) $value
}
proc get_timing_paths {quiet from clock to port delay kind} {
    if {$quiet ne "-quiet" || $from ne "-from" || $clock ne "TX_CLK" ||
        $to ne "-to" || $delay ne "-delay_type" || $kind ni {min max}} {error "bad timing query"}
    lappend ::checked [list $port $kind]
    if {[info exists ::untimed] && $port eq "eth${::index}_tx_en" && $kind eq "min"} {return {}}
    return ${port}_$kind
}
proc get_property {property path} {
    if {$property ne "SLACK"} {error "wrong path property"}
    if {$path eq $::failing_path} {return -0.001}
    return 0.000
}
foreach index {0 1} {
    set clock_pin eth_clocks${index}_tx
    set expected {}
    foreach pin {tx_data[0] tx_data[1] tx_data[2] tx_data[3] tx_en} {lappend expected eth${index}_$pin}
    kl_mii_output_delays $index
    # At the PHY pins a 1 ns outbound clock and 1 ns return data flight
    # must both fit, even on perfectly length-matched routes.
    set latest [expr {40 - $delay(-max) + 1 + 1}]
    if {$latest > 24 || -$delay(-min) != 1} {error "port $index: PHY launch window ends at $latest ns"}
    set failing_path {}
    set checked {}
    kl_check_mii_paths $index
    if {[llength [lsort -unique $checked]] != 10} {error "missing timing query"}
    foreach side {min max} {
        set failing_path eth${index}_tx_en_$side
        if {![catch {kl_check_mii_paths $index} reason] || ![string match "*slack*" $reason]} {
            error "negative $side slack passed"
        }
    }
    set failing_path {}
    set untimed 1
    if {![catch {kl_check_mii_paths $index} reason] || ![string match "*min*eth${index}_tx_en" $reason]} {
        error "missing hold path passed"
    }
    unset untimed
    set expected [lrange $expected 0 3]
    if {![catch {kl_mii_output_delays $index} reason] || ![string match "*eth${index}_tx_en*" $reason]} {
        error "missing TX_EN passed the pin check"
    }
}
puts "Both MII ports meet the allocated round-trip window and reject missing or failing paths"
