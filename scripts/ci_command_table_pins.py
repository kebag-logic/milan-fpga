#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""List, re-pin and drop the CI command table's script digests (#838).

ci/image/command-table.json declares each reviewed script a workflow reaches with
the SHA-256 of its bytes. ci_tool_inventory.py --check refuses a script whose
bytes no longer match ("changed declared script"). A digest is a review record,
not a cache: re-pin a script only after reading its change and finding that its
declared class and reason still hold. This tool then writes the digest with the
table's own digest function (ci_command_table.sha256) and serializer, so no pin
is edited by hand. A row whose script is gone is dropped the same way, and a
row's reason is rewritten the same way: the reason states why the declared script
is safe, so a row licensing an executing builtin names that execution (#838). A
script a change adds is declared the same way, as a reviewed non-installing script
pinned at its bytes; one that installs anything is not this tool's to declare.

Input: the table and the scripts it names, under --root (the checkout by default).
Output: --list prints one STALE, MISSING or INVALID line per affected row and exits 1 if there is any;
--repin, --drop, --reason and --declare rewrite the table and print what they changed.

Usage:
    python3 scripts/ci_command_table_pins.py --list
    python3 scripts/ci_command_table_pins.py --repin sw/builder/endstation_builder.py ...
    python3 scripts/ci_command_table_pins.py --drop tb/verilator/render_setpoint/mutants.py
    python3 scripts/ci_command_table_pins.py --reason scripts/test_suite_cancellation.py "Imports ..."
    python3 scripts/ci_command_table_pins.py --declare tb/verilator/milan_dp/sim_pool_fixture.py "The ..."
    python3 scripts/ci_command_table_pins.py --selftest
"""

from __future__ import annotations

import argparse
import configparser
import contextlib
import errno
import io
import json
import sys
import tempfile
from pathlib import Path

from ci_command_table import TABLE, sha256
from ci_tool_inventory import serialized

ROOT = Path(__file__).resolve().parents[1]


def check_path(root: Path, name: str) -> Path:
    """A pin names a canonical relative path whose target belongs to this checkout."""
    path = Path(name)
    try:
        resolved = (root / path).resolve(strict=True)
    except RuntimeError as error:  # Resolution loops before Python 3.13.
        raise ValueError(f"cyclic script path: {name!r}") from error
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise ValueError(f"cyclic script path: {name!r}") from error
        if error.errno not in (errno.ENOENT, errno.ENOTDIR):
            raise
        resolved = (root / path).resolve()
    if (path.is_absolute() or path.as_posix() != name or name in ("", ".") or ".." in path.parts
            or not resolved.is_relative_to(root.resolve())):
        raise ValueError(f"not a repository-relative script: {name!r}")
    return resolved


def drifted(root: Path) -> tuple[list[str], list[str], list[str]]:
    """Collect changed scripts, absent scripts and invalid row names."""
    scripts = json.loads(check_path(root, TABLE.as_posix()).read_text())["scripts"]
    stale, missing, invalid = [], [], []
    for name, row in sorted(scripts.items()):
        try:
            path = check_path(root, name)
        except ValueError:
            invalid.append(name)
            continue
        if not path.is_file():
            missing.append(name)
        elif row["sha256"] != sha256(path):
            stale.append(name)
    return stale, missing, invalid


def missing_message(root: Path, name: str) -> str:
    """Distinguish a missing checkout dependency from a deleted script."""
    modules = configparser.ConfigParser(interpolation=None)
    modules.read(root / ".gitmodules")
    for section in modules.sections():
        module = modules.get(section, "path", fallback="")
        if module and name.startswith(module + "/") and not (root / module / ".git").exists():
            return f"MISSING: {name} (initialize submodule {module})"
    return f"MISSING: {name}"


def rewrite(root: Path, repin: list[str], drop: list[str], reasons: dict[str, str] | None = None,
            declare: dict[str, str] | None = None) -> list[str]:
    """Declare `declare`, re-pin `repin` at their bytes, remove `drop` and set `reasons`; refuse a name the
    table does not declare (or, to declare, one it does or that is absent), a re-pin of a missing script, a
    drop of one that exists and an empty reason."""
    path = check_path(root, TABLE.as_posix())
    table = json.loads(path.read_text())
    scripts = table["scripts"]
    for name in set(scripts).union(repin, drop, reasons or {}, declare or {}):
        check_path(root, name)
    changes = []
    for name, reason in (declare or {}).items():
        if name in scripts or not (root / name).is_file() or not reason.strip():
            raise ValueError(f"cannot declare {name!r}: declared already, absent, or an empty reason")
        scripts[name] = {"class": "reviewed non-installing", "reason": reason, "sha256": sha256(root / name)}
        changes.append(f"declared {name}")
    for name, reason in (reasons or {}).items():
        if name not in scripts or not reason.strip():
            raise ValueError(f"cannot set the reason of {name!r}: not a declared script, or an empty reason")
        scripts[name]["reason"] = reason
        changes.append(f"set the reason of {name}")
    for name in repin:
        if name not in scripts or not (root / name).is_file():
            raise ValueError(f"cannot re-pin {name!r}: not a declared script that exists")
        scripts[name]["sha256"] = sha256(root / name)
        changes.append(f"re-pinned {name}")
    for name in drop:
        if name not in scripts or (root / name).exists():
            raise ValueError(f"cannot drop {name!r}: not a declared script that is gone")
        del scripts[name]
        changes.append(f"dropped {name}")
    path.write_text(serialized(table))
    return changes


def list_pins(root: Path) -> int:
    """Print every diagnostic and the counts used to determine the exit status."""
    stale, missing, invalid = drifted(root)
    for name in invalid:
        print(f"INVALID: {name!r}")
    for name in stale:
        print(f"STALE: {name}")
    for name in missing:
        print(missing_message(root, name))
    print(f"command table: {len(stale)} stale, {len(missing)} missing, {len(invalid)} invalid")
    return 1 if stale or missing or invalid else 0


def listing_controls(checkout: Path, row: dict) -> list:
    """Check mixed invalid and missing rows with and without a cyclic link."""
    checks = []
    (checkout / "cycle").symlink_to("cycle")
    for invalid in (["../one", "./two"], ["../one", "./two", "cycle"]):
        rows = dict.fromkeys([*invalid, "missing"], row)
        (checkout / TABLE).write_text(serialized({"scripts": rows}))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = list_pins(checkout)
        expected = [f"INVALID: {name!r}" for name in invalid] + [
            "MISSING: missing", f"command table: 0 stale, 1 missing, {len(invalid)} invalid"]
        checks.append((f"listing reports every row and total for {invalid}", status == 1
                       and output.getvalue().splitlines() == expected))
    return checks


def selftest() -> int:
    """A stale row, a missing row and both refusals, on a two-script table in a scratch root."""
    with tempfile.TemporaryDirectory(prefix="command-table-pins-") as scratch:
        root = Path(scratch)
        (root / TABLE).parent.mkdir(parents=True)
        (root / "kept.py").write_text("print('before')\n")
        row = {"class": "reviewed non-installing", "reason": "fixture"}
        (root / TABLE).write_text(serialized({"scripts": {
            "kept.py": {**row, "sha256": sha256(root / "kept.py")},
            "gone.py": {**row, "sha256": "0" * 64}}}))
        (root / "kept.py").write_text("print('after')\n")
        checks = [("a changed script is stale and a deleted one missing",
                   drifted(root) == (["kept.py"], ["gone.py"], []))]
        for what, repin, drop in (("re-pinning a missing script", ["gone.py"], []),
                                  ("dropping a script that exists", [], ["kept.py"])):
            try:
                rewrite(root, repin, drop)
                checks.append((f"{what} is refused", False))
            except ValueError:
                checks.append((f"{what} is refused", True))
        for what, reasons in (("a reason for an undeclared script", {"other.py": "why"}),
                              ("an empty reason", {"kept.py": " "})):
            try:
                rewrite(root, [], [], reasons)
                checks.append((f"{what} is refused", False))
            except ValueError:
                checks.append((f"{what} is refused", True))
        for what, declare in (("declaring a script twice", {"kept.py": "why"}),
                              ("declaring an absent script", {"absent.py": "why"})):
            try:
                rewrite(root, [], [], None, declare)
                checks.append((f"{what} is refused", False))
            except ValueError:
                checks.append((f"{what} is refused", True))
        (root / "added.py").write_text("print('added')\n")
        rewrite(root, [], [], None, {"added.py": "prints a word"})
        checks.append(("--declare pins a new script at its bytes",
                       json.loads((root / TABLE).read_text())["scripts"]["added.py"]
                       == {**row, "reason": "prints a word", "sha256": sha256(root / "added.py")}))
        rewrite(root, ["kept.py"], ["gone.py"], {"kept.py": "prints a word"})
        checks.append(("after --repin and --drop nothing has drifted", drifted(root) == ([], [], [])))
        checks.append(("--reason rewrote the row's reason and kept its class",
                       json.loads((root / TABLE).read_text())["scripts"]["kept.py"]
                       == {**row, "reason": "prints a word", "sha256": sha256(root / "kept.py")}))
        checks.append(("the table is written by its own serializer",
                       (root / TABLE).read_text() == serialized(json.loads((root / TABLE).read_text()))))
        (root / ".gitmodules").write_text('[submodule "dependency"]\npath = dependency\n')
        checks.append(("a missing submodule names the dependency",
                       missing_message(root, "dependency/script") ==
                       "MISSING: dependency/script (initialize submodule dependency)"))
        # Both a new declaration and an existing table row must stay inside the checkout.
        checkout = root / "repo"
        (checkout / TABLE).parent.mkdir(parents=True)
        (checkout / "link.py").symlink_to(root / "kept.py")
        for name in ("../kept.py", str(root / "kept.py"), "link.py", "./local.py"):
            (checkout / "local.py").write_text("pass\n")
            for operation in ("declare", "list", "repin"):
                rows = {} if operation == "declare" else {name: {**row, "sha256": "0" * 64}}
                (checkout / TABLE).write_text(serialized({"scripts": rows}))
                try:
                    if operation == "list":
                        refused = drifted(checkout)[2] == [name]
                        checks.append((f"list reports invalid path {name!r}", refused))
                        continue
                    elif operation == "repin":
                        rewrite(checkout, [name], [])
                    else:
                        rewrite(checkout, [], [], declare={name: "fixture"})
                except ValueError:
                    refused = True
                else:
                    refused = False
                checks.append((f"{operation} refuses non-repository path {name!r}", refused))
        names = ["../one", "./two", "missing"]
        (checkout / TABLE).write_text(serialized({"scripts": dict.fromkeys(names, row)}))
        checks.append(("all invalid and missing names are listed together",
                       drifted(checkout) == ([], ["missing"], names[:2])))
        checks.extend(listing_controls(checkout, row))
        # A dangling target makes an attempted read observable without accessing another file.
        for component in (TABLE, TABLE.parent):
            linked = root / ("linked-" + component.name)
            link = linked / component
            link.parent.mkdir(parents=True)
            link.symlink_to(root / "absent", target_is_directory=component == TABLE.parent)
            for operation in (drifted, lambda tree: rewrite(tree, [], [])):
                try:
                    operation(linked)
                except ValueError as error:
                    refused = "repository-relative" in str(error)
                except OSError:
                    refused = False
                else:
                    refused = False
                checks.append((f"{operation.__name__} validates {component} before opening the table", refused))
    for what, passed in checks:
        print(f"[{'PASS' if passed else 'FAIL'}] {what}")
    failed = sum(not passed for _what, passed in checks)
    print(f"selftest: {failed} arm(s) failed")
    return 1 if failed else 0


def main() -> int:
    """Run the selected mode."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=ROOT)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--list", action="store_true", help="print every stale, missing and invalid row")
    modes.add_argument("--repin", nargs="+", metavar="PATH", help="re-pin these rows at their bytes")
    modes.add_argument("--drop", nargs="+", metavar="PATH", help="remove these rows of scripts that are gone")
    modes.add_argument("--reason", nargs=2, metavar=("PATH", "TEXT"),
                       help="set this row's reason: why the declared script is safe")
    modes.add_argument("--declare", nargs=2, metavar=("PATH", "TEXT"),
                       help="declare this added script, reviewed and non-installing, with TEXT as its reason")
    modes.add_argument("--selftest", action="store_true", help="prove each mode and refusal on a fixture")
    args = parser.parse_args()
    if args.selftest:
        return selftest()
    try:
        if args.list:
            return list_pins(args.root)
        changes = rewrite(args.root, args.repin or [], args.drop or [], dict([args.reason]) if args.reason else None,
                          dict([args.declare]) if args.declare else None)
    except ValueError as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 2
    print("\n".join(changes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
