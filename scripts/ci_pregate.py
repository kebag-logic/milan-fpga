#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The fast pre-gate: two static checks rtl-fast's first job runs right after its checkout.

Two kinds of defect are visible in a change's text and were found only late
in a run: a new program that names the firmware's tree and that none of the
TSN stack boundary gate's lists name, which firmware-boundary refuses after
both firmware-boundary-capture legs, and a firmware source that gcov measures
but the coverage ratchet does not record, which firmware-unit's coverage step
refuses after the host suites run. This script reads the checkout in seconds,
in the `changes` job of .github/ci-templates/rtl-fast.yml. Every rtl-fast job
but bdd-conformance (seconds of BDD suites) and the fail-fast jobs needs that
job, so a refusal here fails the run before any of them starts.
Both later checks still run unchanged and remain the verdict on everything
else.

THE BOUNDARY'S PROGRAMS (a refusal, exit 1). ctrl_configs.unlisted_programs
is the part of ctrl_configs.held that needs no capture, with the same lists.
Run with the firmware-boundary job's scope (--without verilator), it refuses
exactly the programs that job would refuse for this reason.

THE COVERAGE RATCHET (warnings, exit 0). fw_coverage.unrecorded names each
changed firmware C source, or header that defines a function, that the
ratchet does not record, and each recorded one the change deleted. Only gcov
establishes what the host suites measure, so these never fail the run:
firmware-unit's `fw_coverage.py --check` stays the verdict, and nothing here
writes the ratchet. Each warning is a workflow annotation.

Usage:
    python3 scripts/ci_pregate.py --without verilator --changed-files FILE
    python3 scripts/ci_pregate.py --selftest

Exit 0 = no refusal (coverage warnings may be printed); 1 = a program refused, or a self-test arm failed;
2 = the checks could not run (an unreadable changed-file list, or a checkout git cannot list).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "sw/firmware/ctrl/test"), str(ROOT / "sw/firmware/gtest")]

from ctrl_build import Refusal  # noqa: E402
from ctrl_capture import Capture  # noqa: E402
from ctrl_configs import BUILDER_NAMES, NEEDS, OUTSIDE, PART_OF, Scope, held, unlisted_programs  # noqa: E402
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


def pregate(scope: Scope, changed: Sequence[str], read: Callable[[str], str | None] = checkout_text,
            planted: dict[Path, str] | None = None) -> tuple[list[str], list[str]]:
    """The refused programs and the coverage warnings for this checkout and change."""
    ratchet = read_ratchet(RATCHET.read_text(encoding="utf-8"))
    return unlisted_programs(scope, planted), unrecorded(changed, ratchet, read)


def boundary_arms() -> list[tuple[str, bool]]:
    """Planted builders: the pre-gate refuses an unlisted program by name, and nothing a list or the scope
    accounts for; held refuses the same program with the same reason. Each arm judges only what its plant adds to
    the checkout's own refusals, so the arms hold on a head the real check refuses."""
    names = BUILDER_NAMES[0]
    program = f"# builds {names}\nif __name__ == \"__main__\":\n    pass\n"
    planted = ROOT / "sw/builder/pregate_planted_builder.py"
    without = Scope(frozenset({"verilator"}))
    outside = next(name for name in sorted(OUTSIDE) if name.endswith(".py"))
    part_of = next(name for name, owner in sorted(PART_OF.items()) if owner.endswith("Makefile"))

    def added(scope: Scope, plant: dict[Path, str]) -> list[str]:
        """The refusals the plant adds to the checkout's own under this scope."""
        before = unlisted_programs(scope)
        return [reason for reason in unlisted_programs(scope, plant) if reason not in before]

    refused = added(without, {planted: program})
    try:
        held(Capture((), (), (), ()), without, {planted: program})
        said = ""
    except Refusal as exc:
        said = str(exc)
    return [
        ("an unlisted program that names the firmware's tree is refused by name",
         len(refused) == 1 and refused[0].startswith("sw/builder/pregate_planted_builder.py ")),
        ("held refuses that program with the same reason", bool(refused) and refused[0] in said),
        ("the same file with no __main__ block is no program, left to the capture",
         not added(without, {planted: f"# builds {names}\n"})),
        ("a program OUTSIDE names is not refused", not added(without, {ROOT / outside: program})),
        ("a program PART_OF names is not refused, with its builder left out or held",
         not added(without, {ROOT / part_of: program}) and not added(Scope(), {ROOT / part_of: program})),
        ("a run that judges only the Verilator builders refuses none",
         not unlisted_programs(Scope(only="verilator"), {planted: program})),
    ]


def coverage_arms() -> list[tuple[str, bool]]:
    """Planted changes against a two-file ratchet: the #1048 and #1052 header shapes, sources, deletions and paths
    the ratchet never measures; then every recorded header in the checkout defines a function."""
    ctrl = "sw/firmware/ctrl/"
    recorded = {ctrl + "srp/srp_mbx.c", ctrl + "mbx/mbx_wire.h"}
    texts = {
        ctrl + "srp/srp_mbx.h": "#define N 4u\nstatic inline bool asking(const struct s *i, unsigned n)\n"
                                "{\n    return i->present[n];\n}\n",
        ctrl + "srp/srp_kept.h": "// keep (a) { b }\n#ifndef K\n#define K(n) { (n) }\n#endif\nstruct k { int a; };\n"
                                 "/* f(void) { } */\nbool srp_init(struct k *m);\n",
        ctrl + "plat/new_port.c": "int f(void) { return 0; }\n",
        ctrl + "srp/srp_mbx.c": "int g(void) { return 1; }\n",
        ctrl + "test/fixture.c": "int h(void) { return 2; }\n",
        ctrl + "host/model.h": "static inline int m(void) { return 3; }\n",
        ctrl + "test/srp_mbx.cpp": "int t() { return 4; }\n",
        "sw/litex/outside.c": "int o(void) { return 5; }\n",
    }

    def warned(*changed: str) -> list[str]:
        """The warnings for these changed paths, read from the planted texts."""
        return unrecorded(changed, recorded, texts.get)

    live = read_ratchet(RATCHET.read_text(encoding="utf-8"))
    headers = [rel for rel in live if rel.endswith(".h") and (ROOT / rel).is_file()]
    return [
        ("a header that gains a function the ratchet does not record warns (#1048's shape)",
         len(warned(ctrl + "srp/srp_mbx.h")) == 1),
        ("a header changed only in comments, macros and declarations does not (#1052's shape)",
         not warned(ctrl + "srp/srp_kept.h")),
        ("a new C source the ratchet does not record warns", len(warned(ctrl + "plat/new_port.c")) == 1),
        ("a recorded C source changed does not", not warned(ctrl + "srp/srp_mbx.c")),
        ("a recorded file the change deleted warns, an unrecorded one does not",
         len(warned(ctrl + "mbx/mbx_wire.h")) == 1 and not warned(ctrl + "mbx/gone.h")),
        ("tests, host models, C++ and sources outside the measured roots never warn",
         not warned(ctrl + "test/fixture.c", ctrl + "host/model.h", ctrl + "test/srp_mbx.cpp",
                    "sw/litex/outside.c")),
        ("every header the live ratchet records, in this checkout, defines a function",
         bool(headers) and len(unrecorded(headers, set(), checkout_text)) == len(headers)),
    ]


def selftest() -> int:
    """Run every planted arm; exit 1 on any that misbehaves."""
    arms = boundary_arms() + coverage_arms()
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
        changed = [line.strip() for line in args.changed_files.read_text(encoding="utf-8").splitlines()
                   if line.strip()]
        refusals, warnings = pregate(Scope(frozenset(args.without)), changed)
    except (OSError, Refusal) as exc:
        print(f"UNCHECKED: {exc}")
        return 2
    for warning in warnings:
        print(annotation("warning", COVERAGE_TITLE, warning))
    for refusal in refusals:
        print(annotation("error", BOUNDARY_TITLE, refusal))
    print(f"ci_pregate: {len(changed)} changed path(s); {len(refusals)} unlisted program(s) refused, "
          f"{len(warnings)} coverage warning(s); {'FAIL' if refusals else 'PASS'}")
    return 1 if refusals else 0


if __name__ == "__main__":
    sys.exit(main())
