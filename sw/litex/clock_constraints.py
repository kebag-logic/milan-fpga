# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Repository-owned Ethernet exception scoping and implementation-log gate (#607)."""

from pathlib import Path
import re
from typing import Any

from litex.build.xilinx.vivado import XilinxVivadoToolchain


class BoundedEthVivadoToolchain(XilinxVivadoToolchain):
    """Replace only the generic MultiReg exception when bounded GMII is present."""

    bounded_eth = False

    def _build_false_path_constraints(self) -> None:
        super()._build_false_path_constraints()
        if not self.bounded_eth:
            return
        # LiteX has no public selector for this exception. Keep its remaining
        # constraints, and refuse an upstream template change instead of silently
        # retaining a false path that outranks the Ethernet max delay.
        commands = self.platform.constraint_manager.platform_commands
        generic = ("set_false_path -quiet "
                   "-to [get_cells -hierarchical -filter {{mr_ff == TRUE}}]", {})
        if commands.count(generic) != 1:
            raise RuntimeError("#607: unsupported LiteX MultiReg constraint template")
        commands.remove(generic)


def _source_hooks(platform: Any) -> None:
    """Source the hook Tcl once, before the first command that calls it."""
    source = "source {{%s}}" % Path(__file__).resolve().with_suffix(".tcl")
    if source not in platform.toolchain.pre_optimize_commands:
        platform.toolchain.pre_optimize_commands.append(source)


def add_quasi_static_constraints(platform: Any) -> None:
    """Run conditional class constraints as Tcl after synthesis, before optimize."""
    _source_hooks(platform)
    platform.toolchain.pre_optimize_commands.append("kl_quasi_static_constraints")


def add_servo_reset_constraints(platform: Any, crg: Any) -> None:
    """Cut the servo's milan-reset arrival at its PS-clock synchronizer (#817)."""
    _source_hooks(platform)
    platform.toolchain.pre_optimize_commands.add(
        "kl_servo_reset_sync_constraints {milan}", milan=crg.milan_pll_clk)


def add_eth_constraints(platform: Any, crg: Any, eth_rx: Any, eth_tx: Any = None) -> None:
    """Resolve real clock nets through the namespace, including optional domains. `eth_tx` is the PHY's own
    transmit clock pad where it clocks the transmit domain too (MII under the GMII/MII PHY, #1032): its clock is an
    Ethernet clock beside RXC's."""
    toolchain = platform.toolchain
    if not isinstance(toolchain, BoundedEthVivadoToolchain):
        raise RuntimeError("#607: bounded GMII needs the scoped MultiReg toolchain")
    toolchain.bounded_eth = True
    # _CRG records these at create_clkout, before synthesis can discard an
    # unused buffered alias (the DDR sys4x aliases disappear in some builds).
    clocks = crg.eth_bounded_clocks
    other = crg.eth_async_clocks
    signals = {"eth": eth_rx}
    eth_ports = "{eth}"
    if eth_tx is not None:
        signals["eth_tx"] = eth_tx
        eth_ports = "[list {eth} {eth_tx}]"
    for index, clock in enumerate(clocks + other):
        signals[f"clk{index}"] = clock
    part_nets = " ".join("{clk%d}" % n for n in range(len(clocks)))
    other_nets = " ".join("{clk%d}" % n for n in range(len(clocks), len(clocks) + len(other)))
    toolchain.pre_optimize_commands.add(
        "milan_eth_constraints " + eth_ports + " [list " + part_nets + "] [list " + other_nets + "]", **signals)
    toolchain.bitstream_commands.append(
        "report_clock_interaction -delay_type min_max -file {build_name}_clock_interaction.rpt")
    toolchain.bitstream_commands.append(
        "report_exceptions -file {build_name}_exceptions.rpt")


def add_rgmii_constraints(platform: Any, crg: Any, port: int) -> None:
    """The pin timing of one RGMII port, and the bounded crossings of its receive and transmit clocks."""
    clock_pads = platform.lookup_request("eth_clocks", port)
    add_eth_constraints(platform, crg, clock_pads.rx, crg.rgmii_tx_pll_clk)
    platform.toolchain.pre_optimize_commands.append(f"kl_rgmii_constraints {port}")


def add_boot_clock_constraints(platform: Any, boot_net: Any, clock_pad: Any) -> None:
    """Cut the clock starter's `running` where it enters the reset chain of the PLL that `clock_pad` feeds."""
    _source_hooks(platform)
    platform.toolchain.pre_optimize_commands.add(
        "kl_boot_clock_constraints {boot} {pad}", boot=boot_net, pad=clock_pad)


def add_held_word_constraints(platform: Any, source_clock: Any, width: int) -> None:
    """Bound the `width` bits of a held word (held_word_crossing.py) that `source_clock` sets."""
    _source_hooks(platform)
    platform.toolchain.pre_optimize_commands.add(
        f"kl_held_word_constraints {{source}} {width}", source=source_clock)


def add_jtag_bridge_constraints(platform: Any, bridge_clock: Any) -> None:
    """The scan clocks of the JTAG register bridge, and a bound on each of its crossings."""
    _source_hooks(platform)
    platform.toolchain.pre_optimize_commands.add("kl_jtag_bridge_constraints {bridge}", bridge=bridge_clock)


def add_timing_check(platform: Any, management_port: int) -> None:
    """End a build that misses its timing before it writes a bitstream.

    The build log then has the coverage of that timing, for `check_implementation_log(path, coverage=True)`.

    The management pins of the port have no timing, on purpose; they get an exception, so that no other pin hides.
    """
    _source_hooks(platform)
    platform.toolchain.pre_optimize_commands.append(f"kl_management_pin_constraints {management_port}")
    platform.toolchain.bitstream_commands.append("kl_check_timing")


#: What `kl_check_timing` prints for a design in which everything is timed or has an exception.
FULL_COVERAGE = "TIMING COVERAGE: no_clock=0 unconstrained=0 inputs=0 outputs=0"


def check_implementation_log(path: Path, *, coverage: bool = False) -> None:
    """Refuse missing logs and emitted constraint-application diagnostics on every board.

    With `coverage` also refuse a log that does not say, once, that the routed design is fully covered.
    """
    pattern = re.compile(r"^(?:CRITICAL WARNING|WARNING|ERROR):\s+"
                         r"\[(?:Vivado 12-(?:4739|5201)|Designutils 20-1307)\]")
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        findings = [(number, line.strip()) for number, line in enumerate(lines, 1) if pattern.match(line)]
        if findings:
            details = "\n".join(f"{path}:{number}: {line}" for number, line in findings)
            raise RuntimeError("constraint application failed (#607):\n" + details)
        covered = [line.strip() for line in lines if line.startswith("TIMING COVERAGE:")]
        if coverage and covered != [FULL_COVERAGE]:
            raise RuntimeError(f"{path}: the routed design is not fully timed: {covered or 'no coverage line'}")
    except (OSError, RuntimeError):
        # write_bitstream has already run. Keep refused bytes for diagnosis,
        # outside deploy.sh's newest-*.bit discovery, including on a rebuild.
        for bitstream in path.parent.glob("*.bit"):
            rejected = bitstream.with_suffix(".bit.rejected")
            bitstream.replace(rejected)
            print(f"[constraints] quarantined {bitstream} as {rejected}")
        raise
    print(f"[constraints] {path}: no 12-4739, 20-1307 or 12-5201 diagnostics")
