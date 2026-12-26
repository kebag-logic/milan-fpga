#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Find the workflow labels that a change adds to the comments of the HDL.

Why this exists. A comment says what the code does and why. Who did the work, and in which review, belongs to the pull
request (#746). The lines that carry such a label today go away as each module is cleaned (#1170); no new one comes in.

A label is a form that no hardware has: a lane beside an issue number (`#640, lane M7`, `lane M5 of #640`, also over the
end of a line), a review round, the ID of a reviewer's finding (`R432-1`) or of a comment. `byte lane B0 of` and
`round 8 bits` are hardware. An issue number alone stays, short like `(#645)`.

New means: the line is not in the base. A line that is reworded or replaced is new, so it loses its label then; a line
that only moves to another file is not. scripts/hdl_size_ratchet.py runs this rule with its --base, in CI too, and its
self-test holds the planted cases.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable

from gen_hdl_reference_comments import strip_comments
from proof_selftest import Arms

LANE = r"[Ll]anes? (?:[A-Z]+\d+|[A-Z]+-[A-Z]+)\b"
LABEL = re.compile(rf"#\d+,? (?:\w+ )?{LANE}|\b{LANE} of #\d+"
                   r"|\b[Rr]eview round \d|\b[Rr]ound \d+ review|\bR\d{3}-\d|\b[Cc]omment \d{8,}|\bissuecomment-\d+")


def label_lines(text: str) -> list[str]:
    """The comment of every line of `text` in which a label starts, with the next line's when the label goes on there;
    one in code or in a string is none."""
    comments = [" ".join("".join(a if a != b else " " for a, b in zip(line, code)).split())
                for line, code in zip(text.split("\n"), strip_comments(text).split("\n"))]
    found = []
    for comment, after in zip(comments, [*comments[1:], ""]):
        both = f"{comment} {after.lstrip('/!* ')}"
        label = next((m for m in LABEL.finditer(both) if m.start() < len(comment)), None)
        if label:
            found.append(comment if label.end() <= len(comment) else both)
    return found


def new_labels(before: Iterable[str], after: dict[str, str]) -> list[str]:
    """Every label line of `after`, by path, that the texts of `before` do not hold as often."""
    known = Counter(line for text in before for line in label_lines(text))
    found = []
    for path, text in after.items():
        for line in label_lines(text):
            if not known[line]:
                found.append(f"{path}: a new workflow label in a comment (#746): '{line}'")
            known[line] -= known[line] > 0
    return found


def label_arms(arms: Arms) -> None:
    """Each kind of label is found, its look-alikes in hardware are not, and one label cannot replace another."""
    for text in ("(#640, lane M7)", "#645, bench lane B17: the bind", "#665 lane F0", "(lane M5 of #640)",
                 "(lane M5 of\n  //! #640)", "(#640,\n  // lane M7)", "#665 lane F-INT",
                 "review round 4", "R432-1", "comment 6269988820", "issuecomment-5937449258"):
        arms.check(f"the label {ascii(text)} is found", len(label_lines(f"  x <= 1;  //! {text}\n")) == 1)
    for text in ("// byte lane B0 carries the LSB", "// round 8 bits to the nearest byte", "// round 12 \u00b5s up",
                 "// (#645)", "// lane 0 of 4", "// byte lane B0 of\n// the word (#645)",
                 '$error("#640, lane M7"); // why'):
        arms.check(f"no label is seen in {ascii(text)}", not label_lines(text))
    old = "// (#640, lane M5)\n"
    arms.check("a line that moves to another file is not new", not new_labels([old], {"hdl/b.sv": old}))
    for name, after in (("another label in its place", "// (#640, lane M7)\n"), ("a second copy", old * 2),
                        ("a reworded line that keeps it", "// faster (#640, lane M5)\n")):
        arms.check(f"{name}: refused", len(new_labels([old], {"hdl/b.sv": after})) == 1)
