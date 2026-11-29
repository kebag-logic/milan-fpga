#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Hold the RV32 builders in this directory to ctrl_build.RV32_FLAGS, their one source of target flags (#723).

A builder that spells its own RV32 target or stack-protector flag, instead of taking
ctrl_build.RV32_FLAGS or SPLIT_RV32_FLAGS (derived from it), can drop one without anything noticing.
ctrl_image_runtime.py did: it built the runtime without -fno-stack-protector, and the pinned SDK
enables the stack protector by default, so __umoddi3 needed __stack_chk_guard and an image that
called it did not link.

The gate reads each module's source and runs nothing. A string literal that starts an RV32 target
flag (-march=, -mabi=) or a stack-protector flag (-fstack-protector..., -fno-stack-protector) may
appear outside ctrl_build.py only inside a scope REASONS names, with the reason that scope differs.
A scope is a function or class, or a module-level assignment. A REASONS entry whose scope no longer
holds such a literal is stale and fails too, so the table stays exact.

Input: every *.py beside this file. Output: one line per finding, then a verdict line.
Exit 0 when clean, 1 on a finding.

Usage:
    python3 sw/firmware/ctrl/test/check_rv32_flags.py             # the gate
    python3 sw/firmware/ctrl/test/check_rv32_flags.py --selftest  # plants each finding, requires it
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
#: The flags' one source, which spells them by definition.
SOURCE = "ctrl_build.py"
#: The start of a target or stack-protector flag. An f-string's literal part ("-march=") counts.
FLAG = re.compile(r"-(?:march=|mabi=|f(?:no-)?stack-protector)")
#: (module, scope) -> why that scope spells its own target flags.
REASONS = {
    ("ctrl_image.py", "LINK_FLAGS"):
        "links the image: the target picks the ABI's libraries, and a link generates no code",
    ("ctrl_image.py", "compile_all"):
        "assembles image_start.S with the target alone: assembly takes no C code-generation flag",
    ("ctrl_image_selftest.py", "ASM_FLAGS"):
        "assembles the self-test's start files with the target alone",
    ("ctrl_image_selftest.py", "probe_cases"):
        "plants an RV32IM object, the foreign ISA the image audit must refuse",
    ("ctrl_image_selftest.py", "bad_library"):
        "plants a library built for a foreign target, which the image audit must refuse",
    ("ctrl_srp_image.py", "link"):
        "assembles the split reset entry and links for the layout's ISA (SPLIT_ISA or rv32i): no C is compiled",
}


def flag_scopes(text: str) -> dict[str, int]:
    """Each scope of a module that holds a flag literal, with the line of its first one."""
    found: dict[str, int] = {}

    def visit(node: ast.AST, scope: str) -> None:
        """Record the flag literals under `node`, naming each by its innermost scope."""
        for child in ast.iter_child_nodes(node):
            inner = scope
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inner = child.name if not scope else scope + "." + child.name
            elif not scope and isinstance(child, ast.Assign) and isinstance(child.targets[0], ast.Name):
                inner = child.targets[0].id
            if isinstance(child, ast.Constant) and isinstance(child.value, str) and FLAG.match(child.value):
                found.setdefault(scope or "<module>", child.lineno)
            visit(child, inner)

    visit(ast.parse(text), "")
    return found


def findings(texts: dict[str, str], reasons: dict[tuple[str, str], str]) -> list[str]:
    """Every flag literal outside SOURCE without a stated reason, and every reason with no literal left."""
    result = []
    seen = set()
    for name, text in sorted(texts.items()):
        if name == SOURCE:
            continue
        for scope, line in flag_scopes(text).items():
            seen.add((name, scope))
            if (name, scope) not in reasons:
                result.append(f"UNSTATED: {name}:{line} ({scope}) spells an RV32 target or stack-protector flag; "
                              "take it from ctrl_build.RV32_FLAGS, or state why in REASONS")
    for name, scope in sorted(set(reasons) - seen):
        result.append(f"STALE: REASONS names {name} ({scope}), which spells no such flag any more")
    return result


def checkout() -> dict[str, str]:
    """The text of every module of this directory, by file name."""
    return {path.name: path.read_text() for path in sorted(HERE.glob("*.py"))}


def selftest() -> int:
    """Each finding is reported for its planted defect, and the checkout is clean."""
    tree = checkout()
    plants = {
        "a builder spelling its own target flags":
            ({**tree, "plant.py": 'def build():\n    return ["-march=rv32i", "-mabi=ilp32", "-Os"]\n'},
             "UNSTATED: plant.py:2 (build)"),
        "a module-level stack-protector flag":
            ({**tree, "plant.py": 'FLAGS = ("-fstack-protector-strong",)\n'}, "UNSTATED: plant.py:1 (FLAGS)"),
        "an f-string target flag in a method":
            ({**tree, "plant.py": 'class B:\n    def cc(self, isa):\n        return [f"-march={isa}"]\n'},
             "UNSTATED: plant.py:3 (B.cc)"),
        "a stated scope that lost its flags":
            ({**tree, "ctrl_image.py": tree["ctrl_image.py"].replace('"-march=rv32i", "-mabi=ilp32", "-nostdlib"',
                                                                     '"-nostdlib"')},
             "STALE: REASONS names ctrl_image.py (LINK_FLAGS)"),
    }
    failed = 0
    clean = findings(tree, REASONS)
    if clean:
        failed += 1
        print(f"[FAIL] the checkout is not clean: {clean}")
    for what, (texts, expected) in plants.items():
        got = findings(texts, REASONS)
        if any(line.startswith(expected) for line in got):
            print(f"[PASS] {what}: {expected}")
        else:
            failed += 1
            print(f"[FAIL] {what}: expected {expected!r}, got {got}")
    prose = {**tree, "plant.py": 'NOTE = "built with -fno-stack-protector"\n'}
    if any("plant.py" in line for line in findings(prose, REASONS)):
        failed += 1
        print("[FAIL] prose naming a flag mid-sentence was read as a flag")
    else:
        print("[PASS] prose naming a flag mid-sentence is not a flag")
    print(f"selftest: {failed} arm(s) failed")
    return 1 if failed else 0


def main() -> int:
    """Run the gate, or its self-test."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--selftest", action="store_true", help="plant each finding and require it")
    args = parser.parse_args()
    if args.selftest:
        return selftest()
    result = findings(checkout(), REASONS)
    for line in result:
        print(line)
    print(f"check_rv32_flags: {len(result)} finding(s) over {len(checkout())} modules")
    return 1 if result else 0


if __name__ == "__main__":
    sys.exit(main())
