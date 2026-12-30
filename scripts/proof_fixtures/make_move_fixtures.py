#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Write the fixture cases of scripts/move_proof.sh, and their README, from the case modules beside this file.

    python3 -I scripts/proof_fixtures/make_move_fixtures.py scripts/proof_fixtures/move

The directory must hold nothing but gate.sh (the fixture gate, written by hand), so a case removed from
the modules cannot survive in the tree. scripts/move_proof_selftest.sh writes every case into a scratch
directory and fails when it differs from the committed tree in a byte, a file type or a mode.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import move_cases_circuit  # noqa: E402
import move_cases_generate  # noqa: E402
import move_cases_identity  # noqa: E402
import move_cases_reviews  # noqa: E402
import move_cases_shapes  # noqa: E402
import move_cases_sources  # noqa: E402
from move_fixture_spec import CHILD_FILES, NONE, WIRE, Case  # noqa: E402

#: The one file of the fixture directory that is not written here.
HAND_WRITTEN = "gate.sh"

README_HEAD = """# Fixtures of scripts/move_proof.sh

Each directory is one case: base/ and head/ are two checkouts, map is the name map of a move (a case \
without one is a change that keeps the design), head/mutant/c.sv is the control when there is one, late/ \
holds files the self-test puts into both checkouts after their commits, as files git does not track, outside/ \
holds a repository beside the two checkouts, and expect holds the exit status, a text the output must contain \
and extra options. gate.sh stands in for \
syn/yosys/run.sh: the self-test copies it into both checkouts as gate, except into a head that holds a gate of \
its own, because its move changes the gate as a move may. No case holds a symbolic link. \
scripts/move_proof_selftest.sh runs every case.

Every case and this file are written by make_move_fixtures.py, one directory up, from the case modules \
beside it (move_cases_circuit.py, move_cases_generate.py, move_cases_identity.py, move_cases_shapes.py, \
move_cases_sources.py and move_cases_reviews.py); gate.sh is written by \
hand. To change a case, \
change its module and run `python3 -I scripts/proof_fixtures/make_move_fixtures.py DIRECTORY` into a \
directory that holds only a copy of gate.sh, then replace this directory with it. The self-test fails when \
the committed tree is not what the modules write.

Exit status: 0 proven, 1 not proven, 2 refused, 3 tool failure.

| Case | Exit | Must say | What it plants |
|---|---|---|---|
"""


def all_cases() -> list[Case]:
    """Every case of the six modules, refused when two share a name."""
    cases = (move_cases_circuit.CASES + move_cases_generate.CASES + move_cases_identity.CASES
             + move_cases_shapes.CASES + move_cases_sources.CASES + move_cases_reviews.CASES)
    names = [case.name for case in cases]
    repeated = sorted({name for name in names if names.count(name) > 1})
    if repeated:
        raise SystemExit(f"make_move_fixtures: case names used twice: {', '.join(repeated)}")
    return cases


def write_file(path: Path, text: str) -> None:
    """Write one file, making its directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def write_checkout(root: Path, files: dict[str, str], raw: bool) -> None:
    """One side of a case: its rtl/ files."""
    for name, text in files.items():
        # Every source but the child keeps the tree's convention, `default_nettype none first and wire last,
        # unless the case is a reviewer's, written as given. A header (.svh) is written as it is.
        if name.endswith(".sv") and name not in CHILD_FILES and not raw:
            text = NONE + text + WIRE
        write_file(root / "rtl" / name, text)


def expect_text(case: Case) -> str:
    """The expect file the self-test reads: the purpose, the status, the text and any options."""
    status, says = case.expect
    lines = [f"# {case.purpose}", f"status {status}", f"says {says}"]
    if case.args:
        lines.append(f"args {case.args}")
    return "\n".join(lines) + "\n"


def write_case(directory: Path, case: Case) -> None:
    """Every file of one case under its own directory."""
    write_checkout(directory / "base", case.base, case.raw)
    write_checkout(directory / "head", case.head, case.raw)
    for relative, text in case.extra.items():
        write_file(directory / relative, text)
    if case.map_text is not None:
        write_file(directory / "map", case.map_text)
    if case.mutant is not None:
        write_file(directory / "head" / "mutant" / "c.sv", case.mutant)
    if case.head_gate is not None:
        gate = directory / "head" / "gate"
        write_file(gate, case.head_gate)
        gate.chmod(0o755)
    write_file(directory / "expect", expect_text(case))


def readme_row(case: Case) -> str:
    """One row of the README's table; a backtick in a purpose is set off as code."""
    status, says = case.expect
    purpose = case.purpose.replace("`", "")
    return f"| `{case.name}` | {status} | `{says}` | {purpose} |\n"


def main(arguments: list[str]) -> int:
    """Write every case and the README into the one directory named on the command line."""
    if len(arguments) != 1:
        print("usage: make_move_fixtures.py DIRECTORY", file=sys.stderr)
        return 2
    out = Path(arguments[0])
    present = sorted(path.name for path in out.iterdir()) if out.is_dir() else []
    if present not in ([], [HAND_WRITTEN]):
        print(f"make_move_fixtures: {out} must hold only {HAND_WRITTEN}; it holds {len(present)} entries",
              file=sys.stderr)
        return 2
    cases = sorted(all_cases(), key=lambda case: case.name)
    for case in cases:
        write_case(out / case.name, case)
    write_file(out / "README.md", README_HEAD + "".join(readme_row(case) for case in cases))
    print(f"{len(cases)} cases written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
