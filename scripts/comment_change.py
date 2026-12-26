#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Show that a pull request changed only comments in the HDL, and kept the ones that are not free text.

Why this exists. Rules A12 and A13 of the HDL simplification (docs/testing/REFACTOR_PROOFS.md, "Comments") take
history, old measurements and repeated code out of the comments. Such a change must not touch the code, and three
kinds of comment are not free text: a tool or a script reads two of them, and the port list is the module's contract.

What it compares, for every `.sv`, `.svh` and `.v` file under hdl/ that differs from --base:

1. The code. Both versions lose their comments, trailing blanks and empty lines; the rest must be equal, byte for
   byte. A string that holds `//` is code.
2. The comments a tool reads: Verilator, synthesis and vendor pragmas, coverage and lint waivers, and the licence
   lines. They stay in the text of step 1, so one that is lost, changed or moved past a line of code is refused.
3. The `//!` text of a port or a parameter. It may be reworded, and each rewording is printed for the reviewer, but
   a port or parameter that had one must still have one. Any other `//!` is an ordinary comment.
4. The readers of a comment. A mutation campaign finds its place by a line of source, now and then with its comment.
   A line comment that is gone while a script that names the file still quotes it, or its first words, is refused.
   A script that quotes it without naming the file is printed, for a person to judge. A pattern that would match the
   comment is not seen: the gates of docs.yml and the suite of the module say that.

A file added, removed or renamed is refused: that is not a change of comments.

Usage:

    python3 scripts/comment_change.py --base origin/dev-soft-core
    python3 scripts/comment_change.py --selftest

Exit 0 = only free comments changed; 1 = a file is refused; 2 = --base does not resolve.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))

import sv_ports  # noqa: E402
from proof_selftest import Arms  # noqa: E402

HDL_FILE = re.compile(r"^hdl/.*\.(?:sv|svh|v)$")
#: A string, an escaped name, a line comment or a block comment. A `//` inside the first two is not a comment.
PIECE = re.compile(r'"(?:\\.|[^"\\\n])*"|\\[!-~]+|//[^\n]*|/\*.*?\*/', re.S)
#: A comment a tool reads, by its first word. Prose that starts with such a word is held too, which can only refuse.
TOOL_COMMENT = re.compile(
    r"(?://!?|/\*)[\s*]*(?:verilator|synthesis|synopsys|pragma|cadence|xilinx|altera|yosys|slang|coverage"
    r"|verilog_lint|lint_\w+|translate_o\w+|SPDX-[\w-]+)\b")


#: A line comment quoted in a script, up to the end of the string or an escape: `//` and at least four characters.
QUOTED_COMMENT = re.compile(r"""//!?[ -]*\w[^"'\\\n]{3,}""")
#: Where a script that looks for a line of source can stand.
SCRIPT_FILES = ("*.py", "*.sh", "*.tcl", "*.vlt", "*.yml", "*Makefile", "*.mk", "*.json")


def code_lines(text: str) -> list[str]:
    """The lines of `text` without its free comments: code, and the comments a tool reads, in their places."""
    def keep(match: re.Match[str]) -> str:
        """A string and a tool's comment stay; a free comment goes, but not its line ends."""
        piece = match.group(0)
        if piece[0] in '"\\' or TOOL_COMMENT.match(piece):
            return piece
        if piece.startswith("//"):
            # The backslash that carries a macro on to the next line is code, also behind a comment.
            return "\\" if piece.endswith("\\") else ""
        # A block comment between two words separates them, as a blank does.
        return "\n" * piece.count("\n") or " "
    return [line.rstrip() for line in PIECE.sub(keep, text).splitlines() if line.strip()]


def contracts(text: str) -> dict[tuple[str, str], str]:
    """The `//!` text of every port and parameter that has one, by module and name."""
    return {(module, name): " ".join(doc.split())
            for module, name, doc, _multibit, _kind in sv_ports.declarations(text) if doc.strip()}


def compare(before: str, after: str) -> tuple[list[str], list[str]]:
    """(what refuses the change, the port and parameter texts that were reworded)."""
    problems, reworded = [], []
    old, new = code_lines(before), code_lines(after)
    if old != new:
        at = next((k for k, pair in enumerate(zip(old, new)) if pair[0] != pair[1]), min(len(old), len(new)))
        was, now = (lines[at].strip() if at < len(lines) else "(the end of the file)" for lines in (old, new))
        problems.append(f"the code or a comment a tool reads changed: '{was}' became '{now}'")
    had, has = contracts(before), contracts(after)
    for (module, name), text in had.items():
        if (module, name) not in has:
            problems.append(f"{module}: {name} lost its //! text: '{text}'")
        elif has[module, name] != text:
            reworded.append(f"{module}: {name}: '{text}' -> '{has[module, name]}'")
    return problems, reworded


def line_comments(text: str) -> set[str]:
    """Every line comment of `text`, as written."""
    return {piece.rstrip() for piece in PIECE.findall(text) if piece.startswith("//")}


def readers(before: str, after: str, scripts: dict[str, str]) -> list[tuple[str, str]]:
    """(script, quotation) for each quoted line comment of `before`, or its first words, that `after` lacks."""
    still = line_comments(after)
    lost = line_comments(before) - still
    found = []
    for path, text in scripts.items():
        for quoted in sorted({match.strip() for match in QUOTED_COMMENT.findall(text)}):
            if any(piece.startswith(quoted) for piece in lost) and not any(piece.startswith(quoted) for piece in still):
                found.append((path, quoted))
    return found


def tracked_scripts() -> dict[str, str]:
    """The text of every tracked file that could look for a line of source."""
    paths = git("ls-files", "--", *SCRIPT_FILES).splitlines()
    return {path: (REPO / path).read_text(encoding="utf-8", errors="replace") for path in paths}


def git(*args: str) -> str:
    """The output of one git command in this checkout."""
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True, check=True).stdout


def changed_files(base: str) -> list[tuple[str, str]]:
    """(status, path) of every HDL file that differs between `base` and the work tree, a rename as two entries."""
    rows = [line.split("\t") for line in git("diff", "--no-renames", "--name-status", base).splitlines()]
    return [(status, path) for status, path in rows if HDL_FILE.match(path)]


def judge(path: str, before: str, after: str, scripts: dict[str, str]) -> tuple[list[str], list[str]]:
    """(what refuses the change of one file, what a person should look at)."""
    problems, reworded = compare(before, after)
    notes = [f"reworded: {line}" for line in reworded]
    for script, quoted in readers(before, after, scripts):
        found = f"{script} quotes a comment that is gone: '{quoted}'"
        (problems if Path(path).name in scripts[script] else notes).append(found)
    return problems, notes


def check(base: str) -> int:
    """Compare every changed HDL file with `base`; the exit status."""
    refused = 0
    files, scripts = changed_files(base), tracked_scripts()
    for status, path in files:
        problems, notes, size = [f"the file is not modified but {status}"], [], ""
        if status == "M":
            before, after = git("show", f"{base}:{path}"), (REPO / path).read_text(encoding="utf-8")
            problems, notes = judge(path, before, after, scripts)
            size = f", {len(before.splitlines())} to {len(after.splitlines())} lines"
        print(f"{path}: {'REFUSED' if problems else 'only comments changed'}{size}")
        for line in problems + notes:
            print(f"  {line}")
        refused += bool(problems)
    print(f"comment change: {len(files)} HDL file(s) differ from {base}, {refused} refused")
    return 1 if refused else 0


# ---- the self-test ------------------------------------------------------------------------------------------------

SAMPLE = r'''// SPDX-License-Identifier: CERN-OHL-W-2.0
`define NEXT(x) x + 1  // one more \
  + 0
/* A meter. */
module m #(
  //! clock of the timeout
  parameter int CLK_HZ_P = 1
)(
  input wire clk_i,  //! the clock
  //! the sum, one cycle late
  output logic [3:0] y_o
);
  // ---- Era control ----
  //! the count
  logic [3:0] n_r /* verilator public_flat_rd */;
  logic \a//b ;
  /* verilator lint_off WIDTH */
  always_ff @(posedge clk_i) n_r <= n_r + 1;  // one more
  /* verilator lint_on WIDTH */
  // synthesis translate_off
  initial $display("see // %d /* not a comment */", CLK_HZ_P);
  // synthesis translate_on
  assign y_o = n_r;
endmodule
'''

#: (arm, text of the sample, its replacement, a text of the refusal, or None when the change must pass)
CASES = (
    ("a heading reworded", "// ---- Era control ----", "// Measurement restart", None),
    ("a free //! turned into //", "  //! the count\n", "  // the count\n", None),
    ("a free //! removed", "  //! the count\n", "", None),
    ("a trailing comment removed", "n_r + 1;  // one more", "n_r + 1;", None),
    ("a block comment over more lines", "/* A meter. */", "/*\n * A meter\n * of cycles.\n */", None),
    ("a port text reworded", "//! the clock\n", "//! the only clock\n", None),
    ("a digit of the code changed", "n_r + 1", "n_r + 2", "the code"),
    ("a line of code commented out", "  assign y_o", "  // assign y_o", "the code"),
    ("a line of code put into a block comment", "  assign y_o = n_r;", "  /* assign y_o = n_r; */", "the code"),
    ("the comment of a macro line removed", "  // one more \\\n", "  \\\n", None),
    ("the comment of a macro line removed with its backslash", "  // one more \\\n", "\n", "the code"),
    ("an escaped name that holds // changed", "\\a//b ", "\\a//c ", "the code"),
    ("two words joined where a comment stood", "logic [3:0] n_r", "logic/**/[3:0]n_r", "the code"),
    ("a comment inside a string changed", "see // %d", "see %d", "the code"),
    ("a trailing port text removed", "  //! the clock", "", "clk_i lost its //! text"),
    ("a port text turned into //", "  //! the sum", "  // the sum", "y_o lost its //! text"),
    ("a parameter text removed", "  //! clock of the timeout\n", "", "CLK_HZ_P lost its //! text"),
    ("a public pragma removed", " /* verilator public_flat_rd */", "", "a comment a tool reads"),
    ("a public pragma changed", "public_flat_rd", "public_flat_rw", "a comment a tool reads"),
    ("a lint waiver removed", "  /* verilator lint_off WIDTH */\n", "", "a comment a tool reads"),
    ("a waiver of another warning", "lint_off WIDTH", "lint_off UNUSED", "a comment a tool reads"),
    ("a waiver closed later", "  /* verilator lint_on WIDTH */\n  // synthesis translate_off\n",
     "  // synthesis translate_off\n  /* verilator lint_on WIDTH */\n", "a comment a tool reads"),
    ("a synthesis pragma removed", "  // synthesis translate_off\n", "", "a comment a tool reads"),
    ("the licence line removed", "// SPDX-License-Identifier: CERN-OHL-W-2.0\n", "", "a comment a tool reads"),
)


def selftest(require_tools: bool = False) -> int:
    """Each planted change of a sample module is judged as its case says."""
    arms = Arms("comment_change", require_tools)
    arms.check("the unchanged sample passes with nothing to report", compare(SAMPLE, SAMPLE) == ([], []))
    for name, old, new, refusal in CASES:
        after = SAMPLE.replace(old, new, 1)
        problems, _ = compare(SAMPLE, after)
        judged = not problems if refusal is None else any(refusal in line for line in problems)
        arms.check(f"{name}: {'passes' if refusal is None else 'refused'}", after != SAMPLE and judged, str(problems))
    _, reworded = compare(SAMPLE, SAMPLE.replace("//! the clock\n", "//! the only clock\n"))
    gone = SAMPLE.replace("  //! the count\n", "  // how many\n")
    quoting = {"tb/whole.py": '("  //! the count\\n",)', "tb/start.py": 'm.sv ("//! the co",)',
               "tb/code.py": '("n_r + 1;",)'}
    named = [path for path, _ in readers(SAMPLE, gone, quoting)]
    arms.check("a script that quotes a lost comment, or its start, is named", named == ["tb/whole.py", "tb/start.py"],
               str(named))
    problems, notes = judge("hdl/m.sv", SAMPLE, gone, quoting)
    arms.check("only the script that also names the file refuses the change",
               len(problems) == len(notes) == 1 and "start.py" in problems[0] and "whole.py" in notes[0])
    arms.check("a script that quotes a comment still there is not", readers(SAMPLE, SAMPLE, quoting) == [])
    arms.check("a reworded port text is printed", reworded == ["m: clk_i: 'the clock' -> 'the only clock'"])
    return arms.report()


def main() -> int:
    """Run the comparison or the self-test."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--base", metavar="REV", help="the revision the comments changed from")
    mode.add_argument("--selftest", action="store_true", help="judge the planted changes")
    args = parser.parse_args()
    if args.selftest:
        return selftest()
    try:
        git("rev-parse", "--verify", "--quiet", f"{args.base}^{{commit}}")
    except subprocess.CalledProcessError:
        print(f"comment_change: '{args.base}' is not a commit of this checkout", file=sys.stderr)
        return 2
    return check(args.base)


if __name__ == "__main__":
    sys.exit(main())
