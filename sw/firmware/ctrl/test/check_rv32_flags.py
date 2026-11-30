#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Hold every RV32 compile in this directory to ctrl_build's flags, or to a stated reason (#723).

ctrl_image_runtime.py once built the runtime with flags of its own and without -fno-stack-protector.
The pinned SDK enables the stack protector by default, so __umoddi3 needed __stack_chk_guard and an
image that called it did not link. Nothing noticed, because nothing compared a builder's flags with
ctrl_build.RV32_FLAGS. The gate reads each module's source and runs nothing. It has three rules.

COMPILE. A list or tuple display holding the literal "-c" is a compile command. Outside a scope
COMPILES names, it takes one of ctrl_build's flag tuples (FLAG_SOURCES) as a starred bare name the
module imports from ctrl_build, so the tuple reaches the compiler whole. A derived list (filtered, a
comprehension, a variable), a list from another module, or no tuple at all is a finding. A FLAG_SOURCES
name bound anywhere but ctrl_build.py is a finding too, since the starred name would then not be
ctrl_build's tuple.

FLAGS. A string literal that is a code-generation flag (-m..., -f..., -O...; an f-string's leading
part counts) may appear outside ctrl_build.py only in a scope STATED names, and only the exact flags
it states, with the reason. So a builder that adds its own target, optimisation or code model fails,
and so does a stated scope whose flags change. A scope is a function or class, or a module-level
assignment.

SPLIT. In ctrl_build.py, RV32_FLAGS starts with *RV32_CODE_FLAGS and adds no code-generation flag
but POLICY_CODEGEN, so what the runtime takes (RV32_CODE_FLAGS) is all of the firmware's code generation.

A COMPILES or STATED entry whose scope no longer holds what it states is stale and fails, so the
tables stay exact. The limit: a flag assembled at run time from parts no literal spells, or a compile
command inside a stated scope, is the reviewed reason's to answer for, not the gate's.

Input: every *.py beside this file but itself. Output: one line per finding, then a verdict line.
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
from collections.abc import Iterator
from pathlib import Path

HERE = Path(__file__).resolve().parent
#: The flags' one source, which spells them by definition.
SOURCE = "ctrl_build.py"
#: ctrl_build's flag tuples. An RV32 compile here stars one of them by name.
FLAG_SOURCES = ("RV32_CODE_FLAGS", "RV32_FLAGS", "SPLIT_RV32_FLAGS")
#: A code-generation flag: the target (-m...), code generation (-f...) or optimisation (-O...).
FLAG = re.compile(r"-(?:[mf][a-z0-9][\w=.,+-]*|O[0-9sgz]?)")
#: What RV32_FLAGS may add to RV32_CODE_FLAGS that FLAG matches: a stack report written beside each
#: object, which generates no code.
POLICY_CODEGEN = ("-fstack-usage",)

#: (module, scope) -> why that scope's compile commands take no ctrl_build tuple by name.
COMPILES = {
    ("aecp_wire.py", "build"): "compiles the AECP wire harness for the host with the host gcc",
    ("ctrl_arms.py", "arm_lwsrp"): "compiles lwSRP for the host with its own CMakeLists flags",
    ("ctrl_build.py", "git"): "passes git a -c configuration setting; compiles nothing",
    ("ctrl_capture.py", "script_of"): "names Python's -c option in a recorded argv; compiles nothing",
    ("ctrl_image.py", "compile_all"):
        "pairs each source with its own gate's tuple: ctrl_build.RV32_FLAGS, the store's nvm_rv32.RV32_FLAGS, "
        "RV32_FLAGS plus the stand-ins' loop flag, and the target alone for image_start.S",
    ("ctrl_image_selftest.py", "rv32_object"):
        "compiles with the flags its arm passes, RV32_FLAGS by default; arms pass a foreign ISA's to plant a refusal",
    ("ctrl_image_selftest.py", "bad_library"):
        "plants a library built for a foreign target, which the image audit must refuse",
    ("ctrl_pin.py", "proof_run"): "runs Python's -c on the pin proof; compiles nothing",
    ("ctrl_plat_image.py", "member_sizes"):
        "compiles with ctrl_srp_image.layout_flags('split'), the split image's, less the placeholder the map replaces",
    ("ctrl_plat_image.py", "compile_all"):
        "compiles with ctrl_srp_image.layout_flags('split'), the split image's, less the placeholder the map replaces",
    ("ctrl_srp_image.py", "link"): "assembles the split reset entry for the layout's ISA: no C is compiled",
    ("ctrl_srp_image.py", "main"):
        "compiles with layout_flags(layout): SPLIT_RV32_FLAGS or RV32_FLAGS by the layout's ISA, then the image's "
        "sections",
}

#: (module, scope) -> (the code-generation flags it spells, space-separated, and why it differs from ctrl_build).
STATED = {
    ("aecp_wire.py", "build"): ("-O2", "a host build of the AECP wire harness"),
    ("ctrl_arms.py", "arm_lwsrp"): ("-O2", "a host build of lwSRP, with its CMakeLists flags"),
    ("ctrl_capture.py", "recorder"): ("-O2", "a host build of the capture's recorder"),
    ("ctrl_image.py", "IMAGE_FLAGS"):
        ("-fdata-sections -ffunction-sections -fno-pic -fno-pie",
         "the image's section and position flags, added to each source's own tuple"),
    ("ctrl_image.py", "LINK_FLAGS"):
        ("-mabi=ilp32 -march=rv32i",
         "links the image: the target picks the ABI's libraries, and a link generates no code"),
    ("ctrl_image.py", "compile_all"):
        ("-fno-tree-loop-distribute-patterns -mabi=ilp32 -march=rv32i",
         "keeps the stand-ins' loops loops (never calls to themselves), and assembles image_start.S with the "
         "target alone"),
    ("ctrl_image.py", "app_parts"): ("-fno-common", "places each tentative definition in its own symbol, to size it"),
    ("ctrl_image_runtime.py", "RUNTIME_FLAGS"):
        ("-fdata-sections -ffunction-sections -fno-builtin -fno-common -fno-pie",
         "the runtime's section, position and builtin flags, added to RV32_CODE_FLAGS"),
    ("ctrl_image_selftest.py", "ASM_FLAGS"):
        ("-mabi=ilp32 -march=rv32i", "assembles the self-test's start files with the target alone"),
    ("ctrl_image_selftest.py", "arith_cases"): ("-O2", "a host build of the arithmetic cases' reference"),
    ("ctrl_image_selftest.py", "probe_cases"):
        ("-mabi=ilp32 -march=rv32im", "plants an RV32IM object, the foreign ISA the image audit must refuse"),
    ("ctrl_image_selftest.py", "bad_library"):
        ("-Os -ffreestanding -mabi= -march=",
         "plants a library built for a foreign target, which the image audit must refuse"),
    ("ctrl_srp_image.py", "layout_flags"):
        ("-fdata-sections -ffunction-sections -fno-pie", "the split and flat images' section and position flags"),
    ("ctrl_srp_image.py", "link"):
        ("-mabi=ilp32 -march=", "assembles the split reset entry and links for the layout's ISA (SPLIT_ISA or rv32i)"),
    ("maap_differential.py", "differential"): ("-O1", "a host build of the MAAP differential"),
    ("plat_arms.py", "arm_platboot"): ("-O2", "a host build of the platform boot arm"),
    ("plat_arms.py", "arm_platsinks"): ("-O2", "a host build of the platform sinks arm"),
}


def scoped(tree: ast.Module) -> Iterator[tuple[str, ast.AST]]:
    """Every node under `tree` with its innermost scope: a function or class, or a module-level assignment."""

    def visit(node: ast.AST, scope: str) -> Iterator[tuple[str, ast.AST]]:
        """Each child of `node`, then its descendants, named by the innermost scope holding it."""
        for child in ast.iter_child_nodes(node):
            inner = scope
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inner = child.name if not scope else scope + "." + child.name
            elif not scope and isinstance(child, ast.Assign) and isinstance(child.targets[0], ast.Name):
                inner = child.targets[0].id
            yield scope or "<module>", child
            yield from visit(child, inner)

    yield from visit(tree, "")


def flag_literals(tree: ast.Module) -> dict[str, tuple[int, set[str]]]:
    """Each scope that spells a code-generation flag: the line of its first one, and the flags."""
    found: dict[str, tuple[int, set[str]]] = {}
    inner_parts = {id(part) for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) for part in node.values[1:]}
    for scope, node in scoped(tree):
        if (isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in inner_parts
                and FLAG.fullmatch(node.value)):
            found.setdefault(scope, (node.lineno, set()))[1].add(node.value)
    return found


def imported_sources(tree: ast.Module) -> set[str]:
    """The FLAG_SOURCES names the module imports from ctrl_build."""
    return {alias.asname or alias.name for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module == "ctrl_build"
            for alias in node.names if alias.name in FLAG_SOURCES and (alias.asname or alias.name) == alias.name}


def compile_findings(name: str, tree: ast.Module) -> tuple[list[str], set[str]]:
    """The module's compile commands that take no ctrl_build tuple by name, and the scopes holding compiles."""
    result, scopes = [], set()
    own = set(FLAG_SOURCES) if name == SOURCE else imported_sources(tree)
    for scope, node in scoped(tree):
        if not (isinstance(node, (ast.List, ast.Tuple))
                and any(isinstance(e, ast.Constant) and e.value == "-c" for e in node.elts)):
            continue
        scopes.add(scope)
        if (name, scope) in COMPILES:
            continue
        if not any(isinstance(e, ast.Starred) and isinstance(e.value, ast.Name) and e.value.id in own
                   for e in node.elts):
            result.append(f"COMPILE: {name}:{node.lineno} ({scope}) compiles with flags that are not one of "
                          f"ctrl_build's {', '.join(FLAG_SOURCES)} taken whole by name; star one, or state why in "
                          "COMPILES")
    if name != SOURCE:
        for node in ast.walk(tree):
            bound = (node.id if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load)
                     else node.arg if isinstance(node, ast.arg) else None)
            if bound in FLAG_SOURCES:
                result.append(f"REBOUND: {name}:{node.lineno} binds {bound}, so a compile starring it does not take "
                              "ctrl_build's tuple")
    return result, scopes


def split_findings(text: str) -> list[str]:
    """RV32_FLAGS in ctrl_build.py is RV32_CODE_FLAGS and flags that generate no code."""
    for node in ast.parse(text).body:
        if isinstance(node, ast.Assign) and [ast.unparse(t) for t in node.targets] == ["RV32_FLAGS"]:
            elts = node.value.elts if isinstance(node.value, ast.Tuple) else []
            head = elts[:1] and ast.unparse(elts[0])
            if head != "*RV32_CODE_FLAGS":
                return [f"SPLIT: {SOURCE}:{node.lineno} RV32_FLAGS does not start with *RV32_CODE_FLAGS"]
            extra = [e.value for e in elts[1:] if isinstance(e, ast.Constant) and isinstance(e.value, str)
                     and FLAG.fullmatch(e.value) and e.value not in POLICY_CODEGEN]
            return [f"SPLIT: {SOURCE}:{node.lineno} RV32_FLAGS adds code-generation flag(s) {extra} outside "
                    "RV32_CODE_FLAGS, which the runtime does not take"] if extra else []
    return [f"SPLIT: {SOURCE} defines no RV32_FLAGS"]


def findings(texts: dict[str, str], compiles: dict[tuple[str, str], str],
             stated: dict[tuple[str, str], tuple[str, str]]) -> list[str]:
    """Every compile and flag literal that differs from ctrl_build without a stated reason, and every stale reason."""
    result: list[str] = []
    compile_seen, flag_seen = set(), {}
    for name, text in sorted(texts.items()):
        tree = ast.parse(text)
        found, scopes = compile_findings(name, tree)
        result += found
        compile_seen |= {(name, scope) for scope in scopes}
        if name == SOURCE:
            result += split_findings(text)
            continue
        for scope, (line, flags) in flag_literals(tree).items():
            flag_seen[(name, scope)] = flags
            if (name, scope) not in stated:
                result.append(f"UNSTATED: {name}:{line} ({scope}) spells code-generation flag(s) {sorted(flags)}; "
                              "take them from ctrl_build, or state why in STATED")
            elif flags != set(stated[(name, scope)][0].split()):
                result.append(f"DIFFERS: {name}:{line} ({scope}) spells {sorted(flags)}, "
                              f"but STATED gives {stated[(name, scope)][0]!r}")
    result += [f"STALE: COMPILES names {name} ({scope}), which holds no compile command any more"
               for name, scope in sorted(set(compiles) - compile_seen)]
    result += [f"STALE: STATED names {name} ({scope}), which spells no code-generation flag any more"
               for name, scope in sorted(set(stated) - set(flag_seen))]
    return result


def checkout() -> dict[str, str]:
    """The text of every module of this directory but this gate, whose tables spell flags, by file name."""
    return {path.name: path.read_text() for path in sorted(HERE.glob("*.py")) if path.name != Path(__file__).name}


def planted(tree: dict[str, str], name: str, old: str, new: str) -> dict[str, str]:
    """`tree` with one exact text of module `name` replaced, refusing a plant whose target is gone."""
    if old not in tree[name]:
        raise SystemExit(f"selftest: the plant target {old!r} is not in {name}")
    return {**tree, name: tree[name].replace(old, new, 1)}


def selftest() -> int:
    """Each finding is reported for its planted defect, and the checkout is clean."""
    tree = checkout()
    builder = 'import subprocess\nfrom ctrl_build import RV32_FLAGS\n\n'
    runtime_source = "*RV32_CODE_FLAGS, *RUNTIME_FLAGS"
    plants = {
        "a builder compiling with its own flags, naming no target":
            ({**tree, "plant.py": 'def build(cc, src):\n    return [cc, "-Os", "-c", src]\n'},
             ["COMPILE: plant.py:2 (build)", "UNSTATED: plant.py:2 (build)"]),
        "a builder taking RV32_FLAGS filtered":
            ({**tree, "plant.py": builder + 'FLAGS = [f for f in RV32_FLAGS if not f.startswith("-fno-")]\n\n\n'
                                            'def build(cc, src):\n    subprocess.run([cc, *FLAGS, "-c", src])\n'},
             ["COMPILE: plant.py:8 (build)"]),
        "a builder adding a code model, relaxation and optimisation to RV32_FLAGS":
            ({**tree, "plant.py": builder + 'FLAGS = [*RV32_FLAGS, "-mcmodel=medany", "-mno-relax", "-O3"]\n\n\n'
                                            'def build(cc, src):\n    subprocess.run([cc, *FLAGS, "-c", src])\n'},
             ["UNSTATED: plant.py:4 (FLAGS)", "COMPILE: plant.py:8 (build)"]),
        "the runtime dropping the stack-protector flag through a comprehension":
            (planted(tree, "ctrl_image_runtime.py", runtime_source,
                     '*(f for f in RV32_CODE_FLAGS if "stack" not in f), *RUNTIME_FLAGS'),
             ["COMPILE: ctrl_image_runtime.py:"]),
        "the runtime's own flags gaining an optimisation level":
            (planted(tree, "ctrl_image_runtime.py", '"-fno-builtin",', '"-fno-builtin", "-O3",'),
             ["DIFFERS: ctrl_image_runtime.py:"]),
        "a builder rebinding RV32_FLAGS":
            ({**tree, "plant.py": builder + 'RV32_FLAGS = tuple(f for f in RV32_FLAGS if "stack" not in f)\n'
                                            'COMMAND = ["cc", *RV32_FLAGS, "-c"]\n'},
             ["REBOUND: plant.py:4 binds RV32_FLAGS"]),
        "a builder taking an RV32_FLAGS from another module":
            ({**tree, "plant.py": 'from plant_flags import RV32_FLAGS\nCOMMAND = ["cc", *RV32_FLAGS, "-c"]\n'},
             ["COMPILE: plant.py:2 (COMMAND)"]),
        "ctrl_build adding a code-generation flag outside RV32_CODE_FLAGS":
            (planted(tree, SOURCE, '"-DCTRL_MBX_BASE=0x80000000u")', '"-DCTRL_MBX_BASE=0x80000000u", "-mno-relax")'),
             ["SPLIT: ctrl_build.py:"]),
        "ctrl_build deriving RV32_FLAGS from no RV32_CODE_FLAGS":
            (planted(tree, SOURCE, "RV32_FLAGS = (*RV32_CODE_FLAGS,", 'RV32_FLAGS = ("-Os",'),
             ["SPLIT: ctrl_build.py:"]),
        "a module-level stack-protector flag":
            ({**tree, "plant.py": 'FLAGS = ("-fstack-protector-strong",)\n'}, ["UNSTATED: plant.py:1 (FLAGS)"]),
        "an f-string target flag in a method":
            ({**tree, "plant.py": 'class B:\n    def cc(self, isa):\n        return [f"-march={isa}"]\n'},
             ["UNSTATED: plant.py:3 (B.cc)"]),
        "a stated scope that lost its flags":
            (planted(tree, "ctrl_image.py", '"-march=rv32i", "-mabi=ilp32", "-nostdlib"', '"-nostdlib"'),
             ["STALE: STATED names ctrl_image.py (LINK_FLAGS)"]),
        "a stated compile scope that compiles nothing any more":
            (planted(tree, "ctrl_pin.py", '"-B", "-c", PROOF_RUN', '"-B", PROOF_RUN'),
             ["STALE: COMPILES names ctrl_pin.py (proof_run)"]),
    }
    failed = 0
    clean = findings(tree, COMPILES, STATED)
    if clean:
        failed += 1
        print(f"[FAIL] the checkout is not clean: {clean}")
    for what, (texts, expected) in plants.items():
        got = findings(texts, COMPILES, STATED)
        missing = [want for want in expected if not any(line.startswith(want) for line in got)]
        if missing:
            failed += 1
            print(f"[FAIL] {what}: expected {missing}, got {got}")
        else:
            print(f"[PASS] {what}: {', '.join(expected)}")
    not_flags = {"prose naming a flag mid-sentence": 'NOTE = "built with -fno-stack-protector"\n',
                 "an f-string's inner part": 'NAME = f"take-{n}-frames-after"\n'}
    for what, text in not_flags.items():
        if any("plant.py" in line for line in findings({**tree, "plant.py": text}, COMPILES, STATED)):
            failed += 1
            print(f"[FAIL] {what} was read as a flag")
        else:
            print(f"[PASS] {what} is not a flag")
    print(f"selftest: {failed} arm(s) failed")
    return 1 if failed else 0


def main() -> int:
    """Run the gate, or its self-test."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--selftest", action="store_true", help="plant each finding and require it")
    args = parser.parse_args()
    if args.selftest:
        return selftest()
    texts = checkout()
    result = findings(texts, COMPILES, STATED)
    for line in result:
        print(line)
    print(f"check_rv32_flags: {len(result)} finding(s) over {len(texts)} modules")
    return 1 if result else 0


if __name__ == "__main__":
    sys.exit(main())
