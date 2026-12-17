#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Build the pinned local dispatcher with atomic fail-fast job admission.

All downloads, compiler caches and binaries stay beneath the supplied scratch
directory. Existing upstream tests are unchanged. The patch adds a separate
dispatcher and selects it only for workflow job scheduling.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
ACT_COMMIT = "4f411281417e88660bea1c1a1749aa71ae0bd60f"
ACT_SHA256 = "0d151c0a14455ea2ee1d2bff5258aadef9ac96e35f9756e6bcd8af323780ae98"
GO_SHA256 = "2852af0cb20a13139b3448992e69b868e50ed0f8a1e5940ee1de9e19a123b613"
GO_ARCHIVE = "go1.25.0.{}-amd64.tar.gz"
VERSION = "0.2.89+milan-ci7"


def digest(path: Path) -> str:
    """Hash an artifact without retaining its binary data in the receipt."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(url: str, path: Path, expected: str) -> None:
    """An existing archive still requires its exact source digest."""
    if not path.exists():
        with urllib.request.urlopen(url, timeout=120) as response, path.open("xb") as output:
            shutil.copyfileobj(response, output)
    if digest(path) != expected:
        raise ValueError("archive digest differs: " + path.name)


def extract(archive: Path, directory: Path) -> None:
    """Use the data-only extractor and a new destination for each verified source."""
    directory.mkdir()
    with tarfile.open(archive) as source:
        source.extractall(directory, filter="data")


#: Receipt field -> (file in ci/act, where the build copies it in the act source tree).
SOURCES = {
    "controls_sha256": ("parallel_executor_test.go", "pkg/common/milan_parallel_executor_test.go"),
    "admission_sha256": ("job_admission.go", "pkg/common/milan_job_admission.go"),
    "cpu_ranges_sha256": ("cpu_ranges.go", "pkg/common/milan_cpu_ranges.go"),
    "cpu_controls_sha256": ("cpu_ranges_test.go", "pkg/common/milan_cpu_ranges_test.go"),
    "dependencies_sha256": ("dependency_executor.go", "pkg/common/milan_dependency_executor.go"),
    "dependency_controls_sha256": ("dependency_executor_test.go", "pkg/common/milan_dependency_executor_test.go"),
    "container_controls_sha256": ("container_options_test.go", "pkg/container/milan_container_options_test.go"),
    "result_controls_sha256": ("job_result_test.go", "pkg/runner/milan_job_result_test.go"),
}


def build_environment(directory: Path, inherited: dict[str, str]) -> dict[str, str]:
    """The build's environment: no inherited Go or cgo setting, so no workspace, flag, proxy or checksum
    override reaches the compiler; modules resolve read-only against act's go.sum."""
    kept = {name: value for name, value in inherited.items() if not name.startswith(("GO", "CGO_"))}
    return {**kept, "GOCACHE": str(directory / "cache"), "GOPATH": str(directory / "modules"),
            "GOTOOLCHAIN": "local", "GOMAXPROCS": "4", "TMPDIR": str(directory), "GOENV": "off",
            "GOWORK": "off", "GOFLAGS": "-mod=readonly", "GOPROXY": "https://proxy.golang.org,direct",
            "GOSUMDB": "sum.golang.org"}


def go_commands(binary: Path) -> tuple[list[str], ...]:
    """The race-enabled controls, upstream's own pkg/common tests, then the build of `binary`. Every test has a
    deadline, so a control that waits forever fails the build in minutes."""
    return (
        ["test", "-p", "4", "-race", "-timeout", "300s", "./pkg/common", "-run",
         "Test(Bounded|CancelledParent|CPU|Dependency)", "-count=20"],
        ["test", "-p", "4", "-race", "-timeout", "300s", "./pkg/runner", "./pkg/container", "-run", "^TestMilan",
         "-count=20"],
        ["test", "-p", "4", "-timeout", "300s", "./pkg/common"],
        ["build", "-p", "4", "-trimpath", "-buildvcs=false", "-ldflags", "-X main.version=" + VERSION,
         "-o", str(binary), "main.go"],
    )


def command_environment(environment: dict[str, str], command: list[str]) -> dict[str, str]:
    """`environment` for one Go command: cgo only for the race detector, which needs it; the binary is built
    without cgo, statically, so no host C compiler or library shapes it."""
    return {**environment, "CGO_ENABLED": "1" if "-race" in command else "0"}


def selftest() -> int:
    """Check the build environment and the copied sources without building."""
    inherited = {"PATH": "/usr/bin", "GOFLAGS": "-mod=mod", "GOWORK": "/w/go.work", "GONOSUMDB": "*",
                 "GOINSECURE": "*", "GOPROXY": "http://proxy.invalid", "CGO_CFLAGS": "-O0", "GOENV": "/x"}
    environment = build_environment(Path("/b"), inherited)
    failures = [name for name, ok in (
        ("an inherited Go or cgo setting reaches the build",
         all(environment.get(name) != value for name, value in inherited.items() if name != "PATH")
         and "GONOSUMDB" not in environment and "GOINSECURE" not in environment
         and "CGO_CFLAGS" not in environment),
        ("the build loses the caller's PATH", environment.get("PATH") == "/usr/bin"),
        ("a control or source the build copies is missing",
         all((ROOT / "ci/act" / name).is_file() for name, _ in SOURCES.values())),
        ("a Go file under ci/act is not copied into the build",
         {path.name for path in (ROOT / "ci/act").glob("*.go")} == {name for name, _ in SOURCES.values()}),
        ("a package holding a copied control is not run under the race detector",
         {"./" + str(Path(target).parent) for name, target in SOURCES.values() if name.endswith("_test.go")}
         <= {word for command in go_commands(Path("/b/act")) if "-race" in command for word in command}),
        ("a Go test runs without a deadline",
         all("-timeout" in command for command in go_commands(Path("/b/act")) if command[0] == "test")),
        ("the binary is built with cgo, or a race control without it",
         all(command_environment(environment, command)["CGO_ENABLED"] == ("1" if "-race" in command else "0")
             for command in go_commands(Path("/b/act")))
         and command_environment(environment, go_commands(Path("/b/act"))[-1])["CGO_ENABLED"] == "0"),
    ) if not ok]
    for failure in failures:
        print("build_ci_act selftest: FAIL " + failure)
    print("build_ci_act selftest: " + ("PASS" if not failures else "FAIL"))
    return 1 if failures else 0


def build(directory: Path) -> dict:
    """Run scheduling controls, unchanged upstream controls and a reproducible compiler invocation."""
    directory.mkdir(parents=True, exist_ok=False)
    # Go names each release archive after the build host's OS; GO_SHA256 admits only the pinned one.
    compiler = directory / GO_ARCHIVE.format(sys.platform)
    archive = directory / "act.tar.gz"
    download("https://go.dev/dl/" + compiler.name, compiler, GO_SHA256)
    download("https://github.com/nektos/act/archive/" + ACT_COMMIT + ".tar.gz", archive, ACT_SHA256)
    extract(compiler, directory / "compiler")
    extract(archive, directory / "source")
    source = directory / "source" / ("act-" + ACT_COMMIT)
    go = directory / "compiler/go/bin/go"
    patch = ROOT / "ci/act/fail-fast.patch"
    inputs = {"patch_sha256": patch, "recipe_sha256": Path(__file__),
              **{name: ROOT / "ci/act" / source_name for name, (source_name, _) in SOURCES.items()}}
    bound = {name: digest(path) for name, path in inputs.items()}
    subprocess.run(["patch", "--batch", "--fuzz=0", "-p1", "-i", str(patch)], cwd=source, check=True)
    for source_name, target in SOURCES.values():
        shutil.copyfile(ROOT / "ci/act" / source_name, source / target)
    environment = build_environment(directory, os.environ)
    for command in go_commands(directory / "act"):
        subprocess.run([str(go), *command], cwd=source, env=command_environment(environment, command), check=True)
    version = subprocess.check_output([str(directory / "act"), "--version"], text=True).strip()
    if version != "act version " + VERSION:
        raise ValueError("built dispatcher version differs")
    if bound != {name: digest(path) for name, path in inputs.items()}:
        raise ValueError("dispatcher source or recipe changed during the build")
    return {"version": VERSION, "source_commit": ACT_COMMIT, "source_sha256": ACT_SHA256,
            "compiler_sha256": GO_SHA256, **bound,
            "binary_sha256": digest(directory / "act"), "binary_bytes": (directory / "act").stat().st_size}


def main() -> int:
    """Build only outside the repository and retain a small provenance receipt."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--selftest", action="store_true", help="check the recipe without building")
    args = parser.parse_args()
    if args.selftest:
        return selftest()
    if args.directory is None:
        parser.error("--directory is required")
    directory = args.directory.resolve()
    if directory == ROOT or ROOT in directory.parents:
        parser.error("the build directory must be outside the repository")
    receipt = build(directory)
    directory.joinpath("build-receipt.json").write_text(json.dumps(receipt, sort_keys=True, indent=2) + "\n")
    print(json.dumps(receipt, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
