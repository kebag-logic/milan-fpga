#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Show that a pull request changed only free comments in the HDL files under hdl/.

Why this exists. A change of comments (docs/testing/REFACTOR_PROOFS.md, "Readable modules") must not touch the code.
Some comments are not free: a tool reads them.

A changed file passes when:

1. The code is the same, word by word, without its free comments. A comment with a word of TOOL_WORDS is code here, so
   it stays as it is and where it is. That also holds prose with such a word: a false refusal, on purpose.
2. Verilator's preprocessor gives the same text for both. This judges the first step's reading of what a comment is.
3. A `define over more than one line is the same, byte for byte: a comment line in it can end it.
4. It holds no byte that the steps above and a tool could read apart (ODD_BYTES, or no UTF-8), before or after.

One limit: a `" that comes from a header is not seen in the file that uses its macro. No header has one today.

Every `//!` line that changed, or that now stands before another line of code, is printed with that code: it can be the
contract of a port, so a person must read it.

Usage:

    python3 scripts/comment_change.py --base origin/dev-soft-core
    python3 scripts/comment_change.py --selftest

Exit 0 = only free comments changed; 1 = a file is refused; 2 = the base or Verilator cannot be read.
"""

from __future__ import annotations

import argparse
import io
import re
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
from difflib import unified_diff
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))

from hdl_size_ratchet import SUFFIXES  # noqa: E402
from proof_selftest import Arms  # noqa: E402

#: A string, an escaped name, a line comment or a block comment. A `//` inside the first two is not a comment.
PIECE = re.compile(r'"(?:\\.|[^"\\\n])*"|\\[!-~]+|//[^\n]*|/\*.*?\*/', re.S)
#: The words by which tools know a comment for theirs. No tool looks for "Vivado" or "Yosys", so those are free.
TOOL_WORDS = re.compile(
    r"verilator|synthesis|synopsys|spdx|pragma|lint|coverage|translate_o|xilinx|altera|cadence|ambit", re.I)
CONTINUED_DEFINE = re.compile(r"^[^\n]*`define\b(?:[^\n]*\\\n)+[^\n]*", re.M)
#: A carriage return ends a line for some tools only; `" makes a string of a macro's argument, comments included.
ODD_BYTES = re.compile(rb'\r|`"')


def code_words(text: str) -> list[str]:
    """The code of `text`, cut at blanks, then each string and each comment a tool reads, as they stand."""
    kept = []

    def mark(match: re.Match[str]) -> str:
        """A mark that code cannot hold in the place of a kept piece, blanks in the place of a free comment."""
        piece = match.group(0)
        if piece[0] in '"\\' or TOOL_WORDS.search(piece):
            kept.append(piece)
            return ' "" ' if piece[0] in '"\\' else " // "
        return "\n" * piece.count("\n") or " "

    words = []
    for line in PIECE.sub(mark, text).split("\n"):
        # A directive and some waivers hold for their line, so its start and end count too.
        words += ["<line>", *line.split(), "<end>"] if "`" in line or "//" in line else line.split()
    return words + kept


def preprocessed(path: str, text: str, repo: Path) -> list[str]:
    """The words Verilator's preprocessor leaves of `text`, the file at `path`; ValueError when it fails."""
    headers = git(repo, "ls-files", "-z", "--", "hdl/*h").decode().split("\0")[:-1]
    folders = sorted({repo / Path(name).parent for name in (path, *headers)})
    with tempfile.TemporaryDirectory() as scratch:
        copy = Path(scratch) / Path(path).name
        copy.write_text(text, encoding="utf-8")
        run = subprocess.run(["verilator", "-E", "-P", *(f"-I{folder}" for folder in folders), str(copy)],
                             capture_output=True, encoding="utf-8", errors="replace", check=False)
    if run.returncode:
        raise ValueError(f"verilator -E fails on {path}: {run.stderr.strip().splitlines()[:1]}")
    return run.stdout.split()


def difference(old: list[str], new: list[str]) -> str:
    """The first place where two lists of words part."""
    at = next((k for k, pair in enumerate(zip(old, new)) if pair[0] != pair[1]), min(len(old), len(new)))
    return f"'{' '.join(old[at:at + 6])}' became '{' '.join(new[at:at + 6])}'"


def port_texts(text: str) -> list[str]:
    """Every line with a `//!`, and behind a line of comment the line of code that follows it."""
    found, behind = [], ""
    for line in reversed(text.split("\n")):
        code = " ".join(line.split("//")[0].split())
        if "//!" in line:
            found.append(" ".join(line.split()) + ("" if code else f"  [{behind}]"))
        behind = code or behind
    return found[::-1]


def judge(path: str, old_bytes: bytes, new_bytes: bytes, repo: Path = REPO) -> tuple[list[str], list[str]]:
    """(what refuses the change of one file, what a person must look at)."""
    try:
        before, after, odd = old_bytes.decode(), new_bytes.decode(), ODD_BYTES.search(old_bytes + b"\n" + new_bytes)
    except UnicodeDecodeError as error:
        odd = error
    if odd:
        return [f"a byte that tools read in two ways, before or after: {odd}"], []
    problems = []
    for what, old, new in (("the code or a comment a tool reads", code_words(before), code_words(after)),
                           ("Verilator's text", preprocessed(path, before, repo), preprocessed(path, after, repo))):
        if old != new:
            problems.append(f"{what} changed: {difference(old, new)}")
    if CONTINUED_DEFINE.findall(before) != CONTINUED_DEFINE.findall(after):
        problems.append("a `define over more than one line changed")
    notes = [line for line in unified_diff(port_texts(before), port_texts(after), n=0, lineterm="")
             if line[0] in "+-" and line not in ("--- ", "+++ ")]
    return problems, notes


def git(repo: Path, *args: str) -> bytes:
    """The output of one git command in `repo`."""
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True).stdout


def check(base: str, repo: Path = REPO) -> int:
    """Compare every changed HDL file with `base`; the exit status."""
    fields = git(repo, "diff", "--no-renames", "--name-status", "-z", base).decode().split("\0")
    files = [(status, path) for status, path in zip(fields[::2], fields[1::2])
             if path.startswith("hdl/") and path.endswith(SUFFIXES)]
    refused = 0
    for status, path in files:
        problems, notes = [f"the file is not modified but {status}: that is no change of comments"], []
        if status == "M":
            problems, notes = judge(path, git(repo, "show", f"{base}:{path}"), (repo / path).read_bytes(), repo)
        print("\n  ".join([f"{path}: {'REFUSED' if problems else 'only comments changed'}", *problems, *notes]))
        refused += bool(problems)
    print(f"comment change: {len(files)} HDL file(s) differ from {base}, {refused} refused")
    return 1 if refused else 0


# ---- the self-test ------------------------------------------------------------------------------------------------

SAMPLE = r'''// SPDX-License-Identifier: CERN-OHL-W-2.0
`define NEXT(x) x + 1  // one more \
  + 0
/* A meter.
 * SPDX-FileCopyrightText: 2026 Someone */
module m #(
  parameter int CLK_HZ_P = 1  //! clock of the timeout
)(
  input wire clk_i,  //! the clock
  //! the sum, one cycle late;
  //! never low for a stop
  output logic [3:0] y_o
);
  // ---- Era control ----
  logic [3:0] n_r /* verilator public_flat_rd */;
  logic [3:0] z_r /* the last */;
  logic \a//b ;
  /* Verilator lint_off WIDTH */
  always_ff @(posedge clk_i) n_r <= n_r + 1;  // one more
  always_ff @(posedge clk_i) z_r <= n_r /* now */ + 1;  // one more
  // synthesis translate_off
  initial $display("see // %d /* not  a comment */", CLK_HZ_P);
  // synthesis translate_on
`define DRIVE \
  assign y_o = 0;
  assign y_o = n_r;
endmodule
'''
CODE, TOOL, DEFINE = "the code", "a comment a tool reads", "a `define over more than one line"
ODD = "a byte that tools read in two ways"
CLK, Y_O = "input wire clk_i,", "  [output logic [3:0] y_o]"
#: (arm, text of the sample, its replacement, a text of the refusal, or None when the change must pass)
CASES = (
    ("a heading reworded", "// ---- Era control ----", "// Measurement restart", None),
    ("a comment removed at the end of a line", "n_r + 1;  // one more", "n_r + 1;", None),
    ("a comment removed inside a line", "n_r /* now */ + 1", "n_r + 1", None),
    ("a port text reworded", "//! the clock\n", "//! the only clock\n", None),
    ("a digit of the code changed", "n_r + 1", "n_r + 2", CODE),
    ("a line of code commented out", "  assign y_o = n_r", "  // assign y_o = n_r", CODE),
    ("a line of code put into a block comment", "  assign y_o = n_r;", "  /* assign y_o = n_r; */", "Verilator's text"),
    ("an escaped name that holds // changed", "\\a//b ", "\\a//c ", CODE),
    ("two words joined where a comment stood", "logic [3:0] n_r", "logic/**/[3:0]n_r", CODE),
    ("a comment inside a string changed", "see // %d", "see %d", CODE),
    ("a blank inside a string removed", "not  a", "not a", CODE),
    ("a public pragma removed", " /* verilator public_flat_rd */", "", TOOL),
    ("a public pragma changed", "public_flat_rd", "public_flat_rw", TOOL),
    ("a free comment turned into a pragma", "/* the last */", "/* Verilator public_flat_rd */", TOOL),
    ("a waiver with a capital letter removed", "  /* Verilator lint_off WIDTH */\n", "", TOOL),
    ("a waiver of another warning", "lint_off WIDTH", "lint_off UNUSED", TOOL),
    ("a waiver moved to the end of a line", "\\a//b ;\n  /* Ver", "\\a//b ;  /* Ver", TOOL),
    ("a synthesis pragma removed", "  // synthesis translate_off\n", "", TOOL),
    ("the licence line removed", "// SPDX-License-Identifier: CERN-OHL-W-2.0\n", "", TOOL),
    ("a licence text inside a banner changed", "2026 Someone", "2026 Another", TOOL),
    ("a comment line put into a `define", "`define DRIVE \\\n", "`define DRIVE \\\n// why\n", DEFINE),
    ("a comment removed from a `define with its backslash", "  // one more \\\n", "\n", DEFINE),
    ("a blank of a pragma turned into its code number", "synthesis translate_off", "synthesis<32>translate_off", TOOL),
    ("a carriage return inside a comment", "// ---- Era", "// ----\r Era", ODD),
    ("a macro that makes strings, its comments included", "// ---- Era control ----", '`define S(x) `"x`"', ODD),
)


def judged(after: str) -> tuple[list[str], list[str]]:
    """The verdict on the sample changed to `after`."""
    return judge("hdl/m.sv", SAMPLE.encode(), after.encode())


def text_arms(arms: Arms) -> None:
    """Each planted change of the sample is judged as its case says."""
    arms.check("the unchanged sample passes with nothing to report", judged(SAMPLE) == ([], []))
    for name, old, new, refusal in CASES:
        after = SAMPLE.replace(old, new, 1)
        problems, _ = judged(after)
        right = not problems if refusal is None else any(refusal in line for line in problems)
        arms.check(f"{name}: {'passes' if refusal is None else 'refused'}", after != SAMPLE and right, str(problems))
    latin = judge("hdl/m.sv", SAMPLE.encode(), SAMPLE.replace("Era", "\u00c9ra").encode("latin-1"))[0]
    arms.check("a byte that is not UTF-8: refused", any(ODD in line for line in latin), str(latin))
    for name, old, new, lines in (
            ("the second line of a port text reversed", "never low", "low",
             [f"-//! never low for a stop{Y_O}", f"+//! low for a stop{Y_O}"]),
            ("a port text removed", "  //! the clock\n", "\n", [f"-{CLK} //! the clock"]),
            ("a port text turned into //", "  //! the clock\n", "  // the clock\n", [f"-{CLK} //! the clock"]),
            ("a port text moved to another port", f"  {CLK}  //! the clock\n  //! the sum, one cycle late;\n",
             f"  //! the sum, one cycle late;\n  {CLK}  //! the clock\n",
             [f"+//! the sum, one cycle late;  [{CLK}]", f"-//! the sum, one cycle late;{Y_O}"])):
        verdict = judged(SAMPLE.replace(old, new))
        arms.check(f"{name}: printed with its code", verdict == ([], lines), str(verdict))


def file_arms(arms: Arms) -> None:
    """Every changed HDL file is judged, whatever its name, and one that is new or gone is refused."""
    with tempfile.TemporaryDirectory() as scratch, redirect_stdout(io.StringIO()):
        repo, verdicts = Path(scratch), []
        files = [repo / "hdl" / name for name in ("m.sv", "\u00b5.sv", "two words.v", "t.vh")]
        files[0].parent.mkdir()
        for file in files:
            file.write_text("wire a = 1; // one\n", encoding="utf-8")
        git(repo, "init", "-q")
        git(repo, "add", "-A")
        git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
        for file in files:
            for text in ("wire a = 1; // the one\n", "wire a = 0; // one\n", "wire a = 1; // one\n"):
                file.write_text(text, encoding="utf-8")
                verdicts.append(check("HEAD", repo))
        files[0].rename(repo / "hdl" / "n.sv")
        git(repo, "add", "-A")
        renamed = check("HEAD", repo)
    arms.check("in each file a comment passes and code is refused, also in a .vh, a name with a blank or a letter "
               "beyond ASCII", verdicts == [0, 1, 0] * len(files), str(verdicts))
    arms.check("a file renamed: refused", renamed == 1)


def selftest(require_tools: bool = False) -> int:
    """Each planted change is judged as its arm says."""
    arms = Arms("comment_change", require_tools)
    if arms.needs("every arm", "verilator", "git"):
        text_arms(arms)
        file_arms(arms)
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
        git(REPO, "rev-parse", "--verify", "--quiet", f"{args.base}^{{commit}}")
        return check(args.base)
    except (subprocess.CalledProcessError, OSError, ValueError) as problem:
        print(f"comment_change: {problem}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
