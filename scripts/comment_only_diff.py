#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Prove that a comments-only change to SystemVerilog changed no code.

Why this exists. The HDL simplification moves the history out of source
comments and into docs/design/, region by region. Such a pull request touches
thousands of comment lines, and one changed token among them would be easy to
miss in review. Its proof is that the sources with their ordinary comments
removed are byte-identical. Three kinds of comment are not ordinary and count as
code: pragmas (`/* verilator public_flat_rd */`, `// verilator lint_off WIDTH`),
which change what the tools build, `//!` port documentation, which the port
contract gates read, and SPDX licence lines.

How it works. Each changed `.sv`, `.svh` or `.v` file is read at the base
revision and in the working tree and compared twice; both must agree.

1. Bytes. A small scanner walks code, string literals, escaped identifiers
   (`\\name` up to white space, so `\\foo//tag` is one name and not a comment)
   and comments. Ordinary comments are removed. A line that held only comments
   is dropped; a comment at the end of a line goes with the spaces before it; a
   comment between two pieces of code leaves one space, so `a&/*x*/&b` never
   becomes `&&`. Everything else, indentation, trailing spaces and blank lines
   included, must be byte for byte the same.
2. Preprocessed text. Both versions go through Verilator's preprocessor
   (`verilator -E -P`, a real SystemVerilog lexer) with the include directories
   and defines of a build record. This catches what the source bytes hide:
   removing a comment line moves every later `__LINE__`. Trailing white space
   and blank lines of the output are dropped, then the lines must be equal.
3. Line numbers. The preprocessor shows only the branches active for
   Verilator, so a `__LINE__` under `ifndef VERILATOR` stays hidden from layer
   2 although synthesis reads it. When removing comments moves code to another
   line, the change is refused if `__LINE__` appears anywhere it could be read
   from: either version of the file, every HDL file git lists, every file under
   the record's include directories or the file's own directory, the record's
   sources and its defines. No HDL in the tree uses it, so a real comment change
   passes; one that does needs a netlist comparison instead.

The tool fails closed. A file the preprocessor cannot read (an unterminated
string, a missing include), or one that still uses a macro it could not expand,
is refused, because its meaning depends on text this tool did not see. A file
added or deleted is a difference. Paths come from `git diff -z`, so a file with
a non-ASCII name is compared and not skipped.

Usage:

    syn/yosys/run.sh --emit milan_datapath > /tmp/dp.record
    python3 scripts/comment_only_diff.py --record /tmp/dp.record --base "$(git merge-base origin/dev-soft-core HEAD)"
    python3 scripts/comment_only_diff.py --record /tmp/dp.record --base <rev> hdl/milan/milan_datapath.sv
    python3 scripts/comment_only_diff.py --selftest

Exit 0 = no code changed; 1 = a code change, an added or a deleted file;
2 = refused: git, the preprocessor or a file read failed, a macro was left
unexpanded, or code moved line where `__LINE__` could read it.
"""

from __future__ import annotations

import argparse
import io
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from proof_selftest import Arms  # noqa: E402

_SOURCE_SUFFIXES = (".sv", ".svh", ".v")
_PRAGMA_WORDS = (
    "verilator",
    "synopsys",
    "synthesis",
    "pragma",
    "translate_off",
    "translate_on",
    "lint_off",
    "lint_on",
)
#: Compiler directives the preprocessor passes through on purpose; any other
#: backtick word left in its output is a macro it could not expand.
_PASSED_DIRECTIVES = frozenset({
    "begin_keywords", "celldefine", "default_nettype", "end_keywords", "endcelldefine", "line",
    "nounconnected_drive", "pragma", "resetall", "timescale", "unconnected_drive",
})
_REMOVED = "\x00"
_WHITE = " \t\r\f\v\n"
_REMOVED_RUN = re.compile(r"[ \t]*\x00[ \t\x00]*")
_STRING_OR_ESCAPED = re.compile(r'"(?:\\.|[^"\\\n])*"|\\\S+')
_MACRO_USE = re.compile(r"`([A-Za-z_][A-Za-z0-9_$]*)")
_HDL_SUFFIXES = (".sv", ".svh", ".v", ".vh")
#: Searched as bytes and in comments too: a stricter search can only refuse more.
_LINE_MACRO = b"__LINE__"


class Refused(Exception):
    """A file whose meaning this tool cannot establish."""


def _comment_is_kept(comment: str) -> bool:
    """Whether a comment is port documentation, a licence line or a pragma, all of which count as code."""
    if comment.startswith("//!") or "SPDX-" in comment:
        return True
    if comment.startswith("//"):
        body = comment[2:]
    elif comment.startswith("/*"):
        body = comment[2:-2] if comment.endswith("*/") else comment[2:]
    else:
        return False
    body = body.lstrip(" \t")
    for word in _PRAGMA_WORDS:
        if not body.startswith(word):
            continue
        end = len(word)
        if end == len(body) or not (body[end].isalnum() or body[end] == "_"):
            return True
    return False


@dataclass
class _Stripper:
    """Copy SystemVerilog line by line, replacing each ordinary comment by one marker.

    A marker stands where a comment was until `_tidy` decides what the
    comment's removal leaves: nothing, the indentation, or one space."""

    text: str
    index: int = 0
    line: int = 1
    buffer: list[str] = field(default_factory=list)
    start: int = 1
    lines: list[tuple[int, str]] = field(default_factory=list)

    def put(self, chunk: str) -> None:
        """Copy text; each line break closes an output line."""
        for char in chunk:
            if char == "\n":
                self.lines.append((self.start, "".join(self.buffer)))
                self.buffer = []
                self.line += 1
                self.start = self.line
            else:
                self.buffer.append(char)

    def string(self) -> None:
        """A string literal, escapes and continued lines included, copied whole."""
        end = self.index + 1
        while end < len(self.text) and self.text[end] not in '"\n':
            end += 2 if self.text[end] == "\\" else 1
        self.put(self.text[self.index:end + 1])
        self.index = end + 1

    def backslash(self) -> None:
        """A line continuation (backslash, line break) or an escaped identifier up to white space."""
        end = self.index + 1
        if self.text.startswith(("\n", "\r\n"), end):
            end = self.text.index("\n", end)
        while end < len(self.text) and self.text[end] not in _WHITE:
            end += 1
        self.put(self.text[self.index:end])
        self.index = end

    def comment(self) -> None:
        """A line or block comment: kept ones are copied, the rest become one marker."""
        if self.text.startswith("//", self.index):
            end = self.text.find("\n", self.index)
            end = len(self.text) if end < 0 else end - (self.text[end - 1] == "\r")
        else:
            end = self.text.find("*/", self.index + 2)
            end = len(self.text) if end < 0 else end + 2
        body = self.text[self.index:end]
        if _comment_is_kept(body):
            self.put(body)
        else:
            self.buffer.append(_REMOVED)
            self.line += body.count("\n")
        self.index = end

    def run(self) -> list[tuple[int, str]]:
        """Scan the whole text into (first source line, text) pairs."""
        while self.index < len(self.text):
            char = self.text[self.index]
            if char == '"':
                self.string()
            elif char == "\\":
                self.backslash()
            elif self.text.startswith(("//", "/*"), self.index):
                self.comment()
            else:
                self.put(char)
                self.index += 1
        if self.buffer:
            self.lines.append((self.start, "".join(self.buffer)))
        return self.lines


def _tidy(line: str) -> str | None:
    """What a line keeps once its comment markers go, or None when it held only comments."""
    if _REMOVED not in line:
        return line
    if not line.replace(_REMOVED, "").strip(" \t\r"):
        return None

    def replace(match: re.Match[str]) -> str:
        """Nothing at the line's end, the indentation at its start, one space between code."""
        if not line[match.end():].strip("\r"):
            return ""
        if not line[:match.start()].strip(" \t"):
            run = match.group(0)
            return run[:len(run) - len(run.lstrip(" \t"))]
        return " "

    return _REMOVED_RUN.sub(replace, line)


def stripped_lines(text: str) -> list[tuple[int, str]]:
    """The source without its ordinary comments, as (source line, text) pairs."""
    kept = ((number, _tidy(line)) for number, line in _Stripper(text).run())
    return [(number, line) for number, line in kept if line is not None]


def byte_difference(base_text: str, current_text: str) -> tuple[int, str] | None:
    """The first line that differs once comments are removed, as (line in the current text, text), or None."""
    base, current = stripped_lines(base_text), stripped_lines(current_text)
    for index, (number, line) in enumerate(current):
        if index >= len(base) or base[index][1] != line:
            return number, line
    if len(base) > len(current):
        return (current[-1][0] if current else 1), "<removed: " + base[len(current)][1] + ">"
    return None


@dataclass(frozen=True)
class Settings:
    """How to preprocess: the include directories and defines of a build record."""

    incdirs: tuple[str, ...] = ()
    defines: tuple[str, ...] = ()
    sources: tuple[str, ...] = ()


def read_settings(path: Path) -> Settings:
    """The incdir=, define=, src= and derived= lines of a `run.sh --emit` record."""
    pairs = [line.partition("=")[::2] for line in path.read_text(encoding="utf-8").splitlines()]

    def values(*keys: str) -> tuple[str, ...]:
        """The values of the record lines with one of these keys, in order."""
        return tuple(value for key, value in pairs if key in keys)

    return Settings(values("incdir"), values("define"), values("src", "derived"))


def _unexpanded(lines: list[str]) -> list[str]:
    """Backtick words left in preprocessed code that are not pass-through directives."""
    words = {word for line in lines for word in _MACRO_USE.findall(_STRING_OR_ESCAPED.sub("", line))}
    return sorted(words - _PASSED_DIRECTIVES)


def _preprocess(source: Path, repo_dir: Path, settings: Settings) -> list[str]:
    """One file after Verilator's preprocessor, without blank lines or trailing white space.

    The file is named by its absolute path: Verilator searches the include
    directories before the working directory, so a relative name could read the
    working-tree copy instead. Raises Refused when the preprocessor fails or
    leaves a macro unexpanded."""
    argv = ["verilator", "-E", "-P", f"-I{repo_dir}", *(f"-I{incdir}" for incdir in settings.incdirs),
            *(f"-D{define}" for define in settings.defines), str(source)]
    try:
        result = subprocess.run(argv, capture_output=True, text=True, check=False)
    except OSError as error:
        raise Refused(f"cannot run verilator: {error}") from error
    if result.returncode != 0:
        first = next((line for line in result.stderr.splitlines() if "%Error" in line), result.stderr.strip())
        raise Refused(f"the preprocessor cannot read it: {first}")
    lines = [line.rstrip() for line in result.stdout.splitlines() if line.strip()]
    left = _unexpanded(lines)
    if left:
        raise Refused("macro(s) left unexpanded, defined in text this tool did not see: "
                      + ", ".join(f"`{word}" for word in left))
    return lines


def preprocess_both(base: str, current: str, path: str, repo: Path, settings: Settings) -> tuple[list[str], list[str]]:
    """Both versions preprocessed from the same temporary file, so `__FILE__` reads the same."""
    repo_dir = (repo / path).parent.resolve()
    with tempfile.TemporaryDirectory(prefix="comment_only_diff.") as temp_name:
        source = Path(temp_name) / Path(path).name
        source.write_text(base, encoding="utf-8")
        before = _preprocess(source, repo_dir, settings)
        source.write_text(current, encoding="utf-8")
        return before, _preprocess(source, repo_dir, settings)


def line_shift(base_text: str, current_text: str) -> tuple[int, int] | None:
    """The first code line that removing comments moved, as (base line, current line), or None.

    Called once the bytes are equal, so both texts keep the same code lines."""
    for (before, _), (after, _) in zip(stripped_lines(base_text), stripped_lines(current_text)):
        if before != after:
            return before, after
    return None


def _holding_line_macro(files: list[Path]) -> set[str]:
    """The files among these whose bytes hold `__LINE__`."""
    return {str(entry) for entry in files if entry.is_file() and _LINE_MACRO in entry.read_bytes()}


def _files_under(directory: Path) -> list[Path]:
    """Every file under a directory, at any depth (an include may name a subdirectory), git's own aside."""
    return [entry for entry in directory.rglob("*")
            if entry.is_file() and ".git" not in entry.relative_to(directory).parts]


@dataclass
class LineScope:
    """Where a `__LINE__` could be read from, searched only when code moved line, each part once per run."""

    repo: Path
    settings: Settings
    shared: list[str] | None = None
    by_directory: dict[Path, set[str]] = field(default_factory=dict)

    def _shared(self) -> list[str]:
        """The HDL files git lists, the include directories, the record's sources and its defines."""
        listing = _git(self.repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard").stdout
        names = (name.decode("utf-8") for name in listing.split(b"\0") if name)
        files = [self.repo / name for name in names if name.endswith(_HDL_SUFFIXES)]
        for directory in map(Path, self.settings.incdirs):
            files += _files_under(directory)
        files += [Path(source) for source in self.settings.sources]
        defines = [f"define={define}" for define in self.settings.defines if _LINE_MACRO.decode() in define]
        return sorted(_holding_line_macro(files)) + defines

    def readers(self, path: str) -> list[str]:
        """The files and record defines that hold `__LINE__`, the file's own directory included."""
        if self.shared is None:
            self.shared = self._shared()
        directory = (self.repo / path).parent
        if directory not in self.by_directory:
            self.by_directory[directory] = _holding_line_macro(_files_under(directory))
        return sorted(set(self.shared) | self.by_directory[directory])


def line_refusal(base: str, current: str, path: str, scope: LineScope) -> str | None:
    """Why code moved by removed comments cannot be proven unchanged, or None when it can."""
    moved = line_shift(base, current)
    if moved is None:
        return None
    readers = [path] if _LINE_MACRO.decode() in base + current else scope.readers(path)
    if not readers:
        return None
    return (f"removing comments moves code from line {moved[0]} to line {moved[1]}, and `__LINE__` "
            f"appears in {', '.join(readers[:3])}{' ...' if len(readers) > 3 else ''}; "
            "a branch the preprocessor did not show could read it, so compare the netlists instead")


def lexer_difference(base: list[str], current: list[str]) -> str | None:
    """The first preprocessed line that differs, or None."""
    for index, line in enumerate(current):
        if index >= len(base) or base[index] != line:
            return line
    return None if len(base) == len(current) else "<removed: " + base[len(current)] + ">"


def _base_text(repo: Path, revision: str, path: str) -> str | None:
    """The file's text at the revision, or None when the revision has no such file."""
    exists = subprocess.run(["git", "-C", str(repo), "cat-file", "-e", f"{revision}:{path}"],
                            capture_output=True, check=False)
    if exists.returncode != 0:
        return None
    return _git(repo, "show", f"{revision}:{path}").stdout.decode("utf-8")


def changed_sources(repo: Path, revision: str) -> list[str]:
    """The SystemVerilog and Verilog files that differ between the revision and the working tree.

    NUL-separated: without -z, git quotes a non-ASCII name and the quoted name
    no longer ends in a source suffix, so the file would be skipped unseen."""
    listing = _git(repo, "diff", "--name-only", "-z", revision, "--").stdout
    names = (name.decode("utf-8") for name in listing.split(b"\0") if name)
    return [path for path in names if path.endswith(_SOURCE_SUFFIXES)]


def file_verdict(repo: Path, revision: str, path: str, scope: LineScope) -> str | None:
    """What changed in one file beyond its comments, or None when nothing did; raises Refused."""
    base = _base_text(repo, revision, path)
    current_path = repo / path
    if base is None:
        return "added" if current_path.exists() else None
    if not current_path.exists():
        return "deleted"
    current = current_path.read_text(encoding="utf-8")
    difference = byte_difference(base, current)
    if difference is not None:
        return f"{difference[0]}: code changed: {difference[1]}"
    try:
        line = lexer_difference(*preprocess_both(base, current, path, repo, scope.settings))
    except Refused as error:
        raise Refused(f"{path}: {error}") from error
    if line is not None:
        return f" preprocessed code changed: {line}"
    refusal = line_refusal(base, current, path, scope)
    if refusal is not None:
        raise Refused(f"{path}: {refusal}")
    return None


def compare(repo: Path, revision: str, settings: Settings, paths: list[str] | None = None) -> int:
    """Compare the given files, or every changed source; exit status 0, 1 or 2."""
    try:
        paths = changed_sources(repo, revision) if paths is None else paths
        scope = LineScope(repo, settings)
        verdicts = {path: file_verdict(repo, revision, path, scope) for path in paths}
    except (OSError, UnicodeError, subprocess.CalledProcessError, Refused) as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 2
    changed = {path: verdict for path, verdict in verdicts.items() if verdict is not None}
    for path, verdict in changed.items():
        print(f"{path}:{verdict}" if verdict[0] in "0123456789 " else f"{path}: {verdict}")
    print(f"comment_only_diff: {len(paths)} file(s) compared, {len(changed)} with a code change")
    return 1 if changed else 0


def _quiet_compare(repo: Path, revision: str, paths: list[str] | None,
                   settings: Settings = Settings()) -> tuple[int, str]:
    """Run a comparison, returning its status and everything it printed."""
    output = io.StringIO()
    with redirect_stdout(output), redirect_stderr(output):
        status = compare(repo, revision, settings, paths)
    return status, output.getvalue()


def _git(repo: Path, *arguments: str) -> subprocess.CompletedProcess[bytes]:
    """Run one git command, raising on failure."""
    return subprocess.run(["git", "-C", str(repo), *arguments], check=True, capture_output=True)


#: (name, base text, current text, exit status, text the report must hold): run
#: through the command line in a temporary repository, both layers included.
CLI_CASES = (
    ("comment reworded and a trailing comment removed",
     "module m;\n  // old wording\n  assign a = b; // why\nendmodule\n",
     "module m;\n  // new wording\n  assign a = b;\nendmodule\n", 0, "0 with a code change"),
    ("escaped identifier holding // with its driver inverted",
     "module m(input logic a, output logic y);\n  wire \\foo//tag = a;\n  assign y = \\foo//tag ;\nendmodule\n",
     "module m(input logic a, output logic y);\n  wire \\foo//tag = ~a;\n  assign y = \\foo//tag ;\nendmodule\n",
     1, "demo.sv:2: code changed:   wire \\foo//tag = ~a;"),
    ("comment line removed above __LINE__",
     "module m;\n  // note\n  localparam int L = `__LINE__;\nendmodule\n",
     "module m;\n  localparam int L = `__LINE__;\nendmodule\n", 1,
     "preprocessed code changed:   localparam int L = 2;"),
    ("comment line removed above code, nothing reading line numbers",
     "module m;\n  // note\n  assign a = b;\nendmodule\n", "module m;\n  assign a = b;\nendmodule\n", 0,
     "0 with a code change"),
    ("trailing spaces added", "module m;\n  assign a = b;\nendmodule\n", "module m;\n  assign a = b;  \nendmodule\n",
     1, "demo.sv:2: code changed:   assign a = b;  "),
    ("line re-indented", "module m;\n  assign a = b;\nendmodule\n", "module m;\n    assign a = b;\nendmodule\n",
     1, "demo.sv:2: code changed:     assign a = b;"),
    ("unterminated string", 'module m;\n  // x\n  assign s = "abc;\nendmodule\n',
     'module m;\n  assign s = "abc;\nendmodule\n', 2, "the preprocessor cannot read it"),
    ("macro defined elsewhere", "module m;\n  // x\n  assign a = `OTHER_FILE;\nendmodule\n",
     "module m;\n  assign a = `OTHER_FILE;\nendmodule\n", 2,
     "left unexpanded, defined in text this tool did not see: `OTHER_FILE"),
)


def _commit(repo: Path, path: str, text: str) -> None:
    """Commit one file to the temporary repository."""
    (repo / path).write_text(text, encoding="utf-8")
    _git(repo, "add", path)
    _git(repo, "-c", "user.name=Comment Selftest", "-c", "user.email=comment-selftest@example.invalid",
         "commit", "-q", "--allow-empty", "-m", path)


def _cli_arms(arms: Arms) -> None:
    """Each command-line case against a temporary git repository, then an added file."""
    with tempfile.TemporaryDirectory(prefix="comment_only_diff_selftest.") as temp_name:
        repo = Path(temp_name)
        _git(repo, "init", "-q")
        for name, base, current, status, expected in CLI_CASES:
            _commit(repo, "demo.sv", base)
            (repo / "demo.sv").write_text(current, encoding="utf-8")
            got, output = _quiet_compare(repo, "HEAD", ["demo.sv"])
            arms.check(f"CLI: {name} gives exit {status}", got == status and expected in output,
                       f"exit {got}: {output.strip()}")
        (repo / "new.sv").write_text("module n;\nendmodule\n", encoding="utf-8")
        got, output = _quiet_compare(repo, "HEAD", ["new.sv"])
        arms.check("CLI: an added file gives exit 1", got == 1 and "new.sv: added" in output, f"exit {got}: {output}")


#: A comment line removed above a `__LINE__` that only synthesis reads: Verilator
#: preprocesses the other branch, so the first two layers see no change.
HIDDEN_LINE = ("module m(output wire [31:0] y);\n// comment\n`ifndef VERILATOR\nassign y = `__LINE__;\n"
               "`else\nassign y = 0;\n`endif\nendmodule\n")
HIDDEN_LINE_CUT = HIDDEN_LINE.replace("// comment\n", "")
#: The same, with the `__LINE__` behind a macro of another file.
HEADER_LINE = HIDDEN_LINE.replace("`__LINE__", "`HERE").replace("module", '`include "lines.svh"\nmodule', 1)


def _line_arms(arms: Arms) -> None:
    """Code moved line where `__LINE__` could read it is refused; a non-ASCII name is not skipped."""
    with tempfile.TemporaryDirectory(prefix="comment_only_diff_lines.") as temp_name:
        repo = Path(temp_name)
        _git(repo, "init", "-q")
        record = repo / "demo.record"
        record.write_text(f"top=m\ndefine=SYNTHESIS\nsrc={repo / 'demo.sv'}\n", encoding="utf-8")
        _commit(repo, "demo.sv", HIDDEN_LINE)
        (repo / "demo.sv").write_text(HIDDEN_LINE_CUT, encoding="utf-8")
        got, output = _quiet_compare(repo, "HEAD", ["demo.sv"], read_settings(record))
        arms.check("CLI: a comment removed above a `__LINE__` only synthesis reads gives exit 2",
                   got == 2 and "from line 3 to line 2, and `__LINE__` appears in demo.sv" in output,
                   f"exit {got}: {output.strip()}")
        _commit(repo, "lines.svh", "`define HERE `__LINE__\n")
        _commit(repo, "demo.sv", HEADER_LINE)
        (repo / "demo.sv").write_text(HEADER_LINE.replace("// comment\n", ""), encoding="utf-8")
        got, output = _quiet_compare(repo, "HEAD", ["demo.sv"], read_settings(record))
        arms.check("CLI: the same through a macro of a header gives exit 2, naming the header",
                   got == 2 and "lines.svh" in output, f"exit {got}: {output.strip()}")
        _commit(repo, "demo.sv", "module m;\nendmodule\n")
        _commit(repo, "m\u00f3d.sv", "module m;\n  assign a = b;\nendmodule\n")
        (repo / "m\u00f3d.sv").write_text("module m;\n  assign a = c;\nendmodule\n", encoding="utf-8")
        got, output = _quiet_compare(repo, "HEAD", None)
        arms.check("CLI: a code change in a file with a non-ASCII name, found by git, gives exit 1",
                   got == 1 and "m\u00f3d.sv:2: code changed" in output, f"exit {got}: {output.strip()}")


#: (name, base text, current text, whether the bytes left after the comments are equal)
TEXT_CASES = (
    ("comment wording only", "module m;\n  // old wording\n  assign a = 1'b1;\nendmodule\n",
     "module m;\n  // new wording\n  assign a = 1'b1;\nendmodule\n", True),
    ("comment moved from the line end to its own line", "assign a = b; // why\n", "// why, reworded\nassign a = b;\n",
     True),
    ("comment moved and code re-indented", "assign a = b; // why\n", "// why, reworded\nassign  a  =  b;\n", False),
    ("multi-line block comment removed", "module m;\n/* first\n   second */\nassign a = 1;\nendmodule\n",
     "module m;\nassign a = 1;\nendmodule\n", True),
    ("inline comment between spaced tokens removed", "assign a = b /* x */ + c;\n", "assign a = b + c;\n", True),
    ("indented comment before code removed", "  /* x */ assign a = b;\n", "  assign a = b;\n", True),
    ("blank line removed with a comment", "// x\n\nassign a = b;\n", "assign a = b;\n", False),
    ("code change beside a comment edit", "// old\nassign a = 1'b1;\n", "// new\nassign a = 1'b0;\n", False),
    ("removed comment joins two tokens", "assign y = a &/*gap*/&b;\n", "assign y = a &&b;\n", False),
    ("escaped identifier holding //", "wire \\foo//tag = a;\n", "wire \\foo//tag = ~a;\n", False),
    ("spacing inside a string", 'assign s = "A  B";\n', 'assign s = "A B";\n', False),
    ("comment marker inside a string", 'assign s = "foo // bar";\n', 'assign s = "foo // baz";\n', False),
    ("line pragma removed", "// verilator lint_off WIDTH\nassign a = 1;\n", "assign a = 1;\n", False),
    ("block pragma removed", "/* verilator public */\nassign a = 1;\n", "assign a = 1;\n", False),
    ("port documentation reworded", "//! port documentation\nmodule m;\n", "//! changed documentation\nmodule m;\n",
     False),
    ("spacing inside port documentation", "//! a  b\nmodule m;\n", "//! a b\nmodule m;\n", False),
    ("licence line removed", "// SPDX-License-Identifier: X\nmodule m;\n", "module m;\n", False),
    ("token moved into a macro body", "`define W 1\n+ 2\n", "`define W 1 + 2\n", False),
    ("continued macro comment removed", "`define W 1 \\\n  + 2 // why\n", "`define W 1 \\\n  + 2\n", True),
)


def selftest(require_tools: bool = False) -> int:
    """Run all comment-only comparison arms and return the shared report status."""
    arms = Arms("comment_only_diff", require_tools)
    for name, base, current, comments_only in TEXT_CASES:
        difference = byte_difference(base, current)
        verdict = "passes" if comments_only else "is refused"
        arms.check(f"bytes: {name} {verdict}", (difference is None) == comments_only, f"difference {difference}")
    after_block = byte_difference("/* a\n b */\nassign a = 1;\n", "/* a */\nassign a = 2;\n")
    arms.check("a change after a removed block comment is reported at its own line",
               after_block == (2, "assign a = 2;"), f"difference {after_block}")
    if arms.needs("CLI arms", "git", "verilator"):
        try:
            _cli_arms(arms)
            _line_arms(arms)
        except (OSError, subprocess.CalledProcessError) as error:
            arms.check("CLI arms ran", False, str(error))
    return arms.report()


def main() -> int:
    """Parse command-line arguments and run the requested operation."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base", metavar="REV", help="git revision to compare against")
    parser.add_argument("--record", metavar="FILE", type=Path,
                        help="`syn/yosys/run.sh --emit` record giving the include directories and defines")
    parser.add_argument("--repo", metavar="DIR", type=Path, default=Path("."), help="repository directory")
    parser.add_argument("--selftest", action="store_true", help="run the self-test arms")
    parser.add_argument("--require-tools", action="store_true", help="make missing self-test tools fail")
    parser.add_argument("paths", nargs="*", metavar="PATH", help="source paths to compare")
    args = parser.parse_args()
    if args.selftest:
        return selftest(args.require_tools)
    if args.base is None:
        parser.error("--base is required unless --selftest is used")
    if shutil.which("verilator") is None:
        print("REFUSED: verilator is not on PATH", file=sys.stderr)
        return 2
    settings = read_settings(args.record) if args.record else Settings()
    return compare(args.repo, args.base, settings, args.paths or None)


if __name__ == "__main__":
    sys.exit(main())
