# SPDX-License-Identifier: CERN-OHL-W-2.0
"""#607: generated clock objects, scoped exceptions and rejected implementation logs;
#817: the servo reset synchronizer cut; #1435: the system reset's global line."""

import argparse
import ast
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sw/litex"))
from clock_constraints import (  # noqa: E402
    FULL_COVERAGE, add_eth_constraints, add_quasi_static_constraints,
    check_implementation_log,
)
from reset_line import CHECK_TCL  # noqa: E402


def test_crg_clock_sources() -> None:
    """The real CRG selects its system/datapath PLL outputs and optional clocks."""
    from milan_soc import _CRG
    from platforms.alinx_ax7101 import Platform

    for dram, milan_hz, tdm_hz, bound_count, other_count in (
            (False, None, None, 1, 1),
            (True, 50_000_000, None, 2, 6),
            (True, 50_000_000, 98_304_000, 2, 7)):
        crg = _CRG(Platform(), 100_000_000, with_dram=dram, with_eth=True,
                   milan_clk_freq=milan_hz, audio_tdm_hz=tdm_hz)
        assert len(crg.eth_bounded_clocks) == bound_count
        assert len(crg.eth_async_clocks) == other_count
        for index, signal in enumerate(crg.eth_bounded_clocks):
            assert signal is crg.pll.clkouts[index].clk
            assert crg.pll.clkouts[index].freq == (100_000_000 if index == 0 else 50_000_000)
            assert all(signal is not other for other in crg.eth_async_clocks)
        for index in range(bound_count, crg.pll.nclkouts):
            assert any(crg.pll.clkouts[index].clk is other for other in crg.eth_async_clocks)
    print("[constraints] actual CRG clock sources and optional DDR/audio domains PASS")


def test_crg_audio_rate() -> None:
    """A system clock that gives a wrong audio rate stops the build, whatever the audio bus."""
    from milan_soc import _CRG
    from platforms.alinx_ax7101 import Platform

    tdm16_hz, tdm32_hz = 49_152_000, 98_304_000
    for tdm_hz in (None, tdm16_hz, tdm32_hz):
        _CRG(Platform(), 100_000_000, milan_clk_freq=50_000_000, audio_tdm_hz=tdm_hz)
    # Without the audio logic there is no audio clock to get wrong.
    _CRG(Platform(), 50_000_000)
    # At 200 MHz the TDM16 serial clock is right and only the audio clock is not.
    for sys_hz, tdm_hz, audio_mhz in ((80_000_000, None, "19.660591"), (75_000_000, None, "18.431804"),
                                      (200_000_000, tdm16_hz, "49.151967")):
        try:
            _CRG(Platform(), sys_hz, milan_clk_freq=50_000_000, audio_tdm_hz=tdm_hz)
        except ValueError as exc:
            assert f"audio clock would be {audio_mhz} MHz" in str(exc), exc
        else:
            raise AssertionError(f"sys at {sys_hz} Hz accepted with an audio clock of {audio_mhz} MHz")
    print("[constraints] CRG refuses each system clock that gives a wrong audio rate PASS")


def test_generated_constraints() -> None:
    """Use the real platform and namespace; changing object names changes the hook."""
    from migen import ClockDomain, Module
    from platforms.alinx_ax7101 import Platform

    with tempfile.TemporaryDirectory(prefix="clock-constraints-") as tmp:
        for port, suffix, milan in ((0, "first", True), (1, "renamed", True), (0, "single", False)):
            platform = Platform()
            module = Module()
            module.clock_domains.cd_sys = ClockDomain("sys")
            module.cd_sys.clk.name_override = "system_" + suffix
            module.comb += module.cd_sys.clk.eq(platform.request("clk200").p)
            crg = SimpleNamespace(eth_bounded_clocks=[module.cd_sys.clk], eth_async_clocks=[])
            if milan:
                module.clock_domains.cd_milan = ClockDomain("milan")
                module.cd_milan.clk.name_override = "datapath_" + suffix
                module.comb += module.cd_milan.clk.eq(module.cd_sys.clk)
                crg.eth_bounded_clocks.append(module.cd_milan.clk)
            eth = platform.request("eth_clocks", port).rx
            platform.add_period_constraint(eth, 8)
            add_quasi_static_constraints(platform)
            add_eth_constraints(platform, crg, eth)
            directory = Path(tmp) / suffix
            platform.build(module, build_dir=str(directory), run=False, vivado_max_threads=16)
            tcl = (directory / "top.tcl").read_text()
            xdc = (directory / "top.xdc").read_text()
            assert f"milan_eth_constraints eth_clocks{port}_rx [list system_{suffix}" in tcl
            assert (f"datapath_{suffix}" in tcl) == milan
            assert tcl.index("synth_design") < tcl.index("kl_quasi_static_constraints")
            assert tcl.index("milan_eth_constraints") < tcl.index("opt_design")
            assert "report_clock_interaction -delay_type min_max" in tcl
            assert "mr_ff" not in xdc and "if {" not in xdc
            assert "ars_ff1" in xdc and "set_max_delay 2" in xdc
            assert "crg_clkout" not in tcl + xdc
        # A platform with no bounded Ethernet still has the upstream exception.
        platform = Platform()
        platform.toolchain.platform = platform
        platform.toolchain._build_false_path_constraints()
        assert any("mr_ff" in command for command, _ in platform.constraint_manager.platform_commands)
        # An upstream template change must not silently reintroduce the mask.
        platform.toolchain.bounded_eth = True
        try:
            platform.toolchain._build_false_path_constraints()
        except RuntimeError as exc:
            assert "unsupported LiteX MultiReg" in str(exc)
        else:
            raise AssertionError("duplicate generic exception accepted")
    print("[constraints] generated namespace, optional domain, both ports, hook order and template refusal PASS")


def reset_line_faults(verilog: str, tcl: str) -> list[str]:
    """What keeps the system reset of a written-out build from a checked global line (#1435)."""
    cells = re.findall(r"^(BUFG|FDPE)\b(.*?)^\);", verilog, re.M | re.S)
    ends = [(kind, dict(re.findall(r"\.(\w+) *\((\w+)\)", body))) for kind, body in cells]
    fed = [pins["I"] for kind, pins in ends if kind == "BUFG" and pins["O"] == "sys_rst"]
    last = [pins["Q"] for kind, pins in ends if kind == "FDPE"]
    faults = []
    if len(fed) != 1 or last.count(fed[0]) != 1:
        faults.append("no global buffer between the reset's last flip-flop and sys_rst")
    # our commands whole, so that one inside a `catch` is not taken for it; the tool's two without their options
    commands = [re.sub(r"^(place_design|route_design)( .*)?$", r"\1", line) for line in tcl.splitlines()]
    steps = [f"source {{{CHECK_TCL}}}", "kl_global_lines_left", "place_design", "kl_reset_on_global_line sys_rst",
             "route_design"]
    if [command for command in commands if command in steps] != steps:
        faults.append("the checks of the line are not each once in their place")
    return faults


def test_reset_line() -> None:
    """The system reset of each board has its global buffer and the checks; a build without either is refused."""
    from litex_boards.platforms import digilent_arty
    from migen import Module
    from milan_soc import _CRG
    from platforms import alinx_ax7101, zynq7020_test_board

    boards = {"ax7101": alinx_ax7101.Platform, "arty": digilent_arty.Platform,
              "zynq7020_test_board": zynq7020_test_board.Platform}
    for board, platform_of in boards.items():
        platform = platform_of()
        top = Module()
        top.submodules.crg = _CRG(platform, 100_000_000, milan_clk_freq=50_000_000, board=board)
        with tempfile.TemporaryDirectory(prefix="reset-line-") as tmp:
            platform.build(top, build_dir=tmp, build_name="top", run=False)
            verilog, tcl = ((Path(tmp) / name).read_text() for name in ("top.v", "top.tcl"))
        assert not reset_line_faults(verilog, tcl), (board, reset_line_faults(verilog, tcl))
        assert reset_line_faults(verilog.replace("(sys_rst)", "(other)"), tcl), board
        for step in ("kl_global_lines_left", "kl_reset_on_global_line sys_rst"):
            for instead in ("", f"catch {{{step}}}", f"# {step}", f"{step}\n{step}"):
                assert reset_line_faults(verilog, tcl.replace(step, instead)), (board, instead)
    print(f"[constraints] the system reset of {len(boards)} boards on a checked global line PASS")


STUB = r'''
set emitted {}
set qs {boot_setting}
array set net_clock {system sys datapath milan audio audio tx_pll eth_tx}
array set cell_clock {to_eth eth to_sys sys to_milan milan to_audio audio}
proc get_nets {name} {return $name}
# a name that is a net's is no port's
proc get_ports {args} {
    set name [lindex $args end]
    if {[info exists ::net_clock($name)]} {return {}}
    return $name
}
proc get_pins {args} {return [lindex $args 1]}
proc get_clocks {args} {
    if {![llength $args]} {return {eth sys milan audio}}
    set name [lindex $args end]
    if {$name eq "rx"} {return eth}
    if {[info exists ::net_clock($name)]} {return $::net_clock($name)}
    if {[info exists ::cell_clock($name)]} {return $::cell_clock($name)}
    return {}
}
proc get_cells {args} {
    if {[string match *quasi_static* [lindex $args end]]} {return $::qs}
    return {to_eth to_sys to_milan to_audio}
}
proc all_inputs {} {return {reset_button}}
foreach command {set_false_path set_max_delay set_clock_groups set_multicycle_path} {
    proc $command {args} [format {lappend ::emitted [linsert $args 0 %s]} $command]
}
proc require {condition message} {
    if {![uplevel 1 [list expr $condition]]} {error $message}
}
'''


def test_scoped_exceptions() -> None:
    """Grade the Tcl against independently enumerated covered and excluded pairs."""
    script = STUB + "\nsource {" + str(ROOT / "sw/litex/clock_constraints.tcl") + "}\n" + r'''
kl_quasi_static_constraints
require {[lsearch -exact $emitted {set_multicycle_path 4 -setup -from boot_setting}] >= 0} "setup missing"
require {[lsearch -exact $emitted {set_multicycle_path 3 -hold -from boot_setting}] >= 0} "hold missing"
set qs {}; set emitted {}
kl_quasi_static_constraints
require {![llength $emitted]} "empty class emitted constraints"
milan_eth_constraints rx {system datapath} {audio}
foreach clock {sys milan} {
    foreach {from to} [list eth $clock $clock eth] {
        set bound [list set_max_delay 8.000 -datapath_only -from $from -to $to]
        require {[lsearch -exact $emitted $bound] >= 0} "bound missing"
        require {[lsearch -exact $emitted [list set_false_path -hold -from $from -to $to]] >= 0} "hold missing"
    }
}
require {[lsearch -exact $emitted {set_false_path -from {eth audio} -to to_eth}] >= 0} "eth scope wrong"
set part_scope {set_false_path -from {sys milan audio} -to {to_sys to_milan}}
require {[lsearch -exact $emitted $part_scope] >= 0} "part scope wrong"
require {[lsearch -exact $emitted {set_false_path -to to_audio}] >= 0} "other domain lost exception"
require {[lsearch -exact $emitted {set_false_path -from reset_button -to to_eth}] >= 0} "input exception lost"
require {[lsearch -exact $emitted {set_clock_groups -asynchronous -group eth -group audio}] >= 0} "audio group missing"
require {[llength $emitted] == 14} "unexpected constraints"
foreach command {{milan_eth_constraints wrong_port {system datapath} {audio}}
                 {milan_eth_constraints rx {wrong_clock datapath} {audio}}
                 {milan_eth_constraints rx {system datapath} {wrong_audio}}} {
    require {[catch $command message]} "missing clock accepted"
    require {[string match *expected*clock* $message]} "wrong refusal"
}
# an RGMII transmit clock, named by the net of its PLL, is bounded like the port's clock
set emitted {}
milan_eth_constraints {rx tx_pll} {system datapath} {audio}
foreach clock {sys milan} {
    foreach {from to} [list {eth eth_tx} $clock $clock {eth eth_tx}] {
        set bound [list set_max_delay 8.000 -datapath_only -from $from -to $to]
        require {[lsearch -exact $emitted $bound] >= 0} "transmit net bound missing"
    }
}
set cell_clock(to_sys) {sys milan}
require {[catch {milan_eth_constraints rx {system datapath} {audio}} message]} "ambiguous clock accepted"
puts {scoped exception and wrong-name controls PASS}
'''
    result = subprocess.run(["tclsh"], input=script, text=True, capture_output=True, timeout=30)
    # tclsh on stdin can continue after an error and exit zero.
    assert result.returncode == 0 and not result.stderr, result.stdout + result.stderr
    assert "controls PASS" in result.stdout, result.stdout
    print(result.stdout.strip())


def test_held_word() -> None:
    """The bits of a held word are bounded, and a build with other than the expected registers of one stops."""
    script = (HELD_WORD_STUB + "\nsource {" + str(ROOT / "sw/litex/clock_constraints.tcl") + "}\n" + r'''
kl_held_word_constraints oscillator 3
require {$emitted eq {{8.000 -datapath_only -from boot -to {a/D b/D c/D}}}} "wrong bound: $emitted"
foreach found {{} {a b} {a b c d}} {
    set marked $found
    set emitted {}
    require {[catch {kl_held_word_constraints oscillator 3} message]} "[llength $found] registers accepted"
    require {[string match "*expected 3 registers of a held word, got [llength $found]*" $message]} "wrong refusal"
    require {![llength $emitted]} "a bound after a refusal"
}
set marked {a b c}
require {[catch {kl_held_word_constraints renamed 3}]} "a net without a clock accepted"
puts {held word controls PASS}
''')
    result = subprocess.run(["tclsh"], input=script, text=True, capture_output=True, timeout=30, check=False)
    assert result.returncode == 0 and not result.stderr, result.stdout + result.stderr
    assert "controls PASS" in result.stdout, result.stdout
    print(result.stdout.strip())


HELD_WORD_STUB = r'''
set emitted {}
set marked {a b c}
proc get_nets {name} {return $name}
proc get_clocks {option net} {return [expr {$net eq "oscillator" ? "boot" : ""}]}
proc get_cells {args} {return [expr {"kl_held_word == TRUE" in $args ? $::marked : ""}]}
proc get_pins {args} {
    if {"REF_PIN_NAME == D" ni $args} {error "other pins than D"}
    return [lmap cell [lindex $args 1] {string cat $cell /D}]
}
proc set_max_delay {args} {lappend ::emitted $args}
proc require {condition message} {
    if {![uplevel 1 [list expr $condition]]} {error [uplevel 1 [list subst $message]]}
}
'''


SERVO_STUB = r'''
set emitted {}
set stages {sv/psrst_sync_r_reg[0] sv/psrst_sync_r_reg[1]}
array set clock_of {milan_pll milan {sv/psrst_sync_r_reg[0]/C} ps {sv/psrst_sync_r_reg[1]/C} ps}
array set async {{sv/psrst_sync_r_reg[0]} TRUE {sv/psrst_sync_r_reg[1]} TRUE}
array set d_net {{sv/psrst_sync_r_reg[0]/D} rst_n_inv {sv/psrst_sync_r_reg[1]/D} {sv/psrst_sync_r[0]}}
array set driver {rst_n_inv inv/O {sv/psrst_sync_r[0]} {sv/psrst_sync_r_reg[0]/Q}}
proc arg {words name} {return [lindex $words [expr {[lsearch -exact $words $name] + 1}]]}
proc object {words} {return [lindex [arg $words -of_objects] 0]}
proc get_nets {args} {
    if {"-of_objects" in $args} {return $::d_net([object $args])}
    return [lindex $args end]
}
proc get_clocks {args} {
    set object [lindex [lindex $args end] 0]
    if {[info exists ::clock_of($object)]} {return $::clock_of($object)}
    return {}
}
proc get_cells {args} {
    if {"-of_objects" in $args} {return [file dirname [object $args]]}
    if {[string match {*mmcm_servo/psrst_sync_r_reg\**} [arg $args -filter]]} {return $::stages}
    return {}
}
proc get_pins {args} {
    set object [object $args]
    switch -glob -- [arg $args -filter] {
        *IS_CLOCK* {return $object/C}
        *REF_PIN_NAME* {return $object/D}
        *DIRECTION* {return $::driver($object)}
    }
}
proc get_property {name object} {return $::async([lindex $object 0])}
proc set_false_path {args} {lappend ::emitted [linsert $args 0 set_false_path]}
proc require {condition message} {
    if {![uplevel 1 [list expr $condition]]} {error $message}
}
proc refused {pattern} {
    set ::emitted {}
    if {![catch {kl_servo_reset_sync_constraints milan_pll} message]} {error "accepted: $pattern"}
    if {![string match $pattern $message]} {error "wrong refusal: $message"}
    if {[llength $::emitted]} {error "refusal emitted $::emitted"}
}
'''


def test_servo_reset_sync() -> None:
    """#817: one cut, from the reset's clock into the first ASYNC_REG stage, or a refusal."""
    script = SERVO_STUB + "\nsource {" + str(ROOT / "sw/litex/clock_constraints.tcl") + "}\n" + r'''
set cut {set_false_path -from milan -to {sv/psrst_sync_r_reg[0]/D}}
kl_servo_reset_sync_constraints milan_pll
require {$emitted eq [list $cut]} "servo cut missing or widened: $emitted"
set emitted {}
set stages [lreverse $stages]
kl_servo_reset_sync_constraints milan_pll
require {$emitted eq [list $cut]} "stage order changed the cut: $emitted"
set full $stages
set stages [lrange $full 0 0]
refused {*expected two servo reset synchronizer flops*}
set stages [concat $full {sv/psrst_sync_r_reg[2]}]
refused {*expected two servo reset synchronizer flops*}
set stages $full
foreach value {FALSE {}} {
    set async(sv/psrst_sync_r_reg\[1\]) $value
    refused {*lacks ASYNC_REG*}
}
set async(sv/psrst_sync_r_reg\[1\]) TRUE
set driver(sv/psrst_sync_r\[0\]) other/Q
refused {*not a two-flop chain*}
set driver(sv/psrst_sync_r\[0\]) sv/psrst_sync_r_reg\[0\]/Q
foreach {first second} {milan milan ps other} {
    set clock_of(sv/psrst_sync_r_reg\[0\]/C) $first
    set clock_of(sv/psrst_sync_r_reg\[1\]/C) $second
    refused {*not one clock distinct from milan*}
}
array set clock_of {sv/psrst_sync_r_reg[0]/C ps sv/psrst_sync_r_reg[1]/C ps}
set emitted {}
require {[catch {kl_servo_reset_sync_constraints wrong_net} message]} "missing clock accepted"
require {[string match *expected*clock* $message] && ![llength $emitted]} "wrong refusal: $message"
puts {servo reset synchronizer cut and refusal controls PASS}
'''
    result = subprocess.run(["tclsh"], input=script, text=True, capture_output=True, timeout=30)
    # tclsh on stdin can continue after an error and exit zero.
    assert result.returncode == 0 and not result.stderr, result.stdout + result.stderr
    assert "controls PASS" in result.stdout, result.stdout
    print(result.stdout.strip())


def test_routed_timing() -> None:
    """The bridge's crossings have bounds, a missed setup or hold time ends the build, the coverage line counts."""
    script = STUB + "\nsource {" + str(ROOT / "sw/litex/clock_constraints.tcl") + "}\n" + r'''
rename get_cells stub_cells
set scan_ports {BSCANE2}
proc get_cells {args} {
    if {[string match *BSCANE2* [lindex $args end]]} {return $::scan_ports}
    return [stub_cells {*}$args]
}
set period 10.000
array set slack {max 0.041 min 0}
proc get_timing_paths {args} {return [lindex $args end]}
proc get_property {name object} {if {$name eq "SLACK"} {return $::slack($object)}; return $::period}
proc create_clock {args} {
    lappend ::emitted [linsert $args 0 create_clock]
    set ::net_clock([lindex $args 1]) [lindex $args 1]
}
kl_jtag_bridge_constraints system
foreach {from to bound} {
    jtag_update sys 10.000   sys jtag_tck 10.000   jtag_tck jtag_update 25.0
} {
    set wanted [list set_max_delay $bound -datapath_only -from $from -to $to]
    require {[lsearch -exact $emitted $wanted] >= 0} "$from to $to"
}
set period 20.000
set refused [catch {kl_jtag_bridge_constraints system} message]
require {$refused && [string match "*too slow*" $message]} "slow clock accepted"
set period 10.000; set scan_ports {}
require {[catch {kl_jtag_bridge_constraints system}]} "missing scan port accepted"

proc check_timing {args} {return $::report}
rename puts plain_puts
proc puts {text} {set ::printed $text}
set clean {
1. checking no_clock (0)
2. checking unconstrained_internal_endpoints (0)
 There are 0 input ports with no input delay specified.
 There is 1 input port with no input delay but user has a false path constraint. (MEDIUM)
 There are 0 ports with no output delay specified.}
set report $clean; kl_check_timing
require {$printed eq "TIMING COVERAGE: no_clock=0 unconstrained=0 inputs=0 outputs=0"} $printed
set report [string map {"no_clock (0)" "no_clock (81)" "endpoints (0)" "endpoints (162)"
    "are 0 input ports" "is 1 input port" "are 0 ports" "are 2 ports"} $clean]
kl_check_timing
require {$printed eq "TIMING COVERAGE: no_clock=81 unconstrained=162 inputs=1 outputs=2"} $printed
set report {}
require {[catch kl_check_timing]} "a report without counts accepted"
set report $clean
foreach {type refused} {max -0.001 min -0.001 max {} min {}} {
    set good $slack($type); set slack($type) $refused
    require {[catch kl_check_timing]} "a worst $type slack of '$refused' accepted"
    set slack($type) $good
}
plain_puts {bridge bounds, slack and coverage line PASS}
'''
    result = subprocess.run(["tclsh"], input=script, text=True, capture_output=True, timeout=30, check=False)
    # tclsh on stdin can continue after an error and exit zero.
    assert not result.returncode and not result.stderr, result.stdout + result.stderr
    assert result.stdout.splitlines()[-1] == "bridge bounds, slack and coverage line PASS", result.stdout
    print("[constraints] JTAG bridge bounds, slack and timing coverage line PASS")


def test_coverage_gate() -> None:
    """With `coverage`, only a log that says once that everything is timed is accepted."""
    with tempfile.TemporaryDirectory(prefix="coverage-log-") as tmp:
        path, bit = Path(tmp) / "vivado.log", Path(tmp) / "milan_jtag.bit"
        cases = (
            (FULL_COVERAGE, True),
            ("", False),
            (FULL_COVERAGE.replace("clock=0", "clock=81"), False),
            (FULL_COVERAGE.replace("outputs=0", "outputs=2"), False),
            (f"{FULL_COVERAGE}\n{FULL_COVERAGE}", False),
            ("puts " + FULL_COVERAGE, False),
        )
        for text, accepted in cases:
            path.write_text(f"INFO: routed\n{text}\n")
            bit.write_bytes(b"built")
            check_implementation_log(path)
            try:
                check_implementation_log(path, coverage=True)
            except RuntimeError:
                assert not accepted and not bit.exists(), text
            else:
                assert accepted and bit.exists(), text
    print("[constraints] timing coverage of the routed design in the log PASS")


def test_log_gate() -> None:
    """All rejected-constraint IDs quarantine bitstreams at every emitted severity."""
    with tempfile.TemporaryDirectory(prefix="constraint-log-") as tmp:
        path = Path(tmp) / "vivado.log"
        bits = [Path(tmp) / f"{board}.bit" for board in ("alinx_ax7101", "digilent_arty")]
        for bit in bits:
            bit.write_bytes(b"accepted build")
        path.write_text("# set_msg_config -id {Vivado 12-4739}\nINFO: build complete\n")
        check_implementation_log(path)
        assert all(bit.read_bytes() == b"accepted build" for bit in bits)
        for severity in ("WARNING", "CRITICAL WARNING", "ERROR"):
            for diagnostic in ("Vivado 12-4739", "Designutils 20-1307", "Vivado 12-5201"):
                payload = f"refused {severity} {diagnostic}".encode()
                for bit in bits:
                    bit.write_bytes(payload)
                path.write_text(f"{severity}: [{diagnostic}] planted refusal\n")
                try:
                    check_implementation_log(path)
                except RuntimeError as exc:
                    assert diagnostic in str(exc)
                else:
                    raise AssertionError(f"accepted {diagnostic}")
                assert not list(Path(tmp).glob("*.bit")), "refused bitstream remains discoverable"
                assert all(bit.with_suffix(".bit.rejected").read_bytes() == payload for bit in bits)
        for bit in bits:
            bit.write_bytes(b"unverifiable build")
        path.unlink()
        try:
            check_implementation_log(path)
        except FileNotFoundError:
            pass
        else:
            raise AssertionError("missing implementation log accepted")
        assert not list(Path(tmp).glob("*.bit")), "missing log left discoverable bitstream"
        assert all(bit.with_suffix(".bit.rejected").read_bytes() == b"unverifiable build"
                   for bit in bits)
        # An accepted retry keeps its new bitstream even with older rejected bytes.
        path.write_text("INFO: build complete\n")
        for bit in bits:
            bit.write_bytes(b"accepted retry")
        check_implementation_log(path)
        assert all(bit.read_bytes() == b"accepted retry" for bit in bits)
    # The log gate must dominate manifest publication for every build entry.
    tree = ast.parse((ROOT / "sw/litex/milan_soc.py").read_text())
    main = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "main")
    calls = [node for node in ast.walk(main) if isinstance(node, ast.Call)]
    checks = [node for node in calls if isinstance(node.func, ast.Name)
              and node.func.id == "check_implementation_log"]
    assert len(checks) == 1
    build = next(node for node in calls if isinstance(node.func, ast.Attribute)
                 and isinstance(node.func.value, ast.Name) and node.func.value.id == "builder"
                 and node.func.attr == "build")
    check = checks[0]
    assert check.lineno > build.lineno
    guard = next(node for node in main.body if isinstance(node, ast.If)
                 and any(item is check for item in ast.walk(node)))
    assert ast.unparse(guard.test) == "args.build", "log check is not common to every board"
    assert "gateware_dir" in ast.unparse(check) and "vivado.log" in ast.unparse(check)
    print("[constraints] implementation-log diagnostics, missing log and common build wiring PASS")


def test_live_wrong_name(vivado: str, checkpoint: Path, evidence_dir: Path | None) -> None:
    """Plant rejected XDC commands on a read-only checkpoint in a fresh run."""
    with tempfile.TemporaryDirectory(prefix="constraint-live-") as tmp:
        work = Path(tmp)
        (work / "wrong.xdc").write_text(
            "set_max_delay 8 -datapath_only -from [get_clocks wrong_clock_607] "
            "-to [get_clocks -of_objects [get_nets sys_clk]]\n"
            "set_clock_groups -asynchronous -group [get_clocks wrong_clock_607] "
            "-group [get_clocks -of_objects [get_nets sys_clk]]\n"
            "if {1} {set_false_path -from [get_clocks wrong_clock_607]}\n")
        script = work / "plant.tcl"
        script.write_text("set_param general.maxThreads 16\nopen_checkpoint {" + str(checkpoint.resolve()) +
                          "}\nread_xdc wrong.xdc\nquit\n")
        result = subprocess.run([vivado, "-mode", "batch", "-source", str(script)],
                                cwd=work, capture_output=True, text=True, timeout=600)
        assert result.returncode == 0, result.stdout[-4000:] + result.stderr
        log = work / "vivado.log"
        emitted = log.read_text()
        if evidence_dir is not None:
            evidence_dir.mkdir(parents=True, exist_ok=True)
            for name in ("vivado.log", "plant.tcl", "wrong.xdc"):
                (evidence_dir / name).write_bytes((work / name).read_bytes())
            (evidence_dir / "exit-code.txt").write_text(f"{result.returncode}\n")
        assert "[Vivado 12-4739]" in emitted and "[Designutils 20-1307]" in emitted
        assert "[Vivado 12-5201]" in emitted
        try:
            check_implementation_log(log)
        except RuntimeError as exc:
            assert "12-4739" in str(exc) and "20-1307" in str(exc)
            assert "12-5201" in str(exc)
            print(str(exc))
        else:
            raise AssertionError("live planted wrong clock name accepted")
    print("[constraints] live wrong clock and unsupported XDC control: vendor rc=0, build gate REFUSED")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vivado")
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--evidence-dir", type=Path)
    args = parser.parse_args()
    test_crg_clock_sources()
    test_crg_audio_rate()
    test_reset_line()
    test_generated_constraints()
    test_scoped_exceptions()
    test_held_word()
    test_servo_reset_sync()
    test_routed_timing()
    test_coverage_gate()
    test_log_gate()
    from test_shipping_clock_constraints import test_shipping_constraints
    test_shipping_constraints()
    if args.vivado or args.checkpoint:
        if not (args.vivado and args.checkpoint):
            parser.error("--vivado and --checkpoint are required together")
        test_live_wrong_name(args.vivado, args.checkpoint, args.evidence_dir)
