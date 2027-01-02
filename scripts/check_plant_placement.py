#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Every planted defect of the campaigns that people start by hand still finds its text (#1202).

A campaign proves a bench: it replaces a text of a source with a defect, and a named check must fail.
Most suites run theirs by default. The long ones are explicit targets, listed in docs/testing/TESTING.md,
so nobody sees it when a source moves and a plant no longer finds its text.

This gate places every plant of those campaigns in memory, as the campaign does: each text must stand in its
source exactly once, after the edits before it. Where the campaign's own function plants, it must change the
source. The gate builds nothing and runs in a few seconds. A plant that is placed can still escape its check:
only the campaign itself shows that.

The gate looks for the scripts itself, by their words: see plants_text for what it matches and what it misses.
Each one it finds stands in one of three tables. CAMPAIGNS are read here, RUN_BY_SUITE are started by their
suite or a CI job, and UNREAD says why the gate cannot read the rest. A script in no table is a finding.

Usage: check_plant_placement.py [--list | --selftest]
Exit 0 when every plant is placed, 1 on a finding.
"""
from __future__ import annotations

import argparse
import importlib.util
import re
import sys
import tempfile
from collections.abc import Callable, Iterable, Iterator
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
BENCHES = ROOT / "tb/verilator"
PAGE = ROOT / "docs/testing/TESTING.md"

#: (source, the text a plant replaces, the planted text)
Edit = tuple[Path, str, str]


class Plant(NamedTuple):
    """One planted defect: its edits, or what the campaign's own function said when it made them."""

    name: str
    edits: tuple[Edit, ...] = ()
    said: str | None = None         #: "" when it made them, else its reason


Plants = Callable[[ModuleType], Iterable[Plant]]


class Campaign(NamedTuple):
    """One script, the command TESTING.md lists, and its plants; None when it edits no source text."""

    script: str
    command: str
    plants: Plants | None


def in_one(source: Path, edits: Iterable[tuple[str, str]]) -> tuple[Edit, ...]:
    """The (text, planted text) pairs of one source as edits."""
    return tuple((source, old, new) for old, new in edits)


def made(name: str, unplanted: object, make: Callable[[], object]) -> Plant:
    """A plant that the campaign's own function makes: it raises when it cannot, and what it returns must differ
    from the unplanted source."""
    try:
        planted = make()
    except (AssertionError, ValueError) as reason:
        return Plant(name, said=str(reason) or type(reason).__name__)
    return Plant(name, said="" if planted != unplanted else "the campaign's function changes nothing")


def rows(table: str, source: str | int, old: int) -> Plants:
    """Plants of a table whose row holds the name first and one edit from column `old` on.

    `source` is the module's name of the source, or the column that holds it."""
    def read(module: ModuleType) -> Iterator[Plant]:
        """The table's rows of one loaded campaign."""
        for row in getattr(module, table):
            path = getattr(module, source) if isinstance(source, str) else row[source]
            yield Plant(row[0], ((path, row[old], row[old + 1]),))
    return read


def follow_ring(module: ModuleType) -> Iterator[Plant]:
    """Edits of the datapath and the capture crossbar, or a define that the wrapper tests."""
    for name, define, datapath, capture, *_ in module.MUTANTS:
        edits = in_one(module.DATAPATH, datapath) + in_one(module.CAPTURE, capture)
        if define:
            edits += ((module.HERE / "follow_ring_wrap.sv", f"`ifdef {define}\n", "`ifndef never\n"),)
        yield Plant(name, edits)


def input_loopback_dp(module: ModuleType) -> Iterator[Plant]:
    """The planted rows of a table that also holds its two controls."""
    for name, _shape, kind, edits, _required in module.plant_rows():
        if kind:
            yield Plant(name, in_one(module.SOURCES[kind], edits))


def render_csr(module: ModuleType) -> Iterator[Plant]:
    """Two edits of a source each, and the removed presentation stage."""
    yield Plant("wrong_lead", ((module.DP_RTL, *module.WRONG_LEAD),))
    yield Plant("bit9_window_selection", ((module.CSR_RTL, *module.BIT9_SELECTION),))
    source = read_source(module.DP_RTL)
    yield made("absent_stage", source, partial(module.without_stage, source))


def bootsa(module: ModuleType) -> Iterator[Plant]:
    """Edits by the recipe variable of their source."""
    for name, by_source, _breaks in module.MUTATIONS:
        yield Plant(name, tuple(edit for key, edits in by_source.items() for edit in in_one(module.RTL[key], edits)))


def crflic(module: ModuleType) -> Iterator[Plant]:
    """Two tables of datapath edits and one of edits in the processor."""
    for table in ("MUTATIONS", "TSPEC_MUTATIONS"):
        yield from rows(table, "DP_RTL", 1)(module)
    for name, edits, _breaks in module.PP_MUTATIONS:
        yield Plant(name, tuple((module.PP_HDL / leaf, old, new) for leaf, old, new in edits))


def dynmap(module: ModuleType) -> Iterator[Plant]:
    """Edits of the datapath, of a file of PLANT_SITES or, as "pp:<file>", of the processor."""
    for _leg, name, edits, _breaks, *site in module.MUTATIONS:
        where = site[0] if site else ""
        source = module.PP_HDL / where[3:] if where.startswith("pp:") else \
            module.PLANT_SITES.get(where, ("", module.DP_RTL))[1]
        yield Plant(name, in_one(source, edits))


def by_key(sources: dict[str, Path], edits: Iterable[tuple[str, str, str]]) -> tuple[Edit, ...]:
    """Edits that name their source by a key."""
    return tuple((sources[key], old, new) for key, old, new in edits)


def gsi(module: ModuleType) -> Iterator[Plant]:
    """Edits of the datapath, the stream query and the processor's files."""
    sources = {"dp": module.DP_RTL, "stq": module.STQ_RTL}
    sources.update({key: module.PP_HDL / leaf for key, leaf in module.PP_FILES.items()})
    for name, edits, _breaks in module.MUTATIONS:
        yield Plant(name, by_key(sources, edits))


def unb(module: ModuleType) -> Iterator[Plant]:
    """Edits of the CRF receiver and the processor's top."""
    sources = {"crf": module.CRF_RTL, "pp": module.PP_HDL / module.PP_TOP}
    for mutation in module.MUTATIONS:
        yield Plant(mutation.name, by_key(sources, mutation.edits))


def split(module: ModuleType) -> Iterator[Plant]:
    """One edit, or a tuple of texts with a tuple of planted texts."""
    for name, source, old, new, _label in module.ARMS:
        pairs = zip(old, new, strict=True) if isinstance(old, tuple) else ((old, new),)
        yield Plant(name, in_one(source, pairs))


def trunk_rank(module: ModuleType) -> Iterator[Plant]:
    """The rank or the swapped bundles of one arbiter instance, by the campaign's own function."""
    source = read_source(module.SRC)
    for name, mux, kind, _expected in module.ROWS:
        yield made(name, source, partial(module.mutate, source, mux, kind))


def stream_counters(module: ModuleType) -> Iterator[Plant]:
    """The variants of `make counters-mutants` in the RTL and in the fixture's grader, by the campaign's functions."""
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)

        def staged(variant: str, condition: str) -> list[str]:
            """The RTL that the campaign builds for one variant."""
            return [read_source(Path(path)) for path in module.plant(variant, work, condition).values()]

        def grader() -> str:
            """The fixture's grader with the superseded grid."""
            module.fixture_source("fixed-grid", work)
            return read_source(work / "stream_counters.hpp")

        for variant in sorted(set(module.GROUPS) - {"fixed-grid"}):
            condition = "frames-only" if variant == "tx-nodirty" else "uncertain"
            yield made(variant, staged("clean", condition), partial(staged, variant, condition))
        yield made("fixed-grid", read_source(module.HERE / "stream_counters.hpp"), grader)


def parser_line(module: ModuleType) -> Iterator[Plant]:
    """The one line of the stream parser."""
    yield Plant("one-entry", ((ROOT / "hdl/ieee1722/avtp/avtp_stream_parser.sv", module.LINE, module.PLANT),))


def stop_gate(module: ModuleType) -> Iterator[Plant]:
    """The datapath's stop gate, replaced in two ways."""
    for name, new in module.PLANTS.items():
        yield Plant(name, ((ROOT / "hdl/milan/milan_datapath.sv", module.LINE, new),))


def firmware(plants: Iterable[tuple[str, Iterable[tuple[str, str, str]]]]) -> Iterator[Plant]:
    """Edits of the control firmware, or of the store's tree when the path starts with ctrl_nvm/."""
    for name, edits in plants:
        yield Plant(name, tuple((ROOT / "sw/firmware" / (path if path.startswith("ctrl_nvm/") else f"ctrl/{path}"),
                                 old, new) for path, old, new in edits))


def bench(name: str) -> str:
    """The make command of one bench, up to its target."""
    return f"make -C tb/verilator/{name} "


CAMPAIGNS = (
    Campaign("clock_hold/mutants.py", bench("clock_hold") + "mutants",
             lambda module: (Plant(row.name, ((module.SOURCES[row.source], row.old, row.new),))
                             for row in module.PLANTS)),
    Campaign("ctrl_reboot/run.py", "tb/verilator/ctrl_reboot/run.py",
             lambda module: firmware((name, [(row.path, row.old, row.new)]) for name, row in module.PLANTS.items())),
    Campaign("ctrl_service_budget/build.py", "tb/verilator/ctrl_service_budget/run.py",
             lambda module: firmware((name, [row[:3]]) for name, row in module.MUTATIONS.items())),
    Campaign("ctrl_service_budget/link_layouts.py", "tb/verilator/ctrl_service_budget/link_layouts.py",
             lambda module: firmware((name, [(module.SOURCE.removeprefix("ctrl/"), module.BEFORE,
                                              module.SPACE.format(module.LINE) + module.BEFORE), *edits])
                                     for name, (_lines, edits) in module.PLANTS.items())),
    Campaign("ctrl_service_budget/shared_steps_test.py", "tb/verilator/ctrl_service_budget/shared_steps_test.py",
             lambda module: (Plant(name, ((module.HERE / "shared_steps.hpp", *edit),))
                             for name, edit in module.PLANTS.items())),
    Campaign("ctrl_service_hooks/hooks.py", "tb/verilator/ctrl_service_hooks/run.py",
             lambda module: firmware((name, row.edits) for name, (_hook, row) in module.plants().items())),
    Campaign("ctrl_split_boot/run.py", "tb/verilator/ctrl_split_boot/run.py",
             lambda module: firmware((name, [row[:3]]) for name, row in module.PLANTS.items())),
    Campaign("follow_ring/mutants.py", bench("follow_ring") + "mutants", follow_ring),
    Campaign("gptp_ab/mutants.py", bench("gptp_ab") + "mutants",
             lambda module: (Plant(row.name, tuple((ROOT / file, old, new) for file, old, new in row.edits))
                             for row in module.PLANTS)),
    Campaign("input_loopback/mutants.py", "tb/verilator/input_loopback/mutants.py", rows("PLANTS", "QUEUE", 1)),
    Campaign("input_loopback_dp/mutants.py", "tb/verilator/input_loopback_dp/mutants.py", input_loopback_dp),
    Campaign("mbx/mutants.py", bench("mbx") + "mutants",
             lambda module: (Plant(arm.name, ((arm.source, arm.old, arm.new),)) for arm in module.ARMS)),
    Campaign("media_phase/phase_mutants.py", bench("media_phase") + "mutants",
             lambda module: (Plant(row[0], in_one(module.SOURCES[row[1]], row[2])) for row in module.MUTANTS)),
    Campaign("milan_dp/bootsa_mutants.py", bench("milan_dp") + "bootsa-mutants", bootsa),
    Campaign("milan_dp/crflic_mutants.py", bench("milan_dp") + "crflic-mutants", crflic),
    Campaign("milan_dp/dynmap_mutants.py", bench("milan_dp") + "dynmap-mutants", dynmap),
    Campaign("milan_dp/fan_stop_plant.py", bench("milan_dp") + "fan-stop-plants", stop_gate),
    Campaign("milan_dp/gatereinit_plants.py", bench("milan_dp") + "gatereinit-plants", rows("CONTROLS", 1, 2)),
    Campaign("milan_dp/gsi_mutants.py", bench("milan_dp") + "gsi-mutants", gsi),
    Campaign("milan_dp/linkreset_plants.py", bench("milan_dp") + "linkreset-plants",
             lambda module: (Plant("premature-qualification", ((module.HELPER, module.ANCHOR, module.PLANTED),)),)),
    Campaign("milan_dp/query_seam_plants.py", bench("milan_dp") + "qseam-plants",
             lambda module: (Plant(arm.name, ((module.SOURCES[arm.source][0], arm.anchor, arm.plant),))
                             for arm in module.ARMS)),
    Campaign("milan_dp/render_csr_controls.py", bench("milan_dp") + "render-csr-controls", render_csr),
    Campaign("milan_dp/speedswitch_plants.py", bench("milan_dp") + "speedswitch-plants", rows("CONTROLS", 1, 2)),
    Campaign("milan_dp/split_mutants.py", bench("milan_dp") + "split-mutants", split),
    Campaign("milan_dp/srptx_mutants.py", bench("milan_dp") + "srptx-mutants", rows("ARMS", 1, 2)),
    Campaign("milan_dp/srptx_plants.py", bench("milan_dp") + "srptx-plants", None),
    Campaign("milan_dp/stream_counters.py", bench("milan_dp") + "counters-mutants", stream_counters),
    Campaign("milan_dp/trunk_rank_mutants.py", "tb/verilator/milan_dp/trunk_rank_mutants.py", trunk_rank),
    Campaign("milan_dp/twin_fanout_plant.py", bench("milan_dp") + "twin-fanout-plants", parser_line),
    Campaign("milan_dp/twin_plants.py", bench("milan_dp") + "twin-plants", None),
    Campaign("milan_dp/unb_mutants.py", bench("milan_dp") + "unb-mutants", unb),
    Campaign("milan_dp_gm_steps/gmstep_mutants.py", bench("milan_dp_gm_steps") + "gmstep-mutants",
             lambda module: (Plant(row.name, ((module.SOURCES[row.source], row.anchor, row.replacement),))
                             for row in module.CONTROLS)),
    Campaign("milan_dp_render/ship8_mutants.py", bench("milan_dp_render") + "ship8-mutants",
             lambda module: (Plant(row[0], in_one(module.SOURCES[row[1]][0], row[2]))
                             for row in (*module.PLANTS, *module.REFUSALS))),
    Campaign("milan_dp_render/tdm8_render_mutants.py", bench("milan_dp_render") + "tdm8render-mutants",
             lambda module: (Plant(row[0], in_one(module.SOURCES[row[1]][0], row[2]))
                             for row in (*module.MUTATIONS, *module.CLEAN_CONTROLS))),
    Campaign("mmcm_servo/ps_seam_plants.py", bench("mmcm_servo") + "ps-seam-plants",
             lambda module: (Plant(row[0], in_one(module.RTL, row[1])) for row in module.PLANTS)),
    Campaign("mmcm_servo/slew_mutants.py", bench("mmcm_servo") + "slew-mutants",
             lambda module: (*rows("MUTANTS", "RTL", 1)(module), *rows("STREAK_MUTANTS", "RTL", 1)(module))),
    Campaign("nvm_split_target/target_cases.py", "tb/verilator/nvm_split_target/run.py",
             lambda module: (Plant(plant.name, ((ROOT / "sw/firmware" / plant.path, plant.anchor, plant.replacement),))
                             for plant in module.PLANTS.values())),
    Campaign("pp_shadow/drops_mutant.py", bench("pp_shadow") + "drops-mutant", rows("ARMS", 1, 2)),
    Campaign("pp_shadow/pending_mutant.py", bench("pp_shadow") + "pending-mutant",
             lambda module: (Plant("late-mark", ((module.SHADOW, module.LIVE, module.LATE),)),)),
    Campaign("pp_shadow/reboot_mutant.py", bench("pp_shadow") + "reboot-mutant", rows("ARMS", 1, 2)),
    Campaign("tdm_render/master_mutants.py", bench("tdm_render") + "master-mutants", rows("MUTANTS", "RTL", 2)),
)

#: scripts that the default target of their suite or a CI job starts, so a plant without its text fails there on
#: the change that moved it
RUN_BY_SUITE = frozenset((
    "aaf/start_mutants.py", "aaf_clock_meter/mutants.py", "adp_tx/mutants.py", "avtp_rxmon/ctxfmt_mutants.py",
    "avtp_rxmon/depkt_mutants.py", "avtp_rxmon/fanout_mutants.py", "avtp_rxmon/format_mutants.py",
    "avtp_rxmon/lockstep_mutants.py", "capture_coherence/mutants.py", "chi/mutants.py",
    "chmap_capture/lockstep_mutants.py", "counter_query/mutants.py", "crf_rx/mutants.py", "csr/lock_mutants.py",
    "csr_page/plants.py", "ctr_change_arb/mutants.py", "fw_service_budget/build.py", "fw_service_budget/run.py",
    "gptp_plane/link_delay.py", "gptp_plane/phc_step.py", "gptp_shadow/mutants.py",
    "gptp_shadow/test_mutant_lifecycle.py", "gptp_tables/mutants.py", "gptp_tsu/mutants.py", "gptp_txts/mutants.py",
    "i2spb/mutants.py", "maap/mutants.py", "map_query/mutants.py", "map_records/mutants.py", "mbx/ci_ownership.py",
    "mbx/decode_check.py", "mbx/dma_mutants.py", "milan_dp/render_mutants.py",
    "milan_dp/split_cdc_check.py", "milan_dp_mclk/mclk_mutants.py", "mmcm_servo_autorepair/division_plants.py",
    "nvm_backend/mutate.py", "nvm_cosim/mutate.py", "nvm_cosim/run_cases.py", "ptp_ts/sva_campaign.py",
    "reboot_ctrl/mutants.py", "render_queue/mutants.py", "rx_filter/binding_mutant.py", "stream_query/mutants.py",
    "tcam/mutants.py", "tkdiag/mcr_mutants.py", "tsn_fuzz/test_grade_tx.py", "zynq_image_rx/run.py",
))

#: scripts this gate does not read themselves, by the reason
UNREAD = {
    "a part of a CPU harness, whose plants stand in no table of texts": (
        "ctrl_region_decode/run.py", "ctrl_service_budget/egress_ledger.py", "ctrl_service_budget/flip_grade.py",
        "ctrl_service_budget/load_grade.py", "ctrl_service_budget/paced_rows.py",
        "ctrl_service_budget/rows_tiers.py", "ctrl_service_budget/selftest_catches.py",
        "ctrl_service_budget/selftest_held.py",
        "ctrl_service_budget/selftest_mutants.py", "ctrl_service_budget/selftest_mutants_bind.py",
        "ctrl_service_budget/selftest_mutants_burst.py", "ctrl_service_budget/selftest_mutants_catch.py",
        "ctrl_service_budget/selftest_mutants_expiry.py", "ctrl_service_budget/selftest_mutants_load.py",
        "ctrl_service_budget/selftest_mutants_mrp.py",
        "ctrl_service_budget/shape_costs.py", "ctrl_service_budget/wire_rows.py",
        "ctrl_service_hooks/coverage_selftest.py", "ctrl_service_hooks/groups_selftest.py",
        "ctrl_service_hooks/hooks_build.py", "ctrl_service_hooks/hooks_selftest.py",
        "ctrl_service_hooks/service_selftest.py", "ctrl_split_boot/plat_ledger.py",
        "ctrl_wire_timing/wire_selftest.py",
        "nvm_capture_cpu/firmware.py", "nvm_capture_cpu/soc.py", "nvm_split_target/target_selftest.py",
    ),
    "its texts are of the Verilog that it generates, and a text that is not there ends the run": (
        "ctrl_fetch_port/run.py",),
    "its texts stand inside main, beside the firmware build": ("milan_dp/stream_counter_f5.py",),
    "it plants an object of the SoC generator, not a text": (
        "ctrl_arm_window/arm_soc.py", "ctrl_chi_window/chi_soc.py", "ctrl_region_decode/region_soc.py"),
    "its plants are read through ctrl_service_budget/build.py": (
        "ctrl_service_budget/declaring_outputs.py", "ctrl_service_budget/poll_items.py",
        "ctrl_service_budget/save_window.py", "ctrl_service_budget/talker_notice.py"),
    "its rows are read through dynmap_mutants.py": ("milan_dp/dynmap_seam_rows.py",),
    "its rows are read through mbx/mutants.py": ("mbx/entry_defects.py",),
    "it holds the words that twin_plants.py's plants must be refused by": ("milan_dp/twin_compare.py",),
    "it plants a rule in the Makefile of a clean tree": ("milan_dp/split_parallel.py",),
    "a test of a driver, which edits no source of a bench": (
        "milan_dp/test_render_phase_observation.py", "milan_dp/test_sim_pool.py",
        "milan_dp/test_sim_pool_backpressure.py"),
}


def load(script: Path) -> ModuleType:
    """One campaign script as a module; what it imports from its bench is dropped again, since benches share names."""
    name = "campaign_" + re.sub(r"\W", "_", str(script.relative_to(BENCHES)))
    spec = importlib.util.spec_from_file_location(name, script)
    module = importlib.util.module_from_spec(spec)
    path, modules = sys.path[:], set(sys.modules)
    sys.modules[name] = module      # a dataclass or a NamedTuple looks its module up while it is made
    sys.path.insert(0, str(script.parent))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = path
        for added in set(sys.modules) - modules:
            if str(BENCHES) in str(getattr(sys.modules[added], "__file__", "")):
                del sys.modules[added]
    return module


def misplaced(plant: Plant, read: Callable[[Path], str]) -> str:
    """Why the plant cannot be placed as written; empty when it can."""
    if plant.said is not None:
        return plant.said
    if not plant.edits:
        return "it edits nothing"
    texts: dict[Path, str] = {}
    for source, old, new in plant.edits:
        try:
            text = texts[source] if source in texts else read(source)
        except FileNotFoundError:
            return f"its source {source.name} is not in the tree; is its submodule fetched?"
        if text.count(old) != 1:
            return f"its text stands {text.count(old)} times in {source.name}: {old.strip().splitlines()[0]!r}"
        if old == new:
            return f"its edit of {source.name} changes nothing"
        texts[source] = text.replace(old, new)
    return ""


def read_source(source: Path) -> str:
    """A source as it stands in the tree."""
    return source.read_text(encoding="utf-8")


def plants_text(script: Path) -> bool:
    """Whether a script is named after its plants, has a module-level name with PLANT or MUTA in it, or replaces
    text and speaks of a plant or a mutant.

    It misses a script that plants without any of these words, one that speaks of a plant and makes it by
    `re.sub` or a patched function alone, and `sed` in a Makefile or a shell script."""
    if re.search("mutant|plant", script.name):
        return True
    text = read_source(script)
    return (re.search(r"^\w*(PLANT|MUTA)\w*\s*[:=]", text, re.MULTILINE) is not None
            or ".replace(" in text and re.search("plant|mutant|mutat", text, re.IGNORECASE) is not None)


def planting_scripts(benches: Path) -> set[str]:
    """The Python files under the benches, at any depth, that plant."""
    return {str(path.relative_to(benches)) for path in benches.glob("**/*.py") if plants_text(path)}


def known_scripts() -> set[str]:
    """Every script that one of the three tables names."""
    return ({campaign.script for campaign in CAMPAIGNS} | RUN_BY_SUITE
            | {script for scripts in UNREAD.values() for script in scripts})


def unlisted(found: set[str]) -> list[str]:
    """The disagreements between the scripts of the tree and the three tables."""
    known = known_scripts()
    return ([f"{script}: it plants, and no table here names it" for script in sorted(found - known)]
            + [f"{script}: named here, and no such script plants in the tree" for script in sorted(known - found)])


def undocumented(page: str) -> list[str]:
    """The campaigns whose command is in no row of TESTING.md's table of explicit campaigns."""
    table = page.partition("| Explicit campaign |")[2].partition("\n\n")[0]
    commands = re.findall(r"`([^`]*)`", table)
    return [f"{campaign.script}: `{campaign.command}` has no row in the table of {PAGE.name}" for campaign in CAMPAIGNS
            if not any(re.search(re.escape(campaign.command) + r"(?![\w-])", command) for command in commands)]


def findings(show: bool) -> list[str]:
    """Every finding of the tree, and with `show` one line a campaign."""
    problems = unlisted(planting_scripts(BENCHES))
    problems += undocumented(read_source(PAGE))
    for campaign in CAMPAIGNS:
        if campaign.plants is None:
            if show:
                print(f"{campaign.script}: no text to place, it changes recordings")
            continue
        plants = list(campaign.plants(load(BENCHES / campaign.script)))
        lost = [f"{campaign.script}: {plant.name}: {why}" for plant in plants if (why := misplaced(plant, read_source))]
        problems += lost if plants else [f"{campaign.script}: it plants nothing"]
        if show:
            print(f"{campaign.script}: {len(plants) - len(lost)} of {len(plants)} placed")
    if show:
        print("\n".join(f"{script}: not read itself, {reason}"
                        for reason, scripts in UNREAD.items() for script in scripts))
    return problems


def _broken_sources() -> list[str]:
    """Every text of the plants this gate places itself must be refused when it is gone and when it stands twice."""
    escaped = []
    for campaign in CAMPAIGNS:
        for plant in campaign.plants(load(BENCHES / campaign.script)) if campaign.plants else ():
            if why := misplaced(plant, read_source):
                escaped.append(f"{campaign.script}: {plant.name}: {why}")
                continue
            texts: dict[Path, str] = {}
            for source, old, new in plant.edits:
                text = texts[source] if source in texts else read_source(source)
                for what, broken in (("gone", text.replace(old, "")), ("twice", text + old + old)):
                    if not misplaced(Plant("moved", ((source, old, new),)), lambda _source, broken=broken: broken):
                        escaped.append(f"{campaign.script}: {old.strip()!r} {what} and still placed")
                texts[source] = text.replace(old, new)
    return escaped


#: a made-up tree of benches: each file, its text and whether the search must find it
STYLES = (
    ("bench/lane_mutants.py", "", True),
    ("bench/deeper/lane_mutants.py", "", True),
    ("bench/table.py", 'MUTANTS = (("name", "old", "new"),)\nhelper.run(MUTANTS)\n', True),
    ("bench/annotated.py", 'LANE_PLANTS: dict[str, str] = {}\n', True),
    ("bench/pattern.py", 'MUTATIONS = {"name": ("old", "new")}\nre.sub(*MUTATIONS["name"], text)\n', True),
    ("bench/inline.py", 'broken = text.replace("old", "new")  # the planted defect\n', True),
    ("bench/run.py", 'path = name.replace("-", "_")\n', False),
    ("bench/grade.py", '"""It grades what a mutant prints."""\n', False),
)


def _styles_found() -> bool:
    """Whether the search finds the made-up scripts that plant, and those alone."""
    with tempfile.TemporaryDirectory() as scratch:
        for name, text, _plants in STYLES:
            script = Path(scratch, name)
            script.parent.mkdir(parents=True, exist_ok=True)
            script.write_text(text, encoding="utf-8")
        return planting_scripts(Path(scratch)) == {name for name, _text, plants in STYLES if plants}


def _refusing() -> None:
    """What a campaign's own function does when a text has moved."""
    raise ValueError("the text moved")


def selftest() -> int:
    """Every rule must refuse the case it is there for, and pass the case beside it."""
    here = Path("a.sv")
    row = CAMPAIGNS[0]
    lines = [f"| x | `{campaign.command}` |" for campaign in CAMPAIGNS]
    listed = "| Explicit campaign |\n" + "\n".join(lines)
    longer = listed.replace("` |", "-quick` |")
    scripts = known_scripts()

    def place(*edits: Edit) -> str:
        """The verdict on one plant in a source that reads "a b"."""
        return misplaced(Plant("x", edits), lambda _source: "a b")

    cases = (
        ("a text that stands once", not place((here, "a", "c"))),
        ("a second edit that needs the first", not place((here, "a", "c"), (here, "c b", "d"))),
        ("a second edit whose text the first removed", bool(place((here, "a", "c"), (here, "a b", "d")))),
        ("an edit that changes nothing", bool(place((here, "a", "a")))),
        ("a plant without an edit", bool(place())),
        ("a source that has gone", "not in the tree" in misplaced(Plant("x", ((here, "a", "c"),)), read_source)),
        ("a campaign's own refusal", bool(misplaced(made("x", "a", _refusing), read_source))),
        ("a campaign's own success", not misplaced(made("x", "a", str), read_source)),
        ("a campaign's own function that changes nothing", bool(misplaced(made("x", "", str), read_source))),
        ("the ways to plant that the search knows", _styles_found()),
        ("the scripts of the tree", not unlisted(scripts)),
        ("a script in no table", len(unlisted(scripts | {"new/late_mutants.py"})) == 1),
        ("a script that has gone", len(unlisted(scripts - {row.script})) == 1),
        ("a page with every campaign", not undocumented(listed)),
        ("a page without one campaign", len(undocumented(listed.replace(lines[0] + "\n", ""))) == 1),
        ("a command below the table", len(undocumented(listed.replace(lines[0] + "\n", "") + "\n\n" + lines[0])) == 1),
        ("a page that lists longer targets alone", len(undocumented(longer)) == len(CAMPAIGNS)),
    )
    failures = [what for what, held in cases if not held] + _broken_sources()
    for failure in failures:
        print(f"SELFTEST FAIL {failure}")
    print(f"check_plant_placement self-test: {len(cases)} cases and every text placed here removed and doubled, "
          f"{len(failures)} failure(s)")
    return 1 if failures else 0


def main() -> int:
    """The gate, or its self-test."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list", action="store_true", help="also print one line a campaign")
    mode.add_argument("--selftest", action="store_true", help="require every rule to refuse its case")
    args = parser.parse_args()
    if args.selftest:
        return selftest()
    problems = findings(args.list)
    for problem in problems:
        print(f"FAIL {problem}")
    placed, unread = sum(campaign.plants is not None for campaign in CAMPAIGNS), sum(map(len, UNREAD.values()))
    print(f"plant placement: {placed} campaigns placed, {len(CAMPAIGNS) - placed} without a text, "
          f"{unread} scripts not read (--list), {len(problems)} finding(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
