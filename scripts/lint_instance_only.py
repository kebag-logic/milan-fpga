#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""lint_instance_only.py - which modules `scripts/lint_rtl.py` must not lint
as a top, and whether something instantiates each of them.

A module whose `#( ... )` header gives a parameter no default cannot elaborate
on its own: Verilator stops with "Parameter without default value is never
given value". A block moved out of its parent is written that way on purpose,
so every value is set where it is instantiated. The sweep lints such a module
only inside the modules that instantiate it, at their values, and the coverage
check refuses one that nothing instantiates, because no lint run would reach it.

Everything here is a pure function of source text, so the self-test runs on
any box with no tree and no Verilator.
"""

from __future__ import annotations

import re

HEADER_RE = re.compile(r"\bmodule\s+([A-Za-z_]\w*)\s*#\s*\(")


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


def uninstantiated(only: dict[str, str], code: dict[str, str]) -> list[str]:
    """The modules of `only` (module -> its file) that no other file of `code`
    (file -> comment-free text) instantiates."""
    def instantiated(mod: str) -> bool:
        """True when a file other than the module's own holds an instance of it."""
        inst = re.compile(r"\b%s\s*(#|[A-Za-z_]\w*\s*\()" % re.escape(mod))
        return any(rel != only[mod] and inst.search(text)
                   for rel, text in code.items())
    return sorted(mod for mod in only if not instantiated(mod))


def instance_only(texts: dict[str, str]) -> dict[str, str]:
    """(module -> its file) for each module of `texts` (file -> source) with a
    parameter that has no default. The sweep does not lint it as a top."""
    return {mod: rel for rel, text in texts.items()
            for mod in required_parameters(code_only(text))}


def instance_gaps(texts: dict[str, str]) -> list[tuple[str, str]]:
    """(file, why) for each module of `instance_only` that no other file of
    `texts` instantiates, so no lint run would reach it."""
    only = instance_only(texts)
    code = {rel: code_only(text) for rel, text in texts.items()}
    return [(only[mod], "module %s gives a parameter no default and is "
             "instantiated by nothing" % mod) for mod in uninstantiated(only, code)]


def self_test() -> int:
    """The planted controls: a parameter without a default is found, a default
    holding commas and parentheses is not, and a module that only a comment
    instantiates is refused. Returns 0 when every arm holds."""
    child = ("module c #(parameter int A, parameter int B = $clog2(4))"
             " (input wire x); endmodule\n")
    full = ("module d #(parameter int W = f(1, 2), parameter logic [1:0] V = '0)"
            " (); endmodule\n")
    parent = "module p; c #(.A(1)) u_c (.x(1'b0)); endmodule\n"
    mention = code_only("module q;\n// c #(.A(1)) u_c (.x(1'b0));\nendmodule\n")
    only = {"c": "c.sv"}
    cases = [
        ("defaultless-found", required_parameters(child) == {"c": ["A"]}),
        ("defaults-not-found", required_parameters(full) == {}),
        ("instantiated-passes", not uninstantiated(only, {"c.sv": child, "p.sv": parent})),
        ("comment-is-no-user", uninstantiated(only, {"c.sv": child, "q.sv": mention}) == ["c"]),
        ("gap-names-the-file", [rel for rel, _ in instance_gaps(
            {"c.sv": child, "q.sv": "module q;\n// c #(.A(1)) u_c ();\nendmodule\n"})] == ["c.sv"]),
    ]
    for name, ok in cases:
        print("  [self-test] %-24s %s" % (name, "OK" if ok else "FAILED"))
    return 0 if all(ok for _, ok in cases) else 1
