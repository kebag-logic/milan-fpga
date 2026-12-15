#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Hold every RV32 compile in this directory to ctrl_build's flags, or to a stated reason (#723).

ctrl_image_runtime.py once built the runtime with flags of its own and without -fno-stack-protector.
The pinned SDK enables the stack protector by default, so __umoddi3 needed __stack_chk_guard and an
image that called it did not link. Nothing noticed, because nothing compared a builder's flags with
ctrl_build.RV32_FLAGS. The gate reads each module's source and runs nothing.

A compile is a list or tuple display holding the literal "-c" or "-S". A FLAG is a flag that changes the
code a compile makes: the target (-m...), code generation (-f...), optimisation (-O...), an undefined
macro (-U...), a specs file (-specs=...) or a tuning parameter (--param). The rules:

WHERE. A "-c" or "-S" literal appears only as an element of a command display. One appended to a list or
held in a named constant is a finding, since no display then shows the compile's flags.

SOURCE. A command outside a scope COMPILES names stars one of ctrl_build's FLAG_SOURCES by bare name,
imported from ctrl_build. Every other starred part is code this gate reads: a call to a function of this
directory or of OUTSIDE (whose body the gate also reads), or a name the module binds from no module
outside the directory but OUTSIDE. A name imported from another module (ctrl_build's other names
included), a caller's parameter, a method's or builtin's result, a subscript or any other expression is a
finding.

REBOUND. A FLAG_SOURCES name bound anywhere but ctrl_build.py, by assignment, import, definition or an
attribute store, is a finding: a compile starring it would not take ctrl_build's tuple.

FLAGS. A FLAG in a string literal outside a docstring, alone or among several flags in one literal
(split later), appears only in a scope STATED names, with exactly the flags it states and the reason.
ctrl_build.py's own scopes are stated too, as the source. A scope is a function or class, or a
module-level assignment.

SPLIT. In ctrl_build.py, RV32_FLAGS starts with *RV32_CODE_FLAGS and adds no FLAG but POLICY_CODEGEN,
so what the runtime takes (RV32_CODE_FLAGS) is all of the firmware's code generation.

A COMPILES or STATED entry whose scope no longer holds what it states is stale and fails, so the tables
stay exact. The limits: -D macros select a source's configuration and are not held; a flag assembled at
run time from parts no literal spells is not seen; code outside this directory is read only as far as
OUTSIDE names it; and a compile inside a COMPILES scope is its reviewed reason's to answer for. A command
run through a shell is refused separately, by scripts/check_py_idiom.py.

Input: every *.py beside this file but itself, and OUTSIDE's functions. Output: one line per finding,
then a verdict line. Exit 0 when clean, 1 on a finding.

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
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
#: The flags' one source.
SOURCE = "ctrl_build.py"
STORE = "../../ctrl_nvm/test/nvm_rv32.py"
#: ctrl_build's flag tuples. An RV32 compile here stars one of them by name.
FLAG_SOURCES = ("RV32_CODE_FLAGS", "RV32_FLAGS", "SPLIT_RV32_FLAGS")
#: A flag that changes the code a compile makes.
FLAG = re.compile(r"-(?:[mf][\w=.,+-]+|O\w*|U\w*|specs=\S*)|--param\b\S*")
#: The literals that make a list display a compile command.
COMPILE_MARKS = ("-c", "-S")
#: What RV32_FLAGS may add to RV32_CODE_FLAGS that FLAG matches: a stack report written beside each
#: object, which generates no code.
POLICY_CODEGEN = ("-fstack-usage",)
#: Functions outside this directory an RV32 compile here may star or bind from, with the file the gate
#: reads each from and why it is there. Each must spell no FLAG.
OUTSIDE = {
    ("fw_rv32", "includes"): ("../../gtest/fw_rv32.py", "the pinned SDK's freestanding include directories"),
}

#: (module, scope) -> why that scope's compile commands take no ctrl_build tuple by name.
COMPILES = {
    ("aecp_wire.py", "build"): "compiles the AECP wire harness for the host with the host gcc",
    ("ctrl_arms.py", "arm_lwsrp"): "compiles lwSRP for the host with its own CMakeLists flags",
    ("ctrl_build.py", "git"): "passes git a -c configuration setting; compiles nothing",
    ("ctrl_image.py", "section_sizes"): "lists the image's sections with readelf -S; compiles nothing",
    ("ctrl_image.py", "symbol_sizes"): "lists sized symbols with nm -S; compiles nothing",
    ("ctrl_pin.py", "Clone.fresh"): "passes git a -c configuration setting; compiles nothing",
    ("ctrl_pin_env.py", "Scene.filtered"): "passes git a -c configuration setting; compiles nothing",
    ("ctrl_pin_env.py", "repository"): "passes git -c configuration settings; compiles nothing",
    ("ctrl_pin_store.py", "loose"): "passes git -c configuration settings; compiles nothing",
    ("ctrl_pin_store.py", "sparse_superproject"): "passes git -c configuration settings; compiles nothing",
    ("ctrl_plat_image.py", "main"): "lists the image's sized symbols with nm -S; compiles nothing",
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
    ("ctrl_arms.py", "arm_maap_debug"): ("-UNDEBUG", "a host debug build: its assertions are what it measures"),
    ("ctrl_arms.py", "reentry"): ("-UNDEBUG", "a host debug build: its reentry assertions are what it measures"),
    ("ctrl_build.py", "C_FLAGS"): ("-O2", "the host build's flags"),
    ("ctrl_build.py", "RV32_CODE_FLAGS"):
        ("-march=rv32i -mabi=ilp32 -ffreestanding -fno-stack-protector -Os", "the source: the RV32 code generation"),
    ("ctrl_build.py", "RV32_FLAGS"): ("-fstack-usage", "the source: the firmware's stack report (POLICY_CODEGEN)"),
    ("ctrl_build.py", "SPLIT_RV32_FLAGS"):
        ("-march= -march=rv32i", "the source: RV32_FLAGS with the split placement's ISA in place of rv32i"),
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
    ("srp_arms.py", "arm_srp"): ("-UNDEBUG", "a host debug build of the SRP arm, beside its release one"),
}


def unread(tree: ast.AST) -> set[int]:
    """The ids of the literals no rule reads alone: docstrings, and the parts of an f-string, which tokens()
    reads through the f-string itself."""
    found = {id(part) for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) for part in node.values}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                    and isinstance(first.value.value, str)):
                found.add(id(first.value))
    return found


def scoped(tree: ast.AST) -> Iterator[tuple[str, ast.AST]]:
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


def tokens(node: ast.AST, skip: set[int]) -> list[tuple[str, bool]]:
    """Each whitespace-separated word of a string literal, with whether it may be a flag.

    A word of a lone literal may be one, and so may each word of a literal made only of flags ("-O3 -mno-relax",
    split later); a word of prose may not. Of an f-string, only the leading literal part may start a flag."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip:
        words = node.value.split()
        return [(word, all(w.startswith("-") for w in words)) for word in words]
    if isinstance(node, ast.JoinedStr):
        parts = [part for part in node.values if isinstance(part, ast.Constant)]
        return [(word, part is node.values[0] and index == 0)
                for part in parts for index, word in enumerate(part.value.split())]
    return []


@dataclass
class Module:
    """One module's tree and what the rules need of it: its imports, its functions and each node's parent."""

    name: str
    tree: ast.Module
    siblings: set[str]
    names: dict[str, str] = field(default_factory=dict)
    modules: dict[str, str] = field(default_factory=dict)
    parents: dict[int, ast.AST] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Index the imports and the parent of every node."""
        for node in ast.walk(self.tree):
            for child in ast.iter_child_nodes(node):
                self.parents[id(child)] = node
            if isinstance(node, ast.ImportFrom) and node.module:
                self.names.update({alias.asname or alias.name: node.module for alias in node.names})
            elif isinstance(node, ast.Import):
                self.modules.update({alias.asname or alias.name: alias.name for alias in node.names})

    def enclosing(self, node: ast.AST) -> ast.AST:
        """The function holding `node`, or the module."""
        while id(node) in self.parents:
            node = self.parents[id(node)]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return node
        return self.tree

    def outside(self, expression: ast.AST) -> str | None:
        """The first name `expression` reads from a module outside this directory that OUTSIDE does not name."""
        for node in ast.walk(expression):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in self.modules:
                module = self.modules[node.value.id]
                if module not in self.siblings and (module, node.attr) not in OUTSIDE:
                    return f"{module}.{node.attr}"
            elif isinstance(node, ast.Name) and node.id in self.names:
                module = self.names[node.id]
                if module not in self.siblings and (module, node.id) not in OUTSIDE:
                    return f"{module}.{node.id}"
        return None

    def reads(self, call: ast.Call) -> bool:
        """Whether `call` is to a function this gate reads: one this module defines, one of a module of this
        directory, or one of OUTSIDE."""
        func = call.func
        if isinstance(func, ast.Name):
            defined = any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == func.id
                          for node in ast.walk(self.tree))
            return defined or self.names.get(func.id) in self.siblings
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id in self.modules:
            module = self.modules[func.value.id]
            return module in self.siblings or (module, func.attr) in OUTSIDE
        return False

    def bindings(self, name: str, scope: ast.AST) -> list[ast.AST]:
        """The values `name` is bound to in `scope`: assignments, augmented ones and loop iterables."""
        found: list[ast.AST] = []
        for node in ast.walk(scope):
            if isinstance(node, ast.Assign) and any(name in target_names(t) for t in node.targets):
                found.append(node.value)
            elif isinstance(node, ast.AugAssign) and name in target_names(node.target):
                found.append(node.value)
            elif isinstance(node, (ast.For, ast.comprehension)) and name in target_names(node.target):
                found.append(node.iter)
        return found


def target_names(target: ast.AST) -> set[str]:
    """The names an assignment target binds."""
    return {node.id for node in ast.walk(target) if isinstance(node, ast.Name)}


def starred_finding(module: Module, star: ast.Starred, scope: str) -> str | None:
    """Why a starred part of a held compile is not code this gate reads, or None."""
    value, where = star.value, f"{module.name}:{star.lineno} ({scope})"
    if isinstance(value, ast.Call):
        if module.reads(value):
            return None
        return f"FOREIGN: {where} stars {ast.unparse(value)}, a call to code this gate does not read"
    if not isinstance(value, ast.Name):
        return f"FOREIGN: {where} stars {ast.unparse(value)}, which is no name or call this gate reads"
    if value.id in module.names:
        return f"FOREIGN: {where} stars {value.id}, imported from {module.names[value.id]}"
    bound = module.bindings(value.id, module.enclosing(star)) or module.bindings(value.id, module.tree)
    if not bound:
        return f"FOREIGN: {where} stars {value.id}, which this module never binds (a parameter is its caller's)"
    for expression in bound:
        if outside := module.outside(expression):
            return f"FOREIGN: {where} stars {value.id}, bound from {outside}, outside this directory"
    return None


def compile_findings(module: Module, skip: set[int],
                     compiles: dict[tuple[str, str], str]) -> tuple[list[str], set[str]]:
    """WHERE and SOURCE over one module, and the scopes that hold a compile."""
    result, scopes = [], set()
    sources = set(FLAG_SOURCES) if module.name == SOURCE else {
        name for name, origin in module.names.items() if origin == "ctrl_build" and name in FLAG_SOURCES}
    for scope, node in scoped(module.tree):
        if not (isinstance(node, ast.Constant) and node.value in COMPILE_MARKS and id(node) not in skip):
            continue
        scopes.add(scope)
        if (module.name, scope) in compiles:
            continue
        parent = module.parents.get(id(node))
        if not isinstance(parent, (ast.List, ast.Tuple)):
            result.append(f"WHERE: {module.name}:{node.lineno} ({scope}) names a compile flag outside a command "
                          "display, so no display shows its flags; spell the command whole, or state why in COMPILES")
            continue
        stars = [e for e in parent.elts if isinstance(e, ast.Starred)]
        held = [e for e in stars if isinstance(e.value, ast.Name) and e.value.id in sources]
        if not held:
            result.append(f"COMPILE: {module.name}:{node.lineno} ({scope}) compiles with flags that are not one of "
                          f"ctrl_build's {', '.join(FLAG_SOURCES)} taken whole by name; star one, or state why in "
                          "COMPILES")
        result += [finding for e in stars if e not in held
                   if (finding := starred_finding(module, e, scope)) is not None]
    return result, scopes


def literal_tuple(node: ast.AST) -> tuple | None:
    """Return only the values of a literal tuple, preserving order and duplicates."""
    if isinstance(node, ast.Tuple) and all(isinstance(item, ast.Constant) for item in node.elts):
        return tuple(item.value for item in node.elts)
    return None


def rebound_findings(module: Module) -> list[str]:
    """REBOUND over one module: every binding of a FLAG_SOURCES name but ctrl_build's own import."""
    result = []
    definitions = {}
    if module.name in (SOURCE, STORE):
        for stmt in module.tree.body:
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                definitions.setdefault(stmt.targets[0].id, stmt)
    if module.name == SOURCE:
        canonical = definitions.get("RV32_CODE_FLAGS")
        expected = tuple(STATED[(SOURCE, "RV32_CODE_FLAGS")][0].split())
        if canonical is None or literal_tuple(canonical.value) != expected:
            result.append(f"DIFFERS: {SOURCE} (RV32_CODE_FLAGS) must define the ordered literal tuple {expected}")
    for node in ast.walk(module.tree):
        bound = None
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            if node.id in definitions and node is definitions[node.id].targets[0]:
                continue
            bound = node.id
        elif isinstance(node, ast.arg):
            bound = node.arg
        elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)):
            bound = node.name
        elif isinstance(node, ast.MatchMapping):
            bound = node.rest
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound = node.name
        elif isinstance(node, ast.Attribute) and not isinstance(node.ctx, ast.Load):
            bound = node.attr
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            canonical_import = (module.name not in (SOURCE, STORE) and isinstance(node, ast.ImportFrom)
                                and node.module == "ctrl_build")
            names = [alias.asname or alias.name for alias in node.names
                     if not (canonical_import and alias.asname is None)]
            bound = next((name for name in names if name in FLAG_SOURCES), None)
        if bound in FLAG_SOURCES:
            result.append(f"REBOUND: {module.name}:{node.lineno} binds {bound} outside its definition")
    return result


def flag_literals(tree: ast.AST, skip: set[int]) -> dict[str, tuple[int, set[str]]]:
    """Each scope that spells a FLAG: the line of its first one, and the flags."""
    found: dict[str, tuple[int, set[str]]] = {}
    for scope, node in scoped(tree):
        flags = {word for word, may in tokens(node, skip) if may and FLAG.fullmatch(word)}
        if flags:
            found.setdefault(scope, (node.lineno, set()))[1].update(flags)
    return found


def split_findings(text: str) -> list[str]:
    """RV32_FLAGS in ctrl_build.py is RV32_CODE_FLAGS and flags that generate no code."""
    for node in ast.parse(text).body:
        if isinstance(node, ast.Assign) and [ast.unparse(t) for t in node.targets] == ["RV32_FLAGS"]:
            elts = node.value.elts if isinstance(node.value, ast.Tuple) else []
            if not elts or ast.unparse(elts[0]) != "*RV32_CODE_FLAGS":
                return [f"SPLIT: {SOURCE}:{node.lineno} RV32_FLAGS does not start with *RV32_CODE_FLAGS"]
            extra = [e.value for e in elts[1:] if isinstance(e, ast.Constant) and isinstance(e.value, str)
                     and FLAG.fullmatch(e.value) and e.value not in POLICY_CODEGEN]
            return [f"SPLIT: {SOURCE}:{node.lineno} RV32_FLAGS adds code-generation flag(s) {extra} outside "
                    "RV32_CODE_FLAGS, which the runtime does not take"] if extra else []
    return [f"SPLIT: {SOURCE} defines no RV32_FLAGS"]


def outside_findings(outside: dict[tuple[str, str], str]) -> list[str]:
    """Each OUTSIDE function exists in the text given for it and spells no FLAG."""
    result = []
    for (module, function), text in sorted(outside.items()):
        body = next((node for node in ast.parse(text).body
                     if isinstance(node, ast.FunctionDef) and node.name == function), None)
        if body is None:
            result.append(f"STALE: OUTSIDE names {module}.{function}, which {OUTSIDE[(module, function)][0]} "
                          "no longer defines")
        elif flags := flag_literals(body, unread(body)):
            result.append(f"OUTSIDE: {module}.{function} spells {sorted(set().union(*(f for _l, f in flags.values())))}"
                          ", which no reason here states")
    return result


def store_findings(module: Module) -> list[str]:
    """Hold the independently declared code flags of the store linked into the control image."""
    definitions = [n for n in module.tree.body if isinstance(n, ast.Assign)
                   and any(isinstance(t, ast.Name) and t.id == "RV32_FLAGS" for t in n.targets)]
    flags = literal_tuple(definitions[0].value) if len(definitions) == 1 else None
    expected = set(STATED[(SOURCE, "RV32_CODE_FLAGS")][0].split()).union(POLICY_CODEGEN)
    if flags is None or {f for f in flags if isinstance(f, str) and FLAG.fullmatch(f)} != expected:
        return [f"DIFFERS: {STORE} (RV32_FLAGS) must compile the store with {sorted(expected)}"]
    return []


def findings(texts: dict[str, str], outside: dict[tuple[str, str], str], compiles: dict[tuple[str, str], str],
             stated: dict[tuple[str, str], tuple[str, str]]) -> list[str]:
    """Every compile and flag literal that differs from ctrl_build without a stated reason, and every stale reason."""
    result: list[str] = []
    compile_seen, flag_seen = set(), set()
    siblings = {Path(name).stem for name in texts if name != STORE}
    for name, text in sorted(texts.items()):
        module = Module(name, ast.parse(text), siblings)
        if name == STORE:
            result += store_findings(module) + rebound_findings(module)
            continue
        skip = unread(module.tree)
        found, scopes = compile_findings(module, skip, compiles)
        result += found + rebound_findings(module)
        compile_seen |= {(name, scope) for scope in scopes}
        if name == SOURCE:
            result += split_findings(text)
        for scope, (line, flags) in flag_literals(module.tree, skip).items():
            flag_seen.add((name, scope))
            if (name, scope) not in stated:
                result.append(f"UNSTATED: {name}:{line} ({scope}) spells code-generation flag(s) {sorted(flags)}; "
                              "take them from ctrl_build, or state why in STATED")
            elif flags != set(stated[(name, scope)][0].split()):
                result.append(f"DIFFERS: {name}:{line} ({scope}) spells {sorted(flags)}, "
                              f"but STATED gives {stated[(name, scope)][0]!r}")
    result += outside_findings(outside)
    result += [f"STALE: COMPILES names {name} ({scope}), which holds no compile command any more"
               for name, scope in sorted(set(compiles) - compile_seen)]
    result += [f"STALE: STATED names {name} ({scope}), which spells no code-generation flag any more"
               for name, scope in sorted(set(stated) - flag_seen)]
    return result


def checkout() -> tuple[dict[str, str], dict[tuple[str, str], str]]:
    """The text of every module of this directory but this gate, by file name, and of each OUTSIDE module."""
    texts = {path.name: path.read_text() for path in sorted(HERE.glob("*.py")) if path.name != Path(__file__).name}
    texts[STORE] = (HERE / STORE).read_text()
    outside = {key: (HERE / path).read_text() for key, (path, _reason) in OUTSIDE.items()}
    return texts, outside


#: A planted builder's head, and a compile that adds `{extra}` to RV32_FLAGS.
BUILDER = "import subprocess\nfrom ctrl_build import RV32_FLAGS\n\n\n"
ADDS = BUILDER + 'def build(cc, src):\n    subprocess.run([cc, *RV32_FLAGS, {extra}, "-c", src])\n'
#: (what, plant, findings it must give). A plant is a new module plant.py, or (module, old, new) replacing one
#: text of a module ("<outside>" for fw_rv32.py). A finding is (kind, module, scope).
PLANTS = (
    ("the linked store enabling the stack protector",
     (STORE, '"-fno-stack-protector"', '"-fstack-protector-all"'), [("DIFFERS", STORE, "RV32_FLAGS")]),
    ("the linked store augmenting its flags",
     (STORE, "PORTABLE = ", 'RV32_FLAGS += ("-fstack-protector-all",)\nPORTABLE = '), [("REBOUND", STORE, "")]),
    ("the linked store assigning its flags inside a function",
     (STORE, "PORTABLE = ", 'def change():\n    global RV32_FLAGS\n    RV32_FLAGS = ()\nPORTABLE = '),
     [("REBOUND", STORE, "")]),
    ("the source rebinding its pinned tuple to a slice",
     (SOURCE, "RV32_FLAGS = (*RV32_CODE_FLAGS,",
      "RV32_CODE_FLAGS = RV32_CODE_FLAGS[:3]\nRV32_FLAGS = (*RV32_CODE_FLAGS,"),
     [("REBOUND", SOURCE, "")]),
    ("the source reordering its pinned flags",
     (SOURCE, '"-ffreestanding", "-fno-stack-protector"', '"-fno-stack-protector", "-ffreestanding"'),
     [("DIFFERS", SOURCE, "RV32_CODE_FLAGS")]),
    ("a builder compiling with its own flags, naming no target",
     'def build(cc, src):\n    return [cc, "-Os", "-c", src]\n',
     [("COMPILE", "plant.py", "build"), ("UNSTATED", "plant.py", "build")]),
    ("a builder taking RV32_FLAGS filtered",
     BUILDER + 'FLAGS = [f for f in RV32_FLAGS if not f.startswith("-fno-")]\n\n\n'
               'def build(cc, src):\n    subprocess.run([cc, *FLAGS, "-c", src])\n',
     [("COMPILE", "plant.py", "build")]),
    ("a module tuple adding a code model, relaxation and optimisation to RV32_FLAGS",
     BUILDER + 'FLAGS = [*RV32_FLAGS, "-mcmodel=medany", "-mno-relax", "-O3"]\n',
     [("UNSTATED", "plant.py", "FLAGS")]),
    ("the runtime dropping the stack-protector flag through a comprehension",
     ("ctrl_image_runtime.py", "*RV32_CODE_FLAGS, *RUNTIME_FLAGS",
      '*(f for f in RV32_CODE_FLAGS if "stack" not in f), *RUNTIME_FLAGS'),
     [("COMPILE", "ctrl_image_runtime.py", "main")]),
    ("the runtime's own flags gaining an optimisation level",
     ("ctrl_image_runtime.py", '"-fno-builtin",', '"-fno-builtin", "-O3",'),
     [("DIFFERS", "ctrl_image_runtime.py", "RUNTIME_FLAGS")]),
    ("ctrl_build adding a code-generation flag outside RV32_CODE_FLAGS",
     (SOURCE, '"-DCTRL_MBX_BASE=0x80000000u")', '"-DCTRL_MBX_BASE=0x80000000u", "-mno-relax")'),
     [("SPLIT", SOURCE, "")]),
    ("ctrl_build deriving RV32_FLAGS from no RV32_CODE_FLAGS",
     (SOURCE, "RV32_FLAGS = (*RV32_CODE_FLAGS,", 'RV32_FLAGS = ("-Os",'), [("SPLIT", SOURCE, "")]),
    ("a module-level stack-protector flag", 'FLAGS = ("-fstack-protector-strong",)\n',
     [("UNSTATED", "plant.py", "FLAGS")]),
    ("an f-string target flag in a method", 'class B:\n    def cc(self, isa):\n        return [f"-march={isa}"]\n',
     [("UNSTATED", "plant.py", "B.cc")]),
    ("position-independent code", ADDS.format(extra='"-fPIC"'), [("UNSTATED", "plant.py", "build")]),
    ("an optimisation level of letters", ADDS.format(extra='"-Ofast"'), [("UNSTATED", "plant.py", "build")]),
    ("an optimisation level stripped later", ADDS.format(extra='"-O3 ".strip()'), [("UNSTATED", "plant.py", "build")]),
    ("several flags in one literal, split later",
     BUILDER + 'EXTRA = "-O3 -mcmodel=medany -mno-relax -fstack-protector-strong".split()\n',
     [("UNSTATED", "plant.py", "EXTRA")]),
    ("a specs file", ADDS.format(extra='"-specs=picolibc.specs"'), [("UNSTATED", "plant.py", "build")]),
    ("a tuning parameter", ADDS.format(extra='"--param=ssp-buffer-size=4"'), [("UNSTATED", "plant.py", "build")]),
    ("an undefined macro", ADDS.format(extra='"-UNDEBUG"'), [("UNSTATED", "plant.py", "build")]),
    ("a builder rebinding RV32_FLAGS by assignment",
     BUILDER + 'RV32_FLAGS = tuple(f for f in RV32_FLAGS if "stack" not in f)\n', [("REBOUND", "plant.py", "")]),
    ("a second import shadowing ctrl_build's RV32_FLAGS",
     BUILDER + 'from nvm_rv32 import RV32_FLAGS\n\n\ndef build(cc, src):\n    return [cc, *RV32_FLAGS, "-c", src]\n',
     [("REBOUND", "plant.py", ""), ("COMPILE", "plant.py", "build")]),
    ("an import naming a module RV32_FLAGS", BUILDER + "import plant_flags as RV32_FLAGS\n",
     [("REBOUND", "plant.py", "")]),
    ("a function named RV32_FLAGS", BUILDER + "def RV32_FLAGS():\n    return ()\n", [("REBOUND", "plant.py", "")]),
    ("an attribute store into ctrl_build", 'import ctrl_build\nctrl_build.RV32_FLAGS = ("-Os",)\n',
     [("REBOUND", "plant.py", "")]),
    ("a -c appended to a list",
     'def build(cc, src):\n    cmd = [cc, src]\n    cmd.append("-c")\n    return cmd\n',
     [("WHERE", "plant.py", "build")]),
    ("a -c held in a named constant", 'COMPILE_ONLY = "-c"\n', [("WHERE", "plant.py", "COMPILE_ONLY")]),
    ("a compile to assembly with its own flags", 'def build(cc, src):\n    return [cc, "-S", src]\n',
     [("COMPILE", "plant.py", "build")]),
    ("RV32_FLAGS sliced in the display", ADDS.format(extra="*RV32_FLAGS[:0]"), [("FOREIGN", "plant.py", "build")]),
    ("a tuple imported from outside the directory",
     BUILDER + 'from fw_rv32 import EXTRA\n\n\ndef build(cc, src):\n    return [cc, *RV32_FLAGS, *EXTRA, "-c", src]\n',
     [("FOREIGN", "plant.py", "imported from fw_rv32")]),
    ("another ctrl_build tuple starred beside RV32_FLAGS",
     'from ctrl_build import C_FLAGS, RV32_FLAGS\n\n\n'
     'def build(cc, src):\n    return [cc, *RV32_FLAGS, *C_FLAGS, "-c", src]\n',
     [("FOREIGN", "plant.py", "imported from ctrl_build")]),
    ("a list bound from a function outside the directory",
     BUILDER + 'import shlex\n\n\ndef build(cc, src):\n    extra = shlex.split("x")\n'
               '    return [cc, *RV32_FLAGS, *extra, "-c", src]\n', [("FOREIGN", "plant.py", "build")]),
    ("a method's result starred", ADDS.format(extra='*"x".split()'), [("FOREIGN", "plant.py", "build")]),
    ("a list bound from the environment",
     BUILDER + 'import os\n\n\ndef build(cc, src):\n    extra = os.environ["CFLAGS"].split()\n'
               '    return [cc, *RV32_FLAGS, *extra, "-c", src]\n', [("FOREIGN", "plant.py", "build")]),
    ("a caller's list starred",
     BUILDER + 'def build(cc, src, extra):\n    return [cc, *RV32_FLAGS, *extra, "-c", src]\n',
     [("FOREIGN", "plant.py", "never binds")]),
    ("an outside function spelling a flag",
     ("<outside>", '"-nostdinc", ', '"-nostdinc", "-fPIC", '), [("OUTSIDE", "fw_rv32.includes", "")]),
    ("an outside function gone", ("<outside>", "def includes(", "def included("), [("STALE", "OUTSIDE", "")]),
    ("a stated scope that lost its flags",
     ("ctrl_image.py", '"-march=rv32i", "-mabi=ilp32", "-nostdlib"', '"-nostdlib"'),
     [("STALE", "STATED", "LINK_FLAGS")]),
    ("a stated compile scope that compiles nothing any more",
     ("ctrl_pin.py", '"-B", "-c", PROOF_RUN', '"-B", PROOF_RUN'), [("STALE", "COMPILES", "proof_run")]),
)
#: (what, a module that must give no finding).
NOT_FINDINGS = (
    ("prose naming a flag mid-sentence", 'NOTE = "built with -fno-stack-protector"\n'),
    ("an f-string's inner part", 'NAME = f"take-{n}-frames-after"\n'),
    ("a docstring made only of flags", 'def build():\n    """-O3 -fPIC"""\n'),
    ("an include list from a function of this module",
     BUILDER + 'def inc():\n    return ["-Ifoo"]\n\n\n'
               'def build(cc, src):\n    return [cc, *RV32_FLAGS, *inc(), "-c", src]\n'),
)


def planted(texts: dict[str, str], outside: dict[tuple[str, str], str],
            plant: str | tuple[str, str, str]) -> tuple[dict[str, str], dict[tuple[str, str], str]]:
    """The checkout with one plant applied, refusing a plant whose target text is gone."""
    if isinstance(plant, str):
        return {**texts, "plant.py": plant}, outside
    name, old, new = plant
    pool = {"<outside>": next(iter(outside.values()))} if name == "<outside>" else texts
    if old not in pool[name]:
        raise SystemExit(f"selftest: the plant target {old!r} is not in {name}")
    if name == "<outside>":
        return texts, {key: text.replace(old, new, 1) for key, text in outside.items()}
    return {**texts, name: texts[name].replace(old, new, 1)}, outside


def named(line: str, kind: str, module: str, scope: str) -> bool:
    """Whether finding `line` is of `kind`, names `module`, and holds `scope` (a scope or the words that say why)
    when one is given."""
    return line.startswith(f"{kind}: ") and module in line and (not scope or f"({scope})" in line or scope in line)


def selftest() -> int:
    """Each finding is reported for its planted defect, nothing is reported for a control, and the checkout is
    clean."""
    texts, outside = checkout()
    failed = 0
    clean = findings(texts, outside, COMPILES, STATED)
    if clean:
        failed += 1
        print(f"[FAIL] the checkout is not clean: {clean}")
    for what, plant, expected in PLANTS:
        got = findings(*planted(texts, outside, plant), COMPILES, STATED)
        missing = [want for want in expected if not any(named(line, *want) for line in got)]
        failed += bool(missing)
        print(f"[FAIL] {what}: expected {missing}, got {got}" if missing else f"[PASS] {what}")
    for what, text in NOT_FINDINGS:
        got = [line for line in findings({**texts, "plant.py": text}, outside, COMPILES, STATED) if "plant.py" in line]
        failed += bool(got)
        print(f"[FAIL] {what} gave {got}" if got else f"[PASS] {what} gives no finding")
    print(f"selftest: {failed} arm(s) failed")
    return 1 if failed else 0


def main() -> int:
    """Run the gate, or its self-test."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--selftest", action="store_true", help="plant each finding and require it")
    args = parser.parse_args()
    if args.selftest:
        return selftest()
    texts, outside = checkout()
    result = findings(texts, outside, COMPILES, STATED)
    for line in result:
        print(line)
    print(f"check_rv32_flags: {len(result)} finding(s) over {len(texts)} modules "
          f"and {len(outside)} outside function(s)")
    return 1 if result else 0


if __name__ == "__main__":
    sys.exit(main())
