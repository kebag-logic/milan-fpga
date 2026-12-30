#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The split boot simulation (#665): the platform image from reset to ready, its CSR trace and its UART.

Builds, in order, all outside the checkout under --build-dir:
  1. the shape's flash port map, from the split SoC's export (the CPU budget harness's
     build.flash_map); both links and both exports below use it;
  2. the bare-metal runtime archives (ctrl_image_runtime.py, as the CPU budget harness builds them);
  3. the platform image (ctrl_plat_image.py), first against the fixture map
     (ctrl_plat_csr.csv), then against the boot SoC's own csr.csv, which an export with the
     first image gives (the map does not depend on the image: the two
     exports' csr.csv rows must be identical, or the run is refused;
     every export runs with PYTHONHASHSEED 0, HASH_SEED);
  4. the boot SoC (boot_soc.py) and its native model (sim_main.cpp).
Then it runs the model, saves its exit status beside its log (sim.status), and grades the log:
  - NATIVE: the model's own verdict, which no observation before it discharges:
    its saved exit status is 0, and its checker's tally (verilator_harness.hpp),
    read as the sweep reads a suite log (scripts/suite_tally.py), completed with
    no failure; a regrade reads the same saved status, and refuses a run that
    saved none;
  - BOOT: the ready line, one banner, and the boot-to-ready time against the
    20 s ADP valid time (Milan v1.2 5.6.2/5.6.3, ARCHITECTURE_HW_SW_SPLIT.md);
  - TRACE: the CSR window's writes up to ready: the first fifteen are
    milan_baremetal.c's configure_fabric() for the same config, compiled on
    the host as builder gate 35 runs it on the same seeded register file
    (sw/firmware/ctrl/test/plat_trace.py), then MAAP's one-owner report;
    no write sets ADP_CTRL[0] or PP_CTRL[0];
  - UART: scripts/baremetal_uart_smoke.py's own parse and grade on the
    transcript, each check's verdict printed; and each command's duty against
    #397's 500 ms tick rule and T_svc = 20 ms: its span, and its longest gap
    between two response bytes, which bounds the loop pass that sends them.
  - PHY (#919): the published link word, milan_mac_link_status, as the
    testbench's clause 22 PHY answers: link down published as the poll
    arms, before its first frame, for a CPU reset alone, which keeps the
    word (its reset is link down, #972); the boot's probe one address a
    frame, a miss published link down, then the PHY's 1000BASE-T full
    duplex; a poll every CTRL_PLAT_PHY_POLL_US, within the release's
    250 ms publication bound; a loss latched between two polls published
    down then up by the next poll; a sustained loss published down; the
    link's return published up by the first poll after it, within that
    bound; and each frame,
    from its pins leaving 0 to their release, within its stated cost,
    CTRL_PLAT_PHY_STEP_US (ctrl_plat_phy.h).
--native-controls grades the native controls (NATIVE_CONTROLS), with no
build: a stand-in for the model prints a valid boot's observations, then ends
as each control says, and each must be graded as it requires, on its run and
on its regrade. --self-test grades them first, then builds and runs each
planted control (PLANTS) and requires the grade to report it as a finding of
its own kind: a CSR write skipped as TRACE, a console that holds the loop past
the tick rule as UART. It then runs the placement controls on one of those
builds; --placement-controls runs them alone, on a finished run in --build-dir:
split_soc.map_deviations gives nothing on the true flash map and names each
edit of PLACEMENTS, boot_soc.build refuses an export given the map with a
register moved, and each of GUARD_PLANTS must let that map through its export.
Last, an export under another hash seed (SEED_PLANT) must be refused as another
map.

Exit 0 when NATIVE, BOOT and TRACE pass, every UART duty is within its bounds,
the grader's firmware checks pass and its one listed difference
(fabric-enabled) fails as listed; the checks whose words are the stand-in
register file's are printed with their verdicts and never counted. 1 = a
finding; 2 = refused.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BUDGET = ROOT / 'tb/verilator/ctrl_service_budget'
SIBLING = ROOT / 'tb/verilator/fw_service_budget'
FIRMWARE_TEST = ROOT / 'sw/firmware/ctrl/test'
#: make's parallelism for the native model.
JOBS = 16
#: The simulated time the boot and the commands may take, in ms.
SIM_LIMIT_MS = 2000
#: Milan v1.2 5.6.2/5.6.3: an entity advertises within its 20 s valid time.
READY_BOUND_MS = 20000.0
#: #397's one-hart tick rule, and the control service bound (FR_NFR.md 3.4.1).
TICK_RULE_MS = 500.0
T_SVC_MS = 20.0
#: The grader's check whose verdict on a split image differs by design, and why: a difference for a ruling.
DIFFERS = {
    'fabric-enabled': 'the split never sets ADP_CTRL[0] or PP_CTRL[0], because the core owns ADP and AECP '
                      '(ARCHITECTURE_HW_SW_SPLIT.md section 1): a split image fails this check on any board',
}
#: The grader's checks whose words come from the testbench's stand-in register file, not a datapath and a
#: gPTP peer, and why: each verdict is printed and none is evidence, pass or fail.
STAND_IN = {
    'id-miln': 'ID is the datapath\'s reset value, which the testbench answers',
    'version-gptp-publication': 'VERSION is the split datapath\'s reset value, 0x0003_0060 (#665), which '
                                'the testbench answers',
    'gptp-identities': 'no gPTP peer and no datapath: GM and parent are the stand-in register file\'s words',
    'gptp-path': 'no gPTP peer and no datapath: AS_PATH_CMD is the stand-in register file\'s word',
    'gptp-pdelay': 'no gPTP peer and no datapath: PDELAY_NS is the stand-in register file\'s word',
    'clkv-fabric-owner': 'no datapath: CLKV_STAT is the stand-in register file\'s word',
    'gptp-locked': 'no gPTP peer and no datapath: CLKV_STAT is the stand-in register file\'s word',
}
#: The testbench's PHY (#919): its address, and its 1000BASE-T full duplex as ctrl_plat_phy.h publishes it (link up,
#: speed 2 at bits 2:1, full duplex at bit 3).
PHY_ADDRESS = 1
GIG_FULL = 1 | 2 << 1 | 1 << 3
#: The release's link publication bound (docs/findings/397_SERVICE_BUDGET.md, "PHY poll derivation and simulation"):
#: a steady link is published at least every 250 ms.
PUBLICATION_MS = 250.0
#: How long a step of the testbench's PHY script waits for the publication it needs before it moves on, in ms: two
#: polls and a margin, and with five steps short enough that a run whose firmware never publishes ends inside
#: SIM_LIMIT_MS.
PHY_STEP_LIMIT_MS = 300
#: IEEE 802.3 22.2.2.13: MDC high and low at least 160 ns each, its period at least 400 ns.
MDC_HIGH_NS, MDC_PERIOD_NS = 160, 400
#: #840's advertisement on the testbench's PHY (registers 0 0x1000, 4 0x01e1, 9 0x0300; ctrl_plat_phy.h THE
#: ADVERTISEMENT): the boot writes register 9 with 1000BASE-T full duplex alone, 4 without 10/100, then restarts
#: negotiation; after each loss it writes 9 and 4 again and, the PHY still holding them, restarts nothing. Each
#: group is read back, 4 then 9.
ADVERTISED_BOOT = [(9, 0x0200), (4, 0x0001), (0, 0x1200)]
ADVERTISED_LOSS = [(9, 0x0200), (4, 0x0001)]
#: The planted controls of --self-test: (source file, unique anchor, replacement), and the finding's first word
#: the grade must give, in a run the model completes. A CSR write skipped is caught by the trace; a console that
#: holds the loop past #397's tick rule by the UART duty, its span measured: a spin of 2,000,000 turns before
#: milan_status's response, about 0.55 s, each turn a load and a store of the counter in sram, about 0.27 us; the
#: two milan_gettime answers do not spin, so the run ends inside SIM_LIMIT_MS.
PLANTS = {
    'csr-write-skipped': ('plat/ctrl_plat_csr.c', '\twr(csr, CTRL_PLAT_CSR_LWSRP_VID, p->sr_vid);\n', '', 'TRACE'),
    # the PHY's word never reaches milan_mac_link_status; the loss a poll's first BMSR latched not published; and
    # the boot's advertisement (#840) never owed
    'phy-unpublished': ('plat/ctrl_plat_phy.c', '\tctrl_plat_io_write32(phy->bus.link_status, word);\n', '', 'PHY'),
    'phy-loss-not-latched': ('plat/ctrl_plat_phy.c', '\t\t\t\tpublish(phy, 0u);\n', '\t\t\t\tphy->published = 0u;\n',
                             'PHY'),
    'phy-unadvertised': ('plat/ctrl_plat_phy.c',
                         '\tctrl_plat_io_write32(bus->link_status, 0u);\n\tphy->adv = CTRL_PLAT_PHY_ADV_OWED;\n',
                         '\tctrl_plat_io_write32(bus->link_status, 0u);\n\tphy->adv = 0u;\n', 'PHY'),
    # a CPU reset alone leaves the datapath on the last boot's link until the first poll's publication (#972)
    'phy-arm-unpublished': ('plat/ctrl_plat_phy.c', '\tctrl_plat_io_write32(bus->link_status, 0u);\n', '', 'PHY'),
    # anchored on milan_status's branch alone, wherever the dispatch places it (#1032 put milan_phy's first)
    'console-blocks': ('plat/ctrl_plat_console.c', 'is(c, "milan_status")) {\n\t\tstatus(c);',
                       'is(c, "milan_status")) {\n\t\tfor (volatile uint32_t n = 0; n < 2000000u; ++n) {\n\t\t}'
                       '\n\t\tstatus(c);', 'UART'),
}
#: The SoC's planted control of --self-test: the export with the product's flash window's call made a no-op, as
#: boot_soc.py without it, which must be refused (#665): a cached window reads the saved state through the data
#: cache, which the product never does. (name, the statement run before the export, the refusal's words)
SOC_PLANT = ('flash-window-cached', 'boot_soc.milan_soc.ctrl_uncached_flash = lambda soc: None',
             "flash window's regions")
#: The words boot_soc.build refuses a deviating flash map in, and the register its export control moves.
DEVIATES = "the boot SoC does not place the flash port's devices as the split SoC does"
MOVED = 'spiflash_master_cs'
#: The placement controls of map_deviations: each edit of a true flash map, and the words its one deviation must
#: hold. The window's edits are read from the export's own csr.csv and never exported: the SoC places the window
#: from the map, so only a register can deviate in a real export.
PLACEMENTS = {
    'register-moved': (lambda port: port['registers'].update({MOVED: port['registers'][MOVED] + 4}), MOVED),
    'register-absent': (lambda port: port['registers'].update(spiflash_absent=0xf0002ff0), 'spiflash_absent'),
    'window-moved': (lambda port: port['flash'].update(base=port['flash']['base'] + 0x1000), 'the flash window'),
    'window-resized': (lambda port: port['flash'].update(size=port['flash']['size'] // 2), 'the flash window'),
}
#: The planted defects of boot_soc.build's refusal, each a statement its export runs before the build: the refusal
#: taken out of the build, and a map_deviations that finds nothing. Under each, the moved register must get through.
GUARD_PLANTS = {
    'guard-removed': 'boot_soc.refuse_deviation = lambda *_: None',
    'deviations-empty': 'boot_soc.split_soc.map_deviations = lambda *_: []',
}
#: The hash seed of every child process. LiteX joins the CPU's ISA string from a set, whose order moves with the
#: seed, so two exports of one SoC under random seeds can differ in the csr.csv rows that hold it.
HASH_SEED = '0'
#: The seed's plant: its name, a seed that orders that set the other way, and the rows that must differ, no other.
SEED_PLANT = ('hash-seed-unpinned', '1', ('constant,config_cpu_isa,', 'constant,config_cpu_human_name,'))
#: The first link's map: the platform's fixture, at placeholder addresses.
PROVISIONAL = FIRMWARE_TEST / 'ctrl_plat_csr.csv'
#: The file a run saves the native model's exit status in, beside its log, so that a regrade grades it too.
STATUS = 'sim.status'
#: The mailbox's hookups (ctrl_service_budget/split_soc.py's GLUES): the harness's own and the product's.
GLUES = ('discrete', 'product')
#: The model's checker's last lines (verilator_harness.hpp), as a native control's stand-in ends its log: a pass,
#: and the failure sim_main.cpp prints when the simulation passes its time limit.
PASSED = '== ctrl_split_boot: checks: 1   failures: 0 ==\nRESULT: PASS\n'
FAILED = ('FAIL: simulation exceeded its time limit\n  [FAIL] simulation completed without boundary failures\n'
          '== ctrl_split_boot: checks: 1   failures: 1 ==\nRESULT: FAIL\n')


class Control(NamedTuple):
    """A native control: how its stand-in ends (its exit status and its log's end), whether the run's saved status
    is kept for the regrade, and the verdicts the run and the regrade must give."""

    status: int
    ending: str
    kept: bool
    run: str
    regrade: str


#: The native controls. Each stand-in's observations before its end are a valid boot's, so the only finding a
#: control may give is NATIVE: the passing control none; a nonzero exit, a failed or an incomplete tally one, on
#: the run and on its regrade; a run whose saved status is gone (an older build directory) one on its regrade.
NATIVE_CONTROLS = {
    'native-passes': Control(0, PASSED, True, 'PASS', 'PASS'),
    'native-exits-nonzero': Control(1, PASSED, True, 'NATIVE', 'NATIVE'),
    'native-tally-failed': Control(0, FAILED, True, 'NATIVE', 'NATIVE'),
    'native-incomplete': Control(0, '', True, 'NATIVE', 'NATIVE'),
    'native-fails-and-exits-nonzero': Control(1, FAILED, True, 'NATIVE', 'NATIVE'),
    'native-status-not-saved': Control(0, PASSED, False, 'PASS', 'NATIVE'),
}
#: A boot's lines and the answers the smoke grader passes, as the stand-in prints them.
BANNER = 'Milan split control firmware: boot\r\nMilan split control firmware: ready\r\n'
ANSWERS = (('milan_status', 'ID=4d494c4e VERSION=00030060 PTP_CTRL=00000001 ADP_CTRL=00000000 PP_CTRL=00000000 '
                            'PP_STAT=00000000 AEM=loaded\r\nGPTP_GM=001bc5fffe001122 GPTP_PARENT=001bc5fffe334455 '
                            'PDELAY_NS=600 AS_PATH_COUNT=3 AS_PATH_GEN=7 CLKV_STAT=00010002 SYNC=1 ASCAPABLE=1 '
                            'TU=0 GPTP_LAT=029000db\r\nTAI_NS=0x0000000000001000\r\n'),
           ('milan_gettime', 'TAI_NS=0x0000000000002000\r\n'), ('milan_gettime', 'TAI_NS=0x0000000000003000\r\n'))


def run(argv: list[str], log: Path, cwd: Path | None = None) -> None:
    """One build step in the foreground, its whole output in its log."""
    print('COMMAND', ' '.join(argv), flush=True)
    with log.open('w') as sink:
        result = subprocess.run(argv, cwd=cwd, stdout=sink, stderr=subprocess.STDOUT, check=False)
    if result.returncode:
        raise RuntimeError(f'{Path(argv[0]).name} exited {result.returncode}; see {log}')


def runtime(out: Path) -> tuple[Path, Path]:
    """The bare-metal runtime archives, as the CPU budget harness builds them."""
    import litex
    import pythondata_software_compiler_rt as compiler_rt
    import pythondata_software_picolibc as picolibc
    run([sys.executable, '-B', str(ROOT / 'sw/firmware/ctrl/test/ctrl_image_runtime.py'),
         '--picolibc', picolibc.data_location,
         '--compiler-rt', compiler_rt.data_location, '--litex-software',
         str(Path(litex.__file__).parent / 'soc/software'), '--output', str(out / 'runtime')], out / 'runtime.log')
    return out / 'runtime/libc.a', out / 'runtime/libcompiler_rt.a'


class ImageMaps(NamedTuple):
    """The platform bus map and the generated flash port map for one link."""

    csr_csv: Path
    flash_map: Path


def image(out: Path, name: str, point: tuple[str, int], maps: ImageMaps, archives: tuple[Path, Path],
          source: Path | None = None) -> Path:
    """The platform image of one point (shape, interfaces) against one map, from the checkout's tree or a
    planted copy."""
    shape, n_if = point
    sys.path.insert(0, str(HERE))
    from boot_soc import PLATFORM_LEDGERED   # the point's own override, where the ledger names one
    ledgered = PLATFORM_LEDGERED.get(point)
    run([sys.executable, '-B', str(FIRMWARE_TEST / 'ctrl_plat_image.py'), '--config',
         str(ROOT / 'configs' / f'{shape}.yaml'), '--interfaces', str(n_if), '--csr-csv', str(maps.csr_csv),
         '--flash-map', str(maps.flash_map), '--output', str(out / name), '--libc', str(archives[0]),
         '--compiler-runtime', str(archives[1]), *([] if ledgered is None else ['--ledgered-point', ledgered]),
         *([] if source is None else ['--ctrl-source', str(source)])], out / f'{name}.log', cwd=ROOT)
    return out / name / 'ctrl_app.elf'


def exported(where: Path, point: tuple[str, int], elf: Path, flash_map: Path, plant: str = 'pass',
             glue: str = 'discrete') -> None:
    """The boot SoC's export of one point (shape, interfaces) for one image into `where`, its log beside it, in a
    child process (the CPU generator patches its class); `plant`, a statement, runs before the build; `glue`, the
    mailbox's hookup (GLUES)."""
    shape, n_if = point
    code = ('import json, sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import boot_soc; '
            f'{plant}; print(json.dumps(boot_soc.build(Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4]), '
            'int(sys.argv[5]), Path(sys.argv[6]), sys.argv[7])))')
    run([sys.executable, '-B', '-c', code, str(HERE), str(where), shape, str(elf), str(n_if), str(flash_map),
         glue], where.with_name(f'{where.name}.log'), cwd=ROOT)


def export(where: Path, point: tuple[str, int], elf: Path, flash_map: Path, glue: str) -> dict:
    """The boot SoC's export for one image into `where`, and its spec."""
    exported(where, point, elf, flash_map, glue=glue)
    return json.loads((where / 'soc.json').read_text())


def verilate(out: Path, spec: dict) -> Path:
    """The native model of the exported top and this testbench."""
    native = out / 'native'
    (out / 'boot_config.hpp').write_text('\n'.join([
        '// GENERATED by tb/verilator/ctrl_split_boot/run.py; DO NOT EDIT.', '#pragma once', '#include <cstdint>',
        f'constexpr std::uint64_t sys_hz = {spec["sys_hz"]}ULL;',
        f'constexpr std::uint64_t cpu_hz = {spec["cpu_hz"]}ULL;',
        f'constexpr std::uint32_t csr_size = {spec["csr_size"]}u;',
        f'constexpr std::uint64_t sim_limit_ps = {SIM_LIMIT_MS}ULL * 1000000000ULL;',
        f'constexpr std::uint64_t phy_step_limit_ms = {PHY_STEP_LIMIT_MS}ULL;',
        'constexpr const char* ready_line = "Milan split control firmware: ready\\r\\n";',
        'constexpr const char* stop_prefix = "Milan split: ";', '']))
    flags = f'-O3 -std=c++17 -Wall -Wextra -I{ROOT}/tb/common -I{out} -I{SIBLING} -I{HERE}'
    run(['verilator', '--cc', '--exe', '-Wno-fatal', '-Werror-USERERROR', '-Wno-BLKANDNBLK', '-Wno-WIDTH',
         '-Wno-COMBDLY', '-Wno-CASEINCOMPLETE', '--top-module', 'sim', '--Mdir', str(native), '-O3',
         '--output-split', '5000', '--output-split-cfuncs', '500', '-CFLAGS', flags,
         *['-I' + str(i) for i in spec['includes']], *spec['sources'], str(HERE / 'sim_main.cpp')],
        out / 'verilate.log', cwd=out / 'soc/gateware')
    run(['make', f'-j{JOBS}', '-C', str(native), '-f', 'Vsim.mk', 'Vsim'], out / 'make.log')
    return native / 'Vsim'


def rows(csr_csv: Path) -> list[str]:
    """A csr.csv's rows, without its banner (which carries the export's time)."""
    return [ln for ln in csr_csv.read_text().splitlines() if not ln.startswith('#')]


def one_map(first: Path, second: Path) -> None:
    """Refuse two exports of one SoC whose csr.csv rows differ: the map an image is linked against must not
    depend on the image."""
    if rows(first) != rows(second):
        raise RuntimeError('the boot SoC\'s csr.csv depends on the image; the map cannot be generated from it')


def planted(out: Path, plant: str) -> Path:
    """A copy of the firmware's tree with one plant written into it."""
    path, old, new, _ = PLANTS[plant]
    copy = out / 'ctrl'
    shutil.copytree(ROOT / 'sw/firmware/ctrl', copy, ignore=shutil.ignore_patterns('__pycache__'))
    text = (copy / path).read_text()
    if text.count(old) != 1:
        raise RuntimeError(f'plant {plant}: its anchor occurs {text.count(old)} times in {path}')
    (copy / path).write_text(text.replace(old, new))
    return copy


def build(out: Path, shape: str, n_if: int, plant: str | None = None, glue: str = 'discrete') -> tuple[Path, dict]:
    """Every build step; the native model and the boot SoC's spec."""
    out.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(BUDGET))
    import build as budget_build
    flash_map = budget_build.flash_map(out / 'split-soc/flash-map', shape)
    archives = runtime(out)
    first = image(out, 'image-provisional', (shape, n_if), ImageMaps(PROVISIONAL, flash_map), archives)
    export(out / 'soc-provisional', (shape, n_if), first, flash_map, glue)
    csr_csv = out / 'soc-provisional/csr.csv'
    elf = image(out, 'image', (shape, n_if), ImageMaps(csr_csv, flash_map), archives,
                None if plant is None else planted(out, plant))
    spec = export(out / 'soc', (shape, n_if), elf, flash_map, glue)
    one_map(csr_csv, out / 'soc/csr.csv')
    spec['elf'] = str(elf)
    return verilate(out, spec), spec


def lines(log: str, tag: str) -> list[list[str]]:
    """The log's lines of one tag, split."""
    return [ln.split()[1:] for ln in log.splitlines() if ln.startswith(tag + ' ')]


def expected_writes(shape: str, work: Path) -> list[tuple[int, int]]:
    """configure_fabric()'s writes for the shape (gate 35's host run), then MAAP's one-owner report."""
    sys.path.insert(0, str(FIRMWARE_TEST))
    sys.path.insert(0, str(ROOT / 'sw/firmware/gtest'))
    import plat_trace
    want = plat_trace.baremetal_writes(ROOT / 'configs' / f'{shape}.yaml', work)
    words = dict(want)
    return want + [(0x654, words[0x654] & ~1), (0x750, words[0x750] & ~1), (0x6CC, words[0x6CC] & ~1)]


def native(log: str, status: int | None) -> tuple[list[str], str]:
    """The model's own verdict: its saved exit status, and its checker's tally read as the sweep reads a suite log
    (suite_tally.scan, is_nocount, log_reports_failure), so a tally that is missing or measured nothing is a run
    that did not complete. Its findings, and its report line."""
    import suite_tally
    findings = []
    if status is None:
        findings.append(f'NATIVE: the run saved no exit status ({STATUS}), so how the model ended is unknown')
    elif status != 0:
        findings.append(f'NATIVE: the model exited {status}')
    checks, failures, matched, unparsed, skipped = suite_tally.scan(log)
    errors = [ln.strip() for ln in log.splitlines() if ln.startswith('FAIL:')]
    reason, failed = suite_tally.log_reports_failure(log)
    if suite_tally.is_nocount(checks, failures, matched, skipped):
        findings.append('NATIVE: the model printed no tally: it did not complete')
    elif unparsed:
        findings.append(f'NATIVE: a tally line the sweep cannot read: {unparsed[0]}')
    elif failed:
        findings.append(f'NATIVE: the model\'s log reports a failure: {reason}{"; " if errors else ""}'
                        f'{"; ".join(errors)}')
    tally = matched[-1][3] if matched else 'no tally'
    return findings, f'NATIVE exit status {"not saved" if status is None else status}; {tally}'


def phy_constants() -> tuple[float, float]:
    """CTRL_PLAT_PHY_POLL_US, by its derivation from the writer's heartbeat (scripts/nvm_shape.py, the generated
    MILAN_NVM_HEARTBEAT_MS), and CTRL_PLAT_PHY_STEP_US as ctrl_plat_phy.h states it, each in us."""
    sys.path.insert(0, str(ROOT / 'scripts'))
    from nvm_shape import WRITER_TIMING_MS
    header = (ROOT / 'sw/firmware/ctrl/plat/ctrl_plat_phy.h').read_text()
    if '#define CTRL_PLAT_PHY_POLL_US (MILAN_NVM_HEARTBEAT_MS * 1000u / 2u)' not in header:
        raise RuntimeError('ctrl_plat_phy.h derives CTRL_PLAT_PHY_POLL_US otherwise than this grade reads it')
    step = re.search(r'^#define CTRL_PLAT_PHY_STEP_US (\d+)u$', header, re.M)
    if step is None:
        raise RuntimeError('ctrl_plat_phy.h states no CTRL_PLAT_PHY_STEP_US')
    return WRITER_TIMING_MS['MILAN_NVM_HEARTBEAT_MS'] * 1000 / 2, float(step[1])


def polls(publications: list[tuple[int, int]], gap: int) -> list[list[tuple[int, int]]]:
    """The publications grouped by poll: a new poll after a gap of more than `gap` bus cycles."""
    out: list[list[tuple[int, int]]] = []
    for cycle, word in publications:
        if not out or cycle - out[-1][-1][0] > gap:
            out.append([])
        out[-1].append((cycle, word))
    return out


def advertisement(frames: list[tuple], writes: list[tuple], pubs: list[tuple[int, int]], events: dict,
                  report: list[str]) -> list[str]:
    """#840's advertisement (ctrl_plat_phy.h THE ADVERTISEMENT): the boot's three writes, then two after each of the
    script's losses (a publication from link up to down), each group read back; its findings, its report line
    appended."""
    findings = []
    losses = [c for (c, w), (_, before) in zip(pubs[1:], pubs) if (before & 1) and not (w & 1)]
    groups, k = [], 0
    for n, start in enumerate([0] + losses):
        group = [w for w in writes[k:] if w[0] > start and w[1] == PHY_ADDRESS][:3 if n == 0 else 2]
        groups.append(group)
        k += len(group)
    values = [[(r, v) for _, _, r, v in g] for g in groups]
    report.append(f'PHY advertisement: {len(writes)} writes; the boot\'s {[(r, hex(v)) for r, v in values[0]]}, '
                  f'after each of {len(losses)} losses {[[(r, hex(v)) for r, v in g] for g in values[1:]]}')
    if values[0] != ADVERTISED_BOOT:
        findings.append(f'PHY: the boot\'s advertisement wrote {values[0]}, not register 9, 4, then 0 as '
                        f'{ADVERTISED_BOOT} (#840)')
    if len(losses) < 2 or any(g != ADVERTISED_LOSS for g in values[1:]):
        findings.append(f'PHY: after the {len(losses)} losses the advertisement was written {values[1:]}, not '
                        f'{ADVERTISED_LOSS} after each, with no restart')
    if len(writes) != k:
        findings.append(f'PHY: {len(writes)} writes, not the boot\'s three and two after each loss')
    # each group read back: the two frames after its last write read registers 4 and 9
    for n, group in enumerate(groups):
        back = [f[3] for f in frames if group and f[1] > group[-1][0]][:2]
        if group and back != [4, 9]:
            findings.append(f'PHY: the advertisement\'s group {n} read back registers {back}, not 4 and 9')
    return findings


def grade_phy(log: str, spec: dict, ready_at: int) -> tuple[list[str], list[str]]:
    """The published link word after ready (#919): its findings and report lines."""
    findings, report = [], []
    poll_us, step_us = phy_constants()
    per_us = spec['sys_hz'] / 1e6
    frames = [tuple(int(x) for x in f) for f in lines(log, 'PHYF')]
    pubs = [(int(c), int(w)) for c, w in lines(log, 'PHYP')]
    events = {name: int(c) for c, name in lines(log, 'PHYS')}
    if not frames or not pubs:
        findings.append(f'PHY: {len(frames)} MDIO frame(s) and {len(pubs)} publication(s): the PHY is not polled')
        return findings, report
    # the arm's publication (#972): link down before the poll's first frame, so a CPU reset alone, which keeps the
    # word, leaves the datapath no link; the polls' publications follow
    if pubs[0][0] < frames[0][0] and pubs[0][1] == 0:
        report.append(f'PHY the arm published link down at {pubs[0][0] / per_us / 1000:.3f} ms, before the first '
                      f'frame at {frames[0][0] / per_us / 1000:.3f} ms and ready at {ready_at / per_us / 1000:.3f} ms')
        pubs = pubs[1:]
    else:
        findings.append(f'PHY: no link down published before the first MDIO frame (the first publication '
                        f'{pubs[0]}, the first frame at {frames[0][0]}): after a CPU reset alone the datapath '
                        f'keeps the last link until a poll publishes (#972)')
    if 'timeout' in events:
        findings.append('PHY: a step of the script waited past its limit for the publication it needs')
    found = next((k for k, f in enumerate(frames) if f[2] == PHY_ADDRESS), None)
    probe = [(f[2], f[3]) for f in frames[:found]] if found is not None else []
    if found is None or probe != [(a, 2) for a in range(PHY_ADDRESS)] or frames[found][3] != 2:
        findings.append(f'PHY: the probe read {probe} before the PHY, not PHYID1 at each address below '
                        f'{PHY_ADDRESS} once')
    elif any(f[2] != PHY_ADDRESS for f in frames[found:]):
        findings.append('PHY: a frame at another address once the PHY was found')
    span = max(f[1] - f[0] for f in frames)
    span_us = span / per_us
    report.append(f'PHY {len(frames)} frames, {len(pubs)} publications; the longest frame {span} bus cycles '
                  f'({span * spec["cpu_hz"] // spec["sys_hz"]} CPU cycles, {span_us:.2f} us) against the stated '
                  f'CTRL_PLAT_PHY_STEP_US {step_us:.0f} us')
    if span_us > step_us:
        findings.append(f'PHY: a frame of {span_us:.2f} us is over its stated cost, {step_us:.0f} us')
    groups = polls(pubs, int(poll_us * per_us / 2))
    words = [[w for _, w in g] for g in groups]
    if found is not None and words[:1] != [[0] * PHY_ADDRESS + [GIG_FULL]]:
        findings.append(f'PHY: the boot\'s poll published {words[:1]}, not link down a miss, then the PHY\'s '
                        f'1000BASE-T full duplex ({GIG_FULL})')
    # a poll starts with its first frame: one that follows the frame before it by more than half a period; the
    # firmware reads the clock it is paced on just before that frame's first pin
    starts = [f[0] for k, f in enumerate(frames) if k == 0 or f[0] - frames[k - 1][1] > poll_us * per_us / 2]
    steady = [b - a for a, b in zip(starts, starts[1:]) if b < events.get('down', starts[-1] + 1)]
    if steady:
        report.append(f'PHY polls {len(starts)}; between two starts before the loss {min(steady) / per_us / 1000:.3f}'
                      f' to {max(steady) / per_us / 1000:.3f} ms against CTRL_PLAT_PHY_POLL_US '
                      f'{poll_us / 1000:.0f} ms and the publication bound {PUBLICATION_MS:.0f} ms')
        if max(steady) / per_us / 1000 > PUBLICATION_MS or min(steady) / per_us < poll_us - 1:
            findings.append(f'PHY: polls {min(steady)} to {max(steady)} bus cycles apart, not every '
                            f'CTRL_PLAT_PHY_POLL_US within {PUBLICATION_MS:.0f} ms')

    def after(event: str) -> list[list[int]]:
        """The words of each poll after the script's event."""
        at = events.get(event)
        return [] if at is None else [[w for _, w in g] for g in groups if g[0][0] > at]
    wants = (('latched', [0, GIG_FULL], 'a loss latched between two polls is not published down, then up, by the '
                                        'next poll'),
             ('down', [0, 0], 'a loss is not published down by the next poll'),
             ('back', [GIG_FULL], 'the link\'s return is not published up by the first poll after it'))
    for event, want, words_of in wants:
        got = after(event)[:1]
        report.append(f'PHY after {event}: the next poll published {got[0] if got else "nothing"}')
        if got != [want]:
            findings.append(f'PHY: {words_of}: {got}')
    if 'back' in events:
        rise = next((c for c, w in pubs if c > events['back'] and w == GIG_FULL), None)
        # the first poll after the return publishes it (checked above); and within the release's publication bound
        if rise is not None:
            report.append(f'PHY the link\'s return published up {(rise - events["back"]) / per_us / 1000:.3f} ms '
                          f'after it, against the publication bound {PUBLICATION_MS:.0f} ms')
            if (rise - events['back']) / per_us / 1000 > PUBLICATION_MS:
                findings.append(f'PHY: the link\'s return published up {(rise - events["back"]) / per_us / 1000:.3f}'
                                f' ms after it, past the publication bound')
    findings += advertisement(frames, [tuple(int(x) for x in w) for w in lines(log, 'PHYW')], pubs, events, report)
    timing = lines(log, 'PHYT')
    if timing:
        high, low, period = (int(x) / spec['sys_hz'] * 1e9 for x in timing[0])
        report.append(f'PHY MDC: the shortest high {high:.0f} ns, low {low:.0f} ns, period {period:.0f} ns, against '
                      f'IEEE 802.3 22.2.2.13\'s {MDC_HIGH_NS}, {MDC_HIGH_NS} and {MDC_PERIOD_NS} ns')
        if high < MDC_HIGH_NS or low < MDC_HIGH_NS or period < MDC_PERIOD_NS:
            findings.append(f'PHY: MDC high {high:.0f} ns, low {low:.0f} ns, period {period:.0f} ns, under '
                            'IEEE 802.3 22.2.2.13')
    else:
        findings.append('PHY: the model reported no MDC timing')
    return findings, report


def grade(log: str, transcript: str, spec: dict, work: Path, status: int | None) -> tuple[list[str], list[str]]:
    """The findings and the report lines; `status` is the model's saved exit status, None when there is none."""
    sys.path.insert(0, str(ROOT / 'scripts'))
    import baremetal_uart_smoke as smoke
    findings, line = native(log, status)
    report = [line]
    to_ms = 1000.0 / spec['sys_hz']
    ready = lines(log, 'READY')
    if not ready:
        stopped = lines(log, 'STOPPED')
        findings.append(f'BOOT: no ready line{" (a stage refused)" if stopped else ""}; transcript {transcript!r}')
        return findings, report
    ready_at = int(ready[0][0])
    boot_ms = ready_at * to_ms
    banner = transcript.count('Milan split control firmware: boot')
    report.append(f'BOOT ready at bus cycle {ready_at} ({ready_at * spec["cpu_hz"] // spec["sys_hz"]} CPU cycles): '
                  f'{boot_ms:.3f} ms against {READY_BOUND_MS:.0f} ms; banners {banner}')
    if boot_ms > READY_BOUND_MS or banner != 1:
        findings.append(f'BOOT: {boot_ms:.3f} ms, {banner} banner(s)')
    writes = [(int(c), int(o, 16), int(v, 16)) for c, o, v in lines(log, 'CSRW') if int(c) <= ready_at]
    want = expected_writes(spec['shape'], work)
    got = [(o, v) for _, o, v in writes[:len(want)]]
    same = got == want
    report.append(f'TRACE {len(writes)} window writes before ready; the first {len(want)} '
                  f'{"equal" if same else "DIFFER FROM"} configure_fabric()\'s {len(want) - 3} and MAAP\'s one-owner 3')
    if not same:
        findings.append(f'TRACE: {[(hex(o), hex(v)) for o, v in got]} != {[(hex(o), hex(v)) for o, v in want]}')
    enables = [(o, v) for _, o, v in writes if o in (0x600, 0x920) and v & 1]
    if enables:
        findings.append(f'TRACE: a compatibility enable set: {enables}')
    uart = [(int(c), int(b, 16)) for c, b in lines(log, 'UART')]
    commands = [(int(c), name) for c, name in lines(log, 'IN')]
    answers = []
    for k, (start, name) in enumerate(commands):
        end = commands[k + 1][0] if k + 1 < len(commands) else uart[-1][0] + 1
        sent = [(c, b) for c, b in uart if start <= c < end]
        text = bytes(b for _, b in sent).decode('ascii', 'replace')
        answers.append(text)
        span = (sent[-1][0] - start) * to_ms if sent else float('inf')
        gap = max((b[0] - a[0] for a, b in zip(sent, sent[1:])), default=0) * to_ms
        first = (sent[0][0] - start) * to_ms if sent else float('inf')
        report.append(f'UART {name}: {len(sent)} bytes; span {span:.3f} ms; to the first byte {first:.3f} ms; '
                      f'longest gap between bytes {gap:.3f} ms; '
                      f'against {TICK_RULE_MS:.0f} ms and T_svc {T_SVC_MS:.0f} ms')
        if span > TICK_RULE_MS or gap > T_SVC_MS or first > T_SVC_MS:
            findings.append(f'UART: {name} holds the loop past its bound ({span:.3f} / {gap:.3f} / {first:.3f} ms)')
    phy_findings, phy_report = grade_phy(log, spec, ready_at)
    findings += phy_findings
    report += phy_report
    if len(answers) != 3:
        findings.append(f'UART: {len(answers)} commands answered of 3')
        return findings, report
    try:
        checks = smoke.grade(answers[0], answers[1], answers[2])
    except ValueError as error:
        findings.append(f'UART: the grader refused the transcript: {error}')
        return findings, report
    for name, ok, detail in checks:
        why = (f'; a difference by design: {DIFFERS[name]}' if name in DIFFERS and not ok else
               f'; not evidence: {STAND_IN[name]}' if name in STAND_IN else '')
        report.append(f'GRADER {name}: {"PASS" if ok else "FAIL"} ({detail}){why}')
        if ok == (name in DIFFERS) and name not in STAND_IN:
            findings.append(f'GRADER: {name} {"passes, against its listed difference" if ok else "fails"} ({detail})')
    return findings, report


def saved_status(out: Path) -> int | None:
    """The model's exit status a run saved in `out`, or None when it saved none."""
    try:
        return int((out / STATUS).read_text())
    except (OSError, ValueError):
        return None


def point(out: Path, at: tuple[str, int], regrade: bool, plant: str | None = None,
          model: tuple[Path, dict] | None = None, glue: str = 'discrete') -> tuple[list[str], list[str]]:
    """Build (unless regrading, or given the model and its spec: a native control's stand-in), run and grade one
    point, `at` its shape and interfaces, its mailbox hooked up by `glue` (GLUES); its findings and report."""
    shape, n_if = at
    if regrade:
        spec = json.loads((out / 'soc/soc.json').read_text())
    else:
        exe, spec = build(out, shape, n_if, plant, glue) if model is None else model
        (out / STATUS).unlink(missing_ok=True)
        # the model reads the image's ROM banks from the export's .init files
        with (out / 'sim.log').open('w') as sink:
            result = subprocess.run([str(exe), str(out / 'transcript.txt')], stdout=sink,
                                    stderr=subprocess.STDOUT, check=False, cwd=out / 'soc/gateware')
        (out / STATUS).write_text(f'{result.returncode}\n')
        print(f'COMMAND Vsim exited {result.returncode}')
    return grade((out / 'sim.log').read_text(), (out / 'transcript.txt').read_text(), spec, out / 'baremetal',
                 saved_status(out))


def phy_rows(sys_hz: int) -> list[str]:
    """A valid run's PHY lines (#919), as sim_main.cpp prints them: the arm's link down before any frame (#972), then
    the boot's poll probing one miss, two steady
    polls, the latched loss's, the loss's two and the return's, each poll's frames 0.2 ms apart; the advertisement
    (#840) after the first BMSR of the boot's poll and of each poll that publishes a loss, its writes' PHYW lines."""
    period = int(phy_constants()[0] * sys_hz / 1e6)
    a = PHY_ADDRESS
    steady = [(a, 1), (a, 0), (a, 15), (a, 9), (a, 10)]
    second = [(a, 1)] + steady
    read = [(a, 15), (a, 4), (a, 9), (a, 0)]
    boot = read + [(a, r, v) for r, v in ADVERTISED_BOOT] + [(a, 4), (a, 9)]
    loss = read + [(a, r, v) for r, v in ADVERTISED_LOSS] + [(a, 4), (a, 9)]
    probe = [(n, 2) for n in range(a + 1)]
    #: each poll: its frames, and the frame after which each word is published
    plan = [(probe + [(a, 1)] + boot + steady, {0: 0, len(probe) + len(boot) + len(steady): GIG_FULL}),
            (steady, {len(steady) - 1: GIG_FULL}), (steady, {len(steady) - 1: GIG_FULL}),
            ([(a, 1)] + loss + steady, {0: 0, len(loss) + len(steady): GIG_FULL}),
            ([(a, 1)] + loss + [(a, 1)], {0: 0, len(loss) + 1: 0}),
            (second[:2], {1: 0}), (second, {len(second) - 1: GIG_FULL})]
    events = {2: 'latched', 3: 'down', 5: 'back'}
    rows = ['PHYP 500000 0']
    for k, (frames, words) in enumerate(plan):
        start = 1_000_000 + k * period
        for j, frame in enumerate(frames):
            first = start + j * 20_000
            rows.append(f'PHYF {first} {first + 10_000} {frame[0]} {frame[1]}')
            if len(frame) == 3:
                rows.append(f'PHYW {first + 10_000} {frame[0]} {frame[1]} {frame[2]}')
            if j in words:
                rows.append(f'PHYP {first + 10_100} {words[j]}')
        if k in events:
            rows.append(f'PHYS {start + period // 2} {events[k]}')
    return rows


def stand_in(out: Path, shape: str, n_if: int, control: Control) -> tuple[Path, dict]:
    """A native control's model, and the spec its export would give: a program that writes a boot's transcript and
    prints a valid boot's observations as sim_main.cpp prints them (configure_fabric()'s writes and MAAP's
    one-owner report, the ready line, the three commands answered as the grader passes them, and the PHY's polls),
    then ends its log and exits as the control says."""
    spec = {'sys_hz': 100_000_000, 'cpu_hz': 100_000_000, 'shape': shape, 'interfaces': n_if}
    rows = [f'CSRW {k + 1} {o:03x} {v:08x}' for k, (o, v) in enumerate(expected_writes(shape, out / 'oracle'))]
    rows.append('READY 10000')
    for k, (command, answer) in enumerate(ANSWERS):
        start = 20000 + 100000 * k
        rows += [f'IN {start} {command}', *(f'UART {start + 100 * (j + 1)} {b:02x}'
                                             for j, b in enumerate(answer.encode()))]
    rows += phy_rows(spec['sys_hz']) + ['PHYT 50 60 120']
    log = '\n'.join(rows) + '\n' + control.ending
    transcript = BANNER + ''.join(answer for _, answer in ANSWERS)
    (out / 'soc/gateware').mkdir(parents=True, exist_ok=True)
    (out / 'soc/soc.json').write_text(json.dumps(spec))
    exe = out / 'stand-in'
    exe.write_text(f'#!{sys.executable}\nimport pathlib, sys\npathlib.Path(sys.argv[1]).write_bytes('
                   f'{transcript.encode()!r})\nsys.stdout.write({log!r})\nsys.exit({control.status})\n')
    exe.chmod(0o755)
    return exe, spec


def verdict(findings: list[str]) -> str:
    """PASS for none; NATIVE when every finding is the model's own verdict; OTHER when the observations failed."""
    return 'PASS' if not findings else 'NATIVE' if all(f.startswith('NATIVE:') for f in findings) else 'OTHER'


def native_controls(out: Path, shape: str, n_if: int) -> int:
    """Each native control graded on its run and on its regrade; the number not graded as they require."""
    wrong = 0
    for name, control in NATIVE_CONTROLS.items():
        where = out / name
        where.mkdir(parents=True, exist_ok=True)
        ran, _ = point(where, (shape, n_if), False, model=stand_in(where, shape, n_if, control))
        if not control.kept:
            (where / STATUS).unlink(missing_ok=True)
        regraded, _ = point(where, (shape, n_if), True)
        got = (verdict(ran), verdict(regraded))
        ok = got == (control.run, control.regrade)
        wrong += not ok
        print(f'NATIVE-CONTROL {name}: {"as required" if ok else "WRONG"} (run {got[0]}, regrade {got[1]}; '
              f'required {control.run}, {control.regrade}); findings: {ran} / {regraded}')
    print(f'ctrl_split_boot native controls: {len(NATIVE_CONTROLS) - wrong} of {len(NATIVE_CONTROLS)} as required')
    return wrong


def soc_plant(out: Path, shape: str, n_if: int) -> bool:
    """The SoC plant: the export without the product's flash window; True when it is refused, by name."""
    name, statement, words = SOC_PLANT
    if (HERE / 'boot_soc.py').read_text().count('milan_soc.ctrl_uncached_flash(soc)\n') != 1:
        raise RuntimeError(f"plant {name}: boot_soc.py does not call milan_soc.ctrl_uncached_flash once")
    out.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(BUDGET))
    import build as budget_build
    flash_map = budget_build.flash_map(out / 'split-soc/flash-map', shape)
    elf = image(out, 'image', (shape, n_if), ImageMaps(PROVISIONAL, flash_map), runtime(out))
    try:
        exported(out / 'soc', (shape, n_if), elf, flash_map, statement)
    except RuntimeError:
        refused = words in (out / 'soc.log').read_text()
    else:
        refused = False
    print(f'PLANT {name}: {"caught" if refused else "ESCAPED"} (the export {"is" if refused else "is not"} refused: '
          f"its flash window's regions)")
    return refused


def only_differ(first: list[str], second: list[str], names: tuple[str, ...]) -> bool:
    """Whether two exports' rows are the same rows in the same order, but for the values of exactly the named ones."""
    moved = [(a, b) for a, b in zip(first, second) if a != b]
    return (len(first) == len(second) and len(moved) == len(names)
            and all(a.startswith(name) and b.startswith(name) for name, (a, b) in zip(names, moved)))


def seed_plant(out: Path, shape: str, n_if: int) -> bool:
    """The hash seed's plant on a finished run in `out`: its SoC exported again under another seed; True when
    one_map refuses that export and the ISA string's rows, in their places, are all that differs."""
    name, seed, isa_rows = SEED_PLANT
    with mock.patch.dict(os.environ, PYTHONHASHSEED=seed):
        exported(out / 'seed-export', (shape, n_if), out / 'image/ctrl_app.elf', out / 'split-soc/flash-map')
    first, second = out / 'soc/csr.csv', out / 'seed-export/csr.csv'
    differ = sorted(set(rows(first)) ^ set(rows(second)))
    try:
        one_map(first, second)
    except RuntimeError:
        caught = only_differ(rows(first), rows(second), isa_rows)
    else:
        caught = False
    print(f'PLANT {name}: {"caught" if caught else "ESCAPED"} (the export under seed {seed} differs in {differ})')
    return caught


def edited_map(out: Path, name: str) -> Path:
    """A copy of a finished run's flash map, with one placement control's edit."""
    edited = out / f'map-{name}'
    shutil.rmtree(edited, ignore_errors=True)
    shutil.copytree(out / 'split-soc/flash-map', edited)
    port = json.loads((edited / 'flash_port.json').read_text())
    PLACEMENTS[name][0](port)
    (edited / 'flash_port.json').write_text(json.dumps(port))
    return edited


def export_verdict(out: Path, point: tuple[str, int], name: str, plant: str = 'pass') -> str:
    """How boot_soc.build ends on a finished run's image and the map with MOVED moved: REFUSED in its own words and
    naming the register, TAKEN, or OTHER for an export that failed in any other way."""
    try:
        exported(out / name, point, out / 'image/ctrl_app.elf', edited_map(out, 'register-moved'), plant)
    except RuntimeError:
        said = (out / f'{name}.log').read_text()
        return 'REFUSED' if DEVIATES in said and MOVED in said else 'OTHER'
    return 'TAKEN'


def placement_controls(out: Path, shape: str, n_if: int) -> int:
    """Each placement control on a finished run in `out`; the number not as required. map_deviations gives nothing
    on the true map and names each edit, and the export refuses the moved register. Each planted defect of that
    refusal must then let the same map through, which shows the export control can fail. Last, the hash seed's
    plant."""
    sys.path.insert(0, str(BUDGET))
    import split_soc
    csr = (out / 'soc/csr.csv').read_text()
    wrong = 0

    def said(name: str, ok: bool, detail: object) -> None:
        """One control's line; a control not as required counts."""
        nonlocal wrong
        wrong += not ok
        print(f'PLACEMENT {name}: {"as required" if ok else "WRONG"} ({detail})')

    found = split_soc.map_deviations(csr, out / 'split-soc/flash-map')
    said('true-map', not found, f'deviations {found}')
    for name, (_, words) in PLACEMENTS.items():
        found = split_soc.map_deviations(csr, edited_map(out, name))
        said(name, len(found) == 1 and words in found[0], f'deviations {found}')
    verdict_of = export_verdict(out, (shape, n_if), 'placement-export')
    said('export-refuses', verdict_of == 'REFUSED', f'export {verdict_of}')
    for plant, statement in GUARD_PLANTS.items():
        verdict_of = export_verdict(out, (shape, n_if), f'placement-{plant}', statement)
        wrong += verdict_of != 'TAKEN'
        print(f'PLANT {plant}: {"caught" if verdict_of == "TAKEN" else "ESCAPED"} (PLACEMENT; the export of the moved '
              f'{MOVED} ended {verdict_of})')
    wrong += not seed_plant(out, shape, n_if)
    total = 1 + len(PLACEMENTS) + 1 + len(GUARD_PLANTS) + 1
    print(f'ctrl_split_boot placement controls: {total - wrong} of {total} as required')
    return wrong


def self_test(out: Path, shape: str, n_if: int) -> int:
    """Every native control graded as it requires, then every plant graded a finding of its own kind in a run the
    model completed (no NATIVE finding), so its observations are a whole run's, the SoC plant refused, then the
    placement controls on the first plant's build; 0 when each is."""
    wrong = native_controls(out / 'native', shape, n_if)
    escaped = 0 if soc_plant(out / f'plant-{SOC_PLANT[0]}', shape, n_if) else 1
    for plant, (_, _, _, kind) in PLANTS.items():
        findings, _ = point(out / f'plant-{plant}', (shape, n_if), False, plant)
        completed = not any(f.startswith('NATIVE:') for f in findings)
        caught = completed and any(f.startswith(kind + ':') for f in findings)
        escaped += not caught
        print(f'PLANT {plant}: {"caught" if caught else "ESCAPED"} ({kind}; '
              f'{"the run completed" if completed else "the model did not complete its run"}); findings: {findings}')
    misplaced = placement_controls(out / f'plant-{next(iter(PLANTS))}', shape, n_if)
    print(f'ctrl_split_boot self-test: {len(NATIVE_CONTROLS) - wrong} of {len(NATIVE_CONTROLS)} native controls as '
          f'required; {len(PLANTS) + 1 - escaped} of {len(PLANTS) + 1} plants caught; {misplaced} placement controls '
          'wrong')
    return 1 if escaped or wrong or misplaced else 0


def main() -> int:
    """Build, run and grade one point."""
    parser = argparse.ArgumentParser(description=__doc__.split('\n', 1)[0])
    parser.add_argument('--build-dir', type=Path, required=True)
    parser.add_argument('--shape', default='endstation_ax7101_1x1_tdm8')
    parser.add_argument('--interfaces', type=int, choices=(1, 2), default=1)
    parser.add_argument('--glue', choices=GLUES, default='discrete',
                        help="the mailbox's hookup: the harness's own (default) or the product's window glue")
    parser.add_argument('--regrade', action='store_true', help='grade the log of an earlier run in --build-dir')
    parser.add_argument('--native-controls', action='store_true',
                        help='grade every native control (NATIVE_CONTROLS) under --build-dir, with no build')
    parser.add_argument('--placement-controls', action='store_true',
                        help='run the placement controls on the finished run in --build-dir')
    parser.add_argument('--self-test', action='store_true',
                        help='grade every native control, build and run every planted control (PLANTS) under '
                             '--build-dir, then run the placement controls; each must be graded as it requires')
    args = parser.parse_args()
    out = args.build_dir.resolve()
    os.environ['PYTHONHASHSEED'] = HASH_SEED
    try:
        if args.native_controls:
            return 1 if native_controls(out, args.shape, args.interfaces) else 0
        if args.placement_controls:
            return 1 if placement_controls(out, args.shape, args.interfaces) else 0
        if args.self_test:
            return self_test(out, args.shape, args.interfaces)
        findings, report = point(out, (args.shape, args.interfaces), args.regrade, glue=args.glue)
    except (RuntimeError, OSError, ValueError, KeyError) as error:
        print(f'REFUSED: {error}')
        return 2
    print('\n'.join(report))
    for finding in findings:
        print(f'FINDING: {finding}')
    print(f'ctrl_split_boot: {"FAIL" if findings else "PASS"} ({len(findings)} finding(s))')
    return 1 if findings else 0


if __name__ == '__main__':
    raise SystemExit(main())
