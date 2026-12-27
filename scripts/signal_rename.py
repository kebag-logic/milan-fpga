#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Show that a pull request only gave the inner signals of one module new names, everywhere they are used.

Why this exists. The move proof pairs registers by their names, so it cannot judge a change of the names themselves.
No solver is needed for that: if the old text with the new names put in is the new text, the circuit is the same one.

The map is a small text file, one for each module (docs/testing/REFACTOR_PROOFS.md, "Readable modules"):

    module KL_example
    cnt_r      bytes_left_r
    elsewhere  tb/verilator/other/sim.cpp  cnt_r     # that cnt_r is another module's

What it checks, against --base:

1. The text. Both versions are cut into tokens, without comments and white space. The old one with the new names must
   equal the new one. In `.cnt_r (cnt_r)` the left name belongs to the instance, so only the right one is renamed.
2. The map. It is one to one. The module declares an old name itself, as a net, a variable, a constant, a type or a
   function. So a port, a parameter, a block, an instance, another module, a package or a compiler switch is refused.
   A new name is no keyword and no macro, does not stand in the module, and is not visible there from an include file,
   a package or a module around it.
3. What text cannot show. A module with an `include` inside is refused, and an old name in a macro's arguments or in the
   body of a macro, in `.cnt_r` without parentheses, and beside `.*`. One in a string is printed for a person to judge.
4. The users. A comment of the module, or a tracked file that names the module or its instance, may not hold an old
   name any more: a bench, a probe file, a constraint, a planted defect, a page. In another HDL file only a path into
   the module and what a `bind` on it reads count. Where a name is another module's, an `elsewhere` row says so; a row
   that matches nothing is refused.

It sees a whole word, the end of a `__DOT__` path and a register's cell `name_reg`. The page lists what it does not see.
It elaborates nothing. Lint, the elaboration of both placements and compare_cells.py belong to the same change.

Usage:

    python3 scripts/signal_rename.py --base origin/dev-soft-core --map tb/verilator/example/names.map
    python3 scripts/signal_rename.py --selftest

Exit 0 = only the names of the map changed; 1 = refused; 2 = --base or the map cannot be read.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))

import sv_ports  # noqa: E402
from comment_change import ODD_BYTES, PIECE, TOOL_WORDS  # noqa: E402
from hdl_size_ratchet import SUFFIXES  # noqa: E402
from proof_selftest import Arms  # noqa: E402

NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*")
#: One token: a string, a tool's comment, an escaped name, a macro, a based number, a word, an operator. The operators
#: are the longest first, so that `a & &b` and `a && b` stay two texts.
TOKEN = re.compile(
    r'"(?:\\.|[^"\\])*"|//.*|/\*.*?\*/|\\[!-~]+|`\w+|\'[sS]?[bodhBODH]\s*[\w?]+|[\w$]+'
    r"|<<<=|>>>=|<<<|>>>|<<=|>>=|===|!==|==\?|!=\?|<->|->>|\|->|\|=>|&&&|##|::|:=|:/|\+\+|--|\*\*|\.\*"
    r"|<=|>=|==|!=|&&|\|\||~&|~\||~\^|\^~|<<|>>|->|=>|\+:|-:|[+\-*/%&|^]=|\S")
#: IEEE 1800-2017 Annex B
KEYWORDS = frozenset("""
    accept_on alias always always_comb always_ff always_latch and assert assign assume automatic before begin bind
    bins binsof bit break buf bufif0 bufif1 byte case casex casez cell chandle checker class clocking cmos config
    const constraint context continue cover covergroup coverpoint cross deassign default defparam design disable
    dist do edge else end endcase endchecker endclass endclocking endconfig endfunction endgenerate endgroup
    endinterface endmodule endpackage endprimitive endprogram endproperty endspecify endsequence endtable endtask
    enum event eventually expect export extends extern final first_match for force foreach forever fork forkjoin
    function generate genvar global highz0 highz1 if iff ifnone ignore_bins illegal_bins implements implies import
    incdir include initial inout input inside instance int integer interconnect interface intersect join join_any
    join_none large let liblist library local localparam logic longint macromodule matches medium modport module
    nand negedge nettype new nexttime nmos nor noshowcancelled not notif0 notif1 null or output package packed
    parameter pmos posedge primitive priority program property protected pull0 pull1 pulldown pullup
    pulsestyle_ondetect pulsestyle_onevent pure rand randc randcase randsequence rcmos real realtime ref reg
    reject_on release repeat restrict return rnmos rpmos rtran rtranif0 rtranif1 s_always s_eventually s_nexttime
    s_until s_until_with scalared sequence shortint shortreal showcancelled signed small soft solve specify
    specparam static string strong strong0 strong1 struct super supply0 supply1 sync_accept_on sync_reject_on table
    tagged task this throughout time timeprecision timeunit tran tranif0 tranif1 tri tri0 tri1 triand trior trireg
    type typedef union unique unique0 unsigned until until_with untyped use uwire var vectored virtual void wait
    wait_order wand weak weak0 weak1 while wildcard wire with within wor xnor xor""".split())

#: The words that start a declaration. A port and a parameter are not among them inside a module's body.
DECLARES = frozenset("""
    automatic bit byte chandle const enum event function genvar inout input int integer localparam logic longint output
    real realtime ref reg shortint shortreal static string struct task time tri triand trior typedef union uwire var
    wand wire wor""".split())
CLOSES = {"(": ")", "[": "]", "{": "}"}


class MapError(ValueError):
    """The map file cannot be read."""


@dataclass
class Rename:
    """The map: the module, its names old to new, and the places where an old name is another module's."""

    module: str
    names: dict[str, str] = field(default_factory=dict)
    elsewhere: set[tuple[str, str]] = field(default_factory=set)


def read_map(text: str) -> Rename:
    """The rows of a map file, each name well formed and given once on each side."""
    rows = [line.split("#")[0].split() for line in text.splitlines()]
    rows = [row for row in rows if row]
    if not rows or rows[0][0] != "module" or len(rows[0]) != 2:
        raise MapError("the first row is not 'module <name>'")
    rename = Rename(rows[0][1])
    for row in rows[1:]:
        if row[0] == "elsewhere" and len(row) == 3:
            rename.elsewhere.add((row[1], row[2]))
        elif len(row) != 2 or not all(NAME.fullmatch(name) for name in row):
            raise MapError(f"not a row of two names: '{' '.join(row)}'")
        elif row[0] in rename.names or row[1] in rename.names.values():
            raise MapError(f"not one to one: '{' '.join(row)}'")
        else:
            rename.names[row[0]] = row[1]
    if not rename.names:
        raise MapError("no name in the map")
    return rename


def is_hdl(path: str) -> bool:
    """Whether `path` is a source under hdl/."""
    return path.startswith("hdl/") and path.endswith(SUFFIXES)


def code_lines(text: str) -> list[str]:
    """The lines of `text` that hold code or a comment a tool reads, without the free comments."""
    def keep(match: re.Match[str]) -> str:
        """The piece, or for a free comment a blank, its line ends and the backslash that carries a macro on."""
        piece = match.group(0)
        if piece[0] in '"\\' or TOOL_WORDS.search(piece):
            return piece
        return "\\" if piece.endswith("\\") else "\n" * piece.count("\n") or " "

    return [line.rstrip() for line in PIECE.sub(keep, text).split("\n") if line.strip()]


def tokens(text: str) -> list[str]:
    """The tokens of `text` without free comments; a compiler directive ends with its line, so its end is one too."""
    found, directive = [], False
    for line in code_lines(text):
        directive = directive or line.lstrip().startswith("`")
        found += TOKEN.findall(line)
        if directive:
            found.append("\n")
            directive = line.endswith("\\")
    return found


def module_span(words: list[str], module: str) -> range:
    """The tokens from the module's name to its endmodule; empty when the file does not declare it."""
    for at, word in enumerate(words[:-1]):
        if word == "module" and module in words[at + 1:at + 3]:
            return range(at + 1, words.index("endmodule", at))
    return range(0)


def renamed(words: list[str], rename: Rename) -> list[str]:
    """The tokens with the new names, but for a name behind a dot or a package: that one is not the module's."""
    out = list(words)
    for at in module_span(words, rename.module):
        if words[at - 1] not in (".", "::") and words[at + 1] != "::":
            out[at] = rename.names.get(words[at], words[at])
    return out


def is_name(word: str) -> bool:
    """Whether `word` is an identifier of the source and not a word of the language."""
    return NAME.fullmatch(word) is not None and word not in KEYWORDS


def closing(words: list[str], at: int) -> int:
    """The place of the bracket that closes the one at `at`."""
    depth = 0
    for place in range(at, len(words)):
        depth += (words[place] in CLOSES) - (words[place] in CLOSES.values())
        if not depth:
            return place
    return len(words)


def enum_names(words: list[str]) -> set[str]:
    """The constants in the braces of an enumeration: the first word, and each one behind a comma outside brackets."""
    names, at = set(words[:1]), 0
    while at < len(words) - 1:
        if words[at] in CLOSES:
            at = closing(words, at)
        elif words[at] == ",":
            names.add(words[at + 1])
        at += 1
    return names


def declaration(words: list[str], at: int) -> tuple[int, set[str]]:
    """(the place behind it, the names it declares) for the text at `at`; no name where it is no declaration."""
    start, names, last, in_value = at, set(), "", False
    while at < len(words):
        word, before = words[at], words[start:at]
        if word in (",", ";", ")") or (word in ("=", "(") and not in_value):
            if last and (word != "(" or "function" in before or "task" in before):
                names.add(last)
            last, in_value = "", word == "="
            if word in (";", ")", "("):
                return at + 1, names
        elif word in CLOSES:
            end = closing(words, at)
            if word == "{" and "enum" in before and not in_value:
                names |= enum_names(words[at + 1:end])
            at = end
        elif not in_value and is_name(word):
            last = word
        elif not in_value and word not in KEYWORDS and word != "::":
            return at + 1, names
        at += 1
    return at, names


def declared(words: list[str]) -> set[str]:
    """The nets, variables, constants, types and functions that a module declares behind its header."""
    names, at = set(), words.index(";") + 1
    while at < len(words):
        behind = at + 1
        if words[at] in CLOSES and is_name(words[at - 1]):
            behind = closing(words, at) + 1     # `my_type [3:0] x_r`
        typed = is_name(words[at]) or words[at] == "["
        labelled = words[at - 1] == ":"
        if words[at] in DECLARES or (typed and not labelled and behind < len(words) and is_name(words[behind])):
            at, found = declaration(words, at)
            names |= found
        else:
            at += 1
    return names


def macro_arguments(words: list[str]) -> set[str]:
    """Every token inside the parentheses behind a macro's name."""
    inside, depth = set(), 0
    for before, word in zip(words, words[1:]):
        if depth or (before.startswith("`") and word == "("):
            depth += (word == "(") - (word == ")")
            inside.add(word)
    return inside


def path_names(words: list[str]) -> set[str]:
    """The names of blocks (`begin : name`) and instances (`type name (`): each is a step of a hierarchical path."""
    names, functions = set(), set()
    for at, word in enumerate(words):
        if word in ("function", "task"):    # `function my_type next_f (` has the shape of an instance
            functions.add(words[next(k for k in range(at, len(words)) if words[k] in ("(", ";")) - 1])
    for one, two, three in zip(words, words[1:], words[2:]):
        block = two == ":" and one in ("begin", "fork")
        instance = three == "(" and NAME.fullmatch(two) and two not in KEYWORDS \
            and (one == ")" or (NAME.fullmatch(one) is not None and one not in KEYWORDS))
        if block or instance:
            names.add(three if block else two)
    return names - functions


def text_problems(old: list[str], rename: Rename, macros: dict[str, str]) -> list[str]:
    """What the text comparison cannot show, in the module before the change; `macros` as macros_of gives them."""
    span = module_span(old, rename.module)
    words = [old[at] for at in span]
    problems = []
    if ".*" in words:
        problems.append("a '.*' connects by name, so a new name changes a connection")
    if "`include" in words:
        problems.append("an `include inside the module: its text is not read")
    in_macro, in_path, own = macro_arguments(words), path_names(words), declared(words)
    bare = {name for lead, dot, name, after in zip(words, words[1:], words[2:], words[3:])
            if dot == "." and lead in ("(", ",") and after in (",", ")")}
    for name in rename.names:
        if name not in words:
            problems.append(f"{name}: not a name of {rename.module}")
        elif name not in own:
            problems.append(f"{name}: {rename.module} does not declare it as a signal, constant, type or function")
        problems += [f"{name}: in the body of the macro {macro}" for macro, body in macros.items()
                     if re.search(rf"(?<![\w$]){name}(?![\w$])", body)]
        for where, held in (("in the arguments of a macro", in_macro), ("a block or an instance", in_path),
                            ("connected as '.name' without parentheses", bare)):
            if name in held:
                problems.append(f"{name}: {where}")
    return problems


def macros_of(texts: list[str]) -> dict[str, str]:
    """{name: the bodies} of the macros that the sources define."""
    bodies: dict[str, str] = {}
    for text in texts:
        for name, body in re.findall(r"^\s*`define\s+(\w+)((?:.*\\\n)*.*)", "\n".join(code_lines(text)), re.M):
            bodies[name] = bodies.get(name, "") + body
    return bodies


def around(module: str, words: list[str], hdl: dict[str, str]) -> dict[str, str]:
    """{name: the file it is visible from} for the includes, the packages and the parents of the module."""
    seen: dict[str, str] = {}
    packages = {one for one, two in zip(words, words[1:]) if two == "::"}
    includes = {Path(two.strip('"')).name for one, two in zip(words, words[1:]) if one == "`include"}
    for path, text in hdl.items():
        near = Path(path).name in includes or any(re.search(rf"\bpackage\s+(?:\w+\s+)?{p}\b", text) for p in packages) \
            or (re.search(rf"\b{module}\b", "\n".join(code_lines(text)))
                and not re.search(rf"\bmodule\s+{module}\b", text))
        if near:
            seen.update({word: path for word in tokens(text) if NAME.fullmatch(word)})
    return seen


def map_problems(text: str, rename: Rename, hdl: dict[str, str], macros: dict[str, str]) -> list[str]:
    """What is wrong with the names themselves."""
    words = tokens(text)
    contract = {name for module, name, *_ in sv_ports.declarations(text) if module == rename.module}
    seen = around(rename.module, words, hdl)
    problems = [f"{name}: a port or a parameter" for name in rename.names if name in contract]
    for name in rename.names.values():
        for wrong, why in ((name in KEYWORDS, "a keyword"), (name in macros, "a macro"),
                           (name in words, f"already in the file of {rename.module}"),
                           (name in seen, f"visible from {seen.get(name)}")):
            if wrong:
                problems.append(f"{name}: the new name is {why}")
    return problems


def uses(names: dict[str, str], text: str) -> set[str]:
    """The old names `text` holds as whole words, as the end of a flattened path, or as a register's cell."""
    pattern = rf"(?<![\w$])(?:\w*__DOT__)?({'|'.join(map(re.escape, names))})(?:_reg)?(?![\w$])"
    return set(re.findall(pattern, text))


def reached(text: str, module: str, instances: set[str]) -> str:
    """What a source says about the insides of the module: the steps of the paths into it, and what is bound to it."""
    text, count = "\n".join(code_lines(text)), 1
    owners = "|".join(sorted({module, *instances}))
    bound = [re.sub(r"(?<=[(,])\s*\.\s*\w+", "", part) for part in re.findall(r"\bbind\b[^;]*;", text)
             if re.search(rf"\b(?:{owners})\b", part)]
    while count:
        text, count = re.subn(r"\s*\[[^\[\]]*\]", "", text)
    paths = re.findall(rf"\b(?:{owners})((?:\s*\.\s*[\w$]+)+)", text)
    return "\n".join(bound + paths).replace(".", "\n")


def instances_of(module: str, texts: dict[str, str]) -> set[str]:
    """The names under which the sources instantiate the module, alone or as an array."""
    shape = rf"\b{module}\s*(?:#\s*\(.*?\)\s*)?(\w+)\s*(?:\[[^\]]*\]\s*)*\("
    return {name for user, text in texts.items() if user.endswith((".sv", ".v")) and module in text
            for name in re.findall(shape, "\n".join(code_lines(text)), re.S)}


def user_problems(path: str, after: str, rename: Rename, texts: dict[str, str]) -> list[str]:
    """Every old name that is still used: in a comment of the module, or in a file that names it."""
    comments = "\n".join(piece for piece in PIECE.findall(after) if piece.startswith(("//", "/*")))
    problems = [f"{path}: a comment still says {name}" for name in sorted(uses(rename.names, comments))]
    instances = instances_of(rename.module, texts)
    spoken = "|".join([rename.module, *instances])
    speaks = re.compile(rf"\b(?:{spoken})\b|(?:{spoken})__DOT__")
    matched = set()
    for user, text in texts.items():
        if user == path or not speaks.search(text):
            continue
        if is_hdl(user) or user.endswith(".sv"):    # its own signals are its own: only a path reaches in
            text = reached(text, rename.module, instances)
        for name in sorted(uses(rename.names, text)):
            if (user, name) in rename.elsewhere:
                matched.add((user, name))
            else:
                problems.append(f"{user} still says {name}, now {rename.names[name]}")
    return problems + [f"the row 'elsewhere {user} {name}' matches nothing"
                       for user, name in sorted(rename.elsewhere - matched)]


def judge(path: str, before: str, after: str, rename: Rename, texts: dict[str, str]) -> tuple[list[str], list[str]]:
    """(what refuses the change, what a person should look at); `texts` is every tracked file, by its path."""
    if ODD_BYTES.search((before + after).encode()):
        return ["a carriage return or a macro that makes strings: tools read these in two ways"], []
    old, new = tokens(before), tokens(after)
    wanted = renamed(old, rename)
    hdl = {p: t for p, t in texts.items() if is_hdl(p) and p != path}
    macros = macros_of([before, *hdl.values()])
    problems = text_problems(old, rename, macros)
    if wanted != new:
        at = next((k for k, pair in enumerate(zip(wanted, new)) if pair[0] != pair[1]), min(len(wanted), len(new)))
        problems.append(f"more than the names changed: expected '{' '.join(wanted[at:at + 8])}', "
                        f"found '{' '.join(new[at:at + 8])}'")
    problems += map_problems(before, rename, hdl, macros)
    problems += user_problems(path, after, rename, texts)
    notes = [f"a string says {name}: {word}" for word in new if word.startswith('"')
             for name in sorted(uses(rename.names, word))]
    return problems, notes


def git(*args: str) -> str:
    """The output of one git command in this checkout."""
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, check=True).stdout.decode()


def check(base: str, map_path: Path) -> int:
    """Compare the module of the map with `base`; the exit status."""
    rename = read_map(map_path.read_text(encoding="utf-8"))
    tracked = [p for p in git("ls-files", "-z").split("\0") if p and (REPO / p).is_file()]
    texts = {p: (REPO / p).read_bytes().decode("utf-8", "replace") for p in tracked
             if (REPO / p).resolve() != map_path.resolve() and not p.startswith("docs/history/")}
    paths = [p for p, text in texts.items()
             if is_hdl(p) and re.search(rf"^\s*module\s+{rename.module}\b", text, re.M)]
    if len(paths) != 1:
        raise MapError(f"{rename.module} is declared in {len(paths)} files under hdl/")
    problems, notes = judge(paths[0], git("show", f"{base}:{paths[0]}"), texts[paths[0]], rename, texts)
    changed = [p for p in git("diff", "--no-renames", "--name-only", base).splitlines() if is_hdl(p)]
    problems += [f"{p} changed too: one module, one map" for p in changed if p != paths[0]]
    print(f"{paths[0]}: {'REFUSED' if problems else 'only names changed'}, {len(rename.names)} names")
    for line in problems + notes:
        print(f"  {line}")
    return 1 if problems else 0


# ---- the self-test ------------------------------------------------------------------------------------------------

SAMPLE = '''`define TICK(x) (x)
module m import p::*; #(parameter int N_P = 4) (
  input wire clk_i,   //! the clock
  output logic y_o    //! the sum
);
  logic [3:0] cnt_r;  // cnt_r counts down
  logic       hit_w, odd_r;
  localparam int DEPTH_C = 4, WIDTH_C = $clog2(DEPTH_C);
  typedef enum logic { S_IDLE = 1'b0, S_RUN } state_t;
  typedef struct packed { logic high; logic low; } pair_t;
  state_t state_r;
  p::row_t [1:0] row_r;
  (* keep = "true" *) logic full_w;
  function automatic state_t next_f(input state_t from_i);
    return from_i == S_RUN ? S_IDLE : S_RUN;
  endfunction
`ifdef SIM_ONLY
  assign full_w = `FULL;
`endif
  assign hit_w = cnt_r == 4'd0 && !odd_r;
  always_ff @(posedge clk_i) begin : count
    cnt_r <= hit_w ? 4'(N_P) : cnt_r - 1'b1;
    odd_r <= `TICK(cnt_r[0]);
  end
  sub u_sub (.hit_w (hit_w), .y_o);
  sub u_two [1:0] (.hit_w (odd_r));
  initial $display("hit_w %b", hit_w);
endmodule
'''
AROUND = {
    "hdl/p.sv": "package p;\n  localparam int LIMIT_C = 3;\nendpackage\n",
    "hdl/top.sv": "module top;\n  logic near_w, hit_w;\n  m u_m (.clk_i(near_w), .y_o());\nendmodule\n",
    "hdl/macros.svh": "`define WIDE 3\n`define FULL (full_w \\\n  && 1'b1)\n",
    "tb/m/sim.cpp": "top->rootp->top__DOT__u_m__DOT__zero_w;",
    "tb/other/sim.cpp": "int hit_w = 0;",
}
GOOD = "module m\nhit_w zero_w\n"
#: (arm, map, edits of the module after the rename, edits of the files around it, a text of the refusal or None)
CASES = (
    ("a signal renamed in the module and its bench", GOOD, (), {}, None),
    ("a line aligned again", GOOD, (("assign zero_w =", "assign  zero_w   ="),), {}, None),
    ("a macro that makes strings", GOOD, (("  assign", "`define S(x) `\"x`\"\n  assign"),), {}, "makes strings"),
    ("a second change beside the name", GOOD, (("4'd0", "4'd1"),), {}, "more than the names changed"),
    ("the name of the instance's port renamed too", GOOD, ((".hit_w (", ".zero_w ("),), {}, "more than the names"),
    ("two operators joined", GOOD, (("4'd0 && !", "4'd0 & & !"),), {}, "more than the names changed"),
    ("a port", "module m\nclk_i clock_i\n", (), {}, "clk_i: a port or a parameter"),
    ("a parameter", "module m\nN_P COUNT_P\n", (), {}, "N_P: a port or a parameter"),
    ("a block", "module m\ncount count_down\n", (), {}, "count: a block or an instance"),
    ("an instance", "module m\nu_sub u_child\n", (), {}, "u_sub: a block or an instance"),
    ("an argument of a macro", "module m\ncnt_r left_r\n", (), {}, "cnt_r: in the arguments of a macro"),
    ("a name connected without parentheses", "module m\ny_o sum_o\n", (), {}, "y_o: connected as '.name'"),
    ("the module that is instantiated", "module m\nsub sub_fast\n", (), {}, "sub: m does not declare it"),
    ("a package", "module m\np q\n", (), {}, "p: m does not declare it"),
    ("a compiler switch", "module m\nSIM_ONLY SYNTH\n", (), {}, "SIM_ONLY: m does not declare it"),
    ("an attribute", "module m\nkeep kept\n", (), {}, "keep: m does not declare it"),
    ("an array of instances", "module m\nu_two u_pair\n", (), {}, "u_two: m does not declare it"),
    ("a field of a type", "module m\nlow low_bits\n", (), {}, "low: m does not declare it"),
    ("a macro's body", "module m\nfull_w is_full_w\n", (), {}, "full_w: in the body of the macro FULL"),
    ("a type", "module m\nstate_t step_t\n", (), {}, None),
    ("a state", "module m\nS_RUN S_WORK\n", (), {}, None),
    ("a variable of a type", "module m\nstate_r step_r\n", (), {}, None),
    ("a variable of a package's type", "module m\nrow_r line_r\n", (), {}, None),
    ("a function", "module m\nnext_f after_f\n", (), {}, None),
    ("a function's argument", "module m\nfrom_i start_i\n", (), {}, None),
    ("the second constant of a line", "module m\nWIDTH_C BITS_C\n", (), {}, None),
    ("a name the module does not have", "module m\nnot_r zero_w\n", (), {}, "not_r: not a name of m"),
    ("a new name that is a keyword", "module m\nhit_w within\n", (), {}, "within: the new name is a keyword"),
    ("a new name that is a macro", "module m\nhit_w WIDE\n", (), {}, "WIDE: the new name is a macro"),
    ("a new name of the module", "module m\nhit_w odd_r\n", (), {}, "odd_r: the new name is already in"),
    ("a new name of a package", "module m\nhit_w LIMIT_C\n", (), {}, "LIMIT_C: the new name is visible from hdl/p.sv"),
    ("a new name of the parent", "module m\nhit_w near_w\n", (), {}, "near_w: the new name is visible from hdl/top.sv"),
    ("a comment left behind", "module m\nodd_r low_r\n", (("// cnt_r counts", "// odd_r stops it"),), {},
     "a comment still says odd_r"),
    ("a bench left behind", GOOD, (), {"tb/m/sim.cpp": "top__DOT__u_m__DOT__hit_w"}, "tb/m/sim.cpp still says hit_w"),
    ("a constraint on the register's cell left behind", "module m\nodd_r low_r\n", (),
     {"syn/m.xdc": "set_false_path -to [get_cells u_m/odd_r_reg]"}, "syn/m.xdc still says odd_r"),
    ("a path in another module left behind", GOOD, (),
     {"hdl/top.sv": AROUND["hdl/top.sv"].replace("endmodule", "  assign near_w = u_m.hit_w;\nendmodule")},
     "hdl/top.sv still says hit_w"),
    ("a path with an index left behind", GOOD, (),
     {"tb/m/tb.sv": "module tb;\n  m u_m (.clk_i(c));\n  assign x = u_m.g_own[3].hit_w;\nendmodule\n"},
     "tb/m/tb.sv still says hit_w"),
    ("a path into an array of instances left behind", GOOD, (),
     {"tb/m/tb.sv": "module tb;\n  m u_all [1:0] (.clk_i(c));\n  assign x = u_all[0].hit_w;\nendmodule\n"},
     "tb/m/tb.sv still says hit_w"),
    ("a bind left behind", GOOD, (), {"tb/m/bind.sv": "bind m chk u_chk (.a_i(hit_w));\n"},
     "tb/m/bind.sv still says hit_w"),
    ("a bind that reads through a path", GOOD, (),
     {"tb/m/bind.sv": "bind m chk u_chk (.z_i(rst_n), .a_i(g_own[3].g_alloc.hit_w));\n"},
     "tb/m/bind.sv still says hit_w"),
    ("a bind to a port of the same name", GOOD, (), {"tb/m/bind.sv": "bind m chk u_chk (.hit_w(zero_w));\n"}, None),
    ("a name that is another module's, with its row", GOOD + "elsewhere tb/m/sim.cpp hit_w\n", (),
     {"tb/m/sim.cpp": "u_m; hit_w"}, None),
    ("a row that matches nothing", GOOD + "elsewhere tb/m/sim.cpp hit_w\n", (), {}, "matches nothing"),
)


def planted(map_text: str, edits: tuple[tuple[str, str], ...], files: dict[str, str]) -> list[str]:
    """The refusals of the sample with the map applied, then the edits."""
    rename = read_map(map_text)
    old, new = next(iter(rename.names.items()))
    after = re.sub(rf"(?<!\.)\b{old}\b(?! %b)", new, SAMPLE)
    for was, now in edits:
        if was not in after:
            return [f"the plant '{was}' is not in the sample"]
        after = after.replace(was, now, 1)
    return judge("hdl/m.sv", SAMPLE, after, rename, {**AROUND, "hdl/m.sv": after, **files})[0]


def selftest(require_tools: bool = False) -> int:
    """Each planted rename of a sample module is judged as its case says."""
    arms = Arms("signal_rename", require_tools)
    for name, map_text, edits, files, refusal in CASES:
        problems = planted(map_text, edits, files)
        judged = not problems if refusal is None else any(refusal in line for line in problems)
        arms.check(f"{name}: {'passes' if refusal is None else 'refused'}", judged, str(problems))
    wild = SAMPLE.replace(".y_o)", ".*)")
    problems = text_problems(tokens(wild), read_map(GOOD), {})
    arms.check("a module with '.*': refused", any("'.*'" in line for line in problems))
    inside = SAMPLE.replace("`ifdef SIM_ONLY", '`include "pins.svh"\n`ifdef SIM_ONLY')
    problems = text_problems(tokens(inside), read_map(GOOD), {})
    arms.check("a module with an include inside: refused", any("`include" in line for line in problems), str(problems))
    after = re.sub(r"(?<!\.)\bhit_w\b(?! %b)", "zero_w", SAMPLE)
    _, notes = judge("hdl/m.sv", SAMPLE, after, read_map(GOOD), AROUND)
    arms.check("a string with the old name is printed", notes == ['a string says hit_w: "hit_w %b"'], str(notes))
    for name, text in (("two old names for one new one", "module m\na c\nb c\n"),
                       ("a name twice", "module m\na b\na c\n"),
                       ("no module", "a b\n"), ("no name", "module m\n"),
                       ("a row of three names", "module m\na b c\n")):
        try:
            read_map(text)
            arms.check(f"a map with {name}: refused", False)
        except MapError:
            arms.check(f"a map with {name}: refused", True)
    return arms.report()


def main() -> int:
    """Run the comparison or the self-test."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base", metavar="REV", help="the revision the names changed from")
    parser.add_argument("--map", type=Path, help="the map of one module")
    parser.add_argument("--selftest", action="store_true", help="judge the planted renames")
    args = parser.parse_args()
    if args.selftest:
        return selftest()
    if not args.base or not args.map:
        parser.error("--base and --map go together")
    try:
        git("rev-parse", "--verify", "--quiet", f"{args.base}^{{commit}}")
        return check(args.base, args.map)
    except (subprocess.CalledProcessError, MapError, OSError) as problem:
        print(f"signal_rename: {problem}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
