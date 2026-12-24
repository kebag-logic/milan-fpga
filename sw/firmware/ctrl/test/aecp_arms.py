# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Firmware AECP arms on the existing host harness."""
from __future__ import annotations
import sys
from pathlib import Path
from ctrl_build import (CTRL, HERE, ROOT, HARNESS, C_FLAGS, STACK, STACK_INCLUDE, STACK_TESTS, Tree, Outcome, Refusal,
                        run, source, stack_pin)
import fw_gtest

AECP_SOURCES = ("aecp.c", "aecp_commands.c", "aecp_maps.c", "aecp_image.c", "aecp_state.c")
#: The tests the work arm runs: the map edits' work counted (AECP_MAP_WORK; #904, #894).
WORK = "Core.MapEditWork*"
#: The test the work arm runs at every geometry KEY_GEOMETRIES names: every key a port accepts is its own, and each
#: edit's work 2 (n + R) (#894's ruling of 2026-11-14, item 2).
KEYS = "Core.EveryAcceptedMapKeyIsItsOwn"
#: Geometries the builder accepts past the checked-in ones, from the 8x8 configuration, each its talkers' channels:
#: 16 talkers of 4 channels, a geometry whose keys shared a slot under the former hash, and the builder's most, 16
#: talkers (endstation_builder.py, _streams), one of 8 channels, a Base format a Talker must list (Milan v1.2 6.3),
#: and 15 of 32.
KEY_GEOMETRIES = (("16x4", (4,) * 16), ("16x32", (8,) + (32,) * 15))


def key_geometry(out: Path, name: str, widths: tuple[int, ...]) -> Path:
    """The 8x8 configuration with one copy of its first talker for each of `widths`, of that many channels."""
    import copy
    import yaml
    raw = yaml.safe_load((ROOT / "configs/endstation_ax7101_8x8.yaml").read_text(encoding="utf-8"))
    first = raw["streams"]["talkers"][0]
    raw["streams"]["talkers"] = [dict(copy.deepcopy(first), name=f"Output {k}", channels=width)
                                 for k, width in enumerate(widths)]
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"keys-{name}.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    return path


def key_arms(tree: Tree) -> list[Outcome]:
    """KEYS in the work arm at every checked-in configuration and at each of KEY_GEOMETRIES."""
    configs = sorted((ROOT / "configs").glob("endstation_*.yaml"))
    configs += [key_geometry(tree.out / "keys", *shape) for shape in KEY_GEOMETRIES]
    return [core_arm(Tree(tree.src, tree.out / "keys" / config.stem, tree.reuse, tree.build, tree.stack), config,
                     mode="work", selected=KEYS) for config in configs]


#: The input-port tests run at every checked-in configuration (#584; Milan v1.2 5.3.3.8): each STREAM_PORT_INPUT owns a
#: mono AUDIO_CLUSTER as a controller reads it, and takes a REMOVE_AUDIO_MAPPINGS of a non-empty list.
INPUTS = "Inputs.*"


def input_arms(tree: Tree) -> list[Outcome]:
    """INPUTS at every checked-in configuration, each in its own output directory."""
    return [core_arm(Tree(tree.src, tree.out / "inputs" / config.stem, tree.reuse, tree.build, tree.stack), config,
                     selected=INPUTS) for config in sorted((ROOT / "configs").glob("endstation_*.yaml"))]


def saved_state(tree: Tree, config: Path, out: Path) -> tuple[list, list, list]:
    """Generate the F1 record geometry and bind its real host flash device."""
    sys.path.insert(0, str(ROOT / "sw/firmware/ctrl_nvm/test"))
    import nvm_bench
    shape = nvm_bench.shape_inputs(config, out / "shape")
    gen = out / "gen"
    nvm_bench.write_headers(gen, nvm_bench.shape_header(shape), shape.clock_hz)
    directory = tree.src.parent / "ctrl_nvm"  # the checkout's store, or a campaign's planted copy (#763)
    inc = [f"-I{gen}", f"-I{directory}", "-DAECP_TEST_NVM"]
    sources = [tree.src / "aecp/aecp_nvm.c", directory / "nvm_klj2.c", directory / "nvm_store.c"]
    return inc, sources, [directory / "host/nvm_fmodel.c"]


def mailbox_sources(tree: Tree, config: Path, interfaces: int, out: Path) -> tuple[list, list, list]:
    """Compile the adapter against the generated one- or two-interface contract."""
    from srp_arms import prepared
    variant, extra = prepared(tree, interfaces, out, config)
    sources = [tree.src / "aecp/aecp_mbx.c", tree.src / "aecp/aecp_face.c", tree.src / "loop/ctrl_loop.c",
               variant / "mbx/mbx.c"]
    host = [tree.src / "host" / name for name in ("mbx_model.c", "mbx_plat_host.c")]
    return [*extra, "-DAECP_TEST_MAILBOX"], sources, host


def application_sources(tree: Tree) -> tuple[list, list, list]:
    """Use the existing F0-F4 composition and the deferred AECP bridge."""
    from ctrl_build import PORTABLE
    from ctrl_arms import lwsrp_pin
    from srp_arms import LWSRP_SOURCES
    lw = ROOT / "third_party/lwSRP"
    lwsrp_pin(lw)
    inc = ["-DAECP_TEST_APP", "-DLWSRP_MILAN=1", f"-I{lw/'src/include'}", f"-I{lw/'src'}"]
    sources = [source(tree.src, tree.stack, n) for n in PORTABLE if n not in ("loop/ctrl_loop.c", "mbx/mbx.c")]
    sources += [tree.src / n for n in ("app/ctrl_app_aecp.c", "app/ctrl_app_srp.c", "srp/srp_mbx.c")]
    sources += [lw / "src" / n for n in LWSRP_SOURCES]
    return inc, sources, []


def core_arm(tree: Tree, config: Path, interfaces: int = 1, mode: str = "core",
             selected: str = "*", max_sinks: int | None = None) -> Outcome:
    """The protocol owner against explicit environment ports at either interface count. Every mode but "nobutton" builds
    with an identify button (CTRL_IDENTIFY_BUTTON), whose press sends IDENTIFY_NOTIFICATIONs; "nobutton" is the
    application arm as the FPGA images build it, without one."""
    button = mode != "nobutton"
    app = mode in ("app", "nobutton")
    debug = mode == "debug"
    work = mode == "work"
    mailbox = app or mode == "mailbox"
    nvm = app or mode == "nvm"
    out = tree.out / (f"aecp-{'mailbox' if mailbox else 'work' if work else 'core'}-{config.stem}-if{interfaces}"
                      + ("" if button else "-nobutton"))
    out.mkdir(parents=True, exist_ok=True)
    result = run([sys.executable, "-B", str(CTRL / "aecp/aecp_entity.py"),
                  str(config), "-o", str(out / "aecp_entity_gen.h")])
    if result.returncode:
        raise Refusal(result.stderr)
    inc = [f"-I{tree.src / 'aecp'}", f"-I{tree.stack / STACK_INCLUDE}", f"-I{HARNESS}",
           f"-I{out}", f"-I{tree.src / 'test'}", f"-DAECP_TEST_INTERFACES={interfaces}"]
    if max_sinks is not None:
        inc.append(f"-DACMP_MAX_SINKS={max_sinks}u")
    sources = [tree.src / "aecp" / n for n in AECP_SOURCES]
    host_sources = []
    groups = []
    if nvm:
        groups.append(saved_state(tree, config, out))
    if mailbox:
        groups.append(mailbox_sources(tree, config, interfaces, out))
    if app:
        groups.append(application_sources(tree))
    for extra, modules, host in groups:
        inc += extra
        sources += modules
        host_sources += host
    # THE SHAPES, from which aecp.c charges a refused attempt (ctrl_loop.h and the contract it includes; #894's
    # retry-cost ruling, item 1): after a mailbox group's, whose contract is its interfaces' own; with none, the
    # generated contract at the arm's interfaces (srp_arms.prepared), so the shape is its interfaces' as test_aecp.cpp
    # asserts. The debug arm's test configures one interface whatever the arm's count, so it keeps the tracked one's.
    contract = tree.src
    if not (mailbox or debug) and interfaces != 1:
        from srp_arms import prepared
        contract, _ = prepared(tree, interfaces, out / "contract", config)
    inc += [f"-I{contract / 'loop'}", f"-I{contract / 'mbx'}"]
    if debug:
        inc += ["-DCTRL_REENTRY_ASSERT"]
    if work:
        inc += ["-DAECP_MAP_WORK"]  # the map edits' work counted (aecp_maps.c), in this arm alone
    if button:
        inc += ["-DCTRL_IDENTIFY_BUTTON"]
    test_source = "test_aecp_debug.cpp" if debug else "test_aecp.cpp"
    try:
        objects = fw_gtest.compile_c(tree.build, C_FLAGS, inc, sources, out / "firmware", measured=not (debug or work))
        objects += fw_gtest.compile_c(tree.build, C_FLAGS, inc, host_sources, out / "host", measured=False)
        tests = fw_gtest.compile_tests(tree.build, [*inc, f"-I{STACK_TESTS}"], [HERE / test_source], out / "tests")
        exe = fw_gtest.link(tree.build, [*objects, *tests, fw_gtest.main_object(tree.build, out / "main")],
                            out / "suite")
        ok, log = fw_gtest.run_binary(exe, [f"--gtest_filter={selected}"])
    except fw_gtest.BuildError as error:
        raise Refusal(str(error)) from error
    (out / "run.log").write_text(log, encoding="utf-8")
    return Outcome(out.name, 0 if ok else 1, log)


def image_arm(tree: Tree, config: Path) -> Outcome:
    """Load every descriptor from a real generated shape and grade refusals."""
    out = tree.out / ("aecp-image-" + config.stem)
    out.mkdir(parents=True, exist_ok=True)
    result = run([sys.executable, "-B", str(CTRL / "aecp/aecp_entity.py"),
                  str(config), "-o", str(out / "aecp_entity_gen.h")])
    if result.returncode:
        raise Refusal(result.stderr)
    inc = [f"-I{tree.src / 'aecp'}", f"-I{tree.stack / STACK_INCLUDE}",
           f"-I{HARNESS}", f"-I{out}"]
    try:
        objects = fw_gtest.compile_c(tree.build, C_FLAGS, inc,
                                     [tree.src / "aecp/aecp_image.c"], out / "firmware")
        tests = fw_gtest.compile_tests(tree.build, inc, [HERE / "test_aecp_image.cpp"], out / "tests")
        exe = fw_gtest.link(tree.build, [*objects, *tests, fw_gtest.main_object(tree.build, out / "main")],
                            out / "suite")
        ok, log = fw_gtest.run_binary(exe)
    except fw_gtest.BuildError as error:
        raise Refusal(str(error)) from error
    (out / "run.log").write_text(log, encoding="utf-8")
    return Outcome(out.name, 0 if ok else 1, log)


#: The mailbox tests run at the 8x8 shape at one interface: the notices a datapath reset leaves, where the most is its
#: own descriptors' (aecp.h, AECP_NOTICES_MOST; #894's held-egress ruling, item (b)(iv)), and THE RETRY's
#: round's refused attempts charged at its shape's cost beside its shape's cold start (THE SHAPES; the retry-cost
#: ruling, item 1).
EIGHT_ONE = ("Mailbox.EveryNotice*:Mailbox.ARefusedAttemptIsChargedToItsRound:"
             "Mailbox.ARoundWithRoomPastARefusalGoesOnToTheNextPort")
#: The application test of every STREAM_OUTPUT's GET_STREAM_INFO, its Talker's address and its Listener's
#: registration, run at the 8x8 shape at one interface too, beside the shipping shape's full application (#943).
OUTPUTS = "AppOutputs.*"
REGISTERED_INPUT = "App.InputInfoCarriesItsRegisteredTalkersLatencyAndFailure"
#: The local IDENTIFY's tests, run once more as the FPGA images build them, without an identify button
NO_BUTTON = "Core.*Identify*"


def all_arms(tree: Tree) -> list[Outcome]:
    """Full application on both contracts, plus every builder image and the debug guard; and at the 8x8 shape at one
    interface, the mailbox tests that read its own costs and counts (EIGHT_ONE) and the application's stream
    information tests (OUTPUTS and REGISTERED_INPUT) with ACMP sized to that fixture's nine sinks."""
    shipping = ROOT / "configs/endstation_ax7101_1x1_tdm8.yaml"
    eight = ROOT / "configs/endstation_ax7101_8x8.yaml"
    results = [core_arm(tree, shipping, i, mode="app") for i in (1, 2)]
    results.append(core_arm(tree, eight, 1, mode="mailbox", selected=EIGHT_ONE))
    # Eight audio sinks and one clock sink exactly fill this ACMP configuration.
    results.append(core_arm(Tree(tree.src, tree.out / "outputs", tree.reuse, tree.build, tree.stack), eight, 1,
                            mode="app", selected=OUTPUTS + ":" + REGISTERED_INPUT, max_sinks=9))
    results.append(core_arm(tree, shipping, 1, mode="nobutton", selected=NO_BUTTON))
    results += [image_arm(tree, p) for p in sorted((ROOT / "configs").glob("endstation_*.yaml"))]
    results += input_arms(tree)
    if not tree.build.coverage:
        results.append(core_arm(Tree(tree.src, tree.out / "debug", tree.reuse, tree.build, tree.stack), shipping,
                                mode="debug"))
        results.append(core_arm(Tree(tree.src, tree.out / "work", tree.reuse, tree.build, tree.stack), shipping,
                                mode="work", selected=WORK))
        results += key_arms(tree)
    return results


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--config", type=Path, default=ROOT / "configs/endstation_ax7101_1x1_tdm8.yaml")
    parser.add_argument("--coverage", action="store_true")
    parser.add_argument("--asan", action="store_true")
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--core", action="store_true")
    parser.add_argument("--mailbox", action="store_true")
    parser.add_argument("--nvm", action="store_true")
    parser.add_argument("--filter", default="*")
    parser.add_argument("--app", action="store_true")
    parser.add_argument("--work", action="store_true")
    parser.add_argument("--keys", action="store_true", help="KEYS at every checked-in configuration and KEY_GEOMETRIES")
    parser.add_argument("--inputs", action="store_true", help="INPUTS at every checked-in configuration (#584)")
    parser.add_argument("--interfaces", type=int, choices=(1, 2), default=1)
    parser.add_argument("--nobutton", action="store_true", help="--app without an identify button (the FPGA images)")
    parser.add_argument("--stack", type=Path, default=STACK, help="the tsn-c-stack checkout (default: the submodule)")
    args = parser.parse_args()
    try:
        print(f"tsn-c-stack at {stack_pin(args.stack.resolve())}", flush=True)
    except Refusal as exc:
        print(f"REFUSED: {exc}")
        raise SystemExit(2) from exc
    build = fw_gtest.Build(coverage=args.coverage, address_sanitizer=args.asan, jobs=4)
    tree = Tree(CTRL, args.output, args.output / "reuse", build, args.stack.resolve())
    if args.keys or args.inputs:
        results = key_arms(tree) if args.keys else input_arms(tree)
        for outcome in results:
            print(f"{outcome.arm}: rc {outcome.rc}\n{outcome.log}")
        raise SystemExit(max(outcome.rc for outcome in results))
    modes = ("app", "nobutton", "debug", "mailbox", "nvm", "core", "work")
    mode = next((n for n in modes if getattr(args, n)), "image")
    result = (image_arm(tree, args.config) if mode == "image" else
              core_arm(tree, args.config, args.interfaces, mode, args.filter))
    print(result.log)
    raise SystemExit(result.rc)
