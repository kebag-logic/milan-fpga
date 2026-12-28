#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""
entity_shape_selftest.py - the mutation proof behind check_entity_shape.py.

A gate that only ever reports PASS proves nothing about the defect it was
written for. Every arm of scripts/check_entity_shape.py therefore has at
least one PLANTED WORLD here in which it must go red: a shape header beside
its includer, a build prerequisite left at the header's old path, a builder
that forgets the CRF uid, a tracked shape that is a different config's than
the one being built, a milan_csr that grows a write arm back, a config that
declares its own firmware_version.

WHY IT IS ITS OWN MODULE. The mutations and the checks they exercise are two
different subjects with two different readers, and together they made one
1338-line file. The gate module is what a build and a CI job run; this one is
read when someone asks "does that arm actually catch anything". Nothing else
imports it: `check_entity_shape.py --self-test` is the only entry.

The proofs are grouped by WHAT EACH GROUP PLANTS:

  _prove_include_ambiguity     a second copy of the header, reachable two ways
  _prove_dead_prerequisite     a consumer pointing at a path that is not there
  _prove_unresolvable_make     make expressions no static reader can settle
  _prove_frozen_expansion      immediate `:=` and rule-line expansion evasions
  _prove_classified_frozen_form  a classified reference in its frozen form
  _prove_builder_shape_lies    a builder computing a shape it does not emit
  _prove_tracked_shape_drift   the tracked header against the config built
  _prove_rtl_regressions       the RTL taking the shape back into its own hands
  _prove_config_defects        a config that re-declares or under-declares
  _prove_command_line          options under which a check would not count

`--self-test` checks the checkout as it is, then runs these proofs in a copy of
the tracked files: a gate beside it in the same checkout would read the plants
(#1282). Each proof restores what it touched in a `finally`, for the proof after
it, and requires expect_fail() to see a rejection that NAMES the arm's own
subject - a mutation caught by an unrelated check is not evidence.
"""

import re
import shutil
import signal
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import patch

import check_entity_shape as gate


def mutate(text: str, old: str, new: str) -> str:
    """The source with its FIRST `old` rewritten - or no self-test at all.

    An anchor that has moved is a SETUP error, not a finding: a mutation
    that planted nothing would leave the arm green for a reason that has
    nothing to do with the defect it claims to exercise, which is the one
    way a mutation proof can lie. So the miss stops the run here instead of
    being handed to expect_fail() as evidence.
    """
    if old not in text:
        raise SystemExit(f"SELF-TEST SETUP: {old!r} not in the source")
    return text.replace(old, new, 1)


def adp_shape_of(builder: ModuleType, cfg: dict[str, Any]) -> int:
    """This config's talker_stream_sources - read through the builder so the
    self-test never restates a count the gate exists to keep singular."""
    return builder.adp_shape(cfg)["talker_stream_sources"]


def expect_fail(label: str, fn: Callable[[], object],
                required: str | Sequence[str] = ()) -> None:
    """Run a mutated world and require the pipeline to REJECT it.

    A rejection counts whether it comes from this gate's own comparisons or
    from the builder refusing to load the config - both stop the build.
    When required strings are supplied, the rejection must also name each
    one; a mutation caught by an unrelated check is not evidence for the arm
    it claims to exercise."""
    tally = gate.TALLY
    saved_f, saved_c, saved_q = tally.fails, tally.checks, tally.quiet
    tally.fails, tally.checks, tally.quiet = [], 0, True
    try:
        fn()
    except Exception as e:                            # noqa: BLE001
        tally.fails.append(f"{type(e).__name__}: {e}")
    if isinstance(required, str):
        required = (required,)
    reasons = "\n".join(tally.fails)
    missing = [token for token in required if token not in reasons]
    caught = bool(tally.fails) and not missing
    if missing:
        why = "rejection did not name " + ", ".join(repr(s) for s in missing)
    else:
        why = tally.fails[0] if tally.fails else ""
    tally.fails, tally.checks, tally.quiet = saved_f, saved_c, saved_q
    gate.ck(f"MUTATION rejected: {label}", caught, True)
    if caught:
        print(f"         (rejected by: {why})")


def with_rtl(dp_text: str | None = None,
             csr_text: str | None = None) -> Callable[[], None]:
    """Context-manager-ish helper: swap in mutated sources for one call."""
    keep = (gate.RTL.datapath, gate.RTL.csr)
    td = Path(tempfile.mkdtemp())
    if dp_text is not None:
        gate.RTL.datapath = td / "milan_datapath.sv"
        gate.write_text(gate.RTL.datapath, dp_text)
    if csr_text is not None:
        gate.RTL.csr = td / "milan_csr.sv"
        gate.write_text(gate.RTL.csr, csr_text)

    def restore() -> None:
        """Point the gate back at the tree's own RTL and drop the copies."""
        gate.RTL.datapath, gate.RTL.csr = keep
        shutil.rmtree(td, ignore_errors=True)
    return restore


def _repo_spelling(path: Path) -> str:
    """What `builder.ADP_SHAPE_REL` must hold for the gate to reach `path`.

    The gate always reads the tracked shape as `ROOT / ADP_SHAPE_REL`, and
    the builder's own value for that name is a repository-relative `str`.
    A mutation that redirects it at a temp-directory copy therefore has to
    hand back a `str` too, and one that still resolves THROUGH the root -
    hence `walk_up`, which is what permits the `..` segments a path outside
    the tree needs.
    """
    return str(path.relative_to(gate.ROOT, walk_up=True))


def _prove_include_ambiguity(builder: ModuleType) -> None:
    """A byte-identical copy of the header, reachable two ways (arm H)."""
    # 0. THE AMBIGUITY CASE (arm H). Put a copy of the shape header back
    #    beside milan_csr.sv, exactly where it used to live. Nothing about
    #    the CONTENT is wrong -- the copy is byte-identical to the tracked
    #    one -- and every existing arm still passes. What is wrong is that
    #    the file is now reachable two ways, so Verilator binds the include
    #    path's copy while Vivado, yosys and sv2v bind this one, and a
    #    +incdir shape override reaches only half the design.
    adjacent = (gate.ROOT / "hdl" / "common" / "csr" / "gen"
                / Path(builder.ADP_SHAPE_REL).name)
    adjacent.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(gate.ROOT / builder.ADP_SHAPE_REL, adjacent)
    try:
        expect_fail("a shape header beside its includer is ambiguous",
                    gate.check_include_ambiguity)
    finally:
        adjacent.unlink()


def _prove_dead_prerequisite(original: str, stale: Path) -> None:
    """A consumer left pointing at a path the header no longer occupies.

    Three spellings of the same defect (arm I): the plain relative path,
    the same path reached through a make FUNCTION, and a prefix that walks
    above the repository before coming back down into an existing hdl/
    tail. `original` is the untouched Makefile text, restored after each.
    """
    # 0b. THE STALE-CONSUMER CASE (arm I). Point a build prerequisite at the
    #     header's old home. Nothing about the RTL is wrong and every
    #     source-level gate stays green -- only the consumer inventory sees
    #     that the named file is gone.
    with open(stale, "w", encoding="utf-8") as handle:
        handle.write(original.replace(
            "$(RTL_DIR)/common/gen/adp_shape_defaults.svh",
            "$(RTL_DIR)/common/csr/gen/adp_shape_defaults.svh", 1))
    try:
        expect_fail("a build prerequisite left at the header's old path",
                    gate.check_shape_consumers,
                    ("tb/verilator/csr/Makefile",
                     "hdl/common/csr/gen/adp_shape_defaults.svh"))
    finally:
        with open(stale, "w", encoding="utf-8") as handle:
            handle.write(original)

    # 0c. [R8]'s plant on PR #310: the same stale prerequisite, reached
    #     through a make FUNCTION. The make-engine resolver expands it the
    #     way the build does -- $(shell pwd) runs -- so the verdict is the
    #     truthful one: resolved to the stale path, which is not tracked.
    shell_expr = mutate(
        original,
        "RTL_DIR    = ../../../hdl",
        "RTL_DIR    = $(shell pwd)/../../../hdl")
    shell_expr = mutate(
        shell_expr,
        "$(RTL_DIR)/common/gen/adp_shape_defaults.svh",
        "$(RTL_DIR)/common/csr/gen/adp_shape_defaults.svh")
    with open(stale, "w", encoding="utf-8") as handle:
        handle.write(shell_expr)
    try:
        expect_fail("a make-function expression naming a dead path",
                    gate.check_shape_consumers,
                    ("tb/verilator/csr/Makefile",
                     "hdl/common/csr/gen/adp_shape_defaults.svh"))
    finally:
        with open(stale, "w", encoding="utf-8") as handle:
            handle.write(original)

    # 0d. [R8]'s second plant: CURDIR is a standard make variable, but this
    #     spelling walks one directory above the repository before returning
    #     to hdl/. Make resolves it exactly there, and a path outside the
    #     repository is refused whatever its tail spells.
    curdir_expr = mutate(
        original,
        "$(RTL_DIR)/common/gen/adp_shape_defaults.svh",
        "$(CURDIR)/../../../../hdl/common/gen/adp_shape_defaults.svh")
    with open(stale, "w", encoding="utf-8") as handle:
        handle.write(curdir_expr)
    try:
        expect_fail("an above-repository prefix with an existing hdl tail",
                    gate.check_shape_consumers,
                    ("tb/verilator/csr/Makefile", "outside the tracked tree"))
    finally:
        with open(stale, "w", encoding="utf-8") as handle:
            handle.write(original)


def _prove_unresolvable_make(original: str, stale: Path) -> None:
    """Make expressions that settle to no single path in the repository.

    [R8-2]'s three recurrences (arm I): an append that splits the
    prerequisite into two words, an immediate `:=` fed by a definition that
    arrives later in the same file, and an `include` that overrides the
    prefix outright. "Could not tell" must never read as "fine".
    """
    # 0e. [R8-2]'s first recurrence: `+=` after the good assignment. Make
    #     appends with a separating space, the prerequisite becomes two
    #     words, and no single path exists to bank -- the resolver must
    #     refuse rather than keep the pre-append value.
    if "RTL_DIR    = ../../../hdl" not in original:
        raise SystemExit("SELF-TEST SETUP: RTL_DIR spelling moved")
    with open(stale, "w", encoding="utf-8") as handle:
        handle.write(original + "\nRTL_DIR += /junk\n")
    try:
        expect_fail("a += append that splits the prerequisite",
                    gate.check_shape_consumers,
                    ("tb/verilator/csr/Makefile", "cannot be resolved"))
    finally:
        with open(stale, "w", encoding="utf-8") as handle:
            handle.write(original)

    # 0f. [R8-2]'s second recurrence: an immediate := through a variable
    #     defined only LATER. Make froze the empty value at the := line, so
    #     the frozen-variable probe and the final-state text probe disagree
    #     and the reference is refused.
    with open(stale, "w", encoding="utf-8") as handle:
        handle.write(original + (
            "\nSHAPE_LATE := $(LATE_DIR)/common/gen/adp_shape_defaults.svh"
            "\nLATE_DIR := ../../../hdl\n"))
    try:
        expect_fail("an immediate assignment through a later definition",
                    gate.check_shape_consumers,
                    ("tb/verilator/csr/Makefile", "cannot be resolved"))
    finally:
        with open(stale, "w", encoding="utf-8") as handle:
            handle.write(original)

    # 0g. [R8-2]'s third recurrence: an include overriding the prefix.
    #     Make reads the include; the final value points nowhere inside
    #     the repository, and the resolver reports exactly that.
    shadow_mk = gate.ROOT / "tb/verilator/csr/shape_paths.mk"
    with open(shadow_mk, "w", encoding="utf-8") as handle:
        handle.write("RTL_DIR = /nonexistent\n")
    with open(stale, "w", encoding="utf-8") as handle:
        handle.write(original + "\ninclude shape_paths.mk\n")
    try:
        expect_fail("an include that overrides the prefix",
                    gate.check_shape_consumers,
                    ("tb/verilator/csr/Makefile", "outside the tracked tree"))
    finally:
        with open(stale, "w", encoding="utf-8") as handle:
            handle.write(original)
        shadow_mk.unlink()


def _prove_frozen_expansion(original: str, stale: Path) -> None:
    """Evasions that only make's own frozen state can catch.

    [R8-3] and [R8-4] (arm I): the late definition arrives through an
    `include` or wears an `export` prefix, so no same-file scan sees it;
    and the reference sits on a RULE line, an immediate-expansion context
    that no assignment scan or per-reference probe models at all.
    """
    # 0h. [R8-3]'s first evasion: the late definition arrives through an
    #     include, so no same-file scan can see it. The frozen-variable
    #     cross-check does: SHAPE_LATE froze the empty prefix, the text
    #     probe reads the include's final value, and they disagree.
    late_mk = gate.ROOT / "tb/verilator/csr/late_dir.mk"
    with open(late_mk, "w", encoding="utf-8") as handle:
        handle.write("LATE_DIR := ../../../hdl\n")
    with open(stale, "w", encoding="utf-8") as handle:
        handle.write(original + (
            "\nSHAPE_LATE := $(LATE_DIR)/common/gen/adp_shape_defaults.svh"
            "\ninclude late_dir.mk\n"))
    try:
        expect_fail("an immediate assignment fed by an include",
                    gate.check_shape_consumers,
                    ("tb/verilator/csr/Makefile", "cannot be resolved"))
    finally:
        with open(stale, "w", encoding="utf-8") as handle:
            handle.write(original)
        late_mk.unlink()

    # 0i. [R8-3]'s second evasion: the later definition wears an `export`
    #     prefix. The assignment-line pattern admits the prefix, and the
    #     frozen-variable cross-check refuses the disagreement.
    with open(stale, "w", encoding="utf-8") as handle:
        handle.write(original + (
            "\nSHAPE_LATE := $(LATE_DIR)/common/gen/adp_shape_defaults.svh"
            "\nexport LATE_DIR = ../../../hdl\n"))
    try:
        expect_fail("an immediate assignment fed by an exported definition",
                    gate.check_shape_consumers,
                    ("tb/verilator/csr/Makefile", "cannot be resolved"))
    finally:
        with open(stale, "w", encoding="utf-8") as handle:
            handle.write(original)
    # 0j. [R8-4]'s evasion: the reference sits on a RULE line, an
    #     immediate-expansion context no assignment scan or reference
    #     probe models -- make froze the empty prefix into the
    #     prerequisite at parse time. The database sweep reads exactly
    #     that frozen prerequisite and refuses it.
    rule_expr = mutate(
        original,
        "obj_dir/Vcsr_sim: $(SRCS) $(GEN_CSR) $(SHAPE_DEF) sim_main.cpp",
        "obj_dir/Vcsr_sim: $(SRCS) $(GEN_CSR) "
        "$(LATE_DIR)/common/gen/adp_shape_defaults.svh sim_main.cpp")
    with open(stale, "w", encoding="utf-8") as handle:
        handle.write(rule_expr + "\nLATE_DIR := ../../../hdl\n")
    try:
        expect_fail("a frozen rule prerequisite through a later definition",
                    gate.check_shape_consumers,
                    ("tb/verilator/csr/Makefile", "outside the tracked tree"))
    finally:
        with open(stale, "w", encoding="utf-8") as handle:
            handle.write(original)


def _prove_classified_frozen_form(original: str, stale: Path) -> None:
    """A classified makefile reference, met again in its FROZEN form.

    #629 R433-2 F1 (arm I): make's database records a rule prerequisite
    expanded, so a reference classified as the file spells it never equals
    its own frozen token, and the hosted runner's make refused the root
    suite's builder-written header on exactly that. The frozen token is
    now matched through make's own expansion of the classified reference;
    these worlds hold both halves: that form IS classified, and only a
    form naming the same path is.
    """
    import shape_consumer_inventory as inventory

    name = _repo_spelling(stale)
    reference = "$(FIXTURE_GEN)/gen/adp_shape_defaults.svh"
    defined = "FIXTURE_GEN = obj_fixture/endstation_fixture\n"
    tracked = set(gate.tracked_files())
    entry = (name, reference)
    inventory.CLASSIFIED_CONSUMERS[entry] = "a builder-written fixture header"

    def plant(text: str) -> Callable[[], None]:
        """Write one world and return the fixture consumer's own verdict."""
        with open(stale, "w", encoding="utf-8") as handle:
            handle.write(text)
        return lambda: gate.ck(
            "I the classified fixture consumer resolves",
            inventory.dangling_consumers(name, text, tracked), [])

    try:
        # 0m. The root suite's shape: the classified reference reaches a
        #     rule line through a variable, so the database freezes its
        #     expansion. That expansion is the classified consumer.
        clean = plant(original + "\n" + defined
                      + f"FIXTURE_HDR = {reference}\n"
                      + "fixture-build: $(FIXTURE_HDR)\n")
        clean()

        # 0n. The same world with the derivation taken away: the frozen
        #     token is matched only against the unexpanded text, which is
        #     the hosted refusal itself.
        derive = inventory.classified_frozen_targets
        inventory.classified_frozen_targets = lambda _name: set()
        try:
            expect_fail("a classified reference matched by its text alone",
                        clean, (name, "outside the tracked tree"))
        finally:
            inventory.classified_frozen_targets = derive

        # 0o. The rule line runs before the variable exists, so make froze
        #     an empty prefix: a frozen form naming another path is not the
        #     classified consumer, whatever the text spells.
        expect_fail("a classified reference frozen before its definition",
                    plant(original + f"\nfixture-build: {reference}\n"
                          + defined),
                    (name, "outside the tracked tree"))
    finally:
        del inventory.CLASSIFIED_CONSUMERS[entry]
        with open(stale, "w", encoding="utf-8") as handle:
            handle.write(original)


def _prove_stopped_parse(original: str, stale: Path) -> None:
    """A partial database cannot verify a consumer, even after a rule."""
    import shape_consumer_inventory as inventory

    name = _repo_spelling(stale)
    try:
        for prefix in ("", "fixture: missing-generated-input\n"):
            text = prefix + "$(error planted stopped parse)\n" + original
            stale.write_text(text, encoding="utf-8")
            expect_fail("a stopped make parse leaves a partial database",
                        lambda: gate.ck("I complete database required",
                                        inventory.dangling_consumers(
                                            name, text, set(gate.tracked_files())), []),
                        (name, "make database unreadable"))
        stale.write_text("fixture: missing-generated-input\n" + original,
                         encoding="utf-8")
        ok, prereqs = inventory.shape_prereqs_from_database(stale.parent, stale.name)
        gate.ck("I missing build products do not stop database parsing", ok, True)
        gate.ck("I complete database retains frozen shape prerequisites",
                "../../../hdl/common/gen/adp_shape_defaults.svh" in prereqs, True)
    finally:
        stale.write_text(original, encoding="utf-8")


def _prove_nested_make_status() -> None:
    """A failed nested source derivation must stop the real consumer parse."""
    suite = gate.ROOT / "tb/verilator/pp_shadow"
    command = ["make", "-s", "--no-print-directory", "-C", str(suite),
               "--eval", ".PHONY: shape-nested-probe",
               "--eval", "shape-nested-probe:;", "shape-nested-probe"]
    clean = subprocess.run(command, capture_output=True, text=True, check=False)
    gate.ck("I pp_shadow accepts its real nested derivation", clean.returncode, 0)
    failed = subprocess.run([*command, "MAKE=false"], capture_output=True,
                            text=True, check=False)
    gate.ck("I pp_shadow refuses a failed nested derivation",
            failed.returncode != 0 and "../milan_dp print-srcs failed" in failed.stderr,
            True)


def _prove_make_filenames(original: str, stale: Path) -> None:
    """Make consumers are recognised by GNU Make's own filename rules.

    A lowercase `makefile` and an included `.mak` fragment carry Make syntax
    that only Make can expand; the static resolver used to take both.
    """
    from shape_consumer_inventory import is_make_consumer

    # 0k. A lowercase makefile is one of GNU Make's default names. The
    #     $(shell pwd) prefix is deliberately computed: static expansion
    #     cannot name the planted old path, while Make expansion can.
    lower = stale.parent / "makefile"
    lower_name = _repo_spelling(lower)
    lower_text = mutate(
        original,
        "RTL_DIR    = ../../../hdl",
        "RTL_DIR    = $(shell pwd)/../../../hdl")
    lower_text = mutate(
        lower_text,
        "$(RTL_DIR)/common/gen/adp_shape_defaults.svh",
        "$(RTL_DIR)/common/csr/gen/adp_shape_defaults.svh")
    with open(lower, "w", encoding="utf-8") as handle:
        handle.write(lower_text)
    try:
        expect_fail("a lowercase makefile naming a computed stale path",
                    lambda: gate.check_shape_consumers((lower_name,)),
                    (lower_name,
                     "hdl/common/csr/gen/adp_shape_defaults.svh"))
    finally:
        lower.unlink()

    # 0l. An included .mak fragment freezes SHAPE_LATE before LATE_DIR is
    #     defined. Static substitution sees only the later, valid value;
    #     Make's assignment probe sees the stale frozen value and refuses it.
    fragment = stale.parent / "shape_paths.mak"
    fragment_name = _repo_spelling(fragment)
    with open(fragment, "w", encoding="utf-8") as handle:
        handle.write(
            "SHAPE_LATE := $(LATE_DIR)/common/gen/adp_shape_defaults.svh\n"
            "LATE_DIR := ../../../hdl\n")
    with open(stale, "w", encoding="utf-8") as handle:
        handle.write(original + "\ninclude shape_paths.mak\n")
    try:
        expect_fail("a .mak fragment carrying a frozen stale reference",
                    lambda: gate.check_shape_consumers((fragment_name,)),
                    (fragment_name, "cannot be resolved"))
    finally:
        with open(stale, "w", encoding="utf-8") as handle:
            handle.write(original)
        fragment.unlink()

    gate.ck("I GNUmakefile selects the Make resolver",
            is_make_consumer("fixture/GNUmakefile"), True)


def _prove_builder_shape_lies(builder: ModuleType, src_cfg: Path) -> None:
    """A builder whose computed shape contradicts the model it emits.

    The bench's own defect at the layer that now owns it (arms A-C): the
    CRF uid dropped from the talker count, the CRF sink dropped from the
    listener count, and a capability bit claimed with nothing behind it.
    """
    # 1. THE CRF CASE the bench found, at the layer that now owns it: the
    #    builder computes a talker count that excludes the CRF Media Clock
    #    Output while the AEM overlay still emits its STREAM_OUTPUT. The
    #    entity would advertise 8 sources and hold 9 descriptors, and uid 8
    #    would be un-reachable - CRF on the wire, invisible to ATDECC.
    real_shape = builder.adp_shape

    def crf_blind(cfg: dict[str, Any]) -> dict[str, int]:
        """The real shape with the CRF Media Clock Output dropped from the
        talker count, so the model advertises one source fewer than the
        overlay emits descriptors for."""
        r = dict(real_shape(cfg))
        r["talker_stream_sources"] = len(cfg["talkers"])
        return r
    builder.adp_shape = crf_blind
    try:
        expect_fail("builder's talker count excludes the CRF uid",
                    lambda: gate.check_config(builder, src_cfg))
    finally:
        builder.adp_shape = real_shape

    # 2. the CRF SINK dropped the same way (the max(N,2) asymmetry, now
    #    expressed where the shape is actually decided)
    def sink_blind(cfg: dict[str, Any]) -> dict[str, int]:
        """The real shape with the CRF sink dropped from the listener count
        - the max(N,2) asymmetry, planted where the shape is decided."""
        r = dict(real_shape(cfg))
        r["listener_stream_sinks"] = len(cfg["listeners"])
        return r
    builder.adp_shape = sink_blind
    try:
        expect_fail("builder's sink count excludes the CRF sink",
                    lambda: gate.check_config(builder, src_cfg))
    finally:
        builder.adp_shape = real_shape

    # 3. a capability with nothing behind it: MEDIA_CLOCK_SOURCE claimed by a
    #    config that has no CRF output (what the boot script did for years)
    def caps_lie(cfg: dict[str, Any]) -> dict[str, int]:
        """The real shape with MEDIA_CLOCK_SOURCE claimed in
        talker_capabilities and no CRF output anywhere behind it."""
        r = dict(real_shape(cfg))
        r["talker_capabilities"] |= 0x0800
        return r
    builder.adp_shape = caps_lie
    try:
        expect_fail("MEDIA_CLOCK_SOURCE claimed without a CRF output",
                    lambda: gate.check_config(
                        builder,
                        gate.CONFIG_DIR / "endstation_arty_current.yaml"))
    finally:
        builder.adp_shape = real_shape


def _prove_tracked_shape_drift(builder: ModuleType) -> None:
    """The tracked header against the config being built, and against its
    own declared owner (arms D and E)."""
    # 4. THE SHAPE-DRIFT DEFECT ITSELF, restated for the one artifact that is
    #    left: the tracked shape include carries config A's counts while the
    #    build is config B's. That is exactly "an 8x8 gateware shipping a 1x1
    #    shape", and it is still entirely possible - adp_shape_defaults.svh is
    #    a tracked, last-writer-wins file and `--write-rtl` hands it to
    #    whichever config it is called with.
    #
    #    (This mutation replaces the old "tracked ROM is a DIFFERENT config's
    #    than the shape" one. That mutation's subject - a second tracked
    #    entity artifact to disagree WITH - no longer exists: the AEM ROM has
    #    no RTL destination since hdl/ieee17221/aecp was deleted.)
    keep = builder.ADP_SHAPE_REL
    with tempfile.TemporaryDirectory() as td:
        other = builder.load_config(
            str(gate.CONFIG_DIR / "endstation_arty_4x4.yaml"))
        adp4 = Path(td) / "adp_shape_defaults.svh"
        gate.write_text(adp4, builder.emit_adp_shape_svh(other))
        builder.ADP_SHAPE_REL = _repo_spelling(adp4)
        try:
            expect_fail(
                "the tree carries a DIFFERENT config's shape than the one "
                "being built",
                lambda: gate.check_built_config(
                    builder,
                    gate.CONFIG_DIR / "endstation_ax7101_8x8.yaml"))
        finally:
            builder.ADP_SHAPE_REL = keep

    # 4b. and the same file left STALE against its own declared owner: the
    #     `Source :` marker still names config X while the body is no longer
    #     what X generates. A shape include that lies about being current is
    #     worse than one that names nobody.
    with tempfile.TemporaryDirectory() as td:
        owner = gate.tracked_owner_cfg(builder, gate.all_configs())
        if owner is None:
            raise SystemExit("SELF-TEST SETUP: the tracked shape has no owner")
        stale = Path(td) / "adp_shape_defaults.svh"
        gate.write_text(stale, mutate(
            builder.emit_adp_shape_svh(owner),
            f"ADP_TALKER_SRC_C    = {adp_shape_of(builder, owner)};",
            f"ADP_TALKER_SRC_C    = {adp_shape_of(builder, owner) + 1};"))
        builder.ADP_SHAPE_REL = _repo_spelling(stale)
        try:
            expect_fail("tracked shape is STALE against the config it names",
                        lambda: gate.check_tracked_shape(builder,
                                                         gate.all_configs()))
        finally:
            builder.ADP_SHAPE_REL = keep


def _prove_rtl_regressions(builder: ModuleType, base_dp: str,
                           base_csr: str) -> None:
    """The RTL taking the entity shape or the version back into its own
    hands (arms F and G)."""
    # 5. milan_csr regains a write arm for 0x618
    restore = with_rtl(csr_text=mutate(
        base_csr,
        "          A_ADP_CCAPS:  adp_ccaps <= s_axi_wdata;",
        "          A_ADP_TALK:   adp_ccaps <= s_axi_wdata;\n"
        "          A_ADP_CCAPS:  adp_ccaps <= s_axi_wdata;"))
    try:
        expect_fail("milan_csr regained a write arm for 0x618",
                    gate.check_rtl_wiring)
    finally:
        restore()

    # 6. milan_datapath stops sizing its ACMP arrays from the generated
    #    shape and computes its own again - RTL deciding the entity shape,
    #    which is how the advertised and addressable ranges drift apart
    restore = with_rtl(dp_text=mutate(
        base_dp, "localparam int ACMP_SRC_C = ADP_TALKER_SRC_C;",
        "localparam int ACMP_SRC_C = (N_STREAMS > 1) ? N_STREAMS + 1 : 1;"))
    try:
        expect_fail("milan_datapath recomputes the talker context count",
                    gate.check_rtl_wiring)
    finally:
        restore()

    # 7. THE VERSION DEFECT ITSELF: the gateware's VERSION moves and the
    #    descriptor keeps telling controllers the old number. Read the current
    #    literal out of the RTL rather than naming it - naming it here would
    #    be a second copy of exactly the constant this gate exists to keep
    #    singular. The mutation makes the VERSION arm G reads disagree with
    #    the one the model derived its firmware_version from, which is the
    #    same divergence in the same field.
    cur = re.search(r"(parameter\s+logic\s*\[31:0\]\s+VERSION\s*=\s*32'h)"
                    r"([0-9A-Fa-f_]+)", base_csr)
    if not cur:
        raise SystemExit("SELF-TEST SETUP: no VERSION parameter in milan_csr")
    restore = with_rtl(csr_text=mutate(
        base_csr, cur.group(0), cur.group(1) + "0002_0003"))
    try:
        expect_fail("milan_csr VERSION moved out from under the entity model",
                    lambda: gate.check_firmware_version(builder))
    finally:
        restore()
    # 7b. the same defect for a split image (#665): VERSION_SPLIT_MAJOR
    #     moves and a split config's descriptor keeps the old major. Read the
    #     literal out of the RTL for the same reason as above.
    cur = re.search(r"(parameter\s+logic\s*\[15:0\]\s+VERSION_SPLIT_MAJOR\s*=\s*16'h)"
                    r"([0-9A-Fa-f_]+)", base_csr)
    if not cur:
        raise SystemExit("SELF-TEST SETUP: no VERSION_SPLIT_MAJOR parameter in milan_csr")
    restore = with_rtl(csr_text=mutate(
        base_csr, cur.group(0), cur.group(1) + "0004"))
    try:
        expect_fail("milan_csr VERSION_SPLIT_MAJOR moved out from under a split entity model",
                    lambda: gate.check_firmware_version(builder))
    finally:
        restore()


def _prove_config_defects(builder: ModuleType, base_cfg: str, cfg_path: Path) -> None:
    """A config that answers a question it does not own, or under-declares
    the shape its gateware was built for (arms A-D and G)."""
    # 8. REMOVED, not weakened (2026-08-12): "TB golden not regenerated with
    #    the AEM ROM". It flipped one octet inside the firmware_version field
    #    of tb/verilator/aecp/aem_golden.h to prove arm G caught a stale
    #    golden. That file and the aecp Verilator suite that consumed it are
    #    DELETED, and so is the tracked ROM it was compared against - there is
    #    no second on-disk copy of the descriptor bytes left to go stale, so
    #    the mutation has no subject. Faking one (writing a golden nothing
    #    reads, just to flip a byte in it) would be a check that proves only
    #    that this file can write a file.

    # 9. a config declaring its own firmware_version - the second answer to
    #    "what version is this", which is the one controllers got for months
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "declared_fw.yaml"
        gate.write_text(p, mutate(
            base_cfg, '  serial_number: "AX7101-0001"',
            '  firmware_version: "0.1.0"\n  serial_number: "AX7101-0001"'))
        # str() at the boundary: endstation_builder.load_config declares
        # `path: str` and weaves it into its ConfigError text.
        expect_fail("a config declares its own firmware_version",
                    lambda: builder.load_config(str(p)))

    # 10. and the config itself losing a STREAM_INPUT while its shape include
    #     on disk still has it. The config keeps its name, or the include
    #     would be missing and the unchanged config refused too.
    gate.check_config(builder, cfg_path)
    gate.write_text(cfg_path, mutate(
        base_cfg,
        # no `formats` list since the Milan 6.4 family became derived
        # (endstation_builder.base_format_complete) rather than spelled
        # out per stream row
        '    - { name: "Stream In 7", channels: 8, map_mode: dynamic }\n',
        ""))
    try:
        expect_fail("config edited without regenerating its shape include",
                    lambda: gate.check_config(builder, cfg_path),
                    "configs/generated copy is current")
    finally:
        gate.write_text(cfg_path, base_cfg)


def _prove_command_line(builder: ModuleType) -> None:
    """--self-test drops no check that the other options ask for (#1282)."""
    def exit_status(*options: str) -> None:
        """main() with these options, as a check that it exits 0. Its own report would read as this run's."""
        with patch.object(sys, "argv", ["check_entity_shape.py", *options]), redirect_stdout(StringIO()):
            status = gate.main()
        gate.ck("exit status", status, 0)

    tracked = gate.ROOT / builder.ADP_SHAPE_REL
    shadow = gate.ROOT / "hdl/common/csr/gen" / tracked.name
    owner = Path(gate.svh_source(gate.read_text(tracked))).name
    other = str(next(path for path in gate.all_configs() if path.name != owner))
    here = sys.modules[__name__]
    with patch.object(here, "run_in_a_copy", lambda: 0):   # the real one would come back here in its copy
        shutil.copyfile(tracked, shadow)
        try:
            expect_fail("an untracked header beside its includer, with --self-test",
                        lambda: exit_status("--self-test"), ("H include resolution", "exit status"))
        finally:
            shadow.unlink()
        expect_fail("another config's build, with --self-test",
                    lambda: exit_status("--built-config", other, "--self-test"), ("tracked ADP shape", "exit status"))
    with patch.object(here, "run_in_a_copy", lambda: 1), patch.object(gate, "run", lambda: None):
        expect_fail("a failure in the self-test's copy", lambda: exit_status("--self-test"),
                    ("the self-test in its copy", "exit status"))


def _prove_unit_counts(builder: ModuleType, cfg_path: Path) -> None:
    """Kill omissions, literals and swaps at both hops, and emitter drift."""
    dp = gate.read_text(gate.RTL.datapath)
    shadow = gate.read_text(gate.PP_SHADOW)
    # Independent oracle: distinct fixture counts expose a copied constant
    # or a cross-wired emitter despite the equal counts of shipping models.
    cfg = builder.load_config(cfg_path)
    overlay = builder.emit_aem_overlay(cfg)
    overlay["descriptor_counts"].update(AUDIO_UNIT=2, CLOCK_DOMAIN=3, CONTROL=4)
    header = builder.emit_adp_shape_svh(cfg, overlay)
    gate.check_unit_header(header, overlay["descriptor_counts"], "distinct census")
    for kind, _dtype, symbol, _wrapper, _processor in gate.UNIT_COUNTS:
        broken = re.sub(rf"({symbol}\s*=\s*)\d+", r"\g<1>1", header)
        expect_fail(f"{symbol} emitted literal", lambda: gate.check_unit_header(
            broken, overlay["descriptor_counts"], "mutant census"), symbol)
        counts = dict(overlay["descriptor_counts"], **{kind: 0})
        expect_fail(f"{kind} zero census", lambda: gate.check_unit_header(
            builder.emit_adp_shape_svh(cfg, dict(overlay, descriptor_counts=counts)),
            counts, "zero census"), f"{kind} has at least one descriptor")

    for hop, source in enumerate((dp, shadow)):
        pairs = [(row[3], row[2]) if hop == 0 else (row[4], row[3])
                 for row in gate.UNIT_COUNTS]
        for index, (parameter, value) in enumerate(pairs):
            pattern = rf"\.{parameter}\s*\(\s*{value}\s*\)"
            # The wrapper source also binds the NVM backend. Limit mutations
            # to u_pp so only the assigned integration boundary is tested.
            start = source.index("protocol_processor_top #(") if hop else 0
            prefix, body = source[:start], source[start:]
            for label, replacement in (("unbound", ""), ("literal", f".{parameter}(1)")):
                # Drop the separator too when omitting a named parameter;
                # the mutant must remain a valid default-inheriting map.
                missing = pattern
                if label == "unbound":
                    trailing = pattern + r"\s*,"
                    missing = (trailing if re.search(trailing, body) else
                               r",\s*(?://[^\n]*\n\s*)*" + pattern)
                broken, hits = re.subn(missing, replacement, body, count=1)
                if hits != 1:
                    raise SystemExit(f"SELF-TEST SETUP: missing {parameter}")
                args = (dp, prefix + broken) if hop else (prefix + broken, shadow)
                expect_fail(f"hop {hop} {parameter} {label}",
                            lambda: gate.check_unit_bindings(*args), f".{parameter} derives")
            other, other_value = pairs[(index + 1) % len(pairs)]
            swapped = re.sub(pattern, f".{parameter}({other_value})", body, count=1)
            swapped = re.sub(rf"\.{other}\s*\(\s*{other_value}\s*\)",
                             f".{other}({value})", swapped, count=1)
            args = (dp, prefix + swapped) if hop else (prefix + swapped, shadow)
            expect_fail(f"hop {hop} {parameter}/{other} swapped",
                        lambda: gate.check_unit_bindings(*args),
                        (f".{parameter} derives", f".{other} derives"))


def copy_tracked_files(tree: Path) -> None:
    """The checkout's tracked files as they are on disk, in a repository of
    their own whose index names the same files. A submodule is a link: no proof
    writes into one."""
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    index = subprocess.run(["git", "rev-parse", "--git-path", "index"], cwd=gate.ROOT, check=True,
                           capture_output=True, text=True).stdout.strip()
    shutil.copyfile(gate.ROOT / index, tree / ".git/index")
    for name in gate.tracked_files():
        source, copy = gate.ROOT / name, tree / name
        copy.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            copy.symlink_to(source)
        elif source.exists():
            shutil.copy2(source, copy)


def run_in_a_copy() -> int:
    """The exit status of the proofs, run in a copy of the tracked files."""
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))   # a cut run ends the copy's run and removes the copy
    with tempfile.TemporaryDirectory() as folder:
        tree = Path(folder) / "tree"
        copy_tracked_files(tree)
        sys.stdout.flush()   # the copy's report follows the checkout's
        copy_of_gate = str(tree / "scripts/check_entity_shape.py")
        return subprocess.run([sys.executable, copy_of_gate, "--plants-here"], check=False).returncode


def self_test() -> None:
    """Mutation proof: every planted shape disagreement must FAIL."""
    print("\n== self-test: a disagreeing shape must be REJECTED ==")
    builder = gate.load_builder()
    _prove_include_ambiguity(builder)
    stale = gate.ROOT / "tb/verilator/csr/Makefile"
    with open(stale, encoding="utf-8") as handle:
        original = handle.read()
    _prove_dead_prerequisite(original, stale)
    _prove_unresolvable_make(original, stale)
    _prove_frozen_expansion(original, stale)
    _prove_classified_frozen_form(original, stale)
    _prove_stopped_parse(original, stale)
    _prove_nested_make_status()
    _prove_make_filenames(original, stale)
    src_cfg = gate.CONFIG_DIR / "endstation_ax7101_8x8.yaml"
    _prove_unit_counts(builder, src_cfg)
    base_cfg = gate.read_text(src_cfg)
    base_dp = gate.read_text(gate.RTL.datapath)
    base_csr = gate.read_text(gate.RTL.csr)
    _prove_builder_shape_lies(builder, src_cfg)
    _prove_tracked_shape_drift(builder)
    _prove_rtl_regressions(builder, base_dp, base_csr)
    _prove_config_defects(builder, base_cfg, src_cfg)
    _prove_command_line(builder)
