# SPDX-License-Identifier: CERN-OHL-W-2.0
# #607: class constraints run after synthesis, where clock objects exist.

proc kl_quasi_static_constraints {} {
    set cells [get_cells -hierarchical -quiet -filter {quasi_static == "yes"}]
    if {[llength $cells]} {
        set_multicycle_path 4 -setup -from $cells
        set_multicycle_path 3 -hold -from $cells
    }
    puts "CONSTRAINTS: quasi_static cells=[llength $cells] setup=4 hold=3"
}

proc kl_mii_output_ports {index} {
    set ports {}
    foreach pin {tx_data[0] tx_data[1] tx_data[2] tx_data[3] tx_en} {
        set name eth${index}_$pin
        set port [get_ports $name]
        if {[llength $port] != 1} {error "expected one MII output $name"}
        lappend ports {*}$port
    }
    return $ports
}

# On the routed design, require paths launched by the PHY's TX_CLK for
# both timing checks on each output. A clock group or false path can
# suppress analysis even when the pin carries an output delay.
proc kl_check_mii_paths {index} {
    set clock [get_clocks -of_objects [get_ports eth_clocks${index}_tx]]
    foreach port [kl_mii_output_ports $index] {
        foreach kind {min max} {
            set path [get_timing_paths -quiet -from $clock -to $port -delay_type $kind]
            if {![llength $path]} {error "missing $kind MII TX_CLK path to $port"}
            set slack [get_property SLACK $path]
            if {![string is double -strict $slack] || $slack < 0} {
                error "MII $kind slack $slack from TX_CLK to $port"
            }
        }
    }
}

# PHY TX_CLK pin -> FPGA clock pin -> FPGA output pin -> PHY data pin.
# Both AX7101 ports use the board-flight allocations in GMII_MII_MODE.md.
proc kl_mii_output_delays {index} {
    set clock [get_clocks -of_objects [get_ports eth_clocks${index}_tx]]
    if {[llength $clock] != 1} {error "expected one MII TX_CLK on interface $index"}
    set ports [kl_mii_output_ports $index]
    set clock_flight_max 1.0
    set data_flight_max 1.0
    set max_delay [expr {40.0 - 25.0 + 1.0 + $clock_flight_max + $data_flight_max}]
    set_output_delay -clock $clock -max $max_delay $ports
    set_output_delay -clock $clock -min -1.000 $ports
}

proc kl_net_clock {name} {
    set clocks [get_clocks -of_objects [get_nets $name]]
    if {[llength $clocks] != 1} {
        error "CONSTRAINTS: expected one clock on net $name, got $clocks"
    }
    return $clocks
}

# #817: KL_mmcm_drp_servo samples the milan-domain reset level into its PS
# clock through a two-flop ASYNC_REG synchronizer, so the reset's arrival at
# the first flop is a crossing, not a single-cycle path between related PLL
# outputs. Only that D pin, from the reset's own clock, is cut; the handshake
# beside it keeps its timing. The chain is found by structure and refused if
# the attribute, the chain or the clock pair is not as stated.
proc kl_servo_reset_sync_constraints {milan_net} {
    set src [kl_net_clock $milan_net]
    set stages [get_cells -hierarchical -quiet \
        -filter {NAME =~ "*mmcm_servo/psrst_sync_r_reg*"}]
    if {[llength $stages] != 2} {
        error "CONSTRAINTS: expected two servo reset synchronizer flops, got $stages"
    }
    set first {}; set second {}; set dst {}
    foreach cell $stages {
        if {![string is true -strict [get_property ASYNC_REG $cell]]} {
            error "CONSTRAINTS: servo reset synchronizer $cell lacks ASYNC_REG"
        }
        lappend dst {*}[get_clocks -of_objects [get_pins -of_objects $cell -filter {IS_CLOCK == 1}]]
        set d [get_nets -of_objects [get_pins -of_objects $cell -filter {REF_PIN_NAME == D}]]
        set feed [get_cells -quiet -of_objects \
            [get_pins -quiet -leaf -of_objects $d -filter {DIRECTION == OUT}]]
        if {[llength $feed] == 1 && [lindex $feed 0] in $stages} {
            lappend second $cell
        } else {
            lappend first $cell
        }
    }
    if {[llength $first] != 1 || [llength $second] != 1} {
        error "CONSTRAINTS: servo reset synchronizer is not a two-flop chain: $stages"
    }
    set dst [lsort -unique $dst]
    if {[llength $dst] != 1 || [lindex $dst 0] eq [lindex $src 0]} {
        error "CONSTRAINTS: servo reset synchronizer clock $dst is not one clock distinct from $src"
    }
    set pin [get_pins -of_objects $first -filter {REF_PIN_NAME == D}]
    set_false_path -from $src -to $pin
    puts "CONSTRAINTS: servo reset synchronizer from=$src to=$dst cut=$pin"
}

# The clock starter runs on the configuration oscillator and holds the system PLL in reset until the board's clock
# toggles. That level enters the PLL's reset chain, eight flops on the board's clock, and only the first of them
# is a crossing. Refused if any other flop is reached.
proc kl_boot_clock_constraints {boot_net clock_pad} {
    set boot [kl_net_clock $boot_net]
    set clock [get_clocks -of_objects [get_ports $clock_pad]]
    set paths [get_timing_paths -from $boot -to $clock -max_paths 10]
    set pin [lsort -unique [get_property ENDPOINT_PIN $paths]]
    if {[llength $pin] != 1 || [get_property REF_NAME [get_cells -of_objects [get_pins $pin]]] ne "FDCE"} {
        error "CONSTRAINTS: expected one reset chain from $boot to $clock, got $pin"
    }
    set_property ASYNC_REG TRUE [get_cells -of_objects [get_pins $pin]]
    set_false_path -from $boot -to [get_pins $pin]
    puts "CONSTRAINTS: clock starter from=$boot to=$clock cut=$pin"
}

# The JTAG register bridge (milan_jtag_bridge.py). TCK shifts and captures the scan register, UPDATE hands a finished
# scan over. TCK is declared at 20 MHz, the most the bridge allows. Both clocks have no phase to the design's.
#   command and toggle, to the bridge's clock: within one of its periods. The toggle then passes two registers before
#   the command is used, so the command is there first.
#   answer and its index, to the scan register: within one period of the bridge's clock. UPDATE rises 2.5 TCK periods,
#   125 ns, before the next capture. The answer is ready six periods of the bridge's clock after UPDATE, 60 ns at
#   100 MHz.
#   scan to command: half a TCK period; the protocol leaves 1.5.
proc kl_jtag_bridge_constraints {bridge_net} {
    set cell [get_cells -hierarchical -filter {REF_NAME == BSCANE2}]
    if {[llength $cell] != 1} {error "CONSTRAINTS: expected one BSCANE2, got $cell"}
    set tck 50.000
    create_clock -name jtag_tck -period $tck [get_pins $cell/TCK]
    create_clock -name jtag_update -period $tck [get_pins $cell/UPDATE]
    set bridge [kl_net_clock $bridge_net]
    set period [get_property PERIOD $bridge]
    if {8 * $period > 2.5 * $tck} {error "CONSTRAINTS: $bridge is too slow for a JTAG clock of $tck ns"}
    set_max_delay $period -datapath_only -from [get_clocks jtag_update] -to $bridge
    set_max_delay $period -datapath_only -from $bridge -to [get_clocks jtag_tck]
    set_max_delay [expr {$tck / 2}] -datapath_only -from [get_clocks jtag_tck] -to [get_clocks jtag_update]
    puts "CONSTRAINTS: JTAG bridge=$bridge bound=$period tck=$tck"
}

# The PHY's management pins need no timing: the clock starter changes MDIO about half an MDC period, more than 300 ns,
# before the edge that samples it. test_milan_ksz9031_starter.py checks 10 ns before and after that edge (K4).
proc kl_management_pin_constraints {index} {
    set pins [get_ports [list eth_mdio${index}_mdc eth_mdio${index}_mdio]]
    if {[llength $pins] != 2} {error "CONSTRAINTS: management pins of port $index not found"}
    set_false_path -to $pins
    puts "CONSTRAINTS: management pins without timing: $pins"
}

# On the routed design, before the bitstream: no path misses its setup or hold time. An error here ends the build.
# Then the coverage: every register has a clock, every endpoint a bound, every pin a delay or an exception.
# check_implementation_log refuses a build whose log lacks that line or has another count in it.
proc kl_check_timing {} {
    foreach {name type} {setup max hold min} {
        set slack [get_property SLACK [get_timing_paths -delay_type $type]]
        if {![string is double -strict $slack] || $slack < 0} {error "TIMING: worst $name slack: '$slack' ns"}
        puts "TIMING: worst $name slack $slack ns"
    }
    set report [check_timing -return_string -override_defaults \
        {no_clock unconstrained_internal_endpoints no_input_delay no_output_delay}]
    set counts {}
    foreach {name pattern} {
        no_clock      {checking no_clock \((\d+)\)}
        unconstrained {checking unconstrained_internal_endpoints \((\d+)\)}
        inputs        {There (?:are|is) (\d+) input ports? with no input delay specified}
        outputs       {There (?:are|is) (\d+) ports? with no output delay specified}
    } {
        if {![regexp $pattern $report -> count]} {error "CONSTRAINTS: check_timing gives no count for $name"}
        lappend counts $name=$count
    }
    puts "TIMING COVERAGE: $counts"
}

# One RGMII port to a KSZ9031RNX at 1000 Mb/s: a bit every 4 ns, from the PHY datasheet's RGMII timing table.
# These numbers hold for the pad skews that the clock starter checks (PAD_SKEWS in milan_ksz9031_starter.py). The
# board's data and clock lines are taken as equally long: their real difference is not known to us.
# RECEIVE: the PHY sends each clock edge typically 1.2 ns after its data. The spread, 0.5 ns to each side, is an
# assumption: the table gives that figure for a delay outside the PHY. So a bit is valid from 0.7 ns before its edge
# to 2.3 ns after it.
# TRANSMIT: in the PHY the clock edge must come 1.0 to 2.6 ns after its data. The clock starter makes the PHY take its
# clock 0.18 ns early, so at the pins it is 1.18 to 2.78 ns: 1.18 ns of setup, 1.22 ns of hold.
# One 250 MHz clock drives all pads: the data at its rising edges, the clock pin at its falling ones (#1237).
# The pin's clock is written as the rising edges 2 ns later. Named by the falling edges themselves (-edges {2 4 6}),
# Vivado 2026.1 finds no path through the ODDR and counts no delay for the pin. The uncertainty is what a falling edge
# may be off: the PLL's duty cycle precision with its global buffer (DS187, Zynq-7020: 0.20 ns).
proc kl_rgmii_constraints {index} {
    set rx [get_clocks -of_objects [get_ports eth_clocks${index}_rx]]
    set in [get_ports [list eth${index}_rx_ctl eth${index}_rx_data[*]]]
    set out [get_ports [list eth${index}_tx_ctl eth${index}_tx_data[*]]]
    set pin [get_ports eth_clocks${index}_tx]
    if {[llength $rx] != 1 || [llength $in] != 5 || [llength $out] != 5 || [llength $pin] != 1} {
        error "CONSTRAINTS: RGMII port $index is not complete"
    }
    set_input_delay -clock $rx -max 3.300 $in
    set_input_delay -clock $rx -min 2.300 $in
    set_input_delay -clock $rx -max 3.300 -clock_fall -add_delay $in
    set_input_delay -clock $rx -min 2.300 -clock_fall -add_delay $in

    set buffer [get_cells -of_objects [get_nets -of_objects $pin]]
    set forward [get_cells -of_objects [get_nets -of_objects \
        [get_pins -of_objects $buffer -filter {DIRECTION == IN}]] -filter {REF_NAME == ODDR}]
    if {[llength $forward] != 1} {error "CONSTRAINTS: no clock forwarding cell on $pin"}
    create_generated_clock -name rgmii${index}_txc -edges {1 3 5} -edge_shift {2.0 2.0 2.0} \
        -source [get_pins $forward/C] $pin
    set txc [get_clocks rgmii${index}_txc]
    set_clock_uncertainty 0.200 $txc
    set_output_delay -clock $txc -max 1.180 $out
    set_output_delay -clock $txc -min -1.220 $out
    set_output_delay -clock $txc -max 1.180 -clock_fall -add_delay $out
    set_output_delay -clock $txc -min -1.220 -clock_fall -add_delay $out
    puts "CONSTRAINTS: RGMII port $index receive=$rx transmit=$txc"
}

proc milan_eth_constraints {eth_ports part_nets other_nets} {
    # One clock a port: RXC, and TX_CLK where it clocks the transmit domain too (#1032).
    # An RGMII transmit clock is no port's but a PLL's, so it is named by its net.
    set eth {}
    foreach eth_port $eth_ports {
        set port [get_ports -quiet $eth_port]
        set clock [expr {[llength $port] ? [get_clocks -of_objects $port] : [kl_net_clock $eth_port]}]
        if {[llength $clock] != 1} {
            error "CONSTRAINTS: expected one clock on port $eth_port, got $clock"
        }
        lappend eth $clock
    }
    set part {}
    foreach net $part_nets {lappend part [kl_net_clock $net]}
    set other {}
    foreach net $other_nets {lappend other [kl_net_clock $net]}

    # Restore LiteX's MultiReg exception everywhere except the bounded pairs.
    # Destination classes follow the register clock, including reset-extended
    # aliases. No hierarchy spelling or per-register waiver selects a crossing.
    # The PHY status snapshots hold their data until the return pulse. Bound
    # arrival at the first receiving stage instead of hiding that bus by a
    # generic MultiReg exception. The extra qualified capture follows it.
    set mode_sources [get_cells -hierarchical -quiet -filter {NAME =~ *phy_link_*_ibuffer_reg*}]
    set mode_targets {}
    if {[llength $mode_sources]} {
        if {[llength $mode_sources] != 8} {error "CONSTRAINTS: expected two four-bit PHY status snapshots"}
        set mode_q [get_pins -of_objects $mode_sources -filter {REF_PIN_NAME == Q}]
        set mode_d [all_fanout -flat -endpoints_only -from $mode_q]
        set mode_targets [get_cells -of_objects $mode_d]
        if {[llength $mode_targets] != 8} {error "CONSTRAINTS: incomplete PHY status receiving stages"}
        set_max_delay -datapath_only 8.000 -from $mode_q -to $mode_d
        set_false_path -hold -from $mode_q -to $mode_d
        set_bus_skew 8.000 -from $mode_q -to $mode_d
    }
    set eth_mr {}; set part_mr {}; set other_mr {}
    foreach cell [get_cells -hierarchical -quiet -filter {mr_ff == TRUE}] {
        if {$cell in $mode_targets} {continue}
        set clocks [get_clocks -of_objects [get_pins -of_objects $cell -filter {IS_CLOCK == 1}]]
        # a transmit-domain register under the GMII/MII PHY sees RXC and TX_CLK, both Ethernet clocks
        set all_eth [expr {[llength $clocks] > 0}]
        foreach clock $clocks {
            if {$clock ni $eth} {set all_eth 0}
        }
        if {!$all_eth && [llength $clocks] != 1} {
            error "CONSTRAINTS: expected one MultiReg clock for $cell, got $clocks"
        }
        if {$all_eth} {
            lappend eth_mr $cell
        } elseif {$clocks in $part} {
            lappend part_mr $cell
        } else {
            lappend other_mr $cell
        }
    }
    foreach {targets excluded} [list $eth_mr $part $part_mr $eth] {
        if {![llength $targets]} {continue}
        set sources {}
        foreach clock [get_clocks] {
            if {$clock ni $excluded} {lappend sources $clock}
        }
        if {[llength $sources]} {set_false_path -from $sources -to $targets}
        # Asynchronous board inputs retain the original synchronizer exception.
        set inputs [all_inputs]
        if {[llength $inputs]} {set_false_path -from $inputs -to $targets}
    }
    if {[llength $other_mr]} {set_false_path -to $other_mr}

    # Keep LiteX's PRE-pin asynchronous-assert exceptions and its 2 ns
    # inter-stage reset bound. The 8 ns budget covers data crossings, not
    # asynchronous reset assertion. Hold has no phase meaning on either pair.
    # An unbounded Ethernet synchronizer route previously caused a warm-die
    # receive failure; #607 makes that placement-dependent delay visible to STA.
    foreach clock $part {
        set_false_path -hold -from $eth -to $clock
        set_max_delay 8.000 -datapath_only -from $eth -to $clock
        set_false_path -hold -from $clock -to $eth
        set_max_delay 8.000 -datapath_only -from $clock -to $eth
    }
    if {[llength $other]} {
        set_clock_groups -asynchronous -group $eth -group $other
    }
    puts "CONSTRAINTS: eth=$eth bounded=$part async=$other budget_ns=8.000"
    puts "CONSTRAINTS: MultiReg eth=[llength $eth_mr] part=[llength $part_mr] other=[llength $other_mr]"
}
