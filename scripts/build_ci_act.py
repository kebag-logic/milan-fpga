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
import re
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
VERSION = "0.2.89+milan-ci10"
#: The run-to-completion switch, read from the dispatcher's own Go constant so
#: the control below, the dispatcher and scripts/act_ci.py name one variable.
SWITCH = re.search(r'const RunToCompletionVariable = "([A-Z_]+)"',
                   (ROOT / "ci/act/run_to_completion.go").read_text()).group(1)
#: What every job of ci/act/run_to_completion_control.yml must conclude under
#: run-to-completion, keyed by job ID and matrix value, written out literally.
COMPLETION_RESULTS = {
    "fails": "failure", "slow": "success", "legs[i=1]": "failure", "legs[i=2]": "success",
    "legs[i=3]": "success", "bad-if": "failure", "hangs": "failure", "bad-timeout": "failure",
    "skipped-timeout": "skipped", "bad-script": "failure", "empty-script": "failure", "empty-expression": "success",
    "after-fails": "skipped", "aggregate": "success",
}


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


def replay_control(act: Path, directory: Path, mode: str) -> dict:
    """Replay the planted control workflow on act's host backend and read what each job concluded.

    `mode` is "completion" (the --env switch), "timeout" (the switch, and
    only the job held to its timeout-minutes), "fail-fast" (no switch) or
    "ambient" (the switch only in act's own process environment, which must
    not select the mode). Each job's conclusion is keyed by job ID and matrix.
    `printed` matches only what a step wrote (act's raw_output rows), never the
    step names and commands act also logs; `logged` matches any message.
    `repeated` lists every job that concluded more than once.
    """
    work = directory.resolve() / ("control-" + mode)
    repo, home = work / "repo", work / "home"
    (repo / ".github/workflows").mkdir(parents=True)
    home.mkdir()
    shutil.copyfile(ROOT / "ci/act/run_to_completion_control.yml", repo / ".github/workflows/control.yml")
    (work / "event.json").write_text("{}\n")
    (work / "empty.env").write_text("")
    environment = {"PATH": os.environ["PATH"], "HOME": str(home), "XDG_CACHE_HOME": str(home / "cache"),
                   "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                   "GIT_AUTHOR_NAME": "control", "GIT_AUTHOR_EMAIL": "control@example.invalid",
                   "GIT_COMMITTER_NAME": "control", "GIT_COMMITTER_EMAIL": "control@example.invalid"}
    for command in (["init", "--quiet"], ["add", "."], ["commit", "--quiet", "-m", "control"]):
        subprocess.run(["git", *command], cwd=repo, env=environment, check=True)
    command = [str(act), "push", "-W", ".github/workflows/control.yml", "-P", "ubuntu-24.04=-self-hosted",
               "--json", "--verbose", "--eventpath", str(work / "event.json"),
               "--env-file", str(work / "empty.env"), "--concurrent-jobs", "4",
               "--env", "MILAN_CI_CPU_RANGES=0-15,16-31,32-47,48-63", "--env", "MILAN_CI_FALLBACK_CPUS=12"]
    if mode in ("completion", "timeout"):
        command += ["--env", SWITCH + "=1"]
    if mode == "timeout":
        command += ["--job", "hangs"]
    if mode == "ambient":
        environment[SWITCH] = "1"
    replay = subprocess.run(command, cwd=repo, env=environment, capture_output=True, text=True, timeout=300)
    results, printed, logged, repeated = {}, [], [], []
    for line in replay.stdout.splitlines():
        row = json.loads(line) if line.startswith("{") else {}
        logged.append(str(row.get("msg", "")))
        if row.get("raw_output") is True:
            printed.append(logged[-1])
        if row.get("jobResult"):
            matrix = "".join(f"[{key}={value}]" for key, value in sorted(row.get("matrix", {}).items()))
            if row["jobID"] + matrix in results:
                repeated.append(row["jobID"] + matrix)
            results[row["jobID"] + matrix] = row["jobResult"]
    return {"exit": replay.returncode, "results": results, "repeated": repeated,
            "printed": lambda text: any(text in line for line in printed),
            "logged": lambda text: any(text in line for line in logged)}


def run_to_completion_controls(act: Path, directory: Path) -> dict:
    """Prove both modes on a real replay of the planted control workflow.

    Under the switch every job concludes once with its own result, a timeout
    alone fails the run, and the run still exits non-zero; without it, or with
    the switch only in act's process environment, the first failure cancels.
    """
    completion = replay_control(act, directory, "completion")
    if (completion["results"] != COMPLETION_RESULTS or completion["repeated"] or completion["exit"] == 0
            or not completion["printed"]("aggregate-saw failure success failure failure failure")
            or not completion["printed"]("slow-finished") or completion["printed"]("hangs-finished")
            or completion["printed"]("hangs-next-ran") or not completion["printed"]("hangs-cleanup-ran")
            or completion["printed"]("bad-timeout-ran") or completion["printed"]("skipped-timeout-ran")
            or not completion["printed"]("empty-expression-ran[]")
            or not completion["logged"]("job exceeded its timeout-minutes")):
        raise ValueError(f"run-to-completion control misreported: {completion['results']}")
    timeout = replay_control(act, directory, "timeout")
    if (timeout["results"] != {"hangs": "failure"} or timeout["exit"] == 0
            or not timeout["printed"]("hangs-cleanup-ran") or timeout["printed"]("hangs-finished")):
        raise ValueError(f"a timeout alone did not fail the run: {timeout['results']}")
    for mode in ("fail-fast", "ambient"):
        stopped = replay_control(act, directory, mode)
        if (stopped["exit"] == 0 or "failure" not in stopped["results"].values()
                or stopped["results"].get("slow") == "success" or stopped["printed"]("slow-finished")):
            raise ValueError(f"{mode} control did not cancel on the first failure: {stopped['results']}")
    return {"completion_results": completion["results"], "timeout_results": timeout["results"]}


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
    completion = ROOT / "ci/act/run_to_completion.go"
    completion_controls = ROOT / "ci/act/run_to_completion_test.go"
    removal_controls = ROOT / "ci/act/docker_removal_test.go"
    control_workflow = ROOT / "ci/act/run_to_completion_control.yml"
    inputs = {"patch_sha256": patch, "controls_sha256": controls,
              "admission_sha256": admission, "cpu_ranges_sha256": cpu_ranges,
              "cpu_controls_sha256": cpu_controls, "recipe_sha256": Path(__file__),
              "dependencies_sha256": dependencies, "dependency_controls_sha256": dependency_controls,
              "completion_sha256": completion, "completion_controls_sha256": completion_controls,
              "removal_controls_sha256": removal_controls, "control_workflow_sha256": control_workflow}
    bound = {name: digest(path) for name, path in inputs.items()}
    subprocess.run(["patch", "--batch", "--fuzz=0", "-p1", "-i", str(patch)], cwd=source, check=True)
    shutil.copyfile(controls, source / "pkg/common/milan_parallel_executor_test.go")
    shutil.copyfile(admission, source / "pkg/common/milan_job_admission.go")
    shutil.copyfile(cpu_ranges, source / "pkg/common/milan_cpu_ranges.go")
    shutil.copyfile(cpu_controls, source / "pkg/common/milan_cpu_ranges_test.go")
    shutil.copyfile(dependencies, source / "pkg/common/milan_dependency_executor.go")
    shutil.copyfile(dependency_controls, source / "pkg/common/milan_dependency_executor_test.go")
    shutil.copyfile(completion, source / "pkg/runner/milan_run_to_completion.go")
    shutil.copyfile(completion_controls, source / "pkg/runner/milan_run_to_completion_test.go")
    shutil.copyfile(removal_controls, source / "pkg/container/milan_docker_removal_test.go")
    environment = dict(os.environ, GOCACHE=str(directory / "cache"), GOPATH=str(directory / "modules"),
                       GOTOOLCHAIN="local", GOMAXPROCS="4", TMPDIR=str(directory))
    commands = (
        ["test", "-p", "4", "-race", "./pkg/common", "-run",
         "Test(Bounded|CancelledParent|CPU|Dependency)", "-count=20"],
        ["test", "-p", "4", "./pkg/common"],
        ["test", "-p", "4", "-race", "./pkg/runner", "-run", "^TestMilan", "-count=10"],
        ["test", "-p", "4", "-race", "./pkg/container", "-run", "^TestMilan", "-count=10"],
        ["build", "-p", "4", "-trimpath", "-buildvcs=false", "-ldflags", "-X main.version=" + VERSION,
         "-o", str(directory / "act"), "main.go"],
    )
    for command in commands:
        subprocess.run([str(go), *command], cwd=source, env=environment, check=True)
    version = subprocess.check_output([str(directory / "act"), "--version"], text=True).strip()
    if version != "act version " + VERSION:
        raise ValueError("built dispatcher version differs")
    controls_receipt = run_to_completion_controls(directory / "act", directory)
    if bound != {name: digest(path) for name, path in inputs.items()}:
        raise ValueError("dispatcher source or recipe changed during the build")
    return {"version": VERSION, "source_commit": ACT_COMMIT, "source_sha256": ACT_SHA256,
            "compiler_sha256": GO_SHA256, **bound, **controls_receipt,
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
