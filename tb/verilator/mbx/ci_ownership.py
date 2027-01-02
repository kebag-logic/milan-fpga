#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Check firmware compilation and simulation ownership in the adjacent Makefile."""

from __future__ import annotations

import argparse
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path


OBLIGATIONS = (
    "run-wb", "run-axil", "run-wrap", "run-entries", "run-cosim",
    "run-if2", "run-decode", "mutants-quick", "dma-mutants",
)
SOURCE_SUFFIXES = (".c", ".cc", ".cpp", ".cxx", ".c++", ".s", ".sx", ".asm")
COMPILER_NAMES = {"cc", "gcc", "clang", "c++", "g++", "clang++", "verilator"}
FIXTURE_SOURCES = (
    "sw/firmware/ctrl/mbx/mbx.c",
    "sw/firmware/ctrl/loop/ctrl_loop.c",
    "sw/firmware/ctrl/port/ctrl_pool.c",
    "sw/firmware/ctrl/port/ctrl_debug.c",
    "sw/firmware/ctrl/port/shlan_port.c",
    "sw/firmware/ctrl/adp/adp_mbx.c",
    "sw/firmware/ctrl/maap/maap_mbx.c",
    "sw/firmware/ctrl/maap/maap_csr.c",
    "sw/firmware/ctrl/acmp/acmp_mbx.c",
    "sw/firmware/ctrl/acmp/acmp_nvm.c",
    "sw/firmware/ctrl/app/ctrl_app.c",
    "sw/firmware/ctrl/host/mbx_model.c",
    "third_party/tsn-c-stack/src/adp.c",
    "third_party/tsn-c-stack/src/maap.c",
    "third_party/tsn-c-stack/src/acmp.c",
)


class CheckError(Exception):
    """Make could not list the recipes."""


def dry_run(directory: Path, targets: list[str]) -> str:
    """Return make's dry-run stdout, without running any recipe."""
    command = ["make", "--no-print-directory", "-Bn", *targets]
    result = subprocess.run(
        command, cwd=directory, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
    )
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise CheckError(f"{' '.join(command)} failed: {detail}")
    return result.stdout


def commands(output: str) -> list[str]:
    """Join make's backslash continuations, retaining command text verbatim."""
    result = []
    pending = []
    for line in output.splitlines():
        if not line.strip() and not pending:
            continue
        pending.append(line)
        if line.rstrip().endswith("\\"):
            continue
        result.append("\n".join(pending))
        pending = []
    if pending:
        result.append("\n".join(pending))
    return result


def words(command: str) -> list[str]:
    """The words of a command, also when its quotes are not closed."""
    try:
        return shlex.split(command.replace("\\\n", " "))
    except ValueError:
        return command.replace("\\\n", " ").split()


def firmware_source(word: str) -> bool:
    """Recognize source arguments, not include paths or header references."""
    word = word.rstrip(";,")
    if word.startswith("-") or not word.lower().endswith(SOURCE_SUFFIXES):
        return False
    return "sw/firmware/" in word or "third_party/tsn-c-stack/" in word


def firmware_compiles(output: str) -> list[str]:
    """Return complete compile command lines in their original order."""
    result = []
    for command in commands(output):
        parts = words(command)
        names = {part.rsplit("/", 1)[-1] for part in parts}
        is_compile = bool(names & COMPILER_NAMES) or "-c" in parts or "--cc" in parts
        if is_compile and any(firmware_source(word) for word in parts):
            result.append(command)
    return result


def simulation_command(command: str) -> bool:
    """Find executed simulators, excluding compiler output names and tests in flags."""
    for segment in re.split(r"&&|\|\||[;|]", command):
        parts = words(segment)
        if not parts:
            continue
        executable = parts[0]
        name = executable.rsplit("/", 1)[-1].lower()
        if "[PASS]" in command or "RESULT: PASS" in command:
            return True
        if name.startswith("vmbx") or (executable.startswith("./") and "sim" in name):
            return True
        if name.startswith("python") and any(
            marker in " ".join(parts[1:]).lower()
            for marker in ("sim_main", "mutants.py", "decode_check.py", "dma_mutants.py")
        ):
            return True
        if name == "make" and any(part in OBLIGATIONS for part in parts[1:]):
            return True
    return False


def check(directory: Path) -> list[str]:
    """Return coverage violations for one Makefile directory."""
    all_output = dry_run(directory, ["run-all"])
    build_output = dry_run(directory, ["firmware-build"])
    explicit_output = dry_run(directory, list(OBLIGATIONS))
    errors = []
    if any(commands(dry_run(directory, goals)) != ["python3 -B ci_run.py"]
           for goals in ([], ["all"])):
        errors.append("all must run the named execution checker")
    if all_output != explicit_output:
        errors.append("run-all target trace differs from the named obligations")
    if firmware_compiles(all_output) != firmware_compiles(build_output):
        errors.append("run-all and firmware-build firmware compile traces differ")
    if any(simulation_command(command) for command in commands(build_output)):
        errors.append("firmware-build contains an executable simulation command")
    return errors


def fixture(root: Path, makefile: str) -> Path:
    """Make a small source mirror so make can dry-run without building."""
    directory = root / "a" / "b" / "c"
    directory.mkdir(parents=True)
    (directory / "Makefile").write_text(makefile, encoding="utf-8")
    for name in FIXTURE_SOURCES:
        source = root / name
        source.parent.mkdir(parents=True, exist_ok=True)
        source.touch()
    return directory


def replace_once(text: str, old: str, new: str) -> str:
    """The text with its one `old` replaced; a planted defect that finds no place is an error."""
    if text.count(old) != 1:
        raise AssertionError(f"selftest mutation anchor is not unique: {old}")
    return text.replace(old, new, 1)


def selftest() -> int:
    """Exercise the checker against eight temporary Makefile mutations."""
    original = Path(__file__).resolve().with_name("Makefile").read_text(encoding="utf-8")
    all_line = "run-all: " + " ".join(OBLIGATIONS)
    extra = replace_once(original, "run-cosim: build-cosim",
                         "run-cosim: build-cosim extra-fw")
    extra += "\nextra-fw:\n\t$(CC) -DEXTRA=1 -c $(FW_DIR)/host/mbx_model.c -o obj_fw/extra.o\n"
    cases = [
        ("wrong-default", original.replace(".DEFAULT_GOAL := all", ".DEFAULT_GOAL := firmware-build"),
         "execution checker"),
        ("build-only-verdict", original + '\nfirmware-build:\n\t@echo "RESULT: PASS"\n', "simulation"),
        ("missing-runner", original.replace("python3 -B ci_run.py", "true"), "execution checker"),
        ("dropped-target",
         replace_once(original, all_line, all_line.replace(" run-decode", "")),
         "named obligations"),
        ("omitted-firmware-compile",
         replace_once(original, "run-cosim: build-cosim", "run-cosim:"),
         "firmware compile"),
        ("extra-firmware-target", extra, "firmware compile"),
        ("changed-define", original + "\nrun-cosim: FW_INC += -DCHANGED_DEFINE=1\n",
         "firmware compile"),
        ("simulation-build-only",
         replace_once(original, "firmware-build: check-firmware-build build-cosim build-if2-model",
                      "firmware-build: check-firmware-build build-cosim build-if2-model\n\t./obj_cosim/Vmbx_cosim"),
         "simulation"),
    ]
    with tempfile.TemporaryDirectory(prefix="mbx-ownership-") as temporary:
        root = Path(temporary)
        baseline = fixture(root / "baseline", original)
        baseline_errors = check(baseline)
        if baseline_errors:
            raise AssertionError(f"unmodified Makefile failed: {baseline_errors}")
        for name, text, expected in cases:
            directory = fixture(root / name, text)
            errors = check(directory)
            if not any(expected in error for error in errors):
                raise AssertionError(f"{name} was not detected: {errors}")
    print("mailbox compile ownership: baseline and 8 controls verified")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Check the Makefile of this folder, or the checker itself with --selftest."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    try:
        errors = check(Path(__file__).resolve().parent)
    except CheckError as error:
        print(f"FAIL {error}", file=sys.stderr)
        return 2
    for error in errors:
        print(f"FAIL {error}", file=sys.stderr)
    if errors:
        return 1
    print("mailbox compile ownership verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
