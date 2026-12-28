#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The fast pre-gate: two static checks rtl-fast's first job runs once the selector has chosen its jobs.

Two kinds of defect are visible in a change's text before anything is built:
a new program that names the firmware's tree and that none of the TSN stack
boundary gate's lists name, which firmware-boundary refuses after both
firmware-boundary-capture legs, and a firmware source that gcov measures but
the coverage ratchet does not record, which firmware-unit's coverage step
refuses after the host suites run. This script reads the checkout in seconds,
in the `changes` job of .github/ci-templates/rtl-fast.yml. Every rtl-fast gate
job but bdd-conformance (seconds of BDD suites) needs that job, so a refusal
here fails the run before any of them starts. When it refuses nothing, both
later checks run unchanged and remain the verdict.

It fails only on what it decides exactly as the later check does: the
boundary's programs and the firmware builders' RV32 flags. What it can only estimate, the boundary's modules and the
ratchet, it warns about.

THE BOUNDARY'S PROGRAMS (a refusal, exit 1). ctrl_configs.unlisted_programs
is the part of ctrl_configs.held that needs no capture, with the same lists.
Run with the firmware-boundary job's scope (--without verilator), it refuses
exactly the programs that job would refuse for this reason.

THE BUILDERS' RV32 FLAGS (a refusal, exit 1). ctrl_configs.rv32_flag_reasons,
which held applies too, names each module of sw/firmware/ctrl/test that spells
RV32 target or code-generation flags of its own with no stated reason (#723).

THE BOUNDARY'S MODULES (warnings, exit 0). ctrl_configs.unlisted_modules names
each Python module with no __main__ block that names the firmware's tree and
that none of the lists name. firmware-boundary refuses it unless it compiled
in the capture, and no text says whether it will.

THE COVERAGE RATCHET (warnings, exit 0). fw_coverage.unrecorded names each
changed firmware C source, or header that defines a function, that the
ratchet does not record, and each recorded one the change deleted. It reads
text, and only gcov establishes what the host suites measure, so nothing
about the change or the ratchet fails the run here: an input this half cannot
read is a warning too. firmware-unit's `fw_coverage.py --check` stays the
verdict, and nothing here writes the ratchet. Each warning is a workflow
annotation.

The self-test proves this code, never the change: the coverage arms read
planted texts and a planted ratchet alone, and the boundary arms judge only
what each plant adds to the checkout's own refusals.

Usage:
    python3 scripts/ci_pregate.py --without verilator --changed-files FILE
    python3 scripts/ci_pregate.py --selftest

Exit 0 = no refusal (warnings may be printed); 1 = a program or a flag refused, or a self-test arm failed;
2 = the boundary check could not run (a checkout git cannot list).
"""

from __future__ import annotations

import argparse
import contextlib
import io
import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "sw/firmware/ctrl/test"), str(ROOT / "sw/firmware/gtest")]

from ctrl_build import Refusal  # noqa: E402
from ctrl_capture import Capture  # noqa: E402
from ctrl_configs import (  # noqa: E402
    BUILDER_NAMES,
    MODULES,
    NEEDS,
    OUTSIDE,
    PART_OF,
    SUITES,
    Scope,
    held,
    rv32_flag_reasons,
    unlisted_modules,
    unlisted_programs,
)
from fw_coverage import RATCHET, read_ratchet, unrecorded  # noqa: E402

#: The annotation titles a reader of the run's summary sees.
BOUNDARY_TITLE = "firmware boundary pre-gate"
COVERAGE_TITLE = "coverage ratchet pre-check"


def checkout_text(rel: str) -> str | None:
    """A changed file's text in the checkout, or None when the change deleted it."""
    path = ROOT / rel
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None


def annotation(kind: str, title: str, message: str) -> str:
    """One workflow command line (`::error` or `::warning`), its message escaped as the runner requires."""
    escaped = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return f"::{kind} title={title}::{escaped}"


def coverage_warnings(changed_files: Path, ratchet: Path = RATCHET,
                      read: Callable[[str], str | None] = checkout_text) -> list[str]:
    """The coverage half: a warning per changed source fw_coverage.unrecorded names, or one that says why the half
    could not judge. It raises for no change and no ratchet, because the gcov step alone may refuse either."""
    try:
        changed = [line.strip() for line in changed_files.read_text(encoding="utf-8").splitlines() if line.strip()]
        return unrecorded(changed, read_ratchet(ratchet.read_text(encoding="utf-8")), read)
    except (OSError, ValueError) as exc:
        return [f"not checked, {type(exc).__name__}: {exc}; firmware-unit's fw_coverage.py --check is the verdict"]


def report(refusals: Sequence[str], modules: Sequence[str], warnings: Sequence[str]) -> int:
    """Print both halves' annotations and the summary; the exit status is the refusals' alone."""
    for warning in warnings:
        print(annotation("warning", COVERAGE_TITLE, warning))
    for module in modules:
        print(annotation("warning", BOUNDARY_TITLE, module))
    for refusal in refusals:
        print(annotation("error", BOUNDARY_TITLE, refusal))
    print(f"ci_pregate: {len(refusals)} refusal(s), {len(modules)} unlisted module warning(s), "
          f"{len(warnings)} coverage warning(s); {'FAIL' if refusals else 'PASS'}")
    return 1 if refusals else 0


def boundary_arms() -> list[tuple[str, bool]]:
    """Planted builders: the pre-gate refuses an unlisted program by name, and nothing a list or the scope
    accounts for; held refuses the same program with the same reason. It warns of an unlisted module by name, which
    held refuses when the capture holds no compile of it. Each arm judges only what its plant adds to the checkout's
    own refusals and warnings, so the arms hold on a head the real check refuses."""
    names = BUILDER_NAMES[0]
    module = f"# builds {names}\n"
    program = module + "if __name__ == \"__main__\":\n    pass\n"
    planted = ROOT / "sw/builder/pregate_planted_builder.py"
    without = Scope(frozenset({"verilator"}))
    outside = {ROOT / name: program for name in OUTSIDE}
    part_of = {ROOT / name: program for name in PART_OF}
    names_listed = (*MODULES, *OUTSIDE, *PART_OF, *SUITES)
    listed = unlisted_modules(without, {ROOT / name: module for name in names_listed})

    def added(scope: Scope, plant: dict[Path, str],
              found: Callable[..., list[str]] = unlisted_programs) -> list[str]:
        """The refusals, or the warnings, the plant adds to the checkout's own under this scope."""
        before = found(scope)
        return [reason for reason in found(scope, plant) if reason not in before]

    def held_says(text: str) -> str:
        """What held refuses an empty capture with, given this text as the planted file."""
        try:
            held(Capture((), (), (), ()), without, {planted: text})
        except Refusal as exc:
            return str(exc)
        return ""

    refused = added(without, {planted: program})
    warned = added(without, {planted: module}, unlisted_modules)
    return [
        ("an unlisted program that names the firmware's tree is refused by name",
         len(refused) == 1 and refused[0].startswith("sw/builder/pregate_planted_builder.py ")),
        ("held refuses that program with the same reason", bool(refused) and refused[0] in held_says(program)),
        ("the same file with no __main__ block is no program, left to the capture",
         not added(without, {planted: module})),
        ("that module is warned of by name, and held refuses it when the capture holds no compile of it",
         len(warned) == 1 and warned[0].startswith("sw/builder/pregate_planted_builder.py ")
         and "sw/builder/pregate_planted_builder.py names the firmware's tree, compiled nothing" in held_says(module)),
        ("a program is refused and not warned of", not added(without, {planted: program}, unlisted_modules)),
        ("no module a list names is warned of",
         not [reason for reason in listed if reason.startswith(tuple(f"{name} " for name in names_listed))]),
        ("no program OUTSIDE names is refused", not added(without, outside)),
        ("no program PART_OF names is refused, with its builder left out or held",
         not added(without, part_of) and not added(Scope(), part_of)),
        ("a run that judges only the Verilator builders refuses none",
         not unlisted_programs(Scope(only="verilator"), {planted: program})),
    ]


def flag_arms() -> list[tuple[str, bool]]:
    """Planted firmware builders: flags of a module's own are refused by name, the shared tuples and prose are not.
    Each arm judges only what its plant adds to the checkout's own refusals."""
    tests = ROOT / "sw/firmware/ctrl/test"
    planted, stated = tests / "pregate_planted_builder.py", tests / "ctrl_image.py"
    before = rv32_flag_reasons()

    def added(path: Path, text: str) -> list[str]:
        """The refusals this text adds."""
        return [reason for reason in rv32_flag_reasons({path: text}) if reason not in before]

    own = added(planted, 'FLAGS = ["-march=rv32i", "-mabi=ilp32", "-Os", "-ffreestanding", "-fno-pie"]\n')
    more = added(stated, stated.read_text(encoding="utf-8") + 'MORE = ("-march=rv32i",)\n')
    return [
        ("a firmware builder that spells its own RV32 flags is refused by name and line (#723)",
         len(own) == 1 and own[0].startswith("sw/firmware/ctrl/test/pregate_planted_builder.py spells 4 ")
         and "(lines 1, 1, 1, 1)" in own[0]),
        ("one more flag in a module with stated ones is refused",
         len(more) == 1 and more[0].startswith("sw/firmware/ctrl/test/ctrl_image.py spells 5 ")),
        ("the shared flags, and a flag named in prose, are not refused",
         not added(planted, '"""Built with -fno-stack-protector."""\nfrom ctrl_build import RV32_CODE_FLAGS\n')),
    ]


def coverage_arms() -> list[tuple[str, bool]]:
    """Planted changes against a planted ratchet: headers, sources, deletions and paths the ratchet never measures;
    then the inputs a lawful or a broken change can bring, none of which may fail the step."""
    ctrl = "sw/firmware/ctrl/"
    recorded = {ctrl + "srp/srp_mbx.c", ctrl + "mbx/mbx_wire.h", ctrl + "plat/getters.h"}
    texts = {
        ctrl + "srp/srp_mbx.h": "#define N 4u\nstatic inline bool asking(const struct s *i, unsigned n)\n"
                                "{\n    return i->present[n];\n}\n",
        ctrl + "srp/srp_kept.h": "// keep (a) { b }\n#ifndef K\n#define K(n) { (n) }\n#endif\nstruct k { int a; };\n"
                                 "/* f(void) { } */\nbool srp_init(struct k *m);\n",
        ctrl + "plat/new_port.c": "int f(void) { return 0; }\n",
        ctrl + "plat/getters.h": "#define GETTER(name, shift) \\\n"
                                 "\tstatic inline int name(int w) { return w >> (shift); }\nGETTER(low, 0)\n",
        ctrl + "srp/srp_mbx.c": "int g(void) { return 1; }\n",
        ctrl + "test/fixture.c": "int h(void) { return 2; }\n",
        ctrl + "host/model.h": "static inline int m(void) { return 3; }\n",
        ctrl + "test/srp_mbx.cpp": "int t() { return 4; }\n",
        "sw/litex/outside.c": "int o(void) { return 5; }\n",
    }

    def warned(*changed: str) -> list[str]:
        """The warnings for these changed paths, read from the planted texts."""
        return unrecorded(changed, recorded, texts.get)

    def unjudged(changed: bytes | None, ratchet: bytes) -> bool:
        """Whether planted input files that cannot be judged (None: no list) give one warning that says so."""
        with tempfile.TemporaryDirectory(prefix="ci-pregate.") as tmp:
            paths, rows = Path(tmp) / "changed-files", Path(tmp) / "coverage.ratchet"
            rows.write_bytes(ratchet)
            if changed is not None:
                paths.write_bytes(changed)
            found = coverage_warnings(paths, rows, texts.get)
        return len(found) == 1 and found[0].startswith("not checked, ")

    with contextlib.redirect_stdout(io.StringIO()):
        statuses = report([], ["a module"], ["a warning"]), report(["a refusal"], [], [])
    return [
        ("a header that gains a function the ratchet does not record warns", len(warned(ctrl + "srp/srp_mbx.h")) == 1),
        ("a header changed only in comments, macros and declarations does not", not warned(ctrl + "srp/srp_kept.h")),
        ("a recorded header whose functions all come from a macro does not", not warned(ctrl + "plat/getters.h")),
        ("a new C source the ratchet does not record warns", len(warned(ctrl + "plat/new_port.c")) == 1),
        ("a recorded C source changed does not", not warned(ctrl + "srp/srp_mbx.c")),
        ("a recorded file the change deleted warns, an unrecorded one does not",
         len(warned(ctrl + "mbx/mbx_wire.h")) == 1 and not warned(ctrl + "mbx/gone.h")),
        ("a checkout that holds no recorded file gives one warning for each",
         len(unrecorded(recorded, recorded, {}.get)) == len(recorded)),
        ("tests, host models, C++ and sources outside the measured roots never warn",
         not warned(ctrl + "test/fixture.c", ctrl + "host/model.h", ctrl + "test/srp_mbx.cpp",
                    "sw/litex/outside.c")),
        ("a ratchet row or a changed-file list that cannot be read is a warning",
         unjudged(b"a.c\n", b"a.c  lines 1/1\n") and unjudged(None, b"") and unjudged(b"\xff\n", b"")),
        ("warnings leave the exit status 0, a refused program makes it 1", statuses == (0, 1)),
    ]


def checkout_reads(run: Callable[[], list[tuple[str, bool]]]) -> tuple[list[tuple[str, bool]], list[str]]:
    """The arms `run` returns, and every file of the checkout that running it opened."""
    opened: list[str] = []
    watching = True
    planted = Path(tempfile.gettempdir()).absolute()

    def hook(event: str, args: tuple) -> None:
        """Note an opened path under the checkout, outside the directory the planted files are made in."""
        if watching and event == "open" and isinstance(args[0], (str, Path)):
            path = Path(args[0]).absolute()
            if path.is_relative_to(ROOT) and not (planted.is_relative_to(ROOT) and path.is_relative_to(planted)):
                opened.append(str(path.relative_to(ROOT)))

    sys.addaudithook(hook)
    try:
        return run(), opened
    finally:
        watching = False


def selftest() -> int:
    """Run every planted arm; exit 1 on any that misbehaves."""
    coverage, opened = checkout_reads(coverage_arms)
    arms = [*boundary_arms(), *flag_arms(), *coverage,
            ("the coverage arms open no file of the checkout, so no lawful header or ratchet fails them", not opened)]
    for name, ok in arms:
        print(f"  [{'ok' if ok else 'FAIL'}] {name}")
    bad = sum(1 for _, ok in arms if not ok)
    print(f"ci_pregate selftest: {len(arms) - bad}/{len(arms)} arms: {'PASS' if bad == 0 else 'FAIL'}")
    return 1 if bad else 0


def main(argv: Sequence[str] | None = None) -> int:
    """Refuse unlisted programs and warn about the coverage ratchet for one changed-file list."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--selftest", action="store_true", help="the planted arms")
    mode.add_argument("--changed-files", type=Path, help="the changed paths, one per line (the changes job's list)")
    ap.add_argument("--without", action="append", choices=sorted(NEEDS), default=[],
                    help="leave out the builders that need this, as the firmware-boundary job does")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    try:
        scope = Scope(frozenset(args.without))
        refusals, modules = [*unlisted_programs(scope), *rv32_flag_reasons()], unlisted_modules(scope)
    except (OSError, Refusal) as exc:
        print(f"UNCHECKED: {exc}")
        return 2
    return report(refusals, modules, coverage_warnings(args.changed_files))


if __name__ == "__main__":
    sys.exit(main())
