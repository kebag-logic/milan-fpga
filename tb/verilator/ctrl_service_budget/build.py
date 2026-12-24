# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Link the split image, export the test SoC and compile its native model.

The image is ctrl_srp_image.py --with-aecp --layout split, unmodified, on the runtime ctrl_image_runtime.py builds
(through runtime_ssp.py, #723). Its saved-state flash port is compiled against the split SoC's own map (flash_map():
gen_flash_port.py over the csr.csv milan_soc.py exports for the shape, #665), and the test SoC places the flash and
timer0 there. Every input of the native model and of its run is hashed into build.json: the checkout's sources, the
firmware source trees the image is compiled from, the image, its runtime archives and the ROM files the model reads at
run time, the exported SoC Verilog and the CPU netlist. A reused or regraded build is refused when any of them
changed, is missing, or is recorded under a key that does not resolve (reused()).
"""
from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import arm_path
import declaring_outputs
import notice_window
import observers
import talker_notice
import poll_items
import save_window

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SIBLING = ROOT / 'tb/verilator/fw_service_budget'
SIM_LIMIT_S = 60
#: make's parallelism for the native model (-j16).
JOBS = 16


def run(argv: list[str], log: Path, cwd: Path | None = None) -> None:
    """Run one build step in the foreground; its whole output goes to its log."""
    print('COMMAND', shlex.join(argv), flush=True)
    with log.open('w') as sink:
        result = subprocess.run(argv, cwd=cwd, stdout=sink, stderr=subprocess.STDOUT, check=False)
    if result.returncode:
        raise RuntimeError(f'{argv[0]} exited {result.returncode}; see {log.name}')


#: THE STEP's call in a pass that takes nothing (ctrl_loop.c).
STEP_SPAN = '\tif (l->step != NULL && work == 0u) {\n\t\tbool waits = l->step(l->step_ctx, deadline);\n'
#: Planted firmware defects for the controls: each is (source file, unique anchor, replacement),
#: the control group its control paths are in, and the variant it needs.
MUTATIONS = {
    # #665's planted over-budget path: ADP's receive handler spins before it hands the
    # record to the core, so every ADP record's service exceeds its 20 ms budget, min(T_svc,
    # 200 ms) (FR_NFR.md 3.4.1), on the cacheless CPU the controls run on (README, Controls).
    'slow-adp-rx': ('adp/adp_mbx.c', '\tadp_rx(&i->adp, f->bytes, f->len);\n}',
                    '\tfor (volatile uint32_t n = 0; n < 32000u; ++n) {\n\t}\n'
                    '\tadp_rx(&i->adp, f->bytes, f->len);\n}', 'control', 'none'),
    # The SHUTDOWN path's planted defect (MAILBOX_SPLIT.md:523): disabling ADP spins before
    # each interface's ENTITY_DEPARTING, so the path exceeds its 20 ms budget.
    'slow-adp-shutdown': ('adp/adp_mbx.c', '\tfor (unsigned k = 0; k < MBX_N_IF; ++k) {\n\t\tadp_set_enable(',
                          '\tfor (volatile uint32_t n = 0; !enable && n < 32000u; ++n) {\n\t}\n'
                          '\tfor (unsigned k = 0; k < MBX_N_IF; ++k) {\n\t\tadp_set_enable(',
                          'control-shutdown', 'shutdown-entry'),
    # #665's planted store step: the loop takes THE STEP in every pass and hands it a deadline no pass
    # reaches, so the saved-state store takes its flash step in whatever pass owes it, as before
    # ctrl_loop.h's THE STEP. A pass of a save's windows must then exceed the share while every row fits
    # (save_window.py).
    'store-step-unbounded': ('loop/ctrl_loop.c', STEP_SPAN, STEP_SPAN.replace(
        'deadline);', 'deadline + 0x40000000u);').replace('l->step != NULL && work == 0u', 'l->step != NULL'),
                             ','.join(save_window.row_names()), 'none'),
    # #665's planted age limit removed: the step is taken only in a pass that took no input, as before
    # ctrl_loop.h's age limit, so under input that leaves no pass empty (save-starved) the save never advances
    # and is not durable within its stated worst case (save_window.bound_ms).
    'store-step-ageless': ('loop/ctrl_loop.c', 'l->step_age > CTRL_LOOP_STEP_AGE',
                           'l->step_age > CTRL_LOOP_STEP_AGE + l->step_age', 'save-starved', 'none'),
    # #665's planted heavier aged step: the pass given whole to an aged step holds the CPU AGED_HEAVIER_US longer,
    # by the step's own clock, about one read-back step more, so a row of an aged window (save_window.aged_window)
    # whose aged step lands among its records must go over its budget while the pass stays within the share.
    'store-step-aged-heavier': ('loop/ctrl_loop.c',
                                '\t\t\t(void)l->step(l->step_ctx, deadline);\n',
                                '\t\t\t(void)l->step(l->step_ctx, deadline);\n'
                                '\t\t\tfor (uint32_t at = l->clock(l->clock_ctx);'
                                ' l->clock(l->clock_ctx) - at < 800u;) {\n'
                                '\t\t\t}\n',
                                ','.join(g for g in save_window.aged_names() if '@verify-aged2-' in g), 'none'),
    # #665's planted round without a pass given whole: a change notice is taken only in a pass that took no input and
    # dispatched no centisecond or beside an aged step or a build, so under input that leaves no pass empty the
    # retried notice is committed later than its 20 ms after its port's answer (notice_window.py).
    'retry-ageless': ('loop/ctrl_loop.c', '(!l->round_one || l->retry_first) && l->retry_aged(l->retry_ctx)',
                      '(!l->round_one || l->retry_first) && l->retry_aged == NULL', ','.join(notice_window.names()),
                      'answering-later'),
    # #665's planted age on the build: an MRPDU owed waits 300 passes before THE TRANSMIT's pass, so an MRPDU a
    # timer owes is committed past its bound, CTRL_LOOP_TX_BOUND_MS (mrpdu_grade.BUDGET_MS, 49 ms; FR_NFR.md 3.4.1).
    'transmit-aged': ('srp/srp_mbx.c',
                      '    return m->tx_owed != 0u && !m->owed_len && !m->loop->ticks_owed && !mbx_tick_pending();\n',
                      '    static unsigned held;\n    held = m->tx_owed != 0u ? held + 1u : 0u;\n'
                      '    return held > 300u && !m->owed_len && !m->loop->ticks_owed && !mbx_tick_pending();\n',
                      ','.join(notice_window.names()), 'answering-later'),
    **poll_items.PLANTS, **save_window.PLANTS, **talker_notice.PLANTS, **declaring_outputs.PLANTS,
}
#: The controls whose finding is a pass over the per-pass share with every row within its budget, not a row's miss.
SHARE_CONTROLS = ('store-step-unbounded',)
#: The controls whose finding is a save not durable within its stated worst case, by its group's name.
SAVE_CONTROLS = ('store-step-ageless', *save_window.PLANTS)
#: The controls whose finding is a row of an aged window over its budget, with no refusal.
AGED_CONTROLS = ('store-step-aged-heavier',)
#: The controls whose finding is the retried notice later than its bound in every group, with no refusal.
NOTICE_CONTROLS = ('retry-ageless',)
#: The controls whose finding is every group's longest timer-driven MRPDU over its bound, with no refusal.
SRP_CONTROLS = ('transmit-aged',)
#: The controls whose finding is a pass's polls base or a heavy item over its stated cost, by its STATED words.
POLL_CONTROLS = poll_items.CONTROLS
#: The controls whose finding is their group's heaviest instance of a kind dearer than on this tree's unplanted image,
#: measured in the same run, by more than a stated margin (poll_items.REFERENCE_CONTROLS).
REFERENCE_CONTROLS = poll_items.REFERENCE_CONTROLS


#: Labelled test-code arms, each a scratch copy of the size fixture (ctrl_aecp_image.c), never the formal measurement.
#: answering-ports: the four observation ports answer zeroed values instead of 'unavailable'. All four are contract
#: 2.3's face block (aecp_face.c: stream, avb, path and counters, each a bounded window read that the datapath, held
#: idle here, never answers; GET_AS_PATH's since #897); the arm replaces them in the face's ports, before the core takes
#: them, path with arm_path.py's, and gives AECP a reset port, so a REBOOT is accepted as on the platform (ctrl_plat.c;
#: #871). With the unmodified fixture, AECP retries each pending change notice 1 ms later forever (aecp.c, retry_at =
#: now + 1), and this arm separates that retry from each path's cost. shutdown-entry: the linked image never disables
#: ADP, so a poll does it once at NOW_MS scenario.SHUTDOWN_MS, the only input of the SHUTDOWN path
#: (MAILBOX_SPLIT.md:523); it costs one NOW_MS read a pass. answering-later: the face block's stream observation stays
#: unanswered, as with the unmodified fixture, until the first attempt at or after NOW_MS notice_window.ANSWER_MS fails;
#: that attempt calls retry_port_answers, whose entry the testbench reports (ENTRY), and every later one answers zeroed
#: values, so the port answers just after a retry failed: the retried notice's row (notice_window.py) starts there.
#: valid-destinations (#895): the fixture's ACMP source port reports destinations as the platform's does, so its group's
#: probes open DA gates and SRP declares Talkers. declaring-outputs (#943): answering-ports with valid-destinations'
#: source port and every STREAM_OUTPUT declaring, so the AECP bridge completes each whole observation of one
#: (declaring_outputs.py).
VARIANTS = {
    'answering-ports': [
        ('#include "wire.h"\n', '#include "wire.h"\n#include <string.h>\n' + arm_path.INCLUDES),
        ('static struct aecp_face image_face;\n',
         'static struct aecp_face image_face;\n'
         'static bool b_stream(void *ctx, unsigned i, uint16_t t, uint16_t n, struct aecp_stream_info *v)\n'
         '{ (void)ctx; (void)i; (void)t; (void)n; memset(v, 0, sizeof *v); return true; }\n'
         'static bool b_avb(void *ctx, unsigned i, uint16_t n, struct aecp_avb_info *v)\n'
         '{ (void)ctx; (void)i; (void)n; memset(v, 0, sizeof *v); return true; }\n'
         + arm_path.B_PATH +
         'static bool b_counters(void *ctx, unsigned i, uint16_t t, uint16_t n, struct aecp_counters *v)\n'
         '{ (void)ctx; (void)i; (void)t; (void)n; memset(v, 0, sizeof *v); return true; }\n'),
        ('    aecp_face_init(&image_face,&image_platform);\n',
         '    aecp_face_init(&image_face,&image_platform);\n'
         '    image_face.ports.stream=b_stream;\n'
         '    image_face.ports.avb=b_avb;\n'
         '    image_face.ports.path=b_path;\n'
         '    image_face.ports.counters=b_counters;\n'),
        ('        .events=image_events,.latency=image_latency};\n',
         '        .events=image_events,.latency=image_latency,.reboot=true};\n'),
    ],
    'shutdown-entry': [
        ('int main(void)\n{',
         '// The SHUTDOWN path\'s test-only input (#665; MAILBOX_SPLIT.md:523): ADP is disabled once.\n'
         'static bool shutdown_entry(void *ctx)\n{\n    static bool fired;\n    (void)ctx;\n'
         '    if (!fired && mbx_now_ms() >= SHUTDOWN_MS) {\n        fired = true;\n'
         '        adp_mbx_set_enable(&image_app.adp, false);\n    }\n    return false;\n}\n\n'
         'int main(void)\n{'),
        ('    ctrl_loop_run(&image_app.loop);',
         '    if (!ctrl_loop_add_poll(&image_app.loop, shutdown_entry, NULL)) return 7;\n'
         '    ctrl_loop_run(&image_app.loop);'),
    ],
    'answering-later': [
        ('#include "wire.h"\n', '#include "wire.h"\n#include <string.h>\n'),
        ('static struct aecp_face image_face;\n',
         'static struct aecp_face image_face;\n'
         '// The retried notice\'s row (#665, THE RETRY): the face\'s stream observation stays unanswered until an\n'
         '// attempt at or after NOW_MS ANSWER_MS fails, then answers; the entry marks the moment it starts to.\n'
         'static bool (*face_stream)(void *, unsigned, uint16_t, uint16_t, struct aecp_stream_info *);\n'
         'static bool answering;\n'
         'void retry_port_answers(void);\n'
         '__attribute__((noinline)) void retry_port_answers(void) { answering = true; }\n'
         'static bool l_stream(void *ctx, unsigned i, uint16_t t, uint16_t n, struct aecp_stream_info *v)\n'
         '{\n'
         '    if (answering) { memset(v, 0, sizeof *v); return true; }\n'
         '    bool ok = face_stream(ctx, i, t, n, v);\n'
         '    if (!ok && mbx_now_ms() >= ANSWER_MS) retry_port_answers();\n'
         '    return ok;\n'
         '}\n'),
        ('    aecp_face_init(&image_face,&image_platform);\n',
         '    aecp_face_init(&image_face,&image_platform);\n'
         '    face_stream=image_face.ports.stream;\n'
         '    image_face.ports.stream=l_stream;\n'),
    ],
    'answering-every-port': [
        ('static struct aecp_face image_face;\n',
         'static struct aecp_face image_face;\n'
         '// Every notice pending at once (#665, the amended notice bound): every observation port stays unanswered,\n'
         '// and the first notice to wait marks every notice the model holds. From the first attempt at or after\n'
         '// NOW_MS ANSWER_MS to fail, whose entry marks the moment, the ports answer once its round is over; each\n'
         '// reader has zeroed what it reads, so an answer writes nothing. GET_AS_PATH is the face\'s too (#897), so\n'
         '// a_path stands in its port as in GET_AVB_INFO\'s and GET_COUNTERS\'.\n'
         'static uint32_t answer_from = UINT32_MAX;\n'
         'static bool answering;\n'
         'void retry_port_answers(void);\n'
         '__attribute__((noinline)) void retry_port_answers(void) { __asm__ volatile(""); }\n'
         'static bool a_path(void *ctx, unsigned i, uint16_t n, uint64_t *v, size_t cap, size_t *count)\n'
         '{ (void)ctx; (void)i; (void)n; (void)v; (void)cap; (void)count; return answering; }\n'
         'static bool l_stream(void *ctx, unsigned i, uint16_t t, uint16_t n, struct aecp_stream_info *v)\n'
         '{\n'
         '    (void)ctx; (void)i; (void)t; (void)n; (void)v;\n'
         '    if (answer_from == UINT32_MAX && image_aecp.core.now >= ANSWER_MS) {\n'
         '        retry_port_answers();\n'
         '        answer_from = image_aecp.core.now + ROUND_MS;\n'
         '    }\n'
         '    answering = image_aecp.core.now >= answer_from;\n'
         '    return answering;\n'
         '}\n'
         'static bool every_notice(void *ctx)\n'
         '{\n'
         '    (void)ctx;\n'
         '    if (image_aecp.core.notices) {\n'
         '        --image_app.loop.n_polls;\n'
         '        for (size_t n = 0; n < image_model.count; ++n)\n'
         '            aecp_changed(&image_aecp.core, image_model.descriptors[n].type,\n'
         '                         image_model.descriptors[n].index, 15u);\n'
         '    }\n'
         '    return false;\n'
         '}\n'),
        ('    aecp_face_init(&image_face,&image_platform);\n',
         '    aecp_face_init(&image_face,&image_platform);\n'
         '    image_face.ports.stream=l_stream;\n'
         '    image_face.ports.avb=(__typeof__(image_face.ports.avb))(void (*)(void))a_path;\n'
         '    image_face.ports.path=a_path;\n'
         '    image_face.ports.counters=(__typeof__(image_face.ports.counters))(void (*)(void))a_path;\n'),
        ('    ctrl_loop_run(&image_app.loop);',
         '    (void)ctrl_loop_add_poll(&image_app.loop, every_notice, NULL);\n'
         '    ctrl_loop_run(&image_app.loop);'),
    ],
}
VARIANTS.update(talker_notice.VARIANTS)
VARIANTS[declaring_outputs.NAME] = [*VARIANTS['answering-ports'], *declaring_outputs.FIXTURE_EDITS]
#: Each variant's test-only entries the testbench reports besides ENTRY_SYMBOLS, by symbol.
VARIANT_ENTRIES = {'answering-later': ('retry_port_answers',), 'answering-every-port': ('retry_port_answers',),
                   declaring_outputs.NAME: (declaring_outputs.ENTRY,)}


@dataclasses.dataclass(frozen=True)
class Plant:
    """A planted firmware defect that a client of this harness builds and grades itself (#665,
    nvm_split_target): its name, its source file under sw/firmware (ctrl/... or ctrl_nvm/...), an
    anchor unique in that file and what replaces it. MUTATIONS' controls are run.py's own."""
    name: str
    path: str
    anchor: str
    replacement: str


@dataclasses.dataclass(frozen=True)
class Variant:
    """A labelled test-code arm that a client of this harness builds and grades itself: its name and
    its edits of the size fixture, ctrl_aecp_image.c, each (unique anchor, replacement). VARIANTS'
    arms are run.py's own."""
    name: str
    edits: tuple[tuple[str, str], ...]


def label(selection: str | Plant | Variant) -> str:
    """A selection's name, as build.json records it."""
    return selection if isinstance(selection, str) else selection.name


def variant_fixture(out: Path, variant: str | Variant) -> Path:
    """A scratch copy of the fixture's test directory files with the variant's edits."""
    test = ROOT / 'sw/firmware/ctrl/test'
    scratch = out / 'fixture-variant'
    scratch.mkdir(parents=True, exist_ok=True)
    for name in ('ctrl_aecp_image.c', 'ctrl_image.c', 'ctrl_image.ld'):
        (scratch / name).write_bytes((test / name).read_bytes())
    path = scratch / 'ctrl_aecp_image.c'
    source = path.read_text()
    import scenario
    for anchor, replacement in (variant.edits if isinstance(variant, Variant) else VARIANTS[variant]):
        if source.count(anchor) != 1:
            raise RuntimeError(f'variant {label(variant)}: an anchor is not unique in ctrl_aecp_image.c: {anchor!r}')
        source = source.replace(anchor, replacement.replace('SHUTDOWN_MS', f'{scenario.SHUTDOWN_MS}u')
                                .replace('ANSWER_MS', f'{notice_window.ANSWER_MS}u')
                                .replace('ROUND_MS', f'{notice_window.ROUND_MS}u'))
    path.write_text(source)
    return scratch


#: The image's source option for each firmware tree a planted defect can be in.
PLANT_TREES = {'ctrl': '--ctrl-source', 'ctrl_nvm': '--nvm-source'}


def mutated_source(out: Path, mutation: str | Plant) -> list[str]:
    """The image's source option for a scratch copy of the planted defect's firmware tree, never
    the tree: the control firmware for MUTATIONS, or the tree a Plant names."""
    if isinstance(mutation, str):
        path, anchor, replacement, _, _ = MUTATIONS[mutation]
        mutation = Plant(mutation, path if path.startswith('ctrl_nvm/') else f'ctrl/{path}', anchor, replacement)
    tree_name, _, path = mutation.path.partition('/')
    if tree_name not in PLANT_TREES:
        raise RuntimeError(f'mutation {mutation.name}: {mutation.path} is in no firmware tree the image takes')
    tree = out / f'{tree_name}-mutant'
    shutil.rmtree(tree, ignore_errors=True)
    shutil.copytree(ROOT / 'sw/firmware' / tree_name, tree, ignore=shutil.ignore_patterns('__pycache__'))
    source = (tree / path).read_text()
    if source.count(mutation.anchor) != 1:
        raise RuntimeError(f'mutation {mutation.name}: its anchor is not unique in {path}')
    (tree / path).write_text(source.replace(mutation.anchor, mutation.replacement))
    return [PLANT_TREES[tree_name], str(tree)]


#: The one point the planner's ledger lets plan past the 56-RAMB36 budget (ctrl_memory.LEDGERED),
#: by its name, which this harness gives only its measurement of that point: the image
#: (ctrl_srp_image.py --ledgered-point) and the SoC plan (split_soc.ledgered_plan). The product SoC
#: build names none (#665; docs/design/SPLIT_CONTROL_MEMORY.md section 5).
#: #584: the 8x8 image with one interface is a ledgered point too, since each STREAM_PORT_INPUT owns an AUDIO_CLUSTER.
LEDGERED_POINTS = {('endstation_ax7101_8x8', 2): '8x8-two-interfaces',
                   ('endstation_ax7101_8x8', 1): '8x8-one-interface'}


def ledgered_point(shape: str, n_if: int) -> str | None:
    """The ledgered point's name when this build is that point, else None."""
    return LEDGERED_POINTS.get((shape, n_if))


def firmware(out: Path, shape: str, n_if: int, mutation: str | Plant = 'none', variant: str | Variant = 'none',
             flash_map: Path | None = None, mailbox: int | None = None) -> Path:
    """The runtime archives, then the linked split image (a planted copy for a control,
    or the labelled variant arm), planned as the ledgered point at that point only, its flash
    port on flash_map (gen_flash_port.py's) or, without one, on the RV32 stand-ins; its mailbox at
    `mailbox` (mailbox_at.py), or None at the fixture's placeholder."""
    import pythondata_software_picolibc as picolibc
    import pythondata_software_compiler_rt as compiler_rt
    import litex
    out.mkdir(parents=True, exist_ok=True)
    runtime = out / 'runtime'
    run([sys.executable, '-B', str(HERE / 'runtime_ssp.py'), '--picolibc', picolibc.data_location,
         '--compiler-rt', compiler_rt.data_location,
         '--litex-software', str(Path(litex.__file__).parent / 'soc/software'),
         '--output', str(runtime)], out / 'runtime.log', cwd=ROOT)
    image = out / 'image'
    source = [] if mutation == 'none' else mutated_source(out, mutation)
    entry = [str(ROOT / 'sw/firmware/ctrl/test/ctrl_srp_image.py')]
    if variant != 'none':
        entry = [str(HERE / 'fixture_variant.py'), str(variant_fixture(out, variant))]
    if mailbox is not None:
        entry = [str(HERE / 'mailbox_at.py'), f'0x{mailbox:08x}',
                 str(variant_fixture(out, variant)) if variant != 'none' else '-']
    ledgered = ledgered_point(shape, n_if)
    run([sys.executable, '-B', *entry,
         '--config', str(ROOT / 'configs' / (shape + '.yaml')), '--interfaces', str(n_if),
         '--with-aecp', '--layout', 'split', '--output', str(image), *source,
         *([] if ledgered is None else ['--ledgered-point', ledgered]),
         *([] if flash_map is None else ['--flash-map', str(flash_map)]),
         '--libc', str(runtime / 'libc.a'), '--compiler-runtime', str(runtime / 'libcompiler_rt.a')],
        out / 'image.log', cwd=ROOT)
    return image / 'ctrl_app.elf'


def split_argv(argv: list[str], elf: Path) -> list[str]:
    """`argv` without the --ctrl-mailbox and --ctrl-firmware <image> it carries, then this image's pair once.
    A split config's own argv names the builder's platform image (#665); the harness links its own, so the
    export names exactly one image, and the result is the all-fabric config's argv with the pair appended."""
    kept, skip = [], False
    for k, arg in enumerate(argv):
        if skip or arg == '--ctrl-mailbox':
            skip = False
            continue
        if arg == '--ctrl-firmware' and k + 1 == len(argv):
            raise RuntimeError('the config argv ends in --ctrl-firmware with no image')
        skip = arg == '--ctrl-firmware'
        if not skip:
            kept.append(arg)
    return [*kept, '--ctrl-mailbox', '--ctrl-firmware', str(elf)]


def soc_export(out: Path, shape: str, elf: Path) -> Path:
    """The split SoC as milan_soc.py exports it for the shape's config with this image
    (--ctrl-mailbox --ctrl-firmware, no software, as test_ctrl_memory.py drives it): the directory
    holding its csr.csv and LiteX's csr.h. The end-station builder writes the config's outputs
    where milan_soc.py reads them, its own ignored directories."""
    sys.path.insert(0, str(ROOT / 'sw/builder'))
    import endstation_builder as eb
    config = ROOT / 'configs' / (shape + '.yaml')
    with contextlib.redirect_stdout(io.StringIO()):
        eb.build(str(config))
    argv = split_argv([*eb.emit_soc_argv(eb.load_config(str(config))), '--entity-gen-dir',
                       str(ROOT / eb.GEN_CONFIG_DIR / shape)], elf)
    soc = out / 'soc'
    run([sys.executable, '-B', str(ROOT / 'sw/litex/milan_soc.py'), *argv, '--no-compile-software',
         '--output-dir', str(soc)], out / 'soc.log', cwd=ROOT / 'sw/litex')
    return soc


def port_map(soc: Path, out: Path) -> dict:
    """gen_flash_port.py over one export into out; its map without the digests of the files it read."""
    run([sys.executable, '-B', str(ROOT / 'sw/firmware/ctrl_nvm/plat/gen_flash_port.py'),
         '--csr-csv', str(soc / 'csr.csv'), '--csr-h', str(soc / 'software/include/generated/csr.h'),
         '--out', str(out)], out.with_suffix('.log'))
    return {k: v for k, v in json.loads((out / 'flash_port.json').read_text()).items() if k != 'source'}


def flash_map(generated: Path, shape: str) -> Path:
    """The flash port's map in generated, from the split SoC's csr.csv (#665): the SoC exported with
    the shape's one-interface image on the RV32 stand-ins (the product SoC build plans no
    ledgered point, so no two-interface image), then again with that image linked against the
    map. The two maps must be the same, or the CSR map would depend on the image."""
    work = generated.parent
    first = firmware(work / 'stand-ins', shape, 1)
    mapped = port_map(soc_export(work / 'stand-ins', shape, first), generated)
    again = port_map(soc_export(work / 'mapped', shape, firmware(work / 'mapped', shape, 1, flash_map=generated)),
                     work / 'flash-map-again')
    if again != mapped:
        raise RuntimeError(f'the split SoC exports another flash map with the image linked against it: '
                           f'{mapped} then {again}')
    return generated


#: The labelled hybrid-XIP arm (#665, decision D3): the anchor in plat/ctrl_split.ld that places all code in rom, and
#: what replaces it. Every other function executes from the QSPI flash window behind the instruction cache. rom keeps
#: the reset entry, the saved-state flash driver (nvm_flash_litespi.c), .rodata and the initial values of .data, which
#: the core reads through its cacheless data bus. The driver stays in block RAM as D3 requires: a CPU fetching from the
#: flash cannot also hold the flash's command master, so the driver's own fetches would wait behind its chip select.
XIP_TEXT = ('\t.text :\n\t{\n\t\tKEEP(*(.text.start))\n',
            '\t.entry : { KEEP(*(.text.start)) *-nvm_flash_litespi.o(.text .text.*) } > rom\n'
            '\t.text : ALIGN(4)\n\t{\n')
#: The close of that placement and what replaces it: the service loop's hot code, which the script
#: places ahead of the rest (#665), moves to flash with it, in the same order.
XIP_END = ('\t\t*(.text .text.*)\n\t} > rom\n', '\t\t*(.text .text.*)\n\t} > flash\n')


def xip_offset() -> int:
    """The flash offset of the arm's code: the first erase block past the product's AEM slot."""
    sys.path.insert(0, str(ROOT / 'sw/litex'))
    import milan_soc
    aem = milan_soc.FLASHBOOT_LAYOUT['aem']
    return -(-(aem['offset'] + aem['size']) // milan_soc.FLASH_ERASE_BLOCK) * milan_soc.FLASH_ERASE_BLOCK


def xip_script(script: str, flash: int, end: int) -> str:
    """plat/ctrl_split.ld with its code past the reset entry in a flash region from flash to end."""
    if (script.count(XIP_TEXT[0]) != 1 or script.count(XIP_END[0]) != 1 or
            script.count('INCLUDE regions.ld\n') != 1):
        raise RuntimeError('xip: plat/ctrl_split.ld no longer has its rom code placement')
    return script.replace(XIP_TEXT[0], XIP_TEXT[1]).replace(XIP_END[0], XIP_END[1]).replace(
        'INCLUDE regions.ld\n', f'INCLUDE regions.ld\nMEMORY {{ flash (rx) : ORIGIN = 0x{flash:08x}, '
        f'LENGTH = 0x{end - flash:x} }}\n')


def xip_image(out: Path, elf: Path, window: int) -> tuple[Path, Path, Path]:
    """Relink the image's own objects with its code in the flash window, through ctrl_srp_image.link.

    Returns the relinked ELF (its symbols and link map), the ELF rom is built
    from (the relinked one without its flash code) and the flash device's
    image (erased bytes, then the code at xip_offset()).
    """
    import shutil
    sys.path[:0] = [str(ROOT / 'sw/firmware/ctrl/test'), str(ROOT / 'sw/firmware/gtest')]
    import ctrl_srp_image
    import fw_rv32
    cc = fw_rv32.compiler()
    src = out / 'xip-source'
    (src / 'plat').mkdir(parents=True, exist_ok=True)
    plat = ROOT / 'sw/firmware/ctrl/plat'
    (src / 'plat/ctrl_split.ld').write_text(xip_script((plat / 'ctrl_split.ld').read_text(), window + xip_offset(),
                                                       window + 0x1000000))
    shutil.copy(plat / 'ctrl_split_start.S', src / 'plat/ctrl_split_start.S')
    objects = sorted(elf.parent.glob('[0-9]*-*.o'), key=lambda p: int(p.name.split('-', 1)[0]))
    linked = out / 'xip'
    linked.mkdir(exist_ok=True)
    # The scenario reads the image's generated entity headers beside the ELF it is given.
    for header in elf.parent.glob('*_gen.h'):
        shutil.copy(header, linked / header.name)
    xip_elf, _ = ctrl_srp_image.link(cc, src, linked, objects,
                                     [out / 'runtime/libc.a', out / 'runtime/libcompiler_rt.a'], 'split')
    objcopy = cc.removesuffix('gcc') + 'objcopy'
    rom_elf = linked / 'ctrl_app_rom.elf'
    run([objcopy, '--remove-section=.text', str(xip_elf), str(rom_elf)], linked / 'rom.log')
    code = linked / 'code.bin'
    run([objcopy, '-O', 'binary', '--only-section=.text', str(xip_elf), str(code)], linked / 'code.log')
    image = out / 'flash.bin'
    image.write_bytes(b'\xff' * xip_offset() + code.read_bytes())
    return xip_elf, rom_elf, image


def symbols(elf: Path) -> dict[str, int]:
    """The linked image's text symbols: every global one, each defined once, and each static one no other shares."""
    sys.path.insert(0, str(ROOT / 'sw/firmware/gtest'))
    import fw_rv32
    cc = fw_rv32.compiler()
    if cc is None:
        raise RuntimeError('the pinned RV32 compiler is required')
    listing = subprocess.check_output([cc.removesuffix('gcc') + 'nm', '-S', str(elf)], text=True)
    table: dict[str, int] = {}
    functions = []
    for line in listing.splitlines():
        fields = line.split()
        if len(fields) == 4 and fields[2] in 'tT':
            functions.append([fields[3], int(fields[0], 16), int(fields[1], 16)])
            if fields[2] == 'T':
                if fields[3] in table:
                    raise RuntimeError(f'global text symbol {fields[3]} is defined twice')
                table[fields[3]] = int(fields[0], 16)
    (elf.parent / 'functions.json').write_text(json.dumps(sorted(functions, key=lambda f: f[1])) + '\n')
    # a static function a timer calls back, or a probe starts at, has its name once
    names = [f[0] for f in functions]
    table.update({name: start for name, start, _ in functions if name not in table and names.count(name) == 1})
    return table


def code_modules(mapfile: Path) -> tuple[list[str], list[tuple[int, int, int]]]:
    """Each linked text input section and the source module it came from, off the link map.

    A module is the object's source stem (ctrl_srp_image.py names objects
    <index>-<stem>.o); a runtime archive member is rt_<member>.
    """
    text = mapfile.read_text()
    body = text[text.index('Linker script and memory map'):]
    # One input section: its name, then (on the same line or the next) address, size, object.
    rows = re.findall(r'^ \.text(?:\.\S+)?\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)\s+(\S+)$', body, re.M)
    names: list[str] = []
    spans = []
    for start, size, path in rows:
        if not int(size, 16):
            continue
        stem = Path(path).name
        match = re.fullmatch(r'\d+-(.+)\.o', stem)
        member = re.fullmatch(r'lib\w+\.a\((\w+)\.o\)', stem)
        label = match.group(1) if match else f'rt_{member.group(1)}' if member else Path(stem).stem
        if label not in names:
            names.append(label)
        spans.append((int(start, 16), int(start, 16) + int(size, 16), names.index(label)))
    spans.sort()
    for (_, end, _), (start, _, _) in zip(spans, spans[1:]):
        if start < end:
            raise RuntimeError('overlapping text sections in the link map')
    return names, spans


#: The testbench's observers: accessor name, its C++ type, the module and the variable it reads.
ACCESSORS = (
    ('commit_valid', 'bool', 'VexiiRiscv', 'WhiteboxerPlugin_logic_commits_ports_0_valid'),
    ('commit_pc', 'std::uint32_t', 'VexiiRiscv', 'WhiteboxerPlugin_logic_commits_ports_0_pc'),
    ('trap_valid', 'bool', 'VexiiRiscv', 'WhiteboxerPlugin_logic_trap_ports_0_valid'),
    ('trap_interrupt', 'bool', 'VexiiRiscv', 'WhiteboxerPlugin_logic_trap_ports_0_interrupt'),
    ('trap_cause', 'unsigned', 'VexiiRiscv', 'WhiteboxerPlugin_logic_trap_ports_0_cause'),
    ('fetch_cmd_valid', 'bool', 'VexiiRiscv', 'FetchCachelessPlugin_logic_bus_cmd_valid'),
    ('fetch_cmd_ready', 'bool', 'VexiiRiscv', 'FetchCachelessPlugin_logic_bus_cmd_ready'),
    ('fetch_cmd_id', 'unsigned', 'VexiiRiscv', 'FetchCachelessPlugin_logic_bus_cmd_payload_id'),
    ('fetch_address', 'std::uint32_t', 'VexiiRiscv', 'FetchCachelessPlugin_logic_bus_cmd_payload_address'),
    ('fetch_rsp_valid', 'bool', 'VexiiRiscv', 'FetchCachelessPlugin_logic_bus_rsp_valid'),
    ('fetch_rsp_id', 'unsigned', 'VexiiRiscv', 'FetchCachelessPlugin_logic_bus_rsp_payload_id'),
    ('fetch_rsp_error', 'bool', 'VexiiRiscv', 'FetchCachelessPlugin_logic_bus_rsp_payload_error'),
    ('lsu_cmd_valid', 'bool', 'VexiiRiscv', 'LsuCachelessPlugin_logic_bus_cmd_valid'),
    ('lsu_cmd_ready', 'bool', 'VexiiRiscv', 'LsuCachelessPlugin_logic_bus_cmd_ready'),
    ('lsu_cmd_id', 'unsigned', 'VexiiRiscv', 'LsuCachelessPlugin_logic_bus_cmd_payload_id'),
    ('lsu_write', 'bool', 'VexiiRiscv', 'LsuCachelessPlugin_logic_bus_cmd_payload_write'),
    ('lsu_address', 'std::uint32_t', 'VexiiRiscv', 'LsuCachelessPlugin_logic_bus_cmd_payload_address'),
    ('lsu_rsp_valid', 'bool', 'VexiiRiscv', 'LsuCachelessPlugin_logic_bus_rsp_valid'),
    ('lsu_rsp_id', 'unsigned', 'VexiiRiscv', 'LsuCachelessPlugin_logic_bus_rsp_payload_id'),
    ('lsu_rsp_error', 'bool', 'VexiiRiscv', 'LsuCachelessPlugin_logic_bus_rsp_payload_error'),
    ('rx_commit', 'bool', 'KL_mbx_rx', 'commit_w'),
    ('rx_channel', 'unsigned', 'KL_mbx_rx', 'ch_r'),
    ('rx_hold', 'bool', 'KL_mbx_rx', 'hold_w'),
    ('evt_write', 'bool', 'KL_mbx_evt', 'wr_en_o'),
    ('evt_addr', 'unsigned', 'KL_mbx_evt', 'wr_addr_o'),
    ('evt_data', 'std::uint32_t', 'KL_mbx_evt', 'wr_data_o'),
)


def fetch_bus(spec: dict) -> tuple[list[tuple[str, str, str, str]], int]:
    """The observers of this build's fetch bus, and the words each fetch command carries.

    The cacheless CPU fetches one word a command, with ids in flight. The
    instruction cache (#665) refills one line a command, one refill at a
    time and without an id, so its ids read 0; its line is read off the
    netlist's refill address, never restated.
    """
    if not spec.get('fetch_l1_geometry'):
        return list(ACCESSORS), 1
    netlist = next(Path(s) for s in spec['sources'] if Path(s).name == spec['netlist'] + '.v')
    text = netlist.read_text()
    lines = re.findall(r"assign FetchL1Plugin_logic_bus_cmd_payload_address = "
                       r"\{\w+\[31 : (\d+)\],\d+'h0\};", text)
    if len(lines) != 1:
        raise RuntimeError('the fetch L1 refill address is not one line-aligned assignment')
    rows = [(name, ctype, module, var.replace('FetchCachelessPlugin', 'FetchL1Plugin'))
            for name, ctype, module, var in ACCESSORS if name not in ('fetch_cmd_id', 'fetch_rsp_id')]
    return lsu_bus(rows, text), (1 << int(lines[0])) // 4


def lsu_bus(rows: list[tuple[str, str, str, str]], netlist: str) -> list[tuple[str, str, str, str]]:
    """The observers of this build's load/store bus, from the netlist's own plugin.

    The split CPU's data cache (#665, milan_soc.CTRL_LSU_L1) replaces the
    cacheless LSU. Its uncached accesses, every mailbox access among them,
    travel LsuPlugin's IO bus one at a time and without an id, so its ids read
    0; cached accesses and refills never reach that bus and are not counted.
    """
    cacheless = 'LsuCachelessPlugin_logic_bus_cmd_valid' in netlist
    cached = 'LsuPlugin_logic_bus_cmd_valid' in netlist and 'LsuL1Plugin_' in netlist
    if cacheless == cached:
        raise RuntimeError('the netlist has neither or both of the cacheless LSU and the data cache')
    if cacheless:
        return rows
    return [(name, ctype, module, var.replace('LsuCachelessPlugin', 'LsuPlugin'))
            for name, ctype, module, var in rows if name not in ('lsu_cmd_id', 'lsu_rsp_id')]


#: Functions whose entry the testbench reports (ENTRY lines): a probe's entry:<symbol> start.
ENTRY_SYMBOLS = ('adp_mbx_set_enable', 'on_join_timer', 'on_pt_timer', 'on_la_timer', 'build_mrpdu')


def entry_symbols(variant: str) -> tuple[str, ...]:
    """The entries a build of that variant reports: ENTRY_SYMBOLS and the variant's own."""
    return ENTRY_SYMBOLS + VARIANT_ENTRIES.get(variant, ())
#: The saved-state store's step (nvm_store.c): a pass that enters it carries a step (THE STEP, ctrl_loop.h), and
#: the step's own CPU time is its modules' cycles in that pass, the store's and its flash port's.
STEP_SYMBOL = 'nvm_store_service'
STORE_MODULES = ('nvm_store', 'nvm_flash_litespi', 'nvm_klj2')
#: Functions whose every call the testbench reports as a SPAN line, from the commit of its entry to the commit of its
#: return address: the saved-state store's boot and its service step, THE RETRY's round (#665, round_grade.py), a pass's
#: first and last firmware poll and the polls' heavy items (poll_grade.py), and a pass's parts (poll_items.PART_SPANS).
SPAN_SYMBOLS = ('nvm_store_boot', 'nvm_store_service', ('ctrl_loop', 'round_of'), *poll_items.SPANS,
                *poll_items.PART_SPANS)
#: Functions whose every entry the testbench reports as a CALL line, global symbols or a (module, static function) pair:
#: the state port's owners as the boot walks apply and the write path latches, the flash port's calls, a round's
#: attempts and the notices it builds (#665), and the cuts of a pass into its parts (poll_items.PART_CALLS).
CALL_SYMBOLS = ('acmp_restore_binding', 'acmp_restore_rollback', 'aecp_value_restore', 'aecp_map_restore',
                'aecp_restore_settle', 'aecp_restore_defaults', 'acmp_binding_latch', 'aecp_value_latch',
                'nvm_crc32_update', ('acmp_nvm', 'latch'), ('aecp_nvm', 'latch'), ('nvm_flash_litespi', 'ls_read'),
                ('nvm_flash_litespi', 'ls_program'), ('nvm_flash_litespi', 'ls_erase'),
                ('nvm_flash_litespi', 'ls_busy'), 'aecp_command', ('aecp', 'finish'), *poll_items.PART_CALLS)


def traced(table: dict[str, int], elf: Path, names: tuple, modules: tuple[list[str], list]) -> list[tuple]:
    """Each traced function's (label, entry pc): a global by its symbol, a static function by the one
    function of that name the link map places in that module."""
    functions = json.loads((elf.parent / 'functions.json').read_text())
    labels, spans = modules
    found = []
    for name in names:
        if isinstance(name, str):
            found.append((name, table[name]))
            continue
        module, function = name
        hits = [addr for fname, addr, _size in functions if fname == function
                and any(a <= addr < e and labels[m] == module for a, e, m in spans)]
        if len(hits) != 1:
            raise RuntimeError(f'{module}:{function} is not one function of that module: {hits}')
        found.append((f'{module}:{function}', hits[0]))
    return found


def trace_lines(table: dict[str, int], elf: Path, modules: tuple[list[str], list]) -> list[str]:
    """The testbench's SPAN and CALL tables: each traced function's entry pc and label."""
    lines = []
    for kind, names in (('span', SPAN_SYMBOLS), ('call', CALL_SYMBOLS)):
        rows = traced(table, elf, names, modules)
        lines += [f'constexpr unsigned n_{kind}s = {len(rows)};',
                  f'inline constexpr std::uint32_t {kind}_pc[n_{kind}s] = {{'
                  + ', '.join(f'0x{pc:x}u' for _, pc in rows) + '};',
                  f'inline const char* const {kind}_name[n_{kind}s] = {{' + ', '.join(f'"{n}"' for n, _ in rows) + '};']
    return lines


def cpu_region(spec: dict, origin: int) -> list:
    """The SoC region at origin, exactly one."""
    rows = [r for r in spec['memory_regions'] if r[0] == origin]
    if len(rows) != 1:
        raise RuntimeError(f'no single CPU region at 0x{origin:08x}')
    return rows[0]


def config_header(build_dir: Path, spec: dict, table: dict[str, int],
                  paths: dict[str, tuple[str, str]], modules: tuple[list[str], list]) -> None:
    """Bind the testbench to this build: clocks, regions, the pass PC and the observers."""
    rom, sram, csr = (cpu_region(spec, o) for o in (0, 0x1000_0000, 0xf000_0000))
    addresses = spec['addresses']
    headers = sorted(h.name for h in (build_dir / 'native').glob('Vsim_*.h')
                     if not h.name.startswith(('Vsim__', 'Vsim_KL_mbx_pkg')))
    lines = ['#pragma once', '// Generated by build.py for one build; never edited or committed.',
             '#include <cstdint>', '#include "Vsim.h"', '#include "Vsim___024root.h"',
             *[f'#include "{h}"' for h in headers],
             f"constexpr std::uint64_t sys_hz = {spec['sys_hz']};",
             f"constexpr std::uint64_t cpu_hz = {spec['cpu_hz']};",
             f"constexpr unsigned n_if = {spec['interfaces']};",
             f"constexpr unsigned n_ch = {spec['channels']};",
             f'constexpr std::uint64_t sim_limit_ps = {SIM_LIMIT_S}ULL * 1000000000000ULL;']
    for name, base, size in (('rom', rom[0], rom[1]), ('sram', sram[0], sram[1]),
                             ('mbx', addresses['mailbox'], spec['window_bytes']),
                             ('flash', addresses['flash'], addresses['flash_size']), ('csr', csr[0], csr[1])):
        lines += [f'constexpr std::uint32_t {name}_base = 0x{base:x}u;',
                  f'constexpr std::uint32_t {name}_size = 0x{size:x}u;']
    entries = entry_symbols(spec.get('variant', 'none'))
    lines += [f'constexpr unsigned n_entries = {len(entries)};',
              'inline constexpr std::uint32_t entry_pc[n_entries] = {'
              + ', '.join(f'0x{table[name]:x}u' for name in entries) + '};',
              'inline const char* const entry_name[n_entries] = {'
              + ', '.join(f'"{name}"' for name in entries) + '};', *observers.owner_lines(entries, table, paths)]
    lines += trace_lines(table, Path(spec['elf']), modules)
    journal = json.loads((Path(spec['flash_map']) / 'flash_port.json').read_text())['journal']
    lines += [f"constexpr std::uint32_t journal_offset = 0x{journal['offset']:x}u;",
              f"constexpr std::uint32_t journal_size = 0x{journal['size']:x}u;"]
    lines += [f"constexpr std::uint32_t pass_pc = 0x{table['ctrl_loop_service']:x}u;",
              f"constexpr std::uint32_t step_pc = 0x{table[STEP_SYMBOL]:x}u;",
              f"constexpr unsigned filter_en_word = 0x{spec['filter_en'] // 4:x}u;",
              f"constexpr unsigned tmr_cmd_word = 0x{spec['tmr_cmd'] // 4:x}u;",
              f"constexpr unsigned evt_tail_word = 0x{spec['evt_tail'] // 4:x}u;",
              f"constexpr unsigned ev_words = {spec['ev_words']}u;",
              f"constexpr unsigned ev_tick_type = {spec['ev_tick']['type']}u;",
              f"constexpr unsigned ev_tick_count_lsb = {spec['ev_tick']['count_lsb']}u;",
              f"constexpr std::uint32_t ev_tick_count_mask = 0x{(1 << spec['ev_tick']['count_width']) - 1:x}u;",
              'constexpr unsigned tx_head_word(unsigned ch) {',
              f"    return (0x{spec['ch_base']:x}u + ch * 0x{spec['ch_stride']:x}u + 0x{spec['tx_head']:x}u) / 4u;",
              '}']
    lines += host_lines(spec, paths)
    rows, beats = fetch_bus(spec)
    lines.append(f'constexpr unsigned fetch_beats = {beats}u;')
    for name, ctype, module, var in rows:
        path, prefix = paths[module]
        mask = ' & 1u' if name.endswith('_id') else ''
        lines.append(f'inline {ctype} {name}(const Vsim& dut) {{ return {path}->{prefix}{var}{mask}; }}')
    path, prefix = paths['KL_mbx_rx']   # a held record's commit (#917): rel_w[c], a bit for each channel
    lines.append(f'inline unsigned rx_release(const Vsim& dut) {{ unsigned h = 0; for (unsigned c = 0; c < n_ch; ++c) '
                 f'h |= static_cast<unsigned>({path}->{prefix}rel_w[c] & 1u) << c; return h; }}')
    if beats > 1:
        lines += ['inline unsigned fetch_cmd_id(const Vsim&) { return 0u; }',
                  'inline unsigned fetch_rsp_id(const Vsim&) { return 0u; }']
    if not any(name == 'lsu_cmd_id' for name, *_ in rows):
        lines += ['inline unsigned lsu_cmd_id(const Vsim&) { return 0u; }',
                  'inline unsigned lsu_rsp_id(const Vsim&) { return 0u; }']
    lines.append('inline void set_gm(Vsim& dut, unsigned i, std::uint64_t id, unsigned domain) {')
    if spec['interfaces'] == 1:
        lines += ['    dut.mbx_gm_id = id;', '    dut.mbx_domain = domain;', '    (void)i;']
    else:
        lines += ['    dut.mbx_gm_id[2 * i] = static_cast<std::uint32_t>(id);',
                  '    dut.mbx_gm_id[2 * i + 1] = static_cast<std::uint32_t>(id >> 32);',
                  '    dut.mbx_domain = (dut.mbx_domain & ~(0xffu << (8 * i))) | ((domain & 0xffu) << (8 * i));']
    names, spans = modules
    lines += ['}', 'struct CodeSpan { std::uint32_t start, end; unsigned module; };',
              f'constexpr unsigned n_modules = {len(names)};',
              'inline const char* const module_name[n_modules] = {' + ', '.join(f'"{n}"' for n in names) + '};',
              'inline constexpr bool store_module[n_modules] = {'
              + ', '.join('true' if n in STORE_MODULES else 'false' for n in names) + '};',
              'inline constexpr CodeSpan code_spans[] = {',
              *[f'    {{0x{a:x}u, 0x{e:x}u, {m}u}},' for a, e, m in spans], '};']
    (build_dir / 'budget_config.hpp').write_text('\n'.join(lines) + '\n')


#: KL_mbx's host port as the testbench reads it (sim_main.cpp's host_ accessors): accessor, C++ type, the mbx pad
#: the harness's own hookup drives from it (split_soc.StimulusMailbox), and KL_mbx's own port.
HOST_PORT = (('host_req', 'bool', 'mbx_host_req', 'host_req_i'), ('host_we', 'bool', 'mbx_host_we', 'host_we_i'),
             ('host_addr', 'unsigned', 'mbx_host_addr', 'host_addr_i'),
             ('host_wdata', 'std::uint32_t', 'mbx_host_wdata', 'host_wdata_i'),
             ('host_ack', 'bool', 'mbx_host_ack', 'host_ack_o'))


def host_lines(spec: dict, paths: dict[str, tuple[str, str]]) -> list[str]:
    """The host port's accessors: the mbx pads under the harness's own hookup; KL_mbx's own ports, inside
    KL_chi_top, under the product's (chi_glue), which drives no host pad."""
    if spec['glue'] == 'discrete':
        return [f'inline {ctype} {name}(const Vsim& dut) {{ return dut.{pad}; }}' for name, ctype, pad, _ in HOST_PORT]
    path, prefix = paths['KL_mbx']
    return [f'inline {ctype} {name}(const Vsim& dut) {{ return {path}->{prefix}{port}; }}'
            for name, ctype, _, port in HOST_PORT]


#: The mailbox's modules, each of whose instances must connect every port it declares.
MAILBOX_MODULES = ('KL_mbx', 'KL_mbx_wb')


def mailbox_pins_missing(log: str, cwd: Path) -> list[str]:
    """Each mailbox port Verilator reports an instance leaves unconnected (PINMISSING, which
    -Wno-fatal lets pass), as module.port; the instance is the module named at the line it cites."""
    found = set()
    for path, line, pin in re.findall(r'PINMISSING: (\S+?):(\d+):\d+: \w+ has missing pin: \'(\w+)\'', log):
        words = (cwd / path).read_text().splitlines()[int(line) - 1].split()
        if words and words[0] in MAILBOX_MODULES:
            found.add(f'{words[0]}.{pin}')
    return sorted(found)


def observe_files(spec: dict) -> list[Path]:
    """The observers' Verilator configuration: observe.vlt, and under the product's glue observe_product.vlt,
    KL_mbx's host port inside KL_chi_top."""
    return [HERE / 'observe.vlt', *([HERE / 'observe_product.vlt'] if spec.get('glue') == 'product' else [])]


def verilate(build_dir: Path, spec: dict, table: dict[str, int], jobs: int) -> None:
    """Verilate the exported top, bind the observers, then compile the native model."""
    native = build_dir / 'native'
    flags = f'-O3 -std=c++17 -Wall -Wextra -I{ROOT}/tb/common -I{build_dir} -I{SIBLING}'
    argv = ['verilator', '--cc', '--exe', '-Wno-fatal', '-Werror-USERERROR',
            '-Wno-BLKANDNBLK', '-Wno-WIDTH', '-Wno-COMBDLY', '-Wno-CASEINCOMPLETE',
            '--top-module', 'sim', '--Mdir', str(native), '-O3',
            '--output-split', '5000', '--output-split-cfuncs', '500', '-CFLAGS', flags,
            *['-I' + str(i) for i in spec['includes']], *[str(v) for v in observe_files(spec)],
            *spec['sources'], str(HERE / 'sim_main.cpp')]
    run(argv, build_dir / 'verilate.log', cwd=build_dir / 'gateware')
    missing = mailbox_pins_missing((build_dir / 'verilate.log').read_text(), build_dir / 'gateware')
    if missing:
        raise RuntimeError(f'the mailbox instances leave ports unconnected (verilate.log, PINMISSING): {missing}')
    observed = {**observers.OBSERVED, **(observers.PRODUCT_OBSERVED if spec['glue'] == 'product' else {})}
    config_header(build_dir, spec, table, observers.member_paths(native, observed),
                  code_modules(Path(spec['elf']).with_name('ctrl_app.map')))
    # OPT_FAST: Verilator's rule for sim_main.cpp puts OPT_FAST (default -Os) after -CFLAGS, so without it the
    # testbench compiles for size; -O3 as the model (2.5-5 % less CPU on the 8x8/1if fixture, the same output).
    run(['make', f'-j{jobs}', '-C', str(native), '-f', 'Vsim.mk', 'Vsim', 'OPT_FAST=-O3'], build_dir / 'make.log')


#: The source trees the image is compiled from (ctrl_srp_image.py: the control firmware and
#: its fixture, the saved-state store, the RV32 toolchain pin, the mailbox contract, the TSN
#: stack's cores and lwSRP), bound to a build by one digest of every file in them.
FIRMWARE_TREES = ('sw/firmware/ctrl', 'sw/firmware/ctrl_nvm', 'sw/firmware/gtest', 'sw/mailbox',
                  'third_party/tsn-c-stack', 'third_party/lwSRP', 'sw/litex/ctrl_memory.py')


def tree_digest(roots: list[Path]) -> str:
    """One sha256 over every file under the roots: each path (relative to the checkout) and its bytes."""
    h = hashlib.sha256()
    for root in roots:
        files = [root] if root.is_file() else sorted(
            q for q in root.rglob('*') if q.is_file() and '.git' not in q.parts and '__pycache__' not in q.parts)
        for q in files:
            name = q.relative_to(ROOT) if q.is_relative_to(ROOT) else q
            h.update(str(name).encode() + b'\0' + hashlib.sha256(q.read_bytes()).digest())
    return h.hexdigest()


def input_key(path: Path, build_dir: Path) -> str:
    """An input's key: checkout:<path>, build:<path> or external:<absolute path>."""
    path = path.resolve()
    if path.is_relative_to(build_dir):
        return f'build:{path.relative_to(build_dir)}'
    if path.is_relative_to(ROOT):
        return f'checkout:{path.relative_to(ROOT)}'
    return f'external:{path}'


def resolve(key: str, build_dir: Path) -> Path:
    """The file an input key names; a key in no known namespace is refused, never skipped."""
    space, _, name = key.partition(':')
    if space == 'build':
        return build_dir / name
    if space == 'checkout':
        return ROOT / name
    if space == 'external' and Path(name).is_absolute():
        return Path(name)
    raise RuntimeError(f'reused build is stale: input key {key!r} does not resolve')


def digest(paths: list[Path], build_dir: Path) -> dict[str, str]:
    """The sha256 of every input, by its key (input_key)."""
    return {input_key(path, build_dir): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}


#: The flash port's map under the build's map directory: the two headers the image's port is
#: compiled against and the map the test SoC placed its devices from.
FLASH_MAP_FILES = ('generated/csr.h', 'generated/mem.h', 'flash_port.json')


def run_inputs(build_dir: Path, spec: dict) -> list[Path]:
    """Every file the native model is built from or reads when it runs."""
    gateware = build_dir / 'gateware'
    return [Path(spec['elf']), *([Path(spec['flash_image'])] if spec.get('flash_image') else []),
            *[Path(spec['flash_map']) / name for name in FLASH_MAP_FILES],
            *sorted((build_dir / 'runtime').glob('*.a')), *sorted(gateware.glob('*.init')),
            build_dir / 'budget_config.hpp', HERE / 'sim_main.cpp', *observe_files(spec), SIBLING / 'flash.hpp',
            *[Path(s) for s in spec['sources']]]


@dataclasses.dataclass(frozen=True)
class Core:
    """The CPU a build runs on and where its code executes from.

    cpu_regions: the generator's region set (split_soc.build); fetch_l1: its
    instruction cache (split_soc.fetch_l1_geometry); xip: the labelled
    hybrid-XIP arm, the code past the reset entry in the flash window;
    cpu_cd: the CPU's clock domain, None for the split placement's own
    (split_soc.build; clock_line names it, and cpu_clock_refusals refuses any
    other); glue: the mailbox's hookup (split_soc.GLUES), the harness's own
    or the product's window glue (chi_glue), whose image addresses the
    mailbox where the product's window puts it.
    """
    cpu_regions: str = 'cover'
    fetch_l1: str = 'split'
    xip: bool = False
    cpu_cd: str | None = None
    glue: str = 'discrete'


#: The split CPU's clock domain, restated here on purpose (#665, owner decision 2026-10-30; milan_soc.CTRL_CPU_CD): the
#: SoC's sys clock, the bus clock. A build whose CPU runs in any other domain, the Milan clock among them, or records
#: none (a build made before the CPU moved), is refused, whether it is built or reused.
SPLIT_CPU_CD = 'sys'


class ClockRefusal(RuntimeError):
    """A build whose CPU is not the split placement's on the bus clock (cpu_clock_refusals)."""


def cpu_clock_refusals(spec: dict) -> list[str]:
    """Why a build's CPU is not the split CPU on the bus clock: its domain is not SPLIT_CPU_CD, or
    its clock is not the bus clock. Empty when it is."""
    out = []
    if spec.get('cpu_cd') != SPLIT_CPU_CD:
        out.append(f"the CPU runs in the {spec.get('cpu_cd') or 'unrecorded'} clock domain, not {SPLIT_CPU_CD}")
    if spec.get('cpu_hz') != spec.get('sys_hz'):
        out.append(f"the CPU's clock, {spec.get('cpu_hz')} Hz, is not the bus clock, {spec.get('sys_hz')} Hz")
    return out


def flash_window_refusals(spec: dict) -> list[str]:
    """Why a build's flash window is not the one its arm needs: uncached and not executable, as the product's split
    CPU has it (milan_soc.ctrl_uncached_flash), but in the hybrid-XIP arm, which runs from it. A cached window reads
    the saved state through the data cache, which the product never does (#665). Empty when it is."""
    flash = spec['addresses']['flash']
    modes = [r[2] for r in spec['memory_regions'] if r[0] == flash]
    want = 'rxc' if spec.get('xip') else 'r'
    return [] if modes == [want] else [f"its flash window's regions are {modes}, not ['{want}']"]


def clock_line(spec: dict) -> str:
    """A build's CPU clock as every table and run line names it (#665): the split CPU on the bus clock."""
    mhz = lambda hz: f'{hz / 1e6:g} MHz'
    domain = spec.get('cpu_cd', 'an unrecorded domain')
    return f"CPU {mhz(spec['cpu_hz'])} on {domain}, the product's split CPU clock, bus {mhz(spec['sys_hz'])}"


def build(build_dir: Path, shape: str, n_if: int, mutation: str = 'none', variant: str = 'none',
          core: Core = Core()) -> dict:
    """The whole build at one point; returns build.json's contents."""
    import split_soc
    build_dir.mkdir(parents=True, exist_ok=True)
    flash = flash_map(build_dir / split_soc.FLASH_MAP, shape)
    mailbox = split_soc.milan_soc.CTRL_MBX_BASE if core.glue == 'product' else None
    elf = firmware(build_dir, shape, n_if, mutation, variant, flash, mailbox)
    rom_elf, flash_image = elf, None
    if core.xip:
        elf, rom_elf, flash_image = xip_image(build_dir, elf, split_soc.fixture_addresses(flash)['flash'])
    table = symbols(elf)
    with split_soc.ledgered_plan(ledgered_point(shape, n_if)):
        spec = split_soc.build(build_dir, shape, rom_elf, n_if, core)
    refused = cpu_clock_refusals(spec)
    if refused:
        raise ClockRefusal(f"the split CPU is not on the bus clock: {'; '.join(refused)}")
    spec['elf'] = str(elf)
    spec['flash_map'] = str(flash)
    spec['xip'] = core.xip
    refused = flash_window_refusals(spec)
    if refused:
        raise RuntimeError(f"the test SoC is not the split placement's: {'; '.join(refused)}")
    spec['flash_image'] = str(flash_image) if flash_image else None
    sys.path.insert(0, str(ROOT / 'sw/mailbox'))
    from mailbox_model import load
    contract = load()
    regs = {r.name: r.offset for r in contract.registers}
    tick = next(e for e in contract.event_types if e.name == 'TICK')
    count = next(f for w in tick.words if w.index == 1 for f in w.fields if f.name == 'COUNT')
    spec.update(channels=len(contract.channels), filter_en=regs['FILTER_EN'], tmr_cmd=regs['TMR_CMD'],
                evt_tail=regs['EVT_TAIL'], ev_words=contract.ev_words,
                ev_tick=dict(type=tick.value, count_lsb=count.lsb, count_width=count.width),
                ch_base=contract.ch_base, ch_stride=contract.ch_stride,
                tx_head={r.name: r.offset for r in contract.ch_registers}['TX_HEAD'])
    spec['variant'] = label(variant)
    verilate(build_dir, spec, table, JOBS)
    spec['inputs'] = digest(run_inputs(build_dir, spec), build_dir)
    spec['inputs']['tree:firmware'] = tree_digest([ROOT / t for t in FIRMWARE_TREES])
    spec['inputs']['tree:config'] = tree_digest([ROOT / 'configs' / (shape + '.yaml')])
    spec['symbols'] = {name: table[name] for name in ('ctrl_loop_service', 'main', STEP_SYMBOL,
                                                      *entry_symbols(label(variant)))}
    spec['mutation'] = label(mutation)
    spec['variant'] = label(variant)
    spec['executable_sha256'] = hashlib.sha256((build_dir / 'native/Vsim').read_bytes()).hexdigest()
    (build_dir / 'build.json').write_text(json.dumps(spec, indent=2) + '\n')
    return spec


def reused(build_dir: Path) -> dict:
    """A previous build, refused unless every recorded input still exists with its digest.

    Every key must resolve: the checkout's files, the build directory's (the
    image, its runtime, the ROM files, the generated SoC and mailbox Verilog),
    the external CPU netlist and RAM models, and the firmware source trees.
    The ROM .init files and the runtime archives found now must be exactly
    those recorded, and the native model must be the one built. Its CPU must
    be the split CPU on the bus clock (cpu_clock_refusals), checked first.
    """
    spec = json.loads((build_dir / 'build.json').read_text())
    refused = cpu_clock_refusals(spec)
    if refused:
        raise ClockRefusal(f"reused build's split CPU is not on the bus clock: {'; '.join(refused)}")
    inputs = spec.get('inputs') or {}
    for key, want in inputs.items():
        if key == 'tree:firmware':
            got = tree_digest([ROOT / t for t in FIRMWARE_TREES])
        elif key == 'tree:config':
            got = tree_digest([ROOT / 'configs' / (spec['shape'] + '.yaml')])
        else:
            path = resolve(key, build_dir)
            if not path.is_file():
                raise RuntimeError(f'reused build is stale: {key} is missing')
            got = hashlib.sha256(path.read_bytes()).hexdigest()
        if got != want:
            raise RuntimeError(f'reused build is stale: {key} changed')
    present = {input_key(p, build_dir) for p in run_inputs(build_dir, spec)}
    if present - set(inputs) or not {'tree:firmware', 'tree:config'} <= set(inputs):
        raise RuntimeError(f'reused build is stale: inputs never recorded: {sorted(present - set(inputs))}')
    executable = build_dir / 'native/Vsim'
    if not executable.is_file() or hashlib.sha256(executable.read_bytes()).hexdigest() != spec['executable_sha256']:
        raise RuntimeError('reused build is stale: the native model changed')
    return spec


if __name__ == '__main__':
    sys.path.insert(0, str(HERE))
    os.environ.setdefault('PYTHONHASHSEED', '0')
    print(json.dumps(build(Path(sys.argv[1]).resolve(), sys.argv[2], int(sys.argv[3]),
                           core=Core(cpu_regions=sys.argv[4] if len(sys.argv) > 4 else 'cover')), indent=2)[:2000])
