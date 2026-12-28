#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""lint_instance_only.py - which modules `scripts/lint_rtl.py` must not lint
as a top, and whether a lint run really reaches each of them.

A module whose `#( ... )` header gives a parameter no default cannot elaborate
on its own: Verilator stops with "Parameter without default value is never
given value". A block moved out of its parent is written that way on purpose,
so every value is set where it is instantiated. The sweep lints such a module
only inside the modules that instantiate it, at their values.

Coverage is decided by Verilator, not by the text. A text match would accept a
function named `child_parity`, a string, or an instance under a generate branch
that is off at the parent's defaults, where no lint run elaborates the module.
So each swept top whose source names the module (or a defaultless module that
names it) is elaborated once more with `--json-only`, and the module counts as
reached only when it appears in one of those trees. A module no tree holds is
refused, and so is one that no swept top names.
"""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

#: a module header up to its parameter list, a package import before it included
HEADER_RE = re.compile(r"\bmodule\s+([A-Za-z_]\w*)\s*(?:import\s[^;]*;\s*)*#\s*\(")


def code_only(text: str) -> str:
    """`text` without its comments, so prose never reads as code."""
    scan = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"//.*", "", scan)


def _parenthesised(text: str, start: int) -> str:
    """The text from `start`, just inside a `(`, up to the `)` that closes it."""
    depth = 1
    for i in range(start, len(text)):
        depth += {"(": 1, ")": -1}.get(text[i], 0)
        if depth == 0:
            return text[start:i]
    return text[start:]


def _top_level_items(text: str) -> list[str]:
    """`text` split at the commas outside any (), [] or {}."""
    items, depth, last = [], 0, 0
    for i, ch in enumerate(text):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "," and depth == 0:
            items.append(text[last:i])
            last = i + 1
    return items + [text[last:]]


def required_parameters(code: str) -> dict[str, list[str]]:
    """(module -> the parameters its header gives no default) for each such
    module of the comment-free `code`. Only the header is read: the tree
    declares no parameter without a value in a module body."""
    out = {}
    for m in HEADER_RE.finditer(code):
        items = _top_level_items(_parenthesised(code, m.end()))
        names = [re.findall(r"[A-Za-z_]\w*", it)[-1] for it in items
                 if it.strip() and "=" not in it]
        if names:
            out[m.group(1)] = names
    return out


def instance_only(texts: dict[str, str]) -> dict[str, str]:
    """(module -> its file) for each module of `texts` (file -> source) with a
    parameter that has no default. The sweep does not lint it as a top."""
    return {mod: rel for rel, text in texts.items()
            for mod in required_parameters(code_only(text))}


def _names(mods: set[str], text: str) -> bool:
    """True when the comment-free `text` holds one of `mods` as a whole word."""
    return any(re.search(r"\b%s\b" % re.escape(m), text) for m in mods)


def tops_to_ask(only: dict[str, str], code: dict[str, str],
                tops: dict[str, str]) -> list[str]:
    """The swept tops (module -> its file) whose comment-free source names any
    module of `only`. A top that names a defaultless parent elaborates the
    parent's own children too, so a chain of them needs no second pass."""
    return sorted(top for top, rel in tops.items() if _names(set(only), code[rel]))


def elaborated(tree: dict) -> set[str]:
    """The source names of the modules a Verilator `--json-only` tree holds."""
    return {m.get("origName", "") for m in tree.get("modulesp", []) if m.get("type") == "MODULE"}


def json_elaborate(base: list[str], cwd: Path, top: str) -> set[str]:
    """The modules Verilator elaborates under `top`, from its JSON tree.
    `base` is the lint run's command without a mode or a top. No tree, an
    elaboration that failed, is an empty set, so its modules stay unreached."""
    with tempfile.TemporaryDirectory() as mdir:
        subprocess.run(base + ["--json-only", "-Wno-fatal", "--top-module", top, "--Mdir", mdir],
                       cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        tree = Path(mdir) / f"V{top}.tree.json"
        return elaborated(json.loads(tree.read_text())) if tree.exists() else set()


def unreached(only: dict[str, str], code: dict[str, str], tops: dict[str, str],
              elaborate: Callable[[str], set[str]]) -> list[tuple[str, str]]:
    """(file, why) for each module of `only` that no asked top elaborates."""
    reached = set()
    for top in tops_to_ask(only, code, tops):
        reached |= elaborate(top)
    return [(only[m], "module %s gives a parameter no default and no lint run "
             "elaborates it" % m) for m in sorted(only) if m not in reached]


def lost_modules(base: list[str], root: Path, texts: dict[str, str], only: dict[str, str],
                 tops: dict[str, str]) -> list[tuple[str, str]]:
    """`unreached` over the tree at `root`, asking Verilator (the sweep's
    `base` command) for each top's elaborated modules."""
    code = {rel: code_only(text) for rel, text in texts.items()}
    return unreached(only, code, tops, lambda top: json_elaborate(base, root, top))


def report_unreached(lost: list[tuple[str, str]]) -> int:
    """Print each unreached module as a coverage failure; 1 when there is one."""
    for rel, why in lost:
        print("  [FAIL] %s: %s" % (rel, why))
    if lost:
        print("LINT COVERAGE: FAIL - %d module(s) no lint run elaborates." % len(lost))
    return 1 if lost else 0


# ---- self-test --------------------------------------------------------------

CHILD = "module c #(parameter int W) (input wire [W-1:0] x, output wire y); assign y = ^x; endmodule\n"
PARENTS = {
    "live": "module live (input wire [1:0] x, output wire y); c #(.W(2)) u (.x(x), .y(y)); endmodule\n",
    "dead": ("module dead #(parameter bit USE = 0) (input wire [1:0] x, output wire y);\n"
             "  if (USE) begin : g_c c #(.W(2)) u (.x(x), .y(y)); end\n"
             "  else begin : g_n assign y = ^x; end\nendmodule\n"),
    "func": ("module func (input wire [1:0] x, output wire y);\n"
             "  function automatic logic c_parity(input logic [1:0] v); return ^v; endfunction\n"
             "  assign y = c_parity(x);\nendmodule\n"),
}


def _pure_cases() -> list[tuple[str, bool]]:
    """The arms that need no tool: the header parse and the coverage logic."""
    full = "module d #(parameter int W = f(1, 2), parameter logic [1:0] V = '0) (); endmodule\n"
    imported = "module e import p::*; #(parameter int W) (); endmodule\n"
    code = {"c.sv": CHILD, **{f"{n}.sv": t for n, t in PARENTS.items()}}
    tops = {n: f"{n}.sv" for n in PARENTS}
    only = {"c": "c.sv"}
    tree = {"modulesp": [{"type": "MODULE", "origName": "c"}, {"type": "IFACE", "origName": "i"}]}
    return [
        ("defaultless-found", required_parameters(CHILD) == {"c": ["W"]}),
        ("defaults-not-found", required_parameters(full) == {}),
        ("import-header-found", required_parameters(imported) == {"e": ["W"]}),
        ("function-is-no-mention", tops_to_ask(only, code, tops) == ["dead", "live"]),
        ("tree-modules-read", elaborated(tree) == {"c"}),
        ("unreached-refused", [r for r, _ in unreached(only, code, tops, lambda t: set())] == ["c.sv"]),
        ("reached-passes", unreached(only, code, tops, lambda t: {"c"} if t == "live" else set()) == []),
    ]


def _verilator_cases(verilator: str) -> list[tuple[str, bool]]:
    """The end-to-end arms: Verilator itself elaborates each fixture parent."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        files = {"c.sv": CHILD, **{f"{n}.sv": t for n, t in PARENTS.items()}}
        for rel, text in files.items():
            (root / rel).write_text(text)
        base = [verilator, "--sv", *sorted(files)]
        reach = {n: "c" in json_elaborate(base, root, n) for n in PARENTS}
    return [
        ("verilator-live-reaches", reach["live"]),
        ("verilator-dead-branch-refused", not reach["dead"]),
        ("verilator-function-refused", not reach["func"]),
    ]


def self_test(verilator: str | None = None) -> int:
    """The planted controls; with `verilator`, the end-to-end arms too.
    Returns 0 when every arm holds."""
    cases = _pure_cases() + (_verilator_cases(verilator) if verilator else [])
    for name, ok in cases:
        print("  [self-test] %-29s %s" % (name, "OK" if ok else "FAILED"))
    return 0 if all(ok for _, ok in cases) else 1
