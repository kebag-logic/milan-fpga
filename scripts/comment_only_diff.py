#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Prove that a comments-only change to SystemVerilog changed no code.

Why this exists. The HDL simplification moves the history out of source
comments and into docs/design/, region by region. Such a pull request touches
thousands of comment lines, and one changed token among them would be easy to
miss in review. Its proof is that the sources with their ordinary comments
removed are identical. Three kinds of comment are not ordinary and count as code:
pragmas (`/* verilator public_flat_rd */`, `// verilator lint_off WIDTH`), which
change what the tools build, `//!` port documentation, which the port contract
gates read, and SPDX licence lines.

How it works. Each changed `.sv`, `.svh` or `.v` file is read at the base
revision and in the working tree, and split into the tokens a tool reads. A
small scanner walks code, string literals, line comments and block comments, so
`//` inside a string is not a comment. Ordinary comments are dropped but still
separate tokens, so `a&/*x*/&b` stays two tokens and never becomes `&&`. String
literals, pragmas, `//!` lines and SPDX licence lines are tokens kept byte for
byte. White space between tokens is not compared, except a line break that ends
a preprocessor directive, where it ends a macro body. The two token sequences
must be equal; the first differing token is reported with its line number in
the working tree. A file added or deleted is a difference too.

Usage:

    python3 scripts/comment_only_diff.py --base "$(git merge-base origin/dev-soft-core HEAD)"
    python3 scripts/comment_only_diff.py --base <rev> hdl/milan/milan_datapath.sv
    python3 scripts/comment_only_diff.py --selftest

Exit 0 = no code changed; 1 = a code change, an added or a deleted file;
2 = git failed or a file could not be read.
"""

from __future__ import annotations

import argparse
import io
import subprocess
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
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


@dataclass(frozen=True)
class Token:
    """One token of code, with the line it starts on."""

    line: int
    text: str


class _Scanner:
    """Split SystemVerilog into the tokens a tool reads, dropping ordinary comments.

    White space only separates tokens, so re-indenting or reflowing code is not
    a change, but a removed comment separates tokens too: `a&/*x*/&b` is two
    tokens and `a&&b` one. String literals and kept comments are tokens copied
    byte for byte. A line break is a token at the end of a preprocessor
    directive, where it ends a macro body."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.index = 0
        self.line = 1
        self.tokens: list[Token] = []
        self.word = ""
        self.word_line = 1
        self.directive = False
        self.fresh = True

    def emit(self, text: str, line: int) -> None:
        """Append one token; the first token of a line decides whether the line is a directive."""
        if self.fresh:
            self.directive = text.startswith("`")
            self.fresh = False
        self.tokens.append(Token(line, text))

    def end_word(self) -> None:
        """Close the code token being collected, if any."""
        if self.word:
            self.emit(self.word, self.word_line)
            self.word = ""

    def newline(self) -> None:
        """End a line: a directive's end is a token, unless a backslash continues it."""
        self.end_word()
        continued = self.directive and bool(self.tokens) and self.tokens[-1].text.endswith("\\")
        if self.directive and not self.fresh:
            self.tokens.append(Token(self.line, "\n"))
        self.line += 1
        self.fresh = not continued
        self.index += 1

    def string(self) -> None:
        """A string literal, escapes included, as one token."""
        end = self.index + 1
        while end < len(self.text) and self.text[end] not in '"\n':
            end += 2 if self.text[end] == "\\" else 1
        literal = self.text[self.index:end + 1]
        self.emit(literal, self.line)
        self.line += literal.count("\n")
        self.index = end + 1

    def comment(self) -> None:
        """A line or block comment: kept ones become a token, the rest only separate tokens."""
        if self.text.startswith("//", self.index):
            end = self.text.find("\n", self.index)
            end = len(self.text) if end < 0 else end
            body = self.text[self.index:end].rstrip()
        else:
            end = self.text.find("*/", self.index + 2)
            end = len(self.text) if end < 0 else end + 2
            body = self.text[self.index:end]
        if _comment_is_kept(body):
            self.emit(body, self.line)
        self.line += self.text.count("\n", self.index, end)
        self.index = end

    def run(self) -> list[Token]:
        """Scan the whole text."""
        while self.index < len(self.text):
            char = self.text[self.index]
            if char == "\n":
                self.newline()
            elif char in " \t\r\f\v" or self.text.startswith(("//", "/*"), self.index) or char == '"':
                self.end_word()
                if char == '"':
                    self.string()
                elif char in " \t\r\f\v":
                    self.index += 1
                else:
                    self.comment()
            else:
                self.word_line = self.line if not self.word else self.word_line
                self.word += char
                self.index += 1
        self.end_word()
        return self.tokens


def tokens(text: str) -> list[Token]:
    """The tokens of one source text, without its ordinary comments."""
    return _Scanner(text).run()


def _text_difference(base_text: str, current_text: str) -> tuple[int, str] | None:
    """The first token that differs, as (line in the current text, token), or None."""
    base, current = tokens(base_text), tokens(current_text)
    for index, token in enumerate(current):
        if index >= len(base) or base[index].text != token.text:
            return token.line, token.text
    if len(base) > len(current):
        return (current[-1].line if current else 1), "<removed: " + base[len(current)].text + ">"
    return None


def _base_text(repo: Path, revision: str, path: str) -> str | None:
    """The file's text at the revision, or None when the revision has no such file."""
    exists = subprocess.run(["git", "-C", str(repo), "cat-file", "-e", f"{revision}:{path}"],
                            capture_output=True, check=False)
    if exists.returncode != 0:
        return None
    return _git(repo, "show", f"{revision}:{path}").stdout.decode("utf-8")


def changed_sources(repo: Path, revision: str) -> list[str]:
    """The SystemVerilog and Verilog files that differ between the revision and the working tree."""
    listing = _git(repo, "diff", "--name-only", revision, "--").stdout.decode("utf-8")
    return [path for path in listing.splitlines() if path.endswith(_SOURCE_SUFFIXES)]


def file_verdict(repo: Path, revision: str, path: str) -> str | None:
    """What changed in one file beyond its comments, or None when nothing did."""
    base = _base_text(repo, revision, path)
    current = repo / path
    if base is None:
        return "added" if current.exists() else None
    if not current.exists():
        return "deleted"
    difference = _text_difference(base, current.read_text(encoding="utf-8"))
    return None if difference is None else f"{difference[0]}: code changed: {difference[1]}"


def compare(repo: Path, revision: str, paths: list[str] | None = None) -> int:
    """Compare the given files, or every changed source; exit status 0, 1 or 2."""
    try:
        paths = changed_sources(repo, revision) if paths is None else paths
        verdicts = {path: file_verdict(repo, revision, path) for path in paths}
    except (OSError, UnicodeError, subprocess.CalledProcessError) as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 2
    changed = {path: verdict for path, verdict in verdicts.items() if verdict is not None}
    for path, verdict in changed.items():
        print(f"{path}:{verdict}" if verdict[0].isdigit() else f"{path}: {verdict}")
    print(f"comment_only_diff: {len(paths)} file(s) compared, {len(changed)} with a code change")
    return 1 if changed else 0


def _quiet_compare(repo: Path, revision: str, paths: list[str]) -> int:
    """Run a comparison without leaking diagnostics into self-test output."""
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        return compare(repo, revision, paths)


def _git(repo: Path, *arguments: str) -> subprocess.CompletedProcess[bytes]:
    """Run one git command with the self-test's required error behavior."""
    return subprocess.run(
        ["git", "-C", str(repo), *arguments],
        check=True,
        capture_output=True,
    )


def _git_arm(arms: Arms) -> None:
    """Exercise the comparison against a temporary git repository."""
    passed = False
    detail = ""
    try:
        with tempfile.TemporaryDirectory(prefix="comment_only_diff_selftest.") as temp_name:
            repo = Path(temp_name)
            _git(repo, "init", "-q")
            source = repo / "demo.sv"
            original = "module m;\n// old wording\nassign a = 1'b1;\nendmodule\n"
            source.write_text(original, encoding="utf-8")
            _git(repo, "add", "demo.sv")
            _git(
                repo,
                "-c", "user.name=Comment Selftest",
                "-c", "user.email=comment-selftest@example.invalid",
                "commit", "-q", "-m", "initial",
            )
            source.write_text(original.replace("old wording", "new wording"), encoding="utf-8")
            comment_status = _quiet_compare(repo, "HEAD", ["demo.sv"])
            source.write_text(original.replace("1'b1", "1'b0"), encoding="utf-8")
            code_status = _quiet_compare(repo, "HEAD", ["demo.sv"])
            (repo / "new.sv").write_text("module n;\nendmodule\n", encoding="utf-8")
            added_status = _quiet_compare(repo, "HEAD", ["new.sv"])
            passed = comment_status == 0 and code_status == 1 and added_status == 1
            detail = f"comment status={comment_status}, code status={code_status}, added status={added_status}"
    except (OSError, subprocess.CalledProcessError) as error:
        detail = str(error)
    arms.check("git arm: a comment edit passes, a code change and an added file fail", passed, detail)


#: (name, base text, current text, whether the change is comments only)
TEXT_CASES = (
    ("comment wording only", "module m;\n  // old wording\n  assign a = 1'b1;\nendmodule\n",
     "module m;\n  // new wording\n  assign a = 1'b1;\nendmodule\n", True),
    ("comment moved and code re-indented", "assign a = b; // why\n", "// why, reworded\nassign  a  =  b;\n", True),
    ("multi-line block comment removed", "module m;\n/* first\n   second */\nassign a = 1;\nendmodule\n",
     "module m;\nassign a = 1;\nendmodule\n", True),
    ("code change beside a comment edit", "// old\nassign a = 1'b1;\n", "// new\nassign a = 1'b0;\n", False),
    ("removed comment joins two tokens", "assign y = a &/*gap*/&b;\n", "assign y = a &&b;\n", False),
    ("spacing inside a string", 'assign s = "A  B";\n', 'assign s = "A B";\n', False),
    ("comment marker inside a string", 'assign s = "foo // bar";\n', 'assign s = "foo // baz";\n', False),
    ("line pragma removed", "// verilator lint_off WIDTH\nassign a = 1;\n", "assign a = 1;\n", False),
    ("block pragma removed", "/* verilator public */\nassign a = 1;\n", "assign a = 1;\n", False),
    ("port documentation reworded", "//! port documentation\nmodule m;\n", "//! changed documentation\nmodule m;\n",
     False),
    ("spacing inside port documentation", "//! a  b\nmodule m;\n", "//! a b\nmodule m;\n", False),
    ("licence line removed", "// SPDX-License-Identifier: X\nmodule m;\n", "module m;\n", False),
    ("token moved into a macro body", "`define W 1\n+ 2\n", "`define W 1 + 2\n", False),
    ("continued macro reflowed", "`define W 1 \\\n  + 2 // why\n", "`define W 1 \\\n  + 2\n", True),
)


def selftest(require_tools: bool = False) -> int:
    """Run all comment-only comparison arms and return the shared report status."""
    arms = Arms("comment_only_diff", require_tools)
    for name, base, current, comments_only in TEXT_CASES:
        difference = _text_difference(base, current)
        verdict = "passes" if comments_only else "is refused"
        arms.check(f"{name} {verdict}", (difference is None) == comments_only, f"difference {difference}")
    after_block = _text_difference("/* a\n b */\nassign a = 1;\n", "/* a */\nassign a = 2;\n")
    arms.check("a change after a removed block comment is reported at its own line",
               after_block == (2, "2;"), f"difference {after_block}")
    if arms.needs("git arm", "git"):
        _git_arm(arms)
    return arms.report()


def main() -> int:
    """Parse command-line arguments and run the requested operation."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base", metavar="REV", help="git revision to compare against")
    parser.add_argument("--repo", metavar="DIR", type=Path, default=Path("."), help="repository directory")
    parser.add_argument("--selftest", action="store_true", help="run the self-test arms")
    parser.add_argument("--require-tools", action="store_true", help="make missing self-test tools fail")
    parser.add_argument("paths", nargs="*", metavar="PATH", help="source paths to compare")
    args = parser.parse_args()
    if args.selftest:
        return selftest(args.require_tools)
    if args.base is None:
        parser.error("--base is required unless --selftest is used")
    return compare(args.repo, args.base, args.paths or None)


if __name__ == "__main__":
    sys.exit(main())
