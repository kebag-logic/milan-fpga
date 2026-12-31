# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""plat_arms.py - the split platform's arms of the control-plane firmware's host test (#665).

  plat      the CSR window, the console and the MMIO platform, each on its own
            host bus (test_plat.cpp, test_plat_mmio.cpp); the CSR window and the
            console under AddressSanitizer, whose report fails the test it is in;
  platboot  the boot and composition of ctrl_plat.c, at the shipping shape with
            one and with two AVB interfaces, on the mailbox model, F1's flash
            model and the host bus (test_plat_boot.cpp), and the PHY poll on a
            pin-level Clause-22 peer behind that bus, alone and composed
            (test_plat_phy.cpp, #919);
  plattrace the CSR initialisation against milan_baremetal.c's own, compiled on
            the host as builder gate 35 compiles it, for every shipped config,
            with its planted controls (plat_trace.py);
  platmap   ctrl_plat_gen.py's bus map and the PHY's rows (#919): all three
            give their addresses, none gives 0 for each (no MDIO, so the poll
            arms nothing), some but not all are refused, naming what is missing;
            and THE SPEEDS' constant (#1032): the SoC's own spelling of it turns
            CTRL_PLAT_MAC_100 on, its absence off, the SoC states it once and on
            the MII-capable MAC alone, and the image's main() hands the boot the
            map's PHY bus (plat_main_probe.c); and the window's two bases
            (CHI-S03), the contract's offsets from milan_csr's base, a mailbox
            region elsewhere and a window base off its alignment refused.
"""
from __future__ import annotations

import ast
import dataclasses
import os
import sys
from pathlib import Path

from ctrl_build import (C_FLAGS, CTRL, HERE, HOST, NVM_DIR, PLAT_INCLUDE_DIRS, PORTABLE, ROOT, STACK_TESTS, Outcome,
                        Refusal, Tree, compile_c, compile_tests, execute, link, run, source)
import fw_gtest

#: The shape the boot arm is generated for: the shipping 1x1.
SHIPPING = ROOT / "configs/endstation_ax7101_1x1_tdm8.yaml"
#: The platform's sources each arm measures.
CSR_CONSOLE = ("plat/ctrl_plat_csr.c", "plat/ctrl_plat_console.c")
#: The PHY poll (#919), which reads the saved-state store's step and its generated shape, so the arms that compose
#: the store build it: platboot, which also runs its own suite (test_plat_phy.cpp), and platrv32.
PHY = "plat/ctrl_plat_phy.c"


def nvm_tree(tree: Tree) -> Path:
    """The saved-state store beside the tree: a campaign's planted copy (aecp_mutants.py copies it), else the
    checkout's (ctrl_mutants.py copies the ctrl tree alone)."""
    beside = tree.src.parent / "ctrl_nvm"
    return beside if beside.is_dir() else NVM_DIR


def arm_plat(tree: Tree) -> Outcome:
    """The CSR window and the console on the host bus, under AddressSanitizer: a received line is external input,
    so a read past what the console holds aborts the run, and the harness's signal handler names the test it was in
    (fw_gtest_main.cpp), as nvm_bench runs its prefix binary. The MMIO platform over a host array, without it: its
    planted neighbour accesses stay inside that array, and are caught by their checks' words."""
    inc = tuple(f"-I{tree.src / d}" for d in PLAT_INCLUDE_DIRS)
    sanitized = dataclasses.replace(tree, build=dataclasses.replace(tree.build, address_sanitizer=True))
    objs = compile_c(sanitized, [tree.src / n for n in CSR_CONSOLE], "plat", inc)
    exe = link(sanitized, "test_plat", objs + compile_tests(sanitized, ("plat_bus.cpp", "test_plat.cpp"),
                                                            "plat/tests", inc))
    ok, log = fw_gtest.run_binary(exe, env={**os.environ, "ASAN_OPTIONS": "abort_on_error=1"})
    units = Outcome("plat", 0 if ok else 1, log)
    mmio = compile_c(tree, [tree.src / "plat/litex_vexii/ctrl_plat_mmio.c"], "plat/mmio", inc)
    platform = execute("plat", link(tree, "test_plat_mmio", mmio + compile_tests(
        tree, ("test_plat_mmio.cpp",), "plat/mmio/tests", inc)))
    return Outcome("plat", max(units.rc, platform.rc), f"{units.log}\n{platform.log}")


def generated(tree: Tree, config: Path, out: Path) -> list[str]:
    """The shape's generated headers: the entity, the AEM image, the platform policy and F1's record geometry."""
    sys.path.insert(0, str(NVM_DIR / "test"))
    import nvm_bench  # noqa: E402
    for argv in ([str(CTRL / "adp/adp_entity.py"), str(config), "-o", str(out / "adp_entity_gen.h")],
                 [str(CTRL / "aecp/aecp_entity.py"), str(config), "-o", str(out / "aecp_entity_gen.h")],
                 [str(CTRL / "plat/ctrl_plat_gen.py"), "policy", str(config),
                  "-o", str(out / "ctrl_plat_policy_gen.h")]):
        result = run([sys.executable, "-B", *argv])
        if result.returncode:
            raise Refusal(f"{Path(argv[0]).name}: {result.stdout}{result.stderr}")
    try:
        shape = nvm_bench.shape_inputs(config, out / "shape")
    except nvm_bench.Refusal as exc:
        raise Refusal(str(exc)) from exc
    nvm_bench.write_headers(out / "gen", nvm_bench.shape_header(shape),
                            shape.clock_hz)
    return [f"-I{out}", f"-I{out / 'gen'}"]


def split_link_reset() -> int:
    """milan_mac_link_status's reset on the shipping board where firmware owns the PHY, the split's (#972): read from
    sw/litex/mac_link_status.py, which milan_soc.py's MilanMAC resets the word from, so the PHY suites start where the
    gateware does."""
    sys.path.insert(0, str(ROOT / "sw/litex"))
    import mac_link_status  # noqa: E402
    return mac_link_status.word_reset("gmii", fw_link_owner=True)


def arm_platboot(tree: Tree, interfaces: int, config: Path = SHIPPING) -> Outcome:
    """ctrl_plat.c's boot and composition at one shape, one or two interfaces."""
    from aecp_arms import AECP_SOURCES
    from ctrl_arms import lwsrp_pin
    from srp_arms import LWSRP_SOURCES, prepared
    out = tree.out / f"platboot-{config.stem}-if{interfaces}"
    variant, inc = prepared(tree, interfaces, out, config)
    inc += [f"-I{variant / d}" for d in ("aecp", *PLAT_INCLUDE_DIRS)] + generated(tree, config, out)
    lw = ROOT / "third_party/lwSRP"
    lwsrp_pin(lw)
    inc += ["-DLWSRP_MILAN=1", f"-I{lw / 'src/include'}", f"-I{lw / 'src'}"]
    store = nvm_tree(tree)
    firmware = [source(variant if n.startswith("mbx/") else tree.src, tree.stack, n) for n in PORTABLE]
    firmware += [tree.src / "aecp" / n for n in (*AECP_SOURCES, "aecp_mbx.c", "aecp_face.c", "aecp_nvm.c")]
    firmware += [tree.src / n for n in ("app/ctrl_app_aecp.c", "app/ctrl_app_srp.c", "srp/srp_mbx.c",
                                        "plat/ctrl_plat.c", *CSR_CONSOLE, PHY)]
    firmware += [store / "nvm_klj2.c", store / "nvm_store.c"]
    models = [tree.src / n for n in HOST if n != "host/mbx_plat_host.c"] + [store / "host/nvm_fmodel.c"]
    label = f"-DPLAT_TEST_SHAPE=\"{config.stem} if{interfaces}\""
    link_reset = f"-DPLAT_TEST_LINK_RESET={split_link_reset()}u"
    # The variant's include path alone, so its two-interface contract is the one every unit sees
    # (srp_arms.prepared); the harness's build and grade, as aecp_arms.core_arm uses them.
    try:
        objs = fw_gtest.compile_c(tree.build, C_FLAGS, inc, firmware, out / "fw")
        objs += fw_gtest.compile_c(tree.build, C_FLAGS, inc, models, out / "models", measured=False)
        objs += fw_gtest.compile_c(tree.build, ("-std=c11", "-O2", "-Wall", "-Wextra", "-Wpedantic"), inc,
                                   [lw / "src" / n for n in LWSRP_SOURCES], out / "lwsrp", measured=False)
        # the stack's ACMPDU builder (acmp_fake.hpp) for B10's bind, last, so it shadows no firmware header
        objs += fw_gtest.compile_tests(tree.build, [*inc, label, link_reset, f"-I{STACK_TESTS}"],
                                       [HERE / "plat_bus.cpp", HERE / "test_plat_boot.cpp",
                                        HERE / "test_plat_phy.cpp"], out / "tests")
    except fw_gtest.BuildError as exc:
        raise Refusal(str(exc)) from exc
    return execute("platboot", link(tree, f"test_plat_boot_{config.stem}_if{interfaces}", objs))


def arm_platboot8(tree: Tree) -> Outcome:
    """The same at the shape with the largest saved-state container, whose saves take longest (#1210)."""
    return arm_platboot(tree, 1, ROOT / "configs/endstation_ax7101_8x8.yaml")


#: The sink-format arm's shapes (#946), each with the AAF Stream Inputs above 0 it holds: 8x8/1if, whose inputs 1
#: to 7 each have a receive-monitor context of their own, and the shipping 1x1/1if, which has none.
SINK_SHAPES = ((ROOT / "configs/endstation_ax7101_8x8.yaml", 7), (SHIPPING, 0))


def arm_platsinks(tree: Tree, config: Path, aaf_above_0: int) -> Outcome:
    """Each AAF Stream Input above 0 holds its current format in its receive-monitor context (#946): ctrl_plat.c's
    boot and composition at one interface, built as arm_platboot builds it, with the sink suite
    (test_plat_sinks.cpp). The platform's units are those the tree holds, the PHY poll's among them where it has
    one."""
    from aecp_arms import AECP_SOURCES
    from ctrl_arms import lwsrp_pin
    from srp_arms import LWSRP_SOURCES, prepared
    out = tree.out / f"platsinks-{config.stem}"
    variant, inc = prepared(tree, 1, out, config)
    inc += [f"-I{variant / d}" for d in ("aecp", *PLAT_INCLUDE_DIRS)] + generated(tree, config, out)
    lw = ROOT / "third_party/lwSRP"
    lwsrp_pin(lw)
    inc += ["-DLWSRP_MILAN=1", f"-I{lw / 'src/include'}", f"-I{lw / 'src'}"]
    store = nvm_tree(tree)
    plat = [n for n in ("plat/ctrl_plat.c", *CSR_CONSOLE, "plat/ctrl_plat_phy.c") if (tree.src / n).is_file()]
    firmware = [source(variant if n.startswith("mbx/") else tree.src, tree.stack, n) for n in PORTABLE]
    firmware += [tree.src / "aecp" / n for n in (*AECP_SOURCES, "aecp_mbx.c", "aecp_face.c", "aecp_nvm.c")]
    firmware += [tree.src / n for n in ("app/ctrl_app_aecp.c", "app/ctrl_app_srp.c", "srp/srp_mbx.c", *plat)]
    firmware += [store / "nvm_klj2.c", store / "nvm_store.c"]
    models = [tree.src / n for n in HOST if n != "host/mbx_plat_host.c"] + [store / "host/nvm_fmodel.c"]
    labels = [f"-DPLAT_TEST_SHAPE=\"{config.stem} if1\"", f"-DPLAT_SINKS_MIN={aaf_above_0}"]
    try:
        objs = fw_gtest.compile_c(tree.build, C_FLAGS, inc, firmware, out / "fw")
        objs += fw_gtest.compile_c(tree.build, C_FLAGS, inc, models, out / "models", measured=False)
        objs += fw_gtest.compile_c(tree.build, ("-std=c11", "-O2", "-Wall", "-Wextra", "-Wpedantic"), inc,
                                   [lw / "src" / n for n in LWSRP_SOURCES], out / "lwsrp", measured=False)
        # the stack's ACMPDU builder (acmp_fake.hpp) for S2's bind, last, so it shadows no firmware header
        objs += fw_gtest.compile_tests(tree.build, [*inc, *labels, f"-I{STACK_TESTS}"],
                                       [HERE / "plat_bus.cpp", HERE / "test_plat_sinks.cpp"], out / "tests")
    except fw_gtest.BuildError as exc:
        raise Refusal(str(exc)) from exc
    return execute("platsinks", link(tree, f"test_plat_sinks_{config.stem}", objs))


def sink_arms(tree: Tree) -> list[Outcome]:
    """The sink-format arm at each of its shapes, as the suites and the coverage run run it."""
    return [arm_platsinks(tree, config, n) for config, n in SINK_SHAPES]


#: The compiler's 64-bit logical shift, which no field write of the split platform calls (tsn-c-stack#27).
SHIFT_HELPER = "__lshrdi3"


def arm_platrv32(tree: Tree, require: bool) -> Outcome:
    """The platform and its composition, cross-compiled freestanding for RV32I at the shipping shape: ABI,
    instruction set and runtime closure, as the SRP arm checks its own (srp_arms.arm_srp_rv32). main() is the
    linked image's (ctrl_plat_image.py), which needs the SoC's csr.csv."""
    import fw_rv32
    from aecp_arms import AECP_SOURCES
    from ctrl_arms import lwsrp_pin, symbols
    from ctrl_build import RV32_FLAGS, RV32_LIBC
    from srp_arms import LWSRP_SOURCES, prepared
    cc = fw_rv32.compiler()
    if cc is None:
        if require:
            raise Refusal("no RV32 compiler (the pinned SDK's riscv32-linux-gcc or a bare-metal one)")
        return Outcome("platrv32", 0, "  SKIPPED: no RV32 compiler; --require-rv32 refuses instead")
    out = tree.out / "platrv32"
    variant, inc = prepared(tree, 1, out, SHIPPING)
    inc += [f"-I{variant / d}" for d in ("aecp", *PLAT_INCLUDE_DIRS)] + generated(tree, SHIPPING, out)
    lw = ROOT / "third_party/lwSRP"
    lwsrp_pin(lw)
    inc += ["-DLWSRP_MILAN=1", f"-I{lw / 'src/include'}", f"-I{lw / 'src'}", f"-I{NVM_DIR / 'test/rv32'}",
            f"-I{NVM_DIR / 'plat'}", *fw_rv32.includes(cc)]
    store = nvm_tree(tree)
    sources = [source(variant if n.startswith("mbx/") else tree.src, tree.stack, n) for n in PORTABLE]
    sources += [tree.src / "aecp" / n for n in (*AECP_SOURCES, "aecp_mbx.c", "aecp_face.c", "aecp_nvm.c")]
    sources += [tree.src / n for n in ("app/ctrl_app_aecp.c", "app/ctrl_app_srp.c", "srp/srp_mbx.c",
                                       "plat/litex_vexii/mbx_plat_mmio.c", "plat/litex_vexii/ctrl_plat_mmio.c",
                                       "plat/ctrl_plat.c", *CSR_CONSOLE, PHY)]
    sources += [store / "nvm_klj2.c", store / "nvm_store.c", store / "plat/nvm_flash_litespi.c"]
    sources += [lw / "src" / n for n in LWSRP_SOURCES]
    objects = []
    for index, src in enumerate(sources):
        obj = out / f"{index}-{src.stem}.o"
        result = run([cc, *RV32_FLAGS, *inc, "-c", str(src), "-o", str(obj)])
        if result.returncode:
            return Outcome("platrv32", 1, f"  [FAIL] {src.name} does not build for RV32I:\n{result.stderr}")
        objects.append(obj)
    findings = fw_rv32.object_findings(cc, objects)
    nm = cc.removesuffix("gcc") + "nm"
    open_symbols = symbols(nm, objects, True) - symbols(nm, objects, False)
    stray = open_symbols - RV32_LIBC - {"memcmp", "memmove"} - fw_rv32.HELPERS
    if stray:
        findings.append(f"unexpected runtime dependencies: {sorted(stray)}")
    # tsn-c-stack#27: wire_put_be packs its value in two 32-bit halves, so no field write shifts 64 bits
    if SHIFT_HELPER in open_symbols:
        findings.append(f"the split platform calls {SHIFT_HELPER}, the 64-bit shift helper (tsn-c-stack#27)")
    log = "\n".join([f"  {len(objects)} objects; runtime dependencies: {sorted(open_symbols)}",
                     f"  largest static frame: {fw_rv32.stack_frames(objects)} bytes (not a call-chain bound)",
                     *[f"  [FAIL] {f}" for f in findings],
                     f"== ctrl split platform RV32I build: checks: 1   failures: {1 if findings else 0} ==",
                     f"RESULT: {'FAIL' if findings else 'PASS'}"])
    return Outcome("platrv32", 1 if findings else 0, log)


def arm_plattrace(tree: Tree) -> Outcome:
    """The CSR initialisation's writes against milan_baremetal.c's, for every shipped config, and its plants."""
    import plat_trace
    return plat_trace.arm(tree.src, tree.out / "plattrace")


#: The PHY's three rows in the platform's map fixture (ctrl_plat_csr.csv), and the macros they give.
PHY_MAP = (("milan_mac_phy_mdio_w", "CTRL_PLAT_PHY_MDIO_W"), ("milan_mac_phy_mdio_r", "CTRL_PLAT_PHY_MDIO_R"),
           ("milan_mac_link_status", "CTRL_PLAT_LINK_STATUS"))


#: The map header the image includes (ctrl_plat_main.c), as map_run writes it.
MAP_HEADER = "ctrl_plat_map_gen.h"
#: The SoC whose csr.csv carries THE SPEEDS' constant (#1032), and the PHY model whose MAC runs at 100 Mb/s as
#: well as 1000 (milan_soc.py's _BOARD_MII_LIVE_SWITCH_PHY_MODEL, deferred and off by default: #1058).
SOC = ROOT / "sw/litex/milan_soc.py"
MII_CAPABLE = "gmii_mii"


def map_run(tree: Tree, rows: list[str], out: Path) -> tuple[int, str, dict[str, int]]:
    """ctrl_plat_gen.py map on a csr.csv of `rows`: its exit status, its stderr and each macro it defined, an
    address or a flag (CTRL_PLAT_MAC_100's 0u or 1u)."""
    out.mkdir(parents=True, exist_ok=True)
    (out / "csr.csv").write_text("\n".join(rows) + "\n")
    res = run([sys.executable, "-B", str(tree.src / "plat/ctrl_plat_gen.py"), "map", str(out / "csr.csv"),
               "-o", str(out / MAP_HEADER)])
    header = (out / MAP_HEADER).read_text() if res.returncode == 0 else ""
    words = (ln.split() for ln in header.splitlines())
    defined = {w[1]: int(w[2].rstrip("u"), 0) for w in words
               if len(w) == 3 and w[0] == "#define" and w[2].rstrip("u").isalnum()}
    return res.returncode, res.stderr, defined


def speed_constants(soc: str) -> list[tuple[str, str]]:
    """Each MILAN_MAC_ constant milan_soc.py adds to its csr.csv (add_constant), with the condition of the `if` it is
    stated under ('' for none). LiteX writes a constant's name into csr.csv in lower case."""
    found: list[tuple[str, str]] = []

    def visit(node: ast.AST, guard: str) -> None:
        """Collect the constants under `node`, `guard` the condition they are stated under."""
        if isinstance(node, ast.If):
            for child in node.body:
                visit(child, ast.unparse(node.test))
            for child in node.orelse:
                visit(child, f"not ({ast.unparse(node.test)})")
            return
        if (isinstance(node, ast.Call) and ast.unparse(node.func).split(".")[-1] == "add_constant" and node.args
                and isinstance(node.args[0], ast.Constant)
                and str(node.args[0].value).upper().startswith("MILAN_MAC_")):
            found.append((str(node.args[0].value), guard))
        for child in ast.iter_child_nodes(node):
            visit(child, guard)

    visit(ast.parse(soc), "")
    return found


def speed_constant_findings(soc: str) -> list[str]:
    """THE SPEEDS' constant stated once, on the MII-capable MAC alone: a second, or one on every MAC, would turn
    100BASE-TX on where the MAC runs at 1000 Mb/s alone."""
    found = speed_constants(soc)
    if len(found) != 1:
        return [f"{len(found)} MAC speed constants: {found}"]
    name, guard = found[0]
    if repr(MII_CAPABLE) not in guard or guard.startswith("not "):
        return [f"{name} is stated under {guard or 'no condition'}, not the {MII_CAPABLE} MAC alone"]
    return []


def image_bus(tree: Tree, map_dir: Path, out: Path) -> tuple[dict[str, int], str]:
    """The PHY bus ctrl_plat_main.c's main() hands ctrl_plat_boot(), built on the map header in `map_dir` and run on
    the host to its boot (plat_main_probe.c): each field, or none and why."""
    from ctrl_arms import lwsrp_pin
    from srp_arms import prepared
    variant, inc = prepared(tree, 1, out, SHIPPING)
    inc = [f"-I{map_dir}", *inc, *(f"-I{variant / d}" for d in ("aecp", *PLAT_INCLUDE_DIRS)),
           *generated(tree, SHIPPING, out)]
    lw = ROOT / "third_party/lwSRP"
    lwsrp_pin(lw)
    inc += ["-DLWSRP_MILAN=1", f"-I{lw / 'src/include'}", f"-I{lw / 'src'}", f"-I{NVM_DIR / 'plat'}"]
    try:
        objs = fw_gtest.compile_c(tree.build, (*C_FLAGS, "-Dmain=ctrl_plat_image_main"), inc,
                                  [tree.src / "plat/litex_vexii/ctrl_plat_main.c"], out / "main", measured=False)
        objs += fw_gtest.compile_c(tree.build, C_FLAGS, inc, [HERE / "plat_main_probe.c"], out / "probe",
                                   measured=False)
        exe = fw_gtest.link(tree.build, objs, out / "plat_main_probe")
    except fw_gtest.BuildError as exc:
        return {}, str(exc)
    res = run([str(exe)])
    words = res.stdout.split()
    if res.returncode or not words or words[0] != "PHY_BUS":
        return {}, f"exit {res.returncode}: {res.stdout}{res.stderr}"
    return {key: int(value, 0) for key, value in (w.split("=") for w in words[1:])}, ""


def bus_is_map(bus: dict[str, int], defined: dict[str, int]) -> bool:
    """The image's PHY bus is the map's: the MDIO pair, the link-status word and CTRL_PLAT_MAC_100."""
    return bool(bus) and all(bus.get(field) == defined.get(macro) for field, macro in (
        ("mdio_w", "CTRL_PLAT_PHY_MDIO_W"), ("mdio_r", "CTRL_PLAT_PHY_MDIO_R"),
        ("link_status", "CTRL_PLAT_LINK_STATUS"), ("mac_100", "CTRL_PLAT_MAC_100")))


def arm_platmap(tree: Tree) -> Outcome:
    """The bus map's PHY rows (#919), each check in the campaign's `[FAIL] <test>: <words>` form."""
    fixture = [ln for ln in (HERE / "ctrl_plat_csr.csv").read_text().splitlines() if ln and not ln.startswith("#")]
    rows = {ln.split(",")[1]: int(ln.split(",")[2], 16) for ln in fixture}
    without = [ln for ln in fixture if ln.split(",")[1] not in dict(PHY_MAP)]
    out = tree.out / "platmap"
    checks: list[tuple[str, bool, str]] = []
    rc, _, defined = map_run(tree, fixture, out / "all")
    checks.append(("PlatMap.M1AllThreeRowsGiveTheirAddresses", rc == 0 and all(defined.get(m) == rows[r]
                   for r, m in PHY_MAP), f"M1 the PHY's three rows give their addresses (exit {rc}, {defined})"))
    rc, _, defined = map_run(tree, without, out / "none")
    checks.append(("PlatMap.M2NoRowsGiveZero", rc == 0 and all(defined.get(m) == 0 for _, m in PHY_MAP),
                   f"M2 a SoC with no MDIO gives 0 for each, the poll arms nothing (exit {rc}, {defined})"))
    for missing, _ in PHY_MAP:
        rc, err, _ = map_run(tree, [ln for ln in fixture if ln.split(",")[1] != missing], out / f"no-{missing}")
        checks.append(("PlatMap.M3SomeRowsAreRefused", rc == 2 and missing in err,
                       f"M3 some but not all of the PHY's rows are refused, naming {missing} (exit {rc})"))
    checks += speed_checks(tree, fixture, out)
    checks += window_checks(tree, fixture, out)
    failures = sum(not ok for _, ok, _ in checks)
    log = [f"  [{'PASS' if ok else 'FAIL'}] {test}: {words}" for test, ok, words in checks]
    log += [f"== ctrl split platform bus map: checks: {len(checks)}   failures: {failures} ==",
            f"RESULT: {'FAIL' if failures else 'PASS'}"]
    return Outcome("platmap", 1 if failures else 0, "\n".join(log))


def speed_checks(tree: Tree, fixture: list[str], out: Path) -> list[tuple[str, bool, str]]:
    """THE SPEEDS' chain (#1032), milan_soc.py's constant through csr.csv and the generator to the image's bus: the
    SoC's own spelling of it on the fixture turns CTRL_PLAT_MAC_100 on, the fixture alone leaves it off; the SoC
    states it once, on the MII-capable MAC alone, a second unconditional one refused (the check's own control);
    and the image's main() hands the boot each map's PHY bus."""
    soc = SOC.read_text(encoding="utf-8")
    stated = speed_constants(soc)
    row = f"constant,{stated[0][0].lower()},None,," if stated else ""
    rc_on, _, on = map_run(tree, [*fixture, row] if row else fixture, out / "mac100")
    rc_off, _, off = map_run(tree, fixture, out / "mac1000")
    checks = [("PlatMap.M4TheSocsSpeedConstantTurnsOn100", bool(row) and rc_on == 0 and rc_off == 0
               and on.get("CTRL_PLAT_MAC_100") == 1 and off.get("CTRL_PLAT_MAC_100") == 0,
               f"M4 the SoC's speed constant turns CTRL_PLAT_MAC_100 on, its absence off ({row or 'none stated'}, "
               f"exit {rc_on}/{rc_off}, {on.get('CTRL_PLAT_MAC_100')}/{off.get('CTRL_PLAT_MAC_100')})")]
    findings = speed_constant_findings(soc)
    unconditional = speed_constant_findings(soc + '\nsoc.add_constant("MILAN_MAC_100M")\n')
    checks.append(("PlatMap.M5TheSocStatesTheConstantOnTheMiiMacAlone", not findings and bool(unconditional),
                   f"M5 milan_soc.py states the speed constant once, on the {MII_CAPABLE} MAC alone "
                   f"({findings or 'so'}; its control, a second unconditional one, refused: {unconditional})"))
    for label, defined in (("mac100", on), ("mac1000", off)):
        bus, why = image_bus(tree, out / label, out / f"image-{label}")
        checks.append(("PlatMap.M6TheImageHandsTheBootTheMapsPhyBus", bus_is_map(bus, defined),
                       f"M6 the image hands the boot the map's PHY bus, CTRL_PLAT_MAC_100 among it, {label} "
                       f"(bus {bus or why[:400]}, map {defined.get('CTRL_PLAT_MAC_100')})"))
    return checks


def moved(fixture: list[str], region: str, address: int) -> list[str]:
    """The fixture with memory_region `region` at `address`."""
    def place(line: str) -> str:
        """One fixture row, at `address` when it is that region's."""
        kind, name, _, *rest = line.split(",")
        return ",".join([kind, name, f"0x{address:08x}", *rest]) if (kind, name) == ("memory_region", region) else line
    return [place(ln) for ln in fixture]


def resized(fixture: list[str], region: str, size: int) -> list[str]:
    """The fixture with memory_region `region` of `size` bytes."""
    def size_row(line: str) -> str:
        """One fixture row, of `size` bytes when it is that region's."""
        kind, name, origin, _, *rest = line.split(",")
        return ",".join([kind, name, origin, str(size), *rest]) if (kind, name) == ("memory_region", region) else line
    return [size_row(ln) for ln in fixture]


def window_checks(tree: Tree, fixture: list[str], out: Path) -> list[tuple[str, bool, str]]:
    """The window's two bases (CHI-S03): the contract's block offsets from the window base, the milan_csr region's
    origin; a ctrl_mbx region elsewhere than the contract's MBX block is refused, naming it, and so are a window
    base off the window's alignment and a ctrl_mbx region of another size than the contract's MBX block."""
    contract = (tree.src / "chi/chi_contract.h").read_text(encoding="utf-8").split()
    value = {contract[i + 1]: int(contract[i + 2].rstrip("u"), 0) for i, word in enumerate(contract[:-2])
             if word == "#define" and contract[i + 2].startswith("0x")}
    csr = int(next(ln for ln in fixture if ln.startswith("memory_region,milan_csr,")).split(",")[2], 16)
    mbx = csr - value["CHI_BLK_CSR_OFFSET"] + value["CHI_BLK_MBX_OFFSET"]
    rc, _, defined = map_run(tree, fixture, out / "window")
    checks = [("PlatMap.M7TheWindowBasesAreTheContracts", rc == 0 and defined.get("CTRL_PLAT_CSR_BASE") == csr
               and defined.get("CTRL_MBX_BASE") == mbx,
               f"M7 the window's bases are the contract's offsets from milan_csr's base, 0x{csr:08X} and "
               f"0x{mbx:08X} (exit {rc}, {defined.get('CTRL_PLAT_CSR_BASE')}, {defined.get('CTRL_MBX_BASE')})")]
    rc, err, _ = map_run(tree, moved(fixture, "ctrl_mbx", mbx + value["CHI_BLK_MBX_BYTES"]), out / "mbx-moved")
    checks.append(("PlatMap.M8AMailboxOffTheContractIsRefused", rc == 2 and "ctrl_mbx" in err,
                   f"M8 a ctrl_mbx region off the contract's MBX block is refused, naming it (exit {rc})"))
    rc, err, _ = map_run(tree, moved(moved(fixture, "milan_csr", csr + value["CHI_BLK_CSR_BYTES"]), "ctrl_mbx",
                                     mbx + value["CHI_BLK_CSR_BYTES"]), out / "window-unaligned")
    checks.append(("PlatMap.M9AnUnalignedWindowIsRefused", rc == 2 and "not aligned" in err,
                   f"M9 a window base off the window's alignment is refused (exit {rc})"))
    rc, err, _ = map_run(tree, resized(fixture, "ctrl_mbx", 2 * value["CHI_BLK_MBX_BYTES"]), out / "mbx-resized")
    checks.append(("PlatMap.M10AMailboxOfAnotherSizeIsRefused", rc == 2 and "CHI_BLK_MBX_BYTES" in err,
                   f"M10 a ctrl_mbx region of another size than the contract's MBX block is refused (exit {rc})"))
    return checks


def all_arms(tree: Tree, require_rv32: bool) -> list[Outcome]:
    """Every platform arm, as the suites run them."""
    return [arm_plat(tree), arm_platboot(tree, 1), arm_platboot(tree, 2), arm_platboot8(tree),
            arm_platrv32(tree, require_rv32), arm_plattrace(tree), arm_platmap(tree)]


def coverage_arms(tree: Tree) -> list[Outcome]:
    """The arms that execute the platform's firmware, for the coverage run."""
    return [arm_plat(tree), arm_platboot(tree, 1), arm_platboot(tree, 2)]
