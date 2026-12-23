#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Prove that a comments-only change to SystemVerilog changed no code.

Why this exists. The HDL simplification moves the history out of source
comments and into docs/design/, region by region. Such a pull request touches
thousands of comment lines, and one changed token among them would be easy to
miss in review. Its proof is that the sources with their ordinary comments
removed are identical. Two kinds of comment are not ordinary and count as code:
pragmas (`/* verilator public_flat_rd */`, `// verilator lint_off WIDTH`), which
change what the tools build, and `//!` port documentation, which the port
contract gates read.

How it works. Each changed `.sv`, `.svh` or `.v` file is read at the base
revision and in the working tree. A small scanner walks code, string literals,
line comments and block comments, so `//` inside a string is not a comment.
Ordinary comments are removed and kept ones copied through. Then trailing
white space is dropped, runs of blanks after a line's indentation become one,
and empty lines are dropped. The two results must be equal; the first
differing line is reported with its line number in the working tree. A file
added or deleted is a difference too.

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
import re
import subprocess
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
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
    """Return whether a comment is documentation or a pragma."""
    if comment.startswith("//!"):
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


def _flush_comment(parts: list[str], output: list[str]) -> None:
    """Emit a kept comment or preserve newlines from a removed one."""
    comment = "".join(parts)
    if _comment_is_kept(comment):
        output.append(comment)
    else:
        output.extend(char for char in comment if char == "\n")


def _normalize_line(line: str) -> str:
    """Normalize trailing and internal horizontal whitespace."""
    line = line.rstrip()
    first = len(line) - len(line.lstrip(" \t"))
    if first == len(line):
        return ""
    return line[:first] + re.sub(r"[ \t]+", " ", line[first:])


def strip(text: str) -> list[tuple[int, str]]:
    """Return original line numbers and normalized non-blank source lines."""
    output: list[str] = []
    comment: list[str] = []
    state = "code"
    index = 0
    while index < len(text):
        char = text[index]
        if state == "code":
            if char == '"':
                output.append(char)
                state = "string"
                index += 1
            elif text.startswith("//", index):
                comment = ["//"]
                state = "line_comment"
                index += 2
            elif text.startswith("/*", index):
                comment = ["/*"]
                state = "block_comment"
                index += 2
            else:
                output.append(char)
                index += 1
        elif state == "string":
            output.append(char)
            if char == "\\" and index + 1 < len(text):
                output.append(text[index + 1])
                index += 2
            else:
                if char == '"':
                    state = "code"
                index += 1
        elif state == "line_comment":
            if char == "\n":
                _flush_comment(comment, output)
                output.append("\n")
                comment = []
                state = "code"
            else:
                comment.append(char)
            index += 1
        else:
            if text.startswith("*/", index):
                comment.append("*/")
                _flush_comment(comment, output)
                comment = []
                state = "code"
                index += 2
            else:
                comment.append(char)
                index += 1
    if comment:
        _flush_comment(comment, output)
    result: list[tuple[int, str]] = []
    for number, line in enumerate("".join(output).split("\n"), start=1):
        normalized = _normalize_line(line)
        if normalized:
            result.append((number, normalized))
    return result


def _text_difference(base_text: str, current_text: str) -> tuple[int, str] | None:
    """Return the first current-side stripped-line difference, if present."""
    base_lines = strip(base_text)
    current_lines = strip(current_text)
    for index in range(max(len(base_lines), len(current_lines))):
        if index >= len(current_lines):
            if current_lines:
                return current_lines[-1][0], ""
            return 1, ""
        if index >= len(base_lines):
            return current_lines[index]
        if base_lines[index][1] != current_lines[index][1]:
            return current_lines[index]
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


def selftest(require_tools: bool = False) -> int:
    """Run all comment-only comparison arms and return the shared report status."""
    arms = Arms("comment_only_diff", require_tools)
    original = "module m;\n  // old wording\n  assign a = 1'b1;\nendmodule\n"
    comment_edit = original.replace("old wording", "new wording")
    arms.check(
        "comment wording only",
        _text_difference(original, comment_edit) is None,
        "expected identical stripped forms",
    )
    code_edit = comment_edit.replace("1'b1", "1'b0")
    difference = _text_difference(original, code_edit)
    arms.check(
        "code change after comment edit",
        difference is not None and difference[0] == 3,
        f"expected current line 3, got {difference}",
    )
    pragma_base = "module m;\n// verilator lint_off WIDTH\nassign a = 1;\nendmodule\n"
    pragma_current = pragma_base.replace("// verilator lint_off WIDTH\n", "")
    arms.check(
        "pragma removal",
        _text_difference(pragma_base, pragma_current) is not None,
        "expected a retained pragma to count as code",
    )
    doc_base = "//! port documentation\nmodule m;\n"
    doc_current = doc_base.replace("port documentation", "changed documentation")
    arms.check(
        "documentation edit",
        _text_difference(doc_base, doc_current) is not None,
        "expected a documentation edit to differ",
    )
    string_base = 'module m;\n  assign s = "foo // bar";\nendmodule\n'
    string_current = string_base.replace("foo // bar", "foo // baz")
    arms.check(
        "comment marker in string",
        _text_difference(string_base, string_current) is not None,
        "expected string contents to remain code",
    )
    block_base = "module m;\n/* first\n   second */\nassign a = 1;\nendmodule\n"
    block_current = "module m;\nassign a = 1;\nendmodule\n"
    block_difference = _text_difference(block_base, block_current)
    block_numbers = [number for number, line in strip(block_base) if line == "assign a = 1;"]
    current_block_numbers = [number for number, line in strip(block_current) if line == "assign a = 1;"]
    arms.check(
        "multi-line block comment",
        block_difference is None and block_numbers == [4] and current_block_numbers == [2],
        f"expected original line numbers, got {block_numbers} and {current_block_numbers}",
    )
    block_pragma_base = "module m;\n/* verilator public */\nassign a = 1;\nendmodule\n"
    block_pragma_current = block_pragma_base.replace("/* verilator public */\n", "")
    arms.check(
        "block pragma removal",
        _text_difference(block_pragma_base, block_pragma_current) is not None,
        "expected a retained block pragma to count as code",
    )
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
