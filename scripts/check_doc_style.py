#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Check concise prose inside current audience documentation.

A page in READER_PAGES has the reader's form instead: it names its level and
says how the thing works, how to modify it and what a change affects. Its
sentences have no limit of their own, only its paragraphs.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

from gen_toc import RendererError, headings


ROOT = Path(__file__).resolve().parents[1]
DOCUMENTS = (
    ROOT / "CHANGELOG.md",
    ROOT / "docs" / "README.md",
    ROOT / "docs" / "DOC_GENERATION.md",
    ROOT / "docs" / "diagrams" / "README.md",
    ROOT / "docs" / "guides" / "README.md",
    ROOT / "docs" / "guides" / "IMPLEMENTATION_DEVELOPER.md",
    ROOT / "docs" / "guides" / "VERIFICATION_DEVELOPER.md",
    ROOT / "docs" / "guides" / "SYSTEM_INTEGRATOR.md",
    ROOT / "docs" / "guides" / "PROJECT_MANAGER.md",
    ROOT / "docs" / "guides" / "BOARD_DEPLOYMENT.md",
    ROOT / "docs" / "guides" / "gptp" / "HDL_DEVELOPER.md",
    ROOT / "docs" / "guides" / "gptp" / "TEST_DEVELOPER.md",
    ROOT / "docs" / "guides" / "gptp" / "SYSTEM_INTEGRATOR.md",
    ROOT / "docs" / "guides" / "gptp" / "MANAGER.md",
    ROOT / "docs" / "design" / "GPTP_PLANE.md",
    ROOT / "docs" / "design" / "TIME_SYNC.md",
    ROOT / "docs" / "design" / "GM_LOSS_RECOVERY.md",
    ROOT / "docs" / "traceability" / "ieee8021as.md",
    ROOT / "docs" / "integration" / "INTEGRATION_GUIDE.md",
    ROOT / "docs" / "reference" / "SUBMODULES.md",
    ROOT / "docs" / "reference" / "REGISTER_MAP.md",
    ROOT / "docs" / "reference" / "STRICTER_READINGS.md",
    ROOT / "docs" / "DOCUMENTATION_AUDIT.md",
    ROOT / "docs" / "history" / "v1" / "README.md",
)
READER_PAGES = (
    ROOT / "docs" / "guides" / "END_STATION.md",
    ROOT / "docs" / "litex" / "CLOCK_DOMAINS.md",
)
READER_SECTIONS = ("How it works", "How to modify", "What a change affects")
READER_PARAGRAPH_WORDS = 30
LEVEL = re.compile(r"^\*\*Level: (?:Entry|Medium|Developer)\b")
MAX_SENTENCE_WORDS = 10
MAX_PARAGRAPH_WORDS = 20
MAX_PARAGRAPH_SENTENCES = 2
WORD = re.compile(r"[A-Za-z0-9]+(?:['’][A-Za-z0-9]+)?(?:-[A-Za-z0-9]+)*")
LIST_ITEM = re.compile(r"^\s*(?:[-+*]|\d+[.)])\s+")
INLINE_CODE = re.compile(r"`[^`]*`")
IMAGE = re.compile(r"^\s*!\[[^]]*]\([^)]*\)\s*$")
LINK = re.compile(r"\[([^]]+)]\([^)]*\)")
REFERENCE_LINK = re.compile(r"\[([^]]+)]\[[^]]*]")
RAW_URL = re.compile(r"https?://\S+")


@dataclass(frozen=True)
class Block:
    line: int
    text: str
    paragraph: bool


@dataclass(frozen=True)
class Finding:
    line: int
    reason: str
    text: str


def prose_blocks(text: str) -> list[Block]:
    """Every block the word limits apply to, in the order a reader meets them.

    Fenced code, HTML comments, headings, tables, block quotes, indented code
    and a line that is only an image are flushed rather than measured. None of
    them is prose, and counting them would have the gate demand that a table
    row or a command line be rewritten shorter. A list item that goes over
    several lines is one block.
    """
    blocks: list[Block] = []
    lines: list[str] = []
    first_line = 0
    is_paragraph = True
    fenced = False
    comment = False

    def flush() -> None:
        """Emit the paragraph or list item read so far; anything non-prose ends one."""
        if lines:
            blocks.append(Block(first_line, " ".join(lines), is_paragraph))
            lines.clear()

    for line_number, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if stripped.startswith(("```", "~~~")):
            flush()
            fenced = not fenced
            continue
        if fenced:
            continue
        if comment:
            if "-->" in stripped:
                comment = False
            continue
        if stripped.startswith("<!--"):
            flush()
            comment = "-->" not in stripped
            continue
        if not stripped:
            flush()
            continue
        if (
            stripped.startswith(("#", "|", ">"))
            or (raw.startswith("    ") and not lines)
            or IMAGE.match(stripped)
        ):
            flush()
            continue
        if LIST_ITEM.match(raw):
            flush()
            first_line, is_paragraph = line_number, False
            lines.append(LIST_ITEM.sub("", raw))
            continue
        if not lines:
            first_line, is_paragraph = line_number, True
        lines.append(stripped)
    flush()
    return blocks


def normalized_prose(text: str) -> str:
    """Prose with code spans, link targets, raw URLs and emphasis removed, so
    that a long path or a long URL cannot read as a long sentence."""
    text = INLINE_CODE.sub("", text)
    text = LINK.sub(r"\1", text)
    text = REFERENCE_LINK.sub(r"\1", text)
    text = RAW_URL.sub("", text)
    return re.sub(r"[*_~]", "", text).strip()


def sentences(text: str) -> list[str]:
    """One block's sentences; empty when nothing prose-like survives normalisation."""
    normalized = normalized_prose(text)
    if not normalized:
        return []
    return [part.strip() for part in re.split(r"(?<=[.!?])\s+", normalized) if part.strip()]


def word_count(text: str) -> int:
    """The words of one block that a reader reads as prose."""
    return len(WORD.findall(normalized_prose(text)))


def analyze_reader_page(text: str) -> list[Finding]:
    """Every rule of the reader's form one page breaks."""
    blocks = prose_blocks(text)
    findings = [
        Finding(block.line, f"paragraph has {words} words; maximum is {READER_PARAGRAPH_WORDS}", block.text)
        for block in blocks
        if (words := word_count(block.text)) > READER_PARAGRAPH_WORDS
    ]
    if not blocks or not LEVEL.match(blocks[0].text):
        findings.append(Finding(1, "the first paragraph names no level", "**Level: Entry|Medium|Developer**"))
    present = {title for level, title, _ in headings(text) if level == 2}
    findings += [Finding(1, "missing section", title) for title in READER_SECTIONS if title not in present]
    return findings


def analyze(text: str) -> list[Finding]:
    """Every limit one document breaks: sentence words, then paragraph words
    and paragraph sentences, which only whole paragraphs are held to."""
    findings: list[Finding] = []
    for block in prose_blocks(text):
        block_sentences = sentences(block.text)
        for sentence in block_sentences:
            count = len(WORD.findall(sentence))
            if count > MAX_SENTENCE_WORDS:
                findings.append(
                    Finding(
                        block.line,
                        f"sentence has {count} words; maximum is {MAX_SENTENCE_WORDS}",
                        sentence,
                    )
                )
        if not block.paragraph:
            continue
        paragraph_words = sum(len(WORD.findall(item)) for item in block_sentences)
        if paragraph_words > MAX_PARAGRAPH_WORDS:
            findings.append(
                Finding(
                    block.line,
                    f"paragraph has {paragraph_words} words; maximum is {MAX_PARAGRAPH_WORDS}",
                    block.text,
                )
            )
        if len(block_sentences) > MAX_PARAGRAPH_SENTENCES:
            findings.append(
                Finding(
                    block.line,
                    "paragraph has too many sentences",
                    block.text,
                )
            )
    return findings


def reader_selftest() -> list[str]:
    """What the reader's form fails to refuse, or refuses wrongly."""
    level = "**Level: Entry.** For everyone."
    limit = " ".join(["word"] * READER_PARAGRAPH_WORDS)
    body = "".join(f"## {title}\n\n{limit}.\n\n" for title in READER_SECTIONS)
    page = f"# Title\n\n{level}\n\n{body}"
    refused = {
        "long paragraph": (page.replace(limit, limit + " more", 1), "paragraph has 31 words"),
        "long list item": (page.replace(limit, f"- {limit} more", 1), "paragraph has 31 words"),
        "long list item over two lines": (page.replace(limit, f"- {limit}\n  more", 1), "paragraph has 31 words"),
        "no level": (page.replace(level, "For everyone."), "names no level"),
        "unknown level": (page.replace("Entry", "Expert"), "names no level"),
        "late level": (page.replace(level, f"For everyone.\n\n{level}"), "names no level"),
    }
    for title in READER_SECTIONS:
        heading = f"## {title}\n"
        refused[f"no section {title}"] = (page.replace(heading, ""), "missing section")
        refused[f"fenced section {title}"] = (page.replace(heading, f"```text\n{heading}```\n"), "missing section")
        refused[f"commented section {title}"] = (page.replace(heading, f"<!--\n{heading}-->\n"), "missing section")
    failures = [] if not analyze_reader_page(page) else ["a page in the reader's form was refused"]
    for name, (planted, reason) in refused.items():
        found = analyze_reader_page(planted)
        if len(found) != 1 or reason not in found[0].reason:
            failures.append(f"{name}: expected one finding '{reason}', got {[item.reason for item in found]}")
    return failures


def selftest() -> int:
    """Prove the limits fire at eleven words and never on exempt material."""
    ten_words = "One two three four five six seven eight nine ten."
    eleven_words = ten_words[:-1] + " eleven."
    exemptions = """# Heading words never count here

| A very long table sentence exceeds every prose limit safely. |

> A quoted normative statement may exceed the prose limit safely.

```sh
one very long command line remains exempt from prose policy checks
```

![A deliberately extensive image description stays exempt](diagram.svg)
"""
    if analyze(ten_words):
        print("selftest: exact-limit sentence failed")
        return 1
    if not any("sentence has 11 words" in item.reason for item in analyze(eleven_words)):
        print("selftest: long sentence escaped")
        return 1
    if analyze(exemptions):
        print("selftest: exempt material failed")
        return 1
    long_paragraph = ("One two three four five six seven. "
                      "Eight nine ten eleven twelve thirteen fourteen. "
                      "Fifteen sixteen seventeen eighteen nineteen twenty twenty-one.")
    reasons = {item.reason for item in analyze(long_paragraph)}
    if "paragraph has too many sentences" not in reasons:
        print("selftest: long paragraph escaped")
        return 1
    reader_failures = reader_selftest()
    for failure in reader_failures:
        print(f"selftest: {failure}")
    if reader_failures:
        return 1
    print("documentation style selftest: OK")
    return 0


def main() -> int:
    """Judge every current audience document; 1 on any finding, 2 on a bad argument."""
    if sys.argv[1:] == ["--selftest"]:
        return selftest()
    if sys.argv[1:]:
        print(__doc__)
        return 2

    checks = [(path, analyze) for path in DOCUMENTS] + [(path, analyze_reader_page) for path in READER_PAGES]
    missing = [path for path, _ in checks if not path.is_file()]
    if missing:
        for path in missing:
            print(f"missing current document: {path.relative_to(ROOT)}")
        return 1

    failures = 0
    for path, check in checks:
        for finding in check(path.read_text(encoding="utf-8")):
            failures += 1
            excerpt = " ".join(finding.text.split())
            print(f"{path.relative_to(ROOT)}:{finding.line}: {finding.reason}: {excerpt}")
    if failures:
        print(f"documentation style: FAIL ({failures} findings)")
        return 1
    print(f"documentation style: OK ({len(checks)} current documents, "
          f"{len(READER_PAGES)} of them in the reader's form)")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RendererError as error:
        raise SystemExit(f"documentation style: {error}") from error
