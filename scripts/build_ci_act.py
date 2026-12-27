#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Build the pinned local dispatcher with atomic fail-fast job admission.

All downloads, compiler caches and binaries stay beneath the supplied scratch
directory. Existing upstream tests are unchanged. Two patches apply in order:
fail-fast.patch adds a separate dispatcher and selects it only for workflow job
scheduling, and gitignore-race.patch lets parallel jobs share one remote action's
directory: no job changes it, and none copies it during a checkout. The binary
is built without cgo, and its SHA-256 is pinned as act_ci.py's
REQUIRED_ACT_SHA256.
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
VERSION = "0.2.89+milan-ci12"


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
    controls = ROOT / "ci/act/parallel_executor_test.go"
    admission = ROOT / "ci/act/job_admission.go"
    cpu_ranges = ROOT / "ci/act/cpu_ranges.go"
    cpu_controls = ROOT / "ci/act/cpu_ranges_test.go"
    dependencies = ROOT / "ci/act/dependency_executor.go"
    dependency_controls = ROOT / "ci/act/dependency_executor_test.go"
    # Parallel jobs share one remote action's directory: its checkout and its copies.
    gitignore_patch = ROOT / "ci/act/gitignore-race.patch"
    gitignore_controls = ROOT / "ci/act/gitignore_race_test.go"
    inputs = {"patch_sha256": patch, "controls_sha256": controls,
              "admission_sha256": admission, "cpu_ranges_sha256": cpu_ranges,
              "cpu_controls_sha256": cpu_controls, "recipe_sha256": Path(__file__),
              "dependencies_sha256": dependencies, "dependency_controls_sha256": dependency_controls,
              "gitignore_patch_sha256": gitignore_patch, "gitignore_controls_sha256": gitignore_controls}
    bound = {name: digest(path) for name, path in inputs.items()}
    subprocess.run(["patch", "--batch", "--fuzz=0", "-p1", "-i", str(patch)], cwd=source, check=True)
    subprocess.run(["patch", "--batch", "--fuzz=0", "-p1", "-i", str(gitignore_patch)], cwd=source, check=True)
    shutil.copyfile(gitignore_controls, source / "pkg/runner/milan_gitignore_race_test.go")
    shutil.copyfile(controls, source / "pkg/common/milan_parallel_executor_test.go")
    shutil.copyfile(admission, source / "pkg/common/milan_job_admission.go")
    shutil.copyfile(cpu_ranges, source / "pkg/common/milan_cpu_ranges.go")
    shutil.copyfile(cpu_controls, source / "pkg/common/milan_cpu_ranges_test.go")
    shutil.copyfile(dependencies, source / "pkg/common/milan_dependency_executor.go")
    shutil.copyfile(dependency_controls, source / "pkg/common/milan_dependency_executor_test.go")
    environment = dict(os.environ, GOCACHE=str(directory / "cache"), GOPATH=str(directory / "modules"),
                       GOTOOLCHAIN="local", GOMAXPROCS="4", TMPDIR=str(directory))
    # The race-enabled controls need cgo; the dispatcher itself is built without it, so the
    # binary is static and its digest does not depend on the build host's C toolchain.
    static = dict(environment, CGO_ENABLED="0")
    commands = (
        (environment, ["test", "-p", "4", "-race", "./pkg/common", "-run",
                       "Test(Bounded|CancelledParent|CPU|Dependency)", "-count=20"]),
        (environment, ["test", "-p", "4", "./pkg/common"]),
        (environment, ["test", "-p", "4", "-race", "./pkg/runner", "-run", "TestMilanSharedAction", "-count=10"]),
        (static, ["build", "-p", "4", "-trimpath", "-buildvcs=false", "-ldflags", "-X main.version=" + VERSION,
                  "-o", str(directory / "act"), "main.go"]),
    )
    for command_environment, command in commands:
        subprocess.run([str(go), *command], cwd=source, env=command_environment, check=True)
    toolchain = subprocess.check_output([str(go), "version"], env=static, text=True).strip()
    build_settings = subprocess.check_output([str(go), "version", "-m", str(directory / "act")],
                                             env=static, text=True)
    if "\tbuild\tCGO_ENABLED=0\n" not in build_settings:
        raise ValueError("the dispatcher was not built with CGO_ENABLED=0")
    version = subprocess.check_output([str(directory / "act"), "--version"], text=True).strip()
    if version != "act version " + VERSION:
        raise ValueError("built dispatcher version differs")
    if bound != {name: digest(path) for name, path in inputs.items()}:
        raise ValueError("dispatcher source or recipe changed during the build")
    return {"version": VERSION, "source_commit": ACT_COMMIT, "source_sha256": ACT_SHA256,
            "compiler_sha256": GO_SHA256, "toolchain": toolchain, "cgo_enabled": "0", **bound,
            "binary_sha256": digest(directory / "act"), "binary_bytes": (directory / "act").stat().st_size}


def main() -> int:
    """Build only outside the repository and retain a small provenance receipt."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    directory = args.directory.resolve()
    if directory == ROOT or ROOT in directory.parents:
        parser.error("the build directory must be outside the repository")
    receipt = build(directory)
    directory.joinpath("build-receipt.json").write_text(json.dumps(receipt, sort_keys=True, indent=2) + "\n")
    print(json.dumps(receipt, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
