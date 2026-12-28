# SPDX-License-Identifier: CERN-OHL-W-2.0
"""#607: inspect constraints emitted by real shipping AX7101 elaborations,
including #395's timing-grade hooks and #817's servo reset synchronizer
cut in the same build Tcl. Both AX7101 configs ship the split placement
since the flip (#665), elaborated with a synthetic platform image the
split control memory accepts; the all-fabric release build is elaborated
too, so both placements' constraints stay gated."""

import argparse
import importlib.abc
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Any
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sw/litex"))


class FirmwareDataRefused(importlib.abc.MetaPathFinder):
    """Refuse LiteX's firmware data packages, which the pinned elaborate install lacks."""

    def find_spec(self, name: str, path: Any = None, target: Any = None) -> None:
        """Fail any pythondata_software_* import and defer every other module."""
        if name.startswith("pythondata_software_"):
            raise ImportError(f"{name}: sw/litex/litex_pins.txt installs no firmware data package")
        return None


def assert_timing_grade_hooks(commands: list[str]) -> None:
    """#395's hooks as the SoC-built toolchain emitted them (R382-4 S1): the
    grade is configured before placement and reported on the routed design
    before the bitstream is written."""
    def lines(prefix: str) -> list[int]:
        """Indices of the commands starting with `prefix`."""
        return [i for i, line in enumerate(commands) if line.startswith(prefix)]

    configure, reports = lines("kl_timing_grade_configure "), lines("kl_timing_grade_reports ")
    assert len(configure) == 1, f"timing grade configure missing or duplicated: {configure}"
    assert len(reports) == 1, f"timing grade reports missing or duplicated: {reports}"
    place, route, written = lines("place_design"), lines("route_design"), lines("write_bitstream ")
    assert place and route and written, "shipping Tcl lacks place, route or bitstream"
    assert configure[0] < place[0], "timing grade configured after placement"
    assert route[-1] < reports[0] < written[0], "timing grade reports outside routed pre-bitstream"


def check_live_switch(generated: dict[str, Any], index: int, mii_live_switch: bool) -> None:
    """The Ethernet hook and the GMII/MII live switch's artefacts, in a shipping build (none of them, #1058) or in
    the deferred live-switch build (every one). `generated`: the hook, the main-PLL clock names, the Tcl
    commands, the XDC, the top-level Verilog and the datapath's GPTP_MII_SWITCH_P (0 when unset)."""
    hook, clocks, commands = generated["hook"], generated["clocks"], generated["commands"]
    xdc, top = generated["xdc"], generated["top"]
    mii = {"the RX/TX clock groups": f"-group [get_clocks -of_objects [get_ports eth_clocks{index}_tx]]" in xdc,
           "the MII output delays": f"kl_mii_output_delays {index}" in commands,
           "the MII path check": f"kl_check_mii_paths {index}" in commands,
           "TX_CLK's route to the clock select": "get_pins eth_tx_bufgctrl/I1" in xdc,
           "TX_CLK's period": f"create_clock -name eth_clocks{index}_tx -period 40.0" in xdc,
           "the transmit clock select": "eth_tx_bufgctrl" in top,
           "the datapath's switch": generated["switch"] == 1}
    if not mii_live_switch:
        # #1058: the deferred GMII/MII live switch is in no shipping image. The hook bounds RX_CLK alone, as
        # LiteEth's GMII PHY clocks both domains by it, and nothing of the switch is elaborated.
        assert hook.startswith(f"milan_eth_constraints eth_clocks{index}_rx [list {' '.join(clocks)}] [list "), hook
        present = [what for what, found in mii.items() if found]
        assert not present, f"the shipping image elaborates the deferred live switch: {present}"
        return
    # #1032, deferred to #1058: under MII the PHY clocks its transmit domain by TX_CLK too, so the hook bounds both
    # pads' clocks as Ethernet clocks, and every MII constraint is in place.
    eth = f"[list eth_clocks{index}_rx eth_clocks{index}_tx]"
    assert hook.startswith(f"milan_eth_constraints {eth} [list {' '.join(clocks)}] [list "), hook
    missing = [what for what, found in mii.items() if not found]
    assert not missing, f"the live-switch build lacks {missing}"
    subprocess.run(["tclsh", ROOT / "sw/litex/test_mii_output_timing.tcl"], check=True)


def elaborate_shipping(config: str, port: str, output: Path, placement: str | None = None,
                       mii_live_switch: bool = False) -> None:
    """Run the real main/Builder path without firmware inputs, observing its generated files, at the config's
    own control placement or at `placement`; with `mii_live_switch`, the deferred GMII/MII build (#1058)."""
    # The hosted elaborate job installs only sw/litex/litex_pins.txt, so this
    # probe must not reach a firmware data package on any interpreter (#607 F2).
    sys.meta_path.insert(0, FirmwareDataRefused())
    import endstation_builder as eb
    import milan_soc
    from litex.build.xilinx.vivado import XilinxVivadoToolchain

    cfg = ROOT / "configs" / f"endstation_{config}.yaml"
    eb.build(cfg, ROOT / "sw/builder/out", placement=placement, mii_live_switch=mii_live_switch)
    params = ROOT / "sw/builder/out" / cfg.stem / "soc_params.json"
    argv = json.loads(params.read_text())["argv"]
    if "--ctrl-firmware" in argv:
        # a split build reads its platform image: the synthetic one builder gate 23m
        # gives the SoC stands in, so no firmware is built here either
        import test_ctrl_memory as t
        stage = {"ax7101_1x1_tdm8": t.STAGE_1X1, "ax7101_8x8": t.STAGE_8X8}[config]
        output.parent.mkdir(parents=True, exist_ok=True)
        argv[argv.index("--ctrl-firmware") + 1] = str(t.elf(output.parent, t.GOOD._replace(stage=stage)))
    argv += ["--entity-gen-dir", str(ROOT / "configs/generated" / cfg.stem),
             "--eth-port", port, "--no-compile-software", "--no-compile-gateware",
             "--vivado-max-threads", "16", "--output-dir", str(output)]
    observed = []
    includes = []

    class InspectBuilder(milan_soc.Builder):
        def _generate_includes(self, with_bios: bool = True) -> None:
            """Write the SoC headers, omitting only the firmware make inputs."""
            # LiteX resolves the picolibc and compiler-rt data packages for the
            # BIOS make variables before it writes the gateware. No firmware is
            # built here, and the gateware Tcl/XDC do not read those files.
            includes.append(with_bios)
            super()._generate_includes(with_bios=False)

        def build(self, **kwargs: Any) -> Any:
            """Inspect the namespace and files returned by the actual builder."""
            assert kwargs.get("run") is False, "shipping probe must not run implementation"
            assert not self.compile_software, "shipping probe must not compile firmware"
            namespace = super().build(**kwargs)
            assert includes == [True], f"builder bypassed the probed include step: {includes}"
            # Use the actual main-PLL output objects, independently of the
            # hook's eth_bounded_clocks list and of generated name spellings.
            clocks = [namespace.get_name(self.soc.crg.pll.clkouts[i].clk) for i in (0, 1)]
            directory = Path(self.gateware_dir)
            tcl = (directory / "alinx_ax7101.tcl").read_text()
            xdc = (directory / "alinx_ax7101.xdc").read_text()
            commands = [line.strip() for line in tcl.splitlines()
                        if line.strip() and not line.lstrip().startswith("#")]
            hooks = [line for line in commands if line.startswith("milan_eth_constraints ")]
            assert len(hooks) == 1, f"shipping Ethernet hook missing or duplicated: {hooks}"
            # The datapath's own parameter, as elaborated, independently of how Verilog spells it.
            datapath = [s for s in self.soc._fragment.specials if getattr(s, "of", None) == "milan_datapath"]
            assert len(datapath) == 1, f"milan_datapath missing or duplicated: {len(datapath)}"
            switch = [item.value.value for item in datapath[0].items
                      if getattr(item, "name", None) == "GPTP_MII_SWITCH_P"]
            check_live_switch({"hook": hooks[0], "clocks": clocks, "commands": commands, "xdc": xdc,
                               "top": (directory / "alinx_ax7101.v").read_text(),
                               "switch": switch[0] if switch else 0}, int(port[1:]) - 1, mii_live_switch)

            synth = next(i for i, line in enumerate(commands) if line.startswith("synth_design "))
            optimize = next(i for i, line in enumerate(commands) if line.startswith("opt_design "))
            assert synth < commands.index(hooks[0]) < optimize, "shipping hook outside pre-optimize"
            # #817: the servo reset synchronizer cut names the milan PLL output.
            servo = [line for line in commands if line.startswith("kl_servo_reset_sync_constraints")]
            assert servo == [f"kl_servo_reset_sync_constraints {clocks[1]}"], \
                f"shipping servo reset synchronizer hook missing, duplicated or renamed: {servo}"
            sources = [i for i, line in enumerate(commands)
                       if line.startswith("source ") and line.endswith("clock_constraints.tcl}")]
            assert len(sources) == 1, f"constraint Tcl sourced {len(sources)} times"
            assert synth < sources[0] < commands.index(servo[0]) < optimize, \
                "servo reset synchronizer hook outside pre-optimize"
            assert_timing_grade_hooks(commands)
            assert not any("mr_ff" in line and not line.lstrip().startswith("#")
                           for line in xdc.splitlines()), "generic MultiReg false path in shipping XDC"
            assert not list(directory.glob("*.bit")), "elaboration produced a bitstream"
            observed.append(f"{hooks[0]}; {servo[0]}")
            return namespace

    # Even an accidental change to Builder's run handling cannot launch Vivado.
    with patch.object(milan_soc, "Builder", InspectBuilder), \
         patch.object(XilinxVivadoToolchain, "run_script",
                      side_effect=AssertionError("vendor run forbidden in shipping probe")), \
         patch.object(sys, "argv", [str(ROOT / "sw/litex/milan_soc.py"), *argv]):
        milan_soc.main()
    assert len(observed) == 1, "shipping probe never inspected generated files"
    at = placement or eb.load_config(str(cfg))["control"]["placement"]
    shape = " live-switch" if mii_live_switch else ""
    print(f"[constraints] shipping {config} {port} {at}{shape}: {observed[0]} PASS")


def test_shipping_constraints() -> None:
    """Both shipping shapes and either configured GMII port must emit the bound, and so must
    the all-fabric release build (the 1x1 config at control.placement: all-fabric)."""
    cases = [(config, port, None, False) for config in ("ax7101_1x1_tdm8", "ax7101_8x8") for port in ("e1", "e2")]
    cases += [("ax7101_1x1_tdm8", port, "all-fabric", False) for port in ("e1", "e2")]
    # #1058: the deferred live switch's MII constraints, elaborated once
    cases += [("ax7101_1x1_tdm8", "e1", None, True)]
    with tempfile.TemporaryDirectory(prefix="shipping-constraints-") as tmp:
        for config, port, placement, live in cases:
            command = [sys.executable, "-B", str(Path(__file__).resolve()),
                       "--config", config, "--port", port,
                       "--output-dir", str(Path(tmp) / f"{config}-{port}-{placement or 'own'}-{int(live)}" / "soc")]
            command += ["--placement", placement] if placement else []
            command += ["--experimental-mii-live-switch"] if live else []
            result = subprocess.run(command, cwd=ROOT / "sw/litex",
                                    env=dict(os.environ, PYTHONHASHSEED="0"),
                                    text=True, capture_output=True, timeout=600)
            assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-4000:]
            markers = [line for line in result.stdout.splitlines()
                       if line.startswith("[constraints] shipping ")]
            assert len(markers) == 1 and markers[0].endswith(" PASS"), result.stdout[-4000:]
            print(markers[0])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", choices=("ax7101_1x1_tdm8", "ax7101_8x8"))
    parser.add_argument("--port", choices=("e1", "e2"))
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--placement", choices=("all-fabric", "split"))
    parser.add_argument("--experimental-mii-live-switch", action="store_true")
    args = parser.parse_args()
    if args.config or args.port or args.output_dir:
        if not (args.config and args.port and args.output_dir):
            parser.error("--config, --port and --output-dir are required together")
        elaborate_shipping(args.config, args.port, args.output_dir, args.placement, args.experimental_mii_live_switch)
    else:
        test_shipping_constraints()
