#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""One parser for SystemVerilog module headers - ports, parameters, comments.

Two code-quality gates read module port lists: the Rule 4 unit-in-the-name
ratchet (scripts/measure_naming.py) and the Rule 5 port-contract gate
(scripts/check_port_contracts.py). Their first versions each carried a private
regex, and review found the same defect in both: a header of the form
`module X import pkg::*; #(...) (...)` ended at the import's `;`, so every
port of every module written that way - 23 of them, all three top-level
integration modules and most of both processors - was invisible. Rule 3 says a
production fact has one definition; the parse of "what ports does this module
declare" is that kind of fact, so it lives here and both gates import it.

What is parsed. For every `module` in a source: the header text from the
keyword to the `;` that closes its port list, with block and ordinary line
comments blanked and `//!` documentation kept. Inside it, each declaration
chunk - starting at `input`/`output`/`inout`, `parameter`/`localparam`, or an
`interface.modport name` port - yields every name it declares, across lines
and shared declarations, with its documentation and whether it is a quantity
(any packed or unpacked dimension, an unsized type such as `int`, a package or
interface type, or a parameter).

Documentation attribution is the bundle rule: a `//!` on a name's own line
documents every name declared on that line; a run of standalone `//!` lines
documents the undocumented names that follow until the bundle ends. Four
things end it, because each is how a port list separates one contract from
the next: a name that carries its own comment; a new standalone `//!` run; a
blank line (an ordinary `//` banner blanks to one), before or after the run;
and the `)(` between the parameter list and the port list, so a comment over
a parameter never becomes a port's contract - unless a fresh `//!` run follows
it. Direction and parameter keywords inside a kept `//!` comment are prose,
not declarations. Function and task arguments inside module bodies are not
boundaries and are never returned.

    from sv_ports import declarations
    for module, name, doc, multibit, kind in declarations(text): ...
    kind in {"port", "param", "iface"}; doc == "" when undocumented
"""

import re

#: A comment or a string, whichever starts first: `// hdl/*.sv` opens no block comment, "//" no line comment.
_NOT_CODE = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"', re.S)
#: `module` is a reserved word, so each one in code starts a header; group 1 is empty where no plain name follows.
_MODULE = re.compile(r"\b(?:macro)?module\b(?:\s+(?:automatic|static)\b)?(?:\s+([A-Za-z_]\w*))?")
_DIRECTION = re.compile(r"\b(input|output|inout)\b")
_PARAM_KW = re.compile(r"\b(?:parameter|localparam)\b")
_TYPE_WORDS = {"wire", "logic", "reg", "var", "bit", "int", "integer", "byte",
               "shortint", "longint", "signed", "unsigned", "tri", "real",
               "shortreal", "time", "supply0", "supply1", "type"}
_UNSIZED_TYPES = {"int", "integer", "byte", "shortint", "longint", "real",
                  "shortreal", "time"}
_IDENT = re.compile(r"^[A-Za-z_]\w*$")


def _blank_keep_newlines(m):
    return "".join(c if c == "\n" else " " for c in m.group(0))


def code_only(text: str, keep_docs: bool = False) -> str:
    """`text` with its comments and strings blanked, every offset and line kept; `keep_docs` keeps `//!`."""
    return _NOT_CODE.sub(lambda m: m.group(0) if keep_docs and m.group(0).startswith("//!")
                         else _blank_keep_newlines(m), text)


def _scan_headers(text: str) -> list[tuple[str, str, int]]:
    """Every `module` keyword in code, as `module_headers` returns it; the name is "" where none can be read."""
    code = code_only(text, keep_docs=True)
    out = []
    for m in _MODULE.finditer(code_only(text)):
        i, depth, seen_paren = m.end(), 0, False
        while i < len(code):
            ch = code[i]
            if ch == "(":
                depth += 1; seen_paren = True
            elif ch == ")":
                depth -= 1
            elif ch == ";" and depth == 0:
                # `module X import pkg::*;` - the import's `;` is not the end
                # of the header; the port list follows it
                if not seen_paren and re.search(r"\bimport\b[^;]*$", code[m.end():i]):
                    i += 1
                    continue
                break
            elif ch == "/" and code.startswith("//!", i):
                j = code.find("\n", i)
                i = len(code) if j < 0 else j
                continue
            i += 1
        out.append((m.group(1) or "", code[m.start():i], code[:m.start()].count("\n") + 1))
    return out


def module_headers(text: str) -> list[tuple[str, str, int]]:
    """[(module_name, header_text, line of its `module` keyword)] for each module in `text`.

    The header runs from `module` to the `;` that ends the port list, with strings, block comments and
    ordinary line comments blanked and `//!` comments kept. An attribute before the keyword, a lifetime
    after it and a name on a later line are all read."""
    return [header for header in _scan_headers(text) if header[0]]


def port_list(header: str) -> str:
    """The text inside a header's port list, comments and strings blanked; "" without one, also where the last
    parentheses are a parameter list's."""
    code = code_only(header)
    end, depth = code.rfind(")"), 0
    for i in range(end, -1, -1):
        depth += (code[i] == ")") - (code[i] == "(")
        if depth == 0:
            return "" if code[:i].rstrip().endswith("#") else code[i + 1:end]
    return ""


def _entries(ports: str) -> int:
    """The entries of a port list: the texts between the commas that stand in no bracket."""
    depth, commas = 0, 0
    for ch in ports:
        depth += (ch in "([{") - (ch in ")]}")
        commas += ch == "," and depth == 0
    return commas + 1 if ports.strip() else 0


def unreadable_headers(text: str) -> list[int]:
    """The line of each `module` whose name or ports cannot be read: an escaped or macro name, or a port list with
    another number of entries than the names read from it, so that no port is left out of a count."""
    return [line for name, header, line in _scan_headers(text)
            if not name or _entries(port_list(header)) != sum(
                kind != "param" for *_, kind in _header_declarations(name, header))]


#: An `interface.modport name` port: first on its line, or first after the list's opening or a comma.
_IFACE_PORT = re.compile(r"(?:^|[(,])\s*([A-Za-z_]\w*\.[A-Za-z_]\w*)\s+[A-Za-z_]\w*", re.M)


def _split_decls(header):
    """Split a header into declaration chunks: each starts at a direction or
    parameter keyword, or at an `interface.modport name` port, and runs to the
    next such start. Returns (preamble, [(kind, chunk)]) with kind in
    {'port', 'param', 'iface'}; the preamble is the text before the first
    declaration, where a group `//!` comment may already be in force."""
    # a direction or parameter keyword inside a kept `//!` comment is prose
    # ("the output of ...", "the parameter exists so ..."), not a declaration;
    # blanking the comment text keeps every offset where it was
    code = re.sub(r"//![^\n]*", lambda m: " " * len(m.group(0)), header)
    marks = [(m.start(), "port") for m in _DIRECTION.finditer(code)]
    marks += [(m.start(), "param") for m in _PARAM_KW.finditer(code)]
    marks += [(m.start(1), "iface") for m in _IFACE_PORT.finditer(code)]
    marks.sort()
    chunks = []
    for k, (pos, kind) in enumerate(marks):
        end = marks[k + 1][0] if k + 1 < len(marks) else len(header)
        chunks.append((kind, header[pos:end]))
    preamble = header[:marks[0][0]] if marks else header
    return preamble, chunks


def _group_comment_in(text):
    """The last run of consecutive standalone `//!` lines in `text`, joined,
    or None."""
    found, run = None, []
    for line in text.split("\n")[:-1]:             # the tail is the next line's indent
        if "//!" in line and not line.split("//!", 1)[0].strip():
            run.append(line.split("//!", 1)[1].strip())
            found = " ".join(run)
        elif line.strip():
            run = []
        elif run:
            run, found = [], None                  # a blank line ends the bundle
    return found


def _chunk_comments(lines):
    """The `//!` comments a chunk carries, and the chunk with them removed.

    Returns (code_lines, docs_by_line, group_after, gap_after_code):
    `docs_by_line` maps a line index to the comment written beside the code on
    that line, `group_after` is the standalone `//!` run this chunk leaves in
    force, and `gap_after_code` records the blank line that ends a bundle.

    Standalone `//!` lines inside the chunk are group comments for what
    follows; a blank line ends a bundle whether it comes after the names or
    after such a run, because a blank line is how a port list separates one
    bundle from the next. The chunk's last line is the next declaration's
    indentation, not a blank line.
    """
    docs_by_line, group_after = {}, None
    code_lines = []
    run = []
    seen_code, gap_after_code = False, False
    for ln, line in enumerate(lines):
        if "//!" in line:
            code, doc = line.split("//!", 1)
            if not code.strip():
                run.append(doc.strip())            # standalone: applies to what follows
                group_after = " ".join(run)
                code_lines.append("")
                continue
            run = []
            docs_by_line[ln] = doc.strip()
            code_lines.append(code)
            seen_code = True
        else:
            if line.strip():
                run = []
                seen_code = True
            elif ln < len(lines) - 1:
                run = []
                if group_after is not None:
                    group_after, gap_after_code = None, False
                elif seen_code:
                    gap_after_code = True
            code_lines.append(line)
    return code_lines, docs_by_line, group_after, gap_after_code


def _chunk_names(kind, code_lines):
    """The names one declaration chunk declares, and whether it is a quantity.

    Returns (names, line_of, multibit): the declared names in source order,
    the line index each name's token sits on - the declaration's own line is
    the line of its first name, and a same-line `//!` documents every name
    declared on that line - and whether the declaration carries any packed or
    unpacked dimension, an unsized or user type, or is a parameter."""
    joined = "\n".join(code_lines)
    # strip the closing `)` of a port list and any default value
    joined = joined.replace(")", " ").replace("(", " ")
    if kind != "iface":
        kw = _DIRECTION if kind == "port" else _PARAM_KW
        joined = kw.sub(" ", joined, count=1)
    # dimensions: packed before the name, unpacked after it; record presence
    has_dims = bool(re.search(r"\[[^\]]*\]", joined))
    joined_nodims = re.sub(r"\[[^\]]*\]", " ", joined)
    # split names by comma, keep track of which line each piece starts on
    names, line_of = [], {}
    pieces = joined_nodims.split(",")
    offset = 0
    first_piece_typed = None
    for idx, piece in enumerate(pieces):
        piece_line = joined_nodims[:offset].count("\n")
        offset += len(piece) + 1
        piece = piece.split("=")[0]                       # default value
        toks = [t for t in piece.replace("\n", " ").split() if t]
        if not toks:
            continue
        if idx == 0:
            ident_toks = [t for t in toks if _IDENT.match(t) or "::" in t or "." in t]
            if not ident_toks:
                continue
            name = ident_toks[-1]
            typ = [t for t in ident_toks[:-1] if t not in _TYPE_WORDS]
            first_piece_typed = (bool(typ) or any(t in _UNSIZED_TYPES for t in ident_toks[:-1]))
        else:
            ident_toks = [t for t in toks if _IDENT.match(t)]
            if not ident_toks:
                continue
            name = ident_toks[-1]
        if not _IDENT.match(name):
            continue
        # the name's own line: the line on which the name token sits
        name_line = piece_line + piece[:piece.rfind(name)].count("\n") if name in piece else piece_line
        names.append(name)
        line_of[name] = name_line
    multibit = has_dims or bool(first_piece_typed) or kind in ("param", "iface")
    return names, line_of, multibit


def _parse_chunk(kind, chunk, carried_doc):
    """Parse one declaration chunk into [(name, doc, multibit)].

    `carried_doc` is a standalone `//!` group comment still in force; the
    return also carries the group comment this chunk leaves in force and
    whether that comment is fresh (written after this declaration)."""
    code_lines, docs_by_line, group_after, gap_after_code = _chunk_comments(
        chunk.split("\n"))
    names, line_of, multibit = _chunk_names(kind, code_lines)
    rows, any_own = [], False
    for name in names:
        ln = line_of[name]
        doc = docs_by_line.get(ln)
        if doc is None and docs_by_line and len(names) == 1:
            # one name, one declaration: its trailing comment may sit on the
            # last line of a declaration split across lines
            doc = docs_by_line.get(max(docs_by_line))
        own = doc is not None
        any_own |= own
        rows.append((name, (doc if own else carried_doc) or "", multibit, own))
    # what stays in force for the next declaration: a standalone `//!` after
    # this one starts a new bundle; a declaration with its own comment, or a
    # blank line after it, ends the bundle; otherwise the group comment carries
    # on. The third value says whether what carries on was written after this
    # declaration (fresh) rather than inherited through it.
    if group_after is not None:
        return rows, group_after, True
    if any_own or gap_after_code:
        return rows, None, False
    return rows, carried_doc, False


def _header_declarations(module: str, header: str) -> list[tuple[str, str, str, bool, str]]:
    """What `declarations` returns, for one header."""
    out = []
    preamble, chunks = _split_decls(header)
    carried, fresh, last_kind = _group_comment_in(preamble), True, None
    for kind, chunk in chunks:
        # the `)(` between the parameter list and the port list ends a
        # bundle: a comment inherited through a parameter is not a port's
        # contract, nor a port's a parameter's - unless a fresh `//!` run
        # was written after it
        if last_kind is not None and not fresh and (kind == "param") != (last_kind == "param"):
            carried = None
        rows, carried, fresh = _parse_chunk(kind, chunk, carried)
        last_kind = kind
        for name, doc, multibit, _own in rows:
            out.append((module, name, doc, multibit, kind))
    return out


def declarations(text: str) -> list[tuple[str, str, str, bool, str]]:
    """[(module, name, doc, multibit, kind)] for every port/parameter in `text`."""
    return [row for module, header, _ in module_headers(text) for row in _header_declarations(module, header)]
